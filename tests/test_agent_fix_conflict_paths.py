"""The conflict round merges the base by the repo's declaration first (DRE-10608).

THE FAULT (DeltaSolv PR #193 and PR #194, 2026-12-13). A conflict round
(`mode=conflict` from `scripts/resolve_fix_pr.sh`) handed the agent one
instruction and the agent merged and resolved however it judged: whole-side
resolutions that dropped drawings. DRE-10607 added `conflict_paths.py
prepare`, the deterministic merge by the repo's declaration; nothing ran it.

FIX UNDER TEST. `agent-fix.yml` gains one step, `Merge the base by the repo's
declaration` (`id: conflict_paths`), in conflict mode only, after the product
environment setup and before `Announce fix attempt`. It runs `prepare
--base origin/<base_ref> --round <attempt>`, publishes the answer as the step
output `answer`, copies the report to `.bureau-pipeline/conflict-plan.md` on
`committed` and `partial`, and to `$RUNNER_TEMP/conflict-stop-report.md`
(the output `report`) on `stop`. Its merge commit is made under `claude[bot]`,
set in the step's own `env:` because nothing else in the job has set a git
identity by then. Of the steps that existed before it, only its `stop`
answer is read, and only as a gate (DRE-10639,
tests/test_agent_fix_conflict_stop.py).

Every behavior below is proved by executing the step's own `run:` body with
its own `env:` in a scratch repository, never by reading the script's text.

Run: python3 -m pytest tests/test_agent_fix_conflict_paths.py -v
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_conflict_paths import (  # noqa: E402
    Repo,
    design_decl,
    drawing,
    generated_only,
    pen,
    round_repo,
    write_cmd,
)

AGENT_FIX = ROOT / ".github" / "workflows" / "agent-fix.yml"
STEP = "Merge the base by the repo's declaration"
BOT = "claude[bot] <41898282+claude[bot]@users.noreply.github.com>"
IDENTITY_VARS = ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL",
                 "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL")
PLAN = Path(".bureau-pipeline") / "conflict-plan.md"
STOP_REPORT = "conflict-stop-report.md"
ANSWERS = ("undeclared", "current", "stop", "committed", "partial")


def _steps() -> list:
    return yaml.safe_load(AGENT_FIX.read_text(encoding="utf-8"))["jobs"]["fix"]["steps"]


def _names() -> list:
    return [s.get("name") for s in _steps() if isinstance(s, dict)]


def _step(name: str) -> dict:
    found = [s for s in _steps() if isinstance(s, dict) and s.get("name") == name]
    assert len(found) == 1, f"agent-fix.yml has {len(found)} steps named {name!r}"
    return found[0]


# The step's `${{ }}` values, as `Resolve PR, mode, and attempt budget` gives
# them for round 1 of a pull request whose base is `main`.
VALUES = {
    "steps.pr.outputs.base_ref": "main",
    "steps.pr.outputs.attempt": "1",
}


def _substitute(text: str) -> str:
    def repl(m):
        key = m.group(1).strip()
        assert key in VALUES, f"harness has no value for ${{{{ {key} }}}}"
        return VALUES[key]
    out = re.sub(r"\$\{\{([^}]*)\}\}", repl, str(text))
    assert "${{" not in out
    return out


# --------------------------------------------------------------------------
# running the step: its own body, its own env, a runner with no git identity
# --------------------------------------------------------------------------
class Ran:
    def __init__(self, proc, outputs: dict, temp: Path):
        self.proc = proc
        self.outputs = outputs
        self.temp = temp

    @property
    def answer(self) -> str:
        return self.outputs.get("answer", "")

    @property
    def report(self) -> str:
        return self.outputs.get("report", "")


def _checkout(repo: Repo) -> Repo:
    """Make the scratch repository look like the fix job's checkout: the
    base at `origin/main`, the pipeline's scripts under `.bureau-pipeline/`
    and hidden from product git, and no git identity of its own."""
    repo.git("update-ref", "refs/remotes/origin/main", "main")
    pipeline = repo.path / ".bureau-pipeline"
    pipeline.mkdir()
    (pipeline / "scripts").symlink_to(ROOT / "scripts", target_is_directory=True)
    with open(repo.path / ".git" / "info" / "exclude", "a", encoding="utf-8") as fh:
        fh.write(".bureau-pipeline/\n")
    repo.git("config", "--unset", "user.name")
    repo.git("config", "--unset", "user.email")
    # Not an identity: it stops git guessing one from the account and host
    # (where the account has a full name, git would otherwise invent one),
    # so the only identity in play is the one the step brings.
    repo.git("config", "user.useConfigOnly", "true")
    return repo


def run_step(repo: Repo, tmp: Path, *, drop=()) -> Ran:
    step = _step(STEP)
    temp = tmp / "runner-temp"
    temp.mkdir(exist_ok=True)
    home = tmp / "home"
    home.mkdir(exist_ok=True)
    output = temp / "github-output"
    output.write_text("", encoding="utf-8")
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(home),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "RUNNER_TEMP": str(temp),
        "GITHUB_OUTPUT": str(output),
        "LC_ALL": "C.UTF-8",
    }
    for key, value in (step.get("env") or {}).items():
        if key not in drop:
            env[key] = _substitute(value)
    proc = subprocess.run(  # nosec B603 B607
        ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step["run"]],
        cwd=str(repo.path), env=env, capture_output=True, text=True, timeout=120)
    outputs = {}
    for line in output.read_text(encoding="utf-8").splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            outputs[key] = value
    return Ran(proc, outputs, temp)


def _state(repo: Repo):
    return (repo.head(), repo.git("diff", "--cached"), repo.git("diff"),
            repo.status(), repo.merging())


# --------------------------------------------------------------------------
# the step's place in the job
# --------------------------------------------------------------------------
def test_the_step_exists_once_with_its_id():
    assert _step(STEP)["id"] == "conflict_paths"


def test_it_sits_after_product_setup_and_before_the_announcement():
    names = _names()
    assert names.index("Product environment setup (optional)") < names.index(STEP)
    assert names.index(STEP) < names.index("Announce fix attempt")


def test_only_a_conflict_round_that_goes_runs_it():
    cond = re.sub(r"\s+", " ", str(_step(STEP)["if"]))
    assert "steps.pr.outputs.go == 'true'" in cond
    assert "steps.pr.outputs.mode == 'conflict'" in cond
    assert "always()" not in cond


def test_it_runs_prepare_on_origin_base_for_the_rounds_attempt():
    step = _step(STEP)
    assert "conflict_paths.py prepare" in step["run"]
    assert '--base "origin/$BASE_REF"' in step["run"]
    assert '--round "$ROUND"' in step["run"]
    assert re.sub(r"\s", "", step["env"]["BASE_REF"]) == "${{steps.pr.outputs.base_ref}}"
    assert re.sub(r"\s", "", step["env"]["ROUND"]) == "${{steps.pr.outputs.attempt}}"


def test_its_script_holds_no_expression():
    assert "${{" not in _step(STEP)["run"]


def test_the_identity_is_step_scoped():
    step = _step(STEP)
    assert step["env"]["GIT_AUTHOR_NAME"] == "claude[bot]"
    assert step["env"]["GIT_COMMITTER_NAME"] == "claude[bot]"
    assert step["env"]["GIT_AUTHOR_EMAIL"] == "41898282+claude[bot]@users.noreply.github.com"
    assert step["env"]["GIT_COMMITTER_EMAIL"] == "41898282+claude[bot]@users.noreply.github.com"
    assert "git config" not in step["run"]


@pytest.mark.parametrize("name", ["Announce fix attempt", "Fix", "Report"])
def test_an_existing_step_reads_only_the_stop_gate(name):
    """DRE-10639: they stand down on `stop`, and read nothing else of it."""
    step = _step(name)
    gate = "steps.conflict_paths.outputs.answer != 'stop'"
    assert gate in re.sub(r"\s+", " ", str(step["if"]))
    rest = {k: v for k, v in step.items() if k != "if"}
    assert "steps.conflict_paths" not in yaml.safe_dump(rest)
    assert re.sub(r"\s+", " ", str(step["if"])).count("steps.conflict_paths") == 1


# --------------------------------------------------------------------------
# committed: the merge is made, under claude[bot], and the plan is left
# --------------------------------------------------------------------------
def test_a_generated_only_conflict_commits_as_claude_bot(tmp_path):
    repo = _checkout(generated_only(tmp_path, write_cmd("build/out.txt", "rebuilt\n")))
    head = repo.head()
    got = run_step(repo, tmp_path)
    assert got.proc.returncode == 0, got.proc.stderr
    assert got.answer == "committed", (got.proc.stdout, got.proc.stderr)
    assert got.report == ""
    assert repo.git("log", "-1", "--format=%an <%ae>|%cn <%ce>") == f"{BOT}|{BOT}"
    assert repo.git("log", "-1", "--format=%s") == "merge: resolve conflicts with main (round 1)"
    assert repo.git("rev-parse", "HEAD^1") == head
    assert repo.git("rev-parse", "HEAD^2") == repo.git("rev-parse", "main")
    plan = (repo.path / PLAN).read_text(encoding="utf-8")
    assert plan.startswith("Merged `main` into this branch as "
                           f"`{repo.head()[:8]}`: merge: resolve conflicts with main (round 1).")
    assert "build/out.txt" in plan
    # step-scoped: nothing was written to git's config
    assert repo.git("config", "--get", "user.name", check=False) == ""
    assert repo.git("config", "--get", "user.email", check=False) == ""
    assert not (tmp_path / "home" / ".gitconfig").exists()


def test_without_the_four_variables_the_step_cannot_commit(tmp_path):
    repo = _checkout(generated_only(tmp_path, write_cmd("build/out.txt", "rebuilt\n")))
    before = _state(repo)
    got = run_step(repo, tmp_path, drop=IDENTITY_VARS)
    assert got.proc.returncode != 0
    assert got.answer == ""
    # git refuses for want of an identity (`git merge` asks for the
    # committer's before it starts, so the round never reaches its commit)
    assert "identity unknown" in got.proc.stderr, got.proc.stderr
    assert repo.git("log", "-1", "--format=%s") == "branch work"
    # a crash leaves the branch at its head, with no merge in progress
    assert _state(repo) == before
    assert not (repo.path / PLAN).exists()


def test_a_crash_after_the_merge_started_leaves_the_branch_at_its_head(tmp_path):
    # `prepare` started its merge and its commit then failed: it exits 2 with
    # no answer and the merge still in progress. The step aborts that merge.
    repo = _checkout(generated_only(tmp_path, write_cmd("build/out.txt", "rebuilt\n")))
    hook = repo.path / ".git" / "hooks" / "pre-commit"
    hook.write_text("#!/bin/sh\necho refused by the test hook >&2\nexit 1\n", encoding="utf-8")
    hook.chmod(0o755)
    before = _state(repo)
    got = run_step(repo, tmp_path)
    assert got.proc.returncode != 0
    assert "git commit failed" in got.proc.stderr, got.proc.stderr
    assert got.answer == ""
    assert _state(repo) == before
    assert not repo.merging()
    assert not (repo.path / PLAN).exists()


# --------------------------------------------------------------------------
# partial: the merge is left in progress, and the plan says what is left
# --------------------------------------------------------------------------
def test_a_partial_merge_leaves_the_plan_and_the_merge(tmp_path):
    repo = round_repo(
        tmp_path, decl={"design_sources": [], "generated": ["build/"],
                        "rebuild": write_cmd("build/out.txt", "rebuilt\n")},
        base_files={"build/out.txt": "v0\n", "src/a.txt": "a\n"},
        main_files={"build/out.txt": "v-main\n", "src/a.txt": "a-main\n"},
        branch_files={"build/out.txt": "v-branch\n", "src/a.txt": "a-branch\n"})
    repo = _checkout(repo)
    head = repo.head()
    got = run_step(repo, tmp_path)
    assert got.proc.returncode == 0, got.proc.stderr
    assert got.answer == "partial"
    assert got.report == ""
    assert repo.head() == head and repo.merging()
    plan = (repo.path / PLAN).read_text(encoding="utf-8")
    assert "src/a.txt" in plan and "build/out.txt" in plan
    assert "conflict_paths.py rebuild --base origin/main" in plan


# --------------------------------------------------------------------------
# stop: published, never acted on
# --------------------------------------------------------------------------
def test_a_stop_is_published_and_the_branch_is_left_at_its_head(tmp_path):
    repo = round_repo(
        tmp_path, decl=design_decl(drawings=False),
        base_files={"design/app.pen": pen(drawing("t1", "TabItem"), drawing("e1", "EventsTab"))},
        main_files={"design/app.pen": pen(drawing("t1", "TabItem", width=11), drawing("e1", "EventsTab"))},
        branch_files={"design/app.pen": pen(drawing("t1", "TabItem"), drawing("e1", "EventsTab", color="blue"))})
    repo = _checkout(repo)
    before = _state(repo)
    got = run_step(repo, tmp_path)
    assert got.proc.returncode == 0, got.proc.stderr
    assert got.answer == "stop"
    assert got.report == str(got.temp / STOP_REPORT)
    report = Path(got.report).read_text(encoding="utf-8")
    assert report.splitlines()[0].startswith("✋ conflict-stop @")
    assert "design/app.pen" in report
    assert _state(repo) == before
    assert not repo.merging()
    assert not (repo.path / PLAN).exists()


# --------------------------------------------------------------------------
# current and undeclared: nothing to do, and nothing done
# --------------------------------------------------------------------------
def test_a_branch_that_already_holds_the_base_is_current(tmp_path):
    repo = generated_only(tmp_path, write_cmd("build/out.txt", "rebuilt\n"))
    repo.git("merge", "-q", "-X", "ours", "--no-edit", "main")
    repo = _checkout(repo)
    before = _state(repo)
    got = run_step(repo, tmp_path)
    assert got.proc.returncode == 0, got.proc.stderr
    assert got.answer == "current"
    assert got.report == ""
    assert _state(repo) == before
    assert not (repo.path / PLAN).exists()


def test_a_repo_with_no_declaration_is_untouched(tmp_path):
    repo = round_repo(tmp_path, base_files={"x.txt": "0\n"},
                      main_files={"x.txt": "main\n"},
                      branch_files={"x.txt": "branch\n"})
    repo = _checkout(repo)
    before = _state(repo)
    got = run_step(repo, tmp_path)
    assert got.proc.returncode == 0, got.proc.stderr
    assert got.answer == "undeclared"
    assert got.report == ""
    assert _state(repo) == before
    assert not (repo.path / PLAN).exists()


def test_every_answer_the_step_publishes_is_one_of_the_five():
    # the contract the three sibling cards read, spelled where they read it:
    # the `case` arms over `$ANSWER` name exactly the five, and the one
    # catch-all is the crash path (no answer), never a sixth answer
    run = _step(STEP)["run"]
    body = re.search(r'case "\$ANSWER" in\n(.*?)\n\s*esac', run, re.S)
    assert body, "the step has no `case \"$ANSWER\" in … esac`"
    labels = re.findall(r"^\s*([^\s()#][^()\n]*)\)\s*$", body.group(1), re.M)
    arms = [a.strip() for label in labels for a in label.split("|")]
    assert "*" in arms, "the step has no catch-all for a crash"
    arms.remove("*")
    assert sorted(arms) == sorted(ANSWERS), arms
