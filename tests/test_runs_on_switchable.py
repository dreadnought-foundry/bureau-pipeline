"""Every job declares where it runs, and the three retired runner chains
(DRE-3350, DRE-3887, DRE-4846, retired by DRE-10979).

Until DRE-10979 every reusable job read the CALLER's per-repository
variables — `BUREAU_RUNS_ON` (the long chain), `BUREAU_SHORT_RUNS_ON` in
front of it (the short lane) and `BUREAU_CI_RUNS_ON` in front of it (the
build lane) — and fell back to `["ubuntu-latest"]` when none was set. On a
private repository that fallback is GitHub's paid runner, and on 2026-12-15,
with the organizations' budgets at $0, such a job was refused. Since
DRE-10979 every `runs-on:` line is the LIGHT or the HEAVY expression of the
epic's contract, which reads the organization's `BUREAU_RUNNER_SWITCH` and
the repository's visibility and never a per-repository variable —
`tests/test_runner_order.py` pins that, job by job, and evaluates it.

The three chains stay named here, byte for byte as the workflows wrote them,
because the retry rule still reads them (`runner_service.CHAINS`,
`tests/test_runner_service.py`): a retry path reads a run's workflow file at
the run's own head commit, so a re-run of a run started before DRE-10979
reads a chain. No workflow under `.github/workflows/` may write one again.
"""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

WORKFLOWS = Path(__file__).resolve().parent.parent / ".github" / "workflows"

#: The retired long chain.
SWITCHABLE = "${{ fromJSON(vars.BUREAU_RUNS_ON || '[\"ubuntu-latest\"]') }}"
#: The retired short lane: the same chain with one more variable in front.
SHORT_SWITCHABLE = (
    "${{ fromJSON(vars.BUREAU_SHORT_RUNS_ON || vars.BUREAU_RUNS_ON"
    " || '[\"ubuntu-latest\"]') }}"
)
#: The retired build lane: the same chain with the product's CI variable in
#: front.
BUILD_SWITCHABLE = (
    "${{ fromJSON(vars.BUREAU_CI_RUNS_ON || vars.BUREAU_RUNS_ON"
    " || '[\"ubuntu-latest\"]') }}"
)
RETIRED_CHAINS = (SWITCHABLE, SHORT_SWITCHABLE, BUILD_SWITCHABLE)


def _load(path: Path) -> dict:
    return yaml.safe_load(path.read_text())


def _triggers(doc: dict) -> dict:
    # PyYAML parses a bare `on:` key as the boolean True.
    on = doc.get("on", doc.get(True))
    if isinstance(on, list):
        return {k: None for k in on}
    if isinstance(on, str):
        return {on: None}
    return on or {}


def _is_reusable(doc: dict) -> bool:
    return "workflow_call" in _triggers(doc)


def _runner_jobs(doc: dict):
    """(job_id, runs-on) for every job that runs on a runner — a job that
    `uses:` another workflow has no runner of its own and is skipped."""
    for job_id, job in (doc.get("jobs") or {}).items():
        if "uses" in job:
            continue
        yield job_id, job.get("runs-on")


def _workflow_files() -> list[Path]:
    return sorted(WORKFLOWS.glob("*.yml"))


@pytest.mark.parametrize("path", _workflow_files(), ids=lambda p: p.name)
def test_every_runner_job_declares_where_it_runs(path: Path) -> None:
    doc = _load(path)
    for job_id, runs_on in _runner_jobs(doc):
        assert runs_on is not None, f"{path.name}:{job_id} has no runs-on"


@pytest.mark.parametrize("path", _workflow_files(), ids=lambda p: p.name)
def test_no_job_writes_a_retired_chain(path: Path) -> None:
    wrong = [job_id for job_id, runs_on in _runner_jobs(_load(path))
             if runs_on in RETIRED_CHAINS]
    assert not wrong, (
        f"{path.name}: {wrong} still read a per-repository runner chain; every "
        f"job reads the LIGHT or the HEAVY line (tests/test_runner_order.py)")


def test_the_reusable_set_is_the_one_the_card_names() -> None:
    """The reusables the fleet calls. A reusable that stopped being
    `workflow_call` would drop out of the fleet's runner rule unnoticed."""
    reusable = {p.name for p in _workflow_files() if _is_reusable(_load(p))}
    expected = {
        "agent-fix.yml", "agent-task.yml", "groomer.yml", "linear-sync.yml",
        "medic.yml", "merge-gate.yml", "plan.yml", "qa-review.yml", "reconcile.yml",
        "red-main-repair.yml", "release-train.yml", "verify.yml",
    }
    assert expected <= reusable, sorted(expected - reusable)
