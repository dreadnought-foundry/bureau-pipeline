"""A push that kept one whole side of a declared file is refused, and nothing re-delivers it (DRE-10641).

THE FAULT. DeltaSolv PR #193 and PR #194 (2026-12-13): the fix agent's
conflict rounds settled design files by taking one whole side, and the
designer repaired every loss by hand. DRE-10607's `conflict_paths.py guard`
reads the commits about to be pushed and fails on a merge that kept one whole
side of a declared file, but nothing ran it.

FIX UNDER TEST.

1. The pre-push hook the `Refuse a push onto a merged pull request` step
   writes runs `conflict_paths.py guard --base <commit>`, in both modes, on
   the base commit the step recorded before the agent starts (DRE-12797;
   section 7 below). Git's pre-push stdin is captured once and handed to every guard,
   and the push fails when any one refuses.
2. `Push rescue` asks the same guard about the one push it would make, and
   on a refusal writes `conflict_refused=<the guard's first refusal line>`,
   pushes nothing and writes no patch.
3. `report_fix_result.sh` reads `RESCUE_CONFLICT_REFUSED` ahead of its
   `committed` route: one pull request comment opening the mode's own
   attempt marker, quoting the guard, and naming no credential.
4. That comment spends the mode's attempt, so repeated refusals end at the
   mode's budget.
5. `Push rescue` asks the guard about the revision it delivers,
   `refs/heads/<branch>`, never `HEAD`: the agent often stops with `HEAD`
   detached at the round's start, and the guard read off `HEAD` then sees no
   merge at all.
6. A guard that dies without a `guard refused` line is no verdict on the
   merge: the rescue writes `guard_failed=<its last line>` instead, still
   pushes nothing, and the Report says the guard failed, never that the merge
   kept one whole side. Unlike a refusal it keeps the round's work: the
   rescue writes the patch with no credential in hand, so the artifact is
   uploaded and the Report names it (DRE-3098).

Run: python3 -m pytest tests/test_agent_fix_conflict_guard.py -v
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import fix_budget  # noqa: E402
import fix_handoff  # noqa: E402
import test_fix_committed_not_pushed as cnp  # noqa: E402
from test_act_emission_scenario import _checkout, _report_env  # noqa: E402

AGENT_FIX = ROOT / ".github" / "workflows" / "agent-fix.yml"
HOOK_STEP = "Refuse a push onto a merged pull request"
RESCUE_STEP = "Push rescue"
REPORT_STEP = "Report"
WORKER = "agent-bureau-bot[bot]"
BRANCH = "agent/DRE-193-deltasolv-tabs"
REPO = "dreadnought-foundry/deltasolv"
PR = 193
CARD = "DRE-193"
DESIGN = "design/app.pen"
DECLARATION = {"design_sources": ["design/"], "generated": []}
GUARD_PREFIX = "conflict-paths: guard refused "
GUARD_LINE = (f"conflict-paths: guard refused 8df0b8a2 — {DESIGN}: "
              "no record of the declared merge")
CONFLICT_OPENING = "🔀 Conflict resolution round 2 refused by the declared-file guard"
FIX_OPENING = "🔧 Fix attempt 2 refused by the declared-file guard"
GUARD_CRASH = "RuntimeError: the guard broke"
CONFLICT_FAILED_OPENING = "🔀 Conflict resolution round 2 stopped: the declared-file guard failed"
FIX_FAILED_OPENING = "🔧 Fix attempt 2 stopped: the declared-file guard failed"

#: Stands in for a `conflict_paths.py guard` that dies on an uncaught
#: exception: a traceback on stderr and no `guard refused` line.
CRASHING_GUARD = r'''#!/usr/bin/env python3
import sys
sys.stdin.read()
raise RuntimeError("the guard broke")
'''

#: Stands in for `stranded_fix.py guard`: records the stdin it was handed and
#: refuses when the test says so.
STRANDED_STUB = r'''#!/usr/bin/env python3
import json, os, sys
data = sys.stdin.read()
open(os.environ["STRANDED_LOG"], "a").write(json.dumps({"argv": sys.argv[1:], "stdin": data}) + "\n")
if os.environ.get("STRANDED_REFUSE") == "1":
    print("stranded stub: refused", file=sys.stderr)
    sys.exit(1)
sys.exit(0)
'''

#: Stands in for `push_rescue.py`: records every call and pushes nothing.
PUSH_RESCUE_STUB = r'''#!/usr/bin/env python3
import json, os, sys
open(os.environ["PUSH_RESCUE_LOG"], "a").write(json.dumps(sys.argv[1:]) + "\n")
print("local_work=true")
sys.exit(0)
'''


def _steps() -> list:
    return yaml.safe_load(AGENT_FIX.read_text(encoding="utf-8"))["jobs"]["fix"]["steps"]


def _step(name: str) -> dict:
    found = [s for s in _steps() if isinstance(s, dict) and s.get("name") == name]
    assert len(found) == 1, f"agent-fix.yml has {len(found)} steps named {name!r}"
    return found[0]


def _substitute(text: str, values: dict) -> str:
    def repl(m):
        key = m.group(1).strip()
        assert key in values, f"harness has no value for ${{{{ {key} }}}}"
        return values[key]
    out = re.sub(r"\$\{\{([^}]*)\}\}", repl, str(text))
    assert "${{" not in out
    return out


def _run_git(cwd, *args, env=None, check=True):
    return subprocess.run(["git", "-c", "commit.gpgsign=false", *args],  # nosec B603 B607
                          cwd=str(cwd), env=env, capture_output=True, text=True,
                          check=check)


# --------------------------------------------------------------------------
# the scratch repository: a bare origin, a pull request branch, a base that
# moved, and a `.bureau-pipeline` holding the real guards
# --------------------------------------------------------------------------
class _Scratch:

    def __init__(self, stack, *, declared=True, main_touches_design=True):
        self.dir = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.origin = self.dir / "origin.git"
        self.work = self.dir / "work"
        self.output = self.dir / "github_output"
        self.output.write_text("")
        self.stranded_log = self.dir / "stranded.jsonl"
        self.rescue_log = self.dir / "push_rescue.jsonl"
        self.refuse_stranded = False
        _run_git(self.dir, "init", "--bare", "-q", "-b", "main", str(self.origin))
        _run_git(self.dir, "init", "-q", "-b", "main", str(self.work))
        self.git("config", "user.email", "bot@example.invalid")
        self.git("config", "user.name", "bureau bot")
        if declared:
            self.write(".github/bureau/conflict-paths.json", json.dumps(DECLARATION))
        self.write(DESIGN, '{"children": [{"id": "tab", "name": "Tabs"}]}\n')
        self.write("app.py", "value = 1\n")
        self.git("commit", "-qm", "base")
        self.git("remote", "add", "origin", str(self.origin))
        self.git("push", "-q", "origin", "main")
        # The pull request's own drawing change, already on GitHub.
        self.git("checkout", "-qb", BRANCH)
        self.write(DESIGN, '{"children": [{"id": "tab", "name": "Tabs", "icon": "branch"}]}\n')
        self.git("commit", "-qm", "design: the branch's icon order")
        self.git("push", "-q", "origin", BRANCH)
        # The base moves under the branch.
        if main_touches_design:
            self.main_moves(DESIGN, '{"children": [{"id": "tab", "name": "Tabs", "mark": "base"}]}\n')
        else:
            self.main_moves("other.py", "other = 1\n")
        self.git("fetch", "-q", "origin")
        self.start = self.sha("HEAD")
        scripts = self.work / ".bureau-pipeline" / "scripts"
        scripts.mkdir(parents=True)
        for name in ("conflict_paths.py", "conflict_push_guard.py", "conflict_round_check.py"):
            shutil.copy(SCRIPTS / name, scripts / name)
        (scripts / "stranded_fix.py").write_text(STRANDED_STUB)
        (scripts / "push_rescue.py").write_text(PUSH_RESCUE_STUB)
        with open(self.work / ".git" / "info" / "exclude", "a") as fh:
            fh.write(".bureau-pipeline/\n")

    def env(self) -> dict:
        env = {**os.environ, "RUNNER_TEMP": str(self.dir),
               "GITHUB_OUTPUT": str(self.output),
               "STRANDED_LOG": str(self.stranded_log),
               "PUSH_RESCUE_LOG": str(self.rescue_log)}
        env["STRANDED_REFUSE"] = "1" if self.refuse_stranded else "0"
        return env

    def git(self, *args, check=True):
        return _run_git(self.work, *args, env=self.env(), check=check)

    def sha(self, ref: str) -> str:
        return self.git("rev-parse", ref).stdout.strip()

    def write(self, path: str, text: str):
        full = self.work / path
        full.parent.mkdir(parents=True, exist_ok=True)
        full.write_text(text)
        self.git("add", path)

    def main_moves(self, path: str, text: str):
        """Another pull request merges into main on GitHub."""
        other = self.dir / "other"
        _run_git(self.dir, "clone", "-q", str(self.origin), str(other))
        (other / path).parent.mkdir(parents=True, exist_ok=True)
        (other / path).write_text(text)
        _run_git(other, "add", path)
        _run_git(other, "-c", "user.email=o@example.invalid", "-c", "user.name=other",
                 "commit", "-qm", f"main: {path}")
        _run_git(other, "push", "-q", "origin", "main")

    # ---- the hook -------------------------------------------------------
    def install_hook(self, mode: str):
        step = _step(HOOK_STEP)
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
               **{k: _substitute(v, values) for k, v in (step.get("env") or {}).items()}}
        done = subprocess.run(["bash", "-e", "-c", _substitute(step["run"], {})],  # nosec B603 B607
                              cwd=str(self.work), env=env, capture_output=True, text=True)
        assert done.returncode == 0, done.stdout + done.stderr
        self.mode = mode

    def hook_text(self) -> str:
        hooks = self.git("rev-parse", "--git-path", "hooks").stdout.strip()
        return (self.work / hooks / "pre-push").read_text()

    def push(self):
        return self.git("push", "origin", BRANCH, check=False)

    def remote_head(self) -> str:
        return _run_git(self.dir, "--git-dir", str(self.origin), "rev-parse",
                        f"refs/heads/{BRANCH}").stdout.strip()

    def stranded_calls(self) -> list:
        if not self.stranded_log.exists():
            return []
        return [json.loads(l) for l in self.stranded_log.read_text().splitlines()]

    # ---- what the agent does --------------------------------------------
    def whole_side_merge(self) -> str:
        """The DeltaSolv shape: merge the base, then settle the drawing both
        sides changed by taking the base's whole copy."""
        merged = self.git("merge", "-q", "--no-edit", "origin/main", check=False)
        assert merged.returncode != 0, "the fixture's drawing did not conflict"
        self.git("checkout", "--theirs", "--", DESIGN)
        self.git("add", DESIGN)
        self.git("commit", "-q", "--no-edit")
        assert len(self.sha("HEAD^@").split()) == 2
        return self.sha("HEAD")

    def clean_commit(self) -> str:
        self.write("app.py", "value = 2\n")
        self.git("commit", "-qm", "fix: answer the review")
        return self.sha("HEAD")

    def clean_merge(self) -> str:
        self.git("merge", "-q", "--no-edit", "origin/main")
        assert len(self.sha("HEAD^@").split()) == 2
        return self.sha("HEAD")

    def crash_the_guard(self):
        (self.work / ".bureau-pipeline" / "scripts" / "conflict_paths.py").write_text(CRASHING_GUARD)

    def detach_at_the_start(self):
        """What the agent often leaves behind: `HEAD` detached at the round's
        starting commit while the branch holds its merge."""
        self.git("checkout", "--quiet", "--detach", self.start)
        assert self.sha("HEAD") == self.start
        assert self.sha(f"refs/heads/{BRANCH}") != self.start

    # ---- the rescue -----------------------------------------------------
    def run_rescue(self):
        step = _step(RESCUE_STEP)
        base_commit = self.outputs().get("base_commit", "")
        self.output.write_text("")
        values = {
            "steps.pushtoken.outputs.token": "fresh-token",
            "steps.pushtoken2.outputs.token": "retry-token",
            "steps.pr.outputs.card": CARD,
            "github.repository": REPO,
            "steps.pr.outputs.head_sha": self.start,
            "steps.pr.outputs.branch": BRANCH,
            "steps.pr.outputs.number": str(PR),
            "steps.pr.outputs.mode": self.mode,
            "steps.pr.outputs.base_ref": "main",
            "steps.pushguard.outputs.base_commit": base_commit,
        }
        env = {**self.env(),
               **{k: _substitute(v, values) for k, v in (step.get("env") or {}).items()}}
        return subprocess.run(["bash", "-e", "-c", _substitute(step["run"], values)],  # nosec B603 B607
                              cwd=str(self.work), env=env, capture_output=True, text=True)

    def outputs(self) -> dict:
        return dict(line.split("=", 1) for line in self.output.read_text().splitlines()
                    if "=" in line)

    def output_lines(self) -> list:
        return self.output.read_text().splitlines()

    def rescue_calls(self) -> list:
        if not self.rescue_log.exists():
            return []
        return [json.loads(l) for l in self.rescue_log.read_text().splitlines()]


class _Case(unittest.TestCase):
    MODE = "fix"
    DECLARED = True
    MAIN_TOUCHES_DESIGN = True

    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.ws = _Scratch(stack, declared=self.DECLARED,
                           main_touches_design=self.MAIN_TOUCHES_DESIGN)
        self.ws.install_hook(self.MODE)
        self.before = self.ws.remote_head()

    def assert_refused_by_the_guard(self, pushed, commit):
        self.assertNotEqual(pushed.returncode, 0, pushed.stdout + pushed.stderr)
        self.assertEqual(self.ws.remote_head(), self.before,
                         "the refused merge reached the remote branch")
        self.assertIn(f"{GUARD_PREFIX}{commit[:8]} — {DESIGN}: ", pushed.stderr)

    def assert_pushed(self, pushed, commit):
        self.assertEqual(pushed.returncode, 0, pushed.stdout + pushed.stderr)
        self.assertEqual(self.ws.remote_head(), commit)


# --------------------------------------------------------------------------
# 1. the hook runs the guard
# --------------------------------------------------------------------------
class TheHookRunsTheDeclaredFileGuard(unittest.TestCase):

    def _hook(self, mode):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        ws = _Scratch(stack)
        ws.install_hook(mode)
        return ws.hook_text()

    def test_both_modes_run_it_against_the_base(self):
        for mode in ("fix", "conflict"):
            with self.subTest(mode=mode):
                text = self._hook(mode)
                self.assertRegex(
                    text, r"conflict_paths\.py'? guard --base '[0-9a-f]{40}'",
                    "the pre-push hook does not run conflict_paths.py guard "
                    "--base <the recorded commit>")

    def test_stdin_is_read_once_and_every_guard_reads_the_capture(self):
        for mode in ("fix", "conflict"):
            with self.subTest(mode=mode):
                text = self._hook(mode)
                self.assertEqual(text.count('cat > "$PUSHED"'), 1, text)
                for line in text.splitlines():
                    if ".py" in line and "python3" in line:
                        self.assertIn('< "$PUSHED"', line, line)

    def test_the_conflict_hook_keeps_the_merge_guard_first(self):
        text = self._hook("conflict")
        self.assertLess(text.index("conflict_push_guard.py"), text.index("conflict_paths.py"))
        self.assertLess(text.index("conflict_paths.py"), text.index("stranded_fix.py"))

    def test_the_cheap_declared_file_guard_runs_before_the_declared_check(self):
        """Both call sites ask in one order — merge guard, declared-file
        guard, declared check — so a one-sided merge is refused by the local,
        token-free guard before a run of the declared check is spent, and the
        same push is reported under the same refusal wherever it is caught."""
        text = self._hook("conflict")
        self.assertLess(text.index("conflict_paths.py"), text.index("conflict_round_check.py"))
        rescue = str(_step(RESCUE_STEP)["run"])
        order = [rescue.index(name) for name in
                 ("conflict_push_guard.py", "conflict_paths.py", "conflict_round_check.py")]
        self.assertEqual(order, sorted(order), "Push rescue asks in another order")


class AFixRoundsWholeSideMergeIsRefused(_Case):
    MODE = "fix"

    def test_the_push_is_refused_and_the_remote_is_unchanged(self):
        merge = self.ws.whole_side_merge()
        self.assert_refused_by_the_guard(self.ws.push(), merge)

    def test_a_clean_commit_is_pushed(self):
        commit = self.ws.clean_commit()
        self.assert_pushed(self.ws.push(), commit)
        calls = self.ws.stranded_calls()
        self.assertEqual(len(calls), 1, calls)
        self.assertIn(commit, calls[0]["stdin"])

    def test_the_stranded_guard_still_refuses_with_the_same_stdin(self):
        commit = self.ws.clean_commit()
        self.ws.refuse_stranded = True
        pushed = self.ws.push()
        self.assertNotEqual(pushed.returncode, 0, pushed.stdout + pushed.stderr)
        self.assertEqual(self.ws.remote_head(), self.before)
        calls = self.ws.stranded_calls()
        self.assertEqual(len(calls), 1, calls)
        self.assertEqual(calls[0]["argv"][:1], ["guard"])
        self.assertEqual(calls[0]["stdin"].split(),
                         [f"refs/heads/{BRANCH}", commit,
                          f"refs/heads/{BRANCH}", self.before])


class AConflictRoundsWholeSideMergeIsRefused(_Case):
    """A real merge with the base, so `conflict_push_guard` lets it by: the
    declared-file guard is the one that refuses."""
    MODE = "conflict"

    def test_the_push_is_refused_and_the_remote_is_unchanged(self):
        merge = self.ws.whole_side_merge()
        pushed = self.ws.push()
        self.assert_refused_by_the_guard(pushed, merge)
        self.assertEqual(self.ws.stranded_calls(), [],
                         "the stranded guard ran after a refusal")


class AConflictRoundsCleanMergeIsPushed(_Case):
    MODE = "conflict"
    MAIN_TOUCHES_DESIGN = False

    def test_a_merge_touching_no_declared_file(self):
        merge = self.ws.clean_merge()
        self.assert_pushed(self.ws.push(), merge)
        self.assertEqual(len(self.ws.stranded_calls()), 1)


class ARepoWithNoDeclarationPushesAsToday(_Case):
    MODE = "fix"
    DECLARED = False

    def test_even_a_whole_side_merge_is_pushed(self):
        merge = self.ws.whole_side_merge()
        self.assert_pushed(self.ws.push(), merge)


# --------------------------------------------------------------------------
# 2. the rescue does not push a refused merge again
# --------------------------------------------------------------------------
class _RescueCase(_Case):

    def rescue(self):
        done = self.ws.run_rescue()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return done

    def assert_refused_and_kept_nothing(self, merge):
        pushed = self.ws.push()
        self.assertNotEqual(pushed.returncode, 0)
        self.rescue()
        refused = [l for l in self.ws.output_lines() if l.startswith("conflict_refused=")]
        self.assertEqual(len(refused), 1, self.ws.output_lines())
        self.assertTrue(refused[0].startswith(f"conflict_refused={GUARD_PREFIX}{merge[:8]} — "),
                        refused[0])
        self.assertIn(DESIGN, refused[0])
        self.assertEqual(self.ws.rescue_calls(), [], "push_rescue.py ran on a refused merge")
        self.assertFalse([l for l in self.ws.output_lines() if l.startswith("patch=")])
        self.assertEqual(self.ws.remote_head(), self.before)
        self.assertEqual(list(self.ws.dir.glob("rescue-*.patch")), [])

    def assert_rescued_as_today(self):
        self.rescue()
        self.assertNotIn("conflict_refused", self.ws.outputs())
        self.assertEqual(self.ws.rescue_calls(), [[
            "rescue", "--card", CARD, "--repo", REPO, "--base", self.ws.start,
            "--branch", BRANCH, "--existing-pr", str(PR),
            "--patch", str(self.ws.dir / f"rescue-{CARD}.patch")]])


class TheConflictRescueKeepsNothingOfARefusedMerge(_RescueCase):
    MODE = "conflict"

    def test_a_whole_side_merge(self):
        self.assert_refused_and_kept_nothing(self.ws.whole_side_merge())


class TheFixRescueKeepsNothingOfARefusedMerge(_RescueCase):
    MODE = "fix"

    def test_a_whole_side_merge(self):
        self.assert_refused_and_kept_nothing(self.ws.whole_side_merge())

    def test_a_clean_commit_is_rescued_as_today(self):
        self.ws.clean_commit()
        self.assert_rescued_as_today()


class TheRescueReadsTheBranchItDeliversNotHead(_RescueCase):
    """`push_rescue.py` pushes `<branch>:refs/heads/<branch>`, so the guard is
    asked about that revision. With `HEAD` detached at the round's start the
    range read off `HEAD` is empty, and the one-sided merge went on to
    `push_rescue.py` and into a patch."""

    def _detached(self, mode):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.ws = _Scratch(stack)
        self.ws.install_hook(mode)
        self.before = self.ws.remote_head()
        merge = self.ws.whole_side_merge()
        self.assertNotEqual(self.ws.push().returncode, 0)
        self.ws.detach_at_the_start()
        self.rescue()
        refused = [l for l in self.ws.output_lines() if l.startswith("conflict_refused=")]
        self.assertEqual(len(refused), 1, self.ws.output_lines())
        self.assertTrue(refused[0].startswith(f"conflict_refused={GUARD_PREFIX}{merge[:8]} — "),
                        refused[0])
        self.assertEqual(self.ws.rescue_calls(), [], "push_rescue.py ran on a refused merge")
        self.assertEqual(self.ws.remote_head(), self.before)

    def test_fix_mode(self):
        self._detached("fix")

    def test_conflict_mode(self):
        self._detached("conflict")


#: Stands in for `push_rescue.py` where the test needs what the real one
#: writes: records the call and the credentials it was handed, then runs the
#: real script beside it.
PUSH_RESCUE_RECORDER = r'''#!/usr/bin/env python3
import json, os, runpy, sys
open(os.environ["PUSH_RESCUE_LOG"], "a").write(json.dumps({
    "argv": sys.argv[1:],
    "tokens": [os.environ.get("PUSH_TOKEN", ""), os.environ.get("PUSH_TOKEN_RETRY", "")],
}) + "\n")
here = os.path.dirname(os.path.abspath(__file__))
sys.argv[0] = os.path.join(here, "push_rescue_real.py")
runpy.run_path(sys.argv[0], run_name="__main__")
'''


class AGuardThatDiesIsNoVerdictOnTheMerge(_RescueCase):
    """A guard that exits non-zero with no `guard refused` line has judged
    nothing: the rescue says it failed, never that the merge was one-sided,
    pushes nothing — and, unlike a refusal, keeps the round's work as a patch,
    because unjudged work is not the one-sided copy a refusal withholds
    (DRE-3098: the runner is never the last copy)."""

    def _crashed(self, mode, work):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.ws = _Scratch(stack, main_touches_design=False)
        self.ws.install_hook(mode)
        self.before = self.ws.remote_head()
        commit = work(self.ws)
        scripts = self.ws.work / ".bureau-pipeline" / "scripts"
        shutil.copy(SCRIPTS / "push_rescue.py", scripts / "push_rescue_real.py")
        (scripts / "push_rescue.py").write_text(PUSH_RESCUE_RECORDER)
        self.ws.crash_the_guard()
        self.assertNotEqual(self.ws.push().returncode, 0, "the hook let an unjudged push through")
        done = self.rescue()
        lines = self.ws.output_lines()
        self.assertFalse([l for l in lines if l.startswith("conflict_refused=")], lines)
        failed = [l for l in lines if l.startswith("guard_failed=")]
        self.assertEqual(failed, [f"guard_failed={GUARD_CRASH}"], lines)
        self.assertIn("failed", done.stdout)
        self.assertNotIn("refused this run's merge", done.stdout)
        # Nothing reached the remote: the rescue was handed no credential.
        self.assertEqual(self.ws.remote_head(), self.before,
                         "an unjudged commit reached the remote branch")
        calls = self.ws.rescue_calls()
        self.assertEqual(len(calls), 1, calls)
        self.assertEqual(calls[0]["tokens"], ["", ""],
                         "push_rescue.py was handed a credential past a guard that died")
        self.assertEqual(calls[0]["argv"][:1], ["rescue"])
        for flag, value in (("--branch", BRANCH), ("--existing-pr", str(PR)),
                            ("--base", self.ws.start)):
            self.assertEqual(calls[0]["argv"][calls[0]["argv"].index(flag) + 1], value)
        # The round's work is kept: the patch is written and named for the upload.
        patch = self.ws.dir / f"rescue-{CARD}.patch"
        self.assertIn(f"patch={patch}", lines)
        self.assertTrue(patch.is_file() and patch.read_text().strip(), "no patch of the round's work")
        self.assertIn("pushed=false", lines)
        sidecar = self.ws.outputs().get("sidecar", "")
        self.assertTrue(sidecar and Path(sidecar).is_file(), lines)
        self.assertEqual(json.loads(Path(sidecar).read_text()).get("branch"), BRANCH)
        return commit

    def test_fix_mode(self):
        self._crashed("fix", lambda ws: ws.clean_commit())

    def test_conflict_mode(self):
        self._crashed("conflict", lambda ws: ws.clean_merge())

    def test_a_refusal_still_keeps_nothing_beside_it(self):
        """The distinction is the whole point: the same workspace shape, the
        guard alive and refusing, keeps nothing at all."""
        self.assert_refused_and_kept_nothing(self.ws.whole_side_merge())


class TheConflictRescueOfACleanMergeIsToday(_RescueCase):
    MODE = "conflict"
    MAIN_TOUCHES_DESIGN = False

    def test_a_merge_touching_no_declared_file(self):
        self.ws.clean_merge()
        self.assert_rescued_as_today()


class TheRescueStepSaysWhyItsHookIsNotItsGuard(unittest.TestCase):

    def test_the_report_reads_the_rescue_output(self):
        env = _step(REPORT_STEP).get("env") or {}
        self.assertEqual(env.get("RESCUE_CONFLICT_REFUSED"),
                         "${{ steps.rescue.outputs.conflict_refused }}")
        self.assertEqual(env.get("RESCUE_GUARD_FAILED"),
                         "${{ steps.rescue.outputs.guard_failed }}")

    def test_the_upload_is_gated_on_the_patch(self):
        self.assertIn("steps.rescue.outputs.patch != ''",
                      str(_step("Upload rescued work").get("if")))


# --------------------------------------------------------------------------
# 3. the report names the guard, never a credential
# --------------------------------------------------------------------------
_WRAPPER = '''#!/usr/bin/env python3
import json, os, runpy, sys
_HERE = os.path.dirname(os.path.abspath(__file__))
if __name__ == "__main__":
    open({log!r}, "a").write(json.dumps([{name!r}] + sys.argv[1:]) + "\\n")
    sys.path.insert(0, _HERE)
    runpy.run_path(os.path.join(_HERE, {real!r}), run_name="__main__")
else:
    sys.path.insert(0, _HERE)
    import importlib
    sys.modules[__name__] = importlib.import_module({module!r})
'''


def _wrap(scripts: str, name: str, log: str) -> None:
    """Records every command-line call of `name` and then runs the real one."""
    module = name[:-3] + "_real"
    os.rename(os.path.join(scripts, name), os.path.join(scripts, module + ".py"))
    with open(os.path.join(scripts, name), "w") as fh:
        fh.write(_WRAPPER.format(log=log, name=name, real=module + ".py", module=module))


class _Report:
    def __init__(self, result, script_calls):
        self.result = result
        self.script_calls = script_calls

    @property
    def comments(self):
        return self.result.comments


def _report(*, refused, mode="conflict", attempt="2", card=cnp.CARD,
            unset=False, guard_failed="", patch="") -> _Report:
    """The real report_fix_result.sh: the runner holds a commit beyond
    PRE_SHA, the pull request's head is still PRE_SHA, and the rescue wrote
    no patch."""
    for path in cnp.RECEIPT_PATHS:
        if os.path.exists(path):
            os.remove(path)
    with tempfile.TemporaryDirectory() as td:
        cnp._git(td, "init", "-q")
        cnp._git(td, "commit", "-q", "--allow-empty", "-m", "the round's start")
        pre = cnp._git(td, "rev-parse", "HEAD")
        cnp._git(td, "commit", "-q", "--allow-empty", "-m", "merge: kept one side")
        local = cnp._git(td, "rev-parse", "HEAD")
        base = _checkout(td)
        scripts = os.path.join(base, "scripts")
        linear_log = os.path.join(td, "linear.jsonl")
        with open(os.path.join(scripts, "linear_ops.py"), "w") as fh:
            fh.write(cnp.LINEAR_STUB.format(log=linear_log))
        with open(os.path.join(scripts, "hold.py"), "w") as fh:
            fh.write("#!/usr/bin/env python3\nimport json, sys\n"
                     f"open({linear_log!r}, 'a').write(json.dumps(['hold.py'] + sys.argv[1:]) + '\\n')\n")
        calls_log = os.path.join(td, "scripts.jsonl")
        for name in ("deliver_rescue.py", "fix_budget.py"):
            _wrap(scripts, name, calls_log)
        binary = os.path.join(td, "bin")
        os.makedirs(binary)
        with open(os.path.join(binary, "gh"), "w") as fh:
            fh.write(cnp.GH_STUB)
        os.chmod(os.path.join(binary, "gh"), 0o755)
        thread_file = os.path.join(td, "thread.json")
        with open(thread_file, "w", encoding="utf-8") as fh:
            json.dump([[]], fh)
        fix_handoff.open_handoff(td, cnp.REPO, cnp.PR, pre,
                                 legacy_dir=os.path.join(td, "legacy"))
        gh_log = os.path.join(td, "gh.jsonl")
        env = dict(os.environ, PATH=binary + os.pathsep + os.environ["PATH"],
                   CLASSIFICATION="", DISPATCH_TOKEN="the-workflow-token",
                   GH_LOG=gh_log, GH_HEAD=pre, GH_THREAD=thread_file, GH_STATE="OPEN",
                   **_report_env(td, mode))
        env.update(PRE_SHA=pre, ATTEMPT=attempt, CARD=card, RUN_ID=cnp.RUN_ID,
                   RUN_URL=cnp.RUN_URL, RESCUE_LOCAL_WORK="true", RESCUE_PUSHED="",
                   RESCUE_PATCH=patch, RESCUE_ARTIFACT=cnp.ARTIFACT,
                   RESCUE_PUSH_STATUS="", RESCUE_ERROR="",
                   RESCUE_TARGET_BRANCH=cnp.BRANCH,
                   RESCUE_CONFLICT_REFUSED=refused,
                   RESCUE_GUARD_FAILED=guard_failed)
        if unset:
            env.pop("RESCUE_CONFLICT_REFUSED")
            env.pop("RESCUE_GUARD_FAILED")
        proc = subprocess.run(["bash", cnp.SCRIPT], cwd=td, env=env,
                              capture_output=True, text=True, timeout=120)

        def lines(path):
            if not os.path.exists(path):
                return []
            with open(path, encoding="utf-8") as fh:
                return [json.loads(line) for line in fh.read().splitlines()]

        trailer = fix_handoff.attribution(td, cnp.REPO, cnp.PR, pre, card)
        result = cnp.Result(proc, lines(gh_log), lines(linear_log), trailer, pre, local)
        return _Report(result, lines(calls_log))


class TheReportNamesTheGuardInConflictMode(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.run_ = _report(refused=GUARD_LINE, mode="conflict")

    def test_it_exits_clean(self):
        proc = self.run_.result.proc
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_exactly_one_comment_opening_the_round_marker(self):
        self.assertEqual(len(self.run_.comments), 1, self.run_.comments)
        first = self.run_.comments[0].splitlines()[0]
        self.assertTrue(first.startswith(CONFLICT_OPENING), first)

    def test_it_quotes_the_guard_and_says_why_and_what_not_to_do(self):
        body = self.run_.comments[0]
        self.assertIn(GUARD_LINE, body)
        self.assertIn("one whole side", body)
        self.assertIn("nothing was pushed", body)
        self.assertIn("no copy", body)
        self.assertIn("on purpose", body)
        self.assertIn("must not be pushed by hand", body)
        self.assertIn("next conflict round merges", body)

    def test_it_names_no_credential_status_or_artifact(self):
        body = self.run_.comments[0]
        for word in ("credential", "HTTP", "artifact", "GitHub refused"):
            self.assertNotIn(word, body)
        self.assertNotIn("fix-run-committed-not-pushed", body)

    def test_it_ends_with_the_answers_line(self):
        self.assertTrue(self.run_.comments[0].rstrip().endswith(self.run_.result.trailer),
                        self.run_.comments[0])

    def test_it_delivers_and_counts_nothing_else(self):
        calls = self.run_.script_calls
        self.assertFalse([c for c in calls if c[0] == "deliver_rescue.py"], calls)
        self.assertFalse([c for c in calls if c[:2] == ["fix_budget.py", "committed-not-pushed"]],
                         calls)
        self.assertEqual(self.run_.result.dispatches, [])

    def test_one_plain_card_comment(self):
        notes = self.run_.result.card_notes
        self.assertEqual(len(notes), 1, self.run_.result.calls)
        self.assertEqual(notes[0][1], cnp.CARD)
        note = notes[0][-1]
        self.assertIn(f"PR #{cnp.PR}", note)
        self.assertIn("declared-file guard", note)
        self.assertIn("by hand", note)
        self.assertNotIn("\n", note.strip())

    def test_nothing_is_parked(self):
        self.assertEqual(self.run_.result.parks, [])


class TheReportNamesTheGuardInFixMode(unittest.TestCase):

    def test_the_fix_attempt_marker_opens_it(self):
        run = _report(refused=GUARD_LINE, mode="fix")
        self.assertEqual(run.result.proc.returncode, 0,
                         run.result.proc.stdout + run.result.proc.stderr)
        self.assertEqual(len(run.comments), 1, run.comments)
        first = run.comments[0].splitlines()[0]
        self.assertTrue(first.startswith(FIX_OPENING), first)
        self.assertIn(GUARD_LINE, run.comments[0])
        for word in ("credential", "HTTP", "artifact", "GitHub refused"):
            self.assertNotIn(word, run.comments[0])

    def test_a_pull_request_with_no_card_posts_no_card_note(self):
        run = _report(refused=GUARD_LINE, mode="fix", card="")
        self.assertEqual(len(run.comments), 1, run.comments)
        self.assertEqual(run.result.card_notes, [])


class TheReportSaysTheGuardFailedNotThatTheMergeWasOneSided(unittest.TestCase):

    def _run(self, mode, card=cnp.CARD):
        run = _report(refused="", guard_failed=GUARD_CRASH, mode=mode, card=card)
        self.assertEqual(run.result.proc.returncode, 0,
                         run.result.proc.stdout + run.result.proc.stderr)
        self.assertEqual(len(run.comments), 1, run.comments)
        return run

    def test_each_mode_opens_its_own_marker(self):
        for mode, opening in (("conflict", CONFLICT_FAILED_OPENING), ("fix", FIX_FAILED_OPENING)):
            with self.subTest(mode=mode):
                first = self._run(mode).comments[0].splitlines()[0]
                self.assertTrue(first.startswith(opening), first)

    def test_it_quotes_the_failure_and_claims_nothing_about_the_merge(self):
        body = self._run("conflict").comments[0]
        self.assertIn(GUARD_CRASH, body)
        self.assertIn("nothing was pushed", body)
        self.assertIn("could not judge", body)
        for claim in ("kept one whole side", "on purpose", "refused by the declared-file guard"):
            self.assertNotIn(claim, body)
        for word in ("credential", "HTTP", "artifact", "GitHub refused"):
            self.assertNotIn(word, body)
        self.assertTrue(body.rstrip().endswith(self._run("conflict").result.trailer), body)

    def test_it_delivers_and_parks_nothing(self):
        run = self._run("conflict")
        self.assertFalse([c for c in run.script_calls if c[0] == "deliver_rescue.py"],
                         run.script_calls)
        self.assertFalse([c for c in run.script_calls
                          if c[:2] == ["fix_budget.py", "committed-not-pushed"]], run.script_calls)
        self.assertEqual(run.result.dispatches, [])
        self.assertEqual(run.result.parks, [])

    def test_one_plain_card_note_that_makes_no_claim_about_the_merge(self):
        notes = self._run("fix").result.card_notes
        self.assertEqual(len(notes), 1, notes)
        note = notes[0][-1]
        self.assertIn(f"PR #{cnp.PR}", note)
        self.assertIn("declared-file guard failed", note)
        self.assertNotIn("one whole side", note)
        self.assertNotIn("\n", note.strip())
        self.assertEqual(self._run("fix", card="").result.card_notes, [])

    def test_with_the_work_kept_it_names_the_artifact_and_still_delivers_nothing(self):
        """The rescue keeps a guard-failed round's work as a patch: the
        comment says where it is, and that only the push was withheld."""
        run = _report(refused="", guard_failed=GUARD_CRASH, mode="fix",
                      patch=f"/tmp/rescue-{cnp.CARD}.patch")  # nosec B108 — a name, never opened
        self.assertEqual(run.result.proc.returncode, 0,
                         run.result.proc.stdout + run.result.proc.stderr)
        self.assertEqual(len(run.comments), 1, run.comments)
        body = run.comments[0]
        self.assertTrue(body.splitlines()[0].startswith(FIX_FAILED_OPENING), body)
        self.assertIn(f"artifact `{cnp.ARTIFACT}`", body)
        self.assertIn("only the push was withheld", body)
        self.assertIn(cnp.RUN_URL, body)
        for claim in ("kept one whole side", "on purpose", "no copy"):
            self.assertNotIn(claim, body)
        self.assertFalse([c for c in run.script_calls if c[0] == "deliver_rescue.py"],
                         run.script_calls)
        self.assertEqual(run.result.parks, [])
        note = run.result.card_notes[0][-1]
        self.assertIn("kept", note)
        self.assertNotIn("\n", note.strip())

    def test_it_spends_the_attempt(self):
        posted = self._run("fix").comments[0]
        earlier = [_rest(WORKER, "🔧 Fix attempt 1 pushed — CI and critic review re-running.")]
        without = fix_budget.decide(earlier, WORKER, mode="fix", pr=PR)
        with_it = fix_budget.decide(earlier + [_rest(WORKER, posted)], WORKER, mode="fix", pr=PR)
        self.assertEqual(with_it.attempt, without.attempt + 1)


class WithTheVariableEmptyEveryRouteIsTodays(unittest.TestCase):

    def test_the_committed_route_runs_as_before(self):
        empty = _report(refused="", mode="conflict")
        unset = _report(refused="", mode="conflict", unset=True)
        self.assertEqual(len(empty.comments), 1, empty.comments)
        self.assertTrue(empty.comments[0].startswith("fix-run-committed-not-pushed"),
                        empty.comments[0])
        self.assertTrue([c for c in empty.script_calls
                         if c[:2] == ["fix_budget.py", "committed-not-pushed"]])
        self.assertEqual(empty.comments, unset.comments)
        self.assertEqual(empty.result.card_notes, unset.result.card_notes)


# --------------------------------------------------------------------------
# 4. a refused round is counted
# --------------------------------------------------------------------------
def _rest(login, body):
    return {"author_association": "NONE" if login.endswith("[bot]") else "MEMBER",
            "user": {"login": login, "type": "Bot" if login.endswith("[bot]") else "User"},
            "body": body}


class ARefusedRoundSpendsItsAttempt(unittest.TestCase):

    def _posted(self, mode):
        return _report(refused=GUARD_LINE, mode=mode).comments[0]

    def test_conflict_mode(self):
        earlier = [_rest(WORKER, "🔀 Conflict resolution round 1 pushed — CI and critic review re-running.")]
        without = fix_budget.decide(earlier, WORKER, mode="conflict", pr=PR)
        with_it = fix_budget.decide(earlier + [_rest(WORKER, self._posted("conflict"))],
                                    WORKER, mode="conflict", pr=PR)
        self.assertEqual(with_it.attempt, without.attempt + 1)

    def test_fix_mode(self):
        earlier = [_rest(WORKER, "🔧 Fix attempt 1 pushed — CI and critic review re-running.")]
        without = fix_budget.decide(earlier, WORKER, mode="fix", pr=PR)
        with_it = fix_budget.decide(earlier + [_rest(WORKER, self._posted("fix"))],
                                    WORKER, mode="fix", pr=PR)
        self.assertEqual(with_it.attempt, without.attempt + 1)

    def test_a_person_writing_it_spends_nothing(self):
        thread = [_rest("mallory", self._posted("conflict"))]
        out = fix_budget.decide(thread, WORKER, mode="conflict", pr=PR)
        self.assertEqual(out.attempt, 1)


# --------------------------------------------------------------------------
# 5. the guide
# --------------------------------------------------------------------------
class TheGuideExplainsAConflictStop(unittest.TestCase):

    def setUp(self):
        text = (ROOT / "docs" / "held-pr-recovery.md").read_text(encoding="utf-8")
        found = re.search(r"^## [^\n]*[Cc]onflict stop[^\n]*\n(.*?)(?=^## )", text, re.M | re.S)
        self.assertIsNotNone(found, "docs/held-pr-recovery.md has no conflict-stop section")
        # One line per sentence fragment is how the doc wraps; read it as prose.
        self.section = " ".join(found.group(0).split())

    def test_it_points_to_the_declarations_contract(self):
        self.assertIn("conflict-paths-declaration.md", self.section)

    def test_it_names_each_stop_and_what_releases_it(self):
        for cause in ("drawings", "rebuild", "declaration"):
            self.assertIn(f"`{cause}`", self.section)
        self.assertIn("✋ conflict-stop @", self.section)
        self.assertIn("designer", self.section)
        self.assertIn("spends no attempt", self.section)
        self.assertIn("new commit", self.section)
        self.assertIn("does nothing", self.section)

    def test_it_says_the_fix_round_leaves_the_merge(self):
        self.assertIn("next conflict round", self.section)

    def test_it_says_a_whole_side_push_is_refused_and_kept_nowhere(self):
        self.assertIn("refused by the declared-file guard", self.section)
        self.assertIn("one whole side", self.section)
        self.assertIn("neither rescued nor saved", self.section)
        self.assertIn("by hand", self.section)

    def test_it_says_a_guard_that_fails_keeps_the_work(self):
        self.assertIn("A guard that fails is not a refusal", self.section)
        self.assertIn("the work is kept", self.section)
        self.assertIn("only the push is withheld", self.section)


if __name__ == "__main__":
    unittest.main()


# --------------------------------------------------------------------------
# 7. the base is one commit, recorded before the agent starts (DRE-12797)
# --------------------------------------------------------------------------
MODES = ("fix", "conflict")


class _RecordedBase(unittest.TestCase):

    def scratch(self, **kwargs) -> _Scratch:
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        return _Scratch(stack, **kwargs)

    def refused(self, ws, merge):
        """The hook refuses the push, and the rescue refuses to deliver it."""
        before = ws.remote_head()
        pushed = ws.push()
        self.assertNotEqual(pushed.returncode, 0, pushed.stdout + pushed.stderr)
        self.assertIn(f"{GUARD_PREFIX}{merge[:8]} — {DESIGN}: ", pushed.stderr)
        done = ws.run_rescue()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn(f"{GUARD_PREFIX}{merge[:8]} — {DESIGN}: ",
                      ws.outputs().get("conflict_refused", ""))
        self.assertEqual(ws.rescue_calls(), [])
        self.assertEqual(ws.remote_head(), before)


class TheBaseIsRecordedBeforeTheAgent(_RecordedBase):

    def test_every_mode_records_the_bases_head_and_hands_it_to_the_hook(self):
        for mode in (*MODES, "any other"):
            with self.subTest(mode=mode):
                ws = self.scratch()
                # the base moves again after the checkout: the step fetches
                shutil.rmtree(ws.dir / "other")
                ws.main_moves("newer.py", "newer = 1\n")
                tip = _run_git(ws.dir, "--git-dir", str(ws.origin), "rev-parse",
                               "refs/heads/main").stdout.strip()
                ws.install_hook(mode)
                self.assertEqual(ws.outputs().get("base_commit"), tip)
                text = ws.hook_text()
                self.assertIn(f"conflict_paths.py' guard --base '{tip}'", text)
                self.assertEqual("conflict_push_guard.py" in text, mode == "conflict")
                if mode == "conflict":
                    self.assertRegex(text, rf"conflict_push_guard\.py' check .*--base-commit '{tip}'")

    def test_only_the_checkouts_run_before_it(self):
        names = [s.get("name") for s in _steps()]
        between = names[names.index("Checkout PR branch") + 1:names.index(HOOK_STEP)]
        self.assertEqual(between, ["Checkout pipeline scripts + briefs",
                                   "Hide pipeline checkout from product git"])
        self.assertLess(names.index(HOOK_STEP), names.index("Product environment setup (optional)"))
        self.assertLess(names.index(HOOK_STEP), names.index("Fix"))

    def test_the_rescue_hands_both_guards_the_recorded_output(self):
        step = _step(RESCUE_STEP)
        self.assertEqual(step["env"]["BASE_COMMIT"],
                         "${{ steps.pushguard.outputs.base_commit }}")
        run = step["run"]
        self.assertRegex(run, r'conflict_paths\.py guard --base "\$\{BASE_COMMIT:-refs/remotes/origin/\$BASE_REF\}"')
        self.assertRegex(run, r'conflict_push_guard\.py check \\\n\s+--start "\$PRE_SHA" --base-commit "\$BASE_COMMIT"')

    def test_no_guard_call_names_the_checkouts_own_base_ref(self):
        for name in (HOOK_STEP, RESCUE_STEP):
            self.assertNotRegex(_step(name)["run"], r"guard --base ['\"]?origin/")


class EveryMergeTheRunMakesIsJudged(_RecordedBase):

    def test_whatever_the_checkouts_base_ref_reads(self):
        for mode in MODES:
            for ref in ("refs/remotes/origin/main", "refs/heads/origin/main"):
                with self.subTest(mode=mode, ref=ref):
                    ws = self.scratch()
                    ws.install_hook(mode)
                    merge = ws.whole_side_merge()
                    ws.git("update-ref", ref, merge)
                    self.refused(ws, merge)

    def test_a_merge_that_does_not_descend_from_the_starting_head(self):
        for mode in MODES:
            with self.subTest(mode=mode):
                ws = self.scratch()
                ws.clean_commit()
                self.assertEqual(ws.push().returncode, 0)
                ws.start = ws.sha("HEAD")
                ws.install_hook(mode)
                ws.git("checkout", "-q", "--detach", "origin/main")
                ws.git("merge", "-q", "--no-commit", f"{ws.start}~1", check=False)
                ws.git("checkout", "--ours", "--", DESIGN)
                ws.git("add", DESIGN)
                ws.git("commit", "-q", "--no-edit")
                merge = ws.sha("HEAD")
                self.assertEqual(ws.git("merge-base", "--is-ancestor", ws.start, merge,
                                        check=False).returncode, 1)
                ws.git("checkout", "-q", BRANCH)
                ws.git("merge", "-q", "--no-ff", "--no-edit", merge)
                ws.git("update-ref", "refs/remotes/origin/main", merge)
                self.refused(ws, merge)


class AMergeTheBaseAlreadyHasIsNotJudged(_RecordedBase):

    def _older(self, ws) -> str:
        """The base holds another pull request's merge of the drawing, and
        this branch's own copy of the drawing is the one it started from."""
        ws.git("checkout", "-q", "main")
        ws.git("merge", "-q", "--ff-only", "origin/main")
        ws.git("checkout", "-q", "-b", "side", "main~1")
        ws.write(DESIGN, '{"children": [{"id": "tab", "name": "Tabs", "side": "s"}]}\n')
        ws.git("commit", "-qm", "side")
        ws.git("checkout", "-q", "main")
        ws.git("merge", "-q", "--no-commit", "side", check=False)
        ws.write(DESIGN, '{"children": [{"id": "tab", "name": "Tabs", "mark": "both"}]}\n')
        ws.git("commit", "-q", "--no-edit")
        ws.git("push", "-q", "--no-verify", "origin", "main")
        older = ws.sha("main")
        ws.git("checkout", "-q", BRANCH)
        ws.git("checkout", "-q", "main~2", "--", DESIGN)
        ws.git("commit", "-qm", "the drawing as it was")
        ws.git("push", "-q", "--no-verify", "origin", BRANCH)
        ws.start = ws.sha("HEAD")
        return older

    def test_both_modes_deliver_a_clean_merge_of_the_base(self):
        for mode in MODES:
            with self.subTest(mode=mode):
                ws = self.scratch()
                older = self._older(ws)
                ws.install_hook(mode)
                merge = ws.clean_merge()
                self.assertIn(older, ws.git("rev-list", "--merges", f"{ws.start}..{merge}").stdout)
                pushed = ws.push()
                self.assertEqual(pushed.returncode, 0, pushed.stderr)
                self.assertEqual(ws.remote_head(), merge)

    def test_one_the_base_gains_during_the_run_is_judged(self):
        ws = self.scratch()
        ws.install_hook("fix")
        older = self._older(ws)
        ws.clean_merge()
        self.refused(ws, older)


class AFetchThatFailsKeepsTheCheckoutsCopy(_RecordedBase):

    def test_an_honest_merge_is_delivered_in_both_modes(self):
        for mode in MODES:
            with self.subTest(mode=mode):
                ws = self.scratch(main_touches_design=False)
                held = ws.sha("refs/remotes/origin/main")
                ws.git("remote", "set-url", "origin", str(ws.dir / "gone.git"))
                ws.install_hook(mode)
                ws.git("remote", "set-url", "origin", str(ws.origin))
                self.assertEqual(ws.outputs().get("base_commit"), held)
                merge = ws.clean_merge()
                pushed = ws.push()
                self.assertEqual(pushed.returncode, 0, pushed.stderr)
                self.assertEqual(ws.remote_head(), merge)


class ARunWhoseBaseCannotBeRecordedStillFinishes(_RecordedBase):

    def _unrecorded(self, mode, **kwargs) -> _Scratch:
        ws = self.scratch(**kwargs)
        ws.git("remote", "set-url", "origin", str(ws.dir / "gone.git"))
        ws.git("update-ref", "-d", "refs/remotes/origin/main")
        ws.install_hook(mode)  # asserts the step exits 0
        self.assertIn("base_commit=", ws.output_lines())
        ws.git("remote", "set-url", "origin", str(ws.origin))
        ws.git("fetch", "-q", "origin")
        return ws

    def test_the_step_passes_with_an_empty_base_and_the_merge_is_judged(self):
        for mode in MODES:
            with self.subTest(mode=mode):
                ws = self._unrecorded(mode)
                # a name where the commit id goes: every merge is judged
                self.assertIn("conflict_paths.py' guard --base 'refs/remotes/origin/main'",
                              ws.hook_text())
                merge = ws.whole_side_merge()
                if mode == "fix":
                    self.refused(ws, merge)
                    continue
                # the merge guard cannot read its base either, and refuses first
                self.assertNotEqual(ws.push().returncode, 0)
                done = ws.run_rescue()
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                self.assertEqual(ws.outputs().get("refused"), "true")
                self.assertEqual(ws.rescue_calls(), [])

    def test_a_fix_run_still_delivers_its_commit(self):
        ws = self._unrecorded("fix")
        commit = ws.clean_commit()
        pushed = ws.push()
        self.assertEqual(pushed.returncode, 0, pushed.stderr)
        self.assertEqual(ws.remote_head(), commit)
        done = ws.run_rescue()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(len(ws.rescue_calls()), 1)


class ADeclarationTheBaseChangesDuringTheRun(_RecordedBase):
    """A path is judged when the recorded base or the checkout's current copy
    of the base branch declares it."""

    DECL = ".github/bureau/conflict-paths.json"

    def base_declares(self, ws, sources):
        shutil.rmtree(ws.dir / "other", ignore_errors=True)
        text = sources if isinstance(sources, str) else json.dumps(
            {"design_sources": sources, "generated": []})
        ws.main_moves(self.DECL, text)
        ws.git("fetch", "-q", "origin")

    def _judged(self, before, during, *, after=None, says=None):
        for mode in MODES:
            with self.subTest(mode=mode):
                ws = self.scratch(declared=False)
                if before is not None:
                    self.base_declares(ws, before)
                ws.install_hook(mode)
                if during is not None:
                    self.base_declares(ws, during)
                merge = ws.whole_side_merge()
                if after:
                    after(ws)
                if says:
                    self.assertIn(says, ws.push().stderr)
                self.refused(ws, merge)

    def test_added(self):
        self._judged(None, ["design/"])

    def test_widened(self):
        self._judged(["art/"], ["art/", "design/"])

    def test_narrowed(self):
        self._judged(["art/", "design/"], ["art/"])

    def test_the_recorded_one_does_not_parse_and_the_current_one_does(self):
        self._judged("{", ["design/"])

    def test_the_current_one_does_not_parse(self):
        self._judged(["design/"], "{", says="the recorded base's declaration alone")

    def test_the_ref_is_gone(self):
        self._judged(["design/"], None, says="the recorded base's declaration alone",
                     after=lambda ws: ws.git("update-ref", "-d", "refs/remotes/origin/main"))

    def test_the_ref_reads_an_older_commit(self):
        # that commit's declaration is read too, so nothing is logged
        self._judged(["design/"], None,
                     after=lambda ws: ws.git("update-ref", "refs/remotes/origin/main",
                                             ws.sha(f"{ws.start}~1")))

    def test_fetched_after_the_merge_was_made(self):
        self._judged(None, None, after=lambda ws: self.base_declares(ws, ["design/"]))

    def test_fetched_after_the_merge_under_a_caller_that_names_the_ref(self):
        """The call as it was before the base was recorded: a ref name for
        `--base` and no second ref."""
        for mode in MODES:
            with self.subTest(mode=mode):
                ws = self.scratch(declared=False)
                ws.install_hook(mode)
                hook = ws.work / ".git" / "hooks" / "pre-push"
                text, n = re.subn(
                    r"^(?:CURRENT_BASE_REF='[^']*' )?(python3 '[^']*conflict_paths\.py' guard --base) '[^']*'",
                    r"\1 'origin/main'", hook.read_text(), flags=re.M)
                self.assertEqual(n, 1, text)
                hook.write_text(text)
                merge = ws.whole_side_merge()
                self.base_declares(ws, ["design/"])
                pushed = ws.push()
                self.assertNotEqual(pushed.returncode, 0, pushed.stderr)
                self.assertIn(f"{GUARD_PREFIX}{merge[:8]} — {DESIGN}: ", pushed.stderr)

    def base_is_rewritten(self, ws):
        """The base branch is replaced by one that shares only its first
        commit, and that one declares the drawing."""
        other = ws.dir / "other"
        _run_git(other, "reset", "-q", "--hard", "HEAD~1")
        (other / self.DECL).parent.mkdir(parents=True, exist_ok=True)
        (other / self.DECL).write_text(json.dumps(DECLARATION))
        (other / DESIGN).write_text('{"children": [{"id": "tab", "name": "Tabs", "mark": "new"}]}\n')
        _run_git(other, "add", "-A")
        _run_git(other, "-c", "user.email=o@example.invalid", "-c", "user.name=other",
                 "commit", "-qm", "main: rewritten")
        _run_git(other, "push", "-q", "origin", "+main")
        ws.git("fetch", "-q", "origin")

    def test_the_base_is_rewritten_after_the_merge(self):
        self._judged(None, None, after=self.base_is_rewritten)

    def test_the_base_is_rewritten_before_the_merge(self):
        for mode in MODES:
            with self.subTest(mode=mode):
                ws = self.scratch(declared=False)
                ws.install_hook(mode)
                self.base_is_rewritten(ws)
                merge = ws.whole_side_merge()
                if mode == "fix":
                    self.refused(ws, merge)
                    continue
                # the merge guard refuses first: the recorded base is not in it
                self.assertNotEqual(ws.push().returncode, 0)
                self.assertNotEqual(ws.remote_head(), merge)

    def test_a_local_branch_carries_the_refs_short_name(self):
        def after(ws):
            ws.git("checkout", "-q", "--detach", "refs/remotes/origin/main")
            ws.write(self.DECL, json.dumps(DECLARATION))
            ws.git("commit", "-qm", "declares")
            ws.git("update-ref", "refs/heads/origin/main", "HEAD")
            ws.git("checkout", "-q", BRANCH)
        self._judged(None, None, after=after)

    def test_a_checkout_that_replaces_commits_pushes_nothing(self):
        """The hook refuses, and the rescue pushes nothing: no merge was
        judged, so the work is kept as a patch."""
        for mode in MODES:
            with self.subTest(mode=mode):
                ws = self.scratch(declared=False)
                ws.install_hook(mode)
                before = ws.remote_head()
                ws.whole_side_merge()
                base = ws.sha("refs/remotes/origin/main")
                ws.git("checkout", "-q", "--detach", base)
                ws.write(self.DECL, json.dumps(DECLARATION))
                ws.git("commit", "-qm", "declares")
                other = ws.sha("HEAD")
                ws.git("checkout", "-q", BRANCH)
                ws.git("replace", base, other)
                pushed = ws.push()
                self.assertNotEqual(pushed.returncode, 0, pushed.stderr)
                said = [l for l in pushed.stderr.splitlines()
                        if l.startswith("conflict-paths: this checkout ")]
                self.assertEqual(len(said), 1, pushed.stderr)
                self.assertIn(f"refs/replace/{base}", said[0])
                done = ws.run_rescue()
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                self.assertEqual(ws.outputs().get("guard_failed"), said[0])
                self.assertNotIn("conflict_refused", ws.outputs())
                self.assertEqual(ws.remote_head(), before)
                # with the ref gone the same push is judged as it is without one
                ws.git("replace", "-d", base)
                self.assertEqual(ws.push().returncode, 0)

    def test_a_path_neither_declares_is_pushed(self):
        for mode in MODES:
            with self.subTest(mode=mode):
                ws = self.scratch(declared=False)
                ws.install_hook(mode)
                self.base_declares(ws, ["art/"])
                merge = ws.whole_side_merge()
                pushed = ws.push()
                self.assertEqual(pushed.returncode, 0, pushed.stderr)
                self.assertEqual(ws.remote_head(), merge)
