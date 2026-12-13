"""RED-first: the automatic epic start runs in shadow on the sweep (DRE-9951).

On every owner pass of bureau-pipeline's own sweep, a new phase,
`reconcile.shadow_auto_start()`, prints the admission line, one
`auto_start.shadow_line` per epic waiting in Green Light and one summary
line, then how many Linear requests it made. It moves no card, posts no
comment and changes no label, and a read that fails is named in one line and
never turns the sweep red.

Every fake here is Linear itself, as a counting `linear_ops.gql`: the phase's
reads run through their real code (`active_cards`, `door_reads`,
`epic_cap.fleet_state`, `epic_initiative.read`, `admission.read`), so a read
the phase makes twice, or through the wrong door, shows up as a request or as
a query this fake does not answer. The mandates are the one read that is not
Linear's: `mandate.read` runs for real over a stubbed `bureau_read.mandates`,
the console's records as the read door serves them (DRE-10263), so a mandate
read sent to Linear is a query this fake does not answer.

Run: cd bureau-pipeline && python3 -m pytest tests/test_reconcile_auto_start_shadow.py -v
"""
from __future__ import annotations

import contextlib
import copy
import inspect
import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")
os.environ.setdefault("REPO_SLUG", "bureau-pipeline")
os.environ.setdefault("GH_TOKEN", "x")

import admission  # noqa: E402
import auto_start  # noqa: E402
import bureau_read  # noqa: E402
import door_reads  # noqa: E402
import epic_cap  # noqa: E402
import epic_initiative  # noqa: E402
import green_light_reply  # noqa: E402
import linear_ops  # noqa: E402
import mandate  # noqa: E402
import plan_critic  # noqa: E402
import proof_reach  # noqa: E402
import reconcile  # noqa: E402
from test_epic_cap_sweep import Board, _main_world  # noqa: E402

OWNER = epic_cap.START_OWNER_SLUG
ME = "user-fleet"
STRANGER = "user-stranger"
CEO = "user-ceo"
DELTA = ("init-delta", "DeltaSolv MVP")
FOUNDRY = ("init-foundry", "Foundry")
NOW = datetime.now(UTC)
#: What `requests_made()` reads before the phase starts: the phase must print
#: a difference, never the process's whole count.
BEFORE = 40

WRITES = ("cmd_advance", "cmd_comment", "cmd_state", "add_label", "remove_label",
          "cmd_label", "guarded_state_write")


def _iso(minutes_ago: float) -> str:
    return (NOW - timedelta(minutes=minutes_ago)).isoformat().replace("+00:00", "Z")


# --------------------------------------------------------------------------- #
# the board                                                                    #
# --------------------------------------------------------------------------- #

def _comment(body: str, minutes_ago: float, user: str | None) -> dict:
    return {"body": body, "createdAt": _iso(minutes_ago),
            "user": {"id": user} if user else None}


def _passed(user: str | None = ME) -> list[dict]:
    """Both critics passed, newest first as Linear returns a thread."""
    return [
        _comment(plan_critic.marker(plan_critic.STAGE_POST, 1, plan_critic.PASS), 30, user),
        _comment(plan_critic.marker(plan_critic.STAGE_PRE, 1, plan_critic.PASS), 60, user),
        _comment("The plan, written up.", 90, STRANGER),
    ]


def _labels(*names) -> dict:
    return {"nodes": [{"name": n} for n in names], "pageInfo": {"hasNextPage": False}}


def _child(ident: str, n: int, *, state="Queued") -> dict:
    return {"id": f"uuid-{ident}-{n}", "identifier": f"{ident}-K{n}",
            "title": f"Build part {n}", "description": "Ordinary work.",
            "createdAt": _iso(500 - n), "updatedAt": _iso(5), "priority": 3,
            "state": {"name": state}, "labels": _labels("repo:bureau-pipeline"),
            "parent": {"identifier": ident, "state": {"name": "Green Light"}},
            "children": {"nodes": []},
            "comments": {"nodes": [], "pageInfo": {"hasNextPage": False,
                                                   "endCursor": None}}}


class Epic:
    """One epic waiting in Green Light: its thread, its children and its
    initiative (`None` for an epic in no project)."""

    def __init__(self, ident, *, initiative=DELTA, thread=None, kids=2,
                 queued=False, title=None, approved=None):
        self.ident = ident
        self.queued = queued
        #: When the CEO moved it to In Progress, as the history read answers
        #: it (`epic_cap.WAITING_NODE`), or None for an epic never pressed.
        self.approved = approved
        self.initiative = initiative
        self.thread = _passed() if thread is None else thread
        self.kids = [_child(ident, n) for n in range(1, kids + 1)]
        labels = ["repo:bureau-pipeline"] + ([epic_cap.QUEUED_LABEL] if queued else [])
        self.card = {
            "id": f"uuid-{ident}", "identifier": ident,
            "title": title or f"[EPIC] {ident} onboarding",
            "description": "An ordinary epic.", "createdAt": _iso(10_000),
            "updatedAt": _iso(10), "priority": 3, "state": {"name": "Green Light"},
            "labels": _labels(*labels),
            "parent": None,
            "children": {"nodes": [{"id": k["id"]} for k in self.kids[:1]]},
        }

    def waiting_node(self) -> dict:
        """The epic as `epic_cap.WAITING_QUERY` answers it: with its history."""
        entries = ([{"createdAt": self.approved, "toState": {"name": "In Progress"}}]
                   if self.approved else [])
        return {key: copy.deepcopy(self.card[key])
                for key in ("identifier", "title", "priority", "createdAt", "state")
                } | {"history": {"nodes": entries}}

    def window(self) -> dict:
        return {"nodes": copy.deepcopy(self.thread[:50]),
                "pageInfo": {"hasNextPage": len(self.thread) > 50, "endCursor": None}}


def _mandate_record(initiative, *, epics=3, standing=False, status="signed") -> dict:
    """One initiative's mandate as the read door serves it at `/mandates`."""
    iid, name = initiative
    return {"initiative_id": iid, "initiative": name, "status": status, "epics": epics,
            "cards_per_epic": 5, "repos": ["bureau-pipeline"],
            "ends": "standing" if standing else "2099-12-31", "kept_acts": [],
            "by": "the CEO", "at": _iso(5_000), "record_id": f"record-{iid}",
            "carried_from": None}


def _in_progress(ident: str) -> dict:
    """An epic in motion: In Progress with one child an agent builds."""
    return {"identifier": ident, "title": f"[EPIC] {ident}", "priority": 3,
            "createdAt": _iso(20_000), "state": {"name": "In Progress"},
            "children": {"nodes": [{
                "identifier": f"{ident}-K1", "title": "Build it",
                "state": {"name": "Queued"}, "labels": _labels(),
                "children": {"nodes": []}}],
                "pageInfo": {"hasNextPage": False}}}


def _page(nodes, key="issues") -> dict:
    return {key: {"nodes": nodes, "pageInfo": {"hasNextPage": False, "endCursor": None}}}


class Linear:
    """Linear as the phase reads it, one `gql` request at a time, counted.

    `epics` wait in Green Light; `moving` is `{identifier: initiative or None}`
    for the epics in motion; `mandates` the console's records, served by the
    stubbed `bureau_read.mandates`, never by Linear;
    `board` the open cards the admission count reads. `fail` names a read
    that raises."""

    def __init__(self, epics=(), *, moving=None, mandates=None, board=(),
                 viewer=ME, fail=None):
        self.epics = {e.ident: e for e in epics}
        self.moving = dict(moving or {})
        self.mandates = list(mandates if mandates is not None
                             else [_mandate_record(DELTA)])
        self.board = list(board)
        self.viewer = viewer
        self.fail = fail
        self.requests = BEFORE
        self.asked = []

    def _initiative_of(self, ident):
        if ident in self.epics:
            return self.epics[ident].initiative
        return self.moving.get(ident)

    def _ask(self, kind):
        self.asked.append(kind)
        if kind == self.fail:
            raise linear_ops.LinearError(f"the {kind} read was refused")

    def door_mandates(self):
        """`bureau_read.mandates()`: the door's answer, never a Linear request."""
        self.asked.append("mandates")
        if self.fail == "mandates":
            raise bureau_read.ReadUnknown("unavailable", "the mandates read was refused",
                                          unavailable=True)
        return {"schema": bureau_read.SCHEMA, "read_at": _iso(0),
                "mandates": copy.deepcopy(self.mandates)}

    def gql(self, query, variables=None, **_):
        self.requests += 1
        v = dict(variables or {})
        if query.lstrip().startswith("mutation"):
            raise AssertionError(f"the shadow sent Linear a write: {query[:60]}")
        if "viewer" in query:
            self._ask("viewer")
            return {"viewer": {"id": self.viewer}}
        if "EpicInitiatives" in query:
            self._ask("initiatives")
            nodes = []
            for ident in [*self.epics, *self.moving]:
                if int(ident.split("-")[1]) not in v["numbers"]:
                    continue
                init = self._initiative_of(ident)
                project = None if init is None else {
                    "id": f"project-{init[0]}", "name": init[1],
                    "initiatives": {"nodes": [{"id": init[0], "name": init[1],
                                               "status": "Active",
                                               "targetDate": None}]}}
                nodes.append({"identifier": ident, "project": project})
            return {"issues": {"nodes": nodes}}
        if "$teams" in query:
            self._ask("fleet")
            if 'eq: "In Progress"' in query:
                return _page([_in_progress(i) for i in self.moving])
            # The line: the queued epics waiting in Green Light, history and all.
            return _page([e.waiting_node() for e in self.epics.values() if e.queued])
        if "id" in v and "children(" in query:
            self._ask("children")
            epic = self.epics[v["id"]]
            return {"issue": {"children": {
                "nodes": copy.deepcopy(epic.kids),
                "pageInfo": {"hasNextPage": False, "endCursor": None}}}}
        if "numbers" in v:
            self._ask("threads")
            nodes = []
            for ident, epic in self.epics.items():
                if int(ident.split("-")[1]) in v["numbers"]:
                    node = copy.deepcopy(epic.card)
                    node["comments"] = {"nodes": copy.deepcopy(epic.thread),
                                        "pageInfo": {"hasNextPage": False,
                                                     "endCursor": None}}
                    nodes.append(node)
            return {"issues": {"nodes": nodes}}
        if v.get("states") == ["Green Light"]:
            self._ask("green-light")
            cards = []
            for epic in self.epics.values():
                card = copy.deepcopy(epic.card)
                card["comments"] = epic.window()
                cards.append(card)
            return _page(cards)
        if "states" in v:
            self._ask("admission")
            return _page(copy.deepcopy(self.board))
        raise AssertionError(f"a read this board does not answer: {query[:120]}")

    def requests_made(self):
        return self.requests

    @contextlib.contextmanager
    def patched(self):
        with contextlib.ExitStack() as stack:
            enter = stack.enter_context
            enter(mock.patch.object(linear_ops, "gql", self.gql))
            enter(mock.patch.object(linear_ops, "requests_made", self.requests_made))
            enter(mock.patch.object(bureau_read, "mandates", self.door_mandates))
            for name in WRITES:
                if hasattr(linear_ops, name):
                    enter(mock.patch.object(linear_ops, name, side_effect=AssertionError(
                        f"the shadow called linear_ops.{name}")))
            yield self


@pytest.fixture(autouse=True)
def _world(monkeypatch):
    monkeypatch.delenv(bureau_read.MODE_ENV, raising=False)
    monkeypatch.setattr(reconcile, "REPO", f"dreadnought-foundry/{OWNER}")
    monkeypatch.setattr(reconcile, "REPO_SLUG", OWNER)
    ledgers = (reconcile._write_failures, reconcile._read_failures,
               reconcile._stale_defects)
    for ledger in ledgers:
        ledger.clear()
    yield
    for ledger in ledgers:
        ledger.clear()


def _shadow(linear, capsys) -> list[str]:
    """One run of the phase; its stdout lines."""
    capsys.readouterr()
    with linear.patched():
        reconcile.shadow_auto_start()
    return capsys.readouterr().out.splitlines()


def _tagged(lines) -> list[str]:
    return [l for l in lines if l.startswith((auto_start.TAG, admission.TAG))]


def _epic_lines(lines) -> list[str]:
    return [l for l in lines if l.startswith(f"{auto_start.TAG} DRE-")]


@contextlib.contextmanager
def _spy(module, name):
    """Wrap `module.name`, recording each call's arguments."""
    real = getattr(module, name)
    calls = []

    def spy(*args, **kwargs):
        calls.append((args, kwargs))
        return real(*args, **kwargs)

    with mock.patch.object(module, name, spy):
        yield calls


def _admission_line(board=(), cap=None) -> str:
    return admission.line(admission.count(board), cap or admission.load()["cap"])


# --------------------------------------------------------------------------- #
# the lines                                                                    #
# --------------------------------------------------------------------------- #

def test_three_epics_print_one_line_each_then_the_summary(capsys):
    linear = Linear([Epic("DRE-101"),
                     Epic("DRE-102", initiative=None),
                     Epic("DRE-103", thread=_passed(STRANGER))])
    lines = _tagged(_shadow(linear, capsys))
    assert lines[0] == _admission_line()
    epics = lines[1:4]
    assert [l.split()[1] for l in epics] == ["DRE-101", "DRE-102", "DRE-103"]
    assert epics[0].startswith("auto-start: DRE-101 would start — all five hold: ")
    assert epics[1].startswith(
        "auto-start: DRE-102 would wait (left for the CEO) — condition 2 live-mandate: ")
    assert epics[2].startswith(
        "auto-start: DRE-103 would wait (left for the CEO) — condition 1 critics-passed: ")
    assert lines[4] == ("auto-start: shadow — 3 in Green Light, 1 would start, "
                        "0 queued, 2 left for the CEO; moved 0")
    assert lines[5].startswith("auto-start: shadow read made ")
    assert len(lines) == 6
    assert len(_epic_lines(lines)) == 3


def test_a_queued_epic_is_read_too_and_a_card_that_is_no_epic_is_not(capsys):
    plain = Epic("DRE-104", title="A one-off waiting on the CEO")
    plain.card["children"] = {"nodes": []}
    linear = Linear([Epic("DRE-101", queued=True), plain])
    lines = _epic_lines(_shadow(linear, capsys))
    assert [l.split()[1] for l in lines] == ["DRE-101"]


def test_no_slot_for_the_initiative_is_queued(capsys):
    linear = Linear([Epic("DRE-101")], moving={"DRE-201": DELTA, "DRE-202": DELTA},
                    mandates=[_mandate_record(DELTA, epics=2)])
    lines = _tagged(_shadow(linear, capsys))
    assert _epic_lines(lines)[0].startswith(
        "auto-start: DRE-101 would wait (queued) — condition 3 fits-mandate: ")
    assert ("auto-start: shadow — 1 in Green Light, 0 would start, 1 queued, "
            "0 left for the CEO; moved 0") in lines


def test_a_dated_mandate_with_nothing_in_motion_still_holds_its_slots(capsys):
    """A standing initiative borrows only the slots no dated mandate holds,
    and a dated mandate with no epic anywhere near the shadow still holds
    its own (`epic_cap.room_for`'s standing branch is over every mandate)."""
    cap = epic_cap.load()["cap"]
    moving = {f"DRE-{200 + n}": None for n in range(cap - 3)}
    linear = Linear([Epic("DRE-101", initiative=FOUNDRY)], moving=moving,
                    mandates=[_mandate_record(FOUNDRY, epics=3, standing=True),
                              _mandate_record(DELTA, epics=4)])
    lines = _tagged(_shadow(linear, capsys))
    assert _epic_lines(lines) == [
        "auto-start: DRE-101 would wait (queued) — condition 3 fits-mandate: no slot "
        f"for Foundry — {cap - 3} in motion + 4 held unused of {cap}"]
    assert ("auto-start: shadow — 1 in Green Light, 0 would start, 1 queued, "
            "0 left for the CEO; moved 0") in lines


def test_room_for_one_starts_one_and_queues_the_rest_in_line_order(capsys):
    """Each epic is decided on the board the ones before it in line leave:
    with one DeltaSolv MVP slot free, one would start and two queue. The line
    is `epic_cap`'s order — Urgent DRE-103 first — not the board's."""
    urgent = Epic("DRE-103")
    urgent.card["priority"] = 1
    linear = Linear([Epic("DRE-101"), Epic("DRE-102"), urgent],
                    moving={"DRE-201": DELTA},
                    mandates=[_mandate_record(DELTA, epics=2)])
    lines = _tagged(_shadow(linear, capsys))
    epics = _epic_lines(lines)
    assert [l.split()[1] for l in epics] == ["DRE-103", "DRE-101", "DRE-102"]
    assert epics[0].startswith("auto-start: DRE-103 would start — all five hold: ")
    for line in epics[1:]:
        assert " would wait (queued) — condition 3 fits-mandate: no slot for " \
               "DeltaSolv MVP — 2 of 2 DeltaSolv MVP epics in motion" in line
    assert ("auto-start: shadow — 3 in Green Light, 1 would start, 2 queued, "
            "0 left for the CEO; moved 0") in lines


def test_the_earlier_approved_epic_takes_the_last_slot_not_the_earlier_filed(capsys):
    """The line's second key is the approval time, as `epic_cap` reads it off
    the waiting epics' history — not the epic's own filing time. DRE-101 was
    filed first and approved second; DRE-102 filed second and approved first.
    With one slot, DRE-102 is the one that would start (round 2's finding)."""
    older = Epic("DRE-101", queued=True, approved="2026-12-09T00:00:00.000Z")
    older.card["createdAt"] = "2026-01-01T00:00:00.000Z"
    newer = Epic("DRE-102", queued=True, approved="2026-12-01T00:00:00.000Z")
    newer.card["createdAt"] = "2026-11-01T00:00:00.000Z"
    linear = Linear([older, newer], mandates=[_mandate_record(DELTA, epics=1)])
    lines = _tagged(_shadow(linear, capsys))
    epics = _epic_lines(lines)
    assert [l.split()[1] for l in epics] == ["DRE-102", "DRE-101"]
    assert epics[0].startswith("auto-start: DRE-102 would start — all five hold: ")
    assert epics[1].startswith("auto-start: DRE-101 would wait (queued) — "
                               "condition 3 fits-mandate: no slot for DeltaSolv MVP")
    assert ("auto-start: shadow — 2 in Green Light, 1 would start, 1 queued, "
            "0 left for the CEO; moved 0") in lines


def test_an_epic_not_in_the_line_falls_back_to_its_filing_time(capsys):
    """An epic in Green Light the waiting read does not return — one with no
    `epic-queued` label — is ranked on its own card: `epic_cap.approval_time`
    then answers its `createdAt`, as `epic_cap` itself would."""
    fresh = Epic("DRE-102")
    fresh.card["createdAt"] = "2026-01-01T00:00:00.000Z"
    queued = Epic("DRE-101", queued=True, approved="2026-12-01T00:00:00.000Z")
    queued.card["createdAt"] = "2025-06-01T00:00:00.000Z"
    linear = Linear([queued, fresh], mandates=[_mandate_record(DELTA, epics=1)])
    epics = _epic_lines(_tagged(_shadow(linear, capsys)))
    assert [l.split()[1] for l in epics] == ["DRE-102", "DRE-101"]
    assert epics[0].startswith("auto-start: DRE-102 would start — ")


def test_a_start_takes_a_fleet_slot_another_initiative_then_lacks(capsys):
    """Two dated initiatives, each with room of its own, and one slot left
    in the fleet: the first in line takes it, the second queues on the cap."""
    cap = epic_cap.load()["cap"]
    moving = {f"DRE-{200 + n}": None for n in range(cap - 1)}
    linear = Linear([Epic("DRE-101"), Epic("DRE-102", initiative=FOUNDRY)],
                    moving=moving,
                    mandates=[_mandate_record(DELTA), _mandate_record(FOUNDRY)])
    lines = _tagged(_shadow(linear, capsys))
    epics = _epic_lines(lines)
    assert epics[0].startswith("auto-start: DRE-101 would start — all five hold: ")
    assert epics[1] == (
        "auto-start: DRE-102 would wait (queued) — condition 3 fits-mandate: no slot "
        f"for Foundry — {cap} in motion of {cap}")
    assert ("auto-start: shadow — 2 in Green Light, 1 would start, 1 queued, "
            "0 left for the CEO; moved 0") in lines


# --------------------------------------------------------------------------- #
# the reads, once a pass                                                       #
# --------------------------------------------------------------------------- #

def test_one_initiative_read_for_all_seven_and_one_mandate_read(capsys):
    moving = {"DRE-201": DELTA, "DRE-202": DELTA, "DRE-203": FOUNDRY, "DRE-204": None}
    linear = Linear([Epic("DRE-101"), Epic("DRE-102"), Epic("DRE-103", initiative=FOUNDRY)],
                    moving=moving)
    with _spy(epic_initiative, "read") as initiatives, \
            _spy(mandate, "read") as mandates, \
            _spy(auto_start, "decide") as decided:
        _shadow(linear, capsys)
    assert len(initiatives) == 1
    (asked,), _ = initiatives[0]
    assert sorted(asked) == ["DRE-101", "DRE-102", "DRE-103",
                             "DRE-201", "DRE-202", "DRE-203", "DRE-204"]
    # One read of EVERY initiative's comments: `epic_cap.split` is defined
    # over every live mandate, not only the ones these epics reach.
    assert len(mandates) == 1
    args, kwargs = mandates[0]
    ids = args[0] if args else kwargs.get("initiative_ids")
    assert ids is None
    assert len(decided) == 3
    # DRE-101 takes DeltaSolv MVP's third slot, so the two after it are
    # decided on a board with it in motion.
    seen = [(inputs.identifier, inputs.split.in_motion, inputs.split.own)
            for (inputs,), _ in decided]
    assert seen == [("DRE-101", 4, {DELTA[1]: 2}),
                    ("DRE-102", 5, {DELTA[1]: 3}),
                    ("DRE-103", 5, {DELTA[1]: 3})]
    for (inputs,), _ in decided:
        assert inputs.split.cap == epic_cap.load()["cap"]


def test_the_split_is_keyed_by_initiative_with_none_and_unmandated_names(capsys):
    moving = {"DRE-201": DELTA, "DRE-202": None, "DRE-203": FOUNDRY, "DRE-204": DELTA}
    linear = Linear([Epic("DRE-101")], moving=moving)
    with _spy(epic_cap, "split") as splits:
        _shadow(linear, capsys)
    assert len(splits) == 1
    args, kwargs = splits[0]
    cap, mandates, by_initiative = (list(args) + [None] * 3)[:3]
    cap = kwargs.get("cap", cap)
    mandates = kwargs.get("mandates", mandates)
    by_initiative = kwargs.get("in_motion_by_initiative", by_initiative)
    assert cap == epic_cap.load()["cap"]
    assert set(mandates) == {DELTA[1]}
    assert isinstance(mandates[DELTA[1]], mandate.Mandate)
    assert {k: sorted(v) for k, v in by_initiative.items()} == {
        DELTA[1]: ["DRE-201", "DRE-204"], None: ["DRE-202"], FOUNDRY[1]: ["DRE-203"]}
    every = [i for ids in by_initiative.values() for i in ids]
    assert sorted(every) == sorted(moving)


def test_the_children_are_read_at_fleet_scope_once_per_epic(capsys):
    linear = Linear([Epic("DRE-101"), Epic("DRE-102")])
    with _spy(door_reads, "children") as children, \
            _spy(door_reads, "linear_cards") as threads, \
            _spy(linear_ops, "viewer_id") as viewer:
        _shadow(linear, capsys)
    assert [(a[0], k["scope"], k["max_age"]) for a, k in children] == [
        ("DRE-101", "fleet", epic_cap.EPIC_MAX_AGE),
        ("DRE-102", "fleet", epic_cap.EPIC_MAX_AGE)]
    assert len(threads) == 1
    (ids,), kwargs = threads[0]
    assert sorted(ids) == ["DRE-101", "DRE-102"] and kwargs["comments"] == "all"
    assert len(viewer) == 1


# --------------------------------------------------------------------------- #
# it writes nothing                                                            #
# --------------------------------------------------------------------------- #

def test_the_shadow_calls_no_write(capsys):
    linear = Linear([Epic("DRE-101"), Epic("DRE-102", initiative=None)],
                    moving={"DRE-201": DELTA})
    lines = _shadow(linear, capsys)
    assert len(_epic_lines(lines)) == 2
    assert reconcile._write_failures == [] and reconcile._read_failures == []


# --------------------------------------------------------------------------- #
# where it runs                                                                #
# --------------------------------------------------------------------------- #

def test_the_full_sweep_runs_it_after_the_start_and_outside_the_backstops():
    source = inspect.getsource(reconcile.main)
    full = source[source.index("nudges = 0"):]
    start = full.index('_phase("start_queued_epics")')
    shadow = full.index('_phase("shadow_auto_start")')
    carry = full.index('_phase("carry_epics_out_of_todo")')
    assert start < shadow < carry
    tuple_text = full[full.index("for backstop in ("):
                      full.index("):", full.index("for backstop in ("))]
    assert "shadow_auto_start" not in tuple_text
    close_only = source[source.index("if close_only:"):source.index("nudges = 0")]
    assert "shadow_auto_start" not in close_only


def _order(capsys, monkeypatch, slug, **mode):
    monkeypatch.setattr(reconcile, "REPO_SLUG", slug)
    monkeypatch.setattr(reconcile, "REPO", f"dreadnought-foundry/{slug}")
    order = []
    board = Board([], in_motion=0)
    with mock.patch.object(reconcile, "start_queued_epics",
                           side_effect=lambda *a, **k: order.append("start")), \
            mock.patch.object(reconcile, "shadow_auto_start",
                              side_effect=lambda *a, **k: order.append("shadow")), \
            _main_world(board):
        try:
            reconcile.main(**mode)
        except SystemExit:
            pass
    capsys.readouterr()
    return order


def test_the_owners_pass_runs_it_after_the_start(capsys, monkeypatch):
    assert _order(capsys, monkeypatch, OWNER) == ["start", "shadow"]


def test_another_repos_pass_never_runs_it(capsys, monkeypatch):
    assert _order(capsys, monkeypatch, "atlas") == ["start"]


def test_the_phase_itself_reads_nothing_off_the_owners_pass(capsys, monkeypatch):
    monkeypatch.setattr(reconcile, "REPO_SLUG", "atlas")
    linear = Linear([Epic("DRE-101")])
    lines = _shadow(linear, capsys)
    assert linear.asked == [] and _tagged(lines) == []


def test_the_off_rail_list_is_unchanged():
    assert "shadow_auto_start" not in reconcile.OFF_RAIL_SKIPPED
    assert len(reconcile.OFF_RAIL_SKIPPED) == 10


# --------------------------------------------------------------------------- #
# a failed read                                                                #
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("read", ["green-light", "threads", "viewer", "children",
                                  "fleet", "initiatives", "mandates"])
def test_a_failed_read_prints_one_line_and_no_shadow_lines(read, capsys):
    linear = Linear([Epic("DRE-101"), Epic("DRE-102")], moving={"DRE-201": DELTA},
                    fail=read)
    lines = _tagged(_shadow(linear, capsys))
    assert lines[0] == _admission_line()
    assert _epic_lines(lines) == []
    assert not any(" in Green Light, " in l for l in lines)
    failed = [l for l in lines[1:] if not l.startswith("auto-start: shadow read made ")]
    assert len(failed) == 1, lines
    assert failed[0].startswith("auto-start: shadow skipped — ")
    assert f"the {read} read was refused" in failed[0]
    assert lines[-1].startswith("auto-start: shadow read made ")
    assert reconcile._write_failures == [] and reconcile._read_failures == []


def test_the_ceo_ids_are_not_read_the_console_record_is_the_signature(capsys):
    """The console's owner rule is the signature (DRE-10263): the shadow no
    longer reads `green_light_reply.ceo_user_ids`, so a file that cannot say
    them changes no line."""
    linear = Linear([Epic("DRE-101")], moving={"DRE-201": DELTA})

    def unreadable(*_a, **_k):
        raise AssertionError("the shadow read the CEO ids")

    capsys.readouterr()
    with linear.patched(), mock.patch.object(green_light_reply, "ceo_user_ids", unreadable):
        reconcile.shadow_auto_start()
    lines = _tagged(capsys.readouterr().out.splitlines())
    assert not any(l.startswith("auto-start: shadow skipped — ") for l in lines), lines
    (line,) = _epic_lines(lines)
    assert line.startswith("auto-start: DRE-101 would start — all five hold: ")


def test_a_mandates_read_the_door_cannot_answer_starts_nothing(capsys):
    """A 404 — a console release that does not serve `/mandates` yet — is a
    failed read, never "no mandates": the shadow says so and decides nothing."""
    linear = Linear([Epic("DRE-101")])

    def not_served():
        raise bureau_read.ReadUnknown("unavailable", "HTTP 404 not found", status=404,
                                      unavailable=True)

    capsys.readouterr()
    with linear.patched(), mock.patch.object(bureau_read, "mandates", not_served):
        reconcile.shadow_auto_start()
    lines = _tagged(capsys.readouterr().out.splitlines())
    assert _epic_lines(lines) == []
    (failed,) = [l for l in lines if l.startswith("auto-start: shadow skipped — ")]
    assert failed.startswith("auto-start: shadow skipped — the mandates read failed (")
    assert "HTTP 404" in failed


# --------------------------------------------------------------------------- #
# condition 2 over the console's records                                       #
# --------------------------------------------------------------------------- #

def test_an_initiative_with_no_console_record_waits_on_condition_2_named(capsys):
    linear = Linear([Epic("DRE-101", initiative=FOUNDRY)], mandates=[_mandate_record(DELTA)])
    (line,) = _epic_lines(_shadow(linear, capsys))
    assert line.startswith(
        "auto-start: DRE-101 would wait (left for the CEO) — condition 2 live-mandate: ")
    assert line.endswith("Foundry has no live mandate — no mandate in the console"), line


def test_a_signed_in_date_console_record_passes_condition_2(capsys):
    linear = Linear([Epic("DRE-101", initiative=FOUNDRY)],
                    mandates=[_mandate_record(FOUNDRY)])
    (line,) = _epic_lines(_shadow(linear, capsys))
    assert "live-mandate" not in line
    assert line.startswith("auto-start: DRE-101 would start — all five hold: ")


def test_a_draft_console_record_waits_on_condition_2_named(capsys):
    linear = Linear([Epic("DRE-101")], mandates=[_mandate_record(DELTA, status="draft")])
    (line,) = _epic_lines(_shadow(linear, capsys))
    assert " — condition 2 live-mandate: " in line
    assert line.endswith("draft, not signed"), line


def test_a_failed_admission_read_names_it_and_prints_no_shadow_lines(capsys):
    linear = Linear([Epic("DRE-101")], fail="admission")
    lines = _tagged(_shadow(linear, capsys))
    assert not any(l.startswith(admission.TAG) for l in lines)
    assert _epic_lines(lines) == []
    assert len(lines) == 2, lines
    assert lines[0].startswith("auto-start: shadow skipped — ")
    assert "admission" in lines[0]
    assert reconcile._write_failures == [] and reconcile._read_failures == []


# --------------------------------------------------------------------------- #
# the admission line                                                           #
# --------------------------------------------------------------------------- #

def test_with_no_epic_in_green_light_the_admission_line_still_prints(capsys):
    linear = Linear([])
    lines = _tagged(_shadow(linear, capsys))
    assert lines == [
        _admission_line(),
        "auto-start: shadow — 0 in Green Light, 0 would start, 0 queued, "
        "0 left for the CEO; moved 0",
        f"auto-start: shadow read made {linear.requests - BEFORE} Linear request(s)",
    ]
    assert "fleet" not in linear.asked and "initiatives" not in linear.asked


def test_the_admission_count_reads_the_open_board(capsys):
    person = {"identifier": "DRE-301", "title": "Do the thing by hand",
              "state": {"name": "Hand-work"}, "labels": _labels(),
              "parent": None, "children": {"nodes": []}}
    linear = Linear([], board=[person])
    lines = _tagged(_shadow(linear, capsys))
    assert lines[0] == _admission_line([person])
    assert lines[0].startswith("admission: 1 open — 1 person-steps + 0 unproven epics; ")


def test_admission_reads_through_linear_board_at_one_comment(capsys):
    """`admission.read()` runs for real: only `door_reads.linear_board` is
    faked, so `door_reads.board`'s own argument check runs on the way."""
    linear = Linear([])
    seen = []

    def linear_board(lanes, *, comments=50, relations=False, lops=None):
        seen.append((list(lanes), comments))
        return []

    with mock.patch.object(door_reads, "linear_board", linear_board):
        lines = _tagged(_shadow(linear, capsys))
    assert seen == [(admission.open_lanes(), 1)]
    assert lines[0] == _admission_line()


def test_admission_reads_the_door_at_fleet_scope_when_it_is_on(capsys):
    linear = Linear([])
    asked = []

    def board(lanes, *, scope, max_age, comments, relations):
        asked.append((list(lanes), scope, comments))
        return SimpleNamespace(nodes=[])

    with mock.patch.object(door_reads, "_door_on", lambda: True), \
            mock.patch.object(door_reads, "_stopped", lambda read: False), \
            mock.patch.object(bureau_read, "board", board):
        lines = _tagged(_shadow(linear, capsys))
    assert asked == [(admission.open_lanes(), "fleet", 1)]
    assert lines[0] == _admission_line()


# --------------------------------------------------------------------------- #
# the request count                                                            #
# --------------------------------------------------------------------------- #

def test_the_last_line_is_the_requests_the_phase_made(capsys):
    linear = Linear([Epic("DRE-101"), Epic("DRE-102")], moving={"DRE-201": DELTA})
    lines = _tagged(_shadow(linear, capsys))
    made = linear.requests - BEFORE
    # green light, threads, viewer, two children, fleet (two pages),
    # initiatives, the admission board — and the mandates, which are the
    # door's and no Linear request (DRE-10263)
    assert len(linear.asked) == 10 and "mandates" in linear.asked
    assert made == len([a for a in linear.asked if a != "mandates"]) == 9
    assert lines[-1] == f"auto-start: shadow read made {made} Linear request(s)"


# --------------------------------------------------------------------------- #
# whose critic records count                                                   #
# --------------------------------------------------------------------------- #

def test_markers_another_user_posted_do_not_pass_condition_1(capsys):
    linear = Linear([Epic("DRE-101", thread=_passed(STRANGER))])
    (line,) = _epic_lines(_shadow(linear, capsys))
    assert " — condition 1 critics-passed: " in line


def test_the_same_markers_the_viewer_posted_pass_it(capsys):
    linear = Linear([Epic("DRE-101", thread=_passed(ME))])
    (line,) = _epic_lines(_shadow(linear, capsys))
    assert "critics-passed" not in line
    assert line.startswith("auto-start: DRE-101 would start — all five hold: ")


# --------------------------------------------------------------------------- #
# the two log tags                                                             #
# --------------------------------------------------------------------------- #

def test_proof_reach_declares_both_tags_against_their_constants():
    doc = json.loads((ROOT / "config" / "proof-reach.json").read_text(encoding="utf-8"))
    rows = {e["tag"]: e for e in doc["log_lines"]}
    for tag, path in (("auto-start:", "scripts/auto_start.py"),
                      ("admission:", "scripts/admission.py")):
        row = rows[tag]
        assert row["printed_by"] == path and row["constant"] == "TAG"
        assert "owner" in row["when"] and "DRE-9951" in row["when"]
        assert proof_reach._log_line_problems(ROOT, row) == []


def test_proof_reach_check_passes():
    done = subprocess.run([sys.executable, str(ROOT / "scripts" / "proof_reach.py"), "check"],
                          capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stdout + done.stderr
