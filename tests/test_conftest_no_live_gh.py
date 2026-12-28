"""No test uses the machine's own `gh` sign-in (DRE-13755).

`gh` with an empty `GH_TOKEN` falls back to the sign-in stored on the machine,
so a test that runs a whole sweep and stands in for only a part of it gets
another answer on every machine. `conftest.py` puts a stand-in `gh` first on
`PATH` for the whole session. It refuses each call and names it. A test's own
`gh` comes before it.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

CONFTEST = Path(__file__).with_name("conftest.py")


@pytest.fixture(scope="module")
def early() -> str:
    """What a fixture that runs before a test's own ones finds."""
    return shutil.which("gh") or ""


def _call(*args, **env):
    return subprocess.run(["gh", *args], env={**os.environ, **env},
                          capture_output=True, text=True, timeout=60)


@pytest.mark.parametrize("token", ["", "test-token"])
def test_a_call_with_no_stand_in_is_refused_and_named(token):
    done = _call("pr", "list", "--repo", "o/r", GH_TOKEN=token)
    assert done.returncode != 0
    assert done.stdout == ""
    assert "gh pr list --repo o/r" in done.stderr
    assert "conftest.py" in done.stderr


def test_it_is_there_before_a_tests_own_fixtures(early):
    assert early and early == shutil.which("gh")
    assert "conftest.py" in Path(early).read_text()


def test_no_stored_sign_in_is_in_reach_of_a_gh_found_another_way():
    """A test that writes its own `PATH` finds the machine's `gh`."""
    folder = Path(os.environ["GH_CONFIG_DIR"])
    assert folder.is_dir() and not list(folder.iterdir())


def test_a_tests_own_gh_comes_first(tmp_path, monkeypatch):
    own = tmp_path / "gh"
    own.write_text("#!/bin/sh\necho mine\n")
    own.chmod(0o755)  # nosec B103 — a test stub on PATH
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    done = _call("pr", "list")
    assert (done.returncode, done.stdout) == (0, "mine\n")


def _child(tmp_path, **env):
    """A session of its own on a machine whose `gh` answers."""
    machine = tmp_path / "machine"
    machine.mkdir()
    (machine / "gh").write_text("#!/bin/sh\necho signed-in\n")
    (machine / "gh").chmod(0o755)  # nosec B103 — a test stub on PATH
    (tmp_path / "conftest.py").write_text(CONFTEST.read_text())
    (tmp_path / "test_probe.py").write_text(
        "import subprocess\n\n"
        "def test_probe():\n"
        "    done = subprocess.run(['gh', 'api', 'user'], capture_output=True, text=True)\n"
        "    assert done.stdout == '', done.stdout\n")
    kept = {k: v for k, v in os.environ.items() if k != "BUREAU_LIVE_CHECKS"}
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "test_probe.py"],
        cwd=tmp_path, capture_output=True, text=True, timeout=120,
        env={**kept, "PATH": f"{machine}{os.pathsep}{os.environ['PATH']}", **env})


def test_it_holds_on_a_machine_that_is_signed_in(tmp_path):
    run = _child(tmp_path)
    assert run.returncode == 0, run.stdout + run.stderr


def test_the_live_checks_a_person_asks_for_keep_the_machines_gh(tmp_path):
    run = _child(tmp_path, BUREAU_LIVE_CHECKS="1")
    assert run.returncode == 1 and "signed-in" in run.stdout, run.stdout + run.stderr
