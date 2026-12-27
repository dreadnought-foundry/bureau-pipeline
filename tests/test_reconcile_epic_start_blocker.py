"""RED-first: the sweep does not start an approved epic whose own blocker is
still open (DRE-11776).

Both of the sweep's start paths moved an epic waiting in Green Light to In
Progress without reading a relation of the epic itself: `start_queued_epics`
(the cap's line, `epic-queued`) and `_start_auto_epics` (the automatic start's
five conditions, none of which reads a blocker). The children's gate,
`epic_blockers_unmet(..., release_at_build_done=True)`, then held every child,
so nothing was built — but the epic was started and a plan run was spent, 16
times on one epic on 2026-12-15.

Both paths now ask that gate first, through one helper,
`reconcile.epic_start_blockers`, and say once on the card why the epic was
not started: one `⏸️ epic-waits:` receipt under `epic-waits-on-blocker`,
naming each open blocker and its lane, never posted again while a standing
hold naming the same blockers is on the card.

The world below is the pass's own seams, faked at the read: the pass's epic
record (`_read_epic_records`, whose failure is a gap), a blocker epic's record
(`_blocker_epic`), a blocker card's title and parent (`_blocker_card`) and the
epic's thread (`linear_ops.comment_timeline`). Every write is recorded.

Run: cd bureau-pipeline && python3 -m pytest tests/test_reconcile_epic_start_blocker.py -v
"""
from __future__ import annotations

import contextlib
import copy
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import admission  # noqa: E402
import auto_start  # noqa: E402
import auto_start_switch  # noqa: E402
import epic_cap  # noqa: E402
import linear_ops  # noqa: E402
import pipeline_act  # noqa: E402
import reconcile  # noqa: E402

GREEN_LIGHT = epic_cap.GREEN_LIGHT
IN_PROGRESS = epic_cap.IN_PROGRESS
CAP = 15
QUEUED_PATH = "queued"
AUTO_PATH = "auto"
PATHS = (QUEUED_PATH, AUTO_PATH)

#: The receipt's act and its first words, as `_standing_hold` reads them.
HOLD_ACT = "epic-waits-on-blocker"
HOLD_OPENER = "⏸️ epic-waits:"


def _iso(minutes_ago: float = 0) -> str:
    moment = datetime.now(UTC) - timedelta(minutes=minutes_ago)
    return moment.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _child(ident: str, state: str) -> dict:
    return {"identifier": ident, "title": f"build {ident}", "state": {"name": state},
            "labels": {"nodes": []}, "children": {"nodes": []}}


def _blocker_epic_record(ident: str, *, built_out: bool) -> dict:
    """An In Progress blocker epic: built out when its one child is Done, not
    built out while that child is still Queued (an agent builds it)."""
    return {"identifier": ident, "title": f"[EPIC] {ident}", "priority": 3,
            "createdAt": _iso(20_000), "state": {"name": IN_PROGRESS},
            "children": {"pageInfo": {"hasNextPage": False},
                         "nodes": [_child(f"{ident}1", "Done" if built_out else "Queued")]}}


class World:
    """The board both start paths read and write.

    `epics` is `{identifier: [(blocker, its lane), …]}`, each epic waiting in
    Green Light in that order (the cap's line, or the automatic start's
    decisions). `queued` puts the `epic-queued` label on them (the queue's
    path); without it they are the automatic start's. `blocker_epics` holds
    the records of blockers that are epics; any other blocker is an ordinary
    card. `unreadable` names epics whose record read fails."""

    def __init__(self, epics: dict, *, queued: bool, free: int = 1,
                 blocker_epics: dict | None = None, unreadable=()):
        self.order = list(epics)
        self.relations = {k: list(v) for k, v in epics.items()}
        self.queued = queued
        self.free = free
        self.blocker_epics = dict(blocker_epics or {})
        self.unreadable = set(unreadable)
        self.lanes = {ident: GREEN_LIGHT for ident in epics}
        self.threads: dict[str, list[dict]] = {ident: [] for ident in epics}
        self.writes: list[tuple] = []
        self.record_reads: list[str] = []

    # --- the reads ------------------------------------------------------- #
    def _labels(self) -> dict:
        names = ["repo:bureau-pipeline"] + ([epic_cap.QUEUED_LABEL] if self.queued else [])
        return {"nodes": [{"name": n} for n in names]}

    def card(self, ident: str) -> dict:
        return {"id": f"uuid-{ident}", "identifier": ident, "title": f"[EPIC] {ident}",
                "description": "", "priority": 2, "createdAt": _iso(10_000),
                "state": {"name": self.lanes[ident]}, "labels": self._labels(),
                "history": {"nodes": []}}

    def record(self, ident: str) -> dict:
        """The pass's epic record: the card, its blockedBy relations with each
        blocker's state inline, and its lane moves."""
        return {**self.card(ident),
                "inverseRelations": {
                    "pageInfo": {"hasNextPage": False, "endCursor": None},
                    "nodes": [{"type": "blocks",
                               "issue": {"identifier": b, "state": {"name": s}}}
                              for b, s in self.relations[ident]]}}

    def read_epic_records(self, idents):
        for ident in idents:
            self.record_reads.append(ident)
            if ident in self.unreadable:
                reconcile._epic_record_gaps[ident] = "Linear answered HTTP 503"
            else:
                reconcile._epic_records[ident] = self.record(ident)

    def blocker_epic(self, ident):
        return copy.deepcopy(self.blocker_epics.get(ident))

    def blocker_card(self, ident):
        return {"identifier": ident, "title": f"an ordinary card {ident}",
                "state": {"name": "Queued"}, "parent": None}

    def waiting(self) -> list[dict]:
        return [self.card(i) for i in self.order
                if self.lanes[i] == GREEN_LIGHT and self.queued]

    def fleet_state(self) -> dict:
        in_motion = [{"identifier": f"DRE-{9000 + n}"} for n in range(CAP - self.free)]
        in_motion += [{"identifier": i} for i in self.order if self.lanes[i] == IN_PROGRESS]
        return {"cap": CAP, "count_rollup_parents": False,
                "in_motion": in_motion, "waiting": self.waiting()}

    def get_issue(self, ident, *, fresh=False):
        return self.card(ident)

    def comment_timeline(self, ident, **_kw):
        return copy.deepcopy(self.threads.get(ident, []))

    def green(self, lanes=None):
        return [self.card(i) for i in self.order if self.lanes[i] == GREEN_LIGHT]

    def decisions(self, green, *_a, **_kw):
        """Every epic in Green Light, as `auto_start.decide` answers when all
        five conditions hold."""
        return [(c["identifier"], auto_start.Decision(
            auto_start.START, 0, auto_start.NAMES[0], "all five held for it"))
            for c in green]

    # --- the writes ------------------------------------------------------ #
    def advance(self, ident, to_state, from_states, *a, **kw):
        self.writes.append(("advance", ident, to_state, from_states))
        if self.lanes.get(ident) in from_states.split(","):
            self.lanes[ident] = to_state

    def comment(self, ident, body, *a, **kw):
        self.writes.append(("comment", ident, body))
        self.threads.setdefault(ident, []).append({"body": body, "createdAt": _iso(0)})

    # --- what happened --------------------------------------------------- #
    def advanced(self) -> list[str]:
        return [w[1] for w in self.writes if w[0] == "advance"]

    def holds(self, ident: str) -> list[str]:
        return [w[2] for w in self.writes
                if w[0] == "comment" and w[1] == ident and w[2].startswith(HOLD_OPENER)]

    @contextlib.contextmanager
    def patched(self):
        with contextlib.ExitStack() as stack:
            enter = stack.enter_context
            enter(mock.patch.object(reconcile, "REPO_SLUG", epic_cap.START_OWNER_SLUG))
            enter(mock.patch.object(reconcile, "_read_epic_records",
                                    side_effect=self.read_epic_records))
            enter(mock.patch.object(reconcile, "_blocker_epic", side_effect=self.blocker_epic))
            enter(mock.patch.object(reconcile, "_blocker_card", side_effect=self.blocker_card))
            enter(mock.patch.object(reconcile, "card_state",
                                    side_effect=lambda i: self.lanes[i]))
            enter(mock.patch.object(reconcile, "active_cards", side_effect=self.green))
            enter(mock.patch.object(reconcile, "_shadow_decisions",
                                    side_effect=self.decisions))
            enter(mock.patch.object(epic_cap, "waiting_line", side_effect=self.waiting))
            enter(mock.patch.object(epic_cap, "fleet_state", side_effect=self.fleet_state))
            enter(mock.patch.object(auto_start_switch, "gate", return_value=None))
            enter(mock.patch.object(admission, "read", return_value=[]))
            enter(mock.patch.object(admission, "load", return_value={"cap": 50}))
            enter(mock.patch.object(linear_ops, "get_issue", side_effect=self.get_issue))
            # No epic here was started with no press (DRE-13771).
            enter(mock.patch.object(linear_ops, "comment_records", return_value=[]))
            enter(mock.patch.object(linear_ops, "comment_timeline",
                                    side_effect=self.comment_timeline))
            enter(mock.patch.object(linear_ops, "cmd_advance", side_effect=self.advance))
            enter(mock.patch.object(linear_ops, "cmd_comment", side_effect=self.comment))
            yield


@pytest.fixture(autouse=True)
def _fresh_pass():
    reconcile.reset_sweep_cards()
    reconcile._write_failures.clear()
    reconcile._read_failures.clear()
    yield
    reconcile.reset_sweep_cards()
    reconcile._write_failures.clear()
    reconcile._read_failures.clear()


def _run(world: World, path: str, capsys) -> str:
    """One pass of `path`'s start, a fresh pass of the sweep; its stdout."""
    reconcile.reset_sweep_cards()
    capsys.readouterr()
    with world.patched():
        if path == QUEUED_PATH:
            reconcile.start_queued_epics()
        else:
            reconcile._start_auto_epics()
    out, err = capsys.readouterr()
    return out + err


def _world(path: str, epics: dict, **kwargs) -> World:
    return World(epics, queued=(path == QUEUED_PATH), **kwargs)


# --------------------------------------------------------------------------- #
# AC1 — the queue's start skips a held epic and starts the next in line        #
# --------------------------------------------------------------------------- #

def test_the_queue_does_not_start_an_epic_blocked_by_a_queued_card_and_starts_the_next(
        capsys):
    world = World({"DRE-501": [("DRE-777", "Queued")], "DRE-502": []},
                  queued=True, free=1)
    out = _run(world, QUEUED_PATH, capsys)
    # No move for the held epic; the one slot goes to the next in line.
    assert world.advanced() == ["DRE-502"]
    assert world.lanes == {"DRE-501": GREEN_LIGHT, "DRE-502": IN_PROGRESS}
    assert "epic-start: DRE-501 waits on its blocker DRE-777 (Queued)" in out
    assert "epic-start: DRE-502 started" in out
    assert not reconcile._read_failures and not reconcile._write_failures


# --------------------------------------------------------------------------- #
# AC2 — the automatic start does not start a held epic, and names the blocker  #
# --------------------------------------------------------------------------- #

def test_the_automatic_start_does_not_start_an_epic_blocked_by_an_intake_card(capsys):
    world = World({"DRE-601": [("DRE-778", "Intake")]}, queued=False)
    with mock.patch.object(reconcile, "_auto_start_one",
                           wraps=reconcile._auto_start_one) as one:
        out = _run(world, AUTO_PATH, capsys)
    one.assert_not_called()
    assert world.advanced() == []
    assert world.lanes["DRE-601"] == GREEN_LIGHT
    line = [l for l in out.splitlines() if l.startswith(f"{auto_start.TAG} DRE-601")]
    assert line == [f"{auto_start.TAG} DRE-601 waits on its blocker DRE-778 (Intake) "
                    "— left waiting, not started"], out
    # Counted as left waiting, never as started.
    assert (f"{auto_start.TAG} live — 1 decided, 0 started, 0 queued, "
            "1 waiting on a blocker, 0 left for the CEO;") in out


def test_the_automatic_start_still_starts_the_next_epic_after_a_held_one(capsys):
    world = World({"DRE-601": [("DRE-778", "Intake")], "DRE-602": []}, queued=False)
    out = _run(world, AUTO_PATH, capsys)
    assert world.advanced() == ["DRE-602"]
    assert (f"{auto_start.TAG} live — 2 decided, 1 started, 0 queued, "
            "1 waiting on a blocker, 0 left for the CEO;") in out


# --------------------------------------------------------------------------- #
# AC3 — a blocker Done or Canceled starts the epic as today                    #
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize("state", ["Done", "Canceled"])
def test_a_closed_blocker_lets_the_epic_start(path, state, capsys):
    world = _world(path, {"DRE-701": [("DRE-779", state)]})
    _run(world, path, capsys)
    assert world.advanced() == ["DRE-701"]
    assert world.lanes["DRE-701"] == IN_PROGRESS
    assert world.holds("DRE-701") == []


# --------------------------------------------------------------------------- #
# AC4 — a blocker epic In Progress: built out starts it, not built out holds   #
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("path", PATHS)
def test_a_built_out_blocker_epic_lets_the_epic_start(path, capsys):
    world = _world(path, {"DRE-801": [("DRE-880", IN_PROGRESS)]},
                   blocker_epics={"DRE-880": _blocker_epic_record("DRE-880", built_out=True)})
    _run(world, path, capsys)
    assert world.advanced() == ["DRE-801"]
    assert world.holds("DRE-801") == []


@pytest.mark.parametrize("path", PATHS)
def test_a_blocker_epic_not_built_out_holds_the_epic(path, capsys):
    world = _world(path, {"DRE-801": [("DRE-880", IN_PROGRESS)]},
                   blocker_epics={"DRE-880": _blocker_epic_record("DRE-880", built_out=False)})
    out = _run(world, path, capsys)
    assert world.advanced() == []
    assert world.lanes["DRE-801"] == GREEN_LIGHT
    assert "DRE-801 waits on its blocker DRE-880 (In Progress)" in out
    assert len(world.holds("DRE-801")) == 1


@pytest.mark.parametrize("path", PATHS)
def test_a_released_blocker_beside_one_that_holds_is_not_named(path, capsys):
    """Review finding 1: the receipt and the start line name only the blockers
    the gate HELD — a built-out blocker epic beside them was released by the
    same gate and holds nothing, so naming it sends a reader to finished work."""
    world = _world(path, {"DRE-901": [("DRE-880", IN_PROGRESS), ("DRE-777", "Queued")]},
                   blocker_epics={"DRE-880": _blocker_epic_record("DRE-880", built_out=True)})
    out = _run(world, path, capsys)
    assert world.advanced() == []
    tag = "epic-start:" if path == QUEUED_PATH else auto_start.TAG
    (line,) = [l for l in out.splitlines() if l.startswith(f"{tag} DRE-901 waits")]
    assert "DRE-777 (Queued)" in line, line
    assert "DRE-880" not in line, line
    (receipt,) = world.holds("DRE-901")
    assert "DRE-777 (Queued)" in receipt
    assert "DRE-880" not in receipt


@pytest.mark.parametrize("path", PATHS)
def test_a_released_blocker_going_done_posts_no_second_receipt(path, capsys):
    """Review finding 1, its second consequence: the released blocker closing
    changes nothing about what holds the epic, so nothing new is said."""
    world = _world(path, {"DRE-901": [("DRE-880", IN_PROGRESS), ("DRE-777", "Queued")]},
                   blocker_epics={"DRE-880": _blocker_epic_record("DRE-880", built_out=True)})
    _run(world, path, capsys)
    world.relations["DRE-901"] = [("DRE-880", "Done"), ("DRE-777", "Queued")]
    _run(world, path, capsys)
    assert len(world.holds("DRE-901")) == 1
    assert world.advanced() == []


# --------------------------------------------------------------------------- #
# AC5 — a relations read that fails starts nothing and is a read failure       #
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("path", PATHS)
def test_an_unreadable_relation_read_starts_nothing_and_is_a_read_failure(path, capsys):
    world = _world(path, {"DRE-901": []}, unreadable={"DRE-901"})
    out = _run(world, path, capsys)
    assert world.record_reads == ["DRE-901"]
    assert world.advanced() == []
    assert world.writes == []
    assert world.lanes["DRE-901"] == GREEN_LIGHT
    assert len(reconcile._read_failures) == 1, reconcile._read_failures
    assert "DRE-901" in reconcile._read_failures[0]
    assert "HTTP 503" in reconcile._read_failures[0]
    assert "DRE-901's blockedBy relations could not be read" in out


# --------------------------------------------------------------------------- #
# AC6 — one receipt on the first hold, none on the next pass                   #
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("path", PATHS)
def test_the_first_hold_posts_one_epic_waits_receipt_and_the_next_pass_none(path, capsys):
    world = _world(path, {"DRE-111": [("DRE-222", "Queued"), ("DRE-333", "Intake")]})
    _run(world, path, capsys)
    (receipt,) = world.holds("DRE-111")
    assert pipeline_act.read_trailer(receipt)["act"] == HOLD_ACT
    assert "DRE-222 (Queued)" in receipt and "DRE-333 (Intake)" in receipt
    # The sweep's own hold reads as a standing hold naming the same blockers.
    record = reconcile.epic_records(["DRE-111"]).get("DRE-111") or world.record("DRE-111")
    with world.patched():
        assert reconcile._standing_hold("DRE-111", record) == {"DRE-222", "DRE-333"}

    _run(world, path, capsys)
    assert len(world.holds("DRE-111")) == 1
    assert world.advanced() == []
    assert not reconcile._write_failures and not reconcile._read_failures


@pytest.mark.parametrize("path", PATHS)
def test_a_new_blocker_is_said_again(path, capsys):
    world = _world(path, {"DRE-111": [("DRE-222", "Queued")]})
    _run(world, path, capsys)
    world.relations["DRE-111"].append(("DRE-444", "Intake"))
    _run(world, path, capsys)
    first, second = world.holds("DRE-111")
    assert "DRE-444" not in first and "DRE-444 (Intake)" in second


def test_the_receipt_is_a_declared_act_the_sweep_composes():
    """No new act: the receipt is `epic-waits-on-blocker`, composed with the
    act's trailer, and its tag is the registry's."""
    (row,) = [a for a in pipeline_act.load()["acts"] if a["name"] == HOLD_ACT]
    assert row["tag"] in HOLD_OPENER


# --------------------------------------------------------------------------- #
# AC7 — an epic with no blockedBy relation starts with the same writes         #
# --------------------------------------------------------------------------- #

def test_the_queue_starts_an_unblocked_epic_with_todays_writes(capsys):
    world = World({"DRE-121": []}, queued=True, free=1)
    _run(world, QUEUED_PATH, capsys)
    assert world.writes == [
        ("advance", "DRE-121", IN_PROGRESS, GREEN_LIGHT),
        ("comment", "DRE-121", pipeline_act.receipt(
            epic_cap.STARTED_ACT, epic_cap.started_receipt(1, CAP, CAP))),
    ]


def test_the_automatic_start_starts_an_unblocked_epic_with_todays_writes(capsys):
    world = World({"DRE-131": []}, queued=False, free=1)
    _run(world, AUTO_PATH, capsys)
    assert world.writes == [
        ("advance", "DRE-131", IN_PROGRESS, GREEN_LIGHT),
        ("comment", "DRE-131", pipeline_act.receipt(
            epic_cap.STARTED_ACT,
            epic_cap.auto_started_receipt("all five held for it", CAP, CAP))),
    ]


# --------------------------------------------------------------------------- #
# the one helper both paths ask                                                #
# --------------------------------------------------------------------------- #

def test_both_paths_ask_the_one_helper_which_asks_the_epic_gate():
    import inspect
    helper = inspect.getsource(reconcile.epic_start_blockers)
    assert "epic_blockers_unmet(ident, release_at_build_done=True)" in helper
    for fn in (reconcile.start_queued_epics, reconcile._start_auto_epics):
        assert "epic_start_blockers(ident)" in inspect.getsource(fn), fn.__name__
