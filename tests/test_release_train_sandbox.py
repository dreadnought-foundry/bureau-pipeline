"""The release train reads a project's sandbox and prints its check beside
production (DRE-9831).

THE SHAPE. A caller's `.github/bureau/release.json` may name its sandbox in
one top-level key, `"sandbox": "<roster slug>"`. Once per `plan` run of such a
project the train reads the sandbox's default-branch head and the push runs
GitHub records on it, decides one of `green`, `red`, `pending`, `absent` or
`unknown`, and prints ONE line after every surface line:

    release-train: sandbox <caller> <sandbox> — <state> at <short sha|none>:
        <detail>; beside production, never a hold

It is a report and nothing else. It changes no surface's decision, no matrix
entry, no record and no exit code — the CEO's choice on epic DRE-9793 was a
check beside production, not a stage before it, and these tests pin exactly
that: a red sandbox leaves the train byte for byte as it was.

The fixtures are the `tests/test_release_train_decision.py` ones: a real git
repository with three surfaces, three different answers in one plan, and a
fake `gh` on PATH that answers the sandbox reads from GitHub-shaped payloads
and logs which token each read carried.

Run: python3 -m pytest tests/test_release_train_sandbox.py -v
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import release_train  # noqa: E402

CALLER = "dreadnought-foundry/demo"
SLUG = "agent-bureau-demo"
SANDBOX = "dreadnought-foundry/agent-bureau-demo"
SANDBOX_SHA = "abcdef1234567890abcdef1234567890abcdef12"

#: The no-sandbox plan as `main` printed it before this card — captured from
#: the unmodified module by `_golden_run` and committed with the first test.
GOLDEN = ROOT / "tests" / "fixtures" / "release-train-no-sandbox-plan.json"

#: Where each sandbox read goes — three at most, in this order.
REPO_PATH = f"repos/{SANDBOX}"
HEAD_PATH = f"repos/{SANDBOX}/commits/main"
RUNS_PATH = f"repos/{SANDBOX}/actions/runs?head_sha={SANDBOX_SHA}&per_page=100"


# --------------------------------------------------------------------------
# The fixtures: a real git repository, and a fake `gh` on PATH.
# --------------------------------------------------------------------------

def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True,
                          capture_output=True, text=True).stdout.strip()


def _head(repo):
    return _git(repo, "rev-parse", "HEAD")


def pt(year, month, day, hour, minute=0):
    return datetime(year, month, day, hour, minute, tzinfo=release_train.PT)


SCRIPT = """#!/usr/bin/env bash
set -euo pipefail
echo "releasing $2 at $RELEASE_SHA"
"""


def _declared(name, **over):
    data = {
        "tag_series": [f"{name}/v*"],
        "paths": [f"{name}/"],
        "script": f"infra/release-{name}.sh",
        "rollback": f"make rollback-{name} VERSION=<tag>",
        "spacing_minutes": 0,
        "window": "always",
        "auto": True,
        "identity": f"{name}-release",
        "record": "tag",
    }
    data.update(over)
    return data


def _surfaces():
    return {
        "alpha": _declared("alpha"),
        "bravo": _declared("bravo"),
        "charlie": _declared("charlie", auto=False),
    }


def _three_surface_repo(tmp_path):
    """`alpha` is behind and its walk chooses a commit, `bravo` reads
    current, and `charlie` is `auto: false` — three answers in one plan."""
    repo = tmp_path / "caller"
    (repo / "infra").mkdir(parents=True)
    for name in ("alpha", "bravo", "charlie"):
        (repo / name).mkdir()
        (repo / name / "app.txt").write_text("v1\n")
        (repo / "infra" / f"release-{name}.sh").write_text(SCRIPT)
        (repo / "infra" / f"release-{name}.sh").chmod(0o755)
    _git(repo.parent, "init", "-q", "-b", "main", str(repo))
    _git(repo, "config", "user.email", "train@example.com")
    _git(repo, "config", "user.name", "Release Train")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "the caller, as it stands")
    for name in ("bravo", "charlie"):
        _git(repo, "tag", "-a", f"{name}/v0", "-m", "released")
    (repo / "alpha" / "app.txt").write_text("v2\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "a change alpha is behind on")
    return repo


def _release_json(tmp_path, name, **top):
    """A `release.json` OUTSIDE the caller's checkout, so two plans over the
    same commit can differ by the `sandbox` key alone (`--file` is a path)."""
    path = tmp_path / name
    path.write_text(json.dumps({"surfaces": _surfaces(), **top}, indent=2) + "\n")
    return path


#: A `gh` that answers from a JSON table keyed by the API path, and logs every
#: call as one JSON line: the token it carried and its arguments. An entry
#: `{"fail": "<stderr>"}` is a refused read.
_FAKE_GH = """#!{python}
import json, os, sys
args = sys.argv[1:]
with open({log!r}, "a") as fh:
    fh.write(json.dumps({{"token": os.environ.get("GH_TOKEN", ""),
                         "args": args}}) + "\\n")
path = next(a for a in args[1:] if not a.startswith("-"))
table = json.load(open({table!r}))
answer = table.get(path)
if answer is None:
    for prefix, value in table.items():
        if prefix.endswith("*") and path.startswith(prefix[:-1]):
            answer = value
            break
if answer is None:
    sys.stderr.write("gh: Not Found (HTTP 404)\\n")
    sys.exit(1)
if isinstance(answer, dict) and "fail" in answer:
    sys.stderr.write(answer["fail"] + "\\n")
    sys.exit(1)
sys.stdout.write(answer if isinstance(answer, str) else json.dumps(answer))
"""


def _fake_gh(tmp_path, monkeypatch, table):
    log = tmp_path / "gh-calls.jsonl"
    data = tmp_path / "gh-table.json"
    data.write_text(json.dumps(table))
    binary = tmp_path / "bin"
    binary.mkdir(exist_ok=True)
    (binary / "gh").write_text(_FAKE_GH.format(
        python=sys.executable, log=str(log), table=str(data)))
    (binary / "gh").chmod(0o755)
    monkeypatch.setenv("PATH", f"{binary}:{os.environ['PATH']}")
    return log


def _calls(log):
    if not Path(log).exists():
        return []
    return [json.loads(line) for line in Path(log).read_text().splitlines()]


def _api_path(call):
    return next(a for a in call["args"][1:] if not a.startswith("-"))


def _run(name, conclusion, status="completed", *, event="push", path=None):
    return {"id": abs(hash((name, event))) % 10**9, "name": name,
            "path": path or f".github/workflows/{name.lower()}.yml",
            "event": event, "status": status, "conclusion": conclusion,
            "head_sha": SANDBOX_SHA}


def _sandbox_table(runs, *, fail=None, branch="main"):
    """The three reads GitHub answers for the sandbox: the repository, its
    default branch's head, and the workflow runs on that head. `branch` is
    the default branch the repository read reports, and the only branch
    whose head the table answers for."""
    table = {
        REPO_PATH: {"full_name": SANDBOX, "default_branch": branch,
                    "private": True},
        f"repos/{SANDBOX}/commits/{branch}": {
            "sha": SANDBOX_SHA, "commit": {"message": "the head"}},
        RUNS_PATH: {"total_count": len(runs), "workflow_runs": runs},
    }
    if fail:
        table[fail[0]] = {"fail": fail[1]}
    return table


def _env(monkeypatch, tmp_path, *, token="sandbox-read-token"):
    monkeypatch.delenv(release_train.ENV_HOLD, raising=False)
    monkeypatch.delenv("GITHUB_SHA", raising=False)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.delenv("LINEAR_API_KEY", raising=False)
    monkeypatch.setenv("GITHUB_REPOSITORY", CALLER)
    monkeypatch.setenv("GH_TOKEN", "the-callers-own-token")
    monkeypatch.setenv("SANDBOX_GH_TOKEN", token)
    out = tmp_path / "github_output"
    if out.exists():
        out.unlink()
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    return out


def _plan(repo, release_json, monkeypatch, capsys, *, checks="green",
          extra=(), stub_checks=True):
    """One `plan` run through the CLI. Returns what a run shows: the exit
    code, stdout, the `matrix` output, and every decision the run handed to
    `_record_decision` (which is recorded here rather than POSTed)."""
    recorded = []

    def record(decision, **kw):
        recorded.append((kw["entry"].name, decision, kw["phase"], kw["sha"],
                         kw["head"], kw["deployed"]))
        return "decision recorded: test"

    monkeypatch.setattr(release_train, "_now", lambda: pt(2026, 9, 24, 10))
    monkeypatch.setattr(release_train, "_record_decision", record)
    if stub_checks:
        answer = release_train.read_checks([{
            "name": "ci", "status": "completed",
            "conclusion": "success" if checks == "green" else "failure"}])
        monkeypatch.setattr(release_train, "fetch_checks",
                            lambda _repo, _sha: answer)
    capsys.readouterr()
    code = release_train.main([
        "--repo", CALLER, "--repo-root", str(repo), "--file", str(release_json),
        "plan", "--head", _head(repo), *extra,
    ])
    out = capsys.readouterr().out
    output = Path(os.environ["GITHUB_OUTPUT"])
    lines = output.read_text().splitlines() if output.exists() else []
    matrix = next((json.loads(l.partition("=")[2]) for l in lines
                   if l.startswith("matrix=")), None)
    if output.exists():
        output.unlink()
    return code, out, matrix, recorded


def _sandbox_lines(out):
    return [l for l in out.splitlines()
            if l.startswith(f"{release_train.TAG}: sandbox")]


def _surface_lines(out):
    """Every line the run printed that is not the sandbox's own — the lines
    the train printed for its surfaces."""
    return [l for l in out.splitlines()
            if not l.startswith(f"{release_train.TAG}: sandbox")
            and "title=Sandbox not read" not in l]


def _line(state, sha, detail):
    """The contract's line, spelled out here rather than built by the
    module, so a drift in either is a red test."""
    return (f"release-train: sandbox {CALLER} {SANDBOX} — {state} at {sha}: "
            f"{detail}; beside production, never a hold")


def _normalised(repo, text):
    """Every commit id in `text` replaced by its position on the caller's
    history, so the golden does not depend on when the fixture was made."""
    shas = _git(repo, "rev-list", "--all").split()
    for i, sha in enumerate(shas):
        text = text.replace(sha, f"<commit {i}>")
    for i, sha in enumerate(shas):
        text = text.replace(sha[:7], f"<commit {i}>")
    return text


def _golden_run(tmp_path, monkeypatch, capsys):
    """The no-sandbox plan, as the golden records it."""
    repo = _three_surface_repo(tmp_path)
    plain = _release_json(tmp_path, "plain.json")
    _env(monkeypatch, tmp_path)
    code, out, matrix, _ = _plan(repo, plain, monkeypatch, capsys)
    return {
        "stdout": _normalised(repo, out),
        "matrix": json.loads(_normalised(repo, json.dumps(matrix))),
        "exit": code,
    }


# --------------------------------------------------------------------------
# 1. A project with no sandbox behaves exactly as it did.
# --------------------------------------------------------------------------

def test_no_sandbox_key_runs_the_plan_exactly_as_main_did(
        tmp_path, monkeypatch, capsys):
    called = []
    monkeypatch.setattr(release_train, "fetch_sandbox",
                        lambda *a, **kw: called.append(a) or None,
                        raising=False)
    found = _golden_run(tmp_path, monkeypatch, capsys)

    assert called == [], "the sandbox reader ran for a project with no sandbox"
    assert not _sandbox_lines(found["stdout"])
    assert found == json.loads(GOLDEN.read_text())


# --------------------------------------------------------------------------
# 2. One line per state, exactly the contract's.
# --------------------------------------------------------------------------

GREEN_RUNS = [
    _run("CI", "success"),
    _run("Deploy", "skipped"),
    # Neither counts: a hand dispatch is not the push, and the critic's own
    # workflow is in IGNORED_WORKFLOWS whatever event it ran on.
    _run("CI", "failure", event="workflow_dispatch"),
    _run("QA review", "failure", path=".github/workflows/qa-review.yml"),
]

STATES = {
    "green": (GREEN_RUNS, "green", "abcdef1", "2 push runs green at the head"),
    "red": ([_run("CI", "failure"), _run("Deploy", "timed_out"),
             _run("Lint", "success"), _run("Docs", None, "in_progress")],
            "red", "abcdef1",
            "`CI` concluded failure, `Deploy` concluded timed_out"),
    "pending": ([_run("CI", None, "in_progress"), _run("Deploy", None, "queued"),
                 _run("Lint", "success")],
                "pending", "abcdef1",
                "`CI` is still in_progress, `Deploy` is still queued"),
    "absent": ([_run("CI", "success", event="workflow_dispatch"),
                _run("Medic", "failure", event="schedule")],
               "absent", "abcdef1", "no push run has reported on the head"),
}


@pytest.mark.parametrize("name", sorted(STATES))
def test_each_state_prints_the_contract_line(name, tmp_path, monkeypatch, capsys):
    runs, state, sha, detail = STATES[name]
    repo = _three_surface_repo(tmp_path)
    sandboxed = _release_json(tmp_path, "sandboxed.json", sandbox=SLUG)
    _env(monkeypatch, tmp_path)
    _fake_gh(tmp_path, monkeypatch, _sandbox_table(runs))

    code, out, _, _ = _plan(repo, sandboxed, monkeypatch, capsys)

    assert code == 0
    assert _sandbox_lines(out) == [_line(state, sha, detail)]
    # Printed once, AFTER every surface line.
    lines = out.splitlines()
    assert lines[-1] == _line(state, sha, detail)
    assert "::warning title=Sandbox not read" not in out


def test_unknown_with_no_token_warns_and_reads_nothing(
        tmp_path, monkeypatch, capsys):
    repo = _three_surface_repo(tmp_path)
    plain = _release_json(tmp_path, "plain.json")
    sandboxed = _release_json(tmp_path, "sandboxed.json", sandbox=SLUG)
    _env(monkeypatch, tmp_path, token="")
    log = _fake_gh(tmp_path, monkeypatch, _sandbox_table(GREEN_RUNS))

    plain_code, _, _, _ = _plan(repo, plain, monkeypatch, capsys)
    code, out, _, _ = _plan(repo, sandboxed, monkeypatch, capsys)

    detail = ("no sandbox read token — the caller stub passes no "
              "BUREAU_APP_ID, or it did not mint")
    assert _sandbox_lines(out) == [_line("unknown", "none", detail)]
    warnings = [l for l in out.splitlines() if l.startswith("::warning")]
    assert len(warnings) == 1
    assert warnings[0].startswith("::warning title=Sandbox not read::")
    assert SANDBOX in warnings[0]
    assert code == plain_code == 0
    # An empty token reads nothing at all — never the caller's token instead.
    assert not [c for c in _calls(log) if SANDBOX in _api_path(c)]


def test_unset_token_is_unknown_too(tmp_path, monkeypatch, capsys):
    repo = _three_surface_repo(tmp_path)
    sandboxed = _release_json(tmp_path, "sandboxed.json", sandbox=SLUG)
    _env(monkeypatch, tmp_path)
    monkeypatch.delenv("SANDBOX_GH_TOKEN")
    _fake_gh(tmp_path, monkeypatch, _sandbox_table(GREEN_RUNS))

    code, out, _, _ = _plan(repo, sandboxed, monkeypatch, capsys)

    assert code == 0
    [line] = _sandbox_lines(out)
    assert " — unknown at none: no sandbox read token" in line


@pytest.mark.parametrize("failing,sha", [
    (REPO_PATH, "none"), (HEAD_PATH, "none"), (RUNS_PATH, "abcdef1")])
def test_a_failed_read_is_unknown_never_green(
        failing, sha, tmp_path, monkeypatch, capsys):
    repo = _three_surface_repo(tmp_path)
    sandboxed = _release_json(tmp_path, "sandboxed.json", sandbox=SLUG)
    _env(monkeypatch, tmp_path)
    stderr = "gh: Server Error (HTTP 502)"
    _fake_gh(tmp_path, monkeypatch,
             _sandbox_table(GREEN_RUNS, fail=(failing, stderr)))

    code, out, _, _ = _plan(repo, sandboxed, monkeypatch, capsys)

    assert code == 0
    assert _sandbox_lines(out) == [_line(
        "unknown", sha, f"gh could not read {failing}: {stderr}")]
    assert "green" not in _sandbox_lines(out)[0].split(" — ")[1].split(":")[0]
    warnings = [l for l in out.splitlines()
                if l.startswith("::warning title=Sandbox not read::")]
    assert len(warnings) == 1 and stderr in warnings[0]


def test_a_multi_line_gh_error_is_still_one_line(tmp_path, monkeypatch, capsys):
    """`gh` can say several lines on stderr; the sandbox line stays ONE."""
    repo = _three_surface_repo(tmp_path)
    sandboxed = _release_json(tmp_path, "sandboxed.json", sandbox=SLUG)
    _env(monkeypatch, tmp_path)
    stderr = "gh: Not Found (HTTP 404)\n  more detail\tthan one line"
    _fake_gh(tmp_path, monkeypatch,
             _sandbox_table(GREEN_RUNS, fail=(HEAD_PATH, stderr)))

    code, out, _, _ = _plan(repo, sandboxed, monkeypatch, capsys)

    assert code == 0
    assert _sandbox_lines(out) == [_line(
        "unknown", "none",
        f"gh could not read {HEAD_PATH}: gh: Not Found (HTTP 404) more "
        f"detail than one line")]
    assert not [l for l in out.splitlines()
                if l.startswith("  more detail") or l.startswith("more detail")]


def test_no_gh_at_all_is_unknown(tmp_path, monkeypatch, capsys):
    """A runner without the CLI is a failed read like any other."""
    repo = _three_surface_repo(tmp_path)
    sandboxed = _release_json(tmp_path, "sandboxed.json", sandbox=SLUG)
    _env(monkeypatch, tmp_path)
    monkeypatch.setattr(release_train.subprocess, "run",
                        _no_gh(release_train.subprocess.run))

    code, out, _, _ = _plan(repo, sandboxed, monkeypatch, capsys)

    assert code == 0
    [line] = _sandbox_lines(out)
    assert " — unknown at none: " in line


def _no_gh(real):
    def run(argv, *a, **kw):
        if argv and argv[0] == "gh":
            raise FileNotFoundError(2, "No such file or directory", "gh")
        return real(argv, *a, **kw)
    return run


# --------------------------------------------------------------------------
# 3. The sandbox never changes the train.
# --------------------------------------------------------------------------

@pytest.mark.parametrize("state", ["red", "pending", "absent", "green"])
@pytest.mark.parametrize("checks", ["green", "red"])
def test_a_sandbox_check_never_changes_a_release(
        state, checks, tmp_path, monkeypatch, capsys):
    """The same plan, with and without the `sandbox` key: every surface
    line, the matrix, every decision recorded and the exit code are the
    same. A red sandbox does not stop the train, and a green one does not
    rescue a refusal."""
    repo = _three_surface_repo(tmp_path)
    plain = _release_json(tmp_path, "plain.json")
    sandboxed = _release_json(tmp_path, "sandboxed.json", sandbox=SLUG)
    _env(monkeypatch, tmp_path)
    _fake_gh(tmp_path, monkeypatch, _sandbox_table(STATES[state][0]))

    before = _plan(repo, plain, monkeypatch, capsys, checks=checks)
    after = _plan(repo, sandboxed, monkeypatch, capsys, checks=checks)

    code, out, matrix, recorded = after
    assert _sandbox_lines(out) == [_line(*STATES[state][1:])]
    assert _surface_lines(out) == _surface_lines(before[1])
    assert matrix == before[2]
    assert recorded == before[3]
    assert code == before[0]
    assert code == (0 if checks == "green" else 1)
    # The plan has something in every lane, so "unchanged" is not vacuous.
    assert matrix == ([{"surface": "alpha", "sha": _head(repo)}]
                      if checks == "green" else [])
    assert [r[0] for r in recorded] == (["bravo", "charlie"] if checks == "green"
                                        else ["alpha", "bravo", "charlie"])


def test_the_sandbox_is_never_recorded_as_a_decision(
        tmp_path, monkeypatch, capsys):
    repo = _three_surface_repo(tmp_path)
    sandboxed = _release_json(tmp_path, "sandboxed.json", sandbox=SLUG)
    _env(monkeypatch, tmp_path)
    log = _fake_gh(tmp_path, monkeypatch, _sandbox_table(STATES["red"][0]))

    _, _, _, recorded = _plan(repo, sandboxed, monkeypatch, capsys)

    assert [r[0] for r in recorded] == ["bravo", "charlie"]
    # No deployment, no deployment status: nothing the sandbox read POSTs.
    for call in _calls(log):
        assert "--method" not in call["args"], call
        assert "deployments" not in _api_path(call), call


def test_the_line_is_printed_under_the_brake(tmp_path, monkeypatch, capsys):
    repo = _three_surface_repo(tmp_path)
    sandboxed = _release_json(tmp_path, "sandboxed.json", sandbox=SLUG)
    _env(monkeypatch, tmp_path)
    monkeypatch.setenv(release_train.ENV_HOLD, "the CEO braked the fleet")
    _fake_gh(tmp_path, monkeypatch, _sandbox_table(STATES["red"][0]))

    code, out, matrix, _ = _plan(repo, sandboxed, monkeypatch, capsys)

    assert code == 0 and matrix == []
    held = [l for l in out.splitlines() if l.startswith("release-train: held ")]
    assert len(held) == 3
    assert _sandbox_lines(out) == [_line(*STATES["red"][1:])]
    assert out.splitlines()[-1] == _line(*STATES["red"][1:])


def test_the_line_is_printed_on_a_dispatch_naming_one_surface(
        tmp_path, monkeypatch, capsys):
    repo = _three_surface_repo(tmp_path)
    sandboxed = _release_json(tmp_path, "sandboxed.json", sandbox=SLUG)
    _env(monkeypatch, tmp_path)
    _fake_gh(tmp_path, monkeypatch, _sandbox_table(GREEN_RUNS))

    code, out, _, recorded = _plan(repo, sandboxed, monkeypatch, capsys,
                                   extra=("--surface", "bravo"))

    assert code == 0
    assert [r[0] for r in recorded] == ["bravo"]
    assert _sandbox_lines(out) == [_line(*STATES["green"][1:])]


# --------------------------------------------------------------------------
# 4. The token: the sandbox reads carry SANDBOX_GH_TOKEN, nothing else does.
# --------------------------------------------------------------------------

def test_the_sandbox_reads_carry_the_sandbox_token_and_no_surface_read_does(
        tmp_path, monkeypatch, capsys):
    repo = _three_surface_repo(tmp_path)
    sandboxed = _release_json(tmp_path, "sandboxed.json", sandbox=SLUG)
    _env(monkeypatch, tmp_path, token="sandbox-read-token")
    head = _head(repo)
    table = _sandbox_table(GREEN_RUNS)
    # The caller's own green-at-SHA reads, answered as `--jq` would print
    # them: one object per line.
    table[f"repos/{CALLER}/commits/{head}/check-runs?per_page=100"] = json.dumps(
        {"name": "ci", "status": "completed", "conclusion": "success",
         "check_suite": {"id": 7}})
    table[f"repos/{CALLER}/actions/runs?head_sha={head}&per_page=100"] = json.dumps(
        {"id": 1, "name": "CI", "path": ".github/workflows/ci.yml",
         "event": "push", "status": "completed", "conclusion": "success",
         "check_suite_id": 7})
    log = _fake_gh(tmp_path, monkeypatch, table)

    code, out, matrix, _ = _plan(repo, sandboxed, monkeypatch, capsys,
                                 stub_checks=False)

    assert code == 0
    assert matrix == [{"surface": "alpha", "sha": head}]
    calls = _calls(log)
    sandbox_reads = [c for c in calls if _api_path(c).startswith(REPO_PATH)]
    surface_reads = [c for c in calls if not _api_path(c).startswith(REPO_PATH)]
    assert [_api_path(c) for c in sandbox_reads] == [REPO_PATH, HEAD_PATH,
                                                     RUNS_PATH]
    assert {c["token"] for c in sandbox_reads} == {"sandbox-read-token"}
    assert surface_reads, "the walk read no check — the test proves nothing"
    assert {c["token"] for c in surface_reads} == {"the-callers-own-token"}
    assert _sandbox_lines(out) == [_line(*STATES["green"][1:])]


def test_the_head_is_read_on_the_branch_the_sandbox_names(
        tmp_path, monkeypatch, capsys):
    """The head read follows the repository read's `default_branch`, never
    an assumed `main`: a sandbox whose default branch is named otherwise
    (as `EveryBite/atlas`'s is) is read at that branch's head, or it is a
    confident line about a commit nobody checked."""
    repo = _three_surface_repo(tmp_path)
    sandboxed = _release_json(tmp_path, "sandboxed.json", sandbox=SLUG)
    _env(monkeypatch, tmp_path)
    branch = "release/main"
    table = _sandbox_table(GREEN_RUNS, branch=branch)
    # `main` answers too, with another head, so a read that assumed `main`
    # would print a confident line about the wrong commit rather than fail.
    table[HEAD_PATH] = {"sha": "0" * 40, "commit": {"message": "not the head"}}
    log = _fake_gh(tmp_path, monkeypatch, table)

    code, out, _, _ = _plan(repo, sandboxed, monkeypatch, capsys)

    assert code == 0
    sandbox_reads = [_api_path(c) for c in _calls(log)
                     if _api_path(c).startswith(REPO_PATH)]
    assert sandbox_reads == [
        REPO_PATH, f"repos/{SANDBOX}/commits/{branch}", RUNS_PATH]
    assert _sandbox_lines(out) == [_line(*STATES["green"][1:])]


# --------------------------------------------------------------------------
# 5. The schema: the key is a roster slug in the caller's own organization.
# --------------------------------------------------------------------------

def _schema(sandbox, repo="dreadnought-foundry/agent-bureau"):
    return release_train.check_schema(
        {"surfaces": _surfaces(), "sandbox": sandbox}, repo=repo)


def test_the_agent_bureau_sandbox_passes():
    assert _schema("agent-bureau-demo") == []


def test_no_sandbox_key_passes():
    assert release_train.check_schema(
        {"surfaces": _surfaces()}, repo="dreadnought-foundry/agent-bureau") == []


@pytest.mark.parametrize("value", [7, "", None, ["agent-bureau-demo"],
                                   {"slug": "agent-bureau-demo"}, True])
def test_a_sandbox_that_is_not_a_non_empty_string_is_refused(value):
    problems = _schema(value)
    assert len(problems) == 1, problems
    assert problems[0].startswith("sandbox:"), problems
    assert "non-empty string" in problems[0]


def test_a_sandbox_the_roster_does_not_carry_is_refused():
    [problem] = _schema("no-such-sandbox")
    assert problem.startswith("sandbox:")
    assert "no-such-sandbox" in problem and "config/repo-map.json" in problem


def test_a_sandbox_in_another_organization_is_refused():
    # `atlas` is EveryBite's — a sandbox lives in its project's own org.
    [problem] = _schema("atlas")
    assert problem.startswith("sandbox:")
    assert "EveryBite/atlas" in problem and "dreadnought-foundry" in problem


def test_a_sandbox_that_is_the_caller_itself_is_refused():
    [problem] = _schema("agent-bureau")
    assert problem.startswith("sandbox:")
    assert "dreadnought-foundry/agent-bureau" in problem and "itself" in problem


@pytest.mark.parametrize("slug", ["atlas", "agent-bureau"])
def test_with_no_repo_the_checks_against_the_caller_are_skipped(slug):
    """A local `schema` run without `--repo` cannot ask whether the sandbox
    shares the caller's organization or is the caller, and does not refuse
    a file for either: `atlas` (another organization) and `agent-bureau`
    (a caller naming itself) both pass when no caller is named."""
    assert release_train.check_schema(
        {"surfaces": _surfaces(), "sandbox": slug}) == []


def test_with_no_repo_a_slug_the_roster_does_not_carry_is_still_refused():
    """The skip is the two caller checks and nothing else."""
    [problem] = release_train.check_schema(
        {"surfaces": _surfaces(), "sandbox": "no-such-sandbox"})
    assert problem.startswith("sandbox:")
    assert "no-such-sandbox" in problem and "config/repo-map.json" in problem


def test_the_roster_is_read_through_fleet_roster(tmp_path, monkeypatch):
    roster = tmp_path / "repo-map.json"
    roster.write_text(json.dumps({"demo-sandbox": "dreadnought-foundry/demo-sb",
                                  "demo": CALLER}))
    monkeypatch.setattr(release_train, "FLEET_MAP", roster)
    assert _schema("demo-sandbox", repo=CALLER) == []
    [problem] = _schema("agent-bureau-demo", repo=CALLER)
    assert problem.startswith("sandbox:")


def test_the_schema_cli_refuses_a_sandbox_naming_it(tmp_path, capsys):
    repo = _three_surface_repo(tmp_path)
    bad = _release_json(tmp_path, "bad.json", sandbox="atlas")
    good = _release_json(tmp_path, "good.json", sandbox=SLUG)
    argv = ["--repo", "dreadnought-foundry/agent-bureau",
            "--repo-root", str(repo)]
    code = release_train.main([*argv, "--file", str(bad), "schema"])
    out = capsys.readouterr().out
    assert code == 1
    assert out.splitlines()[1:] == [out.splitlines()[1]]
    assert out.splitlines()[1].startswith("  sandbox:")
    assert release_train.main([*argv, "--file", str(good), "schema"]) == 0


def test_the_plan_refuses_a_malformed_sandbox_before_reading_it(
        tmp_path, monkeypatch, capsys):
    repo = _three_surface_repo(tmp_path)
    bad = _release_json(tmp_path, "bad.json", sandbox="atlas")
    _env(monkeypatch, tmp_path)
    log = _fake_gh(tmp_path, monkeypatch, {})

    code, out, _, _ = _plan(repo, bad, monkeypatch, capsys)

    assert code == 1
    assert "  sandbox:" in out
    assert not _sandbox_lines(out)
    assert _calls(log) == []


# --------------------------------------------------------------------------
# 6. `sandbox-repo`: which repository the workflow mints a read token for.
# --------------------------------------------------------------------------

def _sandbox_repo(tmp_path, monkeypatch, capsys, release_json,
                  repo="dreadnought-foundry/agent-bureau"):
    out = _env(monkeypatch, tmp_path)
    capsys.readouterr()
    code = release_train.main(["--repo", repo, "--file", str(release_json),
                               "sandbox-repo"])
    printed = capsys.readouterr().out
    outputs = dict(l.split("=", 1) for l in out.read_text().splitlines())
    return code, printed, outputs


def test_sandbox_repo_names_the_declared_sandbox(tmp_path, monkeypatch, capsys):
    declared = _release_json(tmp_path, "declared.json", sandbox=SLUG)
    code, printed, outputs = _sandbox_repo(tmp_path, monkeypatch, capsys, declared)
    assert code == 0
    assert outputs == {"repo": SANDBOX, "name": "agent-bureau-demo"}
    [line] = printed.splitlines()
    assert line.startswith("release-train: sandbox-repo")
    assert SANDBOX in line


def test_sandbox_repo_is_empty_with_no_key(tmp_path, monkeypatch, capsys):
    plain = _release_json(tmp_path, "plain.json")
    code, printed, outputs = _sandbox_repo(tmp_path, monkeypatch, capsys, plain)
    assert code == 0
    assert outputs == {"repo": "", "name": ""}
    [line] = printed.splitlines()
    assert line.startswith("release-train: sandbox-repo")


@pytest.mark.parametrize("value", ["atlas", "agent-bureau", "no-such", 7, ""])
def test_sandbox_repo_is_empty_for_a_malformed_key(
        value, tmp_path, monkeypatch, capsys):
    bad = _release_json(tmp_path, "bad.json", sandbox=value)
    code, printed, outputs = _sandbox_repo(tmp_path, monkeypatch, capsys, bad)
    assert code == 0
    assert outputs == {"repo": "", "name": ""}
    [line] = printed.splitlines()
    assert line.startswith("release-train: sandbox-repo")


def test_sandbox_repo_is_empty_for_a_file_it_cannot_read(
        tmp_path, monkeypatch, capsys):
    broken = tmp_path / "broken.json"
    broken.write_text("{ not json")
    code, printed, outputs = _sandbox_repo(tmp_path, monkeypatch, capsys, broken)
    assert code == 0
    assert outputs == {"repo": "", "name": ""}
    assert printed.startswith("release-train: sandbox-repo")


# --------------------------------------------------------------------------
# 7. The document and the constant.
# --------------------------------------------------------------------------

def test_the_closing_clause_is_one_constant():
    assert release_train.SANDBOX_BESIDE == "beside production, never a hold"


def test_the_document_describes_the_key_the_line_and_the_states():
    rendered = release_train.render_markdown()
    assert '"sandbox": "<roster slug>"' in rendered
    assert "release-train: sandbox <caller> <sandbox>" in rendered
    assert release_train.SANDBOX_BESIDE in rendered
    assert set(release_train.SANDBOX_STATES) == {
        "green", "red", "pending", "absent", "unknown"}
    for state in release_train.SANDBOX_STATES:
        assert f"`{state}`" in rendered, state
    assert "SANDBOX_GH_TOKEN" in rendered
    assert "sandbox-repo" in rendered
