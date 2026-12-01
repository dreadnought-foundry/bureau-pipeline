#!/usr/bin/env python3
"""The hygiene agent's hold-end lane (DRE-9294): a hold whose wait is over is
ended once, with a receipt naming what ended it.

Discovered by the core's glob (`scripts/hygiene.py`), registered nowhere. On
2026-11-12 two groups of `scripts/hold_waits.py`'s answer (DRE-9274) waited on
something that had already happened, and nothing ended them: a blocker notice
holding up nothing open, and a `PROOF:` card's Hand-work age alarm after its
proof run started. Each hourly pass reads the cards in `Intake` and
`Hand-work` that `hygiene.in_scope` keeps, and plans one action per hold whose
wait is over:

1. **The blocker notice.** The card's newest `hyg-blocker-owner` notice for
   its current stay — its cause naming the lane the card stands in, posted
   after the card's newest entry into it (`hygiene_blockers.entered`) — with no
   `wait ended:` line after it, whose every held-up card, as
   `hygiene_blockers.read_cards` answers it and never the board, is in
   `prose_blockers.TERMINAL`. The evidence names each held-up card and its
   state.
2. **The PROOF alarm.** A `PROOF:` card in `Hand-work` whose newest
   `🚨 hand-work-overdue:` alarm since it entered the lane, with no
   `wait ended:` line after it, is followed by a `🔬 proof-run:` receipt
   (`proof_run_state.RECEIPT_MARKER`). The evidence quotes that receipt's first
   line.

Only the pipeline's own comments count: the notice, the alarm, the proof-run
receipt and the `wait ended:` line are each read only when the user the
reading key belongs to wrote them — `viewer { id }`, read once a pass through
`ctx.linear` (`hygiene_blockers.pipeline_user`), and only when a card on the
board carries a notice or an alarm.

Each action is one `hygiene.linear_comment` of hygiene's receipt under
`hygiene-hold-end`, and nothing else: it moves no card, removes no relation
and writes no label. Its body carries one line, `wait ended: <words> — <what
ended it>`, naming the hold by `hold_placement.END_WORDS` and never by its tag,
so `hold_waits.py` stops listing the hold and this lane does not read it
again. The cause names the card, the hold and its receipt's PT time, so the
core's (tag, cause) key ends each hold once.

**What it cannot decide is left for the operator.** When a held-up card's
state does not come back from the read and no other held-up card reads open,
or the viewer cannot be read (so no receipt can be judged pipeline-authored)
on a hold that may be over, nothing is posted on the card. The lane returns one
`hygiene.Left` row naming the card, the hold and each held-up card the read
did not answer; the core's summary reports a left row when it appears and when
it goes. The hold is read again every pass, with no stop, and ended on the
first pass whose read answers. A hold with a held-up card still open is not
over, and plans nothing.
"""

from __future__ import annotations

import sys
from datetime import datetime
from typing import NamedTuple
from zoneinfo import ZoneInfo

import hold_placement
import hold_waits
import hygiene
import hygiene_blockers
import linear_ops
import proof_and_demo
import proof_run_state
import prose_blockers

ACT = "hygiene-hold-end"

#: The lanes a hold is read in. Hygiene reads both and writes neither.
WAITING = hygiene_blockers.WAITING

NOTICE = hold_waits.BLOCKER_OWNER
ALARM = hold_waits.OVERDUE

_PT = ZoneInfo("America/Los_Angeles")


class Hold(NamedTuple):
    """One hold the lane may end: the card, the lane it stands in, the kind,
    the receipt that started it and when, and what it waits on — the held-up
    cards of a notice, or the proof-run receipt after an alarm."""

    card: dict
    lane: str
    kind: str
    at: datetime
    held: tuple = ()
    run: dict | None = None


# --------------------------------------------------------------------------- #
# reading a card's comments                                                    #
# --------------------------------------------------------------------------- #


# `_when` and `_pt` are deliberate copies of `hold_waits`' private helpers,
# kept in step with them: the lane reads the times that module reads.
def _when(value: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat((value or "").replace("Z", "+00:00"))
    except ValueError:
        return None


def _author(node: dict) -> str | None:
    return ((node or {}).get("user") or {}).get("id")


def _first(node: dict) -> str:
    lines = ((node or {}).get("body") or "").strip().splitlines()
    return lines[0].strip() if lines else ""


def _comments(card: dict) -> list:
    """The card's comment window, oldest first, each with a time it read."""
    nodes = [n for n in linear_ops.window_nodes(card.get("comments")) if _when(n.get("createdAt"))]
    return sorted(nodes, key=lambda n: _when(n.get("createdAt")))


def _ours(node: dict, me: str | None) -> bool:
    """Whether the pipeline wrote it. With no viewer read, any author is
    read, so the lane can still tell a hold that may be over from one that is
    not — and such a hold is left, never ended."""
    return me is None or _author(node) == me


def _ended(card: dict, kind: str, at: datetime, me: str | None) -> bool:
    """A `wait ended:` line naming `kind`'s words, newer than `at`."""
    words = hold_placement.END_WORDS[kind]
    return any(line_at is not None and line_at > at and words in named
               and (me is None or user == me)
               for line_at, user, named in hold_waits.end_lines(card))


def _stay(card: dict, lane: str) -> datetime | None:
    since, _ = hygiene_blockers.entered(card, lane)
    return since


def notice_hold(card: dict, lane: str, me: str | None) -> Hold | None:
    """The card's newest blocker notice for its current stay, unless a
    `wait ended:` line ended it. A newer notice of the stay the lane cannot
    read leaves it unjudged: `hold_waits` lists that one, and an end line
    would end it too."""
    since = _stay(card, lane)
    newest = unreadable = None
    for n in _comments(card):
        r = hold_waits.receipt_of(n, card)
        if r is None or r.kind != NOTICE or r.lane != lane:
            continue
        if since is not None and r.at <= since:
            continue
        if r.group == hold_waits.UNREADABLE:
            unreadable = r
        elif r.held and _ours(n, me):
            newest = r
    if newest is None or (unreadable is not None and unreadable.at > newest.at):
        return None
    if _ended(card, NOTICE, newest.at, me):
        return None
    return Hold(card, lane, NOTICE, newest.at, held=newest.held)


def alarm_hold(card: dict, me: str | None) -> Hold | None:
    """A `PROOF:` card's newest Hand-work age alarm of its stay, unless a
    `wait ended:` line ended it — with the first proof-run receipt after it,
    None when there is none yet."""
    if not proof_and_demo.is_proof(card.get("title")):
        return None
    since = _stay(card, hygiene.HAND_WORK)
    nodes = _comments(card)
    alarms = [n for n in nodes if _first(n).startswith(hold_waits.OVERDUE_MARK) and _ours(n, me)
              and (since is None or _when(n["createdAt"]) > since)]
    if not alarms:
        return None
    at = _when(alarms[-1]["createdAt"])
    if _ended(card, ALARM, at, me):
        return None
    runs = [n for n in nodes if _first(n).startswith(proof_run_state.RECEIPT_MARKER)
            and _ours(n, me) and _when(n["createdAt"]) > at]
    return Hold(card, hygiene.HAND_WORK, ALARM, at, run=runs[0] if runs else None)


def holds(board: hygiene.Board, ctx: hygiene.Context, me: str | None) -> list:
    """Every hold on the board this leg keeps that the lane reads."""
    out: list = []
    for lane in WAITING:
        for card in board.cards(ctx, lane):
            found = [notice_hold(card, lane, me)]
            if lane == hygiene.HAND_WORK:
                found.append(alarm_hold(card, me))
            out += [h for h in found if h is not None]
    return out


# --------------------------------------------------------------------------- #
# what the lane returns                                                        #
# --------------------------------------------------------------------------- #


def _pt(when: datetime) -> str:
    return when.astimezone(_PT).strftime("%Y-%m-%d %H:%M PT")


def _quoted(text: str) -> str:
    """A line as a receipt's evidence can carry it: one line, its spaces
    collapsed, and no empty item between its `, ` separators."""
    out = " ".join((text or "").split())
    while ", ," in out:
        out = out.replace(", ,", ",")
    return out


def _words(hold: Hold) -> str:
    return hold_placement.END_WORDS[hold.kind]


def cause(hold: Hold) -> str:
    return f"{hold.card['identifier']}, {_words(hold)} of {_pt(hold.at)}"


def ended(hold: Hold, evidence: list, what: str, ctx: hygiene.Context) -> hygiene.Action:
    line = f"{hold_placement.END_LINE} {_words(hold)} — {what}"
    why = cause(hold)
    body = hygiene.receipt(ACT, why, evidence, ctx.now, [line])
    return hygiene.Action(lane=hold.lane, target=hold.card["identifier"], act=ACT,
                          cause=why, evidence=evidence,
                          writes=[hygiene.linear_comment(hold.card, body)])


def left(hold: Hold, why: str, unread: list) -> hygiene.Left:
    ident = hold.card["identifier"]
    what = f"{_words(hold)} of {_pt(hold.at)}"
    if unread:
        cards = ", ".join(unread)
        return hygiene.Left(
            lane=hold.lane, target=ident,
            why=f"{what} — {why}: {cards}",
            recommendation=(f"read {cards} by hand; the lane reads {ident}'s hold again "
                            "every pass and ends it once every held-up card reads closed"))
    return hygiene.Left(
        lane=hold.lane, target=ident, why=f"{what} — {why}",
        recommendation=("read the pipeline's Linear user by hand; the lane reads "
                        f"{ident}'s hold again every pass"))


VIEWER_UNREAD = ("the pipeline's Linear user could not be read, so no receipt can be "
                 "judged pipeline-authored")
STATE_UNREAD = "the read did not answer the state of"


def decide(hold: Hold, states: dict, me: str | None, ctx: hygiene.Context) -> list:
    """The hold's one action, its `Left` row, or nothing."""
    if hold.kind == ALARM:
        if hold.run is None:
            return []
        if me is None:
            return [left(hold, VIEWER_UNREAD, [])]
        first = _quoted(_first(hold.run))
        return [ended(hold, [first],
                      f"its proof run started after it, the proof-run receipt of "
                      f"{_pt(_when(hold.run['createdAt']))}", ctx)]
    read = [(h, states.get(h)) for h in hold.held]
    if any(s is not None and s not in prose_blockers.TERMINAL for _, s in read):
        return []  # a held-up card is open: the wait is not over
    unread = [h for h, s in read if s is None]
    if unread:
        return [left(hold, STATE_UNREAD, unread)]
    if me is None:
        return [left(hold, VIEWER_UNREAD, [])]
    return [ended(hold, [f"{h} {s}" for h, s in read],
                  "every card it held up is closed: "
                  + ", ".join(f"{h} {s}" for h, s in read), ctx)]


def _viewer(ctx: hygiene.Context) -> str | None:
    try:
        return hygiene_blockers.pipeline_user(ctx)
    except hygiene.Forbidden:
        raise  # a refused read is a lane bug, never a skipped pass
    except Exception as e:  # noqa: BLE001 — no viewer, so nothing is ended
        print(f"hygiene: hold-end — the pipeline's Linear user could not be read: {e}",
              file=sys.stderr)
        return None


def _states(ctx: hygiene.Context, idents: list) -> dict:
    """Each held-up card's state, by identifier; a card the read did not
    answer is absent, and a read that fails answers none."""
    if not idents:
        return {}
    try:
        got = hygiene_blockers.read_cards(ctx, sorted(set(idents)))
    except hygiene.Forbidden:
        raise
    except Exception as e:  # noqa: BLE001 — unread is left, never read as closed
        print(f"hygiene: hold-end — the held-up cards could not be read: {e}", file=sys.stderr)
        return {}
    return {i: (c.get("state") or {}).get("name") for i, c in got.items()
            if (c.get("state") or {}).get("name")}


def _any_hold(board: hygiene.Board, ctx: hygiene.Context) -> bool:
    """Whether a card this leg keeps carries a notice or an alarm at all."""
    for lane in WAITING:
        for card in board.cards(ctx, lane):
            for n in _comments(card):
                r = hold_waits.receipt_of(n, card)
                if r is not None and r.kind in (NOTICE, ALARM):
                    return True
    return False


def plan(board: hygiene.Board, ctx: hygiene.Context) -> list:
    # With no notice or alarm on the board, nothing is read.
    if not _any_hold(board, ctx):
        return []
    me = _viewer(ctx)
    found = holds(board, ctx, me)
    states = _states(ctx, [h for hold in found if hold.kind == NOTICE for h in hold.held])
    out: list = []
    for hold in found:
        out += decide(hold, states, me, ctx)
    return out
