#!/usr/bin/env python3
"""Is a review of this pull request waiting or running? (DRE-14286)

A pull request has one review slot, and whatever takes it cancels what is in it:
a review started again, a crashed one restarted, a branch updated from its base.
Every step that does one of these asks this question right before it acts, and
stands back while the answer holds.

The answer never blocks for good. The review's job is stopped by its own limit
after 65 minutes, so one that has had its machine for more than `COUNTS_FOR`
minutes is hung and holds nothing. One that still waits for a machine is never
replaced, since a new one would only go to the back of the line. And one that
GitHub never started, queued with no job at all for more than
`NEVER_STARTED_AFTER` minutes, holds nothing.

A run started with `gh workflow run` is listed under the default branch, and only
its title can name its pull request ("QA Review #1940"). Most of these are started
by the pipeline itself (the sweep's `reconcile._nudge`), the others by hand. One whose
title names none may be for any pull request, so it holds each. Only the pipeline's
own project gives its runs that title today, since December 27, 2026; in the others
such a run holds every pull request until it ends. That is ordinary, not rare: 258
of them in ten projects in the 30 days before December 29, 2026, half of them longer
than 7 minutes. An older run that is started again keeps its old title.

What can't be read holds: "can't tell" is never "no review". A review that starts
in the moment between the last read and the caller's step can't be seen; the list
of the ones started this way is read last, so that this moment is short.

`read` is the caller's own way to ask GitHub: it takes a `gh` argv and answers
the text, or None when the read failed. This module writes nothing.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess  # nosec B404
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

CLEAR, RUNNING, WAITING, HUNG, UNREAD = "clear", "running", "waiting", "hung", "unread"
NEVER_STARTED = "never started"

#: Minutes a running review counts for, from when its job got a machine.
COUNTS_FOR = 90
#: Minutes a queued run may have no job. The number and its reason are
#: `stranded_fix.DEAD_QUEUED_RUN_MINUTES`' (DRE-9773), and so is the limit to
#: `queued`: a run in any other status may rightly have no job yet.
NEVER_STARTED_AFTER = 30
#: Runs made in this many hours are listed. An older run that was started again
#: keeps its old time. One that a push started is found by the pull request's head;
#: one started with `gh workflow run` isn't listed there, so those go further back.
HOURS_BACK = 24
#: GitHub lets a run be started again for 30 days; two more leave room.
DISPATCHED_DAYS_BACK = 32
MAX_PAGES = 10

#: The review workflow's name. The callers' file is named this in every project.
WORKFLOW = "QA Review"
PIPELINE = "dreadnought-foundry/bureau-pipeline"


@dataclass(frozen=True)
class Look:
    kind: str
    why: str = ""
    run: int | None = None

    @property
    def holds(self) -> bool:
        return self.kind in (RUNNING, WAITING, UNREAD)


class _Unread(Exception):
    """A read the answer rests on could not be made, or came back incomplete."""


def titled(run: dict, workflow: str | None = WORKFLOW) -> int | None:
    """The number of the pull request the run's title names, or None. Only the
    workflow's own name plus the number names one, and no other title that
    happens to end in a number."""
    match = workflow and re.fullmatch(rf"{re.escape(workflow)} #(\d+)",
                                      run.get("display_title") or "")
    return int(match.group(1)) if match else None


def workflow_file(repo: str) -> str:
    """The file a review is started from: the pipeline's own project keeps the
    shared steps under the name every other project gives its calling file."""
    return "pr-review.yml" if repo == PIPELINE else "qa-review.yml"


def look(read: Callable[[list], str | None], repo: str, workflow: str, *,
         number: int, branch: str, head: str, now: datetime) -> Look:
    day, weeks = ((now - back).strftime("%Y-%m-%dT%H:%M:%SZ") for back in (
        timedelta(hours=HOURS_BACK), timedelta(days=DISPATCHED_DAYS_BACK)))
    runs = f"repos/{repo}/actions/workflows/{workflow}/runs"
    try:
        listed = [*_runs(read, f"{runs}?created=%3E%3D{day}&per_page=100",
                         "the reviews of the last day"),
                  *_runs(read, f"{runs}?head_sha={head}&per_page=100",
                         f"the reviews at head {head[:7]}"),
                  *_runs(read, f"{runs}?created=%3E%3D{weeks}&event=workflow_dispatch"
                               "&per_page=100", "the reviews started with `gh workflow run`")]
        live = {run["id"]: run for run in listed
                if run["status"] != "completed" and _may_be_ours(run, number, branch, head)}
        found = [_one(read, repo, run, now) for run in live.values()]
    except _Unread as e:
        return Look(UNREAD, f"could not read {e}")
    for kind in (RUNNING, WAITING, HUNG, NEVER_STARTED):
        for one in found:
            if one.kind == kind:
                return one
    return Look(CLEAR)


def _may_be_ours(run: dict, number: int, branch: str, head: str) -> bool:
    if run["event"] == "workflow_dispatch":
        return titled(run) in (None, number)
    return run.get("head_branch") == branch or run.get("head_sha") == head


def _one(read: Callable, repo: str, run: dict, now: datetime) -> Look:
    """One unfinished run, by whether its job has a machine yet."""
    ident = run["id"]
    whose = ("; no push started it and its title names no pull request, so it may be "
             "for another" if run["event"] == "workflow_dispatch" and titled(run) is None else "")
    waited = _minutes(run.get("run_started_at") or run["created_at"], now, ident)
    late = run["status"] == "queued" and waited > NEVER_STARTED_AFTER
    started = None
    if run["status"] == "in_progress" or late:
        what = f"the jobs of run {ident}"
        page = _page(read, f"repos/{repo}/actions/runs/{ident}/jobs?per_page=100", what, "jobs")
        if late and not page["jobs"]:
            if page["total_count"]:
                raise _Unread(what)
            return Look(NEVER_STARTED, f"GitHub never started the review in run {ident}: it has "
                                       f"been queued for {waited} minutes with no job{whose}",
                        ident)
        started = min((job["started_at"] for job in page["jobs"]
                       if job.get("status") == "in_progress" and job.get("started_at")),
                      default=None)
    if started is None:
        return Look(WAITING, f"the review in run {ident} has waited {waited} minutes for a "
                             f"machine{whose}", ident)
    minutes = _minutes(started, now, ident)
    if minutes > COUNTS_FOR:
        return Look(HUNG, f"the review in run {ident} has been running for {minutes} minutes, "
                          f"past its own limit, and counts as hung{whose}", ident)
    return Look(RUNNING, f"the review in run {ident} has been running for {minutes} minutes"
                         f"{whose}", ident)


def _minutes(stamp: str, now: datetime, ident: int) -> int:
    try:
        return int((now - datetime.fromisoformat(stamp.replace("Z", "+00:00"))).total_seconds()
                   // 60)
    except (ValueError, AttributeError, TypeError) as e:
        raise _Unread(f"when run {ident} started") from e


def _page(read: Callable, path: str, what: str, needs: str) -> dict:
    try:
        page = json.loads(read(["gh", "api", path]) or "null")
    except ValueError as e:
        raise _Unread(what) from e
    if (not isinstance(page, dict) or not isinstance(page.get(needs), list)
            or not isinstance(page.get("total_count"), int)):
        raise _Unread(what)
    return page


def _runs(read: Callable, path: str, what: str) -> list:
    """Every run on the list, page by page; a list cut short is unread. Each run
    counts once: a run made between two pages pushes one onto both of them, and
    counting it twice would make a list that misses the new one look whole."""
    out: dict = {}
    for number in range(1, MAX_PAGES + 1):
        page = _page(read, path if number == 1 else f"{path}&page={number}", what,
                     "workflow_runs")
        had = len(out)
        for run in page["workflow_runs"]:
            if not isinstance(run, dict) or not all(
                    run.get(key) for key in ("id", "status", "event", "created_at")):
                raise _Unread(f"{what}: a run on the list names too little")
            out[run["id"]] = run
        if len(out) >= page["total_count"] or len(out) == had:
            break
    if len(out) < page["total_count"]:
        raise _Unread(f"{what}: only {len(out)} of {page['total_count']} were listed")
    return list(out.values())


def _gh(argv: list) -> str | None:
    """One read on this process's own GH_TOKEN; None when it failed."""
    done = subprocess.run(argv, capture_output=True, text=True, check=False)  # nosec B603 B607
    return done.stdout if done.returncode == 0 else None


def main(argv: list | None = None) -> int:
    """For the shell steps: one line, `wait: <why>` or `go`. A caller that gets
    neither waits, so a crash here is never read as "no review". A run that was
    passed over is named on the log."""
    parser = argparse.ArgumentParser(description=main.__doc__)
    for name in ("--repo", "--branch", "--head"):
        parser.add_argument(name, required=True)
    parser.add_argument("--number", type=int, required=True)
    args = parser.parse_args(argv)
    if not args.branch:  # a review a push started is known by its branch
        print("wait: could not read the pull request's branch")
        return 0
    found = look(_gh, args.repo, workflow_file(args.repo), number=args.number,
                 branch=args.branch, head=args.head, now=datetime.now(UTC))
    if found.kind in (HUNG, NEVER_STARTED):
        print(f"passed over: {found.why}", file=sys.stderr)
    print(f"wait: {found.why}" if found.holds else "go")
    return 0


if __name__ == "__main__":
    sys.exit(main())
