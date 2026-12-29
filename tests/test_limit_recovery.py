"""RED-first tests: the sweep brings a limit death back when the world changes
(DRE-3171).

A limit death (tests/test_limit_death_is_its_own_class.py) leaves ONE marker on
the card and moves nothing. This is the other half: once per pass the reconcile
sweep reads every card whose NEWEST `🪦 limit-death:` marker is the latest
pipeline receipt on it, and re-enters the stage that died when EITHER the
marker's reset time has passed OR the active account differs from the one the
marker recorded. The CEO's instruction, verbatim: "Once I release [the account]
it should automatically pick that up."

Re-entry is the stage's own front door, never a fresh run of something else:

  * `classify` / `plan` — the card re-enters Planning. The relay's planner
    trigger is Planning ENTRY (agent-bureau's relay: "card enters Planning →
    agent-plan"), so a card already sitting in Planning is bounced out through
    Intake — the lane before Planning exit, which nothing polices — and back.
  * `build` — In Progress or the queue → the start lane,
    `lane_contract.START_LANE` (DRE-7111); a card already in the start lane
    gets the sweep's own re-dispatch, because a same-lane write fires no
    webhook. Under the shipped contract that is Todo; once the flip sets
    `build_start.lane` to In Progress, a card dying In Progress is
    re-dispatched in place.
  * `fix` / `review` / `sync` — the ORIGINAL GitHub run named in the marker is
    re-run, failed jobs only. Never a workflow_dispatch: the rerun keeps the
    run's own event, PR and head.

The lane writes are INJECTED rather than made here (DRE-2859): the lane
contract attributes a write to the actor that runs the module, and the actor
is the sweep — `reconcile.py` is a declared writer of the start lane, this
module is not. The second half of this file pins that seam: the sweep calls recovery
once per full pass, survives an exception inside it, hands it only this repo's
cards, and leaves a limit-parked card alone in its own nudge loop — the loop
that would otherwise spend a strike on an In Progress card sixty minutes after
a death that was never the card's.

Run: cd bureau-pipeline && python3 -m pytest tests/test_limit_recovery.py -v
"""

from __future__ import annotations

import ast
import copy
import importlib
import inspect
import json
import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/agent-bureau")
os.environ.setdefault("REPO_SLUG", "agent-bureau")
os.environ.setdefault("GH_TOKEN", "x")

import dead_run  # noqa: E402
import lane_contract  # noqa: E402
import limit_recovery  # noqa: E402
import reconcile  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_started  # noqa: E402 — a card whose build started (DRE-7108)

#: The lane a build re-enters through: `lane_contract.START_LANE` (DRE-7111).
START_LANE = lane_contract.START_LANE

RUN = "33912345678"
RESET = datetime(2026, 9, 5, 20, 30, tzinfo=UTC)          # 13:30 PT
BEFORE = datetime(2026, 9, 5, 19, 0, tzinfo=UTC)          # the window is still shut
AFTER = datetime(2026, 9, 5, 21, 0, tzinfo=UTC)           # the window has reset


@pytest.fixture(autouse=True)
def _pin_repo(monkeypatch):
    monkeypatch.setattr(reconcile, "REPO_SLUG", "agent-bureau")
    monkeypatch.setattr(reconcile, "REPO", "dreadnought-foundry/agent-bureau")
    reconcile._write_failures.clear()
    reconcile.reset_sweep_cards()


def marker(kind="claude", stage="build", reset=RESET, run=RUN, account=None) -> str:
    """The marker as dead_run writes it — never hand-typed here, so a change to
    the shape reaches both halves of the mechanism or neither."""
    return dead_run.decide(
        0, limit=dead_run.LimitDeath(kind=kind, stage=stage, reset=reset,
                                     run_id=run, account=account),
    ).comments[0]


def card(ident="DRE-3062", lane=lane_contract.QUEUE_LANE, bodies=(), labels=("repo:agent-bureau",)):
    """A card as the sweep's board read hands it over. By default in the
    queue, where a limit-stopped build is requeued (DRE-7111) — off the start
    lane, so its re-entry is a move the seams record. A card already in the
    start lane, In Progress since the flip (DRE-7120), is re-dispatched in
    place instead, and the tests that say so pass `lane=START_LANE`."""
    return {
        "id": f"id-{ident}",
        "identifier": ident,
        "title": f"{ident} title",
        "description": "work",
        "updatedAt": "2026-09-05T10:00:00Z",
        "state": {"name": lane},
        "labels": {"nodes": [{"name": name} for name in labels]},
        # NEWEST FIRST, the order Linear answers a comment window in
        # (DRE-3250); `bodies` is written oldest→newest, as the card reads.
        "comments": {"nodes": [{"body": b} for b in reversed(list(bodies))]},
    }


class Seams:
    """Every write the recovery can make, recorded and injectable."""

    def __init__(self, *, rerun_ok=True, dispatch_ok=True, move_raises=None):
        self.comments: list[tuple[str, str]] = []
        self.moves: list[tuple[str, str]] = []
        self.reruns: list[str] = []
        self.dispatched: list[str] = []
        self._rerun_ok = rerun_ok
        self._dispatch_ok = dispatch_ok
        self._move_raises = move_raises
        self.lops = MagicMock()
        self.lops.cmd_comment.side_effect = lambda ident, body: self.comments.append((ident, body))

    def rerun(self, run_id: str) -> bool:
        self.reruns.append(run_id)
        return self._rerun_ok

    def move(self, ident: str, lane: str) -> None:
        if self._move_raises:
            raise self._move_raises
        self.moves.append((ident, lane))

    def dispatch(self, c: dict) -> bool:
        self.dispatched.append(c["identifier"])
        return self._dispatch_ok

    def recover(self, cards, *, now=AFTER, active_account=None, wip_room=8, **extra):
        # `extra` carries `wall_down_at` (DRE-8690) only where a test names
        # it, so every older test drives the call exactly as the sweep did.
        return limit_recovery.recover(
            self.lops, now, active_account, wip_room,
            rerun=self.rerun, move=self.move, dispatch=self.dispatch, cards=cards,
            **extra,
        )


# --------------------------------------------------------------------------
# the two triggers
# --------------------------------------------------------------------------
def test_reset_passed_reenters_build_through_the_start_lane():
    s = Seams()
    lines = s.recover([card(bodies=[marker()])])
    assert s.moves == [("DRE-3062", START_LANE)]
    assert s.dispatched == [] and s.reruns == []
    assert len(s.comments) == 1
    ident, body = s.comments[0]
    assert ident == "DRE-3062"
    assert body.startswith(limit_recovery.RECOVERY_MARK)
    assert "window reset at 2026-09-05 13:30 PT" in body
    assert any("DRE-3062" in line for line in lines)


def test_reset_not_passed_waits():
    s = Seams()
    lines = s.recover([card(bodies=[marker()])], now=BEFORE)
    assert s.moves == [] and s.comments == []
    assert any("DRE-3062" in line and "13:30 PT" in line for line in lines), (
        "a card that is waiting says until when, in Pacific time"
    )


def test_account_switch_triggers_before_the_reset():
    s = Seams()
    s.recover([card(bodies=[marker(account="main")])], now=BEFORE, active_account="work")
    assert s.moves == [("DRE-3062", START_LANE)]
    assert "account switched main → work" in s.comments[0][1]


def test_the_same_account_is_not_a_switch():
    s = Seams()
    s.recover([card(bodies=[marker(account="main")])], now=BEFORE, active_account="main")
    assert s.moves == [] and s.comments == []


def test_no_recorded_account_means_only_the_clock_can_trigger():
    s = Seams()
    s.recover([card(bodies=[marker()])], now=BEFORE, active_account="work")
    assert s.moves == [] and s.comments == []


def test_active_account_none_means_only_the_clock_can_trigger():
    s = Seams()
    s.recover([card(bodies=[marker(account="main")])], now=BEFORE, active_account=None)
    assert s.moves == [] and s.comments == []


def test_linear_with_unknown_reset_recovers_on_the_next_pass():
    """Linear's quota is hourly and its reset header is rarely in the text. The
    sweep that runs this recovery has just READ the board through the same
    quota — that is the evidence it refilled, and the receipt says so."""
    s = Seams()
    s.recover([card(bodies=[marker(kind="linear", stage="sync", reset=None)])], now=BEFORE)
    assert s.reruns == [RUN]
    assert "quota" in s.comments[0][1].lower()


def test_claude_with_unknown_reset_but_a_recorded_account_waits_for_the_switch():
    s = Seams()
    lines = s.recover([card(bodies=[marker(reset=None, account="main")])], now=AFTER, active_account="main")
    assert s.moves == [] and s.comments == []
    assert any("DRE-3062" in line and "main" in line for line in lines), (
        "a card waiting on a switch says which account it is waiting to leave"
    )
    s.recover([card(bodies=[marker(reset=None, account="main")])], now=AFTER, active_account="work")
    assert s.moves == [("DRE-3062", START_LANE)]


def test_a_marker_nothing_can_trigger_is_handed_to_a_human_once():
    """Nothing waits without a clock, a switch, or a person being told. A
    Claude marker with no reset time and no recorded account has none of the
    first two — an API `rate_limit_error` carries no `resets …`, and so does a
    reset in a zone the parser does not read — so it gets ONE receipt saying
    what a human does, and that receipt closes the marker: the card is back on
    the sweep's ordinary clock instead of hidden from it forever."""
    s = Seams()
    lines = s.recover([card(bodies=[marker(reset=None)])], now=AFTER, active_account=None)
    assert s.moves == [] and s.reruns == [] and s.dispatched == []
    assert len(s.comments) == 1
    ident, body = s.comments[0]
    assert ident == "DRE-3062"
    assert body.startswith(limit_recovery.HANDOFF_MARK)
    assert limit_recovery.is_receipt(body), "the hand-off must close the marker"
    assert not any(line.startswith("ERROR:") for line in lines)
    again = Seams()
    again.recover([card(bodies=[marker(reset=None), body])], now=AFTER)
    assert again.comments == [] and again.moves == []


def test_a_handed_off_card_is_ordinary_to_the_sweep_again():
    handoff = Seams()
    handoff.recover([card(bodies=[marker(reset=None)])])
    assert limit_recovery.waiting([marker(reset=None), handoff.comments[0][1]]) is None


def test_a_planning_stage_marker_on_a_working_card_reruns_the_run_never_replans():
    """plan.yml's ACTIVATE route runs the second critic against a CEO-approved
    epic that is already In Progress. A limit death there must not drag the
    epic back to Planning — that undoes the approval and fires a plan-mode
    run. The original run is re-run instead; it keeps its own trigger."""
    for lane in ("Todo", "In Progress", "In Review", "Green Light"):
        s = Seams()
        s.recover([card(ident="DRE-3162", lane=lane, bodies=[marker(stage="plan")])])
        assert s.moves == [], lane
        assert s.reruns == [RUN], lane


# --------------------------------------------------------------------------
# re-entry is the stage's own front door
# --------------------------------------------------------------------------
def test_build_from_the_start_lane_is_a_redispatch_not_a_same_lane_write():
    s = Seams()
    s.recover([card(lane=START_LANE, bodies=[marker()])])
    assert s.dispatched == ["DRE-3062"]
    assert s.moves == []
    assert "re-dispatched" in s.comments[0][1].lower()


@pytest.mark.parametrize("lane", lane_contract.QUEUE_LANES)
def test_build_from_the_queue_moves_to_the_start_lane(lane):
    s = Seams()
    s.recover([card(lane=lane, bodies=[marker()])])
    assert s.moves == [("DRE-3062", START_LANE)]


def _flipped_contract() -> dict:
    """The shipped contract with the one word the flip card turns."""
    doc = copy.deepcopy(lane_contract.load())  # load() is cached, shared
    doc["build_start"]["lane"] = "In Progress"
    assert lane_contract.build_start_problems(doc) == []
    return doc


CONTRACTS = {
    "shipped": lambda: lane_contract.load(),
    "flipped": _flipped_contract,
}


@pytest.fixture(params=sorted(CONTRACTS))
def start_lane(request, monkeypatch):
    """The module under each contract (DRE-7111): `START_LANE` set where
    `lane_contract` publishes it, and this module read again on top of it, so
    its build lane is whatever the contract's is. Read back afterwards, so no
    other test sees the flipped lane."""
    lane = lane_contract.start_lane(CONTRACTS[request.param]())
    monkeypatch.setattr(lane_contract, "START_LANE", lane)
    importlib.reload(limit_recovery)
    yield lane
    monkeypatch.undo()
    importlib.reload(limit_recovery)


def test_build_moves_a_queued_card_to_the_start_lane_and_redispatches_one_already_there(
        start_lane):
    """DRE-7111: the build branch writes `lane_contract.START_LANE`. A card in
    the queue is moved there, and its entry dispatches the run; a card already
    there — Todo under the shipped contract, In Progress once the flip sets
    `build_start.lane` — is re-dispatched in place, because a same-lane write
    fires no webhook. The rule the write layer follows (DRE-7109)."""
    queued = Seams()
    queued.recover([card(lane=lane_contract.QUEUE_LANE, bodies=[marker()])])
    assert queued.moves == [("DRE-3062", start_lane)]
    assert queued.dispatched == []
    assert f"Moved {lane_contract.QUEUE_LANE} → {start_lane}, which dispatches" in (
        queued.comments[0][1])

    there = Seams()
    there.recover([card(lane=start_lane, bodies=[marker()])])
    assert there.moves == []
    assert there.dispatched == ["DRE-3062"]
    assert (f"Re-dispatched from {start_lane} (a same-lane write fires no webhook)"
            in there.comments[0][1])


def test_the_module_names_no_build_lane_of_its_own():
    """The build lane is the contract's: no string here names Todo, so the
    receipts, the way back and the docstrings follow `START_LANE` (DRE-7111)."""
    assert lane_contract._scan_python(limit_recovery.__file__, ["Todo"]) == set()


@pytest.mark.parametrize("stage", ["plan", "classify"])
def test_planning_stage_from_planning_bounces_out_through_intake_and_back(stage):
    s = Seams()
    s.recover([card(ident="DRE-3162", lane="Planning", labels=(), bodies=[marker(stage=stage)])])
    assert s.moves == [("DRE-3162", "Intake"), ("DRE-3162", "Planning")]
    assert s.dispatched == []
    assert "Planning" in s.comments[0][1]


@pytest.mark.parametrize("lane", ["Intake", "Triage", *lane_contract.QUEUE_LANES])
def test_planning_stage_from_before_planning_exit_enters_planning_once(lane):
    s = Seams()
    s.recover([card(ident="DRE-3162", lane=lane, bodies=[marker(stage="plan")])])
    assert s.moves == [("DRE-3162", "Planning")]
    assert s.reruns == []


def test_the_replan_lanes_read_the_queue_under_either_name():
    """DRE-6745: a card parked in the queue sits under `Queued` or the lane it
    replaces, so `REPLAN_FROM` is read off `QUEUE_LANES` — never a name of
    its own."""
    assert {"Queued", "Backlog"} <= set(limit_recovery.REPLAN_FROM)
    assert set(lane_contract.QUEUE_LANES) <= set(limit_recovery.REPLAN_FROM)
    assert {"Intake", "Triage"} <= set(limit_recovery.REPLAN_FROM)


@pytest.mark.parametrize("stage", ["fix", "review", "sync"])
def test_pr_stages_rerun_the_original_run(stage):
    s = Seams()
    s.recover([card(lane="In Review", bodies=[marker(stage=stage, run=RUN)])])
    assert s.reruns == [RUN]
    assert s.moves == [] and s.dispatched == []
    assert RUN in s.comments[0][1]


def test_a_rerun_with_no_run_id_is_handed_to_a_human_once_not_errored_every_pass():
    """An `ERROR:` here would go into the sweep's write ledger on EVERY pass —
    a permanently red sweep and a medic woken every fifteen minutes for a card
    nobody is told about. The honest answer is one receipt naming what a human
    does, which closes the marker."""
    s = Seams()
    lines = s.recover([card(lane="In Review", bodies=[marker(stage="review", run="unknown")])])
    assert s.reruns == []
    assert len(s.comments) == 1 and s.comments[0][1].startswith(limit_recovery.HANDOFF_MARK)
    assert "re-run" in s.comments[0][1].lower()
    assert not any(line.startswith("ERROR:") for line in lines)
    again = Seams()
    again.recover([card(lane="In Review", bodies=[marker(stage="review", run="unknown"), s.comments[0][1]])])
    assert again.comments == [] and again.reruns == []


# --------------------------------------------------------------------------
# a `no-code` card's build is never re-entered (DRE-9154)
# --------------------------------------------------------------------------
NO_CODE = ("repo:agent-bureau", "no-code")


@pytest.mark.parametrize("lane", [START_LANE, lane_contract.QUEUE_LANE])
def test_a_no_code_build_death_is_never_reentered_and_closes_once(lane):
    """DRE-7083, 2026-11-03: limit-recovery re-entered the build of a card a
    person builds. It is held back with one tagged line, no write but the
    hand-off receipt, and that receipt closes the marker."""
    c = card(ident="DRE-7083", lane=lane, labels=NO_CODE, bodies=[marker()])
    s = Seams()
    lines = s.recover([c], wip_room=1)
    assert s.reruns == [] and s.moves == [] and s.dispatched == []
    assert lines == [
        f"no-code-in-build-lane: DRE-7083 in {lane} — carries no-code, so "
        "limit-recovery dispatched nothing; a person moves it to Hand-work"
    ]
    assert len(s.comments) == 1
    ident, body = s.comments[0]
    assert ident == "DRE-7083"
    assert body.startswith(limit_recovery.HANDOFF_MARK)
    assert "no-code" in body and "a person builds it" in body
    assert limit_recovery.is_receipt(body), "the hand-off must close the marker"
    # Closed once: the next pass reads no marker, and writes nothing.
    again = Seams()
    c = card(ident="DRE-7083", lane=lane, labels=NO_CODE, bodies=[marker(), body])
    assert again.recover([c], wip_room=1) == []
    assert again.comments == [] and again.moves == [] and again.dispatched == []


def test_a_no_code_card_leaves_the_wip_room_unspent():
    held_back = card(ident="DRE-7083", lane=START_LANE, labels=NO_CODE, bodies=[marker()])
    other = card(ident="DRE-7084", bodies=[marker()])
    s = Seams()
    s.recover([held_back, other], wip_room=1)
    assert s.moves == [("DRE-7084", START_LANE)], "the one slot went to the other card"
    assert s.dispatched == []


def test_a_no_code_card_held_back_before_the_reset_too():
    """A marker that never re-enters must never stand to the six-hour clock,
    so it is closed on the first pass that reads it."""
    s = Seams()
    lines = s.recover([card(ident="DRE-7083", lane=START_LANE, labels=NO_CODE,
                            bodies=[marker()])], now=BEFORE)
    assert len(lines) == 1 and lines[0].startswith("no-code-in-build-lane: DRE-7083 ")
    assert len(s.comments) == 1 and s.dispatched == [] and s.moves == []


@pytest.mark.parametrize("stage", ["review", "sync"])
def test_a_no_code_card_s_review_and_sync_reentries_are_unchanged(stage):
    s = Seams()
    s.recover([card(ident="DRE-7083", lane="In Review", labels=NO_CODE,
                    bodies=[marker(stage=stage)])])
    assert s.reruns == [RUN]
    assert s.comments[0][1].startswith(limit_recovery.RECOVERY_MARK)


def test_the_same_card_without_no_code_reenters_the_build_as_today():
    s = Seams()
    lines = s.recover([card(ident="DRE-7083", lane=START_LANE, bodies=[marker()])])
    assert s.dispatched == ["DRE-7083"]
    assert s.comments[0][1].startswith(limit_recovery.RECOVERY_MARK)
    assert not any(line.startswith("no-code-in-build-lane:") for line in lines)


def test_the_tag_is_spelled_once():
    """One constant both paths print with: the sweep reads it off this module
    and spells no copy of its own."""
    assert limit_recovery.NO_CODE_TAG == "no-code-in-build-lane:"
    tree = ast.parse((Path(reconcile.__file__)).read_text(encoding="utf-8"))
    copies = [n.lineno for n in ast.walk(tree)
              if isinstance(n, ast.Constant) and isinstance(n.value, str)
              and "no-code-in-build-lane" in n.value]
    assert copies == []


# --------------------------------------------------------------------------
# bounds and skips
# --------------------------------------------------------------------------
def test_wip_room_bounds_a_pass():
    cards = [card(ident=f"DRE-{n}", bodies=[marker()]) for n in (1, 2, 3)]
    s = Seams()
    s.recover(cards, wip_room=2)
    assert [m[0] for m in s.moves] == ["DRE-1", "DRE-2"]
    assert len(s.comments) == 2
    s = Seams()
    s.recover(cards, wip_room=0)
    assert s.moves == [] and s.comments == []


@pytest.mark.parametrize("lane", ["Done", "Canceled", "Duplicate"])
def test_terminal_cards_are_skipped(lane):
    s = Seams()
    s.recover([card(lane=lane, bodies=[marker()])])
    assert s.moves == [] and s.comments == []


def test_a_card_held_for_a_human_is_skipped():
    s = Seams()
    s.recover([card(bodies=[marker()], labels=("repo:agent-bureau", dead_run.HOLD_LABEL))])
    assert s.moves == [] and s.comments == []


# --------------------------------------------------------------------------
# the hold blocks agent work, not bookkeeping (Stage 2 fix #23, BP-6)
# --------------------------------------------------------------------------
# DRE-5620, 2026-10-02: the PR merged, `card-done` in Linear Sync died on the
# fleet's exhausted Linear quota (run 37051027773, 11:58 PT), and the medic
# left `🪦 limit-death: kind=linear stage=sync reset=unknown run=37051027773`.
# The card was In Review with a leftover `needs-human` label, so this pass
# skipped it every time and the card never closed. A sync rerun starts no
# agent; it finishes bookkeeping for work that already merged. The rule is
# the medic retry gate's (`medic_retry.park_rule_applies`), applied to the
# workflow each marker stage belongs to.
DRE5620_RUN = "37051027773"
HELD = ("repo:agent-bureau", dead_run.HOLD_LABEL)


def _dre5620_marker() -> str:
    return marker(kind="linear", stage="sync", reset=None, run=DRE5620_RUN)


def test_dre5620_a_held_card_s_sync_death_is_re_run_once_the_quota_answers():
    s = Seams()
    lines = s.recover([card(ident="DRE-5620", lane="In Review",
                            bodies=[_dre5620_marker()], labels=HELD)])
    assert s.reruns == [DRE5620_RUN]
    assert s.moves == [] and s.dispatched == []
    assert len(s.comments) == 1
    ident, body = s.comments[0]
    assert ident == "DRE-5620"
    assert body.startswith(limit_recovery.RECOVERY_MARK)
    assert any("DRE-5620 sync re-entered" in line for line in lines)


def test_a_held_card_s_agent_task_death_is_still_skipped():
    """The build stage is Agent Task: new agent work a person said stop to."""
    s = Seams()
    s.recover([card(bodies=[marker(kind="linear", stage="build", reset=None)],
                    labels=HELD)])
    assert s.moves == [] and s.dispatched == [] and s.reruns == []
    assert s.comments == []


@pytest.mark.parametrize("stage", ["classify", "plan", "build", "fix", "review"])
def test_every_stage_but_sync_still_honors_the_hold(stage):
    """Fail closed, as the medic gate does: review (QA Review) is not named as
    bookkeeping, so it keeps the hold too."""
    s = Seams()
    s.recover([card(lane="In Review", bodies=[marker(kind="linear", stage=stage, reset=None)],
                    labels=HELD)])
    assert s.moves == [] and s.dispatched == [] and s.reruns == [] and s.comments == []


def test_a_held_card_with_an_unknown_stage_is_skipped_not_handed_off():
    s = Seams()
    s.recover([card(bodies=[f"🪦 limit-death: kind=linear stage=mystery reset=unknown run={RUN}"],
                    labels=HELD)])
    assert s.moves == [] and s.reruns == [] and s.comments == []


def test_the_rule_is_the_medic_gate_s_own_not_a_copy():
    import medic_retry

    assert limit_recovery.medic_retry is medic_retry
    source = inspect.getsource(limit_recovery)
    for name in medic_retry.BOOKKEEPING_WORKFLOWS:
        assert f'"{name}"' not in source, f"limit_recovery spells {name!r} itself"
    # Every stage the marker can carry maps onto the workflow dead_run says
    # it came from, and only sync is bookkeeping.
    assert [s for s in dead_run.LIMIT_STAGES
            if not limit_recovery.hold_blocks_stage(s)] == ["sync"]
    assert limit_recovery.hold_blocks_stage("mystery")
    assert limit_recovery.hold_blocks_stage("")


def test_a_newer_pipeline_receipt_means_the_card_already_moved_on():
    s = Seams()
    s.recover([card(bodies=[marker(), "🧹 Reconcile: card sat in Todo with no run — re-dispatched."])])
    assert s.moves == [] and s.comments == []


def test_the_recoverys_own_receipt_counts_so_nothing_dispatches_twice():
    s = Seams()
    s.recover([card(bodies=[marker()])])
    receipt = s.comments[0][1]
    again = Seams()
    again.recover([card(bodies=[marker(), receipt])])
    assert again.moves == [] and again.comments == []


def test_a_human_comment_after_the_marker_does_not_cancel_recovery():
    s = Seams()
    s.recover([card(bodies=[marker(), "Looking at this now — Sid"])])
    assert s.moves == [("DRE-3062", START_LANE)]


@pytest.mark.parametrize(
    "note",
    ["👍 approved, go ahead", "🎉 nice work", "👀", "✅ looks right to me",
     "❌ not this one", "🙏 thanks", "😀", "✨ shiny", "❤️"],
)
def test_a_human_comment_that_opens_with_an_emoji_is_not_a_receipt(note):
    """The critic's finding on #279: 'any non-ASCII first character' read a
    thumbs-up as the pipeline's own receipt, closed the marker, and silently
    stopped bringing the card back — the exact stall this module exists to
    end. A receipt is a glyph the PIPELINE opens with, or the act trailer."""
    assert not limit_recovery.is_receipt(note)
    s = Seams()
    s.recover([card(bodies=[marker(), note])])
    assert s.moves == [("DRE-3062", START_LANE)], note


@pytest.mark.parametrize(
    "receipt",
    ["🧹 Reconcile: card sat in Todo with no run — re-dispatched.",
     "🧠 model-attempt: claude-opus-5 — engineer agent starting.",
     "⏳ 2/5 failing tests written",
     "🤖 PR opened: https://github.com/o/r/pull/1",
     "🪦 dead-run-requeue: agent died — requeued to Todo (dead run 1/3).",
     "🚨 held-for-human (dead-run-requeue cap reached): parked.",
     "🛑 Agent blocked: needs a decision — parked in Backlog.",
     "🙋 The agent paused for a decision before building.",
     "🧯 infrastructure fault before the agent started.",
     "🔌 The code reviewer was temporarily unavailable.",
     "♻️ dead-run-budget-reset: un-parked by a human.",
     "🩺 medic-retry-declined: not retried — parked.",
     f"{limit_recovery.RECOVERY_MARK} re-entered build — window reset.",
     f"{limit_recovery.HANDOFF_MARK} cannot bring this card back on its own."],
)
def test_every_pipeline_receipt_closes_the_marker(receipt):
    assert limit_recovery.is_receipt(receipt)
    s = Seams()
    s.recover([card(bodies=[marker(), receipt])])
    assert s.moves == [] and s.comments == [], receipt


def test_the_act_trailer_alone_makes_a_receipt():
    """Every act composed through pipeline_act.receipt() ends with the
    `📎 pipeline-act:` trailer, whatever glyph it opens with — the one
    machine-readable claim of pipeline authorship a comment can carry."""
    import pipeline_act

    body = pipeline_act.receipt("card-stranded", "no agent run has started. Observed: parked.")
    assert limit_recovery.is_receipt(body)
    assert limit_recovery.is_receipt("plain words first\n\n" + pipeline_act.trailer("card-stranded"))


def test_the_newest_marker_wins():
    s = Seams()
    old = marker(reset=datetime(2026, 9, 5, 12, 0, tzinfo=UTC))
    new = marker(reset=datetime(2026, 9, 6, 20, 30, tzinfo=UTC))
    s.recover([card(bodies=[old, "🧹 Reconcile: re-dispatched", new])])
    assert s.moves == [] and s.comments == []


def test_a_card_without_a_marker_is_not_touched():
    s = Seams()
    s.recover([card(bodies=["🪦 dead-run-requeue: agent died — requeued to Todo (dead run 1/3)."])])
    assert s.moves == [] and s.comments == []


def test_a_failed_write_is_reported_and_no_receipt_is_posted():
    s = Seams(move_raises=RuntimeError("Linear refused the write"))
    lines = s.recover([card(ident="DRE-1", bodies=[marker()]),
                       card(ident="DRE-2", lane=START_LANE, bodies=[marker()])])
    assert [ident for ident, _ in s.comments] == ["DRE-2"]
    assert any(line.startswith("ERROR:") and "DRE-1" in line for line in lines)
    assert s.dispatched == ["DRE-2"], "one card's failure never costs the next its turn"


def test_a_failed_rerun_is_reported_and_no_receipt_is_posted():
    s = Seams(rerun_ok=False)
    lines = s.recover([card(lane="In Review", bodies=[marker(stage="review")])])
    assert s.comments == []
    assert any(line.startswith("ERROR:") for line in lines)


def test_waiting_reads_the_newest_marker_or_nothing():
    assert limit_recovery.waiting([]) is None
    assert limit_recovery.waiting([marker()])["run"] == RUN
    assert limit_recovery.waiting([marker(), "🧹 Reconcile: re-dispatched."]) is None
    assert limit_recovery.waiting([marker(), "a human reply"])["run"] == RUN


# --------------------------------------------------------------------------
# the sweep's side of the seam
# --------------------------------------------------------------------------
def test_the_sweep_runs_recovery_as_a_backstop():
    tree = ast.parse(inspect.getsource(reconcile.main))
    named = {
        elt.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Tuple)
        for elt in node.elts
        if isinstance(elt, ast.Name)
    }
    assert "recover_limit_deaths" in named
    assert "retry_dead_fix_runs" in named, "the backstops tuple is the one read"


def test_an_exception_inside_recovery_never_aborts_the_sweep(capsys):
    with patch.object(reconcile, "active_cards", return_value=[]), patch.object(
        reconcile.limit_recovery, "recover", side_effect=RuntimeError("boom")
    ):
        reconcile.recover_limit_deaths()
    assert "limit-recovery" in capsys.readouterr().err


def test_the_wrapper_hands_recovery_this_repos_cards_and_the_seams(monkeypatch):
    monkeypatch.delenv("CLAUDE_ACCOUNT", raising=False)
    mine = card(ident="DRE-1")
    theirs = card(ident="DRE-2", labels=("repo:portico",))
    unlabelled = card(ident="DRE-3", lane="Planning", labels=())
    seen = {}

    def fake_recover(lops, now, active_account, wip_room, *, rerun, move, dispatch, cards,
                     wall_down_at=None, review_waits=None):
        seen.update(lops=lops, now=now, active_account=active_account,
                    wip_room=wip_room, rerun=rerun, move=move, dispatch=dispatch,
                    cards=cards, review_waits=review_waits)
        return ["ERROR: limit-recovery DRE-1: something did not land"]

    with patch.object(reconcile, "active_cards", return_value=[mine, theirs, unlabelled]), \
         patch.object(reconcile.limit_recovery, "recover", side_effect=fake_recover), \
         patch.object(reconcile, "gh_dispatch") as gh_dispatch, \
         patch.object(reconcile.linear_ops, "cmd_state") as cmd_state, \
         patch.object(reconcile.linear_ops, "cmd_comment") as cmd_comment:
        reconcile.recover_limit_deaths()
        seen["rerun"]("123")
        seen["move"]("DRE-1", "Todo")
        seen["lops"].cmd_comment("DRE-3", "receipt")
    # The receipt is posted through linear_ops, and every card the recovery
    # wrote to is recorded for the Planning watchdog (DRE-5841).
    cmd_comment.assert_called_once_with("DRE-3", "receipt")
    assert reconcile._limit_recovered == {"DRE-1", "DRE-3"}
    assert seen["now"].tzinfo is not None
    assert seen["active_account"] is None
    assert [c["identifier"] for c in seen["cards"]] == ["DRE-1", "DRE-3"], (
        "this repo's cards plus the unlabelled Planning card; never another repo's"
    )
    assert seen["wip_room"] == reconcile.MAX_WIP - 1
    assert seen["dispatch"] is reconcile.redispatch
    assert seen["review_waits"] is reconcile._card_review_waits  # DRE-14286
    gh_dispatch.assert_called_once_with(
        "run", "rerun", "123", "--failed", "--repo", "dreadnought-foundry/agent-bureau"
    )
    cmd_state.assert_called_once_with("DRE-1", "Todo")
    assert any("did not land" in f for f in reconcile._write_failures), (
        "a write the recovery could not make turns the sweep red, like every write"
    )


def test_the_wrapper_reads_the_active_account_from_the_environment(monkeypatch):
    monkeypatch.setenv("CLAUDE_ACCOUNT", "work")
    seen = {}

    def fake_recover(lops, now, active_account, wip_room, **kw):
        seen["active_account"] = active_account
        return []

    with patch.object(reconcile, "active_cards", return_value=[]), patch.object(
        reconcile.limit_recovery, "recover", side_effect=fake_recover
    ):
        reconcile.recover_limit_deaths()
    assert seen["active_account"] == "work"


def _full_sweep_mocks(cards):
    # `sweep_idle` asks Linear one question before the board is read; None is
    # "this repo has work", the full pass these tests drive. Unstubbed, it went
    # to the live API and only a 401 kept it green — a DNS fault failed it.
    return {
        "sweep_idle": MagicMock(return_value=None),
        "unstick_conflicts": MagicMock(),
        "retrigger_dead_heads": MagicMock(),
        "check_dependabot_capacity": MagicMock(),
        "fix_approved_but_red": MagicMock(),
        "close_finished_epics": MagicMock(),
        "promote_ready": MagicMock(return_value=0),
        "age_minutes": MagicMock(return_value=999),
        "pr_for": MagicMock(return_value=None),
        "flag_stranded": MagicMock(return_value=set()),
        "agent_run_alive": MagicMock(return_value=False),
        "active_cards": MagicMock(return_value=cards),
    }


def test_the_nudge_loop_leaves_a_limit_parked_card_alone():
    """MUTATION CHECK: drop the limit-marker consult from main()'s nudge loop
    and this In Progress card is requeued to Todo with a dead-run strike sixty
    minutes after a death that was never the card's — straight back into the
    wall it died on."""
    # A reset still ahead of the real clock main() reads — a fixed date went
    # red the day it passed.
    parked = card(bodies=[marker(reset=datetime.now(UTC) + timedelta(days=30))])
    with patch.multiple(reconcile, **_full_sweep_mocks([parked])), patch.object(
        reconcile.linear_ops, "count_comments"
    ) as count, patch.object(reconcile.linear_ops, "cmd_state") as cmd_state, patch.object(
        reconcile.linear_ops, "cmd_comment"
    ) as cmd_comment, patch.object(reconcile.linear_ops, "add_label") as add_label:
        reconcile.main()
    cmd_state.assert_not_called()
    count.assert_not_called()
    add_label.assert_not_called()
    assert all(dead_run.DEAD_TAG not in c.args[1] for c in cmd_comment.call_args_list)


def test_the_nudge_loop_resumes_once_a_newer_receipt_follows_the_marker():
    """The control: the skip is keyed on the marker being the NEWEST receipt.
    After the recovery's own receipt the card is ordinary again."""
    receipt = f"{limit_recovery.RECOVERY_MARK} re-entered build — window reset at 2026-09-05 13:30 PT."
    ordinary = card(lane="In Progress", bodies=[marker(), receipt])
    # The build had started before the limit killed it (DRE-7108): its start
    # receipt is the oldest comment, so the loop reads a dead run, not a card
    # that never started.
    ordinary["comments"]["nodes"].append(
        {"body": build_started.START_RECEIPT, "createdAt": build_started.RECEIPT_AT})
    with build_started.entered(), patch.multiple(
        reconcile, **_full_sweep_mocks([ordinary])
    ), patch.object(
        reconcile.linear_ops, "count_comments", return_value=0
    ), patch.object(reconcile.linear_ops, "cmd_state") as cmd_state, patch.object(
        reconcile.linear_ops, "cmd_comment"
    ), patch.object(reconcile.linear_ops, "add_label"):
        reconcile.main()
    cmd_state.assert_called_once_with("DRE-3062", reconcile.QUEUE_LANE, "--park")


def test_a_full_sweep_reenters_a_reset_card_exactly_once():
    """The recovery moves the card, and the nudge loop — reading the same
    cached board — does not move it a second time in the same pass."""
    ready = card(bodies=[marker(reset=datetime(2026, 1, 1, tzinfo=UTC))])
    with patch.multiple(reconcile, **_full_sweep_mocks([ready])), patch.object(
        reconcile.linear_ops, "count_comments", return_value=0
    ) as count, patch.object(reconcile.linear_ops, "cmd_state") as cmd_state, patch.object(
        reconcile.linear_ops, "cmd_comment"
    ) as cmd_comment, patch.object(reconcile.linear_ops, "add_label"):
        reconcile.main()
    cmd_state.assert_called_once_with("DRE-3062", START_LANE)
    count.assert_not_called()
    bodies = [c.args[1] for c in cmd_comment.call_args_list]
    assert len(bodies) == 1 and bodies[0].startswith(limit_recovery.RECOVERY_MARK)
    assert reconcile._write_failures == []


# --------------------------------------------------------------------------
# the WIP room is promotion's own (DRE-4934)
# --------------------------------------------------------------------------
def _dre_4811_board():
    """agent-bureau on 2026-09-25, in miniature: a promotion base of 3 of 12
    (two ordinary builds plus the dead card itself, in Todo), and a repo that
    holds far more than 12 active cards once epics, hand-built cards and
    automation cards are counted. Promotion said `WIP 3+0/12`; recovery said
    the room was spent."""
    dead = card(ident="DRE-4811", lane=START_LANE,
                bodies=[marker(kind="linear", reset=datetime(2026, 1, 1, tzinfo=UTC))])
    work = [card(ident=f"DRE-{n}") for n in (101, 102)]
    epics = [
        {**card(ident=f"DRE-{200 + n}"), "title": f"[EPIC] epic {n}"}
        for n in range(10)
    ]
    by_hand = [card(ident=f"DRE-{300 + n}", labels=("repo:agent-bureau", "hand-built"))
               for n in range(4)]
    bots = [card(ident=f"DRE-{400 + n}",
                 labels=("repo:agent-bureau", reconcile.dependabot_card.LABEL))
            for n in range(3)]
    return dead, [dead, *work, *epics, *by_hand, *bots]


def test_a_limit_death_is_redispatched_when_promotion_has_room(monkeypatch, capsys):
    """RED on `main`: recovery counted every active card of the repo — the ten
    epics and the three automation cards included — so 15 of 12 read as no
    room, and DRE-4811 sat in Todo for twenty hours printing "WIP room is
    spent" beside a promotion step reading 3 of 12."""
    monkeypatch.setattr(reconcile, "MAX_WIP", 12)
    dead, board = _dre_4811_board()
    assert reconcile.wip_count(
        [c for c in board if reconcile.card_repo(c) == "agent-bureau"]
    ) >= 12, "the fixture must be a board the wide count calls full"
    dispatched = []
    with patch.object(reconcile, "active_cards", return_value=board), \
         patch.object(reconcile, "redispatch",
                      side_effect=lambda c: dispatched.append(c["identifier"]) or True), \
         patch.object(reconcile.linear_ops, "cmd_comment"):
        reconcile.recover_limit_deaths()
    out = capsys.readouterr().out
    assert "WIP room is spent" not in out, out
    assert dispatched == ["DRE-4811"]


def test_recovery_and_promotion_read_one_wip_room(monkeypatch):
    """The two paths are handed the same number: whatever promotion is told the
    base is, recovery's room is the cap minus exactly that. MUTATION CHECK:
    widen either side's base and the two disagree."""
    monkeypatch.setattr(reconcile, "MAX_WIP", 12)
    _, board = _dre_4811_board()
    seen = {}

    def fake_recover(lops, now, active_account, wip_room, **kw):
        seen["wip_room"] = wip_room
        return []

    # The board carries epics, so the sweep's epic-growth refresh has work to
    # do; it writes descriptions, and nothing here is about it.
    mocks = {**_full_sweep_mocks(board), "report_epic_growth": MagicMock(return_value=[])}
    with patch.multiple(reconcile, **mocks), \
         patch.object(reconcile.limit_recovery, "recover", side_effect=fake_recover), \
         patch.object(reconcile.linear_ops, "count_comments", return_value=0), \
         patch.object(reconcile.linear_ops, "cmd_state"), \
         patch.object(reconcile.linear_ops, "cmd_comment"), \
         patch.object(reconcile.linear_ops, "add_label"), \
         patch.object(reconcile, "redispatch", return_value=True):
        reconcile.main()
    active_count = mocks["promote_ready"].call_args.kwargs["active_count"]
    assert active_count == 3
    assert seen["wip_room"] == reconcile.MAX_WIP - active_count


# --------------------------------------------------------------------------
# a classify or plan death in Planning is re-entered (DRE-4211)
# --------------------------------------------------------------------------
def _linear_board(board):
    """Linear's side of the sweep's ONE board read: the cards in the lanes the
    read asked for, and a record of every read made. Patched in beneath
    `active_cards`, so the lanes the recovery pass is handed are the lanes it
    asked for — a stub of `active_cards` itself would answer any question with
    the whole board and could never see the defect. Since DRE-9308 that read
    is `reconcile._linear_board`, the read door's copy behind it."""
    reads: list[tuple[str, ...]] = []

    def fetch(states):
        reads.append(tuple(states))
        return [c for c in board if c["state"]["name"] in states]

    return fetch, reads


def _drive_recovery(board):
    fetch, reads = _linear_board(board)
    with patch.object(reconcile, "_linear_board", side_effect=fetch), \
         patch.object(reconcile.linear_ops, "cmd_state") as cmd_state, \
         patch.object(reconcile.linear_ops, "cmd_comment") as cmd_comment:
        reconcile.recover_limit_deaths()
    moves = [tuple(c.args) for c in cmd_state.call_args_list]
    receipts = [c.args[0] for c in cmd_comment.call_args_list]
    return moves, receipts, reads


def test_a_classify_death_in_planning_is_reentered_by_the_sweep():
    """RED on `main`: the pass was handed `active_cards()` — Todo, In Progress
    and In Review — so a card whose classify run died on the Linear allowance
    sat in Planning and nothing ever re-entered it (2026-09-28, 13:35 to 15:02
    PT: the planner runs that died were re-sent by hand)."""
    dead = card(ident="DRE-4678", lane="Planning",
                bodies=[marker(kind="linear", stage="classify",
                               reset=datetime(2026, 1, 1, tzinfo=UTC))])
    theirs = card(ident="DRE-4679", lane="Planning", labels=("repo:portico",),
                  bodies=[marker(kind="linear", stage="classify",
                                 reset=datetime(2026, 1, 1, tzinfo=UTC))])
    moves, receipts, _ = _drive_recovery([dead, theirs])
    assert moves == [("DRE-4678", "Intake"), ("DRE-4678", "Planning")], moves
    assert receipts == ["DRE-4678"], "another repo's Planning card is its own sweep's"
    assert reconcile._write_failures == []


def test_a_classify_death_in_intake_is_reentered_by_the_sweep():
    dead = card(ident="DRE-4680", lane="Intake",
                bodies=[marker(kind="linear", stage="classify",
                               reset=datetime(2026, 1, 1, tzinfo=UTC))])
    moves, receipts, _ = _drive_recovery([dead])
    assert moves == [("DRE-4680", "Planning")], moves
    assert receipts == ["DRE-4680"]


def test_widening_the_pass_costs_no_extra_linear_read():
    """The lanes the pass now reads are all inside SWEPT_LANES, which the
    sweep's one board read already covers — so the pass buys nothing. That
    read is of BOARD_READ_LANES since DRE-6576 (SWEPT_LANES plus the outage
    alarm's Triage lane), and the pass is still handed SWEPT_LANES only."""
    board = [card(ident="DRE-4678", lane="Planning",
                  bodies=[marker(kind="linear", stage="plan",
                                 reset=datetime(2026, 1, 1, tzinfo=UTC))])]
    _, _, reads = _drive_recovery(board)
    assert reads == [reconcile.BOARD_READ_LANES], reads


def test_a_parked_triage_card_in_the_board_read_is_never_replanned():
    """DRE-6576 reads Triage for the outage alarm. `REPLAN_FROM` names
    Triage, so a pass handed the whole read would start moving parked
    Triage cards to Planning — it is handed SWEPT_LANES, which has none."""
    parked = card(ident="DRE-4690", lane="Triage",
                  bodies=[marker(kind="linear", stage="classify",
                                 reset=datetime(2026, 1, 1, tzinfo=UTC))])
    moves, receipts, _ = _drive_recovery([parked])
    assert moves == [] and receipts == []


def test_planning_cards_do_not_spend_the_wip_room(monkeypatch, capsys):
    """The WIP room stays promotion's own (DRE-4934) now that the pass sees
    Planning and Intake: a card waiting on a plan occupies no build slot, and
    promotion never counts one. MUTATION CHECK: count the room over the
    widened list and the six Planning cards spend it, so the dead build card
    sits in Todo printing "WIP room is spent" beside a promotion with room."""
    monkeypatch.setattr(reconcile, "MAX_WIP", 3)
    dead = card(ident="DRE-4811", lane=START_LANE,
                bodies=[marker(kind="linear", reset=datetime(2026, 1, 1, tzinfo=UTC))])
    working = card(ident="DRE-101")
    planning = [card(ident=f"DRE-{500 + n}", lane="Planning") for n in range(6)]
    fetch, _ = _linear_board([dead, working, *planning])
    dispatched = []
    with patch.object(reconcile, "_linear_board", side_effect=fetch), \
         patch.object(reconcile, "redispatch",
                      side_effect=lambda c: dispatched.append(c["identifier"]) or True), \
         patch.object(reconcile.linear_ops, "cmd_comment"):
        reconcile.recover_limit_deaths()
    out = capsys.readouterr().out
    assert "WIP room is spent" not in out, out
    assert dispatched == ["DRE-4811"]


# --------------------------------------------------------------------------
# the assumed clock is bounded, and a dead second-critic review is the
# re-review watcher's (DRE-5640)
# --------------------------------------------------------------------------
# DRE-5455 gives every Claude marker with no stated reset an assumed one,
# five hours on. Under a cap nothing here has the wording of (a weekly cap, a
# monthly spend limit) that would bring a card back into the same wall every
# five hours for days, so three assumed-clock deaths in a day hand the card to
# a person. And a `stage=review` death on a Planning card is the second
# critic's: a re-run keeps its run id and the medic marks a run id once, so
# the re-review watcher's fresh run is its re-entry, never a re-run here.
NOW = datetime(2026, 10, 4, 22, 0, tzinfo=UTC)


def _iso(hours_ago: float) -> str:
    return (NOW - timedelta(hours=hours_ago)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def assumed_marker(stage="plan", reset=None, run=RUN) -> str:
    """An assumed-clock Claude marker as dead_run writes it (DRE-5455)."""
    return dead_run.decide(
        0, limit=dead_run.LimitDeath(kind="claude", stage=stage,
                                     reset=reset or NOW + timedelta(hours=4),
                                     run_id=run, reset_assumed=True),
    ).comments[0]


def dated_card(ident="DRE-5640", lane="Planning", nodes=(), labels=()):
    """A card whose comment nodes carry `createdAt`, as the board read selects
    it (`linear_ops.COMMENT_FIELDS`). `nodes` is (body, hours_ago) oldest→newest;
    hours_ago None leaves the node with no `createdAt`."""
    c = card(ident=ident, lane=lane, labels=labels)
    built = []
    for body, hours_ago in nodes:
        node = {"body": body}
        if hours_ago is not None:
            node["createdAt"] = _iso(hours_ago)
        built.append(node)
    c["comments"] = {"nodes": list(reversed(built))}
    return c


def _reentered(stage="plan") -> str:
    return (f"{limit_recovery.RECOVERY_MARK} re-entered {stage} — window reset at "
            f"2026-10-04 10:00 PT. Bounced Planning → Intake → Planning.")


def _three_deaths(ages=(11, 6, 1), *, between=None, stage="plan", newest=None):
    """Three assumed deaths with the recovery's own 🔁 receipt after the first
    and the second — the card came back twice and died a third time."""
    first, second, third = ages
    nodes = [(assumed_marker(stage), first), (between or _reentered(), first - 0.5),
             (assumed_marker(stage), second), (_reentered(), second - 0.5),
             (newest or assumed_marker(stage), third)]
    return nodes


def test_the_contract_constants():
    assert limit_recovery.CLAUDE_ASSUMED_DEATHS_MAX == 3
    assert limit_recovery.CLAUDE_ASSUMED_SPAN_HOURS == 24
    assert limit_recovery.HANDOFF_MARK == "⚠️ limit-recovery:"
    assert limit_recovery.RECOVERY_MARK == "🔁 limit-recovery:"


def test_three_assumed_deaths_in_a_day_hand_the_card_to_a_person_once():
    s = Seams()
    c = dated_card(nodes=_three_deaths())
    lines = s.recover([c], now=NOW)
    assert s.moves == [] and s.reruns == [] and s.dispatched == []
    assert len(s.comments) == 1
    ident, body = s.comments[0]
    assert ident == "DRE-5640"
    assert body.startswith(limit_recovery.HANDOFF_MARK)
    assert limit_recovery.is_receipt(body), "the hand-off must close the marker"
    assert "three times in a day" in body
    assert "named no reset time" in body and "assumed five-hour clock" in body
    assert "not the five-hour usage window" in body
    for way_back in ("Intake then Planning", f"{START_LANE} for a build", "Re-run failed jobs"):
        assert way_back in body, way_back
    assert any("DRE-5640 handed to a human" in line for line in lines)
    assert not any(line.startswith("ERROR:") for line in lines)
    again = Seams()
    again.recover([dated_card(nodes=[*_three_deaths(), (body, 0.5)])], now=NOW)
    assert again.comments == [] and again.moves == [] and again.reruns == []


def test_two_assumed_deaths_wait_and_say_the_clock_was_assumed():
    s = Seams()
    nodes = [(assumed_marker(), 6), (_reentered(), 5.5), (assumed_marker(), 1)]
    lines = s.recover([dated_card(nodes=nodes)], now=NOW)
    assert s.comments == [] and s.moves == [] and s.reruns == []
    assert any("DRE-5640 is waiting until" in line
               and "(assumed — the run named no reset) (claude limit, plan stage)" in line
               for line in lines), lines


def test_a_stated_reset_says_nothing_about_an_assumption():
    s = Seams()
    lines = s.recover([card(bodies=[marker()])], now=BEFORE)
    assert not any("assumed" in line for line in lines), lines


def test_a_death_older_than_a_day_is_not_counted():
    s = Seams()
    s.recover([dated_card(nodes=_three_deaths(ages=(25, 6, 1)))], now=NOW)
    assert s.comments == [] and s.moves == []


def test_the_count_starts_over_behind_a_handoff_receipt():
    handoff = f"{limit_recovery.HANDOFF_MARK} cannot bring this card back on its own — earlier."
    s = Seams()
    s.recover([dated_card(nodes=_three_deaths(between=handoff))], now=NOW)
    assert s.comments == [] and s.moves == []


def test_a_marker_with_no_assumed_field_is_not_counted():
    stated = marker(stage="plan", reset=NOW + timedelta(hours=4))
    assert dead_run.parse_limit_marker(stated)["assumed"] is False
    s = Seams()
    nodes = _three_deaths()
    nodes[2] = (stated, 6)
    s.recover([dated_card(nodes=nodes)], now=NOW)
    assert s.comments == [] and s.moves == []


def test_a_node_with_no_created_at_is_never_counted():
    s = Seams()
    nodes = _three_deaths()
    nodes[0] = (nodes[0][0], None)
    s.recover([dated_card(nodes=nodes)], now=NOW)
    assert s.comments == [] and s.moves == []


def test_an_assumed_reset_that_has_passed_bounces_the_card_like_a_stated_one():
    s = Seams()
    due = assumed_marker(reset=NOW - timedelta(minutes=1))
    s.recover([dated_card(nodes=[(due, 5)])], now=NOW)
    assert s.moves == [("DRE-5640", "Intake"), ("DRE-5640", "Planning")]
    assert len(s.comments) == 1
    body = s.comments[0][1]
    assert body.startswith(limit_recovery.RECOVERY_MARK)
    assert f"window reset at {dead_run.pacific(NOW - timedelta(minutes=1))}" in body


def test_handoff_reason_keeps_its_two_argument_shape():
    m = dead_run.parse_limit_marker(assumed_marker())
    assert limit_recovery.handoff_reason({}, m) is None
    assert limit_recovery.handoff_reason({}, m, assumed_deaths=2) is None
    assert "three times in a day" in limit_recovery.handoff_reason({}, m, assumed_deaths=3)


def _review_death(minutes_ago=1) -> str:
    reset = (NOW - timedelta(minutes=minutes_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return f"🪦 limit-death: kind=claude stage=review reset={reset} run=777 assumed=yes"


def test_a_review_death_on_a_planning_card_is_the_rereview_watchers():
    s = Seams()
    lines = s.recover([dated_card(nodes=[(_review_death(), 5)])], now=NOW)
    assert s.reruns == [] and s.moves == [] and s.dispatched == []
    assert s.comments == []
    assert ("limit-recovery: DRE-5640 review death (claude limit) is the re-review "
            "watcher's — it waits out the marker's reset, then asks for the review "
            "again") in lines
    assert not any("once the wall is down" in line for line in lines), lines


def test_a_review_death_on_a_planning_card_spends_no_wip_room():
    s = Seams()
    lines = s.recover([dated_card(nodes=[(_review_death(), 5)])], now=NOW, wip_room=0)
    assert not any("WIP room" in line for line in lines), lines
    assert any("re-review watcher's" in line for line in lines)


def test_a_review_death_in_review_is_rerun_as_today():
    s = Seams()
    s.recover([dated_card(lane="In Review", nodes=[(_review_death(), 5)])], now=NOW)
    assert s.reruns == ["777"]
    assert len(s.comments) == 1
    assert s.comments[0][1].startswith(limit_recovery.RECOVERY_MARK)


def test_a_third_assumed_review_death_on_a_planning_card_is_handed_off():
    s = Seams()
    nodes = _three_deaths(stage="review", newest=_review_death())
    s.recover([dated_card(nodes=nodes)], now=NOW)
    assert s.reruns == [] and s.moves == [] and s.dispatched == []
    assert len(s.comments) == 1
    body = s.comments[0][1]
    assert body.startswith(limit_recovery.HANDOFF_MARK)
    assert "three times in a day" in body
    # The way back is a fresh review, never a re-run of the dead one.
    assert "re-review watcher" in body
    import review_rerun
    assert f"`{review_rerun.RERUN_REVIEW_ACT}` on the epic" in body
    assert "Not Re-run failed jobs" in body
    for other in ("Intake then Planning", f"{START_LANE} for a build"):
        assert other not in body, other


def test_a_third_assumed_review_death_in_review_keeps_the_rerun_way_back():
    s = Seams()
    nodes = _three_deaths(stage="review", newest=_review_death())
    s.recover([dated_card(lane="In Review", nodes=nodes)], now=NOW)
    assert len(s.comments) == 1
    body = s.comments[0][1]
    assert body.startswith(limit_recovery.HANDOFF_MARK)
    assert "Re-run failed jobs for a fix, review or sync run" in body
    assert "re-review watcher" not in body


# --------------------------------------------------------------------------
# every limit-death marker has a clock (DRE-4208)
# --------------------------------------------------------------------------
# DRE-3682 stood five days on a `kind=linear stage=classify` marker with no
# recovery receipt under it. "Not a strike" had come to mean "not tracked at
# all": a waiting marker printed `is waiting until …` forever, a held card was
# skipped silently, and a Planning review death was left to a watcher nothing
# checked had come. Every marker now has a clock, read off its own comment
# node's `createdAt`: past LIMIT_DEATH_CLOCK_MINUTES the card is handed to a
# person out loud — held, hand-built and planner cards included — and the
# sweep goes red on a standing defect, never on a write failure.
STOOD = 7          # hours: past the six-hour window
FRESH = 2          # hours: inside it


def _clock_card(body, hours_ago, *, ident="DRE-4208", lane=lane_contract.QUEUE_LANE, labels=()):
    return dated_card(ident=ident, lane=lane, nodes=[(body, hours_ago)],
                      labels=("repo:agent-bureau", *labels))


def _errors(lines):
    return [line for line in lines if line.startswith("ERROR:")]


def _stood_error(ident="DRE-4208"):
    return f"ERROR: limit-recovery {ident}: {limit_recovery.STOOD_PHRASE}"


def test_the_clock_contract_constants():
    assert dead_run.LIMIT_DEATH_CLOCK_MINUTES == 360
    assert limit_recovery.LIMIT_DEATH_CLOCK_MINUTES == dead_run.LIMIT_DEATH_CLOCK_MINUTES
    assert limit_recovery.STOOD_PHRASE == "the limit-death marker has stood"


# ---- marker_node agrees with waiting --------------------------------------
def _window(c):
    import linear_ops
    return linear_ops.window_nodes(c["comments"])


def test_marker_node_is_the_marker_s_node_under_an_ordinary_comment():
    c = dated_card(nodes=[(marker(), 3), ("Looking at this now — Sid", 1)])
    node = limit_recovery.marker_node(c)
    assert node is _window(c)[0]
    assert limit_recovery.waiting(limit_recovery._bodies(c)) is not None


def test_marker_node_is_none_under_a_receipt_as_waiting_is():
    c = dated_card(nodes=[(marker(), 3), ("🧹 Reconcile: re-dispatched.", 1)])
    assert limit_recovery.marker_node(c) is None
    assert limit_recovery.waiting(limit_recovery._bodies(c)) is None


def test_marker_node_is_the_newer_of_two_markers():
    c = dated_card(nodes=[(marker(run="1"), 9), (marker(run="2"), 3)])
    node = limit_recovery.marker_node(c)
    assert node is _window(c)[1]
    assert limit_recovery.waiting(limit_recovery._bodies(c))["run"] == "2"


def test_marker_age_reads_that_node_s_created_at():
    c = dated_card(nodes=[(marker(run="1"), 9), (marker(run="2"), 3), ("a reply", 1)])
    node = limit_recovery.marker_node(c)
    assert limit_recovery.marker_age_minutes(node, NOW) == pytest.approx(180)
    assert limit_recovery.marker_age_minutes(None, NOW) is None
    assert limit_recovery.marker_age_minutes({"body": marker()}, NOW) is None
    assert limit_recovery.marker_age_minutes({"body": marker(), "createdAt": "soon"}, NOW) is None


# ---- the table, row by row ------------------------------------------------
def _waiting_on_switch():
    """No trigger yet: a Claude marker waiting for its recorded account."""
    return marker(reset=None, account="main")


def _due():
    """A trigger has fired: the reset passed an hour ago."""
    return marker(reset=NOW - timedelta(hours=1))


def _rows():
    """(row, card at a given age, recover kwargs) — one per table row."""
    return {
        "handoff": (lambda age: _clock_card(marker(reset=None), age), {}),
        "held": (lambda age: _clock_card(marker(kind="linear", reset=None), age,
                                         labels=(dead_run.HOLD_LABEL,)), {}),
        # The watcher's clock runs from its reset, so the row's reset passed a
        # whole clock ago: the watcher has had its turn.
        "watcher": (lambda age: _clock_card(_review_death(minutes_ago=STOOD * 60), age,
                                            lane="Planning"), {}),
        "room": (lambda age: _clock_card(_due(), age), {}),
        "no-room": (lambda age: _clock_card(_due(), age), {"wip_room": 0}),
        "no-trigger": (lambda age: _clock_card(_waiting_on_switch(), age), {}),
        "terminal": (lambda age: _clock_card(_waiting_on_switch(), age, lane="Done"), {}),
    }


def _run(row, age, *, now=NOW):
    build, kwargs = _rows()[row]
    s = Seams()
    lines = s.recover([build(age)], now=now, **kwargs)
    return s, lines


@pytest.mark.parametrize("row", list(_rows()))
def test_under_the_window_every_row_is_today_s_behavior_line_for_line(row):
    """A marker inside the window behaves exactly as a marker of unknown age
    — which is to say exactly as it did before the clock existed."""
    young, young_lines = _run(row, FRESH)
    unknown, unknown_lines = _run(row, None)
    assert young_lines == unknown_lines
    assert young.comments == unknown.comments
    assert (young.moves, young.reruns, young.dispatched) == (
        unknown.moves, unknown.reruns, unknown.dispatched)
    assert not any(limit_recovery.STOOD_PHRASE in line for line in young_lines)
    assert not any(limit_recovery.STOOD_PHRASE in body for _, body in young.comments)


@pytest.mark.parametrize("lane", ["Backlog", "Queued"])
def test_the_handoff_names_the_queue_lane_to_park_in(monkeypatch, lane):
    """DRE-6745: the hand-off tells a person to park the card in `QUEUE_LANE`
    — `Queued` under the shipped contract since DRE-6742 moved the planning
    exit, `Backlog` before it."""
    assert limit_recovery.QUEUE_LANE == "Queued"
    monkeypatch.setattr(limit_recovery, "QUEUE_LANE", lane)
    s, _ = _run("handoff", FRESH)
    body = s.comments[0][1]
    assert f"park it in {lane} until the account is released" in body


def test_row_handoff_reason_is_the_clock_answered_early_at_any_age():
    for age in (FRESH, STOOD):
        s, lines = _run("handoff", age)
        assert len(s.comments) == 1, age
        body = s.comments[0][1]
        assert body.startswith(limit_recovery.HANDOFF_MARK)
        assert "names no reset time and no account" in body
        assert limit_recovery.STOOD_PHRASE not in body
        assert _errors(lines) == [], age


def test_row_held_under_the_window_is_skipped_silently():
    s, lines = _run("held", FRESH)
    assert lines == [] and s.comments == []
    assert s.moves == [] and s.reruns == [] and s.dispatched == []


def test_row_held_past_the_window_is_handed_to_a_person_out_loud():
    s, lines = _run("held", 6)
    assert len(s.comments) == 1
    ident, body = s.comments[0]
    assert ident == "DRE-4208"
    assert body.startswith(limit_recovery.HANDOFF_MARK)
    assert limit_recovery.STOOD_PHRASE in body
    assert limit_recovery.is_receipt(body), "the hand-off must close the marker"
    errors = _errors(lines)
    assert len(errors) == 1 and errors[0].startswith(_stood_error())
    # Never a re-entry, never a label or lane change: the comment is the
    # only write the pass made.
    assert s.moves == [] and s.reruns == [] and s.dispatched == []
    assert [c[0] for c in s.lops.method_calls] == ["cmd_comment"]


def test_row_held_with_a_trigger_and_room_is_still_never_reentered():
    s = Seams()
    lines = s.recover([_clock_card(_due(), STOOD, labels=(dead_run.HOLD_LABEL,))], now=NOW)
    assert s.moves == [] and s.dispatched == [] and s.reruns == []
    assert len(s.comments) == 1 and limit_recovery.STOOD_PHRASE in s.comments[0][1]
    assert len(_errors(lines)) == 1


@pytest.mark.parametrize("age", [FRESH, STOOD, 120, None])
def test_a_held_card_s_sync_death_is_reentered_as_today_at_any_age(age):
    s = Seams()
    s.recover([_clock_card(marker(kind="linear", stage="sync", reset=None), age,
                           lane="In Review", labels=(dead_run.HOLD_LABEL,))], now=NOW)
    assert s.reruns == [RUN]
    assert len(s.comments) == 1
    assert s.comments[0][1].startswith(limit_recovery.RECOVERY_MARK)


def test_row_watcher_under_the_window_keeps_today_s_line():
    s, lines = _run("watcher", FRESH)
    assert s.comments == []
    assert lines == [
        "limit-recovery: DRE-4208 review death (claude limit) is the re-review "
        "watcher's — it waits out the marker's reset, then asks for the review again"
    ]


def test_row_watcher_past_the_window_says_the_watcher_did_not_come():
    s, lines = _run("watcher", STOOD)
    assert s.reruns == [] and s.moves == [] and s.dispatched == []
    assert len(s.comments) == 1
    body = s.comments[0][1]
    assert body.startswith(limit_recovery.HANDOFF_MARK)
    assert limit_recovery.STOOD_PHRASE in body
    import review_rerun
    assert f"`{review_rerun.RERUN_REVIEW_ACT}`" in body, "the way back is a fresh review"
    errors = _errors(lines)
    assert len(errors) == 1 and errors[0].startswith(_stood_error())


@pytest.mark.parametrize("age", [FRESH, STOOD])
def test_row_trigger_with_room_reenters_as_today(age):
    s, lines = _run("room", age)
    assert s.moves == [("DRE-4208", START_LANE)]
    assert len(s.comments) == 1 and s.comments[0][1].startswith(limit_recovery.RECOVERY_MARK)
    assert _errors(lines) == []


def test_row_trigger_without_room_under_the_window_is_today_s_line():
    s, lines = _run("no-room", FRESH)
    assert s.comments == [] and s.moves == []
    assert len(lines) == 1 and "WIP room is spent this pass — next sweep" in lines[0]


def test_row_trigger_without_room_past_the_window_errors_and_posts_nothing():
    """A hand-off would close the marker and stop the recovery, so the ready
    line stands and an ERROR line names the age beside it."""
    s, lines = _run("no-room", STOOD)
    assert s.comments == [] and s.moves == []
    assert any("WIP room is spent this pass — next sweep" in line for line in lines)
    errors = _errors(lines)
    assert len(errors) == 1
    assert errors[0].startswith(f"{_stood_error()} 7.0 hours")


def test_row_no_trigger_under_the_window_keeps_waiting():
    s, lines = _run("no-trigger", FRESH)
    assert s.comments == []
    assert lines == ["limit-recovery: DRE-4208 is waiting until the account switches "
                     "away from main (claude limit, build stage)"]


def test_row_no_trigger_past_the_window_is_handed_to_a_person_once():
    s, lines = _run("no-trigger", STOOD)
    assert s.moves == [] and s.reruns == [] and s.dispatched == []
    assert len(s.comments) == 1
    body = s.comments[0][1]
    assert body.startswith(limit_recovery.HANDOFF_MARK)
    assert f"{limit_recovery.STOOD_PHRASE} 7.0 hours" in body
    errors = _errors(lines)
    assert len(errors) == 1 and errors[0].startswith(f"{_stood_error()} 7.0 hours")


@pytest.mark.parametrize("age", [FRESH, STOOD])
def test_row_terminal_is_skipped(age):
    s, lines = _run("terminal", age)
    assert lines == [] and s.comments == [] and s.moves == []


def test_the_clock_hand_off_is_posted_at_most_once():
    s, _ = _run("held", STOOD)
    receipt = s.comments[0][1]
    after = dated_card(ident="DRE-4208", lane="In Progress",
                       nodes=[(marker(kind="linear", reset=None), STOOD), (receipt, 0.1)],
                       labels=("repo:agent-bureau", dead_run.HOLD_LABEL))
    assert limit_recovery.waiting(limit_recovery._bodies(after)) is None
    assert limit_recovery.marker_node(after) is None
    again = Seams()
    lines = again.recover([after], now=NOW + timedelta(hours=30))
    assert again.comments == [] and lines == []


# ---- a stated reset still to come is a real wait ----------------------------
# A Claude run can name a reset up to a day out (a weekly cap). Past the clock
# but before that reset, the card is still waiting on a trigger the sweep WILL
# answer: handing it off would close the marker, and nothing would bring it
# back when the reset arrives.
LATER = NOW + timedelta(hours=9)     # the reset, still ahead at NOW


def _waiting_on_a_later_reset(**kw):
    return _clock_card(marker(reset=LATER), STOOD, **kw)


def test_a_stated_reset_still_ahead_past_the_window_keeps_waiting():
    s = Seams()
    lines = s.recover([_waiting_on_a_later_reset()], now=NOW)
    assert s.comments == [] and s.moves == []
    assert _errors(lines) == []
    assert lines == [f"limit-recovery: DRE-4208 is waiting until "
                     f"{dead_run.pacific(LATER)} (claude limit, build stage)"]


def test_a_stated_reset_still_ahead_is_reentered_when_it_arrives():
    card = _waiting_on_a_later_reset()
    s = Seams()
    s.recover([card], now=NOW)
    assert limit_recovery.waiting(limit_recovery._bodies(card)) is not None
    s.recover([card], now=LATER + timedelta(minutes=5))
    assert s.moves == [("DRE-4208", START_LANE)]
    assert len(s.comments) == 1 and s.comments[0][1].startswith(limit_recovery.RECOVERY_MARK)


def test_a_watcher_s_review_death_with_its_reset_still_ahead_is_not_handed_off():
    """The watcher waits out the marker's reset, so before it the watcher has
    not failed to come."""
    s = Seams()
    late = (f"🪦 limit-death: kind=claude stage=review "
            f"reset={LATER.strftime('%Y-%m-%dT%H:%M:%SZ')} run=777")
    lines = s.recover([_clock_card(late, STOOD, lane="Planning")], now=NOW)
    assert s.comments == [] and _errors(lines) == []
    assert "is the re-review watcher's" in lines[0]


def _just_reset(minutes_ago=5):
    reset = (NOW - timedelta(minutes=minutes_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return f"🪦 limit-death: kind=claude stage=review reset={reset} run=777"


def test_a_watcher_s_review_death_just_past_its_reset_is_not_handed_off():
    """A stated reset more than the clock after the marker: the first sweep
    after it is the first the watcher could act on, so the watcher has not
    failed to come — its clock runs from the reset."""
    s = Seams()
    lines = s.recover([_clock_card(_just_reset(), 16, lane="Planning")], now=NOW)
    assert s.comments == [] and _errors(lines) == []
    assert s.reruns == [] and s.moves == [] and s.dispatched == []
    assert "is the re-review watcher's" in lines[0]


def test_a_watcher_s_review_death_is_handed_off_a_clock_after_its_reset():
    card = _clock_card(_just_reset(), 16, lane="Planning")
    s = Seams()
    hours = limit_recovery.LIMIT_DEATH_CLOCK_MINUTES / 60
    s.recover([card], now=NOW + timedelta(hours=hours) - timedelta(minutes=10))
    assert s.comments == []
    lines = s.recover([card], now=NOW + timedelta(hours=hours))
    assert len(s.comments) == 1
    body = s.comments[0][1]
    assert body.startswith(limit_recovery.HANDOFF_MARK)
    assert f"{limit_recovery.STOOD_PHRASE} 22.0 hours" in body, "the age is the marker's own"
    errors = _errors(lines)
    assert len(errors) == 1 and errors[0].startswith(_stood_error())


def test_a_held_watcher_s_review_death_keeps_the_marker_s_own_clock():
    """Nothing re-enters a held card, so its clock is the marker's age."""
    s = Seams()
    lines = s.recover([_clock_card(_just_reset(), 16, lane="Planning",
                                   labels=(dead_run.HOLD_LABEL,))], now=NOW)
    assert len(s.comments) == 1 and limit_recovery.STOOD_PHRASE in s.comments[0][1]
    assert len(_errors(lines)) == 1


def test_the_review_marker_says_the_plan_review_clock_runs_from_the_reset():
    for kwargs in ({}, {"reset_assumed": True}):
        body = dead_run.limit_marker("claude", "review", RESET, RUN, **kwargs)
        assert "of the reset, for an epic's plan review" in body
        assert body.rstrip().endswith("a person must act.")
    assert "of the reset" not in dead_run.limit_marker("claude", "build", RESET, RUN)


def test_a_reason_s_closing_period_is_not_printed_in_the_handed_off_line(monkeypatch):
    monkeypatch.setattr(limit_recovery, "handoff_reason",
                        lambda *a, **kw: "the run named nothing.")
    s = Seams()
    lines = s.recover([_clock_card(marker(reset=None), FRESH)], now=NOW)
    assert lines == ["limit-recovery: DRE-4208 handed to a human — the run named nothing"]


def test_a_held_card_waiting_on_a_later_reset_is_still_noticed():
    """Nothing here re-enters a held card, whenever its reset comes."""
    s = Seams()
    lines = s.recover([_waiting_on_a_later_reset(labels=(dead_run.HOLD_LABEL,))], now=NOW)
    assert len(s.comments) == 1 and limit_recovery.STOOD_PHRASE in s.comments[0][1]
    assert len(_errors(lines)) == 1


def test_the_stated_reset_marker_does_not_promise_a_hand_off_before_its_reset():
    body = dead_run.limit_marker("claude", "build", RESET, RUN)
    assert "once the reset has passed" in body
    assumed = dead_run.limit_marker("claude", "build", RESET, RUN, reset_assumed=True)
    assert "once the reset has passed" not in assumed
    linear = dead_run.limit_marker("linear", "classify", None, RUN)
    assert "once the reset has passed" not in linear


@pytest.mark.parametrize("row", ["held", "watcher", "no-room", "no-trigger"])
def test_a_marker_of_unknown_age_is_never_stale(row):
    s, lines = _run(row, None, now=NOW + timedelta(days=1000))
    assert _errors(lines) == []
    assert not any(limit_recovery.STOOD_PHRASE in body for _, body in s.comments)


def test_the_clock_reads_the_constant(monkeypatch):
    monkeypatch.setattr(limit_recovery, "LIMIT_DEATH_CLOCK_MINUTES", 60)
    s, lines = _run("no-trigger", FRESH)
    assert len(s.comments) == 1 and limit_recovery.STOOD_PHRASE in s.comments[0][1]
    assert _errors(lines)[0].startswith(f"{_stood_error()} 2.0 hours")


# ---- the marker names the clock -------------------------------------------
_MARKER_CASES = {
    "stated": (("claude", "build", RESET, RUN), {},
               "🪦 limit-death: kind=claude stage=build reset=2026-09-05T20:30:00Z run=33912345678"),
    "assumed": (("claude", "plan", RESET, RUN), {"reset_assumed": True},
                "🪦 limit-death: kind=claude stage=plan reset=2026-09-05T20:30:00Z "
                "run=33912345678 assumed=yes"),
    "linear": (("linear", "classify", None, RUN), {},
               "🪦 limit-death: kind=linear stage=classify reset=unknown run=33912345678"),
    "linear-account": (("linear", "sync", RESET, RUN, "main"), {},
                       "🪦 limit-death: kind=linear stage=sync reset=2026-09-05T20:30:00Z "
                       "run=33912345678 account=main"),
}


@pytest.mark.parametrize("case", list(_MARKER_CASES))
def test_a_marker_that_promises_a_reentry_ends_on_the_clock(case):
    args, kwargs, _ = _MARKER_CASES[case]
    body = dead_run.limit_marker(*args, **kwargs)
    last = body.rstrip().rsplit(". ", 1)[-1]
    assert "6 hours" in last, last
    assert "a person must act" in last, last


def test_the_clock_in_the_marker_is_rendered_from_the_constant(monkeypatch):
    monkeypatch.setattr(dead_run, "LIMIT_DEATH_CLOCK_MINUTES", 120)
    body = dead_run.limit_marker("claude", "build", RESET, RUN)
    assert "within 2 hours of this marker" in body
    assert "6 hours" not in body


def test_the_marker_that_already_hands_off_gains_nothing():
    body = dead_run.limit_marker("claude", "build", None, RUN)
    assert body.endswith("when the wall comes down, and it hands the card to a person.")
    assert "a person must act" not in body
    assert "hours of this marker" not in body


@pytest.mark.parametrize("case", list(_MARKER_CASES))
def test_the_marker_s_first_line_is_byte_identical(case):
    args, kwargs, first = _MARKER_CASES[case]
    body = dead_run.limit_marker(*args, **kwargs)
    assert body.split("\n", 1)[0] == first
    parsed = dead_run.parse_limit_marker(body)
    kind, stage, reset, run = args[:4]
    assert parsed == {"kind": kind, "stage": stage, "reset": reset, "run": run,
                      "account": args[4] if len(args) > 4 else None,
                      "assumed": bool(kwargs.get("reset_assumed"))}


# --------------------------------------------------------------------------
# DRE-8690: a later critic verdict is the "wall is down" trigger for a Claude
# review death, and a review re-run never waits on, or spends, WIP room
# --------------------------------------------------------------------------
# 2026-11-01: the fleet's Claude account hit its monthly spend limit at 11:34
# PT, the credential was rotated at 13:08, and a review on PR #4470 succeeded
# at 13:25. The two reviews the medic had marked at 13:09 and 13:10 waited for
# the marker's reset, 17:00 PT, because nothing else could bring them back.
WALL_MARKER_AT = datetime(2026, 11, 1, 20, 10, tzinfo=UTC)    # 13:10 PT
WALL_RESET = datetime(2026, 11, 2, 1, 0, tzinfo=UTC)          # 17:00 PT
WALL_NOW = datetime(2026, 11, 1, 21, 31, tzinfo=UTC)          # 14:31 PT — before the reset
VERDICT_AT = datetime(2026, 11, 1, 21, 25, 19, tzinfo=UTC)    # 13:25 PT, PR #4470
WALL_RUN = "41349671195"


def wall_card(ident="DRE-8553", *, stage="review", kind="claude", lane="In Review",
              at=WALL_MARKER_AT):
    """The card as the board read hands it over: the medic's marker, as it
    wrote it on 11-01, on a node carrying its `createdAt`."""
    body = (f"🪦 limit-death: kind={kind} stage={stage} "
            f"reset={WALL_RESET.strftime('%Y-%m-%dT%H:%M:%SZ')} run={WALL_RUN}")
    c = card(ident=ident, lane=lane)
    c["comments"] = {"nodes": [{"body": body,
                                "createdAt": at.strftime("%Y-%m-%dT%H:%M:%S.000Z")}]}
    return c


def test_a_verdict_after_a_claude_review_death_reruns_it_now():
    """MUTATION CHECK: drop the wall-down trigger and the review waits for
    17:00 PT, the marker's reset — which is what happened on 11-01."""
    s = Seams()
    lines = s.recover([wall_card()], now=WALL_NOW, wall_down_at=VERDICT_AT)
    assert s.reruns == [WALL_RUN]
    assert len(s.comments) == 1
    ident, receipt = s.comments[0]
    assert ident == "DRE-8553"
    assert receipt.startswith(limit_recovery.RECOVERY_MARK)
    assert "2026-11-01 13:25 PT" in receipt, "the receipt names the verdict's time in PT"
    assert "wall is down" in receipt
    assert "succeeded after this death" in receipt
    assert any("re-entered" in line for line in lines)


def test_a_verdict_older_than_the_death_is_no_trigger():
    s = Seams()
    lines = s.recover([wall_card()], now=WALL_NOW,
                      wall_down_at=WALL_MARKER_AT - timedelta(minutes=30))
    assert s.reruns == [] and s.comments == []
    assert any("is waiting until" in line for line in lines)


def test_no_verdict_leaves_the_clock_alone():
    s = Seams()
    s.recover([wall_card()], now=WALL_NOW, wall_down_at=None)
    assert s.reruns == [] and s.comments == []


@pytest.mark.parametrize("lane", [START_LANE, lane_contract.QUEUE_LANE])
def test_a_build_stage_death_never_takes_the_wall_down_trigger(lane):
    s = Seams()
    s.recover([wall_card(stage="build", lane=lane)], now=WALL_NOW, wall_down_at=VERDICT_AT)
    assert s.reruns == [] and s.moves == [] and s.dispatched == [] and s.comments == []


def test_a_linear_review_death_never_takes_the_wall_down_trigger():
    """A verdict says the Claude account can run; it says nothing of Linear's
    quota, so a Linear marker keeps its own triggers."""
    s = Seams()
    c = wall_card(kind="linear")
    s.recover([c], now=WALL_NOW, wall_down_at=VERDICT_AT)
    assert s.reruns == [] and s.comments == []


def test_a_marker_of_unknown_age_never_takes_the_wall_down_trigger():
    c = wall_card()
    del c["comments"]["nodes"][0]["createdAt"]
    s = Seams()
    s.recover([c], now=WALL_NOW, wall_down_at=VERDICT_AT)
    assert s.reruns == []


def test_a_planning_review_death_stays_the_watchers():
    """The second critic's review is re-entered by the re-review watcher as a
    fresh run, never re-run here (DRE-5640) — whatever the trigger."""
    s = Seams()
    s.recover([wall_card(lane="Planning")], now=WALL_NOW, wall_down_at=VERDICT_AT)
    assert s.reruns == []


def test_a_review_reentry_needs_no_wip_room():
    """MUTATION CHECK: drop the review exemption and a full board holds the
    re-run back with 'the WIP room is spent'."""
    s = Seams()
    lines = s.recover([wall_card()], now=WALL_NOW, wall_down_at=VERDICT_AT, wip_room=0)
    assert s.reruns == [WALL_RUN]
    assert not any("WIP room" in line for line in lines)


def test_a_review_reentry_at_its_reset_needs_no_wip_room_either():
    s = Seams()
    s.recover([wall_card()], now=WALL_RESET + timedelta(minutes=1), wip_room=0)
    assert s.reruns == [WALL_RUN]


def test_a_review_reentry_spends_no_room_of_another_card():
    """One slot left: the review re-run takes none of it, so the build that
    follows it in the same pass still comes back."""
    s = Seams()
    build = card(ident="DRE-1", bodies=[marker(reset=datetime(2026, 1, 1, tzinfo=UTC))])
    s.recover([wall_card(), build], now=WALL_NOW, wall_down_at=VERDICT_AT, wip_room=1)
    assert s.reruns == [WALL_RUN]
    assert s.moves == [("DRE-1", START_LANE)]


class _Listing:
    """`reconcile.gh`, answering the sweep's one open-PR listing and counting it."""

    def __init__(self, prs, fail=False):
        self.prs = prs
        self.fail = fail
        self.listings = 0

    def __call__(self, *args):
        if args[:2] == ("pr", "list"):
            self.listings += 1
            if self.fail:
                raise RuntimeError("HTTP 502: Bad Gateway")
            return json.dumps(self.prs)
        return ""


def _verdict_pr():
    return {"number": 4470, "headRefName": "agent/DRE-8600-other",
            "headRefOid": "c" * 40, "baseRefName": "main",
            "isCrossRepository": False,
            "mergeStateStatus": "CLEAN", "isDraft": False,
            "comments": [{"author": {"login": "agent-bureau-qa-bot"},
                          "createdAt": "2026-11-01T21:25:19Z",
                          "body": f"🔎 QA Critic — VERDICT: APPROVE @{'c' * 40}"}]}


def _wrapper_wall(listing):
    seen = {}

    def fake_recover(lops, now, active_account, wip_room, **kw):
        seen.update(kw)
        return []

    with patch.object(reconcile, "active_cards", return_value=[]), \
         patch.object(reconcile, "gh", side_effect=listing), \
         patch.object(reconcile.limit_recovery, "recover", side_effect=fake_recover):
        reconcile.recover_limit_deaths()
    return seen


def test_the_wrapper_passes_the_newest_verdict_in_the_listing():
    listing = _Listing([_verdict_pr()])
    seen = _wrapper_wall(listing)
    assert seen["wall_down_at"] == VERDICT_AT
    # The listing is the sweep's, read once: the crashed-review pass after
    # this one reads the same memo and asks GitHub nothing.
    with patch.object(reconcile, "gh", side_effect=listing):
        assert reconcile._open_pr_listing() is not None
    assert listing.listings == 1


def test_the_wrapper_passes_none_when_the_listing_is_unreadable():
    seen = _wrapper_wall(_Listing([], fail=True))
    assert "wall_down_at" in seen and seen["wall_down_at"] is None
    reconcile._write_failures.clear()


def test_the_wrapper_passes_none_when_no_verdict_is_listed():
    pr = _verdict_pr()
    pr["comments"] = []
    seen = _wrapper_wall(_Listing([pr]))
    assert "wall_down_at" in seen and seen["wall_down_at"] is None
