"""RED-first: an expired or refused Claude sign-in is a fleet wait, never a
strike against the card (DRE-9347).

On 2026-11-30 DRE-9331's first three builds died on `Failed to authenticate.
API Error: 401 OAuth access token has expired`, each counted as a strike, and
the third parked the card with `needs-human` for the dead-run cap. The card had
done nothing wrong — the fleet's sign-in had. `vendor_wait.kind` named only
`rotation` and `vendor-transient`, and `credential_rotation.in_execution`
leaves an `expired` 401 alone on purpose, so that death fell to `dead_run.py
decide --is-error`: a strike spent and a model switched.

What this file pins:

  1. **The reader.** A dead run whose result record (read through the
     whitelist) is a 401 or 403 saying `OAuth access token has expired`,
     `Failed to authenticate`, `invalid_grant` or `authentication_error`, and
     that `rotation` did not claim, reads `sign-in` — a member of `KINDS`.
  2. **The others are unchanged.** A `revoked` 401 still reads `rotation`, a
     529 `vendor-transient`, and a death with no 401/403 None.
  3. **The report script.** A `sign-in` kind reaches `decide` as `--wait-kind
     sign-in`, never with `--is-error` or `--error-model`.
  4. **The decision.** `wait_death("sign-in", …)` is a build-stage
     `LimitDeath` whose reset is the run's end, and `decide` answers `limit`.
  5. **The cap.** Two `kind=sign-in` build markers in a row count 2, and the
     third sign-in death is a strike with the waited-out sentence.
  6. **End to end.** One sign-in death on a card with no prior waits spends no
     `dead-run-requeue`, posts a `kind=sign-in` marker and parks nothing.

Run: cd bureau-pipeline && python3 -m pytest tests/test_sign_in_wait.py -v
"""

from __future__ import annotations

import json
import os
import sys
import unittest
from datetime import UTC, datetime
from pathlib import Path

import pytest

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS.parent / "scripts"))
sys.path.insert(0, str(TESTS))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/agent-bureau")
os.environ.setdefault("REPO_SLUG", "agent-bureau")
os.environ.setdefault("GH_TOKEN", "x")

import dead_run  # noqa: E402, RUF100
import vendor_wait  # noqa: E402, RUF100
from test_report_agent_result_wait import CARD, RUN_ID, Run  # noqa: E402, RUF100

RUN = "34990000047"
NOW = "2026-11-30T18:00:00Z"
END = datetime(2026, 11, 30, 18, 0, tzinfo=UTC)
MODEL = "claude-opus-5-5"
#: The sentence a capped wait adds to the strike's receipt (DRE-7801).
SENTENCE = "waited twice in a row on a vendor or renewal refusal"


def _record(**fields) -> dict:
    """A result record as the action writes it: the one-turn, $0 death."""
    base = {"type": "result", "subtype": "success", "is_error": True,
            "num_turns": 1, "total_cost_usd": 0}
    base.update(fields)
    return base


#: The `quote` DRE-9331's death receipt recorded on 2026-11-30.
DRE_9331_QUOTE = "Failed to authenticate. API Error: 401 OAuth access token has expired"
DRE_9331 = _record(api_error_status=401, result=DRE_9331_QUOTE)

#: The same refusal, each signature on its own, on a 401 and on a 403.
SIGN_IN_CASES = {
    "expired token, no status field": _record(
        result="API Error: 401 OAuth access token has expired"),
    "failed to authenticate": _record(
        api_error_status=401, result="Failed to authenticate. API Error: 401"),
    "invalid_grant": _record(
        api_error_status=401,
        result='API Error: 401 {"error":"invalid_grant","error_description":"refresh token"}'),
    "authentication_error on a 401": _record(
        api_error_status=401,
        result=('API Error: 401 {"type":"error","error":'
                '{"type":"authentication_error","message":"Invalid bearer token"}}')),
    "authentication_error on a 403": _record(
        api_error_status=403,
        result=('API Error: 403 {"type":"error","error":'
                '{"type":"authentication_error","message":"OAuth token refused"}}')),
    "status written as a string": _record(
        api_error_status="403", result="Failed to authenticate."),
}

REVOKED_401 = _record(
    api_error_status=401,
    result="Failed to authenticate. API Error: 401 OAuth access token has been revoked",
)
OVERLOADED_529 = _record(
    api_error_status=529,
    result=('API Error: 529 {"type":"error","error":'
            '{"type":"overloaded_error","message":"Overloaded"}}'),
)

#: Deaths carrying a sign-in word with no 401/403 — none is a sign-in.
NO_401_CASES = {
    "a 400 that says authentication_error": _record(
        api_error_status=400,
        result='API Error: 400 {"type":"error","error":{"type":"authentication_error"}}'),
    "a 429 that says Failed to authenticate": _record(
        api_error_status=429, result="API Error: 429 Failed to authenticate"),
    "no status and no API Error at all": _record(
        result="the agent wrote: Failed to authenticate, invalid_grant"),
    "a 403 permission_error": _record(
        api_error_status=403,
        result=('API Error: 403 {"type":"error","error":'
                '{"type":"permission_error","message":"Request not allowed"}}')),
}


# --------------------------------------------------------------------------
# 1. the reader names the sign-in
# --------------------------------------------------------------------------

def test_dre_9331s_death_reads_sign_in():
    """The acceptance case: red today, when the reader answers None."""
    assert vendor_wait.kind([DRE_9331]) == "sign-in"
    assert vendor_wait.kind(DRE_9331) == "sign-in"


def test_sign_in_is_the_contract_string_and_a_member_of_kinds():
    assert vendor_wait.SIGN_IN == "sign-in"
    assert vendor_wait.SIGN_IN in vendor_wait.KINDS
    assert vendor_wait.ROTATION in vendor_wait.KINDS
    assert vendor_wait.VENDOR_TRANSIENT in vendor_wait.KINDS


@pytest.mark.parametrize("name", sorted(SIGN_IN_CASES))
def test_each_sign_in_signature_reads_sign_in(name):
    assert vendor_wait.kind([SIGN_IN_CASES[name]]) == "sign-in"


def test_the_cli_prints_sign_in(tmp_path, capsys):
    path = tmp_path / "execution.json"
    path.write_text(json.dumps([DRE_9331]), encoding="utf-8")
    assert vendor_wait.main(["kind", str(path)]) == 0
    assert capsys.readouterr().out.strip() == "sign-in"


def test_a_run_that_did_not_die_is_no_sign_in():
    assert vendor_wait.kind([DRE_9331 | {"is_error": False}]) is None


def test_the_sign_in_is_read_only_off_the_whitelisted_fields():
    """A 401 with the refusal only in a field off the whitelist is not one."""
    record = _record(api_error_status=401, result="API Error: 401",
                     error="authentication_error", message=DRE_9331_QUOTE)
    assert vendor_wait.kind([record]) is None


def test_a_sign_in_quoted_in_the_transcript_is_not_the_run_dying_on_one():
    turn = {"type": "assistant", "api_error_status": 401,
            "message": {"content": DRE_9331_QUOTE}}
    died = _record(api_error_status=400, result="API Error: 400 bad request")
    assert vendor_wait.kind([turn, died]) is None


# --------------------------------------------------------------------------
# 2. the other two kinds, and None, are unchanged
# --------------------------------------------------------------------------

def test_a_revoked_401_still_reads_rotation_though_it_failed_to_authenticate():
    assert vendor_wait.kind([REVOKED_401]) == "rotation"


def test_a_529_still_reads_vendor_transient():
    assert vendor_wait.kind([OVERLOADED_529]) == "vendor-transient"


@pytest.mark.parametrize("name", sorted(NO_401_CASES))
def test_a_death_with_no_401_or_403_still_reads_none(name):
    assert vendor_wait.kind([NO_401_CASES[name]]) is None


# --------------------------------------------------------------------------
# 3. the report script passes the wait
# --------------------------------------------------------------------------

class TheReportScriptPassesASignInAsAWait(unittest.TestCase):

    def test_a_sign_in_kind_reaches_decide_as_a_wait_with_no_strike(self):
        run = Run(self, STUB_KIND="sign-in")
        decide = run.decide(self)
        self.assertEqual(run.wait_call("sign-in"), decide["args"])
        self.assertIn("--wait-kind", decide["args"])
        self.assertNotIn("--is-error", decide["args"])
        self.assertNotIn("--error-model", decide["args"])


# --------------------------------------------------------------------------
# 4. the decision
# --------------------------------------------------------------------------

def test_wait_death_gives_a_sign_in_the_runs_end_as_its_reset():
    wait = dead_run.wait_death("sign-in", RUN, END)
    assert wait == dead_run.LimitDeath(kind="sign-in", stage="build",
                                       reset=END, run_id=RUN)


def _decide(*args: str, capsys) -> list[str]:
    assert dead_run.main(["decide", *args]) == 0
    return capsys.readouterr().out.splitlines()


def test_decide_with_a_sign_in_wait_answers_limit_with_a_sign_in_marker(capsys):
    out = _decide("0", "--wait-kind", "sign-in", "--run-id", RUN, "--now", NOW,
                  capsys=capsys)
    assert out[0] == "limit"
    body = "\n".join(out[2:])
    marker = dead_run.parse_limit_marker(body)
    assert marker["kind"] == "sign-in"
    assert marker["stage"] == "build"
    assert marker["reset"] == END
    assert marker["run"] == RUN
    assert dead_run.DEAD_TAG not in body
    assert dead_run.ERROR_MARKER_PREFIX not in body
    assert "sign-in" in body.split("\n\n", 1)[1].lower()


# --------------------------------------------------------------------------
# 5. the cap bounds it
# --------------------------------------------------------------------------

def _sign_in_marker() -> str:
    return dead_run.decide(0, limit=dead_run.wait_death("sign-in", RUN, END)).comments[0]


def test_two_sign_in_markers_in_a_row_count_two():
    bodies = [_sign_in_marker(), "⏳ 1/5 plan", _sign_in_marker()]
    assert [dead_run.parse_limit_marker(b)["kind"] for b in (bodies[0], bodies[2])] == \
        ["sign-in", "sign-in"]
    assert dead_run.waits_in_a_row(bodies) == 2


def test_a_third_sign_in_death_in_a_row_is_a_strike_with_the_waited_out_sentence(
        tmp_path, capsys):
    thread = tmp_path / "comments.json"
    thread.write_text(json.dumps([_sign_in_marker(), _sign_in_marker()]), encoding="utf-8")
    out = _decide("0", "--comments-file", str(thread), "--wait-kind", "sign-in",
                  "--run-id", RUN, "--now", NOW, capsys=capsys)
    assert out[0] == "requeue"
    body = "\n".join(out[2:])
    assert out[2].startswith(f"🪦 {dead_run.DEAD_TAG}:")
    assert dead_run.LIMIT_MARK not in body
    assert SENTENCE in body


# --------------------------------------------------------------------------
# 6. end to end: the real reader, the real decision
# --------------------------------------------------------------------------

class OneSignInDeathEndToEnd(unittest.TestCase):

    def test_spends_no_strike_posts_the_marker_and_parks_nothing(self):
        run = Run(self, record=DRE_9331, reader="real", stub_decide=False)
        posted = [e["args"][2] for e in run.calls("linear_ops", "comment")]
        self.assertEqual(1, len(posted), posted)
        self.assertEqual(0, dead_run.count_of(posted, dead_run.DEAD_TAG))
        first = posted[0].split("\n", 1)[0]
        self.assertTrue(first.startswith(dead_run.LIMIT_MARK), first)
        self.assertIn("kind=sign-in stage=build", first)
        self.assertIn(f"run={RUN_ID}", first)
        self.assertNotIn("model-error:", posted[0])
        # nothing moved, nothing labeled, nothing parked
        moved = [e["args"] for e in run.journal if e["tool"] == "linear_ops"
                 and e["args"][0] in ("state", "advance", "park", "label")]
        self.assertEqual([], moved)
        self.assertNotIn(dead_run.HOLD_LABEL, json.dumps(run.journal))
        self.assertEqual(CARD, run.calls("linear_ops", "comment")[0]["args"][1])


if __name__ == "__main__":
    unittest.main()
