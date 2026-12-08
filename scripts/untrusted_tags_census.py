#!/usr/bin/env python3
"""Read build pass rate and cost per finished card either side of the
untrusted-tags switch date (DRE-9931, epic DRE-9851).

    python3 scripts/untrusted_tags_census.py count [--from YYYY-MM-DD] [--gh <path>]

WHY THIS EXISTS. The untrusted-tags switch (`config/untrusted-tags.json`,
`scripts/untrusted_tags.py`) turns the tagged card-text fence on from one
Pacific date. The epic judges it by two numbers: how many cards first built
in the 14 days before that date finished, against the 14 days from it, and
what a finished card cost. Every run of `model_fallback.py select … --card`
prints one `untrusted-tags: card=<DRE-N> state=<on|off>` line in its
`Select model` step, and this census turns those lines into the reading. It
reads GitHub Actions job logs through the caller's `gh` and each card's state
through `linear_ops.py state-of`. It calls no model and changes nothing.
`docs/untrusted-tags-census.md` is the operator's page.

REUSE, BY IMPORT. The callers, the run lists, the sessions and their cost,
the Linear reader and the number formats are `effort_sweep_census.py`'s,
imported and never edited. Its `read_log` knows only `effort-sweep:` lines,
so each attempt's text is read once here and handed both to `read_log` (for
the sessions and the cost) and to `read_lines` (for this census's two lines).
`read_lines` applies `read_log`'s rules: tab-split into job, step and stamped
text; stamped lines only; a job whose name contains `SHADOW_JOB` skipped;
every line from a `FENCE_BEGIN` line to a `FENCE_END` line skipped, and every
line from a `PROMPT_ECHO` line to a `PROMPT_ECHO_END` line skipped, per job.

THE WINDOWS are Pacific dates around `from`: before is `from - 14` to
`from - 1`, after is `from` to `from + 13`. Runs are listed one Pacific day at
a time from `from - 14` to the census day, for every caller `discover` finds
in every repo of `config/repo-map.json`. The `agent-task.yml` callers alone
are also listed for the 14 look-back days `from - 28` to `from - 15`, only so
that a card first built there is never read as first built in a window.

THE ARM. A card's runs are the read runs carrying its line. Its first run is
the earliest-created read run of an `agent-task.yml` caller carrying its line.
It is in `before` when that run was created in the before window and its line
there says `off`, in `after` when it was created in the after window and says
`on`. A first run in a window whose line says the other state is `mismatched`
and in no arm; a first run in the look-back days or after the after window is
in no arm and no figure.

THE FIGURES, per arm: `cards`; `finished` (`Done`) and `open` (neither `Done`
nor `Canceled`); `pass_rate`, finished / cards; `cost_per_finished`, the
dollars of every run on the finished cards whose every run's cost is known,
over those cards; `cost_unknown`, the finished cards left out of it, so none
is counted at zero; `fix_runs_per_finished`, the runs of an `agent-fix.yml`
caller on the finished cards, over `finished`. A figure with nothing to divide
by prints `n/a`.

EFFORT HELD STEADY is read off the runs. Every run on an arm card created in
either window logs `model_fallback.py`'s `effort-level:` line; the `(agent,
model)` pairs those lines name are collected with the levels each ran at, in
first-seen order, runs taken in creation order. Effort was steady when every
pair ran at one level. An arm run in a window with no `effort-level:` line is
`unresolved`.

OUTPUT, each one line:

    untrusted-tags-census: from <date> · before <a>..<b> · after <c>..<d> ·
    runs read <n> · unresolved <n> · cost unknown <n> · mismatched <n> ·
    model tokens spent by the census 0
    untrusted-tags-arm: arm=before cards=<n> finished=<n> open=<n>
    pass_rate=<pct> cost_per_finished=$<x.xx> fix_runs_per_finished=<x.xx>
    cost_unknown=<n>
    (the same with arm=after)
    untrusted-tags-effort: steady=<yes|no> pairs=<n> moved=<pairs or none>
    untrusted-tags-callers: <owner>/<repo> agent-task.yml=<files or none> ...

`cost unknown` on the summary counts RUNS carrying any card's line whose cost
is unknown. Every `unresolved` item is named on stderr.

FAILURES ARE LOUD. No date (switch file null or absent, and no `--from`), a
malformed switch file, a `--from` that is not a real date, a map that cannot
be read, a `gh` that cannot be run or a card whose state cannot be read exits
2 with no summary line.
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import untrusted_tags  # noqa: E402
from effort_sweep_census import (  # noqa: E402
    CENSUS_WORKFLOWS, FENCE_BEGIN, FENCE_END, FIX_WORKFLOW, PROMPT_ECHO,
    PROMPT_ECHO_END, SHADOW_JOB, Callers, CensusError, _gh, _money, _pacific_day,
    _pct, _ratio, callers_line, discover, linear_state, list_runs, load_repos,
    read_log)

CENSUS_TAG = "untrusted-tags-census:"
ARM_TAG = "untrusted-tags-arm:"
EFFORT_TAG = "untrusted-tags-effort:"
CALLERS_TAG = "untrusted-tags-callers:"

#: The run line, matched whole. The contract (epic DRE-9851) spells it here;
#: `model_fallback.py` prints it and is never imported.
TAGS_LINE = re.compile(
    r"^untrusted-tags: card=(?P<card>[A-Z][A-Z0-9]*-\d+) state=(?P<state>on|off)$")
#: `model_fallback.py`'s existing `effort-level:` line (DRE-9756).
EFFORT_LINE = re.compile(
    r"^effort-level: agent=(?P<agent>\S+) group=\S+ model=(?P<model>\S+)"
    r" level=(?P<level>\S+) source=\S+$")
_STAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z ")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

BUILD_WORKFLOW = CENSUS_WORKFLOWS[0]
WINDOW_DAYS = 14
ARMS = (("before", "off"), ("after", "on"))
FINISHED = "Done"
CLOSED = ("Done", "Canceled")


# ----- reading one log ----------------------------------------------------

@dataclass
class LineReading:
    tags: list[tuple[str, str]] = field(default_factory=list)
    efforts: list[tuple[str, str, str]] = field(default_factory=list)


def read_lines(text: str) -> LineReading:
    """The `untrusted-tags:` and `effort-level:` lines in one `gh run view
    --log` text, read by `read_log`'s rules."""
    reading = LineReading()
    in_prompt: set[str] = set()
    in_fence: set[str] = set()
    for raw in text.splitlines():
        parts = raw.split("\t", 2)
        if len(parts) != 3 or SHADOW_JOB in parts[0]:
            continue
        job, rest = parts[0], parts[2]
        stamp = _STAMP.match(rest)
        if not stamp:
            continue
        content = rest[stamp.end():].rstrip()
        if job in in_fence:
            if content == FENCE_END:
                in_fence.discard(job)
            continue
        if content == FENCE_BEGIN:
            in_fence.add(job)
            continue
        if job in in_prompt:
            if content.startswith(PROMPT_ECHO_END):
                in_prompt.discard(job)
            continue
        if content.startswith(PROMPT_ECHO):
            in_prompt.add(job)
            continue
        line = TAGS_LINE.match(content)
        if line:
            reading.tags.append((line["card"], line["state"]))
            continue
        line = EFFORT_LINE.match(content)
        if line:
            reading.efforts.append((line["agent"], line["model"], line["level"]))
    return reading


def read_attempts(gh: str, repo: str, run: dict):
    """(LogReading, LineReading) over every attempt, each attempt's text
    read once; None when one cannot be read."""
    rid = str(run.get("id"))
    attempts = run.get("run_attempt") if isinstance(run.get("run_attempt"), int) else 1
    argvs = ([["run", "view", rid, "--repo", repo, "--log"]] if attempts <= 1 else
             [["run", "view", rid, "--repo", repo, "--log", "--attempt", str(n)]
              for n in range(1, attempts + 1)])
    costs, lines = None, LineReading()
    for argv in argvs:
        text = _gh(gh, argv)
        if text is None:
            return None
        cost = read_log(text)
        if costs is None:
            costs = cost
        else:
            costs.add(cost)
        mine = read_lines(text)
        lines.tags += mine.tags
        lines.efforts += mine.efforts
    return costs, lines


# ----- the census ---------------------------------------------------------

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

    @property
    def order(self):
        return (self.created, int(self.run_id) if self.run_id.isdigit() else 0,
                self.run_id)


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


@dataclass
class Census:
    start: date
    runs_read: int = 0
    unresolved: list[str] = field(default_factory=list)
    cost_unknown: int = 0
    mismatched: int = 0
    arms: list[ArmFigures] = field(default_factory=list)
    pairs: dict[tuple[str, str], list[str]] = field(default_factory=dict)
    callers: list[Callers] = field(default_factory=list)

    def before(self) -> tuple[date, date]:
        return self.start - timedelta(days=WINDOW_DAYS), self.start - timedelta(days=1)

    def after(self) -> tuple[date, date]:
        return self.start, self.start + timedelta(days=WINDOW_DAYS - 1)


def census_day() -> date:
    """Today, Pacific."""
    return _pacific_day(datetime.now(timezone.utc).isoformat())


def _created(value) -> datetime | None:
    try:
        when = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return None
    return when if when.tzinfo is not None else None


def _days(first: date, last: date) -> list[date]:
    return [first + timedelta(days=n) for n in range((last - first).days + 1)]


def count(start: date, *, gh: str = "gh", repos: list[str] | None = None,
          state_of=None, today_: date | None = None, err=None) -> Census:
    err = err or sys.stderr
    state_of = state_of or linear_state
    repos = load_repos() if repos is None else repos
    result = Census(start)
    (b_first, b_last), (a_first, a_last) = result.before(), result.after()
    days = _days(b_first, today_ or census_day())
    look_back = _days(start - timedelta(days=2 * WINDOW_DAYS), b_first - timedelta(days=1))

    runs: list[Run] = []
    for repo in repos:
        callers = discover(gh, repo, result.unresolved)
        result.callers.append(callers)
        seen: set[str] = set()
        for file, reusables in sorted(callers.files.items()):
            file_days = (look_back + days) if BUILD_WORKFLOW in reusables else days
            for day in file_days:
                for listed in list_runs(gh, repo, file, day, result.unresolved):
                    rid = str(listed.get("id"))
                    if rid in seen:
                        continue
                    seen.add(rid)
                    created = _created(listed.get("created_at"))
                    pacific = _pacific_day(listed.get("created_at")) if created else None
                    if pacific is None:
                        result.unresolved.append(
                            f"{repo} run {rid}: its creation time cannot be read")
                        continue
                    read = read_attempts(gh, repo, listed)
                    if read is None:
                        result.unresolved.append(f"{repo} run {rid}: its log cannot be read")
                        continue
                    result.runs_read += 1
                    costs, lines = read
                    run = Run(repo, rid, created, pacific, reusables, lines.tags,
                              lines.efforts, costs.cost())
                    if run.tags and run.cost is None:
                        result.cost_unknown += 1
                    runs.append(run)
    runs.sort(key=lambda r: r.order)

    card_runs: dict[str, list[Run]] = {}
    first: dict[str, tuple[Run, str]] = {}
    for run in runs:
        for card, state in run.tags:
            mine = card_runs.setdefault(card, [])
            if not mine or mine[-1] is not run:
                mine.append(run)
            if BUILD_WORKFLOW in run.reusables and card not in first:
                first[card] = (run, state)

    members: dict[str, list[str]] = {arm: [] for arm, _ in ARMS}
    for card, (run, state) in sorted(first.items()):
        for arm, (lo, hi), want in (("before", (b_first, b_last), "off"),
                                    ("after", (a_first, a_last), "on")):
            if lo <= run.day <= hi:
                if state == want:
                    members[arm].append(card)
                else:
                    result.mismatched += 1
    in_arm = [card for arm, _ in ARMS for card in members[arm]]
    states = {card: state_of(card) for card in in_arm}

    def card_cost(card: str) -> Decimal | None:
        costs = [run.cost for run in card_runs[card]]
        return None if any(c is None for c in costs) else sum(costs, Decimal(0))

    for arm, _ in ARMS:
        cards = members[arm]
        finished = [c for c in cards if states[c] == FINISHED]
        known = [c for c in finished if card_cost(c) is not None]
        result.arms.append(ArmFigures(
            arm=arm, cards=len(cards), finished=len(finished),
            open=sum(states[c] not in CLOSED for c in cards),
            cost=sum((card_cost(c) for c in known), Decimal(0)), known=len(known),
            fix_runs=sum(FIX_WORKFLOW in run.reusables
                         for c in finished for run in card_runs[c]),
            cost_unknown=len(finished) - len(known)))

    effort_runs: dict[str, Run] = {}
    for card in in_arm:
        for run in card_runs[card]:
            if b_first <= run.day <= a_last:
                effort_runs[f"{run.repo}#{run.run_id}"] = run
    for run in sorted(effort_runs.values(), key=lambda r: r.order):
        if not run.efforts:
            result.unresolved.append(
                f"{run.repo} run {run.run_id}: it logged no effort-level line")
        for agent, model, level in run.efforts:
            levels = result.pairs.setdefault((agent, model), [])
            if level not in levels:
                levels.append(level)

    for item in result.unresolved:
        print(f"{CENSUS_TAG} unresolved {item}", file=err)
    return result


# ----- printing -----------------------------------------------------------

def _span(span: tuple[date, date]) -> str:
    return f"{span[0].isoformat()}..{span[1].isoformat()}"


def summary_line(c: Census) -> str:
    return (f"{CENSUS_TAG} from {c.start.isoformat()} · before {_span(c.before())} · "
            f"after {_span(c.after())} · runs read {c.runs_read} · "
            f"unresolved {len(c.unresolved)} · cost unknown {c.cost_unknown} · "
            f"mismatched {c.mismatched} · model tokens spent by the census 0")


def arm_line(f: ArmFigures) -> str:
    return (f"{ARM_TAG} arm={f.arm} cards={f.cards} finished={f.finished} open={f.open} "
            f"pass_rate={_pct(f.finished, f.cards)} "
            f"cost_per_finished={_money(f.cost, f.known)} "
            f"fix_runs_per_finished={_ratio(f.fix_runs, f.finished)} "
            f"cost_unknown={f.cost_unknown}")


def effort_line(c: Census) -> str:
    moved = [f"{agent}/{model}:{'|'.join(levels)}"
             for (agent, model), levels in c.pairs.items() if len(levels) > 1]
    return (f"{EFFORT_TAG} steady={'no' if moved else 'yes'} pairs={len(c.pairs)} "
            f"moved={','.join(moved) or 'none'}")


def tags_callers_line(c: Callers) -> str:
    """`callers_line` with its leading tag swapped for this census's."""
    return f"{CALLERS_TAG} {callers_line(c).split(' ', 1)[1]}"


def render(c: Census) -> list[str]:
    return ([summary_line(c)] + [arm_line(f) for f in c.arms] + [effort_line(c)]
            + [tags_callers_line(x) for x in c.callers])


# ----- command line -------------------------------------------------------

def switch_date(given: str | None) -> date:
    """`--from`, or the switch file's `from` through `untrusted_tags.load()`."""
    if given is None:
        try:
            declared = untrusted_tags.load()
        except ValueError as err:
            raise CensusError(str(err)) from err
        if declared is None:
            raise CensusError(
                "no date is declared in config/untrusted-tags.json (\"from\" is null "
                "or the file is absent) — give --from YYYY-MM-DD")
        return declared
    try:
        if not _DATE.match(given):
            raise ValueError("not YYYY-MM-DD")
        return date.fromisoformat(given)
    except ValueError as err:
        raise CensusError(f"--from {given} is not a real YYYY-MM-DD date ({err})") from err


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    c = sub.add_parser("count", help="count pass rate and cost per finished card "
                                     "either side of the switch date")
    c.add_argument("--from", dest="start", metavar="YYYY-MM-DD",
                   help="the switch date (default: config/untrusted-tags.json's)")
    c.add_argument("--gh", default="gh",
                   help="the gh executable to read GitHub with (default: gh on PATH)")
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
