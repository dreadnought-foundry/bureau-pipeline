"""The merge gate goes on only for our own pull requests.

It reads `isCrossRepository` off the pull request it already reads, and goes on
only when GitHub says exactly false. A blank is not an answer: the run says so
in one line, ends as its other skips do, and merges nothing.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_merge_gate_one_read import (  # noqa: E402
    DEPENDABOT_BRANCH, PATCH_COMMIT, SERVER_ERROR, green_fixture, run_gate)

LINE = "not our own pull request — nothing is merged"

#: What is not "ours": said so, blank, a word, and not said at all.
NOT_OURS = (True, None, "false", "", "absent")


def said(answer, **view):
    fixture = green_fixture(**view)
    fixture["view"]["isCrossRepository"] = answer
    if answer == "absent":
        del fixture["view"]["isCrossRepository"]
    return fixture


class GateOwnPullRequestsTest(unittest.TestCase):

    def test_our_own_merge_as_before(self):
        dependabot = {"headRefName": DEPENDABOT_BRANCH,
                      "author": {"is_bot": True, "login": "app/dependabot"}}
        for view in ({}, {"headRefName": "repair/red-main-1"}, dependabot,
                     {"headRefName": "bot/standards-sync"}, {"headRefName": "bot/onboard-acme"},
                     {"headRefName": "bot/test-durations"}):
            with self.subTest(view=view):
                run = run_gate({**said(False, **view), "pr_commits": [PATCH_COMMIT]})
                self.assertEqual(run.proc.returncode, 0, run.explain())
                self.assertEqual(len(run.merges), 1, run.explain())
                self.assertNotIn(LINE, run.proc.stdout)

    def test_anything_else_does_nothing(self):
        for branch in ("agent/one-read-gate", "bot/merge-set"):
            for answer in NOT_OURS:
                with self.subTest(branch=branch, answer=answer):
                    run = run_gate(said(answer, headRefName=branch))
                    self.assertEqual(run.proc.returncode, 0, run.explain())
                    self.assertEqual(run.proc.stdout, LINE + "\n", run.explain())
                    self.assertEqual(len(run.calls), 1, run.explain())
                    self.assertEqual(run.calls, run.views, run.explain())

    def test_a_closed_one_reads_as_closed_first(self):
        run = run_gate(said(True, state="MERGED"))
        self.assertIn("nothing to do", run.proc.stdout)
        self.assertEqual(len(run.calls), 1, run.explain())

    def test_the_second_read_asks_too(self):
        for answer, merges in ((False, 1), (True, 0)):
            with self.subTest(answer=answer):
                run = run_gate({**said(answer), "view_errors": [SERVER_ERROR]})
                self.assertEqual(run.proc.returncode, 0, run.explain())
                self.assertEqual(len(run.views), 2, run.explain())
                self.assertEqual(len(run.merges), merges, run.explain())

    def test_a_failed_read_stops_the_step_as_before(self):
        run = run_gate({**said(False), "view_fails": True})
        self.assertNotEqual(run.proc.returncode, 0, run.explain())
        self.assertEqual(run.merges, [], run.explain())


if __name__ == "__main__":
    unittest.main()
