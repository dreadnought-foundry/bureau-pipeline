"""The gate refuses to land another open PR's unapproved work (DRE-4103).

THE INCIDENT (2026-09-16 17:08 PT, agent-bureau). Three branches were
stacked, each on the one below:

    ec7336be (#2582 head) --7 commits--> 81af6ed (#2583 head)
                          --3 commits--> ce204d38 (#2585 head)

#2582 and #2583 stood under REQUEST_CHANGES; #2585 carried an APPROVE bound
to its own head. Merge Gate run 35165261547 read #2585's verdicts and
nothing else, decided `merge`, and the merge commit made all three heads
reachable from `main` — so GitHub marked the two rejected pull requests
merged too, and linear-sync closed all three cards as Done.

`decide()` was right about the pull request it was given. The hole was that
the gate had no notion of stacking at all: it never asked which OTHER open
pull requests' heads the branch carries. Condition S (`evaluate_stack`) asks
that, over the stack record `stacked_prs.py gather` writes, and HOLDS while
any of them lacks an APPROVE bound to its own head — naming each one, on
the PR, in plain English.

The shape below is the real one: the SHAs are the incident's (padded to the
full 40 hex the gate requires), and the compare record lists every commit
#2585 would bring into `main`, the two lower heads among them.
"""

from __future__ import annotations

import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import yaml

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "merge_gate.py"
WORKFLOW = ROOT / ".github" / "workflows" / "merge-gate.yml"

sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/agent-bureau")
os.environ.setdefault("REPO_SLUG", "agent-bureau")
os.environ.setdefault("GH_TOKEN", "x")

from gate_card_labels import link_pipeline  # noqa: E402
import merge_gate  # noqa: E402
import reconcile  # noqa: E402
import stacked_prs  # noqa: E402
import step_shell  # noqa: E402

QA = "agent-bureau-qa-bot[bot]"
REPO = "dreadnought-foundry/agent-bureau"


def sha(prefix: str) -> str:
    """A full 40-hex SHA from the incident's abbreviated one."""
    return (prefix + "0" * 40)[:40]


HEAD_2582 = sha("ec7336be")
HEAD_2583 = sha("81af6ed1")
HEAD_2585 = sha("ce204d38")

# #2585's own contribution relative to main: #2582's commits up to its head,
# the seven that make #2583, and the three that make #2585.
BRANCH_SHAS = (
    [sha(f"a{i:02d}") for i in range(4)] + [HEAD_2582]
    + [sha(f"b{i:02d}") for i in range(6)] + [HEAD_2583]
    + [sha(f"c{i:02d}") for i in range(2)] + [HEAD_2585]
)
COMPARE = {
    "status": "ahead",
    "behind_by": 0,
    "total_commits": len(BRANCH_SHAS),
    "commits": [{"sha": s} for s in BRANCH_SHAS],
    "files": [{"filename": "console/src/capacity.tsx", "sha": "f" * 40,
               "status": "modified", "additions": 3, "deletions": 1,
               "changes": 4}],
}
COMMITS = stacked_prs.branch_commits(COMPARE)

OPEN_ALL = [
    {"number": 2582, "head_sha": HEAD_2582},
    {"number": 2583, "head_sha": HEAD_2583},
    {"number": 2585, "head_sha": HEAD_2585},
]


def verdict(token: str, at: str, login: str = QA) -> dict:
    return {"user": {"login": login, "type": "Bot"},
            "body": f"🔎 QA Critic — VERDICT: {token} @{at}\n\nreasons"}


def rejected(at: str) -> dict:
    return verdict("REQUEST_CHANGES", at)


def approved(at: str) -> dict:
    return verdict("APPROVE", at)


def green_checks() -> list:
    return [{"name": "tests", "status": "completed", "conclusion": "success",
             "check_suite": {"id": 1}}]


def stack_record(open_prs=OPEN_ALL, comments=None, **extra) -> dict:
    """The record `stacked_prs.py gather` writes, in its on-disk shape:
    comment records are `gh api --paginate --slurp` pages."""
    record = {"readable": True, "open_prs": list(open_prs),
              "comments": {str(n): [c] for n, c in (comments or {}).items()}}
    record.update(extra)
    return record


INCIDENT = stack_record(comments={
    2582: [rejected(HEAD_2582)],
    2583: [rejected(HEAD_2583)],
})
ALL_APPROVED = stack_record(comments={
    2582: [approved(HEAD_2582)],
    2583: [approved(HEAD_2583)],
})


def gate(record=INCIDENT, commits=COMMITS, comments=None, **kw):
    """`decide()` for #2585 at the moment of the incident: CI green, its own
    critic APPROVE bound to its own head."""
    base = dict(
        head_sha=HEAD_2585,
        qa_login=QA,
        check_runs=green_checks(),
        comments=comments if comments is not None else [approved(HEAD_2585)],
        pr_number=2585,
        stack=None if record is None else stacked_prs.read_stack(record),
        branch_commits=commits,
    )
    base.update(kw)
    return merge_gate.decide(**base)


class TheIncidentTest(unittest.TestCase):
    """Criterion 4, first shape: a three-deep stack, the bottom two
    rejected."""

    def test_the_merge_the_gate_made_that_evening(self):
        """THE MUTATION CHECK. Withhold the stack record — the pre-DRE-4103
        gate — and the same inputs merge. Everything below is proving the
        stack record is what holds, not some other condition."""
        self.assertEqual(gate(record=None).action, "merge")

    def test_the_gate_holds(self):
        decision = gate()
        self.assertEqual(decision.action, "hold", decision.reason)

    def test_the_refusal_names_each_blocking_pull_request_and_its_verdict(self):
        reason = gate().reason
        for number in ("#2582", "#2583"):
            self.assertIn(number, reason)
        self.assertEqual(reason.count("REQUEST_CHANGES"), 2, reason)
        self.assertIn("asked for changes", reason)

    def test_the_blockers_are_reported_for_the_note_on_the_pr(self):
        self.assertEqual(gate().stacked_on, [2582, 2583])

    def test_the_refusal_carries_no_verdict_shaped_text(self):
        """The reason is posted on the PR under the qa-bot login. A body
        carrying the critic's marker would re-wake the gate's own
        issue_comment leg and would BE a verdict-shaped credential
        (standards/untrusted-content.md)."""
        reason = gate().reason
        for forbidden in (merge_gate.CRITIC_MARKER, merge_gate.VERIFIER_MARKER,
                          "VERDICT:"):
            self.assertNotIn(forbidden, reason)

    def test_one_rejected_pull_request_below_is_enough(self):
        record = stack_record(comments={
            2582: [approved(HEAD_2582)],
            2583: [rejected(HEAD_2583)],
        })
        decision = gate(record)
        self.assertEqual(decision.action, "hold")
        self.assertEqual(decision.stacked_on, [2583])
        self.assertNotIn("#2582", decision.reason)

    def test_the_pull_requests_own_rejection_still_reads_first(self):
        """The stack is asked only once the pull request's own verdicts say
        merge; its own REQUEST_CHANGES is the more direct answer."""
        decision = gate(comments=[rejected(HEAD_2585)])
        self.assertEqual(decision.action, "hold")
        self.assertEqual(decision.stacked_on, [])
        self.assertNotIn("#2582", decision.reason)

    def test_a_draft_on_a_rejected_stack_is_held_not_handed_to_a_human(self):
        """Condition 4's note says "everything else is green". On a rejected
        stack that sentence is false, so the stack answers first."""
        decision = gate(is_draft=True)
        self.assertEqual(decision.action, "hold")


class EveryReadingThatIsNotAnApprovalHoldsTest(unittest.TestCase):
    """What "a standing non-APPROVE critic verdict" covers. The gate merges
    a stack only when every open pull request under it is APPROVED at its
    own head; anything else is named and held."""

    def reading_for_2583(self, *comments):
        record = stack_record(comments={
            2582: [approved(HEAD_2582)],
            2583: list(comments),
        })
        decision = gate(record)
        self.assertEqual(decision.action, "hold", decision.reason)
        self.assertEqual(decision.stacked_on, [2583])
        return decision.reason

    def test_no_review_yet(self):
        self.assertIn("not reviewed", self.reading_for_2583())

    def test_an_approval_of_an_older_commit(self):
        reason = self.reading_for_2583(approved(sha("0dd")))
        self.assertIn("older commit", reason)

    def test_a_forged_approval(self):
        """Only the qa-bot App's verdicts count, below as on the PR itself."""
        reason = self.reading_for_2583(
            verdict("APPROVE", HEAD_2583, login="someone"))
        self.assertIn("not reviewed", reason)

    def test_the_latest_verdict_wins(self):
        self.reading_for_2583(approved(HEAD_2583), rejected(HEAD_2583))
        record = stack_record(comments={
            2582: [approved(HEAD_2582)],
            2583: [rejected(HEAD_2583), approved(HEAD_2583)],
        })
        self.assertEqual(gate(record).action, "merge")


class LegitimateStacksStillMergeTest(unittest.TestCase):
    """Criterion 3 and criterion 4's other two shapes."""

    def test_a_three_deep_stack_fully_approved_merges(self):
        decision = gate(ALL_APPROVED)
        self.assertEqual(decision.action, "merge", decision.reason)
        self.assertEqual(decision.stacked_on, [])

    def test_a_stack_whose_parents_have_since_merged_merges(self):
        """#2582 and #2583 merged: they are no longer open, so they are no
        longer anything this merge could carry in unapproved. Their old
        REQUEST_CHANGES verdicts are still on their threads — the record
        never fetches them, because nothing open is stacked."""
        record = stack_record(open_prs=[OPEN_ALL[2]])
        decision = gate(record)
        self.assertEqual(decision.action, "merge", decision.reason)

    def test_a_stack_whose_direct_parent_has_merged_still_answers_for_the_rest(self):
        record = stack_record(open_prs=[OPEN_ALL[0], OPEN_ALL[2]],
                              comments={2582: [rejected(HEAD_2582)]})
        decision = gate(record)
        self.assertEqual(decision.action, "hold")
        self.assertEqual(decision.stacked_on, [2582])

    def test_an_unrelated_rejected_pull_request_does_not_block(self):
        """Only a head this branch CARRIES blocks. A rejected pull request
        elsewhere in the repo is not in #2585's commits and is not asked."""
        record = stack_record(open_prs=OPEN_ALL[2:] + [
            {"number": 2600, "head_sha": sha("dead")}])
        self.assertEqual(gate(record).action, "merge")

    def test_no_other_open_pull_request_needs_no_commit_record(self):
        """With nothing else open there is nothing to be stacked on, so a
        blipped compare record (no commit list) costs nothing."""
        record = stack_record(open_prs=[OPEN_ALL[2]])
        self.assertEqual(gate(record, commits=None).action, "merge")


class UnknownHoldsTest(unittest.TestCase):
    """Criterion 5: a reading that cannot be taken says UNKNOWN and holds —
    never "there are no open pull requests"."""

    def test_open_pull_requests_that_cannot_be_listed(self):
        record = {"readable": False, "detail": "HTTP 502"}
        decision = gate(record)
        self.assertEqual(decision.action, "hold")
        self.assertTrue(decision.reason.startswith("UNKNOWN"), decision.reason)
        self.assertIn("HTTP 502", decision.reason)

    def test_a_record_that_is_not_a_record(self):
        for payload in (None, [], "x", {"readable": True},
                        {"readable": True, "open_prs": [{"number": "x"}]}):
            with self.subTest(payload=payload):
                decision = gate(payload if payload is not None else {})
                self.assertEqual(decision.action, "hold")
                self.assertIn("UNKNOWN", decision.reason)

    def test_a_commit_record_that_cannot_prove_what_the_branch_carries(self):
        """Other pull requests are open and the compare record is blipped or
        truncated: nothing can say none of their heads is in this branch."""
        decision = gate(commits=None)
        self.assertEqual(decision.action, "hold")
        self.assertTrue(decision.reason.startswith("UNKNOWN"))

    def test_a_stacked_pull_request_whose_thread_cannot_be_read(self):
        record = stack_record(comments={2582: [approved(HEAD_2582)]})
        record["comments"]["2583"] = None
        decision = gate(record)
        self.assertEqual(decision.action, "hold")
        self.assertEqual(decision.stacked_on, [2583])
        self.assertIn("UNKNOWN", decision.reason)

    def test_a_stacked_pull_request_the_gatherer_never_read(self):
        """The gatherer and the gate compute the stack with the same function
        over the same compare record; if they ever disagree, the pull request
        the gate found and the gatherer did not is UNKNOWN, not approved."""
        record = stack_record(comments={2582: [approved(HEAD_2582)]})
        self.assertEqual(gate(record).action, "hold")


class HoldIsNotAFailureTest(unittest.TestCase):
    """Criterion 2: the refusal is a `hold` — exit 0, reconsidered the way
    any other held pull request is."""

    def run_cli(self, record, extra=()):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            files = {
                "check-runs": {"check_runs": green_checks()},
                "comments": [[approved(HEAD_2585)]],
                "workflow-runs": {"workflow_runs": []},
                "compare": COMPARE,
            }
            for name, payload in files.items():
                (td / f"{name}.json").write_text(json.dumps(payload))
            argv = [sys.executable, str(SCRIPT),
                    "--head-sha", HEAD_2585, "--qa-login", QA,
                    "--pr-number", "2585"]
            for name in files:
                argv += [f"--{name}-file", str(td / f"{name}.json")]
            if record is not None:
                (td / "stack.json").write_text(json.dumps(record))
            argv += ["--stack-file", str(td / "stack.json"), *extra]
            return subprocess.run(argv, capture_output=True, text=True)

    def test_the_incident_is_decided_hold_with_exit_zero(self):
        proc = self.run_cli(INCIDENT)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("decision=hold", proc.stdout)
        self.assertIn("stacked_on=#2582, #2583", proc.stdout)

    def test_a_fully_approved_stack_merges_from_the_cli(self):
        proc = self.run_cli(ALL_APPROVED)
        self.assertIn("decision=merge", proc.stdout, proc.stderr)
        self.assertNotIn("stacked_on=", proc.stdout)

    def test_a_missing_stack_file_is_unknown_and_holds(self):
        proc = self.run_cli(None)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("decision=hold", proc.stdout)
        self.assertIn("UNKNOWN", proc.stdout)

    def test_the_held_pull_request_is_one_reconcile_keeps_waking_the_gate_for(self):
        """Reconsidered "the way any other held PR is": the sweep re-triggers
        the gate for any In Review pull request whose own verdict binds its
        head, and a stack-held pull request's own APPROVE does."""
        pr = {"headRefOid": HEAD_2585, "comments": [{
            "author": {"login": "agent-bureau-qa-bot"},
            "body": approved(HEAD_2585)["body"],
        }]}
        self.assertTrue(reconcile.has_verdict(pr))


class AncestryTest(unittest.TestCase):
    """`stacked_prs` — the one home of "which open heads does this branch
    carry", read by both the gatherer and the gate."""

    def test_the_incidents_stack(self):
        self.assertEqual(
            stacked_prs.stacked_on(
                stacked_prs.read_stack(INCIDENT).open_prs, 2585, COMMITS),
            [(2582, HEAD_2582), (2583, HEAD_2583)],
        )

    def test_a_complete_commit_record(self):
        self.assertEqual(COMMITS, frozenset(BRANCH_SHAS))

    def test_a_truncated_or_blipped_commit_record_proves_nothing(self):
        truncated = dict(COMPARE, total_commits=300)
        for payload in ({}, None, [], truncated,
                        dict(COMPARE, commits="x"),
                        {"commits": COMPARE["commits"]}):
            with self.subTest(payload=payload if payload != truncated else "truncated"):
                self.assertIsNone(stacked_prs.branch_commits(payload))


def listing_answer(open_lines=()) -> str:
    """The gate's candidate listing (DRE-10779) — one GraphQL page holding
    the open pull requests a fake lists, each one commit deep (its head),
    and nothing closed."""
    nodes = [{"number": p["number"], "state": "OPEN", "merged": False,
              "headRefName": f"agent/pr-{p['number']}",
              "headRefOid": p["head_sha"], "updatedAt": "2026-12-20T00:00:00Z",
              "commits": {"totalCount": 1,
                          "nodes": [{"commit": {"oid": p["head_sha"]}}]}}
             for p in open_lines]
    return json.dumps({"data": {"repository": {
        "pullRequest": {"headRefName": "agent/the-gated-pull-request"},
        "pullRequests": {"pageInfo": {"hasNextPage": False, "endCursor": None},
                         "nodes": nodes}}}})


def gh_answers(open_lines=None, threads=None, fail=()):
    """A stand-in for `stacked_prs._gh`: `(stdout, None)` or `(None, detail)`,
    recording every call."""
    calls = []

    def fake(args):
        calls.append(list(args))
        path = next(a for a in args[1:] if not a.startswith("-"))
        if any(f in path for f in fail):
            return None, "HTTP 502"
        if path == "graphql":
            return listing_answer(open_lines or []), None
        m = re.search(r"issues/(\d+)/comments", path)
        if m:
            return json.dumps([(threads or {}).get(int(m.group(1)), [])]), None
        return None, f"unexpected call {args}"

    return fake, calls


class GathererTest(unittest.TestCase):
    """`stacked_prs.gather_stack` — the one seam here that touches the
    network. It never raises: an unreadable read is written INTO the record,
    and the gate holds on it."""

    def gather(self, fake, compare=COMPARE):
        with mock.patch.object(stacked_prs, "_gh", fake):
            return stacked_prs.gather_stack(REPO, 2585, compare)

    def test_the_incident_record_reproduces_the_hold(self):
        fake, calls = gh_answers(OPEN_ALL, {2582: [rejected(HEAD_2582)],
                                            2583: [rejected(HEAD_2583)]})
        record = self.gather(fake)
        self.assertEqual(gate(record).action, "hold")
        self.assertEqual(gate(record).stacked_on, [2582, 2583])

    def test_only_stacked_pull_requests_threads_are_read(self):
        """One listing, plus one thread per pull request this branch carries
        — an unstacked repo, the ordinary case, costs exactly one call."""
        others = OPEN_ALL[2:] + [{"number": 2600, "head_sha": sha("dead")}]
        fake, calls = gh_answers(others)
        record = self.gather(fake)
        self.assertEqual(len(calls), 1, calls)
        self.assertEqual(gate(record).action, "merge")

    def test_the_listing_is_the_graphql_candidate_listing(self):
        """Since DRE-10779 the listing is GraphQL, newest update first, and
        asks for its paging cursor; tests/test_merge_gate_rejected_carry.py
        follows the pages (`UnknownHoldsTest`, `TheReadIsCheapTest`)."""
        fake, calls = gh_answers(OPEN_ALL[2:])
        self.gather(fake)
        self.assertEqual(calls[0][:2], ["api", "graphql"])
        self.assertIn("orderBy: {field: UPDATED_AT, direction: DESC}",
                      " ".join(calls[0]))
        self.assertIn("pageInfo { hasNextPage endCursor }", " ".join(calls[0]))

    def test_a_failed_listing_is_recorded_unreadable(self):
        fake, _ = gh_answers(fail=("graphql",))
        record = self.gather(fake)
        self.assertFalse(record["readable"])
        self.assertEqual(gate(record).action, "hold")

    def test_an_unparseable_listing_is_recorded_unreadable(self):
        def fake(args):
            return "<html>rate limited</html>", None
        record = self.gather(fake)
        self.assertFalse(record["readable"])

    def test_a_failed_thread_read_is_recorded_as_unknown(self):
        fake, _ = gh_answers(OPEN_ALL, {2582: [approved(HEAD_2582)]},
                             fail=("issues/2583/",))
        record = self.gather(fake)
        self.assertIsNone(record["comments"]["2583"])
        decision = gate(record)
        self.assertEqual(decision.action, "hold")
        self.assertEqual(decision.stacked_on, [2583])

    def test_a_blipped_compare_record_reads_no_threads(self):
        fake, calls = gh_answers(OPEN_ALL)
        record = self.gather(fake, compare={})
        self.assertEqual(len(calls), 1)
        self.assertEqual(gate(record, commits=None).action, "hold")

    def test_the_cli_writes_the_record_and_exits_zero_even_when_unreadable(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "stack.json"
            (Path(td) / "compare.json").write_text("not json")
            fake, _ = gh_answers(fail=("graphql",))
            with mock.patch.object(stacked_prs, "_gh", fake):
                rc = stacked_prs.main([
                    "gather", "--repo", REPO, "--pr", "2585",
                    "--compare-file", str(Path(td) / "compare.json"),
                    "--out", str(out)])
            self.assertEqual(rc, 0)
            self.assertFalse(json.loads(out.read_text())["readable"])


def evaluate_step() -> dict:
    steps = yaml.safe_load(step_shell.workflow_source(WORKFLOW))["jobs"]["evaluate"]["steps"]
    return next(s for s in steps if s.get("name") == "Evaluate and merge")


class WiringTest(unittest.TestCase):
    """merge-gate.yml gathers the record, threads it, and posts the refusal
    on the pull request."""

    def setUp(self):
        self.step = evaluate_step()
        self.run_block = step_shell.step_shell(self.step)

    def test_the_record_is_gathered_from_the_compare_the_gate_already_read(self):
        gather = self.run_block.index("stacked_prs.py gather")
        # The DECISION's invocation, not `merge_gate.py precheck` (Stage 2 #19).
        invoke = self.run_block.index("python3 .bureau-pipeline/scripts/merge_gate.py \\\n")
        compare = self.run_block.index("> /tmp/compare.json")
        self.assertLess(compare, gather)
        self.assertLess(gather, invoke)
        call = self.run_block[gather:self.run_block.index("\n\n", gather)]
        for part in ('--repo "$REPO_FULL"', '--pr "$PR"',
                     "--compare-file /tmp/compare.json",
                     "--out /tmp/stack.json"):
            self.assertIn(part, call)

    def test_the_record_is_handed_to_the_gate(self):
        self.assertIn("--stack-file /tmp/stack.json", self.run_block)

    def test_the_optional_output_cannot_kill_the_step(self):
        line = next(ln for ln in self.run_block.splitlines()
                    if "'^stacked_on='" in ln)
        self.assertTrue(line.rstrip().endswith("|| true)"), line)

    def test_the_refusal_is_posted_once_through_gate_note(self):
        arm = self.run_block[self.run_block.index("'^stacked_on='"):
                             self.run_block.index('[ "$DECISION" = "merge" ] || exit 0')]
        self.assertIn("gate_note.py", arm)
        self.assertIn('--author "$QA_LOGIN"', arm)
        self.assertIn('--marker "$STACK_MARK"', arm)

    def test_the_login_is_still_derived_from_the_minted_token(self):
        self.assertEqual(self.step["env"]["QA_LOGIN"],
                         "${{ steps.qa.outputs.app-slug }}[bot]")


# --------------------------------------------------------------------------- #
# the scenario: the SHIPPED step, executed, against the incident             #
# --------------------------------------------------------------------------- #

GH_STUB = r'''#!/usr/bin/env python3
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
    # The gate's one read (Stage 2 #19): the requested fields, the author in
    # gh's own rendering of a bot (`app/<slug>`).
    login = fx.get("author", "agent-bureau-bot[bot]")
    bot = login.endswith("[bot]")
    record = dict({"body": "What's new: none", **fx["pr"]}, url="https://github.com/o/r/pull/1",
                  author={"is_bot": bot,
                          "login": "app/" + login[:-5] if bot else login})
    emit({f: record[f] for f in opt("--json").split(",") if f in record})
if args[:2] == ["pr", "view"]:
    field = (opt("--jq") or "").lstrip(".")
    value = fx["pr"][field]
    emit("true" if value is True else "false" if value is False else str(value))
if args[:2] == ["run", "list"]:
    emit([])
if args[:2] == ["pr", "merge"]:
    emit("merged")
if args[:2] == ["api", "graphql"]:
    # DRE-10779: the candidate listing — the open pull requests, each one
    # commit deep, and nothing closed.
    emit({"data": {"repository": {
        "pullRequest": {"headRefName": fx["pr"]["headRefName"]},
        "pullRequests": {
            "pageInfo": {"hasNextPage": False, "endCursor": None},
            "nodes": [{"number": p["number"], "state": "OPEN", "merged": False,
                       "headRefName": "agent/pr-%d" % p["number"],
                       "headRefOid": p["head_sha"],
                       "updatedAt": "2026-12-20T00:00:00Z",
                       "commits": {"totalCount": 1, "nodes": [
                           {"commit": {"oid": p["head_sha"]}}]}}
                      for p in fx["open_prs"]]}}}})
if args[0] == "api":
    if any("/contents/.github/bureau/conflict-paths.json" in a for a in args):
        # DRE-10897: the merge gate's drawing reader asks for the declaration
        # before each server-side merge; this repo declares none.
        sys.stderr.write("gh: Not Found (HTTP 404)\n")
        raise SystemExit(1)
    if opt("--jq") == ".default_branch":
        # DRE-8503: condition B reads the repository's default branch.
        emit("main")
    method = opt("--method") or "GET"
    path = [a for a in args[1:] if "/" in a and not a.startswith("-")][0]
    m = re.search(r"issues/(\d+)/comments", path)
    if method == "POST" and m:
        rows = threads[m.group(1)]
        row = {"id": 900 + len(rows), "user": {"login": os.environ["QA_LOGIN"]},
               "body": json.loads(sys.stdin.read())["body"]}
        rows.append(row)
        json.dump(threads, open(threads_file, "w"))
        emit(row)
    if method == "DELETE":
        emit({})
    if "pulls?state=open" in path:
        emit("\n".join(json.dumps(p) for p in fx["open_prs"]))
    if m:
        rows = threads[m.group(1)]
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
        emit("agent-bureau-bot[bot]" if opt("--jq") else {})
    emit({})
sys.stderr.write("unexpected gh call: %r\n" % (args,))
raise SystemExit(2)
'''


def run_shipped_step(threads, labels="") -> tuple:
    fixture = {
        "pr": {"headRefName": "agent/DRE-4070-capacity-ipad", "state": "OPEN",
               "mergeStateStatus": "CLEAN", "isDraft": False,
               "isCrossRepository": False,
               "headRefOid": HEAD_2585, "baseRefName": "main",
               "url": f"https://github.com/{REPO}/pull/2585"},
        "check_runs": green_checks(),
        "compare": COMPARE,
        "open_prs": OPEN_ALL,
    }
    body = re.sub(r"\$\{\{[^}]*\}\}", "", step_shell.step_shell(evaluate_step()))
    with tempfile.TemporaryDirectory() as raw:
        td = Path(raw)
        (td / "bin").mkdir()
        stub = td / "bin" / "gh"
        stub.write_text(GH_STUB)
        stub.chmod(0o755)  # nosec B103 — a test stub on PATH
        link_pipeline(td)
        (td / "fixture.json").write_text(json.dumps(fixture))
        (td / "threads.json").write_text(json.dumps(
            {str(n): rows for n, rows in threads.items()}))
        (td / "gh.log").write_text("")
        env = {
            **{k: v for k, v in os.environ.items() if k != "LINEAR_API_KEY"},
            "PATH": f"{td / 'bin'}{os.pathsep}{os.environ['PATH']}",
            "PR": "2585", "GH_TOKEN": "qa-token", "REPO_FULL": REPO,
            "WORKFLOW_TOKEN": "workflow-token", "QA_LOGIN": QA,
            "FIXTURE": str(td / "fixture.json"),
            "THREADS": str(td / "threads.json"),
            "GH_LOG": str(td / "gh.log"),
            "CARD_LABELS": labels,
        }
        proc = subprocess.run(  # nosec B603 B607 — fixed argv, our own body
            ["bash", "-e", "-c", body], cwd=td, capture_output=True,
            text=True, env=env)
        calls = [json.loads(ln)
                 for ln in (td / "gh.log").read_text().splitlines() if ln]
        final = json.loads((td / "threads.json").read_text())
    return proc, calls, final


class TheShippedStepHoldsTheIncidentTest(unittest.TestCase):
    """The seam the incident crossed: merge-gate.yml's own step, run for
    real, gathers the stack, never calls the merge command, and says why on
    #2585 — once."""

    @classmethod
    def setUpClass(cls):
        cls.proc, cls.calls, cls.threads = run_shipped_step({
            2582: [rejected(HEAD_2582)],
            2583: [rejected(HEAD_2583)],
            2585: [approved(HEAD_2585)],
        })

    def test_the_step_exits_clean(self):
        self.assertEqual(self.proc.returncode, 0,
                         f"{self.proc.stdout}\n{self.proc.stderr}")

    def test_the_merge_command_is_never_called(self):
        self.assertEqual([c for c in self.calls if c[:2] == ["pr", "merge"]],
                         [], self.proc.stdout)
        self.assertIn("decision=hold", self.proc.stdout)

    def test_the_refusal_is_on_the_pull_request(self):
        notes = [c["body"] for c in self.threads["2585"]
                 if "Merge gate: held" in c["body"]]
        self.assertEqual(len(notes), 1, self.threads["2585"])
        note = notes[0]
        self.assertTrue(
            note.startswith("⏸️ Merge gate: held for #2582, #2583 until approved"),
            note)
        self.assertEqual(note.count("REQUEST_CHANGES"), 2)
        for forbidden in ("QA Critic", "QA Verifier", "VERDICT:"):
            self.assertNotIn(forbidden, note)

    def test_nothing_is_written_on_the_rejected_pull_requests(self):
        self.assertEqual(len(self.threads["2582"]), 1)
        self.assertEqual(len(self.threads["2583"]), 1)


class TheShippedStepMergesAnApprovedStackTest(unittest.TestCase):

    def test_it_merges(self):
        proc, calls, threads = run_shipped_step({
            2582: [approved(HEAD_2582)],
            2583: [approved(HEAD_2583)],
            2585: [approved(HEAD_2585)],
        })
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(len([c for c in calls if c[:2] == ["pr", "merge"]]),
                         1, proc.stdout)
        self.assertEqual(len(threads["2585"]), 1)

    def test_it_waits_when_the_cards_labels_cannot_be_read(self):
        proc, calls, _ = run_shipped_step({
            2582: [approved(HEAD_2582)],
            2583: [approved(HEAD_2583)],
            2585: [approved(HEAD_2585)],
        }, labels="unreadable")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual([c for c in calls if c[:2] == ["pr", "merge"]], [], proc.stdout)
        self.assertIn("decision=wait", proc.stdout)
        self.assertIn("labels could not be read", proc.stdout)



# --------------------------------------------------------------------------- #
# a branch longer than the compare lists (DRE-10751)                          #
# --------------------------------------------------------------------------- #
#
# 2026-12-14 3:38 PM PT, DeltaSolv #304: a design batch bundling fourteen
# older pull requests, approved at head 35f9eed6, green and clean, 305
# commits. GitHub's compare lists at most 250, so the record read as
# truncated and the gate held on UNKNOWN — a hold that never clears by
# itself. Read by hand at 3:48 PM PT with one ancestor question per other
# open pull request (`compare/<that head>...<#304 head>`, `behind_by` 0),
# #304 carried four: #272 and #257 approved at their heads, #255 and #186
# approved at earlier heads than the ones they have now.

HEAD_304 = sha("35f9eed6")
HEAD_272 = sha("272a")
HEAD_257 = sha("257a")
HEAD_255 = sha("255a")
HEAD_186 = sha("186a")
HEAD_290 = sha("290a")  # open, and not on #304's branch
HEAD_301 = sha("301a")  # open, and not on #304's branch

LONG_OPEN = [
    {"number": 304, "head_sha": HEAD_304},
    {"number": 290, "head_sha": HEAD_290},
    {"number": 301, "head_sha": HEAD_301},
    {"number": 272, "head_sha": HEAD_272},
    {"number": 257, "head_sha": HEAD_257},
    {"number": 255, "head_sha": HEAD_255},
    {"number": 186, "head_sha": HEAD_186},
]
DELTASOLV_CARRIED = (272, 257, 255, 186)

# What GitHub answered: 305 commits on the branch, 250 of them listed.
LONG_COMPARE = {
    "status": "ahead",
    "behind_by": 0,
    "total_commits": 305,
    "base_commit": {"sha": sha("ba5e304")},
    "commits": [{"sha": sha(f"d{i:03d}")} for i in range(250)],
    "files": COMPARE["files"],
}


def long_record(carried=(), comments=None, failed=None, head=HEAD_304,
                checked=None, open_prs=LONG_OPEN) -> dict:
    """The record the gatherer writes for #304 once the longer check ran:
    one ancestor read per other open pull request."""
    if checked is None:
        checked = {str(p["number"]): p["number"] in carried
                   for p in open_prs if p["number"] != 304}
    record = stack_record(open_prs=open_prs, comments=comments)
    record["ancestry"] = {"head_sha": head, "reads": len(checked),
                          "checked": checked, "failed": failed}
    return record


def long_gate(record, comments=None, **kw):
    """`decide()` for #304 at 3:38 PM PT: CI green, its own APPROVE bound to
    its own head, and a commit record GitHub truncated."""
    return gate(record=record, commits=stacked_prs.branch_commits(LONG_COMPARE),
                comments=comments if comments is not None else [approved(HEAD_304)],
                head_sha=HEAD_304, pr_number=304, **kw)


class ALongBranchIsAnsweredByAncestryTest(unittest.TestCase):
    """Criteria 1 and 2: past 250 commits the gate decides the same question
    another way, and the rule itself does not change."""

    def test_the_compare_record_is_truncated(self):
        """The premise: the commit list proves nothing on its own."""
        self.assertIsNone(stacked_prs.branch_commits(LONG_COMPARE))

    def test_without_the_longer_check_it_still_holds_unknown(self):
        decision = long_gate(stack_record(open_prs=LONG_OPEN))
        self.assertEqual(decision.action, "hold")
        self.assertTrue(decision.reason.startswith("UNKNOWN"), decision.reason)

    def test_a_long_branch_that_carries_no_open_pull_request_merges(self):
        decision = long_gate(long_record())
        self.assertEqual(decision.action, "merge", decision.reason)
        self.assertEqual(decision.stacked_on, [])

    def test_a_carried_pull_request_with_no_approve_at_its_head_holds(self):
        decision = long_gate(long_record(
            carried=(272,), comments={272: [rejected(HEAD_272)]}))
        self.assertEqual(decision.action, "hold", decision.reason)
        self.assertEqual(decision.stacked_on, [272])
        self.assertIn("#272", decision.reason)
        self.assertIn("asked for changes", decision.reason)

    def test_the_deltasolv_branch_holds_for_the_two_approved_at_an_older_head(self):
        decision = long_gate(long_record(carried=DELTASOLV_CARRIED, comments={
            272: [approved(HEAD_272)],
            257: [approved(HEAD_257)],
            255: [approved(sha("255bead"))],
            186: [approved(sha("186bead"))],
        }))
        self.assertEqual(decision.action, "hold", decision.reason)
        self.assertEqual(decision.stacked_on, [186, 255])
        self.assertIn("older commit", decision.reason)
        for cleared in ("#272", "#257", "#290", "#301"):
            self.assertNotIn(cleared, decision.reason)

    def test_every_carried_pull_request_approved_at_its_head_merges(self):
        decision = long_gate(long_record(carried=DELTASOLV_CARRIED, comments={
            n: [approved(dict((p["number"], p["head_sha"])
                              for p in LONG_OPEN)[n])]
            for n in DELTASOLV_CARRIED
        }))
        self.assertEqual(decision.action, "merge", decision.reason)

    def test_a_carried_pull_request_whose_thread_was_never_read_holds(self):
        decision = long_gate(long_record(carried=(272,)))
        self.assertEqual(decision.action, "hold")
        self.assertEqual(decision.stacked_on, [272])
        self.assertIn("UNKNOWN", decision.reason)


class TheLongerCheckFailsClosedTest(unittest.TestCase):
    """Criterion 3: a read that fails during the longer check holds, as
    today — and so does any record the longer check cannot vouch for."""

    def test_a_failed_ancestor_read_holds(self):
        record = long_record(failed="#255: HTTP 502")
        record["ancestry"]["reads"] = 4
        decision = long_gate(record)
        self.assertEqual(decision.action, "hold")
        self.assertTrue(decision.reason.startswith("UNKNOWN"), decision.reason)
        # The read count and the failing read go in the note, never the
        # reason: the reason is the hold note's marker, one per head.
        notes = [n for n in decision.notes if "4 reads" in n]
        self.assertEqual(len(notes), 1, decision.notes)
        self.assertIn("HTTP 502", notes[0])

    def test_a_failed_read_holds_with_the_same_reason_on_every_wake(self):
        """Two wakes on one head, a different count of other open pull
        requests and a different failing read: one reason, so one hold
        note (DRE-2810's one note per head and reason)."""
        first = long_record(failed="#255: HTTP 502")
        first["ancestry"]["reads"] = 4
        second = long_record(failed="#301: HTTP 403 rate limit")
        second["ancestry"]["reads"] = 2
        self.assertEqual(long_gate(first).reason, long_gate(second).reason)

    def test_an_open_pull_request_the_longer_check_never_asked_about_holds(self):
        checked = {"290": False, "301": False, "272": False, "257": False,
                   "255": False}  # #186 is missing
        decision = long_gate(long_record(checked=checked))
        self.assertEqual(decision.action, "hold")
        self.assertIn("UNKNOWN", decision.reason)
        self.assertNotIn("reads", decision.reason)
        notes = [n for n in decision.notes if "#186" in n]
        self.assertEqual(len(notes), 1, decision.notes)

    def test_an_ancestry_read_for_another_head_holds(self):
        decision = long_gate(long_record(head=sha("01d304")))
        self.assertEqual(decision.action, "hold")
        self.assertIn("UNKNOWN", decision.reason)

    def test_a_shapeless_ancestry_record_is_unreadable(self):
        for bad in ([], {"head_sha": HEAD_304}, dict(
                long_record()["ancestry"], checked={"290": "yes"}), dict(
                long_record()["ancestry"], reads=True)):
            with self.subTest(bad=bad):
                record = long_record()
                record["ancestry"] = bad
                self.assertFalse(stacked_prs.read_stack(record).readable)
                self.assertEqual(long_gate(record).action, "hold")


class TheNoteCountsTheReadsTest(unittest.TestCase):
    """Criterion 4: the gate says what the longer check cost."""

    def test_a_merge_notes_the_reads(self):
        decision = long_gate(long_record())
        notes = [n for n in decision.notes if "6 reads" in n]
        self.assertEqual(len(notes), 1, decision.notes)

    def test_a_hold_says_the_reads_once_in_a_note(self):
        """The cost is said once, in the note, on a hold as on a merge."""
        decision = long_gate(long_record(
            carried=(272,), comments={272: [rejected(HEAD_272)]}))
        self.assertEqual(decision.action, "hold", decision.reason)
        self.assertNotIn("reads", decision.reason)
        notes = [n for n in decision.notes if "6 reads" in n]
        self.assertEqual(len(notes), 1, decision.notes)

    def test_an_ancestry_read_for_another_head_notes_nothing(self):
        """Answers for another head say nothing about this one."""
        decision = long_gate(long_record(head=sha("01d304")))
        self.assertFalse([n for n in decision.notes if "reads" in n],
                         decision.notes)

    def test_a_short_branch_notes_nothing_about_reads(self):
        decision = gate(ALL_APPROVED)
        self.assertFalse([n for n in decision.notes if "reads" in n],
                         decision.notes)

    def test_the_cli_prints_the_note(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            files = {
                "check-runs": {"check_runs": green_checks()},
                "comments": [[approved(HEAD_304)]],
                "workflow-runs": {"workflow_runs": []},
                "compare": LONG_COMPARE,
                "stack": long_record(),
            }
            argv = [sys.executable, str(SCRIPT), "--head-sha", HEAD_304,
                    "--qa-login", QA, "--pr-number", "304"]
            for name, payload in files.items():
                (td / f"{name}.json").write_text(json.dumps(payload))
                argv += [f"--{name}-file", str(td / f"{name}.json")]
            proc = subprocess.run(argv, capture_output=True, text=True)
        self.assertIn("decision=merge", proc.stdout, proc.stderr)
        self.assertIn("6 reads", proc.stdout)


def gh_ancestry(open_lines=LONG_OPEN, carried_heads=(), threads=None,
                fail=(), answer=None):
    """`stacked_prs._gh` for a long branch: the listing, one ancestor read
    per other open pull request (`compare/<its head>...<head>`, answering
    `behind_by`), and the threads."""
    calls = []

    def fake(args):
        calls.append(list(args))
        path = next(a for a in args[1:] if not a.startswith("-"))
        if any(f in path for f in fail):
            return None, "HTTP 502"
        if path == "graphql":
            return listing_answer(open_lines), None
        if path.endswith("?per_page=1&page=1"):
            # DRE-10779: the range's oldest commit, paged — the cutoff.
            return "2026-12-08T18:59:35Z\n", None
        m = re.search(r"compare/([0-9a-f]{40})\.\.\.([0-9a-f]{40})$", path)
        if m:
            if answer is not None:
                return answer, None
            return ("0" if m.group(1) in carried_heads else "17"), None
        m = re.search(r"issues/(\d+)/comments", path)
        if m:
            return json.dumps([(threads or {}).get(int(m.group(1)), [])]), None
        return None, f"unexpected call {args}"

    return fake, calls


class TheGathererAsksAncestryOnALongBranchTest(unittest.TestCase):
    """The gatherer's half: one ancestor read per other open pull request,
    only when the compare record is truncated, never raising."""

    def gather(self, fake, compare=LONG_COMPARE, head_sha=HEAD_304):
        with mock.patch.object(stacked_prs, "_gh", fake):
            return stacked_prs.gather_stack(REPO, 304, compare,
                                            head_sha=head_sha)

    def ancestor_reads(self, calls):
        """`compare/<its head>...<head>` — not DRE-10779's cutoff read."""
        return [c for c in calls if any("/compare/" in a and "page=" not in a
                                        for a in c)]

    def test_one_ancestor_read_per_other_open_pull_request(self):
        fake, calls = gh_ancestry()
        self.gather(fake)
        reads = self.ancestor_reads(calls)
        self.assertEqual(len(reads), 6, calls)
        asked = sorted(a for c in reads for a in c if "/compare/" in a)
        self.assertEqual(asked, sorted(
            f"repos/{REPO}/compare/{p['head_sha']}...{HEAD_304}"
            for p in LONG_OPEN if p["number"] != 304))

    def test_a_branch_carrying_nothing_merges(self):
        fake, calls = gh_ancestry()
        record = self.gather(fake)
        self.assertEqual(record["ancestry"]["reads"], 6)
        self.assertEqual(long_gate(record).action, "merge")
        # Nothing is carried, so no thread is read.
        self.assertFalse([c for c in calls if any("issues/" in a for a in c)])

    def test_the_deltasolv_branch_reads_the_carried_threads_and_holds(self):
        fake, calls = gh_ancestry(
            carried_heads=(HEAD_272, HEAD_257, HEAD_255, HEAD_186),
            threads={272: [approved(HEAD_272)], 257: [approved(HEAD_257)],
                     255: [approved(sha("255bead"))],
                     186: [approved(sha("186bead"))]})
        record = self.gather(fake)
        self.assertEqual(sorted(record["comments"]),
                         sorted(str(n) for n in DELTASOLV_CARRIED))
        decision = long_gate(record)
        self.assertEqual(decision.action, "hold")
        self.assertEqual(decision.stacked_on, [186, 255])

    def test_a_failed_ancestor_read_is_recorded_and_holds(self):
        fake, _ = gh_ancestry(fail=(f"compare/{HEAD_255}",))
        record = self.gather(fake)
        self.assertIn("HTTP 502", record["ancestry"]["failed"])
        decision = long_gate(record)
        self.assertEqual(decision.action, "hold")
        self.assertTrue(decision.reason.startswith("UNKNOWN"))

    def test_an_unreadable_ancestor_answer_is_a_failed_read(self):
        for answer in ("null", "", "<html>", "true", "-1"):
            with self.subTest(answer=answer):
                fake, _ = gh_ancestry(answer=answer)
                record = self.gather(fake)
                self.assertTrue(record["ancestry"]["failed"])
                self.assertEqual(long_gate(record).action, "hold")

    def test_a_failed_read_with_no_detail_is_recorded_and_holds(self):
        """`_gh` answers `(None, "")` when `gh` exits non-zero having
        written nothing (killed by a signal, out of memory): still a failed
        read written into the record, never a crash of the gate's step."""
        for empty in ("", None):
            with self.subTest(detail=empty):
                with mock.patch.object(stacked_prs, "_gh",
                                       lambda args, e=empty: (None, e)):
                    ancestry = stacked_prs.check_ancestry(
                        REPO, 304, [(304, HEAD_304), (272, HEAD_272)],
                        HEAD_304)
                self.assertIn("#272", ancestry["failed"])
        fake, _ = gh_ancestry()

        def silent(args):
            if any("/compare/" in a for a in args):
                return None, ""
            return fake(args)
        record = self.gather(silent)
        self.assertIn("#", record["ancestry"]["failed"])
        decision = long_gate(record)
        self.assertEqual(decision.action, "hold")
        self.assertTrue(decision.reason.startswith("UNKNOWN"))

    def test_the_cli_survives_a_failed_read_with_no_detail(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "stack.json"
            (Path(td) / "compare.json").write_text(json.dumps(LONG_COMPARE))
            fake, _ = gh_ancestry()

            def silent(args):
                if any("/compare/" in a for a in args):
                    return None, ""
                return fake(args)
            with mock.patch.object(stacked_prs, "_gh", silent), \
                    redirect_stdout(io.StringIO()):
                rc = stacked_prs.main([
                    "gather", "--repo", REPO, "--pr", "304",
                    "--head-sha", HEAD_304,
                    "--compare-file", str(Path(td) / "compare.json"),
                    "--out", str(out)])
            self.assertEqual(rc, 0)
            self.assertTrue(json.loads(out.read_text())["ancestry"]["failed"])

    def test_a_complete_compare_record_asks_no_ancestry(self):
        fake, calls = gh_answers(OPEN_ALL[2:] + [
            {"number": 2600, "head_sha": sha("dead")}])
        with mock.patch.object(stacked_prs, "_gh", fake):
            record = stacked_prs.gather_stack(REPO, 2585, COMPARE,
                                              head_sha=HEAD_2585)
        self.assertEqual(len(calls), 1, calls)
        self.assertNotIn("ancestry", record)

    def test_a_blipped_compare_record_asks_no_ancestry(self):
        fake, calls = gh_ancestry()
        record = self.gather(fake, compare={})
        self.assertEqual(len(calls), 1, calls)
        self.assertEqual(long_gate(record).action, "hold")

    def test_no_head_sha_asks_no_ancestry(self):
        fake, calls = gh_ancestry()
        record = self.gather(fake, head_sha=None)
        self.assertEqual(len(calls), 1, calls)
        self.assertEqual(long_gate(record).action, "hold")

    def test_the_cli_takes_the_head_and_says_what_the_check_cost(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "stack.json"
            (Path(td) / "compare.json").write_text(json.dumps(LONG_COMPARE))
            fake, _ = gh_ancestry()
            buf = io.StringIO()
            with mock.patch.object(stacked_prs, "_gh", fake), \
                    redirect_stdout(buf):
                rc = stacked_prs.main([
                    "gather", "--repo", REPO, "--pr", "304",
                    "--head-sha", HEAD_304,
                    "--compare-file", str(Path(td) / "compare.json"),
                    "--out", str(out)])
            self.assertEqual(rc, 0)
            self.assertEqual(json.loads(out.read_text())["ancestry"]["reads"], 6)
            self.assertIn("6 reads", buf.getvalue())


class OneOwnNumberRuleTest(unittest.TestCase):
    """The gatherer and the gate read the pull request's own number by one
    shared rule, `stacked_prs.own_number`."""

    def test_the_rule(self):
        self.assertEqual(stacked_prs.own_number("304"), 304)
        self.assertIsNone(stacked_prs.own_number("not-a-number"))
        self.assertIsNone(stacked_prs.own_number(None))

    def test_stacked_on_reads_it(self):
        with mock.patch.object(stacked_prs, "own_number",
                               return_value=1) as own:
            carried = stacked_prs.stacked_on(
                [(1, HEAD_272), (2, HEAD_257)], 304, {HEAD_272, HEAD_257})
        own.assert_called_with(304)
        self.assertEqual(carried, [(2, HEAD_257)])


class TheLongerCheckIsWiredTest(unittest.TestCase):

    def test_the_gatherer_is_handed_the_head(self):
        run_block = step_shell.step_shell(evaluate_step())
        lines = run_block[run_block.index("stacked_prs.py gather"):].splitlines()
        # The gather command alone: its lines up to the first that does not
        # continue, so the gate's own `--head-sha` further on cannot count.
        call = []
        for line in lines:
            call.append(line)
            if not line.rstrip().endswith("\\"):
                break
        self.assertIn('--head-sha "$SHA"', "\n".join(call))


if __name__ == "__main__":
    unittest.main()
