"""RED-first tests: a question GitHub never answers ends at a limit (DRE-14296).

`gh_read_retry.read` and four functions in `scripts/reconcile.py` that ask
GitHub something started `gh` with no time limit. One question nobody answered
held the whole sweep until the job's 10-minute limit, and the rest of that
sweep's work was lost.

THE FIX UNDER TEST
  - `gh_read_retry.TIMEOUT_SECONDS` is the one limit; `reconcile.gh`,
    `_gh_as_reader`, `_actions_read` and `_check_run_annotations` use it too;
  - in `read`, a question that ran out of time is asked again inside the same
    three attempts and the same waits, and is never `rate_limited`;
  - in the four, it is asked once, and the caller gets the answer it gets today
    for a failed read;
  - the log line opens with `LOG_PREFIX`, carries `RAN_OUT`, and names the
    question and how long it waited.

The stand-in is a real `gh` on PATH that never answers, so these tests end a
real process, not a mock.

Run: cd bureau-pipeline && python3 -m pytest tests/test_gh_read_timeout.py -v
"""
from __future__ import annotations

import ast
import os
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")
os.environ.setdefault("REPO_SLUG", "bureau-pipeline")
os.environ.setdefault("GH_TOKEN", "x")

import gh_read_retry  # noqa: E402
import proof_reach  # noqa: E402
import reconcile  # noqa: E402

#: The limit the tests run under, and how long the stand-in would hold them.
LIMIT = 0.5
SILENCE = 30

#: `gh` that says part of an answer and then nothing for the first GH_SILENT
#: calls, and answers `the answer` after that.
GH_STUB = f"""#!{sys.executable}
import os, sys, time
with open(os.environ["GH_CALLS"], "a") as fh:
    fh.write(" ".join(sys.argv[1:]) + "\\n")
with open(os.environ["GH_CALLS"]) as fh:
    asked = len(fh.readlines())
if asked <= int(os.environ["GH_SILENT"]):
    sys.stdout.write("half an ans")
    sys.stdout.flush()
    time.sleep({SILENCE})
sys.stdout.write("the answer\\n")
"""


@pytest.fixture
def silent_gh(tmp_path, monkeypatch):
    """Put the stand-in on PATH; returns a function that sets how many calls
    it leaves unanswered, and one that lists the calls made."""
    stub = tmp_path / "gh"
    stub.write_text(GH_STUB)
    stub.chmod(0o755)
    calls = tmp_path / "calls"
    calls.write_text("")
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    monkeypatch.setenv("GH_CALLS", str(calls))
    monkeypatch.setenv("GH_SILENT", "99")
    monkeypatch.setenv("BUREAU_GH_READ_BACKOFF", "0,0")
    for name in ("GH_READ_TOKEN", "GH_DISPATCH_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(gh_read_retry, "TIMEOUT_SECONDS", LIMIT, raising=False)
    monkeypatch.setattr(reconcile, "_gh_read_retries_spent", 0)
    ledgers = (reconcile._read_failures, reconcile._write_failures, reconcile._degraded)
    for ledger in ledgers:
        ledger.clear()
    yield lambda: calls.read_text().splitlines()
    for ledger in ledgers:
        ledger.clear()


def _log_lines(capfd) -> list[str]:
    out = capfd.readouterr()
    return [ln for ln in (out.out + out.err).splitlines()
            if ln.startswith("gh-read:") and "ran out of time" in ln]


# --------------------------------------------------------------------------
# The limit itself
# --------------------------------------------------------------------------
def test_the_limit_leaves_the_sweep_time_to_finish():
    """One question that runs out of time on every attempt, waits included,
    leaves the 10-minute job more than the 5 minutes a whole pass takes; and
    the slowest paged read measured (19 s) fits three times over."""
    limit = gh_read_retry.TIMEOUT_SECONDS
    worst = gh_read_retry.ATTEMPTS * limit + sum(gh_read_retry.BACKOFF_SECONDS)
    assert 600 - worst > 300
    assert limit >= 3 * 19


# --------------------------------------------------------------------------
# gh_read_retry.read
# --------------------------------------------------------------------------
def test_an_unanswered_question_ends_at_the_limit_and_is_asked_again(
        silent_gh, monkeypatch):
    monkeypatch.setenv("GH_SILENT", "1")
    log: list[str] = []
    began = time.monotonic()
    assert gh_read_retry.read(["api", "repos/o/r/branches"], log=log.append) == "the answer"
    assert LIMIT <= time.monotonic() - began < SILENCE / 2
    assert silent_gh() == ["api repos/o/r/branches"] * 2
    assert len(log) == 1
    assert log[0].startswith(gh_read_retry.LOG_PREFIX)
    assert gh_read_retry.RAN_OUT in log[0]
    assert "`gh api repos/o/r/branches`" in log[0]
    assert "attempt 1 of 3" in log[0]
    assert f"{LIMIT:g}s" in log[0], "the line says how long it waited"


def test_every_try_running_out_of_time_is_a_failed_read_never_an_empty_answer(silent_gh):
    log: list[str] = []
    with pytest.raises(gh_read_retry.GhReadError) as caught:
        gh_read_retry.read(["api", "x"], log=log.append)
    assert caught.value.rate_limited is False
    assert "ran out of time" in str(caught.value)
    assert "half an ans" not in str(caught.value)
    assert len(silent_gh()) == gh_read_retry.ATTEMPTS
    assert [f"attempt {n} of 3" in line for n, line in enumerate(log, 1)] == [True] * 3
    assert "retrying" in log[1] and "retrying" not in log[2]


def test_the_waits_between_tries_are_the_rate_limit_waits(silent_gh, monkeypatch):
    monkeypatch.delenv("BUREAU_GH_READ_BACKOFF")
    waits: list[float] = []
    monkeypatch.setattr(gh_read_retry.time, "sleep", waits.append)
    with pytest.raises(gh_read_retry.GhReadError):
        gh_read_retry.read(["api", "x"], log=lambda _line: None)
    assert waits == [15, 45]


def test_an_answer_within_the_limit_is_unchanged(silent_gh, monkeypatch):
    monkeypatch.setenv("GH_SILENT", "0")
    monkeypatch.setattr(gh_read_retry, "TIMEOUT_SECONDS", 20)
    log: list[str] = []
    assert gh_read_retry.read(["api", "x"], log=log.append) == "the answer"
    assert log == [] and len(silent_gh()) == 1


# --------------------------------------------------------------------------
# The sweep's own four, asked once each
# --------------------------------------------------------------------------
def _asked_once(silent_gh, capfd, question: str) -> None:
    assert len(silent_gh()) == 1, "these four are not asked again"
    lines = _log_lines(capfd)
    assert len(lines) == 1, lines
    assert question in lines[0] and f"{LIMIT:g}s" in lines[0]


def test_gh_answers_empty_as_for_any_failed_read(silent_gh, capfd):
    assert reconcile.gh("api", "repos/o/r") == ""
    _asked_once(silent_gh, capfd, "`gh api repos/o/r`")


def test_gh_as_reader_answers_empty_as_for_any_failed_read(silent_gh, capfd, monkeypatch):
    monkeypatch.setenv("GH_READ_TOKEN", "reader")
    assert reconcile._gh_as_reader("api", "repos/o/r") == ""
    _asked_once(silent_gh, capfd, "`gh api repos/o/r`")


def test_actions_read_answers_none_and_the_reason(silent_gh, capfd, monkeypatch):
    monkeypatch.setenv("GH_DISPATCH_TOKEN", "dispatch")
    out, detail = reconcile._actions_read(("run", "list"))
    assert out is None
    assert "ran out of time" in detail
    _asked_once(silent_gh, capfd, "`gh run list`")


def test_gh_actions_read_records_it_as_unreadable(silent_gh, monkeypatch):
    monkeypatch.setenv("GH_DISPATCH_TOKEN", "dispatch")
    assert reconcile.gh_actions_read("run", "list") is None
    assert len(reconcile._read_failures) == 1
    assert "ran out of time" in reconcile._read_failures[0]


@pytest.mark.parametrize("token", ["", "reader"])
def test_check_run_annotations_answers_none_and_says_degraded(
        silent_gh, capfd, monkeypatch, token):
    if token:
        monkeypatch.setenv("GH_READ_TOKEN", token)
    assert reconcile._check_run_annotations(7) is None
    captured = capfd.readouterr()
    text = captured.out + captured.err
    [degraded] = [ln for ln in text.splitlines() if "DEGRADED:" in ln]
    assert "job 7's annotations" in degraded and "ran out of time" in degraded
    [line] = [ln for ln in text.splitlines() if ln.startswith("gh-read:")]
    assert "check-runs/7/annotations" in line and "ran out of time" in line
    assert len(silent_gh()) == 1


# --------------------------------------------------------------------------
# No function in the sweep starts `gh` without a limit
# --------------------------------------------------------------------------
#: The functions that only write. A change that ran out of time may still have
#: happened, so a limit there is a decision of its own (DRE-14296).
WRITERS = {
    "gh_dispatch", "_gh_write", "_refresh_one_merge_ref", "_pr_state_write",
    "_post_pr_note", "_post_dependabot_receipt", "_post_rereview_receipt",
    "_stamp_dependabot_pr",
}
STARTERS = {"run", "Popen", "call", "check_call", "check_output"}


def _may_be_gh(command: ast.expr | None) -> bool:
    """False only for a command whose first word is written out and is not
    `gh`, or is this Python. A command built elsewhere may be `gh`."""
    if isinstance(command, (ast.List, ast.Tuple)) and command.elts:
        first = command.elts[0]
        if isinstance(first, ast.Constant):
            return first.value == "gh"
        return ast.unparse(first) != "sys.executable"
    return True


def _unlimited(source: str) -> set[str]:
    """The names of the functions that may start `gh` with no `timeout`."""
    found: set[str] = set()

    def walk(node: ast.AST, owner: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                walk(child, child.name)
                continue
            if (isinstance(child, ast.Call) and isinstance(child.func, ast.Attribute)
                    and child.func.attr in STARTERS
                    and isinstance(child.func.value, ast.Name)
                    and child.func.value.id == "subprocess"):
                given = {k.arg: k.value for k in child.keywords}
                command = child.args[0] if child.args else given.get("args")
                limit = given.get("timeout")
                none = limit is None or (
                    isinstance(limit, ast.Constant) and limit.value is None)
                if none and _may_be_gh(command):
                    found.add(owner)
            walk(child, owner)

    walk(ast.parse(source), "<module>")
    return found


def test_only_the_writers_start_gh_with_no_limit():
    source = (ROOT / "scripts" / "reconcile.py").read_text(encoding="utf-8")
    assert _unlimited(source) - WRITERS == set(), (
        "ask through gh_read_retry (`read` or `ask`), which carries the limit")
    assert WRITERS - _unlimited(source) == set(), "a writer named here is gone or has a limit"
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom):
            assert node.module != "subprocess", "the check above reads `subprocess.<name>`"
        if isinstance(node, ast.Import):
            assert all(a.asname is None for a in node.names if a.name == "subprocess")


@pytest.mark.parametrize("body, caught", [
    ("subprocess.run(['gh', *args])", True),
    ("subprocess.run(['gh', 'api'], timeout=None)", True),
    ("subprocess.check_output(argv)", True),
    ("subprocess.run(args=['gh'])", True),
    ("subprocess.run(['gh', *args], timeout=5)", False),
    ("subprocess.run(['git', 'log'])", False),
    ("subprocess.run([sys.executable, 'x.py'])", False),
])
def test_the_check_sees_a_start_with_no_limit(body, caught):
    assert _unlimited(f"def asks(args):\n    return {body}.stdout\n") == (
        {"asks"} if caught else set())


# --------------------------------------------------------------------------
# The contract with the proof
# --------------------------------------------------------------------------
def test_the_log_words_are_the_contract_and_the_tag_is_declared():
    assert gh_read_retry.LOG_PREFIX == "gh-read:"
    assert gh_read_retry.RAN_OUT == "ran out of time"
    [row] = [e for e in proof_reach.load()["log_lines"]
             if e["tag"] == gh_read_retry.LOG_PREFIX]
    assert row["printed_by"] == "scripts/gh_read_retry.py"
    assert row["constant"] == "LOG_PREFIX"
    assert gh_read_retry.RAN_OUT in row["when"]
