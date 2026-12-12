#!/usr/bin/env python3
"""One catalog of the pipeline's switches, and one reader of a switch's off-reason (DRE-6434).

A pipeline switch is a repository variable a reusable workflow reads from
`vars.*` and treats as live only when it is exactly `true`. Before this card a
switch that was off carried no reason, so nothing could say when the reason
was over. `config/switches.json` is the list of switches as data, and this
module reads a switch's declared off-reason and composes the one line every
reader prints. The sweep's `Read the switches` step runs it (DRE-6436), and
when a reason clears it posts the receipt and raises the alarm (DRE-6437,
DRE-7455). The read never sets a variable: turning a switch on is a person's
act, with one exception — `switch_reason.py arm` (DRE-9720), below, which turns
on a switch whose row carries an `arm` block after its counted clean shadow runs.

## The contract (identical in every sibling card)

The companion variable of a switch `<SWITCH>` is `<SWITCH>_OFF_UNTIL`
(`companion`). A switch is on when its own variable is exactly `true`
(`is_on`); every other value, absent included, is off. The companion's value
names the cards the switch waits on — `DRE-<n>` ids separated by commas or
spaces, free text around them kept verbatim (`parse_reason`).

`off_line(name, env)` is exactly one of:

    <SWITCH> is on
    <SWITCH> is on — its off-reason is stale, delete <SWITCH>_OFF_UNTIL
    <SWITCH> is off — no reason given
    <SWITCH> is off — until DRE-A, DRE-B land
    <SWITCH> is off — its reason names no card: <text>

`reading(name, env, states, now)` adds the cards' Linear states: a reason is
cleared only when every named card is in `prose_blockers.TERMINAL`, and a card
with no state is `unread`, never terminal.

## The sweep's read (DRE-6436)

    python3 scripts/switch_reason.py

prints `switches: <reading line>` for every row of the catalog, in its order,
then the `linear-budget:` trailer and, last, the step's closing
`github-calls-per-token:` line (DRE-9509) — the sweep's `Read the switches`
step runs it on every full pass. A switch's cards are read in ONE request (`read_states`),
and in none when the switch is on or its companion names no card. That request
asks the read door first (DRE-9309), and Linear only through the door's copy,
`door_reads.linear_cards`, when the door cannot answer. A read that fails —
and a `linear-hold`, which asks Linear nothing — leaves every card of that
switch `unread`, so its reason never reads as cleared, and the pass still
exits 0.

## The receipt and the alarm (DRE-6437)

When a switch is off and every card its companion names is terminal, the pass
reads the thread of the FIRST card named, in the order written. With no
receipt there it posts one, composed by `pipeline_act.receipt`:

    🔀 switch-cleared: <SWITCH> in <repo-slug> — its reason cleared at <PT time>: DRE-A Done, DRE-B Done. It may be turned on: gh variable set <SWITCH> --body true -R <owner/repo>

The once-key is a comment whose FIRST line opens `🔀 switch-cleared: <SWITCH>
in <repo-slug>`, so each repository posts its own and none repeats. A receipt
already standing is when the reason cleared: once it is `alarm_after_hours`
old (`config/switches.json`) and the switch is still off, the pass raises the
console alert `switch_off:<repo-slug>:<SWITCH>` (`notice_key`) at WARN through
`scripts/pipeline_notice.py` (DRE-7455), titled `Switch <SWITCH> in
<repo-slug> is still off after its reason cleared`. Every such pass raises it
again: the alert's one row per key is its dedupe, and a raise while it is open
is a repeat. The alarm is an operator step (DRE-6652): its body ends with the
step's two-item `## Acceptance criteria`, and when the door cannot take it
the client files the card this pass filed before (`alarm_fallback`) — in
Planning, carrying `agent:devops` and `no-code` beside its repo label
(`alarm_labels`). The receipt is written first and the alarm reads only the
receipt, so a pass that dies between the two loses nothing: the next one
finds the receipt and times the alarm from it. A switch that reads on
resolves its key, with no all-clear copy — a WARN never leaves the console.

No thread is read when the reason has not cleared, when `REPO` is unset, or
when the switch is on. A read, a post or a raise that fails is printed and the
pass still exits 0. The phase is dry — `would: post …`, `would: alarm …` and
`would: resolve …`, nothing written — when `GITHUB_ACTIONS` is not `true` or
`--dry-run` is passed.

## The arm (DRE-9720)

    python3 scripts/switch_reason.py arm [--root DIR] [--dry-run]

A new capability ships in shadow (epic DRE-9716), and the sweep turns its
switch on after a counted number of clean shadow runs. A row may carry
`"arm": {"clean_runs": <n>, "runs_of": ["<workflow file>", ...]}`; `load`
refuses one with a missing or non-positive `clean_runs`, an empty `runs_of`,
or on a switch `config/operator-do.json`'s `never` list names. A row may
instead carry `"go": "ceo"` (DRE-10080): only the CEO's go turns that switch
on, so `load` refuses an `arm` block on a row carrying `"go": "ceo"`, naming
the switch, and a catalog handed past `load` still arms no such row — it
prints `switch-arm: <SWITCH> in <repo-slug> — not armed: only the CEO's go
turns it on` and reads nothing. For each other row with an `arm` block, in
this order:

1. **The workflow test.** A switch none of whose `runs_of` files is under
   DIR's `.github/workflows/` (the caller's checkout, the working directory by
   default) reads nothing and prints
   `switch-arm: <SWITCH> in <repo-slug> — skipped: no runs_of workflow in this repository`.
2. **Armable.** Its variable, read fresh with `gh variable get` on
   `GH_TOKEN`, is unset, empty or exactly `shadow`; its companion names no
   card that is not terminal, read with `read_states` and through no other
   Linear read; and `REPO` is set. `false`, or anything else, is a person's
   hard off and is never armed.
3. **The grant.** `operator_do.grants([REPO])` must hold
   `actions_variables=write`.
4. **The count.** The newest completed runs of each present `runs_of` file
   on the default branch, at most `clean_runs * 3`, are walked newest first
   on `GH_RUNS_TOKEN`: a `cancelled` run and a run logging
   `shadow-run: <SWITCH> clean would-write=0` are skipped; a run logging
   `clean would-write=<n>`, `n` >= 1, counts (anything after it is ignored);
   any other conclusion than `success`, a `refused` line or no
   `shadow-run: <SWITCH>` line ends the walk. A run list or log that cannot
   be read prints `not armed: the runs of <file> could not be read (<why>)`.

At `clean_runs` it runs `gh variable set <SWITCH> --body true -R <REPO>` and
prints `switch-arm: armed <SWITCH> in <repo-slug> after <n> clean shadow runs
— runs <id>, …`; short of it, `<n> of <clean_runs> clean shadow runs`. Every
failure is a `not armed:` line and the command exits 0. It is dry —
`switch-arm: would arm …` — under `--dry-run` or when `GITHUB_ACTIONS` is not
`true`. It runs in `reconcile.yml`'s `arm` job, which holds no model
credential, and never in the `sweep` job.

## The check

    python3 scripts/switch_reason.py check [--root DIR]

holds the catalog to the tree at DIR (this repository by default). The reads
are DISCOVERED, never listed: every `vars.<NAME>_LIVE` under
`.github/workflows/`, outside a YAML comment, attributed to the step whose
`name` encloses it. A read with no row fails by its name, and a row whose
`reader` does not read `vars.<name>` inside its `step` fails by the row's.

Import-safe and pure: no I/O at import, and every function but `load`,
`discover`, `problems` and `main` reads only its arguments; `read_states`
reaches the read door through `door_reads`, imported when it runs, and Linear
only through the `gql` it is handed, and the receipt phase only
through the `linear` and the `notices` it is handed.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Mapping, NamedTuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gh_calls  # noqa: E402 — the step's GitHub-call count (DRE-9509)
gh_calls.install_for_main()
import pipeline_act  # noqa: E402 — import-safe: no I/O at import
import pipeline_notice  # noqa: E402 — import-safe: no I/O at import (DRE-7455)
import prose_blockers  # noqa: E402 — import-safe: no I/O at import

_HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(_HERE)
CATALOG = os.path.join("config", "switches.json")
WORKFLOWS = os.path.join(".github", "workflows")

# --------------------------------------------------------------------------- #
# the contract                                                                 #
# --------------------------------------------------------------------------- #

COMPANION_SUFFIX = "_OFF_UNTIL"
ON_VALUE = "true"
UNREAD = "unread"
CATALOG_VERSION = 1
ROW_FIELDS = ("name", "reader", "step", "means")

#: A card id the companion may name. Bounded both sides, so `XDRE-12` and
#: `DRE-12a` are free text rather than a card.
_CARD = re.compile(r"(?<![A-Za-z0-9-])DRE-\d+(?![A-Za-z0-9])")


class Reason(NamedTuple):
    text: str
    cards: tuple


class Reading(NamedTuple):
    line: str
    off: bool
    cleared: bool
    cards: tuple
    unread: tuple


def companion(name: str) -> str:
    """The variable that carries `name`'s off-reason."""
    return f"{name}{COMPANION_SUFFIX}"


def is_on(name: str, env: Mapping) -> bool:
    """True only when the switch's own variable is exactly `true`."""
    return env.get(name) == ON_VALUE


def parse_reason(value: str | None) -> Reason | None:
    """The companion's text and the card ids it names, in the order written,
    duplicates dropped; None for an empty or unset value."""
    text = (value or "").strip()
    if not text:
        return None
    return Reason(text, tuple(dict.fromkeys(_CARD.findall(text))))


def off_line(name: str, env: Mapping) -> str:
    """The line for `name` with no card states — one of the five contract forms."""
    reason = parse_reason(env.get(companion(name)))
    if is_on(name, env):
        if reason is None:
            return f"{name} is on"
        return f"{name} is on — its off-reason is stale, delete {companion(name)}"
    if reason is None:
        return f"{name} is off — no reason given"
    if not reason.cards:
        return f"{name} is off — its reason names no card: {reason.text}"
    return f"{name} is off — until {', '.join(reason.cards)} land"


def reading(name: str, env: Mapping, states: Mapping | None, now) -> Reading:
    """The line for `name` with each named card's Linear state.

    `states` maps a card id to its state name; a missing id, or one mapped to
    nothing, is unread. `now` is the moment every reader of one pass shares;
    the line itself carries no time.
    """
    states = states or {}
    line = off_line(name, env)
    reason = parse_reason(env.get(companion(name)))
    cards = reason.cards if reason else ()
    unread = tuple(card for card in cards if not states.get(card))
    off = not is_on(name, env)
    if not off or not cards:
        return Reading(line, off, False, cards, unread)
    named = ", ".join(f"{card} {states.get(card) or UNREAD}" for card in cards)
    cleared = not unread and all(states[card] in prose_blockers.TERMINAL
                                 for card in cards)
    if cleared:
        line = (f"{name} is off — its reason cleared: {named}; "
                "the switch may be turned on")
    else:
        line = f"{line}: {named}"
    return Reading(line, off, cleared, cards, unread)


# --------------------------------------------------------------------------- #
# the catalog                                                                  #
# --------------------------------------------------------------------------- #


def _raw(path: str | None = None) -> dict:
    with open(path or os.path.join(ROOT, CATALOG), encoding="utf-8") as handle:
        return json.load(handle)


def load(path: str | None = None) -> dict:
    """The catalog, from `config/switches.json` unless `path` names another.

    Refuses (`ValueError`) a catalog with a bad `arm` block (`arm_problems`).
    """
    doc = _raw(path)
    found = arm_problems(doc)
    if found:
        raise ValueError(f"{CATALOG}: " + "; ".join(found))
    return doc


OPERATOR_DO = os.path.join("config", "operator-do.json")
ARM_FIELDS = ("clean_runs", "runs_of")
#: A row's `go` that only the CEO's word turns on (DRE-10080): `load` refuses
#: an `arm` block beside it, and the arm never turns such a row on.
CEO_GO = "ceo"


def never() -> tuple:
    """The switches no machine may set: `config/operator-do.json`'s `never`."""
    with open(os.path.join(ROOT, OPERATOR_DO), encoding="utf-8") as handle:
        return tuple(json.load(handle).get("never") or ())


def arm_problems(doc: dict, forbidden=None) -> list:
    """Everything wrong with the catalog's `arm` blocks (DRE-9720)."""
    forbidden = never() if forbidden is None else forbidden
    found = []
    for index, row in enumerate(doc.get("switches") or []):
        if not isinstance(row, dict) or "arm" not in row:
            continue
        name = row.get("name") or f"row {index}"
        arm = row["arm"]
        if not isinstance(arm, dict):
            found.append(f"{name}: its arm is {arm!r}, not an object with "
                         f"{' and '.join(ARM_FIELDS)}")
            continue
        runs = arm.get("clean_runs")
        if isinstance(runs, bool) or not isinstance(runs, int) or runs <= 0:
            found.append(f"{name}: its arm's clean_runs is {runs!r}, not a "
                         "positive whole number")
        files = arm.get("runs_of")
        if (not isinstance(files, list) or not files
                or not all(isinstance(f, str) and f.strip() and "/" not in f
                           for f in files)):
            found.append(f"{name}: its arm's runs_of is {files!r}, not a "
                         "non-empty list of workflow file names")
        if name in forbidden:
            found.append(f"{name}: an arm on a switch {OPERATOR_DO}'s never "
                         "list names — no machine turns it on")
        if row.get("go") == CEO_GO:
            found.append(f"{name}: an arm on a row carrying \"go\": \"ceo\" — "
                         "only the CEO's go turns it on, never the arm")
    return found


class Read(NamedTuple):
    name: str
    file: str
    line: int
    step: str | None


_READ = re.compile(r"\bvars\.([A-Z][A-Z0-9_]*_LIVE)\b")
_ITEM = re.compile(r"^(?P<indent>\s*)-\s")
_STEP_NAME = re.compile(r"^(?P<indent>\s*)-\s+name:\s*(?P<name>\S.*?)\s*$")
_NAME_KEY = re.compile(r"^(?P<indent>\s*)name:\s*(?P<name>\S.*?)\s*$")


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip())


def _step_name(raw: str) -> str:
    raw = raw.strip()
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "\"'":
        return raw[1:-1]
    return raw.split(" #", 1)[0].rstrip()


def _reads(rel: str, text: str) -> list:
    """Every switch read in one workflow's text, each with its enclosing step.

    A step opens at a list item; its `name` is the item's own `- name:` or a
    `name:` key two columns in. It closes at the next item at its column or at
    any line left of that column — a job key, the next job.
    """
    found = []
    step, column = None, None
    for number, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = _indent(line)
        item = _ITEM.match(line)
        if column is not None and (indent < column or (item and indent == column)):
            step, column = None, None
        if item and column is None:
            column = indent
            named = _STEP_NAME.match(line)
            step = _step_name(named.group("name")) if named else None
        elif column is not None and step is None:
            key = _NAME_KEY.match(line)
            if key and len(key.group("indent")) == column + 2:
                step = _step_name(key.group("name"))
        code = line.split(" #", 1)[0]
        for name in _READ.findall(code):
            found.append(Read(name, rel, number, step))
    return found


def discover(root: str | None = None) -> list:
    """Every `vars.<NAME>_LIVE` read under `<root>/.github/workflows/`."""
    base = Path(root or ROOT)
    found = []
    for path in sorted((base / WORKFLOWS).rglob("*")):
        if path.suffix not in (".yml", ".yaml") or not path.is_file():
            continue
        rel = path.relative_to(base).as_posix()
        found += _reads(rel, path.read_text(encoding="utf-8"))
    return found


def _header_problems(doc: dict) -> list:
    found = []
    if not str(doc.get("_readme") or "").strip():
        found.append("the catalog carries no _readme")
    if doc.get("version") != CATALOG_VERSION:
        found.append(f"the catalog's version is {doc.get('version')!r}, "
                     f"not {CATALOG_VERSION}")
    if doc.get("companion_suffix") != COMPANION_SUFFIX:
        found.append(f"the catalog's companion_suffix is "
                     f"{doc.get('companion_suffix')!r}; the contract fixes "
                     f"{COMPANION_SUFFIX!r}")
    hours = doc.get("alarm_after_hours")
    if isinstance(hours, bool) or not isinstance(hours, (int, float)) or hours <= 0:
        found.append(f"the catalog's alarm_after_hours is {hours!r}, "
                     "not a positive number of hours")
    return found


def problems(doc: dict | None = None, root: str | None = None) -> list:
    """Everything wrong with the catalog against the tree at `root`."""
    root = root or ROOT
    doc = doc if doc is not None else _raw(os.path.join(root, CATALOG))
    found = _header_problems(doc) + arm_problems(doc)
    reads = discover(root)
    rows = doc.get("switches") or []
    names = [row.get("name") for row in rows]
    for index, row in enumerate(rows):
        name = row.get("name") or f"row {index}"
        missing = [field for field in ROW_FIELDS if not str(row.get(field) or "").strip()]
        if missing:
            found.append(f"{name} names no {', no '.join(missing)}")
        if row.get("name") and names.count(row["name"]) > 1 and names.index(row["name"]) == index:
            found.append(f"{name} has more than one row in {CATALOG}")
        if missing:
            continue
        if not any(r.name == row["name"] and r.file == row["reader"]
                   and r.step == row["step"] for r in reads):
            found.append(f"{name}: {row['reader']} reads no vars.{row['name']} "
                         f"inside the step {row['step']!r} — a row whose read "
                         "is gone has outlived its switch, and a moved read "
                         "moves its row")
    for read in reads:
        if read.name not in names:
            step = repr(read.step) if read.step else "outside any step"
            found.append(f"{read.name} is read at {read.file}:{read.line} "
                         f"(step {step}) and has no row in {CATALOG} — add one: "
                         "its reader, its step and what it means")
    return found


# --------------------------------------------------------------------------- #
# the sweep's read                                                             #
# --------------------------------------------------------------------------- #

PREFIX = "switches:"

def read_states(cards, *, gql) -> dict:
    """Each named card's state name, keyed by id, in ONE request.

    Read through the read door first, at the board's max-age (DRE-9309), and
    from its Linear copy, `door_reads.linear_cards`, through the `gql` handed
    here, when the door cannot answer. No cards is no request. A card neither
    answers for is absent, which `reading` prints as unread. A refusal raises
    — `gql`'s own exception — and so does a `linear-hold`, after its one
    `read-door: skipped` line, with no Linear read: the switch reads unread.
    """
    import bureau_read  # noqa: PLC0415 — the imports stay off the pure path
    import door_reads  # noqa: PLC0415

    cards = tuple(cards)
    if not cards:
        return {}
    try:
        nodes = door_reads.cards(cards, max_age=bureau_read.BOARD_MAX_AGE, comments=1,
                                 lops=SimpleNamespace(gql=gql))
    except bureau_read.ReadUnknown as held:
        bureau_read.note_skip(f"{PREFIX} the read of {', '.join(cards)}", held.reason)
        raise
    states = {}
    for node in nodes:
        ident = node.get("identifier")
        if ident in cards:
            states[ident] = (node.get("state") or {}).get("name")
    return states


def _one_line(text: str) -> str:
    return " ".join(str(text).split())


def read_switches(env: Mapping, *, gql, now, catalog: dict | None = None,
                  linear=None, live: bool = False, notices=None) -> list:
    """The `switches:` line of every catalog switch, in the catalog's order.

    Handed a `linear`, a switch whose reason cleared also gets the receipt
    phase's lines, right after its own (`receipt_phase`). Handed `notices`, a
    switch that reads on resolves its alarm (`resolve_phase`).
    """
    doc = catalog if catalog is not None else load()
    lines = []
    for row in doc.get("switches") or []:
        name = row["name"]
        if notices is not None and is_on(name, env):
            lines += resolve_phase(name, env, notices=notices, live=live)
        reason = parse_reason(env.get(companion(name)))
        states, error = {}, None
        if not is_on(name, env) and reason and reason.cards:
            try:
                states = read_states(reason.cards, gql=gql)
            except Exception as exc:  # noqa: BLE001 — every refusal is unread
                states, error = {}, exc
        read = reading(name, env, states, now)
        line = read.line
        if error is not None:
            line = f"{line} — the read failed: {_one_line(error) or type(error).__name__}"
        lines.append(f"{PREFIX} {line}")
        if linear is not None and read.cleared:
            lines += receipt_phase(name, read, states, env, linear=linear, now=now,
                                   hours=doc.get("alarm_after_hours"), live=live,
                                   notices=notices)
    return lines


# --------------------------------------------------------------------------- #
# the receipt and the alarm (DRE-6437)                                         #
# --------------------------------------------------------------------------- #

RECEIPT_ICON = "🔀"
WOULD = "would:"


def _pt(moment: datetime) -> str:
    """`2026-10-09 05:00 PT` — every time a person reads is Pacific."""
    try:
        from zoneinfo import ZoneInfo  # noqa: PLC0415

        local = moment.astimezone(ZoneInfo("America/Los_Angeles"))
        return local.strftime("%Y-%m-%d %H:%M PT")
    except Exception:  # noqa: BLE001 — no tz database: say UTC, never a wrong PT
        return moment.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def receipt_key(name: str, slug: str) -> str:
    """What the first line of `name`'s receipt in `slug` opens with."""
    return f"{RECEIPT_ICON} switch-cleared: {name} in {slug}"


def receipt_line(name: str, slug: str, repo: str, states: Mapping, cards, now) -> str:
    """The receipt's first line — its once-key, the cards, and the command."""
    named = ", ".join(f"{card} {states[card]}" for card in cards)
    return (f"{receipt_key(name, slug)} — its reason cleared at {_pt(now)}: "
            f"{named}. It may be turned on: gh variable set {name} --body true "
            f"-R {repo}")


def alarm_title(name: str, slug: str) -> str:
    return f"Switch {name} in {slug} is still off after its reason cleared"


def notice_key(slug: str, name: str) -> str:
    """The alarm's console alert (DRE-7455): `switch_off:<repo>:<SWITCH>`,
    `<repo>` the repository's slug — its name, lowercased, without its owner."""
    return f"switch_off:{slug}:{name}"


def _slug(env: Mapping) -> str:
    """This run's repository slug: `REPO_SLUG`, or `REPO` without its owner."""
    repo = (env.get("REPO") or "").strip()
    return (env.get("REPO_SLUG") or "").strip() or repo.rsplit("/", 1)[-1].lower()


def standing_receipt(thread, name: str, slug: str) -> dict | None:
    """The oldest comment whose FIRST line opens `name`'s key in `slug`.

    The key ends where the slug ends: `agent-bureau-console` is another
    repository, and a comment quoting a receipt below its own first line is
    not one.
    """
    key = receipt_key(name, slug)
    for node in thread or ():
        first = (node.get("body") or "").split("\n", 1)[0].strip()
        if first == key or first.startswith(f"{key} "):
            return node
    return None


def _moment(stamp) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(stamp or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else None


def _hours(seconds: float) -> str:
    whole = int(seconds // 3600)
    return f"{whole} hour" if whole == 1 else f"{whole} hours"


#: The alarm's role label (DRE-6652). Its other label is
#: `linear_ops.NO_CODE_LABEL`, read through `alarm_labels`.
ALARM_ROLE = "agent:devops"


def alarm_labels() -> tuple:
    """The labels the alarm is filed with beside `repo:<slug>` (DRE-6652).

    The alarm is an operator step, so it carries `no-code`, which
    `config/routing-verdicts.json` reads as OPERATOR at precedence 1: Planning
    moves it to the operator's queue on the label and never asks a model. Never
    `needs-human` — that label is a hold with a writer registry
    (`scripts/hold.py`), and the alarm holds nothing.
    """
    import linear_ops  # noqa: PLC0415 — the import stays off the pure path

    return (ALARM_ROLE, linear_ops.NO_CODE_LABEL)


def alarm_fallback(name: str, slug: str) -> pipeline_notice.Fallback:
    """The card the alarm was filed as before the console door (DRE-7455),
    handed to the notice client to file when the door cannot take the alert:
    the same title, in Planning — `linear_ops.py create`'s default, where
    `no-code` routes it to the operator — with `repo:<slug>` and the two
    `alarm_labels`."""
    return pipeline_notice.Fallback(
        title=alarm_title(name, slug), lane="Planning",
        labels=(f"repo:{slug}", *alarm_labels()))


def alarm_body(name: str, slug: str, repo: str, states: Mapping, cards,
               first: str, posted: datetime, now) -> str:
    """The alarm card's body: the facts, the operator's step, and its checklist.

    A step, never a question (DRE-6652): a body that asks "if it should come
    on…" reads as a decision, and the planning classifier sent DRE-6636 to the
    CEO with no recommendation.
    """
    named = ", ".join(f"{card} {states[card]}" for card in cards)
    since = _hours((now - posted).total_seconds())
    reason = companion(name)
    return "\n".join([
        f"The switch `{name}` in {slug} is still off {since} after its reason "
        f"cleared. The sweep posted its receipt on {first} at {_pt(posted)}: "
        f"every card the switch waited on is terminal — {named}.",
        "",
        "This is an operator step. The sweep never sets the variable: turning "
        "a production behavior on is a person's act. Do one of these two, then "
        "close this card.",
        "",
        "**Turn the switch on** and delete its reason:",
        "",
        "```",
        f"gh variable set {name} --body true -R {repo}",
        f"gh variable delete {reason} -R {repo}",
        "```",
        "",
        "**Or give it a new reason** naming the cards it now waits on:",
        "",
        "```",
        f"gh variable set {reason} --body \"DRE-<n>\" -R {repo}",
        "```",
        "",
        "In both cases close this card — Done when the switch is on, Canceled "
        "when it has a new reason — with a comment saying which.",
        "",
        "Filed by the sweep's `Read the switches` step (scripts/switch_reason.py, "
        "DRE-6437); docs/switches.md describes it.",
        "",
        "## Acceptance criteria",
        "",
        f"- [ ] `{name}` on {repo} reads `true` and `{reason}` is deleted, or "
        f"`{reason}` names at least one open card.",
        "- [ ] This card is Canceled or Done, with a comment saying which.",
    ])


def resolve_phase(name: str, env: Mapping, *, notices, live: bool) -> list:
    """Resolve the alarm of a switch that reads on (DRE-7455): the writer
    closes its own alert, with no all-clear copy. The door answers `not-open`
    for a switch that never alarmed, and the client prints its own line."""
    if not (env.get("REPO") or "").strip():
        return []
    key = notice_key(_slug(env), name)
    if not live:
        return [f"{WOULD} resolve {key}"]
    try:
        notices.resolve_notice(key)
    except Exception as exc:  # noqa: BLE001 — reported, never fatal
        return [f"{PREFIX} {name} — the alarm {key} was not resolved: "
                f"{_one_line(exc) or type(exc).__name__}"]
    return []


def receipt_phase(name: str, read: Reading, states: Mapping, env: Mapping, *,
                  linear, now, hours, live: bool, notices=None) -> list:
    """The receipt, or the alarm, for one switch whose reason cleared.

    Every write is preceded by its read, and every failure is a line rather
    than an exception, so one switch's trouble never costs another its turn.
    """
    if not read.off or not read.cleared or not read.cards:
        return []
    repo = (env.get("REPO") or "").strip()
    if not repo:
        return [f"{PREFIX} {name} — no receipt read: REPO names no repository"]
    slug = _slug(env)
    first = read.cards[0]
    try:
        thread = linear.thread(first)
    except Exception as exc:  # noqa: BLE001 — a refused read posts nothing
        return [f"{PREFIX} {name} — {first}'s thread could not be read, so no "
                f"receipt was posted: {_one_line(exc) or type(exc).__name__}"]
    receipt = standing_receipt(thread, name, slug)
    if receipt is None:
        line = receipt_line(name, slug, repo, states, read.cards, now)
        if not live:
            return [f"{WOULD} post {first} — {line}"]
        body = pipeline_act.receipt("switch-reason-cleared", line)
        try:
            refused = linear.cmd_comment(first, body)
        except Exception as exc:  # noqa: BLE001 — reported, never fatal
            refused = _one_line(exc) or type(exc).__name__
        if refused:
            return [f"{PREFIX} {name} — the receipt was not posted on {first}: "
                    f"{_one_line(refused)}"]
        return [f"{PREFIX} {name} — receipt posted on {first}"]

    posted = _moment(receipt.get("createdAt"))
    if posted is None:
        return [f"{PREFIX} {name} — the receipt on {first} carries no readable "
                f"time ({receipt.get('createdAt')!r}), so no alarm is timed from it"]
    age = (now - posted).total_seconds()
    if isinstance(hours, bool) or not isinstance(hours, (int, float)) or hours <= 0:
        return [f"{PREFIX} {name} — the receipt already stands on {first}, and "
                f"{CATALOG} names no alarm_after_hours to time an alarm by"]
    if age < hours * 3600:
        return [f"{PREFIX} {name} — the receipt already stands on {first}, "
                f"posted {_pt(posted)}"]
    title = alarm_title(name, slug)
    body = alarm_body(name, slug, repo, states, read.cards, first, posted, now)
    if not live:
        return [f"{WOULD} alarm — {title}"]
    key = notice_key(slug, name)
    try:
        # Every pass past the bound raises again: the alert's one row per key
        # is the dedupe, and a raise while it is open is a repeat.
        outcome = (notices or pipeline_notice).raise_notice(
            key, severity="WARN", title=title, body=body,
            fallback=alarm_fallback(name, slug))
    except Exception as exc:  # noqa: BLE001 — reported, never fatal
        return [f"{PREFIX} {name} — still off {_hours(age)} after its reason "
                f"cleared, and the alarm {key} was not raised: "
                f"{_one_line(exc) or type(exc).__name__}"]
    return [f"{PREFIX} {name} — still off {_hours(age)} after its reason "
            f"cleared; the alarm {key}: {outcome}"]


class LinearWrites:
    """The receipt phase's one read and one write, through `linear_ops`. The
    alarm is a console alert raised through `pipeline_notice` (DRE-7455)."""

    def __init__(self, linear_ops):
        self._ops = linear_ops

    def thread(self, identifier: str):
        """The whole thread, oldest first, paged past the window (DRE-5850)."""
        nodes, _viewer = self._ops._thread_and_viewer(identifier, "body",
                                                      "createdAt", whole=True)
        return nodes

    def cmd_comment(self, identifier: str, body: str):
        return self._ops.cmd_comment(identifier, body)


def _read_pass(env: Mapping | None, gql, now, linear=None, dry: bool = False,
               notices=None, catalog: dict | None = None) -> int:
    """The sweep's read. A catalog `load()` refuses raises here, where
    `_arm_pass` prints one line instead: `switch_reason.py check` runs in the
    suite, so a bad `arm` block does not reach the default branch."""
    import linear_ops  # noqa: PLC0415 — the import stays off the pure path

    env = os.environ if env is None else env
    live = not dry and env.get("GITHUB_ACTIONS") == "true"
    try:
        for line in read_switches(env, gql=gql or linear_ops.gql,
                                  now=now or datetime.now(timezone.utc),
                                  catalog=catalog,
                                  linear=linear or LinearWrites(linear_ops),
                                  live=live, notices=notices or pipeline_notice):
            print(line, flush=True)
        return 0
    finally:
        print(linear_ops.budget_line(), flush=True)


# --------------------------------------------------------------------------- #
# the arm (DRE-9720)                                                           #
# --------------------------------------------------------------------------- #

ARM_PREFIX = "switch-arm:"
SHADOW_PREFIX = "shadow-run:"
#: The values an armable switch may hold: unset (None), empty, or `shadow`.
ARMABLE = ("", "shadow")
SUCCESS = "success"
CANCELLED = "cancelled"
REFUSED = "refused"
#: The grant the write needs, read with `operator_do.grants` (DRE-9719).
GRANT, GRANT_LEVEL = "actions_variables", "write"


class NotArmed(Exception):
    """One switch's pass stops: the message is what failed."""


def _gh(args, token: str):
    """`gh <args>` on `token`; a process that cannot start is a failed call."""
    env = {**os.environ, "GH_TOKEN": token or ""}
    try:
        return subprocess.run(["gh", *args], env=env, capture_output=True,
                              text=True, timeout=120)
    except (OSError, subprocess.SubprocessError) as exc:
        return SimpleNamespace(returncode=1, stdout="",
                               stderr=_one_line(exc) or type(exc).__name__)


def _first_error(done) -> str:
    """gh's first error line: stderr's first non-empty line, else stdout's."""
    for text in (done.stderr, done.stdout):
        for line in str(text or "").splitlines():
            if line.strip():
                return line.strip()
    return f"gh exited {done.returncode}"


def _why(exc: BaseException) -> str:
    return _one_line(exc) or type(exc).__name__


def shadow_reading(log: str, name: str):
    """What one run's log says of `name`: `REFUSED`, the clean line's
    `would-write` count, or None when it holds no `shadow-run: <name>` line.

    A `refused` line anywhere wins; otherwise the last clean line counts.
    Anything after `would-write=<n>` is ignored.
    """
    tag = rf"(?<![\w-]){re.escape(SHADOW_PREFIX)} {re.escape(name)} "
    clean = re.compile(tag + r"clean would-write=(\d+)(?:\s|$)")
    refused = re.compile(tag + REFUSED + r"(?:\s|$)")
    found = None
    for line in str(log or "").splitlines():
        if refused.search(line):
            return REFUSED
        match = clean.search(line)
        if match:
            found = int(match.group(1))
    return found


def _variable(gh, name: str, repo: str, token: str):
    """The variable's value, fresh; None when it is not set."""
    done = gh(["variable", "get", name, "-R", repo], token)
    if done.returncode == 0:
        return str(done.stdout or "").rstrip("\r\n")
    error = _first_error(done)
    if "not found" in str(done.stderr or "").lower():
        return None
    raise NotArmed(f"{name} could not be read ({error})")


def _default_branch(gh, repo: str, token: str, file: str) -> str:
    done = gh(["api", f"repos/{repo}", "--jq", ".default_branch"], token)
    branch = str(done.stdout or "").strip()
    if done.returncode != 0 or not branch:
        raise NotArmed(f"the runs of {file} could not be read ({_first_error(done)})")
    return branch


def count_clean(name: str, clean_runs: int, files, repo: str, *, gh, token: str) -> list:
    """The ids of the clean shadow runs counted, newest first, at most
    `clean_runs` of them; raises `NotArmed` on a list or a log it cannot read."""
    limit = clean_runs * 3
    branch = _default_branch(gh, repo, token, files[0])
    runs = []
    for file in files:
        done = gh(["run", "list", "-R", repo, "--workflow", file, "--branch", branch,
                   "--status", "completed", "--limit", str(limit),
                   "--json", "databaseId,conclusion,createdAt"], token)
        if done.returncode != 0:
            raise NotArmed(f"the runs of {file} could not be read ({_first_error(done)})")
        try:
            listed = json.loads(done.stdout or "[]")
        except ValueError:
            raise NotArmed(f"the runs of {file} could not be read (the run list "
                           "is not JSON)") from None
        runs += [(str(run.get("createdAt") or ""), run.get("databaseId"),
                  run.get("conclusion"), file)
                 for run in listed if isinstance(run, dict)][:limit]
    runs.sort(key=lambda run: run[0], reverse=True)
    counted = []
    for _created, ident, conclusion, file in runs[:limit]:
        if conclusion == CANCELLED:
            continue
        if conclusion != SUCCESS:
            break
        done = gh(["run", "view", str(ident), "--log", "-R", repo], token)
        if done.returncode != 0:
            raise NotArmed(f"the runs of {file} could not be read ({_first_error(done)})")
        said = shadow_reading(done.stdout, name)
        if said is None or said == REFUSED:
            break
        if said == 0:
            continue
        counted.append(ident)
        if len(counted) >= clean_runs:
            break
    return counted


def arm_switch(row: dict, env: Mapping, *, root, gh, gql, live: bool) -> str:
    """The one `switch-arm:` line for a row with an `arm` block — the workflow
    test, armable, the grant, the count, then the write, in that order."""
    name, arm = row["name"], row["arm"]
    slug = _slug(env) or "this repository"
    head = f"{ARM_PREFIX} {name} in {slug} —"
    if row.get("go") == CEO_GO:
        return f"{head} not armed: only the CEO's go turns it on"
    files = [file for file in arm["runs_of"]
             if (Path(root) / WORKFLOWS / file).is_file()]
    if not files:
        return f"{head} skipped: no runs_of workflow in this repository"
    repo = (env.get("REPO") or "").strip()
    if not repo:
        return f"{head} not armed: REPO names no repository"
    app = env.get("GH_TOKEN") or ""
    try:
        value = _variable(gh, name, repo, app)
        if value == ON_VALUE:
            return f"{head} already on — nothing to arm"
        if value is not None and value not in ARMABLE:
            return (f"{head} not armed: it reads {value!r}, a person's hard off "
                    "— only unset, empty or shadow is armable")
        reason = parse_reason(_variable(gh, companion(name), repo, app))
        if reason and reason.cards:
            try:
                states = read_states(reason.cards, gql=gql)
            except Exception as exc:  # noqa: BLE001 — a held read arms nothing
                return f"{head} not armed: the companion's cards could not be read ({_why(exc)})"
            waiting = [card for card in reason.cards
                       if states.get(card) not in prose_blockers.TERMINAL]
            if waiting:
                named = ", ".join(f"{card} {states.get(card) or UNREAD}" for card in waiting)
                return f"{head} not armed: {companion(name)} names cards not terminal: {named}"
        import operator_do  # noqa: PLC0415 — the import stays off the pure path

        held = operator_do.grants([repo]).get(repo)
        level = (held if isinstance(held, str)
                 else (held or {}).get(GRANT) or operator_do.NO_LEVEL)
        if level != GRANT_LEVEL:
            return f"{head} not armed: the bureau App holds {GRANT}={level}, needs {GRANT_LEVEL}"
        counted = count_clean(name, arm["clean_runs"], files, repo, gh=gh,
                              token=env.get("GH_RUNS_TOKEN") or "")
    except NotArmed as stop:
        return f"{head} not armed: {stop}"
    clean_runs = arm["clean_runs"]
    if len(counted) < clean_runs:
        return f"{head} {len(counted)} of {clean_runs} clean shadow runs"
    said = (f"{name} in {slug} after {len(counted)} clean shadow runs — runs "
            + ", ".join(str(ident) for ident in counted))
    if not live:
        return f"{ARM_PREFIX} would arm {said}"
    done = gh(["variable", "set", name, "--body", ON_VALUE, "-R", repo], app)
    if done.returncode != 0:
        return f"{head} not armed: the write of {name} failed ({_first_error(done)})"
    return f"{ARM_PREFIX} armed {said}"


def _arm_pass(env: Mapping | None, gql, *, root, gh=None, dry: bool = False,
              catalog: dict | None = None) -> int:
    """One line per row with an `arm` block, none when no row carries one, or
    one `nothing armed` line for a refused catalog; exits 0 whatever happened."""
    env = os.environ if env is None else env
    live = not dry and env.get("GITHUB_ACTIONS") == "true"
    try:
        doc = catalog if catalog is not None else load()
    except (OSError, ValueError) as exc:
        print(f"{ARM_PREFIX} nothing armed — the catalog was refused: {_why(exc)}", flush=True)
        return 0
    if gql is None:
        import linear_ops  # noqa: PLC0415 — the import stays off the pure path

        gql = linear_ops.gql
    for row in doc.get("switches") or []:
        if not isinstance(row, dict) or not isinstance(row.get("arm"), dict):
            continue
        try:
            line = arm_switch(row, env, root=root, gh=gh or _gh, gql=gql, live=live)
        except Exception as exc:  # noqa: BLE001 — one switch never costs another
            line = (f"{ARM_PREFIX} {row.get('name')} in {_slug(env) or 'this repository'} "
                    f"— not armed: {_why(exc)}")
        print(line, flush=True)
    return 0


# --------------------------------------------------------------------------- #
# CLI                                                                          #
# --------------------------------------------------------------------------- #


def main(argv=None, *, env: Mapping | None = None, gql=None, now=None,
         linear=None, notices=None, gh=None, catalog: dict | None = None) -> int:
    """No command: the sweep's read, and its receipt phase (`--dry-run` writes
    nothing). `arm`: the arm (DRE-9720). `check`: the catalog against the tree."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true")
    sub = parser.add_subparsers(dest="command")
    p_check = sub.add_parser("check")
    p_check.add_argument("--root", default=ROOT)
    p_arm = sub.add_parser("arm")
    p_arm.add_argument("--root", default=None,
                       help="the caller's checkout (default: the working directory)")
    p_arm.add_argument("--dry-run", action="store_true", default=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.command is None:
        return _read_pass(env, gql, now, linear=linear, dry=args.dry_run,
                          notices=notices, catalog=catalog)
    if args.command == "arm":
        return _arm_pass(env, gql, root=args.root or os.getcwd(), gh=gh,
                         dry=args.dry_run, catalog=catalog)

    doc = _raw(os.path.join(args.root, CATALOG))
    found = problems(doc, root=args.root)
    for problem in found:
        print(f"  [FAIL] {problem}")
    print(f"{len(discover(args.root))} switch read(s), "
          f"{len(doc.get('switches') or [])} row(s), {len(found)} problem(s)")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
