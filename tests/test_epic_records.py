"""RED-first: ONE read per pass for every active epic (DRE-3642).

THE MEASUREMENT. Read-only on 2026-09-12, on this repo's board: the sweep
bought one children read per active epic inside `close_finished_epics` (9), and
one relations read per epic with Backlog children inside the epic-level gate
(9, via `_fetch_epic_relations`). Both scale with the number of active epics,
and that number is what grew — ~20 per pass when DRE-3236 measured it, 65 here
and 92 on agent-bureau by 2026-09-12. The board read already carries every
epic; what it does not carry is the epic's children states, its relations and
its history, so each consumer bought its own read per epic.

WHAT IS UNDER TEST — `reconcile.epic_records(identifiers)`:
  * ONE batched read of the named epics' own fields, whatever the count, and
    one of their lane moves, carrying the union of what every per-epic reader
    needs; cached for the pass and dropped by `reset_sweep_cards()`. Since
    DRE-9554 these are the read door's `cards` and `lane_history` reads, and
    each epic's children are the door's `children` read, one per epic: this
    suite runs off the door, so each is its Linear copy, faked below.
  * `_close_epic_if_finished` reads its children states off the record, and
    `_fetch_epic_relations` reads `identifier`, `description` and
    `inverseRelations` off it — so the close and the gate together cost ONE
    read for the whole board, not two per epic.
  * The per-epic isolation DRE-3148 and DRE-1772 built is UNCHANGED: an epic
    missing from the record — unreadable, or an identifier Linear did not
    answer — is skipped by the close and fail-safe blocked by the gate, both
    out loud, exactly as an unreadable read is today.
  * A batched read that RAISES falls back to the per-epic reads, once, and the
    sweep still completes. The one exception is a spent Linear quota: fanning
    a rate-limited batch out into nine per-epic retries cannot succeed and
    deepens the exhaustion (DRE-1921), so that one is not retried at all.

Run: cd bureau-pipeline && python3 -m pytest tests/test_epic_records.py -v
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/agent-bureau")
os.environ.setdefault("REPO_SLUG", "agent-bureau")
os.environ.setdefault("GH_TOKEN", "x")

import contextlib  # noqa: E402

import bureau_read_fakes  # noqa: E402
import door_reads  # noqa: E402
import linear_ops  # noqa: E402
import reconcile  # noqa: E402
from epic_record_fakes import DOOR_ENVS, epic_records_off_the_door  # noqa: E402

AT = "2026-09-12T08:00:00.000Z"

#: Nine active epics — the count the 2026-09-12 measurement found, so the
#: assertions below are about the number that was actually being paid.
NINE = [f"DRE-{700 + n}" for n in range(9)]


def _record(
    identifier: str,
    *,
    children: tuple[str, ...] = (),
    description: str = "",
    blocked_by: tuple[tuple[str, str], ...] = (),
    state: str = "In Progress",
) -> dict:
    """One epic record in the contract's exact shape."""
    return {
        "identifier": identifier,
        "description": description,
        "state": {"name": state},
        "children": {"nodes": [
            {"identifier": f"{identifier}-kid-{n}", "createdAt": AT,
             "state": {"name": s}}
            for n, s in enumerate(children)
        ]},
        "history": {"nodes": [{"createdAt": AT, "toState": {"name": "In Progress"}}]},
        "inverseRelations": {"nodes": [
            {"type": "blocks", "issue": {"identifier": i, "state": {"name": s}}}
            for i, s in blocked_by
        ]},
    }


class FakeLinear:
    """The read door's three Linear copies the epic record reads off the door
    (DRE-9554), answered from `records`, and nothing else: Linear's own
    transport fails the test.

    `batch_error` fails the batched cards read the way Linear hiccupping
    does; `per_epic_error` maps an identifier to the error its read ALONE
    raises — `_read_one_epic_record`'s, or the blocker epic's — the way
    DRE-3148's timeout did.
    """

    def __init__(self, records, *, batch_error=None, per_epic_error=None):
        self.records = {r["identifier"]: r for r in records}
        self.batch_error = batch_error
        self.per_epic_error = dict(per_epic_error or {})
        #: Every copy read, `(kind, ids)`: `batch` and `alone` are cards
        #: reads, `history` the lane moves, `children` one epic's children.
        self.queries: list[tuple[str, tuple]] = []
        #: The `comments` window each cards copy read was asked for (DRE-9704).
        self.windows: list = []
        self._alone = False

    @property
    def requests(self) -> int:
        return len(self.queries)

    def _count(self, kind) -> int:
        return sum(1 for k, _ in self.queries if k == kind)

    @property
    def batched(self) -> int:
        return self._count("batch")

    @property
    def per_epic(self) -> int:
        return self._count("alone")

    @property
    def histories(self) -> int:
        return self._count("history")

    @property
    def children(self) -> int:
        return self._count("children")

    def linear_cards(self, ids, *, comments=50, relations=False, lops=None):
        kind = "alone" if self._alone else "batch"
        self.queries.append((kind, tuple(ids)))
        self.windows.append(comments)
        if kind == "batch" and self.batch_error is not None:
            raise self.batch_error
        for ident in ids:
            if kind == "alone" and ident in self.per_epic_error:
                raise self.per_epic_error[ident]
        return [{k: v for k, v in self.records[i].items() if k not in ("children", "history")}
                for i in ids if i in self.records]

    def linear_lane_history(self, ids, *, first=50, lops=None):
        self.queries.append(("history", tuple(ids)))
        return [{"identifier": i, "history": {
            "pageInfo": {"hasNextPage": False, "endCursor": None},
            "nodes": [dict(m, fromState=None) for m in self.records[i]["history"]["nodes"]]}}
            for i in ids]

    def linear_children(self, identifier, *, comments=0, relations=False,
                        include_archived=False, lops=None):
        self.queries.append(("children", (identifier,)))
        return [dict(c, title=c["identifier"], labels={"nodes": []},
                     children={"nodes": []})
                for c in self.records[identifier]["children"]["nodes"]]

    def _alone_in(self, read):
        def wrapped(*args, **kwargs):
            self._alone = True
            try:
                return read(*args, **kwargs)
            finally:
                self._alone = False
        return wrapped

    @contextlib.contextmanager
    def patched(self):
        """The three copies, and the two readers that read an epic alone."""
        def no_linear(query, variables=None, **_kw):
            raise AssertionError(f"Linear was asked directly: {query[:80]}")

        with patch.object(door_reads, "linear_cards", self.linear_cards), \
                patch.object(door_reads, "linear_lane_history", self.linear_lane_history), \
                patch.object(door_reads, "linear_children", self.linear_children), \
                patch.object(reconcile, "_read_one_epic_record",
                             self._alone_in(reconcile._read_one_epic_record)), \
                patch.object(reconcile, "_blocker_epic",
                             self._alone_in(reconcile._blocker_epic)), \
                patch.object(linear_ops, "gql", side_effect=no_linear):
            yield self


@pytest.fixture(autouse=True)
def _fresh_pass(monkeypatch):
    """The record is a PASS cache: in production one process is one sweep, in a
    test session one process is hundreds. (`tests/conftest.py` resets it around
    every test too; this says so where the reader is.) And the door is off
    unless a test turns it on: a runner that carries `BUREAU_READ=on` and a
    real console's address must not reach that console from here."""
    for name in DOOR_ENVS:
        monkeypatch.delenv(name, raising=False)
    reconcile.reset_sweep_cards()
    yield
    reconcile.reset_sweep_cards()


# --------------------------------------------------------------------------
# 1: one read, for every epic the pass asks about
# --------------------------------------------------------------------------
def test_nine_epics_cost_one_paged_read():
    """The whole point: the count of batched reads does not follow the count
    of epics. Nine epics are two cards pages at `EPIC_RECORD_PAGE` and one
    lane-history read; only the children are one read per epic, the door's
    own (DRE-9554)."""
    fake = FakeLinear([_record(i) for i in NINE])
    with fake.patched():
        records = reconcile.epic_records(NINE)
    assert sorted(records) == sorted(NINE)
    assert fake.batched == 2, fake.queries
    assert [len(ids) for kind, ids in fake.queries if kind == "batch"] == [
        reconcile.EPIC_RECORD_PAGE, len(NINE) - reconcile.EPIC_RECORD_PAGE]
    assert fake.histories == 1 and fake.children == len(NINE)
    assert fake.per_epic == 0


def test_the_record_carries_exactly_the_contracted_fields():
    """The contract the growth sibling reads. Exactly these keys — a reader
    that needs a field nobody selected reads `None` and decides on it."""
    fake = FakeLinear([_record("DRE-700", children=("Done",))])
    with fake.patched():
        record = reconcile.epic_records(["DRE-700"])["DRE-700"]
    assert set(record) == {
        "id", "identifier", "description", "state", "children", "history",
        "inverseRelations", "comments",
    }
    assert record["children"] == {"nodes": [
        {"identifier": "DRE-700-kid-0", "createdAt": AT, "state": {"name": "Done"}}]}
    assert record["history"] == {"nodes": [
        {"createdAt": AT, "toState": {"name": "In Progress"}}]}
    selection = " ".join(reconcile.EPIC_RECORD_GQL.split())
    for field in (
        "identifier", "description", "state { name }",
        "children(first: 250) { nodes { identifier createdAt state { name } } }",
        "history(first: 50) { nodes { createdAt toState { name } } }",
        "inverseRelations(first: 20)",
    ):
        assert field in selection, selection


def test_the_page_is_small_enough_for_a_selection_this_heavy():
    """A page of this record's cards read is 1 child + 250 comments + 20
    relations PER EPIC (`door_reads._card_selection`, DRE-9554 — the children
    and the lane moves are reads of their own), and Linear prices a request on
    what it could return. A
    page of 100 is a request it can refuse outright — and a refused batch falls
    back to the per-epic reads this cut removes, quietly and for good. Nothing
    here can measure a live complexity limit, so the page is set below the one
    heavy query this repo knows Linear answers and the number is asserted where
    a future edit will see why."""
    assert reconcile.EPIC_RECORD_PAGE <= 25
    # A board with more active epics than one page must PAGE, not truncate.
    many = [f"DRE-{800 + n}" for n in range(3 * reconcile.EPIC_RECORD_PAGE + 1)]
    fake = FakeLinear([_record(i) for i in many])
    with fake.patched():
        assert sorted(reconcile.epic_records(many)) == sorted(many)
    sizes = [len(ids) for kind, ids in fake.queries if kind == "batch"]
    assert sizes == [reconcile.EPIC_RECORD_PAGE] * 3 + [1]


def test_the_second_ask_is_served_from_the_pass_and_the_reset_drops_it():
    """Cached for the pass — and only for the pass: a sweep that inherited the
    last one's epics would close an epic off a board an hour old."""
    fake = FakeLinear([_record(i) for i in NINE])
    with fake.patched():
        reconcile.epic_records(NINE)
        reconcile.epic_records(NINE)
        reconcile.epic_records(NINE[:3])
        assert fake.batched == 2  # nine epics are two pages, read once
        before = fake.requests
        reconcile.reset_sweep_cards()
        reconcile.epic_records(NINE)
    assert fake.batched == 4
    assert fake.requests == 2 * before


def test_only_the_epics_not_already_cached_are_read():
    """A second ask that names new epics reads the NEW ones, not the board."""
    fake = FakeLinear([_record(i) for i in NINE])
    with fake.patched():
        reconcile.epic_records(NINE[:4])
        reconcile.epic_records(NINE)
    assert fake.batched == 2
    batches = [ids for kind, ids in fake.queries if kind == "batch"]
    assert sorted(batches[-1]) == sorted(NINE[4:])


def test_an_identifier_linear_did_not_answer_is_absent_never_empty():
    """Absent, never present as an empty record: a record with no children
    reads as a childless epic, and a childless epic is a different fact from
    an epic Linear did not answer for."""
    fake = FakeLinear([_record("DRE-700")])
    with fake.patched():
        records = reconcile.epic_records(["DRE-700", "DRE-701"])
    assert "DRE-701" not in records
    assert list(records) == ["DRE-700"]
    assert reconcile.epic_record_gap("DRE-701")


# --------------------------------------------------------------------------
# 2: the close reads the record
# --------------------------------------------------------------------------
def test_the_close_reads_children_states_off_the_record():
    """Nine epics, one read, and the finished one still closes."""
    fake = FakeLinear([
        _record(i, children=("Done", "In Progress")) for i in NINE[1:]
    ] + [_record(NINE[0], children=("Done", "Done"))])
    with fake.patched(), \
            patch.object(linear_ops, "cmd_state") as state, \
            patch.object(linear_ops, "cmd_comment"), \
            patch.object(reconcile, "advance_unblocked_epics"):
        reconcile.close_finished_epics(set(NINE))
    # The record's own reads, and nothing per epic but its children.
    assert (fake.batched, fake.histories, fake.children, fake.per_epic) == (
        2, 1, len(NINE), 0), fake.queries
    state.assert_called_once_with(NINE[0], "Done")


def test_the_close_skips_an_epic_absent_from_the_record_out_loud(capsys):
    """DRE-3148's isolation, unchanged: the epic Linear did not answer for is
    named in the log and skipped this sweep; every other epic is closed."""
    fake = FakeLinear([_record("DRE-701", children=("Done", "Done"))])
    with fake.patched(), \
            patch.object(linear_ops, "cmd_state") as state, \
            patch.object(linear_ops, "cmd_comment"), \
            patch.object(reconcile, "advance_unblocked_epics"):
        reconcile.close_finished_epics({"DRE-700", "DRE-701"})
    err = capsys.readouterr().err
    assert "epic-close: could not close DRE-700" in err
    assert "skipped this sweep" in err
    assert "DRE-701" not in err
    state.assert_called_once_with("DRE-701", "Done")


# --------------------------------------------------------------------------
# 3: the epic gate reads the record
# --------------------------------------------------------------------------
def test_the_gate_reads_relations_off_the_record():
    """The epic-level gate's own read (DRE-1772), off the same record: an epic
    held by a formal `blockedBy` relation is still held, for no read of its
    own. The In Progress blocker costs its one single-issue read (DRE-6407),
    and it holds because that read shows a build card still open in Backlog
    — said here, never left to an unstubbed read failing."""
    fake = FakeLinear([
        _record("DRE-700", children=("Backlog",)),
        _record("DRE-701", blocked_by=(("DRE-700", "In Progress"),)),
    ])
    with fake.patched():
        reconcile.epic_records(["DRE-700", "DRE-701"])
        assert reconcile.epic_blockers_unmet("DRE-701") is True
        assert reconcile.epic_blockers_unmet("DRE-700") is False
    assert fake.batched == 1, [q for q, _ in fake.queries]
    assert fake.per_epic == 1, [q for q, _ in fake.queries]


def test_the_close_and_the_gate_share_one_read():
    """The card's arithmetic: two consumers, nine epics, one request between
    them — where the pass used to pay eighteen."""
    fake = FakeLinear([_record(i, children=("In Progress",)) for i in NINE])
    with fake.patched(), \
            patch.object(linear_ops, "cmd_state"), \
            patch.object(linear_ops, "cmd_comment"):
        reconcile.close_finished_epics(set(NINE))
        closed = fake.requests
        for epic in NINE:
            assert reconcile.epic_blockers_unmet(epic) is False
    # The gate reads nothing the close's record did not already hold.
    assert fake.requests == closed, fake.queries
    assert (fake.batched, fake.histories, fake.children) == (2, 1, len(NINE))


def test_the_gate_blocks_an_epic_absent_from_the_record_out_loud(capsys):
    """DRE-1772's fail-safe, unchanged: an epic whose relations cannot be read
    holds its children, and says which epic and why."""
    fake = FakeLinear([_record("DRE-701")])
    with fake.patched():
        assert reconcile.epic_blockers_unmet("DRE-700") is True
    assert "epic-gate: could not read relations for DRE-700" in capsys.readouterr().out


# --------------------------------------------------------------------------
# 4: the batch that fails
# --------------------------------------------------------------------------
def test_a_batched_read_that_raises_falls_back_to_the_per_epic_reads(capsys):
    """A Linear hiccup on the batch must never silently block every epic: the
    pass pays the old per-epic price for this one sweep and decides exactly
    what it would have decided."""
    fake = FakeLinear(
        [_record(i, children=("Done", "Done")) for i in NINE],
        batch_error=TimeoutError("The read operation timed out"),
    )
    with fake.patched(), \
            patch.object(linear_ops, "cmd_state") as state, \
            patch.object(linear_ops, "cmd_comment"), \
            patch.object(reconcile, "advance_unblocked_epics"):
        reconcile.close_finished_epics(set(NINE))
    assert fake.batched == 1
    assert fake.per_epic == len(NINE)
    assert sorted(c.args[0] for c in state.call_args_list) == sorted(NINE)
    assert "The read operation timed out" in capsys.readouterr().err


def test_the_sweep_completes_over_a_batch_that_raises():
    """Not just the phase — the PASS. The event-driven epic-close sweep is the
    shape two runs died in on 2026-09-06 (DRE-3148), so a batched read that
    fails must leave it doing what it did before: closing the epics it can
    read, and returning."""
    fake = FakeLinear(
        [_record(NINE[0], children=("Done", "Done"))],
        batch_error=TimeoutError("The read operation timed out"),
    )
    with patch.multiple(
        reconcile,
        unstick_conflicts=lambda *a, **k: None,
        retrigger_dead_heads=lambda *a, **k: None,
        check_dependabot_capacity=lambda *a, **k: None,
        fix_approved_but_red=lambda *a, **k: None,
        active_cards=lambda *a, **k: [{
            "identifier": NINE[0],
            "title": f"[EPIC] {NINE[0]}",
            "description": "**Repo:** agent-bureau\nepic",
            "children": {"nodes": [{"id": "kid-1"}]},
            "labels": {"nodes": [{"name": "agent:planner"}]},
        }],
    ), fake.patched(), \
            patch.object(linear_ops, "cmd_state") as state, \
            patch.object(linear_ops, "cmd_comment"), \
            patch.object(reconcile, "advance_unblocked_epics"):
        reconcile.main(close_only=True)  # must not raise
    state.assert_called_once_with(NINE[0], "Done")
    assert (fake.batched, fake.per_epic) == (1, 1), (
        "the pass must have TRIED the batch and then read the epic the old "
        f"way: {[q for q, _ in fake.queries]}"
    )


def test_the_fallback_is_paid_once_per_pass():
    """Once. The second consumer reads the records the fallback filled, and
    the epic the fallback could not read is not asked for again either."""
    fake = FakeLinear(
        [_record(i) for i in NINE[1:]],
        batch_error=ValueError("Linear said something unparseable"),
    )
    with fake.patched():
        reconcile.epic_records(NINE)
        before = fake.requests
        reconcile.epic_records(NINE)
    assert fake.requests == before
    assert fake.per_epic == len(NINE)


def test_one_epic_failing_its_fallback_read_does_not_cost_the_others():
    """The fallback keeps DRE-3148's isolation too: one timing-out epic is a
    gap in the record, not a dead phase."""
    fake = FakeLinear(
        [_record(i, children=("Done",)) for i in NINE],
        batch_error=TimeoutError("the batch timed out"),
        per_epic_error={NINE[0]: TimeoutError("The read operation timed out")},
    )
    with fake.patched():
        records = reconcile.epic_records(NINE)
    assert NINE[0] not in records
    assert sorted(records) == sorted(NINE[1:])
    assert "The read operation timed out" in reconcile.epic_record_gap(NINE[0])


def test_a_rate_limited_batch_is_not_retried_at_all():
    """The ONE error a retry must not follow (DRE-1921): a spent quota cannot
    answer nine more requests, and asking deepens the exhaustion. Every epic is
    a gap, the sweep's fail-safes hold, and the quota is left alone."""
    fake = FakeLinear(
        [_record(i) for i in NINE],
        batch_error=linear_ops.LinearRateLimited("rate limited: 2500 requests/hour"),
    )
    with fake.patched():
        records = reconcile.epic_records(NINE)
    assert records == {}
    assert fake.per_epic == 0
    assert "rate limited" in reconcile.epic_record_gap(NINE[0])


# --------------------------------------------------------------------------
# 5: the window each side is asked for (DRE-9704)
# --------------------------------------------------------------------------
def _door_epics(epics) -> tuple[list[dict], dict]:
    """Each of `epics` and one child of it, in the door's node shape, and
    each epic's lane moves, for `epic_records_off_the_door`."""
    nodes, moves = [], {}
    for n, ident in enumerate(epics):
        nodes.append(bureau_read_fakes.card(
            ident, "In Progress", description=f"epic {ident}",
            comments=[f"comment {k} on {ident}" for k in range(60)]))
        nodes.append(bureau_read_fakes.card(
            f"DRE-{900 + n}", "Done", parent=ident, created=AT))
        moves[ident] = [bureau_read_fakes.lane_move(AT, "In Progress", "Green Light")]
    return nodes, moves


def test_the_record_asks_the_door_for_a_window_it_serves(monkeypatch, capsys):
    """From 2026-12-02 every sweep sent the door `comments=250`, the console
    answered 400 (`comments must be 0-50 or all`), and the door was closed for
    the rest of the run — the open-alerts read, which has no Linear copy,
    with it. Through the real `door_reads.cards` → `linear_ops._cards_via_door`
    → `bureau_read.cards` path, every `/cards` request carries `all`, the door
    answers every epic whole, it stays open, and Linear is never asked."""
    epics = NINE[:3]
    nodes, moves = _door_epics(epics)

    def no_linear(query, variables=None, **_kw):
        raise AssertionError(f"Linear was asked: {query[:80]}")

    monkeypatch.setattr(linear_ops, "gql", no_linear)
    with epic_records_off_the_door(monkeypatch, nodes, lane_history=moves) as door:
        records = reconcile.epic_records(epics)
        still_open = door_reads.bureau_read.enabled()
    asked = [r["query"].get("comments") for r in door.requests
             if r["path"].endswith("/pipeline/cards")]
    assert asked and set(asked) == {"all"}, asked
    assert sorted(records) == sorted(epics), reconcile.epic_record_gap(epics[0])
    assert still_open
    record = records[epics[0]]
    assert len(record["comments"]["nodes"]) == 60
    assert record["comments"]["pageInfo"]["hasNextPage"] is False
    assert [c["identifier"] for c in record["children"]["nodes"]] == ["DRE-900"]
    assert "HTTP 400" not in capsys.readouterr().err


def test_the_record_asks_the_linear_copy_for_its_250(monkeypatch):
    """The copy keeps its window: with the door off, the epic record's cards
    read asks Linear for the newest `EPIC_RECORD_COMMENTS` comments, the
    window the growth report and the request-weight sizing are written to."""
    monkeypatch.delenv("BUREAU_READ", raising=False)
    fake = FakeLinear([_record(i) for i in NINE])
    with fake.patched():
        assert sorted(reconcile.epic_records(NINE)) == sorted(NINE)
    assert reconcile.EPIC_RECORD_COMMENTS == 250
    assert fake.windows == [250, 250], fake.windows
