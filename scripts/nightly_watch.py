"""Alarm when a repo's nightly full CI run on `main` did not run (DRE-4805).

The CEO's decision of 2026-09-24 narrowed PR CI to the suites a change can
reach and put a nightly `schedule:` run on `main` behind it that runs
everything (standards/engineering.md, "CI: narrow per change, whole every
night"). That makes the nightly the ONLY thing that runs the suites a pull
request skipped — and the only thing standing between narrowing and silent
tech debt: *"we have to have an alarm if the nightly one doesn't run so we know
that we're not creating tech debt."*

WHAT ALREADY HAS A RAIL, AND WHY THIS IS NOT IT
-----------------------------------------------
A nightly that runs and goes RED is already repaired. Red-Main Repair
(`red-main-repair.yml`) fires on any failed run whose head branch is the
default branch; it filters on the BRANCH, never on the event, so a scheduled
run that goes red is repaired exactly like a push that goes red. A red nightly
therefore does not alarm here — two alarms on one fact is how both get ignored.

What nothing watches is the run that **never happens**: a schedule GitHub
disabled after 60 days of repo inactivity, a cron typo, a workflow that errors
before any job starts, runs stuck in the queue. Nothing fails, because nothing
ran. It is the shape of the retired channel-staleness alarm (DRE-2552,
retired by DRE-6053) pointed at a different silence. It raises its alarm as a
console alert through `scripts/pipeline_notice.py` (DRE-7456), and the
deduplicated Linear card it filed before is that client's fallback — see
THE CONSOLE ALERT below.

WHO IS WATCHED — COMPUTED, NEVER LISTED
---------------------------------------
Every workflow, in every repo in `config/repo-map.json`, whose file **on the
default branch** triggers on BOTH `pull_request` and `schedule`. That is what
"PR CI with a nightly behind it" looks like in data, whatever it is called:
agent-bureau's `CI` (DRE-3656, live today), Portico's `CI` (DRE-4804), and
bureau-pipeline's own `Pipeline Tests` once DRE-4807 gives it a schedule —
which is why no line below mentions any of those names. A scheduled sweep like
`reconcile.yml` has no `pull_request` trigger and is not a nightly. A repo that
adds a nightly is watched from its first merge; one that removes it stops being
watched. **No roster is kept anywhere**, for the reason
`check_workflow_watchers.py` gives one repo down: a list that is remembered is
a list that drifts, silently, in the direction of watching less.

THE THRESHOLDS
--------------
  * **26 hours** since the newest `schedule` run — a nightly plus two hours of
    slack. GitHub does not promise a scheduled run at the minute (it delays
    hardest at :00, which is why every cron in this repo is off the hour), and
    a run that has not started 26 hours after the last one has missed a whole
    night. A tighter 24 would fire on ordinary scheduler drift; a looser 48
    would let a whole night's suites go unrun without a word.
  * **3 hours** queued or in progress. A full-suite nightly is the longest run
    these repos have — this repo's own unit job is budgeted 20 minutes and
    agent-bureau's whole CI is ten jobs — so three hours is not a slow run, it
    is a run that is not going to finish.
  * **A night's grace for a new schedule** (DRE-4851). A workflow that
    declares a nightly and has no schedule run yet is judged from when its
    file last changed on the default branch, against the same 26 hours. On its
    first evening DRE-4844 called bureau-pipeline's `Pipeline Tests` "never
    ran" 55 minutes after its schedule merged, eight hours before the cron
    could first fire. Younger than that is a new nightly waiting for its first
    run: it does not alarm, and it is not reported as having run either.

A workflow the Actions API lists but whose file is NOT on the default branch —
a probe that ran once on a branch since deleted — is not a nightly on main and
produces no reading. Only GitHub's 404 for the file says so; every other
refusal of the same read stays UNKNOWN.

UNKNOWN IS ITS OWN READING AND NEVER PASSES
-------------------------------------------
This watcher reads repos it does not live in, across three App installations,
so "I could not look" is a routine answer and must never render as "nightly
ok" (standards/console-honesty.md rules 1-3). A repo the token cannot read, a
workflow file that will not fetch, a run listing GitHub declines: each is
reported UNKNOWN and alarms. A missing nightly takes the alert when both
are true, because it is the actionable one, but the unknown is still named in
the body — an alarm that quietly shrinks the world to what it happened to be
able to read is the failure this file is about.

A THROTTLE IS NOT AN UNKNOWN, AND IT STOPS THE READING (DRE-6461)
-----------------------------------------------------------------
An installation's hourly request budget is shared by everything the fleet does
on it, and once the fleet has spent it GitHub refuses every read until the
window resets: watch run 37974687752 was refused eight workflow files in a row
with `API rate limit exceeded for installation ID 123249480`. That is not a
token that cannot see a repo, so it is its own reading, THROTTLED, and never
UNKNOWN. After the first throttled refusal the watcher makes no further read
for that owner and reports every subject not yet read as THROTTLED: the read
seam's minute of backoff, paid once per refused file, would time the job out,
and a job that times out says nothing at all. A throttle never passes and has
its own block, but it has a known end and nothing for anybody to do, so a
throttle alone is said only on the daily re-confirm hour — one that persists
is raised once a day as the UNKNOWN alert, and an ordinary hour's throttle is in
the step summary and nowhere else. A missing nightly or a genuine UNKNOWN
beside it still alarms on any hour.

A SERVER ERROR IS RETRIED, BRIEFLY (DRE-7352)
---------------------------------------------
Watch run 38672076834 was answered `No server is currently available to
service your request. … (HTTP 503)` for one workflow file, and filed the
UNKNOWN card for an outage on GitHub's side that was over in seconds. A read
GitHub answers with `(HTTP 5xx)` is therefore asked again, up to the read
seam's own `ATTEMPTS`, waiting its own `backoff_seconds()` between them — and
only that: a 404, a 403, a throttle, an empty answer and a non-JSON one are
each decided on the first attempt, as before. One watch run spends at most
`SERVER_ERROR_RETRIES_PER_RUN` waits on it in all, so an hour of GitHub
being down cannot run the job out of time; past that, a 5xx is UNKNOWN on its
first attempt. Each retry is one line in the run log, never on the card, and
a 5xx that outlasts its retries is UNKNOWN with GitHub's last answer. The
shared read seam is not changed; this is the watcher's own retry.

A REPO WHOSE SWEEP STOPS (DRE-9866)
----------------------------------
DeltaSolv's sweep — its `Reconcile`, every 15 minutes — did not run from
05:39Z to 17:03Z on 2026-12-08, and nothing said so: a pull request whose
review was cut off at 05:52Z waited 11 hours for the sweep to re-run it. This
watcher already reads every workflow file of every roster repo, so it reads
each repo's sweep too, from the same file text and with no extra file read:

  * **A sweep is found from its file, never by name.** A workflow whose file
    on the default branch has a `schedule` trigger and a job whose `uses:`
    names bureau-pipeline's `.github/workflows/reconcile.yml`, at any ref —
    every fleet repo's stub and this repo's own `self-reconcile.yml`, and not
    the reusable `reconcile.yml` itself, which has no schedule.
  * **Only a full sweep counts (DRE-10741).** The reading is
    `sweep_clock.last_full_sweep`, the one definition the sweep clock reads
    too: one page of the workflow's runs with no `event=` filter, on the
    default branch, newest first, and the newest FULL sweep in it — a
    `schedule` or `workflow_dispatch` run, of any conclusion, or a
    `repository_dispatch` run whose `arm` job is listed and not `skipped`. A
    run that has not finished is not one here — still queued, it has not run
    — so the watch reads with `concluded=True` and looks past it, and a
    dispatch stuck in the queue is raised, not taken for a sweep that ran;
    only the clock counts it, so as not to sweep on top of it. A single-card
    pass the relay
    dispatches lists `arm` as `skipped` and is not a sweep that ran: on
    2026-12-14 DeltaSolv's single-card passes kept its newest run under an
    hour old all day while GitHub started its schedule twice, and this alert
    never fired. A dispatched run's jobs are read only while no `schedule` or
    `workflow_dispatch` run is newer, at most ten per repo; with no full sweep
    found the last one is older than the oldest run read, SILENT when that
    run is past the threshold and UNKNOWN when it is not. Its age is from
    `created_at`. A sweep with no run yet is judged from when its file last
    changed on the default branch, as a nightly's first night is, so a newly
    onboarded repo is not raised before its first run is due.
  * **It is silent past `silent_after_minutes`** in `config/sweep-watch.json`,
    never a number in this file. The watcher runs hourly, so a silent sweep is
    raised one to two thresholds after its last run.
  * **An archived repo, or one with no sweep, produces no sweep reading.** A
    sweep whose file or run listing cannot be read is an UNKNOWN reading
    under the existing `cannot_read` key, and a throttle stays THROTTLED.
  * **Still read-only.** Nothing here re-fires a silent sweep: the watcher can
    never change what it watches. Starting sweeps is the sweep clock's job
    (`scripts/sweep_clock.py`, every 15 minutes, past `clock_after_minutes`),
    so while the clock works a repo never reaches this threshold, and the
    alert means even the clock is not keeping it swept. A person answers it
    with one re-run.

A SCHEDULED RUN THAT SKIPPED ITS MAIN WORK (DRE-15168)
------------------------------------------------------
A practice that runs only on a schedule can end green with its main work
skipped. A workflow says in its own file which job and step are its main work,
in one comment line, and on a second line that a skip is on purpose:

    `nightly-main-work: <job id> / <step name>`
    `nightly-main-work-skips: <reason>`

The mark is read off the file text the watcher already holds, for every
workflow with a `schedule` trigger, whether or not it is a nightly. The step
is then looked up in the newest FINISHED `schedule` run on the default branch:

  * **Only a green run is judged** — `merge_gate.GREEN_CONCLUSIONS`, so a run
    GitHub concludes `skipped` because every job was is read. Any other run,
    or none finished yet, counts as marked and neither raises nor clears.
  * **Each job of the marked id**: a `skipped` job skipped its step, although
    GitHub lists no steps for it; a job that ran and lists the step did it
    unless the step is `skipped`; a job that ran and does not list it is not
    read. One leg that did the step is DONE; else one not read, or no job of
    that id, is not read; else SKIPPED, or on purpose with the second line.
  * **Not read is UNKNOWN**, the existing `cannot_read`, and never fine. So is
    a mark that names no step or is written twice.
  * **Never an age.** The 26 hours stay with the nightlies: a schedule-only
    workflow may be weekly.
  * **A scheduled workflow without the mark is counted**, never raised, so
    nobody takes it for watched. An archived repo runs no schedule and is not
    read for this.

Each watch run prints one count line per owner to standard error — the
`Decide` step sends standard output to the summary page. A workflow whose file
could not be read is in none of its counts: whether it carries a mark is
unknown, and its own UNKNOWN reading says so.

THE CONSOLE ALERT (DRE-7456)
----------------------------
Each nightly condition is one console alert per owner, at WARN: a missing
nightly is `nightly_watch:<owner>:did_not_run` and a repo the watcher could not
read is `nightly_watch:<owner>:cannot_read` — `DID_NOT_RUN` and `CANNOT_READ`
below, the key's last part. A silent sweep is one alert per REPOSITORY,
`nightly_watch:<roster-slug>:sweep_silent` (DRE-9866), so a second repo going
silent under the same owner is raised in its own right and each clears when
its own repo's run appears. `notice_actions()` decides, from the hour's
readings and verdict, which keys the hour raises and which it resolves:

  * it raises the key of the verdict's title — the card it used to file —
    and nothing else of the owner's, so a missing nightly beside an
    unreadable repo raises `did_not_run` and names the unreadable repo in its
    body, as the card did;
  * it resolves a key only when the hour shows the condition GONE: everything
    was read and no nightly is missing resolves `did_not_run`, and nothing
    unreadable or throttled resolves `cannot_read`. A subject not read is
    not a condition gone — a missing nightly may be hiding in it — so an hour
    that could not see leaves the key as it stands;
  * beside those, and never displacing them, it raises each silent repo's
    `sweep_silent` key and resolves the key of each repo whose sweep ran
    inside the threshold. A repo with anything unknown or throttled that hour
    has its `sweep_silent` key resolved by nothing;
  * in the same way it raises `nightly_watch:<roster-slug>:main_work_skipped`
    for each repo with a green scheduled run that skipped its main work, and
    resolves it when no marked workflow of the repo is skipped, not read or
    red (DRE-15168).

The workflow raises on every hour the condition holds; the console answers
`repeat` to a key already open and delivers nothing, so the daily re-confirm
is a raise of the same key. When the door cannot take a raise, the client
files today's card — its title, lane `Planning`, label `repo:bureau-pipeline`
— and on any hour but the re-confirm one the workflow says nothing while that
card is open, so the card is commented on at most once a day, as it was.

KNOWN LIMIT, STATED SO IT IS NOT MISTAKEN FOR COVERAGE
------------------------------------------------------
A WARN alert stays on the console: it is never emailed. This alarm reaches
exactly as far as the console's panel, or the fallback card when the door is
down, and no further.

The decision here is pure: no network, no clock of its own, the
`promote_channel.py` shape. `collect()` takes the GitHub reader as an argument
so the whole gathering path is exercised in tests against a declared fleet.
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import functools
import json
import os
import re
import sys
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable

import yaml

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# One reader for the elapsed-time arithmetic and one for the roster, rather
# than a second copy of either: `hours_since` renders an unreadable timestamp
# as None (unknown), which is the whole of this module's honesty rule, and
# `fleet_roster` is the same `config/repo-map.json` the relay routes on and the
# groomer's lookup legs read.
from cron_clock import elapsed_days as elapsed, hours_since  # noqa: E402
from check_workflow_watchers import on_block  # noqa: E402
from gh_read_retry import (  # noqa: E402
    ATTEMPTS, GhReadError, backoff_seconds, read as gh_read,
)
from merge_gate import GREEN_CONCLUSIONS  # noqa: E402
from release_train import fleet_owners, fleet_roster as roster  # noqa: E402

#: Hours since the newest schedule run at which a nightly is late. A nightly
#: plus two hours' slack — see THE THRESHOLDS above.
STALE_AFTER_HOURS = 26.0

#: Hours a schedule run may sit queued or in progress before it is stuck.
STUCK_AFTER_HOURS = 3.0

#: Schedule runs read per workflow, newest first, to find the newest on the
#: default branch. One page: a schedule runs only on the default branch, so
#: the newest entry is almost always it (DRE-6124).
RUNS_PAGE = 20

#: The cron cadence in nightly-watch.yml. The wiring test pins the two
#: together. Hourly, on a schedule of its own: this must not depend on the
#: repos it watches running anything.
INTERVAL_HOURS = 1.0

#: How often a STANDING alarm says it again. Deliberately not the interval
#: above: running hourly is how a missing nightly is FOUND within the hour, and
#: re-confirming hourly is how the card becomes 24 comments a day that nobody
#: reads. Daily reads as deliberate rather than as a stuck process. Only the
#: re-confirmation waits — the alert itself is raised on whichever hour the
#: alarm first fires. Since DRE-7456 it governs two things: a throttle alone,
#: said only on this hour, and the fallback card a door outage left open,
#: commented on only on this hour.
RECONFIRM_AFTER_HOURS = 24.0

#: …and the hour it speaks on, in UTC. 07:00 UTC — a morning hour, chosen
#: beside the channel-staleness alarm's 07:41 run while that job lived (it was
#: retired by DRE-6053), so a standing alarm lands in the morning rather than
#: at an unrelated time of night.
RECONFIRM_HOUR_UTC = 7

#: Per-nightly readings.
OK = "ok"
LATE = "late"
STUCK = "stuck"
NEVER = "never"
UNKNOWN = "unknown"
#: A nightly with no schedule run yet whose file changed on the default branch
#: inside the grace. Neither an alarm nor a run: it has run nothing.
WAITING = "waiting"
#: GitHub refused a read because the installation's hourly request budget was
#: spent, or the watcher stopped asking after such a refusal (DRE-6461). Not a
#: permission failure, and never a pass.
THROTTLED = "throttled"

#: The heading throttled readings are listed under, never under `Ran:`.
THROTTLED_HEADING = ("Not read this hour (GitHub's hourly request budget for "
                     "this installation was spent):")

#: The verdict states. LATE/STUCK/NEVER all mean one thing to a reader — the
#: nightly did not run — so they share a title and an alert.
MISSING = "missing"

#: Which readings are worth waking somebody for.
ALARMING = (LATE, STUCK, NEVER)

#: The last part of each console alert's key, `nightly_watch:<owner>:<part>`
#: (DRE-7456) — the missing nightly's and the unreadable repo's.
DID_NOT_RUN = "did_not_run"
CANNOT_READ = "cannot_read"

#: Exact, stable titles — the alert's, and its fallback card's.
#: `linear_ops.find_open` matches on equality, so a title that moved with the
#: numbers would mint a fresh fallback card every hour and the alarm would
#: become the inbox we are escaping. The OWNER is part of the
#: title, and that is not decoration: the watcher runs once per App
#: installation, three matrix jobs at the same minute, and one shared title
#: would have two of them racing to create the same card.
MISSING_TITLE = "Nightly full CI run on main did not run"
UNKNOWN_TITLE = "Nightly watcher cannot read a repo's CI"

# --- a repo whose sweep stops (DRE-9866) -------------------------------------

#: The reusable sweep every repo's sweep calls, without its `@<ref>`. A
#: scheduled workflow with a job that `uses:` this, at any ref, is that repo's
#: sweep. Compared without regard to case, as GitHub names repositories.
SWEEP_CALLEE = "dreadnought-foundry/bureau-pipeline/.github/workflows/reconcile.yml"

#: Hours to minutes, for the sweep's ages — a unit, not the threshold.
MINUTES_PER_HOUR = 60.0

#: The setting a silent sweep is judged against: `silent_after_minutes`.
SWEEP_WATCH = (Path(__file__).resolve().parent.parent
               / "config" / "sweep-watch.json")

#: Per-sweep readings. Kept apart from the nightly's states, so a silent sweep
#: never reads as a missing nightly, nor a sweep that ran as a nightly that did.
SILENT = "silent"
SWEPT = "swept"
#: A sweep with no run yet whose file changed inside the threshold.
SWEEP_WAITING = "sweep_waiting"

#: The last part of the per-repository key, `nightly_watch:<slug>:sweep_silent`,
#: and the head of its token in the decision's `raise` and `resolve` outputs,
#: `sweep_silent:<slug>`.
SWEEP_SILENT = "sweep_silent"

#: The silent sweep's alert title, and its fallback card's, with the repo
#: appended — constant per repo, so `find_open` matches it hour after hour.
SWEEP_SILENT_TITLE = "A repo's sweep has stopped running"

# --- a scheduled run that skipped its main work (DRE-15168) ------------------

#: The mark's tag in a workflow file, and the count line's in the run log.
MAIN_WORK_TAG = "nightly-main-work:"

#: The mark's two comment lines, each on a line of its own.
_MARK = re.compile(rf"^[ \t]*#[ \t]*{re.escape(MAIN_WORK_TAG)}(.*)$", re.M)
_MARK_SKIPS = re.compile(
    rf"^[ \t]*#[ \t]*{re.escape(MAIN_WORK_TAG[:-1])}-skips:(.*)$", re.M)

#: Per-workflow readings of the main work. Not read is UNKNOWN or THROTTLED,
#: like every other reading.
MAIN_DONE = "main_work_done"
MAIN_SKIPPED = "main_work_skipped"
MAIN_ON_PURPOSE = "main_work_on_purpose"
#: The newest finished run did not end green: another rail's business.
MAIN_RED = "main_work_red"
#: No finished scheduled run on the default branch yet.
MAIN_NO_RUN = "main_work_no_run"

#: The last part of the per-repository key,
#: `nightly_watch:<slug>:main_work_skipped`, and the head of its token in the
#: decision's outputs, `main_work_skipped:<slug>`.
MAIN_WORK_SKIPPED = "main_work_skipped"

#: That alert's title, and its fallback card's, with the repo appended.
MAIN_WORK_SKIPPED_TITLE = "A scheduled run skipped its main work"

#: Jobs per page of a run's jobs listing: GitHub's own maximum.
JOBS_PAGE = 100

#: Printed inside every alarm so a later reader can tell a considered threshold
#: from a guess without coming to find this file.
DERIVATION = (
    f"Thresholds: a watched workflow alarms when its newest schedule run on "
    f"the default branch is more than {STALE_AFTER_HOURS:.0f}h old (a nightly "
    f"plus two hours' slack — GitHub does not promise a scheduled run at the "
    f"minute), when its newest run has been queued or in progress for "
    f"{STUCK_AFTER_HOURS:.0f}h, or when it has never run at all. A new "
    f"schedule gets a night's grace: a workflow with no schedule run yet "
    f"counts as never run only once its file last changed on the default "
    f"branch more than {STALE_AFTER_HOURS:.0f}h ago, and until then it is "
    f"waiting for its first run — not an alarm, and not reported as ran. A "
    f"run that completed RED does not alarm here: Red-Main Repair already "
    f"fires on any failed run whose head branch is the default branch, "
    f"schedule runs included. Watched = every workflow whose file on the "
    f"default branch triggers on BOTH `pull_request` and `schedule`, read from "
    f"the file itself — no list of repos or workflows is kept anywhere; a "
    f"workflow whose file GitHub reports is not on the default branch is not "
    f"a nightly on main and is not read. A read GitHub refuses because this "
    f"installation's hourly request budget is spent stops the run's reading "
    f"and leaves every subject not yet read as not read this hour — never as "
    f"ran and never as unknown — and a throttle alone alarms only on the "
    f"daily re-confirm hour, while a missing nightly or any other unreadable "
    f"subject alarms on any hour."
)


class Unreadable(RuntimeError):
    """GitHub did not answer a read. Never a value, never a zero.

    `not_found` is True only for GitHub's 404 — the one refusal that is an
    answer ("there is no such thing here"). Every other refusal, a throttle
    included, leaves it False.

    `throttled` is True only when GitHub refused for the installation's hourly
    request budget (`GhReadError.rate_limited`, DRE-6461): a refusal with a
    known end, not one a person must fix.
    """

    def __init__(self, message: str = "", *, not_found: bool = False,
                 throttled: bool = False):
        super().__init__(message)
        self.not_found = not_found
        self.throttled = throttled


@dataclass(frozen=True)
class Reading:
    """One watched nightly, or one repo we could not get that far into."""

    subject: str   # "owner/repo · Workflow name", or the repo when unknown
    state: str
    detail: str    # one sentence, in words a non-technical reader can act on
    # The roster slug and repository the reading came from, set by `collect`
    # (DRE-9866) — the per-repository sweep key is read off them.
    slug: str = ""
    repo: str = ""
    # True for a marked workflow's main-work reading, False for any other
    # reading of a file that was read, None when the file was not: whether it
    # carries a mark is then unknown (DRE-15168).
    marked: bool | None = None


@dataclass(frozen=True)
class Verdict:
    """What the fleet's nightlies are doing, and whether to wake somebody."""

    state: str
    alarm: bool
    title: str
    headline: str
    detail: str


# --------------------------------------------------------------------------- #
# the derivation — who is watched                                              #
# --------------------------------------------------------------------------- #


def is_nightly(text: str) -> bool | None:
    """Does this workflow file declare PR CI with a nightly behind it?

    True/False is the answer; **None is "I could not read it"** and stays
    unknown all the way to the alert. A file that will not parse might be the
    nightly that stopped, and a watcher that quietly skipped it would report
    the repo as fine.
    """
    try:
        doc = yaml.safe_load(text)
    except yaml.YAMLError:
        return None
    if not isinstance(doc, dict):
        return None
    on = on_block(doc)
    return "pull_request" in on and "schedule" in on


def is_sweep(text: str) -> bool | None:
    """Is this workflow file a repo's sweep (DRE-9866)?

    A `schedule` trigger and a job whose `uses:` names `SWEEP_CALLEE` at any
    ref. **None is "I could not read it"**, as for `is_nightly`.
    """
    try:
        doc = yaml.safe_load(text)
    except yaml.YAMLError:
        return None
    if not isinstance(doc, dict):
        return None
    if "schedule" not in on_block(doc):
        return False
    jobs = doc.get("jobs")
    if not isinstance(jobs, dict):
        return False
    return any(isinstance(job, dict) and _calls_the_sweep(job.get("uses"))
               for job in jobs.values())


def _calls_the_sweep(uses) -> bool:
    if not isinstance(uses, str):
        return False
    target, at, ref = uses.strip().partition("@")
    return bool(at and ref.strip()) and target.lower() == SWEEP_CALLEE.lower()


@dataclass(frozen=True)
class MainWork:
    """A workflow file's `nightly-main-work:` mark (DRE-15168)."""

    job: str = ""
    step: str = ""
    skips: str = ""     # why a skip is on purpose; empty when none is given
    problem: str = ""   # why the mark cannot be followed; empty when it can


def main_work_mark(text: str) -> MainWork | None:
    """The file's mark, or None when it carries none. Pure.

    A mark that names no job or no step, or that is written twice, comes back
    with its `problem`: it is a workflow that asked to be watched, so it is
    never read as unmarked. A skips line with no reason excuses nothing."""
    marks = _MARK.findall(text)
    if not marks:
        return None
    if len(marks) > 1:
        return MainWork(problem=f"the file carries {len(marks)} "
                                f"`{MAIN_WORK_TAG}` lines and one is read")
    job, _, step = (part.strip() for part in marks[0].partition("/"))
    if not job or not step:
        return MainWork(problem=f"its `{MAIN_WORK_TAG}` line does not read "
                                f"`<job id> / <step name>`")
    skips = next((why.strip() for why in _MARK_SKIPS.findall(text)
                  if why.strip()), "")
    return MainWork(job, step, skips)


def is_scheduled(text: str) -> bool:
    """Does this workflow file, already known to parse, have a `schedule`?"""
    return "schedule" in on_block(yaml.safe_load(text))


def _listed_as(job_id: str, job) -> tuple:
    """`(pattern, literal characters)` of the names GitHub lists a job under.

    Its `name:` with every expression filled in or, for a matrix job skipped
    whole, left as written; its id when it has no `name:`. A matrix job whose
    name holds no expression gets its values appended, `test (3.12)`, and a
    reusable call lists its inner jobs as `call / inner`."""
    job = job if isinstance(job, dict) else {}
    parts = re.split(r"\$\{\{.*?\}\}", str(job.get("name") or job_id).strip(),
                     flags=re.S)
    pattern = ".*".join(re.escape(part) for part in parts)
    if len(parts) == 1 and (job.get("strategy") or {}).get("matrix"):
        pattern += r"(?: \(.*\))?"
    if job.get("uses"):
        pattern += r"(?: / .*)?"
    return re.compile(pattern, re.S), sum(len(part) for part in parts)


def jobs_of(job_id: str, file_jobs: dict, listed: list) -> list:
    """The run's jobs that belong to `job_id`. Pure.

    A name made mostly of an expression can match another job's listing too,
    so a listed job belongs to the job whose name spells out most of it."""
    names = {key: _listed_as(str(key), job) for key, job in file_jobs.items()}
    mine = []
    for job in listed:
        name = str(job.get("name") or "").strip()
        fits = {key: literal for key, (pattern, literal) in names.items()
                if pattern.fullmatch(name)}
        if job_id in fits and fits[job_id] == max(fits.values()):
            mine.append(job)
    return mine


def judge_main_work(mark: MainWork, legs: list) -> str:
    """What the marked job's legs in one green run say. Pure."""
    seen = {_leg(mark.step, leg) for leg in legs}
    if MAIN_DONE in seen:
        return MAIN_DONE
    if not seen or UNKNOWN in seen:
        return UNKNOWN
    return MAIN_ON_PURPOSE if mark.skips else MAIN_SKIPPED


def _leg(step: str, leg: dict) -> str:
    if leg.get("conclusion") == "skipped":
        return MAIN_SKIPPED
    endings = {s.get("conclusion") for s in leg.get("steps") or []
               if isinstance(s, dict) and str(s.get("name") or "").strip() == step}
    if endings - {"skipped", None}:
        return MAIN_DONE
    return MAIN_SKIPPED if endings == {"skipped"} else UNKNOWN


def silent_after_minutes(path: Path | str | None = None) -> float:
    """`silent_after_minutes` from `config/sweep-watch.json` (DRE-9866).

    A missing, non-numeric or non-positive setting is refused with
    `ValueError`, never replaced by a guess: the run goes red and the medic
    reads it, rather than judging every sweep against a number nobody chose.
    """
    return sweep_setting("silent_after_minutes", path)


def sweep_setting(name: str, path: Path | str | None = None) -> float:
    """One age, in minutes, from `config/sweep-watch.json` — this watch's
    `silent_after_minutes`, or the sweep clock's `clock_after_minutes`
    (DRE-10741). Refused with `ValueError` unless it is a positive number."""
    where = Path(path) if path is not None else SWEEP_WATCH
    try:
        doc = json.loads(where.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as broken:
        raise ValueError(f"{where.name} is unreadable: {broken}") from broken
    value = doc.get(name) if isinstance(doc, dict) else None
    if isinstance(value, bool) or not isinstance(value, (int, float)) \
            or value <= 0:
        raise ValueError(f"{where.name} names no positive `{name}`: {value!r}")
    return float(value)


# --------------------------------------------------------------------------- #
# the reading — what one nightly's newest schedule run means                   #
# --------------------------------------------------------------------------- #


def read_run(status: str | None, conclusion: str | None,
             age_hours: float | None) -> str:
    """The state of one watched nightly. Pure — no clock, no network.

    `conclusion` is taken and deliberately not read: whether the nightly PASSED
    is Red-Main Repair's question, and answering it here would file a second
    card for a failure that already has a rail. What this decides is whether it
    RAN.
    """
    if not status:
        return NEVER
    if age_hours is None:
        # A run GitHub will not date is a run we cannot judge.
        return UNKNOWN
    if status != "completed":
        return STUCK if age_hours >= STUCK_AFTER_HOURS else OK
    return LATE if age_hours > STALE_AFTER_HOURS else OK


def _sentence(subject: str, state: str, age_hours: float | None,
              status: str | None, conclusion: str | None) -> str:
    if state == NEVER:
        return (f"{subject}: no scheduled run has EVER happened on the default "
                f"branch. The workflow declares a nightly and GitHub has never "
                f"started one — a cron that does not parse, a schedule GitHub "
                f"disabled after 60 days of repo inactivity, or a workflow that "
                f"errors before any job starts all look exactly like this.")
    when = elapsed(age_hours) if age_hours is not None else "an unknown time"
    if state == WAITING:
        # `age_hours` here is the FILE's age, not a run's: there is no run.
        return (f"{subject}: no scheduled run yet, and the workflow file last "
                f"changed on the default branch {when} ago — a new nightly "
                f"waiting for its first run, not one that stopped. It has run "
                f"nothing, and it alarms if no run has happened "
                f"{STALE_AFTER_HOURS:.0f}h after that change.")
    if state == LATE:
        return (f"{subject}: the newest scheduled run is {when} old. Every "
                f"suite a pull request skipped in that time has not been run "
                f"by anything.")
    if state == STUCK:
        return (f"{subject}: the newest scheduled run has been {status} for "
                f"{when}. It started and is not finishing, so the suites it "
                f"was going to run have not run.")
    return (f"{subject}: nightly ok — the newest scheduled run is {when} old "
            f"({status}"
            + (f", {conclusion}" if conclusion else "")
            + ").")


# --------------------------------------------------------------------------- #
# the gathering — GitHub's records, through an injected reader                 #
# --------------------------------------------------------------------------- #


def _decode(blob: dict) -> str | None:
    """A contents-API answer as text, or None when it is not one.

    GitHub answers a file over ~1 MB with `encoding: none` and an empty body.
    That is a file we did not read, not an empty workflow.
    """
    if not isinstance(blob, dict):
        return None
    if (blob.get("encoding") or "") != "base64":
        return None
    try:
        return base64.b64decode(blob.get("content") or "").decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        return None


def collect(api: Callable[[str], object], *, roster: dict,
            now: str | None = None,
            silent_after: float | None = None,
            unmarked: list | None = None) -> list:
    """Every watched nightly's and sweep's reading, for the repos in `roster`.

    `api(path)` returns GitHub's parsed JSON answer and raises `Unreadable`
    when it will not answer — which is the ONE thing this function is careful
    about. Every refusal becomes an UNKNOWN reading at the narrowest subject it
    can name (the repo, or the one workflow), and nothing is ever skipped
    quietly.

    A throttle is the exception that stops the reading (DRE-6461): after the
    first throttled refusal `api` is not called again, and every subject not
    yet read — each remaining listed workflow of this repo, each repo after it
    — is THROTTLED by name. An empty hourly bucket refuses every read, and
    paying the read seam's backoff on each one times the job out.

    Every reading carries the roster slug and repository it came from
    (DRE-9866): the per-repository sweep key is read off them, and a repo's
    UNKNOWN or THROTTLED reading is what keeps its sweep key from resolving.
    `silent_after` is the sweep threshold in minutes, read from
    `config/sweep-watch.json` when not given. `unmarked`, when given, is
    filled with the subject of each scheduled workflow that carries no
    main-work mark (DRE-15168): counted, and never a reading.
    """
    unmarked = unmarked if unmarked is not None else []
    if silent_after is None:
        silent_after = silent_after_minutes()
    readings: list = []
    throttled = False
    for slug, repo in sorted(roster.items(), key=lambda item: item[1]):
        found, throttled = _read_repo(api, repo, now, throttled, silent_after,
                                      unmarked)
        readings.extend(replace(r, slug=slug, repo=repo) for r in found)
    return readings


def _read_repo(api, repo: str, now: str | None, throttled: bool,
               silent_after: float, unmarked: list) -> tuple:
    """One roster repo's readings, and whether the reading is now throttled."""
    if throttled:
        return [Reading(repo, THROTTLED, _not_asked(repo))], True
    try:
        answer = api(f"repos/{repo}") or {}
    except Unreadable as refusal:
        return ([_refused(repo, refusal, _unreadable_repo(repo, refusal))],
                refusal.throttled)
    branch = str(answer.get("default_branch") or "")
    if not branch:
        return [Reading(repo, UNKNOWN, _unreadable_repo(
            repo, "GitHub named no default branch"))], False
    # An archived repo runs no sweep and is owed none (DRE-9866), nor any
    # other scheduled run whose main work could be looked for. Only
    # GitHub's own `true` says so; its nightly is read as it always was.
    archived = answer.get("archived") is True
    try:
        listing = api(f"repos/{repo}/actions/workflows?per_page=100") or {}
    except Unreadable as refusal:
        return ([_refused(repo, refusal, _unreadable_repo(repo, refusal))],
                refusal.throttled)
    workflows = listing.get("workflows") or []
    # GitHub pages this list. A repo with more workflows than one page
    # would have its nightly fall off the end, and the watcher would report
    # on the ones it happened to see — watching less, without saying so.
    # It says so: a partial read is a read we did not finish.
    total = listing.get("total_count")
    if isinstance(total, int) and total > len(workflows):
        return [Reading(repo, UNKNOWN, _unreadable_repo(
            repo, f"it has {total} workflows and only {len(workflows)} came "
                  f"back in one page, so the list was read in part"))], False
    readings: list = []
    for workflow in workflows:
        if throttled:
            subject = _subject(repo, workflow)
            if subject:
                readings.append(Reading(subject, THROTTLED, _not_asked(subject)))
            continue
        found = _read_workflow(api, repo, branch, workflow, now,
                               archived=archived, silent_after=silent_after,
                               unmarked=unmarked)
        readings.extend(found)
        throttled = any(r.state == THROTTLED for r in found)
    return readings, throttled


def _refused(subject: str, refusal: Unreadable, unknown: str) -> Reading:
    """A refused read: THROTTLED when GitHub's hourly budget was spent,
    otherwise UNKNOWN in the sentence the caller wrote for that read."""
    if refusal.throttled:
        return Reading(subject, THROTTLED, _throttled(subject, refusal))
    return Reading(subject, UNKNOWN, unknown)


def _throttled(subject: str, why) -> str:
    return (f"{subject}: not read this hour — GitHub's hourly request budget "
            f"for this installation was spent, so whether it has a nightly, "
            f"and whether that nightly ran, are unanswered until the window "
            f"resets. Not reported as ok, and read again next hour. GitHub "
            f"said: {why}")


def _not_asked(subject: str) -> str:
    return (f"{subject}: not read this hour — GitHub's hourly request budget "
            f"for this installation was spent on an earlier read in this run, "
            f"so the watcher stopped asking rather than wait out a refusal "
            f"per read. Not reported as ok, and read again next hour.")


def _unreadable_repo(repo: str, why) -> str:
    return (f"{repo}: UNKNOWN — the watcher could not read the repository, so "
            f"whether it has a nightly, and whether that nightly ran, are both "
            f"unanswered. This is not a healthy repo and is not being reported "
            f"as one; most often it means the bureau App is not installed there "
            f"with Actions read. GitHub said: {why}")


def _subject(repo: str, workflow: dict) -> str:
    """"owner/repo · Workflow name", or "" for a listed workflow that is not a
    file in the tree. A run can name one (a deleted workflow still has runs),
    and there is nothing to read the triggers from."""
    path = str(workflow.get("path") or "")
    if not path.startswith(".github/workflows/"):
        return ""
    return f"{repo} · {workflow.get('name') or path}"


def _read_workflow(api, repo: str, branch: str, workflow: dict,
                   now: str | None, *, archived: bool,
                   silent_after: float | None, unmarked: list) -> list:
    """The readings one workflow file produces — its nightly's, its sweep's
    (DRE-9866) and its main work's (DRE-15168), each only when the file calls
    for it — from one read of the file."""
    subject = _subject(repo, workflow)
    if not subject:
        return []
    path = str(workflow.get("path") or "")
    try:
        blob = api(f"repos/{repo}/contents/{path}?ref={branch}")
    except Unreadable as refusal:
        if refusal.not_found:
            # The Actions API lists a workflow that has EVER run, on any
            # branch: a probe that ran once on a branch since deleted stays
            # `active` forever. GitHub's 404 for the file at the default
            # branch says it is not there, so it is not a nightly on main.
            # The repository itself answered a moment ago, so this 404 is
            # about the file, not about a token that cannot see the repo.
            return []
        return [_refused(subject, refusal,
                         _unreadable_file(subject, path, refusal))]
    text = _decode(blob)
    nightly = is_nightly(text) if text is not None else None
    if nightly is None:
        return [Reading(subject, UNKNOWN, _unreadable_file(
            subject, path, "its contents did not come back as readable YAML"))]
    found: list = []
    if nightly:
        found.append(_read_nightly(api, repo, branch, path, subject, now))
    if not archived and is_sweep(text):
        if found and found[-1].state == THROTTLED:
            found.append(Reading(subject, THROTTLED, _not_asked(subject)))
        else:
            found.append(_read_sweep(api, repo, branch, workflow, path,
                                     subject, now, silent_after))
    found = [replace(r, marked=False) for r in found]
    if archived or not is_scheduled(text):
        return found
    mark = main_work_mark(text)
    if mark is None:
        unmarked.append(subject)
    elif found and found[-1].state == THROTTLED:
        found.append(Reading(subject, THROTTLED, _not_asked(subject), marked=True))
    else:
        found.append(replace(_read_main_work(api, repo, branch, path, subject,
                                             text, mark), marked=True))
    return found


def _read_nightly(api, repo: str, branch: str, path: str, subject: str,
                  now: str | None) -> Reading:
    """A nightly's one reading, from its newest schedule run."""
    filename = path.rsplit("/", 1)[-1]
    try:
        # No `branch=`: GitHub's branch filter on this list answered Portico's
        # working nightly with no runs on one token and a day-stale run on
        # another, in the same minute the unfiltered list held all of them
        # (DRE-6124). The branch is filtered below, on `head_branch`.
        runs = api(
            f"repos/{repo}/actions/workflows/{filename}/runs"
            f"?event=schedule&per_page={RUNS_PAGE}"
        )
    except Unreadable as refusal:
        return _refused(subject, refusal, _unanswered_runs(subject, refusal))
    listed = runs.get("workflow_runs") if isinstance(runs, dict) else None
    if not isinstance(listed, list):
        # Only a real, empty list is "no schedule run yet". An answer with no
        # list in it is an answer we could not read, and reading it as an
        # empty history is how a nightly that ran gets called "never ran"
        # (DRE-4867).
        return Reading(subject, UNKNOWN, _unanswered_runs(
            subject, "the answer carried no list of runs"))
    # Newest first. A schedule only ever runs on the default branch, so
    # filtering here loses nothing; none of the page on it is "no schedule run
    # yet", the first-night path below.
    record = next((run for run in listed if isinstance(run, dict)
                   and run.get("head_branch") == branch), {})
    status = record.get("status")
    conclusion = record.get("conclusion")
    age = hours_since(record.get("created_at"), now=now)
    state = read_run(status, conclusion, age)
    if state == NEVER:
        return _first_night(api, repo, branch, path, subject, now)
    return Reading(subject, state,
                   _sentence(subject, state, age, status, conclusion))


def _first_night(api, repo: str, branch: str, path: str, subject: str,
                 now: str | None) -> Reading:
    """A nightly with no schedule run yet: new, or never started?

    `read_run` cannot tell — it sees no run either way. When the file last
    changed on the default branch can: inside `STALE_AFTER_HOURS` the cron may
    simply not have come round yet. A change GitHub will not date leaves the
    question unanswered, which is UNKNOWN, never ok.
    """
    try:
        commits = api(f"repos/{repo}/commits?path={path}&sha={branch}&per_page=1")
    except Unreadable as refusal:
        return _refused(subject, refusal, _undated_file(subject, path, refusal))
    newest = (commits[0] if isinstance(commits, list) and commits
              and isinstance(commits[0], dict) else None)
    committer = ((newest or {}).get("commit") or {}).get("committer") or {}
    changed = hours_since(committer.get("date"), now=now) if newest else None
    if changed is None:
        return Reading(subject, UNKNOWN, _undated_file(
            subject, path, "no dated commit for the file came back"))
    if changed > STALE_AFTER_HOURS:
        return Reading(subject, NEVER, _sentence(subject, NEVER, None, None, None))
    return Reading(subject, WAITING, _sentence(subject, WAITING, changed, None, None))


def _unanswered_runs(subject: str, why) -> str:
    return (f"{subject}: UNKNOWN — this workflow declares a nightly, and "
            f"GitHub would not say whether it has run. That is not the same as "
            f"a nightly that ran. GitHub said: {why}")


def _undated_file(subject: str, path: str, why) -> str:
    return (f"{subject}: UNKNOWN — this workflow declares a nightly and has no "
            f"scheduled run yet, and GitHub would not say when `{path}` last "
            f"changed on the default branch, so whether it is a new nightly "
            f"waiting for its first run or one that never started is "
            f"unanswered. Never reported as ok. GitHub said: {why}")


def _unreadable_file(subject: str, path: str, why) -> str:
    return (f"{subject}: UNKNOWN — `{path}` could not be fetched, so whether it "
            f"is a nightly, and whether that nightly ran, are both unanswered. "
            f"Never reported as ok. GitHub said: {why}")


# --------------------------------------------------------------------------- #
# the main work — a green scheduled run that skipped it (DRE-15168)            #
# --------------------------------------------------------------------------- #


def _read_main_work(api, repo: str, branch: str, path: str, subject: str,
                    text: str, mark: MainWork) -> Reading:
    """A marked workflow's one main-work reading — see A SCHEDULED RUN THAT
    SKIPPED ITS MAIN WORK above."""
    filename = path.rsplit("/", 1)[-1]
    try:
        # No `branch=`, for the reason `_read_nightly` gives (DRE-6124).
        runs = api(f"repos/{repo}/actions/workflows/{filename}/runs"
                   f"?event=schedule&per_page={RUNS_PAGE}")
        listed = runs.get("workflow_runs") if isinstance(runs, dict) else None
        if not isinstance(listed, list):
            raise Unreadable("the answer carried no list of runs")
        record = next((run for run in listed if isinstance(run, dict)
                       and run.get("head_branch") == branch
                       and run.get("status") == "completed"), None)
        if record is None:
            return Reading(subject, MAIN_NO_RUN, (
                f"{subject}: no finished scheduled run on the default branch "
                f"among the newest {RUNS_PAGE}, so its main work is not judged."))
        where = (f"run {record.get('id')} "
                 f"(https://github.com/{repo}/actions/runs/{record.get('id')})")
        if record.get("conclusion") not in GREEN_CONCLUSIONS:
            return Reading(subject, MAIN_RED, (
                f"{subject}: the newest finished scheduled run, {where}, ended "
                f"`{record.get('conclusion')}`, so its main work is not judged "
                f"here — a run that did not end green is not this alert's."))
        if mark.problem:
            return Reading(subject, UNKNOWN, _unread_main_work(subject, mark.problem))
        file_jobs = yaml.safe_load(text).get("jobs")
        if not isinstance(file_jobs, dict) or mark.job not in file_jobs:
            return Reading(subject, UNKNOWN, _unread_main_work(
                subject, f"its mark names the job `{mark.job}`, which its file "
                         f"does not have"))
        legs = jobs_of(mark.job, file_jobs, _run_jobs(api, repo, record.get("id")))
    except Unreadable as refusal:
        return _refused(subject, refusal, _unread_main_work(
            subject, f"GitHub said: {refusal}"))
    state = judge_main_work(mark, legs)
    step = f"`{mark.step}` (job `{mark.job}`)"
    if state == UNKNOWN:
        return Reading(subject, state, _unread_main_work(subject, (
            f"{where} lists no job for `{mark.job}`" if not legs else
            f"{where} ran the job `{mark.job}` and lists no finished step "
            f"`{mark.step}` in it")))
    said = {
        MAIN_DONE: f"{subject}: {step} did its work in {where}.",
        MAIN_SKIPPED: f"{subject}: {step} was skipped in {where}, which ended green.",
        MAIN_ON_PURPOSE: (f"{subject}: {step} was skipped in {where}, on "
                          f"purpose, as its file says: {mark.skips}"),
    }
    return Reading(subject, state, said[state])


def _run_jobs(api, repo: str, run_id) -> list:
    """Every job of one run, to the end of the list. Raises `Unreadable` when
    a page is refused, or the list ends short of GitHub's own total."""
    jobs: list = []
    page = 1
    while True:
        answer = api(f"repos/{repo}/actions/runs/{run_id}/jobs?per_page={JOBS_PAGE}"
                     + (f"&page={page}" if page > 1 else ""))
        listed = answer.get("jobs") if isinstance(answer, dict) else None
        total = answer.get("total_count") if isinstance(answer, dict) else None
        if not isinstance(listed, list) or not isinstance(total, int):
            raise Unreadable(f"the jobs of run {run_id} came back with no list "
                             f"and total in them")
        jobs.extend(job for job in listed if isinstance(job, dict))
        if len(jobs) >= total:
            return jobs
        if not listed:
            raise Unreadable(f"run {run_id} has {total} jobs and only "
                             f"{len(jobs)} came back")
        page += 1


def _unread_main_work(subject: str, why: str) -> str:
    return (f"{subject}: UNKNOWN — its file marks a job and step as its main "
            f"work, and whether the newest finished scheduled run did it could "
            f"not be read. Never reported as done. {why}")


def main_work_notice(readings: list, slug: str) -> tuple:
    """`(title, body)` of the alert for `slug`'s skipped main work. Pure. The
    title is constant per repository, as `sweep_notice`'s is."""
    mine = [r for r in readings if r.slug == slug and r.state == MAIN_SKIPPED]
    repo = mine[0].repo if mine else slug
    body = "\n\n".join((
        f"A scheduled run in {repo} ended green without doing its main work. "
        f"Nothing failed, so nothing else says so.",
        "Skipped:\n" + "\n".join(f"  - {r.detail}" for r in mine),
        "The run's page shows why the step was skipped: a condition in the "
        "workflow was not met. The alert clears on the first hourly watch that "
        "finds a later scheduled run that did the work. When the skip is on "
        "purpose, the workflow's file says so with a comment line "
        f"`{MAIN_WORK_TAG[:-1]}-skips: <reason>`.",
        f"What is read: the job and step the workflow's own file names on its "
        f"`{MAIN_WORK_TAG}` line, in its newest finished scheduled run on the "
        f"default branch, when that run ended green.",
    ))
    return title_for(MAIN_WORK_SKIPPED_TITLE, repo), body


def main_work_counts(readings: list, unmarked: list, owner: str) -> str:
    """The run log's one line per owner. Each number counts workflows; a red
    run, or none finished, is in `marked` alone. Pure."""
    states = [r.state for r in readings if r.marked]
    unread = sum(state in (UNKNOWN, THROTTLED) for state in states)
    return (f"{MAIN_WORK_TAG} owner={owner} marked={len(states)} "
            f"done={states.count(MAIN_DONE)} "
            f"skipped={states.count(MAIN_SKIPPED)} "
            f"on-purpose={states.count(MAIN_ON_PURPOSE)} "
            f"unread={unread} unmarked={len(unmarked)}")


# --------------------------------------------------------------------------- #
# the sweep — a repo whose sweep stops running (DRE-9866)                      #
# --------------------------------------------------------------------------- #


def _read_sweep(api, repo: str, branch: str, workflow: dict, path: str,
                subject: str, now: str | None,
                silent_after: float | None) -> Reading:
    """A sweep's one reading: SWEPT, SILENT, SWEEP_WAITING, or a read that
    did not come back (UNKNOWN, THROTTLED).

    The newest FULL sweep on the default branch (DRE-10741), read by
    `sweep_clock.last_full_sweep` — the one definition, which the sweep clock
    reads too: a `schedule` or `workflow_dispatch` run, or a
    `repository_dispatch` run whose `arm` job ran. A single-card pass, `arm`
    skipped, is not a sweep that ran, and neither is a run that has not
    finished — read with `concluded=True`, so a dispatch still queued never
    resolves the alert, however young. With no run on
    the default branch at all, the file's last change stands in, as a
    nightly's first night does.
    """
    # Imported here, not at the top: `sweep_clock` imports this module for
    # its read seam, and a cycle at import time would hand one of the two a
    # half-built module.
    import sweep_clock

    limit = silent_after if silent_after is not None else silent_after_minutes()
    filename = path.rsplit("/", 1)[-1]
    state_note = str(workflow.get("state") or "")
    try:
        found = sweep_clock.last_full_sweep(api, repo, branch, filename,
                                            concluded=True)
    except Unreadable as refusal:
        return _refused(subject, refusal, _unanswered_sweep(subject, refusal))
    judged = sweep_clock.judge(found, limit, now)
    if judged.state == sweep_clock.NEVER:
        return _sweep_first_run(api, repo, branch, path, subject, now, limit,
                                state_note)
    if judged.state == sweep_clock.UNDATED:
        return Reading(subject, UNKNOWN, _unanswered_sweep(
            subject, "the run that decides it carried no readable creation "
                     "time"))
    age = judged.minutes / MINUTES_PER_HOUR
    if judged.state == sweep_clock.UNSURE:
        return Reading(subject, UNKNOWN, _unanswered_sweep(
            subject, f"none of the runs read is a full sweep — "
                     f"{found.jobs_reads} jobs read, at most "
                     f"{sweep_clock.JOBS_READS_PER_REPO} — and the oldest of "
                     f"them is {_sweep_age(age)} old, inside "
                     f"{_minutes(limit)} minutes"))
    state = SILENT if judged.state == sweep_clock.OVERDUE else SWEPT
    if found.run is None:
        # Only single-card passes on the page, the oldest older than the
        # threshold: the last full sweep is older still.
        event = str((found.oldest_read or {}).get("event") or "an unnamed event")
        return Reading(subject, state, _sweep_sentence(
            subject, state, age, event, limit, state_note, bound=True))
    event = str(found.run.get("event") or "an unnamed event")
    return Reading(subject, state,
                   _sweep_sentence(subject, state, age, event, limit, state_note))


def _sweep_first_run(api, repo: str, branch: str, path: str, subject: str,
                     now: str | None, limit: float, state_note: str) -> Reading:
    """A sweep with no run yet on the default branch: new, or never started?"""
    try:
        commits = api(f"repos/{repo}/commits?path={path}&sha={branch}&per_page=1")
    except Unreadable as refusal:
        return _refused(subject, refusal, _unanswered_sweep(subject, refusal))
    newest = (commits[0] if isinstance(commits, list) and commits
              and isinstance(commits[0], dict) else None)
    committer = ((newest or {}).get("commit") or {}).get("committer") or {}
    changed = hours_since(committer.get("date"), now=now) if newest else None
    if changed is None:
        return Reading(subject, UNKNOWN, _unanswered_sweep(
            subject, f"it has no run yet and no dated commit for `{path}` "
                     f"came back"))
    state = SILENT if changed * MINUTES_PER_HOUR > limit else SWEEP_WAITING
    return Reading(subject, state, _sweep_sentence(
        subject, state, changed, None, limit, state_note))


def _minutes(value: float) -> str:
    """`silent_after_minutes` as written: a whole number without `.0`."""
    return f"{value:g}"


def _sweep_age(hours: float) -> str:
    """'104 minutes' under two hours, then the one formatter's hours/days."""
    minutes = round(hours * MINUTES_PER_HOUR)
    if minutes < 120:
        return f"{minutes} minute" + ("" if minutes == 1 else "s")
    return elapsed(hours)


def _sweep_sentence(subject: str, state: str, age_hours: float,
                    event: str | None, limit: float, state_note: str,
                    bound: bool = False) -> str:
    threshold = f"{_minutes(limit)} minutes"
    when = _sweep_age(age_hours)
    disabled = (f" GitHub reports the workflow's state as `{state_note}`."
                if state_note and state_note != "active" else "")
    if event is None and state == SILENT:
        return (f"{subject}: the sweep has never run on the default branch, "
                f"and its file last changed there {when} ago — longer than "
                f"the {threshold} a sweep may go without running.{disabled}")
    if event is None:
        return (f"{subject}: no sweep run yet, and the file last changed on "
                f"the default branch {when} ago — a new sweep waiting for its "
                f"first run, raised if none has happened {threshold} after "
                f"that change.{disabled}")
    if bound:
        return (f"{subject}: no full sweep among the runs read on the default "
                f"branch — each was a single-card pass or had not finished — "
                f"and the oldest of "
                f"them ({event}) is {when} old, so the newest full sweep is "
                f"older than that: past the {threshold} a sweep may go "
                f"without a full run, so it has stopped running.{disabled}")
    if state == SILENT:
        return (f"{subject}: the sweep's newest full sweep on the default "
                f"branch ({event}) is {when} old — older than the "
                f"{threshold} a sweep may go without a full run, so it has "
                f"stopped running. A single-card pass does not count."
                f"{disabled}")
    return (f"{subject}: the newest full sweep ran {when} ago ({event}), "
            f"inside {threshold}.{disabled}")


def _unanswered_sweep(subject: str, why) -> str:
    return (f"{subject}: UNKNOWN — this workflow is the repo's sweep, and "
            f"GitHub would not say when it last ran. That is not the same as "
            f"a sweep that ran, and its alert is neither raised nor cleared "
            f"this hour. GitHub said: {why}")


def sweep_notice(readings: list, slug: str) -> tuple:
    """`(title, body)` of the console alert for `slug`'s silent sweep. Pure.

    The title is constant per repository, so the fallback card's exact-title
    lookup finds it hour after hour; the age and the event live in the body.
    """
    mine = [r for r in readings if r.slug == slug and r.state == SILENT]
    repo = mine[0].repo if mine else slug
    head = (f"The sweep in {repo} has stopped running. It is what moves this "
            f"repository's cards and pull requests along on its own — a "
            f"review cut off part-way, a card waiting on a merge — and while "
            f"it does not run they wait.")
    silent = ("Silent:\n" + "\n".join(f"  - {r.detail}" for r in mine)
              if mine else "")
    remedy = ("The Sweep Clock (`sweep-clock.yml`) starts a full sweep in any "
              "repository whose last one is older than `clock_after_minutes`, "
              "every 15 minutes, so a repository it keeps swept never reaches "
              "this alert: this one means even the clock is not keeping it "
              "swept — its run log names the repository and why. This watcher "
              "is read-only and can never change what it watches. One re-run "
              "of the sweep from the repository's Actions tab answers this "
              "alert, and the first hourly watch that finds a fresher full "
              "sweep clears it.")
    derivation = ("A repository's sweep is the workflow whose file on the "
                  "default branch is scheduled and calls bureau-pipeline's "
                  "reusable `reconcile.yml`, found from the file. It is silent "
                  "when its newest full sweep on the default branch is older "
                  "than `silent_after_minutes` in `config/sweep-watch.json`. A "
                  "full sweep is a `schedule` or `workflow_dispatch` run, or a "
                  "`repository_dispatch` run whose `arm` job ran — never a "
                  "single-card pass, whose `arm` is skipped. The watcher "
                  "reads it hourly.")
    body = "\n\n".join(part for part in (head, silent, remedy, derivation)
                        if part)
    return title_for(SWEEP_SILENT_TITLE, repo), body


# --------------------------------------------------------------------------- #
# the verdict                                                                  #
# --------------------------------------------------------------------------- #


def should_reconfirm(now: str | None = None) -> bool:
    """Is this the hourly tick that re-confirms a standing alarm?

    One tick in `RECONFIRM_AFTER_HOURS` — read off the clock rather than from
    the card's own comments, because a watcher that has to read a thread to
    decide whether to write to it is a second thing that can fail, and the
    thing it protects is one comment a day.
    """
    moment = dt.datetime.now(dt.timezone.utc)
    if now:
        try:
            moment = dt.datetime.fromisoformat(now.replace("Z", "+00:00"))
        except ValueError:
            return True  # an unreadable clock must not silence a real alarm
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=dt.timezone.utc)
    ticks = int(RECONFIRM_AFTER_HOURS / INTERVAL_HOURS)
    return moment.hour % ticks == RECONFIRM_HOUR_UTC % ticks


def title_for(base: str, owner: str) -> str:
    return f"{base} — {owner}" if owner else base


def evaluate(readings: list, *, owner: str = "",
             speak_throttled: bool = False) -> Verdict:
    """What to say, and whether to say it. Pure.

    Order, and every step of it is load-bearing:
      1. a nightly that did not run is the actionable finding and takes the
         alert, however many repos we also could not read;
      2. what we could not read is UNKNOWN, never a reassuring silence;
      3. what GitHub's hourly budget kept us from reading is THROTTLED, never
         a pass. It alarms, under the UNKNOWN title, only when
         `speak_throttled` — the daily re-confirm hour (DRE-6461). Any other
         hour it is said in the step summary and raises nothing: the window
         resets within the hour and there is nothing for anybody to do;
      4. otherwise every nightly we can see has run, and nobody is told
         anything. Silence is the ordinary outcome. A new nightly still
         waiting for its first run is silent too, and named apart from the
         ones that ran — it has run nothing.
    """
    missing = [r for r in readings if r.state in ALARMING]
    unknown = [r for r in readings if r.state == UNKNOWN]
    throttled = [r for r in readings if r.state == THROTTLED]
    fine = [r for r in readings if r.state == OK]
    waiting = [r for r in readings if r.state == WAITING]
    # The sweeps (DRE-9866): named in the run's summary, alerted on per
    # repository by `notice_actions`, and never part of this verdict.
    silent = [r for r in readings if r.state == SILENT]
    swept = [r for r in readings if r.state == SWEPT]
    sweep_waiting = [r for r in readings if r.state == SWEEP_WAITING]
    # The main work (DRE-15168), the same way.
    marked = [r for r in readings if r.marked]

    def _detail(head: str, *blocks: str) -> str:
        parts = [head]
        for block, lines in (
            ("Did not run:", missing),
            ("Could not be read:", unknown),
            (THROTTLED_HEADING, throttled),
            ("Ran:", fine),
            ("Waiting for a first run:", waiting),
            ("Sweeps that have stopped running:", silent),
            ("Sweeps running:", swept),
            ("Sweeps waiting for a first run:", sweep_waiting),
            ("Main work skipped:", [r for r in marked if r.state == MAIN_SKIPPED]),
            ("Main work done, or skipped on purpose:",
             [r for r in marked if r.state in (MAIN_DONE, MAIN_ON_PURPOSE)]),
            ("Main work not judged:",
             [r for r in marked if r.state in (MAIN_RED, MAIN_NO_RUN)]),
        ):
            if lines:
                parts.append(block + "\n" + "\n".join(f"  - {r.detail}" for r in lines))
        parts.extend(b for b in blocks if b)
        parts.append(DERIVATION)
        return "\n\n".join(parts)

    if missing:
        named = ", ".join(r.subject for r in missing[:3])
        if len(missing) > 3:
            named += f", and {len(missing) - 3} more"
        head = (
            f"{len(missing)} nightly full CI run(s) on main did not run: {named}."
        )
        return Verdict(
            state=MISSING,
            alarm=True,
            title=title_for(MISSING_TITLE, owner),
            headline=head,
            detail=_detail(
                head,
                "The nightly is the only thing that runs the suites a narrowed "
                "pull request skipped. While it is not running, those suites "
                "are not being run by anything, and the debt is invisible — "
                "which is the whole reason this alarm exists.",
            ),
        )

    if unknown:
        head = (
            f"Unknown: the watcher could not read {len(unknown)} of "
            f"{len(readings)} subject(s), so it cannot say whether they ran."
        )
        if throttled:
            head += (f" {len(throttled)} more were not read this hour: GitHub's "
                     f"hourly request budget for this installation was spent.")
        return Verdict(
            state=UNKNOWN,
            alarm=True,
            title=title_for(UNKNOWN_TITLE, owner),
            headline=head,
            detail=_detail(
                head,
                "This is not the same as a healthy nightly and is not being "
                "reported as one. The usual cause is an App installation that "
                "cannot read the repository's Actions — the Nightly Watch run "
                "log carries GitHub's own answer for each one.",
            ),
        )

    if throttled:
        head = (
            f"Not read this hour: GitHub's hourly request budget for this "
            f"installation was spent, so {len(throttled)} of {len(readings)} "
            f"subject(s) were not read and whether they ran is unanswered."
        )
        return Verdict(
            state=THROTTLED,
            alarm=speak_throttled,
            title=title_for(UNKNOWN_TITLE, owner) if speak_throttled else "",
            headline=head,
            detail=_detail(
                head,
                "This is a throttle — not a healthy nightly, and not a missing "
                "one. The budget is shared by everything the fleet does on "
                "this installation and resets within the hour, so there is "
                "nothing for anybody to do: the watcher stopped asking at the "
                "first refusal and reads everything again next hour. A "
                "throttle alone is said once a day, on the re-confirm hour, "
                "while it lasts — on any other hour it is in the run's summary "
                "and nowhere else.",
            ),
        )

    if fine:
        head = (f"Every nightly this watcher can see has run: {len(fine)} "
                f"watched workflow(s) across the roster.")
    elif waiting:
        head = "No nightly this watcher can see is overdue."
    elif silent or swept or sweep_waiting:
        head = (f"No workflow in the roster declares a nightly. "
                f"{len(silent) + len(swept) + len(sweep_waiting)} sweep(s) watched.")
    elif marked:
        head = (f"No workflow in the roster declares a nightly. {len(marked)} "
                f"scheduled workflow(s) watched for their main work.")
    else:
        head = ("No workflow in the roster declares a nightly, so there is "
                "nothing to watch.")
    if waiting:
        head += (f" {len(waiting)} new nightly(s) waiting for a first "
                 f"scheduled run.")
    return Verdict(state=OK, alarm=False, title="", headline=head,
                   detail=_detail(head))


def notice_actions(readings: list, verdict: Verdict, slugs=()) -> tuple:
    """`(the key parts to raise, the key parts to resolve)`. Pure.

    The owner's raise, at most one, is the verdict's title as a key; a key is
    resolved only when the readings show its condition gone — see THE
    CONSOLE ALERT above. Beside them, never displacing them, each repository
    whose sweep is silent raises `sweep_silent:<slug>`, and each whose sweep
    ran inside the threshold — with nothing in that repo unknown or
    throttled — resolves it (DRE-9866).

    `main_work_skipped:<slug>` is raised and resolved the same way
    (DRE-15168). `slugs` is the roster this hour read, so the alert of a repo
    whose last mark was removed clears too.
    """
    states = {r.state for r in readings}
    unread = bool(states & {UNKNOWN, THROTTLED})
    raised = []
    if verdict.alarm:
        raised.append(DID_NOT_RUN if verdict.state == MISSING else CANNOT_READ)
    resolved = []
    if not states & set(ALARMING) and not unread:
        resolved.append(DID_NOT_RUN)
    if not unread:
        resolved.append(CANNOT_READ)
    by_repo: dict = {}
    for r in readings:
        if r.slug:
            by_repo.setdefault(r.slug, set()).add(r.state)
    for slug in sorted(by_repo):
        seen = by_repo[slug]
        if SILENT in seen:
            raised.append(f"{SWEEP_SILENT}:{slug}")
        elif SWEPT in seen and not seen & {UNKNOWN, THROTTLED}:
            resolved.append(f"{SWEEP_SILENT}:{slug}")
    marked = {r.slug for r in readings if r.marked and r.slug}
    for slug in sorted(marked | set(slugs)):
        mine = [r for r in readings if r.slug == slug]
        states = {r.state for r in mine if r.marked}
        if MAIN_SKIPPED in states:
            raised.append(f"{MAIN_WORK_SKIPPED}:{slug}")
        elif (MAIN_RED in states or states == {MAIN_NO_RUN}
              # Not read, or a file whose mark is unknown because it was not.
              or any(r.state in (UNKNOWN, THROTTLED) and r.marked is not False
                     for r in mine)):
            continue
        else:
            resolved.append(f"{MAIN_WORK_SKIPPED}:{slug}")
    return tuple(raised), tuple(resolved)


# --------------------------------------------------------------------------- #
# CLI                                                                          #
# --------------------------------------------------------------------------- #


#: How the gh CLI reports GitHub's 404 on stderr: `gh: Not Found (HTTP 404)`.
NOT_FOUND_STATUS = re.compile(r"\(HTTP 404\)")

#: …and a server error, the same way: `(HTTP 503)`. Matched on the status, so a
#: message that merely contains 5xx digits is never read as one (DRE-7352).
SERVER_ERROR_STATUS = re.compile(r"\(HTTP 5\d\d\)")

#: Retry waits one watch run may spend on server errors, across every read it
#: makes. Two is one read's full set of retries — under a minute at the read
#: seam's default backoff — so an hour of GitHub being down costs the 15-minute
#: job at most that, and is UNKNOWN as it always was (DRE-7352).
SERVER_ERROR_RETRIES_PER_RUN = 2


class RetryBudget:
    """The server-error retry waits one watch run has left.

    Made per `watch`, never at import, so one run — or one test — cannot spend
    another's.
    """

    def __init__(self, waits: int = SERVER_ERROR_RETRIES_PER_RUN):
        self.left = waits

    def spend(self) -> bool:
        if self.left <= 0:
            return False
        self.left -= 1
        return True


def _server_error(refusal: GhReadError) -> bool:
    return (not refusal.rate_limited
            and bool(SERVER_ERROR_STATUS.search(refusal.stderr or "")))


def _gh_api(path: str, *, budget: RetryBudget | None = None):
    """One GitHub read, retried through the shared read seam.

    Every refusal — a throttle that outlasted its retries, a 404, a token that
    cannot see the repository — arrives here as `Unreadable`, which `collect`
    renders as UNKNOWN, or THROTTLED when the read seam says GitHub refused
    for the hourly budget (`rate_limited`, carried as `throttled`, DRE-6461).
    Nothing is ever substituted for an answer, and an empty answer is not read
    as an empty record.

    A 404 is marked `not_found`, because for a file it IS an answer (DRE-4851).
    `GhReadError` carries no HTTP status, and `gh` says it only on stderr, as
    `Not Found (HTTP 404)`; the match is on that exact status, so a throttle or
    a 5xx whose message merely contains the digits 404 is never mistaken for it.

    A server error — `(HTTP 5xx)` on stderr, and not a throttle — is asked
    again, up to `ATTEMPTS` in all with `backoff_seconds()` between, while
    `budget` (the run's, or a fresh one for a lone read) has a wait left
    (DRE-7352). Nothing else is retried here.
    """
    budget = budget if budget is not None else RetryBudget()
    waits = backoff_seconds()

    def log(line: str) -> None:
        print(line, file=sys.stderr)

    for attempt in range(1, ATTEMPTS + 1):
        try:
            answer = gh_read(["api", path], log=log)
            break
        except GhReadError as refusal:
            retry = (attempt < ATTEMPTS and _server_error(refusal)
                     and budget.spend())
            if not retry:
                raise Unreadable(
                    str(refusal),
                    not_found=(not refusal.rate_limited
                               and bool(NOT_FOUND_STATUS.search(refusal.stderr or ""))),
                    throttled=bool(refusal.rate_limited),
                ) from refusal
            wait = waits[min(attempt - 1, len(waits) - 1)]
            log(
                f"gh-read: GitHub answered `gh api {path}` with a server error "
                f"on attempt {attempt} of {ATTEMPTS} — retrying in {wait:g}s: "
                f"{(refusal.stderr or '')[:200]}"
            )
            time.sleep(wait)
    if not answer:
        raise Unreadable(f"the answer to {path} was empty")
    try:
        return json.loads(answer)
    except json.JSONDecodeError as broken:
        raise Unreadable(f"the answer to {path} was not JSON") from broken


def _cmd_owners(args) -> int:
    """The matrix: every owner in the roster, so the token is minted once per
    App installation (the groomer's per-owner token step keeps the same
    shape — one installation, one token)."""
    owners = fleet_owners(roster(args.map or None))
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as fh:
            fh.write(f"owners={json.dumps(owners)}\n")
    print(f"nightly-watch: {len(owners)} owner(s) in the roster: "
          f"{', '.join(owners) or 'none'}")
    return 0


def _cmd_watch(args) -> int:
    fleet = roster(args.map or None, args.owner or None)
    reconfirm = should_reconfirm(args.now or None)
    # A throttle alone is said on the one hour a day the watcher already
    # speaks about standing conditions (DRE-6461).
    # One server-error retry budget for this run's every read (DRE-7352).
    api = functools.partial(_gh_api, budget=RetryBudget())
    unmarked: list = []
    readings = collect(api, roster=fleet, now=args.now or None, unmarked=unmarked)
    verdict = evaluate(readings, owner=args.owner or "",
                       speak_throttled=reconfirm)
    raised, resolved = notice_actions(readings, verdict, fleet)

    print(verdict.detail)
    # Standard error, so it is on the step's own log: standard output is the
    # summary page, which a proof run cannot read (DRE-15168).
    print(main_work_counts(readings, unmarked, args.owner), file=sys.stderr)

    # Each per-repository alert's own title and body, named by its slug for
    # the raising step to read (DRE-9866, DRE-15168).
    for directory, kind, notice in (
        (args.sweep_dir, SWEEP_SILENT, sweep_notice),
        (args.main_work_dir, MAIN_WORK_SKIPPED, main_work_notice),
    ):
        if not directory:
            continue
        os.makedirs(directory, exist_ok=True)
        for token in raised:
            if not token.startswith(f"{kind}:"):
                continue
            slug = token.split(":", 1)[1]
            title, body = notice(readings, slug)
            with open(os.path.join(directory, f"{slug}.title"), "w",
                      encoding="utf-8") as fh:
                fh.write(title)
            with open(os.path.join(directory, f"{slug}.md"), "w",
                      encoding="utf-8") as fh:
                fh.write(body + "\n")

    if args.title_file and verdict.title:
        with open(args.title_file, "w", encoding="utf-8") as fh:
            fh.write(verdict.title)
    if args.body_file:
        with open(args.body_file, "w", encoding="utf-8") as fh:
            fh.write(verdict.detail + "\n")

    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as fh:
            fh.write(f"alarm={'true' if verdict.alarm else 'false'}\n")
            fh.write(f"state={verdict.state}\n")
            fh.write(f"headline={verdict.headline}\n")
            fh.write(
                f"reconfirm={'true' if reconfirm else 'false'}\n"
            )
            # The console alerts' key parts (DRE-7456), space-separated: the
            # owner's `did_not_run` or `cannot_read`, and each repository's
            # `sweep_silent:<slug>` (DRE-9866) and `main_work_skipped:<slug>`
            # (DRE-15168).
            fh.write(f"raise={' '.join(raised)}\n")
            fh.write(f"resolve={' '.join(resolved)}\n")
    # A fleet whose nightlies all ran is the ordinary outcome, not a failure:
    # the caller branches on `alarm`, never on an exit code (promote_channel's
    # rule).
    return 0


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)

    owners = sub.add_parser(
        "owners", help="the owners in the roster, as the watcher's matrix")
    owners.add_argument("--map", default="", help="the roster; the fleet map by default")

    watch = sub.add_parser("watch", help="read one owner's nightlies and decide")
    watch.add_argument("--owner", default="",
                       help="read only this owner's repos — an App "
                            "installation token is scoped to one installation")
    watch.add_argument("--map", default="", help="the roster; the fleet map by default")
    watch.add_argument("--now", default=None)
    watch.add_argument("--title-file", default=None)
    watch.add_argument("--body-file", default=None)
    watch.add_argument("--sweep-dir", default=None,
                       help="where each silent sweep's <slug>.title and "
                            "<slug>.md are written for the raising step")
    watch.add_argument("--main-work-dir", default=None,
                       help="the same pair for each repository whose "
                            "scheduled run skipped its main work")

    args = parser.parse_args(argv)
    return {"owners": _cmd_owners, "watch": _cmd_watch}[args.command](args)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
