"""The sweep's nine door-answerable reads read through the door (DRE-9308).

Nine read sites in `scripts/reconcile.py` read something the read door already
answers whole. Each now asks the door — through the sweep's own `_door_card`
or `_door_asked`, with the bound those already send — and falls back only
through `door_reads`' Linear copies, never a query of its own:

* `backlog_children` (board, or cards for a named set), `sweep_idle` (board),
  `report_intake_blockers` (board, and the blockers' titles in one cards read);
* `_blocker_card`, `_redispatch_epic_start`, `_release_card`,
  `card_parked_for_human` (cards);
* `merged_card_scope`, `advance_unblocked_epics` (dependents).

The two reads the sweep makes of Linear on purpose keep their own query under
a name of their own: `_live_queued_card`, the live re-check of one Queued card,
and `_unrouted_watchdog_cards`, the cards no repo can route. The sweep's four
other board reads of Linear go through `door_reads.linear_board`, and
`_fetch_active_cards` is left to `active_cards` alone.

The door and the issuer are `tests/bureau_read_fakes.py`, on 127.0.0.1. The
copies are recorders answering from the same cards, and Linear's own
transport records every request, so a read that reaches it is seen.
"""
from __future__ import annotations

import ast
import contextlib
import copy
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/portico")
os.environ.setdefault("REPO_SLUG", "portico")

import bureau_read  # noqa: E402
import check_linear_reads as clr  # noqa: E402
import door_reads  # noqa: E402
import linear_ops  # noqa: E402
import merge_sweep_gate  # noqa: E402
import plan_run  # noqa: E402
import reconcile  # noqa: E402
from bureau_read_fakes import FakeDoor, FakeIssuer, card, door_env  # noqa: E402

MINE = "repo:portico"

#: The nine rows DRE-9306 marked as moving under this card.
MOVED = (
    "reconcile.backlog_children", "reconcile.sweep_idle",
    "reconcile.report_intake_blockers", "reconcile._blocker_card",
    "reconcile._redispatch_epic_start", "reconcile._release_card",
    "reconcile.card_parked_for_human", "reconcile.merged_card_scope",
    "reconcile.advance_unblocked_epics",
)
KEPT = ("reconcile._live_queued_card", "reconcile._unrouted_watchdog_cards")
#: The two rows DRE-9306 left waiting, which DRE-9551 kept on Linear by name.
LAST_SORT_KEPT = ("reconcile._fetch_active_cards", "reconcile.complete_inverse_relations")
LAST_SORT_CARD = "DRE-9551"

WORLD = (
    # The merge path and the epic hook: DRE-10 blocks DRE-11 and DRE-12 in the
    # queue, and DRE-13 already In Progress.
    card("DRE-10", "Done", labels=(MINE,), parent="DRE-5", parent_lane="In Progress",
         children=True),
    card("DRE-11", "Queued", labels=(MINE,), blockers=(("DRE-10", "Done"),)),
    card("DRE-12", "Queued", labels=(MINE,), blockers=(("DRE-10", "Done"),)),
    card("DRE-13", "In Progress", labels=(MINE,), blockers=(("DRE-10", "Done"),)),
    # The card reads.
    card("DRE-7", "In Review", labels=(MINE,)),
    card("DRE-17", "In Review", labels=(MINE, reconcile.HOLD_LABEL)),
    card("DRE-27", "Green Light", labels=(MINE,)),
    card("DRE-8", "In Progress", labels=(MINE,), title="Proof: the thing works",
         parent="DRE-9", parent_lane="Done"),
    card("DRE-9", "Done", labels=(MINE,), children=True),
    card("DRE-40", "In Progress", labels=(MINE,), title="The epic to start",
         description="What the planner reads.", children=True),
    # The Intake blocker pair: DRE-50 waits in Intake and holds up DRE-51.
    card("DRE-50", "Intake", labels=("repo:agent-bureau",), title="Fix the login form"),
    card("DRE-51", "In Progress", labels=(MINE,), blockers=(("DRE-50", "Intake"),)),
)


class Transport:
    """Linear's own transport: every request recorded, every one answered with
    nothing, so a read that reaches it is seen and decides nothing."""

    def __init__(self):
        self.reads: list[tuple[str, dict]] = []

    def gql(self, query, variables=None, **_kw):
        self.reads.append((" ".join(query.split()), dict(variables or {})))
        return {"issues": {"nodes": [], "pageInfo": {"hasNextPage": False,
                                                     "endCursor": None}},
                "issue": None}


class Copies:
    """`door_reads`' three Linear copies, answered from the same cards and
    recorded, each node in the door's own shape."""

    def __init__(self, *cards):
        self.world = {c["identifier"]: c for c in cards}
        self.calls: list[tuple] = []

    def linear_cards(self, ids, *, comments=50, relations=False, lops=None):
        self.calls.append(("cards", tuple(ids), relations))
        return [self._node(self.world[i], relations) for i in ids if i in self.world]

    def linear_board(self, lanes, *, comments=50, relations=False, lops=None):
        self.calls.append(("board", tuple(lanes), relations))
        return [self._node(c, relations) for c in self.world.values()
                if c["state"]["name"] in lanes]

    def linear_dependents(self, identifier, *, lanes=None, lops=None):
        self.calls.append(("dependents", identifier, lanes))
        return [self._node(c, True) for c in self.world.values()
                if (lanes is None or c["state"]["name"] in lanes)
                and any(r["type"] == "blocks" and r["issue"]["identifier"] == identifier
                        for r in c["inverseRelations"]["nodes"])]

    @staticmethod
    def _node(c: dict, relations: bool) -> dict:
        node = copy.deepcopy(c)
        if not relations:
            node.pop("inverseRelations", None)
        return node

    def kinds(self) -> list[str]:
        return [call[0] for call in self.calls]


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("BUREAU_READ", "BUREAU_READ_URL", "BUREAU_READ_AUDIENCE",
                 "BUREAU_PIPELINE_REF", "ACTIONS_ID_TOKEN_REQUEST_URL",
                 "ACTIONS_ID_TOKEN_REQUEST_TOKEN", "GITHUB_REPOSITORY",
                 "GITHUB_EVENT_NAME", "MERGED_CARD", "BUREAU_READ_CARD_MAX_AGE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(bureau_read, "TOTAL_TIMEOUT", 2.0)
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
def linear(monkeypatch):
    stub = Transport()
    monkeypatch.setattr(linear_ops, "gql", stub.gql)
    return stub


@pytest.fixture
def copies(monkeypatch):
    fake = Copies(*WORLD)
    for name in ("linear_cards", "linear_board", "linear_dependents"):
        monkeypatch.setattr(door_reads, name, getattr(fake, name))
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


def _unknown(door: FakeDoor, *endpoints: str, reason: str = "lane-not-held") -> None:
    for endpoint in endpoints:
        door.routes[endpoint] = door.unknown(reason)


@pytest.fixture
def writes(monkeypatch):
    done: list[tuple] = []
    monkeypatch.setattr(linear_ops, "remove_label", lambda *a: done.append(("label",) + a))
    monkeypatch.setattr(linear_ops, "cmd_advance", lambda *a: done.append(("advance",) + a))
    monkeypatch.setattr(linear_ops, "cmd_comment",
                        lambda *a, **k: done.append(("comment",) + a))
    return done


@pytest.fixture
def returned(monkeypatch):
    moved: list[str] = []
    monkeypatch.setattr(reconcile, "card_state", lambda ident: "Queued")
    monkeypatch.setattr(reconcile, "epic_blockers_unmet",
                        lambda ident, release_at_build_done=True: False)
    monkeypatch.setattr(reconcile, "_return_epic_to_planning",
                        lambda dep, because: moved.append(dep))
    return moved


@pytest.fixture
def fired(monkeypatch):
    sent: list[dict] = []
    monkeypatch.setattr(plan_run, "fire", lambda c, repo, **kw: (sent.append(c), (True, ""))[1])
    return sent


@pytest.fixture
def intake_board(monkeypatch):
    """The pass's own board, already read: the Intake lane and the work lanes,
    each window in the pass cache as the board read leaves it."""
    for c in WORLD:
        linear_ops.remember_comments(c["identifier"], c["comments"])
    monkeypatch.setattr(reconcile, "active_cards", lambda lanes: [
        copy.deepcopy(c) for c in WORLD if c["state"]["name"] in lanes])


PR = {"headRefName": "agent/DRE-17-the-fix", "number": 3}


# ── each read, one runner per reader ───────────────────────────────────────
#
# `run(<copies>)` calls the reader and returns what its caller is given;
# `want` is what Linear's read gave it, and every answer below is held to it.


def _backlog_all():
    return sorted(c["identifier"] for c in reconcile.backlog_children())


def _backlog_named():
    return sorted(c["identifier"] for c in reconcile.backlog_children(["DRE-11", "DRE-13"]))


def _idle():
    return reconcile.sweep_idle()


def _intake(writes_seen):
    pairs = reconcile.report_intake_blockers()
    notices = [w[2] for w in writes_seen if w[0] == "comment"]
    return pairs, notices


def _blocker():
    got = reconcile._blocker_card("DRE-8")
    return {k: got.get(k) for k in ("identifier", "title", "state", "parent")}


def _scope(monkeypatch):
    monkeypatch.setenv("MERGED_CARD", "DRE-10")
    return reconcile.merged_card_scope()


# ── 1. the ledger and the scan ─────────────────────────────────────────────


def _rows() -> dict:
    data = json.loads((ROOT / clr.LEDGER).read_text(encoding="utf-8"))
    return {row["caller"]: row for row in data["reads"]}


def test_none_of_the_nine_sends_linear_a_read_and_their_rows_are_gone():
    sites = clr.scan(ROOT)
    rows = _rows()
    for caller in MOVED:
        assert caller not in sites, caller
        assert caller not in rows, caller


def test_the_two_kept_reads_send_their_own_and_the_two_last_sort_rows_are_kept():
    sites = clr.scan(ROOT)
    rows = _rows()
    for caller in KEPT:
        assert caller in sites, caller
        assert (rows[caller]["class"], rows[caller]["card"]) == ("kept", "DRE-9306"), caller
    for caller in LAST_SORT_KEPT:
        assert caller in sites, caller
        assert (rows[caller]["class"], rows[caller]["card"]) == ("kept", LAST_SORT_CARD), caller
        assert rows[caller]["reason"].startswith("Kept on Linear by name: "), caller


def _calls_in(func: str) -> set[str]:
    """Every name `func` in reconcile.py calls, `a.b` for an attribute."""
    tree = ast.parse((ROOT / "scripts" / "reconcile.py").read_text(encoding="utf-8"))
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == func)
    out = set()
    for node in ast.walk(fn):
        if isinstance(node, ast.Call):
            f = node.func
            if isinstance(f, ast.Name):
                out.add(f.id)
            elif isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name):
                out.add(f"{f.value.id}.{f.attr}")
    return out


def _callers_of(name: str) -> set[str]:
    tree = ast.parse((ROOT / "scripts" / "reconcile.py").read_text(encoding="utf-8"))
    return {fn.name for fn in tree.body if isinstance(fn, ast.FunctionDef)
            and any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                    and n.func.id == name for n in ast.walk(fn))}


# ── 2. mode on, the door answering: no Linear request ──────────────────────


def test_the_backlog_is_read_off_the_door_with_no_linear_request(monkeypatch, linear, copies):
    with door_at(monkeypatch, *WORLD):
        assert _backlog_all() == ["DRE-11", "DRE-12"]
        reconcile.reset_sweep_cards()
        assert _backlog_named() == ["DRE-11"]  # kept to the queue, as Linear's was
    assert linear.reads == [] and copies.calls == []


def test_the_idle_check_is_read_off_the_door_with_no_linear_request(monkeypatch, linear,
                                                                    copies):
    with door_at(monkeypatch, *WORLD):
        assert _idle() is None
    assert linear.reads == [] and copies.calls == []


def test_the_intake_blockers_are_read_off_the_door_with_no_linear_request(
        monkeypatch, linear, copies, writes, intake_board, capsys):
    with door_at(monkeypatch, *WORLD) as door:
        pairs, notices = _intake(writes)
    assert pairs == [("DRE-50", "DRE-51")]
    # The blocker's title came off one door cards read.
    assert len(notices) == 1 and "Fix the login form" in notices[0]
    assert linear.reads == [] and copies.calls == []
    board = door.asked("/board")
    assert len(board) == 1 and board[0]["query"]["relations"] == "1"
    assert set(board[0]["query"]["lanes"].split(",")) == set(
        reconcile.INTAKE_BLOCKED_LANES + reconcile.QUEUE_LANES)
    assert [r["query"]["ids"] for r in door.asked("/cards")] == ["DRE-50"]
    decisions = [line.split()[2] for line in capsys.readouterr().out.splitlines()
                 if line.startswith("read-door: read ")]
    assert decisions == ["decision=intake-blockers", "decision=intake-blocker-titles"]


@pytest.mark.parametrize("ident, parked", [("DRE-7", False), ("DRE-17", True),
                                           ("DRE-27", True)])
def test_the_card_reads_are_read_off_the_door_with_no_linear_request(
        monkeypatch, linear, copies, writes, fired, ident, parked):
    with door_at(monkeypatch, *WORLD):
        assert reconcile.card_parked_for_human(ident) is parked
        assert _blocker() == {"identifier": "DRE-8", "title": "Proof: the thing works",
                              "state": {"name": "In Progress"},
                              "parent": {"identifier": "DRE-9", "state": {"name": "Done"}}}
        reconcile._release_card(PR, "released")
        reconcile._redispatch_epic_start("DRE-40", 3600.0)
    assert linear.reads == [] and copies.calls == []
    assert [w[:2] for w in writes] == [("label", "DRE-17"), ("advance", "DRE-17"),
                                       ("comment", "DRE-17"), ("comment", "DRE-40")]
    assert [(c["identifier"], c["description"]) for c in fired] == [
        ("DRE-40", "What the planner reads.")]


def test_the_dependents_reads_are_read_off_the_door_with_no_linear_request(
        monkeypatch, linear, copies, returned):
    with door_at(monkeypatch, *WORLD):
        scope = _scope(monkeypatch)
        reconcile.advance_unblocked_epics("DRE-10")
    assert scope == reconcile.MergeScope("DRE-10", ["DRE-11", "DRE-12"], "DRE-5",
                                         "In Progress")
    assert returned == ["DRE-11", "DRE-12", "DRE-13"]
    assert linear.reads == [] and copies.calls == []


# ── 3. mode on, the door UNKNOWN: one copy read, one fallback line ─────────


def test_an_unknown_backlog_reads_the_board_copy_once(monkeypatch, linear, copies, capsys):
    with door_at(monkeypatch, *WORLD) as door:
        _unknown(door, "/board")
        assert _backlog_all() == ["DRE-11", "DRE-12"]
    assert copies.calls == [("board", reconcile.QUEUE_LANES, True)]
    assert linear.reads == []
    assert len(_fallbacks(capsys.readouterr().err)) == 1


def test_an_unknown_named_backlog_reads_its_cards_in_one_cards_copy(monkeypatch, linear,
                                                                    copies, capsys):
    with door_at(monkeypatch, *WORLD) as door:
        _unknown(door, "/cards")
        # DRE-13 is In Progress: kept to the queue, as the door's answer is.
        assert _backlog_named() == ["DRE-11"]
    assert copies.calls == [("cards", ("DRE-11", "DRE-13"), True)]
    assert "board" not in copies.kinds()
    assert linear.reads == []
    [line] = _fallbacks(capsys.readouterr().err)
    assert "read=cards" in line


def test_the_backlog_hands_every_window_to_the_pass_cache(monkeypatch, linear, copies):
    busy = card("DRE-60", "Queued", labels=(MINE,), comments=("first", "second"))
    copies.world["DRE-60"] = busy
    with door_at(monkeypatch, *WORLD) as door:
        _unknown(door, "/board")
        reconcile.backlog_children()
    assert linear_ops.comment_bodies("DRE-60") == ["first", "second"]
    assert linear.reads == []


@pytest.mark.parametrize("ours, idle", [(True, False), (False, True)])
def test_an_unknown_idle_check_reads_the_board_copy_once(monkeypatch, linear, copies,
                                                         capsys, ours, idle):
    if not ours:
        copies.world = {k: v for k, v in copies.world.items()
                        if reconcile.card_repo(v) != "portico"}
    with door_at(monkeypatch, *WORLD) as door:
        _unknown(door, "/board")
        answer = _idle()
    assert (answer is not None) is idle
    assert copies.calls == [("board", reconcile.IDLE_LANES, False)]
    assert linear.reads == []
    [line] = _fallbacks(capsys.readouterr().err)
    assert "read=board" in line


def test_an_unknown_intake_blocker_read_reads_the_board_copy_once(
        monkeypatch, linear, copies, writes, intake_board, capsys):
    with door_at(monkeypatch, *WORLD) as door:
        _unknown(door, "/board")
        pairs, notices = _intake(writes)
    assert pairs == [("DRE-50", "DRE-51")]
    assert "Fix the login form" in notices[0]  # the titles still came off the door
    assert copies.calls == [
        ("board", reconcile.INTAKE_BLOCKED_LANES + reconcile.QUEUE_LANES, True)]
    assert linear.reads == []
    [line] = _fallbacks(capsys.readouterr().err)
    assert "read=board" in line


def test_the_intake_board_copy_asks_one_comment_a_card(monkeypatch):
    """The copy of the Intake blocker board reads relations and labels and no
    comment, so it asks for one a card, not fifty for the whole team's."""
    asked = []

    def board(lanes, **kw):
        asked.append((tuple(lanes), kw))
        return []
    monkeypatch.setattr(door_reads, "linear_board", board)
    assert reconcile._intake_blocked_cards() == []
    assert asked == [(tuple(reconcile.INTAKE_BLOCKED_READ_LANES),
                      {"comments": 1, "relations": True, "lops": linear_ops})]


def test_unknown_intake_blocker_titles_read_the_cards_copy_once(
        monkeypatch, linear, copies, writes, intake_board, capsys):
    with door_at(monkeypatch, *WORLD) as door:
        _unknown(door, "/cards")
        pairs, notices = _intake(writes)
    assert pairs == [("DRE-50", "DRE-51")]
    assert "Fix the login form" in notices[0]
    assert copies.calls == [("cards", ("DRE-50",), False)]
    assert linear.reads == []
    [line] = _fallbacks(capsys.readouterr().err)
    assert "read=cards" in line


@pytest.mark.parametrize("ident, parked", [("DRE-7", False), ("DRE-17", True)])
def test_an_unknown_card_read_reads_the_cards_copy_once(monkeypatch, linear, copies, writes,
                                                        fired, capsys, ident, parked):
    with door_at(monkeypatch, *WORLD) as door:
        _unknown(door, "/cards")
        assert reconcile.card_parked_for_human(ident) is parked
        assert copies.calls == [("cards", (ident,), False)]
        assert _blocker()["parent"] == {"identifier": "DRE-9", "state": {"name": "Done"}}
        assert copies.calls[1:] == [("cards", ("DRE-8",), False)]
        reconcile._release_card(PR, "released")
        assert copies.calls[2:] == [("cards", ("DRE-17",), False)]
        reconcile._redispatch_epic_start("DRE-40", 3600.0)
        assert copies.calls[3:] == [("cards", ("DRE-40",), False)]
    assert linear.reads == []
    assert [w[:2] for w in writes] == [("label", "DRE-17"), ("advance", "DRE-17"),
                                       ("comment", "DRE-17"), ("comment", "DRE-40")]
    assert [c["description"] for c in fired] == ["What the planner reads."]
    lines = _fallbacks(capsys.readouterr().err)
    assert len(lines) == 4 and all("read=cards" in line for line in lines)


def test_an_unknown_card_read_the_copy_cannot_answer_fails_as_today(monkeypatch, linear,
                                                                   capsys):
    def down(*_a, **_k):
        raise linear_ops.LinearError("Linear is down")
    monkeypatch.setattr(door_reads, "linear_cards", down)
    with door_at(monkeypatch, *WORLD) as door:
        _unknown(door, "/cards")
        assert reconcile.card_parked_for_human("DRE-7") is True  # fail safe: parked
        assert reconcile._blocker_card("DRE-8") is None
        assert "Linear is down" in reconcile._blocker_card_gaps["DRE-8"]


def test_an_unknown_epic_dependents_read_reads_the_dependents_copy_once(
        monkeypatch, linear, copies, returned, capsys):
    with door_at(monkeypatch, *WORLD) as door:
        _unknown(door, "dependents")
        reconcile.advance_unblocked_epics("DRE-10")
    assert copies.calls == [("dependents", "DRE-10", None)]
    assert returned == ["DRE-11", "DRE-12", "DRE-13"]
    assert linear.reads == []
    [line] = _fallbacks(capsys.readouterr().err)
    assert "read=dependents" in line


def test_an_unknown_merge_scope_reads_the_card_and_every_dependent_from_the_copies(
        monkeypatch, linear, copies, capsys):
    with door_at(monkeypatch, *WORLD) as door:
        _unknown(door, "/cards")
        scope = _scope(monkeypatch)
    assert copies.calls == [("cards", ("DRE-10",), False), ("dependents", "DRE-10", None)]
    # Its parent off the copy's `parent`, and every card it blocks, in any lane.
    assert scope == reconcile.MergeScope("DRE-10", ["DRE-11", "DRE-12", "DRE-13"], "DRE-5",
                                         "In Progress")
    assert linear.reads == []
    [line] = _fallbacks(capsys.readouterr().err)
    assert "read=cards" in line


def test_a_merged_card_the_copy_does_not_return_runs_the_whole_pass(monkeypatch, linear,
                                                                   copies):
    monkeypatch.setenv("MERGED_CARD", "DRE-999")
    with door_at(monkeypatch, *WORLD, mode="off"):
        assert reconcile.merged_card_scope() is None
    assert copies.calls == [("cards", ("DRE-999",), False)]


def test_a_merge_scope_whose_dependents_cannot_be_read_runs_the_whole_pass(monkeypatch,
                                                                          linear, copies):
    def unprovable(*_a, **_k):
        raise linear_ops.LinearError("its relations claim another page")
    monkeypatch.setattr(door_reads, "linear_dependents", unprovable)
    monkeypatch.setenv("MERGED_CARD", "DRE-10")
    with door_at(monkeypatch, *WORLD, mode="off"):
        assert reconcile.merged_card_scope() is None


def test_the_merge_scope_rebuild_is_the_merge_querys_shape_and_its_shadow_compares(
        monkeypatch, linear, copies):
    compared: list[tuple] = []
    monkeypatch.setattr(merge_sweep_gate, "shadow_compare",
                        lambda merged, door, lin: compared.append((door, lin)))
    with door_at(monkeypatch, *WORLD, mode="shadow"):
        scope = _scope(monkeypatch)
    assert scope.dependents == ["DRE-11", "DRE-12", "DRE-13"]
    [(door, lin)] = compared
    assert lin["relations"]["pageInfo"]["hasNextPage"] is False
    assert [d["identifier"] for d in merge_sweep_gate.dependents(lin)] == [
        "DRE-11", "DRE-12", "DRE-13"]
    assert lin["parent"]["identifier"] == "DRE-5"
    assert set(lin) == set(door)


# ── 4. linear-hold: the phase is skipped, Linear is not asked ──────────────


@pytest.mark.parametrize("endpoint, read", [
    ("/board", lambda mp, w: _backlog_all()),
    ("/cards", lambda mp, w: _backlog_named()),
    ("/board", lambda mp, w: _idle()),
    ("/board", lambda mp, w: _intake(w)),
    ("/cards", lambda mp, w: _intake(w)),
    ("/cards", lambda mp, w: _scope(mp)),
], ids=["backlog", "backlog-named", "idle", "intake-board", "intake-titles", "merge-scope"])
def test_a_held_read_skips_its_phase_with_no_linear_request(monkeypatch, linear, copies,
                                                            writes, intake_board, endpoint,
                                                            read):
    with door_at(monkeypatch, *WORLD) as door:
        _unknown(door, endpoint, reason="linear-hold")
        with pytest.raises(reconcile.BoardHeld, match="linear-hold"):
            read(monkeypatch, writes)
    assert copies.calls == [] and linear.reads == []
    assert [w for w in writes if w[0] == "comment"] == []


def test_a_held_card_read_reads_the_copy_as_card_via_door_does(monkeypatch, linear, copies,
                                                               returned):
    with door_at(monkeypatch, *WORLD) as door:
        _unknown(door, "/cards", "dependents", reason="linear-hold")
        assert reconcile.card_parked_for_human("DRE-7") is False
        reconcile.advance_unblocked_epics("DRE-10")
    assert copies.calls == [("cards", ("DRE-7",), False), ("dependents", "DRE-10", None)]
    assert linear.reads == []


# ── 5. mode off: the copy, and no fallback line ────────────────────────────


def test_off_reads_each_through_its_copy_and_prints_no_fallback_line(
        monkeypatch, linear, copies, writes, fired, returned, intake_board, capsys):
    with door_at(monkeypatch, *WORLD, mode="off") as door:
        _backlog_all()
        _backlog_named()
        _idle()
        _intake(writes)
        reconcile.card_parked_for_human("DRE-7")
        reconcile._blocker_card("DRE-8")
        reconcile._release_card(PR, "released")
        reconcile._redispatch_epic_start("DRE-40", 3600.0)
        _scope(monkeypatch)
        reconcile.advance_unblocked_epics("DRE-10")
    assert door.requests == []
    assert linear.reads == []
    assert copies.calls == [
        ("board", reconcile.QUEUE_LANES, True),
        ("cards", ("DRE-11", "DRE-13"), True),
        ("board", reconcile.IDLE_LANES, False),
        ("board", reconcile.INTAKE_BLOCKED_LANES + reconcile.QUEUE_LANES, True),
        ("cards", ("DRE-50",), False),
        ("cards", ("DRE-7",), False),
        ("cards", ("DRE-8",), False),
        ("cards", ("DRE-17",), False),
        ("cards", ("DRE-40",), False),
        ("cards", ("DRE-10",), False),
        ("dependents", "DRE-10", None),
        ("dependents", "DRE-10", None),
    ]
    assert _fallbacks(capsys.readouterr().err) == []


# ── 6. the live re-check keeps a read of its own ───────────────────────────


#: What `backlog_children`'s read of one card selected at `d8ae3bc`.
LIVE_QUERY_SHAPE = {
    "id": None, "identifier": None, "title": None, "description": None,
    "createdAt": None, "priority": None,
    "parent": {"identifier": None, "state": {"name": None}},
    "children": {"nodes": {"id": None}},
    "labels": {"nodes": {"name": None}},
    "comments": bureau_read.CARD_FIELDS["comments"],
    **bureau_read.RELATION_FIELDS,
}


class Counting:
    """Linear answering the one Queued card, every request counted."""

    def __init__(self, node: dict):
        self.node = node
        self.reads: list[tuple[str, dict]] = []

    def gql(self, query, variables=None, **_kw):
        self.reads.append((query, dict(variables or {})))
        if "inverseRelations(first: 100" in query:
            return {"issue": {"inverseRelations": {
                "pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": []}}}
        return {"issues": {"nodes": [copy.deepcopy(self.node)],
                           "pageInfo": {"hasNextPage": False, "endCursor": None}}}


def test_the_live_queued_card_sends_its_own_read_never_through_door_reads():
    calls = _calls_in("_live_queued_card")
    assert "linear_ops.gql_paged" in calls or "linear_ops.gql" in calls
    assert not {c for c in calls if c.startswith("door_reads.")}
    assert "complete_inverse_relations" in calls
    assert "linear_ops.remember_comments" in calls


def test_the_three_live_rechecks_call_the_live_card_and_no_door_read():
    assert _callers_of("_live_queued_card") == {
        "live_promotion_refusal", "fresh_undeclared_claims", "promote_ready"}
    assert _callers_of("_fetch_backlog_linear") <= {"_door_backlog_children", "backlog_children"}
    for func in ("live_promotion_refusal", "fresh_undeclared_claims"):
        assert not {c for c in _calls_in(func) if c.startswith("door_reads.")}, func


@pytest.mark.parametrize("relations_full, requests", [(False, 1), (True, 2)])
def test_each_live_recheck_makes_one_linear_request_with_the_door_on(
        monkeypatch, copies, relations_full, requests):
    live = card("DRE-11", "Queued", labels=(MINE,), relations_partial=relations_full)
    if relations_full:
        live["inverseRelations"]["pageInfo"]["endCursor"] = "r20"
    counting = Counting(live)
    monkeypatch.setattr(linear_ops, "gql", counting.gql)
    with door_at(monkeypatch, *WORLD):
        board = copy.deepcopy(live)
        reconcile.live_promotion_refusal(board, reconcile.card_comment_bodies(board))
        assert len(counting.reads) == requests
        reconcile.fresh_undeclared_claims(copy.deepcopy(live))
        assert len(counting.reads) == 2 * requests
        found = reconcile._live_queued_card("DRE-11")
        assert len(counting.reads) == 3 * requests
    assert [c["identifier"] for c in found] == ["DRE-11"]
    assert copies.calls == []


def test_the_live_queued_cards_query_is_the_one_card_read_it_always_was(monkeypatch):
    counting = Counting(card("DRE-11", "Queued"))
    monkeypatch.setattr(linear_ops, "gql", counting.gql)
    reconcile._live_queued_card("DRE-11")
    [(query, variables)] = counting.reads
    assert variables["numbers"] == [11]
    assert reconcile.QUEUE_STATE_FILTER in query
    from test_read_door_shape_parity import _node_selection
    assert _node_selection(query) == LIVE_QUERY_SHAPE


# ── 7. the stranded watchdog keeps a read of its own ───────────────────────


def _watchdog_world(monkeypatch):
    stray = [
        card("DRE-70", "In Progress"),                                    # no label
        card("DRE-71", "In Progress", labels=("repo:no-such-repo",)),     # off the map
        card("DRE-72", "Hand-work", labels=("repo:agent-bureau",)),       # routable
        card("DRE-73", "In Progress", labels=(MINE,)),                    # ours, served
    ]
    counting = Transport()

    def gql(query, variables=None, **_kw):
        counting.gql(query, variables)
        return {"issues": {"nodes": copy.deepcopy(stray),
                           "pageInfo": {"hasNextPage": False, "endCursor": None}}}
    monkeypatch.setattr(linear_ops, "gql", gql)
    return stray, counting


def test_the_unrouted_watchdog_cards_are_only_the_ones_no_repo_can_route(monkeypatch):
    _stray, counting = _watchdog_world(monkeypatch)
    got = reconcile._unrouted_watchdog_cards()
    assert [c["identifier"] for c in got] == ["DRE-70", "DRE-71"]
    [(_query, variables)] = counting.reads
    assert variables["states"] == list(reconcile.WATCHDOG_LANES)
    assert not {c for c in _calls_in("_unrouted_watchdog_cards")
                if c.startswith("door_reads.")}


def test_the_watchdog_adds_the_unrouted_cards_only_when_the_door_served(monkeypatch, copies):
    _stray, counting = _watchdog_world(monkeypatch)
    with door_at(monkeypatch, card("DRE-73", "In Progress", labels=(MINE,)),
                 card("DRE-74", "Hand-work", labels=(MINE,))):
        got = [c["identifier"] for c in reconcile._watchdog_cards()]
    assert sorted(got) == ["DRE-70", "DRE-71", "DRE-73", "DRE-74"]
    assert len(counting.reads) == 1
    assert copies.calls == []


@pytest.mark.parametrize("mode", ["off", "shadow"])
def test_the_watchdog_off_the_door_reads_no_unrouted_cards(monkeypatch, copies, mode):
    _stray, counting = _watchdog_world(monkeypatch)
    with door_at(monkeypatch, *WORLD, mode=mode):
        reconcile._watchdog_cards()
    assert counting.reads == []
    assert copies.calls == [("board", reconcile.BOARD_READ_LANES, False)]


def test_a_watchdog_whose_door_fell_back_reads_no_unrouted_cards(monkeypatch, copies):
    _stray, counting = _watchdog_world(monkeypatch)
    with door_at(monkeypatch, *WORLD) as door:
        _unknown(door, "/board")
        reconcile._watchdog_cards()
    assert counting.reads == []
    assert copies.calls == [("board", reconcile.BOARD_READ_LANES, False)]


# ── 8. the board reads go through the copy; `_fetch_active_cards` is left one caller ──


def test_fetch_active_cards_is_called_only_from_active_cards():
    assert _callers_of("_fetch_active_cards") == {"active_cards"}


@pytest.mark.parametrize("mode", ["off", "shadow"])
def test_the_off_and_shadow_board_read_is_the_copy(monkeypatch, linear, copies, mode):
    with door_at(monkeypatch, *WORLD, mode=mode):
        cards = reconcile.active_cards(reconcile.SWEEP_STATES)
    assert copies.calls == [("board", reconcile.BOARD_READ_LANES, False)]
    assert {c["state"]["name"] for c in cards} <= set(reconcile.SWEEP_STATES)
    assert linear.reads == []


def test_the_work_lane_fallback_is_the_copy_and_keeps_each_window(monkeypatch, linear,
                                                                  copies):
    copies.world["DRE-61"] = card("DRE-61", "In Review", labels=(MINE,),
                                  comments=("one", "two"))
    with door_at(monkeypatch, *WORLD) as door:
        _unknown(door, "/board")
        reconcile._door_work_cards()
    assert copies.calls == [("board", reconcile.BOARD_READ_LANES, False)]
    assert linear_ops.comment_bodies("DRE-61") == ["one", "two"]
    assert linear.reads == []


def test_the_intake_and_planning_fallback_is_the_copy(monkeypatch, linear, copies):
    with door_at(monkeypatch, *WORLD) as door:
        door.decline_fleet()
        reconcile._fleet_or_linear(reconcile.DOOR_LINEAR_LANES, "Intake/Planning")
    assert copies.calls == [("board", reconcile.DOOR_LINEAR_LANES, False)]
    assert linear.reads == []


def test_the_retiring_lane_fallback_is_the_copy(monkeypatch, linear, copies):
    with door_at(monkeypatch, *WORLD) as door:
        _unknown(door, "/board")
        reconcile._door_retiring_cards()
    assert copies.calls == [("board", reconcile.RETIRING_LANES, False)]
    assert linear.reads == []


@pytest.mark.parametrize("mode, lanes", [("off", ("Green Light",)), ("on", ("Green Light",)),
                                         ("on", ("Triage",))])
def test_a_lane_outside_the_door_groups_is_still_fetch_active_cards(monkeypatch, linear,
                                                                    copies, mode, lanes):
    with door_at(monkeypatch, *WORLD, mode=mode):
        reconcile.active_cards(lanes)
    assert copies.calls == []
    assert [tuple(v["states"]) for _, v in linear.reads] == [lanes]


# ── 9. advance_unblocked_epics reads the cards the Done epic blocks ────────


class Forward:
    """Linear's live shape of a forward relation: the Done epic itself under
    `issue`, the card it blocks under `relatedIssue`."""

    def __init__(self):
        self.reads: list[str] = []

    def gql(self, query, variables=None, **_kw):
        self.reads.append(query)
        if "relations(first:" in query and "inverseRelations" not in query:
            return {"issue": {"relations": {
                "pageInfo": {"hasNextPage": False, "endCursor": None},
                "nodes": [{"type": "blocks", "issue": {"identifier": "DRE-10"},
                           "relatedIssue": {"identifier": "DRE-11"}}]}}}
        return {"issues": {"nodes": [card("DRE-11", "Queued",
                                          blockers=(("DRE-10", "Done"),))]}}


@pytest.mark.parametrize("mode", ["off", "on"])
def test_the_epic_hook_returns_the_dependent_the_done_epic_blocks(monkeypatch, mode):
    forward = Forward()
    monkeypatch.setattr(linear_ops, "gql", forward.gql)
    moved: list[str] = []
    lanes = {"DRE-10": "Done", "DRE-11": "Queued"}
    monkeypatch.setattr(reconcile, "card_state", lambda ident: lanes[ident])
    monkeypatch.setattr(reconcile, "epic_blockers_unmet",
                        lambda ident, release_at_build_done=True: False)
    monkeypatch.setattr(reconcile, "_return_epic_to_planning",
                        lambda dep, because: moved.append(dep))
    with door_at(monkeypatch, *WORLD, mode=mode) as door:
        _unknown(door, "dependents")
        reconcile.advance_unblocked_epics("DRE-10")
    assert moved == ["DRE-11"]
