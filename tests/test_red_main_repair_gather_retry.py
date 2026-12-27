"""Red-main repair — the attempt-record reads wait out the call limit (DRE-6963).

On 2026-10-11 the fleet's GitHub login ran out of calls while main was red.
Red-Main Repair run 38169396180 could not read its own attempt records, said
only `attempt records unreadable`, ended GREEN having dispatched nothing, and
nothing would have started it again while main stayed red: no pull request
merges onto a red main, so no next run on main comes. The step that made the
reads threw the reason away (`2>/dev/null || echo 'FETCH-FAILED'`).

`red_main_repair.gather_reads` is the one function that now makes those
reads. These tests drive it with a fake reader and a fake clock, so nothing
here waits:

  * a failed read is said, one line per read per try: which read, the HTTP
    status, the message's first line — never the token;
  * after a failed try it reads the login's own rate limit and waits until
    the reset plus ten seconds (two minutes when the rate limit cannot be
    read), then reads again: at most three tries, at most twenty minutes;
  * a read that never succeeds leaves the marker the decide step reads as
    `records-unreadable`, and `gather-records` exits non-zero with the one
    line that says why — a failed run, never a green "nothing to do";
  * the comparisons (`gather-compares`) ride the same retry.
"""

import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

SCRIPTS = os.path.join(os.path.dirname(__file__), "..", "scripts")
sys.path.insert(0, SCRIPTS)

import red_main_repair  # noqa: E402

REPO = "dreadnought-foundry/bureau-pipeline"
REFS_PATH = f"repos/{REPO}/git/matching-refs/heads/repair/"
PULLS_PATH = f"repos/{REPO}/pulls?state=all&per_page=100"
SHA = "a" * 40
RECORD = f"repair/DRE-6964-{SHA[:12]}"

NOW = 1_791_000_000
FAKE_TOKEN = "ghs_FAKEtokenDRE6963notARealValue0000"

# The answer GitHub gave the 12:50:09 PT replay on 2026-10-11, as `gh api`
# hands it over: the JSON body on stdout, its own one-liner on stderr.
LIMIT_BODY = json.dumps({
    "message": "API rate limit exceeded for installation ID 123249480. "
               "If you reach out to GitHub Support for help, please include "
               "the request ID 0000:0000:0000000:0000000:00000000.",
    "documentation_url": "https://docs.github.com/rest/overview/"
                         "rate-limits-for-the-rest-api",
    "status": "403",
})
LIMIT_ERR = ("gh: API rate limit exceeded for installation ID 123249480. "
             "(HTTP 403)\n")
LIMITED = (1, LIMIT_BODY, LIMIT_ERR)


def rate_limit_answer(reset: int, remaining: int = 0):
    return (0, json.dumps({
        "resources": {"core": {"limit": 5000, "used": 5000 - remaining,
                               "remaining": remaining, "reset": reset}},
        "rate": {"limit": 5000, "remaining": remaining, "reset": reset},
    }), "")


class Clock:
    """`now` and `sleep` for the function under test: sleeping moves time."""

    def __init__(self, start=NOW):
        self.t = start
        self.sleeps = []

    def now(self):
        return self.t

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.t += seconds


class FakeReader:
    """`gh api <path>` as the function sees it: `(rc, stdout, stderr)`.

    `answers[path]` is a list consumed one per call (the last one repeats);
    `rate_limit` answers the login's own rate-limit read, given the clock.
    """

    def __init__(self, answers, rate_limit=None):
        self.answers = {k: list(v) for k, v in answers.items()}
        self.rate_limit = rate_limit
        self.calls = []

    def __call__(self, path):
        self.calls.append(path)
        if path == "rate_limit":
            return self.rate_limit()
        queue = self.answers[path]
        return queue.pop(0) if len(queue) > 1 else queue[0]

    def reads_of(self, path):
        return sum(1 for c in self.calls if c == path)


def gather(reads, reader, clock, **kw):
    said = []
    result = red_main_repair.gather_reads(
        reads, reader=reader, sleep=clock.sleep, now=clock.now,
        say=said.append, **kw)
    return result, said


class RetriesAndSucceedsTest(unittest.TestCase):
    """AC 1: two rate-limited tries, then the read comes back."""

    def setUp(self):
        self.clock = Clock()
        # The limit resets 50s after whatever "now" is when it is asked.
        self.reader = FakeReader(
            {REFS_PATH: [LIMITED, LIMITED, (0, "[]", "")]},
            rate_limit=lambda: rate_limit_answer(self.clock.now() + 50))
        self.result, self.said = gather({"refs": REFS_PATH}, self.reader,
                                        self.clock)

    def test_it_returns_the_records(self):
        self.assertEqual(self.result["bodies"], {"refs": "[]"})
        self.assertEqual(self.result["failed"], {})
        self.assertEqual(self.result["tries"], 3)

    def test_it_sleeps_twice_until_the_reset_plus_ten_seconds(self):
        self.assertEqual(self.clock.sleeps, [60, 60])
        self.assertEqual(self.reader.reads_of(REFS_PATH), 3)
        self.assertEqual(self.reader.reads_of("rate_limit"), 2)

    def test_it_prints_two_reason_lines_naming_the_read(self):
        reasons = [line for line in self.said
                   if line.startswith("repair gather: read refs failed")]
        self.assertEqual(len(reasons), 2, self.said)
        for line in reasons:
            self.assertIn("HTTP 403", line)
            self.assertIn("API rate limit exceeded for installation ID "
                          "123249480", line)
        self.assertIn("try 1/3", reasons[0])
        self.assertIn("try 2/3", reasons[1])

    def test_the_reason_is_the_first_line_only(self):
        reader = FakeReader(
            {REFS_PATH: [(1, "", "gh: Bad credentials (HTTP 401)\nsecond "
                                  "line\nthird line\n"), (0, "[]", "")]},
            rate_limit=lambda: rate_limit_answer(NOW))
        _, said = gather({"refs": REFS_PATH}, reader, Clock())
        (line,) = [s for s in said if "read refs failed" in s]
        self.assertIn("HTTP 401: Bad credentials", line)
        self.assertNotIn("second line", line)


class NeverSucceedsTest(unittest.TestCase):
    """AC 2: three tries, twenty minutes at most, then records-unreadable."""

    def test_three_tries_and_never_more_than_twenty_minutes(self):
        clock = Clock()
        # A reset an hour away: waiting it out in full would blow the budget.
        reader = FakeReader({REFS_PATH: [LIMITED]},
                            rate_limit=lambda: rate_limit_answer(NOW + 3600))
        result, said = gather({"refs": REFS_PATH}, reader, clock)
        self.assertEqual(reader.reads_of(REFS_PATH), 3)
        self.assertEqual(result["tries"], 3)
        self.assertLessEqual(sum(clock.sleeps), 20 * 60)
        self.assertEqual(red_main_repair.GATHER_BUDGET_SECONDS, 20 * 60)
        self.assertEqual(red_main_repair.GATHER_TRIES, 3)
        self.assertIsNone(result["bodies"]["refs"])
        self.assertIn("refs", result["failed"])
        self.assertIn("HTTP 403", result["failed"]["refs"])

    def test_the_command_exits_non_zero_and_decide_reads_records_unreadable(self):
        clock = Clock()
        reader = FakeReader({REFS_PATH: [LIMITED], PULLS_PATH: [LIMITED]},
                            rate_limit=lambda: rate_limit_answer(NOW + 3600))
        said = []
        with tempfile.TemporaryDirectory() as td:
            refs = os.path.join(td, "refs.json")
            pulls = os.path.join(td, "pulls.json")
            rc = red_main_repair.gather_records(
                REPO, refs, pulls, reader=reader, sleep=clock.sleep,
                now=clock.now, say=said.append)
            self.assertNotEqual(rc, 0)
            self.assertLessEqual(sum(clock.sleeps), 20 * 60)
            self.assertIsNone(red_main_repair._load_records(refs, pulls))
            decided = _decide_cli(td, refs, pulls)
        self.assertEqual(decided.returncode, 0, decided.stderr)
        self.assertIn("reason=records-unreadable", decided.stdout)
        self.assertIn("go=false", decided.stdout)
        summary = [s for s in said if s.startswith("::error::")]
        self.assertEqual(len(summary), 1, said)
        self.assertIn("the repair could not read its attempt records after "
                      "3 tries: ", summary[0])
        self.assertIn("HTTP 403: API rate limit exceeded", summary[0])
        self.assertEqual(len(summary[0].splitlines()), 1)

    def test_a_read_that_comes_back_writes_the_records_and_exits_0(self):
        clock = Clock()
        pulls_body = json.dumps([{"head": {"ref": RECORD, "repo": {"full_name": REPO}},
                                  "base": {"repo": {"full_name": REPO}},
                                  "state": "open", "merged_at": None}])
        reader = FakeReader(
            {REFS_PATH: [(0, json.dumps([{"ref": f"refs/heads/{RECORD}"}]),
                          "")],
             PULLS_PATH: [LIMITED, (0, pulls_body, "")],
             PULLS_PATH + "&page=2": [(0, "[]", "")]},
            rate_limit=lambda: rate_limit_answer(NOW + 30))
        said = []
        with tempfile.TemporaryDirectory() as td:
            refs = os.path.join(td, "refs.json")
            pulls = os.path.join(td, "pulls.json")
            rc = red_main_repair.gather_records(
                REPO, refs, pulls, reader=reader, sleep=clock.sleep,
                now=clock.now, say=said.append)
            loaded = red_main_repair._load_records(refs, pulls)
        self.assertEqual(rc, 0, said)
        self.assertEqual(loaded, ([RECORD], [
            {"head_ref": RECORD, "state": "open", "merged": False}]))
        # The read that worked is not made again.
        self.assertEqual(reader.reads_of(REFS_PATH), 1)
        self.assertEqual(reader.reads_of(PULLS_PATH), 2)
        self.assertEqual(clock.sleeps, [40])
        self.assertFalse([s for s in said if s.startswith("::error::")])


class EveryPageTest(unittest.TestCase):
    """The pull requests are read to the last page, and what is kept is every
    one on a `repair/` branch, or whose branch the record does not name."""

    REFS = [(0, "[]", "")]

    @staticmethod
    def page(number):
        return PULLS_PATH + (f"&page={number}" if number > 1 else "")

    @staticmethod
    def others(count=100):
        return [_pr(1000 + n, f"agent/DRE-{n}-x", "") for n in range(count)]

    def _run(self, *pages, rate_limit=None):
        answers = {REFS_PATH: self.REFS}
        for n, answer in enumerate([*pages, [(0, "[]", "")]], 1):
            answers[self.page(n)] = (answer if isinstance(answer[0], tuple)
                                     else [(0, json.dumps(answer), "")])
        clock, said = Clock(), []
        reader = FakeReader(answers, rate_limit=rate_limit or (lambda: LIMITED))
        with tempfile.TemporaryDirectory() as td:
            refs, pulls = os.path.join(td, "refs"), os.path.join(td, "pulls")
            rc = red_main_repair.gather_records(
                REPO, refs, pulls, reader=reader, sleep=clock.sleep,
                now=clock.now, say=said.append)
            loaded = red_main_repair._load_records(refs, pulls)
        return rc, loaded, reader, clock, said

    def test_a_record_on_the_last_page_is_kept(self):
        rc, loaded, reader, _, _ = self._run(
            self.others(), self.others(), [_pr(7, RECORD, "")])
        self.assertEqual(rc, 0)
        self.assertEqual([p["head_ref"] for p in loaded[1]], [RECORD])
        self.assertEqual([c for c in reader.calls if "/pulls?" in c],
                         [self.page(n) for n in (1, 2, 3, 4)])

    def test_only_an_empty_page_is_the_last(self):
        rc, loaded, *_ = self._run(self.others(99), [_pr(7, RECORD, "")])
        self.assertEqual((rc, [p["head_ref"] for p in loaded[1]]), (0, [RECORD]))

    def test_an_empty_first_page_is_all_there_is(self):
        rc, loaded, reader, _, _ = self._run([(0, "[]", "")])
        self.assertEqual((rc, loaded), (0, ([], [])))
        self.assertEqual(reader.reads_of(self.page(2)), 0)

    def test_a_page_that_never_comes_back_is_unreadable(self):
        rc, loaded, _, clock, said = self._run(
            [_pr(7, RECORD, ""), *self.others(99)], [LIMITED],
            rate_limit=lambda: rate_limit_answer(NOW + 7200))
        self.assertEqual((rc, loaded), (1, None))
        self.assertLessEqual(sum(clock.sleeps), 20 * 60)
        (line,) = [s for s in said if s.startswith("::error::")]
        self.assertIn("pulls", line)

    def test_the_waits_of_every_page_share_one_budget(self):
        slow = [LIMITED, LIMITED, (0, json.dumps(self.others()), "")]
        *_, clock, _ = self._run(
            slow, slow, [LIMITED, LIMITED, (0, "[]", "")],
            rate_limit=lambda: rate_limit_answer(NOW + 7200))
        self.assertLessEqual(sum(clock.sleeps), 20 * 60)

    def test_a_later_page_that_is_not_a_list_is_unreadable(self):
        _, loaded, *_ = self._run(self.others(), [(0, LIMIT_BODY, "")])
        self.assertIsNone(loaded)

    def test_a_record_without_a_branch_name_is_kept_for_the_decision(self):
        _, loaded, *_ = self._run([{**_pr(7, "x", ""), "head": None}])
        self.assertIsNone(loaded)


class NoZeroSecondWaitTest(unittest.TestCase):
    """A try the budget leaves no wait for is said as one, never "waiting 0s"."""

    def test_a_reset_past_the_budget_says_so(self):
        clock = Clock()
        reader = FakeReader({REFS_PATH: [LIMITED]},
                            rate_limit=lambda: rate_limit_answer(NOW + 3600))
        result, said = gather({"refs": REFS_PATH}, reader, clock)
        self.assertEqual(clock.sleeps, [1200])
        self.assertFalse([s for s in said if "waiting 0s" in s], said)
        waits = [s for s in said if s.startswith("repair gather: waiting")
                 or "without waiting" in s]
        self.assertEqual(len(waits), 2, said)
        self.assertIn("past the 1200s left of the 1200s wait budget",
                      waits[0])
        self.assertIn("try 3/3 now, without waiting", waits[1])
        self.assertIn("past the 0s left", waits[1])


class RateLimitReadFailsTest(unittest.TestCase):
    """AC 3: no rate limit to read means a two-minute wait."""

    def test_each_wait_is_two_minutes(self):
        clock = Clock()
        reader = FakeReader({REFS_PATH: [LIMITED]},
                            rate_limit=lambda: LIMITED)
        gather({"refs": REFS_PATH}, reader, clock)
        self.assertEqual(clock.sleeps, [120, 120])
        self.assertEqual(red_main_repair.RATE_LIMIT_FALLBACK_SECONDS, 120)

    def test_an_unreadable_rate_limit_answer_waits_two_minutes_too(self):
        clock = Clock()
        reader = FakeReader({REFS_PATH: [LIMITED]},
                            rate_limit=lambda: (0, "not json", ""))
        gather({"refs": REFS_PATH}, reader, clock)
        self.assertEqual(clock.sleeps, [120, 120])

    def test_a_limit_with_calls_left_is_not_waited_out_to_the_reset(self):
        # A 502 or a secondary limit with the hourly meter still full: the
        # reset is up to an hour away and is not what failed.
        clock = Clock()
        reader = FakeReader(
            {REFS_PATH: [(1, "", "gh: HTTP 502: Bad Gateway (HTTP 502)\n")]},
            rate_limit=lambda: rate_limit_answer(NOW + 3000, remaining=4900))
        gather({"refs": REFS_PATH}, reader, clock)
        self.assertEqual(clock.sleeps, [120, 120])


class NoTokenPrintedTest(unittest.TestCase):
    """AC 4: the reason lines never carry the token, even when the error
    text a read hands back does."""

    LEAKY = (1, json.dumps({"message": f"Bad credentials {FAKE_TOKEN}"}),
             f"gh: Bad credentials for {FAKE_TOKEN} (HTTP 401)\n")

    def test_the_token_from_the_environment_is_never_said(self):
        clock = Clock()
        reader = FakeReader({REFS_PATH: [self.LEAKY],
                             PULLS_PATH: [self.LEAKY]},
                            rate_limit=lambda: self.LEAKY)
        said = []
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"GH_TOKEN": FAKE_TOKEN}), \
                tempfile.TemporaryDirectory() as td, redirect_stdout(out):
            rc = red_main_repair.gather_records(
                REPO, os.path.join(td, "r"), os.path.join(td, "p"),
                reader=reader, sleep=clock.sleep, now=clock.now,
                say=said.append)
        self.assertNotEqual(rc, 0)
        self.assertTrue(said)
        printed = "\n".join(said) + out.getvalue()
        self.assertNotIn(FAKE_TOKEN, printed)
        self.assertIn("Bad credentials", printed)

    def test_the_command_run_end_to_end_never_prints_the_token(self):
        # The real CLI and the real reader, over a `gh` that answers every
        # read with the limit and echoes the token it was handed into its own
        # error text. The rate limit has already reset, so nothing waits.
        with tempfile.TemporaryDirectory() as td:
            gh = os.path.join(td, "gh")
            with open(gh, "w") as fh:
                fh.write(FAKE_GH)
            os.chmod(gh, os.stat(gh).st_mode | stat.S_IEXEC)
            env = {**os.environ, "PATH": f"{td}{os.pathsep}{os.environ['PATH']}",
                   "GH_TOKEN": FAKE_TOKEN, "FAKE_RESET": str(NOW)}
            refs = os.path.join(td, "refs.json")
            pulls = os.path.join(td, "pulls.json")
            done = subprocess.run(
                [sys.executable, os.path.join(SCRIPTS, "red_main_repair.py"),
                 "gather-records", "--repo", REPO,
                 "--refs-out", refs, "--pulls-out", pulls],
                capture_output=True, text=True, env=env, timeout=60)
            self.assertIsNone(red_main_repair._load_records(refs, pulls))
        self.assertNotEqual(done.returncode, 0)
        self.assertNotIn(FAKE_TOKEN, done.stdout + done.stderr)
        self.assertIn("::error::the repair could not read its attempt records "
                      "after 3 tries: ", done.stdout)
        self.assertIn("HTTP 403", done.stdout)
        self.assertEqual(done.stdout.count("repair gather: read refs failed"), 3)


FAKE_GH = """\
#!/usr/bin/env python3
import json, os, sys
token = os.environ.get("GH_TOKEN", "")
if sys.argv[1:3] == ["api", "rate_limit"]:
    reset = int(os.environ["FAKE_RESET"])
    print(json.dumps({"resources": {"core": {"remaining": 0, "reset": reset}}}))
    sys.exit(0)
print(json.dumps({"message": "API rate limit exceeded for installation ID "
                             "123249480. token " + token}))
sys.stderr.write("gh: API rate limit exceeded for installation ID 123249480. "
                 "(" + token + ") (HTTP 403)\\n")
sys.exit(1)
"""


class ComparesRideTheSameRetryTest(unittest.TestCase):
    """The third gather: each record branch compared with the default branch."""

    COMPARE = f"repos/{REPO}/compare/main...{RECORD}"

    def _run(self, compare_answers, rate_limit, pulls_body="[]\n"):
        clock = Clock()
        reader = FakeReader({self.COMPARE: compare_answers},
                            rate_limit=rate_limit)
        said = []
        with tempfile.TemporaryDirectory() as td:
            refs = os.path.join(td, "refs.json")
            pulls = os.path.join(td, "pulls.json")
            out = os.path.join(td, "compares.json")
            with open(refs, "w") as fh:
                json.dump([{"ref": f"refs/heads/{RECORD}"},
                           {"ref": "refs/heads/repair/" + "b" * 40}], fh)
            with open(pulls, "w") as fh:
                fh.write(pulls_body)
            rc = red_main_repair.gather_compares(
                REPO, "main", SHA, refs, pulls, out, reader=reader,
                sleep=clock.sleep, now=clock.now, say=said.append)
            with open(out) as fh:
                doc = json.load(fh)
        return rc, doc, reader, clock, said

    def test_a_compare_that_comes_back_on_a_later_try_is_kept(self):
        payload = json.dumps({"status": "ahead", "ahead_by": 1,
                              "behind_by": 0, "files": [{"x": 1}]})
        rc, doc, reader, clock, said = self._run(
            [LIMITED, (0, payload, "")],
            rate_limit=lambda: rate_limit_answer(NOW + 20))
        self.assertEqual(rc, 0)
        self.assertEqual(doc, {RECORD: {"status": "ahead", "ahead_by": 1}})
        self.assertEqual(clock.sleeps, [30])
        self.assertEqual(reader.reads_of(self.COMPARE), 2)
        self.assertTrue([s for s in said
                         if s.startswith(f"repair gather: read {RECORD} "
                                         "failed")])
        # Only the attempt at this sha is compared.
        self.assertEqual({c for c in reader.calls if c != "rate_limit"},
                         {self.COMPARE})

    def test_a_compare_that_never_comes_back_is_null(self):
        rc, doc, reader, clock, _ = self._run(
            [LIMITED], rate_limit=lambda: LIMITED)
        self.assertEqual(rc, 0)
        self.assertEqual(doc, {RECORD: None})
        self.assertEqual(reader.reads_of(self.COMPARE), 3)
        self.assertEqual(clock.sleeps, [120, 120])

    def test_no_record_branch_makes_no_call(self):
        clock = Clock()
        reader = FakeReader({}, rate_limit=lambda: LIMITED)
        with tempfile.TemporaryDirectory() as td:
            refs = os.path.join(td, "refs.json")
            pulls = os.path.join(td, "pulls.json")
            out = os.path.join(td, "compares.json")
            for path in (refs, pulls):
                with open(path, "w") as fh:
                    fh.write("FETCH-FAILED\n")
            rc = red_main_repair.gather_compares(
                REPO, "main", SHA, refs, pulls, out, reader=reader,
                sleep=clock.sleep, now=clock.now, say=lambda _l: None)
            with open(out) as fh:
                doc = json.load(fh)
        self.assertEqual((rc, doc, reader.calls, clock.sleeps), (0, {}, [], []))

    def test_unreadable_pulls_make_no_call_and_no_wait(self):
        # The limit was spent between the two record reads: the refs came
        # back, the pulls never did. The decision is records-unreadable
        # whatever the comparisons hold, so they wait out nothing — the job
        # waits the limit out once, not twice, inside its 45 minutes.
        rc, doc, reader, clock, said = self._run(
            [LIMITED], rate_limit=lambda: rate_limit_answer(NOW + 3600),
            pulls_body="FETCH-FAILED\n")
        self.assertEqual(rc, 0)
        self.assertEqual(doc, {RECORD: None})
        self.assertEqual((reader.calls, clock.sleeps), ([], []))
        self.assertTrue([s for s in said if "records are unreadable" in s],
                        said)

    def test_the_command_takes_the_pulls_file(self):
        # End to end, as the workflow calls it: no `gh` is ever run when the
        # records are unreadable, so the command needs no token and no PATH.
        with tempfile.TemporaryDirectory() as td:
            refs = os.path.join(td, "refs.json")
            pulls = os.path.join(td, "pulls.json")
            out = os.path.join(td, "compares.json")
            with open(refs, "w") as fh:
                json.dump([{"ref": f"refs/heads/{RECORD}"}], fh)
            with open(pulls, "w") as fh:
                fh.write("FETCH-FAILED\n")
            done = subprocess.run(
                [sys.executable, os.path.join(SCRIPTS, "red_main_repair.py"),
                 "gather-compares", "--repo", REPO, "--default-branch",
                 "main", "--head-sha", SHA, "--refs-file", refs,
                 "--pulls-file", pulls, "--out", out],
                capture_output=True, text=True, timeout=60,
                env={**os.environ, "PATH": td})
            with open(out) as fh:
                doc = json.load(fh)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(doc, {RECORD: None})


PIPELINE_TESTS = 294736769
HARNESS = 317082204
IN_FLIGHT_REF = "repair/DRE-7673-e46fd777ef31"
IN_FLIGHT_HEAD = "05bb0a9" + "0" * 33
FAILED_RUN = 39302814695
PR_RUN = 39321679250
RUN_PATH = f"repos/{REPO}/actions/runs/{FAILED_RUN}"
RUNS_AT_HEAD = (f"repos/{REPO}/actions/runs?head_sha={IN_FLIGHT_HEAD}"
                f"&event=pull_request&per_page=100")
JOBS_PATH = f"repos/{REPO}/actions/runs/{PR_RUN}/jobs?filter=latest&per_page=100"

# #1184's body as repair_finish.py and the repair agent's prompt write it.
IN_FLIGHT_BODY = (
    "Forward-fix for the red Integration Harness on main.\n\n"
    f"Failed run: https://github.com/{REPO}/actions/runs/{FAILED_RUN}\n"
    "Failing head commit: e46fd777ef31\n")


def _pr(number, ref, body, state="open", sha=IN_FLIGHT_HEAD, repo=REPO):
    return {"number": number, "state": state, "merged_at": None, "body": body,
            "head": {"ref": ref, "sha": sha, "repo": repo and {"full_name": repo}},
            "base": {"ref": "main", "repo": {"full_name": REPO}}}


IN_FLIGHT_PULLS = [
    _pr(1184, IN_FLIGHT_REF, IN_FLIGHT_BODY),
    # Not open repairs: never read.
    _pr(1183, "repair/DRE-7600-aaaaaaaaaaaa", IN_FLIGHT_BODY, state="closed",
        sha="c" * 40),
    _pr(1185, "agent/DRE-7660-lane-contract", IN_FLIGHT_BODY, sha="d" * 40),
]

RUN_BODY = json.dumps({"id": FAILED_RUN, "workflow_id": HARNESS,
                       "name": "Integration Harness"})
RUNS_BODY = json.dumps({"total_count": 3, "workflow_runs": [
    # Another workflow's run at the head, and an older Pipeline Tests run.
    {"id": PR_RUN + 7, "workflow_id": 1, "created_at": "2026-10-19T21:00:00Z"},
    {"id": PR_RUN, "workflow_id": PIPELINE_TESTS, "head_repository": {"full_name": REPO},
     "created_at": "2026-10-19T20:40:00Z"},
    {"id": PR_RUN - 9, "workflow_id": PIPELINE_TESTS, "head_repository": {"full_name": REPO},
     "created_at": "2026-10-19T20:10:00Z"},
]})
JOBS_BODY = json.dumps({"total_count": 3, "jobs": [
    {"id": 1, "name": "scripts unit tests (part 3)", "status": "completed",
     "conclusion": "success", "steps": []},
    {"id": 2, "name": "scripts unit tests (part 4)", "status": "completed",
     "conclusion": "failure", "steps": []},
    {"id": 3, "name": "scripts unit tests", "status": "queued",
     "conclusion": None, "steps": []},
]})


class GatherInFlightTest(unittest.TestCase):
    """DRE-7726: each open repair pull request's target workflow, and the
    jobs of this workflow's newest run at its head."""

    def _run(self, answers, pulls=IN_FLIGHT_PULLS, rate_limit=None):
        clock = Clock()
        reader = FakeReader(answers,
                            rate_limit=rate_limit or (lambda: LIMITED))
        said = []
        with tempfile.TemporaryDirectory() as td:
            pulls_file = os.path.join(td, "pulls.json")
            out = os.path.join(td, "in-flight.json")
            with open(pulls_file, "w") as fh:
                fh.write(pulls if isinstance(pulls, str) else json.dumps(pulls))
            rc = red_main_repair.gather_in_flight(
                REPO, PIPELINE_TESTS, pulls_file, out, reader=reader,
                sleep=clock.sleep, now=clock.now, say=said.append)
            with open(out) as fh:
                doc = json.load(fh)
        return rc, doc, reader, clock, said

    def test_it_writes_the_target_and_the_jobs_at_the_head(self):
        rc, doc, reader, _, _ = self._run({
            RUN_PATH: [(0, RUN_BODY, "")],
            RUNS_AT_HEAD: [(0, RUNS_BODY, "")],
            JOBS_PATH: [(0, JOBS_BODY, "")],
        })
        self.assertEqual(rc, 0)
        self.assertEqual(doc, {IN_FLIGHT_REF: {
            "number": 1184, "head_sha": IN_FLIGHT_HEAD,
            "target_workflow_id": HARNESS,
            "jobs": [
                {"name": "scripts unit tests (part 3)", "conclusion": "success"},
                {"name": "scripts unit tests (part 4)", "conclusion": "failure"},
                {"name": "scripts unit tests", "conclusion": None},
            ]}})
        # The three reads, each once, and nothing for the closed repair or
        # the agent's pull request.
        self.assertEqual(sorted(reader.calls),
                         sorted([RUN_PATH, RUNS_AT_HEAD, JOBS_PATH]))

    def test_the_document_is_what_decide_reads(self):
        _, doc, _, _, _ = self._run({
            RUN_PATH: [(0, RUN_BODY, "")],
            RUNS_AT_HEAD: [(0, RUNS_BODY, "")],
            JOBS_PATH: [(0, JOBS_BODY, "")],
        })
        d = red_main_repair.decide(
            conclusion="failure", head_branch="main", default_branch="main",
            head_sha="cc78ed494e02ed7f307b2c82fb4e8fea3fa55d51",
            log_text="E   assert 690 >= 705.6\n", refs=[IN_FLIGHT_REF],
            pulls=[{"head_ref": IN_FLIGHT_REF, "state": "open",
                    "merged": False}],
            workflow_id=PIPELINE_TESTS, in_flight=doc)
        self.assertEqual((d["reason"], d["beside_in_flight"]),
                         ("dispatch", "1184"))

    def test_no_run_of_this_workflow_at_the_head_is_no_jobs(self):
        runs = json.dumps({"total_count": 1, "workflow_runs": [
            {"id": PR_RUN + 7, "workflow_id": 1,
             "created_at": "2026-10-19T21:00:00Z"}]})
        rc, doc, reader, _, _ = self._run({
            RUN_PATH: [(0, RUN_BODY, "")],
            RUNS_AT_HEAD: [(0, runs, "")],
        })
        self.assertEqual(rc, 0)
        self.assertEqual(doc[IN_FLIGHT_REF]["jobs"], [])
        self.assertNotIn(JOBS_PATH, reader.calls)

    def test_reads_that_never_come_back_are_null(self):
        for broken in (RUN_PATH, RUNS_AT_HEAD, JOBS_PATH):
            with self.subTest(broken=broken):
                answers = {RUN_PATH: [(0, RUN_BODY, "")],
                           RUNS_AT_HEAD: [(0, RUNS_BODY, "")],
                           JOBS_PATH: [(0, JOBS_BODY, "")]}
                answers[broken] = [LIMITED]
                rc, doc, reader, clock, said = self._run(answers)
                self.assertEqual(rc, 0)
                self.assertEqual(doc, {IN_FLIGHT_REF: None})
                # It rode the wait-and-retry: three tries of the broken read.
                self.assertEqual(reader.reads_of(broken), 3)
                self.assertTrue([s for s in said
                                 if s.startswith("repair gather: read ")])

    def test_unreadable_payloads_are_null(self):
        for answers in (
                {RUN_PATH: [(0, "not json", "")],
                 RUNS_AT_HEAD: [(0, RUNS_BODY, "")]},
                {RUN_PATH: [(0, json.dumps({"workflow_id": "317082204"}), "")],
                 RUNS_AT_HEAD: [(0, RUNS_BODY, "")]},
                {RUN_PATH: [(0, RUN_BODY, "")],
                 RUNS_AT_HEAD: [(0, json.dumps({"message": "x"}), "")]},
                {RUN_PATH: [(0, RUN_BODY, "")],
                 RUNS_AT_HEAD: [(0, RUNS_BODY, "")],
                 JOBS_PATH: [(0, json.dumps({"jobs": "x"}), "")]}):
            with self.subTest(answers=answers):
                _, doc, _, _, _ = self._run(answers)
                self.assertEqual(doc, {IN_FLIGHT_REF: None})

    def test_a_body_with_no_failed_run_line_is_null_and_reads_nothing(self):
        for body in (None, "", "Fixes the harness.\nFailing head commit: x\n",
                     "Failed run: see the card\n"):
            with self.subTest(body=body):
                pulls = [_pr(1184, IN_FLIGHT_REF, body)]
                rc, doc, reader, _, _ = self._run({}, pulls=pulls)
                self.assertEqual(rc, 0)
                self.assertEqual(doc, {IN_FLIGHT_REF: None})
                self.assertEqual(reader.calls, [])

    def test_another_repair_is_not_read(self):
        for repo in ("someone/else", None):
            with self.subTest(repo=repo):
                rc, doc, reader, _, _ = self._run(
                    {}, pulls=[_pr(9, IN_FLIGHT_REF, IN_FLIGHT_BODY, repo=repo)])
                self.assertEqual((rc, doc, reader.calls), (0, {}, []))

    def test_ours_wins_over_another_of_the_same_name(self):
        ours = _pr(1184, IN_FLIGHT_REF, IN_FLIGHT_BODY)
        other = _pr(9, IN_FLIGHT_REF, "", sha="9" * 40, repo="someone/else")
        for pulls in ([ours, other], [other, ours]):
            with self.subTest(first=pulls[0]["number"]):
                _, doc, _, _, _ = self._run({
                    RUN_PATH: [(0, RUN_BODY, "")],
                    RUNS_AT_HEAD: [(0, RUNS_BODY, "")],
                    JOBS_PATH: [(0, JOBS_BODY, "")]}, pulls=pulls)
                self.assertEqual(doc[IN_FLIGHT_REF]["number"], 1184)

    def test_one_that_does_not_say_keeps_the_lock(self):
        ours = _pr(1184, IN_FLIGHT_REF, IN_FLIGHT_BODY)
        unsaid = _pr(9, IN_FLIGHT_REF, IN_FLIGHT_BODY)
        del unsaid["head"]["repo"]
        for pulls in ([unsaid], [ours, unsaid], [unsaid, ours]):
            with self.subTest(pulls=[p["number"] for p in pulls]):
                rc, doc, reader, _, _ = self._run({}, pulls=pulls)
                self.assertEqual((rc, doc), (0, {IN_FLIGHT_REF: None}))
                self.assertEqual(reader.calls, [])

    def _jobs_read(self, runs):
        """What is kept of the repair when its head has `runs`, and the calls."""
        _, doc, reader, _, _ = self._run({
            RUN_PATH: [(0, RUN_BODY, "")],
            RUNS_AT_HEAD: [(0, json.dumps({"workflow_runs": runs}), "")],
            JOBS_PATH: [(0, JOBS_BODY, "")]},
            pulls=[_pr(1184, IN_FLIGHT_REF, IN_FLIGHT_BODY)])
        return doc[IN_FLIGHT_REF], reader

    def test_the_run_read_is_the_newest_in_this_repository(self):
        (ours,) = json.loads(RUNS_BODY)["workflow_runs"][1:2]
        for repository in ({"full_name": "someone/else"}, None):
            other = {**ours, "id": 1, "created_at": "2030-01-01T00:00:00Z",
                     "head_repository": repository}
            for runs in ([ours, other], [other, ours]):
                with self.subTest(repository=repository, first=runs[0]["id"]):
                    kept, reader = self._jobs_read(runs)
                    self.assertEqual(kept["jobs"], self._jobs_read([ours])[0]["jobs"])
                    self.assertEqual(reader.reads_of(JOBS_PATH), 1)
            kept, reader = self._jobs_read([other])
            self.assertEqual((kept["jobs"], reader.reads_of(JOBS_PATH)), ([], 0))

    def test_a_run_that_does_not_say_whose_keeps_the_lock(self):
        (ours,) = json.loads(RUNS_BODY)["workflow_runs"][1:2]
        silent = {k: v for k, v in ours.items() if k != "head_repository"}
        for unsaid in (silent, {**ours, "head_repository": {}},
                       {**ours, "head_repository": {"full_name": ""}},
                       {**ours, "head_repository": "o/r"}):
            for runs in ([unsaid], [ours, unsaid], [unsaid, ours]):
                with self.subTest(runs=runs):
                    self.assertIsNone(self._jobs_read(runs)[0])

    def test_our_run_is_ours_whatever_its_capitals(self):
        (ours,) = json.loads(RUNS_BODY)["workflow_runs"][1:2]
        loud = {**ours, "head_repository": {"full_name": REPO.upper()}}
        self.assertTrue(self._jobs_read([loud])[0]["jobs"])

    def test_unreadable_records_make_no_call(self):
        for payload in ("FETCH-FAILED\n", json.dumps({"message": "x"}),
                        "{not json"):
            with self.subTest(payload=payload):
                rc, doc, reader, clock, said = self._run({}, pulls=payload)
                self.assertEqual((rc, doc, reader.calls, clock.sleeps),
                                 (0, {}, [], []))
                self.assertTrue([s for s in said
                                 if "records are unreadable" in s], said)

    def test_no_open_repair_makes_no_call(self):
        rc, doc, reader, _, _ = self._run({}, pulls=IN_FLIGHT_PULLS[1:])
        self.assertEqual((rc, doc, reader.calls), (0, {}, []))

    def test_the_wait_stays_inside_one_budget(self):
        # Both stages fail on every try; the waits across them add up to no
        # more than one gather's twenty minutes.
        clock = Clock()
        reader = FakeReader({RUN_PATH: [LIMITED], RUNS_AT_HEAD: [LIMITED]},
                            rate_limit=lambda: rate_limit_answer(
                                clock.now() + 3600))
        with tempfile.TemporaryDirectory() as td:
            pulls_file = os.path.join(td, "pulls.json")
            out = os.path.join(td, "in-flight.json")
            with open(pulls_file, "w") as fh:
                json.dump(IN_FLIGHT_PULLS, fh)
            red_main_repair.gather_in_flight(
                REPO, PIPELINE_TESTS, pulls_file, out, reader=reader,
                sleep=clock.sleep, now=clock.now, say=lambda _l: None)
        self.assertLessEqual(sum(clock.sleeps), 20 * 60)

    def test_the_command_takes_the_workflow_id_and_the_pulls_file(self):
        # End to end, as the workflow calls it: with the records unreadable
        # no `gh` is ever run, so the command needs no token and no PATH.
        with tempfile.TemporaryDirectory() as td:
            pulls = os.path.join(td, "pulls.json")
            out = os.path.join(td, "in-flight.json")
            with open(pulls, "w") as fh:
                fh.write("FETCH-FAILED\n")
            done = subprocess.run(
                [sys.executable, os.path.join(SCRIPTS, "red_main_repair.py"),
                 "gather-in-flight", "--repo", REPO, "--workflow-id",
                 str(PIPELINE_TESTS), "--pulls-file", pulls, "--out", out],
                capture_output=True, text=True, timeout=60,
                env={**os.environ, "PATH": td})
            with open(out) as fh:
                doc = json.load(fh)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(doc, {})


class DecideSaysTheRunFailedTest(unittest.TestCase):
    """The decide step's line no longer promises a retry nothing will make."""

    def test_the_unreadable_line_drops_the_next_failure_event_promise(self):
        with tempfile.TemporaryDirectory() as td:
            refs = os.path.join(td, "refs.json")
            pulls = os.path.join(td, "pulls.json")
            for path in (refs, pulls):
                with open(path, "w") as fh:
                    fh.write("FETCH-FAILED\n")
            done = _decide_cli(td, refs, pulls)
        self.assertIn("attempt records unreadable", done.stderr)
        self.assertNotIn("the next failure event retries", done.stderr)
        with open(os.path.join(SCRIPTS, "red_main_repair.py"),
                  encoding="utf-8") as fh:
            self.assertNotIn("the next failure event retries with fresh "
                             "records", fh.read())


def _decide_cli(td, refs, pulls):
    log = os.path.join(td, "log.txt")
    with open(log, "w") as fh:
        fh.write("E   assert 4 == 3\n")
    return subprocess.run(
        [sys.executable, os.path.join(SCRIPTS, "red_main_repair.py"),
         "decide", "--conclusion", "failure", "--head-branch", "main",
         "--default-branch", "main", "--head-sha", SHA, "--log-file", log,
         "--refs-file", refs, "--pulls-file", pulls],
        capture_output=True, text=True)


if __name__ == "__main__":
    unittest.main()
