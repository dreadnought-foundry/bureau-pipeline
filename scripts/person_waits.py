#!/usr/bin/env python3
"""What waited on a person during one Pacific day, whether each such card is
on the CEO's own list, and how many cards sit in Hand-work (DRE-10441).

This feeds DRE-9946's first test of success — "nothing waits on a person
except the items on the CEO's own list" — and the Hand-work half of its
second. The reading card DRE-10442 (`scripts/success_reading.py`) calls
`read(day, now)` once a day, just after the Pacific day ends. This module is
READ-ONLY: it moves no card, posts no comment and writes no file.

## Two reads of the board, and one mandate read

* **The board at the reading**: `board_snapshot.take(LANES)`, through
  `board_snapshot.read_board`, its cards scrubbed by `scrub_card`. The
  snapshot's own `history` is never read: its query asks `history(last: 50)`,
  and in Linear `last: n` is the n OLDEST entries (`linear_ops`'s note on its
  `history(first: 10)` read, DRE-5034, DRE-5142), so a busy card's moves of
  the day are not in it.
* **The day's moves**: `read_day_moves(day)`, which asks Linear directly and
  on purpose (kept in `config/linear-direct-reads.json` by DRE-10451). It
  never goes through the read door's lane-history reads, its
  `linear_lane_history` copy or the `lane_history` wrapper beside it: DRE-9828
  removes the door's Linear copies, and a read through them would break with
  it. So this module imports and calls nothing in the read door's module.
* **The mandates of the Intake cards**: one `delegated_acts.mandates_for`
  call, through `epic_initiative.read` and `mandate.read`.

`read_day_moves` asks for every issue in the teams `linear_teams.team_keys()`
names that was updated at or after 00:00 PT of the day — `updatedAt: {gte}`
with no upper bound, because `updatedAt` moves with every later edit and an
upper bound would lose a card touched again after midnight — in pages of
`PAGE`, each with its `history(first: HISTORY_FIRST)`, the NEWEST entries,
newest first. A card's window covers the day when it has no next page or its
oldest entry is before 00:00 PT; every card whose window does not is asked
once more at `HISTORY_DEEP`, `DEEP_BATCH` cards a request, so one request
weighs no more than the read door's `KNOWN_ANSWERED_WEIGHT` (5,000 nodes). A
card still short at `HISTORY_DEEP` raises `Unread`: never count a card as
having not waited because its history was not read.

What a day costs, at today's board size: the board read is
`board_snapshot.take`'s paged read, pages of 100 over ~450 cards in these
lanes, about 5 requests. The day's moves are the cards touched that day,
~100 to 200 on a busy day, 2 to 4 pages of 50. A card moved or relabeled
more than 50 times in a day is rare, so the deeper read is 0 or 1 request.
About 8 to 10 requests a day in all, once a day. The `linear-budget:` line is
printed by `linear_ops`'s own atexit reporter, the one writer of that line.

## What waited on a person

A card waited when any one of these holds, and its record says which in
`when`:

1. **At the reading** (`at the reading`): in `Green Light`, `Hand-work` or
   `Triage` (`WAIT_LANES`); in any lane carrying the hold label
   `needs-human` (`hold.HOLD_LABEL`); or in `Intake` with no live mandate.
2. **A move of the day** (that entry's time in PT): an entry inside the
   Pacific day into or out of a wait lane, or adding or removing
   `needs-human`. A move out means it waited from 00:00 PT until then.
3. **Intake with no live mandate** (DRE-9946's decision 2, "Cards with no
   initiative keep waiting for him"; `scripts/mandate_intake.py`): the cards
   in `Intake` at the reading and the ones moved out of `Intake` in the day,
   all in one `mandates_for` call. A `NoMandate` waits, off his list. A live
   mandate is the act's to move, and a `hand-built` card is a session's work
   (`standards/card-quality.md`, DRE-6219): neither waits. When
   `mandates_for` raises, the reading is `Unread`.

A card counted more than once is one record, the earliest `when`.

## On the CEO's own list

The rule of the list he is sent: agent-bureau's
`console/backend/morning_briefing_ceo_lists.py`, its `waiting_on_you` block
(DRE-9964), in the 06:30 PT briefing — every open card whose description
carries a `**Kept act:**` or `**CEO sign-in:**` line on a line of its own
outside fenced code, and every card in `Green Light`, sandbox and standing
cards left out. DRE-10435 leaves out of that list an approved epic in
`Green Light` carrying `epic-queued` (`epic_cap.QUEUED_LABEL`) with neither
line: it waits on the epic cap, not on a person, so here it is no wait at
all, neither on his list nor off it. The lines are read by
`plan_ceo_steps.declared`, the one parser, and any value after
`**Kept act:**` counts, as the briefing counts it. `why` says which rule put
a record on his list: `kept act <value>`, `CEO sign-in` or `Green Light`.
Off his list, `why` names the lane and the person-mark (`operator-step`,
`needs-human` or `none`).

## Left out

`LIMITS`, returned on every result: sandbox fixtures, standing cards, a
`PROOF:` card's Hand-work (its proof run is the pipeline's, DRE-9882), the
approved epics waiting in line, and every team neither read asks. Each holds
for the board at the reading, the moves of the day and the Intake cards.

A failed read raises `Unread(reason)`: the reading prints the board half as
`not read — <reason>`, never as zero.
"""

from __future__ import annotations

import os
import re
import sys
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import admission  # noqa: E402 — the standing cards
import board_snapshot  # noqa: E402 — the board at the reading, the scrub, the read-only seam
import delegated_acts  # noqa: E402 — the Intake cards' mandates
import epic_cap  # noqa: E402 — the approved epic's waiting-in-line label
import hold  # noqa: E402 — the hold label
import linear_ops  # noqa: E402
import linear_teams  # noqa: E402 — the teams every read asks for
import mandate  # noqa: E402 — Mandate / NoMandate
import plan_ceo_steps  # noqa: E402 — the one reader of the declared lines
import proof_and_demo  # noqa: E402 — ONE rule for "a card is a proof"
import routing_verdict  # noqa: E402 — the person-marks

PT = ZoneInfo("America/Los_Angeles")

GREEN_LIGHT = "Green Light"
HAND_WORK = "Hand-work"
TRIAGE = "Triage"
INTAKE = "Intake"

#: The lanes a card waits on a person in.
WAIT_LANES = (GREEN_LIGHT, HAND_WORK, TRIAGE)

#: The board read at the reading: the snapshot's lanes, plus the two wait
#: lanes it does not read, in that order, repeats dropped.
LANES = tuple(dict.fromkeys(board_snapshot.LANES + (GREEN_LIGHT, TRIAGE)))

HOLD_LABEL = hold.HOLD_LABEL
QUEUED_LABEL = epic_cap.QUEUED_LABEL
HAND_BUILT = routing_verdict.HAND_BUILT_LABEL
OPERATOR_STEP = routing_verdict.OPERATOR_STEP_LABEL

#: A sandbox fixture, by label and by title. The briefing reads agent-bureau's
#: sandbox declarations, which this repository cannot read.
SANDBOX_LABEL = "repo:agent-bureau-demo"
SANDBOX_TITLE = "SANDBOX FIXTURE"

#: Issues per page of the day's moves, and the history depths.
PAGE = 50
HISTORY_FIRST = 50
HISTORY_DEEP = 250
#: Cards per deeper request: 20 × 250 = 5,000 nodes, the read door's
#: `KNOWN_ANSWERED_WEIGHT` (not imported: see the docstring, DRE-9828).
DEEP_BATCH = 20

AT_THE_READING = "at the reading"

_HISTORY_FIELDS = """pageInfo { hasNextPage }
         nodes { createdAt fromState { name } toState { name }
                 addedLabels { name } removedLabels { name } }"""

DAY_MOVES_QUERY = """query($teams: [String!]!, $since: DateTimeOrDuration!, $after: String) {
  issues(first: %d, after: $after, filter: {
    team: {key: {in: $teams}},
    updatedAt: {gte: $since}
  }) {
    nodes {
      identifier title description state { name }
      labels { nodes { name } }
      history(first: %d) { %s }
    }
    pageInfo { hasNextPage endCursor }
  }
}""" % (PAGE, HISTORY_FIRST, _HISTORY_FIELDS)

DEEP_QUERY = """query($team: String!, $numbers: [Float!]) {
  issues(first: %d, filter: {
    team: {key: {eq: $team}},
    number: {in: $numbers}
  }) {
    nodes { identifier history(first: %d) { %s } }
  }
}""" % (DEEP_BATCH, HISTORY_DEEP, _HISTORY_FIELDS)


def _limits() -> str:
    try:
        teams = ", ".join(linear_teams.team_keys())
    except Exception:  # an unreadable list still says what is left out
        teams = "the configured ones"
    return (
        "Left out, on the board at the reading and in the moves of the day alike "
        "(and among the Intake cards judged): sandbox fixtures, labeled "
        f"{SANDBOX_LABEL} or titled {SANDBOX_TITLE}, which are test data; standing "
        "cards, which the briefing leaves out and which never clear; a PROOF: "
        "card in Hand-work and its moves into or out of Hand-work, because its "
        "proof run is the pipeline's (it still counts toward Hand-work's size); "
        f"and an approved epic waiting in line, in Green Light carrying "
        f"{QUEUED_LABEL} with no Kept act or CEO sign-in line, which waits on the "
        f"epic cap (DRE-10435). Linear teams other than {teams} are not read."
    )


#: The sentence returned as `limits` on every result.
LIMITS = _limits()


class Unread(RuntimeError):
    """The board could not be read; the message is the reason. Never a
    clean board nobody read."""


# --------------------------------------------------------------------------- #
# small pure parts                                                             #
# --------------------------------------------------------------------------- #


def day_start(day: date) -> datetime:
    """00:00 PT of `day`, in UTC."""
    return datetime.combine(day, time(0), tzinfo=PT).astimezone(UTC)


def day_end(day: date) -> datetime:
    """00:00 PT of the day after `day`, in UTC."""
    return datetime.combine(day + timedelta(days=1), time(0), tzinfo=PT).astimezone(UTC)


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _parse(stamp) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _pt(moment: datetime) -> str:
    return f"{moment.astimezone(PT):%Y-%m-%d %H:%M} PT"


def _number(ident: str) -> tuple:
    found = re.fullmatch(r"([A-Z0-9]+)-(\d+)", str(ident or ""))
    return (found.group(1), int(found.group(2))) if found else (str(ident), 0)


def _name(node) -> str | None:
    return (node or {}).get("name") if isinstance(node, dict) else None


def _names(nodes) -> set[str]:
    return {n.get("name") for n in nodes or () if isinstance(n, dict) and n.get("name")}


def _labels(card: dict) -> set[str]:
    return _names(((card or {}).get("labels") or {}).get("nodes"))


def _lane(card: dict) -> str | None:
    return _name((card or {}).get("state"))


def labels_after(now: set, history: list, index: int) -> set:
    """The labels a card carried just after `history[index]`: its labels now,
    with every later entry undone, newest first — each `addedLabels` name
    taken off, each `removedLabels` name put back. `history` is newest first."""
    labels = set(now)
    for later in history[:index]:
        labels -= _names(later.get("addedLabels"))
        labels |= _names(later.get("removedLabels"))
    return labels


def _covered(history: dict, start: datetime) -> bool:
    if not (history.get("pageInfo") or {}).get("hasNextPage"):
        return True
    nodes = history.get("nodes") or []
    oldest = _parse(nodes[-1].get("createdAt")) if nodes else None
    return oldest is not None and oldest < start


def _excluded(card: dict, standing: frozenset) -> bool:
    """A sandbox fixture or a standing card: never a wait, never counted."""
    if SANDBOX_LABEL in _labels(card):
        return True
    if str(card.get("title") or "").startswith(SANDBOX_TITLE):
        return True
    return str(card.get("identifier") or "").strip().upper() in standing


def _declared_why(card: dict) -> str | None:
    """`kept act <value>` or `CEO sign-in` when the description declares one,
    as the briefing's `waiting_on_you` reads it (DRE-9964)."""
    lines = plan_ceo_steps.declared(card.get("description") or "")
    if plan_ceo_steps.KEPT_ACT in lines:
        return f"kept act {lines[plan_ceo_steps.KEPT_ACT]}"
    if plan_ceo_steps.SIGN_IN in lines:
        return "CEO sign-in"
    return None


def _in_line(card: dict, labels: set) -> bool:
    """An approved epic waiting in line (DRE-10435): carrying `epic-queued`,
    with neither declared line."""
    return QUEUED_LABEL in labels and _declared_why(card) is None


def _mark(labels: set) -> str:
    if OPERATOR_STEP in labels:
        return OPERATOR_STEP
    if HOLD_LABEL in labels:
        return HOLD_LABEL
    return "none"


# --------------------------------------------------------------------------- #
# the day's moves — read from Linear directly, on purpose                      #
# --------------------------------------------------------------------------- #


def read_day_moves(day: date) -> list[dict]:
    """Every card in `linear_teams.team_keys()` updated at or after 00:00 PT
    on `day`: `{"card": <scrubbed card>, "history": [<entry>, …]}`, its
    history window newest first and reaching back past 00:00 PT. Raises
    `Unread` when a card's window cannot be made to reach that far."""
    start = day_start(day)
    teams = list(linear_teams.team_keys())
    board_snapshot.assert_read_only(DAY_MOVES_QUERY)
    nodes = linear_ops.gql_paged(DAY_MOVES_QUERY, {"teams": teams, "since": _iso(start)})

    out: list[dict] = []
    short: dict[str, dict] = {}
    for node in nodes:
        scrubbed = board_snapshot.scrub_card(node)
        history = node.get("history") or {}
        record = {"card": scrubbed, "history": list(history.get("nodes") or [])}
        out.append(record)
        if not _covered(history, start):
            short[scrubbed["identifier"]] = record

    by_team: dict[str, list[str]] = {}
    for ident in short:
        by_team.setdefault(_number(ident)[0], []).append(ident)
    board_snapshot.assert_read_only(DEEP_QUERY)
    for team, idents in by_team.items():
        for i in range(0, len(idents), DEEP_BATCH):
            batch = idents[i:i + DEEP_BATCH]
            answer = linear_ops.gql(DEEP_QUERY, {
                "team": team, "numbers": [_number(x)[1] for x in batch]})
            deeper = {n.get("identifier"): n.get("history") or {}
                      for n in (answer.get("issues") or {}).get("nodes") or []}
            for ident in batch:
                history = deeper.get(ident)
                if history is None or not _covered(history, start):
                    raise Unread(f"history of {ident} does not reach back to "
                                 f"00:00 PT on {day.isoformat()}")
                short[ident]["history"] = list(history.get("nodes") or [])
    return out


# --------------------------------------------------------------------------- #
# the reading                                                                  #
# --------------------------------------------------------------------------- #


def _move_waits(card: dict, history: list, start: datetime, end: datetime):
    """Each wait a move of the day shows: `(moment, lane, why-lane, labels)`,
    where `labels` are the card's just after that entry."""
    now = _labels(card)
    proof = proof_and_demo.is_proof(card.get("title") or "")
    lane_now = _lane(card)
    for index, entry in enumerate(history):
        moment = _parse(entry.get("createdAt"))
        if moment is None or not (start <= moment < end):
            continue
        labels = labels_after(now, history, index)
        touched = [n for n in (_name(entry.get("toState")), _name(entry.get("fromState")))
                   if n in WAIT_LANES]
        if proof:
            touched = [n for n in touched if n != HAND_WORK]
        if GREEN_LIGHT in touched and _in_line(card, labels):
            touched = [n for n in touched if n != GREEN_LIGHT]
        if touched:
            lane = GREEN_LIGHT if GREEN_LIGHT in touched else touched[0]
            yield moment, lane, labels
        elif HOLD_LABEL in _names(entry.get("addedLabels")) | _names(entry.get("removedLabels")):
            yield moment, _lane_after(lane_now, history, index), labels | {HOLD_LABEL}


def _lane_after(now: str | None, history: list, index: int) -> str | None:
    """The lane the card was in just after `history[index]`."""
    lane = now
    for later in history[:index]:
        lane = _name(later.get("fromState")) or lane
    return lane


def _record(card: dict, lane: str, labels: set, when: str, moment: datetime) -> dict:
    why = _declared_why(card)
    if why is None and lane == GREEN_LIGHT:
        why = GREEN_LIGHT
    on_list = why is not None
    if not on_list:
        why = f"{lane} — {_mark(labels)}"
    return {"card": card["identifier"], "title": card.get("title") or "", "lane": lane,
            "on_list": on_list, "why": why, "when": when, "_at": moment}


def read(day: date, now: datetime) -> dict:
    """The day's reading, in the contract shared with DRE-10442."""
    start, end = day_start(day), day_end(day)
    at_reading = now if now.tzinfo else now.replace(tzinfo=UTC)
    try:
        snapshot = board_snapshot.take(LANES)
    except Exception as e:
        raise Unread(f"the board could not be read: {e}") from e
    try:
        moves = read_day_moves(day)
    except Unread:
        raise
    except Exception as e:
        raise Unread(f"the day's moves could not be read: {e}") from e

    standing = admission.standing_cards()
    found: dict[str, dict] = {}

    def keep(record: dict) -> None:
        held = found.get(record["card"])
        if held is None or record["_at"] < held["_at"]:
            found[record["card"]] = record

    hand_work: list[str] = []
    intake: dict[str, tuple[dict, datetime, str]] = {}

    for card in snapshot.get("cards") or []:
        if not card.get("identifier") or _excluded(card, standing):
            continue
        lane, labels = _lane(card), _labels(card)
        if lane == HAND_WORK:
            hand_work.append(card["identifier"])
        waits = lane in WAIT_LANES
        if lane == HAND_WORK and proof_and_demo.is_proof(card.get("title") or ""):
            waits = False
        if lane == GREEN_LIGHT and _in_line(card, labels):
            waits = False
        if waits or HOLD_LABEL in labels:
            keep(_record(card, lane, labels, AT_THE_READING, at_reading))
        if lane == INTAKE and HAND_BUILT not in labels:
            intake[card["identifier"]] = (card, at_reading, AT_THE_READING)

    for move in moves:
        card, history = move["card"], move["history"]
        if not card.get("identifier") or _excluded(card, standing):
            continue
        for moment, lane, labels in _move_waits(card, history, start, end):
            keep(_record(card, lane, labels, _pt(moment), moment))
        if HAND_BUILT in _labels(card):
            continue
        for entry in history:
            moment = _parse(entry.get("createdAt"))
            if (moment is not None and start <= moment < end
                    and _name(entry.get("fromState")) == INTAKE):
                held = intake.get(card["identifier"])
                if held is None or moment < held[1]:
                    intake[card["identifier"]] = (card, moment, _pt(moment))

    try:
        answers = delegated_acts.mandates_for([c for c, _, _ in intake.values()], on=day)
    except Exception as e:
        raise Unread(f"the Intake cards' mandates could not be read: {e}") from e
    for ident, (card, moment, when) in intake.items():
        answer = answers.get(ident)
        if isinstance(answer, mandate.Mandate):
            continue
        reason = answer.reason if isinstance(answer, mandate.NoMandate) else "not read"
        record = _record(card, INTAKE, _labels(card), when, moment)
        if not record["on_list"]:
            record["why"] = f"Intake — no live mandate: {reason}"
        keep(record)

    records = sorted(found.values(), key=lambda r: (r["_at"], _number(r["card"])))
    waiting = [{k: v for k, v in r.items() if k != "_at"} for r in records]
    return {
        "taken_at": _iso(at_reading),
        "day": day.isoformat(),
        "hand_work": {"count": len(hand_work), "cards": sorted(hand_work, key=_number)},
        "waiting": waiting,
        "off_list": [w["card"] for w in waiting if not w["on_list"]],
        "limits": LIMITS,
    }
