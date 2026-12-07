"""RED-first tests for the agent-result gate (DRE-1346 Fix 1).

Origin (2026-06-12): the Claude execution result can end
{"subtype": "success", "is_error": true} (usage-limit/API death mid-run).
The workflow reported success, so the medic's failed-run path never fired
and dead cards sat as zombies behind a green conclusion. The gate parses
the execution output after the agent step: is_error OR (no agent branch
AND no PR AND no blocker note) fails the job loudly. An honest blocker
note is exempt — that path is working as designed.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

import check_agent_result  # noqa: E402


NO_EVIDENCE = "no agent branch, no PR, no blocker note, and no escalation note"


def verdict(execution=None, branch=False, pr=False, blocker=False, escalation=False):
    return check_agent_result.failure_reason(
        execution,
        branch_exists=branch,
        pr_exists=pr,
        blocker_note=blocker,
        escalation_note=escalation,
    )


class FailureReasonTest(unittest.TestCase):
    def test_is_error_true_fails_even_with_success_subtype(self):
        self.assertEqual(
            verdict({"subtype": "success", "is_error": True}, branch=True, pr=True),
            "execution result has is_error=true",
        )

    def test_no_branch_no_pr_no_blocker_fails(self):
        self.assertEqual(verdict({"is_error": False}), NO_EVIDENCE)

    def test_honest_blocker_is_exempt(self):
        self.assertIsNone(verdict({"is_error": False}, blocker=True))

    def test_honest_escalation_is_exempt(self):
        # DRE-1655: the agent intentionally stopped to ask the CEO a decision —
        # an honest, designed outcome (→ Triage), not a silent death.
        self.assertIsNone(verdict({"is_error": False}, escalation=True))

    def test_clean_success_with_pr_passes(self):
        self.assertIsNone(verdict({"is_error": False}, branch=True, pr=True))

    def test_branch_without_pr_yet_passes_the_gate(self):
        # The wrap-up step owns PR detection/requeue; a pushed branch means
        # the agent did real work — not this gate's failure to report.
        self.assertIsNone(verdict({"is_error": False}, branch=True))

    def test_missing_or_unparseable_execution_file_does_not_fail_alone(self):
        # Action versions move the file around; absence of the result file
        # must not fail an otherwise-evidenced run (branch/PR present).
        self.assertIsNone(verdict(None, branch=True, pr=True))

    def test_missing_execution_file_with_no_evidence_still_fails(self):
        self.assertEqual(verdict(None), NO_EVIDENCE)


class IgnoreIsErrorTest(unittest.TestCase):
    """DRE-1354: the agent-task gate no longer hard-fails on is_error (the Report
    step owns that path now), but a no-evidence silent death still fails."""

    def test_is_error_ignored_when_flag_set(self):
        self.assertIsNone(
            check_agent_result.failure_reason(
                {"is_error": True}, branch_exists=True, ignore_is_error=True
            )
        )

    def test_is_error_still_fails_by_default(self):
        self.assertEqual(
            check_agent_result.failure_reason(
                {"is_error": True}, branch_exists=True
            ),
            "execution result has is_error=true",
        )

    def test_no_evidence_still_fails_even_when_ignoring_is_error(self):
        self.assertEqual(
            check_agent_result.failure_reason(
                {"is_error": True}, branch_exists=False, ignore_is_error=True
            ),
            NO_EVIDENCE,
        )

    def test_is_error_death_helper(self):
        self.assertTrue(check_agent_result.is_error_death({"is_error": True}))
        self.assertFalse(check_agent_result.is_error_death({"is_error": False}))
        self.assertFalse(check_agent_result.is_error_death(None))


class CliTest(unittest.TestCase):
    def _run(self, payload, branch="", pr="", blocker_file="", extra=()):
        with tempfile.TemporaryDirectory() as td:
            exec_path = os.path.join(td, "out.json")
            if payload is not None:
                with open(exec_path, "w") as f:
                    json.dump(payload, f)
            env = {**os.environ, "PATH": os.environ["PATH"]}
            return subprocess.run(
                [sys.executable,
                 os.path.join(os.path.dirname(__file__), "..", "scripts",
                              "check_agent_result.py"),
                 exec_path, branch, pr, blocker_file, *extra],
                capture_output=True, text=True, env=env,
            )

    def test_cli_ignore_is_error_flag_exits_0_with_branch(self):
        p = self._run({"is_error": True}, branch="agent/DRE-1",
                      extra=("--ignore-is-error",))
        self.assertEqual(p.returncode, 0)

    def test_cli_exit_1_on_is_error(self):
        p = self._run({"is_error": True}, branch="agent/DRE-1", pr="http://pr")
        self.assertEqual(p.returncode, 1)
        self.assertIn("is_error", p.stdout + p.stderr)

    def test_cli_exit_0_on_clean_run(self):
        p = self._run({"is_error": False}, branch="agent/DRE-1", pr="http://pr")
        self.assertEqual(p.returncode, 0)

    def test_cli_exit_0_on_blocker_note(self):
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as f:
            f.write("blocked: spec ambiguous")
            blocker = f.name
        try:
            p = self._run({"is_error": False}, blocker_file=blocker)
            self.assertEqual(p.returncode, 0)
        finally:
            os.unlink(blocker)

    def test_cli_exit_0_on_escalation_note(self):
        # DRE-1655: an escalation file (agent stopped to ask the CEO) keeps the
        # gate green with no branch/PR — like a blocker note.
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as f:
            f.write("Should free-tier users see X, or only paid?")
            esc = f.name
        try:
            p = self._run({"is_error": False},
                          extra=("--escalation-file", esc))
            self.assertEqual(p.returncode, 0)
        finally:
            os.unlink(esc)

    def test_cli_empty_escalation_file_does_not_exempt(self):
        # An empty escalation file is not a real escalation — no evidence ⇒ fail.
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as f:
            esc = f.name  # zero bytes
        try:
            p = self._run({"is_error": False},
                          extra=("--escalation-file", esc))
            self.assertEqual(p.returncode, 1)
        finally:
            os.unlink(esc)


class EarlyStopExhaustedTest(unittest.TestCase):
    """DRE-9619: a build that ended its turn with no exit is continued at most
    twice; when the second continuation also stopped early, `early_stop3`
    says `exhausted=true` and the gate fails the run so the medic picks it up
    — unless the card has a pull request after all (pushed by the agent
    through another door, or by `Push rescue`), or the read is unreadable."""

    _run = CliTest._run

    def test_exhausted_with_no_pull_request_fails_naming_the_early_stop(self):
        reason = check_agent_result.failure_reason(
            {"is_error": False}, branch_exists=True, pr_exists=False,
            early_stop_exhausted=True)
        self.assertEqual(reason, check_agent_result.EARLY_STOP_EXHAUSTED)
        self.assertIn("early", reason)
        self.assertIn("2 continuations", reason)

    def test_exhausted_with_a_pull_request_does_not_fail(self):
        self.assertIsNone(check_agent_result.failure_reason(
            {"is_error": False}, branch_exists=True, pr_exists=True,
            early_stop_exhausted=True))

    def test_exhausted_with_the_work_on_the_runner_does_not_fail(self):
        """DRE-3262's waiver holds: `Push rescue` was refused, the commits are
        on the runner and already an artifact, and the Report step is already
        dispatching their delivery. That run did the work — failing it sends
        the medic to redo a card whose patch exists."""
        self.assertIsNone(check_agent_result.failure_reason(
            {"is_error": False}, branch_exists=False, pr_exists=False,
            work_on_runner=True, ignore_is_error=True, claude_outcome="success",
            early_stop_exhausted=True))

    def test_cli_exhausted_with_the_work_on_the_runner_exits_0(self):
        p = self._run({"is_error": False}, branch="",
                      extra=("--ignore-is-error", "--claude-outcome", "success",
                             "--work-on-runner", "true",
                             "--early-stop-exhausted", "true"))
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_cli_exhausted_with_no_pull_request_exits_1(self):
        p = self._run({"is_error": False}, branch="agent/DRE-1-x",
                      extra=("--ignore-is-error", "--claude-outcome", "success",
                             "--early-stop-exhausted", "true"))
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn("2 continuations", p.stdout)
        self.assertIn("early", p.stdout)

    def test_cli_exhausted_with_a_pull_request_exits_0(self):
        for pr in ("https://github.com/o/r/pull/1", "unreadable"):
            with self.subTest(pr=pr):
                p = self._run({"is_error": False}, branch="agent/DRE-1-x", pr=pr,
                              extra=("--early-stop-exhausted", "true"))
                self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_false_leaves_every_existing_outcome_unchanged(self):
        cases = [
            ({"is_error": True}, "agent/DRE-1", "http://pr", ()),
            ({"is_error": True}, "agent/DRE-1", "", ("--ignore-is-error",)),
            ({"is_error": False}, "agent/DRE-1", "http://pr", ()),
            ({"is_error": False}, "agent/DRE-1", "", ()),
            ({"is_error": False}, "", "", ()),
            ({"is_error": False}, "", "", ("--claude-outcome", "cancelled")),
            ({"is_error": False}, "", "", ("--claude-outcome", "skipped")),
            (None, "", "", ()),
        ]
        for payload, branch, pr, extra in cases:
            with self.subTest(payload=payload, branch=branch, pr=pr, extra=extra):
                without = self._run(payload, branch=branch, pr=pr, extra=extra)
                with_false = self._run(payload, branch=branch, pr=pr,
                                       extra=extra + ("--early-stop-exhausted", "false"))
                self.assertEqual(with_false.returncode, without.returncode)
                self.assertEqual(with_false.stdout, without.stdout)


if __name__ == "__main__":
    unittest.main()
