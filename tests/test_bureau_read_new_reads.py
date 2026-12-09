"""RED-first: the read client's three new reads (DRE-9552) — a card's children
(DRE-9302's route), a card's lane history (DRE-9304's) and comment search
(DRE-9301's), the reads DRE-9298 added to the console's read door.

What these pin, against the fake door (`tests/bureau_read_fakes.py`), through
real HTTP on 127.0.0.1:

* the path and the query each read sends, and the max-age header;
* each accepts only the shape the console serves, whole: a node missing a
  leaf is `malformed`, never a partial answer, and `fromState` is the one
  nullable leaf the lane-history shape adds;
* every door UNKNOWN is `ReadUnknown` with the door's reason and, in mode
  `on`, one `read-fallback:` line naming the read; mode `off` and `shadow`
  ask nothing and print nothing;
* a `scope=fleet` refusal, and a `scope=repo` 404 on the two card reads, is
  UNKNOWN for that one read and the door stays in use;
* out-of-range arguments are `ValueError` before any request, in every mode;
* only the readers DRE-9554 moved call them: `reconcile.py` and
  `repo_held_epics.py` reach `children` / `lane_history` through the
  door-first wrapper, nothing calls `bureau_read` for the three directly, and
  nothing calls `comment_search` yet.

Run: cd bureau-pipeline && python3 -m pytest tests/test_bureau_read_new_reads.py -v
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import bureau_read  # noqa: E402
from bureau_read_fakes import (  # noqa: E402
    FakeDoor, FakeIssuer, card, comment_hit, door_env, lane_history_node, lane_move)

LINE = re.compile(
    r'^read-fallback: reader="(?P<reader>[^"]+)" read=(?P<read>\S+) reason=(?P<reason>\S+)$')

WORLD = {
    "DRE-1": card("DRE-1", "In Progress"),
    "DRE-2": card("DRE-2", "Todo", parent="DRE-1", created="2026-09-03T00:00:00.000Z"),
    "DRE-3": card("DRE-3", "Archived", parent="DRE-1", created="2026-09-02T00:00:00.000Z"),
    "DRE-4": card("DRE-4", "Done", parent="DRE-1", created="2026-09-02T00:00:00.000Z"),
    "DRE-5": card("DRE-5", "Done"),
}

MOVES = {
    "DRE-1": [lane_move("2026-11-03T00:00:00.000Z", "In Progress", "Queued"),
              lane_move("2026-11-02T00:00:00.000Z", "Queued", "Green Light"),
              lane_move("2026-11-01T00:00:00.000Z", "Green Light", None)],
    "DRE-5": [lane_move("2026-11-04T00:00:00.000Z", "Done", "In Review")],
}

HITS = [
    comment_hit("c-2", "DRE-1", "🧭 routing-verdict: FLEET",
                created="2026-11-21T00:00:00.000Z", labels=("repo:bureau-pipeline",)),
    comment_hit("c-1", "DRE-5", "🧭 routing-verdict: PARKED",
                created="2026-11-20T00:00:00.000Z"),
]

SINCE = "2026-11-01T00:00:00Z"


@pytest.fixture(autouse=True)
def _fresh_client(monkeypatch):
    for name in ("BUREAU_READ", "BUREAU_READ_URL", "BUREAU_READ_AUDIENCE",
                 "BUREAU_PIPELINE_REF", "ACTIONS_ID_TOKEN_REQUEST_URL",
                 "ACTIONS_ID_TOKEN_REQUEST_TOKEN", "GITHUB_REPOSITORY",
                 "GITHUB_EVENT_NAME", "GITHUB_HEAD_REF", "GITHUB_WORKFLOW", "GITHUB_JOB",
                 "BUREAU_READ_TOKEN_BROKER", "BUREAU_READ_TOKEN_BROKER_SECRET",
                 "BUREAU_READ_LINES_FILE"):
        monkeypatch.delenv(name, raising=False)
    bureau_read.reset_for_tests()
    yield
    bureau_read.reset_for_tests()


def _point(monkeypatch, door, issuer, **kw):
    for key, value in door_env(door_url=door.url, issuer=issuer, **kw).items():
        monkeypatch.setenv(key, value)


def _door() -> FakeDoor:
    door = FakeDoor(WORLD)
    door.lane_history = dict(MOVES)
    door.comment_search = [dict(h) for h in HITS]
    return door


def _lines(err: str) -> list[dict]:
    out = []
    for raw in err.splitlines():
        if raw.startswith(bureau_read.FALLBACK_TAG):
            match = LINE.match(raw)
            assert match, f"not the contract's shape: {raw!r}"
            out.append(match.groupdict())
    return out


def _unknown(call) -> bureau_read.ReadUnknown:
    with pytest.raises(bureau_read.ReadUnknown) as caught:
        call()
    return caught.value


def _children(**kw):
    return bureau_read.children("DRE-1", max_age=bureau_read.CHILDREN_MAX_AGE, **kw)


def _lane_history(**kw):
    return bureau_read.lane_history(["DRE-5", "DRE-1"],
                                    max_age=bureau_read.LANE_HISTORY_MAX_AGE, **kw)


def _comment_search(**kw):
    return bureau_read.comment_search("routing-verdict", since=SINCE,
                                      max_age=bureau_read.COMMENT_SEARCH_MAX_AGE, **kw)


#: (the read's name as the line spells it, its route key in `door.routes`,
#: a call of it, how the door answers it UNKNOWN with `reason`).
READS = [
    ("children", "children", _children,
     lambda door, reason: door.unknown(reason)),
    ("lane-history", "/lane-history", _lane_history,
     lambda door, reason: door.unknown(reason)),
    ("comment-search", "/comment-search", _comment_search,
     lambda door, reason: (200, door.comment_search_envelope(verdict="UNKNOWN",
                                                             reason=reason))),
]
READ_IDS = [r[0] for r in READS]


# ── the contract's constants ────────────────────────────────────────────────


def test_the_paths_ages_and_shapes_are_the_contracts():
    assert bureau_read.CHILDREN_PATH == "/cards/{identifier}/children"
    assert bureau_read.LANE_HISTORY_PATH == "/lane-history"
    assert bureau_read.COMMENT_SEARCH_PATH == "/comment-search"
    assert (bureau_read.CHILDREN_MAX_AGE, bureau_read.LANE_HISTORY_MAX_AGE,
            bureau_read.COMMENT_SEARCH_MAX_AGE) == (120, 120, 120)
    assert bureau_read.LANE_HISTORY_FIELDS == {
        "identifier": None,
        "history": {"pageInfo": {"hasNextPage": None},
                    "nodes": {"createdAt": None, "fromState": {"name": None},
                              "toState": {"name": None}}}}
    assert bureau_read.COMMENT_SEARCH_FIELDS == COMMENT_SHAPE


def test_none_of_the_three_is_asked_again():
    """Their unknowns wait on a console proof, not a sync's trailing seconds."""
    assert bureau_read.ASK_AGAIN_READS == frozenset(
        {"board", "cards", "dependents", "workflow-states"})


# ── FRESH: the whole answer, and the request that asked for it ──────────────


def test_children_returns_every_child_whole_and_asks_the_contracts_request(monkeypatch):
    with FakeIssuer() as issuer, _door() as door:
        _point(monkeypatch, door, issuer)
        read = bureau_read.children("dre-1", max_age=120, comments=5)
    # Every lane the store holds, Archived included; oldest first, then id.
    assert [n["identifier"] for n in read.nodes] == ["DRE-3", "DRE-4", "DRE-2"]
    assert read.nodes[0] == {k: v for k, v in WORLD["DRE-3"].items()
                             if k != "inverseRelations"}
    (asked,) = door.requests
    assert asked["path"] == "/api/v1/pipeline/cards/DRE-1/children"
    assert asked["query"] == {"scope": "repo", "comments": "5", "relations": "0"}
    assert asked["headers"]["x-bureau-max-age"] == "120"
    assert "x-bureau-relations-max-age" not in asked["headers"]
    assert bureau_read.served() == 1


def test_children_with_relations_asks_relations_and_their_age(monkeypatch):
    with FakeIssuer() as issuer, _door() as door:
        _point(monkeypatch, door, issuer)
        read = bureau_read.children("DRE-1", max_age=120, relations=True,
                                    scope="fleet")
    assert all("inverseRelations" in n for n in read.nodes)
    (asked,) = door.requests
    assert asked["query"] == {"scope": "fleet", "comments": "0", "relations": "1"}
    assert asked["headers"]["x-bureau-relations-max-age"] == str(
        bureau_read.RELATIONS_MAX_AGE)


def test_children_with_relations_lacking_inverse_relations_is_malformed(monkeypatch):
    with FakeIssuer() as issuer, _door() as door:
        door.routes["children"] = (200, door.envelope(
            [{k: v for k, v in WORLD["DRE-2"].items() if k != "inverseRelations"}]))
        _point(monkeypatch, door, issuer)
        caught = _unknown(lambda: bureau_read.children("DRE-1", max_age=120,
                                                       relations=True))
    assert caught.reason == "malformed"


def test_children_of_a_card_with_none_is_an_empty_whole_answer(monkeypatch):
    with FakeIssuer() as issuer, _door() as door:
        _point(monkeypatch, door, issuer)
        assert bureau_read.children("DRE-5", max_age=120).nodes == []


def test_lane_history_returns_one_node_per_id_in_the_order_asked(monkeypatch):
    with FakeIssuer() as issuer, _door() as door:
        _point(monkeypatch, door, issuer)
        read = bureau_read.lane_history(["dre-5", "DRE-1"], max_age=120, first=2)
    assert read.nodes == [lane_history_node("DRE-5", MOVES["DRE-5"], first=2),
                          lane_history_node("DRE-1", MOVES["DRE-1"], first=2)]
    assert read.nodes[1]["history"]["pageInfo"] == {"hasNextPage": True, "endCursor": None}
    (asked,) = door.requests
    assert asked["path"] == "/api/v1/pipeline/lane-history"
    assert asked["query"] == {"ids": "DRE-5,DRE-1", "first": "2", "scope": "repo"}
    assert asked["headers"]["x-bureau-max-age"] == "120"


def test_lane_history_first_defaults_to_50(monkeypatch):
    with FakeIssuer() as issuer, _door() as door:
        _point(monkeypatch, door, issuer)
        _lane_history()
    assert door.requests[0]["query"]["first"] == "50"


def test_lane_history_asks_a_duplicate_id_once_so_the_answer_can_be_shorter(monkeypatch):
    """Duplicates are dropped, case-insensitively, before the ask: one node per
    DISTINCT card, in the order each was first named — not one per entry."""
    with FakeIssuer() as issuer, _door() as door:
        _point(monkeypatch, door, issuer)
        read = bureau_read.lane_history(["DRE-1", "dre-1", "DRE-5", "DRE-1"],
                                        max_age=120)
    assert [n["identifier"] for n in read.nodes] == ["DRE-1", "DRE-5"]
    (asked,) = door.requests
    assert asked["query"]["ids"] == "DRE-1,DRE-5"


def test_lane_history_bounds_distinct_ids_not_entries(monkeypatch):
    """51 entries naming 50 distinct cards is within the bound."""
    fifty = [f"DRE-{i}" for i in range(1, 51)]
    with FakeIssuer() as issuer, _door() as door:
        door.routes["/lane-history"] = (200, door.envelope(
            [lane_history_node(i) for i in fifty]))
        _point(monkeypatch, door, issuer)
        read = bureau_read.lane_history(fifty + ["DRE-1"], max_age=120)
    assert len(read.nodes) == 50


def test_lane_history_answering_other_ids_or_order_is_malformed(monkeypatch):
    with FakeIssuer() as issuer, _door() as door:
        door.routes["/lane-history"] = (200, door.envelope(
            [lane_history_node("DRE-1", MOVES["DRE-1"]),
             lane_history_node("DRE-5", MOVES["DRE-5"])]))
        _point(monkeypatch, door, issuer)
        caught = _unknown(_lane_history)
    assert caught.reason == "malformed"


def test_comment_search_returns_every_match_and_asks_the_contracts_request(monkeypatch):
    with FakeIssuer() as issuer, _door() as door:
        _point(monkeypatch, door, issuer)
        read = bureau_read.comment_search(
            "routing-verdict", since=SINCE, until="2026-11-30T00:00:00+00:00",
            starts_with="🧭", label="repo:bureau-pipeline", scope="fleet", max_age=120)
    assert read.nodes == HITS
    (asked,) = door.requests
    assert asked["path"] == "/api/v1/pipeline/comment-search"
    assert asked["query"] == {"contains": "routing-verdict", "since": SINCE,
                              "until": "2026-11-30T00:00:00+00:00", "starts_with": "🧭",
                              "label": "repo:bureau-pipeline", "scope": "fleet"}
    assert asked["headers"]["x-bureau-max-age"] == "120"


def test_comment_search_sends_only_the_optional_parameters_given(monkeypatch):
    with FakeIssuer() as issuer, _door() as door:
        _point(monkeypatch, door, issuer)
        _comment_search()
    assert door.requests[0]["query"] == {"contains": "routing-verdict", "since": SINCE,
                                         "scope": "repo"}


def test_comment_search_returns_unproved_as_served(monkeypatch):
    with FakeIssuer() as issuer, _door() as door:
        door.routes["/comment-search"] = (200, door.comment_search_envelope(HITS,
                                                                            unproved=7))
        _point(monkeypatch, door, issuer)
        read = _comment_search()
    assert read.raw["unproved"] == 7
    assert read.nodes == HITS


def test_comment_search_with_no_match_is_an_empty_whole_answer(monkeypatch):
    with FakeIssuer() as issuer, _door() as door:
        door.routes["/comment-search"] = (200, door.comment_search_envelope([]))
        _point(monkeypatch, door, issuer)
        read = _comment_search()
    assert read.nodes == []
    assert read.raw["unproved"] == 0


@pytest.mark.parametrize("unproved", [None, "3", True, -1, "missing"])
def test_comment_search_without_the_doors_unproved_integer_is_malformed(monkeypatch,
                                                                        unproved):
    with FakeIssuer() as issuer, _door() as door:
        env = door.comment_search_envelope(HITS)
        if unproved == "missing":
            del env["unproved"]
        else:
            env["unproved"] = unproved
        door.routes["/comment-search"] = (200, env)
        _point(monkeypatch, door, issuer)
        caught = _unknown(_comment_search)
    assert caught.reason == "malformed"


def test_comment_search_without_comments_is_malformed(monkeypatch):
    """An envelope that carries `issues` and no `comments` is not this route's."""
    with FakeIssuer() as issuer, _door() as door:
        door.routes["/comment-search"] = (200, door.envelope(HITS))
        _point(monkeypatch, door, issuer)
        caught = _unknown(_comment_search)
    assert caught.reason == "malformed"


# ── whole or malformed: never a partial answer ──────────────────────────────


def _leaf_paths(shape, prefix=()):
    for key, sub in shape.items():
        if isinstance(sub, dict):
            yield from _leaf_paths(sub, prefix + (key,))
        else:
            yield prefix + (key,)


def _without(node, path):
    """`node` with the leaf at `path` removed (`nodes` steps into item 0)."""
    node = json.loads(json.dumps(node))
    here = node
    for key in path[:-1]:
        here = here[key]
        if key == "nodes":
            here = here[0]
    del here[path[-1]]
    return node


#: A child that carries a node under every `nodes` connection, so every leaf
#: of CARD_FIELDS is present to be taken away.
FULL_CHILD = card("DRE-2", "Todo", parent="DRE-1", labels=("repo:x",), children=True,
                  comments=("hello",))


@pytest.mark.parametrize("path", list(_leaf_paths(bureau_read.CARD_FIELDS)),
                         ids=lambda p: ".".join(p))
def test_a_child_missing_any_card_field_is_malformed(monkeypatch, path):
    child = {k: v for k, v in FULL_CHILD.items() if k != "inverseRelations"}
    with FakeIssuer() as issuer, _door() as door:
        door.routes["children"] = (200, door.envelope([child, _without(child, path)]))
        _point(monkeypatch, door, issuer)
        caught = _unknown(lambda: _children())
    assert caught.reason == "malformed", path
    assert bureau_read.served() == 0


def test_a_whole_full_child_is_accepted(monkeypatch):
    child = {k: v for k, v in FULL_CHILD.items() if k != "inverseRelations"}
    with FakeIssuer() as issuer, _door() as door:
        door.routes["children"] = (200, door.envelope([child]))
        _point(monkeypatch, door, issuer)
        assert _children().nodes == [child]


def test_a_lane_move_missing_to_state_name_is_malformed(monkeypatch):
    node = lane_history_node("DRE-5", MOVES["DRE-5"])
    del node["history"]["nodes"][0]["toState"]["name"]
    with FakeIssuer() as issuer, _door() as door:
        door.routes["/lane-history"] = (200, door.envelope(
            [node, lane_history_node("DRE-1", MOVES["DRE-1"])]))
        _point(monkeypatch, door, issuer)
        caught = _unknown(_lane_history)
    assert caught.reason == "malformed"


def test_a_lane_move_whose_to_state_is_null_is_malformed(monkeypatch):
    node = lane_history_node("DRE-5", MOVES["DRE-5"])
    node["history"]["nodes"][0]["toState"] = None
    with FakeIssuer() as issuer, _door() as door:
        door.routes["/lane-history"] = (200, door.envelope(
            [node, lane_history_node("DRE-1", MOVES["DRE-1"])]))
        _point(monkeypatch, door, issuer)
        caught = _unknown(_lane_history)
    assert caught.reason == "malformed"


def test_a_lane_move_whose_from_state_is_null_is_accepted(monkeypatch):
    with FakeIssuer() as issuer, _door() as door:
        _point(monkeypatch, door, issuer)
        read = _lane_history()
    moves = read.nodes[1]["history"]["nodes"]
    assert moves[-1]["fromState"] is None
    assert moves == MOVES["DRE-1"]


def test_from_state_is_nullable_only_in_the_lane_history_shape():
    assert "fromState" not in bureau_read._NULLABLE


def test_a_comment_missing_its_cards_identifier_is_malformed(monkeypatch):
    broken = json.loads(json.dumps(HITS))
    del broken[1]["issue"]["identifier"]
    with FakeIssuer() as issuer, _door() as door:
        door.routes["/comment-search"] = (200, door.comment_search_envelope(broken))
        _point(monkeypatch, door, issuer)
        caught = _unknown(_comment_search)
    assert caught.reason == "malformed"


#: The contract's COMMENT_SEARCH_FIELDS, written out: the shape DRE-9301 serves.
COMMENT_SHAPE = {"id": None, "createdAt": None, "body": None,
                 "issue": {"identifier": None, "labels": {"nodes": {"name": None}}}}


@pytest.mark.parametrize("path", list(_leaf_paths(COMMENT_SHAPE)),
                         ids=lambda p: ".".join(p))
def test_a_comment_missing_any_field_is_malformed(monkeypatch, path):
    with FakeIssuer() as issuer, _door() as door:
        door.routes["/comment-search"] = (200, door.comment_search_envelope(
            [HITS[0], _without(HITS[1] | {"issue": {
                "identifier": "DRE-5", "labels": {"nodes": [{"name": "x"}]}}}, path)]))
        _point(monkeypatch, door, issuer)
        caught = _unknown(_comment_search)
    assert caught.reason == "malformed", path


# ── UNKNOWN: the door's reason, one line in mode on ─────────────────────────

NEW_REASONS = ["children-unproved", "history-unproved", "thread-unproved",
               "too-many-matches", "reread-pending", "missing-field", "stale"]


@pytest.mark.parametrize("reason", NEW_REASONS)
@pytest.mark.parametrize("read,route,call,arrange", READS, ids=READ_IDS)
def test_each_unknown_reason_is_read_unknown_and_one_line(monkeypatch, capsys, read,
                                                          route, call, arrange, reason):
    with FakeIssuer() as issuer, _door() as door:
        door.routes[route] = arrange(door, reason)
        _point(monkeypatch, door, issuer)
        caught = _unknown(call)
        # Asked once: none of the three is asked again, `stale` included.
        assert len(door.requests) == 1
    assert caught.reason == reason and not caught.skip
    lines = _lines(capsys.readouterr().err)
    assert [(ln["read"], ln["reason"]) for ln in lines] == [(read, reason)]
    assert [(r, why) for _, r, why in bureau_read.fallbacks()] == [(read, reason)]
    assert bureau_read.disabled_reason() is None


@pytest.mark.parametrize("read,route,call,arrange", READS, ids=READ_IDS)
def test_linear_hold_is_a_skip_and_prints_no_line(monkeypatch, capsys, read, route,
                                                  call, arrange):
    with FakeIssuer() as issuer, _door() as door:
        door.routes[route] = arrange(door, bureau_read.LINEAR_HOLD)
        _point(monkeypatch, door, issuer)
        caught = _unknown(call)
    assert caught.reason == bureau_read.LINEAR_HOLD and caught.skip
    assert _lines(capsys.readouterr().err) == []


@pytest.mark.parametrize("read,route,call,arrange", READS, ids=READ_IDS)
def test_a_fresh_answer_older_than_max_age_is_stale(monkeypatch, capsys, read, route,
                                                    call, arrange):
    with FakeIssuer() as issuer, _door() as door:
        door.age = 500.0
        _point(monkeypatch, door, issuer)
        caught = _unknown(call)
        assert len(door.requests) == 1
    assert caught.reason == "stale"
    assert [(ln["read"], ln["reason"]) for ln in _lines(capsys.readouterr().err)] == [
        (read, "stale")]


@pytest.mark.parametrize("mode", ["off", "shadow"])
@pytest.mark.parametrize("read,route,call,arrange", READS, ids=READ_IDS)
def test_off_and_shadow_ask_nothing_and_print_nothing(monkeypatch, capsys, mode, read,
                                                      route, call, arrange):
    with FakeIssuer() as issuer, _door() as door:
        _point(monkeypatch, door, issuer, mode=mode)
        _unknown(call)
        assert door.requests == []
        assert issuer.requests == []
    assert _lines(capsys.readouterr().err) == []
    assert bureau_read.fallbacks() == []


@pytest.mark.parametrize("read,route,call,arrange", READS, ids=READ_IDS)
def test_a_pull_request_run_asks_nothing(monkeypatch, capsys, read, route, call, arrange):
    with FakeIssuer() as issuer, _door() as door:
        _point(monkeypatch, door, issuer)
        monkeypatch.setenv("GITHUB_EVENT_NAME", "pull_request")
        monkeypatch.setenv("GITHUB_HEAD_REF", "agent/DRE-1-something")
        _unknown(call)
        assert door.requests == []
    assert [(ln["read"], ln["reason"]) for ln in _lines(capsys.readouterr().err)] == [
        (read, "pull-request")]


# ── scope: a refusal is UNKNOWN for that one read ───────────────────────────


@pytest.mark.parametrize("status,reason", [(401, "refused"), (403, "refused"),
                                           (404, "not-found")])
@pytest.mark.parametrize("read,route,call,arrange", READS, ids=READ_IDS)
def test_a_fleet_refusal_is_unknown_and_the_door_stays_in_use(monkeypatch, capsys, read,
                                                              route, call, arrange,
                                                              status, reason):
    with FakeIssuer() as issuer, _door() as door:
        door.routes[route] = (status, {"error": {"code": "FORBIDDEN"}})
        _point(monkeypatch, door, issuer)
        caught = _unknown(lambda: call(scope="fleet"))
        assert door.requests[0]["query"]["scope"] == "fleet"
        assert caught.reason == reason
        assert bureau_read.disabled_reason() is None
        # The next scope=repo read in the same process still asks the door.
        del door.routes[route]
        call()
        assert len(door.requests) == 2
        assert door.requests[-1]["query"]["scope"] == "repo"
    assert [(ln["read"], ln["reason"]) for ln in _lines(capsys.readouterr().err)] == [
        (read, reason)]
    assert bureau_read.served() == 1


def test_a_repo_404_on_children_is_not_found_and_the_door_stays_in_use(monkeypatch):
    with FakeIssuer() as issuer, _door() as door:
        _point(monkeypatch, door, issuer)
        caught = _unknown(lambda: bureau_read.children("DRE-404", max_age=120))
        assert caught.reason == "not-found"
        assert bureau_read.disabled_reason() is None
        _children()
        assert len(door.requests) == 2


def test_a_repo_404_on_lane_history_is_not_found_and_the_door_stays_in_use(monkeypatch):
    with FakeIssuer() as issuer, _door() as door:
        _point(monkeypatch, door, issuer)
        caught = _unknown(lambda: bureau_read.lane_history(["DRE-404"], max_age=120))
        assert caught.reason == "not-found"
        assert bureau_read.disabled_reason() is None
        _lane_history()
        assert len(door.requests) == 2


def test_a_repo_403_still_stops_the_door(monkeypatch):
    """Only a `scope=fleet` refusal is the door declining a scope."""
    with FakeIssuer() as issuer, _door() as door:
        door.routes["children"] = (403, {"error": {"code": "FORBIDDEN"}})
        _point(monkeypatch, door, issuer)
        assert _unknown(_children).reason == "refused"
        assert bureau_read.disabled_reason() == "refused"
        assert _unknown(_lane_history).reason == "unavailable"
        assert len(door.requests) == 1


# ── arguments are checked before anything is asked ──────────────────────────

BAD_CALLS = [
    ("lane-history ids empty",
     lambda: bureau_read.lane_history([], max_age=120)),
    ("lane-history 51 ids",
     lambda: bureau_read.lane_history([f"DRE-{i}" for i in range(1, 52)], max_age=120)),
    ("lane-history first 0",
     lambda: bureau_read.lane_history(["DRE-1"], max_age=120, first=0)),
    ("lane-history first 251",
     lambda: bureau_read.lane_history(["DRE-1"], max_age=120, first=251)),
    ("lane-history scope",
     lambda: bureau_read.lane_history(["DRE-1"], max_age=120, scope="tenant")),
    ("comment-search empty contains",
     lambda: bureau_read.comment_search("  ", since=SINCE, max_age=120)),
    ("comment-search since without offset",
     lambda: bureau_read.comment_search("x", since="2026-11-01T00:00:00", max_age=120)),
    ("comment-search since a date",
     lambda: bureau_read.comment_search("x", since="2026-11-01", max_age=120)),
    ("comment-search until without offset",
     lambda: bureau_read.comment_search("x", since=SINCE, until="2026-11-02T00:00:00",
                                        max_age=120)),
    ("comment-search scope",
     lambda: bureau_read.comment_search("x", since=SINCE, max_age=120, scope="all")),
    ("children scope",
     lambda: bureau_read.children("DRE-1", max_age=120, scope="team")),
    ("children comments 51",
     lambda: bureau_read.children("DRE-1", max_age=120, comments=51)),
    ("children comments -1",
     lambda: bureau_read.children("DRE-1", max_age=120, comments=-1)),
    ("children no identifier",
     lambda: bureau_read.children(" ", max_age=120)),
]


@pytest.mark.parametrize("mode", ["off", "shadow", "on"])
@pytest.mark.parametrize("name,call", BAD_CALLS, ids=[b[0] for b in BAD_CALLS])
def test_out_of_range_arguments_raise_before_any_request(monkeypatch, capsys, mode,
                                                         name, call):
    with FakeIssuer() as issuer, _door() as door:
        _point(monkeypatch, door, issuer, mode=mode)
        with pytest.raises(ValueError):
            call()
        assert door.requests == []
        assert issuer.requests == []
    assert _lines(capsys.readouterr().err) == []


def test_the_edges_of_each_range_are_asked(monkeypatch):
    with FakeIssuer() as issuer, _door() as door:
        _point(monkeypatch, door, issuer)
        bureau_read.lane_history(["DRE-1"], max_age=120, first=1)
        # Fifty DISTINCT identifiers: duplicates are asked once, so fifty
        # copies of one id would test a single-id ask, not the upper edge.
        fifty = [f"DRE-{i}" for i in range(1, 51)]
        door.routes["/lane-history"] = (200, door.envelope(
            [lane_history_node(i) for i in fifty]))
        read = bureau_read.lane_history(fifty, max_age=120, first=250)
        assert [n["identifier"] for n in read.nodes] == fifty
        assert door.requests[-1]["query"]["ids"] == ",".join(fifty)
        del door.routes["/lane-history"]
        bureau_read.children("DRE-1", max_age=120, comments=50)
        bureau_read.comment_search("x", since="2026-11-01T00:00:00-07:00", max_age=120)
    assert len(door.requests) == 4


# ── only the moved readers call them ────────────────────────────────────────

#: The readers DRE-9554 and DRE-9555 (`linear_ops`' four children commands
#: and its `lane_history`) moved onto the door's children and lane-history
#: reads, through the door-first wrapper, DRE-9556 the proof dispatcher's
#: and proof-overdue's epic-children and lane-history reads, and DRE-9557 the
#: epic cap's, mid-epic's, the Todo gate's and the re-review watch's, and
#: DRE-9558 the critic score's, the readiness light's, the merge-sweep gate's
#: and the card check's children reads, and DRE-9952 the automatic start's
#: read-only replay. A new reader is a card of its own,
#: and it names itself here — the guard below fails on any file not listed.
WRAPPER_CALLERS = {"scripts/reconcile.py", "scripts/repo_held_epics.py",
                   "scripts/linear_ops.py", "scripts/proof_dispatch.py",
                   "scripts/proof_overdue.py", "scripts/epic_cap.py",
                   "scripts/mid_epic.py", "scripts/epic_todo_gate.py",
                   "scripts/rereview_watch.py", "scripts/critic_score.py",
                   "scripts/groom_readiness.py", "scripts/merge_sweep_gate.py",
                   "scripts/validate_card.py", "scripts/auto_start_replay.py"}


def _callers(call: re.Pattern) -> list[str]:
    callers = []
    for path in sorted((ROOT / "scripts").rglob("*.py")):
        if path.name in ("bureau_read.py", "door_reads.py"):
            continue
        if call.search(path.read_text(encoding="utf-8", errors="replace")):
            callers.append(str(path.relative_to(ROOT)))
    return callers


def test_no_reader_calls_the_three_reads_on_bureau_read_directly():
    """A reader reaches the three through `door_reads` (DRE-9553), never
    `bureau_read` itself: the wrapper is what falls back to Linear on UNKNOWN."""
    call = re.compile(r"\b(?:bureau_read|_br|br)\.(children|lane_history|comment_search)\b"
                      r"|from bureau_read import [^\n]*\b(children|lane_history|comment_search)\b")
    assert _callers(call) == []


def test_no_reader_calls_comment_search_yet():
    """DRE-9554 moved no comment-search reader; the next card that does names
    itself by changing this test."""
    call = re.compile(r"\b(?:door_reads|_dr|dr)\.comment_search\b"
                      r"|from door_reads import [^\n]*\bcomment_search\b")
    assert _callers(call) == []


def test_only_the_moved_readers_call_children_and_lane_history():
    """DRE-9554 moved `reconcile.py` and `repo_held_epics.py` onto the wrapper's
    `children` / `lane_history`, DRE-9555 `linear_ops.py`, DRE-9556
    `proof_dispatch.py` and `proof_overdue.py`, DRE-9557 `epic_cap.py`,
    `mid_epic.py`, `epic_todo_gate.py` and `rereview_watch.py`, and DRE-9558
    `critic_score.py`, `groom_readiness.py`, `merge_sweep_gate.py` and
    `validate_card.py`, and DRE-9952 `auto_start_replay.py`; any other reader is a new move and must be declared in
    `WRAPPER_CALLERS` by the card that makes it."""
    call = re.compile(r"\b(?:door_reads|_dr|dr)\.(children|lane_history)\b"
                      r"|from door_reads import [^\n]*\b(children|lane_history)\b")
    callers = _callers(call)
    assert set(callers) <= WRAPPER_CALLERS, sorted(set(callers) - WRAPPER_CALLERS)
    # The allowlist is not a wish: each listed file really is a caller, so a
    # reader that moves back off the door shrinks the list with it.
    assert set(callers) == WRAPPER_CALLERS


# ── the proof's log line names the three ────────────────────────────────────


def test_proof_reach_says_the_line_is_printed_for_the_three_reads():
    doc = json.loads((ROOT / "config" / "proof-reach.json").read_text())
    entry = {e["tag"]: e for e in doc["log_lines"]}["read-fallback:"]
    for read in ("children", "lane-history", "comment-search"):
        assert f"`{read}`" in entry["when"], read
