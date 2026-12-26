"""RED-first tests: a head nothing ran on is a dead head, even when it carries
a skipped check run (DRE-9772).

THE INCIDENT (2026-12-07, GitHub's "Disruption with GitHub Actions"): from
11:12 to 11:27 AM PT 37 workflow runs ended `startup_failure` across three
repos, and others were never created. Six open `agent/*` pull requests were
left with a head nothing had tested. Each carried exactly one check run — the
`Proof` job, finished `skipped` — and that one check run is why nothing
recovered them:

  * `retrigger_dead_heads` re-pushed only a head whose check-run
    `.total_count` was "0"; every head here read "1".
  * `_flag_one_silent_pr` returned as soon as the head's status list was not
    empty, so the 30-minute alarm said nothing either.

All six sat 78 to 89 minutes until a person closed and reopened them.

FIX UNDER TEST — one question, asked once and answered once for both passes:
has anything run on this head? `reconcile.head_never_ran` answers it over the
check runs `_head_check_runs(sha)` returns. A head NEVER RAN when it has no
check run at all, or every check run on it is finished and `skipped`. One
check run queued, in progress, or finished with any other conclusion means
something ran, and the head is left alone. Unread is never "never ran". The
repair (the empty commit), its bound (`RETRIGGER_CAP`) and the alarm (the
`pr-without-checks` notice) are the existing ones; the read is made once per
head per sweep and shared by both passes.

Run: cd bureau-pipeline && python3 -m pytest tests/test_dead_head_never_ran.py -v
"""

import contextlib
import io
import json
import os
import sys
import unittest
from datetime import UTC, datetime, timedelta
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/test")
os.environ.setdefault("GH_TOKEN", "test")

import reconcile  # noqa: E402

TREE = "t" * 40
NEW = "c" * 40
PARENT = "p" * 40


def _iso(minutes_ago: float) -> str:
    return (
        (datetime.now(UTC) - timedelta(minutes=minutes_ago))
        .isoformat()
        .replace("+00:00", "Z")
    )


def _run(name, status="completed", conclusion=None):
    return {"name": name, "status": status, "conclusion": conclusion}


SKIPPED_PROOF = _run("Proof", conclusion="skipped")

#: The six heads of 2026-12-07, each with the check runs GitHub held for it
#: before a person repaired it: (pull request, head sha, check runs, never ran).
HEADS_OF_2026_12_07 = [
    ("bureau-pipeline #1623", "cb954a6f" + "0" * 32, [SKIPPED_PROOF], True),
    ("bureau-pipeline #1626", "4ab7eae2" + "0" * 32, [SKIPPED_PROOF], True),
    ("agent-bureau #4871", "2c40bf31" + "0" * 32, [SKIPPED_PROOF], True),
    ("agent-bureau #4872", "e6ba7410" + "0" * 32, [SKIPPED_PROOF], True),
    ("agent-bureau #4874", "b0f2c2d5" + "0" * 32, [SKIPPED_PROOF], True),
    # Groom Replay Gate ran on it (`reach`, success): by its check runs
    # something ran. Telling it from a healthy head is another card's work.
    ("bureau-pipeline #1625", "7d172ec3" + "0" * 32,
     [SKIPPED_PROOF, _run("reach", conclusion="success")], False),
]


def _pr(number, sha, mstate="CLEAN"):
    return {
        "number": number,
        "headRefName": f"agent/DRE-{number}-head",
        "headRefOid": sha,
        "mergeStateStatus": mstate,
        "isDraft": False,
        "isCrossRepository": False,
    }


def _commit(sha, age_min=20.0, message="feat(DRE-1): the work", parent=PARENT):
    return {
        "sha": sha,
        "message": message,
        "tree": {"sha": TREE},
        "parents": [{"sha": parent}],
        "committer": {"date": _iso(age_min)},
    }


class _GitHub:
    """A fake GitHub behind every seam the two passes read through.

    `checks` maps a head sha to its check runs, or to None for a read that
    answers nothing (unread). `workflow_runs` maps a head sha to the workflow
    runs at it, or None for an unreadable listing. Every merge ref exists.
    """

    def __init__(self, prs, checks, commits, workflow_runs=None):
        self.prs = prs
        self.checks = checks
        self.commits = commits
        self.workflow_runs = workflow_runs or {}
        self.calls = []
        self.pushed = []
        self.patched = []

    def gh(self, *args):
        self.calls.append(args)
        if args[:2] == ("pr", "list"):
            # As `gh` does: only the fields that were asked for.
            fields = args[args.index("--json") + 1].split(",")
            return json.dumps([{k: v for k, v in pr.items() if k in fields}
                               for pr in self.prs])
        if args[:2] == ("pr", "view"):
            n = int(args[2])
            return json.dumps(next(p for p in self.prs if p["number"] == n))
        if args[0] == "api" and args[1] == "-X":
            if args[2] == "POST":
                self.pushed.append(dict(a.split("=", 1) for a in args if "=" in a))
                return NEW
            if args[2] == "PATCH":
                self.patched.append((args[3], args[-1].split("=", 1)[-1]))
                return "{}"
            return ""
        path = next((a for a in args[1:] if a.startswith("repos/")), "")
        if "/check-runs" in path:
            sha = path.split("/commits/")[1].split("/")[0]
            runs = self.checks.get(sha)
            if runs is None:
                return ""
            return json.dumps([{"total_count": len(runs), "check_runs": runs}])
        if "/actions/runs" in path:
            sha = path.split("head_sha=")[1].split("&")[0]
            runs = self.workflow_runs.get(sha)
            if runs is None:
                return ""
            return json.dumps({"total_count": len(runs), "workflow_runs": runs})
        if "/git/commits/" in path:
            return json.dumps(self.commits.get(path.rsplit("/", 1)[1], {}))
        return ""

    def gh_read(self, *args):
        self.calls.append(args)
        if args[0] == "api" and "/git/ref/pull/" in args[1]:
            n = args[1].split("/git/ref/pull/")[1].split("/")[0]
            return json.dumps({"ref": f"refs/pull/{n}/merge"})
        return ""

    def check_run_reads(self):
        return [a for a in self.calls
                if any("/check-runs" in str(x) for x in a)]

    def workflow_run_reads(self):
        return [a for a in self.calls
                if any("/actions/runs" in str(x) for x in a)]


class _Sweeps:
    """Runs sweeps against one fake GitHub and one card thread, the way
    `main()` runs them: the sweep's memos cleared at the top, then
    `retrigger_dead_heads`, then `flag_no_checks_prs`."""

    def __init__(self, github):
        self.github = github
        self.comments = []
        self.stdout = ""
        # The sweep's three ledgers, fresh for every sweep: what would turn
        # the run red (`_read_failures`, `_write_failures`) and what keeps
        # it green but says so (`_degraded`).
        self.read_failures = []
        self.write_failures = []
        self.degraded = []

    def sweep(self, passes=("retrigger_dead_heads", "flag_no_checks_prs"),
              dispatch_token=None, run=None):
        """`dispatch_token` sets GH_DISPATCH_TOKEN the way reconcile.yml
        does, which sends every Actions read through `subprocess.run` —
        answered by `run` — instead of the quiet `gh()` seam."""
        out = io.StringIO()
        env = {k: v for k, v in os.environ.items()
               if k not in ("GH_READ_TOKEN", "GH_DISPATCH_TOKEN")}
        if dispatch_token:
            env["GH_DISPATCH_TOKEN"] = dispatch_token
        self.read_failures, self.write_failures, self.degraded = [], [], []
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(reconcile, "gh", side_effect=self.github.gh), \
                mock.patch.object(reconcile, "gh_read", side_effect=self.github.gh_read), \
                mock.patch.object(reconcile, "_write_failures", self.write_failures), \
                mock.patch.object(reconcile, "_read_failures", self.read_failures), \
                mock.patch.object(reconcile, "_degraded", self.degraded), \
                mock.patch.object(reconcile.subprocess, "run",
                                  side_effect=run or self._no_subprocess), \
                mock.patch.object(reconcile, "card_parked_for_human", return_value=False), \
                mock.patch.object(reconcile.linear_ops, "comment_bodies",
                                  side_effect=lambda *_a, **_k: [b for _, b in self.comments]), \
                mock.patch.object(reconcile.linear_ops, "cmd_comment",
                                  side_effect=lambda ident, body: self.comments.append((ident, body))), \
                contextlib.redirect_stdout(out):
            reconcile.reset_sweep_cards()
            for name in passes:
                getattr(reconcile, name)()
        self.stdout += out.getvalue()
        return self

    @staticmethod
    def _no_subprocess(argv, **_kw):
        raise AssertionError(f"an unmodelled subprocess ran: {argv}")


def _one(sha, checks, age_min=20.0, number=1626, mstate="CLEAN",
         workflow_runs=None, commits=None):
    return _GitHub(
        [_pr(number, sha, mstate)],
        {sha: checks},
        commits if commits is not None else {sha: _commit(sha, age_min)},
        {sha: workflow_runs if workflow_runs is not None else []},
    )


class NeverRanTest(unittest.TestCase):

    def test_the_heads_of_2026_12_07(self):
        for label, sha, runs, never_ran in HEADS_OF_2026_12_07:
            with self.subTest(head=label):
                self.assertIs(reconcile.head_never_ran(runs), never_ran)
        # The rule's edges, stated once: no check run at all is "never ran",
        # and unread is never "never ran" (DRE-2034).
        self.assertIs(reconcile.head_never_ran([]), True)
        self.assertIs(reconcile.head_never_ran(None), False)

    def test_a_head_with_only_skipped_checks_is_repushed(self):
        sha = HEADS_OF_2026_12_07[0][1]
        gh = _one(sha, [SKIPPED_PROOF], age_min=20.0, number=1623)
        _Sweeps(gh).sweep()
        self.assertEqual(len(gh.pushed), 1, "the never-ran head got no empty commit")
        self.assertEqual(gh.pushed[0]["message"], reconcile.RETRIGGER_MESSAGE)
        self.assertEqual(gh.pushed[0]["tree"], TREE)
        self.assertEqual(gh.pushed[0]["parents[]"], sha)
        self.assertEqual(
            gh.patched,
            [(f"repos/{reconcile.REPO}/git/refs/heads/agent/DRE-1623-head", NEW)],
        )

    def test_only_our_own_pull_requests_are_repushed(self):
        for said in ({"isCrossRepository": True}, {"isCrossRepository": None},
                     {"isCrossRepository": "false"}, {}):
            with self.subTest(said=said):
                sha = HEADS_OF_2026_12_07[0][1]
                gh = _one(sha, [SKIPPED_PROOF], age_min=20.0, number=1623)
                whole = {k: v for k, v in gh.prs[0].items() if k != "isCrossRepository"}
                gh.prs = [{**whole, **said}]
                s = _Sweeps(gh).sweep(passes=("retrigger_dead_heads",))
                self.assertEqual(gh.pushed, [])
                self.assertEqual(gh.patched, [])
                self.assertEqual(gh.check_run_reads(), [], "nothing about it is read")
                self.assertIn("skipped 0 DIRTY, 1 not our own", s.stdout)

    def test_a_head_where_something_ran_is_left_alone(self):
        for conclusion in ("success", "failure"):
            with self.subTest(conclusion=conclusion):
                sha = "e" * 40
                gh = _one(sha, [SKIPPED_PROOF, _run("CI", conclusion=conclusion)],
                          age_min=40.0)
                s = _Sweeps(gh).sweep()
                self.assertEqual(gh.pushed, [])
                self.assertEqual(gh.patched, [])
                self.assertEqual(s.comments, [])

    def test_a_head_with_checks_still_going_is_left_alone(self):
        for going in (_run("CI", status="queued"), _run("CI", status="in_progress")):
            with self.subTest(status=going["status"]):
                sha = "f" * 40
                gh = _one(sha, [SKIPPED_PROOF, going, SKIPPED_PROOF], age_min=40.0)
                s = _Sweeps(gh).sweep()
                self.assertEqual(gh.pushed, [])
                self.assertEqual(s.comments, [])

    def test_an_unread_head_is_never_a_dead_head(self):
        sha = "a" * 40
        gh = _one(sha, None, age_min=999.0)
        s = _Sweeps(gh).sweep()
        self.assertEqual(gh.pushed, [], "an unread head was re-pushed")
        self.assertEqual(gh.patched, [])
        self.assertEqual(s.comments, [], "an unread head was reported silent")
        self.assertIn("unreadable", s.stdout)
        # The unread answer is stored too: the second pass does not read the
        # head again, which is the reason the memo keeps None at all.
        self.assertEqual(len(gh.check_run_reads()), 1, gh.check_run_reads())

    def test_at_the_cap_nothing_is_pushed_and_one_notice_is_posted(self):
        # A head already sitting on RETRIGGER_CAP re-pushes, still carrying
        # only a skipped Proof: nothing arrived after three empty commits.
        sha = "b" * 40
        shas = [sha] + [f"{i}" * 40 for i in range(1, reconcile.RETRIGGER_CAP)]
        commits = {}
        for i, s in enumerate(shas):
            parent = shas[i + 1] if i + 1 < len(shas) else PARENT
            commits[s] = _commit(s, age_min=40.0,
                                 message=reconcile.RETRIGGER_MESSAGE, parent=parent)
        gh = _one(sha, [SKIPPED_PROOF], commits=commits)
        sweeps = _Sweeps(gh)
        for _ in range(3):
            sweeps.sweep()
        self.assertEqual(gh.pushed, [], "a head at the cap was pushed again")
        self.assertEqual(gh.patched, [])
        self.assertEqual(len(sweeps.comments), 1, sweeps.comments)
        ident, body = sweeps.comments[0]
        self.assertEqual(ident, "DRE-1626")
        self.assertIn(f"{reconcile.NO_CHECKS_TAG} PR #1626:", body)
        self.assertIn("no check has run on its head commit", body)
        self.assertIn("cap", sweeps.stdout.lower())

    def test_the_receipt_line_names_why_and_which_repush(self):
        # One re-push already at the head: this is re-push 2 of the cap.
        sha = HEADS_OF_2026_12_07[3][1]
        commits = {
            sha: _commit(sha, age_min=25.0, message=reconcile.RETRIGGER_MESSAGE,
                         parent=PARENT),
            PARENT: _commit(PARENT, age_min=60.0),
        }
        runs = [
            {"name": "CI", "head_sha": sha, "conclusion": "startup_failure"},
            {"name": "Verify", "head_sha": sha, "conclusion": "startup_failure"},
            {"name": "Groom", "head_sha": sha, "conclusion": "success"},
        ]
        gh = _one(sha, [SKIPPED_PROOF, SKIPPED_PROOF], number=4872,
                  workflow_runs=runs, commits=commits)
        s = _Sweeps(gh).sweep(passes=("retrigger_dead_heads",))
        lines = [ln for ln in s.stdout.splitlines()
                 if ln.startswith("dead head:") and "re-push" in ln and "#4872" in ln]
        self.assertEqual(len(lines), 1, s.stdout)
        line = lines[0]
        self.assertIn(sha[:8], line)
        self.assertRegex(line, r"\b25m\b")
        self.assertIn("2 skipped check run", line)
        self.assertIn("startup_failure", line)
        self.assertIn("CI", line)
        self.assertIn("Verify", line)
        self.assertNotIn("Groom", line)
        self.assertIn(f"re-push 2 of {reconcile.RETRIGGER_CAP}", line)
        self.assertEqual(len(gh.pushed), 1)
        # The re-push depth is walked once: the refusal's cap check and the
        # receipt line's "re-push N" share one walk of the first parents.
        parent_reads = [a for a in gh.calls
                        if any(f"/git/commits/{PARENT}" in str(x) for x in a)]
        self.assertEqual(len(parent_reads), 1, parent_reads)

        # The workflow-run listing unreadable: the line says so, and the
        # check runs still decide — the commit is written.
        gh = _one(sha, [SKIPPED_PROOF], number=4872, commits=commits)
        gh.workflow_runs = {}
        s = _Sweeps(gh).sweep(passes=("retrigger_dead_heads",))
        line = next(ln for ln in s.stdout.splitlines()
                    if ln.startswith("dead head:") and "#4872" in ln)
        self.assertIn("workflow runs unreadable", line)
        self.assertIn("1 skipped check run", line)
        self.assertEqual(len(gh.pushed), 1, "an unreadable workflow listing stopped the re-push")

    def test_a_quiet_sweep_prints_one_summary_line(self):
        green = [SKIPPED_PROOF, _run("CI", conclusion="success")]
        gh = _GitHub(
            [_pr(11, "1" * 40), _pr(12, "2" * 40)],
            {"1" * 40: green, "2" * 40: green},
            {},
        )
        s = _Sweeps(gh).sweep(passes=("retrigger_dead_heads",))
        lines = s.stdout.strip().splitlines()
        self.assertEqual(len(lines), 1, s.stdout)
        self.assertIn("read 2", lines[0])
        self.assertIn("re-pushed 0", lines[0])
        self.assertIn("refused 0", lines[0])

        # And with nothing open at all, the pass still says it looked.
        s = _Sweeps(_GitHub([], {}, {})).sweep(passes=("retrigger_dead_heads",))
        lines = s.stdout.strip().splitlines()
        self.assertEqual(len(lines), 1, s.stdout)
        self.assertIn("read 0", lines[0])

    def test_one_check_run_read_per_head_per_sweep(self):
        ran, dirty, dead = "1" * 40, "2" * 40, "3" * 40
        gh = _GitHub(
            [_pr(21, ran), _pr(22, dirty, mstate="DIRTY"), _pr(23, dead)],
            {ran: [SKIPPED_PROOF, _run("CI", conclusion="success")],
             dirty: [SKIPPED_PROOF], dead: [SKIPPED_PROOF]},
            {ran: _commit(ran, 40.0), dirty: _commit(dirty, 40.0),
             dead: _commit(dead, 20.0)},
            {dead: []},
        )
        s = _Sweeps(gh).sweep()
        # The summary counts every open agent/* pull request the pass
        # listed, and names the conflicted one it skipped apart.
        summary = next(ln for ln in s.stdout.splitlines()
                       if ln.startswith("dead heads:"))
        self.assertIn("read 3 open agent/* pull request(s)", summary)
        self.assertIn("re-pushed 1", summary)
        self.assertIn("skipped 1 DIRTY", summary)
        reads = gh.check_run_reads()
        for sha in (ran, dirty, dead):
            with self.subTest(head=sha[:8]):
                self.assertEqual(
                    sum(1 for a in reads if any(sha in str(x) for x in a)), 1,
                    "both passes must share one check-run read per head",
                )
        workflow_reads = gh.workflow_run_reads()
        self.assertEqual(len(workflow_reads), 1, workflow_reads)
        self.assertIn(dead, " ".join(workflow_reads[0]))
        self.assertEqual(len(gh.pushed), 1)
        # The DIRTY head the first pass skipped was read by the second, and
        # reported: it never ran and it is past 30 minutes.
        self.assertEqual([i for i, _ in s.comments], ["DRE-22"])

        # A second sweep reads every head again: nothing stored outlives it.
        _Sweeps(gh).sweep()
        self.assertEqual(len(gh.check_run_reads()), 6)

    def test_a_head_with_no_check_run_at_all_says_so(self):
        # The original case this backstop has repaired since PR #25: no check
        # run on the head. Its line says that, never "0 skipped".
        sha = "9" * 40
        gh = _one(sha, [], age_min=20.0)
        s = _Sweeps(gh).sweep(passes=("retrigger_dead_heads",))
        line = next(ln for ln in s.stdout.splitlines()
                    if ln.startswith("dead head:") and "re-push" in ln)
        self.assertIn("no check run at all", line)
        self.assertNotIn("0 skipped", line)
        self.assertEqual(len(gh.pushed), 1)

        # The refusal line says it the same way.
        gh = _one(sha, [], age_min=20.0, mstate="UNKNOWN")
        s = _Sweeps(gh).sweep(passes=("retrigger_dead_heads",))
        line = next(ln for ln in s.stdout.splitlines()
                    if ln.startswith("dead head:") and "NOT re-pushing" in ln)
        self.assertIn("no check run at all", line)
        self.assertNotIn("0 skipped", line)
        self.assertEqual(gh.pushed, [])

    def test_a_refused_workflow_listing_keeps_the_sweep_green(self):
        """The workflow-run read names `startup_failure` on the receipt line
        and decides nothing — so a refusal of it, on the path every pipeline
        run takes (GH_DISPATCH_TOKEN set), is said on the `_degraded` ledger
        and never on `_read_failures`, which would turn a successful repair
        red and dispatch the medic (DRE-4214). An Actions incident is when
        this read is most likely to be refused."""
        sha = HEADS_OF_2026_12_07[0][1]
        refusals = {
            "forbidden": ("HTTP 403: Resource not accessible by integration",
                          "unreadable"),
            "rate limit": ("HTTP 403: API rate limit exceeded for installation",
                           "rate-limited"),
        }
        for label, (stderr, state) in refusals.items():
            with self.subTest(refusal=label):
                gh = _one(sha, [SKIPPED_PROOF], number=1623)
                ran = []

                def run(argv, _stderr=stderr, _ran=ran, **_kw):
                    _ran.append(argv)
                    return reconcile.subprocess.CompletedProcess(argv, 1, "", _stderr)

                s = _Sweeps(gh).sweep(passes=("retrigger_dead_heads",),
                                      dispatch_token="dispatch", run=run)
                self.assertEqual(len(ran), 1, ran)
                self.assertIn(f"head_sha={sha}", " ".join(ran[0]))
                self.assertEqual(s.read_failures, [], "an evidence-only read reddened the sweep")
                self.assertEqual(s.write_failures, [])
                self.assertEqual(len(s.degraded), 1, s.degraded)
                self.assertIn(sha[:8], s.degraded[0])
                self.assertIn(state, s.degraded[0])
                line = next(ln for ln in s.stdout.splitlines()
                            if ln.startswith("dead head:") and "re-push" in ln)
                self.assertIn("workflow runs unreadable", line)
                self.assertEqual(len(gh.pushed), 1, "the refusal stopped the re-push")
                self.assertEqual(len(gh.patched), 1)

    def test_an_unreadable_listing_is_said_never_counted_as_none(self):
        # The pull request listing read answered nothing: the summary says it
        # could not look, never "read 0", and the miss is on the ledger.
        gh = _GitHub([], {}, {})
        gh.gh = lambda *a: "" if a[:2] == ("pr", "list") else _GitHub.gh(gh, *a)
        s = _Sweeps(gh).sweep(passes=("retrigger_dead_heads",))
        summary = [ln for ln in s.stdout.splitlines() if ln.startswith("dead heads:")]
        self.assertEqual(len(summary), 1, s.stdout)
        self.assertIn("listing unreadable", summary[0])
        self.assertNotIn("read 0", summary[0])
        self.assertEqual(len(s.degraded), 1, s.degraded)
        self.assertEqual(s.read_failures, [])
        self.assertEqual(gh.pushed, [])

    def test_the_stored_answers_are_cleared_with_the_sweep(self):
        reconcile._head_checks["d" * 40] = [SKIPPED_PROOF]
        reconcile.reset_sweep_cards()
        self.assertEqual(reconcile._head_checks, {})


if __name__ == "__main__":
    unittest.main()
