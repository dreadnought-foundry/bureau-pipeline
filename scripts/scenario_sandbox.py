#!/usr/bin/env python3
"""A product's test sandbox, started and stopped for a scenario run (DRE-15423).

A scenario run plays a product as the people who use it, on the product's own
test sandbox. The product says how that sandbox starts in one file,
`.github/bureau/scenarios.json`, beside the `proof-local.json` whose shape and
reader (`scripts/proof_local.py`) this copies. This module is the file's one
reader, and the one place the sandbox is started and stopped.
`docs/scenario-run.md` is the human contract.

The start is the workflow's own step, never the agent's, so a sandbox that
does not come up is known before any model time is spent. It runs the product's
own code, so that code is handed nothing of the job's environment: only
`PATH`, `LANG`, a fresh temporary `HOME`, `TEST_SANDBOX_PORT=0`, and
`KEEL_FIND_LINKS` when `--packages` is given.

This is the second copy of that shape. The first is agent-bureau's
`scripts/onboarding_test_sandbox_check.py` (`environment()`, `Start`,
`_stop_group`), which does the same for onboarding; CI checks out one
repository, so neither can import the other. Two things differ here. The
sandbox outlives `start`, so its output goes to a file and not a pipe. And a
process that left the group — a database server that put itself in the
background — is found by the temporary `HOME` only this sandbox was given.

CLI, run from the repository's root:
    scenario_sandbox.py check   [--file PATH]
    scenario_sandbox.py scope   --changed FILE
    scenario_sandbox.py start   [--packages DIR] --state FILE
    scenario_sandbox.py restart --state FILE
    scenario_sandbox.py stop    --state FILE

Exit 0 when it did what was asked, 1 with the reason on stderr when it did
not. `scope` prints `in_scope=true|false` and nothing else on stdout, which is
what `$GITHUB_OUTPUT` takes.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path, PurePosixPath
from typing import NamedTuple
from urllib.parse import urlsplit

#: Opens every line the CLI prints, `scope`'s answer apart.
TAG = "scenario-sandbox"

DECLARATION = ".github/bureau/scenarios.json"
REQUIRED = ("start", "start_seconds", "people", "paths")
OPTIONAL = ("guide",)
PERSON_KEYS = ("key", "kind")
#: The run's own time limit is worked out from this one.
MAX_START_SECONDS = 900

WEB = "test-sandbox: web"
UP = "test-sandbox: up"
LOCAL_HOSTS = ("localhost", "127.0.0.1")

#: The only variables of the caller's environment the sandbox sees, each with
#: what it gets when the caller has none.
PASSED_THROUGH = {"PATH": os.defpath, "LANG": "C.UTF-8"}

POLL_SECONDS = 0.1
#: How long the sandbox gets to end itself before SIGKILL, and how long
#: SIGKILL gets to be seen.
TERM_SECONDS = 10
KILL_SECONDS = 5
#: How much of a failed start's output its message carries.
LAST_LINES = 20
LINE_CHARS = 300

_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_PROC = Path("/proc")


class Failed(Exception):
    """What was asked for was not done; the message says why."""


class Declaration(NamedTuple):
    start: str
    start_seconds: int
    people: list
    paths: list
    guide: str | None


# ---------------------------------------------------------------------------
# The declaration
# ---------------------------------------------------------------------------

def _text(value, label: str) -> str:
    """A one-line, non-empty string."""
    if not isinstance(value, str) or not value.strip():
        raise Failed(f"`{label}` must be a non-empty string")
    if _CONTROL.search(value):
        raise Failed(f"`{label}` must be one line with no control characters")
    return value


def _keys(data: dict, required, optional, where: str) -> None:
    known = (*required, *optional)
    extra = sorted(set(data) - set(known))
    if extra:
        raise Failed(f"{where} carries unknown key(s) {', '.join(extra)} — "
                     f"the keys are {', '.join(known)}")
    missing = [f"`{key}`" for key in required if key not in data]
    if missing:
        raise Failed(f"{where} is missing {', '.join(missing)}")


def _inside(value, label: str) -> str:
    """A path written from the repository's root, staying inside it."""
    path = _text(value, label)
    if PurePosixPath(path).is_absolute() or {".", ".."} & set(path.split("/")):
        raise Failed(f"`{label}` {path} must be written from the repository's "
                     f"root, with no leading `/`, `.` or `..`")
    return path


def _start(value) -> str:
    command = _text(value, "start")
    try:
        shlex.split(command)
    except ValueError as exc:
        raise Failed(f"`start` {command!r} cannot be read as a command: {exc}") from None
    return command


def _start_seconds(value) -> int:
    if isinstance(value, bool) or not isinstance(value, int) \
            or not 0 < value <= MAX_START_SECONDS:
        raise Failed(f"`start_seconds` {value!r} must be a whole number of "
                     f"seconds from 1 to {MAX_START_SECONDS}")
    return value


def _people(value) -> list:
    if not isinstance(value, list) or not value:
        raise Failed("`people` must be a list naming at least one person")
    seen = set()
    for i, person in enumerate(value):
        at = f"people[{i}]"
        if not isinstance(person, dict):
            raise Failed(f"`{at}` must be an object with " + " and ".join(PERSON_KEYS))
        _keys(person, PERSON_KEYS, (), f"`{at}`")
        key = _text(person["key"], f"{at}.key")
        _text(person["kind"], f"{at}.kind")
        if key in seen:
            raise Failed(f"`{at}.key` {key} is declared twice in `people`")
        seen.add(key)
    return value


def _paths(value) -> list:
    if not isinstance(value, list) or not value:
        raise Failed("`paths` must be a list of at least one glob — empty, no "
                     "change would ever be in scope")
    return [_inside(path, f"paths[{i}]") for i, path in enumerate(value)]


def _guide(value, root: Path) -> str:
    guide = _inside(value, "guide")
    found = (root / guide).resolve()
    if not found.is_file() or not found.is_relative_to(root.resolve()):
        raise Failed(f"`guide` {guide} is not a file in the repository")
    return guide


def validate(data, root: Path) -> Declaration:
    """`data` (the parsed file) as a `Declaration`, or `Failed` naming the
    first thing wrong. `root` is the repository the guide is looked for in."""
    if not isinstance(data, dict):
        raise Failed("the file must hold one JSON object")
    _keys(data, REQUIRED, OPTIONAL, "the file")
    return Declaration(
        start=_start(data["start"]),
        start_seconds=_start_seconds(data["start_seconds"]),
        people=_people(data["people"]),
        paths=_paths(data["paths"]),
        guide=_guide(data["guide"], root) if "guide" in data else None,
    )


def load(root: Path, path=None) -> Declaration:
    path = Path(path) if path else root / DECLARATION
    try:
        return validate(json.loads(path.read_text(encoding="utf-8")), root)
    except OSError as exc:
        raise Failed(f"{path} cannot be read: {exc.strerror or exc}") from None
    except ValueError as exc:
        raise Failed(f"{path} is not valid JSON: {exc}") from None
    except Failed as exc:
        raise Failed(f"{path} is invalid — {exc}") from None


# ---------------------------------------------------------------------------
# Scope
# ---------------------------------------------------------------------------

def in_scope(paths, changed) -> bool:
    """Does a changed file fall under `paths`? `proof_release.under` is the
    release train's own reading of a surface's `paths`. It is imported here
    because only this command needs it."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from proof_release import under
    return any(under(path, paths) for path in changed)


def changed_files(path) -> list:
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise Failed(f"the list of changed files {path} cannot be read: {exc}") from None
    files = [line.rstrip("\r") for line in text.split("\n") if line.strip()]
    if not files:
        raise Failed(f"the list of changed files {path} is empty, so nobody can "
                     f"say whether this change is in scope")
    return files


# ---------------------------------------------------------------------------
# The state file
# ---------------------------------------------------------------------------
# `root` and `packages` say how to start it again. `run_dir` (its HOME and its
# output) and `pgid` are there from the moment it is started, before it is up,
# so a start that was cut off can still be stopped. `up` and `web` are there
# only while it is up.

def read_state(path: Path) -> dict | None:
    """The state, or None when nothing was ever written."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as exc:
        raise Failed(f"the state file {path} cannot be read: {exc}") from None
    if not text.strip():
        return None
    try:
        state = json.loads(text)
    except ValueError as exc:
        raise Failed(f"the state file {path} is not valid JSON: {exc}") from None
    pgid = state.get("pgid") if isinstance(state, dict) else None
    # A group id of 0, 1 or below would signal this script or everything.
    if not isinstance(state, dict) or not isinstance(state.get("root"), str) \
            or not (pgid is None or (type(pgid) is int and pgid > 1)):
        raise Failed(f"the state file {path} is not one this script wrote")
    return state


def write_state(path: Path, state: dict) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        beside = path.with_name(path.name + ".new")
        beside.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
        os.replace(beside, path)
    except OSError as exc:
        raise Failed(f"the state file {path} cannot be written: {exc}") from None


# ---------------------------------------------------------------------------
# Processes
# ---------------------------------------------------------------------------

def _group(pgid: int | None) -> list:
    """What `os.kill` takes to reach the group: each running member's pid,
    or, with no /proc to read, the group itself. One that has ended and waits
    to be reaped is not running."""
    if pgid is None:
        return []
    if not _PROC.joinpath("self", "stat").exists():
        try:
            os.killpg(pgid, 0)
        except (ProcessLookupError, PermissionError):
            return []
        return [-pgid]
    found = []
    for entry in _PROC.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            stat = (entry / "stat").read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        state, _ppid, group = stat.rpartition(")")[2].split()[:3]
        if int(group) == pgid and state not in ("Z", "X"):
            found.append(int(entry.name))
    return found


def _by_home(home: str | None) -> list:
    """Every running process that was handed this sandbox's own HOME,
    whatever group it is in now. Empty where there is no /proc."""
    if home is None or not _PROC.is_dir():
        return []
    marker, found = b"HOME=" + os.fsencode(home), []
    for entry in _PROC.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            if marker in (entry / "environ").read_bytes().split(b"\0"):
                found.append(int(entry.name))
        except OSError:
            continue            # gone, or another user's
    return found


def _signal(targets, sig) -> None:
    for target in targets:
        try:
            os.kill(target, sig)
        except (ProcessLookupError, PermissionError):
            pass


def _end(targets, sig, seconds: float) -> None:
    """Signal what `targets()` finds and wait up to `seconds` for it to be
    gone. SIGKILL is sent again to whatever appears meanwhile. SIGTERM is sent
    once, so a helper the sandbox runs to clean up is left to finish."""
    _signal(targets(), sig)
    deadline = time.monotonic() + seconds
    while (left := targets()) and time.monotonic() < deadline:
        if sig == signal.SIGKILL:
            _signal(left, sig)
        time.sleep(0.05)


def end_sandbox(state: dict) -> None:
    """End every process of the start `state` records, then remove its
    temporary folder. The group goes first and alone: it may still need the
    database server it left outside the group to clean up after itself."""
    pgid, run_dir = state.get("pgid"), state.get("run_dir")
    home = str(Path(run_dir) / "home") if run_dir else None
    for targets in (lambda: _group(pgid), lambda: _by_home(home)):
        _end(targets, signal.SIGTERM, TERM_SECONDS)
        _end(targets, signal.SIGKILL, KILL_SECONDS)
    left = [*_group(pgid), *_by_home(home)]
    if left:
        raise Failed(f"the sandbox is still running after SIGKILL: process "
                     f"{', '.join(map(str, left))}")
    if run_dir:
        shutil.rmtree(run_dir, ignore_errors=True)


# ---------------------------------------------------------------------------
# Start and stop
# ---------------------------------------------------------------------------

def environment(home: Path, packages: str | None) -> dict:
    """Everything the sandbox's process sees."""
    env = {name: os.environ.get(name) or default
           for name, default in PASSED_THROUGH.items()}
    env["HOME"] = str(home)
    env["TEST_SANDBOX_PORT"] = "0"
    if packages:
        env["KEEL_FIND_LINKS"] = packages
    return env


def _address(line: str) -> tuple | None:
    """`("web" | "up", url)` for a line that carries an address, None for any
    other line. An address that is not this machine's is refused."""
    for opening in (WEB, UP):
        if line != opening and not line.startswith(opening + " "):
            continue
        rest = line[len(opening):].split()
        if not rest:
            raise Failed(f"`{opening}` carries no address")
        url = rest[0]
        try:
            parts = urlsplit(url)
            host, _port = parts.hostname, parts.port
        except ValueError:
            raise Failed(f"`{opening}` carries {url}, which is not an address") from None
        if parts.scheme not in ("http", "https") or not host:
            raise Failed(f"`{opening}` carries {url}, which is not an http address")
        # A browser reads `\` as `/` and the text before `@` as a name, so
        # either can show one host and open another.
        if host not in LOCAL_HOSTS or "\\" in url or "@" in parts.netloc:
            raise Failed(f"`{opening}` carries {url}, whose host {host} is not "
                         f"this machine — only {' or '.join(LOCAL_HOSTS)} is")
        return opening.rpartition(" ")[2], url
    return None


def _wait_up(proc, output: Path, seconds: int) -> dict:
    """The addresses, once the up line is printed and the start still runs."""
    deadline = time.monotonic() + seconds
    web, partial = [], b""
    with open(output, "rb") as fh:
        while True:
            # Both read before the output, so the last lines are never missed.
            code, late = proc.poll(), time.monotonic() >= deadline
            *lines, partial = (partial + fh.read()).split(b"\n")
            up = None
            for line in lines:
                found = _address(line.decode("utf-8", "replace").strip())
                if found and found[0] == "web":
                    web.append(found[1])
                elif found:
                    up = found[1]
                    break
            if code is not None:
                raise Failed(f"start exited {code}, and it has to keep running")
            if up:
                return {"up": up, "web": web}
            if late:
                raise Failed(f"start printed no `{UP}` line within {seconds} seconds")
            time.sleep(POLL_SECONDS)


def _tail(output: Path) -> str:
    """The last lines of the output, each marked so that none opens a line of
    the job's log, where GitHub would read it as a command."""
    try:
        text = output.read_bytes().decode("utf-8", "replace")
    except OSError:
        return ""
    lines = [line[:LINE_CHARS] for line in text.splitlines() if line.strip()]
    if not lines:
        return "\nIt printed nothing."
    return "\nIts last output:\n" + "\n".join(f"  | {line}" for line in lines[-LAST_LINES:])


def start_sandbox(declaration: Declaration, root: str, packages: str | None,
                  state_path: Path) -> dict:
    """Start it and wait until it is up. On any failure nothing is left
    running, and the state file says nothing is."""
    how = {"root": root, "packages": packages}
    run_dir = Path(tempfile.mkdtemp(prefix="scenario-sandbox-")).resolve()
    home, output = run_dir / "home", run_dir / "output.log"
    state = {**how, "run_dir": str(run_dir)}
    try:
        home.mkdir()
        write_state(state_path, state)
        with open(output, "wb") as log:
            try:
                proc = subprocess.Popen(
                    shlex.split(declaration.start), cwd=root,
                    env=environment(home, packages), stdin=subprocess.DEVNULL,
                    stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
            except (OSError, ValueError) as exc:
                raise Failed(f"start {declaration.start!r} could not run: {exc}") from None
        state["pgid"] = proc.pid        # start_new_session: the leader's pid
        write_state(state_path, state)
        state.update(_wait_up(proc, output, declaration.start_seconds))
        write_state(state_path, state)
    except BaseException as exc:
        said = _tail(output) if "pgid" in state else ""
        end_sandbox(state)
        write_state(state_path, how)
        if isinstance(exc, Failed):
            raise Failed(f"{exc}{said}") from None
        raise
    return state


def _say_up(state: dict) -> None:
    for url in state["web"]:
        print(f"{TAG}: web {url}")
    print(f"{TAG}: up {state['up']}")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def cmd_check(args) -> None:
    found = load(Path.cwd(), args.file)
    print(f"{TAG}: ok — {len(found.people)} people, {len(found.paths)} path(s), "
          f"up within {found.start_seconds} seconds")


def cmd_scope(args) -> None:
    answer = in_scope(load(Path.cwd()).paths, changed_files(args.changed))
    print(f"in_scope={'true' if answer else 'false'}")


def cmd_start(args) -> None:
    declaration = load(Path.cwd())
    packages = None
    if args.packages:
        if not args.packages.is_dir():
            raise Failed(f"the packages folder {args.packages} is not there")
        packages = str(args.packages.resolve())
    state = read_state(args.state)
    if state and "pgid" in state:
        raise Failed(f"{args.state} already holds a started sandbox — `restart` "
                     f"or `stop` it")
    _say_up(start_sandbox(declaration, str(Path.cwd()), packages, args.state))


def cmd_restart(args) -> None:
    state = read_state(args.state)
    if state is None:
        raise Failed(f"there is no state file {args.state}, so there is no "
                     f"sandbox to start again")
    # Read first: a file that is wrong now leaves the running sandbox alone.
    declaration = load(Path(state["root"]))
    end_sandbox(state)
    _say_up(start_sandbox(declaration, state["root"], state.get("packages"), args.state))


def cmd_stop(args) -> None:
    state = read_state(args.state)
    if state is None:
        print(f"{TAG}: nothing to stop — no state file {args.state}")
        return
    end_sandbox(state)
    write_state(args.state, {"root": state["root"], "packages": state.get("packages")})
    print(f"{TAG}: stopped")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)

    check = sub.add_parser("check", help="validate the product's file")
    check.add_argument("--file", help=f"default: {DECLARATION}")
    check.set_defaults(func=cmd_check)

    scope = sub.add_parser("scope", help="does this change touch what the file names?")
    scope.add_argument("--changed", required=True, help="a file of changed paths, one a line")
    scope.set_defaults(func=cmd_scope)

    start = sub.add_parser("start", help="start the sandbox and leave it running")
    start.add_argument("--packages", type=Path, help="a folder of Keel's wheels")
    start.set_defaults(func=cmd_start)

    restart = sub.add_parser("restart", help="stop it and start it again, with fresh data")
    restart.set_defaults(func=cmd_restart)

    stop = sub.add_parser("stop", help="end every process it started")
    stop.set_defaults(func=cmd_stop)

    for command in (start, restart, stop):
        command.add_argument("--state", type=Path, required=True,
                             help="where the addresses are written")

    args = parser.parse_args(argv)
    try:
        args.func(args)
    except Failed as exc:
        print(f"{TAG}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
