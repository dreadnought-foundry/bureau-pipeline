"""The merge gate holds a branch carrying work the critic rejected on another
pull request that has not merged, open or closed (DRE-10779).

THE INCIDENT (2026-12-14, DeltaSolv). #348 was sent back at `2c3c6117`; its
author pushed `67ba33fb` and the fix `ba0d0e0d`. One second before the gate
looked at #349, #348 was closed because its base branch was deleted. #349
carried `2c3c6117` and neither later commit, was approved at its own head,
and condition S asked only about OPEN pull requests whose CURRENT head the
branch carries. #348 was neither, so #349 landed the rejected commit on
`main`.

Condition S now also reads, for every other pull request that has not
merged and shares history with the branch, the commit the critic last sent
back (R), the commit it approved after that (A), and the final head (H),
and holds by the card's table. Every case below runs the real gatherer
(`stacked_prs.gather_stack`) over a stubbed `gh` and hands its record to the
real gate (`merge_gate.decide`).
"""

from __future__ import annotations

import io
import json
import os
import re
import subprocess  # nosec B404 — fixed argv, our own script
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/deltasolv")
os.environ.setdefault("REPO_SLUG", "deltasolv")
os.environ.setdefault("GH_TOKEN", "x")

import merge_gate  # noqa: E402
import proof_reach  # noqa: E402
import stacked_prs  # noqa: E402

QA = "deltasolv-qa-bot[bot]"
REPO = "dreadnought-foundry/deltasolv"


def sha(prefix: str) -> str:
    """A full 40-hex SHA from an abbreviated one."""
    return (prefix + "0" * 40)[:40]


BASE = sha("bba5e000")            # main's tip, the compare's base
# #348: its oldest commit, the rejected commit, a later one, and the fix.
O348 = sha("3480a001")
R348 = sha("2c3c6117")            # REQUEST_CHANGES landed here
M348 = sha("67ba33fb")
H348 = sha("ba0d0e0d")            # its final head, the fix
# #349's own work on top of what it took from #348.
P349 = sha("3490b001")
H349 = sha("3490b002")

CLOSED_AT = "2026-12-14T23:42:59Z"   # #348 closed, one second before the gate


def at(hour: int, minute: int = 0) -> str:
    return f"2026-12-14T{hour:02d}:{minute:02d}:00Z"


def verdict(token: str, on: str, login: str = QA) -> dict:
    return {"user": {"login": login, "type": "Bot"},
            "body": f"🔎 QA Critic — VERDICT: {token} @{on}\n\nreasons"}


def rejected(on: str) -> dict:
    return verdict("REQUEST_CHANGES", on)


def approved(on: str) -> dict:
    return verdict("APPROVE", on)


def green_checks() -> list:
    return [{"name": "tests", "status": "completed", "conclusion": "success",
             "check_suite": {"id": 1}}]


def compare_record(shas, dates=None, total=None) -> dict:
    """`compare/<base>...<head>` as GitHub writes it: oldest commit first,
    each with its committer date."""
    dates = dates or {}
    commits = [{"sha": s, "commit": {"committer": {
        "date": dates.get(s, at(18, i))}}} for i, s in enumerate(shas)]
    return {"status": "ahead", "behind_by": 0, "ahead_by": len(shas),
            "base_commit": {"sha": BASE},
            "total_commits": len(shas) if total is None else total,
            "commits": commits,
            "files": [{"filename": "src/app.ts", "sha": "f" * 40,
                       "status": "modified", "additions": 1, "deletions": 0,
                       "changes": 1}]}


def node(number, state, commits, head_ref=None, updated=at(23), merged=False,
         total=None, head=None) -> dict:
    """One pull request as the GraphQL listing returns it."""
    return {"number": number, "state": state, "merged": merged,
            "headRefName": head_ref or f"agent/pr-{number}",
            "headRefOid": head or commits[-1],
            "updatedAt": updated,
            "commits": {"totalCount": len(commits) if total is None else total,
                        "nodes": [{"commit": {"oid": c}} for c in commits[:100]]}}


class World:
    """A stand-in for `stacked_prs._gh` over a small GitHub: the listing in
    UPDATED_AT order, comment threads, which commits are ancestors of the
    head and how each compares with the base. Every call is recorded."""

    def __init__(self, nodes, threads=None, own=349, own_ref="agent/pr-349",
                 head=H349, page_size=100, ancestors=(), base_status=None,
                 oldest_date=None, fail=()):
        self.nodes = list(nodes)
        self.threads = threads or {}
        self.own, self.own_ref, self.head = own, own_ref, head
        self.page_size = page_size
        self.ancestors = set(ancestors)
        self.base_status = base_status or {}
        self.oldest_date = oldest_date
        self.fail = fail
        self.calls = []

    def __call__(self, args):
        self.calls.append(list(args))
        joined = " ".join(args)
        if any(f in joined for f in self.fail):
            return None, "HTTP 502"
        if args[:2] == ["api", "graphql"]:
            return self._listing(args)
        path = next(a for a in args[1:] if not a.startswith("-"))
        m = re.search(r"issues/(\d+)/comments", path)
        if m:
            return json.dumps([self.threads.get(int(m.group(1)), [])]), None
        m = re.search(r"compare/([0-9a-f]{40})\.\.\.([0-9a-f]{40})(\?.*)?$", path)
        if m:
            left, right, query = m.groups()
            if query == "?per_page=1&page=1":
                return (self.oldest_date or "null") + "\n", None
            if right == self.head:      # the ancestor read
                return ("0" if left in self.ancestors else "7") + "\n", None
            if left == BASE:            # the base read
                return self.base_status.get(right, "ahead") + "\n", None
        return None, f"unexpected call {args}"

    def _listing(self, args):
        cursor = 0
        for a in args:
            if a.startswith("cursor="):
                cursor = int(a.split("=", 1)[1])
        page = self.nodes[cursor:cursor + self.page_size]
        more = cursor + self.page_size < len(self.nodes)
        return json.dumps({"data": {"repository": {
            "pullRequest": {"headRefName": self.own_ref},
            "pullRequests": {
                "pageInfo": {"hasNextPage": more,
                             "endCursor": str(cursor + self.page_size)},
                "nodes": page}}}}), None

    def paths(self, pattern) -> list:
        return [c for c in self.calls if any(re.search(pattern, a) for a in c)]


def gather(world, compare, pr=349, head=H349):
    with mock.patch.object(stacked_prs, "_gh", world):
        return stacked_prs.gather_stack(REPO, pr, compare, head_sha=head,
                                        qa_login=QA)


def decide(record, compare, pr=349, head=H349, own=None):
    return merge_gate.decide(
        head_sha=head, qa_login=QA, check_runs=green_checks(),
        comments=own if own is not None else [approved(head)],
        pr_number=pr, stack=stacked_prs.read_stack(record),
        branch_commits=stacked_prs.branch_commits(compare))


# The incident's three pull requests.
N331 = node(331, "MERGED", [sha("3310a001")], merged=True, updated=at(22))
N348 = node(348, "CLOSED", [O348, R348, M348, H348], updated=CLOSED_AT)
N349 = node(349, "OPEN", [O348, R348, P349, H349], updated=at(23, 50))
COMPARE_349 = compare_record([O348, R348, P349, H349])
THREADS = {348: [rejected(R348)]}


def incident(nodes=None, threads=None, compare=COMPARE_349, **world):
    w = World(nodes or [N349, N348, N331], threads or THREADS, **world)
    record = gather(w, compare)
    return w, record, decide(record, compare)


class TheIncidentTest(unittest.TestCase):
    """Criterion 1: DeltaSolv's three pull requests, replayed."""

    def test_349_is_held(self):
        _, _, decision = incident()
        self.assertEqual(decision.action, "hold", decision.reason)
        self.assertEqual(decision.stacked_on, [348])

    def test_the_reason_names_the_pull_request_its_state_the_commit_and_the_clear(self):
        _, _, decision = incident()
        for words in ("#348", "closed without merging", "2c3c6117",
                      "ba0d0e0d", "rebuilt without",
                      "no new review of a closed pull request will come"):
            self.assertIn(words, decision.reason)

    def test_the_reason_carries_no_verdict_marker(self):
        _, _, decision = incident()
        for forbidden in (merge_gate.CRITIC_MARKER, merge_gate.VERIFIER_MARKER,
                          "VERDICT:"):
            self.assertNotIn(forbidden, decision.reason)

    def test_the_merged_pull_request_is_no_candidate(self):
        w, record, _ = incident()
        self.assertNotIn("331", record["comments"])
        self.assertFalse(w.paths(r"issues/331/"))

    def test_the_closed_form_marker_names_the_head(self):
        _, _, decision = incident()
        self.assertEqual(
            decision.stack_mark,
            f"Merge gate: held @{H349} for #348 until the rejected commits "
            "are fixed or dropped")


class AnApprovalAfterTheRejectionTest(unittest.TestCase):
    """Criterion 2: #348 approved at its fix after the REQUEST_CHANGES."""

    THREADS = {348: [rejected(R348), approved(H348)]}

    def test_carrying_the_approved_fix_merges(self):
        n349 = node(349, "OPEN", [O348, R348, M348, H348, P349, H349])
        compare = compare_record([O348, R348, M348, H348, P349, H349])
        _, _, decision = incident([n349, N348], self.THREADS, compare)
        self.assertEqual(decision.action, "merge", decision.reason)

    def test_carrying_only_the_rejected_commit_holds(self):
        _, _, decision = incident(threads=self.THREADS)
        self.assertEqual(decision.action, "hold", decision.reason)
        self.assertIn("#348", decision.reason)
        self.assertIn("2c3c6117", decision.reason)
        self.assertIn("ba0d0e0d", decision.reason)


class ARefileTest(unittest.TestCase):
    """Criterion 3: a new pull request cut from #348's final head."""

    def test_a_refile_from_the_final_head_is_not_held(self):
        own = sha("3500c001")
        n350 = node(350, "OPEN", [O348, R348, M348, H348, own],
                    head_ref="agent/pr-350-refile")
        compare = compare_record([O348, R348, M348, H348, own])
        w = World([n350, N348], THREADS, own=350,
                  own_ref="agent/pr-350-refile", head=own)
        record = gather(w, compare, pr=350, head=own)
        decision = decide(record, compare, pr=350, head=own)
        self.assertEqual(decision.action, "merge", decision.reason)


class ABundleTest(unittest.TestCase):
    """Criterion 4: a closed pull request rejected at its own final head,
    absorbed into an approved bundle."""

    O360, H360 = sha("3600d001"), sha("3600d002")
    BUNDLE = sha("3610e001")

    def run_bundle(self, carried):
        n360 = node(360, "CLOSED", [self.O360, self.H360], updated=at(22))
        n361 = node(361, "OPEN", carried + [self.BUNDLE])
        compare = compare_record(carried + [self.BUNDLE])
        w = World([n361, n360], {360: [rejected(self.H360)]}, own=361,
                  own_ref="agent/pr-361", head=self.BUNDLE)
        record = gather(w, compare, pr=361, head=self.BUNDLE)
        return decide(record, compare, pr=361, head=self.BUNDLE)

    def test_the_bundle_is_held_and_only_a_rebuild_clears_it(self):
        decision = self.run_bundle([self.O360, self.H360])
        self.assertEqual(decision.action, "hold", decision.reason)
        self.assertIn("#360", decision.reason)
        self.assertIn("rebuilt without", decision.reason)
        self.assertNotIn("clears when this branch carries", decision.reason)

    def test_the_bundle_rebuilt_without_it_merges(self):
        decision = self.run_bundle([sha("3610e000")])
        self.assertEqual(decision.action, "merge", decision.reason)


class AnOpenPullRequestSentBackAtAnOlderCommitTest(unittest.TestCase):
    """Criterion 5: an open pull request whose head moved on past R."""

    def test_carrying_its_rejected_commit_holds(self):
        o, r, fix = sha("3700f001"), sha("3700f002"), sha("3700f003")
        n370 = node(370, "OPEN", [o, r, fix])
        n349 = node(349, "OPEN", [o, r, H349])
        compare = compare_record([o, r, H349])
        _, record, decision = incident([n349, n370], {370: [rejected(r)]},
                                       compare)
        self.assertEqual(decision.action, "hold", decision.reason)
        self.assertEqual(decision.stacked_on, [370])
        self.assertIn("#370", decision.reason)
        self.assertIn(r[:8], decision.reason)
        self.assertEqual(decision.stack_mark,
                         "Merge gate: held for #370 until approved")


class ALongCandidateTest(unittest.TestCase):
    """Criterion 6: a candidate past GitHub's 250-commit list is decided by
    its oldest commit."""

    LONG = [sha(f"30{i:03d}aa") for i in range(305)]

    def test_not_sharing_history_reads_no_thread(self):
        n = node(304, "CLOSED", self.LONG, total=305, updated=at(23, 30))
        w, record, decision = incident([N349, n], {304: [rejected(self.LONG[40])]})
        self.assertEqual(decision.action, "merge", decision.reason)
        self.assertFalse(w.paths(r"issues/304/"))
        self.assertFalse(w.paths(r"pulls/304/commits"))

    def test_sharing_its_rejected_commit_holds(self):
        n = node(304, "CLOSED", self.LONG, total=305, updated=at(23, 30))
        carried = self.LONG[:41] + [H349]
        compare = compare_record(carried, dates={s: at(18) for s in carried})
        w, _, decision = incident([N349, n], {304: [rejected(self.LONG[40])]},
                                  compare)
        self.assertEqual(decision.action, "hold", decision.reason)
        self.assertIn("#304", decision.reason)
        self.assertNotIn("UNKNOWN", decision.reason)
        self.assertFalse(w.paths(r"pulls/304/commits"))

    def test_a_rejected_commit_past_the_listed_window_holds(self):
        """The listing shows a candidate's oldest 100 commits only. Here
        #304's oldest 100 are already in the base, so the three-dot compare
        holds none of them; the branch carries #304's commits 101-130, R
        (#120) among them. Sharing is then read off the ancestor read on
        #304's oldest commit, never decided `False` off the window."""
        n = node(304, "CLOSED", self.LONG, total=305, updated=at(23, 30))
        r = self.LONG[119]
        carried = self.LONG[100:130] + [H349]
        self.assertNotIn(r, [c["commit"]["oid"] for c in n["commits"]["nodes"]])
        compare = compare_record(carried)
        w, record, decision = incident([N349, n], {304: [rejected(r)]},
                                       compare, ancestors=(self.LONG[0],))
        self.assertEqual([c["number"] for c in record["rejected"]["candidates"]],
                         [304])
        self.assertEqual(decision.action, "hold", decision.reason)
        self.assertEqual(decision.stacked_on, [304])
        self.assertIn(r[:8], decision.reason)
        self.assertNotIn("UNKNOWN", decision.reason)
        self.assertEqual(len(w.paths(rf"compare/{self.LONG[0]}\.\.\.")), 1)

    def test_a_short_candidate_makes_no_ancestor_read(self):
        """A candidate whose whole commit list is in the window is decided
        off the window alone, as before."""
        n = node(304, "CLOSED", self.LONG[:50], updated=at(23, 30))
        w, _, decision = incident([N349, n], {304: [rejected(self.LONG[40])]})
        self.assertEqual(decision.action, "merge", decision.reason)
        self.assertFalse(w.paths(r"/compare/"))


class NothingToHoldTest(unittest.TestCase):
    """Criteria 7 and 8."""

    def test_a_closed_pull_request_with_no_verdict(self):
        _, _, decision = incident(threads={348: []})
        self.assertEqual(decision.action, "merge", decision.reason)

    def test_a_closed_pull_request_the_critic_never_sent_back(self):
        _, _, decision = incident(threads={348: [approved(R348)]})
        self.assertEqual(decision.action, "merge", decision.reason)

    def test_a_rejection_by_anyone_but_the_critic(self):
        forged = verdict("REQUEST_CHANGES", R348, login="someone")
        _, _, decision = incident(threads={348: [forged]})
        self.assertEqual(decision.action, "merge", decision.reason)

    def test_the_same_head_branch_filed_again(self):
        n348 = node(348, "CLOSED", [O348, R348, M348, H348],
                    head_ref="agent/pr-349", updated=CLOSED_AT)
        _, _, decision = incident([N349, n348])
        self.assertEqual(decision.action, "merge", decision.reason)


# --------------------------------------------------------------------------- #
# a branch longer than the compare lists                                      #
# --------------------------------------------------------------------------- #

LISTED = [sha(f"4{i:03d}bb") for i in range(249)] + [H349]
TRUNCATED = compare_record(
    LISTED, dates={s: "2026-12-15T02:00:00Z" for s in LISTED}, total=634)
EARLY = "2026-12-08T18:59:35Z"   # the range's oldest commit, paged


def long_branch(base_status=None, ancestors=(O348, R348), oldest=EARLY,
                fail=(), threads=None):
    w = World([N349, N348], threads or THREADS, ancestors=ancestors,
              base_status=base_status, oldest_date=oldest, fail=fail)
    record = gather(w, TRUNCATED)
    return w, record, decide(record, TRUNCATED)


class ATruncatedRecordTest(unittest.TestCase):
    """Criteria 9 and 10."""

    def test_the_paged_cutoff_finds_the_candidate_and_holds(self):
        w, _, decision = long_branch()
        self.assertEqual(decision.action, "hold", decision.reason)
        self.assertIn("#348", decision.reason)
        self.assertEqual(len(w.paths(r"\?per_page=1&page=1$")), 1)

    def test_a_cutoff_off_the_listed_commits_would_skip_it(self):
        """The listed commits are all dated after #348's last update; a
        cutoff that late leaves #348 out and the branch merges. The case
        above holds only because the cutoff was paged."""
        _, _, decision = long_branch(oldest="2026-12-15T02:00:00Z")
        self.assertEqual(decision.action, "merge", decision.reason)

    def test_the_paged_read_is_made_only_on_a_truncated_record(self):
        w, _, _ = incident()
        self.assertFalse(w.paths(r"per_page=1&page=1"))

    def test_a_commit_already_in_the_base_is_never_carried(self):
        for status in ("behind", "identical"):
            with self.subTest(status=status):
                _, _, decision = long_branch({O348: status, R348: status})
                self.assertEqual(decision.action, "merge", decision.reason)

    def test_a_rejected_commit_ahead_of_the_base_holds(self):
        _, _, decision = long_branch({O348: "behind", R348: "ahead"})
        self.assertEqual(decision.action, "hold", decision.reason)
        self.assertIn("2c3c6117", decision.reason)

    def test_a_complete_record_makes_no_base_read(self):
        w, _, _ = incident()
        self.assertFalse(w.paths(rf"compare/{BASE}\.\.\."))


class UnknownHoldsTest(unittest.TestCase):
    """Criterion 11: every read that cannot be proved holds as UNKNOWN."""

    def assertUnknown(self, decision):
        self.assertEqual(decision.action, "hold", decision.reason)
        self.assertIn("UNKNOWN", decision.reason)

    def test_a_failed_listing_page(self):
        older = node(340, "CLOSED", [sha("3400a001")], updated=at(23, 1))
        w = World([N349, N348, older], THREADS, page_size=2,
                  fail=("cursor=2",))
        record = gather(w, COMPARE_349)
        self.assertUnknown(decide(record, COMPARE_349))

    def test_a_failed_cutoff_read(self):
        _, _, decision = long_branch(fail=("per_page=1&page=1",))
        self.assertUnknown(decision)

    def test_a_failed_ancestor_read(self):
        _, _, decision = long_branch(fail=(f"compare/{O348}...",))
        self.assertUnknown(decision)

    def test_a_failed_base_read(self):
        _, _, decision = long_branch(fail=(f"compare/{BASE}...{R348}",))
        self.assertUnknown(decision)

    def test_an_unreadable_thread(self):
        _, _, decision = incident(fail=("issues/348/",))
        self.assertUnknown(decision)

    def test_an_unreadable_thread_never_says_the_branch_carries_it(self):
        """standards/console-honesty.md rule 1: unknown is said as unknown.
        The gate could not read #348's thread, so the reason must not open
        by stating the carry as fact."""
        _, _, decision = incident(fail=("issues/348/",))
        self.assertNotIn("would land that work in the base", decision.reason)
        self.assertFalse(decision.reason.startswith("this branch carries"),
                         decision.reason)
        self.assertIn("could not read whether this branch carries work the "
                      "critic rejected", decision.reason)
        self.assertIn("#348 (closed without merging) — UNKNOWN",
                      decision.reason)

    def test_a_known_carry_and_an_unknown_one_are_said_apart(self):
        o, r, fix = sha("3700f001"), sha("3700f002"), sha("3700f003")
        n370 = node(370, "OPEN", [o, r, fix])
        n349 = node(349, "OPEN", [o, r, O348, R348, H349])
        compare = compare_record([o, r, O348, R348, H349])
        _, _, decision = incident(
            [n349, n370, N348], {370: [rejected(r)], 348: [rejected(R348)]},
            compare, fail=("issues/348/",))
        self.assertEqual(decision.action, "hold", decision.reason)
        self.assertEqual(decision.stacked_on, [348, 370])
        known, _, unknown = decision.reason.partition("could not read whether")
        self.assertIn("would land that work in the base", known)
        self.assertNotIn("would land", unknown)
        self.assertIn("#370 (open)", known)
        self.assertNotIn("#348", known)
        self.assertIn("#348 (closed without merging) — UNKNOWN", unknown)

    def test_a_failed_ancestor_read_on_a_long_candidate(self):
        """A candidate longer than its listed window, on a complete record,
        is decided by an ancestor read on its oldest commit; that read
        failing holds."""
        long = ALongCandidateTest.LONG
        n = node(304, "CLOSED", long, total=305, updated=at(23, 30))
        _, _, decision = incident([N349, n], {304: [rejected(long[119])]},
                                  fail=(f"compare/{long[0]}...",))
        self.assertUnknown(decision)


class ABlippedRecordTest(unittest.TestCase):
    """A compare record that cannot say what this branch carries (`{}`, or
    one with no `total_commits`) decides no candidate: the first one the
    listing names holds as UNKNOWN, and with none there is nothing to hold."""

    def test_a_closed_candidate_holds_unknown(self):
        w = World([N349, N348, N331], THREADS)
        record = gather(w, {})
        decision = decide(record, {})
        self.assertEqual(decision.action, "hold", decision.reason)
        self.assertIn("UNKNOWN", decision.reason)
        self.assertFalse(w.paths(r"issues/348/"))

    def test_nothing_else_filed_is_not_held_by_the_stack(self):
        w = World([N349], {})
        record = gather(w, {})
        self.assertIsNone(merge_gate.evaluate_stack(
            stacked_prs.read_stack(record), None, 349, QA, H349))
        self.assertEqual(len(w.calls), 1)


class TheReadIsCheapTest(unittest.TestCase):
    """Criterion 12: an unstacked branch costs one listing read per page."""

    def test_one_read_per_page_and_no_thread(self):
        stale = [node(300 + i, "CLOSED", [sha(f"30{i}cc")],
                      updated="2026-12-01T00:00:00Z") for i in range(4)]
        fresh = node(380, "OPEN", [sha("3800c001")], updated=at(23, 55))
        w = World([fresh, N349] + stale, page_size=2)
        record = gather(w, COMPARE_349)
        # Page 1 holds the open ones; page 2 is all closed and older than
        # the branch's oldest commit, so the listing stops there.
        self.assertEqual(len(w.calls), 2, w.calls)
        self.assertTrue(all(c[:2] == ["api", "graphql"] for c in w.calls))
        self.assertEqual(record["reads"]["github_reads"], 2)
        self.assertEqual(decide(record, COMPARE_349).action, "merge")


class TheReadsAreCountedTest(unittest.TestCase):
    """Criterion 14: the `reads` object, the `stack-read:` line, and no
    write call."""

    def run_cli(self, world, compare=COMPARE_349):
        with tempfile.TemporaryDirectory() as td:
            cmp_file, out = Path(td) / "compare.json", Path(td) / "stack.json"
            cmp_file.write_text(json.dumps(compare))
            buf = io.StringIO()
            with mock.patch.object(stacked_prs, "_gh", world), \
                    redirect_stdout(buf):
                rc = stacked_prs.main([
                    "gather", "--repo", REPO, "--pr", "349",
                    "--head-sha", H349, "--compare-file", str(cmp_file),
                    "--qa-login", QA, "--out", str(out)])
            return rc, json.loads(out.read_text()), buf.getvalue()

    def test_the_record_and_the_line_carry_the_same_counts(self):
        w = World([N349, N348, N331], THREADS)
        rc, record, printed = self.run_cli(w)
        self.assertEqual(rc, 0)
        self.assertEqual(record["reads"], {
            "open": 1, "closed_unmerged": 1, "github_reads": len(w.calls),
            "carrying_rejected": [348]})
        line = next(ln for ln in printed.splitlines()
                    if ln.startswith(stacked_prs.TAG))
        self.assertEqual(stacked_prs.TAG, "stack-read:")
        self.assertEqual(
            line, f"stack-read: open=1 closed without merging=1 "
                  f"reads={len(w.calls)} carrying rejected=#348")

    def test_none_carried_reads_an_empty_list(self):
        w = World([N349], {})
        _, record, printed = self.run_cli(w)
        self.assertEqual(record["reads"]["carrying_rejected"], [])
        self.assertIn("carrying rejected=none", printed)

    def test_the_gather_writes_nothing(self):
        w = World([N349, N348, N331], THREADS, ancestors=(O348, R348),
                  oldest_date=EARLY)
        self.run_cli(w, TRUNCATED)
        self.assertTrue(w.calls)
        for call in w.calls:
            for flag in ("-X", "--method"):
                if flag in call:
                    self.assertEqual(call[call.index(flag) + 1].upper(), "GET")
            self.assertNotIn("mutation", " ".join(call).lower())


class TheProofReachEntryTest(unittest.TestCase):
    """Criterion 15."""

    def test_the_entry(self):
        doc = json.loads((ROOT / "config" / "proof-reach.json").read_text())
        entry = next(e for e in doc["log_lines"] if e["tag"] == "stack-read:")
        self.assertEqual(entry["printed_by"], "scripts/stacked_prs.py")
        self.assertEqual(entry["constant"], "TAG")

    def test_the_check_passes(self):
        self.assertEqual(proof_reach.check(ROOT), [])


class TheConflictRoundIsUnchangedTest(unittest.TestCase):
    """Criterion 16: `conflict-check` reads only the open listing."""

    def test_only_the_open_listing_is_read(self):
        calls = []
        parent = sha("2582abcd")
        compare = compare_record([parent, H349])

        def fake(args):
            calls.append(list(args))
            joined = " ".join(args)
            if "pulls?state=open" in joined:
                return "\n".join(json.dumps(x) for x in (
                    {"number": 349, "head_sha": H349},
                    {"number": 2582, "head_sha": parent})), None
            if "/compare/" in joined:
                return json.dumps(compare), None
            # A closed pull request would answer here, were it asked.
            return json.dumps({"data": {"repository": {"pullRequests": {
                "pageInfo": {"hasNextPage": False}, "nodes": [N348]}}}}), None

        with mock.patch.object(stacked_prs, "_gh", fake):
            answer = stacked_prs.conflict_check(REPO, 349, "main", H349)
        self.assertEqual(answer, {"STACK": "stacked", "STACK_ON": "2582"})
        self.assertEqual(len(calls), 2, calls)
        self.assertIn("pulls?state=open", " ".join(calls[0]))
        self.assertNotIn("graphql", calls[0])
        self.assertFalse([c for c in calls if "comments" in " ".join(c)])


# --------------------------------------------------------------------------- #
# the shipped step: the note goes up under the closed-form marker              #
# --------------------------------------------------------------------------- #

STUB = r'''#!/usr/bin/env python3
import json, os, re, sys

args = sys.argv[1:]
with open(os.environ["GH_LOG"], "a") as fh:
    fh.write(json.dumps(args) + "\n")
fx = json.load(open(os.environ["FIXTURE"]))
threads_file = os.environ["THREADS"]
threads = json.load(open(threads_file))


def emit(value):
    print(value if isinstance(value, str) else json.dumps(value))
    raise SystemExit(0)


def opt(name):
    return args[args.index(name) + 1] if name in args else None


if args[:2] == ["pr", "view"] and not opt("--jq"):
    record = dict(fx["pr"], url="https://github.com/o/r/pull/349",
                  author={"is_bot": True, "login": "app/deltasolv-bot"})
    emit({f: record[f] for f in opt("--json").split(",") if f in record})
if args[:2] == ["pr", "view"]:
    value = fx["pr"][(opt("--jq") or "").lstrip(".")]
    emit("true" if value is True else "false" if value is False else str(value))
if args[:2] == ["run", "list"]:
    emit([])
if args[:2] == ["pr", "merge"]:
    emit("merged")
if args[:2] == ["api", "graphql"]:
    emit({"data": {"repository": {
        "pullRequest": {"headRefName": fx["pr"]["headRefName"]},
        "pullRequests": {"pageInfo": {"hasNextPage": False, "endCursor": None},
                         "nodes": fx["nodes"]}}}})
if args[0] == "api":
    if opt("--jq") == ".default_branch":
        emit("main")
    method = opt("--method") or "GET"
    path = [a for a in args[1:] if "/" in a and not a.startswith("-")][0]
    m = re.search(r"issues/(\d+)/comments", path)
    if method == "POST" and m:
        rows = threads.setdefault(m.group(1), [])
        row = {"id": 900 + len(rows), "user": {"login": os.environ["QA_LOGIN"]},
               "body": json.loads(sys.stdin.read())["body"]}
        rows.append(row)
        json.dump(threads, open(threads_file, "w"))
        emit(row)
    if method == "DELETE":
        emit({})
    if m:
        rows = threads.get(m.group(1), [])
        paging = path.replace("per_page", "")
        if "page=" in paging and "page=1" not in paging:
            emit([])
        emit([rows] if "--slurp" in args else rows)
    if "check-runs" in path:
        emit({"check_runs": fx["check_runs"]})
    if "/compare/" in path:
        emit(fx["compare"])
    if "actions/runs" in path:
        emit({"workflow_runs": []})
    if "/commits" in path:
        emit([{"sha": fx["pr"]["headRefOid"]}])
    if "/pulls/" in path:
        emit("deltasolv-bot[bot]" if opt("--jq") else {})
    emit({})
sys.stderr.write("unexpected gh call: %r\n" % (args,))
raise SystemExit(2)
'''


def run_shipped_script(threads, nodes) -> tuple:
    fixture = {
        "pr": {"headRefName": "agent/pr-349", "state": "OPEN",
               "mergeStateStatus": "CLEAN", "isDraft": False,
               "isCrossRepository": False,
               "headRefOid": H349, "baseRefName": "main",
               "url": f"https://github.com/{REPO}/pull/349"},
        "check_runs": green_checks(),
        "compare": COMPARE_349,
        "nodes": nodes,
    }
    with tempfile.TemporaryDirectory() as raw:
        td = Path(raw)
        (td / "bin").mkdir()
        stub = td / "bin" / "gh"
        stub.write_text(STUB)
        stub.chmod(0o755)  # nosec B103 — a test stub on PATH
        os.symlink(ROOT, td / ".bureau-pipeline")
        (td / "fixture.json").write_text(json.dumps(fixture))
        (td / "threads.json").write_text(json.dumps(
            {str(n): rows for n, rows in threads.items()}))
        (td / "gh.log").write_text("")
        env = {
            **{k: v for k, v in os.environ.items() if k != "LINEAR_API_KEY"},
            "PATH": f"{td / 'bin'}{os.pathsep}{os.environ['PATH']}",
            "PR": "349", "GH_TOKEN": "qa-token", "REPO_FULL": REPO,
            "WORKFLOW_TOKEN": "workflow-token", "QA_LOGIN": QA,
            "FIXTURE": str(td / "fixture.json"),
            "THREADS": str(td / "threads.json"),
            "GH_LOG": str(td / "gh.log"),
        }
        proc = subprocess.run(  # nosec B603 B607 — fixed argv, our own script
            ["bash", str(ROOT / "scripts" / "evaluate_and_merge.sh")],
            cwd=td, capture_output=True, text=True, env=env)
        calls = [json.loads(ln)
                 for ln in (td / "gh.log").read_text().splitlines() if ln]
        final = json.loads((td / "threads.json").read_text())
    return proc, calls, final


class TheShippedScriptPostsTheClosedFormNoteTest(unittest.TestCase):
    """Criterion 13: evaluate_and_merge.sh posts the stack note under the
    `stack_mark=` line."""

    @classmethod
    def setUpClass(cls):
        cls.proc, cls.calls, cls.threads = run_shipped_script(
            {348: [rejected(R348)], 349: [approved(H349)]},
            [N349, N348, N331])

    def test_the_script_exits_clean(self):
        self.assertEqual(self.proc.returncode, 0,
                         f"{self.proc.stdout}\n{self.proc.stderr}")

    def test_it_never_merges(self):
        self.assertFalse([c for c in self.calls if c[:2] == ["pr", "merge"]])

    def test_the_note_is_posted_under_the_closed_form_marker(self):
        notes = [c["body"] for c in self.threads["349"]
                 if c["body"].startswith("⏸️")]
        self.assertEqual(len(notes), 1, notes)
        self.assertTrue(notes[0].startswith(
            f"⏸️ Merge gate: held @{H349} for #348 until the rejected "
            "commits are fixed or dropped — "), notes[0])

    def test_the_log_carries_the_stack_read_line(self):
        self.assertIn("stack-read: open=1 closed without merging=1",
                      self.proc.stdout)


class TheOpenFormMarkerIsTodaysTest(unittest.TestCase):
    """Criterion 13, first half: every blocker open, today's marker."""

    def test_the_open_form(self):
        parent = sha("2582abcd")
        n = node(2582, "OPEN", [parent])
        compare = compare_record([parent, H349])
        _, _, decision = incident([N349, n], {2582: [rejected(parent)]},
                                  compare)
        self.assertEqual(decision.stack_mark,
                         "Merge gate: held for #2582 until approved")


class TheCliPrintsTheClosedFormMarkerTest(unittest.TestCase):
    """Criterion 13, second half: the incident's closed blocker, and the
    gate's CLI prints the head-bound marker on its `stack_mark=` line."""

    def test_the_cli_prints_it(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            w = World([N349, N348, N331], THREADS)
            (td / "stack.json").write_text(json.dumps(gather(w, COMPARE_349)))
            (td / "compare.json").write_text(json.dumps(COMPARE_349))
            (td / "checks.json").write_text(json.dumps(green_checks()))
            (td / "comments.json").write_text(json.dumps([approved(H349)]))
            (td / "runs.json").write_text(json.dumps({"workflow_runs": []}))
            buf = io.StringIO()
            with redirect_stdout(buf):
                merge_gate.main([
                    "--head-sha", H349, "--qa-login", QA,
                    "--check-runs-file", str(td / "checks.json"),
                    "--comments-file", str(td / "comments.json"),
                    "--workflow-runs-file", str(td / "runs.json"),
                    "--compare-file", str(td / "compare.json"),
                    "--pr-number", "349",
                    "--stack-file", str(td / "stack.json")])
        lines = buf.getvalue().splitlines()
        self.assertIn(
            f"stack_mark=Merge gate: held @{H349} for #348 until the "
            "rejected commits are fixed or dropped", lines)
        self.assertIn("stacked_on=#348", lines)


if __name__ == "__main__":
    unittest.main()
