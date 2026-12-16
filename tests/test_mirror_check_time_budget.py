"""RED-first tests for the mirror check's time allowance (DRE-11042).

`stable` stopped moving on 2026-12-13 partly because the mirror check in
`promote-channel.yml` ran out of time before it finished. Its one shared
budget was 840 seconds (`14 * 60`), a minute inside the step's
`timeout-minutes: 15`, and the suites run one after another, each given what
is left. Three runs on 2026-12-15 PT, all on candidate `e9d29af6`, agent-bureau
`931f2a4`, the same 73 files and the same `ubuntu-latest` image, with each
suite's time as pytest printed it:

    run           cloud  console  demo  infra  scaffold  scripts  console re-read
    49694534890   1.5    212.2    0.0   108.9  9.1       352.4    ran out at 147s
    49698990492   1.9    254.9    0.1   130.2  11.0      over 432 no time left
    49711461843   1.6    180.1    0.0   80.5   7.0       266.4    181.9

The same code on the same image, and every suite slowed by about the same
share, so the runner's speed is the variable. 49698990492's first five suites
took 408 seconds of wall clock, so scripts had 432 left and ran past them.

These tests hold the allowance to that slow runner: a first pass at
49698990492's pace plus one whole console re-read, at 255 seconds, finishes
inside it with margin; a run past it still writes `blocked` naming the suite;
the check stops itself before the step's `timeout-minutes`, and the step sits
inside the job's. Time is a stand-in clock that the stand-in suites advance by
their measured seconds, so nothing here sleeps and nothing is scaled down.
"""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import yaml

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

import mirror_check  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "promote-channel.yml"
JOB = "promote"
STEP = "mirror"

#: The six suites agent-bureau's 73 mirror test files made on 2026-12-15, in
#: the order the check runs them.
SIX = ("cloud", "console", "demo", "infra", "scaffold", "scripts")

#: The minutes the job spends outside the mirror step: the clone and the
#: install before it, and the ten the rest of the job always had (the job's
#: comment, DRE-6496: 35 = 15 + 20).
JOB_OUTSIDE_THE_STEP = 20

#: What the stand-in marks each checkout with, so a stand-in suite can tell
#: which one sits at `<agent-bureau>/.bureau-pipeline` when it runs.
WHICH = "which.txt"


class _Clock:
    """`time.monotonic` for the check: moves only when a stand-in suite says
    it took time."""

    def __init__(self):
        self.now = 1000.0

    def monotonic(self):
        return self.now


class _StandIn:
    """agent-bureau with its six suites, the candidate inside it and `stable`
    beside it, run against a stand-in clock. Each suite takes the seconds
    `paces` gives it — `re_reads` for a run against `stable` — plus
    `mirror_check.SLOW_RUNNER_PROCESS_SECONDS` to start its process, and runs
    past its time limit exactly as the real `run_pytest` does: `_Blocked`,
    after spending the whole limit."""

    def __init__(self, test, *, paces, re_reads, red_on_stable=False):
        tmp = tempfile.TemporaryDirectory()
        test.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.agent_bureau = base / "agent-bureau"
        for name in SIX:
            path = self.agent_bureau / name / "tests" / f"test_{name}_mirror.py"
            path.parent.mkdir(parents=True)
            path.write_text("BUREAU_PIPELINE_DIR = 'read'\n")
        candidate = self.agent_bureau / mirror_check.PIPELINE_DIRNAME
        candidate.mkdir()
        (candidate / WHICH).write_text("candidate")
        self.stable = base / "bureau-pipeline-stable"
        self.stable.mkdir()
        (self.stable / WHICH).write_text("stable")
        self.paces, self.re_reads = paces, re_reads
        self.red_on_stable = red_on_stable
        self.clock = _Clock()
        self.ran = []

    def _pytest_starts(self, python, *, timeout):
        self.clock.now += 1

    def _run_pytest(self, root, targets, *, python, timeout):
        name = mirror_check.suite_of(targets[0])
        which = (Path(root) / mirror_check.PIPELINE_DIRNAME / WHICH).read_text()
        seconds = (self.re_reads if which == "stable" else self.paces)[name]
        seconds += mirror_check.SLOW_RUNNER_PROCESS_SECONDS
        self.ran.append((which, name, timeout))
        if seconds > timeout:
            self.clock.now += timeout
            raise mirror_check._Blocked(
                f"pytest ran past its time limit of {int(timeout)}s")
        self.clock.now += seconds
        node = f"{targets[0]}::test_it"
        red = name == "console" and (which == "candidate" or self.red_on_stable)
        outcome = "failed" if red else "passed"
        return {"results": {node: outcome},
                "totals": {"passed": int(not red), "failed": int(red),
                           "errors": 0, "skipped": 0}}

    def check(self, **kw):
        with mock.patch.object(mirror_check, "time", SimpleNamespace(
                monotonic=self.clock.monotonic)), \
                mock.patch.object(mirror_check, "pytest_starts", self._pytest_starts), \
                mock.patch.object(mirror_check, "run_pytest", self._run_pytest):
            return mirror_check.check(
                self.agent_bureau, self.stable, candidate="c" * 40,
                stable_sha="5" * 40, agent_bureau_sha="a" * 40,
                python=sys.executable, **kw)


def _scaled(paces, by):
    return {name: seconds * by for name, seconds in paces.items()}


class TheSlowRunnerIsWrittenDown(unittest.TestCase):
    """The figures the allowance is held to are in the module, beside it."""

    def test_the_pace_is_run_49698990492s_with_scripts_estimated(self):
        self.assertEqual(mirror_check.SLOW_RUNNER_RUN, 49698990492)
        pace = mirror_check.SLOW_RUNNER_SECONDS
        self.assertEqual(tuple(pace), SIX)
        for name, measured in (("console", 255), ("infra", 130), ("scaffold", 11)):
            with self.subTest(suite=name):
                self.assertEqual(pace[name], measured)
        # Scripts ran past the 432 seconds it was given, so the estimate is
        # over that, never under.
        self.assertGreater(pace["scripts"], 432)
        self.assertEqual(mirror_check.SLOW_RUNNER_RE_READ, {"console": 255})

    def test_the_need_is_the_first_pass_plus_one_console_re_read(self):
        need = (sum(mirror_check.SLOW_RUNNER_SECONDS.values())
                + mirror_check.SLOW_RUNNER_RE_READ["console"]
                + (len(SIX) + 1) * mirror_check.SLOW_RUNNER_PROCESS_SECONDS)
        self.assertEqual(mirror_check.SLOW_RUNNER_NEED_SECONDS, need)

    def test_the_allowance_covers_the_need_with_its_written_margin(self):
        margin = mirror_check.BUDGET_SECONDS - mirror_check.SLOW_RUNNER_NEED_SECONDS
        self.assertEqual(mirror_check.BUDGET_MARGIN_SECONDS, margin)
        # A margin worth the name: a quarter of the need at least, so a runner
        # slower again than 49698990492 still finishes.
        self.assertGreaterEqual(margin, mirror_check.SLOW_RUNNER_NEED_SECONDS / 4)

    def test_the_comment_beside_the_allowance_names_the_runs_and_the_margin(self):
        source = (ROOT / "scripts" / "mirror_check.py").read_text()
        at = source.index("\nBUDGET_SECONDS = ")
        comment = source[source.rindex("\n\n", 0, at):at]
        for run in ("49694534890", "49698990492", "49711461843"):
            with self.subTest(run=run):
                self.assertIn(run, comment)
        self.assertIn(f"{mirror_check.BUDGET_MARGIN_SECONDS} s", comment)
        self.assertIn("timeout-minutes", comment)


class TheSlowRunnerFinishes(unittest.TestCase):
    """`check()` with six stand-in suites at 49698990492's pace and a whole
    console re-read at 255 seconds answers, rather than blocks."""

    def _run(self, **kw):
        trees = _StandIn(self, paces=mirror_check.SLOW_RUNNER_SECONDS,
                         re_reads=mirror_check.SLOW_RUNNER_RE_READ, **kw)
        return trees, trees.check()

    def test_a_red_console_test_green_on_stable_is_failed_not_blocked(self):
        trees, result = self._run()
        self.assertEqual(result["status"], mirror_check.MIRROR_FAILED, result["why"])
        self.assertEqual(result["why"], "")
        self.assertEqual([(w, n) for w, n, _ in trees.ran],
                         [("candidate", n) for n in SIX] + [("stable", "console")])
        self.assertTrue(all(s["status"] != mirror_check.MIRROR_BLOCKED
                            for s in result["suites"]))
        self.assertLessEqual(result["seconds"], mirror_check.BUDGET_SECONDS)

    def test_a_red_console_test_red_on_stable_too_is_passed_not_blocked(self):
        trees, result = self._run(red_on_stable=True)
        self.assertEqual(result["status"], mirror_check.MIRROR_PASSED, result["why"])
        self.assertEqual(len(result["already_red"]), 1)

    def test_the_old_840_seconds_blocks_on_scripts_as_run_49698990492_did(self):
        """The test bites: the same stand-ins under the budget this card
        replaced block, on scripts, as the live run did."""
        trees = _StandIn(self, paces=mirror_check.SLOW_RUNNER_SECONDS,
                         re_reads=mirror_check.SLOW_RUNNER_RE_READ)
        result = trees.check(budget_seconds=14 * 60)
        self.assertEqual(result["status"], mirror_check.MIRROR_BLOCKED)
        self.assertIn("suite scripts: pytest ran past its time limit", result["why"])


class ARunPastTheAllowanceIsStillBlocked(unittest.TestCase):
    def test_a_runner_half_as_slow_again_blocks_naming_the_suite(self):
        trees = _StandIn(self, paces=_scaled(mirror_check.SLOW_RUNNER_SECONDS, 1.5),
                         re_reads=_scaled(mirror_check.SLOW_RUNNER_RE_READ, 1.5))
        result = trees.check()
        self.assertEqual(result["status"], mirror_check.MIRROR_BLOCKED)
        self.assertEqual(result["failing"], [])
        self.assertTrue(result["why"].startswith("suite console: the re-read "
                                                 "against stable: "), result["why"])
        self.assertIn("time limit", result["why"])
        self.assertEqual(result["suites"][0]["name"], "console")
        self.assertEqual(result["suites"][0]["status"], mirror_check.MIRROR_BLOCKED)
        self.assertLessEqual(result["seconds"], mirror_check.BUDGET_SECONDS)

    def test_a_first_pass_past_the_allowance_blocks_naming_scripts(self):
        trees = _StandIn(self, paces=_scaled(mirror_check.SLOW_RUNNER_SECONDS, 2),
                         re_reads=mirror_check.SLOW_RUNNER_RE_READ)
        result = trees.check()
        self.assertEqual(result["status"], mirror_check.MIRROR_BLOCKED)
        self.assertIn("suite scripts: pytest ran past its time limit", result["why"])


def _job():
    doc = yaml.safe_load(WORKFLOW.read_text())
    return doc["jobs"][JOB]


def _step():
    found = [s for s in _job()["steps"] if s.get("id") == STEP]
    assert len(found) == 1, found
    return found[0]


class TheLimitsNest(unittest.TestCase):
    """The check stops itself inside the step's limit, and the step's limit
    sits inside the job's, so a slow run writes `blocked` and never nothing."""

    def test_the_check_stops_a_minute_before_the_step_is_killed(self):
        step = int(_step()["timeout-minutes"]) * 60
        self.assertGreaterEqual(step - mirror_check.BUDGET_SECONDS, 60)

    def test_the_step_sits_inside_the_job_with_the_jobs_other_minutes(self):
        step = int(_step()["timeout-minutes"])
        job = int(_job()["timeout-minutes"])
        self.assertGreaterEqual(job - step, JOB_OUTSIDE_THE_STEP)

    def test_the_step_runs_the_check_at_its_own_budget(self):
        """The step passes no `--budget-seconds`, so the module's allowance is
        the one the live check runs under."""
        self.assertNotIn("--budget-seconds", _step()["run"])


class NearTheLimitWarns(unittest.TestCase):
    """A check that answered but spent 80% of its allowance or more says so,
    once, as a warning in the run — before the next slower runner blocks."""

    def _cli(self, seconds, status=mirror_check.MIRROR_PASSED):
        result = {"status": status, "why": "", "candidate": "c" * 40,
                  "stable": "5" * 40, "agent_bureau_sha": "a" * 40,
                  "tests": 73, "failing": [], "already_red": [], "suites": [],
                  "seconds": seconds}
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(mirror_check, "check", return_value=result), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            mirror_check.main(["run", "--agent-bureau", tmp, "--stable", tmp,
                               "--candidate", "c" * 40, "--agent-bureau-sha",
                               "a" * 40, "--out", str(Path(tmp) / "r.json")])
            written = json.loads((Path(tmp) / "r.json").read_text())
        self.assertEqual(written["seconds"], seconds)
        return [l for l in out.getvalue().splitlines() if l.startswith("::warning")]

    def test_eighty_percent_of_the_allowance_warns(self):
        at = int(mirror_check.BUDGET_SECONDS * 0.8)
        warned = self._cli(at)
        self.assertEqual(len(warned), 1, warned)
        self.assertIn(f"{at}s of its {mirror_check.BUDGET_SECONDS}s", warned[0])

    def test_less_does_not(self):
        self.assertEqual(self._cli(int(mirror_check.BUDGET_SECONDS * 0.8) - 1), [])

    def test_a_blocked_check_does_not_warn_too(self):
        """Blocked already fails the run, loudly; a warning beside it is
        noise."""
        self.assertEqual(self._cli(mirror_check.BUDGET_SECONDS,
                                   status=mirror_check.MIRROR_BLOCKED), [])


if __name__ == "__main__":
    unittest.main()
