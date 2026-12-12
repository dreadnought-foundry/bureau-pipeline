#!/usr/bin/env python3
"""The decisions the pipeline already makes for the CEO, declared once (DRE-9963).

The CEO gets an emailed list of what the system decided for him.
`config/decided-for-you.json` is the table that list is read from: one row per
kind of decision, naming how a pipeline-authored comment is recognized as that
kind and the plain words the email shows. bureau-pipeline owns it because the
pipeline writes the receipts it is read from; agent-bureau's morning briefing
reads its copy of the table (DRE-9966), and later kinds are added to this same
table.

## The contract (identical in DRE-9966)

    {"schema": "decided-for-you/1",
     "kinds": [{"id": "<kind>", "opener": "<string>",
                "requires": ["<string>", ...], "words": "<one sentence>"}, ...]}

A comment body is of a kind when both hold:

* its first non-blank line, leading whitespace removed, starts with the
  kind's `opener`;
* every string in the kind's `requires` starts at least one line of the body,
  that line's leading and trailing whitespace removed.

Every comparison is an exact, case-sensitive line-prefix match. Kinds are
tried in table order and the first match wins.

`kind_of` judges a body only, and a body is not yet an entry. A reader owes
two more answers before it shows one, and `decisions_on` gives both for a
whole thread:

* authorship — only pipeline-authored comments count. In bureau-pipeline that
  is the `authored_by_pipeline` field of `linear_ops.comment_records`;
* liveness — the decision the receipt records must still be the card's
  decision. A `parked` verdict a retirement note names
  (`routing_verdict.retired_fingerprints`, DRE-4884) is the record of a
  decision since reversed, and a planner `one-off` stamp stands only while
  `planning_shape.shape_on` still reads `one-off` — a person's hand stamp
  overrides it (DRE-3029). `mid-epic-addition` and `alarm-repaired` have no
  liveness question: a filed addition and a finished repair are events that
  happened, not standing verdicts. Nor have the three delegated acts' kinds
  (DRE-10079, epic DRE-9959) — `self-answered`, `intake-exit` and
  `groomer-canceled`: a self-answer, an Intake exit and a cancellation are
  events, and a later restore does not un-happen the cancellation. Every
  kind's rule is declared in `LIVENESS`, and a kind added to the table needs
  one.

The table and this module describe receipts, never people: they name no
person and hold no address or user id. `tests/test_decided_for_you.py` holds
every opener and requires string to what its writer prints today, so a writer
that changes its words turns the suite red instead of emptying the list. The
three delegated acts' writers land in sibling cards, so until then the suite
holds their openers to the receipt first lines the epic's contract states,
composed through `pipeline_act.receipt`.

The library imports only the standard library and the two sibling readers
named above; it is import-safe and writes nothing.
"""

from __future__ import annotations

import copy
import functools
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import planning_shape  # noqa: E402
import routing_verdict  # noqa: E402

_HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(_HERE)
CONFIG = os.path.join(ROOT, "config", "decided-for-you.json")
SCHEMA = "decided-for-you/1"
_FIELDS = ("id", "opener", "requires", "words")


class TableError(ValueError):
    """The table does not have the contract's shape."""


def _text(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


@functools.lru_cache(maxsize=1)
def _load() -> tuple:
    with open(CONFIG, encoding="utf-8") as handle:
        doc = json.load(handle)
    if not isinstance(doc, dict) or doc.get("schema") != SCHEMA:
        raise TableError(f"{CONFIG}: schema is not {SCHEMA!r}")
    rows = doc.get("kinds")
    if not isinstance(rows, list) or not rows:
        raise TableError(f"{CONFIG}: `kinds` must be a non-empty list")
    seen = set()
    for row in rows:
        if not isinstance(row, dict) or set(row) != set(_FIELDS):
            raise TableError(f"{CONFIG}: every kind has exactly {', '.join(_FIELDS)}")
        if not (_text(row["id"]) and _text(row["opener"]) and _text(row["words"])):
            raise TableError(f"{CONFIG}: {row.get('id')!r} needs an id, opener and words")
        requires = row["requires"]
        if not isinstance(requires, list) or not all(_text(r) for r in requires):
            raise TableError(f"{CONFIG}: {row['id']!r} requires must be a list of strings")
        if row["id"] in seen:
            raise TableError(f"{CONFIG}: kind {row['id']!r} is declared twice")
        seen.add(row["id"])
    return tuple(rows)


def kinds() -> list[dict]:
    """The table's kinds, in table order. A copy: the caller may change it."""
    return copy.deepcopy(list(_load()))


def _matches(row: dict, first: str, lines: list[str]) -> bool:
    if not first.startswith(row["opener"]):
        return False
    return all(any(line.startswith(needed) for line in lines)
               for needed in row["requires"])


def kind_of(body: str) -> str | None:
    """The kind of decision a comment body records, or None.

    The body only: whether a pipeline writer authored the comment is the
    caller's to tell, and a person's comment carrying the same text is never
    an entry.
    """
    if not isinstance(body, str):
        return None
    raw = body.splitlines()
    lines = [line.strip() for line in raw]
    first = next((line.lstrip() for line in raw if line.strip()), None)
    if first is None:
        return None
    for row in _load():
        if _matches(row, first, lines):
            return row["id"]
    return None


def _parked_stands(body: str, bodies: list[str]) -> bool:
    return routing_verdict.fingerprint(body) not in routing_verdict.retired_fingerprints(bodies)


def _one_off_stands(body: str, bodies: list[str]) -> bool:
    try:
        return planning_shape.shape_on(bodies) == "one-off"
    except (planning_shape.ConflictingShapes, planning_shape.UnknownShape):
        # The card's shape cannot be read; `planning_shape.fault` reports it.
        # Nothing then says the one-off still stands, so it is not an entry.
        return False


def _an_event(body: str, bodies: list[str]) -> bool:
    return True


#: Whether the decision a receipt of each kind records still stands, given the
#: whole thread's bodies. One rule per kind; a kind without one raises.
LIVENESS = {
    "one-off": _one_off_stands,
    "parked": _parked_stands,
    "mid-epic-addition": _an_event,
    "alarm-repaired": _an_event,
    # The three delegated acts (DRE-10079): each receipt records something
    # the pipeline did under the CEO's mandate. A cancellation stays an entry
    # after a later `mandate-cancel-restored` receipt puts the card back.
    "self-answered": _an_event,
    "intake-exit": _an_event,
    "groomer-canceled": _an_event,
}


def decisions_on(comment_records) -> list[tuple[str, str]]:
    """The card's decided-for-you entries: `(kind, words)`, in thread order.

    `comment_records` is the WHOLE thread in `linear_ops.comment_records`
    shape, `[{"body": str, "authored_by_pipeline": bool}]`. Only a
    pipeline-authored comment is an entry; a record that does not say so is
    not. Every comment, a person's included, is read to tell whether that
    entry's decision still stands, because a person's comment can be what
    reversed it:

    * `parked` — dropped when its `routing_verdict.fingerprint` is among the
      `routing_verdict.retired_fingerprints` of the thread: Planning retired
      it and the card has a newer verdict (DRE-4884);
    * `one-off` — dropped unless `planning_shape.shape_on` of the thread is
      still `one-off`: a person's hand stamp overrides the planner's
      (DRE-3029), and a card whose shape cannot be read backs no entry;
    * `mid-epic-addition` and `alarm-repaired` — no liveness question. A
      filed addition and a finished repair are events, not standing
      verdicts; nothing written later un-happens them;
    * `self-answered`, `intake-exit` and `groomer-canceled` (DRE-10079) — no
      liveness question either. A self-answer, an Intake exit and a
      cancellation happened; a later restore does not un-happen the
      cancellation, so its entry stays.
    """
    records = [r for r in comment_records or () if isinstance(r, dict)]
    bodies = [r.get("body") or "" for r in records]
    words = {row["id"]: row["words"] for row in _load()}
    out: list[tuple[str, str]] = []
    for record, body in zip(records, bodies):
        if record.get("authored_by_pipeline") is not True:
            continue
        kind = kind_of(body)
        if kind is None:
            continue
        if LIVENESS[kind](body, bodies):
            out.append((kind, words[kind]))
    return out
