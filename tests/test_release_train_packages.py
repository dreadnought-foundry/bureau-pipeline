"""Releases install their packages fresh.

Each step that runs a surface's release script, the train's and the infrastructure deploy's, gives pip and npm a folder of its own, under the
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

WORKFLOWS = ROOT / ".github" / "workflows"
#: Each workflow that runs a release script, and the step that does.
STEPS = [("release-train.yml", "Run the surface"), ("infra-deploy.yml", "Deploy the surface")]
NAMES = ("PIP_CACHE_DIR", "npm_config_cache")
#: As a runner may already have them, before the step's own values are laid over.
BEFORE = {"PIP_CACHE_DIR": "/elsewhere/pip", "npm_config_cache": "/elsewhere/npm",
          "RUNNER_TEMP": "/runner/temp"}


@pytest.fixture(params=STEPS, ids=["the-train", "an-infrastructure-deploy"])
def step_env(request) -> dict:
    workflow, name = request.param
    jobs = yaml.safe_load((WORKFLOWS / workflow).read_text(encoding="utf-8"))["jobs"]
    [step] = [step for job in jobs.values() for step in job.get("steps") or []
              if step.get("name") == name]
    return step["env"]


@pytest.mark.parametrize("name", NAMES)
def test_the_step_gives_each_a_folder_of_its_own(step_env, name):
    value = step_env.get(name) or ""
    assert value.startswith("${{ runner.temp }}/"), f"{name} is {value!r}"
    assert not value.startswith("/cache")


def test_the_two_never_share_a_folder(step_env):
    assert len({step_env.get(name) for name in NAMES}) == 2


@pytest.mark.parametrize("handed", [
    lambda env: release_train.script_env(env, sha="a" * 40, surface_name="app"),
    lambda env: release_train.rollback_env(env, version="v1", surface_name="app"),
], ids=["a-release", "going-back"])
def test_the_script_is_handed_both(step_env, handed):
    step = {name: str(value).replace("${{ runner.temp }}", BEFORE["RUNNER_TEMP"])
            for name, value in step_env.items() if name in NAMES}
    got = handed({**BEFORE, **step})
    for name in NAMES:
        assert got[name].startswith("/runner/temp/"), f"{name} is {got[name]!r}"
