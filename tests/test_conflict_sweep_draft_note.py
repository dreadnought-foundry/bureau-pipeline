"""DRE-10791 — the conflict sweep stops dispatching a draft that is waiting.

`resolve_fix_pr.sh` step 6b ends a conflict round on a draft with no work and
posts one `⏸️ Conflict round not started: this pull request is a draft` line.
`unstick_conflicts` is the only thing that reaches a DIRTY pull request (a
conflicted one emits no workflow events), and before this file it read no
`isDraft`: a conflicted draft was dispatched every pass, about 96 times a day,
and every one of those runs ended with nothing to do while it held one of
`CONFLICT_FIX_CAP`'s three slots.

What this file pins:

  * a conflicted draft whose standing waiting line is the draft note is not
    dispatched, and the log line names the pull request;
  * a conflicted draft with no note yet is dispatched exactly once, because
    that run is what posts the note — a blanket draft skip would silence it;
  * a round that really ran since the note (a worker-pool `🔀 Conflict
    resolution` marker) re-arms one dispatch, the same release step 6b reads;
  * a person's planted note, and a pull request marked ready, never suppress;
  * both the sweep and step 6b ask ONE reader,
    `fix_budget.draft_conflict_note_standing`.

Run: python3 -m pytest tests/test_conflict_sweep_draft_note.py -v
"""

import contextlib
import io
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
sys.path.insert(0, os.path.dirname(__file__))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/test")
os.environ.setdefault("GH_TOKEN", "test")

import reconcile  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DRAFT_NOTE = ("⏸️ Conflict round not started: this pull request is a draft, "
              "so the conflict with main waits until it is marked ready for "
              "review.")
STACKED_NOTE = ("⏸️ Conflict round not started: this branch carries the head "
                "of open pull request #360, so merging main into it would "
                "leave that work half-merged. It will be resolved once #360 "
                "merges.\n\nHeld at commit " + "a" * 40 + ".")
ROUND = ("🔀 Conflict resolution round 1 pushed — CI and critic review "
         "re-running.")
POOL_BOT = "agent-bureau-bot-3"


def _gql(login, body):
    """A comment in the sweep's GraphQL shape: `author.login`, no `[bot]`."""
    return {"author": {"login": login}, "body": body}


def _pr(number, comments=(), draft=True, status="DIRTY"):
    return {
        "number": number,
        "headRefName": f"agent/DRE-10791-pr-{number}",
        "headRefOid": f"{number:040x}",
        "isCrossRepository": False,
        "mergeStateStatus": status,
        "isDraft": draft,
        "comments": list(comments),
    }


def _sweep(listed, viewed=None):
    """Run unstick_conflicts with an idle fix lane; return (dispatched PR
    numbers, stdout, every gh call's args)."""
    dispatches, calls = [], []

    def gh(*args):
        calls.append(args)
        if args[:2] == ("run", "list"):
            return "[]"
        if args[:2] == ("pr", "list"):
            return json.dumps(listed)
        if args[:2] == ("pr", "view"):
            return json.dumps((viewed or {}).get(int(args[2]), {}))
        return ""

    out = io.StringIO()
    with mock.patch.object(reconcile, "gh", side_effect=gh), \
         mock.patch.object(reconcile, "gh_dispatch",
                           side_effect=lambda *a: dispatches.append(a)), \
         mock.patch.object(reconcile, "card_parked_for_human",
                           return_value=False), \
         mock.patch.object(reconcile, "fix_agent_absent", return_value=False), \
         mock.patch("time.sleep"), contextlib.redirect_stdout(out):
        reconcile.unstick_conflicts()
    numbers = [int(a.split("=", 1)[1])
               for call in dispatches for a in call if a.startswith("pr_number=")]
    return numbers, out.getvalue(), calls


class ANotedDraftIsNotDispatchedTest(unittest.TestCase):

    def test_the_second_pass_over_a_noted_draft_dispatches_nothing(self):
        first, _, _ = _sweep([_pr(372)])
        self.assertEqual(first, [372], "the first pass is what posts the note")
        # That run posted the draft note; the next pass reads it back.
        second, log, _ = _sweep([_pr(372, [_gql(POOL_BOT, DRAFT_NOTE)])])
        self.assertEqual(second, [])
        self.assertIn("#372", log)
        self.assertIn("draft", log)

    def test_the_note_by_slot_one_counts_too(self):
        noted = _pr(372, [_gql(reconcile.WORKER_BOT_LOGIN, DRAFT_NOTE)])
        self.assertEqual(_sweep([noted])[0], [])

    def test_a_noted_draft_does_not_hold_a_cap_slot(self):
        # Three noted drafts ahead of one real conflict: with the cap at
        # three, the real one used to wait behind runs that did nothing.
        noted = [_pr(n, [_gql(POOL_BOT, DRAFT_NOTE)]) for n in (1, 2, 3)]
        dispatched, _, _ = _sweep(noted + [_pr(4, draft=False)])
        self.assertEqual(dispatched, [4])

    def test_a_re_read_unknown_draft_is_read_for_its_note_too(self):
        unknown = _pr(372, status="UNKNOWN")
        fresh = _pr(372, [_gql(POOL_BOT, DRAFT_NOTE)])
        dispatched, _, calls = _sweep([unknown], viewed={372: fresh})
        self.assertEqual(dispatched, [])
        views = [c for c in calls if c[:2] == ("pr", "view")]
        self.assertTrue(views)
        self.assertTrue(all("isDraft" in " ".join(c) for c in views), views)

    def test_the_listing_asks_for_is_draft(self):
        _, _, calls = _sweep([])
        lists = [c for c in calls if c[:2] == ("pr", "list")]
        self.assertTrue(lists)
        self.assertIn("isDraft", " ".join(lists[0]))


class TheNoteIsReArmedTest(unittest.TestCase):

    def test_a_round_that_ran_since_the_note_dispatches_once_more(self):
        thread = [_gql(POOL_BOT, DRAFT_NOTE), _gql(POOL_BOT, ROUND)]
        self.assertEqual(_sweep([_pr(372, thread)])[0], [372])

    def test_a_stacked_note_since_the_draft_note_dispatches(self):
        thread = [_gql(POOL_BOT, DRAFT_NOTE), _gql(POOL_BOT, STACKED_NOTE)]
        self.assertEqual(_sweep([_pr(372, thread)])[0], [372])

    def test_a_round_older_than_the_note_does_not(self):
        thread = [_gql(POOL_BOT, ROUND), _gql(POOL_BOT, DRAFT_NOTE)]
        self.assertEqual(_sweep([_pr(372, thread)])[0], [])


class NothingElseSuppressesTest(unittest.TestCase):

    def test_a_person_planted_note_does_not_suppress(self):
        thread = [_gql("smeed652", DRAFT_NOTE)]
        self.assertEqual(_sweep([_pr(372, thread)])[0], [372])

    def test_a_forged_round_marker_does_not_re_arm(self):
        thread = [_gql(POOL_BOT, DRAFT_NOTE), _gql("smeed652", ROUND)]
        self.assertEqual(_sweep([_pr(372, thread)])[0], [])

    def test_a_pull_request_marked_ready_is_dispatched(self):
        thread = [_gql(POOL_BOT, DRAFT_NOTE)]
        self.assertEqual(_sweep([_pr(372, thread, draft=False)])[0], [372])


class OneReaderTest(unittest.TestCase):
    """The sweep and step 6b ask the same question once (producer-consumer
    rule, `standards/engineering.md`)."""

    def test_both_call_the_shared_reader(self):
        script = open(os.path.join(ROOT, "scripts", "resolve_fix_pr.sh"),
                      encoding="utf-8").read()
        sweep = open(os.path.join(ROOT, "scripts", "reconcile.py"),
                     encoding="utf-8").read()
        self.assertIn("fix_budget.draft_conflict_note_standing(", script)
        self.assertIn("fix_budget.draft_conflict_note_standing(", sweep)


if __name__ == "__main__":
    unittest.main()
