#!/usr/bin/env python3
"""Which waiting pull requests may be tested and merged as one set (DRE-12939).

The merge slot (`merge_slot.py`) lets one pull request at a time be tested on
the latest `main`. Where a repo switches sets on, the holder of the slot may
bring up to three that are waiting with it. The gate merges them one by one
onto a branch made from `main`'s tip, tests that branch, and on green moves
`main` up to exactly the commit that was tested.

This module only decides. It never calls GitHub: each caller reads, hands in
what it read, and acts on the answer. Whatever could not be read answers with
the smaller set, or with no landing at all.

    set_size         how many may share, from the repo's declaration
    alone_because    why a pull request merges alone, or ""
    choose           the members of the next set, and why each other one waits
    split            the two halves of a red set
    read_chain       what a set's branch really holds, from its commits
    landing_refusal  why a green set may not land, or ""
    describe         the description of the set's own pull request
"""

from __future__ import annotations

import os
import re
import sys
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Optional

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import proof_record  # noqa: E402 — the one reader of a record's branch name
from order_sensitive_refresh import current_main_on  # noqa: E402

#: The setting, beside `require_current_main` in `.github/bureau/merge-recheck.json`.
SETTING = "merge_sets"
#: The most that may share a set. A bigger number in the setting reads as a mistake.
MOST = 4

BRANCH_PREFIX = "bot/merge-set-"
_BRANCH = re.compile(re.escape(BRANCH_PREFIX) + r"([1-9][0-9]*)")
#: GitHub's own subject for a merge. The release notes, the sweep and the repair of
#: a red `main` each read a merge's number from it.
_SUBJECT = re.compile(r"Merge pull request #([1-9][0-9]*) from ")

#: The branches a card's work arrives on. Any other name merges alone.
CARD_PREFIX = "agent/"
DEPENDABOT = "dependabot[bot]"
#: A folder that holds database changes, wherever in the repo it sits.
_DATABASE = re.compile(r"(?:^|/)(?:alembic/versions|migrations|prisma)/")
GITHUB_FOLDER = ".github/"

FULL = "the set is full"
NOT_REVIEWED = "not reviewed yet: this project reviews after the merge"


@dataclass(frozen=True)
class Candidate:
    """A pull request that could share a set. `paths` holds every path it changes, a
    rename's old one too; `whole` says whether that list was read to its end."""

    number: int
    head: str
    branch: str
    author: str
    paths: frozenset[str]
    whole: bool


@dataclass(frozen=True)
class Member:
    """One pull request in a set, at the commit that was merged onto its branch."""

    number: int
    head: str


@dataclass(frozen=True)
class Choice:
    """The next set, leader first, and why each other waiting one is not in it."""

    members: list[Candidate]
    left: dict[int, str] = field(default_factory=dict)


class ChainError(ValueError):
    """A set's branch holds something other than its members' merges."""


def set_size(declaration: Any) -> int:
    """How many may share a set: 1 unless the repo merges on the latest `main` and
    its setting is a whole number from 2 to MOST."""
    if current_main_on(declaration) is not True:
        return 1
    size = declaration.get(SETTING)
    if type(size) is not int or not 2 <= size <= MOST:
        return 1
    return size


def alone_because(candidate: Candidate, order_sensitive: Iterable[str]) -> str:
    """Why this one merges alone, or "" when it may share."""
    branch = candidate.branch or ""
    if branch.startswith("repair/"):
        return "a repair to main goes alone"
    if branch.startswith("dependabot/") or candidate.author == DEPENDABOT:
        return "a Dependabot pull request goes alone"
    if proof_record.proof_record_branch(branch):
        return "a proof record goes alone"
    if branch.startswith("bot/"):
        return "a bot's pull request goes alone"
    if not branch.startswith(CARD_PREFIX):
        return "only a card's agent/ branch may share a set"
    if not candidate.whole or not candidate.paths:
        return "its changed files were not all read"
    folders = tuple(order_sensitive)
    for path in sorted(candidate.paths):
        if path.startswith(GITHUB_FOLDER):
            return f"a change under .github/ goes alone ({path})"
        if _DATABASE.search(path):
            return f"a database change goes alone ({path})"
        for folder in folders:
            if path.startswith(folder):
                return f"a change under {folder} goes alone ({path})"
    return ""


def choose(leader: Candidate, waiting: Sequence[Candidate], size: int,
           order_sensitive: Sequence[str]) -> Choice:
    """The leader and those waiting that may share with it, in the line's order. Two
    that change one file never share: that covers a drawing, a file built from the
    drawings, and any record each push adds a line to."""
    members = [leader]
    left: dict[int, str] = {}
    changed = {path: leader.number for path in leader.paths}
    leader_alone = alone_because(leader, order_sensitive)
    for one in waiting:
        if one.number in left or any(one.number == m.number for m in members):
            continue
        shared = sorted(one.paths & changed.keys())
        if leader_alone:
            reason = f"#{leader.number} leads, and {leader_alone}"
        elif len(members) >= size:
            reason = FULL
        else:
            reason = alone_because(one, order_sensitive)
            if not reason and shared:
                reason = f"it and #{changed[shared[0]]} both change {shared[0]}"
        if reason:
            left[one.number] = reason
            continue
        members.append(one)
        changed.update((path, one.number) for path in one.paths)
    return Choice(members, left)


def split(members: Sequence[Any]) -> Optional[tuple[list[Any], list[Any]]]:
    """A red set's two halves, or None when its members go back to one at a time."""
    if len(members) <= 2:
        return None
    middle = (len(members) + 1) // 2
    return list(members[:middle]), list(members[middle:])


def merge_subject(number: int, source: str) -> str:
    """The subject GitHub gives its own merge; `source` is `<owner>/<branch>`."""
    return f"Merge pull request #{number} from {source}"


def read_chain(commits: Iterable[Mapping[str, Any]], base: str, tip: str) -> list[Member]:
    """What a set's branch holds: its members in the order they were merged.

    `commits` is every commit the compare of `base` and `tip` lists. The walk goes from
    the tip back to `base` by first parents, and each step must be one pull request's
    merge. The set's description is never read here: anyone with write access can edit
    it, and nobody can edit a commit."""
    known = {c["sha"]: c for c in commits}
    found: list[Member] = []
    at = tip
    while at != base:
        commit = known.pop(at, None)  # taken out, so a loop ends here too
        if commit is None:
            raise ChainError(f"the commit {at} was not read, or comes round twice")
        parents = [p["sha"] for p in commit["parents"]]
        subject = commit["commit"]["message"].split("\n", 1)[0]
        named = _SUBJECT.match(subject)
        if len(parents) != 2 or named is None:
            raise ChainError(f"the commit {at} is not one pull request's merge")
        number = int(named.group(1))
        if any(m.number == number for m in found):
            raise ChainError(f"#{number} is merged twice")
        found.append(Member(number, parents[1]))
        at = parents[0]
    if not found:
        raise ChainError("the branch holds no merge")
    return found[::-1]


def landing_refusal(members: Sequence[Member], live: Mapping[int, Mapping[str, Any]], *,
                    size: int, tested_on: str, main_now: str, base_ref: str) -> str:
    """Why a green set may not land now, or "". `live` holds each member as GitHub and
    the gate's own decision answer it just before the move."""
    if size < 2:
        return "sets are switched off in this repo"
    if len(members) > size:
        return f"it holds {len(members)} and this repo now allows {size}"
    if not main_now or main_now != tested_on:
        return f"main is no longer at {tested_on}, where the set was tested"
    for member in members:
        now = live.get(member.number)
        name = f"#{member.number}"
        if now is None:
            return f"{name} could not be read"
        if now.get("state") != "open":
            return f"{name} is {now.get('state') or 'not known to be open'}"
        if now.get("draft") is not False:
            return f"{name} is a draft" if now.get("draft") else f"{name}'s draft mark was not read"
        if now.get("head") != member.head:
            return f"{name} has moved since it was tested"
        if now.get("base") != base_ref:
            return f"{name} no longer aims at {base_ref}"
        if now.get("decision") != "merge":
            return f"{name} may not merge: the gate answers {now.get('decision') or 'nothing'}"
    return ""


def set_branch(generation: int) -> str:
    return f"{BRANCH_PREFIX}{generation}"


def set_generation(branch: Any) -> Optional[int]:
    """The slot generation a set's branch was made at, or None for any other name."""
    found = _BRANCH.fullmatch(branch) if isinstance(branch, str) else None
    return int(found.group(1)) if found else None


def describe(members: Sequence[Member], approvers: Mapping[int, str], base: str,
             whats_new: str = "") -> str:
    """The description of the set's own pull request. `whats_new` is a member's own line,
    given when that member changes the website, whose check reads the first line."""
    rows = [f"| #{m.number} | `{m.head}` | {approvers.get(m.number) or NOT_REVIEWED} |"
            for m in members]
    return "\n".join([
        *([whats_new, ""] if whats_new else []),
        f"The merge gate is testing these {len(members)} pull requests together, on `main` at "
        f"`{base}`. When the checks pass, `main` moves up to exactly this branch's last "
        "commit, and each one below shows as merged. If a check fails, they are tested in "
        "smaller groups.",
        "",
        "| Pull request | Commit | Approved by |",
        "| -- | -- | -- |",
        *rows,
        "",
        "Nobody needs to review, fix or merge this one. The review of each pull request "
        "is on that pull request.",
        "",
    ])
