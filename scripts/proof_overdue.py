#!/usr/bin/env python3
"""A PROOF card open more than seven days, read into one of five waits (DRE-8625).

Since 2026-10-01, 59 of the 72 cards that waited more than 24 hours in
`In Review` were proof records, and on 2026-11-01 DRE-6673, DRE-6008 and
DRE-5357 still stood. Each carried `🔬 proof-waiting` holds and
`🧱 proof-record-stuck` notes, and nothing said, in one word from a fixed
list, what the proof was waiting on — so nothing could take the one action
that would move it. This module is that word's one reader. It is pure and
read-only: it writes no comment, no hold, no lane and no label, and nothing
calls it yet. The daily pass (`scripts/proof_overdue_sweep.py`) and the
action step (`scripts/proof_overdue_act.py`) read its answer, so the names
below are a contract with them. `docs/proof-overdue.md` states the rules in
plain words.

## The age

A proof is overdue when its age is more than `AGE_DAYS`. The clock starts
at the EARLIEST of the card's first `🔬 proof-run` receipt
(`proof_run_state.receipt`) and its OPEN record pull request's `createdAt`;
a card with neither is clocked from its entry into the lane it is in now,
the newest move into that lane on the card's history (its creation when the
history names none). `age_days` is a float, printed to one decimal.

## The five classes

`CLASSES`, in its order, which is also the precedence when a card's holds
and rows read more than one — the first class in it that the card reads is
the one it gets:

  * `release` — a release not yet out (`proof_release.reading`, read only
    for a card never run: no `🔬 proof-run` receipt, no record pull request
    and no record on its branch), or a named card whose shipping a row or a hold
    waits on and which is not `Done`: a `<DRE-n> shipped` needs half
    (`proof_dispatch.FIX_SHIPPED_NEEDS`), a card hold whose needs half
    opens with card ids (`proof_dispatch._card_hold`), a waiting row's
    event naming `DRE-<n> shipped` (or ships, shipping, merged, live), or a
    row's `fix: DRE-<n>` (`proof_record.row_fixes`) — or a card on one of
    its `blocks` relations that is not closed (`prose_blockers.TERMINAL`),
    the dispatcher's condition 3, which holds a first run and names no hold.
    `waits_on` is the id, or the release's tag.
  * `date` — a waiting row stamped `[not-before=<T>]`
    (`proof_record.row_not_before`), or a time-only hold
    (`proof_record.time_only`) with no waiting row behind it. `waits_on` is
    the latest such time, in UTC ISO 8601, and `not_before` the same time.
  * `press` — a press on the sandbox list (`plan_proof_reach.sandbox_presses`,
    the copy of `standards/card-quality.md`'s one list), on the sandbox, on a
    PROOF labeled `repo:agent-bureau` (`SANDBOX_REPO`). `waits_on` is the
    mutation, such as `recordLoop`.
  * `deploy` — a row's event or a hold's needs half naming a deploy: a
    deployment record, a deploy run, a service rollout. `waits_on` is the
    deploy named — its backticked command, or the clause that names it.
  * `unrepeatable` — an observation that cannot recur unattended: a history
    row (`proof_record.row_history`), a `state-gone` cause row, a hold that
    names a closed window or a finished run, or any press that is not
    `press` above — off the list, off the sandbox, on a PROOF for another
    repo, or the CEO's own (`proof_record.CEO_PRESS`). It is also read BY
    ELIMINATION (`by_elimination`) when an overdue card reads none of the
    other four: something holds it, and it is nothing the pipeline will
    wait out. `waits_on` is the criterion cut to 70 characters.

Each class takes one action, `ACTIONS`, and the action step is the one that
takes it.

## The read-through

A time-only hold the dispatcher posts to re-check its record's waiting rows
or to time a re-run (DRE-7951, `proof_dispatch.RECHECK_REASON`,
`TIMED_REASON`) is the pipeline's own timer, not what the proof waits on:
the rows it re-checks are. So a time-only hold is read as `date` only when
the record has no waiting row behind it; otherwise it is read past, and the
rows decide. A waiting row whose own event is a date still reads `date`.

## What is read

The card's open `🔬 proof-waiting` holds (`proof_record.open_holds`, over
`spoken_thread.voices`), the unmet rows of its record — read from its open
record pull request at the head, as `proof_dispatch.record_pr` and
`record_at` read it, or from its record branch at its head when none is open
— and, for a card never run, the release reading. For diagnosis only, a
record pull request that MODIFIES its one record file under `docs/` or
`architecture/` instead of adding one (DRE-5357's #3876) is still read
(`record_path`); the gate's refusal of that shape is unchanged. The states of
the cards the holds and rows name are read in one request — or, in
`BUREAU_READ=on` when the door does not hold one of them, up to one door
request per card and one Linear request for the rest (`DoorReads.states`),
the cards it answers `not-found` read by name (`_linear_named_lanes`,
DRE-9916) — and the card's `blocks` relations ride on the card's own read.

In `BUREAU_READ=on` those reads ask the read door first, at a 15-minute
max-age (`DoorReads`, DRE-8909); `docs/proof-overdue.md` says which.

Every GitHub read goes out through `read_gh` (DRE-9506): one `gh` process
per read, as `GH_READ_TOKEN` when that is set and not empty — the token
`reconcile.gh_read` swaps in, read from the environment at each call — and
as the ambient `GH_TOKEN` otherwise. Unlike `gh_read`, it never waits and
never tries again, a rate-limit refusal included: both steps that read
through it skip a refused card, and the next pass is the retry (DRE-8696,
DRE-9499). Its error is `proof_record._gh`'s, gh's stderr, so a 404 and a
refusal are told apart as before. `Counted` counts the processes a pass
starts.

`diagnose` is the judgment, over facts already read. `reading` reads them —
`gather` assembles the saved card — and `from_saved` judges a saved card, so
a card copied off the board replays after the board has moved.

## The replay

    proof_overdue.py replay --repo <slug>
    proof_overdue.py replay --fixture <path>

reads the repo's open `PROOF:` cards in every open lane, read-only — or one
saved card — and prints one line per overdue card:

    proof-overdue: DRE-<n> · <age> days · class=<class> · action=<action> · waits-on=<waits_on>

and `proof-overdue: none overdue in <slug>` when there are none. Exit 0 on a
completed read, 1 when a card could not be read, named on its own line and
never skipped silently.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess  # nosec B404 — fixed argv, the gh CLI
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bureau_read  # noqa: E402 — the read door (DRE-8909)
import card_pr  # noqa: E402 — the record pull request, found as the dispatcher finds it
import door_reads  # noqa: E402 — the card, its lane moves and its epic's children (DRE-9556)
import linear_ops  # noqa: E402
import plan_proof_reach  # noqa: E402 — the sandbox presses, the one copy of the list
import proof_and_demo  # noqa: E402 — what a PROOF title is
import proof_record  # noqa: E402 — the holds and the record's rows, read as the gate reads them
import proof_release  # noqa: E402
import proof_run_state  # noqa: E402 — the `🔬 proof-run` receipt
import prose_blockers  # noqa: E402 — the closed states a sibling's merge is read in
import spoken_thread  # noqa: E402 — who said each comment

#: Opens every line this module prints.
TAG = "proof-overdue:"
#: A proof is overdue when its age, in days, is more than this.
AGE_DAYS = 7
#: The five waits, in their order, which is also their precedence.
CLASSES = ("release", "date", "press", "deploy", "unrepeatable")
#: The one machine action each class takes.
ACTIONS = {"release": "rerun-on-release", "date": "rerun-on-date", "press": "sandbox-press",
           "deploy": "rerun-on-deploy", "unrepeatable": "split"}

#: How much of a criterion an `unrepeatable` reading names, cut as
#: `proof_record` cuts a row.
CUT = 70
#: The one repo whose proof run holds the console proof-reader, and so the
#: one whose PROOF a sandbox press is `press` on (DRE-7772).
SANDBOX_REPO = "agent-bureau"
#: The state a named card has shipped in.
SHIPPED = "Done"
#: What an elimination names when the card has no hold and no unmet row.
NOTHING_NAMED = "no hold and no unmet row names it"
REPO_MAP = Path(__file__).resolve().parent.parent / "config" / "repo-map.json"

#: A card named as shipping: `DRE-<n> shipped`, `DRE-<n>'s merge`, `DRE-<n> is live`.
_SHIPPING = re.compile(r"\b(DRE-\d+)(?:['’]s)?\s+(?:(?:is|has|to be|being|been)\s+)?"
                       r"(?:to\s+)?(?:ship(?:s|ped|ping)?|merg(?:e|es|ed|ing)|land(?:s|ed|ing)?"
                       r"|(?:goes\s+|going\s+)?live)\b", re.IGNORECASE)
_DEPLOY = re.compile(r"\b(?:re-?)?deploy[\w-]*|\broll(?:s|ed|ing)?[ -]out\b|\brollouts?\b",
                     re.IGNORECASE)
_BACKTICKED = re.compile(r"`([^`]+)`")
_CLAUSE = re.compile(r"[,;()]|\s+(?:and|or|then)\s+")
_LEAD = re.compile(r"^(?:for|on|until|after|once)\s+", re.IGNORECASE)
_PRESS = re.compile(r"\bpress(?:es|ed|ing)?\b", re.IGNORECASE)
_SANDBOX = re.compile("|".join([r"\bsandbox press\b"] + [
    rf"(?<![\w-]){re.escape(name)}(?![\w-])" for name in plan_proof_reach.SANDBOX_NAMES]),
    re.IGNORECASE)
#: A hold naming an observation whose window or run is over (DRE-7740).
_CLOSED = re.compile(r"\bclosed window|\bwindow (?:had |has )?closed\b|\bfinished run\b"
                     r"|\brun (?:had |has )?finished\b", re.IGNORECASE)
#: The tag a waiting release line names: `… newest <tag> does not carry …`,
#: `… <tag> does not carry …`, or the series of `no tag in <series> yet`.
_RELEASE_TAG = re.compile(r"^waiting — [^:]+: (?:newest )?(\S+) does not carry"
                          r"|^waiting — [^:]+: no tag in (.+?) yet")
_IDS = re.compile(r"DRE-\d+")


def _dispatch():
    """`proof_dispatch`, imported on first use: it imports `reconcile`,
    which reads `REPO` when it is imported (`main` sets it)."""
    import proof_dispatch  # noqa: PLC0415

    return proof_dispatch


def _reconcile():
    """`reconcile`, imported on first use, for the reason `_dispatch` says."""
    import reconcile  # noqa: PLC0415

    return reconcile


@dataclass(frozen=True)
class Diagnosis:
    """What an overdue PROOF card waits on, and the one action it takes."""

    card: str
    repo: str
    age_days: float
    clock_from: datetime
    cls: str
    action: str
    waits_on: str
    not_before: datetime | None
    by_elimination: bool
    evidence: str

    def line(self) -> str:
        return (f"{TAG} {self.card} · {self.age_days:.1f} days · class={self.cls} · "
                f"action={self.action} · waits-on={self.waits_on}")


# --------------------------------------------------------------------------- #
# the judgment                                                                 #
# --------------------------------------------------------------------------- #


def _time(value) -> datetime | None:
    """An aware datetime, from one or from an ISO 8601 string — or None."""
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else None
    try:
        moment = datetime.fromisoformat(str(value or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo is not None else None


def _utc(when: datetime) -> str:
    return when.astimezone(timezone.utc).isoformat()


def _first_line(text) -> str:
    return (text or "").strip().split("\n", 1)[0].strip()


def _unshipped(text: str, card: dict) -> list:
    """The cards `text` names as shipping that are not `SHIPPED`, in order."""
    states = card.get("states") or {}
    named = dict.fromkeys(m.group(1).upper() for m in _SHIPPING.finditer(text or ""))
    return [i for i in named if states.get(i) != SHIPPED]


def _deploy_named(text: str) -> str | None:
    """The deploy `text` names — its backticked command, else the clause
    holding the word — or None when it names none."""
    if not _DEPLOY.search(text or ""):
        return None
    for span in _BACKTICKED.findall(text):
        if _DEPLOY.search(span):
            return span.strip()
    for clause in _CLAUSE.split(text):
        if _DEPLOY.search(clause):
            return _LEAD.sub("", clause.strip().replace("`", ""))
    return proof_record._cut(text, CUT)


def _press(text: str, card: dict) -> tuple | None:
    """`("press", <mutation>)` for a sandbox press on the list, on the
    sandbox, on an agent-bureau PROOF; `("unrepeatable", None)` for any other
    press; None when `text` names no press."""
    ops = plan_proof_reach.sandbox_presses(text or "")
    if ops and card.get("repo") == SANDBOX_REPO and _SANDBOX.search(text):
        return "press", ops[0]
    if ops or _PRESS.search(text or ""):
        return "unrepeatable", None
    return None


def _event(result: str) -> str:
    """What a waiting row waits for: its event, without its stamp or the
    `: <what it would show>` after it — or "" for a row that does not wait."""
    return (proof_record.row_waiting(result) or "").split(": ", 1)[0].strip()


def _unmet(rows) -> list:
    """The judged rows that are neither met nor accepted, as (criterion, result)."""
    return [(c or "", r or "") for c, r in rows or ()
            if not proof_record.is_closing_row(c or "") and not proof_record.row_met(r or "")
            and not proof_record.row_accepted(r or "")]


def _row_reads(criterion: str, result: str, card: dict) -> list:
    """`(cls, waits_on, not_before, evidence)` for each class one unmet row reads."""
    evidence, cut = result.strip(), proof_record._cut(criterion, CUT)
    if proof_record.row_history(result) is not None or proof_record.row_cause(result) == "state-gone":
        return [("unrepeatable", cut, None, evidence)]
    out = [("release", i, None, evidence) for i in proof_record.row_fixes(result)
           if (card.get("states") or {}).get(i) != SHIPPED]
    event = _event(result)
    if event:
        out += [("release", i, None, evidence) for i in _unshipped(event, card)]
        stamp = proof_record.row_not_before(result)
        if stamp is not None:
            out.append(("date", _utc(stamp), stamp.astimezone(timezone.utc), evidence))
        deploy = _deploy_named(event)
        if deploy:
            out.append(("deploy", deploy, None, evidence))
    if event or criterion.lstrip("*_ ").lower().startswith("sandbox press:"):
        press = _press(f"{criterion} {event}", card)
        if press is not None:
            out.append((press[0], press[1] or cut, None, evidence))
    return out


def _observed(line: str) -> str:
    """A hold's observed half: between its mark and its last `— needs`."""
    text = line[len(proof_record.HOLD_MARK):] if line.startswith(proof_record.HOLD_MARK) else line
    return text.rpartition(" — needs")[0].strip() or text.strip()


def _hold_reads(line: str, card: dict, *, behind: bool) -> list:
    """`(cls, waits_on, not_before, evidence)` for each class one open hold
    reads. `behind` is whether the record has a waiting row behind a
    time-only hold, which is then read through (DRE-7951)."""
    dispatch = _dispatch()
    line = _first_line(line)
    until = proof_record.time_only(line)
    if until is not None:
        return [] if behind else [("date", _utc(until), until.astimezone(timezone.utc), line)]
    needs, cut = dispatch._needs_half(line), proof_record._cut(_observed(line), CUT)
    states = card.get("states") or {}
    named = list(dispatch._card_hold(line))
    shipped = dispatch._CARDS_SHIPPED.match(needs)
    named += _IDS.findall(shipped.group(0)) if shipped else []
    named += [m.group(1).upper() for m in _SHIPPING.finditer(needs)]
    out = [("release", i, None, line) for i in dict.fromkeys(named) if states.get(i) != SHIPPED]
    deploy = _deploy_named(needs)
    if deploy:
        out.append(("deploy", deploy, None, line))
    if proof_record.CEO_PRESS in line:
        out.append(("unrepeatable", cut, None, line))
    else:
        press = _press(needs, card)
        if press is not None:
            out.append((press[0], press[1] or cut, None, line))
    if _CLOSED.search(line):
        out.append(("unrepeatable", cut, None, line))
    return out


def _release_reads(release) -> list:
    """A release not yet out, off `proof_release.reading`'s `waiting` lines."""
    if release is None or getattr(release, "state", None) != "waiting":
        return []
    out = []
    for line in getattr(release, "lines", None) or []:
        if not str(line).startswith("waiting"):
            continue
        tag = _RELEASE_TAG.match(line)
        out.append(("release", next((g for g in tag.groups() if g), None) if tag
                    else proof_record._cut(line, CUT), None, line))
    return out


def _clock(card: dict) -> datetime | None:
    """The earliest of the first run and the open record, else the lane entry."""
    started = [t for t in (_time(card.get("first_run")), _time(card.get("record_opened"))) if t]
    return min(started) if started else _time(card.get("entered"))


def diagnose(card: dict, holds: list, rows: list, *, now: datetime,
             release=None) -> Diagnosis | None:
    """The card's diagnosis, or None when it is not overdue. Pure.

    `card` is the card's facts (`facts`): `identifier`, `repo` (its slug),
    `lane`, `entered`, `first_run` and `record_opened` (times, or None),
    `states` — the state of each card its holds and rows name — and
    `blockers`, each card on an open `blocks` relation with its state. `holds` are
    its open `🔬 proof-waiting` lines (`proof_record.open_holds`), `rows` its
    record's (criterion, result) pairs (`proof_record.criterion_rows`), and
    `release` the release reading for a card never run, or None."""
    clock = _clock(card)
    if clock is None:
        raise ValueError(f"{card.get('identifier')} has no time to clock its age from")
    age = (now - clock).total_seconds() / 86400
    if age <= AGE_DAYS:
        return None
    unmet = _unmet(rows)
    behind = any(proof_record.row_waiting(r) for _, r in unmet)
    reads = [read for c, r in unmet for read in _row_reads(c, r, card)]
    reads += [read for line in holds or () for read in _hold_reads(line, card, behind=behind)]
    reads += [("release", i, None, f"blocked by {i} ({state})")
              for i, state in (card.get("blockers") or {}).items()
              if state not in prose_blockers.TERMINAL]
    reads += _release_reads(release)
    found = next((cls for cls in CLASSES if any(r[0] == cls for r in reads)), None)
    if found is None:
        if unmet:
            waits_on, evidence = proof_record._cut(unmet[0][0], CUT), unmet[0][1].strip()
        elif holds:
            line = _first_line(holds[0])
            waits_on, evidence = proof_record._cut(_observed(line), CUT), line
        else:
            waits_on, evidence = NOTHING_NAMED, ""
        cls, not_before, eliminated = "unrepeatable", None, True
    else:
        of = [r for r in reads if r[0] == found]
        pick = max(of, key=lambda r: r[2]) if found == "date" else of[0]
        cls, waits_on, not_before, evidence = pick
        eliminated = False
    return Diagnosis(card=card.get("identifier") or "", repo=card.get("repo") or "",
                     age_days=age, clock_from=clock, cls=cls, action=ACTIONS[cls],
                     waits_on=waits_on, not_before=not_before, by_elimination=eliminated,
                     evidence=evidence)


# --------------------------------------------------------------------------- #
# the saved card                                                               #
# --------------------------------------------------------------------------- #


def _labels(issue: dict) -> list:
    return [n.get("name") or "" for n in (issue.get("labels") or {}).get("nodes") or []]


def _slug(issue: dict) -> str | None:
    return next((name.split(":", 1)[1] for name in _labels(issue)
                 if name.lower().startswith("repo:")), None)


def _repo_map() -> dict:
    return json.loads(REPO_MAP.read_text(encoding="utf-8"))


def _full(slug: str | None) -> str:
    """The `owner/name` a slug routes to (`config/repo-map.json`)."""
    full = _repo_map().get(slug or "")
    if not full:
        raise LookupError(f"repo:{slug} is not a slug in config/repo-map.json")
    return full


def _voices(saved: dict) -> list:
    issue = saved.get("card") or {}
    return spoken_thread.voices(saved.get("thread") or [], saved.get("viewer"),
                                card=issue.get("identifier") or "")


def _entered(issue: dict) -> str | None:
    """When the card entered the lane it is in now: its newest move into it."""
    lane = (issue.get("state") or {}).get("name")
    moves = sorted(h.get("createdAt") or "" for h in (issue.get("history") or {}).get("nodes") or []
                   if ((h.get("toState") or {}).get("name")) == lane)
    return moves[-1] if moves else issue.get("createdAt")


def facts(saved: dict) -> dict:
    """The facts `diagnose` reads off a saved card (`gather`'s shape)."""
    issue = saved.get("card") or {}
    receipts = [_time(n.get("createdAt")) for n in saved.get("thread") or []
                if proof_run_state.receipt(n.get("body") or "") is not None]
    receipts = [t for t in receipts if t is not None]
    pr = (saved.get("record") or {}).get("pr") or {}
    opened = _time(pr.get("createdAt")) if card_pr.pr_state(pr) == card_pr.OPEN else None
    blockers = {}
    for rel in (issue.get("inverseRelations") or {}).get("nodes") or []:
        other = rel.get("issue") or {}
        state = (other.get("state") or {}).get("name")
        if (rel.get("type") == "blocks" and other.get("identifier")
                and state not in prose_blockers.TERMINAL):
            blockers[other["identifier"]] = state or "unread"
    return {"identifier": issue.get("identifier") or "",
            "repo": _slug(issue) or saved.get("repo") or "",
            "labels": _labels(issue), "lane": (issue.get("state") or {}).get("name"),
            "entered": _time(_entered(issue)), "first_run": min(receipts) if receipts else None,
            "record_opened": opened, "states": dict(saved.get("states") or {}),
            "blockers": blockers}


def _rows(saved: dict) -> list:
    text = (saved.get("record") or {}).get("text")
    return (proof_record.criterion_rows(text) or []) if text else []


def from_saved(saved: dict, now: datetime | None = None) -> Diagnosis | None:
    """`diagnose` over a saved card, at `now` — or, by default, at the time
    it was saved, so a copy of the board replays as it stood."""
    now = now or _time(saved.get("saved_at"))
    if now is None:
        raise ValueError("the saved card says no time it was saved at")
    release = saved.get("release")
    if release is not None:
        release = proof_release.Reading(release.get("state"), list(release.get("lines") or []))
    return diagnose(facts(saved), proof_record.open_holds(_voices(saved)), _rows(saved),
                    now=now, release=release)


# --------------------------------------------------------------------------- #
# the reads                                                                    #
# --------------------------------------------------------------------------- #

#: How many of a card's newest lane moves its lane entry is read off — the
#: `history(first: 100)` the card's one Linear read selected until DRE-9556.
LANE_MOVES = 100
#: A repo's open PROOF cards, in every open lane — paged, because
#: `linear_ops.gql_paged` refuses a query that cannot be and a repo past 100
#: would otherwise lose the rest without a word (DRE-2681).
PROOFS_QUERY = """query($label: String!, $after: String) { issues(first: 100, after: $after,
             filter: {team: {key: {eq: "DRE"}}, title: {startsWith: "PROOF:"},
             labels: {name: {eqIgnoreCase: $label}},
             state: {type: {nin: ["completed", "canceled"]}}}) {
             pageInfo { hasNextPage endCursor } nodes { identifier } } }"""
#: What a saved card keeps of its record pull request.
PR_KEPT = ("number", "state", "createdAt", "headRefName", "headRefOid", "files")
#: The fields of the record branch's pull requests, closed ones too.
BRANCH_PR_FIELDS = "number,state,createdAt,headRefName,headRefOid,files,isCrossRepository"
#: The record pull request's fields: what the record and the clock are read
#: off — `proof_dispatch.RECORD_FIELDS` without the comments and checks only
#: a re-run reads.
RECORD_PR_FIELDS = f"url,{BRANCH_PR_FIELDS}"


class LinearReads:
    """The reads this module makes of Linear, and nothing else: the PROOF
    cards, the card, its thread and the named cards' states — and, through
    `door_reads`' copies, the card's lane entry and its epic's children, each
    read only where the decision needs it (`gather`, `with_children`), as
    `DoorReads` reads them (DRE-9556). A card with a `🔬 proof-run` receipt
    or an open record pull request costs ONE Linear request here (its thread
    and the named cards' states aside); an overdue card that never ran and
    has no record costs at most three — the card, its lane history and its
    epic's children, past 100 children a request per further hundred."""

    def proofs(self, slug: str) -> list:
        nodes = linear_ops.gql_paged(PROOFS_QUERY, {"label": f"repo:{slug}"})
        return [n["identifier"] for n in nodes if n.get("identifier")]

    def card(self, identifier: str) -> dict:
        """The card and its blockers, through `door_reads.linear_cards`
        (DRE-9556) — no lane history and no epic's children, which
        `_lane_entry` and `_epic_children` read only where they are needed."""
        return _linear_card(identifier, relations=True)

    def _lane_entry(self, identifier: str) -> dict:
        """The card's `history`, when it entered its lane: its newest
        `LANE_MOVES` lane moves, newest first, off `door_reads`' Linear copy
        (DRE-9556) — read by `gather` only when the clock falls back to the
        lane entry."""
        (moves,) = door_reads.linear_lane_history([identifier], first=LANE_MOVES)
        return moves.get("history") or {"nodes": []}

    def _epic_children(self, epic: str) -> dict:
        """The epic's children, each with its identifier, title, lane and
        labels, off `door_reads`' Linear copy (DRE-9556) — read by
        `with_children` only where the release reading needs them."""
        return {"nodes": door_reads.linear_children(epic)}

    def thread(self, identifier: str):
        return _dispatch().LinearReads().thread(identifier)

    def states(self, identifiers: list) -> dict:
        """Every named card's state, a request per `LANE_RELATIONS_CARDS` —
        the most one `proof_dispatch` read answers, past which a card would
        be absent and read as not Done."""
        dispatch = _dispatch()
        step, got = dispatch.LANE_RELATIONS_CARDS, {}
        for start in range(0, len(identifiers), step):
            got.update(dispatch.LinearReads().states(identifiers[start:start + step]))
        return got


def _linear_card(identifier: str, *, relations: bool) -> dict:
    """The card off `door_reads.linear_cards`, its comments left out — its
    epic's children are not read here (`with_children` reads them). Raises
    when Linear answers no card, so the card is named as not read."""
    nodes = door_reads.linear_cards([identifier], comments=1, relations=relations)
    if not nodes:
        raise LookupError(f"Linear answered no card for {identifier}")
    return {key: value for key, value in nodes[0].items() if key != "comments"}


#: The read door's max-age, in seconds, for every read the Proof overdue step
#: asks it for (DRE-8909): a proof is overdue after seven days and told once a
#: PT day, so a 15-minute-old answer changes nothing either step decides.
OVERDUE_MAX_AGE = 900
#: The once-a-day check's re-read (`DoorReads.told_thread`): a comment is
#: never posted on a thread older than a minute.
TOLD_MAX_AGE = 60
#: The open lanes no pipeline reader asks the door for at `scope=repo` — and
#: whether the door holds them there is agent-bureau's to say — so a PROOF
#: card in one is read from Linear, and never named to the door. The door is
#: asked for the rest: `reconcile.DOOR_WORK_LANES` and `reconcile.QUEUE_LANES`,
#: the lanes `reconcile.sweep_idle` reads there.
PROOF_LINEAR_LANES = ("Intake", "Planning", "Green Light", "Triage")
#: What a PROOF card's title opens with, as `PROOFS_QUERY` filters it.
PROOF_TITLE = "PROOF:"
#: `PROOFS_QUERY`, in `PROOF_LINEAR_LANES` only.
PROOF_LANES_QUERY = """query($label: String!, $states: [String!], $after: String) {
             issues(first: 100, after: $after,
             filter: {team: {key: {eq: "DRE"}}, title: {startsWith: "PROOF:"},
             labels: {name: {eqIgnoreCase: $label}}, state: {name: {in: $states}}}) {
             pageInfo { hasNextPage endCursor } nodes { identifier } } }"""
#: The one batch UNKNOWN that is asked again card by card.
THREAD_INCOMPLETE = "thread-incomplete"
#: The reason a door read is UNKNOWN when the door does not hold an id it was
#: asked for (a 404); the door stays in use (DRE-9769).
NOT_FOUND = "not-found"
#: The longest `not-found` lane list asked again card by card (DRE-9769);
#: a longer one is read whole from Linear, in one request, as before. Each
#: card-by-card ask is one door round trip inside the sweep's read deadline
#: (`proof_overdue_sweep.RESERVE`: about 75 s for every overdue card in the
#: pass), and a door failure stops the door for the run, so one card's lane
#: read costs at most 1 + this many door requests — the fixtures' longest
#: list (DRE-6673, 13 cards) goes to Linear as one request instead of 14.
STATES_ONE_BY_ONE_MAX = 6


def _lanes(nodes) -> dict:
    """identifier → lane name, for each node a `/cards` read answered."""
    return {n.get("identifier"): (n.get("state") or {}).get("name") for n in nodes}


#: The named cards' lanes, by number, `%d` to a request: what
#: `_linear_named_lanes` asks Linear itself for.
NAMED_LANES_QUERY = """query($numbers: [Float!]) { issues(first: %d, filter: {
             team: {key: {eq: "DRE"}}, number: {in: $numbers}}) {
             nodes { identifier state { name } } } }"""
_CARD_NUMBER = re.compile(r"^DRE-(\d+)$")


def _linear_named_lanes(identifiers) -> dict:
    """identifier → lane name for each named card, read from Linear by name,
    a request per `proof_dispatch.LANE_RELATIONS_CARDS` cards as
    `LinearReads.states` reads them. `DoorReads.states` reads here only the
    cards the read door answered `not-found` — a card of another repository,
    which the door answers only at this repo's scope (DRE-9916). A card
    Linear does not answer is absent, and a failed read raises."""
    numbers = {}
    for identifier in identifiers:
        match = _CARD_NUMBER.match(str(identifier).strip().upper())
        if match:
            numbers.setdefault(match.group(0), int(match.group(1)))
    step, got = _dispatch().LANE_RELATIONS_CARDS, {}
    asked = list(numbers.values())
    for start in range(0, len(asked), step):
        data = linear_ops.gql(NAMED_LANES_QUERY % step, {"numbers": asked[start:start + step]})
        got.update(_lanes(n for n in ((data or {}).get("issues") or {}).get("nodes") or ()
                          if n.get("identifier")))
    return got


class DoorReads(LinearReads):
    """`LinearReads`, asked of the read door first in `BUREAU_READ=on`
    (DRE-8909). In `off` and `shadow` every read is `LinearReads`' own.

    `proofs` is ONE `scope=repo` board read (`proof-overdue-board`) and ONE
    Linear query, `_linear_lane_proofs`. A DOOR CARD — one that FRESH board
    read returned — has its card and thread served off ONE `comments=all`
    cards read for every door card (`proof-overdue-cards`), held for the
    process. When that cards read is `thread-incomplete`, and only then, each
    card is asked again on its own the first time it is read
    (`proof-overdue-card`). Every other card, and every card a read could not
    serve, reads through `LinearReads` and is not named to the door again.
    The door answers a 404 for an id it does not hold, which the client reads
    as `not-found` with the door still in use (DRE-9769); an answer missing
    an id stops the door for the run. A `linear-hold` on that batch reads no
    card through Linear: it is raised for every door card, which is named as
    not read. The lanes `states` reads are the one read that names cards
    beyond the door cards: ONE list read (`proof-overdue-states`), asked again
    card by card on `not-found` when the list holds 2 to
    `STATES_ONE_BY_ONE_MAX` cards (`proof-overdue-state`), each card it
    answers `not-found` read by name (`_linear_named_lanes`), and none the
    proofs board read already holds named again. The door's node
    carries no lane history and no epic's children: `_lane_entry` reads the
    card's lane moves off the door's `lane-history` read and `_epic_children`
    the epic's children off its `children` read (DRE-9556), each at repo
    scope, only where the decision needs it (`gather`, `with_children`), and
    each falling back to Linear only through its `door_reads.linear_*` copy,
    named by its `read-fallback:` line. Every door request sends
    `OVERDUE_MAX_AGE` (the once-a-day re-read `TOLD_MAX_AGE`); each
    `bureau_read` request this class makes itself prints one
    `reconcile.door_read_line`."""

    def __init__(self):
        self.door_cards: list | None = None
        self._batch: dict | None = None
        self._batch_reason: str | None = None
        self._nodes: dict = {}
        self._held: dict = {}
        self._viewer: str | None = None
        #: identifier → lane for every card the FRESH proofs board read held.
        self._board_lanes: dict = {}
        #: The `linear-hold` the batch read answered, raised for every door card.
        self._batch_held: bureau_read.ReadUnknown | None = None

    @staticmethod
    def _on() -> bool:
        return bureau_read.mode() == "on"

    @staticmethod
    def _asked(decision: str, read, *args, max_age: int = OVERDUE_MAX_AGE, **kwargs):
        """One door request and its `read-door: read decision=…` line, printed
        when it was sent — a door already stopped for the run sends nothing,
        and the client's `read-fallback:` line names that. Re-raises UNKNOWN."""
        sent = bureau_read.enabled()
        try:
            answer = read(*args, max_age=max_age, **kwargs)
        except bureau_read.ReadUnknown as error:
            if sent:
                _reconcile().door_read_line(decision, max_age, error=error)
            raise
        if sent:
            _reconcile().door_read_line(decision, max_age, read=answer)
        return answer

    def _viewer_id(self) -> str | None:
        """Who this process's Linear key is, read once: the door's viewer is
        the console's key, and is never used for authorship."""
        if self._viewer is None:
            self._viewer = linear_ops.viewer_id()
        return self._viewer

    def proofs(self, slug: str) -> list:
        if not self._on():
            return super().proofs(slug)
        reconcile = _reconcile()
        try:
            read = self._asked("proof-overdue-board", bureau_read.board,
                               reconcile.DOOR_WORK_LANES + reconcile.QUEUE_LANES, scope="repo")
        except bureau_read.ReadUnknown as held:
            # The client names every refusal but a skip; a `linear-hold`
            # reads the Linear list too — the step has no phase to skip — so
            # it is named here, before that read (DRE-9823).
            if held.skip:
                bureau_read.note_fallback("board", held.reason)
            return super().proofs(slug)
        label = f"repo:{slug}".lower()
        door = [n["identifier"] for n in read.nodes if n.get("identifier")
                and (n.get("title") or "").startswith(PROOF_TITLE)
                and label in (name.lower() for name in _labels(n))]
        self.door_cards = list(dict.fromkeys(door))
        self._board_lanes = {i: lane for i, lane in _lanes(read.nodes).items() if i and lane}
        return list(dict.fromkeys(self.door_cards + self._linear_lane_proofs(slug)))

    def _linear_lane_proofs(self, slug: str) -> list:
        nodes = linear_ops.gql_paged(PROOF_LANES_QUERY, {"label": f"repo:{slug}",
                                                         "states": list(PROOF_LINEAR_LANES)})
        return [n["identifier"] for n in nodes if n.get("identifier")]

    def _door_node(self, identifier: str) -> dict | None:
        """The door's node for a door card, or None — then it reads through
        `LinearReads`. At most one batch read and one read per card."""
        if not self._on() or identifier not in (self.door_cards or ()):
            return None
        if identifier in self._nodes:
            return self._nodes[identifier]
        if self._batch is None:
            self._batch = {}
            try:
                read = self._asked("proof-overdue-cards", bureau_read.cards,
                                   sorted(self.door_cards), comments="all", relations=True)
            except bureau_read.ReadUnknown as error:
                self._batch_reason = error.reason
                if error.skip:
                    self._batch_held = error
            else:
                self._batch = {n.get("identifier"): n for n in read.nodes}
        if self._batch_held is not None:
            raise self._batch_held
        node = self._batch.get(identifier)
        if node is None and self._batch_reason == THREAD_INCOMPLETE:
            try:
                read = self._asked("proof-overdue-card", bureau_read.cards, [identifier],
                                   comments="all", relations=True)
            except bureau_read.ReadUnknown:
                pass
            else:
                node = read.nodes[0] if read.nodes else None
        self._nodes[identifier] = node
        return node

    def card(self, identifier: str) -> dict:
        node = self._door_node(identifier)
        if node is None:
            return super().card(identifier)
        return {key: value for key, value in node.items() if key != "comments"}

    def thread(self, identifier: str):
        node = self._door_node(identifier)
        if node is None:
            got = super().thread(identifier)
        else:
            got = linear_ops.window_nodes(node.get("comments")), self._viewer_id()
        if self._on():
            self._held[identifier] = got
        return got

    def states(self, identifiers: list) -> dict:
        """Each named card's lane, off ONE door read of the list
        (`proof-overdue-states`). A card whose lane the proofs board read
        (`proofs`) already holds takes that lane and is not named again. The
        door answers a whole list `not-found` when it does not hold one id
        on it — a card in another repo it never answers at `scope=repo` —
        and the door stays in use, so a list of 2 to `STATES_ONE_BY_ONE_MAX`
        cards is then asked again card by card (`proof-overdue-state`,
        DRE-9769). Each card the door answers `not-found` — a list of one
        card included — is read by name, in one `_linear_named_lanes` call,
        and never through the door's Linear copy (DRE-9916). A one-card ask
        with any other reason stops the asking: that card and every card not
        yet asked go to Linear through `LinearReads.states`. Any other reason
        on the list, or a list longer than `STATES_ONE_BY_ONE_MAX` answered
        `not-found`, reads it all through `LinearReads.states` in one
        request. Only those reads of the copy print a `read-fallback:` line:
        a `not-found` that is asked again or read by name is asked through
        `door_reads._or_kept`, which raises it unnamed (DRE-9929)."""
        if not self._on() or not identifiers:
            return super().states(identifiers)
        got = {i: self._board_lanes[i] for i in identifiers if i in self._board_lanes}
        asked = [i for i in identifiers if i not in got]
        if not asked:
            return got
        # A list of up to `STATES_ONE_BY_ONE_MAX` cards answered `not-found` is
        # asked again card by card or read by name, never through the door's
        # Linear copy, so it is kept: no fallback is named (DRE-9929). A
        # longer one reads whole through that copy and keeps its line.
        try:
            if len(asked) > STATES_ONE_BY_ONE_MAX:
                read = self._asked("proof-overdue-states", bureau_read.cards, asked,
                                   relations=False)
            else:
                read = self._asked("proof-overdue-states", door_reads._or_kept, "cards",
                                   NOT_FOUND, asked, relations=False)
        except bureau_read.ReadUnknown as error:
            reason = error.reason
        else:
            got.update(_lanes(read.nodes))
            return got
        # Read after the handler, as `_states_one_by_one` reads: a `not-found`
        # is never a skip, and the client has named any other reason already.
        if reason != NOT_FOUND or len(asked) > STATES_ONE_BY_ONE_MAX:
            got.update(super().states(asked))
        elif len(asked) == 1:
            got.update(_linear_named_lanes(asked))
        else:
            got.update(self._states_one_by_one(asked))
        return got

    def _states_one_by_one(self, identifiers: list) -> dict:
        got, named, linear = {}, [], []
        for at, identifier in enumerate(identifiers):
            try:
                read = self._asked("proof-overdue-state", door_reads._or_kept, "cards",
                                   NOT_FOUND, [identifier], relations=False)
            except bureau_read.ReadUnknown as error:
                if error.reason != NOT_FOUND:
                    linear.extend(identifiers[at:])
                    break
                named.append(identifier)
            else:
                got.update(_lanes(read.nodes))
        if named:
            got.update(_linear_named_lanes(named))
        if linear:
            got.update(super().states(linear))
        return got

    def _lane_entry(self, identifier: str) -> dict:
        """The card's `history`, when it entered its lane — read only for a
        card the clock is read off its lane entry for (`gather`): its newest
        `LANE_MOVES` lane moves, newest first, off the door's `lane-history`
        read at repo scope, else its Linear copy (DRE-9556). The lane entry
        is the NEWEST move into the lane, so an answer holding fewer moves
        than the card made (`hasNextPage`) still holds it, as Linear's
        newest 100 entries did. A `linear-hold` is raised. A card the door
        does not serve — one in `PROOF_LINEAR_LANES`, or one its cards read
        did not answer — is never named to the door: `LinearReads` reads it."""
        if not self._serves(identifier):
            return super()._lane_entry(identifier)
        (moves,) = door_reads.lane_history([identifier], max_age=OVERDUE_MAX_AGE,
                                           first=LANE_MOVES, scope="repo")
        return moves.get("history") or {"nodes": []}

    def _serves(self, identifier: str) -> bool:
        """Is `identifier` a door card the door has not failed to serve? In
        `off` and `shadow` no card is."""
        return (self._on() and identifier in (self.door_cards or ())
                and self._nodes.get(identifier, True) is not None)

    def _epic_children(self, epic: str) -> dict:
        """The epic's children, each with its identifier, title, lane and
        labels — read only where the release reading needs them
        (`with_children`): off the door's `children` read at repo scope,
        archived children left out, else its Linear copy (DRE-9556). A
        `linear-hold` is raised."""
        return {"nodes": door_reads.children(epic, max_age=OVERDUE_MAX_AGE, scope="repo",
                                             include_archived=False)}

    def held(self, identifier: str):
        """The `(nodes, viewer)` this process served for the card's thread in
        mode `on`, or None."""
        return self._held.get(identifier)

    def told_thread(self, identifier: str):
        """`(nodes, viewer)` off a `TOLD_MAX_AGE` door read
        (`proof-overdue-told`) of a card the door served, or None: in `off`
        and `shadow`, for any other card, and on UNKNOWN."""
        if not self._on() or self._nodes.get(identifier) is None:
            return None
        try:
            read = self._asked("proof-overdue-told", bureau_read.cards, [identifier],
                               comments="all", relations=False, max_age=TOLD_MAX_AGE)
        except bureau_read.ReadUnknown:
            return None
        if not read.nodes:
            return None
        return linear_ops.window_nodes(read.nodes[0].get("comments")), self._viewer_id()


#: The token a read goes out on when it is set and not empty (DRE-9506).
READ_TOKEN = "GH_READ_TOKEN"


def read_gh(args: list) -> str:
    """`gh <args>`'s stdout, or RuntimeError with gh's stderr — one process,
    as `GH_READ_TOKEN` when it is set, with no wait and no second attempt."""
    token = os.environ.get(READ_TOKEN)
    env = {**os.environ, "GH_TOKEN": token} if token else None
    try:
        done = subprocess.run(["gh", *args], capture_output=True, text=True,  # nosec B603 B607
                              check=False, timeout=60, env=env)
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f"{type(exc).__name__}: {exc}") from exc
    if done.returncode != 0:
        raise RuntimeError((done.stderr or done.stdout or f"gh exited {done.returncode}").strip())
    return done.stdout


def reads_on(env=None) -> str:
    """The token `read_gh` reads on, by its variable's name — never the bot
    behind it, which the step cannot see."""
    return (READ_TOKEN if (os.environ if env is None else env).get(READ_TOKEN)
            else f"GH_TOKEN ({READ_TOKEN} unset)")


class Counted:
    """A `gh` callable, counting each read handed to it. Over `read_gh`, which
    never retries, a read and a `gh` process are the same thing."""

    def __init__(self, gh=None):
        self.gh, self.count = gh or read_gh, 0

    def __call__(self, args) -> str:
        self.count += 1
        return self.gh(args)


def record_path(files) -> str | None:
    """The record a pull request carries, for diagnosis: the one `.md` file
    it ADDS under `proof_record.RECORD_DIRS` (`proof_record.find_record`), or
    else the one it MODIFIES there — a shape the gate still refuses."""
    path, _ = proof_record.find_record(files)
    if path is not None or not isinstance(files, list):
        return path
    modified = [f["path"] for f in files
                if isinstance(f, dict) and isinstance(f.get("path"), str)
                and f["path"].startswith(proof_record.RECORD_DIRS) and f["path"].endswith(".md")
                and f.get("changeType") == "MODIFIED"]
    return modified[0] if len(modified) == 1 else None


def _kept(pr: dict | None) -> dict | None:
    if not pr:
        return None
    return {key: pr.get(key) for key in PR_KEPT}


def _record(identifier: str, full: str, description: str, gh) -> dict:
    """The record, read on its open pull request at the head — as
    `proof_dispatch.record_pr` and `record_at` read it — or on its branch at
    its head: the record the branch's newest pull request carries
    (`record_path`), else the one `.md` the branch adds over the default
    branch (`proof_record.branch_record`, DRE-9598) — the record the
    dispatcher reads, never the card's `**Files:**` line, so `description`
    is no longer read. The compare goes through `gh`, one more counted read.
    A branch GitHub says is gone is no record; any other failed read raises,
    and the card is named as not read."""
    dispatch = _dispatch()
    branch = f"agent/{identifier}-proof-record"
    pr = card_pr.find(identifier, branch=branch, repo=full, fields=RECORD_PR_FIELDS, run=gh)
    if pr and card_pr.pr_state(pr) == card_pr.OPEN:
        head, path = pr.get("headRefOid"), record_path(pr.get("files"))
    else:
        try:
            ref = json.loads(gh(["api", f"repos/{full}/git/ref/heads/{branch}"]) or "null")
        except Exception as error:  # noqa: BLE001 — a 404 is GitHub's answer
            if dispatch._NOT_FOUND.search(str(error)):
                return {"pr": _kept(pr), "branch": branch, "head": None, "path": None,
                        "text": None}
            raise
        head = ((ref or {}).get("object") or {}).get("sha")
        listed = json.loads(gh(["pr", "list", "--repo", full, "--head", branch, "--state", "all",
                                "--json", BRANCH_PR_FIELDS]) or "[]")
        newest = card_pr.newest(card_pr.our_own([p for p in listed if isinstance(p, dict)]))
        pr = pr or newest
        path = record_path((newest or {}).get("files"))
        if path is None and head:
            path = proof_record.branch_record(full, branch, gh).path
    text = proof_record.record_text(full, path, head, gh) if path and head else None
    return {"pr": _kept(pr), "branch": branch, "head": head, "path": path, "text": text}


def _release(issue: dict, identifier: str, slug: str, full: str, gh) -> dict | None:
    """The release reading for a card never run, over its siblings' merges in
    this repo — condition 7's reading (`proof_dispatch`), or None with no
    merge to read."""
    dispatch = _dispatch()
    merges = []
    for sibling in ((issue.get("parent") or {}).get("children") or {}).get("nodes") or []:
        other = sibling.get("identifier")
        if (other == identifier or proof_and_demo.is_proof(sibling.get("title") or "")
                or (sibling.get("state") or {}).get("name") not in prose_blockers.TERMINAL
                or _slug(sibling) != slug):
            continue
        pr = card_pr.find(other, repo=full, fields=dispatch.PR_FIELDS, run=gh)
        sha = ((pr or {}).get("mergeCommit") or {}).get("oid")
        if card_pr.pr_state(pr) == card_pr.MERGED and sha:
            merges.append(proof_release.Merge(other, pr["number"], sha, []))
    if not merges:
        return None

    def read(path: str):
        try:
            text = gh(["api", path])
        except Exception as error:  # noqa: BLE001 — told apart as the reader tells them
            raise (proof_release.Missing if "HTTP 404" in str(error) else RuntimeError)(
                str(error)) from error
        return json.loads(text) if text else None

    got = proof_release.reading(full, merges, read=read)
    return {"state": got.state, "lines": list(got.lines)}


def with_children(issue: dict, linear) -> dict:
    """The issue with its epic's children, for the release reading: as read
    (a saved card's), or — on a card whose read did not carry them, which is
    every live read since DRE-9556 — read through `linear._epic_children` of
    the epic its `parent` names. A card in no epic reads nothing."""
    parent = issue.get("parent")
    if not parent or "children" in parent:
        return issue
    read = getattr(linear, "_epic_children", None)
    if not read:
        return issue
    epic = _dispatch()._epic_identifier(issue.get("identifier") or "", parent)
    return {**issue, "parent": {**parent, "children": read(epic)}}


def gather(card: str, *, now: datetime, gh=None, linear=None) -> dict:
    """The card as it stands, saved in the shape `from_saved` judges: its
    issue, thread and viewer, its record, the states of the cards its holds
    and rows name, and its release reading when it never ran and is overdue
    at `now` — the reading walks every release tag, and a card under the age
    has no class to read. Read-only.

    A card read without its `history` (every live read since DRE-9556) has
    it read through `linear._lane_entry` only when the clock falls back to the
    lane entry: no `🔬 proof-run` receipt and no open record pull request."""
    gh = gh or read_gh
    linear = linear or DoorReads()
    issue = linear.card(card)
    slug = _slug(issue)
    full = _full(slug)
    nodes, viewer = linear.thread(card)
    saved = {"saved_at": _utc(now), "repo": slug, "card": issue, "thread": nodes,
             "viewer": viewer, "record": _record(card, full, issue.get("description"), gh),
             "states": {}, "release": None}
    if "history" not in issue:
        known = facts(saved)
        if known["first_run"] is None and known["record_opened"] is None:
            lane_entry = getattr(linear, "_lane_entry", None)
            if lane_entry:
                issue = saved["card"] = {**issue, "history": lane_entry(card)}
    named = [i for line in proof_record.open_holds(_voices(saved)) for i in _IDS.findall(line)]
    named += [i for _, result in _unmet(_rows(saved)) for i in _IDS.findall(result)]
    named = [i for i in dict.fromkeys(i.upper() for i in named) if i != card]
    saved["states"] = dict(linear.states(named)) if named else {}
    record, known = saved["record"], facts(saved)
    clock = _clock(known)
    overdue = clock is not None and (now - clock).total_seconds() / 86400 > AGE_DAYS
    if overdue and known["first_run"] is None and not record["pr"] and not record["text"]:
        saved["release"] = _release(with_children(issue, linear), card, slug, full, gh)
    return saved


def reading(card: str, *, now: datetime, gh=None, linear=None) -> Diagnosis | None:
    """`diagnose` over the card as it stands, reading its holds, its record
    and its release itself — read-only. `gh` is `gh <args>`'s stdout,
    raising on a failed read; `linear` serves `card`, `thread` and `states`."""
    return from_saved(gather(card, now=now, gh=gh, linear=linear), now)


# --------------------------------------------------------------------------- #
# the replay                                                                   #
# --------------------------------------------------------------------------- #


def _why(error) -> str:
    return " ".join(str(error or "").split())[:300] or type(error).__name__


def _replay_fixture(path: str, now: datetime | None) -> int:
    try:
        saved = json.loads(Path(path).read_text(encoding="utf-8"))
        slug = saved.get("repo") or _slug(saved.get("card") or {})
        os.environ.setdefault("REPO", _full(slug))
        got = from_saved(saved, now)
    except Exception as error:  # noqa: BLE001 — named, never skipped
        print(f"{TAG} {path} · could not be read — {_why(error)}")
        return 1
    print(got.line() if got else f"{TAG} none overdue in {slug}")
    return 0


def _replay_repo(slug: str, *, linear, gh, now: datetime) -> int:
    try:
        os.environ.setdefault("REPO", _full(slug))
        cards = linear.proofs(slug)
    except Exception as error:  # noqa: BLE001
        print(f"{TAG} the open PROOF cards of {slug} could not be read — {_why(error)}")
        return 1
    overdue, failed = 0, False
    for card in cards:
        try:
            got = reading(card, now=now, gh=gh, linear=linear)
        except Exception as error:  # noqa: BLE001 — named on its own line
            print(f"{TAG} {card} · could not be read — {_why(error)}")
            failed = True
            continue
        if got is not None:
            print(got.line())
            overdue += 1
    if not overdue and not failed:
        print(f"{TAG} none overdue in {slug}")
    return 1 if failed else 0


def main(argv=None, *, linear=None, gh=None, now: datetime | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    cmd = sub.add_parser("replay", help="print one line per overdue PROOF card, read-only")
    source = cmd.add_mutually_exclusive_group(required=True)
    source.add_argument("--repo", help="a slug of config/repo-map.json: its open PROOF cards")
    source.add_argument("--fixture", help="a saved card (gather's shape) instead of the board")
    args = parser.parse_args(argv)
    if args.fixture:
        return _replay_fixture(args.fixture, now)
    return _replay_repo(args.repo, linear=linear or DoorReads(), gh=gh or read_gh,
                        now=now or datetime.now(timezone.utc))


if __name__ == "__main__":
    sys.exit(main())
