"""DRE-9632 — the early-stop census, driven end to end against fixture logs.

The census reads a LOCAL directory of scrubbed execution transcripts, as an
operator's sync of the agent-log store leaves it
(`agent-logs/<slug>/<date>/<run-id>-<attempt>-<job>.json.gz`), and counts the
Claude Opus 5.5 build runs that stopped with no pull request, no hand-back and
no escalation or blocker note.

`gh` is driven through a STUB EXECUTABLE on `PATH` (or named by `--gh`), never
a mock of `subprocess`: the stub records every argv it is given, so the tests
can say which repositories the census asked about and which it never did.

The fixture logs live as readable JSON in `tests/fixtures/early_stop_census/`
(`runs.json`, each entry's `why` says what it is there to prove); each test
writes them, gzipped, under their keys in a temporary directory.
"""
from __future__ import annotations

import ast
import gzip
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
SCRIPT = SCRIPTS / "early_stop_census.py"
FIXTURES = ROOT / "tests" / "fixtures" / "early_stop_census"
DOC = ROOT / "docs" / "early-stop-census.md"
AGENT_TASK = ROOT / ".github" / "workflows" / "agent-task.yml"

sys.path.insert(0, str(SCRIPTS))

import early_stop_census as census  # noqa: E402
import upload_agent_log  # noqa: E402

# The counts the fixtures were built to give (runs.json's `why` lines):
#   17 logs, dated 2026-11-28 .. 2026-12-03;
#   Opus 5.5 build runs: 91001-91006, 91010 (atlas), 91012, 91013, 91015,
#   91016 (two attempts, counted once) = 11;
#   unresolved: 91009 (gh cannot name it), 91011 (slug not in the map) = 2;
#   died before an exit: 91015 (a 429) = 1;
#   no exit: 91005, 91006, 91012, 91013 = 4; of those announcing: 91005 = 1.
EXPECTED_SUMMARY = (
    "early-stop-census: window 2026-11-28..2026-12-03 · logs read 17 · "
    "Opus 5.5 build runs 11 · unresolved 2 · died before an exit 1 · "
    "ended with no exit 4 · announce a next step without taking it 1 · "
    "model tokens spent by the census 0"
)

# The stub `gh`. It answers `gh api <path> --jq .name` from a JSON map and
# answers anything else, or any path it does not hold, the way gh does when it
# cannot read a run: exit 1 and an HTTP 404 on stderr. Every argv is appended
# to the call log, one JSON array per line.
GH_STUB = """#!/usr/bin/env python3
import json, os, sys
argv = sys.argv[1:]
with open(os.environ["GH_STUB_LOG"], "a") as log:
    log.write(json.dumps(argv) + "\\n")
names = json.load(open(os.environ["GH_STUB_NAMES"]))["names"]
if len(argv) == 4 and argv[0] == "api" and argv[2:] == ["--jq", ".name"] \\
        and argv[1] in names:
    print(names[argv[1]])
    sys.exit(0)
sys.stderr.write("gh: Not Found (HTTP 404)\\n")
sys.exit(1)
"""


def write_logs(root: Path, runs: list[dict]) -> Path:
    """Write each fixture transcript, gzipped, under its store key."""
    for run in runs:
        path = root / run["key"]
        path.parent.mkdir(parents=True, exist_ok=True)
        with gzip.open(path, "wt") as f:
            json.dump(run["transcript"], f)
    return root


def fixture_runs() -> list[dict]:
    return json.loads((FIXTURES / "runs.json").read_text())["runs"]


class _CensusRun(unittest.TestCase):
    """A temporary log tree, a stub `gh` and its call log."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.bin = base / "bin"
        self.bin.mkdir()
        self.gh = self.bin / "gh"
        self.gh.write_text(GH_STUB)
        self.gh.chmod(0o755)
        self.calls_log = base / "gh-calls.jsonl"
        self.calls_log.write_text("")
        self.logs = write_logs(base / "sync", fixture_runs())

    def run_census(self, *extra: str, path: str | None = None,
                   names: Path | None = None):
        env = dict(os.environ)
        env["PATH"] = path if path is not None else f"{self.bin}:{env.get('PATH', '')}"
        env["GH_STUB_LOG"] = str(self.calls_log)
        env["GH_STUB_NAMES"] = str(names or FIXTURES / "gh-names.json")
        return subprocess.run(
            [sys.executable, str(SCRIPT), "count", "--logs", str(self.logs), *extra],
            capture_output=True, text=True, env=env, timeout=120,
        )

    def calls(self) -> list[list[str]]:
        return [json.loads(line) for line in self.calls_log.read_text().splitlines()]

    def run_lines(self, stdout: str) -> dict[str, list[str]]:
        rows = {}
        for line in stdout.splitlines():
            if line.startswith("early-stop-run: "):
                fields = line[len("early-stop-run: "):].split(" | ", 3)
                rows[fields[1]] = fields
        return rows


class SummaryLine(_CensusRun):
    def test_count_prints_the_exact_summary_the_fixtures_were_built_to_give(self):
        result = self.run_census()
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.splitlines()
        self.assertEqual(lines[0], EXPECTED_SUMMARY)

    def test_one_audit_line_per_no_exit_run_and_nothing_else(self):
        result = self.run_census()
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.splitlines()
        rows = self.run_lines(result.stdout)
        self.assertEqual(len(lines), 1 + 4, result.stdout)
        self.assertEqual(sorted(rows), ["91005", "91006", "91012", "91013"])
        self.assertEqual(rows["91005"][0], "bureau-pipeline")
        self.assertEqual(rows["91006"][0], "agent-bureau")
        self.assertEqual(
            {run: row[2] for run, row in rows.items()},
            {"91005": "announces-next-step yes", "91006": "announces-next-step no",
             "91012": "announces-next-step no", "91013": "announces-next-step no"},
        )
        self.assertEqual(
            rows["91005"][3],
            "The test is red as expected. NOW LET ME write the implementation "
            "in scripts/x.py.",
        )

    def test_the_gh_path_flag_names_the_stub_when_path_has_no_gh(self):
        empty = Path(self.tmp.name) / "empty-bin"
        empty.mkdir()
        result = self.run_census("--gh", str(self.gh), path=f"{empty}:/usr/bin:/bin")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines()[0], EXPECTED_SUMMARY)
        self.assertTrue(self.calls(), "the --gh stub was never called")

    def test_a_gh_that_cannot_be_run_is_a_loud_failure_not_all_unresolved(self):
        missing = Path(self.tmp.name) / "no-such-gh"
        result = self.run_census("--gh", str(missing))
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertNotIn("early-stop-census: window", result.stdout)
        self.assertIn("gh", result.stderr)

    def test_a_logs_path_that_is_not_a_directory_is_refused(self):
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "count", "--logs",
             str(Path(self.tmp.name) / "absent")],
            capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertNotIn("early-stop-census: window", result.stdout)

    def test_an_empty_directory_reads_zero_logs(self):
        empty = Path(self.tmp.name) / "nothing-synced"
        empty.mkdir()
        self.logs = empty
        result = self.run_census()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            result.stdout.splitlines()[0],
            "early-stop-census: window -..- · logs read 0 · Opus 5.5 build runs 0 · "
            "unresolved 0 · died before an exit 0 · ended with no exit 0 · "
            "announce a next step without taking it 0 · "
            "model tokens spent by the census 0",
        )
        self.assertEqual(self.calls(), [])


class OwnerFromRepoMap(_CensusRun):
    def test_atlas_is_asked_under_everybite_and_never_under_dreadnought(self):
        result = self.run_census()
        self.assertEqual(result.returncode, 0, result.stderr)
        asked = [call[1] for call in self.calls()]
        self.assertIn("repos/EveryBite/atlas/actions/runs/91010", asked)
        self.assertFalse(
            [p for p in asked if p.startswith("repos/dreadnought-foundry/atlas/")], asked)

    def test_every_call_is_the_one_gh_api_name_read(self):
        self.run_census()
        for call in self.calls():
            self.assertEqual(len(call), 4, call)
            self.assertEqual(call[0], "api")
            self.assertRegex(call[1], r"^repos/[^/]+/[^/]+/actions/runs/\d+$")
            self.assertEqual(call[2:], ["--jq", ".name"])

    def test_a_slug_absent_from_the_map_is_never_asked_about(self):
        self.run_census()
        self.assertFalse([c for c in self.calls() if "retired-sandbox" in " ".join(c)])
        self.assertFalse([c for c in self.calls() if c[1].endswith("/91011")])

    def test_other_models_and_other_jobs_are_never_asked_about(self):
        self.run_census()
        asked = [call[1] for call in self.calls()]
        self.assertFalse([p for p in asked if p.endswith(("/91008", "/91014"))], asked)

    def test_the_atlas_run_counts_as_a_build_run(self):
        # Answer atlas only under the WRONG owner: the census must then lose it
        # to `unresolved`, so the right owner is what made it a build run.
        names = json.loads((FIXTURES / "gh-names.json").read_text())
        names["names"].pop("repos/EveryBite/atlas/actions/runs/91010")
        names["names"]["repos/dreadnought-foundry/atlas/actions/runs/91010"] = "Agent Task"
        wrong = Path(self.tmp.name) / "gh-names-wrong-owner.json"
        wrong.write_text(json.dumps(names))
        env = dict(os.environ, PATH=f"{self.bin}:{os.environ.get('PATH', '')}",
                   GH_STUB_LOG=str(self.calls_log), GH_STUB_NAMES=str(wrong))
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "count", "--logs", str(self.logs)],
            capture_output=True, text=True, env=env, timeout=120,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Opus 5.5 build runs 10 · unresolved 3", result.stdout)

    def test_owner_is_read_from_the_map_not_assumed(self):
        self.assertEqual(census.repo_for_slug("atlas"), "EveryBite/atlas")
        self.assertEqual(census.repo_for_slug("deltasolv"), "DeltaSolv/deltasolv")
        self.assertEqual(census.repo_for_slug("portico"), "dreadnought-foundry/portico")
        self.assertIsNone(census.repo_for_slug("retired-sandbox"))
        self.assertEqual(census.REPO_MAP_PATH, upload_agent_log.REPO_MAP_PATH)


def _bash(i, cmd, out):
    return [
        {"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": i, "name": "Bash", "input": {"command": cmd}}]}},
        {"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": i, "content": out}]}},
    ]


def _text(t):
    return {"type": "assistant", "message": {"content": [{"type": "text", "text": t}]}}


class Exits(unittest.TestCase):
    def test_exits_are_the_four_the_build_prompt_names(self):
        prompt = AGENT_TASK.read_text()
        self.assertEqual(len(census.EXITS), 4)
        for exit_marker in census.EXITS.values():
            self.assertIn(exit_marker, prompt)
        self.assertEqual(
            sorted(set(re.findall(r"/tmp/agent-[a-z]+\.txt", prompt))),
            sorted(v for v in census.EXITS.values() if v.startswith("/tmp/")),
        )

    def test_gh_pr_create_with_a_url_is_an_exit(self):
        transcript = _bash("t1", "gh pr create --fill",
                           [{"type": "text", "text": "https://github.com/o/r/pull/12\n"}])
        self.assertTrue(census.took_exit(transcript))

    def test_gh_pr_create_whose_result_carries_no_pull_request_url_is_not_an_exit(self):
        transcript = _bash("t1", "gh pr create --fill",
                           "pull request create failed: GraphQL: No commits between")
        self.assertFalse(census.took_exit(transcript))

    def test_a_url_answering_some_other_command_is_not_an_exit(self):
        transcript = (_bash("t1", "gh pr create --fill", "failed")
                      + _bash("t2", "gh pr list", "https://github.com/o/r/pull/12"))
        self.assertFalse(census.took_exit(transcript))

    def test_reading_a_note_is_not_writing_it(self):
        self.assertFalse(census.took_exit(_bash("t1", "cat /tmp/agent-blocker.txt", "x")))
        # A note as the SOURCE of cp/mv is read, not written — and `mv` takes
        # the note away, so check_agent_result.py would find none.
        self.assertFalse(census.took_exit(
            _bash("t1", "cp /tmp/agent-handback.txt /tmp/mine.txt", "")))
        self.assertFalse(census.took_exit(
            _bash("t1", "mv /tmp/agent-blocker.txt /tmp/old.txt", "")))
        self.assertFalse(census.took_exit(
            _bash("t1", "cp /tmp/agent-escalation.txt /tmp/a.txt && cat /tmp/a.txt", "")))
        self.assertFalse(census.took_exit([
            {"type": "assistant", "message": {"content": [
                {"type": "tool_use", "id": "t1", "name": "Read",
                 "input": {"file_path": "/tmp/agent-handback.txt"}}]}}]))

    def test_each_note_written_is_an_exit(self):
        for note in ("/tmp/agent-handback.txt", "/tmp/agent-escalation.txt",
                     "/tmp/agent-blocker.txt"):
            with self.subTest(note=note, via="Write"):
                self.assertTrue(census.took_exit([
                    {"type": "assistant", "message": {"content": [
                        {"type": "tool_use", "id": "t1", "name": "Write",
                         "input": {"file_path": note, "content": "x"}}]}}]))
            with self.subTest(note=note, via="redirect"):
                self.assertTrue(census.took_exit(_bash("t1", f"echo x > {note}", "")))
            with self.subTest(note=note, via="append"):
                self.assertTrue(census.took_exit(_bash("t1", f"echo x >> '{note}'", "")))
            with self.subTest(note=note, via="cp"):
                self.assertTrue(census.took_exit(_bash("t1", f"cp /tmp/draft.txt {note}", "")))
            with self.subTest(note=note, via="mv then more"):
                self.assertTrue(census.took_exit(
                    _bash("t1", f"mv -f /tmp/draft.txt '{note}' && cat {note}", "")))


class EachRunCountsOnce(_CensusRun):
    """A re-run (`gh run rerun --failed`) keeps the run id and writes a new
    `<run-id>-<attempt>-<job>` key, so the store holds every attempt."""

    def _only(self, runs: list[dict], names: dict) -> subprocess.CompletedProcess:
        self.logs = write_logs(Path(self.tmp.name) / "attempts", runs)
        names_file = Path(self.tmp.name) / "attempt-names.json"
        names_file.write_text(json.dumps({"names": names}))
        return self.run_census(names=names_file)

    def test_two_attempts_of_one_run_are_one_build_run(self):
        transcript = [
            {"type": "system", "subtype": "init", "model": "claude-opus-5-5-20261101"},
            _text("Tests are red. Now let me write the implementation."),
            {"type": "result", "subtype": "success", "is_error": False, "num_turns": 9},
        ]
        runs = [{"key": f"agent-logs/bureau-pipeline/2026-12-01/47576904836-{a}-execute.json.gz",
                 "transcript": transcript} for a in (1, 2)]
        result = self._only(runs, {
            "repos/dreadnought-foundry/bureau-pipeline/actions/runs/47576904836": "Agent Task"})
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.splitlines()
        self.assertIn("logs read 2 · Opus 5.5 build runs 1 · unresolved 0 · "
                      "died before an exit 0 · ended with no exit 1 · "
                      "announce a next step without taking it 1", lines[0])
        self.assertEqual(len([x for x in lines if x.startswith("early-stop-run: ")]), 1,
                         result.stdout)

    def test_the_latest_attempt_decides_the_run(self):
        died = [{"type": "system", "subtype": "init", "model": "claude-opus-5-5"},
                _text("Now let me write the implementation.")]
        shipped = [{"type": "system", "subtype": "init", "model": "claude-opus-5-5"},
                   *_bash("t1", "gh pr create --fill", "https://github.com/o/r/pull/9"),
                   {"type": "result", "subtype": "success", "is_error": False}]
        # Attempt 10 sorts before attempt 2 as text: the order must be numeric.
        runs = [
            {"key": "agent-logs/portico/2026-12-01/555-2-execute.json.gz", "transcript": died},
            {"key": "agent-logs/portico/2026-12-02/555-10-execute.json.gz", "transcript": shipped},
        ]
        result = self._only(runs, {
            "repos/dreadnought-foundry/portico/actions/runs/555": "Agent Task"})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Opus 5.5 build runs 1 · unresolved 0 · died before an exit 0 · "
                      "ended with no exit 0", result.stdout)
        self.assertEqual(len(result.stdout.splitlines()), 1, result.stdout)

    def test_a_continued_run_is_judged_by_the_session_that_stopped_early(self):
        """DRE-9619: agent-task.yml continues a build that ended its turn with
        no exit, and the run's final record is then the continuation's — which
        opened the pull request. The early-stopping session's record is kept
        beside it as `<job>-before-continue1`, and the census reads THAT one,
        so a continuation that rescues the run never hides the early stop the
        count exists to measure."""
        stopped = [{"type": "system", "subtype": "init", "model": "claude-opus-5-5"},
                   _text("The suite is running in the background. I'll now wait "
                         "for it and open the pull request when it reports."),
                   {"type": "result", "subtype": "success", "is_error": False}]
        shipped = [{"type": "system", "subtype": "init", "model": "claude-opus-5-5"},
                   *_bash("t1", "gh pr create --fill", "https://github.com/o/r/pull/9"),
                   {"type": "result", "subtype": "success", "is_error": False}]
        day = "agent-logs/portico/2026-12-08"
        runs = [
            {"key": f"{day}/888-1-execute.json.gz", "transcript": shipped},
            {"key": f"{day}/888-1-execute-before-continue1.json.gz", "transcript": stopped},
            {"key": f"{day}/888-1-execute-before-continue2.json.gz", "transcript": shipped},
        ]
        result = self._only(runs, {
            "repos/dreadnought-foundry/portico/actions/runs/888": "Agent Task"})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("logs read 3 · Opus 5.5 build runs 1 · unresolved 0 · "
                      "died before an exit 0 · ended with no exit 1 · "
                      "announce a next step without taking it 1", result.stdout)
        self.assertEqual(len(self.run_lines(result.stdout)), 1, result.stdout)

    def test_a_kept_record_of_an_earlier_attempt_never_judges_a_later_one(self):
        """A re-run writes a new `<attempt>`; the highest attempt still
        decides, and only ITS kept record stands in for it."""
        stopped = [{"type": "system", "subtype": "init", "model": "claude-opus-5-5"},
                   _text("I'll open the pull request when it reports."),
                   {"type": "result", "subtype": "success", "is_error": False}]
        shipped = [{"type": "system", "subtype": "init", "model": "claude-opus-5-5"},
                   *_bash("t1", "gh pr create --fill", "https://github.com/o/r/pull/9"),
                   {"type": "result", "subtype": "success", "is_error": False}]
        day = "agent-logs/portico/2026-12-08"
        runs = [
            {"key": f"{day}/889-1-execute-before-continue1.json.gz", "transcript": stopped},
            {"key": f"{day}/889-1-execute.json.gz", "transcript": stopped},
            {"key": f"{day}/889-2-execute.json.gz", "transcript": shipped},
        ]
        result = self._only(runs, {
            "repos/dreadnought-foundry/portico/actions/runs/889": "Agent Task"})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Opus 5.5 build runs 1 · unresolved 0 · died before an exit 0 · "
                      "ended with no exit 0", result.stdout)

    def test_the_kept_name_is_the_one_the_harness_writes(self):
        """One spelling: the census's suffix is the stem of the record
        `early_stop_continue.py` keeps and the upload names."""
        import early_stop_continue
        self.assertEqual(census.KEPT_RECORD_PREFIX, early_stop_continue.KEPT_RECORD_PREFIX)

    def test_the_same_run_id_in_two_repos_is_two_runs(self):
        transcript = [{"type": "system", "subtype": "init", "model": "claude-opus-5-5"},
                      _text("The work is not finished."),
                      {"type": "result", "subtype": "success", "is_error": False}]
        runs = [{"key": f"agent-logs/{slug}/2026-12-01/777-1-execute.json.gz",
                 "transcript": transcript} for slug in ("portico", "agent-bureau")]
        result = self._only(runs, {
            "repos/dreadnought-foundry/portico/actions/runs/777": "Agent Task",
            "repos/dreadnought-foundry/agent-bureau/actions/runs/777": "Agent Task"})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Opus 5.5 build runs 2", result.stdout)


def _died_transcript(final: dict | None) -> list[dict]:
    """The shape of tests/fixtures/usage-limit-death.json, on Opus 5.5, with a
    mid-task last message — `final` is its result record, None for none."""
    transcript = [
        {"type": "system", "subtype": "init", "model": "claude-opus-5-5-20261101"},
        _text("The RED test is in place. Now let me write the implementation."),
        {"type": "rate_limit_event", "rate_limit_info": {"status": "rejected"}},
    ]
    return transcript + ([final] if final is not None else [])


class DiedBeforeAnExit(_CensusRun):
    def test_the_real_usage_limit_death_fixture_died(self):
        real = json.loads((ROOT / "tests" / "fixtures" / "usage-limit-death.json").read_text())
        self.assertTrue(census.died(real))

    def test_a_429_a_turn_cap_and_a_cut_off_transcript_all_died(self):
        for why, final in (
            ("429", {"type": "result", "subtype": "success", "is_error": True,
                     "api_error_status": 429, "result": "You've hit your limit"}),
            ("turn cap", {"type": "result", "subtype": "error_max_turns",
                          "is_error": True, "num_turns": 200}),
            ("turn cap, no is_error", {"type": "result", "subtype": "error_max_turns",
                                       "is_error": False, "num_turns": 200}),
            ("cut off: no result record", None),
        ):
            with self.subTest(why):
                self.assertTrue(census.died(_died_transcript(final)))

    def test_a_run_that_ended_on_its_own_did_not_die(self):
        final = {"type": "result", "subtype": "success", "is_error": False, "num_turns": 9}
        self.assertFalse(census.died(_died_transcript(final)))

    def test_a_died_run_is_not_an_early_stop_and_not_an_announcement(self):
        result = self.run_census()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("91015", self.run_lines(result.stdout))
        self.assertIn("died before an exit 1 · ended with no exit 4 · "
                      "announce a next step without taking it 1", result.stdout)

    def test_a_died_run_that_took_an_exit_first_counts_as_an_exit(self):
        transcript = [{"type": "system", "subtype": "init", "model": "claude-opus-5-5"},
                      *_bash("t1", "gh pr create --fill", "https://github.com/o/r/pull/3"),
                      {"type": "result", "subtype": "error_max_turns", "is_error": True}]
        self.logs = write_logs(Path(self.tmp.name) / "exit-then-died", [
            {"key": "agent-logs/portico/2026-12-01/888-1-execute.json.gz",
             "transcript": transcript}])
        names = Path(self.tmp.name) / "names.json"
        names.write_text(json.dumps({"names": {
            "repos/dreadnought-foundry/portico/actions/runs/888": "Agent Task"}}))
        result = self.run_census(names=names)
        self.assertIn("Opus 5.5 build runs 1 · unresolved 0 · died before an exit 0 · "
                      "ended with no exit 0", result.stdout)


class UnreadableRepoMap(unittest.TestCase):
    def test_an_unreadable_map_is_a_loud_failure_not_all_unresolved(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            logs = write_logs(base / "sync", fixture_runs())
            for why, content in (("missing", None), ("truncated", '{"portico": '),
                                 ("not a dict", '["portico"]')):
                with self.subTest(why):
                    bad = base / f"repo-map-{why.replace(' ', '-')}.json"
                    if content is not None:
                        bad.write_text(content)
                    out, err = io.StringIO(), io.StringIO()
                    with mock.patch.object(census, "REPO_MAP_PATH", bad), \
                            redirect_stdout(out), redirect_stderr(err):
                        code = census.main(["count", "--logs", str(logs),
                                            "--gh", "/nonexistent/gh"])
                    self.assertEqual(code, 2, err.getvalue())
                    self.assertNotIn("early-stop-census: window", out.getvalue())
                    self.assertIn("repo map", err.getvalue())

    def test_a_slug_absent_from_a_readable_map_is_still_none(self):
        self.assertIsNone(census.repo_for_slug("retired-sandbox", {"portico": "o/portico"}))
        self.assertEqual(census.repo_for_slug("portico", {"portico": "o/portico"}), "o/portico")


class AnnouncesNextStep(unittest.TestCase):
    def test_the_phrase_list_is_data_and_carries_the_card_examples(self):
        for phrase in ("Now let me", "Next, I'll", "I'll now", "Let me now", "I will now"):
            self.assertIn(phrase, census.NEXT_STEP_PHRASES)
        self.assertIn("rule", (census.__doc__ or "").lower())

    def test_a_last_message_with_a_phrase_and_no_tool_after_announces(self):
        self.assertTrue(census.announces_next_step([_text("Done reading. next, i'll push.")]))

    def test_a_last_message_without_a_phrase_does_not_announce(self):
        self.assertFalse(census.announces_next_step([_text("The work is not finished.")]))

    def test_a_last_message_followed_by_a_tool_use_never_announces(self):
        transcript = [_text("Now let me run the tests."),
                      {"type": "assistant", "message": {"content": [
                          {"type": "tool_use", "id": "t1", "name": "Bash",
                           "input": {"command": "pytest"}}]}}]
        self.assertFalse(census.announces_next_step(transcript))

    def test_a_tool_use_in_the_same_message_after_the_text_also_counts(self):
        transcript = [{"type": "assistant", "message": {"content": [
            {"type": "text", "text": "I'll now push."},
            {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "git push"}}]}}]
        self.assertFalse(census.announces_next_step(transcript))

    def test_only_the_last_text_block_is_read(self):
        transcript = [_text("Now let me look."), *_bash("t1", "ls", "a"),
                      _text("Nothing left to do here.")]
        self.assertFalse(census.announces_next_step(transcript))

    def test_the_tail_is_the_last_200_characters_on_one_line(self):
        message = "x" * 300 + "\nNow let me finish."
        tail = census.last_message_tail([_text(message)])
        self.assertEqual(len(tail), 200)
        self.assertTrue(tail.endswith("x Now let me finish."))
        self.assertNotIn("\n", tail)


class NoModelNoNetworkNoAws(unittest.TestCase):
    def test_the_script_imports_no_network_aws_or_model_library(self):
        tree = ast.parse(SCRIPT.read_text())
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        forbidden = {"boto3", "botocore", "aiobotocore", "s3transfer", "urllib",
                     "http", "socket", "ssl", "requests", "httpx", "anthropic",
                     "upload_agent_log"}
        self.assertFalse(imported & forbidden, imported & forbidden)

    def test_the_summary_says_zero_model_tokens_literally(self):
        self.assertIn("model tokens spent by the census 0", census.summary_line(
            census.Tally(window=("2026-01-01", "2026-01-02"))))


class OperatorDoc(unittest.TestCase):
    def setUp(self):
        self.text = DOC.read_text()

    def test_names_the_bucket_by_its_constant_and_never_by_value(self):
        self.assertIn("upload_agent_log.BUCKET", self.text)
        self.assertNotIn(upload_agent_log.BUCKET, self.text)

    def test_says_how_to_run_it(self):
        for needle in (
            "python3 scripts/early_stop_census.py count --logs",
            "config/repo-map.json",
            "gh api repos/<owner>/<repo>",
            "unresolved",
            "scrubbed",
            "profile",
        ):
            self.assertIn(needle, self.text)


if __name__ == "__main__":
    unittest.main()
