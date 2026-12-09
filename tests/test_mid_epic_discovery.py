"""RED-first tests: a finding made mid-build must be able to join an approved
epic without a new green light (DRE-2739).

THE GAP: every route the intake design describes carries work arriving from
OUTSIDE — idea → Intake → Planning → green light → build. The highest-value
findings are made MID-BUILD, by whoever is already in the code, about an epic
that is already approved and already running. That finding has nowhere to go:
send it to Intake and it queues behind a planning cycle, add it silently and the
approved plan no longer describes the work. People choose the second one.

WHAT THIS PINS, one section per acceptance criterion:

  1. A card added to an In Progress epic is REFUSED PROMOTION until it carries a
     verdict. `reconcile.promote_ready` auto-promotes a Backlog child of an
     active epic on the next sweep — within fifteen minutes — so a card nobody
     has read dispatches an agent. Layer 1 is not waived.
  2. An ADDITION reaches Backlog and promotes WITHOUT passing through Green
     Light. That human decision was already made for this epic; re-asking on
     every second call site is how the queue becomes the bottleneck again.
  3. An AMENDMENT — the plan no longer describes the work — routes the epic back
     to Planning, and the epic's re-approval is observed.
  4. The one-line justification for addition-vs-amendment is required AT
     CREATION, not optional.
  5. The epic's artifact is updated in the SAME MOTION, and a card added without
     the artifact changing is surfaced.
  6. Green-lit card count and current card count are BOTH visible on the epic —
     approved at nine cards, running at fourteen. Silent accretion turns an
     approved scope into an unapproved one with no single decision being wrong.
  7. Creating a sub-issue OF A CARD is refused with a message naming the
     reclassification consequence. `validate_card.infer_agent_label` decides what
     a card IS from whether it has children, and `reconcile.promote_ready` skips
     every card `mid_epic.is_epic()` answers yes for (DRE-3044) — so giving a
     card sub-issues silently converts it into an epic and stops it ever being
     promoted.

Run: cd bureau-pipeline && python3 -m pytest tests/test_mid_epic_discovery.py -v
"""
from __future__ import annotations

import contextlib
import io
import os
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")
os.environ.setdefault("REPO_SLUG", "bureau-pipeline")
os.environ.setdefault("GH_TOKEN", "x")

import lane_contract  # noqa: E402
import linear_copy_adapter  # noqa: E402 — the old epic read, through the copies (DRE-9557)
import linear_ops  # noqa: E402
import mid_epic  # noqa: E402
import reconcile  # noqa: E402
import routing_verdict  # noqa: E402

# The ROUTING verdict (DRE-2724), which is a different marker from the mid-epic
# discovery verdict this file is about. Since DRE-3385 the sweep refuses a card
# carrying none, so every promotion board below starts with one.
ROUTING_FLEET = routing_verdict.verdict_comment(
    "FLEET", "the acceptance criteria are unit-testable")

GREEN_LIGHT = "2026-08-20T09:00:00.000Z"
BEFORE = "2026-08-19T12:00:00.000Z"
AFTER = "2026-08-25T14:00:00.000Z"
LATER = "2026-08-26T14:00:00.000Z"


# ===========================================================================
# 4: the one-line justification is required AT CREATION, not optional
# ===========================================================================
class TestJustificationRequired:
    def test_a_kind_and_a_reason_together_are_clean(self):
        assert (
            mid_epic.classification_problem(
                mid_epic.ADDITION, "a second call site needs the same fix"
            )
            is None
        )

    def test_a_missing_kind_is_a_problem(self):
        problem = mid_epic.classification_problem(None, "a second call site")
        assert problem is not None
        assert mid_epic.ADDITION in problem and mid_epic.AMENDMENT in problem

    @pytest.mark.parametrize("reason", [None, "", "   ", "\n"])
    def test_a_missing_reason_is_a_problem(self, reason):
        problem = mid_epic.classification_problem(mid_epic.ADDITION, reason)
        assert problem is not None
        assert "justification" in problem.lower()

    def test_the_distinguishing_question_is_stated_not_left_to_taste(self):
        """Not size, effort or urgency — does the approved plan still describe
        what we are doing? A writer choosing a kind must be told the test."""
        problem = mid_epic.classification_problem("neither", "a reason")
        assert problem is not None
        assert "plan" in problem.lower()

    def test_no_card_is_created_when_the_classification_is_missing(self):
        """The refusal is at CREATION: the seam must not create the sibling and
        then ask. A refused motion touches Linear not at all."""
        ops = _FakeOps()
        with pytest.raises(mid_epic.DiscoveryRefused):
            mid_epic.discovery(ops, "DRE-2700", kind=mid_epic.ADDITION, because="",
                               title="a second call site", body="- work")
        assert ops.created == []
        assert ops.comments == []
        assert ops.descriptions == []

    def test_an_addition_without_a_card_to_create_is_refused(self):
        ops = _FakeOps()
        with pytest.raises(mid_epic.DiscoveryRefused):
            mid_epic.discovery(ops, "DRE-2700", kind=mid_epic.ADDITION,
                               because="a second call site", title=None, body=None)
        assert ops.created == []


# ===========================================================================
# 1: no verdict, no promotion — Layer 1 is not waived
# ===========================================================================
class TestVerdictBeforePromotion:
    def test_a_mid_epic_card_with_no_verdict_is_refused(self):
        refusal = mid_epic.promotion_refusal("DRE-2740", AFTER, GREEN_LIGHT, [])
        assert refusal is not None
        assert "verdict" in refusal.lower()

    def test_a_mid_epic_card_carrying_a_verdict_promotes(self):
        verdict = mid_epic.verdict_comment(
            mid_epic.ADDITION, "a second call site needs the same fix", "DRE-2700"
        )
        assert mid_epic.promotion_refusal("DRE-2740", AFTER, GREEN_LIGHT, [verdict]) is None

    def test_a_card_the_plan_anticipated_is_not_touched(self):
        """A child created BEFORE the green light was read when the epic was
        approved. The gate must not suddenly demand a verdict of the whole
        approved roster."""
        assert mid_epic.promotion_refusal("DRE-2701", BEFORE, GREEN_LIGHT, []) is None

    def test_an_unreadable_green_light_abstains_rather_than_refusing(self):
        """Console-honesty rule 1: unknown is unknown. If Linear cannot say when
        the epic was green-lit we cannot say the card came after it — and
        refusing every child on an unreadable read would freeze the fleet."""
        assert mid_epic.promotion_refusal("DRE-2740", AFTER, None, []) is None

    def test_the_verdict_marker_is_what_is_read_not_any_comment(self):
        """A chatty card is not an approved one."""
        assert mid_epic.promotion_refusal(
            "DRE-2740", AFTER, GREEN_LIGHT,
            ["🤖 dispatched", "looks fine to me", "⏳ 1/5 plan formed"],
        ) is not None

    def test_added_after_green_light_is_the_derivation(self):
        assert mid_epic.added_after_green_light(AFTER, GREEN_LIGHT) is True
        assert mid_epic.added_after_green_light(BEFORE, GREEN_LIGHT) is False
        assert mid_epic.added_after_green_light(AFTER, None) is None
        assert mid_epic.added_after_green_light(None, GREEN_LIGHT) is None

    # --- the wiring: the sweep itself refuses ------------------------------
    def test_the_sweep_does_not_promote_a_verdictless_mid_epic_card(self):
        """Neither the mid-epic tag nor a routing verdict: not promoted, said
        once, and sent to Planning for a verdict (DRE-5900)."""
        board = _PromotionBoard(created_at=AFTER, comments=[], routing=())
        assert board.promote() == 0
        assert board.advanced == [("DRE-2740", "Planning", reconcile.QUEUE_FROM)]
        assert board.surfaced_once(mid_epic.NO_VERDICT_TAG)

    def test_the_sweep_promotes_it_once_the_verdict_is_there(self):
        verdict = mid_epic.verdict_comment(
            mid_epic.ADDITION, "a second call site needs the same fix", "DRE-2700"
        )
        board = _PromotionBoard(created_at=AFTER, comments=[verdict])
        assert board.promote() == 1
        assert board.advanced == [("DRE-2740", "In Progress", reconcile.QUEUE_FROM)]

    def test_the_sweep_still_promotes_the_planned_roster(self):
        """Guard the guard: the same board with a card the plan anticipated
        promotes, so the refusal above is the verdict rule and not a harness
        that never promotes anything."""
        board = _PromotionBoard(created_at=BEFORE, comments=[])
        assert board.promote() == 1

    def test_the_backlog_query_asks_when_the_card_was_created(self):
        """The derivation is `createdAt` vs the epic's green light. If the
        promotion query stops fetching it the gate silently abstains on every
        card — which reads exactly like the bug this card fixes."""
        import door_reads

        # The Backlog read is the read door's copy since DRE-9308, and the
        # live re-check of one card keeps the query it sent before.
        assert "createdAt" in door_reads._card_selection(50, True)
        assert "createdAt" in reconcile._LIVE_QUEUED_QUERY


# ===========================================================================
# DRE-5900: Planning's routing verdict is the mid-epic sign-off, a card with
# neither verdict is sent to Planning once, and the green light is read off the
# epic's NEWEST history
# ===========================================================================
ROUTING_PARKED = routing_verdict.verdict_comment("PARKED", "we decided not to build this")


def _linear_history(query: str, ascending: list[dict]) -> list[dict]:
    """The history nodes Linear hands back for the `history(...)` selection in
    `query`: `first: n` is the n NEWEST entries, newest first, and `last: n` the
    n OLDEST, ascending (DRE-5034, tests/fixtures/dre-5034-history-2026-09-29.json)."""
    import re

    match = re.search(r"history\((first|last):\s*(\d+)\)", query)
    assert match, "the query selects no paged history"
    end, n = match.group(1), int(match.group(2))
    return list(reversed(ascending))[:n] if end == "first" else ascending[:n]


def _dre_3624_history() -> list[dict]:
    """Sixty entries, ascending: the first green light, fifty-seven moves in
    between, and the re-green-light at the very end, past the oldest fifty."""
    stamps = [f"2026-09-{1 + n // 24:02d}T{n % 24:02d}:00:00.000Z" for n in range(60)]
    lanes = ["In Progress"] + ["In Review", "Todo", "Planning"] * 19 + ["Green Light", "In Progress"]
    return [{"createdAt": at, "toState": {"name": lane}} for at, lane in zip(stamps, lanes)]


class TestPlanningsVerdictIsTheSignOff:
    """DRE-5806: a child created after its epic's green light, carrying a FLEET
    routing verdict from three Planning passes and no `mid-epic-verdict`, was
    refused on every sweep for a day, because only the mid-epic tag counted."""

    def test_a_routing_verdict_is_a_mid_epic_sign_off(self):
        assert mid_epic.carries_verdict([ROUTING_FLEET])
        assert mid_epic.promotion_refusal("DRE-2740", AFTER, GREEN_LIGHT, [ROUTING_FLEET]) is None

    def test_a_comment_merely_quoting_a_routing_verdict_is_no_sign_off(self):
        """The marker must OPEN the comment, as `routing_verdict.verdicts_on`
        reads it — a refusal that quotes one is not a verdict."""
        quoted = "the planner said 🧭 routing-verdict: **FLEET** earlier"
        assert not mid_epic.carries_verdict([quoted])

    def test_the_dre_5806_shape_promotes_after_one_planning_pass(self):
        board = _PromotionBoard(created_at=AFTER, comments=[])
        assert board.promote() == 1
        assert board.advanced == [("DRE-2740", "In Progress", reconcile.QUEUE_FROM)]
        assert not any(mid_epic.NO_VERDICT_TAG in b for _, b in board.posted)


class TestNeitherVerdictGoesToPlanningOnce:
    def test_it_is_refused_said_once_and_sent_to_planning(self):
        board = _PromotionBoard(created_at=AFTER, comments=[], routing=())
        assert board.promote() == 0
        assert board.advanced == [("DRE-2740", "Planning", reconcile.QUEUE_FROM)]
        notices = [b for _, b in board.posted if mid_epic.NO_VERDICT_TAG in b]
        assert len(notices) == 1
        notice = notices[0]
        assert "DRE-2740" in notice and "DRE-2700" in notice
        assert "Planning" in notice and "routing verdict" in notice
        assert "mid_epic.py discovery" not in notice

    def test_a_second_sweep_adds_no_second_comment(self):
        board = _PromotionBoard(created_at=AFTER, comments=[], routing=())
        board.promote()
        board.promote()
        assert board.surfaced_once(mid_epic.NO_VERDICT_TAG)

    def test_the_refusal_names_the_epic_and_the_route(self):
        refusal = mid_epic.promotion_refusal("DRE-2740", AFTER, GREEN_LIGHT, [], epic="DRE-2700")
        assert refusal.startswith(f"🚨 {mid_epic.NO_VERDICT_TAG}: DRE-2740")
        assert "DRE-2700" in refusal and "Planning" in refusal
        assert "mid_epic.py discovery" not in refusal

    def test_a_parked_card_is_refused_by_its_destination_and_not_moved(self):
        board = _PromotionBoard(created_at=AFTER, comments=[], routing=(ROUTING_PARKED,))
        assert board.promote() == 0
        assert board.advanced == []
        assert not any(mid_epic.NO_VERDICT_TAG in b for _, b in board.posted)

    def test_a_planned_card_with_no_verdict_is_not_sent_to_planning(self):
        """The move is the mid-epic refusal's, and only its: a card the plan
        anticipated that lacks a routing verdict is refused as it always was."""
        board = _PromotionBoard(created_at=BEFORE, comments=[], routing=())
        assert board.promote() == 0
        assert board.advanced == []


class TestTheGreenLightIsTheNewest:
    """DRE-3624: an epic with more than fifty history entries had its newest
    green light outside `history(last: 50)` — the OLDEST fifty — so the gate
    read an older one, and two planned children read as added after it."""

    def test_the_records_shape_selects_the_newest_history(self):
        q = " ".join(reconcile.EPIC_RECORD_GQL.split())
        assert "history(first: 50)" in q
        assert "history(last: 50)" not in q

    def test_the_epic_read_asks_for_its_newest_50_lane_moves(self, monkeypatch):
        """`mid_epic.read_epic` reads its lane moves off `door_reads.lane_history`
        (DRE-9557), which serves the NEWEST moves, newest first."""
        import door_reads

        asked = []
        monkeypatch.setattr(door_reads, "cards", lambda ids, **kw: [{"identifier": ids[0]}])
        monkeypatch.setattr(door_reads, "children", lambda ident, **kw: [])
        monkeypatch.setattr(door_reads, "lane_history", lambda ids, **kw: asked.append(
            (ids, kw["first"], kw["scope"])) or [{"identifier": ids[0], "history": {
                "pageInfo": {"hasNextPage": True}, "nodes": []}}])
        mid_epic.read_epic(linear_ops, "DRE-3624")
        assert asked == [(["DRE-3624"], 50, "repo")]

    def test_green_light_from_returns_the_newest_entry_given_last(self):
        history = _dre_3624_history()
        assert mid_epic.green_light_from(history) == history[-1]["createdAt"]

    def test_the_epic_read_finds_the_re_green_light(self):
        history = _dre_3624_history()
        newest, oldest = history[-1]["createdAt"], history[0]["createdAt"]

        class _Ops:
            def gql(self, query, variables=None):
                # The epic's card, children and lane moves, read through
                # `door_reads`' copies since DRE-9557.
                return linear_copy_adapter.through_copies(
                    lambda q, v=None: {"issue": {
                        "identifier": "DRE-3624",
                        "history": {"nodes": _linear_history(q, history)}}},
                    linear_copy_adapter.MID_EPIC)(query, variables)

        assert mid_epic.last_green_light(_Ops(), "DRE-3624") == newest
        record = {"history": {"nodes": _linear_history(reconcile.EPIC_RECORD_GQL, history)}}
        assert mid_epic.last_green_light(None, "DRE-3624", issue=record) == newest
        planned = "2026-09-02T12:00:00.000Z"  # after the first green light, before the newest
        added = "2026-09-03T13:00:00.000Z"
        assert oldest < planned < newest < added
        assert mid_epic.promotion_refusal("DRE-5640", planned, newest, []) is None
        assert mid_epic.promotion_refusal("DRE-5841", added, newest, []) is not None


# ===========================================================================
# 2: an addition reaches Backlog and promotes without a new green light
# ===========================================================================
class TestAdditionNeedsNoGreenLight:
    def test_the_addition_lands_in_backlog_with_a_verdict_and_promotes(self):
        ops = _FakeOps(epic_description="The epic.", children=[("DRE-2701", BEFORE)])
        ident = mid_epic.discovery(
            ops, "DRE-2700",
            kind=mid_epic.ADDITION,
            because="a second call site needs the same fix",
            title="fix the second call site",
            body="## What\n- the same fix, one call site along",
        )
        assert ident == "DRE-2740"
        assert ops.created_state("DRE-2740") == lane_contract.QUEUE_LANE
        assert mid_epic.carries_verdict(ops.comments_on("DRE-2740"))

        board = _PromotionBoard(
            created_at=AFTER, comments=ops.comments_on("DRE-2740")
        )
        assert board.promote() == 1
        assert board.visited("DRE-2740") == [lane_contract.QUEUE_LANE, "In Progress"]
        for lane in mid_epic.GREEN_LIGHT_LANES:
            assert lane not in board.visited("DRE-2740")

    def test_an_addition_never_moves_the_epic(self):
        """The green light is what is waived — the epic keeps running."""
        ops = _FakeOps(epic_description="The epic.", epic_state="In Progress")
        mid_epic.discovery(ops, "DRE-2700", kind=mid_epic.ADDITION,
                           because="a second call site needs the same fix",
                           title="fix the second call site", body="- work")
        assert ops.states == []
        assert ops.epic_state == "In Progress"


# ===========================================================================
# 3: an amendment routes the epic back to Planning, re-approval observed
# ===========================================================================
class TestAmendmentReturnsToPlanning:
    def test_an_amendment_moves_the_epic_to_planning_and_creates_no_card(self):
        ops = _FakeOps(epic_description="The epic.", epic_state="In Progress")
        ident = mid_epic.discovery(
            ops, "DRE-2700",
            kind=mid_epic.AMENDMENT,
            because="the fix must be split and its order reversed",
        )
        assert ident is None
        assert ops.created == []
        assert ("DRE-2700", mid_epic.AMENDMENT_STATE) in ops.states
        body = "\n".join(ops.comments_on("DRE-2700"))
        assert mid_epic.AMENDMENT_TAG in body
        assert "the fix must be split and its order reversed" in body

    def test_the_epic_records_that_it_owes_a_re_approval(self):
        ops = _FakeOps(epic_description="The epic.", epic_state="In Progress")
        mid_epic.discovery(ops, "DRE-2700", kind=mid_epic.AMENDMENT,
                           because="the fix must be split and its order reversed")
        artifact = mid_epic.parse_artifact(ops.epic_description)
        assert len(artifact["amendments"]) == 1
        assert artifact["amendments"][0]["re_green_lit"] is None

    def test_the_re_approval_is_observed_and_recorded(self):
        """The epic goes back to Planning, a human green-lights it again, and the
        sweep OBSERVES that — the epic is in an active lane again, read live,
        never an assumption that a return to Planning will be answered."""
        ops = _FakeOps(epic_description="The epic.", epic_state="In Progress")
        mid_epic.discovery(ops, "DRE-2700", kind=mid_epic.AMENDMENT,
                           because="the fix must be split and its order reversed")
        assert ops.epic_state == mid_epic.AMENDMENT_STATE

        ops.epic_state = "In Progress"   # the human re-green-lit it
        ops.green_lit_at = LATER         # ...and the history says when
        report = mid_epic.refresh_epic_growth(ops, "DRE-2700")

        assert report["re_approved"] == ["DRE-2700"]
        artifact = mid_epic.parse_artifact(ops.epic_description)
        assert artifact["amendments"][0]["re_green_lit"] == LATER
        assert mid_epic.REAPPROVAL_TAG in "\n".join(ops.comments_on("DRE-2700"))

    def test_an_amendment_still_waiting_is_not_reported_as_approved(self):
        """The epic is still sitting in Planning — nobody has re-green-lit it."""
        ops = _FakeOps(epic_description="The epic.", epic_state="In Progress")
        mid_epic.discovery(ops, "DRE-2700", kind=mid_epic.AMENDMENT,
                           because="the fix must be split and its order reversed")
        report = mid_epic.refresh_epic_growth(ops, "DRE-2700")
        assert report["re_approved"] == []
        assert mid_epic.parse_artifact(ops.epic_description)["amendments"][0][
            "re_green_lit"
        ] is None
        assert mid_epic.AWAITING_REAPPROVAL in ops.epic_description

    def test_the_re_approval_notice_is_posted_once_ever(self):
        ops = _FakeOps(epic_description="The epic.", epic_state="In Progress")
        mid_epic.discovery(ops, "DRE-2700", kind=mid_epic.AMENDMENT,
                           because="the fix must be split and its order reversed")
        ops.epic_state, ops.green_lit_at = "In Progress", LATER
        mid_epic.refresh_epic_growth(ops, "DRE-2700")
        mid_epic.refresh_epic_growth(ops, "DRE-2700")
        notices = [c for c in ops.comments_on("DRE-2700") if mid_epic.REAPPROVAL_TAG in c]
        assert len(notices) == 1

    def test_an_amended_epic_dragged_to_todo_is_not_re_approved(self):
        """DRE-5347: Todo is not an approval. An amended epic someone drags from
        Planning to Todo still owes its re-approval — the sweep carries it back
        out, and the artifact must not already say it was re-green-lit."""
        ops = _FakeOps(epic_description="The epic.", epic_state="In Progress")
        mid_epic.discovery(ops, "DRE-2700", kind=mid_epic.AMENDMENT,
                           because="the fix must be split and its order reversed")
        ops.epic_state = "Todo"
        report = mid_epic.refresh_epic_growth(ops, "DRE-2700")
        assert report["re_approved"] == []
        assert mid_epic.parse_artifact(ops.epic_description)["amendments"][0][
            "re_green_lit"
        ] is None
        assert mid_epic.REAPPROVAL_TAG not in "\n".join(ops.comments_on("DRE-2700"))


class TestTodoIsNotAGreenLight:
    """DRE-5347: the move to In Progress is the only approval. A history entry
    into Todo — an epic dragged there from Green Light unapproved — must not
    stamp a green light, or the children filed after it read as approved."""

    def test_a_todo_entry_is_not_a_green_light(self):
        history = [{"createdAt": GREEN_LIGHT, "toState": {"name": "Todo"}}]
        assert mid_epic.green_light_from(history) is None

    def test_the_in_progress_entry_is_the_green_light_not_a_later_todo(self):
        history = [
            {"createdAt": GREEN_LIGHT, "toState": {"name": "In Progress"}},
            {"createdAt": LATER, "toState": {"name": "Todo"}},
        ]
        assert mid_epic.green_light_from(history) == GREEN_LIGHT

    def test_the_green_light_lanes_are_the_promoters_activation_set(self):
        """Two readers of one fact: what reconcile promotes under and what this
        module records as a green light. Pinned together so they cannot drift."""
        assert mid_epic.EPIC_ACTIVE_LANES == reconcile.EPIC_ACTIVE_STATES
        assert "Todo" not in mid_epic.EPIC_ACTIVE_LANES


# ===========================================================================
# 5: the artifact moves in the same motion, and silent growth is surfaced
# ===========================================================================
class TestArtifactMovesWithTheCard:
    def test_the_addition_writes_the_epic_artifact_in_the_same_motion(self):
        ops = _FakeOps(epic_description="The epic.", children=[("DRE-2701", BEFORE)])
        mid_epic.discovery(ops, "DRE-2700", kind=mid_epic.ADDITION,
                           because="a second call site needs the same fix",
                           title="fix the second call site", body="- work")
        assert ops.descriptions, "the epic's artifact was never written"
        artifact = mid_epic.parse_artifact(ops.epic_description)
        assert artifact["additions"] == [
            {"id": "DRE-2740", "because": "a second call site needs the same fix"}
        ]

    def test_the_original_epic_body_survives_the_update(self):
        ops = _FakeOps(epic_description="# The epic\n\nThe CEO-readable summary.")
        mid_epic.discovery(ops, "DRE-2700", kind=mid_epic.ADDITION,
                           because="a second call site needs the same fix",
                           title="fix the second call site", body="- work")
        assert "The CEO-readable summary." in ops.epic_description

    def test_a_second_motion_appends_rather_than_replacing(self):
        ops = _FakeOps(epic_description="The epic.")
        mid_epic.discovery(ops, "DRE-2700", kind=mid_epic.ADDITION,
                           because="a second call site needs the same fix",
                           title="one", body="- work")
        mid_epic.discovery(ops, "DRE-2700", kind=mid_epic.ADDITION,
                           because="a third call site too",
                           title="two", body="- work")
        ids = [a["id"] for a in mid_epic.parse_artifact(ops.epic_description)["additions"]]
        assert ids == ["DRE-2740", "DRE-2741"]

    def test_a_justification_containing_the_separator_round_trips(self):
        """The record is parsed back on every sweep, so a justification that
        happens to contain the field separator must not shear the record it
        was written into."""
        because = "the fix must be split — and its order reversed"
        ops = _FakeOps(epic_description="The epic.", epic_state="In Progress")
        mid_epic.discovery(ops, "DRE-2700", kind=mid_epic.AMENDMENT, because=because)
        ops.epic_state = "In Progress"  # re-green-lit, so the settled tail is written
        mid_epic.discovery(ops, "DRE-2700", kind=mid_epic.ADDITION, because=because,
                           title="one", body="- work")
        artifact = mid_epic.parse_artifact(ops.epic_description)
        assert artifact["amendments"][0]["because"] == because
        assert artifact["amendments"][0]["re_green_lit"] is not None
        assert artifact["additions"][0]["because"] == because

    def test_a_multi_line_justification_is_recorded_as_one_line(self):
        """It is a ONE-LINE justification: a pasted paragraph must not break the
        record open, and it must not be silently truncated either."""
        ops = _FakeOps(epic_description="The epic.")
        mid_epic.discovery(ops, "DRE-2700", kind=mid_epic.ADDITION,
                           because="a second call site\nneeds\tthe same fix",
                           title="one", body="- work")
        recorded = mid_epic.parse_artifact(ops.epic_description)["additions"][0]
        assert recorded["because"] == "a second call site needs the same fix"

    def test_a_card_added_without_the_artifact_changing_is_surfaced(self):
        """The hand-add: somebody creates the sibling in Linear directly. The
        epic grew and its plan did not move — say so."""
        ops = _FakeOps(
            epic_description="The epic.",
            children=[("DRE-2701", BEFORE), ("DRE-2740", AFTER)],
            green_lit_at=GREEN_LIGHT,
        )
        report = mid_epic.refresh_epic_growth(ops, "DRE-2700")
        assert report["unrecorded"] == ["DRE-2740"]
        assert mid_epic.UNRECORDED_TAG in "\n".join(ops.comments_on("DRE-2700"))

    def test_a_recorded_addition_is_not_surfaced(self):
        """Guard the guard: the surfacing must key on the artifact, not on the
        card being new."""
        ops = _FakeOps(epic_description="The epic.", children=[("DRE-2701", BEFORE)],
                       green_lit_at=GREEN_LIGHT)
        mid_epic.discovery(ops, "DRE-2700", kind=mid_epic.ADDITION,
                           because="a second call site needs the same fix",
                           title="fix the second call site", body="- work")
        report = mid_epic.refresh_epic_growth(ops, "DRE-2700")
        assert report["unrecorded"] == []

    def test_the_silent_growth_notice_is_posted_once_per_card(self):
        ops = _FakeOps(epic_description="The epic.",
                       children=[("DRE-2740", AFTER)], green_lit_at=GREEN_LIGHT)
        mid_epic.refresh_epic_growth(ops, "DRE-2700")
        mid_epic.refresh_epic_growth(ops, "DRE-2700")
        notices = [c for c in ops.comments_on("DRE-2700") if mid_epic.UNRECORDED_TAG in c]
        assert len(notices) == 1

    def test_nothing_is_surfaced_when_the_green_light_cannot_be_read(self):
        """Unknown is unknown: without the approval timestamp every child looks
        equally new, and accusing the whole roster of silent accretion is a
        confident wrong answer (console-honesty rule 2)."""
        ops = _FakeOps(epic_description="The epic.",
                       children=[("DRE-2740", AFTER)], green_lit_at=None)
        report = mid_epic.refresh_epic_growth(ops, "DRE-2700")
        assert report["unrecorded"] == []


# ===========================================================================
# 6: growth is legible — both counts, on the epic
# ===========================================================================
class TestGrowthIsLegible:
    def test_both_counts_are_rendered_on_the_epic(self):
        ops = _FakeOps(
            epic_description="The epic.",
            children=[(f"DRE-27{n:02d}", BEFORE) for n in range(9)]
            + [(f"DRE-28{n:02d}", AFTER) for n in range(5)],
            green_lit_at=GREEN_LIGHT,
        )
        report = mid_epic.refresh_epic_growth(ops, "DRE-2700")
        assert (report["green_lit"], report["current"]) == (9, 14)
        assert "9" in ops.epic_description and "14" in ops.epic_description
        parsed = mid_epic.parse_artifact(ops.epic_description)
        assert parsed["green_lit"] == 9
        assert parsed["current"] == 14

    def test_an_unknown_green_light_count_renders_unknown_not_zero(self):
        """A "green-lit at 0 cards" line invents an approval that never
        happened — the one conclusion the number must never fabricate."""
        line = mid_epic.growth_line("DRE-2700", None, 14)
        assert "unknown" in line.lower()
        assert "0 cards" not in line
        assert "green-lit at 14" not in line, (
            "and never the CURRENT count either — that reads as an approval of "
            "everything on the epic right now"
        )

    def test_the_growth_line_says_both_numbers(self):
        line = mid_epic.growth_line("DRE-2700", 9, 14)
        assert "9" in line and "14" in line and "DRE-2700" in line

    # The pass's epic record is stubbed too (DRE-3644): the report reads its
    # epics through it first, and an unstubbed read would reach Linear.
    def test_the_sweep_reports_growth_for_this_repos_active_epics(self):
        with patch.object(reconcile, "epic_records", return_value={}), \
                patch.object(mid_epic, "refresh_epic_growth") as refresh:
            refresh.return_value = {
                "green_lit": 9, "current": 14, "unrecorded": [], "re_approved": [],
            }
            reconcile.report_epic_growth({"DRE-2700"})
        refresh.assert_called_once()
        assert refresh.call_args.args[1] == "DRE-2700"

    def test_a_growth_read_that_fails_never_fails_the_sweep(self):
        with patch.object(reconcile, "epic_records", return_value={}), \
                patch.object(
                    mid_epic, "refresh_epic_growth",
                    side_effect=RuntimeError("linear down"),
                ):
            reconcile.report_epic_growth({"DRE-2700"})  # must not raise


# ===========================================================================
# 7: a card has no children — the sub-issue is refused, loudly
# ===========================================================================
class TestACardHasNoChildren:
    def test_a_sub_issue_of_a_plain_card_is_refused(self):
        refusal = mid_epic.subissue_refusal(
            "deploy-console.sh records a mutable tag", has_children=False
        )
        assert refusal is not None

    def test_the_refusal_names_the_reclassification_consequence(self):
        """"Refused" is not enough — the writer's next move is a suffix or a
        sub-issue, and both are wrong. Say what giving a card children DOES."""
        refusal = mid_epic.subissue_refusal("a plain card", has_children=False)
        low = refusal.lower()
        assert "agent:planner" in low
        assert "promot" in low, "the consequence is that it stops being promoted"
        assert "sibling" in low, "the refusal must name the route that works"

    @pytest.mark.parametrize(
        "title,has_children,shape",
        [
            ("[EPIC] the intake front door", False, None),
            ("[epic] lowercase counts too", False, None),
            ("an epic that already has children", True, None),
            # The stamp is what carries an epic whose title says nothing and
            # whose children do not exist yet (DRE-3038) — the case
            # `agent:planner` used to cover.
            ("the intake front door", False, "epic"),
        ],
    )
    def test_a_real_epic_is_not_refused(self, title, has_children, shape):
        assert mid_epic.subissue_refusal(title, has_children, shape) is None

    def test_the_planner_label_alone_is_no_longer_an_epic(self):
        """DRE-3038: `agent:planner` says the planner OWNS the card, not that
        the card is an epic — and every card dispatched to `plan.yml` from
        Planning carries it. A one-off wearing it may not be given children."""
        assert mid_epic.subissue_refusal("a one-off in Planning", False) is not None
        assert mid_epic.subissue_refusal(
            "a one-off in Planning", False, "one-off"
        ) is not None

    def test_the_epic_test_matches_the_classifier_that_causes_the_harm(self):
        """The refusal exists because `validate_card.infer_agent_label` reads
        children as epic-ness. If the two ever disagree the guard is guarding
        the wrong thing."""
        import validate_card

        assert validate_card.infer_agent_label("a plain card", False, []) == "agent:engineer"
        assert validate_card.infer_agent_label("a plain card", True, []) == "agent:planner"

    # --- the wiring: the create seam itself refuses ------------------------
    def test_cmd_subissue_refuses_a_card_parent_and_creates_nothing(self):
        with patch.object(linear_ops, "get_issue") as get_issue, patch.object(
            linear_ops, "_issue_label_names", return_value=["agent:engineer", "repo:atlas",
                                                            "initiative:bureau"]
        ), patch.object(
            linear_ops, "_issue_has_children", return_value=False
        ), patch.object(
            linear_ops, "comment_bodies", return_value=[]
        ), patch.object(linear_ops, "gql") as gql:
            get_issue.return_value = {
                "id": "uuid-2716", "identifier": "DRE-2716",
                "title": "a plain card", "team": {"id": "team-1"},
                "labels": {"nodes": [{"name": "agent:engineer"}]},
            }
            with pytest.raises(linear_ops.LinearError) as err:
                linear_ops.cmd_subissue("DRE-2716", "a finding", "## What\n- work")
        assert "agent:planner" in str(err.value)
        gql.assert_not_called()

    def test_cmd_subissue_still_creates_a_child_of_a_real_epic(self):
        """Guard the guard: the planner's own path must be untouched."""
        with patch.object(linear_ops, "get_issue") as get_issue, patch.object(
            linear_ops, "_issue_label_names",
            return_value=["agent:planner", "repo:atlas", "initiative:bureau"],
        ), patch.object(
            linear_ops, "_issue_has_children", return_value=False
        ), patch.object(linear_ops, "state_id", return_value="state-backlog"
        ), patch.object(linear_ops, "_team_label_ids", return_value=["l1"]
        ), patch.object(linear_ops, "gql") as gql:
            get_issue.return_value = {
                "id": "uuid-2700", "identifier": "DRE-2700",
                "title": "[EPIC] the front door", "team": {"id": "team-1"},
                "labels": {"nodes": [{"name": "agent:planner"}]},
            }
            gql.return_value = {
                "issueCreate": {
                    "success": True,
                    "issue": {"id": "uuid-2740", "identifier": "DRE-2740",
                              "url": "https://linear.app/x/DRE-2740"},
                }
            }
            created = linear_ops.cmd_subissue("DRE-2700", "a child", "## What\n- work")
        assert gql.called
        assert created["identifier"] == "DRE-2740", (
            "the mid-epic route needs the identifier it just created so it can "
            "record the growth on the epic in the same motion"
        )


# ===========================================================================
# 8: a hand-built card is BORN with its routing verdict (DRE-3342)
# ===========================================================================
#
# The recipe that worked was three commands in one minute — discovery, then
# `routing_verdict.py stamp`, then set-state — and the window between the first
# two belongs to the lane guard: it judges the CREATE as a transition, finds no
# 🧭 routing-verdict comment (discovery stamps 🔎 mid-epic-verdict, a different
# tag the guard does not read) and returns the card to Intake with
# `guard:returned` before the stamp can land. Every hand-built card of the week
# of 2026-09-08 carries that tag for this reason, which makes the guard's own
# count of jammed work lie.
#
# So `--verdict` makes the two writes one motion. The order stays load-bearing:
# card → routing stamp → mid-epic verdict → growth, so a crash leaves the safe
# half. (The last two swapped in DRE-3343 — an epic at Linear's comment cap
# fails the growth write EVERY time, not just on a crash, and with growth
# second it took the verdict with it.)
class TestBornWithItsRoutingVerdict:
    def _file(self, ops, **kw):
        return mid_epic.discovery(
            ops, "DRE-2700",
            kind=mid_epic.ADDITION,
            because="a second call site needs the same fix",
            title="fix the second call site",
            body="## What\n- the same fix, one call site along",
            **kw,
        )

    def test_the_card_is_born_carrying_the_routing_verdict(self):
        """One 🧭 comment, and exactly one — the stamp is a verdict, and a card
        leaving Planning carries one."""
        ops = _FakeOps(epic_description="The epic.")
        with _stamping_into(ops):
            ident = self._file(ops, verdict="WORKBENCH")
        assert len(_routing_stamps(ops, ident)) == 1
        assert routing_verdict.verdict_on(ops.comments_on(ident)) == "WORKBENCH"

    def test_a_non_promotable_verdict_brings_its_marks_with_it(self):
        """`--verdict` implies the labels the verdict declares, via `marks()`,
        so the caller cannot half-stamp the card. OPERATOR's since DRE-6227:
        `operator-step` and `no-code`, never the CEO's `hand-built`."""
        ops = _FakeOps(epic_description="The epic.")
        with _stamping_into(ops):
            ident = self._file(ops, verdict="OPERATOR")
        assert ops.labels_on(ident) == list(routing_verdict.marks("OPERATOR"))
        assert "operator-step" in ops.labels_on(ident)
        assert "hand-built" not in ops.labels_on(ident)

    def test_a_workbench_discovery_still_lands_in_backlog_marked(self):
        """DRE-5321 re-points WORKBENCH at Hand-work, which is where the SWEEP
        carries it. Filing is unchanged: the card is born in Backlog, carrying
        the marks its verdict declares — none since DRE-6227 — and no state
        write moves it anywhere at creation."""
        ops = _FakeOps(epic_description="The epic.")
        with _stamping_into(ops):
            ident = self._file(ops, verdict="WORKBENCH")
        created = next(c for c in ops.created if c["identifier"] == ident)
        assert created["state"] == lane_contract.QUEUE_LANE
        assert [s for s in ops.states if s[0] == ident] == []
        assert ops.labels_on(ident) == list(routing_verdict.marks("WORKBENCH")) == []

    def test_an_operator_card_is_born_operator_step_and_no_code(self):
        ops = _FakeOps(epic_description="The epic.")
        with _stamping_into(ops):
            ident = self._file(ops, verdict="OPERATOR")
        assert ops.labels_on(ident) == ["operator-step", "no-code"]

    def test_a_fleet_card_is_stamped_and_marked_with_nothing(self):
        """Guard the guard: the marks come from the verdict, not from the flag
        being present — FLEET declares none."""
        ops = _FakeOps(epic_description="The epic.")
        with _stamping_into(ops):
            ident = self._file(ops, verdict="FLEET")
        assert routing_verdict.verdict_on(ops.comments_on(ident)) == "FLEET"
        assert ops.labels_on(ident) == []

    def test_the_stamp_lands_first_of_the_writes(self):
        """ORDER IS LOAD-BEARING: card → routing stamp → mid-epic verdict →
        growth. A crash between any two leaves the safe half — a card whose
        growth the epic never recorded is surfaced on the next sweep, and one
        with no mid-epic verdict cannot promote.

        The stamp is what THIS card pins, and it is first because the lane
        guard judges the create itself and reads that comment. The two writes
        after it swapped in DRE-3343: an epic at Linear's 2,000-comment cap
        fails the growth write every time, and with growth second that took
        four discovery cards' verdicts with it. The safe half of a permanent
        failure is the verdict, so the verdict goes first.
        """
        ops = _FakeOps(epic_description="The epic.")
        with _stamping_into(ops):
            ident = self._file(ops, verdict="WORKBENCH")
        created = ops.first("subissue", ident)
        stamped = ops.first("comment", ident, routing_verdict.VERDICT_MARK)
        judged = ops.first("comment", ident, mid_epic.VERDICT_TAG)
        growth = ops.first("description", "DRE-2700")
        assert created < stamped < judged < growth

    def test_the_mid_epic_verdict_still_lands(self):
        """The routing verdict answers "who builds this"; the 🔎 mid-epic
        verdict is the layer-1 judgement the card carries into an approved
        epic. Two different facts — the new flag replaces neither."""
        ops = _FakeOps(epic_description="The epic.")
        with _stamping_into(ops):
            ident = self._file(ops, verdict="WORKBENCH")
        assert mid_epic.carries_verdict(ops.comments_on(ident))

    def test_the_stamp_reads_the_justification_when_no_why_is_given(self):
        ops = _FakeOps(epic_description="The epic.")
        with _stamping_into(ops):
            ident = self._file(ops, verdict="WORKBENCH")
        assert "a second call site needs the same fix" in _routing_stamps(ops, ident)[0]

    def test_an_explicit_why_is_what_the_stamp_says(self):
        ops = _FakeOps(epic_description="The epic.")
        with _stamping_into(ops):
            ident = self._file(ops, verdict="WORKBENCH",
                               why="it needs a live console session to check")
        assert "it needs a live console session to check" in _routing_stamps(ops, ident)[0]

    def test_a_second_stamp_on_that_card_is_refused(self):
        """The card is stamped, so `routing_verdict.py stamp` afterwards is the
        no-op it should be — the recipe's second command now finds the work
        done rather than doubling the verdict."""
        ops = _FakeOps(epic_description="The epic.")
        with _stamping_into(ops):
            ident = self._file(ops, verdict="WORKBENCH")
            before = len(ops.comments_on(ident))
            assert routing_verdict.stamp_card(ident, "WORKBENCH", "again") == 1
        assert len(ops.comments_on(ident)) == before
        assert len(_routing_stamps(ops, ident)) == 1

    # --- without the flag, nothing moves -----------------------------------
    def test_without_the_flag_no_routing_verdict_is_written(self):
        ops = _FakeOps(epic_description="The epic.")
        with _stamping_into(ops):
            ident = self._file(ops)
        assert _routing_stamps(ops, ident) == []
        assert ops.labels_on(ident) == []

    def test_without_the_flag_nothing_is_added_to_the_motion(self):
        """The whole write log, pinned: create the card, post the mid-epic
        verdict, record the growth on the epic. The flag adds nothing when it
        is absent — no stamp, no label, no extra write.

        The last two were the other way round until DRE-3343 reversed them;
        this test pins that the routing flag is not what reordered them.
        """
        ops = _FakeOps(epic_description="The epic.")
        with _stamping_into(ops):
            ident = self._file(ops)
        assert [(kind, target) for kind, target, _ in ops.log] == [
            ("subissue", ident),
            ("comment", ident),
            ("description", "DRE-2700"),
            ("advance", ident),  # DRE-10054: then to Planning for its routing verdict
        ]

    # --- refused before anything is created --------------------------------
    @pytest.mark.parametrize("name", ["PARKED", "NEEDS WORK", "SOMEDAY", ""])
    def test_a_verdict_the_route_cannot_file_is_refused_before_creation(self, name):
        """A verdict that sends the card anywhere but the build lane makes a
        sibling nobody picks up. Refused pre-creation, like every other refusal
        here: a card created and then questioned is already in Backlog."""
        ops = _FakeOps(epic_description="The epic.")
        with _stamping_into(ops), pytest.raises(mid_epic.DiscoveryRefused) as err:
            self._file(ops, verdict=name)
        assert ops.created == []
        assert ops.comments == []
        for fileable in mid_epic.fileable_verdicts():
            assert fileable in str(err.value)
            # ...and the lane each one lands in, read off the vocabulary
            # (DRE-5321): FLEET in In Progress since the flip (DRE-7120),
            # WORKBENCH and OPERATOR in Hand-work.
            assert f"{fileable} → {routing_verdict.destination(fileable)}" in str(err.value)

    def test_the_verdicts_a_discovery_may_carry_are_the_ones_that_build(self):
        """Derived from the vocabulary, never restated: the fileable verdicts
        are exactly those the sweep carries out of Backlog (DRE-5321). FLEET
        lands in In Progress (DRE-7120) and WORKBENCH and OPERATOR in
        Hand-work, so "the lane a sibling is picked up in" is no longer one
        lane. PARKED stays in Backlog and NEEDS WORK goes back to Planning;
        neither is a card anybody builds."""
        assert mid_epic.fileable_verdicts() == ("FLEET", "WORKBENCH", "OPERATOR")
        assert mid_epic.fileable_verdicts() == tuple(
            v for v in routing_verdict.verdicts() if routing_verdict.sweep_promotes(v))
        for name in mid_epic.fileable_verdicts():
            assert routing_verdict.sweep_promotes(name)
            assert routing_verdict.destination(name) in lane_contract.lane_names()
        # The one-lane constant is gone (spelled in two halves so the card's
        # `grep -rn` for it over scripts and tests prints nothing).
        assert "DISCOVERY" + "_LANE" not in vars(mid_epic)

    def test_the_verdict_name_is_read_case_insensitively(self):
        ops = _FakeOps(epic_description="The epic.")
        with _stamping_into(ops):
            ident = self._file(ops, verdict=" workbench ")
        assert routing_verdict.verdict_on(ops.comments_on(ident)) == "WORKBENCH"

    def test_an_amendment_cannot_be_given_a_verdict(self):
        """An amendment creates no card, so there is nothing to stamp — and a
        flag that silently did nothing would read as a card that was routed."""
        ops = _FakeOps(epic_description="The epic.", epic_state="In Progress")
        with pytest.raises(mid_epic.DiscoveryRefused) as err:
            mid_epic.discovery(ops, "DRE-2700", kind=mid_epic.AMENDMENT,
                               because="the fix must be split", verdict="WORKBENCH")
        assert mid_epic.AMENDMENT in str(err.value)
        assert ops.states == [] and ops.comments == []

    # --- the CLI the recipe is typed at ------------------------------------
    def test_the_cli_takes_the_verdict_and_its_reason(self):
        args = mid_epic._parse_argv(
            ["--kind", "addition", "--because", "a second call site",
             "--verdict", "WORKBENCH", "--why", "it needs a live session"]
        )
        assert args["verdict"] == "WORKBENCH"
        assert args["why"] == "it needs a live session"

    def test_the_cli_passes_them_through(self):
        """The flag is only real if `cmd_discovery` hands it to `discovery` —
        the seam a person actually types at."""
        with patch.object(mid_epic, "discovery", return_value="DRE-2740") as filed:
            mid_epic.cmd_discovery(
                "DRE-2700", "--kind", "addition", "--because", "a second call site",
                "--title", "one", "--body", "- work",
                "--verdict", "WORKBENCH", "--why", "it needs a live session",
            )
        assert filed.call_args.kwargs["verdict"] == "WORKBENCH"
        assert filed.call_args.kwargs["why"] == "it needs a live session"

    def test_the_module_hands_a_writer_the_flag(self):
        """A flag nobody can find is a flag nobody types: the CLI section of
        the module's own docstring is where the recipe is read."""
        assert "--verdict" in (mid_epic.__doc__ or "")


class TestTheSiblingLandsInTheQueueLane:
    """A discovery's sibling lands in `lane_contract.QUEUE_LANE` (DRE-6746):
    the planning exit's destination — `Backlog` under the shipped contract,
    `Queued` the day DRE-6742 moves the exit. The write is the create seam's
    (`linear_ops.cmd_subissue`, DRE-6744); the words this route puts on a card
    name the same lane."""

    BODY = (
        "The second call site needs the same fix as the first.\n\n"
        "## Acceptance criteria\n- [ ] the second call site is fixed"
    )

    @pytest.mark.parametrize("flipped", [False, True], ids=["shipped", "flipped"])
    def test_the_sibling_lands_in_the_queue_lane(self, tmp_path, monkeypatch, flipped):
        if flipped:
            monkeypatch.setattr(linear_ops, "QUEUE_LANE", "Queued")
        ops = _CreatingOps(tmp_path, epic_description="The epic.")
        ident = mid_epic.discovery(
            ops, "DRE-2700", kind=mid_epic.ADDITION,
            because="a second call site needs the same fix",
            title="bureau-pipeline: fix the second call site", body=self.BODY,
        )
        expected = "Queued" if flipped else lane_contract.QUEUE_LANE
        assert ops.created_state(ident) == expected
        assert ops.states == [], "the create is the only lane write"

    def test_the_route_imports_the_queue_lane_from_the_contract(self):
        assert mid_epic.QUEUE_LANE is lane_contract.QUEUE_LANE

    @pytest.mark.parametrize("lane", ["Queued", "Backlog"])
    def test_a_refused_verdict_names_the_queue_lane(self, monkeypatch, lane):
        monkeypatch.setattr(mid_epic, "QUEUE_LANE", lane)
        text = mid_epic.verdict_problem(mid_epic.ADDITION, "PARKED")
        assert f"the sweep carries out of {lane}," in text, text

    @pytest.mark.parametrize("lane", ["Queued", "Backlog"])
    def test_the_sign_off_refusal_names_the_queue_lane(self, monkeypatch, lane):
        monkeypatch.setattr(mid_epic, "QUEUE_LANE", lane)
        text = mid_epic.promotion_refusal("DRE-2740", AFTER, GREEN_LIGHT, [])
        assert f"back in {lane} with that verdict" in text, text


# ===========================================================================
# DRE-10054: an addition filed without a routing verdict goes to Planning
# ===========================================================================
EPIC_9179 = "DRE-9179"
TITLE_9918 = ("agent-bureau: the read door answers a one-card /cards read "
              "within the client's eight seconds")
BECAUSE_9918 = "the read door's one-card read outlasts the client's timeout"
BODY_9918 = "The read door answers a one-card read.\n\n## Acceptance criteria\n- [ ] it answers"


class TestAnAdditionWithoutAVerdictGoesToPlanning:
    """DRE-9824's build filed DRE-9918 into epic DRE-9179 with no `--verdict`.
    It stood in Queued carrying `🔎 mid-epic-verdict` and no `🧭
    routing-verdict`: the sweep refused it `routing-no-verdict` on every pass,
    and the 🔎 comment signs it off as far as the mid-epic gate goes
    (DRE-5900), so the sweep's own Planning move never fired. A person moved it
    21 hours later.

    Now discovery itself sends such a card to Planning, with the same
    from-lane-guarded move the sweep's `_send_to_planning` makes — as its own
    lane write, no sooner than 30 seconds after the create, because a move
    five seconds after a create never reached the relay (DRE-8390)."""

    def _replay(self, monkeypatch, tmp_path, ops, clock, *extra):
        """`discovery DRE-9179 --kind addition …` typed at the CLI, with the
        fake `linear_ops` and the injected clock standing in for Linear and
        for time."""
        body = tmp_path / "DRE-9918.md"
        body.write_text(BODY_9918)
        real = mid_epic.discovery
        monkeypatch.setattr(mid_epic, "discovery",
                            lambda _lops, epic, **kw: real(ops, epic, **kw))
        # raising=False: on a tree with no wait the replay still runs, and
        # fails on the move it never made rather than on a missing name.
        monkeypatch.setattr(mid_epic, "_clock", clock, raising=False)
        monkeypatch.setattr(mid_epic, "_sleep", clock.sleep, raising=False)
        mid_epic.cmd_discovery(
            EPIC_9179, "--kind", "addition", "--because", BECAUSE_9918,
            "--title", TITLE_9918, "--body", str(body),
            "--label", "repo:agent-bureau", *extra,
        )

    def _ops(self, clock):
        return _FakeOps(epic_description="The epic.", epic=EPIC_9179,
                        children=[("DRE-9180", BEFORE)], clock=clock)

    def test_dre_9918_s_filing_is_created_judged_recorded_then_sent_to_planning(
            self, monkeypatch, tmp_path, capsys):
        clock = _Clock()
        ops = self._ops(clock)
        self._replay(monkeypatch, tmp_path, ops, clock)

        ident = ops.created[0]["identifier"]
        assert capsys.readouterr().out.strip().splitlines()[-1] == ident
        assert (ops.created[0]["parent"], ops.created[0]["title"]) == (EPIC_9179, TITLE_9918)
        assert ops.flags[ident] == ("--label", "repo:agent-bureau")
        # 🔎 posted, no 🧭 — the filer passed no --verdict.
        assert mid_epic.VERDICT_TAG in "\n".join(ops.comments_on(ident))
        assert _routing_stamps(ops, ident) == []
        # The growth record is written on the epic.
        recorded = mid_epic.parse_artifact(ops.epic_description)["additions"]
        assert [a["id"] for a in recorded] == [ident]
        # Then the card is advanced from the queue to Planning — the sweep's
        # own move, guarded on every name the queue carries.
        assert mid_epic.SIGN_OFF_STATE == "Planning"
        assert ops.advanced == [(ident, "Planning", reconcile.QUEUE_FROM)]
        created = ops.first("subissue", ident)
        judged = ops.first("comment", ident, mid_epic.VERDICT_TAG)
        grown = ops.first("description", EPIC_9179)
        moved = ops.first("advance", ident)
        assert created < judged < grown < moved, ops.log
        # At least 30 seconds after the create, read off the injected clock.
        waited = ops.at[("advance", ident)] - ops.at[("subissue", ident)]
        assert waited >= 30, waited
        assert mid_epic.PLANNING_MOVE_DELAY_S == 30

    def test_the_wait_is_measured_from_the_create(self, monkeypatch, tmp_path):
        """The writes between the create and the move count toward the 30
        seconds: twelve spent on the epic's growth leave eighteen to wait."""
        clock = _Clock()
        ops = self._ops(clock)
        grow = ops.set_description

        def slow_growth(identifier, body):
            clock.now += 12
            grow(identifier, body)

        ops.set_description = slow_growth
        self._replay(monkeypatch, tmp_path, ops, clock)
        assert clock.slept == [pytest.approx(18)]
        ident = ops.created[0]["identifier"]
        assert ops.at[("advance", ident)] - ops.at[("subissue", ident)] == pytest.approx(30)

    def test_writes_that_already_took_thirty_seconds_wait_no_more(self, monkeypatch, tmp_path):
        clock = _Clock()
        ops = self._ops(clock)
        grow = ops.set_description

        def slow_growth(identifier, body):
            clock.now += 45
            grow(identifier, body)

        ops.set_description = slow_growth
        self._replay(monkeypatch, tmp_path, ops, clock)
        assert clock.slept == []
        assert [a[1] for a in ops.advanced] == ["Planning"]

    def test_the_same_filing_with_a_verdict_is_stamped_and_not_moved(
            self, monkeypatch, tmp_path):
        clock = _Clock()
        ops = self._ops(clock)
        with _stamping_into(ops):
            self._replay(monkeypatch, tmp_path, ops, clock, "--verdict", "FLEET")
        ident = ops.created[0]["identifier"]
        assert routing_verdict.verdict_on(ops.comments_on(ident)) == "FLEET"
        assert ops.advanced == []
        assert clock.slept == []

    @pytest.mark.parametrize("failure", [
        linear_ops.LinearError("Linear answered 503"), False,
    ], ids=["raised", "refused"])
    def test_a_failed_move_prints_the_card_and_exits_non_zero(
            self, monkeypatch, tmp_path, capsys, failure):
        clock = _Clock()
        ops = self._ops(clock)
        ops.advance_fails = failure
        with pytest.raises(SystemExit) as exit_:
            self._replay(monkeypatch, tmp_path, ops, clock)
        ident = ops.created[0]["identifier"]
        # The new card's identifier is still printed for the filer.
        assert capsys.readouterr().out.strip().splitlines()[-1] == ident
        assert exit_.value.code not in (0, None)
        error = str(exit_.value.code)
        assert ident in error
        assert f"in {mid_epic.QUEUE_LANE} with no routing verdict" in error, error
        assert "Planning" in error and "person" in error, error
        # Everything before the move still happened.
        assert mid_epic.VERDICT_TAG in "\n".join(ops.comments_on(ident))
        assert [a["id"] for a in mid_epic.parse_artifact(ops.epic_description)["additions"]] == [ident]

    def test_the_route_raises_the_failed_move_naming_the_card(self):
        """`discovery()` callers other than the CLI learn the card EXISTS: the
        failure carries its identifier, so nobody files it a second time."""
        ops = _FakeOps(epic_description="The epic.")
        ops.advance_fails = linear_ops.LinearError("Linear answered 503")
        with pytest.raises(mid_epic.PlanningMoveFailed) as err:
            mid_epic.discovery(ops, "DRE-2700", kind=mid_epic.ADDITION,
                               because="a second call site needs the same fix",
                               title="fix the second call site", body="- work")
        assert err.value.identifier == "DRE-2740"
        assert "DRE-2740" in str(err.value)

    @staticmethod
    def _says_planning(text: str) -> bool:
        flat = " ".join(text.replace("`", "").split()).lower()
        return "without --verdict goes to planning for its" in flat

    def test_the_module_docstring_says_it(self):
        doc = mid_epic.__doc__ or ""
        assert self._says_planning(doc.split("CLI:")[0])
        assert "Without the flag nothing changes" not in " ".join(doc.split())

    def test_the_cli_help_says_it(self):
        doc = mid_epic.__doc__ or ""
        assert self._says_planning(doc.split("CLI:", 1)[1])

    def test_the_card_standard_says_it(self):
        text = (ROOT / "standards" / "card-quality.md").read_text()
        section = text.split("## Mid-epic discovery", 1)[1].split("\n## ", 1)[0]
        assert self._says_planning(section)
        assert "DRE-10054" in section


def _routing_stamps(ops, identifier) -> list:
    """Every 🧭 routing-verdict comment on `identifier`. The marker must OPEN
    the body — `routing_verdict.verdicts_on` reads it the same way, because a
    body that merely quotes a verdict carries none."""
    return [
        body for body in ops.comments_on(identifier)
        if body.lstrip().startswith(routing_verdict.VERDICT_MARK)
    ]


def _stamping_into(ops):
    """`routing_verdict.stamp_card` takes its I/O from the `linear_ops` module
    it imports, not from the ops module `mid_epic` is handed — it is THE one
    write path and DRE-3342 adds a caller to it, not a second one. So the fake
    stands in for `linear_ops` too, and every write the stamp makes lands in
    the same log the rest of the motion is read from."""
    stack = contextlib.ExitStack()
    for name, verb in (("comment_bodies", ops.comment_bodies),
                       ("cmd_comment", ops.cmd_comment),
                       ("add_label", ops.add_label),
                       ("get_issue", ops.get_issue)):
        stack.enter_context(patch.object(linear_ops, name, side_effect=verb))
    return stack


# ===========================================================================
# The record: the route only exists for a writer who can find it
# ===========================================================================
class TestTheRouteIsWrittenDown:
    ADR = ROOT / "architecture" / "decisions" / "adr-mid-epic-discovery.md"
    STANDARD = ROOT / "standards" / "card-quality.md"

    def test_the_adr_records_the_decision(self):
        text = " ".join(self.ADR.read_text().split())  # unwrap prose line breaks
        assert "DRE-2739" in text
        for fact in (
            mid_epic.THE_QUESTION,
            "No new green light",
            "A card has no children",
        ):
            assert fact.lower() in text.lower(), f"the ADR does not record: {fact}"

    def test_the_card_standard_hands_a_writer_the_route(self):
        """A rule nobody meets until it refuses them is a wall with extra steps.
        The standard every card author reads must name both the refusal and the
        command that satisfies it."""
        text = self.STANDARD.read_text()
        assert "mid_epic.py discovery" in text
        assert "sibling" in text
        assert mid_epic.ADDITION in text and mid_epic.AMENDMENT in text

    def test_the_docs_record_planning_as_the_sign_off(self):
        """DRE-5900: the ADR and the card standard say Planning's routing
        verdict is a sign-off the gate accepts, that a card with neither is
        sent to Planning once, and that the green light is the newest entry."""
        for doc in (self.ADR, self.STANDARD):
            text = " ".join(doc.read_text().split())
            assert "DRE-5900" in text, doc.name
            for fact in ("routing verdict", "sent to `Planning` once", "newest `In Progress` entry"):
                assert fact in text, f"{doc.name} does not say: {fact}"

    def test_the_sweep_documents_the_promotion_condition_it_gained(self):
        """reconcile's header is the sweep's contract. A promotion condition
        that is not in it is a rule the next reader will not know about."""
        assert "mid-epic" in reconcile.__doc__.lower()

    def test_the_create_seam_documents_the_refusal_it_gained(self):
        """`subissue`'s CLI help is where a planner meets this rule."""
        assert "already an epic" in (linear_ops.__doc__ or "")


# ===========================================================================
# Test doubles
# ===========================================================================
class _FakeOps:
    """A tiny stand-in for the `linear_ops` MODULE, which is how every
    Linear-touching seam in this codebase takes its I/O (break_glass,
    validate_card._bounce). Only the verbs mid_epic actually uses."""

    def __init__(self, epic_description="The epic.", epic_state="In Progress",
                 children=(), green_lit_at=GREEN_LIGHT, clock=None,
                 epic="DRE-2700"):
        self.epic = epic
        self.epic_description = epic_description
        self.epic_state = epic_state
        self.children = list(children)
        self.green_lit_at = green_lit_at
        self.created: list[dict] = []
        self.comments: list[tuple[str, str]] = []
        self.states: list[tuple[str, str]] = []
        self.descriptions: list[tuple[str, str]] = []
        self.labels: list[tuple[str, str]] = []
        self.flags: dict[str, tuple] = {}
        # The from-lane-guarded moves (`cmd_advance`), apart from `states`:
        # the Planning move a verdict-less addition makes (DRE-10054).
        self.advanced: list[tuple[str, str, str]] = []
        # What `cmd_advance` does instead of moving: an exception to raise,
        # or False — the refusal the real seam answers with.
        self.advance_fails = None
        # The injected clock (`_Clock`), read at the create and at the move,
        # so the wait between them is read off it (DRE-10054).
        self.clock = clock
        self.at: dict[tuple[str, str], float] = {}
        # Every write, in the order it happened — the order of the motion is
        # load-bearing (DRE-3342) and the per-verb lists above cannot show it.
        self.log: list[tuple[str, str, str]] = []
        self._next = 2740
        self.LinearError = linear_ops.LinearError

    def _stamp(self, kind, identifier):
        if self.clock is not None:
            self.at.setdefault((kind, identifier), self.clock())

    # --- the verbs --------------------------------------------------------
    def cmd_subissue(self, parent, title, body, *flags):
        ident = f"DRE-{self._next}"
        self._next += 1
        issue = {"id": f"uuid-{ident}", "identifier": ident,
                 "url": f"https://linear.app/x/{ident}",
                 # The lane the real create seam writes (DRE-6744).
                 "state": linear_ops.QUEUE_LANE,
                 "parent": parent, "title": title}
        self.created.append(issue)
        self.children.append((ident, AFTER))
        self.flags[ident] = flags
        self.log.append(("subissue", ident, title))
        self._stamp("subissue", ident)
        return issue

    def cmd_advance(self, identifier, to_state, from_states_csv, *flags):
        if isinstance(self.advance_fails, BaseException):
            raise self.advance_fails
        if self.advance_fails is False:
            return False
        self.advanced.append((identifier, to_state, from_states_csv))
        self.log.append(("advance", identifier, to_state))
        self._stamp("advance", identifier)
        return True

    def cmd_comment(self, identifier, body):
        self.comments.append((identifier, body))
        self.log.append(("comment", identifier, body))

    def cmd_state(self, identifier, state, *flags):
        self.states.append((identifier, state))
        self.log.append(("state", identifier, state))
        if identifier == self.epic:
            self.epic_state = state

    def set_description(self, identifier, body):
        self.descriptions.append((identifier, body))
        self.log.append(("description", identifier, body))
        self.epic_description = body

    def add_label(self, identifier, label):
        self.labels.append((identifier, label))
        self.log.append(("label", identifier, label))

    def get_issue(self, identifier, **_):
        """The one card read `stamp_card` makes — its title decides the marks
        (DRE-6225)."""
        return next(c for c in self.created if c["identifier"] == identifier)

    def count_comments(self, identifier, needle, **kw):
        return sum(1 for i, b in self.comments if i == identifier and needle in b)

    def comment_count(self, identifier):
        """The whole thread's count, read by the card's IDENTIFIER — the
        contract `linear_ops.comment_count` has had since DRE-9310, and what
        `mid_epic._comment_total` hands it now the epic record carries one."""
        return len(self.comments_on(identifier))

    def comment_bodies(self, identifier):
        return self.comments_on(identifier)

    def gql(self, query, variables=None):
        """The epic, read through `door_reads`' Linear copies since DRE-9557,
        each answered off the epic's one record (`_legacy`)."""
        return linear_copy_adapter.through_copies(
            self._legacy, linear_copy_adapter.MID_EPIC)(query, variables)

    def _legacy(self, query, variables=None):
        """The epic as Linear answers it: body, lane, children, and the history
        the green light is read out of. `green_lit_at=None` is an epic whose
        approval Linear cannot tell us about."""
        history = (
            [{"createdAt": self.green_lit_at, "toState": {"name": "In Progress"}}]
            if self.green_lit_at
            else []
        )
        return {
            "issue": {
                "identifier": self.epic,
                "description": self.epic_description,
                "state": {"name": self.epic_state},
                "children": {
                    "nodes": [
                        {"identifier": i, "createdAt": at} for i, at in self.children
                    ]
                },
                "history": {"nodes": history},
            }
        }

    # --- assertions helpers ----------------------------------------------
    def comments_on(self, identifier):
        return [b for i, b in self.comments if i == identifier]

    def labels_on(self, identifier):
        return [name for i, name in self.labels if i == identifier]

    def first(self, kind, identifier, needle=""):
        """Where in the motion a write happened, so an order can be asserted."""
        return next(
            n for n, (k, i, payload) in enumerate(self.log)
            if k == kind and i == identifier and needle in (payload or "")
        )

    def created_state(self, identifier):
        return next(c["state"] for c in self.created if c["identifier"] == identifier)


class _Clock:
    """The injected clock and its wait: `mid_epic._clock` reads `now`, and
    `mid_epic._sleep` advances it — so a test reads how long the motion
    waited without waiting (DRE-10054)."""

    def __init__(self, start=1_000.0):
        self.now = start
        self.slept: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


class _CreatingOps(_FakeOps):
    """`_FakeOps` with the REAL create seam: `cmd_subissue` is
    `linear_ops.cmd_subissue` over a fake Linear carrying both queue names, so
    the lane a discovery's sibling lands in is the one the seam wrote."""

    def __init__(self, tmp_path, **kw):
        super().__init__(**kw)
        from test_subissue_epic_child import PIPELINE_PARENT, _QueueBoard

        self.tmp_path = tmp_path
        self.board = _QueueBoard(parent_labels=PIPELINE_PARENT)

    def cmd_subissue(self, parent, title, body, *flags):
        path = self.tmp_path / "sibling.md"
        path.write_text(body)
        with patch.object(linear_ops, "gql", side_effect=self._parent_gql(parent)), \
                contextlib.redirect_stdout(io.StringIO()):
            issue = linear_ops.cmd_subissue(parent, title, str(path), *flags)
        lane = next(name for name in self.board.lanes
                    if f"state-{name.lower()}" == self.board.created["stateId"])
        issue = {**issue, "state": lane, "parent": parent, "title": title}
        self.created.append(issue)
        self.children.append((issue["identifier"], AFTER))
        self.log.append(("subissue", issue["identifier"], title))
        return issue

    def _parent_gql(self, parent):
        """The board, with the parent epic answered as itself (DRE-9310).

        The create seam reads the parent's planning-shape stamp through the
        read door's Linear copy, which only reads a `DRE-<digits>` card — so
        the parent is the epic this suite files under, by its own number, and
        its record and its stamped thread are answered here. Every other read
        and write (labels, lanes, the create) is the board's."""
        board = self.board
        number = int(parent.split("-", 1)[1])

        def gql(query, variables=None, **kw):
            v = variables or {}
            q = " ".join(query.split())
            if "number: {in: $numbers}" in q:  # the read door's Linear copy
                assert v["numbers"] == [number], v
                return {"issues": {"nodes": [{
                    "id": "epic-uuid", "identifier": parent,
                    "comments": {
                        "pageInfo": {"hasNextPage": False, "endCursor": None},
                        "nodes": [{"body": b, "createdAt": GREEN_LIGHT, "user": None}
                                  for b in reversed(board.parent_comments)],
                    },
                }]}}
            if "issue(id: $id) { id identifier title team" in q and v.get("id") == parent:
                return {"issue": {"id": "epic-uuid", "identifier": parent,
                                  "team": {"id": "team-1"},
                                  "state": {"name": "Planning"}}}
            return board.gql(query, variables, **kw)

        return gql


class _PromotionBoard:
    """`reconcile.promote_ready` over ONE Backlog child of an In Progress epic,
    with every other gate (WIP, epic blockers, card blockers) open — so the only
    thing that can hold the card is the mid-epic verdict rule."""

    def __init__(self, created_at, comments=(), routing=(ROUTING_FLEET,)):
        self.card = {
            "id": "uuid-2740",
            "identifier": "DRE-2740",
            "title": "fix the second call site",
            "description": "## What\n- the same fix, one call site along",
            "createdAt": created_at,
            "parent": {"identifier": "DRE-2700", "state": {"name": "In Progress"}},
            "labels": {"nodes": [{"name": "repo:bureau-pipeline"},
                                 {"name": "agent:engineer"}]},
            # The ROUTING verdict is always present, and is not what this
            # board is about: since DRE-3385 a card without one is refused for
            # THAT reason, which would mask the mid-epic rule under test. Since
            # DRE-5900 it is also a mid-epic sign-off, so a board about a card
            # carrying neither verdict passes `routing=()`.
            "comments": {"nodes": [{"body": b} for b in (*comments, *routing)]},
            "inverseRelations": {"nodes": []},
        }
        self.advanced: list[tuple[str, str, str]] = []
        self.posted: list[tuple[str, str]] = []
        self.lanes = {"DRE-2740": [lane_contract.QUEUE_LANE]}

    def promote(self) -> int:
        def advance(ident, to_state, from_states):
            self.advanced.append((ident, to_state, from_states))
            self.lanes.setdefault(ident, []).append(to_state)

        with patch.object(reconcile, "REPO_SLUG", "bureau-pipeline"), patch.object(
            reconcile, "backlog_children", return_value=[self.card]
        ), patch.object(
            reconcile, "epic_blockers_unmet", return_value=False
        ), patch.object(
            reconcile.mid_epic, "last_green_light", return_value=GREEN_LIGHT
        ), patch.object(
            reconcile.linear_ops, "cmd_advance", side_effect=advance
        ), patch.object(
            reconcile.linear_ops, "cmd_comment",
            side_effect=lambda i, b: self.posted.append((i, b)),
        ), patch.object(
            reconcile.linear_ops, "count_comments",
            side_effect=lambda i, needle, **kw: sum(
                1 for pi, pb in self.posted if pi == i and needle in pb
            ),
        ):
            return reconcile.promote_ready(active_count=0)

    def visited(self, identifier):
        return self.lanes.get(identifier, [])

    def surfaced_once(self, tag):
        return len([b for i, b in self.posted if tag in b]) == 1


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
