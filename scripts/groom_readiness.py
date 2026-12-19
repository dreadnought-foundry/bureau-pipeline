#!/usr/bin/env python3
"""Readiness rules as data — what keeps a card off the Planning list (DRE-6665).

The groomer's batch was the first twenty cards of the rules' order, and
nothing in the rules asked whether a card was ready to be planned: its ranked
read's "wait for X" changed nothing, a file collision was checked only against
other Intake cards, a child went without its epic, and an open "decide before
building" section was not read at all. On 2026-10-10 a person removed five
such cards from proposal `a4f198411b02` by hand.

This module is the rule set the groomer applies before the batch is cut, with
no model call. It is pure: `evaluate(card, board)` reads one card against
facts the run read off the board that morning and returns every rule the card
trips, as `{"rule", "names", "reason", "condition"}` rendered from
`config/groom-readiness.json`. A card that trips any rule takes no slot and
is listed on the proposal's "Not ready" list with its reason and condition.
Nothing is remembered: the facts are read again every morning, so a card
returns to the Planning list by itself on the first morning its condition
holds.

## The seven rules evaluated here, by id

1. `read-waits-on-open-card` — the ranked read's `depends on` line names an
   open card. A named card with no child and no `[EPIC]` title holds until it
   is Done; a named epic holds until it is built out or Done, read exactly as
   the sweep's epic gate reads a blocker (`reconcile._not_built_out`,
   DRE-6407). The card's own parent never holds it — that is DRE-6664's
   in-flight case.
2. `file-named-by-in-flight-card` — a path the card names in backticks is
   named, the same path in the same repo, by a card in Planning, a start lane
   (`lane_contract.START_LANES`, DRE-7112) or In Review (DRE-6908). Never
   by a PROOF card, an In Progress epic that is built out, or a card
   formally blocked by the card: none of them writes the file before the
   card does, and holding on one is a deadlock (DRE-7814).
3. `child-of-epic-not-in-progress` — the card's parent epic has not started.
4. `undecided-question` — a `decide before building` section with a question
   still beneath it, and no `## Decisions from the CEO` block.
5. `roll-up-parent` — a child of the card is an epic of its own.
6. `rides-in-batch` — another open card in the same `prelaunch` repo names
   the card on its `Batch closes:` line (`batch_cards.parse`, DRE-10829), so
   that card's pull request closes it and it is never planned on its own
   (DRE-10833). The batch card is read in every open lane: the Intake
   population, the in-flight lanes, and `BATCH_LANES`.
7. `polish-list` — the card wears the `polish-list` label in a `prelaunch`
   repo (`polish_list.frozen`, DRE-10831), so it waits on the polish list.

The parked repo is applied by `groomer.held_repo_rows` before anything here
runs (DRE-3403).

## How the stage is read (DRE-10833)

Rules 6 and 7 trip only in a `prelaunch` repo, and a repo with no mark is
`live`. `read` reads the effective stage of each repo the Intake population's
cards are labeled for, once a morning, through `scripts/release_stage.py read
--repo <owner>/<name>` (DRE-10716), run as a subprocess with `GH_TOKEN` set to
that repo's OWNER's own token (`groom_context.owner_token`, DRE-5746): one
installation's token cannot read another's repositories, so a read for one
owner never falls through to another owner's token. An owner with no token in
the environment is not read, and its repos are `live`. A read that fails is
`live`, by the reader's own rule. Every doubt fails toward today's behavior.

`BATCH_LANES` are read only on a morning where some repo reads `prelaunch`:
in a `live` repo the line is ignored, so a live morning reads exactly the
lanes it read before.

## How the named cards are read

In two steps (`read_named`, `read_epics`), and neither aliases
`epic_cap.IN_MOTION_NODE` over a list. The light read asks for at most
`NAMED_PAGE` ids a request, off the read door first (`door_reads.cards`,
DRE-9313), and keeps `NAMED_FIELDS` of each; the epic read builds an
`IN_MOTION_NODE` record once for each named card the light read shows In
Progress and an epic, off the door first too (`door_reads.cards` for the
epic and `door_reads.children` for its children, DRE-9558). The in-flight
epics are read too (DRE-7814): every card the in-flight lanes hold that is an
epic and In Progress gets the same epic read, and one a `depends on` line
already names is read once, not twice — bounded by the epic cap's In
Progress epics. A read that fails — the read raises, the door
says Linear's bucket is held (`linear-hold`: Linear is not asked), or neither
the door nor Linear returns the card — leaves that card `unread`, and an
unread card holds every card naming it, on a line or by a file. Nothing is
retried in the run; the next morning reads again.

Run: python3 scripts/groom_readiness.py check
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess  # nosec B404 — a fixed-arg stage read, argv list, never a shell
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import answer_into_card  # noqa: E402 — the CEO's decisions block, one heading
import batch_cards  # noqa: E402 — the one reader of a `Batch closes:` line (DRE-10829)
import bureau_read  # noqa: E402 — the board's bound, and a held read's skip
import door_reads  # noqa: E402 — the light read, off the door first (DRE-9313)
import epic_cap  # noqa: E402 — buildable(), counts_against_cap(), _children()
import groom_context  # noqa: E402 — each owner's token, by its one name (DRE-5746)
import groomer  # noqa: E402 — file references, repo labels, the boilerplate rule
import lane_contract  # noqa: E402 — every lane, for BATCH_LANES (DRE-10833)
import mid_epic  # noqa: E402 — the one reading of "is this card an epic"
import polish_list  # noqa: E402 — the one reader of the polish list (DRE-10831)
import proof_and_demo  # noqa: E402 — the one reading of "is this a PROOF card"
import release_stage  # noqa: E402 — a repo's stage, the one reader of the mark
from lane_contract import (  # noqa: E402 — the queue, read under either name (DRE-6742)
    DISPATCH_LANE,
    QUEUE_LANES,
    START_LANES,  # the start lanes, read where Todo was (DRE-7112)
)

ROOT = Path(__file__).resolve().parents[1]
RULES_PATH = ROOT / "config" / "groom-readiness.json"

#: The `applied_by` of a rule evaluated here.
APPLIED_HERE = "groom_readiness"

#: The open lanes a card named on a `depends on` line holds the card from.
#: Done, Canceled and Duplicate clear it (`standards/card-quality.md`:
#: "Canceled clears the blocker without claiming delivery"). The queue is read
#: under every name it carries, so a card the moved writers file in Queued
#: holds its dependents as one in the old lane did (DRE-6742). The start lanes
#: are the contract's (DRE-7112), so a card in the dispatch lane holds them as
#: one in Todo did.
OPEN_STATES = ("Planning", "Green Light", *QUEUE_LANES, *START_LANES, "In Review")

#: The lanes whose cards own the files they name, for rule 2. Each is read
#: once a morning with `groomer.read_population` (`groomer._readiness`).
IN_FLIGHT_LANES = ("Planning", *START_LANES, "In Review")

#: Every other open lane a batch card can wait in (DRE-10833), derived and
#: never listed: each lane of the contract, and each name of the queue, that
#: is not closed, not the groomed lane `Intake` and not in flight. A batch
#: card the planner cut, or the classifier routed, waits in Queued until the
#: sweep promotes it, or in Green Light, Hand-work or Triage, while the cards
#: it absorbs wait in Intake. Each is read once a morning with
#: `groomer.read_population` (`groomer._readiness`) for its batch lines only,
#: and never joins `facts(...)["lanes"]`, so rule 2 reads what it read before.
BATCH_LANES = tuple(dict.fromkeys(
    lane for lane in (*lane_contract.lane_names(), *QUEUE_LANES)
    if lane not in groomer.CLOSED_STATES and lane != "Intake"
    and lane not in IN_FLIGHT_LANES))

#: The stage reader `read_stages` runs, as a subprocess, once per repo.
STAGE_READER = ROOT / "scripts" / "release_stage.py"

#: How long one stage read may take: the reader makes two `gh api` calls of
#: at most 60 seconds each.
STAGE_TIMEOUT = 150

#: A parent epic in one of these has not started, so its child waits (rule 3).
#: Intake is the lane itself: an epic in the same population is a member of
#: the same unit, and the epic card is what the rule leaves in the walk. Of
#: the start lanes only those ahead of the dispatch lane count: an epic in the
#: dispatch lane is activated, which is the rule's own name (DRE-7112).
PARENT_NOT_STARTED = ("Intake", "Planning", "Green Light", *QUEUE_LANES,
                      *(lane for lane in START_LANES if lane != DISPATCH_LANE),
                      "Triage")

#: Rule 4 reads a `##` or `###` heading whose text contains this, any case.
DECIDE = "decide before building"

# The light read's page and record. The number of distinct ids a morning's
# `depends on` lines name is not bounded, so the page is what bounds a
# request: at most `NAMED_PAGE` ids each, read off the door first and else
# from its Linear copy, `door_reads.linear_cards` — one request for up to its
# `CARDS_PER_REQUEST` (DRE-9313). The record kept of each card is
# `NAMED_FIELDS`: its identifier, title, lane and one-wide children probe,
# what the light read selected from Linear before it moved. `IN_MOTION_NODE`
# is NOT read over a list: Linear prices it at up to 2,200 nodes since each
# child reads its blockers (DRE-10455), which is why `epic_cap.IN_MOTION_PAGE`
# is two, and why the epic read below is one epic at a time.
NAMED_PAGE = 50
NAMED_FIELDS = ("identifier", "title", "state", "children")

#: The epic record's own fields — `epic_cap.IN_MOTION_NODE`'s, which the epic
#: read selected from Linear before it moved onto the door (DRE-9558) — and
#: each child's.
EPIC_FIELDS = ("identifier", "title", "priority", "createdAt", "state")
CHILD_FIELDS = ("identifier", "title", "state")

#: Why a named card is unread when Linear answered without it.
NO_ISSUE = "Linear returned no issue for it"

_CARD_REF = re.compile(r"\b(DRE-\d+)\b")
_HEADING = re.compile(r"^(#{1,6})[ \t]+(.*?)[ \t]*#*[ \t]*$")
_ITEM = re.compile(r"^[ \t]*(?:[-*+]|\d+[.)])[ \t]+(\S.*?)[ \t]*$")
_PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")
#: The placeholders a template may carry (`config/groom-readiness.json`).
PLACEHOLDERS = ("names", "state", "files", "why", "question", "repo")


# --------------------------------------------------------------------------- #
# the data file                                                                #
# --------------------------------------------------------------------------- #

def load(path: str | Path | None = None) -> list[dict]:
    """The rule records, in order."""
    with open(path or RULES_PATH, encoding="utf-8") as fh:
        return list(json.load(fh)["rules"])


def check(path: str | Path | None = None) -> list[str]:
    """Every way the data file and the evaluators disagree, or `[]`."""
    try:
        rules = load(path)
    except (OSError, ValueError, KeyError, TypeError) as e:
        return [f"cannot read the readiness rules at {path or RULES_PATH}: {e}"]
    found = []
    ids = [r.get("id") for r in rules]
    for dup in sorted({i for i in ids if ids.count(i) > 1}, key=str):
        found.append(f"rule id {dup} is recorded twice")
    here = [r.get("id") for r in rules if r.get("applied_by") == APPLIED_HERE]
    for rule in here:
        if rule not in EVALUATORS:
            found.append(f"rule {rule} is applied_by {APPLIED_HERE} but has no "
                         f"evaluator in scripts/groom_readiness.py")
    for rule in EVALUATORS:
        if rule not in here:
            found.append(f"evaluator {rule} has no record applied_by "
                         f"{APPLIED_HERE} in config/groom-readiness.json")
    for r in rules:
        applier = r.get("applied_by")
        if applier != APPLIED_HERE and not callable(getattr(groomer, str(applier),
                                                            None)):
            found.append(f"rule {r.get('id')} is applied_by {applier}, which "
                         f"is neither this module nor a function in groomer.py")
        for key in ("reason", "condition"):
            if not str(r.get(key) or "").strip():
                found.append(f"rule {r.get('id')} has no {key}")
        for key, text in r.items():
            if key in ("id", "applied_by") or not isinstance(text, str):
                continue
            for name in _PLACEHOLDER.findall(text):
                if name not in PLACEHOLDERS:
                    found.append(f"rule {r.get('id')}'s {key} carries an "
                                 f"unknown placeholder {{{name}}}")
    return found


def _say(record: dict, key: str, **values) -> str:
    return record[key].format(**{name: values.get(name, "")
                                 for name in PLACEHOLDERS})


def _row(record: dict, names: list[str], said: list[tuple[str, str]]) -> dict:
    """One rule tripped: every clause's reason joined with `; `, every
    condition with ` and `, each said once."""
    return {"rule": record["id"], "names": names,
            "reason": "; ".join(dict.fromkeys(r for r, _ in said)),
            "condition": " and ".join(dict.fromkeys(c for _, c in said))}


# --------------------------------------------------------------------------- #
# reading the board                                                            #
# --------------------------------------------------------------------------- #

def depends_on(verdict) -> str | None:
    """The `depends on` labelled reason of a verdict, or None.

    The parser gives labelled reasons to a `now` line only
    (`groom_judgement._verdict`), so on a live morning this is the `now`
    verdict's line; read off the verdict as it stands, so a replay that adds
    the line reads it the same way."""
    if verdict is None:
        return None
    return (getattr(verdict, "reasons", None) or {}).get("depends on")


def _named_on(card: dict, verdicts: dict | None) -> list[str]:
    """The card ids `card`'s `depends on` line names, less its own parent and
    itself, in the order written."""
    text = depends_on((verdicts or {}).get(card.get("identifier")))
    skip = {card.get("identifier"), (card.get("parent") or {}).get("identifier")}
    return [i for i in dict.fromkeys(_CARD_REF.findall(text or ""))
            if i not in skip]


def named_ids(cards: list[dict], verdicts: dict | None) -> list[str]:
    """Every distinct id named on the population's `depends on` lines, less
    each card's own parent — what the light read asks for."""
    found = {i for c in cards for i in _named_on(c, verdicts)}
    return sorted(found, key=groomer._card_sort_key)


def depends_on_missing(verdicts: dict | None) -> int:
    """How many `now` verdicts carry no `depends on` line at all — what rule 1
    could not see. A diagnostic of the read, not a measure of the rule."""
    return sum(1 for v in (verdicts or {}).values()
               if getattr(v, "outcome", None) == "now" and
               "depends on" not in (getattr(v, "reasons", None) or {}))


def _why(e: BaseException) -> str:
    return " ".join((str(e) or type(e).__name__).split())


#: Why a named card is unread when the door said Linear's bucket is held.
DOOR_HELD = ("the read door says {reason}: Linear was not asked, so its held "
             "bucket is not spent")


def read_named(lops, ids: list[str]) -> dict:
    """`{id: light record}` for every id, `NAMED_PAGE` a request — or
    `{id: {"unread": why}}` when its read raised, the door said Linear's
    bucket is held, or neither the door nor Linear returned the card. One
    attempt each; nothing is retried in the run.

    Read off the read door first (DRE-9313) at the board's own bound — no
    groom step names a card max-age — else `door_reads.linear_cards` over
    `lops`. The record is `NAMED_FIELDS` of the card's node."""
    out: dict = {}
    ids = list(ids)
    for start in range(0, len(ids), NAMED_PAGE):
        chunk = ids[start:start + NAMED_PAGE]
        try:
            nodes = door_reads.cards(chunk, max_age=bureau_read.BOARD_MAX_AGE, comments=1,
                                     lops=lops)
        except bureau_read.ReadUnknown as held:  # a skip: Linear is not asked
            bureau_read.note_skip("the groom's readiness light read", held.reason)
            for identifier in chunk:
                out[identifier] = {"unread": DOOR_HELD.format(reason=held.reason)}
            continue
        except Exception as e:  # noqa: BLE001 — an unread card holds, never guesses
            for identifier in chunk:
                out[identifier] = {"unread": _why(e)}
            continue
        found = {str(n.get("identifier") or "").upper(): n
                 for n in nodes if isinstance(n, dict)}
        for identifier in chunk:
            node = found.get(str(identifier).upper())
            out[identifier] = ({k: node.get(k) for k in NAMED_FIELDS}
                               if node is not None else {"unread": NO_ISSUE})
    return out


def _is_epic(record: dict) -> bool:
    return mid_epic.is_epic(record.get("title") or "",
                            has_children=bool(epic_cap._children(record)))


def _state(record: dict) -> str:
    return ((record or {}).get("state") or {}).get("name") or ""


def _epic_record(epic: dict, children: list[dict]) -> dict:
    """`epic`'s `/cards` node and its children as ONE record in
    `epic_cap.IN_MOTION_NODE`'s shape, what `EPIC_QUERY` gave before the read
    moved (DRE-9558). Every child was read, so neither the children nor a
    child's labels say `hasNextPage`; a child's own children are its node's
    one-wide probe."""
    def child(node: dict) -> dict:
        return {**{key: node.get(key) for key in CHILD_FIELDS},
                "labels": {"nodes": list(((node.get("labels") or {}).get("nodes")) or []),
                           "pageInfo": {"hasNextPage": False}},
                "children": {"nodes": list(epic_cap._children(node))[:1]}}

    return {**{key: epic.get(key) for key in EPIC_FIELDS},
            "children": {"pageInfo": {"hasNextPage": False},
                         "nodes": [child(node) for node in children]}}


def read_epics(lops, named: dict) -> dict:
    """`{id: IN_MOTION_NODE record}` for each card of `named` — a light read,
    or an in-flight lane's population record (DRE-7814) — that is In Progress
    and an epic, or `{"unread": why}`. An epic in any other state costs
    nothing: one that is not In Progress is not built out, and a Done one
    needs no read.

    Two reads through `door_reads` per epic (DRE-9558), each falling back to
    Linear only through its `door_reads.linear_*` copy over `lops`, named by
    its `read-fallback:` line: its children (`door_reads.children`, at repo
    scope, archived children left out as Linear's `children { … }` left
    them) and the epic's own fields (`door_reads.cards`, at the board's
    bound), rebuilt by `_epic_record`. A read the door says Linear's bucket is
    held for (`linear-hold`) leaves the epic unread and asks Linear nothing,
    as the light read leaves a named card; one that raises, or an epic
    neither the door nor Linear returns, leaves it unread too."""
    out: dict = {}
    for identifier, record in named.items():
        if "unread" in record or _state(record) != epic_cap.IN_PROGRESS \
                or not _is_epic(record):
            continue
        try:
            children = door_reads.children(identifier, scope="repo", include_archived=False,
                                           lops=lops)
            found = door_reads.cards([identifier], max_age=bureau_read.BOARD_MAX_AGE,
                                     comments=1, lops=lops)
            if not found:
                out[identifier] = {"unread": NO_ISSUE}
                continue
        except bureau_read.ReadUnknown as held:  # a skip: Linear is not asked
            bureau_read.note_skip(f"the groom's readiness read of epic {identifier}",
                                  held.reason)
            out[identifier] = {"unread": DOOR_HELD.format(reason=held.reason)}
            continue
        except Exception as e:  # noqa: BLE001 — an unread epic holds, never guesses
            out[identifier] = {"unread": _why(e)}
            continue
        out[identifier] = _epic_record(found[0], children)
    return out


def _blocked_by(record: dict) -> list[str]:
    """The cards formally blocking `record`: its `inverseRelations` nodes of
    type `blocks`. Formal relations only — a prose `Blocked by:` line is not
    read here."""
    found = {(n.get("issue") or {}).get("identifier")
             for n in ((record.get("inverseRelations") or {}).get("nodes") or [])
             if n.get("type") == "blocks"}
    return sorted((i for i in found if i), key=groomer._card_sort_key)


def _lane_rows(cards: list[dict]) -> list[dict]:
    return [{"identifier": c.get("identifier"), "repo": groomer.repo_of(c),
             "files": sorted(groomer.file_paths(c.get("description"))),
             "title": c.get("title") or "", "epic": _is_epic(c),
             "blocked_by": _blocked_by(c)}
            for c in cards or []]


def batch_rows(read_in: list[tuple[str, list[dict]]]) -> list[dict]:
    """`{"identifier", "repo", "lane", "closes"}` for every card of
    `read_in` — `(lane, cards)` pairs, in reading order — whose description
    carries a valid `Batch closes:` line, read only through
    `batch_cards.parse` (DRE-10829), sorted by identifier. A refused line
    names nobody, a card in `groomer.CLOSED_STATES` has no entry, and a card
    read in two lanes has one, the first lane it was read in."""
    out: dict = {}
    for lane, cards in read_in:
        for c in cards or ():
            identifier = c.get("identifier")
            if not identifier or identifier in out \
                    or _state(c) in groomer.CLOSED_STATES:
                continue
            ids = batch_cards.parse(c.get("description")).ids
            if ids:
                out[identifier] = {"identifier": identifier,
                                   "repo": groomer.repo_of(c), "lane": lane,
                                   "closes": list(ids)}
    return [out[i] for i in sorted(out, key=groomer._card_sort_key)]


def _repo_map() -> dict:
    with open(release_stage.REPO_MAP, encoding="utf-8") as fh:
        return json.load(fh)


def _read_stage(full: str, token: str) -> tuple[str, str]:
    """`(stage, reason)` for `full` (`<owner>/<name>`), read by
    `release_stage.py read --repo` with `GH_TOKEN` set to `token`. Every
    failure is `live`, the reader's own rule."""
    try:
        run = subprocess.run(  # nosec B603 — fixed argv, no shell
            [sys.executable, str(STAGE_READER), "read", "--repo", full],
            capture_output=True, text=True, timeout=STAGE_TIMEOUT, check=False,
            env={**os.environ, "GH_TOKEN": token})
    except Exception as e:  # noqa: BLE001 — a failed read is live, never a guess
        return release_stage.LIVE, f"the stage of {full} could not be read ({_why(e)})"
    said = dict(line.split("=", 1) for line in (run.stdout or "").splitlines()
                if "=" in line)
    stage = said.get("stage")
    if run.returncode != 0 or stage not in release_stage.STAGES:
        why = " ".join((run.stderr or run.stdout or "").split()) \
            or f"the reader exited {run.returncode}"
        return release_stage.LIVE, f"the stage of {full} could not be read ({why})"
    return stage, said.get("reason") or ""


def read_stages(repos) -> tuple[dict, dict]:
    """`({slug: stage}, {slug: reason})` for each distinct repo slug, each
    read once (DRE-10833). A slug `config/repo-map.json` does not carry is
    `live`; an owner with no token in the environment is not read and its
    repos are `live`; every other repo is read with its owner's own token."""
    stages: dict = {}
    reasons: dict = {}
    slugs = sorted({r for r in repos if r and r != groomer.NO_REPO})
    if not slugs:
        return stages, reasons
    try:
        mapping = _repo_map()
    except (OSError, ValueError) as e:
        mapping, unread = {}, f"config/repo-map.json could not be read ({_why(e)})"
    else:
        unread = None
    for slug in slugs:
        full = mapping.get(slug)
        if not isinstance(full, str) or "/" not in full:
            stages[slug] = release_stage.LIVE
            reasons[slug] = unread or f"{slug} is not in config/repo-map.json"
            continue
        owner = full.split("/", 1)[0]
        token = groom_context.owner_token(owner)
        if not token:
            stages[slug] = release_stage.LIVE
            reasons[slug] = f"no {groom_context.token_env(owner)} in the environment"
            continue
        stages[slug], reasons[slug] = _read_stage(full, token)
    return stages, reasons


def facts(*, lanes: dict | None = None, named: dict | None = None,
          epics: dict | None = None, batches: list | None = None,
          stages: dict | None = None, stage_reasons: dict | None = None) -> dict:
    """The morning's board facts — `propose`'s `readiness` argument: each
    in-flight lane's file map, the named cards' light reads, the named
    epics' records, the batch lines read this morning (`batch_rows`) and each
    repo's stage, with why (`read_stages`). JSON, so a proposal record or a
    fixture can carry it, and a record with no `batches` or `stages` holds
    no card under rules 6 and 7."""
    return {"lanes": {lane: _lane_rows((lanes or {}).get(lane) or [])
                      for lane in IN_FLIGHT_LANES},
            "named": dict(named or {}), "epics": dict(epics or {}),
            "batches": list(batches or []), "stages": dict(stages or {}),
            "stage_reasons": dict(stage_reasons or {})}


def read(lops, cards: list[dict], verdicts: dict | None, *,
         lanes: dict, population: list[dict] | None = None,
         batch_lanes=None) -> dict:
    """Read the named cards for `cards`' `depends on` lines and return
    `facts(...)` with `lanes` — the in-flight lanes, already read. Every
    in-flight card that is an epic and In Progress is read with the named
    epics (DRE-7814), so rule 2 can ask whether it is built out; one a line
    already names is read once.

    `population` is the whole Intake population the run read (`cards` when
    not given): each of its repos' stage is read once (`read_stages`), and
    its batch lines are read, so a batch card held or left off the offer
    still holds what it absorbs. `batch_lanes` is `{lane: cards}` for
    `BATCH_LANES`, or a callable returning it, called once and only when some
    repo reads `prelaunch` (DRE-10833)."""
    named = read_named(lops, named_ids(cards, verdicts))
    epics = read_epics(lops, named)
    in_flight = {c.get("identifier"): c for lane in IN_FLIGHT_LANES
                 for c in (lanes or {}).get(lane) or []
                 if c.get("identifier") and c.get("identifier") not in epics}
    epics.update(read_epics(lops, in_flight))
    population = list(cards if population is None else population)
    stages, reasons = read_stages(groomer.repo_of(c) for c in population)
    waiting: dict = {}
    if batch_lanes is not None and release_stage.PRELAUNCH in stages.values():
        waiting = (batch_lanes() if callable(batch_lanes) else batch_lanes) or {}
    batches = batch_rows([
        *(((_state(c) or "Intake"), [c]) for c in population),
        *((lane, (lanes or {}).get(lane)) for lane in IN_FLIGHT_LANES),
        *((lane, waiting.get(lane)) for lane in BATCH_LANES)])
    return facts(lanes=lanes, named=named, epics=epics, batches=batches,
                 stages=stages, stage_reasons=reasons)


def board(readiness: dict, *, population=(), verdicts: dict | None = None,
          threshold: int | None = None) -> dict:
    """What `evaluate` reads: the facts, the verdicts, and the files cited so
    often across the five lanes that they are reference, not ownership —
    `collision_report`'s boilerplate rule, over Intake and the four lanes,
    counted by path as rule 2 compares them (DRE-6908)."""
    threshold = groomer.BOILERPLATE_THRESHOLD if threshold is None else threshold
    counts: Counter = Counter()
    for c in population:
        counts.update(groomer.file_paths(c.get("description")))
    for rows in (readiness.get("lanes") or {}).values():
        for row in rows:
            counts.update(set(row.get("files") or ()))
    return {**readiness, "verdicts": verdicts or {}, "rules": load(),
            "boilerplate": {name for name, n in counts.items() if n > threshold}}


# --------------------------------------------------------------------------- #
# the rules                                                                    #
# --------------------------------------------------------------------------- #

def built_out(record: dict) -> bool:
    """Is this In Progress epic built out — `reconcile._not_built_out`
    answering None (DRE-6407)? In Progress, with children, and
    `epic_cap.counts_against_cap(record, count_rollup_parents=True)` false: no
    child `buildable()`, no open child epic, the children page read to the
    end."""
    return (_state(record) == epic_cap.IN_PROGRESS
            and bool(epic_cap._children(record))
            and not epic_cap.counts_against_cap(record,
                                                count_rollup_parents=True))


def _waits_on_open_card(card: dict, board: dict, record: dict) -> dict | None:
    names, said = [], []
    for named in _named_on(card, board.get("verdicts")):
        light = (board.get("named") or {}).get(named)
        if light is None or "unread" in light:
            why = (light or {}).get("unread") or "it was not read"
            said.append((_say(record, "unread_reason", names=named, why=why),
                         _say(record, "epic_condition", names=named)))
            names.append(named)
            continue
        state = _state(light)
        if state not in OPEN_STATES:
            continue
        if not _is_epic(light):
            said.append((_say(record, "reason", names=named, state=state),
                         _say(record, "condition", names=named)))
            names.append(named)
            continue
        if state == epic_cap.IN_PROGRESS:
            epic = (board.get("epics") or {}).get(named)
            if epic is None or "unread" in epic:
                why = (epic or {}).get("unread") or "its children were not read"
                said.append((_say(record, "unread_reason", names=named, why=why),
                             _say(record, "epic_condition", names=named)))
                names.append(named)
                continue
            if built_out(epic):
                continue
        said.append((_say(record, "epic_reason", names=named, state=state),
                     _say(record, "epic_condition", names=named)))
        names.append(named)
    return _row(record, names, said) if names else None


def _writes_none_of_it(card: dict, lane: str, other: dict, board: dict) -> bool:
    """Does the in-flight `other` leave `card` free to build what both name
    (DRE-7814)? A PROOF card writes only its record and names files to read
    them; a built-out epic's only open children are ones nothing builds; and
    a card formally blocked by `card` is waiting on `card` itself. Holding on
    any of them is a deadlock. An epic outside In Progress, or one whose
    record is missing or unread, is not built out. A row written before
    DRE-7814 carries none of the three fields and reads as an ordinary card."""
    if proof_and_demo.is_proof(other.get("title") or ""):
        return True
    if other.get("epic") and lane == epic_cap.IN_PROGRESS:
        epic = (board.get("epics") or {}).get(other.get("identifier"))
        if epic is not None and "unread" not in epic and built_out(epic):
            return True
    return card.get("identifier") in (other.get("blocked_by") or ())


def _file_named_in_flight(card: dict, board: dict, record: dict) -> dict | None:
    # The same path, never the bare name (DRE-6908): `scripts/runners/README.md`
    # and `console/backend/monitors/README.md` are two files, and a bare
    # `README.md` is the repo's root file, matching only another bare one.
    mine = groomer.file_paths(card.get("description")) - \
        set(board.get("boilerplate") or ())
    if not mine:
        return None
    repo = groomer.repo_of(card)
    names, said = [], []
    for lane in IN_FLIGHT_LANES:
        for other in (board.get("lanes") or {}).get(lane) or []:
            # Same repo only, as `collision_report` reads a collision: a
            # shared basename in two repositories is two different files.
            if other.get("identifier") == card.get("identifier") \
                    or other.get("repo") != repo:
                continue
            shared = sorted(mine & set(other.get("files") or ()))
            if not shared or _writes_none_of_it(card, lane, other, board):
                continue
            files = ", ".join(f"`{f}`" for f in shared)
            said.append((_say(record, "reason", names=other["identifier"],
                              state=lane, files=files),
                         _say(record, "condition", names=other["identifier"])))
            names.append(other["identifier"])
    return _row(record, names, said) if names else None


def _child_of_epic_not_started(card: dict, board: dict, record: dict) -> dict | None:
    parent = card.get("parent") or {}
    state = _state(parent)
    if not parent.get("identifier") or state not in PARENT_NOT_STARTED:
        return None
    named = parent["identifier"]
    return _row(record, [named], [(_say(record, "reason", names=named, state=state),
                                   _say(record, "condition", names=named))])


def open_question(description: str | None) -> dict | None:
    """The first open `decide before building` question, or None.

    `{"heading", "item", "more"}`: a `##` or `###` heading whose text carries
    `DECIDE`, any case, with at least one list item beneath it before the next
    heading of its level or higher. None whatever the headings say when the
    card carries the CEO's `## Decisions from the CEO` block
    (`answer_into_card.HEADING`), read the way that module reads it."""
    lines = (description or "").splitlines()
    if any(line.rstrip() == answer_into_card.HEADING for line in lines):
        return None
    for start, line in enumerate(lines):
        heading = _HEADING.match(line)
        if not heading or len(heading.group(1)) not in (2, 3) \
                or DECIDE not in heading.group(2).lower():
            continue
        level, items = len(heading.group(1)), []
        for below in lines[start + 1:]:
            ends = _HEADING.match(below)
            if ends and len(ends.group(1)) <= level:
                break
            item = _ITEM.match(below)
            if item:
                items.append(" ".join(item.group(1).split()))
        if items:
            return {"heading": " ".join(heading.group(2).split()),
                    "item": items[0], "more": len(items) - 1}
    return None


def _undecided_question(card: dict, board: dict, record: dict) -> dict | None:
    found = open_question(card.get("description"))
    if found is None:
        return None
    # Cut as a table cell is cut (`groomer._cell`); the page escapes the pipes
    # and defangs the whole cell when it renders the row.
    question = f'"{groomer._trim(found["item"])}"'
    if found["more"]:
        question += f" (+{found['more']} more)"
    question += f' under "{groomer._trim(found["heading"])}"'
    return _row(record, [], [(_say(record, "reason", question=question),
                              _say(record, "condition"))])


def _roll_up_parent(card: dict, board: dict, record: dict) -> dict | None:
    epics = [c.get("identifier") for c in
             ((card.get("children") or {}).get("nodes") or [])
             if (c.get("title") or "").lstrip().lower().startswith("[epic]")]
    epics = sorted((e for e in epics if e), key=groomer._card_sort_key)
    if not epics:
        return None
    return _row(record, epics, [(_say(record, "reason", names=", ".join(epics)),
                                 _say(record, "condition"))])


def _prelaunch(repo: str, board: dict) -> bool:
    return (board.get("stages") or {}).get(repo) == release_stage.PRELAUNCH


def _rides_in_batch(card: dict, board: dict, record: dict) -> dict | None:
    """Another open card in the same `prelaunch` repo names `card` on its
    `Batch closes:` line (DRE-10833). Read off `board["batches"]` only, never
    a description, so a proposal replayed from its JSON gives the same
    answer."""
    repo = groomer.repo_of(card)
    if not _prelaunch(repo, board):
        return None
    me = card.get("identifier")
    names, said = [], []
    for entry in board.get("batches") or ():
        batch = entry.get("identifier")
        if not batch or batch == me or entry.get("repo") != repo \
                or me not in (entry.get("closes") or ()):
            continue
        said.append((_say(record, "reason", names=batch),
                     _say(record, "condition", names=batch)))
        names.append(batch)
    return _row(record, names, said) if names else None


def _on_polish_list(card: dict, board: dict, record: dict) -> dict | None:
    """The card wears the polish list's label in a `prelaunch` repo, read
    through `polish_list.frozen` (DRE-10831)."""
    repo = groomer.repo_of(card)
    labels = (card.get("labels") or {}).get("nodes")
    if not polish_list.frozen(labels, (board.get("stages") or {}).get(repo)):
        return None
    return _row(record, [], [(_say(record, "reason", repo=repo),
                              _say(record, "condition", repo=repo))])


#: The seven evaluated rules, by the id their record carries.
EVALUATORS = {
    "read-waits-on-open-card": _waits_on_open_card,
    "file-named-by-in-flight-card": _file_named_in_flight,
    "child-of-epic-not-in-progress": _child_of_epic_not_started,
    "undecided-question": _undecided_question,
    "roll-up-parent": _roll_up_parent,
    "rides-in-batch": _rides_in_batch,
    "polish-list": _on_polish_list,
}


def evaluate(card: dict, board: dict) -> list[dict]:
    """Every rule `card` trips, in the data file's order —
    `[{"rule", "names", "reason", "condition"}]`, `[]` when it is ready."""
    out = []
    for record in board.get("rules") or load():
        rule = EVALUATORS.get(record.get("id"))
        if record.get("applied_by") != APPLIED_HERE or rule is None:
            continue
        row = rule(card, board, record)
        if row is not None:
            out.append(row)
    return out


# --------------------------------------------------------------------------- #
# CLI                                                                          #
# --------------------------------------------------------------------------- #

def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p_check = sub.add_parser("check", help="the data file and the evaluators "
                                           "agree on the rule ids")
    p_check.add_argument("--rules", default=None,
                         help="the data file to check (default %s)" % RULES_PATH)
    args = parser.parse_args(argv)
    problems = check(args.rules)
    for problem in problems:
        print(f"groom-readiness: {problem}")
    if problems:
        return 1
    rules = load(args.rules)
    print(f"groom-readiness: {len(rules)} rule(s), {len(EVALUATORS)} "
          f"evaluated here — the data file and the evaluators agree")
    return 0


if __name__ == "__main__":
    sys.exit(main())
