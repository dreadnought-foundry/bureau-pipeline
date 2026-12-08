"""RED-first tests: the sweep arms a switch in a job of its own (DRE-9720).

`switch_reason.py arm` turns a switch on after its counted clean shadow runs
(epic DRE-9716). The variable write must never share a job with a model
credential, so the arming runs in `reconcile.yml`'s `arm` job, beside `sweep`
and apart from it: the `sweep` job's `Sweep` step holds
`CLAUDE_CODE_OAUTH_TOKEN` for its one-token promotion probe (DRE-9341).

WHAT THESE TESTS PIN, read off the workflow file:

  * an `arm` job with no `needs:`, an `if:` that runs on every full pass and
    never reads `steps.sweep.outcome`, the `reconcile-arm` concurrency group
    with `cancel-in-progress: false`, the `sweep` job's `runs-on`, ten minutes;
  * a checkout of the calling repository before the step (the `runs_of` file
    test reads it) and the pipeline's under `.bureau-pipeline`;
  * one `Arm the switches` step running `switch_reason.py arm`, with no
    `continue-on-error`, whose env carries the App token, the runs token, the
    grant read's App key and the read door's variables, each equal to the
    `Read the switches` step's, and no `BUREAU_READ_LINES_FILE`;
  * no `permissions:` on the job, no Claude or Anthropic credential or action
    in it, and no `switch_reason.py arm` or `gh variable set` in `sweep`.

Run: cd bureau-pipeline && python3 -m pytest tests/test_switch_arm_job.py -v
"""
from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = ROOT / ".github" / "workflows" / "reconcile.yml"
DOOR_KEYS = ("LINEAR_API_KEY", "LINEAR_API_KEY_FALLBACK", "BUREAU_READ",
             "BUREAU_READ_URL", "BUREAU_READ_AUDIENCE", "BUREAU_PIPELINE_REF")
MODEL = re.compile(r"anthropic|claude|ANTHROPIC_API_KEY|CLAUDE_CODE_OAUTH_TOKEN",
                   re.IGNORECASE)


def _jobs() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]


def _arm() -> dict:
    jobs = _jobs()
    assert "arm" in jobs, "reconcile.yml has no `arm` job"
    return jobs["arm"]


def _step(job: dict, name: str) -> dict:
    found = [s for s in job["steps"] if s.get("name") == name]
    assert len(found) == 1, f"{name!r} is not one step of the job"
    return found[0]


def _arm_step() -> dict:
    return _step(_arm(), "Arm the switches")


def test_the_arm_job_stands_apart_from_the_sweep():
    job = _arm()
    assert "needs" not in job
    assert "steps.sweep.outcome" not in str(job.get("if", ""))
    assert "inputs.sweep_reason == ''" in str(job["if"])
    assert job["concurrency"] == {"group": "reconcile-arm", "cancel-in-progress": False}
    assert job["runs-on"] == _jobs()["sweep"]["runs-on"]
    assert job["timeout-minutes"] == 10


def test_the_arm_job_declares_no_permissions():
    assert "permissions" not in _arm()


def test_it_checks_out_the_caller_and_the_pipeline_before_the_step():
    steps = _arm()["steps"]
    names = [s.get("name") for s in steps]
    at = names.index("Arm the switches")
    checkouts = [s for s in steps[:at] if str(s.get("uses", "")).startswith("actions/checkout@")]
    assert len(checkouts) == 2
    caller, pipeline = checkouts
    # The caller's checkout: no repository named, so `github.repository`.
    assert "repository" not in (caller.get("with") or {})
    assert pipeline["with"]["repository"] == "dreadnought-foundry/bureau-pipeline"
    assert pipeline["with"]["path"] == ".bureau-pipeline"
    assert steps.index(caller) < steps.index(pipeline)


def test_it_mints_the_bureau_app_token():
    mints = [s for s in _arm()["steps"]
             if str(s.get("uses", "")).startswith("actions/create-github-app-token@")]
    assert len(mints) == 1
    assert mints[0]["with"]["app-id"] == "${{ secrets.BUREAU_APP_ID }}"
    assert mints[0]["with"]["private-key"] == "${{ secrets.BUREAU_APP_PRIVATE_KEY }}"
    assert _arm_step()["env"]["GH_TOKEN"] == f"${{{{ steps.{mints[0]['id']}.outputs.token }}}}"


def test_the_step_runs_arm_and_never_continues_on_error():
    step = _arm_step()
    assert "python3 .bureau-pipeline/scripts/switch_reason.py arm" in step["run"]
    assert "continue-on-error" not in step


def test_the_step_holds_the_tokens_it_needs():
    env = _arm_step()["env"]
    assert env["GH_RUNS_TOKEN"] == "${{ github.token }}"
    assert env["BUREAU_APP_ID"] == "${{ secrets.BUREAU_APP_ID }}"
    assert env["BUREAU_APP_PRIVATE_KEY"] == "${{ secrets.BUREAU_APP_PRIVATE_KEY }}"
    assert env["REPO"] == "${{ github.repository }}"


def test_the_door_variables_equal_the_read_the_switches_step():
    env = _arm_step()["env"]
    read = _step(_jobs()["sweep"], "Read the switches")["env"]
    for key in DOOR_KEYS:
        assert env[key] == read[key], key
    assert "BUREAU_READ_LINES_FILE" not in env


def test_no_step_of_the_arm_job_holds_a_model_credential():
    for step in _arm()["steps"]:
        text = yaml.safe_dump(step)
        assert not MODEL.search(text), step.get("name") or step.get("uses")
    assert not MODEL.search(yaml.safe_dump(_arm().get("env") or {}))


def test_no_step_of_the_sweep_job_arms():
    for step in _jobs()["sweep"]["steps"]:
        run = str(step.get("run", ""))
        assert "switch_reason.py arm" not in run, step.get("name")
        assert "gh variable set" not in run, step.get("name")


def test_the_model_check_would_see_a_credential():
    # The check above is not vacuous: the sweep job does hold one.
    texts = [yaml.safe_dump(s) for s in _jobs()["sweep"]["steps"]]
    assert any(MODEL.search(t) for t in texts)
