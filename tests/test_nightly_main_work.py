"""RED-first tests for the skipped-main-work alarm (DRE-15168).

Nightly Watch checks that a scheduled run HAPPENED, and by design not how it
ended. So a practice that runs only on a schedule can end green with its main
work skipped and nobody hears of it. A workflow now says in its own file which
job and step are its main work:

    # nightly-main-work: <job id> / <step name>
    # nightly-main-work-skips: <reason>      (only when a skip is on purpose)

and the watcher looks that step up in the newest finished scheduled run on the
default branch. What these tests hold it to:

  1. A green run whose marked step was skipped is named, on one console alert
     per repository, `nightly_watch:<roster-slug>:main_work_skipped`.
  2. Not read is never fine: it raises today's `cannot_read`.
  3. A red run, or no finished run yet, neither raises nor clears.
  4. No workflow is called LATE for it: only today's nightlies have an age.
"""

import contextlib
import io
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import nightly_watch  # noqa: E402
import test_nightly_watch as base  # noqa: E402
from test_nightly_watch import (  # noqa: E402
    ATLAS, BOOKS, NOW, RUN_URL, FakeGitHub, FakeRepo, run_record,
)

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"

PATH = ".github/workflows/keep.yml"
STEP = "Run the lanes"

#: Runs only on a schedule, and its main work is a matrix job: the shape of
#: this repo's own `hygiene.yml`.
KEEP = """
# nightly-main-work: keep / Run the lanes
name: Hygiene
on:
  schedule:
    - cron: "37 * * * *"
jobs:
  read:
    name: Read the board
    runs-on: ubuntu-latest
    steps:
      - run: echo read
  keep:
    name: Keep ${{ matrix.owner }}
    needs: read
    strategy:
      matrix:
        owner: [a, b]
    runs-on: ubuntu-latest
    steps:
      - name: Run the lanes
        run: echo lanes
"""
ON_PURPOSE = KEEP.replace(
    "name: Hygiene", "# nightly-main-work-skips: paused until spring\nname: Hygiene", 1)
UNMARKED = KEEP.replace("# nightly-main-work: keep / Run the lanes\n", "")

#: A job with no `name:`, listed under its id: `groom-week.yml`'s `week`.
UNNAMED = """
# nightly-main-work: week / Score the week
name: Groom Week
on:
  schedule:
    - cron: "11 10 * * 0"
jobs:
  week:
    runs-on: ubuntu-latest
    steps:
      - name: Score the week
        run: echo score
"""


def job(name, conclusion="success", steps=None):
    """A run's job as GitHub lists it. `steps` is {step name: conclusion}."""
    return {"name": name, "status": "completed", "conclusion": conclusion,
            "steps": [{"name": k, "conclusion": v} for k, v in (steps or {}).items()]}


READ = job("Read the board", steps={"echo": "success"})
UNFILLED = job("Keep ${{ matrix.owner }}", "skipped")


def leg(name, step="success", conclusion="success"):
    return job(f"Keep {name}", conclusion, {"Set up": "success", STEP: step})


def run(jobs, *, conclusion="success", hours_ago=1.0, **kw):
    record = run_record(conclusion=conclusion, hours_ago=hours_ago,
                        event="schedule", **kw)
    record["jobs"] = jobs
    return record


def repo_of(*runs, text=KEEP, **kw):
    return FakeRepo(workflows={PATH: ("Hygiene", text)},
                    runs={"keep.yml": list(runs)}, **kw)


def token(slug):
    return f"main_work_skipped:{slug}"


class Hour:
    """One hour of the watcher over a declared fleet: the job's own Decide
    step, with its outputs, both streams and the files it wrote."""

    def __init__(self, repos, *, owner="EveryBite", now=NOW, api=None, temp=None):
        self.api = api or FakeGitHub(repos)
        self._own = None if temp else tempfile.TemporaryDirectory()
        self.temp = temp or Path(self._own.name)
        out = self.temp / "github-output"
        out.write_text("")
        self.stdout, self.stderr = io.StringIO(), io.StringIO()
        roster = {name.split("/")[-1]: name for name in repos}
        with mock.patch.object(nightly_watch, "roster", lambda *a: roster), \
                mock.patch.object(nightly_watch, "_gh_api",
                                  lambda path, budget=None: self.api(path)), \
                mock.patch.dict("os.environ", {"GITHUB_OUTPUT": str(out)}), \
                contextlib.redirect_stdout(self.stdout), \
                contextlib.redirect_stderr(self.stderr):
            nightly_watch.main([
                "watch", "--owner", owner, "--now", now,
                "--title-file", str(self.temp / "alarm-title.txt"),
                "--body-file", str(self.temp / "alarm-body.md"),
                "--sweep-dir", str(self.temp / "sweep"),
                "--main-work-dir", str(self.temp / "main-work")])
        self.outputs = dict(line.split("=", 1)
                            for line in out.read_text().splitlines())
        self.raised = self.outputs["raise"].split()
        self.resolved = self.outputs["resolve"].split()

    @property
    def body(self):
        """What the alert, or the verdict's own body, says."""
        return (self.temp / "alarm-body.md").read_text()

    def alert(self, slug):
        where = self.temp / "main-work"
        return ((where / f"{slug}.title").read_text(),
                (where / f"{slug}.md").read_text())

    @property
    def line(self):
        lines = [x for x in self.stderr.getvalue().splitlines()
                 if x.startswith(nightly_watch.MAIN_WORK_TAG)]
        assert len(lines) == 1, lines
        return lines[0]

    @property
    def counts(self):
        return {k: int(v) for k, v in re.findall(r"([a-z-]+)=(\d+)", self.line)}


def counts(**kw):
    return {**{"marked": 0, "done": 0, "skipped": 0, "on-purpose": 0,
               "unread": 0, "unmarked": 0},
            **{k.replace("_", "-"): v for k, v in kw.items()}}


class SkippedTest(unittest.TestCase):
    """A green run whose main work was skipped is named."""

    def assert_skipped(self, hour, slug="atlas"):
        self.assertEqual(hour.raised, [token(slug)])
        self.assertNotIn(token(slug), hour.resolved)
        self.assertEqual(hour.counts, counts(marked=1, skipped=1))

    def test_a_schedule_only_workflow_with_its_step_skipped_is_named(self):
        record = run([READ, leg("a", "skipped")])
        hour = Hour({ATLAS: repo_of(record)})
        self.assert_skipped(hour)
        title, body = hour.alert("atlas")
        self.assertEqual(title, f"A scheduled run skipped its main work — {ATLAS}")
        for named in (f"{ATLAS} · Hygiene", STEP,
                      f"https://github.com/{ATLAS}/actions/runs/{record['id']}"):
            self.assertIn(named, body)

    def test_a_job_skipped_whole_under_its_unfilled_name(self):
        """GitHub lists a skipped matrix job once, name not filled in, with no
        steps (run 53000844463, `Repair ${{ matrix.card }}`)."""
        self.assert_skipped(Hour({ATLAS: repo_of(run([READ, UNFILLED]))}))

    def test_a_skipped_job_without_a_name_is_found_by_its_id(self):
        self.assert_skipped(Hour({ATLAS: repo_of(run([job("week", "skipped")]),
                                                 text=UNNAMED)}))

    def test_every_leg_skipping_the_step_is_skipped(self):
        self.assert_skipped(Hour({ATLAS: repo_of(
            run([READ, leg("a", "skipped"), leg("b", "skipped")]))}))

    def test_a_run_github_concludes_skipped_is_judged(self):
        """When every job is skipped GitHub concludes the run `skipped`. No
        rail repairs that one, so it is read, not passed over as red."""
        self.assert_skipped(Hour({ATLAS: repo_of(
            run([UNFILLED], conclusion="skipped"))}))

    def test_two_repos_get_two_alerts(self):
        hour = Hour({ATLAS: repo_of(run([UNFILLED])), BOOKS: repo_of(run([UNFILLED]))})
        self.assertEqual(hour.raised, [token("atlas"), token("books")])

    def test_every_skipped_workflow_of_the_repo_is_in_the_one_body(self):
        repo = FakeRepo(
            workflows={PATH: ("Hygiene", KEEP),
                       ".github/workflows/week.yml": ("Groom Week", UNNAMED)},
            runs={"keep.yml": run([UNFILLED]),
                  "week.yml": run([job("week", "skipped")])})
        hour = Hour({ATLAS: repo})
        self.assertEqual(hour.raised, [token("atlas")])
        _, body = hour.alert("atlas")
        for named in ("Hygiene", STEP, "Groom Week", "Score the week"):
            self.assertIn(named, body)

    def test_it_stands_beside_a_missing_nightly(self):
        repo = repo_of(run([UNFILLED]))
        repo.workflows[".github/workflows/ci.yml"] = ("CI", base.NIGHTLY_CI)
        repo.runs["ci.yml"] = run_record(hours_ago=30)
        hour = Hour({ATLAS: repo})
        self.assertEqual(hour.raised, [nightly_watch.DID_NOT_RUN, token("atlas")])


class DoneTest(unittest.TestCase):
    """The work was done, or its skip was declared: nothing is raised."""

    def assert_done(self, hour):
        self.assertEqual(hour.raised, [])
        self.assertIn(token("atlas"), hour.resolved)
        self.assertEqual(hour.counts, counts(marked=1, done=1))

    def test_one_leg_did_it_and_another_skipped_it(self):
        self.assert_done(Hour({ATLAS: repo_of(
            run([READ, leg("a", "skipped"), leg("b")]))}))

    def test_one_leg_did_it_beside_a_leg_that_cannot_be_read(self):
        self.assert_done(Hour({ATLAS: repo_of(
            run([job("Keep a", steps={"Set up": "success"}), leg("b")]))}))

    def test_any_ending_but_skipped_is_done(self):
        """A step that failed under `continue-on-error` leaves its run green."""
        self.assert_done(Hour({ATLAS: repo_of(run([leg("a", "failure")]))}))

    def test_another_jobs_listing_is_not_the_marked_jobs(self):
        """A name made only of an expression matches any listed job; the ones
        another job in the file spells out are that job's."""
        text = KEEP.replace("name: Keep ${{ matrix.owner }}",
                            "name: ${{ matrix.owner }}")
        hour = Hour({ATLAS: repo_of(
            run([READ, job("${{ matrix.owner }}", "skipped")]), text=text)})
        self.assertEqual(hour.raised, [token("atlas")])

    def test_a_skip_on_purpose_raises_nothing(self):
        hour = Hour({ATLAS: repo_of(run([READ, UNFILLED]), text=ON_PURPOSE)})
        self.assertEqual(hour.raised, [])
        self.assertIn(token("atlas"), hour.resolved)
        self.assertEqual(hour.counts, counts(marked=1, on_purpose=1))
        self.assertIn("paused until spring", hour.stdout.getvalue())

    def test_a_skips_line_with_no_reason_excuses_nothing(self):
        text = ON_PURPOSE.replace(" paused until spring", "")
        hour = Hour({ATLAS: repo_of(run([UNFILLED]), text=text)})
        self.assertEqual(hour.raised, [token("atlas")])

    def test_the_alert_clears_once_a_later_run_did_the_work(self):
        skipped = run([READ, UNFILLED], hours_ago=2)
        first = Hour({ATLAS: repo_of(skipped)})
        self.assertEqual(first.raised, [token("atlas")])
        self.assert_done(Hour({ATLAS: repo_of(
            run([READ, leg("a")], hours_ago=1), skipped)}))

    def test_the_alert_clears_once_the_mark_is_gone(self):
        hour = Hour({ATLAS: repo_of(run([UNFILLED]), text=UNMARKED)})
        self.assertIn(token("atlas"), hour.resolved)

    def test_an_archived_repo_is_not_held_to_its_last_run(self):
        """It runs no schedule, so no later run could ever clear it."""
        hour = Hour({ATLAS: repo_of(run([UNFILLED]), archived=True)})
        self.assertEqual(hour.raised, [])


class NotReadTest(unittest.TestCase):
    """Not read raises `cannot_read` and is never fine."""

    def assert_not_read(self, hour, *named, unmarked=0):
        self.assertEqual(hour.raised, [nightly_watch.CANNOT_READ])
        self.assertNotIn(token("atlas"), hour.resolved)
        self.assertNotIn(nightly_watch.CANNOT_READ, hour.resolved)
        self.assertEqual(hour.counts,
                         counts(marked=1, unread=1, unmarked=unmarked))
        for text in (f"{ATLAS} · Hygiene", *named):
            self.assertIn(text, hour.body)

    def test_a_mark_naming_a_job_the_file_does_not_have(self):
        text = KEEP.replace("work: keep /", "work: kept /")
        self.assert_not_read(Hour({ATLAS: repo_of(run([leg("a")]), text=text)}),
                             "kept")

    def test_a_marked_job_the_run_does_not_have(self):
        self.assert_not_read(Hour({ATLAS: repo_of(run([READ]))}), "keep")

    def test_a_step_the_job_that_ran_does_not_list(self):
        self.assert_not_read(Hour({ATLAS: repo_of(
            run([job("Keep a", steps={"Set up": "success"})]))}), STEP)

    def test_one_unread_leg_beside_a_skipped_one(self):
        self.assert_not_read(Hour({ATLAS: repo_of(
            run([leg("a", "skipped"), job("Keep b", steps={"x": "success"})]))}))

    def test_a_step_with_no_ending_is_not_done(self):
        self.assert_not_read(Hour({ATLAS: repo_of(run([leg("a", None)]))}))

    def test_a_mark_that_names_no_step_or_is_written_twice(self):
        mark = "# nightly-main-work: keep / Run the lanes\n"
        for text in (KEEP.replace(" / Run the lanes", "", 1),
                     KEEP.replace(mark, mark + mark)):
            with self.subTest(text=text[:80]):
                self.assert_not_read(Hour({ATLAS: repo_of(run([leg("a")]), text=text)}))

    def _refusing(self, repos, where, throttled=False):
        class Refuses(FakeGitHub):
            def __call__(self, path):
                if where(path):
                    self.paths.append(path)
                    raise nightly_watch.Unreadable("GitHub refused",
                                                   throttled=throttled)
                return super().__call__(path)
        return Refuses(repos)

    def test_jobs_or_runs_github_refuses(self):
        for part in ("/jobs?", "/runs?"):
            with self.subTest(part=part):
                repos = {ATLAS: repo_of(run([leg("a")]))}
                self.assert_not_read(Hour(repos, api=self._refusing(
                    repos, lambda p: part in p)))

    def test_an_answer_with_no_list_in_it(self):
        class NoList(FakeGitHub):
            def __call__(self, path):
                return {} if "/jobs?" in path else super().__call__(path)
        repos = {ATLAS: repo_of(run([leg("a")]))}
        self.assert_not_read(Hour(repos, api=NoList(repos)))

    def test_a_throttle_stops_the_reading_and_clears_nothing(self):
        repos = {ATLAS: repo_of(run([leg("a")])), BOOKS: repo_of(run([leg("a")]))}
        api = self._refusing(repos, lambda p: "/jobs?" in p, throttled=True)
        hour = Hour(repos, api=api)
        self.assertEqual((hour.raised, hour.resolved), ([], []))
        self.assertFalse([p for p in api.paths if BOOKS in p])
        self.assertEqual(hour.counts, counts(marked=1, unread=1))

    def test_a_file_that_cannot_be_read_does_not_clear_the_alert(self):
        """Whether it carries a mark is unknown, so nothing is shown gone."""
        hour = Hour({ATLAS: repo_of(run([leg("a")]), unreadable_files={PATH})})
        self.assertEqual(hour.raised, [nightly_watch.CANNOT_READ])
        self.assertNotIn(token("atlas"), hour.resolved)

    def test_another_workflows_unread_nightly_does_not_hold_the_alert(self):
        """Its file was read and carries no mark: this condition is gone."""
        repo = repo_of(run([leg("a")]))
        repo.workflows[".github/workflows/ci.yml"] = ("CI", base.NIGHTLY_CI)
        repos = {ATLAS: repo}
        hour = Hour(repos, api=self._refusing(repos, lambda p: "/ci.yml/runs?" in p))
        self.assertEqual(hour.raised, [nightly_watch.CANNOT_READ])
        self.assertEqual(hour.resolved, [token("atlas")])

    def test_a_skipped_one_beside_an_unread_one_raises_both(self):
        repo = repo_of(run([UNFILLED]))
        repo.workflows[".github/workflows/week.yml"] = ("Groom Week", UNNAMED)
        repo.runs["week.yml"] = run([job("other")])
        hour = Hour({ATLAS: repo})
        self.assertEqual(hour.raised, [nightly_watch.CANNOT_READ, token("atlas")])


class NotJudgedTest(unittest.TestCase):
    """A red run, or none finished, counts in `marked` and nowhere else."""

    def assert_silent(self, hour):
        self.assertEqual(hour.raised, [])
        self.assertNotIn(token("atlas"), hour.resolved)
        self.assertEqual(hour.counts, counts(marked=1))

    def test_a_red_run_neither_raises_nor_clears(self):
        for jobs in ([UNFILLED], [leg("a")]):
            hour = Hour({ATLAS: repo_of(run(jobs, conclusion="failure"),
                                        run([UNFILLED], hours_ago=3))})
            self.assert_silent(hour)
            self.assertFalse([p for p in hour.api.paths if "/jobs?" in p])

    def test_a_red_workflow_holds_the_alert_beside_one_that_did_its_work(self):
        repo = repo_of(run([leg("a")]))
        repo.workflows[".github/workflows/week.yml"] = ("Groom Week", UNNAMED)
        repo.runs["week.yml"] = run([job("week")], conclusion="failure")
        hour = Hour({ATLAS: repo})
        self.assertEqual(hour.raised, [])
        self.assertNotIn(token("atlas"), hour.resolved)

    def test_no_finished_run_yet_neither_raises_nor_clears(self):
        self.assert_silent(Hour({ATLAS: repo_of()}))
        self.assert_silent(Hour({ATLAS: repo_of(
            run([UNFILLED], status="in_progress", conclusion=None))}))

    def test_a_new_workflow_does_not_hold_the_alert_of_one_that_is_done(self):
        repo = repo_of(run([leg("a")]))
        repo.workflows[".github/workflows/week.yml"] = ("Groom Week", UNNAMED)
        self.assertIn(token("atlas"), Hour({ATLAS: repo}).resolved)

    def test_an_unfinished_run_is_looked_past(self):
        hour = Hour({ATLAS: repo_of(
            run([leg("a")], status="in_progress", conclusion=None),
            run([UNFILLED], hours_ago=2))})
        self.assertEqual(hour.raised, [token("atlas")])

    def test_a_run_on_another_branch_is_not_the_reading(self):
        hour = Hour({ATLAS: repo_of(run([UNFILLED], head_branch="side"),
                                    run([leg("a")], hours_ago=2))})
        self.assertEqual(hour.raised, [])


class AgeTest(unittest.TestCase):
    """The 26-hour limit stays with today's nightlies."""

    def test_a_schedule_only_workflow_is_never_late(self):
        for hours in (27, 24 * 8, 24 * 90):
            with self.subTest(hours=hours):
                hour = Hour({ATLAS: repo_of(run([leg("a")], hours_ago=hours))})
                self.assertEqual(hour.raised, [])
                self.assertEqual(hour.counts, counts(marked=1, done=1))

    def test_a_marked_nightly_is_judged_on_both(self):
        text = KEEP.replace("on:\n", "on:\n  pull_request:\n", 1)
        hour = Hour({ATLAS: repo_of(run([UNFILLED], hours_ago=27), text=text)})
        self.assertEqual(hour.raised, [nightly_watch.DID_NOT_RUN, token("atlas")])
        fresh = Hour({ATLAS: repo_of(run([leg("a")], hours_ago=25), text=text)})
        self.assertEqual(fresh.raised, [])


class UnmarkedTest(unittest.TestCase):
    def test_no_mark_raises_nothing_and_is_counted(self):
        hour = Hour({ATLAS: repo_of(run([UNFILLED]), text=UNMARKED)})
        self.assertEqual(hour.raised, [])
        self.assertEqual(hour.counts, counts(unmarked=1))
        self.assertFalse([p for p in hour.api.paths if "/runs" in p],
                         "no run is read for a workflow without the mark")

    def test_a_workflow_with_no_schedule_is_not_counted(self):
        self.assertEqual(Hour({ATLAS: repo_of(text=base.PR_ONLY_CI)}).counts, counts())


class PagesTest(unittest.TestCase):
    def test_the_jobs_are_read_to_the_end_of_the_list(self):
        """135 legs; only the last page holds the one that did the work."""
        jobs = [leg(str(i), "skipped") for i in range(134)] + [leg("z")]

        class Paged(FakeGitHub):
            def __call__(self, path):
                asked = re.search(r"/jobs\?per_page=100(?:&page=(\d+))?$", path)
                if not asked:
                    return super().__call__(path)
                self.paths.append(path)
                at = (int(asked.group(1) or 1) - 1) * 100
                return {"total_count": self.total, "jobs": jobs[at:at + 100]}

        repos = {ATLAS: repo_of(run(jobs))}
        api = Paged(repos)
        api.total = len(jobs)
        self.assertEqual(Hour(repos, api=api).counts, counts(marked=1, done=1))
        # A list that ends short of its own total was read in part.
        api = Paged(repos)
        api.total = 500
        jobs[-1] = leg("z", "skipped")
        self.assertEqual(Hour(repos, api=api).counts, counts(marked=1, unread=1))


class CountLineTest(unittest.TestCase):
    def test_the_line_is_on_standard_error_only(self):
        hour = Hour({ATLAS: repo_of(run([UNFILLED]))})
        self.assertEqual(nightly_watch.MAIN_WORK_TAG, "nightly-main-work:")
        self.assertEqual(hour.line,
                         "nightly-main-work: owner=EveryBite marked=1 done=0 "
                         "skipped=1 on-purpose=0 unread=0 unmarked=0")
        self.assertNotIn("owner=EveryBite", hour.stdout.getvalue())

    def test_an_owner_with_nothing_marked_still_prints_it(self):
        self.assertEqual(Hour({}).counts, counts())


class StepsTest(unittest.TestCase):
    """`nightly-watch.yml`'s raise and resolve steps, run as written."""

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.client = base._FakeClient(self._dir.name)

    def tearDown(self):
        self._dir.cleanup()

    def _hour(self, *runs):
        hour = Hour({ATLAS: repo_of(*runs)}, now=base.ORDINARY, temp=self.client.temp)
        env = {"OWNER": "EveryBite", "RUN_URL": RUN_URL,
               "RAISE": hour.outputs["raise"], "RESOLVE": hour.outputs["resolve"],
               "RECONFIRM": hour.outputs["reconfirm"]}
        for step, wanted in ((base._raise_step(), hour.raised),
                             (base._resolve_step(), hour.resolved)):
            if wanted:
                self.client.run(step, env)
        return hour

    def _calls(self, verb):
        return [c for c in self.client.calls("pipeline_notice.py")
                if c["argv"][0] == verb]

    def test_the_raise_step_keys_the_repository_at_warn(self):
        hour = self._hour(run([UNFILLED]))
        [call] = self._calls("raise")
        title, body = hour.alert("atlas")
        self.assertEqual(base._flag(call["argv"], "--notice"),
                         ["nightly_watch:atlas:main_work_skipped"])
        self.assertEqual(base._flag(call["argv"], "--severity"), ["WARN"])
        for flag in ("--title", "--fallback-title"):
            self.assertEqual(base._flag(call["argv"], flag), [title])
        self.assertEqual(call["body"], body + "\nWatch run: " + RUN_URL + "\n")

    def test_the_resolve_step_clears_the_same_key(self):
        self._hour(run([leg("a")]))
        self.assertEqual(self._calls("raise"), [])
        self.assertIn(["resolve", "--notice", "nightly_watch:atlas:main_work_skipped"],
                      [c["argv"] for c in self._calls("resolve")])

    def test_a_slug_the_key_cannot_hold_stops_either_step(self):
        for step, name in ((base._raise_step(), "RAISE"),
                           (base._resolve_step(), "RESOLVE")):
            with self.assertRaises(AssertionError):
                self.client.run(step, {"OWNER": "EveryBite", "RUN_URL": RUN_URL,
                                       "RECONFIRM": "true",
                                       name: "main_work_skipped:a$b"})
        self.assertEqual(self.client.calls("pipeline_notice.py"), [])

    def test_the_decide_step_hands_the_files_over(self):
        decide = next(s for s in base._steps(base.WATCH_WORKFLOW)
                      if s.get("id") == "decide")
        self.assertIn('--main-work-dir "$RUNNER_TEMP/main-work"', decide["run"])

    def test_the_notice_writers_row_names_the_title_the_code_writes(self):
        rows = json.loads(base.NOTICE_WRITERS.read_text())["writers"]
        row = next(r for r in rows if r["id"] == "nightly-watch")
        self.assertIn(nightly_watch.title_for(
            nightly_watch.MAIN_WORK_SKIPPED_TITLE, "<owner/repo>"), row["title"])


class LiveMarksTest(unittest.TestCase):
    """The marks this repo's own files carry."""

    MARKS = {
        "hygiene.yml": ("keep", "Run the lanes over this owner's leg"),
        "groom-week.yml": ("week", "Score the week, record main, build the cases"),
        "parts-sweep.yml": ("sweep",
                            "Count the copies of shared parts, now and a week ago"),
    }

    def test_each_mark_names_a_job_and_a_step_that_exist(self):
        for name, wanted in self.MARKS.items():
            with self.subTest(file=name):
                text = (WORKFLOWS / name).read_text()
                mark = nightly_watch.main_work_mark(text)
                self.assertEqual((mark.job, mark.step), wanted)
                self.assertEqual((mark.problem, mark.skips), ("", ""))
                doc = yaml.safe_load(text)
                self.assertIn(mark.job, doc["jobs"])
                self.assertIn(mark.step, [s.get("name") for s in
                                          doc["jobs"][mark.job]["steps"]])

    def test_every_mark_in_this_repo_names_a_real_step(self):
        for path in sorted(WORKFLOWS.glob("*.yml")):
            mark = nightly_watch.main_work_mark(path.read_text())
            if mark is None:
                continue
            with self.subTest(file=path.name):
                self.assertEqual(mark.problem, "")
                steps = yaml.safe_load(path.read_text())["jobs"][mark.job]["steps"]
                self.assertIn(mark.step, [s.get("name") for s in steps])


if __name__ == "__main__":
    unittest.main()
