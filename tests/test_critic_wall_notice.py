"""DRE-6701: when the reviewer cannot run, its notice names the wall it hit.

agent-bureau PR #3363, QA Review run 37713749781. Attempt 1's log printed
`api_error_status: 429` at 18:37 PT; the notice posted at 18:39 PT said

    The adversarial reviewer crashed twice (startup/auth failure, no
    inference) … an instant, one-turn, $0 run IS the stale-credential
    signature …

and the retry at 18:50 PT reviewed the pull request. A rate limit clears by
itself; the sentence sent its reader to rotate a token that was fine. 21
notices carried that sentence between 2026-10-01 and the card.

The reader that tells the walls apart already existed — `death_cause.py`
(DRE-4129) answers `throttled`, `capped` or `revoked` — and nothing on the
reviewer's path asked it. These tests run the REAL gate over an execution
record, feed its outputs to the REAL notice script and the REAL `Fail if
critic never really ran` shell through the env the workflow itself declares,
and read what each one says.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import test_qa_review_no_verdict_message as harness  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
QA_REVIEW = ROOT / ".github" / "workflows" / "qa-review.yml"
FIXTURES = ROOT / "tests" / "fixtures"
sys.path.insert(0, str(ROOT / "scripts"))

import step_shell  # noqa: E402
import death_cause  # noqa: E402

# The account's rate limit, as death_cause's own suite spells it.
RATE_LIMITED = {
    "type": "result",
    "subtype": "error_during_execution",
    "is_error": True,
    "num_turns": 1,
    "total_cost_usd": 0,
    "api_error_status": 429,
    "result": (
        'API Error: 429 {"type":"error","error":{"type":"rate_limit_error",'
        '"message":"This request would exceed your account\'s rate limit. '
        'Please try again later."}}'
    ),
}

# The credential refused: a 401 that carries an authentication signature.
REVOKED = {
    "type": "result",
    "subtype": "error_during_execution",
    "is_error": True,
    "num_turns": 1,
    "total_cost_usd": 0,
    "api_error_status": 401,
    "result": (
        'API Error: 401 {"type":"error","error":{"type":'
        '"authentication_error","message":"OAuth token has been revoked"}}'
    ),
}

# A death no wall signature explains: a 500 with nothing else to go on.
UNREADABLE = {
    "type": "result",
    "subtype": "error_during_execution",
    "is_error": True,
    "num_turns": 1,
    "total_cost_usd": 0,
    "api_error_status": 500,
    "result": "API Error: 500 Internal server error",
}


def _fixture(name: str):
    return json.loads((FIXTURES / name).read_text())


# The account's usage wall, saved from a real record: a 429 that says
# "resets 8:30pm (UTC)". death_cause reads it `capped`, not `throttled`.
CAPPED = _fixture("usage-limit-death.json")

# Run 37713749781 attempt 1, the shape the card records: one turn, $0.00,
# `api_error_status: 429`. Nothing else from that record was saved, so
# nothing else is invented here.
RUN_37713749781 = _fixture("critic-crash-429-37713749781.json")


def _step(name: str) -> dict:
    doc = yaml.safe_load(step_shell.workflow_source(QA_REVIEW))
    found = [s for s in doc["jobs"]["review"]["steps"] if s.get("name") == name]
    if len(found) != 1:
        raise AssertionError(f"qa-review.yml has {len(found)} steps named {name!r}")
    return found[0]


_GATE_OUTPUT = re.compile(r"^\$\{\{\s*steps\.gate([12])\.outputs\.(\w+)\s*\}\}$")


def _gate_env(step: dict, gate1: dict, gate2: dict) -> dict:
    """Every env var the step takes from a gate's output, valued from those
    outputs — so a wire the workflow does not declare carries nothing."""
    env = {}
    for key, value in (step.get("env") or {}).items():
        found = _GATE_OUTPUT.match(str(value).strip())
        if found:
            gate = gate1 if found.group(1) == "1" else gate2
            env[key] = gate.get(found.group(2), "")
    return env


def _gates(first, second=None) -> tuple[dict, dict]:
    """The real gate's outputs for each attempt's execution record."""
    second = first if second is None else second
    outputs = []
    for execution in (first, second):
        with tempfile.TemporaryDirectory() as raw:
            outputs.append(harness.gate_outputs(Path(raw), execution))
    return outputs[0], outputs[1]


def notice(first, second=None) -> str:
    return notice_from_gates(*_gates(first, second))


def notice_from_gates(gate1: dict, gate2: dict) -> str:
    env = _gate_env(_step("Post verdict or neutral status"), gate1, gate2)
    with tempfile.TemporaryDirectory() as raw:
        proc, body = harness.run_post(Path(raw), gate2, gate1=gate1, extra_env=env)
    assert proc.returncode == 0, proc.stderr
    return body


def error_line(first, second=None) -> str:
    return error_line_from_gates(*_gates(first, second))


def error_line_from_gates(gate1: dict, gate2: dict) -> str:
    step = _step("Fail if critic never really ran")
    # PIPELINE_DIR: the job-wide path the workflow exports to every step
    # (`Resolve pipeline checkout`), which this repo is.
    env = dict(os.environ, A1_OUTCOME="", A2_OUTCOME="", PIPELINE_DIR=str(ROOT))
    env.update(_gate_env(step, gate1, gate2))
    env["RUN_URL"] = "https://github.com/dreadnought-foundry/agent-bureau/actions/runs/37713749781"
    run = step_shell.step_shell(step)
    assert "${{" not in run, "an unresolved expression reached the fail step's shell"
    with tempfile.TemporaryDirectory() as raw:
        script = Path(raw) / "fail.sh"
        script.write_text("set -uo pipefail\n" + run)
        proc = subprocess.run(["bash", str(script)], env=env,
                              capture_output=True, text=True)
    lines = [ln for ln in (proc.stdout + proc.stderr).splitlines()
             if ln.startswith("::error::")]
    assert len(lines) == 1, proc.stdout + proc.stderr
    return lines[0]


class TheGateCarriesTheWallTest(unittest.TestCase):
    """The gate asks death_cause for each crashed attempt and passes the
    answer on as a step output — one word from death_cause's own vocabulary."""

    def test_each_wall_is_death_causes_own_word(self):
        for record, word in ((RATE_LIMITED, death_cause.THROTTLED),
                             (CAPPED, death_cause.CAPPED),
                             (REVOKED, death_cause.REVOKED)):
            with self.subTest(word=word):
                gate, _ = _gates(record)
                self.assertEqual(gate.get("outcome"), "crash")
                self.assertEqual(gate.get("wall"), word)

    def test_an_unreadable_death_carries_no_wall(self):
        gate, _ = _gates(UNREADABLE)
        self.assertEqual(gate.get("outcome"), "crash")
        self.assertNotIn("wall", gate)
        self.assertEqual(gate.get("api_status"), "500")

    def test_a_capped_record_carries_its_reset(self):
        gate, _ = _gates(CAPPED)
        self.assertRegex(gate.get("wall_reset", ""),
                         r"^\d{4}-\d{2}-\d{2} 20:30 UTC$")

    def test_a_finished_run_is_never_given_a_wall(self):
        gate, _ = _gates(harness.RAN_NO_VERDICT)
        self.assertNotIn("wall", gate)


class ARateLimitReadsAsARateLimitTest(unittest.TestCase):
    """AC 1: two failed attempts carrying `api_error_status: 429`."""

    def setUp(self):
        self.body = notice(RATE_LIMITED)

    def test_it_says_rate_limit(self):
        self.assertIn("rate limit", self.body)
        self.assertIn("clears by itself", self.body)
        self.assertIn("will be retried", self.body)

    def test_it_names_no_stale_credential(self):
        self.assertNotIn("stale-credential", self.body)
        self.assertNotIn("startup/auth failure", self.body)
        self.assertNotIn("DRE-2924", self.body)

    def test_it_keeps_the_neutral_marker_the_medic_and_gate_read(self):
        import medic_classify  # noqa: E402

        self.assertIn(medic_classify.CRITIC_NEUTRAL_MARKER, self.body.splitlines()[0])
        self.assertNotIn("VERDICT:", self.body)


class AUsageLimitReadsAsAUsageLimitTest(unittest.TestCase):
    """AC 2: `capped` names the account's usage limit and its reset."""

    def setUp(self):
        self.body = notice(CAPPED)

    def test_it_names_the_usage_limit_and_when_it_resets(self):
        self.assertIn("usage limit", self.body)
        self.assertRegex(self.body, r"resets at \d{4}-\d{2}-\d{2} 20:30 UTC")
        self.assertNotIn("stale-credential", self.body)

    def test_a_record_with_no_stated_reset_says_so(self):
        silent = dict(CAPPED[-1], result="You've hit your limit")
        self.assertEqual(death_cause.cause(silent), death_cause.CAPPED)
        body = notice(silent)
        self.assertIn("usage limit", body)
        self.assertIn("does not say when it resets", body)


class ARefusedCredentialKeepsTheCredentialWordingTest(unittest.TestCase):
    """AC 2: `revoked` is the one case that keeps the stale-credential
    wording and its pointer."""

    def test_it_keeps_the_stale_credential_wording(self):
        body = notice(REVOKED)
        self.assertIn("stale-credential", body)
        self.assertIn("DRE-2924", body)
        self.assertNotIn("rate limit", body)


class AnUnreadableCauseIsNotGuessedTest(unittest.TestCase):
    """AC 3: say the cause was not read, say what was, name no credential."""

    def setUp(self):
        self.body = notice(UNREADABLE)

    def test_it_says_the_cause_could_not_be_read(self):
        self.assertIn("could not be read", self.body)

    def test_it_names_no_credential(self):
        lowered = self.body.lower()
        for guess in ("credential", "stale", "auth", "token", "dre-2924"):
            with self.subTest(guess=guess):
                self.assertNotIn(guess, lowered)

    def test_it_says_what_was_read(self):
        self.assertIn("1 turns", self.body)
        self.assertIn("0.00", self.body)
        self.assertIn("API error status 500", self.body)

    def test_an_expired_token_with_no_wall_signature_is_not_guessed_either(self):
        # The saved 401 critic crash: an expired OAuth token, which carries
        # none of death_cause's refused-credential signatures. death_cause
        # does not read it, so neither does the notice.
        expired = _fixture("critic-crash-401-2026-08-20.json")
        self.assertIsNone(death_cause.cause(expired))
        body = notice(expired)
        self.assertIn("could not be read", body)
        self.assertIn("API error status 401", body)
        self.assertNotIn("stale-credential", body)


class TheReplayOfRun37713749781Test(unittest.TestCase):
    """AC 4: the saved shape of run 37713749781 attempt 1 — one turn,
    $0.00, `api_error_status: 429` — reads as a rate limit."""

    def test_the_card_record_reads_throttled(self):
        self.assertEqual(death_cause.cause(RUN_37713749781), death_cause.THROTTLED)

    def test_its_notice_reads_as_a_rate_limit(self):
        body = notice(RUN_37713749781, RATE_LIMITED)
        self.assertIn("rate limit", body)
        self.assertNotIn("stale-credential", body)
        self.assertNotIn("startup/auth failure", body)
        self.assertIn("1 turns", body)
        self.assertIn("0.00", body)

    def test_both_attempts_in_that_shape_read_as_a_rate_limit(self):
        body = notice(RUN_37713749781)
        self.assertIn("rate limit", body)
        self.assertNotIn("stale-credential", body)


class TheRedLineAgreesWithTheNoticeTest(unittest.TestCase):
    """AC 5: the `::error::` line carries the same cause word as the notice."""

    CASES = (
        ("throttled", RATE_LIMITED, "rate limit"),
        ("capped", CAPPED, "usage limit"),
        ("revoked", REVOKED, "stale-credential"),
        ("unreadable", UNREADABLE, "could not be read"),
    )

    def test_the_same_word_on_both(self):
        for word, record, phrase in self.CASES:
            with self.subTest(word=word):
                body, line = notice(record), error_line(record)
                self.assertIn(phrase, body)
                self.assertIn(phrase, line)
                if word != "unreadable":
                    self.assertIn(word, body)
                    self.assertIn(word, line)

    def test_a_rate_limit_is_not_annotated_as_a_crash(self):
        line = error_line(RUN_37713749781)
        self.assertNotIn("crashed on both attempts", line)
        self.assertNotIn("stale-credential", line)

    def test_an_unreadable_cause_annotation_names_no_credential(self):
        line = error_line(UNREADABLE).lower()
        for guess in ("credential", "stale", "auth"):
            with self.subTest(guess=guess):
                self.assertNotIn(guess, line)

    def test_the_capped_reset_reaches_the_red_line(self):
        self.assertRegex(error_line(CAPPED), r"\d{4}-\d{2}-\d{2} 20:30 UTC")


# DRE-9865 — a token renewed mid-review. DeltaSolv/deltasolv QA review run
# 47993838531 (job 147232355334, pull request #57, commit 2b6dac5b), as its
# log recorded it. Attempt 1 finished cleanly after 60 turns and wrote a
# verdict, which the evidence gate held. Attempt 2 was cut off after 56 turns
# on `api_error_status: 401` and "OAuth token revoked". The log printed the
# right reading, and the comment and the red line said "crashed on both
# attempts", "no inference" and "a new credential is the only remedy".
# Nothing else from those records was saved, so nothing else is invented:
# neither record carries a cost.
DELTASOLV_ATTEMPT_1 = {
    "type": "result",
    "subtype": "success",
    "is_error": False,
    "num_turns": 60,
    "result": "The review is written.",
}
DELTASOLV_VERDICT = (
    "VERDICT: REQUEST_CHANGES\n\n## Summary\n\nThe review the evidence gate held.\n"
)
DELTASOLV_ATTEMPT_2 = {
    "type": "result",
    "subtype": "error_during_execution",
    "is_error": True,
    "num_turns": 56,
    "api_error_status": 401,
    "result": "Failed to authenticate: OAuth token revoked.",
}

# The comment's first line, byte for byte, on every could-not-run branch:
# the medic's back-off, the merge hold and the alert's count all match on it.
NEUTRAL_LINE = (
    "🔎 QA Critic could not run (infra error) — re-review needed, this is NOT "
    "a code rejection."
)

# What the old notice said that the run's own log contradicts.
FALSE_CLAIMS = (
    "crashed on both attempts",
    "crashed twice",
    "no inference",
    "a new credential is the only remedy",
)


def _deltasolv_gates() -> tuple[dict, dict]:
    """The two gates' outputs for run 47993838531: the REAL gate over each
    record, and on attempt 1 the two words verdict_evidence.py's own
    --github-output writes for a verdict it held."""
    with tempfile.TemporaryDirectory() as raw:
        gate1 = harness.gate_outputs(Path(raw), DELTASOLV_ATTEMPT_1, DELTASOLV_VERDICT)
    gate1.update(evidence="defective", evidence_rules="command-output")
    with tempfile.TemporaryDirectory() as raw:
        gate2 = harness.gate_outputs(Path(raw), DELTASOLV_ATTEMPT_2)
    return gate1, gate2


class TheReplayOfRun47993838531Test(unittest.TestCase):
    """DRE-9865 AC 1–2: a review whose Claude token was renewed while it ran
    is told so, and told a re-run is the remedy."""

    @classmethod
    def setUpClass(cls):
        cls.gate1, cls.gate2 = _deltasolv_gates()
        cls.body = notice_from_gates(cls.gate1, cls.gate2)
        cls.line = error_line_from_gates(cls.gate1, cls.gate2)

    def test_the_recorded_shape_reaches_the_gates_as_the_run_had_it(self):
        self.assertEqual(self.gate1.get("outcome"), "ok")
        self.assertEqual(self.gate1.get("turns"), "60")
        self.assertEqual(self.gate2.get("outcome"), "crash")
        self.assertEqual(self.gate2.get("wall"), death_cause.REVOKED)
        self.assertEqual(self.gate2.get("rotation"), "true")
        self.assertEqual(self.gate2.get("turns"), "56")

    def test_the_comment_names_the_renewal_and_the_re_run(self):
        self.assertIn("renewed while it ran", self.body)
        self.assertIn("a re-run on the renewed sign-in is the remedy", self.body)

    def test_the_red_line_names_the_renewal_and_the_re_run(self):
        self.assertTrue(self.line.startswith("::error::QA critic"), self.line)
        self.assertIn("renewed while", self.line)
        self.assertIn("a re-run on the renewed sign-in is the remedy", self.line)

    def test_neither_carries_a_claim_the_log_contradicts(self):
        for claim in FALSE_CLAIMS:
            with self.subTest(claim=claim):
                self.assertNotIn(claim, self.body)
                self.assertNotIn(claim, self.line)

    def test_attempt_1_is_a_held_verdict_never_a_crash(self):
        self.assertIn(
            "the first attempt wrote a verdict the evidence gate held, after 60 turns",
            self.body)
        self.assertNotIn("first attempt crashed", self.body)
        self.assertIn("attempt 1 wrote a verdict the evidence gate held, after 60 turns",
                      self.line)
        self.assertNotIn("attempt 1 crashed", self.line)

    def test_attempt_2_states_its_56_turns(self):
        self.assertIn("the retry was cut off after 56 turns", self.body)
        self.assertIn("attempt 2 was cut off after 56 turns", self.line)

    def test_the_first_line_is_the_neutral_marker_byte_for_byte(self):
        self.assertEqual(self.body.splitlines()[0], NEUTRAL_LINE)

    def test_the_class_line_stands_on_a_line_of_its_own(self):
        import reviewer_down  # noqa: E402

        self.assertIn(reviewer_down.RENEWED_MID_REVIEW_LINE, self.body.splitlines())
        self.assertNotIn("VERDICT:", self.body)


class TheOtherAttemptProvesTheTokenWorkedTest(unittest.TestCase):
    """The likelier shape of a renewal: attempt 1 cut off mid-review, and the
    retry, handed the same revoked token, refused on its first call. The
    retry is in the class because attempt 1 did more than one turn."""

    CUT_OFF = dict(DELTASOLV_ATTEMPT_2, num_turns=40)
    REFUSED = dict(DELTASOLV_ATTEMPT_2, num_turns=1, total_cost_usd=0)

    def test_it_reads_as_a_renewal_and_counts_each_attempt(self):
        body = notice(self.CUT_OFF, self.REFUSED)
        line = error_line(self.CUT_OFF, self.REFUSED)
        self.assertIn("a re-run on the renewed sign-in is the remedy", body)
        self.assertIn("a re-run on the renewed sign-in is the remedy", line)
        self.assertIn("the first attempt was cut off after 40 turns", body)
        self.assertIn("the retry was refused on its first call", body)
        for claim in FALSE_CLAIMS:
            with self.subTest(claim=claim):
                self.assertNotIn(claim, body)
                self.assertNotIn(claim, line)
        self.assertEqual(body.splitlines()[0], NEUTRAL_LINE)


class ATokenThatNeverWorkedKeepsTheStaleCredentialWordingTest(unittest.TestCase):
    """DRE-9865 AC 3: two attempts that each died on a 401 saying "revoked"
    at one turn and $0. Neither did more than one turn, so the token is not
    proven to have worked: today's stale-credential wording, no class line."""

    def setUp(self):
        self.assertEqual(REVOKED["num_turns"], 1)
        self.assertEqual(_gates(REVOKED)[0].get("rotation"), "true")
        self.body = notice(REVOKED, REVOKED)
        self.line = error_line(REVOKED, REVOKED)

    def test_both_keep_the_stale_credential_remedy(self):
        self.assertIn("a new credential is the only remedy", self.body)
        self.assertIn("a new credential is the only remedy", self.line)

    def test_neither_carries_the_class(self):
        import reviewer_down  # noqa: E402

        self.assertNotIn(reviewer_down.RENEWED_MID_REVIEW_LINE, self.body)
        self.assertNotIn("renewed", self.body)
        self.assertNotIn("renewed", self.line)

    def test_the_first_line_is_the_neutral_marker_byte_for_byte(self):
        self.assertEqual(self.body.splitlines()[0], NEUTRAL_LINE)


class TheFirstLineHoldsInEveryCaseTest(unittest.TestCase):
    """DRE-9865 AC 4: the shared opening words stay byte for byte."""

    def test_every_crash_shape_opens_with_the_neutral_line(self):
        cases = {
            "throttled": (RATE_LIMITED,),
            "capped": (CAPPED,),
            "revoked at one turn": (REVOKED,),
            "unreadable": (UNREADABLE,),
            "no record": (None,),
            "renewed mid-review": (DELTASOLV_ATTEMPT_2,),
        }
        for name, records in cases.items():
            with self.subTest(case=name):
                self.assertEqual(notice(*records).splitlines()[0], NEUTRAL_LINE)


class TheClassLineIsOneConstantTest(unittest.TestCase):
    """The class line is defined once, in reviewer_down.py, and the notice
    writes those bytes; it is not the medic's re-run mark."""

    def test_post_verdict_writes_the_constant_byte_for_byte(self):
        import credential_rotation  # noqa: E402
        import reviewer_down  # noqa: E402

        mark = reviewer_down.RENEWED_MID_REVIEW_LINE
        text = (ROOT / "scripts" / "post_verdict.sh").read_text()
        self.assertIn(f'"{mark}"', text)
        self.assertFalse(mark.startswith(credential_rotation.LOG_MARK))
        self.assertFalse(mark.startswith(credential_rotation.ROTATION_TAG))

    def test_both_steps_ask_the_one_class_test(self):
        post = (ROOT / "scripts" / "post_verdict.sh").read_text()
        fail = step_shell.step_shell(_step("Fail if critic never really ran"))
        for where, text in (("post_verdict.sh", post), ("fail step", fail)):
            with self.subTest(where=where):
                self.assertIn("check_critic_result.py --renewed-mid-review", text)
                self.assertIn("check_critic_result.py --attempt-clause", text)

    def test_both_steps_are_handed_the_rotation_and_the_turns(self):
        for name in ("Post verdict or neutral status", "Fail if critic never really ran"):
            env = _step(name).get("env") or {}
            for key, output in (("A1_ROTATION", "gate1.outputs.rotation"),
                                ("A2_ROTATION", "gate2.outputs.rotation"),
                                ("A1_TURNS", "gate1.outputs.turns"),
                                ("A2_TURNS", "gate2.outputs.turns")):
                with self.subTest(step=name, key=key):
                    self.assertIn(output, str(env.get(key, "")))


class OneReaderTest(unittest.TestCase):
    """AC 6: the classification comes from death_cause.py — the notice, the
    red line and the gate carry none of its signatures themselves."""

    # `revoked` is a signature AND death_cause's answer word, and the answer
    # word is what the notice is meant to carry.
    SIGNATURES = tuple(
        sig for sig in (
            death_cause._THROTTLED_SIGNATURES + death_cause._CAPPED_SIGNATURES
            + death_cause._REVOKED_SIGNATURES
        )
        if sig not in (death_cause.THROTTLED, death_cause.CAPPED, death_cause.REVOKED)
    )

    def _texts(self) -> dict[str, str]:
        return {
            "scripts/post_verdict.sh": (ROOT / "scripts" / "post_verdict.sh").read_text(),
            "scripts/check_critic_result.py": (ROOT / "scripts" / "check_critic_result.py").read_text(),
            "Fail if critic never really ran": step_shell.step_shell(
                _step("Fail if critic never really ran")),
        }

    def test_the_gate_asks_death_cause(self):
        self.assertIn("death_cause.cause(", self._texts()["scripts/check_critic_result.py"])

    def test_no_second_copy_of_its_rules(self):
        for where, text in self._texts().items():
            lowered = text.lower()
            for sig in self.SIGNATURES:
                with self.subTest(where=where, sig=sig):
                    self.assertNotIn(sig.lower(), lowered)
            if where != "scripts/check_critic_result.py":
                for status in death_cause._THROTTLED_STATUSES + death_cause._REVOKED_STATUSES:
                    with self.subTest(where=where, status=status):
                        self.assertNotRegex(text, rf"\b{status}\b")


if __name__ == "__main__":
    unittest.main()
