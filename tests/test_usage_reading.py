"""RED-first tests for DRE-4338 — every Claude run keeps its own usage reading.

Every headless Claude run emits a `rate_limit_event` stream message carrying
the subscription windows it is drawing on, and `anthropics/claude-code-action`
writes that message — with every other message of the run — into
`$RUNNER_TEMP/claude-execution-output.json`, which is destroyed with the
runner. `scripts/usage_reading.py` reads ONLY that one message type out of the
file, writes a small JSON document shaped as the Record's `body_raw`, and the
workflows upload it as a run artifact.

WHAT THIS FILE PINS, one assertion per criterion on the card:

  * **the extraction** — the windows come out exactly as reported (fractions,
    never scaled), both the `unifiedWindows` shape and the flat single-window
    shape the pinned SDK declares, the LAST event is the reading and every
    event is kept;
  * **absence is a reading, zero is not** — no event, no file and a corrupt
    file each say `reported: false` with a named reason, never a utilization
    of 0, and the CLI exits 0 every time;
  * **the security shape** — the execution file holds every tool result of the
    run and several repos are public. Only entries whose `type` is
    `rate_limit_event` are read; a sentinel planted in every other message
    never reaches the written file, stdout or the step summary. This is the
    same discipline tests/test_execution_failure_detail.py holds the gates to;
  * **the Record shape** — `delivery_id` fits the contract's segment rule and
    tells attempts and read times apart, the fact-key parts are positive ints
    (what `record_contract.fact_key` accepts), and nothing in the body is
    named `received_at` (that is the relay's clock, not a run's);
  * **the credential fingerprint** (DRE-12117) — `account.credential_fp` is
    the console's own spelling of the sign-in the run used, null whenever the
    run billed no subscription or held no token, and the token itself reaches
    none of the written file, stdout, stderr and the step summary;
  * **how the run was billed** (DRE-13154) — `account.billing` is always
    `subscription` or `api_key`, compared the way the workflows' own
    expressions compare it, so a null fingerprint is a fault on the first and
    expected on the second;
  * **the upload** (DRE-13154) — the script EXECUTED against a stub `aws` and
    a stub OIDC endpoint puts the document, unchanged, at a key the console's
    reader accepts, and a put that fails is a line in the log and exit 0;
  * **the wiring** — every workflow that keeps a working log (`UPLOADS` in
    tests/test_agent_log_upload.py) really carries the emit step after its
    last Claude step and the pinned upload beside it, and hands it the token
    through `env:` alone.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import yaml

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
SCRIPT = SCRIPTS / "usage_reading.py"
WORKFLOWS = ROOT / ".github" / "workflows"

sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(ROOT / "tests"))

import upload_agent_log  # noqa: E402
import usage_reading as ur  # noqa: E402
from test_agent_log_upload import UPLOADS  # noqa: E402 — the counted population

# Anything from the transcript that reaches the artifact, stdout or the job
# summary is a leak. Real logs carry file contents and command output here;
# the sentinel stands in for all of it.
SENTINEL = "SECRET-SENTINEL-DO-NOT-KEEP"

# The message as Claude Code 2.1.278 emitted it on 2026-09-19 (the shape the
# card's finding was verified on): three windows under `unifiedWindows`.
UNIFIED_EVENT = {
    "type": "rate_limit_event",
    "rate_limit_info": {
        "status": "allowed",
        "rateLimitType": "five_hour",
        "overageStatus": "rejected",
        "overageDisabledReason": "overage_not_provisioned",
        "isUsingOverage": False,
        "unifiedWindows": {
            "five_hour": {"utilization": 0.42, "resetsAt": 1789866000},
            "seven_day": {"utilization": 0.63, "resetsAt": 1790175600},
            "seven_day_overage_included": {"utilization": 0.0, "resetsAt": 1790175600},
        },
    },
    "uuid": "0d1e5a2c-7b3f-4c8e-9a1d-2f3b4c5d6e7f",
    "session_id": "sess-abc",
}

# The shape `@anthropic-ai/claude-agent-sdk` 0.3.263 DECLARES for
# `SDKRateLimitInfo` — the SDK the pinned action bundles: one window, flat.
FLAT_EVENT = {
    "type": "rate_limit_event",
    "rate_limit_info": {
        "status": "allowed_warning",
        "rateLimitType": "seven_day",
        "utilization": 0.91,
        "resetsAt": 1790175600,
    },
    "uuid": "1e2f3a4b-5c6d-4e7f-8a9b-0c1d2e3f4a5b",
    "session_id": "sess-abc",
}

# The same event after a future SDK grew fields no version this repo has read
# declares. The artifact lands in a PUBLIC repo, so the known fields must come
# through and the unknown ones must not — only their NAMES, so the drift is
# visible the first time it happens (standards/vendor-boundaries.md Q3).
VENDOR_DRIFT_EVENT = {
    "type": "rate_limit_event",
    "rate_limit_info": {
        "status": "allowed",
        "rateLimitType": "five_hour",
        "utilization": 0.42,
        "resetsAt": 1789866000,
        "accountEmail": SENTINEL,
        "organizationName": SENTINEL,
        "unifiedWindows": {
            "five_hour": {"utilization": 0.42, "resetsAt": 1789866000,
                          "billingAccountId": SENTINEL},
        },
    },
    "uuid": "2f3a4b5c-6d7e-4f8a-9b0c-1d2e3f4a5b6c",
    "session_id": "sess-abc",
    "transcriptPath": f"/home/runner/{SENTINEL}",
}

RUN_ENV = {
    "GITHUB_REPOSITORY": "dreadnought-foundry/portico",
    "GITHUB_RUN_ID": "35413054438",
    "GITHUB_RUN_ATTEMPT": "1",
    "GITHUB_WORKFLOW": "Agent Task",
    "GITHUB_JOB": "execute",
    "GITHUB_EVENT_NAME": "repository_dispatch",
    "GITHUB_REF_NAME": "main",
    "GITHUB_SHA": "0123456789abcdef0123456789abcdef01234567",
    "GITHUB_SERVER_URL": "https://github.com",
    "CLAUDE_AUTH_MODE": "subscription",
}

READ_AT = datetime(2026, 9, 19, 23, 10, 4, 123000, tzinfo=timezone.utc)

# The Record contract's own rule for an S3 key segment
# (agent-bureau `console/backend/record_contract.py:_SEGMENT`), restated here
# because this repo cannot import that one. If it changes there, this changes.
SEGMENT = re.compile(r"[A-Za-z0-9_-]{1,128}")


def _transcript(*events, planted=SENTINEL):
    """A realistic claude-execution-output.json: every non-rate-limit message
    is loaded with the sentinel, including a result record and a tool result
    that carry a `rate_limit_info` key of their own — none may be read."""
    return [
        {"type": "system", "subtype": "init", "session_id": "sess-abc",
         "cwd": f"/home/runner/{planted}", "tools": ["Bash"]},
        {"type": "assistant", "message": {"content": [
            {"type": "text", "text": f"Reading the config: {planted}"}]}},
        {"type": "user", "message": {"content": [
            {"type": "tool_result", "is_error": False,
             "content": f"ANTHROPIC_API_KEY={planted}",
             "rate_limit_info": {"utilization": 0.99, "note": planted}}]}},
        *events,
        {"type": "result", "subtype": "success", "is_error": False,
         "num_turns": 24, "total_cost_usd": 1.23,
         "result": f"Done. {planted}",
         "rate_limit_info": {"utilization": 0.77, "note": planted},
         "env": {"ANTHROPIC_API_KEY": planted}},
    ]


def _write(tmp, payload, name="claude-execution-output.json"):
    path = os.path.join(tmp, name)
    with open(path, "w") as f:
        if isinstance(payload, str):
            f.write(payload)
        else:
            json.dump(payload, f, indent=2)
    return path


def _reading(events, env=RUN_ENV, card=None, read_at=READ_AT, reason=None):
    return ur.reading(events, run=ur.run_identity(env), repo=env.get("GITHUB_REPOSITORY"),
                      read_at=read_at, card=card, reason=reason)


# --------------------------------------------------------------------------- #
# The extraction                                                               #
# --------------------------------------------------------------------------- #

class UnifiedWindows(unittest.TestCase):
    def setUp(self):
        self.reading = _reading([UNIFIED_EVENT])

    def test_it_is_reported(self):
        self.assertTrue(self.reading["reported"])
        self.assertIsNone(self.reading["not_reported_reason"])
        self.assertEqual(self.reading["rate_limit_events_seen"], 1)

    def test_one_row_per_window_as_reported(self):
        rows = {w["window"]: w for w in self.reading["windows"]}
        self.assertEqual(set(rows), {"five_hour", "seven_day", "seven_day_overage_included"})
        self.assertEqual(rows["five_hour"]["utilization"], 0.42)   # a fraction, never scaled
        self.assertEqual(rows["seven_day"]["utilization"], 0.63)
        self.assertEqual(rows["seven_day_overage_included"]["utilization"], 0.0)
        self.assertEqual(rows["five_hour"]["resets_at"], 1789866000)
        self.assertEqual(rows["five_hour"]["resets_at_iso"], "2026-09-20T01:00:00Z")
        self.assertEqual(rows["seven_day"]["resets_at_iso"], "2026-09-23T15:00:00Z")

    def test_status_type_and_overage(self):
        self.assertEqual(self.reading["status"], "allowed")
        self.assertEqual(self.reading["rate_limit_type"], "five_hour")
        self.assertEqual(self.reading["overage"]["status"], "rejected")
        self.assertEqual(self.reading["overage"]["disabled_reason"], "overage_not_provisioned")
        self.assertIs(self.reading["overage"]["is_using_overage"], False)

    def test_the_raw_event_keeps_every_field_this_module_knows(self):
        raw = self.reading["raw"]["rate_limit_events"]
        self.assertEqual(raw, [UNIFIED_EVENT])
        # key order preserved, nothing known dropped — uuid and session_id
        # ride along, and an event of the declared shape loses nothing
        self.assertEqual(list(raw[0]), list(UNIFIED_EVENT))
        self.assertEqual(raw[0]["uuid"], UNIFIED_EVENT["uuid"])
        self.assertEqual(self.reading["raw"]["fields_dropped"], [])


class FlatSingleWindow(unittest.TestCase):
    def test_the_sdk_declared_shape_yields_one_row_named_by_its_type(self):
        reading = _reading([FLAT_EVENT])
        self.assertTrue(reading["reported"])
        self.assertEqual(len(reading["windows"]), 1)
        row = reading["windows"][0]
        self.assertEqual(row["window"], "seven_day")
        self.assertEqual(row["utilization"], 0.91)
        self.assertEqual(row["resets_at"], 1790175600)
        self.assertEqual(row["resets_at_iso"], "2026-09-23T15:00:00Z")
        self.assertEqual(reading["status"], "allowed_warning")

    def test_a_status_only_event_is_reported_with_no_rows(self):
        event = {"type": "rate_limit_event", "rate_limit_info": {"status": "allowed"}}
        reading = _reading([event])
        self.assertTrue(reading["reported"])
        self.assertEqual(reading["windows"], [])
        self.assertEqual(reading["status"], "allowed")


class SeveralEvents(unittest.TestCase):
    def test_the_last_event_is_the_reading_and_every_event_is_kept(self):
        reading = _reading([FLAT_EVENT, UNIFIED_EVENT])
        self.assertEqual(reading["rate_limit_events_seen"], 2)
        self.assertEqual(reading["raw"]["rate_limit_events"], [FLAT_EVENT, UNIFIED_EVENT])
        self.assertEqual({w["window"] for w in reading["windows"]},
                         {"five_hour", "seven_day", "seven_day_overage_included"})
        self.assertEqual(reading["status"], "allowed")


# --------------------------------------------------------------------------- #
# Absence is a reading; zero is not                                            #
# --------------------------------------------------------------------------- #

def _no_utilization_anywhere(obj):
    if isinstance(obj, dict):
        return all(k != "utilization" and _no_utilization_anywhere(v) for k, v in obj.items())
    if isinstance(obj, list):
        return all(_no_utilization_anywhere(v) for v in obj)
    return True


class NotReported(unittest.TestCase):
    def test_a_run_that_emitted_no_event(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = _write(tmp, _transcript())
            events, reason = ur.load_rate_limit_events(path)
        self.assertEqual(events, [])
        self.assertEqual(reason, ur.REASON_NO_EVENT)
        reading = _reading(events, reason=reason)
        self.assertFalse(reading["reported"])
        self.assertEqual(reading["not_reported_reason"], ur.REASON_NO_EVENT)
        self.assertEqual(reading["windows"], [])
        self.assertTrue(_no_utilization_anywhere(reading))

    def test_a_missing_file(self):
        events, reason = ur.load_rate_limit_events("/nonexistent/claude-execution-output.json")
        self.assertEqual(events, [])
        self.assertEqual(reason, ur.REASON_NO_FILE)
        self.assertTrue(_no_utilization_anywhere(_reading(events, reason=reason)))

    def test_a_corrupt_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = _write(tmp, "{not json")
            events, reason = ur.load_rate_limit_events(path)
        self.assertEqual(events, [])
        self.assertEqual(reason, ur.REASON_NOT_JSON)

    def test_a_single_result_object_is_not_a_message_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = _write(tmp, {"type": "result", "is_error": False,
                                "rate_limit_info": {"utilization": 0.5}})
            events, reason = ur.load_rate_limit_events(path)
        self.assertEqual(events, [])
        self.assertEqual(reason, ur.REASON_NOT_A_LIST)

    def test_the_cli_exits_clean_in_every_absent_case(self):
        with tempfile.TemporaryDirectory() as tmp:
            for payload in (_transcript(), "{not json", None):
                exec_file = os.path.join(tmp, "missing.json") if payload is None \
                    else _write(tmp, payload)
                out = os.path.join(tmp, "reading.json")
                proc = _emit(exec_file, out, tmp)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                with open(out) as f:
                    reading = json.load(f)
                self.assertFalse(reading["reported"])
                self.assertIn("not reported", proc.stdout)


# --------------------------------------------------------------------------- #
# The security shape                                                           #
# --------------------------------------------------------------------------- #

class OnlyRateLimitEventsAreRead(unittest.TestCase):
    def test_only_entries_of_that_type_are_loaded(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = _write(tmp, _transcript(UNIFIED_EVENT))
            events, reason = ur.load_rate_limit_events(path)
        self.assertEqual(events, [UNIFIED_EVENT])
        self.assertIsNone(reason)

    def test_a_non_dict_entry_is_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = _write(tmp, ["garbage", 42, None, UNIFIED_EVENT])
            events, _ = ur.load_rate_limit_events(path)
        self.assertEqual(events, [UNIFIED_EVENT])


def _emit(exec_file, out, tmp, card=None, env=RUN_ENV):
    summary = os.path.join(tmp, "summary.md")
    gh_out = os.path.join(tmp, "github-output")
    args = [sys.executable, str(SCRIPT), "emit", "--execution-file", exec_file,
            "--out", out, "--github-output", gh_out, "--step-summary", summary]
    if card:
        args += ["--card", card]
    # `ACTIONS_` too: this suite runs inside real jobs that hold an OIDC grant,
    # and a planted reading must never reach the real store.
    full = {k: v for k, v in os.environ.items()
            if not k.startswith(("GITHUB_", "CLAUDE_", "ACTIONS_"))}
    full.update(env)
    proc = subprocess.run(args, capture_output=True, text=True, env=full, cwd=str(ROOT))
    proc.summary = open(summary).read() if os.path.exists(summary) else ""
    proc.gh_out = open(gh_out).read() if os.path.exists(gh_out) else ""
    return proc


class TheRawBlockIsAnAllowlistNotAPassthrough(unittest.TestCase):
    """The uploaded artifact is world-readable for 90 days on a public repo
    (DRE-1929 self-hosting), so `raw` keeps the fields this module has read a
    vendor declaration for and drops the rest — the same whitelist discipline
    execution_result.py holds the public job log to. A field the vendor adds
    next must not reach the artifact just because it appeared."""

    def setUp(self):
        self.reading = _reading([VENDOR_DRIFT_EVENT])

    def test_a_field_the_vendor_adds_later_never_reaches_the_document(self):
        self.assertNotIn(SENTINEL, json.dumps(self.reading))
        self.assertNotIn(SENTINEL, ur.summary_line(self.reading))

    def test_the_fields_it_knows_still_come_through_whole(self):
        raw = self.reading["raw"]["rate_limit_events"][0]
        self.assertEqual(raw["type"], "rate_limit_event")
        self.assertEqual(raw["uuid"], VENDOR_DRIFT_EVENT["uuid"])
        self.assertEqual(raw["session_id"], "sess-abc")
        info = raw["rate_limit_info"]
        self.assertEqual(info["status"], "allowed")
        self.assertEqual(info["rateLimitType"], "five_hour")
        self.assertEqual(info["utilization"], 0.42)
        self.assertEqual(info["resetsAt"], 1789866000)
        self.assertEqual(info["unifiedWindows"]["five_hour"],
                         {"utilization": 0.42, "resetsAt": 1789866000})
        # and the reading itself is unaffected by the drift
        self.assertTrue(self.reading["reported"])
        self.assertEqual(self.reading["windows"][0]["utilization"], 0.42)

    def test_the_names_of_the_dropped_fields_are_reported_never_their_values(self):
        dropped = self.reading["raw"]["fields_dropped"]
        self.assertEqual(dropped, [
            "event.transcriptPath",
            "rate_limit_info.accountEmail",
            "rate_limit_info.organizationName",
            "rate_limit_info.unifiedWindows.*.billingAccountId",
        ])
        self.assertNotIn(SENTINEL, json.dumps(dropped))

    def test_a_field_name_that_is_not_a_plain_identifier_is_not_quoted_back(self):
        event = {"type": "rate_limit_event",
                 "rate_limit_info": {"status": "allowed", f"x {SENTINEL} y": 1}}
        reading = _reading([event])
        self.assertNotIn(SENTINEL, json.dumps(reading))
        self.assertIn("rate_limit_info.(unnamed)", reading["raw"]["fields_dropped"])

    def test_a_rate_limit_info_that_is_not_an_object_is_dropped_whole(self):
        event = {"type": "rate_limit_event", "rate_limit_info": f"oops {SENTINEL}"}
        reading = _reading([event])
        self.assertNotIn(SENTINEL, json.dumps(reading))
        self.assertEqual(reading["raw"]["rate_limit_events"],
                         [{"type": "rate_limit_event"}])
        self.assertIn("event.rate_limit_info", reading["raw"]["fields_dropped"])
        # still a reading: the event was there, it just said nothing readable
        self.assertTrue(reading["reported"])
        self.assertEqual(reading["windows"], [])

    def test_a_window_that_is_not_an_object_is_dropped_whole(self):
        event = {"type": "rate_limit_event",
                 "rate_limit_info": {"status": "allowed",
                                     "unifiedWindows": {"five_hour": f"{SENTINEL}"}}}
        reading = _reading([event])
        self.assertNotIn(SENTINEL, json.dumps(reading))
        self.assertIn("rate_limit_info.unifiedWindows.*", reading["raw"]["fields_dropped"])

    def test_the_dropped_list_is_bounded(self):
        info = {"status": "allowed"}
        info.update({f"field{n}": SENTINEL for n in range(200)})
        reading = _reading([{"type": "rate_limit_event", "rate_limit_info": info}])
        self.assertNotIn(SENTINEL, json.dumps(reading))
        self.assertLessEqual(len(reading["raw"]["fields_dropped"]), ur.DROPPED_NAME_CAP)


class TheSentinelNeverLeaves(unittest.TestCase):
    def test_nothing_from_the_transcript_reaches_file_stdout_or_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            exec_file = _write(tmp, _transcript(UNIFIED_EVENT))
            out = os.path.join(tmp, "reading.json")
            proc = _emit(exec_file, out, tmp)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            with open(out) as f:
                written = f.read()
        self.assertNotIn(SENTINEL, written)
        self.assertNotIn(SENTINEL, proc.stdout)
        self.assertNotIn(SENTINEL, proc.stderr)
        self.assertNotIn(SENTINEL, proc.summary)
        # ...and the reading itself did come through
        self.assertTrue(json.loads(written)["reported"])
        self.assertIn("path=", proc.gh_out)
        self.assertIn("reported=true", proc.gh_out)

    def test_nor_an_unknown_field_inside_the_rate_limit_event_itself(self):
        with tempfile.TemporaryDirectory() as tmp:
            exec_file = _write(tmp, _transcript(VENDOR_DRIFT_EVENT))
            out = os.path.join(tmp, "reading.json")
            proc = _emit(exec_file, out, tmp)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            with open(out) as f:
                written = f.read()
        self.assertNotIn(SENTINEL, written)
        self.assertNotIn(SENTINEL, proc.stdout)
        self.assertNotIn(SENTINEL, proc.stderr)
        self.assertNotIn(SENTINEL, proc.summary)
        self.assertTrue(json.loads(written)["reported"])
        self.assertIn("accountEmail", written)   # the NAME, so drift is visible


class AReadingThatCouldNotBeTakenSaysSo(unittest.TestCase):
    def test_a_crash_inside_emit_is_written_where_humans_look(self):
        # `continue-on-error: true` means a systematically broken emitter is
        # invisible unless it says so on the one human-facing surface this
        # change adds — silence is the failure mode console-honesty rule 2
        # asks us not to ship. Exit stays 0: never a red build.
        with tempfile.TemporaryDirectory() as tmp:
            exec_file = _write(tmp, _transcript(UNIFIED_EVENT))
            proc = _emit(exec_file, "/dev/null/reading.json", tmp)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("usage reading: skipped", proc.stdout)
        self.assertRegex(proc.summary, r"Claude usage: reading could not be taken \(\w+\)")
        self.assertNotIn(SENTINEL, proc.summary)


# --------------------------------------------------------------------------- #
# The credential fingerprint (DRE-12117)                                       #
# --------------------------------------------------------------------------- #

# Shaped like a real subscription token and planted as one. The digest is a
# literal worked out outside this repo's code (`printf %s <token> | sha256sum`),
# so the test does not agree with the module by repeating its arithmetic.
TOKEN = "sk-ant-oat01-TOKEN-SENTINEL-DO-NOT-KEEP"
TOKEN_FP = "sha256:d4b812c99787"


class TheCredentialFingerprint(unittest.TestCase):
    def _run(self, events=(UNIFIED_EVENT,), out=None, **env):
        """`(proc, written text)` for one emit under RUN_ENV plus `env`; a
        value of None takes that variable away."""
        full = {k: v for k, v in dict(RUN_ENV, **env).items() if v is not None}
        with tempfile.TemporaryDirectory() as tmp:
            exec_file = _write(tmp, _transcript(*events))
            path = out or os.path.join(tmp, "reading.json")
            proc = _emit(exec_file, path, tmp, env=full)
            written = Path(path).read_text() if os.path.isfile(path) else ""
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc, written

    def _assert_token_nowhere(self, proc, written):
        for surface in (written, proc.stdout, proc.stderr, proc.summary, proc.gh_out):
            self.assertNotIn(TOKEN, surface)
            self.assertNotIn("TOKEN-SENTINEL", surface)

    def test_a_known_token_gives_the_consoles_own_spelling(self):
        _, written = self._run(CLAUDE_CODE_OAUTH_TOKEN=TOKEN)
        account = json.loads(written)["account"]
        self.assertEqual(account["credential_fp"], TOKEN_FP)
        self.assertRegex(account["credential_fp"], r"\Asha256:[0-9a-f]{12}\Z")

    def test_the_fingerprint_names_no_account(self):
        _, written = self._run(CLAUDE_CODE_OAUTH_TOKEN=TOKEN)
        account = json.loads(written)["account"]
        self.assertIs(account["attributed"], False)
        self.assertEqual(set(account), {"attributed", "billing", "credential_fp", "note"})

    def test_no_token_is_null_and_the_reading_is_still_written(self):
        for token in (None, ""):
            _, written = self._run(CLAUDE_CODE_OAUTH_TOKEN=token)
            doc = json.loads(written)
            self.assertIn("credential_fp", doc["account"])
            self.assertIsNone(doc["account"]["credential_fp"])
            self.assertTrue(doc["reported"])

    def test_a_run_that_billed_no_subscription_is_null_even_with_a_token(self):
        # The token can be present and unused: with any other auth mode the
        # run billed the API key, so a fingerprint would charge the wrong one.
        for mode in ("api", "", None):
            _, written = self._run(CLAUDE_CODE_OAUTH_TOKEN=TOKEN, CLAUDE_AUTH_MODE=mode)
            doc = json.loads(written)
            self.assertIn("credential_fp", doc["account"])
            self.assertIsNone(doc["account"]["credential_fp"], mode)
            self.assertTrue(doc["reported"])

    def test_a_run_that_reported_no_usage_still_says_which_sign_in_it_used(self):
        _, written = self._run(events=(), CLAUDE_CODE_OAUTH_TOKEN=TOKEN)
        doc = json.loads(written)
        self.assertFalse(doc["reported"])
        self.assertEqual(doc["account"]["credential_fp"], TOKEN_FP)

    def test_the_token_reaches_no_surface(self):
        proc, written = self._run(CLAUDE_CODE_OAUTH_TOKEN=TOKEN)
        self.assertIn(TOKEN_FP, written)   # the token really was read
        self._assert_token_nowhere(proc, written)

    def test_nor_when_the_reading_cannot_be_taken(self):
        proc, written = self._run(out="/dev/null/reading.json",
                                  CLAUDE_CODE_OAUTH_TOKEN=TOKEN)
        self.assertEqual(written, "")
        self.assertIn("usage reading: skipped", proc.stdout)
        self._assert_token_nowhere(proc, written)

    def test_the_module_says_what_the_fingerprint_publishes(self):
        said = " ".join(ur.__doc__.split())
        self.assertIn("credential_fp", said)
        self.assertIn("same sign-in", said)
        self.assertNotIn("None of it names an account, a credential", said)


    # -- account.billing (DRE-13154) ------------------------------------------

    def _account(self, **env):
        return json.loads(self._run(**env)[1])["account"]

    def test_anything_but_subscription_is_pay_as_you_go_with_no_fingerprint(self):
        for mode in (None, "", "api", "API", "subscriptions", " subscription"):
            account = self._account(CLAUDE_CODE_OAUTH_TOKEN=TOKEN, CLAUDE_AUTH_MODE=mode)
            self.assertEqual(account["billing"], "api_key", repr(mode))
            self.assertIsNone(account["credential_fp"], repr(mode))

    def test_subscription_in_any_capitals_is_a_subscription_with_its_fingerprint(self):
        # GitHub's `==` ignores case, so `Subscription` signs the run in with
        # the token; the reading has to agree with the sign-in it describes.
        for mode in ("subscription", "Subscription", "SUBSCRIPTION"):
            account = self._account(CLAUDE_CODE_OAUTH_TOKEN=TOKEN, CLAUDE_AUTH_MODE=mode)
            self.assertEqual(account["billing"], "subscription", mode)
            self.assertEqual(account["credential_fp"], TOKEN_FP, mode)

    def test_a_subscription_run_with_no_token_is_a_missing_account_not_an_api_key(self):
        for token in (None, ""):
            account = self._account(CLAUDE_CODE_OAUTH_TOKEN=token,
                                    CLAUDE_AUTH_MODE="Subscription")
            self.assertEqual(account["billing"], "subscription")
            self.assertIsNone(account["credential_fp"])

    def test_the_run_block_still_carries_the_auth_mode_as_it_was_set(self):
        # scripts/death_receipt.py writes the same block.
        _, written = self._run(CLAUDE_AUTH_MODE="Subscription")
        self.assertEqual(json.loads(written)["run"]["auth_mode"], "Subscription")


# --------------------------------------------------------------------------- #
# The upload (DRE-13154)                                                       #
# --------------------------------------------------------------------------- #

#: What the console accepts as a reading's key: agent-bureau
#: `console/backend/claude_usage_run_reports.py`, read at commit
#: ecfdc6a5954bb5cfd0718fa1812de0bb8d406d0f. `READING_KEY` with each
#: placeholder replaced by the group `_key_pattern()` gives it, matched whole.
#: Restated because this repo cannot import that one.
CONSOLE_KEY = re.compile(
    r"agent\-logs/(?P<repo_slug>[A-Za-z0-9_-]{1,128})/usage\-readings/"
    r"(?P<date>\d{4}-\d{2}-\d{2})/"
    r"(?P<run_id>\d{1,19})\-(?P<run_attempt>\d{1,4})\-"
    r"(?P<job>[A-Za-z0-9_-]{1,64}?)\-(?P<read_at_ms>\d{1,16})\.json")

OIDC_TOKEN = "eyJhbGciOiJSUzI1NiJ9.eyJzdWIiOiJyZXBvIn0.c2lnbmF0dXJl"


def _console_accepts(key, doc, slug):
    """The console's own agreement check (`rows_of`): the key parses, and the
    run, attempt and read time in it are the document's — the last RECOMPUTED
    from the `read_at` text, never taken from `read_at_epoch_ms`."""
    found = CONSOLE_KEY.fullmatch(key)
    if found is None:
        return False
    at = datetime.fromisoformat(doc["read_at"].replace("Z", "+00:00"))
    return (found["repo_slug"] == slug
            and int(found["run_id"]) == doc["run"]["id"]
            and int(found["run_attempt"]) == doc["run"]["attempt"]
            and int(found["read_at_ms"]) == int(at.timestamp() * 1000)
            and found["date"] == at.strftime("%Y-%m-%d"))


class TheObjectKey(unittest.TestCase):
    def test_it_is_the_consoles_name_from_the_readings_own_fields(self):
        key = ur.object_key(_reading([UNIFIED_EVENT]), "portico")
        self.assertEqual(key, "agent-logs/portico/usage-readings/2026-09-19/"
                              "35413054438-1-execute-1789859404123.json")
        self.assertTrue(_console_accepts(key, _reading([UNIFIED_EVENT]), "portico"))

    def test_the_day_is_the_utc_day_of_the_reading(self):
        pacific_evening = datetime(2026, 12, 31, 16, 0, 0, 5000,
                                   tzinfo=timezone(timedelta(hours=-8)))
        doc = _reading([UNIFIED_EVENT], read_at=pacific_evening)
        key = ur.object_key(doc, "portico")
        self.assertIn("/usage-readings/2027-01-01/", key)
        self.assertTrue(_console_accepts(key, doc, "portico"))

    def test_every_millisecond_agrees_with_the_consoles_own_arithmetic(self):
        start = datetime(2026, 12, 31, 23, 59, 59, 999, tzinfo=timezone.utc)
        for ms in range(1000):
            doc = _reading([], read_at=start + timedelta(milliseconds=ms))
            self.assertTrue(_console_accepts(ur.object_key(doc, "portico"), doc, "portico"),
                            doc["read_at"])

    def test_every_counted_jobs_name_fits(self):
        for name, job in sorted(UPLOADS):
            doc = _reading([UNIFIED_EVENT], env=dict(RUN_ENV, GITHUB_JOB=job))
            key = ur.object_key(doc, "portico")
            self.assertEqual(CONSOLE_KEY.fullmatch(key)["job"], job, name)

    def test_a_job_name_the_pattern_refuses_is_made_to_fit(self):
        for job in (None, "a job/with:others", "x" * 200):
            doc = _reading([UNIFIED_EVENT], env=dict(RUN_ENV, GITHUB_JOB=job))
            self.assertTrue(_console_accepts(ur.object_key(doc, "portico"), doc, "portico"), job)


class _OidcHandler(BaseHTTPRequestHandler):
    """The runner's OIDC endpoint, as `ACTIONS_ID_TOKEN_REQUEST_URL` serves it."""

    def do_GET(self):  # noqa: N802
        body = json.dumps({"value": OIDC_TOKEN}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class TheUpload(unittest.TestCase):
    """The script EXECUTED against a stub `aws` and a stub OIDC endpoint — the
    stand-ins tests/test_github_calls_reading.py runs its sibling against."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="dre13154-"))
        self.addCleanup(__import__("shutil").rmtree, self.tmp, True)
        (self.tmp / "bin").mkdir()
        (self.tmp / "runner-temp").mkdir()
        self.calls = self.tmp / "aws-calls.txt"
        self.aws_env = self.tmp / "aws-env.txt"
        self.body = self.tmp / "aws-body.json"
        self.out = self.tmp / "reading.json"
        self._aws(0)
        server = ThreadingHTTPServer(("127.0.0.1", 0), _OidcHandler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.url = f"http://127.0.0.1:{server.server_port}/token"

    def _aws(self, code, stderr=""):
        stub = self.tmp / "bin" / "aws"
        stub.write_text(
            "#!/bin/sh\n"
            f'printf "%s\\n" "$*" >> "{self.calls}"\n'
            f'env > "{self.aws_env}"\n'
            'while [ $# -gt 0 ]; do\n'
            f'  if [ "$1" = --body ]; then cat "$2" > "{self.body}"; fi\n'
            "  shift\ndone\n"
            + (f"echo '{stderr}' >&2\n" if stderr else "")
            + f"exit {code}\n")
        stub.chmod(0o755)

    def _run(self, events=(UNIFIED_EVENT,), **extra):
        env = dict(RUN_ENV, PATH=f"{self.tmp / 'bin'}:{os.environ.get('PATH', '')}",
                   RUNNER_TEMP=str(self.tmp / "runner-temp"),
                   CLAUDE_CODE_OAUTH_TOKEN=TOKEN,
                   ACTIONS_ID_TOKEN_REQUEST_URL=self.url,
                   ACTIONS_ID_TOKEN_REQUEST_TOKEN="request-token")
        env.update(extra)
        env = {k: v for k, v in env.items() if v is not None}
        proc = _emit(_write(self.tmp, _transcript(*events)), str(self.out),
                     str(self.tmp), env=env)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc

    def _aws_calls(self):
        return self.calls.read_text().splitlines() if self.calls.exists() else []

    def _assert_not_sent(self, proc):
        self.assertIn("usage reading NOT sent", proc.stdout)
        self.assertNotIn("usage reading uploaded", proc.stdout)
        self.assertIn("uploaded=false", proc.gh_out)
        # The reading is whole, and the step after this one still gets it.
        self.assertTrue(json.loads(self.out.read_text())["reported"])
        self.assertIn(f"path={self.out}", proc.gh_out)
        self.assertNotIn("could not be taken", proc.summary)

    def test_one_write_once_json_put_at_the_consoles_key(self):
        proc = self._run()
        doc = json.loads(self.out.read_text())
        calls = self._aws_calls()
        self.assertEqual(len(calls), 1, calls)
        key = re.search(r"--key (\S+)", calls[0])[1]
        self.assertTrue(_console_accepts(key, doc, "portico"), key)
        self.assertEqual(key, ur.object_key(doc, "portico"))
        self.assertIn("s3api put-object", calls[0])
        self.assertIn("--if-none-match *", calls[0])
        self.assertIn("--content-type application/json", calls[0])
        self.assertIn("role/bureau-agent-log-upload-portico", self.aws_env.read_text())
        self.assertIn(f"usage reading uploaded: {key}", proc.stdout)
        self.assertIn("uploaded=true", proc.gh_out)

    def test_the_object_is_the_document_exactly_as_written(self):
        self._run()
        self.assertEqual(self.body.read_bytes(), self.out.read_bytes())
        doc = json.loads(self.body.read_text())
        self.assertEqual(doc["schema"], "claude-usage-reading.v1")
        self.assertEqual(doc["account"]["credential_fp"], TOKEN_FP)
        self.assertEqual(doc["account"]["billing"], "subscription")

    def test_a_run_that_reported_no_usage_is_uploaded_too(self):
        # It still says which account it used, and the month needs that.
        self._run(events=())
        self.assertFalse(json.loads(self.body.read_text())["reported"])
        self.assertEqual(len(self._aws_calls()), 1)

    def test_it_goes_through_upload_agent_logs_own_credential_path(self):
        doc = _reading([UNIFIED_EVENT])
        with mock.patch.object(upload_agent_log, "oidc_credential",
                               return_value=("url", "request", "aws")), \
                mock.patch.object(upload_agent_log, "oidc_put") as put:
            key = ur.upload(doc, self.out, RUN_ENV)
        self.assertEqual(put.call_count, 1)
        sent = put.call_args.kwargs
        self.assertEqual((sent["key"], sent["slug"], sent["body"], sent["content_type"]),
                         (key, "portico", self.out, "application/json"))

    def test_a_refused_put_is_a_line_and_leaves_the_run_as_it_was(self):
        self._aws(1, "An error occurred (AccessDenied)")
        proc = self._run()
        self._assert_not_sent(proc)
        self.assertIn("AccessDenied", proc.stdout)
        self.assertIn("::warning", proc.stdout)
        self.assertIn("NOT sent", proc.summary)

    def test_no_oidc_login_is_a_line_and_leaves_the_run_as_it_was(self):
        self._assert_not_sent(self._run(ACTIONS_ID_TOKEN_REQUEST_URL=None))
        self.assertEqual(self._aws_calls(), [])

    def test_an_unreachable_oidc_endpoint_is_a_line_and_leaves_the_run_as_it_was(self):
        self._assert_not_sent(self._run(ACTIONS_ID_TOKEN_REQUEST_URL="http://127.0.0.1:1/x"))
        self.assertEqual(self._aws_calls(), [])

    def test_a_repo_with_no_upload_role_is_a_line_and_leaves_the_run_as_it_was(self):
        self._assert_not_sent(self._run(GITHUB_REPOSITORY="someone/else"))
        self.assertEqual(self._aws_calls(), [])

    def test_no_credential_is_in_the_reading_its_name_or_the_log(self):
        for code in (0, 1):
            self._aws(code)
            proc = self._run()
            surfaces = {"document": self.out.read_text(), "object": self.body.read_text(),
                        "command": "\n".join(self._aws_calls()),
                        "aws environment": self.aws_env.read_text(),
                        "stdout": proc.stdout, "stderr": proc.stderr,
                        "summary": proc.summary, "outputs": proc.gh_out}
            for where, text in surfaces.items():
                for secret in ("TOKEN-SENTINEL", "sk-ant", OIDC_TOKEN, "request-token", SENTINEL):
                    self.assertNotIn(secret, text, where)
        self.assertEqual(list((self.tmp / "runner-temp").iterdir()), [])

    def test_the_module_says_what_is_uploaded_where_and_how_it_was_billed(self):
        said = " ".join(ur.__doc__.split())
        self.assertIn("agent-logs/<slug>/usage-readings/<date>/"
                      "<run-id>-<attempt>-<job>-<read-at-ms>.json", said)
        self.assertIn("account.billing", said)
        self.assertIn("api_key", said)
        self.assertNotIn("nothing to deploy", said)
        self.assertNotIn("hold no AWS credentials", said)


# --------------------------------------------------------------------------- #
# The Record shape                                                             #
# --------------------------------------------------------------------------- #

class DeliveryId(unittest.TestCase):
    def test_it_fits_the_contracts_segment_rule(self):
        self.assertIsNotNone(SEGMENT.fullmatch(_reading([UNIFIED_EVENT])["delivery_id"]))

    def test_it_is_deterministic_for_identical_inputs(self):
        self.assertEqual(_reading([UNIFIED_EVENT])["delivery_id"],
                         _reading([UNIFIED_EVENT])["delivery_id"])

    def test_another_attempt_is_another_delivery(self):
        env = dict(RUN_ENV, GITHUB_RUN_ATTEMPT="2")
        self.assertNotEqual(_reading([UNIFIED_EVENT])["delivery_id"],
                            _reading([UNIFIED_EVENT], env=env)["delivery_id"])

    def test_another_read_time_is_another_delivery(self):
        later = READ_AT.replace(second=5)
        self.assertNotEqual(_reading([UNIFIED_EVENT])["delivery_id"],
                            _reading([UNIFIED_EVENT], read_at=later)["delivery_id"])

    def test_a_run_outside_actions_still_gets_a_valid_id(self):
        reading = _reading([UNIFIED_EVENT], env={})
        self.assertIsNotNone(SEGMENT.fullmatch(reading["delivery_id"]))
        self.assertIsNone(reading["run"]["id"])


class FactKeyParts(unittest.TestCase):
    def test_the_key_parts_are_positive_ints_never_bools(self):
        reading = _reading([UNIFIED_EVENT])
        for value in (reading["run"]["id"], reading["run"]["attempt"], reading["read_at_epoch_ms"]):
            self.assertIsInstance(value, int)
            self.assertNotIsInstance(value, bool)
            self.assertGreaterEqual(value, 1)
        self.assertEqual(reading["run"]["id"], 35413054438)
        self.assertEqual(reading["run"]["attempt"], 1)
        self.assertEqual(reading["read_at_epoch_ms"], 1789859404123)
        self.assertEqual(reading["record"]["fact_key_parts"],
                         ["run.id", "run.attempt", "read_at_epoch_ms"])

    def test_read_at_is_iso_8601_utc_and_nothing_is_named_received_at(self):
        reading = _reading([UNIFIED_EVENT])
        self.assertEqual(reading["read_at"], "2026-09-19T23:10:04.123Z")
        self.assertNotIn("received_at", json.dumps(reading))
        self.assertEqual(reading["schema"], ur.SCHEMA)
        self.assertEqual(reading["repo"], "dreadnought-foundry/portico")

    def test_the_body_declares_no_source_or_event(self):
        record = _reading([UNIFIED_EVENT])["record"]
        self.assertEqual(record["role"], "body_raw")
        self.assertNotIn("source", record)
        self.assertNotIn("event", record)


class RunIdentity(unittest.TestCase):
    def test_the_card_comes_from_the_agent_branch(self):
        env = dict(RUN_ENV, GITHUB_HEAD_REF="agent/DRE-4338-claude-usage-reading")
        self.assertEqual(_reading([UNIFIED_EVENT], env=env)["card"], "DRE-4338")

    def test_an_explicit_card_wins(self):
        env = dict(RUN_ENV, GITHUB_HEAD_REF="agent/DRE-1-x")
        self.assertEqual(_reading([UNIFIED_EVENT], env=env, card="DRE-4338")["card"], "DRE-4338")

    def test_any_other_ref_gives_null(self):
        for ref in ("main", "fix/DRE-12-thing", "dependabot/npm/foo", "repair/DRE-3-x"):
            env = dict(RUN_ENV, GITHUB_HEAD_REF=ref)
            self.assertIsNone(_reading([UNIFIED_EVENT], env=env)["card"], ref)

    def test_the_account_is_never_attributed_and_the_auth_mode_is_carried(self):
        reading = _reading([UNIFIED_EVENT])
        self.assertIs(reading["account"]["attributed"], False)
        self.assertEqual(reading["run"]["auth_mode"], "subscription")
        self.assertIsNone(_reading([UNIFIED_EVENT], env={})["run"]["auth_mode"])

    def test_the_run_url_names_the_attempt(self):
        run = _reading([UNIFIED_EVENT])["run"]
        self.assertEqual(run["url"],
                         "https://github.com/dreadnought-foundry/portico/actions/runs/35413054438/attempts/1")
        self.assertEqual(run["workflow"], "Agent Task")
        self.assertEqual(run["job"], "execute")


# --------------------------------------------------------------------------- #
# The summary line                                                             #
# --------------------------------------------------------------------------- #

class SummaryLine(unittest.TestCase):
    def test_it_names_each_window_and_its_reset_in_pacific_time(self):
        line = ur.summary_line(_reading([UNIFIED_EVENT]))
        self.assertIn("five_hour 42%", line)
        self.assertIn("seven_day 63%", line)
        self.assertIn("2026-09-19 18:00 PT", line)   # 1789866000 = 01:00Z = 18:00 PDT
        self.assertIn("2026-09-23 08:00 PT", line)   # 1790175600 = 15:00Z = 08:00 PDT
        self.assertIn("status allowed", line)
        self.assertIn("account unattributed", line)
        self.assertNotIn("Z", line.split("PT")[0].split("resets")[-1])

    def test_it_says_not_reported(self):
        line = ur.summary_line(_reading([], reason=ur.REASON_NO_EVENT))
        self.assertTrue(line.startswith("Claude usage: not reported"), line)
        self.assertIn(ur.REASON_NO_EVENT, line)


# --------------------------------------------------------------------------- #
# The wiring                                                                   #
# --------------------------------------------------------------------------- #

CLAUDE_ACTION = "anthropics/claude-code-action@"
UPLOAD = re.compile(r"^actions/upload-artifact@([0-9a-f]{40})\b")

# Each workflow that keeps a working log, its job, the gate its emit step must carry so a run
# that never reached a model uploads nothing, and the execution file that step
# must read — the RESOLVED last attempt's, never attempt 1's. That last one is
# the only input that decides WHICH run the reading describes (DRE-4108 is the
# regression it exists to prevent), so it is pinned here rather than asserted
# in a workflow comment nothing executes.
WIRED = {
    "agent-task.yml": ("execute", ("steps.gate.outputs.bounced != 'true'",
                                   "steps.dedupe.outputs.skip != 'true'"),
                       "steps.claude_result.outputs.execution_file"),
    "qa-review.yml": ("review", ("steps.decide.outputs.review == 'true'",
                                 "steps.size.outputs.strategy != 'oversized'"),
                      "steps.critic_retry.outputs.execution_file || "
                      "steps.critic.outputs.execution_file"),
    "agent-fix.yml": ("fix", ("steps.pr.outputs.go == 'true'",
                              "steps.unfixable.outputs.escalate != 'true'"),
                      "steps.claude.outputs.execution_file"),
    "proof-task.yml": ("execute", (),
                       "steps.claude_result.outputs.execution_file"),
    # DRE-13154. Skipped only when NO Claude step ran, so the gate names every
    # one of them — `test_a_gate_on_outcomes_names_every_claude_step`.
    "plan.yml": ("plan", ("steps.claude.outcome != 'skipped'",),
                 "steps.plan_done.outputs.execution_file || "
                 "steps.claude.outputs.execution_file"),
    "medic.yml": ("diagnose", ("steps.claude.outcome != 'skipped'",),
                  "steps.claude.outputs.execution_file"),
    "red-main-repair.yml": ("repair", ("steps.claude.outcome != 'skipped'",),
                            "steps.claude.outputs.execution_file"),
    "verify.yml": ("verify", ("steps.verifier.outcome != 'skipped'",
                              "steps.verifier_retry.outcome != 'skipped'"),
                   "steps.verifier_retry.outputs.execution_file || "
                   "steps.verifier.outputs.execution_file"),
}

#: The ones whose gate is written on the Claude steps' own outcomes.
GATED_ON_OUTCOMES = ("plan.yml", "medic.yml", "red-main-repair.yml", "verify.yml")


def _job_steps(name, job):
    doc = yaml.safe_load((WORKFLOWS / name).read_text())
    return doc["jobs"][job]["steps"]


def _reading_problems(steps):
    """Why a job's steps do not write AND upload one reading; empty when they
    do. The emit step is also the upload to the store: the script puts what it
    writes (`TheUpload`), over the OIDC login the working log beside it uses."""
    emits = [i for i, s in enumerate(steps)
             if re.search(r"/scripts/usage_reading\.py emit\b", s.get("run") or "")]
    if len(emits) != 1:
        return [f"{len(emits)} steps write a reading, not one"]
    i, problems = emits[0], []
    if "always()" not in str(steps[i].get("if")):
        problems.append("a run that died writes no reading")
    kept = steps[i + 1] if i + 1 < len(steps) else {}
    if not UPLOAD.match(str(kept.get("uses", ""))) or \
            "steps.usage.outputs.path" not in str((kept.get("with") or {}).get("path")):
        problems.append("the reading is not kept as a download")
    return problems


class EveryCountedWorkflowWritesAReading(unittest.TestCase):
    """The month is built from the runs whose working log reaches the store, and
    one of those with no account holds the whole month back."""

    def test_every_workflow_that_keeps_a_working_log_writes_and_uploads_one(self):
        problems = {name: found for name, job in sorted(UPLOADS)
                    if (found := _reading_problems(_job_steps(name, job)))}
        self.assertEqual(problems, {})

    def test_the_wiring_checks_below_cover_the_same_workflows(self):
        self.assertEqual({(name, row[0]) for name, row in WIRED.items()}, set(UPLOADS))

    def test_the_check_fails_when_a_workflow_loses_either_step(self):
        steps = _job_steps("agent-task.yml", "execute")
        i = next(i for i, s in enumerate(steps) if s.get("id") == "usage")
        self.assertEqual(_reading_problems(steps), [])
        self.assertTrue(_reading_problems(steps[:i] + steps[i + 1:]))
        self.assertTrue(_reading_problems(steps[:i + 1] + steps[i + 2:]))


class Wiring(unittest.TestCase):
    def _emit_and_upload(self, name):
        job = WIRED[name][0]
        steps = _job_steps(name, job)
        emit = [i for i, s in enumerate(steps)
                if "usage_reading.py emit" in (s.get("run") or "")]
        self.assertEqual(len(emit), 1, f"{name}: exactly one emit step")
        i = emit[0]
        self.assertLess(i + 1, len(steps), f"{name}: the upload follows the emit step")
        return steps, i

    def test_the_emit_step_follows_the_last_claude_step(self):
        for name in WIRED:
            steps, i = self._emit_and_upload(name)
            last_claude = max(j for j, s in enumerate(steps)
                              if str(s.get("uses", "")).startswith(CLAUDE_ACTION))
            self.assertGreater(i, last_claude, name)

    def test_the_emit_step_reads_the_resolved_last_attempts_execution_file(self):
        # The step that decides which run the reading describes. Every one of
        # these workflows runs its agent twice on a retry, both attempts write
        # the same default path, and only the resolved output names the file
        # the result gate itself read — point this at attempt 1 and every
        # saved reading silently describes the wrong run (DRE-4108).
        for name in WIRED:
            steps, i = self._emit_and_upload(name)
            expression = WIRED[name][2]
            self.assertEqual(steps[i].get("env", {}).get("CLAUDE_EXECUTION_FILE"),
                             "${{ " + expression + " }}", name)

    def test_a_gate_on_outcomes_names_every_claude_step(self):
        # Any one of them running is a run that counts, plan.yml's thirteen
        # included; one left out is a counted run with no account.
        for name in GATED_ON_OUTCOMES:
            steps, i = self._emit_and_upload(name)
            ids = [s["id"] for s in steps
                   if str(s.get("uses", "")).startswith(CLAUDE_ACTION)]
            self.assertTrue(ids, name)
            ran = " || ".join(f"steps.{step}.outcome != 'skipped'" for step in ids)
            gate = f"always() && ({ran})" if len(ids) > 1 else f"always() && {ran}"
            self.assertEqual(" ".join(str(steps[i]["if"]).split()), gate, name)

    def test_the_new_readings_read_the_death_receipts_execution_file(self):
        for name in GATED_ON_OUTCOMES:
            steps, i = self._emit_and_upload(name)
            receipt = next(s for s in steps
                           if s.get("name") == "Keep the run's death-cause receipt")
            self.assertEqual(steps[i]["env"]["CLAUDE_EXECUTION_FILE"],
                             receipt["env"]["CLAUDE_EXECUTION_FILE"], name)
            self.assertEqual(steps[i]["env"].get("CARD"), receipt["env"].get("CARD"), name)

    def test_the_emit_step_never_fails_the_job_and_runs_on_every_outcome(self):
        for name, (_, gate, _expression) in WIRED.items():
            steps, i = self._emit_and_upload(name)
            step = steps[i]
            self.assertIs(step.get("continue-on-error"), True, name)
            self.assertIn("always()", str(step.get("if")), name)
            for conjunct in gate:
                self.assertIn(conjunct, str(step.get("if")), f"{name}: {conjunct}")
            self.assertNotIn("${{", step["run"], f"{name}: substitutions go in env:")

    def test_the_emit_step_is_handed_the_token_the_claude_step_used(self):
        # DRE-12117. The same expression the job's own Claude steps sign in
        # with, so the fingerprint is of the credential the run really spent,
        # and only through `env:` — in the script text it would be spliced
        # into the shell source.
        for name in WIRED:
            steps, i = self._emit_and_upload(name)
            used = {s["with"]["claude_code_oauth_token"] for s in steps
                    if str(s.get("uses", "")).startswith(CLAUDE_ACTION)}
            self.assertEqual(len(used), 1, name)
            env = steps[i].get("env", {})
            self.assertEqual(env.get("CLAUDE_CODE_OAUTH_TOKEN"), used.pop(), name)
            self.assertIn("secrets.CLAUDE_CODE_OAUTH_TOKEN",
                          env["CLAUDE_CODE_OAUTH_TOKEN"], name)
            self.assertEqual(env.get("CLAUDE_AUTH_MODE"),
                             "${{ vars.CLAUDE_AUTH_MODE }}", name)
            self.assertNotIn("CLAUDE_CODE_OAUTH_TOKEN", steps[i]["run"], name)
            self.assertNotIn("secrets.", steps[i]["run"], name)

    def test_the_comment_above_the_emit_step_describes_the_fingerprint(self):
        for name in WIRED:
            before = (WORKFLOWS / name).read_text().split("usage_reading.py emit")[0]
            comment = re.sub(r"\s*#\s*", " ", before[before.rindex("OWN USAGE READING"):])
            self.assertIn("credential_fp", comment, name)
            self.assertIn("same sign-in", comment, name)
            self.assertNotIn("names no account or credential", comment, name)

    def test_the_upload_is_pinned_named_per_attempt_and_kept_90_days(self):
        shas = set()
        for name in WIRED:
            steps, i = self._emit_and_upload(name)
            upload = steps[i + 1]
            found = UPLOAD.match(str(upload.get("uses", "")))
            self.assertIsNotNone(found, f"{name}: upload-artifact at a 40-char sha")
            shas.add(found.group(1))
            self.assertIn("github.run_attempt", str(upload["with"]["name"]), name)
            self.assertEqual(upload["with"]["retention-days"], 90, name)
            self.assertIn("always()", str(upload.get("if")), name)
            self.assertIs(upload.get("continue-on-error"), True, name)
        self.assertEqual(len(shas), 1, "one upload-artifact pin across them all")
        agent_task = (WORKFLOWS / "agent-task.yml").read_text()
        self.assertIn(f"actions/upload-artifact@{shas.pop()}", agent_task)


if __name__ == "__main__":
    unittest.main()
