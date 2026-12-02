"""`door_reads`' two new reads: a card's children and a card's lane history (DRE-9553).

Each is a door-first read and a Linear copy, under the module's rules for its
first five reads (`tests/test_door_reads.py`):

* In mode `on` the door answers and Linear is not asked; the door's own
  UNKNOWN (`children-unproved`, `history-unproved`) reads the copy once under
  the one `read-fallback:` line `bureau_read` prints; `linear-hold` is raised
  to the caller; a stopped door and any other door error are named here.
* In modes `off` and `shadow` the copy is read and nothing is printed.
* Arguments are checked before anything is asked, in every mode.

And the copies read Linear in the door's shape: `linear_children` pages a
card's children to the end, leaves out a trashed child and an archived one
unless asked, and hands its nodes back oldest first; `linear_lane_history`
keeps only the history entries that move a lane, in Linear's order.

No comment-search read is added: no reader in the epic moves onto it.
"""
from __future__ import annotations

import inspect
import os
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("LINEAR_API_KEY", "test-key")

import bureau_read  # noqa: E402
import door_reads  # noqa: E402
import linear_ops  # noqa: E402
from bureau_read_fakes import card, lane_history_node, lane_move  # noqa: E402
from test_door_reads import (  # noqa: E402,F401 — fixtures are used by name
    REQUEST_MARK,
    FakeLinear,
    _door,
    _paged_through,
    clean,
    fallback_lines,
    full_card,
    linear,
    no_linear,
    waits,
    world,
)

#: The two new reads, as the `read-fallback:` line spells each.
NEW_READS = ("children", "lane-history")

#: The parent the children reads ask about, and its children: DRE-11 is the
#: younger of the two live ones, DRE-13 sits in the store's `Archived` lane.
PARENT = "DRE-10"

#: DRE-1's lane moves, newest first, as the door serves them.
MOVES = [lane_move("2026-10-02T12:00:00.000Z", "In Review", "In Progress"),
         lane_move("2026-10-01T12:00:00.000Z", "In Progress", "Queued"),
         lane_move("2026-09-30T12:00:00.000Z", "Queued", None)]


def family() -> dict:
    """`world()` and a parent with three children, as the door holds them."""
    cards = world()
    cards[PARENT] = card(PARENT, "In Progress", title="The epic", children=True)
    cards["DRE-11"] = card("DRE-11", "Queued", parent=PARENT,
                           created="2026-09-02T00:00:00.000Z")
    cards["DRE-12"] = card("DRE-12", "Done", parent=PARENT,
                           created="2026-09-01T00:00:00.000Z", comments=["kept"])
    cards["DRE-13"] = card("DRE-13", "Archived", parent=PARENT,
                           created="2026-09-03T00:00:00.000Z")
    return cards


class FamilyLinear(FakeLinear):
    """`FakeLinear`, answering a card's `children` and `history` too.

    Children come back in Linear's own order, newest identifier first, never
    the door's: the copy puts them in the door's. A child in `archived` is
    left out unless the query says `includeArchived: true`; a child in
    `trashed` comes back with `trashed: true` (Linear keeps a trashed issue
    among the archived ones). A card in neither `world` nor `archived` is one
    Linear does not return: `{"issue": None}` for its children, and absent
    from a batch of histories. `history[X]` is X's history entries, newest
    first, lane moves and every other kind of entry alike, read in batches of
    `issues(first: N, …, number: {in: $numbers})` that come back in Linear's
    order, never the order asked; an archived card is in a batch only when
    the query says `includeArchived: true`, as Linear's `issues` leaves it
    out otherwise."""

    def __init__(self, cards: dict | None = None):
        super().__init__(cards if cards is not None else family())
        self.world.pop("DRE-13", None)  # Linear's archive is not a lane
        self.archived: dict[str, dict] = {
            "DRE-13": card("DRE-13", "Done", parent=PARENT,
                           created="2026-09-03T00:00:00.000Z")}
        self.trashed: set[str] = set()
        self.history: dict[str, list[dict]] = {}

    def gql(self, query, variables=None, **kw):
        if re.search(r"children\(first:\s*\d+,\s*after:", query):
            self.sent.append((query, dict(variables or {})))
            print(REQUEST_MARK, file=sys.stderr, flush=True)
            if self.refuse is not None:
                raise self.refuse
            return self._children(query, dict(variables or {}))
        if "history(" in query:
            self.sent.append((query, dict(variables or {})))
            print(REQUEST_MARK, file=sys.stderr, flush=True)
            if self.refuse is not None:
                raise self.refuse
            return self._history(query, dict(variables or {}))
        return super().gql(query, variables, **kw)

    def children_reads(self) -> list[tuple[str, dict]]:
        return [(q, v) for q, v in self.sent if re.search(r"children\(first:\s*\d+,\s*after:", q)]

    def _children(self, query, variables):
        ident = variables["id"]
        if ident not in self.world and ident not in self.archived:
            return {"issue": None}
        every = list(self.world.values())
        if "includeArchived: true" in query:
            every += list(self.archived.values())
        kids = sorted((n for n in every if (n.get("parent") or {}).get("identifier") == ident),
                      key=lambda n: int(n["identifier"][4:]), reverse=True)
        n = self._first(query, "children")
        start = int(variables.get("after") or 0)
        page = kids[start:start + n]
        end = start + len(page)
        nodes = []
        for kid in page:
            shaped = self._shaped(kid, query)
            shaped["trashed"] = True if kid["identifier"] in self.trashed else None
            nodes.append(shaped)
        return {"issue": {"children": {
            "pageInfo": {"hasNextPage": end < len(kids), "endCursor": str(end)},
            "nodes": nodes}}}

    def history_reads(self) -> list[tuple[str, dict]]:
        return [(q, v) for q, v in self.sent if "history(" in q]

    def _history(self, query, variables):
        assert re.search(r"number:\s*\{in:\s*\$numbers\}", query), query
        numbers = [int(n) for n in variables["numbers"]]
        assert len(numbers) <= self._first(query, "issues"), "a batch Linear would cut short"
        every = dict(self.world)
        if "includeArchived: true" in query:
            every.update(self.archived)
        n = self._first(query, "history")
        nodes = []
        for number in sorted(numbers):  # Linear's order, never the order asked
            ident = f"DRE-{number}"
            if ident not in every:
                continue
            entries = list(self.history.get(ident, []))
            nodes.append({"identifier": ident, "history": {
                "pageInfo": {"hasNextPage": len(entries) > n,
                             "endCursor": f"h{min(n, len(entries))}"},
                "nodes": entries[:n]}})
        return {"issues": {"nodes": nodes}}


def entry(created_at: str, to_lane: str | None = None, from_lane: str | None = None) -> dict:
    """One Linear history entry: a lane move when `to_lane` is given, else an
    entry that moved no lane (a label, a title, a priority)."""
    return {"createdAt": created_at,
            "fromState": {"name": from_lane} if from_lane else None,
            "toState": {"name": to_lane} if to_lane else None}


@pytest.fixture
def family_linear(clean, monkeypatch):
    fake = FamilyLinear()
    fake.history["DRE-1"] = [entry(m["createdAt"], m["toState"]["name"],
                                   (m["fromState"] or {}).get("name")) for m in MOVES]
    monkeypatch.setattr(linear_ops, "gql", fake.gql)
    return fake


def _with_family(door) -> None:
    door.world.update(family())
    door.lane_history["DRE-1"] = list(MOVES)
    door.lane_history["DRE-2"] = [MOVES[-1]]


@pytest.fixture
def door(clean, monkeypatch):
    issuer, fake = _door(monkeypatch)
    _with_family(fake)
    yield fake
    fake.__exit__(None, None, None)
    issuer.__exit__(None, None, None)


#: Each new door-first read, called the way a moved reader calls it.
DOOR_FIRST = {
    "children": lambda lops=None: door_reads.children(PARENT, lops=lops),
    "lane-history": lambda lops=None: door_reads.lane_history(["DRE-1", "DRE-2"], lops=lops),
}

#: The copy each falls back to, and the client read each asks.
COPY_OF = {"children": "linear_children", "lane-history": "linear_lane_history"}
CLIENT_OF = {"children": "children", "lane-history": "lane_history"}

#: Each copy, called the way a reader that asks the door itself calls it.
COPIES = {
    "children": lambda: door_reads.linear_children(PARENT),
    "lane-history": lambda: door_reads.linear_lane_history(["DRE-1"]),
}


def count_copies(monkeypatch) -> dict:
    calls = {read: 0 for read in COPY_OF}
    for read, name in COPY_OF.items():
        real = getattr(door_reads, name)

        def counted(*a, _real=real, _read=read, **k):
            calls[_read] += 1
            return _real(*a, **k)
        monkeypatch.setattr(door_reads, name, counted)
    return calls


def _unknown(door, reason: str) -> None:
    door.routes["children"] = door.unknown(reason)
    door.routes["/lane-history"] = door.unknown(reason)


# ── mode `on`: the door answers ─────────────────────────────────────────────


@pytest.mark.parametrize("read", NEW_READS)
def test_on_a_door_answer_is_returned_and_linear_is_not_asked(read, door, no_linear, capsys):
    got = DOOR_FIRST[read]()
    assert isinstance(got, list) and not isinstance(got, bureau_read.DoorRead)
    if read == "children":
        assert [n["identifier"] for n in got] == ["DRE-12", "DRE-11"]
    else:
        assert [n["identifier"] for n in got] == ["DRE-1", "DRE-2"]
        assert got[0]["history"]["nodes"] == MOVES
    assert no_linear.sent == []
    assert door.requests
    assert fallback_lines(capsys.readouterr().err) == []


def test_on_the_new_reads_hand_their_arguments_to_the_door(door, no_linear):
    door_reads.children(PARENT, max_age=45, comments=7, relations=True)
    door_reads.lane_history(["dre-1", "DRE-2"], max_age=90, first=3)
    [kids] = door.asked(f"/cards/{PARENT}/children")
    assert kids["query"] == {"scope": "repo", "comments": "7", "relations": "1"}
    assert kids["headers"]["x-bureau-max-age"] == "45"
    [history] = door.asked("/lane-history")
    assert history["query"] == {"ids": "DRE-1,DRE-2", "first": "3", "scope": "repo"}
    assert history["headers"]["x-bureau-max-age"] == "90"


def test_the_new_reads_default_to_the_clients_max_ages_and_the_repo_scope(door, no_linear):
    door_reads.children(PARENT)
    door_reads.lane_history(["DRE-1"])
    [kids] = door.asked("/children")
    [history] = door.asked("/lane-history")
    assert kids["headers"]["x-bureau-max-age"] == str(bureau_read.CHILDREN_MAX_AGE)
    assert history["headers"]["x-bureau-max-age"] == str(bureau_read.LANE_HISTORY_MAX_AGE)
    assert kids["query"]["scope"] == history["query"]["scope"] == "repo"
    assert kids["query"]["comments"] == "0" and history["query"]["first"] == "50"


def test_children_leaves_out_a_door_node_in_archived_unless_asked(door, no_linear):
    got = door_reads.children(PARENT)
    assert "DRE-13" not in [n["identifier"] for n in got]
    every = door_reads.children(PARENT, include_archived=True)
    assert [n["identifier"] for n in every] == ["DRE-12", "DRE-11", "DRE-13"]
    assert no_linear.sent == []


def test_lane_history_answers_one_node_per_card_in_the_order_asked(door, no_linear):
    got = door_reads.lane_history(["DRE-2", "dre-1", "DRE-2"])
    assert [n["identifier"] for n in got] == ["DRE-2", "DRE-1"]
    assert got[1] == lane_history_node("DRE-1", MOVES)


# ── mode `on`: an UNKNOWN that is not a skip reads the copy ──────────────────


@pytest.mark.parametrize("read,reason", [("children", "children-unproved"),
                                         ("lane-history", "history-unproved")])
def test_on_an_unknown_reads_the_copy_once_under_one_line(read, reason, door, family_linear,
                                                          monkeypatch, capsys):
    _unknown(door, reason)
    calls = count_copies(monkeypatch)
    got = DOOR_FIRST[read]()
    assert calls == {r: int(r == read) for r in calls}
    assert family_linear.sent, "the copy read Linear"
    lines = fallback_lines(capsys.readouterr().err)
    assert len(lines) == 1, lines
    assert lines[0].endswith(f" read={read} reason={reason}")
    if read == "children":
        assert [n["identifier"] for n in got] == ["DRE-12", "DRE-11"]
    else:
        assert [n["identifier"] for n in got] == ["DRE-1", "DRE-2"]
        assert got[0]["history"]["nodes"] == MOVES


@pytest.mark.parametrize("read", NEW_READS)
def test_on_a_linear_hold_is_raised_and_linear_is_not_asked(read, door, no_linear, capsys):
    _unknown(door, bureau_read.LINEAR_HOLD)
    with pytest.raises(bureau_read.ReadUnknown) as raised:
        DOOR_FIRST[read]()
    assert raised.value.skip
    assert no_linear.sent == []
    assert fallback_lines(capsys.readouterr().err) == []


@pytest.mark.parametrize("read", NEW_READS)
def test_on_any_other_door_error_is_named_unavailable_and_reads_the_copy(
        read, door, family_linear, monkeypatch, capsys):
    def broken(*_a, **_k):
        raise RuntimeError("the door's client fell over")
    monkeypatch.setattr(bureau_read, CLIENT_OF[read], broken)
    calls = count_copies(monkeypatch)
    DOOR_FIRST[read]()
    assert calls[read] == 1
    lines = fallback_lines(capsys.readouterr().err)
    assert len(lines) == 1, lines
    assert lines[0].endswith(f" read={read} reason=unavailable")


@pytest.mark.parametrize("read", NEW_READS)
def test_a_refused_fleet_read_reads_the_copy_under_its_line(read, door, family_linear,
                                                            monkeypatch, capsys):
    door.routes["children"] = (403, {"error": {"code": "SCOPE_REFUSED"}})
    door.routes["/lane-history"] = (403, {"error": {"code": "SCOPE_REFUSED"}})
    calls = count_copies(monkeypatch)
    if read == "children":
        door_reads.children(PARENT, scope="fleet")
    else:
        door_reads.lane_history(["DRE-1"], scope="fleet")
    assert calls[read] == 1
    lines = fallback_lines(capsys.readouterr().err)
    assert len(lines) == 1, lines
    assert lines[0].endswith(f" read={read} reason=refused")
    assert bureau_read.enabled(), "a refused fleet read leaves the door in use"


# ── a stopped door, and the modes that never ask ────────────────────────────


@pytest.mark.parametrize("read", NEW_READS)
def test_a_stopped_door_is_named_with_its_reason_before_the_copy(read, door, family_linear,
                                                                 monkeypatch, capsys):
    bureau_read.mode()
    bureau_read._disable("timeout", "no complete answer within 8s")
    capsys.readouterr()
    calls = count_copies(monkeypatch)
    DOOR_FIRST[read]()
    assert calls[read] == 1
    assert door.requests == []
    err = capsys.readouterr().err
    lines = fallback_lines(err)
    assert len(lines) == 1, lines
    assert lines[0].endswith(f" read={read} reason=timeout")
    assert err.index(lines[0]) < err.index(REQUEST_MARK)


@pytest.mark.parametrize("mode", ["off", "shadow"])
@pytest.mark.parametrize("read", NEW_READS)
def test_off_and_shadow_read_the_copy_and_print_no_fallback(read, mode, clean, family_linear,
                                                            monkeypatch, capsys):
    issuer, door = _door(monkeypatch, mode=mode)
    try:
        _with_family(door)
        calls = count_copies(monkeypatch)
        DOOR_FIRST[read]()
        assert calls[read] == 1
        assert door.requests == []
    finally:
        door.__exit__(None, None, None)
        issuer.__exit__(None, None, None)
    assert family_linear.sent
    assert fallback_lines(capsys.readouterr().err) == []


def test_lops_is_handed_to_the_copy(door, no_linear):
    _unknown(door, "children-unproved")
    handed = FamilyLinear()
    handed.history["DRE-1"] = []
    handed.gql_paged = _paged_through(handed)
    door_reads.children(PARENT, lops=handed)
    door_reads.lane_history(["DRE-1"], lops=handed)
    assert no_linear.sent == []
    assert len(handed.sent) == 2


def test_the_new_reads_hand_their_arguments_to_the_copy(door, family_linear, monkeypatch):
    _unknown(door, "children-unproved")
    handed: dict = {}
    monkeypatch.setattr(door_reads, "linear_children",
                        lambda ident, **kw: handed.setdefault("children", (ident, kw)) and [])
    monkeypatch.setattr(door_reads, "linear_lane_history",
                        lambda ids, **kw: handed.setdefault("lane-history", (ids, kw)) and [])
    door_reads.children(PARENT, comments=3, relations=True, include_archived=True, lops=None)
    door_reads.lane_history(["DRE-1", "DRE-2"], first=7)
    assert handed["children"] == (PARENT, {"comments": 3, "relations": True,
                                           "include_archived": True, "lops": None})
    assert handed["lane-history"] == (["DRE-1", "DRE-2"], {"first": 7, "lops": None})


# ── the copies name a step that never passes the door's mode ────────────────


@pytest.mark.parametrize("read", NEW_READS)
def test_a_copy_with_no_mode_prints_one_line_before_its_request(read, family_linear,
                                                                monkeypatch, capsys):
    monkeypatch.setenv("GITHUB_WORKFLOW", "Medic")
    monkeypatch.setenv("GITHUB_JOB", "classify")
    COPIES[read]()
    err = capsys.readouterr().err
    expected = (f'read-fallback: reader="{bureau_read._reader()}" read={read} '
                "reason=mode-unset")
    assert fallback_lines(err) == [expected]
    assert err.index(expected) < err.index(REQUEST_MARK)


@pytest.mark.parametrize("mode", ["off", "shadow", "on"])
@pytest.mark.parametrize("read", NEW_READS)
def test_a_copy_under_a_mode_prints_nothing(read, mode, family_linear, monkeypatch, capsys):
    monkeypatch.setenv("BUREAU_READ", mode)
    COPIES[read]()
    assert family_linear.sent
    assert fallback_lines(capsys.readouterr().err) == []


# ── `linear_children`: every child, the door's order, never a trashed one ───


def test_linear_children_reads_a_card_of_130_children_whole_in_two_pages(family_linear):
    family_linear.world["DRE-99"] = card("DRE-99", "In Progress", children=True)
    for n in range(100, 230):
        family_linear.world[f"DRE-{n}"] = card(f"DRE-{n}", "Queued", parent="DRE-99",
                                               created=f"2026-09-01T00:{n // 60:02d}:"
                                                       f"{n % 60:02d}.000Z")
    got = door_reads.linear_children("DRE-99")
    assert [n["identifier"] for n in got] == [f"DRE-{n}" for n in range(100, 230)]
    reads = family_linear.children_reads()
    assert len(reads) == 2
    assert [v["after"] for _q, v in reads] == [None, "100"]
    assert all(v["id"] == "DRE-99" for _q, v in reads)


def test_linear_children_hands_back_the_doors_order(family_linear):
    family_linear.world["DRE-14"] = card("DRE-14", "Queued", parent=PARENT,
                                         created="2026-09-02T00:00:00.000Z")
    got = door_reads.linear_children(PARENT)
    # oldest `createdAt` first, then identifier — Linear sent them newest id first
    assert [n["identifier"] for n in got] == ["DRE-12", "DRE-11", "DRE-14"]


def test_linear_children_leaves_out_archived_children_unless_asked(family_linear):
    plain = door_reads.linear_children(PARENT)
    assert [n["identifier"] for n in plain] == ["DRE-12", "DRE-11"]
    plain_query = family_linear.children_reads()[-1][0]
    assert "includeArchived" not in plain_query
    every = door_reads.linear_children(PARENT, include_archived=True)
    assert [n["identifier"] for n in every] == ["DRE-12", "DRE-11", "DRE-13"]
    assert "includeArchived: true" in family_linear.children_reads()[-1][0]


@pytest.mark.parametrize("include_archived", [False, True])
def test_linear_children_leaves_out_a_trashed_child(family_linear, include_archived):
    family_linear.trashed.add("DRE-11")
    got = door_reads.linear_children(PARENT, include_archived=include_archived)
    assert "DRE-11" not in [n["identifier"] for n in got]
    assert got and all("trashed" not in n for n in got)


def test_linear_children_nodes_are_the_doors_card(family_linear):
    [older, _younger] = door_reads.linear_children(PARENT, comments=5)
    assert set(older) == set(bureau_read.CARD_FIELDS)
    assert [c["body"] for c in older["comments"]["nodes"]] == ["kept"]
    related = door_reads.linear_children(PARENT, relations=True)
    assert all(set(n) == set(bureau_read.CARD_FIELDS) | {"inverseRelations"} for n in related)


def test_linear_children_with_no_comments_says_a_thread_is_there(family_linear):
    """`comments=0`, the door's default: no comment is handed back, and a
    child that has some says so in `hasNextPage`, as the door's node does."""
    older, younger = door_reads.linear_children(PARENT)
    assert older["comments"]["nodes"] == [] and younger["comments"]["nodes"] == []
    assert older["comments"]["pageInfo"]["hasNextPage"] is True
    assert younger["comments"]["pageInfo"]["hasNextPage"] is False


def test_linear_children_reads_a_full_relation_page_to_the_end(family_linear):
    family_linear.world["DRE-11"] = full_card("DRE-11", "Queued", 30, blocked_by="DRE-1")
    family_linear.world["DRE-11"]["parent"] = {"identifier": PARENT,
                                               "state": {"name": "In Progress"}}
    got = {n["identifier"]: n for n in door_reads.linear_children(PARENT, relations=True)}
    rels = got["DRE-11"]["inverseRelations"]
    assert len(rels["nodes"]) == 31 and rels["pageInfo"]["hasNextPage"] is False
    assert rels["nodes"][-1]["issue"]["identifier"] == "DRE-1"


def test_linear_children_of_a_card_with_none_is_empty(family_linear):
    assert "DRE-4" in family_linear.world  # a card Linear holds, with no children
    assert door_reads.linear_children("DRE-4") == []
    assert len(family_linear.children_reads()) == 1


def test_linear_children_raises_for_a_card_linear_does_not_return(family_linear):
    """A card Linear answers `{"issue": null}` for — absent, trashed, another
    tenant's — has no children to read, and is never said to have none."""
    assert "DRE-404" not in family_linear.world
    with pytest.raises(linear_ops.LinearError,
                       match="DRE-404: Linear returned no card — its children cannot be read"):
        door_reads.linear_children("DRE-404")
    assert len(family_linear.children_reads()) == 1


@pytest.mark.parametrize("stuck", ["missing", "repeat"])
def test_linear_children_never_hands_back_a_part_as_the_whole(family_linear, monkeypatch,
                                                             stuck):
    real = family_linear._children

    def stuck_page(query, variables):
        got = real(query, variables)
        info = got["issue"]["children"]["pageInfo"]
        info["hasNextPage"] = True
        info["endCursor"] = None if stuck == "missing" else (variables.get("after") or "0")
        return got
    monkeypatch.setattr(family_linear, "_children", stuck_page)
    with pytest.raises(linear_ops.LinearError, match="claim another page"):
        door_reads.linear_children(PARENT)


# ── `linear_lane_history`: the lane moves, in Linear's order ────────────────


def test_linear_lane_history_keeps_only_the_lane_moves_in_linears_order(family_linear):
    family_linear.history["DRE-1"] = [
        entry("2026-10-03T00:00:00.000Z"),  # a label, not a lane move
        entry("2026-10-02T12:00:00.000Z", "In Review", "In Progress"),
        entry("2026-10-02T00:00:00.000Z"),
        entry("2026-10-01T12:00:00.000Z", "In Progress", "Queued"),
        entry("2026-09-30T12:00:00.000Z", "Queued"),
    ]
    [node] = door_reads.linear_lane_history(["DRE-1"])
    assert node == lane_history_node("DRE-1", MOVES)
    assert set(node) == set(bureau_read.LANE_HISTORY_FIELDS)
    assert node["history"]["pageInfo"] == {"hasNextPage": False, "endCursor": None}


def test_linear_lane_history_says_linears_page_continues(family_linear):
    family_linear.history["DRE-1"] = [entry(f"2026-10-01T00:00:{i:02d}.000Z",
                                            "Queued" if i % 2 else None) for i in range(9, -1, -1)]
    [node] = door_reads.linear_lane_history(["DRE-1"], first=4)
    assert family_linear.sent[-1][0].count("history(first: 4)") == 1
    assert node["history"]["pageInfo"]["hasNextPage"] is True
    assert len(node["history"]["nodes"]) == 2  # of the four entries read, two moved a lane


def test_linear_lane_history_answers_each_card_once_in_the_order_asked(family_linear):
    family_linear.history["DRE-2"] = [entry("2026-10-01T00:00:00.000Z", "Queued")]
    got = door_reads.linear_lane_history(["dre-2", "DRE-1", "DRE-2"])
    assert [n["identifier"] for n in got] == ["DRE-2", "DRE-1"]
    # one request for both, each once; Linear hands them back DRE-1 first
    assert [v["numbers"] for _q, v in family_linear.history_reads()] == [[2, 1]]


def test_linear_lane_history_reads_fifty_cards_in_one_request(family_linear):
    """The door serves 50 cards in one `/lane-history`; the copy asks Linear
    once for them, never once per card (one quota, shared by every run)."""
    fifty = [f"DRE-{n}" for n in range(149, 99, -1)]
    for ident in fifty:
        family_linear.world[ident] = card(ident, "Queued")
        family_linear.history[ident] = [entry("2026-10-01T00:00:00.000Z", "Queued")]
    got = door_reads.linear_lane_history(fifty)
    assert len(family_linear.history_reads()) == 1
    assert [n["identifier"] for n in got] == fifty
    assert all(len(n["history"]["nodes"]) == 1 for n in got)


#: The yardstick `reconcile.EPIC_RECORD_PAGE`'s own comment names:
#: `backlog_children`, 100 cards × a 50-comment window, live since DRE-2929 —
#: the one heavy query this repo KNOWS Linear answers.
KNOWN_ANSWERED_WEIGHT = 100 * 50


def _history_weight(query: str) -> int:
    """The nodes one sent history request could return, off the query's OWN
    `first:`/`last:` numbers — never restated, so a connection widened later
    raises it here: the `issues` page times what each card nests under it."""
    pages = [int(n) for n in re.findall(r"\b(?:first|last):\s*(\d+)", query)]
    assert len(pages) >= 2, query
    return pages[0] * sum(pages[1:])


@pytest.mark.parametrize("first", [1, 50, bureau_read.LANE_HISTORY_FIRST_MAX])
def test_a_lane_history_request_weighs_no_more_than_the_query_linear_answers(first,
                                                                            family_linear):
    """Linear prices a request on the nodes it could return, so the batch is
    sized off `first`; the door's whole 50 at the deepest `first` it takes
    stays inside the weight Linear is known to answer, and every card asked
    is still answered, in the order asked."""
    fifty = [f"DRE-{n}" for n in range(149, 99, -1)]
    for ident in fifty:
        family_linear.world[ident] = card(ident, "Queued")
        family_linear.history[ident] = [entry("2026-10-01T00:00:00.000Z", "Queued")]
    got = door_reads.linear_lane_history(fifty, first=first)
    reads = family_linear.history_reads()
    assert reads
    for query, _variables in reads:
        assert f"history(first: {first})" in query
        assert _history_weight(query) <= KNOWN_ANSWERED_WEIGHT, (
            f"one request could return {_history_weight(query)} nodes, over the "
            f"{KNOWN_ANSWERED_WEIGHT} backlog_children is known to be answered at")
    assert sorted(n for _q, v in reads for n in v["numbers"]) == list(range(100, 150))
    assert [n["identifier"] for n in got] == fifty


def test_a_deep_lane_history_of_fifty_cards_is_three_requests(family_linear):
    """At `first=250` a request carries 20 cards (20 × 250 = 5,000 nodes), so
    the door's 50 are three requests — never one per card."""
    fifty = [f"DRE-{n}" for n in range(100, 150)]
    for ident in fifty:
        family_linear.world[ident] = card(ident, "Queued")
    door_reads.linear_lane_history(fifty, first=bureau_read.LANE_HISTORY_FIRST_MAX)
    reads = family_linear.history_reads()
    assert [len(v["numbers"]) for _q, v in reads] == [20, 20, 10]
    assert all(re.search(r"issues\(first: 20,", q) for q, _v in reads)


def test_linear_lane_history_of_no_team_card_sends_nothing_and_names_no_read(
        family_linear, monkeypatch, capsys):
    """The copy reads `DRE` cards only: another team's identifier is a card
    it cannot read, so it raises without a request, and no `read-fallback:`
    line names a Linear read that is never sent."""
    monkeypatch.setenv("GITHUB_WORKFLOW", "Medic")
    monkeypatch.setenv("GITHUB_JOB", "classify")
    with pytest.raises(linear_ops.LinearError, match="OPS-1"):
        door_reads.linear_lane_history(["OPS-1"])
    assert family_linear.history_reads() == []
    assert fallback_lines(capsys.readouterr().err) == []


def test_linear_lane_history_reads_an_archived_card(family_linear):
    """`issue(id:)` answers an archived card, and the door holds one in its
    `Archived` lane; Linear's `issues` leaves one out unless asked."""
    family_linear.history["DRE-13"] = [entry("2026-09-04T00:00:00.000Z", "Done", "Queued")]
    [node] = door_reads.linear_lane_history(["DRE-13"])
    assert node["identifier"] == "DRE-13"
    assert node["history"]["nodes"][0]["toState"] == {"name": "Done"}


def test_linear_lane_history_raises_for_a_card_linear_does_not_return(family_linear):
    with pytest.raises(linear_ops.LinearError, match="DRE-404"):
        door_reads.linear_lane_history(["DRE-1", "DRE-404"])


def test_the_copys_lane_history_is_the_doors_for_a_card_of_lane_moves(door, family_linear):
    served = bureau_read.lane_history(["DRE-1"], max_age=120).nodes
    copied = door_reads.linear_lane_history(["DRE-1"])
    assert copied == served


def test_the_copys_children_are_the_doors_but_for_the_comment_cursor(door, family_linear):
    """The door's children with `Archived` left out, and the copy a reader
    falls back to, field for field. The one difference is the documented
    one: with `comments=0` a child with a thread is `hasNextPage: true` off
    both, with the door's cursor and with none off the copy."""
    served = door_reads.children(PARENT)
    copied = door_reads.linear_children(PARENT)
    assert [n["identifier"] for n in served] == ["DRE-12", "DRE-11"]
    for node in served:
        info = node["comments"]["pageInfo"]
        if info["hasNextPage"]:
            assert info["endCursor"] is not None
            info["endCursor"] = None
    assert all(n["comments"]["pageInfo"]["endCursor"] is None for n in copied)
    assert copied == served


# ── arguments are checked before anything is asked ──────────────────────────


BAD_DOOR_FIRST = {
    "children-blank": lambda: door_reads.children("  "),
    "children-comments-negative": lambda: door_reads.children(PARENT, comments=-1),
    "children-comments-past-max": lambda: door_reads.children(
        PARENT, comments=bureau_read.CHILDREN_COMMENTS_MAX + 1),
    "children-comments-bool": lambda: door_reads.children(PARENT, comments=True),
    "children-comments-all": lambda: door_reads.children(PARENT, comments="all"),
    "children-scope": lambda: door_reads.children(PARENT, scope="team"),
    "history-one-string": lambda: door_reads.lane_history("DRE-1"),
    "history-none": lambda: door_reads.lane_history([]),
    "history-too-many": lambda: door_reads.lane_history(
        [f"DRE-{n}" for n in range(1, bureau_read.LANE_HISTORY_IDS_MAX + 2)]),
    "history-first-zero": lambda: door_reads.lane_history(["DRE-1"], first=0),
    "history-first-past-max": lambda: door_reads.lane_history(
        ["DRE-1"], first=bureau_read.LANE_HISTORY_FIRST_MAX + 1),
    "history-first-bool": lambda: door_reads.lane_history(["DRE-1"], first=True),
    "history-scope": lambda: door_reads.lane_history(["DRE-1"], scope="team"),
}


@pytest.mark.parametrize("mode", ["on", "off", "shadow"])
@pytest.mark.parametrize("call", list(BAD_DOOR_FIRST.values()), ids=list(BAD_DOOR_FIRST))
def test_a_new_read_refuses_a_bad_argument_before_asking_anyone(call, mode, clean, no_linear,
                                                                monkeypatch, capsys):
    issuer, door = _door(monkeypatch, mode=mode)
    try:
        with pytest.raises(ValueError):
            call()
        assert door.requests == []
    finally:
        door.__exit__(None, None, None)
        issuer.__exit__(None, None, None)
    assert no_linear.sent == []
    assert fallback_lines(capsys.readouterr().err) == []


@pytest.mark.parametrize("call", [
    lambda: door_reads.linear_children(""),
    lambda: door_reads.linear_children(PARENT, comments=-1),
    lambda: door_reads.linear_children(PARENT, comments=bureau_read.CHILDREN_COMMENTS_MAX + 1),
    lambda: door_reads.linear_children(PARENT, comments="all"),
    lambda: door_reads.linear_lane_history("DRE-1"),
    lambda: door_reads.linear_lane_history([" "]),
    lambda: door_reads.linear_lane_history(["DRE-1"], first=0),
    lambda: door_reads.linear_lane_history(["DRE-1"],
                                           first=bureau_read.LANE_HISTORY_FIRST_MAX + 1),
], ids=["children-blank", "children-negative", "children-past-max", "children-all",
        "history-string", "history-blank", "history-zero", "history-past-max"])
def test_a_new_copy_refuses_an_argument_it_does_not_take(call, no_linear):
    with pytest.raises(ValueError):
        call()
    assert no_linear.sent == []


# ── no comment search ───────────────────────────────────────────────────────


def test_the_module_defines_no_comment_search_read_and_no_copy():
    """No reader in the epic moves onto comment search, so a copy of it would
    be a Linear read with no caller (DRE-9551 keeps both readers on Linear)."""
    public = {n for n, v in vars(door_reads).items()
              if inspect.isfunction(v) and v.__module__ == "door_reads"}
    assert not {n for n in public if "comment_search" in n or "comment-search" in n}
    code = "\n".join(inspect.getsource(v) for n, v in vars(door_reads).items()
                     if inspect.isfunction(v) and v.__module__ == "door_reads")
    assert "bureau_read.comment_search" not in code
    assert "COMMENT_SEARCH" not in code
