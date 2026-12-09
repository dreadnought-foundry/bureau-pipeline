#!/usr/bin/env python3
"""Mid-epic discovery — a finding made while building joins an approved epic
without a new green light (DRE-2739).

The intake design describes work arriving from OUTSIDE: idea → Intake →
Planning → green light → build. The highest-value findings this system produces
are made MID-BUILD, by whoever is already in the code, about an epic that is
already approved and already running. Under the design as written that finding
has nowhere to go. Send it to Intake and it queues behind a planning cycle,
losing the context that made it findable; add it silently and the approved plan
no longer describes the work. **People choose the second one**, because they are
mid-flow and the first is a wall.

## Two kinds of discovery

The distinguishing question is not size, effort or urgency. It is: **does the
approved plan still describe what we are doing?**

  * **Addition** — the plan holds; there is more of it than we knew (a second
    call site needs the same fix). Route: into the epic, with a verdict. **No new
    green light.**
  * **Amendment** — the plan no longer describes the work; a recommendation
    changed (the fix must be split and its order reversed). Route: back to
    Planning; the epic is re-green-lit.

Guessing wrong is cheap: the artifact update catches an amendment mislabelled as
an addition, because the plan will not absorb it. So the classification is one
line from whoever found it, required at creation — never a form.

## The mechanical hazard this exists to close

`reconcile.promote_ready` auto-promotes Queued children of an active epic once
their blockers clear. A card added mid-epic therefore dispatches an agent on the
next sweep — within fifteen minutes — whether or not anyone has read it. Right
for a card the plan anticipated; wrong for one nobody has seen. So an addition
carries a **verdict** before it joins the epic: Layer 1 is not waived. What is
waived is the GREEN LIGHT — the human decision — because that was already made
for this epic, and re-asking on every second call site is how the queue becomes
the bottleneck again.

## How "added mid-epic" is DERIVED, not marked

A card is a mid-epic addition when it was created AFTER the epic's most recent
green light — both facts read live from Linear (the child's `createdAt`, the
epic's own state history). Nothing has to remember to stamp anything, which
matters because the hazard IS the card nobody stamped: the hand-add straight
into Linear that this module cannot see coming. A green light we cannot read is
reported as unknown and abstains — refusing every child on an unreadable history
would freeze the fleet, and console-honesty rule 1 says derive from truth rather
than infer from an adjacent signal.

Re-approval after an amendment is observed the same way: the epic is seen in an
active lane again. Not assumed from the return to Planning, and not inferred
from elapsed time.

## Growth has to be legible

The epic shows what it was green-lit at and what it is now: approved at nine
cards, running at fourteen. Nobody polices the number; it just has to be
visible, because silent accretion turns an approved scope into an unapproved one
with no single decision being wrong. That is the epic-growth KPI, and it lives
in a managed region of the epic's own description (`ARTIFACT_BEGIN`/`_END`) so
the CEO reads it where the plan is, not in a log.

Far past the approval he is ASKED (DRE-6414) — still not policed: nothing is
paused. The region names every card that joined, the discovery route's
additions and, as `unrecorded:`, every other one; it carries one line per
growth question the sweep put to him under `Growth question:`, the marker that
keeps it from asking twice; and `approved_size` reads the size he last
approved off those lines. The question itself is `scripts/epic_growth.py`.

## A card has no children

`validate_card.infer_agent_label` decides what a card IS from whether it has
children (`if "[epic]" in t or has_children: return "agent:planner"`), and
`reconcile.promote_ready` skips every card `is_epic()` answers yes for — which
is that same pair of facts when nothing has stamped a shape — because epics are
promoted by humans and never by the sweep. **Giving a card sub-issues silently
converts it into an epic and stops it ever being promoted.** So a mid-epic
discovery becomes a new SIBLING card under the same epic, with its own number —
not a `2716a`/`2716b` suffix, not a child. `subissue_refusal()` is the guard;
`linear_ops.cmd_subissue` calls it before it creates anything.

`is_epic()` answers that question from the SHAPE STAMP (DRE-2843) first and the
title/children second. It does not read `agent:planner` and is not given the
labels, so it cannot: that label says the planner OWNS the card, every card
dispatched to `plan.yml` from Planning carries it, and reading it as epic-ness
answered "epic, no verdict" for every one-off — which is how one fixed FLEET
sentence came to be stamped on cards whose criteria said otherwise (DRE-3038).

## Born with its routing verdict (DRE-3342)

The 🔎 verdict above answers "has anyone read this card"; the 🧭 routing verdict
answers "who builds it". Two different facts, and the second one used to be a
SECOND command: file the discovery, then `routing_verdict.py stamp`, then set the
state. The window between the first two belongs to the lane guard — it judges the
CREATE as a transition, finds no `🧭 routing-verdict` comment (this module stamps
`🔎 mid-epic-verdict`, a tag the guard does not read) and returns the card to Intake
with `guard:returned` before the stamp can land. Every hand-built card of the
week of 2026-09-08 carries that tag for this reason, which makes the guard's own
count of jammed work lie.

So `--verdict` makes the two writes ONE motion, through
`routing_verdict.stamp_card` — the one write path, never a second one — and the
verdict's own `marks()` come with it, so the caller cannot half-stamp the card.
Only a verdict whose destination is the lane a sibling is picked up in may be
carried (`fileable_verdicts()`): PARKED files a card nobody comes for and NEEDS
WORK one the plan does not describe yet.

## An addition without `--verdict` goes to Planning for its verdict (DRE-10054)

Without the flag the card is still filed — created, judged 🔎, recorded on the
epic — and then MOVED from Queued to Planning, the lane whose exit stamps the
routing verdict it lacks (`SIGN_OFF_STATE`). Left in Queued it could never
leave: the sweep refuses a card with no 🧭 routing verdict on every pass, and
the 🔎 comment signs it off as far as the mid-epic gate goes (DRE-5900), so the
sweep's own Planning move (`reconcile._send_to_planning`) never fires either.
DRE-9918 stood that way for 21 hours. Refusing to file instead was rejected:
Planning's critic catches real defects a forced `--verdict FLEET` would
dispatch, and a build agent refused mid-run may exit without filing at all.

The move is the sweep's own — `cmd_advance(card, SIGN_OFF_STATE, SIGN_OFF_FROM)`,
guarded on every name the queue carries — and it is its own lane write, made no
sooner than `PLANNING_MOVE_DELAY_S` after the create: DRE-8390, moved five
seconds after it was created, never reached the relay, and no plan run started
for an hour. The wait is `_clock`/`_sleep`, which tests inject. A move that
fails raises `PlanningMoveFailed`, naming the card, which exists and stands in
Queued with no routing verdict until a person moves it; the CLI still prints
its identifier and exits non-zero.

CLI:
  discovery <EPIC> --kind addition --because "<one line>" \\
                   --title "<title>" --body <file> [--label <name>] \\
                   [--verdict FLEET|WORKBENCH|OPERATOR] [--why "<one line>"]
                   An addition without --verdict goes to Planning for its
                   routing verdict, 30 seconds after it is created.
  discovery <EPIC> --kind amendment --because "<one line>"
  audit <EPIC>     refresh the epic's growth artifact and report what it found
"""

from __future__ import annotations

import os
import re
import sys
import time
from datetime import UTC, datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lane_scope  # noqa: E402 — the ONE place the retired lane name survives
from lane_contract import QUEUE_LANE  # noqa: E402 — the lane a sibling waits in (DRE-6746)
from lane_contract import QUEUE_LANES  # noqa: E402 — every name the queue carries (DRE-6743)

# The two kinds, and the question that tells them apart.
ADDITION = "addition"
AMENDMENT = "amendment"
KINDS = (ADDITION, AMENDMENT)
THE_QUESTION = "does the approved plan still describe what we are doing?"

# Machine-readable comment tags, the dead_run.DEAD_TAG shape reconcile already
# counts occurrences of (reuse the pattern, don't invent one).
VERDICT_TAG = "mid-epic-verdict"        # on the SIBLING: the judgement it carries
AMENDMENT_TAG = "mid-epic-amendment"    # on the EPIC: the plan no longer holds
REAPPROVAL_TAG = "mid-epic-re-green-lit"  # on the EPIC: the re-approval, observed
NO_VERDICT_TAG = "mid-epic-no-verdict"  # on the SIBLING: promotion refused
UNRECORDED_TAG = "mid-epic-unrecorded"  # on the EPIC: it grew, its plan did not
GROWTH_CAPPED_TAG = "mid-epic-growth-capped"  # on the SIBLING: the epic is full
GROWTH_CONTENDED_TAG = "mid-epic-growth-contended"  # on the EPIC: a record not written

# How many times the growth write re-reads a moved description before it gives
# up (DRE-6162). Each attempt that finds the description changed rebuilds from
# that fresh read; three in a row means somebody is writing the epic as fast as
# we read it, and the honest outcome is a loud refusal, not a fourth guess.
GROWTH_WRITE_ATTEMPTS = 3

# Where an amendment sends the epic. Planning, not Intake: the epic exists, it
# is the RECOMMENDATION that changed.
AMENDMENT_STATE = "Planning"

# Where the sweep sends a mid-epic card that carries neither sign-off
# (DRE-5900): the lane whose exit stamps the routing verdict it lacks. The same
# lane as an amendment's, for a different reason — here the CARD is unread,
# the plan is not in question.
SIGN_OFF_STATE = "Planning"

# The lanes that move is guarded on — every name the queue carries, the same
# string as `reconcile.QUEUE_FROM` — so a card a person already moved is left
# where they put it (DRE-10054).
SIGN_OFF_FROM = ",".join(QUEUE_LANES)

# How long after its create an addition with no routing verdict waits before
# its Planning move (DRE-10054). A move five seconds after a create (DRE-8390)
# was recorded by Linear and never reached the relay; one 45 seconds after
# (DRE-8392) dispatched normally. The clock and the wait are module names so a
# test injects them instead of sleeping.
PLANNING_MOVE_DELAY_S = 30
_clock = time.monotonic
_sleep = time.sleep

# The planning shape (DRE-2843) that means "this card is an epic". Named here
# rather than derived: the vocabulary carries no "which of these is the epic"
# marker to read, and `planning_shape` would have to be imported and its config
# parsed to answer a question this module asks on every subissue create. So the
# word is written once and BOUND by `tests/test_mid_epic.py`, which checks it
# against the vocabulary and against the one route that stops for a human — a
# shape renamed in the file fails there rather than drifting into a stamp that
# means nothing.
EPIC_SHAPE = "epic"

# The planning shape (DRE-4699) of a plan too big for one epic: it is split into
# child epics under the card, so a roll-up is an epic whose children are epics.
# `is_epic` reads it as one — `linear_ops.py subissue` then accepts it as the
# parent of its first `[EPIC]` child, and the sweep never promotes it. Bound to
# the vocabulary by `tests/test_mid_epic.py`, the same way as `EPIC_SHAPE`.
ROLL_UP_SHAPE = "roll-up"

# The lanes that mean a human has green-lit this epic — the same set
# reconcile.EPIC_ACTIVE_STATES treats as activated, pinned to it by
# tests/test_mid_epic_discovery.py. The move to In Progress is the only approval
# (DRE-2727); Todo once counted too (DRE-1893) and no longer does (DRE-5347): an
# epic dragged there from Green Light is unapproved, and the sweep carries it
# back out, so an entry into Todo is neither a green light nor a re-approval.
EPIC_ACTIVE_LANES = ("In Progress",)

# The human-decision lane an ADDITION deliberately does not pass through. Both
# names, because the live board may still answer with the retired one — a rename
# must not quietly re-route an addition through a gate it was designed to skip.
#
# DERIVED, not restated. `lane_scope.LANE_ALIASES` is the ONE place the retired
# name survives (DRE-2722), and `linear_ops` inverts that same dict for its
# write direction rather than repeating the literal. Spelling the old name here
# would make this the second source of a fact that has exactly one, and the
# rename would then have to find both. Delete nothing here when the board is
# renamed: emptying LANE_ALIASES collapses this to the new name on its own.
GREEN_LIGHT_LANES = ("Green Light",) + tuple(
    old for old, new in lane_scope.LANE_ALIASES.items() if new == "Green Light"
)

# The managed region in the epic's description. Fenced by HTML comments so it is
# invisible in rendered Linear and unambiguous to parse.
ARTIFACT_BEGIN = "<!-- BEGIN epic-growth (managed by scripts/mid_epic.py) -->"
ARTIFACT_END = "<!-- END epic-growth -->"

ADDITIONS_HEADING = "Added since green light:"
AMENDMENTS_HEADING = "Amendments:"
AWAITING_REAPPROVAL = "awaiting re-approval"

# A card that joined the epic any way but the discovery route (DRE-6414): by
# hand in Linear, or by a run that skipped `discovery`. Written into the record
# under ADDITIONS_HEADING with its because field opening this word, which is
# how `parse_artifact` — and the growth question's Finding line — tell it
# apart from an addition the discovery route filed.
UNRECORDED = "unrecorded"

# The growth question's marker (DRE-6414): one line per question the sweep put
# to the CEO about this epic growing past the size he approved, in the
# amendments' grammar. At most one is `open`, and while it stands nothing is
# asked again. `re-approved` and `withdrawn` set the size the next question is
# measured from (`approved_size`); `split` filed an amendment, whose
# re-approval is the epic's next green light.
QUESTION_HEADING = "Growth question:"
QUESTION_OPEN = "open"
QUESTION_RE_APPROVED = "re-approved"
QUESTION_WITHDRAWN = "withdrawn"
QUESTION_SPLIT = "split"
QUESTION_SETTLED = (QUESTION_RE_APPROVED, QUESTION_WITHDRAWN, QUESTION_SPLIT)
UNKNOWN_GREEN_LIGHT = "unknown — Linear has no readable green light for this epic"

# ANY markdown bullet, not only the `-` this module writes (DRE-3643). Linear
# stores descriptions in its own dialect and hands every `- ` back as `* `, so a
# parser that took only `-` read every recorded addition as no addition at all:
# the sweep re-flagged it as silent growth and the next write erased it.
_BULLET = r"[-*+]"
_NONE_LINE = re.compile(r"^" + _BULLET + r"\s+\(none\)$")
_ADDITION_LINE = re.compile(r"^" + _BULLET + r"\s+(DRE-\d+)\s+—\s+(.*)$")
# GREEDY on the justification, anchored on the settled field: the artifact is
# parsed back on every sweep, and a justification that happens to contain the
# field separator must not shear the record it was written into.
_AMENDMENT_LINE = re.compile(
    r"^" + _BULLET + r"\s+(\S+)\s+—\s+(.*)\s+—\s+("
    + re.escape(AWAITING_REAPPROVAL)
    + r"|re-green-lit\s+.*)$"
)
_QUESTION_LINE = re.compile(
    r"^" + _BULLET + r"\s+(DRE-\d+)\s+—\s+asked\s+(\S+)\s+at\s+(\d+)\s+cards\s+—\s+("
    + re.escape(QUESTION_OPEN) + "|(?:"
    + "|".join(re.escape(s) for s in QUESTION_SETTLED) + r")\s+(\S+))$"
)
_REGION = re.compile(
    re.escape(ARTIFACT_BEGIN) + r".*?" + re.escape(ARTIFACT_END), re.DOTALL
)


class DiscoveryRefused(Exception):
    """The motion was refused before it touched Linear.

    Every refusal in this module is pre-creation on purpose: a sibling created
    and then questioned is already in Queued, already promotable, and already
    the silent-accretion problem it was supposed to avoid.
    """


class PlanningMoveFailed(Exception):
    """An addition with no routing verdict was FILED, and its move to Planning
    failed (DRE-10054).

    Not a refusal: the card exists, carries its 🔎 verdict and its growth
    record, and stands in Queued with no routing verdict, where the sweep can
    neither promote nor move it. `identifier` names it, so a caller never
    reads the failure as "not filed" and files it twice.
    """

    def __init__(self, identifier: str, reason: str):
        self.identifier = identifier
        self.reason = reason
        super().__init__(
            f"{identifier} was filed, but its move to {SIGN_OFF_STATE} failed "
            f"({reason}). It is in {QUEUE_LANE} with no routing verdict, and "
            "the sweep can neither promote it nor move it: a person must move "
            f"it to {SIGN_OFF_STATE}, where it gets one."
        )


# --- the classification: one line, required at creation ----------------------


def classification_problem(kind, because) -> str | None:
    """Why this discovery cannot be filed, or None when it can.

    The one line is REQUIRED, not optional, and it is required at creation — the
    moment the person still has in their head why the plan does or does not
    still describe the work. Asking later gets a reconstruction.
    """
    kind = (kind or "").strip().lower()
    if kind not in KINDS:
        return (
            f"a discovery must be classified {ADDITION!r} or {AMENDMENT!r} "
            f"(got {kind or 'nothing'!r}). The distinguishing question is not "
            f"size, effort or urgency — it is: {THE_QUESTION} If it still does, "
            f"this is an {ADDITION}; if a recommendation changed, it is an "
            f"{AMENDMENT}."
        )
    if not (because or "").strip():
        return (
            f"a one-line justification for {ADDITION}-vs-{AMENDMENT} is required "
            "at creation. Whoever found it decides, in one line — guessing wrong "
            "is cheap, because the artifact update catches an amendment "
            "mislabelled as an addition when the plan will not absorb it."
        )
    return None


def verdict_comment(kind: str, because: str, epic: str) -> str:
    """The verdict an addition carries when it joins the epic.

    Layer 1 is not waived — this IS the layer-1 judgement, recorded on the card
    before anything can promote it. What is waived is the green light.
    """
    return (
        f"🔎 {VERDICT_TAG}: filed as an **{kind}** to {epic} by whoever found it, "
        "mid-build.\n\n"
        f"**Why it is an {kind}:** {because}\n\n"
        f"**What this verdict is:** the layer-1 judgement this card carries into "
        f"an already-approved epic. It is NOT a new green light — that human "
        f"decision was already made for {epic}, and re-asking on every second "
        "call site is how the queue becomes the bottleneck again. Without this "
        "verdict the sweep refuses to promote the card."
    )


def growth_capped_comment(epic: str, condition: str) -> str:
    """The record the EPIC could not take, written on the SIBLING instead.

    An epic at Linear's comment cap refuses every further comment, so the
    growth notices this motion owes it have nowhere to land. They land here,
    on the card that was just created — the one place a reader following this
    discovery will actually look — rather than being lost to a stack trace.
    """
    return (
        f"🚨 {GROWTH_CAPPED_TAG}: epic at comment cap — growth record not "
        f"written to {epic}.\n\n"
        f"**What Linear said:** {condition}\n\n"
        f"**What this means:** this card's verdict is recorded above and it "
        f"promotes normally — the epic's growth ARTIFACT (its description) was "
        f"still updated, because the cap is on comments only. What could not be "
        f"written is the notice {epic} owes about growing: read it here.\n\n"
        f"**What to do about {epic}:** docs/epic-comment-cap.md — the receipts "
        f"move to a continuation card; the epic itself is not the problem."
    )


def growth_contended_comment(epic: str, *, add=None, amend=None) -> str:
    """The record a contended growth write gave up on, named so a person can
    write it by hand (DRE-6162).

    The line to add is the line `render_artifact` would have written, so the
    next refresh reads it back as the record it is.
    """
    if add:
        what = f"{add['id']}'s addition"
        line = f"- {add['id']} — {add['because']}"
        heading = ADDITIONS_HEADING
    else:
        what = "this amendment"
        line = f"- {amend['at']} — {amend['because']} — {AWAITING_REAPPROVAL}"
        heading = AMENDMENTS_HEADING
    return (
        f"🚨 {GROWTH_CONTENDED_TAG}: {what} was NOT recorded on {epic}'s growth "
        "record.\n\n"
        f"**What happened:** the description changed under the write "
        f"{GROWTH_WRITE_ATTEMPTS} times in a row — another writer was "
        "refreshing it at the same moment. Writing a record built from a read "
        "that is already stale would erase what that writer saved, so nothing "
        "was written.\n\n"
        f"**What to do:** add this line under `{heading}` in the growth record "
        f"by hand:\n\n    {line}"
    )


def fileable_verdicts() -> tuple:
    """The routing verdicts a discovery may be born with.

    DERIVED from the vocabulary, never restated: they are exactly the verdicts
    the sweep carries out of the queue (`routing_verdict.sweep_promotes`),
    which is where a filed sibling waits — `QUEUE_LANE`, the lane the create
    seam writes (DRE-6746). Until DRE-5321 that was "the verdicts whose
    destination is the start lane"; once WORKBENCH and OPERATOR landed in
    Hand-work instead, a destination test would have shrunk this to FLEET
    alone, so the rule changed and the answer did not. PARKED stays in Queued
    and NEEDS WORK goes back to Planning — either one files a sibling nobody
    comes for, which is the silent accretion this route replaces wearing a
    verdict. A route added to `config/routing-verdicts.json` becomes fileable
    here on its own, or does not, according to whether the sweep carries it.
    """
    import routing_verdict

    return tuple(
        name for name in routing_verdict.verdicts()
        if routing_verdict.sweep_promotes(name)
    )


def verdict_problem(kind: str, verdict) -> str | None:
    """Why this discovery cannot be born carrying `verdict`, or None.

    Pre-creation like every refusal here, and refused rather than ignored: a
    flag that silently did nothing would read, to whoever typed it, as a card
    that was routed.
    """
    if verdict is None:
        return None
    if kind == AMENDMENT:
        return (
            f"an {AMENDMENT} creates no card, so there is nothing to stamp a "
            f"routing verdict on — refusing --verdict {verdict!r}. An "
            f"{AMENDMENT} sends the epic back to {AMENDMENT_STATE}; the cards "
            "the amended plan asks for are filed after it is re-green-lit, and "
            "each of those may carry a verdict."
        )
    import routing_verdict

    fileable = fileable_verdicts()
    if verdict.strip().upper() not in fileable:
        lands = ", ".join(f"{name} → {routing_verdict.destination(name)}" for name in fileable)
        return (
            f"a discovery may be born carrying {', '.join(fileable)} — refusing "
            f"{verdict.strip() or 'nothing'!r}. Those are the verdicts the sweep "
            f"carries out of {QUEUE_LANE}, each to the lane it is picked up in "
            f"({lands}); every other route files a card nobody comes for."
        )
    return None


def carries_verdict(comment_bodies) -> bool:
    """Does this card carry a mid-epic sign-off? Reads the marker, never "some
    human said something" — a chatty card is not an approved one.

    Two markers sign it off (DRE-5900): the `mid-epic-verdict` this route
    stamps, and any `🧭 routing-verdict`. Both mean a reader looked at the card
    before an agent could be dispatched at it — Planning writes a routing
    verdict only after the classifier and the pre-approval critic have read the
    card, and a hand stamp is a person's deliberate act. Where that verdict
    SENDS the card is the next gate's question (`routing_verdict.
    promotion_refusal`), so a PARKED card still stays put. Until DRE-5900 only
    the first counted, and DRE-5806 went round Planning three times collecting
    routing verdicts that could never clear this refusal.
    """
    bodies = list(comment_bodies or [])
    if any(VERDICT_TAG in (b or "") for b in bodies):
        return True
    # Imported late: routing_verdict reads this module for `is_epic`.
    import routing_verdict

    return bool(routing_verdict.verdicts_on(bodies))


# --- the derivation: what counts as added mid-epic ---------------------------


def added_after_green_light(created_at, green_lit_at) -> bool | None:
    """Was this child created after the epic's most recent green light?

    None means UNKNOWN — either timestamp missing. Unknown is never silently
    converted to True or False; the callers decide what to do about not knowing,
    and both of them abstain.
    """
    if not created_at or not green_lit_at:
        return None
    return _ts(created_at) > _ts(green_lit_at)


def promotion_refusal(identifier, created_at, green_lit_at, comment_bodies,
                      epic: str | None = None) -> str | None:
    """Why `identifier` must not promote yet, or None to let it through.

    The whole rule: a card added to an already-green-lit epic carries a verdict
    before it joins. A card the plan anticipated is untouched, and an epic whose
    green light cannot be read abstains rather than refusing — refusing on an
    unreadable read would freeze every child of every epic.

    The refusal is not a dead end (DRE-5900): the sweep sends the card to
    Planning, which is where a card missing its verdict gets one, and the text
    says so. It used to name `mid_epic.py discovery`, which files a NEW sibling
    and cannot sign off a card that already exists — so DRE-5806 had to be
    re-filed by hand to get through.
    """
    if added_after_green_light(created_at, green_lit_at) is not True:
        return None
    if carries_verdict(comment_bodies):
        return None
    of_epic = f"epic {epic}" if epic else "its epic"
    return (
        f"🚨 {NO_VERDICT_TAG}: {identifier} was added to {of_epic} AFTER it "
        "was green-lit, and carries neither a mid-epic verdict nor a routing "
        "verdict — so the sweep is not promoting it, and has sent it to "
        f"`{SIGN_OFF_STATE}` for a routing verdict.\n\n"
        "**Why:** a card added mid-epic dispatches an agent on the next sweep, "
        "within fifteen minutes, whether or not anyone has read it. That is "
        "right for a card the plan anticipated and wrong for one nobody has "
        f"seen. {SIGN_OFF_STATE} reads the card and stamps the routing verdict "
        f"that says who builds it; back in {QUEUE_LANE} with that verdict, it "
        "promotes as any other child does.\n\n"
        "It does NOT need a new green light: that decision was already made "
        f"for {of_epic}. If the plan no longer describes the work, the epic "
        f"needs an {AMENDMENT} instead."
    )


# --- a card has no children --------------------------------------------------


def is_epic(parent_title, has_children: bool, shape: str | None = None) -> bool:
    """Is this card already an epic?

    Reads the SHAPE STAMP first (DRE-2843) and the title/children second. The
    stamp is what says what a card IS, and both `epic` and `roll-up` say epic —
    a roll-up is an epic whose children are epics (DRE-4699). A caller that has
    read the stamp passes it, and
    a card nothing has classified falls back to the two facts that reclassify a
    card on their own — `validate_card.infer_agent_label` returns
    `agent:planner` for `[EPIC]` in the title or ANY children at all.

    It does NOT read `agent:planner`, and it is not given the labels so that it
    cannot (DRE-3038). That label says the planner OWNS the card, which is a
    different question — and every card the relay dispatches to `plan.yml` from
    Planning carries it, so reading it as epic-ness answered "epic, no verdict"
    for every ONE-OFF. `routing_verdict.route()` then never ran its own
    precedence, and `planning_route._one_off_check()` stamped a fixed FLEET
    sentence on cards whose acceptance criteria said otherwise (observed on
    DRE-3018 and DRE-3020, both with zero criteria, both stamped FLEET).
    """
    if shape:
        return shape.strip().lower() in (EPIC_SHAPE, ROLL_UP_SHAPE)
    return "[epic]" in (parent_title or "").lower() or bool(has_children)


def subissue_refusal(parent_title, has_children: bool,
                     shape: str | None = None) -> str | None:
    """Why a sub-issue must not be created under this parent, or None.

    The refusal fires when the parent is NOT already an epic — because that is
    exactly when adding a child CHANGES what the parent is.
    """
    if is_epic(parent_title, has_children, shape):
        return None
    return (
        f"a card has no children — refusing to create a sub-issue of "
        f"{parent_title!r}.\n\n"
        "Giving a card sub-issues silently converts it INTO an epic: "
        "validate_card.infer_agent_label reads children as epic-ness and "
        "classifies the parent agent:planner, and reconcile.promote_ready skips "
        "every card this same helper reads as an epic — children included — "
        "because epics are promoted by humans and never by the sweep. The "
        "parent would stop being promoted, permanently, with nothing anywhere "
        "saying so.\n\n"
        "A mid-epic discovery becomes a new SIBLING card under the same epic, "
        "with its own number — not a sub-issue, and not a 'DRE-1234a' suffix. "
        "Use: python3 scripts/mid_epic.py discovery <EPIC> --kind "
        'addition --because "<one line>" --title "…" --body <file>'
    )


# --- the artifact: growth, on the epic, where the plan is --------------------


def growth_line(epic: str, green_lit, current) -> str:
    """The KPI in one line. An unreadable green light renders UNKNOWN, never 0 —
    "green-lit at 0 cards" invents an approval that never happened, which is the
    one thing this number must not fabricate (console-honesty rule 2)."""
    at = f"{green_lit} cards" if green_lit is not None else UNKNOWN_GREEN_LIGHT
    return f"epic-growth: {epic} green-lit at {at}, now running {current} cards"


def question_line(question: dict) -> str:
    """One growth question as the record writes it."""
    status = question["status"]
    if status != QUESTION_OPEN:
        status = f"{status} {question['settled']}"
    return f"- {question['id']} — asked {question['asked']} at {question['at']} cards — {status}"


def parse_question_line(line: str) -> dict | None:
    """One growth question line read back, or None when it is not one."""
    m = _QUESTION_LINE.match((line or "").strip())
    if not m:
        return None
    status = m.group(4).split()[0]
    return {"id": m.group(1), "asked": m.group(2), "at": int(m.group(3)),
            "status": status, "settled": m.group(5)}


def render_artifact(green_lit, current, additions, amendments, questions=()) -> str:
    """The managed region, rendered from what was observed."""
    at = f"{green_lit} cards" if green_lit is not None else UNKNOWN_GREEN_LIGHT
    lines = [
        ARTIFACT_BEGIN,
        "",
        "## Epic growth",
        "",
        f"**Green-lit at:** {at} · **Now running:** {current} cards",
        "",
        ADDITIONS_HEADING,
    ]
    lines += (
        [f"- {a['id']} — {a['because']}" for a in additions]
        if additions
        else ["- (none)"]
    )
    lines += ["", AMENDMENTS_HEADING]
    if amendments:
        for am in amendments:
            settled = (
                f"re-green-lit {am['re_green_lit']}"
                if am["re_green_lit"]
                else AWAITING_REAPPROVAL
            )
            lines.append(f"- {am['at']} — {am['because']} — {settled}")
    else:
        lines.append("- (none)")
    lines += ["", QUESTION_HEADING]
    lines += [question_line(q) for q in questions] if questions else ["- (none)"]
    lines += ["", ARTIFACT_END]
    return "\n".join(lines)


def parse_artifact(description: str) -> dict:
    """Read the managed region back. Empty/absent region parses to empty lists
    and unknown counts, so a first motion and a re-read take the same path."""
    out = {"green_lit": None, "current": None, "additions": [], "amendments": [],
           "questions": []}
    match = _REGION.search(description or "")
    if not match:
        return out
    section = None
    for raw in match.group(0).splitlines():
        line = raw.strip()
        if line.startswith("**Green-lit at:**"):
            out["green_lit"] = _leading_int(line.split("**Green-lit at:**", 1)[1]
                                            .split("·")[0])
            out["current"] = _leading_int(line.split("**Now running:**", 1)[1]) \
                if "**Now running:**" in line else None
            continue
        if line == ADDITIONS_HEADING:
            section = "additions"
            continue
        if line == AMENDMENTS_HEADING:
            section = "amendments"
            continue
        if line == QUESTION_HEADING:
            section = "questions"
            continue
        # `**Green-lit at:**` also starts with `*`, and is consumed above; any
        # other bold line is not a bullet because no whitespace follows the `*`.
        if not re.match(_BULLET + r"\s", line) or _NONE_LINE.match(line):
            continue
        if section == "additions":
            m = _ADDITION_LINE.match(line)
            if m:
                out["additions"].append({"id": m.group(1), "because": m.group(2)})
        elif section == "amendments":
            m = _AMENDMENT_LINE.match(line)
            if m:
                settled = m.group(3).strip()
                out["amendments"].append({
                    "at": m.group(1),
                    "because": m.group(2),
                    "re_green_lit": (
                        None if settled == AWAITING_REAPPROVAL
                        else settled.replace("re-green-lit", "").strip()
                    ),
                })
        elif section == "questions":
            question = parse_question_line(line)
            if question:
                out["questions"].append(question)
    return out


def still_open(children) -> int | None:
    """How many of the epic's children are still to build: not in
    `CLOSED_STATES` (DRE-6501). None when any child's lane cannot be read —
    an unknown lane is not a finished card, and not an open one either."""
    lanes = [((c.get("state") or {}).get("name")) for c in children or []]
    if any(not lane for lane in lanes):
        return None
    return sum(1 for lane in lanes if lane not in CLOSED_STATES)


def approved_size(record: dict, green_lit, green_lit_at) -> int | None:
    """The size the CEO last approved this epic at (DRE-6414): the count on
    the newest `re-approved` or `withdrawn` growth question asked since the
    epic's green light, else the green-lit count. None when the green light
    cannot be read — nothing is measured against an approval nobody can read.

    A withdrawn question counts as well as a re-approved one, so a question
    nobody answered is not asked again every pass: the next is measured from
    the count it was asked at. A `split` is not an approval — its amendment's
    re-approval is the epic's next green light, which retires the line."""
    if green_lit is None or not green_lit_at:
        return None
    settled = [
        q for q in (record or {}).get("questions") or []
        if q.get("status") in (QUESTION_RE_APPROVED, QUESTION_WITHDRAWN)
        and _after(q.get("asked"), green_lit_at)
    ]
    if not settled:
        return green_lit
    newest = max(settled, key=lambda q: _ts_or_min(q.get("settled") or q.get("asked")))
    return newest["at"]


def merge_artifact(description: str, block: str) -> str:
    """Splice the managed region into the epic's description, replacing any
    previous one. The CEO-readable plan above it is never touched — that first
    prose paragraph is the plan summary (standards/card-quality.md)."""
    body = description or ""
    if _REGION.search(body):
        return _REGION.sub(lambda _: block, body, count=1)
    return (body.rstrip() + "\n\n" + block + "\n") if body.strip() else block + "\n"


def unrecorded_additions(children, green_lit_at, recorded_ids) -> list[str]:
    """Children added after the green light that the artifact does not account
    for — the epic grew and its plan did not move.

    An unreadable green light yields NOTHING: without the approval timestamp
    every child looks equally new, and accusing the whole roster of silent
    accretion is a confident wrong answer.
    """
    return [
        c["identifier"]
        for c in children
        if added_after_green_light(c.get("createdAt"), green_lit_at) is True
        and c["identifier"] not in set(recorded_ids)
    ]


# --- Linear-touching seams ---------------------------------------------------
#
# Every function below takes the `linear_ops` MODULE as its first argument — the
# convention break_glass and validate_card._bounce already use, so the pure core
# above needs no API key and the tests need no network.

# The comment count the 1,800 cap warning is computed from (DRE-3343) is read
# by `linear_ops.comment_count()`, by the epic's identifier (DRE-9310): the
# read door and its Linear copy match cards by identifier. The count itself is
# NOT a field of `read_epic`'s record: Linear's `CommentConnection` has no
# `totalCount` — proved against the live API, see `linear_ops`.
#
# The green light is read off the epic's NEWEST lane moves (DRE-5900): Linear's
# `last: n` is the n OLDEST entries (DRE-5034, tests/fixtures/dre-5034-history-
# 2026-09-29.json), and an epic past fifty entries — DRE-3624 — had its newest
# green light outside that read, so every card planned between its first and
# its latest green light read as added after it. `green_light_from` takes the
# max of what it is given, so only coverage matters, never order — and a door
# answer that holds fewer moves than the epic made still holds its newest.

#: How many of the epic's newest lane moves `read_epic` reads: the
#: `history(first: 50)` its one Linear read selected until DRE-9557.
EPIC_HISTORY = 50

#: A child in one of these lanes has nothing left to build. The growth
#: question counts the cards that are not (DRE-6501); `epic_cap` and
#: `groomer` hold the same three, and `epic_cap` imports this module, so it
#: cannot be imported from here.
CLOSED_STATES = ("Done", "Canceled", "Duplicate")


def read_epic(linear_ops, epic: str, *, card: dict | None = None) -> dict:
    """The epic's id, identifier, body and lane, its children (identifiers,
    creation times and lanes) and its newest `EPIC_HISTORY` lane moves, newest
    first, which the green light is read out of — `{}` when no card answers.

    Three reads through `door_reads` (DRE-9557), each falling back to Linear
    only through its `door_reads.linear_*` copy, named by its `read-fallback:`
    line, which reads through the `linear_ops` handed in: the epic's own
    fields (`door_reads.cards`), its children (`door_reads.children`, at repo
    scope, archived children left out as Linear's `children { … }` leaves
    them) and its lane moves (`door_reads.lane_history`, at repo scope). A
    `linear-hold` is raised (`bureau_read.ReadUnknown`), and Linear is not
    asked: `last_green_light` abstains on it as on any unreadable history.

    `card` is the epic's own card when the caller already holds one read
    live — the write guard's (`_live_card`, DRE-6162) — and is not read
    again; its children and lane moves still are."""
    # Imported here, not at the top: `linear_ops` imports this module, and
    # `door_reads` imports `linear_ops`.
    import bureau_read  # noqa: PLC0415
    import door_reads  # noqa: PLC0415

    max_age = bureau_read.CHILDREN_MAX_AGE
    if card is None:
        found = door_reads.cards([epic], max_age=max_age, comments=1, lops=linear_ops)
        if not found:
            return {}
        card = found[0]
    children = door_reads.children(epic, max_age=max_age, scope="repo",
                                   include_archived=False, lops=linear_ops)
    # Exactly one node: the door's answer is refused unless it holds one per
    # identifier asked, and the copy raises rather than return fewer.
    (moves,) = door_reads.lane_history([epic], max_age=max_age, first=EPIC_HISTORY,
                                       scope="repo", lops=linear_ops)
    return {
        **{key: card.get(key) for key in ("id", "identifier", "description", "state")},
        "children": {"nodes": [{key: child.get(key) for key in
                                ("identifier", "createdAt", "state")} for child in children]},
        "history": {"nodes": [{"createdAt": m.get("createdAt"), "toState": m.get("toState")}
                              for m in ((moves or {}).get("history") or {}).get("nodes") or []]},
    }


def green_light_from(history_nodes) -> str | None:
    """The epic's most recent entry into an active lane — its green light.

    Most recent on purpose: an epic returned to Planning by an amendment and
    re-approved was green-lit at the SECOND timestamp, and every card that
    existed by then is part of what was approved.
    """
    stamps = [
        n.get("createdAt")
        for n in (history_nodes or [])
        if ((n.get("toState") or {}).get("name")) in EPIC_ACTIVE_LANES
        and n.get("createdAt")
    ]
    return max(stamps, key=_ts) if stamps else None


def last_green_light(linear_ops, epic: str, *, issue: dict | None = None) -> str | None:
    """When `epic` was last green-lit, or None when Linear cannot say.

    `issue` is the epic's record when the caller already holds it (DRE-3643) —
    anything carrying `history { nodes { createdAt toState { name } } }` — and
    then nothing is read. None reads the epic, as it always has.

    Never raises: the promotion gate calls this per epic per sweep, and an
    unreadable history must abstain (see promotion_refusal), not kill the sweep.
    """
    try:
        record = issue if issue is not None else read_epic(linear_ops, epic)
        return green_light_from((record.get("history") or {}).get("nodes"))
    except Exception as exc:  # noqa: BLE001 — an unreadable green light is unknown
        print(f"mid-epic: could not read {epic}'s green light ({exc})", file=sys.stderr)
        return None


def discovery(linear_ops, epic: str, *, kind, because, title=None, body=None,
              labels=(), verdict=None, why=None) -> str | None:
    """File a mid-build finding against an already-approved epic.

    Returns the new sibling's identifier for an addition, None for an amendment
    (which creates no card — it sends the epic back for a decision).

    `verdict` is the ROUTING verdict the new sibling is born carrying (DRE-3342)
    — who builds it — with `why` the one line that stamp states, defaulting to
    the classification justification. Absent it nothing is stamped, and the
    filed card is moved to Planning for its routing verdict (DRE-10054); a move
    that fails raises `PlanningMoveFailed` naming the card it filed.

    Refuses BEFORE touching Linear when the classification is missing, or when
    the verdict is one this route cannot file: a sibling created and then
    questioned is already promotable.
    """
    problem = classification_problem(kind, because)
    if problem is not None:
        raise DiscoveryRefused(problem)
    kind = kind.strip().lower()
    # It is a ONE-LINE justification, and it is written into a line-oriented
    # record on the epic: a pasted paragraph must not break the record open.
    because = _one_line(because)
    problem = verdict_problem(kind, verdict)
    if problem is not None:
        raise DiscoveryRefused(problem)
    if kind == AMENDMENT:
        return _amend(linear_ops, epic, because)
    if not (title or "").strip() or not (body or "").strip():
        raise DiscoveryRefused(
            f"an {ADDITION} joins the epic as a new SIBLING card, so it needs a "
            "--title and a --body. (An amendment needs neither — it creates no "
            "card.)"
        )
    return _add(linear_ops, epic, because, title, body, labels,
                verdict and verdict.strip().upper(), _one_line(why) or because)


def _add(linear_ops, epic, because, title, body, labels, verdict, why) -> str:
    """The addition: a sibling under the same epic, its routing stamp, its
    verdict, and the growth recorded on the epic — one motion.

    ORDER IS LOAD-BEARING. The card is created, THEN it is stamped with its
    routing verdict, THEN the mid-epic verdict is posted, THEN the epic's
    artifact is updated. A crash between any two leaves the safe half: a card
    with neither verdict cannot promote (promotion_refusal), one carrying its
    routing stamp was read by whoever filed it and is signed off by that stamp
    (DRE-5900), and a card the artifact never recorded is surfaced on the next
    sweep.

    The routing stamp sits FIRST of the three because the lane guard judges the
    create itself and reads that comment (DRE-3342): every write after it can be
    re-derived, and that one cannot be made early enough.

    The mid-epic verdict moved ahead of the growth on 2026-09-08 (DRE-3343).
    Until then the growth went second, and that order was safe against a CRASH:
    what it was not safe against was a step that fails EVERY TIME. DRE-2668
    reached Linear's 2,000-comment cap, the growth write raised, and four
    discovery cards in a row were created without ever reaching the verdict they
    cannot promote without. Both orders leave a verdict-less card on a crash;
    only this one leaves a promotable card when the EPIC is the thing that is
    broken, and the growth it could not write is recorded on the sibling below.

    A card filed with no routing verdict is then moved to Planning (DRE-10054),
    LAST: every write before it is one the card needs wherever it stands, and
    the move waits out `PLANNING_MOVE_DELAY_S` from the create.
    """
    flags: list[str] = []
    for label in labels or []:
        flags += ["--label", label]
    issue = linear_ops.cmd_subissue(epic, title, body, *flags)
    created_at = _clock()
    identifier = issue["identifier"]

    if verdict:
        # THE one write path (routing_verdict.stamp_card) — the comment and the
        # verdict's own marks together, so the caller cannot half-stamp the card.
        # Imported late: routing_verdict reads this module for `is_epic`.
        import routing_verdict

        routing_verdict.stamp_card(identifier, verdict, why)

    linear_ops.cmd_comment(identifier, verdict_comment(ADDITION, because, epic))
    record = {"id": identifier, "because": because}
    report = refresh_epic_growth(linear_ops, epic, add=record)
    if report["capped"]:
        # The epic refused a notice. When the guarded write also gave up
        # (DRE-6162), the notice it refused is the one naming this card's
        # unwritten record, so that is the one this card carries.
        linear_ops.cmd_comment(
            identifier,
            growth_contended_comment(epic, add=record)
            if report["contended"]
            else growth_capped_comment(epic, report["capped"]),
        )
    if report["contended"]:
        where = "the card" if report["capped"] else "the epic"
        growth = f"growth record NOT written ({report['contended']}) — named on {where}"
    elif report["capped"]:
        growth = f"growth record refused ({report['capped']}) and recorded on the card"
    else:
        growth = "growth recorded"
    if not verdict:
        _send_to_sign_off(linear_ops, identifier, created_at)
        growth += f", sent to {SIGN_OFF_STATE} for its routing verdict"
    print(
        f"mid-epic: {identifier} joined {epic} as an {ADDITION} — verdict "
        f"recorded, {growth}, no new green light needed"
    )
    return identifier


def _send_to_sign_off(linear_ops, identifier: str, created_at: float) -> None:
    """Move a just-filed addition with no routing verdict to Planning
    (DRE-10054) — the sweep's own move (`reconcile._send_to_planning`),
    guarded on every queue name, as its own lane write no sooner than
    `PLANNING_MOVE_DELAY_S` after the create so the relay receives it."""
    remaining = PLANNING_MOVE_DELAY_S - (_clock() - created_at)
    if remaining > 0:
        _sleep(remaining)
    try:
        moved = linear_ops.cmd_advance(identifier, SIGN_OFF_STATE, SIGN_OFF_FROM)
    except Exception as exc:  # noqa: BLE001 — the card exists; say so, whatever failed
        raise PlanningMoveFailed(identifier, str(exc) or type(exc).__name__) from exc
    if not moved:
        raise PlanningMoveFailed(
            identifier, f"the move was refused — the card was not read in {SIGN_OFF_FROM}, "
            "or the lane write was refused")


def _amend(linear_ops, epic, because) -> None:
    """The amendment: the plan no longer describes the work, so the epic goes
    back to Planning and is re-green-lit. No card is created — there is nothing
    to add until the plan says what it is."""
    linear_ops.cmd_comment(
        epic,
        f"🔁 {AMENDMENT_TAG}: a finding made mid-build says the approved plan no "
        "longer describes the work.\n\n"
        f"**What changed:** {because}\n\n"
        f"**What happens now:** this epic returns to `{AMENDMENT_STATE}` and is "
        "re-green-lit. This is not an addition — an addition is more of a plan "
        "that still holds, and this plan does not. Its growth record on the epic "
        "shows the amendment and, once observed, the re-approval.",
    )
    linear_ops.cmd_state(epic, AMENDMENT_STATE)
    refresh_epic_growth(
        linear_ops, epic,
        amend={"at": _now(), "because": because, "re_green_lit": None},
    )
    print(f"mid-epic: {epic} returned to {AMENDMENT_STATE} on an {AMENDMENT}")
    return None


def _comment_total(linear_ops, issue: dict) -> int | None:
    """How many comments the epic holds, or None when Linear did not say.

    A record that carries its first comment page (`comments(first: 250) { nodes
    { id } pageInfo { hasNextPage } }`, the selection DRE-3642's batched epic
    read gains) answers for itself when that page is its last — every epic
    under 250 comments, for no request. Otherwise the count is paged by
    `linear_ops.comment_count`, exactly as DRE-3343 built it: an epic past its
    first page is the epic near the cap, and its count is never read off a
    page that says there is more. It is handed the epic's identifier
    (DRE-9310), and an epic whose identifier the record did not carry is not
    counted at all rather than guessed.
    """
    page = issue.get("comments")
    if isinstance(page, dict) and not (page.get("pageInfo") or {}).get("hasNextPage"):
        return len(page.get("nodes") or [])
    identifier = issue.get("identifier")
    return linear_ops.comment_count(identifier) if identifier else None


def _build_growth(epic: str, issue: dict, add, amend, question=None) -> dict:
    """The growth record one read of the epic implies — what to write, and the
    notices it owes. Pure: no request is made here, so the guarded write in
    `refresh_epic_growth` can rebuild from a fresh read as often as it must."""
    description = issue.get("description") or ""
    children = (issue.get("children") or {}).get("nodes") or []
    lane = (issue.get("state") or {}).get("name")
    green_lit_at = green_light_from((issue.get("history") or {}).get("nodes"))

    artifact = parse_artifact(description)
    additions = list(artifact["additions"])
    amendments = list(artifact["amendments"])
    if add:
        # A discovery's own record replaces an `unrecorded:` line for the same
        # card (DRE-6414): the sweep can read the card between `cmd_subissue`
        # and this write, and name it before its filer does.
        additions = [a for a in additions
                     if not (a["id"] == add["id"]
                             and a["because"].startswith(f"{UNRECORDED}:"))]
        if add["id"] not in {a["id"] for a in additions}:
            additions.append(add)
    if amend:
        # A copy: a rebuild must start from the motion as the caller gave it,
        # not as an earlier attempt's re-approval left it.
        amendments.append(dict(amend))
    # A growth question line older than the newest green light is retired
    # (DRE-6414): a fresh green light — an amendment re-approved — is a new
    # approval, and the question was about the old one.
    questions = [
        q for q in artifact["questions"]
        if not (green_lit_at and _after(green_lit_at, q["asked"]))
    ]
    if question:
        questions = [q for q in questions if q["id"] != question["id"]]
        questions.append(dict(question))

    # Re-approval, OBSERVED: the epic is in an active lane again. The timestamp
    # recorded is the green light Linear reports; when the history is unreadable
    # the observation still stands and says so rather than inventing a time.
    re_approved: list[str] = []
    if lane in EPIC_ACTIVE_LANES:
        for am in amendments:
            if am["re_green_lit"] is None:
                am["re_green_lit"] = green_lit_at or "observed (time unreadable)"
                re_approved.append(epic)

    green_lit = (
        sum(
            1 for c in children
            if added_after_green_light(c.get("createdAt"), green_lit_at) is False
        )
        if green_lit_at
        else None
    )
    unrecorded = unrecorded_additions(
        children, green_lit_at, [a["id"] for a in additions]
    )
    # Every joined card is named (DRE-6414). Before this a card that joined
    # any way but the discovery route was announced on the epic and never
    # written down, so DRE-5577's record read green-lit at 17, running 41,
    # with "(none)" under the heading — 24 cards it could not name.
    created = {c["identifier"]: c.get("createdAt") for c in children}
    for ident in unrecorded:
        additions.append({
            "id": ident,
            "because": f"{UNRECORDED}: joined {_pacific(created[ident])} "
                       "with no discovery record",
        })
    recorded = {a["id"]: a["because"] for a in additions}
    joined = [
        {"id": c["identifier"],
         "route": (UNRECORDED if recorded[c["identifier"]].startswith(f"{UNRECORDED}:")
                   else ADDITION),
         "because": recorded[c["identifier"]]}
        for c in sorted(children, key=lambda c: _ts_or_min(c.get("createdAt")))
        if c["identifier"] in recorded
        and added_after_green_light(c.get("createdAt"), green_lit_at) is True
    ]

    block = render_artifact(green_lit, len(children), additions, amendments, questions)
    merged = merge_artifact(description, block)
    # CONVERGENCE (DRE-3643): compare what the record MEANS, never its bytes.
    # Linear stores the region in its own markdown — `* ` for every `- `, a
    # blank line after each heading — so the bytes it hands back never equal
    # the bytes rendered here, and a byte test rewrote every active epic on
    # every sweep in every repo: a `get_issue` read and an `issueUpdate` per
    # epic per pass, for a record that said what it already said, and a bumped
    # `updatedAt` on each. Write when there is no region yet, or when the
    # parsed record moved.
    owed = not _REGION.search(description) or (
        parse_artifact(merged) != parse_artifact(description)
    )
    return {
        "description": description,
        "merged": merged if owed else None,
        "green_lit": green_lit,
        "current": len(children),
        "open": still_open(children),
        "unrecorded": unrecorded,
        "re_approved": re_approved,
        "joined": joined,
        "questions": questions,
        "approved": approved_size({"questions": questions}, green_lit, green_lit_at),
    }


def _live_card(linear_ops, epic: str) -> dict:
    """The epic's card as Linear holds it NOW — its description above all —
    read through the read door's Linear copy (`door_reads.linear_cards`) and
    the `linear_ops` handed in, never the door itself (DRE-9557). `{}` when
    Linear returns no such card, as `read_epic`'s `{}` read before.

    Kept on Linear by name, as `answer_into_card._read_description` is: this
    read decides a write and reads the description it then rewrites, and the
    door's answer may trail Linear by up to `bureau_read.CHILDREN_MAX_AGE`
    (two minutes), which is most of a sweep — the very window the guard
    exists to close. It is no new Linear read site: the request is the copy's,
    whose ledger row (`door_reads.linear_cards`) it rides."""
    import door_reads  # noqa: PLC0415 — `linear_ops` imports this module

    found = door_reads.linear_cards([epic], comments=1, lops=linear_ops)
    return found[0] if found else {}


def _write_unless_moved(linear_ops, epic: str, built: dict) -> dict | None:
    """The growth record's write, guarded (DRE-6162): read the epic's card
    again, LIVE (`_live_card`), and write `built` only if its description is
    still the one `built` came from.

    Returns None when it wrote, and when the description moved the epic read
    again around that live card (`read_epic(..., card=…)`), so the caller
    rebuilds from Linear's description: the record's lines live in it, so a
    rebuild off it keeps every other writer's. The re-read and the write are
    one seam because the read exists only for the write: an epic that owes no
    write pays for neither.
    """
    live = _live_card(linear_ops, epic)
    if (live.get("description") or "") != built["description"]:
        return read_epic(linear_ops, epic, card=live) if live else {}
    linear_ops.set_description(epic, built["merged"])
    return None


def refresh_epic_growth(linear_ops, epic: str, *, add=None, amend=None,
                        question=None, issue: dict | None = None) -> dict:
    """Re-derive the epic's growth artifact from what is live, and report it.

    Does four things, all from truth rather than memory:
      * recounts green-lit vs current cards (children before/after the green
        light read out of the epic's own history);
      * appends the addition/amendment this motion is recording, if any;
      * OBSERVES a re-approval — a pending amendment is settled when the epic is
        seen in an active lane again, never assumed from the return to Planning;
      * surfaces every mid-epic child the artifact does not account for.

    `question` is a growth question line to record (DRE-6414) — the one the
    sweep just asked, or the same question settled — written in place of any
    line with its card number.

    Returns {"green_lit", "current", "open", "unrecorded", "re_approved",
    "capped", "comments", "contended", "joined", "questions", "approved"}:
    `open` is how many children are still to build (`still_open`, DRE-6501),
    the count the growth question is measured on, while `current` counts
    every child, as the record does; `joined` is
    every card that joined since the green light, each with its route
    (`addition` or `unrecorded`) and reason; `questions` the record's growth
    question lines; `approved` the size the CEO last approved
    (`approved_size`). `capped` is the named condition when the epic
    refused a comment this call tried to write (DRE-3343) and None otherwise;
    `comments` is how many the epic holds, or None when Linear did not say;
    `contended` says why the record was NOT written when the guarded write gave
    up (DRE-6162), and is None otherwise.

    `issue` is the epic's record when the caller already holds it (DRE-3643):
    then the epic is not read again unless a write is owed. None reads it, as
    it always has — the CLI and `discovery` pass nothing.

    The description is written only when the record MEANS something new — see
    the convergence note in `_build_growth` — and only if it is still the
    description the record was built from: see the guard below.
    """
    if issue is None:
        issue = read_epic(linear_ops, epic)
    # None, not 0, when Linear could not say: an epic reported at zero comments
    # reads as a quiet one, which is the opposite of unknown.
    comment_count = _comment_total(linear_ops, issue)

    # THE GUARD (DRE-6162). The write replaces the WHOLE description, and two
    # writers refresh it: `discovery` and the sweep, which hands in a record
    # read at the top of its pass. On 2026-10-07 the sweep read DRE-6059
    # between two filings and wrote back a block that predated both, erasing
    # DRE-6159's and DRE-6160's records. So the epic is read again just before
    # writing, and the block is written only if the description is still the
    # one it was built from; if it moved, the block is rebuilt from that fresh
    # read. Linear offers no compare-and-set, so the window left is the one
    # between this read and the mutation — not most of a sweep. That re-read is
    # Linear's own, never the read door's (DRE-9557): a door answer may be two
    # minutes old, which would reopen the window this guard closes.
    contended: str | None = None
    for _attempt in range(GROWTH_WRITE_ATTEMPTS):
        built = _build_growth(epic, issue, add, amend, question)
        if built["merged"] is None:
            break
        fresh = _write_unless_moved(linear_ops, epic, built)
        if fresh is None:
            break
        issue = fresh
    else:
        contended = (
            f"the description changed under the write {GROWTH_WRITE_ATTEMPTS} "
            "times in a row"
        )
    green_lit, current = built["green_lit"], built["current"]
    unrecorded, re_approved = built["unrecorded"], built["re_approved"]

    # What the epic refused, if it refused anything. `cmd_comment` returns the
    # named condition instead of raising once an epic is full (DRE-3343), so
    # every write below reports rather than ending the motion — and the caller
    # gets ONE answer for "did this epic take its notices".
    capped: str | None = None

    if contended:
        # Give up LOUDLY, and only once. The notices the last build owes come
        # from a read already known to be stale — exactly the read run
        # 37649266193 raised two false `unrecorded` alarms from — so none of
        # them is posted; the next refresh reads the epic again. The one thing
        # a stale read cannot re-derive is the motion this call was recording,
        # so that is named on the epic. A plain refresh records no motion and
        # loses nothing: it says so in the log.
        print(f"epic-growth: {epic} {GROWTH_CONTENDED_TAG} — {contended}; nothing written")
        if add or amend:
            capped = linear_ops.cmd_comment(
                epic, growth_contended_comment(epic, add=add, amend=amend)
            )
        print(growth_line(epic, green_lit, current))
        return {
            "green_lit": green_lit,
            "current": current,
            "open": None,
            "unrecorded": [],
            "re_approved": [],
            "capped": capped,
            "comments": comment_count,
            "contended": contended,
            "joined": [],
            "questions": [],
            "approved": None,
        }

    if re_approved and not linear_ops.count_comments(epic, REAPPROVAL_TAG):
        capped = linear_ops.cmd_comment(
            epic,
            f"✅ {REAPPROVAL_TAG}: this epic went back to `{AMENDMENT_STATE}` on "
            "an amendment and has been green-lit again — observed in an active "
            "lane, recorded on the epic's growth record. Its children promote "
            "against this approval from here.",
        )
    for ident in unrecorded:
        needle = f"{UNRECORDED_TAG}: {ident}"
        if linear_ops.count_comments(epic, needle):
            continue
        capped = linear_ops.cmd_comment(
            epic,
            f"🚨 {needle} was added to this epic after it was green-lit, and the "
            "epic's plan did not change with it. Silent accretion turns an "
            "approved scope into an unapproved one with no single decision being "
            "wrong — so the growth is named here rather than policed.\n\n"
            f"This epic was green-lit at "
            f"{green_lit if green_lit is not None else 'an unreadable count of'} "
            f"cards and is running {current}. If the plan still describes "
            "the work, file the card as an addition (`scripts/mid_epic.py "
            f"discovery {epic} --kind {ADDITION} --because \"…\"`) so it carries "
            f"a verdict; if it does not, file an {AMENDMENT}.",
        ) or capped

    print(growth_line(epic, green_lit, current))
    return {
        "green_lit": green_lit,
        "current": current,
        "open": built["open"],
        "unrecorded": unrecorded,
        "re_approved": re_approved,
        "capped": capped,
        "comments": comment_count,
        "contended": None,
        "joined": built["joined"],
        "questions": built["questions"],
        "approved": built["approved"],
    }


# --- helpers -----------------------------------------------------------------


def _ts(iso: str) -> datetime:
    return datetime.fromisoformat((iso or "").replace("Z", "+00:00"))


def _ts_or_min(iso) -> datetime:
    """`_ts`, with an unreadable time sorting first rather than raising."""
    try:
        return _ts(iso)
    except (TypeError, ValueError):
        return datetime.min.replace(tzinfo=UTC)


def _after(a, b) -> bool:
    """Is `a` strictly later than `b`? False when either cannot be read."""
    try:
        return _ts(a) > _ts(b)
    except (TypeError, ValueError):
        return False


def _pacific(iso) -> str:
    """A child's creation time as a person reads it. Imported late: `dead_run`
    reaches the agent-result tooling, which a record parse does not need."""
    import dead_run

    try:
        return dead_run.pacific(_ts(iso))
    except (TypeError, ValueError):
        return "at an unknown time"


def _one_line(text) -> str:
    """Collapse any run of whitespace to a single space. Nothing is dropped —
    the whole justification survives, on one line."""
    return " ".join((text or "").split())


def _now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _leading_int(text: str) -> int | None:
    m = re.search(r"\d+", text or "")
    return int(m.group(0)) if m else None


# --- CLI ---------------------------------------------------------------------


def _parse_argv(argv) -> dict:
    """--kind/--because/--title/--body/--label/--verdict/--why. Hand-rolled to
    match the rest of scripts/ (linear_ops._parse_flags), which takes no argparse
    dependency."""
    out: dict = {"labels": []}
    keys = {"--kind": "kind", "--because": "because", "--title": "title",
            "--body": "body", "--verdict": "verdict", "--why": "why"}
    it = iter(argv)
    for tok in it:
        if tok == "--label":
            out["labels"].append(next(it))
        elif tok in keys:
            out[keys[tok]] = next(it)
    return out


def cmd_discovery(epic: str, *argv) -> None:
    import os

    import linear_ops

    args = _parse_argv(argv)
    body = args.get("body")
    if body and os.path.isfile(body):
        with open(body) as f:
            body = f.read()
    try:
        ident = discovery(
            linear_ops, epic,
            kind=args.get("kind"), because=args.get("because"),
            title=args.get("title"), body=body, labels=args["labels"],
            verdict=args.get("verdict"), why=args.get("why"),
        )
    except DiscoveryRefused as exc:
        raise SystemExit(f"❌ discovery REFUSED: {exc}")
    except PlanningMoveFailed as exc:
        # Filed, not moved: the filer still gets the card it made (DRE-10054).
        print(exc.identifier)
        raise SystemExit(f"❌ discovery: {exc}")
    if ident:
        print(ident)


def cmd_audit(epic: str) -> None:
    import linear_ops

    report = refresh_epic_growth(linear_ops, epic)
    if report["unrecorded"]:
        print("added without the plan changing: " + ", ".join(report["unrecorded"]))


if __name__ == "__main__":
    cmd, *args = sys.argv[1:]
    {"discovery": cmd_discovery, "audit": cmd_audit}[cmd](*args)
