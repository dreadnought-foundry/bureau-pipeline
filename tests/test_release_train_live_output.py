"""RED-first (DRE-13770): a deploy's output is in the job log while it runs.

`run_surface` and `run_rollback` handed the script's lines over only once it
had ended, so a job stopped before that left none. Each script here waits, with
a bound, for a file the first shown line makes: it can only end well when the
line was shown while it ran. No network, no `gh`.

Run: python3 -m pytest tests/test_release_train_live_output.py -v
"""
from __future__ import annotations

import os
import signal
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import release_train  # noqa: E402

#: Waits up to about ten seconds for the file `seen`; it leaves
#: `ended` and exits 9 when that never came.
WAIT = """
for _ in $(seq 1 100); do [ -e seen ] && break; sleep 0.1; done
[ -e seen ] || { touch ended; exit 9; }
"""


def _surface():
    return SimpleNamespace(name="site", script="deploy.sh", rollback="",
                           rollback_script="deploy.sh", tag_series=("site-*",))


def _run(kind, tmp_path, script, out):
    (tmp_path / "deploy.sh").write_text(script, encoding="utf-8")
    env = {"PATH": os.environ["PATH"]}
    if kind == "surface":
        return release_train.run_surface(_surface(), repo_root=tmp_path, sha="a" * 40,
                                         env=env, out=out)
    return release_train.run_rollback(_surface(), repo_root=tmp_path, target="site-1",
                                      newest="site-2", env=env, out=out)


BOTH = pytest.mark.parametrize("kind", ["surface", "rollback"])


@BOTH
@pytest.mark.parametrize("stream", ["", " >&2"])
def test_a_line_is_shown_before_the_script_ends(kind, stream, tmp_path):
    lines = []

    def out(line):
        lines.append(line)
        (tmp_path / "seen").touch()

    decision = _run(kind, tmp_path,
                    f"echo 'step one'{stream}\n{WAIT}\necho 'step two'\nexit 3\n", out)
    assert "exited 3" in decision.reason
    assert lines == ["release-train: [site] step one", "release-train: [site] step two"]


CHILD = """
import sys
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0, {scripts!r})
import release_train
surface = SimpleNamespace(name="site", script="deploy.sh", rollback="",
                          rollback_script="deploy.sh", tag_series=("site-*",))
root = Path({root!r})
if {kind!r} == "surface":
    release_train.run_surface(surface, repo_root=root, sha="a" * 40)
else:
    release_train.run_rollback(surface, repo_root=root, target="site-1", newest="site-2")
"""


@BOTH
def test_a_job_stopped_halfway_leaves_every_line_printed_so_far(kind, tmp_path):
    """The train's own output is a pipe, as it is in a job, and the train is
    killed outright: only what it had already handed over is left."""
    (tmp_path / "deploy.sh").write_text(
        f"echo one\necho two\n{WAIT}", encoding="utf-8")
    code = CHILD.format(scripts=str(ROOT / "scripts"), root=str(tmp_path), kind=kind)
    env = {k: v for k, v in os.environ.items() if k != "PYTHONUNBUFFERED"}
    train = subprocess.Popen([sys.executable, "-B", "-c", code], text=True, env=env,
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        first = [train.stdout.readline(), train.stdout.readline()]
        ended = (tmp_path / "ended").exists()
    finally:
        train.send_signal(signal.SIGKILL)
        (tmp_path / "seen").touch()
        train.stdout.close()
        train.wait(timeout=20)
    assert not ended, "the lines came only once the script had ended"
    assert first == ["release-train: [site] one\n", "release-train: [site] two\n"]


@BOTH
def test_much_output_on_both_streams_is_all_there(kind, tmp_path):
    lines = []
    _run(kind, tmp_path,
         "for i in $(seq 1 5000); do echo \"out $i\"; echo \"err $i\" >&2; done\nexit 3\n",
         lines.append)
    for word in ("out", "err"):
        assert [x for x in lines if f"] {word} " in x] == [
            f"release-train: [site] {word} {i}" for i in range(1, 5001)]
    assert len(lines) == 10000


@BOTH
def test_the_lines_are_cut_as_before(kind, tmp_path):
    """A carriage return ends a line, an empty line is a line, and a last line
    needs no newline."""
    lines = []
    _run(kind, tmp_path, r"printf 'a\rb\r\nc\n\nd\fe\nlast'; exit 3", lines.append)
    assert lines == [f"release-train: [site] {x}"
                     for x in "a\nb\nc\n\nd\fe\nlast".splitlines()]


@BOTH
def test_a_workflow_command_in_the_output_stays_words(kind, tmp_path):
    lines = []
    _run(kind, tmp_path, "echo '::warning::hello'; echo '::add-mask::x' >&2; exit 3",
         lines.append)
    assert len(lines) == 2
    assert all(line.startswith("release-train: [site] ::") for line in lines)


@BOTH
def test_a_byte_that_is_no_text_does_not_stop_the_deploy(kind, tmp_path):
    lines = []
    decision = _run(kind, tmp_path,
                    r"printf 'a\377b\n'; echo after; touch finished; exit 3", lines.append)
    assert "exited 3" in decision.reason and (tmp_path / "finished").exists()
    assert lines[-1] == "release-train: [site] after"


@BOTH
def test_a_line_that_cannot_be_shown_does_not_stop_the_deploy(kind, tmp_path):
    def out(_line):
        raise OSError("the log is gone")

    with pytest.raises(OSError, match="the log is gone"):
        _run(kind, tmp_path,
             "for i in $(seq 1 20000); do echo \"line $i\"; done\ntouch finished\n", out)
    assert (tmp_path / "finished").exists()


# --- what is read from the output afterward ---------------------------------------

def test_a_deferral_is_read_from_the_output_and_never_from_the_errors(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    said = f"{release_train.DEFERRAL_PREFIX} the window is closed"
    assert _run("surface", tmp_path, f"echo '{said}'", print).reason == said
    decision = _run("surface", tmp_path, f"echo '{said}' >&2", print)
    assert decision.reason != said


def test_a_refused_rollback_quotes_its_stop_line_from_either_stream(tmp_path):
    for stream in ("", " >&2"):
        decision = _run("rollback", tmp_path,
                        f"echo before\necho 'STOP: not today'{stream}\nexit 1\n", print)
        assert decision.reason.endswith("STOP: not today")
