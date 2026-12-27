"""DRE-10791 — a conflict round does not start on a draft pull request.

THE INCIDENT (read from GitHub, 2026-12-14, times PT). DeltaSolv PR #372 was
opened as a draft at 5:13 PM and stayed one. The Designer was bringing the
branch up to date by hand — merges at 5:19 and 5:21 PM — when at 5:22:17 PM
the fix agent's conflict round pushed "merge: resolve conflicts with main
(round 1)" onto it, and at 5:23 PM the Designer's next merge landed on top.
Two writers on one branch; earlier that day the same shape cost DeltaSolv
PR #304 work. DRE-5801 had deliberately kept the conflict round running on a
draft; this card reverses that one exception. A draft is never merged (the
merge gate's condition 4), so reconciling it buys nothing while a person is
still working on it.

The rules these tests hold:

  1. `resolve_fix_pr.sh` on a DIRTY draft with no outstanding REQUEST_CHANGES
     writes mode=conflict, go=false and no_work=true, and a `NO WORK DONE:`
     line naming the wait.
  2. The skip sits before the attempt budget: `fix_budget.py decide` is not
     run, so a draft whose five conflict rounds are spent gets no 🛑 hold and
     no held=true, and the stack check (DRE-10760) is not asked either.
  3. The first skip posts one `⏸️ Conflict round not started:` note saying
     the round waits for the pull request to be marked ready. Later skips post
     nothing whatever commit the person has pushed, until a worker-bot
     `🔀 Conflict resolution` marker is newer than the note (a round really
     ran), or a stacked/unknown note is the newest not-started note.
  4. Marked ready, the same pull request is resolved as today: go=true.
  5. A draft in fix mode is unchanged: go=false, no_work=true, nothing posted.

Run: python3 -m pytest tests/test_conflict_round_draft.py -v
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
sys.path.insert(0, os.path.join(ROOT, "tests"))

from test_conflict_round_stacked import (  # noqa: E402
    STUB,
    compare_record,
    open_pr,
    sha,
)
from test_hand_dispatch_no_work import WORKER, rest  # noqa: E402

REPO = "DeltaSolv/deltasolv"
QA = "agent-bureau-qa-bot[bot]"
PREFIX = "⏸️ Conflict round not started:"
DRAFT_PREFIX = PREFIX + " this pull request is a draft"
ROUND = "🔀 Conflict resolution round {n} pushed — CI and critic review re-running."
VERDICT = "🔎 QA Critic — VERDICT: REQUEST_CHANGES cause:defect @" + "d" * 40

HEAD = sha("372aaaa1")
NEW_HEAD = sha("372bbbb2")
PARENT_HEAD = sha("360cccc3")


def run_script(td, thread, is_draft=True, head=HEAD, merge_state="DIRTY",
               open_prs=None, compare=None, branch="agent/DRE-372-sign-off"):
    """Run `bash .bureau-pipeline/scripts/resolve_fix_pr.sh` for PR #372.
    Returns (outputs, posted bodies, gh calls, the no-work line)."""
    os.makedirs(os.path.join(td, "bin"), exist_ok=True)
    stub = os.path.join(td, "bin", "gh")
    with open(stub, "w") as f:
        f.write(STUB)
    os.chmod(stub, 0o755)
    link = os.path.join(td, ".bureau-pipeline")
    if not os.path.exists(link):
        os.symlink(ROOT, link)
    files = {}
    for name, payload in (
        ("pr-info.json", {"state": "OPEN", "isCrossRepository": False, "headRefName": branch,
                          "headRefOid": head, "baseRefName": "main",
                          "mergeStateStatus": merge_state, "isDraft": is_draft,
                          "files": [], "body": ""}),
        ("comments.json", thread),
        ("open-prs.json", open_prs if open_prs is not None
         else [open_pr(372, head)]),
        ("compare.json", compare if compare is not None
         else compare_record(head)),
    ):
        files[name] = os.path.join(td, name)
        with open(files[name], "w") as f:
            json.dump(payload, f)
    out_file = os.path.join(td, "step-output")
    open(out_file, "w").close()
    for name in ("gh-writes.jsonl", "gh-calls.jsonl", "fix-no-work.txt",
                 "fix-budget.env"):
        if os.path.exists(os.path.join(td, name)):
            os.remove(os.path.join(td, name))
    env = dict(
        os.environ,
        PATH=f"{td}/bin:{os.environ['PATH']}",
        GITHUB_OUTPUT=out_file, RUNNER_TEMP=td,
        GH_PR_INFO=files["pr-info.json"], GH_COMMENTS=files["comments.json"],
        GH_OPEN_PRS=files["open-prs.json"], GH_COMPARE=files["compare.json"],
        GH_LOG=os.path.join(td, "gh-writes.jsonl"),
        GH_CALLS=os.path.join(td, "gh-calls.jsonl"),
        GH_TOKEN="test", WRITER_TOKEN="test", WORKER_LOGIN=WORKER,
        EVENT_NAME="workflow_dispatch", TRIGGERING_ACTOR="github-actions",
        PR_NUMBER="372", REPO=REPO,
    )
    env.pop("GH_OPEN_FAIL", None)
    proc = subprocess.run(
        ["bash", ".bureau-pipeline/scripts/resolve_fix_pr.sh"],
        cwd=td, env=env, capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    outputs = {}
    for line in open(out_file).read().splitlines():
        if "=" in line:
            key, _, value = line.partition("=")
            outputs[key] = value

    def lines(name):
        path = os.path.join(td, name)
        return open(path).read().splitlines() if os.path.exists(path) else []

    posted = [json.loads(line) for line in lines("gh-writes.jsonl")]
    calls = [json.loads(line) for line in lines("gh-calls.jsonl")]
    no_work = "\n".join(lines("fix-no-work.txt"))
    return outputs, posted, calls, no_work


def called(calls, fragment):
    return [c for c in calls if any(fragment in a for a in c)]


class _TempDir(unittest.TestCase):

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.td = self._td.name

    def tearDown(self):
        self._td.cleanup()


class AConflictedDraftGetsNoRoundTest(_TempDir):
    """(AC1) No conflict-round commit on a draft."""

    def test_the_round_does_not_start(self):
        outputs, _, _, no_work = run_script(self.td, [])
        self.assertEqual(outputs["mode"], "conflict")
        self.assertEqual(outputs["go"], "false")
        self.assertEqual(outputs["no_work"], "true")
        self.assertNotIn("held", outputs)
        self.assertNotIn("escalation", outputs,
                         "no conflict-round instruction is composed for a draft")
        self.assertTrue(no_work.startswith("NO WORK DONE:"), no_work)
        self.assertIn("draft", no_work)
        self.assertIn("marked ready", no_work)
        self.assertIn("DRE-10791", no_work)

    def test_the_stack_check_is_not_asked(self):
        _, _, calls, _ = run_script(self.td, [])
        self.assertFalse(called(calls, "/pulls?state=open"))
        self.assertFalse(called(calls, "/compare/"))


class TheWaitingLineTest(_TempDir):
    """(AC2) One waiting line per stretch as a draft, never one per commit."""

    def test_the_first_skip_posts_one_note(self):
        _, posted, _, _ = run_script(self.td, [])
        self.assertEqual(len(posted), 1)
        body = posted[0]
        self.assertTrue(body.startswith(DRAFT_PREFIX), body)
        self.assertIn("the conflict with main", body)
        self.assertIn("marked ready for review", body)
        self.assertNotIn("🔀 Conflict resolution", body)
        self.assertNotIn("🛑", body)

    def test_a_later_skip_at_a_different_head_posts_nothing(self):
        _, posted, _, _ = run_script(self.td, [])
        thread = [rest(WORKER, posted[0])]
        outputs, again, _, no_work = run_script(self.td, thread, head=NEW_HEAD)
        self.assertEqual(outputs["go"], "false")
        self.assertEqual(outputs["no_work"], "true")
        self.assertEqual(again, [], "the waiting line was repeated per commit")
        self.assertTrue(no_work.startswith("NO WORK DONE:"))

    def test_a_note_posted_by_another_pool_bot_still_counts(self):
        _, posted, _, _ = run_script(self.td, [])
        thread = [rest("agent-bureau-bot-3[bot]", posted[0])]
        self.assertEqual(run_script(self.td, thread, head=NEW_HEAD)[1], [])

    def test_a_human_planted_note_does_not_silence_it(self):
        _, posted, _, _ = run_script(self.td, [])
        thread = [rest("smeed652", posted[0])]
        self.assertEqual(len(run_script(self.td, thread)[1]), 1)

    def test_a_round_that_ran_since_posts_the_note_once_more(self):
        _, posted, _, _ = run_script(self.td, [])
        thread = [rest(WORKER, posted[0]), rest(WORKER, ROUND.format(n=1))]
        _, again, _, _ = run_script(self.td, thread, head=NEW_HEAD)
        self.assertEqual(len(again), 1)
        self.assertTrue(again[0].startswith(DRAFT_PREFIX))

    def test_a_forged_round_marker_does_not_release_it(self):
        _, posted, _, _ = run_script(self.td, [])
        thread = [rest(WORKER, posted[0]), rest("smeed652", ROUND.format(n=1))]
        self.assertEqual(run_script(self.td, thread, head=NEW_HEAD)[1], [])

    def test_a_round_marker_older_than_the_note_does_not_release_it(self):
        _, posted, _, _ = run_script(self.td, [])
        thread = [rest(WORKER, ROUND.format(n=1)), rest(WORKER, posted[0])]
        self.assertEqual(run_script(self.td, thread, head=NEW_HEAD)[1], [])

    def test_a_stacked_note_in_between_posts_the_draft_note_once(self):
        _, posted, _, _ = run_script(self.td, [])
        stacked = (PREFIX + " this branch carries the head of open pull "
                   "request #360, so merging main into it would leave that "
                   "work half-merged. It will be resolved once #360 merges."
                   f"\n\nHeld at commit {HEAD}.")
        thread = [rest(WORKER, posted[0]), rest(WORKER, stacked)]
        _, again, _, _ = run_script(self.td, thread)
        self.assertEqual(len(again), 1)
        self.assertTrue(again[0].startswith(DRAFT_PREFIX))
        thread.append(rest(WORKER, again[0]))
        self.assertEqual(run_script(self.td, thread, head=NEW_HEAD)[1], [])

    def test_a_card_less_onboarding_draft_ends_with_the_no_card_line(self):
        _, posted, _, _ = run_script(self.td, [], branch="bot/onboard-trial")
        self.assertEqual(len(posted), 1)
        self.assertTrue(posted[0].startswith(DRAFT_PREFIX))
        self.assertIn("fix-no-card:", posted[0])


class TheSkipSpendsNoRoundTest(_TempDir):
    """(AC3) A skipped round is not counted and never holds."""

    def test_a_spent_conflict_budget_posts_no_hold(self):
        thread = [rest(WORKER, ROUND.format(n=n)) for n in range(1, 6)]
        outputs, posted, _, _ = run_script(self.td, thread)
        self.assertEqual(outputs["go"], "false")
        self.assertEqual(outputs["no_work"], "true")
        self.assertNotIn("held", outputs)
        self.assertFalse([b for b in posted if "🛑" in b], posted)
        self.assertEqual(len(posted), 1)
        self.assertTrue(posted[0].startswith(DRAFT_PREFIX))

    def test_the_budget_is_not_read(self):
        thread = [rest(WORKER, ROUND.format(n=n)) for n in range(1, 6)]
        outputs, _, _, _ = run_script(self.td, thread)
        self.assertFalse(os.path.exists(os.path.join(self.td, "fix-budget.env")),
                         "fix_budget.py decide ran for a skipped draft round")
        self.assertNotIn("attempt", outputs)

    def test_the_note_is_no_round_marker(self):
        _, posted, _, _ = run_script(self.td, [])
        self.assertNotIn("🔀 Conflict resolution", posted[0])
        self.assertNotIn("pushed — CI and critic review re-running", posted[0])


class MarkedReadyItRunsTest(_TempDir):
    """(AC4) The same pull request, marked ready, is resolved as today."""

    def test_the_ready_pull_request_runs(self):
        _, posted, _, _ = run_script(self.td, [])
        thread = [rest(WORKER, posted[0])]
        outputs, again, calls, _ = run_script(self.td, thread, is_draft=False)
        self.assertEqual(outputs["mode"], "conflict")
        self.assertEqual(outputs["go"], "true")
        self.assertEqual(again, [])
        self.assertTrue(called(calls, "/pulls?state=open"), "stack check skipped")

    def test_a_ready_stacked_pull_request_still_gets_its_stacked_note(self):
        _, posted, _, _ = run_script(self.td, [])
        thread = [rest(WORKER, posted[0])]
        outputs, again, _, _ = run_script(
            self.td, thread, is_draft=False,
            open_prs=[open_pr(360, PARENT_HEAD), open_pr(372, HEAD)],
            compare=compare_record(PARENT_HEAD, HEAD))
        self.assertEqual(outputs["go"], "false")
        self.assertEqual(len(again), 1)
        self.assertIn("#360", again[0])
        self.assertTrue(again[0].rstrip().endswith(f"Held at commit {HEAD}."))

    def test_a_draft_stretch_does_not_repeat_a_standing_stacked_note(self):
        # Stacked note at the head, said once; a draft stretch posts its own
        # note; marked ready at the SAME head, the stacked note still stands
        # and is not said again (DRE-7506's once per head and answer).
        stacked = dict(open_prs=[open_pr(360, PARENT_HEAD), open_pr(372, HEAD)],
                       compare=compare_record(PARENT_HEAD, HEAD))
        _, first, _, _ = run_script(self.td, [], is_draft=False, **stacked)
        self.assertEqual(len(first), 1)
        self.assertIn("#360", first[0])
        thread = [rest(WORKER, first[0])]
        self.assertEqual(
            run_script(self.td, list(thread), is_draft=False, **stacked)[1], [])
        _, draft, _, _ = run_script(self.td, list(thread), **stacked)
        self.assertEqual(len(draft), 1)
        self.assertTrue(draft[0].startswith(DRAFT_PREFIX), draft[0])
        thread.append(rest(WORKER, draft[0]))
        outputs, again, _, _ = run_script(
            self.td, list(thread), is_draft=False, **stacked)
        self.assertEqual(outputs["go"], "false")
        self.assertEqual(again, [], "the stacked note was said twice at one head")


class TheReleaseReadsThePoolTest(_TempDir):
    """A round marker counts whichever pool bot posted it — the same reader
    the conflict sweep asks, so the two never disagree about a draft."""

    def test_a_round_marker_by_another_pool_bot_releases_the_note(self):
        _, posted, _, _ = run_script(self.td, [])
        thread = [rest(WORKER, posted[0]),
                  rest("agent-bureau-bot-3[bot]", ROUND.format(n=1))]
        _, again, _, _ = run_script(self.td, thread, head=NEW_HEAD)
        self.assertEqual(len(again), 1)
        self.assertTrue(again[0].startswith(DRAFT_PREFIX))

    def test_a_verdict_quoting_the_marker_does_not_release_it(self):
        _, posted, _, _ = run_script(self.td, [])
        quoting = VERDICT + "\n\nno `🔀 Conflict resolution` marker is newer"
        thread = [rest(WORKER, posted[0]), rest(QA, quoting)]
        self.assertEqual(run_script(self.td, thread, head=NEW_HEAD)[1], [])


class FixModeOnADraftIsUnchangedTest(_TempDir):
    """(AC5) A draft in fix mode behaves as before."""

    def test_an_outstanding_verdict_on_a_draft_posts_nothing(self):
        for state in ("CLEAN", "DIRTY"):
            with self.subTest(state=state):
                outputs, posted, _, no_work = run_script(
                    self.td, [rest(QA, VERDICT)], merge_state=state)
                self.assertEqual(outputs["mode"], "fix")
                self.assertEqual(outputs["go"], "false")
                self.assertEqual(outputs["no_work"], "true")
                self.assertEqual(posted, [])
                self.assertIn("(DRE-5801)", no_work)


class TheScriptKeepsTheSkipBeforeTheBudgetTest(unittest.TestCase):
    """The draft refusal sits once, ahead of `fix_budget.py decide`."""

    def test_the_draft_note_is_posted_before_the_budget_is_read(self):
        src = open(os.path.join(ROOT, "scripts", "resolve_fix_pr.sh"),
                   encoding="utf-8").read()
        note = src.index("this pull request is a draft, so the conflict")
        # The last mention is the call itself; the header names it earlier.
        self.assertLess(note, src.rindex("python3 .bureau-pipeline/scripts/fix_budget.py decide"))
        self.assertEqual(src.count('[ "$IS_DRAFT" = "true" ]'), 1)


if __name__ == "__main__":
    unittest.main()
