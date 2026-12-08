"""The repair and medic paths' six card reads read through the door (DRE-9312).

Six read sites in Alarm Repair, Triage Repair, Agent Fix, the Medic and
Red-Main Repair read something the door's `/cards` answers whole:

* `alarm_repair.read_card`, `hold._read_card` and `medic_retry.card_facts`
  already ask the door first (`linear_ops.card_via_door`); each one's own
  Linear query is now `door_reads.linear_cards`;
* alarm-repair.yml's `Assemble the alarm's context` step,
  `triage_repair._lineage` and `repair_card.read_card` (`_CloseOps`) never
  asked the door; each now reads through `door_reads.cards`, at the step's
  own `BUREAU_READ_CARD_MAX_AGE`. None of the six has a phase to skip, so a
  `linear-hold` reads the copy, as `card_via_door` does.

Red-Main Repair's `Report` step hands `repair_card.py close-superseded`, and
no other command, the door's settings under `DOOR_*` names, the way
groomer.yml's `Groom` step hands `targets` its own.

Two rows DRE-9306 sorted do not move: `operator_agent_apply._linear_card`
and `repair_card.repair_cards`. A third, `merge_sweep_gate.decide`, moved
onto the door's children read under DRE-9558, which removed its row, and
two more, `operator_agent_apply.blockers` and `operator_do.read_card`, went
with their functions under DRE-9730, whose only runner was the Operator
Agent's deleted workflow.

The door and the issuer are `tests/bureau_read_fakes.py`, on 127.0.0.1. The
copies are a recorder answering from the same cards, and Linear's own
transport records every request, so a read that reaches it is seen.
"""
from __future__ import annotations

import contextlib
import copy
import json
import os
import re
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")

import alarm_repair  # noqa: E402
import bureau_read  # noqa: E402
import check_linear_reads as clr  # noqa: E402
import door_reads  # noqa: E402
import hold  # noqa: E402
import linear_ops  # noqa: E402
import medic_retry  # noqa: E402
import repair_card  # noqa: E402
import step_shell  # noqa: E402
import triage_repair  # noqa: E402
from bureau_read_fakes import FakeDoor, FakeIssuer, card, door_env  # noqa: E402

WORKFLOWS = ROOT / ".github" / "workflows"
#: The steps' own `BUREAU_READ_CARD_MAX_AGE`: every step a reader here runs
#: in sets 300, and Red-Main Repair hands `close-superseded` the same.
STEP_MAX_AGE = 300

#: The six rows DRE-9306 marked as moving under this card.
MOVED = ("alarm-repair.yml#repair/Assemble the alarm's context", "alarm_repair.read_card",
         "triage_repair._lineage", "hold._read_card", "medic_retry.card_facts",
         "repair_card.read_card")
#: The rows DRE-9306 sorted as staying: two kept. A third,
#: `merge_sweep_gate.decide`, moved onto the door's children read under
#: DRE-9558, which removed it; `operator_agent_apply.blockers` and
#: `operator_do.read_card` went with their functions under DRE-9730.
STAYING = ("operator_agent_apply._linear_card", "repair_card.repair_cards")

ALARM, PARENT = "DRE-41", "DRE-40"

WORLD = (
    card(ALARM, "In Review", labels=("repo:portico", "pipeline:hold"),
         parent=PARENT, parent_lane="In Progress", title="Fix the alarm",
         description="the card's body", comments=("filed", "held", "ran"),
         blockers=(("DRE-42", "Done"), ("DRE-43", "Canceled"))),
    card(PARENT, "In Progress", title="[EPIC] the work", children=True),
)
BY_ID = {c["identifier"]: c for c in WORLD}


class Transport:
    """Linear's own transport: every request recorded, and answered as Linear
    answers the copy's card read."""

    def __init__(self, *cards):
        self.world = {c["identifier"]: copy.deepcopy(c) for c in cards}
        self.reads: list[tuple[str, dict]] = []

    def gql(self, query, variables=None, **_kw):
        text = " ".join(query.split())
        variables = dict(variables or {})
        self.reads.append((text, variables))
        if "numbers" in variables:
            numbers = set(variables["numbers"])
            nodes = [copy.deepcopy(c) for i, c in self.world.items()
                     if int(i.split("-")[1]) in numbers]
            if "inverseRelations" not in text:
                for node in nodes:
                    node.pop("inverseRelations", None)
            return {"issues": {"nodes": nodes}}
        raise AssertionError(f"an unstubbed Linear read: {text[:120]!r}")


class Copies:
    """`door_reads.linear_cards`, answered from the same cards and recorded."""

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


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("BUREAU_READ", "BUREAU_READ_URL", "BUREAU_READ_AUDIENCE",
                 "BUREAU_PIPELINE_REF", "ACTIONS_ID_TOKEN_REQUEST_URL",
                 "ACTIONS_ID_TOKEN_REQUEST_TOKEN", "GITHUB_REPOSITORY",
                 "GITHUB_EVENT_NAME", "GITHUB_HEAD_REF", "BUREAU_READ_CARD_MAX_AGE",
                 "BUREAU_READ_CARD_SEEN_AFTER", "BUREAU_READ_LINES_FILE", "RUNNER_TEMP",
                 "GITHUB_RUN_ID"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    monkeypatch.setattr(bureau_read, "TOTAL_TIMEOUT", 2.0)
    monkeypatch.setitem(linear_ops._budget, "own_writes", [])
    monkeypatch.setitem(linear_ops._budget, "viewers", {})
    bureau_read.reset_for_tests()
    linear_ops.reset_pass_cache()
    linear_ops._card_memo.clear()
    yield
    linear_ops.reset_pass_cache()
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


# ── each read, one runner per reader ───────────────────────────────────────
#
# Each runner calls the reader as its caller does and returns what that
# caller is given; `WANT` is what Linear's own read gave it.


def _workflow(name: str) -> dict:
    """The workflow as it runs: a step that delegates to `scripts/<name>.sh`
    reads back with that script as its `run`, as Red-Main Repair's `Report` does."""
    return yaml.safe_load(step_shell.workflow_source(WORKFLOWS / name))


def _step(workflow: str, job: str, name: str) -> dict:
    flow = _workflow(workflow)
    [step] = [s for s in flow["jobs"][job]["steps"] if s.get("name") == name]
    return step


def _context_script() -> str:
    """The `Assemble the alarm's context` step's inline Python, as it runs."""
    run = _step("alarm-repair.yml", "repair", "Assemble the alarm's context")["run"]
    body = run.split("<<'PY'\n", 1)[1].split("\nPY\n", 1)[0]
    return textwrap.dedent(body)


def _context_with(monkeypatch, tmp_path):
    """The step's script run in this process: its card read is the one
    under test, its thread read (`comment_records`, unchanged) answers none."""
    monkeypatch.setattr(linear_ops, "comment_records", lambda _card, **_kw: [])
    out = tmp_path / "context"
    out.mkdir()
    output = tmp_path / "github-output"
    alert = {"kind": f"stuck:{ALARM}", "title": "stuck", "raised_at": "2026-10-02T18:00:00Z"}
    for key, value in {"CARD": ALARM, "OUT_DIR": str(out), "TRUSTED_PIPELINE": str(ROOT),
                       "RECORD": json.dumps({"card": ALARM, "alert": alert}),
                       "RAISED": alert["raised_at"], "GITHUB_OUTPUT": str(output)}.items():
        monkeypatch.setenv(key, value)
    script = _context_script()

    def run():
        exec(compile(script, "alarm-repair.yml#context", "exec"), {"__name__": "__step__"})
        text = (out / "card.md").read_text(encoding="utf-8")
        return text.split("===== BEGIN UNTRUSTED CARD TEXT =====\n", 1)[1].split(
            "\n===== END UNTRUSTED CARD TEXT =====", 1)[0]
    return run


def _alarm():
    got = alarm_repair.read_card(ALARM)
    return {"identifier": got["identifier"], "description": got["description"],
            "lane": alarm_repair._lane(got), "labels": alarm_repair._labels(got),
            "parent": (got.get("parent") or {}).get("identifier"),
            "epic": alarm_repair._is_epic(got), "blockers": alarm_repair.blockers(got),
            "terminal": alarm_repair.blockers_terminal(got)}


def _lineage():
    return triage_repair._lineage(ALARM)


def _hold():
    return hold._read_card(ALARM)


def _medic():
    return medic_retry.card_facts(ALARM, detail=True)


def _close():
    return repair_card._CloseOps().read_card(ALARM)


WANT = {
    "context": "the card's body",
    "alarm": {"identifier": ALARM, "description": "the card's body", "lane": "In Review",
              "labels": ["repo:portico", "pipeline:hold"], "parent": PARENT, "epic": False,
              "blockers": [{"card": "DRE-42", "state": "Done"},
                           {"card": "DRE-43", "state": "Canceled"}],
              "terminal": True},
    "lineage": {"labels": ["repo:portico", "pipeline:hold"], "parent": PARENT,
                "parent_lane": "In Progress"},
    "hold": (["repo:portico", "pipeline:hold"], ["filed", "held", "ran"]),
    "medic": {"state": "In Review", "labels": ["repo:portico", "pipeline:hold"],
              "comments": [{"body": b, "created_at": f"2026-09-0{1 + i}T00:00:{i:02d}.000Z"}
                           for i, b in enumerate(("filed", "held", "ran"))],
              "title": "Fix the alarm", "description": "the card's body"},
    "close": {"state": "In Review", "description": "the card's body",
              "created_at": "2026-09-01T00:00:00.000Z"},
}
READERS = tuple(WANT)
#: The comments each reader asks the door for.
DOOR_COMMENTS = {"context": "1", "alarm": "50", "lineage": "1",
                 "hold": str(linear_ops.COMMENT_WINDOW), "medic": str(linear_ops.COMMENT_WINDOW),
                 "close": "1"}
#: The copy each reader reads when the door does not answer: its card, the
#: comments and whether relations — what it read from Linear before.
COPY = {
    "context": [("cards", (ALARM,), 1, False)],
    "alarm": [("cards", (ALARM,), 50, True)],
    "lineage": [("cards", (ALARM,), 1, False)],
    "hold": [("cards", (ALARM,), linear_ops.COMMENT_WINDOW, False)],
    "medic": [("cards", (ALARM,), linear_ops.COMMENT_WINDOW, False)],
    "close": [("cards", (ALARM,), 1, False)],
}


@pytest.fixture
def runner(monkeypatch, tmp_path):
    """`runner(name)` — the reader's runner, the step's card max-age set."""
    monkeypatch.setenv("BUREAU_READ_CARD_MAX_AGE", str(STEP_MAX_AGE))

    def get(name):
        return {"context": _context_with(monkeypatch, tmp_path), "alarm": _alarm,
                "lineage": _lineage, "hold": _hold, "medic": _medic, "close": _close}[name]
    return get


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
    assert not [c for c, row in rows.items() if "under DRE-9312" in row["reason"]]


def test_the_two_rows_that_do_not_move_here_stand_as_dre_9306_sorted_them():
    sites = clr.scan(ROOT)
    rows = _rows()
    for caller in STAYING:
        assert caller in sites, caller
        assert caller in rows, caller
    # Moved onto the door's children read under DRE-9558, which removed it;
    # the Operator Agent's two went with their functions under DRE-9730.
    for gone in ("merge_sweep_gate.decide", "operator_agent_apply.blockers",
                 "operator_do.read_card"):
        assert gone not in sites, gone
        assert gone not in rows, gone
    for caller in STAYING:
        assert rows[caller]["class"] == "kept", caller
        assert rows[caller]["card"] == "DRE-9306", caller


def test_the_check_holds_the_scan_to_the_ledger():
    done = subprocess.run([sys.executable, str(ROOT / "scripts" / "check_linear_reads.py"),
                           "--root", str(ROOT)], capture_output=True, text=True, cwd=ROOT)
    assert done.returncode == 0, done.stdout + done.stderr


def test_the_moved_readers_own_linear_queries_are_gone():
    assert not hasattr(alarm_repair, "_CARD_QUERY")
    assert not hasattr(triage_repair, "_LINEAGE_QUERY")
    assert not hasattr(repair_card._CloseOps, "_QUERY")
    assert "gql(" not in _context_script()


# ── 2. mode on, the door answering: no Linear request ──────────────────────


@pytest.mark.parametrize("name", READERS)
def test_each_read_is_read_off_the_door_with_no_linear_request(monkeypatch, linear, copies,
                                                               runner, name, capsys):
    with door_at(monkeypatch, *WORLD) as door:
        assert runner(name)() == WANT[name]
    assert linear.reads == [] and copies.calls == []
    [asked] = door.asked("/cards")
    assert asked["query"]["ids"] == ALARM
    assert asked["headers"]["x-bureau-max-age"] == str(STEP_MAX_AGE)
    assert asked["query"]["comments"] == DOOR_COMMENTS[name]
    assert _fallbacks(capsys.readouterr().err) == []


# ── 3. mode on, the door UNKNOWN: one copy read, one fallback line ─────────


@pytest.mark.parametrize("name", READERS)
def test_an_unknown_read_reads_its_copy_once(monkeypatch, linear, copies, runner, name,
                                             capsys):
    with door_at(monkeypatch, *WORLD) as door:
        _unknown(door)
        assert runner(name)() == WANT[name]
    assert copies.calls == COPY[name]
    assert linear.reads == []
    [line] = _fallbacks(capsys.readouterr().err)
    assert "read=cards" in line and "reason=lane-not-held" in line


@pytest.mark.parametrize("name", READERS)
def test_an_unknown_read_reaches_linear_through_the_real_copy(monkeypatch, linear, runner,
                                                              name, capsys):
    with door_at(monkeypatch, *WORLD) as door:
        _unknown(door)
        assert runner(name)() == WANT[name]
    [(query, variables)] = linear.reads
    [(_kind, _ids, _comments, relations)] = COPY[name]
    assert "number: {in: $numbers}" in query and 'team: {key: {eq: "DRE"}}' in query
    assert variables == {"numbers": [int(ALARM.split("-")[1])]}
    assert ("inverseRelations" in query) is relations
    assert len(_fallbacks(capsys.readouterr().err)) == 1


def test_a_card_linear_does_not_return_is_what_linear_gave(monkeypatch, linear, copies):
    """DRE-99 is on neither the door nor Linear."""
    monkeypatch.setenv("BUREAU_READ_CARD_MAX_AGE", str(STEP_MAX_AGE))
    with door_at(monkeypatch, *WORLD) as door:
        _unknown(door)
        with pytest.raises(linear_ops.LinearError):
            alarm_repair.read_card("DRE-99")
        assert triage_repair._lineage("DRE-99") == {"labels": [], "parent": "",
                                                     "parent_lane": ""}
        assert hold._read_card("DRE-99") == ([], [])
        assert medic_retry.card_facts("DRE-99") == {"state": "", "labels": [], "comments": []}
        assert repair_card._CloseOps().read_card("DRE-99") == {
            "state": "", "description": "", "created_at": ""}


# ── 4. linear-hold: no reader here has a phase to skip ─────────────────────


@pytest.mark.parametrize("name", READERS)
def test_a_held_read_reads_the_copy_as_card_via_door_does(monkeypatch, linear, copies,
                                                          runner, name):
    with door_at(monkeypatch, *WORLD) as door:
        _unknown(door, reason=bureau_read.LINEAR_HOLD)
        assert runner(name)() == WANT[name]
    assert copies.calls == COPY[name]
    assert linear.reads == []


# ── 5. mode off: the copy, and no fallback line ────────────────────────────


@pytest.mark.parametrize("name", READERS)
def test_off_reads_each_through_its_copy_and_prints_no_fallback_line(
        monkeypatch, linear, copies, runner, name, capsys):
    with door_at(monkeypatch, *WORLD, mode="off") as door:
        assert runner(name)() == WANT[name]
    assert door.requests == []
    assert linear.reads == []
    assert copies.calls == COPY[name]
    assert _fallbacks(capsys.readouterr().err) == []


# ── 6. the steps each reader runs in set the door's mode ───────────────────


def _env(workflow: str, job: str, name: str) -> dict:
    flow = _workflow(workflow)
    spec = flow["jobs"][job]
    return {**(flow.get("env") or {}), **(spec.get("env") or {}),
            **(_step(workflow, job, name).get("env") or {})}


#: Every step a reader runs in but Red-Main Repair's: `(workflow, job, step, ref?)`.
#: Each reader there passes `None` or keeps a `card_via_door` branch, so each
#: step sets its own max-age.
STEPS = (
    ("alarm-repair.yml", "repair", "Assemble the alarm's context", False),
    ("alarm-repair.yml", "select", "Select the alerts to repair", False),
    ("alarm-repair.yml", "repair", "Apply the decision", False),
    ("triage-repair.yml", "repair", "Apply the planner's files", False),
    ("agent-fix.yml", "fix", "Announce fix attempt", True),
    ("medic.yml", "classify", "Should this run be retried at all?", True),
    ("medic.yml", "diagnose", "Resolve the card the diagnosis goes to", True),
)


@pytest.mark.parametrize("workflow,job,name,ref", STEPS)
def test_each_step_a_reader_runs_in_sets_the_doors_mode(workflow, job, name, ref):
    env = _env(workflow, job, name)
    assert env.get("BUREAU_READ") == "${{ vars.BUREAU_READ || 'off' }}", (workflow, name)
    assert env.get("BUREAU_READ_URL") == "${{ vars.BUREAU_READ_URL }}", (workflow, name)
    assert env.get("BUREAU_READ_AUDIENCE") == "${{ vars.BUREAU_READ_AUDIENCE }}", (
        workflow, name)
    assert str(env.get("BUREAU_READ_CARD_MAX_AGE") or "").strip(), (workflow, name)
    if ref:
        assert env.get("BUREAU_PIPELINE_REF") == "${{ inputs.pipeline_ref }}", (workflow, name)
    else:
        assert "BUREAU_PIPELINE_REF" not in env, (workflow, name)


def _report() -> dict:
    return _step("red-main-repair.yml", "repair", "Report")


#: The `close-superseded` command line, from the door's settings to its last argument.
_CLOSE = re.compile(r'BUREAU_READ="\$DOOR_READ".*?--history-file \S+', re.S)


def test_red_main_repairs_report_step_hands_the_doors_settings_medic_classifys_values():
    env = _report().get("env") or {}
    classify = _workflow("medic.yml")["jobs"]["classify"]["env"]
    assert env["DOOR_READ"] == classify["BUREAU_READ"] == "${{ vars.BUREAU_READ || 'off' }}"
    assert env["DOOR_READ_AUDIENCE"] == classify["BUREAU_READ_AUDIENCE"]
    assert env["DOOR_PIPELINE_REF"] == classify["BUREAU_PIPELINE_REF"]
    assert env["BUREAU_READ_URL"] == "${{ vars.BUREAU_READ_URL }}"
    # No other command in the step reads the door's mode, audience, ref or max-age.
    flow = _workflow("red-main-repair.yml")
    whole = {**(flow.get("env") or {}), **(flow["jobs"]["repair"].get("env") or {}), **env}
    for name in ("BUREAU_READ", "BUREAU_READ_AUDIENCE", "BUREAU_PIPELINE_REF",
                 "BUREAU_READ_CARD_MAX_AGE"):
        assert name not in whole, name


def test_only_close_superseded_is_handed_the_doors_settings():
    run = _report()["run"]
    [command] = _CLOSE.findall(run)
    assert "repair_card.py close-superseded" in command
    rest = run.replace(command, "")
    for name in ("$DOOR_READ", "$DOOR_READ_AUDIENCE", "$DOOR_PIPELINE_REF",
                 "BUREAU_READ_CARD_MAX_AGE"):
        assert name not in rest, name
        assert name in command, name


def test_the_close_superseded_command_line_hands_its_script_the_doors_settings(tmp_path):
    """The step's own command line, run against a stub `repair_card.py` that
    writes down the environment it was handed."""
    command = _CLOSE.findall(_report()["run"])[0]
    scripts = tmp_path / ".bureau-pipeline" / "scripts"
    scripts.mkdir(parents=True)
    seen = tmp_path / "seen.json"
    (scripts / "repair_card.py").write_text(
        "import json, os, sys\n"
        f"json.dump({{'argv': sys.argv[1:], 'env': dict(os.environ)}}, open({str(seen)!r}, 'w'))\n",
        encoding="utf-8")
    env = {"PATH": os.environ["PATH"], "DOOR_READ": "on",
           "DOOR_READ_AUDIENCE": "https://app.agent-bureau.com/pipeline-read",
           "DOOR_PIPELINE_REF": "stable", "BUREAU_READ_URL": "https://door.example/read",
           "CARD": ALARM, "GREEN_RUN": "7", "GREEN_URL": "https://example/runs/7",
           "WF_NAME": "Tests", "GITHUB_REPOSITORY": "dreadnought-foundry/Portico"}
    done = subprocess.run(["bash", "-c", "set -euo pipefail\n" + command], cwd=tmp_path,
                          env=env, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    got = json.loads(seen.read_text(encoding="utf-8"))
    assert got["argv"][0] == "close-superseded"
    assert got["argv"][got["argv"].index("--card") + 1] == ALARM
    assert got["argv"][got["argv"].index("--repo") + 1] == "portico"
    handed = got["env"]
    assert handed["BUREAU_READ"] == "on"
    assert handed["BUREAU_READ_AUDIENCE"] == "https://app.agent-bureau.com/pipeline-read"
    assert handed["BUREAU_PIPELINE_REF"] == "stable"
    assert handed["BUREAU_READ_CARD_MAX_AGE"] == str(STEP_MAX_AGE)
    assert handed["BUREAU_READ_URL"] == "https://door.example/read"
