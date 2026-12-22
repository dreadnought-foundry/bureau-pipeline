"""A conflict round runs the repo's declared check at its push (DRE-10810).

THE FAULT (DeltaSolv, 2026-12-14). PR #315's conflict round pushed a merged
tree that does not compile (TypeScript "Identifier expected"), and PR #361's
round 2 pushed a resolution its own guard test caught. DRE-10809 added
`scripts/conflict_round_check.py`, which runs a repo's declared quick check on
a commit a conflict round would push. Nothing called it.

FIX UNDER TEST.

1. The pre-push hook the `Refuse a push onto a merged pull request` step
   writes runs it in conflict mode, after DRE-10750's merge guard and before
   `stranded_fix.py guard`, so a result that fails the check is never pushed.
2. `Push rescue` runs it after the merge guard, so the refused merge the
   agent left on its branch is not delivered from there either. The merge
   guard deletes the refusal file when it allows that merge, and the declared
   check writes it again from the hook's remembered verdict, without running
   the command a second time.
3. The Report posts its DRE-10750 `⛔` line, which now carries the first
   failing line. No round is spent, and the hold after two refusals names
   both causes.
4. The agent is told, in `DECLARED_CHECK_RULE`.

Every scenario below runs the workflow steps' own `run:` bodies against a
scratch repository with a bare remote, and the real `report_fix_result.sh`.

Run: python3 -m pytest tests/test_conflict_round_check_wiring.py -v
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import conflict_push_guard  # noqa: E402
import conflict_round_check  # noqa: E402
import fix_budget  # noqa: E402
import fix_handoff  # noqa: E402
import test_conflict_push_is_a_merge as merge_guard  # noqa: E402
import test_fix_committed_not_pushed as cnp  # noqa: E402
import test_resolve_fix_pr as resolve  # noqa: E402
from test_act_emission_scenario import PR, REPO, _checkout, _report_env  # noqa: E402
from test_stranded_fix_scenario import GH_STUB as STRANDED_GH_STUB  # noqa: E402

HOOK_STEP = merge_guard.HOOK_STEP
RESCUE_STEP = "Push rescue"
REFUSAL_NAME = conflict_push_guard.REFUSAL_FILE_NAME
WORKER = "agent-bureau-bot[bot]"
BRANCH = "agent/DRE-315-conflict-round"
MERGE_MESSAGE = "merge: resolve conflicts with main (round 1)"
FAILING_LINE = "src/app.ts(267,5): error TS1003: Identifier expected."
ROUND_MARKER = "🔀 Conflict resolution"
OLD_HOLD_WORDS = "refused as non-merges"
ACTS = ROOT / "config" / "pipeline-acts.json"
RESOLVE = SCRIPTS / "resolve_fix_pr.sh"


def _declaration(marker: Path) -> str:
    """The product's typecheck, reduced: it fails while src/app.ts holds
    BROKEN, and leaves a line in `marker` every time it runs."""
    command = (f"echo ran >> '{marker}'; "
               "if grep -q BROKEN src/app.ts; then "
               f"echo '{FAILING_LINE}'; exit 2; fi")
    return json.dumps({"command": command, "note": "typecheck the merged tree"})


# --------------------------------------------------------------------------
# the scratch runner
# --------------------------------------------------------------------------
class _Scratch:
    """A pull request branch behind a base that moved, on a runner whose
    checkout has a real bare `origin`, a pipeline checkout of the real
    scripts, and a `gh` that answers OPEN to the hook's merged-PR read."""

    def __init__(self, stack, *, declared=True):
        self.dir = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.marker = self.dir / "command-ran"
        self.bin = self.dir / "bin"
        self.bin.mkdir()
        stub = self.bin / "gh"
        stub.write_text(STRANDED_GH_STUB)
        stub.chmod(0o755)  # nosec B103 — a test stub on PATH
        self.fixture = self.dir / "fixture.json"
        self.fixture.write_text(json.dumps(
            {"pr": json.dumps({"state": "OPEN", "mergedAt": None})}))
        self.log = self.dir / "gh.log"
        self.log.write_text("")
        self.hook_output = self.dir / "hook_output"
        self.hook_output.write_text("")
        self.rescue_output = self.dir / "rescue_output"
        self.rescue_output.write_text("")
        self.origin = self.dir / "origin.git"
        self.work = self.dir / "work"
        subprocess.run(["git", "init", "--bare", "-q", "-b", "main",  # nosec B603 B607
                        str(self.origin)], check=True)
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.work)],  # nosec B603 B607
                       check=True)
        self.git("config", "user.email", "bot@example.invalid")
        self.git("config", "user.name", "bureau bot")
        self.write("src/app.ts", "export const app = 1;\n")
        if declared:
            self.write(conflict_round_check.DECLARATION_PATH,
                       _declaration(self.marker) + "\n")
        self.git("commit", "-qm", "base")
        self.git("remote", "add", "origin", str(self.origin))
        self.git("push", "-q", "origin", "main")
        # The pull request's own work, on GitHub already.
        self.git("checkout", "-qb", BRANCH)
        self.write("tests/feature.test.ts", "it('works', () => {});\n")
        self.git("commit", "-qm", "test: RED")
        self.write("src/feature.ts", "export const feature = 1;\n")
        self.git("commit", "-qm", "feat: the feature")
        self.git("push", "-q", "origin", BRANCH)
        # main moves under the branch.
        self.main_moves("src/other.ts", "export const other = 1;\n")
        self.git("fetch", "-q", "origin")
        self.start = self.sha(BRANCH)
        # The pipeline checkout: real scripts and config, a stub Linear.
        base = Path(_checkout(str(self.work)))
        self.linear_log = self.dir / "linear.jsonl"
        (base / "scripts" / "linear_ops.py").write_text(
            cnp.LINEAR_STUB.format(log=str(self.linear_log)))
        (base / "scripts" / "hold.py").write_text(
            "#!/usr/bin/env python3\nimport json, sys\n"
            f"open({str(self.linear_log)!r}, 'a').write("
            "json.dumps(['hold.py'] + sys.argv[1:]) + '\\n')\n")
        with open(self.work / ".git" / "info" / "exclude", "a") as fh:
            fh.write(".bureau-pipeline/\n")

    # -- plumbing ---------------------------------------------------------
    def env(self, output: Path | None = None) -> dict:
        return {**os.environ,
                "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
                "FIXTURE": str(self.fixture), "GH_LOG": str(self.log),
                "RUNNER_TEMP": str(self.dir),
                "GITHUB_OUTPUT": str(output or self.hook_output)}

    def git(self, *args, check=True):
        return subprocess.run(["git", *args], cwd=str(self.work), env=self.env(),  # nosec B603 B607
                              capture_output=True, text=True, check=check)

    def sha(self, ref: str) -> str:
        return self.git("rev-parse", ref).stdout.strip()

    def write(self, path: str, text: str, add=True):
        full = self.work / path
        full.parent.mkdir(parents=True, exist_ok=True)
        full.write_text(text)
        if add:
            self.git("add", path)

    def main_moves(self, path: str, text: str):
        """Another pull request merges into main on GitHub."""
        other = self.dir / f"other-{path.replace('/', '-')}"
        subprocess.run(["git", "clone", "-q", str(self.origin), str(other)],  # nosec B603 B607
                       check=True, capture_output=True)
        (other / path).parent.mkdir(parents=True, exist_ok=True)
        (other / path).write_text(text)
        for args in (("add", path), ("-c", "user.email=o@example.invalid", "-c",
                                     "user.name=other", "commit", "-qm",
                                     f"main: {path}"), ("push", "-q", "origin", "main")):
            subprocess.run(["git", *args], cwd=str(other), check=True,  # nosec B603 B607
                           capture_output=True)

    def runs(self) -> int:
        """How many times the declared command has run."""
        return len(self.marker.read_text().splitlines()) if self.marker.exists() else 0

    # -- the round --------------------------------------------------------
    def install_hook(self, mode: str):
        step = merge_guard._step(HOOK_STEP)
        values = {
            "steps.reader.outputs.token": "reader-token",
            "github.repository": REPO,
            "steps.pr.outputs.number": str(PR),
            "github.workspace": str(self.work),
            "steps.pr.outputs.mode": mode,
            "steps.pr.outputs.base_ref": "main",
            "steps.pr.outputs.head_sha": self.start,
        }
        env = {**self.env(),
               **{k: merge_guard._substitute(v, values)
                  for k, v in (step.get("env") or {}).items()}}
        done = subprocess.run(["bash", "-c", merge_guard._substitute(step["run"], {})],  # nosec B603 B607
                              cwd=str(self.work), env=env, capture_output=True,
                              text=True)
        assert done.returncode == 0, done.stdout + done.stderr
        return done

    def hook_text(self) -> str:
        hooks = Path(self.git("rev-parse", "--git-path", "hooks").stdout.strip())
        return (self.work / hooks / "pre-push").read_text()

    def merge(self, *, broken: bool) -> str:
        """The round's real merge with the base, holding BROKEN or not."""
        self.git("merge", "-q", "--no-edit", "-m", MERGE_MESSAGE, "origin/main")
        if broken:
            self.write("src/app.ts", "export const app = BROKEN;\n")
            self.git("commit", "-q", "--amend", "--no-edit")
        merge = self.sha("HEAD")
        assert len(self.git("rev-list", "--parents", "-n1", merge).stdout.split()) == 3
        return merge

    def push(self):
        return self.git("push", "origin", BRANCH, check=False)

    def remote_head(self) -> str:
        return subprocess.run(["git", "--git-dir", str(self.origin), "rev-parse",  # nosec B603 B607
                               f"refs/heads/{BRANCH}"],
                              capture_output=True, text=True, check=True).stdout.strip()

    def refusal(self) -> dict:
        path = self.dir / REFUSAL_NAME
        return json.loads(path.read_text()) if path.exists() else {}

    @staticmethod
    def _outputs(path: Path) -> dict:
        return dict(line.split("=", 1) for line in path.read_text().splitlines()
                    if "=" in line)

    def hook_outputs(self) -> dict:
        return self._outputs(self.hook_output)

    def rescue_outputs(self) -> dict:
        return self._outputs(self.rescue_output)

    def run_rescue(self):
        """The `Push rescue` step's own `run:` body, in conflict mode, with
        BASE_COMMIT from the hook step's `base_commit` output."""
        step = merge_guard._step(RESCUE_STEP)
        values = {
            "steps.pushtoken.outputs.token": "rescue-token",
            "steps.pushtoken2.outputs.token": "rescue-token-2",
            "steps.pr.outputs.card": "DRE-315",
            "github.repository": REPO,
            "steps.pr.outputs.head_sha": self.start,
            "steps.pr.outputs.branch": BRANCH,
            "steps.pr.outputs.number": str(PR),
            "steps.pr.outputs.mode": "conflict",
            "steps.pr.outputs.base_ref": "main",
            "steps.pushguard.outputs.base_commit": self.hook_outputs()["base_commit"],
        }
        env = {**self.env(self.rescue_output),
               **{k: merge_guard._substitute(v, values)
                  for k, v in (step.get("env") or {}).items()}}
        return subprocess.run(["bash", "-c", merge_guard._substitute(step["run"], {})],  # nosec B603 B607
                              cwd=str(self.work), env=env, capture_output=True,
                              text=True, timeout=300)

    def run_report(self, *, local_work: bool) -> list:
        """The real report_fix_result.sh in conflict mode, round 1, run from
        the runner's checkout; the pull request's head is the remote's.
        Returns the bodies of the comments it posted."""
        for path in cnp.RECEIPT_PATHS:
            if os.path.exists(path):
                os.remove(path)
        report_bin = self.dir / "report-bin"
        report_bin.mkdir(exist_ok=True)
        (report_bin / "gh").write_text(cnp.GH_STUB)
        (report_bin / "gh").chmod(0o755)  # nosec B103 — a test stub on PATH
        thread = self.dir / "thread.json"
        thread.write_text(json.dumps([[]]))
        gh_log = self.dir / "report-gh.jsonl"
        if gh_log.exists():
            gh_log.unlink()
        fix_handoff.open_handoff(str(self.dir), REPO, PR, self.start,
                                 legacy_dir=str(self.dir / "legacy"))
        env = dict(os.environ, PATH=f"{report_bin}{os.pathsep}{os.environ['PATH']}",
                   CLASSIFICATION="", DISPATCH_TOKEN="the-workflow-token",
                   GH_LOG=str(gh_log), GH_HEAD=self.remote_head(),
                   GH_THREAD=str(thread), GH_STATE="OPEN",
                   **_report_env(str(self.dir), "conflict"))
        env.update(PRE_SHA=self.start, ATTEMPT="1", RUN_ID=cnp.RUN_ID,
                   RUN_URL=cnp.RUN_URL,
                   RESCUE_LOCAL_WORK="true" if local_work else "false",
                   RESCUE_PUSHED="", RESCUE_PATCH="", RESCUE_ARTIFACT=cnp.ARTIFACT,
                   RESCUE_PUSH_STATUS="", RESCUE_ERROR="",
                   RESCUE_TARGET_BRANCH=BRANCH)
        proc = subprocess.run(["bash", cnp.SCRIPT], cwd=str(self.work), env=env,
                              capture_output=True, text=True, timeout=120)
        assert proc.returncode == 0, proc.stdout + proc.stderr
        self.report_stdout = proc.stdout
        if not gh_log.exists():
            return []
        writes = [json.loads(line) for line in gh_log.read_text().splitlines()]
        return [w["body"] for w in writes if w["kind"] == "comment"]


class _Case(unittest.TestCase):
    MODE = "conflict"
    DECLARED = True

    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.ws = _Scratch(stack, declared=self.DECLARED)
        self.ws.install_hook(self.MODE)
        self.before = self.ws.remote_head()

    def assert_one_refusal_line(self, comments):
        self.assertEqual(len(comments), 1, comments)
        body = comments[0]
        self.assertTrue(body.startswith("⛔ Conflict round 1 refused:"), body)
        self.assertIn("error TS1003: Identifier expected.", body)
        self.assertNotIn(ROUND_MARKER, body)


# --------------------------------------------------------------------------
# 1. the hook refuses a failing result, and the Report says so in one line
# --------------------------------------------------------------------------
class AFailingResultIsRefusedAtThePush(_Case):

    def setUp(self):
        super().setUp()
        self.merge = self.ws.merge(broken=True)
        self.pushed = self.ws.push()

    def test_the_push_fails_and_the_remote_branch_is_unmoved(self):
        self.assertNotEqual(self.pushed.returncode, 0,
                            self.pushed.stdout + self.pushed.stderr)
        self.assertEqual(self.ws.remote_head(), self.before)

    def test_the_agent_is_told_the_first_failing_line_and_how_to_fix_it(self):
        said = self.pushed.stderr
        self.assertIn(FAILING_LINE, said)
        self.assertIn("git commit --amend --no-edit", said)

    def test_the_refusal_record_names_the_check(self):
        refusal = self.ws.refusal()
        self.assertEqual(refusal.get("commit"), self.merge)
        self.assertEqual(refusal.get("rule"), conflict_round_check.RULE_CHECK)
        self.assertEqual(refusal.get("first_line"), FAILING_LINE)

    def test_the_command_ran_once(self):
        self.assertEqual(self.ws.runs(), 1)

    def test_the_report_posts_one_refusal_line_with_the_failing_line(self):
        comments = self.ws.run_report(local_work=True)
        self.assert_one_refusal_line(comments)
        self.assertEqual([c for c in comments if ROUND_MARKER in c], [])


# --------------------------------------------------------------------------
# 2. the usual refused round: hook, then Push rescue, then Report
# --------------------------------------------------------------------------
class TheUsualRefusedRoundEndToEnd(_Case):

    def setUp(self):
        super().setUp()
        self.merge = self.ws.merge(broken=True)
        self.assertNotEqual(self.ws.push().returncode, 0)
        # The agent stopped with its refused merge on the local branch.
        self.assertEqual(self.ws.sha(f"refs/heads/{BRANCH}"), self.merge)
        self.rescued = self.ws.run_rescue()

    def test_the_rescue_exits_clean_and_says_refused(self):
        self.assertEqual(self.rescued.returncode, 0,
                         self.rescued.stdout + self.rescued.stderr)
        outputs = self.ws.rescue_outputs()
        self.assertEqual(outputs.get("refused"), "true", outputs)
        self.assertNotIn("patch", outputs)
        self.assertNotIn("patch=", self.ws.rescue_output.read_text())

    def test_nothing_is_pushed_and_no_patch_is_written(self):
        self.assertEqual(self.ws.remote_head(), self.before)
        self.assertEqual(list(self.ws.dir.glob("rescue-*.patch")), [])

    def test_the_declared_check_writes_the_record_again(self):
        """DRE-10750's guard allows the real merge and deletes the file; the
        declared check must write it back, or the Report has nothing."""
        refusal = self.ws.refusal()
        self.assertEqual(refusal.get("rule"), conflict_round_check.RULE_CHECK, refusal)
        self.assertEqual(refusal.get("first_line"), FAILING_LINE)
        self.assertEqual(refusal.get("commit"), self.merge)

    def test_the_command_ran_once_across_the_hook_and_the_rescue(self):
        self.assertEqual(self.ws.runs(), 1)

    def test_the_report_posts_one_refusal_line_with_the_failing_line(self):
        self.assert_one_refusal_line(self.ws.run_report(local_work=True))

    def test_the_report_job_log_line_names_both_causes(self):
        """The job log's route line is read by an operator; a declared-check
        refusal must not be reported as a non-merge (DRE-10810)."""
        self.ws.run_report(local_work=True)
        lines = [line for line in self.ws.report_stdout.splitlines()
                 if line.startswith("fix route: refused")]
        self.assertEqual(len(lines), 1, self.ws.report_stdout)
        _names_both_causes(self, lines[0])
        self.assertNotIn("is not a merge with its base", lines[0])


# --------------------------------------------------------------------------
# 3. Push rescue with the agent's leftovers
# --------------------------------------------------------------------------
class PushRescueWithTheAgentsLeftovers(_Case):

    def setUp(self):
        super().setUp()
        self.merge = self.ws.merge(broken=True)
        self.assertNotEqual(self.ws.push().returncode, 0)
        # The agent wandered off: HEAD detached at the round's start, and a
        # tracked file edited but not committed.
        self.ws.git("checkout", "-q", "--detach", self.ws.start)
        self.ws.write("src/feature.ts", "export const feature = 2;\n", add=False)

    def _assert_refused_by_the_check(self):
        rescued = self.ws.run_rescue()
        self.assertEqual(rescued.returncode, 0, rescued.stdout + rescued.stderr)
        self.assertEqual(self.ws.rescue_outputs().get("refused"), "true")
        refusal = self.ws.refusal()
        self.assertEqual(refusal.get("rule"), conflict_round_check.RULE_CHECK, refusal)
        self.assertNotEqual(refusal.get("rule"),
                            conflict_round_check.RULE_NOT_CHECKED_OUT)
        self.assertEqual(self.ws.remote_head(), self.before)

    def test_it_still_refuses_with_the_check_rule(self):
        self._assert_refused_by_the_check()

    def test_with_no_remembered_verdict_it_checks_out_and_puts_things_back(self):
        os.remove(conflict_round_check.verdicts_path(str(self.ws.work)))
        self._assert_refused_by_the_check()
        self.assertEqual(self.ws.runs(), 2)
        self.assertEqual(self.ws.sha("HEAD"), self.ws.start)
        self.assertEqual((self.ws.work / "src/feature.ts").read_text(),
                         "export const feature = 2;\n")


# --------------------------------------------------------------------------
# 4. a passing result pushes as today
# --------------------------------------------------------------------------
class APassingResultPushesAsToday(_Case):

    def test_the_merge_reaches_the_remote_and_the_report_counts_the_round(self):
        merge = self.ws.merge(broken=False)
        pushed = self.ws.push()
        self.assertEqual(pushed.returncode, 0, pushed.stdout + pushed.stderr)
        self.assertEqual(self.ws.remote_head(), merge)
        self.assertEqual(self.ws.runs(), 1)
        comments = self.ws.run_report(local_work=False)
        self.assertEqual(len(comments), 1, comments)
        self.assertIn("🔀 Conflict resolution round 1 pushed", comments[0])


# --------------------------------------------------------------------------
# 5. a repo with no declared check is resolved as today
# --------------------------------------------------------------------------
class ARepoWithNoDeclaredCheck(_Case):
    DECLARED = False

    def test_a_broken_merge_reaches_the_remote_and_nothing_runs(self):
        merge = self.ws.merge(broken=True)
        pushed = self.ws.push()
        self.assertEqual(pushed.returncode, 0, pushed.stdout + pushed.stderr)
        self.assertEqual(self.ws.remote_head(), merge)
        self.assertFalse(self.ws.marker.exists())


# --------------------------------------------------------------------------
# 6. fix mode is unchanged
# --------------------------------------------------------------------------
class FixModeIsUnchanged(_Case):
    MODE = "fix"

    def test_the_fix_hook_does_not_name_the_check(self):
        self.assertNotIn("conflict_round_check.py", self.ws.hook_text())

    def test_an_ordinary_commit_pushes_as_before(self):
        self.ws.write("src/app.ts", "export const app = BROKEN;\n")
        self.ws.git("commit", "-qm", "fix(DRE-315): answer the review")
        commit = self.ws.sha("HEAD")
        pushed = self.ws.push()
        self.assertEqual(pushed.returncode, 0, pushed.stdout + pushed.stderr)
        self.assertEqual(self.ws.remote_head(), commit)
        self.assertFalse(self.ws.marker.exists())


class TheChecksSitInOrder(_Case):

    def test_the_hook_runs_the_merge_guard_then_the_check_then_the_stranded_guard(self):
        text = self.ws.hook_text()
        self.assertLess(text.index("conflict_push_guard.py"),
                        text.index("conflict_round_check.py"))
        self.assertLess(text.index("conflict_round_check.py"),
                        text.index("stranded_fix.py"))

    def test_the_rescue_runs_the_merge_guard_then_the_check_then_the_rescue(self):
        run = merge_guard._step(RESCUE_STEP)["run"]
        self.assertLess(run.index("conflict_push_guard.py"),
                        run.index("conflict_round_check.py"))
        # The delivering call is the last one. DRE-10641's guard-failed branch
        # calls it earlier only to keep a patch, with no credential to push.
        self.assertLess(run.index("conflict_round_check.py"),
                        run.rindex("push_rescue.py"))
        for earlier in run[:run.rindex("push_rescue.py")].split("\n"):
            if "push_rescue.py" in earlier and not earlier.lstrip().startswith("#"):
                self.assertIn("PUSH_TOKEN= PUSH_TOKEN_RETRY= ", earlier)


# --------------------------------------------------------------------------
# 7. the budget: a check refusal spends no round, and the hold names both
# --------------------------------------------------------------------------
def _rest(body):
    return {"user": {"login": WORKER, "type": "Bot"}, "body": body}


def _round(n):
    return _rest(f"🔀 Conflict resolution round {n} pushed — CI and critic review re-running.")


def _check_refusal(n):
    record = conflict_round_check.refusal_record(
        "3de909c3" + "0" * 32, conflict_round_check.RULE_CHECK, FAILING_LINE,
        "main", "a" * 40, seconds=12, exit_code=2)
    return _rest(conflict_push_guard.compose_line(record, n))


def _merge_refusal(n):
    return _rest(f"⛔ Conflict round {n} refused: commit `8df0b8a2` is an ordinary "
                 "commit, not a merge with `main`, so it was not pushed.")


def _names_both_causes(test, text):
    test.assertIn("not a real merge", text)
    test.assertIn("declared check", text)
    test.assertNotIn(OLD_HOLD_WORDS, text)


class ACheckRefusalSpendsNoRound(unittest.TestCase):

    def test_two_rounds_and_a_check_refusal_run_attempt_three(self):
        rounds = [_round(1), _round(2)]
        without = fix_budget.decide(rounds, WORKER, mode="conflict", pr=PR)
        out = fix_budget.decide(rounds + [_check_refusal(3)], WORKER,
                                mode="conflict", pr=PR)
        self.assertEqual(out.action, "run")
        self.assertEqual(out.attempt, 3)
        self.assertEqual((out.action, out.attempt), (without.action, without.attempt))

    def test_a_check_refusal_and_a_merge_refusal_hold(self):
        thread = [_check_refusal(1), _merge_refusal(1)]
        out = fix_budget.decide(thread, WORKER, mode="conflict", pr=PR)
        self.assertEqual(out.action, "hold")
        self.assertEqual(out.stopped_by, "refused")
        self.assertIn("STOPPED_BY=refused", out.env())
        _names_both_causes(self, out.summary)

    def test_the_pull_request_hold_names_both_causes(self):
        thread = [resolve.rest(WORKER, _check_refusal(1)["body"]),
                  resolve.rest(WORKER, _merge_refusal(1)["body"])]
        run = resolve._run(thread, merge_state="DIRTY")
        self.assertEqual(run["outputs"]["stopped_by"], "refused")
        self.assertEqual(len(run["posted"]), 1, run["posted"])
        first = run["posted"][0].splitlines()[0]
        self.assertTrue(first.startswith("🛑 Conflict rounds refused"), first)
        _names_both_causes(self, first)

    def test_the_card_note_names_both_causes(self):
        steps = [s for s in merge_guard._steps() if isinstance(s, dict) and s.get("run")
                 and "STOPPED_BY" in str(s.get("env") or {})
                 and "Five conflict-resolution rounds" in s["run"]]
        self.assertEqual(len(steps), 1)
        with tempfile.TemporaryDirectory() as td:
            log = Path(td) / "linear.log"
            scripts = Path(td) / ".bureau-pipeline" / "scripts"
            scripts.mkdir(parents=True)
            (scripts / "linear_ops.py").write_text(
                "import json, sys\n"
                f"open({str(log)!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n")
            body = merge_guard._substitute(steps[0]["run"], {
                "steps.pr.outputs.mode": "conflict",
                "steps.pr.outputs.card": "DRE-315"})
            done = subprocess.run(["bash", "-c", body], cwd=td, capture_output=True,
                                  text=True, env={**os.environ, "STOPPED_BY": "refused"})
            self.assertEqual(done.returncode, 0, done.stderr)
            note = json.loads(log.read_text().splitlines()[0])[-1]
        _names_both_causes(self, note)

    def test_the_registry_rows_name_both_causes(self):
        acts = json.loads(ACTS.read_text(encoding="utf-8"))
        rows = []

        def walk(node):
            if isinstance(node, dict):
                if node.get("anchor") in ("🛑 Conflict rounds refused", "fix route: refused"):
                    rows.append(node)
                for value in node.values():
                    walk(value)
            elif isinstance(node, list):
                for value in node:
                    walk(value)
        walk(acts)
        self.assertEqual(len(rows), 2, rows)
        for row in rows:
            self.assertIn("declared check", row["means"])
            self.assertNotIn("non-merges", row["means"])


# --------------------------------------------------------------------------
# 8. the agent is told
# --------------------------------------------------------------------------
def _declared_check_rule() -> str:
    """The sentence `DECLARED_CHECK_RULE` holds, as the shell expands it for
    a pull request whose base is main."""
    found = re.search(r'^\s*DECLARED_CHECK_RULE="([^"]*)"\s*$',
                      RESOLVE.read_text(encoding="utf-8"), re.M)
    assert found, "resolve_fix_pr.sh sets no DECLARED_CHECK_RULE on a line of its own"
    return found.group(1).replace("$MERGE_FROM", "main").replace("${MERGE_FROM}", "main")


class TheConflictInstructionNamesTheCheck(unittest.TestCase):

    def test_the_conflict_line_carries_the_rule_after_the_guard_sentence(self):
        escalation = resolve._run([], merge_state="DIRTY")["outputs"]["escalation"]
        self.assertIn("timeout: 600000", escalation)
        self.assertIn("git commit --amend --no-edit", escalation)
        rule = _declared_check_rule()
        guard = "no later commit can clear."
        self.assertIn(rule, escalation)
        self.assertLess(escalation.index(guard), escalation.index(rule))
        self.assertTrue(escalation.endswith(f"{rule} Nothing else."), escalation[-400:])

    def test_the_echo_line_gains_only_the_variable(self):
        text = RESOLVE.read_text(encoding="utf-8")
        line = [ln for ln in text.splitlines()
                if ln.lstrip().startswith('echo "escalation=MODE: merge-conflict')]
        self.assertEqual(len(line), 1)
        self.assertTrue(line[0].rstrip().endswith('${DECLARED_CHECK_RULE} Nothing else."'),
                        line[0][-200:])

    def test_the_fix_mode_line_carries_neither(self):
        run = resolve._run([])
        self.assertNotEqual(run["outputs"].get("mode"), "conflict")
        escalation = run["outputs"].get("escalation", "")
        self.assertNotIn("timeout: 600000", escalation)
        self.assertNotIn("git commit --amend --no-edit", escalation)


if __name__ == "__main__":
    unittest.main()
