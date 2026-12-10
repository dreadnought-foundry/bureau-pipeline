#!/usr/bin/env python3
"""Every project's standing Bugs and defects initiative, and the one a bug
card sits under (DRE-10067).

THE DECISION IS THE MANDATE. The CEO accepted the bug priority decision on
2026-11-14 (agent-bureau's `architecture/decisions/adr-bug-priority-scale.md`,
recorded on DRE-9945): every project has a standing Bugs and defects
initiative whose mandate does not expire. That accepted decision is recorded
once, in `config/bug-initiative.json`, and read here. No Linear initiative is
made and no signed `mandate` comment is asked of him: one per project would
re-ask a decision he has already made.

THE PROJECTS are the keys of `config/repo-map.json`, in file order, read off
the file and never listed here. A card's project is its one `repo:` label
whose slug, lowercased, is one of those keys — read only through
`project_of`. The initiative's name is `<project> · Bugs and defects`, made
only by `name`.

WHAT IT GIVES. `initiative_of(card)` is the `epic_initiative.Initiative` a bug
sits under, and `mandate_of(project)` is the `mandate.Mandate` the file
grants it — the same shapes the Linear readers return, so the automatic epic
start, the epic cap and the sweep (the sibling cards) weigh a bug the way they
weigh an epic. This module acts on none of it: it sends Linear nothing and
writes nothing.

THE FILE. `config/bug-initiative.json` carries exactly `KEYS`. A file missing
a key, with `ends` other than `standing`, `cards_per_epic` outside 1 to 12,
`epics` not a positive whole number, or a kept act outside
`operator_rules.KEPT_ACTS`, raises ValueError. Nothing defaults.

## CLI

    bug_initiative.py show
        One `bug-initiative: <project> — <name> · standing · epics <n> ·
        cards_per_epic <m> · kept_acts <ids or none>` line per project.
        Exit 0, or 2 on a usage error.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import bug_level  # noqa: E402 — ONE reader of a bug and its labels
import epic_initiative  # noqa: E402 — the Initiative shape an epic is read into
import mandate  # noqa: E402 — the Mandate shape, and the limits it holds
import operator_rules  # noqa: E402 — the kept acts, declared once

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config" / "bug-initiative.json"
REPO_MAP = ROOT / "config" / "repo-map.json"

#: Opens every line `show` prints.
TAG = "bug-initiative:"

#: The keys the file carries, each one required.
KEYS = ("name", "epics", "cards_per_epic", "kept_acts", "ends", "decided",
        "decided_by", "source", "why")

#: How a card names its repo.
REPO_PREFIX = "repo:"

#: The `comment_id` every mandate here carries: where it was read from.
COMMENT_ID = "config/bug-initiative.json"

_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


# --------------------------------------------------------------------------- #
# the file                                                                     #
# --------------------------------------------------------------------------- #

def _whole(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def load(path: Path | None = None) -> dict:
    """The file at `path` (default `CONFIG`), checked; ValueError when it is
    not the standing mandate the contract describes."""
    path = Path(path) if path is not None else CONFIG
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path.name}: not one JSON object")
    missing = [k for k in KEYS if k not in data]
    if missing:
        raise ValueError(f"{path.name}: missing {', '.join(missing)}")
    if not isinstance(data["name"], str) or not data["name"].strip():
        raise ValueError(f"{path.name}: name is not a name")
    if data["ends"] != mandate.STANDING:
        raise ValueError(f"{path.name}: ends is {data['ends']!r}, "
                         f"not {mandate.STANDING!r}")
    if not _whole(data["epics"]) or data["epics"] < 1:
        raise ValueError(f"{path.name}: epics is not a positive whole number")
    cards = data["cards_per_epic"]
    if not _whole(cards) or not 1 <= cards <= mandate.MAX_CARDS_PER_EPIC:
        raise ValueError(f"{path.name}: cards_per_epic is not a whole number "
                         f"from 1 to {mandate.MAX_CARDS_PER_EPIC}")
    acts = data["kept_acts"]
    if not isinstance(acts, list) or not all(isinstance(a, str) for a in acts):
        raise ValueError(f"{path.name}: kept_acts is not a list of act ids")
    strange = [a for a in acts if a not in operator_rules.KEPT_ACTS]
    if strange:
        raise ValueError(f"{path.name}: kept_acts names "
                         f"{', '.join(strange)}, not a kept act")
    if not isinstance(data["decided"], str) or \
            not _DATE.fullmatch(data["decided"]):
        raise ValueError(f"{path.name}: decided is not a date YYYY-MM-DD")
    return data


def projects() -> list[str]:
    """The keys of `config/repo-map.json`, in file order."""
    return list(json.loads(REPO_MAP.read_text(encoding="utf-8")))


def name(project: str) -> str:
    """`<project> · Bugs and defects` — the file's `name` after the project."""
    return f"{project} · {load()['name']}"


# --------------------------------------------------------------------------- #
# a card                                                                       #
# --------------------------------------------------------------------------- #

def project_of(card: dict | None) -> str | None:
    """The card's one `repo:` label whose slug, lowercased, is a key of the
    repo map. None for no such label, or for two naming different projects."""
    keys = set(projects())
    found = []
    for label in bug_level._label_names(card or {}):
        if not label.lower().startswith(REPO_PREFIX):
            continue
        slug = label[len(REPO_PREFIX):].strip().lower()
        if slug in keys and slug not in found:
            found.append(slug)
    return found[0] if len(found) == 1 else None


def initiative_of(card: dict | None) -> epic_initiative.Initiative | None:
    """The standing initiative a bug sits under: its project's. None for a
    card that is not a bug, or a bug with no one project."""
    if not card or not bug_level.is_bug(card):
        return None
    project = project_of(card)
    if project is None:
        return None
    return epic_initiative.Initiative(id=f"bugs:{project}", name=name(project),
                                      status=mandate.STANDING, target_date=None)


# --------------------------------------------------------------------------- #
# the mandates                                                                 #
# --------------------------------------------------------------------------- #

def mandate_of(project: str) -> mandate.Mandate:
    """The standing mandate the file grants `project`'s initiative. ValueError
    for a project outside `projects()`."""
    if project not in projects():
        raise ValueError(f"{project!r} is not a key of config/repo-map.json")
    data = load()
    return mandate.Mandate(
        initiative=name(project), epics=data["epics"],
        cards_per_epic=data["cards_per_epic"], repos=(project,),
        ends=mandate.STANDING, kept_acts=tuple(data["kept_acts"]),
        standing=True, comment_id=COMMENT_ID, signed_at=data["decided"])


def mandates() -> dict[str, mandate.Mandate]:
    """`{name(p): mandate_of(p)}` for every project, in file order."""
    return {name(p): mandate_of(p) for p in projects()}


# --------------------------------------------------------------------------- #
# the CLI                                                                      #
# --------------------------------------------------------------------------- #

def line(project: str) -> str:
    """The one line `show` prints for a project."""
    m = mandate_of(project)
    acts = ", ".join(m.kept_acts) or "none"
    return (f"{TAG} {project} — {m.initiative} · {m.ends} · epics {m.epics} · "
            f"cards_per_epic {m.cards_per_epic} · kept_acts {acts}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="bug_initiative.py",
        description="Every project's standing Bugs and defects initiative "
                    "(DRE-10067).")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("show", help="print one line per project")
    parser.parse_args(argv)
    for project in projects():
        print(line(project))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
