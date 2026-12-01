#!/usr/bin/env python3
"""One console alert lists every Triage card the repair could not fix
(DRE-8649).

Since DRE-8647 every card that arrives in Triage gets one automatic repair
(`scripts/triage_repair.py`). A card that repair could not fix waited for the
hygiene summary's hourly per-card alarm (`hygiene_triage.held_planning`), and
the CEO had to ask for the Triage cards to be fixed eight or more times. This
module raises ONE standing console alert listing those cards, and resolves it
when none is left. The 06:30 PT morning briefing (DRE-8631, epic DRE-8606)
opens with every `WARN` alert open a day or more, so the alert reaches it as
one row by that card's own rule; until then it is on the console's Alerts tab.
Nothing here waits on DRE-8606.

## Which cards

The Triage lane is read once (`board_snapshot.read_board(("Triage",))`), and
each card's WHOLE thread (`linear_ops.comment_records(card,
whole_thread=True)`). A card is listed when either holds:

* its newest pipeline-authored `🩹 triage-repair:` receipt
  (`triage_repair.receipts`) is `unfinished` or `unrepairable`
  (`LISTED_OUTCOMES`);
* its only receipt is `started` and is older than `RUNNING_HOURS` —
  `hygiene_triage.TRIAGE_REPAIR_RUNNING_HOURS`, the hygiene agent's own "no
  outcome" reading.

The read is complete only when every Triage card's thread was read to the
end; one card whose thread could not be read makes it short.

## What each run does

`settle` follows the hold-deadline alert's shape (`hold_deadline.settle`):

* one or more cards listed, complete or not: raise `NOTICE` at `WARN` through
  `pipeline_notice.raise_notice`, under the fixed `TITLE`, handed `fallback(listed)`.
  The door answers `raised` for a new alert and `repeat` for the one already
  open, so there is never more than one;
* none listed on a complete read: resolve `NOTICE`;
* none listed on a short read: call the door not at all (`UNREAD`).

The body is one line per card, oldest arrival in Triage first — its
identifier and title, why it was parked (the live hold's reason, else the
park note's first line), what the repair tried (its newest receipt's first
line) and how long it has been in Triage — and ends in `SHORT_READ_LINE` on a
short read. The run keeps no state of its own: the alert's open or resolved
state at the door is the state.

## When the door does not take it: one card for the operator (DRE-9460)

Until DRE-9460 this alert filed no fallback card, and on every run from
2026-11-22 to 2026-12-01 the door refused it — `http-403`,
`WORKFLOW_REFUSED`, "This workflow may not raise console notices." The list
reached nobody: DRE-9279, held `fix-dispute` and answered `unrepairable`, sat
eight days unannounced, and the hygiene summary's per-card alarm does not read
a `fix-dispute` card. So the raise is handed a fallback card, the precedent
Channel Watch set on the same refusal (DRE-9162, `channel_hold.FALLBACK`).
When the door refuses, cannot be reached, or the job has no OIDC token or no
URL, the client files one card titled `TITLE` in
`pipeline_notice.DEFAULT_LANE`, labeled `repo:bureau-pipeline`, `agent:ops`
and `no-code`: those labels route it OPERATOR, to the person who owns the
step, and it never lands in Triage, so the repair never takes it as an
arrival. Its description carries the same lines the alert would have.

The run comes every 15 minutes, so the card is not commented on every run.
On the refused path, with the card open, the fallback's `unchanged` reads it
(`unchanged_on`, `listed_on`): its newest pipeline-authored entry carrying the client's
`pipeline_notice.DOOR_NOTE` — its newest such comment, else its description —
and the set of cards that entry lists. The same set posts nothing (the
client's `fallback-unchanged`); a card added or gone posts one comment with the
new list. A card that cannot be read is commented on. A duplicate search that
fails files nothing (`lost`), as the client's rule is. Once the console's door
admits this workflow it answers `raised` or `repeat`, and the fallback stops
on its own.

Only the SET of identifiers is compared, on purpose: a run whose cards are
the same but whose per-card detail moved — a `started` receipt turned
`unrepairable`, an age past another day, a short read turned complete —
posts nothing, so the card's per-card lines and `SHORT_READ_LINE` can be
stale. That is the trade for a 15-minute cadence. And when Triage empties,
the run resolves at the door and leaves the open card as it is, listing cards
no longer stuck until a person closes it — Channel Watch's card has the same
shape.

**Its kind names no card.** `KIND`'s last `:` segment is not `DRE-<n>`, so
DRE-8606's Alarm Repair (DRE-8633) reads no card off it and gives it no
attempt: every card it lists has already had its one repair.

## The lines

Under `TAG`, on stdout, one per listed card and one closing line per run:

    triage-unrepaired: <DRE-n> <unfinished|unrepairable|started> in Triage since <YYYY-MM-DD HH:MM PT>
    triage-unrepaired: <n> card(s) listed · complete=<yes|no> · outcome=<word>

The word is the client's outcome (`OUTCOME_WORDS`): `raised`, `repeat` or
`escalated` from the door; `fallback-card` when the refused raise filed the
operator's card or commented on it, `fallback-unchanged` when the open card
already listed the same cards and nothing was posted, `lost` when nothing could
be filed; `resolved`, `not-open` or `resolve-refused` for a resolve; or
`unread` for a run that called the door not at all. The client's own
`pipeline-notice:` line follows the closing line whenever the door was called. `config/proof-reach.json`
declares the tag, and `config/notice-writers.json` the alert.

## Usage

    python3 scripts/triage_unrepaired.py

Exit 0 on every run that read the lane, whatever the door said; exit 1 when
the lane itself could not be read, after the closing line.
"""
from __future__ import annotations

import argparse
import contextlib
import io
import re
import sys
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Callable
from zoneinfo import ZoneInfo

import board_snapshot
import hold
import hygiene_triage
import linear_ops
import pipeline_notice
import triage_repair

TAG = "triage-unrepaired:"
NOTICE = "triage_repair:fleet:unrepaired"
KIND = f"pipeline_notice:{NOTICE}"
#: Fixed: no count and no date, so every raise names the same alert.
TITLE = "Triage cards the repair could not fix"
SEVERITY = "WARN"
SHORT_READ_LINE = ("Some Triage cards could not be read on this run, so this "
                   "list may be short.")

LANE = triage_repair.LANE
#: The receipts that say the repair is over and the card is still broken.
LISTED_OUTCOMES = (triage_repair.UNFINISHED, triage_repair.UNREPAIRABLE)
#: A `started` receipt older than this recorded no outcome: the run died.
RUNNING_HOURS = hygiene_triage.TRIAGE_REPAIR_RUNNING_HOURS

#: The outcome of a short read with nothing listed: no door call at all.
UNREAD = "unread"
#: The outcome when the client itself failed, as the client names a miss.
LOST = "lost"
#: Every word the closing line's outcome can be: the door's, the fallback's,
#: the client's miss and refused resolve, and this module's own `unread`.
OUTCOME_WORDS = ("raised", "repeat", "escalated", "fallback-card",
                 pipeline_notice.UNCHANGED, LOST, "resolved", "not-open",
                 "resolve-refused", UNREAD)

#: The card a refused raise is filed as (DRE-9460), Channel Watch's shape
#: (DRE-9162): `agent:ops` and `no-code` route it OPERATOR, never to a build
#: and never into Triage.
FALLBACK_LABELS = ("repo:bureau-pipeline", "agent:ops", "no-code")
#: A listed card's line on the alert and its fallback card opens with its
#: identifier and ` — `.
_LISTED_LINE = re.compile(r"^(?P<ident>[A-Z][A-Z0-9]*-\d+) — ", re.MULTILINE)

_PT = ZoneInfo("America/Los_Angeles")
_EARLIEST = datetime.min.replace(tzinfo=UTC)


@dataclass(frozen=True)
class Unrepaired:
    """One listed card: its identifier and title, the receipt word that lists
    it, why it was parked, what the repair tried, and when it arrived in
    Triage (None when no read gives it)."""

    ident: str
    title: str
    word: str
    parked: str
    tried: str
    arrived: datetime | None


def _now() -> datetime:
    return datetime.now(UTC)


def _first_line(body: str) -> str:
    return triage_repair._first_line(body).strip()


def _pt(when: datetime | None) -> str:
    if when is None:
        return "unknown"
    return when.astimezone(_PT).strftime("%Y-%m-%d %H:%M PT")


# ── which cards ──────────────────────────────────────────────────────────────


def listed_word(records, now: datetime) -> str | None:
    """The receipt word that lists the card, or None. Only the pipeline's
    receipts count (`triage_repair.receipts`), and the newest decides."""
    found = triage_repair.receipts(records)
    if not found:
        return None
    newest = found[-1]
    word = triage_repair.outcome_of(newest)
    if word in LISTED_OUTCOMES:
        return word
    if word == triage_repair.STARTED and len(found) == 1:
        posted = triage_repair._when(newest.get("created_at")
                                     if isinstance(newest, dict) else None)
        # A started receipt of no read time is in flight, as hygiene reads it.
        if posted is not None and now - posted >= timedelta(hours=RUNNING_HOURS):
            return word
    return None


def parked_why(records, row: dict | None) -> str:
    """Why the card was parked: the live hold's reason, else the newest park
    note's (or hold stamp's) first line."""
    ours = [r for r in records or [] if triage_repair._pipeline(r)]
    stamp = hold.read_stamp([triage_repair._body(r) for r in ours])
    if stamp is not None:
        return f"held {stamp['reason']}"
    note = triage_repair.arrival_note(ours, row)
    if note is not None:
        return _first_line(triage_repair._body(note))
    return "the card carries no park note and no hold stamp"


def unrepaired(card: dict, records, now: datetime,
               table: dict | None = None) -> Unrepaired | None:
    """The card as a listed one, or None. Pure, over the card and its whole
    thread."""
    word = listed_word(records, now)
    if word is None:
        return None
    row = triage_repair.arrival_row(card, records, table)
    return Unrepaired(
        ident=card.get("identifier") or "",
        title=" ".join((card.get("title") or "").split()),
        word=word,
        parked=parked_why(records, row),
        tried=_first_line(triage_repair._body(triage_repair.receipts(records)[-1])),
        arrived=triage_repair.arrived_at(card, records, row),
    )


def read(now: datetime) -> tuple[list[Unrepaired], bool]:
    """Every listed card in Triage, and whether every thread was read whole.
    A failed board read raises: the lane was not read at all."""
    cards, _requests = board_snapshot.read_board((LANE,))
    table = triage_repair.load_table()
    listed: list[Unrepaired] = []
    complete = True
    for card in cards:
        if not triage_repair.in_scope(card):
            continue
        ident = card.get("identifier") or ""
        try:
            records = linear_ops.comment_records(ident, whole_thread=True)
        except Exception as exc:  # noqa: BLE001 — one unread card, never the run
            print(f"{TAG} {ident} — could not read its thread ({exc}); this run's "
                  "list may be short", file=sys.stderr, flush=True)
            complete = False
            continue
        found = unrepaired(card, records, now, table)
        if found is not None:
            listed.append(found)
    return listed, complete


# ── the alert ────────────────────────────────────────────────────────────────


def _oldest_first(listed: list[Unrepaired]) -> list[Unrepaired]:
    return sorted(listed, key=lambda u: u.arrived or _EARLIEST)


def _age(arrived: datetime | None, now: datetime) -> str:
    if arrived is None:
        return "in Triage for a time no read gives"
    hours = max(0, int((now - arrived).total_seconds() // 3600))
    return f"in Triage {hours} hour{'' if hours == 1 else 's'}, since {_pt(arrived)}"


def line(item: Unrepaired, now: datetime) -> str:
    return (f"{item.ident} — {item.title} — parked: {item.parked} — "
            f"repair: {item.tried} — {_age(item.arrived, now)}")


def body(listed: list[Unrepaired], *, complete: bool, now: datetime) -> str:
    """One line per card, oldest arrival first, and `SHORT_READ_LINE` on a
    short read."""
    lines = [line(u, now) for u in _oldest_first(listed)]
    if not complete:
        lines.append(SHORT_READ_LINE)
    return "\n".join(lines)


# ── the fallback card ────────────────────────────────────────────────────────


def named(text: str) -> frozenset[str]:
    """The cards a list names: the identifier opening each line."""
    return frozenset(m.group("ident") for m in _LISTED_LINE.finditer(text or ""))


def _description(card: str) -> str:
    """The card's description, off `linear_ops.py description`'s own read (the
    read door first, else Linear), which prints it: the print is taken."""
    said = io.StringIO()
    with contextlib.redirect_stdout(said):
        linear_ops.cmd_description(card)
    return said.getvalue()


def listed_on(card: str) -> frozenset[str]:
    """The cards the open fallback card lists now: its newest pipeline-authored
    comment carrying the client's door note, else its description. A read that
    fails raises, and the client comments."""
    for record in reversed(linear_ops.comment_records(card, whole_thread=True)):
        text = triage_repair._body(record)
        if triage_repair._pipeline(record) and pipeline_notice.DOOR_NOTE in text:
            return named(text)
    return named(_description(card))


def unchanged_on(idents) -> Callable[[str], bool]:
    """`Fallback.unchanged` for this run's list: True when the open card
    already lists exactly these cards."""
    wanted = frozenset(idents)
    return lambda card: listed_on(card) == wanted


def fallback(listed: list[Unrepaired]) -> pipeline_notice.Fallback:
    """The card a refused raise is filed as: `TITLE`, for the operator, asked
    before each comment whether it already lists these cards."""
    return pipeline_notice.Fallback(
        title=TITLE, lane=pipeline_notice.DEFAULT_LANE, labels=FALLBACK_LABELS,
        unchanged=unchanged_on(u.ident for u in listed))


def settle(listed: list[Unrepaired], *, complete: bool, now: datetime) -> str:
    """The one writer of `NOTICE`. Returns the outcome and prints one line per
    listed card, then the closing line, then the client's own line."""
    listed = _oldest_first(listed)
    said = io.StringIO()
    try:
        # The client prints its line during the call; it is held and printed
        # after this run's closing line, which it follows.
        with contextlib.redirect_stdout(said):
            if listed:
                outcome = pipeline_notice.raise_notice(
                    NOTICE, severity=SEVERITY, title=TITLE,
                    body=body(listed, complete=complete, now=now),
                    fallback=fallback(listed))
            elif complete:
                outcome = pipeline_notice.resolve_notice(NOTICE)
            else:
                outcome = UNREAD
    except Exception as e:  # noqa: BLE001 — a door failure never stops the run
        print(f"{TAG} the door call for {KIND} failed — {type(e).__name__}: {e}",
              file=sys.stderr, flush=True)
        outcome = LOST
    for item in listed:
        print(f"{TAG} {item.ident} {item.word} in Triage since {_pt(item.arrived)}")
    print(f"{TAG} {len(listed)} card(s) listed · complete={'yes' if complete else 'no'} "
          f"· outcome={outcome}")
    sys.stdout.write(said.getvalue())
    sys.stdout.flush()
    return outcome


def run(now: datetime | None = None) -> int:
    now = now or _now()
    try:
        listed, complete = read(now)
    except Exception as exc:  # noqa: BLE001 — named, then the run goes red
        print(f"{TAG} the {LANE} lane could not be read ({type(exc).__name__}: {exc})",
              file=sys.stderr, flush=True)
        settle([], complete=False, now=now)
        return 1
    settle(listed, complete=complete, now=now)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.parse_args(argv)
    return run()


if __name__ == "__main__":
    sys.exit(main())
