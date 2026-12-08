"""DRE-9619 — a build that ends its turn with no exit is continued, at most twice.

THE COUNT. The census of DRE-9617 (run by DRE-9633, posted 2026-12-06) read
2,832 Claude Opus 5.5 build runs and found 414 that ended with no exit — about
one in seven, over the CEO's line of one in twenty. About 285 of the 414 last
messages say the run is waiting on a background test run and will open the
pull request when it reports: in a headless run nothing ever reports.

THE RULE. `scripts/early_stop_continue.py decide` runs after an agent attempt
in agent-task.yml's `execute` job and says the attempt STOPPED EARLY only when
all five hold:

  1. the attempt's step outcome is `success`;
  2. `early_stop_census.died(transcript)` is false;
  3. `early_stop_census.took_exit(transcript)` is false;
  4. none of the three note files is on disk;
  5. the card has no pull request — and an unreadable answer is not "none".

`died` and `took_exit` are the census's own, imported, so the harness and the
count use one rule. The decision after the second continuation (`--final`)
never says `continue`: it says `exhausted=true` when that continuation also
stopped early, and the result gate fails the run on it.

Every test here would go red with the script missing or with any one rule
dropped: each fixture breaks exactly one rule of an attempt that otherwise
stopped early.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
SCRIPT = SCRIPTS / "early_stop_continue.py"
WORKFLOW = ROOT / ".github" / "workflows" / "agent-task.yml"

sys.path.insert(0, str(SCRIPTS))

import check_agent_result  # noqa: E402
import early_stop_census  # noqa: E402
import early_stop_continue as esc  # noqa: E402

CARD = "DRE-9619"
PR_LINE = "OPEN\thttps://github.com/dreadnought-foundry/bureau-pipeline/pull/1700"


# --------------------------------------------------------------------------- #
# Transcripts                                                                  #
# --------------------------------------------------------------------------- #

def _init() -> dict:
    return {"type": "system", "subtype": "init", "model": "claude-opus-5-5"}


def _say(text: str) -> dict:
    return {"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}}


def _tool(tool_id: str, name: str, args: dict) -> dict:
    return {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": tool_id, "name": name, "input": args}]}}


def _answer(tool_id: str, text: str) -> dict:
    return {"type": "user", "message": {"content": [
        {"type": "tool_result", "tool_use_id": tool_id, "content": text}]}}


def _result(**extra) -> dict:
    return {"type": "result", "subtype": "success", "is_error": False, **extra}


#: The shape most of the 414 took: the run committed, started a test run and
#: ended its turn to wait for it.
STOPPED_EARLY = [
    _init(),
    _tool("t1", "Bash", {"command": "git commit -m 'test: red'"}),
    _answer("t1", "[agent/DRE-9619-x 1a2b3c] test: red"),
    _say("The suite is running; I will open the pull request when it reports."),
    _result(),
]

#: Rule 2, three ways the census calls a death.
NO_RESULT_RECORD = STOPPED_EARLY[:-1]
IS_ERROR = STOPPED_EARLY[:-1] + [_result(is_error=True)]
TURN_CAP = STOPPED_EARLY[:-1] + [_result(subtype="error_max_turns")]

#: Rule 3, each of the four exits.
OPENED_PR = [
    _init(),
    _tool("t1", "Bash", {"command": "gh pr create --title x --body y"}),
    _answer("t1", "https://github.com/dreadnought-foundry/bureau-pipeline/pull/1700"),
    _say("Opened."),
    _result(),
]


def _wrote(note: str) -> list:
    return [_init(), _tool("t1", "Write", {"file_path": note, "content": "x"}),
            _answer("t1", "ok"), _say("Wrote the note."), _result()]


# The note paths come from the census's own table, so no test here names a
# fixed note path (tests/test_agent_notes_dir.py) — these transcripts only
# describe a write; nothing is written to /tmp.
EXITS = {
    "pull-request": OPENED_PR,
    **{name: _wrote(path) for name, path in early_stop_census.EXITS.items()
       if name != "pull-request"},
}


class OneRuleWithTheCensus(unittest.TestCase):
    def test_the_rule_is_imported_from_the_census_not_rewritten(self):
        self.assertIs(esc.died, early_stop_census.died)
        self.assertIs(esc.took_exit, early_stop_census.took_exit)

    def test_the_note_files_are_the_census_note_files(self):
        self.assertEqual(tuple(esc.NOTE_FILES), early_stop_census.NOTE_FILES)

    def test_the_limit_is_two_and_the_gate_names_it(self):
        self.assertEqual(esc.CONTINUATIONS, 2)
        self.assertIn("2 continuations", check_agent_result.EARLY_STOP_EXHAUSTED)

    def test_the_fixtures_are_what_they_claim(self):
        """So a test below cannot pass because a fixture is broken."""
        self.assertFalse(early_stop_census.died(STOPPED_EARLY))
        self.assertFalse(early_stop_census.took_exit(STOPPED_EARLY))
        for name, transcript in (("none", NO_RESULT_RECORD), ("is_error", IS_ERROR),
                                 ("turn cap", TURN_CAP)):
            with self.subTest(death=name):
                self.assertTrue(early_stop_census.died(transcript))
        for name, transcript in EXITS.items():
            with self.subTest(exit=name):
                self.assertFalse(early_stop_census.died(transcript))
                self.assertTrue(early_stop_census.took_exit(transcript))


# --------------------------------------------------------------------------- #
# The five rules, one at a time                                                #
# --------------------------------------------------------------------------- #

def _stopped(outcome="success", transcript=STOPPED_EARLY, notes=(), pr=""):
    early, _why = esc.stopped_early(
        outcome=outcome, transcript=transcript, notes_on_disk=list(notes), pr=pr)
    return early


class TheFiveRules(unittest.TestCase):
    def test_an_attempt_that_meets_all_five_stopped_early(self):
        self.assertTrue(_stopped())

    def test_rule_1_an_outcome_other_than_success_is_never_continued(self):
        for outcome in ("failure", "cancelled", "skipped", ""):
            with self.subTest(outcome=outcome):
                self.assertFalse(_stopped(outcome=outcome))

    def test_rule_2_a_death_is_never_continued(self):
        for name, transcript in (("no result record", NO_RESULT_RECORD),
                                 ("is_error", IS_ERROR), ("turn cap", TURN_CAP),
                                 ("no transcript", None)):
            with self.subTest(death=name):
                self.assertFalse(_stopped(transcript=transcript))

    def test_rule_3_any_one_of_the_four_exits_is_not_continued(self):
        for name, transcript in EXITS.items():
            with self.subTest(exit=name):
                self.assertFalse(_stopped(transcript=transcript))

    def test_rule_4_a_note_file_on_disk_is_not_continued(self):
        for note in early_stop_census.NOTE_FILES:
            with self.subTest(note=note):
                self.assertFalse(_stopped(notes=[note]))

    def test_rule_5_a_card_with_a_pull_request_is_not_continued(self):
        self.assertFalse(_stopped(pr=PR_LINE))

    def test_rule_5_an_unreadable_pull_request_read_is_not_continued(self):
        self.assertFalse(_stopped(pr=esc.PR_UNREADABLE))

    def test_every_answer_carries_a_reason(self):
        for kwargs in ({}, {"outcome": "failure"}, {"pr": PR_LINE}):
            with self.subTest(**{k: str(v) for k, v in kwargs.items()}):
                _early, why = esc.stopped_early(
                    outcome=kwargs.get("outcome", "success"), transcript=STOPPED_EARLY,
                    notes_on_disk=[], pr=kwargs.get("pr", ""))
                self.assertTrue(why.strip())


# --------------------------------------------------------------------------- #
# The CLI, as the workflow runs it                                             #
# --------------------------------------------------------------------------- #

class _Cli(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.dir = Path(self._td.name)
        self.output = self.dir / "github_output"
        self.output.touch()
        self.notes = [str(self.dir / Path(n).name) for n in early_stop_census.NOTE_FILES]

    def tearDown(self):
        self._td.cleanup()

    def record(self, name: str, transcript) -> str:
        path = self.dir / name
        path.write_text(json.dumps(transcript), encoding="utf-8")
        return str(path)

    def decide(self, attempts, *, pr="", keep_as="", final=False, notes=None):
        args = [sys.executable, str(SCRIPT), "decide"]
        for outcome, path in attempts:
            args += ["--attempt", f"{outcome}={path}"]
        args += ["--pr", pr, "--github-output", str(self.output)]
        for note in self.notes if notes is None else notes:
            args += ["--note-file", note]
        if keep_as:
            args += ["--keep-as", keep_as]
        if final:
            args.append("--final")
        proc = subprocess.run(args, capture_output=True, text=True, cwd=str(ROOT))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        out = {}
        for line in self.output.read_text().splitlines():
            key, _, value = line.partition("=")
            out[key] = value
        self.output.write_text("")
        return out, proc.stdout


class TheDecisionAsTheWorkflowRunsIt(_Cli):
    def test_an_early_stop_is_continued(self):
        out, stdout = self.decide([("success", self.record("r.json", STOPPED_EARLY))],
                                  keep_as=str(self.dir / "kept.json"))
        self.assertEqual(out["continue"], "true")
        self.assertEqual(out["exhausted"], "false")
        self.assertIn("early stop", stdout)

    def test_each_rule_says_no_through_the_cli(self):
        cases = {
            "outcome": (("failure", STOPPED_EARLY), "", []),
            "death": (("success", TURN_CAP), "", []),
            "exit": (("success", OPENED_PR), "", []),
            "pull request": (("success", STOPPED_EARLY), PR_LINE, []),
            "unreadable": (("success", STOPPED_EARLY), "unreadable", []),
            "note": (("success", STOPPED_EARLY), "", [1]),
        }
        for name, ((outcome, transcript), pr, written) in cases.items():
            with self.subTest(case=name):
                for i in written:
                    Path(self.notes[i]).write_text("blocker-class: question\n")
                out, _ = self.decide([(outcome, self.record("r.json", transcript))],
                                     pr=pr, keep_as=str(self.dir / "kept.json"))
                for note in self.notes:
                    Path(note).unlink(missing_ok=True)
                self.assertEqual(out["continue"], "false")
                self.assertEqual(out["exhausted"], "false")

    def test_the_note_files_default_to_the_paths_the_gate_reads(self):
        """With no `--note-file` the CLI looks where the `Gate on agent result`
        step looks — the census's three paths."""
        self.assertEqual(esc.build_parser().parse_args(["decide"]).note_file, None)
        self.assertEqual(esc.note_files(None), list(early_stop_census.NOTE_FILES))

    def test_a_missing_record_is_not_continued(self):
        out, _ = self.decide([("success", str(self.dir / "absent.json"))],
                             keep_as=str(self.dir / "kept.json"))
        self.assertEqual(out["continue"], "false")

    def test_a_broken_invocation_never_fails_the_build(self):
        proc = subprocess.run(
            [sys.executable, str(SCRIPT), "decide", "--attempt", "success=/nonexistent",
             "--note-file", "/nonexistent-note", "--github-output", str(self.output),
             "--keep-as", "/proc/no/such/dir/kept.json"],
            capture_output=True, text=True, cwd=str(ROOT))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("continue=false", self.output.read_text())


class TheLimit(_Cli):
    def test_the_final_decision_never_says_continue(self):
        for outcome, transcript in (("success", STOPPED_EARLY), ("success", OPENED_PR),
                                    ("failure", STOPPED_EARLY), ("success", TURN_CAP)):
            with self.subTest(outcome=outcome, transcript=len(transcript)):
                out, _ = self.decide([(outcome, self.record("r.json", transcript))],
                                     final=True)
                self.assertEqual(out["continue"], "false")

    def test_exhausted_only_when_the_last_continuation_also_stopped_early(self):
        out, stdout = self.decide([("success", self.record("r.json", STOPPED_EARLY))],
                                  final=True)
        self.assertEqual(out["exhausted"], "true")
        self.assertIn(str(esc.CONTINUATIONS), stdout)
        for name, (outcome, transcript, pr) in {
            "delivered": ("success", OPENED_PR, ""),
            "pull request": ("success", STOPPED_EARLY, PR_LINE),
            "failed": ("failure", STOPPED_EARLY, ""),
            "died": ("success", IS_ERROR, ""),
            "skipped": ("skipped", STOPPED_EARLY, ""),
        }.items():
            with self.subTest(case=name):
                out, _ = self.decide([(outcome, self.record("r.json", transcript))],
                                     pr=pr, final=True)
                self.assertEqual(out["exhausted"], "false")


class OneRecordPath(_Cli):
    """The vendor action writes every attempt's record to ONE path, so a
    continuation that writes none must never be judged on the earlier one."""

    def test_a_continue_moves_the_record_to_keep_as(self):
        record = self.record("claude-execution-output.json", STOPPED_EARLY)
        kept = self.dir / "kept.json"
        out, _ = self.decide([("success", record)], keep_as=str(kept))
        self.assertEqual(out["continue"], "true")
        self.assertFalse(Path(record).exists())
        self.assertEqual(json.loads(kept.read_text()), STOPPED_EARLY)

    def test_any_other_decision_leaves_the_record_in_place(self):
        for name, (outcome, transcript, pr, final) in {
            "exit": ("success", OPENED_PR, "", False),
            "pull request": ("success", STOPPED_EARLY, PR_LINE, False),
            "failure": ("failure", STOPPED_EARLY, "", False),
            "final": ("success", STOPPED_EARLY, "", True),
        }.items():
            with self.subTest(case=name):
                record = self.record("claude-execution-output.json", transcript)
                kept = self.dir / "kept.json"
                out, _ = self.decide([(outcome, record)], pr=pr,
                                     keep_as=str(kept), final=final)
                self.assertEqual(out["continue"], "false")
                self.assertTrue(Path(record).exists())
                self.assertFalse(kept.exists())

    def test_a_record_that_cannot_be_moved_is_not_continued(self):
        """A continuation started with the old record still in place could be
        judged on it — so no move, no continuation."""
        record = self.record("claude-execution-output.json", STOPPED_EARLY)
        out, _ = self.decide([("success", record)],
                             keep_as=str(self.dir / "no" / "such" / "dir" / "kept.json"))
        self.assertEqual(out["continue"], "false")
        self.assertTrue(Path(record).exists())


class TheFirstDecisionReadsTheLastAttemptThatRan(_Cli):
    def test_a_rate_limit_retry_that_ran_is_the_attempt_read(self):
        refused = self.record("a1.json", NO_RESULT_RECORD)
        retried = self.record("a2.json", STOPPED_EARLY)
        kept = self.dir / "kept.json"
        out, _ = self.decide([("failure", refused), ("success", retried), ("skipped", "")],
                             keep_as=str(kept))
        self.assertEqual(out["continue"], "true")
        self.assertFalse(Path(retried).exists(), "the retry's record is the one moved")
        self.assertTrue(Path(refused).exists())

    def test_an_earlier_attempt_never_stands_in_for_the_last(self):
        """Attempt 1 stopped early on its own record, then a retry ran and
        failed: the decision reads the retry, whose outcome is not success."""
        first = self.record("a1.json", STOPPED_EARLY)
        out, _ = self.decide([("success", first), ("failure", ""), ("skipped", "")],
                             keep_as=str(self.dir / "kept.json"))
        self.assertEqual(out["continue"], "false")

    def test_it_uses_the_resolver_the_result_step_uses(self):
        import claude_rate_limit_retry
        self.assertIs(esc.resolve_attempts, claude_rate_limit_retry.resolve_attempts)


# --------------------------------------------------------------------------- #
# The decision steps, executed as the runner would                             #
# --------------------------------------------------------------------------- #

def _steps() -> list[dict]:
    return yaml.safe_load(WORKFLOW.read_text())["jobs"]["execute"]["steps"]


def _step(step_id: str) -> dict:
    found = [s for s in _steps() if s.get("id") == step_id]
    assert len(found) == 1, f"agent-task.yml has {len(found)} steps with id {step_id!r}"
    return found[0]


class TheDecisionStepsAsWired(unittest.TestCase):
    """Each `run:` block executed through bash, with a stub `gh` on PATH that
    answers the pull request read, so the shell that resolves the branch and
    the pull request is proved, not just read."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.dir = Path(self._td.name)
        self.bin = self.dir / "bin"
        self.bin.mkdir()

    def tearDown(self):
        self._td.cleanup()

    def _gh(self, body: str, code: int = 0) -> None:
        gh = self.bin / "gh"
        gh.write_text(f"#!/bin/sh\ncat <<'EOF'\n{body}\nEOF\nexit {code}\n")
        gh.chmod(0o755)

    def _run(self, step_id: str, env: dict) -> dict:
        output = self.dir / "github_output"
        output.write_text("")
        script = _step(step_id)["run"].replace(".bureau-pipeline/scripts/", "scripts/")
        full = dict(os.environ)
        full.update({"PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
                     "GITHUB_OUTPUT": str(output), "RUNNER_TEMP": str(self.dir),
                     "CARD": "DRE-0000099", "RESUME_BRANCH": "", "RESUME_SHA": "",
                     "RESUME_SNAPSHOT": str(self.dir / "none.json")})
        for key, value in (_step(step_id).get("env") or {}).items():
            if key not in full and "${{" in str(value):
                full[key] = ""
        full.update(env)
        proc = subprocess.run(["bash", "-c", script], capture_output=True, text=True,
                              env=full, cwd=str(ROOT))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        return dict(line.partition("=")[::2] for line in output.read_text().splitlines())

    def _record(self, transcript) -> str:
        path = self.dir / "claude-execution-output.json"
        path.write_text(json.dumps(transcript))
        return str(path)

    def test_the_first_decision_continues_an_early_stop_and_keeps_the_record(self):
        self._gh("[]")
        record = self._record(STOPPED_EARLY)
        out = self._run("early_stop1", {"ATTEMPT_1_OUTCOME": "success",
                                        "ATTEMPT_1_FILE": record,
                                        "ATTEMPT_2_OUTCOME": "skipped",
                                        "ATTEMPT_3_OUTCOME": "skipped"})
        self.assertEqual(out.get("continue"), "true")
        self.assertFalse(Path(record).exists())
        kept = [p for p in self.dir.iterdir() if p.name.endswith(".json")
                and p.name != "claude-execution-output.json"]
        self.assertEqual(len(kept), 1, kept)

    def test_a_pull_request_on_the_card_stops_the_continuation(self):
        self._gh(json.dumps([{"number": 7, "url": "https://github.com/o/r/pull/7",
                              "headRefName": "agent/DRE-0000099-x", "state": "OPEN"}]))
        out = self._run("early_stop1", {"ATTEMPT_1_OUTCOME": "success",
                                        "ATTEMPT_1_FILE": self._record(STOPPED_EARLY)})
        self.assertEqual(out.get("continue"), "false")

    def test_an_unreadable_pull_request_read_stops_the_continuation(self):
        self._gh("HTTP 403", code=1)
        out = self._run("early_stop2", {"CLAUDE_OUTCOME": "success",
                                        "CLAUDE_EXECUTION_FILE": self._record(STOPPED_EARLY)})
        self.assertEqual(out.get("continue"), "false")

    def test_the_last_decision_says_exhausted_and_never_continue(self):
        self._gh("[]")
        out = self._run("early_stop3", {"CLAUDE_OUTCOME": "success",
                                        "CLAUDE_EXECUTION_FILE": self._record(STOPPED_EARLY)})
        self.assertEqual(out.get("continue"), "false")
        self.assertEqual(out.get("exhausted"), "true")

    def test_each_keep_as_path_is_named_by_the_kept_record_prefix(self):
        for n, decision_id in enumerate(("early_stop1", "early_stop2"), start=1):
            with self.subTest(step=decision_id):
                self.assertIn(f"$RUNNER_TEMP/claude-execution-{esc.KEPT_RECORD_PREFIX}{n}.json",
                              _step(decision_id)["run"])


# --------------------------------------------------------------------------- #
# The kept record outlives the runner                                          #
# --------------------------------------------------------------------------- #

UPLOAD_STEP = "Keep the run's working log"


def _named(name: str) -> dict:
    found = [s for s in _steps() if s.get("name") == name]
    assert len(found) == 1, f"agent-task.yml has {len(found)} steps named {name!r}"
    return found[0]


class TheKeptRecordIsUploaded(unittest.TestCase):
    """The census reads only the agent-log store, and the store holds only what
    `Keep the run's working log` uploads. A record `early_stop1` or
    `early_stop2` moved aside is the transcript of the session that stopped
    early; left on the runner, it dies with it, and a continuation that opens
    the pull request makes that run read as `took an exit`. The step's own
    `run:` is executed here with a stub uploader that records its argv."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.dir = Path(self._td.name)
        self.calls = self.dir / "calls.jsonl"
        scripts = self.dir / "work" / ".bureau-pipeline" / "scripts"
        scripts.mkdir(parents=True)
        (scripts / "upload_agent_log.py").write_text(
            "import json, os, sys\n"
            "with open(os.environ['UPLOAD_CALLS'], 'a') as f:\n"
            "    f.write(json.dumps(sys.argv[1:]) + '\\n')\n")

    def tearDown(self):
        self._td.cleanup()

    def _run(self, kept: tuple[int, ...]) -> list[list[str]]:
        temp = self.dir / "temp"
        temp.mkdir(exist_ok=True)
        final = temp / "claude-execution-output.json"
        final.write_text("[]")
        for n in kept:
            (temp / f"claude-execution-{esc.KEPT_RECORD_PREFIX}{n}.json").write_text("[]")
        env = dict(os.environ)
        env.update({"RUNNER_TEMP": str(temp), "UPLOAD_CALLS": str(self.calls),
                    "CLAUDE_EXECUTION_FILE": str(final), "EFFORT_ARG": "--effort high",
                    "SCRUB_X": "y"})
        proc = subprocess.run(["bash", "-c", _named(UPLOAD_STEP)["run"]],
                              capture_output=True, text=True, env=env,
                              cwd=str(self.dir / "work"))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        if not self.calls.exists():
            return []
        return [json.loads(line) for line in self.calls.read_text().splitlines()]

    def test_a_run_with_no_continuation_uploads_one_record_as_before(self):
        calls = self._run(kept=())
        self.assertEqual(len(calls), 1, calls)
        self.assertNotIn("--kept-as", calls[0])

    def test_each_kept_record_is_uploaded_under_its_own_name(self):
        calls = self._run(kept=(1, 2))
        self.assertEqual(len(calls), 3, calls)
        kept = {}
        for argv in calls[1:]:
            self.assertIn("--kept-as", argv)
            kept[argv[argv.index("--kept-as") + 1]] = argv[argv.index("--log-file") + 1]
            self.assertIn("--secrets-env-prefix", argv)
            self.assertIn("--effort", argv)
        self.assertEqual(sorted(kept), [f"{esc.KEPT_RECORD_PREFIX}1",
                                        f"{esc.KEPT_RECORD_PREFIX}2"])
        for name, path in kept.items():
            self.assertTrue(path.endswith(f"claude-execution-{name}.json"), path)

    def test_only_the_records_that_exist_are_uploaded(self):
        calls = self._run(kept=(1,))
        self.assertEqual(len(calls), 2, calls)


# --------------------------------------------------------------------------- #
# A fresh credential for every read and every continuation                     #
# --------------------------------------------------------------------------- #

MINT = "actions/create-github-app-token"
CONTINUATION_TOKENS = {"claude_continue1": "continue_token1",
                       "claude_continue2": "continue_token2"}
DECISION_TOKENS = {"early_stop1": "early_stop_token1",
                   "early_stop2": "early_stop_token2",
                   "early_stop3": "early_stop_token3"}


def _before(step_id: str) -> dict:
    steps = _steps()
    index = next(n for n, s in enumerate(steps) if s.get("id") == step_id)
    return steps[index - 1]


def _bare(condition: str) -> str:
    """A step's `if` without its optional `${{ }}` wrapper."""
    text = condition.strip()
    if text.startswith("${{") and text.endswith("}}"):
        text = text[3:-2].strip()
    return text


class FreshCredentials(unittest.TestCase):
    """GitHub gives an App installation token 60 minutes (DRE-3043), and a
    continuation follows a whole agent session — the part of the job most
    likely to have passed the hour. The token minted at the top of the job is
    the one `git push` and `gh pr create` would otherwise spend, so each
    continuation gets its own mint, from the pool slot the worker came from,
    immediately before it; and each decision's pull request read gets one too,
    or an expired token reads `unreadable` and switches the feature off on
    exactly the long runs it is for."""

    def test_each_continuation_spends_a_token_minted_just_before_it(self):
        worker = _step("worker")
        for continuation_id, mint_id in CONTINUATION_TOKENS.items():
            with self.subTest(step=continuation_id):
                continuation = _step(continuation_id)
                self.assertEqual(continuation["with"]["github_token"],
                                 f"${{{{ steps.{mint_id}.outputs.token }}}}")
                mint = _before(continuation_id)
                self.assertEqual(mint.get("id"), mint_id)
                self.assertTrue(str(mint.get("uses", "")).startswith(MINT))
                self.assertEqual(mint["uses"], worker["uses"])
                self.assertEqual(mint["with"], worker["with"])
                # The continuation's condition is the mint's plus the mint's
                # own outcome: a build that is not continued mints nothing,
                # and a continuation never runs on a mint that failed.
                self.assertEqual(
                    _bare(continuation["if"]),
                    f"{_bare(mint['if'])} && steps.{mint_id}.outcome == 'success'")
                # The rule every model step's mint follows
                # (tests/test_fix_worker_on_the_pool.py): it goes red AT the mint.
                self.assertFalse(mint.get("continue-on-error"))

    def test_a_continuation_never_starts_when_its_mint_failed(self):
        """A continuation's `if` says `!cancelled()`, which drops the implicit
        `success()` — so a failed mint before it does NOT skip it by itself.
        Without its own mint's outcome in the condition, a refused mint would
        start a whole session with an empty `github_token`, one that can
        commit but never push or open the pull request."""
        for continuation_id, mint_id in CONTINUATION_TOKENS.items():
            with self.subTest(step=continuation_id):
                condition = _step(continuation_id)["if"]
                self.assertIn("!cancelled()", condition)
                self.assertIn(f"steps.{mint_id}.outcome == 'success'", condition)

    def test_each_decision_reads_with_a_fresh_token_and_falls_back(self):
        worker = _step("worker")
        for decision_id, mint_id in DECISION_TOKENS.items():
            with self.subTest(step=decision_id):
                self.assertEqual(
                    _step(decision_id)["env"]["GH_TOKEN"],
                    f"${{{{ steps.{mint_id}.outputs.token || steps.worker.outputs.token }}}}")
                mint = _before(decision_id)
                self.assertEqual(mint.get("id"), mint_id)
                self.assertEqual(mint["uses"], worker["uses"])
                self.assertEqual(mint["with"], worker["with"])
                # A decision is fail-soft, and so is the mint that serves it:
                # a refused mint leaves the read exactly as it was.
                self.assertIs(mint.get("continue-on-error"), True)
                self.assertIn("steps.gate.outputs.bounced != 'true'", mint["if"])
                self.assertIn("steps.dedupe.outputs.skip != 'true'", mint["if"])

    def test_a_later_decision_mints_only_when_a_continuation_ran(self):
        for decision_id, previous in (("early_stop2", "early_stop1"),
                                      ("early_stop3", "early_stop2")):
            with self.subTest(step=decision_id):
                mint = _before(decision_id)
                self.assertEqual(mint.get("id"), DECISION_TOKENS[decision_id])
                self.assertIn(f"steps.{previous}.outputs.continue == 'true'", mint["if"])

    def test_no_continuation_or_decision_spends_the_job_start_token_alone(self):
        for step_id in list(CONTINUATION_TOKENS) + list(DECISION_TOKENS):
            with self.subTest(step=step_id):
                step = _step(step_id)
                rendered = json.dumps({"env": step.get("env"), "with": step.get("with")})
                self.assertNotIn("${{ steps.worker.outputs.token }}", rendered)


if __name__ == "__main__":
    unittest.main()
