"""The critic score's, the readiness light's, the merge-sweep gate's and the
card check's reads of a card's children move onto the door's children read
(DRE-9558), and no `move` row is left on the ledger.

Four read sites the first card of DRE-9299 marked `Moves onto the read door
under DRE-9558`:

* `critic_score.read_card` — the card's identifier, title, description and
  labels through `door_reads.cards`, and, when its node shows children, the
  children through `door_reads.children`, so `has_children` counts only what
  Linear's `children { … }` counted (archived children left out). A card read
  has no phase to skip: a `linear-hold` is named and the copy is read, as
  `linear_ops.card_via_door` reads it (DRE-9565);
* `groom_readiness.read_epics` — each named In Progress epic's own fields
  through `door_reads.cards` and its children through `door_reads.children`,
  rebuilt into `epic_cap.IN_MOTION_NODE`'s shape. A `linear-hold` leaves the
  epic `unread`, as the light read leaves a named card;
* `merge_sweep_gate.decide` — the merged card through `door_reads.cards`'
  door or its copy, the cards it blocks through `door_reads.dependents`' door
  or its copy, and its open parent's children through `door_reads.children`;
  `finished_an_epic` decides `close-epics` on those children, from the door
  as from Linear. A `linear-hold` runs no pass and asks Linear nothing;
* `validate_card.cmd_check_children` — the epic's children through
  `door_reads.children`. A `linear-hold` fails the check, unread, and asks
  Linear nothing.

`planner_allowance.held_line` does not move: its row stays `kept` on
DRE-9551, and its module is not touched.

The door and the issuer are `tests/bureau_read_fakes.py`, on 127.0.0.1;
Linear is `FamilyLinear` (`tests/test_door_reads_new_reads.py`), which answers
the copies' queries from the same cards, or a transport that fails the test
when anything reaches it.
"""
from __future__ import annotations

import contextlib
import io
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
import critic_score  # noqa: E402
import door_reads  # noqa: E402
import groom_readiness  # noqa: E402
import linear_ops  # noqa: E402
import merge_sweep_gate  # noqa: E402
import validate_card  # noqa: E402
from bureau_read_fakes import FakeDoor, FakeIssuer, card, door_env  # noqa: E402
from test_door_reads import NoLinear, clean, fallback_lines, waits  # noqa: E402,F401
from test_door_reads_new_reads import FamilyLinear  # noqa: E402

THIS_CARD = "DRE-9558"

#: The four rows DRE-9299's first card marked as moving under this card.
MOVED = ("critic_score.read_card", "groom_readiness.read_epics",
         "merge_sweep_gate.decide", "validate_card.cmd_check_children")

PLANNER_ROW = "planner_allowance.held_line"

MINE = "repo:bureau-pipeline"
ROLE = "agent:engineer"
EPIC = "DRE-60"
MERGED = "DRE-63"
DEPENDENT = "DRE-64"
PLAIN = "DRE-70"
BODY = "**Repo:** bureau-pipeline\n\n# Card\n- [ ] do it"

PROMOTE, CLOSE = merge_sweep_gate.PROMOTE, merge_sweep_gate.CLOSE_EPICS


def world(*, merged="Done", siblings=("Done", "Canceled"), parent_lane="In Progress") -> dict:
    """An epic with children: the merged card, its siblings in `siblings`
    (oldest first), and a Queued card the merged card blocks. Linear returns
    the children newest identifier first; the door and the copy oldest
    `createdAt` first."""
    kids = [card(f"DRE-{61 + i}", lane, labels=(MINE, ROLE), parent=EPIC,
                 parent_lane=parent_lane, title=f"A child {i}", description=BODY,
                 created=f"2026-09-0{2 + i}T00:00:00.000Z")
            for i, lane in enumerate(siblings)]
    return {c["identifier"]: c for c in (
        card(EPIC, parent_lane, labels=(MINE, "agent:planner"), title="[EPIC] The epic",
             children=True, priority=2, created="2026-09-01T00:00:00.000Z",
             description="The epic's plan."),
        *kids,
        card(MERGED, merged, labels=(MINE, ROLE), parent=EPIC, parent_lane=parent_lane,
             title="The merged card", description=BODY, created="2026-09-05T00:00:00.000Z"),
        card(DEPENDENT, "Queued", labels=(MINE, ROLE), title="Waits on the merge",
             description=BODY, blockers=((MERGED, merged),),
             created="2026-09-06T00:00:00.000Z"),
        card(PLAIN, "Intake", labels=(MINE, ROLE), title="A card with no children",
             description="A long body " * 60, created="2026-09-07T00:00:00.000Z"),
    )}


#: What `critic_score.read_card` hands its caller for the epic: exactly what
#: `CARD_QUERY` gave it.
WANT_CRITIC = {
    "identifier": EPIC, "title": "[EPIC] The epic", "description": "The epic's plan.",
    "labels": [MINE, "agent:planner"], "has_children": True,
    "read": critic_score.FULL_READ,
}
WANT_CRITIC_PLAIN = {
    "identifier": PLAIN, "title": "A card with no children",
    "description": "A long body " * 60, "labels": [MINE, ROLE], "has_children": False,
    "read": critic_score.FULL_READ,
}


def _child(ident, title, lane) -> dict:
    return {"identifier": ident, "title": title, "state": {"name": lane},
            "labels": {"nodes": [{"name": MINE}, {"name": ROLE}],
                       "pageInfo": {"hasNextPage": False}},
            "children": {"nodes": []}}


#: What `groom_readiness.read_epics` hands its caller for the epic: exactly
#: `EPIC_QUERY`'s selection, `epic_cap.IN_MOTION_NODE`.
WANT_GROOM = {EPIC: {
    "identifier": EPIC, "title": "[EPIC] The epic", "priority": 2,
    "createdAt": "2026-09-01T00:00:00.000Z", "state": {"name": "In Progress"},
    "children": {"pageInfo": {"hasNextPage": False}, "nodes": [
        _child("DRE-61", "A child 0", "Done"),
        _child("DRE-62", "A child 1", "Canceled"),
        _child(MERGED, "The merged card", "Done")]},
}}

WANT_CHECK = f"✅ all 3 child card(s) of {EPIC} are valid\n"

#: The light record `read_named` hands `read_epics` for the epic.
LIGHT = {EPIC: {"identifier": EPIC, "title": "[EPIC] The epic",
                "state": {"name": "In Progress"}, "children": {"nodes": [{"id": "kid"}]}}}


# ── the fakes ───────────────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def _reset(clean, monkeypatch):
    for name in ("BUREAU_READ_CARD_MAX_AGE", "BUREAU_READ_CARD_SEEN_AFTER", "RUNNER_TEMP"):
        monkeypatch.delenv(name, raising=False)
    linear_ops.reset_pass_cache()
    yield
    linear_ops.reset_pass_cache()


@pytest.fixture
def no_linear(monkeypatch):
    fake = NoLinear()
    monkeypatch.setattr(linear_ops, "gql", fake.gql)
    monkeypatch.setattr(linear_ops, "gql_paged", fake.gql_paged)
    return fake


def _family(cards: dict | None = None) -> FamilyLinear:
    fake = FamilyLinear(cards if cards is not None else world())
    fake.archived = {}
    return fake


@pytest.fixture
def linear(monkeypatch):
    """Linear, answering the copies from the same cards."""
    fake = _family()
    monkeypatch.setattr(linear_ops, "gql", fake.gql)
    monkeypatch.setattr(linear_ops, "gql_paged", NoLinear().gql_paged)
    return fake


@contextlib.contextmanager
def door_at(monkeypatch, mode="on", cards: dict | None = None):
    with FakeIssuer() as issuer, FakeDoor(cards if cards is not None else world()) as door:
        for key, value in door_env(door_url=door.url, issuer=issuer, mode=mode).items():
            monkeypatch.setenv(key, value)
        monkeypatch.setenv("BUREAU_READ_CARD_MAX_AGE", "60")
        yield door


def _unknown(door: FakeDoor, endpoint: str, reason: str) -> None:
    door.routes[endpoint] = door.unknown(reason)


def _children_asked(door) -> list:
    return [(r["path"].split("/")[-2], r["query"]["scope"]) for r in door.asked("/children")]


#: Each moved function, called the way its callers call it.
def _critic():
    return critic_score.read_card(linear_ops, EPIC)


def _groom():
    return groom_readiness.read_epics(linear_ops, dict(LIGHT))


def _gate():
    return merge_sweep_gate.decide(MERGED)


def _check():
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        validate_card.cmd_check_children(EPIC)
    return out.getvalue()


READS = {"critic_score.read_card": (_critic, WANT_CRITIC),
         "groom_readiness.read_epics": (_groom, WANT_GROOM),
         "merge_sweep_gate.decide": (_gate, [PROMOTE, CLOSE]),
         "validate_card.cmd_check_children": (_check, WANT_CHECK)}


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


def test_no_row_of_the_ledger_is_marked_move():
    assert [c for c, row in _rows().items() if row["class"] == "move"] == []


def test_the_planner_allowance_row_is_still_kept_on_dre_9551():
    row = _rows()[PLANNER_ROW]
    assert (row["class"], row["card"]) == ("kept", "DRE-9551")
    assert PLANNER_ROW in clr.scan(ROOT)


def _git(*args) -> str | None:
    try:
        return subprocess.run(["git", "-C", str(ROOT), *args], check=True,
                              capture_output=True, text=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return None


def _at_base(path: str) -> str:
    """`path` at the merge base with `origin/main`: what `main` held before
    this card. Once the card is on the base (`merge_sweep_gate.QUERY` gone
    from it) there is no diff of its own left to guard, and the guard stands
    down rather than holding the ledger still for every later card."""
    base = (_git("merge-base", "HEAD", "origin/main") or "").strip()
    before = _git("show", f"{base}:{path}") if base else None
    gate_before = _git("show", f"{base}:scripts/merge_sweep_gate.py") if base else None
    if before is None or gate_before is None:
        if os.environ.get("BUREAU_REQUIRE_GIT_HISTORY"):
            pytest.fail(f"no git history for {path}, and this job requires it")
        pytest.skip(f"no git history for {path} (a shallow checkout)")
    if "\nQUERY = " not in gate_before:
        pytest.skip(f"{THIS_CARD} is on the base already: no diff of its own to guard")
    return before


def test_every_other_row_is_unchanged():
    before = _rows(_at_base(str(clr.LEDGER)))
    now = _rows()
    assert set(before) - set(now) == set(MOVED)
    assert set(now) <= set(before)
    for caller, row in now.items():
        assert before.get(caller) == row, caller


def test_the_planner_allowance_is_not_touched():
    before = _at_base("scripts/planner_allowance.py")
    assert (ROOT / "scripts" / "planner_allowance.py").read_text(encoding="utf-8") == before
    assert _rows()[PLANNER_ROW] == _rows(_at_base(str(clr.LEDGER)))[PLANNER_ROW]


def test_no_query_constant_of_a_moved_read_is_left():
    assert not hasattr(critic_score, "CARD_QUERY")
    assert not hasattr(groom_readiness, "EPIC_QUERY")
    assert not hasattr(merge_sweep_gate, "QUERY")


def test_no_docstring_still_says_the_read_is_linears_own():
    for doc in (critic_score.read_card.__doc__, groom_readiness.read_epics.__doc__,
                merge_sweep_gate.decide.__doc__, validate_card.cmd_check_children.__doc__):
        flat = " ".join((doc or "").split())
        assert "door_reads" in flat
    flat = " ".join((critic_score.read_card.__doc__ or "").split())
    assert "reads Linear, because the door lists them by internal id" not in flat
    gate_doc = " ".join((merge_sweep_gate.__doc__ or "").split())
    assert "The door serves no child states" not in gate_doc
    assert "Both answers come out of ONE Linear read" not in gate_doc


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


def test_each_children_read_is_asked_at_repo_scope(monkeypatch, no_linear):
    with door_at(monkeypatch) as door:
        _critic()
        _groom()
        _gate()
        _check()
        assert _children_asked(door) == [(EPIC, "repo")] * 4


def test_the_critic_asks_no_children_of_a_card_whose_node_shows_none(monkeypatch, no_linear):
    with door_at(monkeypatch) as door:
        got = critic_score.read_card(linear_ops, PLAIN)
        assert door.asked("/children") == []
    assert got == WANT_CRITIC_PLAIN
    assert no_linear.sent == []


def test_an_archived_child_is_left_out_as_linears_children_left_it(monkeypatch, no_linear):
    """The door serves every lane its store holds; Linear's `children { … }`
    left an archived child out, and so does each read here."""
    cards = world()
    cards["DRE-69"] = card("DRE-69", "Archived", labels=(MINE,), parent=EPIC,
                           title="Gone", description="", created="2026-09-08T00:00:00.000Z")
    with door_at(monkeypatch, cards=cards):
        assert _groom() == WANT_GROOM
        assert _gate() == [PROMOTE, CLOSE]
        assert _check() == WANT_CHECK
    assert no_linear.sent == []


def test_a_card_whose_only_child_is_archived_has_no_children_to_the_critic(monkeypatch,
                                                                           no_linear):
    cards = world()
    cards[PLAIN]["children"] = {"nodes": [{"id": "kid"}]}
    cards["DRE-69"] = card("DRE-69", "Archived", parent=PLAIN, title="Gone",
                           created="2026-09-08T00:00:00.000Z")
    with door_at(monkeypatch, cards=cards):
        assert critic_score.read_card(linear_ops, PLAIN) == WANT_CRITIC_PLAIN
    assert no_linear.sent == []


# ── 3. mode on, the door UNKNOWN: the copy, named once ─────────────────────


@pytest.mark.parametrize("name,endpoint,reason", [
    ("critic_score.read_card", "cards", "relations-unproved"),
    ("critic_score.read_card", "children", "children-unproved"),
    ("groom_readiness.read_epics", "cards", "relations-unproved"),
    ("groom_readiness.read_epics", "children", "children-unproved"),
    ("merge_sweep_gate.decide", "cards", "relations-unproved"),
    ("merge_sweep_gate.decide", "dependents", "relations-stale"),
    ("merge_sweep_gate.decide", "children", "children-unproved"),
    ("validate_card.cmd_check_children", "children", "children-unproved"),
])
def test_an_unknown_door_read_reads_its_copy_named_once(monkeypatch, linear, capsys,
                                                        name, endpoint, reason):
    read, want = READS[name]
    with door_at(monkeypatch) as door:
        _unknown(door, "/cards" if endpoint == "cards" else endpoint, reason)
        got = read()
    assert got == want
    assert linear.sent
    (line,) = fallback_lines(capsys.readouterr().err)
    assert f"read={endpoint}" in line and f"reason={reason}" in line


def test_the_gate_reads_the_children_off_the_door_after_its_card_fell_back(monkeypatch,
                                                                           linear):
    """The merged card's read fell back; the parent's children are still
    asked of the door first, and Linear is asked only for the card and the
    cards it blocks."""
    with door_at(monkeypatch) as door:
        _unknown(door, "/cards", "relations-unproved")
        assert _gate() == [PROMOTE, CLOSE]
        assert _children_asked(door) == [(EPIC, "repo")]
    assert linear.children_reads() == []


# ── 4. linear-hold: skipped as today, and Linear is not asked ──────────────


@pytest.mark.parametrize("endpoint", ["/cards", "children"])
def test_a_held_groom_epic_read_is_unread_and_asks_linear_nothing(monkeypatch, no_linear,
                                                                 capsys, endpoint):
    with door_at(monkeypatch) as door:
        _unknown(door, endpoint, bureau_read.LINEAR_HOLD)
        got = _groom()
    assert got == {EPIC: {"unread": groom_readiness.DOOR_HELD.format(
        reason=bureau_read.LINEAR_HOLD)}}
    assert no_linear.sent == []
    assert "read-door: skipped" in capsys.readouterr().err


@pytest.mark.parametrize("endpoint", ["/cards", "dependents", "children"])
def test_a_held_gate_read_runs_no_pass_and_asks_linear_nothing(monkeypatch, no_linear,
                                                              capsys, endpoint):
    with door_at(monkeypatch) as door:
        _unknown(door, endpoint, bureau_read.LINEAR_HOLD)
        assert _gate() == []
    assert no_linear.sent == []
    assert "read-door: skipped" in capsys.readouterr().err


def test_a_held_card_check_fails_unread_and_asks_linear_nothing(monkeypatch, no_linear,
                                                                 capsys):
    with door_at(monkeypatch) as door:
        _unknown(door, "children", bureau_read.LINEAR_HOLD)
        with pytest.raises(SystemExit) as failed:
            _check()
    assert failed.value.code == 1
    assert no_linear.sent == []
    err = capsys.readouterr().err
    assert "read-door: skipped" in err and EPIC in err
    assert "valid" not in err


@pytest.mark.parametrize("endpoint", ["/cards", "children"])
def test_a_held_critic_read_has_no_phase_to_skip_and_reads_its_copy_named(
        monkeypatch, linear, capsys, endpoint):
    """A card read has no phase of its own to skip (DRE-9565): the hold is
    named and the copy is read, as `linear_ops.card_via_door` reads it."""
    with door_at(monkeypatch) as door:
        _unknown(door, endpoint, bureau_read.LINEAR_HOLD)
        assert _critic() == WANT_CRITIC
    assert linear.sent
    (line,) = fallback_lines(capsys.readouterr().err)
    assert f"reason={bureau_read.LINEAR_HOLD}" in line


# ── 5. mode off: the copy, and no read-fallback line ───────────────────────


@pytest.mark.parametrize("name", list(READS))
def test_mode_off_reads_the_copy_and_prints_no_fallback_line(monkeypatch, linear, capsys,
                                                             name):
    read, want = READS[name]
    with door_at(monkeypatch, mode="off") as door:
        assert read() == want
        assert door.requests == []
    assert linear.sent
    assert fallback_lines(capsys.readouterr().err) == []


def test_mode_off_calls_the_door_reads_functions(monkeypatch, linear):
    """Each function reads through `door_reads`, never a query of its own."""
    called: list[str] = []
    depth = [0]

    def outermost(fn, real):
        def wrapped(*a, **k):
            if not depth[0]:
                called.append(fn)
            depth[0] += 1
            try:
                return real(*a, **k)
            finally:
                depth[0] -= 1
        return wrapped

    for fn in ("cards", "children", "dependents", "linear_cards", "linear_dependents",
               "linear_children"):
        monkeypatch.setattr(door_reads, fn, outermost(fn, getattr(door_reads, fn)))
    monkeypatch.setenv("BUREAU_READ", "off")
    _critic()
    assert called == ["cards", "children"]
    called.clear()
    _groom()
    assert called == ["children", "cards"]
    called.clear()
    _check()
    assert called == ["children"]
    called.clear()
    _gate()
    assert called == ["linear_cards", "linear_dependents", "children"]


# ── 6. the merge-sweep gate decides close-epics the same off both ──────────


@pytest.mark.parametrize("siblings,merged,want", [
    (("Done", "Canceled"), "Done", [PROMOTE, CLOSE]),
    (("Canceled", "Canceled"), "Done", [PROMOTE, CLOSE]),
    (("Done", "In Progress"), "Done", [PROMOTE]),
    (("Canceled",), "Canceled", [PROMOTE]),
])
def test_the_gate_decides_close_epics_the_same_off_the_door_and_off_linear(
        monkeypatch, siblings, merged, want):
    cards = world(siblings=siblings, merged=merged)
    fake = _family(cards)
    monkeypatch.setattr(linear_ops, "gql", fake.gql)
    with door_at(monkeypatch, cards=cards):
        from_door = _gate()
    assert fake.sent == []
    bureau_read.reset_for_tests()
    monkeypatch.setenv("BUREAU_READ", "off")
    from_linear = _gate()
    assert from_door == from_linear == want


def test_the_gate_reads_the_merged_cards_stale_lane_among_its_siblings_as_done(
        monkeypatch, no_linear):
    """`card-done` wrote Done seconds ago and the door's copy still shows the
    merged card In Review — among its parent's children too. That lane is not
    a door fact (the module docstring), so the epic it finished is closed."""
    cards = world()
    cards[MERGED]["state"] = {"name": "In Review"}
    with door_at(monkeypatch, cards=cards):
        assert _gate() == [PROMOTE, CLOSE]
    assert no_linear.sent == []


def test_the_gate_reads_no_children_of_a_closed_parent(monkeypatch, no_linear):
    cards = world(parent_lane="Done")
    with door_at(monkeypatch, cards=cards) as door:
        assert _gate() == [PROMOTE]
        assert door.asked("/children") == []
    assert no_linear.sent == []


# ── 7. the gate's children read when it misses, breaks, or finds no card ───


def _siblings_only(cards: dict):
    """`door_reads.children` as a copy that predates the merged card's
    creation: every child of the epic but the merged card."""
    def children(parent, **_kw):
        return [{"identifier": i, "state": c["state"]} for i, c in sorted(cards.items())
                if (c.get("parent") or {}).get("identifier") == parent and i != MERGED]
    return children


def test_the_gate_adds_the_merged_card_its_parents_children_read_missed(monkeypatch):
    """The merged card is its parent's child even when the children read
    predates it: it is added, at `own_lane` of the lane read for it."""
    cards = world()
    monkeypatch.setattr(door_reads, "children", _siblings_only(cards))
    merged = {"identifier": MERGED, "state": {"name": "In Review"},
              "parent": {"identifier": EPIC, "state": {"name": "In Progress"},
                         "children": {"pageInfo": {"hasNextPage": True}, "nodes": []}}}
    got = merge_sweep_gate.with_children(merged, lambda lane: f"own {lane}")["parent"]
    assert got["children"]["pageInfo"] == {"hasNextPage": False}
    assert got["children"]["nodes"] == [
        {"identifier": "DRE-61", "state": {"name": "Done"}},
        {"identifier": "DRE-62", "state": {"name": "Canceled"}},
        {"identifier": MERGED, "state": {"name": "own In Review"}},
    ]


def test_a_merged_card_the_children_read_missed_still_holds_its_epic_open(monkeypatch):
    """Off Linear the merged card's own lane is the lane read. A card still
    In Review that the children read missed keeps its epic open: every
    sibling closed is not every child closed."""
    cards = world(merged="In Review")
    fake = _family(cards)
    monkeypatch.setattr(linear_ops, "gql", fake.gql)
    monkeypatch.setattr(door_reads, "children", _siblings_only(cards))
    monkeypatch.setenv("BUREAU_READ", "off")
    assert CLOSE not in _gate()


def test_an_unreadable_children_read_off_the_door_runs_the_close_pass(monkeypatch,
                                                                       no_linear, capsys):
    """A children read that fails with anything but a hold or a spent quota
    leaves the epic's children unknown, so the close pass runs — on an epic
    whose read would have shown a child still open."""
    def broken(*_a, **_kw):
        raise RuntimeError("the socket closed")

    monkeypatch.setattr(door_reads, "children", broken)
    with door_at(monkeypatch, cards=world(siblings=("In Progress",))):
        assert _gate() == [PROMOTE, CLOSE]
    assert "parent's children unreadable (the socket closed)" in capsys.readouterr().err
    assert no_linear.sent == []


def test_a_merged_card_linear_does_not_return_runs_both_sweeps(monkeypatch, capsys):
    cards = {i: c for i, c in world().items() if i != MERGED}
    monkeypatch.setattr(linear_ops, "gql", _family(cards).gql)
    monkeypatch.setenv("BUREAU_READ", "off")
    assert merge_sweep_gate.linear_card(MERGED) is None
    assert _gate() == [PROMOTE, CLOSE]
    assert f"Linear returned no issue for {MERGED}" in capsys.readouterr().err
