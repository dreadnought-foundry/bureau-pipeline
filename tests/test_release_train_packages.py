"""Releases install their packages fresh.

The step that runs a surface's release script gives pip and npm a folder of its own, under the
runner's temporary folder, which GitHub empties for every job. The release script gets both, and
so does the script that goes back to an earlier release: it runs in the same step.

Run: python3 -m pytest tests/test_release_train_packages.py -v
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import release_train  # noqa: E402

WORKFLOW = ROOT / ".github" / "workflows" / "release-train.yml"
NAMES = ("PIP_CACHE_DIR", "npm_config_cache")
#: As a runner may already have them, before the step's own values are laid over.
BEFORE = {"PIP_CACHE_DIR": "/elsewhere/pip", "npm_config_cache": "/elsewhere/npm",
          "RUNNER_TEMP": "/runner/temp"}


def _step_env() -> dict:
    jobs = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]
    [step] = [step for job in jobs.values() for step in job.get("steps") or []
              if step.get("name") == "Run the surface"]
    return step["env"]


@pytest.mark.parametrize("name", NAMES)
def test_the_step_gives_each_a_folder_of_its_own(name):
    value = _step_env().get(name) or ""
    assert value.startswith("${{ runner.temp }}/"), f"{name} is {value!r}"
    assert not value.startswith("/cache")


def test_the_two_never_share_a_folder():
    assert len({_step_env()[name] for name in NAMES}) == 2


@pytest.mark.parametrize("handed", [
    lambda env: release_train.script_env(env, sha="a" * 40, surface_name="app"),
    lambda env: release_train.rollback_env(env, version="v1", surface_name="app"),
], ids=["a-release", "going-back"])
def test_the_script_is_handed_both(handed):
    step = {name: str(value).replace("${{ runner.temp }}", BEFORE["RUNNER_TEMP"])
            for name, value in _step_env().items() if name in NAMES}
    got = handed({**BEFORE, **step})
    for name in NAMES:
        assert got[name].startswith("/runner/temp/"), f"{name} is {got[name]!r}"
