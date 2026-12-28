"""A repo that merges one at a time on the latest main sees nothing of merge
sets until it switches them on.

`"merge_sets": 4` in `.github/bureau/merge-recheck.json`, beside
`"require_current_main": true`, lets the holder of the merge slot take up to
three more pull requests with it. Without the key, and with 0, 1 or a value
that is not a whole number, the gate merges one at a time as it did before.
And the key alone does nothing: a repo that does not test against the latest
main has no slot to share.

This file holds the gate to that. Every `gh` call it makes, every wake it
sends, its `current-main:` line and its exit code are compared, evaluation by
evaluation, with what the script made before merge sets existed, recorded at
cd87caf5 in tests/fixtures/merge_set_off_calls.json. The world and the stand-in
`gh` are test_merge_gate_current_main_wiring.py's; `merge_slot.py` and
`order_sensitive_refresh.py` are the real scripts, run by the real gate.

The `repair` paths carry reads added since: the stage is read for those merges too
(DRE-13710), and on a `prelaunch` repo the state of `main` with it.

Re-record only from the scripts as they were before merge sets, in a copy of
the repo at that commit:

    python3 tests/test_merge_set_off_is_unchanged.py --record

Run: python3 -m pytest tests/test_merge_set_off_is_unchanged.py -v
"""

from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = ROOT / "tests" / "fixtures" / "merge_set_off_calls.json"
sys.path.insert(0, str(ROOT / "tests"))

from test_merge_gate_current_main_wiring import (  # noqa: E402
    H, H3, OTHER, RUNNING, UNIT_RED, World, approve, verifier_fail,
)
from test_merge_gate_red_main_hold import answer  # noqa: E402

MAIN_RED = "9f" * 20
STAGES = ("live", "prelaunch")
# The latest-main rule on, as a consumer repo writes it.
ONE_AT_A_TIME = {"order_sensitive_paths": ["migrations/"], "require_current_main": True}
# The rule off: a set has no slot to share.
NO_SLOT = {"order_sensitive_paths": ["migrations/"], "require_current_main": False}
# What `merge_sets` may hold and still mean one at a time.
OFF = {"zero": 0, "one": 1, "negative": -4, "words": "four", "number-as-words": "4",
       "true": True, "fraction": 2.5, "null": None, "list": [4]}


# Each path is the evaluations it takes to walk it, in one world. Every
# evaluation is recorded, so a path's first step is held to the record too.
def current(w):
    """Not behind: claimed, merged, given back."""
    w.open_pr(246, H)
    w.comment(246, approve(H))
    yield w.evaluate(246)


def behind_then_green(w):
    """Behind: refreshed. Then green on the latest main: merged."""
    w.open_pr(246, H)
    w.comment(246, approve(H))
    w.land_on_main(245)
    yield w.evaluate(246)
    w.comment(246, approve(w.head(246)))
    yield w.evaluate(246)


def behind_then_red(w):
    """Behind: refreshed. Then red on the latest main: held, the slot given back."""
    w.open_pr(246, H)
    w.comment(246, approve(H))
    w.land_on_main(245)
    yield w.evaluate(246)
    yield w.evaluate(246, checks=UNIT_RED)


def main_moves_again(w):
    """Refreshed, and main gains another merge before the checks finish."""
    w.open_pr(246, H)
    w.comment(246, approve(H))
    w.land_on_main(245)
    yield w.evaluate(246)
    w.land_on_main(247)
    w.comment(246, approve(w.head(246)))
    yield w.evaluate(246)


def slot_held(w):
    """Another pull request holds the slot: one waiting note, and none the second time."""
    w.open_pr(500, OTHER)
    w.claim(500, OTHER)
    w.open_pr(246, H)
    w.comment(246, approve(H))
    yield w.evaluate(246)
    yield w.evaluate(246)


def holder_with_others_waiting(w):
    """The holder is ready, and two more wait at their current heads. The one
    place a set would form: one at a time, the holder merges alone."""
    w.open_pr(246, H)
    w.claim(246, H)
    w.comment(246, approve(H))
    for number, head in ((247, H3), (500, OTHER)):
        w.open_pr(number, head)
        w.comment(number, approve(head))
        yield w.evaluate(number)
    yield w.evaluate(246)
    yield w.evaluate(247)


def red_checks(w):
    """Red on its own head, not behind."""
    w.open_pr(246, H)
    w.comment(246, approve(H))
    yield w.evaluate(246, checks=UNIT_RED)


def running_checks(w):
    """The holder's checks are still running: it waits and keeps the slot."""
    w.open_pr(246, H)
    w.claim(246, H)
    w.comment(246, approve(H))
    yield w.evaluate(246, checks=RUNNING)


def holder_is_stopped(w):
    """The holder is stopped by the verifier: the slot is given back."""
    w.open_pr(246, H)
    w.claim(246, H)
    w.comment(246, approve(H))
    w.comment(246, verifier_fail(H))
    yield w.evaluate(246)


def repair(w):
    """main is red: the holder gives the slot back and the repair takes it."""
    red = answer("red", sha=MAIN_RED)
    w.open_pr(246, H)
    w.claim(246, H)
    w.comment(246, approve(H))
    yield w.evaluate(246, main=red)
    w.open_pr(301, H3, branch=f"repair/DRE-1-{MAIN_RED[:12]}")
    w.comment(301, approve(H3))
    yield w.evaluate(301, main=red)


def repair_behind(w):
    """main is red, and the repair is behind it: refreshed."""
    w.open_pr(301, H3, branch=f"repair/DRE-1-{MAIN_RED[:12]}")
    w.comment(301, approve(H3))
    w.land_on_main(245)
    yield w.evaluate(301, main=answer("red", sha=MAIN_RED))


PATHS = {fn.__name__.replace("_", "-"): fn for fn in (
    current, behind_then_green, behind_then_red, main_moves_again, slot_held,
    holder_with_others_waiting, red_checks, running_checks, holder_is_stopped,
    repair, repair_behind)}
# The paths the record also holds for a repo without the latest-main rule.
NO_SLOT_PATHS = ("current", "holder-with-others-waiting")
RECORDED = [("one-at-a-time", ONE_AT_A_TIME, PATHS), ("no-slot", NO_SLOT, NO_SLOT_PATHS)]


# The slot's record holds the time it was claimed or given back, and its tag's
# sha is made from that record, so both differ from run to run.
WHEN = re.compile(r"\b(claimed|released)=\S+Z")


def steady(w):
    """What reads an argument the same way on every run."""
    names = {sha: f"<TAG {n}>" for n, sha in enumerate(w.load()["tags"], 1)}
    td = str(w.td)

    def read(text):
        text = WHEN.sub(r"\1=<TIME>", text.replace(td, "<TD>"))
        for sha, name in names.items():
            text = text.replace(sha, name)
        return text
    return read


def walk(test, declaration, stage, path):
    """What each evaluation on the path did, and the evaluations themselves."""
    w = World(test, declaration=declaration, stage=stage, check_lines=False)
    steps, seen, sent = [], [], 0
    for ev in PATHS[path](w):
        read, wakes = steady(w), w.dispatches()
        steps.append({
            "calls": [[read(a) for a in c] for c in ev.calls],
            "wakes": wakes[sent:],
            "current-main": [read(ln) for ln in ev.cm_lines],
            "exit": ev.proc.returncode})
        sent = len(wakes)
        seen.append(ev)
    return steps, seen


def key(base, stage, path):
    return f"{base}/{stage}/{path}"


class OneAtATimeIsUnchangedTest(unittest.TestCase):
    maxDiff = 4000

    def setUp(self):
        self.golden = json.loads(GOLDEN.read_text())

    def compare(self, base, declaration, stages=STAGES, paths=PATHS):
        for stage in stages:
            for path in paths:
                with self.subTest(stage=stage, path=path, declaration=declaration):
                    steps, seen = walk(self, declaration, stage, path)
                    want = self.golden[key(base, stage, path)]
                    self.assertEqual(len(steps), len(want))
                    for got, was, ev in zip(steps, want, seen):
                        self.assertEqual(got, was, ev.explain())

    def test_with_no_key(self):
        self.compare("one-at-a-time", ONE_AT_A_TIME)

    def test_with_a_value_that_is_not_a_set(self):
        # Where a set would form: the path a misread value would show on.
        for name, value in OFF.items():
            with self.subTest(value=name):
                self.compare("one-at-a-time", {**ONE_AT_A_TIME, "merge_sets": value},
                             stages=("prelaunch",),
                             paths=NO_SLOT_PATHS[1:])

    def test_with_the_key_and_no_latest_main_rule(self):
        self.compare("no-slot", {**NO_SLOT, "merge_sets": 4},
                     paths=NO_SLOT_PATHS)


class TheRecordTest(unittest.TestCase):
    """The record holds what each path is named for, so none of it is empty."""

    def setUp(self):
        self.golden = json.loads(GOLDEN.read_text())

    def step(self, path, n, stage="live", base="one-at-a-time"):
        return self.golden[key(base, stage, path)][n]

    @staticmethod
    def merges(step):
        return [c for c in step["calls"] if c[:2] == ["pr", "merge"]]

    @staticmethod
    def updates(step):
        return [c for c in step["calls"] if any(a.endswith("/update-branch") for a in c)]

    def test_every_path_is_recorded(self):
        want = {key(b, s, p) for b, _, paths in RECORDED for s in STAGES for p in paths}
        self.assertEqual(set(self.golden), want)

    def test_each_path_does_what_it_is_named_for(self):
        for stage in STAGES:
            with self.subTest(stage=stage):
                self.assertTrue(self.merges(self.step("current", 0, stage)))
                for path in ("behind-then-green", "behind-then-red", "main-moves-again"):
                    self.assertTrue(self.updates(self.step(path, 0, stage)), path)
                    self.assertFalse(self.merges(self.step(path, 0, stage)), path)
                self.assertTrue(self.merges(self.step("behind-then-green", 1, stage)))
                self.assertFalse(self.merges(self.step("behind-then-red", 1, stage)))
                self.assertTrue(self.step("behind-then-red", 1, stage)["wakes"])
                self.assertTrue(self.updates(self.step("main-moves-again", 1, stage)))
                self.assertEqual(self.step("slot-held", 1, stage)["current-main"],
                                 ["current-main: waiting — slot held by #500"])
                for path in ("red-checks", "running-checks", "holder-is-stopped"):
                    self.assertFalse(self.merges(self.step(path, 0, stage)), path)
                self.assertTrue(self.updates(self.step("repair-behind", 0, stage)))

    def test_the_holder_merges_alone_and_the_next_is_tested_on_its_result(self):
        for stage in STAGES:
            with self.subTest(stage=stage):
                first, second, holder, after = self.golden[
                    key("one-at-a-time", stage, "holder-with-others-waiting")]
                for waiting in (first, second):
                    self.assertEqual(waiting["current-main"],
                                     ["current-main: waiting — slot held by #246"])
                self.assertEqual(len(self.merges(holder)), 1)
                self.assertTrue(self.updates(after))
                self.assertFalse(self.merges(after))

    def test_the_repair_merges_in_a_prelaunch_repo(self):
        steps = self.golden[key("one-at-a-time", "prelaunch", "repair")]
        self.assertFalse(self.merges(steps[0]))
        self.assertTrue(self.merges(steps[1]))


def record():
    """Write the record from this copy's own scripts."""
    class Recorder(unittest.TestCase):
        def runTest(self):
            pass
    recorder, golden = Recorder(), {}
    for base, declaration, paths in RECORDED:
        for stage in STAGES:
            for path in paths:
                golden[key(base, stage, path)], _ = walk(recorder, declaration, stage, path)
    recorder.doCleanups()
    GOLDEN.write_text(json.dumps(golden, indent=1, ensure_ascii=False) + "\n")
    print(f"recorded {len(golden)} paths into {GOLDEN}")


if __name__ == "__main__":
    if "--record" in sys.argv:
        record()
    else:
        unittest.main()
