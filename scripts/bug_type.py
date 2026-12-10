#!/usr/bin/env python3
"""A bug's type: one label from the CEO's approved list, written here and
nowhere else, and the open bugs counted per project by type (DRE-10070).

THE LIST. `config/bug-types.json` holds the types, each `{"slug", "name",
"covers"}`, with when the CEO decided them and why. The plan of DRE-9958 put
the list to him as its one question. He approved that plan without naming
another list, so the plan's six stand: the file records the time of that
approval and says so. `other` is always in the list, so every bug can have a
type. `TYPES` is the slugs, in the file's order, and `definitions()` gives
the triage prompt the rows. Nothing here restates one.

THE LABEL. A type is the card label `bug-type:<slug>`. `type_of(card)` reads
the slug of the card's ONE `bug-type:` label when it is in `TYPES`. A card
with none, with two, or with one outside the list has no type, and is counted
`untyped`. `set_type` is the one writer: it leaves the card carrying exactly
`bug-type:<slug>`, every other `bug-type:` label taken off, through
`linear_ops.add_label` and `remove_label`, and posts no comment. A slug
outside `TYPES` is refused before any request.

A TYPE ROUTES NOTHING. Only the level routes (`bug_level.confirmed_level`).
The type is for counting what kind of bug a project keeps getting.

THE COUNT. `count(cards)` is pure: over the cards `bug_level.is_bug` reads as
bugs, `{project: {slug or "untyped": n}}`, the project read by
`bug_initiative.project_of` and `unrouted` when that is None. `lines(counts)`
prints one line per project with an open bug, named by its standing Bugs and
defects initiative (`bug_initiative.name`), then a total:

    bug-count: atlas · Bugs and defects — broken-build 2 · copy-drift 1 · untyped 2
    bug-count: unrouted — wrong-on-screen 1 · untyped 1
    bug-count: 7 open bug(s) across 2 project(s)

The projects go in `config/repo-map.json`'s order, `unrouted` last. The types
go in the file's order with zeros left out, `untyped` last. The total's
project count is the number of lines above it, `unrouted` included.

## CLI

    bug_type.py count
        Reads today's open cards through `door_reads.board` (a listed read
        site, so no new one) and prints `lines`. Exit 0, 3 when the board
        cannot be read, 2 on a usage error.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from functools import lru_cache
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import bug_initiative  # noqa: E402 — ONE reader of a bug's project
import bug_level  # noqa: E402 — ONE reader of a bug and its labels
import bureau_read  # noqa: E402 — the board's own bound
import door_reads  # noqa: E402 — today's board, door first
import epic_cap  # noqa: E402 — the closed lanes
import lane_contract  # noqa: E402 — the lanes there are
import linear_ops  # noqa: E402 — ONE Linear client

CONFIG = Path(__file__).resolve().parent.parent / "config" / "bug-types.json"

#: Opens every line `count` prints.
TAG = "bug-count:"
LABEL_PREFIX = "bug-type:"
#: The count's key for a bug with no valid type.
UNTYPED = "untyped"
#: The count's key for a bug with no routable `repo:` label.
UNROUTED = "unrouted"
#: The one type that is always in the list.
OTHER = "other"

#: The keys the file carries, and each type carries, every one required.
KEYS = ("types", "decided", "decided_by", "why")
TYPE_KEYS = ("slug", "name", "covers")

#: Exit when the board cannot be read.
EXIT_UNREAD = 3

_SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_DECIDED = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2} PT")


# --------------------------------------------------------------------------- #
# the file                                                                     #
# --------------------------------------------------------------------------- #

def load(path: Path | None = None) -> dict:
    """The file at `path` (default `CONFIG`), checked; ValueError when a key
    is missing, a slug is not a slug or is repeated, `other` is not in the
    list, or `decided` is not `YYYY-MM-DD HH:MM PT`. Nothing defaults."""
    path = Path(path) if path is not None else CONFIG
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path.name}: not one JSON object")
    missing = [k for k in KEYS if k not in data]
    if missing:
        raise ValueError(f"{path.name}: missing {', '.join(missing)}")
    types = data["types"]
    if not isinstance(types, list) or not types:
        raise ValueError(f"{path.name}: types is not a list of types")
    seen: list[str] = []
    for row in types:
        if not isinstance(row, dict):
            raise ValueError(f"{path.name}: a type is not an object")
        absent = [k for k in TYPE_KEYS if k not in row]
        if absent:
            raise ValueError(f"{path.name}: a type is missing "
                             f"{', '.join(absent)}")
        slug = row["slug"]
        if not isinstance(slug, str) or not _SLUG.fullmatch(slug):
            raise ValueError(f"{path.name}: slug {slug!r} is not a lowercase "
                             f"slug")
        if slug in seen:
            raise ValueError(f"{path.name}: slug {slug} is repeated")
        if slug == UNTYPED:
            raise ValueError(f"{path.name}: slug {UNTYPED} is the count's "
                             f"own key")
        for key in ("name", "covers"):
            if not isinstance(row[key], str) or not row[key].strip():
                raise ValueError(f"{path.name}: {slug}'s {key} is empty")
        seen.append(slug)
    if OTHER not in seen:
        raise ValueError(f"{path.name}: the list has no {OTHER!r}, so a bug "
                         f"could have no type")
    if not isinstance(data["decided"], str) or \
            not _DECIDED.fullmatch(data["decided"]):
        raise ValueError(f"{path.name}: decided is not YYYY-MM-DD HH:MM PT")
    for key in ("decided_by", "why"):
        if not isinstance(data[key], str) or not data[key].strip():
            raise ValueError(f"{path.name}: {key} is empty")
    return data


@lru_cache(maxsize=1)
def _config() -> dict:
    return load()


#: The slugs, in the file's order.
TYPES = tuple(row["slug"] for row in _config()["types"])


def definitions() -> list[dict]:
    """The types, `{"slug", "name", "covers"}`, in the file's order — copies,
    so a caller cannot edit the data."""
    return [dict(row) for row in _config()["types"]]


# --------------------------------------------------------------------------- #
# the label                                                                    #
# --------------------------------------------------------------------------- #

def _type_labels(names: list[str]) -> list[str]:
    """Every `bug-type:` label, a slug in the list or not."""
    return [n for n in names if n.lower().startswith(LABEL_PREFIX)]


def type_of(card: dict | None) -> str | None:
    """The slug of the card's one `bug-type:` label when it is in `TYPES`.
    None for no such label, for two or more, or for one outside the list."""
    found = _type_labels(bug_level._label_names(card or {}))
    if len(found) != 1:
        return None
    slug = found[0][len(LABEL_PREFIX):].strip().lower()
    return slug if slug in TYPES else None


def set_type(identifier: str, slug: str, *, lops=linear_ops) -> None:
    """Leave the card carrying exactly `bug-type:<slug>`, every other
    `bug-type:` label taken off. Posts no comment. A slug outside `TYPES` is
    refused with ValueError before any request; a card already carrying the
    label gets no add."""
    if slug not in TYPES:
        raise ValueError(f"{slug!r} is not a bug type — one of "
                         f"{', '.join(TYPES)}")
    # Spelled out, not `LABEL_PREFIX + slug`, so the label-writer guard
    # (`scripts/label_writers.py`) can read the label from its literal text.
    wanted = f"bug-type:{slug}"
    names = _type_labels(bug_level._label_names(
        lops.get_issue(identifier, fresh=True)))
    if not any(n.lower() == wanted for n in names):
        lops.add_label(identifier, wanted)
    for name in names:
        if name.lower() != wanted:
            lops.remove_label(identifier, name)


# --------------------------------------------------------------------------- #
# the count                                                                    #
# --------------------------------------------------------------------------- #

def count(cards) -> dict[str, dict[str, int]]:
    """`{project: {slug or "untyped": n}}` over the bugs in `cards`. A bug
    with no one project is under `unrouted`. Pure."""
    counts: dict[str, dict[str, int]] = {}
    for card in cards or []:
        if not isinstance(card, dict) or not bug_level.is_bug(card):
            continue
        project = bug_initiative.project_of(card) or UNROUTED
        kind = type_of(card) or UNTYPED
        row = counts.setdefault(project, {})
        row[kind] = row.get(kind, 0) + 1
    return counts


def _project_order(projects) -> list[str]:
    known = bug_initiative.projects()
    rank = {p: i for i, p in enumerate(known)}
    return sorted(projects, key=lambda p: (p == UNROUTED,
                                           rank.get(p, len(known))))


def lines(counts: dict[str, dict[str, int]]) -> list[str]:
    """One `bug-count:` line per project with an open bug, then the total."""
    out: list[str] = []
    total = 0
    order = TYPES + (UNTYPED,)
    for project in _project_order(counts):
        row = counts[project] or {}
        parts = [f"{kind} {row[kind]}" for kind in order if row.get(kind)]
        if not parts:
            continue
        total += sum(row[kind] for kind in order if row.get(kind))
        label = UNROUTED if project == UNROUTED else \
            bug_initiative.name(project)
        out.append(f"{TAG} {label} — {' · '.join(parts)}")
    out.append(f"{TAG} {total} open bug(s) across {len(out)} project(s)")
    return out


# --------------------------------------------------------------------------- #
# the CLI                                                                      #
# --------------------------------------------------------------------------- #

def open_lanes() -> list[str]:
    """Every live lane of the lane contract that is not closed — the lanes
    `admission.open_lanes` and `bug_triage.LANES` name."""
    return [name for name in lane_contract.lane_names()
            if name not in epic_cap.CLOSED_STATES]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="bug_type.py",
        description="Count the open bugs per project by type (DRE-10070).")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("count", help="print one bug-count line per project")
    parser.parse_args(argv)
    try:
        cards = door_reads.board(open_lanes(), scope="fleet",
                                 max_age=bureau_read.BOARD_MAX_AGE, comments=1)
    except Exception as e:  # noqa: BLE001 — the one exit 3
        print(f"the board could not be read ({type(e).__name__}: {e})",
              file=sys.stderr)
        return EXIT_UNREAD
    for line in lines(count(cards)):
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
