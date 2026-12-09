#!/usr/bin/env python3
"""Which Linear initiative an epic sits under, or none (DRE-9947).

The automatic epic start (DRE-9942) weighs an epic against its initiative's
signed mandate (`scripts/mandate.py`), so it first needs the initiative. This
module reads it and acts on nothing: it moves no card and posts no comment.

## The one source

The epic's Linear **project**, and the one Linear **initiative** that project
is in. That is how the console's Initiatives page groups cards (DRE-7675), and
what `plan_initiative_context.py` reads for the planner (DRE-8304). The
`initiative:<x>` label is not read: it says only `bureau` or `foundry`, and
two epics in motion carry both.

An epic in no project, a project in no initiative, or a project in more than
one initiative reads as `NoInitiative`, with the reason named. Nothing guesses.

## The one Linear read

`read(identifiers)` asks Linear for the epics in batches of `BATCH`, one
request each and one team per request, and is the only function here that
sends Linear anything — the site `epic_initiative.read` in
`config/linear-direct-reads.json` (DRE-9975). Its callers (the sweep's shadow,
DRE-9951, and the replay, DRE-9952) call it once a pass for every epic they
need. The teams are the ones `config/linear-teams.json` names, read through
`linear_teams.team_keys()` and sent as `$teams` (DRE-7162): no team key is
written in here.

## CLI

    epic_initiative.py show DRE-N [DRE-M …]
        One `epic-initiative: DRE-N <name>` or
        `epic-initiative: DRE-N none — <reason>` line per epic. Exit 0 read,
        1 when Linear could not be read, 2 on a usage error.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from dataclasses import dataclass

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import linear_ops  # noqa: E402
import linear_teams  # noqa: E402

#: Opens every line `show` prints.
PREFIX = "epic-initiative:"

#: How many epics one request asks for.
BATCH = 50

#: An issue's project and the initiatives that project is in — the selection
#: `initiative_of` reads.
PROJECT_FIELDS = """
project {
  id
  name
  initiatives { nodes { id name status targetDate } }
}
"""

#: The plan ran this filter against Linear on 2026-12-09, and it answered.
#: `includeArchived` so an archived epic is still found rather than "not found".
QUERY = (
    "query EpicInitiatives($numbers: [Float!], $teams: [String!]!) {\n"
    f"  issues(first: {BATCH}, includeArchived: true, "
    "filter: {team: {key: {in: $teams}}, number: {in: $numbers}}) {\n"
    "    nodes {\n"
    "      identifier\n"
    f"{PROJECT_FIELDS}"
    "    }\n"
    "  }\n"
    "}\n"
)

#: An issue identifier: its team key, then its number.
_IDENTIFIER = re.compile(r"([A-Z0-9]+)-([1-9][0-9]*)")


@dataclass(frozen=True)
class Initiative:
    """The one Linear initiative an epic's project is in."""
    id: str
    name: str
    status: str | None
    target_date: str | None


@dataclass(frozen=True)
class NoInitiative:
    """No initiative is read for the epic, and why."""
    reason: str


def initiative_of(record: dict | None) -> Initiative | NoInitiative:
    """The initiative of one issue record as `QUERY` selects it."""
    if not record:
        return NoInitiative("not found")
    project = record.get("project")
    if not project:
        return NoInitiative("the epic is in no project")
    nodes = ((project.get("initiatives") or {}).get("nodes")) or []
    if not nodes:
        return NoInitiative("its project is in no initiative")
    if len(nodes) > 1:
        names = ", ".join(str(n.get("name") or n.get("id") or "?") for n in nodes)
        return NoInitiative(f"its project is in {len(nodes)} initiatives: {names}")
    one = nodes[0]
    return Initiative(id=one.get("id") or "", name=one.get("name") or "",
                      status=one.get("status"), target_date=one.get("targetDate"))


def read(identifiers) -> dict[str, Initiative | NoInitiative]:
    """The initiative of each epic asked, keyed by identifier in the order
    asked. One Linear request per `BATCH` epics of one team, so a batch never
    asks for more issues than `first` returns; an identifier Linear returned
    nothing for reads `NoInitiative("not found")`, and one outside the teams
    `linear_teams.team_keys()` names is never sent."""
    asked = list(dict.fromkeys(identifiers))
    if not asked:
        return {}
    teams = linear_teams.team_keys()
    numbers: dict[str, list[int]] = {team: [] for team in teams}
    for identifier in asked:
        match = _IDENTIFIER.fullmatch(identifier)
        if match and match.group(1) in numbers:
            numbers[match.group(1)].append(int(match.group(2)))
    found: dict[str, dict] = {}
    for team in teams:
        for start in range(0, len(numbers[team]), BATCH):
            batch = numbers[team][start:start + BATCH]
            data = linear_ops.gql(QUERY, {"numbers": batch, "teams": [team]})
            for node in ((data.get("issues") or {}).get("nodes")) or []:
                if node and node.get("identifier"):
                    found[node["identifier"]] = node
    out: dict[str, Initiative | NoInitiative] = {}
    for identifier in asked:
        match = _IDENTIFIER.fullmatch(identifier)
        if not match or match.group(1) not in numbers:
            out[identifier] = NoInitiative(f"not a {' or '.join(teams)} identifier")
        else:
            out[identifier] = initiative_of(found.get(identifier))
    return out


def line(identifier: str, answer: Initiative | NoInitiative) -> str:
    """The one line `show` prints for an epic."""
    if isinstance(answer, Initiative):
        return f"{PREFIX} {identifier} {answer.name}"
    return f"{PREFIX} {identifier} none — {answer.reason}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="epic_initiative.py",
        description="Which Linear initiative each epic sits under (DRE-9947).")
    sub = parser.add_subparsers(dest="command", required=True)
    show = sub.add_parser("show", help="print each epic's initiative, or none")
    show.add_argument("epics", nargs="+", metavar="DRE-N")
    args = parser.parse_args(argv)

    try:
        answers = read(args.epics)
    except Exception as exc:  # noqa: BLE001 — any failed read is reported, not raised
        print(f"{PREFIX} could not read Linear — {exc}", file=sys.stderr)
        return 1
    for identifier, answer in answers.items():
        print(line(identifier, answer))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
