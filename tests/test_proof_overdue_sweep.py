"""Once a day, each proof open more than seven days says what it waits on (DRE-8626).

DRE-8625 wrote `proof_overdue.reading`, the one reader of what an overdue
`PROOF:` card waits on, and nothing called it. These tests pin the daily pass
that does, `scripts/proof_overdue_sweep.py`:

  * one comment per overdue card per PT day, its first line the contract's,
    keyed on a pipeline-authored comment for today's PT day — across 23:59
    and 00:00 PT and the daylight-saving change, and never on a copy of the
    mark somebody else posted;
  * nothing posted on a card in `Green Light`, which the note names instead;
  * the note line on every pass, one WARN alert a day keyed on the PT day,
    and at most one of the repo's overdue-proof alerts left open — every
    earlier day's resolved off the console's open alerts, not only the
    previous day's (DRE-9581);
  * a dry run that writes nothing, and a card or write that fails turning the
    step red only after every other card is handled — except a card read
    GitHub refused for its rate limit, which is named, skipped and read on
    the next pass (DRE-8696);
  * the `Proof overdue` step in `reconcile.yml` — both its commands on one
    120 s budget through `proof_step_limit.py run` (DRE-9101) — and the two
    config entries.

Run: cd bureau-pipeline && python3 -m pytest tests/test_proof_overdue_sweep.py -v
"""
from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")

import bureau_read  # noqa: E402
import linear_ops  # noqa: E402
import pipeline_notice  # noqa: E402
import proof_overdue  # noqa: E402
import proof_overdue_sweep as sweep_mod  # noqa: E402
import proof_reach  # noqa: E402

SLUG = "bureau-pipeline"
WORKFLOW = ROOT / ".github" / "workflows" / "reconcile.yml"
STEP = "Proof overdue"
DISPATCH = "Dispatch proof runs"
STUBS = (".github/workflows/self-proof-task.yml", ".github/workflows/proof-task.yml")


def _pt(y, mo, d, h, mi, offset_hours):
    """A UTC instant from a Pacific wall clock at the given UTC offset."""
    return datetime(y, mo, d, h, mi, tzinfo=timezone(timedelta(hours=offset_hours))
                    ).astimezone(timezone.utc)


#: 2026-11-01 is the day daylight saving ends: PDT (-7) until 02:00, PST (-8) after.
EVE = _pt(2026, 10, 31, 23, 59, -7)
MIDNIGHT = _pt(2026, 11, 1, 0, 0, -7)
NOON = _pt(2026, 11, 1, 12, 0, -8)
LAST_MINUTE = _pt(2026, 11, 1, 23, 59, -8)
NEXT_DAY = _pt(2026, 11, 2, 0, 0, -8)


def _diag(card="DRE-6008", age=12.4, cls="release", waits_on="DRE-7001",
          evidence="🔬 proof-waiting: the release is not cut — needs DRE-7001 shipped",
          eliminated=False):
    return proof_overdue.Diagnosis(
        card=card, repo=SLUG, age_days=age, clock_from=NOON - timedelta(days=age),
        cls=cls, action=proof_overdue.ACTIONS[cls], waits_on=waits_on, not_before=None,
        by_elimination=eliminated, evidence=evidence)


class World:
    """The board one sweep reads, every write recorded.

    `cards` maps each open PROOF card to `(lane, answer)`: the answer is the
    `Diagnosis` `proof_overdue.reading` returns, None for a card under the
    age, or an exception it raises. A comment posted lands in the card's
    thread as the pipeline's, so a later pass reads it back."""

    def __init__(self, cards, threads=None, *, list_error=None, post_errors=(),
                 capped=(), thread_errors=(), door="up", slug=SLUG, alerts_error=None,
                 lost=("http-500", "the console answered 500")):
        self.slug, self.alerts_error = slug, alerts_error
        # What `pipeline_notice.last_lost` says of a raise `door="down"` lost
        # (DRE-9550): by default a reason the next pass would only repeat.
        self.lost = lost
        self.cards = dict(cards)
        self.threads = {k: list(v) for k, v in (threads or {}).items()}
        self.list_error = list_error
        self.post_errors, self.capped = set(post_errors), set(capped)
        self.thread_errors = set(thread_errors)
        self.door = door
        self.posted, self.raised, self.resolved, self.read = [], [], [], []
        self.open_keys = set()
        self.resolved_with, self.alert_reads = [], 0

    # proof_overdue.LinearReads, as the sweep hands it to `reading`
    def proofs(self, slug):
        assert slug == self.slug, slug
        if self.list_error:
            raise self.list_error
        return list(self.cards)

    def card(self, ident):
        return {"identifier": ident, "state": {"name": self.cards[ident][0]}}

    def thread(self, ident):
        return [], "pipeline"

    def states(self, ids):
        return {}

    def reading(self, card, *, now, gh=None, linear=None):
        self.read.append(card)
        linear.card(card)
        answer = self.cards[card][1]
        if isinstance(answer, Exception):
            raise answer
        return answer

    # linear_ops
    def comment_records(self, card, **_):
        if card in self.thread_errors:
            raise RuntimeError("Linear answered 503")
        return list(self.threads.get(card, []))

    def cmd_comment(self, card, body, *flags):
        if card in self.post_errors:
            raise RuntimeError("Linear refused the comment")
        if card in self.capped:
            return linear_ops.COMMENT_CAP_CONDITION
        self.posted.append((card, body))
        self.threads.setdefault(card, []).append(
            {"body": body, "authored_by_pipeline": True, "created_at": None})
        return None

    # pipeline_notice
    def raise_notice(self, key, **kw):
        self.raised.append((key, kw))
        if self.door == "down":
            return "lost"
        if key in self.open_keys:
            return "repeat"
        self.open_keys.add(key)
        return "raised"

    def last_lost(self):
        return self.lost if self.door == "down" else None

    def resolve_notice(self, key, **kw):
        self.resolved.append(key)
        self.resolved_with.append(kw)
        if key in self.open_keys:
            self.open_keys.discard(key)
            return "resolved"
        return "not-open"

    # bureau_read: the console's open alerts, every open key as the door serves it
    def open_alerts(self):
        self.alert_reads += 1
        if self.alerts_error:
            raise self.alerts_error
        return {"schema": bureau_read.SCHEMA,
                "alerts": [{"kind": f"pipeline_notice:{k}", "severity": "WARN",
                            "title": k, "raised_at": "2026-12-02T19:31:00Z", "card": None}
                           for k in sorted(self.open_keys)]}

    def run(self, now, *, live=True, **kw):
        out = io.StringIO()
        with mock.patch.object(proof_overdue, "reading", self.reading), \
                mock.patch.object(linear_ops, "comment_records", self.comment_records), \
                mock.patch.object(linear_ops, "cmd_comment", self.cmd_comment), \
                mock.patch.object(pipeline_notice, "raise_notice", self.raise_notice), \
                mock.patch.object(pipeline_notice, "last_lost", self.last_lost, create=True), \
                mock.patch.object(pipeline_notice, "resolve_notice", self.resolve_notice), \
                mock.patch.object(bureau_read, "open_alerts", self.open_alerts), \
                redirect_stdout(out):
            status = sweep_mod.sweep(self.slug, now=now, live=live, linear=self,
                                     gh=lambda a: "", **kw)
        return status, out.getvalue()

    def posted_on(self, card):
        return [body for c, body in self.posted if c == card]


def _lines(text):
    return [line for line in text.splitlines() if line]


# --------------------------------------------------------------------------- #
# the contract                                                                 #
# --------------------------------------------------------------------------- #


class ContractTest(unittest.TestCase):

    def test_the_tag_is_dre_8625s(self):
        self.assertEqual(proof_overdue.TAG, sweep_mod.TAG)

    def test_the_mark(self):
        self.assertEqual("⏳ proof-overdue:", sweep_mod.MARK)

    def test_the_first_line(self):
        self.assertEqual(
            "⏳ proof-overdue: 2026-11-01 · class=release · action=rerun-on-release · "
            "waits-on=DRE-7001 · age=12.4d",
            sweep_mod.first_line(_diag(), "2026-11-01"))

    def test_the_note_key(self):
        self.assertEqual("proof_overdue:bureau-pipeline:2026-11-01",
                         sweep_mod.note_key(SLUG, "2026-11-01"))


class PacificDayTest(unittest.TestCase):

    def test_the_day_turns_at_midnight_pacific(self):
        self.assertEqual("2026-10-31", sweep_mod.pt_day(EVE))
        self.assertEqual("2026-11-01", sweep_mod.pt_day(MIDNIGHT))

    def test_the_day_turns_at_midnight_standard_time_after_the_change(self):
        # 07:59 UTC: a fixed seven-hour offset would read 2026-11-02 00:59.
        self.assertEqual("2026-11-01", sweep_mod.pt_day(LAST_MINUTE))
        self.assertEqual("2026-11-02", sweep_mod.pt_day(NEXT_DAY))

    def test_the_spring_change_too(self):
        self.assertEqual("2027-03-13", sweep_mod.pt_day(_pt(2027, 3, 13, 23, 59, -8)))
        self.assertEqual("2027-03-14", sweep_mod.pt_day(_pt(2027, 3, 14, 0, 0, -8)))
        self.assertEqual("2027-03-14", sweep_mod.pt_day(_pt(2027, 3, 14, 23, 59, -7)))

    def test_the_previous_day(self):
        self.assertEqual("2026-10-31", sweep_mod.previous_day("2026-11-01"))
        self.assertEqual("2027-02-28", sweep_mod.previous_day("2027-03-01"))


# --------------------------------------------------------------------------- #
# the comment                                                                  #
# --------------------------------------------------------------------------- #


class CommentTest(unittest.TestCase):

    def test_one_comment_on_the_first_pass_and_none_on_the_second(self):
        world = World({"DRE-6008": ("In Review", _diag())})
        status, _ = world.run(MIDNIGHT)
        self.assertEqual(0, status)
        bodies = world.posted_on("DRE-6008")
        self.assertEqual(1, len(bodies))
        self.assertEqual(sweep_mod.first_line(_diag(), "2026-11-01"),
                         bodies[0].split("\n", 1)[0])
        status, out = world.run(NOON)
        self.assertEqual(0, status)
        self.assertEqual(1, len(world.posted_on("DRE-6008")), out)

    def test_the_day_turns_at_pacific_midnight(self):
        world = World({"DRE-6008": ("In Review", _diag())})
        world.run(EVE)
        world.run(MIDNIGHT)
        days = [b.split(" · ", 1)[0] for b in world.posted_on("DRE-6008")]
        self.assertEqual(["⏳ proof-overdue: 2026-10-31", "⏳ proof-overdue: 2026-11-01"], days)

    def test_across_the_daylight_saving_change(self):
        world = World({"DRE-6008": ("In Review", _diag())})
        world.run(MIDNIGHT)       # 00:00 PDT
        world.run(LAST_MINUTE)    # 23:59 PST, 25 hours later and the same day
        self.assertEqual(1, len(world.posted_on("DRE-6008")))
        world.run(NEXT_DAY)       # 00:00 PST
        self.assertEqual(2, len(world.posted_on("DRE-6008")))
        self.assertTrue(world.posted_on("DRE-6008")[1].startswith("⏳ proof-overdue: 2026-11-02 · "))

    def test_a_copy_of_the_mark_from_anyone_else_counts_for_nothing(self):
        copy = sweep_mod.first_line(_diag(), "2026-11-01")
        world = World({"DRE-6008": ("In Review", _diag())},
                      {"DRE-6008": [{"body": copy, "authored_by_pipeline": False}]})
        world.run(NOON)
        self.assertEqual(1, len(world.posted_on("DRE-6008")))

    def test_yesterdays_comment_is_not_todays(self):
        old = sweep_mod.first_line(_diag(), "2026-10-31")
        world = World({"DRE-6008": ("In Review", _diag())},
                      {"DRE-6008": [{"body": old, "authored_by_pipeline": True}]})
        world.run(NOON)
        self.assertEqual(1, len(world.posted_on("DRE-6008")))

    def test_the_mark_must_open_the_first_line(self):
        quoted = "As the sweep said:\n" + sweep_mod.first_line(_diag(), "2026-11-01")
        world = World({"DRE-6008": ("In Review", _diag())},
                      {"DRE-6008": [{"body": quoted, "authored_by_pipeline": True}]})
        world.run(NOON)
        self.assertEqual(1, len(world.posted_on("DRE-6008")))

    def test_a_card_under_the_age_gets_nothing(self):
        world = World({"DRE-6008": ("In Review", None)})
        status, out = world.run(NOON)
        self.assertEqual(0, status)
        self.assertEqual([], world.posted)
        self.assertIn("· 0 proof record(s) older than 7 days · oldest none", out)

    def test_a_card_in_green_light_gets_no_comment_and_is_named_in_the_note(self):
        world = World({"DRE-6008": ("Green Light", _diag()),
                       "DRE-5357": ("In Review", _diag("DRE-5357", age=9.0))})
        status, out = world.run(NOON)
        self.assertEqual(0, status)
        self.assertEqual([], world.posted_on("DRE-6008"))
        self.assertEqual(1, len(world.posted_on("DRE-5357")))
        note = next(line for line in _lines(out) if line.startswith("proof-overdue: note"))
        self.assertIn("· 2 proof record(s) older than 7 days", note)
        self.assertIn("DRE-6008", note)
        self.assertIn("in Green Light: DRE-6008", note)
        self.assertNotIn("in Green Light: DRE-5357", note)

    def test_the_body_says_it_in_plain_english(self):
        world = World({"DRE-6008": ("In Review", _diag())})
        world.run(NOON)
        body = world.posted_on("DRE-6008")[0]
        rest = body.split("\n", 1)[1]
        self.assertIn("open 12.4 days", rest)
        self.assertIn("DRE-7001", rest)
        self.assertIn("No person needs to act", rest)
        self.assertIn("> 🔬 proof-waiting: the release is not cut — needs DRE-7001 shipped", rest)
        self.assertNotIn("`", rest)
        self.assertNotIn("elimination", rest)
        for cls in proof_overdue.CLASSES:
            text = sweep_mod.comment(_diag(cls=cls, waits_on="x"), "2026-11-01")
            with self.subTest(cls=cls):
                self.assertIn("next", text.split("\n", 1)[1].lower())

    def test_an_elimination_is_said(self):
        d = _diag(cls="unrepeatable", waits_on="the console showed the banner",
                  eliminated=True)
        self.assertIn("by elimination", sweep_mod.comment(d, "2026-11-01"))


# --------------------------------------------------------------------------- #
# the note and its alert                                                       #
# --------------------------------------------------------------------------- #


class NoteTest(unittest.TestCase):

    def test_the_note_line(self):
        world = World({"DRE-6008": ("In Review", _diag(age=12.4)),
                       "DRE-5357": ("In Review", _diag("DRE-5357", age=8.0))})
        _, out = world.run(NOON)
        self.assertIn("proof-overdue: note · bureau-pipeline · 2 proof record(s) older than "
                      "7 days · oldest DRE-6008 (12.4 days, class=release)", _lines(out))

    def test_the_oldest_is_the_largest_age_and_a_tie_goes_to_the_lower_number(self):
        got = sweep_mod.oldest([_diag("DRE-10", age=9.0), _diag("DRE-9", age=9.0),
                                _diag("DRE-100", age=8.0)])
        self.assertEqual("DRE-9", got.card)
        got = sweep_mod.oldest([_diag("DRE-10", age=9.5), _diag("DRE-9", age=9.0)])
        self.assertEqual("DRE-10", got.card)
        self.assertIsNone(sweep_mod.oldest([]))

    def test_one_warn_alert_a_day_and_yesterdays_resolved(self):
        world = World({"DRE-6008": ("In Review", _diag())})
        world.open_keys.add("proof_overdue:bureau-pipeline:2026-10-31")
        _, out = world.run(MIDNIGHT)
        note = next(line for line in _lines(out) if line.startswith("proof-overdue: note"))
        self.assertEqual(["proof_overdue:bureau-pipeline:2026-11-01"],
                         [k for k, _ in world.raised])
        kw = world.raised[0][1]
        self.assertEqual("WARN", kw["severity"])
        self.assertIn(note, kw["body"])
        self.assertIn("proof_overdue:bureau-pipeline:2026-10-31", world.resolved)
        self.assertNotIn("proof_overdue:bureau-pipeline:2026-10-31", world.open_keys)
        # The rest of the day delivers nothing new: one key, open once.
        world.run(NOON)
        world.run(LAST_MINUTE)
        self.assertEqual({"proof_overdue:bureau-pipeline:2026-11-01"},
                         {k for k, _ in world.raised})
        self.assertEqual({"proof_overdue:bureau-pipeline:2026-11-01"}, world.open_keys)
        # The next day raises its own key and resolves this one.
        world.run(NEXT_DAY)
        self.assertEqual({"proof_overdue:bureau-pipeline:2026-11-02"}, world.open_keys)

    def test_with_none_overdue_nothing_is_raised_and_yesterdays_is_resolved(self):
        world = World({"DRE-6008": ("In Review", None)})
        world.open_keys.add("proof_overdue:bureau-pipeline:2026-10-31")
        status, out = world.run(NOON)
        self.assertEqual(0, status)
        self.assertEqual([], world.raised)
        self.assertEqual(["proof_overdue:bureau-pipeline:2026-10-31"], world.resolved)
        self.assertIn("proof-overdue: note · bureau-pipeline · 0 proof record(s) older than "
                      "7 days · oldest none", _lines(out))

    def test_a_green_light_card_alone_still_raises(self):
        world = World({"DRE-6008": ("Green Light", _diag())})
        world.run(NOON)
        self.assertEqual([], world.posted)
        self.assertEqual(["proof_overdue:bureau-pipeline:2026-11-01"],
                         [k for k, _ in world.raised])


# --------------------------------------------------------------------------- #
# at most one open overdue-proof alert per repo (DRE-9581)                     #
# --------------------------------------------------------------------------- #

#: 2026-12-02 11:31 AM PT, when the console held 18 open overdue-proof alerts.
DEC_2 = _pt(2026, 12, 2, 11, 31, -8)
PORTICO_DAYS = ("2026-11-05", "2026-11-08", "2026-11-10", "2026-11-12", "2026-11-14",
                "2026-11-15", "2026-11-20", "2026-11-26", "2026-11-27", "2026-11-28",
                "2026-11-29", "2026-12-02")
AGENT_BUREAU_DAYS = ("2026-11-05", "2026-11-12", "2026-11-27", "2026-11-30", "2026-12-01")
RATE_LIMITED = RuntimeError("gh: API rate limit exceeded for installation ID 1")
#: A read refused for anything but the rate limit: red, and still not read.
REFUSED = RuntimeError("HTTP 403: Resource not accessible by integration")


def _keys(slug, days):
    return {sweep_mod.note_key(slug, day) for day in days}


class OneOpenAlertTest(unittest.TestCase):
    """DRE-9581: only the previous day's key was ever resolved, so a day whose
    every pass skipped a card or was cut left its alert open for good — 15 of
    the 18 open on 2026-12-02 were old copies. Every pass now reads the
    console's open alerts and leaves at most one of its repo's open."""

    def test_the_portico_replay_resolves_the_eleven_earlier_keys(self):
        world = World({"DRE-7934": ("In Review", _diag("DRE-7934", age=40.0)),
                       "DRE-8101": ("In Review", _diag("DRE-8101", age=15.0)),
                       "DRE-8800": ("In Review", _diag("DRE-8800", age=9.0))},
                      slug="portico")
        world.open_keys |= _keys("portico", PORTICO_DAYS)
        status, out = world.run(DEC_2)
        self.assertEqual(0, status, out)
        self.assertEqual(["proof_overdue:portico:2026-12-02"], [k for k, _ in world.raised])
        self.assertEqual(sorted(_keys("portico", PORTICO_DAYS[:-1])), sorted(world.resolved))
        self.assertEqual(11, len(world.resolved))
        self.assertEqual({"proof_overdue:portico:2026-12-02"}, world.open_keys)
        self.assertEqual(1, world.alert_reads)

    def test_every_resolve_carries_no_recovery_text(self):
        world = World({"DRE-7934": ("In Review", _diag("DRE-7934", age=40.0))},
                      slug="portico")
        world.open_keys |= _keys("portico", PORTICO_DAYS)
        world.run(DEC_2)
        self.assertEqual(11, len(world.resolved_with))
        for kw in world.resolved_with:
            self.assertIsNone(kw.get("recovery_title"), kw)
            self.assertIsNone(kw.get("recovery_body"), kw)

    def test_the_agent_bureau_replay_with_a_card_skipped_resolves_all_five(self):
        world = World({"DRE-6008": ("In Review", _diag("DRE-6008", age=30.0)),
                       "DRE-9000": ("In Review", RATE_LIMITED)}, slug="agent-bureau")
        world.open_keys |= _keys("agent-bureau", AGENT_BUREAU_DAYS)
        status, out = world.run(DEC_2)
        self.assertEqual(0, status, out)
        self.assertEqual(["proof_overdue:agent-bureau:2026-12-02"],
                         [k for k, _ in world.raised])
        self.assertIn("not read (rate limit): DRE-9000", world.raised[0][1]["body"])
        self.assertEqual(sorted(_keys("agent-bureau", AGENT_BUREAU_DAYS)),
                         sorted(world.resolved))
        self.assertEqual({"proof_overdue:agent-bureau:2026-12-02"}, world.open_keys)

    def test_nothing_overdue_and_every_card_read_resolves_every_one_today_included(self):
        world = World({"DRE-7934": ("In Review", None)}, slug="portico")
        world.open_keys |= _keys("portico", PORTICO_DAYS)
        status, out = world.run(DEC_2)
        self.assertEqual(0, status, out)
        self.assertEqual([], world.raised)
        self.assertEqual(sorted(_keys("portico", PORTICO_DAYS)), sorted(world.resolved))
        self.assertEqual(set(), world.open_keys)

    def test_nothing_overdue_and_a_card_skipped_keeps_the_newest_and_resolves_the_older(self):
        # The newest is 2026-11-30, two days back: the rule is the newest open
        # one, not the previous day's key.
        days = ("2026-11-05", "2026-11-12", "2026-11-27", "2026-11-30")
        world = World({"DRE-6008": ("In Review", None),
                       "DRE-9000": ("In Review", RATE_LIMITED)}, slug="agent-bureau")
        world.open_keys |= _keys("agent-bureau", days)
        status, out = world.run(DEC_2)
        self.assertEqual(0, status, out)
        self.assertEqual([], world.raised)
        self.assertEqual(sorted(_keys("agent-bureau", days[:-1])), sorted(world.resolved))
        self.assertEqual({"proof_overdue:agent-bureau:2026-11-30"}, world.open_keys)
        self.assertIn("proof-overdue: proof_overdue:agent-bureau:2026-11-30 left open — "
                      "1 card(s) not read", _lines(out))

    def test_a_pass_that_could_read_no_card_keeps_todays_alert_and_resolves_the_older(self):
        # An unread card is not an absent one, whatever refused the read
        # (standards/console-honesty.md): a 403 on every card leaves the
        # morning's live alert standing and closes only the older copies.
        world = World({"DRE-7934": ("In Review", _diag("DRE-7934", age=40.0)),
                       "DRE-8101": ("In Review", _diag("DRE-8101", age=15.0)),
                       "DRE-8800": ("In Review", _diag("DRE-8800", age=9.0))},
                      slug="portico")
        world.run(DEC_2)
        self.assertEqual({"proof_overdue:portico:2026-12-02"}, world.open_keys)
        world.open_keys |= _keys("portico", ("2026-11-28", "2026-11-29"))
        for card in world.cards:
            world.cards[card] = ("In Review", REFUSED)
        world.resolved.clear()
        status, out = world.run(DEC_2)
        self.assertEqual(1, status, out)
        self.assertEqual(sorted(_keys("portico", ("2026-11-28", "2026-11-29"))),
                         sorted(world.resolved))
        self.assertEqual({"proof_overdue:portico:2026-12-02"}, world.open_keys)
        self.assertIn("proof-overdue: proof_overdue:portico:2026-12-02 left open — "
                      "3 card(s) not read", _lines(out))

    def test_nothing_overdue_and_a_card_refused_keeps_the_newest_and_resolves_the_older(self):
        days = ("2026-11-05", "2026-11-27", "2026-11-30")
        world = World({"DRE-6008": ("In Review", None),
                       "DRE-9000": ("In Review", REFUSED)}, slug="agent-bureau")
        world.open_keys |= _keys("agent-bureau", days)
        status, out = world.run(DEC_2)
        self.assertEqual(1, status, out)
        self.assertEqual([], world.raised)
        self.assertEqual(sorted(_keys("agent-bureau", days[:-1])), sorted(world.resolved))
        self.assertEqual({"proof_overdue:agent-bureau:2026-11-30"}, world.open_keys)
        self.assertIn("proof-overdue: proof_overdue:agent-bureau:2026-11-30 left open — "
                      "1 card(s) not read", _lines(out))
        # The rate-limit wording stays the rate limit's: a refused card is
        # named on its own line, not in the note's `not read (rate limit)`.
        note = next(line for line in _lines(out) if line.startswith("proof-overdue: note"))
        self.assertNotIn("DRE-9000", note)

    def test_unreadable_open_alerts_and_a_card_refused_resolve_nothing(self):
        world = World({"DRE-7934": ("In Review", None),
                       "DRE-8101": ("In Review", REFUSED)}, slug="portico",
                      alerts_error=bureau_read.ReadUnknown(
                          "unavailable", "the door answered 503", unavailable=True))
        world.open_keys |= {"proof_overdue:portico:2026-12-01"}
        status, out = world.run(DEC_2)
        self.assertEqual(1, status, out)
        self.assertEqual([], world.resolved)
        self.assertEqual({"proof_overdue:portico:2026-12-01"}, world.open_keys)
        self.assertIn("proof-overdue: proof_overdue:portico:2026-12-01 left open — "
                      "1 card(s) not read", _lines(out))

    def test_unreadable_open_alerts_resolve_at_most_yesterdays_key(self):
        for cards, expected in (({"DRE-7934": ("In Review", _diag("DRE-7934", age=40.0))},
                                 ["proof_overdue:portico:2026-12-01"]),
                                ({"DRE-7934": ("In Review", None)},
                                 ["proof_overdue:portico:2026-12-01"]),
                                ({"DRE-7934": ("In Review", None),
                                  "DRE-8101": ("In Review", RATE_LIMITED)}, [])):
            world = World(cards, slug="portico", alerts_error=bureau_read.ReadUnknown(
                "unavailable", "the door answered 503", unavailable=True))
            world.open_keys |= _keys("portico", PORTICO_DAYS) | {
                "proof_overdue:portico:2026-12-01"}
            with self.subTest(cards=sorted(cards)):
                status, out = world.run(DEC_2)
                self.assertEqual(0, status, out)
                self.assertEqual(expected, world.resolved)
                said = [line for line in _lines(out) if "not checked" in line]
                self.assertEqual(1, len(said), out)
                self.assertTrue(said[0].startswith("proof-overdue: "), said)

    def test_another_repos_alerts_are_never_resolved(self):
        others = {"proof_overdue:portico-sandbox:2026-11-30",
                  "proof_overdue:portico-sandbox:2026-12-02",
                  "proof_overdue:agent-bureau:2026-11-05",
                  "medic:portico:2026-11-30"}
        for answer in (_diag("DRE-7934", age=40.0), None):
            world = World({"DRE-7934": ("In Review", answer)}, slug="portico")
            world.open_keys |= _keys("portico", PORTICO_DAYS) | others
            with self.subTest(overdue=answer is not None):
                world.run(DEC_2)
                self.assertTrue(world.resolved)
                self.assertEqual(set(), others & set(world.resolved))
                self.assertTrue(others <= world.open_keys)

    def test_a_dry_pass_says_each_resolve_it_would_send_and_sends_none(self):
        world = World({"DRE-7934": ("In Review", _diag("DRE-7934", age=40.0))},
                      slug="portico")
        world.open_keys |= _keys("portico", PORTICO_DAYS) | {
            "proof_overdue:portico-sandbox:2026-11-30"}
        status, out = world.run(DEC_2, live=False)
        self.assertEqual(0, status, out)
        self.assertEqual(([], [], []), (world.posted, world.raised, world.resolved))
        would = [line for line in _lines(out) if line.startswith("would: resolve ")]
        self.assertEqual(sorted(f"would: resolve {k}"
                                for k in _keys("portico", PORTICO_DAYS[:-1])), sorted(would))


# --------------------------------------------------------------------------- #
# the dry run                                                                  #
# --------------------------------------------------------------------------- #


class DryRunTest(unittest.TestCase):

    def test_a_dry_pass_writes_nothing_and_says_what_it_would(self):
        world = World({"DRE-6008": ("In Review", _diag()),
                       "DRE-6673": ("Green Light", _diag("DRE-6673", age=20.0))})
        world.open_keys.add("proof_overdue:bureau-pipeline:2026-10-31")
        status, out = world.run(NOON, live=False)
        self.assertEqual(0, status)
        self.assertEqual(([], [], []), (world.posted, world.raised, world.resolved))
        lines = _lines(out)
        self.assertIn("would: comment DRE-6008 — "
                      + sweep_mod.first_line(_diag(), "2026-11-01"), lines)
        self.assertTrue(any(line.startswith("would: raise proof_overdue:bureau-pipeline:2026-11-01")
                            for line in lines), out)
        self.assertIn("would: resolve proof_overdue:bureau-pipeline:2026-10-31", lines)
        self.assertFalse(any(line.startswith("would: comment DRE-6673") for line in lines))
        self.assertTrue(any(line.startswith("proof-overdue: note · ") for line in lines))

    def test_a_dry_pass_with_none_overdue_still_prints_the_note(self):
        world = World({})
        _, out = world.run(NOON, live=False)
        self.assertIn("proof-overdue: note · bureau-pipeline · 0 proof record(s) older than "
                      "7 days · oldest none", _lines(out))
        self.assertEqual([], world.resolved)

    def test_the_switch_is_exactly_true(self):
        for value, live in (("true", True), ("True", False), ("1", False), ("", False),
                            (None, False)):
            env = {} if value is None else {"PROOF_DISPATCH_LIVE": value}
            with self.subTest(value=value):
                self.assertEqual(live, sweep_mod.is_live(env))


# --------------------------------------------------------------------------- #
# failures: named, every other card handled, red at the end                    #
# --------------------------------------------------------------------------- #


class FailureTest(unittest.TestCase):

    def test_an_unreadable_card_is_named_and_the_rest_are_handled(self):
        world = World({"DRE-1": ("In Review", RuntimeError("HTTP 404: Not Found")),
                       "DRE-2": ("In Review", _diag("DRE-2"))})
        status, out = world.run(NOON)
        self.assertEqual(1, status)
        self.assertIn("proof-overdue: DRE-1 · could not be read — HTTP 404: Not Found",
                      _lines(out))
        self.assertEqual(1, len(world.posted_on("DRE-2")))
        self.assertEqual([], world.posted_on("DRE-1"))
        self.assertTrue(world.raised)

    def test_a_rate_limited_card_is_skipped_and_named_and_the_step_stays_green(self):
        # DRE-8696: Foundry's Reconcile went red because GitHub throttled the
        # shared installation while one proof record was read. The main sweep
        # records that as degraded; this pass now does the same.
        refused = RuntimeError("gh: API rate limit exceeded for installation ID 123249480")
        world = World({"DRE-1": ("In Review", refused),
                       "DRE-2": ("In Review", _diag("DRE-2"))})
        err = io.StringIO()
        with mock.patch.object(sys, "stderr", err):
            status, out = world.run(NOON)
        self.assertEqual(0, status, out + err.getvalue())
        # Beside the line naming the card before it is read (DRE-9470).
        skipped = [line for line in _lines(out) if line.startswith("proof-overdue: DRE-1 · ")
                   and line != "proof-overdue: DRE-1 · reading"]
        self.assertEqual(1, len(skipped), out)
        self.assertIn("rate limit", skipped[0])
        self.assertIn("next pass", skipped[0])
        self.assertNotIn("ERROR:", err.getvalue())
        self.assertNotIn("ERROR:", out)
        self.assertEqual([], world.posted_on("DRE-1"))
        self.assertEqual(1, len(world.posted_on("DRE-2")))
        self.assertIn("proof-overdue: note · bureau-pipeline · 1 proof record(s) older than "
                      "7 days · oldest DRE-2 (12.4 days, class=release) · not read (rate "
                      "limit): DRE-1", _lines(out))

    def test_a_lone_rate_limited_card_is_named_in_the_note_and_yesterdays_alert_stays(self):
        # An unread card is not an absent one (standards/console-honesty.md):
        # the note names it, and the newest open alert is left open (DRE-9581).
        refused = RuntimeError("gh: API rate limit exceeded for installation ID 1")
        world = World({"DRE-1": ("In Review", refused)})
        world.open_keys.add("proof_overdue:bureau-pipeline:2026-10-31")
        status, out = world.run(NOON)
        self.assertEqual(0, status, out)
        self.assertEqual([], world.resolved)
        self.assertEqual({"proof_overdue:bureau-pipeline:2026-10-31"}, world.open_keys)
        note = next(line for line in _lines(out) if line.startswith("proof-overdue: note"))
        self.assertIn("not read (rate limit): DRE-1", note)
        self.assertNotIn("proof-overdue: note · bureau-pipeline · 0 proof record(s) older "
                         "than 7 days · oldest none", _lines(out))
        # The next pass that reads every card resolves it as before.
        world.cards["DRE-1"] = ("In Review", None)
        world.run(NOON)
        self.assertEqual(["proof_overdue:bureau-pipeline:2026-10-31"], world.resolved)

    def test_a_rate_limited_card_beside_an_overdue_one_raises_and_resolves_the_older(self):
        # DRE-9581: today's alert names the card not read, so an older copy
        # adds nothing and is resolved, skip or no skip.
        refused = RuntimeError("gh: API rate limit exceeded for installation ID 1")
        world = World({"DRE-1": ("In Review", refused),
                       "DRE-2": ("In Review", _diag("DRE-2"))})
        world.open_keys.add("proof_overdue:bureau-pipeline:2026-10-31")
        world.run(NOON)
        self.assertEqual(["proof_overdue:bureau-pipeline:2026-11-01"],
                         [k for k, _ in world.raised])
        self.assertIn("not read (rate limit): DRE-1", world.raised[0][1]["body"])
        self.assertEqual(["proof_overdue:bureau-pipeline:2026-10-31"], world.resolved)

    def test_a_dry_pass_with_a_rate_limited_card_would_not_resolve(self):
        refused = RuntimeError("gh: API rate limit exceeded for installation ID 1")
        world = World({"DRE-1": ("In Review", refused)})
        status, out = world.run(NOON, live=False)
        self.assertEqual(0, status, out)
        self.assertFalse(any(line.startswith("would: resolve") for line in _lines(out)), out)
        note = next(line for line in _lines(out) if line.startswith("proof-overdue: note"))
        self.assertIn("not read (rate limit): DRE-1", note)
        self.assertEqual(([], [], []), (world.posted, world.raised, world.resolved))

    def test_the_rate_limit_is_read_from_the_whole_error_not_the_trimmed_one(self):
        # `_why` keeps 300 characters; GitHub's wording past them still counts.
        refused = RuntimeError("x" * 400 + " API rate limit exceeded for installation ID 1")
        world = World({"DRE-1": ("In Review", refused)})
        status, out = world.run(NOON)
        self.assertEqual(0, status, out)
        self.assertNotIn("could not be read", out)

    def test_a_permission_refusal_is_still_red(self):
        world = World({"DRE-1": ("In Review",
                                 RuntimeError("HTTP 403: Resource not accessible by integration"))})
        status, out = world.run(NOON)
        self.assertEqual(1, status)
        self.assertIn("proof-overdue: DRE-1 · could not be read — HTTP 403", out)

    def test_a_thread_that_cannot_be_read_posts_nothing_and_is_red(self):
        world = World({"DRE-1": ("In Review", _diag("DRE-1")),
                       "DRE-2": ("In Review", _diag("DRE-2"))}, thread_errors={"DRE-1"})
        status, out = world.run(NOON)
        self.assertEqual(1, status)
        self.assertEqual([], world.posted_on("DRE-1"))
        self.assertEqual(1, len(world.posted_on("DRE-2")))
        self.assertTrue(any(line.startswith("proof-overdue: DRE-1 · ") for line in _lines(out)))

    def test_a_comment_that_does_not_land_is_red_after_the_rest(self):
        world = World({"DRE-1": ("In Review", _diag("DRE-1")),
                       "DRE-2": ("In Review", _diag("DRE-2")),
                       "DRE-3": ("In Review", _diag("DRE-3"))},
                      post_errors={"DRE-1"}, capped={"DRE-2"})
        status, out = world.run(NOON)
        self.assertEqual(1, status)
        self.assertEqual(1, len(world.posted_on("DRE-3")))
        self.assertTrue(world.raised)
        self.assertIn("DRE-1", out)
        self.assertIn("DRE-2", out)

    def test_an_alert_that_does_not_land_is_red_and_the_newest_open_one_stays(self):
        # Today's alert did not land, so it says nothing: the newest one
        # still open stands in for it and only the older ones are resolved.
        world = World({"DRE-1": ("In Review", _diag("DRE-1"))}, door="down")
        world.open_keys |= {"proof_overdue:bureau-pipeline:2026-10-30",
                            "proof_overdue:bureau-pipeline:2026-10-31"}
        status, out = world.run(NOON)
        self.assertEqual(1, status)
        self.assertEqual(1, len(world.posted_on("DRE-1")))
        self.assertEqual(["proof_overdue:bureau-pipeline:2026-10-30"], world.resolved)
        self.assertIn("proof-overdue: proof_overdue:bureau-pipeline:2026-10-31 left open — "
                      "today's alert was not raised", _lines(out))

    def test_an_unread_list_is_red_and_writes_nothing(self):
        world = World({}, list_error=RuntimeError("Linear answered 500"))
        status, out = world.run(NOON)
        self.assertEqual(1, status)
        self.assertEqual(([], [], []), (world.posted, world.raised, world.resolved))
        self.assertIn("could not be read", out)


#: The passing faults a card's read met in agent-bureau's Reconcile runs of
#: 2026-12-03 to 2026-12-05, and their kin (DRE-9550): each is read again on
#: the next pass, 15 minutes later.
TRANSIENT_READS = {
    "HTTP 500": "HTTP 500: this diff is temporarily unavailable due to heavy server load "
                "(https://api.github.com/repos/x/y/pulls/1)",
    "HTTP 502": "HTTP 502: Bad Gateway (https://api.github.com/graphql)",
    "HTTP 503": "gh: HTTP 503: Service Unavailable",
    "HTTP 504": "HTTP 504: Gateway Timeout (https://api.github.com/repos/x/y/pulls/1/files)",
    "connection refused": "Post \"https://api.github.com/graphql\": dial tcp "
                          "172.182.252.137:443: connect: connection refused",
    "connection reset": "read tcp 10.1.0.4:51234->140.82.112.6:443: read: Connection "
                        "reset by peer",
    "i/o timeout": "dial tcp 140.82.112.6:443: i/o timeout",
    "TLS handshake timeout": "Get \"https://api.github.com/repos/x/y\": net/http: "
                             "TLS handshake timeout",
    "handshake operation timed out": "_ssl.c:980: The handshake operation timed out",
}


class PassingFaultReadTest(unittest.TestCase):
    """DRE-9550: a card read lost to a passing server or network fault is set
    aside and read on the next pass, as a rate-limited one is (DRE-8696),
    under its own label in the note."""

    def _run(self, error):
        world = World({"DRE-1": ("In Review", RuntimeError(error)),
                       "DRE-2": ("In Review", _diag("DRE-2"))})
        err = io.StringIO()
        with mock.patch.object(sys, "stderr", err):
            status, out = world.run(NOON)
        return world, status, out, err.getvalue()

    def test_each_passing_fault_is_skipped_and_the_step_stays_green(self):
        for name, error in TRANSIENT_READS.items():
            with self.subTest(fault=name):
                world, status, out, err = self._run(error)
                self.assertEqual(0, status, out + err)
                self.assertNotIn("ERROR:", out + err)
                self.assertNotIn("could not be read", out)
                said = [line for line in _lines(out)
                        if line.startswith("proof-overdue: DRE-1 · skipped — ")]
                self.assertEqual(1, len(said), out)
                self.assertTrue(said[0].endswith("; it is read on the next pass"), said[0])
                self.assertNotIn("rate limit", said[0])
                note = next(line for line in _lines(out)
                            if line.startswith("proof-overdue: note"))
                self.assertIn(" · not read (server or network fault): DRE-1", note)
                self.assertNotIn("not read (rate limit)", note)
                # Every other card is still handled.
                self.assertEqual([], world.posted_on("DRE-1"))
                self.assertEqual(1, len(world.posted_on("DRE-2")))
                self.assertEqual(["proof_overdue:bureau-pipeline:2026-11-01"],
                                 [k for k, _ in world.raised])
                self.assertIn("not read (server or network fault): DRE-1",
                              world.raised[0][1]["body"])

    def test_the_skipped_line_names_the_server_error(self):
        _, _, out, _ = self._run(TRANSIENT_READS["HTTP 500"])
        self.assertIn("proof-overdue: DRE-1 · skipped — HTTP 500", out)
        self.assertIn("it is read on the next pass", out)

    def test_the_skipped_line_names_the_connection_fault(self):
        _, _, out, _ = self._run(TRANSIENT_READS["connection refused"])
        line = next(line for line in _lines(out)
                    if line.startswith("proof-overdue: DRE-1 · skipped — "))
        self.assertIn("connection refused", line.lower())

    def test_the_skipped_line_names_the_handshake_timeout(self):
        _, _, out, _ = self._run(TRANSIENT_READS["TLS handshake timeout"])
        line = next(line for line in _lines(out)
                    if line.startswith("proof-overdue: DRE-1 · skipped — "))
        self.assertIn("TLS handshake timeout", line)

    def test_the_fault_is_read_from_the_whole_error_not_the_trimmed_one(self):
        _, status, out, _ = self._run("x" * 400 + " connect: connection refused")
        self.assertEqual(0, status, out)
        self.assertNotIn("could not be read", out)

    def test_a_rate_limited_and_a_faulted_card_are_each_named_under_their_own_label(self):
        world = World({"DRE-1": ("In Review", RATE_LIMITED),
                       "DRE-2": ("In Review", RuntimeError(TRANSIENT_READS["HTTP 503"])),
                       "DRE-3": ("In Review", _diag("DRE-3"))})
        status, out = world.run(NOON)
        self.assertEqual(0, status, out)
        note = next(line for line in _lines(out) if line.startswith("proof-overdue: note"))
        self.assertIn(" · not read (rate limit): DRE-1 · not read (server or network "
                      "fault): DRE-2", note)
        self.assertEqual(1, len(world.posted_on("DRE-3")))

    def test_a_lone_faulted_card_leaves_the_newest_open_alert_open(self):
        world = World({"DRE-1": ("In Review", RuntimeError(TRANSIENT_READS["HTTP 502"]))})
        world.open_keys |= {"proof_overdue:bureau-pipeline:2026-10-30",
                            "proof_overdue:bureau-pipeline:2026-10-31"}
        status, out = world.run(NOON)
        self.assertEqual(0, status, out)
        self.assertEqual(["proof_overdue:bureau-pipeline:2026-10-30"], world.resolved)
        self.assertIn("proof-overdue: proof_overdue:bureau-pipeline:2026-10-31 left open — "
                      "1 card(s) not read", _lines(out))

    def test_a_bare_status_number_is_still_red(self):
        # No `HTTP` in front of it: not gh's form of a server error.
        world, status, out, err = self._run("GitHub answered 502")
        self.assertEqual(1, status, out)
        self.assertIn("proof-overdue: DRE-1 · could not be read — GitHub answered 502",
                      _lines(out))
        self.assertIn("ERROR: proof-overdue: DRE-1 could not be read", err)
        self.assertNotIn("server or network fault", out)

    def test_other_errors_stay_red(self):
        for error in ("HTTP 404: Not Found", "HTTP 501: Not Implemented",
                      "HTTP 5000: nothing", "XHTTP 500: not gh's form",
                      "Linear answered 503"):
            with self.subTest(error=error):
                _, status, out, _ = self._run(error)
                self.assertEqual(1, status, out)
                self.assertIn("proof-overdue: DRE-1 · could not be read — ", out)

    def test_the_note_orders_the_unread_labels(self):
        got = sweep_mod.note_line(SLUG, [], [], ["DRE-1"], ["DRE-3"], transient=["DRE-2"])
        self.assertTrue(got.endswith(" · not read (rate limit): DRE-1 · not read (server "
                                     "or network fault): DRE-2 · not read (out of time): "
                                     "DRE-3"), got)
        self.assertNotIn("server or network fault",
                         sweep_mod.note_line(SLUG, [], [], ["DRE-1"], ["DRE-3"]))


class PassingFaultAlertTest(unittest.TestCase):
    """DRE-9550: today's alert raise lost to a passing fault is raised again by
    the next pass, so it is not red; a lost raise the next pass would only
    repeat still is."""

    def _run(self, lost):
        world = World({"DRE-1": ("In Review", _diag("DRE-1"))}, door="down", lost=lost)
        world.open_keys |= {"proof_overdue:bureau-pipeline:2026-10-30",
                            "proof_overdue:bureau-pipeline:2026-10-31"}
        err = io.StringIO()
        with mock.patch.object(sys, "stderr", err):
            status, out = world.run(NOON)
        return world, status, out, err.getvalue()

    def test_a_raise_lost_to_a_passing_fault_is_not_red(self):
        for lost in (("no-token", "minting failed: _ssl.c:980: The handshake operation "
                                  "timed out"),
                     ("timeout", "timed out"),
                     ("unreachable", "ConnectionRefusedError: [Errno 111] Connection refused")):
            with self.subTest(reason=lost[0]):
                world, status, out, err = self._run(lost)
                self.assertEqual(0, status, out + err)
                self.assertNotIn("ERROR:", out + err)
                self.assertIn("proof-overdue: the alert proof_overdue:bureau-pipeline:"
                              f"2026-11-01 was not raised — {lost[0]}; the next pass "
                              "raises it again", _lines(out))
                # The newest open alert stays open; only the older is resolved.
                self.assertEqual(["proof_overdue:bureau-pipeline:2026-10-30"], world.resolved)
                self.assertIn("proof_overdue:bureau-pipeline:2026-10-31", world.open_keys)
                self.assertIn("proof-overdue: proof_overdue:bureau-pipeline:2026-10-31 left "
                              "open — today's alert was not raised", _lines(out))

    def test_a_raise_lost_to_a_fault_the_next_pass_would_repeat_is_red(self):
        for lost in (("http-500", "the console answered 500"),
                     ("malformed", "the 200 was not JSON"),
                     ("no-token", "no ACTIONS_ID_TOKEN_REQUEST_URL — the job does not "
                                  "grant id-token: write"),
                     ("no-token", "the runner's OIDC endpoint answered 500"),
                     ("no-url", "BUREAU_READ_URL is not set"),
                     ("bad-url", "BUREAU_READ_URL must be https"),
                     # A wrong door, not an absent one (DRE-9550 review): a host
                     # that does not resolve, a certificate that does not verify,
                     # an OIDC endpoint that answered no JSON or does not resolve.
                     ("bad-host", "gaierror: [Errno -2] Name or service not known"),
                     ("bad-tls", "SSLCertVerificationError: [SSL: CERTIFICATE_VERIFY_FAILED] "
                                 "certificate verify failed: certificate has expired "
                                 "(_ssl.c:1081)"),
                     ("no-token", "the runner's OIDC endpoint answered no JSON: Expecting "
                                  "value: line 1 column 1 (char 0)"),
                     ("no-token", "the runner's OIDC endpoint names a host that does not "
                                  "resolve: gaierror: [Errno -2] Name or service not known")):
            with self.subTest(lost=lost):
                world, status, out, err = self._run(lost)
                self.assertEqual(1, status, out + err)
                self.assertIn("ERROR: proof-overdue: the alert proof_overdue:bureau-pipeline:"
                              "2026-11-01 was not raised", err)
                self.assertNotIn("the next pass raises it again", out)
                self.assertEqual(["proof_overdue:bureau-pipeline:2026-10-30"], world.resolved)
                self.assertIn("proof_overdue:bureau-pipeline:2026-10-31", world.open_keys)

    def test_a_lost_raise_with_no_reason_is_red(self):
        world, status, out, err = self._run(None)
        self.assertEqual(1, status, out + err)


class ReadingLineTest(unittest.TestCase):
    """DRE-9470: a sweep cut in the middle of a card named nothing, because a
    card's line was printed only once it was read. Each card is named first."""

    def test_each_card_is_named_before_it_is_read(self):
        world = World({"DRE-1": ("In Review", RuntimeError("HTTP 404: Not Found")),
                       "DRE-2": ("In Review", _diag("DRE-2")),
                       "DRE-3": ("In Review", None)})
        _, out = world.run(NOON)
        lines = _lines(out)
        reading = [line for line in lines if line.endswith(" · reading")]
        self.assertEqual(["proof-overdue: DRE-1 · reading", "proof-overdue: DRE-2 · reading",
                          "proof-overdue: DRE-3 · reading"], reading)
        self.assertLess(lines.index("proof-overdue: DRE-1 · reading"),
                        lines.index("proof-overdue: DRE-1 · could not be read — "
                                    "HTTP 404: Not Found"))
        self.assertLess(lines.index("proof-overdue: DRE-1 · could not be read — "
                                    "HTTP 404: Not Found"),
                        lines.index("proof-overdue: DRE-2 · reading"))
        for ident in ("DRE-1", "DRE-2", "DRE-3"):
            with self.subTest(card=ident):
                naming = [line for line in lines if f" {ident} " in line]
                self.assertEqual(f"proof-overdue: {ident} · reading", naming[0])

    def test_a_card_whose_read_never_answers_is_already_named(self):
        world = World({"DRE-1": ("In Review", None)})

        def stuck(card, **_):
            raise KeyboardInterrupt("the step's limit")

        out = io.StringIO()
        with self.assertRaises(KeyboardInterrupt):
            with mock.patch.object(proof_overdue, "reading", stuck), redirect_stdout(out):
                sweep_mod.sweep(SLUG, now=NOON, live=True, linear=world, gh=lambda a: "")
        self.assertEqual("proof-overdue: DRE-1 · reading", _lines(out.getvalue())[-1])

    def test_an_unread_list_names_no_card(self):
        world = World({}, list_error=RuntimeError("Linear answered 500"))
        _, out = world.run(NOON)
        self.assertNotIn("· reading", out)


# --------------------------------------------------------------------------- #
# a repo off the routing rail (DRE-8709)                                       #
# --------------------------------------------------------------------------- #


class OffRailTest(unittest.TestCase):
    """A repo gets the Reconcile stub before its slug joins config/repo-map.json;
    until then this pass skips it, as the main sweep's off-rail phases do."""

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.repo_map = Path(self._dir.name) / "repo-map.json"
        self.repo_map.write_text(json.dumps({SLUG: "dreadnought-foundry/bureau-pipeline"}),
                                 encoding="utf-8")
        self.swept, self.until = [], []
        for patch in (mock.patch.object(proof_overdue, "REPO_MAP", self.repo_map),
                      mock.patch.object(sweep_mod, "sweep",
                                        lambda slug, **kw: self.swept.append(slug)
                                        or self.until.append(kw.get("until")) or 0),
                      mock.patch.dict(os.environ)):
            patch.start()
            self.addCleanup(patch.stop)

    def tearDown(self):
        self._dir.cleanup()

    def _main(self, slug):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), mock.patch.object(sys, "stderr", err):
            status = sweep_mod.main(["--repo", slug])
        return status, out.getvalue(), err.getvalue()

    def test_a_repo_off_the_rail_is_skipped_and_the_step_stays_green(self):
        status, out, err = self._main("not-on-the-rail")
        self.assertEqual(0, status, out + err)
        said = [line for line in _lines(out) if line.startswith("proof-overdue:")]
        self.assertEqual(1, len(said), out)
        self.assertIn("not-on-the-rail", said[0])
        self.assertIn("is not on the routing rail", said[0])
        self.assertNotIn("ERROR:", out + err)
        self.assertEqual([], self.swept)

    def test_a_repo_on_the_rail_is_swept_as_before(self):
        status, out, err = self._main(SLUG)
        self.assertEqual(0, status, out + err)
        self.assertEqual([SLUG], self.swept)
        self.assertEqual([None], self.until)
        self.assertNotIn("routing rail", out)

    def test_the_step_hands_the_sweep_its_deadline(self):
        # DRE-9587: `--until` is the step's `UNTIL`, in epoch seconds.
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), mock.patch.object(sys, "stderr", err):
            status = sweep_mod.main(["--repo", SLUG, "--until", "1796000120"])
        self.assertEqual(0, status, out.getvalue() + err.getvalue())
        self.assertEqual([1796000120], self.until)


# --------------------------------------------------------------------------- #
# the docstring                                                                #
# --------------------------------------------------------------------------- #


class DocstringTest(unittest.TestCase):

    def test_it_says_when_what_and_the_key(self):
        doc = " ".join((sweep_mod.__doc__ or "").split())
        self.assertIn("once per PT day", doc)
        # DRE-9581: the rule is every earlier open alert, never the previous day's alone.
        self.assertIn("at most one", doc)
        self.assertIn("bureau_read.open_alerts", doc)
        self.assertIn("whatever its day", doc)
        self.assertNotIn("resolves the previous day's key", doc)
        self.assertIn("authored_by_pipeline", doc)
        self.assertIn("never comments on a card in `Green Light`", doc)
        self.assertIn("printed on every pass", doc)
        self.assertIn("proof_overdue:<slug>:<YYYY-MM-DD>", doc)

    def test_it_says_how_a_pass_ends_inside_its_time(self):
        # DRE-9587: the read deadline, the reserve, the order, and what still cuts.
        doc = " ".join((sweep_mod.__doc__ or "").split())
        for words in ("--until", "until − RESERVE", "RESERVE", "not read (out of time):",
                      "ended at its time limit · <k> of <n> cards read · <s> s left",
                      "ROTATION_MINUTES", "not told today first", "slot mod n",
                      "With no `--until`", "what still counts as cut",
                      "three passes in a row"):
            with self.subTest(words=words):
                self.assertIn(words, doc)

    def test_it_says_a_passing_fault_is_not_red(self):
        # DRE-9550: the read rule and the alert rule, beside DRE-8696's.
        doc = " ".join((sweep_mod.__doc__ or "").split())
        failures = doc[doc.index("## Failures"):]
        for words in ("DRE-9550", "DRE-8696", "HTTP 500", "connection refused",
                      "TLS handshake timeout", "bare status number",
                      "the next pass raises it again", "minting failed:",
                      "id-token: write", "`bad-host`", "`bad-tls`", "no JSON"):
            with self.subTest(words=words):
                self.assertIn(words, failures)
        note = doc[doc.index("## The note"):doc.index("## A pass inside its time")]
        self.assertIn(" · not read (server or network fault):", note)

    def test_the_step_limits_docstring_says_a_sweep_that_ends_itself_is_not_cut(self):
        import proof_step_limit
        doc = " ".join((proof_step_limit.__doc__ or "").split())
        for words in ("DRE-9587", "ended at its time limit", "its own read deadline",
                      "the act"):
            with self.subTest(words=words):
                self.assertIn(words, doc)

    def test_the_steps_comment_says_it(self):
        lines = WORKFLOW.read_text(encoding="utf-8").splitlines()
        at = lines.index("      - name: Proof overdue")
        start = at
        while lines[start - 1].strip().startswith("#"):
            start -= 1
        comment = " ".join(line.strip().lstrip("#").strip() for line in lines[start:at])
        for words in ("DRE-9587", '--until "$UNTIL"', "ended at its time limit",
                      "still counts as cut"):
            with self.subTest(words=words):
                self.assertIn(words, comment)


# --------------------------------------------------------------------------- #
# the two config entries                                                       #
# --------------------------------------------------------------------------- #


class ConfigTest(unittest.TestCase):

    def test_the_proof_reach_log_line(self):
        doc = json.loads((ROOT / "config" / "proof-reach.json").read_text(encoding="utf-8"))
        entry = next(e for e in doc["log_lines"] if e["tag"] == "proof-overdue:")
        self.assertEqual(("scripts/proof_overdue_sweep.py", "TAG"),
                         (entry["printed_by"], entry["constant"]))
        # DRE-9587: the line a pass that stopped reading for time prints.
        self.assertIn("ended at its time limit", entry["when"])
        self.assertEqual([], proof_reach.check(ROOT))

    def test_the_unconverted_entry(self):
        doc = json.loads((ROOT / "config" / "pipeline-acts.json").read_text(encoding="utf-8"))
        rows = [u for u in doc["unconverted"] if u["file"] == "scripts/proof_overdue_sweep.py"]
        self.assertEqual(1, len(rows))
        self.assertIn(rows[0]["anchor"],
                      (ROOT / "scripts" / "proof_overdue_sweep.py").read_text(encoding="utf-8"))
        self.assertIn("DRE-8626", rows[0]["means"])

    def test_the_act_checks_pass(self):
        for argv in (["scripts/pipeline_act.py", "check"], ["scripts/check_act_receipts.py"]):
            done = subprocess.run([sys.executable, *argv], cwd=ROOT, capture_output=True,
                                  text=True, timeout=120)
            with self.subTest(argv=argv):
                self.assertEqual(0, done.returncode, done.stdout + done.stderr)


# --------------------------------------------------------------------------- #
# the workflow step                                                            #
# --------------------------------------------------------------------------- #


def _steps() -> list:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["sweep"]["steps"]


def _step(name: str) -> dict:
    found = [s for s in _steps() if s.get("name") == name]
    assert len(found) == 1, f"{name!r} is not one step of reconcile.yml"
    return found[0]


_FAKE = """\
import json, os, sys, time
open(os.environ["CALLS"], "a").write(json.dumps([sys.argv[0].rsplit("/", 1)[-1]] + sys.argv[1:]) + "\\n")
print("{line}", flush=True)
time.sleep(float(os.environ.get("{sleep_var}") or 0))
sys.exit(int(os.environ.get("{exit_var}") or 0))
"""

#: The step's one budget for both commands (DRE-9101), and the shortened one
#: the cut tests run it at.
BUDGET = "UNTIL=$(( $(date +%s) + 120 ))"
SHORT = "UNTIL=$(( $(date +%s) + 2 ))"
#: The sweep's argv as `StepRunTest._called` reads it: since DRE-9587 the
#: sweep is handed the step's `UNTIL` as its own deadline.
SWEEP_CALL = ["proof_overdue_sweep.py", "--repo", "widgets", "--until", "UNTIL"]


class StepShapeTest(unittest.TestCase):

    def test_it_runs_after_the_proof_dispatch(self):
        names = [s.get("name") for s in _steps()]
        self.assertIn(STEP, names)
        self.assertLess(names.index(DISPATCH), names.index(STEP))
        # Right after the dispatch's own pair: the record close stays beside it.
        self.assertEqual(names.index("Close proof records that cannot merge") + 1,
                         names.index(STEP))

    def test_it_runs_under_the_dispatchs_gate(self):
        self.assertEqual(_step(DISPATCH)["if"], _step(STEP)["if"])

    def test_it_carries_the_dispatchs_tokens_key_and_switch(self):
        env, dispatch = _step(STEP)["env"], _step(DISPATCH)["env"]
        for name in ("GH_TOKEN", "GH_READ_TOKEN", "LINEAR_API_KEY", "REPO",
                     "PROOF_DISPATCH_LIVE", "BUREAU_READ", "BUREAU_PIPELINE_REF"):
            with self.subTest(name=name):
                self.assertEqual(dispatch[name], env[name])

    def test_it_asks_for_the_stub_as_the_dispatch_does(self):
        def check(run):
            return [line.strip() for line in run.splitlines()
                    if line.strip().startswith("if [ ! -f ")]
        self.assertEqual(check(_step(DISPATCH)["run"]), check(_step(STEP)["run"]))


class StepRunTest(unittest.TestCase):

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.tmp = Path(self._dir.name)
        self.scripts = self.tmp / ".bureau-pipeline" / "scripts"
        self.scripts.mkdir(parents=True)
        (self.scripts / "proof_overdue_sweep.py").write_text(_FAKE.format(
            line="proof-overdue: note · widgets · 1 proof record(s) older than 7 days · "
                 "oldest DRE-1 (9.0 days, class=date)", exit_var="SWEEP_EXIT",
            sleep_var="SWEEP_SLEEP"), encoding="utf-8")
        shutil.copy(ROOT / "scripts" / "proof_step_limit.py",
                    self.scripts / "proof_step_limit.py")
        (self.tmp / ".github" / "workflows").mkdir(parents=True)
        self.calls = self.tmp / "calls.jsonl"
        self.summary = self.tmp / "summary.md"

    def tearDown(self):
        self._dir.cleanup()

    def _ship_act(self):
        (self.scripts / "proof_overdue_act.py").write_text(_FAKE.format(
            line="proof-overdue-act: acted", exit_var="ACT_EXIT", sleep_var="ACT_SLEEP"),
            encoding="utf-8")

    def _run(self, *, stub=True, sweep_exit=0, act_exit=0, sweep_sleep=0, act_sleep=0,
             short=False):
        run = _step(STEP)["run"]
        if short:
            self.assertIn(BUDGET, run)
            run = run.replace(BUDGET, SHORT)
        if stub:
            (self.tmp / STUBS[0]).write_text("name: proof\n", encoding="utf-8")
        env = {"PATH": os.environ["PATH"], "HOME": os.environ.get("HOME", str(self.tmp)),
               "CALLS": str(self.calls), "GITHUB_STEP_SUMMARY": str(self.summary),
               "GITHUB_REPOSITORY": "acme/Widgets", "REPO": "acme/Widgets",
               "SWEEP_EXIT": str(sweep_exit), "ACT_EXIT": str(act_exit),
               "SWEEP_SLEEP": str(sweep_sleep), "ACT_SLEEP": str(act_sleep)}
        return subprocess.run(["bash", "-e", "-c", run], cwd=self.tmp,
                              env=env, capture_output=True, text=True, timeout=60)

    def _called(self):
        """Each call's argv, the epoch seconds after `--until` read as `UNTIL`."""
        if not self.calls.exists():
            return []
        calls = [json.loads(line) for line in self.calls.read_text().splitlines() if line]
        for argv in calls:
            if "--until" in argv:
                at = argv.index("--until") + 1
                self.assertRegex(argv[at], r"^\d+$")
                argv[at] = "UNTIL"
        return calls

    def test_with_no_stub_it_reads_nothing(self):
        self._ship_act()
        done = self._run(stub=False)
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        self.assertEqual([], self._called())
        self.assertIn("proof-overdue: no proof-run stub in this repository", done.stdout)

    def test_without_the_action_step_it_says_so_and_runs_the_sweep(self):
        done = self._run()
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        self.assertEqual([SWEEP_CALL], self._called())
        self.assertIn("proof-overdue: action step not shipped yet", done.stdout)
        self.assertIn("proof-overdue: note · widgets", self.summary.read_text(encoding="utf-8"))

    def test_with_the_action_step_it_runs_it_after_the_sweep(self):
        self._ship_act()
        done = self._run()
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        self.assertEqual([SWEEP_CALL,
                          ["proof_overdue_act.py"]], self._called())
        self.assertNotIn("not shipped yet", done.stdout)

    def test_a_failed_sweep_still_runs_the_action_and_turns_the_step_red(self):
        self._ship_act()
        done = self._run(sweep_exit=1)
        self.assertNotEqual(0, done.returncode)
        self.assertEqual(2, len(self._called()))

    def test_a_failed_action_turns_the_step_red(self):
        self._ship_act()
        done = self._run(act_exit=3)
        self.assertNotEqual(0, done.returncode)
        self.assertEqual(2, len(self._called()))

    def test_both_commands_run_through_the_limit_on_one_budget(self):
        run = _step(STEP)["run"]
        self.assertEqual(1, run.count(BUDGET))
        for part, script in (("sweep", 'proof_overdue_sweep.py --repo "$REPO_SLUG" '
                                       '--until "$UNTIL"'),
                             ("act", "proof_overdue_act.py")):
            with self.subTest(script=script):
                self.assertIn('python3 .bureau-pipeline/scripts/proof_step_limit.py run '
                              f'--step "Proof overdue / {part}" --until "$UNTIL" -- '
                              f"python3 .bureau-pipeline/scripts/{script}", run)

    def test_a_sweep_past_the_budget_is_cut_the_act_is_not_started_and_the_step_is_green(self):
        self._ship_act()
        done = self._run(sweep_sleep=30, short=True)
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        self.assertEqual([SWEEP_CALL], self._called())
        text = self.summary.read_text(encoding="utf-8")
        # `date +%s` truncates, so the script reads 1 to 2 s left of the
        # shortened budget: `limit=1s` when its clock read crosses a second.
        self.assertRegex(text, r'proof-step-limit: cut step="Proof overdue / sweep" limit=[12]s')
        self.assertIn('proof-step-limit: cut step="Proof overdue / act" limit=0s', text)

    def test_the_act_runs_in_what_the_sweep_left_and_is_cut_there(self):
        self._ship_act()
        done = self._run(act_sleep=30, short=True)
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        self.assertEqual(2, len(self._called()))
        text = self.summary.read_text(encoding="utf-8")
        self.assertNotIn('step="Proof overdue / sweep"', text)
        self.assertRegex(text, r'proof-step-limit: cut step="Proof overdue / act" limit=[12]s')

    def _sweep_reads(self, *cards):
        lines = "\\n".join(f"proof-overdue: {card} · reading" for card in cards)
        (self.scripts / "proof_overdue_sweep.py").write_text(_FAKE.format(
            line=lines, exit_var="SWEEP_EXIT", sleep_var="SWEEP_SLEEP"), encoding="utf-8")

    def test_a_cut_sweep_names_the_card_it_was_reading_in_the_summary(self):
        """DRE-9470: the summary of a cut pass lifts the log's last `reading`
        line, so it names the card the sweep was stopped on."""
        self._ship_act()
        self._sweep_reads("DRE-8632", "DRE-8638")
        done = self._run(sweep_sleep=30, short=True)
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        text = self.summary.read_text(encoding="utf-8")
        self.assertIn("proof-step-limit: cut", text)
        self.assertIn("proof-overdue: DRE-8638 · reading", text)
        self.assertNotIn("proof-overdue: DRE-8632 · reading", text)

    def test_a_pass_that_ends_by_itself_lifts_no_reading_line(self):
        self._ship_act()
        self._sweep_reads("DRE-8632", "DRE-8638")
        done = self._run()
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        text = self.summary.read_text(encoding="utf-8")
        self.assertNotIn("proof-step-limit: cut", text)
        self.assertNotIn("· reading", text)

    def test_a_sweep_that_stops_reading_for_time_lifts_its_line_and_is_not_cut(self):
        """DRE-9587: a sweep that ends at its own read deadline is not a cut,
        and the summary carries its `ended at its time limit` line."""
        self._ship_act()
        ended = "proof-overdue: ended at its time limit · 7 of 22 cards read · 31 s left"
        (self.scripts / "proof_overdue_sweep.py").write_text(_FAKE.format(
            line="proof-overdue: DRE-8632 · reading\\n" + ended, exit_var="SWEEP_EXIT",
            sleep_var="SWEEP_SLEEP"), encoding="utf-8")
        done = self._run()
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        text = self.summary.read_text(encoding="utf-8")
        self.assertIn(ended, text.splitlines())
        self.assertNotIn("proof-step-limit: cut", text)
        self.assertNotIn("· reading", text)

    def test_a_failed_sweep_inside_the_budget_stays_red(self):
        self._ship_act()
        done = self._run(sweep_exit=1, short=True)
        self.assertEqual(1, done.returncode)
        self.assertNotIn("proof-step-limit: cut", self.summary.read_text(encoding="utf-8"))


# --------------------------------------------------------------------------- #
# the pass ends by itself inside its time (DRE-9587)                           #
# --------------------------------------------------------------------------- #

#: The fake clock's start, in epoch seconds.
START = 1_796_000_000.0
#: 2026-12-02 11:36 AM PT: agent-bureau's Reconcile run 46953497000.
RUN_46953497000 = _pt(2026, 12, 2, 11, 36, -8)
#: The 17 cards that run read, in its order, and each card's seconds: the
#: first twelve at the top of their logged 2 to 9, DRE-9036 seen past 16.
REPLAYED = (("DRE-6008", 9), ("DRE-7329", 9), ("DRE-8228", 9), ("DRE-8310", 9),
            ("DRE-8311", 9), ("DRE-8312", 9), ("DRE-8313", 9), ("DRE-8415", 9),
            ("DRE-8432", 9), ("DRE-8529", 9), ("DRE-8556", 9), ("DRE-8624", 9),
            ("DRE-8657", 8), ("DRE-8673", 11), ("DRE-8677", 16), ("DRE-8836", 29),
            ("DRE-9036", 30))
ENDED = "proof-overdue: ended at its time limit · "


class ClockWorld(World):
    """`World` on a fake clock. Each card's read takes `costs[card]` seconds;
    a read the read deadline falls inside moves the clock to the deadline and
    is stopped there, as the sweep's timer stops a real one. A thread read
    and every write take no time. `thread` serves the comments posted so far,
    as Linear's nodes, and the card's read asks for it as `gather` does."""

    def __init__(self, cards, costs, *, until_in=120.0, **kw):
        super().__init__(cards, **kw)
        self.costs = dict(costs)
        self.until_in = until_in
        self.reset()

    def reset(self, until_in=None):
        """A fresh pass: the clock at START and the deadline `until_in` away."""
        self.clock = START
        self.until = START + (self.until_in if until_in is None else until_in)
        self.spans, self.events, self.thread_reads = [], [], []
        self.read = []

    @property
    def deadline(self):
        return self.until - sweep_mod.RESERVE

    def time(self):
        return self.clock

    def thread(self, ident):
        self.thread_reads.append(ident)
        self.events.append(("thread", ident))
        return ([{"body": r["body"],
                  "user": {"id": "pipeline" if r.get("authored_by_pipeline") else "someone"}}
                 for r in self.threads.get(ident, [])], "pipeline")

    def reading(self, card, *, now, gh=None, linear=None):
        start = self.clock
        assert start < self.deadline, f"{card} started at the read deadline"
        self.events.append(("card", card))
        linear.thread(card)
        end = start + self.costs[card]
        if end > self.deadline:
            self.clock = self.deadline
            self.spans.append((card, start, self.clock))
            raise sweep_mod.OutOfTime()
        self.clock = end
        self.spans.append((card, start, end))
        return super().reading(card, now=now, gh=gh, linear=linear)

    def run(self, now, *, live=True, **kw):
        kw.setdefault("until", self.until)
        kw.setdefault("clock", self.time)
        return super().run(now, live=live, **kw)

    def told_on(self, card, day):
        return [b for b in self.posted_on(card) if b.startswith(f"{sweep_mod.MARK} {day} ")]


def _overdue(numbers, lane="In Review"):
    return {f"DRE-{n}": (lane, _diag(f"DRE-{n}", age=10.0)) for n in numbers}


def _note(out):
    return next(line for line in _lines(out) if line.startswith("proof-overdue: note"))


def _slot_time(slot):
    """The start of a 15-minute slot of 2026-12-02, Pacific."""
    return _pt(2026, 12, 2, 0, 0, -8) + timedelta(minutes=15 * slot)


class EndsInsideItsTimeTest(unittest.TestCase):
    """DRE-9587: agent-bureau's pass was cut at its 120 s limit on 12 of its
    last 12 full passes, always on the same card, and a cut pass wrote
    nothing. With `--until` the pass stops reading in time and writes."""

    def test_twenty_cards_at_ten_seconds_end_before_the_deadline_and_write(self):
        cards = _overdue(range(9001, 9021))
        world = ClockWorld(cards, {c: 10 for c in cards})
        with mock.patch.object(sweep_mod, "_alert", wraps=sweep_mod._alert) as alert:
            status, out = world.run(RUN_46953497000)
        self.assertEqual(0, status, out)
        self.assertLess(world.clock, world.until)
        self.assertEqual(1, alert.call_count)
        lines = _lines(out)
        note = _note(out)
        read = world.read
        unread = sorted(set(cards) - set(read), key=lambda c: int(c.split("-")[1]))
        self.assertTrue(read and unread, out)
        self.assertIn(f"· {len(read)} proof record(s) older than 7 days", note)
        self.assertTrue(note.endswith(" · not read (out of time): " + ", ".join(unread)), note)
        ended = (f"{ENDED}{len(read)} of 20 cards read · "
                 f"{int(world.until - world.clock)} s left")
        self.assertIn(ended, lines)
        self.assertLess(lines.index(note), lines.index(ended))
        self.assertGreaterEqual(world.until - world.clock, sweep_mod.RESERVE)
        self.assertEqual(sorted(read), sorted(c for c, _ in world.posted))
        self.assertEqual([sweep_mod.note_key(SLUG, "2026-12-02")], [k for k, _ in world.raised])
        self.assertIn("not read (out of time): ", world.raised[0][1]["body"])

    def test_the_replay_of_run_46953497000(self):
        costs = dict(REPLAYED) | {f"DRE-{n}": 9 for n in range(9100, 9105)}
        cards = {c: ("In Review", _diag(c, age=10.0)) for c in costs}
        world = ClockWorld(cards, costs, slug="agent-bureau")
        status, out = world.run(RUN_46953497000)
        self.assertEqual(0, status, out)
        self.assertLess(len(world.read), 17, out)
        for card, start, end in world.spans:
            with self.subTest(card=card):
                self.assertLess(start, world.deadline)
                self.assertLessEqual(end, world.until - sweep_mod.RESERVE)
        self.assertEqual(sorted(world.read), sorted(c for c, _ in world.posted))
        self.assertEqual([sweep_mod.note_key("agent-bureau", "2026-12-02")],
                         [k for k, _ in world.raised])
        self.assertGreaterEqual(world.until - world.clock, sweep_mod.RESERVE)
        self.assertIn(f"{ENDED}{len(world.read)} of 22 cards read · ", out)

    def test_a_slow_card_started_just_before_the_read_deadline_is_stopped_there(self):
        cards = _overdue(range(9001, 9004))
        world = ClockWorld(cards, {"DRE-9001": 65, "DRE-9002": 29, "DRE-9003": 1})
        status, out = world.run(_slot_time(0))
        self.assertEqual(0, status, out)
        self.assertEqual(["DRE-9001"], world.read)
        stopped = world.spans[1]
        self.assertEqual(("DRE-9002", START + 65, world.deadline), stopped)
        self.assertIn("not read (out of time): DRE-9002, DRE-9003", _note(out))

    def test_a_real_read_running_at_the_read_deadline_is_stopped_and_its_child_with_it(self):
        world = World(_overdue((9001,)))
        pidfile = Path(tempfile.mkdtemp()) / "pid"
        self.addCleanup(shutil.rmtree, pidfile.parent, True)

        def slow(card, **_):
            subprocess.run(["sh", "-c", f'echo $$ > "{pidfile}"; exec sleep 30'], check=False)
            return None
        world.reading = slow
        began = time.monotonic()
        status, out = world.run(NOON, until=time.time() + sweep_mod.RESERVE + 1)
        took = time.monotonic() - began
        self.assertLess(took, 3, out)
        self.assertEqual(0, status, out)
        self.assertIn("not read (out of time): DRE-9001", _note(out))
        pid = int(pidfile.read_text().strip())
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)

    def test_each_thread_is_read_at_most_once_and_before_the_first_card(self):
        cards = _overdue(range(9001, 9021))
        for slot in (0, 7, 46, 95):
            world = ClockWorld(cards, {c: 10 for c in cards})
            with self.subTest(slot=slot):
                world.run(_slot_time(slot))
                self.assertEqual(sorted(cards), sorted(world.thread_reads))
                first_card = next(i for i, (kind, _) in enumerate(world.events)
                                  if kind == "card")
                self.assertEqual(20, first_card, world.events[:25])
                self.assertTrue(all(kind == "card" for kind, _ in world.events[first_card:]))

    def test_the_next_pass_reads_every_card_the_first_did_not_reach_first(self):
        cards = _overdue(range(9001, 9021))
        world = ClockWorld(cards, {c: 10 for c in cards})
        world.run(_slot_time(46))
        told = set(world.read)
        self.assertTrue(told and len(told) < 20)
        world.reset(until_in=400)   # long enough to read every card
        world.run(_slot_time(47))
        self.assertEqual(20, len(world.read), world.read)
        last_untold = max(i for i, c in enumerate(world.read) if c not in told)
        first_told = min(i for i, c in enumerate(world.read) if c in told)
        self.assertLess(last_untold, first_told, world.read)

    def test_the_order_turns_so_cards_never_told_do_not_hold_the_first_places(self):
        cards = {f"DRE-{n}": ("In Review", None) for n in range(9001, 9009)}
        cards |= _overdue((9009, 9010), lane="Green Light")
        cards |= _overdue(range(9011, 9021))
        world = ClockWorld(cards, {c: 20 for c in cards})
        for slot in range(40, 60):
            world.reset()
            world.run(_slot_time(slot))
            self.assertLessEqual(len(world.read), 3)
        for n in range(9001, 9021):
            card = f"DRE-{n}"
            with self.subTest(card=card):
                self.assertEqual(1 if n >= 9011 else 0,
                                 len(world.told_on(card, "2026-12-02")))
                self.assertEqual(len(world.told_on(card, "2026-12-02")),
                                 len(world.posted_on(card)))

    def test_enough_passes_tell_every_card_once(self):
        cards = _overdue(range(9001, 9021))
        world = ClockWorld(cards, {c: 10 for c in cards})
        for slot in range(60, 70):
            world.reset()
            world.run(_slot_time(slot))
        for card in cards:
            with self.subTest(card=card):
                self.assertEqual(1, len(world.told_on(card, "2026-12-02")))
                self.assertEqual(1, len(world.posted_on(card)))

    def test_nothing_overdue_read_and_cards_unread_for_time_raise_and_resolve_nothing(self):
        cards = {f"DRE-{n}": ("In Review", None) for n in range(9001, 9021)}
        world = ClockWorld(cards, {c: 10 for c in cards})
        yesterday = sweep_mod.note_key(SLUG, "2026-12-01")
        world.open_keys.add(yesterday)
        status, out = world.run(_slot_time(46))
        self.assertEqual(0, status, out)
        self.assertEqual([], world.raised)
        self.assertEqual([], world.resolved)
        self.assertEqual({yesterday}, world.open_keys)
        self.assertIn("· 0 proof record(s) older than 7 days · oldest none", _note(out))
        self.assertIn("not read (out of time): ", _note(out))

    def test_a_thread_read_stopped_at_the_deadline_reads_no_card(self):
        cards = _overdue(range(9001, 9006))
        world = ClockWorld(cards, {c: 1 for c in cards})
        calls = []

        def stuck(ident):
            calls.append(ident)
            if len(calls) == 3:
                world.clock = world.deadline
                raise sweep_mod.OutOfTime()
            return [], "pipeline"
        world.thread = stuck
        status, out = world.run(_slot_time(0))
        self.assertEqual(0, status, out)
        self.assertEqual([], world.read)
        self.assertNotIn("· reading", out)
        self.assertIn("not read (out of time): " + ", ".join(sorted(cards)), _note(out))
        self.assertIn(f"{ENDED}0 of 5 cards read · ", out)

    def test_the_constants(self):
        self.assertEqual(45, sweep_mod.RESERVE)
        self.assertEqual(15, sweep_mod.ROTATION_MINUTES)
        self.assertTrue(issubclass(sweep_mod.OutOfTime, BaseException))
        # A broad `except Exception` in a reader never swallows the stop.
        self.assertFalse(issubclass(sweep_mod.OutOfTime, Exception))


class NoDeadlineTest(unittest.TestCase):
    """DRE-9587: with no `--until` the pass is byte for byte main's."""

    BOARD = {"DRE-8101": ("In Review", _diag("DRE-8101", age=15.0)),
             "DRE-7934": ("Green Light", _diag("DRE-7934", age=40.0)),
             "DRE-9000": ("In Review", RATE_LIMITED),
             "DRE-6008": ("In Review", None),
             "DRE-8800": ("In Review", _diag("DRE-8800", age=9.0, cls="date",
                                             waits_on="2026-12-09T00:00:00Z"))}
    OUT = (
        "proof-overdue: PROOF_DISPATCH_LIVE is true — live; PT day 2026-12-02\n"
        "proof-overdue: DRE-8101 · reading\n"
        "proof-overdue: DRE-7934 · reading\n"
        "proof-overdue: DRE-9000 · reading\n"
        "proof-overdue: DRE-9000 · skipped — GitHub refused the read for its rate limit; "
        "it is read on the next pass\n"
        "proof-overdue: DRE-6008 · reading\n"
        "proof-overdue: DRE-8800 · reading\n"
        "proof-overdue: DRE-7934 · in Green Light — counted in the note, nothing posted\n"
        "proof-overdue: DRE-8101 · told — ⏳ proof-overdue: 2026-12-02 · class=release · "
        "action=rerun-on-release · waits-on=DRE-7001 · age=15.0d\n"
        "proof-overdue: DRE-8800 · told — ⏳ proof-overdue: 2026-12-02 · class=date · "
        "action=rerun-on-date · waits-on=2026-12-09T00:00:00Z · age=9.0d\n"
        "proof-overdue: note · bureau-pipeline · 3 proof record(s) older than 7 days · "
        "oldest DRE-7934 (40.0 days, class=release) · in Green Light: DRE-7934 · "
        "not read (rate limit): DRE-9000\n"
        "proof-overdue: github-reads 0 on GH_READ_TOKEN\n")

    def test_the_output_and_the_order_of_reads_are_mains(self):
        world = World(self.BOARD)
        threads = []
        world.thread = lambda ident: threads.append(ident) or ([], "pipeline")
        world.open_keys.add("proof_overdue:bureau-pipeline:2026-12-01")
        with mock.patch.dict(os.environ, {"GH_READ_TOKEN": "pool"}), \
                mock.patch("signal.setitimer") as timer:
            status, out = world.run(DEC_2)
        self.assertEqual(0, status)
        self.assertEqual(self.OUT, out)
        self.assertEqual(list(self.BOARD), world.read)
        self.assertEqual([], threads)
        timer.assert_not_called()


if __name__ == "__main__":
    unittest.main()


# --------------------------------------------------------------------------- #
# the token the reads go out on, and what a pass spent (DRE-9506)              #
# --------------------------------------------------------------------------- #

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_proof_overdue as tpo  # noqa: E402

READS_ON_POOL = f"{sweep_mod.TAG} github-reads {{n}} on GH_READ_TOKEN"
READS_ON_MAIN = f"{sweep_mod.TAG} github-reads {{n}} on GH_TOKEN (GH_READ_TOKEN unset)"


class Board:
    """Linear for the pass, with the card in `tpo.SiblingLinear`'s shape; no
    door reads, and the once-a-day thread read answered empty."""

    def __init__(self, cards=("DRE-9000",), *, list_error=None):
        self.inner = tpo.SiblingLinear({c: tpo._thread() for c in cards})
        self.list_error = list_error

    def proofs(self, slug):
        if self.list_error:
            raise self.list_error
        return self.inner.proofs(slug)

    def card(self, ident):
        return self.inner.card(ident)

    def thread(self, ident):
        return self.inner.thread(ident)

    def states(self, ids):
        return self.inner.states(ids)


def _pass(monkeypatch, capsys, board, gh=None):
    monkeypatch.setattr(linear_ops, "comment_records", lambda *a, **k: [])
    monkeypatch.setattr(bureau_read, "open_alerts",
                        lambda: {"schema": bureau_read.SCHEMA, "alerts": []})
    code = sweep_mod.sweep("agent-bureau", now=tpo.NOW, live=False, linear=board, gh=gh)
    return code, capsys.readouterr().out.splitlines()


@pytest.mark.parametrize("branch", [True, False])
def test_the_pass_reads_github_on_the_read_token(monkeypatch, capsys, branch):
    """One open PROOF card with a record branch — and one that never ran,
    whose release is read: every `gh` read on `GH_READ_TOKEN`, and the
    closing line counts each process, a 404 included."""
    tpo.tokens(monkeypatch)
    started = tpo.processes(monkeypatch, tpo.ReleaseGitHub(tpo.RECORD, branch=branch))
    code, lines = _pass(monkeypatch, capsys, Board())
    assert code == 0, lines
    assert started.started and started.tokens() == {tpo.READ_TOKEN}, started.started
    assert started.read("pr list") and started.read("/git/ref/heads/")
    assert started.read("/contents/") if branch else started.read("release.json")
    assert any(line.startswith(f"{sweep_mod.TAG} note · agent-bureau · 1 ") for line in lines)
    assert lines[-1] == READS_ON_POOL.format(n=len(started.started)), lines


def test_with_no_read_token_the_pass_reads_as_gh_token_and_says_so(monkeypatch, capsys):
    tpo.tokens(monkeypatch, read=False)
    started = tpo.processes(monkeypatch, tpo.RecordingGitHub(tpo.RECORD))
    code, lines = _pass(monkeypatch, capsys, Board())
    assert code == 0, lines
    assert started.started and started.tokens() == {tpo.MAIN_TOKEN}, started.started
    assert lines[-1] == READS_ON_MAIN.format(n=len(started.started)), lines


def test_a_read_refused_for_the_rate_limit_is_started_once_and_skipped(monkeypatch, capsys):
    tpo.tokens(monkeypatch)

    def refuse(args):
        raise RuntimeError(tpo.RATE_LIMITED)
    started = tpo.processes(monkeypatch, refuse)
    code, lines = _pass(monkeypatch, capsys, Board())
    assert code == 0, lines
    assert len(started.started) == 1, started.started
    assert started.tokens() == {tpo.READ_TOKEN}
    assert (f"{sweep_mod.TAG} DRE-9000 · skipped — GitHub refused the read for its rate "
            "limit; it is read on the next pass") in lines, lines
    assert lines[-1] == READS_ON_POOL.format(n=1), lines


def test_a_pass_that_cannot_list_its_cards_closes_with_no_reads(monkeypatch, capsys):
    tpo.tokens(monkeypatch)
    started = tpo.processes(monkeypatch, tpo.RecordingGitHub(tpo.RECORD))
    code, lines = _pass(monkeypatch, capsys, Board(list_error=RuntimeError("Linear answered 503")))
    assert code == 1 and started.started == []
    assert lines[-1] == READS_ON_POOL.format(n=0), lines


def test_a_gh_handed_in_is_counted_through_a_wrapper(monkeypatch, capsys):
    tpo.tokens(monkeypatch)
    gh = tpo.ReleaseGitHub(tpo.RECORD, branch=False)
    code, lines = _pass(monkeypatch, capsys, Board(("DRE-9000", "DRE-9001")), gh=gh)
    assert code == 0, lines
    assert len(gh.calls) > 2
    assert lines[-1] == READS_ON_POOL.format(n=len(gh.calls)), lines


def test_the_closing_line_names_the_token_never_the_bot():
    doc = " ".join((sweep_mod.__doc__ or "").split())
    for words in ("github-reads <n> on", "GH_READ_TOKEN", "GH_TOKEN (GH_READ_TOKEN unset)",
                  "selected slot", "not the bot"):
        assert words in doc, words
    source = Path(sweep_mod.__file__).read_text(encoding="utf-8")
    assert "read pool" not in source.split('"""', 2)[2].lower()
