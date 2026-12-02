"""linear_ops's six door-answerable reads read through the door (DRE-9310).

Six read sites in `scripts/linear_ops.py` read something the read door
already answers whole:

* `_fetch_thread`, `_comment_target` and `cmd_description` — already ask the
  door first (`card_via_door`); each one's own Linear query is now
  `door_reads.linear_cards`, with the comment count it read before;
* `_linear_state_list` — the lane lookup already asks the door first
  (`_door_state`); its own Linear query is now `door_reads.linear_workflow_states`;
* `_redispatch_in_place` and `comment_count` — never asked the door; each now
  reads through `door_reads.cards`, and `comment_count` takes the card's
  identifier rather than its UUID.

`_comment_look` keeps a Linear read of its own (DRE-9171): a write's read-back
cannot be answered by a door trailing real time.

The door and the issuer are `tests/bureau_read_fakes.py`, on 127.0.0.1. The
copies are a recorder answering from the same cards, and Linear's own
transport records every request, so a read that reaches it is seen.
"""
from __future__ import annotations

import ast
import contextlib
import copy
import io
import json
import os
import subprocess
import sys
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("LINEAR_API_KEY", "test-key")

import bureau_read  # noqa: E402
import check_linear_reads as clr  # noqa: E402
import door_reads  # noqa: E402
import linear_ops  # noqa: E402
import mid_epic  # noqa: E402
import plan_run  # noqa: E402
from bureau_read_fakes import FakeDoor, FakeIssuer, card, door_env  # noqa: E402

MINE = "repo:portico"
ME = "pipeline-key"
STATES = [{"id": "s1", "name": "Todo", "type": "unstarted"}]

#: The six rows DRE-9306 marked as moving under this card.
MOVED = ("linear_ops._comment_target", "linear_ops._fetch_thread",
         "linear_ops.cmd_description", "linear_ops._redispatch_in_place",
         "linear_ops.comment_count", "linear_ops._linear_state_list")
LOOK = "linear_ops._comment_look"
LOOK_REASON = (
    "It stays on Linear (DRE-8898): it asks whether a write landed seconds ago, which a "
    "door answer trailing real time cannot say. Kept on Linear by name: the console's "
    "store trails Linear by its sync's delay, and this read confirms a write — whether a "
    "comment sent seconds ago landed, so a counted receipt whose answer was lost is never "
    "posted twice. It reads the thread in its own body, so its read stays on Linear when "
    "DRE-9310 moves `_fetch_thread` onto the read door's copy. A new caller of this "
    "function is not a new read site.")

WORLD = (
    card("DRE-8", "In Progress", labels=(MINE, "agent:engineer"), title="Build the thing",
         description="the card's body", comments=("promoted", "ran")),
)


class Transport:
    """Linear's own transport: every request recorded, and answered as Linear
    answers the card read, the older-comments page, the workflow states, the
    viewer and the look's own thread read."""

    def __init__(self, *cards, older=None):
        self.world = {c["identifier"]: copy.deepcopy(c) for c in cards}
        self.older = dict(older or {})
        self.reads: list[tuple[str, dict]] = []

    def gql(self, query, variables=None, **_kw):
        text = " ".join(query.split())
        variables = dict(variables or {})
        self.reads.append((text, variables))
        if "workflowStates" in text:
            return {"workflowStates": {"nodes": copy.deepcopy(STATES)}}
        if "numbers" in variables:
            numbers = set(variables["numbers"])
            nodes = [copy.deepcopy(c) for i, c in self.world.items()
                     if int(i.split("-")[1]) in numbers]
            for node in nodes:
                node.pop("inverseRelations", None)
            return {"issues": {"nodes": nodes}}
        if "after" in variables:
            return {"issue": {"comments": copy.deepcopy(self.older[variables["after"]])}}
        issue = self.world.get(variables.get("id"))
        out = {"viewer": {"id": ME}}
        if "issue(" in text:
            out["issue"] = None if issue is None else {
                "comments": copy.deepcopy(issue["comments"])}
        return out

    def queries(self) -> list[str]:
        return [q for q, _v in self.reads]


class Copies:
    """`door_reads.linear_cards` and `linear_workflow_states`, answered from
    the same cards and recorded."""

    def __init__(self, *cards):
        self.world = {c["identifier"]: c for c in cards}
        self.calls: list[tuple] = []

    def linear_cards(self, ids, *, comments=50, relations=False, lops=None):
        self.calls.append(("cards", tuple(ids), comments))
        out = []
        for i in ids:
            if i in self.world:
                node = copy.deepcopy(self.world[i])
                node.pop("inverseRelations", None)
                out.append(node)
        return out

    def linear_workflow_states(self, *, team_id=None, team_key="DRE", lops=None):
        self.calls.append(("workflow-states", team_id, team_key))
        return copy.deepcopy(STATES)


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("BUREAU_READ", "BUREAU_READ_URL", "BUREAU_READ_AUDIENCE",
                 "BUREAU_PIPELINE_REF", "ACTIONS_ID_TOKEN_REQUEST_URL",
                 "ACTIONS_ID_TOKEN_REQUEST_TOKEN", "GITHUB_REPOSITORY",
                 "GITHUB_EVENT_NAME", "GITHUB_HEAD_REF", "BUREAU_READ_CARD_MAX_AGE",
                 "BUREAU_READ_CARD_SEEN_AFTER", "BUREAU_READ_LINES_FILE", "RUNNER_TEMP",
                 "BUREAU_CARD_SNAPSHOT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(bureau_read, "TOTAL_TIMEOUT", 2.0)
    monkeypatch.setitem(linear_ops._budget, "own_writes", [])
    monkeypatch.setitem(linear_ops._budget, "viewers", {})
    bureau_read.reset_for_tests()
    linear_ops.reset_pass_cache()
    linear_ops.reset_workflow_states()
    linear_ops._card_memo.clear()
    yield
    linear_ops.reset_pass_cache()
    linear_ops.reset_workflow_states()
    bureau_read.reset_for_tests()


@pytest.fixture
def linear(monkeypatch):
    stub = Transport(*WORLD)
    monkeypatch.setattr(linear_ops, "gql", stub.gql)
    return stub


@pytest.fixture
def copies(monkeypatch):
    fake = Copies(*WORLD)
    monkeypatch.setattr(door_reads, "linear_cards", fake.linear_cards)
    monkeypatch.setattr(door_reads, "linear_workflow_states", fake.linear_workflow_states)
    return fake


@contextlib.contextmanager
def door_at(monkeypatch, *cards, mode="on"):
    world = {c["identifier"]: c for c in cards}
    with FakeIssuer() as issuer, FakeDoor(world) as door:
        for key, value in door_env(door_url=door.url, issuer=issuer, mode=mode).items():
            monkeypatch.setenv(key, value)
        yield door


def _fallbacks(err: str) -> list[str]:
    return [line for line in err.splitlines() if line.startswith("read-fallback:")]


def _unknown(door: FakeDoor, reason: str = "lane-not-held") -> None:
    door.routes["/cards"] = door.unknown(reason)
    door.routes["/workflow-states"] = door.unknown(reason)


# ── each read, one runner per reader ───────────────────────────────────────
#
# Each runner calls the reader as its caller does and returns what that
# caller is given; `WANT` is what Linear's own read gave it.


def _target():
    return linear_ops._comment_target("DRE-8")


def _thread():
    nodes, _viewer = linear_ops._fetch_thread("DRE-8")
    return [n["body"] for n in nodes]


def _description():
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        linear_ops.cmd_description("DRE-8")
    return out.getvalue()


def _redispatch_with(monkeypatch):
    fired: list[dict] = []

    def fire(card, repo, **_kw):
        fired.append(plan_run.payload(card))
        return True, ""

    monkeypatch.setattr(plan_run, "fire", fire)

    def run():
        assert linear_ops._redispatch_in_place("DRE-8") is True
        got = fired[-1]
        return {k: got[k] for k in ("card_id", "identifier", "title", "description",
                                    "labels")}
    return run


def _count():
    return linear_ops.comment_count("DRE-8")


def _states():
    return linear_ops.state_id_and_type(None, "Todo", team_key="DRE")


WANT = {
    "target": "uuid-DRE-8",
    "thread": ["promoted", "ran"],
    "description": "the card's body",
    "redispatch": {"card_id": "uuid-DRE-8", "identifier": "DRE-8", "title": "Build the thing",
                   "description": "the card's body", "labels": [MINE, "agent:engineer"]},
    "count": 2,
    "states": ("s1", "unstarted"),
}
#: The door each reader asks: the card read, or the workflow states.
ENDPOINT = {name: "/cards" for name in WANT} | {"states": "/workflow-states"}
#: The max-age each reader sends the door: the step's own for the three
#: `card_via_door` readers, a dispatch's, the board's, and the state map's.
MAX_AGE = {"target": 300, "thread": 300, "description": 300,
           "redispatch": bureau_read.DISPATCH_CARDS_MAX_AGE,
           "count": bureau_read.BOARD_MAX_AGE,
           "states": bureau_read.WORKFLOW_STATES_MAX_AGE}
#: The comments each card reader asks the door, and its copy, for: what it
#: read from Linear before.
COMMENTS = {"target": 1, "thread": linear_ops.COMMENT_WINDOW, "description": 1,
            "redispatch": 50, "count": "all"}
READERS = tuple(WANT)
CARD_READERS = tuple(name for name in READERS if name != "states")


@pytest.fixture
def runner(monkeypatch):
    """`runner(name)` — the reader's runner, the step's card max-age set."""
    monkeypatch.setenv("BUREAU_READ_CARD_MAX_AGE", "300")

    def get(name):
        return {"target": _target, "thread": _thread, "description": _description,
                "redispatch": _redispatch_with(monkeypatch), "count": _count,
                "states": _states}[name]
    return get


def _copy_call(name):
    if name == "states":
        return ("workflow-states", None, "DRE")
    return ("cards", ("DRE-8",), COMMENTS[name])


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


def test_the_comment_look_sends_its_own_read_and_is_listed_kept():
    sites = clr.scan(ROOT)
    look = _rows()[LOOK]
    assert LOOK in sites
    assert (look["class"], look["card"]) == ("kept", "DRE-9171")
    assert look["reason"] == LOOK_REASON
    done = subprocess.run([sys.executable, str(ROOT / "scripts" / "check_linear_reads.py"),
                           "--root", str(ROOT)], capture_output=True, text=True, cwd=ROOT)
    out = done.stdout + done.stderr
    assert done.returncode == 0, out
    assert f"linear-reads-check: pending {LOOK}" not in out.splitlines()


def test_linear_ops_imports_door_reads_only_inside_the_functions_that_call_it():
    tree = ast.parse((ROOT / "scripts" / "linear_ops.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Import):
            assert "door_reads" not in [a.name for a in node.names]
        if isinstance(node, ast.ImportFrom):
            assert node.module != "door_reads"
    calls = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)
             and any(isinstance(i, ast.Import) and any(a.name == "door_reads" for a in i.names)
                     for i in ast.walk(n))}
    assert {"_fetch_thread", "_comment_target", "cmd_description", "_redispatch_in_place",
            "comment_count", "_linear_state_list"} <= calls


def test_the_moved_readers_own_linear_queries_are_gone():
    assert not hasattr(linear_ops, "_COMMENT_COUNT_QUERY")
    assert not hasattr(linear_ops, "_COMMENT_TARGET_QUERY")
    assert not hasattr(linear_ops, "_THREAD_QUERY")


# ── 2. mode on, the door answering: no Linear request ──────────────────────


@pytest.mark.parametrize("name", READERS)
def test_each_read_is_read_off_the_door_with_no_linear_request(monkeypatch, linear, copies,
                                                               runner, name, capsys):
    with door_at(monkeypatch, *WORLD) as door:
        assert runner(name)() == WANT[name]
    assert linear.reads == [] and copies.calls == []
    [asked] = door.asked(ENDPOINT[name])
    assert asked["headers"]["x-bureau-max-age"] == str(MAX_AGE[name])
    if name in COMMENTS:
        assert asked["query"]["ids"] == "DRE-8"
        assert asked["query"]["comments"] == str(COMMENTS[name])
    assert _fallbacks(capsys.readouterr().err) == []


# ── 3. mode on, the door UNKNOWN: one copy read, one fallback line ─────────


@pytest.mark.parametrize("name", READERS)
def test_an_unknown_read_reads_its_copy_once(monkeypatch, linear, copies, runner, name,
                                             capsys):
    with door_at(monkeypatch, *WORLD) as door:
        _unknown(door)
        assert runner(name)() == WANT[name]
    assert copies.calls == [_copy_call(name)]
    assert linear.reads == []
    [line] = _fallbacks(capsys.readouterr().err)
    read = "workflow-states" if name == "states" else "cards"
    assert f"read={read}" in line and "reason=lane-not-held" in line


@pytest.mark.parametrize("name", READERS)
def test_an_unknown_read_reaches_linear_once_through_the_real_copy(monkeypatch, linear,
                                                                   runner, name, capsys):
    with door_at(monkeypatch, *WORLD) as door:
        _unknown(door)
        assert runner(name)() == WANT[name]
    [(query, variables)] = linear.reads
    if name == "states":
        assert query == " ".join(door_reads._STATES_BY_KEY.split())
        assert variables == {"teamKey": "DRE"}
    else:
        assert "number: {in: $numbers}" in query and 'team: {key: {eq: "DRE"}}' in query
        assert variables == {"numbers": [8]}
    assert len(_fallbacks(capsys.readouterr().err)) == 1


def test_a_state_list_by_team_id_reads_the_copy_by_id(monkeypatch, linear, copies):
    with door_at(monkeypatch, *WORLD, mode="off"):
        assert linear_ops.state_id_and_type("team-1", "Todo") == ("s1", "unstarted")
    assert copies.calls == [("workflow-states", "team-1", None)]


def test_a_thread_read_in_a_pass_or_whole_reads_every_comment(monkeypatch, linear, copies):
    with door_at(monkeypatch, *WORLD, mode="off"):
        linear_ops._fetch_thread("DRE-8", whole=True)
        linear_ops.open_pass()
        linear_ops._fetch_thread("DRE-8")
    assert copies.calls == [("cards", ("DRE-8",), "all"), ("cards", ("DRE-8",), "all")]


def test_a_thread_read_from_the_copy_asks_the_viewer_of_viewer_id(monkeypatch, linear):
    with door_at(monkeypatch, *WORLD, mode="off"):
        nodes, me = linear_ops._thread_and_viewer("DRE-8", "body")
    assert [n["body"] for n in nodes] == ["promoted", "ran"]
    assert me == ME
    assert linear.queries()[-1] == "query { viewer { id } }"
    assert len(linear.reads) == 2


def test_a_card_neither_the_door_nor_linear_returns_is_what_linear_gave(monkeypatch, linear,
                                                                       copies, capsys):
    monkeypatch.setenv("BUREAU_READ_CARD_MAX_AGE", "300")
    with door_at(monkeypatch, *WORLD) as door:
        _unknown(door)
        with pytest.raises(linear_ops.LinearError):
            linear_ops._comment_target("DRE-99")
        assert linear_ops._fetch_thread("DRE-99")[0] == []
        assert _description_of("DRE-99") == ""
        assert linear_ops._redispatch_in_place("DRE-99") is False
        assert linear_ops.comment_count("DRE-99") is None
    assert linear.reads == []
    assert "DRE-99 could not be read" in capsys.readouterr().out


def _description_of(identifier):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        linear_ops.cmd_description(identifier)
    return out.getvalue()


# ── 4. linear-hold: a phase skipped, or the copy read as card_via_door does ──


def test_a_held_comment_count_is_unknown_with_no_linear_request(monkeypatch, linear, copies,
                                                                capsys):
    with door_at(monkeypatch, *WORLD) as door:
        _unknown(door, reason=bureau_read.LINEAR_HOLD)
        assert linear_ops.comment_count("DRE-8") is None
    assert linear.reads == [] and copies.calls == []
    assert "comment-count: unknown for DRE-8 (" in capsys.readouterr().err


@pytest.mark.parametrize("name", ("target", "thread", "description", "redispatch", "states"))
def test_a_held_read_with_no_phase_reads_the_copy_as_card_via_door_does(
        monkeypatch, linear, copies, runner, name):
    with door_at(monkeypatch, *WORLD) as door:
        _unknown(door, reason=bureau_read.LINEAR_HOLD)
        assert runner(name)() == WANT[name]
    assert copies.calls == [_copy_call(name)]
    assert linear.reads == []


# ── 5. mode off: the copy, and no fallback line ────────────────────────────


@pytest.mark.parametrize("name", READERS)
def test_off_reads_each_through_its_copy_and_prints_no_fallback_line(
        monkeypatch, linear, copies, runner, name, capsys):
    with door_at(monkeypatch, *WORLD, mode="off") as door:
        assert runner(name)() == WANT[name]
    assert door.requests == []
    assert linear.reads == []
    assert copies.calls == [_copy_call(name)]
    assert _fallbacks(capsys.readouterr().err) == []


# ── 6. comment_count: by identifier, the whole thread, fail-soft ───────────


def _paged_thread() -> Transport:
    first = card("DRE-8", "In Progress", comments=tuple(f"c{i}" for i in range(3)))
    first["comments"]["pageInfo"] = {"hasNextPage": True, "endCursor": "p1"}
    older = {"p1": {"pageInfo": {"hasNextPage": True, "endCursor": "p2"},
                    "nodes": [{"body": f"o{i}", "createdAt": "2026-08-01T00:00:00.000Z",
                               "user": {"id": "u"}} for i in range(100)]},
             "p2": {"pageInfo": {"hasNextPage": False, "endCursor": None},
                    "nodes": [{"body": "oldest", "createdAt": "2026-07-01T00:00:00.000Z",
                               "user": {"id": "u"}}]}}
    return Transport(first, older=older)


def test_comment_count_counts_a_thread_of_more_than_one_page_whole(monkeypatch, capsys):
    stub = _paged_thread()
    monkeypatch.setattr(linear_ops, "gql", stub.gql)
    with door_at(monkeypatch, *WORLD, mode="off"):
        assert linear_ops.comment_count("DRE-8") == 104
    assert len(stub.reads) == 3
    assert "comment-count" not in capsys.readouterr().err


def test_comment_count_reads_no_thread_that_says_there_is_more(monkeypatch, capsys):
    stub = _paged_thread()
    stub.older["p2"]["pageInfo"] = {"hasNextPage": True, "endCursor": None}
    monkeypatch.setattr(linear_ops, "gql", stub.gql)
    with door_at(monkeypatch, *WORLD) as door:
        door.incomplete_threads.add("DRE-8")
        assert linear_ops.comment_count("DRE-8") is None
    assert "comment-count: unknown for DRE-8 (" in capsys.readouterr().err


def test_comment_count_of_a_node_that_says_more_is_unknown(monkeypatch, copies, capsys):
    partial = copy.deepcopy(WORLD[0])
    partial["comments"]["pageInfo"]["hasNextPage"] = True
    monkeypatch.setattr(door_reads, "cards", lambda ids, **_kw: [partial])
    assert linear_ops.comment_count("DRE-8") is None
    assert "comment-count: unknown for DRE-8 (" in capsys.readouterr().err


@pytest.mark.parametrize("error", (linear_ops.LinearError("Linear refused"),
                                   RuntimeError("boom"), ValueError("odd")))
def test_comment_count_never_raises(monkeypatch, capsys, error):
    def fail(*_a, **_kw):
        raise error

    monkeypatch.setattr(door_reads, "cards", fail)
    assert linear_ops.comment_count("DRE-8") is None
    assert f"comment-count: unknown for DRE-8 (" in capsys.readouterr().err


def test_comment_count_of_an_absent_card_is_unknown(monkeypatch, linear, capsys):
    with door_at(monkeypatch, *WORLD, mode="off"):
        assert linear_ops.comment_count("DRE-77") is None
    assert "comment-count: unknown for DRE-77 (" in capsys.readouterr().err


def test_mid_epic_hands_comment_count_the_epics_identifier():
    asked: list = []
    lops = SimpleNamespace(comment_count=lambda ident: asked.append(ident) or 7)
    more = {"pageInfo": {"hasNextPage": True}, "nodes": [{"id": "c"}]}
    assert mid_epic._comment_total(lops, {"id": "uuid-5", "identifier": "DRE-5",
                                          "comments": more}) == 7
    assert asked == ["DRE-5"]
    assert mid_epic._comment_total(lops, {"id": "uuid-6", "comments": more}) is None
    assert asked == ["DRE-5"]


# ── 7. the look: its own Linear read, never the door ───────────────────────


def test_a_look_whose_comment_landed_is_landed_with_no_door_request(monkeypatch, linear,
                                                                   copies):
    began = linear_ops.datetime(2026, 9, 1, tzinfo=linear_ops.UTC) - timedelta(seconds=1)
    linear.world["DRE-8"]["comments"]["nodes"][0]["user"]["id"] = ME
    monkeypatch.setenv("BUREAU_READ_CARD_MAX_AGE", "300")
    with door_at(monkeypatch, *WORLD) as door:
        look = linear_ops._comment_look("DRE-8", "ran", began)
        got = look()
    assert got["commentCreate"]["success"] is True
    assert door.requests == []
    assert copies.calls == []
    [(query, variables)] = linear.reads
    assert "viewer { id }" in query and "body createdAt user { id }" in query
    assert f"comments(first: {linear_ops.COMMENT_WINDOW})" in query
    assert variables == {"id": "DRE-8"}


def test_a_look_drops_the_passs_cached_thread_before_it_reads(monkeypatch, linear):
    linear_ops.open_pass()
    linear_ops._pass["threads"]["DRE-8"] = [{"body": "stale"}]
    began = linear_ops.datetime(2026, 9, 1, tzinfo=linear_ops.UTC)
    assert linear_ops._comment_look("DRE-8", "never posted", began)() is None
    assert "DRE-8" not in linear_ops._pass["threads"]
    assert len(linear.reads) == 1
