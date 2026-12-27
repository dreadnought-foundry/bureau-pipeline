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
  repository's checks can't read the callers. The list says how it is renewed,
  a test fails when it is too old, and another when a repository in
  `config/repo-map.json` is missing from it.

What this can't show: that GitHub starts the run. That is read on each caller's
first run after `stable` has moved.
"""
from __future__ import annotations

import json
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import bureau_read  # noqa: E402
import release_train  # noqa: E402

WORKFLOW = ROOT / ".github" / "workflows" / "release-train.yml"
SAVED = json.loads((ROOT / "tests" / "fixtures" / "release-train-callers.json").read_text(encoding="utf-8"))
FLEET = json.loads((ROOT / "config" / "repo-map.json").read_text(encoding="utf-8"))
STANDARD = ROOT / "standards" / "release-train.md"
LEVEL = {"none": 0, "read": 1, "write": 2}

WAIT = {"contents": "read"}
PLAN = {"contents": "read", "checks": "read", "actions": "write", "deployments": "write"}

# This repository holds the train. Its own release is the `stable` channel.
HOLDS_THE_TRAIN = "dreadnought-foundry/bureau-pipeline"

# A quarter. A grant changes a few times a year, and a new repository goes red
# on the day it joins the map, so this only has to catch an edit to a stub that
# nobody copied here. Shorter would stop unrelated work more often than it finds
# one, because a stale list fails every pull request that runs this file.
OLDEST_READ = timedelta(days=90)

# Actions that need no right beyond `contents: read` on the job's own token.
# The second makes a token from the App's key and never uses the job's.
KNOWN_ACTIONS = {"actions/checkout", "actions/create-github-app-token"}


def _doc() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def _more_than_granted(jobs: dict, granted: dict) -> list[str]:
    """Every right a job asks for above what its caller grants."""
    return [f"{name} asks for {scope}: {level}, granted: {granted.get(scope, 'none')}"
            for name, job in jobs.items()
            for scope, level in (job.get("permissions") or {}).items()
            if LEVEL[level] > LEVEL[granted.get(scope, "none")]]


def _unaccounted(fleet: set[str], callers: set[str], idle: set[str]) -> list[str]:
    """Every repository of the fleet that isn't in exactly one of the two lists."""
    return sorted(repo for repo in fleet - {HOLDS_THE_TRAIN}
                  if (repo in callers) == (repo in idle))


def _too_old(read_on: str, today: date) -> bool:
    """A day is allowed ahead, for a reader in a later time zone."""
    age = today - date.fromisoformat(read_on)
    return not timedelta(days=-1) <= age <= OLDEST_READ


def _stub_rights(text: str) -> dict:
    """The `permissions:` of the one caller's stub that a document shows."""
    (stub,) = [yaml.safe_load(block) for block in re.findall(r"```yaml\n(.*?)```", text, re.S)
               if re.search(r"^permissions:", block, re.M) and re.search(r"^on:", block, re.M)]
    return stub["permissions"]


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


def test_the_two_jobs_run_only_known_actions_and_assume_no_cloud_role():
    """Every action the two jobs run is one known to need no other right, and
    neither job opens the read door. What a `run:` step's script asks of GitHub
    isn't read here."""
    doc = _doc()
    for name in ("wait", "plan"):
        job = doc["jobs"][name]
        used = {step["uses"].split("@")[0] for step in job["steps"] if "uses" in step}
        assert used and used <= KNOWN_ACTIONS, (
            f"{name} runs {sorted(used - KNOWN_ACTIONS)}: check which rights each needs, "
            "then add it to KNOWN_ACTIONS")
        assert bureau_read.MODE_ENV not in json.dumps(job), name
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


def test_the_page_shows_every_right_a_caller_must_grant():
    """docs/release-train.md is rendered from the script; another test holds
    the two equal. The page tells a caller to declare exactly what it shows, so
    it shows what the release job needs too, as the standard does."""
    shown = _stub_rights(release_train.render_markdown())
    assert shown == _stub_rights(STANDARD.read_text(encoding="utf-8"))
    assert shown["contents"] == "write" and shown["id-token"] == "write"
    assert not _more_than_granted(_doc()["jobs"], shown)


def test_every_repository_of_the_fleet_is_accounted_for():
    missing = _unaccounted(set(FLEET.values()), set(SAVED["callers"]),
                           set(SAVED["nothing_to_release"]))
    assert not missing, (f"{missing}: put each in exactly one of `callers`, with what its stub "
                         "grants, and `nothing_to_release`, with the reason")
    assert all(reason.strip() for reason in SAVED["nothing_to_release"].values())


def test_a_repository_in_neither_list_or_in_both_is_found():
    fleet = {HOLDS_THE_TRAIN, "o/calls", "o/idle", "o/new", "o/twice"}
    assert _unaccounted(fleet, {"o/calls", "o/twice"}, {"o/idle", "o/twice"}) == [
        "o/new", "o/twice"]


def test_the_saved_list_was_read_lately():
    assert not _too_old(SAVED["read_on"], datetime.now(timezone.utc).date()), (
        f"the callers were last read on {SAVED['read_on']}. {SAVED['how']}")


def test_an_old_list_and_a_date_to_come_are_found():
    read = date(2026, 1, 1)
    assert not _too_old("2026-01-01", read)
    assert not _too_old("2026-01-01", read + OLDEST_READ)
    assert _too_old("2026-01-01", read + OLDEST_READ + timedelta(days=1))
    assert _too_old("2026-01-01", read - timedelta(days=2))
    assert str(OLDEST_READ.days) in SAVED["how"]


def test_the_only_exception_is_helm_and_it_says_when_it_ends():
    exceptions = SAVED["exceptions"]
    assert set(exceptions) <= {"dreadnought-foundry/helm"}
    for caller, entry in exceptions.items():
        assert caller in SAVED["callers"]
        assert entry["reason"].strip() and entry["ends_with"] == "DRE-13259"
