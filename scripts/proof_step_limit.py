#!/usr/bin/env python3
"""A proof step of the sweep ends at its own limit, green (DRE-9101).

Reconcile's `call / sweep` job ran out its 10-minute job limit 38 times
between 2026-10-25 and 2026-11-03, on every runner service. Each time a proof
step — `Dispatch proof runs` or `Proof overdue` — held a silent wait of 205 to
348 s, and the job died in whichever one was running when the ten minutes ran
out. A job-limit death concludes `cancelled` and counts as a hung job against
the machine it ran on, although the fault is the job's.

`run` bounds one proof command inside its step. It runs the command as a child
process, its output passed straight through, and stops it when the limit runs
out: SIGTERM, then SIGKILL `KILL_GRACE` seconds later if it is still running.
Both go to the child's whole process group, so a `gh` the proof script started
is stopped with it — the step pipes this script through `tee`, which ends only
when every writer of the pipe is gone. A child stopped this way is a CUT pass,
and the script prints, to stdout:

    ::warning title=Proof step cut at its limit::<name> was cut at its <n> s limit (DRE-9101); the next full sweep runs the pass again
    proof-step-limit: cut step="<name>" limit=<n>s

and exits 0. A child that ends by itself exits with its own status, so a real
failure of a proof script stays red. With `--until`, the limit is the seconds
left until that moment, and a command with no time left is not started and is
reported cut with `limit=0s`.

## Why a cut ends green

`medic.yml` fires on a run that concluded `failure` or `timed_out`, and
`medic_classify.py` has no class for a step that ran out its own limit. A cut
that failed its step would turn about a third of Reconcile runs red, and the
medic would re-run each one — a second full sweep — and then file a
"Pipeline failure" card. A cut pass is a stopped process, like a job-limit
death: the next full sweep runs the pass again.

## The two alarms (DRE-9470)

A limit cuts every pass that meets a long wait, and a repo whose passes wait
most of the time is a repo whose proofs are not being dispatched, or whose
overdue proofs are not being told. That is accepted, and told, by two alarms,
each with its own console notice:

* `run --alarm`, on `Dispatch proof runs` only, after the dispatch's own
  command: key `proof-dispatch-cut:<repo slug>`. The cut line's name is the
  workflow step's name here, so the look-back reads past runs by it, and a
  past pass counts as cut when that step ran for at least this pass's limit
  (80 s); no clean pass in the 83 sweeps read on 2026-11-03 ran past 31 s.
* the `alarm` subcommand, in its own step, `Proof overdue alarm`, run after
  `Proof overdue` and never inside it — there it would spend the act's share
  of the step's one budget and lengthen the very step its look-back measures:
  key `proof-overdue-cut:<repo slug>`. It judges this pass from the step's log
  (`--log`): cut when the log holds a `proof-step-limit: cut` line, the
  sweep's or the act's, and clean otherwise. No log (no proof-run stub) reads
  nothing and raises nothing. Its look-back reads past runs by the workflow
  step's own name (`--step "Proof overdue"`), kept apart from the names in
  the cut lines (`Proof overdue / sweep`, `Proof overdue / act`), and a past
  pass counts as cut when the step ran its whole budget (`--budget`, 120 s),
  whichever command was cut. `--key-prefix` takes only the two keys.

  Since DRE-9587 the sweep is handed the same `--until` and stops reading
  at its own read deadline, `RESERVE` seconds before it, so it writes its
  comments, note and alert and ends by itself, printing
  `proof-overdue: ended at its time limit · …` when cards were left unread.
  Such a pass leaves no cut line, and this alarm reads it as ended by
  itself; `run` still cuts a sweep that overruns. The act has no deadline
  of its own and runs in what the sweep left: a pass whose act is cut is
  still a cut pass, by its log and by the look-back, and the overdue key
  resolves only after three passes in a row in which the sweep and the act
  both end by themselves.

Each reads this repo's previous completed runs of the calling workflow
(`GITHUB_WORKFLOW_REF`), at most `LOOK_BACK_RUNS` of them, as `GH_READ_TOKEN`,
newest first, their `gh run view` calls at most `READS_AT_ONCE` at a time,
and stops once it has the passes it needs. A card-scoped pass, whose proof
steps were `skipped`, is passed over.

* After a cut pass it reads up to `WINDOW` full passes, this one included
  (12), and prints

      proof-step-limit: <dispatch|overdue> cut on <k> of the last <m> full passes

  and raises one WARN console notice when at least `RAISE_AT` of them (8)
  were cut, naming the cut runs with their PT start times. Fewer than 12
  passes found still raise on 8 cut among them.
* After a pass that ended by itself it reads back to the first cut pass, at
  most `CLEAN_TO_RESOLVE - 1` full passes (2), and prints

      proof-step-limit: <dispatch|overdue> ended by itself on <j> full passes in a row

  and resolves the notice when `j` reaches `CLEAN_TO_RESOLVE` (3), as
  `read_fallback_alert.settle` resolves its own. A healthy repo pays two run
  reads for it. One lucky pass no longer clears a repo cut on most.

The look-back and the notice call share one `ALARM_TIMEOUT` (15 s), and no
read is started in its last `NOTICE_RESERVE` seconds (5), which are kept for
the notice call. A cut pass is judged on the passes read before then: 8 cut
among them still raise. A clean pass whose two previous passes were not both
read resolves nothing. A run list that does not answer, a read that fails, a
clean pass short of its two, a notice call that fails or does not answer in
time, or a notice the door did not take, prints

    proof-step-limit: alarm UNKNOWN (<reason>)

raises nothing and never changes the step's status: `run` keeps its child's,
and `alarm` always exits 0.

## The vendor boundary (`standards/vendor-boundaries.md`)

The same answers hold for both keys.

* Q1, the actor: the reconcile reusable already raises notices
  (`read-fallback:`, `standing-defect:`), and the console door admits it;
  `Proof overdue alarm` runs in the same job as the same actor.
* Q2, the credentials: the look-back goes out as `GH_READ_TOKEN`, the pool
  App the sweep's reads ride, in both steps; the job already holds
  `id-token: write`, which the notice client needs. A token that cannot read
  Actions is `alarm UNKNOWN`.
* Q3, a retry: a re-run raises the same key and the door answers `repeat`.
* Q4, the limits: the door refuses a key outside `^[A-Za-z0-9_.:-]{1,120}$`,
  and `proof-dispatch-cut:<slug>` and `proof-overdue-cut:<slug>` are inside
  it. Each alarm makes at most one run list and `LOOK_BACK_RUNS` run views per
  pass, four at a time, all as the read token.
* Q5, a crash mid-flow: a cut before the dispatch's alarm, or a job stopped
  between `Proof overdue` and `Proof overdue alarm`, leaves the notice as the
  last pass left it, and the next full pass settles it.

## Usage

    python3 scripts/proof_step_limit.py run --step <name> \\
        (--limit <seconds> | --until <epoch seconds>) [--alarm] -- <command…>
    python3 scripts/proof_step_limit.py alarm \\
        --key-prefix (proof-dispatch-cut | proof-overdue-cut) --step <workflow step> \\
        --budget <seconds> --log <the step's log>
"""
from __future__ import annotations

import argparse
import json
import math
import os
import signal
import subprocess
import sys
import threading
import time
from collections import deque
from datetime import datetime
from zoneinfo import ZoneInfo

TAG = "proof-step-limit:"
#: Seconds between the SIGTERM and the SIGKILL.
KILL_GRACE = 5
#: One alarm's whole budget: the look-back and the notice call together. The
#: job holds two alarms, so its 10 minutes count this twice, and 20 s is the
#: most that still fits (tests/test_proof_step_limit.py). A 12-pass look-back
#: read four at a time took 6 to 9 s on bureau-pipeline's Reconcile history
#: of 2026-11-30 and 12-01 (DRE-9470), inside the 10 s it is given here.
ALARM_TIMEOUT = 15
#: The seconds of `ALARM_TIMEOUT` kept for the notice call: no read is started
#: in them, and one still running is given up, so the notice is still said.
NOTICE_RESERVE = 5
#: The full passes the look-back judges, this one included, and how many of
#: them cut raise the notice. A repo cut on most passes is cut on some passes
#: that happen to begin on cards that cost nothing, so "four in a row" almost
#: never held where 46 of 59 passes were cut (DRE-9470); 8 of 12 is two in
#: three. Fewer passes found still raise on 8 cut among them.
WINDOW = 12
RAISE_AT = 8
#: The passes in a row, this one included, that must end by themselves before
#: the notice resolves: one lucky pass no longer clears a repo cut on most.
CLEAN_TO_RESOLVE = 3
#: The `gh run view` calls in flight at once, newest first: a run view
#: answered in about a second, and 21 of them were the most a 12-pass
#: look-back needed on the measured history.
READS_AT_ONCE = 4
#: How far back the look-back lists: the 11 earlier full passes plus the
#: card-scoped runs between them, at most 21 runs on the measured history, and
#: the runs still in progress.
LOOK_BACK_RUNS = 30
SEVERITY = "WARN"
CARD = "DRE-9101"
ALARM_CARD = "DRE-9470"
DISPATCH_PREFIX = "proof-dispatch-cut"
OVERDUE_PREFIX = "proof-overdue-cut"
#: What each key says; nothing in the overdue alarm says "dispatch".
WORDS = {
    DISPATCH_PREFIX: {
        "noun": "dispatch",
        "title": "{slug}'s proof dispatch was cut on {k} of the last {m} sweeps",
        "first": "`{step}` was cut at its {limit} s limit on {k} of the last {m} full "
                 "{slug} sweeps",
        "cost": "A cut pass stops at the card it was reading and dispatches none of the "
                "proofs after it; each run's step summary names that card.",
    },
    OVERDUE_PREFIX: {
        "noun": "overdue",
        "title": "{slug}'s overdue-proof pass ran out of time on {k} of the last {m} sweeps",
        "first": "`{step}` ran out its {limit} s budget on {k} of the last {m} full "
                 "{slug} sweeps",
        "cost": "A pass that runs out of time posts no overdue comment for the cards it "
                "did not reach and no daily note, and the act after it is cut short or "
                "never started; each run's step summary names the card the sweep was "
                "reading.",
    },
}
_PT = ZoneInfo("America/Los_Angeles")


def notice_key(key_prefix: str, repo_slug: str) -> str:
    return f"{key_prefix}:{repo_slug}"


def _say(text: str) -> None:
    print(f"{TAG} {text}", flush=True)


# ── the limit ───────────────────────────────────────────────────────────────


def _signal_group(child: subprocess.Popen, sig: int) -> None:
    try:
        os.killpg(child.pid, sig)
    except (ProcessLookupError, PermissionError):
        pass


def run_limited(command: list[str], limit: float) -> tuple[bool, int]:
    """`(cut, status)`: the command run as a child in its own process group,
    stopped when `limit` seconds have passed."""
    child = subprocess.Popen(command, start_new_session=True)  # nosec B603 — the step's own argv

    def forward(signum, _frame):
        # The runner stopping this step stops the child's group with it.
        _signal_group(child, signum)
        sys.exit(128 + signum)

    before = {sig: signal.signal(sig, forward) for sig in (signal.SIGTERM, signal.SIGINT)}
    try:
        try:
            return False, _status(child.wait(timeout=limit))
        except subprocess.TimeoutExpired:
            pass
        _signal_group(child, signal.SIGTERM)
        try:
            child.wait(timeout=KILL_GRACE)
        except subprocess.TimeoutExpired:
            pass
        # Always, after the grace: a grandchild that ignored the SIGTERM still
        # holds the step's pipe open after the child itself has gone.
        _signal_group(child, signal.SIGKILL)
        child.wait()
        return True, 0
    finally:
        for sig, handler in before.items():
            signal.signal(sig, handler)


def _status(code: int) -> int:
    """A child killed by a signal of its own is the shell's 128 + n."""
    return 128 - code if code < 0 else code


def _print_cut(name: str, limit: int) -> None:
    print(f"::warning title=Proof step cut at its limit::{name} was cut at its {limit} s "
          f"limit ({CARD}); the next full sweep runs the pass again", flush=True)
    _say(f'cut step="{name}" limit={limit}s')


# ── the alarm ───────────────────────────────────────────────────────────────


class _Unknown(Exception):
    """The alarm could not read or say what it needed; the reason is printed."""


class _Late(_Unknown):
    """A read not answered before the look-back's cut-off, `NOTICE_RESERVE`
    seconds before the alarm's timeout. A cut pass is judged on the passes
    read before it; a clean one that has not read its two is UNKNOWN."""


def _left(deadline: float) -> float:
    left = deadline - time.monotonic()
    if left <= 0:
        raise _Unknown(f"no answer within {ALARM_TIMEOUT:g} s")
    return left


def _gh(cutoff: float, *args: str):
    """One `gh` read as GH_READ_TOKEN, its JSON answer, before the cut-off."""
    what = f"gh {' '.join(args[:2])}"
    left = cutoff - time.monotonic()
    if left <= 0:
        raise _Late(f"{what} was not started: the look-back's "
                    f"{ALARM_TIMEOUT - NOTICE_RESERVE:g} s were spent")
    env = dict(os.environ)
    token = os.environ.get("GH_READ_TOKEN")
    if token:
        env["GH_TOKEN"] = token
    try:
        done = subprocess.run(["gh", *args], capture_output=True, text=True, env=env,  # nosec B603 B607
                              timeout=left, check=False)
    except subprocess.TimeoutExpired as e:
        raise _Late(f"{what} did not answer within the look-back's "
                    f"{ALARM_TIMEOUT - NOTICE_RESERVE:g} s") from e
    except OSError as e:
        raise _Unknown(f"gh could not run: {e}") from e
    if done.returncode != 0:
        said = (done.stderr or done.stdout).strip().splitlines()
        raise _Unknown(f"{what} exited {done.returncode}"
                       + (f": {said[-1][:200]}" if said else ""))
    try:
        return json.loads(done.stdout)
    except ValueError as e:
        raise _Unknown(f"{what} answered no JSON") from e


def _within(deadline: float, call):
    """`call()`'s answer, or `_Unknown` when it raises or outlasts the
    deadline — the thread is abandoned, and the process ends without it."""
    answer: dict = {}

    def work():
        try:
            answer["value"] = call()
        except BaseException as e:  # noqa: BLE001 — handed to the caller below
            answer["error"] = e

    worker = threading.Thread(target=work, daemon=True, name="proof-step-limit-notice")
    worker.start()
    worker.join(_left(deadline))
    if worker.is_alive():
        raise _Unknown(f"the notice call did not answer within {ALARM_TIMEOUT:g} s")
    if "error" in answer:
        error = answer["error"]
        raise _Unknown(f"the notice call failed: {type(error).__name__}: {error}")
    return answer["value"]


def _when(stamp: str) -> datetime:
    return datetime.fromisoformat(stamp.replace("Z", "+00:00"))


def _pt(stamp: str) -> str:
    when = _when(stamp).astimezone(_PT)
    return f"{when.strftime('%I:%M %p').lstrip('0')} PT on {when.strftime('%Y-%m-%d')}"


def _workflow() -> str:
    ref = os.environ.get("GITHUB_WORKFLOW_REF") or ""
    path = ref.split("@", 1)[0]
    if "/.github/workflows/" not in path:
        raise _Unknown("GITHUB_WORKFLOW_REF names no workflow file")
    return path.rsplit("/", 1)[-1]


def _step_seconds(view: dict, step: str) -> float | None:
    """How long the run's step ran, or None when it did not run."""
    for job in view.get("jobs") or ():
        for found in job.get("steps") or ():
            if found.get("name") != step:
                continue
            if found.get("conclusion") in (None, "", "skipped"):
                return None
            if not found.get("startedAt") or not found.get("completedAt"):
                return None
            return (_when(found["completedAt"]) - _when(found["startedAt"])).total_seconds()
    return None


def _view(repo: str, run: dict, cutoff: float):
    """One run's `gh run view`, started now on a thread of its own: a call
    that answers its view, or raises `_Unknown`."""
    answer: dict = {}

    def work():
        try:
            answer["value"] = _gh(cutoff, "run", "view", str(run.get("databaseId")),
                                  "--repo", repo, "--json", "jobs")
        except BaseException as e:  # noqa: BLE001 — handed to the caller below
            answer["error"] = e

    worker = threading.Thread(target=work, daemon=True, name="proof-step-limit-read")
    worker.start()

    def result():
        # `_gh` ends its own `gh` at the cut-off; the second is the margin
        # for the thread to say so.
        worker.join(max(0.0, cutoff - time.monotonic()) + 1)
        if worker.is_alive():
            raise _Late(f"gh run view {run.get('databaseId')} did not answer within "
                        f"the look-back's {ALARM_TIMEOUT - NOTICE_RESERVE:g} s")
        if "error" in answer:
            error = answer["error"]
            raise error if isinstance(error, _Unknown) else _Unknown(
                f"gh run view failed: {type(error).__name__}: {error}")
        return answer["value"]

    return result


def _passes(repo: str, runs: list[dict], step: str, threshold: float, cutoff: float, *,
            want: int, stop_at_cut: bool) -> tuple[list[tuple[dict, bool]], _Unknown | None]:
    """Up to `want` earlier full passes `(run, cut)`, newest first, and why
    the reading stopped short of them (None when it did not).

    The views are read in the listing's order, at most `READS_AT_ONCE` — and
    never more than the passes still wanted — at a time, and none is started
    past the cut-off. A run whose `step` did not run is a card-scoped pass,
    read and passed over. With `stop_at_cut` the reading ends at the first
    cut pass."""
    passes: list[tuple[dict, bool]] = []
    flight: deque = deque()
    queued = deque(runs)
    while True:
        wanted = want - len(passes)
        while queued and len(flight) < min(READS_AT_ONCE, wanted) and time.monotonic() < cutoff:
            run = queued.popleft()
            flight.append((run, _view(repo, run, cutoff)))
        if not flight:
            if queued:
                return passes, _Late(f"the look-back's {ALARM_TIMEOUT - NOTICE_RESERVE:g} s "
                                     f"were spent with {len(passes)} earlier full pass(es) read")
            return passes, None
        run, result = flight.popleft()
        try:
            view = result()
        except _Unknown as e:
            return passes, e
        seconds = _step_seconds(view if isinstance(view, dict) else {}, step)
        if seconds is None:
            continue
        passes.append((run, seconds >= threshold))
        if len(passes) >= want or (stop_at_cut and passes[-1][1]):
            return passes, None


def look_back(step: str, threshold: float, deadline: float, *, want: int,
              stop_at_cut: bool = False) -> tuple[dict, list[tuple[dict, bool]], _Unknown | None]:
    """This run; up to `want` previous `(run, cut)` whose `step` ran, newest
    first, a pass counting cut when its `step` ran `threshold` seconds or
    more; and why the reading stopped short. A run list that does not
    answer raises `_Unknown`."""
    repo = os.environ.get("REPO") or os.environ.get("GITHUB_REPOSITORY") or ""
    if not repo:
        raise _Unknown("no REPO")
    cutoff = deadline - NOTICE_RESERVE
    this = str(os.environ.get("GITHUB_RUN_ID") or "")
    runs = _gh(cutoff, "run", "list", "--repo", repo, "--workflow", _workflow(),
               "--limit", str(LOOK_BACK_RUNS),
               "--json", "databaseId,status,conclusion,createdAt")
    if not isinstance(runs, list):
        raise _Unknown("gh run list answered no list")
    current = next((r for r in runs if str(r.get("databaseId")) == this), None)
    if current is None:
        raise _Unknown(f"this run ({this or 'no GITHUB_RUN_ID'}) is not in the listing")
    earlier = [r for r in runs if r is not current and r.get("status") == "completed"]
    passes, stopped = _passes(repo, earlier, step, threshold, cutoff, want=want,
                              stop_at_cut=stop_at_cut)
    return current, passes, stopped


def _run_line(repo: str, run: dict) -> str:
    server = os.environ.get("GITHUB_SERVER_URL") or "https://github.com"
    run_id = run.get("databaseId")
    return f"- run {run_id}, started {_pt(run['createdAt'])}: {server}/{repo}/actions/runs/{run_id}"


def _count(n: int) -> str:
    return {2: "two", 3: "three", 4: "four", 5: "five"}.get(n, str(n))


def title(key_prefix: str, repo_slug: str, cut: int, read: int) -> str:
    return WORDS[key_prefix]["title"].format(slug=repo_slug, k=cut, m=read)


def body(key_prefix: str, repo_slug: str, repo: str, runs: list[dict], read: int,
         step: str, limit: int) -> str:
    words = WORDS[key_prefix]
    first = words["first"].format(step=step, limit=limit, k=len(runs), m=read, slug=repo_slug)
    named = "\n".join(_run_line(repo, run) for run in runs)
    return (f"{first} ({ALARM_CARD}):\n\n{named}\n\n{words['cost']} This alert resolves when "
            f"{_count(CLEAN_TO_RESOLVE)} {words['noun']} passes in a row end by themselves.")


def alarm_after_cut(key_prefix: str, step: str, limit: int, repo_slug: str) -> None:
    """A cut pass: raise the notice when `RAISE_AT` of the last `WINDOW` full
    passes, this one included, were cut, or of as many as were read."""
    deadline = time.monotonic() + ALARM_TIMEOUT
    noun = WORDS[key_prefix]["noun"]
    try:
        current, passes, stopped = look_back(step, limit, deadline, want=WINDOW - 1)
        runs = [current] + [run for run, was_cut in passes if was_cut]
        read = 1 + len(passes)
        _say(f"{noun} cut on {len(runs)} of the last {read} full passes")
        if len(runs) < RAISE_AT:
            # Out of time with fewer than `RAISE_AT` cut is a judgement on the
            # passes read; a read that failed is not.
            if stopped is not None and not isinstance(stopped, _Late):
                raise stopped
            return
        import pipeline_notice  # noqa: PLC0415 — the console only when it is told
        repo = os.environ.get("REPO") or os.environ.get("GITHUB_REPOSITORY") or ""
        outcome = _within(deadline, lambda: pipeline_notice.raise_notice(
            notice_key(key_prefix, repo_slug), severity=SEVERITY,
            title=title(key_prefix, repo_slug, len(runs), read),
            body=body(key_prefix, repo_slug, repo, runs, read, step, limit), fallback=None))
        if outcome == "lost":
            raise _Unknown("notice lost")
    except _Unknown as e:
        _say(f"alarm UNKNOWN ({e})")


def alarm_after_clean(key_prefix: str, step: str, limit: int, repo_slug: str) -> None:
    """A pass that ended by itself: resolve the notice when the
    `CLEAN_TO_RESOLVE - 1` full passes before it ended by themselves too."""
    deadline = time.monotonic() + ALARM_TIMEOUT
    noun = WORDS[key_prefix]["noun"]
    try:
        _, passes, stopped = look_back(step, limit, deadline, want=CLEAN_TO_RESOLVE - 1,
                                       stop_at_cut=True)
        clean = 1
        for _, was_cut in passes:
            if was_cut:
                break
            clean += 1
        _say(f"{noun} ended by itself on {clean} full passes in a row")
        if clean < CLEAN_TO_RESOLVE:
            if any(was_cut for _, was_cut in passes):
                return
            raise stopped or _Unknown(f"{len(passes)} earlier full pass(es) found of the "
                                      f"{CLEAN_TO_RESOLVE - 1} it needs")
        import pipeline_notice  # noqa: PLC0415 — the console only when it is told
        outcome = _within(deadline, lambda: pipeline_notice.resolve_notice(
            notice_key(key_prefix, repo_slug)))
        if outcome == "resolve-refused":
            raise _Unknown("notice resolve-refused")
    except _Unknown as e:
        _say(f"alarm UNKNOWN ({e})")


def _log_cut(path: str) -> bool | None:
    """Whether the step's log holds a `cut` line; None when there is no log."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return any(line.startswith(f"{TAG} cut ") for line in f)
    except FileNotFoundError:
        return None


def _repo_slug() -> str:
    slug = os.environ.get("REPO_SLUG")
    if slug:
        return slug
    repo = os.environ.get("REPO") or os.environ.get("GITHUB_REPOSITORY") or ""
    return repo.rsplit("/", 1)[-1].lower()


# ── the CLI ─────────────────────────────────────────────────────────────────


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="proof_step_limit.py")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="run one proof command under its step's limit")
    run.add_argument("--step", required=True, help="the step's name, as the cut line says it")
    bound = run.add_mutually_exclusive_group(required=True)
    bound.add_argument("--limit", type=int, help="seconds the command may run")
    bound.add_argument("--until", type=int, help="the epoch second the command must end by")
    run.add_argument("--alarm", action="store_true",
                     help="tell a dispatch cut on most passes (Dispatch proof runs only)")
    run.add_argument("argv", nargs=argparse.REMAINDER)
    alarm = commands.add_parser("alarm", help="judge a step's pass from its log, and tell "
                                              "a step cut on most passes")
    alarm.add_argument("--key-prefix", required=True, choices=sorted(WORDS),
                       help="the notice's key, before `:<repo slug>`")
    alarm.add_argument("--step", required=True,
                       help="the workflow step whose past runs the look-back reads")
    alarm.add_argument("--budget", required=True, type=int,
                       help="seconds at or past which a past run of the step counts cut")
    alarm.add_argument("--log", required=True,
                       help="this pass's log: cut when it holds a `proof-step-limit: cut` line")
    return parser


def alarm_command(args) -> int:
    """The `alarm` subcommand: this pass judged from its step's log. No log
    reads nothing and raises nothing. Always 0 — the alarm never changes a
    step's status."""
    cut = _log_cut(args.log)
    if cut is None:
        _say(f"no {args.log} — nothing read, nothing raised")
        return 0
    if cut:
        alarm_after_cut(args.key_prefix, args.step, args.budget, _repo_slug())
    else:
        alarm_after_clean(args.key_prefix, args.step, args.budget, _repo_slug())
    return 0


def main(argv=None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "alarm":
        return alarm_command(args)
    command = args.argv[1:] if args.argv[:1] == ["--"] else args.argv
    if not command:
        _parser().error("run needs a command after --")
    # `--until` waits out exactly the time left, and says it in whole
    # seconds, rounded up: 119.4 s left of a 120 s budget is `limit=120s`.
    left = args.until - time.time() if args.until is not None else float(args.limit)
    limit = max(0, math.ceil(left))
    if left <= 0:
        cut, status = True, 0
    else:
        cut, status = run_limited(command, left)
    if cut:
        _print_cut(args.step, limit)
    if args.alarm:
        # The cut line's name is the workflow step's own here, so the
        # look-back reads past runs by it.
        if cut:
            alarm_after_cut(DISPATCH_PREFIX, args.step, limit, _repo_slug())
        else:
            alarm_after_clean(DISPATCH_PREFIX, args.step, limit, _repo_slug())
    return status


if __name__ == "__main__":
    sys.exit(main())
