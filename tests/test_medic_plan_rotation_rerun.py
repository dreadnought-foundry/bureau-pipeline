"""RED-first (DRE-9487): the medic re-runs a plan run the token renewal killed, once.

On 2026-12-01 agent-bureau `Agent Plan` run 46696542091 (epic DRE-9339) died on
attempt 2: the console's scheduled Claude token renewal revoked the token under
its planner, and the run's own receipt step printed the `credential-rotation:`
line (`credential_rotation.log_line()`), which says a re-run on the renewed
token is the remedy. The medic's retry gate answered `retry=true`, but
medic.yml's `retry` job admits attempt 2 only for `out-of-memory-first-kill`:
attempt 1's retry had been spent on an unrelated failure (`Mint read token
(selected pool app)`). A person re-ran it 37 minutes later.

What this file pins:

  1. THE GATE. `medic_retry.py decide` answers `credential-rotation-rerun`
     (`RULE_ROTATION`) for a rotation death of an `Agent Plan` run on attempt 1
     or 2, once per run: the card's thread carrying a `plan_restart` receipt
     for the run with cause `credential-rotation` spends it. Every refusal
     outranks it, `needs-human` included, and the rule declines a `hand-built`
     card on its own — no other answer reads that label. With the card
     unread it is never considered, and the warning says so.
  2. THE RETRY JOB. Its `if:` admits the rule on attempt 2, and nothing on
     attempt 3; a plan run's rerun runs only when `attempt-current` says the
     failed attempt is still the newest; after a rerun under the rule the
     shared receipt is posted once (`restart-receipt`).
  3. THE DIAGNOSIS stands down for the rule: the run is already re-running.
  4. `attempt-current` and `restart-receipt`, the two new subcommands.

"Today's answer" below is a literal: each was read off the code this card
started from, and the RED commit runs these tests against that code, where
they pass — so after the change they still say what today's code says.

Run: cd bureau-pipeline && python3 -m pytest tests/test_medic_plan_rotation_rerun.py -v
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import credential_rotation  # noqa: E402
import linear_ops  # noqa: E402
import medic_retry  # noqa: E402
import pipeline_act  # noqa: E402
import plan_restart  # noqa: E402
from test_medic_environment_hold import fires  # noqa: E402
from test_medic_out_of_memory import shard_log  # noqa: E402

MEDIC = ROOT / ".github" / "workflows" / "medic.yml"
RULE = "credential-rotation-rerun"
RUN_ID = "46696542091"
EPIC = "DRE-9339"
RUN_URL = f"https://github.com/dreadnought-foundry/agent-bureau/actions/runs/{RUN_ID}"


# ── the logs ────────────────────────────────────────────────────────────────
def _line(step: str, at: str, text: str, job: str = f"call / bureau-card: {EPIC}") -> str:
    """One line as `gh run view --log-failed` prints it."""
    return f"{job}\t{step}\t2026-12-01T{at}.0000000Z {text}\n"


#: Attempt 2 of run 46696542091: the planner died on the revoked token, and
#: the receipt step printed the rotation line.
ROTATION_LOG = (
    _line("Set up job", "18:01:00", f"bureau-card: {EPIC}")
    + _line("Plan the epic", "18:03:11", "Run death: api_death · wall revoked")
    + _line("Write the run's death receipt", "18:03:12", credential_rotation.log_line())
    + _line("Plan the epic", "18:03:13", "##[error]Process completed with exit code 1.")
)

#: Attempt 1's real failure: the read token was not minted. No rotation line.
MINT_LOG = (
    _line("Set up job", "17:20:00", f"bureau-card: {EPIC}")
    + _line("Mint read token (selected pool app)", "17:20:04",
            "##[error]Failed to create token for \"bureau-pipeline\": HttpError: Bad credentials")
)

#: A plan run that died of something else: no rotation line.
PLAN_DEATH_LOG = (
    _line("Set up job", "18:01:00", f"bureau-card: {EPIC}")
    + _line("Plan the epic", "18:09:40", "##[error]Process completed with exit code 1.")
)

#: The rotation line, with a turn-cap death above it — a refusal outranks the rule.
TURN_CAP_LOG = (
    _line("Plan the epic", "18:03:10",
          "what the agent itself reported (from the execution file):")
    + _line("Plan the epic", "18:03:10", "  subtype: error_max_turns")
    + _line("Plan the epic", "18:03:10", "  num_turns: 120")
    + _line("Write the run's death receipt", "18:03:12", credential_rotation.log_line())
)

BUILD_CARD = "DRE-9400"
BUILD_BRANCH = f"agent/{BUILD_CARD}-plan-wave"
BUILD_LOG = (
    _line("Run claude", "18:03:11", "Run death: api_death · wall revoked", job="build")
    + _line("Write the run's death receipt", "18:03:12",
            credential_rotation.log_line(), job="build")
)
CI_LOG = _line("Run the suite", "18:03:11", "##[error]Process completed with exit code 1.",
               job="tests")


def _facts(labels=(), bodies=(), state="In Progress") -> dict:
    return {"state": state, "labels": list(labels),
            "comments": [{"body": b, "created_at": "2026-12-01T18:30:00Z"} for b in bodies]}


def _receipt(cause: str, run_id: str = RUN_ID, epic: str = EPIC) -> str:
    return plan_restart.receipt(epic, run_id, by=plan_restart.BY_MEDIC, cause=cause, attempt=1)


def decide(log_text: str, *, attempt: str = "2", workflow: str = "Agent Plan",
           branch: str = "main", facts: dict | None = None,
           unread: bool = False, event: str = "repository_dispatch",
           whole=None, whole_reads: list | None = None) -> tuple:
    """`medic_retry.py decide` as medic.yml's gate step calls it, the card read
    faked: `facts`, or a read that raises when `unread`. The whole-thread read
    answers `whole` — a list of bodies, or an exception it raises — and by
    default the window's own bodies; each call is appended to `whole_reads`.
    The four printed keys and what was said on stderr."""
    facts = _facts() if facts is None else facts
    if whole is None:
        whole = [c["body"] for c in facts.get("comments") or ()]

    def whole_thread(identifier, *, whole_thread=False):
        if whole_reads is not None:
            whole_reads.append((identifier, whole_thread))
        if isinstance(whole, BaseException):
            raise whole
        return list(whole)
    with tempfile.TemporaryDirectory() as raw:
        path = Path(raw) / "medic-log.txt"
        path.write_text(log_text, encoding="utf-8")
        argv = ["decide", "--branch", branch, "--log", str(path),
                "--run-started-at", "2026-12-01T18:00:00Z",
                "--run-id", RUN_ID, "--run-attempt", attempt,
                "--workflow", workflow, "--event", event,
                "--head-sha", "a1b2c3d4e5f6", "--default-branch", "main"]
        read = (mock.patch.object(medic_retry, "card_facts",
                                  side_effect=RuntimeError("Linear answered 503"))
                if unread else
                mock.patch.object(medic_retry, "card_facts", return_value=facts))
        buf, err = io.StringIO(), io.StringIO()
        with read, mock.patch.object(linear_ops, "comment_bodies", side_effect=whole_thread), \
                contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
            rc = medic_retry.main(argv)
    assert rc == 0, rc
    lines = [ln for ln in buf.getvalue().splitlines() if ln.strip()]
    assert len(lines) == 4, f"decide prints four keys: {lines}"
    return dict(ln.split("=", 1) for ln in lines), err.getvalue()


def _answer(out: dict) -> tuple:
    return out["retry"], out["rule"], out["card"], out["detail"]


# ── 1. the gate ─────────────────────────────────────────────────────────────
class TheRuleIsNamedTest(unittest.TestCase):
    def test_the_rule_string_is_the_contracts(self):
        self.assertEqual(RULE, medic_retry.RULE_ROTATION)


class TheIncidentReplayTest(unittest.TestCase):
    """Attempt 2 of run 46696542091, as the gate step saw it."""

    def test_attempt_2_is_re_run_on_the_renewed_token(self):
        out, _ = decide(ROTATION_LOG, attempt="2")
        self.assertEqual("true", out["retry"])
        self.assertEqual(RULE, out["rule"])
        self.assertEqual(EPIC, out["card"])

    def test_the_same_log_on_attempt_1(self):
        out, _ = decide(ROTATION_LOG, attempt="1")
        self.assertEqual(("true", RULE, EPIC), _answer(out)[:3])

    def test_attempt_1s_real_failure_does_not_spend_it(self):
        out, _ = decide(MINT_LOG, attempt="1")
        self.assertEqual(("true", "none", EPIC, ""), _answer(out))

    def test_attempt_3_is_never_the_rule(self):
        out, _ = decide(ROTATION_LOG, attempt="3")
        self.assertNotEqual(RULE, out["rule"])

    def test_the_workflow_name_is_compared_without_case(self):
        for name in ("agent plan", "AGENT PLAN", "Agent Plan"):
            with self.subTest(name=name):
                out, _ = decide(ROTATION_LOG, workflow=name)
                self.assertEqual(RULE, out["rule"])

    def test_no_card_no_rule(self):
        # A plan run whose branch and log name no card has no thread to read
        # the receipt off, so it is never spent — and never fired.
        log = ROTATION_LOG.replace(f"call / bureau-card: {EPIC}", "call / plan") \
            .replace(f"bureau-card: {EPIC}", "started")
        out, _ = decide(log)
        self.assertEqual(("true", "none", ""), _answer(out)[:3])


class OnceTest(unittest.TestCase):
    def test_a_rotation_receipt_for_this_run_spends_it(self):
        bodies = [_receipt(plan_restart.CAUSE_ROTATION)]
        self.assertTrue(bodies[0].startswith(
            f"🔁 plan-run-restarted: {EPIC} [run {RUN_ID}] by=medic cause=credential-rotation"))
        out, _ = decide(ROTATION_LOG, facts=_facts(bodies=bodies))
        self.assertEqual(("true", "none", EPIC, ""), _answer(out))

    def test_a_spent_rerun_on_attempt_2_is_not_admitted_by_the_retry_job(self):
        out, _ = decide(ROTATION_LOG, facts=_facts(bodies=[_receipt(plan_restart.CAUSE_ROTATION)]))
        gate = yaml.safe_load(MEDIC.read_text(encoding="utf-8"))["jobs"]["retry"]["if"]
        self.assertFalse(fires(gate, _retry_context(attempt=2, rule=out["rule"],
                                                    retry=out["retry"])))

    def test_a_transient_receipt_does_not_spend_it(self):
        out, _ = decide(ROTATION_LOG, facts=_facts(bodies=[_receipt(plan_restart.CAUSE_TRANSIENT)]))
        self.assertEqual(RULE, out["rule"])

    def test_another_runs_receipt_does_not_spend_it(self):
        out, _ = decide(ROTATION_LOG, facts=_facts(
            bodies=[_receipt(plan_restart.CAUSE_ROTATION, run_id="46000000000")]))
        self.assertEqual(RULE, out["rule"])

    def test_a_quoted_receipt_does_not_spend_it(self):
        quoted = "A person writes:\n" + _receipt(plan_restart.CAUSE_ROTATION)
        out, _ = decide(ROTATION_LOG, facts=_facts(bodies=[quoted]))
        self.assertEqual(RULE, out["rule"])


class TheReceiptIsReadOverTheWholeThreadTest(unittest.TestCase):
    """`rotation_spent` is an idempotency read: on a busy epic the receipt can
    sit outside the fifty newest comments, so it reads the whole thread, the
    way `restart-receipt` does before it posts."""

    def test_a_receipt_older_than_the_window_still_spends_it(self):
        reads = []
        window = _facts(bodies=[f"comment {n}" for n in range(50)])
        out, _ = decide(ROTATION_LOG, facts=window, whole_reads=reads,
                        whole=[_receipt(plan_restart.CAUSE_ROTATION)]
                        + [f"comment {n}" for n in range(50)])
        self.assertEqual(("true", "none", EPIC, ""), _answer(out))
        self.assertEqual([(EPIC, True)], reads)

    def test_a_whole_thread_that_cannot_be_read_falls_back_to_the_window_and_says_so(self):
        out, err = decide(ROTATION_LOG, whole=RuntimeError("Linear answered 503"))
        self.assertEqual(RULE, out["rule"])
        self.assertIn("::warning", err)
        self.assertIn("fifty newest", err)

    def test_the_window_still_counts_when_the_whole_read_fails(self):
        out, _ = decide(ROTATION_LOG, facts=_facts(bodies=[_receipt(plan_restart.CAUSE_ROTATION)]),
                        whole=RuntimeError("Linear answered 503"))
        self.assertEqual(("true", "none", EPIC, ""), _answer(out))

    def test_no_whole_thread_read_without_the_rotation_line(self):
        reads = []
        decide(MINT_LOG, whole_reads=reads)
        self.assertEqual([], reads)

    def test_no_whole_thread_read_for_another_workflow(self):
        reads = []
        decide(ROTATION_LOG, workflow="Agent Task", whole_reads=reads)
        self.assertEqual([], reads)


class RefusalsOutrankItTest(unittest.TestCase):
    def test_needs_human_parks_it(self):
        out, _ = decide(ROTATION_LOG, facts=_facts(labels=["needs-human"]))
        self.assertEqual(("false", "card-parked", EPIC), _answer(out)[:3])
        self.assertIn("needs-human", out["detail"])

    def test_hand_built_parks_it(self):
        out, _ = decide(ROTATION_LOG, facts=_facts(labels=["hand-built"]))
        self.assertEqual(("false", "card-parked", EPIC), _answer(out)[:3])
        self.assertIn("hand-built", out["detail"])

    def test_hand_built_parks_it_on_attempt_1_too(self):
        out, _ = decide(ROTATION_LOG, attempt="1", facts=_facts(labels=["hand-built"]))
        self.assertEqual(("false", "card-parked"), _answer(out)[:2])

    def test_a_turn_cap_death_is_a_turn_cap_death(self):
        out, _ = decide(TURN_CAP_LOG)
        self.assertEqual(("false", "turn-exhaustion"), _answer(out)[:2])

    def test_the_decision_core_orders_them(self):
        # Pure: the park and the turn cap decline before the rule is asked.
        rotation = dict(rotation=True, workflow="Agent Plan", card=EPIC,
                        attempt="2", card_read=True, run_id=RUN_ID)
        self.assertEqual(medic_retry.RULE_ROTATION,
                         medic_retry.decide(**rotation).rule)
        self.assertEqual(medic_retry.RULE_PARKED,
                         medic_retry.decide(parked_because="x", **rotation).rule)
        self.assertEqual(medic_retry.RULE_STALLED_REPEAT,
                         medic_retry.decide(repeat_stall="x", **rotation).rule)
        self.assertEqual(medic_retry.RULE_NONE,
                         medic_retry.decide(**dict(rotation, card_read=False)).rule)
        self.assertEqual(medic_retry.RULE_NONE,
                         medic_retry.decide(**dict(rotation, workflow="Agent Task")).rule)
        self.assertEqual(medic_retry.RULE_NONE,
                         medic_retry.decide(**dict(rotation, card="")).rule)
        self.assertEqual(medic_retry.RULE_NONE,
                         medic_retry.decide(**dict(rotation, attempt="3")).rule)


#: (workflow, branch, log, attempt) → today's four keys, with the card
#: carrying `hand-built` and no `needs-human`. Read off today's code.
HAND_BUILT_TODAY = {
    "an Agent Task run on its branch": (
        ("Agent Task", BUILD_BRANCH, BUILD_LOG, "1"), ("true", "none", BUILD_CARD, "")),
    "a CI run on its branch": (
        ("CI", BUILD_BRANCH, CI_LOG, "1"), ("true", "none", BUILD_CARD, "")),
    "an Agent Plan death with no rotation line": (
        ("Agent Plan", "main", PLAN_DEATH_LOG, "2"), ("true", "none", EPIC, "")),
}


class HandBuiltIsTheRotationRulesAloneTest(unittest.TestCase):
    def test_every_other_answer_is_todays(self):
        for what, ((workflow, branch, log, attempt), today) in HAND_BUILT_TODAY.items():
            for labels in (["hand-built"], []):
                with self.subTest(what=what, labels=labels):
                    out, _ = decide(log, attempt=attempt, workflow=workflow,
                                    branch=branch, facts=_facts(labels=labels))
                    self.assertEqual(today, _answer(out))


#: (workflow, branch, log, attempt) → today's four keys with the card read
#: failing. Read off today's code, which decides on the log alone.
UNREAD_TODAY = {
    "a plain build death": (
        ("Agent Task", BUILD_BRANCH, CI_LOG, "1"), ("true", "none", BUILD_CARD, "")),
    "a rotation death of a build": (
        ("Agent Task", BUILD_BRANCH, BUILD_LOG, "2"), ("true", "none", BUILD_CARD, "")),
    "a plan run's mint failure": (
        ("Agent Plan", "main", MINT_LOG, "1"), ("true", "none", EPIC, "")),
    "a plan run's turn cap": (
        ("Agent Plan", "main", TURN_CAP_LOG, "1"),
        ("false", "turn-exhaustion", EPIC,
         "this run ran out of steps: it hit the turn cap, which is a budget ceiling on the "
         "card's size and not a flake — the same run re-run hits the same wall")),
    "a first out-of-memory kill": (
        ("CI", BUILD_BRANCH, shard_log(), "1"),
        ("true", "out-of-memory-first-kill", BUILD_CARD, "")),
}


class TheCardUnreadTest(unittest.TestCase):
    def test_attempt_2_is_not_the_rule_and_the_warning_says_why(self):
        out, err = decide(ROTATION_LOG, unread=True)
        self.assertEqual(("true", "none", EPIC, ""), _answer(out))
        warning = next(ln for ln in err.splitlines() if ln.startswith("::warning::"))
        self.assertIn(EPIC, warning)
        self.assertIn("rotation rerun was not considered", warning)

    def test_attempt_1_too(self):
        out, err = decide(ROTATION_LOG, attempt="1", unread=True)
        self.assertEqual("none", out["rule"])
        self.assertIn("rotation rerun was not considered", err)

    def test_every_other_unread_answer_is_todays(self):
        for what, ((workflow, branch, log, attempt), today) in UNREAD_TODAY.items():
            with self.subTest(what=what):
                out, _ = decide(log, attempt=attempt, workflow=workflow,
                                branch=branch, unread=True)
                self.assertEqual(today, _answer(out))


class AnotherWorkflowIsUnchangedTest(unittest.TestCase):
    def test_the_same_log_on_an_agent_task_run(self):
        for branch, card in (("main", EPIC), (f"agent/{EPIC}-x", EPIC)):
            for attempt in ("1", "2"):
                with self.subTest(branch=branch, attempt=attempt):
                    out, _ = decide(ROTATION_LOG, attempt=attempt,
                                    workflow="Agent Task", branch=branch)
                    self.assertEqual(("true", "none", card, ""), _answer(out))


# ── 2. the retry job ────────────────────────────────────────────────────────
def _jobs() -> dict:
    return yaml.safe_load(MEDIC.read_text(encoding="utf-8"))["jobs"]


def _retry_context(*, attempt, rule, retry="true", kind="normal") -> dict:
    return {
        "github.event.workflow_run.conclusion": "failure",
        "github.event.workflow_run.run_attempt": attempt,
        "needs.classify.outputs.infra_crash": "false",
        "needs.classify.outputs.class": kind,
        "needs.classify.outputs.limit": "false",
        "needs.classify.outputs.retry": retry,
        "needs.classify.outputs.rule": rule,
        "needs.classify.outputs.card": EPIC,
    }


# An Actions `if:` evaluated the way Actions evaluates it, for a step: copied
# from tests/test_medic_resume.py — `||`/`&&` return an operand, `==`/`!=`
# compare, a missing property is null — plus a step's `outcome`.
_IDENT = re.compile(r"'[^']*'|\b[a-z_]+(?:\.[a-z_]+)+\b")


def _runs(condition: str, ctx: dict) -> bool:
    py = _IDENT.sub(
        lambda m: m.group(0) if m.group(0).startswith("'")
        else f"ctx.get({m.group(0)!r})", condition)
    py = py.replace("||", " or ").replace("&&", " and ")
    py = " ".join(py.split())
    return bool(eval(py, {"ctx": ctx, "always": lambda: True}))  # noqa: S307


def _retry_step(step_id: str) -> dict:
    return next(s for s in _jobs()["retry"]["steps"] if s.get("id") == step_id)


class TheRetryJobAdmitsTheRuleTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gate = _jobs()["retry"]["if"]

    def test_attempts_1_and_2(self):
        for attempt in (1, 2):
            with self.subTest(attempt=attempt):
                self.assertTrue(fires(self.gate, _retry_context(attempt=attempt, rule=RULE)))

    def test_never_attempt_3_or_later(self):
        for attempt in (3, 4, 10):
            with self.subTest(attempt=attempt):
                self.assertFalse(fires(self.gate, _retry_context(attempt=attempt, rule=RULE)))

    def test_the_incident_replayed_through_the_gate_and_the_job(self):
        out, _ = decide(ROTATION_LOG, attempt="2")
        self.assertTrue(fires(self.gate, _retry_context(
            attempt=2, rule=out["rule"], retry=out["retry"])))

    def test_attempt_1s_mint_failure_is_retried_as_ever(self):
        out, _ = decide(MINT_LOG, attempt="1")
        self.assertTrue(fires(self.gate, _retry_context(
            attempt=1, rule=out["rule"], retry=out["retry"])))

    def test_a_refusal_still_refuses(self):
        self.assertFalse(fires(self.gate, _retry_context(attempt=2, rule=RULE, retry="false")))


class TheRetryJobsStepsTest(unittest.TestCase):
    def test_the_job_checks_out_the_pipeline_and_carries_the_writers_env(self):
        jobs = _jobs()
        job = jobs["retry"]
        checkout = [s for s in job["steps"] if "actions/checkout" in str(s.get("uses", ""))]
        self.assertEqual(1, len(checkout))
        self.assertEqual("dreadnought-foundry/bureau-pipeline", checkout[0]["with"]["repository"])
        self.assertEqual(".bureau-pipeline", checkout[0]["with"]["path"])
        self.assertEqual(jobs["retry_declined"]["env"], job["env"])
        self.assertEqual("fleet", job["env"]["LINEAR_IDENTITY"])

    def test_the_steps_run_in_order(self):
        ids = [s.get("id") for s in _jobs()["retry"]["steps"]]
        self.assertLess(ids.index("current"), ids.index("rerun"))
        self.assertLess(ids.index("rerun"), ids.index("restart_receipt"))
        self.assertEqual("Rerun failed jobs once", _retry_step("rerun")["name"])

    def test_the_attempt_check_runs_only_for_a_plan_run(self):
        cond = _retry_step("current")["if"]
        self.assertTrue(_runs(cond, {"github.event.workflow_run.name": "Agent Plan"}))
        for name in ("Agent Task", "CI", "Merge Gate", ""):
            with self.subTest(name=name):
                self.assertFalse(_runs(cond, {"github.event.workflow_run.name": name}))

    def test_a_plan_runs_rerun_waits_on_current_true(self):
        cond = _retry_step("rerun")["if"]
        plan = {"github.event.workflow_run.name": "Agent Plan"}
        self.assertTrue(_runs(cond, {**plan, "steps.current.outputs.current": "true"}))
        for current in ("false", "", None):
            with self.subTest(current=current):
                self.assertFalse(_runs(cond, {**plan, "steps.current.outputs.current": current,
                                              "steps.current.outputs.latest": "3"}))

    def test_an_unread_attempt_is_re_run_anyway(self):
        # Fail open: nothing restarts a plan run nobody restarted, so an
        # unread attempt is re-run rather than left dead with nobody told.
        cond = _retry_step("rerun")["if"]
        self.assertTrue(_runs(cond, {"github.event.workflow_run.name": "Agent Plan",
                                     "steps.current.outputs.current": "false",
                                     "steps.current.outputs.latest": "unread"}))

    def test_every_other_workflows_rerun_is_unconditional_as_before(self):
        cond = _retry_step("rerun")["if"]
        for name in ("Agent Task", "CI", "Merge Gate", "Agent Fix"):
            with self.subTest(name=name):
                self.assertTrue(_runs(cond, {"github.event.workflow_run.name": name}))

    def test_the_receipt_follows_only_a_rerun_that_succeeded_under_the_rule(self):
        cond = _retry_step("restart_receipt")["if"]
        for outcome, rule, expected in (
                ("success", RULE, True),
                ("failure", RULE, False),
                ("skipped", RULE, False),
                ("success", "none", False),
                ("success", "out-of-memory-first-kill", False),
                ("success", "", False)):
            with self.subTest(outcome=outcome, rule=rule):
                self.assertEqual(expected, _runs(cond, {
                    "steps.rerun.outcome": outcome,
                    "needs.classify.outputs.rule": rule,
                    "github.event.workflow_run.name": "Agent Plan"}))

    def test_the_receipt_step_names_the_failed_attempt_and_the_cause(self):
        step = _retry_step("restart_receipt")
        flat = " ".join(step["run"].split())
        self.assertIn("medic_retry.py restart-receipt", flat)
        self.assertIn('--card "$CARD"', flat)
        self.assertIn('--run-id "$RUN_ID"', flat)
        self.assertIn('--attempt "$RUN_ATTEMPT"', flat)
        self.assertIn(f"--cause {plan_restart.CAUSE_ROTATION}", flat)
        self.assertEqual("${{ needs.classify.outputs.card }}", step["env"]["CARD"])
        self.assertEqual("${{ github.event.workflow_run.run_attempt }}", step["env"]["RUN_ATTEMPT"])
        self.assertNotIn("${{", step["run"])


# The retry job's three steps run as the job runs them: in file order, each
# `if:` evaluated against what the steps before it wrote. `gh` is a stub;
# `attempt-current` is the real subcommand over it, and `restart-receipt` a
# stub that logs what it was asked.
FAKE_GH = """#!/usr/bin/env bash
echo "gh $*" >> "$CALLS"
case "$*" in
  "run view"*) [ "${FAKE_VIEW_RC:-0}" = 0 ] || exit "$FAKE_VIEW_RC"; printf '%s\\n' "$FAKE_VIEW" ;;
  "run rerun"*) exit "${FAKE_RERUN_RC:-0}" ;;
esac
"""

FAKE_MEDIC_RETRY = """#!/usr/bin/env python3
import os, subprocess, sys
if sys.argv[1] == "restart-receipt":
    with open(os.environ["CALLS"], "a", encoding="utf-8") as f:
        f.write("restart-receipt " + " ".join(sys.argv[2:]) + "\\n")
    sys.exit(int(os.environ.get("FAKE_RECEIPT_RC", "0")))
sys.exit(subprocess.call([sys.executable, os.path.join(os.environ["REAL_SCRIPTS"], "medic_retry.py"), *sys.argv[1:]]))
"""


def run_retry_job(*, workflow="Agent Plan", attempt="2", rule=RULE, view='{"attempt":2}',
                  view_rc=0, rerun_rc=0, receipt_rc=0) -> dict:
    ctx = {
        "github.token": "test-token",
        "github.repository": "dreadnought-foundry/agent-bureau",
        "github.event.workflow_run.id": RUN_ID,
        "github.event.workflow_run.run_attempt": attempt,
        "github.event.workflow_run.name": workflow,
        "github.event.workflow_run.html_url": RUN_URL,
        "github.event.workflow_run.head_sha": "a" * 40,
        "github.event.workflow_run.head_branch": "main",
        "needs.classify.outputs.card": EPIC,
        "needs.classify.outputs.rule": rule,
        "secrets.LINEAR_API_KEY": "test-linear-key",
    }

    def render(text):
        def sub(m):
            key = m.group(1).strip()
            if key.startswith("steps."):
                return str(ctx.get(key) or "")
            if key not in ctx:
                raise AssertionError(f"the step reads {key!r}, which this test does not fake")
            return str(ctx[key])
        return re.sub(r"\$\{\{\s*([^}]+?)\s*\}\}", sub, text)

    ran, log = {}, []
    with tempfile.TemporaryDirectory() as raw:
        td = Path(raw)
        scripts, bin_ = td / ".bureau-pipeline" / "scripts", td / "bin"
        scripts.mkdir(parents=True)
        bin_.mkdir()
        (scripts / "medic_retry.py").write_text(FAKE_MEDIC_RETRY, encoding="utf-8")
        (bin_ / "gh").write_text(FAKE_GH, encoding="utf-8")
        os.chmod(bin_ / "gh", 0o755)
        calls = td / "calls.log"
        calls.touch()
        for step in _jobs()["retry"]["steps"]:
            sid = step.get("id")
            if "run" not in step:
                continue
            cond = step.get("if")
            if cond is not None and not _runs(str(cond), ctx):
                ran[sid] = False
                ctx[f"steps.{sid}.outcome"] = "skipped"
                continue
            ran[sid] = True
            output = td / f"output-{sid}"
            output.touch()
            env = {k: render(str(v)) for k, v in (step.get("env") or {}).items()}
            proc = subprocess.run(
                ["bash", "--noprofile", "--norc", "-e", "-o", "pipefail", "-c", render(step["run"])],
                cwd=td, capture_output=True, text=True, check=False,
                env={**os.environ, **env,
                     "PATH": f"{bin_}:{os.path.dirname(sys.executable)}:{os.environ['PATH']}",
                     "REAL_SCRIPTS": str(ROOT / "scripts"), "CALLS": str(calls),
                     "FAKE_VIEW": view, "FAKE_VIEW_RC": str(view_rc),
                     "FAKE_RERUN_RC": str(rerun_rc), "FAKE_RECEIPT_RC": str(receipt_rc),
                     "GITHUB_OUTPUT": str(output), "GITHUB_REPOSITORY": ctx["github.repository"]})
            ctx[f"steps.{sid}.outcome"] = "success" if proc.returncode == 0 else "failure"
            log.append(proc.stdout + proc.stderr)
            for line in output.read_text(encoding="utf-8").splitlines():
                if "=" in line:
                    k, v = line.split("=", 1)
                    ctx[f"steps.{sid}.outputs.{k}"] = v
            if proc.returncode != 0:
                break
        return {"ran": ran, "ctx": ctx, "log": "\n".join(log),
                "calls": [ln for ln in calls.read_text(encoding="utf-8").splitlines() if ln]}


class TheRetryJobRunTest(unittest.TestCase):
    def test_a_rotation_rerun_reruns_and_posts_the_receipt_once(self):
        job = run_retry_job()
        self.assertEqual("true", job["ctx"]["steps.current.outputs.current"])
        self.assertEqual([
            f"gh run view {RUN_ID} --repo dreadnought-foundry/agent-bureau --json attempt",
            f"gh run rerun {RUN_ID} --failed --repo dreadnought-foundry/agent-bureau",
            f"restart-receipt --card {EPIC} --run-id {RUN_ID} --attempt 2 "
            f"--cause {plan_restart.CAUSE_ROTATION}",
        ], job["calls"])

    def test_a_run_someone_else_reran_is_left_alone(self):
        job = run_retry_job(view='{"attempt":3}')
        self.assertEqual("false", job["ctx"]["steps.current.outputs.current"])
        self.assertEqual("3", job["ctx"]["steps.current.outputs.latest"])
        self.assertFalse(job["ran"]["rerun"])
        self.assertFalse(job["ran"]["restart_receipt"])
        self.assertEqual(1, len(job["calls"]))

    def test_an_unread_attempt_is_re_run_anyway_and_says_so(self):
        job = run_retry_job(view_rc=1)
        self.assertEqual("false", job["ctx"]["steps.current.outputs.current"])
        self.assertEqual("unread", job["ctx"]["steps.current.outputs.latest"])
        self.assertTrue(job["ran"]["rerun"])
        self.assertIn(f"gh run rerun {RUN_ID} --failed --repo dreadnought-foundry/agent-bureau",
                      job["calls"])
        self.assertIn("::warning", job["log"])
        self.assertIn("re-run anyway", job["log"])
        self.assertTrue(job["ran"]["restart_receipt"])

    def test_an_unanswerable_attempt_on_attempt_1_is_re_run_too(self):
        job = run_retry_job(attempt="1", rule="none", view="not json")
        self.assertEqual("unread", job["ctx"]["steps.current.outputs.latest"])
        self.assertTrue(job["ran"]["rerun"])

    def test_a_rerun_that_failed_posts_no_receipt(self):
        job = run_retry_job(rerun_rc=1)
        self.assertEqual("failure", job["ctx"]["steps.rerun.outcome"])
        self.assertFalse(any(c.startswith("restart-receipt") for c in job["calls"]))

    def test_a_receipt_that_fails_is_a_warning_never_a_failed_job(self):
        job = run_retry_job(receipt_rc=1)
        self.assertEqual("success", job["ctx"]["steps.restart_receipt.outcome"])
        self.assertIn("::warning", job["log"])

    def test_attempt_1s_other_rule_posts_no_receipt(self):
        job = run_retry_job(attempt="1", rule="none", view='{"attempt":1}')
        self.assertTrue(job["ran"]["rerun"])
        self.assertFalse(job["ran"]["restart_receipt"])
        self.assertFalse(any(c.startswith("restart-receipt") for c in job["calls"]))

    def test_another_workflow_reruns_as_before_and_reads_no_attempt(self):
        job = run_retry_job(workflow="Agent Task", attempt="1", rule="none")
        self.assertFalse(job["ran"]["current"])
        self.assertEqual(
            [f"gh run rerun {RUN_ID} --failed --repo dreadnought-foundry/agent-bureau"],
            job["calls"])


# ── 3. the diagnosis stands down ────────────────────────────────────────────
class TheDiagnosisStandsDownTest(unittest.TestCase):
    def _ctx(self, rule):
        return _retry_context(attempt=2, rule=rule)

    def test_diagnose_is_skipped_under_the_rule(self):
        gate = _jobs()["diagnose"]["if"]
        self.assertFalse(fires(gate, self._ctx(RULE)))

    def test_its_other_gates_are_unchanged(self):
        gate = " ".join(_jobs()["diagnose"]["if"].split())
        self.assertEqual(
            "github.event.workflow_run.head_repository.full_name == github.repository && "
            "(github.event.workflow_run.conclusion == 'failure' || "
            "github.event.workflow_run.conclusion == 'timed_out') && "
            "github.event.workflow_run.run_attempt >= 2 && "
            "needs.classify.outputs.infra_crash != 'true' && "
            "needs.classify.outputs.class != 'environment_crash' && "
            "needs.classify.outputs.class != 'out_of_memory' && "
            "needs.classify.outputs.class != 'upstream_5xx' && "
            "needs.classify.outputs.class != 'linear_ratelimited' && "
            "needs.classify.outputs.class != 'standing_defect' && "
            "needs.classify.outputs.class != 'channel_stale' && "
            "needs.classify.outputs.rule != 'refused-by-design' && "
            "needs.classify.outputs.rule != 'superseded-on-default' && "
            f"needs.classify.outputs.rule != '{RULE}' && "
            "needs.classify.outputs.rule != 'review-sign-in-lost' && "
            "needs.classify.outputs.limit != 'true'",
            gate)
        for rule in ("none", "", "out-of-memory-first-kill"):
            with self.subTest(rule=rule):
                self.assertTrue(fires(_jobs()["diagnose"]["if"], self._ctx(rule)))


# ── 4. the two subcommands ──────────────────────────────────────────────────
ATTEMPT_GH = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "$CALLS"
[ "${FAKE_RC:-0}" = 0 ] || { echo "HTTP 502" >&2; exit "$FAKE_RC"; }
printf '%s\\n' "$FAKE_OUT"
"""


def attempt_current(*, attempt="2", out='{"attempt":2}', rc=0) -> tuple:
    with tempfile.TemporaryDirectory() as raw:
        td = Path(raw)
        (td / "gh").write_text(ATTEMPT_GH, encoding="utf-8")
        os.chmod(td / "gh", 0o755)
        calls = td / "calls.log"
        calls.touch()
        proc = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "medic_retry.py"), "attempt-current",
             "--run-id", RUN_ID, "--attempt", attempt,
             "--repo", "dreadnought-foundry/agent-bureau"],
            capture_output=True, text=True, check=False,
            env={**os.environ, "PATH": f"{td}:{os.environ['PATH']}", "CALLS": str(calls),
                 "FAKE_OUT": out, "FAKE_RC": str(rc)})
        return proc, calls.read_text(encoding="utf-8").splitlines()


class AttemptCurrentTest(unittest.TestCase):
    def test_the_failed_attempt_is_still_the_newest(self):
        proc, calls = attempt_current()
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual("current=true", proc.stdout.strip())
        self.assertEqual([f"run view {RUN_ID} --repo dreadnought-foundry/agent-bureau "
                          "--json attempt"], calls)

    def test_someone_re_ran_it_since(self):
        proc, _ = attempt_current(out='{"attempt":3}')
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual("current=false latest=3", proc.stdout.strip())

    def test_a_read_that_fails_is_unread(self):
        proc, _ = attempt_current(rc=1)
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual("current=false latest=unread", proc.stdout.strip())
        self.assertIn("::warning", proc.stderr)

    def test_an_answer_that_does_not_read_is_unread(self):
        for out in ("", "not json", '{"attempt":"x"}', "{}", "[]"):
            with self.subTest(out=out):
                proc, _ = attempt_current(out=out)
                self.assertEqual("current=false latest=unread", proc.stdout.strip())
                self.assertIn("::warning", proc.stderr)


def restart_receipt(*, bodies=(), read_error=None, post_error=None, post_return=None,
                    cause=plan_restart.CAUSE_ROTATION, attempt="2") -> tuple:
    posted = []

    def comment(identifier, body, *flags):
        if post_error:
            raise post_error
        posted.append((identifier, body, flags))
        return post_return

    reader = (mock.patch.object(linear_ops, "comment_bodies", side_effect=read_error)
              if read_error else
              mock.patch.object(linear_ops, "comment_bodies", return_value=list(bodies)))
    buf, err = io.StringIO(), io.StringIO()
    with reader as read, mock.patch.object(linear_ops, "cmd_comment", side_effect=comment), \
            contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
        rc = medic_retry.main(["restart-receipt", "--card", EPIC, "--run-id", RUN_ID,
                               "--attempt", attempt, "--cause", cause])
    return rc, posted, read, buf.getvalue() + err.getvalue()


class RestartReceiptTest(unittest.TestCase):
    def test_it_posts_the_shared_receipt(self):
        rc, posted, read, _ = restart_receipt()
        self.assertEqual(0, rc)
        expected = plan_restart.receipt(EPIC, RUN_ID, by=plan_restart.BY_MEDIC,
                                        cause=plan_restart.CAUSE_ROTATION, attempt=2)
        self.assertEqual([(EPIC, expected, ())], posted)
        self.assertIsNotNone(pipeline_act.read_trailer(posted[0][1]))
        # The whole thread: a busy epic must not bury the receipt.
        read.assert_called_once_with(EPIC, whole_thread=True)

    def test_the_transient_cause(self):
        _, posted, _, _ = restart_receipt(cause=plan_restart.CAUSE_TRANSIENT)
        self.assertTrue(posted[0][1].startswith(
            f"🔁 plan-run-restarted: {EPIC} [run {RUN_ID}] by=medic "
            f"cause={plan_restart.CAUSE_TRANSIENT}"))

    def test_nothing_when_a_comment_already_opens_with_the_once_key(self):
        for cause in plan_restart.CAUSES[:2]:
            with self.subTest(earlier=cause):
                rc, posted, _, said = restart_receipt(bodies=["hello", _receipt(cause)])
                self.assertEqual(0, rc)
                self.assertEqual([], posted)
                self.assertIn(plan_restart.once_key(EPIC, RUN_ID), said)

    def test_another_runs_receipt_does_not_stop_it(self):
        _, posted, _, _ = restart_receipt(
            bodies=[_receipt(plan_restart.CAUSE_ROTATION, run_id="46000000000")])
        self.assertEqual(1, len(posted))

    def test_a_thread_that_cannot_be_read_posts_nothing_and_says_so(self):
        rc, posted, _, said = restart_receipt(read_error=RuntimeError("Linear answered 503"))
        self.assertNotEqual(0, rc)
        self.assertEqual([], posted)
        self.assertIn("::warning", said)

    def test_a_post_that_fails_says_so(self):
        rc, _, _, said = restart_receipt(post_error=RuntimeError("Linear answered 503"))
        self.assertNotEqual(0, rc)
        self.assertIn("::warning", said)

    def test_a_full_thread_is_a_post_that_failed(self):
        rc, _, _, said = restart_receipt(post_return=linear_ops.COMMENT_CAP_CONDITION)
        self.assertNotEqual(0, rc)
        self.assertIn("::warning", said)

    def test_a_card_the_key_cannot_name_is_a_warning_never_a_traceback(self):
        buf, err = io.StringIO(), io.StringIO()
        with mock.patch.object(linear_ops, "comment_bodies") as read, \
                mock.patch.object(linear_ops, "cmd_comment") as post, \
                contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
            rc = medic_retry.main(["restart-receipt", "--card", "not-a-card", "--run-id", RUN_ID,
                                   "--attempt", "2", "--cause", plan_restart.CAUSE_ROTATION])
        self.assertNotEqual(0, rc)
        said = buf.getvalue() + err.getvalue()
        self.assertIn("::warning", said)
        self.assertIn("not-a-card", said)
        read.assert_not_called()
        post.assert_not_called()

    def test_an_unknown_cause_is_refused(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            medic_retry.main(["restart-receipt", "--card", EPIC, "--run-id", RUN_ID,
                              "--attempt", "2", "--cause", "because"])


if __name__ == "__main__":
    unittest.main()
