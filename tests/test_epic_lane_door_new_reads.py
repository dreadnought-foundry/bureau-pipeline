"""The epic cap's, the mid-epic discovery's, the Todo gate's and the
re-review watch's reads of an epic's children and a card's lane history move
onto the door's children and lane-history reads (DRE-9557).

Four read sites the first card of DRE-9299 marked `Moves onto the read door
under DRE-9557`:

* `epic_cap.read_epic` — the epic's own fields through `door_reads.cards`,
  its lane moves through `door_reads.lane_history([epic], first=250)` and its
  children's lanes through `door_reads.children`. A history the door says
  is longer than it served (`hasNextPage`) is kept and said on stderr: the
  copy's `history(first: 250)` is the newest 250 ENTRIES, so its moves are a
  subset of the door's and a second read could only lose the approval;
* `mid_epic.read_epic` — the epic's id, description and lane through
  `door_reads.cards`, its children through `door_reads.children` and its
  newest 50 lane moves through `door_reads.lane_history`. The growth record's
  write guard (DRE-6162) does NOT read through it: it re-reads the
  description LIVE, through `door_reads.linear_cards`, since a door answer
  may be two minutes old;
* `epic_todo_gate.lane_before_todo` — `door_reads.lane_history([card],
  first=50)`, the newest move into the lane;
* `rereview_watch._state_history` — the newest 250 lane moves, through
  `door_reads.lane_history([card], first=250)`; a longer history is kept and
  said on stderr, never read again through the copy.

The epic cap's whole-team reads (`epic_cap._paged` and the three queries it
pages) do not move and are not touched.

The door and the issuer are `tests/bureau_read_fakes.py`, on 127.0.0.1;
Linear is `FamilyLinear` (`tests/test_door_reads_new_reads.py`), which answers
the copies' queries from the same cards, or a transport that fails the test
when anything reaches it.
"""
from __future__ import annotations

import ast
import contextlib
import inspect
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")

import bureau_read  # noqa: E402
import check_linear_reads as clr  # noqa: E402
import epic_cap  # noqa: E402
import epic_todo_gate  # noqa: E402
import linear_ops  # noqa: E402
import mid_epic  # noqa: E402
import rereview_watch  # noqa: E402
import routing_verdict  # noqa: E402
from bureau_read_fakes import FakeDoor, FakeIssuer, card, door_env, lane_move  # noqa: E402
from test_door_reads import NoLinear, clean, fallback_lines, waits  # noqa: E402,F401
from test_door_reads_new_reads import FamilyLinear, entry  # noqa: E402

THIS_CARD = "DRE-9557"

#: The four rows DRE-9299's first card marked as moving under this card.
MOVED = ("epic_cap.read_epic", "mid_epic.read_epic",
         "epic_todo_gate.lane_before_todo", "rereview_watch._state_history")

MINE = "repo:bureau-pipeline"
EPIC = "DRE-30"
CARD = "DRE-40"
TODO = "Todo"


def world() -> dict:
    """An epic with three children, and a card sitting in the old start lane.
    Linear returns the children newest identifier first; the door and the
    copy oldest `createdAt` first: DRE-31, DRE-32, DRE-33."""
    return {c["identifier"]: c for c in (
        card(EPIC, "In Progress", labels=(MINE,), title="[EPIC] The epic", children=True,
             priority=2, created="2026-09-01T00:00:00.000Z", description="The epic's plan."),
        card("DRE-31", "Done", labels=(MINE,), parent=EPIC,
             created="2026-09-02T00:00:00.000Z"),
        card("DRE-32", "Queued", labels=(MINE,), parent=EPIC,
             created="2026-09-03T00:00:00.000Z"),
        card("DRE-33", "In Progress", labels=(MINE,), parent=EPIC,
             created="2026-09-04T00:00:00.000Z"),
        card(CARD, TODO, labels=(MINE,), title="[EPIC] Pushed into the old lane"),
    )}


#: The epic's lane moves, newest first, as the door serves them: green-lit,
#: approved, re-planned, green-lit and approved again.
EPIC_MOVES = [
    lane_move("2026-10-06T00:00:00.000Z", "In Progress", "Green Light"),
    lane_move("2026-10-05T00:00:00.000Z", "Green Light", "Planning"),
    lane_move("2026-10-04T00:00:00.000Z", "Planning", "In Progress"),
    lane_move("2026-10-03T00:00:00.000Z", "In Progress", "Green Light"),
    lane_move("2026-10-02T00:00:00.000Z", "Green Light", "Planning"),
    lane_move("2026-10-01T00:00:00.000Z", "Planning", "Intake"),
]
#: The card's lane moves: approved, then pushed into the old start lane; an
#: older drag from Green Light into it is history.
CARD_MOVES = [
    lane_move("2026-10-07T00:00:00.000Z", TODO, "In Progress"),
    lane_move("2026-10-02T00:00:00.000Z", "In Progress", "Green Light"),
    lane_move("2026-09-20T00:00:00.000Z", TODO, "Green Light"),
]
#: The approval the cap reads: the oldest entry into In Progress after the
#: newest into Planning. The green light mid-epic reads: the newest entry
#: into an active lane. Here they are the same move.
APPROVED = "2026-10-06T00:00:00.000Z"


def _linear_entries(moves) -> list:
    """`moves` as Linear's history holds them: every move, and a label change
    between each, which moved no lane."""
    out = []
    for m in moves:
        out.append(entry(m["createdAt"].replace("T00", "T01")))  # a label, not a move
        out.append(entry(m["createdAt"], m["toState"]["name"],
                         (m["fromState"] or {}).get("name")))
    return out


#: What `epic_cap.read_epic` hands its caller — exactly `EPIC_QUERY`'s
#: selection: the epic's identifier, title, priority, `createdAt` and lane,
#: its lane moves OLDEST first (as `history(last: 250)` answered), its
#: children's lanes, and its labels and newest comments, which rule 0 reads a
#: confirmed bug level off (DRE-10068).
WANT_CAP_EPIC = {
    "identifier": EPIC, "title": "[EPIC] The epic", "priority": 2,
    "createdAt": "2026-09-01T00:00:00.000Z", "state": {"name": "In Progress"},
    "history": {"nodes": [{"createdAt": m["createdAt"], "toState": m["toState"]}
                          for m in reversed(EPIC_MOVES)]},
    "children": {"nodes": [{"state": {"name": "Done"}}, {"state": {"name": "Queued"}},
                           {"state": {"name": "In Progress"}}]},
    "labels": {"nodes": [{"name": "repo:bureau-pipeline"}]},
    "comments": {"nodes": [], "pageInfo": {"hasNextPage": False, "endCursor": None}},
}
#: What `mid_epic.read_epic` hands its caller — exactly `_EPIC_QUERY`'s
#: selection: id, identifier, description and lane, its children's
#: identifiers, `createdAt` and lanes, and its lane moves NEWEST first.
WANT_MID_EPIC = {
    "id": f"uuid-{EPIC}", "identifier": EPIC, "description": "The epic's plan.",
    "state": {"name": "In Progress"},
    "children": {"nodes": [
        {"identifier": "DRE-31", "createdAt": "2026-09-02T00:00:00.000Z",
         "state": {"name": "Done"}},
        {"identifier": "DRE-32", "createdAt": "2026-09-03T00:00:00.000Z",
         "state": {"name": "Queued"}},
        {"identifier": "DRE-33", "createdAt": "2026-09-04T00:00:00.000Z",
         "state": {"name": "In Progress"}}]},
    "history": {"nodes": [{"createdAt": m["createdAt"], "toState": m["toState"]}
                          for m in EPIC_MOVES]},
}
#: What `rereview_watch._state_history` hands its caller: every lane move,
#: newest first.
WANT_STATE_HISTORY = [{"at": m["createdAt"], "from": (m["fromState"] or {}).get("name"),
                       "to": m["toState"]["name"]} for m in EPIC_MOVES]


# ── the fakes ───────────────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def _reset(clean, monkeypatch):
    monkeypatch.setattr(epic_todo_gate, "TODO", TODO)
    linear_ops.reset_pass_cache()
    yield
    linear_ops.reset_pass_cache()


@pytest.fixture
def no_linear(monkeypatch):
    fake = NoLinear()
    monkeypatch.setattr(linear_ops, "gql", fake.gql)
    monkeypatch.setattr(linear_ops, "gql_paged", fake.gql_paged)
    return fake


def _family() -> FamilyLinear:
    fake = FamilyLinear(world())
    fake.archived = {}
    fake.history[EPIC] = _linear_entries(EPIC_MOVES)
    fake.history[CARD] = _linear_entries(CARD_MOVES)
    return fake


@pytest.fixture
def linear(monkeypatch):
    """Linear, answering the copies from the same cards."""
    fake = _family()
    monkeypatch.setattr(linear_ops, "gql", fake.gql)
    monkeypatch.setattr(linear_ops, "gql_paged", NoLinear().gql_paged)
    return fake


@contextlib.contextmanager
def door_at(monkeypatch, mode="on"):
    with FakeIssuer() as issuer, FakeDoor(world()) as door:
        door.lane_history = {EPIC: list(EPIC_MOVES), CARD: list(CARD_MOVES)}
        for key, value in door_env(door_url=door.url, issuer=issuer, mode=mode).items():
            monkeypatch.setenv(key, value)
        yield door


def _unknown(door: FakeDoor, endpoint: str, reason: str) -> None:
    door.routes[endpoint] = door.unknown(reason)


def _children_asked(door) -> list:
    return [(r["path"].split("/")[-2], r["query"]["scope"]) for r in door.asked("/children")]


def _history_asked(door) -> list:
    return [(r["query"]["ids"], r["query"]["first"], r["query"]["scope"])
            for r in door.asked("/lane-history")]


#: Each moved function, called the way its callers call it.
def _cap():
    return epic_cap.read_epic(EPIC)


def _mid():
    return mid_epic.read_epic(linear_ops, EPIC)


def _gate():
    return epic_todo_gate.lane_before_todo(linear_ops, CARD)


def _watch():
    return rereview_watch._state_history(EPIC)


READS = {"epic_cap.read_epic": (_cap, WANT_CAP_EPIC),
         "mid_epic.read_epic": (_mid, WANT_MID_EPIC),
         "epic_todo_gate.lane_before_todo": (_gate, "In Progress"),
         "rereview_watch._state_history": (_watch, WANT_STATE_HISTORY)}


# ── 1. the ledger and the scan ─────────────────────────────────────────────


def _rows(text: str | None = None) -> dict:
    if text is None:
        text = (ROOT / clr.LEDGER).read_text(encoding="utf-8")
    return {row["caller"]: row for row in json.loads(text)["reads"]}


def test_none_of_the_four_sends_linear_a_read_and_their_rows_are_gone():
    sites = clr.scan(ROOT)
    rows = _rows()
    for caller in MOVED:
        assert caller not in sites, caller
        assert caller not in rows, caller
    assert not [c for c, row in rows.items()
                if f"Moves onto the read door under {THIS_CARD}" in row["reason"]]


def _git(*args) -> str | None:
    try:
        return subprocess.run(["git", "-C", str(ROOT), *args], check=True,
                              capture_output=True, text=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return None


def _at_base(path: str) -> str:
    """`path` at the merge base with `origin/main`: what `main` held before
    this card. These guards hold this card's own diff to what it may touch:
    once the card is on the base (`epic_cap.EPIC_QUERY` gone from it) there is
    no diff of its left to guard, and a later card — DRE-7162 rewrites the
    whole-team queries' team filter — changes those lines under its own card,
    so the guard stands down rather than holding them still for ever."""
    base = (_git("merge-base", "HEAD", "origin/main") or "").strip()
    before = _git("show", f"{base}:{path}") if base else None
    card_before = _git("show", f"{base}:scripts/epic_cap.py") if base else None
    if before is None or card_before is None:
        if os.environ.get("BUREAU_REQUIRE_GIT_HISTORY"):
            pytest.fail(f"no git history for {path}, and this job requires it")
        pytest.skip(f"no git history for {path} (a shallow checkout)")
    if "\nEPIC_QUERY = " not in card_before:
        pytest.skip(f"{THIS_CARD} is on the base already: no diff of its own to guard")
    return before


def _top_level(source: str, name: str) -> str:
    """The source text of the module-level assignment or function `name`."""
    tree = ast.parse(source)
    for node in tree.body:
        targets = ([t.id for t in node.targets if isinstance(t, ast.Name)]
                   if isinstance(node, ast.Assign) else
                   [node.name] if isinstance(node, ast.FunctionDef) else [])
        if name in targets:
            return ast.get_source_segment(source, node)
    raise AssertionError(f"{name} is not defined at the top of the module")


def test_the_whole_team_reads_are_byte_for_byte_as_on_main():
    """`_paged` and the three queries it pages read the whole team's board,
    which the door refuses this repo: they do not move, and nothing here
    touches them (DRE-7162 owns their team filter)."""
    before = _at_base("scripts/epic_cap.py")
    now = (ROOT / "scripts" / "epic_cap.py").read_text(encoding="utf-8")
    for name in ("_paged", "IN_MOTION_QUERY", "WAITING_QUERY", "LABELED_QUERY"):
        assert _top_level(now, name) == _top_level(before, name), name
    assert inspect.getsource(epic_cap._paged) == _top_level(before, "_paged") + "\n"


def test_the_paged_row_is_unchanged_and_still_found():
    before = _rows(_at_base(str(clr.LEDGER)))
    assert _rows()["epic_cap._paged"] == before["epic_cap._paged"]
    assert _rows()["epic_cap._paged"]["class"] == "kept"
    assert "epic_cap._paged" in clr.scan(ROOT)


def test_every_other_row_is_unchanged():
    before = _rows(_at_base(str(clr.LEDGER)))
    now = _rows()
    assert set(before) - set(now) == set(MOVED)
    for caller, row in now.items():
        assert before.get(caller) == row, caller


def test_no_query_constant_of_a_moved_read_is_left():
    assert not hasattr(epic_cap, "EPIC_QUERY")
    assert not hasattr(mid_epic, "_EPIC_QUERY")
    assert not hasattr(rereview_watch, "_HISTORY_QUERY")


def test_no_docstring_still_says_the_read_is_linears_own():
    for doc in (epic_cap.read_epic.__doc__, mid_epic.read_epic.__doc__,
                epic_todo_gate.lane_before_todo.__doc__,
                rereview_watch._state_history.__doc__):
        flat = " ".join((doc or "").split())
        assert "door_reads" in flat
        assert "The epic as Linear has it" not in flat
        assert "one single-issue read" not in flat


# ── 2. mode on, the door answering: no Linear request ──────────────────────


@pytest.mark.parametrize("name", list(READS))
def test_mode_on_the_door_answers_and_linear_is_not_asked(monkeypatch, no_linear, capsys,
                                                          name):
    read, want = READS[name]
    with door_at(monkeypatch):
        got = read()
    assert no_linear.sent == []
    assert got == want
    assert fallback_lines(capsys.readouterr().err) == []


@pytest.mark.parametrize("name", list(READS))
def test_the_door_answer_is_what_the_linear_copy_gives(monkeypatch, linear, name):
    read, want = READS[name]
    with door_at(monkeypatch):
        door_answer = read()
    assert linear.sent == []
    bureau_read.reset_for_tests()
    monkeypatch.setenv("BUREAU_READ", "off")
    assert read() == door_answer == want
    assert linear.sent


def test_the_cap_asks_the_door_for_250_moves_and_the_children_at_repo_scope(
        monkeypatch, no_linear):
    with door_at(monkeypatch) as door:
        epic = epic_cap.read_epic(EPIC)
        assert _history_asked(door) == [(EPIC, "250", "repo")]
        assert _children_asked(door) == [(EPIC, "repo")]
        assert door.asked("/children")[0]["query"]["relations"] == "0"
    assert epic_cap.approval_time(epic) == APPROVED
    assert not epic_cap.approval_fell_back(epic)
    assert epic_cap.activated_before(epic)


def test_mid_epic_asks_the_door_for_50_moves_and_reads_the_green_light(monkeypatch,
                                                                     no_linear):
    with door_at(monkeypatch) as door:
        assert mid_epic.last_green_light(linear_ops, EPIC) == APPROVED
        assert _history_asked(door) == [(EPIC, "50", "repo")]
        assert _children_asked(door) == [(EPIC, "repo")]
    assert no_linear.sent == []


def test_the_gate_asks_the_door_for_its_newest_50_moves(monkeypatch, no_linear):
    with door_at(monkeypatch) as door:
        assert epic_todo_gate.lane_before_todo(linear_ops, CARD) == "In Progress"
        assert _history_asked(door) == [(CARD, "50", "repo")]
    assert no_linear.sent == []


def test_the_watch_asks_the_door_for_250_moves(monkeypatch, no_linear):
    with door_at(monkeypatch) as door:
        moves = rereview_watch._state_history(EPIC)
        assert _history_asked(door) == [(EPIC, "250", "repo")]
    assert rereview_watch.lane_at(moves, "2026-10-04T12:00:00Z", "In Progress") == "Planning"
    assert no_linear.sent == []


def test_an_archived_child_is_left_out_as_linears_children_left_it(monkeypatch, no_linear):
    extra = card("DRE-34", "Archived", labels=(MINE,), parent=EPIC,
                 created="2026-09-05T00:00:00.000Z")
    with FakeIssuer() as issuer, FakeDoor({**world(), "DRE-34": extra}) as door:
        door.lane_history = {EPIC: list(EPIC_MOVES)}
        for key, value in door_env(door_url=door.url, issuer=issuer).items():
            monkeypatch.setenv(key, value)
        cap = epic_cap.read_epic(EPIC)
        mid = mid_epic.read_epic(linear_ops, EPIC)
    assert cap["children"] == WANT_CAP_EPIC["children"]
    assert mid["children"] == WANT_MID_EPIC["children"]
    assert no_linear.sent == []


# ── 3. mode on, the door UNKNOWN: the copy, named once ─────────────────────


@pytest.mark.parametrize("name,endpoint,reason", [
    ("epic_cap.read_epic", "lane-history", "history-unproved"),
    ("epic_cap.read_epic", "children", "children-unproved"),
    ("epic_cap.read_epic", "cards", "relations-unproved"),
    ("mid_epic.read_epic", "lane-history", "history-unproved"),
    ("mid_epic.read_epic", "children", "children-unproved"),
    ("mid_epic.read_epic", "cards", "relations-unproved"),
    ("epic_todo_gate.lane_before_todo", "lane-history", "history-unproved"),
    ("rereview_watch._state_history", "lane-history", "history-unproved"),
])
def test_an_unknown_door_read_reads_its_copy_named_once(monkeypatch, linear, capsys,
                                                        name, endpoint, reason):
    read, want = READS[name]
    with door_at(monkeypatch) as door:
        _unknown(door, endpoint, reason)
        got = read()
    assert got == want
    assert len(linear.sent) == 1
    read_name = {"lane-history": "lane-history", "children": "children",
                 "cards": "cards"}[endpoint]
    (line,) = fallback_lines(capsys.readouterr().err)
    assert f"read={read_name}" in line and f"reason={reason}" in line


# ── 4. the long history: the door's newest moves, kept ─────────────────────


#: 260 lane moves, newest first: green-lit and approved on 2026-10-06
#: (`LONG_APPROVED`), after a re-plan on 2026-10-05, and shunted between In
#: Review and Done 249 times since — the door serves the newest 250.
LONG_APPROVED = "2026-10-06T00:00:00.000Z"
LONG_MOVES = (
    [lane_move(f"2026-11-{1 + i // 10:02d}T{i % 10:02d}:00:00.000Z",
               "Done" if i % 2 else "In Review",
               "In Review" if i % 2 else "Done")
     for i in reversed(range(249))]
    + [lane_move(LONG_APPROVED, "In Progress", "Green Light"),
       lane_move("2026-10-05T00:00:00.000Z", "Green Light", "Planning"),
       lane_move("2026-10-04T00:00:00.000Z", "Planning", "In Progress"),
       lane_move("2026-10-03T00:00:00.000Z", "In Progress", "Green Light"),
       lane_move("2026-10-02T00:00:00.000Z", "Green Light", "Planning"),
       lane_move("2026-10-01T00:00:00.000Z", "Planning", "Intake")]
)


def _long_linear(monkeypatch) -> FamilyLinear:
    """Linear holding `LONG_MOVES` with a label change between each move, so
    its newest 250 entries hold only 125 of them."""
    fake = _family()
    fake.history[EPIC] = [e for m in LONG_MOVES for e in (
        entry(m["createdAt"].replace("T0", "T1", 1)),
        entry(m["createdAt"], m["toState"]["name"], (m["fromState"] or {}).get("name")))]
    monkeypatch.setattr(linear_ops, "gql", fake.gql)
    monkeypatch.setattr(linear_ops, "gql_paged", NoLinear().gql_paged)
    return fake


def test_no_history_incomplete_re_read_is_left():
    """The copy cannot reach further back than the door, so there is no
    second read to name (the critic's finding on PR #1640)."""
    assert not hasattr(epic_cap, "HISTORY_INCOMPLETE")
    assert not hasattr(rereview_watch, "HISTORY_INCOMPLETE")


def test_the_cap_keeps_the_doors_newest_moves_of_a_long_history(monkeypatch, capsys):
    """An epic that made 260 moves: the door serves the newest 250 and says
    there are more. They hold the approval; the copy's newest 250 ENTRIES
    hold 125 moves and not it. So the door's answer is kept, Linear is not
    asked, and the approval is the real one, not the epic's `createdAt`."""
    linear = _long_linear(monkeypatch)
    with door_at(monkeypatch) as door:
        door.lane_history = {EPIC: list(LONG_MOVES)}
        epic = epic_cap.read_epic(EPIC)
    assert epic_cap.approval_time(epic) == LONG_APPROVED
    assert not epic_cap.approval_fell_back(epic)
    assert len(epic["history"]["nodes"]) == 250
    assert linear.sent == []
    err = capsys.readouterr().err
    assert fallback_lines(err) == []
    assert f"epic-cap: {EPIC} made more lane moves than the 250 read" in err


def test_the_watch_keeps_the_doors_newest_moves_of_a_long_history(monkeypatch, capsys):
    linear = _long_linear(monkeypatch)
    with door_at(monkeypatch) as door:
        door.lane_history = {EPIC: list(LONG_MOVES)}
        moves = rereview_watch._state_history(EPIC)
    assert moves == [{"at": m["createdAt"], "from": (m["fromState"] or {}).get("name"),
                      "to": m["toState"]["name"]} for m in LONG_MOVES[:250]]
    assert rereview_watch.lane_at(moves, "2026-10-06T12:00:00Z", "Done") == "In Progress"
    assert linear.sent == []
    err = capsys.readouterr().err
    assert fallback_lines(err) == []
    assert f"rereview-missing: {EPIC} made more lane moves than the 250 read" in err


def test_the_cap_reads_the_green_light_off_the_door_alone_when_the_history_is_whole(
        monkeypatch, no_linear, capsys):
    with door_at(monkeypatch):
        epic = epic_cap.read_epic(EPIC)
    assert epic_cap.approval_time(epic) == APPROVED
    assert no_linear.sent == []
    assert fallback_lines(capsys.readouterr().err) == []


def test_a_copy_that_is_short_too_is_said_on_stderr(monkeypatch, linear, capsys):
    monkeypatch.setenv("BUREAU_READ", "off")
    linear.history[EPIC] = _linear_entries(EPIC_MOVES) * 30
    moves = rereview_watch._state_history(EPIC)
    assert len(moves) == 125  # 250 entries, half of them label changes
    err = capsys.readouterr().err
    assert f"{EPIC} made more lane moves than the 125 read" in err
    assert fallback_lines(err) == []


def test_the_newest_reads_take_a_short_answer_as_their_newest_moves(monkeypatch, no_linear,
                                                                    capsys):
    """The green light and the lane before Todo are each the NEWEST move of a
    kind: a history with more moves than were served still holds it, so
    nothing is named or re-read."""
    with door_at(monkeypatch) as door:
        door.lane_history = {EPIC: list(EPIC_MOVES) * 20, CARD: list(CARD_MOVES) * 20}
        assert mid_epic.last_green_light(linear_ops, EPIC) == APPROVED
        assert epic_todo_gate.lane_before_todo(linear_ops, CARD) == "In Progress"
    assert no_linear.sent == []
    assert fallback_lines(capsys.readouterr().err) == []


# ── 5. linear-hold: skipped as today, and Linear is not asked ──────────────


@pytest.mark.parametrize("endpoint", ["cards", "children", "lane-history"])
def test_a_held_cap_read_raises_and_asks_linear_nothing(monkeypatch, no_linear, endpoint):
    with door_at(monkeypatch) as door:
        _unknown(door, endpoint, bureau_read.LINEAR_HOLD)
        with pytest.raises(bureau_read.ReadUnknown) as held:
            epic_cap.read_epic(EPIC)
    assert held.value.skip
    assert no_linear.sent == []


def test_a_held_cap_read_holds_the_approval_as_an_unread_one(monkeypatch, no_linear,
                                                             tmp_path, capsys):
    """`decide` holds an approval it could not read (exit 3, the unread
    receipt), as it does when Linear cannot be read — and asks Linear nothing."""
    monkeypatch.setattr(epic_cap, "fleet_state", lambda: {
        "cap": 15, "count_rollup_parents": False, "in_motion": [], "waiting": []})
    receipt = tmp_path / "receipt.md"
    with door_at(monkeypatch) as door:
        _unknown(door, "lane-history", bureau_read.LINEAR_HOLD)
        status = epic_cap.main(["decide", "--epic", EPIC, "--receipt-file", str(receipt)])
    assert status == 3
    assert receipt.read_text(encoding="utf-8").startswith(f"⏸️ {epic_cap.QUEUED_TAG}:")
    err = capsys.readouterr().err
    assert "read-door: skipped" in err and EPIC in err
    assert no_linear.sent == []


@pytest.mark.parametrize("endpoint", ["cards", "children", "lane-history"])
def test_a_held_mid_epic_read_raises_and_the_green_light_abstains(monkeypatch, no_linear,
                                                                  endpoint):
    with door_at(monkeypatch) as door:
        _unknown(door, endpoint, bureau_read.LINEAR_HOLD)
        with pytest.raises(bureau_read.ReadUnknown) as held:
            mid_epic.read_epic(linear_ops, EPIC)
        assert mid_epic.last_green_light(linear_ops, EPIC) is None
    assert held.value.skip
    assert no_linear.sent == []


def test_a_held_gate_read_is_unreadable_and_asks_linear_nothing(monkeypatch, no_linear):
    with door_at(monkeypatch) as door:
        _unknown(door, "lane-history", bureau_read.LINEAR_HOLD)
        assert epic_todo_gate.lane_before_todo(linear_ops, CARD) is None
    assert no_linear.sent == []


def test_a_held_watch_read_raises_and_the_lane_moves_are_unknown(monkeypatch, no_linear):
    with door_at(monkeypatch) as door:
        _unknown(door, "lane-history", bureau_read.LINEAR_HOLD)
        with pytest.raises(bureau_read.ReadUnknown) as held:
            rereview_watch._state_history(EPIC)
        assert routing_verdict.lane_moves(EPIC) is None
    assert held.value.skip
    assert no_linear.sent == []


# ── 6. mode off: the copies, and no line ───────────────────────────────────


@pytest.mark.parametrize("name", list(READS))
def test_mode_off_reads_the_copy_with_no_line(monkeypatch, linear, capsys, name):
    monkeypatch.setenv("BUREAU_READ", "off")
    read, want = READS[name]
    assert read() == want
    assert linear.sent
    assert fallback_lines(capsys.readouterr().err) == []


def test_mode_off_cap_with_a_short_copy_reads_it_once(monkeypatch, linear, capsys):
    """In `off` the history is the copy's already: a short one is not read
    again, and no line is printed."""
    monkeypatch.setenv("BUREAU_READ", "off")
    linear.history[EPIC] = _linear_entries(EPIC_MOVES) * 30
    epic_cap.read_epic(EPIC)
    assert len(linear.history_reads()) == 1
    assert fallback_lines(capsys.readouterr().err) == []


def test_the_watch_reads_the_copy_through_the_gql_it_is_handed(monkeypatch, no_linear,
                                                               capsys):
    """The hygiene agent hands its own counted, read-only `gql` (DRE-8862):
    the copy is read through it, never through `linear_ops.gql`."""
    monkeypatch.setenv("BUREAU_READ", "off")
    handed = _family()
    assert rereview_watch._state_history(EPIC, gql=handed.gql) == WANT_STATE_HISTORY
    assert routing_verdict.lane_moves(EPIC, gql=handed.gql) == WANT_STATE_HISTORY
    assert len(handed.history_reads()) == 2
    assert no_linear.sent == []


# ── 7. the growth record's write guard reads Linear live (DRE-6162) ────────


GUARDED = "The epic's plan.\n<!-- growth -->\nDRE-100"
#: The description another writer left in Linear after the door's answer was
#: taken: one more record line.
MOVED_ON = GUARDED + "\nDRE-101 (the other writer's)"


def _guard_world(description: str) -> dict:
    return {c["identifier"]: c for c in (
        card(EPIC, "In Progress", labels=(MINE,), title="[EPIC] The epic", children=True,
             priority=2, created="2026-09-01T00:00:00.000Z", description=description),
    )}


def _guarded_write(monkeypatch, *, door_has: str, linear_has: str):
    """`mid_epic._write_unless_moved` for a record built from `door_has`, the
    door answering `door_has` 119 seconds old — inside
    `bureau_read.CHILDREN_MAX_AGE` — and Linear holding `linear_has`."""
    assert 119.0 < bureau_read.CHILDREN_MAX_AGE
    linear = FamilyLinear(_guard_world(linear_has))
    linear.archived = {}
    wrote: list = []
    monkeypatch.setattr(linear_ops, "gql", linear.gql)
    monkeypatch.setattr(linear_ops, "gql_paged", NoLinear().gql_paged)
    monkeypatch.setattr(linear_ops, "set_description",
                        lambda ident, body: wrote.append((ident, body)))
    with FakeIssuer() as issuer, FakeDoor(_guard_world(door_has), age=119.0) as door:
        door.lane_history = {EPIC: []}
        for key, value in door_env(door_url=door.url, issuer=issuer).items():
            monkeypatch.setenv(key, value)
        built = {"description": mid_epic.read_epic(linear_ops, EPIC)["description"],
                 "merged": "MY OWN BLOCK ONLY"}
        moved = mid_epic._write_unless_moved(linear_ops, EPIC, built)
    return moved, wrote, linear


def test_the_guard_sees_a_description_the_door_has_not_caught_up_with(monkeypatch):
    """The door's answer is 119 seconds old and another writer has added a
    record line since: the guard must say the description moved, hand back
    Linear's, and write nothing — the DRE-6162 erasure, exactly."""
    moved, wrote, linear = _guarded_write(monkeypatch, door_has=GUARDED, linear_has=MOVED_ON)
    assert wrote == []
    assert moved is not None
    assert moved["description"] == MOVED_ON
    assert any("$numbers" in q and "history(" not in q for q, _ in linear.sent)


def test_the_guard_writes_when_linear_still_holds_what_the_record_was_built_from(
        monkeypatch):
    moved, wrote, linear = _guarded_write(monkeypatch, door_has=GUARDED, linear_has=GUARDED)
    assert moved is None
    assert wrote == [(EPIC, "MY OWN BLOCK ONLY")]
    # The guard's one read is Linear's own card read, live; the record itself
    # came off the door.
    assert len(linear.sent) == 1
