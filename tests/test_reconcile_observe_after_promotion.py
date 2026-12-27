"""A Queued card whose `Observe after:` time has not come stays in Queued (DRE-9882).

THE HOLE. `promote_ready` carried a card to Hand-work the moment its blockers
closed, and never read its `Observe after:` line. On the 2026-12-08 board,
three proofs — DRE-9686 (`… — 21 days after release`), DRE-9305 (`… — 4 days
after release`) and DRE-9699 (`… — next Sunday 06:00 PT after release`) — sat
in Hand-work for days, with nothing anyone could do until their date. The
proof dispatcher already read the line (condition 8, DRE-8439) and held the
proof run; promotion did not, so the lane count rose on cards no person could
act on.

WHAT IS UNDER TEST, and every one of these fails before the fix:

  * a Queued PROOF whose blockers are Done and whose `Observe after:` time is
    a day away stays in Queued: one `🧾 promotion-wait: observe-after` comment
    naming the time in PT, never twice, and a log line that says why;
  * a pass at that time promotes it to Hand-work as before, and the
    dispatcher's condition 8 passes on that same pass, read off the same card;
  * an operator card (`operator-step`, `no-code`) with a `21 days after
    release` line is held until 21 days after its epic's newest build merge;
  * a card with no line is promoted exactly as before;
  * a line that does not parse is promoted as before and gets the
    dispatcher's own `MALFORMED_COMMENT` once;
  * a release the pass could not read leaves the card in Queued for the next
    sweep, never promotes it: a read that failed (recorded on the run's
    ledgers), a build merge time that cannot be read (told once with
    `RELEASE_UNREAD_COMMENT`), and an epic with no build merge on this repo
    yet, whose time therefore cannot have come — told once on the card as
    `🧾 promotion-wait: observe-after-release`, because that one does not
    clear on the next sweep;
  * the release is read once per epic per pass, however many of its cards
    wait on it;
  * a held card raises no stall, idle-board or proof-waiting alarm;
  * the release time is read the way the dispatcher reads it: the newest
    `mergedAt` among the epic's finished, merged, non-proof build cards on
    this repo (`reconcile.build_merges`).

Run: python3 -m pytest tests/test_reconcile_observe_after_promotion.py -v
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")
os.environ.setdefault("REPO_SLUG", "bureau-pipeline")

import promotion_stall  # noqa: E402
import promotion_wait  # noqa: E402
import proof_dispatch  # noqa: E402
import reconcile  # noqa: E402
import routing_verdict  # noqa: E402
import spoken_thread  # noqa: E402

PT = ZoneInfo("America/Los_Angeles")
EPIC = "DRE-3300"
PROOF = "DRE-9686"
OPERATOR_CARD = "DRE-9760"
GREEN_LIGHT = "2026-08-01T00:00:00.000Z"
CREATED = "2026-07-01T00:00:00.000Z"

OPERATOR = routing_verdict.verdict_comment("OPERATOR", "a person reads a live number")
FLEET = routing_verdict.verdict_comment("FLEET", "the acceptance criteria are unit-testable")

#: The epic's newest build merge — the release time a relative line counts from.
RELEASED = datetime(2026, 12, 7, 12, 0, tzinfo=PT)
MERGES = {"DRE-9001": "2026-12-06T10:00:00-08:00",
          "DRE-9002": RELEASED.isoformat()}

ONE_DAY_AWAY = datetime(2026, 12, 9, 12, 0, tzinfo=PT)
AT_LINE = "Observe after: 2026-12-09 12:00 PT"
DAYS_LINE = ("Observe after: the effort sweep's census window closes — "
             "21 days after release")
BAD_LINE = "Observe after: soon"
KEY = "🧾 promotion-wait: observe-after —"
RELEASE_KEY = "🧾 promotion-wait: observe-after-release —"


def pt(when: datetime) -> str:
    """The time as a person reads it, the dispatcher's own rendering."""
    return spoken_thread.pacific_label(when.isoformat())


def _card(identifier=PROOF, *, title="PROOF: the planner states each rule once",
          description=AT_LINE, verdict=OPERATOR,
          labels=("repo:bureau-pipeline", "no-code"), window=()):
    body = f"What it proves.\n\n**Observe after**\n\n{description}\n" if description else (
        "What it proves.")
    return {
        "id": f"uuid-{identifier}",
        "identifier": identifier,
        "title": title,
        "description": body,
        "createdAt": CREATED,
        "parent": {"identifier": EPIC, "state": {"name": "In Progress"}},
        "labels": {"nodes": [{"name": name} for name in labels]},
        "comments": {"nodes": [{"body": b} for b in ([verdict] if verdict else [])]
                     + [{"body": b, "createdAt": at} for b, at in window]},
        "inverseRelations": {"nodes": [
            {"type": "blocks", "issue": {"identifier": "DRE-9002",
                                         "state": {"name": "Done"}}}]},
    }


class _Clock(datetime):
    at: datetime = ONE_DAY_AWAY

    @classmethod
    def now(cls, tz=None):
        return cls.at.astimezone(tz or timezone.utc)


class _Board:
    """`reconcile.promote_ready` over a Queued roster with every gate not
    under test held open — the shape of `tests/test_operator_card_promotion.py`
    — and the epic's build merges served by `build_merges`."""

    def __init__(self, *cards, merges=None):
        self.cards = list(cards)
        self.merges = (merges if isinstance(merges, Exception)
                       else dict(MERGES if merges is None else merges))
        self.posted: list[tuple[str, str]] = []
        self.moved: list[tuple[str, str]] = []
        self.asked_merges: list[str] = []

    def _merges(self, card):
        self.asked_merges.append(card["identifier"])
        if isinstance(self.merges, Exception):
            raise self.merges
        return dict(self.merges)

    def promote(self, when: datetime, active_count: int = 0, *,
                first_seen: str | None = None) -> int:
        _Clock.at = when
        with patch.object(reconcile, "REPO_SLUG", "bureau-pipeline"), patch.object(
            reconcile, "datetime", _Clock
        ), patch.object(
            reconcile, "backlog_children", return_value=self.cards
        ), patch.object(
            reconcile, "epic_blockers_unmet", return_value=False
        ), patch.object(
            reconcile.mid_epic, "last_green_light", return_value=GREEN_LIGHT
        ), patch.object(
            reconcile, "epic_thread", return_value=[]
        ), patch.object(
            reconcile.plan_critic, "promotion_refusal", return_value=None
        ), patch.object(
            reconcile.routing_verdict, "lane_moves", return_value=[]
        ), patch.object(
            reconcile, "build_merges", side_effect=self._merges
        ), patch.object(
            reconcile.linear_ops, "cmd_advance",
            side_effect=lambda i, to, frm: self.moved.append((i, to)),
        ), patch.object(
            reconcile.linear_ops, "add_label", return_value=None
        ), patch.object(
            reconcile.linear_ops, "cmd_comment",
            side_effect=lambda i, b: self.posted.append((i, b)),
        ), patch.object(
            reconcile.linear_ops, "first_comment_at", return_value=first_seen
        ), patch.object(
            reconcile.linear_ops, "count_comments",
            side_effect=lambda i, needle, **kw: sum(
                1 for pi, pb in self.posted if pi == i and needle in pb) + sum(
                1 for c in self.cards if c["identifier"] == i
                for n in c["comments"]["nodes"] if needle in (n.get("body") or "")),
        ):
            return reconcile.promote_ready(active_count=active_count)

    def on(self, identifier=PROOF) -> list[str]:
        return [b for i, b in self.posted if i == identifier]

    def waits(self, identifier=PROOF) -> list[str]:
        return [b for b in self.on(identifier) if b.startswith(KEY)]

    def no_release(self, identifier=PROOF) -> list[str]:
        return [b for b in self.on(identifier) if b.startswith(RELEASE_KEY)]

    def says_why(self, identifier=PROOF) -> list[str]:
        """The comments on the card whose first line opens with an entry of
        `promotion_wait.SAYS_WHY` — the sweep's answer for why it waits."""
        return [b for b in self.on(identifier)
                if any(b.splitlines()[0].startswith(o) for o in promotion_wait.SAYS_WHY)]


@pytest.fixture(autouse=True)
def _clear():
    ledgers = (reconcile._write_failures, reconcile._read_failures,
               reconcile._degraded, reconcile._stale_defects)
    for ledger in ledgers:
        ledger.clear()
    yield
    for ledger in ledgers:
        ledger.clear()


@pytest.fixture(autouse=True)
def _door_off(monkeypatch):
    """The read door off, whatever the runner's environment says: the epic's
    children are then read through `door_reads.linear_children`, which the
    tests serve."""
    monkeypatch.delenv("BUREAU_READ", raising=False)


def _log(capsys, ident=PROOF) -> list[str]:
    return [line for line in capsys.readouterr().out.splitlines()
            if line.startswith(f"promotion: {ident}")]


# --------------------------------------------------------------------------- #
# 1. a proof a day early stays in Queued, told once                           #
# --------------------------------------------------------------------------- #


class TestAProofADayEarlyStaysInQueued:
    def test_it_is_not_moved(self, capsys):
        board = _Board(_card())
        assert board.promote(ONE_DAY_AWAY - timedelta(days=1)) == 0
        assert board.moved == []

    def test_one_comment_names_the_time_in_pt(self):
        board = _Board(_card())
        board.promote(ONE_DAY_AWAY - timedelta(days=1))
        [said] = board.waits()
        first = said.splitlines()[0]
        assert first.startswith(f"{KEY} {PROOF} ")
        assert pt(ONE_DAY_AWAY) in said
        assert AT_LINE in said
        assert "What it waits on:" in said and "What releases it:" in said

    def test_a_second_pass_says_nothing_new(self):
        board = _Board(_card())
        board.promote(ONE_DAY_AWAY - timedelta(days=1))
        board.promote(ONE_DAY_AWAY - timedelta(hours=1))
        assert len(board.waits()) == 1
        assert board.moved == []

    def test_the_log_says_why(self, capsys):
        board = _Board(_card())
        board.promote(ONE_DAY_AWAY - timedelta(days=1))
        lines = _log(capsys)
        assert any("Observe after" in line and pt(ONE_DAY_AWAY) in line
                   and "skipping" in line for line in lines), lines

    def test_an_absolute_line_reads_no_release(self):
        board = _Board(_card())
        board.promote(ONE_DAY_AWAY - timedelta(days=1))
        assert board.asked_merges == []

    def test_a_relative_line_is_timed_by_the_newest_build_merge(self):
        line = ("Observe after: the first groom proposal after release — "
                "next 06:00 PT after release")
        board = _Board(_card(description=line))
        # Released Dec 7 12:00 PT: the next 06:00 PT is Dec 8 06:00.
        due = datetime(2026, 12, 8, 6, 0, tzinfo=PT)
        board.promote(due - timedelta(minutes=1))
        assert board.moved == [] and board.asked_merges == [PROOF]
        [said] = board.waits()
        assert pt(due) in said


# --------------------------------------------------------------------------- #
# 2. at the time, promoted — and condition 8 passes on the same pass          #
# --------------------------------------------------------------------------- #


class TestAtItsTimeItIsPromoted:
    def test_a_pass_at_the_time_promotes_it(self):
        board = _Board(_card())
        board.promote(ONE_DAY_AWAY - timedelta(days=1))
        assert board.promote(ONE_DAY_AWAY) == 1
        assert board.moved == [(PROOF, "Hand-work")]
        receipts = [b for b in board.on() if b.startswith("🧹 Auto-promoted")]
        assert len(receipts) == 1

    def test_a_pass_after_the_time_promotes_it(self):
        board = _Board(_card())
        assert board.promote(ONE_DAY_AWAY + timedelta(minutes=15)) == 1
        assert board.waits() == []

    def test_condition_8_passes_on_the_promoting_pass(self, monkeypatch):
        """The dispatcher, handed the same card on the pass that promoted
        it, starts `dispatch 1 of 2` and posts no hold: one parser, one
        comparison, so the two readers agree on the minute."""
        from test_proof_dispatch_observe_after import (  # noqa: PLC0415
            BUILD_MERGES, Card,
        )
        line = ("Observe after: the first groom proposal after release — "
                "next 06:00 PT after release")
        released = max(datetime.fromisoformat(v) for v in BUILD_MERGES.values())
        due = datetime(2026, 10, 11, 6, 0, tzinfo=PT)
        assert due > released
        board = _Board(_card(description=line), merges=BUILD_MERGES)
        board.promote(due - timedelta(minutes=1))
        assert board.moved == []
        assert board.promote(due) == 1
        dispatcher = Card(monkeypatch, line)
        dispatcher.sweep(due)
        assert dispatcher.holds() == []
        assert len(dispatcher.fired) == 1


# --------------------------------------------------------------------------- #
# 3. an operator card waits the same way                                      #
# --------------------------------------------------------------------------- #


def _operator_card():
    return _card(OPERATOR_CARD, title="bureau-pipeline: the operator takes the census reading",
                 description=DAYS_LINE,
                 labels=("repo:bureau-pipeline", "operator-step", "no-code"))


WORKBENCH = routing_verdict.verdict_comment("WORKBENCH", "a person runs it at a desk")


class TestAnOperatorCardWaitsTheSameWay:
    def test_held_until_21_days_after_the_newest_build_merge(self):
        board = _Board(_operator_card())
        due = RELEASED + timedelta(days=21)
        assert board.promote(due - timedelta(hours=1)) == 0
        assert board.moved == []
        [said] = board.waits(OPERATOR_CARD)
        assert pt(due) in said
        assert board.asked_merges == [OPERATOR_CARD]

    def test_promoted_on_the_21st_day(self):
        board = _Board(_operator_card())
        assert board.promote(RELEASED + timedelta(days=21)) == 1
        assert board.moved == [(OPERATOR_CARD, "Hand-work")]

    def test_the_comment_quotes_the_line_in_parentheses(self):
        """A relative line carries its own em-dashes, so the comment quotes it
        the way the dispatcher's hold does — in parentheses — never wrapped
        in more dashes."""
        board = _Board(_operator_card())
        board.promote(RELEASED + timedelta(days=20))
        [said] = board.waits(OPERATOR_CARD)
        assert f"(`{DAYS_LINE}`)" in said
        assert "— Observe after" not in said

    def test_a_workbench_card_waits_the_same_way(self):
        card = _card(OPERATOR_CARD, title="bureau-pipeline: the operator reads the census",
                     description=DAYS_LINE, verdict=WORKBENCH,
                     labels=("repo:bureau-pipeline", "no-code"))
        board = _Board(card)
        due = RELEASED + timedelta(days=21)
        assert board.promote(due - timedelta(hours=1)) == 0
        assert board.moved == []
        assert len(board.waits(OPERATOR_CARD)) == 1
        assert board.promote(due) == 1
        assert board.moved == [(OPERATOR_CARD, "Hand-work")]

    def test_the_release_is_read_once_per_epic_per_pass(self):
        """Two cards of one epic waiting on the same release: one read of
        it this pass, and each card told its own time."""
        sibling = _card("DRE-9761", title="bureau-pipeline: the operator reads it again",
                        description=DAYS_LINE,
                        labels=("repo:bureau-pipeline", "operator-step", "no-code"))
        board = _Board(_operator_card(), sibling)
        assert board.promote(RELEASED + timedelta(days=20)) == 0
        assert len(board.asked_merges) == 1
        assert len(board.waits(OPERATOR_CARD)) == 1
        assert len(board.waits("DRE-9761")) == 1


# --------------------------------------------------------------------------- #
# 4. no line, or a line that cannot be read: promoted as before               #
# --------------------------------------------------------------------------- #


class TestPromotedAsBefore:
    def test_a_card_with_no_line_is_promoted_and_reads_no_release(self):
        board = _Board(_card(description=None))
        assert board.promote(ONE_DAY_AWAY - timedelta(days=1)) == 1
        assert board.moved == [(PROOF, "Hand-work")]
        assert board.asked_merges == []
        assert board.waits() == []

    def test_a_line_in_fenced_code_is_no_line(self):
        board = _Board(_card(description=f"```\n{AT_LINE}\n```"))
        assert board.promote(ONE_DAY_AWAY - timedelta(days=1)) == 1

    def test_a_fleet_card_goes_where_it_went(self):
        """The rule is about Hand-work: a FLEET card carrying the line is
        dispatched to In Progress as before."""
        board = _Board(_card(title="bureau-pipeline: build a thing", verdict=FLEET,
                             labels=("repo:bureau-pipeline",)))
        with patch.object(reconcile.sign_in_health, "check",
                          return_value=reconcile.sign_in_health.Answer(
                              "healthy", 200, "")):
            assert board.promote(ONE_DAY_AWAY - timedelta(days=1)) == 1
        assert board.waits() == []

    def test_a_line_that_does_not_parse_is_promoted_and_told_once(self):
        board = _Board(_card(description=BAD_LINE))
        assert board.promote(ONE_DAY_AWAY - timedelta(days=1)) == 1
        assert board.moved == [(PROOF, "Hand-work")]
        first = proof_dispatch.MALFORMED_COMMENT.format(line=BAD_LINE)
        told = [b for b in board.on() if b.splitlines()[0] == first]
        assert len(told) == 1
        assert board.waits() == []

    def test_the_malformed_comment_is_not_posted_twice(self):
        first = proof_dispatch.MALFORMED_COMMENT.format(line=BAD_LINE)
        card = _card(description=BAD_LINE,
                     window=[(f"{first}\n\nThe forms it may take:", "2026-12-01T00:00:00Z")])
        board = _Board(card)
        assert board.promote(ONE_DAY_AWAY) == 1
        assert [b for b in board.on() if b.startswith(first)] == []

    def test_the_comment_is_the_dispatchers_own(self):
        """The dispatcher's `_tell_once` reads the first line: the comment the
        promotion posts is the one condition 8 would have posted, so the
        card is told once between them."""
        first, rest = proof_dispatch.malformed_told(BAD_LINE)
        assert first == proof_dispatch.MALFORMED_COMMENT.format(line=BAD_LINE)
        board = _Board(_card(description=BAD_LINE))
        board.promote(ONE_DAY_AWAY)
        assert f"{first}\n\n{rest}" in board.on()

    def test_a_parentless_card_with_a_relative_line_is_promoted(self, capsys):
        """No epic, so no release will ever name its time: a line nobody
        can read, promoted as before rather than held for good."""
        card = _operator_card()
        card["parent"] = None
        board = _Board(card)
        with patch.object(reconcile.routing_verdict, "parentless_promotion_refusal",
                          return_value=None):
            assert board.promote(RELEASED + timedelta(days=1)) == 1
        assert board.moved == [(OPERATOR_CARD, "Hand-work")]
        assert board.asked_merges == []
        assert board.waits(OPERATOR_CARD) == []


# --------------------------------------------------------------------------- #
# 4b. a release the pass could not read: left in Queued for the next sweep    #
# --------------------------------------------------------------------------- #


class TestAnUnreadReleaseLeavesTheCardInQueued:
    def test_a_merge_time_that_cannot_be_read_stays_and_is_told_once(self):
        board = _Board(_operator_card(), merges={"DRE-9002": None})
        assert board.promote(RELEASED + timedelta(days=30)) == 0
        assert board.promote(RELEASED + timedelta(days=31)) == 0
        assert board.moved == []
        first, _ = proof_dispatch.release_unread_told(["DRE-9002"])
        assert [b.splitlines()[0] for b in board.on(OPERATOR_CARD)].count(first) == 1
        assert board.waits(OPERATOR_CARD) == []

    def test_no_build_merge_on_this_repo_stays(self, capsys):
        """No release yet: the time the line names cannot have come. That
        does not clear on the next sweep, so the card says why it waits —
        once, under its own reason — and the run's ledgers stay clean: no
        read failed."""
        board = _Board(_operator_card(), merges={})
        assert board.promote(RELEASED + timedelta(days=30)) == 0
        assert board.promote(RELEASED + timedelta(days=31)) == 0
        assert board.moved == []
        assert any("Observe after" in line and "skipping" in line
                   for line in _log(capsys, OPERATOR_CARD))
        assert len(board.no_release(OPERATOR_CARD)) == 1
        assert board.says_why(OPERATOR_CARD) == board.no_release(OPERATOR_CARD)
        assert board.waits(OPERATOR_CARD) == []
        assert reconcile._read_failures == [] and reconcile._degraded == []

    def test_the_no_release_comment_says_what_it_waits_on(self):
        """The line quoted in parentheses, the epic whose build merge it
        counts from, the repo it must merge on, and the way out for an
        epic whose builds ship elsewhere: an absolute time on the line."""
        board = _Board(_operator_card(), merges={})
        board.promote(RELEASED + timedelta(days=30))
        [said] = board.no_release(OPERATOR_CARD)
        first = said.splitlines()[0]
        assert first.startswith(f"{RELEASE_KEY} {OPERATOR_CARD} ")
        assert f"(`{DAYS_LINE}`)" in said
        assert EPIC in said and "bureau-pipeline" in said
        releases = said.split("What releases it:")[1]
        assert "Observe after: <YYYY-MM-DD> <HH:MM> PT" in releases

    def test_the_time_is_still_told_once_the_release_happens(self):
        """The no-release comment and the time's are two reasons, two
        keys: a build card merging afterwards leaves the card told its
        time, not silent behind the earlier comment."""
        board = _Board(_operator_card(), merges={})
        board.promote(RELEASED - timedelta(days=1))
        assert len(board.no_release(OPERATOR_CARD)) == 1
        board.merges = dict(MERGES)
        assert board.promote(RELEASED + timedelta(days=1)) == 0
        [said] = board.waits(OPERATOR_CARD)
        assert pt(RELEASED + timedelta(days=21)) in said
        assert len(board.no_release(OPERATOR_CARD)) == 1

    def test_the_reading_names_no_release_as_its_own_outcome(self):
        """`unknown` is a read this pass did not get; no build merge on this
        repo is a fact the pass did read, and it is answered on the card."""
        card = _operator_card()
        with patch.object(reconcile, "build_merges", return_value={}):
            reading = reconcile.observe_after_reading(card, RELEASED, {})
        assert reading.outcome == reconcile.OBSERVE_NO_RELEASE
        assert reading.outcome != reconcile.OBSERVE_UNKNOWN
        assert reading.line == DAYS_LINE and reading.error is None

    def test_a_cross_repo_epic_stays(self):
        """Every build card of the epic labeled for another repo: the real
        `build_merges` reads none of them as a release on this one, which is
        the case the dispatcher's condition 8 refuses — so the card is not
        carried into Hand-work to sit there, and it says why, once across
        two passes."""
        real = reconcile.build_merges
        board = _Board(_operator_card())
        board._merges = real
        children = [_child("DRE-9001", repo="agent-bureau"),
                    _child("DRE-9002", repo="agent-bureau")]
        with patch.object(reconcile.door_reads, "linear_children",
                          return_value=children), patch.object(
                reconcile.card_pr, "find", side_effect=AssertionError("not this repo")):
            assert board.promote(RELEASED + timedelta(days=60)) == 0
            assert board.promote(RELEASED + timedelta(days=61)) == 0
        assert board.moved == []
        [said] = board.says_why(OPERATOR_CARD)
        assert said.startswith(RELEASE_KEY)

    def test_a_release_read_that_fails_stays_and_is_recorded(self, capsys):
        board = _Board(_operator_card(),
                       merges=reconcile.ReconcileReadError("gh: HTTP 502"))
        assert board.promote(RELEASED + timedelta(days=30)) == 0
        assert board.moved == []
        assert len(reconcile._read_failures) == 1
        assert OPERATOR_CARD in reconcile._read_failures[0]
        assert "HTTP 502" in reconcile._read_failures[0]
        assert any("could not be read" in line and "skipping" in line
                   for line in _log(capsys, OPERATOR_CARD))
        # A failed read is the pass's fault, not the card's: it is answered
        # on the run's ledgers, which turn the sweep red every pass it
        # lasts, and never posted on the card (DRE-9882, docs/holds.md).
        assert board.on(OPERATOR_CARD) == []

    def test_a_rate_limited_release_read_stays_and_is_degraded(self):
        """A brief GitHub refusal is routine: the card waits for the next
        sweep and the run says it read less, without going red."""
        board = _Board(_operator_card(), merges=reconcile.ReconcileRateLimited(
            "gh: HTTP 403: API rate limit exceeded for installation ID 123249480"))
        assert board.promote(RELEASED + timedelta(days=1)) == 0
        assert board.moved == []
        assert reconcile._read_failures == []
        assert len(reconcile._degraded) == 1
        assert OPERATOR_CARD in reconcile._degraded[0]
        assert "next sweep" in reconcile._degraded[0]
        assert board.on(OPERATOR_CARD) == []

    def test_a_linear_read_that_fails_stays_and_is_recorded(self):
        board = _Board(_operator_card(),
                       merges=reconcile.linear_ops.LinearError("DRE-3300: no card"))
        assert board.promote(RELEASED + timedelta(days=30)) == 0
        assert board.moved == []
        assert len(reconcile._read_failures) == 1

    def test_a_fault_in_the_reader_itself_is_not_swallowed(self):
        """Only read faults mean unread: a reader that is broken raises,
        rather than switching the wait off with no signal."""
        board = _Board(_operator_card(), merges=TypeError("bad wiring"))
        with pytest.raises(TypeError):
            board.promote(RELEASED + timedelta(days=30))


# --------------------------------------------------------------------------- #
# 5. a held card is a declared wait: no alarm                                 #
# --------------------------------------------------------------------------- #


class TestAHeldCardRaisesNoAlarm:
    def test_no_stall_and_no_idle_board_at_wip_zero(self, capsys):
        """WIP 0, nothing dispatched, the card's wait comment two days old:
        a card that stood refused or held would make the idle-board line
        and its red ledger entry. A declared wait makes neither."""
        old = (ONE_DAY_AWAY - timedelta(days=3)).astimezone(timezone.utc).isoformat()
        card = _card(window=[(f"{KEY} {PROOF} waits.", old)])
        board = _Board(card)
        board.promote(ONE_DAY_AWAY - timedelta(hours=2), active_count=0, first_seen=old)
        out = capsys.readouterr()
        assert promotion_stall.IDLE_LINE_OPENER not in out.out
        assert reconcile._stale_defects == []
        assert not [b for b in board.on() if promotion_stall.STALL_MARK in b]

    def test_the_reason_is_never_clocked(self):
        assert promotion_wait.OBSERVE_AFTER == "observe-after"
        assert promotion_stall.clocked(promotion_wait.OBSERVE_AFTER) is False
        assert promotion_wait.OBSERVE_AFTER_RELEASE == "observe-after-release"
        assert promotion_stall.clocked(promotion_wait.OBSERVE_AFTER_RELEASE) is False

    def test_the_proof_waiting_clock_reads_no_hold_on_it(self):
        """The late list (`_proof_wait_clock`) clocks `🔬 proof-waiting`
        holds; the promotion's wait is a `🧾 promotion-wait` report, so a
        held proof in Queued is never listed late."""
        board = _Board(_card())
        board.promote(ONE_DAY_AWAY - timedelta(days=1))
        [said] = board.waits()
        card = _card(window=[(said, "2026-11-01T00:00:00Z")])
        card["comments"]["pageInfo"] = {"hasNextPage": False}
        clock, _, read = reconcile._proof_wait_clock(
            card, now=ONE_DAY_AWAY + timedelta(days=30))
        assert clock is None and read is True

    def test_the_verdict_is_read_guarded(self):
        """The gate reads the verdict as `promotion_wait._verdict` reads it —
        two verdicts are none, never a raise out of the pass — and a card
        with none is not Hand-work-bound, so its line is not asked here."""
        board = _Board(_card())
        with patch.object(reconcile.promotion_wait, "_verdict", return_value=None):
            assert board.promote(ONE_DAY_AWAY - timedelta(days=1)) == 1
        assert board.waits() == []


# --------------------------------------------------------------------------- #
# 6. the release, read the dispatcher's way                                   #
# --------------------------------------------------------------------------- #


def _child(ident, state="Done", *, title=None, repo="bureau-pipeline"):
    return {"identifier": ident, "title": title or f"bureau-pipeline: build {ident}",
            "state": {"name": state},
            "labels": {"nodes": [{"name": f"repo:{repo}"}]}}


class TestBuildMerges:
    def _read(self, children, prs):
        asked = []

        def find(ident, **kw):
            asked.append(ident)
            return prs.get(ident)

        with patch.object(reconcile, "REPO_SLUG", "bureau-pipeline"), patch.object(
            reconcile.door_reads, "linear_children", return_value=children
        ), patch.object(reconcile.card_pr, "find", side_effect=find):
            got = reconcile.build_merges(_card(OPERATOR_CARD))
        return got, asked

    def test_finished_merged_build_cards_on_this_repo(self):
        children = [
            _child("DRE-9001"),
            _child("DRE-9002", "Canceled"),
            _child("DRE-9003", "In Progress"),
            _child("DRE-9004", title="PROOF: the thing is live"),
            _child("DRE-9005", repo="agent-bureau"),
            _child("DRE-9006"),
            _child(OPERATOR_CARD, "Queued"),
        ]
        prs = {"DRE-9001": {"state": "MERGED", "mergedAt": MERGES["DRE-9001"]},
               "DRE-9002": {"state": "CLOSED"},
               "DRE-9006": None}
        got, asked = self._read(children, prs)
        assert got == {"DRE-9001": MERGES["DRE-9001"]}
        assert asked == ["DRE-9001", "DRE-9002", "DRE-9006"]

    def test_a_merged_pr_with_no_time_is_kept_unread(self):
        got, _ = self._read([_child("DRE-9001")], {"DRE-9001": {"state": "MERGED"}})
        assert got == {"DRE-9001": None}

    def test_the_real_reads_are_wired(self, monkeypatch):
        """Only Linear's `gql` and the `gh` seam stubbed: the children are
        read through the door's reader and each pull request through
        `card_pr.find` on `gh_read`, with the signatures they really take."""
        node = {"identifier": "DRE-9001", "title": "bureau-pipeline: build it",
                "createdAt": CREATED, "state": {"name": "Done"},
                "labels": {"nodes": [{"name": "repo:bureau-pipeline"}]},
                "comments": {"nodes": [], "pageInfo": {"hasNextPage": False}}}
        page = {"issue": {"children": {"nodes": [node],
                                       "pageInfo": {"hasNextPage": False}}}}
        asked = []

        def gh(args, **kw):
            asked.append(list(args))
            return ('[{"number": 7, "url": "u", "headRefName": "agent/DRE-9001-x", '
                    '"state": "MERGED", "mergedAt": "2026-12-07T20:00:00Z", '
                    '"isCrossRepository": false}]')

        with patch.object(reconcile, "REPO_SLUG", "bureau-pipeline"), patch.object(
                reconcile.linear_ops, "gql", return_value=page), patch.object(
                reconcile.gh_read_retry, "read", side_effect=gh):
            got = reconcile.build_merges(_card(OPERATOR_CARD))
        assert got == {"DRE-9001": "2026-12-07T20:00:00Z"}
        assert asked and asked[0][:2] == ["pr", "list"]
        assert "mergedAt" in asked[0][asked[0].index("--json") + 1]

    def test_a_parentless_card_has_no_build_merges(self):
        card = _card(OPERATOR_CARD)
        card["parent"] = None
        with patch.object(reconcile.door_reads, "linear_children") as children:
            assert reconcile.build_merges(card) == {}
        children.assert_not_called()


# --------------------------------------------------------------------------- #
# 7. the standard says so                                                     #
# --------------------------------------------------------------------------- #


def test_the_standard_says_promotion_waits_too():
    text = (ROOT / "standards" / "card-quality.md").read_text(encoding="utf-8")
    section = text.split("**A PROOF card can say when it can first be observed")[1]
    section = section.split("**Proofs never wait on the CEO")[0]
    assert "enters Hand-work only once that time has come" in section
    # The release that has not happened is said on the card, not only logged.
    assert "`🧾 promotion-wait: observe-after-release`" in section
