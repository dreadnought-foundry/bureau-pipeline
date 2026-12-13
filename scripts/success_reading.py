#!/usr/bin/env python3
"""The seven-day reading of DRE-9946's two tests of success (DRE-10442, DRE-9960).

Test one: nothing waits on a person except the items on the CEO's own list.
Test two: seven Pacific days with zero acts by the CEO's identities, while
cards under a mandate still reach Done and Hand-work stays near empty. The
numbers are fixed in `config/success-reading.json` before any day is read.

This module reads one Pacific day at a time and posts one day comment per day
of the window on DRE-9946, then the verdict once day 7 is posted. The daily
run that calls it (`python3 scripts/success_reading.py run --post`) is
DRE-10443's `success-reading.yml`; nothing here schedules it.

## A live day (`live_day`)

A Pacific day is live when, for `delegated-acts.yml` on `main`, no run that
started in it printed a summary line in `shadow` mode, and every scheduled run
that concluded `success` printed all three summary lines in `live` mode, and
at least one did. The three summary lines open with `self_answer.TAG`,
`mandate_intake.TAG` and `mandate_cancel.TAG` followed by the mode word and
` — `. A hand dispatch (a `restore_card` restore included) is read for a
shadow line and owes no line. A held Intake prints `intake-hold:` in place of
the `mandate-intake:` line, so a held day is not live; with no proposal the
hold leaves no mark and the day reads live, which changes nothing the act did.

The runs are listed one day at a time with `list_argv` (at most `LIST_LIMIT`,
since gh's default of 20 would cut every day short), and their logs are read
in the listing's order with `gh run view <id> --log`, stopping at the first
run that decides the day not live. A listing at the limit, a run not
`completed`, or a failed call reads the day `not read`, never live.

## Day 1, found backward and bounded

Before day 1 is posted the reading keeps no state, so a pass walks back from
yesterday one day at a time: it stops at a day that began before the first
`success-reading.yml` run, at a day not live or not read, or after
`day1_search_days` days. Day 1 is the oldest live day it read. With none,
the pass waits, unless the daily run first ran more than `give_up_days` days
ago, when it ends the reading. On the no-go path one pass costs three
listings and one log, however long it has waited.

## The state is the thread

The reading's state is its own pipeline-authored comments on DRE-9946, each
composed with `pipeline_act.receipt` and read back by its trailer. A pass that
finds the verdict reads nothing else and ends the reading; one that finds
day 1 never searches again, and each later day is read once, in the pass that
posts it. Each day comment states its five conditions on lines the verdict
reads back, so a day already posted is never read again. A later day's date
is taken from its own comment and is not checked against day 1's: the two can
only disagree if day 1's comment stops being readable mid-window, and the
next pass would then search for a new day 1.

A comment Linear refuses for a full thread stops the pass (exit 3); a write
that raises stops it with a `success-reading: waiting — ` line (exit 1), and
the next pass posts what did not land.

A pass that ends the reading prints a line opening `success-reading: done — `
and, with `--post`, appends `finished=true` to the file `$GITHUB_OUTPUT`
names: the signal the daily run reads to disable itself.

## Nothing identifying

No line, comment or file carries a user id, a name or an email: acts are
named by card, initiative or `the planner line's order`, waiting cards by
identifier, lane and time, and a run by its id, event and PT start.

## CLI

    success_reading.py run [--post]
        One pass. Without --post it prints what it would post and posts nothing.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import board_snapshot  # noqa: E402 — the read-only seam
import ceo_identity_acts  # noqa: E402 — DRE-10439, the acts by his identities
import delegated_acts  # noqa: E402 — the mandate read
import intake_controls  # noqa: E402 — the Intake hold's notice tag
import linear_ops  # noqa: E402
import linear_teams  # noqa: E402 — the teams every read asks for
import mandate  # noqa: E402 — Mandate / NoMandate
import mandate_cancel  # noqa: E402 — its summary line's TAG
import mandate_intake  # noqa: E402 — its summary line's TAG
import person_waits  # noqa: E402 — DRE-10441, what waited on a person
import pipeline_act  # noqa: E402 — the receipts
import self_answer  # noqa: E402 — its summary line's TAG

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config" / "success-reading.json"

#: The log tag every line of this module opens with.
TAG = "success-reading:"
#: The two acts (`config/pipeline-acts.json`).
DAY_ACT = "success-reading-day"
VERDICT_ACT = "success-reading-verdict"
#: The two acts' adopted tags. `pipeline_act.receipt` writes each on its
#: receipt's trailer off the registry row; they stand here because an adopted
#: tag is read off the file that emits it, and `tests/test_success_reading.py`
#: pins each equal to its row.
DAY_TAG = "success-reading-day-posted"
VERDICT_TAG = "success-reading-verdict-posted"

PT = ZoneInfo("America/Los_Angeles")
UTC = timezone.utc

#: The most runs one day's listing asks for. gh's own default is 20, and
#: `delegated-acts.yml` runs hourly: 24 scheduled runs a day, 25 on the day
#: the clocks fall back, plus hand dispatches.
LIST_LIMIT = 200
ACTS_WORKFLOW = "delegated-acts.yml"
OWN_WORKFLOW = "success-reading.yml"
BRANCH = "main"
LIST_FIELDS = "databaseId,event,status,conclusion,createdAt"
GH_TIMEOUT_S = 120

#: The three summary lines' tags, each its act's own `TAG`.
SUMMARY_TAGS = (self_answer.TAG, mandate_intake.TAG, mandate_cancel.TAG)
_SUMMARY = re.compile(
    rf"^({'|'.join(re.escape(t) for t in SUMMARY_TAGS)}) (live|shadow) — ")
HOLD_OPENER = f"{intake_controls.TAG}:"

#: The days of the window.
WINDOW = 7

LIVE, NOT_LIVE, NOT_READ = "live", "not live", "not read"
MET, NOT_MET = "met", "not met"

#: The five conditions of each day, in the order the day comment lists them.
OFF_LIST = "no off-list card"
ACTS = "acts by his identities"
DONE = "mandated Done"
HAND_WORK = "Hand-work"
ACTS_LIVE = "acts live"
CONDITIONS = (OFF_LIST, ACTS, DONE, HAND_WORK, ACTS_LIVE)
#: Test two is read from these four.
TEST_TWO = (ACTS, DONE, HAND_WORK, ACTS_LIVE)

DAY_OPENER = "📏 success-reading: day"
VERDICT_OPENER = "📏 success-reading-verdict:"
_DAY_HEAD = re.compile(r"^📏 success-reading: day ([1-7]) of 7 — (\d{4}-\d{2}-\d{2}) PT$")
_CONDITION = re.compile(
    rf"^- ({'|'.join(re.escape(c) for c in CONDITIONS)}): ({NOT_MET}|{MET}|{NOT_READ})"
    r"(?: — (.*))?$")

BOUND_LINE = ("day 1 found at the search bound — the {n} days before this pass all read "
              "live and none was posted")

PASSED_TWO = "Test two passed within what was read."
NO_THRESHOLD = "threshold not recorded beforehand"

COMPLETED_QUERY = """query($teams: [String!]!, $start: DateTimeOrDuration!,
                         $end: DateTimeOrDuration!, $after: String) {
  issues(first: 100, after: $after, filter: {
    team: {key: {in: $teams}},
    completedAt: {gte: $start, lt: $end}
  }) { nodes { identifier title completedAt labels { nodes { name } } }
       pageInfo { hasNextPage endCursor } } }"""


class GhError(RuntimeError):
    """A `gh` call failed; the message is the reason."""


def config(path: Path | None = None) -> dict:
    return json.loads(Path(path or CONFIG_PATH).read_text(encoding="utf-8"))


def _say(text: str) -> None:
    print(f"{TAG} {text}", flush=True)


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def _one_line(text) -> str:
    return " ".join(str(text).split())


# --------------------------------------------------------------------------- #
# times                                                                        #
# --------------------------------------------------------------------------- #

def _start(d: date) -> datetime:
    """00:00 PT of `d`."""
    return datetime.combine(d, time(0), tzinfo=PT)


def day_range(d: date) -> tuple[datetime, datetime]:
    """00:00 PT of `d`, and 00:00 PT of the next day."""
    return _start(d), _start(d + timedelta(days=1))


def _wire(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _pt(moment: datetime) -> str:
    return f"{moment.astimezone(PT):%Y-%m-%d %H:%M} PT"


def _instant(stamp) -> datetime | None:
    try:
        found = datetime.fromisoformat(str(stamp).strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return found if found.tzinfo else found.replace(tzinfo=UTC)


# --------------------------------------------------------------------------- #
# gh                                                                           #
# --------------------------------------------------------------------------- #

def _gh(argv: list[str]) -> str:
    """`gh`'s stdout, with the run's own `GH_TOKEN`; `GhError` on a failure."""
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=GH_TIMEOUT_S)
    except (OSError, subprocess.SubprocessError) as exc:
        raise GhError(f"{type(exc).__name__}: {exc}") from exc
    if done.returncode != 0:
        lines = [x for x in (done.stderr or done.stdout or "").splitlines() if x.strip()]
        raise GhError(_one_line(lines[-1])[:300] if lines else f"gh exited {done.returncode}")
    return done.stdout


def _listed(argv: list[str]) -> list[dict]:
    try:
        found = json.loads(_gh(argv) or "[]")
    except json.JSONDecodeError as exc:
        raise GhError(f"gh returned no JSON: {exc}") from exc
    if not isinstance(found, list):
        raise GhError("gh returned no list of runs")
    return found


def list_argv(d: date) -> list[str]:
    """One Pacific day's `delegated-acts.yml` runs on `main`."""
    start, end = day_range(d)
    return ["gh", "run", "list", "--workflow", ACTS_WORKFLOW, "--branch", BRANCH,
            "--created", f"{_wire(start)}..{_wire(end - timedelta(seconds=1))}",
            "--limit", str(LIST_LIMIT), "--json", LIST_FIELDS]


def started_argv(d: date) -> list[str]:
    """Whether `success-reading.yml` had started on `main` before `d` began."""
    return ["gh", "run", "list", "--workflow", OWN_WORKFLOW, "--branch", BRANCH,
            "--created", f"<{_wire(_start(d))}", "--limit", "1", "--json",
            "databaseId,createdAt"]


def _started_before(d: date) -> bool:
    return bool(_listed(started_argv(d)))


# --------------------------------------------------------------------------- #
# reading a summary line off a run log                                         #
# --------------------------------------------------------------------------- #

def strip_prefix(raw: str) -> str | None:
    """The text of one `gh run view --log` line after its `<job>\\t<step>\\t
    <timestamp> ` prefix, or None when the line carries no such prefix."""
    parts = raw.split("\t", 2)
    if len(parts) < 3:
        return None
    _, sep, text = parts[2].partition(" ")
    return text.lstrip("﻿") if sep else ""


def summary(text: str | None) -> tuple[str, str] | None:
    """`(tag, mode)` when `text` is one of the three summary lines."""
    found = _SUMMARY.match(text or "")
    return (found.group(1), found.group(2)) if found else None


# --------------------------------------------------------------------------- #
# live_day                                                                     #
# --------------------------------------------------------------------------- #

@dataclass(frozen=True)
class DayLive:
    """`live_day`'s answer: `live`, `not live — <reason>` or `not read — <reason>`."""
    state: str
    reason: str = ""
    listed: int = 0
    logs_read: int = 0

    @property
    def live(self) -> bool:
        return self.state == LIVE

    def __str__(self) -> str:
        return f"{self.state} — {self.reason}" if self.reason else self.state


def _run_label(run: dict) -> str:
    moment = _instant(run.get("createdAt"))
    when = _pt(moment) if moment else "an unreadable time"
    return f"run {run.get('databaseId')}, {run.get('event')}, started {when}"


def live_day(d: date) -> DayLive:
    """Whether the three delegated acts were live all of the Pacific day `d`."""
    try:
        runs = _listed(list_argv(d))
    except GhError as exc:
        return DayLive(NOT_READ, str(exc))
    listed = len(runs)
    if listed >= LIST_LIMIT:
        return DayLive(NOT_READ, f"{listed} runs listed, the limit; the day may hold more",
                       listed)
    for run in runs:
        if run.get("status") != "completed":
            return DayLive(NOT_READ, f"run {run.get('databaseId')} still {run.get('status')}",
                           listed)
    logs = 0
    scheduled_ok = 0
    for run in runs:
        try:
            text = _gh(["gh", "run", "view", str(run.get("databaseId")), "--log"])
        except GhError as exc:
            return DayLive(NOT_READ, f"the log of run {run.get('databaseId')} could not be "
                                     f"read: {exc}", listed, logs)
        logs += 1
        modes: dict[str, set] = {}
        held = False
        for raw in text.splitlines():
            line = strip_prefix(raw)
            found = summary(line)
            if found is None:
                held = held or (line or "").startswith(HOLD_OPENER)
                continue
            tag, mode = found
            if mode == "shadow":
                return DayLive(NOT_LIVE, f"{_run_label(run)}, printed `{_one_line(line)[:240]}`",
                               listed, logs)
            modes.setdefault(tag, set()).add(mode)
        if run.get("event") == "schedule" and run.get("conclusion") == "success":
            scheduled_ok += 1
            for tag in SUMMARY_TAGS:
                if LIVE not in modes.get(tag, ()):
                    note = (", and printed the Intake hold's notice"
                            if held and tag == mandate_intake.TAG else "")
                    return DayLive(NOT_LIVE, f"{_run_label(run)}, lacked a `{tag} live — ` "
                                             f"line{note}", listed, logs)
    if not scheduled_ok:
        return DayLive(NOT_LIVE, "no scheduled run that started in the day concluded success",
                       listed, logs)
    return DayLive(LIVE, "", listed, logs)


# --------------------------------------------------------------------------- #
# finding day 1                                                                #
# --------------------------------------------------------------------------- #

@dataclass
class Search:
    day1: date | None
    why: str
    readings: dict = field(default_factory=dict)
    at_bound: bool = False


def find_day1(yesterday: date, bound: int) -> Search:
    """The oldest live day of the unbroken run ending `yesterday`, walking
    back at most `bound` days, never before the first `success-reading.yml`."""
    readings: dict[date, DayLive] = {}
    oldest: date | None = None
    why = ""
    d = yesterday
    while True:
        try:
            started = _started_before(d)
        except GhError as exc:
            why = f"whether {OWN_WORKFLOW} had run before {d} could not be read: {exc}"
            break
        if not started:
            why = f"{d} PT began before the first {OWN_WORKFLOW} run on {BRANCH}"
            break
        found = live_day(d)
        readings[d] = found
        if not found.live:
            why = f"{d} PT reads {found}"
            break
        oldest = d
        if len(readings) >= bound:
            return Search(oldest, "", readings, True)
        d -= timedelta(days=1)
    return Search(oldest, "" if oldest else why, readings, False)


# --------------------------------------------------------------------------- #
# the one new Linear read, and the mandate read over it                         #
# --------------------------------------------------------------------------- #

def read_completed(day: date) -> list[dict]:
    """Every card whose `completedAt` falls in the Pacific day `day`, on the
    teams read, with its labels for the mandate read."""
    start, end = day_range(day)
    board_snapshot.assert_read_only(COMPLETED_QUERY)
    return linear_ops.gql_paged(COMPLETED_QUERY, {
        "teams": linear_teams.team_keys(), "start": _wire(start), "end": _wire(end)})


def mandated_done(cards: list[dict], day: date) -> list[dict]:
    """The cards whose mandate reads live on `day`, as `read_completed` gave them."""
    answers = delegated_acts.mandates_for(cards, on=day)
    return [c for c in cards if isinstance(answers.get(c.get("identifier")), mandate.Mandate)]


# --------------------------------------------------------------------------- #
# the day comment                                                              #
# --------------------------------------------------------------------------- #

def _why(exc: Exception) -> str:
    if isinstance(exc, (ceo_identity_acts.Unread, person_waits.Unread)):
        return _one_line(exc)
    return _one_line(f"{type(exc).__name__}: {exc}")


def _acts_half(d: date, cfg: dict, lines: list, conds: dict) -> None:
    try:
        acts = ceo_identity_acts.day(d)
    except Exception as exc:  # noqa: BLE001 — an unread day is said, never zero
        why = _why(exc)
        lines.append(f"Acts by the CEO's identities: not read — {why}")
        conds[ACTS] = (NOT_READ, why)
        lines.append(ceo_identity_acts.not_read())
        return
    total = int(acts.get("total") or 0)
    kinds = ", ".join(f"{k} {(acts.get('by_kind') or {}).get(k, 0)}"
                      for k in ceo_identity_acts.KINDS)
    lines.append(f"Acts by the CEO's identities: {total} — {kinds}")
    for act in acts.get("acts") or []:
        lines.append(f"- {ceo_identity_acts.act_name(act)} — {act.get('kind')} at "
                     f"{act.get('at')}")
    lines.append(acts.get("not_read") or ceo_identity_acts.not_read())
    conds[ACTS] = ((MET, "") if total <= cfg["acts_max"] else
                   (NOT_MET, f"{_plural(total, 'act')}, at most {cfg['acts_max']}"))


def _done_half(d: date, cfg: dict, lines: list, conds: dict) -> None:
    try:
        found = mandated_done(read_completed(d), d)
    except Exception as exc:  # noqa: BLE001
        why = f"the cards closed in the day could not be read: {_why(exc)}"
        lines.append(f"Cards under a mandate that reached Done: not read — {why}")
        conds[DONE] = (NOT_READ, why)
        return
    names = [c["identifier"] for c in found]
    lines.append(f"Cards under a mandate that reached Done: {len(names)}"
                 + (f" — {', '.join(names)}" if names else ""))
    least = cfg["mandated_done_min"]
    conds[DONE] = ((MET, "") if len(names) >= least else
                   (NOT_MET, f"{_plural(len(names), 'card')}, at least {least}"))


def _board_half(d: date, now: datetime, cfg: dict, lines: list, conds: dict) -> None:
    most = cfg["hand_work_max"]
    _, end = day_range(d)
    waits, why = None, ""
    if now - end > timedelta(hours=cfg["board_late_hours"]):
        why = f"read late at {_pt(now)}"
    else:
        try:
            waits = person_waits.read(d, now)
        except Exception as exc:  # noqa: BLE001
            why = _why(exc)
    if waits is None:
        lines.append(f"Hand-work: not read — {why}")
        lines.append(f"Waited on a person off his list: not read — {why}")
        lines.append(f"On his list: not read — {why}")
        lines.append(person_waits.LIMITS)
        conds[HAND_WORK] = (NOT_READ, why)
        conds[OFF_LIST] = (NOT_READ, why)
        return
    count = int((waits.get("hand_work") or {}).get("count") or 0)
    lines.append(f"Hand-work: {_plural(count, 'card')}, against at most {most}")
    waiting = waits.get("waiting") or []
    off = [w for w in waiting if not w.get("on_list")]
    lines.append(f"Waited on a person off his list: {len(off)}")
    for w in off:
        lines.append(f"- {w.get('card')} — {w.get('lane')}, {w.get('when')}")
    on = [str(w.get("why") or "") for w in waiting if w.get("on_list")]
    kept = sum(1 for why_ in on if why_.startswith("kept act"))
    signed = sum(1 for why_ in on if why_ == "CEO sign-in")
    green = sum(1 for why_ in on if why_ == "Green Light")
    lines.append(f"On his list: {len(on)} — kept act {kept}, CEO sign-in {signed}, "
                 f"Green Light {green}")
    lines.append(waits.get("limits") or person_waits.LIMITS)
    conds[HAND_WORK] = ((MET, "") if count <= most else
                        (NOT_MET, f"{_plural(count, 'card')}, at most {most}"))
    conds[OFF_LIST] = ((MET, "") if not off else
                       (NOT_MET, ", ".join(str(w.get("card")) for w in off)))


def _live_half(d: date, reading: DayLive | None, lines: list, conds: dict) -> None:
    reading = reading or live_day(d)
    counts = (f"{_plural(reading.listed, f'{ACTS_WORKFLOW} run')} listed, "
              f"{_plural(reading.logs_read, 'log')} read")
    if reading.live:
        lines.append(f"acts live: {MET} — {counts}")
        conds[ACTS_LIVE] = (MET, "")
        return
    state = NOT_READ if reading.state == NOT_READ else NOT_MET
    lines.append(f"acts live: {state} — {reading.reason}; {counts}")
    conds[ACTS_LIVE] = (state, _one_line(reading.reason))


def day_detail(n: int, d: date, *, now: datetime, cfg: dict, at_bound: bool = False,
               reading: DayLive | None = None) -> str:
    """The day comment's body, before its receipt trailer."""
    lines = [f"{DAY_OPENER} {n} of {WINDOW} — {d.isoformat()} PT"]
    if at_bound:
        lines.append(BOUND_LINE.format(n=cfg["day1_search_days"]))
    conds: dict[str, tuple[str, str]] = {}
    lines.append("")
    _acts_half(d, cfg, lines, conds)
    lines.append("")
    _done_half(d, cfg, lines, conds)
    lines.append("")
    _board_half(d, now, cfg, lines, conds)
    lines.append("")
    _live_half(d, reading, lines, conds)
    lines += ["", "Conditions:"]
    for name in CONDITIONS:
        state, detail = conds[name]
        lines.append(f"- {name}: {state}" + (f" — {_one_line(detail)}" if detail else ""))
    return "\n".join(lines)


def read_back(body: str) -> dict[str, tuple[str, str]]:
    """A posted day comment's five conditions; one missing reads not read."""
    found: dict[str, tuple[str, str]] = {}
    for line in (body or "").splitlines():
        match = _CONDITION.match(line)
        if match and match.group(1) not in found:
            found[match.group(1)] = (match.group(2), match.group(3) or "")
    for name in CONDITIONS:
        found.setdefault(name, (NOT_READ, "the day comment does not say"))
    return found


# --------------------------------------------------------------------------- #
# the verdict                                                                  #
# --------------------------------------------------------------------------- #

def _threshold(cfg: dict, day1: date) -> tuple[bool, str]:
    """Whether the threshold was recorded before day 1 began, and the sentence
    saying so."""
    card, wanted = cfg["threshold_card"], cfg["threshold_line"]
    try:
        records = linear_ops.comment_records(card, whole_thread=True)
    except Exception as exc:  # noqa: BLE001
        return False, (f"The threshold's record on {card} could not be read "
                       f"({_why(exc)}), so it is not shown to have been recorded beforehand.")
    begins = _start(day1)
    found = []
    for record in records or []:
        moment = _instant(record.get("created_at"))
        body = record.get("body") or ""
        if record.get("authored_by_pipeline") and wanted in body and moment and moment < begins:
            found.append((moment, next(x for x in body.splitlines() if wanted in x).strip()))
    if not found:
        return False, (f"No comment by the pipeline on {card} carrying \"{wanted}\" is older "
                       f"than day 1, so the threshold was not recorded beforehand.")
    moment, line = min(found)
    return True, (f"The threshold was recorded on {card} at {_pt(moment)}, before day 1 began "
                  f"({_pt(begins)}): \"{line}\"")


def verdict_detail(days: dict[int, tuple[date, dict]], cfg: dict) -> str:
    """The verdict's body, before its receipt trailer, over the seven days'
    read-back conditions."""
    order = [days[n] + (n,) for n in sorted(days)]
    name = {n: f"day {n} ({d.isoformat()} PT)" for d, _, n in order}
    first, last = order[0][0], order[-1][0]
    lines = [f"{VERDICT_OPENER} {first.isoformat()} to {last.isoformat()} PT", ""]

    failed = [(n, conds[OFF_LIST][1]) for _, conds, n in order if conds[OFF_LIST][0] == NOT_MET]
    unread = [(n, conds[OFF_LIST][1]) for _, conds, n in order
              if conds[OFF_LIST][0] == NOT_READ]
    if failed:
        lines.append("Test one failed.")
        lines += [f"- {cards} waited on a person off his list on {name[n]}" for n, cards in failed]
    elif unread:
        lines.append("Test one not shown.")
        lines += [f"- {name[n]}: not read — {why}" for n, why in unread]
    else:
        lines.append("Test one passed.")
    lines.append("")

    recorded, threshold = _threshold(cfg, first)
    failed2, unread2 = [], []
    for _, conds, n in order:
        for cond in TEST_TWO:
            state, detail = conds[cond]
            if state == NOT_MET and (recorded or cond != HAND_WORK):
                failed2.append(f"- {name[n]}: {cond} not met — {detail}")
            elif state == NOT_READ:
                unread2.append(f"- {name[n]}: {cond} not read — {detail}")
    if failed2:
        lines.append("Test two failed.")
        lines += failed2
    elif not recorded:
        lines.append(f"Test two not shown — {NO_THRESHOLD}.")
    elif unread2:
        lines.append("Test two not shown.")
        lines += unread2
    else:
        lines.append(PASSED_TWO)
        lines.append(ceo_identity_acts.not_read())
        lines.append("The three delegated acts were live on each of the seven days.")
    lines.append("")

    lines.append("Test one was read from the board just after each day ended, plus the "
                 "cards' lane history in the day.")
    lines.append(person_waits.LIMITS)
    lines.append("Green Light cards were counted as on his list.")
    lines.append(f"Hand-work was judged against at most {cfg['hand_work_max']} cards.")
    lines.append(threshold)
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# the thread                                                                   #
# --------------------------------------------------------------------------- #

def _first_line(body: str) -> str:
    return next((x.strip() for x in (body or "").splitlines() if x.strip()), "")


def thread_state(records) -> tuple[bool, dict[int, tuple[date, str]]]:
    """Whether the verdict is posted, and each day comment posted: `{n: (day, body)}`.
    Only the pipeline's own comments carrying the act's trailer count."""
    verdict, days = False, {}
    for record in records or []:
        if not record.get("authored_by_pipeline"):
            continue
        body = record.get("body") or ""
        act = (pipeline_act.read_trailer(body) or {}).get("act")
        head = _first_line(body)
        if act == VERDICT_ACT and head.startswith(VERDICT_OPENER):
            verdict = True
        elif act == DAY_ACT:
            match = _DAY_HEAD.match(head)
            if match:
                days.setdefault(int(match.group(1)),
                                (date.fromisoformat(match.group(2)), body))
    return verdict, days


def _show(card: str, body: str, what: str) -> None:
    """Without --post: print what would be posted, every line under the tag."""
    _say(f"would post {what} on {card}:")
    for line in body.splitlines():
        _say(f"  {line}")


def _unposted(card: str, what: str, exc: Exception) -> int:
    """A comment write that raised: said with the module's own line. Nothing is
    lost by waiting: the thread is the state, so the next pass posts whatever
    did not land."""
    _say(f"waiting — {what} could not be posted on {card}: {_why(exc)}")
    return 1


def _landed(card: str, refused, what: str, post: bool) -> bool:
    if refused:
        _say(f"{card} took no comment for {what} ({refused}) — nothing more posted")
        return False
    if post:
        _say(f"posted {what} on {card}")
    return True


def _done(text: str, post: bool) -> int:
    _say(f"done — {text}")
    target = os.environ.get("GITHUB_OUTPUT")
    if post and target:
        with open(target, "a", encoding="utf-8") as out:
            out.write("finished=true\n")
    return 0


def _no_day1(yesterday: date, why: str, cfg: dict, post: bool) -> int:
    days = cfg["give_up_days"]
    try:
        gave_up = bool(_listed(started_argv(yesterday - timedelta(days=days))))
    except GhError as exc:
        _say(f"waiting — {exc}")
        return 0
    if gave_up:
        return _done(f"no live day 1 in the {days} days since the first run; the daily run "
                     "stops", post)
    _say(f"waiting — {why}")
    return 0


def run(*, now: datetime | None = None, post: bool = False, cfg: dict | None = None) -> int:
    """One pass: read DRE-9946's thread, then end, wait, or post what is owed."""
    cfg = cfg or config()
    now = now or datetime.now(UTC)
    now = now if now.tzinfo else now.replace(tzinfo=UTC)
    yesterday = now.astimezone(PT).date() - timedelta(days=1)
    card = cfg["card"]
    finished = f"the verdict is posted on {card}; the daily run stops"
    try:
        records = linear_ops.comment_records(card, whole_thread=True)
    except Exception as exc:  # noqa: BLE001
        _say(f"waiting — {card}'s thread could not be read: {_why(exc)}")
        return 1
    verdict, posted = thread_state(records)
    if verdict:
        return _done(finished, post)

    readings: dict[date, DayLive] = {}
    at_bound = False
    if 1 in posted:
        day1 = posted[1][0]
    else:
        search = find_day1(yesterday, cfg["day1_search_days"])
        if search.day1 is None:
            return _no_day1(yesterday, search.why, cfg, post)
        day1, readings, at_bound = search.day1, search.readings, search.at_bound

    results = {n: (d, read_back(body)) for n, (d, body) in posted.items()}
    for n in range(1, WINDOW + 1):
        d = day1 + timedelta(days=n - 1)
        if n in results or d > yesterday:
            continue
        detail = day_detail(n, d, now=now, cfg=cfg, at_bound=at_bound and n == 1,
                            reading=readings.get(d))
        what = f"day {n} of {WINDOW} ({d} PT)"
        body = pipeline_act.receipt(DAY_ACT, detail)
        refused = None
        if post:
            try:
                with contextlib.redirect_stdout(sys.stderr):
                    refused = linear_ops.cmd_comment(card, body)
            except Exception as exc:  # noqa: BLE001 — said, never a traceback
                return _unposted(card, what, exc)
        else:
            _show(card, body, what)
        if not _landed(card, refused, what, post):
            return 3
        results[n] = (d, read_back(detail))

    missing = [n for n in range(1, WINDOW + 1) if n not in results]
    if missing:
        n = missing[0]
        _say(f"waiting — day {n} of {WINDOW} ({day1 + timedelta(days=n - 1)} PT) has not "
             "ended")
        return 0
    body = pipeline_act.receipt(VERDICT_ACT, verdict_detail(results, cfg))
    refused = None
    if post:
        try:
            with contextlib.redirect_stdout(sys.stderr):
                refused = linear_ops.cmd_comment(card, body)
        except Exception as exc:  # noqa: BLE001 — said, never a traceback
            return _unposted(card, "the verdict", exc)
    else:
        _show(card, body, "the verdict")
    if not _landed(card, refused, "the verdict", post):
        return 3
    if not post:
        _say("not posted — run with --post to post")
        return 0
    return _done(finished, post)


# --------------------------------------------------------------------------- #
# the CLI                                                                      #
# --------------------------------------------------------------------------- #

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="success_reading.py",
        description="The seven-day reading of DRE-9946's two tests of success (DRE-10442).")
    sub = parser.add_subparsers(dest="command", required=True)
    one = sub.add_parser("run", help="one pass")
    one.add_argument("--post", action="store_true", help="post; without it, print only")
    args = parser.parse_args(argv)
    return run(post=args.post)


if __name__ == "__main__":
    sys.exit(main())
