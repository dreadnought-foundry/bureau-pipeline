"""A card sent back from Green Light leaves the build queue for Intake (DRE-9986).

The console's Send back moves a Green Light row to the queue, and the lane
contract calls that move the rejected answer. The CEO's signed answer of
2026-12-08 says what it means: no. Before this card such a card stood in
Queued for good — the stale-verdict gate refused it on every pass, and on
2026-10-24 one tripped the idle-board alarm as the only card in the lane.

Now the sweep tells a sent-back card from the other stale-verdict cards by
its lane history alone — the newest move into a queue lane came FROM Green
Light, after the last approval — says so once under `🛑 sent-back-parked:`,
and moves it to Intake, where nothing re-plans or builds it on its own. Every
other stale-verdict card keeps today's refusal and stand. And the Urgent fast
path, the one automatic exit out of Intake, skips a card carrying the notice.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")
os.environ.setdefault("REPO_SLUG", "bureau-pipeline")
os.environ.setdefault("GH_TOKEN", "x")

from datetime import timedelta  # noqa: E402

import pytest  # noqa: E402

import lane_contract  # noqa: E402
import promotion_stall  # noqa: E402
import reconcile  # noqa: E402
import routing_verdict  # noqa: E402
import test_intake_urgent_fast_path as urgent  # noqa: E402

CARD = "DRE-9990"

#: The verdict, and the planning exit that follows it into the queue.
VERDICT_AT = "2026-12-01T16:00:00.000Z"
EXIT_AT = "2026-12-01T16:00:05.000Z"
#: The CEO's Send back: 04:30 UTC on Dec 6 is 20:30 PT on Dec 5.
SENT_BACK_AT = "2026-12-06T04:30:00.000Z"
SENT_BACK_PT = "2026-12-05 20:30 PT"


def _move(at, frm, to):
    return {"at": at, "from": frm, "to": to}


#: Queued → Green Light → Queued after the verdict: the console's Send back.
SENT_BACK = [
    _move(EXIT_AT, "Planning", "Queued"),
    _move("2026-12-05T18:00:00.000Z", "Queued", "Green Light"),
    _move(SENT_BACK_AT, "Green Light", "Queued"),
]

#: The same card returned to the queue from Canceled by hand: stale, and not a
#: send-back — the newest move into the queue came from somewhere else.
HAND_RETURN = [
    _move(EXIT_AT, "Planning", "Queued"),
    _move("2026-12-05T18:00:00.000Z", "Queued", "Canceled"),
    _move(SENT_BACK_AT, "Canceled", "Queued"),
]


def _nodes(verdict="FLEET"):
    return [
        {"body": "filed", "createdAt": "2026-11-30T00:00:00.000Z"},
        {"body": routing_verdict.verdict_comment(verdict, "because"),
         "createdAt": VERDICT_AT},
    ]


# ===========================================================================
# The pure helpers
# ===========================================================================
class TestSentBackAt:
    def test_a_green_light_return_to_queued_after_the_verdict_is_a_send_back(self):
        assert routing_verdict.sent_back_at(SENT_BACK, VERDICT_AT) == SENT_BACK_AT

    def test_a_green_light_return_to_the_retiring_backlog_is_one_too(self):
        moves = [
            _move(EXIT_AT, "Planning", "Backlog"),
            _move("2026-12-05T18:00:00.000Z", "Backlog", "Green Light"),
            _move(SENT_BACK_AT, "Green Light", "Backlog"),
        ]
        assert "Backlog" in lane_contract.QUEUE_LANES
        assert routing_verdict.sent_back_at(moves, VERDICT_AT) == SENT_BACK_AT

    def test_a_return_from_another_lane_is_not(self):
        assert routing_verdict.sent_back_at(HAND_RETURN, VERDICT_AT) is None

    def test_the_newest_return_decides_not_an_older_send_back(self):
        """Sent back, then canceled and returned by hand: the newest move into
        the queue came from Canceled, so the card is not a send-back."""
        moves = SENT_BACK + [
            _move("2026-12-07T00:00:00.000Z", "Queued", "Canceled"),
            _move("2026-12-07T01:00:00.000Z", "Canceled", "Queued"),
        ]
        assert routing_verdict.sent_back_at(moves, VERDICT_AT) is None

    def test_a_send_back_older_than_a_later_planning_exit_is_not(self):
        """The planning exit is a fresh approval: a send-back before it is
        history, not the card's state."""
        moves = SENT_BACK + [
            _move("2026-12-07T00:00:00.000Z", "Queued", "Planning"),
            _move("2026-12-07T01:00:00.000Z", "Planning", "In Progress"),
        ]
        assert routing_verdict.sent_back_at(moves, VERDICT_AT) is None

    def test_a_send_back_older_than_the_epic_s_green_light_is_not(self):
        assert routing_verdict.sent_back_at(
            SENT_BACK, VERDICT_AT, approved_at="2026-12-07T00:00:00.000Z") is None

    def test_a_send_back_after_the_epic_s_green_light_is_one(self):
        """A child whose epic was green-lit after its verdict, then sent back
        from Green Light: the approval is older than the send-back, so the
        send-back is the card's state."""
        assert routing_verdict.sent_back_at(
            SENT_BACK, VERDICT_AT, approved_at="2026-12-02T00:00:00.000Z") == SENT_BACK_AT

    def test_a_send_back_before_the_verdict_is_not(self):
        assert routing_verdict.sent_back_at(SENT_BACK, "2026-12-07T00:00:00.000Z") is None

    def test_an_unknown_history_is_not(self):
        assert routing_verdict.sent_back_at(None, VERDICT_AT) is None
        assert routing_verdict.sent_back_at([], VERDICT_AT) is None


class TestSentBackNotice:
    def test_it_opens_with_its_own_needle_and_names_intake_and_the_pt_time(self):
        notice = routing_verdict.sent_back_notice(CARD, SENT_BACK_AT)
        assert routing_verdict.SENT_BACK_NEEDLE == "🛑 sent-back-parked:"
        assert notice.startswith(f"🛑 sent-back-parked: {CARD} was sent back from Green Light")
        assert SENT_BACK_PT in notice
        assert "Intake" in notice
        assert "Planning" in notice and "cancel" in notice

    def test_it_is_not_the_stale_verdict_refusal(self):
        notice = routing_verdict.sent_back_notice(CARD, SENT_BACK_AT)
        assert routing_verdict.STALE_VERDICT_NEEDLE not in notice
        assert routing_verdict.SENT_BACK_NEEDLE not in routing_verdict.STALE_VERDICT_NEEDLE


# ===========================================================================
# The sweep
# ===========================================================================
#: The card's epic, approved and building.
EPIC = "DRE-9980"
ACTIVE_EPIC = {"identifier": EPIC, "state": {"name": "In Progress"}}


def _queued_card(nodes, parent=None):
    return {
        "id": f"uuid-{CARD}",
        "identifier": CARD,
        "title": "a card",
        "description": "## Acceptance criteria\n- [ ] it works",
        "createdAt": "2026-11-30T00:00:00.000Z",
        "updatedAt": "2026-01-01T00:00:00.000Z",
        "state": {"name": "Queued"},
        "parent": parent,
        "labels": {"nodes": [{"name": "repo:bureau-pipeline"},
                             {"name": "agent:engineer"}]},
        "comments": {"nodes": [dict(n) for n in nodes]},
        "inverseRelations": {"nodes": []},
    }


class _Sweep:
    """`reconcile.promote_ready` over one Queued card with every other gate
    open, its lane history served from `moves` (None: Linear could not say).
    Writes land on lists; `events` keeps the comment and the move in order.

    The earlier gates can be closed one at a time: `parent` gives the card an
    epic, `blocker_state` an open `blockedBy` relation, `epic_gate` an epic
    held by an unfinished prerequisite, `green_light` the epic's approval.
    `reads` records every card the lane history was bought for."""

    def __init__(self, moves, *, verdict="FLEET", fail_moves=0, parent=None,
                 blocker_state=None, epic_gate=False, green_light=None):
        self.card = _queued_card(_nodes(verdict), parent=parent)
        if blocker_state is not None:
            self.card["inverseRelations"]["nodes"] = [{
                "type": "blocks",
                "issue": {"identifier": "DRE-9989", "state": {"name": blocker_state}},
            }]
        self.moves = moves
        self.fail_moves = fail_moves
        self.epic_gate = epic_gate
        self.green_light = green_light
        self.reads: list[str] = []
        self.advanced: list[tuple] = []
        self.posted: list[tuple[str, str]] = []
        self.events: list[str] = []
        self.stood: list[tuple[str, str]] = []
        self.to_planning: list[str] = []

    def _advance(self, identifier, to, frm, *flags):
        self.events.append(f"advance:{to}")
        self.advanced.append((identifier, to, frm, flags))
        if self.fail_moves:
            self.fail_moves -= 1
            raise reconcile.linear_ops.LinearError("the write was refused")

    def _comment(self, identifier, body, *flags):
        self.events.append("comment")
        self.posted.append((identifier, body))

    def _read(self, identifier, **kw):
        self.reads.append(identifier)
        return None if self.moves is None else list(self.moves)

    def _refused(self, *args, **kwargs):
        row = _REAL_REFUSED(*args, **kwargs)
        self.stood.append((row.identifier, row.tag))
        return row

    def promote(self) -> int:
        reconcile._write_failures.clear()
        with patch.object(reconcile, "REPO_SLUG", "bureau-pipeline"), patch.object(
            reconcile, "backlog_children", return_value=[self.card]
        ), patch.object(
            reconcile, "epic_blockers_unmet", side_effect=lambda e: self.epic_gate
        ), patch.object(
            reconcile.mid_epic, "last_green_light", return_value=self.green_light
        ), patch.object(
            reconcile.plan_critic, "promotion_refusal", return_value=None
        ), patch.object(
            reconcile.mid_epic, "promotion_refusal", return_value=None
        ), patch.object(
            reconcile, "epic_thread", return_value=[]
        ), patch.object(
            reconcile.routing_verdict, "lane_moves", side_effect=self._read,
        ), patch.object(
            reconcile.linear_ops, "add_label", return_value=None
        ), patch.object(
            reconcile.linear_ops, "cmd_advance", side_effect=self._advance
        ), patch.object(
            reconcile.linear_ops, "cmd_comment", side_effect=self._comment
        ), patch.object(
            reconcile.linear_ops, "count_comments",
            side_effect=lambda i, needle, **kw: sum(
                1 for pi, pb in self.posted if pi == i and needle in pb),
        ), patch.object(
            reconcile.linear_ops, "first_comment_at", return_value=None
        ), patch.object(
            promotion_stall, "Refused", side_effect=self._refused
        ), patch.object(
            reconcile, "_send_to_planning",
            side_effect=lambda i: self.to_planning.append(i),
        ):
            return reconcile.promote_ready(active_count=0)

    def notices(self, needle):
        return [b for i, b in self.posted if i == CARD and needle in b]

    def stood_as(self, tag):
        return [i for i, t in self.stood if t == tag]


_REAL_REFUSED = promotion_stall.Refused


class TestASentBackCardIsParkedInIntake:
    def test_one_pass_moves_it_to_intake_and_nothing_else(self):
        sweep = _Sweep(SENT_BACK)
        assert sweep.promote() == 0
        assert sweep.advanced == [(CARD, "Intake", reconcile.QUEUE_FROM, ("--not-epic",))]
        assert sweep.to_planning == []
        assert not reconcile._write_failures

    def test_the_notice_is_posted_once_before_the_move(self):
        sweep = _Sweep(SENT_BACK)
        sweep.promote()
        notices = sweep.notices(routing_verdict.SENT_BACK_NEEDLE)
        assert len(notices) == 1
        assert "Intake" in notices[0]
        assert SENT_BACK_PT in notices[0]
        assert sweep.events == ["comment", "advance:Intake"]

    def test_it_is_neither_refused_nor_stood_as_a_stale_verdict(self):
        sweep = _Sweep(SENT_BACK)
        sweep.promote()
        assert sweep.notices(routing_verdict.STALE_VERDICT_NEEDLE) == []
        assert sweep.stood_as("stale-verdict") == []
        assert sweep.stood == []

    def test_a_failed_move_is_tried_again_with_no_second_notice(self):
        sweep = _Sweep(SENT_BACK, fail_moves=1)
        sweep.promote()
        assert any(CARD in f for f in reconcile._write_failures), reconcile._write_failures
        assert len(sweep.notices(routing_verdict.SENT_BACK_NEEDLE)) == 1
        # The move failed, so the card is still in Queued on the next pass.
        sweep.promote()
        assert [a[1] for a in sweep.advanced] == ["Intake", "Intake"]
        assert len(sweep.notices(routing_verdict.SENT_BACK_NEEDLE)) == 1
        assert sweep.stood == []
        assert sweep.to_planning == []

    def test_a_person_s_card_sent_back_is_parked_too(self):
        sweep = _Sweep(SENT_BACK, verdict="WORKBENCH")
        sweep.promote()
        assert [a[1] for a in sweep.advanced] == ["Intake"]


    def test_a_child_sent_back_after_its_epic_s_approval_is_parked(self):
        """The epic was green-lit after the child's verdict, and the child was
        sent back from Green Light after that: the send-back is newer than
        every approval, so the child is parked like a one-off."""
        sweep = _Sweep(SENT_BACK, parent=ACTIVE_EPIC,
                       green_light="2026-12-02T00:00:00.000Z")
        assert sweep.promote() == 0
        assert [a[1] for a in sweep.advanced] == ["Intake"]
        assert len(sweep.notices(routing_verdict.SENT_BACK_NEEDLE)) == 1
        assert sweep.notices(routing_verdict.STALE_VERDICT_NEEDLE) == []
        assert sweep.stood == []

    def test_a_child_whose_epic_was_approved_after_the_send_back_is_not(self):
        """The epic's green light after the send-back is a fresh approval: the
        card is neither parked nor stale, and it is promoted."""
        sweep = _Sweep(SENT_BACK, parent=ACTIVE_EPIC,
                       green_light="2026-12-07T00:00:00.000Z")
        assert sweep.promote() == 1
        assert [a[1] for a in sweep.advanced] == ["In Progress"]
        assert sweep.notices(routing_verdict.SENT_BACK_NEEDLE) == []


class TestASentBackCardAnEarlierGateHoldsIsParkedOnceItClears:
    """The park rides on the stale-verdict check, and that check is the LAST
    gate (DRE-4962): it buys the card's lane history, a read on the quota every
    sweep shares, so only a card every other gate has passed pays for it.

    So a sent-back card an earlier gate holds — an open blocker, an epic not
    yet approved, an epic still held by its prerequisite — waits under that
    hold, as every held card does: not moved, nothing said, no history read,
    and not stood as a stale verdict. On the first pass after the hold clears
    it reaches the check and is parked, before it can be promoted."""

    @staticmethod
    def _held_quietly(sweep):
        assert sweep.promote() == 0
        assert sweep.advanced == []
        assert sweep.reads == []
        assert sweep.notices(routing_verdict.SENT_BACK_NEEDLE) == []
        assert sweep.notices(routing_verdict.STALE_VERDICT_NEEDLE) == []
        assert sweep.stood_as("stale-verdict") == []
        assert sweep.to_planning == []

    @staticmethod
    def _parked(sweep):
        assert sweep.promote() == 0
        assert [a[1] for a in sweep.advanced] == ["Intake"]
        assert sweep.reads == [CARD]
        assert len(sweep.notices(routing_verdict.SENT_BACK_NEEDLE)) == 1
        assert sweep.notices(routing_verdict.STALE_VERDICT_NEEDLE) == []
        assert sweep.stood_as("stale-verdict") == []
        assert sweep.to_planning == []

    def test_an_open_blocked_by_relation_holds_it_until_the_blocker_is_done(self):
        sweep = _Sweep(SENT_BACK, blocker_state="Todo")
        self._held_quietly(sweep)
        sweep.card["inverseRelations"]["nodes"][0]["issue"]["state"]["name"] = "Done"
        self._parked(sweep)

    def test_an_epic_held_by_its_prerequisite_holds_it_until_the_epic_is_released(self):
        sweep = _Sweep(SENT_BACK, parent=ACTIVE_EPIC, epic_gate=True)
        self._held_quietly(sweep)
        sweep.epic_gate = False
        self._parked(sweep)

    def test_an_epic_not_yet_approved_holds_it_until_the_epic_is_approved(self):
        sweep = _Sweep(SENT_BACK, parent={"identifier": EPIC,
                                          "state": {"name": "Planning"}})
        self._held_quietly(sweep)
        sweep.card["parent"]["state"]["name"] = "In Progress"
        self._parked(sweep)


class TestEveryOtherCardKeepsTodaysBehavior:
    def test_a_hand_return_from_canceled_is_refused_and_stood_and_not_moved(self):
        sweep = _Sweep(HAND_RETURN)
        assert sweep.promote() == 0
        assert sweep.advanced == []
        assert len(sweep.notices(routing_verdict.STALE_VERDICT_NEEDLE)) == 1
        assert sweep.notices(routing_verdict.SENT_BACK_NEEDLE) == []
        assert sweep.stood_as("stale-verdict") == [CARD]
        sweep.promote()
        assert len(sweep.notices(routing_verdict.STALE_VERDICT_NEEDLE)) == 1
        assert sweep.advanced == []

    def test_an_unknown_history_is_held_silently(self):
        sweep = _Sweep(None)
        assert sweep.promote() == 0
        assert sweep.advanced == []
        assert sweep.posted == []
        assert sweep.stood == []

    def test_a_current_verdict_is_promoted(self):
        sweep = _Sweep([_move(EXIT_AT, "Planning", "Queued")])
        assert sweep.promote() == 1
        assert [a[1] for a in sweep.advanced] == ["In Progress"]
        assert sweep.notices(routing_verdict.SENT_BACK_NEEDLE) == []


# ===========================================================================
# The Urgent fast path does not take a parked card back out of Intake
# ===========================================================================
def _urgent_card(*, parked):
    card = urgent.card("DRE-9991", raised=urgent._ship() + timedelta(hours=2))
    if parked:
        card["comments"].append({
            "body": routing_verdict.sent_back_notice("DRE-9991", SENT_BACK_AT),
            "createdAt": urgent._iso(urgent._ship() + timedelta(hours=1)),
        })
    return card


@pytest.fixture
def standing_card(monkeypatch):
    """The groomer's standing card is configured, as it is on the fleet."""
    monkeypatch.setenv("GROOM_PROPOSAL_CARD", urgent.STANDING)
    monkeypatch.delenv("INTAKE_HOLD", raising=False)


def test_an_urgent_card_carrying_the_notice_is_not_fast_pathed(standing_card, capsys):
    board = urgent.Board([_urgent_card(parked=True)])
    moved = urgent.sweep(board)
    assert moved == set()
    assert board.lane("DRE-9991") == "Intake"
    assert board.advances == []
    out = capsys.readouterr().out
    assert "DRE-9991" in out and "sent back from Green Light" in out


def test_the_same_card_without_the_notice_is_fast_pathed(standing_card):
    board = urgent.Board([_urgent_card(parked=False)])
    assert urgent.sweep(board) == {"DRE-9991"}
    assert board.lane("DRE-9991") == "Planning"


# ===========================================================================
# The lane contract says so
# ===========================================================================
class TestTheContractSaysSo:
    def test_the_sweep_is_a_writer_of_intake(self):
        writers = lane_contract.lane("Intake")["clauses"]["writers"]
        assert "reconcile.py" in writers["who"]
        assert "sent back" in writers["text"]

    def test_queued_s_exit_names_the_park(self):
        text = lane_contract.lane("Queued")["clauses"]["exit"]["text"]
        assert "`sent-back-parked`" in text
        assert "to Intake" in text
        assert "`stale-verdict`" in text

    def test_queued_s_exit_says_an_earlier_hold_comes_first(self):
        """The park is asked where the stale-verdict check is, last: a
        sent-back card an earlier gate holds is parked once that hold clears,
        and the contract says so rather than promising the next pass."""
        text = lane_contract.lane("Queued")["clauses"]["exit"]["text"]
        assert "parked on the first pass after that hold clears" in text

    def test_intake_s_entrance_names_the_park(self):
        text = lane_contract.lane("Intake")["clauses"]["entrance"]["text"]
        assert "sent back from Green Light" in text
        assert "Urgent fast path skips it" in text

    def test_the_rendered_contract_is_current(self):
        doc = (ROOT / "docs" / "lane-contract.md").read_text(encoding="utf-8")
        assert "`sent-back-parked`" in doc
        assert doc == lane_contract.render_markdown()
