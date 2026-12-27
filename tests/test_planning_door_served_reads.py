"""The planning, build and review steps' eight card reads read through the door (DRE-9311).

Eight read sites that run in Agent Plan, Agent Task, QA Review, Verify, the
Merge Gate and the Reconcile sweep read something the door's `/cards` answers
whole:

* `planning_classify.roll_up_parent`, `planning_route._read_epic_wait`,
  `planning_route._read_returned_child` and `dedupe_dispatch._one_off_card`
  already ask the door first (`linear_ops.card_via_door`); each one's own
  Linear query is now `door_reads.linear_cards`;
* `agent_task_snapshot._from_linear` and `card_snapshot._from_linear` are the
  Linear halves of a `take` that asks the door first; each now reads
  `door_reads.linear_cards`, and the build snapshot takes the lane's id and
  type from `door_reads.workflow_states` and its viewer from
  `linear_ops.viewer_id` (DRE-9172);
* `review_rerun._cmd_dispatch` and `validate_card._fetch_card` never asked
  the door; each now reads through `door_reads.cards`.

The door and the issuer are `tests/bureau_read_fakes.py`, on 127.0.0.1. The
copies are a recorder answering from the same cards, and Linear's own
transport records every request, so a read that reaches it is seen.
"""
from __future__ import annotations

import contextlib
import copy
import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")

import agent_task_snapshot  # noqa: E402
import bureau_read  # noqa: E402
import card_snapshot  # noqa: E402
import check_linear_reads as clr  # noqa: E402
import dedupe_dispatch  # noqa: E402
import door_reads  # noqa: E402
import linear_ops  # noqa: E402
import plan_run  # noqa: E402
import planning_classify  # noqa: E402
import planning_route  # noqa: E402
import planning_shape  # noqa: E402
import review_rerun  # noqa: E402
import validate_card  # noqa: E402
from bureau_read_fakes import FakeDoor, FakeIssuer, card, door_env  # noqa: E402

MODEL = "claude-fable-5-1"
MINE = "repo:portico"
ME = "pipeline-key"
STATES = [{"id": "s1", "name": "Todo", "type": "unstarted"}]
#: The step's own `BUREAU_READ_CARD_MAX_AGE`, as plan.yml and agent-task.yml set it.
STEP_MAX_AGE = 60

#: The eight rows DRE-9306 marked as moving under this card.
MOVED = ("planning_classify.roll_up_parent", "planning_route._read_epic_wait",
         "planning_route._read_returned_child", "review_rerun._cmd_dispatch",
         "dedupe_dispatch._one_off_card", "agent_task_snapshot._from_linear",
         "card_snapshot._from_linear", "validate_card._fetch_card")


def _stamp(shape: str, why: str = "the classifier's read") -> str:
    return planning_shape.shape_comment(shape, why, by=planning_shape.BY_PLANNER, model=MODEL)


def _receipt() -> str:
    import planner_score

    return (f"{planner_score.HANDBACK_RECEIPT_PREFIX} this card was dispatched as "
            "one piece of work and is an epic's worth.\n\n"
            "1. the first piece — a.py — does not depend on piece 2\n\n"
            "Run: https://github.com/o/r/actions/runs/1")


#: A returned child's own thread: a one-off, handed back, read afresh as an epic.
RETURNED = [_stamp("one-off"), _receipt(), _stamp("epic", "the split, read after the hand-back")]

ONE_OFF = "DRE-8"
ROLL_UP_CHILD, ROLL_UP = "DRE-111", "DRE-110"
CHILD, PARENT = "DRE-101", "DRE-100"
EPIC = "DRE-200"

WORLD = (
    card(ONE_OFF, "Todo", labels=(MINE, "agent:engineer"), title="Build the thing",
         description="the card's body", comments=(_stamp("one-off"), "promoted", "ran")),
    card(ROLL_UP_CHILD, "Planning", parent=ROLL_UP, comments=("filed",)),
    card(ROLL_UP, "In Progress", title="[EPIC] bureau-pipeline: the roll-up", children=True,
         comments=(_stamp("roll-up"),)),
    card(CHILD, "Planning", parent=PARENT, comments=RETURNED),
    card(PARENT, "In Progress", title="[EPIC] bureau-pipeline: the work", children=True,
         comments=(_stamp("epic"),)),
    card(EPIC, "Planning", title="[EPIC] bureau-pipeline: next",
         blockers=(("DRE-201", "Done"), ("DRE-202", "Green Light"))),
)
BY_ID = {c["identifier"]: c for c in WORLD}


def _bodies(identifier, whole_thread=False):
    """`linear_ops.comment_bodies`, oldest first, off the same cards."""
    nodes = (BY_ID[identifier]["comments"] or {}).get("nodes") or []
    return [n["body"] for n in reversed(nodes)]


class Transport:
    """Linear's own transport: every request recorded, and answered as Linear
    answers the copy's card read, the viewer and the workflow states."""

    def __init__(self, *cards):
        self.world = {c["identifier"]: copy.deepcopy(c) for c in cards}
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
            if "inverseRelations" not in text:
                for node in nodes:
                    node.pop("inverseRelations", None)
            return {"issues": {"nodes": nodes}}
        if text == "query { viewer { id } }":
            return {"viewer": {"id": ME}}
        raise AssertionError(f"an unstubbed Linear read: {text[:120]!r}")

    def queries(self) -> list[str]:
        return [q for q, _v in self.reads]


class Copies:
    """`door_reads.linear_cards` and `linear_workflow_states`, answered from
    the same cards and recorded."""

    def __init__(self, *cards):
        self.world = {c["identifier"]: c for c in cards}
        self.calls: list[tuple] = []

    def linear_cards(self, ids, *, comments=50, relations=False, lops=None):
        self.calls.append(("cards", tuple(ids), comments, relations))
        out = []
        for i in ids:
            if i in self.world:
                node = copy.deepcopy(self.world[i])
                if not relations:
                    node.pop("inverseRelations", None)
                out.append(node)
        return out

    def linear_workflow_states(self, *, team_id=None, team_key="DRE", lops=None):
        self.calls.append(("workflow-states",))
        return copy.deepcopy(STATES)


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("BUREAU_READ", "BUREAU_READ_URL", "BUREAU_READ_AUDIENCE",
                 "BUREAU_PIPELINE_REF", "ACTIONS_ID_TOKEN_REQUEST_URL",
                 "ACTIONS_ID_TOKEN_REQUEST_TOKEN", "GITHUB_REPOSITORY",
                 "GITHUB_EVENT_NAME", "GITHUB_HEAD_REF", "BUREAU_READ_CARD_MAX_AGE",
                 "BUREAU_READ_CARD_SEEN_AFTER", "BUREAU_READ_LINES_FILE", "RUNNER_TEMP",
                 "BUREAU_CARD_SNAPSHOT", "GITHUB_RUN_ID"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    monkeypatch.setattr(bureau_read, "TOTAL_TIMEOUT", 2.0)
    monkeypatch.setitem(linear_ops._budget, "own_writes", [])
    monkeypatch.setitem(linear_ops._budget, "viewers", {})
    monkeypatch.setattr(linear_ops, "comment_bodies", _bodies)
    monkeypatch.setattr(linear_ops, "lane_history", lambda _ident, **_kw: [])
    # The dispatch was made before the door's `as_of`, so the door has seen it.
    monkeypatch.setattr(dedupe_dispatch, "_dispatched_at",
                        lambda: datetime(2026, 10, 2, 18, 0, tzinfo=UTC))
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
    """The door's card read answers UNKNOWN; its workflow states still answer."""
    door.routes["/cards"] = door.unknown(reason)


# ── each read, one runner per reader ───────────────────────────────────────
#
# Each runner calls the reader as its caller does and returns what that
# caller is given; `WANT` is what Linear's own read gave it.


def _classify():
    return planning_classify.roll_up_parent(linear_ops, ROLL_UP_CHILD)


def _epic_wait_with(monkeypatch):
    seen: list[dict] = []
    monkeypatch.setattr(planning_route, "epic_wait",
                        lambda card, history, **_kw: seen.append(card) or "decided")

    def run():
        assert planning_route._read_epic_wait(linear_ops, EPIC) == "decided"
        got = seen[-1]
        rels = got["inverseRelations"] or {}
        return {"identifier": got["identifier"], "has_children": got["has_children"],
                "more": (rels.get("pageInfo") or {}).get("hasNextPage"),
                "blockers": sorted((r["issue"]["identifier"], r["issue"]["state"]["name"])
                                   for r in rels.get("nodes") or [])}
    return run


def _returned_child():
    return planning_route._read_returned_child(linear_ops, CHILD, RETURNED)


def _fired_with(monkeypatch):
    fired: list[dict] = []

    def fire(card, repo, **_kw):
        fired.append(plan_run.payload(card))
        return True, ""

    monkeypatch.setattr(plan_run, "fire", fire)
    return fired


def _payload(got: dict) -> dict:
    return {k: got[k] for k in ("card_id", "identifier", "title", "description", "labels")}


def _rerun_with(monkeypatch):
    fired = _fired_with(monkeypatch)

    def run():
        args = SimpleNamespace(epic=ONE_OFF, repo="dreadnought-foundry/portico",
                               route="activate", trigger_state=None, reason="review")
        assert review_rerun._cmd_dispatch(args) == 0
        return _payload(fired[-1])
    return run


def _one_off():
    got = dedupe_dispatch._one_off_card(ONE_OFF)
    assert got is not None
    return {k: got[k] for k in ("id", "identifier", "title", "description", "labels")}


def _build_with(tmp_path):
    def run():
        snap = agent_task_snapshot.take(ONE_OFF, str(tmp_path / "snap.json"))
        issue = snap["issue"]
        return {"identifier": snap["identifier"], "title": issue["title"],
                "description": issue["description"], "lane": issue["state"]["name"],
                "labels": [n["name"] for n in issue["labels"]["nodes"]],
                "comments": [c["body"] for c in snap["comments"]]}
    return run


def _review():
    snap = card_snapshot.take(ONE_OFF)
    return {k: v for k, v in snap.items() if k != "source"}


def _gate():
    return validate_card._fetch_card(linear_ops, ONE_OFF)


ONE_OFF_THREAD = [_stamp("one-off"), "promoted", "ran"]
WANT = {
    "classify": ROLL_UP,
    "epic-wait": {"identifier": EPIC, "has_children": False, "more": False,
                  "blockers": [("DRE-201", "Done"), ("DRE-202", "Green Light")]},
    "returned-child": planning_route.returned_child(
        RETURNED, {"identifier": PARENT, "title": "[EPIC] bureau-pipeline: the work",
                   "has_children": True, "shape": "epic"}, has_children=False),
    "rerun": {"card_id": f"uuid-{ONE_OFF}", "identifier": ONE_OFF, "title": "Build the thing",
              "description": "the card's body", "labels": [MINE, "agent:engineer"]},
    "one-off": {"id": f"uuid-{ONE_OFF}", "identifier": ONE_OFF, "title": "Build the thing",
                "description": "the card's body",
                "labels": {"nodes": [{"name": MINE}, {"name": "agent:engineer"}]}},
    "build": {"identifier": ONE_OFF, "title": "Build the thing", "description": "the card's body",
              "lane": "Todo", "labels": [MINE, "agent:engineer"], "comments": ONE_OFF_THREAD},
    "review": {"identifier": ONE_OFF, "title": "Build the thing", "description": "the card's body",
               "labels": [MINE, "agent:engineer"], "comments": ONE_OFF_THREAD},
    "gate": {"title": "Build the thing", "description": "the card's body",
             "labels": [MINE, "agent:engineer"], "has_children": False},
}
READERS = tuple(WANT)
#: The card each reader asks the door for, in the order it asks.
ASKS = {"classify": [ROLL_UP_CHILD], "epic-wait": [EPIC],
        "returned-child": [CHILD, PARENT], "rerun": [ONE_OFF], "one-off": [ONE_OFF],
        "build": [ONE_OFF], "review": [ONE_OFF], "gate": [ONE_OFF]}
#: The max-age each reader sends the door: the step's own for the four
#: `card_via_door` readers and the gate, else the one its card names.
MAX_AGE = {"classify": STEP_MAX_AGE, "epic-wait": STEP_MAX_AGE,
           "returned-child": STEP_MAX_AGE, "rerun": bureau_read.DISPATCH_CARDS_MAX_AGE,
           "one-off": STEP_MAX_AGE, "build": bureau_read.DISPATCH_CARDS_MAX_AGE,
           "review": bureau_read.REVIEW_CARD_MAX_AGE, "gate": STEP_MAX_AGE}
#: The comments each reader asks the door for.
DOOR_COMMENTS = {"classify": "1", "epic-wait": "1", "returned-child": "1", "rerun": "50",
                 "one-off": "all", "build": "all", "review": "all", "gate": "1"}
#: The copy each reader reads when the door does not answer: its cards, the
#: comments and whether relations — what it read from Linear before.
COPY = {
    "classify": [("cards", (ROLL_UP_CHILD,), 1, False)],
    "epic-wait": [("cards", (EPIC,), 1, True)],
    "returned-child": [("cards", (CHILD,), 1, False), ("cards", (PARENT,), 1, False)],
    "rerun": [("cards", (ONE_OFF,), 50, False)],
    "one-off": [("cards", (ONE_OFF,), "all", False)],
    "build": [("cards", (ONE_OFF,), linear_ops.COMMENT_WINDOW, False)],
    "review": [("cards", (ONE_OFF,), card_snapshot.COMMENT_WINDOW, False)],
    "gate": [("cards", (ONE_OFF,), 1, False)],
}
#: The reads a reader still sends Linear itself beside its copy: the build
#: snapshot's viewer stays on Linear (DRE-9172).
OWN = {"build": ["query { viewer { id } }"]}


@pytest.fixture
def runner(monkeypatch, tmp_path):
    """`runner(name)` — the reader's runner, the step's card max-age set."""
    monkeypatch.setenv("BUREAU_READ_CARD_MAX_AGE", str(STEP_MAX_AGE))

    def get(name):
        return {"classify": _classify, "epic-wait": _epic_wait_with(monkeypatch),
                "returned-child": _returned_child, "rerun": _rerun_with(monkeypatch),
                "one-off": _one_off, "build": _build_with(tmp_path), "review": _review,
                "gate": _gate}[name]
    return get


# ── 1. the ledger and the scan ─────────────────────────────────────────────


def _rows() -> dict:
    data = json.loads((ROOT / clr.LEDGER).read_text(encoding="utf-8"))
    return {row["caller"]: row for row in data["reads"]}


def test_none_of_the_eight_sends_linear_a_read_and_their_rows_are_gone():
    sites = clr.scan(ROOT)
    rows = _rows()
    for caller in MOVED:
        assert caller not in sites, caller
        assert caller not in rows, caller
    assert not [c for c, row in rows.items() if "under DRE-9311" in row["reason"]]


def test_the_check_holds_the_scan_to_the_ledger():
    done = subprocess.run([sys.executable, str(ROOT / "scripts" / "check_linear_reads.py"),
                           "--root", str(ROOT)], capture_output=True, text=True, cwd=ROOT)
    assert done.returncode == 0, done.stdout + done.stderr


def test_the_moved_readers_own_linear_queries_are_gone():
    assert not hasattr(planning_classify, "PARENT_QUERY")
    assert not hasattr(planning_route, "_FAMILY_QUERY")
    assert not hasattr(planning_route, "_WAIT_QUERY")
    assert not hasattr(dedupe_dispatch, "_HAND_BACK_QUERY")
    assert not hasattr(agent_task_snapshot, "QUERY")
    assert not hasattr(card_snapshot, "_linear_query")


# ── 2. mode on, the door answering: no Linear request ──────────────────────


@pytest.mark.parametrize("name", READERS)
def test_each_read_is_read_off_the_door_with_no_linear_request(monkeypatch, linear, copies,
                                                               runner, name, capsys):
    with door_at(monkeypatch, *WORLD) as door:
        assert runner(name)() == WANT[name]
    assert linear.reads == [] and copies.calls == []
    asked = door.asked("/cards")
    assert [a["query"]["ids"] for a in asked] == ASKS[name]
    for a in asked:
        assert a["headers"]["x-bureau-max-age"] == str(MAX_AGE[name])
        assert a["query"]["comments"] == DOOR_COMMENTS[name]
    assert _fallbacks(capsys.readouterr().err) == []


def test_the_sweeps_rerun_asks_the_door_at_a_dispatchs_max_age(monkeypatch, linear, copies,
                                                               capsys):
    """Reconcile's `Sweep` step names no `BUREAU_READ_CARD_MAX_AGE`."""
    fired = _fired_with(monkeypatch)
    args = SimpleNamespace(epic=ONE_OFF, repo="dreadnought-foundry/portico",
                           route="activate", trigger_state=None, reason="review")
    with door_at(monkeypatch, *WORLD) as door:
        assert "BUREAU_READ_CARD_MAX_AGE" not in os.environ
        assert review_rerun._cmd_dispatch(args) == 0
    assert _payload(fired[-1]) == WANT["rerun"]
    assert linear.reads == [] and copies.calls == []
    [asked] = door.asked("/cards")
    assert asked["headers"]["x-bureau-max-age"] == str(bureau_read.DISPATCH_CARDS_MAX_AGE)
    assert _fallbacks(capsys.readouterr().err) == []


# ── 3. mode on, the door UNKNOWN: one copy read, one fallback line ─────────


@pytest.mark.parametrize("name", READERS)
def test_an_unknown_read_reads_its_copy_once(monkeypatch, linear, copies, runner, name,
                                             capsys):
    with door_at(monkeypatch, *WORLD) as door:
        _unknown(door)
        assert runner(name)() == WANT[name]
    assert copies.calls == COPY[name]
    assert linear.queries() == OWN.get(name, [])
    [line] = _fallbacks(capsys.readouterr().err)
    assert "read=cards" in line and "reason=lane-not-held" in line


@pytest.mark.parametrize("name", READERS)
def test_an_unknown_read_reaches_linear_through_the_real_copy(monkeypatch, linear, runner,
                                                              name, capsys):
    with door_at(monkeypatch, *WORLD) as door:
        _unknown(door)
        assert runner(name)() == WANT[name]
    card_reads = [(q, v) for q, v in linear.reads if q not in OWN.get(name, [])]
    assert len(card_reads) == len(COPY[name])
    for (query, variables), (_kind, ids, _comments, relations) in zip(card_reads, COPY[name]):
        assert "number: {in: $numbers}" in query and 'team: {key: {eq: "DRE"}}' in query
        assert variables == {"numbers": [int(i.split("-")[1]) for i in ids]}
        assert ("inverseRelations" in query) is relations
    assert len(_fallbacks(capsys.readouterr().err)) == 1


def test_a_build_snapshot_off_the_copy_carries_the_lanes_id_and_type_and_the_viewer(
        monkeypatch, linear, copies, tmp_path):
    with door_at(monkeypatch, *WORLD) as door:
        _unknown(door)
        snap = agent_task_snapshot.take(ONE_OFF, str(tmp_path / "snap.json"))
    assert snap["source"] == "linear"
    assert snap["issue"]["state"] == {"id": "s1", "name": "Todo", "type": "unstarted"}
    assert snap["workflowStates"] == STATES
    assert snap["viewer"] == ME
    assert len(door.asked("/workflow-states")) == 1
    assert ("workflow-states",) not in copies.calls
    os.environ["BUREAU_CARD_SNAPSHOT"] = str(tmp_path / "snap.json")
    try:
        assert agent_task_snapshot.workflow_states("DRE") == STATES
    finally:
        del os.environ["BUREAU_CARD_SNAPSHOT"]


def test_a_card_linear_does_not_return_is_what_linear_gave(monkeypatch, linear, copies,
                                                         tmp_path, capsys):
    """DRE-99 is on neither the door nor Linear."""
    monkeypatch.setenv("BUREAU_READ_CARD_MAX_AGE", str(STEP_MAX_AGE))
    _fired_with(monkeypatch)
    args = SimpleNamespace(epic="DRE-99", repo="o/r", route="activate", trigger_state=None,
                           reason="review")
    with door_at(monkeypatch, *WORLD) as door:
        _unknown(door)
        assert planning_classify.roll_up_parent(linear_ops, "DRE-99") is None
        assert review_rerun._cmd_dispatch(args) == 1
        assert dedupe_dispatch._one_off_card("DRE-99") is None
        assert agent_task_snapshot.take("DRE-99", str(tmp_path / "snap.json")) is None
        assert card_snapshot.take("DRE-99") is None
        with pytest.raises(Exception):
            validate_card._fetch_card(linear_ops, "DRE-99")
    assert "Linear returned no such card" in capsys.readouterr().err


# ── 4. linear-hold: a phase skipped, or the copy read as card_via_door does ──


def test_a_held_review_snapshot_is_skipped_with_no_linear_request(monkeypatch, linear,
                                                                  copies, capsys):
    with door_at(monkeypatch, *WORLD) as door:
        _unknown(door, reason=bureau_read.LINEAR_HOLD)
        assert card_snapshot.take(ONE_OFF) is None
    assert linear.reads == [] and copies.calls == []


@pytest.mark.parametrize("name", tuple(n for n in READERS if n != "review"))
def test_a_held_read_with_no_phase_reads_the_copy_as_card_via_door_does(
        monkeypatch, linear, copies, runner, name):
    with door_at(monkeypatch, *WORLD) as door:
        _unknown(door, reason=bureau_read.LINEAR_HOLD)
        assert runner(name)() == WANT[name]
    assert copies.calls == COPY[name]
    assert linear.queries() == OWN.get(name, [])


# ── 5. mode off: the copy, and no fallback line ────────────────────────────


@pytest.mark.parametrize("name", READERS)
def test_off_reads_each_through_its_copy_and_prints_no_fallback_line(
        monkeypatch, linear, copies, runner, name, capsys):
    with door_at(monkeypatch, *WORLD, mode="off") as door:
        assert runner(name)() == WANT[name]
    assert door.requests == []
    assert linear.queries() == OWN.get(name, [])
    states = [("workflow-states",)] if name == "build" else []
    assert copies.calls == COPY[name] + states
    assert _fallbacks(capsys.readouterr().err) == []


# ── 6. the steps each reader runs in set the door's mode ───────────────────

DOOR_MODE = ("BUREAU_READ", "BUREAU_READ_URL", "BUREAU_READ_AUDIENCE")


def _workflow(name: str) -> dict:
    return yaml.safe_load((ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8"))


def _steps(workflow: str, job: str, *, names=(), runs=()):
    """`(step name, its effective env)` for each step of `job` named in
    `names`, or whose `run:` holds one of `runs`."""
    flow = _workflow(workflow)
    spec = flow["jobs"][job]
    found = []
    for step in spec.get("steps") or []:
        name, run = step.get("name") or "", step.get("run") or ""
        if name in names or any(r in run for r in runs):
            env = {**(flow.get("env") or {}), **(spec.get("env") or {}), **(step.get("env") or {})}
            found.append((name, env))
    return found


#: Every step a reader runs in: `(workflow, job, names, run texts, ref?, max-age?)`.
STEPS = (
    ("plan.yml", "plan", ("Classify the card — one-off, epic or wave",
                          "Planning shape — which route this card takes",
                          "Planner escalation — hand-planning parks for the CEO",
                          "Duplicate-dispatch guard", "Card-validation gate"), (), True, True),
    ("plan.yml", "plan", (), ("review_rerun.py dispatch", "plan_bound.py exit"), True, False),
    ("reconcile.yml", "sweep", ("Sweep",), (), True, False),
    ("agent-task.yml", "execute", ("Card-validation gate",), (), True, True),
    ("agent-task.yml", "execute", ("Card snapshot (one read for every pre-agent step)",), (),
     True, False),
    ("verify.yml", "verify", ("Read the card once (read door, else one Linear read)",), (),
     False, False),
    ("qa-review.yml", "review", ("Read the card once (read door, else one Linear read)",), (),
     False, False),
    ("merge-gate.yml", "evaluate", ("Evaluate and merge",), (), False, False),
)


@pytest.mark.parametrize("workflow,job,names,runs,ref,max_age", STEPS)
def test_each_step_a_reader_runs_in_sets_the_doors_mode(workflow, job, names, runs, ref,
                                                         max_age):
    steps = _steps(workflow, job, names=names, runs=runs)
    assert len(steps) >= max(len(names), 1), (workflow, job, names, runs)
    for name, env in steps:
        assert env.get("BUREAU_READ") == "${{ vars.BUREAU_READ || 'off' }}", (workflow, name)
        assert env.get("BUREAU_READ_URL") == "${{ vars.BUREAU_READ_URL }}", (workflow, name)
        assert env.get("BUREAU_READ_AUDIENCE") == "${{ vars.BUREAU_READ_AUDIENCE }}", (
            workflow, name)
        if ref:
            assert env.get("BUREAU_PIPELINE_REF") == "${{ inputs.pipeline_ref }}", (
                workflow, name)
        if max_age:
            assert str(env.get("BUREAU_READ_CARD_MAX_AGE") or "").strip(), (workflow, name)
