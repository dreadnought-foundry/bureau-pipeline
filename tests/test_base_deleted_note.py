"""A pull request GitHub closed because its base branch was deleted gets one
note on its card (DRE-10781).

When a pull request's base branch is deleted through the API, GitHub closes
the pull request without merging it. On 2026-12-14 DeltaSolv #331 merged at
4:42:56 PM PT, its branch was deleted two seconds later while it was still
#348's base, and GitHub closed #348 at 4:42:58 PM PT carrying its review, two
fix commits and an open card. Nothing in the pipeline said so.

Where the note is posted from. The card asked for a job on the closed pull
request's own `pull_request: closed` event. GitHub starts no workflow run for
a close caused by a deleted base: bureau-pipeline #649 was closed that way on
2026-10-02 at 17:14:33Z, and no run on its head branch started between
17:08:31Z and 17:17:48Z. So the CEO's signed answer of 2026-12-21 moved the
trigger: "post the note from the merge that deletes the base branch". The
`base-deleted-note` job runs on the MERGE of the pull request whose head is
the deleted base, lists the pull requests that were based on that branch and
closed unmerged since the merge, and decides each one off its timeline.

Two layers: `scripts/base_deleted_note.py` against an in-process GitHub and
Linear (every case the card names), and the job's shape in
`.github/workflows/linear-sync.yml`.

Run: python3 -m pytest tests/test_base_deleted_note.py -v
"""

from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import unquote

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import base_deleted_note as bdn  # noqa: E402

LINEAR_SYNC = ROOT / ".github" / "workflows" / "linear-sync.yml"

REPO = "dreadnought-foundry/example"
OWNER = "dreadnought-foundry"
QA = "agent-bureau-qa-bot"

#: #331, the pull request whose head was #348's base.
PARENT = 331
PARENT_HEAD = "agent/DRE-10500-parent-work"
PARENT_MERGED_AT = "2026-12-15T00:42:56Z"  # 4:42:56 PM PT on 2026-12-14

#: #348, closed because its base was deleted.
CHILD = 348
CHILD_HEAD = "agent/DRE-10501-child-work"
CHILD_CARD = "DRE-10501"
CHILD_OID = "ba0d0e0d" + "1" * 32
CLOSED_AT = "2026-12-15T00:42:58Z"  # 4:42:58 PM PT on 2026-12-14

#: The epic's PROOF card reads #854: closed by agent-bureau-bot, no deleted base.
PROOF_PR = 854
PROOF_LINE = (
    "base-deleted: #854 was closed by agent-bureau-bot on 2026-10-09 and not "
    "because its base was deleted — no note"
)


def deleted(at, login=QA, base=PARENT_HEAD):
    return {"__typename": "BaseRefDeletedEvent", "createdAt": at,
            "baseRefName": base, "actor": {"login": login} if login else None}


def closed(at, login=QA):
    return {"__typename": "ClosedEvent", "createdAt": at,
            "actor": {"login": login} if login else None}


class World:
    """GitHub and Linear as the script meets them: the gh CLI's argv in,
    (exit code, stdout, stderr) out, every call recorded."""

    def __init__(self, *, count_fails=False, timeline_fails=False):
        # number -> the pull request's fields
        self.prs: dict[int, dict] = {}
        self.card_comments: dict[str, list[str]] = {}
        self.calls: list[list[str]] = []
        self.linear_calls: list[list[str]] = []
        self.sleeps: list[float] = []
        self.count_fails = count_fails
        self.timeline_fails = timeline_fails
        #: number -> how many more listings show it open before it closes.
        self.closes_after: dict[int, int] = {}

    def add(self, number, *, head, base, state="closed", merged_at=None,
            closed_at=None, oid=None, timeline=()):
        self.prs[number] = {
            "number": number, "head": head, "base": base, "state": state,
            "merged_at": merged_at, "closed_at": closed_at,
            "oid": oid or (f"{number:08d}" + "0" * 32),
            "timeline": list(timeline)}

    def parent(self):
        self.add(PARENT, head=PARENT_HEAD, base="main",
                 merged_at=PARENT_MERGED_AT, closed_at=PARENT_MERGED_AT,
                 timeline=[closed(PARENT_MERGED_AT)])

    def child_348(self):
        self.add(CHILD, head=CHILD_HEAD, base=PARENT_HEAD, closed_at=CLOSED_AT,
                 oid=CHILD_OID,
                 timeline=[deleted(CLOSED_AT), closed(CLOSED_AT)])

    # -- the gh CLI --------------------------------------------------------
    def _rest(self, pr):
        return {"number": pr["number"], "state": pr["state"],
                "merged_at": pr["merged_at"], "closed_at": pr["closed_at"],
                "head": {"ref": pr["head"], "sha": pr["oid"]},
                "base": {"ref": pr["base"]}}

    def gh(self, args, stdin=None):
        self.calls.append(list(args))
        for flag in ("--method", "-X"):
            if flag in args:
                raise AssertionError(f"a write reached GitHub: {args}")
        if args[:2] == ["api", "graphql"]:
            fields = dict(a.split("=", 1) for a in args if "=" in a and not a.startswith("query="))
            assert fields.get("owner") == OWNER and fields.get("name") == "example", args
            if self.timeline_fails:
                return 1, "", "gh: Server Error (HTTP 502)"
            pr = self.prs.get(int(fields["number"]))
            if pr is None:
                return 0, json.dumps({"data": {"repository": {"pullRequest": None}}}), ""
            node = {"number": pr["number"], "merged": bool(pr["merged_at"]),
                    "state": "MERGED" if pr["merged_at"] else pr["state"].upper(),
                    "headRefName": pr["head"], "headRefOid": pr["oid"],
                    "baseRefName": pr["base"],
                    "timelineItems": {"nodes": pr["timeline"]}}
            return 0, json.dumps({"data": {"repository": {"pullRequest": node}}}), ""
        path = next(a for a in args if a.startswith("repos/"))
        if "/pulls?" in path:
            assert "--paginate" in args and "--slurp" in args, args
            query = dict(p.split("=", 1) for p in path.split("?", 1)[1].split("&"))
            if "base" in query:
                assert query["state"] == "all", path
                base = unquote(query["base"])
                for n, left in list(self.closes_after.items()):
                    if left <= 0:
                        continue
                    self.closes_after[n] = left - 1
                    if self.closes_after[n] == 0:
                        self.prs[n]["state"] = "closed"
                page = [self._rest(pr) for _, pr in sorted(self.prs.items())
                        if pr["base"] == base]
                return 0, json.dumps([page]), ""
            assert query["state"] == "closed", path
            owner, _, head = unquote(query["head"]).partition(":")
            assert owner == OWNER, path
            page = [self._rest(pr) for _, pr in sorted(self.prs.items())
                    if pr["head"] == head and pr["state"] == "closed"]
            return 0, json.dumps([page]), ""
        m = re.fullmatch(rf"repos/{REPO}/pulls/(\d+)", path)
        if m:
            pr = self.prs.get(int(m.group(1)))
            if pr is None:
                return 1, "", "gh: Not Found (HTTP 404)"
            return 0, json.dumps(self._rest(pr)), ""
        raise AssertionError(f"unexpected gh call: {args}")

    # -- linear_ops.py -----------------------------------------------------
    def linear(self, args):
        self.linear_calls.append(list(args))
        if args[0] == "count-comments":
            if self.count_fails:
                return 1, "", "LinearError: 503 Service Unavailable"
            card, needle = args[1], args[2]
            return 0, f"{sum(needle in c for c in self.card_comments.get(card, []))}\n", ""
        if args[0] == "comment":
            self.card_comments.setdefault(args[1], []).append(args[2])
            return 0, "", ""
        raise AssertionError(f"unexpected linear call: {args}")

    def writes(self):
        return [c for c in self.linear_calls if c[0] == "comment"]

    # -- running it --------------------------------------------------------
    def note(self, merged=PARENT):
        out: list[str] = []
        bdn.note(REPO, merged, gh=self.gh, linear=self.linear,
                 sleep=self.sleeps.append, wait_seconds=7.0, log=out.append)
        return out

    def read(self, number):
        out: list[str] = []
        code = bdn.read(REPO, number, gh=self.gh, log=out.append)
        return code, out


def strict_linear(args):
    raise AssertionError(f"read reached Linear: {args}")


# ── #348 replayed ───────────────────────────────────────────────────────────


class The348Close(unittest.TestCase):
    def setUp(self):
        self.world = World()
        self.world.parent()
        self.world.child_348()
        self.out = self.world.note()
        self.comments = self.world.card_comments.get(CHILD_CARD, [])

    def test_exactly_one_comment_on_the_card_the_head_branch_names(self):
        self.assertEqual(len(self.world.writes()), 1, self.world.linear_calls)
        self.assertEqual(len(self.comments), 1)
        self.assertEqual(list(self.world.card_comments), [CHILD_CARD])

    def test_it_opens_with_the_marker(self):
        self.assertTrue(self.comments[0].startswith(f"{bdn.MARKER} #{CHILD} "),
                        self.comments[0])
        self.assertEqual(bdn.MARKER, "📭 base-deleted:")

    def test_it_names_the_deleted_branch_who_deleted_it_and_the_merged_pr(self):
        body = self.comments[0]
        self.assertIn(f"`{PARENT_HEAD}`", body)
        self.assertIn(f"deleted by {QA}", body)
        self.assertIn(f"#{PARENT}, which merged", body)

    def test_it_names_the_close_time_in_pacific_time(self):
        self.assertIn("4:42:58 PM PT on 2026-12-14", self.comments[0])

    def test_it_says_the_commits_did_not_reach_the_base(self):
        self.assertIn(f"#{CHILD}'s commits did not reach `{PARENT_HEAD}`",
                      self.comments[0])

    def test_it_recommends_a_branch_cut_from_the_final_head(self):
        self.assertIn(
            "Recommendation: to keep this work, build this card next from a "
            "branch cut from `ba0d0e0d`, this pull request's final head.",
            self.comments[0])

    def test_its_why_says_nothing_cuts_that_branch(self):
        body = self.comments[0]
        self.assertIn("nothing in the pipeline cuts that branch", body)
        self.assertIn("counts as no work for its card", body)
        self.assertIn("starts from the base without these commits", body)

    def test_its_why_says_the_merge_gate_does_not_hold_the_new_branch(self):
        body = self.comments[0]
        self.assertIn("DRE-10779", body)
        self.assertIn("unless the critic rejected that final head itself", body)

    def test_no_sentence_says_the_work_is_filed_again(self):
        body = self.comments[0].lower()
        for phrase in ("filed again", "re-filed", "refiled", "re-file", "refile",
                       "will be rebuilt", "is rebuilt"):
            self.assertNotIn(phrase, body)

    def test_it_carries_no_verdict_marker(self):
        for marker in ("VERDICT:", "QA Critic", "QA Verifier"):
            self.assertNotIn(marker, self.comments[0])

    def test_the_marker_was_counted_before_the_post(self):
        kinds = [c[0] for c in self.world.linear_calls]
        self.assertEqual(kinds, ["count-comments", "comment"])
        self.assertEqual(self.world.linear_calls[0][2], bdn.note_marker(CHILD, REPO))

    def test_the_log_carries_the_note_and_what_it_did(self):
        text = "\n".join(self.out)
        self.assertIn(self.comments[0], text)
        self.assertIn(f"commented on {CHILD_CARD}", text)

    def test_no_wait_when_nothing_based_on_the_branch_is_open(self):
        self.assertEqual(self.world.sleeps, [])


class ASecondRun(unittest.TestCase):
    def test_a_second_run_posts_nothing(self):
        world = World()
        world.parent()
        world.child_348()
        world.note()
        out = world.note()
        self.assertEqual(len(world.card_comments[CHILD_CARD]), 1)
        self.assertEqual(len(world.writes()), 1)
        self.assertIn(f"{CHILD_CARD} already carries it", "\n".join(out))

    def test_a_marker_read_that_fails_posts_anyway_and_says_why(self):
        world = World(count_fails=True)
        world.parent()
        world.child_348()
        out = "\n".join(world.note())
        self.assertEqual(len(world.card_comments[CHILD_CARD]), 1)
        self.assertIn("could not be counted", out)
        self.assertIn("503 Service Unavailable", out)


# ── no deleted base ─────────────────────────────────────────────────────────


class NoDeletedBase(unittest.TestCase):
    def world(self, closed_at, login="agent-bureau-bot"):
        world = World()
        world.parent()
        world.add(PROOF_PR, head="agent/DRE-7000-proof-work", base=PARENT_HEAD,
                  closed_at=closed_at, timeline=[closed(closed_at, login)])
        return world

    def test_the_proof_card_s_line_exactly(self):
        world = World()
        world.add(PROOF_PR, head="agent/DRE-7000-proof-work", base="main",
                  closed_at="2026-10-09T20:53:51Z",
                  timeline=[closed("2026-10-09T20:53:51Z", "agent-bureau-bot")])
        self.assertEqual(world.read(PROOF_PR), (0, [PROOF_LINE]))

    def test_note_prints_it_and_comments_nothing(self):
        # Closed after the parent's merge, so the merge's run reads it.
        world = World()
        world.parent()
        at = "2026-12-15T01:00:00Z"
        world.add(PROOF_PR, head="agent/DRE-7000-proof-work", base=PARENT_HEAD,
                  closed_at=at, timeline=[closed(at, "agent-bureau-bot")])
        out = world.note()
        self.assertEqual(world.writes(), [])
        self.assertIn(
            "base-deleted: #854 was closed by agent-bureau-bot on 2026-12-14 and "
            "not because its base was deleted — no note", out)

    def test_the_date_is_the_pacific_date(self):
        world = self.world("2026-10-10T03:30:00Z")
        code, out = world.read(PROOF_PR)
        self.assertEqual(out, [
            "base-deleted: #854 was closed by agent-bureau-bot on 2026-10-09 and "
            "not because its base was deleted — no note"])

    def test_a_close_with_no_actor_is_closed_by_unknown(self):
        world = self.world("2026-10-09T20:53:51Z", login=None)
        _, out = world.read(PROOF_PR)
        self.assertEqual(out, [
            "base-deleted: #854 was closed by unknown on 2026-10-09 and not "
            "because its base was deleted — no note"])

    def test_the_closer_is_quoted_exactly_and_never_called_a_person(self):
        world = self.world("2026-10-09T20:53:51Z", login="dependabot[bot]")
        _, out = world.read(PROOF_PR)
        self.assertIn("closed by dependabot[bot] on", out[0])
        self.assertNotIn("person", out[0])

    def test_the_newest_close_is_the_one_named(self):
        world = World()
        world.add(PROOF_PR, head="agent/DRE-7000-proof-work", base="main",
                  closed_at="2026-10-11T18:00:00Z",
                  timeline=[closed("2026-10-01T18:00:00Z", "someone"),
                            closed("2026-10-11T18:00:00Z", "agent-bureau-bot")])
        _, out = world.read(PROOF_PR)
        self.assertIn("closed by agent-bureau-bot on 2026-10-11", out[0])

    def test_a_deletion_long_before_the_close_is_not_the_cause(self):
        world = World()
        world.add(PROOF_PR, head="agent/DRE-7000-proof-work", base="main",
                  closed_at="2026-10-09T20:53:51Z",
                  timeline=[deleted("2026-10-08T20:53:51Z"),
                            closed("2026-10-09T20:53:51Z", "agent-bureau-bot")])
        _, out = world.read(PROOF_PR)
        self.assertEqual(out, [PROOF_LINE])

    def test_a_deletion_after_the_close_is_not_the_cause(self):
        world = World()
        world.add(PROOF_PR, head="agent/DRE-7000-proof-work", base="main",
                  closed_at="2026-10-09T20:53:51Z",
                  timeline=[closed("2026-10-09T20:53:51Z", "agent-bureau-bot"),
                            deleted("2026-10-09T21:00:00Z")])
        _, out = world.read(PROOF_PR)
        self.assertEqual(out, [PROOF_LINE])

    def test_the_line_is_printed_whatever_the_head_branch(self):
        world = World()
        world.add(PROOF_PR, head="feature/no-card", base="main",
                  closed_at="2026-10-09T20:53:51Z",
                  timeline=[closed("2026-10-09T20:53:51Z", "agent-bureau-bot")])
        self.assertEqual(world.read(PROOF_PR), (0, [PROOF_LINE]))


# ── a deleted base, no card ─────────────────────────────────────────────────


class NoCard(unittest.TestCase):
    def setUp(self):
        self.world = World()
        self.world.parent()
        self.world.add(CHILD, head="feature/hand-named", base=PARENT_HEAD,
                       closed_at=CLOSED_AT,
                       timeline=[deleted(CLOSED_AT), closed(CLOSED_AT)])
        self.line = (
            f"base-deleted: #{CHILD} was closed because its base {PARENT_HEAD} "
            f"was deleted, and its head branch feature/hand-named names no card "
            f"— no note")

    def test_no_comment_and_the_line_names_the_base(self):
        out = self.world.note()
        self.assertEqual(self.world.linear_calls, [])
        self.assertIn(self.line, out)

    def test_a_card_id_not_anchored_as_an_own_branch_names_no_card(self):
        self.world.prs[CHILD]["head"] = "ops/DRE-10501-by-hand"
        out = self.world.note()
        self.assertEqual(self.world.writes(), [])
        self.assertTrue(any("ops/DRE-10501-by-hand names no card" in o for o in out))

    def test_read_prints_the_same_line(self):
        self.assertEqual(self.world.read(CHILD), (0, [self.line]))


# ── read writes nothing and agrees with note ────────────────────────────────


class ReadAgreesWithNote(unittest.TestCase):
    def cases(self):
        w348 = World()
        w348.parent()
        w348.child_348()
        w854 = World()
        w854.parent()
        w854.add(PROOF_PR, head="agent/DRE-7000-proof-work", base=PARENT_HEAD,
                 closed_at="2026-12-15T03:30:00Z",
                 timeline=[closed("2026-12-15T03:30:00Z", None)])
        wnocard = World()
        wnocard.parent()
        wnocard.add(CHILD, head="feature/hand-named", base=PARENT_HEAD,
                    closed_at=CLOSED_AT,
                    timeline=[deleted(CLOSED_AT), closed(CLOSED_AT)])
        return [(w348, CHILD), (w854, PROOF_PR), (wnocard, CHILD)]

    def test_read_prints_the_decision_note_prints(self):
        for world, number in self.cases():
            with self.subTest(number=number):
                with mock.patch.object(bdn, "linear_cli", return_value=strict_linear):
                    code, said = world.read(number)
                self.assertEqual(code, 0)
                self.assertEqual(len(said), 1)
                out = world.note()
                self.assertIn(said[0], out)

    def test_read_makes_no_write_call(self):
        for world, number in self.cases():
            with self.subTest(number=number):
                world.read(number)
                self.assertEqual(world.linear_calls, [])
                self.assertEqual(world.card_comments, {})
                # World.gh raises on any --method; every call was a read.
                self.assertTrue(world.calls)

    def test_read_of_348_prints_the_note_it_would_post(self):
        world = World()
        world.parent()
        world.child_348()
        code, said = world.read(CHILD)
        self.assertEqual(code, 0)
        self.assertTrue(said[0].startswith(bdn.note_marker(CHILD, REPO)))
        self.assertIn("branch cut from `ba0d0e0d`", said[0])

    def test_read_that_cannot_reach_github_says_so_and_exits_1(self):
        world = World(timeline_fails=True)
        world.child_348()
        code, said = world.read(CHILD)
        self.assertEqual(code, 1)
        self.assertIn("could not be read", said[0])
        self.assertEqual(world.linear_calls, [])

    def test_the_read_subcommand_parses_its_arguments(self):
        world = World()
        world.add(PROOF_PR, head="agent/DRE-7000-proof-work", base="main",
                  closed_at="2026-10-09T20:53:51Z",
                  timeline=[closed("2026-10-09T20:53:51Z", "agent-bureau-bot")])
        printed: list[str] = []
        with mock.patch.object(bdn, "gh_cli", world.gh), \
                mock.patch.object(bdn, "linear_cli", return_value=strict_linear), \
                mock.patch("builtins.print", lambda *a, **k: printed.append(" ".join(map(str, a)))):
            code = bdn.main(["read", "--repo", REPO, "--pr", str(PROOF_PR)])
        self.assertEqual(code, 0)
        self.assertEqual(printed, [PROOF_LINE])


# ── which closed pull requests the merge reads ──────────────────────────────


class WhatTheMergeReads(unittest.TestCase):
    def test_a_child_closed_before_the_merge_is_not_this_merge_s(self):
        world = World()
        world.parent()
        world.add(CHILD, head=CHILD_HEAD, base=PARENT_HEAD,
                  closed_at="2026-12-10T00:00:00Z",
                  timeline=[deleted("2026-12-10T00:00:00Z"),
                            closed("2026-12-10T00:00:00Z")])
        out = world.note()
        self.assertEqual(world.writes(), [])
        self.assertFalse(any(o.startswith(bdn.MARKER) for o in out))

    def test_a_merged_child_is_not_noted(self):
        world = World()
        world.parent()
        world.add(CHILD, head=CHILD_HEAD, base=PARENT_HEAD,
                  merged_at="2026-12-15T00:40:00Z", closed_at="2026-12-15T00:40:00Z",
                  timeline=[closed("2026-12-15T00:40:00Z")])
        world.note()
        self.assertEqual(world.writes(), [])

    def test_an_ordinary_merge_reads_one_listing_and_waits_for_nothing(self):
        world = World()
        world.parent()
        out = world.note()
        self.assertEqual(world.writes(), [])
        self.assertEqual(world.sleeps, [])
        listings = [c for c in world.calls if any("/pulls?" in a for a in c)]
        self.assertEqual(len(listings), 1)
        self.assertTrue(any("no pull request based on it closed unmerged" in o
                            for o in out), out)

    def test_a_child_still_open_is_waited_for_and_then_noted(self):
        world = World()
        world.parent()
        world.child_348()
        world.prs[CHILD]["state"] = "open"
        world.closes_after[CHILD] = 2  # closed by the second listing
        world.note()
        self.assertEqual(world.sleeps, [7.0])
        self.assertEqual(len(world.card_comments[CHILD_CARD]), 1)

    def test_a_child_that_stays_open_is_waited_for_a_bounded_time(self):
        world = World()
        world.parent()
        world.add(CHILD, head=CHILD_HEAD, base=PARENT_HEAD, state="open")
        out = world.note()
        self.assertEqual(len(world.sleeps), bdn.READS - 1)
        self.assertEqual(world.writes(), [])
        self.assertTrue(any("still open" in o for o in out), out)

    def test_an_unmerged_pull_request_is_not_a_merge(self):
        world = World()
        world.add(PARENT, head=PARENT_HEAD, base="main",
                  closed_at=PARENT_MERGED_AT, timeline=[closed(PARENT_MERGED_AT)])
        out = world.note()
        self.assertEqual(world.writes(), [])
        self.assertTrue(any("did not merge" in o for o in out), out)

    def test_a_timeline_that_cannot_be_read_notes_nothing_and_says_so(self):
        world = World(timeline_fails=True)
        world.parent()
        world.child_348()
        out = world.note()
        self.assertEqual(world.writes(), [])
        self.assertTrue(any("could not be read" in o for o in out), out)

    def test_note_never_fails_the_run(self):
        def broken(args, stdin=None):
            raise RuntimeError("runner lost its network")
        printed: list[str] = []
        with mock.patch.object(bdn, "gh_cli", broken), \
                mock.patch.object(bdn, "linear_cli", return_value=strict_linear), \
                mock.patch("builtins.print", lambda *a, **k: printed.append(" ".join(map(str, a)))):
            code = bdn.main(["note", "--repo", REPO, "--merged", str(PARENT)])
        self.assertEqual(code, 0)
        self.assertTrue(any("RuntimeError" in p for p in printed), printed)


class OwnBranchRule(unittest.TestCase):
    def test_the_card_rule_is_the_merge_handler_s(self):
        import stacked_landing
        for ref in ("agent/DRE-142-x", "agent/dre-142-x", "repair/DRE-9-abc",
                    "agent/DRE-1428", "ops/DRE-5-x", "feature/x", "", "DRE-5-x"):
            with self.subTest(ref=ref):
                self.assertEqual(bdn.card_from_branch(ref),
                                 stacked_landing.card_from_branch(ref))


# ── the job ─────────────────────────────────────────────────────────────────


class TheJob(unittest.TestCase):
    def setUp(self):
        self.jobs = yaml.safe_load(LINEAR_SYNC.read_text())["jobs"]
        self.job = self.jobs["base-deleted-note"]

    def test_it_runs_on_the_merge_that_deletes_the_base(self):
        # The CEO's signed answer of 2026-12-21: post the note from the merge,
        # because GitHub starts no run for the close itself.
        self.assertEqual(self.job["if"], "github.event.pull_request.merged == true")

    def test_it_takes_the_short_lane_runs_on_of_card_done(self):
        self.assertEqual(self.job["runs-on"], self.jobs["card-done"]["runs-on"])

    def test_it_spends_the_fleet_s_linear_hour(self):
        self.assertEqual((self.job.get("env") or {}).get("LINEAR_IDENTITY"), "fleet")

    def test_it_mints_the_qa_bot_token_the_way_card_done_does(self):
        def mint(job):
            return next(s for s in job["steps"]
                        if "create-github-app-token" in str(s.get("uses")))
        ours, theirs = mint(self.job), mint(self.jobs["card-done"])
        self.assertEqual(ours["uses"], theirs["uses"])
        self.assertEqual(ours["with"], theirs["with"])
        self.assertIs(ours.get("continue-on-error"), True)

    def test_its_step_runs_note_on_the_merged_pull_request(self):
        step = self.job["steps"][-1]
        run = step["run"]
        self.assertIn("python3 .bureau-pipeline/scripts/base_deleted_note.py note", run)
        self.assertIn('--repo "$GITHUB_REPOSITORY"', run)
        self.assertIn('--merged "$MERGED_PR"', run)
        env = step["env"]
        self.assertEqual(env["MERGED_PR"], "${{ github.event.pull_request.number }}")
        self.assertEqual(env["GH_TOKEN"], "${{ steps.qa.outputs.token }}")
        self.assertEqual(env["LINEAR_API_KEY"], "${{ secrets.LINEAR_API_KEY }}")

    def test_it_checks_out_the_pipeline_at_pipeline_ref(self):
        checkout = next(s for s in self.job["steps"]
                        if (s.get("with") or {}).get("path") == ".bureau-pipeline")
        self.assertEqual(checkout["with"]["ref"], "${{ inputs.pipeline_ref || 'main' }}")
        self.assertEqual(checkout["with"]["repository"], "dreadnought-foundry/bureau-pipeline")


if __name__ == "__main__":
    unittest.main()
