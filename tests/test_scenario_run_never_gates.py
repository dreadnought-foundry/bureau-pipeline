"""A scenario run is a record: no gate waits on it and no fix run is sent for
it (DRE-15422).

The gate, the release train and the anchor of the new-test rule look past it by
the workflow FILE GitHub records on the run, never by a check's name
(DRE-1994). The fix side sees only a check's name and looks past it by that.
Every product, person and card here is made up.
"""

from __future__ import annotations

import ast
import json
import os
import re
import sys
from pathlib import Path
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/test")
os.environ.setdefault("GH_TOKEN", "test")

import canceled_check  # noqa: E402
import fix_exit  # noqa: E402
import merge_gate  # noqa: E402
import proof_dispatch  # noqa: E402
import red_checks_note  # noqa: E402
import release_train  # noqa: E402
import runner_lost  # noqa: E402
import scenario_record  # noqa: E402
import stale_merge_ref  # noqa: E402
import test_approved_but_red_starvation as starvation  # noqa: E402
import test_fix_blocked_cause as blocked  # noqa: E402
import test_proof_dispatch as proofs  # noqa: E402

PATH = ".github/workflows/scenario-run.yml"
ELSEWHERE = ".github/workflows/scenario-run-tests.yml"
NAME = "call / scenario-run"

#: How a scenario run can stand on a head: (status, conclusion).
STATES = {"queued": ("queued", None), "running": ("in_progress", None),
          "red": ("completed", "failure"), "canceled": ("completed", "cancelled")}
RED = ("failure", "timed_out", "cancelled")


def _head(path, status, conclusion, *, with_check=True):
    """One green CI run on a head, and a later run at `path` beside it."""
    runs = [
        {"id": 1, "check_suite_id": 11, "path": ".github/workflows/ci.yml", "name": "CI",
         "event": "pull_request", "status": "completed", "conclusion": "success",
         "created_at": "2027-01-01T10:00:00Z"},
        {"id": 2, "check_suite_id": 22, "path": path, "name": "Scenario run",
         "event": "pull_request", "status": status, "conclusion": conclusion,
         "created_at": "2027-01-01T11:00:00Z"},
    ]
    checks = [{"id": 101, "name": "tests", "status": "completed", "conclusion": "success",
               "check_suite": {"id": 11}}]
    if with_check:
        checks.append({"id": 102, "name": NAME, "status": status, "conclusion": conclusion,
                       "check_suite": {"id": 22}})
    return checks, runs


@pytest.mark.parametrize("state", STATES)
@pytest.mark.parametrize("with_check", [True, False])
def test_the_gate_neither_waits_on_it_nor_fails(state, with_check):
    checks, runs = _head(PATH, *STATES[state], with_check=with_check)
    assert merge_gate.precheck(checks, runs) is None


@pytest.mark.parametrize("state", STATES)
def test_the_same_run_at_another_path_still_holds_the_gate(state):
    checks, runs = _head(ELSEWHERE, *STATES[state])
    assert merge_gate.precheck(checks, runs).action == "wait"


@pytest.mark.parametrize("state", STATES)
def test_it_never_moves_the_last_test_run(state):
    assert merge_gate.last_test_run(_head(PATH, *STATES[state])[1])["id"] == 1
    assert merge_gate.last_test_run(_head(ELSEWHERE, *STATES[state])[1])["id"] == 2


@pytest.mark.parametrize("state", STATES)
def test_the_release_train_ignores_it(state):
    read = release_train.read_checks(*_head(PATH, *STATES[state]))
    assert read.state == "green"
    assert release_train.read_checks(*_head(ELSEWHERE, *STATES[state])).state != "green"


def test_a_lost_machine_reader_does_not_count_it_as_ci():
    run = {"event": "pull_request", "path": PATH}
    assert not runner_lost.is_ci_run(run)
    assert runner_lost.is_ci_run({**run, "path": ELSEWHERE})


# -- the fix side -----------------------------------------------------------

def _check(name, conclusion, run_id=7):
    return {"id": hash(name) % 9999, "name": name, "status": "completed",
            "conclusion": conclusion, "completed_at": "2027-01-01T10:00:00Z",
            "details_url": f"https://github.com/example-org/teashop/actions/runs/{run_id}/job/1"}


CI = _check("tests", "failure", run_id=8)


@pytest.mark.parametrize("conclusion", RED)
@pytest.mark.parametrize("beside", [[], [CI]])
def test_the_fix_side_leaves_it_out_and_reads_ci_as_before(conclusion, beside):
    checks = [_check(NAME, conclusion), *beside]
    split = canceled_check.split(checks)
    assert [c["name"] for c in split.red] == [c["name"] for c in beside]
    assert split.unknown == {}
    assert stale_merge_ref.failing_set(checks) == [c["name"] for c in beside]
    listed = red_checks_note.entries(checks, "", "example-org/teashop",
                                     lambda repo, job: "no failing test here")
    assert [name for name, *_ in listed] == [c["name"] for c in beside]


@pytest.mark.parametrize("name,left_out", [
    ("scenario-run", True), (NAME, True), ("start the sandbox / scenario-run", True),
    ("scenario-run tests", False), ("my-scenario-run", False),
    ("call/scenario-run", False), ("scenario-run / call", False)])
def test_only_the_runs_own_name_is_left_out(name, left_out):
    check = _check(name, "failure")
    assert canceled_check.is_review(check) is left_out
    assert (canceled_check.split([check]).red == ()) is left_out
    assert (stale_merge_ref.failing_set([check]) == []) is left_out


def test_both_readers_take_the_name_from_one_constant(monkeypatch):
    assert canceled_check.RECORD_ONLY_JOB == "scenario-run"
    monkeypatch.setattr(canceled_check, "RECORD_ONLY_JOB", "tea-tasting")
    check = _check("call / tea-tasting", "failure")
    assert canceled_check.is_review(check)
    assert stale_merge_ref.failing_set([check]) == []


def _sweep(*checks):
    payload = json.dumps([{"total_count": len(checks), "check_runs": list(checks)}])
    # A read token in the environment would send the sweep's reads past the stand-in.
    with mock.patch.dict(os.environ):
        os.environ.pop("GH_READ_TOKEN", None)
        swept = starvation._Pass([starvation._pr_912()], check_runs=lambda sha: payload)
    assert any("/check-runs" in str(call) for call in swept.gh_calls)
    return swept


@pytest.mark.parametrize("conclusion", RED)
def test_the_sweep_sends_no_fix_agent_and_re_runs_nothing(conclusion):
    swept = _sweep(_check(NAME, conclusion))
    assert swept.dispatches == [] and swept.notes == []
    assert not [c for c in swept.gh_calls if c[:2] == ("run", "rerun")]


@pytest.mark.parametrize("conclusion", RED)
def test_a_red_ci_check_beside_it_still_gets_its_fix_agent(conclusion):
    swept = _sweep(_check(NAME, conclusion), CI)
    assert swept.dispatched_prs() == ["pr_number=912"]


# -- a proof record's pull request -------------------------------------------

def _node(check):
    """The same check as `gh pr view --json statusCheckRollup` spells it."""
    return {"__typename": "CheckRun", "name": check["name"], "status": "COMPLETED",
            "conclusion": check["conclusion"].upper(), "detailsUrl": check["details_url"]}


@pytest.mark.parametrize("conclusion", RED)
@pytest.mark.parametrize("shape", [dict, _node], ids=["check-run", "rollup"])
def test_a_proof_record_is_not_red_on_it(conclusion, shape):
    pr = {"headRefName": "agent/DRE-90001-proof-record", "headRefOid": "a" * 40,
          "comments": []}
    run = shape(_check(NAME, conclusion))
    assert proof_dispatch.record_red_checks(pr, [run]) == []
    assert proof_dispatch.record_red_checks(pr, [run, shape(CI)]) == ["tests"]


@pytest.mark.parametrize("name,held", [(NAME, False), ("tests", True)])
def test_a_proof_re_run_is_not_left_to_a_fix_agent_nobody_sends(
        monkeypatch, capsys, name, held):
    """With only the scenario run red, the dispatcher goes on as at a green
    head; a red CI check is still the fix agent's."""
    pr = proofs._red(proofs.record(proofs.verdict("APPROVE", 100)), **{name: "failure"})
    proofs._gate_pass(monkeypatch, thread=proofs._sent_back(), pr=pr)
    lines = proofs._about(proofs._lines(capsys), "DRE-5930")
    assert any("the fix agent has it" in line for line in lines) is held, lines
    assert any("no decline note" in line for line in lines) is not held, lines


@pytest.mark.parametrize("conclusion", ["failure", "timed_out"])
def test_a_stopped_fix_run_never_says_it_blocks(conclusion):
    thread = [blocked.rest(blocked.QA, blocked.critic("APPROVE", blocked.PRE_SHA))]

    def cause(*runs):
        return fix_exit.blocked_cause(thread, blocked.PRE_SHA, blocked.checks(*runs))

    assert cause((NAME, conclusion)) == cause(("tests", "success"))
    assert cause((NAME, conclusion), ("tests", "failure")) == cause(("tests", "failure"))


# -- no result can become a gate --------------------------------------------

def test_the_shell_list_is_the_gates_list():
    shell = (ROOT / "scripts/evaluate_and_merge.sh").read_text(encoding="utf-8")
    (spelled,) = re.findall(r'^REVIEW_WORKFLOWS="([^"]*)"$', shell, re.M)
    assert tuple(spelled.split(",")) == merge_gate.DEFAULT_REVIEW_WORKFLOWS
    assert PATH in merge_gate.DEFAULT_REVIEW_WORKFLOWS


@pytest.mark.parametrize("name", ["merge_gate.py", "evaluate_and_merge.sh",
                                  "release_train.py", "reconcile.py"])
def test_nothing_that_decides_a_merge_or_a_release_reads_the_record(name):
    text = (ROOT / "scripts" / name).read_text(encoding="utf-8")
    assert "scenario_record" not in text
    assert scenario_record.MARK not in text
    assert "scenario-run:" not in text
    if name.endswith(".py"):
        imported = {alias.name for node in ast.walk(ast.parse(text))
                    if isinstance(node, (ast.Import, ast.ImportFrom)) for alias in node.names}
        assert "scenario_record" not in imported
