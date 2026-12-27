#!/usr/bin/env python3
"""The epic cap, as data (DRE-5134).

The CEO capped the epics in motion at 15 on 2026-09-28: 45 epics were In
Progress, a sort of them found 14 real builds and 16 close-outs, and the cap
fits the 14 builds plus one slot. `config/epic-cap.json` is the single copy of
that number, and this module is the single counting rule on the pipeline side.
The operator console reads the same file over the GitHub contents API.

On 2026-12-19 the CEO took the cap out of the way (DRE-11631): the file holds
999, a number no fleet reaches, because `load` requires a positive integer.
The rule, the line and the receipts below are unchanged, and still decide
whatever number the file holds. Two other limits still hold, and this does
not change them: the admission limit (`config/admission.json`, rule 5
below), and each live initiative mandate's `epics` slots, which `room_for`
applies AHEAD of the cap when the automatic start (`auto_start.decide`,
condition 3) starts an epic the CEO did not approve himself — an initiative
at its `epics` gets no slot however far the fleet is under the cap. On
2026-12-19 the live mandates held DeltaSolv MVP 2, Forge 1 and Loops 1
(standing), each signed by the CEO on 2026-12-12. A mandate is the console's
record (`scripts/mandate.py`), so raising one is a re-signing there, not a
change here. An epic the CEO approves runs through `decide`, which reads the
cap and not the split; while the automatic start's switch is live
(`config/auto-start.json`), the admission limit governs his approvals too
(rule 5).

Five things live here and nowhere else:

  * **the counting rule** — an epic counts iff it is In Progress and it has
    at least one BUILDABLE child: open (not Done, Canceled or Duplicate), not
    itself an epic (`mid_epic.is_epic`), not titled `PROOF:`
    (`proof_and_demo.is_proof`), and not labeled `hand-built` or `no-code`
    (DRE-5918, the CEO's "yes, I agree. Build it" of 2026-10-05) — or any
    other person mark the routing vocabulary declares, read off
    `routing_verdict.person_marks` (DRE-6226). An epic
    takes a slot only while it has a card left to build. Once only proof,
    check or hand-done cards remain, it stops taking a slot. A parent whose
    only open children are epics takes none either: each child epic counts
    for itself, so a parent counts once, not again for each child epic.
    `count_rollup_parents` keeps its meaning — when true, an open child epic
    also holds the parent's slot. This is stricter than the Overview board's
    `epic_column` in agent-bureau, which sets proofs aside by title only. The
    cap also sets aside `hand-built`/`no-code` checks, such as DRE-4721's
    seven-day check, because no agent builds them. A read that cannot see a
    whole epic — its children page or a child's label page truncated — counts
    the epic rather than guessing a slot free. On 10-05 the older rule, any
    child not an epic and Done ones included, counted 17 epics where five had
    a card left to build.
  * **the set-aside rule** (DRE-10455) — `set_aside(epic)`: an epic that
    counts, whose every buildable child waits only on cards outside it,
    holds no slot in `in_motion()`. Read off the children's `blocks`
    relations (`prose_blockers.relation_blockers`), and unsure means it
    counts. `counts_against_cap` — the "built out" check three readers share
    — does not change. When a set-aside epic counts again the fleet may run
    past the cap, and nothing new starts until it is back under (the CEO's
    decision of 2026-12-13).
  * **the order of the line** — Linear priority (Urgent, High, Medium, Low,
    none last), then approval time (the OLDEST entry into In Progress after
    the newest entry into Planning, `createdAt` as the fallback), then the
    identifier.
  * **the decision** the approval gate makes — `start` or `queue`, in five
    rules, each named on stderr when it answers. The sweep asks the same five
    for an approved epic a blocker epic has released with no decision on
    record (DRE-6618, `reconcile.ask_cap_for_released_epic`). Rule 5 is the
    admission limit's (DRE-10075): it is asked only while the automatic
    start's switch is live (`auto_start_switch.gate`), and queues an approval
    the limit has no room for. `decide` does not ask it for an epic the sweep
    already started — a pipeline-authored `▶️ epic-started:` receipt newer
    than the epic's newest entry into In Progress (`sweep_start_on_record`,
    DRE-10931): the sweep asked the limit on `main`, and a checkout trailing
    it must not send that start back to Green Light. Rule 0 is a confirmed P0 or P1 bug's
    (DRE-10068): asked first, only when the caller names who this run is
    (`viewer`), it starts a Bug epic whose level `bug_level` confirms at a
    level that skips the limits, with the cap and the admission limit full.
  * **the split by initiative** (DRE-9949) — `split(cap, mandates,
    in_motion_by_initiative)` and `room_for(initiative_name, split)`, pure
    functions over the live mandates `scripts/mandate.py` reads. Only a dated
    initiative (`ends` a date) holds slots: it holds its `epics`. A standing
    one holds none and borrows a free slot, one no epic is in and no dated
    initiative holds unused. A dated initiative has room while its own epics
    in motion are under its `epics` and the fleet is under the cap; a
    standing one while its own are under its `epics` and the fleet plus the
    dated initiatives' unused held slots is under the cap. Epics under no
    initiative, or under one with no live mandate, count toward the fleet and
    hold nothing. The split never starts an epic past the cap whatever the
    mandates add up to — the fleet runs past it only when a set-aside epic
    counts again (the set-aside rule above). The cap and the counting rule above do not change. The automatic
    start calls the split: `reconcile._start_auto_epics` builds it and
    `auto_start.decide` asks `room_for` (condition 3, `fits-mandate`). The
    approval gate's `decide` and the sweep of the waiting line read the cap,
    not the split.

The waiting line is every `Green Light` epic carrying `epic-queued`. The label
alone is not the line: an epic that left Green Light any other way has left
the line (`labeled_elsewhere()` finds those for the sweep).

Nothing here posts a comment or moves a card. The receipt bodies are composed
here, WITHOUT the pipeline-act trailer; the card that posts one wraps it with
`pipeline_act.receipt`.

CLI:

    python3 scripts/epic_cap.py check                  # validate the file
    python3 scripts/epic_cap.py show                   # the count and the line
    python3 scripts/epic_cap.py decide --epic DRE-N [--receipt-file PATH]

`decide` prints exactly `start` or `queue`. Exit 2: the cap file could not be
read. Exit 3: Linear could not be read, or, with the automatic start's switch
live, the admission count could not be (DRE-10075) — with `--receipt-file`,
an unread receipt naming the read that failed is in the file, so the gate
holds the approval instead of letting it through unread.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import bug_level  # noqa: E402 — a bug's confirmed level, for rule 0 (DRE-10068)
import bureau_read  # noqa: E402 — the read door (DRE-9557)
import door_reads  # noqa: E402 — the asked epic, its children and its lane moves (DRE-9557)
import lane_contract  # noqa: E402 — the queue's names (DRE-6749)
import linear_ops  # noqa: E402
import linear_teams  # noqa: E402 — the teams every read asks for (DRE-7162)
import mid_epic  # noqa: E402 — ONE rule for "a child is an epic"
import proof_and_demo  # noqa: E402 — ONE rule for "a child is a proof"
import prose_blockers  # noqa: E402 — the card gate's own reading of a blocker (DRE-10455)
import review_rerun  # noqa: E402 — the act that asks the cap again (DRE-6493)
import routing_verdict  # noqa: E402 — ONE answer to "a person's mark" (DRE-6226)

ROOT = os.path.dirname(_HERE)
#: Resolved off this script's own directory, so a product-repo checkout finds
#: it under `.bureau-pipeline/config/` exactly as `lane_contract.py` does.
CAP_PATH = os.path.join(ROOT, "config", "epic-cap.json")

QUEUED_LABEL = "epic-queued"
QUEUED_TAG = "epic-queued"
STARTED_TAG = "epic-started"
#: What both receipts of the automatic start say, and no other start does.
NO_PRESS = "started this epic with no press"
REDISPATCHED_TAG = "epic-start-redispatched"
LEFT_TAG = "epic-left-line"
QUEUED_ACT = "epic-approval-queued"
STARTED_ACT = "epic-queue-started"
LEFT_ACT = "epic-line-second-reading"
REDISPATCHED_ACT = "epic-start-redispatched"
#: The sweep's hold on the children of an epic the cap has not decided yet
#: (DRE-6493) — `promotion_refusal`.
UNDECIDED_TAG = "epic-cap-undecided"
#: The activate route's note once the cap answered `start`. `plan.yml` spells
#: it in shell; `tests/test_epic_cap_approval_race.py` holds the two the same.
ACTIVATED_NOTE = "▶️ Epic activated"

#: The one repo whose periodic sweep starts waiting epics (DRE-5152).
START_OWNER_SLUG = "bureau-pipeline"

#: A child in one of these lanes is the record that the epic has already run:
#: only the activate route promotes a child out of Queued. Read off the
#: epic's own children, never off its comment thread — `count_comments`
#: reads the fifty newest comments, and a running epic's `▶️ Epic activated`
#: comment falls out of that window within a day. The start lanes are the
#: contract's (`lane_contract.START_LANES`, DRE-7112), so a child in the
#: dispatch lane counts exactly as one in Todo did.
ACTIVATED_STATES = (*lane_contract.START_LANES, "In Review", "Done")

IN_PROGRESS = "In Progress"
GREEN_LIGHT = "Green Light"
PLANNING = "Planning"

#: A child in one of these lanes has nothing left to build (DRE-5918).
CLOSED_STATES = ("Done", "Canceled", "Duplicate")
#: The routing vocabulary's own constant, aliased (DRE-6226). `reconcile`
#: imports this module, so this used to restate the string; `routing_verdict`
#: imports neither, so the alias is import-safe, and
#: `tests/test_epic_cap_buildable.py` holds the two the same object.
HAND_BUILT_LABEL = routing_verdict.HAND_BUILT_LABEL


def unbuilt_labels() -> tuple:
    """The marks that hold no slot: `routing_verdict.person_marks()`, read
    off the vocabulary each time (DRE-6226). A child carrying one is built by
    a person or is not code, so no agent builds it — `operator-step`,
    `no-code` and `hand-built` since DRE-6227 marked OPERATOR. Read as
    `UNBUILT_LABELS`, the name callers have always used."""
    return routing_verdict.person_marks()

#: Linear numbers priority 0 none, 1 Urgent, 2 High, 3 Medium, 4 Low
#: (`scripts/groomer.py` reads the same field). None ranks after Low.
PRIORITY_NAMES = {1: "Urgent", 2: "High", 3: "Medium", 4: "Low"}
_NO_PRIORITY_RANK = 5

HISTORY_WINDOW = 250

# Page sizes. Linear prices a request on the nodes it COULD return and refuses
# one priced too high — `reconcile.EPIC_RECORD_PAGE` records it. The yardstick
# this repo knows Linear answers is `backlog_children`: 100 cards × a
# 50-comment window = 5,000 nodes, live since DRE-2929. Both pages are sized
# under it, and `tests/test_epic_cap.py` recomputes each weight off the
# selection's own `first:`/`last:` numbers, so a connection widened later fails
# there rather than at Linear.
#
# An In Progress node reads each child's state and labels (DRE-5918), so the
# children connection is 100 wide, not 250: the widest epic counted on
# 2026-10-05, DRE-4721, had 50 children. One node can return 100 children,
# 100 × 10 labels and 100 × 1 grandchild probes: 1,200 nodes, so 4 a page is
# 4,800. Ten labels cover the widest child read that day, at eight. Neither
# page is trusted to be whole: each selects `pageInfo { hasNextPage }`, and an
# epic with more children than the page, or a child with more labels than
# its page and no mark among the ones read, counts. Linear also prices each
# `state { name }` object. The yardstick was measured the same way, by
# connections, so the comparison stays like for like. Still one request a
# page and no request per epic.
#
# Each child also reads its `blocks` inverse relations, ten wide, in the shape
# `prose_blockers` reads (DRE-10455): an epic whose every buildable child waits
# only on cards outside it is set aside (`set_aside`). That makes one node
# 100 + 100 × 10 + 100 × 1 + 100 × 10 = 2,200, so 2 a page is 4,400, under the
# yardstick. A child whose relation page was not read to the end is never
# read as waiting. 55 In Progress issues are 28 requests.
IN_MOTION_PAGE = 2
# A waiting node can return 250 history entries: 16 a page is 4,000.
WAITING_PAGE = 16
LABELED_PAGE = 100

IN_MOTION_NODE = """
             identifier title priority createdAt state { name }
             children(first: 100) { nodes {
               identifier title state { name }
               labels(first: 10) { nodes { name } pageInfo { hasNextPage } }
               children(first: 1) { nodes { id } }
               inverseRelations(first: 10) { nodes { type issue { identifier state { name } } } pageInfo { hasNextPage } }
             } pageInfo { hasNextPage } }"""

WAITING_NODE = """
             identifier title priority createdAt state { name }
             history(last: 250) { nodes { createdAt toState { name } } }"""

# `last:` is deliberate: `history(first: n)` is the n NEWEST entries and
# `history(last: n)` the n OLDEST, ascending (DRE-5034,
# tests/fixtures/dre-5034-history-2026-09-29.json). The first approval is the
# one wanted, so the oldest end is the one read.
#
# The ASKED epic is read through another window since DRE-9557: its newest
# `EPIC_HISTORY` lane MOVES, off the read door (`read_epic`), which serves
# the newest end only. `_line_with` ranks it against the waiting epics read
# here, so the two windows meet in one `_order_key`. They are the same
# history — the epic's whole — for any epic with no more than 250 history
# entries, since a move is an entry and the door's 250 moves then hold every
# one; this is every epic the line has held so far, DRE-3624 being the
# longest on record at past fifty entries. Past 250 entries each window can
# miss an approval, at opposite ends: a waiting epic re-planned after its
# oldest 250 entries keeps its first approval here, and the asked epic
# approved before its newest 250 moves with no re-plan inside them takes the
# oldest In Progress entry among them. Each says so: `fleet_state` reads a
# waiting epic's window whole, and `read_epic` prints a line when the door
# says the epic made more moves than it served. The whole-team page stays on
# Linear, and moving it onto the newest end would re-rank every waiting epic,
# which is not this card's change.
#
# Each of the three reads asks for every team `config/linear-teams.json` names
# (DRE-7162), sent as `$teams` by `_paged` at call time: a second company's
# In Progress epic counts against the same fleet-wide cap as a `DRE` one.

IN_MOTION_QUERY = """query($after: String, $teams: [String!]!) {
           issues(first: %d, after: $after, filter: {
             team: {key: {in: $teams}},
             state: {name: {eq: "In Progress"}}
           }) { nodes {%s
           } pageInfo { hasNextPage endCursor } } }""" % (IN_MOTION_PAGE, IN_MOTION_NODE)

WAITING_QUERY = """query($after: String, $teams: [String!]!) {
           issues(first: %d, after: $after, filter: {
             team: {key: {in: $teams}},
             state: {name: {eq: "Green Light"}},
             labels: {name: {eq: "%s"}}
           }) { nodes {%s
           } pageInfo { hasNextPage endCursor } } }""" % (
    WAITING_PAGE, QUEUED_LABEL, WAITING_NODE,
)

LABELED_QUERY = """query($after: String, $teams: [String!]!) {
           issues(first: %d, after: $after, filter: {
             team: {key: {in: $teams}},
             labels: {name: {eq: "%s"}},
             state: {name: {neq: "Green Light"}}
           }) { nodes {
             identifier state { name }
           } pageInfo { hasNextPage endCursor } } }""" % (LABELED_PAGE, QUEUED_LABEL)

#: The asked epic's read (DRE-9557): how many of its lane moves are asked
#: for — the 250 `history(last: 250)` read until then — and how old a door
#: answer it takes, the children read's own bound for all three reads.
EPIC_HISTORY = 250
EPIC_MAX_AGE = bureau_read.CHILDREN_MAX_AGE

_FELL_BACK = (
    "(approval time: no In Progress entry among the 250 oldest history "
    "entries; using createdAt)"
)


class EpicCapError(RuntimeError):
    """The cap file is missing or malformed. Raised, never defaulted: a cap
    nobody chose is worse than no answer, because it looks like a decision."""


# --------------------------------------------------------------------------- #
# the file                                                                     #
# --------------------------------------------------------------------------- #

def load(path: str | None = None) -> dict:
    """The cap file, validated. `cap` a positive integer and
    `count_rollup_parents` a boolean; every other key is a record no reader
    depends on."""
    path = path or CAP_PATH
    try:
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, ValueError) as e:
        raise EpicCapError(f"cannot read the epic cap at {path}: {e}") from e
    if not isinstance(doc, dict):
        raise EpicCapError(f"{path}: expected an object carrying cap and "
                           "count_rollup_parents")
    if "cap" not in doc:
        raise EpicCapError(f"{path}: the key cap is missing")
    cap = doc["cap"]
    # bool is an int in Python; `true` is not a cap anybody chose.
    if isinstance(cap, bool) or not isinstance(cap, int) or cap < 1:
        raise EpicCapError(f"{path}: cap must be a positive integer, not {cap!r}")
    if "count_rollup_parents" not in doc:
        raise EpicCapError(f"{path}: the key count_rollup_parents is missing")
    if not isinstance(doc["count_rollup_parents"], bool):
        raise EpicCapError(
            f"{path}: count_rollup_parents must be true or false, not "
            f"{doc['count_rollup_parents']!r}"
        )
    return doc


# --------------------------------------------------------------------------- #
# the counting rule                                                            #
# --------------------------------------------------------------------------- #

def _state(record: dict) -> str:
    return ((record or {}).get("state") or {}).get("name") or ""


def _children(record: dict) -> list:
    return (((record or {}).get("children") or {}).get("nodes")) or []


def _truncated(connection) -> bool:
    """The page said there is more than it returned."""
    return bool(((connection or {}).get("pageInfo") or {}).get("hasNextPage"))


def _child_is_epic(child: dict) -> bool:
    return mid_epic.is_epic(child.get("title") or "",
                            has_children=bool(_children(child)),
                            shape=child.get("shape"))


def _is_open(child: dict) -> bool:
    return _state(child) not in CLOSED_STATES


def buildable(child: dict) -> bool:
    """Open, not an epic, not a proof, and not marked for a person. A child
    whose label page was truncated with no mark among the labels read is
    buildable: an unread mark is not a mark."""
    if not _is_open(child) or _child_is_epic(child):
        return False
    if proof_and_demo.is_proof(child.get("title") or ""):
        return False
    labels = {(n.get("name") or "").lower()
              for n in (((child.get("labels") or {}).get("nodes")) or [])}
    return not labels.intersection(unbuilt_labels())


def follow_on(child: dict) -> bool:
    """Open, not an epic, and not `buildable`: a proof, or a card marked for a
    person — the work that carries on by itself once an epic's builds are Done
    (DRE-7948). The complement of `buildable` among open non-epic children,
    never a definition of its own: the epic close names these, and the sweep
    still promotes one whose epic is Done."""
    return _is_open(child) and not _child_is_epic(child) and not buildable(child)


def _rollup_flag(count_rollup_parents: bool | None) -> bool:
    if count_rollup_parents is None:
        return load()["count_rollup_parents"]
    return count_rollup_parents


def counts_against_cap(epic: dict, *, count_rollup_parents: bool | None = None) -> bool:
    """In Progress, and at least one `buildable` child (DRE-5918) — or, when
    roll-up parents count, at least one open child epic. An epic whose
    children page was truncated counts: the unread children might be cards
    left to build. The flag defaults to the file."""
    if _state(epic) != IN_PROGRESS:
        return False
    children = _children(epic)
    if any(buildable(c) for c in children):
        return True
    if _truncated((epic or {}).get("children")):
        return True
    if _rollup_flag(count_rollup_parents):
        return any(_is_open(c) and _child_is_epic(c) for c in children)
    return False


def _waits_outside(blocker: str, states: dict, inside: set, waiting: set) -> bool:
    """One unmet blocker of a child, read for `set_aside`: a card outside the
    epic in a lane that is read and is not In Progress, or a child of the
    same epic already found waiting. An outside blocker In Progress may be
    released at build-done by the card gate (`reconcile.card_relation_blockers`,
    DRE-7774), and one whose lane was not read is unsure — neither waits."""
    if blocker in inside:
        return blocker in waiting
    state = states.get(blocker)
    return bool(state) and state not in ("unknown", IN_PROGRESS)


def set_aside(epic: dict, *, count_rollup_parents: bool | None = None) -> list:
    """The cards outside `epic` it waits on, in identifier order, or `[]`
    when it is not set aside (DRE-10455).

    Set aside only when it counts today (`counts_against_cap`), its children
    page was read to the end, no open child is an epic, and every
    `buildable` child is WAITING. A child waits when its unmet blockers
    (`prose_blockers.relation_blockers`, the card gate's own reading: Done,
    Canceled and Duplicate are met) are at least one, and each is a card
    outside the epic that is not In Progress or a child of the same epic
    that is itself waiting. The waiting set is grown from the children whose
    unmet blockers are all outside until nothing new joins, so a cycle with
    no outside blocker never waits. A child whose relation page was not read
    to the end (`prose_blockers.relations_unknown`) is not waiting. Whenever
    the rule is unsure the epic keeps its slot: it never frees one by
    guessing."""
    flag = _rollup_flag(count_rollup_parents)
    if not counts_against_cap(epic, count_rollup_parents=flag):
        return []
    children = _children(epic)
    if _truncated((epic or {}).get("children")):
        return []
    if any(_is_open(c) and _child_is_epic(c) for c in children):
        return []
    inside = {c.get("identifier") for c in children} - {None}
    candidates = {}
    for child in children:
        if not buildable(child):
            continue
        identifier = child.get("identifier")
        if not identifier or prose_blockers.relations_unknown(child):
            return []
        unmet = prose_blockers.relation_blockers(child)
        if not unmet:
            return []
        candidates[identifier] = (unmet, prose_blockers.blocker_states(child))
    if not candidates:
        return []
    waiting: set = set()
    grew = True
    while grew:
        grew = False
        for identifier, (unmet, states) in candidates.items():
            if identifier in waiting:
                continue
            if all(_waits_outside(b, states, inside, waiting) for b in unmet):
                waiting.add(identifier)
                grew = True
    if waiting != set(candidates):
        return []
    outside = {b for unmet, _ in candidates.values() for b in unmet if b not in inside}
    return sorted(outside, key=_identifier_key)


def set_aside_epics(epics, *, count_rollup_parents: bool | None = None) -> list:
    """`(epic, outside blockers)` for each epic `set_aside` leaves out of
    `in_motion`, in the order read."""
    flag = _rollup_flag(count_rollup_parents)
    out = []
    for epic in epics:
        blockers = set_aside(epic, count_rollup_parents=flag)
        if blockers:
            out.append((epic, blockers))
    return out


def in_motion(epics, *, count_rollup_parents: bool | None = None) -> list:
    """The In Progress epics that count against the cap, less the ones
    `set_aside` finds waiting only on cards outside them (DRE-10455). Only
    this reads the set-aside rule; `counts_against_cap` alone stays the
    built-out check (`reconcile._not_built_out`,
    `proof_dispatch._not_built_out`, `groom_readiness.built_out`)."""
    flag = _rollup_flag(count_rollup_parents)
    return [e for e in epics if counts_against_cap(e, count_rollup_parents=flag)
            and not set_aside(e, count_rollup_parents=flag)]


# --------------------------------------------------------------------------- #
# the split by initiative (DRE-9949)                                           #
# --------------------------------------------------------------------------- #

@dataclass(frozen=True)
class Split:
    """The cap's slots split by initiative. `held` and `unused` are keyed by
    each DATED initiative's name; `borrowable` is the free slots a standing
    initiative may borrow; `in_motion` is the fleet's total. The fields after
    those four are what `room_for` reads to answer one initiative."""
    held: dict
    unused: dict
    borrowable: int
    in_motion: int
    cap: int = 0
    epics: dict = field(default_factory=dict)  # every live mandate's `epics`
    standing: frozenset = frozenset()          # the standing initiatives' names
    own: dict = field(default_factory=dict)    # epics in motion per mandated name


def split(cap: int, mandates: dict, in_motion_by_initiative: dict) -> Split:
    """Split `cap` by the live `mandates` (`{name: mandate.Mandate}`) over
    the epics in motion grouped by initiative (`{name or None: [ids]}`).

    A dated mandate holds `epics` slots, and the ones its own epics in motion
    do not fill are held unused. A standing mandate holds none. An epic under
    `None`, or under a name `mandates` does not hold, counts toward the fleet
    and holds nothing. Pure: no read, no write."""
    by_name = in_motion_by_initiative or {}
    total = sum(len(ids or ()) for ids in by_name.values())
    own = {name: len(by_name.get(name) or ()) for name in mandates}
    standing = frozenset(name for name, m in mandates.items() if m.standing)
    held = {name: m.epics for name, m in mandates.items() if name not in standing}
    unused = {name: max(0, held[name] - own[name]) for name in held}
    borrowable = max(0, cap - total - sum(unused.values()))
    return Split(held=held, unused=unused, borrowable=borrowable,
                 in_motion=total, cap=cap,
                 epics={name: m.epics for name, m in mandates.items()},
                 standing=standing, own=own)


def room_for(initiative_name: str | None, split: Split) -> tuple[bool, str]:
    """Whether `initiative_name` may start one more epic, and why, in numbers.

    Its own epics in motion must be under its `epics`. Then a dated
    initiative needs the fleet under the cap; a standing one needs the fleet
    plus the dated initiatives' unused held slots under the cap — a free slot
    nobody holds. So no start it allows takes the fleet past the cap,
    whatever the mandates add up to; only a set-aside epic counting again
    does (DRE-10455)."""
    if initiative_name is None or initiative_name not in split.epics:
        return False, f"{initiative_name or 'no initiative'} has no live mandate"
    own, epics = split.own.get(initiative_name, 0), split.epics[initiative_name]
    mine = f"{own} of {epics} {initiative_name} epics in motion"
    if own >= epics:
        return False, mine
    if initiative_name in split.standing:
        held_unused = sum(split.unused.values())
        fleet = (f"{split.in_motion} in motion + {held_unused} held unused "
                 f"of {split.cap}")
        ok = split.in_motion + held_unused < split.cap
    else:
        fleet = f"{split.in_motion} in motion of {split.cap}"
        ok = split.in_motion < split.cap
    return (True, f"{mine}; {fleet}") if ok else (False, fleet)


# --------------------------------------------------------------------------- #
# the order of the line                                                        #
# --------------------------------------------------------------------------- #

def _approval_entry(epic: dict) -> str | None:
    """The OLDEST entry into In Progress after the newest entry into Planning
    (after nothing, for an epic never re-planned), or None.

    The CEO moving a queued epic to In Progress again adds a NEWER entry, and
    must not send the epic to the back of its band — so the first approval is
    kept. An epic re-planned and approved again is approved anew."""
    entries = (((epic or {}).get("history") or {}).get("nodes")) or []
    # `history(last: 250)` answers ascending already; the sort is stable and
    # only guards against a window read in the other order.
    entries = sorted(entries, key=lambda n: n.get("createdAt") or "")
    approved = None
    for entry in entries:
        to = ((entry.get("toState") or {}).get("name")) or ""
        if to == PLANNING:
            approved = None
        elif to == IN_PROGRESS and approved is None and entry.get("createdAt"):
            approved = entry["createdAt"]
    return approved


def _newest_entry_into(epic: dict, lane: str) -> str | None:
    """The `createdAt` of the NEWEST history entry into `lane`, or None.

    Read off the same window `_approval_entry` reads. With `IN_PROGRESS` it is
    the move a plan run was dispatched on: the sweep's start advances the epic
    and then posts its receipt, so a receipt that belongs to THIS start is
    newer than this entry, and one from an earlier start, since bounced, is
    not (DRE-10931)."""
    entries = (((epic or {}).get("history") or {}).get("nodes")) or []
    times = [entry["createdAt"] for entry in entries
             if ((entry.get("toState") or {}).get("name")) == lane
             and entry.get("createdAt")]
    return max(times) if times else None


def approval_time(epic: dict) -> str:
    """When this epic was approved in its current planning attempt, falling
    back to its own `createdAt` when no such entry is in the window."""
    return _approval_entry(epic) or (epic or {}).get("createdAt") or ""


def approval_fell_back(epic: dict) -> bool:
    """True when `approval_time` is the epic's `createdAt`, not an approval."""
    return _approval_entry(epic) is None


def priority_rank(priority) -> int:
    """1 Urgent … 4 Low as themselves; 0, none or anything else after Low."""
    try:
        value = int(priority or 0)
    except (TypeError, ValueError):
        value = 0
    return value if value in PRIORITY_NAMES else _NO_PRIORITY_RANK


def _identifier_key(identifier: str):
    """DRE-99 before DRE-100: the team, then the number."""
    team, _, number = (identifier or "").rpartition("-")
    return (team, int(number)) if number.isdigit() else (identifier or "", -1)


def _order_key(epic: dict):
    return (priority_rank(epic.get("priority")), approval_time(epic),
            _identifier_key(epic.get("identifier") or ""))


def queue_order(waiting) -> list:
    """The line: Priority, then approval time oldest first, then identifier."""
    return sorted(waiting, key=_order_key)


def place(identifier: str, waiting) -> tuple[int, int]:
    """`identifier`'s 1-based place in the line, and the line's length."""
    line = queue_order(waiting)
    for k, epic in enumerate(line, start=1):
        if epic.get("identifier") == identifier:
            return k, len(line)
    raise ValueError(f"{identifier} is not in the line")


def free_slots(fleet: dict) -> int:
    return max(0, fleet["cap"] - len(fleet["in_motion"]))


# --------------------------------------------------------------------------- #
# the decision                                                                 #
# --------------------------------------------------------------------------- #

def activated_before(epic: dict) -> bool:
    """A child in one of `ACTIVATED_STATES`: this epic has already run."""
    return any(_state(c) in ACTIVATED_STATES for c in _children(epic))


def _line_with(fleet: dict, identifier: str, epic: dict) -> list:
    """The waiting line with the asked epic inserted, once."""
    record = {**(epic or {}), "identifier": identifier}
    others = [e for e in fleet["waiting"] if e.get("identifier") != identifier]
    return queue_order(others + [record])


def _others_in_motion(fleet: dict, identifier: str) -> list:
    return [e for e in fleet["in_motion"] if e.get("identifier") != identifier]


def _rule(fleet: dict, identifier: str, epic: dict, *,
          admission: tuple[bool, str] | None = None,
          viewer: str | None = None) -> tuple[str, int, str]:
    """(answer, rule number, the line saying why). `admission` is
    `auto_start_switch.gate()`'s answer: None while the switch is off, and
    then rule 5 is never asked. `viewer` is who this run is
    (`linear_ops.viewer_id()`): None, and rule 0 is never asked."""
    # A confirmed P0 or P1 bug skips the cap and the admission limit
    # (DRE-10068). The CEO's approval is his own act, so no kept-act test is
    # made here: a kept-act card under the epic still waits for him.
    if viewer is not None and bug_level.skips_limits(epic, viewer):
        level = bug_level.confirmed_level(epic, viewer)
        return "start", 0, (
            f"{identifier} is a bug at a confirmed {level}, which skips the cap "
            "and the admission limit"
        )
    cap = fleet["cap"]
    if activated_before(epic):
        return "start", 1, (
            f"{identifier} has a child in {'/'.join(ACTIVATED_STATES)}, so it "
            "has run before — a running epic re-approved after an amendment, or "
            "a re-planned epic with delivered children — and an epic in motion "
            "is never queued"
        )
    others = len(_others_in_motion(fleet, identifier))
    if others >= cap:
        return "queue", 2, (
            f"{others} of {cap} epics are in motion besides {identifier}, at or "
            "above the cap"
        )
    line = _line_with(fleet, identifier, epic)
    ahead = [e.get("identifier") for e in line[:place(identifier, line)[0] - 1]]
    free = cap - others
    counts = (
        f"{others} of {cap} epics in motion besides {identifier}, "
        f"{len(ahead)} waiting ahead, {free} slot{'' if free == 1 else 's'} free"
    )
    # The epics ahead keep their claim on the first free slots (DRE-5934).
    if len(ahead) >= free:
        return "queue", 3, (
            f"{counts}: every free slot is owed to the epics ahead "
            f"({', '.join(ahead)})"
        )
    # The admission limit (DRE-10075): live, an approval it has no room for
    # waits in line, so a burst of approvals cannot fill Hand-work.
    if admission is not None and not admission[0]:
        return "queue", 5, (
            f"{counts}: the admission limit has no room — {admission[1]}"
        )
    return "start", 4, f"{counts}: room for this one{' too' if ahead else ''}"


def decision(fleet: dict, identifier: str, epic: dict, *,
             admission: tuple[bool, str] | None = None,
             viewer: str | None = None) -> str:
    """`start` or `queue`, printing on stderr which rule answered.

    0. start — `viewer` is given and the epic is a Bug card whose confirmed
       level skips the limits (`bug_level.skips_limits`, P0 or P1,
       DRE-10068). Asked first, so before rule 1 and before rule 5. With
       `viewer` None it is never asked, and rules 1 to 5 answer as before.
    1. start — the epic has already run (`activated_before`): an epic in motion
       is never frozen by its own amendment.
    2. queue — the epics in motion OTHER than this one are at or above the cap.
    3. queue — the waiting epics that rank ahead of this one are as many as
       the free slots, or more: each free slot is owed to an epic ahead.
    5. queue — `admission` is given and its `has_room` is false: the
       automatic start's switch is live and the admission limit has no room
       (DRE-10075). `admission` is `auto_start_switch.gate()`'s answer, None
       while the switch is off, and then this rule is never asked. Asked
       after rule 3 and before rule 4, so an epic that has run is never
       queued by the limit.
    4. start — otherwise: more slots are free than are owed to the epics
       ahead (DRE-5934 — 8 slots were free and one epic ahead, and rule 3
       used to yield every free slot to the head of the line).

    Two approvals in the same minute at cap − 1 may both queue (healed by the
    sweep's next pass) or both start (healed when the next epic closes). Both
    windows are the sweep's cadence, and both are accepted."""
    answer, number, why = _rule(fleet, identifier, epic, admission=admission,
                                viewer=viewer)
    print(f"epic-cap: {answer} — rule {number}: {why}", file=sys.stderr)
    return answer


def receipt_for(fleet: dict, identifier: str, epic: dict, *,
                admission: tuple[bool, str] | None = None,
                viewer: str | None = None) -> str:
    """The queued receipt for `identifier`, its place computed with it in the
    line. Rule 3 names the epic ahead that takes the free slot.

    While `admission` says the limit has no room, the body is the admission
    limit's own, carrying its line, whichever of rules 2, 3 and 5 answered:
    the sweep starts nobody from the line until the limit has room
    (`reconcile.start_queued_epics`), so the cap's own bodies — a start when
    an epic in motion finishes, or on the sweep's next pass — would promise
    a start that cannot happen (DRE-10075). Its place in line still says how
    many wait ahead."""
    _, number, _ = _rule(fleet, identifier, epic, admission=admission, viewer=viewer)
    line = _line_with(fleet, identifier, epic)
    k, n = place(identifier, line)
    if admission is not None and not admission[0]:
        return admission_queued_receipt(k, n, admission[1])
    ahead = line[0].get("identifier") if number == 3 else None
    # The subject leaves the set-aside list as it leaves the count: a receipt
    # never names its own epic among the epics not counted.
    aside = [(e, b) for e, b in (fleet.get("set_aside") or ())
             if (e or {}).get("identifier") != identifier]
    return queued_receipt(k, n, len(_others_in_motion(fleet, identifier)),
                          fleet["cap"], ahead=ahead, set_aside=aside)


# --------------------------------------------------------------------------- #
# the promotion hold (DRE-6493)                                                #
# --------------------------------------------------------------------------- #

def _when(iso: str | None):
    try:
        return datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def _pipeline_note_since(thread: list, green_lit_at: str | None, openers) -> bool:
    """A pipeline-authored comment opening with one of `openers`, posted after
    the green light. Authorship is `linear_ops.comment_records`' — a note
    anyone else wrote records nothing. With no green light to read, any such
    note counts. A note whose time cannot be read does not follow an approval
    that can."""
    since = _when(green_lit_at) if green_lit_at else None
    for row in thread or []:
        if not row.get("authored_by_pipeline"):
            continue
        body = (row.get("body") or "").lstrip()
        if not body.startswith(tuple(openers)):
            continue
        if not green_lit_at:
            return True
        at = _when(row.get("created_at"))
        if since is not None and at is not None and at > since:
            return True
    return False


def queue_on_record(thread: list, green_lit_at: str | None) -> bool:
    """The cap's other answer on record after the current approval: a
    pipeline-authored `⏸️ epic-queued:` receipt (DRE-6618). With
    `start_on_record`, the two kinds of decision the cap leaves."""
    return _pipeline_note_since(thread, green_lit_at, (f"⏸️ {QUEUED_TAG}:",))


def start_on_record(thread: list, green_lit_at: str | None) -> bool:
    """A pipeline-authored start after the current approval: the activate
    route's `ACTIVATED_NOTE`, or the sweep's own `▶️ epic-started:` receipt.

    Authorship is `linear_ops.comment_records`' — a note anyone else wrote
    starts nothing. With no green light to read, any pipeline start counts.
    A note whose time cannot be read does not follow an approval that can."""
    return _pipeline_note_since(thread, green_lit_at,
                                (ACTIVATED_NOTE, f"▶️ {STARTED_TAG}:"))


def sweep_start_on_record(thread: list, since: str | None) -> bool:
    """The sweep's own `▶️ epic-started:` receipt, pipeline-authored and newer
    than `since` — the epic's newest entry into In Progress
    (`_newest_entry_into`). The one start that is an admission decision the
    sweep made against the limit on `main` (DRE-10931).

    Narrower than `start_on_record` on purpose: the activate route's
    `ACTIVATED_NOTE` is the plan run's own earlier answer, never a decision
    made anywhere else. With no `since` nothing counts, and a receipt whose
    time cannot be read never does."""
    if not since:
        return False
    return _pipeline_note_since(thread, since, (f"▶️ {STARTED_TAG}:",))


def promotion_refusal(identifier: str, epic: str, record: dict | None,
                      thread: list | None, green_lit_at: str | None) -> str | None:
    """Why the sweep holds `identifier` in Queued, or None.

    On an approval the relay sends the sweep and `plan.yml` at once, and
    nothing ordered the two. A child the sweep promotes first makes rule 1 of
    `decision` true — "a child out of Queued, so this epic has run" — and the
    epic starts past the cap (2026-10-05, Portico sweep 37392493131). So the
    children of an In Progress epic that has never run wait until a start
    follows the current approval (`start_on_record`).

    An epic with a child out of Queued has run, and is never held here. An
    unread record abstains: the epic gate already holds a child whose epic
    Linear did not answer. An unread thread (None) abstains too, for the
    reason `reconcile.epic_thread` gives: holding every child of every
    epic on a failed read would freeze the board, and the hold cannot tell
    a missing start from one it could not see.

    The full sweep that meets this hold asks the cap itself for an epic a
    blocker epic released (DRE-6618) — the approval was days earlier, with
    nothing to start — and a hold it does not settle is on the stall clock
    (`promotion_stall.CLOCKED_TAGS`). The re-run act stays the way a person
    asks sooner.

    `thread` must be the WHOLE thread (`reconcile.whole_epic_thread`): the
    start is written once, and an epic that has not moved a child piles
    critic and plan markers on top of it until it leaves the fifty-comment
    window — a hold read off the window would never lift (DRE-5639).

    The receipt names `QUEUE_LANE`, the lane the child was parked in, so it
    reads right on either side of DRE-6742's flip (DRE-6749)."""
    if record is None or _state(record) != IN_PROGRESS or activated_before(record):
        return None
    if thread is None or start_on_record(thread, green_lit_at):
        return None
    why = f"no start is on record since it was approved ({green_lit_at or 'time unknown'})"
    return (
        f"⏸️ {UNDECIDED_TAG}: {identifier} waits in {lane_contract.QUEUE_LANE} — "
        f"its epic {epic} is In Progress, but the epic cap has not decided whether it starts or "
        f"waits in line ({why}). The children move when the epic is activated "
        f"or started from the line; if it is queued they stay here. To ask the "
        f"cap again, comment `{review_rerun.RERUN_REVIEW_ACT}` on {epic}."
    )


# --------------------------------------------------------------------------- #
# the receipts (bodies only — the posting card adds the pipeline-act trailer)  #
# --------------------------------------------------------------------------- #

_ORDER_SENTENCE = (
    "The line runs in Priority order (Urgent, High, Medium, Low, oldest "
    "approval first)."
)
_MOVE_UP = "Change its Priority to move it up the line."
_NOT_AGAIN = (
    "Moving it to In Progress again neither starts it nor changes its place."
)


def _set_aside_sentence(set_aside) -> str:
    """One sentence naming each set-aside epic and the outside cards it
    waits on (DRE-10455), or nothing."""
    named = [f"{(epic or {}).get('identifier')} (waits on {', '.join(blockers)})"
             for epic, blockers in (set_aside or ())]
    if not named:
        return ""
    return (
        " Not counted, because they wait only on work outside them: "
        f"{', '.join(named)}."
    )


def queued_receipt(place: int, total: int, in_motion: int, cap: int, *,
                   ahead: str | None = None, set_aside=None) -> str:
    """`⏸️ epic-queued:` — approved and waiting in line. With `ahead`, the
    rule-3 wording: a slot is free and that epic takes it first. The cap
    wording, with no `ahead`, also names each epic `set_aside` left out of
    the count and the outside cards it waits on — `fleet_state`'s
    `(epic, outside blockers)` pairs (DRE-10455)."""
    if ahead:
        why = (
            f"A slot is free, and {ahead} is ahead of this epic in line — the "
            "sweep starts it first, on its next pass, then this one in its turn."
        )
    else:
        why = (
            f"{in_motion} of {cap} epics are in motion, each with a card left "
            "to build, so the sweep starts this one when one of them has no "
            "card left to build."
        ) + _set_aside_sentence(set_aside)
    return (
        f"⏸️ {QUEUED_TAG}: approved and waiting in line — place {place} of "
        f"{total}. {why} {_ORDER_SENTENCE} {_MOVE_UP} {_NOT_AGAIN}"
    )


def admission_queued_receipt(place: int, total: int, line: str) -> str:
    """`⏸️ epic-queued:` — approved, and waiting because the admission limit
    has no room (rule 5, DRE-10075). `line` is `admission.line`'s."""
    return (
        f"⏸️ {QUEUED_TAG}: approved and waiting for room under the admission "
        f"limit — place {place} of {total}. {line}. The sweep starts it once "
        "open person-steps and unproven epics are back under the cap and a slot "
        f"is free. {_ORDER_SENTENCE} {_MOVE_UP} {_NOT_AGAIN}"
    )


def auto_started_receipt(reason: str, in_motion: int, cap: int) -> str:
    """`▶️ epic-started:` — the automatic start began this epic with no press
    (posted under `STARTED_ACT` by the sweep's live start, DRE-10075's
    sibling). `in_motion` counts this one. The opener is the one
    `start_on_record` and the replay read as the sweep's own start, never
    the CEO's approval."""
    return (
        f"▶️ {STARTED_TAG}: all five conditions of the automatic start held, so "
        f"the sweep {NO_PRESS} — {reason}. {in_motion} of "
        f"{cap} epics are now in motion, this one included."
    )


def bug_started_receipt(reason: str, in_motion: int, cap: int) -> str:
    """`▶️ epic-started:` — the sweep's live start began a confirmed P0 or P1
    bug epic with no press, past the limits (DRE-10068). Posted under
    `STARTED_ACT`, as `auto_started_receipt` is; `in_motion` counts this one
    and may be above `cap`, which a bug is allowed to pass."""
    return (
        f"▶️ {STARTED_TAG}: a confirmed P0 or P1 bug skips the limits, so the "
        f"sweep {NO_PRESS} — {reason}. {in_motion} of "
        f"{cap} epics are now in motion, this one included."
    )


def left_the_line_receipt() -> str:
    """`✋ epic-left-line:` — the second reading of an epic that had started by
    itself leaves it to the CEO, and it lost its place (DRE-13771). The reason
    stays in the sweep's log."""
    return (
        f"✋ {LEFT_TAG}: this plan is no longer in line. It started by itself "
        f"once; read again before its next start, it needs an approval. It waits "
        f"in {GREEN_LIGHT}. Next, read the plan again; to approve it, move it to "
        f"{IN_PROGRESS}."
    )


def started_by_itself(records) -> bool:
    """Whether the automatic start ever began this epic: a pipeline receipt of
    `auto_started_receipt` or `bug_started_receipt` is on its thread, however
    old and whatever start came after it (DRE-13771). `records` is
    `linear_ops.comment_records(..., whole_thread=True)`."""
    return any(record.get("authored_by_pipeline")
               and (record.get("body") or "").lstrip().startswith(f"▶️ {STARTED_TAG}:")
               and NO_PRESS in record["body"]
               for record in records or ())


def released_started_receipt(fleet: dict, identifier: str, waited_on) -> str:
    """`▶️ epic-started:` — the sweep asked the cap for an approved epic the
    epics it `waited_on` released, and the cap had room (DRE-6618). The count
    is the epics in motion with this one."""
    in_motion = len(_others_in_motion(fleet, identifier)) + 1
    return (
        f"▶️ {STARTED_TAG}: what this epic waited on ({', '.join(waited_on)}) "
        "has no card left to build, and no start or place in line was on "
        "record since it was approved, so the sweep asked the epic cap itself. "
        f"There was room: {in_motion} of {fleet['cap']} epics are now in "
        "motion, this one included, and its children move to build in order."
    )


def unread_receipt(reason: str) -> str:
    """`⏸️ epic-queued:` — approved, but the count could not be read."""
    reason = " ".join(str(reason or "no reason given").split())[:300]
    return (
        f"⏸️ {QUEUED_TAG}: approved — but the fleet's count of epics in motion "
        f"could not be read ({reason}). The epic waits in line, and the sweep "
        "starts it on its next pass if there is room. Priority and first "
        f"approval decide its place. {_NOT_AGAIN}"
    )


def admission_unread_receipt(reason: str) -> str:
    """`⏸️ epic-queued:` — approved, but the admission limit's count could not
    be read (DRE-10075). The fleet's count was read; the sweep starts nobody
    from the line while the admission count cannot be read either
    (`reconcile.start_queued_epics`)."""
    reason = " ".join(str(reason or "no reason given").split())[:300]
    return (
        f"⏸️ {QUEUED_TAG}: approved — but the admission limit's count of open "
        f"person-steps and unproven epics could not be read ({reason}). The "
        "epic waits in line, and the sweep starts it only once that count can "
        "be read again, the admission limit has room and a slot is free. "
        f"Priority and first approval decide its place. {_NOT_AGAIN}"
    )


def started_receipt(place_was: int, in_motion: int, cap: int) -> str:
    """`▶️ epic-started:` — the sweep started a waiting epic. `in_motion`
    counts this one."""
    return (
        f"▶️ {STARTED_TAG}: a slot opened and this epic was next in line "
        f"(place {place_was}) — the sweep started it, and {in_motion} of {cap} "
        "epics are now in motion."
    )


# --------------------------------------------------------------------------- #
# the reads                                                                    #
# --------------------------------------------------------------------------- #

def _paged(query: str) -> tuple[list, int]:
    """`linear_ops.gql_paged` over every configured team
    (`linear_teams.team_keys`, DRE-7162), and how many requests it made.

    The count is measured, not derived from the node count: `gql_paged` stops
    on `hasNextPage`, and a page count computed from the rows would be a claim
    about Linear's paging rather than a record of it.

    An unreadable teams setting is the cap's own config defect, raised as
    `EpicCapError` before any request: `decide` exits 2 on it and the sweep's
    two epic phases skip with their named notice, as for `config/epic-cap.json`."""
    try:
        teams = linear_teams.team_keys()
    except linear_teams.LinearTeamsError as e:
        raise EpicCapError(str(e)) from e
    real = linear_ops.gql
    made = [0]

    def counted(q, variables=None):
        made[0] += 1
        return real(q, variables)

    linear_ops.gql = counted
    try:
        nodes = linear_ops.gql_paged(query, {"teams": teams})
    finally:
        linear_ops.gql = real
    return nodes, made[0]


def _waiting() -> tuple[list, int]:
    nodes, made = _paged(WAITING_QUERY)
    return queue_order(nodes), made


def waiting_line() -> list:
    """The waiting query alone, in queue order — one request while the line is
    short, so a pass with nobody waiting never pays for the in-motion read."""
    return _waiting()[0]


def fleet_state() -> dict:
    """The cap, the epics in motion and the line, in two paged reads, and
    under `set_aside` each `(epic, outside blockers)` pair `set_aside` left
    out of the count (DRE-10455). An epic set aside on one read counts again
    on the first read where any of its buildable children can run.

    The sweep's `_fetch_active_cards` fetches neither priority nor the
    children's own children, so it cannot be reused. In Progress cards with
    no children come back too — there is no server-side has-children filter —
    and `counts_against_cap` drops them."""
    doc = load()
    flag = doc["count_rollup_parents"]
    issues, in_motion_requests = _paged(IN_MOTION_QUERY)
    waiting, waiting_requests = _waiting()
    print(
        f"epic-cap: the fleet read made {in_motion_requests + waiting_requests} "
        f"Linear request(s) — {in_motion_requests} for {len(issues)} In Progress "
        f"issue(s), {waiting_requests} for {len(waiting)} waiting epic(s)",
        file=sys.stderr,
    )
    return {
        "cap": doc["cap"],
        "count_rollup_parents": flag,
        "in_motion": in_motion(issues, count_rollup_parents=flag),
        "set_aside": set_aside_epics(issues, count_rollup_parents=flag),
        "waiting": waiting,
    }


def labeled_elsewhere() -> list:
    """Every issue of a configured team carrying `epic-queued` whose state is not Green Light —
    labeled, and not in the line. The sweep (DRE-5152) strips the label from
    the ones outside In Progress, and confirms the activation of the In
    Progress ones it started."""
    nodes, _ = _paged(LABELED_QUERY)
    return [n for n in nodes if _state(n) != GREEN_LIGHT]


def read_epic(identifier: str) -> dict:
    """The asked epic — its identifier, title, priority, `createdAt` and lane,
    its lane moves OLDEST first, which its approval time is read off, and its
    children's lanes, which answer `activated_before`. Its `labels` and its
    newest `linear_ops.COMMENT_WINDOW` comments come too, the shape
    `bug_level.confirmed_level` reads for rule 0 (DRE-10068).

    Three reads through `door_reads` (DRE-9557), each falling back to Linear
    only through its `door_reads.linear_*` copy, named by its `read-fallback:`
    line: the epic's own fields (`door_reads.cards`), its newest
    `EPIC_HISTORY` lane moves (`door_reads.lane_history`, at repo scope) and
    its children (`door_reads.children`, at repo scope, archived children
    left out as Linear's `children { … }` leaves them).

    The approval is read off the NEWEST end: `_approval_entry` anchors on the
    newest entry into Planning. A door answer that says the epic made more
    moves than it served (`hasNextPage`) is kept as it is and said on stderr —
    never read again through the copy, whose `history(first: n)` is the n
    newest history ENTRIES, every field change among them, so the moves it
    holds are a subset of the door's newest n moves and can only reach less
    far back. A `linear-hold` is raised (`bureau_read.ReadUnknown`), and Linear
    is not asked; an epic neither the door nor Linear answers raises
    `LinearError`."""
    found = door_reads.cards([identifier], max_age=EPIC_MAX_AGE,
                             comments=linear_ops.COMMENT_WINDOW)
    if not found:
        raise linear_ops.LinearError(f"Linear returned no issue for {identifier}")
    epic = found[0]
    # Exactly one node: the door's answer is refused unless it holds one per
    # identifier asked, and the copy raises rather than return fewer.
    (moves,) = door_reads.lane_history([identifier], max_age=EPIC_MAX_AGE,
                                       first=EPIC_HISTORY, scope="repo")
    children = door_reads.children(identifier, max_age=EPIC_MAX_AGE, scope="repo",
                                   include_archived=False)
    history = ((moves or {}).get("history") or {}).get("nodes") or []
    if (((moves or {}).get("history") or {}).get("pageInfo") or {}).get("hasNextPage"):
        print(f"epic-cap: {identifier} made more lane moves than the {len(history)} read — "
              f"its approval time is read off those {len(history)}, the newest",
              file=sys.stderr)
    return {
        **{key: epic.get(key) for key in ("title", "priority", "createdAt", "state")},
        "identifier": epic.get("identifier") or identifier,
        "history": {"nodes": [{"createdAt": m.get("createdAt"), "toState": m.get("toState")}
                              for m in reversed(history)]},
        "children": {"nodes": [{"state": child.get("state")} for child in children]},
        "labels": epic.get("labels"),
        "comments": epic.get("comments"),
    }


# --------------------------------------------------------------------------- #
# CLI                                                                          #
# --------------------------------------------------------------------------- #

def _cmd_check(_args) -> int:
    doc = load()
    print(
        f"epic-cap: {CAP_PATH} ok — cap {doc['cap']}, count_rollup_parents "
        f"{str(doc['count_rollup_parents']).lower()}"
    )
    return 0


def _cmd_show(_args) -> int:
    fleet = fleet_state()
    count, cap = len(fleet["in_motion"]), fleet["cap"]
    over = (f" — over the cap; nothing new starts until the count is under {cap}"
            if count > cap else "")
    print(f"Epics in motion: {count} of {cap}{over}")
    for epic in fleet["in_motion"]:
        print(f"  {epic.get('identifier')}  {epic.get('title') or ''}")
    print(f"Waiting in line: {len(fleet['waiting'])}")
    for k, epic in enumerate(fleet["waiting"], start=1):
        name = PRIORITY_NAMES.get(priority_rank(epic.get("priority")), "No priority")
        line = (f"  {k}. {epic.get('identifier')}  [{name}]  approved "
                f"{approval_time(epic)}  {epic.get('title') or ''}")
        if approval_fell_back(epic):
            line += f"  {_FELL_BACK}"
        print(line)
    aside = fleet.get("set_aside") or []
    print(f"Set aside, waiting on work outside them: {len(aside)}")
    for epic, blockers in aside:
        print(f"  {epic.get('identifier')}  {epic.get('title') or ''}  "
              f"waits on {', '.join(blockers)}")
    return 0


def _write(path: str | None, body: str) -> None:
    if path:
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(body)


#: Every way a Linear read fails. `KeyError` is here for one key only —
#: `linear_ops.api_key()` raises a bare `KeyError("LINEAR_API_KEY")` inside
#: Actions — and `_unreadable` sends any other `KeyError` back up as the code
#: defect it is. `JSONDecodeError` is `gql` handed a body that is not JSON.
_READ_FAILURES = (linear_ops.LinearError, OSError, KeyError, json.JSONDecodeError)


def _unreadable(e: BaseException) -> str | None:
    """Why Linear could not be read, or None when `e` is not a read failure."""
    if isinstance(e, KeyError):
        return "LINEAR_API_KEY is not set" if e.args == ("LINEAR_API_KEY",) else None
    if isinstance(e, json.JSONDecodeError):
        return f"Linear's answer was not JSON: {e}"
    return str(e)


def _swept_in(identifier: str, epic: dict) -> bool:
    """True when the sweep's `▶️ epic-started:` receipt is on `identifier`'s
    thread, newer than its newest entry into In Progress — the move this plan
    run was dispatched on (DRE-10931). Says so on stderr.

    No In Progress entry in the window reads no thread. A thread that cannot
    be read is said and is never a start: the epic is decided as before."""
    since = _newest_entry_into(epic, IN_PROGRESS)
    if since is None:
        return False
    try:
        # Whole: a receipt can sit behind fifty later comments
        # (`reconcile.whole_epic_thread`).
        thread = linear_ops.comment_records(identifier, whole_thread=True)
    except Exception as e:  # noqa: BLE001 — an unread thread is never a start
        why = " ".join(str(e).split()) or type(e).__name__
        print(f"epic-cap: the thread of {identifier} could not be read — {why}; "
              "deciding as before", file=sys.stderr)
        return False
    started = [row for row in thread or [] if sweep_start_on_record([row], since)]
    if not started:
        return False
    print(f"epic-cap: {identifier} was started by the sweep at "
          f"{started[-1].get('created_at')} — the admission limit is not "
          "asked again", file=sys.stderr)
    return True


def _cmd_decide(args) -> int:
    identifier = args.epic
    load()  # exit 2 before any Linear read when the cap is unreadable (and `_paged`
    # does the same for an unreadable teams setting)
    try:
        fleet = fleet_state()
        epic = read_epic(identifier)
    except bureau_read.ReadUnknown as e:
        if not e.skip:
            raise
        # The door says Linear's bucket is held (DRE-9557): the approval is
        # held as one Linear could not be read, and Linear is not asked.
        bureau_read.note_skip(f"the epic cap's read of {identifier}", e.reason)
        try:
            _write(args.receipt_file, unread_receipt(f"the read door says {e.reason}"))
        except OSError as w:
            print(f"epic-cap: the unread receipt could not be written to "
                  f"{args.receipt_file}: {w}", file=sys.stderr)
        return 3
    except _READ_FAILURES as e:
        reason = _unreadable(e)
        if reason is None:
            raise
        print(f"epic-cap: Linear could not be read: {reason}", file=sys.stderr)
        try:
            _write(args.receipt_file, unread_receipt(reason))
        except OSError as w:
            print(f"epic-cap: the unread receipt could not be written to "
                  f"{args.receipt_file}: {w}", file=sys.stderr)
        return 3
    # Who this run is, read only for a Bug card: rule 0 reads a confirmed
    # level in the pipeline's own voice (DRE-10068). A read that fails is
    # said and reads as None — no bug level counts, and rules 1 to 5 answer.
    viewer = None
    if bug_level.is_bug(epic):
        try:
            viewer = linear_ops.viewer_id()
        except Exception as e:  # noqa: BLE001 — every doubt reads as no level
            why = " ".join(str(e).split()) or type(e).__name__
            print(f"epic-cap: who this run is could not be read — {why}; no bug "
                  "level counts", file=sys.stderr)
    gate = None
    # A confirmed P0 or P1 makes no admission read: rule 0 starts it, so a
    # count that cannot be read never holds one.
    # Nor does an epic the sweep already started (DRE-10931): the sweep asked
    # the admission limit on `main`, so this checkout's limit — older while
    # `stable` trails — is not asked again, and `gate` stays None. Rules 1 to
    # 4 still answer.
    if not bug_level.skips_limits(epic, viewer) and not _swept_in(identifier, epic):
        # The admission limit (DRE-10075), read only while the automatic
        # start's switch is live — `gate` answers None, with no read, while it
        # is off. Imported here: `admission` imports this module.
        import auto_start_switch  # noqa: PLC0415

        try:
            gate = auto_start_switch.gate()
        except Exception as e:  # noqa: BLE001 — an unread count is an unread approval
            why = " ".join(str(e).split()) or type(e).__name__
            print(f"epic-cap: the admission count could not be read: {why}",
                  file=sys.stderr)
            try:
                _write(args.receipt_file, admission_unread_receipt(why))
            except OSError as w:
                print(f"epic-cap: the unread receipt could not be written to "
                      f"{args.receipt_file}: {w}", file=sys.stderr)
            return 3
    answer = decision(fleet, identifier, epic, admission=gate, viewer=viewer)
    print(answer)
    if answer == "queue":
        _write(args.receipt_file, receipt_for(fleet, identifier, epic, admission=gate,
                                              viewer=viewer))
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="The epic cap (DRE-5134).")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check", help="validate config/epic-cap.json")
    sub.add_parser("show", help="the epics in motion and the line")
    decide = sub.add_parser("decide", help="start or queue one approved epic")
    decide.add_argument("--epic", required=True)
    decide.add_argument("--receipt-file")
    args = parser.parse_args(argv)
    handler = {"check": _cmd_check, "show": _cmd_show, "decide": _cmd_decide}[args.cmd]
    try:
        return handler(args)
    except EpicCapError as e:
        print(f"epic-cap: {e}", file=sys.stderr)
        return 2
    except _READ_FAILURES as e:
        reason = _unreadable(e)
        if reason is None:
            raise
        print(f"epic-cap: Linear could not be read: {reason}", file=sys.stderr)
        return 3


def __getattr__(name: str):
    """`epic_cap.UNBUILT_LABELS` — the name callers have always read (PEP
    562), built from `unbuilt_labels` on each read so the vocabulary decides
    it (DRE-6226). Anything else is the AttributeError it would have been."""
    if name == "UNBUILT_LABELS":
        return unbuilt_labels()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


if __name__ == "__main__":
    sys.exit(main())
