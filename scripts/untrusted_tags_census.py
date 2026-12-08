#!/usr/bin/env python3
"""Read the build pass rate and cost per finished card either side of the
untrusted-tags switch date (DRE-9851).

    python3 scripts/untrusted_tags_census.py count [--from YYYY-MM-DD] [--gh <path>]

WHY THIS EXISTS. The untrusted-text tags (DRE-9847) are switched on from one
Pacific date, `from` in bureau-pipeline's `config/untrusted-tags.json`. The
epic judges them by two numbers read either side of that date: the build pass
rate and the cost per finished card. Every run of the six workflows a card
passes through says whether its tags were on, in one stderr line its
`Select model` step prints through `model_fallback.py select … --card`:

    untrusted-tags: card=<DRE-N> state=<on|off>

This census turns those lines into the reading. It reads GitHub Actions job
logs through the caller's `gh` and each card's state through `linear_ops.py
state-of`. It calls no model and changes nothing.
`docs/untrusted-tags-census.md` is the operator's page.

THE WINDOWS are Pacific dates: `before` is `from − 14` to `from − 1` and
`after` is `from` to `from + 13`, both inclusive. `from` is `--from`, or the
switch's own date read through `untrusted_tags.load`; with neither the census
exits 2. Runs are listed from `from − 14` to the census date, today in Pacific
time, so a fix or critic run made after the after window on a card still in
review is read too. Runs of a caller of `agent-task.yml` are listed from
`LOOKBACK_DAYS` earlier still, `from − 28`, so a card first built just before
the before window opened is seen to have been, and is in no arm. That is the
horizon: a card whose true first build predates `from − 28` and is rebuilt
inside a window is placed in an arm as if it were new.

WHAT IS REUSED. Everything about finding and reading runs is
`effort_sweep_census.py`'s, imported and never restated: callers are found by
the reusable they call (`discover`), never by their file name; shadow callers
are never listed and a `SHADOW_JOB` job inside a read run is skipped; runs are
listed one Pacific day at a time (`list_runs`, with its 1,000-run `unresolved`
cap); every attempt's log is read with `gh run view --log [--attempt <n>]`;
a timestamped line is read only outside a fence and outside the Claude Code
action's prompt echo, so card text is never read as a line; and a run's cost
is the sum of its sessions' `total_cost_usd`, UNKNOWN — never zero — when a
session did not report. The census reads every repo in `config/repo-map.json`.
Two kinds of line are read here: the `untrusted-tags:` line above, matched
whole, and `model_fallback.py`'s `effort-level: agent=… group=… model=…
level=… source=…` line.

WHICH CARD, WHICH ARM. A card's runs are the runs carrying an
`untrusted-tags: card=<that card>` line. A card is in an arm only through its
FIRST Agent Task run: the earliest run of an `agent-task.yml` caller that
carries its line. It is in `before` when that run was created in the before
window with `state=off`, and in `after` when it was created in the after
window with `state=on`. A first run in a window with the other state — a repo
whose `stable` reached the switch late — is counted in `mismatched` and in no
arm. A card with no Agent Task run, or whose first one falls outside both
windows, is in nothing. Finished is `Done`; open is any state but the closed
lanes `CLOSED_STATES` — `Done`, `Canceled` or `Duplicate`, `epic_cap.py`'s own.

FOLLOW-UP IS NOT EQUAL. Both arms are counted on one census day, so a before
card has had up to 14 days longer to finish than an after card, and an
unfinished card counts in `cards` but not in `finished`. The windows are the
epic's, so the census does not cut finishes off; it names the gap instead:
each arm line's `days_to_census=<min>..<max>` is the span, over the arm's
cards, of Pacific days from its first Agent Task run to the census day (`n/a`
for an empty arm).

EFFORT HELD STEADY is read off the runs. Every counted run — a run of a card
in either arm, created inside either window — logs an `effort-level:` line.
The census collects the `(agent, model)` pairs those lines name, across both
windows together, and the levels each ran at in first-seen order (by run
creation time). Effort was steady when every pair ran at exactly one level. A
counted run with no such line is `unresolved`, so the reading is never taken
as steady on lines that were not there.

OUTPUT, each one line:

    untrusted-tags-census: from <date> · before <d>..<d> · after <d>..<d> ·
    runs read <n> · unresolved <n> · cost unknown <n> · mismatched <n> ·
    model tokens spent by the census 0
    untrusted-tags-arm: arm=before cards=<n> finished=<n> open=<n>
    pass_rate=<pct> cost_per_finished=$<x.xx> fix_runs_per_finished=<x.xx>
    cost_unknown=<n> days_to_census=<min>..<max>
    untrusted-tags-arm: arm=after …
    untrusted-tags-effort: steady=<yes|no> pairs=<n>
    moved=<agent>/<model>:<level>|<level>,… or none
    untrusted-tags-callers: <owner>/<repo> agent-task.yml=<files or none> …

`pass_rate` is `finished / cards`. `cost_per_finished` is the dollars of every
run on the arm's finished cards whose cost is known, divided by those cards;
`cost_unknown` on an arm line counts the finished cards left out of it, and
`cost unknown` on the summary counts RUNS. `fix_runs_per_finished` is the runs
of `agent-fix.yml` callers on finished cards, divided by every finished card.
A figure with nothing to divide by prints `n/a`. Every `unresolved` item is
named on stderr.

FAILURES ARE LOUD. No date, a switch file the helper refuses, a map that
cannot be read, a `gh` that cannot be run or a card whose state cannot be read
exits 2 with no summary line.
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import effort_sweep  # noqa: E402
import effort_sweep_census as esc  # noqa: E402
import untrusted_tags  # noqa: E402
from effort_sweep_census import CensusError  # noqa: E402
from model_fallback import EFFORT_LEVEL_TAG, UNTRUSTED_TAGS_TAG  # noqa: E402

CENSUS_TAG = "untrusted-tags-census:"
ARM_TAG = "untrusted-tags-arm:"
EFFORT_TAG = "untrusted-tags-effort:"
CALLERS_TAG = "untrusted-tags-callers:"

#: Each window's length in Pacific days.
WINDOW_DAYS = 14
#: How much earlier than the before window Agent Task runs are listed.
LOOKBACK_DAYS = 14

BUILD_WORKFLOW = esc.CENSUS_WORKFLOWS[0]
FIX_WORKFLOW = esc.FIX_WORKFLOW
#: Each arm and the state its first Agent Task run must carry.
ARMS = (("before", "off"), ("after", "on"))
FINISHED = esc.FINISHED
#: The lanes a card has nothing left to do in — `epic_cap.CLOSED_STATES`
#: (DRE-5918), mirrored rather than imported so the census does not pull in
#: the cap's Linear modules; a test holds the two equal.
CLOSED_STATES = (FINISHED, "Canceled", "Duplicate")

load_repos = esc.load_repos
linear_state = esc.linear_state

_TAGS = re.compile(r"^" + re.escape(UNTRUSTED_TAGS_TAG)
                   + r" card=(?P<card>[A-Z][A-Z0-9]*-\d+) state=(?P<state>on|off)$")
_EFFORT = re.compile(r"^" + re.escape(EFFORT_LEVEL_TAG)
                     + r" agent=(?P<agent>\S+) group=\S+ model=(?P<model>\S+)"
                     r" level=(?P<level>\S+) source=\S+$")


# ----- reading one log ----------------------------------------------------

@dataclass
class Reading:
    #: (card, state), in log order
    tags: list[tuple[str, str]] = field(default_factory=list)
    #: (agent, model, level), in log order
    efforts: list[tuple[str, str, str]] = field(default_factory=list)
    sessions: esc.LogReading = field(default_factory=esc.LogReading)

    def add(self, other: "Reading") -> None:
        self.tags += other.tags
        self.efforts += other.efforts
        self.sessions.add(other.sessions)


def read_log(text: str) -> Reading:
    """The tags and effort lines and Claude sessions in one `gh run view
    --log` text, skipped exactly as `effort_sweep_census.read_log` skips."""
    reading = Reading()
    open_records: dict[str, list[str]] = {}
    in_prompt: set[str] = set()
    in_fence: set[str] = set()
    for raw in text.splitlines():
        parts = raw.split("\t", 2)
        if len(parts) != 3 or esc.SHADOW_JOB in parts[0]:
            continue
        job, rest = parts[0], parts[2]
        stamp = esc._STAMP.match(rest)
        if not stamp:
            continue
        content = rest[stamp.end():].rstrip()
        if job in in_fence:
            if content == esc.FENCE_END:
                in_fence.discard(job)
            continue
        if content == esc.FENCE_BEGIN:
            in_fence.add(job)
            continue
        if job in in_prompt:
            if content.startswith(esc.PROMPT_ECHO_END):
                in_prompt.discard(job)
            continue
        if content.startswith(esc.PROMPT_ECHO):
            in_prompt.add(job)
            continue
        line = _TAGS.match(content)
        if line:
            reading.tags.append((line["card"], line["state"]))
            continue
        line = _EFFORT.match(content)
        if line:
            reading.efforts.append((line["agent"], line["model"], line["level"]))
            continue
        record = open_records.get(job)
        if record is not None:
            if content == "}":
                esc._close_record(record, reading.sessions)
                del open_records[job]
            else:
                record.append(content)
        elif content == "{":
            open_records[job] = []
    return reading


def read_run(gh: str, repo: str, run: dict) -> Reading | None:
    """Every attempt's log, read and added; None when one cannot be read."""
    rid = str(run.get("id"))
    attempts = run.get("run_attempt") if isinstance(run.get("run_attempt"), int) else 1
    argvs = ([["run", "view", rid, "--repo", repo, "--log"]] if attempts <= 1 else
             [["run", "view", rid, "--repo", repo, "--log", "--attempt", str(n)]
              for n in range(1, attempts + 1)])
    reading = Reading()
    for argv in argvs:
        text = esc._gh(gh, argv)
        if text is None:
            return None
        reading.add(read_log(text))
    return reading


@dataclass
class Run:
    repo: str
    run_id: str
    created: datetime
    day: date
    reusables: frozenset
    tags: list[tuple[str, str]]
    efforts: list[tuple[str, str, str]]
    cost: Decimal | None

    def order(self):
        return (self.created, int(self.run_id) if self.run_id.isdigit() else 0,
                self.repo, self.run_id)

    def state_for(self, card: str) -> str:
        return next(state for c, state in self.tags if c == card)


def _created(text) -> datetime | None:
    try:
        when = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return when if when.tzinfo is not None else None


# ----- the census ---------------------------------------------------------

@dataclass
class ArmFigures:
    arm: str
    cards: int = 0
    finished: int = 0
    open: int = 0
    cost: Decimal = Decimal(0)
    known: int = 0
    fix_runs: int = 0
    cost_unknown: int = 0
    #: each card's Pacific days from its first Agent Task run to the census day
    ages: list[int] = field(default_factory=list)


@dataclass
class Census:
    start: date
    before: tuple[date, date]
    after: tuple[date, date]
    runs_read: int = 0
    unresolved: list[str] = field(default_factory=list)
    cost_unknown: int = 0
    mismatched: int = 0
    arms: list[ArmFigures] = field(default_factory=list)
    #: (agent, model) -> its levels, first seen first
    efforts: dict[tuple[str, str], list[str]] = field(default_factory=dict)
    callers: list[esc.Callers] = field(default_factory=list)


def windows(start: str | date) -> tuple[tuple[date, date], tuple[date, date]]:
    """((before's first day, last day), (after's first day, last day))."""
    first = start if isinstance(start, date) else date.fromisoformat(start)
    span = timedelta(days=WINDOW_DAYS)
    return ((first - span, first - timedelta(days=1)),
            (first, first + span - timedelta(days=1)))


def switch_date(given: str | None) -> date:
    """`--from`, or the switch's declared date."""
    if given is not None:
        try:
            return date.fromisoformat(given)
        except ValueError as err:
            raise CensusError(f"--from {given} is not a YYYY-MM-DD date") from err
    path = untrusted_tags.TAGS_PATH
    if not path.is_file():
        raise CensusError(f"the switch file {path} is absent — give --from YYYY-MM-DD")
    try:
        declared = untrusted_tags.load(path)
    except ValueError as err:
        raise CensusError(str(err)) from err
    if declared is None:
        raise CensusError("no date is declared in config/untrusted-tags.json "
                          "(\"from\" is null) — give --from YYYY-MM-DD")
    return declared


def _read_runs(gh: str, repos: list[str], start: date, census_day: date,
               result: Census) -> list[Run]:
    (first, _), _ = windows(start)
    runs: list[Run] = []
    for repo in repos:
        callers = esc.discover(gh, repo, result.unresolved)
        result.callers.append(callers)
        seen: set[str] = set()
        for file, reusables in sorted(callers.files.items()):
            since = first - timedelta(days=LOOKBACK_DAYS if BUILD_WORKFLOW in reusables
                                      else 0)
            days = [since + timedelta(days=n) for n in range((census_day - since).days + 1)]
            for day in days:
                for listed in esc.list_runs(gh, repo, file, day, result.unresolved):
                    rid = str(listed.get("id"))
                    if rid in seen:
                        continue
                    seen.add(rid)
                    created = _created(listed.get("created_at"))
                    if created is None:
                        result.unresolved.append(
                            f"{repo} run {rid}: its creation time cannot be read")
                        continue
                    reading = read_run(gh, repo, listed)
                    if reading is None:
                        result.unresolved.append(f"{repo} run {rid}: its log cannot be read")
                        continue
                    result.runs_read += 1
                    if not reading.tags:
                        continue
                    run = Run(repo, rid, created, created.astimezone(esc._zone()).date(),
                              reusables,
                              reading.tags, reading.efforts, reading.sessions.cost())
                    result.cost_unknown += run.cost is None
                    runs.append(run)
    return sorted(runs, key=Run.order)


def count(start: str | date, *, gh: str = "gh", repos: list[str] | None = None,
          state_of=None, today_: date | None = None, err=None) -> Census:
    err = err or sys.stderr
    state_of = state_of or linear_state
    repos = load_repos() if repos is None else repos
    start = start if isinstance(start, date) else date.fromisoformat(start)
    before, after = windows(start)
    result = Census(start, before, after)
    census_day = today_ or effort_sweep.today()
    runs = _read_runs(gh, repos, start, census_day, result)

    card_runs: dict[str, list[Run]] = {}
    for run in runs:
        for card in dict.fromkeys(card for card, _ in run.tags):
            card_runs.setdefault(card, []).append(run)

    members: dict[str, list[str]] = {arm: [] for arm, _ in ARMS}
    first_day: dict[str, date] = {}
    for card in sorted(card_runs):
        builds = [run for run in card_runs[card] if BUILD_WORKFLOW in run.reusables]
        if not builds:
            continue
        first = builds[0]
        for arm, want in ARMS:
            lo, hi = before if arm == "before" else after
            if lo <= first.day <= hi:
                if first.state_for(card) == want:
                    members[arm].append(card)
                    first_day[card] = first.day
                else:
                    result.mismatched += 1
    states = {card: state_of(card) for arm in members for card in members[arm]}

    def card_cost(card: str) -> Decimal | None:
        costs = [run.cost for run in card_runs[card]]
        return None if any(c is None for c in costs) else sum(costs, Decimal(0))

    for arm, _ in ARMS:
        figures = ArmFigures(arm, cards=len(members[arm]))
        for card in members[arm]:
            state = states[card]
            figures.ages.append((census_day - first_day[card]).days)
            figures.open += state not in CLOSED_STATES
            if state != FINISHED:
                continue
            figures.finished += 1
            figures.fix_runs += sum(FIX_WORKFLOW in run.reusables for run in card_runs[card])
            cost = card_cost(card)
            if cost is None:
                figures.cost_unknown += 1
            else:
                figures.known += 1
                figures.cost += cost
        result.arms.append(figures)

    counted = {card for arm in members for card in members[arm]}
    for run in runs:
        if not (before[0] <= run.day <= after[1]
                and any(card in counted for card, _ in run.tags)):
            continue
        if not run.efforts:
            result.unresolved.append(f"{run.repo} run {run.run_id}: a counted run "
                                     f"with no {EFFORT_LEVEL_TAG} line")
        for agent, model, level in run.efforts:
            levels = result.efforts.setdefault((agent, model), [])
            if level not in levels:
                levels.append(level)

    for item in result.unresolved:
        print(f"{CENSUS_TAG} unresolved {item}", file=err)
    return result


# ----- printing -----------------------------------------------------------

def summary_line(c: Census) -> str:
    return (f"{CENSUS_TAG} from {c.start} · before {c.before[0]}..{c.before[1]} · "
            f"after {c.after[0]}..{c.after[1]} · runs read {c.runs_read} · "
            f"unresolved {len(c.unresolved)} · cost unknown {c.cost_unknown} · "
            f"mismatched {c.mismatched} · model tokens spent by the census 0")


def arm_line(f: ArmFigures) -> str:
    return (f"{ARM_TAG} arm={f.arm} cards={f.cards} finished={f.finished} open={f.open} "
            f"pass_rate={esc._pct(f.finished, f.cards)} "
            f"cost_per_finished={esc._money(f.cost, f.known)} "
            f"fix_runs_per_finished={esc._ratio(f.fix_runs, f.finished)} "
            f"cost_unknown={f.cost_unknown} "
            f"days_to_census={f'{min(f.ages)}..{max(f.ages)}' if f.ages else 'n/a'}")


def effort_line(c: Census) -> str:
    moved = [f"{agent}/{model}:{'|'.join(levels)}"
             for (agent, model), levels in c.efforts.items() if len(levels) > 1]
    return (f"{EFFORT_TAG} steady={'no' if moved else 'yes'} pairs={len(c.efforts)} "
            f"moved={','.join(moved) or 'none'}")


def callers_line(c: esc.Callers) -> str:
    """The effort census's callers line, under this census's tag."""
    return CALLERS_TAG + esc.callers_line(c)[len(esc.CALLERS_TAG):]


def render(c: Census) -> list[str]:
    return ([summary_line(c)] + [arm_line(f) for f in c.arms] + [effort_line(c)]
            + [callers_line(x) for x in c.callers])


# ----- command line -------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    c = sub.add_parser("count", help="read the pass rate and cost either side of the switch")
    c.add_argument("--gh", default="gh",
                   help="the gh executable to read GitHub with (default: gh on PATH)")
    c.add_argument("--from", dest="start", metavar="YYYY-MM-DD",
                   help="the switch date (default: config/untrusted-tags.json's from)")
    return parser


def main(argv=None, state_of=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        start = switch_date(args.start)
        result = count(start, gh=args.gh, repos=load_repos(), state_of=state_of)
    except CensusError as err:
        print(f"{CENSUS_TAG} {err}", file=sys.stderr)
        return 2
    for line in render(result):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
