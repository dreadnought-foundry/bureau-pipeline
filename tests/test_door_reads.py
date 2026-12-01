"""`door_reads`: one module reads through the door with Linear behind it (DRE-9307).

Two layers, pinned here:

* THE DOOR-FIRST READS — `cards`, `board`, `dependents`, `search`,
  `workflow_states`. In mode `on` the door answers and Linear is not asked; an
  UNKNOWN that is not a skip reads the copy under the one `read-fallback:` line
  `bureau_read` prints; a skip is raised; a stopped door and a door raising
  anything else are named here; `off` and `shadow` read the copy in silence.
  `cards` holds the door's answer to the card's floor and names a step that
  sets no max-age.

* THE LINEAR COPIES — `linear_cards`, `linear_board`, `linear_dependents`,
  `linear_search`, `linear_workflow_states`. Each reads Linear in exactly the
  door's shape (`tests/test_read_door_shape_parity.py` pins the selections),
  pages what the door serves whole, and names a step that never passes the
  door's mode in one `reason=mode-unset` line.

No test reaches Linear or the console: Linear is `FakeLinear`, put in place of
`linear_ops.gql` (so `linear_ops.gql_paged` pages through it), and the door
and its token issuer are `tests/bureau_read_fakes.py` on 127.0.0.1.
"""
from __future__ import annotations

import inspect
import json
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
import check_linear_reads  # noqa: E402
import door_reads  # noqa: E402
import linear_ops  # noqa: E402
import merge_sweep_gate  # noqa: E402
from bureau_read_fakes import FakeDoor, FakeIssuer, card, door_env  # noqa: E402

DOOR_ENVS = ("BUREAU_READ", "BUREAU_READ_URL", "BUREAU_READ_AUDIENCE", "BUREAU_PIPELINE_REF",
             "ACTIONS_ID_TOKEN_REQUEST_URL", "ACTIONS_ID_TOKEN_REQUEST_TOKEN",
             "BUREAU_READ_TOKEN_BROKER", "BUREAU_READ_TOKEN_BROKER_SECRET",
             "GITHUB_REPOSITORY", "GITHUB_WORKFLOW", "GITHUB_JOB", "GITHUB_EVENT_NAME",
             "GITHUB_HEAD_REF", "BUREAU_READ_CARD_MAX_AGE", "BUREAU_READ_CARD_SEEN_AFTER",
             "BUREAU_READ_LINES_FILE", "RUNNER_TEMP", "BUREAU_LINEAR_READ_ONLY")

#: What Linear prints to stderr on every request it answers, so a test can
#: tell a line said before the request from one said after it.
REQUEST_MARK = "fake-linear: request"

#: The five reads, as the `read-fallback:` line spells each.
READS = ("cards", "board", "dependents", "search", "workflow-states")

STATES = [{"id": "s1", "name": "Todo", "type": "unstarted"},
          {"id": "s2", "name": "Queued", "type": "unstarted"},
          {"id": "s3", "name": "Done", "type": "completed"}]


def world() -> dict:
    """A small board: DRE-1 blocks DRE-2 and DRE-3; DRE-3 sits in Done."""
    cards = [
        card("DRE-1", "In Progress", comments=["one", "two"], title="Wire the door"),
        card("DRE-2", "Queued", blockers=[("DRE-1", "In Progress")], title="Read the door"),
        card("DRE-3", "Done", blockers=[("DRE-1", "In Progress")], title="Door shipped"),
        card("DRE-4", "Queued", title="Unrelated work"),
    ]
    return {c["identifier"]: c for c in cards}


class FakeLinear:
    """Linear's GraphQL for the five copies, answered from `world` — door-shaped
    nodes keyed by identifier, so Linear and the door hold one board.

    A card's forward `relations` are derived from the other cards'
    `inverseRelations`, Linear's way round: X blocks Y reads `issue` X,
    `relatedIssue` Y on X's side. `extra_relations[X]` adds relations of
    other types. Pages are Linear's: `first:` nodes at a time, `after:` the
    index the previous page stopped at."""

    def __init__(self, world: dict | None = None):
        self.world = dict(world or {})
        self.extra_relations: dict[str, list[dict]] = {}
        self.states = list(STATES)
        self.sent: list[tuple[str, dict]] = []
        self.refuse: Exception | None = None

    # the transport ------------------------------------------------------
    def gql(self, query, variables=None, **_kw):
        variables = dict(variables or {})
        self.sent.append((query, variables))
        print(REQUEST_MARK, file=sys.stderr, flush=True)
        if self.refuse is not None:
            raise self.refuse
        if "workflowStates" in query:
            return {"workflowStates": {"nodes": [dict(s) for s in self.states]}}
        if "searchIssues" in query:
            return self._search(query, variables)
        if re.search(r"\brelations\(", query):
            return self._relations(query, variables)
        if "issue(id:" in query and "comments(" in query:
            return self._older_comments(query, variables)
        if "$numbers" in query:
            return self._cards(query, variables)
        if "$states" in query:
            return self._board(query, variables)
        raise AssertionError(f"FakeLinear cannot answer {query!r}")

    def queries(self) -> list[str]:
        return [q for q, _v in self.sent]

    # the answers --------------------------------------------------------
    @staticmethod
    def _first(query: str, field: str) -> int:
        found = re.search(field + r"\(first:\s*(\d+)", query)
        assert found, f"{field} is not paged in {query!r}"
        return int(found.group(1))

    def _shaped(self, node: dict, query: str) -> dict:
        out = {k: v for k, v in node.items() if k not in ("comments", "inverseRelations")}
        stored = list(node["comments"]["nodes"])  # newest first
        n = self._first(query, "comments")
        page = stored[:n]
        more = len(stored) > n
        out["comments"] = {"pageInfo": {"hasNextPage": more,
                                        "endCursor": f"c{len(page)}" if page else None},
                           "nodes": page}
        if "inverseRelations" in query:
            rels = list(node["inverseRelations"]["nodes"])
            r = self._first(query, "inverseRelations")
            out["inverseRelations"] = {
                "pageInfo": {"hasNextPage": len(rels) > r,
                             "endCursor": f"r{min(r, len(rels))}" if rels else None},
                "nodes": rels[:r]}
        return out

    def _cards(self, query, variables):
        nodes = [self._shaped(self.world[f"DRE-{int(n)}"], query)
                 for n in variables["numbers"] if f"DRE-{int(n)}" in self.world]
        return {"issues": {"nodes": nodes}}

    def _board(self, query, variables):
        lanes = set(variables["states"])
        every = [self._shaped(n, query) for _i, n in sorted(self.world.items(),
                                                            key=lambda kv: int(kv[0][4:]))
                 if n["state"]["name"] in lanes]
        start = int(variables.get("after") or 0)
        page = every[start:start + 100]
        end = start + len(page)
        return {"issues": {"nodes": page,
                           "pageInfo": {"hasNextPage": end < len(every),
                                        "endCursor": str(end)}}}

    def forward_relations(self, ident: str) -> list[dict]:
        out = [{"type": "blocks", "issue": {"identifier": ident},
                "relatedIssue": {"identifier": other["identifier"]}}
               for other in self.world.values()
               for rel in other["inverseRelations"]["nodes"]
               if rel["type"] == "blocks" and rel["issue"]["identifier"] == ident]
        return out + list(self.extra_relations.get(ident, []))

    def _relations(self, query, variables):
        rels = self.forward_relations(variables["id"])
        n = self._first(query, "relations")
        start = int((variables.get("after") or "r0")[1:])
        page = rels[start:start + n]
        end = start + len(page)
        return {"issue": {"relations": {
            "pageInfo": {"hasNextPage": end < len(rels), "endCursor": f"r{end}"},
            "nodes": page}}}

    def _older_comments(self, query, variables):
        stored = list(self.world[variables["id"]]["comments"]["nodes"])
        n = self._first(query, "comments")
        start = int(variables["after"][1:])
        page = stored[start:start + n]
        end = start + len(page)
        return {"issue": {"comments": {
            "pageInfo": {"hasNextPage": end < len(stored), "endCursor": f"c{end}"},
            "nodes": page}}}

    def _search(self, query, variables):
        out = {}
        for name, term in variables.items():
            alias = re.search(r"(\w+):\s*searchIssues\(term:\s*\$" + name + r"\b", query)
            assert alias, f"${name} is not a searchIssues term in {query!r}"
            first = int(re.search(r"\$" + name + r",\s*first:\s*(\d+)", query).group(1))
            found = [{"identifier": c["identifier"], "title": c["title"],
                      "createdAt": c["createdAt"], "state": {"name": c["state"]["name"]}}
                     for c in self.world.values() if term.lower() in c["title"].lower()]
            out[alias.group(1)] = {"nodes": found[:first]}
        return out


class NoLinear:
    """A Linear transport that fails the test if it is called at all."""

    def __init__(self):
        self.sent: list = []

    def gql(self, query, variables=None, **_kw):
        self.sent.append(query)
        raise AssertionError(f"Linear was asked: {query[:80]!r}")

    def gql_paged(self, query, variables=None, **_kw):
        self.sent.append(query)
        raise AssertionError(f"Linear was asked: {query[:80]!r}")


@pytest.fixture
def clean(monkeypatch):
    for name in DOOR_ENVS:
        monkeypatch.delenv(name, raising=False)
    bureau_read.reset_for_tests()
    linear_ops._reset_budget_state()
    yield
    bureau_read.reset_for_tests()


@pytest.fixture
def linear(clean, monkeypatch):
    fake = FakeLinear(world())
    monkeypatch.setattr(linear_ops, "gql", fake.gql)
    return fake


@pytest.fixture
def no_linear(clean, monkeypatch):
    fake = NoLinear()
    monkeypatch.setattr(linear_ops, "gql", fake.gql)
    monkeypatch.setattr(linear_ops, "gql_paged", fake.gql_paged)
    return fake


def _door(monkeypatch, *, mode="on", max_age: str | None = "60", **door_kw):
    issuer = FakeIssuer()
    door = FakeDoor(world(), **door_kw)
    issuer.__enter__()
    door.__enter__()
    for key, value in door_env(door_url=door.url, issuer=issuer, mode=mode).items():
        monkeypatch.setenv(key, value)
    if max_age is not None:
        monkeypatch.setenv(linear_ops.CARD_MAX_AGE_ENV, max_age)
    door.routes["/search"] = search_route(door)
    return issuer, door


@pytest.fixture
def door(clean, monkeypatch):
    issuer, fake = _door(monkeypatch)
    yield fake
    fake.__exit__(None, None, None)
    issuer.__exit__(None, None, None)


def search_route(door: FakeDoor):
    """`GET /search` (DRE-6100) answered from the door's world, every node
    exactly the four fields; a term in `door.unknown_terms` is UNKNOWN."""
    door.unknown_terms = set()

    def answer(_endpoint, query, _headers):
        term = query["term"]
        if term in door.unknown_terms:
            return door.unknown("reread-pending")
        nodes = [{"identifier": c["identifier"], "title": c["title"],
                  "createdAt": c["createdAt"], "state": {"name": c["state"]["name"]}}
                 for c in door.world.values() if term.lower() in c["title"].lower()]
        return 200, door.envelope(nodes[:int(query["first"])])
    return answer


def fallback_lines(err: str) -> list[str]:
    return [ln for ln in err.splitlines() if ln.startswith(bureau_read.FALLBACK_TAG)]


#: Each door-first read, called the way a moved reader calls it.
DOOR_FIRST = {
    "cards": lambda lops=None: door_reads.cards(["DRE-1", "DRE-2"], max_age=60, lops=lops),
    "board": lambda lops=None: door_reads.board(["Queued"], scope="repo", max_age=120,
                                                lops=lops),
    "dependents": lambda lops=None: door_reads.dependents("DRE-1", max_age=120, lops=lops),
    "search": lambda lops=None: door_reads.search(["door"], lops=lops),
    "workflow-states": lambda lops=None: door_reads.workflow_states(lops=lops),
}

#: The copy each door-first read falls back to.
COPY_OF = {"cards": "linear_cards", "board": "linear_board",
           "dependents": "linear_dependents", "search": "linear_search",
           "workflow-states": "linear_workflow_states"}

#: Each Linear copy, called the way a reader that asks the door itself calls it.
COPIES = {
    "cards": lambda: door_reads.linear_cards(["DRE-1"]),
    "board": lambda: door_reads.linear_board(["Queued"]),
    "dependents": lambda: door_reads.linear_dependents("DRE-1"),
    "search": lambda: door_reads.linear_search(["door", "work"]),
    "workflow-states": lambda: door_reads.linear_workflow_states(),
}


def count_copies(monkeypatch) -> dict:
    """Wrap each copy so the test sees how often a door-first read took it."""
    calls = {read: 0 for read in COPY_OF}
    for read, name in COPY_OF.items():
        real = getattr(door_reads, name)

        def counted(*a, _real=real, _read=read, **k):
            calls[_read] += 1
            return _real(*a, **k)
        monkeypatch.setattr(door_reads, name, counted)
    return calls


# ── the contract's names ────────────────────────────────────────────────────

P = inspect.Parameter
SIGNATURES = {
    "cards": [("ids", P.POSITIONAL_OR_KEYWORD, P.empty), ("max_age", P.KEYWORD_ONLY, P.empty),
              ("comments", P.KEYWORD_ONLY, 50), ("relations", P.KEYWORD_ONLY, False),
              ("seen_after", P.KEYWORD_ONLY, None), ("floor", P.KEYWORD_ONLY, True),
              ("lops", P.KEYWORD_ONLY, None)],
    "board": [("lanes", P.POSITIONAL_OR_KEYWORD, P.empty), ("scope", P.KEYWORD_ONLY, P.empty),
              ("max_age", P.KEYWORD_ONLY, P.empty), ("comments", P.KEYWORD_ONLY, 50),
              ("relations", P.KEYWORD_ONLY, False), ("lops", P.KEYWORD_ONLY, None)],
    "dependents": [("identifier", P.POSITIONAL_OR_KEYWORD, P.empty),
                   ("max_age", P.KEYWORD_ONLY, P.empty), ("lanes", P.KEYWORD_ONLY, None),
                   ("lops", P.KEYWORD_ONLY, None)],
    "search": [("terms", P.POSITIONAL_OR_KEYWORD, P.empty),
               ("first", P.KEYWORD_ONLY, bureau_read.SEARCH_FIRST),
               ("scope", P.KEYWORD_ONLY, "fleet"), ("lops", P.KEYWORD_ONLY, None)],
    "workflow_states": [("max_age", P.KEYWORD_ONLY, bureau_read.WORKFLOW_STATES_MAX_AGE),
                        ("lops", P.KEYWORD_ONLY, None)],
    "linear_cards": [("ids", P.POSITIONAL_OR_KEYWORD, P.empty),
                     ("comments", P.KEYWORD_ONLY, 50), ("relations", P.KEYWORD_ONLY, False),
                     ("lops", P.KEYWORD_ONLY, None)],
    "linear_board": [("lanes", P.POSITIONAL_OR_KEYWORD, P.empty),
                     ("comments", P.KEYWORD_ONLY, 50), ("relations", P.KEYWORD_ONLY, False),
                     ("lops", P.KEYWORD_ONLY, None)],
    "linear_dependents": [("identifier", P.POSITIONAL_OR_KEYWORD, P.empty),
                          ("lanes", P.KEYWORD_ONLY, None), ("lops", P.KEYWORD_ONLY, None)],
    "linear_search": [("terms", P.POSITIONAL_OR_KEYWORD, P.empty),
                      ("first", P.KEYWORD_ONLY, bureau_read.SEARCH_FIRST),
                      ("lops", P.KEYWORD_ONLY, None)],
    "linear_workflow_states": [("team_id", P.KEYWORD_ONLY, None),
                               ("team_key", P.KEYWORD_ONLY, "DRE"),
                               ("lops", P.KEYWORD_ONLY, None)],
}


@pytest.mark.parametrize("name", sorted(SIGNATURES))
def test_the_ten_functions_have_the_contracts_signatures(name):
    params = inspect.signature(getattr(door_reads, name)).parameters.values()
    assert [(p.name, p.kind, p.default) for p in params] == SIGNATURES[name]


def test_the_module_defines_the_ten_and_imports_the_door_and_linear():
    public = {n for n, v in vars(door_reads).items()
              if inspect.isfunction(v) and not n.startswith("_")
              and v.__module__ == "door_reads"}
    assert public == set(SIGNATURES)
    assert door_reads.bureau_read is bureau_read
    assert door_reads.linear_ops is linear_ops


# ── the check names exactly the five copies ─────────────────────────────────

COPY_SITES = {"door_reads.linear_cards", "door_reads.linear_board",
              "door_reads.linear_dependents", "door_reads.linear_search",
              "door_reads.linear_workflow_states"}


def test_the_scan_finds_exactly_the_five_copies_in_the_module():
    sites = [s for s in check_linear_reads.scan_scripts(ROOT)
             if s.path == "scripts/door_reads.py"]
    assert sorted(s.name for s in sites) == sorted(COPY_SITES)


def test_each_copy_is_listed_on_the_ledger_and_none_is_new():
    """The check's own judgment over the working tree: each copy's row is on
    the ledger at the base and the head, so each site is listed, never new."""
    ledger = (ROOT / check_linear_reads.LEDGER).read_text(encoding="utf-8")
    verdict = check_linear_reads.judge(check_linear_reads.scan(ROOT), {}, ledger, ledger)
    assert COPY_SITES <= set(verdict.listed)
    assert not {s.name for s in verdict.new} & COPY_SITES
    assert not COPY_SITES & set(verdict.pending)


# ── mode `on`: the door answers ─────────────────────────────────────────────


@pytest.mark.parametrize("read", READS)
def test_on_a_door_answer_is_returned_and_linear_is_not_asked(read, door, no_linear, capsys):
    got = DOOR_FIRST[read]()
    if read == "cards":
        assert [n["identifier"] for n in got] == ["DRE-1", "DRE-2"]
    elif read == "board":
        assert sorted(n["identifier"] for n in got) == ["DRE-2", "DRE-4"]
    elif read == "dependents":
        assert sorted(n["identifier"] for n in got) == ["DRE-2", "DRE-3"]
    elif read == "search":
        assert [n["identifier"] for n in got["door"]] == ["DRE-1", "DRE-2", "DRE-3"]
    else:
        assert [s["name"] for s in got] == ["Todo"]
    assert isinstance(got, (list, dict)) and not isinstance(got, bureau_read.DoorRead)
    assert no_linear.sent == []
    assert door.requests
    assert fallback_lines(capsys.readouterr().err) == []


def test_on_the_door_first_reads_hand_their_arguments_to_the_door(door, no_linear):
    door_reads.cards(["DRE-1"], max_age=45, comments="all", relations=True)
    door_reads.board(["Queued", "In Progress"], scope="repo", max_age=90, comments=10)
    door_reads.dependents("DRE-1", max_age=100, lanes=["Queued"])
    door_reads.search(["door"], first=7, scope="repo")
    asked = {r["path"].rsplit("/pipeline", 1)[1]: r for r in door.requests}
    assert asked["/cards"]["query"] == {"ids": "DRE-1", "comments": "all", "relations": "1"}
    assert asked["/cards"]["headers"]["x-bureau-max-age"] == "45"
    assert asked["/board"]["query"] == {"lanes": "Queued,In Progress", "scope": "repo",
                                        "comments": "10", "relations": "0"}
    assert asked["/board"]["headers"]["x-bureau-max-age"] == "90"
    assert asked["/cards/DRE-1/dependents"]["query"]["lanes"] == "Queued"
    assert asked["/cards/DRE-1/dependents"]["headers"]["x-bureau-max-age"] == "100"
    assert asked["/search"]["query"] == {"term": "door", "first": "7", "scope": "repo"}


# ── mode `on`: an UNKNOWN that is not a skip reads the copy ──────────────────


def _unknown_everywhere(door: FakeDoor, reason: str) -> None:
    for endpoint in ("/cards", "/board", "dependents", "/workflow-states"):
        door.routes[endpoint] = door.unknown(reason)
    door.unknown_terms.add("door")


@pytest.mark.parametrize("read", READS)
def test_on_an_unknown_reads_the_copy_once_under_one_line(read, door, linear, monkeypatch,
                                                          capsys):
    _unknown_everywhere(door, "reread-pending")
    calls = count_copies(monkeypatch)
    got = DOOR_FIRST[read]()
    assert calls[read] == 1
    # `linear_dependents` reads its cards through `linear_cards`, once.
    inner = {"dependents": "cards"}.get(read)
    assert {r: n for r, n in calls.items() if r not in (read, inner)} == \
        {r: 0 for r in calls if r not in (read, inner)}
    assert linear.sent, "the copy read Linear"
    lines = fallback_lines(capsys.readouterr().err)
    assert len(lines) == 1, lines
    assert f" read={read} reason=reread-pending" in lines[0]
    if read == "search":
        assert [n["identifier"] for n in got["door"]] == ["DRE-1", "DRE-2", "DRE-3"]
    elif read == "workflow-states":
        assert [s["name"] for s in got] == [s["name"] for s in STATES]


@pytest.mark.parametrize("read", READS)
def test_on_a_skip_is_raised_and_linear_is_not_asked(read, door, no_linear, capsys):
    _unknown_everywhere(door, bureau_read.LINEAR_HOLD)
    door.routes["/search"] = door.unknown(bureau_read.LINEAR_HOLD)
    with pytest.raises(bureau_read.ReadUnknown) as raised:
        DOOR_FIRST[read]()
    assert raised.value.skip
    assert no_linear.sent == []
    assert fallback_lines(capsys.readouterr().err) == []


@pytest.mark.parametrize("read", READS)
def test_on_any_other_door_error_is_named_unavailable_and_reads_the_copy(
        read, door, linear, monkeypatch, capsys):
    name = {"workflow-states": "workflow_states"}.get(read, read)

    def broken(*_a, **_k):
        raise RuntimeError("the door's client fell over")
    monkeypatch.setattr(bureau_read, name, broken)
    calls = count_copies(monkeypatch)
    DOOR_FIRST[read]()
    assert calls[read] == 1
    lines = fallback_lines(capsys.readouterr().err)
    assert len(lines) == 1, lines
    assert lines[0].endswith(f" read={read} reason=unavailable")


# ── a stopped door, and the modes that never ask ────────────────────────────


@pytest.mark.parametrize("read", READS)
def test_a_stopped_door_is_named_with_its_reason_before_the_copy(read, door, linear,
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
@pytest.mark.parametrize("read", READS)
def test_off_and_shadow_read_the_copy_and_print_no_fallback(read, mode, clean, linear,
                                                            monkeypatch, capsys):
    issuer, door = _door(monkeypatch, mode=mode)
    try:
        calls = count_copies(monkeypatch)
        DOOR_FIRST[read]()
        assert calls[read] == 1
        assert door.requests == []
    finally:
        door.__exit__(None, None, None)
        issuer.__exit__(None, None, None)
    assert fallback_lines(capsys.readouterr().err) == []


def test_lops_is_handed_to_the_copy(door, no_linear):
    """A reader handed a Linear module keeps passing it: the copy reads
    through it, never through `linear_ops`."""
    _unknown_everywhere(door, "reread-pending")
    handed = FakeLinear(world())
    handed.gql_paged = _paged_through(handed)
    for read in READS:
        DOOR_FIRST[read](lops=handed)
    assert no_linear.sent == []
    assert len(handed.sent) >= len(READS)


def _paged_through(fake: FakeLinear):
    """`gql_paged` over `fake.gql`, as `linear_ops.gql_paged` pages."""
    def paged(query, variables=None, *, connection="issues"):
        nodes, after = [], None
        while True:
            conn = fake.gql(query, {**(variables or {}), "after": after})[connection]
            nodes.extend(conn["nodes"])
            if not conn["pageInfo"]["hasNextPage"]:
                return nodes
            after = conn["pageInfo"]["endCursor"]
    return paged


# ── `cards`: the floor and the max-age ──────────────────────────────────────

#: `FakeDoor`'s `as_of`, and an instant five seconds after it.
DOOR_AS_OF = "2026-10-02T20:00:00.000Z"
AFTER_THE_ANSWER = "2026-10-02T20:00:05Z"


def test_cards_refuses_an_answer_older_than_seen_after(door, linear, capsys):
    got = door_reads.cards(["DRE-1"], max_age=60, seen_after=AFTER_THE_ANSWER)
    assert [n["identifier"] for n in got] == ["DRE-1"]
    assert door.asked("/cards")
    assert any("$numbers" in q for q in linear.queries())
    lines = fallback_lines(capsys.readouterr().err)
    assert len(lines) == 1, lines
    assert lines[0].endswith(" read=cards reason=older-than-needed")


def test_cards_refuses_an_answer_older_than_the_steps_seen_after(door, linear, monkeypatch,
                                                                 capsys):
    monkeypatch.setenv(linear_ops.CARD_SEEN_AFTER_ENV, AFTER_THE_ANSWER)
    door_reads.cards(["DRE-1"], max_age=60)
    assert linear.sent
    lines = fallback_lines(capsys.readouterr().err)
    assert [ln.rsplit(" ", 1)[1] for ln in lines] == ["reason=older-than-needed"]


def test_cards_refuses_an_answer_older_than_this_jobs_own_write(door, linear, monkeypatch,
                                                                tmp_path, capsys):
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    (tmp_path / linear_ops.OWN_WRITES_FILE).write_text(
        json.dumps({"card": "DRE-2", "at": AFTER_THE_ANSWER}) + "\n")
    door_reads.cards(["DRE-1", "DRE-2"], max_age=60)
    assert linear.sent
    lines = fallback_lines(capsys.readouterr().err)
    assert len(lines) == 1 and lines[0].endswith(" reason=older-than-needed")


def test_cards_takes_an_answer_at_its_floor(door, no_linear, capsys):
    got = door_reads.cards(["DRE-1"], max_age=60, seen_after=DOOR_AS_OF)
    assert [n["identifier"] for n in got] == ["DRE-1"]
    assert fallback_lines(capsys.readouterr().err) == []


def test_cards_with_floor_false_takes_the_same_answer(door, no_linear, capsys):
    got = door_reads.cards(["DRE-1"], max_age=60, seen_after=AFTER_THE_ANSWER, floor=False)
    assert [n["identifier"] for n in got] == ["DRE-1"]
    assert no_linear.sent == []
    assert fallback_lines(capsys.readouterr().err) == []


def test_cards_with_an_unreadable_seen_after_reads_the_copy(door, linear, capsys):
    door_reads.cards(["DRE-1"], max_age=60, seen_after="not an instant")
    assert door.requests == []
    assert linear.sent
    lines = fallback_lines(capsys.readouterr().err)
    assert len(lines) == 1 and lines[0].endswith(" reason=older-than-needed")


def test_cards_with_no_max_age_names_the_read_and_never_asks_the_door(door, linear,
                                                                       monkeypatch, capsys):
    monkeypatch.delenv(linear_ops.CARD_MAX_AGE_ENV, raising=False)
    got = door_reads.cards(["DRE-1"], max_age=None)
    assert [n["identifier"] for n in got] == ["DRE-1"]
    assert door.requests == []
    assert linear.sent
    lines = fallback_lines(capsys.readouterr().err)
    assert len(lines) == 1, lines
    assert lines[0].endswith(" read=cards reason=no-max-age")


def test_cards_with_no_max_age_takes_the_steps(door, no_linear, monkeypatch):
    monkeypatch.setenv(linear_ops.CARD_MAX_AGE_ENV, "75")
    door_reads.cards(["DRE-1"], max_age=None)
    assert door.asked("/cards")[0]["headers"]["x-bureau-max-age"] == "75"


def test_cards_with_no_max_age_in_mode_off_reads_the_copy_in_silence(clean, linear,
                                                                      monkeypatch, capsys):
    monkeypatch.setenv("BUREAU_READ", "off")
    door_reads.cards(["DRE-1"], max_age=None)
    assert linear.sent
    assert fallback_lines(capsys.readouterr().err) == []


def test_cards_of_no_ids_asks_nobody(door, no_linear, capsys):
    assert door_reads.cards([], max_age=60) == []
    assert door.requests == []
    assert fallback_lines(capsys.readouterr().err) == []


# ── `search`: the door per term, the copy once for the rest ─────────────────


def test_search_reads_the_copy_once_for_the_terms_the_door_did_not_answer(door, linear,
                                                                          capsys):
    door.unknown_terms.update({"work", "shipped"})
    got = door_reads.search(["door", "work", "shipped"])
    assert list(got) == ["door", "work", "shipped"]
    assert [n["identifier"] for n in got["work"]] == ["DRE-4"]
    assert [n["identifier"] for n in got["shipped"]] == ["DRE-3"]
    assert len(door.asked("/search")) == 3
    assert len(linear.sent) == 1
    query, variables = linear.sent[0]
    assert sorted(variables.values()) == ["shipped", "work"]
    assert len(fallback_lines(capsys.readouterr().err)) == 2


# ── the copies name a step that never passes the door's mode ────────────────


@pytest.mark.parametrize("read", READS)
def test_a_copy_with_no_mode_prints_one_line_before_its_request(read, linear, monkeypatch,
                                                                tmp_path, capsys):
    monkeypatch.setenv("GITHUB_WORKFLOW", "Medic")
    monkeypatch.setenv("GITHUB_JOB", "classify")
    lines_file = tmp_path / "read-lines"
    monkeypatch.setenv(bureau_read.LINES_FILE_ENV, str(lines_file))
    COPIES[read]()
    err = capsys.readouterr().err
    expected = (f'read-fallback: reader="{bureau_read._reader()}" read={read} '
                "reason=mode-unset")
    assert bureau_read._reader().startswith("Medic / classify / ")
    lines = fallback_lines(err)
    assert lines == [expected]
    assert err.index(expected) < err.index(REQUEST_MARK)
    assert lines_file.read_text().splitlines() == [expected]


@pytest.mark.parametrize("mode", ["off", "shadow", "on"])
@pytest.mark.parametrize("read", READS)
def test_a_copy_under_a_mode_prints_nothing(read, mode, linear, monkeypatch, capsys):
    monkeypatch.setenv("BUREAU_READ", mode)
    COPIES[read]()
    assert linear.sent
    assert fallback_lines(capsys.readouterr().err) == []


# ── the copies read Linear in the door's shape, to the end ──────────────────


def test_linear_cards_reads_up_to_fifty_ids_in_one_request(linear):
    linear.world.update({f"DRE-{n}": card(f"DRE-{n}", "Queued") for n in range(10, 70)})
    asked = [f"DRE-{n}" for n in range(10, 70)] + ["DRE-999"]
    got = door_reads.linear_cards(asked)
    assert [n["identifier"] for n in got] == asked[:-1]
    assert len(linear.sent) == 2
    first, second = (v["numbers"] for _q, v in linear.sent)
    assert len(first) == 50 and len(second) == 11
    query = linear.sent[0][0]
    assert 'team: {key: {eq: "DRE"}}' in query and "number: {in: $numbers}" in query


def test_linear_cards_leaves_out_a_card_linear_does_not_return(linear):
    assert [n["identifier"] for n in door_reads.linear_cards(["DRE-1", "DRE-404"])] == ["DRE-1"]
    assert door_reads.linear_cards([]) == []


def test_linear_cards_reads_the_newest_comments_first(linear):
    linear.world["DRE-1"] = card("DRE-1", "Queued", comments=[f"c{i}" for i in range(80)])
    node = door_reads.linear_cards(["DRE-1"])[0]
    bodies = [c["body"] for c in node["comments"]["nodes"]]
    assert bodies == [f"c{i}" for i in range(79, 29, -1)]
    assert node["comments"]["pageInfo"]["hasNextPage"] is True


def test_linear_cards_all_pages_a_thread_to_the_end_newest_first(linear):
    linear.world["DRE-1"] = card("DRE-1", "Queued", comments=[f"c{i}" for i in range(230)])
    node = door_reads.linear_cards(["DRE-1"], comments="all")[0]
    bodies = [c["body"] for c in node["comments"]["nodes"]]
    assert bodies == [f"c{i}" for i in range(229, -1, -1)]
    assert node["comments"]["pageInfo"]["hasNextPage"] is False
    assert len(linear.sent) == 3  # the card with its first page, then two older pages


def test_linear_cards_all_is_whole_for_a_short_thread_in_one_request(linear):
    node = door_reads.linear_cards(["DRE-1"], comments="all")[0]
    assert [c["body"] for c in node["comments"]["nodes"]] == ["two", "one"]
    assert node["comments"]["pageInfo"]["hasNextPage"] is False
    assert len(linear.sent) == 1


def test_linear_cards_selects_relations_only_when_asked(linear):
    plain = door_reads.linear_cards(["DRE-2"])[0]
    assert "inverseRelations" not in plain
    related = door_reads.linear_cards(["DRE-2"], relations=True)[0]
    assert [r["issue"]["identifier"] for r in related["inverseRelations"]["nodes"]] == ["DRE-1"]


def test_linear_board_pages_a_lane_past_a_hundred_cards(linear):
    linear.world.update({f"DRE-{n}": card(f"DRE-{n}", "Queued") for n in range(100, 260)})
    got = door_reads.linear_board(["Queued"])
    assert len(got) == 162  # DRE-2, DRE-4 and the 160 added
    assert len({n["identifier"] for n in got}) == 162
    assert len(linear.sent) == 2
    assert all(v["states"] == ["Queued"] for _q, v in linear.sent)


def test_linear_board_reads_the_whole_team_whatever_the_repo(linear):
    linear.world["DRE-5"] = card("DRE-5", "Queued", labels=["repo:portico"])
    linear.world["DRE-6"] = card("DRE-6", "Queued", labels=["repo:agent-bureau"])
    got = door_reads.linear_board(["Queued"], relations=True)
    assert sorted(n["identifier"] for n in got) == ["DRE-2", "DRE-4", "DRE-5", "DRE-6"]
    assert all("inverseRelations" in n for n in got)


def test_linear_dependents_returns_the_cards_x_blocks_never_x(linear):
    linear.extra_relations["DRE-1"] = [
        {"type": "related", "issue": {"identifier": "DRE-1"},
         "relatedIssue": {"identifier": "DRE-4"}}]
    got = door_reads.linear_dependents("DRE-1")
    assert sorted(n["identifier"] for n in got) == ["DRE-2", "DRE-3"]
    assert all("inverseRelations" in n for n in got)
    relations = linear.forward_relations("DRE-1")
    mine = {"identifier": "DRE-1", "relations": {"nodes": relations}}
    assert sorted(d["identifier"] for d in merge_sweep_gate.dependents(mine)) == \
        sorted(n["identifier"] for n in got)


def test_linear_dependents_keeps_to_the_lanes_asked(linear):
    got = door_reads.linear_dependents("DRE-1", lanes=["Queued"])
    assert [n["identifier"] for n in got] == ["DRE-2"]


def test_linear_dependents_of_a_card_that_blocks_nothing_reads_no_cards(linear):
    assert door_reads.linear_dependents("DRE-4") == []
    assert len(linear.sent) == 1


def test_linear_dependents_reads_past_a_hundred_relations(linear):
    for n in range(100, 250):
        linear.world[f"DRE-{n}"] = card(f"DRE-{n}", "Queued", blockers=[("DRE-1", "In Progress")])
    got = door_reads.linear_dependents("DRE-1")
    assert len(got) == 152  # DRE-2, DRE-3 and the 150 added
    relation_reads = [v for q, v in linear.sent if re.search(r"\brelations\(", q)]
    assert len(relation_reads) == 2


def test_linear_dependents_is_the_set_the_door_answers(linear, door):
    door.world.update({f"DRE-{n}": card(f"DRE-{n}", "Queued", blockers=[("DRE-1", "Queued")])
                       for n in range(10, 14)})
    linear.world = dict(door.world)
    served = bureau_read.dependents("DRE-1", max_age=120).nodes
    copied = door_reads.linear_dependents("DRE-1")
    assert sorted(n["identifier"] for n in copied) == sorted(n["identifier"] for n in served)
    served_q = bureau_read.dependents("DRE-1", max_age=120, lanes=["Queued"]).nodes
    copied_q = door_reads.linear_dependents("DRE-1", lanes=["Queued"])
    assert sorted(n["identifier"] for n in copied_q) == sorted(n["identifier"] for n in served_q)


def test_linear_search_sends_one_request_for_several_terms(linear):
    got = door_reads.linear_search(["door", "work", "nothing matches"], first=2)
    assert list(got) == ["door", "work", "nothing matches"]
    assert [n["identifier"] for n in got["door"]] == ["DRE-1", "DRE-2"]
    assert [n["identifier"] for n in got["work"]] == ["DRE-4"]
    assert got["nothing matches"] == []
    assert len(linear.sent) == 1
    assert linear.sent[0][0].count("searchIssues(") == 3


def test_linear_search_raises_a_search_too_fast_as_it_came(linear):
    refusal = linear_ops.LinearSearchTooFast("You're trying to search issues too fast")
    linear.refuse = refusal
    with pytest.raises(linear_ops.LinearSearchTooFast) as raised:
        door_reads.linear_search(["door"])
    assert raised.value is refusal


def test_linear_workflow_states_by_team_key_and_by_team_id(linear):
    assert door_reads.linear_workflow_states() == STATES
    query, variables = linear.sent[-1]
    assert variables == {"teamKey": "DRE"} and "key: {eq: $teamKey}" in query
    door_reads.linear_workflow_states(team_id="team-uuid")
    query, variables = linear.sent[-1]
    assert variables == {"teamId": "team-uuid"} and "id: {eq: $teamId}" in query
