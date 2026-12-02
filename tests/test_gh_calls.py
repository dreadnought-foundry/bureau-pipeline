"""RED-first tests: every Reconcile sweep step prints one closing line counting
its GitHub calls per token (DRE-9509).

Nothing counted the `gh` calls a sweep step starts, so nobody could say what
the sweep spends on the main bot (installation 123249480), which ran out nine
times between 2026-11-30 6:41 PM and 2026-12-01 11:44 AM PT. The fix under
test is `scripts/gh_calls.py`: it wraps `subprocess.run` once per process,
sorts each `gh` call by the `GH_TOKEN` it ran with, against the token values
in force at that moment, and prints at exit

    github-calls-per-token: step=<step> main=<n> read-pool=<n> workflow=<n>

Installing wraps `subprocess.run` for the rest of the process and registers an
exit line, so no test here installs it in the pytest process: each one runs a
fresh interpreter (`sys.executable -c …`) with `PATH` starting at a stub `gh`,
and asserts on that interpreter's stdout.

Run: cd bureau-pipeline && python3 -m pytest tests/test_gh_calls.py -v
"""
from __future__ import annotations

import importlib
import importlib.util
import os
import secrets
import signal
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

TAG = "github-calls-per-token:"

#: The stub `gh`: answers `ok`, unless GH_STUB says to be refused for rate
#: limit or to hang past the caller's timeout.
STUB_GH = """#!/bin/sh
case "$GH_STUB" in
  throttled) echo "HTTP 403: API rate limit exceeded for installation ID 1" >&2; exit 1 ;;
  hang) exec sleep 5 ;;
esac
echo '[]'
"""

TOKEN_VARS = ("GH_TOKEN", "GH_READ_TOKEN", "GH_SIBLING_READ_TOKEN", "GH_DISPATCH_TOKEN")


def _token(kind: str) -> str:
    """A token shaped like GitHub's, random past its prefix, so any leaked
    eight-character run of it is found and no honest output matches."""
    return f"ghs_{kind}{secrets.token_hex(16)}"


@pytest.fixture
def tokens():
    return {
        "GH_TOKEN": _token("MAIN"),
        "GH_READ_TOKEN": _token("READ"),
        "GH_SIBLING_READ_TOKEN": _token("SIBL"),
        "GH_DISPATCH_TOKEN": _token("WFLW"),
    }


@pytest.fixture
def stub_bin(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    gh.write_text(STUB_GH)
    gh.chmod(0o755)
    return bin_dir


def _env(stub_bin: Path, env: dict | None) -> dict:
    base = {k: v for k, v in os.environ.items() if k not in TOKEN_VARS}
    base.update({
        "PATH": f"{stub_bin}{os.pathsep}{os.environ.get('PATH', '')}",
        "REPO": "o/r", "REPO_SLUG": "r", "LINEAR_API_KEY": "test",
        "BUREAU_GH_READ_BACKOFF": "0,0",
        "PYTHONPATH": str(SCRIPTS),
    })
    base.update(env or {})
    return base


def _argv(code: str) -> list[str]:
    prelude = "import os, subprocess, sys, time\n"
    return [sys.executable, "-c", prelude + textwrap.dedent(code)]


def _run(code: str, *, stub_bin: Path, env: dict | None = None,
         timeout: int = 120) -> subprocess.CompletedProcess:
    """Run `code` in a fresh interpreter, `scripts/` importable, the stub `gh`
    first on PATH, and no token of the runner's own in its environment."""
    return subprocess.run(  # nosec B603 — the test's own interpreter
        _argv(code), cwd=ROOT, env=_env(stub_bin, env),
        capture_output=True, text=True, timeout=timeout,
    )


def _cut(code: str, *, stub_bin: Path, env: dict | None = None,
         timeout: int = 60) -> subprocess.CompletedProcess:
    """Run `code` as `_run` does, and send it SIGTERM — as
    `proof_step_limit.run_limited` cuts a step — once it prints `calling`."""
    child = subprocess.Popen(  # nosec B603 — the test's own interpreter
        _argv(code), cwd=ROOT, env=_env(stub_bin, env),
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    head = []
    for line in child.stdout:
        head.append(line)
        if line.strip() == "calling":
            break
    time.sleep(0.3)  # into the call, or the sleep, that follows
    child.send_signal(signal.SIGTERM)
    out, err = child.communicate(timeout=timeout)
    return subprocess.CompletedProcess(child.args, child.returncode,
                                       "".join(head) + out, err)


def _lines(done: subprocess.CompletedProcess) -> list[str]:
    return [line for line in done.stdout.splitlines() if line.startswith(TAG)]


def _no_leak(done: subprocess.CompletedProcess, tokens: dict) -> None:
    """No value of the four token variables, nor an eight-character run of
    one, in anything the interpreter printed."""
    seen = done.stdout + done.stderr
    for name, value in tokens.items():
        for i in range(len(value) - 7):
            assert value[i:i + 8] not in seen, f"a run of {name} was printed"


# --------------------------------------------------------------------------- #
# the count                                                                   #
# --------------------------------------------------------------------------- #


def test_sweep_counts_each_call_under_the_token_it_ran_with(stub_bin, tokens):
    done = _run("""
        sys.argv[:] = ["reconcile.py"]
        import gh_calls
        gh_calls.install_for_main()
        import card_pr
        import gh_read_retry

        read = os.environ["GH_READ_TOKEN"]
        main = os.environ["GH_TOKEN"]
        dispatch = os.environ["GH_DISPATCH_TOKEN"]
        # Three reads on the read token: one through the read seam, one
        # straight, and one an imported module starts for itself (card_pr).
        gh_read_retry.read(["api", "a"], env={**os.environ, "GH_TOKEN": read})
        subprocess.run(["gh", "api", "b"], env={**os.environ, "GH_TOKEN": read},
                       capture_output=True)
        os.environ["GH_TOKEN"] = read
        card_pr._gh_json(["pr", "list"])
        os.environ["GH_TOKEN"] = main
        # Two on the main token.
        subprocess.run(["gh", "api", "c"], capture_output=True)
        subprocess.run(["gh", "api", "d"], capture_output=True, env=dict(os.environ))
        # One on the workflow's own token.
        subprocess.run(["gh", "workflow", "run", "x"], capture_output=True,
                       env={**os.environ, "GH_TOKEN": dispatch})
    """, stub_bin=stub_bin, env=tokens)
    assert done.returncode == 0, done.stderr
    assert _lines(done) == [f"{TAG} step=sweep main=2 read-pool=3 workflow=1"]
    _no_leak(done, tokens)


def test_proof_dispatch_counts_sibling_reads_as_the_read_pool(stub_bin, tokens):
    done = _run("""
        sys.argv[:] = ["proof_dispatch.py"]
        import proof_dispatch
        import reconcile

        reconcile.gh_read("api", "repos/o/r")
        with proof_dispatch._read_as(os.environ["GH_SIBLING_READ_TOKEN"]):
            reconcile.gh_read("api", "repos/o/sibling")
        reconcile.gh("api", "repos/o/r/pulls")
    """, stub_bin=stub_bin, env=tokens)
    assert done.returncode == 0, done.stderr
    assert _lines(done) == [f"{TAG} step=proof-dispatch main=1 read-pool=2 workflow=0"]
    _no_leak(done, tokens)


def test_a_call_carrying_the_sibling_value_in_its_own_env_is_the_read_pool(
        stub_bin, tokens):
    done = _run("""
        sys.argv[:] = ["proof_dispatch.py"]
        import proof_dispatch

        env = {"PATH": os.environ["PATH"],
               "GH_TOKEN": os.environ["GH_SIBLING_READ_TOKEN"]}
        subprocess.run(["gh", "api", "repos/o/sibling"], env=env, capture_output=True)
    """, stub_bin=stub_bin, env=tokens)
    assert done.returncode == 0, done.stderr
    assert _lines(done) == [f"{TAG} step=proof-dispatch main=0 read-pool=1 workflow=0"]
    _no_leak(done, tokens)


def test_a_process_with_no_gh_call_prints_zeros_and_git_is_not_counted(
        stub_bin, tokens):
    done = _run("""
        sys.argv[:] = ["switch_reason.py"]
        import gh_calls
        gh_calls.install_for_main()
        subprocess.run(["git", "--version"], capture_output=True)
        subprocess.run("git --version", shell=True, capture_output=True)
    """, stub_bin=stub_bin, env=tokens)
    assert done.returncode == 0, done.stderr
    assert _lines(done) == [f"{TAG} step=switches main=0 read-pool=0 workflow=0"]


@pytest.mark.parametrize("read_token", [None, ""])
def test_without_a_read_token_the_reads_count_as_main(stub_bin, tokens, read_token):
    env = dict(tokens)
    if read_token is None:
        del env["GH_READ_TOKEN"]
    else:
        env["GH_READ_TOKEN"] = read_token
    done = _run("""
        sys.argv[:] = ["reconcile.py"]
        import reconcile

        reconcile.gh_read("api", "a")
        reconcile.gh_read("api", "b")
        # An empty value matches nothing, even a call whose GH_TOKEN is empty.
        subprocess.run(["gh", "api", "c"], capture_output=True,
                       env={**os.environ, "GH_TOKEN": ""})
    """, stub_bin=stub_bin, env=env)
    assert done.returncode == 0, done.stderr
    assert _lines(done) == [f"{TAG} step=sweep main=3 read-pool=0 workflow=0"]


def test_a_retried_read_counts_once_per_attempt(stub_bin, tokens):
    done = _run("""
        sys.argv[:] = ["proof_overdue_sweep.py"]
        import gh_read_retry

        try:
            gh_read_retry.read(["api", "a"], log=lambda line: None,
                               env={**os.environ, "GH_TOKEN": os.environ["GH_READ_TOKEN"]})
        except gh_read_retry.GhReadError:
            pass
        else:
            raise SystemExit("the throttled read was not refused")
    """, stub_bin=stub_bin, env={**tokens, "GH_STUB": "throttled"})
    assert done.returncode == 0, done.stderr
    assert _lines(done) == [f"{TAG} step=proof-overdue main=0 read-pool=3 workflow=0"]


def test_a_call_that_raises_is_still_counted(stub_bin, tokens):
    done = _run("""
        sys.argv[:] = ["proof_overdue_act.py"]
        import gh_read_retry

        try:
            subprocess.run(["gh", "api", "a"], capture_output=True, timeout=0.2)
        except subprocess.TimeoutExpired:
            pass
        else:
            raise SystemExit("the hung call did not time out")
    """, stub_bin=stub_bin, env={**tokens, "GH_STUB": "hang"})
    assert done.returncode == 0, done.stderr
    assert _lines(done) == [f"{TAG} step=proof-overdue-act main=1 read-pool=0 workflow=0"]


def test_installing_twice_prints_one_line_and_counts_each_call_once(stub_bin, tokens):
    done = _run("""
        sys.argv[:] = ["green_light_reply.py"]
        import gh_calls
        gh_calls.install_for_main()
        gh_calls.install_for_main()
        import gh_read_retry  # installs a third time, at import
        subprocess.run(["gh", "api", "a"], capture_output=True)
    """, stub_bin=stub_bin, env=tokens)
    assert done.returncode == 0, done.stderr
    assert _lines(done) == [f"{TAG} step=green-light-reply main=1 read-pool=0 workflow=0"]


def test_the_line_is_printed_on_sys_exit_too(stub_bin, tokens):
    done = _run("""
        sys.argv[:] = ["reconcile.py"]
        import gh_calls
        gh_calls.install_for_main()
        subprocess.run(["gh", "api", "a"], capture_output=True)
        sys.exit(3)
    """, stub_bin=stub_bin, env=tokens)
    assert done.returncode == 3, done.stderr
    assert _lines(done) == [f"{TAG} step=sweep main=1 read-pool=0 workflow=0"]


def test_the_wrapper_calls_through_to_the_run_it_replaced(stub_bin, tokens):
    """A counter installed later over this one still sees every call, and this
    one still counts what the later one hands down."""
    done = _run("""
        sys.argv[:] = ["reconcile.py"]
        import gh_calls
        gh_calls.install_for_main()
        seen = []
        beneath = subprocess.run

        def later(*args, **kwargs):
            seen.append(args[0][0])
            return beneath(*args, **kwargs)

        subprocess.run = later
        subprocess.run(["gh", "api", "a"], capture_output=True)
        print("later saw", seen)
    """, stub_bin=stub_bin, env=tokens)
    assert done.returncode == 0, done.stderr
    assert "later saw ['gh']" in done.stdout
    assert _lines(done) == [f"{TAG} step=sweep main=1 read-pool=0 workflow=0"]


# --------------------------------------------------------------------------- #
# a cut step                                                                  #
# --------------------------------------------------------------------------- #


def test_a_step_cut_mid_call_still_prints_what_it_counted(stub_bin, tokens):
    """`proof_step_limit.py` cuts a step with SIGTERM, and Python's default
    SIGTERM skips `atexit`: the longest pass, the one worth measuring most,
    would print nothing. It prints the count it had, and still dies BY the
    signal so the runner sees a kill."""
    done = _cut("""
        sys.argv[:] = ["proof_overdue_sweep.py"]
        import gh_read_retry

        read = os.environ["GH_READ_TOKEN"]
        subprocess.run(["gh", "api", "a"], capture_output=True)
        subprocess.run(["gh", "api", "b"], capture_output=True,
                       env={**os.environ, "GH_TOKEN": read})
        print("calling", flush=True)
        subprocess.run(["gh", "api", "c"], capture_output=True,
                       env={**os.environ, "GH_STUB": "hang"})
        print("not cut", flush=True)
    """, stub_bin=stub_bin, env=tokens)
    assert done.returncode == -signal.SIGTERM, done.stderr
    assert "not cut" not in done.stdout
    assert _lines(done) == [f"{TAG} step=proof-overdue main=2 read-pool=1 workflow=0"]
    _no_leak(done, tokens)


@pytest.mark.parametrize("first", ["gh_calls", "linear_ops"])
def test_a_cut_step_prints_both_reports_whichever_handler_came_first(
        stub_bin, tokens, first):
    """`linear_ops` reports its Linear spend on SIGTERM too, and a step imports
    the two in either order (`reconcile.py` installs this counter first, through
    `gh_read_retry`). Each handler hands the signal on to the one before it."""
    imports = ["import gh_calls; gh_calls.install_for_main()", "import linear_ops"]
    if first == "linear_ops":
        imports.reverse()
    done = _cut(f"""
        sys.argv[:] = ["reconcile.py"]
        {imports[0]}
        {imports[1]}
        # A process that made no Linear call reports nothing; stand in for one
        # that did, by the name `linear_ops._on_sigterm` looks up.
        linear_ops._report_budget_at_exit = lambda: print(
            "linear-budget: reported", file=sys.stderr, flush=True)
        subprocess.run(["gh", "api", "a"], capture_output=True)
        print("calling", flush=True)
        time.sleep(30)
    """, stub_bin=stub_bin, env=tokens)
    assert done.returncode == -signal.SIGTERM, done.stderr
    assert _lines(done) == [f"{TAG} step=sweep main=1 read-pool=0 workflow=0"]
    assert "linear-budget:" in done.stderr


def test_a_handler_the_script_set_first_still_runs_and_the_line_prints_once(
        stub_bin, tokens):
    """A handler that exits the process runs `atexit` after this one has
    printed: the line is still printed once."""
    done = _cut("""
        import signal

        def mine(signum, frame):
            print("mine ran", flush=True)
            sys.exit(7)

        signal.signal(signal.SIGTERM, mine)
        sys.argv[:] = ["reconcile.py"]
        import gh_calls
        gh_calls.install_for_main()
        subprocess.run(["gh", "api", "a"], capture_output=True)
        print("calling", flush=True)
        time.sleep(30)
    """, stub_bin=stub_bin, env=tokens)
    assert done.returncode == 7, done.stderr
    assert "mine ran" in done.stdout.splitlines()
    assert _lines(done) == [f"{TAG} step=sweep main=1 read-pool=0 workflow=0"]


def test_an_ignored_sigterm_stays_ignored(stub_bin, tokens):
    done = _run("""
        import signal
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        sys.argv[:] = ["reconcile.py"]
        import gh_calls
        gh_calls.install_for_main()
        print("ignored:", signal.getsignal(signal.SIGTERM) == signal.SIG_IGN)
    """, stub_bin=stub_bin, env=tokens)
    assert done.returncode == 0, done.stderr
    assert "ignored: True" in done.stdout.splitlines()


# --------------------------------------------------------------------------- #
# what counts as a `gh` call                                                  #
# --------------------------------------------------------------------------- #


def test_a_one_shot_iterable_is_left_whole_for_the_call():
    """The wrapper must never change the call it observes: `Popen` accepts any
    iterable, and reading the first word off a generator would eat it."""
    import gh_calls

    command = iter(["gh", "api", "a"])
    assert gh_calls.is_gh((command,), {}) is False
    assert list(command) == ["gh", "api", "a"]


@pytest.mark.parametrize("command, want", [
    (Path("/usr/bin/gh"), True),
    ([Path("/usr/bin/gh"), "api"], True),
    ((b"gh", b"api"), True),
    ("gh api a", True),
    (b"/usr/local/bin/gh api", True),
    (Path("/usr/bin/git"), False),
    (["git", "status"], False),
    ([], False),
    ("", False),
    (None, False),
])
def test_is_gh_reads_every_shape_run_accepts(command, want):
    import gh_calls

    assert gh_calls.is_gh((command,), {}) is want
    assert gh_calls.is_gh((), {"args": command}) is want


# --------------------------------------------------------------------------- #
# where it is installed                                                       #
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("script, step", [
    ("reconcile.py", "sweep"),
    ("proof_dispatch.py", "proof-dispatch"),
    ("proof_overdue_sweep.py", "proof-overdue"),
    ("proof_overdue_act.py", "proof-overdue-act"),
    ("green_light_reply.py", "green-light-reply"),
    ("switch_reason.py", "switches"),
])
def test_importing_each_step_script_installs_its_row(stub_bin, tokens, script, step):
    module = script[:-3]
    done = _run(f"""
        sys.argv[:] = ["/home/runner/work/x/.bureau-pipeline/scripts/{script}"]
        before = subprocess.run
        import {module}
        assert subprocess.run is not before, "nothing was installed"
        import gh_calls
        print("installed:", gh_calls.installed_step())
    """, stub_bin=stub_bin, env=tokens)
    assert done.returncode == 0, done.stderr
    assert f"installed: {step}" in done.stdout.splitlines()
    assert _lines(done) == [f"{TAG} step={step} main=0 read-pool=0 workflow=0"]


@pytest.mark.parametrize("script", ["linear_ops.py", "proof_step_limit.py"])
def test_any_other_script_installs_nothing(stub_bin, tokens, script):
    done = _run(f"""
        import signal
        sys.argv[:] = ["{script}"]
        before = subprocess.run
        import gh_read_retry
        import gh_calls
        before_sigterm = signal.getsignal(signal.SIGTERM)
        gh_calls.install_for_main()
        assert subprocess.run is before, "a counter was installed"
        assert signal.getsignal(signal.SIGTERM) is before_sigterm, "a handler was set"
        print("installed:", gh_calls.installed_step())
        subprocess.run(["gh", "api", "a"], capture_output=True)
    """, stub_bin=stub_bin, env=tokens)
    assert done.returncode == 0, done.stderr
    assert "installed: None" in done.stdout.splitlines()
    assert _lines(done) == []


@pytest.mark.parametrize("argv, step", [
    (["proof_record_pr.py", "sweep", "--repo", "o/r"], "proof-record-sweep"),
    (["proof_record_pr.py", "decide", "--repo", "o/r"], None),
    (["proof_record_pr.py"], None),
])
def test_proof_record_pr_installs_under_its_sweep_subcommand_only(
        stub_bin, tokens, argv, step):
    done = _run(f"""
        sys.argv[:] = {argv!r}
        import gh_calls
        gh_calls.install_for_main()
        print("installed:", gh_calls.installed_step())
        subprocess.run(["gh", "api", "a"], capture_output=True)
    """, stub_bin=stub_bin, env=tokens)
    assert done.returncode == 0, done.stderr
    assert f"installed: {step}" in done.stdout.splitlines()
    want = [] if step is None else [f"{TAG} step={step} main=1 read-pool=0 workflow=0"]
    assert _lines(done) == want


def test_the_steps_table_is_the_contract():
    import gh_calls

    assert gh_calls.TAG == TAG
    assert gh_calls.STEPS == {
        "reconcile.py": "sweep",
        "proof_dispatch.py": "proof-dispatch",
        "proof_record_pr.py": "proof-record-sweep",
        "proof_overdue_sweep.py": "proof-overdue",
        "proof_overdue_act.py": "proof-overdue-act",
        "green_light_reply.py": "green-light-reply",
        "switch_reason.py": "switches",
    }
    assert gh_calls.SUBCOMMANDS == {"proof_record_pr.py": "sweep"}


# --------------------------------------------------------------------------- #
# never under pytest                                                          #
# --------------------------------------------------------------------------- #


def test_importing_reconcile_under_pytest_installs_nothing(capsys, monkeypatch):
    monkeypatch.setenv("REPO", os.environ.get("REPO") or "dreadnought-foundry/bureau-pipeline")
    monkeypatch.setenv("REPO_SLUG", os.environ.get("REPO_SLUG") or "bureau-pipeline")
    import gh_calls

    before = subprocess.run
    import reconcile  # noqa: F401 — the import is the act under test
    # An earlier test may have imported the seam already; run its import-time
    # install again under a name of its own, never replacing the module other
    # tests hold (a reload would hand them new function objects).
    spec = importlib.util.spec_from_file_location(
        "_gh_read_retry_fresh", SCRIPTS / "gh_read_retry.py")
    spec.loader.exec_module(importlib.util.module_from_spec(spec))
    gh_calls.install_for_main()
    assert subprocess.run is before
    assert gh_calls.installed_step() is None
    captured = capsys.readouterr()
    assert TAG not in captured.out + captured.err


def test_a_pytest_session_prints_no_line(tmp_path, stub_bin, tokens):
    """The same import, in a pytest session of its own: nothing is installed,
    so nothing is printed at its end."""
    test_file = tmp_path / "test_imports_the_sweep.py"
    test_file.write_text(textwrap.dedent(f"""
        import subprocess, sys
        sys.path.insert(0, {str(SCRIPTS)!r})

        def test_it():
            import reconcile
            reconcile.gh_read("api", "a")
    """))
    done = _run(f"""
        import runpy
        sys.argv[:] = ["pytest", "-q", "-p", "no:cacheprovider", {str(test_file)!r}]
        runpy.run_module("pytest", run_name="__main__")  # as `python3 -m pytest`
    """, stub_bin=stub_bin, env=tokens)
    assert done.returncode == 0, done.stdout + done.stderr
    assert TAG not in done.stdout + done.stderr


# --------------------------------------------------------------------------- #
# the docstring and the declaration                                           #
# --------------------------------------------------------------------------- #


def test_the_docstring_says_what_read_pool_means_and_what_is_not_counted():
    import gh_calls

    doc = " ".join((gh_calls.__doc__ or "").split())
    assert "dispatch-pool:" in doc
    assert "slot 1" in doc
    assert "sibling" in doc
    for uncounted in ("Proof overdue alarm", "proof_step_limit.py run --alarm",
                      "Select dispatch-pool app", "urllib", "mints"):
        assert uncounted in doc, uncounted


def test_the_docstring_says_all_seven_print_the_seventh_since_dre_9511():
    """`proof_record_pr.py` installs its row at its module top since DRE-9511.
    The docstring must no longer say the seventh step prints none."""
    import gh_calls

    doc = " ".join((gh_calls.__doc__ or "").split())
    assert "six of the seven" not in doc and "until DRE-9511" not in doc
    assert "seven" in doc and "DRE-9511" in doc
    assert "SIGTERM" in doc


def test_importing_proof_record_pr_under_sweep_installs_its_row(stub_bin, tokens):
    """The seventh step since DRE-9511: `proof_record_pr.py sweep` installs
    the counter when the module is imported, and prints its line at exit."""
    done = _run("""
        sys.argv[:] = ["proof_record_pr.py", "sweep", "--repo", "o/r"]
        before = subprocess.run
        import proof_record_pr
        assert subprocess.run is not before, "nothing was installed"
        import gh_calls
        print("installed:", gh_calls.installed_step())
    """, stub_bin=stub_bin, env=tokens)
    assert done.returncode == 0, done.stderr
    assert "installed: proof-record-sweep" in done.stdout.splitlines()
    assert _lines(done) == [f"{TAG} step=proof-record-sweep main=0 read-pool=0 workflow=0"]


def test_proof_reach_declares_the_line_and_the_pool_selection():
    import proof_reach

    rows = {e["tag"]: e for e in proof_reach.load()["log_lines"]}
    line = rows[TAG]
    assert (line["printed_by"], line["constant"]) == ("scripts/gh_calls.py", "TAG")
    when = line["when"]
    assert "slot 1" in when and "decide" in when
    assert "seven Reconcile sweep step scripts" in when
    assert "six" not in when and "until DRE-9511" not in when and "DRE-9511" in when
    assert "SIGTERM" in when
    assert "every subcommand" in when  # switch_reason.py's `check` prints it too
    pool = rows["dispatch-pool:"]
    assert (pool["printed_by"], pool["constant"]) == ("scripts/dispatch_pool.py", None)
    for form in ("→ selected slot", "selector error", "no additional pool apps configured",
                 "no repo to probe"):
        assert form in pool["when"], form
    assert rows["github-calls:"] == {
        "tag": "github-calls:",
        "printed_by": "scripts/github_calls_reading.py",
        "constant": "TAG",
        "when": "every job a wiring card places the emit step in, one line per login, "
                "since DRE-6914",
    }
    assert proof_reach.check(ROOT) == []
