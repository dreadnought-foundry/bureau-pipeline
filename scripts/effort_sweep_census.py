#!/usr/bin/env python3
"""Read the effort sweep's cost per finished card, per group and arm (DRE-9759).

    python3 scripts/effort_sweep_census.py count [--gh <path>] \
        [--from YYYY-MM-DD --until YYYY-MM-DD]

WHY THIS EXISTS. The effort sweep (DRE-9757, epic DRE-9621) runs each swept
group at `medium` on about half its cards and at its own level on the rest,
side by side, card by card. The epic judges a level by what a FINISHED card
cost, never by what one run cost: a cheaper build can still make a dearer card
through extra fix rounds, medic runs and continuations. This census turns the
sweep's log lines into those numbers. It reads GitHub Actions job logs through
the caller's `gh` and each card's state through `linear_ops.py state-of`. It
calls no model and changes nothing. `docs/effort-sweep-census.md` is the
operator's page.

THE WINDOW is `from`..`until`, read through `effort_sweep.load` from
bureau-pipeline's `config/effort-sweep.json`, or given as `--from`/`--until`.
Runs are read from `from` to the census date, today in Pacific time, so a run
made after `until` on a card still in review is read too.

WHICH RUNS ARE READ — BY THE REUSABLE A STUB CALLS, NEVER BY ITS NAME. Every
repo runs the six reusable workflows in `CENSUS_WORKFLOWS` through thin caller
stubs of its own, named as that repo likes. So for each repo in
`config/repo-map.json` the census lists its `.github/workflows/` directory
(`gh api repos/<owner>/<repo>/contents/.github/workflows`), reads each file
(base64 `content`), and takes as a caller every file holding a job whose
`uses:` names one of the six under
`dreadnought-foundry/bureau-pipeline/.github/workflows/`, at any ref. Then it
lists each caller's runs
(`gh api repos/<owner>/<repo>/actions/workflows/<file>/runs?created=...`) one
Pacific day at a time, the day given as its two Pacific instants with their
offset, paging to the end of the day. GitHub answers at most 1,000 runs for a
`created`-filtered list, so a day that answers 1,000 is `unresolved`, never
read as complete. Each run's log is read with
`gh run view <id> --repo <owner>/<repo> --log`, every attempt of a re-run with
`--attempt <n>`.

A SHADOW IS NEVER COUNTED. A job whose `uses:` names one of the six and whose
`with:` sets `shadow` to anything but a literal YAML `false` is a shadow job,
and a file holding one is a shadow caller: its runs are never listed or read,
and it is named in the `shadow=` field of its repo's callers line. Inside a run
that is read, a job whose name contains `SHADOW_JOB` (the name proof-task's
job takes in shadow mode) is skipped, its lines and its cost with it. A shadow
is told by those two marks, never by a file or workflow name.

WHAT A LOG LINE IS. `gh run view --log` prints `<job>\\t<step>\\t<timestamp>
<text>`. A card's text reaches a job log two ways, and neither is read. A
step's `env:` echo prints a multi-line value (a card's description) with its
continuation lines carrying no timestamp, and only a line carrying its
timestamp is read. The Claude Code action prints its whole prompt, the card's
text inside it, as `Context prompt: …` with a timestamp on every line and the
text at column 0; so in each job every line from a `Context prompt:` line up to
the action's `Running Claude with prompt from file:` line is skipped. The sweep
line is printed by the earlier `Select model` step and the action's records
after that line, so nothing the run printed is lost. An echo that never reaches
that line, because the action failed first, is skipped to the end of its job:
the job's records go unread and the run is cost unknown, never a figure read
from what might be card text. Independently, every line between a
`FENCE_BEGIN` and a `FENCE_END` line is skipped wherever in a job it appears,
and a fence left open is skipped to the end of its job. Card text cannot print
either fence line bare (`sanitize_untrusted.py` defangs any line naming it), so
no quote inside the fence ends either skip. The residual is card text a
workflow interpolates OUTSIDE the fence, against the untrusted-content
standard: a quoted `Running Claude with prompt from file:` line there would end
the echo skip early. Two kinds of line are read:
  * the sweep line, `SWEEP_TAG` imported from `effort_sweep`, matched whole:
    card, cohort, arm, level, model and window;
  * the Claude Code action's own records, which it prints to the job log as
    pretty-printed JSON, each a `{` line, two-space-indented fields and a `}`
    line. A record with `"type": "system"` and `"subtype": "init"` starts a
    session; a record with `"type": "result"` ends one, and its
    `"total_cost_usd": <n>` field is that session's dollars. The quoted key is
    the action's: `execution_result.py`'s `  total_cost_usd: <n>` lines and
    `death_receipt.py`'s `$<n>` summary print the same number again on some
    paths, and reading those too would count a session twice.
A run's cost is the sum over its sessions and attempts. It is UNKNOWN when any
result record carries no number, when fewer results than sessions were printed
(a session that died before it reported), or when no result was printed at
all: never zero.

WHICH CARD, WHICH COHORT. A card is in a cohort and an arm only through its
`window=open` lines. Every run carrying a line for the card, open or closed,
adds its cost to the card: that is how a fix or critic run made after `until`
reaches the card's whole cost. The medic is swept on whatever its failed run
names, which can be an epic or a card no other of the six ever ran on, so an
id is in a cohort only when at least one of its `window=open` lines comes from
a run of one of the other five reusables. An id whose `window=open` lines all
come from medic runs is in no cohort and no figure, and is counted in
`medic only`. A card's state comes from `linear_ops.py state-of`; `Done` is
finished, every other state is not.

Which of the six a run ran is read off its caller FILE, not the job that ran:
a run of a file whose jobs call two of the six counts as a run of both. So a
run of a file calling `agent-fix.yml` and another reusable counts in
`fix_runs_per_finished`, and an id whose open lines come from a file calling
`medic.yml` and another reusable is not `medic only`. The callers lines name
every file under each reusable it calls, so such a file shows there twice.

OUTPUT. A summary line, the eight cohort lines in `COHORTS` x `ARMS` order,
then one callers line per repo:

    effort-sweep-census: window <from>..<until> · runs read <n> · cards <n> ·
    unresolved <n> · cost unknown <n> · medic only <n> · first open line
    <YYYY-MM-DD or none> · model tokens spent by the census 0
    effort-sweep-cohort: <cohort> arm=<held|swept> level=<level> cards=<n>
    finished=<n> finish_rate=<pct> cohort_cost_per_finished=$<x.xx>
    card_cost_per_finished=$<x.xx> fix_runs_per_finished=<x.xx>
    runs_after_until=<n> cost_unknown=<n>
    effort-sweep-callers: <owner>/<repo> agent-task.yml=<files or none> ...
    qa-review.yml=<files or none> shadow=<files or none>

(each one line in the output). `cost unknown` on the summary counts RUNS; on a
cohort line it counts that cohort's finished cards left out of both cost
figures because one of their runs' cost is unknown. Both cost figures divide
by the finished cards whose cost is known, so a card left out is never
counted at zero; the two counts and the rate read every finished card. A
figure with nothing to divide by prints `n/a`. Every `unresolved` item is
named on stderr.

FAILURES ARE LOUD. No window, a map that cannot be read, a `gh` that cannot be
run or a card whose state cannot be read exits 2 with no summary line: each
would otherwise print numbers that read as an answer.
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import quote

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import effort_sweep  # noqa: E402
from effort_sweep import SWEEP_TAG  # noqa: E402

#: The routing snapshot every repo the fleet runs in is named by.
REPO_MAP_PATH = HERE.parent / "config" / "repo-map.json"
LINEAR_OPS = HERE / "linear_ops.py"

CENSUS_TAG = "effort-sweep-census:"
COHORT_TAG = "effort-sweep-cohort:"
CALLERS_TAG = "effort-sweep-callers:"

#: The six REUSABLE workflows a card passes through, in bureau-pipeline. Never
#: a caller's file name: each repo names its own stubs.
CENSUS_WORKFLOWS = ("agent-task.yml", "agent-fix.yml", "medic.yml", "verify.yml",
                    "proof-task.yml", "qa-review.yml")
FIX_WORKFLOW = CENSUS_WORKFLOWS[1]
MEDIC_WORKFLOW = CENSUS_WORKFLOWS[2]
USES_PREFIX = "dreadnought-foundry/bureau-pipeline/.github/workflows/"

COHORTS = ("workhorse", "medic", "verifier", "proof")
ARMS = ("held", "swept")
FINISHED = "Done"
#: The name proof-task's job takes in shadow mode: `bureau-shadow: <CARD>`.
SHADOW_JOB = "bureau-shadow:"

RUN_LIST_CAP = 1000
PER_PAGE = 100
GH_TIMEOUT = 300

_USES = re.compile(r"^" + re.escape(USES_PREFIX) + r"(?P<file>[^@/\s]+)@\S+$")
_STAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z ")
_SWEEP = re.compile(
    r"^" + re.escape(SWEEP_TAG) + r" card=(?P<card>[A-Z][A-Z0-9]*-\d+)"
    r" cohort=(?P<cohort>\S+) arm=(?P<arm>held|swept|none) level=(?P<level>\S+)"
    r" model=(?P<model>\S+) window=(?P<window>open|closed)$")
_TYPE = re.compile(r'^  "type": "(?P<type>[^"]*)",?$')
_INIT = re.compile(r'^  "subtype": "init",?$')
_COST = re.compile(r'^  "total_cost_usd": (?P<cost>-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?),?$')
_CENT = Decimal("0.01")
# The Claude Code action's echo of its whole prompt, card text included: it
# starts at the action's `Context prompt:` line and ends only at the line the
# action prints when it hands the prompt to Claude. An echo that never hands
# over runs to the end of its job, so the job's records go unread and its run
# is cost unknown: a runner `##[` line would end it, but so would a card that
# quotes one.
PROMPT_ECHO = "Context prompt:"
PROMPT_ECHO_END = "Running Claude with prompt from file:"
# The fence every workflow puts round card text (DRE-1989). Card text cannot
# print either line bare: `sanitize_untrusted.py` prefixes `[defanged] ` to
# any line naming them. So everything between the two, wherever in a job they
# appear, is skipped, and a quote inside the fence ends nothing.
FENCE_BEGIN = "===== BEGIN UNTRUSTED CARD TEXT ====="
FENCE_END = "===== END UNTRUSTED CARD TEXT ====="


class CensusError(Exception):
    """A failure that must stop the census before it prints a summary."""


# ----- reading one log ----------------------------------------------------

@dataclass(frozen=True)
class SweepLine:
    card: str
    cohort: str
    arm: str
    level: str
    window: str


@dataclass
class LogReading:
    lines: list[SweepLine] = field(default_factory=list)
    sessions: int = 0
    costs: list[Decimal] = field(default_factory=list)
    results_without_cost: int = 0

    def add(self, other: "LogReading") -> None:
        self.lines += other.lines
        self.sessions += other.sessions
        self.costs += other.costs
        self.results_without_cost += other.results_without_cost

    def cost(self) -> Decimal | None:
        """The run's dollars, or None when they cannot be read."""
        if self.results_without_cost or not self.costs or len(self.costs) < self.sessions:
            return None
        return sum(self.costs, Decimal(0))


def _close_record(record: list[str], reading: LogReading) -> None:
    kinds = {m["type"] for m in map(_TYPE.match, record) if m}
    if "system" in kinds and any(_INIT.match(line) for line in record):
        reading.sessions += 1
    if "result" in kinds:
        costs = [m["cost"] for m in map(_COST.match, record) if m]
        try:
            reading.costs.append(Decimal(costs[0]))
        except (IndexError, InvalidOperation):
            reading.results_without_cost += 1


def read_log(text: str) -> LogReading:
    """The sweep lines and Claude sessions in one `gh run view --log` text."""
    reading = LogReading()
    open_records: dict[str, list[str]] = {}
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
        line = _SWEEP.match(content)
        if line:
            reading.lines.append(SweepLine(line["card"], line["cohort"], line["arm"],
                                           line["level"], line["window"]))
            continue
        record = open_records.get(job)
        if record is not None:
            if content == "}":
                _close_record(record, reading)
                del open_records[job]
            else:
                record.append(content)
        elif content == "{":
            open_records[job] = []
    return reading


# ----- gh -----------------------------------------------------------------

def _gh(gh: str, args: list[str]) -> str | None:
    """`gh`'s stdout, or None when it answered with an error. Raises
    CensusError when `gh` cannot be run at all."""
    try:
        done = subprocess.run([gh, *args], capture_output=True, text=True,
                              timeout=GH_TIMEOUT)
    except subprocess.TimeoutExpired:
        return None
    except OSError as err:
        raise CensusError(f"cannot run gh ({gh}): {err}") from err
    return done.stdout if done.returncode == 0 else None


def _gh_json(gh: str, args: list[str]):
    out = _gh(gh, args)
    if out is None:
        return None
    try:
        return json.loads(out)
    except ValueError:
        return None


# ----- finding the callers ------------------------------------------------

def workflow_calls(text: str) -> tuple[set[str], bool]:
    """(the reusables of the six this workflow file calls, whether it is a
    shadow caller). Raises ValueError when the file is not YAML."""
    import yaml

    try:
        doc = yaml.safe_load(text)
    except yaml.YAMLError as err:
        raise ValueError(str(err)) from err
    jobs = doc.get("jobs") if isinstance(doc, dict) else None
    calls, shadow = set(), False
    for job in (jobs.values() if isinstance(jobs, dict) else ()):
        if not isinstance(job, dict) or not isinstance(job.get("uses"), str):
            continue
        uses = _USES.match(job["uses"].strip())
        if not uses or uses["file"] not in CENSUS_WORKFLOWS:
            continue
        calls.add(uses["file"])
        given = job.get("with")
        if isinstance(given, dict) and "shadow" in given and given["shadow"] is not False:
            shadow = True
    return calls, shadow


@dataclass
class Callers:
    repo: str
    live: dict[str, list[str]] = field(
        default_factory=lambda: {w: [] for w in CENSUS_WORKFLOWS})
    shadow: list[str] = field(default_factory=list)
    #: caller file -> the reusables it calls
    files: dict[str, frozenset] = field(default_factory=dict)


def discover(gh: str, repo: str, unresolved: list[str]) -> Callers:
    """The callers of the six in `repo`'s own `.github/workflows/`."""
    found = Callers(repo)
    base = f"repos/{repo}/contents/.github/workflows"
    listing = _gh_json(gh, ["api", base])
    if not isinstance(listing, list):
        unresolved.append(f"{repo}: its .github/workflows cannot be read")
        return found
    names = sorted(e["name"] for e in listing
                   if isinstance(e, dict) and e.get("type", "file") == "file"
                   and isinstance(e.get("name"), str)
                   and e["name"].endswith((".yml", ".yaml")))
    for name in names:
        doc = _gh_json(gh, ["api", f"{base}/{name}"])
        try:
            text = base64.b64decode(doc["content"]).decode("utf-8")
            calls, shadow = workflow_calls(text)
        except (TypeError, KeyError, ValueError):
            unresolved.append(f"{repo}/.github/workflows/{name}: cannot be read")
            continue
        if not calls:
            continue
        if shadow:
            found.shadow.append(name)
            continue
        found.files[name] = frozenset(calls)
        for reusable in calls:
            found.live[reusable].append(name)
    if not found.files:
        unresolved.append(f"{repo}: no workflow file calls any of "
                          f"{', '.join(CENSUS_WORKFLOWS)}")
    return found


# ----- listing and reading the runs ---------------------------------------

def _zone():
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(effort_sweep.TIMEZONE)
    except Exception:  # a host with no tz database: Pacific standard time
        from datetime import timezone

        return timezone(timedelta(hours=-8))


def day_range(day: date) -> str:
    """One Pacific day as GitHub's `created` range: its two instants, offset
    included, so a run is listed under the day the sweep's calendar puts it."""
    zone = _zone()
    start = datetime.combine(day, time(0, 0, 0), zone).isoformat()
    end = datetime.combine(day, time(23, 59, 59), zone).isoformat()
    return f"{start}..{end}"


def list_runs(gh: str, repo: str, file: str, day: date,
              unresolved: list[str]) -> list[dict]:
    created = quote(day_range(day), safe=":.-")
    runs, page, total = [], 1, 0
    while True:
        doc = _gh_json(gh, ["api", f"repos/{repo}/actions/workflows/{file}/runs"
                                   f"?created={created}&per_page={PER_PAGE}&page={page}"])
        if not isinstance(doc, dict):
            unresolved.append(f"{repo} {file} {day}: its runs cannot be listed")
            return runs
        batch = [r for r in doc.get("workflow_runs") or [] if isinstance(r, dict)]
        runs += batch
        total = doc.get("total_count") if isinstance(doc.get("total_count"), int) else 0
        if len(batch) < PER_PAGE or len(runs) >= max(total, RUN_LIST_CAP):
            break
        page += 1
    if max(total, len(runs)) >= RUN_LIST_CAP:
        unresolved.append(f"{repo} {file} {day}: GitHub answered {RUN_LIST_CAP} runs, "
                          "the most a created-filtered list gives — not read as complete")
    return runs


def read_run(gh: str, repo: str, run: dict) -> LogReading | None:
    """Every attempt's log, read and added; None when one cannot be read."""
    rid = str(run.get("id"))
    attempts = run.get("run_attempt") if isinstance(run.get("run_attempt"), int) else 1
    argvs = ([["run", "view", rid, "--repo", repo, "--log"]] if attempts <= 1 else
             [["run", "view", rid, "--repo", repo, "--log", "--attempt", str(n)]
              for n in range(1, attempts + 1)])
    reading = LogReading()
    for argv in argvs:
        text = _gh(gh, argv)
        if text is None:
            return None
        reading.add(read_log(text))
    return reading


@dataclass
class Run:
    repo: str
    run_id: str
    day: date
    reusables: frozenset
    lines: list[SweepLine]
    cost: Decimal | None

    def cohorts_for(self, card: str) -> set[str]:
        return {line.cohort for line in self.lines if line.card == card}


def _pacific_day(created: str) -> date | None:
    try:
        when = datetime.fromisoformat(created.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return None
    if when.tzinfo is None:
        return None
    return effort_sweep.today(when)


# ----- the census ---------------------------------------------------------

@dataclass
class CohortFigures:
    cohort: str
    arm: str
    level: str
    cards: int
    finished: int
    cohort_cost: Decimal
    card_cost: Decimal
    known: int
    fix_runs: int
    after_until: int
    cost_unknown: int


@dataclass
class Census:
    start: str
    until: str
    runs_read: int = 0
    cards: int = 0
    unresolved: list[str] = field(default_factory=list)
    cost_unknown: int = 0
    medic_only: int = 0
    first_open: date | None = None
    cohorts: list[CohortFigures] = field(default_factory=list)
    callers: list[Callers] = field(default_factory=list)


def load_repos(path: Path | None = None) -> list[str]:
    """Every `owner/repo` the routing snapshot names, sorted, once each."""
    path = Path(path if path is not None else REPO_MAP_PATH)
    try:
        repo_map = json.loads(path.read_text())
    except (OSError, ValueError) as err:
        raise CensusError(f"cannot read the repo map {path}: {err}") from err
    if not isinstance(repo_map, dict):
        raise CensusError(f"the repo map {path} is not a JSON object")
    return sorted({v for v in repo_map.values() if isinstance(v, str) and "/" in v})


def linear_state(card: str) -> str:
    """The card's state name, through `linear_ops.py state-of`."""
    try:
        done = subprocess.run([sys.executable, str(LINEAR_OPS), "state-of", card],
                              capture_output=True, text=True, timeout=GH_TIMEOUT)
    except (OSError, subprocess.SubprocessError) as err:
        raise CensusError(f"cannot read the state of {card}: {err}") from err
    lines = [line for line in done.stdout.splitlines() if line.strip()]
    if done.returncode != 0 or not lines:
        why = (done.stderr.strip().splitlines() or ["no state printed"])[-1]
        raise CensusError(f"cannot read the state of {card} through linear_ops.py "
                          f"state-of: {why}")
    return lines[-1].strip()


def window(start: str | None, until: str | None) -> tuple[str, str]:
    """The window: the two dates given, or the declaration's."""
    if start is None and until is None:
        try:
            declaration = effort_sweep.load()
        except effort_sweep.DeclarationError as err:
            raise CensusError(str(err)) from err
        if declaration is None:
            raise CensusError("no effort-sweep declaration to read the window from — "
                              "give --from YYYY-MM-DD --until YYYY-MM-DD")
        start, until = declaration["from"], declaration["until"]
    try:
        if date.fromisoformat(start) > date.fromisoformat(until):
            raise CensusError(f"--from {start} is after --until {until}")
    except (TypeError, ValueError) as err:
        raise CensusError(f"the window {start}..{until} is not two YYYY-MM-DD dates") from err
    return start, until


def count(start: str, until: str, *, gh: str = "gh", repos: list[str] | None = None,
          state_of=None, today_: date | None = None, err=None) -> Census:
    err = err or sys.stderr
    state_of = state_of or linear_state
    repos = load_repos() if repos is None else repos
    first, last = date.fromisoformat(start), date.fromisoformat(until)
    census_day = today_ or effort_sweep.today()
    days = [first + timedelta(days=n) for n in range((census_day - first).days + 1)]
    result = Census(start, until)

    runs: list[Run] = []
    for repo in repos:
        callers = discover(gh, repo, result.unresolved)
        result.callers.append(callers)
        seen: set[str] = set()
        for file, reusables in sorted(callers.files.items()):
            for day in days:
                for listed in list_runs(gh, repo, file, day, result.unresolved):
                    rid = str(listed.get("id"))
                    if rid in seen:
                        continue
                    seen.add(rid)
                    created = _pacific_day(listed.get("created_at"))
                    if created is None:
                        result.unresolved.append(
                            f"{repo} run {rid}: its creation time cannot be read")
                        continue
                    reading = read_run(gh, repo, listed)
                    if reading is None:
                        result.unresolved.append(f"{repo} run {rid}: its log cannot be read")
                        continue
                    result.runs_read += 1
                    if not reading.lines:
                        continue
                    run = Run(repo, rid, created, reusables, reading.lines, reading.cost())
                    result.cost_unknown += run.cost is None
                    runs.append(run)

    card_runs: dict[str, list[Run]] = {}
    opens: dict[str, list[tuple[Run, SweepLine]]] = {}
    for run in runs:
        for card in sorted({line.card for line in run.lines}):
            card_runs.setdefault(card, []).append(run)
        for line in run.lines:
            if line.window == "open":
                opens.setdefault(line.card, []).append((run, line))
    open_days = [run.day for pairs in opens.values() for run, _ in pairs]
    result.first_open = min(open_days) if open_days else None

    medic_only = {card for card, pairs in opens.items()
                  if not any(run.reusables - {MEDIC_WORKFLOW} for run, _ in pairs)}
    result.medic_only = len(medic_only)

    members: dict[tuple[str, str], set[str]] = {}
    levels: dict[tuple[str, str], set[str]] = {}
    for card, pairs in opens.items():
        if card in medic_only:
            continue
        for _, line in pairs:
            if line.cohort in COHORTS and line.arm in ARMS:
                members.setdefault((line.cohort, line.arm), set()).add(card)
                levels.setdefault((line.cohort, line.arm), set()).add(line.level)
    in_cohort = set().union(*members.values()) if members else set()
    result.cards = len(in_cohort)
    states = {card: state_of(card) for card in sorted(in_cohort)}

    def card_cost(card: str) -> Decimal | None:
        costs = [run.cost for run in card_runs[card]]
        return None if any(c is None for c in costs) else sum(costs, Decimal(0))

    for cohort in COHORTS:
        for arm_ in ARMS:
            cards = members.get((cohort, arm_), set())
            finished = sorted(c for c in cards if states.get(c) == FINISHED)
            known = [c for c in finished if card_cost(c) is not None]
            ours = [(c, run) for c in finished for run in card_runs[c]
                    if cohort in run.cohorts_for(c)]
            result.cohorts.append(CohortFigures(
                cohort=cohort, arm=arm_,
                level=",".join(sorted(levels.get((cohort, arm_), ()))) or "none",
                cards=len(cards), finished=len(finished),
                cohort_cost=sum((run.cost for c, run in ours if c in known), Decimal(0)),
                card_cost=sum((card_cost(c) for c in known), Decimal(0)),
                known=len(known),
                fix_runs=sum(FIX_WORKFLOW in run.reusables
                             for c in finished for run in card_runs[c]),
                after_until=sum(run.day > last for _, run in ours),
                cost_unknown=len(finished) - len(known)))

    for item in result.unresolved:
        print(f"{CENSUS_TAG} unresolved {item}", file=err)
    return result


# ----- printing -----------------------------------------------------------

def _money(total: Decimal, n: int) -> str:
    return "n/a" if not n else "$" + str((total / n).quantize(_CENT, ROUND_HALF_UP))


def _ratio(k: int, n: int) -> str:
    return "n/a" if not n else str((Decimal(k) / n).quantize(_CENT, ROUND_HALF_UP))


def _pct(k: int, n: int) -> str:
    if not n:
        return "n/a"
    return str((Decimal(k) * 100 / n).quantize(Decimal("0.1"), ROUND_HALF_UP)) + "%"


def summary_line(c: Census) -> str:
    first = c.first_open.isoformat() if c.first_open else "none"
    return (f"{CENSUS_TAG} window {c.start}..{c.until} · runs read {c.runs_read} · "
            f"cards {c.cards} · unresolved {len(c.unresolved)} · "
            f"cost unknown {c.cost_unknown} · medic only {c.medic_only} · "
            f"first open line {first} · model tokens spent by the census 0")


def cohort_line(f: CohortFigures) -> str:
    return (f"{COHORT_TAG} {f.cohort} arm={f.arm} level={f.level} cards={f.cards} "
            f"finished={f.finished} finish_rate={_pct(f.finished, f.cards)} "
            f"cohort_cost_per_finished={_money(f.cohort_cost, f.known)} "
            f"card_cost_per_finished={_money(f.card_cost, f.known)} "
            f"fix_runs_per_finished={_ratio(f.fix_runs, f.finished)} "
            f"runs_after_until={f.after_until} cost_unknown={f.cost_unknown}")


def callers_line(c: Callers) -> str:
    def files(names) -> str:
        return ",".join(sorted(names)) or "none"

    fields = " ".join(f"{w}={files(c.live[w])}" for w in CENSUS_WORKFLOWS)
    return f"{CALLERS_TAG} {c.repo} {fields} shadow={files(c.shadow)}"


def render(c: Census) -> list[str]:
    return ([summary_line(c)] + [cohort_line(f) for f in c.cohorts]
            + [callers_line(x) for x in c.callers])


# ----- command line -------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    c = sub.add_parser("count", help="count the sweep's cost per finished card")
    c.add_argument("--gh", default="gh",
                   help="the gh executable to read GitHub with (default: gh on PATH)")
    c.add_argument("--from", dest="start", metavar="YYYY-MM-DD",
                   help="the window's first day (with --until; default: the declaration's)")
    c.add_argument("--until", metavar="YYYY-MM-DD",
                   help="the window's last day (with --from)")
    return parser


def main(argv=None, state_of=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if (args.start is None) != (args.until is None):
        parser.error("--from and --until go together")
    try:
        start, until = window(args.start, args.until)
        result = count(start, until, gh=args.gh, repos=load_repos(), state_of=state_of)
    except CensusError as err:
        print(f"{CENSUS_TAG} {err}", file=sys.stderr)
        return 2
    for line in render(result):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
