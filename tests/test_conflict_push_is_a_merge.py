"""A conflict round pushes its resolution only as a real merge with its base (DRE-10750).

THE FAULT (DeltaSolv PR #303, read from the commits on 2026-12-14). Round 3 of
the fix agent's conflict loop pushed `8df0b8a2`, "merge: resolve conflicts with
main (round 3)": one parent, 40 files, not a merge. The required check `TDD
commit discipline` skips merge commits and read that ordinary commit as code
with no test before it, and that check is in the registry only a history
rewrite clears (`scripts/unfixable_checks.py`). Round 4's real merge,
`51a22057`, could not help: `8df0b8a2` was still on the branch's own line.

FIX UNDER TEST.

1. The rule reads what the pushed commit holds, never its message: the base's
   head recorded at the round's start is part of it, and the branch's own
   first-parent line from the round's starting head holds merges only.
2. It is checked at git's own seam: the pre-push hook the `Refuse a push onto
   a merged pull request` step writes runs `conflict_push_guard.py check`
   before `stranded_fix.py guard`, in conflict mode only.
3. A refused commit is never delivered later: `Push rescue` runs the same
   check, pushes nothing and writes no patch.
4. The Report says so in one line, read before its `committed` route, and
   neither counts a round nor parks.
5. Two refusal lines on a pull request stop the conflict loop for a person.

Run: python3 -m pytest tests/test_conflict_push_is_a_merge.py -v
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

import yaml

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import conflict_push_guard  # noqa: E402
import fix_budget  # noqa: E402
import fix_handoff  # noqa: E402
import test_fix_committed_not_pushed as cnp  # noqa: E402
import test_fix_credential_expiry_scenario as rescue  # noqa: E402
import test_resolve_fix_pr as resolve  # noqa: E402
from test_act_emission_scenario import _checkout, _report_env  # noqa: E402
from test_stranded_fix_scenario import GH_STUB as STRANDED_GH_STUB  # noqa: E402

AGENT_FIX = ROOT / ".github" / "workflows" / "agent-fix.yml"
HOOK_STEP = "Refuse a push onto a merged pull request"
REFUSAL_NAME = "conflict-push-refused.json"
WORKER = "agent-bureau-bot[bot]"
BRANCH = "agent/DRE-303-deltasolv-round"
REPO = "dreadnought-foundry/deltasolv"
PR = 303
MERGE_MESSAGE = "merge: resolve conflicts with main (round 3)"
PUSHED_MARKER = "pushed — CI and critic review re-running"
ROUND_MARKER = "🔀 Conflict resolution"


def _steps() -> list[dict]:
    return yaml.safe_load(AGENT_FIX.read_text(encoding="utf-8"))["jobs"]["fix"]["steps"]


def _step(name: str) -> dict:
    found = [s for s in _steps() if isinstance(s, dict) and s.get("name") == name]
    assert len(found) == 1, f"agent-fix.yml has {len(found)} steps named {name!r}"
    return found[0]


def _index(name: str) -> int:
    return [s.get("name") for s in _steps()].index(name)


def _substitute(text: str, values: dict) -> str:
    def repl(m):
        key = m.group(1).strip()
        assert key in values, f"harness has no value for ${{{{ {key} }}}}"
        return values[key]
    out = re.sub(r"\$\{\{([^}]*)\}\}", repl, str(text))
    assert "${{" not in out
    return out


# --------------------------------------------------------------------------
# the hook: the step's own script, a real git push through it
# --------------------------------------------------------------------------
class _Round:
    """A pull request branch behind a base that moved, on a runner whose
    checkout has a real bare `origin` and a `gh` that answers OPEN."""

    def __init__(self, stack, *, merged_by_a_script=False):
        self.dir = Path(stack.enter_context(tempfile.TemporaryDirectory()))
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
        self.output = self.dir / "github_output"
        self.output.write_text("")
        self.origin = self.dir / "origin.git"
        self.work = self.dir / "work"
        subprocess.run(["git", "init", "--bare", "-q", "-b", "main",  # nosec B603 B607
                        str(self.origin)], check=True)
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.work)],  # nosec B603 B607
                       check=True)
        self.git("config", "user.email", "bot@example.invalid")
        self.git("config", "user.name", "bureau bot")
        self.write("app.py", "value = 1\n")
        self.git("commit", "-qm", "base")
        self.git("remote", "add", "origin", str(self.origin))
        self.git("push", "-q", "origin", "main")
        # The pull request's own work, on GitHub already.
        self.git("checkout", "-qb", BRANCH)
        self.write("tests/test_feature.py", "def test_it():\n    assert True\n")
        self.git("commit", "-qm", "test: RED")
        self.write("feature.py", "feature = 1\n")
        self.git("commit", "-qm", "feat: the feature")
        self.git("push", "-q", "origin", BRANCH)
        # main moves under the branch.
        self.main_moves("other.py", "other = 1\n")
        self.git("fetch", "-q", "origin")
        if merged_by_a_script:
            self.git("merge", "-q", "--no-edit", "origin/main")
        self.start = self.sha(BRANCH) if not merged_by_a_script else self.sha(f"{BRANCH}~1")
        os.symlink(ROOT, self.work / ".bureau-pipeline")
        with open(self.work / ".git" / "info" / "exclude", "a") as fh:
            fh.write(".bureau-pipeline\n")

    def env(self) -> dict:
        return {**os.environ,
                "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
                "FIXTURE": str(self.fixture), "GH_LOG": str(self.log),
                "RUNNER_TEMP": str(self.dir), "GITHUB_OUTPUT": str(self.output)}

    def git(self, *args, check=True):
        return subprocess.run(["git", *args], cwd=str(self.work), env=self.env(),  # nosec B603 B607
                              capture_output=True, text=True, check=check)

    def sha(self, ref: str) -> str:
        return self.git("rev-parse", ref).stdout.strip()

    def write(self, path: str, text: str):
        full = self.work / path
        full.parent.mkdir(parents=True, exist_ok=True)
        full.write_text(text)
        self.git("add", path)

    def main_moves(self, path: str, text: str):
        """Another pull request merges into main on GitHub."""
        other = self.dir / f"other-{path}"
        subprocess.run(["git", "clone", "-q", str(self.origin), str(other)],  # nosec B603 B607
                       check=True, capture_output=True)
        (other / path).write_text(text)
        for args in (("add", path), ("-c", "user.email=o@example.invalid", "-c",
                                     "user.name=other", "commit", "-qm",
                                     f"main: {path}"), ("push", "-q", "origin", "main")):
            subprocess.run(["git", *args], cwd=str(other), check=True,  # nosec B603 B607
                           capture_output=True)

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
        done = subprocess.run(["bash", "-c", _substitute(step["run"], {})],  # nosec B603 B607
                              cwd=str(self.work), env=env, capture_output=True, text=True)
        assert done.returncode == 0, done.stdout + done.stderr
        return done

    def push(self):
        return self.git("push", "origin", BRANCH, check=False)

    def remote_head(self) -> str:
        return subprocess.run(["git", "--git-dir", str(self.origin), "rev-parse",  # nosec B603 B607
                               f"refs/heads/{BRANCH}"],
                              capture_output=True, text=True, check=True).stdout.strip()

    def refusal(self) -> dict:
        path = self.dir / REFUSAL_NAME
        return json.loads(path.read_text()) if path.exists() else {}

    def outputs(self) -> dict:
        return dict(line.split("=", 1) for line in self.output.read_text().splitlines()
                    if "=" in line)


class _HookCase(unittest.TestCase):
    MODE = "conflict"
    SCRIPT_MERGED = False

    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.ws = _Round(stack, merged_by_a_script=self.SCRIPT_MERGED)
        self.ws.install_hook(self.MODE)
        self.before = self.ws.remote_head()

    def ordinary_commit(self, message=MERGE_MESSAGE) -> str:
        """The DeltaSolv shape: main's files resolved by hand, one parent."""
        self.ws.write("other.py", "other = 1\n")
        self.ws.write("feature.py", "feature = 2\n")
        self.ws.git("commit", "-qm", message)
        return self.ws.sha("HEAD")

    def real_merge(self) -> str:
        self.ws.git("merge", "-q", "--no-edit", "-m", MERGE_MESSAGE, "origin/main")
        return self.ws.sha("HEAD")

    def assert_refused(self, pushed, commit):
        self.assertNotEqual(pushed.returncode, 0, pushed.stdout + pushed.stderr)
        self.assertEqual(self.ws.remote_head(), self.before,
                         "the refused commit reached the remote branch")
        said = pushed.stderr
        self.assertIn("pipeline", said)
        self.assertIn("not GitHub", said)
        self.assertIn("git merge origin/main", said)
        self.assertIn(self.ws.start[:8], said)
        self.assertIn("--no-verify", said)
        self.assertIn("Do not retry", said)
        refusal = self.ws.refusal()
        self.assertEqual(refusal.get("commit"), commit)
        self.assertTrue(refusal.get("reason"), refusal)

    def assert_pushed(self, pushed, commit):
        self.assertEqual(pushed.returncode, 0, pushed.stdout + pushed.stderr)
        self.assertEqual(self.ws.remote_head(), commit)
        self.assertEqual(self.ws.refusal(), {})


class AConflictRoundsHookRefusesAnOrdinaryCommit(_HookCase):

    def test_the_deltasolv_commit_under_the_merge_message_is_refused(self):
        commit = self.ordinary_commit()
        self.assertEqual(len(self.ws.sha(f"{commit}^@").split()), 1)
        self.assert_refused(self.ws.push(), commit)
        self.assertIn("ordinary commit", self.ws.refusal()["reason"])
        self.assertIn("`main`", self.ws.refusal()["reason"])

    def test_it_is_refused_under_any_other_message(self):
        commit = self.ordinary_commit("fix: tidy up after the merge")
        self.assert_refused(self.ws.push(), commit)

    def test_a_real_merge_on_top_of_an_ordinary_commit_is_refused(self):
        """Round 4's shape: `51a22057` on top of `8df0b8a2`."""
        ordinary = self.ordinary_commit()
        self.ws.main_moves("later.py", "later = 1\n")
        self.ws.git("fetch", "-q", "origin")
        merge = self.real_merge()
        self.assertEqual(len(self.ws.git("rev-list", "--parents", "-n1", merge)
                             .stdout.split()), 3)
        self.assert_refused(self.ws.push(), merge)
        self.assertIn(ordinary[:8], self.ws.refusal()["reason"])
        self.assertEqual(self.ws.refusal().get("ordinary"), [ordinary])

    def test_the_hook_records_the_base_it_judges_by(self):
        self.assertEqual(self.ws.outputs().get("base_commit"), self.ws.sha("origin/main"))


class AConflictRoundsRealMergeGoesThrough(_HookCase):

    def test_a_merge_with_the_recorded_base(self):
        merge = self.real_merge()
        self.assert_pushed(self.ws.push(), merge)

    def test_a_merge_with_a_base_newer_than_the_recorded_one(self):
        recorded = self.ws.outputs()["base_commit"]
        self.ws.main_moves("newer.py", "newer = 1\n")
        self.ws.git("fetch", "-q", "origin")
        self.assertNotEqual(self.ws.sha("origin/main"), recorded)
        merge = self.real_merge()
        self.assert_pushed(self.ws.push(), merge)

    def test_after_a_refusal_the_redone_merge_delivers_the_round(self):
        """The agent's own retry is the in-run retry: reset, merge, push."""
        self.ordinary_commit()
        self.assertNotEqual(self.ws.push().returncode, 0)
        self.ws.git("reset", "-q", "--hard", self.ws.start)
        merge = self.real_merge()
        pushed = self.ws.push()
        self.assertEqual(pushed.returncode, 0, pushed.stderr)
        self.assertEqual(self.ws.remote_head(), merge)
        self.assertEqual(self.ws.refusal(), {},
                         "a refusal outlived the push that redid it")

    def test_a_refusal_after_a_pushed_merge_is_the_one_recorded(self):
        """Push-then-refuse: the merge lands, then a later ordinary commit
        on top of it is refused, and the refusal names that commit."""
        merge = self.real_merge()
        self.assert_pushed(self.ws.push(), merge)
        self.ws.write("feature.py", "feature = 4\n")
        self.ws.git("commit", "-qm", "fix: after the checks")
        later = self.ws.sha("HEAD")
        pushed = self.ws.push()
        self.assertNotEqual(pushed.returncode, 0, pushed.stdout + pushed.stderr)
        self.assertEqual(self.ws.remote_head(), merge)
        self.assertEqual(self.ws.refusal().get("commit"), later)

    def test_a_push_of_the_starting_head_keeps_the_refusal(self):
        """Refused, then reset and given up: pushing the start delivers
        nothing, so the refusal is still the round's last word."""
        commit = self.ordinary_commit()
        self.assertNotEqual(self.ws.push().returncode, 0)
        self.ws.git("reset", "-q", "--hard", self.ws.start)
        self.assertEqual(self.ws.push().returncode, 0)
        self.assertEqual(self.ws.refusal().get("commit"), commit)


class AFixRoundsHookIsUnchanged(_HookCase):
    MODE = "fix"

    def test_an_ordinary_commit_pushes_as_today(self):
        self.ws.write("feature.py", "feature = 3\n")
        self.ws.git("commit", "-qm", "fix(DRE-303): answer the review")
        commit = self.ws.sha("HEAD")
        self.assert_pushed(self.ws.push(), commit)

    def test_the_fix_hook_runs_no_conflict_guard(self):
        hook = Path(self.ws.git("rev-parse", "--git-path", "hooks").stdout.strip())
        text = (self.ws.work / hook / "pre-push").read_text()
        self.assertNotIn("conflict_push_guard", text)
        self.assertIn("stranded_fix.py", text)


class AMergeAScriptMadeIsGuardedToo(_HookCase):
    """DRE-10608 has a script merge before the agent starts, for a declared
    repo. The guard reads every push of the round from its starting head, so
    a script's merge and anything the agent adds on top are judged alike."""
    SCRIPT_MERGED = True

    def test_the_scripts_merge_alone_pushes(self):
        self.assert_pushed(self.ws.push(), self.ws.sha("HEAD"))

    def test_an_ordinary_commit_on_top_of_it_is_refused(self):
        commit = self.ordinary_commit("fix: regenerate the drawings")
        self.assert_refused(self.ws.push(), commit)


class TheHookIsInstalledForEveryConflictRound(unittest.TestCase):

    def test_its_only_condition_is_that_the_run_goes(self):
        """Nothing about a declaration, a script or a repo: every round."""
        self.assertEqual(_step(HOOK_STEP).get("if"), "steps.pr.outputs.go == 'true'")

    def test_it_sits_after_the_checkout_and_before_the_agent(self):
        self.assertLess(_index("Checkout PR branch"), _index(HOOK_STEP))
        self.assertLess(_index(HOOK_STEP), _index("Fix"))

    def test_the_conflict_guard_runs_before_the_stranded_guard(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        ws = _Round(stack)
        ws.install_hook("conflict")
        hook = Path(ws.git("rev-parse", "--git-path", "hooks").stdout.strip())
        text = (ws.work / hook / "pre-push").read_text()
        self.assertLess(text.index("conflict_push_guard.py"), text.index("stranded_fix.py"))

    def test_its_script_holds_no_expression(self):
        self.assertNotIn("${{", _step(HOOK_STEP)["run"])


# --------------------------------------------------------------------------
# the Push rescue step delivers no refused commit
# --------------------------------------------------------------------------
class _ConflictRescue(rescue.FixRun):

    def __init__(self, td):
        super().__init__(td, push_token=rescue.FRESH_TOKEN)
        fx = self.fx
        # main moves under the branch, as it does on a conflicted pull request.
        fx.git("checkout", "-q", "main")
        (fx.work / "other.py").write_text("other = 1\n", encoding="utf-8")
        fx.git("add", "-A")
        fx.git("commit", "-qm", "main moved")
        self.base_commit = fx.sha("main")
        fx.git("update-ref", "refs/remotes/origin/main", "main")
        fx.git("checkout", "-q", rescue.BRANCH)

    def values(self) -> dict:
        return {**super().values(),
                "steps.pr.outputs.mode": "conflict",
                "steps.pr.outputs.base_ref": "main",
                "steps.pushguard.outputs.base_commit": self.base_commit}

    def bare_head(self) -> str:
        return subprocess.run(
            [self.fx.real_git, "--git-dir", str(self.fx.bare), "rev-parse",
             f"refs/heads/{rescue.BRANCH}"],
            capture_output=True, text=True, check=True).stdout.strip()


class PushRescueDeliversNoRefusedCommit(unittest.TestCase):

    def setUp(self):
        rescue._park_build_stop_notes(self)
        self.td = tempfile.mkdtemp()
        self.run_ = _ConflictRescue(self.td)

    def tearDown(self):
        import shutil
        shutil.rmtree(self.td, ignore_errors=True)

    def test_an_ordinary_commit_is_not_pushed_and_no_patch_is_written(self):
        commit = self.run_.agent_committed_a_fix()
        done = self.run_.run_the_rescue_step()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.run_.bare_head(), self.run_.fx.start_sha,
                         "the rescue delivered the commit the guard refuses")
        outputs = self.run_.outputs()
        self.assertEqual(outputs.get("patch", ""), "")
        self.assertNotEqual(outputs.get("pushed"), "true")
        self.assertEqual(outputs.get("refused"), "true")
        self.assertEqual([p for p in Path(self.td).glob("rescue-*.patch")], [])
        refusal = json.loads((Path(self.td) / REFUSAL_NAME).read_text())
        self.assertEqual(refusal["commit"], commit)

    def test_a_real_merge_is_delivered(self):
        self.run_.fx.git("merge", "-q", "--no-edit", "-m", MERGE_MESSAGE, "main")
        merge = self.run_.fx.sha(rescue.BRANCH)
        done = self.run_.run_the_rescue_step()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.run_.bare_head(), merge)
        self.assertEqual(self.run_.outputs().get("pushed"), "true")


class TheUploadAndTheReportHaveNothingToCarry(unittest.TestCase):

    def test_the_upload_is_gated_on_the_patch_the_rescue_did_not_write(self):
        self.assertIn("steps.rescue.outputs.patch != ''",
                      str(_step("Upload rescued work").get("if")))


# --------------------------------------------------------------------------
# the Report: one line, nothing counted, nothing delivered, nothing parked
# --------------------------------------------------------------------------
def _refused_report(*, head_moved=False, pushed_first=False) -> cnp.Result:
    """The real report_fix_result.sh in conflict mode, after the hook refused
    the agent's one-parent commit and the pull request's head stayed put."""
    for path in cnp.RECEIPT_PATHS:
        if os.path.exists(path):
            os.remove(path)
    with tempfile.TemporaryDirectory() as td:
        cnp._git(td, "init", "-q")
        cnp._git(td, "commit", "-q", "--allow-empty", "-m", "the round's start")
        pre = cnp._git(td, "rev-parse", "HEAD")
        landed = pre
        if pushed_first:
            # The round's own merge, pushed and on GitHub before the refusal.
            cnp._git(td, "commit", "-q", "--allow-empty", "-m", MERGE_MESSAGE)
            landed = cnp._git(td, "rev-parse", "HEAD")
            cnp._git(td, "commit", "-q", "--allow-empty", "-m", "fix: after the checks")
        else:
            cnp._git(td, "commit", "-q", "--allow-empty", "-m", MERGE_MESSAGE)
        local = cnp._git(td, "rev-parse", "HEAD")
        base = _checkout(td)
        linear_log = os.path.join(td, "linear.jsonl")
        with open(os.path.join(base, "scripts", "linear_ops.py"), "w") as fh:
            fh.write(cnp.LINEAR_STUB.format(log=linear_log))
        with open(os.path.join(base, "scripts", "hold.py"), "w") as fh:
            fh.write("#!/usr/bin/env python3\nimport json, sys\n"
                     f"open({linear_log!r}, 'a').write(json.dumps(['hold.py'] + sys.argv[1:]) + '\\n')\n")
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
        # What the hook wrote when it refused the push — by the real guard.
        refused = subprocess.run(
            [sys.executable, str(SCRIPTS / "conflict_push_guard.py"), "check",
             "--start", pre, "--base-commit", "f" * 40, "--base-ref", "main",
             "--refusal-file", os.path.join(td, REFUSAL_NAME), "--commit", local],
            cwd=td, capture_output=True, text=True)
        assert refused.returncode == 1, refused.stdout + refused.stderr
        gh_log = os.path.join(td, "gh.jsonl")
        env = dict(os.environ, PATH=binary + os.pathsep + os.environ["PATH"],
                   CLASSIFICATION="", DISPATCH_TOKEN="the-workflow-token",
                   GH_LOG=gh_log, GH_HEAD=local if head_moved else landed,
                   GH_THREAD=thread_file, GH_STATE="OPEN",
                   **_report_env(td, "conflict"))
        env.update(PRE_SHA=pre, ATTEMPT="3", RUN_ID=cnp.RUN_ID, RUN_URL=cnp.RUN_URL,
                   RESCUE_LOCAL_WORK="true", RESCUE_PUSHED="", RESCUE_PATCH="",
                   RESCUE_ARTIFACT=cnp.ARTIFACT, RESCUE_PUSH_STATUS="",
                   RESCUE_ERROR="", RESCUE_TARGET_BRANCH=cnp.BRANCH)
        proc = subprocess.run(["bash", cnp.SCRIPT], cwd=td, env=env,
                              capture_output=True, text=True, timeout=120)

        def lines(path):
            if not os.path.exists(path):
                return []
            with open(path, encoding="utf-8") as fh:
                return [json.loads(line) for line in fh.read().splitlines()]

        trailer = fix_handoff.attribution(td, cnp.REPO, cnp.PR, pre, cnp.CARD)
        return cnp.Result(proc, lines(gh_log), lines(linear_log), trailer, pre, local)


class TheReportSaysARefusedRoundInOneLine(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.result = _refused_report()

    def test_it_exits_clean(self):
        self.assertEqual(self.result.proc.returncode, 0,
                         self.result.proc.stdout + self.result.proc.stderr)

    def test_exactly_one_comment_naming_the_commit_and_why(self):
        self.assertEqual(len(self.result.comments), 1, self.result.comments)
        first = self.result.comments[0].splitlines()[0]
        self.assertEqual(
            first,
            f"⛔ Conflict round 3 refused: commit `{self.result.local[:8]}` is an "
            "ordinary commit, not a merge with `main`, so it was not pushed.")

    def test_it_is_neither_a_round_marker_nor_a_push_marker(self):
        body = self.result.comments[0]
        self.assertNotIn(ROUND_MARKER, body)
        self.assertNotIn(PUSHED_MARKER, body)
        self.assertNotIn(cnp.TAG, body)

    def test_nothing_is_handed_to_the_delivery(self):
        self.assertEqual(self.result.handoffs, [])
        self.assertEqual(self.result.dispatches, [])

    def test_nothing_is_parked(self):
        self.assertEqual(self.result.parks, [])
        self.assertEqual([c for c in self.result.calls if "needs-human" in c], [])

    def test_a_round_whose_later_merge_landed_reports_as_pushed(self):
        """Refused and then redone: the head moved, so the round is delivered."""
        result = _refused_report(head_moved=True)
        self.assertEqual(len(result.comments), 1, result.comments)
        self.assertIn("🔀 Conflict resolution round 3 pushed", result.comments[0])

    def test_a_refusal_after_the_rounds_own_push_is_still_the_refusal(self):
        """Push-then-refuse: the merge landed, the commit after it was
        refused. The line is the refusal, never "the branch moved"."""
        result = _refused_report(pushed_first=True)
        self.assertEqual(result.proc.returncode, 0,
                         result.proc.stdout + result.proc.stderr)
        self.assertEqual(len(result.comments), 1, result.comments)
        body = result.comments[0]
        self.assertTrue(body.startswith(
            f"⛔ Conflict round 3 refused: commit `{result.local[:8]}` "), body)
        self.assertNotIn("the branch moved", body)
        self.assertNotIn("was not delivered", body)


class TheRefusalLineNeedsARoundNumber(unittest.TestCase):
    """An uncountable line would let the conflict loop run unbounded."""

    def _line(self, round_number):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, REFUSAL_NAME)
            with open(path, "w", encoding="utf-8") as fh:
                json.dump({"commit": "8df0b8a2" + "0" * 32,
                           "reason": "is an ordinary commit"}, fh)
            return subprocess.run(
                [sys.executable, str(SCRIPTS / "conflict_push_guard.py"), "line",
                 "--refusal-file", path, "--round", round_number],
                capture_output=True, text=True)

    def test_a_positive_round_composes_a_countable_line(self):
        done = self._line("2")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(conflict_push_guard.is_refusal_line(done.stdout))

    def test_an_empty_or_odd_round_composes_nothing(self):
        for bad in ("", "0", "two", "-1"):
            done = self._line(bad)
            self.assertNotEqual(done.returncode, 0, bad)
            self.assertEqual(done.stdout, "", bad)


# --------------------------------------------------------------------------
# the budget: a refusal is not a round; two of them hold for a person
# --------------------------------------------------------------------------
def _rest(login, body):
    return {"author_association": "NONE" if login.endswith("[bot]") else "MEMBER",
            "user": {"login": login, "type": "Bot" if login.endswith("[bot]") else "User"},
            "body": body}


def _round(n):
    return _rest(WORKER, f"🔀 Conflict resolution round {n} pushed — CI and critic review re-running.")


def _refusal(n, sha="8df0b8a2"):
    return _rest(WORKER, f"⛔ Conflict round {n} refused: commit `{sha}` is an ordinary "
                         "commit, not a merge with `main`, so it was not pushed.")


class TheConflictBudgetCountsRefusalsApart(unittest.TestCase):

    def test_four_rounds_and_one_refusal_run_round_five_of_five(self):
        thread = [_round(n) for n in range(1, 5)] + [_refusal(5)]
        out = fix_budget.decide(thread, WORKER, mode="conflict", pr=PR)
        self.assertEqual(out.action, "run")
        self.assertEqual(out.attempt, 5)
        self.assertEqual(out.ceiling, 5)
        self.assertIn("round 5 of 5", out.summary)

    def test_two_refusals_hold_and_the_hold_names_them(self):
        thread = [_round(1), _refusal(2), _refusal(2)]
        out = fix_budget.decide(thread, WORKER, mode="conflict", pr=PR)
        self.assertEqual(out.action, "hold")
        self.assertEqual(out.stopped_by, "refused")
        self.assertIn("2 conflict rounds were refused", out.summary)
        self.assertNotIn("rounds are spent", out.summary)
        self.assertIn("REFUSED=2", out.env())
        self.assertIn("STOPPED_BY=refused", out.env())

    def test_a_refusal_someone_else_wrote_counts_for_nothing(self):
        thread = [_refusal(1), _rest("mallory", _refusal(1)["body"])]
        out = fix_budget.decide(thread, WORKER, mode="conflict", pr=PR)
        self.assertEqual(out.action, "run")

    def test_a_refusal_is_not_a_round(self):
        thread = [_refusal(1)]
        out = fix_budget.decide(thread, WORKER, mode="conflict", pr=PR)
        self.assertEqual(out.attempts, 0)
        self.assertEqual(out.attempt, 1)

    def test_an_operator_decision_re_arms_it_once(self):
        decision = _rest("ceo", "**Operator decision** — try the merge once more")
        hold = _rest(WORKER, "🛑 Conflict rounds refused (2 rounds) — 2 conflict-resolution "
                             "rounds on this branch were refused as non-merges; holding "
                             "for a human decision.")
        thread = [_refusal(1), _refusal(1), hold, decision]
        out = fix_budget.decide(thread, WORKER, mode="conflict", pr=PR)
        self.assertEqual(out.action, "run")
        self.assertTrue(out.rearmed)
        again = fix_budget.decide(thread + [_refusal(1)], WORKER, mode="conflict", pr=PR)
        self.assertEqual(again.action, "hold")

    def test_fix_mode_does_not_read_refusals(self):
        thread = [_refusal(1), _refusal(1)]
        out = fix_budget.decide(thread, WORKER, mode="fix", pr=PR)
        self.assertEqual(out.action, "run")


class TheHoldSaysTwoRoundsWereRefused(unittest.TestCase):
    """resolve_fix_pr.sh, run as a file, words the refusal stop by its cause."""

    def test_the_pull_request_hold(self):
        thread = [resolve.rest(WORKER, _refusal(1)["body"]),
                  resolve.rest(WORKER, _refusal(1)["body"])]
        run = resolve._run(thread, merge_state="DIRTY")
        self.assertEqual(run["outputs"]["stopped_by"], "refused")
        self.assertEqual(run["outputs"]["held"], "true")
        self.assertEqual(len(run["posted"]), 1, run["posted"])
        hold = run["posted"][0]
        first = hold.splitlines()[0]
        self.assertTrue(first.startswith("🛑 Conflict rounds refused"), first)
        self.assertIn("refused before anything was pushed", first)
        self.assertIn("holding for a human decision", first)
        self.assertNotIn("budget exhausted", first)
        self.assertNotIn("Five", hold)
        self.assertIn(f"Held at commit {resolve.HEAD}.", hold)

    def test_a_second_run_under_it_posts_nothing(self):
        refusals = [resolve.rest(WORKER, _refusal(1)["body"]) for _ in range(2)]
        first = resolve._run(refusals, merge_state="DIRTY")["posted"][0]
        again = resolve._run(refusals + [resolve.rest(resolve.POOL, first)],
                             merge_state="DIRTY")
        self.assertEqual(again["posted"], [])

    def test_the_card_note(self):
        step = [s for s in _steps() if isinstance(s, dict) and s.get("run")
                and "STOPPED_BY" in str(s.get("env") or {})
                and "Five conflict-resolution rounds" in s["run"]]
        self.assertEqual(len(step), 1)
        with tempfile.TemporaryDirectory() as td:
            log = Path(td) / "linear.log"
            scripts = Path(td) / ".bureau-pipeline" / "scripts"
            scripts.mkdir(parents=True)
            (scripts / "linear_ops.py").write_text(
                "import json, sys\n"
                f"open({str(log)!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n")
            body = _substitute(step[0]["run"], {"steps.pr.outputs.mode": "conflict",
                                                "steps.pr.outputs.card": "DRE-303"})
            done = subprocess.run(["bash", "-c", body], cwd=td, capture_output=True,
                                  text=True, env={**os.environ, "STOPPED_BY": "refused"})
            self.assertEqual(done.returncode, 0, done.stderr)
            note = json.loads(log.read_text().splitlines()[0])[-1]
        self.assertIn("refused before anything was pushed", note)
        self.assertNotIn("Five", note)


class TheConflictInstructionExpectsTheGuard(unittest.TestCase):

    def test_the_instruction_names_the_guard_and_the_remedy(self):
        run = resolve._run([], merge_state="DIRTY")
        escalation = run["outputs"]["escalation"]
        self.assertIn("pipeline's guard", escalation)
        self.assertIn("reset", escalation)
        self.assertIn("ordinary commit", escalation)

    def test_the_instruction_forbids_bypassing_the_guard(self):
        run = resolve._run([], merge_state="DIRTY")
        escalation = run["outputs"]["escalation"]
        self.assertIn("--no-verify", escalation)
        self.assertIn("forbidden", escalation)


# --------------------------------------------------------------------------
# TDD commit discipline is unchanged
# --------------------------------------------------------------------------
class TheTddCheckIsUnchanged(unittest.TestCase):

    def _repo(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        return _Round(stack)

    def _check(self, ws):
        return subprocess.run(
            [sys.executable, str(SCRIPTS / "check_tdd_commits.py"), "origin/main", "HEAD"],
            cwd=str(ws.work), capture_output=True, text=True, env=ws.env())

    def test_it_skips_a_real_merge_with_the_base(self):
        ws = self._repo()
        ws.git("merge", "-q", "--no-edit", "origin/main")
        done = self._check(ws)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_it_reads_an_ordinary_code_commit_as_code(self):
        ws = self._repo()
        ws.write("other.py", "other = 1\n")
        ws.write("feature.py", "feature = 2\n")
        ws.git("commit", "-qm", MERGE_MESSAGE)
        done = self._check(ws)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
