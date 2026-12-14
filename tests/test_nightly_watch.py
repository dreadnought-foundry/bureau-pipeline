"""RED-first tests for the missing-nightly alarm (DRE-4805).

PR CI now runs only the suites a change can reach, and a nightly `schedule:`
run on `main` runs everything (standards/engineering.md, "CI: narrow per
change, whole every night"). The nightly is therefore the ONLY thing that runs
the suites a pull request skipped — and if it quietly stops running, the
skipped tests are never run again and nobody finds out. A schedule GitHub
disabled after 60 days of repo inactivity, a cron typo, a workflow that errors
before any job starts, a run stuck in the queue: none of them fail anything,
because nothing failed. Something simply ceased to happen.

That is the same shape as the channel-staleness alarm (DRE-2552), and these
tests hold this watcher to the same rules:

  1. **The watched set is DERIVED, never listed.** A workflow is watched
     because ITS OWN FILE on the default branch carries both `pull_request`
     and `schedule` — that is what "PR CI that narrows, with a nightly behind
     it" looks like in data. No roster of repos, no workflow named `CI`, no
     special case for this repo's own `Pipeline Tests`. A repo that adds a
     nightly is watched from its first merge; one that removes it stops being
     watched. `check_workflow_watchers.py` is the same idea one repo down: a
     list that is remembered is a list that drifts.
  2. **It must not cry wolf.** A nightly that ran 25 hours ago is a nightly
     that ran. A run that completed RED is not this alarm's business at all —
     Red-Main Repair (`red-main-repair.yml`) fires on any failed run whose
     head branch is the default branch, schedule runs included. What nothing
     watches is the run that NEVER HAPPENED.
  3. **UNKNOWN is rendered as unknown** (standards/console-honesty.md rules
     2-3). A repo the token cannot read and a workflow file that will not
     fetch are reported as unknown and alarm; neither is ever reported as
     "nightly ok".
  4. **The alarm is a console alert, its old card the fallback** (DRE-7456).
     One key per condition per owner — `nightly_watch:<owner>:did_not_run`,
     `nightly_watch:<owner>:cannot_read` — raised at WARN through
     `scripts/pipeline_notice.py` and resolved by the hour that finds the
     condition gone. The deduplicated Linear card it filed before is exactly
     the client's fallback. The steps are run as written against a fake
     client in `NoticeStepsTest`.
  5. **It is a report, not an act.** Nothing is added to `acts`, and with no
     comment of its own left to post, its `unconverted` row is gone rather
     than left to rot.
"""

import base64
import datetime as dt
import io
import itertools
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

import check_act_receipts  # noqa: E402
import check_workflow_watchers  # noqa: E402
import cron_clock  # noqa: E402
import gh_read_retry  # noqa: E402
import nightly_watch  # noqa: E402
from gh_read_retry import GhReadError  # noqa: E402
import pipeline_act  # noqa: E402
import release_train  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
WATCH_WORKFLOW = ROOT / ".github" / "workflows" / "nightly-watch.yml"
MEDIC_STUB = ROOT / ".github" / "workflows" / "self-medic.yml"
TESTS_WORKFLOW = ROOT / ".github" / "workflows" / "tests.yml"

NOW = "2026-09-25T12:00:00Z"

#: A server error is retried (DRE-7352), so every test that feeds the watcher a
#: 5xx would otherwise wait out the real backoff. The read seam's own test hook
#: makes those waits zero for the whole module; the one test that checks the
#: real numbers patches the sleep instead.
_NO_BACKOFF = mock.patch.dict(os.environ, {"BUREAU_GH_READ_BACKOFF": "0,0"})


def setUpModule():
    _NO_BACKOFF.start()


def tearDownModule():
    _NO_BACKOFF.stop()


def _ago(hours: float) -> str:
    """An ISO timestamp `hours` before NOW — the shape GitHub hands back."""
    then = dt.datetime.fromisoformat(NOW.replace("Z", "+00:00")) - dt.timedelta(hours=hours)
    return then.isoformat().replace("+00:00", "Z")


# --------------------------------------------------------------------------- #
# fixture workflow files — what the watcher actually reads                     #
# --------------------------------------------------------------------------- #

#: PR CI that narrows, with the nightly behind it. The shape this alarm exists
#: for (agent-bureau's CI today, Portico's under DRE-4804).
NIGHTLY_CI = """
name: CI
on:
  pull_request:
  push:
    branches: [main]
  schedule:
    - cron: "37 9 * * *"
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - run: echo everything
"""

#: The same repo's CI before its nightly lands: no `schedule:`, so nothing to
#: watch and nothing to alarm about.
PR_ONLY_CI = """
name: CI
on:
  pull_request:
  push:
    branches: [main]
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - run: echo narrow
"""

#: A scheduled sweep. It runs on a cron and is not CI — no `pull_request`
#: trigger — so it is NOT a nightly full run and is not watched.
SWEEP = """
name: Reconcile
on:
  schedule:
    - cron: "*/15 * * * *"
  workflow_dispatch:
jobs:
  sweep:
    runs-on: ubuntu-latest
    steps:
      - run: echo sweeping
"""

#: A nightly on a workflow that is not called `CI`. Named `Pipeline Tests` on
#: purpose — this repo's own CI will carry a nightly under DRE-4807, and the
#: watcher must pick it up by its TRIGGERS, with no line of code mentioning
#: either name. A fixture, deliberately not the live file.
PIPELINE_TESTS_NIGHTLY = """
name: Pipeline Tests
on:
  pull_request:
  schedule:
    - cron: "11 8 * * *"
jobs:
  unit:
    runs-on: ubuntu-latest
    steps:
      - run: echo every suite
"""

#: A file that is not YAML at all. Unknown, never "no nightly here".
BROKEN = "name: CI\non:\n  pull_request:\n   - [unclosed\n"


# --------------------------------------------------------------------------- #
# the fake GitHub — every read `collect` makes, and nothing else               #
# --------------------------------------------------------------------------- #


class FakeRepo:
    """One repo as the watcher sees it: a default branch, workflow files, runs."""

    def __init__(self, workflows=None, runs=None, default_branch="main",
                 unreadable=False, unreadable_files=(), listing_unreadable=False,
                 changed=None, commits_unreadable=False, listed_only=(),
                 archived=False, states=None):
        # path -> (display name, file text)
        self.workflows = dict(workflows or {})
        # workflow file name -> the newest schedule run, or None
        self.runs = dict(runs or {})
        self.default_branch = default_branch
        self.unreadable = unreadable
        self.unreadable_files = set(unreadable_files)
        self.listing_unreadable = listing_unreadable
        # path -> hours since the file last changed on the default branch. A
        # file not named here last changed a month ago: an established nightly.
        self.changed = dict(changed or {})
        self.commits_unreadable = commits_unreadable
        # path -> display name: listed by the Actions API (a run happened once,
        # on some branch) but NOT a file on the default branch — GitHub answers
        # the contents read with a 404.
        self.listed_only = dict(listed_only or {})
        # GitHub's `archived` flag on the repository read (DRE-9866).
        self.archived = archived
        # path -> the workflow's `state` in the Actions listing; `active`
        # when not named.
        self.states = dict(states or {})


#: `run_record(created_at=UNDATED)` drops the field: a run GitHub sent with
#: no creation time at all.
UNDATED = object()


#: Run ids, so a run's jobs can be read (DRE-10741).
_RUN_IDS = itertools.count(90_000_000_000)


def arm_jobs(conclusion, *, status="completed"):
    """A sweep run's jobs listing, as GitHub lists a reusable call's jobs:
    `call / sweep`, and `call / arm` concluded `conclusion` — `skipped` on a
    single-card pass, anything else on a full one (DRE-10741)."""
    return [{"name": "call / sweep", "status": "completed", "conclusion": "success"},
            {"name": "call / arm", "status": status, "conclusion": conclusion}]


def run_record(*, status="completed", conclusion="success", hours_ago=2.0,
               head_branch=None, event=None, created_at=None, arm=None):
    record = {"id": next(_RUN_IDS), "status": status, "conclusion": conclusion,
              "created_at": _ago(hours_ago) if created_at is None else created_at}
    if arm is not None:
        record["jobs"] = arm_jobs(arm)
    if created_at is UNDATED:
        del record["created_at"]
    if head_branch is not None:
        record["head_branch"] = head_branch
    if event is not None:
        record["event"] = event
    return record


class FakeGitHub:
    """`api(path) -> parsed JSON`, or `Unreadable` — the seam `collect` takes.

    Deliberately faithful to the real answers: workflow file contents arrive
    base64-encoded from the contents API, and a workflow with no schedule run
    yet answers with an EMPTY `workflow_runs` list rather than an error.
    """

    def __init__(self, repos):
        self.repos = repos
        self.paths = []

    def __call__(self, path):
        self.paths.append(path)
        repo, rest = self._split(path)
        if repo is None or repo.unreadable:
            raise nightly_watch.Unreadable(f"GitHub refused {path}")
        if rest == "":
            return {"default_branch": repo.default_branch,
                    "archived": repo.archived}
        if rest.startswith("/actions/workflows?"):
            if repo.listing_unreadable:
                raise nightly_watch.Unreadable(f"GitHub refused {path}")
            listed = {p: name for p, (name, _) in repo.workflows.items()}
            listed.update(repo.listed_only)
            return {"workflows": [
                {"path": p, "name": name,
                 "state": repo.states.get(p, "active")}
                for p, name in sorted(listed.items())
            ]}
        contents = re.match(r"^/contents/(?P<file>[^?]+)", rest)
        if contents:
            wanted = contents.group("file")
            if wanted in repo.unreadable_files:
                raise nightly_watch.Unreadable(f"GitHub refused {path}")
            if wanted in repo.listed_only:
                raise nightly_watch.Unreadable(
                    "gh: Not Found (HTTP 404)", not_found=True)
            text = repo.workflows[wanted][1]
            return {
                "encoding": "base64",
                "content": base64.b64encode(text.encode()).decode(),
            }
        runs = re.match(r"^/actions/workflows/(?P<file>[^/]+)/runs\?", rest)
        if runs:
            # One record, or a list of them newest first. A record that names
            # no branch ran on the default branch, where a schedule runs.
            listed = repo.runs.get(runs.group("file")) or []
            if isinstance(listed, dict):
                listed = [listed]
            return {"workflow_runs": [
                {"head_branch": repo.default_branch,
                 **{k: v for k, v in record.items() if k != "jobs"}}
                for record in listed
            ]}
        jobs = re.match(r"^/actions/runs/(?P<id>\d+)/jobs\?per_page=100$", rest)
        if jobs:
            # A run's jobs (DRE-10741). A run that names none is listed the
            # way a single-card pass is: `arm` skipped.
            wanted = int(jobs.group("id"))
            for listed in repo.runs.values():
                for record in ([listed] if isinstance(listed, dict) else listed or []):
                    if record.get("id") == wanted:
                        found = record.get("jobs", arm_jobs("skipped"))
                        return {"total_count": len(found), "jobs": found}
            raise AssertionError(f"no run {wanted} in {path}")
        commits = re.match(r"^/commits\?path=(?P<file>[^&]+)&sha=(?P<sha>[^&]+)"
                           r"&per_page=1$", rest)
        if commits:
            if repo.commits_unreadable:
                raise nightly_watch.Unreadable(f"GitHub refused {path}")
            assert commits.group("sha") == repo.default_branch, path
            hours = repo.changed.get(commits.group("file"), 24.0 * 30)
            return [{"sha": "abc123",
                     "commit": {"committer": {"date": _ago(hours)}}}]
        raise AssertionError(f"the watcher made a read nothing declares: {path}")

    def _split(self, path):
        m = re.match(r"^repos/(?P<repo>[^/]+/[^/?]+)(?P<rest>.*)$", path)
        if not m:
            raise AssertionError(f"not a repo read: {path}")
        return self.repos.get(m.group("repo")), m.group("rest")


def _collect(repos, roster=None, now=NOW):
    api = FakeGitHub(repos)
    roster = roster or {name.split("/")[-1]: name for name in repos}
    return nightly_watch.collect(api, roster=roster, now=now), api


def _states(readings):
    return {r.subject: r.state for r in readings}


# --------------------------------------------------------------------------- #
# 1. the watched set is derived from the workflow files                        #
# --------------------------------------------------------------------------- #


class WatchedSetTest(unittest.TestCase):
    """Who is watched, computed rather than listed."""

    def test_both_triggers_is_a_nightly(self):
        self.assertIs(nightly_watch.is_nightly(NIGHTLY_CI), True)

    def test_pull_request_without_a_schedule_is_not_watched(self):
        """CI that has not got its nightly yet. Nothing to alarm about — the
        repo is not narrowing behind a nightly that does not exist."""
        self.assertIs(nightly_watch.is_nightly(PR_ONLY_CI), False)

    def test_a_scheduled_sweep_is_not_watched(self):
        """`reconcile.yml` runs on a cron and is not CI. A sweep that stops is
        somebody else's alarm."""
        self.assertIs(nightly_watch.is_nightly(SWEEP), False)

    def test_a_workflow_not_named_ci_is_watched(self):
        """The criterion: `Pipeline Tests` carries both triggers, so it is
        watched — asserted against a FIXTURE, not this repo's live file, whose
        own nightly arrives with DRE-4807."""
        self.assertIs(nightly_watch.is_nightly(PIPELINE_TESTS_NIGHTLY), True)

    def test_a_file_that_is_not_yaml_is_unknown(self):
        """Not `False`. "I could not read it" and "it has no nightly" are
        different facts and only one of them is safe to be quiet about."""
        self.assertIsNone(nightly_watch.is_nightly(BROKEN))

    def test_the_yaml_on_key_trap_is_read_the_one_way(self):
        """YAML 1.1 parses the bare key `on` as the boolean True, which is why
        `check_workflow_watchers.on_block` exists. One reader, not two."""
        self.assertIs(nightly_watch.on_block, check_workflow_watchers.on_block)

    def test_this_repos_own_ci_is_read_by_derivation_not_by_name(self):
        """No special case for `Pipeline Tests`, in either direction. Today it
        has no `schedule:` and is not watched; when DRE-4807 gives it one it is
        watched, and this assertion holds on both sides of that card because it
        asserts the DERIVATION rather than today's answer."""
        text = TESTS_WORKFLOW.read_text()
        on = check_workflow_watchers.on_block(yaml.safe_load(text))
        self.assertEqual(
            nightly_watch.is_nightly(text),
            "pull_request" in on and "schedule" in on,
        )

    def test_the_watched_set_is_derived_not_hardcoded(self):
        """The mutation check. This fleet is built so that every plausible
        hardcoding picks the wrong workflow:

          * by file name — the only nightly here is `everything.yml`, and there
            IS a `ci.yml` in the same repo that is not one;
          * by display name — the nightly is called `Pipeline Tests` and the
            non-nightly is called `CI`;
          * by repo — the second repo has no nightly at all, and a watcher that
            listed repos rather than reading their files would report on it.
        """
        repos = {
            "dreadnought-foundry/portico": FakeRepo(
                workflows={
                    ".github/workflows/ci.yml": ("CI", PR_ONLY_CI),
                    ".github/workflows/everything.yml": (
                        "Pipeline Tests", PIPELINE_TESTS_NIGHTLY),
                    ".github/workflows/reconcile.yml": ("Reconcile", SWEEP),
                },
                runs={"everything.yml": run_record(hours_ago=2)},
            ),
            "dreadnought-foundry/agent-bureau-demo": FakeRepo(
                workflows={".github/workflows/ci.yml": ("CI", PR_ONLY_CI)},
            ),
        }
        readings, api = _collect(repos)
        self.assertEqual(
            [r.subject for r in readings],
            ["dreadnought-foundry/portico · Pipeline Tests"],
        )
        # …and the decoys really are in the fixture, or the assertion above
        # would pass for a watcher that hardcoded any of the three.
        self.assertIn(
            ".github/workflows/ci.yml",
            repos["dreadnought-foundry/portico"].workflows,
        )
        self.assertEqual(
            repos["dreadnought-foundry/portico"].workflows[
                ".github/workflows/ci.yml"][0], "CI")
        self.assertTrue(
            any("/contents/.github/workflows/everything.yml" in p
                for p in api.paths),
            "the watcher must READ the workflow file to decide it is a nightly",
        )

    def test_a_repo_with_no_nightly_produces_no_reading(self):
        readings, _ = _collect({
            "dreadnought-foundry/agent-bureau-demo": FakeRepo(
                workflows={".github/workflows/ci.yml": ("CI", PR_ONLY_CI)}),
        })
        self.assertEqual(readings, [])
        self.assertFalse(nightly_watch.evaluate(readings).alarm)

    def test_the_roster_is_the_fleet_map_the_relay_routes_on(self):
        """`config/repo-map.json`, read through the one reader the fleet wake
        already uses — a repo onboarded into the map is watched with no second
        edit, which is the whole reason no roster is kept here."""
        self.assertIs(nightly_watch.roster, release_train.fleet_roster)

    def test_only_the_named_owners_repos_are_read(self):
        """The token is scoped to ONE App installation, so the run is per owner
        (premortem Q1/Q2, the groomer's per-owner token step's shape). A
        repo in another owner is not read at all here rather than read and
        reported unreadable."""
        fleet = {
            "portico": "dreadnought-foundry/portico",
            "atlas": "EveryBite/atlas",
        }
        repos = {
            "dreadnought-foundry/portico": FakeRepo(
                workflows={".github/workflows/ci.yml": ("CI", NIGHTLY_CI)},
                runs={"ci.yml": run_record(hours_ago=2)}),
            "EveryBite/atlas": FakeRepo(
                workflows={".github/workflows/ci.yml": ("CI", NIGHTLY_CI)},
                runs={"ci.yml": run_record(hours_ago=99)}),
        }
        api = FakeGitHub(repos)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "repo-map.json"
            path.write_text(json.dumps(fleet))
            narrowed = nightly_watch.roster(str(path), "dreadnought-foundry")
        readings = nightly_watch.collect(api, roster=narrowed, now=NOW)
        self.assertEqual(_states(readings),
                         {"dreadnought-foundry/portico · CI": nightly_watch.OK})
        self.assertFalse([p for p in api.paths if "EveryBite" in p])


# --------------------------------------------------------------------------- #
# 2. the reading: what a nightly's newest schedule run means                   #
# --------------------------------------------------------------------------- #


class ReadingTest(unittest.TestCase):
    """26 hours is a nightly plus two hours' slack; 3 hours of queue is stuck."""

    def _fleet(self, record):
        return {
            "dreadnought-foundry/agent-bureau": FakeRepo(
                workflows={".github/workflows/ci.yml": ("CI", NIGHTLY_CI)},
                runs={"ci.yml": record},
            ),
        }

    def test_a_nightly_27_hours_old_raises_the_alarm(self):
        """The headline criterion: the schedule stopped firing and nothing
        else in the estate would have said so."""
        readings, _ = _collect(self._fleet(run_record(hours_ago=27)))
        self.assertEqual(_states(readings),
                         {"dreadnought-foundry/agent-bureau · CI":
                          nightly_watch.LATE})
        verdict = nightly_watch.evaluate(readings)
        self.assertTrue(verdict.alarm)
        self.assertEqual(verdict.state, nightly_watch.MISSING)
        self.assertIn("agent-bureau", verdict.headline)

    def test_a_nightly_25_hours_old_is_silent(self):
        """A nightly that ran is a nightly that ran. Ordinary quiet must never
        fire, or the alarm gets muted and we are back to nobody watching."""
        readings, _ = _collect(self._fleet(run_record(hours_ago=25)))
        self.assertEqual(_states(readings),
                         {"dreadnought-foundry/agent-bureau · CI":
                          nightly_watch.OK})
        self.assertFalse(nightly_watch.evaluate(readings).alarm)

    def test_the_threshold_is_a_nightly_plus_two_hours_of_slack(self):
        self.assertEqual(nightly_watch.STALE_AFTER_HOURS, 26.0)
        at = nightly_watch.read_run(
            "completed", "success", nightly_watch.STALE_AFTER_HOURS)
        past = nightly_watch.read_run(
            "completed", "success", nightly_watch.STALE_AFTER_HOURS + 0.5)
        self.assertEqual(at, nightly_watch.OK)
        self.assertEqual(past, nightly_watch.LATE)

    def test_a_nightly_that_completed_red_is_not_this_alarm(self):
        """Red-Main Repair owns a failed run on the default branch, schedule
        runs included — it keys on the branch, never on the event. Two alarms
        on one fact is how both get ignored."""
        readings, _ = _collect(self._fleet(
            run_record(status="completed", conclusion="failure", hours_ago=2)))
        self.assertEqual(_states(readings),
                         {"dreadnought-foundry/agent-bureau · CI":
                          nightly_watch.OK})
        self.assertFalse(nightly_watch.evaluate(readings).alarm)

    def test_a_red_nightly_that_is_also_late_still_alarms(self):
        """…but "it went red yesterday" is not a licence to stop running. The
        conclusion is Red-Main Repair's business; the DATE is this one's."""
        readings, _ = _collect(self._fleet(
            run_record(status="completed", conclusion="failure", hours_ago=30)))
        self.assertEqual(_states(readings),
                         {"dreadnought-foundry/agent-bureau · CI":
                          nightly_watch.LATE})

    def test_a_run_still_queued_at_three_hours_alarms(self):
        readings, _ = _collect(self._fleet(
            run_record(status="queued", conclusion=None, hours_ago=3)))
        self.assertEqual(_states(readings),
                         {"dreadnought-foundry/agent-bureau · CI":
                          nightly_watch.STUCK})
        self.assertTrue(nightly_watch.evaluate(readings).alarm)

    def test_a_run_still_in_progress_at_three_hours_alarms(self):
        readings, _ = _collect(self._fleet(
            run_record(status="in_progress", conclusion=None, hours_ago=3.5)))
        self.assertEqual(_states(readings),
                         {"dreadnought-foundry/agent-bureau · CI":
                          nightly_watch.STUCK})
        self.assertTrue(nightly_watch.evaluate(readings).alarm)

    def test_a_run_in_progress_for_an_hour_is_the_system_working(self):
        readings, _ = _collect(self._fleet(
            run_record(status="in_progress", conclusion=None, hours_ago=1)))
        self.assertEqual(_states(readings),
                         {"dreadnought-foundry/agent-bureau · CI":
                          nightly_watch.OK})
        self.assertFalse(nightly_watch.evaluate(readings).alarm)

    def test_a_watched_repo_with_no_schedule_run_at_all_alarms(self):
        """The 60-day disable, the cron typo, the workflow that errors before
        any job starts: all of them look like this."""
        readings, _ = _collect({
            "dreadnought-foundry/agent-bureau": FakeRepo(
                workflows={".github/workflows/ci.yml": ("CI", NIGHTLY_CI)},
                runs={}),
        })
        self.assertEqual(_states(readings),
                         {"dreadnought-foundry/agent-bureau · CI":
                          nightly_watch.NEVER})
        verdict = nightly_watch.evaluate(readings)
        self.assertTrue(verdict.alarm)
        self.assertEqual(verdict.state, nightly_watch.MISSING)

    def test_the_newest_schedule_run_on_the_default_branch_is_what_is_read(self):
        """Not the newest run of any kind: a push run that went green five
        minutes ago says nothing about whether the nightly fired."""
        repos = {
            "dreadnought-foundry/agent-bureau": FakeRepo(
                workflows={".github/workflows/ci.yml": ("CI", NIGHTLY_CI)},
                runs={"ci.yml": run_record(hours_ago=2)},
                default_branch="trunk"),
        }
        _, api = _collect(repos)
        reads = [p for p in api.paths if "/runs?" in p]
        self.assertEqual(len(reads), 1)
        self.assertIn("event=schedule", reads[0])
        # DRE-6124: the branch is filtered here, on `head_branch`, never by
        # GitHub's `branch=` filter — see BranchFilterTest.
        self.assertNotIn("branch=", reads[0])
        self.assertIn("per_page=20", reads[0])


class BranchFilterTest(unittest.TestCase):
    """DRE-6124: GitHub's `branch=` filter on a workflow's run list answered
    Portico's working nightly with no runs (operator token) and a day-stale
    run (bot token) in the same minute, while the same query without it
    listed all 13 schedule runs, the newest that morning. The watcher read the
    empty answer as never ran and filed a card. So it asks without `branch=`
    and keeps the newest run whose `head_branch` is the default branch."""

    PORTICO = "dreadnought-foundry/portico"

    def test_a_fresh_run_the_branch_filter_hides_reads_ok(self):
        class BranchFilterLies(FakeGitHub):
            def __call__(self, path):
                if "/runs?" in path and "branch=" in path:
                    self.paths.append(path)
                    return {"total_count": 0, "workflow_runs": []}
                return super().__call__(path)

        api = BranchFilterLies({
            self.PORTICO: FakeRepo(
                workflows={".github/workflows/ci.yml": ("CI", NIGHTLY_CI)},
                runs={"ci.yml": run_record(hours_ago=4)}),
        })
        readings = nightly_watch.collect(
            api, roster={"portico": self.PORTICO}, now=NOW)
        self.assertEqual(_states(readings),
                         {f"{self.PORTICO} · CI": nightly_watch.OK})
        self.assertFalse(nightly_watch.evaluate(readings).alarm)

    def test_a_newer_run_on_another_branch_is_skipped(self):
        """The newest entry is on another branch and has sat queued for four
        hours — read, it would be STUCK. The newest default-branch run, six
        hours old and finished, is the one that answers."""
        readings, _ = _collect({
            self.PORTICO: FakeRepo(
                workflows={".github/workflows/ci.yml": ("CI", NIGHTLY_CI)},
                runs={"ci.yml": [
                    run_record(status="queued", conclusion=None, hours_ago=4,
                               head_branch="agent/DRE-1-probe"),
                    run_record(hours_ago=6),
                    run_record(hours_ago=30),
                ]}),
        })
        self.assertEqual(_states(readings),
                         {f"{self.PORTICO} · CI": nightly_watch.OK})
        self.assertIn(f"{nightly_watch.elapsed(6)} old", readings[0].detail)

    def test_no_run_on_the_default_branch_is_the_no_run_yet_path(self):
        """Runs only on other branches are not a nightly on main: the
        first-night reading decides, exactly as for an empty list."""
        readings, api = _collect({
            self.PORTICO: FakeRepo(
                workflows={".github/workflows/ci.yml": ("CI", NIGHTLY_CI)},
                runs={"ci.yml": [run_record(hours_ago=1, head_branch="probe")]}),
        })
        self.assertEqual(_states(readings),
                         {f"{self.PORTICO} · CI": nightly_watch.NEVER})
        self.assertTrue(any("/commits?" in p for p in api.paths))


# --------------------------------------------------------------------------- #
# 3. unknown is its own reading and never passes                               #
# --------------------------------------------------------------------------- #


class UnknownTest(unittest.TestCase):
    """standards/console-honesty.md rules 2-3, on a watcher that reads six
    repos it does not own."""

    def test_a_repo_the_token_cannot_read_is_unknown(self):
        readings, _ = _collect({
            "dreadnought-foundry/portico": FakeRepo(unreadable=True),
        })
        self.assertEqual(_states(readings),
                         {"dreadnought-foundry/portico": nightly_watch.UNKNOWN})
        verdict = nightly_watch.evaluate(readings)
        self.assertTrue(verdict.alarm)
        self.assertEqual(verdict.state, nightly_watch.UNKNOWN)
        self.assertNotIn(nightly_watch.OK, [r.state for r in readings])

    def test_a_workflow_listing_that_cannot_be_read_is_unknown(self):
        readings, _ = _collect({
            "dreadnought-foundry/portico": FakeRepo(listing_unreadable=True),
        })
        self.assertEqual(_states(readings),
                         {"dreadnought-foundry/portico": nightly_watch.UNKNOWN})
        self.assertTrue(nightly_watch.evaluate(readings).alarm)

    def test_a_workflow_file_that_cannot_be_fetched_is_unknown(self):
        """Not skipped. A file we cannot read might be the nightly that
        stopped, and "we did not look" must never render as "nightly ok"."""
        readings, _ = _collect({
            "dreadnought-foundry/portico": FakeRepo(
                workflows={".github/workflows/ci.yml": ("CI", NIGHTLY_CI)},
                unreadable_files=[".github/workflows/ci.yml"]),
        })
        self.assertEqual(_states(readings),
                         {"dreadnought-foundry/portico · CI":
                          nightly_watch.UNKNOWN})
        self.assertTrue(nightly_watch.evaluate(readings).alarm)

    def test_a_workflow_listing_longer_than_one_page_is_unknown(self):
        """GitHub pages the workflow list. A repo with more workflows than one
        page would have its nightly fall off the end — and the watcher would
        report on the ones it happened to see, which is watching less without
        saying so. It says so."""

        class Truncated(FakeGitHub):
            def __call__(self, path):
                answer = super().__call__(path)
                if "/actions/workflows?" in path:
                    answer["total_count"] = len(answer["workflows"]) + 7
                return answer

        api = Truncated({
            "dreadnought-foundry/agent-bureau": FakeRepo(
                workflows={".github/workflows/ci.yml": ("CI", NIGHTLY_CI)},
                runs={"ci.yml": run_record(hours_ago=2)}),
        })
        readings = nightly_watch.collect(
            api, roster={"agent-bureau": "dreadnought-foundry/agent-bureau"},
            now=NOW)
        self.assertEqual(
            _states(readings),
            {"dreadnought-foundry/agent-bureau": nightly_watch.UNKNOWN})
        self.assertTrue(nightly_watch.evaluate(readings).alarm)

    def test_a_run_listing_that_cannot_be_read_is_unknown_not_never(self):
        """"GitHub did not answer" and "the nightly never ran" are different
        facts with different next actions."""

        class RefusesRuns(FakeGitHub):
            def __call__(self, path):
                if "/runs?" in path:
                    self.paths.append(path)
                    raise nightly_watch.Unreadable("GitHub refused the runs")
                return super().__call__(path)

        api = RefusesRuns({
            "dreadnought-foundry/portico": FakeRepo(
                workflows={".github/workflows/ci.yml": ("CI", NIGHTLY_CI)}),
        })
        readings = nightly_watch.collect(
            api, roster={"portico": "dreadnought-foundry/portico"}, now=NOW)
        self.assertEqual(_states(readings),
                         {"dreadnought-foundry/portico · CI":
                          nightly_watch.UNKNOWN})

    def test_unknown_is_named_in_the_body_even_when_a_nightly_is_missing(self):
        """A missing nightly takes the title — it is the actionable one — but
        the unknown repo is still reported, or the alarm quietly shrinks the
        world to what it happened to be able to read."""
        readings, _ = _collect({
            "dreadnought-foundry/agent-bureau": FakeRepo(
                workflows={".github/workflows/ci.yml": ("CI", NIGHTLY_CI)},
                runs={"ci.yml": run_record(hours_ago=40)}),
            "dreadnought-foundry/portico": FakeRepo(unreadable=True),
        })
        verdict = nightly_watch.evaluate(readings)
        self.assertEqual(verdict.state, nightly_watch.MISSING)
        self.assertIn("portico", verdict.detail)
        self.assertIn("agent-bureau", verdict.detail)

    def test_a_healthy_fleet_says_nothing(self):
        readings, _ = _collect({
            "dreadnought-foundry/agent-bureau": FakeRepo(
                workflows={".github/workflows/ci.yml": ("CI", NIGHTLY_CI)},
                runs={"ci.yml": run_record(hours_ago=3)}),
            "dreadnought-foundry/portico": FakeRepo(
                workflows={".github/workflows/ci.yml": ("CI", NIGHTLY_CI)},
                runs={"ci.yml": run_record(hours_ago=11)}),
        })
        verdict = nightly_watch.evaluate(readings)
        self.assertFalse(verdict.alarm)
        self.assertEqual(verdict.state, nightly_watch.OK)
        self.assertEqual(verdict.title, "")

    def test_a_run_listing_answer_with_no_run_list_is_unknown_not_never(self):
        """DRE-4851, the third defect on the card (DRE-4867): Portico's nightly
        ran, and the watcher said it never had. An answer that carries no
        `workflow_runs` list is an answer we could not read — not an empty
        history. Only a real, empty list is "no schedule run yet"."""

        class NoRunList(FakeGitHub):
            def __call__(self, path):
                if "/runs?" in path:
                    self.paths.append(path)
                    return {"message": "Not Found"}
                return super().__call__(path)

        api = NoRunList({
            "dreadnought-foundry/portico": FakeRepo(
                workflows={".github/workflows/ci.yml": ("CI", NIGHTLY_CI)}),
        })
        readings = nightly_watch.collect(
            api, roster={"portico": "dreadnought-foundry/portico"}, now=NOW)
        self.assertEqual(_states(readings),
                         {"dreadnought-foundry/portico · CI":
                          nightly_watch.UNKNOWN})
        self.assertNotIn(nightly_watch.NEVER, [r.state for r in readings])

    def test_an_empty_answer_to_the_run_listing_is_unknown_not_never(self):
        """`gh` exiting 0 with nothing on stdout is not GitHub saying "no runs".
        Read through the real `_gh_api`, the path the watch job takes."""
        answers = _GhAnswers(runs=lambda: "")
        readings = answers.collect({
            "dreadnought-foundry/portico": FakeRepo(
                workflows={".github/workflows/ci.yml": ("CI", NIGHTLY_CI)}),
        })
        self.assertEqual(_states(readings),
                         {"dreadnought-foundry/portico · CI":
                          nightly_watch.UNKNOWN})


# --------------------------------------------------------------------------- #
# 3b. a new schedule gets a night's grace (DRE-4851)                           #
# --------------------------------------------------------------------------- #


class NewScheduleGraceTest(unittest.TestCase):
    """DRE-4844: bureau-pipeline's `Pipeline Tests` gained its schedule at
    19:39 PT and the watcher called it "never ran" at 20:34 PT — 55 minutes
    later, eight hours before the cron could first fire. A workflow with no
    schedule run yet is judged from when its file last changed on the default
    branch, against the same 26 hours a running nightly gets."""

    PATH = ".github/workflows/tests.yml"
    SUBJECT = "dreadnought-foundry/bureau-pipeline · Pipeline Tests"

    def _fleet(self, **repo):
        return {
            "dreadnought-foundry/bureau-pipeline": FakeRepo(
                workflows={self.PATH: ("Pipeline Tests", PIPELINE_TESTS_NIGHTLY)},
                runs={}, **repo),
        }

    def test_a_schedule_added_55_minutes_ago_does_not_alarm(self):
        readings, _ = _collect(self._fleet(changed={self.PATH: 55 / 60}))
        self.assertEqual(_states(readings),
                         {self.SUBJECT: nightly_watch.WAITING})
        verdict = nightly_watch.evaluate(readings)
        self.assertFalse(verdict.alarm)
        self.assertEqual(verdict.title, "")

    def test_a_new_schedule_is_not_reported_as_having_run(self):
        """Waiting is not ok. A nightly that has never run has run nothing,
        and the report must not say it did."""
        readings, _ = _collect(self._fleet(changed={self.PATH: 25.5}))
        self.assertEqual(_states(readings),
                         {self.SUBJECT: nightly_watch.WAITING})
        self.assertNotEqual(readings[0].state, nightly_watch.OK)
        verdict = nightly_watch.evaluate(readings)
        self.assertNotIn("Ran:", verdict.detail)
        self.assertNotIn("has run", verdict.headline)
        self.assertIn("first", readings[0].detail)

    def test_a_file_unchanged_for_more_than_26_hours_still_reads_never(self):
        """The grace ends where a running nightly's slack ends. After that,
        no run is the alarm it always was, in the sentence it always had."""
        readings, _ = _collect(self._fleet(changed={self.PATH: 26.5}))
        self.assertEqual(_states(readings), {self.SUBJECT: nightly_watch.NEVER})
        verdict = nightly_watch.evaluate(readings)
        self.assertTrue(verdict.alarm)
        self.assertEqual(verdict.state, nightly_watch.MISSING)
        self.assertIn("no scheduled run has EVER happened on the default branch",
                      verdict.detail)

    def test_a_refused_last_changed_read_is_unknown_never_ok(self):
        readings, _ = _collect(self._fleet(commits_unreadable=True))
        self.assertEqual(_states(readings),
                         {self.SUBJECT: nightly_watch.UNKNOWN})
        verdict = nightly_watch.evaluate(readings)
        self.assertTrue(verdict.alarm)
        self.assertEqual(verdict.state, nightly_watch.UNKNOWN)

    def test_a_last_change_github_will_not_date_is_unknown(self):
        """An empty history or a commit with no date is a read we did not
        finish — the file is on the branch, so it has a last change."""
        for answer in ([], [{"sha": "abc123", "commit": {}}], {"message": "x"}):
            with self.subTest(answer=answer):

                class Undated(FakeGitHub):
                    def __call__(self, path):
                        if "/commits?" in path:
                            self.paths.append(path)
                            return answer
                        return super().__call__(path)

                api = Undated(self._fleet())
                readings = nightly_watch.collect(
                    api, roster={"bureau-pipeline":
                                 "dreadnought-foundry/bureau-pipeline"},
                    now=NOW)
                self.assertEqual(_states(readings),
                                 {self.SUBJECT: nightly_watch.UNKNOWN})

    def test_the_last_change_is_read_for_the_file_on_the_default_branch(self):
        readings, api = _collect(self._fleet(default_branch="trunk",
                                             changed={self.PATH: 1}))
        reads = [p for p in api.paths if "/commits?" in p]
        self.assertEqual(reads, [
            "repos/dreadnought-foundry/bureau-pipeline/commits"
            f"?path={self.PATH}&sha=trunk&per_page=1",
        ])
        self.assertEqual(_states(readings),
                         {self.SUBJECT: nightly_watch.WAITING})

    def test_a_nightly_that_has_run_is_not_asked_when_its_file_changed(self):
        """The grace is for a nightly with no run yet. One that has run is
        judged by its run, and costs no extra read."""
        _, api = _collect({
            "dreadnought-foundry/agent-bureau": FakeRepo(
                workflows={".github/workflows/ci.yml": ("CI", NIGHTLY_CI)},
                runs={"ci.yml": run_record(hours_ago=2)}),
        })
        self.assertFalse([p for p in api.paths if "/commits?" in p])

    def test_a_new_nightly_beside_a_running_one_is_quiet(self):
        readings, _ = _collect({
            **self._fleet(changed={self.PATH: 2}),
            "dreadnought-foundry/agent-bureau": FakeRepo(
                workflows={".github/workflows/ci.yml": ("CI", NIGHTLY_CI)},
                runs={"ci.yml": run_record(hours_ago=3)}),
        })
        verdict = nightly_watch.evaluate(readings)
        self.assertFalse(verdict.alarm)
        self.assertEqual(verdict.state, nightly_watch.OK)
        self.assertIn(self.SUBJECT, verdict.detail)

    def test_the_derivation_states_the_grace(self):
        """The thresholds text printed in every alarm says a new schedule is
        given a night before it counts as never run."""
        derivation = nightly_watch.DERIVATION
        self.assertIn("last changed on the default branch", derivation)
        self.assertIn("grace", derivation)
        self.assertIn(f"{nightly_watch.STALE_AFTER_HOURS:.0f}h", derivation)


# --------------------------------------------------------------------------- #
# 3c. a workflow file that is not on the default branch (DRE-4851)             #
# --------------------------------------------------------------------------- #


class _GhAnswers:
    """Reads through the REAL `_gh_api`, with `gh` itself replaced.

    `FakeGitHub` answers every read the watcher makes; the reads named here
    are instead handed to `nightly_watch._gh_api` with `gh_read` patched to
    fail or answer as the gh CLI does. That is the one place a 404 is told
    apart from every other refusal, so the tests go through it.
    """

    def __init__(self, contents=None, runs=None):
        self.contents = contents   # callable -> gh stdout, or raises GhReadError
        self.runs = runs

    def collect(self, repos, roster=None):
        outer = self

        class Through(FakeGitHub):
            def __call__(self, path):
                gh = None
                if outer.contents and "/contents/" in path:
                    gh = outer.contents
                if outer.runs and "/runs?" in path:
                    gh = outer.runs
                if gh is None:
                    return super().__call__(path)
                self.paths.append(path)
                with mock.patch.object(nightly_watch, "gh_read",
                                       lambda args, log=None: gh()):
                    return nightly_watch._gh_api(path)

        api = Through(repos)
        roster = roster or {name.split("/")[-1]: name for name in repos}
        return nightly_watch.collect(api, roster=roster, now=NOW)


def _gh_fails(stderr, *, rate_limited=False, returncode=1):
    def fail():
        raise GhReadError(f"gh api failed rc={returncode}: {stderr}",
                          returncode=returncode, stderr=stderr,
                          rate_limited=rate_limited)
    return fail


#: What the gh CLI prints on stderr for each refusal of the file read.
NOT_FOUND = "gh: Not Found (HTTP 404)"
REFUSALS = {
    "403": "gh: Resource not accessible by integration (HTTP 403)",
    "5xx": "gh: Server Error (HTTP 502)",
    "throttle": "gh: API rate limit exceeded for installation ID 123249480. "
                "(HTTP 403)",
}


class NotOnDefaultBranchTest(unittest.TestCase):
    """agent-bureau's `probe-workflow-ref-caller.yml` ran once, on a probe
    branch since deleted, and was never on `main`. The Actions API still lists
    it as `active`. Its file is not on the default branch, so it is not a
    nightly on main — no reading, no card. Only GitHub's 404 means that."""

    PROBE = ".github/workflows/probe-workflow-ref-caller.yml"

    def _fleet(self):
        return {
            "dreadnought-foundry/agent-bureau": FakeRepo(
                workflows={".github/workflows/ci.yml": ("CI", NIGHTLY_CI)},
                runs={"ci.yml": run_record(hours_ago=2)},
                listed_only={self.PROBE: "Probe caller — DRE-2606"}),
        }

    def test_a_listed_workflow_whose_file_404s_produces_no_reading(self):
        readings, api = _collect(self._fleet())
        self.assertEqual(_states(readings),
                         {"dreadnought-foundry/agent-bureau · CI":
                          nightly_watch.OK})
        self.assertFalse(nightly_watch.evaluate(readings).alarm)
        # …and the probe really was listed and really was asked for, or the
        # assertion above would pass for a watcher that never saw it.
        self.assertTrue(any(f"/contents/{self.PROBE}" in p for p in api.paths))
        self.assertFalse([p for p in api.paths
                          if "probe-workflow-ref-caller.yml/runs" in p])

    def test_a_repo_whose_only_listed_workflow_404s_files_no_card(self):
        readings, _ = _collect({
            "dreadnought-foundry/agent-bureau": FakeRepo(
                listed_only={self.PROBE: "Probe caller — DRE-2606"}),
        })
        self.assertEqual(readings, [])
        verdict = nightly_watch.evaluate(readings, owner="dreadnought-foundry")
        self.assertFalse(verdict.alarm)
        self.assertEqual(verdict.title, "")

    def test_the_gh_cli_404_is_read_as_not_found(self):
        """Through the real `_gh_api`: `Not Found (HTTP 404)` on stderr is the
        only thing `gh` says, so that is what is read."""
        readings = _GhAnswers(contents=_gh_fails(NOT_FOUND)).collect({
            "dreadnought-foundry/agent-bureau": FakeRepo(
                listed_only={self.PROBE: "Probe caller — DRE-2606"}),
        })
        self.assertEqual(readings, [])

    def test_every_other_refusal_of_the_file_stays_unknown(self):
        """A 403, a 5xx, or an answer that will not parse: none of them says
        the file is absent, so each stays UNKNOWN and alarms. A throttle is
        not absent either, and has its own reading (DRE-6461, ThrottleTest)."""
        cases = {name: _gh_fails(stderr)
                 for name, stderr in REFUSALS.items() if name != "throttle"}
        cases["not JSON"] = lambda: "<!DOCTYPE html><title>Unicorn</title>"
        cases["empty"] = lambda: ""
        for name, gh in cases.items():
            with self.subTest(refusal=name):
                readings = _GhAnswers(contents=gh).collect({
                    "dreadnought-foundry/agent-bureau": FakeRepo(
                        workflows={".github/workflows/ci.yml": ("CI", NIGHTLY_CI)},
                        runs={"ci.yml": run_record(hours_ago=2)}),
                })
                self.assertEqual(_states(readings),
                                 {"dreadnought-foundry/agent-bureau · CI":
                                  nightly_watch.UNKNOWN})
                verdict = nightly_watch.evaluate(readings)
                self.assertTrue(verdict.alarm)
                self.assertEqual(verdict.state, nightly_watch.UNKNOWN)

    def test_a_throttle_that_mentions_404_is_still_a_throttle(self):
        """The flag comes from GitHub's status, never from a number that
        happens to appear in the message."""
        stderr = ("gh: API rate limit exceeded for installation ID 1404 on "
                  "repos/o/r/contents/404.yml (HTTP 403)")
        readings = _GhAnswers(
            contents=_gh_fails(stderr, rate_limited=True)).collect({
                "dreadnought-foundry/agent-bureau": FakeRepo(
                    workflows={".github/workflows/ci.yml": ("CI", NIGHTLY_CI)},
                    runs={"ci.yml": run_record(hours_ago=2)}),
            })
        self.assertEqual(_states(readings),
                         {"dreadnought-foundry/agent-bureau · CI":
                          nightly_watch.THROTTLED})

    def test_only_a_404_sets_the_not_found_flag(self):
        with mock.patch.object(nightly_watch, "gh_read",
                               lambda args, log=None: _gh_fails(NOT_FOUND)()):
            with self.assertRaises(nightly_watch.Unreadable) as caught:
                nightly_watch._gh_api("repos/o/r/contents/x.yml?ref=main")
        self.assertTrue(caught.exception.not_found)
        for name, stderr in REFUSALS.items():
            with self.subTest(refusal=name), mock.patch.object(
                    nightly_watch, "gh_read",
                    lambda args, log=None, s=stderr, n=name: _gh_fails(
                        s, rate_limited=(n == "throttle"))()):
                with self.assertRaises(nightly_watch.Unreadable) as caught:
                    nightly_watch._gh_api("repos/o/r/contents/x.yml?ref=main")
                self.assertFalse(caught.exception.not_found)


# --------------------------------------------------------------------------- #
# 3d. a throttle is its own reading, and stops the reading (DRE-6461)          #
# --------------------------------------------------------------------------- #


class _ThrottledAt(FakeGitHub):
    """FakeGitHub, except the first read `where` picks is refused the way
    watch run 37974687752 was refused — through the REAL `_gh_api`, with the
    gh CLI's own throttle on stderr — and so is every read after it, the way
    an empty hourly bucket refuses everything until it resets."""

    def __init__(self, repos, where):
        super().__init__(repos)
        self.where = where
        self.spent = False

    def __call__(self, path):
        if not (self.spent or self.where(path)):
            return super().__call__(path)
        self.spent = True
        self.paths.append(path)
        refused = _gh_fails(REFUSALS["throttle"], rate_limited=True)
        with mock.patch.object(nightly_watch, "gh_read",
                               lambda args, log=None: refused()):
            return nightly_watch._gh_api(path)


def _blocks(detail):
    """The verdict body's blocks, by their heading line."""
    return {block.split("\n", 1)[0]: block for block in detail.split("\n\n")}


THROTTLED_BLOCK = ("Not read this hour (GitHub's hourly request budget for "
                   "this installation was spent):")


class ThrottleTest(unittest.TestCase):
    """Watch run 37974687752: GitHub refused eight workflow-file reads in
    agent-bureau-demo in a row with `API rate limit exceeded for installation
    ID 123249480`. That is the installation's hourly budget, spent by the
    fleet, not a permission the App lacks — and the watcher filed an alarm
    card blaming the installation, and paid a minute of backoff per refused
    file. A throttle is its own reading, the watcher stops asking at the
    first one, and a throttle alone is said only on the daily re-confirm
    hour."""

    DEMO = "dreadnought-foundry/agent-bureau-demo"
    PORTICO = "dreadnought-foundry/portico"

    def _assert_throttle_sentence(self, detail):
        self.assertIn("hourly request budget", detail)
        self.assertIn("installation", detail)
        self.assertNotIn("App", detail)
        self.assertNotIn("permission", detail.lower())

    def test_throttled_is_its_own_state(self):
        self.assertEqual(nightly_watch.THROTTLED, "throttled")
        self.assertNotEqual(nightly_watch.THROTTLED, nightly_watch.UNKNOWN)
        self.assertNotIn(nightly_watch.THROTTLED, nightly_watch.ALARMING)

    def test_every_watcher_read_refused_for_the_budget_is_throttled(self):
        """The repo, the workflow list, the workflow file, the run listing and
        the last-changed commit: a throttle on any of them is THROTTLED at the
        narrowest subject the watcher can name, never UNKNOWN."""
        repo_subject = self.PORTICO
        workflow_subject = f"{self.PORTICO} · CI"
        cases = {
            "repo": (lambda p: p == f"repos/{self.PORTICO}", {}, repo_subject),
            "workflow list": (lambda p: "/actions/workflows?" in p, {},
                              repo_subject),
            "workflow file": (lambda p: "/contents/" in p, {}, workflow_subject),
            "run listing": (lambda p: "/runs?" in p, {}, workflow_subject),
            # No schedule run yet, so the last-changed commit is read.
            "last-changed commit": (lambda p: "/commits?" in p,
                                    {"runs": {}}, workflow_subject),
        }
        for name, (where, extra, subject) in cases.items():
            with self.subTest(read=name):
                repo = {"workflows": {".github/workflows/ci.yml":
                                      ("CI", NIGHTLY_CI)},
                        "runs": {"ci.yml": run_record(hours_ago=2)}}
                repo.update(extra)
                api = _ThrottledAt({self.PORTICO: FakeRepo(**repo)}, where)
                readings = nightly_watch.collect(
                    api, roster={"portico": self.PORTICO}, now=NOW)
                self.assertEqual(_states(readings),
                                 {subject: nightly_watch.THROTTLED})
                self.assertTrue(api.spent, "the throttle was never reached")
                self._assert_throttle_sentence(readings[0].detail)

    def test_the_throttle_fixture_is_throttled_and_the_rest_stay_unknown(self):
        """`REFUSALS["throttle"]`, read through the real `_gh_api`, is
        throttled; a permission 403, a 5xx and an unparseable file stay
        UNKNOWN exactly as before."""
        cases = {name: _gh_fails(stderr, rate_limited=(name == "throttle"))
                 for name, stderr in REFUSALS.items()}
        cases["not JSON"] = lambda: "<!DOCTYPE html><title>Unicorn</title>"
        expected = {"throttle": nightly_watch.THROTTLED}
        for name, gh in cases.items():
            with self.subTest(refusal=name):
                readings = _GhAnswers(contents=gh).collect({
                    "dreadnought-foundry/agent-bureau": FakeRepo(
                        workflows={".github/workflows/ci.yml": ("CI", NIGHTLY_CI)},
                        runs={"ci.yml": run_record(hours_ago=2)}),
                })
                self.assertEqual(
                    _states(readings),
                    {"dreadnought-foundry/agent-bureau · CI":
                     expected.get(name, nightly_watch.UNKNOWN)})

    def test_an_unparseable_file_stays_unknown(self):
        readings, _ = _collect({
            self.PORTICO: FakeRepo(
                workflows={".github/workflows/ci.yml": ("CI", BROKEN)}),
        })
        self.assertEqual(_states(readings),
                         {f"{self.PORTICO} · CI": nightly_watch.UNKNOWN})

    def test_only_a_throttle_sets_the_throttled_flag(self):
        for name, stderr in {**REFUSALS, "404": NOT_FOUND}.items():
            with self.subTest(refusal=name), mock.patch.object(
                    nightly_watch, "gh_read",
                    lambda args, log=None, s=stderr, n=name: _gh_fails(
                        s, rate_limited=(n == "throttle"))()):
                with self.assertRaises(nightly_watch.Unreadable) as caught:
                    nightly_watch._gh_api("repos/o/r/contents/x.yml?ref=main")
                self.assertIs(caught.exception.throttled, name == "throttle")
                if name == "throttle":
                    self.assertFalse(caught.exception.not_found)

    def test_once_throttled_the_watcher_stops_asking(self):
        """The run that filed DRE-6461, in miniature: agent-bureau reads
        cleanly, then the demo repo's second workflow file is refused. Not one
        more read goes out for this owner — the refused one is the last call
        the reader sees — and everything not yet read is named THROTTLED: the
        demo repo's remaining listed workflows, and each repo after it in the
        roster."""
        repos = {
            "dreadnought-foundry/agent-bureau": FakeRepo(
                workflows={".github/workflows/ci.yml": ("CI", NIGHTLY_CI)},
                runs={"ci.yml": run_record(hours_ago=2)}),
            self.DEMO: FakeRepo(
                workflows={
                    ".github/workflows/a.yml": ("CI", NIGHTLY_CI),
                    ".github/workflows/b.yml": ("Merge Gate", PR_ONLY_CI),
                    ".github/workflows/c.yml": ("Plan", SWEEP),
                    ".github/workflows/d.yml": ("QA Review", NIGHTLY_CI),
                },
                runs={"a.yml": run_record(hours_ago=2),
                      "d.yml": run_record(hours_ago=2)}),
            "dreadnought-foundry/bureau-pipeline": FakeRepo(
                workflows={".github/workflows/tests.yml":
                           ("Pipeline Tests", PIPELINE_TESTS_NIGHTLY)},
                runs={"tests.yml": run_record(hours_ago=2)}),
            self.PORTICO: FakeRepo(
                workflows={".github/workflows/ci.yml": ("CI", NIGHTLY_CI)},
                runs={"ci.yml": run_record(hours_ago=2)}),
        }
        refused = f"repos/{self.DEMO}/contents/.github/workflows/b.yml"
        api = _ThrottledAt(repos, lambda p: p.startswith(refused))
        readings = nightly_watch.collect(
            api, roster={name.split("/")[-1]: name for name in repos}, now=NOW)

        self.assertTrue(api.paths[-1].startswith(refused), api.paths)
        self.assertEqual(sum(p.startswith(refused) for p in api.paths), 1)
        self.assertEqual(_states(readings), {
            "dreadnought-foundry/agent-bureau · CI": nightly_watch.OK,
            f"{self.DEMO} · CI": nightly_watch.OK,
            f"{self.DEMO} · Merge Gate": nightly_watch.THROTTLED,
            f"{self.DEMO} · Plan": nightly_watch.THROTTLED,
            f"{self.DEMO} · QA Review": nightly_watch.THROTTLED,
            "dreadnought-foundry/bureau-pipeline": nightly_watch.THROTTLED,
            self.PORTICO: nightly_watch.THROTTLED,
        })
        self.assertFalse([p for p in api.paths
                          if "bureau-pipeline" in p or "portico" in p])
        for reading in readings:
            if reading.state == nightly_watch.THROTTLED:
                self._assert_throttle_sentence(reading.detail)

    def test_a_throttle_on_the_repo_read_stops_every_later_repo(self):
        repos = {
            "dreadnought-foundry/agent-bureau": FakeRepo(
                workflows={".github/workflows/ci.yml": ("CI", NIGHTLY_CI)},
                runs={"ci.yml": run_record(hours_ago=2)}),
            self.PORTICO: FakeRepo(
                workflows={".github/workflows/ci.yml": ("CI", NIGHTLY_CI)},
                runs={"ci.yml": run_record(hours_ago=2)}),
        }
        api = _ThrottledAt(repos, lambda p: True)
        readings = nightly_watch.collect(
            api, roster={name.split("/")[-1]: name for name in repos}, now=NOW)
        self.assertEqual(len(api.paths), 1)
        self.assertEqual(_states(readings), {
            "dreadnought-foundry/agent-bureau": nightly_watch.THROTTLED,
            self.PORTICO: nightly_watch.THROTTLED,
        })

    def _throttled(self, subject="d · CI"):
        return nightly_watch.Reading(
            subject, nightly_watch.THROTTLED,
            f"{subject}: not read this hour — GitHub's hourly request budget "
            f"for this installation was spent.")

    def test_throttled_readings_have_their_own_block_and_never_pass(self):
        ok = nightly_watch.Reading("a · CI", nightly_watch.OK, "a · CI: nightly ok")
        throttled = self._throttled()
        verdict = nightly_watch.evaluate([ok, throttled],
                                         owner="dreadnought-foundry",
                                         speak_throttled=False)
        blocks = _blocks(verdict.detail)
        self.assertIn(THROTTLED_BLOCK, blocks)
        self.assertIn(throttled.detail, blocks[THROTTLED_BLOCK])
        self.assertIn("Ran:", blocks)
        self.assertNotIn(throttled.detail, blocks["Ran:"])
        self.assertNotIn("Every nightly this watcher can see has run",
                         verdict.headline)

    def test_a_throttle_alone_files_no_card_on_an_ordinary_hour(self):
        readings = [nightly_watch.Reading("a · CI", nightly_watch.OK, "ok"),
                    self._throttled()]
        verdict = nightly_watch.evaluate(readings, owner="dreadnought-foundry",
                                         speak_throttled=False)
        self.assertFalse(verdict.alarm)
        self.assertEqual(verdict.state, nightly_watch.THROTTLED)
        self.assertEqual(verdict.title, "")
        self.assertNotIn("\n", verdict.headline)

    def test_a_throttle_is_said_on_the_re_confirm_hour_without_blaming_the_app(self):
        readings = [nightly_watch.Reading("a · CI", nightly_watch.OK, "ok"),
                    self._throttled()]
        verdict = nightly_watch.evaluate(readings, owner="dreadnought-foundry",
                                         speak_throttled=True)
        self.assertTrue(verdict.alarm)
        self.assertEqual(verdict.state, nightly_watch.THROTTLED)
        self.assertEqual(verdict.title, nightly_watch.title_for(
            nightly_watch.UNKNOWN_TITLE, "dreadnought-foundry"))
        self.assertNotIn("App", verdict.detail)
        self.assertNotIn("permission", verdict.detail.lower())
        self.assertIn("hourly request budget", verdict.detail)
        self.assertNotIn("\n", verdict.headline)

    def test_a_missing_nightly_still_alarms_every_hour_beside_a_throttle(self):
        late = nightly_watch.Reading("a · CI", nightly_watch.LATE, "a · CI: late")
        throttled = self._throttled("dreadnought-foundry/portico")
        for speak in (False, True):
            with self.subTest(speak_throttled=speak):
                verdict = nightly_watch.evaluate(
                    [late, throttled], owner="dreadnought-foundry",
                    speak_throttled=speak)
                self.assertTrue(verdict.alarm)
                self.assertEqual(verdict.state, nightly_watch.MISSING)
                self.assertEqual(verdict.title, nightly_watch.title_for(
                    nightly_watch.MISSING_TITLE, "dreadnought-foundry"))
                self.assertIn(throttled.detail,
                              _blocks(verdict.detail)[THROTTLED_BLOCK])

    def test_a_real_unknown_still_alarms_every_hour_beside_a_throttle(self):
        unknown = nightly_watch.Reading(
            "dreadnought-foundry/portico", nightly_watch.UNKNOWN,
            "dreadnought-foundry/portico: UNKNOWN — GitHub said: "
            + REFUSALS["403"])
        throttled = self._throttled()
        for speak in (False, True):
            with self.subTest(speak_throttled=speak):
                verdict = nightly_watch.evaluate(
                    [unknown, throttled], owner="dreadnought-foundry",
                    speak_throttled=speak)
                self.assertTrue(verdict.alarm)
                self.assertEqual(verdict.state, nightly_watch.UNKNOWN)
                self.assertEqual(verdict.title, nightly_watch.title_for(
                    nightly_watch.UNKNOWN_TITLE, "dreadnought-foundry"))
                self.assertIn(throttled.detail,
                              _blocks(verdict.detail)[THROTTLED_BLOCK])

    def _watch(self, now):
        """`main(["watch", …])` over a fleet whose only bad reading is a
        throttle — the job's own path — returning its GITHUB_OUTPUT."""
        readings = [nightly_watch.Reading("a · CI", nightly_watch.OK, "ok"),
                    self._throttled()]
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "output"
            out.write_text("")
            with mock.patch.object(nightly_watch, "roster",
                                   lambda *args: {}), \
                    mock.patch.object(nightly_watch, "collect",
                                      lambda api, **kw: readings), \
                    mock.patch.dict(os.environ, {"GITHUB_OUTPUT": str(out)}), \
                    mock.patch("sys.stdout"):
                nightly_watch.main(["watch", "--owner", "dreadnought-foundry",
                                    "--now", now])
            return dict(line.split("=", 1)
                        for line in out.read_text().splitlines())

    def test_the_job_speaks_of_a_throttle_only_on_the_re_confirm_hour(self):
        hour = nightly_watch.RECONFIRM_HOUR_UTC
        speaking = f"2026-10-09T{hour:02d}:23:00Z"
        ordinary = f"2026-10-09T{(hour + 11) % 24:02d}:23:00Z"
        self.assertTrue(nightly_watch.should_reconfirm(speaking))
        self.assertFalse(nightly_watch.should_reconfirm(ordinary))
        quiet = self._watch(ordinary)
        self.assertEqual(quiet["alarm"], "false")
        self.assertEqual(quiet["state"], nightly_watch.THROTTLED)
        said = self._watch(speaking)
        self.assertEqual(said["alarm"], "true")
        self.assertEqual(said["state"], nightly_watch.THROTTLED)

    def test_the_derivation_states_the_throttle_rule(self):
        derivation = nightly_watch.DERIVATION
        self.assertIn("hourly request budget", derivation)
        self.assertIn("not read this hour", derivation)
        self.assertNotIn("App", derivation)

    def test_the_workflow_q4_note_states_the_throttle_rule(self):
        text = WATCH_WORKFLOW.read_text()
        q4 = text[text.index("#   Q4"):text.index("#   Q5")]
        self.assertIn("hourly request budget", q4)
        self.assertIn("stops", q4)
        self.assertIn("re-confirm", q4)

    def test_the_readme_bullet_states_the_throttle_rule(self):
        text = (ROOT / "README.md").read_text()
        start = text.index("- **UNKNOWN never passes.**")
        bullet = text[start:text.index("\n- **", start)]
        self.assertIn("hourly request budget", bullet)
        self.assertIn("re-confirm", bullet)


# --------------------------------------------------------------------------- #
# 3e. a server error is retried, briefly (DRE-7352)                            #
# --------------------------------------------------------------------------- #


#: Watch run 38672076834's own answer for bureau-pipeline's
#: `smoke-setup-python-cached.yml`, word for word.
INCIDENT_503 = ("gh: No server is currently available to service your "
                "request. Sorry about that. Please try resubmitting your "
                "request and contact us if the problem persists. (HTTP 503)")


def _file_answer(text):
    """The gh CLI's stdout for a contents read of `text`."""
    return json.dumps({"encoding": "base64",
                       "content": base64.b64encode(text.encode()).decode()})


def _answers(*steps):
    """A gh stand-in answering `steps` in order, one per attempt: a string is
    gh's stdout, and anything else is a callable that raises. Every attempt is
    recorded in `.calls`."""
    queue = list(steps)

    def gh():
        gh.calls += 1
        step = queue.pop(0) if len(queue) > 1 else queue[0]
        return step if isinstance(step, str) else step()
    gh.calls = 0
    return gh


class _GhCli:
    """`gh_read` replaced by the gh CLI itself: `FakeGitHub`'s records come
    back as stdout, and `failing(path, attempt)` picks the attempts GitHub
    answers with the incident's 503 instead. Every read goes through the REAL
    `_gh_api` — this is what `main(["watch", …])` gets — and every attempt of
    every path is counted."""

    def __init__(self, repos, failing):
        self.github = FakeGitHub(repos)
        self.failing = failing
        self.calls = []

    def __call__(self, args, log=None):
        path = args[1]
        self.calls.append(path)
        if self.failing(path, self.calls.count(path)):
            _gh_fails(INCIDENT_503)()
        return json.dumps(self.github(path))

    def attempts(self, needle):
        return sum(1 for path in self.calls if needle in path)


class ServerErrorTest(unittest.TestCase):
    """Watch run 38672076834 (2026-10-15 02:38 UTC): GitHub answered one read
    of a workflow file with a 503 — "No server is currently available" — and
    the watcher filed `Nightly watcher cannot read a repo's CI` for an outage
    on GitHub's side that was over in seconds. A server error is now retried a
    few times before the subject is UNKNOWN, within a bound per run; every
    other refusal behaves exactly as it did."""

    PORTICO = "dreadnought-foundry/portico"
    SUBJECT = f"{PORTICO} · CI"

    def _fleet(self):
        return {self.PORTICO: FakeRepo(
            workflows={".github/workflows/ci.yml": ("CI", NIGHTLY_CI)},
            runs={"ci.yml": run_record(hours_ago=2)})}

    def test_the_incidents_503_then_a_good_answer_reads_ok(self):
        gh = _answers(_gh_fails(INCIDENT_503), _file_answer(NIGHTLY_CI))
        with mock.patch("sys.stderr"):
            readings = _GhAnswers(contents=gh).collect(self._fleet())
        self.assertEqual(_states(readings), {self.SUBJECT: nightly_watch.OK})
        self.assertFalse(nightly_watch.evaluate(readings).alarm)
        self.assertEqual(gh.calls, 2)

    def test_a_5xx_on_every_attempt_still_reads_unknown_and_alarms(self):
        gh = _answers(_gh_fails(INCIDENT_503))
        with mock.patch("sys.stderr"):
            readings = _GhAnswers(contents=gh).collect(self._fleet())
        self.assertEqual(_states(readings),
                         {self.SUBJECT: nightly_watch.UNKNOWN})
        verdict = nightly_watch.evaluate(readings)
        self.assertTrue(verdict.alarm)
        self.assertEqual(verdict.state, nightly_watch.UNKNOWN)
        self.assertEqual(gh.calls, gh_read_retry.ATTEMPTS)
        # GitHub's last answer is what the reading says, exactly as before.
        self.assertIn("(HTTP 503)", readings[0].detail)

    def test_only_a_5xx_is_attempted_more_than_once(self):
        """Counted at the read seam: each refusal `_gh_api` is handed, and how
        many times it asks. Only a 5xx is asked again — and only from GitHub's
        `(HTTP 5xx)` status, never from digits elsewhere in the message."""
        once = {
            "404": _gh_fails(NOT_FOUND),
            "403": _gh_fails(REFUSALS["403"]),
            "throttle": _gh_fails(REFUSALS["throttle"], rate_limited=True),
            "a throttle that says 503": _gh_fails(
                "gh: API rate limit exceeded (HTTP 503)", rate_limited=True),
            "stray digits": _gh_fails(
                "gh: Not Found (HTTP 404) for repos/o/r/contents/503.yml"),
            "empty": lambda: "",
            "not JSON": lambda: "<!DOCTYPE html><title>Unicorn</title>",
        }
        expected = {**{name: 1 for name in once},
                    "502": gh_read_retry.ATTEMPTS,
                    "503": gh_read_retry.ATTEMPTS}
        cases = {**once, "502": _gh_fails(REFUSALS["5xx"]),
                 "503": _gh_fails(INCIDENT_503)}
        for name, refusal in cases.items():
            with self.subTest(refusal=name):
                gh = _answers(refusal)
                with mock.patch.object(nightly_watch, "gh_read",
                                       lambda args, log=None: gh()), \
                        mock.patch("sys.stderr"):
                    with self.assertRaises(nightly_watch.Unreadable):
                        nightly_watch._gh_api("repos/o/r/contents/x.yml?ref=main")
                self.assertEqual(gh.calls, expected[name])

    def test_the_attempts_and_waits_are_the_read_seams_own(self):
        """Imported, never copied: the same three attempts, and the waits
        `backoff_seconds()` names — 15s then 45s by default."""
        self.assertIs(nightly_watch.ATTEMPTS, gh_read_retry.ATTEMPTS)
        self.assertIs(nightly_watch.backoff_seconds,
                      gh_read_retry.backoff_seconds)
        gh = _answers(_gh_fails(INCIDENT_503))
        env = {k: v for k, v in os.environ.items()
               if k != "BUREAU_GH_READ_BACKOFF"}
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(nightly_watch.time, "sleep") as sleep, \
                mock.patch.object(nightly_watch, "gh_read",
                                  lambda args, log=None: gh()), \
                mock.patch("sys.stderr"):
            with self.assertRaises(nightly_watch.Unreadable):
                nightly_watch._gh_api("repos/o/r/contents/x.yml?ref=main")
        self.assertEqual([c.args[0] for c in sleep.call_args_list],
                         list(gh_read_retry.BACKOFF_SECONDS))

    def test_each_retry_is_one_line_in_the_run_log_and_none_on_the_card(self):
        gh = _answers(_gh_fails(INCIDENT_503))
        log = io.StringIO()
        with mock.patch("sys.stderr", log):
            readings = _GhAnswers(contents=gh).collect(self._fleet())
        path = ("repos/dreadnought-foundry/portico/contents/"
                ".github/workflows/ci.yml?ref=main")
        lines = [line for line in log.getvalue().splitlines() if line]
        attempts = [f"attempt {n} of {gh_read_retry.ATTEMPTS}"
                    for n in range(1, gh_read_retry.ATTEMPTS)]
        self.assertEqual(len(lines), len(attempts), lines)
        for line, attempt in zip(lines, attempts):
            self.assertIn(path, line)
            self.assertIn(attempt, line)
            self.assertIn("(HTTP 503)", line)
        detail = nightly_watch.evaluate(readings).detail
        self.assertNotIn("attempt 1 of", detail)
        self.assertNotIn("retrying", detail)

    def _watch(self, repos, failing):
        """One `main(["watch", …])` — the job's own path — over `repos`, with
        gh answering through `_GhCli`. Returns the readings and the gh."""
        gh = _GhCli(repos, failing)
        seen = {}
        real = nightly_watch.collect

        def spy(api, **kw):
            seen["readings"] = real(api, **kw)
            return seen["readings"]

        roster = {name.split("/")[-1]: name for name in repos}
        with mock.patch.object(nightly_watch, "roster", lambda *a: roster), \
                mock.patch.object(nightly_watch, "collect", spy), \
                mock.patch.object(nightly_watch, "gh_read", gh), \
                mock.patch.dict(os.environ, {"GITHUB_OUTPUT": ""}), \
                mock.patch("sys.stdout"), mock.patch("sys.stderr"):
            nightly_watch.main(["watch", "--owner", "dreadnought-foundry",
                                "--now", NOW])
        return _states(seen["readings"]), gh

    def _two_repos(self):
        return {
            f"dreadnought-foundry/{name}": FakeRepo(
                workflows={".github/workflows/ci.yml": ("CI", NIGHTLY_CI)},
                runs={"ci.yml": run_record(hours_ago=2)})
            for name in ("alpha", "beta")
        }

    def test_one_run_spends_at_most_two_retry_waits(self):
        """alpha's file 5xxs on every attempt and spends the run's two waits;
        beta's 5xx later in the SAME run is attempted once and is UNKNOWN. The
        next run — a fresh `watch` — gets its two waits back."""
        self.assertEqual(nightly_watch.SERVER_ERROR_RETRIES_PER_RUN, 2)
        always = lambda path, attempt: "/contents/" in path  # noqa: E731
        for run in ("first", "next"):
            with self.subTest(run=run):
                states, gh = self._watch(self._two_repos(), always)
                self.assertEqual(states, {
                    "dreadnought-foundry/alpha · CI": nightly_watch.UNKNOWN,
                    "dreadnought-foundry/beta · CI": nightly_watch.UNKNOWN,
                })
                self.assertEqual(gh.attempts("alpha/contents/"),
                                 gh_read_retry.ATTEMPTS)
                self.assertEqual(gh.attempts("beta/contents/"), 1)

    def test_a_partly_spent_budget_still_retries_what_is_left(self):
        """alpha's file 5xxs once and then answers (one wait, OK); beta's
        5xxs every time and gets the one wait that is left: two attempts,
        then UNKNOWN."""
        def failing(path, attempt):
            if "alpha/contents/" in path:
                return attempt == 1
            return "beta/contents/" in path
        states, gh = self._watch(self._two_repos(), failing)
        self.assertEqual(states, {
            "dreadnought-foundry/alpha · CI": nightly_watch.OK,
            "dreadnought-foundry/beta · CI": nightly_watch.UNKNOWN,
        })
        self.assertEqual(gh.attempts("alpha/contents/"), 2)
        self.assertEqual(gh.attempts("beta/contents/"), 2)

    def test_every_watcher_read_retries_a_5xx(self):
        """The repo, the workflow list, the workflow file, the run listing and
        the last-changed commit all go through `_gh_api`, and a 5xx on the
        first attempt of any of them is read again and answers."""
        cases = {
            "repo": (lambda p: p == f"repos/{self.PORTICO}", {}),
            "workflow list": (lambda p: "/actions/workflows?" in p, {}),
            "workflow file": (lambda p: "/contents/" in p, {}),
            "run listing": (lambda p: "/runs?" in p, {}),
            "last-changed commit": (lambda p: "/commits?" in p, {"runs": {}}),
        }
        for name, (where, extra) in cases.items():
            with self.subTest(read=name):
                repo = {"workflows": {".github/workflows/ci.yml":
                                      ("CI", NIGHTLY_CI)},
                        "runs": {"ci.yml": run_record(hours_ago=2)}}
                repo.update(extra)
                states, gh = self._watch(
                    {self.PORTICO: FakeRepo(**repo)},
                    lambda p, attempt, w=where: w(p) and attempt == 1)
                self.assertNotIn(nightly_watch.UNKNOWN, states.values())
                self.assertTrue(any(gh.calls.count(p) == 2 and where(p)
                                    for p in gh.calls), gh.calls)

    def test_the_docstring_and_the_workflow_say_a_server_error_is_retried(self):
        self.assertIn("A SERVER ERROR IS RETRIED, BRIEFLY", nightly_watch.__doc__)
        text = WATCH_WORKFLOW.read_text()
        q4 = text[text.index("#   Q4"):text.index("#   Q5")]
        self.assertNotIn("A refusal is never retried past", q4)
        self.assertIn("server error", q4)


# --------------------------------------------------------------------------- #
# 4. one condition, one console alert (DRE-7456)                               #
# --------------------------------------------------------------------------- #
#
# The watcher used to file one deduplicated Linear card per condition per
# owner. It now raises one console alert per condition per owner through
# `scripts/pipeline_notice.py` — `nightly_watch:<owner>:did_not_run` for the
# missing nightly and `nightly_watch:<owner>:cannot_read` for the repo it could
# not read, both at WARN — and resolves the key when an hourly run finds the
# condition gone. The card it filed before is the client's fallback, exactly.


def _steps(workflow: Path) -> list:
    doc = yaml.safe_load(workflow.read_text())
    return [step for job in (doc.get("jobs") or {}).values()
            for step in (job.get("steps") or [])]


def _notice_steps(workflow: Path, verb: str) -> list:
    return [s for s in _steps(workflow)
            if f"pipeline_notice.py {verb}" in (s.get("run") or "")]


def _raise_step() -> dict:
    found = _notice_steps(WATCH_WORKFLOW, "raise")
    assert len(found) == 1, f"expected one raising step, got {len(found)}"
    return found[0]


def _resolve_step() -> dict:
    found = _notice_steps(WATCH_WORKFLOW, "resolve")
    assert len(found) == 1, f"expected one resolving step, got {len(found)}"
    return found[0]


#: A fake `scripts/pipeline_notice.py` and `scripts/linear_ops.py`: each call
#: is one JSON line in $FAKE_CALLS, the body file's text read at call time, and
#: `linear_ops.py find-open` answers $FAKE_FIND_OPEN — for every title, or for
#: $FAKE_FIND_OPEN_TITLE alone when that is set.
FAKE_SCRIPT = r'''
import json, os, sys
argv = sys.argv[1:]
call = {"script": os.path.basename(__file__), "argv": argv}
if "--body-file" in argv:
    with open(argv[argv.index("--body-file") + 1], encoding="utf-8") as fh:
        call["body"] = fh.read()
with open(os.environ["FAKE_CALLS"], "a", encoding="utf-8") as fh:
    fh.write(json.dumps(call) + "\n")
if argv[:1] == ["find-open"] and os.environ.get("FAKE_FIND_OPEN") \
        and os.environ.get("FAKE_FIND_OPEN_TITLE", argv[-1]) == argv[-1]:
    print(os.environ["FAKE_FIND_OPEN"])
'''


def _flag(argv: list, name: str) -> list:
    return [argv[i + 1] for i in range(len(argv) - 1) if argv[i] == name]


class _FakeClient:
    """A checkout holding the two fake scripts, and the steps run in it."""

    def __init__(self, directory: str):
        self.root = Path(directory)
        (self.root / "scripts").mkdir()
        for name in ("pipeline_notice.py", "linear_ops.py"):
            (self.root / "scripts" / name).write_text(FAKE_SCRIPT)
        self.temp = self.root / "runner-temp"
        self.temp.mkdir()
        self.log = self.root / "calls.jsonl"
        self.log.write_text("")

    def run(self, step: dict, env: dict, find_open: str = "",
            find_open_title: str = ""):
        import subprocess  # noqa: PLC0415 — only these tests run a shell
        script = self.root / "step.sh"
        script.write_text("set -eo pipefail\n" + step["run"])
        full = {k: v for k, v in os.environ.items()
                if k not in ("GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY")}
        full.update({"RUNNER_TEMP": str(self.temp),
                     "GITHUB_REPOSITORY": "dreadnought-foundry/bureau-pipeline",
                     "FAKE_CALLS": str(self.log),
                     "FAKE_FIND_OPEN": find_open})
        if find_open_title:
            full["FAKE_FIND_OPEN_TITLE"] = find_open_title
        full.update(env)
        proc = subprocess.run(["bash", str(script)], cwd=self.root, env=full,
                              capture_output=True, text=True)
        assert proc.returncode == 0, proc.stdout + proc.stderr
        return proc

    def calls(self, script: str | None = None) -> list:
        out = [json.loads(line) for line in self.log.read_text().splitlines()]
        return [c for c in out if script is None or c["script"] == script]


def _watch_outputs(readings, *, owner="EveryBite", now=NOW, temp: Path):
    """`main(["watch", …])` over `readings` — the job's own Decide step —
    returning its GITHUB_OUTPUT, with the title and body files in `temp`."""
    out = temp / "github-output"
    out.write_text("")
    with mock.patch.object(nightly_watch, "roster", lambda *args: {}), \
            mock.patch.object(nightly_watch, "collect",
                              lambda api, **kw: readings), \
            mock.patch.dict(os.environ, {"GITHUB_OUTPUT": str(out)}), \
            mock.patch("sys.stdout"):
        nightly_watch.main(["watch", "--owner", owner, "--now", now,
                            "--title-file", str(temp / "alarm-title.txt"),
                            "--body-file", str(temp / "alarm-body.md"),
                            "--sweep-dir", str(temp / "sweep")])
    return dict(line.split("=", 1) for line in out.read_text().splitlines())


#: Hours that are, and are not, the daily re-confirm tick.
SPEAKING = f"2026-10-09T{nightly_watch.RECONFIRM_HOUR_UTC:02d}:23:00Z"
ORDINARY = f"2026-10-09T{(nightly_watch.RECONFIRM_HOUR_UTC + 11) % 24:02d}:23:00Z"
RUN_URL = "https://github.com/dreadnought-foundry/bureau-pipeline/actions/runs/7"

MISSED = [nightly_watch.Reading("EveryBite/atlas · CI", nightly_watch.LATE,
                                "EveryBite/atlas · CI: 30h old.")]
UNREAD = [nightly_watch.Reading("EveryBite/atlas", nightly_watch.UNKNOWN,
                                "EveryBite/atlas: GitHub refused.")]
RAN = [nightly_watch.Reading("EveryBite/atlas · CI", nightly_watch.OK,
                             "EveryBite/atlas · CI: nightly ok.")]


def _readings(*states):
    return [nightly_watch.Reading(f"o/r{i} · CI", state, f"r{i}: {state}")
            for i, state in enumerate(states)]


class NoticeDecisionTest(unittest.TestCase):
    """Which key an hour raises and which it resolves. Pure."""

    def _plan(self, readings, speak_throttled=False):
        verdict = nightly_watch.evaluate(readings, owner="EveryBite",
                                         speak_throttled=speak_throttled)
        return nightly_watch.notice_actions(readings, verdict)

    def test_the_two_keys_are_the_contracts(self):
        self.assertEqual(nightly_watch.DID_NOT_RUN, "did_not_run")
        self.assertEqual(nightly_watch.CANNOT_READ, "cannot_read")

    def test_a_missed_nightly_raises_did_not_run(self):
        raised, resolved = self._plan(_readings(nightly_watch.LATE))
        self.assertEqual(raised, (nightly_watch.DID_NOT_RUN,))
        self.assertEqual(resolved, (nightly_watch.CANNOT_READ,),
                         "everything was read, so nothing is unreadable")

    def test_a_stuck_or_never_run_nightly_raises_did_not_run(self):
        for state in (nightly_watch.STUCK, nightly_watch.NEVER):
            with self.subTest(state=state):
                raised, _ = self._plan(_readings(state, nightly_watch.OK))
                self.assertEqual(raised, (nightly_watch.DID_NOT_RUN,))

    def test_an_unreadable_repo_raises_cannot_read(self):
        raised, resolved = self._plan(_readings(nightly_watch.UNKNOWN,
                                                nightly_watch.OK))
        self.assertEqual(raised, (nightly_watch.CANNOT_READ,))
        self.assertEqual(resolved, (), "a missing nightly may hide in the "
                                       "repo that could not be read")

    def test_a_missed_nightly_beside_an_unreadable_repo_resolves_neither(self):
        """The missing nightly takes the alert, as it took the card; the
        unreadable repo is named in its body and its own key is left as it
        stands — it still holds, so it is not resolved."""
        raised, resolved = self._plan(_readings(nightly_watch.LATE,
                                                nightly_watch.UNKNOWN))
        self.assertEqual(raised, (nightly_watch.DID_NOT_RUN,))
        self.assertEqual(resolved, ())

    def test_everything_ran_resolves_both(self):
        raised, resolved = self._plan(_readings(nightly_watch.OK,
                                                nightly_watch.WAITING))
        self.assertEqual(raised, ())
        self.assertEqual(resolved, (nightly_watch.DID_NOT_RUN,
                                    nightly_watch.CANNOT_READ))

    def test_nothing_to_watch_resolves_both(self):
        self.assertEqual(self._plan([]), ((), (nightly_watch.DID_NOT_RUN,
                                                 nightly_watch.CANNOT_READ)))

    def test_a_throttle_alone_on_an_ordinary_hour_touches_nothing(self):
        """Not read is not gone: neither key is resolved on a reading that
        could not see, and a throttle alone is not said this hour."""
        self.assertEqual(self._plan(_readings(nightly_watch.OK,
                                              nightly_watch.THROTTLED)),
                         ((), ()))

    def test_a_throttle_alone_on_the_re_confirm_hour_raises_cannot_read(self):
        self.assertEqual(
            self._plan(_readings(nightly_watch.OK, nightly_watch.THROTTLED),
                       speak_throttled=True),
            ((nightly_watch.CANNOT_READ,), ()))

    def test_the_raised_key_is_always_the_verdicts_title(self):
        """The key and the fallback card's title are one condition."""
        titles = {nightly_watch.DID_NOT_RUN: nightly_watch.MISSING_TITLE,
                  nightly_watch.CANNOT_READ: nightly_watch.UNKNOWN_TITLE}
        for states in ((nightly_watch.LATE,), (nightly_watch.UNKNOWN,),
                       (nightly_watch.NEVER, nightly_watch.UNKNOWN)):
            readings = _readings(*states)
            verdict = nightly_watch.evaluate(readings, owner="EveryBite")
            (raised,), _ = nightly_watch.notice_actions(readings, verdict)
            self.assertEqual(verdict.title,
                             nightly_watch.title_for(titles[raised], "EveryBite"))

    def test_the_decide_step_writes_the_plan_to_its_outputs(self):
        with tempfile.TemporaryDirectory() as directory:
            temp = Path(directory)
            missed = _watch_outputs(MISSED, temp=temp)
            ran = _watch_outputs(RAN, temp=temp)
            unread = _watch_outputs(UNREAD, temp=temp)
        self.assertEqual((missed["raise"], missed["resolve"]),
                         ("did_not_run", "cannot_read"))
        self.assertEqual((ran["raise"], ran["resolve"]),
                         ("", "did_not_run cannot_read"))
        self.assertEqual((unread["raise"], unread["resolve"]),
                         ("cannot_read", ""))


class NoticeStepsTest(unittest.TestCase):
    """The workflow's own steps, run as written against a fake client."""

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.client = _FakeClient(self._dir.name)

    def tearDown(self):
        self._dir.cleanup()

    def _hour(self, readings, *, now=ORDINARY, find_open=""):
        """One hourly run for EveryBite: Decide, then the steps it gates."""
        outputs = _watch_outputs(readings, now=now, temp=self.client.temp)
        env = {"OWNER": "EveryBite", "RUN_URL": RUN_URL,
               "RAISE": outputs["raise"], "RESOLVE": outputs["resolve"],
               "RECONFIRM": outputs["reconfirm"]}
        if outputs["raise"]:
            self.client.run(_raise_step(), env, find_open=find_open)
        if outputs["resolve"]:
            self.client.run(_resolve_step(), env, find_open=find_open)
        return outputs

    def test_a_missed_nightly_raises_did_not_run_and_creates_no_card(self):
        self._hour(MISSED)
        raised = self.client.calls("pipeline_notice.py")
        self.assertEqual(len([c for c in raised if c["argv"][0] == "raise"]), 1)
        call = next(c for c in raised if c["argv"][0] == "raise")
        self.assertEqual(_flag(call["argv"], "--notice"),
                         ["nightly_watch:EveryBite:did_not_run"])
        self.assertEqual(_flag(call["argv"], "--severity"), ["WARN"])
        self.assertEqual(_flag(call["argv"], "--title"), [nightly_watch.title_for(
            nightly_watch.MISSING_TITLE, "EveryBite")])
        self.assertEqual([c["argv"][0] for c in self.client.calls("linear_ops.py")
                          if c["argv"][0] != "find-open"], [],
                         "no card is created, and no comment posted")

    def test_the_raise_carries_todays_body(self):
        """The decision's body and the watch run, as the card carried them."""
        self._hour(MISSED)
        call = next(c for c in self.client.calls("pipeline_notice.py")
                    if c["argv"][0] == "raise")
        body = (self.client.temp / "alarm-body.md").read_text()
        self.assertEqual(call["body"], body + "\nWatch run: " + RUN_URL + "\n")

    def test_an_unreadable_repo_raises_cannot_read(self):
        self._hour(UNREAD)
        call = next(c for c in self.client.calls("pipeline_notice.py")
                    if c["argv"][0] == "raise")
        self.assertEqual(_flag(call["argv"], "--notice"),
                         ["nightly_watch:EveryBite:cannot_read"])
        self.assertEqual(_flag(call["argv"], "--severity"), ["WARN"])
        self.assertEqual(_flag(call["argv"], "--title"), [nightly_watch.title_for(
            nightly_watch.UNKNOWN_TITLE, "EveryBite")])

    def test_a_later_run_finding_it_gone_resolves_the_key(self):
        self._hour(MISSED)
        self._hour(UNREAD)
        self._hour(RAN)
        resolves = [c["argv"] for c in self.client.calls("pipeline_notice.py")
                    if c["argv"][0] == "resolve"]
        self.assertIn(["resolve", "--notice", "nightly_watch:EveryBite:did_not_run"],
                      resolves)
        self.assertIn(["resolve", "--notice", "nightly_watch:EveryBite:cannot_read"],
                      resolves)
        for argv in resolves:
            self.assertNotIn("--recovery-title", argv, "a WARN carries no all-clear")

    def test_a_run_finding_it_gone_raises_nothing(self):
        self._hour(RAN)
        self.assertEqual([c for c in self.client.calls()
                          if c["argv"][0] != "resolve"], [])

    def test_the_fallback_is_exactly_todays_card(self):
        """Title, lane `Planning` (`linear_ops.py create`'s default) and
        `repo:bureau-pipeline`, derived from the run's own repository as the
        card's `--repo` was."""
        for readings, base in ((MISSED, nightly_watch.MISSING_TITLE),
                               (UNREAD, nightly_watch.UNKNOWN_TITLE)):
            with self.subTest(base=base):
                self.client.log.write_text("")
                self._hour(readings)
                call = next(c for c in self.client.calls("pipeline_notice.py")
                            if c["argv"][0] == "raise")
                title = nightly_watch.title_for(base, "EveryBite")
                self.assertEqual(_flag(call["argv"], "--fallback-title"), [title])
                self.assertEqual(_flag(call["argv"], "--fallback-lane"), ["Planning"])
                self.assertEqual(_flag(call["argv"], "--fallback-label"),
                                 ["repo:bureau-pipeline"])
        self.assertIn('basename "$GITHUB_REPOSITORY"', _raise_step()["run"])

    def test_the_re_confirm_hour_raises_the_same_key_again(self):
        """Once a day the standing alarm is said again, as a raise of the same
        key — the console answers `repeat` and delivers nothing — even while
        the fallback card from an outage of the door is open."""
        self._hour(MISSED, now=SPEAKING, find_open="DRE-41")
        call = next(c for c in self.client.calls("pipeline_notice.py")
                    if c["argv"][0] == "raise")
        self.assertEqual(_flag(call["argv"], "--notice"),
                         ["nightly_watch:EveryBite:did_not_run"])

    def test_an_open_fallback_card_is_not_said_again_off_the_re_confirm_hour(self):
        """While the door was down the client filed today's card. On any other
        hour that card is standing and nothing is said — the card's comment
        cadence stays once a day, as it was."""
        self._hour(MISSED, now=ORDINARY, find_open="DRE-41")
        self.assertEqual([c for c in self.client.calls("pipeline_notice.py")
                          if c["argv"][0] == "raise"], [])
        self.assertEqual([c["argv"][0] for c in self.client.calls("linear_ops.py")],
                         ["find-open"])

    def test_the_first_finding_is_raised_on_whichever_hour_it_is_found(self):
        self._hour(MISSED, now=ORDINARY)
        self.assertEqual(len([c for c in self.client.calls("pipeline_notice.py")
                              if c["argv"][0] == "raise"]), 1)


class NoticeWiringTest(unittest.TestCase):
    """The job grants the token the door reads, and files no card itself."""

    def setUp(self):
        self.doc = yaml.safe_load(WATCH_WORKFLOW.read_text())

    def test_the_watch_job_grants_id_token_write_and_keeps_its_reads(self):
        self.assertEqual(self.doc["jobs"]["watch"].get("permissions"),
                         {"contents": "read", "actions": "read",
                          "id-token": "write"})

    def test_every_raising_or_resolving_step_reads_the_console_url(self):
        steps = _notice_steps(WATCH_WORKFLOW, "raise") \
            + _notice_steps(WATCH_WORKFLOW, "resolve")
        self.assertEqual(len(steps), 2)
        for step in steps:
            self.assertEqual((step.get("env") or {}).get("BUREAU_READ_URL"),
                             "${{ vars.BUREAU_READ_URL }}", step.get("name"))

    def test_the_steps_run_in_the_watch_job(self):
        names = [s.get("name") for s in self.doc["jobs"]["watch"]["steps"]]
        self.assertIn(_raise_step()["name"], names)
        self.assertIn(_resolve_step()["name"], names)

    def test_the_steps_are_gated_on_the_decision(self):
        self.assertEqual(_raise_step().get("if"),
                         "steps.decide.outputs.raise != ''")
        self.assertEqual(_resolve_step().get("if"),
                         "steps.decide.outputs.resolve != ''")
        env = {**_raise_step()["env"], **_resolve_step()["env"]}
        self.assertEqual(env["RAISE"], "${{ steps.decide.outputs.raise }}")
        self.assertEqual(env["RESOLVE"], "${{ steps.decide.outputs.resolve }}")
        self.assertEqual(env["OWNER"], "${{ matrix.owner }}")

    def test_no_card_is_created_or_commented_on_by_the_workflow(self):
        text = WATCH_WORKFLOW.read_text()
        self.assertNotIn("linear_ops.py create", text)
        self.assertNotIn("linear_ops.py comment", text)

    def test_the_notice_writers_report_reads_it_as_repointed(self):
        import subprocess  # noqa: PLC0415
        out = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "notice_writers.py"), "report"],
            cwd=ROOT, capture_output=True, text=True, check=True).stdout
        self.assertIn("notice-writers: nightly-watch repointed", out.splitlines())


class AlarmMechanismTest(unittest.TestCase):
    """One condition, one key — and one title for the fallback card."""

    def test_one_condition_one_title_so_the_card_dedups(self):
        """`find-open` matches on equality, so a title that moved with the
        numbers would mint a fresh fallback card every hour."""
        one = nightly_watch.evaluate(
            [nightly_watch.Reading("a · CI", nightly_watch.LATE, "late")],
            owner="dreadnought-foundry")
        many = nightly_watch.evaluate(
            [nightly_watch.Reading("a · CI", nightly_watch.LATE, "late"),
             nightly_watch.Reading("b · CI", nightly_watch.NEVER, "never")],
            owner="dreadnought-foundry")
        self.assertEqual(one.title, many.title)
        self.assertIn("dreadnought-foundry", one.title)

    def test_each_owner_gets_its_own_title(self):
        """Three owners, three concurrent matrix jobs. One shared title and two
        of them would race to create the same card."""
        self.assertNotEqual(
            nightly_watch.evaluate(
                [nightly_watch.Reading("a · CI", nightly_watch.NEVER, "n")],
                owner="EveryBite").title,
            nightly_watch.evaluate(
                [nightly_watch.Reading("a · CI", nightly_watch.NEVER, "n")],
                owner="DeltaSolv").title,
        )

    def test_a_standing_alarm_is_re_confirmed_daily_not_hourly(self):
        """The watcher runs hourly so a missing nightly is FOUND within the
        hour. Saying it again on an open fallback card is a different cadence:
        24 comments a day on one standing card is the inbox this programme
        exists to escape."""
        self.assertEqual(nightly_watch.RECONFIRM_AFTER_HOURS, 24.0)
        speaks = [hour for hour in range(24)
                  if nightly_watch.should_reconfirm(
                      now=f"2026-09-25T{hour:02d}:30:00Z")]
        self.assertEqual(len(speaks), 1)

    def test_the_headline_is_one_line(self):
        """It goes through GITHUB_OUTPUT, which is line-based."""
        verdict = nightly_watch.evaluate([
            nightly_watch.Reading("a · CI", nightly_watch.LATE, "late"),
            nightly_watch.Reading("b · CI", nightly_watch.NEVER, "never"),
        ])
        self.assertNotIn("\n", verdict.headline)

    def test_the_elapsed_time_is_phrased_by_the_one_formatter(self):
        """Same sentence shape as the channel alarm had, from the same code."""
        self.assertIs(nightly_watch.hours_since, cron_clock.hours_since)
        self.assertIs(nightly_watch.elapsed, cron_clock.elapsed_days)


class WiringTest(unittest.TestCase):
    """The watcher runs on its own schedule and can change nothing it watches."""

    def setUp(self):
        self.doc = yaml.safe_load(WATCH_WORKFLOW.read_text())
        self.on = check_workflow_watchers.on_block(self.doc)

    def test_it_runs_hourly_on_a_schedule_of_its_own(self):
        """It must not depend on the repos it watches running anything."""
        crons = [entry["cron"] for entry in self.on["schedule"]]
        self.assertEqual(len(crons), 1)
        minute, hour, dom, month, dow = crons[0].split()
        self.assertEqual((hour, dom, month, dow), ("*", "*", "*", "*"))
        self.assertNotEqual(minute, "0", "off the hour — GitHub delays "
                                         "scheduled jobs hardest at :00")

    def test_the_cron_and_the_declared_interval_agree(self):
        self.assertEqual(
            cron_clock.cron_interval_hours(self.on["schedule"][0]["cron"]),
            nightly_watch.INTERVAL_HOURS,
        )

    def test_it_holds_no_write_on_what_it_watches(self):
        """An alarm that can change what it watches is not an alarm. The one
        token it may mint beyond reading is the OIDC token the console's
        notice door reads, granted to the watch job alone."""
        self.assertEqual(self.doc["permissions"], {"contents": "read",
                                                   "actions": "read"})
        for name, job in self.doc["jobs"].items():
            granted = job.get("permissions") or {}
            self.assertEqual({k: v for k, v in granted.items()
                              if v != "read" and k != "id-token"}, {}, name)
        text = WATCH_WORKFLOW.read_text()
        for forbidden in ("git push", "--method POST", "--method PUT",
                          "--method DELETE", "gh workflow run"):
            self.assertNotIn(forbidden, text)

    def test_the_medic_watches_it(self):
        """A red watcher is a watchdog nobody is watching — and
        `check_workflow_watchers.py` fails the build without this."""
        medic = yaml.safe_load(MEDIC_STUB.read_text())
        watched = check_workflow_watchers.on_block(medic)["workflow_run"]["workflows"]
        self.assertIn(self.doc["name"], watched)

    def test_the_owner_matrix_comes_from_the_roster(self):
        """One App installation token per owner (premortem Q1/Q2 — the
        groomer's per-owner token step keeps the same shape). The owners are
        computed from `config/repo-map.json`, so a repo onboarded into the
        map is watched with no second edit."""
        text = WATCH_WORKFLOW.read_text()
        self.assertIn("nightly_watch.py owners", text)
        self.assertIn("matrix.owner", text)

    def test_it_runs_the_decision_module(self):
        self.assertIn("nightly_watch.py watch", WATCH_WORKFLOW.read_text())


# --------------------------------------------------------------------------- #
# 4b. a repo whose sweep stops running (DRE-9866)                              #
# --------------------------------------------------------------------------- #
#
# DeltaSolv's `Reconcile` — scheduled every 15 minutes — did not run between
# 05:39Z and 17:03Z on 2026-12-08, and nothing said so: a pull request whose
# review was cut off waited 11 hours for the sweep to come back and re-run it.
# Nightly Watch already reads every workflow file of every roster repo, so it
# finds each repo's sweep by derivation — a scheduled workflow whose job calls
# bureau-pipeline's reusable `reconcile.yml`, at any ref — reads its newest
# run, and raises one console alert per repository,
# `nightly_watch:<roster-slug>:sweep_silent`, once that run is older than
# `silent_after_minutes` in `config/sweep-watch.json`.

SELF_RECONCILE = ROOT / ".github" / "workflows" / "self-reconcile.yml"
REUSABLE_RECONCILE = ROOT / ".github" / "workflows" / "reconcile.yml"
SWEEP_WATCH_CONFIG = ROOT / "config" / "sweep-watch.json"
NOTICE_WRITERS = ROOT / "config" / "notice-writers.json"

#: A fleet repo's sweep stub: a schedule, and one job calling the reusable
#: sweep. The shape every onboarded repo carries.
SWEEP_STUB = """
name: Reconcile
on:
  schedule:
    - cron: "*/15 * * * *"
  repository_dispatch:
    types: [bureau-sweep]
  workflow_dispatch:
jobs:
  reconcile:
    uses: dreadnought-foundry/bureau-pipeline/.github/workflows/reconcile.yml@stable
    secrets: inherit
"""

#: The same caller with no schedule: dispatched by hand only, so not a sweep.
UNSCHEDULED_CALLER = """
name: Reconcile by hand
on:
  workflow_dispatch:
jobs:
  reconcile:
    uses: dreadnought-foundry/bureau-pipeline/.github/workflows/reconcile.yml@main
"""

#: A scheduled workflow calling a reusable `reconcile.yml` that is not
#: bureau-pipeline's. Not this fleet's sweep.
SOMEONE_ELSES_SWEEP = """
name: Reconcile
on:
  schedule:
    - cron: "*/15 * * * *"
jobs:
  reconcile:
    uses: someone-else/other-pipeline/.github/workflows/reconcile.yml@main
"""

DELTASOLV = "DeltaSolv/deltasolv"
ATLAS = "EveryBite/atlas"
BOOKS = "EveryBite/books"
SWEEP_PATH = ".github/workflows/reconcile.yml"


def _sweep_repo(minutes=None, *, event="schedule", conclusion="success",
                workflows=None, arm=None, **kw):
    """A roster repo whose only workflow is its sweep stub, with its newest
    run `minutes` old (no run at all when None). `arm` is a dispatched run's
    `call / arm` conclusion (DRE-10741)."""
    runs = {}
    if minutes is not None:
        runs["reconcile.yml"] = run_record(hours_ago=minutes / 60.0, event=event,
                                           conclusion=conclusion, arm=arm)
    return FakeRepo(
        workflows=workflows or {SWEEP_PATH: ("Reconcile", SWEEP_STUB)},
        runs=runs, **kw)


def _sweep_subject(repo, name="Reconcile"):
    return f"{repo} · {name}"


def _plan_for(readings, owner="EveryBite"):
    verdict = nightly_watch.evaluate(readings, owner=owner)
    return nightly_watch.notice_actions(readings, verdict)


def _key(slug):
    return f"{nightly_watch.SWEEP_SILENT}:{slug}"


class SweepDerivationTest(unittest.TestCase):
    """A sweep is found from its file, never from its name."""

    def test_a_scheduled_caller_of_the_reusable_sweep_is_a_sweep(self):
        self.assertIs(nightly_watch.is_sweep(SWEEP_STUB), True)

    def test_any_ref_of_the_reusable_sweep_counts(self):
        for ref in ("main", "stable", "v3", "3d3c42e5aac5ba805825da76410c181273ba90b1"):
            with self.subTest(ref=ref):
                self.assertIs(nightly_watch.is_sweep(
                    SWEEP_STUB.replace("@stable", f"@{ref}")), True)

    def test_this_repos_own_sweep_is_a_sweep_and_the_reusable_one_is_not(self):
        """`self-reconcile.yml` is bureau-pipeline's sweep; `reconcile.yml`
        here is the reusable workflow every sweep calls, with no schedule."""
        self.assertIs(nightly_watch.is_sweep(SELF_RECONCILE.read_text()), True)
        self.assertIs(nightly_watch.is_sweep(REUSABLE_RECONCILE.read_text()), False)

    def test_a_caller_without_a_schedule_is_not_a_sweep(self):
        self.assertIs(nightly_watch.is_sweep(UNSCHEDULED_CALLER), False)

    def test_a_scheduled_workflow_that_calls_something_else_is_not_a_sweep(self):
        self.assertIs(nightly_watch.is_sweep(SWEEP), False)
        self.assertIs(nightly_watch.is_sweep(SOMEONE_ELSES_SWEEP), False)
        self.assertIs(nightly_watch.is_sweep(NIGHTLY_CI), False)

    def test_a_file_that_is_not_yaml_is_unknown(self):
        self.assertIsNone(nightly_watch.is_sweep(BROKEN))

    def test_a_call_with_no_ref_is_not_a_sweep(self):
        for uses in ("reconcile.yml", "reconcile.yml@", "reconcile.yml@  "):
            with self.subTest(uses=uses):
                self.assertIs(nightly_watch.is_sweep(SWEEP_STUB.replace(
                    "reconcile.yml@stable", uses)), False)

    def test_the_callee_is_compared_without_regard_to_case(self):
        """GitHub names repositories without regard to case, and so does
        `SWEEP_CALLEE`'s compare."""
        self.assertIs(nightly_watch.is_sweep(SWEEP_STUB.replace(
            "dreadnought-foundry/bureau-pipeline/.github/workflows/reconcile.yml@stable",
            "Dreadnought-Foundry/bureau-pipeline/.github/workflows/reconcile.yml@main")),
            True)

    def test_the_sweep_is_found_by_derivation_not_by_name(self):
        """The decoy is called `Reconcile` in `reconcile.yml` and is not a
        sweep; the sweep is `Mover` in `keep-moving.yml`."""
        repos = {DELTASOLV: FakeRepo(
            workflows={
                SWEEP_PATH: ("Reconcile", SWEEP),
                ".github/workflows/keep-moving.yml": ("Mover", SWEEP_STUB),
            },
            runs={"keep-moving.yml": run_record(hours_ago=0.2, event="schedule")})}
        readings, api = _collect(repos)
        self.assertEqual(_states(readings),
                         {_sweep_subject(DELTASOLV, "Mover"): nightly_watch.SWEPT})

    def test_finding_the_sweep_costs_no_extra_file_read(self):
        readings, api = _collect({DELTASOLV: _sweep_repo(10)})
        contents = [p for p in api.paths if "/contents/" in p]
        self.assertEqual(contents, [f"repos/{DELTASOLV}/contents/{SWEEP_PATH}?ref=main"])


class SweepReadingTest(unittest.TestCase):
    """The newest run on the default branch, judged against the threshold."""

    def test_a_sweep_older_than_the_threshold_raises_its_repos_key(self):
        """The first criterion, RED first: a silent sweep raises
        `nightly_watch:<slug>:sweep_silent`, and the body names the repo and
        the age of its newest run."""
        readings, _ = _collect({DELTASOLV: _sweep_repo(90)})
        self.assertEqual(_states(readings),
                         {_sweep_subject(DELTASOLV): nightly_watch.SILENT})
        raised, resolved = _plan_for(readings, owner="DeltaSolv")
        self.assertIn(_key("deltasolv"), raised)
        self.assertNotIn(_key("deltasolv"), resolved)
        title, body = nightly_watch.sweep_notice(readings, "deltasolv")
        self.assertEqual(title,
                         f"A repo's sweep has stopped running — {DELTASOLV}")
        self.assertIn(DELTASOLV, body)
        self.assertIn("90 minutes", body)

    def test_a_fresh_sweep_raises_nothing_and_resolves_its_key(self):
        readings, _ = _collect({DELTASOLV: _sweep_repo(10)})
        self.assertEqual(_states(readings),
                         {_sweep_subject(DELTASOLV): nightly_watch.SWEPT})
        raised, resolved = _plan_for(readings, owner="DeltaSolv")
        self.assertEqual(raised, ())
        self.assertIn(_key("deltasolv"), resolved)

    def test_the_body_names_the_event_the_threshold_and_a_disabled_state(self):
        readings, _ = _collect({DELTASOLV: _sweep_repo(
            90, event="repository_dispatch", arm="success",
            states={SWEEP_PATH: "disabled_inactivity"})})
        _, body = nightly_watch.sweep_notice(readings, "deltasolv")
        self.assertIn("repository_dispatch", body)
        self.assertIn("60 minutes", body)
        self.assertIn("disabled_inactivity", body)

    def test_an_active_workflow_state_is_not_named(self):
        readings, _ = _collect({DELTASOLV: _sweep_repo(90)})
        _, body = nightly_watch.sweep_notice(readings, "deltasolv")
        self.assertNotIn("`active`", body)

    def test_the_run_listing_is_one_page_with_no_event_filter(self):
        _, api = _collect({DELTASOLV: _sweep_repo(10)})
        runs = [p for p in api.paths if "/runs?" in p]
        self.assertEqual(runs, [
            f"repos/{DELTASOLV}/actions/workflows/reconcile.yml/runs"
            f"?per_page={nightly_watch.RUNS_PAGE}"])
        self.assertNotIn("event=", runs[0])

    def test_a_repository_dispatch_run_whose_arm_ran_is_a_full_sweep(self):
        """The clock's own sweep (DRE-10741): dispatched with no reason, so
        the reusable sweep's `arm` job runs."""
        readings, _ = _collect({DELTASOLV: _sweep_repo(
            10, event="repository_dispatch", arm="success")})
        self.assertEqual(_states(readings),
                         {_sweep_subject(DELTASOLV): nightly_watch.SWEPT})

    def test_a_red_run_is_still_a_run(self):
        readings, _ = _collect({DELTASOLV: _sweep_repo(10, conclusion="failure")})
        self.assertEqual(_states(readings),
                         {_sweep_subject(DELTASOLV): nightly_watch.SWEPT})

    def test_the_newest_run_on_the_default_branch_is_what_is_read(self):
        """A dispatch on a working branch five minutes ago is not the sweep
        running on main."""
        repo = _sweep_repo()
        repo.runs["reconcile.yml"] = [
            run_record(hours_ago=5 / 60, head_branch="probe", event="workflow_dispatch"),
            run_record(hours_ago=1.5, event="schedule"),
        ]
        readings, _ = _collect({DELTASOLV: repo})
        self.assertEqual(_states(readings),
                         {_sweep_subject(DELTASOLV): nightly_watch.SILENT})

    def test_a_sweep_with_no_run_yet_waits_until_its_file_is_older_than_the_threshold(self):
        young, _ = _collect({DELTASOLV: _sweep_repo(changed={SWEEP_PATH: 0.5})})
        self.assertEqual(_states(young),
                         {_sweep_subject(DELTASOLV): nightly_watch.SWEEP_WAITING})
        self.assertEqual(_plan_for(young)[0], ())
        self.assertNotIn(_key("deltasolv"), _plan_for(young)[1])

        old, _ = _collect({DELTASOLV: _sweep_repo(changed={SWEEP_PATH: 2.0})})
        self.assertEqual(_states(old),
                         {_sweep_subject(DELTASOLV): nightly_watch.SILENT})
        self.assertIn(_key("deltasolv"), _plan_for(old)[0])

    def test_an_undated_first_run_is_unknown(self):
        readings, _ = _collect({DELTASOLV: _sweep_repo(commits_unreadable=True)})
        self.assertEqual(_states(readings),
                         {_sweep_subject(DELTASOLV): nightly_watch.UNKNOWN})
        raised, resolved = _plan_for(readings)
        self.assertNotIn(_key("deltasolv"), raised + resolved)


class SweepThresholdTest(unittest.TestCase):
    """`silent_after_minutes` in `config/sweep-watch.json`, never a literal."""

    def test_the_setting_is_60_minutes_with_a_readme(self):
        doc = json.loads(SWEEP_WATCH_CONFIG.read_text())
        self.assertEqual(doc["silent_after_minutes"], 60)
        self.assertIn("_readme", doc)
        self.assertEqual(nightly_watch.silent_after_minutes(), 60)

    def test_the_watch_reads_the_setting(self):
        """Move the setting and the same 90-minute-old run moves with it."""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sweep-watch.json"
            path.write_text(json.dumps({"_readme": "x", "silent_after_minutes": 120}))
            with mock.patch.object(nightly_watch, "SWEEP_WATCH", path):
                readings, _ = _collect({DELTASOLV: _sweep_repo(90)})
        self.assertEqual(_states(readings),
                         {_sweep_subject(DELTASOLV): nightly_watch.SWEPT})

    def test_an_unusable_setting_is_refused_not_guessed(self):
        for value in (None, 0, -5, "60", True):
            with self.subTest(value=value), tempfile.TemporaryDirectory() as d:
                path = Path(d) / "sweep-watch.json"
                path.write_text(json.dumps({"silent_after_minutes": value}))
                with self.assertRaises(ValueError):
                    nightly_watch.silent_after_minutes(path)


class DeltaSolvNightTest(unittest.TestCase):
    """The night of 2026-12-08, replayed: the newest run at 05:39Z, nothing
    until 17:03Z. The 07:23Z watch raises; the first watch after 17:03Z
    resolves."""

    LAST = "2026-12-08T05:39:03Z"
    BACK = "2026-12-08T17:03:46Z"

    def _hour(self, now, created_at, event):
        repo = _sweep_repo()
        # A full sweep: a dispatched one ran `arm` (DRE-10741).
        repo.runs["reconcile.yml"] = {"id": next(_RUN_IDS), "status": "completed",
                                      "conclusion": "success",
                                      "event": event, "created_at": created_at,
                                      "jobs": arm_jobs("success")}
        readings, _ = _collect({DELTASOLV: repo}, now=now)
        return readings, _plan_for(readings, owner="DeltaSolv")

    def test_the_0723_watch_raises(self):
        readings, (raised, resolved) = self._hour(
            "2026-12-08T07:23:00Z", self.LAST, "repository_dispatch")
        self.assertIn(_key("deltasolv"), raised)
        _, body = nightly_watch.sweep_notice(readings, "deltasolv")
        self.assertIn("104 minutes", body)

    def test_the_0623_watch_is_still_inside_the_threshold(self):
        _, (raised, resolved) = self._hour(
            "2026-12-08T06:23:00Z", self.LAST, "repository_dispatch")
        self.assertEqual(raised, ())

    def test_every_watch_of_the_gap_keeps_it_raised(self):
        for hour in range(7, 17):
            with self.subTest(hour=hour):
                _, (raised, _) = self._hour(
                    f"2026-12-08T{hour:02d}:23:00Z", self.LAST, "repository_dispatch")
                self.assertIn(_key("deltasolv"), raised)

    def test_the_first_watch_after_1703_resolves(self):
        _, (raised, resolved) = self._hour(
            "2026-12-08T17:23:00Z", self.BACK, "schedule")
        self.assertEqual(raised, ())
        self.assertIn(_key("deltasolv"), resolved)


class SweepPerRepoTest(unittest.TestCase):
    """One alert per repository, never per owner."""

    def test_two_silent_repos_under_one_owner_raise_two_keys(self):
        readings, _ = _collect({ATLAS: _sweep_repo(90), BOOKS: _sweep_repo(200)})
        raised, _ = _plan_for(readings)
        self.assertEqual(raised, (_key("atlas"), _key("books")))
        self.assertEqual(nightly_watch.sweep_notice(readings, "atlas")[0],
                         f"A repo's sweep has stopped running — {ATLAS}")
        self.assertEqual(nightly_watch.sweep_notice(readings, "books")[0],
                         f"A repo's sweep has stopped running — {BOOKS}")
        _, body = nightly_watch.sweep_notice(readings, "atlas")
        self.assertNotIn(BOOKS, body, "each body is its own repo's")

    def test_one_recovering_resolves_only_its_own_key(self):
        readings, _ = _collect({ATLAS: _sweep_repo(10), BOOKS: _sweep_repo(200)})
        raised, resolved = _plan_for(readings)
        self.assertEqual(raised, (_key("books"),))
        self.assertIn(_key("atlas"), resolved)
        self.assertNotIn(_key("books"), resolved)

    def test_the_key_uses_the_roster_slug(self):
        readings, _ = _collect({DELTASOLV: _sweep_repo(90)},
                               roster={"delta-slug": DELTASOLV})
        self.assertEqual(_plan_for(readings)[0], (_key("delta-slug"),))

    def test_the_per_owner_keys_are_unchanged(self):
        self.assertEqual(nightly_watch.DID_NOT_RUN, "did_not_run")
        self.assertEqual(nightly_watch.CANNOT_READ, "cannot_read")
        self.assertEqual(nightly_watch.SWEEP_SILENT, "sweep_silent")


class SweepUnknownTest(unittest.TestCase):
    """Unknown never clears, and a throttle stays a throttle."""

    def _refusing(self, where, throttled=False):
        class Refuses(FakeGitHub):
            def __call__(self, path):
                if where(path):
                    self.paths.append(path)
                    raise nightly_watch.Unreadable("GitHub refused",
                                                   throttled=throttled)
                return super().__call__(path)
        return Refuses

    def _assert_untouched(self, readings, state):
        self.assertEqual(_states(readings), {_sweep_subject(DELTASOLV): state})
        raised, resolved = _plan_for(readings)
        self.assertNotIn(_key("deltasolv"), raised)
        self.assertNotIn(_key("deltasolv"), resolved)
        return raised

    def test_an_unreadable_run_listing_neither_raises_nor_resolves(self):
        api = self._refusing(lambda p: "/runs?" in p)({DELTASOLV: _sweep_repo(10)})
        readings = nightly_watch.collect(api, roster={"deltasolv": DELTASOLV}, now=NOW)
        raised = self._assert_untouched(readings, nightly_watch.UNKNOWN)
        self.assertEqual(raised, (nightly_watch.CANNOT_READ,),
                         "an unreadable sweep is the existing cannot_read")

    def test_a_throttled_run_listing_neither_raises_nor_resolves(self):
        api = _ThrottledAt({DELTASOLV: _sweep_repo(10)}, lambda p: "/runs?" in p)
        readings = nightly_watch.collect(api, roster={"deltasolv": DELTASOLV}, now=NOW)
        self._assert_untouched(readings, nightly_watch.THROTTLED)

    def test_an_unreadable_sweep_file_neither_raises_nor_resolves(self):
        readings, _ = _collect({DELTASOLV: _sweep_repo(
            90, unreadable_files={SWEEP_PATH})})
        self._assert_untouched(readings, nightly_watch.UNKNOWN)

    def test_a_run_listing_with_no_list_is_unknown(self):
        class NoList(FakeGitHub):
            def __call__(self, path):
                if "/runs?" in path:
                    return {"message": "?"}
                return super().__call__(path)
        api = NoList({DELTASOLV: _sweep_repo(10)})
        readings = nightly_watch.collect(api, roster={"deltasolv": DELTASOLV}, now=NOW)
        self._assert_untouched(readings, nightly_watch.UNKNOWN)

    def test_an_undated_newest_run_neither_raises_nor_resolves(self):
        """An unreadable creation time is never "it just ran": the reading is
        UNKNOWN, and the live alert stays as it is (DRE-4867 in reverse)."""
        for created_at in (UNDATED, "not a date", ""):
            with self.subTest(created_at=created_at):
                repo = _sweep_repo()
                repo.runs["reconcile.yml"] = run_record(created_at=created_at)
                readings, _ = _collect({DELTASOLV: repo})
                self._assert_untouched(readings, nightly_watch.UNKNOWN)

    def test_a_fresh_sweep_beside_an_unread_workflow_does_not_resolve(self):
        """A repo read only in part this hour clears nothing: its sweep ran,
        but another of its workflows came back unread or throttled. The
        nightly is `tests.yml`, read after `reconcile.yml`, because a throttle
        stops every read after it and the sweep must have been read."""
        def beside_ci(**kw):
            repo = _sweep_repo(10, workflows={
                SWEEP_PATH: ("Reconcile", SWEEP_STUB),
                ".github/workflows/tests.yml": ("Tests", NIGHTLY_CI),
            }, **kw)
            repo.runs["tests.yml"] = run_record(hours_ago=2)
            return {DELTASOLV: repo}

        def nightly_runs(p):
            return "/tests.yml/runs?" in p

        cases = {
            "an unreadable nightly file": FakeGitHub(
                beside_ci(unreadable_files={".github/workflows/tests.yml"})),
            "an unreadable nightly run listing":
                self._refusing(nightly_runs)(beside_ci()),
            "a throttled nightly run listing":
                self._refusing(nightly_runs, throttled=True)(beside_ci()),
        }
        for case, api in cases.items():
            with self.subTest(case=case):
                readings = nightly_watch.collect(
                    api, roster={"deltasolv": DELTASOLV}, now=NOW)
                states = _states(readings)
                self.assertEqual(states[_sweep_subject(DELTASOLV)],
                                 nightly_watch.SWEPT)
                self.assertTrue(set(states.values())
                                & {nightly_watch.UNKNOWN, nightly_watch.THROTTLED})
                raised, resolved = _plan_for(readings, owner="DeltaSolv")
                self.assertNotIn(_key("deltasolv"), raised)
                self.assertNotIn(_key("deltasolv"), resolved)

    def test_a_throttled_nightly_stops_the_sweep_read_in_the_same_file(self):
        """The watcher stops asking at the first refusal: a file that is both
        a nightly and a sweep, whose nightly read was throttled, does not
        spend a second refused read on its sweep."""
        both = SWEEP_STUB.replace("on:\n", "on:\n  pull_request:\n", 1)
        self.assertIs(nightly_watch.is_nightly(both), True)
        self.assertIs(nightly_watch.is_sweep(both), True)
        repo = _sweep_repo(10, workflows={SWEEP_PATH: ("Reconcile", both)})
        api = _ThrottledAt({DELTASOLV: repo}, lambda p: "/runs?" in p)
        readings = nightly_watch.collect(api, roster={"deltasolv": DELTASOLV}, now=NOW)
        self.assertEqual([r.state for r in readings],
                         [nightly_watch.THROTTLED, nightly_watch.THROTTLED])
        self.assertEqual(len([p for p in api.paths if "/runs?" in p]), 1)

    def test_an_unreadable_repo_neither_raises_nor_resolves(self):
        readings, _ = _collect({DELTASOLV: _sweep_repo(10, unreadable=True)})
        self.assertEqual(_states(readings), {DELTASOLV: nightly_watch.UNKNOWN})
        raised, resolved = _plan_for(readings)
        self.assertNotIn(_key("deltasolv"), raised + resolved)

    def test_a_repo_after_a_throttle_neither_raises_nor_resolves(self):
        api = _ThrottledAt({ATLAS: _sweep_repo(10), BOOKS: _sweep_repo(10)},
                           lambda p: p == f"repos/{ATLAS}")
        readings = nightly_watch.collect(
            api, roster={"atlas": ATLAS, "books": BOOKS}, now=NOW)
        raised, resolved = _plan_for(readings)
        for slug in ("atlas", "books"):
            self.assertNotIn(_key(slug), raised + resolved)


class SweepBesideNightlyTest(unittest.TestCase):
    """A silent nightly and a silent sweep in the same hour are both raised."""

    def test_both_are_raised(self):
        repo = _sweep_repo(90, workflows={
            SWEEP_PATH: ("Reconcile", SWEEP_STUB),
            ".github/workflows/ci.yml": ("CI", NIGHTLY_CI),
        })
        repo.runs["ci.yml"] = run_record(hours_ago=30)
        readings, _ = _collect({DELTASOLV: repo})
        raised, _ = _plan_for(readings, owner="DeltaSolv")
        self.assertEqual(raised, (nightly_watch.DID_NOT_RUN, _key("deltasolv")))

    def test_a_fresh_sweep_does_not_resolve_a_missing_nightly(self):
        repo = _sweep_repo(10, workflows={
            SWEEP_PATH: ("Reconcile", SWEEP_STUB),
            ".github/workflows/ci.yml": ("CI", NIGHTLY_CI),
        })
        repo.runs["ci.yml"] = run_record(hours_ago=30)
        readings, _ = _collect({DELTASOLV: repo})
        raised, resolved = _plan_for(readings, owner="DeltaSolv")
        self.assertEqual(raised, (nightly_watch.DID_NOT_RUN,))
        self.assertNotIn(nightly_watch.DID_NOT_RUN, resolved)
        self.assertIn(_key("deltasolv"), resolved)


class SweepHeadlineTest(unittest.TestCase):
    """The verdict's headline counts sweeps as sweeps, never as nightlies."""

    def _reading(self, state, name="Reconcile"):
        return nightly_watch.Reading(_sweep_subject(DELTASOLV, name), state,
                                     "a sentence", slug="deltasolv", repo=DELTASOLV)

    def test_a_roster_of_sweeps_alone_is_not_nothing_to_watch(self):
        verdict = nightly_watch.evaluate([self._reading(nightly_watch.SWEPT),
                                          self._reading(nightly_watch.SILENT, "Mover")])
        self.assertNotIn("nothing to watch", verdict.headline)
        self.assertIn("2 sweep(s) watched", verdict.headline)

    def test_an_empty_roster_is_still_nothing_to_watch(self):
        self.assertIn("nothing to watch", nightly_watch.evaluate([]).headline)

    def test_an_unread_hour_with_sweeps_does_not_call_them_nightlies(self):
        for state in (nightly_watch.UNKNOWN, nightly_watch.THROTTLED):
            with self.subTest(state=state):
                verdict = nightly_watch.evaluate(
                    [self._reading(state), self._reading(nightly_watch.SWEPT, "Mover")])
                self.assertIn("1 of 2 subject(s)", verdict.headline)
                self.assertNotIn("nightly ran", verdict.headline)


class SweepWhoIsReadTest(unittest.TestCase):
    """Roster repos only; an archived repo or one with no sweep says nothing."""

    def test_a_repo_not_in_the_roster_is_not_read(self):
        api = FakeGitHub({DELTASOLV: _sweep_repo(10), ATLAS: _sweep_repo(500)})
        readings = nightly_watch.collect(api, roster={"deltasolv": DELTASOLV}, now=NOW)
        self.assertFalse([p for p in api.paths if ATLAS in p])
        self.assertEqual(_plan_for(readings)[0], ())

    def test_an_archived_repo_produces_no_sweep_reading(self):
        readings, api = _collect({DELTASOLV: _sweep_repo(500, archived=True)})
        self.assertEqual(readings, [])
        self.assertFalse([p for p in api.paths if "/runs?" in p])
        self.assertEqual(_plan_for(readings)[0], ())

    def test_a_repo_with_no_sweep_produces_no_sweep_reading(self):
        readings, _ = _collect({DELTASOLV: FakeRepo(
            workflows={SWEEP_PATH: ("Reconcile", SWEEP),
                       ".github/workflows/manual.yml": ("Manual", UNSCHEDULED_CALLER)})})
        self.assertEqual(readings, [])
        self.assertEqual(_plan_for(readings), ((), (nightly_watch.DID_NOT_RUN,
                                                    nightly_watch.CANNOT_READ)))


class SweepNoticeStepsTest(unittest.TestCase):
    """The workflow's own two notice steps, run as written, for a sweep."""

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.client = _FakeClient(self._dir.name)

    def tearDown(self):
        self._dir.cleanup()

    def _hour(self, repos, *, owner="EveryBite", now=ORDINARY, find_open="",
              find_open_title=""):
        readings, _ = _collect(repos)
        outputs = _watch_outputs(readings, owner=owner, now=now,
                                 temp=self.client.temp)
        env = {"OWNER": owner, "RUN_URL": RUN_URL,
               "RAISE": outputs["raise"], "RESOLVE": outputs["resolve"],
               "RECONFIRM": outputs["reconfirm"]}
        if outputs["raise"]:
            self.client.run(_raise_step(), env, find_open=find_open,
                            find_open_title=find_open_title)
        if outputs["resolve"]:
            self.client.run(_resolve_step(), env, find_open=find_open,
                            find_open_title=find_open_title)
        return outputs

    def _raises(self):
        return [c for c in self.client.calls("pipeline_notice.py")
                if c["argv"][0] == "raise"]

    def test_a_silent_sweep_raises_its_repos_key_at_warn(self):
        self._hour({DELTASOLV: _sweep_repo(90)}, owner="DeltaSolv")
        [call] = self._raises()
        title = f"A repo's sweep has stopped running — {DELTASOLV}"
        self.assertEqual(_flag(call["argv"], "--notice"),
                         ["nightly_watch:deltasolv:sweep_silent"])
        self.assertEqual(_flag(call["argv"], "--severity"), ["WARN"])
        self.assertEqual(_flag(call["argv"], "--title"), [title])
        self.assertEqual(_flag(call["argv"], "--fallback-title"), [title])
        self.assertEqual(_flag(call["argv"], "--fallback-lane"), ["Planning"])
        self.assertIn(DELTASOLV, call["body"])
        self.assertIn("90 minutes", call["body"])
        self.assertTrue(call["body"].endswith("Watch run: " + RUN_URL + "\n"))

    def test_a_fresh_sweep_resolves_its_repos_key(self):
        self._hour({DELTASOLV: _sweep_repo(10)}, owner="DeltaSolv")
        self.assertEqual(self._raises(), [])
        resolves = [c["argv"] for c in self.client.calls("pipeline_notice.py")
                    if c["argv"][0] == "resolve"]
        self.assertIn(["resolve", "--notice", "nightly_watch:deltasolv:sweep_silent"],
                      resolves)

    def test_a_full_sweep_behind_a_scoped_pass_resolves_its_repos_key(self):
        """The new reading, through the existing resolve step (DRE-10741): a
        single-card pass 3 minutes ago, and a full sweep the clock started
        20 minutes ago — inside `silent_after_minutes`, so the key clears."""
        repo = _sweep_repo()
        repo.runs["reconcile.yml"] = [
            run_record(hours_ago=3 / 60, event="repository_dispatch", arm="skipped"),
            run_record(hours_ago=20 / 60, event="repository_dispatch", arm="success"),
        ]
        outputs = self._hour({DELTASOLV: repo}, owner="DeltaSolv")
        self.assertIn(_key("deltasolv"), outputs["resolve"].split())
        self.assertEqual(self._raises(), [])
        resolves = [c["argv"] for c in self.client.calls("pipeline_notice.py")
                    if c["argv"][0] == "resolve"]
        self.assertIn(["resolve", "--notice", "nightly_watch:deltasolv:sweep_silent"],
                      resolves)

    def test_a_scoped_pass_does_not_resolve_a_silent_repos_key(self):
        repo = _sweep_repo()
        repo.runs["reconcile.yml"] = [
            run_record(hours_ago=5 / 60, event="repository_dispatch", arm="skipped"),
            run_record(hours_ago=1.5, event="schedule"),
        ]
        outputs = self._hour({DELTASOLV: repo}, owner="DeltaSolv")
        self.assertNotIn(_key("deltasolv"), outputs["resolve"].split())
        self.assertEqual([_flag(c["argv"], "--notice")[0] for c in self._raises()],
                         ["nightly_watch:deltasolv:sweep_silent"])

    def test_two_silent_repos_raise_two_alerts(self):
        self._hour({ATLAS: _sweep_repo(90), BOOKS: _sweep_repo(90)})
        self.assertEqual(sorted(_flag(c["argv"], "--notice")[0] for c in self._raises()),
                         ["nightly_watch:atlas:sweep_silent",
                          "nightly_watch:books:sweep_silent"])

    def test_a_silent_nightly_and_a_silent_sweep_are_both_raised(self):
        repo = _sweep_repo(90, workflows={
            SWEEP_PATH: ("Reconcile", SWEEP_STUB),
            ".github/workflows/ci.yml": ("CI", NIGHTLY_CI),
        })
        repo.runs["ci.yml"] = run_record(hours_ago=30)
        self._hour({DELTASOLV: repo}, owner="DeltaSolv")
        self.assertEqual([_flag(c["argv"], "--notice")[0] for c in self._raises()],
                         ["nightly_watch:DeltaSolv:did_not_run",
                          "nightly_watch:deltasolv:sweep_silent"])

    def test_an_open_fallback_card_skips_only_its_own_raise(self):
        """Off the re-confirm hour an open fallback card is not said again —
        and that card no longer ends the step for every other key: atlas's
        card is open, books is raised all the same."""
        self._hour({ATLAS: _sweep_repo(90), BOOKS: _sweep_repo(90)},
                   find_open="DRE-41",
                   find_open_title=f"A repo's sweep has stopped running — {ATLAS}")
        self.assertEqual([_flag(c["argv"], "--notice")[0] for c in self._raises()],
                         ["nightly_watch:books:sweep_silent"])

    def test_the_re_confirm_hour_raises_it_again_beside_an_open_card(self):
        self._hour({DELTASOLV: _sweep_repo(90)}, owner="DeltaSolv",
                   now=SPEAKING, find_open="DRE-41")
        self.assertEqual([_flag(c["argv"], "--notice")[0] for c in self._raises()],
                         ["nightly_watch:deltasolv:sweep_silent"])


class SweepWiringTest(unittest.TestCase):
    """Still two notice steps, still read-only, and the writer is declared."""

    def test_still_exactly_two_notice_steps(self):
        steps = _notice_steps(WATCH_WORKFLOW, "raise") \
            + _notice_steps(WATCH_WORKFLOW, "resolve")
        self.assertEqual(len(steps), 2)

    def test_the_decide_step_hands_the_sweep_files_over(self):
        decide = next(s for s in _steps(WATCH_WORKFLOW) if s.get("id") == "decide")
        self.assertIn('--sweep-dir "$RUNNER_TEMP/sweep"', decide["run"])

    def test_the_notice_writers_row_names_the_new_key_and_title(self):
        rows = json.loads(NOTICE_WRITERS.read_text())["writers"]
        row = next(r for r in rows if r["id"] == "nightly-watch")
        self.assertIn("nightly_watch:<roster-slug>:sweep_silent", row["notice_key"])
        self.assertIn("A repo's sweep has stopped running — <owner/repo>", row["title"])
        self.assertEqual(nightly_watch.SWEEP_SILENT_TITLE,
                         "A repo's sweep has stopped running")


# --------------------------------------------------------------------------- #
# 4c. only a full sweep counts (DRE-10741)                                      #
# --------------------------------------------------------------------------- #
#
# On 2026-12-14 GitHub started DeltaSolv's scheduled sweep twice in 21.75
# hours, and the alert above never fired: DeltaSolv's single-card
# `repository_dispatch` passes kept its newest run under an hour old all day,
# and the watch counted any run as a sweep that ran. A single-card pass does
# not do the full sweep's work. The reading is now
# `sweep_clock.last_full_sweep`: a `schedule` or `workflow_dispatch` run, or a
# `repository_dispatch` run whose `arm` job is listed and not `skipped`.

README = ROOT / "README.md"


def _scoped_then_full(scoped_minutes, full_minutes, *, full_event="schedule"):
    repo = _sweep_repo()
    repo.runs["reconcile.yml"] = [
        run_record(hours_ago=scoped_minutes / 60, event="repository_dispatch",
                   arm="skipped"),
        run_record(hours_ago=full_minutes / 60, event=full_event,
                   arm="success" if full_event == "repository_dispatch" else None),
    ]
    return repo


class FullSweepOnlyTest(unittest.TestCase):

    def test_a_scoped_pass_5_minutes_old_does_not_hide_a_full_sweep_90_minutes_old(self):
        """The card's first criterion, RED first: the newest run is a scoped
        pass 5 minutes old (`arm` skipped), the newest full sweep 90 minutes
        old. SILENT, and the alert names the repo and the 90 minutes."""
        readings, _ = _collect({DELTASOLV: _scoped_then_full(5, 90)})
        self.assertEqual(_states(readings),
                         {_sweep_subject(DELTASOLV): nightly_watch.SILENT})
        raised, resolved = _plan_for(readings, owner="DeltaSolv")
        self.assertIn(_key("deltasolv"), raised)
        self.assertNotIn(_key("deltasolv"), resolved)
        title, body = nightly_watch.sweep_notice(readings, "deltasolv")
        self.assertEqual(title, f"A repo's sweep has stopped running — {DELTASOLV}")
        self.assertIn(DELTASOLV, body)
        self.assertIn("90 minutes", body)

    def test_the_sentence_names_the_age_and_event_of_the_newest_full_sweep(self):
        readings, _ = _collect({DELTASOLV: _scoped_then_full(5, 90)})
        [reading] = readings
        self.assertIn("full sweep", reading.detail)
        self.assertIn("(schedule)", reading.detail)
        self.assertIn("90 minutes", reading.detail)

        fresh, _ = _collect({DELTASOLV: _scoped_then_full(
            5, 20, full_event="repository_dispatch")})
        [reading] = fresh
        self.assertEqual(reading.state, nightly_watch.SWEPT)
        self.assertIn("full sweep", reading.detail)
        self.assertIn("(repository_dispatch)", reading.detail)
        self.assertIn("20 minutes", reading.detail)

    def test_a_full_sweep_inside_the_age_resolves_the_key(self):
        readings, _ = _collect({DELTASOLV: _scoped_then_full(
            3, 20, full_event="repository_dispatch")})
        raised, resolved = _plan_for(readings, owner="DeltaSolv")
        self.assertEqual(raised, ())
        self.assertIn(_key("deltasolv"), resolved)

    def test_a_run_that_has_not_finished_is_not_a_sweep_that_ran(self):
        """A dispatch queued 20 minutes with no `arm` conclusion, or a
        schedule run still queued, over a full sweep seven hours old: the
        watch looks past the run that has not finished, so the key is raised
        on the seven hours and never resolved on the 20 minutes."""
        for case, event in (("dispatch", "repository_dispatch"),
                            ("schedule", "schedule")):
            with self.subTest(case=case):
                repo = _sweep_repo()
                queued = run_record(hours_ago=20 / 60, event=event,
                                    status="queued", conclusion=None)
                queued["jobs"] = []
                repo.runs["reconcile.yml"] = [
                    queued, run_record(hours_ago=7.0, event="schedule")]
                readings, _ = _collect({DELTASOLV: repo})
                self.assertEqual(_states(readings),
                                 {_sweep_subject(DELTASOLV): nightly_watch.SILENT})
                [reading] = readings
                self.assertNotIn("20 minutes", reading.detail)
                self.assertIn("7 hours", reading.detail)
                raised, resolved = _plan_for(readings, owner="DeltaSolv")
                self.assertIn(_key("deltasolv"), raised)
                self.assertNotIn(_key("deltasolv"), resolved)

    def test_only_scoped_passes_past_the_age_is_silent(self):
        """No full sweep on the page at all, and its oldest run is older than
        the age: the last full sweep is older still."""
        repo = _sweep_repo()
        repo.runs["reconcile.yml"] = [
            run_record(hours_ago=m / 60, event="repository_dispatch", arm="skipped")
            for m in (5, 40, 95)]
        readings, _ = _collect({DELTASOLV: repo})
        self.assertEqual(_states(readings),
                         {_sweep_subject(DELTASOLV): nightly_watch.SILENT})
        self.assertIn(_key("deltasolv"), _plan_for(readings)[0])

    def test_more_scoped_passes_than_the_cap_inside_the_age_is_unknown(self):
        """Ten jobs reads find no full sweep and the tenth run is younger than
        the age: whether a full sweep ran inside it is unanswered, so the key
        is neither raised nor resolved."""
        repo = _sweep_repo()
        repo.runs["reconcile.yml"] = [
            run_record(hours_ago=(2 + 3 * i) / 60, event="repository_dispatch",
                       arm="skipped") for i in range(12)
        ] + [run_record(hours_ago=3, event="schedule")]
        readings, api = _collect({DELTASOLV: repo})
        self.assertEqual(len([p for p in api.paths if "/jobs?" in p]), 10)
        self.assertEqual(_states(readings),
                         {_sweep_subject(DELTASOLV): nightly_watch.UNKNOWN})
        raised, resolved = _plan_for(readings)
        self.assertNotIn(_key("deltasolv"), raised + resolved)

    def test_a_throttled_jobs_read_stays_throttled(self):
        repo = _scoped_then_full(5, 90)
        api = _ThrottledAt({DELTASOLV: repo}, lambda p: "/jobs?" in p)
        readings = nightly_watch.collect(api, roster={"deltasolv": DELTASOLV}, now=NOW)
        self.assertEqual(_states(readings),
                         {_sweep_subject(DELTASOLV): nightly_watch.THROTTLED})

    def test_the_reading_is_the_clocks_one_reading(self):
        """One definition, in `scripts/sweep_clock.py`: the watch calls it."""
        import sweep_clock
        with mock.patch.object(sweep_clock, "last_full_sweep",
                               wraps=sweep_clock.last_full_sweep) as reading:
            _collect({DELTASOLV: _scoped_then_full(5, 90)})
        self.assertEqual(reading.call_count, 1)


class FullSweepWordsTest(unittest.TestCase):
    """The docstring, the README and the alert say what counts now."""

    OLD = "a `repository_dispatch` run is a sweep"

    def test_the_module_docstring(self):
        doc = " ".join(nightly_watch.__doc__.split())
        self.assertNotIn(self.OLD, doc)
        self.assertIn("full sweep", doc)
        self.assertIn("`arm`", doc)

    def test_the_readme_paragraph(self):
        text = " ".join(README.read_text().split())
        self.assertNotIn(self.OLD, text)
        start = text.index("A repo whose sweep stops running is raised too")
        paragraph = text[start:start + 2500]
        self.assertIn("full sweep", paragraph)
        self.assertIn("`arm`", paragraph)

    def test_the_alert_body_says_what_counts_and_names_the_clock(self):
        readings, _ = _collect({DELTASOLV: _scoped_then_full(5, 90)})
        _, body = nightly_watch.sweep_notice(readings, "deltasolv")
        flat = " ".join(body.split())
        self.assertIn("full sweep", flat)
        self.assertIn("Sweep Clock", flat)
        self.assertNotIn("of any event and any conclusion", flat)


# --------------------------------------------------------------------------- #
# 5. a report about the world, not an act the pipeline took                    #
# --------------------------------------------------------------------------- #


class ActRegistryTest(unittest.TestCase):
    """The workflow posts no comment of its own any more (DRE-7456): the
    re-confirm comment became a raise of the same key, and the one comment
    left — the fallback card's — is the client's, declared at
    `scripts/pipeline_notice.py`. So its `unconverted` row is gone with it,
    rather than left to rot."""

    def setUp(self):
        self.doc = pipeline_act.load()
        self.rows = self.doc.get("unconverted") or []

    def test_no_row_is_left_for_the_comment_it_no_longer_posts(self):
        self.assertEqual(
            [r for r in self.rows
             if r.get("file") == ".github/workflows/nightly-watch.yml"], [])

    def test_no_act_is_added_for_it(self):
        """No row in `acts`, so no console change is needed first and the
        console-first rule in docs/pipeline-acts.md does not apply."""
        self.assertEqual(
            [name for name in pipeline_act.acts(self.doc) if "nightly" in name],
            [],
        )

    def test_the_act_receipt_guard_is_satisfied(self):
        problems = [p for p in check_act_receipts.problems()
                    if "nightly" in p or "nightly-watch" in p]
        self.assertEqual(problems, [], "\n".join(problems))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
