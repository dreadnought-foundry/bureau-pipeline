"""The two endings of a Dependabot takeover (DRE-9542).

DRE-9541 files a takeover card for a Dependabot pull request the critic sent
back and posts a `dependabot-takeover` receipt on the pull request naming it.
This is the step that settles the pair: `reconcile.settle_dependabot_takeovers`,
run on every full sweep right after `file_dependabot_takeovers`.

  * ENDING A — the takeover's pull request merged and the Dependabot pull
    request is still open: the worker bot posts the superseded note naming the
    merged pull request, then closes the Dependabot pull request. Once.
  * ENDING B — the Dependabot pull request closed or merged first: a takeover
    card nobody started is canceled from the lane it was read in, with the
    reason; one already under way is told, once, and never canceled; a finished
    one is left alone.

What these tests pin, one class per acceptance criterion: the merged ending,
an open takeover, the pinned head search, the cancel lanes, a card in
progress, a card with an open pull request, a finished card, a pull request
with no receipt, the failures, the module's anchor and tags, and the registry.

`_gh_as_reader` (the listing), `gh_read` (the head search), `subprocess.run`
(the comment and the close) and `linear_ops` are stubbed. No test reads GitHub
or Linear.

Run: cd bureau-pipeline && python3 -m pytest tests/test_dependabot_takeover_endings.py -v
"""

from __future__ import annotations

import contextlib
import inspect
import io
import json
import os
import re
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")
os.environ.setdefault("REPO_SLUG", "bureau-pipeline")
os.environ.setdefault("GH_TOKEN", "x")

import check_act_receipts  # noqa: E402
import dependabot_takeover  # noqa: E402
import pipeline_act  # noqa: E402
import reconcile  # noqa: E402

OWNER = "dreadnought-foundry"
SLUG = "bureau-pipeline"
WORKER_BOT = "agent-bureau-bot"
ACT = "dependabot-taken-over"


# --------------------------------------------------------------------------- #
# fixtures                                                                     #
# --------------------------------------------------------------------------- #

def comment(login: str, body: str) -> dict:
    """A comment in `gh pr list --json comments`' shape."""
    return {"author": {"login": login}, "body": body}


def receipt(card: str, head: str = "a" * 40, login: str = WORKER_BOT) -> dict:
    """DRE-9541's receipt for `card`, as the listing carries it."""
    return comment(login, pipeline_act.receipt(ACT, dependabot_takeover.receipt_detail(card, head)))


def dependabot_pr(number: int, state: str = "OPEN", *, card: str | None = "DRE-9600",
                  comments: list | None = None) -> dict:
    """A Dependabot pull request as `_dependabot_pr_listing` lists it."""
    url = f"https://github.com/{OWNER}/{SLUG}/pull/{number}"
    thread = list(comments or [])
    if card is not None and comments is None:
        thread.append(receipt(card))
    return {
        "number": number,
        "url": url,
        "title": f"Bump dep-{number} from 1.0.0 to 1.1.0",
        "body": f"Updates `dep-{number}` from 1.0.0 to 1.1.0\n",
        "headRefName": f"dependabot/pip/dep-{number}",
        "author": {"login": "app/dependabot"},
        "state": state,
        "comments": thread,
    }


def head(card: str, number: int, state: str, slug: str = "bump-deps") -> dict:
    """One answer row of the head search."""
    return {"number": number, "url": f"https://github.com/{OWNER}/{SLUG}/pull/{number}",
            "state": state, "headRefName": f"agent/{card}-{slug}"}


_TYPES = {"Done": "completed", "Canceled": "canceled", "Planning": "unstarted",
          "Intake": "triage", "Triage": "triage", "Green Light": "unstarted",
          "Queued": "unstarted", "Backlog": "backlog", "In Progress": "started",
          "In Review": "started", "Hand-work": "started"}


class FakeLinear:
    """The four Linear calls the step may make, recorded with every argument."""

    def __init__(self, lanes=None, *, overtaken=None, refuse_state_for=(),
                 refuse_comment_for=(), rate_limited=False):
        self.lanes = dict(lanes or {})
        self.overtaken = dict(overtaken or {})
        self.refuse_state_for = set(refuse_state_for)
        self.refuse_comment_for = set(refuse_comment_for)
        self.rate_limited = rate_limited
        self.reads: list[tuple] = []
        self.states: list[tuple] = []
        self.comments: list[tuple] = []
        self.counts: list[tuple] = []

    def get_issue(self, identifier, *, fresh=False):
        if self.rate_limited:
            raise reconcile.linear_ops.LinearRateLimited("Linear says RATELIMITED")
        self.reads.append((identifier, fresh))
        lane = self.lanes[identifier]
        return {"identifier": identifier, "state": {"name": lane, "type": _TYPES[lane]}}

    def cmd_state(self, identifier, state_name, *flags, expect=None, **kwargs):
        if identifier in self.refuse_state_for:
            raise reconcile.linear_ops.LinearError("Linear says 500")
        self.states.append((identifier, state_name, expect))
        if expect is not None and self.lanes.get(identifier) not in expect:
            return False
        self.lanes[identifier] = state_name
        return True

    def cmd_comment(self, identifier, body, *flags):
        if identifier in self.refuse_comment_for:
            raise reconcile.linear_ops.LinearError("Linear says 500")
        self.comments.append((identifier, body))
        return "comment-id"

    def count_comments(self, identifier, needle, **kwargs):
        self.counts.append((identifier, needle))
        posted = sum(1 for c, b in self.comments if c == identifier and needle in b)
        return self.overtaken.get(identifier, 0) + posted


def settle(prs, *, heads=None, fake=None, slug=SLUG, failing_search=(), rate_limited_search=(),
           refuse=(), listing=None):
    """One pass of the step over the listing `prs`.

    `heads` maps a card to the head search's answer rows; `failing_search`
    names cards whose search raises `ReconcileReadError`; `refuse` names
    `(number, verb)` pairs `gh` refuses, verb `comment` or `close`."""
    heads = heads or {}
    fake = fake or FakeLinear()
    state = {"listings": [], "searches": [], "calls": [], "log": ""}

    def reader(*args):
        state["listings"].append(list(args))
        return json.dumps(prs) if listing is None else listing

    def loud(*args):
        args = list(args)
        state["searches"].append(args)
        query = args[args.index("--search") + 1]
        card = query.removeprefix("head:agent/")
        if card in rate_limited_search:
            raise reconcile.ReconcileRateLimited("HTTP 403: API rate limit exceeded")
        if card in failing_search:
            raise reconcile.ReconcileReadError("HTTP 502: bad gateway")
        return json.dumps(heads.get(card, []))

    def run(argv, **kwargs):
        argv = list(argv)
        assert argv[:2] == ["gh", "pr"] and argv[2] in ("comment", "close"), f"unexpected call: {argv}"
        verb, number = argv[2], int(argv[3])
        body = argv[argv.index("--body") + 1] if "--body" in argv else None
        state["calls"].append((verb, number, body, argv))
        rc = 1 if (number, verb) in refuse else 0
        return SimpleNamespace(returncode=rc, stdout="", stderr="HTTP 403" if rc else "")

    def silent_gh(*args):
        raise AssertionError(f"the step reads through _gh_as_reader and gh_read, not gh(): {args}")

    ops = reconcile.linear_ops
    out, err = io.StringIO(), io.StringIO()
    with patch.object(reconcile, "REPO", f"{OWNER}/{slug}"), \
            patch.object(reconcile, "REPO_SLUG", slug), \
            patch.object(reconcile, "_gh_as_reader", side_effect=reader), \
            patch.object(reconcile, "gh_read", side_effect=loud), \
            patch.object(reconcile, "gh", side_effect=silent_gh), \
            patch.object(reconcile.subprocess, "run", side_effect=run), \
            patch.object(ops, "get_issue", side_effect=fake.get_issue), \
            patch.object(ops, "cmd_state", side_effect=fake.cmd_state), \
            patch.object(ops, "cmd_comment", side_effect=fake.cmd_comment), \
            patch.object(ops, "count_comments", side_effect=fake.count_comments), \
            patch.object(ops, "find_by_pr_url",
                         side_effect=AssertionError("the step finds no card by URL")), \
            patch.object(ops, "create_card", side_effect=AssertionError("the step files nothing")), \
            contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            reconcile.settle_dependabot_takeovers()
        finally:
            state["log"] = out.getvalue() + err.getvalue()
    return state, fake


def posted(state) -> list[tuple]:
    return [(n, body) for verb, n, body, _ in state["calls"] if verb == "comment"]


def closed(state) -> list[int]:
    return [n for verb, n, _, _ in state["calls"] if verb == "close"]


def carry(prs, state, *, closed_now=True) -> list[dict]:
    """The listing the next pass reads: each note this pass posted on its pull
    request, by the worker bot, and each pull request it closed now CLOSED."""
    notes: dict = {}
    for n, body in posted(state):
        notes.setdefault(n, []).append(comment(WORKER_BOT, body))
    shut = set(closed(state)) if closed_now else set()
    return [{**pr, "comments": [*pr["comments"], *notes.get(pr["number"], [])],
             "state": "CLOSED" if pr["number"] in shut else pr["state"]} for pr in prs]


class _Settle(unittest.TestCase):
    def setUp(self):
        reconcile._write_failures.clear()
        reconcile._read_failures.clear()

    def tearDown(self):
        reconcile._write_failures.clear()
        reconcile._read_failures.clear()

    def assertNothingWritten(self, state, fake):
        self.assertEqual(state["calls"], [])
        self.assertEqual((fake.states, fake.comments), ([], []))


MERGED_URL = f"https://github.com/{OWNER}/{SLUG}/pull/1700"


# --------------------------------------------------------------------------- #
# the listing                                                                  #
# --------------------------------------------------------------------------- #

class Listing(_Settle):

    def test_one_read_through_the_reader_all_states_newest_thirty_with_comments(self):
        state, _ = settle([])
        self.assertEqual(len(state["listings"]), 1)
        argv = state["listings"][0]
        self.assertEqual(argv[:2], ["pr", "list"])
        self.assertEqual(argv[argv.index("--repo") + 1], f"{OWNER}/{SLUG}")
        self.assertEqual(argv[argv.index("--state") + 1], "all")
        self.assertEqual(argv[argv.index("--limit") + 1], "30")
        self.assertEqual(argv[argv.index("--search") + 1], "author:app/dependabot sort:updated-desc")
        fields = argv[argv.index("--json") + 1].split(",")
        for field in ("number", "url", "headRefName", "author", "state", "comments"):
            self.assertIn(field, fields)

    def test_an_unreadable_listing_reads_and_writes_nothing(self):
        for listing in ("", "not json"):
            with self.subTest(listing=listing):
                state, fake = settle([], listing=listing)
                self.assertEqual(state["searches"], [])
                self.assertNothingWritten(state, fake)

    def test_off_the_repo_map_reads_nothing(self):
        state, fake = settle([dependabot_pr(4772)], slug="harness-sandbox-not-on-the-map")
        self.assertEqual((state["listings"], state["searches"], fake.reads), ([], [], []))
        self.assertNothingWritten(state, fake)

    def test_it_is_registered_right_after_the_filer(self):
        src = inspect.getsource(reconcile.main)
        filer = src.index("file_dependabot_takeovers,")
        settler = src.index("settle_dependabot_takeovers,")
        self.assertGreater(settler, filer)
        between = src[filer + len("file_dependabot_takeovers,"):settler]
        self.assertEqual([ln for ln in between.splitlines()
                          if ln.strip() and not ln.strip().startswith("#")], [], between)


# --------------------------------------------------------------------------- #
# Ending A — the takeover merged                                               #
# --------------------------------------------------------------------------- #

class TakeoverMerged(_Settle):

    def test_the_note_names_the_merged_pull_request_then_the_close(self):
        prs = [dependabot_pr(4772)]
        state, fake = settle(prs, heads={"DRE-9600": [head("DRE-9600", 1700, "MERGED")]})
        self.assertEqual(posted(state), [(4772, dependabot_takeover.superseded_note(MERGED_URL))])
        self.assertIn(MERGED_URL, posted(state)[0][1])
        self.assertEqual(closed(state), [4772])
        self.assertEqual([c[0] for c in state["calls"]], ["comment", "close"])
        comment_argv = state["calls"][0][3]
        self.assertEqual(comment_argv[comment_argv.index("--repo") + 1], f"{OWNER}/{SLUG}")
        self.assertNotIn("--comment", state["calls"][1][3])
        self.assertEqual((fake.reads, fake.states, fake.comments), ([], [], []))
        self.assertEqual(reconcile._write_failures, [])

    def test_a_second_pass_posts_nothing_and_closes_a_pull_request_still_open(self):
        prs = [dependabot_pr(4772)]
        heads = {"DRE-9600": [head("DRE-9600", 1700, "MERGED")]}
        first, _ = settle(prs, heads=heads)
        still_open = carry(prs, first, closed_now=False)
        second, fake = settle(still_open, heads=heads)
        self.assertEqual(posted(second), [])
        self.assertEqual(closed(second), [4772])
        self.assertEqual(fake.reads, [])

    def test_a_closed_pull_request_carrying_the_note_is_settled_and_costs_nothing(self):
        prs = [dependabot_pr(4772)]
        heads = {"DRE-9600": [head("DRE-9600", 1700, "MERGED")]}
        first, _ = settle(prs, heads=heads)
        second, fake = settle(carry(prs, first), heads=heads)
        self.assertEqual(second["searches"], [])
        self.assertEqual(fake.reads, [])
        self.assertNothingWritten(second, fake)

    def test_the_note_by_another_author_is_not_the_note(self):
        forged = comment("someone-else", dependabot_takeover.superseded_note(MERGED_URL))
        pr = dependabot_pr(4772, comments=[receipt("DRE-9600"), forged])
        state, _ = settle([pr], heads={"DRE-9600": [head("DRE-9600", 1700, "MERGED")]})
        self.assertEqual(len(posted(state)), 1)
        self.assertEqual(closed(state), [4772])

    def test_a_refused_note_closes_nothing(self):
        state, _ = settle([dependabot_pr(4772)],
                          heads={"DRE-9600": [head("DRE-9600", 1700, "MERGED")]},
                          refuse={(4772, "comment")})
        self.assertEqual(closed(state), [])
        self.assertTrue(any("4772" in f for f in reconcile._write_failures), reconcile._write_failures)


class TakeoverOpen(_Settle):

    def test_an_open_takeover_beside_an_open_dependabot_pull_request_writes_nothing(self):
        for rows in ([head("DRE-9600", 1700, "OPEN")], [head("DRE-9600", 1700, "CLOSED")], []):
            with self.subTest(rows=rows):
                state, fake = settle([dependabot_pr(4772)], heads={"DRE-9600": rows})
                self.assertNothingWritten(state, fake)
                self.assertEqual(fake.reads, [])


# --------------------------------------------------------------------------- #
# the head search                                                              #
# --------------------------------------------------------------------------- #

class HeadSearch(_Settle):

    def test_the_search_is_pinned(self):
        state, _ = settle([dependabot_pr(4772)])
        self.assertEqual(len(state["searches"]), 1)
        argv = state["searches"][0]
        self.assertEqual(argv[:2], ["pr", "list"])
        self.assertEqual(argv[argv.index("--repo") + 1], f"{OWNER}/{SLUG}")
        self.assertEqual(argv[argv.index("--state") + 1], "all")
        self.assertEqual(argv[argv.index("--limit") + 1], "10")
        self.assertEqual(argv[argv.index("--search") + 1], "head:agent/DRE-9600")
        self.assertEqual(set(argv[argv.index("--json") + 1].split(",")),
                         {"number", "url", "state", "headRefName"})

    def test_a_longer_card_number_on_the_same_prefix_is_not_this_cards(self):
        rows = [head("DRE-96000", 1800, "MERGED", "other"),
                {**head("DRE-9600", 1801, "MERGED"), "headRefName": "agent/DRE-9600"},
                {**head("DRE-9600", 1802, "MERGED"), "headRefName": "agent/DRE-9600x-other"}]
        state, fake = settle([dependabot_pr(4772)], heads={"DRE-9600": rows})
        self.assertNothingWritten(state, fake)

    def test_a_merged_takeover_of_any_age_fires_ending_a(self):
        old = f"https://github.com/{OWNER}/{SLUG}/pull/12"
        rows = [head("DRE-96000", 1800, "MERGED", "other"), head("DRE-9600", 1799, "OPEN", "retry"),
                {**head("DRE-9600", 12, "MERGED"), "url": old}]
        state, _ = settle([dependabot_pr(4772)], heads={"DRE-9600": rows})
        self.assertEqual(posted(state), [(4772, dependabot_takeover.superseded_note(old))])
        self.assertEqual(closed(state), [4772])

    def test_a_pull_request_with_no_receipt_costs_no_search(self):
        state, _ = settle([dependabot_pr(4772, card=None)])
        self.assertEqual(state["searches"], [])


# --------------------------------------------------------------------------- #
# Ending B — the Dependabot pull request went first                            #
# --------------------------------------------------------------------------- #

class NotStartedIsCanceled(_Settle):

    def test_each_waiting_lane_is_canceled_from_the_lane_it_was_read_in(self):
        self.assertEqual(dependabot_takeover.TAKEOVER_CANCEL_LANES,
                         ("Intake", "Planning", "Green Light", "Triage") + reconcile.QUEUE_LANES)
        for pr_state in ("MERGED", "CLOSED"):
            for lane in ("Planning", "Green Light", "Queued", "Backlog"):
                with self.subTest(pr=pr_state, lane=lane):
                    reconcile._write_failures.clear()
                    pr = dependabot_pr(4772, pr_state)
                    fake = FakeLinear({"DRE-9600": lane})
                    state, fake = settle([pr], fake=fake)
                    self.assertEqual(fake.reads, [("DRE-9600", True)])
                    self.assertEqual(fake.states, [("DRE-9600", "Canceled", (lane,))])
                    self.assertEqual(fake.comments, [("DRE-9600", dependabot_takeover.cancel_note(
                        pr["url"], pr_state))])
                    self.assertIn(pr["url"], fake.comments[0][1])
                    self.assertIn(dependabot_takeover.CANCELED_MARKER, fake.comments[0][1])
                    self.assertEqual(state["calls"], [])
                    self.assertEqual(reconcile._write_failures, [])
                    again, fake = settle([pr], fake=fake)
                    self.assertEqual((fake.states, len(fake.comments)), (
                        [("DRE-9600", "Canceled", (lane,))], 1))
                    self.assertEqual(again["calls"], [])

    def test_the_note_says_merged_or_closed(self):
        url = f"https://github.com/{OWNER}/{SLUG}/pull/4772"
        self.assertIn("merged", dependabot_takeover.cancel_note(url, "MERGED"))
        self.assertIn("closed", dependabot_takeover.cancel_note(url, "CLOSED"))
        self.assertNotEqual(dependabot_takeover.cancel_note(url, "MERGED"),
                            dependabot_takeover.cancel_note(url, "CLOSED"))

    def test_a_card_that_moved_since_the_read_is_not_canceled_and_gets_no_comment(self):
        fake = FakeLinear({"DRE-9600": "Planning"})
        original = fake.get_issue

        def moved_after_read(identifier, *, fresh=False):
            issue = original(identifier, fresh=fresh)
            fake.lanes[identifier] = "In Progress"  # an agent picked it up a moment later
            return issue
        fake.get_issue = moved_after_read
        state, fake = settle([dependabot_pr(4772, "CLOSED")], fake=fake)
        self.assertEqual(fake.states, [("DRE-9600", "Canceled", ("Planning",))])
        self.assertEqual(fake.lanes["DRE-9600"], "In Progress")
        self.assertEqual(fake.comments, [])


class InProgressIsTold(_Settle):

    def test_an_in_progress_card_gets_one_overtaken_note_and_no_state_write(self):
        pr = dependabot_pr(4772, "CLOSED")
        fake = FakeLinear({"DRE-9600": "In Progress"})
        state, fake = settle([pr], fake=fake)
        self.assertEqual(fake.states, [])
        self.assertEqual(fake.comments, [("DRE-9600", dependabot_takeover.overtaken_note(
            pr["url"], "CLOSED"))])
        note = fake.comments[0][1]
        self.assertIn("nothing-to-change", note)
        self.assertIn(pr["url"], note)
        self.assertIn(dependabot_takeover.OVERTAKEN_MARKER, note)
        self.assertEqual(fake.counts, [("DRE-9600", dependabot_takeover.OVERTAKEN_MARKER)])
        self.assertEqual(state["calls"], [])

    def test_a_second_pass_with_the_note_counted_writes_nothing(self):
        fake = FakeLinear({"DRE-9600": "In Progress"}, overtaken={"DRE-9600": 1})
        state, fake = settle([dependabot_pr(4772, "MERGED")], fake=fake)
        self.assertNothingWritten(state, fake)

    def test_in_review_and_hand_work_are_told_too(self):
        for lane in ("In Review", "Hand-work"):
            with self.subTest(lane=lane):
                fake = FakeLinear({"DRE-9600": lane})
                _state, fake = settle([dependabot_pr(4772, "MERGED")], fake=fake)
                self.assertEqual(fake.states, [])
                self.assertEqual(len(fake.comments), 1)

    def test_a_card_with_an_open_pull_request_is_told_not_canceled(self):
        for lane in ("Queued", "In Review", "Planning"):
            with self.subTest(lane=lane):
                pr = dependabot_pr(4772, "CLOSED")
                fake = FakeLinear({"DRE-9600": lane})
                state, fake = settle([pr], fake=fake,
                                     heads={"DRE-9600": [head("DRE-9600", 1700, "OPEN")]})
                self.assertEqual(fake.states, [])
                self.assertEqual(fake.comments, [("DRE-9600", dependabot_takeover.overtaken_note(
                    pr["url"], "CLOSED"))])
                self.assertEqual(state["calls"], [])


class FinishedIsLeftAlone(_Settle):

    def test_closed_after_the_takeover_merged_reads_no_card_and_writes_nothing(self):
        fake = FakeLinear({"DRE-9600": "Done"})
        state, fake = settle([dependabot_pr(4772, "CLOSED")], fake=fake,
                             heads={"DRE-9600": [head("DRE-9600", 1700, "MERGED")]})
        self.assertEqual(fake.reads, [])
        self.assertNothingWritten(state, fake)

    def test_a_pull_request_in_no_known_state_cancels_nothing(self):
        # Ending B writes a terminal lane, so it fires on a state read as
        # CLOSED or MERGED, never on one that is merely not OPEN.
        for pr_state in (None, "", "DRAFT"):
            with self.subTest(state=pr_state):
                reconcile._write_failures.clear()
                fake = FakeLinear({"DRE-9600": "Planning"})
                state, fake = settle([{**dependabot_pr(4772), "state": pr_state}], fake=fake)
                self.assertEqual(fake.reads, [])
                self.assertNothingWritten(state, fake)

    def test_a_done_or_canceled_card_is_left_alone(self):
        for lane in ("Done", "Canceled"):
            with self.subTest(lane=lane):
                fake = FakeLinear({"DRE-9600": lane})
                state, fake = settle([dependabot_pr(4772, "MERGED")], fake=fake)
                self.assertEqual(fake.counts, [])
                self.assertNothingWritten(state, fake)


# --------------------------------------------------------------------------- #
# no receipt                                                                   #
# --------------------------------------------------------------------------- #

class NoReceipt(_Settle):

    def test_no_receipt_or_a_receipt_by_another_author_reads_and_writes_nothing(self):
        for pr in (dependabot_pr(4772, card=None), dependabot_pr(4772, "CLOSED", card=None),
                   dependabot_pr(4772, comments=[receipt("DRE-9600", login="mallory")]),
                   dependabot_pr(4772, "MERGED", comments=[receipt("DRE-9600", login="mallory")])):
            with self.subTest(pr=pr["state"], comments=pr["comments"]):
                fake = FakeLinear({"DRE-9600": "Planning"})
                state, fake = settle([pr], fake=fake,
                                     heads={"DRE-9600": [head("DRE-9600", 1700, "MERGED")]})
                self.assertEqual((state["searches"], fake.reads, fake.counts), ([], [], []))
                self.assertNothingWritten(state, fake)

    def test_a_persons_branch_merely_named_dependabot_is_not_read(self):
        pr = {**dependabot_pr(4772), "author": {"login": "someone"}}
        state, fake = settle([pr], heads={"DRE-9600": [head("DRE-9600", 1700, "MERGED")]})
        self.assertEqual(state["searches"], [])
        self.assertNothingWritten(state, fake)


# --------------------------------------------------------------------------- #
# failures                                                                     #
# --------------------------------------------------------------------------- #

class Failures(_Settle):

    def _two(self):
        return [dependabot_pr(4772, card="DRE-9600"), dependabot_pr(4773, card="DRE-9601")]

    def _merged_both(self):
        return {"DRE-9600": [head("DRE-9600", 1700, "MERGED")],
                "DRE-9601": [head("DRE-9601", 1701, "MERGED")]}

    def test_a_failing_search_writes_nothing_for_that_pull_request_and_the_next_is_handled(self):
        state, _ = settle(self._two(), heads=self._merged_both(), failing_search={"DRE-9600"})
        self.assertEqual([n for n, _ in posted(state)], [4773])
        self.assertEqual(closed(state), [4773])
        self.assertEqual(len(reconcile._write_failures), 1, reconcile._write_failures)
        self.assertIn("4772", reconcile._write_failures[0])

    def test_a_rate_limited_search_is_raised(self):
        with self.assertRaises(reconcile.ReconcileRateLimited):
            settle(self._two(), heads=self._merged_both(), rate_limited_search={"DRE-9600"})

    def test_a_rate_limited_linear_read_is_raised(self):
        prs = [dependabot_pr(4772, "CLOSED")]
        with self.assertRaises(reconcile.linear_ops.LinearRateLimited):
            settle(prs, fake=FakeLinear({"DRE-9600": "Planning"}, rate_limited=True))

    def test_a_refused_close_is_recorded_and_the_next_is_handled(self):
        state, _ = settle(self._two(), heads=self._merged_both(), refuse={(4772, "close")})
        self.assertEqual(closed(state), [4772, 4773])
        self.assertEqual(len(reconcile._write_failures), 1, reconcile._write_failures)
        self.assertIn("4772", reconcile._write_failures[0])

    def test_a_refused_cancel_is_recorded_and_the_next_is_handled(self):
        prs = [dependabot_pr(4772, "CLOSED", card="DRE-9600"),
               dependabot_pr(4773, "CLOSED", card="DRE-9601")]
        fake = FakeLinear({"DRE-9600": "Planning", "DRE-9601": "Planning"},
                          refuse_state_for={"DRE-9600"})
        state, fake = settle(prs, fake=fake)
        self.assertEqual(fake.states, [("DRE-9601", "Canceled", ("Planning",))])
        self.assertEqual([c for c, _ in fake.comments], ["DRE-9601"])
        self.assertEqual(len(reconcile._write_failures), 1, reconcile._write_failures)
        self.assertIn("4772", reconcile._write_failures[0])
        self.assertIn("DRE-9600", reconcile._write_failures[0])

    def test_a_refused_overtaken_note_is_recorded_and_the_next_is_handled(self):
        prs = [dependabot_pr(4772, "CLOSED", card="DRE-9600"),
               dependabot_pr(4773, "CLOSED", card="DRE-9601")]
        fake = FakeLinear({"DRE-9600": "In Progress", "DRE-9601": "In Progress"},
                          refuse_comment_for={"DRE-9600"})
        _state, fake = settle(prs, fake=fake)
        self.assertEqual([c for c, _ in fake.comments], ["DRE-9601"])
        self.assertEqual(len(reconcile._write_failures), 1, reconcile._write_failures)

    def test_an_unparseable_search_answer_is_recorded_and_writes_nothing(self):
        def broken(*args):
            return "not json"
        prs = [dependabot_pr(4772)]
        with patch.object(reconcile, "gh_read", side_effect=broken):
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out), \
                    patch.object(reconcile, "_gh_as_reader", return_value=json.dumps(prs)), \
                    patch.object(reconcile.subprocess, "run",
                                 side_effect=AssertionError("nothing is written")), \
                    patch.object(reconcile.linear_ops, "get_issue",
                                 side_effect=AssertionError("no card is read")):
                reconcile.settle_dependabot_takeovers()
        self.assertEqual(len(reconcile._write_failures), 1, reconcile._write_failures)


# --------------------------------------------------------------------------- #
# the module                                                                   #
# --------------------------------------------------------------------------- #

MODULE = SCRIPTS / "dependabot_takeover.py"


class Module(unittest.TestCase):

    def test_the_registry_anchor_stays_single(self):
        text = MODULE.read_text(encoding="utf-8")
        self.assertEqual(text.count("this pull request will be closed when that merges"), 1)

    def test_no_tag_constant_but_the_receipts(self):
        text = MODULE.read_text(encoding="utf-8")
        tags = re.findall(r"^\s*([A-Za-z_][A-Za-z0-9_]*_TAG)\s*=", text, re.M)
        self.assertEqual(tags, ["RECEIPT_TAG"])

    def test_three_markers_none_inside_another_or_the_receipt(self):
        markers = (dependabot_takeover.SUPERSEDED_MARKER, dependabot_takeover.CANCELED_MARKER,
                   dependabot_takeover.OVERTAKEN_MARKER)
        self.assertEqual(len(set(markers)), 3)
        for a in markers:
            self.assertTrue(a.strip())
            for b in markers:
                if a != b:
                    self.assertNotIn(a, b)
        url = f"https://github.com/{OWNER}/{SLUG}/pull/4772"
        notes = {dependabot_takeover.SUPERSEDED_MARKER: dependabot_takeover.superseded_note(MERGED_URL),
                 dependabot_takeover.CANCELED_MARKER: dependabot_takeover.cancel_note(url, "CLOSED"),
                 dependabot_takeover.OVERTAKEN_MARKER: dependabot_takeover.overtaken_note(url, "CLOSED")}
        for marker, note in notes.items():
            self.assertIn(marker, note)
            for other in markers:
                if other != marker:
                    self.assertNotIn(other, note)
            # A note is never read back as a takeover receipt.
            self.assertIsNone(dependabot_takeover.receipt_card(
                [comment(WORKER_BOT, note)], reconcile.is_worker_bot_comment))
            self.assertNotIn("VERDICT:", note)
            self.assertNotIn("QA Critic", note)

    def test_the_overtaken_note_points_at_the_nothing_to_change_blocker(self):
        note = dependabot_takeover.overtaken_note(f"https://github.com/{OWNER}/{SLUG}/pull/4772", "MERGED")
        self.assertIn("nothing-to-change", note)
        self.assertIn("default branch", note)

    def test_the_superseded_note_is_found_only_from_the_worker_bot(self):
        note = dependabot_takeover.superseded_note(MERGED_URL)
        self.assertTrue(dependabot_takeover.carries_superseded_note(
            [comment(WORKER_BOT, note)], reconcile.is_worker_bot_comment))
        self.assertFalse(dependabot_takeover.carries_superseded_note(
            [comment("mallory", note)], reconcile.is_worker_bot_comment))
        self.assertFalse(dependabot_takeover.carries_superseded_note(
            [receipt("DRE-9600")], reconcile.is_worker_bot_comment))


# --------------------------------------------------------------------------- #
# the registry                                                                 #
# --------------------------------------------------------------------------- #

class Registry(unittest.TestCase):

    ANCHORS = ("dependabot_takeover.superseded_note(", "dependabot_takeover.cancel_note(",
               "dependabot_takeover.overtaken_note(")

    def test_the_three_call_sites_are_declared_not_an_act_each_matching_once(self):
        doc = pipeline_act.load()
        rows = {d["anchor"]: d for d in doc["unconverted"] if d.get("anchor") in self.ANCHORS}
        self.assertEqual(set(rows), set(self.ANCHORS))
        sites = check_act_receipts.sites()
        for anchor, row in rows.items():
            with self.subTest(anchor=anchor):
                self.assertEqual(row["file"], "scripts/reconcile.py")
                self.assertEqual(row["kind"], "not-an-act")
                self.assertTrue(row["means"].strip() and row["why"].strip())
                hits = [s for s in sites if check_act_receipts._matches(row, s)]
                self.assertEqual(len(hits), 1, hits)
                self.assertIsNone(hits[0].composed_as)

    def test_the_scan_reports_no_problem(self):
        self.assertEqual(check_act_receipts.problems(), [])


if __name__ == "__main__":
    unittest.main()
