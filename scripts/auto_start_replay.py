#!/usr/bin/env python3
"""The automatic epic start, replayed over the CEO's past approvals (DRE-9952).

A read-only replay. For each epic approval in a stated window it says whether
the automatic start (DRE-9942) would have started the epic, queued it, or left
it for the CEO, and which condition decided. It asks the same decision the
sweep's shadow asks (`auto_start.decide`, DRE-9950), with the inputs rebuilt as
of the approval's time T, and has no decision of its own. It moves no card,
changes no label and posts one comment: its result, on the parent epic
(`post_on`), once per fingerprint.

## What an approval is

One per planning attempt, by the rule the cap already uses for an epic's
newest attempt (`epic_cap._approval_entry`), applied to every attempt:

  * a **planning attempt** is an epic's lane moves from one entry into
    `Planning` up to the next, or from its oldest move when it never entered
    `Planning`;
  * the attempt's approval is its **oldest** entry into `In Progress`, counted
    when that entry came from `Green Light` and was created inside the window.
    T is its `createdAt`. A later entry into `In Progress` in the same attempt
    — the sweep starting a queued epic, or the CEO pressing again — is never
    an approval;
  * an attempt whose oldest entry into `In Progress` has a pipeline-authored
    comment opening exactly `▶️ epic-started:` within a minute of it (the
    sweep's own start, `epic_cap.started_receipt`) counts no approval. The
    activate route's `▶️ Epic activated` (`epic_cap.ACTIVATED_NOTE`) follows a
    real approval and is never matched, which is why
    `epic_cap.start_on_record`, matching both, is not called here;
  * an attempt the page cannot show whole is not counted: see below;
  * an approval on an epic whose thread step 4 cannot read whole is not
    counted, since neither the guard above nor the critics' records can be
    read off it: the card read did not return the card
    (`door_reads._CARDS_QUERY` does not ask for archived cards), or returned
    its thread with `hasNextPage` still true. Each such epic is named on the
    result's `Thread not read whole:` line with which of the two it was.

## The histories, and where they stop

Each epic's lane moves are read off its newest 250 history ENTRIES
(`door_reads.linear_lane_history(..., first=250)`), label and assignee changes
among them, so a busy epic's page can stop short of the window. A page is
**whole for the window** when `hasNextPage` is false or it keeps a lane move
created before the window opens. Any other epic is **cut short at** its oldest
kept move (at the time of the read when it keeps none): nothing before that
time is guessed, an approval of it before then is not reported, and where its
lane at an earlier T is needed for the fleet it is left out and that row is
marked `†`. A page with `hasNextPage` true that keeps no entry into `Planning`
before an `In Progress` entry inside the window cannot show that entry is its
attempt's oldest, so it counts no approval for it. Both kinds of epic are named
on the result's `History cut short:` line, from the PT time they are read from.

## What is rebuilt at T, and how far it is an approximation

  * the critics' records: the epic's whole thread as
    `auto_start.comment_records(nodes, me)`, `me` the run's one
    `linear_ops.viewer_id()`, keeping those created at or before T;
  * the initiative: the epic's project as it stands today (`epic_initiative`);
    a Bug card in one project (`bug_initiative.initiative_of`, its labels
    today) sits instead under its project's standing Bugs and defects
    initiative, as the sweep's shadow decides it (DRE-10068);
  * the mandate: the initiative's live signed mandate (`mandate.live`, on T's
    day) when one exists, else the committed draft in
    `config/auto-start-replay.json`, named as a draft. A console record
    (`mandate.read`, DRE-10263) that `mandate.live` does not take is named
    beside the draft, with its time and reason. A bug's standing initiative takes its mandate from
    `config/bug-initiative.json` as committed today
    (`bug_initiative.mandate_of`), merged into that approval's split, and is
    named on no `Mandates used:` entry;
  * a bug's level: `bug_level.confirmed_level` over its `bug-level:` label
    as it stands today and its thread's comments created at or before T, so
    a level confirmed after the approval is not credited to it. A confirmed
    P0 or P1 is decided by conditions 1, 2 and 4 alone
    (`auto_start.BUG_SKIP`), as the sweep decides it;
  * the kept acts, the cards counted and their repos: the epic and its
    children as they stand today (`door_reads.children(..., scope="fleet")`);
  * the admission count: `admission.count(records, at=T)` over the window's
    cards (`admission.read_between`);
  * the fleet: `epic_cap.in_motion` over every epic among the window's cards
    as of T — its lane at T the `toState` of its newest move at or before T,
    else the `fromState` of its oldest move after T, else its lane today; its
    children the window's cards under it, closed by T as `Done`, open at T in
    their open lane today or else `Queued` (`admission`'s own copy rule). The
    epic being decided is left out of the fleet it is decided against, as the
    cap reads the epics in motion besides the asked one. The epics in motion
    are keyed by initiative for `epic_cap.split`: `None` for no initiative,
    the name for one with no mandate in use.

The split's slots are the epic cap's (`config/epic-cap.json`). The admission
cap is asked at each cap the result shows: the chosen one in
`config/admission.json`, first, then each other in `candidate_caps`. So
`decide` is called once per approval per cap shown.

## The fingerprint

A hash of the window, the chosen cap and its `decided`, the candidate caps,
the drafts, and the id and `createdAt` of every mandate record the console
serves (`mandate.read()`), on any initiative — so any mandate signed, drafted
or revoked anywhere changes it. A record carries no `body`: filtered through
a comment parser, as it was when a mandate was a Linear comment, it would
hash nothing and never change (DRE-10263).
`run` reads it first (the config, one `mandate.read()`, and `post_on`'s whole
thread) and stops there, writing nothing, when the newest replay comment on
`post_on` carries the same one. `post` reads `post_on`'s thread again and
posts nothing when it does. The comment's author is not checked: a copy
carrying the same fingerprint can only hold a report back, never write one.

## The environment, and the reads

Steps 1, 3 and 4 call `door_reads`' Linear copies on purpose, and `post` reads
`post_on`'s thread through `door_reads.linear_cards` too. Each copy prints
`read-fallback: reader=… read=<read> reason=mode-unset` before it reads when
the process carries no `BUREAU_READ`. So `run` and `post` are run where
`BUREAU_READ` is set — the scheduled workflow sets it at job level, as
`vars.BUREAU_READ || 'off'` — and a run from a shell without it prints that
line once per copy read, the honest record of that run.

This module never sends Linear a document itself, so it has no row in
`config/linear-direct-reads.json`. In order, `run` reads:

  1. the fingerprint — `mandate.read()` with no ids, the console's records
     through the read door's `/mandates` (DRE-10263: a door that cannot be
     read fails the run, and nothing is posted), and
     `door_reads.linear_cards([post_on], comments="all")`;
  2. the window's cards — `admission.read_between(<opens>, <closes>)`;
  3. every epic's lane history — `door_reads.linear_lane_history(<≤50 ids>,
     first=250)`, the door answering `history-unproved` for epics' moves;
  4. the approved epics' whole threads — `door_reads.linear_cards(<ids>,
     comments="all")` — with one `linear_ops.viewer_id()`; and each approved
     epic's children, `door_reads.children(<id>, max_age=epic_cap.EPIC_MAX_AGE,
     scope="fleet")`;
  5. every epic's initiative — one `epic_initiative.read(...)`.

The copies in 1, 3 and 4 are Linear's copy read on purpose (DRE-9975 lists
them for DRE-9828). When DRE-9828 removes the copies, each becomes a `kept`
read of its own here: the whole threads naming the door's `thread-incomplete`
answer and the histories its `history-unproved` answer, as `reconcile` does
(DRE-9915) — or the door's own read, if it serves them whole by then.

## The comment

    🔁 auto-start-replay: window <from> to <to> PT · read <n> approvals · fingerprint <hex>
    Mandates used: <initiative> — signed <time PT> | draft (committed)[; record of <time PT> not used: <reason>] · …
    Admission cap: <cap>, decided <time PT> (chosen) · also shown at <caps>
    History cut short: <DRE-N from <time PT>, …> (rows marked † …) | none
    Thread not read whole: <DRE-N (card not returned | thread not whole), …> — no approval counted for these | none
    | Epic | Approved (PT) | Initiative | Outcome at <cap> (chosen) | Condition at <cap> | … |
    Totals at <cap>: started <s> · queued <q> · left for the CEO <c>
    Limit alone at <cap>: room for <r> of <n> approvals · <b> of the <m> on 2026-11-01 to 2026-11-03
    Moved 0 cards; this comment is the replay's only write.

An initiative whose mandate in use changed across the approvals carries
each entry once, in the order first used, joined by ` / `.

It is declared to `scripts/check_act_receipts.py` as `not-an-act` in
`config/pipeline-acts.json`: a report nothing in the pipeline acts on, posted
with no act trailer.

CLI:

    python3 scripts/auto_start_replay.py run --out <path>
    python3 scripts/auto_start_replay.py post --body <path>

Every line either command prints opens `auto-start-replay:`. Exit 2: a config file
could not be read. Exit 3: Linear could not be read.
"""

from __future__ import annotations

import argparse
import contextlib
import dataclasses
import hashlib
import json
import os
import re
import sys
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import admission  # noqa: E402 — the window's cards and the count at T (DRE-9948)
import auto_start  # noqa: E402 — the one decision (DRE-9950)
import bug_initiative  # noqa: E402 — a bug's standing initiative (DRE-10068)
import bug_level  # noqa: E402 — a bug's confirmed level (DRE-10068)
import door_reads  # noqa: E402 — Linear's copies, read on purpose
import epic_cap  # noqa: E402 — the fleet rule and the split (DRE-9949)
import epic_initiative  # noqa: E402 — each epic's initiative (DRE-9947)
import linear_ops  # noqa: E402
import mandate  # noqa: E402 — the console's mandate records (DRE-9947, DRE-10263)
import mid_epic  # noqa: E402 — ONE rule for "a card is an epic"

ROOT = os.path.dirname(_HERE)
CONFIG_PATH = os.path.join(ROOT, "config", "auto-start-replay.json")

#: Opens every line the CLI prints.
TAG = "auto-start-replay:"
#: Opens the result comment: the opener DRE-9953 and the proof DRE-9980 read.
OPENER = f"🔁 {TAG}"
#: The sweep's own start receipt — the only opener the approval guard matches.
STARTED_OPENER = f"▶️ {epic_cap.STARTED_TAG}:"
#: How near an approval the sweep's receipt must be to make it the sweep's.
RECEIPT_WITHIN = timedelta(minutes=1)
#: The approval burst the plan's cap question measured.
BURST = (date(2026, 11, 1), date(2026, 11, 3))
#: The most history entries one epic's page takes, and how many epics a read asks.
HISTORY_FIRST = 250
HISTORY_BATCH = 50

OUTCOMES = {auto_start.START: "started", auto_start.QUEUE: "queued",
            auto_start.CEO: "left for the CEO"}
LAST_LINE = "Moved 0 cards; this comment is the replay's only write."
DAGGER = "†"

_PT = ZoneInfo("America/Los_Angeles")
_DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_CARD = re.compile(r"[A-Z][A-Z0-9]*-[1-9][0-9]*")
_FINGERPRINT = re.compile(r"· fingerprint ([0-9a-f]+)")
_EPOCH = datetime.min.replace(tzinfo=timezone.utc)


class ReplayError(RuntimeError):
    """`config/auto-start-replay.json` is missing or not in its shape."""


# --------------------------------------------------------------------------- #
# the config                                                                   #
# --------------------------------------------------------------------------- #

def _whole(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def load_config(path: str | None = None) -> dict:
    """The replay's config, validated: `window` (`from`, `to`, `zone`),
    `post_on`, `candidate_caps` and `drafts`, each draft a well-formed
    mandate object (`mandate.problem`) with `status` `draft`."""
    path = path or CONFIG_PATH
    try:
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, ValueError) as e:
        raise ReplayError(f"cannot read the replay's config at {path}: {e}") from e
    if not isinstance(doc, dict):
        raise ReplayError(f"{path}: expected an object")
    window = doc.get("window")
    if not isinstance(window, dict):
        raise ReplayError(f"{path}: window must be an object with from, to and zone")
    for key in ("from", "to"):
        if not isinstance(window.get(key), str) or not _DAY.fullmatch(window[key]):
            raise ReplayError(f"{path}: window.{key} must be a date YYYY-MM-DD")
        try:
            date.fromisoformat(window[key])
        except ValueError as e:
            raise ReplayError(f"{path}: window.{key} is not a real date: {e}") from e
    if window["from"] > window["to"]:
        raise ReplayError(f"{path}: the window starts after it ends")
    try:
        ZoneInfo(str(window.get("zone")))
    except (ZoneInfoNotFoundError, ValueError) as e:
        raise ReplayError(f"{path}: window.zone is not a time zone: {window.get('zone')!r}") from e
    if not isinstance(doc.get("post_on"), str) or not _CARD.fullmatch(doc["post_on"]):
        raise ReplayError(f"{path}: post_on must be a card identifier")
    caps = doc.get("candidate_caps")
    if not isinstance(caps, list) or not all(_whole(c) and c > 0 for c in caps):
        raise ReplayError(f"{path}: candidate_caps must be a list of positive whole numbers")
    drafts = doc.get("drafts")
    if not isinstance(drafts, list):
        raise ReplayError(f"{path}: drafts must be a list of draft mandates")
    seen = set()
    for draft in drafts:
        what = mandate.problem(draft)
        if what:
            raise ReplayError(f"{path}: a draft is not a well-formed mandate: {what}")
        if draft["status"] != "draft":
            raise ReplayError(f"{path}: {draft['initiative']}'s draft must say status draft")
        if draft["initiative"] in seen:
            raise ReplayError(f"{path}: two drafts for {draft['initiative']}")
        seen.add(draft["initiative"])
    return doc


@dataclass(frozen=True)
class Window:
    """The window's days, both included, in its zone."""
    first: date
    last: date
    zone: ZoneInfo

    @property
    def opens(self) -> datetime:
        return datetime.combine(self.first, time(0), self.zone)

    @property
    def closes(self) -> datetime:
        """The first moment after the window."""
        return datetime.combine(self.last + timedelta(days=1), time(0), self.zone)

    def holds(self, moment: datetime | None) -> bool:
        return moment is not None and self.opens <= moment < self.closes


def window_of(cfg: dict) -> Window:
    w = cfg["window"]
    return Window(date.fromisoformat(w["from"]), date.fromisoformat(w["to"]), ZoneInfo(w["zone"]))


def _draft(obj: dict) -> mandate.Mandate:
    """A committed draft, standing in for its initiative's mandate."""
    standing = obj["ends"] == mandate.STANDING
    return mandate.Mandate(
        initiative=obj["initiative"], epics=obj["epics"], cards_per_epic=obj["cards_per_epic"],
        repos=tuple(obj["repos"]),
        ends=mandate.STANDING if standing else date.fromisoformat(obj["ends"]),
        kept_acts=tuple(obj["kept_acts"]), standing=standing, comment_id="", signed_at="")


# --------------------------------------------------------------------------- #
# times                                                                        #
# --------------------------------------------------------------------------- #

def _at(value) -> datetime | None:
    """Linear's ISO text as an aware UTC datetime, or None."""
    if not value:
        return None
    try:
        moment = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return (moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)).astimezone(
        timezone.utc)


def _thread_at(card: dict, at: datetime) -> dict:
    """`card` with only the comments created at or before `at` — the thread
    `bug_level.confirmed_level` reads a level off as of T (DRE-10068)."""
    comments = card.get("comments") or {}
    return {**card, "comments": {**comments, "nodes": [
        n for n in comments.get("nodes") or ()
        if (_at(n.get("createdAt")) or _EPOCH) <= at]}}


def _pt(moment: datetime | None) -> str:
    if moment is None:
        return "an unknown time"
    return moment.astimezone(_PT).strftime("%Y-%m-%d %H:%M PT")


def _in_burst(moment: datetime) -> bool:
    return BURST[0] <= moment.astimezone(_PT).date() <= BURST[1]


def _lane(state) -> str:
    return ((state or {}).get("name")) or ""


def _say(text: str) -> None:
    print(f"{TAG} {text}", flush=True)


# --------------------------------------------------------------------------- #
# the fingerprint                                                              #
# --------------------------------------------------------------------------- #

def mandate_comments(groups: dict) -> list[dict]:
    """Every mandate record `mandate.read()` served, on any initiative. Its
    name is from when a mandate was a Linear comment (DRE-10263)."""
    return [r for records in (groups or {}).values() for r in records or ()
            if isinstance(r, dict)]


def fingerprint(cfg: dict, cap_doc: dict, groups: dict) -> str:
    payload = {
        "window": cfg["window"],
        "cap": cap_doc["cap"],
        "decided": cap_doc["decided"],
        "candidate_caps": cfg["candidate_caps"],
        "drafts": cfg["drafts"],
        "mandate_comments": sorted([str(c.get("id") or ""), str(c.get("createdAt") or "")]
                                   for c in mandate_comments(groups)),
    }
    text = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


@dataclass(frozen=True)
class Posted:
    """The newest replay comment on `post_on`."""
    fingerprint: str | None
    at: datetime | None


def newest_replay(nodes) -> Posted | None:
    """The newest comment holding a line that opens `OPENER`, and the
    fingerprint that line carries."""
    for node in sorted(nodes or [], key=lambda n: _at((n or {}).get("createdAt")) or _EPOCH,
                       reverse=True):
        for line in str((node or {}).get("body") or "").splitlines():
            if line.startswith(OPENER):
                found = _FINGERPRINT.search(line)
                return Posted(found.group(1) if found else None, _at(node.get("createdAt")))
    return None


def _thread(identifier: str) -> list[dict]:
    """`identifier`'s whole thread, newest first — Linear's copy, on purpose."""
    found = door_reads.linear_cards([identifier], comments="all")
    return list(((found[0].get("comments") or {}).get("nodes")) or []) if found else []


# --------------------------------------------------------------------------- #
# the approvals                                                                #
# --------------------------------------------------------------------------- #

@dataclass(frozen=True)
class Page:
    """One epic's lane moves as its history page kept them."""
    moves: tuple
    more: bool  # the page's `hasNextPage`


def _attempts(moves) -> list[list[dict]]:
    """The lane moves split into planning attempts, oldest first. The first
    is the moves before the first entry into Planning, and may be empty."""
    ordered = sorted(moves or [], key=lambda m: str((m or {}).get("createdAt") or ""))
    out: list[list[dict]] = [[]]
    for move in ordered:
        if _lane(move.get("toState")) == epic_cap.PLANNING:
            out.append([move])
        else:
            out[-1].append(move)
    return out


def _oldest_entry(attempt) -> dict | None:
    for move in attempt:
        if _lane(move.get("toState")) == epic_cap.IN_PROGRESS and move.get("createdAt"):
            return move
    return None


def attempt_entries(moves) -> list[dict | None]:
    """Each planning attempt's oldest entry into In Progress, or None, oldest
    attempt first. The newest is `epic_cap._approval_entry`'s."""
    return [_oldest_entry(a) for a in _attempts(moves)]


def approvals_on(page: Page, window: Window) -> tuple[list[dict], bool]:
    """The entries that are approvals, and whether the page holds an In
    Progress entry inside the window it cannot show is its attempt's oldest."""
    found: list[dict] = []
    unprovable = False
    for k, attempt in enumerate(_attempts(page.moves)):
        if k == 0 and page.more:
            unprovable = any(_lane(m.get("toState")) == epic_cap.IN_PROGRESS
                             and window.holds(_at(m.get("createdAt"))) for m in attempt)
            continue
        entry = _oldest_entry(attempt)
        if (entry is not None and _lane(entry.get("fromState")) == epic_cap.GREEN_LIGHT
                and window.holds(_at(entry.get("createdAt")))):
            found.append(entry)
    return found, unprovable


def cut_short_at(page: Page, window: Window, read_at: datetime) -> datetime | None:
    """When the page is not whole for the window, the time it is read from."""
    if not page.more:
        return None
    times = [t for t in (_at(m.get("createdAt")) for m in page.moves) if t is not None]
    if any(t < window.opens for t in times):
        return None
    return min(times) if times else read_at


def _oldest_kept(page: Page, read_at: datetime) -> datetime:
    times = [t for t in (_at(m.get("createdAt")) for m in page.moves) if t is not None]
    return min(times) if times else read_at


def sweep_started(records: list[dict], at: datetime) -> bool:
    """A pipeline-authored `▶️ epic-started:` receipt within a minute of `at`."""
    for row in records:
        if not row.get("authored_by_pipeline"):
            continue
        if not str(row.get("body") or "").lstrip().startswith(STARTED_OPENER):
            continue
        when = _at(row.get("created_at"))
        if when is not None and abs(when - at) <= RECEIPT_WITHIN:
            return True
    return False


def thread_unread(card: dict | None) -> str | None:
    """Why an epic's thread cannot be read whole, or None when it can: the
    card read did not return it (an archived card, which
    `door_reads._CARDS_QUERY` does not ask for), or it returned a thread
    whose `hasNextPage` is still true."""
    if card is None:
        return "card not returned"
    if ((card.get("comments") or {}).get("pageInfo") or {}).get("hasNextPage"):
        return "thread not whole"
    return None


def read_pages(identifiers) -> dict[str, Page]:
    """Each epic's newest `HISTORY_FIRST` history entries' lane moves, in
    batches of `HISTORY_BATCH` — Linear's copy, on purpose. An identifier of
    a team the copy cannot read is not asked, and has no page."""
    wanted = [i for i in dict.fromkeys(identifiers)
              if re.fullmatch(rf"{door_reads.TEAM_KEY}-[0-9]+", i)]
    pages: dict[str, Page] = {}
    for start in range(0, len(wanted), HISTORY_BATCH):
        for node in door_reads.linear_lane_history(wanted[start:start + HISTORY_BATCH],
                                                   first=HISTORY_FIRST):
            history = node.get("history") or {}
            pages[str(node.get("identifier") or "").upper()] = Page(
                tuple(history.get("nodes") or ()),
                bool((history.get("pageInfo") or {}).get("hasNextPage")))
    return pages


# --------------------------------------------------------------------------- #
# the fleet at T                                                               #
# --------------------------------------------------------------------------- #

def lane_at(page: Page | None, at: datetime, today: str) -> str:
    """The `toState` of the newest move at or before `at`, else the
    `fromState` of the oldest move after it, else the lane today."""
    timed = [(t, m) for m, t in ((m, _at(m.get("createdAt"))) for m in (page.moves if page else ()))
             if t is not None]
    before = [p for p in timed if p[0] <= at]
    if before:
        return _lane(max(before, key=lambda p: p[0])[1].get("toState")) or today
    after = [p for p in timed if p[0] > at]
    if after:
        return _lane(min(after, key=lambda p: p[0])[1].get("fromState")) or today
    return today


def fleet_at(at: datetime, epics, kids, pages, cuts, initiatives, deciding: str):
    """`(in_motion_by_initiative, left_out)` at `at`: `epic_cap.in_motion`
    over every epic's record as of `at`, keyed by initiative name (`None` for
    none), and whether a cut-short epic was left out because its lane at `at`
    is not read."""
    records = []
    left_out = False
    for epic in epics:
        ident = epic["identifier"]
        if ident == deciding:
            continue
        copy = admission._as_of(epic, at)
        if copy is None:
            continue
        cut = cuts.get(ident)
        if cut is not None and at < cut:
            left_out = True
            continue
        lane = lane_at(pages.get(ident), at, _lane(epic.get("state")))
        children = [c for c in (admission._as_of(k, at) for k in kids.get(ident, ()))
                    if c is not None]
        records.append({"identifier": ident, "title": epic.get("title") or "",
                        "labels": epic.get("labels") or {"nodes": []},
                        "state": {"name": lane}, "children": {"nodes": children}})
    by_initiative: dict[str | None, list[str]] = {}
    for record in epic_cap.in_motion(records):
        found = initiatives.get(record["identifier"])
        key = found.name if isinstance(found, epic_initiative.Initiative) else None
        by_initiative.setdefault(key, []).append(record["identifier"])
    return by_initiative, left_out


# --------------------------------------------------------------------------- #
# the mandates at T                                                            #
# --------------------------------------------------------------------------- #

def mandate_for(name: str, records, drafts: dict, at: datetime):
    """`(the mandate in use or the NoMandate, the Mandates used entry or
    None)`: the live signed one, else the committed draft, else none."""
    found = mandate.live(name, records, on=at)
    if isinstance(found, mandate.Mandate):
        return found, f"{name} — signed {_pt(_at(found.signed_at))}"
    draft = drafts.get(name)
    if draft is None:
        return found, None
    entry = f"{name} — draft (committed)"
    read = [r for r in records or () if isinstance(r, dict)]
    if read:
        newest = max(read, key=lambda r: _at(r.get("createdAt")) or _EPOCH)
        entry += f"; record of {_pt(_at(newest.get('createdAt')))} not used: {found.reason}"
    return draft, entry


def _comments_by_name(groups: dict, initiatives: dict, names) -> dict[str, list]:
    """Each initiative's mandate records by its name: the group of the id
    step 5 read for it, else of the id its records name."""
    ids: dict[str, str] = {}
    for found in initiatives.values():
        if isinstance(found, epic_initiative.Initiative):
            ids.setdefault(found.name, found.id)
    for comments in groups.values():
        for c in comments or ():
            on = (c or {}).get("initiative") or {}
            if on.get("name") and on.get("id"):
                ids.setdefault(on["name"], on["id"])
    return {name: list(groups.get(ids.get(name), []) or []) for name in names}


# --------------------------------------------------------------------------- #
# the result                                                                   #
# --------------------------------------------------------------------------- #

@dataclass
class Row:
    identifier: str
    at: datetime
    initiative: str
    decisions: list  # one `auto_start.Decision` per cap shown
    room: list  # `admission.room` alone, per cap shown
    left_out: bool


def _cell(text: str) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def caps_shown(chosen: int, candidates) -> list[int]:
    return list(dict.fromkeys([chosen, *candidates]))


def body_of(*, cfg, fp, cap_doc, caps, rows, used, cut, unread=()) -> str:
    w = cfg["window"]
    out = [f"{OPENER} window {w['from']} to {w['to']} PT · read {len(rows)} approvals · "
           f"fingerprint {fp}"]
    out.append("Mandates used: " + (" · ".join(used) if used else "none"))
    also = f" · also shown at {', '.join(str(c) for c in caps[1:])}" if caps[1:] else ""
    out.append(f"Admission cap: {caps[0]}, decided {cap_doc['decided']} (chosen){also}")
    if cut:
        named = ", ".join(f"{ident} from {_pt(at)}" for ident, at in cut)
        out.append(f"History cut short: {named} (rows marked {DAGGER} had an epic of these "
                   "left out of the fleet at T)")
    else:
        out.append("History cut short: none")
    if unread:
        named = ", ".join(f"{ident} ({why})" for ident, why in unread)
        out.append(f"Thread not read whole: {named} — no approval counted for these")
    else:
        out.append("Thread not read whole: none")
    out.append("")
    head = ["Epic", "Approved (PT)", "Initiative"]
    for k, cap in enumerate(caps):
        head += [f"Outcome at {cap}{' (chosen)' if k == 0 else ''}", f"Condition at {cap}"]
    out.append("| " + " | ".join(head) + " |")
    out.append("| " + " | ".join("---" for _ in head) + " |")
    for row in rows:
        cells = [f"{row.identifier} {DAGGER}" if row.left_out else row.identifier,
                 _pt(row.at), _cell(row.initiative)]
        for d in row.decisions:
            cells += [OUTCOMES[d.answer], f"{d.condition} {d.name}"]
        out.append("| " + " | ".join(cells) + " |")
    out.append("")
    for k, cap in enumerate(caps):
        tally = {a: sum(1 for r in rows if r.decisions[k].answer == a) for a in OUTCOMES}
        out.append(f"Totals at {cap}: started {tally[auto_start.START]} · "
                   f"queued {tally[auto_start.QUEUE]} · left for the CEO {tally[auto_start.CEO]}")
    burst = [r for r in rows if _in_burst(r.at)]
    for k, cap in enumerate(caps):
        out.append(f"Limit alone at {cap}: room for {sum(1 for r in rows if r.room[k])} of "
                   f"{len(rows)} approvals · {sum(1 for r in burst if r.room[k])} of the "
                   f"{len(burst)} on {BURST[0].isoformat()} to {BURST[1].isoformat()}")
    out.append("")
    out.append("Read as of each approval's time T: the critics' records posted by then; the "
               "admission count and the fleet from each card's lane at T, a card open at T "
               "and closed today read as Queued. Read as they stand today: the epic's "
               "initiative, from its project; its kept acts, cards counted and repos, from "
               "it and its children. A mandate is the live signed one on T's day, else the "
               "committed draft.")
    out.append(LAST_LINE)
    return "\n".join(out) + "\n"


# --------------------------------------------------------------------------- #
# run                                                                          #
# --------------------------------------------------------------------------- #

def _child(node: dict) -> auto_start.Child:
    return auto_start.Child(
        identifier=node.get("identifier") or "", title=node.get("title") or "",
        description=node.get("description") or "",
        labels=tuple(n.get("name") or "" for n in ((node.get("labels") or {}).get("nodes") or ())),
        state=_lane(node.get("state")))


def _is_epic(record: dict) -> bool:
    """An epic by its title and children, the way `epic_cap` reads a child."""
    return mid_epic.is_epic(record.get("title") or "",
                            has_children=bool(((record.get("children") or {}).get("nodes"))))


def _parent(record: dict) -> str:
    return str(((record.get("parent") or {}).get("identifier")) or "").strip().upper()


def run(out: str, *, config_path: str | None = None) -> int:
    cfg = load_config(config_path)
    cap_doc = admission.load()
    window = window_of(cfg)
    post_on = cfg["post_on"]

    # 1. the fingerprint, first and cheap
    groups = mandate.read()
    fp = fingerprint(cfg, cap_doc, groups)
    prior = newest_replay(_thread(post_on))
    if prior is not None and prior.fingerprint == fp:
        _say(f"unchanged — fingerprint {fp}, posted {_pt(prior.at)}; read nothing more")
        return 0
    read_at = datetime.now(timezone.utc)

    # 2. the cards open in the window
    records = admission.read_between(window.opens,
                                     window.closes - timedelta(milliseconds=1))
    epics = [r for r in records if _is_epic(r)]
    kids: dict[str, list] = {}
    for r in records:
        if _parent(r):
            kids.setdefault(_parent(r), []).append(r)

    # 3. the epics' lane histories
    ids = [e["identifier"] for e in epics]
    pages = read_pages(ids)
    cuts: dict[str, datetime] = {}
    named: dict[str, datetime] = {}
    candidates: list[tuple[str, dict]] = []
    for ident in ids:
        page = pages.get(ident)
        if page is None:
            cuts[ident] = named[ident] = read_at
            continue
        cut = cut_short_at(page, window, read_at)
        found, unprovable = approvals_on(page, window)
        if cut is not None:
            # every entry found is a kept move, so none is before the cut;
            # `cuts` is what keeps this epic out of an earlier T's fleet
            cuts[ident] = named[ident] = cut
        elif unprovable:
            named[ident] = _oldest_kept(page, read_at)
        candidates += [(ident, e) for e in found]

    # 4. the approved epics' threads, and the sweep's own starts left out
    asked = list(dict.fromkeys(ident for ident, _ in candidates))
    cards = {str(n.get("identifier") or "").upper(): n
             for n in (door_reads.linear_cards(asked, comments="all") if asked else [])}
    me = linear_ops.viewer_id()
    unread = {ident: why for ident, why in ((i, thread_unread(cards.get(i))) for i in asked)
              if why is not None}
    threads = {ident: auto_start.comment_records(
        ((cards.get(ident) or {}).get("comments") or {}).get("nodes") or [], me) for ident in asked}
    approvals = sorted(((ident, _at(e["createdAt"])) for ident, e in candidates
                        if ident not in unread
                        and not sweep_started(threads[ident], _at(e["createdAt"]))),
                       key=lambda a: (a[1], a[0]))

    # 4b. the approved epics' children, descriptions included
    children = {ident: tuple(_child(n) for n in door_reads.children(
        ident, max_age=epic_cap.EPIC_MAX_AGE, scope="fleet"))
        for ident in dict.fromkeys(a[0] for a in approvals)}

    # 5. initiatives, and 6. the mandates
    initiatives = epic_initiative.read(ids)
    drafts = {d["initiative"]: _draft(d) for d in cfg["drafts"]}
    names = list(drafts) + sorted({i.name for i in initiatives.values()
                                   if isinstance(i, epic_initiative.Initiative)} - set(drafts))
    comments = _comments_by_name(groups, initiatives, names)
    epic_slots = epic_cap.load()["cap"]
    caps = caps_shown(cap_doc["cap"], cfg["candidate_caps"])

    rows: list[Row] = []
    entries: dict[str, list[str]] = {}
    for ident, at in approvals:
        in_use: dict[str, mandate.Mandate] = {}
        none: dict[str, object] = {}
        for name in names:
            found, entry = mandate_for(name, comments[name], drafts, at)
            if isinstance(found, mandate.Mandate):
                in_use[name] = found
            else:
                none[name] = found
            if entry and entry not in entries.setdefault(name, []):
                entries[name].append(entry)
        by_initiative, left_out = fleet_at(at, epics, kids, pages, cuts, initiatives, ident)
        card = cards.get(ident) or {}
        initiative = initiatives.get(ident) or epic_initiative.NoInitiative("not read")
        if isinstance(initiative, epic_initiative.Initiative):
            the_mandate = in_use.get(initiative.name) or none.get(initiative.name) \
                or mandate.NoMandate(mandate.NO_COMMENT)
        else:
            the_mandate = mandate.NoMandate("no initiative")
        # A Bug card in one project is decided as the sweep's shadow decides
        # it (DRE-10068): under its project's standing Bugs and defects
        # initiative and mandate, merged into the split, with its level as
        # confirmed at T — so a P0 or P1 replays the skip the live rule makes.
        level, split_mandates = None, in_use
        bug = bug_initiative.initiative_of(card)
        if bug is not None:
            initiative = bug
            the_mandate = bug_initiative.mandate_of(bug_initiative.project_of(card))
            split_mandates = {bug.name: the_mandate, **in_use}
            level = bug_level.confirmed_level(_thread_at(card, at), me)
        split = epic_cap.split(epic_slots, split_mandates, by_initiative)
        count = admission.count(records, at=at)
        inputs = auto_start.Inputs(
            identifier=ident, title=card.get("title") or "",
            description=card.get("description") or "",
            labels=tuple(n.get("name") or "" for n in
                         ((card.get("labels") or {}).get("nodes") or ())),
            children=children[ident],
            comments=[r for r in threads[ident]
                      if (_at(r.get("created_at")) or _EPOCH) <= at],
            initiative=initiative, mandate=the_mandate, split=split, count=count, cap=caps[0],
            bug_level=level)
        decisions = [auto_start.decide(dataclasses.replace(inputs, cap=cap) if k else inputs)
                     for k, cap in enumerate(caps)]
        room = [admission.room(count, cap)[0] for cap in caps]
        name = initiative.name if isinstance(initiative, epic_initiative.Initiative) else "none"
        rows.append(Row(ident, at, name, decisions, room, left_out))
        said = "; ".join(
            f"at {cap}: " + auto_start.shadow_line(ident, d)[len(f"{auto_start.TAG} {ident} "):]
            for cap, d in zip(caps, decisions))
        _say(f"{ident} approved {_pt(at)}{' ' + DAGGER if left_out else ''} · {name} — {said}")

    if not approvals:
        for name in names:
            _, entry = mandate_for(name, comments[name], drafts, window.closes)
            if entry:
                entries.setdefault(name, []).append(entry)
    used = [" / ".join(entries[name]) for name in names if entries.get(name)]
    cut = sorted(named.items(), key=lambda p: (p[1], p[0]))
    body = body_of(cfg=cfg, fp=fp, cap_doc=cap_doc, caps=caps, rows=rows, used=used, cut=cut,
                   unread=sorted(unread.items()))
    totals = "; ".join(
        f"at {cap}: started {sum(1 for r in rows if r.decisions[k].answer == auto_start.START)}"
        f" · queued {sum(1 for r in rows if r.decisions[k].answer == auto_start.QUEUE)}"
        f" · left for the CEO {sum(1 for r in rows if r.decisions[k].answer == auto_start.CEO)}"
        f" · room alone {sum(1 for r in rows if r.room[k])}"
        for k, cap in enumerate(caps))
    _say(f"totals — read {len(rows)} approvals; {totals}")
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(body)
    _say(f"wrote the result to {out} — fingerprint {fp}")
    return 0


# --------------------------------------------------------------------------- #
# post                                                                         #
# --------------------------------------------------------------------------- #

def post(body_path: str, *, config_path: str | None = None) -> int:
    """Post `run`'s result on `post_on`, unless there is none or the newest
    replay comment there already carries its fingerprint."""
    if not os.path.isfile(body_path):
        _say(f"no result at {body_path} — nothing posted")
        return 0
    with open(body_path, encoding="utf-8") as fh:
        body = fh.read()
    first = (body.splitlines() or [""])[0]
    found = _FINGERPRINT.search(first)
    if not first.startswith(OPENER) or found is None:
        _say(f"{body_path} is not a replay result — nothing posted")
        return 2
    fp = found.group(1)
    post_on = load_config(config_path)["post_on"]
    prior = newest_replay(_thread(post_on))
    if prior is not None and prior.fingerprint == fp:
        _say(f"already on {post_on} — fingerprint {fp}, posted {_pt(prior.at)}; nothing posted")
        return 0
    # `cmd_comment` says `commented on …` on stdout; every line this prints
    # opens with the tag, so its own line goes to stderr.
    with contextlib.redirect_stdout(sys.stderr):
        refused = linear_ops.cmd_comment(post_on, body)
    if refused:
        _say(f"{post_on} took no comment ({refused}) — nothing posted")
        return 3
    _say(f"posted the result on {post_on} — fingerprint {fp}")
    return 0


# --------------------------------------------------------------------------- #
# the CLI                                                                      #
# --------------------------------------------------------------------------- #

def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="auto_start_replay.py",
        description="The automatic epic start, replayed read-only over the CEO's past "
                    "approvals (DRE-9952).")
    sub = parser.add_subparsers(dest="command", required=True)
    run_p = sub.add_parser("run", help="replay, and write the result body to --out")
    run_p.add_argument("--out", required=True)
    post_p = sub.add_parser("post", help="post the result body once per fingerprint")
    post_p.add_argument("--body", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "run":
            return run(args.out)
        return post(args.body)
    except (ReplayError, admission.AdmissionError, epic_cap.EpicCapError) as e:
        print(f"{TAG} {e}", file=sys.stderr)
        return 2
    except (linear_ops.LinearError, OSError) as e:
        print(f"{TAG} Linear could not be read — {type(e).__name__}: {e}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
