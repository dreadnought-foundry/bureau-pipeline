"""RED-first (DRE-10667): the medic tells a revoked credential apart from a
rate limit.

On 2026-12-14 between 7:17 and 7:25 AM PT seven QA Review runs on
DeltaSolv/deltasolv died because the Claude credential had been revoked: each
ended with HTTP 401 "OAuth token revoked", and none recorded a rate-limit event
(runs 49319194098 and 49319477836 among them). For two of them the medic's
`backoff` job told card DRE-10557 the code reviewer was "temporarily
unavailable (an infrastructure rate-limit)" and that no action was needed. In
the same minutes the critic's own notice said, correctly, that the credential
was refused and read as `revoked`.

Why the medic got it wrong: the critic's result gate prints the run's record
into the log under `execution_result.FAILURE_HEADER`, and that record said
`api_error_status: 401` and "Failed to authenticate: OAuth token revoked.". The
classifier's credential reading knew only the older vendor sentence
(`Failed to authenticate. API Error: 401`) and the record's sub-second shape,
so it found nothing, and the critic's neutral marker in the same log made the
run a `critic_infra_crash` — the class whose note is the rate-limit literal.

What this file pins, reading the same record `death_cause.py` reads:

  1. a log carrying that record, with no rate-limit event, classifies as the
     refused credential and never as a rate limit;
  2. a log with a real rate-limit event still classifies as one;
  3. the note the medic posts for the refused credential names the credential
     and says neither "rate-limit" nor "No action needed".

Run: cd bureau-pipeline && python3 -m pytest tests/test_medic_revoked_credential.py -v
"""

from __future__ import annotations

import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")

import death_cause  # noqa: E402
import execution_result  # noqa: E402
import medic_classify  # noqa: E402
import reviewer_environment as renv  # noqa: E402
from test_medic_environment_hold import (  # noqa: E402
    NATIVE_BINARY_LOG,
    RUN_URL,
    SHA,
    _payload,
    classify,
    fired_jobs,
    run_step,
)

QA_REVIEW = "QA Review (reusable)"

# `job<TAB>step<TAB><ISO timestamp> <content>`, what `gh run view --log-failed`
# writes into /tmp/medic-log.txt.
PREFIX = "qa-review\tReview the pull request\t2026-12-14T15:18:41.0000000Z "

# The neutral line qa-review posts and echoes on every could-not-run branch.
# It is in every one of these logs, which is exactly why a reading that misses
# the credential falls through to `critic_infra_crash`.
NEUTRAL_LINE = (
    f"🔎 {medic_classify.CRITIC_NEUTRAL_MARKER} — re-review needed, this is "
    "NOT a code rejection."
)

# The record as the critic's result gate saw it on 2026-12-14: refused with
# HTTP 401 "OAuth token revoked", and nothing about a rate limit. Only the
# status and the sentence were recorded, so nothing else is invented here.
REVOKED_RECORD = {
    "type": "result",
    "subtype": "error_during_execution",
    "is_error": True,
    "api_error_status": 401,
    "result": "Failed to authenticate: OAuth token revoked.",
}

# A real rate-limit event on the record: a 429 naming the account's limit.
THROTTLED_RECORD = {
    "type": "result",
    "subtype": "error_during_execution",
    "is_error": True,
    "api_error_status": 429,
    "result": (
        'API Error: 429 {"type":"error","error":{"type":"rate_limit_error",'
        '"message":"This request would exceed your account\'s rate limit."}}'
    ),
}


def _gate_lines(record: dict) -> list[str]:
    """The lines the critic's result gate prints for this record — the real
    printer, so the fixture is the shape the medic actually reads."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        execution_result.print_failure_detail(record, "critic result gate")
    return out.getvalue().splitlines()


def _log(*lines: str) -> str:
    return "".join(f"{PREFIX}{line}\n" for line in lines)


def _review_log(record: dict) -> str:
    return _log(
        "Run anthropics/claude-code-action@v1",
        *_gate_lines(record),
        NEUTRAL_LINE,
        "##[error]Process completed with exit code 1.",
    )


REVOKED_LOG = _review_log(REVOKED_RECORD)
THROTTLED_LOG = _review_log(THROTTLED_RECORD)
GITHUB_RATE_LIMIT_LOG = _log(
    "API rate limit exceeded for installation ID 12345",
    NEUTRAL_LINE,
    "##[error]Process completed with exit code 1.",
)


class TheFixtureIsTheRunTest(unittest.TestCase):
    """The fixture is what it says it is, read by the module that owns the
    answer — so the tests below are about the medic, not about the fixture."""

    def test_the_log_carries_the_record_under_the_failure_header(self):
        self.assertIn(execution_result.FAILURE_HEADER, REVOKED_LOG)
        self.assertIn("api_error_status: 401", REVOKED_LOG)
        self.assertIn("OAuth token revoked", REVOKED_LOG)

    def test_death_cause_reads_the_record_in_the_log_as_revoked(self):
        record = renv.execution_record(REVOKED_LOG)
        self.assertEqual(death_cause.cause(record), death_cause.REVOKED)

    def test_the_log_records_no_rate_limit_event(self):
        self.assertNotRegex(REVOKED_LOG.lower(), r"rate[ _-]?limit|429")

    def test_the_throttled_fixture_is_a_real_rate_limit(self):
        record = renv.execution_record(THROTTLED_LOG)
        self.assertEqual(death_cause.cause(record), death_cause.THROTTLED)


class RevokedCredentialIsNotARateLimitTest(unittest.TestCase):
    """AC 1: HTTP 401 "OAuth token revoked", no rate-limit event — a refused
    credential, never a rate limit."""

    @classmethod
    def setUpClass(cls):
        cls.outputs = classify(QA_REVIEW, REVOKED_LOG)

    def test_it_is_never_the_rate_limit_class(self):
        self.assertNotEqual(self.outputs["class"], "critic_infra_crash")
        self.assertNotEqual(
            medic_classify.classify(QA_REVIEW, REVOKED_LOG), "critic_infra_crash"
        )

    def test_it_is_the_refused_credential(self):
        self.assertEqual(self.outputs["class"], "environment_crash")
        self.assertEqual(self.outputs["signature"], "credential-refused")
        self.assertEqual(
            self.outputs["check"], renv.by_slug("credential-refused").check
        )

    def test_the_detector_names_the_credential(self):
        found = renv.detect(REVOKED_LOG)
        self.assertIsNotNone(found)
        self.assertEqual(found.slug, "credential-refused")

    def test_the_review_still_is_neither_rerun_nor_diagnosed(self):
        # The DRE-1921 gate is unchanged: a crashed review is not re-run into
        # the same wall, and no diagnosis agent dies on it too.
        fired, outputs = fired_jobs(
            workflow_name=QA_REVIEW, log_text=REVOKED_LOG, attempt=1,
        )
        self.assertEqual(outputs["infra_crash"], "true")
        self.assertEqual(fired, {"classify", "backoff"})

    def test_a_bare_401_on_the_record_is_the_credential_too(self):
        # "A 401 … is never written as a rate limit": the status is the
        # action's own field, not prose, and an explicit 401 is the credential.
        log = _review_log({
            "type": "result",
            "subtype": "error_during_execution",
            "is_error": True,
            "api_error_status": 401,
            "result": "Unauthorized",
        })
        self.assertEqual(classify(QA_REVIEW, log)["signature"], "credential-refused")

    def test_a_401_mentioned_in_prose_is_not_read(self):
        # Only the record's own `api_error_status` field counts: a line that
        # merely says 401 and "revoked" outside the gate's block is prose.
        log = _log(
            "The card says the run ended with HTTP 401 OAuth token revoked.",
            NEUTRAL_LINE,
        )
        self.assertIsNone(renv.detect(log))


class ARealRateLimitIsStillOneTest(unittest.TestCase):
    """AC 2: a real rate-limit event is still classified as a rate limit."""

    def test_github_s_rate_limit_is_still_the_rate_limit_class(self):
        outputs = classify(QA_REVIEW, GITHUB_RATE_LIMIT_LOG)
        self.assertEqual(outputs["class"], "critic_infra_crash")
        self.assertEqual(outputs["signature"], "")

    def test_the_account_s_429_is_still_the_rate_limit_class(self):
        outputs = classify(QA_REVIEW, THROTTLED_LOG)
        self.assertEqual(outputs["class"], "critic_infra_crash")
        self.assertEqual(outputs["signature"], "")


class TheMedicsCommentNamesTheCredentialTest(unittest.TestCase):
    """AC 3: the comment for a revoked credential names that cause and does not
    say "No action needed". The classifier's real outputs, through the real
    `backoff` step, and the note that step posts."""

    @classmethod
    def setUpClass(cls):
        cls.outputs = classify(QA_REVIEW, REVOKED_LOG)
        cls.result = run_step("backoff", _payload(**{
            "github.event.workflow_run.name": QA_REVIEW,
            "needs.classify.outputs.class": cls.outputs["class"],
            "needs.classify.outputs.signature": cls.outputs["signature"],
            "needs.classify.outputs.check": cls.outputs["check"],
            "needs.classify.outputs.meaning": cls.outputs["meaning"],
        }))

    def test_the_step_posts_the_credential_note_and_not_the_literal(self):
        self.assertEqual(self.result["rc"], 0, self.result["text"])
        notes = [c for c in self.result["calls"] if "reviewer_environment.py note" in c]
        self.assertEqual(len(notes), 1, self.result["calls"])
        self.assertIn("--signature credential-refused", notes[0])
        self.assertEqual(
            [c for c in self.result["calls"] if "linear_ops.py comment" in c], [],
            "the rate-limit literal must not post for a refused credential",
        )

    def test_the_note_names_the_revoked_credential(self):
        note = renv.evidence_note(
            renv.by_slug(self.outputs["signature"]), SHA, RUN_URL
        )
        self.assertTrue(note.startswith(renv.CRITIC_UNAVAILABLE_MARKER), note)
        self.assertIn("credential", note)
        self.assertIn("revoked", note)
        self.assertIn(renv.by_slug("credential-refused").check, note)

    def test_the_note_neither_blames_a_rate_limit_nor_says_no_action(self):
        note = renv.evidence_note(
            renv.by_slug(self.outputs["signature"]), SHA, RUN_URL
        )
        self.assertNotIn("rate-limit", note.lower())
        self.assertNotIn("rate limit", note.lower())
        self.assertNotIn("no action needed", note.lower())


def _classify_stderr(workflow: str, log_text: str) -> str:
    """What `medic_classify.main` writes to stderr for this log — the line an
    operator reads in the medic's own run log."""
    with tempfile.TemporaryDirectory() as raw:
        path = Path(raw) / "medic-log.txt"
        path.write_text(log_text, encoding="utf-8")
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()):
            with contextlib.redirect_stderr(err):
                rc = medic_classify.main([workflow, str(path)])
    assert rc == 0, "a classifier never fails its caller"
    return err.getvalue()


class TheClassifiersLogLineNamesTheCredentialTest(unittest.TestCase):
    """The classifier's own log line, both arms of it: a refused credential is
    not told it is "not the critic's credential", and every other environment
    signature still is."""

    def test_a_refused_credential_says_it_is_not_a_rate_limit(self):
        err = _classify_stderr(QA_REVIEW, REVOKED_LOG)
        self.assertIn("ENVIRONMENT CRASH", err)
        self.assertIn("credential-refused", err)
        self.assertIn("Not a rate limit and not a code rejection", err)
        self.assertNotIn("Not the critic's credential", err)

    def test_any_other_signature_still_says_it_is_not_the_credential(self):
        err = _classify_stderr(QA_REVIEW, NATIVE_BINARY_LOG)
        self.assertIn("ENVIRONMENT CRASH", err)
        self.assertIn("native-binary-missing", err)
        self.assertIn(
            "Not the critic's credential and not a code rejection", err
        )
        self.assertNotIn("Not a rate limit", err)


if __name__ == "__main__":
    unittest.main()
