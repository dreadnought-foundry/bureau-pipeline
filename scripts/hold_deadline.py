#!/usr/bin/env python3
"""Every hold kind has a declared due date, and one writer says when one is late
(DRE-7964).

The pipeline's three hold kinds — `proof-waiting`, `hand-work-overdue` and
`unlanded-work-watchdog` — are `kind: hold` acts in `config/pipeline-acts.json`
with `cadence_s: null`, so nothing said when one was overdue, and they sat for
weeks: the weekly agent report DRE-7960 counted 2,126.8, 338.7 and 1,060.6
hours stood still in one week. `config/hold-deadlines.json` declares, per
hold's act tag, when the pipeline chases it (`chase_after_hours`, or `null`
where the chase is the site's own existing notice on its own clock) and when
it is late (`due_hours`), with one sentence each for the chase, the clock and
why. This module is its one reader and the one writer of the late-hold alert.
`docs/hold-deadlines.md` says it in words.

## phase

`phase(tag, started, now)` is `late` from `due_at`, `chase` from `chase_at`
when the row has one, and `waiting` before either.

## settle — the one writer of the alert

A sweep site judges every hold of its kind it is responsible for and hands
`settle` the late ones, with `complete` false when any of them could not be
read on that pass:

* a non-empty list raises `hold-late:<repo>:<tag>` at `WARN` through the
  console notice door, with NO fallback card, complete or not — the title is
  `TITLE` filled in and the body one line per hold, oldest first, ending in
  `UNREAD_LINE` on a short read. Every pass raises again: the console keeps one
  alert per key, so a raise on an open alert answers `repeat` (or `escalated`)
  and refreshes its text with this pass's list;
* an empty list on a complete read resolves the key, with no recovery text;
* an empty list on a short read calls the door not at all, so the alert stays
  as the last complete pass left it, and answers `UNREAD`.

It returns the outcome — the door's word, `lost` when the door could not take
the call, `resolve-refused` when a resolve was refused — never raises out of a
door failure, and prints exactly one line under `TAG`:

    hold-deadline: <tag> repo=<repo> late=<n> cards=<ids|none> complete=<yes|no> outcome=<outcome>

A pass whose whole read did not happen does not call `settle` at all. The
door's own `pipeline-notice:` line is the one a proof reads.

## settle_holds_queued — a Hand-work card's own alert (DRE-9727)

`hold-late:<repo>:hand-work-overdue` has no card, so Alarm Repair skips it.
An alarmed Hand-work card that holds Queued work gets an alert of its own,
`hand-work-holds-queued:<repo>:<CARD>` at `WARN`, with NO fallback card: the
title is `HOLDS_QUEUED_TITLE` filled in, `holds_queued_count` reads its count
back out, and the body lists the held cards, ending in `HOLDS_SHORT_LINE`
when some Queued card's relations were not read to the end. Because the kind
ends in the card, the door serves the alert with that card.

The sweep hands every alarmed card, holding or not, and the writer:

* raises one alert per card that holds a Queued card, every pass, so the
  console refreshes its count;
* on a complete read — every Hand-work card judged and every Queued card's
  relations read to the end — reads `bureau_read.open_alerts()` once and
  resolves each open alert of this kind in this repo whose card was not
  raised on this pass: it left Hand-work, holds nothing any more, or is a
  card the sweep now stands down for (`held`), which the watchdog skips
  before it judges — the way `hand-work-overdue` already treats a held card.
  A short read resolves nothing and asks nothing; an open-alerts read that
  fails resolves nothing;
* handed `None` — the Queued lane was not read on this pass — calls the door
  not at all and asks nothing.

It returns `{card: outcome}` for each raise, never raises out of a door
failure, and prints exactly one line under `TAG`, most held first:

    hold-deadline: hand-work-holds-queued repo=<repo> queued=<read|unread> alerts=<card:n,…|none> complete=<yes|no> resolved=<cards|none>

## check

`python3 scripts/hold_deadline.py check` exits 1 naming each problem: a tag
that is not a `kind: hold` act's tag in `config/pipeline-acts.json`, a hold
tag that is not one of `TAGS`, a missing tag, a number that is not positive, a
`chase_after_hours` at or past `due_hours`, a missing sentence, or a
`hand-work-overdue` chase that differs from `config/hand-work-age.json`
`hours`. `tests/test_hold_deadline.py` runs it against the shipped files, which
is how CI runs it. `check` only reads `config/pipeline-acts.json`.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import bureau_read
import pipeline_notice

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config" / "hold-deadlines.json"
ACTS = ROOT / "config" / "pipeline-acts.json"
HAND_WORK_AGE = ROOT / "config" / "hand-work-age.json"

TAG = "hold-deadline:"
TAGS = ("proof-waiting", "hand-work-overdue", "unlanded-work-watchdog")
#: The hold whose chase is the sweep's Hand-work alarm, held equal to its hours.
HAND_WORK_TAG = "hand-work-overdue"
HOLD_KIND = "hold"
SENTENCES = ("chase", "clock", "why")

WAITING = "waiting"
CHASE = "chase"
LATE = "late"

#: The outcome of a short read with nothing late: no door call at all.
UNREAD = "unread"
#: The outcome when the door could not take the call, as the client names it.
LOST = "lost"
#: The door's word for a resolve it could not take, as the client names it.
RESOLVE_REFUSED = "resolve-refused"
SEVERITY = "WARN"
TITLE = "{n} {tag} hold(s) past their due date in {repo}"
UNREAD_LINE = ("Some holds of this kind could not be read on this pass, "
               "so this list may be short.")

#: A Hand-work card's own alert when it holds Queued work (DRE-9727): its tag,
#: the one title constant, and the line a short relations read adds.
HOLDS_QUEUED_TAG = "hand-work-holds-queued"
HOLDS_QUEUED_TITLE = ("{card} holds {n} Queued card(s) in {repo} — waiting on a "
                      "person since {since}")
HOLDS_SHORT_LINE = ("Some Queued cards' relations could not be read to the end on "
                    "this pass, so this count may be short.")
#: How the door serves a notice's kind: the key behind this prefix.
NOTICE_KIND_PREFIX = "pipeline_notice:"
_CARD_ID = re.compile(r"^DRE-\d+$")

_PT = ZoneInfo("America/Los_Angeles")


# ── the Hand-work alarm's `Kind:` leads (DRE-9290) ──────────────────────────
#
# The text a `hand-work-overdue` alarm's `Kind:` line opens with, before its
# first `—`: the group `hold_waits.py` reads the hold into. `reconcile.py`
# writes each one through these, and `hold_placement.groups()` enumerates
# them through the same code — every module-level `KIND_LEAD_` text here is
# read as a lead, so a new one with no row in `config/hold-placements.json`
# fails `hold_placement.py check`. Changing a word here changes the posted
# alarm, whose first line is its idempotency key.

#: A `PROOF:` card in Hand-work whose proof run is not in flight.
KIND_LEAD_PROOF_NOT_IN_FLIGHT = "a PROOF: card whose proof run is not in flight"
#: A `PROOF:` card held `In Review` for the operator.
KIND_LEAD_PROOF_HELD = "a PROOF: card held for the operator"


def labeled_reason(mark: str) -> str:
    """`reconcile.hand_built_reason`'s answer for a card wearing a person
    mark, the label as the card carries it."""
    return f"labeled '{mark}'"


def routed_reason(verdict: str, lane: str) -> str:
    """`reconcile.hand_built_reason`'s answer for a card in the lane a
    person's verdict sends it to."""
    return f"routed {verdict} to {lane}"


def kind_lead_operators_card(reason: str) -> str:
    """The operator's card, `reason` being `reconcile.hand_built_reason`'s
    answer."""
    return f"the operator's card, {reason}"


def kind_lead_ceo_press(lane: str) -> str:
    """A hold naming the CEO's press on a card in `lane`, outside the lane the
    return branch reads."""
    import proof_dispatch  # noqa: PLC0415 — it imports reconcile, which imports this
    import proof_record  # noqa: PLC0415

    return (f"a hold naming {proof_record.CEO_PRESS} on a card in {lane}, not "
            f"{proof_dispatch.RETURN_LANE}")


@dataclass(frozen=True)
class LateHold:
    """One hold a site read as late: its card, its clock's start, and what it
    waits on, in words."""

    ident: str
    started: datetime
    waits_on: str


def load(path: Path = CONFIG) -> dict:
    return json.loads(Path(path).read_text())


# ── the clock ───────────────────────────────────────────────────────────────


def _row(tag: str, doc: dict | None) -> dict:
    if tag not in TAGS:
        raise ValueError(f"{tag!r} is not one of {', '.join(TAGS)}")
    return (load() if doc is None else doc)[tag]


def chase_at(tag: str, started: datetime, doc: dict | None = None) -> datetime | None:
    """When the pipeline chases the hold, or None where the chase is the
    site's own existing notice on its own clock."""
    hours = _row(tag, doc)["chase_after_hours"]
    return None if hours is None else started + timedelta(hours=hours)


def due_at(tag: str, started: datetime, doc: dict | None = None) -> datetime:
    """When the hold is late."""
    return started + timedelta(hours=_row(tag, doc)["due_hours"])


def phase(tag: str, started: datetime, now: datetime, doc: dict | None = None) -> str:
    if doc is None:
        doc = load()
    if now >= due_at(tag, started, doc):
        return LATE
    chase = chase_at(tag, started, doc)
    if chase is not None and now >= chase:
        return CHASE
    return WAITING


# ── the alert ───────────────────────────────────────────────────────────────


def notice_key(repo: str, tag: str) -> str:
    return f"hold-late:{repo}:{tag}"


def _pt(when: datetime) -> str:
    return when.astimezone(_PT).strftime("%Y-%m-%d %H:%M PT")


def _line(tag: str, hold: LateHold, now: datetime, doc: dict | None) -> str:
    due = due_at(tag, hold.started, doc)
    hours = max(0, int((now - due).total_seconds() // 3600))
    return (f"{hold.ident} — since {_pt(hold.started)}, due {_pt(due)}, "
            f"{hours} hours late, waits on {hold.waits_on}")


def body(tag: str, late: list[LateHold], *, complete: bool, now: datetime,
         doc: dict | None = None) -> str:
    """One line per hold, oldest first, and `UNREAD_LINE` on a short read."""
    lines = [_line(tag, h, now, doc) for h in sorted(late, key=lambda h: h.started)]
    if not complete:
        lines.append(UNREAD_LINE)
    return "\n".join(lines)


def settle(tag: str, repo: str, late: list[LateHold], *, complete: bool,
           now: datetime, doc: dict | None = None) -> str:
    """The one writer of `hold-late:<repo>:<tag>`. Returns the outcome and
    prints exactly one `hold-deadline:` line, whatever the door does."""
    late = sorted(late, key=lambda h: h.started)
    key = notice_key(repo, tag)
    try:
        if late:
            outcome = pipeline_notice.raise_notice(
                key, severity=SEVERITY,
                title=TITLE.format(n=len(late), tag=tag, repo=repo),
                body=body(tag, late, complete=complete, now=now, doc=doc))
        elif complete:
            outcome = pipeline_notice.resolve_notice(key)
        else:
            outcome = UNREAD
    except Exception as e:  # noqa: BLE001 — a door failure never stops a sweep
        print(f"{TAG} the door call for {key} failed — {type(e).__name__}: {e}",
              file=sys.stderr, flush=True)
        outcome = LOST
    cards = ",".join(h.ident for h in late) or "none"
    print(f"{TAG} {tag} repo={repo} late={len(late)} cards={cards} "
          f"complete={'yes' if complete else 'no'} outcome={outcome}", flush=True)
    return outcome


# ── a Hand-work card's own alert (DRE-9727) ────────────────────────────────


@dataclass(frozen=True)
class HeldQueued:
    """One alarmed Hand-work card: its card, its entry, and the Queued cards
    of the repo that name it among their unmet blockers, as
    `(identifier, title)`."""

    ident: str
    started: datetime
    held: tuple[tuple[str, str], ...] = ()


def holds_queued_key(repo: str, card: str) -> str:
    return f"{HOLDS_QUEUED_TAG}:{repo}:{card}"


def _title_pattern() -> re.Pattern:
    pattern = re.escape(HOLDS_QUEUED_TITLE)
    for name, rx in (("card", r"\S+"), ("n", r"\d+"), ("repo", r"\S+"),
                     ("since", r".+")):
        pattern = pattern.replace(re.escape("{" + name + "}"), f"(?P<{name}>{rx})")
    return re.compile(f"^{pattern}$")


_HOLDS_QUEUED_TITLE_RE = _title_pattern()


def holds_queued_title(hold: HeldQueued, repo: str) -> str:
    return HOLDS_QUEUED_TITLE.format(card=hold.ident, n=len(hold.held), repo=repo,
                                     since=_pt(hold.started))


def holds_queued_count(title) -> int | None:
    """The count `HOLDS_QUEUED_TITLE` states, read back out of a title, or
    None for a title not of that shape."""
    match = _HOLDS_QUEUED_TITLE_RE.match(title) if isinstance(title, str) else None
    return int(match["n"]) if match else None


def holds_queued_body(hold: HeldQueued, repo: str, *, short: bool) -> str:
    lines = [f"{hold.ident} has waited on a person in Hand-work since "
             f"{_pt(hold.started)}, and these Queued card(s) in {repo} name it "
             "among their unmet blockers:"]
    lines += [f"{ident} — {title}" for ident, title in hold.held]
    if short:
        lines.append(HOLDS_SHORT_LINE)
    return "\n".join(lines)


def _open_cards(repo: str) -> list[str] | None:
    """The cards of this repo's open alerts of this kind, or None when the
    open alerts could not be read."""
    prefix = NOTICE_KIND_PREFIX + holds_queued_key(repo, "")
    try:
        answer = bureau_read.open_alerts()
    except Exception as e:  # noqa: BLE001 — an unread list resolves nothing
        print(f"{TAG} {HOLDS_QUEUED_TAG} open alerts unreadable — "
              f"{type(e).__name__}: {e}; nothing resolved", file=sys.stderr, flush=True)
        return None
    cards = []
    for alert in answer.get("alerts") or []:
        kind = str((alert or {}).get("kind") or "")
        card = kind[len(prefix):] if kind.startswith(prefix) else ""
        if _CARD_ID.match(card) and card not in cards:
            cards.append(card)
    return cards


def settle_holds_queued(repo: str, alarmed: list[HeldQueued] | None, *,
                        complete: bool, short: bool = False) -> dict[str, str]:
    """The one writer of `hand-work-holds-queued:<repo>:<CARD>` (the rule is
    in the module's docstring). `alarmed` is every alarmed Hand-work card, or
    None when the Queued lane was not read; `complete` false when a Hand-work
    card went unjudged; `short` when a Queued card's relations were not read
    to the end. Returns `{card: outcome}` for each raise."""
    outcomes: dict[str, str] = {}
    resolved: list[str] = []
    if alarmed is None:
        print(f"{TAG} {HOLDS_QUEUED_TAG} repo={repo} queued=unread alerts=none "
              "complete=no resolved=none", flush=True)
        return outcomes
    holding = sorted((h for h in alarmed if h.held),
                     key=lambda h: (-len(h.held), h.started, h.ident))
    for hold in holding:
        key = holds_queued_key(repo, hold.ident)
        try:
            outcomes[hold.ident] = pipeline_notice.raise_notice(
                key, severity=SEVERITY, title=holds_queued_title(hold, repo),
                body=holds_queued_body(hold, repo, short=short))
        except Exception as e:  # noqa: BLE001 — a door failure never stops a sweep
            print(f"{TAG} the door call for {key} failed — {type(e).__name__}: {e}",
                  file=sys.stderr, flush=True)
            outcomes[hold.ident] = LOST
    whole = complete and not short
    if whole:
        for card in _open_cards(repo) or ():
            if card in outcomes:
                continue  # still holds Queued work: raised above
            key = holds_queued_key(repo, card)
            try:
                outcome = pipeline_notice.resolve_notice(key)
            except Exception as e:  # noqa: BLE001 — a door failure never stops a sweep
                print(f"{TAG} the door call for {key} failed — {type(e).__name__}: {e}",
                      file=sys.stderr, flush=True)
                continue
            if outcome != RESOLVE_REFUSED:
                resolved.append(card)
    named = ",".join(f"{h.ident}:{len(h.held)}" for h in holding) or "none"
    print(f"{TAG} {HOLDS_QUEUED_TAG} repo={repo} queued=read alerts={named} "
          f"complete={'yes' if whole else 'no'} resolved={','.join(resolved) or 'none'}",
          flush=True)
    return outcomes


# ── check ───────────────────────────────────────────────────────────────────


def _positive(value) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and value > 0)


def _row_problems(tag: str, row) -> list[str]:
    if not isinstance(row, dict):
        return [f"{tag}: its row is not an object"]
    out: list[str] = []
    chase, due = row.get("chase_after_hours"), row.get("due_hours")
    if not _positive(due):
        out.append(f"{tag}: due_hours must be a positive number (got {due!r})")
    if chase is not None and not _positive(chase):
        out.append(f"{tag}: chase_after_hours must be a positive number or null "
                   f"(got {chase!r})")
    elif _positive(chase) and _positive(due) and chase >= due:
        out.append(f"{tag}: chase_after_hours {chase} is at or past due_hours {due}")
    for field in SENTENCES:
        text = row.get(field)
        if not isinstance(text, str) or not text.strip():
            out.append(f"{tag}: {field} must be a sentence")
    return out


def problems(doc, acts, hand_work_age) -> list[str]:
    """Every problem with `doc` (the hold deadlines) read against `acts` (the
    act registry) and `hand_work_age` (the Hand-work alarm's hours)."""
    if not isinstance(doc, dict):
        return ["config/hold-deadlines.json is not an object keyed by tag"]
    kinds: dict[str, str] = {}
    for act in (acts or {}).get("acts") or []:
        if isinstance(act, dict) and isinstance(act.get("tag"), str):
            kinds[act["tag"]] = act.get("kind")
    out: list[str] = []
    for tag in doc:
        kind = kinds.get(tag)
        if kind is None:
            out.append(f"{tag} is not a kind: hold act's tag in "
                       "config/pipeline-acts.json — no act carries it")
        elif kind != HOLD_KIND:
            out.append(f"{tag} is not a kind: hold act's tag in "
                       f"config/pipeline-acts.json — its act is kind: {kind}")
        elif tag not in TAGS:
            out.append(f"{tag} is a hold, but not one of the three this file "
                       f"declares ({', '.join(TAGS)})")
    for tag in TAGS:
        if tag not in doc:
            out.append(f"{tag} is missing — the file declares every one of "
                       f"{', '.join(TAGS)}")
        else:
            out.extend(_row_problems(tag, doc[tag]))
    if isinstance(doc.get(HAND_WORK_TAG), dict):
        chase = doc[HAND_WORK_TAG].get("chase_after_hours")
        hours = hand_work_age.get("hours") if isinstance(hand_work_age, dict) else None
        if not _positive(hours) or chase != hours:
            out.append(f"{HAND_WORK_TAG}: chase_after_hours {chase!r} differs from "
                       f"config/hand-work-age.json hours {hours!r}")
    return out


def check(config: Path = CONFIG, acts: Path = ACTS,
          hand_work_age: Path = HAND_WORK_AGE) -> int:
    try:
        found = problems(load(config), load(acts), load(hand_work_age))
    except (OSError, ValueError) as e:
        print(f"{TAG} a file is unreadable — {e}")
        return 1
    for p in found:
        print(f"{TAG} {p}")
    print(f"{TAG} {len(TAGS)} hold kind(s) declared, {len(found)} problem(s)")
    return 1 if found else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cmd", nargs="?", default="check", choices=["check"])
    ap.add_argument("--config", type=Path, default=CONFIG)
    ap.add_argument("--acts", type=Path, default=ACTS)
    ap.add_argument("--hand-work-age", type=Path, default=HAND_WORK_AGE)
    args = ap.parse_args(argv)
    return check(args.config, args.acts, args.hand_work_age)


if __name__ == "__main__":
    sys.exit(main())
