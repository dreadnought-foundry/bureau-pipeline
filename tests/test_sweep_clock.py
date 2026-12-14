"""RED-first tests for the sweep clock (DRE-10741).

Each product repo's backstop is a full Reconcile sweep its own stub schedules
every 15 minutes. In DeltaSolv GitHub started that schedule about twice a day
in the week to 2026-12-14, so everything only the full sweep does — refreshing
a pull request that is red only because `main` was, reviewing Dependabot,
promoting queued cards — was missing for hours, and nothing said so: the
single-card `repository_dispatch` passes the relay sends kept the sweep's
newest run under an hour old all day.

These tests hold three things:

  1. **One reading of "the last full sweep", in one place** —
     `sweep_clock.last_full_sweep`. A `schedule` or `workflow_dispatch` run is
     full. A `repository_dispatch` run is full when its `arm` job is listed and
     not `skipped` (the reusable `reconcile.yml` gates `arm` on an empty
     `sweep_reason`). The clock's reading (the default) also counts a
     `repository_dispatch` still in flight with no `arm` conclusion, so it
     never sweeps on top of one; Nightly Watch reads with `concluded=True`,
     which counts only a run that finished, so a dispatch stuck in the queue
     is raised rather than taken for a sweep that ran.
     At most ten jobs reads per repo per reading. Read on recorded listings of
     bureau-pipeline's own Reconcile, 2026-12-14.
  2. **The clock** — `sweep_clock.tick`: one `repository_dispatch` of type
     `reconcile`, with no `reason` and no `identifier`, for each roster repo
     whose last full sweep is older than `clock_after_minutes`, and nothing for
     any other. One summary line per repo, and the number of reads.
  3. **The wiring** — `.github/workflows/sweep-clock.yml`.
"""

import base64
import copy
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import check_workflow_watchers  # noqa: E402
import nightly_watch  # noqa: E402
import sweep_clock  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures" / "sweep-clock"
WORKFLOWS = ROOT / ".github" / "workflows"
CLOCK_WORKFLOW = WORKFLOWS / "sweep-clock.yml"
MEDIC_STUB = WORKFLOWS / "self-medic.yml"
SWEEP_WATCH = ROOT / "config" / "sweep-watch.json"
SELF_RECONCILE = WORKFLOWS / "self-reconcile.yml"

#: Seven minutes after the recorded page's newest run (22:03:51Z).
NOW = "2026-12-14T22:10:00Z"

#: The recorded run ids (bureau-pipeline's Reconcile, read 2026-12-14).
SCOPED_RUN = 49388727137      # repository_dispatch, `call / arm` skipped
FULL_RUN = 49400968182        # schedule, `call / arm` success

DELTASOLV = "DeltaSolv/deltasolv"
ATLAS = "EveryBite/atlas"
BOOKS = "EveryBite/books"
STUB_PATH = ".github/workflows/reconcile.yml"

#: A fleet repo's sweep stub, as the scaffold installs it.
SWEEP_STUB = """
name: Reconcile
on:
  schedule:
    - cron: "*/15 * * * *"
  repository_dispatch:
    types: [reconcile]
  workflow_dispatch:
jobs:
  call:
    uses: dreadnought-foundry/bureau-pipeline/.github/workflows/reconcile.yml@stable
    with:
      sweep_reason: ${{ github.event.client_payload.reason }}
      sweep_card: ${{ github.event.client_payload.identifier }}
    secrets: inherit
"""

#: The same sweep with no `repository_dispatch` trigger. GitHub accepts a
#: dispatch to the repo all the same (204), and nothing runs.
NO_DISPATCH_STUB = SWEEP_STUB.replace(
    "  repository_dispatch:\n    types: [reconcile]\n", "")

#: The same sweep listening for another `event_type` only.
OTHER_TYPE_STUB = SWEEP_STUB.replace("types: [reconcile]", "types: [bureau-sweep]")

#: A `repository_dispatch` trigger with no `types` filter takes every type.
ANY_TYPE_STUB = SWEEP_STUB.replace(
    "  repository_dispatch:\n    types: [reconcile]\n", "  repository_dispatch:\n")

#: `types` written as one string rather than a list.
ONE_TYPE_STUB = SWEEP_STUB.replace("types: [reconcile]", "types: reconcile")

#: A scheduled workflow that is not the sweep.
NOT_A_SWEEP = """
name: Tidy
on:
  schedule:
    - cron: "5 * * * *"
jobs:
  tidy:
    runs-on: ubuntu-latest
    steps:
      - run: echo tidy
"""


def _load(name):
    return json.loads((FIXTURES / name).read_text())


def _minutes_ago(minutes, now=NOW):
    import datetime as dt
    then = (dt.datetime.fromisoformat(now.replace("Z", "+00:00"))
            - dt.timedelta(minutes=minutes))
    return then.strftime("%Y-%m-%dT%H:%M:%SZ")


_IDS = iter(range(70_000_000_000, 80_000_000_000))


def run(event, minutes, *, status="completed", branch="main", run_id=None):
    """A run record of the shape GitHub's run listing carries."""
    return {"id": run_id or next(_IDS), "name": "Reconcile", "event": event,
            "status": status,
            "conclusion": "success" if status == "completed" else None,
            "head_branch": branch, "created_at": _minutes_ago(minutes),
            "display_title": "reconcile"}


def jobs(arm, *, arm_status="completed"):
    """A jobs listing: `call / sweep`, and `call / arm` concluded `arm`
    (None for an arm job not listed at all)."""
    listed = [{"name": "call / sweep", "status": "completed",
               "conclusion": "success"}]
    if arm is not None or arm_status != "completed":
        listed.append({"name": "call / arm", "status": arm_status,
                       "conclusion": arm})
    return {"total_count": len(listed), "jobs": listed}


SCOPED = jobs("skipped")
ARMED = jobs("success")


# --------------------------------------------------------------------------- #
# a fake GitHub — every read the clock makes, and the one write                #
# --------------------------------------------------------------------------- #


class Repo:
    """One roster repo as the clock sees it."""

    def __init__(self, runs=(), job_listings=None, *, state="active",
                 archived=False, default_branch="main", workflows=None,
                 refuse=None, throttle=None, runs_by_file=None):
        self.runs = list(runs)
        # workflow file name -> its own runs, where two sweeps differ.
        self.runs_by_file = dict(runs_by_file or {})
        # run id -> the jobs listing for it; a dispatch not named here lists
        # `arm` as skipped, the way a single-card pass does.
        self.jobs = dict(job_listings or {})
        self.archived = archived
        self.default_branch = default_branch
        # path -> (name, text, state)
        self.workflows = workflows if workflows is not None else {
            STUB_PATH: ("Reconcile", SWEEP_STUB, state)}
        # A predicate on the path: refused (UNKNOWN), or throttled.
        self.refuse = refuse or (lambda path: False)
        self.throttle = throttle or (lambda path: False)


class FakeGitHub:
    """`api(path)` for the reads, `post(path, body)` for the dispatch."""

    def __init__(self, repos, *, refuse_post=None):
        self.repos = repos
        self.paths = []
        self.posts = []
        self.refuse_post = refuse_post or {}

    def __call__(self, path):
        self.paths.append(path)
        m = re.match(r"^repos/(?P<repo>[^/]+/[^/?]+)(?P<rest>.*)$", path)
        assert m, path
        repo = self.repos.get(m.group("repo"))
        rest = m.group("rest")
        if repo is None:
            raise nightly_watch.Unreadable(f"GitHub refused {path}")
        if repo.throttle(path):
            raise nightly_watch.Unreadable("API rate limit exceeded",
                                           throttled=True)
        if repo.refuse(path):
            raise nightly_watch.Unreadable(f"GitHub refused {path}")
        if rest == "":
            return {"default_branch": repo.default_branch,
                    "archived": repo.archived}
        if rest.startswith("/actions/workflows?"):
            return {"total_count": len(repo.workflows), "workflows": [
                {"path": p, "name": name, "state": state}
                for p, (name, _, state) in sorted(repo.workflows.items())]}
        contents = re.match(r"^/contents/(?P<file>[^?]+)\?ref=(?P<ref>.+)$", rest)
        if contents:
            assert contents.group("ref") == repo.default_branch, path
            text = repo.workflows[contents.group("file")][1]
            return {"encoding": "base64",
                    "content": base64.b64encode(text.encode()).decode()}
        runs = re.match(r"^/actions/workflows/(?P<file>[^/]+)/runs\?per_page=\d+$",
                        rest)
        if runs:
            listed = repo.runs_by_file.get(runs.group("file"), repo.runs)
            return {"total_count": len(listed),
                    "workflow_runs": copy.deepcopy(listed)}
        listed = re.match(r"^/actions/runs/(?P<id>\d+)/jobs\?per_page=100$", rest)
        if listed:
            return copy.deepcopy(repo.jobs.get(int(listed.group("id")), SCOPED))
        raise AssertionError(f"the clock made a read nothing declares: {path}")

    def post(self, path, body):
        self.posts.append((path, body))
        repo = path.split("/")[1] + "/" + path.split("/")[2]
        if repo in self.refuse_post:
            raise sweep_clock.Refused(self.refuse_post[repo])

    def jobs_reads(self, repo=None):
        return [p for p in self.paths if "/jobs?" in p
                and (repo is None or p.startswith(f"repos/{repo}/"))]


def _recorded_page():
    return _load("self-reconcile-runs-2026-12-14.json")["workflow_runs"]


def _recorded_jobs():
    return {run_id: _load(f"jobs-{run_id}.json")
            for run_id in (49388727137, 49400968182, 49380694716)}


def _read(repo, name="DeltaSolv/deltasolv"):
    api = FakeGitHub({name: repo})
    found = sweep_clock.last_full_sweep(api, name, "main", "reconcile.yml")
    return found, api


# --------------------------------------------------------------------------- #
# 1. the reading — what counts as a full sweep                                 #
# --------------------------------------------------------------------------- #


class RecordedListingTest(unittest.TestCase):
    """The recorded page of bureau-pipeline's own Reconcile, 2026-12-14."""

    def test_the_recorded_jobs_are_the_shape_the_card_read(self):
        scoped = {j["name"]: j["conclusion"]
                  for j in _load(f"jobs-{SCOPED_RUN}.json")["jobs"]}
        full = {j["name"]: j["conclusion"]
                for j in _load(f"jobs-{FULL_RUN}.json")["jobs"]}
        self.assertEqual(scoped["call / arm"], "skipped")
        self.assertEqual(full["call / arm"], "success")

    def test_a_schedule_run_on_top_is_full_and_no_jobs_are_read(self):
        found, api = _read(Repo(_recorded_page(), _recorded_jobs()))
        self.assertEqual(found.run["id"], 49404207907)
        self.assertEqual(found.run["event"], "schedule")
        self.assertEqual(api.jobs_reads(), [])
        self.assertEqual(found.jobs_reads, 0)

    def test_a_scoped_dispatch_on_top_is_passed_over_for_the_schedule_below(self):
        """Drop the six newest runs and the recorded scoped pass is newest:
        its jobs are read once, `arm` is skipped, and the next run — a
        schedule — is the last full sweep."""
        page = _recorded_page()[6:]
        self.assertEqual(page[0]["id"], SCOPED_RUN)
        found, api = _read(Repo(page, _recorded_jobs()))
        self.assertEqual(found.run["id"], 49386149362)
        self.assertEqual(found.run["event"], "schedule")
        self.assertEqual(api.jobs_reads(), [
            f"repos/{DELTASOLV}/actions/runs/{SCOPED_RUN}/jobs?per_page=100"])

    def test_a_dispatch_whose_arm_ran_is_a_full_sweep(self):
        """The clock's own sweep: `repository_dispatch` with no reason, so
        `arm` runs. The recorded full run's jobs, on a dispatched run."""
        page = _recorded_page()[6:]
        page[0] = dict(page[0], id=FULL_RUN)
        found, _ = _read(Repo(page, _recorded_jobs()))
        self.assertEqual(found.run["id"], FULL_RUN)
        self.assertEqual(found.run["event"], "repository_dispatch")
        self.assertFalse(found.pending)


class FullSweepTest(unittest.TestCase):
    """Each event, and each `arm` reading, on constructed listings."""

    def test_a_schedule_run_is_full(self):
        found, _ = _read(Repo([run("schedule", 5)]))
        self.assertEqual(found.run["event"], "schedule")

    def test_a_workflow_dispatch_run_is_full(self):
        found, api = _read(Repo([run("workflow_dispatch", 5), run("schedule", 50)]))
        self.assertEqual(found.run["event"], "workflow_dispatch")
        self.assertEqual(api.jobs_reads(), [])

    def test_a_scoped_dispatch_is_not_full(self):
        scoped = run("repository_dispatch", 5)
        found, _ = _read(Repo([scoped, run("schedule", 90)], {scoped["id"]: SCOPED}))
        self.assertEqual(found.run["event"], "schedule")
        self.assertEqual(sweep_clock.minutes_old(found.run, NOW), 90)

    def test_a_dispatch_whose_arm_ran_is_full_whatever_its_conclusion(self):
        for conclusion in ("success", "failure", "cancelled"):
            with self.subTest(conclusion=conclusion):
                armed = run("repository_dispatch", 5)
                found, _ = _read(Repo([armed, run("schedule", 90)],
                                      {armed["id"]: jobs(conclusion)}))
                self.assertEqual(found.run["id"], armed["id"])

    def test_a_dispatch_in_flight_with_no_arm_conclusion_counts_as_full(self):
        """So the clock never starts a sweep on top of one that may already
        be full: queued with no jobs listed yet, or in progress with `arm`
        listed and not concluded."""
        cases = {
            "queued, no jobs yet": ("queued", {"total_count": 0, "jobs": []}),
            "in progress, arm not listed": ("in_progress", jobs(None)),
            "in progress, arm queued": ("in_progress",
                                        jobs(None, arm_status="queued")),
        }
        for case, (status, listing) in cases.items():
            with self.subTest(case=case):
                flying = run("repository_dispatch", 2, status=status)
                found, _ = _read(Repo([flying, run("schedule", 90)],
                                      {flying["id"]: listing}))
                self.assertEqual(found.run["id"], flying["id"])
                self.assertTrue(found.pending)

    def test_read_for_a_concluded_sweep_a_run_in_flight_is_passed_over(self):
        """Nightly Watch's question is whether a full sweep RAN, so it reads
        with `concluded=True`: a run that has not finished — a dispatch with
        no `arm` conclusion, or a `schedule`/`workflow_dispatch` run still
        queued or in progress — is not one, and the reading goes on to the
        newest full sweep that finished."""
        no_jobs = {"total_count": 0, "jobs": []}
        cases = {
            "dispatch queued, no jobs yet": ("repository_dispatch", "queued", no_jobs),
            "dispatch in progress, arm queued": (
                "repository_dispatch", "in_progress", jobs(None, arm_status="queued")),
            "schedule queued": ("schedule", "queued", None),
            "workflow_dispatch in progress": ("workflow_dispatch", "in_progress", None),
        }
        for case, (event, status, listing) in cases.items():
            with self.subTest(case=case):
                flying = run(event, 20, status=status)
                done = run("schedule", 420)
                listings = {flying["id"]: listing} if listing else {}
                api = FakeGitHub({DELTASOLV: Repo([flying, done], listings)})
                found = sweep_clock.last_full_sweep(
                    api, DELTASOLV, "main", "reconcile.yml", concluded=True)
                self.assertEqual(found.run["id"], done["id"])
                self.assertFalse(found.pending)

    def test_read_for_a_concluded_sweep_a_dispatch_whose_arm_ran_still_counts(self):
        armed = run("repository_dispatch", 20, status="in_progress")
        api = FakeGitHub({DELTASOLV: Repo([armed, run("schedule", 420)],
                                          {armed["id"]: ARMED})})
        found = sweep_clock.last_full_sweep(api, DELTASOLV, "main",
                                            "reconcile.yml", concluded=True)
        self.assertEqual(found.run["id"], armed["id"])

    def test_an_arm_job_listed_without_the_callers_prefix_is_read(self):
        for conclusion, full in (("success", True), ("skipped", False)):
            with self.subTest(conclusion=conclusion):
                bare = {"total_count": 1, "jobs": [
                    {"name": "arm", "status": "completed", "conclusion": conclusion}]}
                dispatched = run("repository_dispatch", 5)
                found, _ = _read(Repo([dispatched, run("schedule", 90)],
                                      {dispatched["id"]: bare}))
                self.assertEqual(found.run["id"] == dispatched["id"], full)

    def test_a_dispatch_in_flight_whose_arm_is_skipped_is_scoped(self):
        flying = run("repository_dispatch", 2, status="in_progress")
        found, _ = _read(Repo([flying, run("schedule", 90)], {flying["id"]: SCOPED}))
        self.assertEqual(found.run["event"], "schedule")

    def test_a_finished_dispatch_with_no_arm_listed_is_not_full(self):
        bare = run("repository_dispatch", 2)
        found, _ = _read(Repo([bare, run("schedule", 90)], {bare["id"]: jobs(None)}))
        self.assertEqual(found.run["event"], "schedule")

    def test_a_run_on_another_branch_is_not_read(self):
        probe = run("workflow_dispatch", 2, branch="probe")
        found, api = _read(Repo([probe, run("schedule", 90)]))
        self.assertEqual(found.run["event"], "schedule")

    def test_the_newest_schedule_run_is_reported_beside_it(self):
        armed = run("repository_dispatch", 5)
        found, _ = _read(Repo([armed, run("schedule", 600)], {armed["id"]: ARMED}))
        self.assertEqual(found.run["id"], armed["id"])
        self.assertEqual(sweep_clock.minutes_old(found.newest_schedule, NOW), 600)

    def test_jobs_are_read_only_for_dispatches_newer_than_the_newest_full_event(self):
        """Stop at the first full sweep: a scoped dispatch below a schedule
        run is never asked about."""
        top, below = run("repository_dispatch", 2), run("repository_dispatch", 60)
        found, api = _read(Repo([top, run("schedule", 30), below]))
        self.assertEqual(api.jobs_reads(), [
            f"repos/{DELTASOLV}/actions/runs/{top['id']}/jobs?per_page=100"])

    def test_one_page_of_runs_newest_first_with_no_event_filter(self):
        _, api = _read(Repo([run("schedule", 5)]))
        listing = [p for p in api.paths if "/runs?" in p]
        self.assertEqual(listing, [
            f"repos/{DELTASOLV}/actions/workflows/reconcile.yml/runs"
            f"?per_page={nightly_watch.RUNS_PAGE}"])


class CapTest(unittest.TestCase):
    """At most ten jobs reads per repo per reading."""

    def _scoped(self, count, start=1, step=1):
        return [run("repository_dispatch", start + i * step) for i in range(count)]

    def test_the_cap_is_ten(self):
        self.assertEqual(sweep_clock.JOBS_READS_PER_REPO, 10)

    def test_twelve_scoped_passes_stop_at_ten_reads(self):
        page = self._scoped(12) + [run("schedule", 300)]
        found, api = _read(Repo(page))
        self.assertEqual(len(api.jobs_reads()), 10)
        self.assertIsNone(found.run)
        self.assertTrue(found.capped)
        # The last full sweep is older than the oldest run read: the tenth.
        self.assertEqual(found.oldest_read["id"], page[9]["id"])

    def test_past_the_cap_an_old_oldest_read_is_overdue(self):
        page = self._scoped(12, start=30, step=5) + [run("schedule", 300)]
        found, _ = _read(Repo(page))
        judged = sweep_clock.judge(found, 25, NOW)
        self.assertEqual(judged.state, sweep_clock.OVERDUE)
        self.assertEqual(judged.minutes, 75)

    def test_past_the_cap_a_young_oldest_read_is_unknown(self):
        page = self._scoped(12) + [run("schedule", 300)]
        found, _ = _read(Repo(page))
        self.assertEqual(sweep_clock.judge(found, 25, NOW).state,
                         sweep_clock.UNSURE)

    def test_a_page_with_no_full_sweep_and_no_cap_is_bounded_by_its_oldest_run(self):
        page = self._scoped(3, start=40, step=10)
        found, _ = _read(Repo(page))
        self.assertFalse(found.capped)
        self.assertEqual(found.oldest_read["id"], page[-1]["id"])
        self.assertEqual(sweep_clock.judge(found, 25, NOW).state,
                         sweep_clock.OVERDUE)

    def test_no_run_at_all_is_never(self):
        found, _ = _read(Repo([]))
        self.assertEqual(sweep_clock.judge(found, 25, NOW).state, sweep_clock.NEVER)


class JudgeTest(unittest.TestCase):

    def test_younger_than_the_age_is_recent_older_is_overdue(self):
        young, _ = _read(Repo([run("schedule", 20)]))
        old, _ = _read(Repo([run("schedule", 30)]))
        self.assertEqual(sweep_clock.judge(young, 25, NOW).state, sweep_clock.RECENT)
        self.assertEqual(sweep_clock.judge(old, 25, NOW).state, sweep_clock.OVERDUE)

    def test_an_undated_full_sweep_is_undated(self):
        record = run("schedule", 5)
        record["created_at"] = "not a date"
        found, _ = _read(Repo([record]))
        self.assertEqual(sweep_clock.judge(found, 25, NOW).state, sweep_clock.UNDATED)


class RefusalTest(unittest.TestCase):
    """A refused read is the seam's `Unreadable`, a throttle stays one."""

    def test_a_refused_jobs_read_is_unreadable(self):
        scoped = run("repository_dispatch", 2)
        repo = Repo([scoped, run("schedule", 90)], refuse=lambda p: "/jobs?" in p)
        with self.assertRaises(nightly_watch.Unreadable) as caught:
            _read(repo)
        self.assertFalse(caught.exception.throttled)

    def test_a_throttled_jobs_read_stays_throttled(self):
        scoped = run("repository_dispatch", 2)
        repo = Repo([scoped, run("schedule", 90)], throttle=lambda p: "/jobs?" in p)
        with self.assertRaises(nightly_watch.Unreadable) as caught:
            _read(repo)
        self.assertTrue(caught.exception.throttled)

    def test_a_listing_with_no_runs_list_is_unreadable(self):
        class NoList(FakeGitHub):
            def __call__(self, path):
                if "/runs?" in path:
                    return {"message": "?"}
                return super().__call__(path)
        api = NoList({DELTASOLV: Repo([])})
        with self.assertRaises(nightly_watch.Unreadable):
            sweep_clock.last_full_sweep(api, DELTASOLV, "main", "reconcile.yml")


# --------------------------------------------------------------------------- #
# 2. the clock — one dispatch per overdue repo, nothing for any other           #
# --------------------------------------------------------------------------- #


def _tick(repos, roster=None, *, after=25, refuse_post=None):
    api = FakeGitHub(repos, refuse_post=refuse_post)
    roster = roster or {name.split("/")[-1]: name for name in repos}
    result = sweep_clock.tick(api, roster=roster, post=api.post, now=NOW,
                              after=after)
    return result, api


def _line(result, slug):
    [line] = [line for line in result.lines if line.slug == slug]
    return line


class TickDispatchTest(unittest.TestCase):

    def test_an_overdue_repo_gets_exactly_one_reconcile_dispatch_with_no_reason(self):
        result, api = _tick({DELTASOLV: Repo([run("schedule", 40)])})
        self.assertEqual(len(api.posts), 1)
        path, body = api.posts[0]
        self.assertEqual(path, f"repos/{DELTASOLV}/dispatches")
        self.assertEqual(body["event_type"], "reconcile")
        self.assertNotIn("reason", body["client_payload"])
        self.assertNotIn("identifier", body["client_payload"])
        self.assertEqual(_line(result, "deltasolv").outcome, sweep_clock.STARTED)

    def test_the_deltasolv_shape_is_started(self):
        """Scoped single-card passes every few minutes, the newest full sweep
        hours old: the reading looks past the passes and starts one."""
        passes = [run("repository_dispatch", 3 + i * 9) for i in range(6)]
        result, api = _tick({DELTASOLV: Repo(passes + [run("schedule", 420)])})
        self.assertEqual([p for p, _ in api.posts], [f"repos/{DELTASOLV}/dispatches"])
        line = _line(result, "deltasolv")
        self.assertEqual(line.outcome, sweep_clock.STARTED)
        self.assertEqual(round(line.full_age), 420)

    def test_a_repo_with_no_run_at_all_is_started(self):
        result, api = _tick({DELTASOLV: Repo([])})
        self.assertEqual(len(api.posts), 1)
        self.assertEqual(_line(result, "deltasolv").outcome, sweep_clock.STARTED)

    def test_each_overdue_repo_once_and_only_the_overdue_ones(self):
        result, api = _tick({ATLAS: Repo([run("schedule", 40)]),
                             BOOKS: Repo([run("schedule", 10)]),
                             DELTASOLV: Repo([run("schedule", 400)])})
        self.assertEqual(sorted(p for p, _ in api.posts),
                         [f"repos/{DELTASOLV}/dispatches", f"repos/{ATLAS}/dispatches"])

    def test_the_age_is_read_from_the_config(self):
        """Move `clock_after_minutes` and the same 40-minute-old sweep moves
        with it."""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sweep-watch.json"
            path.write_text(json.dumps({"_readme": "x", "clock_after_minutes": 45,
                                        "silent_after_minutes": 60}))
            with mock.patch.object(nightly_watch, "SWEEP_WATCH", path):
                self.assertEqual(sweep_clock.clock_after_minutes(), 45)
                api = FakeGitHub({DELTASOLV: Repo([run("schedule", 40)])})
                sweep_clock.tick(api, roster={"deltasolv": DELTASOLV},
                                 post=api.post, now=NOW)
        self.assertEqual(api.posts, [])


class TickSkipTest(unittest.TestCase):
    """No dispatch, and the summary names why."""

    def _skipped(self, repo, outcome, *words):
        result, api = _tick({DELTASOLV: repo})
        self.assertEqual(api.posts, [])
        line = _line(result, "deltasolv")
        self.assertEqual(line.outcome, outcome)
        text = line.text()
        self.assertIn("deltasolv", text)
        for word in words:
            self.assertIn(word, text)
        return line

    def test_a_recent_full_sweep(self):
        self._skipped(Repo([run("schedule", 10)]), sweep_clock.RECENT,
                      "skipped as recent")

    def test_a_dispatch_in_flight_with_no_arm_conclusion(self):
        flying = run("repository_dispatch", 4, status="queued")
        self._skipped(Repo([flying, run("schedule", 400)],
                           {flying["id"]: {"total_count": 0, "jobs": []}}),
                      sweep_clock.RECENT, "skipped as recent")

    def test_a_dispatch_queued_past_the_age_is_never_swept_on_top_of(self):
        """The guard's own case: a dispatch that may be full has sat queued
        for three hours over a seven-hour-old schedule run. Its age is past
        the clock's, and still nothing is started on top of it — a run that
        never starts is the watch's to raise."""
        flying = run("repository_dispatch", 180, status="queued")
        line = self._skipped(Repo([flying, run("schedule", 420)],
                                  {flying["id"]: {"total_count": 0, "jobs": []}}),
                             sweep_clock.RECENT, "skipped as recent", "still queued")
        self.assertGreater(line.full_age, 25)

    def test_a_sweep_that_is_not_active(self):
        line = self._skipped(Repo([run("schedule", 400)], state="disabled_manually"),
                             sweep_clock.NOT_ACTIVE, "skipped as not active",
                             "disabled_manually")
        self.assertIsNone(line.full_age)

    def test_an_unknown_reading(self):
        self._skipped(Repo([run("repository_dispatch", 2), run("schedule", 400)],
                           refuse=lambda p: "/jobs?" in p),
                      sweep_clock.NOT_READ, "not read")

    def test_a_throttled_reading(self):
        self._skipped(Repo([run("schedule", 400)], throttle=lambda p: "/runs?" in p),
                      sweep_clock.NOT_READ, "not read", "request budget")

    def test_a_capped_reading_whose_oldest_run_is_young(self):
        page = [run("repository_dispatch", 1 + i) for i in range(12)]
        self._skipped(Repo(page + [run("schedule", 400)]), sweep_clock.NOT_READ,
                      "not read", "10")

    def test_an_undated_full_sweep(self):
        record = run("schedule", 400)
        record["created_at"] = ""
        self._skipped(Repo([record]), sweep_clock.NOT_READ, "not read")

    def test_an_archived_repo(self):
        result, api = _tick({DELTASOLV: Repo([run("schedule", 400)], archived=True)})
        self.assertEqual(api.posts, [])
        self.assertEqual(_line(result, "deltasolv").outcome, sweep_clock.ARCHIVED)
        self.assertIn("archived", _line(result, "deltasolv").text())
        self.assertFalse([p for p in api.paths if "/runs?" in p])

    def test_a_repo_with_no_sweep(self):
        repo = Repo(workflows={".github/workflows/tidy.yml":
                               ("Tidy", NOT_A_SWEEP, "active")})
        result, api = _tick({DELTASOLV: repo})
        self.assertEqual(api.posts, [])
        self.assertEqual(_line(result, "deltasolv").outcome, sweep_clock.NO_SWEEP)
        self.assertIn("no sweep", _line(result, "deltasolv").text())

    def test_the_sweep_is_found_from_its_file_not_its_name(self):
        """The file called `reconcile.yml` is not the sweep; `mover.yml` is."""
        repo = Repo([run("schedule", 400)], workflows={
            STUB_PATH: ("Reconcile", NOT_A_SWEEP, "active"),
            ".github/workflows/mover.yml": ("Mover", SWEEP_STUB, "active")})
        result, api = _tick({DELTASOLV: repo})
        self.assertEqual(len(api.posts), 1)
        self.assertTrue([p for p in api.paths
                         if p.endswith("/actions/workflows/mover.yml/runs?per_page=20")])

    def test_a_throttle_stops_the_owners_reading(self):
        """After the first throttled refusal nothing more is asked, and every
        repo not yet read is named as not read."""
        atlas = Repo([run("schedule", 400)], throttle=lambda p: True)
        books = Repo([run("schedule", 400)])
        result, api = _tick({ATLAS: atlas, BOOKS: books})
        self.assertEqual(api.posts, [])
        self.assertFalse([p for p in api.paths if BOOKS in p])
        self.assertEqual(_line(result, "books").outcome, sweep_clock.NOT_READ)


class ListeningTest(unittest.TestCase):
    """The clock sends a dispatch only to a sweep that listens for it.

    GitHub answers `POST repos/{repo}/dispatches` with 204 whether or not any
    workflow takes that `event_type`, so an accepted dispatch is not a sweep
    started. Whether the repo's own sweep listens is read from its own file,
    on the default branch, every tick."""

    def test_the_predicate(self):
        for text, listens in ((SWEEP_STUB, True), (ANY_TYPE_STUB, True),
                              (ONE_TYPE_STUB, True), (NO_DISPATCH_STUB, False),
                              (OTHER_TYPE_STUB, False)):
            with self.subTest(text=text):
                self.assertIs(sweep_clock.listens(text), listens)

    def test_a_sweep_that_does_not_listen_is_sent_nothing_and_the_line_says_why(self):
        for case, text in (("no repository_dispatch", NO_DISPATCH_STUB),
                           ("another type", OTHER_TYPE_STUB)):
            with self.subTest(case=case):
                repo = Repo([run("schedule", 400)], workflows={
                    STUB_PATH: ("Reconcile", text, "active")})
                result, api = _tick({DELTASOLV: repo})
                self.assertEqual(api.posts, [])
                self.assertEqual(result.started, 0)
                line = _line(result, "deltasolv")
                self.assertEqual(line.outcome, sweep_clock.NOT_LISTENING)
                text = line.text()
                self.assertIn("no dispatch", text)
                self.assertIn("does not listen", text)
                self.assertIn("`repository_dispatch`", text)
                self.assertIn("`reconcile`", text)
                self.assertIn(STUB_PATH, text)
                self.assertIn("0 sweep(s) started", result.summary("DeltaSolv"))

    def test_a_sweep_that_listens_for_every_type_or_one_type_is_sent_one(self):
        for case, text in (("any type", ANY_TYPE_STUB), ("one type", ONE_TYPE_STUB)):
            with self.subTest(case=case):
                repo = Repo([run("schedule", 400)], workflows={
                    STUB_PATH: ("Reconcile", text, "active")})
                result, api = _tick({DELTASOLV: repo})
                self.assertEqual(len(api.posts), 1)
                self.assertEqual(_line(result, "deltasolv").outcome,
                                 sweep_clock.STARTED)


class TwoSweepsTest(unittest.TestCase):
    """Two active sweeps in one repo: a stale one is started whichever is
    listed first, and one dispatch reaches both."""

    def test_a_stale_sweep_beside_a_recent_one_is_started_in_either_order(self):
        for stale_first in (True, False):
            with self.subTest(stale_first=stale_first):
                first, second = ".github/workflows/a.yml", ".github/workflows/b.yml"
                stale, recent = (first, second) if stale_first else (second, first)
                repo = Repo(workflows={
                    first: ("A", SWEEP_STUB, "active"),
                    second: ("B", SWEEP_STUB, "active")},
                    runs_by_file={stale.rsplit("/", 1)[-1]: [run("schedule", 400)],
                                  recent.rsplit("/", 1)[-1]: [run("schedule", 10)]})
                result, api = _tick({DELTASOLV: repo})
                self.assertEqual(len(api.posts), 1)
                self.assertEqual(_line(result, "deltasolv").outcome,
                                 sweep_clock.STARTED)


class RefusedDispatchTest(unittest.TestCase):

    def test_a_refused_dispatch_names_the_repo_and_the_answer_and_the_rest_go_on(self):
        result, api = _tick(
            {ATLAS: Repo([run("schedule", 400)]), BOOKS: Repo([run("schedule", 400)])},
            refuse_post={ATLAS: "HTTP 403: Resource not accessible by integration"})
        self.assertEqual(sorted(p for p, _ in api.posts),
                         [f"repos/{ATLAS}/dispatches", f"repos/{BOOKS}/dispatches"])
        atlas = _line(result, "atlas")
        self.assertEqual(atlas.outcome, sweep_clock.REFUSED)
        self.assertIn(ATLAS, atlas.text())
        self.assertIn("Resource not accessible by integration", atlas.text())
        self.assertEqual(_line(result, "books").outcome, sweep_clock.STARTED)
        self.assertTrue(result.failed)

    def test_a_tick_with_nothing_refused_has_not_failed(self):
        result, _ = _tick({ATLAS: Repo([run("schedule", 400)])})
        self.assertFalse(result.failed)


class SummaryTest(unittest.TestCase):

    def test_one_line_per_repo_with_both_ages_and_the_read_count(self):
        armed = run("repository_dispatch", 12)
        result, api = _tick({
            ATLAS: Repo([armed, run("schedule", 95)], {armed["id"]: ARMED}),
            BOOKS: Repo([run("schedule", 40)]),
        })
        text = result.summary("EveryBite")
        atlas = next(line for line in text.splitlines() if "`atlas`" in line)
        self.assertIn("12 minutes", atlas)
        self.assertIn("repository_dispatch", atlas)
        self.assertIn("95 minutes", atlas)
        self.assertIn("skipped as recent", atlas)
        books = next(line for line in text.splitlines() if "`books`" in line)
        self.assertIn("40 minutes", books)
        self.assertIn("started", books)
        self.assertEqual(result.reads, len(api.paths))
        self.assertIn(f"{len(api.paths)} GitHub read", text)

    def test_a_repo_with_no_schedule_run_on_the_page_says_so(self):
        armed = run("repository_dispatch", 12)
        result, _ = _tick({ATLAS: Repo([armed], {armed["id"]: ARMED})})
        self.assertIn("no schedule run", _line(result, "atlas").text())


class CliTest(unittest.TestCase):
    """`sweep_clock.py tick --owner X`: the summary file, the exit code."""

    def _main(self, repos, roster, refuse_post=None):
        api = FakeGitHub(repos, refuse_post=refuse_post)
        with tempfile.TemporaryDirectory() as directory:
            fleet = Path(directory) / "repo-map.json"
            fleet.write_text(json.dumps(roster))
            summary = Path(directory) / "summary.md"
            with mock.patch.object(sweep_clock, "_reader", return_value=api), \
                    mock.patch.object(sweep_clock, "_gh_post", api.post):
                code = sweep_clock.main(["tick", "--owner", "EveryBite",
                                         "--map", str(fleet), "--now", NOW,
                                         "--summary", str(summary)])
            return code, summary.read_text(), api

    def test_the_owner_narrows_the_roster_and_the_summary_is_written(self):
        code, text, api = self._main(
            {ATLAS: Repo([run("schedule", 40)]), DELTASOLV: Repo([run("schedule", 40)])},
            {"atlas": ATLAS, "deltasolv": DELTASOLV})
        self.assertEqual(code, 0)
        self.assertEqual([p for p, _ in api.posts], [f"repos/{ATLAS}/dispatches"])
        self.assertIn("`atlas`", text)
        self.assertNotIn("deltasolv", text)

    def test_a_refused_dispatch_fails_the_leg(self):
        code, text, _ = self._main(
            {ATLAS: Repo([run("schedule", 40)])}, {"atlas": ATLAS},
            refuse_post={ATLAS: "HTTP 404: Not Found"})
        self.assertEqual(code, 1)
        self.assertIn("HTTP 404: Not Found", text)

    def test_the_real_post_is_one_gh_api_post_with_the_body_on_stdin(self):
        done = mock.Mock(returncode=0, stdout="", stderr="")
        with mock.patch.object(sweep_clock.subprocess, "run",
                               return_value=done) as called:
            sweep_clock._gh_post(f"repos/{ATLAS}/dispatches",
                                 {"event_type": "reconcile", "client_payload": {}})
        argv = called.call_args.args[0]
        self.assertEqual(argv[:4], ["gh", "api", "--method", "POST"])
        self.assertIn(f"repos/{ATLAS}/dispatches", argv)
        self.assertEqual(json.loads(called.call_args.kwargs["input"]),
                         {"event_type": "reconcile", "client_payload": {}})

    def test_a_refused_real_post_is_refused_with_githubs_answer(self):
        done = mock.Mock(returncode=1, stdout="", stderr="gh: Not Found (HTTP 404)")
        with mock.patch.object(sweep_clock.subprocess, "run", return_value=done):
            with self.assertRaises(sweep_clock.Refused) as caught:
                sweep_clock._gh_post(f"repos/{ATLAS}/dispatches", {})
        self.assertIn("HTTP 404", str(caught.exception))


# --------------------------------------------------------------------------- #
# 3. the ages — one file, read by both scripts                                 #
# --------------------------------------------------------------------------- #


class AgesTest(unittest.TestCase):

    def test_the_config_carries_both_ages_and_explains_both(self):
        doc = json.loads(SWEEP_WATCH.read_text())
        self.assertEqual(doc["clock_after_minutes"], 25)
        self.assertEqual(doc["silent_after_minutes"], 60)
        self.assertIn("clock_after_minutes", doc["_readme"])
        self.assertIn("silent_after_minutes", doc["_readme"])
        self.assertEqual(sweep_clock.clock_after_minutes(), 25)
        self.assertEqual(nightly_watch.silent_after_minutes(), 60)

    def test_an_unusable_clock_age_is_refused_not_guessed(self):
        for value in (None, 0, -5, "25", True):
            with self.subTest(value=value), tempfile.TemporaryDirectory() as d:
                path = Path(d) / "sweep-watch.json"
                path.write_text(json.dumps({"clock_after_minutes": value,
                                            "silent_after_minutes": 60}))
                with self.assertRaises(ValueError):
                    sweep_clock.clock_after_minutes(path)

    def test_neither_script_writes_an_age_of_its_own(self):
        clock = (ROOT / "scripts" / "sweep_clock.py").read_text()
        self.assertIsNone(re.search(r"(?<![\w.])(25|60)(?![\w.])", clock),
                          "the clock's age is config/sweep-watch.json's")
        watch = (ROOT / "scripts" / "nightly_watch.py").read_text()
        self.assertIsNone(re.search(r"(?<![\w.])25(?![\w.])", watch))
        self.assertIsNone(re.search(r"silent_after\w* = \d", watch))


# --------------------------------------------------------------------------- #
# 4. the wiring — .github/workflows/sweep-clock.yml                            #
# --------------------------------------------------------------------------- #

CRON = "13,28,43,58 * * * *"
APP_TOKEN_ACTION = "actions/create-github-app-token"


def _cron_minutes(field: str) -> set:
    out: set = set()
    for part in field.split(","):
        base, _, step = part.partition("/")
        every = int(step) if step else 1
        if base == "*":
            lo, hi = 0, 59
        elif "-" in base:
            lo, hi = (int(x) for x in base.split("-", 1))
        else:
            lo = int(base)
            hi = 59 if step else lo
        out.update(range(lo, hi + 1, every))
    return out


def _cron_lines(path: Path) -> list:
    return re.findall(r"""^\s*-?\s*cron:\s*["']?([^"'#\n]+?)["']?\s*(?:#.*)?$""",
                      path.read_text(encoding="utf-8"), flags=re.M)


class WiringTest(unittest.TestCase):

    def setUp(self):
        self.doc = yaml.safe_load(CLOCK_WORKFLOW.read_text())
        self.jobs = self.doc["jobs"]

    def _leg(self):
        [leg] = [job for job in self.jobs.values()
                 if "matrix" in (job.get("strategy") or {})]
        return leg

    def test_the_triggers(self):
        on = check_workflow_watchers.on_block(self.doc)
        self.assertEqual(set(on), {"schedule", "workflow_dispatch"})
        self.assertEqual([e["cron"] for e in on["schedule"]], [CRON])
        self.assertEqual(_cron_lines(CLOCK_WORKFLOW), [CRON])

    def test_no_other_cron_in_this_repo_uses_its_minutes(self):
        mine = _cron_minutes(CRON.split()[0])
        self.assertEqual(mine, {13, 28, 43, 58})
        read, clashes = 0, []
        for path in sorted(WORKFLOWS.glob("*.yml")):
            if path == CLOCK_WORKFLOW:
                continue
            for cron in _cron_lines(path):
                read += 1
                hit = _cron_minutes(cron.split()[0]) & mine
                if hit:
                    clashes.append(f"{path.name}: {cron!r} on {sorted(hit)}")
        self.assertGreaterEqual(read, 10)
        self.assertEqual(clashes, [])

    def test_the_owners_job_reads_the_roster_the_watch_reads(self):
        owners = self.jobs["owners"]
        runs = [s.get("run", "") for s in owners["steps"]]
        self.assertIn("python3 scripts/nightly_watch.py owners", runs)
        self.assertIn("owners", owners["outputs"])

    def test_one_matrix_leg_per_roster_owner(self):
        leg = self._leg()
        self.assertEqual(leg["needs"], "owners")
        self.assertEqual(leg["strategy"]["matrix"]["owner"],
                         "${{ fromJSON(needs.owners.outputs.owners) }}")
        self.assertIs(leg["strategy"]["fail-fast"], False)

    def test_each_leg_mints_the_worker_apps_token_for_its_owner(self):
        [mint] = [s for s in self._leg()["steps"]
                  if APP_TOKEN_ACTION in str(s.get("uses", ""))]
        self.assertEqual(mint["with"]["app-id"], "${{ secrets.BUREAU_APP_ID }}")
        self.assertEqual(mint["with"]["private-key"],
                         "${{ secrets.BUREAU_APP_PRIVATE_KEY }}")
        self.assertEqual(mint["with"]["owner"], "${{ matrix.owner }}")
        self.assertTrue(mint.get("id"))

    def test_the_leg_runs_the_clock_with_that_token(self):
        leg = self._leg()
        mint = next(s for s in leg["steps"]
                    if APP_TOKEN_ACTION in str(s.get("uses", "")))
        [tick] = [s for s in leg["steps"] if "sweep_clock.py" in s.get("run", "")]
        self.assertEqual(tick["env"]["GH_TOKEN"],
                         f"${{{{ steps.{mint['id']}.outputs.token }}}}")
        self.assertEqual(tick["env"]["OWNER"], "${{ matrix.owner }}")
        self.assertEqual(" ".join(tick["run"].split()),
                         'python3 scripts/sweep_clock.py tick --owner "$OWNER" '
                         '--summary "$GITHUB_STEP_SUMMARY"')

    def test_it_writes_nothing_with_this_repos_own_token(self):
        self.assertEqual(self.doc["permissions"], {"contents": "read"})
        for job in self.jobs.values():
            self.assertNotIn("permissions", job)

    def test_the_medic_watches_it(self):
        self.assertEqual(self.doc["name"], "Sweep Clock")
        medic = yaml.safe_load(MEDIC_STUB.read_text())
        watched = check_workflow_watchers.on_block(medic)["workflow_run"]["workflows"]
        self.assertIn("Sweep Clock", watched)

    def test_the_stub_the_clock_dispatches_listens_for_the_event_it_sends(self):
        """bureau-pipeline's own sweep takes `repository_dispatch` of type
        `reconcile` and passes `client_payload.reason` through as
        `sweep_reason`, so a payload with no reason is a full pass."""
        stub = yaml.safe_load(SELF_RECONCILE.read_text())
        on = check_workflow_watchers.on_block(stub)
        self.assertIn(sweep_clock.EVENT_TYPE, on["repository_dispatch"]["types"])
        self.assertEqual(stub["jobs"]["call"]["with"]["sweep_reason"],
                         "${{ github.event.client_payload.reason }}")
        self.assertEqual(sweep_clock.EVENT_TYPE, "reconcile")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
