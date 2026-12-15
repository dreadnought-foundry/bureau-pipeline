"""Start a full sweep in any repo whose own schedule has stopped firing (DRE-10741).

Each product repo's backstop is a full Reconcile sweep its own stub schedules
every 15 minutes. In DeltaSolv, GitHub started that schedule about twice a day
in the week to 2026-12-14 — 2 scheduled runs in 21.75 hours, beside 80 in
agent-bureau and atlas — so everything only the full sweep does was missing
for hours at a time: a pull request red only because `main` was red stayed red
(`stale_merge_ref.py`), Dependabot pull requests went unreviewed, queued cards
were not promoted. Why GitHub stops firing one repo's schedules is not known.
This clock does not need to know: it starts the sweep itself.

THE ONE READING — THE LAST FULL SWEEP
-------------------------------------
`last_full_sweep()` is the one definition, and Nightly Watch's sweep alert
reads it too (`nightly_watch._read_sweep`). A run of the repo's sweep workflow
on the default branch is a FULL sweep when it is:

  * a `schedule` or `workflow_dispatch` run — always full, because the stub
    passes an empty `sweep_reason` on both;
  * a `repository_dispatch` run whose `arm` job is listed and not `skipped`.
    The reusable `reconcile.yml` gates `arm` on `inputs.sweep_reason == ''`,
    and the stub passes `client_payload.reason` through as `sweep_reason`, so
    a dispatch with no `reason` — this clock's — runs it, and the relay's
    single-card pass lists it `skipped`. The run list alone cannot tell the
    two apart: same event, same bot, same title `reconcile`. Read on
    bureau-pipeline's own Reconcile, 2026-12-14: dispatch run 49388727137
    lists `call / arm` as `skipped`, schedule run 49400968182 as `success`;
  * a `repository_dispatch` run still queued or in progress with no `arm`
    conclusion yet. It counts as full for the clock, so that the clock never
    starts a sweep on top of one that may already be full, however long it
    has waited. Nightly Watch asks a different question — whether a full
    sweep RAN — so it reads with `concluded=True`: a run that has not
    finished, of any event, is passed over and the reading goes on to the
    newest full sweep that did. A dispatch stuck in the queue therefore
    silences the clock and is raised by the watch.

How it is read: one page of the workflow's runs, newest first, with no
`event=` filter. A run's jobs are read only for a `repository_dispatch` run
newer than the newest `schedule` or `workflow_dispatch` run, and the reading
stops at the first full sweep. At most `JOBS_READS_PER_REPO` jobs reads per
repo per reading: past that, or at the end of the page, the last full sweep is
older than the oldest run read. If that run is older than the caller's age the
repo is overdue; otherwise the reading is UNSURE — nothing is started, and the
line says so. A run's age is from its `created_at`.

THE CLOCK
---------
`.github/workflows/sweep-clock.yml` runs `tick` once per roster owner, with
that owner's worker App token, four times an hour. For each of the owner's
roster repos whose last full sweep is older than `clock_after_minutes` in
`config/sweep-watch.json` it sends ONE `POST repos/<owner/repo>/dispatches`,
`event_type: reconcile`, with a `client_payload` that carries no `reason` and
no `identifier` — so the stub runs the full pass, `arm` included. The App
token holds contents:write, which is what the dispatches API needs (the
worker cannot use `workflow_dispatch`: its token has no Actions write,
DRE-1254). A clock-started sweep is exactly one scheduled sweep's work, and a
repo whose own schedule is healthy is never past the age, so it is never swept
a second time.

Nothing is started for an archived repo, a repo with no sweep, a sweep whose
workflow state is not `active`, a sweep whose own file takes no
`repository_dispatch` of type `reconcile`, or a reading that did not come
back — UNKNOWN, THROTTLED, or UNSURE. The listening check is read from each
repo's own sweep file every tick because GitHub answers a dispatch nothing
listens for with 204, exactly as it answers one that starts a run: an
accepted dispatch is not a sweep started. Each tick writes one line per repo to the step summary:
the slug, the age of its last full sweep, the age of its newest `schedule`
run, and what happened, and then the number of GitHub reads the tick made. A
dispatch GitHub refuses fails the leg, naming the repo and GitHub's answer,
after the owner's other repos have been read.

The sweep workflow is found the way Nightly Watch finds it — `is_sweep` over
the file text on the default branch, never by name — and every read goes
through the watch's read seam (`nightly_watch._gh_api`, `Unreadable`), so a
refused read is UNKNOWN and a throttle stays THROTTLED: after the first
throttled refusal the clock asks nothing more for that owner this tick.

No age is written in this file: both live in `config/sweep-watch.json`, read
by `clock_after_minutes()` here and `nightly_watch.silent_after_minutes()`.
"""

from __future__ import annotations

import argparse
import functools
import json
import os
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import yaml

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import nightly_watch  # noqa: E402
from cron_clock import hours_since  # noqa: E402
from nightly_watch import (  # noqa: E402
    MINUTES_PER_HOUR, RUNS_PAGE, RetryBudget, Unreadable, is_sweep,
)
from release_train import fleet_roster as roster  # noqa: E402

#: The events whose run is always a full sweep: the stub's `sweep_reason` is
#: empty on both.
FULL_EVENTS = ("schedule", "workflow_dispatch")

#: The event the relay's single-card pass and this clock's full sweep share.
DISPATCH_EVENT = "repository_dispatch"

#: The `event_type` the clock sends, and every stub listens for.
EVENT_TYPE = "reconcile"

#: The reusable sweep's job that runs only on a full pass
#: (`if: ${{ inputs.sweep_reason == '' }}` in `reconcile.yml`). GitHub lists
#: it under the caller's job id, `call / arm` in every stub today.
ARM_JOB = "arm"

#: Jobs reads per repo per reading. A count of reads, not an age.
JOBS_READS_PER_REPO = 10

#: Per-reading states, from `judge()`.
RECENT = "recent"
OVERDUE = "overdue"
#: No full sweep found within the cap or the page, and the oldest run read is
#: younger than the age: whether a full sweep ran inside it is unanswered.
UNSURE = "unsure"
#: No run on the default branch at all.
NEVER = "never"
#: The run that decides it carries no readable creation time.
UNDATED = "undated"

#: Per-repo outcomes of one tick.
STARTED = "started"
NOT_ACTIVE = "not_active"
NOT_READ = "not_read"
ARCHIVED = "archived"
NO_SWEEP = "no_sweep"
#: Every active sweep's file takes no `repository_dispatch` of `EVENT_TYPE`.
#: GitHub accepts the dispatch all the same and nothing runs, so none is sent.
NOT_LISTENING = "not_listening"
REFUSED = "refused"


class Refused(RuntimeError):
    """GitHub refused the dispatch. Carries GitHub's answer."""


# --------------------------------------------------------------------------- #
# the ages                                                                     #
# --------------------------------------------------------------------------- #


def clock_after_minutes(path: Path | str | None = None) -> float:
    """`clock_after_minutes` from `config/sweep-watch.json`. A missing,
    non-numeric or non-positive setting is refused with `ValueError`, never
    replaced by a guess — the same rule as `silent_after_minutes`."""
    return nightly_watch.sweep_setting("clock_after_minutes", path)


def minutes_old(record: dict | None, now: str | None) -> float | None:
    """A run's age in minutes from its `created_at`; None when unreadable."""
    if not isinstance(record, dict):
        return None
    hours = hours_since(record.get("created_at"), now=now)
    return None if hours is None else hours * MINUTES_PER_HOUR


# --------------------------------------------------------------------------- #
# the reading                                                                  #
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class FullSweep:
    """What one reading of a sweep's runs found."""

    #: The newest full sweep's run record, or None when none was found.
    run: dict | None
    #: It is still queued or in progress — for a dispatch, with no `arm`
    #: conclusion yet. The clock never starts a sweep on top of it.
    pending: bool
    #: With no full sweep found: the oldest run read. The last full sweep is
    #: older than it. None when the page held no run on the default branch.
    oldest_read: dict | None
    #: The newest `schedule` run on the default branch in the page, or None.
    newest_schedule: dict | None
    #: Jobs reads this reading made, and whether the cap stopped it.
    jobs_reads: int
    capped: bool


@dataclass(frozen=True)
class Judged:
    state: str
    minutes: float | None


def last_full_sweep(api: Callable[[str], object], repo: str, branch: str,
                    workflow_file: str, *,
                    cap: int = JOBS_READS_PER_REPO,
                    concluded: bool = False) -> FullSweep:
    """The last full sweep of `workflow_file` on `branch` — see THE ONE
    READING above. Raises `Unreadable` (throttled or not) when GitHub does
    not answer a read, or answers one with no list in it.

    `concluded=True` is Nightly Watch's reading: whether a full sweep RAN. A
    run that has not finished — a `schedule` or `workflow_dispatch` run still
    queued or in progress, or a dispatch with no `arm` conclusion yet — is
    passed over like a single-card pass, so `pending` is never set. The
    clock reads with the default, so that it never starts a sweep on top of
    one that may already be full."""
    runs = api(f"repos/{repo}/actions/workflows/{workflow_file}/runs"
               f"?per_page={RUNS_PAGE}")
    listed = runs.get("workflow_runs") if isinstance(runs, dict) else None
    if not isinstance(listed, list):
        raise Unreadable("the answer carried no list of runs")
    mine = [r for r in listed
            if isinstance(r, dict) and r.get("head_branch") == branch]
    schedule = next((r for r in mine if r.get("event") == "schedule"), None)
    reads = 0
    oldest = None
    for record in mine:
        event = record.get("event")
        if event in FULL_EVENTS:
            in_flight = record.get("status") != "completed"
            if not (concluded and in_flight):
                return FullSweep(record, in_flight, None, schedule, reads, False)
            oldest = record
            continue
        if event != DISPATCH_EVENT:
            oldest = record
            continue
        if reads >= cap:
            return FullSweep(None, False, oldest, schedule, reads, True)
        reads += 1
        full, pending = _dispatch_is_full(api, repo, record)
        if full and not (concluded and pending):
            return FullSweep(record, pending, None, schedule, reads, False)
        oldest = record
    return FullSweep(None, False, oldest, schedule, reads, False)


def _dispatch_is_full(api, repo: str, record: dict) -> tuple:
    """`(full, pending)` for one `repository_dispatch` run, from its jobs."""
    answer = api(f"repos/{repo}/actions/runs/{record.get('id')}/jobs?per_page=100")
    listed = answer.get("jobs") if isinstance(answer, dict) else None
    if not isinstance(listed, list):
        raise Unreadable(f"the jobs of run {record.get('id')} came back with "
                         f"no list in them")
    arm = next((job for job in listed if isinstance(job, dict)
                and _is_arm(job.get("name"))), None)
    conclusion = (arm or {}).get("conclusion")
    if arm is not None and conclusion:
        return conclusion != "skipped", False
    # No `arm` conclusion yet: full while the run is in flight, never after.
    in_flight = record.get("status") != "completed"
    return in_flight, in_flight


def _is_arm(name) -> bool:
    name = str(name or "").strip()
    return name == ARM_JOB or name.endswith(f" / {ARM_JOB}")


def judge(found: FullSweep, limit: float, now: str | None) -> Judged:
    """Is the last full sweep older than `limit` minutes? Pure."""
    if found.run is not None:
        age = minutes_old(found.run, now)
        if age is None:
            return Judged(UNDATED, None)
        return Judged(OVERDUE if age > limit else RECENT, age)
    if found.oldest_read is not None:
        age = minutes_old(found.oldest_read, now)
        if age is None:
            return Judged(UNDATED, None)
        return Judged(OVERDUE if age > limit else UNSURE, age)
    return Judged(NEVER, None)


# --------------------------------------------------------------------------- #
# the tick                                                                     #
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class Line:
    """One roster repo's line in the tick's summary."""

    slug: str
    repo: str
    outcome: str
    full_age: float | None = None
    full_event: str = ""
    schedule_age: float | None = None
    why: str = ""

    def text(self) -> str:
        return (f"- `{self.slug}` ({self.repo}) — last full sweep "
                f"{self._full()}; newest schedule run {self._schedule()} — "
                f"{self._what()}")

    def _full(self) -> str:
        if self.full_age is None:
            return "not read" if self.outcome != STARTED else "none read"
        when = _age(self.full_age)
        if self.full_event:
            return f"{when} ago ({self.full_event})"
        return f"older than {when}"

    def _schedule(self) -> str:
        if self.schedule_age is None:
            return ("not read" if self.outcome in (NOT_READ, NOT_ACTIVE, ARCHIVED,
                                                   NO_SWEEP, NOT_LISTENING)
                    else "none — no schedule run on the page")
        return f"{_age(self.schedule_age)} ago"

    def _what(self) -> str:
        words = {
            STARTED: "started",
            RECENT: "skipped as recent",
            NOT_ACTIVE: "skipped as not active",
            NOT_READ: "not read",
            ARCHIVED: "no dispatch: the repository is archived",
            NO_SWEEP: "no dispatch: no sweep workflow on the default branch",
            NOT_LISTENING: (f"no dispatch: its sweep does not listen for "
                            f"`{DISPATCH_EVENT}` type `{EVENT_TYPE}`"),
            REFUSED: f"dispatch REFUSED for {self.repo}",
        }[self.outcome]
        return f"{words}: {self.why}" if self.why else words


def _age(minutes: float) -> str:
    # The watch's own wording of a sweep's age: minutes, then hours or days.
    return nightly_watch._sweep_age(minutes / MINUTES_PER_HOUR)


@dataclass
class Tick:
    """One owner's tick: a line per repo, the reads it made, the dispatches."""

    lines: list = field(default_factory=list)
    reads: int = 0
    started: int = 0

    @property
    def failed(self) -> bool:
        return any(line.outcome == REFUSED for line in self.lines)

    def summary(self, owner: str) -> str:
        refused = sum(1 for line in self.lines if line.outcome == REFUSED)
        head = f"### Sweep Clock — {owner or 'the roster'}"
        body = "\n".join(line.text() for line in self.lines) or \
            "- no roster repo for this owner"
        tail = (f"{self.reads} GitHub read(s) this tick; {self.started} "
                f"sweep(s) started, {refused} dispatch(es) refused.")
        return f"{head}\n\n{body}\n\n{tail}\n"


class _Counted:
    """The read seam, counting every read it is asked to make."""

    def __init__(self, api):
        self.api = api
        self.count = 0

    def __call__(self, path):
        self.count += 1
        return self.api(path)


def tick(api: Callable[[str], object], *, roster: dict,
         post: Callable[[str, dict], None], now: str | None = None,
         after: float | None = None) -> Tick:
    """One tick over `roster`: read each repo's last full sweep and start one
    where it is older than `after` minutes (`clock_after_minutes` when not
    given). `post(path, body)` sends the dispatch and raises `Refused`."""
    limit = after if after is not None else clock_after_minutes()
    counted = _Counted(api)
    result = Tick()
    throttled = False
    for slug, repo in sorted(roster.items(), key=lambda item: item[1]):
        if throttled:
            result.lines.append(Line(slug, repo, NOT_READ, why=(
                "GitHub's hourly request budget for this installation was "
                "spent on an earlier read this tick, so nothing more was asked")))
            continue
        try:
            line = _read_repo(counted, slug, repo, now, limit)
        except Unreadable as refusal:
            throttled = refusal.throttled
            line = Line(slug, repo, NOT_READ, why=_unread(refusal))
        if line.outcome == STARTED:
            line = _start(post, line)
            if line.outcome == STARTED:
                result.started += 1
        result.lines.append(line)
    result.reads = counted.count
    return result


def _unread(refusal: Unreadable) -> str:
    if refusal.throttled:
        return (f"GitHub's hourly request budget for this installation was "
                f"spent, so nothing was started and nothing more is asked "
                f"this tick. GitHub said: {refusal}")
    return f"nothing was started. GitHub said: {refusal}"


def _read_repo(api, slug: str, repo: str, now: str | None,
               limit: float) -> Line:
    """One roster repo's line, before any dispatch. Raises `Unreadable`."""
    answer = api(f"repos/{repo}") or {}
    branch = str(answer.get("default_branch") or "")
    if answer.get("archived") is True:
        return Line(slug, repo, ARCHIVED)
    if not branch:
        return Line(slug, repo, NOT_READ, why="GitHub named no default branch")
    sweeps, unread = _sweeps(api, repo, branch)
    if not sweeps:
        if unread:
            return Line(slug, repo, NOT_READ, why=(
                f"whether it has a sweep is unanswered: {unread}"))
        return Line(slug, repo, NO_SWEEP)
    active = [s for s in sweeps if s[2] == "active"]
    if not active:
        states = ", ".join(f"`{path}` is `{state or 'unnamed'}`"
                           for path, _, state, _ in sweeps)
        return Line(slug, repo, NOT_ACTIVE, why=states)
    # GitHub accepts a dispatch no workflow takes, so an accepted one is not
    # a sweep started: only a sweep whose own file listens is sent one.
    listening = [s for s in active if s[3]]
    if not listening:
        paths = ", ".join(f"`{path}`" for path, _, _, _ in active)
        return Line(slug, repo, NOT_LISTENING, why=(
            f"{paths} on the default branch takes no `{DISPATCH_EVENT}` of "
            f"type `{EVENT_TYPE}`, so a dispatch would be accepted and start "
            f"nothing"))
    # Every listening sweep is read; one dispatch reaches all of them.
    decided = None
    for path, _, _, _ in listening:
        found = last_full_sweep(api, repo, branch, path.rsplit("/", 1)[-1])
        judged = judge(found, limit, now)
        line = _line_for(slug, repo, found, judged, limit, now)
        if line.outcome == NOT_READ:
            return line
        if decided is None or line.outcome == STARTED:
            decided = line
    return decided


def listens(text: str) -> bool:
    """Does this workflow file take a `repository_dispatch` of `EVENT_TYPE`?

    A `repository_dispatch` trigger with no `types` filter takes every type.
    Text that does not parse listens for nothing: the clock sends no dispatch
    it cannot show will start a run."""
    try:
        doc = yaml.safe_load(text)
    except yaml.YAMLError:
        return False
    if not isinstance(doc, dict):
        return False
    on = nightly_watch.on_block(doc)
    if DISPATCH_EVENT not in on:
        return False
    trigger = on[DISPATCH_EVENT]
    if not isinstance(trigger, dict) or trigger.get("types") is None:
        return True
    types = trigger["types"]
    if isinstance(types, str):
        types = [types]
    return isinstance(types, list) and EVENT_TYPE in types


def _sweeps(api, repo: str, branch: str) -> tuple:
    """`([(path, name, state, listens)], why-unread)` — every workflow whose
    file on the default branch is a sweep, found from the file, never by
    name, and whether that file takes the clock's dispatch."""
    listing = api(f"repos/{repo}/actions/workflows?per_page=100") or {}
    workflows = listing.get("workflows") or []
    total = listing.get("total_count")
    unread = ""
    if isinstance(total, int) and total > len(workflows):
        unread = (f"it has {total} workflows and only {len(workflows)} came "
                  f"back in one page")
    found = []
    for workflow in workflows:
        path = str(workflow.get("path") or "")
        if not path.startswith(".github/workflows/"):
            continue
        try:
            blob = api(f"repos/{repo}/contents/{path}?ref={branch}")
        except Unreadable as refusal:
            if refusal.not_found:
                continue  # listed, but not a file on the default branch
            if refusal.throttled:
                raise
            unread = unread or f"`{path}` could not be fetched: {refusal}"
            continue
        text = nightly_watch._decode(blob)
        verdict = is_sweep(text) if text is not None else None
        if verdict is None:
            unread = unread or f"`{path}` did not come back as readable YAML"
        elif verdict:
            found.append((path, str(workflow.get("name") or path),
                          str(workflow.get("state") or ""), listens(text)))
    return found, unread


def _line_for(slug: str, repo: str, found: FullSweep, judged: Judged,
              limit: float, now: str | None) -> Line:
    schedule_age = minutes_old(found.newest_schedule, now)
    event = str((found.run or {}).get("event") or "")
    base = dict(full_age=judged.minutes, full_event=event,
                schedule_age=schedule_age)
    threshold = f"{limit:g} minutes"
    if judged.state == UNDATED:
        return Line(slug, repo, NOT_READ, schedule_age=schedule_age, why=(
            "the run that decides it carried no readable creation time"))
    if judged.state == UNSURE:
        return Line(slug, repo, NOT_READ, **base, why=(
            f"no full sweep among the runs read ({found.jobs_reads} jobs "
            f"read, at most {JOBS_READS_PER_REPO}), and the oldest of them is "
            f"inside {threshold}, so whether a full sweep ran inside it is "
            f"unanswered and nothing was started"))
    if found.pending and judged.state in (RECENT, OVERDUE):
        # Never on top of a sweep that may already be full, however long it
        # has waited: one that never starts is the watch's to raise.
        return Line(slug, repo, RECENT, **base, why=(
            f"a sweep that may be full is still "
            f"{found.run.get('status') or 'in flight'}, so none is started on "
            f"top of it"))
    if judged.state == RECENT:
        return Line(slug, repo, RECENT, **base, why=f"inside {threshold}")
    if judged.state == NEVER:
        return Line(slug, repo, STARTED, schedule_age=schedule_age, why=(
            "no run on the default branch on the page"))
    return Line(slug, repo, STARTED, **base, why=f"older than {threshold}")


def _start(post, line: Line) -> Line:
    """Send the one dispatch. A refusal is the line's, with GitHub's answer."""
    body = {"event_type": EVENT_TYPE, "client_payload": {}}
    try:
        post(f"repos/{line.repo}/dispatches", body)
    except Refused as refusal:
        return Line(line.slug, line.repo, REFUSED, line.full_age,
                    line.full_event, line.schedule_age,
                    why=f"GitHub said: {refusal}")
    return line


# --------------------------------------------------------------------------- #
# CLI                                                                          #
# --------------------------------------------------------------------------- #


def _reader():
    """The watch's read seam, with one server-error retry budget per tick."""
    return functools.partial(nightly_watch._gh_api, budget=RetryBudget())


def _gh_post(path: str, body: dict) -> None:
    """`gh api --method POST <path>` with `body` as JSON on stdin, under
    `GH_TOKEN` — the owner's worker App token. `Refused` with GitHub's
    answer when it does not take it."""
    done = subprocess.run(
        ["gh", "api", "--method", "POST", path, "--input", "-"],
        input=json.dumps(body), capture_output=True, text=True)
    if done.returncode != 0:
        raise Refused((done.stderr or done.stdout or "").strip()
                      or f"gh api exited {done.returncode}")


def _cmd_tick(args) -> int:
    fleet = roster(args.map or None, args.owner or None)
    result = tick(_reader(), roster=fleet, post=_gh_post, now=args.now or None)
    text = result.summary(args.owner or "")
    print(text)
    if args.summary:
        with open(args.summary, "a", encoding="utf-8") as fh:
            fh.write(text)
    for line in result.lines:
        if line.outcome == REFUSED:
            print(f"::error::sweep clock: the dispatch to {line.repo} was "
                  f"refused — {line.why}", file=sys.stderr)
    return 1 if result.failed else 0


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    one = sub.add_parser("tick", help="read one owner's sweeps and start the "
                                      "overdue ones")
    one.add_argument("--owner", default="",
                     help="read only this owner's repos — an App installation "
                          "token is scoped to one installation")
    one.add_argument("--map", default="", help="the roster; the fleet map by default")
    one.add_argument("--now", default=None)
    one.add_argument("--summary", default=None,
                     help="append the tick's summary here (the step summary)")
    args = parser.parse_args(argv)
    return {"tick": _cmd_tick}[args.command](args)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
