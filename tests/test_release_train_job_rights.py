"""The waiting and planning jobs ask only for the rights they use.

GitHub lets a called job lower the rights its caller granted and never raise
them: one job asking for more than the caller's stub grants stops the WHOLE run
at startup, whatever that job's `if:` says. So this file holds two things:

* each job asks for exactly what it uses. `wait` checks out two repositories
  and sleeps. `plan` reads the code and the checks, starts a later run
  (`actions: write`) and records its decision (`deployments: write`). Only
  `release` declares nothing, so it alone holds everything the stub grants;
* no caller grants less than a job asks for. The callers' stubs are read from a
  saved list, `tests/fixtures/release-train-callers.json`, because this
  repository's checks can't read the callers. The list says how it is renewed.

What this can't show: that GitHub starts the run. That is read on each caller's
first run after `stable` has moved.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import bureau_read  # noqa: E402
import release_train  # noqa: E402

WORKFLOW = ROOT / ".github" / "workflows" / "release-train.yml"
SAVED = json.loads((ROOT / "tests" / "fixtures" / "release-train-callers.json").read_text(encoding="utf-8"))
LEVEL = {"none": 0, "read": 1, "write": 2}

WAIT = {"contents": "read"}
PLAN = {"contents": "read", "checks": "read", "actions": "write", "deployments": "write"}


def _doc() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def _more_than_granted(jobs: dict, granted: dict) -> list[str]:
    """Every right a job asks for above what its caller grants."""
    return [f"{name} asks for {scope}: {level}, granted: {granted.get(scope, 'none')}"
            for name, job in jobs.items()
            for scope, level in (job.get("permissions") or {}).items()
            if LEVEL[level] > LEVEL[granted.get(scope, "none")]]


def test_each_job_asks_for_what_it_uses():
    jobs = _doc()["jobs"]
    assert jobs["wait"].get("permissions") == WAIT
    assert jobs["plan"].get("permissions") == PLAN


def test_every_job_but_release_names_its_own_rights():
    """A job without a block of its own holds everything the caller grants.
    `release` works that way. Every other job, a later one included, names the
    rights it uses."""
    doc = _doc()
    assert "permissions" not in doc
    assert "permissions" not in doc["jobs"]["release"]
    for name, job in doc["jobs"].items():
        if name == "release":
            continue
        asked = job.get("permissions")
        assert isinstance(asked, dict), f"{name} names no rights of its own"
        assert "id-token" not in asked, name


def test_no_step_of_the_two_jobs_needs_another_right():
    """Neither job has a step, or turns on a read, that needs more than its list."""
    doc = _doc()
    for name in ("wait", "plan"):
        text = json.dumps(doc["jobs"][name])
        assert "configure-aws-credentials" not in text and bureau_read.MODE_ENV not in text, name
    assert bureau_read.MODE_ENV not in json.dumps(doc.get("env", {}))


@pytest.mark.parametrize("caller", SAVED["callers"])
def test_no_job_asks_for_more_than_its_caller_grants(caller):
    more = _more_than_granted(_doc()["jobs"], SAVED["callers"][caller])
    if caller in SAVED["exceptions"]:
        assert more, f"{caller} grants enough now: take it off the exceptions"
    else:
        assert not more, f"{caller}: {more}"


def test_a_new_project_grants_enough():
    assert not _more_than_granted(_doc()["jobs"], SAVED["new_projects"]["grants"])


def test_a_caller_that_grants_reading_only_is_found():
    """The comparison bites: this is a stub from before the re-arm."""
    reading = {"contents": "read", "checks": "read", "actions": "read",
               "deployments": "read"}
    assert _more_than_granted(_doc()["jobs"], reading) == [
        "plan asks for actions: write, granted: read",
        "plan asks for deployments: write, granted: read"]


def test_the_page_shows_and_says_what_a_caller_must_grant():
    """docs/release-train.md is rendered from the script; another test holds
    the two equal."""
    page = release_train.render_markdown()
    (stub,) = [yaml.safe_load(block) for block in re.findall(r"```yaml\n(.*?)```", page, re.S)
               if "permissions:" in block]
    assert stub["permissions"] == PLAN
    assert page.count("has no train at all") == 2
    assert "on every run, and the tag stays" not in page


def test_the_only_exception_is_helm_and_it_says_when_it_ends():
    exceptions = SAVED["exceptions"]
    assert set(exceptions) <= {"dreadnought-foundry/helm"}
    for caller, entry in exceptions.items():
        assert caller in SAVED["callers"]
        assert entry["reason"].strip() and entry["ends_with"] == "DRE-13259"
