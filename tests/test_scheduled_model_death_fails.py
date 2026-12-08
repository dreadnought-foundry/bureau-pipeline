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
less the exclusion list, and the hand-started list below. The Operator Agent
was that list's one entry, a run with no clock since DRE-9417 whose dead model
was the same silence; DRE-9729 deleted its workflow, and its drill input with
it, so the list is empty until a hand-started workflow runs a model again.

Every test reads the LIVE workflow files; each guard's script is EXECUTED
under bash with the outcomes a runner would hand it.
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
HAND_STARTED: dict[str, str] = {}

#: Workflows the discovery reaches that the guard does not cover, each with
#: its reason.
EXCLUDED = {
    ".github/workflows/model-trial.yml": "a trial's death is the trial's result",
}

#: The files the guard covers: the card's four, less the Operator Agent's,
#: which DRE-9729 deleted.
DISCOVERED_GUARDED = (
    ".github/workflows/triage-repair.yml",
    ".github/workflows/alarm-repair.yml",
    ".github/workflows/groomer.yml",
)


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
    def test_the_discovery_reaches_the_three(self):
        found = _discovered()
        for path in DISCOVERED_GUARDED:
            assert path in found, (path, found)

    def test_the_hand_started_list_is_empty_since_the_operator_agent_left(self):
        """DRE-9729 deleted the Operator Agent's workflow, the list's one
        entry, and no workflow is named in its place."""
        assert HAND_STARTED == {}
        assert not list((ROOT / WORKFLOW_DIR).glob("operator-agent.*"))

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

    def test_the_guard_covers_the_three_files(self):
        covered = {path for path, _, _, _ in _guarded_jobs()}
        assert covered == set(DISCOVERED_GUARDED), covered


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
