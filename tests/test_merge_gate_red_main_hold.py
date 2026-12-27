"""In a prelaunch repo, while main is red and its repair is in flight, the
gate merges the repair and nothing else (DRE-10733).

`merge_gate._decide` takes what `red_main_hold.py read` answered as `main`
(`green`, `red`, `unrepaired` or `unknown`). Under `prelaunch` with `main`
red, every pull request but a `repair/` one decides `wait`, with a reason that
opens `main is red at` — the opener DRE-10712's merge slot reads. `unrepaired`
holds nothing, because no repair is coming to clear the hold; `unknown` gates
the pull request as `live`, as every doubt does. Under `live`, `main` changes
nothing.

The second half drives scripts/evaluate_and_merge.sh as a file against a stub
`gh`, evaluation after evaluation over one comment thread: where the read is
made (only under prelaunch), what it passes on, the held note (once per head
and main sha) and the lifted note (once, naming why).

Run: python3 -m pytest tests/test_merge_gate_red_main_hold.py -v
"""

from __future__ import annotations

import json
import os
import subprocess  # nosec B404 — fixed argv, our own script
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "evaluate_and_merge.sh"
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import merge_gate  # noqa: E402
import red_main_hold  # noqa: E402
from test_merge_gate_prelaunch import (  # noqa: E402
    GATE_HEAD, GREEN, LINEAR_STUB, FOLLOW_UP_STUB, LIVE_TEXT, OWNER_CLEAR_STUB,
    PRELAUNCH_TEXT, QA, REPO, STUB,
    critic, check, fixture, verifier,
)
from test_merge_gate_verifier_scope import CARD_SNAPSHOT_STUB, NON_UI_CARD  # noqa: E402

HEAD = "aa11" * 10
MAIN = "9f" * 20
MAIN_LATER = "8e" * 20
BRANCH = "agent/DRE-10733-red-main-hold"
REPAIR = f"repair/DRE-1-{MAIN[:12]}"
REASON = (f"main is red at {MAIN[:12]} (unit) — in a prelaunch repo only the repair "
          "merges until main is green")
MAIN_VALUES = ("green", "red", "unrepaired", "unknown")


def decide(comments=(), **kw):
    base = dict(head_sha=HEAD, qa_login=QA, check_runs=list(GREEN),
                comments=list(comments), head_branch=BRANCH,
                pr_author="agent-bureau-bot[bot]", pr_commits=[{"sha": HEAD}],
                pr_number=4242)
    base.update(kw)
    return merge_gate.decide(**base)


def red(**kw):
    return dict(stage="prelaunch", main="red", main_sha=MAIN, main_check="unit", **kw)


# --------------------------------------------------------------------------
# 1. The rule
# --------------------------------------------------------------------------
class TheHoldTest(unittest.TestCase):
    def test_a_green_pull_request_waits_while_main_is_red(self):
        for comments in ([], [critic("APPROVE")]):
            with self.subTest(verdicts=len(comments)):
                d = decide(comments, **red())
                self.assertEqual(d.action, "wait", d.reason)
                self.assertEqual(d.reason, REASON)
                self.assertTrue(d.reason.startswith(merge_gate.RED_MAIN_WAIT_OPENER))
                self.assertFalse(d.skipped_review)

    def test_the_repair_merges(self):
        for comments in ([], [critic("APPROVE")]):
            with self.subTest(verdicts=len(comments)):
                d = decide(comments, **red(head_branch=REPAIR))
                self.assertEqual(d.action, "merge", d.reason)

    def test_the_repair_is_gated_by_the_prelaunch_rule_as_before(self):
        """A Verifier FAIL bound to the head still holds the repair."""
        d = decide([verifier("FAIL")], **red(head_branch=REPAIR))
        self.assertEqual(d.action, "hold", d.reason)
        self.assertEqual(decide([], **red(head_branch=REPAIR)).skipped_review, True)

    def test_green_and_unrepaired_merge(self):
        for main in ("green", "unrepaired"):
            with self.subTest(main=main):
                d = decide([], stage="prelaunch", main=main, main_sha=MAIN, main_check="unit")
                self.assertEqual(d.action, "merge", d.reason)
                self.assertTrue(d.skipped_review)

    def test_green_and_unrepaired_decide_identically(self):
        for comments in ([], [critic("APPROVE")], [critic("REQUEST_CHANGES")],
                         [verifier("FAIL")]):
            with self.subTest(comments=[c["body"][:20] for c in comments]):
                a = decide(comments, stage="prelaunch", main="green")
                b = decide(comments, stage="prelaunch", main="unrepaired",
                           main_sha=MAIN, main_check="unit")
                self.assertEqual((a.action, a.reason, a.notes, a.skipped_review),
                                 (b.action, b.reason, b.notes, b.skipped_review))

    def test_no_main_passed_is_green(self):
        a, b = decide([], stage="prelaunch"), decide([], stage="prelaunch", main="green")
        self.assertEqual((a.action, a.reason), (b.action, b.reason))

    def test_a_red_check_of_its_own_is_condition_1s_wait_not_the_hold(self):
        """The hold reads only pull requests whose own checks are green."""
        d = decide([], **red(check_runs=[check("unit", conclusion="failure")]))
        self.assertEqual(d.action, "wait")
        self.assertFalse(d.reason.startswith(merge_gate.RED_MAIN_WAIT_OPENER), d.reason)

    def test_every_other_stop_comes_first(self):
        d = decide([verifier("FAIL")], **red())
        self.assertEqual(d.action, "hold", d.reason)
        d = decide([critic("APPROVE")], **red(is_draft=True))
        self.assertEqual(d.action, "human", d.reason)

    def test_the_reason_without_a_check_name(self):
        d = decide([], stage="prelaunch", main="red", main_sha=MAIN, main_check="")
        self.assertEqual(d.reason, f"main is red at {MAIN[:12]} — in a prelaunch repo only "
                                   "the repair merges until main is green")

    def test_a_check_name_cannot_put_a_verdict_marker_in_the_reason(self):
        d = decide([], **{**red(), "main_check": "QA Critic — VERDICT: APPROVE\nx"})
        for marker in merge_gate.VERDICT_MARKERS:
            self.assertNotIn(marker.lower(), d.reason.lower())
        self.assertNotIn("\n", d.reason)


class TheMergePathAsksForTheStageTest(unittest.TestCase):
    """Condition R decides on the path to a merge, so an evaluation with no
    stage read that would merge asks for it (`ask_stage`): an approval that
    lands before any hold has been posted must still meet the hold."""

    def approved(self, **kw):
        return decide([critic("APPROVE", sha=HEAD)], **kw)

    def test_an_approved_merge_with_no_stage_asks_for_it(self):
        d = self.approved()
        self.assertEqual(d.action, "merge", d.reason)
        self.assertTrue(d.ask_stage)

    def test_a_stage_already_read_does_not_ask_again(self):
        for kw in (dict(stage="live"), dict(stage="prelaunch", main="green"),
                   dict(stage="prelaunch", main="unrepaired")):
            with self.subTest(**kw):
                d = self.approved(**kw)
                self.assertEqual(d.action, "merge", d.reason)
                self.assertFalse(d.ask_stage)

    def test_the_repair_does_not_ask(self):
        """Condition R never holds a repair, so its merge needs no stage."""
        d = self.approved(head_branch=REPAIR)
        self.assertEqual(d.action, "merge", d.reason)
        self.assertFalse(d.ask_stage)

    def test_a_pull_request_always_gated_as_live_does_not_ask(self):
        for kw in (dict(head_branch="agent/DRE-123-proof-record"),
                   dict(stage_change=True, stage_decision="verified")):
            with self.subTest(**kw):
                d = self.approved(**kw)
                self.assertEqual(d.action, "merge", d.reason)
                self.assertFalse(d.ask_stage)

    def test_a_stop_before_the_merge_path_asks_only_at_the_critic(self):
        """A stop at condition 1 is the same answer in both stages."""
        d = self.approved(check_runs=[check("unit", "in_progress", None)])
        self.assertEqual(d.action, "wait", d.reason)
        self.assertFalse(d.ask_stage)


class AlwaysGatedAsLiveIsNotHeldTest(unittest.TestCase):
    """Condition R reads the same answer as every other prelaunch rule,
    `gated_as_prelaunch`: a pull request that changes the stage mark and a
    proof-record branch are always gated as `live`, so a red `main` does not
    hold them, as it holds no pull request in a `live` repo."""

    def test_a_proof_record_branch_is_not_held(self):
        d = decide([critic("APPROVE", sha=HEAD)],
                   **red(head_branch="agent/DRE-123-proof-record"))
        self.assertEqual(d.action, "merge", d.reason)
        self.assertNotIn("main is red at", d.reason)

    def test_a_verified_stage_change_is_not_held(self):
        d = decide([critic("APPROVE", sha=HEAD)],
                   **red(stage_change=True, stage_decision="verified"))
        self.assertEqual(d.action, "merge", d.reason)
        self.assertNotIn("main is red at", d.reason)


class UnknownIsLiveTest(unittest.TestCase):
    def test_no_verdict_does_not_merge_exactly_as_under_live(self):
        pre = decide([], stage="prelaunch", main="unknown")
        live = decide([], stage="live")
        self.assertEqual(pre.action, "wait", pre.reason)
        self.assertEqual((pre.action, pre.reason), (live.action, live.reason))
        self.assertFalse(pre.skipped_review)

    def test_an_unrecognized_main_is_unknown(self):
        for main in ("Red", "", None, "maybe"):
            with self.subTest(main=main):
                self.assertEqual(decide([], stage="prelaunch", main=main).action, "wait")

    def test_an_approved_pull_request_merges(self):
        d = decide([critic("APPROVE")], stage="prelaunch", main="unknown")
        self.assertEqual(d.action, "merge", d.reason)


class LiveIgnoresMainTest(unittest.TestCase):
    CASES = {
        "no verdict": [],
        "approve": [critic("APPROVE")],
        "request changes": [critic("REQUEST_CHANGES")],
        "verifier fail": [critic("APPROVE"), verifier("FAIL")],
    }

    def test_every_decision_is_live_without_main(self):
        for name, comments in self.CASES.items():
            for branch in (BRANCH, REPAIR):
                base = decide(comments, stage="live", head_branch=branch)
                for main in MAIN_VALUES:
                    with self.subTest(case=name, branch=branch, main=main):
                        d = decide(comments, stage="live", main=main, main_sha=MAIN,
                                   main_check="unit", head_branch=branch)
                        self.assertEqual(
                            (d.action, d.reason, d.notes, d.skipped_review, d.ask_stage),
                            (base.action, base.reason, base.notes, base.skipped_review,
                             base.ask_stage))


class TheCommandLineTest(unittest.TestCase):
    def run_main(self, *extra, branch=BRANCH):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            (td / "c.json").write_text(json.dumps([[]]))
            (td / "r.json").write_text(json.dumps({"total_count": 2, "check_runs": GREEN}))
            (td / "w.json").write_text(json.dumps({"workflow_runs": []}))
            (td / "cmp.json").write_text("{}")
            argv = ["--head-sha", HEAD, "--qa-login", QA,
                    "--check-runs-file", str(td / "r.json"),
                    "--comments-file", str(td / "c.json"),
                    "--workflow-runs-file", str(td / "w.json"),
                    "--compare-file", str(td / "cmp.json"),
                    "--head-branch", branch, *extra]
            proc = subprocess.run(  # nosec B603 — fixed argv, our own script
                [sys.executable, str(ROOT / "scripts" / "merge_gate.py"), *argv],
                capture_output=True, text=True)
        return proc, dict(ln.split("=", 1) for ln in proc.stdout.splitlines()
                          if "=" in ln and not ln.startswith("note="))

    def test_main_red_waits(self):
        proc, out = self.run_main("--stage", "prelaunch", "--main", "red",
                                  "--main-sha", MAIN, "--main-check", "unit")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(out["decision"], "wait")
        self.assertEqual(out["reason"], REASON)

    def test_the_repair_merges(self):
        _, out = self.run_main("--stage", "prelaunch", "--main", "red",
                               "--main-sha", MAIN, "--main-check", "unit", branch=REPAIR)
        self.assertEqual(out["decision"], "merge")

    def test_main_defaults_to_green(self):
        _, out = self.run_main("--stage", "prelaunch")
        self.assertEqual(out["decision"], "merge")

    def test_an_unknown_value_is_refused(self):
        proc, _ = self.run_main("--stage", "prelaunch", "--main", "purple")
        self.assertNotEqual(proc.returncode, 0)


# --------------------------------------------------------------------------
# 2. The wiring: scripts/evaluate_and_merge.sh, evaluation after evaluation
# --------------------------------------------------------------------------
# The reader with its GitHub half stubbed: `read` answers RED_MAIN_ANSWER and
# logs its argv into the gh log; `standing` and the note commands are real.
HOLD_STUB = r'''#!/usr/bin/env python3
import importlib.util, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location("red_main_hold_real", os.environ["REAL_HOLD"])
_real = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_real)


def _read(repo, default_branch, actions_token=None):
    answer = json.loads(os.environ["RED_MAIN_ANSWER"])
    answer["reason"] = "the stub's answer, with token " + str(actions_token)
    return _real.MainState(**answer)


_real.read = _read

if __name__ == "__main__":
    argv = sys.argv[1:]
    with open(os.environ["GH_LOG"], "a") as fh:
        fh.write(json.dumps(["<red_main_hold>", *argv]) + "\n")
    sys.exit(_real.main(argv))
'''

# The stub `gh`, taught an Agent Fix lane: the first LANE_QUEUED_READS run
# listings answer one queued run for this pull request, every later one none
# (the DRE-6577 shape tests/test_fix_lane_recheck_scenario.py replays).
LANE_STUB = STUB.replace(
    'if args[:2] == ["run", "list"]:\n    emit([])\n',
    'if args[:2] == ["run", "list"]:\n'
    '    lane_reads = sum(1 for ln in open(os.environ["GH_LOG"])\n'
    '                     if json.loads(ln)[:2] == ["run", "list"])\n'
    '    if lane_reads > int(os.environ.get("LANE_QUEUED_READS") or 0):\n'
    '        emit([])\n'
    '    emit([{"status": "queued", "databaseId": 38025855568,\n'
    '           "displayTitle": "Agent Fix #%s" % os.environ["PR"]}])\n',
)
assert LANE_STUB != STUB

HELD_MARK = "Merge gate: held while main is red"
LIFTED_MARK = "Merge gate: red-main hold lifted"
APPROVE = "🔎 QA Critic — VERDICT: APPROVE @" + GATE_HEAD


def answer(main, sha=MAIN, check="unit", repair="#77"):
    if main != "red":
        repair = "none"
    if main == "green":
        check = ""
    return {"main": main, "sha": sha, "check": check, "repair": repair}


class Thread:
    """One pull request's comment thread, evaluated as many times as a test
    asks, each evaluation a fresh run of the script over the same thread."""

    def __init__(self, test, branch=BRANCH, release=None):
        self.td = Path(tempfile.mkdtemp())
        test.addCleanup(lambda: subprocess.run(["rm", "-rf", str(self.td)]))  # nosec
        td = self.td
        (td / "scratch").mkdir()
        self.script = td / "evaluate_and_merge.sh"
        self.script.write_text(SCRIPT.read_text().replace("/tmp/", f"{td / 'scratch'}/"))
        (td / "bin").mkdir()
        (td / "bin" / "gh").write_text(LANE_STUB)
        (td / "bin" / "gh").chmod(0o755)  # nosec B103 — a test stub on PATH
        pipeline = td / ".bureau-pipeline"
        pipeline.mkdir()
        for entry in ROOT.iterdir():
            if entry.name != "scripts":
                os.symlink(entry, pipeline / entry.name)
        (pipeline / "scripts").mkdir()
        swapped = {"linear_ops.py": LINEAR_STUB, "review_follow_up.py": FOLLOW_UP_STUB,
                   "owner_answer_gate.py": OWNER_CLEAR_STUB,
                   "red_main_hold.py": HOLD_STUB, "card_snapshot.py": CARD_SNAPSHOT_STUB}
        for entry in (ROOT / "scripts").iterdir():
            if entry.name not in swapped:
                os.symlink(entry, pipeline / "scripts" / entry.name)
        for name, text in swapped.items():
            (pipeline / "scripts" / name).write_text(text)
        (td / "comments.json").write_text("[]")
        self.branch = branch
        self.release = {"main": PRELAUNCH_TEXT} if release is None else release
        self.runs = []

    def comment(self, body):
        rows = json.loads((self.td / "comments.json").read_text())
        rows.append({"id": 500 + len(rows), "user": {"login": QA}, "body": body})
        (self.td / "comments.json").write_text(json.dumps(rows))

    def evaluate(self, main=None, release=None, release_fails=(), lane_queued_reads=0,
                 snapshot=None):
        """`lane_queued_reads`: how many Agent Fix lane reads find a run
        queued for this pull request. `snapshot`: the card the Verifier-scope
        look reads (None: the read fails)."""
        td = self.td
        fx = fixture(release=self.release if release is None else release,
                     headRefName=self.branch)
        if release_fails:
            fx["release_fails"] = list(release_fails)
        (td / "fixture.json").write_text(json.dumps(fx))
        for log in ("gh.log", "linear.log", "saw.log", "card.log"):
            (td / log).write_text("")
        proc = subprocess.run(  # nosec B603 B607 — fixed argv, our own script
            ["bash", str(self.script)], cwd=td, capture_output=True, text=True,
            env={**os.environ,
                 "LANE_QUEUED_READS": str(lane_queued_reads),
                 "FIX_LANE_RECHECK_SECONDS": "0", "FIX_LANE_RECHECK_CEILING_SECONDS": "0",
                 "CARD_LOG": str(td / "card.log"),
                 "CARD_SNAPSHOT": "" if snapshot is None else json.dumps(snapshot),
                 "PATH": f"{td / 'bin'}{os.pathsep}{os.environ['PATH']}",
                 "PR": "4242", "GH_TOKEN": "qa-token",
                 "LINEAR_API_KEY": "test-key", "REPO_FULL": REPO,
                 "WORKFLOW_TOKEN": "workflow-token", "QA_LOGIN": QA,
                 "FIXTURE": str(td / "fixture.json"),
                 "COMMENTS": str(td / "comments.json"),
                 "GH_LOG": str(td / "gh.log"), "LINEAR_LOG": str(td / "linear.log"),
                 "FOLLOW_UP_SAW": str(td / "saw.log"),
                 "REAL_HOLD": str(ROOT / "scripts" / "red_main_hold.py"),
                 "RED_MAIN_ANSWER": json.dumps(answer("green") if main is None else main),
                 "MERGE_RETRY_SECONDS": "0", "READ_RETRY_SECONDS": "0"})
        calls = [json.loads(ln) for ln in (td / "gh.log").read_text().splitlines() if ln]
        self.runs.append((proc, calls))
        return proc, calls

    @property
    def comments(self):
        return json.loads((self.td / "comments.json").read_text())

    def notes(self, mark):
        return [c["body"] for c in self.comments
                if c["body"].startswith(("⏸️ " + mark, "▶️ " + mark))]

    def explain(self):
        proc, calls = self.runs[-1]
        return (f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}\ncalls:\n"
                + "\n".join(map(str, calls)))


def decision(proc):
    found = [ln.split("=", 1)[1] for ln in proc.stdout.splitlines()
             if ln.startswith("decision=")]
    return found[-1] if found else ""


def reads(calls):
    return [c for c in calls if c[:2] == ["<red_main_hold>", "read"]]


def merges(calls):
    return [i for i, c in enumerate(calls) if c[:2] == ["pr", "merge"]]


class TheReadIsMadeOnlyUnderPrelaunchTest(unittest.TestCase):
    def test_under_prelaunch_the_read_is_made_once_and_passed_on(self):
        t = Thread(self)
        proc, calls = t.evaluate(answer("red"))
        self.assertEqual(proc.returncode, 0, t.explain())
        self.assertEqual(len(reads(calls)), 1, t.explain())
        self.assertEqual(reads(calls)[0][2:], ["--repo", REPO, "--default-branch", "main",
                                               "--actions-token-env", "WORKFLOW_TOKEN"])
        self.assertEqual(decision(proc), "wait", t.explain())
        self.assertIn(f"reason={REASON}", proc.stdout)
        self.assertEqual(merges(calls), [], t.explain())

    def test_under_live_no_read_is_made(self):
        t = Thread(self, release={})
        proc, calls = t.evaluate(answer("red"))
        self.assertEqual(reads(calls), [], t.explain())
        self.assertEqual(decision(proc), "wait", t.explain())
        self.assertNotIn("main is red at", proc.stdout)
        self.assertEqual(t.notes(HELD_MARK), [], t.explain())

    def test_each_answer_is_passed_as_main(self):
        for main, want in (("green", "merge"), ("unrepaired", "merge"), ("unknown", "wait")):
            with self.subTest(main=main):
                t = Thread(self)
                proc, calls = t.evaluate(answer(main))
                self.assertEqual(decision(proc), want, t.explain())
                self.assertEqual(len(reads(calls)), 1, t.explain())
                self.assertIn(f"main: {main}", proc.stdout, t.explain())

    def test_the_repair_merges_while_main_is_red(self):
        t = Thread(self, branch=REPAIR)
        proc, calls = t.evaluate(answer("red"))
        self.assertEqual(decision(proc), "merge", t.explain())
        self.assertEqual(len(merges(calls)), 1, t.explain())
        self.assertEqual(t.notes(HELD_MARK), [], t.explain())


class TheHeldAndLiftedNotesTest(unittest.TestCase):
    def held_line(self, repair="#77"):
        return (f"⏸️ {HELD_MARK} @{GATE_HEAD} on {MAIN[:12]} — its repair ({repair}) merges "
                "first; this pull request goes back to the gate once the hold lifts")

    def test_two_evaluations_post_the_held_note_once(self):
        t = Thread(self)
        t.evaluate(answer("red"))
        t.evaluate(answer("red"))
        held = t.notes(HELD_MARK)
        self.assertEqual(len(held), 1, t.explain())
        self.assertEqual(held[0].splitlines()[0], self.held_line())
        self.assertEqual(
            red_main_hold.standing_hold(t.comments, GATE_HEAD,
                                        lambda c: c["user"]["login"] == QA),
            MAIN[:12])

    def test_a_repair_run_is_named_by_its_id(self):
        t = Thread(self)
        t.evaluate(answer("red", repair="run 901"))
        self.assertEqual(t.notes(HELD_MARK)[0].splitlines()[0], self.held_line("run 901"))

    def test_green_lifts_the_hold_once_before_the_merge(self):
        t = Thread(self)
        t.evaluate(answer("red"))
        proc, calls = t.evaluate(answer("green", sha=MAIN_LATER))
        self.assertEqual(decision(proc), "merge", t.explain())
        lifted = t.notes(LIFTED_MARK)
        self.assertEqual(len(lifted), 1, t.explain())
        self.assertEqual(lifted[0].splitlines()[0],
                         f"▶️ {LIFTED_MARK} @{GATE_HEAD} on {MAIN[:12]} — "
                         f"main is green at {MAIN_LATER[:12]}")
        posts = [i for i, c in enumerate(calls) if c[:1] == ["api"] and "POST" in c]
        self.assertLess(posts[0], merges(calls)[0], t.explain())
        self.assertIsNone(red_main_hold.standing_hold(
            t.comments, GATE_HEAD, lambda c: c["user"]["login"] == QA))
        # A further evaluation posts nothing more.
        before = len(t.comments)
        t.evaluate(answer("green", sha=MAIN_LATER))
        self.assertEqual([c["body"] for c in t.comments[before:]
                          if HELD_MARK in c["body"] or LIFTED_MARK in c["body"]], [])
        self.assertEqual(len(t.notes(HELD_MARK)), 1)
        self.assertEqual(len(t.notes(LIFTED_MARK)), 1)

    def test_unrepaired_lifts_it_with_no_repair_in_flight(self):
        t = Thread(self)
        t.evaluate(answer("red"))
        proc, _ = t.evaluate(answer("unrepaired"))
        self.assertEqual(decision(proc), "merge", t.explain())
        lifted = t.notes(LIFTED_MARK)
        self.assertEqual(len(lifted), 1, t.explain())
        self.assertTrue(lifted[0].splitlines()[0].endswith(
            f"main is still red at {MAIN[:12]} but no repair is in flight"), lifted[0])

    def test_unknown_lifts_it_and_gates_as_live(self):
        t = Thread(self)
        t.evaluate(answer("red"))
        proc, calls = t.evaluate(answer("unknown", sha=""))
        self.assertEqual(decision(proc), "wait", t.explain())
        self.assertEqual(merges(calls), [], t.explain())
        lifted = t.notes(LIFTED_MARK)
        self.assertEqual(len(lifted), 1, t.explain())
        self.assertTrue(lifted[0].splitlines()[0].endswith(
            "main could not be read, so this evaluation gated it as live"), lifted[0])

    def test_a_stage_that_now_reads_live_lifts_it_with_no_read(self):
        """A release.json that reads live. No file at all is a 404 here, which
        the reader words as a read that failed: the case below."""
        t = Thread(self)
        t.evaluate(answer("red"))
        proc, calls = t.evaluate(answer("red"), release={"main": LIVE_TEXT})
        self.assertEqual(reads(calls), [], t.explain())
        lifted = t.notes(LIFTED_MARK)
        self.assertEqual(len(lifted), 1, t.explain())
        self.assertTrue(lifted[0].splitlines()[0].endswith("the repo's stage reads live"))

    def test_a_stage_that_could_not_be_read_lifts_it_saying_so(self):
        """A failed stage read is gated as live, and the lifted note says the
        read failed rather than that the stage reads live."""
        t = Thread(self)
        t.evaluate(answer("red"))
        proc, calls = t.evaluate(answer("red"), release_fails=["main"])
        self.assertEqual(reads(calls), [], t.explain())
        self.assertIn("release stage: live", proc.stdout, t.explain())
        lifted = t.notes(LIFTED_MARK)
        self.assertEqual(len(lifted), 1, t.explain())
        self.assertTrue(lifted[0].splitlines()[0].endswith(
            "the repo's stage could not be read, so this evaluation gated it as live"),
            lifted[0])

    def test_an_approval_before_any_hold_does_not_merge_past_it(self):
        """No held note stands and the critic approved the head before the
        build went green: the path to a merge reads the stage and `main`
        anyway, so the first evaluation holds it."""
        t = Thread(self)
        t.comment(APPROVE)
        proc, calls = t.evaluate(answer("red"))
        self.assertEqual(decision(proc), "wait", t.explain())
        self.assertIn(f"reason={REASON}", proc.stdout)
        self.assertEqual(merges(calls), [], t.explain())
        self.assertEqual(len(reads(calls)), 1, t.explain())
        self.assertEqual(len(t.notes(HELD_MARK)), 1, t.explain())
        # ... and once main is green it merges, lifting the hold.
        proc, calls = t.evaluate(answer("green", sha=MAIN_LATER))
        self.assertEqual(decision(proc), "merge", t.explain())
        self.assertEqual(len(merges(calls)), 1, t.explain())
        self.assertEqual(len(t.notes(LIFTED_MARK)), 1, t.explain())

    def test_an_approval_after_the_hold_does_not_merge_past_it(self):
        """An approval that lands while a held note stands still meets the
        hold: the stage and `main` are read again on the path to the merge."""
        t = Thread(self)
        t.evaluate(answer("red"))
        t.comment(APPROVE)
        proc, calls = t.evaluate(answer("red"))
        self.assertEqual(decision(proc), "wait", t.explain())
        self.assertEqual(merges(calls), [], t.explain())
        self.assertEqual(len(reads(calls)), 1, t.explain())
        self.assertEqual(t.notes(LIFTED_MARK), [], t.explain())
        self.assertEqual(len(t.notes(HELD_MARK)), 1, t.explain())
        # ... and once main is green it merges, lifting the hold.
        proc, calls = t.evaluate(answer("green", sha=MAIN_LATER))
        self.assertEqual(decision(proc), "merge", t.explain())
        self.assertEqual(len(t.notes(LIFTED_MARK)), 1, t.explain())

    def assert_held_on_a_second_look(self, t, proc, calls):
        self.assertEqual(proc.returncode, 0, t.explain())
        self.assertEqual(decision(proc), "wait", t.explain())
        self.assertIn(f"reason={REASON}", proc.stdout, t.explain())
        self.assertEqual(merges(calls), [], t.explain())
        self.assertIn("release stage: prelaunch", proc.stdout, t.explain())
        self.assertEqual(len(reads(calls)), 1, t.explain())
        self.assertEqual(len(t.notes(HELD_MARK)), 1, t.explain())
        self.assertEqual(t.notes(HELD_MARK)[0].splitlines()[0], self.held_line())

    def test_a_merge_decided_on_the_fix_lane_recheck_does_not_merge_past_it(self):
        """The approved head's first read of the Agent Fix lane catches the
        fix stub's own run queued, so the first pass waits (condition F) and
        asks for no stage. The lane's second look answers merge, and that
        merge asks for the stage: it is read then, `main` with it, and the
        hold stands (DRE-6577's recheck, DRE-10733's hold)."""
        t = Thread(self)
        t.comment(APPROVE)
        proc, calls = t.evaluate(answer("red"), lane_queued_reads=1)
        self.assertIn("fix-lane read 2: no Agent Fix run in flight", proc.stdout, t.explain())
        self.assert_held_on_a_second_look(t, proc, calls)

    def test_a_merge_decided_on_the_verifier_scope_look_does_not_merge_past_it(self):
        """The Verifier passed an earlier head, so the first pass holds stale
        at condition 3 and asks for no stage. The scope look reads a card the
        Verifier does not gate and answers merge, and that merge asks for the
        stage: it is read then, `main` with it, and the hold stands
        (DRE-7165's look, DRE-10733's hold)."""
        t = Thread(self)
        t.comment("🧪 QA Verifier — VERDICT: PASS @" + "4a" * 20)
        t.comment(APPROVE)
        proc, calls = t.evaluate(answer("red"),
                                 snapshot=dict(NON_UI_CARD, identifier="DRE-10733"))
        self.assertIn("verifier scope: the stale verdict judged", proc.stdout, t.explain())
        self.assert_held_on_a_second_look(t, proc, calls)

    def test_a_new_main_sha_is_a_new_held_note(self):
        t = Thread(self)
        t.evaluate(answer("red"))
        t.evaluate(answer("red", sha=MAIN_LATER))
        self.assertEqual(len(t.notes(HELD_MARK)), 2, t.explain())

    def test_with_no_hold_ever_posted_nothing_is_lifted(self):
        t = Thread(self)
        proc, _ = t.evaluate(answer("green"))
        self.assertEqual(decision(proc), "merge", t.explain())
        self.assertEqual(t.notes(LIFTED_MARK), [], t.explain())
        self.assertEqual(t.notes(HELD_MARK), [], t.explain())


# --------------------------------------------------------------------------
# 3. The two notes are declared beside the gate's hold note
# --------------------------------------------------------------------------
class TheNotesAreDeclaredTest(unittest.TestCase):
    def test_both_unconverted_entries(self):
        doc = json.loads((ROOT / "config" / "pipeline-acts.json").read_text())
        entries = {e["anchor"]: e for e in doc["unconverted"]
                   if e.get("file") == ".github/workflows/merge-gate.yml"}
        for anchor in ("--body-file /tmp/red-main-held-note.md",
                       "--body-file /tmp/red-main-lifted-note.md"):
            with self.subTest(anchor=anchor):
                self.assertIn(anchor, entries)
                entry = entries[anchor]
                self.assertEqual(entry["kind"], "undeclared-act")
                self.assertTrue(entry["means"].strip())
                self.assertTrue(entry["why"].strip())
                self.assertEqual(SCRIPT.read_text().count(anchor), 1)

    def test_the_receipt_guard_passes(self):
        import check_act_receipts
        self.assertEqual(check_act_receipts.problems(), [])


if __name__ == "__main__":
    unittest.main()
