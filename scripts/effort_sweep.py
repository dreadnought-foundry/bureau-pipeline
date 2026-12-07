"""The effort sweep: during a declared window, each swept group's level on a
card is decided by a fixed coin per card and group (DRE-9757, epic DRE-9621).

Why card by card
----------------
The epic judges each effort level by cost per FINISHED card, never per run. A
lower level can make one build cheaper and still make the card dearer through
extra fix rounds, medic runs and continuations. So every run on one card runs a
group at the same level, and both levels run over the same weeks so the mix of
cards is the same on each side. The coin is `arm(card, cohort)`: a sha256 of
`<CARD>:<cohort>`, odd for `swept`, even for `held` — fixed for the card's
whole life, about half each way.

The declaration
---------------
`config/effort-sweep.json` in bureau-pipeline's OWN checkout, read through
`SWEEP_PATH`, which resolves against this script's location exactly as
`model_fallback._CONFIG_PATH` does for `config/models.yaml`. Every `Select
model` step runs from the PRODUCT repo's root with bureau-pipeline beside it at
`.bureau-pipeline/`, so a path read against the working directory would find
the product repo's file, or nothing — a declaration a product repo carries is
never read. A missing file is no sweep:

    {"level": "medium", "cohorts": ["workhorse", "proof", "medic", "verifier"],
     "from": "YYYY-MM-DD", "until": "YYYY-MM-DD"}

`load` refuses a file that is present and wrong, naming what is wrong. The
held roles (`model_fallback.EFFORT_HELD_ROLES`) and the two groups they run in
can never be a cohort; even so, `decide` checks `effort_held` first, so no
declaration sweeps a held role.

The line
--------
Whenever `select … --card` runs while a declaration loads, on any date, it
prints one stderr line after the `effort-level:` line:

    effort-sweep: card=<DRE-N> cohort=<cohort or none> arm=<swept|held|none> \
level=<level or none> model=<model id> window=<open|closed>

A card belongs to a cohort and an arm only through its `window=open` lines; a
`window=closed` line only ties a run's cost to its card, for the census of a
card still in review after `until`. Stdlib only, plus `model_fallback` for the
effort config it reads.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime
from pathlib import Path
from typing import Mapping

# The tag of the one stderr line `model_fallback.py select … --card` prints.
# config/proof-reach.json declares it.
SWEEP_TAG = "effort-sweep:"

# The declaration, in this script's own checkout — never the working directory.
SWEEP_PATH = Path(__file__).resolve().parent.parent / "config" / "effort-sweep.json"

# Never a cohort: the held roles, always `high` (DRE-9756), and the two groups
# they run in.
COHORT_ROLES_REFUSED = ("planner", "critic", "plan-critic-pre", "plan-critic-post")
COHORT_GROUPS_REFUSED = ("judgement", "advisory")

# The calendar the window's dates are read in.
TIMEZONE = "America/Los_Angeles"

_KEYS = ("level", "cohorts", "from", "until")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class DeclarationError(ValueError):
    """A declaration that is present and fails the checks."""


def _selector():
    """`model_fallback`, which holds the effort config this module reads."""
    import model_fallback

    return model_fallback


def _agents(selector) -> Mapping:
    agents = getattr(selector, "EFFORT_AGENTS", None)
    return agents if isinstance(agents, Mapping) else {}


def _groups(selector) -> Mapping:
    groups = getattr(selector, "EFFORT_GROUPS", None)
    return groups if isinstance(groups, Mapping) else {}


def declaration_errors(doc, selector=None) -> list[str]:
    """Every way `doc` fails the checks, one line each: `level` is one of
    `EFFORT_LEVELS`; every cohort is a key of `effort_groups` or
    `effort_agents` and in neither refused tuple; `from` and `until` are
    `YYYY-MM-DD` and `from <= until`."""
    selector = selector or _selector()
    if not isinstance(doc, Mapping):
        return [f"must be a JSON object with {list(_KEYS)}, got {type(doc).__name__}"]
    errors = [f"{key}: is missing" for key in _KEYS if key not in doc]
    level = doc.get("level")
    if "level" in doc and level not in selector.EFFORT_LEVELS:
        errors.append(f"level: {level!r} is not an effort level (choose one of "
                      f"{', '.join(selector.EFFORT_LEVELS)})")
    cohorts = doc.get("cohorts")
    if "cohorts" in doc:
        if not isinstance(cohorts, list) or not cohorts:
            errors.append(f"cohorts: must be a non-empty list of names, got {cohorts!r}")
        else:
            known = set(_groups(selector)) | set(_agents(selector))
            for name in cohorts:
                if name in COHORT_ROLES_REFUSED:
                    errors.append(f"cohorts: {name!r} is a held role, always "
                                  f"{selector.EFFORT_HELD_LEVEL!r} — it is never swept")
                elif name in COHORT_GROUPS_REFUSED:
                    errors.append(f"cohorts: {name!r} is a group the held roles run "
                                  f"in — it is never swept")
                elif not isinstance(name, str) or name not in known:
                    errors.append(f"cohorts: {name!r} is not a key of effort_groups "
                                  f"or effort_agents")
            for name in sorted({c for c in cohorts if isinstance(c, str)
                                and cohorts.count(c) > 1}):
                errors.append(f"cohorts: {name!r} is named twice")
    dates = {}
    for key in ("from", "until"):
        if key not in doc:
            continue
        value = doc[key]
        try:
            if not isinstance(value, str) or not _DATE.match(value):
                raise ValueError
            dates[key] = date.fromisoformat(value)
        except ValueError:
            errors.append(f"{key}: {value!r} is not a YYYY-MM-DD date")
    if len(dates) == 2 and dates["from"] > dates["until"]:
        errors.append(f"from: {doc['from']} is after until: {doc['until']}")
    return errors


def load(path=None, *, selector=None):
    """The declaration read from `path`, or from `SWEEP_PATH` when `path` is
    None; None when the file is absent. A file that is present and fails the
    checks raises `DeclarationError`, naming what is wrong."""
    path = SWEEP_PATH if path is None else Path(path)
    if not path.is_file():
        return None
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise DeclarationError(f"effort-sweep declaration {path}: unreadable ({exc})") from exc
    errors = declaration_errors(doc, selector)
    if errors:
        raise DeclarationError(f"effort-sweep declaration {path}: " + "; ".join(errors))
    return doc


def cohort_of(role: str, group: str, *, selector=None) -> str:
    """`role` when it is a key of `effort_agents`, otherwise `group`."""
    return role if role in _agents(selector or _selector()) else group


def arm(card: str, cohort: str) -> str:
    """`swept` or `held` — the contract's coin, fixed per card and cohort."""
    card = card.upper()
    digest = hashlib.sha256(f"{card}:{cohort}".encode()).hexdigest()
    return "swept" if int(digest, 16) % 2 == 1 else "held"


def today(now: datetime | None = None) -> date:
    """The date in `TIMEZONE` — now, or at the aware datetime `now`."""
    try:
        from zoneinfo import ZoneInfo

        zone = ZoneInfo(TIMEZONE)
    except Exception:  # a host with no tz database: Pacific standard time
        from datetime import timedelta, timezone

        zone = timezone(timedelta(hours=-8))
    return (now or datetime.now(zone)).astimezone(zone).date()


def in_window(declaration: Mapping, today_: date | None = None) -> bool:
    """True when `from <= today <= until`, both dates inclusive; `today_`
    defaults to today in `TIMEZONE`."""
    when = today_ if today_ is not None else today()
    return (date.fromisoformat(declaration["from"]) <= when
            <= date.fromisoformat(declaration["until"]))


def sweep_line(card: str, cohort, arm_, level, model: str, window: str) -> str:
    """The one stderr line, its six fields in the contract's order."""
    return (f"{SWEEP_TAG} card={card.upper()} cohort={cohort or 'none'} "
            f"arm={arm_ or 'none'} level={level or 'none'} model={model} "
            f"window={window}")


def decide(declaration: Mapping, card: str, role: str, model: str, *,
           selector=None, today_: date | None = None) -> tuple[str | None, str, str]:
    """`(level, source, line)` for a run of `role` on `model` for `card`
    under a loaded `declaration`.

    `level`/`source` start as `effort_resolution` gives them. A held role
    (`effort_held`, checked first) or a cohort the declaration does not name
    is not swept: `cohort=none arm=none level=none`. Inside the window, a swept cohort's run takes
    the declaration's level on the `swept` arm (`source` `sweep`) and keeps
    its own on the `held` arm — and a model `effort` does not name takes no
    level on either. Outside it, the level is untouched and the line reads
    `arm=none level=none window=closed`, the cohort still named."""
    selector = selector or _selector()
    level, source = selector.effort_resolution(model, role)
    held = selector.EFFORT_HELD
    if not isinstance(held, (list, tuple)):
        held = selector.EFFORT_HELD_ROLES
    cohort = None
    if role not in held and role not in selector.EFFORT_HELD_ROLES:
        candidate = cohort_of(role, selector.kind_for(role), selector=selector)
        if candidate in declaration["cohorts"]:
            cohort = candidate
    if not in_window(declaration, today_):
        return level, source, sweep_line(card, cohort, None, None, model, "closed")
    if cohort is None:
        return level, source, sweep_line(card, None, None, None, model, "open")
    side = arm(card, cohort)
    if side == "swept" and level is not None:
        level, source = declaration["level"], "sweep"
    return level, source, sweep_line(card, cohort, side, level, model, "open")
