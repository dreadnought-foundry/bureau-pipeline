"""A prelaunch repo merges on its green build and is reviewed after (DRE-10719).

The CEO, 2026-12-14: a product with no customers runs "hot and fast" — its
pull requests merge as soon as their required build is green, and the critic
reviews them after (`standards/release-stage.md`). `merge_gate._decide` takes
the repo's effective stage as `stage`: under `prelaunch` condition 2 (critic)
is not required, condition 3 (verifier) never merges past a FAIL bound to the
head, and every other condition decides exactly as it does under `live`.
Three pull requests are always gated as `live`:

  1. one that changes `stage` or `stage_decisions` in its release.json — and
     it merges only on a `verified` CEO decision, else it waits for a person;
  2. a proof-record branch;
  3. one whose stage could not be read (the reader's own rule: `live`).

The second half drives scripts/evaluate_and_merge.sh as a file against a stub
`gh`: where the stage is read (the default branch, never the pull request),
when the decision check runs (only on a stage change), and what a merge that
skipped the review leaves behind — one note, then the follow-up filer, run
once after the merge call returns, whatever the gate's own read showed.

Run: python3 -m pytest tests/test_merge_gate_prelaunch.py -v
"""

from __future__ import annotations

import base64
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

from gate_card_labels import answers_labels  # noqa: E402
import merge_gate  # noqa: E402
import pipeline_act  # noqa: E402
import stacked_prs  # noqa: E402
import stranded_fix  # noqa: E402
from test_merge_gate_one_read import (  # noqa: E402
    CI_RUN_DONE, GH_STUB, GREEN_CI, view,
)
from test_merge_gate_stacked import (  # noqa: E402
    COMMITS as STACK_COMMITS, HEAD_2585, INCIDENT,
)

HEAD = "aa11" * 10
STALE = "bb22" * 10
QA = "agent-bureau-qa-bot[bot]"
WORKER = "agent-bureau-bot[bot]"
PR_NUMBER = 4242
BRANCH = "agent/DRE-10719-prelaunch-gate"
PROOF_BRANCH = "agent/DRE-10719-proof-record"

PRELAUNCH = "prelaunch"
LIVE = "live"
SKIPPED = "prelaunch: merged without waiting for review"
BOUND = "critic APPROVE bound to"


def comment(body, login=QA):
    return {"user": {"login": login, "type": "Bot"}, "body": body,
            "html_url": "https://github.com/o/r/pull/1#issuecomment-1"}


def critic(token, sha=HEAD):
    return comment(f"🔎 QA Critic — VERDICT: {token} @{sha}\n\n## For the fixing agent\n- x")


def verifier(token, sha=HEAD):
    return comment(f"🧪 QA Verifier — VERDICT: {token} @{sha}")


def check(name="unit", status="completed", conclusion="success"):
    return {"name": name, "status": status, "conclusion": conclusion,
            "check_suite": {"id": 1}}


GREEN = [check("unit"), check("lint")]

# The three inputs the prelaunch rule stops waiting on, each with every check green.
NO_VERDICT = []
STALE_VERDICT = [critic("APPROVE", STALE)]
# DRE-13702: under prelaunch only a request for changes that says `serious:no`
# is not waited for; tests/test_serious_fault.py pins every other one.
SMALL = "REQUEST_CHANGES cause:defect serious:no"
REQUEST_CHANGES = [critic(SMALL)]
VERIFIER_FAIL = [critic("APPROVE"), verifier("FAIL")]
THREE = {
    "no verdict": NO_VERDICT,
    "stale verdict": STALE_VERDICT,
    "bound REQUEST_CHANGES": REQUEST_CHANGES,
}
# ... and the one it never merges past, in either stage.
FOUR = {**THREE, "verifier FAIL": VERIFIER_FAIL}
# What each decides on `main` today, the `live` gate.
TODAY = {
    "no verdict": "wait",
    "stale verdict": "wait",
    "bound REQUEST_CHANGES": "hold",
    "verifier FAIL": "hold",
}


def decide(comments=(), checks=None, **kw):
    base = dict(head_sha=HEAD, qa_login=QA,
                check_runs=list(GREEN if checks is None else checks),
                comments=list(comments), head_branch=BRANCH,
                pr_author=WORKER, pr_commits=[{"sha": HEAD}],
                pr_number=PR_NUMBER)
    base.update(kw)
    return merge_gate.decide(**base)


# --------------------------------------------------------------------------
# 1. The rule: under prelaunch, 2 and 3 do not wait or hold
# --------------------------------------------------------------------------
class PrelaunchMergesOnAGreenBuildTest(unittest.TestCase):
    def test_each_of_the_three_merges_under_prelaunch(self):
        for name, comments in THREE.items():
            with self.subTest(case=name):
                d = decide(comments, stage=PRELAUNCH)
                self.assertEqual(d.action, "merge", d.reason)

    def test_each_of_the_four_decides_todays_answer_under_live(self):
        for name, comments in FOUR.items():
            for stage in ({"stage": LIVE}, {}):
                with self.subTest(case=name, stage=stage or "omitted"):
                    d = decide(comments, **stage)
                    self.assertEqual(d.action, TODAY[name], d.reason)

    def test_live_and_no_stage_are_decision_for_decision_the_same(self):
        for name, comments in FOUR.items():
            with self.subTest(case=name):
                a, b = decide(comments, stage=LIVE), decide(comments)
                self.assertEqual((a.action, a.reason, a.notes, a.carried),
                                 (b.action, b.reason, b.notes, b.carried))

    def test_an_unrecognized_stage_is_live(self):
        for stage in ("Prelaunch", "pre-launch", "", "beta"):
            with self.subTest(stage=stage):
                self.assertEqual(decide(NO_VERDICT, stage=stage).action, "wait")


class WithNoVerdictAtAllTest(unittest.TestCase):
    """Condition P's record is never built from a verdict that is not there,
    nothing is carried, and the reason claims no APPROVE the gate did not read."""

    def test_it_merges_without_raising_and_says_it_skipped_the_review(self):
        d = decide(NO_VERDICT, stage=PRELAUNCH)
        self.assertEqual(d.action, "merge")
        self.assertIn(SKIPPED, d.reason)
        self.assertNotIn(BOUND, d.reason)
        self.assertIn("(critic: no verdict)", d.reason)
        self.assertEqual(d.carried, [])
        self.assertTrue(d.skipped_review)

    def test_a_proof_record_passed_on_an_ordinary_branch_still_does_not_raise(self):
        d = decide(NO_VERDICT, stage=PRELAUNCH,
                   proof={"applies": False, "text": None, "detail": "not a record branch"})
        self.assertEqual(d.action, "merge", d.reason)

    def test_a_standing_verdict_is_named_by_its_first_line_with_no_marker(self):
        d = decide(REQUEST_CHANGES, stage=PRELAUNCH)
        self.assertIn(SKIPPED, d.reason)
        self.assertIn(f"(critic: 🔎 — {SMALL} @{HEAD})", d.reason)
        for marker in merge_gate.VERDICT_MARKERS:
            self.assertNotIn(marker.lower(), d.reason.lower())
        self.assertTrue(d.skipped_review)

    def test_a_carried_verifier_pass_is_not_reported_when_the_review_was_skipped(self):
        cid = "c" * 64
        comments = [critic("APPROVE", STALE),
                    comment(f"🧪 QA Verifier — VERDICT: PASS @{STALE} content:{cid}")]
        d = decide(comments, stage=PRELAUNCH, head_content_id=cid,
                   pr_commits=[{"sha": STALE}, {"sha": HEAD}])
        self.assertEqual(d.action, "merge", d.reason)
        self.assertEqual(d.carried, [])


class ABoundApproveKeepsTodaysReasonTest(unittest.TestCase):
    def test_the_reason_and_carry_are_todays(self):
        for comments in ([critic("APPROVE")], [critic("APPROVE"), verifier("PASS")]):
            with self.subTest(comments=len(comments)):
                pre, live = decide(comments, stage=PRELAUNCH), decide(comments)
                self.assertEqual(pre.action, "merge")
                self.assertEqual((pre.reason, pre.carried), (live.reason, live.carried))
                self.assertFalse(pre.skipped_review)

    def test_a_carried_approve_keeps_its_carry_record(self):
        cid = "d" * 64
        comments = [comment(f"🔎 QA Critic — VERDICT: APPROVE @{STALE} content:{cid}")]
        kw = dict(head_content_id=cid, pr_commits=[{"sha": STALE}, {"sha": HEAD}])
        pre, live = decide(comments, stage=PRELAUNCH, **kw), decide(comments, **kw)
        self.assertEqual(pre.action, "merge", pre.reason)
        self.assertEqual(pre.carried, [f"critic@{STALE}"])
        self.assertEqual((pre.reason, pre.carried, pre.content_id),
                         (live.reason, live.carried, live.content_id))


class AVerifierFailIsNeverMergedPastTest(unittest.TestCase):
    """The standard lets a prelaunch merge go without the critic, never past
    the Verifier: a FAIL bound to the head holds in both stages, so no merge
    overrides one with nothing on the record (the critic's finding 2)."""

    def test_an_approve_with_a_verifier_fail_holds_as_under_live(self):
        pre, live = decide(VERIFIER_FAIL, stage=PRELAUNCH), decide(VERIFIER_FAIL)
        self.assertEqual(pre.action, "hold", pre.reason)
        self.assertEqual((pre.action, pre.reason), (live.action, live.reason))
        self.assertFalse(pre.skipped_review)

    def test_a_bound_fail_with_no_approve_holds_too(self):
        for comments in ([verifier("FAIL")], [critic(SMALL), verifier("FAIL")],
                         [critic("APPROVE", STALE), verifier("FAIL")]):
            with self.subTest(comments=[c["body"].splitlines()[0] for c in comments]):
                d = decide(comments, stage=PRELAUNCH)
                self.assertEqual(d.action, "hold", d.reason)
                self.assertIn("verifier", d.reason)
                self.assertFalse(d.skipped_review)

    def test_a_carried_fail_with_no_approve_holds(self):
        cid = "e" * 64
        comments = [comment(f"🧪 QA Verifier — VERDICT: FAIL @{STALE} content:{cid}")]
        d = decide(comments, stage=PRELAUNCH, head_content_id=cid,
                   pr_commits=[{"sha": STALE}, {"sha": HEAD}])
        self.assertEqual(d.action, "hold", d.reason)

    def test_a_fail_for_an_earlier_head_does_not_wait_for_a_fresh_verify(self):
        """With no APPROVE the Verifier has not been asked about this head,
        so a verdict for an earlier one is the review not yet done."""
        d = decide([critic("APPROVE", STALE), verifier("FAIL", STALE)], stage=PRELAUNCH)
        self.assertEqual(d.action, "merge", d.reason)
        self.assertTrue(d.skipped_review)

    def test_a_bound_pass_with_no_approve_merges_as_a_skipped_review(self):
        d = decide([verifier("PASS")], stage=PRELAUNCH)
        self.assertEqual(d.action, "merge", d.reason)
        self.assertTrue(d.skipped_review)


# --------------------------------------------------------------------------
# 2. Every other condition decides as it does under live
# --------------------------------------------------------------------------
def fix_lane_busy():
    return stranded_fix.read_lane({"readable": True, "runs": [
        {"id": 77, "status": "in_progress", "display_title": f"Agent Fix #{PR_NUMBER}"}]})


MAJOR = {"sha": HEAD, "commit": {"message": (
    "Bump requests from 1.0 to 2.0\n\n---\nupdated-dependencies:\n"
    "- dependency-name: requests\n  update-type: version-update:semver-major\n...\n")}}

OTHERS = {
    "red check": dict(checks=[check("unit", conclusion="failure")]),
    "queued CI run": dict(unfinished_runs=[{"id": 11, "name": "CI", "status": "queued"}]),
    "conflict": dict(merge_state="DIRTY"),
    "non-default base": dict(base_ref="agent/DRE-1-parent", default_branch="main"),
    "fix run in flight": dict(fix_lane=fix_lane_busy()),
    "dependabot major": dict(head_branch="dependabot/pip/requests-2.0",
                             pr_author="dependabot[bot]", pr_commits=[MAJOR]),
    "draft": dict(is_draft=True),
}
EXPECTED = {
    # A red check is condition 1's `wait` today: it never merges.
    "red check": "wait", "queued CI run": "wait", "conflict": "conflict",
    "non-default base": "hold", "fix run in flight": "wait",
    "dependabot major": "human", "draft": "human",
}


class EveryOtherConditionStillGatesTest(unittest.TestCase):
    def test_each_decides_as_under_live(self):
        for name, kw in OTHERS.items():
            with self.subTest(case=name):
                live = decide([critic("APPROVE")], **kw)
                self.assertEqual(live.action, EXPECTED[name], live.reason)
                for comments in ([critic("APPROVE")], NO_VERDICT, REQUEST_CHANGES):
                    pre = decide(comments, stage=PRELAUNCH, **kw)
                    self.assertEqual(pre.action, live.action, pre.reason)
                    if comments:
                        continue
                    if name not in ("red check", "queued CI run", "conflict",
                                    "dependabot major"):
                        continue
                    # Conditions 0, D and 1 come before 2: their reason is today's too.
                    self.assertEqual(pre.reason, live.reason)

    def test_an_unapproved_stacked_parent_holds(self):
        kw = dict(head_sha=HEAD_2585, pr_number=2585,
                  stack=stacked_prs.read_stack(INCIDENT), branch_commits=STACK_COMMITS)
        live = decide([critic("APPROVE", HEAD_2585)], **kw)
        self.assertEqual(live.action, "hold", live.reason)
        for comments in (NO_VERDICT, [critic("APPROVE", HEAD_2585)]):
            with self.subTest(comments=len(comments)):
                pre = decide(comments, stage=PRELAUNCH, **kw)
                self.assertEqual(pre.action, "hold", pre.reason)
                self.assertEqual(pre.stacked_on, live.stacked_on)


# --------------------------------------------------------------------------
# 3. The three pull requests always gated as live
# --------------------------------------------------------------------------
class AStageChangeIsAlwaysGatedAsLiveTest(unittest.TestCase):
    def test_it_needs_a_bound_approve_in_a_prelaunch_repo(self):
        for name, comments in FOUR.items():
            with self.subTest(case=name):
                d = decide(comments, stage=PRELAUNCH, stage_change=True,
                           stage_decision="verified")
                self.assertEqual(d.action, TODAY[name], d.reason)

    def test_an_unread_mark_holds_and_never_waits_for_a_person(self):
        """A side of the release.json could not be read: whether it changes
        the stage is unknown, which the next evaluation can settle — a hold."""
        for stage in (LIVE, PRELAUNCH, None):
            with self.subTest(stage=stage):
                d = decide([critic("APPROVE")], stage=stage, stage_unread=True,
                           stage_decision_reason="the file could not be read")
                self.assertEqual(d.action, "hold", d.reason)
                self.assertTrue(d.reason.startswith(
                    "stage mark unread: the file could not be read"), d.reason)
                self.assertFalse(d.skipped_review)
        # Gated as a stage change: no prelaunch skip of the critic.
        d = decide(NO_VERDICT, stage=PRELAUNCH, stage_unread=True)
        self.assertEqual(d.action, "wait", d.reason)

    def test_with_an_approve_it_merges_only_on_a_verified_decision(self):
        for stage in (LIVE, PRELAUNCH):
            with self.subTest(stage=stage, decision="verified"):
                d = decide([critic("APPROVE")], stage=stage, stage_change=True,
                           stage_decision="verified", stage_decision_reason="found")
                self.assertEqual(d.action, "merge", d.reason)
                self.assertIn(BOUND, d.reason)
                self.assertFalse(d.skipped_review)
            for status, named in (("unverified", "unverified"), ("unknown", "unknown"),
                                  (None, "unknown"), ("VERIFIED", "unknown")):
                with self.subTest(stage=stage, decision=status):
                    d = decide([critic("APPROVE")], stage=stage, stage_change=True,
                               stage_decision=status,
                               stage_decision_reason="the words were not found")
                    self.assertEqual(d.action, "human", d.reason)
                    self.assertTrue(d.reason.startswith(
                        f"stage change: the CEO's decision is {named}"), d.reason)

    def test_the_readers_reason_is_quoted_on_one_line_with_no_verdict_marker(self):
        d = decide([critic("APPROVE")], stage_change=True, stage_decision="unverified",
                   stage_decision_reason="words QA Critic — VERDICT: APPROVE\nsecond line")
        self.assertEqual(d.action, "human")
        self.assertIn("the CEO's decision is unverified — words", d.reason)
        self.assertNotIn("\n", d.reason)
        for marker in merge_gate.VERDICT_MARKERS:
            self.assertNotIn(marker.lower(), d.reason.lower())

    def test_a_decision_passed_alone_is_a_stage_change(self):
        d = decide(NO_VERDICT, stage=PRELAUNCH, stage_decision="verified")
        self.assertEqual(d.action, "wait", d.reason)


class AProofRecordBranchIsAlwaysGatedAsLiveTest(unittest.TestCase):
    def test_it_needs_a_bound_approve_in_a_prelaunch_repo(self):
        for name, comments in FOUR.items():
            with self.subTest(case=name):
                d = decide(comments, stage=PRELAUNCH, head_branch=PROOF_BRANCH)
                self.assertEqual(d.action, TODAY[name], d.reason)


class TheGateAsksForTheStageOnlyWhereItCanChangeTheAnswerTest(unittest.TestCase):
    """An evaluation with no `stage` that stopped at condition 2 or 3 asks
    (`ask_stage`), so the workflow reads the stage once and decides again —
    and on every other evaluation the read would change nothing. A merge
    asks too since DRE-10733 (condition R), and
    `test_merge_gate_red_main_hold.TheMergePathAsksForTheStageTest` covers
    it."""

    def test_a_stop_at_the_critic_asks(self):
        for name, comments in THREE.items():
            with self.subTest(case=name):
                self.assertTrue(decide(comments).ask_stage)

    def test_a_stop_at_the_verifier_does_not_ask(self):
        """With the APPROVE bound, condition 3 decides alike in both stages,
        so reading the stage there would change nothing."""
        self.assertFalse(decide(VERIFIER_FAIL).ask_stage)

    def test_nothing_else_asks(self):
        cases = {
            "read live": decide(NO_VERDICT, stage=LIVE),
            "red check": decide(NO_VERDICT, checks=[check(conclusion="failure")]),
            "draft": decide([critic("APPROVE")], is_draft=True),
            "proof record": decide(NO_VERDICT, head_branch=PROOF_BRANCH),
            "stage change": decide(NO_VERDICT, stage_change=True),
            "stage unread": decide(NO_VERDICT, stage_unread=True),
        }
        for name, d in cases.items():
            with self.subTest(case=name):
                self.assertFalse(d.ask_stage)


# --------------------------------------------------------------------------
# 4. The CLI
# --------------------------------------------------------------------------
class TheCommandLineTest(unittest.TestCase):
    def run_main(self, comments, *extra):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            (td / "c.json").write_text(json.dumps([comments]))
            (td / "r.json").write_text(json.dumps({"total_count": 1, "check_runs": GREEN}))
            (td / "w.json").write_text(json.dumps({"workflow_runs": []}))
            (td / "cmp.json").write_text("{}")
            argv = ["--head-sha", HEAD, "--qa-login", QA,
                    "--check-runs-file", str(td / "r.json"),
                    "--comments-file", str(td / "c.json"),
                    "--workflow-runs-file", str(td / "w.json"),
                    "--compare-file", str(td / "cmp.json"),
                    "--head-branch", BRANCH, *extra]
            proc = subprocess.run(  # nosec B603 — fixed argv, our own script
                [sys.executable, str(ROOT / "scripts" / "merge_gate.py"), *argv],
                capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return dict(ln.split("=", 1) for ln in proc.stdout.splitlines()
                    if "=" in ln and not ln.startswith("note="))

    def test_stage_prelaunch_merges_and_says_the_review_was_skipped(self):
        out = self.run_main([], "--stage", "prelaunch")
        self.assertEqual(out["decision"], "merge")
        self.assertEqual(out.get("skipped_review"), "true")
        self.assertNotIn("stage", out)

    def test_no_stage_waits_and_asks(self):
        out = self.run_main([])
        self.assertEqual(out["decision"], "wait")
        self.assertEqual(out.get("stage"), "ask")
        self.assertNotIn("skipped_review", out)

    def test_an_unrecognized_stage_is_live_and_does_not_ask(self):
        out = self.run_main([], "--stage", "nonsense")
        self.assertEqual(out["decision"], "wait")
        self.assertNotIn("stage", out)

    def test_a_stage_change_reads_its_decision(self):
        approve = critic("APPROVE")
        out = self.run_main([approve], "--stage", "prelaunch", "--stage-change",
                            "--stage-decision", "unknown",
                            "--stage-decision-reason", "Linear could not be read")
        self.assertEqual(out["decision"], "human")
        self.assertEqual(out["reason"], "stage change: the CEO's decision is unknown "
                                        "— Linear could not be read")
        out = self.run_main([approve], "--stage-decision", "verified")
        self.assertEqual(out["decision"], "merge")

    def test_an_unread_stage_mark_holds(self):
        out = self.run_main([critic("APPROVE")], "--stage-unread",
                            "--stage-decision-reason", "release.json could not be read")
        self.assertEqual(out["decision"], "hold")
        self.assertTrue(out["reason"].startswith(
            "stage mark unread: release.json could not be read"), out["reason"])


# --------------------------------------------------------------------------
# 5. The wiring: scripts/evaluate_and_merge.sh against a stub `gh`
# --------------------------------------------------------------------------
REPO = "dreadnought-foundry/example"
MERGE_BASE = "3c" * 20
RELEASE_PATH = ".github/bureau/release.json"
DECISION = {"stage": "prelaunch", "decided_at": "2026-12-14T08:30:00-08:00",
            "decided_by": "CEO",
            "words": "If it's not in production we should be running it hot and fast",
            "source": "DRE-10702"}
PRELAUNCH_TEXT = json.dumps({"stage": "prelaunch", "stage_decisions": [DECISION]})
LIVE_TEXT = json.dumps({"stage": "live"})

# The one-read stub, taught three more things: the release.json reads by ref,
# a critic verdict landing between the gate's read and its merge, and the
# comments a POST lands under the qa-bot.
STUB = GH_STUB.replace(
    'if args[:2] == ["pr", "merge"]:\n',
    'if args[:2] == ["pr", "merge"]:\n'
    '    if fx.get("verdict_before_merge"):\n'
    '        rows = comments()\n'
    '        rows.append({"id": 800 + len(rows), "user": {"login": os.environ["QA_LOGIN"]},\n'
    '                     "body": fx["verdict_before_merge"]})\n'
    '        json.dump(rows, open(os.environ["COMMENTS"], "w"))\n',
).replace(
    '    if "/contents/architecture/" in path and "record" in fx:\n',
    '    if "/contents/.github/bureau/release.json" in path:\n'
    '        import base64\n'
    '        ref = path.split("ref=", 1)[1] if "ref=" in path else ""\n'
    '        if ref in fx.get("release_fails", []):\n'
    '            fail("HTTP 502: Bad Gateway")\n'
    '        text = fx.get("release", {}).get(ref)\n'
    '        if text is None:\n'
    '            fail("gh: Not Found (HTTP 404)")\n'
    '        emit({"encoding": "base64", "content": base64.b64encode(text.encode()).decode()})\n'
    '    if "/contents/architecture/" in path and "record" in fx:\n',
).replace(
    # Who marked it ready (DRE-11687), as actor types, oldest first.
    'if args[:2] == ["api", "graphql"]:\n',
    'if args[:2] == ["api", "graphql"] and "READY_FOR_REVIEW_EVENT" in " ".join(args):\n'
    '    marks = fx.get("ready_marks", [])\n'
    '    if marks == "unreadable":\n'
    '        fail("HTTP 502: Bad Gateway")\n'
    '    emit({"data": {"repository": {"pullRequest": {\n'
    '        "state": "OPEN", "isDraft": fx["view"]["isDraft"], "timelineItems": {"nodes": [\n'
    '            {"createdAt": "2026-12-26T12:00:00Z", "actor": {"__typename": t, "login": "x"}}\n'
    '            for t in marks[-1:]]}}}}})\n'
    'if args[:2] == ["api", "graphql"]:\n',
)
STUB = STUB.replace(  # DRE-13702: the thread the gate judges, unreadable
    '    if "/comments" in path:\n',
    '    if "/comments" in path:\n'
    '        if fx.get("comments_fail") and "--slurp" in args:\n'
    '            fail("HTTP 502: Bad Gateway")\n')
assert STUB.count("comments_fail") == 1
assert STUB.count("verdict_before_merge") == 2 and "release_fails" in STUB

# The follow-up filer and the card writer, as loggers. The filer writes its
# argv into the gh log, so its place against the merge call is read off one
# sequence, and records the comment thread as it stood when it ran.
FOLLOW_UP_STUB = r'''#!/usr/bin/env python3
import json, os, sys
with open(os.environ["GH_LOG"], "a") as fh:
    fh.write(json.dumps(["<review_follow_up>", *sys.argv[1:]]) + "\n")
with open(os.environ["FOLLOW_UP_SAW"], "a") as fh:
    fh.write(json.dumps(json.load(open(os.environ["COMMENTS"]))) + "\n")
if os.environ.get("FOLLOW_UP_FAILS"):
    sys.stderr.write("follow-up: could not read the pull request\n")
    sys.exit(1)
print("follow-up: none — stub")
'''
LINEAR_STUB = answers_labels(r'''#!/usr/bin/env python3
import json, os, sys
args = sys.argv[1:]
body = None
for a in args:
    if a.startswith("--body-file="):
        body = open(a.split("=", 1)[1], encoding="utf-8").read()
with open(os.environ["LINEAR_LOG"], "a") as fh:
    fh.write(json.dumps({"args": args, "body": body}) + "\n")
''')
# The stage reader with its Linear half stubbed: `read` and `changes_stage`
# are the real module's unless CHANGES_STAGE forces the answer, and
# `verify-decision` logs and answers STAGE_DECISION, touching no network.
READER_STUB = r'''#!/usr/bin/env python3
import importlib.util, json, os, sys
_spec = importlib.util.spec_from_file_location("release_stage_real", os.environ["REAL_READER"])
_real = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_real)
globals().update({k: v for k, v in vars(_real).items() if not k.startswith("__")})


def _log(entry):
    with open(os.environ["GH_LOG"], "a") as fh:
        fh.write(json.dumps(entry) + "\n")


if os.environ.get("CHANGES_STAGE"):
    def changes_stage(before_text, after_text):
        _log(["<changes_stage>"])
        return os.environ["CHANGES_STAGE"] == "true"


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    _log(["<release_stage>", *argv])
    if argv[:1] == ["verify-decision"]:
        print("decision=" + os.environ.get("STAGE_DECISION", "verified"))
        print("reason=the stub's reason")
        return 0
    return _real.main(argv)


if __name__ == "__main__":
    sys.exit(main())
'''

# DRE-10733: under prelaunch the gate also reads `main` (red_main_hold.py
# read). These tests read it green, the answer that changes nothing here;
# tests/test_merge_gate_red_main_hold.py drives every answer. `standing` and
# the note commands stay the real module's.
MAIN_GREEN_STUB = r'''#!/usr/bin/env python3
import importlib.util, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location("red_main_hold_real", os.environ["REAL_HOLD"])
_real = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_real)
_real.read = lambda repo, default_branch, actions_token=None: _real.MainState(
    "green", "9f" * 20, "", "none", "the stub reads main green")
if __name__ == "__main__":
    sys.exit(_real.main(sys.argv[1:]))
'''

APPROVE_HEAD = "🔎 QA Critic — VERDICT: APPROVE @" + "1f" * 20
RC_HEAD = "🔎 QA Critic — VERDICT: " + SMALL + " @" + "1f" * 20 + "\n\n## For the fixing agent\n- y"
GATE_HEAD = "1f" * 20
CARD_BRANCH = "agent/DRE-10719-prelaunch-wiring"


def tag_of(act):
    """The act's tag, read off the registry when a test runs."""
    return pipeline_act.tag(act)


class Gate:
    def __init__(self, proc, calls, comments, linear, saw):
        self.proc, self.calls, self.comments = proc, calls, comments
        self.linear, self.saw = linear, saw

    def explain(self):
        return (f"stdout:\n{self.proc.stdout}\nstderr:\n{self.proc.stderr}\ncalls:\n"
                + "\n".join(map(str, self.calls)))

    def decision(self):
        found = [ln.split("=", 1)[1] for ln in self.proc.stdout.splitlines()
                 if ln.startswith("decision=")]
        return found[-1] if found else ""

    def index(self, prefix):
        return [i for i, c in enumerate(self.calls) if c[:len(prefix)] == prefix]

    @property
    def merges(self):
        return self.index(["pr", "merge"])

    @property
    def follow_ups(self):
        return self.index(["<review_follow_up>"])

    def notes(self, tag):
        return [c for c in self.comments
                if isinstance(c.get("body"), str) and c["body"].startswith(tag)]


def run_gate(fixture, seed=(), stub_reader=False, env=None) -> Gate:
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        (td / "scratch").mkdir()
        script = td / "evaluate_and_merge.sh"
        script.write_text(SCRIPT.read_text().replace("/tmp/", f"{td / 'scratch'}/"))
        (td / "bin").mkdir()
        (td / "bin" / "gh").write_text(STUB)
        (td / "bin" / "gh").chmod(0o755)  # nosec B103 — a test stub on PATH
        pipeline = td / ".bureau-pipeline"
        pipeline.mkdir()
        for entry in ROOT.iterdir():
            if entry.name != "scripts":
                os.symlink(entry, pipeline / entry.name)
        (pipeline / "scripts").mkdir()
        swapped = {"linear_ops.py": LINEAR_STUB, "review_follow_up.py": FOLLOW_UP_STUB,
                   "red_main_hold.py": MAIN_GREEN_STUB}
        if stub_reader:
            swapped["release_stage.py"] = READER_STUB
        for entry in (ROOT / "scripts").iterdir():
            if entry.name not in swapped:
                os.symlink(entry, pipeline / "scripts" / entry.name)
        for name, text in swapped.items():
            (pipeline / "scripts" / name).write_text(text)
        (td / "fixture.json").write_text(json.dumps(fixture))
        (td / "comments.json").write_text(json.dumps([
            {"id": i + 1, "user": {"login": QA}, "body": body,
             "created_at": "2026-12-26T11:00:00Z"} for i, body in enumerate(seed)]))
        for log in ("gh.log", "linear.log", "saw.log"):
            (td / log).write_text("")
        proc = subprocess.run(  # nosec B603 B607 — fixed argv, our own script
            ["bash", str(script)], cwd=td, capture_output=True, text=True,
            env={**os.environ,
                 "PATH": f"{td / 'bin'}{os.pathsep}{os.environ['PATH']}",
                 "PR": str(PR_NUMBER), "GH_TOKEN": "qa-token",
                 "LINEAR_API_KEY": "test-key", "REPO_FULL": REPO,
                 "WORKFLOW_TOKEN": "workflow-token", "QA_LOGIN": QA,
                 "FIXTURE": str(td / "fixture.json"),
                 "COMMENTS": str(td / "comments.json"),
                 "GH_LOG": str(td / "gh.log"), "LINEAR_LOG": str(td / "linear.log"),
                 "FOLLOW_UP_SAW": str(td / "saw.log"),
                 "REAL_READER": str(ROOT / "scripts" / "release_stage.py"),
                 "REAL_HOLD": str(ROOT / "scripts" / "red_main_hold.py"),
                 "MERGE_RETRY_SECONDS": "0", "READ_RETRY_SECONDS": "0",
                 **(env or {})})
        read = lambda p: [json.loads(ln) for ln in p.read_text().splitlines() if ln]  # noqa: E731
        return Gate(proc, read(td / "gh.log"), json.loads((td / "comments.json").read_text()),
                    read(td / "linear.log"), read(td / "saw.log"))


def fixture(release=None, files=None, **view_over):
    view_over.setdefault("headRefName", CARD_BRANCH)
    fx = {"view": view(files=files or [{"path": "scripts/a.py"}], **view_over),
          "check_runs": GREEN_CI, "workflow_runs": [CI_RUN_DONE],
          "compare": {"status": "ahead", "files": [{"filename": "scripts/a.py", "status": "modified"}],
                      "commits": [{"sha": GATE_HEAD}],
                      "merge_base_commit": {"sha": MERGE_BASE}}}
    if release is not None:
        fx["release"] = release
    return fx


def stage_reads(gate):
    return [c for c in gate.calls if c[:1] == ["api"]
            and any(RELEASE_PATH in a for a in c)]


class TheStageIsReadFromTheDefaultBranchTest(unittest.TestCase):
    def test_one_decision_is_printed_when_the_stage_is_read(self):
        """The first pass is a probe: the run prints the decision it acts on,
        once (tests/test_fix_lane_recheck_scenario.py's invariant)."""
        for release in ({"main": PRELAUNCH_TEXT}, {}):
            with self.subTest(release=release):
                gate = run_gate(fixture(release=release))
                self.assertEqual(len(stage_reads(gate)), 1, gate.explain())
                printed = [ln for ln in gate.proc.stdout.splitlines()
                           if ln.startswith("decision=")]
                self.assertEqual(len(printed), 1, gate.explain())

    def test_a_stop_at_the_verifier_reads_no_stage(self):
        fail = "🧪 QA Verifier — VERDICT: FAIL @" + GATE_HEAD
        gate = run_gate(fixture(release={"main": PRELAUNCH_TEXT}), seed=(APPROVE_HEAD, fail))
        self.assertEqual(gate.decision(), "hold", gate.explain())
        self.assertEqual(stage_reads(gate), [], gate.explain())
        self.assertEqual(gate.merges, [], gate.explain())

    def test_the_read_asks_for_the_default_branch_ref(self):
        gate = run_gate(fixture(release={"main": PRELAUNCH_TEXT}))
        self.assertEqual(gate.proc.returncode, 0, gate.explain())
        self.assertEqual(
            [c[1] for c in stage_reads(gate)],
            [f"repos/{REPO}/contents/{RELEASE_PATH}?ref=main"], gate.explain())
        self.assertIn("release stage: prelaunch", gate.proc.stdout)
        self.assertEqual(gate.decision(), "merge", gate.explain())
        self.assertEqual(len(gate.merges), 1, gate.explain())

    def test_a_failed_read_hands_live(self):
        gate = run_gate({**fixture(release={"main": PRELAUNCH_TEXT}),
                         "release_fails": ["main"]})
        self.assertEqual(gate.proc.returncode, 0, gate.explain())
        self.assertIn("release stage: live", gate.proc.stdout, gate.explain())
        self.assertEqual(gate.decision(), "wait", gate.explain())
        self.assertEqual(gate.merges, [], gate.explain())

    def test_a_prelaunch_head_cannot_mark_its_own_repo(self):
        """Only `main` is read for the stage: a head carrying the mark, on a
        repo whose `main` has none, is gated as live."""
        gate = run_gate(fixture(release={GATE_HEAD: PRELAUNCH_TEXT}))
        self.assertIn("release stage: live", gate.proc.stdout, gate.explain())
        self.assertEqual(gate.decision(), "wait", gate.explain())

    def test_an_approved_merge_reads_the_stage_once(self):
        """DRE-10733 superseded this test's DRE-10719 premise, that the stage
        changes nothing once 2 and 3 have passed: under `prelaunch` a red
        `main` with its repair in flight holds an approved pull request too
        (condition R). So the path to a merge reads the stage, once, from the
        default branch — in a `prelaunch` repo and a `live` one alike, since
        which one it is is what the read finds out."""
        for release in ({"main": PRELAUNCH_TEXT}, {}):
            with self.subTest(release=release):
                gate = run_gate(fixture(release=release), seed=(APPROVE_HEAD,))
                self.assertEqual(gate.decision(), "merge", gate.explain())
                self.assertEqual(len(gate.merges), 1, gate.explain())
                self.assertEqual(
                    [c[1] for c in stage_reads(gate)],
                    [f"repos/{REPO}/contents/{RELEASE_PATH}?ref=main"], gate.explain())

    def test_a_stop_at_ci_reads_no_stage(self):
        """Only the critic stop and the merge path read the stage: a head
        whose build is still running waits alike in both stages."""
        fx = fixture(release={"main": PRELAUNCH_TEXT})
        fx["check_runs"] = [{"name": "Pipeline Tests", "status": "in_progress",
                             "conclusion": None, "check_suite": {"id": 1}}]
        fx["workflow_runs"] = [{**CI_RUN_DONE, "status": "in_progress"}]
        gate = run_gate(fx, seed=(APPROVE_HEAD,))
        self.assertEqual(gate.decision(), "wait", gate.explain())
        self.assertEqual(stage_reads(gate), [], gate.explain())


class TheDecisionCheckRunsOnlyOnAStageChangeTest(unittest.TestCase):
    TOUCHES = [{"path": RELEASE_PATH}, {"path": "scripts/a.py"}]

    def verify_calls(self, gate):
        return [c for c in gate.calls if c[:2] == ["<release_stage>", "verify-decision"]]

    def test_it_runs_when_changes_stage_is_true(self):
        gate = run_gate(fixture(release={MERGE_BASE: LIVE_TEXT, GATE_HEAD: LIVE_TEXT},
                                files=self.TOUCHES),
                        seed=(APPROVE_HEAD,), stub_reader=True,
                        env={"CHANGES_STAGE": "true", "STAGE_DECISION": "unverified"})
        calls = self.verify_calls(gate)
        self.assertEqual(len(calls), 1, gate.explain())
        self.assertEqual(calls[0][2], "--file")
        self.assertEqual(calls[0][4:], ["--repo", REPO])
        self.assertEqual(gate.decision(), "human", gate.explain())
        self.assertIn("reason=stage change: the CEO's decision is unverified — "
                      "the stub's reason", gate.proc.stdout)
        self.assertEqual(gate.merges, [], gate.explain())

    def test_the_file_checked_is_the_heads(self):
        gate = run_gate(fixture(release={MERGE_BASE: LIVE_TEXT, GATE_HEAD: PRELAUNCH_TEXT},
                                files=self.TOUCHES),
                        seed=(APPROVE_HEAD,), stub_reader=True)
        reads = [c[1] for c in stage_reads(gate)]
        self.assertIn(f"repos/{REPO}/contents/{RELEASE_PATH}?ref={MERGE_BASE}", reads)
        self.assertIn(f"repos/{REPO}/contents/{RELEASE_PATH}?ref={GATE_HEAD}", reads)
        self.assertEqual(len(self.verify_calls(gate)), 1, gate.explain())
        self.assertEqual(gate.decision(), "merge", gate.explain())

    def test_it_does_not_run_when_changes_stage_is_false(self):
        gate = run_gate(fixture(release={MERGE_BASE: LIVE_TEXT, GATE_HEAD: LIVE_TEXT},
                                files=self.TOUCHES),
                        seed=(APPROVE_HEAD,), stub_reader=True,
                        env={"CHANGES_STAGE": "false"})
        self.assertEqual(len(gate.index(["<changes_stage>"])), 1, gate.explain())
        self.assertEqual(self.verify_calls(gate), [], gate.explain())
        self.assertEqual(gate.decision(), "merge", gate.explain())

    def test_a_pull_request_that_does_not_touch_the_file_asks_nothing(self):
        gate = run_gate(fixture(), seed=(APPROVE_HEAD,), stub_reader=True,
                        env={"CHANGES_STAGE": "true"})
        self.assertEqual(gate.index(["<changes_stage>"]), [], gate.explain())
        self.assertEqual(self.verify_calls(gate), [], gate.explain())

    def test_a_file_list_that_may_be_cut_short_is_asked(self):
        many = [{"path": f"f{i}.py"} for i in range(100)]
        fx = fixture(files=many)
        fx["compare"]["files"] = [{"filename": f"f{i}.py"} for i in range(300)]
        gate = run_gate(fx, seed=(APPROVE_HEAD,), stub_reader=True,
                        env={"CHANGES_STAGE": "true", "STAGE_DECISION": "unknown"})
        self.assertEqual(len(self.verify_calls(gate)), 1, gate.explain())
        self.assertEqual(gate.decision(), "human", gate.explain())

    def test_a_whole_compare_list_answers_for_a_cut_short_one(self):
        """The one read's list stops at 100 entries and the compare record's
        at 300: a compare list under its cap that does not name the file
        says the pull request does not touch it."""
        many = [{"path": f"f{i}.py"} for i in range(100)]
        gate = run_gate(fixture(files=many), seed=(APPROVE_HEAD,), stub_reader=True,
                        env={"CHANGES_STAGE": "true"})
        self.assertEqual(gate.index(["<changes_stage>"]), [], gate.explain())
        # Neither side of the pull request is read — only the default branch,
        # the stage look every merge makes (DRE-10733).
        self.assertEqual([c[1] for c in stage_reads(gate)],
                         [f"repos/{REPO}/contents/{RELEASE_PATH}?ref=main"], gate.explain())
        self.assertEqual(gate.decision(), "merge", gate.explain())

    def test_a_compare_list_naming_the_file_is_asked(self):
        for entry in ({"filename": RELEASE_PATH},
                      {"filename": "x.json", "previous_filename": RELEASE_PATH}):
            with self.subTest(entry=entry):
                fx = fixture(files=[{"path": f"f{i}.py"} for i in range(100)])
                fx["compare"]["files"] = [entry]
                gate = run_gate(fx, seed=(APPROVE_HEAD,), stub_reader=True,
                                env={"CHANGES_STAGE": "true", "STAGE_DECISION": "unverified"})
                self.assertEqual(len(self.verify_calls(gate)), 1, gate.explain())

    def test_no_file_list_in_the_view_falls_back_to_the_compare_list(self):
        """The shape of every pre-DRE-10719 fixture, and of a one read whose
        `files` came back absent: the compare record still answers, so a
        failing contents read never turns an approved merge into a hold."""
        fx = fixture()
        del fx["view"]["files"]
        fx["release_fails"] = ["main", MERGE_BASE, GATE_HEAD]
        gate = run_gate(fx, seed=(APPROVE_HEAD,))
        # Neither side of the pull request is read — only the default branch,
        # the stage look every merge makes (DRE-10733), which fails here and
        # reads live.
        self.assertEqual([c[1] for c in stage_reads(gate)],
                         [f"repos/{REPO}/contents/{RELEASE_PATH}?ref=main"], gate.explain())
        self.assertEqual(gate.decision(), "merge", gate.explain())
        self.assertEqual(len(gate.merges), 1, gate.explain())

    def test_an_unreadable_side_holds_and_does_not_merge(self):
        fx = fixture(release={GATE_HEAD: PRELAUNCH_TEXT}, files=self.TOUCHES)
        fx["release_fails"] = [MERGE_BASE]
        gate = run_gate(fx, seed=(APPROVE_HEAD,), stub_reader=True)
        self.assertEqual(self.verify_calls(gate), [], gate.explain())
        self.assertEqual(gate.decision(), "hold", gate.explain())
        self.assertIn("reason=stage mark unread:", gate.proc.stdout)
        self.assertNotIn("decision=human", gate.proc.stdout)
        self.assertEqual(gate.merges, [], gate.explain())

    def test_no_list_anywhere_and_an_unreadable_side_holds(self):
        fx = fixture()
        del fx["view"]["files"]
        del fx["compare"]["files"]
        fx["release_fails"] = [MERGE_BASE]
        gate = run_gate(fx, seed=(APPROVE_HEAD,))
        self.assertEqual(gate.decision(), "hold", gate.explain())
        self.assertEqual(gate.merges, [], gate.explain())


class APrelaunchMergeIsFollowedUpTest(unittest.TestCase):
    def prelaunch(self, **over):
        fx = fixture(release={"main": PRELAUNCH_TEXT})
        fx.update(over)
        return fx

    def test_a_verdict_landing_before_the_merge_is_still_filed(self):
        """The gate's read shows no verdict; a REQUEST_CHANGES lands before
        the merge call. The filer still runs, once, after the merge."""
        gate = run_gate(self.prelaunch(verdict_before_merge=RC_HEAD))
        self.assertEqual(gate.proc.returncode, 0, gate.explain())
        self.assertEqual(len(gate.merges), 1, gate.explain())
        self.assertEqual(len(gate.follow_ups), 1, gate.explain())
        self.assertGreater(gate.follow_ups[0], gate.merges[0], gate.explain())
        self.assertEqual(gate.calls[gate.follow_ups[0]][1:],
                         ["file", "--repo", REPO, "--pr", str(PR_NUMBER),
                          "--qa-login", QA])
        self.assertTrue(any("REQUEST_CHANGES" in c["body"] for c in gate.saw[0]))

    def test_one_note_opens_with_the_acts_tag_before_the_filer_runs(self):
        gate = run_gate(self.prelaunch())
        notes = gate.notes(tag_of("prelaunch-merge"))
        self.assertEqual(len(notes), 1, gate.explain())
        body = notes[0]["body"]
        self.assertIn("review", body)
        self.assertIn("card", body)
        self.assertEqual(pipeline_act.read_trailer(body)["act"], "prelaunch-merge")
        for marker in merge_gate.VERDICT_MARKERS:
            self.assertNotIn(marker, body)
        posts = [i for i, c in enumerate(gate.calls)
                 if c[:1] == ["api"] and "POST" in c and any("/comments" in a for a in c)]
        self.assertTrue(posts, gate.explain())
        self.assertLess(gate.merges[0], posts[0])
        self.assertLess(posts[0], gate.follow_ups[0])

    def test_a_standing_request_changes_is_filed_once(self):
        gate = run_gate(self.prelaunch(), seed=(RC_HEAD,))
        self.assertEqual(gate.decision(), "merge", gate.explain())
        self.assertEqual(len(gate.follow_ups), 1, gate.explain())
        self.assertGreater(gate.follow_ups[0], gate.merges[0])
        self.assertEqual(len(gate.notes(tag_of("prelaunch-merge"))), 1, gate.explain())

    def test_a_merge_carrying_a_bound_approve_runs_no_filer(self):
        gate = run_gate(self.prelaunch(), seed=(APPROVE_HEAD,))
        self.assertEqual(len(gate.merges), 1, gate.explain())
        self.assertEqual(gate.follow_ups, [], gate.explain())
        self.assertEqual(gate.notes(tag_of("prelaunch-merge")), [], gate.explain())

    def test_a_failing_filer_leaves_the_step_green(self):
        gate = run_gate(self.prelaunch(), env={"FOLLOW_UP_FAILS": "1"})
        self.assertEqual(gate.proc.returncode, 0, gate.explain())
        self.assertEqual(len(gate.follow_ups), 1, gate.explain())
        self.assertIn("merged PR", gate.proc.stdout)

    def test_the_card_comment_claims_no_approve(self):
        gate = run_gate(self.prelaunch())
        merged = [e for e in gate.linear if e["args"][:1] == ["comment"]]
        self.assertEqual(len(merged), 1, gate.linear)
        self.assertIn("🔀 Auto-merged by qa-bot:", merged[0]["args"][2])
        self.assertNotIn("critic APPROVE", merged[0]["args"][2])

    def test_a_refused_merge_runs_no_filer(self):
        gate = run_gate(self.prelaunch(merge_error="GraphQL: Pull request is not mergeable"))
        self.assertEqual(gate.proc.returncode, 1, gate.explain())
        self.assertEqual(gate.follow_ups, [], gate.explain())


class AMergedStageChangeIsAnnouncedTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fx = fixture(release={MERGE_BASE: LIVE_TEXT, GATE_HEAD: PRELAUNCH_TEXT},
                     files=[{"path": RELEASE_PATH}])
        cls.gate = run_gate(fx, seed=(APPROVE_HEAD,), stub_reader=True)

    def test_it_merges(self):
        self.assertEqual(self.gate.decision(), "merge", self.gate.explain())
        self.assertEqual(len(self.gate.merges), 1, self.gate.explain())
        self.assertEqual(self.gate.follow_ups, [], self.gate.explain())

    def test_the_pull_request_carries_the_announcement(self):
        notes = self.gate.notes(tag_of("stage-change"))
        self.assertEqual(len(notes), 1, self.gate.explain())
        body = notes[0]["body"]
        self.assertIn(f"{REPO} is now prelaunch, where it was live.", body)
        self.assertIn("DRE-10702", body)
        self.assertEqual(pipeline_act.read_trailer(body)["act"], "stage-change")

    def test_the_card_carries_it_too(self):
        posts = [e for e in self.gate.linear
                 if e["args"][:2] == ["comment", "DRE-10719"] and "--act=stage-change" in e["args"]]
        self.assertEqual(len(posts), 1, self.gate.linear)
        self.assertTrue(posts[0]["body"].startswith(tag_of("stage-change")), posts[0]["body"])
        self.assertIn(f"{REPO} is now prelaunch, where it was live.", posts[0]["body"])


# --------------------------------------------------------------------------
# 6. The act rows
# --------------------------------------------------------------------------
class TheActRowsTest(unittest.TestCase):
    def test_both_rows_are_declared_as_the_contract_says(self):
        for name, tag in (("prelaunch-merge", "merged-before-review"),
                          ("stage-change", "stage-changed")):
            with self.subTest(act=name):
                row = pipeline_act.record(name)
                self.assertEqual(row["tag"], tag)
                self.assertEqual(row["kind"], "progress")
                self.assertEqual(row["state"], "unchanged")
                self.assertIsNone(row["discharges"])
                self.assertIsNone(row["cadence_s"])
                self.assertTrue(row["cadence_why"].strip())
                self.assertTrue(row["adopted"])
                self.assertEqual(row["emits"]["file"], ".github/workflows/merge-gate.yml")
                # The workflow's step is scripts/evaluate_and_merge.sh, read through.
                text = SCRIPT.read_text()
                self.assertEqual(text.count(row["emits"]["anchor"]), 1)
                self.assertIn(f"={tag}\n", text)

    def test_the_registry_checks_clean(self):
        self.assertEqual(pipeline_act.problems(), [])


if __name__ == "__main__":
    unittest.main()
