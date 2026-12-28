"""Where the merge gate makes and lands a set (DRE-12939).

`scripts/evaluate_and_merge.sh` calls `merge_set_run.py` at two points: where the
slot's holder is behind `main`, and where the pull request it woke for is a set's
own. `merge_set_run.py` calls the gate back, once to ask about each member and once
to finish each one after the move. Here that script is a stand-in that says what a
test tells it to, so each case is about the gate alone; its own tests are
tests/test_merge_set_run.py, and tests/test_merge_set_replay.py runs both for real.

Run: python3 -m pytest tests/test_merge_set_wiring.py -v
"""
from __future__ import annotations

import functools
import os
import subprocess  # nosec B404 — the gate's own script, through World
import sys
import unittest
from pathlib import Path
from unittest import mock

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "scripts"))

from test_merge_gate_current_main_wiring import (  # noqa: E402
    H, MIGRATION_PR, ON, QA, UNIT_RED, World, approve, verifier_fail,
)
from test_merge_gate_onboard_branch import gate_job_runs, shell_admits  # noqa: E402

SETS_ON = {**ON, "merge_sets": 4}
SET = "5e" * 20
STAND_IN = '''#!/usr/bin/env python3
import os, sys
open(os.environ["SET_LOG"], "a").write(" ".join(sys.argv[1:]) + "\\n")
sys.stdout.write(os.environ["SET_SAYS"])
sys.exit(int(os.environ.get("SET_EXIT", "0")))
'''


class SetWorld(World):
    def __init__(self, test, declaration=SETS_ON, **kw):
        super().__init__(test, declaration=declaration, **kw)
        script = self.td / ".bureau-pipeline" / "scripts" / "merge_set_run.py"
        if script.is_symlink():
            script.unlink()
        script.write_text(STAND_IN)
        self.log = self.td / "set.log"
        self.log.write_text("")

    def run(self, number, says="", exit_code=0, **kw):
        # One run of the gate, and two minutes for it.
        limited = functools.partial(subprocess.run, timeout=120)
        with mock.patch.object(subprocess, "run", limited), mock.patch.dict(os.environ, {
                "SET_LOG": str(self.log), "SET_SAYS": says, "SET_EXIT": str(exit_code)}):
            return self.evaluate(number, **kw)

    @property
    def asked(self):
        return self.log.read_text().splitlines()

    def behind(self):
        self.open_pr(246, H)
        self.comment(246, approve(H))
        self.land_on_main(245)

    def ask(self, mode, number=246, **kw):
        """The gate as `merge_set_run.py` calls it back."""
        said, facts = self.td / "said.txt", self.td / "facts.sh"
        said.unlink(missing_ok=True)
        with mock.patch.dict(os.environ, {
                "MERGE_SET_MODE": mode, "MERGE_SET_SAYS": str(said),
                "MERGE_SET_FACTS": str(facts)}):
            ev = self.run(number, **kw)
        return ev, said.read_text().strip() if said.exists() else ""


def writes(ev):
    """Every call that could change something."""
    return [c for c in ev.calls if c[:2] in (["pr", "merge"], ["workflow", "run"])
            or any(m in c for m in ("POST", "PUT", "PATCH", "DELETE"))]


class TheHolderIsBehindTest(unittest.TestCase):
    def test_a_set_takes_the_place_of_the_refresh(self):
        w = SetWorld(self)
        w.behind()
        ev = w.run(246, "set=formed\npull=900\nmembers=246,250\ntip=abc\n")
        self.assertEqual(ev.updates, [], ev.explain())
        self.assertEqual(ev.merges, [], ev.explain())
        self.assertEqual((w.slot()["pr"], w.slot()["held"]), (246, True), "it keeps the slot")
        self.assertIn("#900", ev.cm_lines[0])
        asked = w.asked[0]
        self.assertTrue(asked.startswith("form "), asked)
        for part in (f"--pr 246 --head {H}", "--base main", f"--qa-login {QA}",
                     "--script ", "--scratch "):
            self.assertIn(part, asked)

    def test_a_set_already_being_tested_is_left_alone(self):
        w = SetWorld(self)
        w.behind()
        ev = w.run(246, "set=testing\npull=900\n")
        self.assertEqual(ev.updates, [], ev.explain())
        self.assertTrue(w.slot()["held"])

    def test_no_set_refreshes_it_alone(self):
        for says, code in (("set=none\nreason=nothing waits\n", 0), ("", 1), ("set=landed\n", 0)):
            with self.subTest(says=says, code=code):
                w = SetWorld(self)
                w.behind()
                ev = w.run(246, says, code)
                self.assertEqual(len(ev.updates), 1, ev.explain())
                self.assertTrue(ev.cm_lines[0].startswith("current-main: refreshed PR #246"))

    def test_the_next_one_is_sent_to_the_gate_once_the_slot_is_free(self):
        w = SetWorld(self)
        w.behind()
        ev = w.run(246, "set=none\nreason=#246 conflicts\nnudge=250\n", update_branch_error="422")
        self.assertFalse(w.slot()["held"], ev.explain())
        [sent] = [c for c in ev.calls if c[:2] == ["workflow", "run"]]
        self.assertEqual(sent[2], "merge-gate.yml")
        self.assertIn("pr_number=250", sent)

    def test_the_next_one_waits_while_this_one_keeps_the_slot(self):
        w = SetWorld(self)
        w.behind()
        ev = w.run(246, "set=none\nreason=#246 conflicts\nnudge=250\n")
        self.assertEqual(len(ev.updates), 1, ev.explain())
        self.assertFalse([c for c in ev.calls if c[:2] == ["workflow", "run"]], ev.explain())

    def test_without_the_setting_it_is_never_asked(self):
        w = SetWorld(self, declaration=ON)
        w.behind()
        ev = w.run(246, "set=formed\npull=900\n")
        self.assertEqual(w.asked, [])
        self.assertEqual(len(ev.updates), 1, ev.explain())

    def test_a_refresh_for_any_other_reason_is_never_a_set(self):
        w = SetWorld(self, declaration={**SETS_ON, "require_current_main": False})
        w.check_lines = False
        w.open_pr(246, H)
        w.comment(246, approve(H))
        w.land_on_main(245, files=[{"filename": "migrations/0002_main.py", "status": "added"}])
        ev = w.run(246, "set=formed\npull=900\n", pr_files=MIGRATION_PR)
        self.assertEqual(w.asked, [], ev.explain())
        self.assertTrue(any("update-branch" in " ".join(c) for c in ev.calls), ev.explain())

    def test_one_already_on_the_latest_main_merges_at_once(self):
        w = SetWorld(self)
        w.open_pr(246, H)
        w.comment(246, approve(H))
        ev = w.run(246, "set=formed\npull=900\n")
        self.assertEqual(w.asked, [])
        self.assertEqual(len(ev.merges), 1, ev.explain())


class TheSetsOwnPullRequestTest(unittest.TestCase):
    def land(self, says, **kw):
        w = SetWorld(self)
        w.open_pr(900, SET, branch="bot/merge-set")
        return w, w.run(900, says, **kw)

    def test_it_is_landed_and_nothing_else_is_done_with_it(self):
        w, ev = self.land("set=landed\nsha=abc\nmembers=246,250\n")
        self.assertEqual(ev.proc.returncode, 0, ev.explain())
        self.assertEqual(len(w.asked), 1)
        self.assertTrue(w.asked[0].startswith("land "), w.asked)
        self.assertIn("--pr 900", w.asked[0])
        self.assertIn("--script", w.asked[0])
        self.assertEqual(writes(ev), [], ev.explain())
        self.assertIn("landed", ev.cm_lines[0])

    def test_the_one_it_names_goes_back_to_the_gate(self):
        for says in ("set=dropped\nreason=x\nnudge=246\n", "set=split\nmembers=\nnudge=246\n"):
            _, ev = self.land(says)
            self.assertEqual(len(writes(ev)), 1, ev.explain())
            self.assertEqual(writes(ev)[0][:3], ["workflow", "run", "merge-gate.yml"])
            self.assertIn("pr_number=246", writes(ev)[0])

    def test_one_that_is_closed_still_reaches_its_command(self):
        """It may have landed in a run that stopped."""
        for state in ("MERGED", "CLOSED"):
            w, ev = self.land("set=landed\nmembers=246\n", view_over={"state": state})
            self.assertEqual(len(w.asked), 1, ev.explain())

    def test_only_a_number_is_ever_sent_back(self):
        _, ev = self.land("set=dropped\nnudge=246 --ref evil\n")
        self.assertEqual(writes(ev), [], ev.explain())

    def test_a_failure_stops_the_step(self):
        w = SetWorld(self)
        w.check_lines = False
        w.open_pr(900, SET, branch="bot/merge-set")
        self.assertNotEqual(w.run(900, "", 1).proc.returncode, 0)

    def test_ci_on_that_one_branch_reaches_the_gate(self):
        self.assertTrue(gate_job_runs("bot/merge-set"))
        for near in ("bot/merge-set-9", "bot/merge-sets", "x/bot/merge-set", "bot/merge"):
            with self.subTest(branch=near):
                self.assertFalse(gate_job_runs(near))
                self.assertFalse(shell_admits(near))


class TheTimeLimitTest(unittest.TestCase):
    def test_a_repo_that_says_nothing_keeps_ten_minutes(self):
        gate = yaml.safe_load((ROOT / ".github/workflows/merge-gate.yml").read_text())
        limit = gate[True]["workflow_call"]["inputs"]["gate_minutes"]
        self.assertEqual((limit["type"], limit["default"], limit["required"]), ("number", 10, False))
        self.assertIn("${{ inputs.gate_minutes }}",
                      [job.get("timeout-minutes") for job in gate["jobs"].values()])


class AskedAboutOneMemberTest(unittest.TestCase):
    """`check` answers with the gate's own decision and changes nothing."""

    def test_an_approved_one_is_a_merge(self):
        w = SetWorld(self)
        w.behind()
        ev, said = w.ask("check")
        self.assertEqual(said, "merge", ev.explain())
        self.assertEqual(writes(ev), [], ev.explain())
        self.assertIsNone(w.slot(), "it never claims the slot")
        self.assertEqual(w.asked, [])

    def test_one_that_is_stopped_is_not(self):
        w = SetWorld(self)
        w.behind()
        w.comment(246, verifier_fail(H))
        ev, said = w.ask("check")
        self.assertEqual(said, "hold", ev.explain())
        self.assertEqual(writes(ev), [], ev.explain())

    def test_a_red_one_is_not_and_the_slot_stays_where_it_is(self):
        w = SetWorld(self)
        w.behind()
        w.claim(246, H)
        ev, said = w.ask("check", checks=UNIT_RED)
        self.assertNotEqual(said, "merge")
        self.assertEqual(writes(ev), [], ev.explain())
        self.assertTrue(w.slot()["held"])

    def test_one_no_longer_open_gives_no_answer(self):
        w = SetWorld(self)
        w.behind()
        w.check_lines = False
        _, said = w.ask("check", view_over={"state": "CLOSED"})
        self.assertEqual(said, "")


class FinishedAfterTheMoveTest(unittest.TestCase):
    """`finish` does what follows any merge, for a member `check` said yes to."""

    def finish(self, stage, again=None):
        w = SetWorld(self, stage=stage)
        w.check_lines = False
        w.open_pr(246, H, branch="agent/DRE-7-x")
        w.comment(246, approve(H))
        _, said = w.ask("check")
        self.assertEqual(said, "merge")
        with mock.patch.dict(os.environ, again or {}):
            ev, _ = w.ask("finish", view_over={"state": "MERGED"})
        self.assertEqual(ev.proc.returncode, 0, ev.explain())
        return w, ev

    def test_its_card_is_told_and_its_branch_goes(self):
        w, ev = self.finish("live")
        self.assertIn("Auto-merged", (w.td / "linear.log").read_text())
        gone = [c for c in ev.calls if "DELETE" in c]
        self.assertEqual(len(gone), 1, ev.explain())
        self.assertTrue(any(a.endswith("/git/refs/heads/agent/DRE-7-x") for a in gone[0]))

    def test_finished_again_its_card_is_told_when_it_was_not(self):
        w, _ = self.finish("live", again={"MERGE_SET_AGAIN": "yes"})
        log = (w.td / "linear.log").read_text()
        self.assertIn("count-comments", log)
        self.assertIn('"comment"', log)

    def test_the_slot_and_the_sweep_are_not_touched_again(self):
        _, ev = self.finish("live")
        self.assertEqual(ev.slot_calls, [], ev.explain())
        self.assertEqual(ev.wakes, [], ev.explain())
        self.assertEqual(ev.merges, [], ev.explain())

    def test_one_that_was_not_asked_about_is_not_finished(self):
        w = SetWorld(self)
        w.check_lines = False
        w.open_pr(246, H)
        ev, _ = w.ask("finish")
        self.assertNotEqual(ev.proc.returncode, 0)
        self.assertEqual(writes(ev), [])


if __name__ == "__main__":
    unittest.main()


def _advances(name: str) -> list[str]:
    text = (ROOT / "scripts" / name).read_text(encoding="utf-8")
    return [line.strip() for line in text.splitlines()
            if "linear_ops.py advance" in line and not line.lstrip().startswith("#")]


def test_a_sets_member_moves_its_card_as_any_merge_does():
    """The gate's script keeps the one advance line its own tests read, and a member
    finished after its set landed runs the same line, `--not-epic` included."""
    [merge] = _advances("evaluate_and_merge.sh")
    assert _advances("merge_set_steps.sh") == [merge]
