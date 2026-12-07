"""RED-first tests for DRE-9750, part 2: a "nothing to fix" written before the
tests finished failing does not keep the fix agent away.

Observed on bureau-pipeline #1617 (DRE-9556, head `ff064f31`) on 2026-12-07
(PT). The critic approved the head at 8:52 AM. The fix run the sweep sent at
9:03 AM looked live at 9:05, while the medic's re-run of the failed jobs was
just starting, saw no failed check and posted the quiet line "🔕 Fix attempt 1
pushed no new commit … `fix-exit-outcome: nothing-to-fix`". The re-run
finished red at 9:25 on a real failure of the pull request's own making. At
9:31 the sweep passed the head over — "the last fix run at this head pushed no
commit … (DRE-6583)" — on a line written twenty minutes before the failure it
was supposed to answer for, and nothing else sends a fix.

The rule: in `_no_commit_fix_runs`, a worker-bot quiet line carrying
`fix_exit.outcome_marker(fix_exit.NOTHING)` is not counted when it was posted
before the head's newest failed check finished (`_red_since(split.red)`).
Everything else counts as it does today: a `nothing-to-fix` line posted after,
every escalation line, and any line when either time cannot be read.

Run: python3 -m pytest tests/test_approved_but_red_late_red.py -v
"""

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/test")
os.environ.setdefault("GH_TOKEN", "test")

import fix_convergence  # noqa: E402
import fix_exit  # noqa: E402
import reconcile  # noqa: E402
from test_approved_but_red_starvation import _Pass  # noqa: E402

#: #1617's head, read off GitHub.
SHA_1617 = "ff064f318de565082c72acb54d9456778cd35a70"

#: The times, in UTC (PT + 8): APPROVE at 8:52, the quiet line at 9:05:23,
#: and attempt 2's two failed checks at 9:25:03 and 9:25:38.
APPROVED_AT = "2026-12-07T16:52:00Z"
QUIET_AT = "2026-12-07T17:05:23Z"
PART2_RED_AT = "2026-12-07T17:25:03Z"
SUMMARY_RED_AT = "2026-12-07T17:25:38Z"
AFTER_RED = "2026-12-07T17:40:11Z"
LATER_STILL = "2026-12-07T18:02:45Z"

PART2 = "scripts unit tests (part 2)"
SUMMARY = "scripts unit tests"

#: The answers trailer report_fix_result.sh appends below the quiet line.
TRAILER = ("🧷 answers: dreadnought-foundry/bureau-pipeline#1617 · card "
           "DRE-9556 · verdict ff064f31")

ESCALATION = ("🛑 Fix attempt 1 pushed no new commit (branch still at "
              "`ff064f31`) — a person is needed.")


def _quiet(attempt: str = "1", kind: str = fix_exit.NOTHING) -> str:
    """The quiet line as the writer posts it, trailer and all."""
    return fix_exit.quiet_line(kind, attempt, SHA_1617) + "\n\n" + TRAILER + "\n"


def _worker(body: str, at) -> dict:
    """A worker-bot comment in the sweep's GraphQL shape."""
    comment = {"author": {"login": "agent-bureau-bot"}, "body": body}
    if at is not None:
        comment["createdAt"] = at
    return comment


def _pr_1617(*lines: dict) -> dict:
    """The thread at 9:31 AM PT: the critic's APPROVE at the head, then
    `lines` — the fix runs' no-commit lines."""
    return {
        "number": 1617,
        "headRefName": "agent/DRE-9556-bureau-read-new-reads",
        "headRefOid": SHA_1617,
        "mergeStateStatus": "BLOCKED",
        "comments": [
            {"author": {"login": "agent-bureau-qa-bot"},
             "body": f"🔎 QA Critic — VERDICT: APPROVE @{SHA_1617} content:abc",
             "createdAt": APPROVED_AT},
            *lines,
        ],
    }


def _check_runs(red_at=(PART2_RED_AT, SUMMARY_RED_AT), conclusion="failure",
                details=True):
    """#1617's head as attempt 2 left it: two failed checks, the rest green."""
    def read(sha: str) -> str:
        runs = []
        for i, (name, at) in enumerate(zip((PART2, SUMMARY), red_at)):
            run = {"id": 146822143787 + i, "name": name, "status": "completed",
                   "conclusion": conclusion}
            if at is not None:
                run["completed_at"] = at
            if details:
                run["details_url"] = (
                    "https://github.com/dreadnought-foundry/bureau-pipeline/"
                    f"actions/runs/47868705195/job/{146822143787 + i}")
            runs.append(run)
        runs.append({"id": 146822147604, "name": "scripts unit tests (part 1)",
                     "status": "completed", "conclusion": "success",
                     "completed_at": "2026-12-07T16:50:06Z"})
        return json.dumps([{"total_count": len(runs), "check_runs": runs}])
    return read


def _red_since():
    return reconcile._red_since([{"completed_at": SUMMARY_RED_AT}])


class ReplayTest(unittest.TestCase):
    """The 9:31 AM PT pass over #1617."""

    def test_a_quiet_line_older_than_the_red_check_does_not_pass_the_head_over(self):
        pr = _pr_1617(_worker(_quiet(), QUIET_AT))
        run = _Pass([pr], _check_runs())
        self.assertEqual(run.dispatched_prs(), ["pr_number=1617"], run.log)
        self.assertNotIn("pushed no commit", run.log)
        self.assertNotIn("DRE-6583", run.log)
        self.assertIn("approved-but-red: PR #1617 has APPROVE + 2 failed check(s)",
                      run.log)
        self.assertEqual(reconcile._no_commit_fix_runs(pr, _red_since()), 0)

    def test_a_quiet_line_newer_than_the_red_check_still_counts(self):
        pr = _pr_1617(_worker(_quiet(), AFTER_RED))
        run = _Pass([pr], _check_runs())
        self.assertEqual(run.dispatches, [], run.log)
        self.assertIn(
            f"approved-but-red: PR #1617 @{SHA_1617[:8]} is red on {PART2}, "
            f"{SUMMARY} — the last fix run at this head pushed no commit, so "
            "the fix agent is not sent again until the head moves; going on "
            "to the next (DRE-6583)", run.log)
        self.assertEqual(reconcile._no_commit_fix_runs(pr, _red_since()), 1)

    def test_the_newest_failed_check_is_the_one_that_counts(self):
        # Posted after part 2 finished red but before the summary job did:
        # the head was not yet done failing, so the line is still too early.
        between = "2026-12-07T17:25:20Z"
        pr = _pr_1617(_worker(_quiet(), between))
        run = _Pass([pr], _check_runs())
        self.assertEqual(run.dispatched_prs(), ["pr_number=1617"], run.log)

    def test_an_older_escalation_line_still_counts(self):
        pr = _pr_1617(_worker(ESCALATION, QUIET_AT))
        run = _Pass([pr], _check_runs())
        self.assertEqual(run.dispatches, [], run.log)
        self.assertIn("DRE-6583", run.log)
        self.assertEqual(reconcile._no_commit_fix_runs(pr, _red_since()), 1)

    def test_an_older_line_naming_nothing_to_fix_only_in_prose_still_counts(self):
        # The marker is the signal, never the English: the same line with
        # the marker stripped is an ordinary no-commit line.
        marker = fix_exit.outcome_marker(fix_exit.NOTHING)
        prose = _quiet().replace(marker, "")
        pr = _pr_1617(_worker(prose, QUIET_AT))
        self.assertEqual(reconcile._no_commit_fix_runs(pr, _red_since()), 1)

    def test_an_older_marker_below_the_first_line_still_counts(self):
        marker = fix_exit.outcome_marker(fix_exit.NOTHING)
        pr = _pr_1617(_worker(f"{ESCALATION}\n\n> {marker}", QUIET_AT))
        self.assertEqual(reconcile._no_commit_fix_runs(pr, _red_since()), 1)

    def test_a_line_by_anyone_but_the_worker_bot_is_still_ignored(self):
        planted = {"author": {"login": "someone"}, "body": _quiet(),
                   "createdAt": AFTER_RED}
        pr = _pr_1617(planted)
        run = _Pass([pr], _check_runs())
        self.assertEqual(run.dispatched_prs(), ["pr_number=1617"], run.log)


class UnreadableTimeTest(unittest.TestCase):
    """A time that cannot be read changes nothing: the line counts."""

    def test_an_unreadable_time_changes_nothing(self):
        cases = {
            "no comment time": (_worker(_quiet(), None), _check_runs()),
            "a malformed comment time": (_worker(_quiet(), "yesterday"),
                                         _check_runs()),
            "a comment time with no zone": (_worker(_quiet(), "2026-12-07T09:05:23"),
                                            _check_runs()),
            "no red-check time": (_worker(_quiet(), QUIET_AT),
                                  _check_runs(red_at=(PART2_RED_AT, None))),
            "a malformed red-check time": (_worker(_quiet(), QUIET_AT),
                                           _check_runs(red_at=("soon", "later"))),
        }
        for label, (line, checks) in cases.items():
            with self.subTest(label):
                run = _Pass([_pr_1617(line)], checks)
                self.assertEqual(run.dispatches, [], run.log)
                self.assertIn("DRE-6583", run.log)

    def test_no_red_since_counts_every_line(self):
        pr = _pr_1617(_worker(_quiet(), QUIET_AT))
        self.assertEqual(reconcile._no_commit_fix_runs(pr), 1)
        self.assertEqual(reconcile._no_commit_fix_runs(pr, None), 1)


class AtMostOneExtraRoundTest(unittest.TestCase):
    """The extra round is one round: its own quiet line, posted after the
    red check finished, counts."""

    def _thread(self):
        return _pr_1617(_worker(_quiet("1"), QUIET_AT),
                        _worker(_quiet("2"), LATER_STILL))

    def test_one_head_gets_at_most_one_extra_round(self):
        pr = self._thread()
        # The sweep: the second line counts, so the head is passed over.
        self.assertEqual(reconcile._no_commit_fix_runs(pr, _red_since()), 1)
        run = _Pass([pr], _check_runs())
        self.assertEqual(run.dispatches, [], run.log)
        self.assertIn("DRE-6583", run.log)
        # The fix run's own halt, over the same thread in its REST shape:
        # both lines are no-progress at this commit, so a third is refused.
        rest = [{"user": {"login": "agent-bureau-bot[bot]"}, "body": c["body"]}
                for c in pr["comments"][1:]]
        halt = fix_convergence.halt(rest, SHA_1617[:8], "agent-bureau-bot[bot]")
        self.assertTrue(halt.halted)
        self.assertEqual(halt.noprog, 2)
        self.assertEqual(fix_convergence.HALT_AFTER, 2)

    def test_the_extra_round_alone_is_below_the_halt(self):
        # One earlier line is below the halt, so the extra round is admitted.
        rest = [{"user": {"login": "agent-bureau-bot[bot]"}, "body": _quiet("1")}]
        halt = fix_convergence.halt(rest, SHA_1617[:8], "agent-bureau-bot[bot]")
        self.assertFalse(halt.halted)


class StoppedJobTest(unittest.TestCase):
    """Which failures get a fix round is not changed: a stopped job is re-run
    or told, never sent the fix agent, early quiet line or not."""

    def test_a_stopped_job_is_still_never_sent_the_fix_agent(self):
        # A job GitHub stopped — canceled, or past its time limit, which
        # GitHub also reports as `cancelled` — with and without a workflow
        # run behind it.
        for details in (True, False):
            with self.subTest(details=details):
                pr = _pr_1617(_worker(_quiet(), QUIET_AT))
                run = _Pass([pr], _check_runs(conclusion="cancelled",
                                              details=details))
                self.assertEqual(run.dispatches, [], run.log)
                self.assertNotIn("dispatching fix agent", run.log)
                self.assertNotIn("DRE-6583", run.log)


class TheMarkerIsTheWritersTest(unittest.TestCase):

    def test_the_nothing_to_fix_quiet_line_carries_its_marker(self):
        line = fix_exit.quiet_line(fix_exit.NOTHING, "1", SHA_1617)
        self.assertIn(fix_exit.outcome_marker(fix_exit.NOTHING),
                      line.splitlines()[0])
        self.assertIn(fix_convergence.NO_PROGRESS, line)

    def test_an_older_approved_line_is_still_not_counted(self):
        # DRE-8785's exception holds whatever the times say.
        pr = _pr_1617(_worker(_quiet(kind=fix_exit.APPROVED), AFTER_RED))
        self.assertEqual(reconcile._no_commit_fix_runs(pr, _red_since()), 0)


if __name__ == "__main__":
    unittest.main()
