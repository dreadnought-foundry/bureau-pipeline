"""A build or fix session's own test run marks the read lines it copies (DRE-9821).

A session's `BUREAU_READ_LINES_FILE` (DRE-9168) is still set when the session
runs `pytest`, so every test that prints a read line used to copy it to the
session's file, and the job log counted it as the pipeline reading Linear.
Pinned here:

* `tests/conftest.py` sets `BUREAU_READ_TEST_RUN` to the lines-file path the
  session started with, and sets nothing in a session started without one.
* `bureau_read.copy_to_lines_file` appends ` origin=test-run` to every line it
  copies, only when `BUREAU_READ_TEST_RUN` names the very path it writes —
  stderr never changes, and a test that points the file somewhere of its own
  writes its lines exactly as before.
* A subprocess a test starts inherits the mark.
* `tests/test_door_reads.py`'s own lines-file test still passes inside such a
  session, unedited.
* `read_token_broker.py print-lines` prints a marked line unchanged and keeps it.

No test here reaches Linear or the network.
"""
from __future__ import annotations

import io
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import bureau_read  # noqa: E402
import read_token_broker  # noqa: E402

SUFFIX = " origin=test-run"
TEST_RUN_ENV = "BUREAU_READ_TEST_RUN"

#: The probe an inner `pytest` session runs, and where it writes what it saw.
PROBE_ENV = "DRE9821_PROBE_REPORT"
PROBE = "tests/test_read_lines_test_run.py::test_probe_inside_a_session"

READER = "Agent Task / execute / -c"
FALLBACK = f'read-fallback: reader="{READER}" read=cards reason=mode-unset'
READ = (f'linear-read: reader="{READER}" site=reconcile.main count=2 '
        "budget=fleet process=7@aa caller=linear_ops.get_issue")
DOOR = (f'linear-door: reader="{READER}" served=3 fallbacks=cards/refused:1 '
        "budget=fleet process=7@aa")


@pytest.fixture
def session(monkeypatch, tmp_path):
    """No door and no lines file of this process's own: the session this suite
    runs in may well have both."""
    for name in ("BUREAU_READ", bureau_read.LINES_FILE_ENV, TEST_RUN_ENV,
                 "GITHUB_WORKFLOW", "GITHUB_JOB"):
        monkeypatch.delenv(name, raising=False)
    bureau_read.reset_for_tests()
    yield tmp_path
    bureau_read.reset_for_tests()


def _print_four(monkeypatch) -> list[str]:
    """The four lines, said the way the client says them: the three on stderr
    and copied, and the mode line from `bureau_read.mode()` itself."""
    for line in (FALLBACK, READ, DOOR):
        bureau_read._say(line)
    monkeypatch.setenv("BUREAU_READ", "on")
    assert bureau_read.mode() == "on"
    mode = "read-door: mode on (BUREAU_READ=on, read once for this run)"
    return [FALLBACK, READ, DOOR, mode]


# ── the copy ───────────────────────────────────────────────────────────────


def test_a_session_test_run_marks_every_line_it_copies_and_not_stderr(
        session, monkeypatch, capsys):
    lines_file = session / "agent-read-lines.log"
    monkeypatch.setenv(bureau_read.LINES_FILE_ENV, str(lines_file))
    monkeypatch.setenv(TEST_RUN_ENV, str(lines_file))
    said = _print_four(monkeypatch)
    assert lines_file.read_text().splitlines() == [line + SUFFIX for line in said]
    err = capsys.readouterr().err.splitlines()
    assert err == said
    assert not any("origin=" in line for line in err)


def test_the_mark_goes_on_the_off_and_shadow_mode_lines_too(session, monkeypatch):
    lines_file = session / "agent-read-lines.log"
    monkeypatch.setenv(bureau_read.LINES_FILE_ENV, str(lines_file))
    monkeypatch.setenv(TEST_RUN_ENV, str(lines_file))
    for value in ("off", "shadow"):
        bureau_read.reset_for_tests()
        monkeypatch.setenv("BUREAU_READ", value)
        bureau_read.mode()
    assert lines_file.read_text().splitlines() == [
        f"read-door: mode {v} (BUREAU_READ={v}, read once for this run){SUFFIX}"
        for v in ("off", "shadow")]


def test_with_no_test_run_named_the_file_holds_the_lines_as_today(
        session, monkeypatch, capsys):
    lines_file = session / "agent-read-lines.log"
    monkeypatch.setenv(bureau_read.LINES_FILE_ENV, str(lines_file))
    said = _print_four(monkeypatch)
    assert lines_file.read_text().splitlines() == said
    assert capsys.readouterr().err.splitlines() == said


def test_a_test_run_naming_another_path_leaves_the_file_as_today(
        session, monkeypatch, capsys):
    lines_file = session / "own-read-lines.log"
    monkeypatch.setenv(bureau_read.LINES_FILE_ENV, str(lines_file))
    monkeypatch.setenv(TEST_RUN_ENV, str(session / "agent-read-lines.log"))
    said = _print_four(monkeypatch)
    assert lines_file.read_text().splitlines() == said
    assert capsys.readouterr().err.splitlines() == said


def test_the_path_is_compared_as_a_string(session, monkeypatch):
    """The same file spelled another way is another path: no mark."""
    lines_file = session / "agent-read-lines.log"
    monkeypatch.setenv(bureau_read.LINES_FILE_ENV, str(lines_file))
    monkeypatch.setenv(TEST_RUN_ENV, str(session / "." / "agent-read-lines.log"))
    bureau_read._say(FALLBACK)
    assert lines_file.read_text().splitlines() == [FALLBACK]


def test_a_line_outside_the_tags_is_still_not_copied(session, monkeypatch):
    lines_file = session / "agent-read-lines.log"
    monkeypatch.setenv(bureau_read.LINES_FILE_ENV, str(lines_file))
    monkeypatch.setenv(TEST_RUN_ENV, str(lines_file))
    bureau_read.copy_to_lines_file("sweep-spend: total 4 request(s)")
    assert not lines_file.exists()


def test_a_subprocess_a_test_starts_marks_its_lines_too(session, monkeypatch):
    lines_file = session / "agent-read-lines.log"
    monkeypatch.setenv(bureau_read.LINES_FILE_ENV, str(lines_file))
    monkeypatch.setenv(TEST_RUN_ENV, str(lines_file))
    code = ("import sys; sys.path.insert(0, sys.argv[1]); import bureau_read; "
            "bureau_read._say(sys.argv[2])")
    p = subprocess.run([sys.executable, "-c", code, str(ROOT / "scripts"), FALLBACK],
                       capture_output=True, text=True, timeout=60, env=dict(os.environ))
    assert p.returncode == 0, p.stderr
    assert p.stderr.splitlines() == [FALLBACK]
    assert lines_file.read_text().splitlines() == [FALLBACK + SUFFIX]


# ── the session: tests/conftest.py ─────────────────────────────────────────


def _inner_env(**extra: str) -> dict[str, str]:
    """This process's environment with no lines file and no mark of its own —
    the inner session decides both — and no door."""
    env = {k: v for k, v in os.environ.items()
           if k not in (bureau_read.LINES_FILE_ENV, TEST_RUN_ENV, "BUREAU_READ",
                        "PYTEST_ADDOPTS", "PYTEST_CURRENT_TEST")}
    env.update(extra)
    return env


def _pytest(env: dict[str, str], *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *args],
        cwd=ROOT, capture_output=True, text=True, timeout=280, env=env)


def test_probe_inside_a_session(tmp_path):
    """Run only by the tests below, in an inner `pytest` session: it writes the
    mark it sees, then has a `python3 -c` it starts print one read line."""
    report = os.environ.get(PROBE_ENV)
    if not report:
        pytest.skip("the probe runs only inside the session a test below starts")
    Path(report).write_text(os.environ.get(TEST_RUN_ENV, "<unset>"))
    code = ("import sys; sys.path.insert(0, sys.argv[1]); import bureau_read; "
            "bureau_read._say(sys.argv[2])")
    p = subprocess.run([sys.executable, "-c", code, str(ROOT / "scripts"), FALLBACK],
                       capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr


def test_a_session_started_with_a_lines_file_marks_its_test_run(tmp_path):
    lines_file = tmp_path / "agent-read-lines.log"
    report = tmp_path / "report"
    p = _pytest(_inner_env(**{bureau_read.LINES_FILE_ENV: str(lines_file),
                              PROBE_ENV: str(report)}), PROBE)
    assert p.returncode == 0, p.stdout + p.stderr
    assert report.read_text() == str(lines_file)
    assert lines_file.read_text().splitlines() == [FALLBACK + SUFFIX]


def test_a_session_started_without_a_lines_file_sets_nothing(tmp_path):
    report = tmp_path / "report"
    p = _pytest(_inner_env(**{PROBE_ENV: str(report)}), PROBE)
    assert p.returncode == 0, p.stdout + p.stderr
    assert report.read_text() == "<unset>"


def test_the_door_reads_lines_file_test_passes_inside_a_marked_session(tmp_path):
    lines_file = tmp_path / "agent-read-lines.log"
    node = ("tests/test_door_reads.py::"
            "test_a_copy_with_no_mode_prints_one_line_before_its_request")
    p = _pytest(_inner_env(**{bureau_read.LINES_FILE_ENV: str(lines_file)}), node)
    assert p.returncode == 0, p.stdout + p.stderr
    assert " passed" in p.stdout and "failed" not in p.stdout


# ── the job log: read_token_broker.py print-lines ──────────────────────────


def test_print_lines_prints_a_marked_line_unchanged_and_keeps_it(tmp_path):
    lines_file = tmp_path / "agent-read-lines.log"
    marked = FALLBACK + SUFFIX
    lines_file.write_bytes((marked + "\n").encode())
    env = {"GITHUB_WORKFLOW": "Agent Task", "GITHUB_JOB": "execute"}
    assert read_token_broker.keep(marked.encode(), read_token_broker.reader_prefix(env))
    out = io.BytesIO()
    assert read_token_broker.print_lines(str(lines_file), out=out, env=env) == 0
    assert out.getvalue().decode().splitlines() == [
        marked, f"{read_token_broker.SUMMARY_TAG} kept 1, dropped 0"]
