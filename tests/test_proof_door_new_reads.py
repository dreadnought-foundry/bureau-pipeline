"""The proof dispatcher's, the proof-overdue sweep's and its act step's six
child and lane reads move onto the door's children and lane-history reads
(DRE-9556).

Six read sites the first card of DRE-9299 marked `Moves onto the read door
under DRE-9556`:

* `proof_dispatch.card` — `LinearReads.card` reads the card through
  `door_reads.linear_cards` and its epic's children through
  `door_reads.linear_children`; `DoorReads.card` reads the card off the
  door's `/cards` (as it did) and the epic's children through
  `DoorReads._epic_children`;
* `proof_dispatch._epic_children` — `door_reads.children` of the epic, at
  repo scope, archived children left out;
* `proof_overdue.card` — `LinearReads.card` reads the card with its
  relations through `door_reads.linear_cards`, and `LinearReads._lane_entry`
  and `LinearReads._epic_children` its newest 100 lane moves and its epic's
  children through the other two copies, each only where `gather` and
  `with_children` need it; `DoorReads.card` serves a door card off the
  door's node;
* `proof_overdue._epic_children` — `door_reads.children` of the epic;
* `proof_overdue._lane_entry` — `door_reads.lane_history([card], first=100)`;
* `proof_overdue_act.card` — `LinearReads.card` reads the card through the
  copy, and its epic's children are read as `proof_overdue`'s are.

Each falls back to Linear only through `door_reads`' copies, named once. A
`linear-hold` is raised to the caller, which reads the card as unread, and
Linear is not asked. In mode `off` each reads the copy and prints no line.

The door and the issuer are `tests/bureau_read_fakes.py`, on 127.0.0.1;
Linear is `FamilyLinear` (`tests/test_door_reads_new_reads.py`), which answers
the copies' queries from the same cards, or a transport that fails the test
when anything reaches it.
"""
from __future__ import annotations

import contextlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")

import bureau_read  # noqa: E402
import check_linear_reads as clr  # noqa: E402
import linear_ops  # noqa: E402
import proof_dispatch  # noqa: E402
import proof_overdue  # noqa: E402
import proof_overdue_act as act  # noqa: E402
import reconcile  # noqa: E402
from bureau_read_fakes import FakeDoor, FakeIssuer, card, door_env, lane_move  # noqa: E402
from test_door_reads import NoLinear, clean, fallback_lines, waits  # noqa: E402,F401
from test_door_reads_new_reads import FamilyLinear, entry  # noqa: E402

THIS_CARD = "DRE-9556"

#: The six rows DRE-9299's first card marked as moving under this card.
MOVED = (
    "proof_dispatch.card", "proof_dispatch._epic_children",
    "proof_overdue.card", "proof_overdue._epic_children", "proof_overdue._lane_entry",
    "proof_overdue_act.card",
)
#: The six rows of the two modules DRE-9299's first card keeps by name.
KEPT = (
    "proof_dispatch._with_relation_times", "proof_dispatch.blocking",
    "proof_dispatch.fix_card", "proof_dispatch.lane",
    "proof_overdue._linear_lane_proofs", "proof_overdue.proofs",
)

SLUG = "bureau-pipeline"
MINE = f"repo:{SLUG}"
EPIC = "DRE-20"
PROOF = "DRE-21"
NOW = datetime(2026, 11, 2, 18, 0, tzinfo=timezone.utc)


def world() -> dict:
    """An epic, its PROOF card and two build cards, both Done and both
    blocking the proof. Linear returns the children newest identifier first;
    the door and the copy oldest `createdAt` first: DRE-22, DRE-23, DRE-21."""
    return {c["identifier"]: c for c in (
        card(EPIC, "In Progress", labels=(MINE,), title="[EPIC] The epic", children=True),
        card(PROOF, "Hand-work", labels=(MINE, "agent:ops"), parent=EPIC,
             created="2026-09-03T00:00:00.000Z", title="PROOF: the epic is observed",
             description="Proof of the epic.",
             blockers=(("DRE-22", "Done"), ("DRE-23", "Done"))),
        card("DRE-22", "Done", labels=(MINE,), parent=EPIC,
             created="2026-09-01T00:00:00.000Z", title="bureau-pipeline: build one"),
        card("DRE-23", "Done", labels=(MINE, "ui"), parent=EPIC,
             created="2026-09-02T00:00:00.000Z", title="bureau-pipeline: build two"),
    )}


#: The proof's lane moves, newest first, as the door serves them.
MOVES = [lane_move("2026-10-20T00:00:00.000Z", "Hand-work", "In Progress"),
         lane_move("2026-10-10T00:00:00.000Z", "In Progress", "Queued"),
         lane_move("2026-10-01T00:00:00.000Z", "Queued", None)]
#: When the proof entered the lane it is in, off those moves.
ENTERED = "2026-10-20T00:00:00.000Z"
#: The children each read hands its caller, oldest first, in the fields the
#: Linear queries selected: identifier, title, lane and labels.
WANT_CHILDREN = [
    ("DRE-22", "bureau-pipeline: build one", "Done", [MINE]),
    ("DRE-23", "bureau-pipeline: build two", "Done", [MINE, "ui"]),
    (PROOF, "PROOF: the epic is observed", "Hand-work", [MINE, "agent:ops"]),
]


def _children(nodes) -> list:
    return [(n["identifier"], n["title"], n["state"]["name"],
             [x["name"] for x in n["labels"]["nodes"]]) for n in nodes]


def _blockers(issue: dict) -> list:
    return [(r["type"], r["issue"]["identifier"], r["issue"]["state"]["name"])
            for r in issue["inverseRelations"]["nodes"]]


# ── the fakes ───────────────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def _reset(clean, monkeypatch):
    monkeypatch.setattr(reconcile, "_inverse_topup_refused", [])
    linear_ops.reset_pass_cache()
    yield
    linear_ops.reset_pass_cache()


@pytest.fixture
def no_linear(monkeypatch):
    fake = NoLinear()
    monkeypatch.setattr(linear_ops, "gql", fake.gql)
    monkeypatch.setattr(linear_ops, "gql_paged", fake.gql_paged)
    return fake


@pytest.fixture
def linear(monkeypatch):
    """Linear, answering the copies from the same four cards."""
    fake = FamilyLinear(world())
    fake.archived = {}
    fake.history[PROOF] = [entry("2026-10-21T00:00:00.000Z"),  # a label, not a move
                           *(entry(m["createdAt"], m["toState"]["name"],
                                   (m["fromState"] or {}).get("name")) for m in MOVES)]
    monkeypatch.setattr(linear_ops, "gql", fake.gql)
    monkeypatch.setattr(linear_ops, "gql_paged", NoLinear().gql_paged)
    return fake


@contextlib.contextmanager
def door_at(monkeypatch, mode="on"):
    with FakeIssuer() as issuer, FakeDoor(world()) as door:
        door.lane_history = {PROOF: list(MOVES)}
        door.alerts = []  # the sweep's open-alerts read: none open (DRE-9581)
        for key, value in door_env(door_url=door.url, issuer=issuer, mode=mode).items():
            monkeypatch.setenv(key, value)
        yield door


def _unknown(door: FakeDoor, endpoint: str, reason: str) -> None:
    door.routes[endpoint] = door.unknown(reason)


def _overdue_reads(cls=proof_overdue.DoorReads):
    """`proof_overdue.DoorReads` with the proof as a door card, as its board
    read would leave it."""
    reads = cls()
    reads.door_cards = [PROOF]
    return reads


def _children_asked(door) -> list:
    return [(r["path"].split("/")[-2], r["query"]["scope"], r["query"]["relations"])
            for r in door.asked("/children")]


def _history_asked(door) -> list:
    return [(r["query"]["ids"], r["query"]["first"], r["query"]["scope"])
            for r in door.asked("/lane-history")]


# ── 1. the ledger and the scan ─────────────────────────────────────────────


def _rows() -> dict:
    data = json.loads((ROOT / clr.LEDGER).read_text(encoding="utf-8"))
    return {row["caller"]: row for row in data["reads"]}


def test_none_of_the_six_sends_linear_a_read_and_their_rows_are_gone():
    sites = clr.scan(ROOT)
    rows = _rows()
    for caller in MOVED:
        assert caller not in sites, caller
        assert caller not in rows, caller
    assert not [c for c, row in rows.items()
                if f"Moves onto the read door under {THIS_CARD}" in row["reason"]]


def test_the_rows_the_first_card_keeps_by_name_still_stand():
    sites = clr.scan(ROOT)
    rows = _rows()
    for caller in KEPT:
        assert caller in sites, caller
        assert (rows[caller]["class"], rows[caller]["card"]) == ("kept", "DRE-9551"), caller


def test_no_docstring_still_says_the_children_or_the_lane_history_come_from_linear():
    for doc in (proof_dispatch.__doc__, proof_dispatch.DoorReads._epic_children.__doc__,
                proof_overdue.DoorReads.__doc__, proof_overdue.DoorReads._lane_entry.__doc__,
                proof_overdue.DoorReads._epic_children.__doc__):
        flat = " ".join((doc or "").split())
        assert "reads them from Linear in one small query" not in flat
        assert "The door does not serve the lane history or the epic's children" not in flat
        assert "read each from Linear" not in flat


# ── 2. mode on, the door answering: no Linear request ──────────────────────


def test_dispatch_card_reads_the_card_and_the_epics_children_off_the_door(
        monkeypatch, no_linear, capsys):
    with door_at(monkeypatch) as door:
        issue = proof_dispatch.DoorReads().card(PROOF)
        asked = _children_asked(door)
    assert no_linear.sent == []
    assert asked == [(EPIC, "repo", "0")]
    assert issue["description"] == "Proof of the epic."
    assert (issue["parent"]["identifier"], issue["parent"]["state"]) == (
        EPIC, {"name": "In Progress"})
    assert _children(issue["parent"]["children"]["nodes"]) == WANT_CHILDREN
    assert _blockers(issue) == [("blocks", "DRE-22", "Done"), ("blocks", "DRE-23", "Done")]
    assert fallback_lines(capsys.readouterr().err) == []


def test_dispatch_epic_children_is_the_door_read_at_repo_scope(monkeypatch, no_linear):
    with door_at(monkeypatch) as door:
        got = proof_dispatch.DoorReads()._epic_children(EPIC)
        asked = _children_asked(door)
    assert no_linear.sent == []
    assert asked == [(EPIC, "repo", "0")]
    assert _children(got["nodes"]) == WANT_CHILDREN
    assert door.asked("/children")[0]["headers"]["x-bureau-max-age"] == str(
        proof_dispatch.DISPATCH_MAX_AGE)


def test_dispatch_card_off_the_door_is_what_the_linear_read_gives(monkeypatch, linear):
    with door_at(monkeypatch):
        door_issue = proof_dispatch.DoorReads().card(PROOF)
    assert linear.sent == []
    bureau_read.reset_for_tests()
    monkeypatch.setenv("BUREAU_READ", "off")
    linear_issue = proof_dispatch.LinearReads().card(PROOF)
    for issue in (door_issue, linear_issue):
        assert _children(issue["parent"]["children"]["nodes"]) == WANT_CHILDREN
        assert _blockers(issue) == [("blocks", "DRE-22", "Done"), ("blocks", "DRE-23", "Done")]
        assert issue["description"] == "Proof of the epic."
        assert issue["parent"]["identifier"] == EPIC
        assert issue["parent"]["state"] == {"name": "In Progress"}


def test_overdue_door_card_reads_no_linear(monkeypatch, no_linear):
    with door_at(monkeypatch):
        issue = _overdue_reads().card(PROOF)
    assert no_linear.sent == []
    assert issue["identifier"] == PROOF and "comments" not in issue
    assert _blockers(issue) == [("blocks", "DRE-22", "Done"), ("blocks", "DRE-23", "Done")]


def test_overdue_lane_entry_is_the_doors_lane_history_of_100(monkeypatch, no_linear):
    with door_at(monkeypatch) as door:
        history = _overdue_reads()._lane_entry(PROOF)
        asked = _history_asked(door)
    assert no_linear.sent == []
    assert asked == [(PROOF, "100", "repo")]
    assert [(m["createdAt"], m["toState"]["name"]) for m in history["nodes"]] == [
        (m["createdAt"], m["toState"]["name"]) for m in MOVES]
    issue = {"state": {"name": "Hand-work"}, "history": history}
    assert proof_overdue._entered(issue) == ENTERED


def test_overdue_lane_entry_takes_a_short_answer_as_its_newest_moves(monkeypatch, no_linear,
                                                                     capsys):
    """The lane entry is the NEWEST move into the lane: a history with more
    moves than were served still holds it, so nothing is named or re-read."""
    with door_at(monkeypatch) as door:
        door.lane_history = {PROOF: list(MOVES) * 40}
        history = _overdue_reads()._lane_entry(PROOF)
    assert no_linear.sent == []
    assert history["pageInfo"]["hasNextPage"] is True
    assert proof_overdue._entered({"state": {"name": "Hand-work"}, "history": history}) == ENTERED
    assert fallback_lines(capsys.readouterr().err) == []


def test_overdue_epic_children_is_the_door_read_at_repo_scope(monkeypatch, no_linear):
    with door_at(monkeypatch) as door:
        got = _overdue_reads()._epic_children(EPIC)
        asked = _children_asked(door)
    assert no_linear.sent == []
    assert asked == [(EPIC, "repo", "0")]
    assert _children(got["nodes"]) == WANT_CHILDREN
    assert door.asked("/children")[0]["headers"]["x-bureau-max-age"] == str(
        proof_overdue.OVERDUE_MAX_AGE)


def test_overdue_with_children_puts_the_door_children_under_the_epic(monkeypatch, no_linear):
    with door_at(monkeypatch):
        reads = _overdue_reads()
        issue = proof_overdue.with_children(reads.card(PROOF), reads)
    assert no_linear.sent == []
    assert issue["parent"]["identifier"] == EPIC
    assert _children(issue["parent"]["children"]["nodes"]) == WANT_CHILDREN


def test_overdue_card_off_the_door_is_what_the_linear_read_gives(monkeypatch, linear):
    with door_at(monkeypatch):
        reads = _overdue_reads()
        door_issue = proof_overdue.with_children(reads.card(PROOF), reads)
        door_issue = {**door_issue, "history": reads._lane_entry(PROOF)}
    assert linear.sent == []
    bureau_read.reset_for_tests()
    monkeypatch.setenv("BUREAU_READ", "off")
    copies = proof_overdue.LinearReads()
    linear_issue = proof_overdue.with_children(copies.card(PROOF), copies)
    linear_issue = {**linear_issue, "history": copies._lane_entry(PROOF)}
    for issue in (door_issue, linear_issue):
        assert _children(issue["parent"]["children"]["nodes"]) == WANT_CHILDREN
        assert _blockers(issue) == [("blocks", "DRE-22", "Done"), ("blocks", "DRE-23", "Done")]
        assert proof_overdue._entered(issue) == ENTERED
        assert issue["parent"]["identifier"] == EPIC
        assert "comments" not in issue
        facts = proof_overdue.facts({"card": issue, "thread": []})
        assert (facts["identifier"], facts["repo"], facts["lane"]) == (PROOF, SLUG, "Hand-work")


def test_act_door_card_carries_the_id_and_reads_no_linear(monkeypatch, no_linear):
    with door_at(monkeypatch):
        reads = _overdue_reads(act.DoorReads)
        issue = proof_overdue.with_children(reads.card(PROOF), reads)
    assert no_linear.sent == []
    assert issue["id"] == f"uuid-{PROOF}"
    assert _children(issue["parent"]["children"]["nodes"]) == WANT_CHILDREN


# ── 3. mode on, the door UNKNOWN: the copy, named once ─────────────────────


def test_dispatch_unknown_children_read_the_copy_named_once(monkeypatch, linear, capsys):
    with door_at(monkeypatch) as door:
        _unknown(door, "children", "children-unproved")
        issue = proof_dispatch.DoorReads().card(PROOF)
    assert _children(issue["parent"]["children"]["nodes"]) == WANT_CHILDREN
    assert len(linear.children_reads()) == 1
    assert len(linear.sent) == 1
    (line,) = fallback_lines(capsys.readouterr().err)
    assert "read=children" in line and "reason=children-unproved" in line


def test_dispatch_unknown_card_reads_both_copies_named_once(monkeypatch, linear, capsys):
    with door_at(monkeypatch) as door:
        _unknown(door, "cards", "relations-unproved")
        issue = proof_dispatch.DoorReads().card(PROOF)
        assert door.asked("/children") == []
    assert _children(issue["parent"]["children"]["nodes"]) == WANT_CHILDREN
    assert _blockers(issue) == [("blocks", "DRE-22", "Done"), ("blocks", "DRE-23", "Done")]
    assert len(linear.children_reads()) == 1
    assert [q for q, _v in linear.sent if "$numbers" in q], "the card is read off the copy"
    (line,) = fallback_lines(capsys.readouterr().err)
    assert "read=cards" in line and "reason=relations-unproved" in line


def test_overdue_unknown_lane_history_reads_the_copy_named_once(monkeypatch, linear, capsys):
    with door_at(monkeypatch) as door:
        _unknown(door, "lane-history", "history-unproved")
        history = _overdue_reads()._lane_entry(PROOF)
    assert proof_overdue._entered({"state": {"name": "Hand-work"}, "history": history}) == ENTERED
    assert len(linear.history_reads()) == 1
    assert len(linear.sent) == 1
    assert "history(first: 100)" in linear.history_reads()[0][0]
    (line,) = fallback_lines(capsys.readouterr().err)
    assert "read=lane-history" in line and "reason=history-unproved" in line


def test_overdue_unknown_children_read_the_copy_named_once(monkeypatch, linear, capsys):
    with door_at(monkeypatch) as door:
        _unknown(door, "children", "children-unproved")
        got = _overdue_reads()._epic_children(EPIC)
    assert _children(got["nodes"]) == WANT_CHILDREN
    assert len(linear.children_reads()) == 1
    assert len(linear.sent) == 1
    (line,) = fallback_lines(capsys.readouterr().err)
    assert "read=children" in line and "reason=children-unproved" in line


@pytest.mark.parametrize("cls", [proof_overdue.DoorReads, act.DoorReads])
def test_overdue_unknown_card_reads_the_card_off_the_copy_named_once(monkeypatch, linear,
                                                                     capsys, cls):
    """The card read alone reads no lane history and no children: the
    epic's children are the door's, read only by `with_children`, and the
    lane entry of a card the door did not serve is the copy's — the card is
    never named to the door again."""
    with door_at(monkeypatch) as door:
        _unknown(door, "cards", "relations-unproved")
        reads = _overdue_reads(cls)
        issue = reads.card(PROOF)
        assert door.asked("/children") == [] and door.asked("/lane-history") == []
        assert "children" not in issue["parent"] and "history" not in issue
        assert linear.children_reads() == [] and linear.history_reads() == []
        issue = proof_overdue.with_children(issue, reads)
        history = reads._lane_entry(PROOF)
        assert _children_asked(door) == [(EPIC, "repo", "0")]
        assert door.asked("/lane-history") == []
    assert _children(issue["parent"]["children"]["nodes"]) == WANT_CHILDREN
    assert linear.children_reads() == []
    assert len(linear.history_reads()) == 1
    assert proof_overdue._entered({**issue, "history": history}) == ENTERED
    if cls is act.DoorReads:
        assert issue["id"] == f"uuid-{PROOF}"
    else:
        assert _blockers(issue) == [("blocks", "DRE-22", "Done"), ("blocks", "DRE-23", "Done")]
    (line,) = fallback_lines(capsys.readouterr().err)
    assert "read=cards" in line and "reason=relations-unproved" in line


def test_overdue_lane_entry_of_a_card_the_door_does_not_serve_names_it_to_no_door(
        monkeypatch, linear, capsys):
    """A PROOF card in `PROOF_LINEAR_LANES` is not a door card: its lane
    entry is the copy's, and the door is never asked for it."""
    with door_at(monkeypatch) as door:
        reads = proof_overdue.DoorReads()
        reads.door_cards = []
        history = reads._lane_entry(PROOF)
        assert door.asked("/lane-history") == []
    assert proof_overdue._entered({"state": {"name": "Hand-work"}, "history": history}) == ENTERED
    assert len(linear.history_reads()) == len(linear.sent) == 1
    assert fallback_lines(capsys.readouterr().err) == []


# ── 4. linear-hold: raised, and Linear is not asked ────────────────────────


def test_dispatch_held_children_raise_and_ask_linear_nothing(monkeypatch, no_linear, capsys):
    with door_at(monkeypatch) as door:
        _unknown(door, "children", bureau_read.LINEAR_HOLD)
        with pytest.raises(bureau_read.ReadUnknown) as held:
            proof_dispatch.DoorReads().card(PROOF)
    assert held.value.skip
    assert no_linear.sent == []
    assert fallback_lines(capsys.readouterr().err) == []


def test_overdue_held_lane_history_raises_and_asks_linear_nothing(monkeypatch, no_linear):
    with door_at(monkeypatch) as door:
        _unknown(door, "lane-history", bureau_read.LINEAR_HOLD)
        with pytest.raises(bureau_read.ReadUnknown) as held:
            _overdue_reads()._lane_entry(PROOF)
    assert held.value.skip
    assert no_linear.sent == []


def test_overdue_held_children_raise_and_ask_linear_nothing(monkeypatch, no_linear):
    with door_at(monkeypatch) as door:
        _unknown(door, "children", bureau_read.LINEAR_HOLD)
        with pytest.raises(bureau_read.ReadUnknown) as held:
            _overdue_reads()._epic_children(EPIC)
    assert held.value.skip
    assert no_linear.sent == []


@pytest.mark.parametrize("cls", [proof_overdue.DoorReads, act.DoorReads])
def test_overdue_held_card_raises_and_asks_linear_nothing(monkeypatch, no_linear, cls):
    """A held cards read is raised for every door card, never read off the
    copy: Linear is the held bucket."""
    with door_at(monkeypatch) as door:
        _unknown(door, "cards", bureau_read.LINEAR_HOLD)
        reads = _overdue_reads(cls)
        for _ in range(2):
            with pytest.raises(bureau_read.ReadUnknown) as held:
                reads.card(PROOF)
            assert held.value.skip
        assert len(door.asked("/cards")) == 1
    assert no_linear.sent == []


def test_a_held_card_leaves_the_overdue_card_named_unread(monkeypatch, no_linear, capsys):
    """`_replay_repo` names a card it could not read and goes on."""
    class Reads(proof_overdue.DoorReads):
        def proofs(self, slug):
            self.door_cards = [PROOF]
            return [PROOF]

    with door_at(monkeypatch) as door:
        _unknown(door, "cards", bureau_read.LINEAR_HOLD)
        status = proof_overdue._replay_repo(SLUG, linear=Reads(), gh=None, now=NOW)
    assert status == 1
    assert f"{PROOF} · could not be read" in capsys.readouterr().out
    assert no_linear.sent == []


class _Proofs(proof_overdue.DoorReads):
    """The proof as the one door card the board read named."""

    def proofs(self, slug):
        self.door_cards = [PROOF]
        return [PROOF]


@pytest.mark.parametrize("endpoint", ["cards", "lane-history"])
def test_a_held_read_skips_the_card_in_the_daily_sweep_and_stays_green(
        monkeypatch, no_linear, capsys, endpoint):
    """The daily sweep skips a card whose read the door answered
    `linear-hold`, as it skips one GitHub refused for its rate limit: named,
    not read this pass, never red — and Linear is not asked."""
    import proof_overdue_sweep as sweep_mod
    from test_proof_overdue_door import GitHub

    monkeypatch.setattr(linear_ops, "viewer_id", lambda: "pipeline-user")
    with door_at(monkeypatch) as door:
        _unknown(door, endpoint, bureau_read.LINEAR_HOLD)
        status = sweep_mod.sweep(SLUG, now=NOW, live=False, linear=_Proofs(), gh=GitHub())
    out = capsys.readouterr().out
    assert status == 0, out
    assert f"{PROOF} · skipped — the console's Linear key is held" in out
    assert f"not read (rate limit): {PROOF}" in out
    assert "could not be read" not in out
    assert no_linear.sent == []


# ── 5. mode off: the copies, and no line ───────────────────────────────────


def test_mode_off_dispatch_card_reads_the_copies_with_no_line(monkeypatch, linear, capsys):
    monkeypatch.setenv("BUREAU_READ", "off")
    issue = proof_dispatch.DoorReads().card(PROOF)
    assert _children(issue["parent"]["children"]["nodes"]) == WANT_CHILDREN
    assert len(linear.children_reads()) == 1
    assert fallback_lines(capsys.readouterr().err) == []


def test_mode_off_dispatch_epic_children_reads_the_copy_with_no_line(
        monkeypatch, linear, capsys):
    monkeypatch.setenv("BUREAU_READ", "off")
    got = proof_dispatch.DoorReads()._epic_children(EPIC)
    assert _children(got["nodes"]) == WANT_CHILDREN
    assert len(linear.children_reads()) == len(linear.sent) == 1
    assert fallback_lines(capsys.readouterr().err) == []


@pytest.mark.parametrize("cls", [proof_overdue.DoorReads, act.DoorReads])
def test_mode_off_overdue_card_reads_the_copies_with_no_line(monkeypatch, linear, capsys, cls):
    monkeypatch.setenv("BUREAU_READ", "off")
    reads = _overdue_reads(cls)
    issue = reads.card(PROOF)
    assert len(linear.sent) == 1, "the card alone: no history, no children"
    issue = proof_overdue.with_children(issue, reads)
    history = reads._lane_entry(PROOF)
    assert _children(issue["parent"]["children"]["nodes"]) == WANT_CHILDREN
    assert len(linear.children_reads()) == len(linear.history_reads()) == 1
    assert proof_overdue._entered({**issue, "history": history}) == ENTERED
    if cls is act.DoorReads:
        assert issue["id"] == f"uuid-{PROOF}"
    assert fallback_lines(capsys.readouterr().err) == []


def test_mode_off_lane_entry_and_epic_children_read_the_copies_with_no_line(
        monkeypatch, linear, capsys):
    monkeypatch.setenv("BUREAU_READ", "off")
    reads = _overdue_reads()
    history = reads._lane_entry(PROOF)
    got = reads._epic_children(EPIC)
    assert proof_overdue._entered({"state": {"name": "Hand-work"}, "history": history}) == ENTERED
    assert _children(got["nodes"]) == WANT_CHILDREN
    assert len(linear.history_reads()) == len(linear.children_reads()) == 1
    assert fallback_lines(capsys.readouterr().err) == []


# ── 6. the Linear halves send Linear nothing of their own ──────────────────


@pytest.mark.parametrize("module", [proof_dispatch, proof_overdue, act])
def test_no_query_constant_of_a_moved_read_is_left(module):
    for name in ("CARD_QUERY", "EPIC_CHILDREN_QUERY", "LANE_ENTRY_QUERY"):
        assert not hasattr(module, name), (module.__name__, name)


# ── 7. the copy path's Linear cost: the card, then only what is needed ────


class _CardReads(proof_overdue.LinearReads):
    """`proof_overdue.LinearReads` with the thread and the named cards'
    states served here, so `linear.sent` counts the card's own reads."""

    def __init__(self, thread: list):
        self._thread = thread

    def thread(self, identifier: str):
        return self._thread, "viewer"

    def states(self, identifiers: list) -> dict:
        return {}


def _gather_cost(monkeypatch, linear, *, thread: list, record_pr: dict | None) -> tuple:
    released: list = []
    monkeypatch.setattr(proof_overdue, "_record", lambda *_a: {
        "pr": record_pr, "branch": "b", "head": None, "path": None, "text": None})
    monkeypatch.setattr(proof_overdue, "_release",
                        lambda issue, *_a: released.append(issue) or None)
    saved = proof_overdue.gather(PROOF, now=NOW, gh=lambda _args: "", linear=_CardReads(thread))
    return saved, released, len(linear.sent)


def test_a_card_with_a_receipt_and_an_open_record_costs_one_linear_request(monkeypatch, linear):
    """The clock is the receipt's and the record's, so the lane entry is
    never read; the record is open, so the release reading — and the epic's
    children — are never read either."""
    monkeypatch.setenv("BUREAU_READ", "off")
    receipt = {"body": "🔬 proof-run: dispatched a proof run at 2026-10-25 09:00 PT — "
                       "the proof is due (dispatch 1 of 2)",
               "createdAt": "2026-10-25T16:00:00.000Z"}
    record = {"number": 7, "state": "OPEN", "createdAt": "2026-10-26T00:00:00.000Z"}
    saved, released, sent = _gather_cost(monkeypatch, linear, thread=[receipt], record_pr=record)
    assert sent == 1
    assert linear.history_reads() == [] and linear.children_reads() == []
    assert "history" not in saved["card"] and released == []


def test_an_overdue_card_that_never_ran_costs_three_linear_requests(monkeypatch, linear):
    """No receipt and no record: the clock is the lane entry (one request),
    the card is overdue, and the release reading needs the epic's children
    (one more) — three with the card itself."""
    monkeypatch.setenv("BUREAU_READ", "off")
    saved, released, sent = _gather_cost(monkeypatch, linear, thread=[], record_pr=None)
    assert sent == 3
    assert len(linear.history_reads()) == len(linear.children_reads()) == 1
    assert proof_overdue._entered(saved["card"]) == ENTERED
    (issue,) = released
    assert _children(issue["parent"]["children"]["nodes"]) == WANT_CHILDREN
