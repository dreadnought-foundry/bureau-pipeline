#!/usr/bin/env python3
"""The acts the CEO's identities made in one Pacific day (DRE-10439, epic DRE-9946).

DRE-9946's second test of success is "seven Pacific days with zero acts by the
CEO's identities". This module counts those acts for one day, `[00:00, 24:00)`
in `America/Los_Angeles`. It reads and acts on nothing: it moves no card,
posts no comment and writes no file. The reading (DRE-10442,
`scripts/success_reading.py`) calls `day()` once for each day it reads.

## Who is recognized, and what is never committed

This repository is public, so the module commits no person's name, email or
user id, and declares none. The CEO's Linear account is recognized only by the
ids already declared in `config/green-light-reply.json`, read with
`green_light_reply.ceo_user_ids()` — the reader `green_light_reply`,
`reconcile` and `infra_question` already use. The console's signed acts are
recognized by the console's own signature (`console_receipt`), never by a
name. The console's own records of two presses — a mandate and the planner
line's order — are read where the console keeps them, through the read door:
`mandate.read()` (`/mandates`) and `bureau_read.planning_order()`
(`/planning-order`). Who pressed (`by`, `set_by`) is never printed, returned
or compared. GitHub is not read: telling the CEO's GitHub account apart would
mean writing it here.

## The eight kinds (`KINDS`)

* `linear-comment` — a comment created in the day by a declared id.
* `linear-created` — a card created in the day by a declared id.
* `linear-change` — a card history entry inside the day by a declared id;
  the same person's changes to one card in one minute count once.
* `console-answer` — a comment whose console answer receipt verifies
  (`Verifier.check_answer`). A copy carrying the same card, `sha256` and `at`
  is not counted again; the receipt's `user` is never part of the key.
* `console-groom` — a comment whose console decision receipt verifies against
  the batch its marker names, read the drain's way (`groomer.decision_match`,
  `groomer.repo_switch_match`) but never through `groomer.vouch`, which prints
  the console user of every receipt it honors.
* `console-press` — a comment by the pipeline's own Linear user, carrying no
  receipt, whose first non-blank line matches `CONSOLE_PRESS_LINE`: the
  console's Green Light Approve (`Approved by … via the console`).
* `console-mandate` — a `/mandates` record whose `at` is inside the day,
  whatever its status, named by its initiative.
* `console-order` — the planner line's order, when its `set_at` is inside the
  day, named `the planner line's order`. No order set (an empty `order`) is no
  act; an order naming cards with no `set_at` cannot be placed and is `Unread`.

A comment that is both a declared id's and a verified console receipt counts
once, as the console act.

## The press author check

`console-press` counts only comments by `linear_ops.viewer_id()`, the user of
the key this run holds. A run holding another user's key would miss every
press and read 0 with nothing saying so. So before a day is counted, the
known console Approve on `PRESS_ANCHOR_CARD` (DRE-9943, posted 2026-12-09
19:10:06 PT, `docs/auto-start-live-proof-row-reworded.md`) is read with
`linear_ops.comment_records(..., whole_thread=True)`, and it must read
`authored_by_pipeline`. Made at most once per process.

## Never a zero for a day nobody read

A failed Linear or read-door read, a mandate record or order with no readable
time, a receipt that could not be checked (`console_receipt.is_unchecked`), a
history window that may be short, an unknown viewer or a viewer that is not
the Approve's author raises `Unread(reason)`. The reading prints that day as
`not read — <reason>`, never as zero acts.

## The reads, and what a day costs

Three Linear reads, each its own module-level function and each kept on the
read ledger (`config/linear-direct-reads.json`, DRE-10451), each passed
through `board_snapshot.assert_read_only` before it is sent and scoped to the
teams `linear_teams.team_keys()` names:

* `read_comments` — the day's comments, pages of 100.
* `read_created` — the day's new cards, pages of 100.
* `read_history` — cards whose `updatedAt` is at or after 00:00 PT of the day,
  with no upper bound (a later touch moves `updatedAt` past the day), pages of
  25 cards each carrying its 100 newest history entries. A card whose window
  is full and does not reach back before the day raises `Unread`.

Plus, once per process: `viewer { id }` and DRE-9943's thread (Linear, both
existing read sites of `linear_ops`), `/mandates` and `/planning-order` (the
read door, not Linear).

An estimate, not a measurement: a day read on time costs
`ceil(C/100) + ceil(N/100) + ceil(U/25)` Linear requests, where C is the
day's comments, N its new cards and U the cards updated since 00:00 PT of
the day. At an assumed 1,500 comments, 50 new cards and 400 cards touched,
that is 15 + 1 + 16 = 32 requests, plus the once-per-process viewer and
anchor thread (about 2). Comments and new cards are bounded by the day, so a
day read late costs the same for them; U grows with every day of delay,
because cards touched since are read too — read three days late at the same
rate, about 1,600 cards, 64 history pages.

The `linear-budget:` line is printed by `linear_ops`'s own reporter at exit,
as for every reader.

## Nothing identifying is printed

No line the module returns or prints carries a user id, a name or an email.
An act is named by its card, or its initiative's name, or `the planner line's
order` (`act_name`), with its kind and its PT minute.

## CLI

    ceo_identity_acts.py day YYYY-MM-DD
        The day's result as JSON, exit 0; `not read — <reason>` on stderr and
        exit 1 when the day could not be read.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import board_snapshot  # noqa: E402
import bureau_read  # noqa: E402
import console_receipt  # noqa: E402
import green_light_reply  # noqa: E402
import groomer  # noqa: E402
import linear_ops  # noqa: E402
import linear_teams  # noqa: E402
import mandate  # noqa: E402

PT = ZoneInfo("America/Los_Angeles")

#: The eight kinds, in the contract's order (shared with DRE-10442).
KINDS = ("linear-comment", "linear-created", "linear-change", "console-answer",
         "console-groom", "console-press", "console-mandate", "console-order")

#: The first line of a console press that leaves an unsigned comment, such as
#: `Approved by [the CEO] (…) via the console`. Wider than the Approve on
#: purpose: any `<Verb> by … via the console` line counts, so a press of that
#: shape is counted rather than missed — the safe direction for this count.
CONSOLE_PRESS_LINE = re.compile(r"^[A-Z][a-z]+ by .+ via the console\.?$")

#: The card holding a known console Approve, checked before any press counts.
PRESS_ANCHOR_CARD = "DRE-9943"

#: How a `console-order` act is named.
ORDER_NAME = "the planner line's order"

ANCHOR_NOT_FOUND = (f"the known console Approve on {PRESS_ANCHOR_CARD} was not found, so "
                    "the console's author cannot be checked")
ANCHOR_OTHER_USER = ("the Linear key this run holds is not the user the console posts its "
                     f"Approve as: {PRESS_ANCHOR_CARD}'s console Approve reads as another "
                     "user's")

COMMENTS_QUERY = """query($teams: [String!]!, $start: DateTimeOrDuration!,
                         $end: DateTimeOrDuration!, $after: String) {
  comments(first: 100, after: $after, filter: {
    createdAt: {gte: $start, lt: $end},
    issue: {team: {key: {in: $teams}}}
  }) { nodes { createdAt body user { id } issue { identifier } }
       pageInfo { hasNextPage endCursor } } }"""

CREATED_QUERY = """query($teams: [String!]!, $start: DateTimeOrDuration!,
                        $end: DateTimeOrDuration!, $after: String) {
  issues(first: 100, after: $after, filter: {
    team: {key: {in: $teams}},
    createdAt: {gte: $start, lt: $end}
  }) { nodes { identifier createdAt creator { id } }
       pageInfo { hasNextPage endCursor } } }"""

#: `updatedAt` has a lower bound only: a card changed on the day and touched
#: after it reads an `updatedAt` past the day. `history(first: 100)` is the 100
#: NEWEST entries, newest first, and is not paged — `_changes` checks it.
HISTORY_QUERY = """query($teams: [String!]!, $start: DateTimeOrDuration!, $after: String) {
  issues(first: 25, after: $after, filter: {
    team: {key: {in: $teams}},
    updatedAt: {gte: $start}
  }) { nodes { identifier
               history(first: 100) { nodes { createdAt actor { id } }
                                     pageInfo { hasNextPage } } }
       pageInfo { hasNextPage endCursor } } }"""


class Unread(Exception):
    """The day could not be read. The message is the reason; never a zero."""

    @property
    def reason(self) -> str:
        return str(self)


# --------------------------------------------------------------------------- #
# process state: each door read, the anchor check and the verifier, once      #
# --------------------------------------------------------------------------- #

_state: dict = {}


def _reset() -> None:
    """Forget every once-per-process answer (tests)."""
    _state.clear()
    _state.update(verifier=None, mandates=None, order=None, anchor=None)


_reset()


def _verifier() -> console_receipt.Verifier:
    """The one `Verifier`: the console's key is fetched at most once, on the
    first receipt that needs it."""
    if _state["verifier"] is None:
        _state["verifier"] = console_receipt.Verifier()
    return _state["verifier"]


def _once(name: str, read):
    """`read()`'s answer, or the `Unread` it raised, remembered for the process."""
    if _state[name] is None:
        try:
            _state[name] = ("ok", read())
        except Unread as exc:
            _state[name] = ("unread", str(exc))
    outcome, value = _state[name]
    if outcome == "unread":
        raise Unread(value)
    return value


# --------------------------------------------------------------------------- #
# times                                                                        #
# --------------------------------------------------------------------------- #

def _moment(stamp) -> datetime | None:
    """An ISO-8601 instant, UTC when it names no offset; None when it is not one."""
    if not isinstance(stamp, str) or not stamp.strip():
        return None
    try:
        found = datetime.fromisoformat(stamp.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return found if found.tzinfo else found.replace(tzinfo=timezone.utc)


def _bounds(on: date) -> tuple[datetime, datetime]:
    """00:00 PT of `on`, and 00:00 PT of the next day."""
    on = date(on.year, on.month, on.day)
    return (datetime.combine(on, time(0), tzinfo=PT),
            datetime.combine(on + timedelta(days=1), time(0), tzinfo=PT))


def _wire(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _pt_label(moment: datetime) -> str:
    return moment.astimezone(PT).strftime("%Y-%m-%d %H:%M") + " PT"


# --------------------------------------------------------------------------- #
# the three Linear reads                                                       #
# --------------------------------------------------------------------------- #

def read_comments(on: date) -> list[dict]:
    """Every comment created in the Pacific day `on`, on the teams read."""
    start, end = _bounds(on)
    board_snapshot.assert_read_only(COMMENTS_QUERY)
    return linear_ops.gql_paged(COMMENTS_QUERY, {
        "teams": linear_teams.team_keys(), "start": _wire(start), "end": _wire(end)},
        connection="comments")


def read_created(on: date) -> list[dict]:
    """Every card created in the Pacific day `on`, with its creator."""
    start, end = _bounds(on)
    board_snapshot.assert_read_only(CREATED_QUERY)
    return linear_ops.gql_paged(CREATED_QUERY, {
        "teams": linear_teams.team_keys(), "start": _wire(start), "end": _wire(end)})


def read_history(on: date) -> list[dict]:
    """Every card updated at or after 00:00 PT of `on` — no upper bound —
    with its 100 newest history entries."""
    start, _ = _bounds(on)
    board_snapshot.assert_read_only(HISTORY_QUERY)
    return linear_ops.gql_paged(HISTORY_QUERY, {
        "teams": linear_teams.team_keys(), "start": _wire(start)})


def _linear(read, on: date, what: str) -> list[dict]:
    try:
        return read(on)
    except Exception as exc:  # noqa: BLE001 — an unread day is said, never counted
        raise Unread(f"Linear's {what} could not be read: {type(exc).__name__}: {exc}") from exc


# --------------------------------------------------------------------------- #
# the once-per-process checks and door reads                                   #
# --------------------------------------------------------------------------- #

def _first_line(body: str | None) -> str:
    for line in (body or "").splitlines():
        if line.strip():
            return line.strip()
    return ""


def _is_press(body: str | None) -> bool:
    return bool(CONSOLE_PRESS_LINE.match(_first_line(body)))


def _check_anchor() -> None:
    """The key this run holds is the user the console posts its Approve as."""
    try:
        records = linear_ops.comment_records(PRESS_ANCHOR_CARD, whole_thread=True)
    except Exception as exc:  # noqa: BLE001
        raise Unread(f"{PRESS_ANCHOR_CARD}'s thread could not be read: "
                     f"{type(exc).__name__}: {exc}") from exc
    approve = next((r for r in records or [] if _is_press(r.get("body"))), None)
    if approve is None:
        raise Unread(ANCHOR_NOT_FOUND)
    if not approve.get("authored_by_pipeline"):
        raise Unread(ANCHOR_OTHER_USER)
    return None


def _read_mandates() -> dict:
    try:
        return mandate.read()
    except Exception as exc:  # noqa: BLE001 — ReadUnknown, or anything else
        raise Unread(f"the console's mandates could not be read: "
                     f"{type(exc).__name__}: {exc}") from exc


def _read_order():
    try:
        return bureau_read.planning_order()
    except Exception as exc:  # noqa: BLE001
        raise Unread(f"the planner line's order could not be read: "
                     f"{type(exc).__name__}: {exc}") from exc


# --------------------------------------------------------------------------- #
# the count                                                                    #
# --------------------------------------------------------------------------- #

def _act(kind: str, moment: datetime, *, card: str | None = None,
         initiative: str | None = None) -> dict:
    return {"card": card, "initiative": initiative, "kind": kind, "at": _pt_label(moment)}


def act_name(act: dict) -> str:
    """How an act is named: its card, its initiative, or the planner line's order."""
    if act.get("kind") == "console-order":
        return ORDER_NAME
    return act.get("card") or act.get("initiative") or ""


def _inside(moment: datetime, start: datetime, end: datetime) -> bool:
    return start <= moment < end


def _groom_batch(body: str) -> str | None:
    """The batch the comment's marker names, read the drain's way
    (`groomer._marker_subject`), or None when it opens no marker."""
    for tag in groomer.DECISION_TAGS:
        found = groomer.decision_match(tag, body)
        if found:
            return found.group(1)
    for tag in groomer.REPO_TAGS:
        if groomer.repo_switch_match(tag, body):
            return console_receipt.NO_PROPOSAL
    return None


def _console_act(node: dict, card: str, seen_answers: set) -> str | None:
    """The console kind a comment counts as, `""` when it carries a receipt
    that counts as no act, or None when it carries no receipt at all. Raises
    `Unread` for a receipt that could not be checked."""
    body = node.get("body") or ""
    created_at = node.get("createdAt")
    if console_receipt.has_answer_trailer(body):
        why = _verifier().check_answer(body, card=card, created_at=created_at)
        if why is None:
            receipt = console_receipt.parse_answer(body)
            key = (card, receipt.sha256, receipt.at)
            if key in seen_answers:
                return ""
            seen_answers.add(key)
            return "console-answer"
        if console_receipt.is_unchecked(why):
            raise Unread(why)
        return ""
    if console_receipt.has_trailer(body):
        receipt = console_receipt.parse(body)
        if receipt is None:
            return ""
        batch = _groom_batch(body)
        if batch is None or batch != receipt.proposal:
            return ""
        why = _verifier().check(body, card=card, proposal=receipt.proposal,
                                created_at=created_at)
        if why is None:
            return "console-groom"
        if console_receipt.is_unchecked(why):
            raise Unread(why)
        return ""
    return None


def _comment_acts(nodes, start, end, ceo_ids, viewer) -> list[dict]:
    acts, seen_answers = [], set()
    for node in nodes:
        card = (node.get("issue") or {}).get("identifier")
        moment = _moment(node.get("createdAt"))
        if moment is None:
            raise Unread(f"a comment on {card or 'a card'} carries no readable time")
        if not _inside(moment, start, end):
            continue
        author = (node.get("user") or {}).get("id")
        console = _console_act(node, card, seen_answers)
        if console:
            acts.append(_act(console, moment, card=card))
            continue
        if console is None and author == viewer and _is_press(node.get("body")):
            acts.append(_act("console-press", moment, card=card))
            continue
        if author in ceo_ids:
            acts.append(_act("linear-comment", moment, card=card))
    return acts


def _created_acts(nodes, start, end, ceo_ids) -> list[dict]:
    acts = []
    for node in nodes:
        card = node.get("identifier")
        moment = _moment(node.get("createdAt"))
        if moment is None:
            raise Unread(f"{card or 'a card'} carries no readable creation time")
        if _inside(moment, start, end) and (node.get("creator") or {}).get("id") in ceo_ids:
            acts.append(_act("linear-created", moment, card=card))
    return acts


def _change_acts(nodes, start, end, ceo_ids) -> list[dict]:
    acts = []
    for node in nodes:
        card = node.get("identifier")
        history = node.get("history") or {}
        entries = history.get("nodes") or []
        moments = []
        for found in entries:
            moment = _moment(found.get("createdAt"))
            if moment is None:
                raise Unread(f"a history entry of {card} carries no readable time")
            moments.append(moment)
        if (history.get("pageInfo") or {}).get("hasNextPage") and (
                not moments or min(moments) >= start):
            raise Unread(f"{card}'s history holds more than the 100 entries read, and the "
                         "oldest read is not before the day, so changes inside the day may "
                         "lie past them")
        minutes = set()
        for found, moment in sorted(zip(entries, moments), key=lambda pair: pair[1]):
            actor = (found.get("actor") or {}).get("id")
            if actor not in ceo_ids or not _inside(moment, start, end):
                continue
            minute = moment.astimezone(timezone.utc).replace(second=0, microsecond=0)
            if (actor, minute) in minutes:
                continue
            minutes.add((actor, minute))
            acts.append(_act("linear-change", moment, card=card))
    return acts


def _mandate_acts(records_by_initiative, start, end) -> list[dict]:
    acts = []
    for records in (records_by_initiative or {}).values():
        for record in records:
            name = (record.get("initiative") or {}).get("name") or "an initiative with no name"
            moment = _moment(record.get("createdAt"))
            if moment is None:
                raise Unread(f"a mandate record of {name} carries no readable time, so it "
                             "cannot be placed in a day")
            if _inside(moment, start, end):
                acts.append(_act("console-mandate", moment, initiative=name))
    return acts


def _order_acts(order, start, end) -> list[dict]:
    set_at = getattr(order, "set_at", None)
    if set_at is None:
        # No order set is nothing pressed; an order naming cards with no set
        # time is a press nobody can place in a day — never a zero.
        if getattr(order, "order", None):
            raise Unread("the planner line's order carries no set time, so it cannot be "
                         "placed in a day")
        return []
    moment = _moment(set_at)
    if moment is None:
        raise Unread("the planner line's order carries a set time that is not a time")
    return [_act("console-order", moment)] if _inside(moment, start, end) else []


def _teams_phrase(keys) -> str:
    keys = list(keys)
    if len(keys) <= 1:
        return "".join(keys)
    return f"{', '.join(keys[:-1])} and {keys[-1]}"


def not_read() -> str:
    """The one sentence naming what the count cannot see, built at call time."""
    return (
        "Not read: GitHub, because telling the CEO's GitHub account apart would commit it to "
        "this public repository; "
        f"Linear teams other than {_teams_phrase(linear_teams.team_keys())}; "
        "console presses that leave no comment and no record the read door serves, such as "
        "a press that only moves a card; "
        "console records replaced before the day was read; "
        "acts of the operator-tools user bureau-tools, including those made at the CEO's "
        "request in chat; "
        "and acts of his Linear account outside cards: initiative, project and document "
        "edits, initiative and project updates and their comments, reactions, edits to an "
        "existing comment, and changes to cards later archived or deleted.")


def day(on: date) -> dict:
    """The acts the CEO's identities made in the Pacific day `on`, or `Unread`."""
    on = date(on.year, on.month, on.day)
    start, end = _bounds(on)
    try:
        ceo_ids = green_light_reply.ceo_user_ids()
    except Exception as exc:  # noqa: BLE001
        raise Unread(f"the CEO's declared Linear ids could not be read from "
                     f"config/{green_light_reply.CONFIG.name}: {type(exc).__name__}") from exc
    try:
        viewer = linear_ops.viewer_id()
    except Exception as exc:  # noqa: BLE001
        raise Unread(f"the pipeline's own Linear user could not be read: "
                     f"{type(exc).__name__}: {exc}") from exc
    if not viewer:
        raise Unread("the pipeline's own Linear user is unknown, so no comment can be told "
                     "apart from the pipeline's")
    _once("anchor", _check_anchor)
    comments = _linear(read_comments, on, "comments")
    created = _linear(read_created, on, "new cards")
    history = _linear(read_history, on, "card history")
    mandates = _once("mandates", _read_mandates)
    order = _once("order", _read_order)

    acts = (_comment_acts(comments, start, end, ceo_ids, viewer)
            + _created_acts(created, start, end, ceo_ids)
            + _change_acts(history, start, end, ceo_ids)
            + _mandate_acts(mandates, start, end)
            + _order_acts(order, start, end))
    acts.sort(key=lambda a: (a["at"], KINDS.index(a["kind"]), act_name(a)))
    by_kind = {kind: 0 for kind in KINDS}
    for act in acts:
        by_kind[act["kind"]] += 1
    return {"day": on.isoformat(), "total": len(acts), "by_kind": by_kind, "acts": acts,
            "not_read": not_read()}


# --------------------------------------------------------------------------- #
# the CLI                                                                      #
# --------------------------------------------------------------------------- #

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="ceo_identity_acts.py",
        description="The acts the CEO's identities made in one Pacific day (DRE-10439).")
    sub = parser.add_subparsers(dest="command", required=True)
    one = sub.add_parser("day", help="count one Pacific day's acts")
    one.add_argument("on", type=date.fromisoformat, help="the day, YYYY-MM-DD")
    args = parser.parse_args(argv)
    try:
        result = day(args.on)
    except Unread as exc:
        print(f"{args.on.isoformat()}: not read — {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
