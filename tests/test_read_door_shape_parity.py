"""The read door's node shape IS the shape Reconcile reads from Linear (Stage 2 design §3).

Two halves, because either alone passes while the other drifts:

1. THE SELECTIONS. The field paths `bureau_read` requires of every door node
   are derived here from the GraphQL text `reconcile.py` actually SENDS —
   `_fetch_active_cards`, the Backlog read (the read door's copy since
   DRE-9308), the live re-check of one Queued card (`_live_queued_card`, the
   Backlog read's one-card query at `d8ae3bc`), and the merge-sweep gate's card
   (`GATE_CARD`, its own query until DRE-9558) — so a
   field added to one of those queries tomorrow fails this file until the
   door's contract carries it too. A reader whose field the door does not
   serve would read `None` and decide on it: the `children(first: 1)` "no
   children" class of bug (DRE-3044), arriving through the door.

2. THE COPIES (DRE-9307, DRE-9553). `door_reads`' seven Linear copies are the
   read a moved reader takes when the door cannot answer, so each must select
   EXACTLY the door's shape — `CARD_FIELDS` (and `RELATION_FIELDS`),
   `SEARCH_FIELDS`, `WORKFLOW_STATE_FIELDS` and `LANE_HISTORY_FIELDS` —
   derived here from the text each one sends.

3. THE VALUES. One board rendered twice (`fixtures/read_door/parity_world.json`):
   as Linear's GraphQL answers it to those two reads, and as the door's
   envelope. The nodes the client returns, projected onto each read's own
   selection, equal what the Linear read hands the sweep — comment order
   (newest first), `user: null` for an app actor, `pageInfo` cursors, the
   relation page and its blockers' lanes.
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/portico")
os.environ.setdefault("REPO_SLUG", "portico")

import bureau_read  # noqa: E402
import door_reads  # noqa: E402
import linear_ops  # noqa: E402
import merge_sweep_gate  # noqa: E402
import reconcile  # noqa: E402
from bureau_read_fakes import FakeDoor, FakeIssuer, door_env  # noqa: E402

WORLD = json.loads((ROOT / "tests" / "fixtures" / "read_door" / "parity_world.json").read_text())


def selection_tree(text: str) -> dict:
    """A GraphQL selection set as `{field: None | {…}}`, arguments dropped."""
    tokens = re.findall(r"[A-Za-z_][A-Za-z0-9_]*|[{}()]|\$[A-Za-z_]+|\"[^\"]*\"|[:\[\]!,]", text)
    pos = 0

    def skip_args():
        nonlocal pos
        depth = 0
        while pos < len(tokens):
            tok = tokens[pos]
            pos += 1
            if tok == "(":
                depth += 1
            elif tok == ")":
                depth -= 1
                if depth == 0:
                    return

    def block() -> dict:
        nonlocal pos
        out: dict = {}
        last = None
        while pos < len(tokens):
            tok = tokens[pos]
            if tok == "}":
                pos += 1
                return out
            if tok == "(":
                skip_args()
                continue
            if tok == "{":
                pos += 1
                out[last] = block()
                continue
            pos += 1
            if re.match(r"[A-Za-z_]", tok):
                out[tok] = None
                last = tok
        return out

    return block()


def _node_selection(query: str, connection: str = "issues") -> dict:
    """The per-node selection of `connection`'s `nodes` in a sent query."""
    tree = selection_tree(query[query.index("{") + 1:])
    return tree[connection]["nodes"]


def _captured(fn, *args, **kw) -> str:
    sent = []

    def gql(query, variables=None):
        sent.append(query)
        return {"issues": {"nodes": [], "pageInfo": {"hasNextPage": False, "endCursor": None}}}

    with mock.patch.object(linear_ops, "gql", side_effect=gql):
        fn(*args, **kw)
    assert len(sent) == 1
    return sent[0]


def _merge(*trees: dict) -> dict:
    out: dict = {}
    for tree in trees:
        for key, sub in tree.items():
            if isinstance(sub, dict) and isinstance(out.get(key), dict):
                out[key] = _merge(out[key], sub)
            else:
                out[key] = sub if sub is not None else out.get(key)
    return out


ACTIVE = _node_selection(_captured(reconcile._fetch_active_cards, ("In Progress",)))
BACKLOG = _node_selection(_captured(reconcile._fetch_backlog_linear, None))
#: The live re-check's read of one card, which keeps the selection the Backlog
#: read sent for one card at `d8ae3bc` (DRE-9308).
BACKLOG_ONE = _node_selection(_captured(reconcile._live_queued_card, "DRE-1"))


def test_the_parser_reads_a_selection():
    assert selection_tree("a b(first: 1) { c { d } } e") == {
        "a": None, "b": {"c": {"d": None}}, "e": None}


def test_the_door_carries_every_field_the_board_read_selects():
    assert _merge(bureau_read.CARD_FIELDS, ACTIVE) == bureau_read.CARD_FIELDS


def test_the_door_carries_every_field_the_backlog_read_selects():
    door = {**bureau_read.CARD_FIELDS, **bureau_read.RELATION_FIELDS}
    assert _merge(door, BACKLOG) == door
    assert _merge(door, BACKLOG_ONE) == door
    # The live re-check is the Backlog read's shape without the two stamps
    # only the shadow comparison reads.
    assert BACKLOG_ONE == {k: v for k, v in BACKLOG.items() if k not in ("updatedAt", "state")}


def test_the_door_serves_no_field_neither_read_selects():
    """The contract is exactly the union — a field nobody reads is a field the
    door must keep fresh for nothing."""
    assert _merge(ACTIVE, BACKLOG) == {**bureau_read.CARD_FIELDS, **bureau_read.RELATION_FIELDS}


def _shape_of(value):
    """A value's field tree, the way `selection_tree` writes a selection."""
    if isinstance(value, dict):
        return {key: _shape_of(sub) for key, sub in value.items()}
    if isinstance(value, list):
        merged: dict = {}
        for item in value:
            merged = _merge(merged, _shape_of(item) or {})
        return merged or None
    return None


#: The one card the merge-sweep gate decides on: the selection its own Linear
#: query made until DRE-9558 moved its reads onto `door_reads`, kept here as
#: the shape `merge_sweep_gate.rebuild` must still carry.
GATE_CARD = """{ issue(id: $id) {
     identifier state { name }
     relations(first: 50) {
       pageInfo { hasNextPage }
       nodes { type issue { identifier } relatedIssue { identifier state { name } } }
     }
     parent {
       identifier state { name }
       children(first: 100) {
         pageInfo { hasNextPage }
         nodes { identifier state { name } }
       }
     }
   } }"""


def test_the_dependents_answer_is_board_nodes_and_reconcile_rebuilds_the_merge_query(
        monkeypatch):
    """`/cards/{id}/dependents` answers the cards `id` blocks, as board nodes
    (AB-1's shape — reconciled with it, 2026-10-02). `merged_card_scope` reads
    it plus `/cards?ids=<id>` and rebuilds the ONE card in exactly
    `GATE_CARD`'s selection, so every reader downstream of the merge-sweep
    gate reads the shape it always read."""
    merged = {**WORLD["door_work"]["issues"]["nodes"][0], "state": {"name": "Done"},
              "parent": {"identifier": "DRE-1000", "state": {"name": "In Progress"}}}
    dependent = WORLD["door_backlog"]["issues"]["nodes"][0]
    monkeypatch.setattr(bureau_read, "mode", lambda: "on")
    monkeypatch.setattr(bureau_read, "enabled", lambda: True)
    monkeypatch.setattr(bureau_read, "cards", lambda ids, **kw: bureau_read.DoorRead(
        nodes=[merged]))
    monkeypatch.setattr(bureau_read, "dependents", lambda ident, **kw: bureau_read.DoorRead(
        nodes=[dependent]))
    built = reconcile._door_dependents("DRE-1001")
    query = selection_tree(GATE_CARD[1:])
    # Every path the rebuilt card carries is one the query selects, and every
    # field the query selects is there (an empty connection carries no node).
    assert _merge(query["issue"], _shape_of(built)) == query["issue"]
    assert set(built) == set(query["issue"])
    assert set(built["parent"]) == set(query["issue"]["parent"])
    assert set(built["relations"]["nodes"][0]) == set(query["issue"]["relations"]["nodes"])
    assert [d["identifier"] for d in merge_sweep_gate.dependents(built)] == ["DRE-1003"]
    assert built["relations"]["pageInfo"]["hasNextPage"] is False
    # The parent's children are not read: said as unknown, never as none.
    assert built["parent"]["children"]["pageInfo"]["hasNextPage"] is True


def test_the_relation_shape_is_the_gates_inline_relations():
    tree = selection_tree(reconcile.INVERSE_RELATIONS_GQL)
    assert tree["inverseRelations"] == bureau_read.RELATION_FIELDS["inverseRelations"]


def test_the_comment_window_is_linear_ops_one_window():
    tree = selection_tree(linear_ops.COMMENT_WINDOW_GQL)
    assert tree["comments"] == bureau_read.CARD_FIELDS["comments"]


# ── the copies: `door_reads`' Linear reads select exactly the door's shape ──


class _Sent:
    """`linear_ops.gql` for the copies: every document sent, kept, answered
    with one card (one comment page, one relation page) so each copy goes
    as far as its first page and no further."""

    def __init__(self):
        self.queries: list[str] = []

    def __call__(self, query, variables=None, **_kw):
        self.queries.append(query)
        page = {"hasNextPage": False, "endCursor": None}
        node = {"identifier": "DRE-1", "state": {"name": "Queued"},
                "comments": {"pageInfo": page, "nodes": []}}
        if "workflowStates" in query:
            return {"workflowStates": {"nodes": []}}
        if "searchIssues" in query:
            return {alias: {"nodes": []} for alias in re.findall(r"(\w+):\s*searchIssues", query)}
        if re.search(r"\brelations\(", query):
            return {"issue": {"relations": {"pageInfo": page, "nodes": [
                {"type": "blocks", "issue": {"identifier": "DRE-9"},
                 "relatedIssue": {"identifier": "DRE-1"}}]}}}
        if "issue(id:" in query:
            return {"issue": {"comments": {"pageInfo": page, "nodes": []}}}
        return {"issues": {"nodes": [node], "pageInfo": page}}


def _sent_by(fn, *args, **kw) -> list[str]:
    sent = _Sent()
    with mock.patch.object(linear_ops, "gql", side_effect=sent):
        fn(*args, **kw)
    return sent.queries


CARD_AND_RELATIONS = {**bureau_read.CARD_FIELDS, **bureau_read.RELATION_FIELDS}


@pytest.mark.parametrize("comments", [50, 10, "all"])
def test_linear_cards_selects_exactly_the_doors_card(comments):
    [plain] = _sent_by(door_reads.linear_cards, ["DRE-1"], comments=comments)
    assert _node_selection(plain) == bureau_read.CARD_FIELDS
    [related] = _sent_by(door_reads.linear_cards, ["DRE-1"], comments=comments,
                         relations=True)
    assert _node_selection(related) == CARD_AND_RELATIONS


def test_linear_cards_pages_older_comments_in_the_doors_comment_shape():
    """A thread past its first page is read on in `_COMMENTS`' own shape."""
    sent = _Sent()
    answers = iter([
        {"issues": {"nodes": [{"identifier": "DRE-1", "comments": {
            "pageInfo": {"hasNextPage": True, "endCursor": "c100"}, "nodes": []}}]}},
        {"issue": {"comments": {"pageInfo": {"hasNextPage": False, "endCursor": None},
                                "nodes": []}}},
    ])

    def gql(query, variables=None, **_kw):
        sent(query, variables)
        return next(answers)
    with mock.patch.object(linear_ops, "gql", side_effect=gql):
        door_reads.linear_cards(["DRE-1"], comments="all")
    older = sent.queries[1]
    tree = selection_tree(older[older.index("{") + 1:])
    assert tree["issue"]["comments"] == bureau_read.CARD_FIELDS["comments"]


def test_door_reads_relation_page_is_reconciles():
    """The inline page, its top-up and its bound are `reconcile`'s own
    (DRE-5379): `door_reads` cannot import `reconcile`, so they are held
    equal here, the number as well as the selection."""
    assert door_reads.INVERSE_PAGE == reconcile.INVERSE_PAGE
    assert door_reads.INVERSE_TOPUP_PAGES == reconcile.INVERSE_TOPUP_PAGES
    assert door_reads.INVERSE_TOPUP_PAGE == reconcile.INVERSE_TOPUP_PAGE
    assert door_reads._INVERSE_RELATIONS_GQL == reconcile.INVERSE_RELATIONS_GQL
    assert door_reads._INVERSE_TOPUP_QUERY == reconcile._INVERSE_TOPUP_QUERY


def test_linear_cards_tops_a_full_relation_page_up_in_the_doors_shape():
    sent = _Sent()
    full = {"hasNextPage": True, "endCursor": "r20"}
    answers = iter([
        {"issues": {"nodes": [{"identifier": "DRE-1", "inverseRelations": {
            "pageInfo": full, "nodes": []},
            "comments": {"pageInfo": {"hasNextPage": False}, "nodes": []}}]}},
        {"issue": {"inverseRelations": {"pageInfo": {"hasNextPage": False, "endCursor": None},
                                        "nodes": []}}},
    ])

    def gql(query, variables=None, **_kw):
        sent(query, variables)
        return next(answers)
    with mock.patch.object(linear_ops, "gql", side_effect=gql):
        door_reads.linear_cards(["DRE-1"], relations=True)
    rest = sent.queries[1]
    tree = selection_tree(rest[rest.index("{") + 1:])
    assert tree["issue"] == bureau_read.RELATION_FIELDS


@pytest.mark.parametrize("relations", [False, True])
def test_linear_board_selects_exactly_the_doors_card(relations):
    [sent] = _sent_by(door_reads.linear_board, ["Queued"], relations=relations)
    assert _node_selection(sent) == (CARD_AND_RELATIONS if relations
                                     else bureau_read.CARD_FIELDS)


def test_linear_dependents_hands_back_the_doors_card_with_relations():
    relations, cards = _sent_by(door_reads.linear_dependents, "DRE-9")
    assert re.search(r"\brelations\(", relations)
    assert _node_selection(cards) == CARD_AND_RELATIONS


def test_linear_search_selects_exactly_the_doors_search_node():
    """One aliased `searchIssues` per term, each numbered here so the parser
    keeps every one of them apart."""
    [sent] = _sent_by(door_reads.linear_search, ["one", "two", "three"])
    aliases = re.findall(r"(\w+):\s*searchIssues\(", sent)
    assert len(aliases) == len(set(aliases)) == 3
    numbered = iter(range(3))
    apart = re.sub(r"searchIssues\(", lambda _m: f"searchIssues{next(numbered)}(", sent)
    tree = selection_tree(apart[apart.index("{") + 1:])
    for i in range(3):
        assert tree[f"searchIssues{i}"] == {"nodes": bureau_read.SEARCH_FIELDS}


@pytest.mark.parametrize("kw", [{}, {"team_id": "team-uuid"}, {"team_key": "DRE"}])
def test_linear_workflow_states_selects_exactly_the_doors_state(kw):
    [sent] = _sent_by(door_reads.linear_workflow_states, **kw)
    assert _node_selection(sent, "workflowStates") == bureau_read.WORKFLOW_STATE_FIELDS


@pytest.mark.parametrize("comments", [0, 5, 50])
@pytest.mark.parametrize("include_archived", [False, True])
def test_linear_children_selects_exactly_the_doors_card(comments, include_archived):
    """Each child is `/cards`' node (DRE-9553). `trashed` is selected only so
    the copy can leave a trashed child out, and is never handed back."""
    for relations, door in ((False, bureau_read.CARD_FIELDS), (True, CARD_AND_RELATIONS)):
        [sent] = _sent_by(door_reads.linear_children, "DRE-1", comments=comments,
                          relations=relations, include_archived=include_archived)
        tree = selection_tree(sent[sent.index("{") + 1:])
        children = tree["issue"]["children"]
        assert set(children) == {"pageInfo", "nodes"}
        nodes = dict(children["nodes"])
        assert nodes.pop("trashed", "absent") is None
        assert nodes == door


def test_linear_lane_history_selects_exactly_the_doors_lane_history():
    """Each card's `history` is read as `/lane-history` serves it (DRE-9553),
    in one batch of `issues` that names archived cards too, as `issue(id:)`
    and the door's `Archived` lane do."""
    [sent] = _sent_by(door_reads.linear_lane_history, ["DRE-1"], first=20)
    assert _node_selection(sent) == bureau_read.LANE_HISTORY_FIELDS
    assert "history(first: 20)" in sent
    assert re.search(r"issues\(first: %d, includeArchived: true," % door_reads._history_batch(20),
                     sent)
    assert re.search(r"number:\s*\{in:\s*\$numbers\}", sent)


# ── the values ──────────────────────────────────────────────────────────────


def _project(node, shape):
    """`node` cut down to `shape`'s paths — what a reader of that selection sees."""
    if shape is None or node is None:
        return node
    out = {}
    for key, sub in shape.items():
        value = node.get(key)
        if key == "nodes" and isinstance(sub, dict):
            out[key] = [_project(item, sub) for item in value]
        else:
            out[key] = _project(value, sub)
    return out


@pytest.fixture
def door(monkeypatch):
    for name in ("BUREAU_READ", "BUREAU_READ_URL", "BUREAU_PIPELINE_REF"):
        monkeypatch.delenv(name, raising=False)
    bureau_read.reset_for_tests()
    with FakeIssuer() as issuer, FakeDoor() as fake:
        for key, value in door_env(door_url=fake.url, issuer=issuer, mode="on").items():
            monkeypatch.setenv(key, value)
        yield fake
    bureau_read.reset_for_tests()


def _linear_read(fn, connection_key, *args):
    with mock.patch.object(linear_ops, "gql", return_value={"issues": WORLD[connection_key]}):
        return fn(*args)


def test_the_door_board_equals_what_the_board_read_hands_the_sweep(door):
    door.routes["/board"] = (200, WORLD["door_work"])
    served = bureau_read.board(reconcile.DOOR_WORK_LANES, max_age=120).nodes
    linear = _linear_read(reconcile._fetch_active_cards, "linear_active", reconcile.DOOR_WORK_LANES)
    assert [_project(n, ACTIVE) for n in served] == [_project(n, ACTIVE) for n in linear]


def test_the_door_backlog_equals_what_the_backlog_read_hands_the_gate(door):
    door.routes["/board"] = (200, WORLD["door_backlog"])
    served = bureau_read.board(["Backlog"], max_age=120, relations=True).nodes
    linear = _linear_read(reconcile._fetch_backlog_linear, "linear_backlog", None)
    assert [_project(n, BACKLOG) for n in served] == [_project(n, BACKLOG) for n in linear]


def test_the_sweeps_readers_answer_the_same_off_either_rendering(door):
    """Not just equal bytes: the gate's own readers agree on both."""
    door.routes["/board"] = (200, WORLD["door_backlog"])
    served = bureau_read.board(["Backlog"], max_age=120, relations=True).nodes[0]
    linear = _linear_read(reconcile._fetch_backlog_linear, "linear_backlog", None)[0]
    for reader in (reconcile.card_comment_bodies, reconcile.card_repo,
                   reconcile.prose_blockers.relation_blockers,
                   reconcile.prose_blockers.relations_unknown,
                   reconcile.has_unresolved_blocker):
        assert reader(served) == reader(linear), reader.__name__
    assert linear_ops.window_is_partial(served["comments"]) is True
