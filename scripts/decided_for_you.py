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

`kind_of` judges a body only. Only pipeline-authored comments count, and
telling who wrote a comment is the reader's job: in bureau-pipeline that is
the `authored_by_pipeline` field of `linear_ops.comment_records`.

The table and this module describe receipts, never people: they name no
person and hold no address or user id. `tests/test_decided_for_you.py` holds
every opener and requires string to what its writer prints today, so a writer
that changes its words turns the suite red instead of emptying the list.

The library is stdlib-only, import-safe, and writes nothing.
"""

from __future__ import annotations

import copy
import functools
import json
import os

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
