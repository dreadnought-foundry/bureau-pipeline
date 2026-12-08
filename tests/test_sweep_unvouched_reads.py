"""The sweep's three reads the door cannot serve go to Linear by name (DRE-9917).

DRE-9825's run found three readings where the sweep and the merge follow-up
fell back to the read door's Linear copy on an answer the door gives by its
own design, not by a failure:

| Reader | Read | Reason | Named read |
| -- | -- | -- | -- |
| Reconcile / sweep | lane-history | history-unproved | `reconcile._epic_lane_moves` |
| Reconcile / sweep | cards | thread-incomplete | `reconcile._busy_threads` |
| Linear Sync / conflict-sweep | cards | pull-request | `reconcile._pull_request_card` |

Each is a `kept` row on `config/linear-direct-reads.json` (DRE-9915): a
function of its own that sends its read itself. So in mode `on`, with the door
answering each the way it answered in the reading, the reader:

* takes its answer from the named function,
* prints no `read-fallback:` line for that read — a kept read is not a
  fallback, and the zero-fallback hour counts those lines, and
* calls no `door_reads.linear_*` copy.

And the door still serves what it can: an epic whose lane history it answers,
a thread it serves whole, and the head branch's own card are each read
through the door and never through the named function.

The door and the issuer are `tests/bureau_read_fakes.py`, on 127.0.0.1, so
every read goes the real way through `bureau_read`. Linear is a stub that
answers each card by number and records every request.

Run: cd bureau-pipeline && python3 -m pytest tests/test_sweep_unvouched_reads.py -v
"""
from __future__ import annotations

import contextlib
import copy
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
# The suite-wide defaults `tests/test_epic_records.py` sets too: `reconcile`
# reads them once, at import, for every suite in the process. These tests point
# the repo at portico, the fake door's caller, through `_fresh` alone.
os.environ.setdefault("REPO", "dreadnought-foundry/agent-bureau")
os.environ.setdefault("REPO_SLUG", "agent-bureau")
os.environ.setdefault("GH_TOKEN", "x")

import bureau_read  # noqa: E402
import door_reads  # noqa: E402
import linear_ops  # noqa: E402
import reconcile  # noqa: E402
from bureau_read_fakes import FakeDoor, FakeIssuer, card, door_env, lane_move  # noqa: E402
from epic_record_fakes import DOOR_ENVS  # noqa: E402

REPO_LABEL = "repo:portico"
AT = "2026-12-07T21:00:00.000Z"

#: Every Linear copy the read door keeps (`door_reads`' module docstring).
COPIES = ("linear_cards", "linear_board", "linear_dependents", "linear_search",
          "linear_workflow_states", "linear_children", "linear_lane_history")


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in (*DOOR_ENVS, "MERGED_CARD"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(reconcile, "REPO", "dreadnought-foundry/portico")
    monkeypatch.setattr(reconcile, "REPO_SLUG", "portico")
    monkeypatch.setattr(reconcile, "MAX_WIP", 5)
    bureau_read.reset_for_tests()
    reconcile.reset_sweep_cards()
    linear_ops.open_pass()
    yield
    linear_ops.reset_pass_cache()
    bureau_read.reset_for_tests()
    reconcile.reset_sweep_cards()


@pytest.fixture
def copies(monkeypatch) -> list[str]:
    """Every `door_reads.linear_*` copy, made to record and refuse its call."""
    called: list[str] = []
    for name in COPIES:
        def refuse(*_a, _name=name, **_kw):
            called.append(_name)
            raise AssertionError(f"door_reads.{_name} was called")
        monkeypatch.setattr(door_reads, name, refuse)
    return called


class Linear:
    """Linear as the same cards, each answered by number (`number: {in: …}`)
    in whatever selection was asked — the whole node, with `history` as
    Linear gives it — and every request recorded. A single-issue read
    (`issue(id:)`) fails the test: nothing here should page a thread."""

    def __init__(self, *cards, history=None):
        self.cards = {c["identifier"]: copy.deepcopy(c) for c in cards}
        self.history = dict(history or {})
        self.reads: list[tuple[str, dict]] = []

    def gql(self, query, variables=None, **_kw):
        q = " ".join(query.split())
        self.reads.append((q, dict(variables or {})))
        numbers = (variables or {}).get("numbers")
        if numbers is None:
            raise AssertionError(f"an unexpected Linear read: {q[:120]}")
        nodes = []
        for ident, node in self.cards.items():
            if int(ident.split("-")[1]) in numbers:
                node = copy.deepcopy(node)
                node["history"] = {"pageInfo": {"hasNextPage": False},
                                   "nodes": list(self.history.get(ident, ()))}
                nodes.append(node)
        return {"issues": {"nodes": nodes}}

    def named(self) -> list[str]:
        return [f"DRE-{n}" for _, v in self.reads for n in v.get("numbers") or ()]


def _wire(monkeypatch, linear: Linear) -> Linear:
    monkeypatch.setattr(linear_ops, "gql", linear.gql)
    return linear


def _spy(monkeypatch, name: str) -> list:
    """Record every call of `reconcile.<name>`, which must exist, and let it run."""
    real = getattr(reconcile, name)
    calls: list = []

    def spy(*args, **kwargs):
        calls.append(args)
        return real(*args, **kwargs)

    monkeypatch.setattr(reconcile, name, spy)
    return calls


@contextlib.contextmanager
def door_at(monkeypatch, *cards, **env):
    with FakeIssuer() as issuer, FakeDoor({c["identifier"]: c for c in cards}) as door:
        for key, value in door_env(door_url=door.url, issuer=issuer, mode="on").items():
            monkeypatch.setenv(key, value)
        for key, value in env.items():
            monkeypatch.setenv(key, value)
        yield door


def _fallbacks(err: str, read: str) -> list[str]:
    return [line for line in err.splitlines()
            if line.startswith(bureau_read.FALLBACK_TAG) and f" read={read} " in line + " "]


# ── 1. history-unproved: the epic record's lane moves ───────────────────────


EPICS = ["DRE-701", "DRE-702"]
DOOR_MOVE = lane_move(AT, "In Progress", "Green Light")
LINEAR_MOVE = {"createdAt": "2026-12-01T10:00:00.000Z", "fromState": {"name": "Queued"},
               "toState": {"name": "In Progress"}}


def _epics() -> list[dict]:
    """The two epics and a child each, in the door's node shape."""
    nodes = []
    for n, ident in enumerate(EPICS):
        nodes.append(card(ident, "In Progress", labels=(REPO_LABEL,), description=f"epic {ident}"))
        nodes.append(card(f"DRE-{900 + n}", "Done", labels=(REPO_LABEL,), parent=ident,
                          created=AT))
    return nodes


def test_history_unproved_reads_the_epics_lane_moves_by_name(monkeypatch, copies, capsys):
    """The reading: bureau-pipeline, 2026-12-07 13:00–14:00 PT, Reconcile /
    sweep, `lane-history` answered `history-unproved` six times."""
    linear = _wire(monkeypatch, Linear(*_epics(), history={e: [LINEAR_MOVE] for e in EPICS}))
    named = _spy(monkeypatch, "_epic_lane_moves")
    with door_at(monkeypatch, *_epics()) as door:
        door.lane_history = {e: [DOOR_MOVE] for e in EPICS}
        door.routes["/lane-history"] = door.unknown("history-unproved")
        records = reconcile.epic_records(EPICS)
        still_open = bureau_read.enabled()
    assert sorted(records) == EPICS, reconcile.epic_record_gap(EPICS[0])
    assert [list(args[0]) for args in named] == [EPICS]
    for ident in EPICS:
        assert records[ident]["history"]["nodes"] == [
            {"createdAt": LINEAR_MOVE["createdAt"], "toState": {"name": "In Progress"}}]
        # The epic's own fields and its children are still the door's.
        assert records[ident]["description"] == f"epic {ident}"
        assert [c["identifier"] for c in records[ident]["children"]["nodes"]] == [
            f"DRE-{900 + EPICS.index(ident)}"]
    # One Linear request, the named read's own: the lane moves of both epics.
    assert sorted(linear.named()) == EPICS
    assert all("history(" in q for q, _ in linear.reads)
    assert copies == []
    assert _fallbacks(capsys.readouterr().err, "lane-history") == []
    assert still_open


def test_one_epic_alone_reads_its_lane_moves_by_name(monkeypatch, copies, capsys):
    """`_read_one_epic_record`, the batch's per-epic fallback, reads the same
    way: an epic the door answers `history-unproved` is read by name."""
    linear = _wire(monkeypatch, Linear(*_epics(), history={e: [LINEAR_MOVE] for e in EPICS}))
    named = _spy(monkeypatch, "_epic_lane_moves")
    with door_at(monkeypatch, *_epics()) as door:
        door.routes["/lane-history"] = door.unknown("history-unproved")
        reconcile._read_one_epic_record(EPICS[0])
    record = reconcile._epic_records[EPICS[0]]
    assert record["history"]["nodes"][0]["createdAt"] == LINEAR_MOVE["createdAt"]
    assert [list(args[0]) for args in named] == [[EPICS[0]]]
    assert linear.named() == [EPICS[0]]
    assert copies == []
    assert _fallbacks(capsys.readouterr().err, "lane-history") == []


def test_an_epic_linear_returns_no_card_for_is_a_gap_never_an_empty_history(
        monkeypatch, copies):
    """`_epic_lane_moves` answers one node per epic asked or raises: an epic
    Linear returns no card for is left out of the record, its gap named,
    never given an empty history — which `mid_epic.green_light_from` would
    read as "no green light" and the epic cap as approved at creation. The
    other epic's lane moves still arrive, read by name on its own."""
    linear = _wire(monkeypatch, Linear(*_epics()[:2], history={EPICS[0]: [LINEAR_MOVE]}))
    named = _spy(monkeypatch, "_epic_lane_moves")
    with door_at(monkeypatch, *_epics()) as door:
        door.routes["/lane-history"] = door.unknown("history-unproved")
        records = reconcile.epic_records(EPICS)
    assert EPICS[1] not in records
    gap = reconcile.epic_record_gap(EPICS[1])
    assert gap != "this pass did not read it" and EPICS[1] in gap, gap
    assert records[EPICS[0]]["history"]["nodes"] == [
        {"createdAt": LINEAR_MOVE["createdAt"], "toState": {"name": "In Progress"}}]
    # The batch asked for both and failed whole; then each epic alone.
    assert [list(args[0]) for args in named] == [EPICS, [EPICS[0]], [EPICS[1]]]
    assert set(linear.named()) == set(EPICS)
    assert copies == []


def test_an_epic_the_door_answers_is_read_through_the_door(monkeypatch, copies, capsys):
    linear = _wire(monkeypatch, Linear(*_epics(), history={e: [LINEAR_MOVE] for e in EPICS}))
    named = _spy(monkeypatch, "_epic_lane_moves")
    with door_at(monkeypatch, *_epics()) as door:
        door.lane_history = {e: [DOOR_MOVE] for e in EPICS}
        records = reconcile.epic_records(EPICS)
    assert sorted(records) == EPICS
    for ident in EPICS:
        assert records[ident]["history"]["nodes"] == [
            {"createdAt": AT, "toState": {"name": "In Progress"}}]
    assert len(door.asked("/lane-history")) == 1
    assert named == []
    assert linear.reads == []
    assert copies == []
    assert _fallbacks(capsys.readouterr().err, "lane-history") == []


def test_any_other_lane_history_answer_still_reads_the_copy_named(monkeypatch, capsys):
    """Only `history-unproved` is read by name: a `stale` answer is a fallback
    as it always was, named once and read through the copy."""
    _wire(monkeypatch, Linear(*_epics()))
    named = _spy(monkeypatch, "_epic_lane_moves")
    read: list = []

    def copy_read(ids, *, first=50, lops=None):
        read.append(list(ids))
        return [{"identifier": i, "history": {"pageInfo": {"hasNextPage": False,
                                                           "endCursor": None},
                                              "nodes": [LINEAR_MOVE]}} for i in ids]

    monkeypatch.setattr(door_reads, "linear_lane_history", copy_read)
    with door_at(monkeypatch, *_epics()) as door:
        door.routes["/lane-history"] = door.unknown("stale")
        records = reconcile.epic_records(EPICS)
    assert sorted(records) == EPICS
    assert read == [EPICS]
    assert named == []
    lines = _fallbacks(capsys.readouterr().err, "lane-history")
    assert len(lines) == 1 and lines[0].endswith("reason=stale"), lines


def test_a_held_lane_history_still_skips_the_phase(monkeypatch, copies):
    _wire(monkeypatch, Linear(*_epics()))
    named = _spy(monkeypatch, "_epic_lane_moves")
    with door_at(monkeypatch, *_epics()) as door:
        door.routes["/lane-history"] = door.unknown("linear-hold")
        with pytest.raises(reconcile.BoardHeld, match="linear-hold"):
            reconcile.epic_records(EPICS)
    assert named == []
    assert copies == []


# ── 2. thread-incomplete: the sweep's busy threads ──────────────────────────


def _busy(ident: str, lane: str = "In Progress") -> dict:
    """A card past the fifty-comment window."""
    return card(ident, lane, labels=(REPO_LABEL,),
                comments=tuple(f"{ident} comment {i}" for i in range(60)))


def test_thread_incomplete_reads_the_named_threads_by_name(monkeypatch, copies, capsys):
    """The reading: agent-bureau, 2026-11-30 13:00–14:00 PT, Reconcile /
    sweep, `cards` answered `thread-incomplete` four times. The named thread
    is read whole from Linear and cached for the pass, so no later reader in
    the pass reads it through a copy."""
    linear = _wire(monkeypatch, Linear(_busy("DRE-1"), _busy("DRE-2")))
    named = _spy(monkeypatch, "_busy_threads")
    with door_at(monkeypatch, _busy("DRE-1"), _busy("DRE-2")) as door:
        door.incomplete_threads = {"DRE-1"}
        reconcile._door_work_cards()
        bodies_1 = linear_ops.comment_bodies("DRE-1")
        bodies_2 = linear_ops.comment_bodies("DRE-2")
    assert [list(args[0]) for args in named] == [["DRE-1"]]
    # One Linear request, the named read's own, for DRE-1's whole thread.
    assert linear.named() == ["DRE-1"]
    assert len(bodies_1) == 60 and bodies_1[-1] == "DRE-1 comment 59"
    assert len(bodies_2) == 60
    # The door served DRE-2 whole on its second ask, as before.
    assert [r["query"]["ids"] for r in door.asked("/cards")] == ["DRE-1,DRE-2", "DRE-2"]
    assert copies == []
    assert _fallbacks(capsys.readouterr().err, "cards") == []


def test_a_thread_the_door_serves_whole_is_read_through_the_door(monkeypatch, copies, capsys):
    linear = _wire(monkeypatch, Linear(_busy("DRE-1"), _busy("DRE-2")))
    named = _spy(monkeypatch, "_busy_threads")
    with door_at(monkeypatch, _busy("DRE-1"), _busy("DRE-2")) as door:
        reconcile._door_work_cards()
        assert len(linear_ops.comment_bodies("DRE-1")) == 60
        assert len(linear_ops.comment_bodies("DRE-2")) == 60
    assert [r["query"]["ids"] for r in door.asked("/cards")] == ["DRE-1,DRE-2"]
    assert named == []
    assert linear.reads == []
    assert copies == []
    assert _fallbacks(capsys.readouterr().err, "cards") == []


def test_any_other_busy_thread_answer_is_still_named(monkeypatch, copies, capsys):
    """Only `thread-incomplete` is read by name: any other UNKNOWN leaves the
    threads to their readers, named once, as the client always named it."""
    linear = _wire(monkeypatch, Linear(_busy("DRE-1")))
    named = _spy(monkeypatch, "_busy_threads")
    with door_at(monkeypatch, _busy("DRE-1")) as door:
        door.routes["/cards"] = door.unknown("relations-stale")
        reconcile._door_work_cards()
    assert named == []
    assert linear.reads == []
    lines = _fallbacks(capsys.readouterr().err, "cards")
    assert len(lines) == 1 and lines[0].endswith("reason=relations-stale"), lines


# ── 3. pull-request: the conflict sweep's park check ────────────────────────


PR_EVENT = {"GITHUB_EVENT_NAME": "pull_request", "GITHUB_HEAD_REF": "agent/DRE-7-the-merged-one"}
PR_CARDS = (card("DRE-7", "In Review", labels=(REPO_LABEL,)),
            card("DRE-17", "In Review", labels=(REPO_LABEL, reconcile.HOLD_LABEL)),
            card("DRE-27", "In Review", labels=(REPO_LABEL,)))


@pytest.mark.parametrize("ident, parked", [("DRE-17", True), ("DRE-27", False)])
def test_pull_request_reads_another_card_by_name(monkeypatch, copies, capsys, ident, parked):
    """The reading: bureau-pipeline, 2026-12-07 13:00–14:00 PT, Linear Sync /
    conflict-sweep, `cards` answered `pull-request` four times. On the merged
    pull request's own `pull_request` run the door serves only the card its
    head branch names; every other conflicted pull request's card is read by
    name, and the park check decides on it as before."""
    linear = _wire(monkeypatch, Linear(*PR_CARDS))
    named = _spy(monkeypatch, "_pull_request_card")
    pr = {"number": 41, "headRefName": f"agent/{ident}-a-sibling"}
    with door_at(monkeypatch, *PR_CARDS, **PR_EVENT) as door:
        assert reconcile.fix_dispatch_blocked(pr) is parked
        still_open = bureau_read.enabled()
    assert [args[0] for args in named] == [ident]
    assert linear.named() == [ident]
    assert door.asked("/cards") == []
    assert copies == []
    assert _fallbacks(capsys.readouterr().err, "cards") == []
    assert still_open


def test_the_head_branchs_own_card_is_read_through_the_door(monkeypatch, copies, capsys):
    linear = _wire(monkeypatch, Linear(*PR_CARDS))
    named = _spy(monkeypatch, "_pull_request_card")
    pr = {"number": 40, "headRefName": "agent/DRE-7-the-merged-one"}
    with door_at(monkeypatch, *PR_CARDS, **PR_EVENT) as door:
        assert reconcile.fix_dispatch_blocked(pr) is False
    assert [r["query"]["ids"] for r in door.asked("/cards")] == ["DRE-7"]
    assert named == []
    assert linear.reads == []
    assert copies == []
    assert _fallbacks(capsys.readouterr().err, "cards") == []


def test_off_a_pull_request_run_every_card_is_the_doors(monkeypatch, copies):
    """The named read is the `pull_request` run's alone: the sweep's own
    park check, on any other event, reads every card through the door."""
    linear = _wire(monkeypatch, Linear(*PR_CARDS))
    named = _spy(monkeypatch, "_pull_request_card")
    with door_at(monkeypatch, *PR_CARDS, GITHUB_EVENT_NAME="schedule") as door:
        assert reconcile.card_parked_for_human("DRE-17") is True
    assert [r["query"]["ids"] for r in door.asked("/cards")] == ["DRE-17"]
    assert named == []
    assert linear.reads == []


def test_an_unreadable_named_card_is_still_parked(monkeypatch, copies):
    """The park check's fail-safe holds on the named read: a card Linear
    will not answer is treated as parked, and no fix agent is sent."""

    def down(*_a, **_kw):
        raise linear_ops.LinearError("Linear is down")

    monkeypatch.setattr(linear_ops, "gql", down)
    with door_at(monkeypatch, *PR_CARDS, **PR_EVENT):
        assert reconcile.card_parked_for_human("DRE-27") is True
    assert copies == []


# ── each named read sends its read itself ───────────────────────────────────


@pytest.mark.parametrize("name", ["_epic_lane_moves", "_busy_threads", "_pull_request_card"])
def test_each_named_read_is_its_own_site_with_no_dre_8898_reason(name):
    """Each function sends Linear its read itself — the read-ledger check
    names it a site of its own — and its docstring gives no DRE-8898 reason
    for staying on Linear: the ledger row is the reason."""
    import check_linear_reads as clr

    assert f"reconcile.{name}" in clr.scan(ROOT)
    doc = getattr(reconcile, name).__doc__ or ""
    assert doc and "It stays on Linear (DRE-8898):" not in doc

