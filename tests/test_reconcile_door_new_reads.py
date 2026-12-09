"""The sweep's epic, blocker-epic and held-repo reads read through the door (DRE-9554).

Five read sites the first card of DRE-9299 marked `Moves onto the read door
under DRE-9554` read what the console's children and lane-history reads now
answer. Each asks the door through `door_reads` and falls back to Linear only
through `door_reads`' copies, named and counted:

* `reconcile._read_epic_records` and `reconcile._read_one_epic_record` — the
  pass's epic record: the epic's own fields through `door_reads.cards`, its
  children through `door_reads.children`, its lane moves through
  `door_reads.lane_history`;
* `reconcile._blocker_epic` — a blocker epic and its children
  (`door_reads.cards`, `door_reads.children`);
* `reconcile._repo_held_read` and the held-repo pass that read through
  `repo_held_epics._paged` — its cards through `door_reads.board`, its epics'
  lane moves through `door_reads.lane_history`.

`repo_held_epics._paged` itself stays, kept by name on this card: two readers
outside the held-repo pass page through it a board the console does not
serve — `reconcile.medic_discharge_cards` the Done cards closed in the last
day, and `inherited_red_main.held_cards` the held Triage cards. The urgent fast
path's receipt search (`reconcile._recent_urgent_moves`) does not move:
DRE-9551 keeps it on Linear by name.

The door and the issuer are `tests/bureau_read_fakes.py`, on 127.0.0.1. The
copies are recorders answering from the same cards, and Linear's own
transport fails the test when anything reaches it.
"""
from __future__ import annotations

import ast
import contextlib
import copy
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/portico")
os.environ.setdefault("REPO_SLUG", "portico")

import bureau_read  # noqa: E402
import check_linear_reads as clr  # noqa: E402
import door_reads  # noqa: E402
import hold  # noqa: E402
import linear_ops  # noqa: E402
import reconcile  # noqa: E402
import repo_held_epics as rhe  # noqa: E402
import routing_verdict  # noqa: E402
import sweep_holds  # noqa: E402
from bureau_read_fakes import FakeDoor, FakeIssuer, card, door_env, lane_move  # noqa: E402

SLUG = "portico"
MINE = f"repo:{SLUG}"
THIS_CARD = "DRE-9554"

#: Four of the five rows DRE-9299's first card marked as moving under this card.
MOVED = (
    "reconcile._read_epic_records", "reconcile._read_one_epic_record",
    "reconcile._blocker_epic", "reconcile._repo_held_read",
)
#: The fifth, which the held-repo pass no longer reads through and two other
#: readers still do, for lanes the console does not serve.
PAGED = "repo_held_epics._paged"
#: What its reason must say, and no more: the ledger's prose lives once, in
#: `tests/test_check_linear_reads.py`'s `READER_KEPT`, and a verbatim copy here
#: would break on the next rewording.
PAGED_REASON_SAYS = ("Kept on Linear by name", "Done, Canceled", "Triage")
#: The receipt search, which stays on Linear by name (DRE-9551).
KEPT = "reconcile._recent_urgent_moves"

APPROVED = "2026-10-01T10:00:00.000Z"
FLEET = routing_verdict.verdict_comment("FLEET", "an ordinary code card")


def _kid(ident, lane, parent, created, *, labels=(MINE,), **kw):
    return card(ident, lane, labels=labels, parent=parent, created=created, **kw)


WORLD = (
    # Three epics, each with children in more than one lane.
    card("DRE-100", "In Progress", labels=(MINE,), children=True, title="[EPIC] One",
         description="The first epic.", comments=("an epic note",)),
    _kid("DRE-101", "Done", "DRE-100", "2026-09-02T00:00:00.000Z"),
    _kid("DRE-102", "Queued", "DRE-100", "2026-09-03T00:00:00.000Z", comments=(FLEET,)),
    # Archived: Linear's `children { … }` leaves it out, and so must the door.
    _kid("DRE-103", "Archived", "DRE-100", "2026-09-04T00:00:00.000Z"),
    card("DRE-200", "In Progress", labels=(MINE,), children=True, title="[EPIC] Two",
         description="The second epic."),
    _kid("DRE-201", "In Progress", "DRE-200", "2026-09-05T00:00:00.000Z",
         labels=(MINE, "hand-built")),
    card("DRE-300", "In Progress", labels=(MINE,), children=True, title="[EPIC] Three",
         description="The third epic."),
    _kid("DRE-301", "Queued", "DRE-300", "2026-09-06T00:00:00.000Z"),
    # Another repo's epic and its Queued child: the held-repo pass leaves them.
    card("DRE-400", "In Progress", labels=("repo:agent-bureau",), children=True),
    card("DRE-401", "Queued", labels=("repo:agent-bureau",), parent="DRE-400"),
    # This repo's Queued card held for the cap, which the lift pass lifts.
    card("DRE-500", "Queued", labels=(MINE, hold.HOLD_LABEL),
         comments=(hold.stamp_line(rhe.HOLD_REASON, None, rhe.WRITER),)),
)
#: Each card's lane moves, newest first.
HISTORY = {
    "DRE-100": [lane_move(APPROVED, "In Progress", "Green Light"),
                lane_move("2026-09-20T00:00:00.000Z", "Green Light", "Planning")],
    "DRE-200": [lane_move("2026-10-02T00:00:00.000Z", "In Progress", "Green Light")],
    "DRE-300": [lane_move("2026-10-03T00:00:00.000Z", "In Progress", "Green Light")],
}

HELD = sweep_holds.SweepHolds(
    cap=0, cap_source="the caller's reconcile stub", stub_path=".github/workflows/reconcile.yml",
    stub_comment="held", intake_hold=None, max_wip_held=True, intake_held=False, held=True,
)


def _world() -> dict:
    return {c["identifier"]: copy.deepcopy(c) for c in WORLD}


def _children_of(ident: str) -> list[dict]:
    return sorted((c for c in _world().values()
                   if (c.get("parent") or {}).get("identifier") == ident),
                  key=lambda c: (c["createdAt"], c["identifier"]))


# ── what each Linear read gave its caller ──────────────────────────────────


def _want_record(ident: str) -> dict:
    """The epic record `EPIC_RECORD_GQL` selected from Linear, for `ident`:
    the fields every consumer of the record reads."""
    epic = _world()[ident]
    return {
        "id": epic["id"], "identifier": ident, "description": epic["description"],
        "state": epic["state"],
        "children": {"nodes": [{"identifier": c["identifier"], "createdAt": c["createdAt"],
                                "state": c["state"]}
                               for c in _children_of(ident) if c["state"]["name"] != "Archived"]},
        "history": {"nodes": [{"createdAt": m["createdAt"], "toState": m["toState"]}
                              for m in HISTORY.get(ident, [])]},
        "inverseRelations": epic["inverseRelations"]["nodes"],
        "comments": len(epic["comments"]["nodes"]),
    }


def _got_record(record: dict) -> dict:
    return {
        **{k: record.get(k) for k in ("id", "identifier", "description", "state",
                                      "children", "history")},
        "inverseRelations": (record.get("inverseRelations") or {}).get("nodes"),
        "comments": len((record.get("comments") or {}).get("nodes") or []),
    }


def _want_blocker(ident: str) -> dict:
    """The blocker epic `epic_cap.IN_MOTION_NODE` selected from Linear."""
    epic = _world()[ident]
    return {
        "identifier": ident, "title": epic["title"], "priority": epic["priority"],
        "createdAt": epic["createdAt"], "state": epic["state"],
        "children": {"pageInfo": {"hasNextPage": False}, "nodes": [
            {"identifier": c["identifier"], "title": c["title"], "state": c["state"],
             "labels": {"nodes": c["labels"]["nodes"], "pageInfo": {"hasNextPage": False}},
             "children": c["children"]}
            for c in _children_of(ident) if c["state"]["name"] != "Archived"]},
    }


def _got_blocker(node: dict | None) -> dict | None:
    if node is None:
        return None
    return {k: node.get(k) for k in ("identifier", "title", "priority", "createdAt",
                                     "state", "children")}


# ── the fakes ───────────────────────────────────────────────────────────────


class Linear:
    """Linear's own transport: every request recorded and refused, so a read
    that reaches it fails the test however the caller handles the error."""

    def __init__(self):
        self.reads: list[str] = []

    def gql(self, query, variables=None, **_kw):
        self.reads.append(" ".join(query.split())[:120])
        raise AssertionError(f"Linear was asked: {query[:120]}")

    gql_paged = gql


class Copies:
    """`door_reads`' Linear copies, answered from the same cards and recorded,
    each node in the door's own shape."""

    def __init__(self):
        self.world = _world()
        self.calls: list[tuple] = []
        self.fail: dict[str, Exception] = {}

    def _maybe_fail(self, read: str, key=None):
        error = self.fail.get(f"{read}:{key}") or self.fail.get(read)
        if error is not None:
            raise error

    def linear_cards(self, ids, *, comments=50, relations=False, lops=None):
        self.calls.append(("cards", tuple(ids)))
        self._maybe_fail("cards")
        return [copy.deepcopy(self.world[i]) for i in ids if i in self.world]

    def linear_children(self, identifier, *, comments=0, relations=False,
                        include_archived=False, lops=None):
        self.calls.append(("children", identifier, include_archived))
        self._maybe_fail("children", identifier)
        return [copy.deepcopy(c) for c in _children_of(identifier)
                if include_archived or c["state"]["name"] != "Archived"]

    def linear_lane_history(self, ids, *, first=50, lops=None):
        self.calls.append(("lane-history", tuple(ids)))
        self._maybe_fail("lane-history")
        return [{"identifier": i, "history": {"pageInfo": {"hasNextPage": False,
                                                           "endCursor": None},
                                              "nodes": copy.deepcopy(HISTORY.get(i, []))}}
                for i in ids]

    def linear_board(self, lanes, *, comments=50, relations=False, lops=None):
        self.calls.append(("board", tuple(lanes)))
        self._maybe_fail("board")
        return [copy.deepcopy(c) for c in self.world.values() if c["state"]["name"] in lanes]

    def kinds(self) -> list[str]:
        return [call[0] for call in self.calls]


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("BUREAU_READ", "BUREAU_READ_URL", "BUREAU_READ_AUDIENCE",
                 "BUREAU_PIPELINE_REF", "ACTIONS_ID_TOKEN_REQUEST_URL",
                 "ACTIONS_ID_TOKEN_REQUEST_TOKEN", "GITHUB_REPOSITORY",
                 "GITHUB_EVENT_NAME", "MERGED_CARD", "BUREAU_READ_CARD_MAX_AGE",
                 "BUREAU_READ_CARD_SEEN_AFTER"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(bureau_read, "TOTAL_TIMEOUT", 2.0)
    monkeypatch.setattr(reconcile, "REPO_SLUG", SLUG)
    bureau_read.reset_for_tests()
    reconcile.reset_sweep_cards()
    reconcile._door_hold.clear()
    linear_ops.open_pass()
    yield
    linear_ops.reset_pass_cache()
    bureau_read.reset_for_tests()
    reconcile.reset_sweep_cards()
    reconcile._door_hold.clear()


@pytest.fixture
def linear(monkeypatch):
    stub = Linear()
    monkeypatch.setattr(linear_ops, "gql", stub.gql)
    monkeypatch.setattr(linear_ops, "gql_paged", stub.gql_paged)
    return stub


@pytest.fixture
def copies(monkeypatch):
    fake = Copies()
    for name in ("linear_cards", "linear_children", "linear_lane_history", "linear_board"):
        monkeypatch.setattr(door_reads, name, getattr(fake, name))
    return fake


@pytest.fixture
def writes(monkeypatch):
    done: list[tuple] = []
    monkeypatch.setattr(linear_ops, "add_label", lambda *a, **k: done.append(("label+",) + a))
    monkeypatch.setattr(linear_ops, "remove_label",
                        lambda *a, **k: done.append(("label-",) + a))
    monkeypatch.setattr(linear_ops, "cmd_comment",
                        lambda *a, **k: done.append(("comment",) + a[:2]))
    return done


@contextlib.contextmanager
def door_at(monkeypatch, mode="on"):
    with FakeIssuer() as issuer, FakeDoor(_world()) as door:
        door.lane_history = copy.deepcopy(HISTORY)
        for key, value in door_env(door_url=door.url, issuer=issuer, mode=mode).items():
            monkeypatch.setenv(key, value)
        yield door


def _unknown(door: FakeDoor, endpoint: str, reason: str, *, only: str | None = None) -> None:
    """Answer `endpoint` UNKNOWN `reason` — for every card, or `only` one."""
    if only is None:
        door.routes[endpoint] = door.unknown(reason)
        return

    def route(path, query, _headers):
        if f"/{only}/" in path or only in query.get("ids", "").split(","):
            return door.unknown(reason)
        saved = door.routes.pop(endpoint)
        try:
            return door.answer(path, query)
        finally:
            door.routes[endpoint] = saved

    door.routes[endpoint] = route


def _fallbacks(capsys) -> list[str]:
    out = capsys.readouterr()
    return [line for line in (out.out + out.err).splitlines()
            if line.startswith("read-fallback:")]


# ── each function, one runner ──────────────────────────────────────────────


def _records(*idents):
    got = reconcile.epic_records(list(idents))
    return {i: _got_record(r) for i, r in got.items()}


def _one_record(ident):
    reconcile._read_one_epic_record(ident)
    record = reconcile._epic_records.get(ident)
    return None if record is None else _got_record(record)


def _blocker(ident):
    return _got_blocker(reconcile._blocker_epic(ident))


def _hold_pass():
    return rhe.hold_pass(SLUG, HELD, read=reconcile._repo_held_read)


def _lift_pass():
    return rhe.lift_pass(SLUG, 3, read=reconcile._repo_held_read)


# ── 1. the ledger and the scan ─────────────────────────────────────────────


def _rows() -> dict:
    data = json.loads((ROOT / clr.LEDGER).read_text(encoding="utf-8"))
    return {row["caller"]: row for row in data["reads"]}


def test_none_of_the_five_sends_linear_a_read_and_their_rows_are_gone():
    sites = clr.scan(ROOT)
    rows = _rows()
    for caller in MOVED:
        assert caller not in sites, caller
        assert caller not in rows, caller
    # The receipt search stays on Linear, kept by name on DRE-9551.
    assert KEPT in sites
    assert (rows[KEPT]["class"], rows[KEPT]["card"]) == ("kept", "DRE-9551")


def test_the_paged_read_is_kept_by_name_on_this_card_and_no_row_moves_under_it():
    rows = _rows()
    assert PAGED in clr.scan(ROOT)
    assert (rows[PAGED]["class"], rows[PAGED]["card"]) == ("kept", THIS_CARD)
    assert rows[PAGED]["reason"].startswith(PAGED_REASON_SAYS[0])
    for words in PAGED_REASON_SAYS:
        assert words in rows[PAGED]["reason"], words
    assert not [c for c, row in rows.items()
                if f"Moves onto the read door under {THIS_CARD}" in row["reason"]]
    # Only the two readers outside the held-repo pass call it.
    callers = {
        path.name for path in (ROOT / "scripts").glob("*.py")
        if "repo_held_epics._paged(" in path.read_text(encoding="utf-8")}
    assert callers == {"reconcile.py", "inherited_red_main.py"}


def _names_in(module, *functions) -> set[str]:
    tree = ast.parse((ROOT / "scripts" / f"{module}.py").read_text(encoding="utf-8"))
    out: set[str] = set()
    for fn in ast.walk(tree):
        if isinstance(fn, ast.FunctionDef) and fn.name in functions:
            out |= {n.id for n in ast.walk(fn) if isinstance(n, ast.Name)}
            out |= {n.attr for n in ast.walk(fn) if isinstance(n, ast.Attribute)}
    return out


def test_the_held_repo_passes_never_page_linear_and_the_three_queries_are_gone():
    names = _names_in("repo_held_epics", "hold_pass", "lift_pass", "_board",
                      "_with_history")
    assert not names & {"_paged", "gql", "gql_paged", "HELD_QUERY"}
    for name in ("_EPIC_RECORDS_QUERY", "_EPIC_RECORD_QUERY", "_BLOCKER_EPIC_QUERY"):
        assert not hasattr(reconcile, name), name
    for name in ("EPICS_QUERY", "CHILDREN_QUERY"):
        assert not hasattr(rhe, name), name


# ── 2. mode on, the door answering: no Linear request ──────────────────────


def test_the_epic_records_are_read_off_the_door_with_no_linear_request(
        monkeypatch, linear, copies, capsys):
    with door_at(monkeypatch) as door:
        got = _records("DRE-100", "DRE-200", "DRE-300")
        asked_children = door.asked("/children")
        asked_history = door.asked("/lane-history")
    assert got == {i: _want_record(i) for i in ("DRE-100", "DRE-200", "DRE-300")}
    assert linear.reads == [] and copies.calls == []
    assert _fallbacks(capsys) == []
    # Each child read at repo scope, the lane moves in one request.
    assert sorted(r["path"].split("/")[-2] for r in asked_children) == [
        "DRE-100", "DRE-200", "DRE-300"]
    assert {r["query"]["scope"] for r in asked_children} == {"repo"}
    assert len(asked_history) == 1
    assert asked_history[0]["query"]["scope"] == "repo"
    assert asked_history[0]["query"]["ids"] == "DRE-100,DRE-200,DRE-300"


def test_the_one_epic_retry_is_read_off_the_door_with_no_linear_request(
        monkeypatch, linear, copies, capsys):
    with door_at(monkeypatch):
        got = _one_record("DRE-100")
    assert got == _want_record("DRE-100")
    assert linear.reads == [] and copies.calls == []
    assert _fallbacks(capsys) == []


def test_the_blocker_epic_is_read_off_the_door_with_no_linear_request(
        monkeypatch, linear, copies, capsys):
    with door_at(monkeypatch) as door:
        got = _blocker("DRE-100")
        again = _blocker("DRE-100")  # once per pass
        asked = len(door.asked("/children"))
    assert got == again == _want_blocker("DRE-100")
    assert asked == 1
    assert linear.reads == [] and copies.calls == []
    assert _fallbacks(capsys) == []


def test_the_held_pass_reads_the_door_with_no_linear_request(
        monkeypatch, linear, copies, writes, capsys):
    with door_at(monkeypatch) as door:
        lines = _hold_pass()
        boards = door.asked("/board")
        history = door.asked("/lane-history")
    assert linear.reads == [] and copies.calls == []
    assert _fallbacks(capsys) == []
    # What Linear's two reads gave the pass: this repo's three approved epics,
    # each green-lit, and DRE-100's and DRE-300's Queued children, held.
    assert ("label+", "DRE-102", hold.HOLD_LABEL) in writes
    assert ("label+", "DRE-301", hold.HOLD_LABEL) in writes
    assert not [w for w in writes if w[1] in ("DRE-401", "DRE-400")]
    assert [ln for ln in lines if "notice posted" in ln] == [
        "repo-held: DRE-100 — notice posted; held DRE-102",
        "repo-held: DRE-300 — notice posted; held DRE-301"]
    assert {r["query"]["scope"] for r in boards + history} == {"repo"}
    assert history[0]["query"]["ids"] == "DRE-100,DRE-200,DRE-300"


def test_the_lift_pass_reads_the_door_with_no_linear_request(
        monkeypatch, linear, copies, writes, capsys):
    with door_at(monkeypatch):
        lines = _lift_pass()
    assert linear.reads == [] and copies.calls == []
    assert _fallbacks(capsys) == []
    assert lines == [f"repo-held: lifted DRE-500 ({rhe.LIFT_KIND}, max_wip 3)"]
    assert ("label-", "DRE-500", hold.HOLD_LABEL) in writes


# ── 3. mode on, the door UNKNOWN: the copy, named once ─────────────────────


def test_unknown_epic_children_read_the_copy_named_once(monkeypatch, linear, copies, capsys):
    with door_at(monkeypatch) as door:
        _unknown(door, "children", "children-unproved")
        got = _records("DRE-100")
    assert got == {"DRE-100": _want_record("DRE-100")}
    assert copies.calls == [("children", "DRE-100", False)]
    assert linear.reads == []
    (line,) = _fallbacks(capsys)
    assert "read=children" in line and "reason=children-unproved" in line


def test_unknown_epic_lane_history_reads_the_copy_named_once(monkeypatch, linear, copies,
                                                              capsys):
    """Any UNKNOWN but `history-unproved`, which since DRE-9917 is read by
    name through `reconcile._epic_lane_moves` and is no fallback
    (`tests/test_sweep_unvouched_reads.py`)."""
    with door_at(monkeypatch) as door:
        _unknown(door, "lane-history", "stale")
        got = _records("DRE-100")
    assert got == {"DRE-100": _want_record("DRE-100")}
    assert copies.calls == [("lane-history", ("DRE-100",))]
    (line,) = _fallbacks(capsys)
    assert "read=lane-history" in line and "reason=stale" in line


def test_unknown_epic_cards_read_the_copy_named_once(monkeypatch, linear, copies, capsys):
    with door_at(monkeypatch) as door:
        _unknown(door, "cards", "lane-not-held")
        got = _records("DRE-100")
    assert got == {"DRE-100": _want_record("DRE-100")}
    assert copies.calls == [("cards", ("DRE-100",))]
    (line,) = _fallbacks(capsys)
    assert "read=cards" in line and "reason=lane-not-held" in line


def test_unknown_children_on_the_one_epic_retry_read_the_copy(monkeypatch, linear, copies,
                                                               capsys):
    with door_at(monkeypatch) as door:
        _unknown(door, "children", "children-unproved")
        got = _one_record("DRE-100")
    assert got == _want_record("DRE-100")
    assert copies.calls == [("children", "DRE-100", False)]
    (line,) = _fallbacks(capsys)
    assert "read=children" in line


def test_unknown_blocker_children_read_the_copy_named_once(monkeypatch, linear, copies,
                                                            capsys):
    with door_at(monkeypatch) as door:
        _unknown(door, "children", "children-unproved")
        got = _blocker("DRE-100")
    assert got == _want_blocker("DRE-100")
    assert copies.calls == [("children", "DRE-100", False)]
    (line,) = _fallbacks(capsys)
    assert "read=children" in line and "reason=children-unproved" in line


def test_an_unknown_held_board_reads_the_copy_named_once(monkeypatch, linear, copies, writes,
                                                         capsys):
    with door_at(monkeypatch) as door:
        _unknown(door, "board", "lane-not-held")
        lines = _hold_pass()
    assert copies.kinds() == ["board"]
    assert [ln for ln in lines if "notice posted" in ln] == [
        "repo-held: DRE-100 — notice posted; held DRE-102",
        "repo-held: DRE-300 — notice posted; held DRE-301"]
    (line,) = _fallbacks(capsys)
    assert "read=board" in line and "reason=lane-not-held" in line


def test_an_unknown_held_lane_history_reads_the_copy_named_once(monkeypatch, linear, copies,
                                                                writes, capsys):
    with door_at(monkeypatch) as door:
        _unknown(door, "lane-history", "history-unproved")
        lines = _hold_pass()
    assert copies.kinds() == ["lane-history"]
    assert len([ln for ln in lines if "notice posted" in ln]) == 2
    (line,) = _fallbacks(capsys)
    assert "read=lane-history" in line


def test_an_unknown_lift_board_reads_the_copy_named_once(monkeypatch, linear, copies, writes,
                                                         capsys):
    with door_at(monkeypatch) as door:
        _unknown(door, "board", "lane-not-held")
        lines = _lift_pass()
    assert copies.kinds() == ["board"]
    assert lines == [f"repo-held: lifted DRE-500 ({rhe.LIFT_KIND}, max_wip 3)"]
    (line,) = _fallbacks(capsys)
    assert "read=board" in line


# ── 4. linear-hold: the phase is skipped, Linear is not asked ──────────────


@pytest.mark.parametrize("endpoint", ["cards", "children", "lane-history"])
def test_a_held_epic_record_read_skips_the_phase(monkeypatch, linear, copies, endpoint):
    with door_at(monkeypatch) as door:
        _unknown(door, endpoint, bureau_read.LINEAR_HOLD)
        with pytest.raises(reconcile.BoardHeld):
            reconcile.epic_records(["DRE-100"])
        # The pass is held now: the next read asks nothing at all.
        with pytest.raises(reconcile.BoardHeld):
            reconcile.epic_records(["DRE-200"])
    assert linear.reads == [] and copies.calls == []
    assert reconcile._door_hold == [bureau_read.LINEAR_HOLD]


def test_a_held_one_epic_retry_skips_the_phase(monkeypatch, linear, copies):
    with door_at(monkeypatch) as door:
        _unknown(door, "children", bureau_read.LINEAR_HOLD)
        with pytest.raises(reconcile.BoardHeld):
            reconcile._read_one_epic_record("DRE-100")
    assert linear.reads == [] and copies.calls == []


@pytest.mark.parametrize("endpoint", ["cards", "children"])
def test_a_held_blocker_epic_read_skips_the_phase(monkeypatch, linear, copies, endpoint):
    with door_at(monkeypatch) as door:
        _unknown(door, endpoint, bureau_read.LINEAR_HOLD)
        with pytest.raises(reconcile.BoardHeld):
            reconcile._blocker_epic("DRE-100")
    assert linear.reads == [] and copies.calls == []
    assert "DRE-100" not in reconcile._blocker_epic_gaps  # skipped, never a gap


@pytest.mark.parametrize("endpoint", ["board", "lane-history"])
def test_a_held_repo_held_read_skips_the_phase(monkeypatch, linear, copies, writes, endpoint):
    with door_at(monkeypatch) as door:
        _unknown(door, endpoint, bureau_read.LINEAR_HOLD)
        with pytest.raises(reconcile.BoardHeld):
            _hold_pass()
        with pytest.raises(reconcile.BoardHeld):
            _lift_pass()
    assert linear.reads == [] and copies.calls == [] and writes == []


def test_a_held_repo_pass_is_skipped_by_its_phase(monkeypatch, linear, copies, writes, capsys):
    """Through the sweep's own phase: one skip line, nothing written."""
    spend = reconcile.SweepSpend()
    with door_at(monkeypatch) as door:
        _unknown(door, "board", bureau_read.LINEAR_HOLD)
        monkeypatch.setenv("MAX_WIP", "0")  # the stub's own literal
        with spend.phase("post_repo_held_notice"):
            reconcile.post_repo_held_notice()
    assert writes == [] and linear.reads == [] and copies.calls == []
    assert "the board could not be read" not in capsys.readouterr().out


def test_a_held_growth_report_is_skipped_and_never_reads_each_epic_alone(
        monkeypatch, linear, copies, capsys):
    """The growth KPI swallows every read failure — but not a hold. Read alone,
    each epic would ask Linear once, into the bucket the door just said is
    held (DRE-1921's shape)."""
    spend = reconcile.SweepSpend()
    with door_at(monkeypatch) as door:
        _unknown(door, "cards", bureau_read.LINEAR_HOLD)
        with spend.phase("report_epic_growth"):
            reconcile.report_epic_growth({"DRE-100", "DRE-200"})
    assert linear.reads == [] and copies.calls == []
    out, err = capsys.readouterr()
    assert "read alone" not in out and "Linear did not answer" not in out
    (skip,) = [ln for ln in err.splitlines() if ln.startswith("read-door: skipped")]
    assert "report_epic_growth" in skip and bureau_read.LINEAR_HOLD in skip


def test_a_full_sweep_whose_epic_record_is_held_completes(monkeypatch, capsys):
    """Through `reconcile.main()`, one epic on the board: the pass's epic
    record answers the way `_epic_record_read` does once the door has said
    `linear-hold` (a board the door served, a cards read it held). The growth
    phase is skipped in one line, and the pass still reaches its end — never a
    crash over the comment-cap summary that phase did not get to compute."""
    import test_epic_comment_cap as cap

    asked: list[set] = []

    def held(epics):
        asked.append(set(epics))
        raise reconcile.BoardHeld(bureau_read.LINEAR_HOLD)

    monkeypatch.setattr(reconcile, "epic_records", held)
    out = cap._run_sweep_over_epic(comment_total=2_000)
    assert asked == [{cap.EPIC}]
    assert "sweep complete" in out, out
    assert "epic-comment-cap" not in out
    err = capsys.readouterr().err
    (skip,) = [ln for ln in err.splitlines()
               if ln.startswith("read-door: skipped report_epic_growth")]
    assert bureau_read.LINEAR_HOLD in skip


def test_a_held_epic_close_is_one_skip_never_a_could_not_close_per_epic(
        monkeypatch, linear, copies, capsys):
    """An epic close that reaches the door on a held pass (its blocker-epic read,
    `_blocker_epic`) skips the phase in one line, never N per-epic failures."""
    monkeypatch.setattr(reconcile, "epic_records", lambda epics: {})

    def held(epic):
        raise reconcile.BoardHeld(bureau_read.LINEAR_HOLD)

    monkeypatch.setattr(reconcile, "_close_epic_if_finished", held)
    spend = reconcile.SweepSpend()
    with spend.phase("close_finished_epics"):
        reconcile.close_finished_epics({"DRE-100", "DRE-200"})
    err = capsys.readouterr().err
    assert "could not close" not in err
    (skip,) = [ln for ln in err.splitlines() if ln.startswith("read-door: skipped")]
    assert "close_finished_epics" in skip


# ── 5. mode off: the copies, and no line ───────────────────────────────────


def test_mode_off_reads_every_function_through_its_copies_with_no_line(
        monkeypatch, linear, copies, writes, capsys):
    monkeypatch.setenv("BUREAU_READ", "off")
    assert _records("DRE-100", "DRE-200") == {
        i: _want_record(i) for i in ("DRE-100", "DRE-200")}
    assert copies.kinds() == ["cards", "lane-history", "children", "children"]
    copies.calls.clear()
    assert _one_record("DRE-300") == _want_record("DRE-300")
    assert sorted(copies.kinds()) == ["cards", "children", "lane-history"]
    copies.calls.clear()
    assert _blocker("DRE-100") == _want_blocker("DRE-100")
    assert sorted(copies.kinds()) == ["cards", "children"]
    copies.calls.clear()
    assert len([ln for ln in _hold_pass() if "notice posted" in ln]) == 2
    assert copies.kinds() == ["board", "lane-history"]
    copies.calls.clear()
    assert _lift_pass() == [f"repo-held: lifted DRE-500 ({rhe.LIFT_KIND}, max_wip 3)"]
    assert copies.kinds() == ["board"]
    assert linear.reads == []
    assert _fallbacks(capsys) == []


# ── 6. three epics, one of them unproved ───────────────────────────────────


def test_three_epics_two_off_the_door_and_one_through_the_children_copy(
        monkeypatch, linear, copies, capsys):
    with door_at(monkeypatch) as door:
        _unknown(door, "children", "children-unproved", only="DRE-200")
        got = _records("DRE-100", "DRE-200", "DRE-300")
    assert got == {i: _want_record(i) for i in ("DRE-100", "DRE-200", "DRE-300")}
    assert copies.calls == [("children", "DRE-200", False)]
    assert linear.reads == []
    (line,) = _fallbacks(capsys)
    assert "read=children" in line and "reason=children-unproved" in line


# ── 7. the batched read's fail-safe stays ──────────────────────────────────


def test_an_epic_the_door_and_its_copy_cannot_answer_is_a_named_gap(
        monkeypatch, linear, copies):
    monkeypatch.setenv("BUREAU_READ", "off")
    copies.fail["children:DRE-200"] = linear_ops.LinearError("502 from Linear")
    got = reconcile.epic_records(["DRE-100", "DRE-200", "DRE-300"])
    assert sorted(got) == ["DRE-100", "DRE-300"]
    assert "DRE-200" not in got  # a gap, never an empty record
    assert "502 from Linear" in reconcile.epic_record_gap("DRE-200")


def test_a_spent_quota_is_not_retried_one_epic_at_a_time(monkeypatch, linear, copies, capsys):
    monkeypatch.setenv("BUREAU_READ", "off")
    copies.fail["cards"] = linear_ops.LinearRateLimited("RATELIMITED")
    got = reconcile.epic_records(["DRE-100", "DRE-200", "DRE-300"])
    assert got == {}
    assert copies.kinds() == ["cards"]  # once, never per epic
    for ident in ("DRE-100", "DRE-200", "DRE-300"):
        assert "RATELIMITED" in reconcile.epic_record_gap(ident)
    assert "NOT retried one at a time" in capsys.readouterr().err


def test_a_spent_quota_on_the_children_stops_the_rest(monkeypatch, linear, copies):
    monkeypatch.setenv("BUREAU_READ", "off")
    copies.fail["children:DRE-100"] = linear_ops.LinearRateLimited("RATELIMITED")
    got = reconcile.epic_records(["DRE-100", "DRE-200", "DRE-300"])
    assert got == {}
    assert copies.kinds().count("children") == 1
    for ident in ("DRE-100", "DRE-200", "DRE-300"):
        assert "RATELIMITED" in reconcile.epic_record_gap(ident)


def test_a_failed_batch_is_read_one_epic_at_a_time_once(monkeypatch, linear, copies):
    monkeypatch.setenv("BUREAU_READ", "off")
    calls = {"n": 0}
    real = copies.linear_cards

    def cards(ids, **kw):
        calls["n"] += 1
        if len(ids) > 1:
            raise linear_ops.LinearError("query too complex")
        return real(ids, **kw)

    monkeypatch.setattr(door_reads, "linear_cards", cards)
    got = reconcile.epic_records(["DRE-100", "DRE-200"])
    assert {i: _got_record(r) for i, r in got.items()} == {
        i: _want_record(i) for i in ("DRE-100", "DRE-200")}
    assert calls["n"] == 3  # the batch, then each epic once


def test_an_epic_no_read_answers_for_is_a_gap(monkeypatch, linear, copies):
    monkeypatch.setenv("BUREAU_READ", "off")
    got = reconcile.epic_records(["DRE-100", "DRE-999"])
    assert sorted(got) == ["DRE-100"]
    assert reconcile.epic_record_gap("DRE-999")
    assert ("children", "DRE-999", False) not in copies.calls


def test_an_unreadable_blocker_epic_is_a_gap_asked_once(monkeypatch, linear, copies):
    monkeypatch.setenv("BUREAU_READ", "off")
    copies.fail["children"] = linear_ops.LinearError("502 from Linear")
    assert reconcile._blocker_epic("DRE-100") is None
    assert reconcile._blocker_epic("DRE-100") is None
    assert copies.kinds().count("children") == 1
    assert "502 from Linear" in reconcile._blocker_epic_gaps["DRE-100"]
    assert reconcile._blocker_epic("DRE-999") is None
    assert reconcile._blocker_epic_gaps["DRE-999"]


def test_a_failed_held_read_is_a_read_failure_not_a_write_failure(
        monkeypatch, linear, copies, writes, capsys):
    monkeypatch.setenv("BUREAU_READ", "off")
    monkeypatch.setenv("MAX_WIP", "0")  # the stub's own literal
    copies.fail["board"] = linear_ops.LinearError("502 from Linear")
    reconcile._write_failures.clear()
    reconcile.post_repo_held_notice()
    assert reconcile._write_failures == [] and writes == []
    assert "repo-held: the board could not be read (502 from Linear)" in (
        capsys.readouterr().out)
