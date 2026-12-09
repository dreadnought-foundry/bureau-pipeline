"""RED-first: a planner no-plan that names its open formal blockers parks the
epic in Queued under `epic-waits`, not in Triage (DRE-10020, the route half of
DRE-10018).

THE INCIDENT. On 2026-12-08 the planner ran on the epic DRE-9616 and declined
to plan it: its blocker DRE-9626, a PROOF in Hand-work whose epic DRE-9614 is
Done, was the only reason. The planner wrote its reason and no choices file.
`plan.yml`'s escalation step re-read the wait (`planning_route.py wait`), and
the strict rule released DRE-9626 — a proof of a Done epic does not hold a
waiting epic (DRE-7831) — so it wrote `wait=false`, `escalate` found no
choices file, and the epic went to Triage under `🧹 planning-stall-park`. It
had done the same twice on 2026-12-02.

THE ROUTE. The planner names the blockers it waits on in
`$RUNNER_TEMP/planner-waits-on.json` (`{"blockers": ["DRE-9626"]}`).
`scripts/planner_waits_on.py check` writes `wait=true` only when every named
id is an open `blockedBy` relation on the epic, the relations were read to the
end, and the epic was never planned (`planning_route.planned_before`). The
escalation step then posts the route receipt, carrying
`(planner-named: DRE-9626)`, and moves the epic to Queued, where DRE-10019's
sweep holds it until DRE-9626 is Done.

The step's shell is run as Actions runs it (`bash -e`), with Linear faked at
the `linear_ops` module through a `sitecustomize` on PYTHONPATH, the way
`tests/test_epic_wait_before_escalation.py` does, so the real
`planner_waits_on.py`, `planning_route.py` and `planning_escalation.py` make
every decision and only the board is a stand-in.

The fixtures carry identifiers, lanes and receipt text in the contract's forms
only. bureau-pipeline is public, so no comment body from the live thread.

Run: cd bureau-pipeline && python3 -m pytest tests/test_planner_named_wait_route.py -v
"""
from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/agent-bureau")
os.environ.setdefault("REPO_SLUG", "agent-bureau")

import dedupe_dispatch  # noqa: E402
import linear_ops  # noqa: E402
import pipeline_act  # noqa: E402
import planning_escalation  # noqa: E402
import planning_route  # noqa: E402
import planning_shape  # noqa: E402
import reconcile  # noqa: E402

WF = ROOT / ".github" / "workflows" / "plan.yml"
SCRIPT = ROOT / "scripts" / "planner_waits_on.py"
BRIEF = ROOT / "briefs" / "planner.md"
CHOICES_DOC = ROOT / "docs" / "escalation-choices.md"
CARD_QUALITY = ROOT / "standards" / "card-quality.md"

ESCALATION_STEP = "Planner escalation — hand-planning parks for the CEO"
WAIT_STEP = "Epic waits on its blocker — Queued, no planner"
ACT = "epic-waits-on-blocker"
HELD = "⏸️ epic-waits:"
ASKED = f"{planning_escalation.ESCALATION_MARK} {planning_escalation.ESCALATION_TAG}"
STALL = f"🧹 {dedupe_dispatch.STALL_PARK_TAG}"
GREEN_LIGHT = planning_escalation.destination()
TRIAGE = planning_escalation.HOUSEKEEPING_LANE
QUEUED = "Queued"
WAITS_ON_NAME = "planner-waits-on.json"

AT = "2026-12-08T18:00:00.000Z"

#: The incident: the waiting epic, its two Done blockers, and the open proof.
E, DONE_A, DONE_B, PROOF = "DRE-9616", "DRE-9614", "DRE-9625", "DRE-9626"
#: The built-out case: a waiting epic, and an In Progress epic blocking it whose
#: one build card is Done and only its proof is open.
W, B, B_PROOF = "DRE-9700", "DRE-9690", "DRE-9693"

INCIDENT_RELATIONS = [
    {"type": "blocks", "identifier": DONE_A, "state": "Done"},
    {"type": "blocks", "identifier": DONE_B, "state": "Done"},
    {"type": "blocks", "identifier": PROOF, "state": "Hand-work"},
]
#: DRE-9626 as the blocker read returns it: a proof whose epic is Done.
INCIDENT_CARDS = {
    PROOF: {"title": "PROOF: the design is approved on the live console",
            "parent": {"identifier": DONE_A, "state": {"name": "Done"}}},
}

#: DRE-9616's lane history to the escalation, newest first: never In Progress.
INCIDENT_HISTORY = [
    {"createdAt": "2026-12-08T17:40:00.000Z", "fromState": None,
     "toState": {"name": "Planning"}},
    {"createdAt": "2026-12-08T09:00:00.000Z", "fromState": None,
     "toState": {"name": "Queued"}},
    {"createdAt": "2026-12-02T15:00:00.000Z", "fromState": None,
     "toState": {"name": "Triage"}},
    {"createdAt": "2026-12-02T14:00:00.000Z", "fromState": None,
     "toState": {"name": "Planning"}},
]

#: The planner's reason, in plain words with no name in it.
REASON = ("The design approval for this work is still open, so the screens "
          "cannot be planned yet. I recommend waiting until it is approved.")

#: A real business question, for the Green Light case.
CHOICES = {
    "question": "Should we wait for the full counts or plan now?",
    "context": "The epic's own question was answered, but the planner could not tell whether the answer still holds.",
    "choices": [
        {"id": "wait", "label": "Wait for the counts", "effect": "The epic is planned once the full counts are in.",
         "outcome": "close"},
        {"id": "plan-now", "label": "Plan now", "effect": "The epic is planned on the answer as it stands.",
         "outcome": "replan"},
    ],
    "recommended": "plan-now",
    "why": "the answer is recent enough to plan on",
}


# --------------------------------------------------------------------------
# the contract's receipt forms
# --------------------------------------------------------------------------
def route_receipt(epic: str, waits_on: str, named: str) -> str:
    return (
        f"⏸️ epic-waits: {epic} waits in Queued on its formal blocker(s) {waits_on}. "
        "It is planned once every one of them is Done — the planner named them as "
        f"the reason it could not plan (planner-named: {named}), so each holds until "
        "it is Done, even an epic that is built out or a proof.")


def todays_receipt(epic: str, waits_on: str) -> str:
    return (
        f"⏸️ epic-waits: {epic} waits in Queued on its formal blocker(s) {waits_on}. "
        "It is planned once every one is Done, an In Progress epic that is built "
        "out, or the proof of an epic that is Done or built out — nothing is asked "
        "of anyone until then.")


def named_receipt(epic: str, waits_on: str, named: str) -> str:
    return (
        f"⏸️ epic-waits: {epic} waits in Queued on its formal blocker(s) {waits_on}. "
        "It is planned once every one is Done, an In Progress epic that is built "
        "out, or the proof of an epic that is Done or built out — except a blocker "
        f"the planner named as the reason it could not plan (planner-named: {named}), "
        "which holds until it is Done. Nothing is asked of anyone until then.")


# --------------------------------------------------------------------------
# the step, run as Actions runs it
# --------------------------------------------------------------------------
#: Linear, faked at the `linear_ops` module. The epic's relation read, the
#: blocker's title-and-parent read and the thread are served from the
#: scenario; every read and write is logged in order.
_SITECUSTOMIZE = r'''
import json, os

import linear_ops
import pipeline_act

SCENARIO = os.environ["STUB_SCENARIO"]
LOG = os.environ["STUB_LOG"]


def _doc():
    with open(SCENARIO) as fh:
        return json.load(fh)


def _save(doc):
    with open(SCENARIO, "w") as fh:
        json.dump(doc, fh)


def _log(**entry):
    with open(LOG, "a") as fh:
        fh.write(json.dumps(entry) + "\n")


def gql(query, variables=None, **kw):
    doc = _doc()
    v = variables or {}
    if "inverseRelations" in query:
        _log(op="read", what="relations")
        if doc.get("relations_fail"):
            raise linear_ops.LinearError("Linear is down")
        return {"issues": {"nodes": [{
            "identifier": doc["card"],
            "children": {"nodes": [{"id": c} for c in doc["children"]]},
            "inverseRelations": {
                "pageInfo": {"hasNextPage": False},
                "nodes": [{"type": r["type"], "issue": {
                    "identifier": r["identifier"], "state": {"name": r["state"]}}}
                    for r in doc["relations"]],
            },
        }]}}
    if "numbers" in v:
        _log(op="read", what="blocker")
        wanted = {f"DRE-{n}" for n in v["numbers"]}
        states = {r["identifier"]: r["state"] for r in doc["relations"]}
        nodes = []
        for ident in sorted(wanted):
            card = doc.get("cards", {}).get(ident, {"title": "a card", "parent": None})
            nodes.append({"identifier": ident, "title": card["title"],
                          "state": {"name": states.get(ident, "unknown")},
                          "parent": card.get("parent")})
        return {"issues": {"nodes": nodes}}
    _log(op="unstubbed", query=query[:120])
    raise AssertionError("an unstubbed Linear read: " + query[:80])


def card_via_door(identifier, **kw):
    return None


def lane_history(identifier, first=50):
    doc = _doc()
    _log(op="read", what="history")
    if doc.get("history_fail"):
        raise linear_ops.LinearError("Linear is down")
    return list(doc["history"])


def get_issue(identifier, *, fresh=False):
    doc = _doc()
    return {"id": "uuid-" + identifier, "identifier": identifier,
            "title": "an epic", "team": {"id": "team-uuid", "key": "DRE"},
            "state": {"name": doc["lane"], "type": "unstarted"},
            "labels": {"nodes": []}, "children": {"nodes": []}}


def comment_timeline(identifier, *, whole_thread=False):
    _log(op="read", what="thread")
    return [{"body": b, "createdAt": _doc()["at"]} for b in _doc()["posted"]]


def comment_bodies(identifier, *, whole_thread=False):
    return list(_doc()["posted"])


def count_comments(identifier, needle, *, since=None):
    return sum(1 for b in _doc()["posted"] if needle in b)


def cmd_comment(identifier, body, *flags):
    for flag in flags:
        if flag.startswith("--act="):
            body = pipeline_act.receipt(flag.split("=", 1)[1], body)
            _log(op="act", act=flag.split("=", 1)[1])
    doc = _doc()
    doc["posted"].append(body)
    _save(doc)
    _log(op="comment", body=body)
    return None


def cmd_state(identifier, state_name, *flags, **kw):
    doc = _doc()
    doc["lane"] = state_name
    _save(doc)
    _log(op="state", lane=state_name)
    return True


def cmd_state_of(identifier):
    print(_doc()["lane"])


for _name, _fn in list(globals().items()):
    if _name in ("gql", "card_via_door", "lane_history", "get_issue",
                 "comment_timeline", "comment_bodies", "count_comments",
                 "cmd_comment", "cmd_state", "cmd_state_of"):
        setattr(linear_ops, _name, _fn)
'''

_CLI = r'''
import sys

import linear_ops

cmd, *args = sys.argv[1:]
{"comment": linear_ops.cmd_comment, "state": linear_ops.cmd_state,
 "state-of": linear_ops.cmd_state_of}[cmd](*args)
'''


def _plan_steps() -> list[dict]:
    with open(WF, encoding="utf-8") as fh:
        return yaml.safe_load(fh)["jobs"]["plan"]["steps"]


def _step(name: str) -> dict:
    found = [s for s in _plan_steps() if s.get("name") == name]
    assert len(found) == 1, f"no single step named {name!r} in plan.yml"
    return found[0]


def _expressions(values: dict):
    def resolve(match: re.Match) -> str:
        expr = " ".join(match.group(1).split())
        if expr.startswith("secrets."):
            return "lin_api_test"
        if expr not in values:
            raise AssertionError(f"the step reads {expr!r}, which this test does not set")
        return values[expr]
    return lambda text: re.sub(r"\$\{\{\s*(.+?)\s*\}\}", resolve, str(text))


def _run_step(tmp_path, step_name: str, values: dict, scenario: dict,
              files: dict[str, str]) -> tuple:
    runner = tmp_path / "runner"
    runner.mkdir()
    for name, text in files.items():
        (runner / name).write_text(text, encoding="utf-8")
    (tmp_path / "scenario.json").write_text(json.dumps(scenario))
    stub = tmp_path / "stub"
    stub.mkdir()
    (stub / "sitecustomize.py").write_text(_SITECUSTOMIZE)
    cli = tmp_path / "linear_ops_cli.py"
    cli.write_text(_CLI)
    work = tmp_path / "work"
    work.mkdir()
    (work / ".bureau-pipeline").symlink_to(ROOT)
    log = tmp_path / "log.jsonl"
    log.touch()
    (tmp_path / "summary.md").touch()

    resolve = _expressions({"runner.temp": str(runner), **values})
    step = _step(step_name)
    script = resolve(step["run"]).replace(
        "python3 .bureau-pipeline/scripts/linear_ops.py", f"python3 {cli}")
    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": str(tmp_path),
        "PYTHONPATH": os.pathsep.join([str(stub), str(ROOT / "scripts")]),
        "RUNNER_TEMP": str(runner),
        "GITHUB_STEP_SUMMARY": str(tmp_path / "summary.md"),
        "GITHUB_OUTPUT": str(tmp_path / "github-output"),
        "LINEAR_API_KEY": "lin_api_test",
        "STUB_SCENARIO": str(tmp_path / "scenario.json"),
        "STUB_LOG": str(log),
    }
    env.update({k: resolve(v) for k, v in (step.get("env") or {}).items()})
    proc = subprocess.run(  # nosec B603 B607 — this repo's own step, fixed argv
        ["bash", "-e", "-c", script], cwd=work, env=env,
        capture_output=True, text=True, timeout=180, check=False,
    )
    entries = [json.loads(line) for line in log.read_text().splitlines() if line]
    after = json.loads((tmp_path / "scenario.json").read_text())
    return proc, entries, after


def run_escalation(tmp_path, *, card=E, route="epic", waits_on=None, choices=None,
                   reason=REASON, **overrides) -> tuple:
    """Run the escalation step's shell for `card`. `waits_on` is the waits-on
    file's text (None: no file). Answers (process, log entries, scenario after)."""
    files = {}
    if reason is not None:
        files["planner-escalation.txt"] = reason
    if choices is not None:
        files["planner-escalation-choices.json"] = json.dumps(choices)
    if waits_on is not None:
        files[WAITS_ON_NAME] = waits_on
    scenario = {
        "card": card, "lane": "Planning", "at": AT, "posted": [],
        "relations": INCIDENT_RELATIONS, "cards": INCIDENT_CARDS, "children": [],
        "history": INCIDENT_HISTORY, **overrides,
    }
    values = {
        "github.event.client_payload.identifier": card,
        "steps.shape.outputs.route": route,
        "steps.shape.outputs.returned_child": "false",
        "steps.shape.outputs.parent": "",
        "steps.plan_done.outputs.execution_file || steps.claude.outputs.execution_file": "",
    }
    return _run_step(tmp_path, ESCALATION_STEP, values, scenario, files)


def run_decide_step(tmp_path, *, waits_on: str, named: str) -> tuple:
    scenario = {"card": E, "lane": "Planning", "at": AT, "posted": [],
                "relations": INCIDENT_RELATIONS, "children": [], "history": []}
    values = {
        "github.event.client_payload.identifier": E,
        "steps.shape.outputs.waits_on": waits_on,
        "steps.shape.outputs.named": named,
    }
    return _run_step(tmp_path, WAIT_STEP, values, scenario, {})


def _comments(entries) -> list[str]:
    return [e["body"] for e in entries if e["op"] == "comment"]


def _states(entries) -> list[str]:
    return [e["lane"] for e in entries if e["op"] == "state"]


def _detail(body: str) -> str:
    """A receipt's detail, its act trailer cut off."""
    return body.split("\n")[0]


def _waits(text: str) -> str:
    return json.dumps({"blockers": [t for t in text.split()]})


def _assert_parked_for_the_operator(proc, entries, after):
    said = proc.stdout + proc.stderr
    assert proc.returncode == 0, said
    assert not [e for e in entries if e["op"] == "unstubbed"], entries
    comments = _comments(entries)
    assert len(comments) == 1, comments
    assert comments[0].startswith(STALL), comments[0][:160]
    assert not [c for c in comments if HELD in c], comments
    assert _states(entries) == [TRIAGE]
    assert after["lane"] == TRIAGE


def _assert_held_with(proc, entries, after, detail: str):
    said = proc.stdout + proc.stderr
    assert proc.returncode == 0, said
    assert not [e for e in entries if e["op"] == "unstubbed"], entries
    comments = _comments(entries)
    assert len(comments) == 1, comments
    assert _detail(comments[0]) == detail, comments[0]
    assert pipeline_act.read_trailer(comments[0]) is not None, comments[0]
    assert [e["act"] for e in entries if e["op"] == "act"] == [ACT]
    assert not [c for c in comments if STALL in c or ASKED in c], comments
    assert _states(entries) == [QUEUED], entries
    assert TRIAGE not in _states(entries) and GREEN_LIGHT not in _states(entries)
    ops = [e["op"] for e in entries if e["op"] in ("comment", "state")]
    assert ops == ["comment", "state"], "the receipt lands before the move"
    assert after["lane"] == QUEUED


# --------------------------------------------------------------------------
# the sweep and `decide` over the thread the step left (DRE-10019's half)
# --------------------------------------------------------------------------
def _waiting(epic, relations):
    return {
        "identifier": epic,
        "description": "**Repo:** agent-bureau\nan epic still to be planned",
        "state": {"name": reconcile.QUEUE_LANE},
        "children": {"nodes": []},
        "history": {"nodes": []},
        "comments": {"nodes": [], "pageInfo": {"hasNextPage": False}},
        "inverseRelations": {
            "nodes": [{"type": "blocks", "issue": {"identifier": r["identifier"],
                                                   "state": {"name": r["state"]}}}
                      for r in relations],
            "pageInfo": {"hasNextPage": False, "endCursor": None},
        },
    }


def _kid(identifier, state, *, title="a build card"):
    return {"identifier": identifier, "title": title, "state": {"name": state},
            "labels": {"nodes": [], "pageInfo": {"hasNextPage": False}},
            "children": {"nodes": []}}


B_BUILT_OUT = {
    "identifier": B, "title": f"[EPIC] agent-bureau: {B}", "priority": 3,
    "createdAt": AT, "state": {"name": "In Progress"},
    "children": {"nodes": [_kid("DRE-9691", "Done"),
                           _kid(B_PROOF, "Backlog",
                                title="PROOF: the blocking epic works live")],
                 "pageInfo": {"hasNextPage": False}},
}
BUILT_OUT_RELATIONS = [{"type": "blocks", "identifier": B, "state": "In Progress"}]


class FakeLinear:
    """The pass's epic record, `_blocker_epic`'s read and `_blocker_card`'s
    read, with the waiting epic's thread read through `comment_timeline`."""

    def __init__(self, waiting, *, epics=(), cards=(), thread=()):
        self.waiting = waiting
        self.epics = {e["identifier"]: e for e in epics}
        self.cards = {c["identifier"]: c for c in cards}
        self.thread = thread

    def gql(self, query, variables=None, **_kw):
        v = variables or {}
        flat = " ".join(query.split())
        if "$numbers" in flat and "comments(first: 250)" in flat:
            wanted = {f"DRE-{n}" for n in v["numbers"]}
            return {"issues": {"nodes": [self.waiting]
                               if self.waiting["identifier"] in wanted else []}}
        if "$numbers" in flat and "comments(first: 1)" in flat:
            found = self.epics.get(f"DRE-{v['numbers'][0]}")
            return {"issues": {"nodes": [found] if found else []}}
        if "issue(id: $id)" in flat and "trashed" in flat:
            found = self.epics.get(v.get("id")) or {}
            return {"issue": {"children": {
                "pageInfo": {"hasNextPage": False, "endCursor": None},
                "nodes": [dict(k, trashed=None)
                          for k in (found.get("children") or {}).get("nodes") or []]}}}
        if "$numbers" in flat and "history(" not in flat:
            found = self.cards.get(f"DRE-{v['numbers'][0]}")
            return {"issues": {"nodes": [found] if found else []}}
        if "$numbers" in flat:
            return {"issues": {"nodes": [self.waiting],
                               "pageInfo": {"hasNextPage": False, "endCursor": None}}}
        raise linear_ops.LinearError(f"FakeLinear: unexpected query {flat[:80]}")

    def timeline(self, identifier, **_kw):
        return [{"body": b, "createdAt": AT} for b in self.thread]


@pytest.fixture
def fresh_pass(monkeypatch):
    monkeypatch.setattr(reconcile, "REPO_SLUG", "agent-bureau")
    monkeypatch.setattr(reconcile.bureau_read, "mode", lambda: "off")
    reconcile.reset_sweep_cards()
    yield
    reconcile.reset_sweep_cards()


def _return_pass(fake, epic):
    with patch.object(linear_ops, "gql", side_effect=fake.gql), \
            patch.object(linear_ops, "comment_timeline", side_effect=fake.timeline), \
            patch.object(linear_ops, "cmd_advance", return_value=True) as advance, \
            patch.object(linear_ops, "cmd_comment") as comment:
        reconcile.return_waiting_epics({epic})
    return advance, comment


PROOF_CARD = {"identifier": PROOF, **INCIDENT_CARDS[PROOF],
              "state": {"name": "Hand-work"}}

#: An ordinary open card that also blocks the epic, which the planner did not name.
UNNAMED = "DRE-9630"
UNNAMED_RELATION = {"type": "blocks", "identifier": UNNAMED, "state": "Todo"}
UNNAMED_CARD = {"identifier": UNNAMED, "title": "a build card", "parent": None,
                "state": {"name": "Todo"}}


# --------------------------------------------------------------------------
# 1: the DRE-9616 replay
# --------------------------------------------------------------------------
class TestDre9616WaitsInQueued:
    def test_the_step_parks_the_epic_in_queued_under_the_route_receipt(self, tmp_path):
        proc, entries, after = run_escalation(tmp_path, waits_on=_waits(PROOF))
        _assert_held_with(proc, entries, after,
                          route_receipt(E, f"{PROOF} (Hand-work)", PROOF))
        (receipt,) = _comments(entries)
        assert f"(planner-named: {PROOF})" in receipt
        assert not [c for c in _comments(entries) if dedupe_dispatch.STALL_PARK_TAG in c]

    def test_the_return_pass_leaves_it_in_queued(self, tmp_path, fresh_pass, capsys):
        _, entries, after = run_escalation(tmp_path, waits_on=_waits(PROOF))
        fake = FakeLinear(_waiting(E, INCIDENT_RELATIONS), cards=[PROOF_CARD],
                          thread=after["posted"])
        advance, comment = _return_pass(fake, E)
        out = capsys.readouterr().out
        advance.assert_not_called()
        assert [c for c in comment.call_args_list if c.args[0] == E] == [], out
        assert reconcile.PLANNER_NAMED_WHY in out, out

    def test_without_the_route_the_same_thread_went_to_triage(self, tmp_path):
        """The 2026-12-08 run: no waits-on file, so the recheck released the
        proof and `escalate` parked it for the operator."""
        proc, entries, after = run_escalation(tmp_path, waits_on=None)
        _assert_parked_for_the_operator(proc, entries, after)


# --------------------------------------------------------------------------
# 2: a built-out In Progress epic the planner named
# --------------------------------------------------------------------------
class TestANamedBuiltOutEpic:
    def _run(self, tmp_path):
        return run_escalation(tmp_path, card=W, waits_on=_waits(B),
                              relations=BUILT_OUT_RELATIONS, cards={})

    def test_the_step_parks_the_epic_in_queued(self, tmp_path):
        proc, entries, after = self._run(tmp_path)
        _assert_held_with(proc, entries, after,
                          route_receipt(W, f"{B} (In Progress)", B))
        assert f"(planner-named: {B})" in _comments(entries)[0]

    def test_the_return_pass_and_decide_keep_it_waiting(self, tmp_path, fresh_pass,
                                                        monkeypatch, capsys):
        _, _, after = self._run(tmp_path)
        fake = FakeLinear(_waiting(W, BUILT_OUT_RELATIONS), epics=[B_BUILT_OUT],
                          thread=after["posted"])
        advance, _ = _return_pass(fake, W)
        advance.assert_not_called()

        reconcile.reset_sweep_cards()
        out = tmp_path / "decide.txt"
        monkeypatch.setattr(planning_route, "_door_wait", lambda _lops, ident: {
            "identifier": ident, "children": {"nodes": []},
            "inverseRelations": fake.waiting["inverseRelations"]})
        monkeypatch.setattr(planning_route, "_read_returned_child",
                            lambda *_a, **_k: planning_route._not_returned("not one"))
        stamp = planning_shape.shape_comment("epic", "because the plan says so")
        with patch.object(linear_ops, "gql", side_effect=fake.gql), \
                patch.object(linear_ops, "comment_bodies", return_value=[stamp]), \
                patch.object(linear_ops, "comment_timeline", side_effect=fake.timeline), \
                patch.object(linear_ops, "lane_history", return_value=[]):
            assert planning_route.main(["decide", W, "--github-output", str(out)]) == 0
        written = dict(line.split("=", 1) for line in out.read_text().splitlines() if line)
        assert written["wait"] == "true", written
        assert written["named"] == B, written


# --------------------------------------------------------------------------
# 3: the decide/wait receipt carries the marker
# --------------------------------------------------------------------------
class TestTheDecideReceipt:
    def test_the_decide_step_posts_the_planner_named_form(self, tmp_path):
        proc, entries, after = run_decide_step(
            tmp_path, waits_on=f"{PROOF} (Hand-work)", named=PROOF)
        _assert_held_with(proc, entries, after,
                          named_receipt(E, f"{PROOF} (Hand-work)", PROOF))

    def test_the_decide_step_posts_todays_text_when_named_is_empty(self, tmp_path):
        proc, entries, after = run_decide_step(
            tmp_path, waits_on="DRE-7290 (Hand-work)", named="")
        _assert_held_with(proc, entries, after,
                          todays_receipt(E, "DRE-7290 (Hand-work)"))

    def test_the_decide_step_reads_named_through_env(self):
        step = _step(WAIT_STEP)
        assert step["env"].get("NAMED") == "${{ steps.shape.outputs.named }}"
        assert "steps.shape.outputs.named" not in step["run"]
        assert ('"$EPIC" "$WAITS" --act=epic-waits-on-blocker'
                in step["run"]), "the act's anchor stays on the decide step"

    def test_the_recheck_posts_the_planner_named_form(self, tmp_path):
        """No waits-on file this run, and the thread still carries the
        planner's marker: the `wait` recheck holds DRE-9626 as named."""
        earlier = pipeline_act.receipt(
            ACT, route_receipt(E, f"{PROOF} (Hand-work)", PROOF))
        proc, entries, after = run_escalation(tmp_path, waits_on=None,
                                              posted=[earlier])
        _assert_held_with(proc, entries, after,
                          named_receipt(E, f"{PROOF} (Hand-work)", PROOF))

    def test_the_recheck_posts_todays_text_when_named_is_empty(self, tmp_path):
        relations = [{"type": "blocks", "identifier": "DRE-7290", "state": "Hand-work"}]
        proc, entries, after = run_escalation(tmp_path, waits_on=None,
                                              relations=relations, cards={})
        _assert_held_with(proc, entries, after,
                          todays_receipt(E, "DRE-7290 (Hand-work)"))


# --------------------------------------------------------------------------
# 4 + 5: everything else escalates as today
# --------------------------------------------------------------------------
class TestEverythingElseEscalatesAsToday:
    @pytest.mark.parametrize("named", [DONE_A, "DRE-9999", f"{PROOF} {DONE_B}"])
    def test_a_named_id_that_is_not_an_open_relation(self, tmp_path, named):
        proc, entries, after = run_escalation(tmp_path, waits_on=_waits(named))
        _assert_parked_for_the_operator(proc, entries, after)

    def test_a_strict_subset_of_the_open_blockers_takes_the_recheck(
            self, tmp_path, fresh_pass, capsys):
        """The planner names DRE-9626 and not DRE-9630, an ordinary open card
        that also blocks the epic. The route receipt would say the epic is
        planned once DRE-9626 is Done, and it is not — DRE-9630 still holds
        it. So the route stands aside and the recheck posts the wait it has
        always posted, naming the blocker that actually holds the epic."""
        relations = [*INCIDENT_RELATIONS, UNNAMED_RELATION]
        proc, entries, after = run_escalation(tmp_path, waits_on=_waits(PROOF),
                                              relations=relations)
        _assert_held_with(proc, entries, after,
                          todays_receipt(E, f"{UNNAMED} (Todo)"))
        assert "planner-named:" not in _comments(entries)[0]

        fake = FakeLinear(_waiting(E, relations), cards=[PROOF_CARD, UNNAMED_CARD],
                          thread=after["posted"])
        advance, comment = _return_pass(fake, E)
        out = capsys.readouterr().out
        advance.assert_not_called()
        assert [c for c in comment.call_args_list if c.args[0] == E] == [], out

    @pytest.mark.parametrize("text", [
        "not json", "[]", '{"blockers": []}', '{"blockers": "DRE-9626"}',
        '{"blockers": ["DRE-9626", "DRE-9626"]}', '{"blockers": ["dre-9626"]}',
        '{"blockers": ["DRE-9626"], "why": "x"}', '{"waits_on": ["DRE-9626"]}',
        '{"blockers": [9626]}',
    ])
    def test_a_malformed_waits_on_file(self, tmp_path, text):
        proc, entries, after = run_escalation(tmp_path, waits_on=text)
        _assert_parked_for_the_operator(proc, entries, after)

    def test_an_epic_with_children(self, tmp_path):
        proc, entries, after = run_escalation(tmp_path, waits_on=_waits(PROOF),
                                              children=["child-uuid"])
        _assert_parked_for_the_operator(proc, entries, after)

    def test_an_epic_once_in_progress(self, tmp_path):
        history = [{"createdAt": "2026-12-01T00:00:00.000Z", "fromState": None,
                    "toState": {"name": "In Progress"}}, *INCIDENT_HISTORY]
        proc, entries, after = run_escalation(tmp_path, waits_on=_waits(PROOF),
                                              history=history)
        _assert_parked_for_the_operator(proc, entries, after)

    @pytest.mark.parametrize("failing", ["relations_fail", "history_fail"])
    def test_a_failed_read(self, tmp_path, failing):
        proc, entries, after = run_escalation(tmp_path, waits_on=_waits(PROOF),
                                              **{failing: True})
        _assert_parked_for_the_operator(proc, entries, after)

    def test_no_waits_on_file_goes_to_triage(self, tmp_path):
        proc, entries, after = run_escalation(tmp_path, waits_on=None)
        _assert_parked_for_the_operator(proc, entries, after)

    def test_a_valid_choices_file_goes_to_green_light(self, tmp_path):
        proc, entries, after = run_escalation(tmp_path, waits_on=None, choices=CHOICES)
        assert proc.returncode == 0, proc.stdout + proc.stderr
        comments = _comments(entries)
        assert len(comments) == 1 and comments[0].startswith(ASKED), comments
        assert _states(entries) == [GREEN_LIGHT]

    @pytest.mark.parametrize("route", ["one-off", "roll-up"])
    def test_a_one_off_or_roll_up_never_reads_the_waits_on_file(self, tmp_path, route):
        proc, entries, after = run_escalation(tmp_path, route=route,
                                              waits_on=_waits(PROOF))
        _assert_parked_for_the_operator(proc, entries, after)
        # `escalate` reads the thread as it always has; the epic is never read.
        assert not [e for e in entries if e["op"] == "read"
                    and e["what"] in ("relations", "history", "blocker")], entries

    def test_the_roll_up_steps_never_name_the_waits_on_file(self):
        rollup = [s for s in _plan_steps() if "Roll-up" in (s.get("name") or "")]
        assert rollup
        for step in rollup:
            assert WAITS_ON_NAME not in json.dumps(step), step["name"]


# --------------------------------------------------------------------------
# the script itself
# --------------------------------------------------------------------------
def _card(relations, *, children=False, unknown=False):
    return {"identifier": E, "has_children": children, "inverseRelations": {
        "pageInfo": {"hasNextPage": unknown},
        "nodes": [{"type": r["type"], "issue": {"identifier": r["identifier"],
                                                "state": {"name": r["state"]}}}
                  for r in relations]}}


def _check(tmp_path, monkeypatch, *, text=None, card=None, history=(), unread=None):
    import planner_waits_on

    path = tmp_path / WAITS_ON_NAME
    if text is not None:
        path.write_text(text, encoding="utf-8")
    calls = []

    def read(lops, identifier):
        calls.append(identifier)
        if unread:
            raise planning_route.EpicUnread(unread)
        return card if card is not None else _card(INCIDENT_RELATIONS), list(history)

    monkeypatch.setattr(planning_route, "read_epic_for_wait", read)
    out = tmp_path / "out.txt"
    code = planner_waits_on.main(["check", E, "--waits-on-file", str(path),
                                  "--github-output", str(out)])
    written = dict(line.split("=", 1) for line in out.read_text().splitlines() if line)
    return code, written, calls


class TestTheScript:
    def test_wait_true_writes_the_four_outputs(self, tmp_path, monkeypatch):
        code, written, calls = _check(tmp_path, monkeypatch, text=_waits(PROOF))
        assert code == 0
        assert written["wait"] == "true"
        assert written["waits_on"] == f"{PROOF} (Hand-work)"
        assert written["named"] == PROOF
        assert written["reason"]
        assert calls == [E]

    def test_two_named_blockers_are_listed_in_order(self, tmp_path, monkeypatch):
        relations = [*INCIDENT_RELATIONS,
                     {"type": "blocks", "identifier": "DRE-9630", "state": "In Review"}]
        code, written, _ = _check(tmp_path, monkeypatch,
                                  text=_waits(f"DRE-9630 {PROOF}"),
                                  card=_card(relations))
        assert written["wait"] == "true"
        assert written["waits_on"] == f"{PROOF} (Hand-work), DRE-9630 (In Review)"
        assert written["named"] == f"{PROOF}, DRE-9630"

    def test_a_strict_subset_of_the_open_blockers_does_not_wait(self, tmp_path,
                                                                 monkeypatch):
        relations = [*INCIDENT_RELATIONS, UNNAMED_RELATION]
        code, written, _ = _check(tmp_path, monkeypatch, text=_waits(PROOF),
                                  card=_card(relations))
        assert code == 0 and written["wait"] == "false", written
        assert written["waits_on"] == "" and written["named"] == ""
        assert UNNAMED in written["reason"], written

    def test_a_missing_file_reads_nothing(self, tmp_path, monkeypatch):
        code, written, calls = _check(tmp_path, monkeypatch, text=None)
        assert code == 0 and written["wait"] == "false" and calls == []
        assert written["waits_on"] == "" and written["named"] == ""
        assert written["reason"]

    def test_a_malformed_file_reads_nothing(self, tmp_path, monkeypatch):
        code, written, calls = _check(tmp_path, monkeypatch, text='{"blockers": []}')
        assert code == 0 and written["wait"] == "false" and calls == []

    def test_relations_not_read_to_the_end(self, tmp_path, monkeypatch):
        code, written, _ = _check(tmp_path, monkeypatch, text=_waits(PROOF),
                                  card=_card(INCIDENT_RELATIONS, unknown=True))
        assert code == 0 and written["wait"] == "false", written

    def test_a_named_id_that_is_a_relates_relation(self, tmp_path, monkeypatch):
        relations = [{"type": "related", "identifier": PROOF, "state": "Hand-work"}]
        code, written, _ = _check(tmp_path, monkeypatch, text=_waits(PROOF),
                                  card=_card(relations))
        assert written["wait"] == "false", written

    def test_an_epic_planned_before(self, tmp_path, monkeypatch):
        code, written, _ = _check(tmp_path, monkeypatch, text=_waits(PROOF),
                                  card=_card(INCIDENT_RELATIONS, children=True))
        assert written["wait"] == "false", written
        assert "planned before" in written["reason"]

    def test_an_unread_epic(self, tmp_path, monkeypatch):
        code, written, _ = _check(tmp_path, monkeypatch, text=_waits(PROOF),
                                  unread="its lane history could not be read (x)")
        assert code == 0 and written["wait"] == "false"
        assert "its lane history could not be read (x)" in written["reason"]

    def test_it_reads_the_epic_only_through_the_seams(self):
        source = SCRIPT.read_text(encoding="utf-8")
        tree = ast.parse(source)
        assert "door_reads" not in source
        attrs = {(n.value.id, n.attr) for n in ast.walk(tree)
                 if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name)}
        assert not [a for a in attrs if a[0] in ("linear_ops", "lops")], attrs
        assert ("planning_route", "read_epic_for_wait") in attrs
        assert ("planning_route", "planned_before") in attrs
        assert ("prose_blockers", "relation_blockers") in attrs
        assert ("prose_blockers", "relations_unknown") in attrs
        names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
        assert not names & {"gql", "gql_paged", "lane_history", "card_via_door"}


# --------------------------------------------------------------------------
# the step's shape, the brief, the prompt and the documents
# --------------------------------------------------------------------------
class TestTheWiring:
    def test_the_escalation_step_has_one_comment_then_queued_pair(self):
        run = _step(ESCALATION_STEP)["run"]
        assert run.count('"$CARD" "$WAITS" --act=epic-waits-on-blocker') == 1
        assert run.count('linear_ops.py state "$CARD" "Queued"') == 1
        assert '"$EPIC" "$WAITS" --act=epic-waits-on-blocker' not in run
        assert "planner_waits_on.py check" in run
        assert run.index("planner_waits_on.py check") < run.index("planning_route.py wait")
        assert f"${{{{ runner.temp }}}}/{WAITS_ON_NAME}" in run

    def test_the_brief_says_when_to_write_the_file(self):
        text = BRIEF.read_text(encoding="utf-8")
        start = text.index("## When NOT to plan — hand-planning is an escalation (DRE-2848)")
        end = text.find("\n## ", start + 1)
        section = text[start:end if end != -1 else len(text)]
        choices_end = section.index("is parked for the operator, not put to the CEO.")
        fallback = section.index("**Your last message is the fallback reason (DRE-5564).**")
        named = section.index(f"$RUNNER_TEMP/{WAITS_ON_NAME}")
        assert choices_end < named < fallback
        paragraph = " ".join(section[choices_end:fallback].split())
        assert "blockedBy" in paragraph and "no choices file" in paragraph
        assert '{"blockers": [' in paragraph
        assert "every open formal blocker the epic has" in paragraph, (
            "a partial list is set aside, so the brief says to name them all")

    def test_the_plan_epic_prompt_names_the_path_and_points_to_the_brief(self):
        prompt = _step("Plan epic")["with"]["prompt"]
        step6 = prompt[prompt.index("6. ESCALATE"):]
        assert f"${{{{ runner.temp }}}}/{WAITS_ON_NAME}" in step6
        assert "when that section says to write it" in step6
        rollup = _step("Roll-up route — split into child epics")["with"]["prompt"]
        assert WAITS_ON_NAME not in rollup

    def test_the_choices_doc_names_the_file(self):
        assert WAITS_ON_NAME in CHOICES_DOC.read_text(encoding="utf-8")

    def test_the_standard_says_both_halves(self):
        text = CARD_QUALITY.read_text(encoding="utf-8")
        start = text.index("## Hand-planning is an escalation and nothing else (DRE-2848)")
        section = " ".join(text[start:text.index("\n## ", start + 1)].split())
        assert "DRE-10018" in section and "epic-waits" in section
        start = text.index("**When the epic behind a blocker moves (DRE-6407).**")
        paragraph = " ".join(text[start:text.index("\n\n", start)].split())
        assert "DRE-10018" in paragraph and "planner named" in paragraph
        assert "not held by a proof" in paragraph
