"""The planner sweep: during a declared window, each epic is planned on one
arm — today's model, or a declared model at a named effort level — chosen by
a fixed coin per epic (DRE-9856, epic DRE-9622).

Why epic by epic
----------------
The trial judges a planner model by the plans it writes for whole epics, so
every run on one epic — the first plan, every re-plan, the review route — is
on the same arm for the epic's whole life, and prints the same arm in its
`Select model` log. The coin is `arm(epic, arms)`:
`arms[int(sha256("<EPIC>:planner-sweep").hexdigest(), 16) % len(arms)]`.

The declaration
---------------
`config/planner-sweep.json` in bureau-pipeline's OWN checkout, read through
`SWEEP_PATH`, which resolves against this script's location exactly as
`effort_sweep.SWEEP_PATH` does — a declaration a product repo carries is never
read. A missing file is no sweep:

    {"model": "<model id>", "arms": ["held", "<level>", …],
     "from": "YYYY-MM-DD", "until": "YYYY-MM-DD"}

Both dates are inclusive and read in America/Los_Angeles. `load` refuses a
file that is present and wrong, naming what is wrong: a missing or an extra
key; a model with no price in `config/model-prices.yaml`; a model in the
`retired` or the `excluded` block of `config/models.yaml`; an arm that is
neither `held` nor a level of the CLI's; a repeated arm; fewer than two arms;
`from` later than `until`; a window longer than `MAX_DAYS`.
`model_fallback.py select` names a refusal once on stderr as a `::warning::`
and sweeps nothing — it never fails the selection.

What a run on each arm gets
---------------------------
Only `select planner --epic <DRE-N>` is ever swept, never `--card`. Inside the
window, on the `held` arm, selection, the effort file, the `effort-level:`
line and the fallback file are exactly today's. On any other arm:

* the model is the declared one — unless `--avoid` or `--out-of-capacity`
  names it, when the run selects exactly as today;
* the effort file holds the arm's level, written out even when it is `high`,
  and the `effort-level:` line reads `source=planner-sweep`;
* the fallback file holds the model the ladder itself chose, so a capacity
  refusal — the CLI's `--fallback-model`, or the same-job retry
  `planner_capacity.py decide --fallback-file` makes — falls to today's
  planner on every arm. When the ladder itself chose the declared model, the
  file holds the rung below it, or nothing under the last one: never the model
  the run is already on (DRE-9859);
* the note reads `model-policy: <model> chosen for planner (<kind> kind) by
  the planner sweep — the ladder's own choice was <ladder's model>` followed
  by the rest of the ladder's own note. Its `DEGRADED` prefix follows the
  ladder's own choice, never the arm: choosing the declared model is the
  trial, not a fall.

The in-step fall
----------------
The five first-rung planner steps hand the CLI one `--effort` for the whole
session, and the fallback file as `--fallback-model`. So an in-step fall on a
level arm — the CLI moving onto its `--fallback-model` mid-step — runs at the
arm's level: on the `medium` and `xhigh` arms that is the ladder's model at a
level other than its held `high`. This is accepted, and the selection never
writes a second level for the fallback model. It is accepted because such a
step is never read as a plan of either arm's model: the cost receipt lists the
models that answered each step (`planner_answered`, DRE-9857), and the census
counts any epic with an answer from a model other than its arm's as `off
model`, naming it and the models that answered (DRE-9858). The same-job
capacity retry is a different case: it starts a new session, at
`effort_for(<its model>, "planner")`.

The line
--------
While the window is open, `select planner --epic` prints one stderr line after
the `effort-level:` line, and appends the same text to the note as ` · <line>`
before the home's clause:

    planner-sweep: epic=<DRE-N> arm=<arm> sweep_model=<declared model id> \
model=<model id chosen> level=<level or none> walk=<rungs joined by commas> \
window=open

`walk` is `model_fallback.ladder_for("planner", <the --repo given>)`, the walk
the ladder's own choice was made from, on every arm. Outside the window, or
with no declaration, nothing is printed and nothing changes. Stdlib only, plus
`model_fallback` for the config it reads and `effort_sweep` for the calendar.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date
from pathlib import Path
from typing import Mapping

# The tag of the one stderr line `model_fallback.py select planner --epic`
# prints. config/proof-reach.json declares it.
TAG = "planner-sweep:"

# The declaration, in this script's own checkout — never the working directory.
SWEEP_PATH = Path(__file__).resolve().parent.parent / "config" / "planner-sweep.json"

# The one role the sweep reaches, the arm that plans as today, the salt of the
# coin, and the `effort-level:` source a swept level is written with.
ROLE = "planner"
HELD = "held"
SALT = "planner-sweep"
SOURCE = "planner-sweep"

# The longest window a declaration may open, both dates included (DRE-9859).
MAX_DAYS = 28

_KEYS = ("model", "arms", "from", "until")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
# The CLI's levels, when the selector does not say.
_LEVELS = ("low", "medium", "high", "xhigh", "max")


class DeclarationError(ValueError):
    """A declaration that is present and fails the checks."""


def _selector():
    """`model_fallback`, which holds the config this module reads."""
    import model_fallback

    return model_fallback


def _ids(block) -> set:
    """The model ids of a `retired` / `excluded` block, as ids or entries."""
    out = set()
    for entry in block or ():
        if isinstance(entry, str):
            out.add(entry)
        elif isinstance(entry, Mapping) and isinstance(entry.get("model"), str):
            out.add(entry["model"])
    return out


def declaration_errors(doc, selector=None) -> list[str]:
    """Every way `doc` fails the checks, one line each."""
    selector = selector or _selector()
    if not isinstance(doc, Mapping):
        return [f"must be a JSON object with {list(_KEYS)}, got {type(doc).__name__}"]
    errors = [f"{key}: is missing" for key in _KEYS if key not in doc]
    errors += [f"{key!r}: is not a key of the declaration (keys: {', '.join(_KEYS)})"
               for key in doc if key not in _KEYS]
    if "model" in doc:
        model = doc["model"]
        config = getattr(selector, "CONFIG", None) or {}
        if not isinstance(model, str) or not model.strip():
            errors.append(f"model: must be a model id, got {model!r}")
        else:
            if model not in selector.declared_prices():
                errors.append(f"model: {model!r} has no entry under `prices` in "
                              "config/model-prices.yaml")
            if model in _ids(config.get("retired")):
                errors.append(f"model: {model!r} is in the `retired` block of "
                              "config/models.yaml")
            if model in _ids(config.get("excluded")):
                errors.append(f"model: {model!r} is in the `excluded` block of "
                              "config/models.yaml")
    if "arms" in doc:
        arms = doc["arms"]
        levels = tuple(getattr(selector, "EFFORT_LEVELS", None) or _LEVELS)
        if not isinstance(arms, list):
            errors.append(f"arms: must be a list, got {arms!r}")
        else:
            for name in arms:
                if name != HELD and name not in levels:
                    errors.append(f"arms: {name!r} is neither {HELD!r} nor a level "
                                  f"({', '.join(levels)})")
            for name in sorted({a for a in arms if isinstance(a, str)
                                and arms.count(a) > 1}):
                errors.append(f"arms: {name!r} is named twice")
            if len(arms) < 2:
                errors.append(f"arms: a sweep needs at least two arms, got {len(arms)}")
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
    elif len(dates) == 2 and (days := (dates["until"] - dates["from"]).days + 1) > MAX_DAYS:
        errors.append(f"until: the window is {days} days, more than {MAX_DAYS}")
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
        raise DeclarationError(f"planner-sweep declaration {path}: unreadable ({exc})") from exc
    errors = declaration_errors(doc, selector)
    if errors:
        raise DeclarationError(f"planner-sweep declaration {path}: " + "; ".join(errors))
    return doc


def arm(epic: str, arms) -> str:
    """The contract's coin, fixed per epic for its whole life."""
    epic = epic.strip().upper()
    digest = hashlib.sha256(f"{epic}:{SALT}".encode()).hexdigest()
    return arms[int(digest, 16) % len(arms)]


def in_window(declaration: Mapping, today_: date | None = None) -> bool:
    """True when `from <= today <= until` in America/Los_Angeles, both dates
    inclusive — the effort sweep's calendar, read the same way."""
    import effort_sweep

    return effort_sweep.in_window(declaration, today_)


def line(epic: str, arm_: str, sweep_model: str, model: str, level, walk) -> str:
    """The one stderr line, its seven fields in the contract's order."""
    return (f"{TAG} epic={epic.strip().upper()} arm={arm_} sweep_model={sweep_model} "
            f"model={model} level={level or 'none'} walk={','.join(walk)} window=open")


def decide(declaration: Mapping, epic: str, ladder_model: str, walk, *,
           passed_over=(), selector=None, today_: date | None = None):
    """What a planner run for `epic` gets under a loaded `declaration`, or
    None outside the window (nothing printed, nothing changed).

    `ladder_model` is the ladder's own choice, `walk` the planner walk it was
    made from, `passed_over` every model `--avoid` or `--out-of-capacity`
    named. Returns `{"arm", "swept", "model", "level", "source", "fallback",
    "line"}`: `swept` is True only when the run takes the declared model, and
    then `fallback` is the ladder's own choice — or, when that is the declared
    model itself, the rung below it in `walk`, None under the last (DRE-9859);
    otherwise `model` is the ladder's, `level`/`source` are
    `effort_resolution`'s and `fallback` is None (the caller writes today's)."""
    if not in_window(declaration, today_):
        return None
    selector = selector or _selector()
    side = arm(epic, declaration["arms"])
    sweep_model = declaration["model"]
    swept = side != HELD and sweep_model not in set(passed_over or ())
    if swept:
        model, level, source, fallback = sweep_model, side, SOURCE, ladder_model
        if fallback == sweep_model:  # no fallback at all: the rung below, if any
            rungs = list(walk)
            below = rungs[rungs.index(fallback) + 1:] if fallback in rungs else []
            fallback = below[0] if below else None
    else:
        model, fallback = ladder_model, None
        level, source = selector.effort_resolution(model, ROLE)
    return {"arm": side, "swept": swept, "model": model, "level": level,
            "source": source, "fallback": fallback,
            "line": line(epic, side, sweep_model, model, level, walk)}
