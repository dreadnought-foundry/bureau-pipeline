#!/usr/bin/env python3
"""Which pull request of our own delivers a card that has none of its own (DRE-13580).

Several pull requests are joined into one: it names the other cards on its `Batch closes:`
line (`scripts/batch_cards.py`), and their own are closed. The sweep finds a card's pull
request by its branch name, so without this it reads such a card as a build that died and
builds it again.

`JoinedPulls.carrying` answers for one card, first match wins:

  1. an OPEN one of ours names it on that line;
  2. the one its newest `🧾 promotion-wait: in-joined-pull` notice names, once it has
     merged — read by number, however old it is by then. Its line still has to name the
     card, so taking a card off the line frees it, before the merge or after it;
  3. one of the newest closed ones that MERGED names it, and the card was never told: it
     merged between two passes.

One that closed without merging delivers nothing. A routing verdict written after the
notice ends the wait: the card went back through Planning, so a person asked for it to be
built. The line is read by `batch_cards.parse`, on our own pull requests, and only a merge
into the default branch counts.

Two listings a pass at most, however many cards ask. A read that fails raises, for every
card that asks after it too: the caller moves nothing on it.
"""
from __future__ import annotations

import json
import os
import re
import sys
from typing import Callable, NamedTuple, Optional, Sequence

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import batch_cards  # noqa: E402
import card_pr  # noqa: E402
import promotion_wait  # noqa: E402
import routing_verdict  # noqa: E402

#: One line of JSON for each pull request, so a listing of any length reads the same way.
_FIELDS = ("{number, state, merged_at, body, branch: .head.ref, "
           "landed: (.base.ref == .base.repo.default_branch), "
           "isCrossRepository: (.head.repo.id != .base.repo.id)} | tojson")
#: The newest closed ones are enough: a card that was told is asked by number.
_CLOSED = 100
#: A card's own branch.
_CARD_BRANCH = re.compile(r"(?:agent|repair)/DRE-[0-9]+-", re.IGNORECASE)


class Unread(RuntimeError):
    """GitHub answered, and the answer cannot be read."""


class Carrier(NamedTuple):
    number: int
    merged: bool


class JoinedPulls:
    """The pull requests of `repo` for one pass, read when first asked for."""

    def __init__(self, repo: str, read: Callable[..., str]):
        self.repo, self.read = repo, read
        self._kept: dict[str, list[dict]] = {}
        self._failed: dict[str, Exception] = {}

    def carrying(self, identifier: str, bodies: Sequence[str]) -> Optional[Carrier]:
        told, standing = _notices(identifier, bodies)
        for pull in self._list("open"):
            if _names(pull, identifier):
                return Carrier(pull["number"], False)
        if standing is not None:
            for pull in self._ask(f"repos/{self.repo}/pulls/{standing}", "."):
                if _merged(pull) and _names(pull, identifier):
                    return Carrier(standing, True)
        for pull in self._list("closed"):
            if _merged(pull) and pull["number"] not in told and _names(pull, identifier):
                return Carrier(pull["number"], True)
        return None

    def _list(self, state: str) -> list[dict]:
        if state in self._failed:
            raise self._failed[state]
        if state not in self._kept:
            query = f"repos/{self.repo}/pulls?state={state}&per_page={_CLOSED}"
            try:
                if state == "open":
                    found = self._ask(query, ".[]", "--paginate")
                else:
                    found = self._ask(f"{query}&sort=updated&direction=desc", ".[]")
            except Exception as e:
                self._failed[state] = e
                raise
            self._kept[state] = found
        return self._kept[state]

    def _ask(self, path: str, each: str, *flags: str) -> list[dict]:
        out = self.read("api", path, *flags, "--jq", f"{each} | {_FIELDS}")
        try:
            read = [json.loads(line) for line in (out or "").splitlines() if line.strip()]
            pulls = [pull for one in read for pull in (one if isinstance(one, list) else [one])]
            for pull in pulls:
                if not isinstance(pull["number"], int) or not isinstance(pull["branch"], str):
                    raise ValueError("a pull request has no number or no branch")
                if not isinstance(pull["isCrossRepository"], bool):
                    raise ValueError("GitHub did not say whether it is our own")
                pull["state"], pull["merged_at"], pull["body"], pull["landed"]  # all there
        except (ValueError, KeyError, TypeError) as e:
            raise Unread(f"the project's pull requests answered an unreadable shape ({e!r})") from e
        return pulls


def _merged(pull: dict) -> bool:
    return bool(pull["merged_at"]) and pull["landed"] is True


def _names(pull: dict, identifier: str) -> bool:
    return (pull["isCrossRepository"] is False and _CARD_BRANCH.match(pull["branch"]) is not None
            and not card_pr.matches_card(pull["branch"], identifier)
            and identifier in batch_cards.parse(pull["body"]).ids)


def _notices(identifier: str, bodies: Sequence[str]) -> tuple[set[int], Optional[int]]:
    """Every pull request the card was told of, and the one it still waits for: the newest
    notice's, unless a routing verdict was written after it. `bodies` is oldest first."""
    opening = re.compile(rf"{re.escape(promotion_wait.key(promotion_wait.IN_JOINED_PULL))} "
                         rf"{re.escape(identifier)} (?:is|was) delivered by pull request #(\d+),")
    told: set[int] = set()
    standing = None
    for body in bodies:
        found = opening.match(body or "")
        if found:
            standing = int(found[1])
            told.add(standing)
        elif (body or "").startswith(f"{routing_verdict.VERDICT_MARK} routing-verdict:"):
            standing = None
    return told, standing
