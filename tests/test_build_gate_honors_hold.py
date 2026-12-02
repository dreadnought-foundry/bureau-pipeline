"""A build run never moves a card held for the dead-run cap back to In Progress (DRE-9340).

THE INCIDENT (2026-11-30): DRE-9331 was built 110 times in two hours while it
wore `needs-human` and a `🔒 hold: reason=dead-run-cap` stamp. Each build run
moved its own card: agent-task.yml's `Card → In Progress` step is gated only on
the card-validation gate and on this guard (`dedupe_dispatch.cmd_gate`), and the
guard refused only a shipped lane, an open or merged PR, or a live run. It
never read the hold. The move fired the relay's build trigger again, the next
dispatch waited in the per-card concurrency group until the run ahead of it
died and parked the card, then started and moved it again.

THE FIX UNDER TEST: the guard reads the hold, as the card stood after this
run's gate began (`_hold_facts(identifier, since)`), and refuses when
`hold.respects(labels, bodies, "build")` — the reader `build`, named on exactly
the registry rows that carry `dead-run-cap` or `turn-cap-park`. Never from the
snapshot and never from `_live_card`: a twin dispatch is CREATED before the
park it waits behind, so both of those can be a copy from before the park.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")
os.environ.setdefault("GH_TOKEN", "x")

import agent_task_snapshot  # noqa: E402
import dead_run  # noqa: E402
import dedupe_dispatch  # noqa: E402
import hold  # noqa: E402
import linear_ops  # noqa: E402

CARD = "DRE-9331"
SHA = "a" * 40
DEAD_STAMP = "🔒 hold: reason=dead-run-cap at=none lifts=unpark-marker by=dead_run.py"
TURN_STAMP = "🔒 hold: reason=turn-cap-park at=none lifts=unpark-marker by=dead_run.py"
REVIEW_STAMP = f"🔒 hold: reason=review-cap-spent at={SHA} lifts=new-head by=reconcile.py"
UNREGISTERED_STAMP = "🔒 hold: reason=not-a-registered-reason at=none lifts=manual by=reconcile.py"
PARK_RECEIPT = ("🚨 held-for-human (dead-run-requeue cap reached) — the card is parked "
                "in Queued for a person.")


def _never(run_id):
    raise AssertionError(f"run_status must not be consulted (asked about {run_id})")


def _decide(labels, bodies, *, prs=(), lane="Queued"):
    return dedupe_dispatch.decide(
        CARD, "46534117471", [], _never, list(prs), card_lane=lane,
        labels=labels, hold_bodies=bodies,
    )


# --------------------------------------------------------------------------- #
# the registry: `build` reads exactly the build-death holds                    #
# --------------------------------------------------------------------------- #


def test_build_is_the_last_reader():
    assert hold.READERS[-1] == "build"
    assert list(hold.load()["readers"])[-1] == "build"


def test_exactly_the_build_death_rows_name_build():
    for row in hold.load()["sites"]:
        reasons = {e["reason"] for e in row["reasons"]}
        wants = bool(reasons & {"dead-run-cap", "turn-cap-park"})
        assert ("build" in row["readers"]) is wants, row


# --------------------------------------------------------------------------- #
# decide — the hold rule                                                       #
# --------------------------------------------------------------------------- #


def test_a_card_held_for_the_dead_run_cap_is_refused():
    """The 11-30 card: Queued, no PR, no live run, `needs-human` and the stamp."""
    d = _decide(["needs-human"], ["older talk", PARK_RECEIPT, DEAD_STAMP])
    assert d.skip is True
    assert "held (reason=dead-run-cap)" in d.reason
    # Posted verbatim to the card's thread: em-dashes, never semicolons
    # (standards/comms.md).
    assert ";" not in d.reason


def test_a_card_held_for_the_turn_cap_is_refused():
    d = _decide(["needs-human"], [TURN_STAMP])
    assert d.skip is True
    assert "held (reason=turn-cap-park)" in d.reason


def test_the_hold_is_decided_before_every_other_condition():
    """`before any other condition`: a held card is refused as held even
    with an open PR the PR half would have named, and the run status is never
    asked. The PR list is still fetched — `cmd_gate` hands it to `decide` as
    an argument — so the hold spares GitHub the run-status read alone."""
    d = _decide(["needs-human"], [DEAD_STAMP],
                prs=[{"number": 7, "headRefName": f"agent/{CARD}-x", "state": "OPEN"}])
    assert d.skip is True
    assert "held (reason=dead-run-cap)" in d.reason


def test_the_same_card_after_an_unpark_builds():
    """The operator's unpark clears the label and posts the reset marker,
    which retires every older stamp."""
    d = _decide([], [DEAD_STAMP, dead_run.reset_comment()])
    assert d.skip is False


def test_the_unpark_marker_alone_lifts_the_stamp():
    """Even with the label still on, a stamp older than the reset marker is
    spent: what is left is a `manual` hold, refused for its own reason."""
    d = _decide(["needs-human"], [DEAD_STAMP, dead_run.reset_comment()])
    assert d.skip is True
    assert "held (reason=manual)" in d.reason


def test_a_hold_whose_rows_do_not_name_build_still_builds():
    d = _decide(["needs-human"], [REVIEW_STAMP])
    assert d.skip is False
    assert "held" not in d.reason


def test_a_persons_hold_is_refused_as_manual():
    """Fail closed, as intended: a `needs-human` with no live stamp is a
    person's hold, and a build run may not decide it is over."""
    d = _decide(["needs-human"], ["a person's note"])
    assert d.skip is True
    assert "held (reason=manual)" in d.reason


def test_an_unregistered_reason_is_refused_by_name():
    d = _decide(["needs-human"], [UNREGISTERED_STAMP])
    assert d.skip is True
    assert "held (reason=not-a-registered-reason)" in d.reason


def test_a_held_skip_is_not_called_a_duplicate():
    d = _decide(["needs-human"], [DEAD_STAMP])
    assert "duplicate" not in d.reason.lower()


def test_an_unread_hold_decides_as_before():
    """`labels=None` is the fail-open answer: no hold rule at all."""
    d = dedupe_dispatch.decide(CARD, "1", [], _never, [], card_lane="Queued",
                               labels=None, hold_bodies=None)
    assert d.skip is False


# --------------------------------------------------------------------------- #
# _hold_facts — read as of after this run's gate began                         #
# --------------------------------------------------------------------------- #

T0 = datetime(2026, 11, 30, 23, 10, 0, tzinfo=timezone.utc)
CREATED = T0                                # the twin is created ...
PARKED = T0 + timedelta(seconds=30)         # ... the run ahead parks the card ...
GATE = T0 + timedelta(seconds=60)           # ... and the twin's gate begins.


def _node(labels, bodies, lane="Queued"):
    """A card node as Linear (and the door) shape it: comments newest-first."""
    return {
        "identifier": CARD,
        "state": {"name": lane},
        "labels": {"nodes": [{"name": n} for n in labels]},
        "comments": {"pageInfo": {"hasNextPage": False},
                     "nodes": [{"body": b} for b in reversed(bodies)]},
    }


class _Linear:
    """The card on two clocks: as it stood before the park, and after.

    `door_as_of` is when the door's copy was taken; it answers only a
    `seen_after` at or before that instant (`card_via_door`'s floor), and
    then with the card as it stood at `door_as_of`."""

    def __init__(self, monkeypatch, *, door_on=True, door_as_of=CREATED + timedelta(seconds=5)):
        self.before = (["agent:engineer"], ["🧠 model-attempt: run 1"])
        self.after = (["agent:engineer", "needs-human"],
                      ["🧠 model-attempt: run 1", PARK_RECEIPT, DEAD_STAMP])
        self.door_as_of = door_as_of
        self.door_calls = []
        self.issue_calls = []
        self.body_calls = []
        monkeypatch.setattr(dedupe_dispatch, "_door_opted_in", lambda: door_on)
        monkeypatch.setattr(linear_ops, "card_via_door", self.card_via_door)
        monkeypatch.setattr(linear_ops, "get_issue", self.get_issue)
        monkeypatch.setattr(linear_ops, "comment_bodies", self.comment_bodies)

    def _at(self, when):
        return self.after if when is None or when >= PARKED else self.before

    def card_via_door(self, identifier, *, comments=50, relations=False,
                      seen_after=None, floor=True):
        self.door_calls.append({"identifier": identifier, "comments": comments,
                                "seen_after": seen_after})
        if self.door_as_of is None:
            return None
        if seen_after is not None and self.door_as_of < seen_after:
            return None
        return _node(*self._at(self.door_as_of)), object()

    def get_issue(self, identifier, *, fresh=False):
        self.issue_calls.append({"identifier": identifier, "fresh": fresh})
        labels, bodies = self._at(None)
        return _node(labels, bodies)

    def comment_bodies(self, identifier, **_kw):
        self.body_calls.append(identifier)
        return list(self._at(None)[1])


def test_the_door_is_asked_as_of_the_gate_and_answers(monkeypatch):
    """A door that has seen the gate's start has seen the park."""
    lin = _Linear(monkeypatch, door_as_of=GATE + timedelta(seconds=1))
    labels, bodies, lane = dedupe_dispatch._hold_facts(CARD, GATE)
    assert lin.door_calls == [{"identifier": CARD, "comments": 50, "seen_after": GATE}]
    assert lin.issue_calls == [] and lin.body_calls == []
    assert "needs-human" in labels
    assert bodies[-1] == DEAD_STAMP
    # The door path hands back no lane: the gate reads its own (`_live_card`).
    assert lane is None


def test_a_door_older_than_the_gate_falls_back_to_the_live_reads(monkeypatch):
    lin = _Linear(monkeypatch, door_as_of=CREATED + timedelta(seconds=5))
    labels, bodies, lane = dedupe_dispatch._hold_facts(CARD, GATE)
    assert [c["seen_after"] for c in lin.door_calls] == [GATE]
    assert lin.issue_calls == [{"identifier": CARD, "fresh": True}]
    assert lin.body_calls == [CARD]
    assert "needs-human" in labels and bodies[-1] == DEAD_STAMP
    assert lane == "Queued"


def test_no_door_answer_falls_back_to_the_live_reads(monkeypatch):
    lin = _Linear(monkeypatch, door_as_of=None)
    labels, _, lane = dedupe_dispatch._hold_facts(CARD, GATE)
    assert len(lin.door_calls) == 1
    assert lin.issue_calls == [{"identifier": CARD, "fresh": True}]
    assert lin.body_calls == [CARD]
    assert "needs-human" in labels
    assert lane == "Queued"


def test_the_door_off_is_never_asked(monkeypatch):
    lin = _Linear(monkeypatch, door_on=False)
    labels, bodies, lane = dedupe_dispatch._hold_facts(CARD, GATE)
    assert lin.door_calls == []
    assert lin.issue_calls == [{"identifier": CARD, "fresh": True}]
    assert lin.body_calls == [CARD]
    assert "needs-human" in labels and bodies[-1] == DEAD_STAMP
    assert lane == "Queued"


# --------------------------------------------------------------------------- #
# cmd_gate — the hold read is the gate's own, never the snapshot's             #
# --------------------------------------------------------------------------- #


def _snapshot(tmp_path, monkeypatch, labels, bodies):
    path = tmp_path / "snap.json"
    path.write_text(json.dumps({
        "schema": agent_task_snapshot.SCHEMA,
        "identifier": CARD,
        "source": "door",
        "issue": {"identifier": CARD, "state": {"name": "Queued"},
                  "labels": {"nodes": [{"name": n} for n in labels]}},
        "comments": [{"body": b} for b in bodies],
    }))
    monkeypatch.setenv(agent_task_snapshot.ENV, str(path))
    return path


@pytest.fixture()
def gate_env(tmp_path, monkeypatch):
    out = tmp_path / "github_output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    monkeypatch.setenv("GITHUB_RUN_ID", "46534117471")
    monkeypatch.setenv("GITHUB_REPOSITORY", "dreadnought-foundry/bureau-pipeline")
    monkeypatch.delenv("GITHUB_RUN_ATTEMPT", raising=False)
    monkeypatch.setattr(dedupe_dispatch, "_DISPATCHED_AT", {}, raising=False)
    monkeypatch.setattr(dedupe_dispatch, "_run_meta",
                        lambda _r: {"created_at": CREATED.isoformat()})
    monkeypatch.setattr(dedupe_dispatch, "_card_prs", lambda _i: [])
    monkeypatch.setattr(dedupe_dispatch, "_run_status", lambda _r: "completed")
    monkeypatch.setattr(dedupe_dispatch, "_now", lambda: GATE)
    posted = []
    monkeypatch.setattr(linear_ops, "cmd_comment", lambda ident, body: posted.append(body))
    return out, posted


def test_the_gate_reads_the_hold_after_the_park_not_the_snapshot(gate_env, tmp_path,
                                                                 monkeypatch):
    """The snapshot and a door answer taken after the dispatch's creation but
    before the park both show the card unheld; the card as it stood when the
    gate began wears the hold. The gate skips on the hold."""
    out, posted = gate_env
    lin = _Linear(monkeypatch, door_as_of=CREATED + timedelta(seconds=5))
    _snapshot(tmp_path, monkeypatch, *lin.before)

    def no_snapshot_labels(_snap):
        raise AssertionError("the hold check must not read the snapshot's labels")

    monkeypatch.setattr(agent_task_snapshot, "label_names", no_snapshot_labels)
    dedupe_dispatch.cmd_gate(CARD)
    text = out.read_text()
    assert "skip=true" in text
    assert "held (reason=dead-run-cap)" in text
    # The hold read asked the door as of the gate, never the dispatch.
    hold_asks = [c for c in lin.door_calls if c["comments"] == 50]
    assert hold_asks and all(c["seen_after"] == GATE for c in hold_asks)
    assert {"identifier": CARD, "fresh": True} in lin.issue_calls
    assert CARD in lin.body_calls


def test_the_held_receipt_opens_dispatch_skipped(gate_env, tmp_path, monkeypatch):
    out, posted = gate_env
    _Linear(monkeypatch, door_on=False)
    dedupe_dispatch.cmd_gate(CARD)
    assert len(posted) == 1
    body = posted[0]
    assert body.startswith("🤖 Dispatch skipped: ")
    assert "held (reason=dead-run-cap)" in body
    assert "Duplicate dispatch skipped" not in body
    assert "This run created no branch or PR." in body


def test_an_unreadable_hold_proceeds_and_says_so(gate_env, tmp_path, monkeypatch, capsys):
    out, posted = gate_env
    _Linear(monkeypatch, door_on=False)

    def boom(_identifier, _since):
        raise RuntimeError("linear 500")

    monkeypatch.setattr(dedupe_dispatch, "_hold_facts", boom)
    dedupe_dispatch.cmd_gate(CARD)
    assert "skip=false" in out.read_text()
    assert posted == []
    err = capsys.readouterr().err
    assert "hold read failed" in err and "fail-open" in err


def test_the_gate_takes_its_clock_first(gate_env, monkeypatch):
    """`since` is the instant the gate began, read before any card read."""
    order = []
    monkeypatch.setattr(dedupe_dispatch, "_now", lambda: order.append("clock") or GATE)

    def facts(identifier, since):
        order.append(("hold", since))
        return [], [], None

    monkeypatch.setattr(dedupe_dispatch, "_hold_facts", facts)
    monkeypatch.setattr(linear_ops, "comment_bodies",
                        lambda *_a, **_k: order.append("comments") or [])
    monkeypatch.setattr(dedupe_dispatch, "_current_lane",
                        lambda _i: order.append("lane") or "Queued")
    monkeypatch.delenv(agent_task_snapshot.ENV, raising=False)
    dedupe_dispatch.cmd_gate(CARD)
    assert order[0] == "clock"
    assert ("hold", GATE) in order


def test_the_live_hold_read_is_the_gates_only_card_read(gate_env, monkeypatch):
    """No snapshot and the door off: the hold read's card and thread are the
    guard's lane and comments too — one card read and one thread read, never
    the same pair asked again a few lines later."""
    out, _ = gate_env
    lin = _Linear(monkeypatch, door_on=False)
    lin.after = (["agent:engineer"], ["🧠 model-attempt: run 1"])
    monkeypatch.delenv(agent_task_snapshot.ENV, raising=False)
    dedupe_dispatch.cmd_gate(CARD)
    assert "skip=false" in out.read_text()
    assert lin.issue_calls == [{"identifier": CARD, "fresh": True}]
    assert lin.body_calls == [CARD]


def test_the_hold_reads_lane_decides_a_shipped_card(gate_env, monkeypatch):
    """The lane taken off the hold read is the one `decide` judges."""
    out, posted = gate_env
    lin = _Linear(monkeypatch, door_on=False)
    lin.after = (["agent:engineer"], ["🧠 model-attempt: run 1"])
    monkeypatch.setattr(linear_ops, "get_issue",
                        lambda _i, *, fresh=False: _node(*lin.after, lane="Done"))
    monkeypatch.delenv(agent_task_snapshot.ENV, raising=False)
    dedupe_dispatch.cmd_gate(CARD)
    text = out.read_text()
    assert "skip=true" in text and "is in Done" in text


def test_a_door_answered_hold_still_reads_the_gates_own_lane(gate_env, monkeypatch):
    """The door path hands back no lane, so the lane is `_live_card`'s, as
    before DRE-9340."""
    out, _ = gate_env
    lin = _Linear(monkeypatch, door_as_of=GATE + timedelta(seconds=1))
    lin.after = (["agent:engineer"], ["🧠 model-attempt: run 1"])
    lanes = []
    monkeypatch.setattr(dedupe_dispatch, "_current_lane",
                        lambda _i: lanes.append(_i) or "Queued")
    monkeypatch.delenv(agent_task_snapshot.ENV, raising=False)
    dedupe_dispatch.cmd_gate(CARD)
    assert "skip=false" in out.read_text()
    assert lanes == [CARD]
    assert lin.body_calls == [CARD]


def test_an_unreadable_hold_reads_the_lane_and_thread_itself(gate_env, monkeypatch):
    out, _ = gate_env
    _Linear(monkeypatch, door_on=False)
    asked = []

    def boom(_identifier, _since):
        raise RuntimeError("linear 500")

    monkeypatch.setattr(dedupe_dispatch, "_hold_facts", boom)
    monkeypatch.setattr(dedupe_dispatch, "_current_lane",
                        lambda _i: asked.append("lane") or "Queued")
    monkeypatch.setattr(linear_ops, "comment_bodies",
                        lambda *_a, **_k: asked.append("thread") or [])
    monkeypatch.delenv(agent_task_snapshot.ENV, raising=False)
    dedupe_dispatch.cmd_gate(CARD)
    assert "skip=false" in out.read_text()
    assert asked == ["thread", "lane"]


# --------------------------------------------------------------------------- #
# the DRE-9331 loop, as a scenario                                             #
# --------------------------------------------------------------------------- #


class _Board:
    """One card, three dispatches, the 11-30 timeline.

    Run 1 is created at t=0 and starts at once. Run 2 is created at t=20,
    while run 1 is alive; run 1 dies and parks the card at t=60; run 2 starts
    at t=65. Run 3 is created at t=80, while run 2 is alive. Each later run's
    snapshot and its door copy are as of its creation — before the park — and
    each later run's gate begins after the park."""

    def __init__(self):
        self.parked_at = None

    def card_at(self, when):
        if self.parked_at is not None and when >= self.parked_at:
            return (["agent:engineer", "needs-human"],
                    ["🧠 model-attempt: run 1", PARK_RECEIPT, DEAD_STAMP])
        return (["agent:engineer"], ["🧠 model-attempt: run 1"])


def _run_gate(board, monkeypatch, tmp_path, *, run_id, created, starts, door_as_of,
              snapshot_as_of):
    out = tmp_path / f"out-{run_id}"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    monkeypatch.setenv("GITHUB_RUN_ID", run_id)
    monkeypatch.setattr(dedupe_dispatch, "_DISPATCHED_AT", {}, raising=False)
    monkeypatch.setattr(dedupe_dispatch, "_run_meta",
                        lambda _r: {"created_at": created.isoformat()})
    monkeypatch.setattr(dedupe_dispatch, "_now", lambda: starts)
    monkeypatch.setattr(dedupe_dispatch, "_door_opted_in", lambda: True)

    def card_via_door(identifier, *, comments=50, relations=False, seen_after=None,
                      floor=True):
        if seen_after is not None and door_as_of < seen_after:
            return None
        return _node(*board.card_at(door_as_of)), object()

    monkeypatch.setattr(linear_ops, "card_via_door", card_via_door)
    monkeypatch.setattr(linear_ops, "get_issue",
                        lambda _i, fresh=False: _node(*board.card_at(starts)))
    monkeypatch.setattr(linear_ops, "comment_bodies",
                        lambda _i, **_k: list(board.card_at(starts)[1]))
    snap_labels, snap_bodies = board.card_at(snapshot_as_of)
    path = tmp_path / f"snap-{run_id}.json"
    path.write_text(json.dumps({
        "schema": agent_task_snapshot.SCHEMA, "identifier": CARD, "source": "door",
        "issue": {"identifier": CARD, "state": {"name": "Queued"},
                  "labels": {"nodes": [{"name": n} for n in snap_labels]}},
        "comments": [{"body": b} for b in snap_bodies],
    }))
    monkeypatch.setenv(agent_task_snapshot.ENV, str(path))
    dedupe_dispatch.cmd_gate(CARD)
    lines = dict(line.split("=", 1) for line in out.read_text().splitlines() if "=" in line)
    return lines["skip"] == "true", lines["reason"]


def test_the_dre_9331_loop_moves_the_card_once(monkeypatch, tmp_path):
    monkeypatch.setenv("GITHUB_REPOSITORY", "dreadnought-foundry/bureau-pipeline")
    monkeypatch.delenv("GITHUB_RUN_ATTEMPT", raising=False)
    monkeypatch.setattr(dedupe_dispatch, "_card_prs", lambda _i: [])
    monkeypatch.setattr(dedupe_dispatch, "_run_status", lambda _r: "completed")
    monkeypatch.setattr(linear_ops, "cmd_comment", lambda *_a: None)
    board = _Board()
    s = lambda n: T0 + timedelta(seconds=n)  # noqa: E731

    moved = []
    # Run 1: created at t=0 and started at t=1; the card is not held. It
    # reaches `Card → In Progress`'s condition.
    skip1, _ = _run_gate(board, monkeypatch, tmp_path, run_id="1",
                         created=s(0), starts=s(1), door_as_of=s(2), snapshot_as_of=s(1))
    if not skip1:
        moved.append("1")
    # Run 2 is created at t=20, while run 1 is alive. Run 1 dies and parks at
    # t=60; run 2's gate begins at t=65 — the first twin after the park — with
    # its snapshot and the door's copy both from before the park (t=21).
    board.parked_at = s(60)
    skip2, reason2 = _run_gate(board, monkeypatch, tmp_path, run_id="2",
                               created=s(20), starts=s(65), door_as_of=s(21),
                               snapshot_as_of=s(21))
    if not skip2:
        moved.append("2")
    # Run 3 is created at t=80, while run 2 is alive; its gate begins at
    # t=130. Its snapshot and the door's copy lag the park (t=45, inside the
    # snapshot's sixty-second door age).
    skip3, reason3 = _run_gate(board, monkeypatch, tmp_path, run_id="3",
                               created=s(80), starts=s(130), door_as_of=s(45),
                               snapshot_as_of=s(45))
    if not skip3:
        moved.append("3")
    assert moved == ["1"]
    assert skip2 and skip3
    assert "held (reason=dead-run-cap)" in reason2
    assert "held (reason=dead-run-cap)" in reason3
