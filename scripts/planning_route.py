#!/usr/bin/env python3
"""Planning branches three ways on the shape (DRE-2844).

Every card arriving in Planning was planned as if it were an epic: it owed a
full plan artifact and it stopped in Green Light for the CEO. For a one-line
config change that is a planner run, a document, and a human decision spent on
something nobody needed to decide.

This module is the branch. It reads the shape stamped by `planning_shape.py`
(DRE-2843) and answers *which route does this card take out of Planning*:

  * **one-off** — checked, then straight to the build queue. No plan artifact,
    no green light, and it never reaches the CEO. Unless the check cannot route
    it at all, which is the one case where it does — see below.
  * **epic** — the existing path, unchanged: plan artifact, children, green
    light. `plan.yml` performs it; nothing here re-implements it. One case
    inside it is told apart (DRE-5242): a RETURNED CHILD of an epic —
    `returned_child()` below — is split into siblings under its parent and
    canceled, because a card has no children. `decide` says so as a step
    output and the planner prompt reads it.
  * **roll-up** — handed to the planner, which splits it into child epics under
    the card, each planned and green-lit on its own; the card itself is never
    approved for building (DRE-4699; the plan.yml route is DRE-4718's).

## The routing is the file's, not this module's

`config/planning-shapes.json` already declares every shape's destination, the
actor accountable for it there, whether the sweep may promote it and the marks
the stamp applies — all of it bound to `config/lane-contract.json`. Repeating
any of that here would give the pipeline two answers to the same question, and
the one that drifts is always the copy. So `Route` READS the file, and the two
gates this card adds are DERIVED from it rather than tabulated per shape:

    a route stops for a green light  ⟺  the file names a HUMAN as the actor
                                        accountable at its destination

and the plan artifact is what that green light is given on, so a route with no
green light has nothing to give one on. Move `epic`'s actor to an agent in the
file and the CEO stop moves with it — which is what "changing the file changes
the routing" has to mean to be worth claiming.

## The trap this route must not walk back into

A one-off has no parent epic, and `reconcile.promote_ready` skips a card whose
parent epic is not in an active state. DRE-2735 made the gate verdict-driven
where there is no parent: the one-off's ROUTING VERDICT is its approval,
"written at Planning exit" — and this module is that exit. So the one-off route
carries the mechanical routing check with it and stamps what it decides. Absent
that verdict the most common card this design produces would sit in Queued
forever, re-planned by the relevance-decay rule and landed right back in the
same hole, burning a planner run each cycle.

`tests/test_planning_route.py` exercises the promotion rather than trusting
2735 being closed.

## The verdict is READ OFF THE CARD, never defaulted (DRE-3038)

The check routes a one-off exactly as `routing_verdict.route()` routes a child:
role label, then the anchored title convention, then a declared
`**Operator step:**` line in the body (DRE-9224), then the acceptance criteria,
then NEEDS WORK when the card states none. It used to answer with one fixed
FLEET sentence for every one-off, because `mid_epic.is_epic()` read
`agent:planner` as "this is an epic" — and every card the relay dispatches here
from Planning carries that label, so the precedence never ran. DRE-3018 and
DRE-3020 were both stamped FLEET with zero `- [ ]` items between them; a card
whose criteria said "by hand" would have been too. That label says who OWNS the
card; the shape stamp says what it is, and the stamp is what this passes on.

A one-off nothing can route does not leave Planning quietly with a verdict
saying it is unbuildable. It takes the escalation exit with the reason — the
one exit that is not a plan (DRE-2848) — so the CEO, or the classifier, gets it
back. Nothing is stamped on that path: the card has not left the planning
segment, so it is not carrying a verdict out of it.

## And that answer is shared, not copied (DRE-4593)

A planner-created epic's CHILDREN needed the same mechanical answer, and nothing
wrote one for them: the sweep refused seven of DRE-4467's eight cards with
`routing-no-verdict` and they sat until a person stamped them by hand. The fix
is a batch stamper (`scripts/plan_child_verdicts.py`), and what it must NOT be
is a second classifier. So the answer above lives in `mechanical_verdict()`,
which `_one_off_check` and that batch both call. A one-off and a planner's child
are both one card and one pull request — the plan prompt decomposes an epic into
exactly that — so the judgement branch's argument holds for both, and two
readings of it is how the two readings drift.

## A person's card is routed before any model reads it (DRE-5805)

Precedence 1 is "no model is asked", and on the one-off route a model was
asked first: `plan.yml` runs the pre-approval critic before the exit, and the
exit — where the label precedence ran — only on the critic's pass. A card
wearing `agent:ops` was asked whether an agent could build it, honestly
answered no, and was sent back. So `decide` runs the same mechanical read on a
one-off and writes `person_verdict()`'s answer as a step output; `plan.yml`
skips the critic on it and runs the exit on it.

## A re-planned card leaves with a fresh verdict (DRE-4884)

A card sent back to Planning used to leave on the verdict it was sent back
from: `_one_off_check` found the old one and stamped nothing, and the sweep
routed the card on it — DRE-4724 went back to the start lane marked
`hand-built` on a WORKBENCH its rewrite had removed the reason for. So the
exit retires, on the record, every verdict written before the card re-entered
Planning (`routing_verdict.retiring`), takes off a `hand-built` the old verdict
put on when the new one does not, and then decides and stamps exactly as for a
card on its first trip.

## An epic still to be planned waits on its open blocker (DRE-6651)

DRE-6589 reached Planning with a formal `blockedBy` relation on an In Progress
card, and the planner could only ask the CEO "wait, or plan now?" — a question
the board already answered. So `decide`, on an epic, also reads its formal
blockers, its children and its lane history, and writes `wait=true` with
`waits_on` when a blocker still holds, it has no children and it was never
moved to In Progress. `plan.yml` then posts the `epic-waits` receipt, moves it
to Queued and dispatches no planner. A failed read of the epic's relations,
children or history writes `wait=false`.

A blocker holds by the sweep's own strict rule (DRE-7962), the one its return
pass sends a waiting epic back to Planning on —
`reconcile.epic_blockers_unmet(..., release_at_build_done=False)`, asked of
the helpers it is built from (`strict_blockers`). A blocker that is Done, an
In Progress epic that is built out, or the proof of an epic that is Done or
built out does not hold. One whose built-out check or title-and-parent read
fails does, as the sweep holds it. The wait used to read only
`prose_blockers.TERMINAL`, and DRE-7831 widened the sweep's rule past it: the
return pass sent DRE-7283 back behind built-out DRE-7282, the wait parked it
again, and the two lanes bounced it 148 times in two weeks, each bounce a new
receipt and a planner slot.

The planner can add the blocker itself, after `decide` read none (DRE-7283,
2026-10-25). So `wait` makes the same reading again at the planner's
escalation, and `plan.yml`'s escalation step parks the epic in Queued under
the same receipt instead of asking (DRE-8001).

One exception to that rule is the planner's own (DRE-10019). On 2026-12-08 the
return pass released DRE-9616's open design-approval proof, DRE-9626, and the
planner ran and found it could not plan behind it. A blocker the planner names
as the reason it could not plan is carried in the epic's `⏸️ epic-waits:`
receipt as `(planner-named: <ID>, …)`, and it waits for Done even when it is a
built-out epic or a proof. The sweep reads the marker off the epic's NEWEST
receipt (`reconcile.planner_named_blockers`) — a newer receipt without it ends
that wait — and so do `decide` and `wait`: `epic_wait` reads it only when the
strict rule released a blocker, passes it to `strict_blockers`, and both
commands write the held ones as `named`. A thread that cannot be read names
none here, and the planner names the blocker again. The epic's own reads are
`read_epic_for_wait`'s and its planned-before guard is `planned_before`, the
two seams the route card reads through (DRE-10020).

## A card with no repo never leaves for the build queue (DRE-8145)

DRE-7961 and DRE-7962 reached Planning with no labels at all. The relay sent
both planning runs to its default repo, the critic passed both, and this exit
stamped FLEET on each and parked it in Queued, where no sweep promotes a card
with no repo. The exit read the role label, the title and the criteria, and
never the repo. So `_cmd_exit` now asks `validate_card` first — the gate's own
reading, never a second one here — and a card none of whose `repo:` labels is
a key of `config/repo-map.json` is refused before anything else is written: no
verdict, no mark, no escalation. It is told why, held `no-route` through
`hold.py` and parked in Triage; the hold lifts when the label names a repo on
the rail, and the card comes back to this exit, which routes it afresh.

CLI:

    python3 scripts/planning_route.py check          # validate the routes
    python3 scripts/planning_route.py decide DRE-N [--github-output F]
    python3 scripts/planning_route.py wait DRE-N [--github-output F]  # the epic wait, re-read
    python3 scripts/planning_route.py exit DRE-N      # the one-off / roll-up exit
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lane_contract  # noqa: E402
import planning_shape  # noqa: E402
import routing_verdict  # noqa: E402

# The record this module writes on a card it routes. Same grammar as
# `planning_shape.SHAPE_TAG` and `routing_verdict.VERDICT_TAG`, and
# deliberately NOT either of them: a note that opened with the shape marker
# would be read back as a second stamp on the card it is describing.
ROUTE_TAG = "planning-route"
ROUTE_MARK = "🚦"

# The lane contract's writer glossary calls `operator` "a human, working in
# Linear or running a script by hand". A shape whose accountable actor is one
# of these is a shape that waits for a person — which is the green light.
# Named here rather than inferred from prose, and checked against the glossary
# by `route_problems()`: rename the human in the contract and this fails
# loudly instead of quietly deciding that nothing stops for anyone.
HUMAN_ACTORS = ("operator",)

#: The shape of a card that is one card and one pull request. It was a literal
#: in `exit_plan` alone until DRE-4593's review needed a second reader for it:
#: a planner's CHILD is this shape by construction — the plan prompt decomposes
#: an epic into exactly that, and it is the premise the judgement branch below
#: already rests on — so the batch stamper passes it rather than passing no
#: shape at all. Passing none let `mid_epic.is_epic` fall back to an unanchored
#: `[epic]` in the title, which sent a child carrying that literal down the
#: epic branch and past an explicit role label.
ONE_OFF_SHAPE = "one-off"

#: The `decide` step output naming the verdict a one-off's mechanical read
#: routed to a PERSON, or empty (DRE-5805). `plan.yml` gates the one-off
#: critic on it being empty and the exit on it being set, so it never names a
#: verdict itself — who is a person is `person_verdict`'s to derive.
PERSON_OUTPUT = "person"

#: The refusal a card with no repo gets at the exit, and where it parks
#: (DRE-8145). The lane is a literal, as `planning_escalation.UNREAD_LANE` is,
#: so `ready_lane_writers` and `triage_reasons` can read the destination.
NO_REPO_TAG = "planning-exit-no-repo"
NO_REPO_LANE = "Triage"
#: The hold the refused card carries: the sweep's stranded watchdog writes the
#: same reason for the same defect (DRE-6177), and it lifts on `repo-on-rail`.
NO_ROUTE_REASON = "no-route"
#: The writer file the hold stamp names.
WRITER = "planning_route.py"


class Unroutable(Exception):
    """The card's shape cannot be read, so Planning has no route for it.

    Carries the notice `planning_shape.fault()` wrote and the tag it was
    surfaced under, so a caller posts it once per card without inferring which
    fault it is holding. Deliberately no route on it: defaulting an
    unclassified card would dispatch a one-off nobody classified, or spend the
    CEO's time on an epic nobody declared.
    """

    def __init__(self, notice: str, tag: str | None):
        super().__init__(notice)
        self.notice = notice
        self.tag = tag
        self.route = None


@dataclass(frozen=True)
class Route:
    """One shape's way out of Planning. Every field except the two gates is
    read straight from `config/planning-shapes.json`."""

    shape: str
    destination: str
    actor: str
    promotable: bool
    marks: tuple
    owes_green_light: bool
    owes_plan_artifact: bool

    @property
    def reaches_ceo(self) -> bool:
        """Does this card stop for the human? The whole point of the one-off
        is that the answer is no."""
        return self.owes_green_light


@dataclass(frozen=True)
class Exit:
    """What Planning does with a card it is NOT planning.

    `verdict` is the routing verdict to stamp on the way out, or None — which
    happens in two different cases the `reason` tells apart: the card already
    carries one, and the mechanical check could not decide.

    `escalation` is set when the card does not leave the planning segment at
    all: the check routed it back here, so a person is owed the reason instead
    of the card owing a verdict (DRE-2848). Nothing is stamped on that path —
    the card has not left Planning, so it is not carrying a verdict out of it.
    """

    route: Route
    destination: str
    verdict: str | None
    reason: str
    note: str
    escalation: str | None = None


# --------------------------------------------------------------------------- #
# the routes                                                                   #
# --------------------------------------------------------------------------- #


def _stops_for_a_human(actor: str) -> bool:
    return actor in HUMAN_ACTORS


def route_for(shape: str, doc: dict | None = None) -> Route:
    """The route a card of this shape takes. Raises `UnknownShape` for a word
    the vocabulary does not carry — never a default."""
    green_light = _stops_for_a_human(planning_shape.actor(shape, doc))
    return Route(
        shape=shape,
        destination=planning_shape.destination(shape, doc),
        actor=planning_shape.actor(shape, doc),
        promotable=planning_shape.is_promotable(shape, doc),
        marks=planning_shape.marks(shape, doc),
        owes_green_light=green_light,
        # The artifact IS what the green light is given on (plan.yml: "the plan
        # artifact — what the CEO green-lights"), so a route that stops for
        # nobody has nothing to give one on.
        owes_plan_artifact=green_light,
    )


def routes(doc: dict | None = None) -> tuple:
    """Every route, in the vocabulary's own order."""
    return tuple(route_for(name, doc) for name in planning_shape.shapes(doc))


def destinations(doc: dict | None = None) -> tuple:
    """Every lane this module can put a card in.

    `_cmd_exit` writes `plan.destination` — a lane the vocabulary picked, which
    means the destination is not readable at the call site. This is where it is
    readable, and `ready_lane_writers.py` (DRE-2859) asks for it by name: a
    writer whose lane is computed says which lanes it can reach, or it is
    reported as a writer nothing can check. Read from the file like everything
    else here, so a shape re-pointed at a new lane is covered by saying so once.

    The escalation lane is one of them (DRE-3038): a one-off the mechanical
    check cannot route does not leave Planning, it parks for a person — so this
    module can put a card there, and a census that did not say so would be
    wrong about a writer rather than merely quiet about it.
    """
    lanes = [route.destination for route in routes(doc)]
    try:
        lanes.append(_escalation_lane(doc))
    except Exception as exc:  # noqa: BLE001 — a census must not become a crash
        print(f"planning route: no escalation lane to report ({exc})", file=sys.stderr)
    return tuple(dict.fromkeys(lanes))


def route_problems(doc: dict | None = None) -> list:
    """Everything wrong with the routing, or an empty list.

    The vocabulary's own checks first — a destination that is not a lane, or an
    actor that lane does not permit, is a dead end whichever question you are
    asking. Then the one this module adds: exactly one route stops for the
    human. Every route agentic means no epic ever reaches the CEO; two means
    the front door is expensive again for whichever shape should have been
    cheap.
    """
    problems = list(planning_shape.config_problems(doc))

    glossary = set()
    try:
        glossary = set(lane_contract.writers())
    except Exception as e:  # noqa: BLE001 — an unreadable contract is a problem, not a crash
        problems.append(
            f"the lane contract could not be read, so no actor can be checked "
            f"against its writer glossary: {e}"
        )
    for human in HUMAN_ACTORS:
        if glossary and human not in glossary:
            problems.append(
                f"this module treats {human!r} as the human whose accountability "
                "IS the green light, and the lane contract's writer glossary "
                "does not carry that name — so no shape would stop for anyone"
            )

    try:
        fleet_verdict()
    except routing_verdict.RoutingError as e:
        problems.append(str(e))

    try:
        stopping = [r.shape for r in routes(doc) if r.owes_green_light]
    except planning_shape.ShapeError as e:
        problems.append(str(e))
        return problems
    if len(stopping) != 1:
        problems.append(
            "exactly one shape may stop for a green light; "
            f"{stopping or 'none'} do — a plan is what the CEO approves, and a "
            "vocabulary where every shape waits for a human is the expensive "
            "front door this branch removes"
        )
    return problems


# --------------------------------------------------------------------------- #
# reading a card                                                               #
# --------------------------------------------------------------------------- #


def decide(identifier: str, comment_bodies, doc: dict | None = None) -> Route:
    """The route this card takes out of Planning.

    Raises `Unroutable` when the shape cannot be read — no shape, two shapes,
    or a word the vocabulary does not carry. Those are three different faults
    with three different next actions, and `planning_shape.fault()` already
    writes the message for each; this only decides that none of them may be
    turned into a route.
    """
    notice = planning_shape.fault(identifier, comment_bodies, doc)
    try:
        shape = planning_shape.shape_on(comment_bodies, doc)
    except (planning_shape.ConflictingShapes, planning_shape.UnknownShape):
        shape = None
    if shape is None:
        raise Unroutable(notice or "", planning_shape.fault_tag(notice))
    return route_for(shape, doc)


@dataclass(frozen=True)
class ReturnedChild:
    """Is this card a child of an epic that came back to Planning and was read
    afresh as an epic? `parent` is the epic's identifier when it is, else ""."""

    returned: bool
    parent: str
    reason: str


#: Every way a thread's shape can fail to read as one shape. Not one family:
#: the two card faults are not `ShapeError`s, which is a vocabulary fault.
_UNREADABLE_SHAPE = (planning_shape.ShapeError, planning_shape.ConflictingShapes,
                     planning_shape.UnknownShape)


def _not_returned(reason: str) -> ReturnedChild:
    return ReturnedChild(returned=False, parent="", reason=reason)


def returned_child(comment_bodies, parent: dict | None, *,
                   has_children: bool = False,
                   doc: dict | None = None) -> ReturnedChild:
    """Is this card a RETURNED CHILD of an epic (DRE-5242)?

    Four facts, all of them, or it is not:

      * its live shape is `epic` (DRE-4370 reads it from the newest return
        receipt on), and that `epic` stamp is NEWER than the receipt — the
        fresh read the return caused. `plan.yml` classifies before it routes,
        so that is every returned card by the time this runs. An `epic` stamp
        from before the receipt can only be a hand stamp, since a planner one
        there is void: a person's decision made before the card came back,
        and splitting on it would overrule them;
      * `planning_shape.return_receipt` finds a receipt;
      * it has a parent, and `mid_epic.is_epic` says the parent is an epic;
      * it has no children of its own. A card whose pieces were already filed
        under it is the epic it became, and canceling it would strand them.

    Such a card is split into SIBLINGS under its parent and canceled
    (standards/card-quality.md: "A card has no children", and "How to split").
    Everything else keeps the epic route as it was: a returned card with no
    parent becomes an epic whose children are the pieces.

    `parent` is `{"identifier", "title", "has_children", "shape"}` or None.
    """
    import mid_epic

    try:
        shape = planning_shape.shape_on(comment_bodies, doc)
    except _UNREADABLE_SHAPE as e:
        return _not_returned(f"its shape cannot be read: {e}")
    if shape != mid_epic.EPIC_SHAPE:
        return _not_returned(f"it is shaped {shape or 'nothing'}, not {mid_epic.EPIC_SHAPE}")

    bodies = list(comment_bodies or ())
    receipt = planning_shape.return_receipt(bodies)
    if receipt is None:
        return _not_returned("it was never sent back to Planning")
    newest = max(i for i, body in enumerate(bodies) if body is receipt)
    after = bodies[newest + 1:]
    try:
        read_afresh = mid_epic.EPIC_SHAPE in planning_shape.shapes_on(after, doc)
    except _UNREADABLE_SHAPE:
        read_afresh = False
    if not read_afresh:
        return _not_returned(
            "its epic stamp predates the return receipt, so the return is not "
            "what made it an epic"
        )

    if has_children:
        return _not_returned("it already has children of its own")
    if not parent or not (parent.get("identifier") or "").strip():
        return _not_returned("it has no parent — it becomes an epic of its own")
    if not mid_epic.is_epic(parent.get("title"), bool(parent.get("has_children")),
                            parent.get("shape")):
        return _not_returned(f"its parent {parent['identifier']} is not an epic")
    return ReturnedChild(
        returned=True,
        parent=parent["identifier"].strip(),
        reason=(
            f"it came back to Planning, was read afresh as an epic, and is a "
            f"child of the epic {parent['identifier']} — so its pieces are "
            "siblings under that epic and it is canceled"
        ),
    )


def _family(node: dict, up: dict | None, parent_id: str | None) -> dict:
    """The card's own children and its parent's identifier, title and
    children, out of the card's node and its parent's. `children(first: 1)`
    answers "has any" — the count is not needed."""
    issue = {"children": node.get("children"), "parent": None}
    if parent_id:
        issue["parent"] = {"identifier": (up or {}).get("identifier") or parent_id,
                           "title": (up or {}).get("title"),
                           "children": (up or {}).get("children")}
    return issue


def _door_family(lops, identifier: str) -> dict | None:
    """The card's family off the read door (DRE-8904), or None and the
    caller reads Linear. The card's node names its parent's identifier only,
    so the parent's title and children are a second door read; either read
    the door cannot answer is None for both."""
    served = lops.card_via_door(identifier, comments=1)
    if served is None:
        return None
    node, _read = served
    parent_id = (node.get("parent") or {}).get("identifier")
    up = None
    if parent_id:
        served = lops.card_via_door(parent_id, comments=1)
        if served is None:
            return None
        up, _read = served
    return _family(node, up, parent_id)


def _linear_family(lops, identifier: str) -> dict:
    """The card's family off the door's Linear copy, `door_reads.linear_cards`
    (DRE-9311): the card, and then its parent, as `_door_family` reads them.
    A card Linear does not return has no family; a parent it does not return
    is named by its identifier alone."""
    import door_reads

    found = door_reads.linear_cards([identifier], comments=1, lops=lops)
    if not found:
        return {}
    node = found[0]
    parent_id = (node.get("parent") or {}).get("identifier")
    up = None
    if parent_id:
        found = door_reads.linear_cards([parent_id], comments=1, lops=lops)
        up = found[0] if found else None
    return _family(node, up, parent_id)


def _read_returned_child(lops, identifier: str, comment_bodies,
                         doc: dict | None = None) -> ReturnedChild:
    """`returned_child` for a live card. The family is read only for a card
    that could be one — shaped epic, carrying a receipt — so the epic route
    pays nothing new for a card that never came back. Off the read door
    first (`_door_family`), else the door's Linear copy (`_linear_family`)."""
    import routing_verdict

    try:
        shape = planning_shape.shape_on(comment_bodies, doc)
    except _UNREADABLE_SHAPE:
        shape = None
    if shape is None or planning_shape.return_receipt(comment_bodies) is None:
        return returned_child(comment_bodies, None, doc=doc)
    issue = _door_family(lops, identifier)
    if issue is None:
        issue = _linear_family(lops, identifier)
    has_children = bool((issue.get("children") or {}).get("nodes"))
    node = issue.get("parent")
    parent = None
    if node and node.get("identifier"):
        parent = {
            "identifier": node["identifier"],
            "title": node.get("title") or "",
            "has_children": bool((node.get("children") or {}).get("nodes")),
            "shape": routing_verdict.shape_of(lops.comment_bodies(node["identifier"])),
        }
    return returned_child(comment_bodies, parent, has_children=has_children, doc=doc)


@dataclass(frozen=True)
class EpicWait:
    """Does this epic wait in Queued on its formal blockers (DRE-6651)?
    `waits_on` names each open blocker with its state when it does, else "".
    `named` is the sorted ids, `, `-joined, of the blockers it holds because
    the planner named them as the reason it could not plan (DRE-10019), else
    ""."""

    wait: bool
    waits_on: str
    reason: str
    named: str = ""


def _no_wait(reason: str) -> EpicWait:
    return EpicWait(wait=False, waits_on="", reason=reason)


class EpicUnread(Exception):
    """The epic's own relations, children or lane history could not be read
    (`read_epic_for_wait`). Carries the reason the wait states."""


def _reconcile():
    """The sweep, imported for its strict blocker rule (DRE-7962). Late:
    reconcile imports modules that import this one. It reads `REPO` at import
    and raises without it, deliberately (DRE-3042); the rule's reads never use
    it and a plan run's steps do not set it, so it is defaulted for the import
    — the board snapshot does the same."""
    os.environ.setdefault(
        "REPO", os.environ.get("GITHUB_REPOSITORY") or "dreadnought-foundry/bureau-pipeline")
    import reconcile

    return reconcile


def strict_blockers(card: dict, *, planner_named: frozenset[str] = frozenset()
                    ) -> tuple[dict[str, str | None], dict[str, str]]:
    """The sweep's strict reading of `card`'s open formal blockers (DRE-7962):
    `(held, released)`.

    It is `reconcile.epic_blockers_unmet(..., release_at_build_done=False)`'s
    reading, asked of the helpers that rule is built from, never restated:
    `card_relation_blockers` releases an In Progress blocker EPIC that is built
    out, and `_proof_blocker` releases a PROOF card whose epic is Done or built
    out (DRE-7831). Every other open blocker is `held` — to None when it waits
    for Done, else to why it holds, a read that failed included: the sweep
    holds a blocker it cannot read. `released` names why each was cleared, in
    the return pass's own words.

    `planner_named` is the blockers the planner named as the reason it could
    not plan (`reconcile.planner_named_blockers`, DRE-10019). One of them that
    either rule would release is `held` instead, to
    `reconcile.PLANNER_NAMED_WHY`: it waits for Done, as the sweep holds it.
    The default names none, and the reading is today's.
    """
    reconcile = _reconcile()
    unbuilt, built_out = reconcile.card_relation_blockers(card)
    held: dict[str, str | None] = {}
    released: dict[str, str] = {}
    for blocker, open_children in built_out.items():
        if blocker in planner_named:
            held[blocker] = reconcile.PLANNER_NAMED_WHY
        else:
            released[blocker] = f"is built out (open: {open_children})"
    for blocker, why in unbuilt.items():
        if why is not None:
            held[blocker] = f"not built out: {why}"
            continue
        parent, why = reconcile._proof_blocker(blocker)
        if parent is not None and blocker in planner_named:
            held[blocker] = reconcile.PLANNER_NAMED_WHY
        elif parent is not None:
            released[blocker] = f"is a proof of built-out epic {parent}"
        else:
            held[blocker] = why
    return held, released


#: When a waiting epic is planned, in the receipt's words: the sweep's strict
#: rule, which the return pass brings it back on.
RELEASE_RULE = ("once every one is Done, an In Progress epic that is built out, "
                "or the proof of an epic that is Done or built out")


def planned_before(card: dict, history) -> str:
    """Why an epic was planned before, or "" when it was not: it has no
    children and no row of its lane history (`linear_ops.lane_history`'s
    list) moves it to `In Progress`, its green light. `epic_wait`'s guard, and
    the route card's (DRE-10020)."""
    import prose_blockers

    planned = []
    if card.get("has_children"):
        planned.append("it has children")
    if any(((row.get("toState") or {}).get("name")) == "In Progress"
           for row in history or ()):
        planned.append("its lane history moves it to In Progress (an earlier green light)")
    if not planned:
        return ""
    states = prose_blockers.blocker_states(card)
    open_ids = sorted(prose_blockers.relation_blockers(card))
    return (
        f"{' and '.join(planned)}, so it was planned before and is re-planned "
        f"rather than held on {', '.join(f'{i} ({states[i]})' for i in open_ids)}"
    )


def epic_wait(card: dict, history, *,
              planner_named: Callable[[], frozenset[str]] | None = None) -> EpicWait:
    """Does an epic still to be PLANNED wait on an open formal blocker?

    `card` carries the epic's `inverseRelations` and `has_children`; `history`
    is `linear_ops.lane_history`'s list, newest first. It waits only when all
    three say it has not been planned yet:

      * no entry of its history moves it to `In Progress` — that move is its
        green light;
      * it has no children;
      * at least one open `blocks` relation still holds under the sweep's
        strict rule (`strict_blockers`) — the one
        `reconcile.epic_blockers_unmet(..., release_at_build_done=False)`
        returns a waiting epic to Planning on (DRE-7962). A blocker that is
        Done, a built-out In Progress epic, or the proof of an epic that is
        Done or built out does not hold it. A blocker whose built-out check or
        title-and-parent read fails does: it is named in `waits_on` and the
        reason says the read failed.

    An epic with children or an earlier green light is one DRE-6407 released
    at its blocker's build-done and `mid_epic.py discovery --kind amendment`
    sent back to be re-planned. Holding it in Queued would park running work
    with nothing to bring it back, so it is planned and the reason says why
    (`planned_before`) — and none of its blockers is read.

    `planner_named` reads the blockers the planner named as the reason it
    could not plan (DRE-10019). It is called at most once, only once every
    guard above has passed and the strict rule has released a blocker, and
    the set it returns goes to `strict_blockers`: a released blocker in it
    holds until Done, and `named` lists the ones that do. None, the default,
    reads nothing and holds as today.
    """
    import prose_blockers

    if prose_blockers.relations_unknown(card):
        return _no_wait(
            "its relations were not read to the end, so its blockers are unknown "
            "and nothing is held on half a page"
        )
    states = prose_blockers.blocker_states(card)
    open_ids = sorted(prose_blockers.relation_blockers(card))
    if not open_ids:
        return _no_wait("it has no open formal blocker")
    planned = planned_before(card, history)
    if planned:
        return _no_wait(planned)
    held, released = strict_blockers(card)
    named: frozenset[str] = frozenset()
    if released and planner_named is not None:
        named = frozenset(planner_named())
        if named & set(released):
            held, released = strict_blockers(card, planner_named=named)
    if not held:
        cleared = "; ".join(f"{b} {why}" for b, why in sorted(released.items()))
        return _no_wait(
            f"every open blocker is cleared under the sweep's rule — {cleared} — "
            "so it is planned rather than held"
        )
    waits_on = ", ".join(f"{i} ({states[i]})" for i in sorted(held))
    whys = "".join(f"; {b} holds — {why}" for b, why in sorted(held.items()) if why)
    return EpicWait(
        wait=True,
        waits_on=waits_on,
        reason=f"it waits on {waits_on} and is planned {RELEASE_RULE}{whys}",
        named=", ".join(sorted(b for b in held if b in named)),
    )


def _door_wait(lops, identifier: str) -> dict | None:
    """The epic wait's one single-issue read off the read door (DRE-8904):
    its formal relations with their states, and whether it has children
    (`critic_score.read_card`'s reading) — or None and the caller reads
    Linear. The relations' bound is `card_via_door`'s,
    `bureau_read.RELATIONS_MAX_AGE`: they come from the console's 15-minute
    poll, so a tighter one would rarely be answered. A blocker lane up to
    twenty minutes old only decides whether the epic is planned now or waits
    in Queued — a stale open lane costs one return pass, and a stale closed
    one is caught by the critics, the CEO and every promotion's live re-read
    of its blockers (item 32). A node whose relations go on past the page the
    door served is None: the door says it holds more than it sent."""
    served = lops.card_via_door(identifier, comments=1, relations=True)
    if served is None:
        return None
    node, _read = served
    relations = node.get("inverseRelations") or {}
    if (relations.get("pageInfo") or {}).get("hasNextPage"):
        return None
    return {"identifier": node.get("identifier"), "children": node.get("children"),
            "inverseRelations": relations}


def read_epic_for_wait(lops, identifier: str) -> tuple[dict, list]:
    """`(card, history)`: what the epic wait reads of a live epic — its
    `identifier`, `inverseRelations` and `has_children`, and its lane history,
    newest first. The epic's own read is off the read door first
    (`_door_wait`), else the door's Linear copy, `door_reads.linear_cards`
    with its relations (DRE-9311), which reads a full relation page to the
    end; this is that copy's one epic-wait call site in the module, and the
    route card's `planner_waits_on.py` reads through it (DRE-10020).

    Raises `EpicUnread` with the reason when either read fails."""
    import door_reads

    try:
        issue = _door_wait(lops, identifier)
        if issue is None:
            found = door_reads.linear_cards([identifier], comments=1, relations=True,
                                            lops=lops)
            issue = found[0] if found else {}
    except Exception as exc:  # noqa: BLE001 — the caller says what unread means
        raise EpicUnread(f"its relations and children could not be read ({exc})") from exc
    card = {
        "identifier": issue.get("identifier") or identifier,
        "inverseRelations": issue.get("inverseRelations"),
        "has_children": bool((issue.get("children") or {}).get("nodes")),
    }
    try:
        history = lops.lane_history(identifier)
    except Exception as exc:  # noqa: BLE001 — the caller says what unread means
        raise EpicUnread(f"its lane history could not be read ({exc})") from exc
    return card, history


def _planner_named_reader(identifier: str) -> Callable[[], frozenset[str]]:
    """`epic_wait`'s `planner_named` for a live epic: the blockers the planner
    named in its newest `⏸️ epic-waits:` receipt
    (`reconcile.planner_named_blockers`, DRE-10019). A thread that cannot be
    read names none, so the wait falls back to the strict rule and the planner
    names the blocker again: `decide` fails open on the epic's own reads."""
    def read() -> frozenset[str]:
        try:
            return _reconcile().planner_named_blockers(identifier)
        except Exception as exc:  # noqa: BLE001 — an unread thread names nothing
            print(f"planning route: {identifier}'s thread could not be read, so no "
                  f"blocker is held as the planner's ({exc})", file=sys.stderr)
            return frozenset()
    return read


def _read_epic_wait(lops, identifier: str) -> EpicWait:
    """`epic_wait` for a live epic. Fails open on the epic's own reads: a
    relation, children or history read that fails holds nothing, so an
    unreadable board never parks an epic the planner could plan. A blocker's
    reads are the sweep's (`strict_blockers`, through `linear_ops`), and those
    fail closed for that one blocker, as the sweep's do (DRE-7962). The
    epic's own reads are `read_epic_for_wait`'s, and its thread is read for
    the blockers the planner named (DRE-10019) only when the strict rule
    releases one."""
    try:
        card, history = read_epic_for_wait(lops, identifier)
    except EpicUnread as exc:  # an unread board holds nothing
        return _no_wait(str(exc))
    return epic_wait(card, history, planner_named=_planner_named_reader(identifier))


# --------------------------------------------------------------------------- #
# leaving Planning                                                             #
# --------------------------------------------------------------------------- #


def fleet_verdict() -> str:
    """The one routing verdict the sweep promotes, derived rather than named.

    `config/routing-verdicts.json` declares exactly one promotable verdict, and
    `route_problems()` refuses a vocabulary that declares any other number — so
    this reads the file instead of restating FLEET in a second place.
    """
    promotable = [v for v in routing_verdict.verdicts() if routing_verdict.is_promotable(v)]
    if len(promotable) != 1:
        raise routing_verdict.RoutingError(
            "the routing vocabulary declares "
            f"{promotable or 'no'} promotable verdict(s) — a one-off leaves "
            "Planning carrying the one the sweep promotes, and there must be "
            "exactly one of those"
        )
    return promotable[0]


def _one_off_check(card: dict, comment_bodies, shape: str,
                   doc: dict | None = None) -> tuple:
    """`(verdict to stamp, why)` for a card leaving on the one-off route.

    The CARD decides, and there is no default (DRE-3038). This routes exactly
    as `routing_verdict.route()` routes a child of an epic — an explicit role
    label, then the anchored title convention, then a declared
    `**Operator step:**` line in the body (DRE-9224), then the acceptance
    criteria, then NEEDS WORK when the card states none — and the shape is passed through
    so the stamp, not the `agent:planner` label, is what answers "is this an
    epic". Reading that label as epic-ness is what sent every one-off down the
    epic branch with no verdict, leaving this function to stamp one fixed
    sentence: about one dead build per misrouted one-off, observed on DRE-3018
    and DRE-3020.

    The one branch the shape still answers is the JUDGEMENT call — criteria
    that exist and name neither an interactive flow nor a live-state
    observation. There the card has stated an exit condition and nothing in it
    asks for a person, and a one-off is one card and one pull request, so an
    unattended agent can satisfy it. The reason names the criteria that were
    read, so the verdict comment says what decided rather than reciting a
    sentence. No model is asked: this run is the cheap route, and asking one
    would put the planner cost back into the shape that exists to avoid it.
    """
    carried = routing_verdict.verdicts_on(comment_bodies)
    if carried:
        return None, (
            f"the card already carries {' and '.join(carried)} — a card leaving "
            "Planning carries exactly one verdict"
        )
    return mechanical_verdict(
        card.get("title") or "",
        card.get("description") or "",
        card.get("labels") or (),
        bool(card.get("has_children")),
        doc,
        shape=shape,
    )


def mechanical_verdict(title: str, description: str, labels=(),
                       has_children: bool = False, doc: dict | None = None,
                       *, shape: str | None = None) -> tuple:
    """`(verdict, reason)` for ONE card the planning segment is finishing with.

    The whole mechanical answer in one place: `routing_verdict.route()`'s strict
    precedence — role label, anchored title convention, a declared
    `**Operator step:**` line in the body (DRE-9224), acceptance criteria —
    and, where that reaches a JUDGEMENT call, the promotable verdict with the
    criteria that were weighed named in the reason.

    Extracted from `_one_off_check` by DRE-4593, which needed the same answer
    for an epic's CHILDREN and must not invent a second classifier to get it.
    Two callers of one function cannot disagree about a card, which is the
    point: a one-off and a planner's child are both one card and one pull
    request — the plan prompt says so in as many words — so the judgement
    branch's argument is the same for both, and reading it twice is how the two
    readings drift.

    Never a bare FLEET default: the judgement branch says which criteria it
    read, so the verdict comment states what decided rather than reciting a
    sentence, and a card that states no exit condition comes back NEEDS WORK
    instead of being dispatched at an agent.

    `route()` returns no verdict in TWO cases and `Decision.source` is what
    tells them apart (DRE-4593 review): a JUDGEMENT call, which is the one the
    fallback below answers, and an EPIC, which is never given a buildability
    verdict at all. Folding the second into the first stamped FLEET on a card
    the epic branch had claimed — and the epic branch is reachable from a
    caller that passes no `shape`, because `mid_epic.is_epic` then falls back to
    an UNANCHORED `[epic]` in the title and to `has_children`. That put an
    explicit role label — precedence 1, the level `route()` guarantees decides
    before anything else is read — behind a substring, and sent the fleet at an
    operator's card. So the epic branch returns NO verdict and its own reason,
    and every caller decides what to do with a card it may not route.
    """
    decision = routing_verdict.route(
        title, description, labels, has_children, doc, shape=shape,
    )
    if decision.source == "epic":
        return None, decision.reason
    if decision.verdict is not None:
        return decision.verdict, decision.reason
    return fleet_verdict(), _judgement_reason(description, doc)


def person_verdict(card: dict, doc: dict | None = None) -> str:
    """The verdict a one-off's mechanical read routes to a PERSON, or "".

    DRE-5805. The routing rule is strict precedence — an explicit role label
    decides first and no model is asked — and on the one-off route that read
    ran only in the exit, which only the pre-approval critic's pass reaches.
    DRE-5349 wore `agent:ops` and `no-code`: the critic was asked whether an
    agent could build it, honestly answered no, and that no was a SEND_BACK.
    The card was revised for nothing and parked in Triage.

    So `decide` runs the SAME `mechanical_verdict` call the exit makes, and a
    card it routes to a person is moved on that answer and never read by the
    critic. "A person" is derived from the vocabulary, never listed: the
    verdict's accountable actor is one of `HUMAN_ACTORS`, which is how
    `proof_and_demo.py` derives the verdicts a proof may carry. A card the read
    sends to the fleet, back to Planning, or to judgement answers "" — and the
    critic reads it exactly as before.

    A one-off the planner's revision rewrote as an operator step carries a
    `**Operator step:**` line in its body (DRE-9224), because a revision can
    only rewrite the description. `route()` reads that line, so the re-read
    after the revision answers OPERATOR here and the card leaves without a
    critic read. DRE-9222 was stamped FLEET without it and a build ran only to
    ask whether it could be re-routed.
    """
    verdict, _ = mechanical_verdict(
        card.get("title") or "",
        card.get("description") or "",
        card.get("labels") or (),
        bool(card.get("has_children")),
        doc,
        shape=ONE_OFF_SHAPE,
    )
    if verdict is None:
        return ""
    try:
        actor = routing_verdict.actor(verdict, doc)
    except routing_verdict.UnknownVerdict:
        return ""
    return verdict if actor in HUMAN_ACTORS else ""


def _judgement_reason(description: str, doc: dict | None = None) -> str:
    """Why a one-off whose criteria name neither signal is built by the fleet.

    Names the criteria it read — the branch that decided, on this card, in this
    card's own words. `criteria_verdict()` already reports the judgement call in
    the abstract; what a reader of the verdict comment needs is which criterion
    was weighed.
    """
    criteria = routing_verdict.acceptance_criteria(description)
    return (
        f"the card states {len(criteria)} acceptance "
        f"{'criterion' if len(criteria) == 1 else 'criteria'} and none of them "
        "names an interactive flow or a live-state observation, so an "
        "unattended agent can satisfy the exit condition as written — read on: "
        + "; ".join(f"“{c}”" for c in criteria)
    )


def _comes_back_to_planning(verdict: str, doc: dict | None = None) -> bool:
    """Does this verdict send the card back into the planning segment?

    DERIVED from the lane contract, not a list of verdict names: NEEDS WORK
    routes to Planning today, and a vocabulary that added another route home
    would be covered without anybody remembering to widen a condition. Every
    other verdict names a lane in the work segment, where somebody — the fleet,
    or an operator — picks the card up.
    """
    try:
        lane = lane_contract.lane(routing_verdict.destination(verdict, doc))
    except (lane_contract.UnknownLane, routing_verdict.UnknownVerdict):
        return False
    return lane.get("segment") == "planning"


def _escalation_lane(doc: dict | None = None) -> str:
    """Where a card that cannot be routed parks — the lane a plan waits in.

    Imported late on purpose: `planning_escalation` reads THIS module to derive
    that lane (exactly one route stops for a human), so importing it at the top
    would close a cycle. Late is still one source: the derivation stays there.
    """
    import planning_escalation

    return planning_escalation.destination(doc)


def _escalation_reason(reason: str) -> str:
    """The plain-English reason the CEO reads on a one-off nothing can route.

    Hand-planning is an escalation and nothing else (DRE-2848), and a one-off
    the mechanical check sends back to Planning is that case: it is one card
    and one pull request, and it still cannot be handed to anyone as written.
    The check's own reason carries the missing thing, so it is repeated rather
    than summarised — `planning_escalation.refusal()` reads the text before it
    reaches the card, so a reason that is not fit to show never shows.
    """
    return (
        "This card is one card and one pull request, so there is no plan to "
        "write for it — but it cannot go to the build queue as written: "
        f"{reason} Until that is settled nobody can tell whether the work has "
        "been done, so it is with you rather than in the queue."
    )


def _one_off_note(route: Route, verdict: str | None, reason: str) -> str:
    """What the card says about itself afterwards. Plain English: the person
    who filed it reads this, and they are owed an outcome, not a diff."""
    lines = [
        f"{ROUTE_MARK} {ROUTE_TAG}: **{route.shape}** — {planning_shape.means(route.shape)}",
        "",
        "This card needs no plan document and no green light. It is one card "
        "and one pull request, so there is nothing for anyone to approve "
        "before it is built.",
        "",
        f"**Where it goes:** {route.destination}. "
        f"**Who takes it from there:** {route.actor}.",
    ]
    if verdict:
        lines += ["", f"**Checked on the way out:** routed **{verdict}** — {reason}"]
        if not routing_verdict.is_promotable(verdict):
            # The check said no. Say it plainly here too: the card is leaving
            # Planning either way, and the person reading it should not have to
            # infer from silence that nothing will pick it up.
            lines.append(
                "So this one does not go to the build queue after all — "
                f"{routing_verdict.record(verdict)['means']} "
                f"**Who handles it:** {routing_verdict.actor(verdict)}."
            )
    else:
        lines += ["", f"**Checked on the way out:** {reason}."]
    return "\n".join(lines)


def _roll_up_note(route: Route) -> str:
    return "\n".join([
        f"{ROUTE_MARK} {ROUTE_TAG}: **{route.shape}** — {planning_shape.means(route.shape)}",
        "",
        "This is too big to approve as one plan: it is split into child epics "
        "under this card, each planned and green-lit on its own.",
        "",
        f"**Where it goes:** {route.destination}. "
        f"**Who takes it from there:** {route.actor}.",
    ])


def unrouted_repo(card: dict) -> list | None:
    """None when the card names a repo the pipeline routes; otherwise the
    `repo:` slugs it carries that name none, empty when it carries no label
    (DRE-8145).

    Read through `validate_card`, never here: `_has_repo` is the card-quality
    gate's own test — a `repo:` label that is a key of `config/repo-map.json`,
    or the deprecated `**Repo:**` body line it still accepts — and
    `unknown_repo_slugs` names the labels that are not. Imported late because
    `validate_card` imports this module for the one-off shape's name.
    """
    import validate_card

    labels = list(card.get("labels") or ())
    if validate_card._has_repo(card.get("description") or "", labels):
        return None
    return validate_card.unknown_repo_slugs(labels)


def no_repo_note(identifier: str, unknown) -> str:
    """The refusal the card carries: what is missing, the fix, and that it was
    not routed. Plain English — the person who filed the card reads it."""
    import validate_card

    if unknown:
        named = ", ".join(f"`repo:{slug}`" for slug in unknown)
        label = "label names" if len(unknown) == 1 else "labels name"
        why = (f"Its {named} {label} no repo in `config/repo-map.json`, so "
               "no repo's run can build it.")
    else:
        why = "It carries no `repo:` label, so no repo's run can build it."
    slugs = ", ".join(f"`{slug}`" for slug in sorted(validate_card.VALID_SLUGS))
    return "\n".join([
        f"🚫 {NO_REPO_TAG}: {identifier} was not routed.",
        "",
        why,
        "",
        ("**The fix:** add the `repo:<slug>` label for the repo this card's "
         "files live in. The slugs are the keys of `config/repo-map.json`: "
         f"{slugs}."),
        "",
        (f"It is parked in {NO_REPO_LANE} with no routing verdict, under a "
         f"`{NO_ROUTE_REASON}` hold. The hold lifts once the label names one of "
         "those repos, and the card goes back to Planning, whose exit routes it "
         "afresh."),
    ])


def _no_route_at(unknown) -> str:
    """The hold stamp's qualifier: the first slug the card carries, or none.
    A slug the stamp cannot carry is stamped as none, as the watchdog does."""
    import hold

    at = f"repo:{unknown[0] if unknown else 'none'}"
    try:
        hold.stamp_line(NO_ROUTE_REASON, at, WRITER)
    except ValueError:
        return "repo:none"
    return at


def exit_plan(card: dict, comment_bodies, doc: dict | None = None) -> Exit:
    """How this card leaves Planning, for the two routes that leave here.

    The EPIC route is refused: its exit is the existing path in `plan.yml` —
    artifact, children, green light — and a second implementation of it here is
    exactly the quiet alteration this card must not make.
    """
    identifier = card.get("identifier") or ""
    route = decide(identifier, comment_bodies, doc)
    if route.owes_plan_artifact:
        raise ValueError(
            f"{identifier or 'this card'} is shaped {route.shape}, whose exit is "
            "the plan run itself — artifact, children, green light. There is "
            "nothing for this module to perform."
        )
    if route.shape == ONE_OFF_SHAPE:
        verdict, reason = _one_off_check(card, comment_bodies, route.shape, doc)
        if verdict is not None and _comes_back_to_planning(verdict, doc):
            return Exit(
                route=route,
                destination=_escalation_lane(doc),
                verdict=verdict,
                reason=reason,
                note="",
                escalation=_escalation_reason(reason),
            )
        note = _one_off_note(route, verdict, reason)
    else:
        verdict, reason = None, "a roll-up is split into child epics before anything is built"
        note = _roll_up_note(route)
    return Exit(
        route=route,
        destination=route.destination,
        verdict=verdict,
        reason=reason,
        note=note,
    )


# --------------------------------------------------------------------------- #
# CLI                                                                          #
# --------------------------------------------------------------------------- #


def _write_outputs(path: str | None, pairs) -> None:
    if not path:
        return
    try:
        with open(path, "a", encoding="utf-8") as fh:
            for key, value in pairs:
                fh.write(f"{key}={' '.join(str(value).split())}\n")
    except OSError as exc:
        print(f"planning route: could not write step outputs: {exc}")


def _say_once(lops, identifier: str, tag: str | None, body: str) -> None:
    """Post `body` at most once per card, keyed on its own tag. A run that is
    retried must not turn one fault into a thread."""
    if tag and lops.count_comments(identifier, tag):
        print(f"{identifier}: already told, under {tag}")
        return
    lops.cmd_comment(identifier, body)


def _cmd_decide(identifier: str, github_output: str | None) -> int:
    import linear_ops

    # The whole thread (DRE-5644): the shape stamp is written once, on the way
    # in, and a busy epic pushes it out of the fifty-comment window. Read off the
    # window, a stamped epic is refused as a card nobody classified.
    bodies = linear_ops.comment_bodies(identifier, whole_thread=True)
    try:
        route = decide(identifier, bodies)
    except Unroutable as refusal:
        # Refused, not defaulted, and not a red run: a card nobody has
        # classified is owed a message, not a failed workflow that summons the
        # medic. The notice names the missing stamp and how to write it.
        _say_once(linear_ops, identifier, refusal.tag, refusal.notice)
        _write_outputs(github_output, [
            ("refused", "true"), ("route", ""),
            ("returned_child", "false"), ("parent", ""),
            (PERSON_OUTPUT, ""),
            ("wait", "false"), ("waits_on", ""), ("named", ""),
        ])
        print(refusal.notice, file=sys.stderr)
        return 0

    import mid_epic

    child = _read_returned_child(linear_ops, identifier, bodies)
    person = _read_person_verdict(linear_ops, identifier) \
        if route.shape == ONE_OFF_SHAPE else ""
    # DRE-6651: only an epic reads its blockers — every other route never waits.
    if route.shape == mid_epic.EPIC_SHAPE:
        waiting = _read_epic_wait(linear_ops, identifier)
        said = f"waits in {lane_contract.QUEUE_LANE}" if waiting.wait else "is planned"
        print(f"planning route: {identifier} {said} — {waiting.reason}")
    else:
        waiting = _no_wait(f"it is shaped {route.shape}, and only an epic waits")
    _write_outputs(github_output, [
        ("refused", "false"),
        ("route", route.shape),
        ("destination", route.destination),
        ("actor", route.actor),
        ("plan_artifact", "true" if route.owes_plan_artifact else "false"),
        ("green_light", "true" if route.owes_green_light else "false"),
        # DRE-5242: the epic route's planner prompt reads these two.
        ("returned_child", "true" if child.returned else "false"),
        ("parent", child.parent),
        # DRE-5805: the one-off critic is skipped, and the exit run, on this.
        (PERSON_OUTPUT, person),
        # DRE-6651: plan.yml's wait step parks the epic in the queue on this.
        ("wait", "true" if waiting.wait else "false"),
        ("waits_on", waiting.waits_on),
        # DRE-10019: the blockers held because the planner named them.
        ("named", waiting.named),
    ])
    print(json.dumps({
        "shape": route.shape,
        "destination": route.destination,
        "actor": route.actor,
        "promotable": route.promotable,
        "marks": list(route.marks),
        "plan_artifact": route.owes_plan_artifact,
        "green_light": route.owes_green_light,
        "returned_child": child.returned,
        "parent": child.parent,
        "returned_child_reason": child.reason,
        PERSON_OUTPUT: person,
        "wait": waiting.wait,
        "waits_on": waiting.waits_on,
        "named": waiting.named,
        "wait_reason": waiting.reason,
    }, indent=2))
    return 0


def _cmd_wait(identifier: str, github_output: str | None) -> int:
    """`decide`'s epic wait, read again at the planner's escalation (DRE-8001).

    `decide` reads an epic's blockers once, before the planner starts, and the
    planner can add one itself: on 2026-10-25 DRE-7283's planner added DRE-7290
    as a formal blocker and its escalation reached Green Light 49 seconds
    later. `plan.yml`'s escalation step calls this only on the epic route — a
    one-off never waits — and parks the epic in Queued on `wait=true` instead
    of asking. Same reading, same guard and same fail-open as `decide`: it is
    `_read_epic_wait`, and it writes the same three outputs, `named` among
    them (DRE-10019).
    """
    import linear_ops

    waiting = _read_epic_wait(linear_ops, identifier)
    said = f"waits in {lane_contract.QUEUE_LANE}" if waiting.wait else "is asked"
    print(f"planning route: at the escalation, {identifier} {said} — {waiting.reason}")
    _write_outputs(github_output, [
        ("wait", "true" if waiting.wait else "false"),
        ("waits_on", waiting.waits_on),
        ("named", waiting.named),
    ])
    return 0


def _read_person_verdict(lops, identifier: str) -> str:
    """`person_verdict` for a live one-off, read WHOLE the way `_cmd_exit`
    reads it — the list API truncates a description without saying so.

    Fails open to "": a read that did not happen routes nobody, and the critic
    reads the card exactly as it did before DRE-5805.
    """
    import critic_score

    try:
        return person_verdict(critic_score.read_card(lops, identifier))
    except Exception as exc:  # noqa: BLE001 — a failed read is the critic's card, not a red run
        print(f"planning route: the routing read of {identifier} failed, so the "
              f"critic reads it ({exc})", file=sys.stderr)
        return ""


def _now() -> datetime:
    return datetime.now(UTC)


def _retirement(lops, identifier: str, nodes) -> tuple:
    """`(verdict comments to retire, the note that retires them)` for a card
    leaving Planning, or `((), None)` (DRE-4884).

    Sending a card back to Planning says its routing is in question, so a
    verdict written before the card re-entered is retired on the record and
    the exit stamps the one it reads now. The lane history is bought only for
    a card that carries a live verdict — most cards leaving Planning carry
    none — and `routing_verdict.retiring` says what an unreadable one means.
    """
    if not routing_verdict.verdicts_on(node.get("body") for node in nodes):
        return (), None
    moves = routing_verdict.lane_moves(identifier)
    retired = routing_verdict.retiring(nodes, moves)
    if not retired:
        return (), None
    note = routing_verdict.retirement_comment(
        retired, routing_verdict.planning_entered_at(moves), now=_now())
    return retired, note


def _refuse_no_repo(lops, identifier: str, card: dict, unknown, bodies) -> int:
    """Refuse a card with no repo at the exit (DRE-8145): the reason, the
    hold, then the lane — and no verdict, no mark, no route note.

    The note is said once, keyed on its tag. The hold is applied unless the
    card already wears it on a live `no-route` stamp, so a retry of a run that
    died before the move posts nothing twice. The label is on before the move:
    the plan run a move into Triage fires is refused by the plan-gate for it.
    """
    import hold

    _say_once(lops, identifier, NO_REPO_TAG, no_repo_note(identifier, unknown))
    if hold.reason_of(card.get("labels"), bodies) != NO_ROUTE_REASON:
        hold.apply(identifier, NO_ROUTE_REASON, _no_route_at(unknown), WRITER)
    lops.cmd_state(identifier, NO_REPO_LANE)
    named = ", ".join(f"repo:{slug}" for slug in unknown) or "no repo: label"
    print(f"{identifier} does not leave Planning on a route — it carries {named}, "
          f"so it is held {NO_ROUTE_REASON} and parked in {NO_REPO_LANE}")
    return 0


def _cmd_exit(identifier: str) -> int:
    import critic_score
    import linear_ops

    # Read the card WHOLE: the routing check reads the acceptance criteria, and
    # the list API truncates a description without saying so.
    card = critic_score.read_card(linear_ops, identifier)
    # The whole thread, with times (DRE-4884). It used to be the window, so a
    # one-off that came back would not see an old verdict past it and refuse
    # the new one; the old verdict is now retired instead, and one past the
    # window that the exit did not see would stay live beside the new one.
    nodes = linear_ops.comment_timeline(identifier, whole_thread=True)
    bodies = [node.get("body") or "" for node in nodes]
    # DRE-8145: a card no repo's run can build is refused before anything is
    # retired, stamped, marked, escalated or moved on its route.
    unknown = unrouted_repo(card)
    if unknown is not None:
        return _refuse_no_repo(linear_ops, identifier, card, unknown, bodies)
    retired, retirement = _retirement(linear_ops, identifier, nodes)
    if retirement is not None:
        # The exit decides on the card as it will read once the note is
        # posted: the old verdict no longer counts, so it no longer stops the
        # new one being stamped.
        bodies = bodies + [retirement]
    plan = exit_plan(card, bodies)

    if retirement is not None:
        # Labels FIRST, then the note: a run that died between them would
        # leave the note standing and the old verdict's `hand-built` on a
        # card the sweep then promotes — the stall this exists to end. In
        # this order a retry still finds the old verdict live and finishes.
        names = tuple(dict.fromkeys(name for name, _ in routing_verdict.retired_pairs(retired)))
        for label in routing_verdict.lifted_marks(names, plan.verdict):
            linear_ops.remove_label(identifier, label)
        linear_ops.cmd_comment(identifier, retirement)
        print(f"{identifier}: retired {' and '.join(names)} — the card re-entered Planning")

    if plan.escalation is not None:
        # The card does not leave Planning, so it is stamped with nothing and
        # marked with nothing: it takes the one exit that is not a plan, and a
        # person gets it back with the reason (DRE-2848). Posted once and the
        # move re-asserted, by the module that owns that route.
        import planning_escalation

        outcome = planning_escalation.escalate(
            linear_ops, identifier, plan.escalation)
        if outcome.parked:
            print(
                f"{identifier} does not leave Planning on the {plan.route.shape} "
                f"route — {plan.reason} It is escalated to {plan.destination}."
            )
        else:
            # DRE-3654: the card had already been moved on by the time this
            # run reached it — the escalation read the lane live and stood
            # down rather than drag it back.
            print(
                f"{identifier} was not escalated on the {plan.route.shape} "
                f"route — {plan.reason} By the time this run reached it the "
                f"card had moved on: {outcome.stood_down}. It was left there."
            )
        return 0

    if plan.verdict:
        refusal = routing_verdict.stamp_refusal(plan.verdict, bodies)
        if refusal is None:
            replaced = routing_verdict.retired_pairs(retired)
            linear_ops.cmd_comment(
                identifier,
                routing_verdict.verdict_comment(plan.verdict, plan.reason, replaces=replaced),
            )
        else:
            print(f"not stamping {plan.verdict}: {refusal}")
    for label in plan.route.marks:
        linear_ops.add_label(identifier, label)
    _say_once(linear_ops, identifier, ROUTE_TAG, plan.note)
    linear_ops.cmd_state(identifier, plan.destination)
    print(
        f"{identifier} leaves Planning on the {plan.route.shape} route → "
        f"{plan.destination} (handled there by {plan.route.actor})"
    )
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("check")

    decide_cmd = sub.add_parser("decide")
    decide_cmd.add_argument("identifier")
    decide_cmd.add_argument("--github-output", default=None)

    exit_cmd = sub.add_parser("exit")
    exit_cmd.add_argument("identifier")

    # DRE-8001: the epic wait, re-read at the planner's escalation.
    wait_cmd = sub.add_parser("wait")
    wait_cmd.add_argument("identifier")
    wait_cmd.add_argument("--github-output", default=None)

    args = parser.parse_args(argv)
    command = args.command or "check"

    if command == "check":
        problems = route_problems()
        for problem in problems:
            print(f"  [FAIL] {problem}")
        print(
            f"{len(routes())} route(s) checked against the shape vocabulary and "
            f"the lane contract, {len(problems)} problem(s)"
        )
        return 1 if problems else 0

    if command == "decide":
        return _cmd_decide(args.identifier, args.github_output)

    if command == "exit":
        return _cmd_exit(args.identifier)

    if command == "wait":
        return _cmd_wait(args.identifier, args.github_output)

    parser.print_usage(sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
