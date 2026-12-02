#!/usr/bin/env python3
"""Every Reconcile sweep step counts its GitHub calls per token (DRE-9509).

Nothing counted the `gh` calls a sweep step starts, so nobody could say what
the sweep spends on the main bot (installation 123249480), which ran out nine
times between 2026-11-30 6:41 PM and 2026-12-01 11:44 AM PT. This module is
the count, and only the count: it moves no read. A step script prints ONE
line on stdout when it ends — by itself (a return or `sys.exit`), or cut by
SIGTERM. Today six of the seven do; the seventh, `proof_record_pr.py`, prints
none until DRE-9511 installs it:

    github-calls-per-token: step=<step> main=<n> read-pool=<n> workflow=<n>

The tag is not `github-calls:`. That one is `github_calls_reading.py`'s
(DRE-6914): a meter's rise, an upper bound shared with other callers, never a
count. `config/proof-reach.json` declares both, and the two never read alike.

## How a call is counted

`install_for_main()` wraps `subprocess.run` once per process. A call whose
command's first word is `gh` is counted at the moment it is made — before it
runs, so a call that raises (a timeout) is counted too, and a read retried by
`gh_read_retry.read` counts once per attempt. The call's token is the
`GH_TOKEN` of the environment it ran with: its `env=` when given, else
`os.environ` at that moment. The values it is compared with are read at that
same moment, from the call's `env=` when given and from `os.environ`, and a
match in either counts:

  - equal to a non-empty `GH_READ_TOKEN` or `GH_SIBLING_READ_TOKEN` value is
    `read-pool`;
  - otherwise, equal to a non-empty `GH_DISPATCH_TOKEN` value is `workflow`;
  - anything else is `main`.

An empty or unset variable matches nothing, so with `GH_READ_TOKEN` unset
every read counts as `main`, which is the truth. Reading the values at each
call is what keeps `Dispatch proof runs` right: `proof_dispatch._read_as` puts
the sibling reader's value into `os.environ["GH_READ_TOKEN"]` for the length
of each read of a sibling repository. A counter that kept the value it saw at
install would count every one of those reads under `main`. No token value is
kept, and none — nor any part of one — is ever printed, logged, written or put
into an exception message.

Every `gh` call the process starts is counted, the ones imported modules start
for themselves included (`card_pr`, `stranded_fix`, `hung_job`, …), and no
call site is edited to be counted. The wrapper calls through to the
`subprocess.run` it replaced, so a counter installed later over it still sees
every call. A caller that kept its own reference to `subprocess.run` before
the install is not counted.

## Where it is installed

`STEPS` maps a step script's file name to its step name, and
`install_for_main()` installs only when the process's own script
(`sys.argv[0]`'s base name) is a row, under that row's name; for any other
script — pytest, `linear_ops.py`, `proof_step_limit.py` — it does nothing. A
row in `SUBCOMMANDS` also names the subcommand (`sys.argv[1]`) it counts:
`proof_record_pr.py` is counted under `sweep` only, so the `decide` every
proof run makes prints no line. It is idempotent: a second call neither
double-counts nor prints a second line.

`gh_read_retry` calls it at import, which covers `reconcile.py`,
`proof_overdue_sweep.py`, `proof_overdue_act.py` and (through `reconcile`)
`proof_dispatch.py` without an edit to them. `green_light_reply.py` and
`switch_reason.py` reach `gh_read_retry` only through function-level imports,
so each calls it at its own module top. `proof_record_pr.py` is the same
case and does not call it yet: its rows in `STEPS` and `SUBCOMMANDS` are
pre-wired for DRE-9511, which adds the call, and are unreached today, so the
`Close proof records that cannot merge` step prints no line. `reconcile.py`
prints it wherever else it runs too (`plan.yml`, `linear-sync.yml`), and
`switch_reason.py` under every subcommand, its CI guard's `check` included.

The line is printed at exit (`atexit`), and on SIGTERM. `proof_step_limit.py`
cuts a step with SIGTERM, and Python's default SIGTERM ends the process
without `atexit`, so the longest pass, the one worth measuring most, would
print nothing. The handler is `linear_ops`'s, copied: it prints the line, then
hands the signal on to the handler the process had already set (`linear_ops`'s
own, whichever of the two came first) or re-raises the default, so the step
still dies by the signal. It leaves an ignored SIGTERM ignored and does
nothing off the main thread. The line is printed once, however the process
ends. A step SIGKILLed after `KILL_GRACE` prints none.

## What `read-pool` does and does not say

`read-pool` counts the calls made with the `GH_READ_TOKEN` (or
`GH_SIBLING_READ_TOKEN`) value, and that token is not always a pool bot's. The
`Select dispatch-pool app` step (`dispatch_pool.py select`) picks slot 1, the
main App, when no spare slot is readable, on a `selector-error`, and in a repo
with no spare-slot secrets (`no-pool`, `single-app`). The read token is then
minted from the main App, and so is the sibling reader, which is minted from
the same selected slot. Their values still differ from `GH_TOKEN`'s, so those
calls count under `read-pool` although they spent the main bot. The counter
cannot see which App minted a token. The run's own `dispatch-pool:` line, in
the `Select dispatch-pool app` step's log, is the way to tell: a run whose
line selected slot 1 (`→ selected slot 1 (…)`, `selector error … (slot 1)`,
or `no additional pool apps configured`) counted main-bot calls under
`read-pool`, sibling reads included. Read that line beside this one.

## What the lines do not count

The lines are the step scripts' own `gh` calls, not every GitHub call the job
makes, and their sum is not the whole job. Uncounted:

  - the `Close proof records that cannot merge` step's calls, until DRE-9511;
  - a step SIGKILLed after `proof_step_limit.py`'s grace, whose count is lost;

  - the `Proof overdue alarm` step (`proof_step_limit.py alarm`: one
    `gh run list` and up to `LOOK_BACK_RUNS` `gh run view` reads on
    `GH_READ_TOKEN`);
  - the `proof_step_limit.py run --alarm` wrapper process around
    `Dispatch proof runs`, which makes the same look-back reads itself;
  - the `Select dispatch-pool app` step (`dispatch_pool.py select`:
    `PROBE_SAMPLES` probes of `repos/<repo>` per slot through `urllib`,
    slot 1's on the main bot);
  - the token mints and checkouts the actions make;
  - any call made through `urllib` or `http.client` rather than a `gh`
    process.
"""

from __future__ import annotations

import atexit
import functools
import os
import signal
import subprocess  # nosec B404 — wrapped, never called with new arguments here
import sys
import threading
from collections.abc import Sequence

#: Opens the line; `config/proof-reach.json` declares it.
TAG = "github-calls-per-token:"

#: A step script's file name → its step name in the line.
STEPS = {
    "reconcile.py": "sweep",
    "proof_dispatch.py": "proof-dispatch",
    "proof_record_pr.py": "proof-record-sweep",
    "proof_overdue_sweep.py": "proof-overdue",
    "proof_overdue_act.py": "proof-overdue-act",
    "green_light_reply.py": "green-light-reply",
    "switch_reason.py": "switches",
}

#: A row of `STEPS` that counts under one subcommand (`sys.argv[1]`) only.
SUBCOMMANDS = {"proof_record_pr.py": "sweep"}

#: The line's columns, in order, and the variables whose values sort a call.
COLUMNS = ("main", "read-pool", "workflow")
READ_POOL_VARS = ("GH_READ_TOKEN", "GH_SIBLING_READ_TOKEN")
WORKFLOW_VARS = ("GH_DISPATCH_TOKEN",)

_lock = threading.Lock()
_state: dict = {"step": None, "counts": dict.fromkeys(COLUMNS, 0), "reported": False}


def step_for(argv: list[str]) -> str | None:
    """The step `argv` runs, or None when it is no sweep step."""
    if not argv:
        return None
    script = os.path.basename(argv[0] or "")
    step = STEPS.get(script)
    if step is None:
        return None
    sub = SUBCOMMANDS.get(script)
    if sub is not None and argv[1:2] != [sub]:
        return None
    return step


def installed_step() -> str | None:
    """The step the counter is installed under, or None."""
    return _state["step"]


def is_gh(args: tuple, kwargs: dict) -> bool:
    """True iff the command `subprocess.run` was handed starts with `gh`.

    It indexes, never iterates: a one-shot iterable (a generator) is not
    counted rather than losing its first word to the counter."""
    command = args[0] if args else kwargs.get("args")
    if isinstance(command, (str, bytes)):
        words = os.fsdecode(command).split()
        first = words[0] if words else ""
    elif isinstance(command, os.PathLike):
        first = os.fsdecode(command)
    elif isinstance(command, Sequence) and len(command):
        first = os.fsdecode(command[0])
    else:
        return False
    return os.path.basename(first) == "gh"


def column(env) -> str:
    """The column of a `gh` call run with `env` (None: the process's own)."""
    environ = os.environ
    sources = [environ] if env is None else [env, environ]
    token = (environ if env is None else env).get("GH_TOKEN") or ""

    def matches(names) -> bool:
        return bool(token) and any(
            token == (source.get(name) or "") for source in sources for name in names)

    if matches(READ_POOL_VARS):
        return "read-pool"
    if matches(WORKFLOW_VARS):
        return "workflow"
    return "main"


def line() -> str:
    counts = _state["counts"]
    return f"{TAG} step={_state['step']} " + " ".join(f"{c}={counts[c]}" for c in COLUMNS)


def _note(args: tuple, kwargs: dict) -> None:
    try:
        if not is_gh(args, kwargs):
            return
        col = column(kwargs.get("env"))
    except Exception:  # pragma: no cover — a count must never fail a call
        return
    with _lock:
        _state["counts"][col] += 1


def _report_at_exit() -> None:
    if _state["reported"]:
        return
    _state["reported"] = True
    try:
        print(line(), flush=True)
    except Exception:  # pragma: no cover — telemetry must never fail an exit
        pass


# A cut step still reports — `linear_ops._on_sigterm` and
# `_install_sigterm_report`, copied (see the docstring above).
_previous_sigterm: dict = {}


def _on_sigterm(signum, frame) -> None:
    _report_at_exit()
    previous = _previous_sigterm.get("handler")
    if callable(previous):
        previous(signum, frame)
        return
    signal.signal(signal.SIGTERM, signal.SIG_DFL)
    os.kill(os.getpid(), signal.SIGTERM)


def _install_sigterm_report() -> None:
    """Idempotent. Leaves an IGNORED SIGTERM ignored, and does nothing off the
    main thread, where Python refuses a handler."""
    try:
        current = signal.getsignal(signal.SIGTERM)
        if current == signal.SIG_IGN or (
            getattr(current, "__module__", None) == __name__
            and getattr(current, "__name__", None) == "_on_sigterm"
        ):
            return
        _previous_sigterm["handler"] = current
        signal.signal(signal.SIGTERM, _on_sigterm)
    except (ValueError, OSError, AttributeError):  # pragma: no cover
        pass


def install_for_main() -> None:
    """Install the counter when this process's own script is a sweep step;
    otherwise, and on any call after the first, do nothing."""
    if _state["step"] is not None:
        return
    step = step_for(list(sys.argv))
    if step is None:
        return
    beneath = subprocess.run

    @functools.wraps(beneath)
    def run(*args, **kwargs):
        _note(args, kwargs)
        return beneath(*args, **kwargs)

    _state["step"] = step
    subprocess.run = run
    atexit.register(_report_at_exit)
    _install_sigterm_report()
