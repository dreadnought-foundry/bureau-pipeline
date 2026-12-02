"""DRE-9342 — a Claude run whose model call died concludes failure, not success.

On 2026-11-30 the Operator Agent, then started by a clock, died at sign-in
(run 46439820746: `"is_error": true`, then `Claude execution failed: result
is_error:true`) and every run until 3:30 PM did the same — and every one of
them concluded `success`. The model step's `continue-on-error: true` turns the
failed step green, so the run reads green from outside and `self-medic.yml`,
which watches only `conclusion == 'failure'`, never hears.

The model steps keep `continue-on-error` — the steps after them still run
their safe tail (receipts, `unread` lines) — and each job holding one ends
with a guard: an `if: always()` step, id `model_death_guard`, named `Fail the
run when a model step died`, that reads each model step's `outcome` (never its
conclusion, which `continue-on-error` makes `success`), prints

    scheduled-model-death: <workflow path> step <id> is_error — failing the run

for each that is `failure`, and exits non-zero.

Which workflows it covers comes from two sources. The scheduled-workflow
discovery of `tests/test_scheduled_claude_allowed_bots.py` (every workflow
with a `schedule:` trigger, followed into the reusable workflows it calls),
less the exclusion list, and the hand-started list below: the Operator Agent
has had no clock since DRE-9417, yet a hand-started run whose model died
concluding `success` is the same silence, and it is the file the epic's drill
and proof read the guard on.

Every test reads the LIVE workflow files; each guard's script is EXECUTED
under bash with the outcomes a runner would hand it, and the drill's two
mode steps are EXECUTED too.
"""
from __future__ import annotations

import itertools
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
TESTS = ROOT / "tests"
sys.path.insert(0, str(TESTS))

import test_scheduled_claude_allowed_bots as discovery  # noqa: E402

WORKFLOW_DIR = ".github/workflows"
ACTION = "anthropics/claude-code-action@"

GUARD_ID = "model_death_guard"
GUARD_NAME = "Fail the run when a model step died"
LINE = "scheduled-model-death: {path} step {step} is_error — failing the run"

#: Workflows the guard covers although no `schedule:` trigger reaches them,
#: each with its reason. A workflow that gains a schedule is found by the
#: discovery and leaves this list.
HAND_STARTED = {
    ".github/workflows/operator-agent.yml":
        "no schedule since DRE-9417; started by hand, and the drill's vehicle",
}

#: Workflows the discovery reaches that the guard does not cover, each with
#: its reason.
EXCLUDED = {
    ".github/workflows/model-trial.yml": "a trial's death is the trial's result",
}

#: The four files the guard is added to (the card's enumeration).
DISCOVERED_GUARDED = (
    ".github/workflows/triage-repair.yml",
    ".github/workflows/alarm-repair.yml",
    ".github/workflows/groomer.yml",
)
OPERATOR = ".github/workflows/operator-agent.yml"

#: The drill (DRE-9348 part 4): the four steps that prepare and run the
#: `decide` job's model, and the two inputs its model step signs in with.
DRILL_INPUT = "drill_dead_model"
DRILL_GATE = "steps.select.outputs.count != '0' || inputs.drill_dead_model == true"
DRILL_GATED = ("model_home", "model", "install_claude", "read")
DRILL_OAUTH = ("${{ inputs.drill_dead_model == true && 'drill-dead-model-invalid-token' || "
               "(vars.CLAUDE_AUTH_MODE == 'subscription' && secrets.CLAUDE_CODE_OAUTH_TOKEN || '') }}")
DRILL_API_KEY = ("${{ inputs.drill_dead_model != true && vars.CLAUDE_AUTH_MODE != 'subscription' "
                 "&& secrets.ANTHROPIC_API_KEY || '' }}")
#: What the credentials read before the drill, which every other step keeps.
REAL_OAUTH = "${{ vars.CLAUDE_AUTH_MODE == 'subscription' && secrets.CLAUDE_CODE_OAUTH_TOKEN || '' }}"
REAL_API_KEY = "${{ vars.CLAUDE_AUTH_MODE != 'subscription' && secrets.ANTHROPIC_API_KEY || '' }}"

APPLY_IF = ("${{ !cancelled() && needs.decide.outputs.dry_run == 'false' && "
            "needs.decide.outputs.cards != '' && needs.decide.outputs.cards != '[]' }}")
DO_IF = ("${{ !cancelled() && needs.decide.outputs.do_cards != '' && "
         "needs.decide.outputs.do_cards != '[]' }}")


def _path(name: str) -> str:
    return f"{WORKFLOW_DIR}/{name}"


def _file(path: str) -> Path:
    return ROOT / path


def _load(path: str) -> dict:
    return yaml.safe_load(_file(path).read_text(encoding="utf-8")) or {}


def _discovered() -> list[str]:
    """Every workflow a `schedule:` trigger reaches, as repo-relative paths."""
    found = []
    for scheduled in discovery.scheduled_workflows():
        for name in discovery.reachable_from(scheduled):
            if _path(name) not in found:
                found.append(_path(name))
    return found


def _guarded() -> list[str]:
    return [p for p in _discovered() + list(HAND_STARTED) if p not in EXCLUDED]


def _is_model(step: dict) -> bool:
    return str(step.get("uses") or "").startswith(ACTION)


def _model_jobs(path: str) -> list[tuple[str, dict, list[str]]]:
    """(job id, job, model step ids) for every job running a model step with
    `continue-on-error: true` — the jobs that must end with the guard."""
    jobs = []
    for job_id, job in (_load(path).get("jobs") or {}).items():
        steps = (job or {}).get("steps") or []
        models = [s for s in steps if _is_model(s)]
        if any(s.get("continue-on-error") is True for s in models):
            ids = [s.get("id") for s in models]
            assert all(ids), f"{path}:{job_id}: a model step has no id"
            jobs.append((job_id, job, ids))
    return jobs


def _guarded_jobs() -> list[tuple[str, str, dict, list[str]]]:
    return [(path, job_id, job, ids)
            for path in _guarded() for job_id, job, ids in _model_jobs(path)]


def _guard_cases():
    return [pytest.param(path, job_id, job, ids, id=f"{path}:{job_id}")
            for path, job_id, job, ids in _guarded_jobs()]


def _guard(job: dict) -> dict:
    return job["steps"][-1]


def _is_always(gate) -> bool:
    body = str(gate or "").strip()
    if body.startswith("${{") and body.endswith("}}"):
        body = body[3:-2].strip()
    return body == "always()"


_STEP_REF = re.compile(r"steps\.([A-Za-z0-9_-]+)\.([A-Za-z0-9_]+)")
_OUTCOME_ENV = re.compile(r"^\$\{\{\s*steps\.([A-Za-z0-9_-]+)\.outcome\s*\}\}$")


def _run_guard(guard: dict, outcomes: dict, tmp_path: Path) -> subprocess.CompletedProcess:
    """The guard's `run:` under `bash -e`, as the runner runs it, with each
    `${{ steps.<id>.outcome }}` env entry given the outcome named here."""
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path)}
    for key, value in (guard.get("env") or {}).items():
        match = _OUTCOME_ENV.match(str(value))
        assert match, f"guard env {key}={value!r} is not one step's outcome"
        env[key] = outcomes[match[1]]
    return subprocess.run(["bash", "-e", "-c", guard["run"]], cwd=tmp_path, env=env,
                          capture_output=True, text=True)


# --------------------------------------------------------------------------- #
# which workflows                                                              #
# --------------------------------------------------------------------------- #


class TestWhichWorkflows:
    def test_the_discovery_reaches_the_three_and_not_the_operator_agent(self):
        found = _discovered()
        for path in DISCOVERED_GUARDED:
            assert path in found, (path, found)
        assert OPERATOR not in found, found

    def test_the_hand_started_list_is_exactly_the_operator_agent_with_its_reason(self):
        assert set(HAND_STARTED) == {OPERATOR}
        for path, reason in HAND_STARTED.items():
            assert isinstance(reason, str) and reason.strip(), path
            assert path.startswith(WORKFLOW_DIR + "/"), path

    def test_every_hand_started_workflow_has_no_schedule(self):
        """A hand-started workflow that gains a schedule is the discovery's,
        and must leave the list."""
        for path in HAND_STARTED:
            assert _file(path).is_file(), path
            assert "schedule" not in discovery._on(_load(path)), path
            assert path not in _discovered(), path

    def test_the_exclusion_list_is_exactly_the_model_trial_with_its_reason(self):
        assert set(EXCLUDED) == {".github/workflows/model-trial.yml"}
        for path, reason in EXCLUDED.items():
            assert isinstance(reason, str) and reason.strip(), path
            # Excluded from something the discovery really reaches.
            assert path in _discovered(), path

    def test_the_guard_covers_the_four_files(self):
        covered = {path for path, _, _, _ in _guarded_jobs()}
        assert covered == set(DISCOVERED_GUARDED) | {OPERATOR}, covered

    def test_the_operator_agent_has_two_model_jobs(self):
        jobs = {job_id: ids for job_id, _, ids in _model_jobs(OPERATOR)}
        assert jobs == {"decide": ["read"], "do": ["plan"]}


# --------------------------------------------------------------------------- #
# the guard step                                                               #
# --------------------------------------------------------------------------- #


class TestTheGuard:
    @pytest.mark.parametrize("path,job_id,job,ids", _guard_cases())
    def test_the_job_ends_with_the_guard(self, path, job_id, job, ids):
        guard = _guard(job)
        assert guard.get("id") == GUARD_ID, (path, job_id, guard.get("name"))
        assert guard.get("name") == GUARD_NAME, (path, job_id)
        assert _is_always(guard.get("if")), (path, job_id, guard.get("if"))
        assert "run" in guard and "uses" not in guard, (path, job_id)
        assert [s.get("id") for s in job["steps"]].count(GUARD_ID) == 1, (path, job_id)

    @pytest.mark.parametrize("path,job_id,job,ids", _guard_cases())
    def test_the_guard_reads_exactly_the_jobs_model_steps(self, path, job_id, job, ids):
        guard = _guard(job)
        text = yaml.safe_dump(guard)
        refs = _STEP_REF.findall(text)
        assert {step for step, _ in refs} == set(ids), (path, job_id, refs)
        assert {field for _, field in refs} == {"outcome"}, (path, job_id, refs)

    @pytest.mark.parametrize("path,job_id,job,ids", _guard_cases())
    def test_the_guard_names_its_own_file_as_a_literal(self, path, job_id, job, ids):
        guard = _guard(job)
        text = yaml.safe_dump(guard)
        assert "github.workflow" not in text, (path, job_id)
        assert "GITHUB_WORKFLOW" not in text, (path, job_id)
        assert f"scheduled-model-death: {path} step" in guard["run"], (path, job_id)
        assert "${{" not in guard["run"], (path, job_id)

    @pytest.mark.parametrize("path,job_id,job,ids", _guard_cases())
    def test_a_dead_model_step_fails_the_job_with_its_line(self, path, job_id, job, ids,
                                                           tmp_path):
        guard = _guard(job)
        for dead in itertools.chain.from_iterable(
                itertools.combinations(ids, n) for n in range(1, len(ids) + 1)):
            outcomes = {i: ("failure" if i in dead else "success") for i in ids}
            done = _run_guard(guard, outcomes, tmp_path)
            assert done.returncode != 0, (path, job_id, dead)
            lines = [l for l in done.stdout.splitlines()
                     if l.startswith("scheduled-model-death:")]
            assert lines == [LINE.format(path=path, step=i) for i in ids if i in dead], \
                (path, job_id, done.stdout)

    @pytest.mark.parametrize("path,job_id,job,ids", _guard_cases())
    def test_a_model_step_that_succeeded_or_was_skipped_passes(self, path, job_id, job, ids,
                                                               tmp_path):
        guard = _guard(job)
        for outcome in ("success", "skipped", "cancelled", ""):
            done = _run_guard(guard, {i: outcome for i in ids}, tmp_path)
            assert done.returncode == 0, (path, job_id, outcome, done.stderr)
            assert "scheduled-model-death:" not in done.stdout, (path, job_id, outcome)

    def test_the_operator_agent_guards_read_their_own_jobs_model_step(self):
        jobs = _load(OPERATOR)["jobs"]
        decide = yaml.safe_dump(_guard(jobs["decide"]))
        do = yaml.safe_dump(_guard(jobs["do"]))
        assert set(_STEP_REF.findall(decide)) == {("read", "outcome")}
        assert set(_STEP_REF.findall(do)) == {("plan", "outcome")}
        # The `do` job's `read` is the card read, not a model step.
        assert not _is_model(next(s for s in jobs["do"]["steps"] if s.get("id") == "read"))
        for text in (decide, do):
            assert "model_home" not in text

    def test_the_groomer_guard_names_the_reusable_never_the_caller(self):
        guard = _guard(_load(".github/workflows/groomer.yml")["jobs"]["verify"])
        assert ("scheduled-model-death: .github/workflows/groomer.yml step claude"
                in guard["run"])
        for caller in ("self-groomer.yml", "groom-week.yml"):
            assert caller not in guard["run"]

    def test_the_model_steps_keep_continue_on_error(self):
        for path, job_id, job, ids in _guarded_jobs():
            for step in job["steps"]:
                if _is_model(step):
                    assert step.get("continue-on-error") is True, (path, job_id, step.get("id"))


# --------------------------------------------------------------------------- #
# the jobs after a guarded job                                                 #
# --------------------------------------------------------------------------- #


class TestTheJobsAfter:
    def test_the_operator_agents_apply_and_do_run_when_decide_failed(self):
        jobs = _load(OPERATOR)["jobs"]
        assert jobs["apply"]["if"] == APPLY_IF
        assert jobs["do"]["if"] == DO_IF

    def test_every_job_after_a_guarded_job_runs_under_not_cancelled_or_always(self):
        """A model death that fails one job never skips the jobs that act on
        its answers."""
        failures = []
        for path in _guarded():
            jobs = _load(path).get("jobs") or {}
            guarded = {job_id for job_id, _, _ in _model_jobs(path)}
            guarded |= {job_id for job_id, job in jobs.items()
                        if any(s.get("id") == GUARD_ID for s in (job or {}).get("steps") or [])}
            for job_id, job in jobs.items():
                needs = (job or {}).get("needs") or []
                needs = [needs] if isinstance(needs, str) else needs
                if guarded & set(needs):
                    gate = str(job.get("if") or "")
                    if "!cancelled()" not in gate and "always()" not in gate:
                        failures.append(f"{path}:{job_id} if={gate!r}")
        assert failures == [], failures


# --------------------------------------------------------------------------- #
# the drill input                                                              #
# --------------------------------------------------------------------------- #


def _operator_steps(job: str) -> list[dict]:
    return _load(OPERATOR)["jobs"][job]["steps"]


def _by_id(job: str, step_id: str) -> dict:
    found = [s for s in _operator_steps(job) if s.get("id") == step_id]
    assert len(found) == 1, (job, step_id)
    return found[0]


def _run_mode(step: dict, values: dict, tmp_path: Path) -> dict:
    """Run a mode step's `run:`, each env entry given the value its
    expression is mapped to here ("" when it is not), and read its outputs."""
    output = tmp_path / "github_output"
    output.write_text("")
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "GITHUB_OUTPUT": str(output)}
    for key, value in (step.get("env") or {}).items():
        env[key] = values.get(str(value), "")
    done = subprocess.run(["bash", "-e", "-c", step["run"]], cwd=tmp_path, env=env,
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return dict(l.split("=", 1) for l in output.read_text().splitlines() if "=" in l)


class TestTheDrill:
    def test_the_input_is_a_boolean_defaulting_to_false(self):
        on = discovery._on(_load(OPERATOR))
        spec = on["workflow_dispatch"]["inputs"][DRILL_INPUT]
        assert spec["type"] == "boolean"
        assert spec["default"] is False

    def test_the_four_model_steps_run_on_a_drill_with_no_card(self):
        for step_id in DRILL_GATED:
            assert _by_id("decide", step_id)["if"] == DRILL_GATE, step_id

    def test_a_drill_forces_a_dry_run(self, tmp_path):
        step = _by_id("decide", "mode")
        base = {"${{ github.event_name }}": "workflow_dispatch",
                "${{ inputs.dry_run }}": "false"}
        assert _run_mode(step, {**base, "${{ inputs.drill_dead_model }}": "false"},
                         tmp_path)["dry_run"] == "false"
        assert _run_mode(step, {**base, "${{ inputs.drill_dead_model }}": "true"},
                         tmp_path)["dry_run"] == "true"

    def test_a_drill_forces_a_do_dry_run(self, tmp_path):
        step = _by_id("decide", "do_mode")
        base = {"${{ github.event_name }}": "workflow_dispatch",
                "${{ steps.mode.outputs.dry_run }}": "false",
                "${{ inputs.do_dry_run }}": "false"}
        assert _run_mode(step, {**base, "${{ inputs.drill_dead_model }}": "false"},
                         tmp_path)["do_dry_run"] == "false"
        assert _run_mode(step, {**base, "${{ inputs.drill_dead_model }}": "true"},
                         tmp_path)["do_dry_run"] == "true"

    def test_only_the_read_steps_sign_in_inputs_carry_the_drill_credential(self):
        read = _by_id("decide", "read")
        assert read["with"]["claude_code_oauth_token"] == DRILL_OAUTH
        assert read["with"]["anthropic_api_key"] == DRILL_API_KEY
        env = read.get("env") or {}
        assert "CLAUDE_CODE_OAUTH_TOKEN" not in env
        assert "ANTHROPIC_API_KEY" not in env

    def test_the_probe_and_the_do_plan_keep_the_real_credential(self):
        model = _by_id("decide", "model")
        assert model["env"]["CLAUDE_CODE_OAUTH_TOKEN"] == REAL_OAUTH
        assert model["env"]["ANTHROPIC_API_KEY"] == REAL_API_KEY
        plan = _by_id("do", "plan")
        assert plan["with"]["claude_code_oauth_token"] == REAL_OAUTH
        assert plan["with"]["anthropic_api_key"] == REAL_API_KEY

    def test_the_drill_input_is_read_nowhere_else(self):
        allowed = {("decide", step_id, "if") for step_id in DRILL_GATED}
        allowed |= {("decide", "mode", "env"), ("decide", "do_mode", "env"),
                    ("decide", "read", "with.claude_code_oauth_token"),
                    ("decide", "read", "with.anthropic_api_key")}
        found = set()
        doc = _load(OPERATOR)
        for job_id, job in doc["jobs"].items():
            for key, value in job.items():
                if key != "steps":
                    assert "inputs.drill_dead_model" not in yaml.safe_dump(value), (job_id, key)
            for step in job.get("steps") or []:
                for key, value in step.items():
                    if key == "with":
                        for name, arg in value.items():
                            if "inputs.drill_dead_model" in str(arg):
                                found.add((job_id, step.get("id"), f"with.{name}"))
                    elif "inputs.drill_dead_model" in yaml.safe_dump(value):
                        found.add((job_id, step.get("id"), key))
        assert found == allowed, sorted(found ^ allowed)
