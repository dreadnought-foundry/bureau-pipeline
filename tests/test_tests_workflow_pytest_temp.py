"""bureau-pipeline's own pytest jobs keep pytest's temp folder in memory
(DRE-10850).

The shared action `.github/actions/pytest-temp-in-memory` (DRE-10849) points
pytest's temporary folder at `/dev/shm/pytest-temp` on a runner with a usable
in-memory disk, and changes nothing elsewhere. bureau-pipeline is its own
canary, so its two jobs in `tests.yml` whose steps run pytest call it first,
by the local path, before four other repos call it from `@stable`.

Three things hold here:

  * EACH PYTEST JOB CALLS THE ACTION. `unit` (every part) and
    `acts-consumers` each carry a step named `Keep pytest's temp folder in
    memory` that uses `./.github/actions/pytest-temp-in-memory`.
  * IT RUNS BETWEEN PYTHON AND PYTEST. The step comes after the job's Python
    setup and before the step that runs pytest, and it runs whenever that
    pytest step runs: an `if:` on the pytest step is on this step too.
  * NOTHING ELSE CHANGES. The step passes nothing (no `with:`, no `env:`,
    no `run:`), the action exports `PYTEST_DEBUG_TEMPROOT` and no variable
    that adds pytest arguments, and every pytest command line in both jobs is
    byte-identical to the one `main` carried before this card.

Run: cd bureau-pipeline && python3 -m pytest tests/test_tests_workflow_pytest_temp.py -v
"""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
TESTS_WF = ROOT / ".github" / "workflows" / "tests.yml"
ACTION_SCRIPT = ROOT / ".github" / "actions" / "pytest-temp-in-memory" / "pytest_temp.py"

STEP_NAME = "Keep pytest's temp folder in memory"
STEP_USES = "./.github/actions/pytest-temp-in-memory"
SETUP_PYTHON_USES = "./.github/actions/setup-python-cached"

#: The jobs whose steps run pytest.
JOBS = ("unit", "acts-consumers")

#: Every pytest step's `run:` in those jobs, as `main` carried it before
#: DRE-10850 (812d614e) — a snapshot, so a change to any of them is a change
#: this test sees.
PYTEST_RUNS = {
    "unit": {
        "Unit tests": (
            'mapfile -t FILES < "$RUNNER_TEMP/unit-part-files.txt"\n'
            'python3 -m pytest -v "${FILES[@]}"\n'
        ),
    },
    "acts-consumers": {
        "Every declared act is known to the console": (
            "python3 -m pytest tests/test_pipeline_acts_consumers.py -v -rs \\\n"
            "  --junit-xml=/tmp/acts-consumers.xml\n"
        ),
    },
}

#: Environment variables pytest reads its arguments from.
ARGUMENT_VARS = ("PYTEST_ADDOPTS", "PYTEST_PLUGINS")


def _steps(job: str) -> list[dict]:
    doc = yaml.safe_load(TESTS_WF.read_text(encoding="utf-8"))
    return doc["jobs"][job]["steps"]


def _runs_pytest(step: dict) -> bool:
    return "pytest" in str(step.get("run", ""))


def _index(steps: list[dict], pred) -> int:
    for i, step in enumerate(steps):
        if pred(step):
            return i
    raise AssertionError("no such step")


@pytest.mark.parametrize("job", JOBS)
def test_the_job_calls_the_action_by_its_local_path(job):
    steps = _steps(job)
    named = [s for s in steps if s.get("name") == STEP_NAME]
    assert len(named) == 1, f"{job}: want one step named {STEP_NAME!r}, got {len(named)}"
    assert named[0].get("uses") == STEP_USES, named[0]
    # Nothing else in the job calls the action under another name: the jobs
    # API reports a composite action under its caller's name, and the proof
    # quotes the line from that step.
    callers = [s for s in steps if s.get("uses") == STEP_USES]
    assert callers == named, callers


@pytest.mark.parametrize("job", JOBS)
def test_the_step_sits_after_python_and_before_pytest(job):
    steps = _steps(job)
    at = _index(steps, lambda s: s.get("name") == STEP_NAME)
    python = _index(steps, lambda s: s.get("uses") == SETUP_PYTHON_USES)
    pytest_steps = [i for i, s in enumerate(steps) if _runs_pytest(s)]
    assert pytest_steps, f"{job}: no step runs pytest"
    assert python < at < min(pytest_steps), (
        f"{job}: python setup at {python}, {STEP_NAME!r} at {at}, "
        f"pytest at {pytest_steps}"
    )


@pytest.mark.parametrize("job", JOBS)
def test_the_step_runs_whenever_the_pytest_step_does(job):
    steps = _steps(job)
    step = steps[_index(steps, lambda s: s.get("name") == STEP_NAME)]
    for s in steps:
        if _runs_pytest(s):
            assert step.get("if") == s.get("if"), (step.get("if"), s.get("if"))


@pytest.mark.parametrize("job", JOBS)
def test_the_step_passes_nothing(job):
    steps = _steps(job)
    step = steps[_index(steps, lambda s: s.get("name") == STEP_NAME)]
    assert set(step) <= {"name", "uses", "if"}, sorted(step)


@pytest.mark.parametrize("job", JOBS)
def test_every_pytest_command_line_is_mains(job):
    runs = {s.get("name"): s["run"] for s in _steps(job) if _runs_pytest(s)}
    assert runs == PYTEST_RUNS[job]


def test_the_action_exports_no_pytest_arguments():
    text = ACTION_SCRIPT.read_text(encoding="utf-8")
    assert "PYTEST_DEBUG_TEMPROOT" in text
    for var in ARGUMENT_VARS:
        assert var not in text, f"the action names {var}, which adds pytest arguments"
