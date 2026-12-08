"""The morning groom's six door-answerable reads read through the door (DRE-9313).

Six read sites in the groom read something the door already answers whole:

* `groom_context.read_epics` reads its lanes through `door_reads.board`, at
  `scope=fleet`;
* `groom_readiness.read_named`, `groom_verify._Replacements._card`,
  `groomer.hold_states` and `groomer._drafts_to_post` read through
  `door_reads.cards`;
* `groom_lookups._search` sends its Linear search through
  `door_reads.linear_search`, and the newer-cards lookup, which never asked
  the door, asks it first through the problem search's own `_door_search`.

No groom step sets `BUREAU_READ_CARD_MAX_AGE`, so every card and board read
passes `bureau_read.BOARD_MAX_AGE`. Five have a phase to skip on
`linear-hold`; `_drafts_to_post` has none, and reads the copy, as
`card_via_door` does.

The door and the issuer are `tests/bureau_read_fakes.py`, on 127.0.0.1. Each
reader is handed `Lops`, a Linear module that records every request, so a
read that reaches Linear is seen; the copies are a recorder answering from
the same cards.
"""
from __future__ import annotations

import contextlib
import copy
import inspect
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import bureau_read  # noqa: E402
import check_linear_reads as clr  # noqa: E402
import door_reads  # noqa: E402
import groom_context  # noqa: E402
import groom_lookups  # noqa: E402
import groom_readiness  # noqa: E402
import groom_verify  # noqa: E402
import groomer  # noqa: E402
import linear_ops  # noqa: E402
from bureau_read_fakes import FakeDoor, FakeIssuer, card, door_env  # noqa: E402

#: The six rows DRE-9306 marked as moving under this card.
MOVED = ("groom_context.read_epics", "groom_readiness.read_named", "groom_verify._card",
         "groomer._drafts_to_post", "groomer.hold_states", "groom_lookups._search")

EPIC, PLAIN, LIT = "DRE-50", "DRE-51", "DRE-52"
DONE, OPEN, REWRITTEN = "DRE-60", "DRE-61", "DRE-70"
FILED, NEWER = "DRE-80", "DRE-81"
BODY = "the body as it stands"
PATH = "scripts/a.py"
PID = "abc123def456"
NOW = "2026-10-13T13:00:00Z"

WORLD = (
    card(EPIC, "In Progress", title="[EPIC] the plan", description="the plan paragraph",
         children=True),
    card(PLAIN, "In Progress", title="a plain card"),
    card(LIT, "Green Light", title="[EPIC] the next plan", description="what comes next",
         children=True),
    card(DONE, "Done", title="Shipped"),
    card(OPEN, "Planning", title="Being planned"),
    card(REWRITTEN, "Intake", title="Rewrite me", description=BODY),
)
#: What the door's search, and Linear's, find for each term.
FOUND = {PATH: [{"identifier": NEWER, "title": "the newer card",
                 "createdAt": "2026-10-01T00:00:00.000Z", "state": {"name": "Planning"}},
                {"identifier": DONE, "title": "Shipped",
                 "createdAt": "2026-09-01T00:00:00.000Z", "state": {"name": "Done"}}]}


class Lops:
    """The Linear module a reader is handed (`lops`): every request recorded,
    answered as Linear answers the copies' reads. The thread reads
    (`comment_bodies`, `comment_records`) are other read sites, unchanged:
    they answer here and are not counted."""

    def __init__(self, *cards, key: str | None = "lin-key"):
        self.world = {c["identifier"]: copy.deepcopy(c) for c in cards}
        self.reads: list[tuple[str, dict]] = []
        self.key = key
        self.records: dict[str, list[dict]] = {}

    def api_key(self):
        if self.key is None:
            raise KeyError("LINEAR_API_KEY")
        return self.key

    def _node(self, ident: str, text: str) -> dict:
        node = copy.deepcopy(self.world[ident])
        if "inverseRelations" not in text:
            node.pop("inverseRelations", None)
        return node

    def gql(self, query, variables=None, **_kw):
        text = " ".join(query.split())
        variables = dict(variables or {})
        self.reads.append((text, variables))
        if "numbers" in variables:
            numbers = set(variables["numbers"])
            return {"issues": {"nodes": [self._node(i, text) for i in self.world
                                         if int(i.split("-")[1]) in numbers]}}
        if "completedAt" in text:  # the problem search's match read, unchanged
            return {}
        if "searchIssues" in text:
            return {alias: {"nodes": copy.deepcopy(FOUND.get(term, []))}
                    for alias, term in variables.items()}
        raise AssertionError(f"an unstubbed Linear read: {text[:120]!r}")

    def gql_paged(self, query, variables=None, **_kw):
        text = " ".join(query.split())
        variables = dict(variables or {})
        self.reads.append((text, variables))
        lanes = set(variables.get("states") or ())
        return [self._node(i, text) for i, c in self.world.items()
                if c["state"]["name"] in lanes]

    def comment_bodies(self, identifier, **_kw):
        return [f"a comment on {identifier}"]

    def comment_records(self, identifier, **_kw):
        return list(self.records.get(identifier, []))


class Copies:
    """`door_reads.linear_cards`, `linear_board` and `linear_search`,
    answered from the same cards and recorded."""

    def __init__(self, *cards):
        self.world = {c["identifier"]: c for c in cards}
        self.calls: list[tuple] = []

    def _node(self, ident, relations):
        node = copy.deepcopy(self.world[ident])
        if not relations:
            node.pop("inverseRelations", None)
        return node

    def linear_cards(self, ids, *, comments=50, relations=False, lops=None):
        self.calls.append(("cards", tuple(ids), comments, relations))
        return [self._node(i, relations) for i in ids if i in self.world]

    def linear_board(self, lanes, *, comments=50, relations=False, lops=None):
        self.calls.append(("board", tuple(lanes), comments, relations))
        return [self._node(i, relations) for i, c in self.world.items()
                if c["state"]["name"] in lanes]

    def linear_search(self, terms, *, first=bureau_read.SEARCH_FIRST, lops=None):
        self.calls.append(("search", tuple(terms), first))
        return {t: copy.deepcopy(FOUND.get(t, [])) for t in terms}


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("BUREAU_READ", "BUREAU_READ_URL", "BUREAU_READ_AUDIENCE",
                 "BUREAU_PIPELINE_REF", "ACTIONS_ID_TOKEN_REQUEST_URL",
                 "ACTIONS_ID_TOKEN_REQUEST_TOKEN", "GITHUB_REPOSITORY",
                 "GITHUB_EVENT_NAME", "GITHUB_HEAD_REF", "BUREAU_READ_CARD_MAX_AGE",
                 "BUREAU_READ_CARD_SEEN_AFTER", "BUREAU_READ_LINES_FILE", "RUNNER_TEMP",
                 "GITHUB_RUN_ID"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("GITHUB_EVENT_NAME", "schedule")
    monkeypatch.setattr(bureau_read, "TOTAL_TIMEOUT", 2.0)
    monkeypatch.setitem(linear_ops._budget, "own_writes", [])
    monkeypatch.setitem(linear_ops._budget, "viewers", {})
    monkeypatch.setattr(groom_lookups, "_wait", lambda _s: None)
    bureau_read.reset_for_tests()
    linear_ops.reset_pass_cache()
    linear_ops._card_memo.clear()
    yield
    linear_ops.reset_pass_cache()
    bureau_read.reset_for_tests()


@pytest.fixture
def lops():
    return Lops(*WORLD)


@pytest.fixture
def copies(monkeypatch):
    fake = Copies(*WORLD)
    for name in ("linear_cards", "linear_board", "linear_search"):
        monkeypatch.setattr(door_reads, name, getattr(fake, name))
    return fake


def _search_route(door: FakeDoor) -> None:
    def answer(endpoint, query, headers):
        return 200, door.envelope(copy.deepcopy(FOUND.get(query.get("term"), [])))
    door.routes["/search"] = answer


@contextlib.contextmanager
def door_at(monkeypatch, mode="on"):
    world = {c["identifier"]: c for c in WORLD}
    with FakeIssuer() as issuer, FakeDoor(world, repository="dreadnought-foundry/"
                                          "bureau-pipeline") as door:
        _search_route(door)
        for key, value in door_env(door_url=door.url, issuer=issuer, mode=mode,
                                   repository="dreadnought-foundry/bureau-pipeline"
                                   ).items():
            monkeypatch.setenv(key, value)
        yield door


def _fallbacks(err: str) -> list[str]:
    return [line for line in err.splitlines() if line.startswith("read-fallback:")]


# ── each read, one runner per reader ───────────────────────────────────────
#
# Each runner calls the reader as its caller does and returns what that
# caller is given; `WANT` is what Linear's own read gave it.


def _epics(lops):
    return groom_context.read_epics(lops)


def _named(lops):
    return groom_readiness.read_named(lops, [DONE, OPEN])


def _verify(lops):
    real = groom_verify._Replacements(lops, None)
    return [real(DONE), real(OPEN)]


def _proposal() -> dict:
    row = {"identifier": REWRITTEN, "draft": "the new body",
           "body_digest": groomer.body_digest(BODY)}
    return {"id": PID, "batch": {"cards": [{"identifier": OPEN}]},
            "outcomes": {"dead": [], groomer.REWRITE: [row]}}


def _drafts(lops):
    """A draft the pipeline wrote against the body the card carries stands:
    only a description read whole says so."""
    lops.records[REWRITTEN] = [{
        "body": groomer.rewrite_draft_comment(PID, groomer.body_digest(BODY), "the new body"),
        "authored_by_pipeline": True, "created_at": "2026-10-01T15:00:00.000Z"}]
    proposal = _proposal()
    out = groomer._drafts_to_post(lops, proposal)
    [row] = proposal["outcomes"][groomer.REWRITE]
    return [r["identifier"] for r in out], row.get("draft_stands")


def _holds(lops):
    return groomer.hold_states(lops, [DONE, OPEN])


def _row() -> dict:
    return {"card": FILED, "title": "Touch a file", "body": f"It changes `{PATH}`.",
            "repository": "dreadnought-foundry/bureau-pipeline",
            "context": {"created_at": "2026-09-15T00:00:00.000Z", "age_days": 28},
            "excluded": None}


def _newer(lops):
    """The newer-cards lookup alone: a `lops` with no key asks no problem search."""
    lops.key = None
    [row] = groom_lookups.cards([_row()], lops=lops, now=NOW)
    look = row["lookups"]
    return look["newer_cards"], look["newer_cards_why"]


RUNNERS = {"epics": _epics, "named": _named, "verify": _verify, "drafts": _drafts,
           "holds": _holds, "newer": _newer}
WANT = {
    "epics": [{"identifier": EPIC, "title": "[EPIC] the plan",
               "description": "the plan paragraph", "comments": [f"a comment on {EPIC}"]},
              {"identifier": LIT, "title": "[EPIC] the next plan",
               "description": "what comes next", "comments": [f"a comment on {LIT}"]}],
    "named": {DONE: {"identifier": DONE, "title": "Shipped", "state": {"name": "Done"},
                     "children": {"nodes": []}},
              OPEN: {"identifier": OPEN, "title": "Being planned",
                     "state": {"name": "Planning"}, "children": {"nodes": []}}},
    "verify": [(True, f"{DONE} is Done"),
               (False, f"{OPEN} is in Planning and has not been approved")],
    "drafts": ([], "2026-10-01"),
    "holds": {DONE: "Done", OPEN: "Planning"},
    "newer": ([{"identifier": NEWER, "title": "the newer card", "state": "Planning",
                "path": PATH}], None),
}
READERS = tuple(WANT)
#: The door read each reader asks, and the copy it reads when the door does not
#: answer — what it read from Linear before, in the door's shape.
READ = {"epics": "board", "named": "cards", "verify": "cards", "drafts": "cards",
        "holds": "cards", "newer": "search"}
COPY = {
    "epics": [("board", ("Green Light", "In Progress"), 1, False)],
    "named": [("cards", (DONE, OPEN), 1, False)],
    "verify": [("cards", (DONE,), 1, False), ("cards", (OPEN,), 1, False)],
    "drafts": [("cards", (REWRITTEN,), 1, False)],
    "holds": [("cards", (DONE, OPEN), 1, False)],
    "newer": [("search", (PATH,), groom_lookups.SEARCH_FIRST)],
}
#: What a held read leaves the caller, Linear never asked: the phase skipped
#: exactly as a failed Linear read skips it today.
HELD = {
    "named": {DONE: "linear-hold", OPEN: "linear-hold"},
    "verify": [(False, f"{DONE} could not be read this run"),
               (False, f"{OPEN} could not be read this run")],
    "holds": {DONE: None, OPEN: None},
    "newer": ([], groom_lookups.DOOR_HELD.format(reason="linear-hold")),
}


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
    assert not [c for c, row in rows.items() if "under DRE-9313" in row["reason"]]


def test_the_groom_rows_that_do_not_move_stand():
    sites = clr.scan(ROOT)
    rows = _rows()
    for caller in ("groom_context.read_closed_cards", "groom_context.read_initiatives",
                   "groom_lookups._matched_work",
                   "groom_verify.read_card", "groomer.accepted_draft",
                   "groomer.read_population"):
        assert caller in sites, caller
        assert caller in rows, caller
    # Moved onto the door's children read under DRE-9558, which removed it.
    assert "groom_readiness.read_epics" not in sites
    assert "groom_readiness.read_epics" not in rows


def test_the_check_holds_the_scan_to_the_ledger():
    done = subprocess.run([sys.executable, str(ROOT / "scripts" / "check_linear_reads.py"),
                           "--root", str(ROOT)], capture_output=True, text=True, cwd=ROOT)
    assert done.returncode == 0, done.stdout + done.stderr


def test_the_moved_readers_own_linear_queries_are_gone():
    assert not hasattr(groom_context, "EPICS_QUERY")
    assert not hasattr(groom_readiness, "named_query")
    assert not hasattr(groom_verify, "TARGET_QUERY")
    # The drain's own description read (`accepted_draft`) stays on Linear.
    assert "DESCRIPTION_QUERY" not in inspect.getsource(groomer._drafts_to_post)
    assert "gql" not in inspect.getsource(groomer._drafts_to_post)
    assert not hasattr(groomer, "hold_states_query")
    assert not hasattr(groom_lookups, "_search_query")


# ── 2. mode on, the door answering: no Linear request ──────────────────────


@pytest.mark.parametrize("name", READERS)
def test_each_read_is_read_off_the_door_with_no_linear_request(monkeypatch, lops, copies,
                                                               name, capsys):
    with door_at(monkeypatch) as door:
        assert RUNNERS[name](lops) == WANT[name]
    assert lops.reads == [] and copies.calls == []
    assert _fallbacks(capsys.readouterr().err) == []
    asked = door.asked(f"/{READ[name]}")
    assert asked, name
    for request in asked:
        if READ[name] == "search":
            assert request["query"]["scope"] == "fleet"
            assert request["query"]["first"] == str(groom_lookups.SEARCH_FIRST)
            continue
        assert request["headers"]["x-bureau-max-age"] == str(bureau_read.BOARD_MAX_AGE)
        assert request["query"]["comments"] == "1"
        if READ[name] == "board":
            assert request["query"]["scope"] == "fleet"


def test_the_epics_ask_the_in_flight_epic_lanes_at_fleet_scope(monkeypatch, lops, copies):
    with door_at(monkeypatch) as door:
        _epics(lops)
    [asked] = door.asked("/board")
    assert asked["query"]["lanes"].split(",") == ["Green Light", "In Progress"]
    assert asked["query"]["scope"] == "fleet"


def test_the_newer_cards_lookup_asks_the_door_for_each_path(monkeypatch, lops, copies):
    with door_at(monkeypatch) as door:
        _newer(lops)
    assert [r["query"]["term"] for r in door.asked("/search")] == [PATH]


# ── 3. mode on, the door UNKNOWN: one copy read, one fallback line ─────────


def _unknown(door: FakeDoor, name: str, reason: str = "lane-not-held") -> None:
    door.routes[f"/{READ[name]}"] = door.unknown(reason)


@pytest.mark.parametrize("name", READERS)
def test_an_unknown_read_reads_its_copy_once(monkeypatch, lops, copies, name, capsys):
    with door_at(monkeypatch) as door:
        _unknown(door, name)
        assert RUNNERS[name](lops) == WANT[name]
    assert copies.calls == COPY[name]
    assert lops.reads == []
    lines = _fallbacks(capsys.readouterr().err)
    assert len(lines) == len(COPY[name]), lines
    for line in lines:
        assert f"read={READ[name]}" in line and "reason=lane-not-held" in line


#: The text each copy sends Linear, by the read.
SENT = {"board": "state: {name: {in: $states}}", "cards": "number: {in: $numbers}",
        "search": "t0: searchIssues(term: $t0, first: 25)"}


@pytest.mark.parametrize("name", READERS)
def test_an_unknown_read_reaches_linear_through_the_real_copy(monkeypatch, lops, name,
                                                              capsys):
    with door_at(monkeypatch) as door:
        _unknown(door, name)
        assert RUNNERS[name](lops) == WANT[name]
    assert len(lops.reads) == len(COPY[name])
    for query, _variables in lops.reads:
        assert SENT[READ[name]] in query, query
    assert len(_fallbacks(capsys.readouterr().err)) == len(COPY[name])


def test_the_problem_search_reads_linear_through_the_search_copy(monkeypatch, lops,
                                                                 copies):
    row = _row()
    with door_at(monkeypatch) as door:
        door.routes["/search"] = door.unknown("stale")
        groom_lookups.cards([row], lops=lops, now=NOW)
    terms = groom_lookups.problem_terms(row)
    assert copies.calls[0] == ("search", tuple(terms), groom_lookups.SEARCH_FIRST)
    assert row["matched_work"]["source"] == "linear"


def test_the_search_copy_keeps_the_wait_and_the_second_ask(monkeypatch, lops):
    """Linear's search-speed refusal, raised as it came by the copy: one wait,
    one second ask, and the newer cards found."""
    asked = []
    real = lops.gql

    def gql(query, variables=None, **kw):
        asked.append(variables)
        if len(asked) == 1:
            raise linear_ops.LinearSearchTooFast("You're trying to search issues too fast")
        return real(query, variables, **kw)
    monkeypatch.setattr(lops, "gql", gql)
    with door_at(monkeypatch, mode="off"):
        assert _newer(lops) == WANT["newer"]
    assert len(asked) == 2


# ── 4. linear-hold: the phase skipped, Linear never asked ──────────────────


@pytest.mark.parametrize("name", ("named", "verify", "holds", "newer"))
def test_a_held_read_skips_its_phase_with_no_linear_request(monkeypatch, lops, copies,
                                                            name, capsys):
    with door_at(monkeypatch) as door:
        _unknown(door, name, reason=bureau_read.LINEAR_HOLD)
        got = RUNNERS[name](lops)
    assert copies.calls == [] and lops.reads == []
    if name == "named":
        got = {ident: ("linear-hold" if "linear-hold" in record["unread"] else record)
               for ident, record in got.items()}
    assert got == HELD[name]
    assert "read-door: skipped" in capsys.readouterr().err


def test_held_epics_are_an_unread_source_of_the_pack(monkeypatch, lops, copies):
    with door_at(monkeypatch) as door:
        _unknown(door, "epics", reason=bureau_read.LINEAR_HOLD)
        with pytest.raises(bureau_read.ReadUnknown) as held:
            _epics(lops)
        assert held.value.skip
    assert copies.calls == [] and lops.reads == []


def test_held_epics_leave_the_rest_of_the_pack_read(monkeypatch, lops, copies):
    monkeypatch.setattr(groom_context, "read_initiatives", lambda _lops: [])
    monkeypatch.setattr(groom_context, "read_closed_cards", lambda _lops, **_kw: [])
    monkeypatch.setattr(groom_context, "read_merged_prs", lambda **_kw: {
        "rows": [], "total_count": 0, "unread_owners": {}})
    with door_at(monkeypatch) as door:
        _unknown(door, "epics", reason=bureau_read.LINEAR_HOLD)
        pack = groom_context.read_pack(lops, now=NOW)
    assert copies.calls == [] and lops.reads == []
    assert "epics_in_progress" in json.dumps(pack)
    assert "linear-hold" in json.dumps(pack)


def test_a_held_draft_read_reads_the_copy_as_card_via_door_does(monkeypatch, lops,
                                                                copies):
    with door_at(monkeypatch) as door:
        _unknown(door, "drafts", reason=bureau_read.LINEAR_HOLD)
        assert _drafts(lops) == WANT["drafts"]
    assert copies.calls == COPY["drafts"]
    assert lops.reads == []


# ── 5. mode off: the copy, and no fallback line ────────────────────────────


@pytest.mark.parametrize("name", READERS)
def test_off_reads_each_through_its_copy_and_prints_no_fallback_line(
        monkeypatch, lops, copies, name, capsys):
    with door_at(monkeypatch, mode="off") as door:
        assert RUNNERS[name](lops) == WANT[name]
    assert door.requests == []
    assert lops.reads == []
    assert copies.calls == COPY[name]
    assert _fallbacks(capsys.readouterr().err) == []


@pytest.mark.parametrize("name", READERS)
def test_off_reaches_linear_through_the_real_copy_once(monkeypatch, lops, name, capsys):
    with door_at(monkeypatch, mode="off") as door:
        assert RUNNERS[name](lops) == WANT[name]
    assert door.requests == []
    assert len(lops.reads) == len(COPY[name])
    assert _fallbacks(capsys.readouterr().err) == []
