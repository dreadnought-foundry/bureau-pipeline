"""A conflict round's merged result must pass the repo's declared check (DRE-10809).

THE FAULT (DeltaSolv, 2026-12-14, as the DeltaSolv Program Manager reported).
Two conflict rounds pushed results their own pull requests' checks would have
caught. PR #315's round pushed a tree that does not compile (TypeScript
"Identifier expected", four modules missing). PR #361's round 2 (`3de909c3`)
replaced the last sentence of #361's own SettingsGroup note with `main`'s
instead of keeping both, and #361's own guard test went red. Nothing between
"resolved" and "pushed" ran anything.

RULE UNDER TEST. `scripts/conflict_round_check.py check` reads
`.github/bureau/conflict-round-check.json` from the base commit's tree, runs
its `command` on the commit about to be pushed, and refuses the push when the
command fails, writing the refusal record DRE-10750's
`conflict_push_guard.py line` composes the Report's line from. A remembered
`pass` is final; a remembered `fail` is reused only by `--commit` (the `Push
rescue` step), because the hook must see an environment the agent fixed.

Every scenario here is a scratch git repository; nothing reaches a network.

Run: python3 -m pytest tests/test_conflict_round_check.py -v
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
SCRIPT = SCRIPTS / "conflict_round_check.py"
sys.path.insert(0, str(SCRIPTS))

import conflict_push_guard  # noqa: E402
import fix_budget  # noqa: E402

try:
    import conflict_round_check as crc  # noqa: E402
except ImportError:  # RED: the script does not exist yet
    crc = None

BRANCH = "agent/DRE-315-deltasolv-round"
TS_ERROR = "src/app.ts(267,5): error TS1003: Identifier expected."
DECL = ".github/bureau/conflict-round-check.json"


def _need_module(test):
    if crc is None:
        test.fail("scripts/conflict_round_check.py does not exist")


class _Repo:
    """A scratch repository: `main` and a pull request branch that merges it.

    `marks` is a directory outside the tree; every declared command here
    leaves one file in it per run, so a test can count runs.
    """

    def __init__(self, stack):
        self.dir = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.work = self.dir / "work"
        self.marks = self.dir / "marks"
        self.marks.mkdir()
        self.refusal = self.dir / "conflict-push-refused.json"
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.work)],  # nosec B603 B607
                       check=True)
        self.git("config", "user.email", "bot@example.invalid")
        self.git("config", "user.name", "bureau bot")
        self.git("config", "commit.gpgsign", "false")
        self.start = ""
        self.base = ""
        self.merge = ""

    def git(self, *args: str) -> str:
        done = subprocess.run(["git", *args], cwd=self.work, check=True,  # nosec B603 B607
                              capture_output=True, text=True)
        return done.stdout.strip()

    def write(self, rel: str, text: str) -> None:
        path = self.work / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def commit(self, message: str, files: dict) -> str:
        for rel, text in files.items():
            self.write(rel, text)
            self.git("add", rel)
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD")

    def mark_command(self, body: str) -> str:
        """A command that leaves one mark per run, recording the tree it saw,
        then runs `body`."""
        return (f'm=$(mktemp "{self.marks}/run.XXXXXX"); '
                f'git rev-parse "HEAD^{{tree}}" > "$m"; {body}')

    def round(self, *, declaration, main_files=None, branch_files=None,
              base_files=None) -> None:
        """main and BRANCH fork from one commit; main then gains the
        declaration (raw text, or a dict dumped as JSON); BRANCH merges main."""
        files = {"src/app.ts": "line one\nline two\nline three\n",
                 "README.md": "readme\n"}
        files.update(base_files or {})
        self.commit("base", files)
        self.git("checkout", "-q", "-b", BRANCH)
        self.start = self.commit("branch work", branch_files or
                                 {"src/app.ts": "line one\nline two\nline three (branch)\n"})
        self.git("checkout", "-q", "main")
        main = dict(main_files or {"src/app.ts": "line one (main)\nline two\nline three\n"})
        if declaration is not None:
            text = declaration if isinstance(declaration, str) else json.dumps(declaration)
            main[DECL] = text
        self.base = self.commit("main moves", main)
        self.git("checkout", "-q", BRANCH)
        self.git("merge", "-q", "--no-edit", "main")
        self.merge = self.git("rev-parse", "HEAD")

    def pre_push(self, sha: str = "") -> str:
        sha = sha or self.merge
        return f"refs/heads/{BRANCH} {sha} refs/heads/{BRANCH} {self.start}\n"

    def check(self, *, stdin: str = "", commit: str = ""):
        argv = [sys.executable, str(SCRIPT), "check", "--start", self.start,
                "--base-commit", self.base, "--base-ref", "main",
                "--refusal-file", str(self.refusal)]
        if commit:
            argv += ["--commit", commit]
        return subprocess.run(argv, cwd=self.work, input=stdin,  # nosec B603
                              capture_output=True, text=True, timeout=120)

    def validate(self, *extra: str):
        argv = [sys.executable, str(SCRIPT), "validate", *extra]
        return subprocess.run(argv, cwd=self.work, capture_output=True,  # nosec B603
                              text=True, timeout=120)

    def record(self) -> dict:
        return json.loads(self.refusal.read_text(encoding="utf-8"))

    def runs(self) -> list[Path]:
        return sorted(self.marks.iterdir())

    def tree(self, rev: str = "") -> str:
        return self.git("rev-parse", f"{rev or self.merge}^{{tree}}")

    def verdicts(self) -> dict:
        path = self.work / ".git" / "bureau-conflict-check.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _ts_command(repo: _Repo) -> str:
    return repo.mark_command(
        'echo "> tsc --noEmit"; echo "checking 42 files"; '
        f'if grep -q BROKEN src/app.ts; then echo "{TS_ERROR}"; '
        'echo "Found 1 error."; exit 2; fi; echo ok')


def _make_315(stack) -> _Repo:
    """The #315 shape: the merged src/app.ts holds BROKEN."""
    repo = _Repo(stack)
    command = _ts_command(repo)
    repo.round(declaration={"command": command, "note": "typecheck"},
               branch_files={"src/app.ts": "line one\nline two\nBROKEN three\n"})
    return repo


def _make_passing(stack) -> _Repo:
    repo = _Repo(stack)
    repo.round(declaration={"command": _ts_command(repo)})
    return repo


def _reason(rule: str, first_line: str, exit_code: int = 0) -> str:
    """The contract's fixed `reason` for each rule, written out here."""
    if rule == "declared-check":
        return (f"fails this repo's declared check (exit {exit_code}) — first "
                f"failing line: `{first_line}`")
    if rule == "declared-check-limit":
        return ("ran this repo's declared check past the 420s limit — first "
                f"failing line: `{first_line}`")
    if rule == "declared-check-unreadable":
        return ("was not checked, because `.github/bureau/conflict-round-check.json` "
                f"on `main` cannot be used — first failing line: `{first_line}`")
    return ("was not checked, because it could not be checked out with every "
            f"tracked file committed — first failing line: `{first_line}`")


# --------------------------------------------------------------------------
# the #315 replay, the Report's line, and the rescue's sequence
# --------------------------------------------------------------------------
class Replay315(unittest.TestCase):
    def setUp(self):
        _need_module(self)

    def test_hook_refuses_the_merge_that_does_not_compile(self):
        with contextlib.ExitStack() as stack:
            repo = _make_315(stack)
            done = repo.check(stdin=repo.pre_push())
            self.assertEqual(done.returncode, 1, done.stderr)
            record = repo.record()
            self.assertEqual(record["rule"], "declared-check")
            self.assertEqual(record["first_line"], TS_ERROR)
            self.assertEqual(record["commit"], repo.merge)
            self.assertEqual(record["reason"], _reason("declared-check", TS_ERROR, 2))
            self.assertEqual(record["ordinary"], [])
            self.assertEqual(record["base_ref"], "main")
            self.assertEqual(record["start"], repo.start)
            self.assertIsInstance(record["seconds"], int)
            self.assertIn("pipeline's own guard", done.stderr)
            self.assertIn("not GitHub", done.stderr)
            self.assertIn("nothing was sent", done.stderr)
            self.assertIn(TS_ERROR, done.stderr)
            self.assertIn("git commit --amend --no-edit", done.stderr)
            self.assertIn("--no-verify", done.stderr)
            self.assertIn("timeout: 600000", done.stderr)
            self.assertEqual(len(repo.runs()), 1)

    def test_the_report_composes_its_line_unchanged(self):
        with contextlib.ExitStack() as stack:
            repo = _make_315(stack)
            self.assertEqual(repo.check(stdin=repo.pre_push()).returncode, 1)
            line = conflict_push_guard.compose_line(repo.record(), 3)
            self.assertTrue(conflict_push_guard.is_refusal_line(line), line)
            self.assertIn("error TS1003: Identifier expected.", line)
            self.assertNotIn(fix_budget.BUDGETS["conflict"][0], line)
            self.assertNotIn(fix_budget.BUDGETS["fix"][0], line)

    def test_the_rescue_writes_the_record_again_from_the_remembered_verdict(self):
        with contextlib.ExitStack() as stack:
            repo = _make_315(stack)
            self.assertEqual(repo.check(stdin=repo.pre_push()).returncode, 1)
            first = repo.record()
            # DRE-10750's guard allows the real merge and deletes the file.
            repo.refusal.unlink()
            done = repo.check(commit=repo.merge)
            self.assertEqual(done.returncode, 1, done.stderr)
            self.assertEqual(len(repo.runs()), 1, "the command ran again")
            again = repo.record()
            self.assertEqual(again["commit"], repo.merge)
            self.assertEqual(again["rule"], "declared-check")
            self.assertEqual(again["first_line"], first["first_line"])
            self.assertEqual(again["seconds"], first["seconds"])
            self.assertEqual(again["reason"], first["reason"])
            self.assertIn("from the earlier run", done.stderr)
            self.assertIn(TS_ERROR, done.stderr)

    def test_the_rescue_reads_its_verdict_before_the_working_tree(self):
        with contextlib.ExitStack() as stack:
            repo = _make_315(stack)
            self.assertEqual(repo.check(stdin=repo.pre_push()).returncode, 1)
            repo.git("checkout", "-q", "--detach", repo.start)
            repo.write("README.md", "an edit left uncommitted\n")
            done = repo.check(commit=f"refs/heads/{BRANCH}")
            self.assertEqual(done.returncode, 1, done.stderr)
            record = repo.record()
            self.assertEqual(record["rule"], "declared-check")
            self.assertEqual(record["first_line"], TS_ERROR)
            self.assertEqual(len(repo.runs()), 1)

    def test_the_rescue_checks_the_commit_out_itself_and_puts_everything_back(self):
        with contextlib.ExitStack() as stack:
            repo = _make_passing(stack)
            repo.git("checkout", "-q", "--detach", repo.start)
            repo.write("a-note.txt", "an older stash\n")
            repo.git("stash", "push", "-q", "--include-untracked", "-m", "older")
            repo.write("README.md", "an edit left uncommitted\n")
            stashes = repo.git("stash", "list")
            self.assertIn("older", stashes)
            done = repo.check(commit=f"refs/heads/{BRANCH}")
            self.assertEqual(done.returncode, 0, done.stderr)
            runs = repo.runs()
            self.assertEqual(len(runs), 1)
            self.assertEqual(runs[0].read_text().strip(), repo.tree())
            self.assertEqual(repo.git("rev-parse", "HEAD"), repo.start)
            detached = subprocess.run(["git", "symbolic-ref", "-q", "HEAD"],  # nosec B603 B607
                                      cwd=repo.work, capture_output=True)
            self.assertNotEqual(detached.returncode, 0, "HEAD is no longer detached")
            self.assertEqual((repo.work / "README.md").read_text(),
                             "an edit left uncommitted\n")
            self.assertIn("README.md", repo.git("status", "--porcelain"))
            self.assertEqual(repo.git("stash", "list"), stashes)
            self.assertFalse(repo.refusal.exists())

    def test_the_rescue_returns_to_the_branch_it_found(self):
        with contextlib.ExitStack() as stack:
            repo = _make_passing(stack)
            repo.git("checkout", "-q", "main")
            done = repo.check(commit=f"refs/heads/{BRANCH}")
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(repo.git("symbolic-ref", "--short", "HEAD"), "main")
            self.assertEqual(len(repo.runs()), 1)


# --------------------------------------------------------------------------
# remembered verdicts
# --------------------------------------------------------------------------
class RememberedVerdicts(unittest.TestCase):
    def setUp(self):
        _need_module(self)

    def test_a_remembered_pass_is_final_in_both_callers(self):
        with contextlib.ExitStack() as stack:
            repo = _make_passing(stack)
            done = repo.check(stdin=repo.pre_push())
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertFalse(repo.refusal.exists())
            command = json.loads(repo.git("show", f"main:{DECL}"))["command"]
            self.assertEqual(crc.remembered(repo.verdicts(), repo.tree(), command)["verdict"],
                             "pass")
            self.assertEqual(repo.check(stdin=repo.pre_push()).returncode, 0)
            self.assertEqual(repo.check(commit=repo.merge).returncode, 0)
            self.assertEqual(len(repo.runs()), 1)

    def test_a_failure_from_the_environment_clears_on_the_next_push(self):
        with contextlib.ExitStack() as stack:
            repo = _Repo(stack)
            command = repo.mark_command(
                'test -f deps/installed || { echo "error: dependency missing"; exit 1; }')
            repo.round(declaration={"command": command})
            done = repo.check(stdin=repo.pre_push())
            self.assertEqual(done.returncode, 1, done.stderr)
            self.assertEqual(repo.record()["rule"], "declared-check")
            self.assertEqual(repo.record()["first_line"], "error: dependency missing")
            self.assertEqual(crc.remembered(repo.verdicts(), repo.tree(), command)["verdict"],
                             "fail")
            repo.write("deps/installed", "yes\n")  # untracked; no commit
            head = repo.git("rev-parse", "HEAD")
            done = repo.check(stdin=repo.pre_push())
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(len(repo.runs()), 2)
            self.assertEqual(repo.git("rev-parse", "HEAD"), head)
            self.assertEqual(crc.remembered(repo.verdicts(), repo.tree(), command)["verdict"],
                             "pass")

    def test_a_changed_command_is_not_answered_from_the_old_one(self):
        verdicts = {}
        crc.remember(verdicts, "t" * 40, "make a", "pass", 0, "", 1)
        self.assertIsNone(crc.remembered(verdicts, "t" * 40, "make b"))
        self.assertIsNone(crc.remembered(verdicts, "u" * 40, "make a"))
        self.assertEqual(crc.remembered(verdicts, "t" * 40, "make a")["verdict"], "pass")

    def test_no_declaration_runs_nothing_and_writes_nothing(self):
        with contextlib.ExitStack() as stack:
            repo = _Repo(stack)
            repo.round(declaration=None)
            done = repo.check(stdin=repo.pre_push())
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertFalse(repo.refusal.exists())
            self.assertEqual(repo.verdicts(), {})

    def test_the_branch_cannot_declare_its_own_check(self):
        with contextlib.ExitStack() as stack:
            repo = _Repo(stack)
            command = repo.mark_command("exit 1")
            repo.round(declaration=None,
                       branch_files={DECL: json.dumps({"command": command})})
            done = repo.check(stdin=repo.pre_push())
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(repo.runs(), [])

    def test_a_push_of_the_start_or_a_deletion_delivers_nothing(self):
        with contextlib.ExitStack() as stack:
            repo = _make_315(stack)
            repo.git("checkout", "-q", "--detach", repo.start)
            zero = "0" * 40
            stdin = (repo.pre_push(repo.start)
                     + f"(delete) {zero} refs/heads/old {repo.start}\n")
            done = repo.check(stdin=stdin)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(repo.runs(), [])


# --------------------------------------------------------------------------
# refusals that run nothing
# --------------------------------------------------------------------------
class RefusedUnrun(unittest.TestCase):
    def setUp(self):
        _need_module(self)

    def _assert_refused(self, repo, done, rule, first_line):
        self.assertEqual(done.returncode, 1, done.stderr)
        record = repo.record()
        self.assertEqual(record["rule"], rule)
        self.assertEqual(record["first_line"], first_line)
        self.assertEqual(record["reason"], _reason(rule, first_line))
        self.assertEqual(record["seconds"], 0)
        self.assertEqual(record["commit"], repo.merge)
        self.assertEqual(repo.runs(), [])
        line = conflict_push_guard.compose_line(record, 1)
        self.assertTrue(conflict_push_guard.is_refusal_line(line), line)
        self.assertIn(record["first_line"], line)
        self.assertIn("pipeline's own guard", done.stderr)

    def _unreadable(self, declaration, words):
        with contextlib.ExitStack() as stack:
            repo = _Repo(stack)
            decl = declaration(repo) if callable(declaration) else declaration
            repo.round(declaration=decl)
            done = repo.check(stdin=repo.pre_push())
            self.assertEqual(done.returncode, 1, done.stderr)
            first = repo.record()["first_line"]
            for word in words:
                self.assertIn(word, first)
            self._assert_refused(repo, done, "declared-check-unreadable", first)

    def test_a_declaration_that_is_not_json(self):
        self._unreadable("{command: make}", ["JSON"])

    def test_a_declaration_with_an_unknown_key(self):
        self._unreadable(lambda r: {"command": r.mark_command("true"), "timeout": 5},
                         ["timeout"])

    def test_a_declaration_whose_command_is_empty(self):
        self._unreadable({"command": ""}, ["command"])

    def test_a_pushed_commit_that_is_not_head(self):
        with contextlib.ExitStack() as stack:
            repo = _make_315(stack)
            repo.git("checkout", "-q", "--detach", repo.start)
            done = repo.check(stdin=repo.pre_push())
            self._assert_refused(repo, done, "declared-check-not-checked-out",
                                 "the pushed commit is not HEAD")

    def test_a_tracked_file_edited_but_not_committed(self):
        with contextlib.ExitStack() as stack:
            repo = _make_315(stack)
            repo.write("README.md", "edited\n")
            done = repo.check(stdin=repo.pre_push())
            self._assert_refused(repo, done, "declared-check-not-checked-out",
                                 "tracked files differ from HEAD")


# --------------------------------------------------------------------------
# the limit
# --------------------------------------------------------------------------
class Limit(unittest.TestCase):
    def setUp(self):
        _need_module(self)

    def test_the_limit_is_420_seconds(self):
        self.assertEqual(crc.CHECK_LIMIT_SECONDS, 420)
        self.assertEqual(crc.DECLARATION_PATH, DECL)

    def test_a_command_past_the_limit_is_stopped_with_its_whole_group(self):
        with contextlib.ExitStack() as stack:
            repo = _Repo(stack)
            late = repo.dir / "survived"
            command = repo.mark_command(f'(sleep 3; touch "{late}") & sleep 5')
            repo.round(declaration={"command": command})
            saved, crc.CHECK_LIMIT_SECONDS = crc.CHECK_LIMIT_SECONDS, 1
            here = os.getcwd()
            err = io.StringIO()
            try:
                os.chdir(repo.work)
                with contextlib.redirect_stderr(err):
                    code = crc.main(
                        ["check", "--start", repo.start, "--base-commit", repo.base,
                         "--base-ref", "main", "--refusal-file", str(repo.refusal)],
                        stdin=io.StringIO(repo.pre_push()))
            finally:
                os.chdir(here)
                crc.CHECK_LIMIT_SECONDS = saved
            self.assertEqual(code, 1, err.getvalue())
            record = repo.record()
            self.assertEqual(record["rule"], "declared-check-limit")
            self.assertEqual(record["first_line"], "ran past the 1s limit")
            time.sleep(3.5)
            self.assertFalse(late.exists(), "a process the command started outlived it")


# --------------------------------------------------------------------------
# CONFLICT_ROUND_FILES and CONFLICT_ROUND_START
# --------------------------------------------------------------------------
class RoundEnvironment(unittest.TestCase):
    def setUp(self):
        _need_module(self)

    def test_files_changed_on_both_sides_and_the_start(self):
        with contextlib.ExitStack() as stack:
            repo = _Repo(stack)
            seen = repo.dir / "files"
            command = repo.mark_command(
                f'cp "$CONFLICT_ROUND_FILES" "{seen}"; '
                'echo "$CONFLICT_ROUND_START" > .round-start')
            settings = "one\ntwo\nthree\nfour\nfive\n"
            repo.round(
                declaration={"command": command},
                base_files={"notes/settings.md": settings, "a.txt": "a\n", "b.txt": "b\n"},
                branch_files={"notes/settings.md": settings.replace("one", "ONE"),
                              "a.txt": "a branch\n"},
                main_files={"notes/settings.md": settings.replace("five", "FIVE"),
                            "b.txt": "b main\n"})
            done = repo.check(stdin=repo.pre_push())
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(seen.read_text().split(), ["notes/settings.md"])
            self.assertEqual((repo.work / ".round-start").read_text().strip(), repo.start)

            done = repo.validate("--run")
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertEqual((repo.work / ".round-start").read_text().strip(),
                             repo.git("rev-parse", "HEAD"))
            self.assertEqual(seen.read_text(), "")
            done = repo.validate("--run", "--start", "main")
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertEqual((repo.work / ".round-start").read_text().strip(), repo.base)
            listed = repo.dir / "listed"
            listed.write_text("a.txt\n")
            done = repo.validate("--run", "--files", str(listed))
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertEqual(seen.read_text(), "a.txt\n")


# --------------------------------------------------------------------------
# first_failing_line
# --------------------------------------------------------------------------
class FirstFailingLine(unittest.TestCase):
    def setUp(self):
        _need_module(self)

    def test_ansi_colors_around_an_error_line(self):
        out = ("building\n\x1b[31m\x1b[1mERROR\x1b[0m: \x1b[33mcannot find "
               "module 'x'\x1b[0m\nmore\n")
        self.assertEqual(crc.first_failing_line(out, 1), "ERROR: cannot find module 'x'")

    def test_the_only_fail_line_after_other_lines(self):
        out = "PASS a.test.ts\nPASS b.test.ts\nsummary pending\nFAIL c.test.ts\nTests: 1 failed\n"
        self.assertEqual(crc.first_failing_line(out, 1), "FAIL c.test.ts")

    def test_no_matching_word_gives_the_last_non_empty_line(self):
        out = "step one\nsomething broke here\n  \n\n"
        self.assertEqual(crc.first_failing_line(out, 1), "something broke here")

    def test_empty_output(self):
        self.assertEqual(crc.first_failing_line("", 3), "exited 3 with no output")

    def test_backticks_whitespace_and_length(self):
        out = "error:   `foo`\tis " + "x" * 300 + "\n"
        line = crc.first_failing_line(out, 1)
        self.assertEqual(len(line), 200)
        self.assertTrue(line.startswith("error: 'foo' is xxx"), line)
        self.assertNotIn("`", line)

    def test_words_inside_other_words_do_not_match(self):
        out = "terrorist\nfailsafe ok\nlast\n"
        self.assertEqual(crc.first_failing_line(out, 1), "last")


# --------------------------------------------------------------------------
# validate
# --------------------------------------------------------------------------
class Validate(unittest.TestCase):
    def setUp(self):
        _need_module(self)

    def _repo(self, stack, declaration=None):
        repo = _Repo(stack)
        files = {"README.md": "readme\n"}
        if declaration is not None:
            files[DECL] = (declaration if isinstance(declaration, str)
                           else json.dumps(declaration))
        repo.commit("base", files)
        return repo

    def test_no_file_and_a_valid_file(self):
        with contextlib.ExitStack() as stack:
            repo = self._repo(stack)
            self.assertEqual(repo.validate().returncode, 0)
            repo = self._repo(stack, {"command": "true", "note": "ok"})
            done = repo.validate()
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            done = repo.validate("--repo-root", str(repo.work))
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_an_unknown_key_and_a_missing_command(self):
        with contextlib.ExitStack() as stack:
            repo = self._repo(stack, {"command": "true", "timeout": 5})
            done = repo.validate()
            self.assertEqual(done.returncode, 1)
            self.assertIn("timeout", done.stdout + done.stderr)
            repo = self._repo(stack, {"note": "no command"})
            done = repo.validate()
            self.assertEqual(done.returncode, 1)
            self.assertIn("command", done.stdout + done.stderr)

    def test_run_prints_the_time_and_the_failing_line(self):
        with contextlib.ExitStack() as stack:
            repo = self._repo(stack, {"command": "echo fine"})
            verdicts = repo.work / ".git" / "bureau-conflict-check.json"
            verdicts.write_text('{"sentinel": {}}\n')
            done = repo.validate("--run")
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertRegex(done.stdout,
                             r"conflict-round-check: check took \d+s of the 420s limit")

            repo = self._repo(stack, {"command": "echo nope; echo 'error: broke' ; exit 4"})
            verdicts = repo.work / ".git" / "bureau-conflict-check.json"
            verdicts.write_text('{"sentinel": {}}\n')
            done = repo.validate("--run")
            self.assertEqual(done.returncode, 1)
            self.assertRegex(done.stdout,
                             r"conflict-round-check: check took \d+s of the 420s limit")
            self.assertIn("conflict-round-check: check failed — first failing line: "
                          "error: broke", done.stdout)
            self.assertEqual(verdicts.read_text(), '{"sentinel": {}}\n')

    def test_run_refuses_an_uncommitted_tracked_change(self):
        with contextlib.ExitStack() as stack:
            marks = Path(stack.enter_context(tempfile.TemporaryDirectory()))
            repo = self._repo(stack, {"command": f'touch "{marks}/ran"'})
            repo.write("README.md", "edited\n")
            done = repo.validate("--run")
            self.assertEqual(done.returncode, 1)
            self.assertIn("tracked files differ from HEAD", done.stdout + done.stderr)
            self.assertEqual(list(marks.iterdir()), [], "the command ran")
            self.assertFalse((repo.work / ".git" / "bureau-conflict-check.json").exists())

    def test_run_past_the_limit(self):
        with contextlib.ExitStack() as stack:
            repo = self._repo(stack, {"command": "sleep 5"})
            saved, crc.CHECK_LIMIT_SECONDS = crc.CHECK_LIMIT_SECONDS, 1
            out = io.StringIO()
            try:
                with contextlib.redirect_stdout(out):
                    code = crc.main(["validate", "--repo-root", str(repo.work), "--run"])
            finally:
                crc.CHECK_LIMIT_SECONDS = saved
            self.assertEqual(code, 1)
            self.assertIn("conflict-round-check: check ran past the 1s limit", out.getvalue())


if __name__ == "__main__":
    unittest.main()
