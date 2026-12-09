#!/usr/bin/env python3
"""The admission limit, as a count code can read (DRE-9948).

New epics start only while the open person-steps plus the unproven epics stay
under a cap. This module is the count and the cap's one reader. Nothing here
acts on them: it posts no comment and moves no card.

  * **an open person-step** is an open card (not Done, Canceled or Duplicate)
    that is not an epic (`mid_epic.is_epic`), not a proof
    (`proof_and_demo.is_proof`), and carries a person mark
    (`routing_verdict.person_marks()`): `epic_cap.follow_on(card)` and not a
    proof. The rules are `epic_cap`'s, reused and never restated.
  * **an unproven epic** is a parent with an open PROOF child and no open
    `epic_cap.buildable` child. The parent itself is not read: since DRE-7948
    an epic closes once its last build card is Done while its PROOF carries
    on, so most unproven epics are Done epics with an open PROOF, which the
    epic cap's In Progress read never sees. Each one is found through its
    open proof instead.

`count(records, at=T)` asks what the count was at a past time T. Every record
is first copied as of T, and only the copies reach the rules, because the
rules read a card's lane TODAY (`epic_cap._is_open`): a build child open at T
and Done today would otherwise read as not buildable. The copy follows three
rules. A record created after T is dropped. A record completed or canceled at
or before T is `Done` (a Duplicate closes at its `canceledAt`). A record open
at T keeps its lane today when that lane is open, and is otherwise `Queued`,
since the rules read only whether a lane is closed.

The cap is `config/admission.json` (`cap`, `decided` in PT, `decided_by`,
`why`), in the shape of `config/epic-cap.json`. A file not in that shape
raises; it never defaults.

Two reads:

  * `read()` is today's open cards, off the read door's board
    (`door_reads.board`, the whole fleet, one comment each since the board
    serves no fewer), so it adds no read site of its own.
  * `read_between(start, end)` is every team card, in any state and archived
    ones included, that was open at some moment in `[start, end]`: the one
    Linear read the replay of past approvals makes, listed in
    `config/linear-direct-reads.json` (DRE-9975). Labels are read as they
    stand today.

CLI:

    python3 scripts/admission.py show    # the line, off today's board

`show` exits 2 when the cap file cannot be read and 3 when the board cannot.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import namedtuple
from datetime import datetime, timezone

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import bureau_read  # noqa: E402 — the board's own bound (DRE-9557)
import door_reads  # noqa: E402 — today's board, door first
import epic_cap  # noqa: E402 — ONE rule for "buildable" and "follow-on"
import lane_contract  # noqa: E402 — the lanes there are
import linear_ops  # noqa: E402
import linear_teams  # noqa: E402 — the teams every read asks for (DRE-7162)
import proof_and_demo  # noqa: E402 — ONE rule for "a card is a proof"

ROOT = os.path.dirname(_HERE)
#: Resolved off this script's own directory, as `epic_cap.CAP_PATH` is.
CAP_PATH = os.path.join(ROOT, "config", "admission.json")

#: The line's tag. DRE-9951 declares it in `config/proof-reach.json` against
#: this constant.
TAG = "admission:"

#: The lane a record open at T is given when its lane today is closed: the
#: rules read only whether a lane is closed, so any open lane would do.
OPEN_AT_T = "Queued"
#: The lane a record closed at or before T is given.
CLOSED_AT_T = "Done"

_DECIDED = re.compile(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2} PT")

Count = namedtuple("Count", ("person_steps", "unproven_epics", "total"))

#: Every card open at some moment in `[$start, $end]`: created by `$end`, and
#: either still open or closed no earlier than `$start`. The filter is ONE
#: explicit `and`. With the `or` placed beside the other keys Linear answered
#: 9,282 cards on 2026-12-09, nearly every card ever filed; with the `and` it
#: answered 1,602 for 2026-10-25 to 2026-11-14 PT, in 17 requests of 100.
WINDOW_QUERY = """query($after: String, $teams: [String!]!,
                        $start: DateTimeOrDuration!, $end: DateTimeOrDuration!) {
           issues(first: 100, after: $after, includeArchived: true, filter: {and: [
             {team: {key: {in: $teams}}},
             {createdAt: {lte: $end}},
             {or: [
               {and: [{completedAt: {null: true}}, {canceledAt: {null: true}}]},
               {completedAt: {gte: $start}},
               {canceledAt: {gte: $start}}
             ]}
           ]}) { nodes {
             identifier title createdAt completedAt canceledAt state { name }
             labels { nodes { name } } parent { identifier }
             children(first: 1) { nodes { id } }
           } pageInfo { hasNextPage endCursor } } }"""


class AdmissionError(RuntimeError):
    """The cap file is missing or malformed. Raised, never defaulted: a cap
    nobody chose looks like a decision."""


# --------------------------------------------------------------------------- #
# the file                                                                     #
# --------------------------------------------------------------------------- #

def load(path: str | None = None) -> dict:
    """The cap file, validated: `cap` a positive whole number, `decided`
    `YYYY-MM-DD HH:MM PT`, and `decided_by` and `why` non-empty text."""
    path = path or CAP_PATH
    try:
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, ValueError) as e:
        raise AdmissionError(f"cannot read the admission cap at {path}: {e}") from e
    if not isinstance(doc, dict):
        raise AdmissionError(f"{path}: expected an object carrying cap, decided, "
                             "decided_by and why")
    if "cap" not in doc:
        raise AdmissionError(f"{path}: the key cap is missing")
    cap = doc["cap"]
    # bool is an int in Python; `true` is not a cap anybody chose.
    if isinstance(cap, bool) or not isinstance(cap, int) or cap < 1:
        raise AdmissionError(f"{path}: cap must be a positive whole number, not {cap!r}")
    decided = doc.get("decided")
    if not isinstance(decided, str) or not _DECIDED.fullmatch(decided):
        raise AdmissionError(f"{path}: decided must be 'YYYY-MM-DD HH:MM PT', "
                             f"not {decided!r}")
    for key in ("decided_by", "why"):
        value = doc.get(key)
        if not isinstance(value, str) or not value.strip():
            raise AdmissionError(f"{path}: {key} must be non-empty text, not {value!r}")
    return doc


# --------------------------------------------------------------------------- #
# the count                                                                    #
# --------------------------------------------------------------------------- #

def _when(value) -> datetime | None:
    """`value` — Linear's ISO text or a datetime — as an aware UTC datetime."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        moment = value
    else:
        moment = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    if moment.tzinfo is None:
        raise ValueError(f"admission: a time must carry its zone, got {value!r}")
    return moment.astimezone(timezone.utc)


def _iso(value) -> str:
    """`value` as Linear's ISO text, in UTC to the millisecond."""
    moment = _when(value)
    if moment is None:
        raise ValueError("admission: a window needs both its ends")
    return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"


def _as_of(record: dict, at: datetime) -> dict | None:
    """A copy of `record` with its lane as of `at`, or None when it did not
    exist yet. The record itself is not changed."""
    created = _when(record.get("createdAt"))
    if created is None:
        raise ValueError(f"admission: {record.get('identifier') or 'a record'} "
                         "carries no createdAt, so its lane at a past time is unknown")
    if created > at:
        return None
    closes = [t for t in (_when(record.get("completedAt")),
                          _when(record.get("canceledAt"))) if t is not None]
    if closes and min(closes) <= at:
        lane = CLOSED_AT_T
    else:
        today = epic_cap._state(record)
        lane = today if today and today not in epic_cap.CLOSED_STATES else OPEN_AT_T
    copy = dict(record)
    copy["state"] = {**(record.get("state") or {}), "name": lane}
    return copy


def _is_proof(record: dict) -> bool:
    return proof_and_demo.is_proof(record.get("title") or "")


def _parent(record: dict) -> str:
    return str(((record.get("parent") or {}).get("identifier")) or "").strip().upper()


def count(records, *, at=None) -> Count:
    """The open person-steps and the unproven epics among `records`. With
    `at`, each record is read as of that time (the module docstring's three
    rules); without it, as it stands."""
    cards = list(records or ())
    if at is not None:
        moment = _when(at)
        cards = [c for c in (_as_of(r, moment) for r in cards) if c is not None]
    person_steps = sum(1 for c in cards if epic_cap.follow_on(c) and not _is_proof(c))
    proven, waiting = set(), set()
    for c in cards:
        parent = _parent(c)
        if not parent:
            continue
        if epic_cap.buildable(c):
            proven.add(parent)
        elif _is_proof(c) and epic_cap._is_open(c):
            waiting.add(parent)
    unproven = len(waiting - proven)
    return Count(person_steps, unproven, person_steps + unproven)


def room(count: Count, cap: int) -> tuple[bool, str]:
    """Room only while the total is under the cap."""
    if count.total < cap:
        return True, f"{count.total} open is under the cap of {cap}"
    return False, f"{count.total} open is at or over the cap of {cap}"


def line(count: Count, cap: int) -> str:
    ok, _ = room(count, cap)
    return (f"{TAG} {count.total} open — {count.person_steps} person-steps + "
            f"{count.unproven_epics} unproven epics; cap {cap}; "
            f"{'room' if ok else 'no room'}")


# --------------------------------------------------------------------------- #
# the reads                                                                    #
# --------------------------------------------------------------------------- #

def open_lanes() -> list[str]:
    """Every live lane of the lane contract that is not closed."""
    return [name for name in lane_contract.lane_names()
            if name not in epic_cap.CLOSED_STATES]


def read() -> list[dict]:
    """Today's open cards, fleet-wide, off the read door's board — its
    Linear copy under a `read-fallback:` line when the door cannot answer.
    The count reads no comment; one is the fewest the board serves."""
    return door_reads.board(open_lanes(), scope="fleet",
                            max_age=bureau_read.BOARD_MAX_AGE, comments=1)


def read_between(start, end) -> list[dict]:
    """Every team card open at some moment in `[start, end]`, in any state
    today and archived ones included — exactly the records
    `count(records, at=T)` needs for any T in the range. One paged read."""
    since, until = _iso(start), _iso(end)
    if _when(since) > _when(until):
        raise ValueError(f"admission: the window starts after it ends ({since} > {until})")
    return linear_ops.gql_paged(WINDOW_QUERY, {
        "teams": linear_teams.team_keys(), "start": since, "end": until})


# --------------------------------------------------------------------------- #
# the CLI                                                                      #
# --------------------------------------------------------------------------- #

def _cmd_show(_args) -> int:
    try:
        cap = load()["cap"]
    except AdmissionError as e:
        print(f"admission: {e}", file=sys.stderr)
        return 2
    try:
        records = read()
    except Exception as e:  # noqa: BLE001 — an unread board is said, never counted as empty
        print(f"admission: the board could not be read ({type(e).__name__}: {e})",
              file=sys.stderr)
        return 3
    print(line(count(records), cap))
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="admission.py",
        description="The admission limit: open person-steps plus unproven "
                    "epics, against the cap in config/admission.json (DRE-9948).")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("show", help="print the admission line off today's board")
    args = parser.parse_args(argv)
    return {"show": _cmd_show}[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
