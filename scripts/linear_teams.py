#!/usr/bin/env python3
"""Which Linear teams the pipeline reads, as data (DRE-7162).

Each company gets its own Linear team (the CEO's decision of Oct. 9). A card's
repo is still its `repo:<slug>` label; `config/linear-teams.json` says which
team a repo's cards are filed in:

    {"default": "<team key>", "repos": {"<repo slug>": "<team key>"}}

`default` is the team every repo's cards live in unless named otherwise, and
`repos` maps a repo slug — a key of `config/repo-map.json` — to its team. Per
repo, not per company: the repo slug is the only per-company unit the
pipeline already routes on. The file ships with `repos` empty, so only `DRE`
is read.

This module is the only code that opens the file. A reader does not look a
card up by repo: it asks Linear for every team `team_keys()` names, passed as
a `$teams` query variable at call time — `team: {key: {in: $teams}}` — never
formatted into the query string, so a test can point `PATH` at its own
setting.

A missing or malformed file raises `LinearTeamsError` and is never defaulted:
a team list nobody wrote would read a board nobody chose.

CLI:

    python3 scripts/linear_teams.py check     # validate the file, print the teams
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(_HERE)
#: Resolved off this script's own directory, so a product-repo checkout finds
#: it under `.bureau-pipeline/config/` exactly as `epic_cap.CAP_PATH` does.
PATH = os.path.join(ROOT, "config", "linear-teams.json")
REPO_MAP_PATH = os.path.join(ROOT, "config", "repo-map.json")

#: A Linear team key: capital letters and digits.
TEAM_KEY = re.compile(r"[A-Z0-9]+")


class LinearTeamsError(RuntimeError):
    """The setting is missing or malformed. Raised, never defaulted."""


def _team_key(path: str, where: str, value) -> str:
    if not isinstance(value, str) or not TEAM_KEY.fullmatch(value):
        raise LinearTeamsError(
            f"{path}: {where} must be a Linear team key — capital letters "
            f"and digits — not {value!r}"
        )
    return value


def _repo_slugs() -> set:
    try:
        with open(REPO_MAP_PATH, encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, ValueError) as e:
        raise LinearTeamsError(f"cannot read the repo map at {REPO_MAP_PATH}: {e}") from e
    if not isinstance(doc, dict):
        raise LinearTeamsError(f"{REPO_MAP_PATH}: expected an object keyed by repo slug")
    return set(doc)


def load(path: str | None = None) -> dict:
    """The setting, validated: `default` a team key, and `repos` an object
    from a slug in `config/repo-map.json` to a team key. Every other key is a
    record no reader depends on."""
    path = path or PATH
    try:
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, ValueError) as e:
        raise LinearTeamsError(f"cannot read the Linear teams setting at {path}: {e}") from e
    if not isinstance(doc, dict):
        raise LinearTeamsError(f"{path}: expected an object carrying default and repos")
    if "default" not in doc:
        raise LinearTeamsError(f"{path}: the key default is missing")
    _team_key(path, "default", doc["default"])
    if "repos" not in doc:
        raise LinearTeamsError(f"{path}: the key repos is missing")
    repos = doc["repos"]
    if not isinstance(repos, dict):
        raise LinearTeamsError(f"{path}: repos must be an object of repo slug to "
                               f"team key, not {repos!r}")
    known = _repo_slugs() if repos else set()
    for slug, team in repos.items():
        if slug not in known:
            raise LinearTeamsError(
                f"{path}: repos names {slug!r}, which is not a repo in {REPO_MAP_PATH}"
            )
        _team_key(path, f"the team key for {slug!r}", team)
    return doc


def team_keys(path: str | None = None) -> list[str]:
    """Every team a reader asks Linear for: the `default` first, then each
    other team once, in file order."""
    doc = load(path)
    keys = [doc["default"]]
    for team in doc["repos"].values():
        if team not in keys:
            keys.append(team)
    return keys


def team_for_repo(slug: str, path: str | None = None) -> str:
    """The team `slug`'s cards are filed in: its own, or the `default`."""
    doc = load(path)
    return doc["repos"].get(slug, doc["default"])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check", help="validate the setting and print the teams read")
    ap.parse_args(argv)
    try:
        keys = team_keys()
    except LinearTeamsError as e:
        print(f"linear-teams: {e}", file=sys.stderr)
        return 2
    print(f"linear-teams: {PATH} ok — teams read: {', '.join(keys)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
