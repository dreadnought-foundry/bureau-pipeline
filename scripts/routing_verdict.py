#!/usr/bin/env python3
"""The routing verdict (DRE-2724) — who builds this card, and how.

`config/routing-verdicts.json` declares the five routes, each with the lane it
sends a card to and the actor who picks it up there. This module is the only
reader: the sweep (`reconcile.py`) carries a Queued card to the lane its
verdict names and refuses one whose verdict names a lane the sweep does not go
to, it never reports a PARKED card as stalled,
`docs/routing-verdicts.md` is RENDERED from the same file, and the write path
below is the one way a verdict gets onto a card.

## Promoted is not the same as dispatched (DRE-3385)

Three verdicts leave Queued by the sweep — FLEET to `In Progress`, where the
move is the dispatch (DRE-7120), WORKBENCH and OPERATOR to `Hand-work`, the
person-work lane (DRE-5321) — and the sweep
performs the move for all three. Only FLEET is handed to an agent. That
distinction lives in two readers here: `sweep_promotes` (is this card's
destination a lane the sweep carries cards into) and `is_promotable` (may a run
be dispatched at it). Collapsing them into one is what left OPERATOR and WORKBENCH with a
destination written on them and no turn ever coming (DRE-2735) — on
2026-09-08, 33 of the 40 cards waiting in the queue.

## Why routing and not a score

A quality score has a direction a critic can drift in: mark things good and the
critic looks useful. Routing has no good or bad — only a wrong destination, and
a wrong destination shows up the moment nothing picks the card up.

## The rule, and it is mechanical

Route on whether an unattended agent can SATISFY the acceptance criteria — not
on whether it could write the code. That reads the card's own stated exit
condition instead of guessing from the title, which makes it cheap and hard to
argue with.

Precedence is strict, so the critic is not paid to rediscover what the card
already says:

  1. an explicit role label (`agent:ops`, `no-code`) — no model is asked;
  2. the title convention, ANCHORED at the start — never a substring search;
  3. a declared line in the body, `**Operator step:** …`, ANCHORED at the start
     of its own line and read outside fenced code (DRE-9224) — the one place a
     planner's revision, which can only rewrite the description, says where
     the card goes;
  4. the acceptance-criteria rule;
  5. only what survives all four reaches a judgement call.

## Not a second substring matcher

`reconcile._BLOCKER_LINE` WAS a bare substring match over prose, and it
deadlocked a live epic for five days by reading a dependency out of the
sentence "neither depends on the other" — five frozen cards and ~480
consecutive green sweeps (DRE-2670, anchored 2026-08-23, a day before this card
was written). That grammar now lives in `scripts/blocker_prose.py`, read by
every consumer instead of copied into each (DRE-2922). Do not build a second
one. Three things here descend from that:

  * every title pattern must be ANCHORED, and `config_problems()` refuses one
    that is not — and so must every declared line (DRE-9224);
  * every title convention ships an ADVERSARIAL fixture — a title that mentions
    the token without declaring it — and `config_problems()` refuses a
    convention without one, so the mutation test cannot be forgotten;
  * the criteria rule reads CHECKBOX CRITERIA only, never free prose, and
    matches whole words, so a sentence that merely mentions signing in is not
    a card that requires signing in.

## What a checkbox IS is not decided here (DRE-3147)

Markdown spells a checkbox `[ ]` / `[x]`; a good number of this board's older
cards spell it with the Unicode ballot box, and a reader that knew only the
first refused four fully specified cards for stating no acceptance criteria.
`checkbox_marks` carries the one table of marks, and this module, the critic's
mechanical check and the footprint parser all read it — the reader meets the
cards where they are, and the board is not edited to suit the reader.

## The split this card had wrong first time round

Static visual fidelity is FLEET-checkable: `qa-review.yml` runs a visual-QA
stage (DRE-1481) that screenshots the changed screens and hands the critic both
the design PNG and the render. Interactive or live-state behaviour is
WORKBENCH. **Screenshotting a screen is not driving a flow.**

## And the phrases are read off real cards, not imagined (DRE-2831)

The rule above was right and the FLEET half of it still almost never fired:
`static_visual` matched `pixel-perfect`, `visual parity`, `matches the design`
— phrases that appear in ZERO of the 1,561 carded issues in this workspace, so
real UI cards fell through to a model, at cost, on the exact case the rule
exists to decide for free. What this workspace actually writes is `renders`
(184 cards), `rendered` (46), `design tokens` (23).

The remedy is not a longer guessed list, which is the same defect made longer.
Every phrase now names the real cards that write it (`phrase_evidence`), and
`config_problems()` refuses one that names none. `shows` (189 cards) was tested
and rejected: it reads the same on `synth shows` and `the log shows`, so it
cannot tell a screen from a CLI. The corpus, the verbatim criteria and the real
card bodies are in `tests/fixtures/routing-criteria-corpus-2026-08-31.json`.

## Epics

"Could an agent build this unattended" is meaningless for a card the planner
owns. `route()` returns no verdict for an epic; `plan_test()` asks the plan
questions instead.

CLI:

    python3 scripts/routing_verdict.py render         # rewrite the document
    python3 scripts/routing_verdict.py check          # validate the file
    python3 scripts/routing_verdict.py classify --title T --body-file F \\
        [--label L ...] [--has-children] [--shape S]  # print the decision as JSON
    python3 scripts/routing_verdict.py stamp DRE-N VERDICT --why "…"
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import checkbox_marks  # noqa: E402
import lane_contract  # noqa: E402
import mid_epic  # noqa: E402

_HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(_HERE)
CONFIG_PATH = os.path.join(ROOT, "config", "routing-verdicts.json")
DOC_PATH = os.path.join(ROOT, "docs", "routing-verdicts.md")

# The machine-readable record. Same shape as `mid_epic.VERDICT_TAG` and
# `dead_run.DEAD_TAG`, which reconcile already counts occurrences of — reuse
# the pattern, do not invent one.
VERDICT_TAG = "routing-verdict"
VERDICT_MARK = "🧭"

# The sweep's refusal receipt, surfaced once per card. Deliberately NOT the
# verdict marker: the notice NAMES the verdict it is refusing, and a reader
# that matched the marker anywhere in a body would read this notice back as the
# verdict itself.
NOT_FLEET_TAG = "routing-not-fleet"

# The other refusal, and a DIFFERENT fact: the card carries no verdict at all,
# so nothing has routed it (DRE-2735, widened to every card by DRE-3385).
# Separate tag because "routed somewhere else on purpose" and "nobody has routed
# this" have different next actions, and a sweep log that collapsed them would
# tell a reader neither.
NO_VERDICT_TAG = "routing-no-verdict"

# The third refusal (DRE-4962): the card carries a verdict, and the verdict is
# no longer an approval. A verdict approves ONE trip through Planning; a card
# that has been back in one of these lanes since is a card somebody took out
# of the build path — the CEO sending it back from Green Light, the console
# moving it to Backlog, a reopened or canceled card moved back by hand. On
# 2026-09-26 the sweep promoted DRE-2897 on a 22-day-old verdict five minutes
# after the console moved it Intake → Backlog, and a build agent picked it up.
STALE_VERDICT_TAG = "stale-verdict"
STALE_VERDICT_LANES = ("Intake", "Green Light", "Triage", "Canceled", "Duplicate", "Done")

# What the sweep counts to post the notice once. NOT the bare tag: counting is
# by substring, and the sweep already posts `stale-verdict-watchdog` on a card
# whose PR verdict is behind its head, so a bare `stale-verdict` would read
# that comment as this notice and never say anything.
STALE_VERDICT_NEEDLE = f"🚨 {STALE_VERDICT_TAG}:"

# The stale-verdict card the sweep does NOT leave standing (DRE-9986): one the
# CEO sent back from Green Light. A send-back means no (his signed answer of
# 2026-12-08), so the sweep moves it out of the build queue to Intake — where
# nothing re-plans or builds it on its own — and says so once under this
# needle. A different needle from the refusal's on purpose: the card hears one
# or the other, and the Urgent fast path reads this one to leave it in Intake.
SENT_BACK_TAG = "sent-back-parked"
SENT_BACK_NEEDLE = f"🛑 {SENT_BACK_TAG}:"
SENT_BACK_FROM = "Green Light"
SENT_BACK_PARK = "Intake"

# The lane a second trip leaves from. Since DRE-4884 the planning exit retires
# the verdict a re-planned card carried and stamps a fresh one, so a second
# trip leaves a newer verdict behind; the exit itself still counts as the
# approval for a card re-planned before that, which kept its old verdict.
PLANNING_LANE = "Planning"

# A verdict RETIRED by the planning exit (DRE-4884). Sending a card back to
# Planning is itself a statement that its routing is in question, so a card
# that re-entered Planning after its verdict was written has that verdict
# retired, and leaves with the one Planning reads now. Before this the exit
# refused to stamp ("the card already carries WORKBENCH") and the sweep routed
# the card on the verdict it had just been rescued from: DRE-4724 went back to
# Todo marked `hand-built` on 2026-09-25, as DRE-4496, DRE-6143 and DRE-5960
# did. Retiring never edits or deletes the old comment — it stays on the card
# as the record — and the note says which verdict, when, and why.
#
# The note names each verdict it retires by `fingerprint`, never by position:
# some readers hold a card's comments newest-first, and a reading that retired
# "everything before the note" would revive the old verdict there.
RETIRED_TAG = "verdict-retired"
RETIRED_MARK = "🪦"

# The CEO's mark (DRE-6225): a person builds this card, and nothing is
# dispatched at it. His rule of 2026-10-07 is that it is his alone and nothing
# automatic applies it, so the pipeline READS it and never writes it. Declared
# once, here; `reconcile.HAND_BUILT_LABEL` and `critic_score.CONTAMINATED_MARK`
# alias it rather than spelling it again.
HAND_BUILT_LABEL = "hand-built"

# The operator marker OPERATOR's `marks` carry in `config/routing-verdicts.json`
# since DRE-6227, in place of the CEO's mark. Declared before the file carried
# it, so the flip was data; a test holds the file's mark equal to this.
OPERATOR_STEP_LABEL = "operator-step"

# The labels a retirement takes off with the verdict that put them on, when
# the new verdict does not put them on too — the file's answer before DRE-6227
# flipped OPERATOR's marks, kept for existing readers. The rule is `retirement_lifts()`, which reads the
# vocabulary: a person's marker is the mark that silences the sweeps, so a
# stale one is a card nothing builds and nothing reports. `no-code` stays,
# because a person may mean it on its own.
RETIREMENT_LIFTS = (HAND_BUILT_LABEL,)

# The lanes the sweep promotes a Queued card INTO are READ, not declared
# (DRE-5321). Until then one constant said `Todo`, because THREE of the five
# verdicts named it — FLEET, WORKBENCH and OPERATOR — and what separated them
# was who picks the card up, not where it goes. Hand-work changed that: a
# person's card now has a lane of its own, so "the promotion lane" is two lanes
# and a constant would have been a second copy of the vocabulary. The rule is
# `sweep_promotes()`: a destination in the work segment, past the lane the
# planning exit lands in. The promotion refusal still reads the DESTINATION,
# never `promotable`: that field answers the narrower question "may an
# unattended run be dispatched at this", and reading it as "may the sweep move
# this" is exactly how OPERATOR and WORKBENCH came to have a destination nothing
# ever carried them to — the amendment to DRE-2724 wrote `Todo` on both, and
# `promote_ready` refused every non-FLEET verdict, so 33 of 40 Backlog cards
# were cards with a destination and no turn (read live 2026-09-08).

# Who performs that move, named so `config_problems()` can bind it to the lane
# contract the way every actor is bound: a promoter a destination lane does not
# permit is a move nothing may legally make (DRE-2859). Bound to EVERY lane the
# sweep carries a card to, not only Todo.
PROMOTER = "reconcile.py"

# The marker must OPEN the comment. Anchored for the reason above, and for the
# same reason the title patterns are.
_VERDICT_LINE = re.compile(
    rf"^\s*{VERDICT_MARK}\s*{VERDICT_TAG}:\s*\**([A-Z][A-Z ]*[A-Z])\b"
)

# The retirement note, anchored the same way, and the one line per verdict it
# retires. Read only inside a comment that OPENS with the note's marker.
_RETIRED_LINE = re.compile(rf"^\s*{RETIRED_MARK}\s*{RETIRED_TAG}:")
_RETIRED_PRINT = re.compile(r"`retired:([0-9a-f]{16})`")

# Acceptance criteria are checkbox items and nothing else — that is what
# standards/card-quality.md requires a card to carry, and reading prose instead
# is how a mention becomes a declaration. WHICH marks count is not decided
# here: `checkbox_marks` carries the one table, because this module, the
# critic's mechanical check and the footprint parser all have to agree about
# what a criterion looks like (DRE-3147).
_CRITERION = checkbox_marks.ITEM
_FENCE = re.compile(r"^\s*(```|~~~)")

# The section a refusal quotes back, matched TOLERANTLY on purpose: it exists
# to show a person what the card actually carries, not to grade the heading,
# so `## Acceptance` and `## Acceptance criteria` both count.
_ACCEPTANCE_HEADING = re.compile(r"^\s*#{1,6}\s*acceptance\b", re.IGNORECASE)
_ANY_HEADING = re.compile(r"^\s*#{1,6}\s")

# How many of those lines a refusal shows. Enough to tell an empty section
# from one written in a shape the reader does not know; not so many that the
# escalation becomes the card.
_QUOTED_LINES = 3

# Inheritable labels a planner's child must carry for the epic's plan to be
# executable at all: the repo it routes to and the role that builds it.
_INHERITABLE = ("repo:", "agent:")


class RoutingError(RuntimeError):
    """The vocabulary file is malformed, or a verdict was written without the
    reason it owes. Raised rather than defaulted: a vocabulary that silently
    loses a field is a vocabulary that silently stops routing."""


class UnknownVerdict(Exception):
    """A verdict name the vocabulary does not carry.

    Raised rather than guessed. Defaulting an unknown verdict to promotable
    dispatches work nobody classified; defaulting it to not-promotable freezes
    a card with nothing saying why.
    """


class ConflictingVerdicts(Exception):
    """One card, two different verdicts. Every card leaving Planning carries
    exactly ONE, and a reader that picked between them would be inventing the
    routing decision rather than reading it."""


# --------------------------------------------------------------------------- #
# loading                                                                      #
# --------------------------------------------------------------------------- #

_CACHE: dict = {}


def load(path: str | None = None) -> dict:
    """Parse the vocabulary. Cached per path — `reconcile.promote_ready` reads
    it once per Queued card and a file read per card is a file read per card."""
    path = path or CONFIG_PATH
    if path not in _CACHE:
        try:
            with open(path, encoding="utf-8") as fh:
                _CACHE[path] = json.load(fh)
        except (OSError, ValueError) as e:
            raise RoutingError(f"cannot read the routing vocabulary at {path}: {e}") from e
    return _CACHE[path]


def _records(doc: dict | None = None) -> tuple:
    return tuple((doc or load())["verdicts"])


def verdicts(doc: dict | None = None) -> tuple:
    """The route names, in the file's own order."""
    return tuple(record["name"] for record in _records(doc))


def record(name: str, doc: dict | None = None) -> dict:
    for candidate in _records(doc):
        if candidate["name"] == name:
            return candidate
    raise UnknownVerdict(
        f"{name!r} is not a routing verdict — the five are {', '.join(verdicts(doc))}"
    )


def destination(name: str, doc: dict | None = None) -> str:
    """The lane this verdict sends the card to."""
    return record(name, doc)["destination"]


def actor(name: str, doc: dict | None = None) -> str:
    """Who is accountable for the card at that destination. Every verdict names
    one — a route with no actor is the dead end the amendment to DRE-2724
    removed — and it must be a permitted writer OF THAT LANE (DRE-2824), not
    merely a writer somewhere.

    Usually that is whoever picks the card up. For PARKED nobody does, which is
    the entire point of the verdict, so the actor is the writer that performs
    the move; who revives the card is `revival()`, a different question.
    """
    return record(name, doc)["actor"]


def revival(name: str, doc: dict | None = None) -> str | None:
    """Who takes a card back OUT of this route, when the answer is not the
    actor. None for every route somebody already picks up.

    PARKED carries it. `operator` used to sit in PARKED's actor field to say
    "only a human revives it", which collapsed two different questions into one
    field and sent the card to a lane that actor may not write (DRE-2824). The
    sentence is not lost — it is stated here, in the card comment, in the
    sweep's refusal notice and in the rendered document.
    """
    return record(name, doc).get("revival")


def is_promotable(name: str, doc: dict | None = None) -> bool:
    """May an unattended RUN be dispatched at this card? FLEET alone.

    Not the same question as `sweep_promotes` below, and the difference is the
    whole of DRE-3385: three verdicts are carried out of Queued, and only one
    of them is handed to an agent when it gets there.
    """
    return bool(record(name, doc)["promotable"])


#: The lane a build run reports into — the first lane past the waiting lanes,
#: and the lane whose entry is a build dispatch (DRE-7120): read off the lane
#: contract, never a literal. The sweep carries a card INTO it only on a
#: promotable verdict, whose promotion there is the dispatch, and never past
#: it: a card reaches In Review because a pull request opened, and Done
#: because it merged. Bounding the carried lanes here is what stops a one-word
#: vocabulary edit (WORKBENCH → `Done`, or WORKBENCH → the dispatch lane) from
#: having the sweep close or start a card nobody built (the critic on #703).
BUILD_LANE = lane_contract.DISPATCH_LANE


def _carried_lanes(promotable: bool = False) -> tuple:
    """The lanes the sweep may carry a Queued card INTO, off the lane contract:
    the live work-segment lanes strictly between the one the planning exit lands
    in (Queued — where a card waits for its turn, the lane the sweep promotes
    OUT of) and `BUILD_LANE`. In the contract's flow order that is the lane
    In Progress replaces, and Hand-work: the lanes a card waits in for whoever
    builds it.

    And, for a `promotable` verdict alone, `BUILD_LANE` itself (DRE-7120): the
    flip sends FLEET there, and the move is the dispatch. Every other verdict
    stays bounded below it."""
    landing = lane_contract.planning_exit()[1]
    work = [lane["name"] for lane in lane_contract.lanes("live") if lane["segment"] == "work"]
    if landing not in work or BUILD_LANE not in work:
        return ()
    between = tuple(work[work.index(landing) + 1:work.index(BUILD_LANE)])
    return between + (BUILD_LANE,) if promotable else between


def sweep_promotes(name: str, doc: dict | None = None) -> bool:
    """Does the sweep MOVE a Queued card carrying this verdict?

    True when the verdict's destination is a lane the sweep carries it into
    (DRE-5321, DRE-7120): FLEET (to In Progress, where the move is the
    dispatch), WORKBENCH and OPERATOR (to Hand-work). PARKED stays in Queued on
    purpose, and NEEDS WORK goes back to Planning, which is the planner's move
    and never the sweep's.

    Read off the destination and the lane contract rather than listed, so a
    route added or re-pointed in the vocabulary changes what the sweep does
    without anybody remembering to edit a tuple in the promoter.
    """
    return destination(name, doc) in _carried_lanes(is_promotable(name, doc))


def sweep_lanes(doc: dict | None = None) -> tuple:
    """Every lane the sweep carries a card into, in the vocabulary's order,
    each once: the destinations of the verdicts `sweep_promotes`. Today
    ("In Progress", "Hand-work")."""
    out: list[str] = []
    for name in verdicts(doc):
        lane = destination(name, doc)
        if sweep_promotes(name, doc) and lane not in out:
            out.append(lane)
    return tuple(out)


def marks(name: str, doc: dict | None = None) -> tuple:
    """The labels the stamp applies — the signals the rest of the pipeline
    already reads, never a new parallel vocabulary."""
    return tuple(record(name, doc)["marks"])


def is_person_verdict(name: str, doc: dict | None = None) -> bool:
    """The verdict's accountable actor is a human (DRE-6225) — the card is a
    person's, and no run is dispatched at it.

    Read off the actor, never off a mark: "needs a person" used to be asked as
    "is `hand-built` in this verdict's marks", and the flip of OPERATOR's
    marker to `operator-step` would have quietly answered no.
    """
    import planning_route

    return actor(name, doc) in planning_route.HUMAN_ACTORS


def person_marks(doc: dict | None = None) -> tuple:
    """Every label meaning "a person does this and no run is dispatched"
    (DRE-6225): the `marks` of every verdict a person acts on, in the file's
    order, each once, plus `HAND_BUILT_LABEL`, which the CEO applies by hand
    whatever the vocabulary marks.

    The one place that answer is spelled: `('operator-step', 'no-code',
    'hand-built')` since DRE-6227 flipped OPERATOR's marks. A card
    carrying `no-code` and nothing else is not thereby a person's — that is
    `hand_marks`.
    """
    out: list = []
    for name in verdicts(doc):
        if is_person_verdict(name, doc):
            out.extend(m for m in marks(name, doc) if m not in out)
    if HAND_BUILT_LABEL not in out:
        out.append(HAND_BUILT_LABEL)
    return tuple(out)


def hand_marks(doc: dict | None = None) -> tuple:
    """The person marks that say on their own that a person builds the card
    (DRE-6225): `person_marks(doc)` without `no-code`. `('operator-step',
    'hand-built')` since DRE-6227.

    `no-code` alone is not one. It says the deliverable is live operator work,
    and a run may still author the runbook for it
    (`linear_ops.auto_done_skip_reason`); the sweep files its own alarm cards
    with it too. `reconcile.counts_against_wip` reads it apart for that
    reason, and `reconcile.hand_built` reads these.
    """
    import linear_ops

    return tuple(m for m in person_marks(doc) if m != linear_ops.NO_CODE_LABEL)


def retirement_lifts(doc: dict | None = None) -> tuple:
    """What a retirement takes off when the new verdict does not put it on
    too: `hand_marks(doc)` — `no-code` stays, because a person may mean it on
    its own. `('operator-step', 'hand-built')` since DRE-6227 — though no
    verdict applies `hand-built` any more, so only `operator-step` is ever
    lifted by `lifted_marks`."""
    return hand_marks(doc)


def card_marks(name: str, title: str | None, doc: dict | None = None) -> tuple:
    """The marks the stamp and the sweep apply to THIS card (DRE-6225) — the
    one rule both writers read, so they cannot disagree.

    `marks(name, doc)` for any card but a proof. A proof card is taken by the
    proof run, not the operator, so it never receives a person marker: of the
    verdict's marks only `no-code` survives. Which titles are proofs is
    `proof_and_demo.is_proof`'s to say — one reader of that title convention.
    """
    import linear_ops
    import proof_and_demo

    declared = marks(name, doc)
    if not proof_and_demo.is_proof(title or ""):
        return declared
    return tuple(m for m in declared if m == linear_ops.NO_CODE_LABEL)


def title_conventions(doc: dict | None = None) -> tuple:
    return tuple((doc or load())["title_conventions"])


def declared_lines(doc: dict | None = None) -> tuple:
    return tuple(((doc or load()).get("declared_lines") or {}).get("lines") or ())


def label_map(doc: dict | None = None) -> dict:
    return dict((doc or load())["labels"]["map"])


def precedence(doc: dict | None = None) -> tuple:
    return tuple((doc or load())["precedence"])


def _signals(doc: dict | None = None) -> tuple:
    """(key, signal) in the file's declared order — the order IS the priority."""
    block = (doc or load())["criteria_signals"]
    return tuple((key, block["signals"][key]) for key in block["order"])


def phrase_evidence(phrase: str, key: str | None = None, doc: dict | None = None) -> tuple:
    """The real cards that write `phrase`, as identifiers — empty if none do.

    The vocabulary's phrases are not guesses (DRE-2831): each one was read off
    the workspace's own acceptance criteria, and each one names the cards it
    was read from. `config_problems()` refuses a phrase that names none, so the
    imagined-phrase defect cannot come back quietly.
    """
    for candidate, signal in _signals(doc):
        if key is not None and candidate != key:
            continue
        entry = ((signal.get("evidence") or {}).get("phrases") or {}).get(phrase)
        if entry:
            return tuple(entry.get("examples") or ())
    return ()


# --------------------------------------------------------------------------- #
# the file checks itself                                                       #
# --------------------------------------------------------------------------- #


def config_problems(doc: dict | None = None) -> list:
    """Everything wrong with the vocabulary file, or an empty list.

    This is the half that keeps the next convention from being written as a
    substring match, and the half that binds every destination and actor to the
    lane contract instead of to a word somebody liked.
    """
    doc = doc if doc is not None else load()
    problems: list[str] = []
    try:
        lanes = set(lane_contract.lane_names(status="live"))
        writers = set(lane_contract.writers())
    except Exception as e:  # noqa: BLE001 — an unreadable contract is a problem, not a crash
        return [f"the lane contract could not be read, so nothing can be bound to it: {e}"]

    # The promotion lanes themselves (DRE-3385, DRE-5321). Three routes depend
    # on the sweep being able to make these moves, so a lane the promoter may
    # not write is a dead end for every route that lands there, and it fails
    # here rather than in a live sweep. Every lane the sweep carries to is
    # bound, read off the vocabulary — In Progress for FLEET, Hand-work for
    # WORKBENCH and OPERATOR — not one lane named in a constant.
    carried = sweep_lanes(doc)
    if not carried:
        problems.append(
            "no verdict routes to a lane the sweep carries cards into — the "
            "sweep has nowhere to promote to"
        )
    for lane_name in carried:
        if PROMOTER not in lane_contract.lane_writers(lane_name):
            problems.append(
                f"the promoter {PROMOTER!r} is not a permitted writer of "
                f"{lane_name!r}, which permits only "
                f"{', '.join(lane_contract.lane_writers(lane_name))} — the "
                "move the sweep makes would not be one the contract allows"
            )

    names = verdicts(doc)
    for name in names:
        entry = record(name, doc)
        for key in ("means", "destination", "actor", "why"):
            if not (entry.get(key) or "").strip():
                problems.append(f"verdict {name!r} says nothing for {key!r}")
        if entry.get("destination") not in lanes:
            problems.append(
                f"verdict {name!r} routes to {entry.get('destination')!r}, which is "
                "not a live lane in config/lane-contract.json — a destination "
                "nothing can reach is a dead end"
            )
        if entry.get("actor") not in writers:
            problems.append(
                f"verdict {name!r} names the actor {entry.get('actor')!r}, which is "
                "not in the lane contract's writer glossary — a route with no "
                "actor is a card nobody is coming for"
            )
        elif entry.get("destination") in lanes:
            # The STRONG half (DRE-2824). Being a writer somewhere is not being
            # allowed to write THIS lane: PARKED routed to Backlog naming
            # `operator`, and Backlog permits no human writer, so the card was
            # sent to a lane the actor named to handle it could not touch.
            permitted = lane_contract.lane_writers(entry["destination"])
            if entry["actor"] not in permitted:
                problems.append(
                    f"verdict {name!r} names the actor {entry['actor']!r} on the "
                    f"destination {entry['destination']!r}, which permits only "
                    f"{', '.join(permitted)} — an actor the destination lane does "
                    "not permit cannot legally act on the card it is sent"
                )
        if "revival" in entry and not (entry.get("revival") or "").strip():
            problems.append(
                f"verdict {name!r} declares a 'revival' field and says nothing in "
                "it — the field exists to state who takes the card back out"
            )
        if not isinstance(entry.get("promotable"), bool):
            problems.append(f"verdict {name!r} does not say whether it is promotable")

    promotable = [n for n in names if is_promotable(n, doc)]
    if promotable != ["FLEET"]:
        problems.append(
            f"exactly one verdict may be dispatched unattended; {promotable} are"
        )
    for name in promotable:
        # The lane a writer starts a build in is the one the dispatched verdict
        # goes to (DRE-7120): FLEET routed anywhere else is a promotion the
        # relay does not dispatch on, or a build started somewhere the
        # promoter never puts it.
        if destination(name, doc) != lane_contract.START_LANE:
            problems.append(
                f"verdict {name!r} is dispatched unattended but routes to "
                f"{destination(name, doc)!r}, not lane_contract.START_LANE "
                f"{lane_contract.START_LANE!r} — the lane a build starts in"
            )
        # A verdict the relay dispatches at a lane the sweep never carries a
        # card into is a dispatch that never happens.
        if not sweep_promotes(name, doc):
            problems.append(
                f"verdict {name!r} is dispatched unattended but routes to "
                f"{destination(name, doc)!r}, a lane the sweep never carries a "
                "card into — the sweep can only dispatch a card it promotes"
            )

    for label, verdict in label_map(doc).items():
        if verdict not in names:
            problems.append(f"the label {label!r} maps to the unknown verdict {verdict!r}")
        if label != label.lower():
            problems.append(f"the label {label!r} must be written lower-case")

    for convention in title_conventions(doc):
        pattern = convention.get("pattern") or ""
        who = convention.get("verdict")
        if who not in names:
            problems.append(f"the title convention {pattern!r} maps to unknown {who!r}")
        if not pattern.startswith("^"):
            problems.append(
                f"the title convention {pattern!r} is not anchored at the start of "
                "the title — an unanchored convention is a substring search, and a "
                "substring search over prose froze five cards for five days"
            )
            continue
        if not convention.get("adversarial"):
            problems.append(
                f"the title convention {pattern!r} ships no adversarial fixture — "
                "every title match owes a mutation test whose fixture is a title "
                "that mentions the token without declaring it"
            )
        if title_verdict(convention.get("example") or "", doc) != who:
            problems.append(
                f"the title convention {pattern!r} does not match its own example "
                f"{convention.get('example')!r}"
            )
        for hostile in convention.get("adversarial") or ():
            if title_verdict(hostile, doc) is not None:
                problems.append(
                    f"the adversarial title {hostile!r} matches the {pattern!r} "
                    "convention — it only mentions the token, it does not declare it"
                )

    # The same three checks for a line declared in the body (DRE-9224): a
    # declaration read anywhere in a description is the substring search the
    # title anchor exists to stop, one field over.
    for declared in declared_lines(doc):
        pattern = declared.get("pattern") or ""
        who = declared.get("verdict")
        if who not in names:
            problems.append(f"the declared line {pattern!r} maps to unknown {who!r}")
        if not pattern.startswith("^"):
            problems.append(
                f"the declared line {pattern!r} is not anchored at the start of "
                "the line — an unanchored declaration is a substring search over "
                "the card's prose"
            )
            continue
        if not declared.get("adversarial"):
            problems.append(
                f"the declared line {pattern!r} ships no adversarial fixture — "
                "every declared line owes a mutation test whose fixture mentions "
                "the words without declaring them"
            )
        if declared_verdict(declared.get("example") or "", doc) != who:
            problems.append(
                f"the declared line {pattern!r} does not match its own example "
                f"{declared.get('example')!r}"
            )
        for hostile in declared.get("adversarial") or ():
            if declared_verdict(hostile, doc) is not None:
                problems.append(
                    f"the adversarial line {hostile!r} matches the declared line "
                    f"{pattern!r} — it only mentions the words, it does not "
                    "declare them"
                )

    for key, signal in _signals(doc):
        if signal.get("verdict") not in names:
            problems.append(f"the {key!r} signal maps to unknown {signal.get('verdict')!r}")
        if not signal.get("phrases"):
            problems.append(f"the {key!r} signal declares no phrases")
        if not (signal.get("why") or "").strip():
            problems.append(f"the {key!r} signal says nothing about why it routes there")
        problems.extend(_evidence_problems(key, signal))
    return problems


def _evidence_problems(key: str, signal: dict) -> list:
    """The half that keeps the next phrase list from being written from
    imagination (DRE-2831).

    `static_visual` shipped nine phrases, six of which appear in ZERO of the
    1,561 carded issues in this workspace, so the FLEET half of the rule almost
    never fired and real UI cards were decided by a model — at cost, on the
    exact case the rule exists to decide for free. A longer guessed list is the
    same defect made longer, so a phrase may only enter the vocabulary naming
    the real cards that write it, and the count it was read at.
    """
    problems: list[str] = []
    evidence = signal.get("evidence") or {}
    if not (evidence.get("read_on") or "").strip():
        problems.append(
            f"the {key!r} signal's evidence does not say when the cards were "
            "read — evidence with no date cannot be re-checked"
        )
    if not (evidence.get("corpus") or "").strip():
        problems.append(
            f"the {key!r} signal's evidence does not say WHICH cards were read"
        )
    attested = evidence.get("phrases") or {}
    for phrase in signal.get("phrases") or ():
        entry = attested.get(phrase) or {}
        examples = [e for e in (entry.get("examples") or []) if (e or "").strip()]
        if not examples:
            problems.append(
                f"the {key!r} phrase {phrase!r} names no real card that writes "
                "it — a phrase a card author only imagined never fires, and the "
                "half of the rule that owns it silently becomes a model call "
                "(DRE-2831)"
            )
        if not isinstance(entry.get("cards"), int):
            problems.append(
                f"the {key!r} phrase {phrase!r} does not say how many cards were "
                "found to write it"
            )
    for phrase in attested:
        if phrase not in (signal.get("phrases") or ()):
            problems.append(
                f"the {key!r} signal carries evidence for {phrase!r}, which is "
                "not one of its phrases"
            )
    return problems


# --------------------------------------------------------------------------- #
# reading a card                                                               #
# --------------------------------------------------------------------------- #


def verdict_comment(name: str, why: str, doc: dict | None = None, *,
                    replaces=()) -> str:
    """The comment that IS the verdict. One card, one of these.

    `replaces` is `retired_pairs()` of the verdicts the planning exit retired
    on the way to writing this one (DRE-4884). Naming their fingerprints is
    what keeps a restamp unique: WORKBENCH retired and WORKBENCH written again
    for the same reason would otherwise be the same text, and read as retired.
    """
    entry = record(name, doc)
    if not (why or "").strip():
        raise RoutingError(
            f"a {name} verdict must say why. A routing decision with no reason "
            "cannot be argued with, and NEEDS WORK with no reason names no "
            "missing thing for the planner to add."
        )
    lines = [
        f"{VERDICT_MARK} {VERDICT_TAG}: **{name}** — {entry['means']}",
        "",
        f"**Why:** {why.strip()}",
        "",
        f"**Where it goes:** {entry['destination']}. "
        f"**Who handles it there:** {entry['actor']}.",
    ]
    if entry.get("revival"):
        lines.append(f"**Who takes it back out:** {entry['revival']}")
    if entry["marks"]:
        lines.append(
            "**Marked:** " + ", ".join(f"`{m}`" for m in entry["marks"])
            + " — so the sweep neither dispatches a run nor reports the card as stalled."
        )
    if not entry["promotable"]:
        lines.append(
            "This card is **not** dispatched to the fleet: the promoter reads "
            "this verdict and leaves it where a person will find it."
        )
    if replaces:
        lines.append(
            "**Replaces:** "
            + ", ".join(f"{old} (`{print_}`)" for old, print_ in replaces)
            + " — retired when the card re-entered Planning."
        )
    return "\n".join(lines)


def _verdict_name(body, known) -> str | None:
    """The verdict `body` IS, or None. The marker must OPEN the comment."""
    match = _VERDICT_LINE.match((body or "").lstrip())
    if not match:
        return None
    name = match.group(1).strip()
    return name if name in known else None


def fingerprint(body) -> str:
    """The name a retirement note gives one verdict comment (DRE-4884).

    A hash of the text as Linear returns it, so every reader — whatever order
    or window it holds the thread in — can tell the retired comment from a
    live one without a comment id it does not have.
    """
    return hashlib.sha256((body or "").strip().encode("utf-8")).hexdigest()[:16]


def retired_fingerprints(comment_bodies) -> frozenset:
    """Every verdict fingerprint a retirement note on the card names."""
    out: set[str] = set()
    for body in comment_bodies or ():
        text = (body or "").lstrip()
        if _RETIRED_LINE.match(text):
            out.update(_RETIRED_PRINT.findall(text))
    return frozenset(out)


def verdicts_on(comment_bodies, doc: dict | None = None) -> tuple:
    """Every DISTINCT live verdict stamped on a card, in the order first seen.

    The marker must OPEN a comment. A body that merely quotes a verdict — the
    sweep's own refusal notice does exactly that — carries no verdict. And a
    verdict a retirement note names is not live (DRE-4884): it stays on the
    card as the record, and nothing routes on it.
    """
    bodies = list(comment_bodies or ())
    known = verdicts(doc)
    retired = retired_fingerprints(bodies)
    seen: list[str] = []
    for body in bodies:
        name = _verdict_name(body, known)
        if name is None or name in seen or fingerprint(body) in retired:
            continue
        seen.append(name)
    return tuple(seen)


def verdict_on(comment_bodies, doc: dict | None = None) -> str | None:
    """The card's single verdict, or None. Two different ones raise."""
    found = verdicts_on(comment_bodies, doc)
    if not found:
        return None
    if len(found) > 1:
        raise ConflictingVerdicts(
            "this card carries " + " and ".join(found) + " — a card leaving "
            "Planning carries exactly one verdict, and picking between two "
            "would be inventing the decision rather than reading it"
        )
    return found[0]


def is_parked(comment_bodies, doc: dict | None = None) -> bool:
    """Is this card deliberately not to be built?

    Read by every stall sweep. A PARKED card is well-formed and sitting still
    ON PURPOSE, so reporting it as stalled is reporting the intended state as a
    defect — and a stall report costs the card a hold label a human has to
    remove. Reads the marker, never "somebody said parked".
    """
    return "PARKED" in verdicts_on(comment_bodies, doc)


def stamp_refusal(name: str, comment_bodies, doc: dict | None = None) -> str | None:
    """Why this verdict must not be written, or None to write it.

    Pre-write on purpose: a second verdict posted and then questioned is
    already on the card, and the card already has two.
    """
    record(name, doc)  # raises UnknownVerdict
    found = verdicts_on(comment_bodies, doc)
    if not found:
        return None
    if found == (name,):
        return f"this card already carries a {name} verdict — nothing to add"
    return (
        f"this card already carries {' and '.join(found)}; refusing to add {name}. "
        "A card leaving Planning carries exactly one verdict. If the routing "
        "decision changed, send the card back to Planning: its exit retires "
        "every verdict written before the card re-entered, on the record, and "
        "stamps the one it reads now."
    )


def _destination_refusal(
    identifier: str, comment_bodies, doc: dict | None = None
) -> str | None:
    """Why this card's verdict sends it somewhere the sweep does not go, or None.

    The half that is about a WRONG DESTINATION and nothing else. Since DRE-3385
    that is read off `sweep_promotes`, not off `promotable`: WORKBENCH and
    OPERATOR are carried out of Queued like FLEET, into `Hand-work` since
    DRE-5321; what they are not is DISPATCHED, and the promoter says so in the
    receipt rather than by leaving the card behind.
    """
    try:
        name = verdict_on(comment_bodies, doc)
    except ConflictingVerdicts as e:
        return (
            f"🚨 {NOT_FLEET_TAG}: {identifier} is not being promoted — {e}. "
            "Nothing is dispatched until the card says once where it goes."
        )
    if name is None or sweep_promotes(name, doc):
        return None
    entry = record(name, doc)
    revived = f"**Who takes it back out:** {entry['revival']}\n\n" if entry.get("revival") else ""
    return (
        f"🚨 {NOT_FLEET_TAG}: {identifier} is routed **{name}** — {entry['means']} "
        f"The fleet is not being sent at it.\n\n"
        f"**Where it goes:** {entry['destination']}. "
        f"**Who handles it there:** {entry['actor']}.\n\n"
        f"{revived}"
        f"{entry['why']}\n\n"
        "If that routing is wrong, the card needs a different verdict — not a "
        "nudge from the sweep."
    )


_STAMP_REPAIR = (
    "**To let it through:** stamp the routing decision —\n"
    "`python3 scripts/routing_verdict.py stamp <CARD> FLEET "
    '--why "<one line>"`'
)


def _proof_repair(epic: str | None) -> str:
    """The repair for an epic's proof card with no verdict (DRE-6604).

    Its verdict is the proof check's to write, and FLEET on a proof card is
    the one answer that check exists to refuse — so the stamp line every other
    receipt carries would tell a person to do exactly the wrong thing. DRE-6048
    carried that line for three and a half hours; what cleared it was this
    command, run by hand.
    """
    epic = epic or "<EPIC>"
    return (
        "**To let it through:** this is the epic's proof card, and its verdict "
        "is the proof-and-demo check's to write. Run the check over the epic's "
        "children —\n"
        f"`python3 scripts/linear_ops.py children-detail {epic} | "
        f"python3 scripts/proof_and_demo.py check --epic {epic}`\n\n"
        "It writes this card's own verdict and `no-code`, and a legacy `DEMO:` "
        "child's verdict where that verdict is one a person acts on. It refuses "
        "any card already carrying a verdict, so the build children are never "
        "touched. Where it refuses the proof card itself, it prints what the "
        "card is missing and writes nothing."
    )


def _no_verdict_refusal(identifier: str, inherits: str,
                        repair: str = _STAMP_REPAIR) -> str:
    """The refusal for a card nothing has routed. `inherits` is the paragraph
    that says what this card's approval WOULD have been — the one thing that
    differs between a child and a one-off. `repair` is the paragraph that says
    how to let it through, which differs for an epic's proof card."""
    return (
        f"🚨 {NO_VERDICT_TAG}: {identifier} carries no routing verdict, so "
        "nothing has said who builds it — the sweep is not promoting it.\n\n"
        f"{inherits}\n\n"
        f"{repair}\n\n"
        "This refusal is only about carrying NO verdict. A verdict routes the "
        "card on purpose and says where — "
        + ", ".join(f"{name} reaches {destination(name)}"
                    for name in verdicts() if sweep_promotes(name))
        + "; only FLEET is dispatched, and the others say a person builds it."
    )


def promotion_refusal(identifier: str, comment_bodies, doc: dict | None = None,
                      *, title: str | None = None,
                      epic: str | None = None) -> str | None:
    """Why the sweep must not promote `identifier` — a CHILD of an epic — or
    None to let it through.

    Two refusals, and they are different facts. A WRONG DESTINATION is a card
    whose own verdict sends it somewhere the sweep does not go. NO VERDICT is a
    card nobody has routed at all, and until DRE-3385 that promoted exactly as
    it always had: "refusing the whole verdictless board today would freeze it
    rather than route it" was true while nothing wrote a verdict at planning
    exit, and it stopped being true once everything did. What it cost in the
    meantime is on the record — a `PROOF:` card dispatched to an engineer agent
    the moment its siblings reached Done (DRE-3039), and eight unmarked
    operator cards one cleared blocker from the same.

    The epic's approval is evidence for a child, and it is evidence about the
    PLAN: it says the set of work was approved, never who builds this piece of
    it. The verdict is that second fact, and the refusal says so.

    `title` and `epic` change one paragraph of the no-verdict receipt
    (DRE-6604): on a `PROOF:` card — `proof_and_demo.is_proof`, the one reader
    of that title — the repair is the proof check over `epic`'s children,
    never a FLEET stamp. Every other card's receipt is unchanged.
    """
    import proof_and_demo

    refusal = _destination_refusal(identifier, comment_bodies, doc)
    if refusal is not None:
        return refusal
    if verdict_on(comment_bodies, doc) is not None:
        return None
    repair = (_proof_repair(epic) if proof_and_demo.is_proof(title or "")
              else _STAMP_REPAIR)
    return _no_verdict_refusal(
        identifier,
        "This card is a child of an epic, and that epic's approval is evidence "
        "for it only alongside a verdict of its own: the epic says the PLAN was "
        "approved, and the verdict says who builds THIS piece and how. Promoting "
        "without one would pick the answer on the card's behalf — and the answer "
        "the pipeline picks is `FLEET`, which dispatches an agent.",
        repair,
    )


def parentless_promotion_refusal(
    identifier: str, comment_bodies, doc: dict | None = None
) -> str | None:
    """`promotion_refusal` for a card with NO parent epic (DRE-2735).

    A child's approval is its epic's state: a human moved that epic, and that
    decision covers everything under it. A one-off has no such approval to
    inherit, so the verdict IS the approval — written at Planning exit, which is
    the design's whole claim about why a one-off never reaches the CEO. Absent
    it, nothing has approved this card and the sweep must not dispatch it.

    Since DRE-3385 the child path refuses a verdictless card too, so what is
    left here is the REASON, which is still the one this card was written for:
    a one-off has no epic behind it, and the paragraph that says so would be a
    confident wrong answer on a child.

    The wrong-destination refusal is unchanged and takes precedence: "routed
    PARKED" and "routed nowhere" are different facts, and the first already says
    who picks the card up instead.
    """
    refusal = _destination_refusal(identifier, comment_bodies, doc)
    if refusal is not None:
        return refusal
    if verdict_on(comment_bodies, doc) is not None:
        return None
    return _no_verdict_refusal(
        identifier,
        "This card has no parent epic, so there is no approval for it to "
        "inherit. A card under an epic inherits that epic's approval: a human "
        "moved the epic, and the sweep reads its state. A one-off inherits "
        "nothing, so its verdict IS the approval, and it is written at Planning "
        "exit.",
    )


def _instant(iso):
    """`iso` as an aware datetime, or None when it cannot be placed in time."""
    try:
        at = datetime.fromisoformat((iso or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    return at if at.tzinfo else at.replace(tzinfo=UTC)


def newest_verdict_at(comment_nodes, doc: dict | None = None) -> str | None:
    """When the card's newest verdict comment was written, or None when it
    carries none (or Linear reported no time for it).

    Nodes, not bodies: the time is the whole question. The marker must OPEN
    the comment, exactly as `verdicts_on` reads it, so a refusal notice that
    quotes a verdict is not one — and a retired verdict is not one either.
    """
    nodes = list(comment_nodes or ())
    known = verdicts(doc)
    retired = retired_fingerprints(node.get("body") for node in nodes)
    newest = None
    for node in nodes:
        body = node.get("body") or ""
        if _verdict_name(body, known) is None or fingerprint(body) in retired:
            continue
        at = _instant(node.get("createdAt"))
        if at is not None and (newest is None or at > newest[0]):
            newest = (at, node.get("createdAt"))
    return newest[1] if newest else None


def lanes_entered_since(moves, verdict_at: str, approved_at: str | None = None) -> tuple:
    """The listed lanes the card ENTERED after its last approval, in order.

    Entered, not "moved at all": the planning exit writes the verdict and then
    moves the card to Queued, and a build run parks a card it could not build
    In Progress → Queued on a stated blocker — neither enters a listed lane,
    so both promote as they always have.

    The last approval is the newest of three moments. The verdict itself. A
    later exit from Planning into a lane that is not listed — the second trip,
    which before DRE-4884 left no second verdict because the planning exit
    would not stamp one a card already carries (it now retires the old one and
    stamps afresh). And, for a child, `approved_at`: its epic's green
    light, the approval the CEO's signed answer on DRE-4668 makes of an epic
    for the cards filed under it — a child cut over to Intake and adopted keeps
    the verdict it already had. An exit from Planning INTO a listed lane (an
    escalation to Green Light) approves nothing.

    Pure: `moves` are `{"at", "from", "to"}`, as `lane_moves` returns them.
    """
    since = _last_approval(moves, verdict_at, approved_at)
    if since is None:
        return ()
    entered: list[str] = []
    for m in sorted(moves or (), key=lambda m: _instant(m.get("at")) or since):
        at = _instant(m.get("at"))
        lane = m.get("to")
        if at is not None and at > since and lane in STALE_VERDICT_LANES and lane not in entered:
            entered.append(lane)
    return tuple(entered)


def stale_verdict_refusal(
    identifier: str, comment_nodes, moves, *, approved_at: str | None = None,
    doc: dict | None = None,
) -> str | None:
    """Why the sweep must not promote a card whose verdict is no longer an
    approval, or None to let it through (DRE-4962).

    Asked LAST, for a card every other gate has passed: `moves` is the card's
    lane history, a read the sweeps' shared Linear quota pays for.
    """
    verdict_at = newest_verdict_at(comment_nodes, doc)
    if verdict_at is None:
        return None
    lanes = lanes_entered_since(moves, verdict_at, approved_at)
    if not lanes:
        return None
    name = verdict_on([n.get("body") or "" for n in comment_nodes or ()], doc)
    passed = lanes[0] if len(lanes) == 1 else f"{', '.join(lanes[:-1])} and {lanes[-1]}"
    return (
        f"{STALE_VERDICT_NEEDLE} {identifier} is not being promoted — its "
        f"{name} routing verdict was written on {verdict_at[:10]} (UTC), and "
        f"since then the card has been in {passed}.\n\n"
        "A routing verdict approves one trip through Planning. Moving a card "
        "back to the queue — sending it back from Green Light, or by hand — is "
        "not an approval to build it, so it stays here and nothing is built.\n\n"
        f"**To build it:** it needs {PLANNING_LANE} again — move it to "
        f"{PLANNING_LANE}, and the planning exit routes it afresh. "
        "**To drop it:** leave it here, or cancel it."
    )


def _last_approval(moves, verdict_at: str, approved_at: str | None = None):
    """The newest of the three approvals `lanes_entered_since` reads — the
    verdict, a later exit from Planning into an unlisted lane, an epic's green
    light — as an aware datetime, or None when none can be placed in time."""
    anchors = [_instant(verdict_at), _instant(approved_at)]
    anchors += [
        _instant(m.get("at")) for m in moves or ()
        if m.get("from") == PLANNING_LANE and m.get("to") not in STALE_VERDICT_LANES
    ]
    anchors = [a for a in anchors if a is not None]
    return max(anchors) if anchors else None


def sent_back_at(moves, verdict_at: str, approved_at: str | None = None) -> str | None:
    """When the card was sent back from Green Light, or None (DRE-9986).

    The card's newest move INTO a queue lane (`lane_contract.QUEUE_LANES`:
    Queued, or the lane retiring into it), when that move came from Green Light
    after the last approval — the same anchor `lanes_entered_since` reads.
    The history records no actor, so the from-lane is the evidence: the lane
    contract's Queued writers clause names one writer of a Green Light →
    queue move, a person sending the card back. A newest return from any
    other lane — Intake, Triage, Canceled, Duplicate, Done, by hand — is None,
    and so is a send-back older than a later approval.

    Pure: `moves` are `{"at", "from", "to"}`, as `lane_moves` returns them.
    """
    since = _last_approval(moves, verdict_at, approved_at)
    if since is None:
        return None
    newest = None
    for m in moves or ():
        at = _instant(m.get("at"))
        if at is None or m.get("to") not in lane_contract.QUEUE_LANES:
            continue
        if newest is None or at > newest[0]:
            newest = (at, m)
    if newest is None or newest[0] <= since:
        return None
    move = newest[1]
    return move.get("at") if move.get("from") == SENT_BACK_FROM else None


def sent_back_notice(identifier: str, sent_back_at: str) -> str:
    """What the sweep says, once, on a card it parks in Intake because it was
    sent back from Green Light (DRE-9986). Opens with `SENT_BACK_NEEDLE`."""
    when = _pacific(sent_back_at, "an unknown time")
    return (
        f"{SENT_BACK_NEEDLE} {identifier} was sent back from {SENT_BACK_FROM} on "
        f"{when}, and a send-back means no, so the sweep has moved it out of the "
        f"build queue to {SENT_BACK_PARK}. It waits there: nothing re-plans it or "
        "builds it on its own.\n\n"
        f"**To build it after all:** move it to {PLANNING_LANE} (or approve it in a "
        f"groom batch). {PLANNING_LANE} gives it a fresh routing verdict, and it is "
        "built from there like any other card. **To drop it:** cancel it."
    )


def planning_entered_at(moves) -> str | None:
    """When the card last moved INTO Planning, off its lane history, or None
    when no move into Planning is on it (or none can be placed in time)."""
    newest = None
    for m in moves or ():
        at = _instant(m.get("at"))
        if m.get("to") != PLANNING_LANE or m.get("from") == PLANNING_LANE or at is None:
            continue
        if newest is None or at > newest[0]:
            newest = (at, m.get("at"))
    return newest[1] if newest else None


def retiring(comment_nodes, moves, doc: dict | None = None) -> tuple:
    """The live verdict comments the planning exit retires, or () (DRE-4884).

    A verdict approves one trip through Planning (DRE-4962), and a card that
    re-entered Planning after its verdict was written is on a new trip whose
    routing is in question. So: every live verdict written BEFORE the card's
    newest move into Planning. A verdict written since is this trip's own — a
    retried exit's — and stays, so a retry converges instead of becoming a
    thread.

    `moves` is `lane_moves()`. None is a history Linear could not return, and
    then every live verdict is retired: the exit runs on a card that is IN
    Planning, the one way a carried verdict is this trip's is a retried exit,
    and retiring that costs a note and an identical restamp — where keeping a
    stale one costs the loop this exists to end. A history with no move into
    Planning is a card created there, whose verdict can only be this trip's.
    A verdict whose own time cannot be read is treated as older than the trip.

    Pure: `comment_nodes` are `{"body", "createdAt"}`.
    """
    nodes = list(comment_nodes or ())
    if moves is not None:
        entered = _instant(planning_entered_at(moves))
        if entered is None:
            return ()
    known = verdicts(doc)
    retired = retired_fingerprints(node.get("body") for node in nodes)
    out: list[dict] = []
    for node in nodes:
        body = node.get("body") or ""
        if _verdict_name(body, known) is None or fingerprint(body) in retired:
            continue
        at = _instant(node.get("createdAt"))
        if moves is None or at is None or at < entered:
            out.append(node)
    return tuple(out)


def retired_pairs(comment_nodes, doc: dict | None = None) -> tuple:
    """`(verdict, fingerprint)` for each verdict comment in `comment_nodes` —
    what a retirement note lists and a restamp's `replaces` names."""
    known = verdicts(doc)
    out: list[tuple] = []
    for node in comment_nodes or ():
        body = node.get("body") or ""
        name = _verdict_name(body, known)
        if name is not None:
            out.append((name, fingerprint(body)))
    return tuple(out)


def _pacific(iso, unknown: str) -> str:
    """`iso` as a Pacific time a person reads, or `unknown`."""
    import dead_run

    at = iso if isinstance(iso, datetime) else _instant(iso)
    return dead_run.pacific(at) if at is not None else unknown


def retirement_comment(comment_nodes, entered_at: str | None, *,
                       now: datetime, doc: dict | None = None) -> str:
    """The note that retires `comment_nodes` (`retiring()`'s answer), written
    by the planning exit. It names each verdict, when it was written, when the
    card re-entered Planning and when it was retired — the history keeps both
    decisions, and only the newer one routes the card."""
    known = verdicts(doc)
    rows = [
        (_verdict_name(node.get("body"), known), node)
        for node in comment_nodes or ()
        if _verdict_name(node.get("body"), known) is not None
    ]
    names = list(dict.fromkeys(name for name, _ in rows))
    entered = _pacific(entered_at, "at a time Linear could not report")
    entered = entered if entered.startswith("at ") else f"on {entered}"
    lines = [
        f"{RETIRED_MARK} {RETIRED_TAG}: "
        + " and ".join(f"**{name}**" for name in names)
        + f" — this card re-entered Planning {entered}, after "
        + ("that verdict was" if len(rows) == 1 else "those verdicts were")
        + " written, so it no longer routes the card.",
        "",
    ]
    for name, node in rows:
        written = _pacific(node.get("createdAt"), "at a time Linear did not report")
        lines.append(
            f"- **{name}**, written {written} — `retired:{fingerprint(node.get('body'))}`")
    lifted = ", ".join(f"`{m}`" for m in retirement_lifts(doc))
    lines += [
        "",
        f"Retired on {_pacific(now, 'an unknown time')} by Planning's exit. A "
        "routing verdict approves one trip through Planning, and sending a card "
        "back says its routing is in question. The old decision stays on the "
        "card as the record; the verdict Planning writes next is the card's one "
        f"live verdict, and a {lifted} the old one put on comes off unless the "
        "new one puts it on too.",
    ]
    return "\n".join(lines)


def lifted_marks(retired, new: str | None, doc: dict | None = None) -> tuple:
    """The labels to take off a card whose `retired` verdicts are replaced by
    `new` (None when nothing replaces them): each of `retirement_lifts(doc)`
    that a retired verdict put on and the new one does not.

    A `hand-built` on a card whose retired verdict never applied it is a
    person's own, for another reason, and is not the pipeline's to remove.
    """
    applied = {mark for name in retired or () for mark in marks(name, doc)}
    kept = set(marks(new, doc)) if new else set()
    return tuple(m for m in retirement_lifts(doc) if m in applied and m not in kept)


def _read_state_history(identifier: str, gql=None) -> list:
    """Every lane move on the card, paged — the one reader of that history
    this repo already has (`rereview_watch`), not a second one."""
    import rereview_watch

    return rereview_watch._state_history(identifier, gql=gql)


def lane_moves(identifier: str, *, gql=None) -> list | None:
    """The card's lane moves, or None when Linear cannot say.

    Never raises: the promotion gate asks this per card, and a history it
    could not read is UNKNOWN, which is neither stale nor fresh — the sweep
    holds the card this pass and says nothing on it. `gql` is the read to
    make it through, `linear_ops.gql` when None: the hygiene agent's Triage
    lane reads the same history through its own `ctx.linear` (DRE-8862).
    """
    try:
        return _read_state_history(identifier, gql=gql)
    except Exception as exc:  # noqa: BLE001 — an unreadable history is unknown
        print(f"stale-verdict: could not read {identifier}'s lane history ({exc})",
              file=sys.stderr)
        return None


def hand_built_promotion(name: str, doc: dict | None = None, *,
                         title: str | None = None) -> str | None:
    """What the promotion receipt says for a verdict a PERSON acts on — None
    for the one verdict a run is dispatched at.

    The sweep performs the move for WORKBENCH and OPERATOR exactly as it does
    for FLEET (DRE-3385); what differs is that nothing was dispatched, and the
    card has to say so where the person reads it. The ordinary promotion
    receipt on a hand-built card reads as work an agent has been sent at, and
    whoever's turn it actually is has no way to tell.

    The marks are named because they are applied in the same breath: the reader
    can see exactly which labels the sweep put on — the card's own,
    `card_marks(name, title)`, so a proof card's receipt names `no-code` alone
    (DRE-6225), and a WORKBENCH card's says no mark was applied, because since
    DRE-6227 its verdict declares none.

    So is the lane it lands in, read off the vocabulary — `Hand-work` today,
    never a lane restated here. Since DRE-5322 the promoter writes that same
    destination into the move and into the receipt's header
    (`🧹 Auto-promoted Queued → <destination>:`), so the two always agree; a
    note naming a lane the card was not moved to is what the critic on #703
    refused.
    """
    if is_promotable(name, doc):
        return None
    entry = record(name, doc)
    marked = ", ".join(f"`{m}`" for m in card_marks(name, title, doc))
    return (
        f"routed **{name}** — {entry['means']} {actor(name, doc)}, your turn in "
        f"{destination(name, doc)} — a person builds this; nothing was dispatched."
        + (f" Marked {marked}." if marked else " No mark was applied.")
    )


def refusal_tag(refusal: str | None) -> str | None:
    """The idempotency tag `refusal` is surfaced under, or None if it is not
    one of this module's refusals.

    Every refusal here OPENS with its own tag, so the tag is read off the
    notice rather than inferred by the caller from context. That matters
    because the sweep posts each refusal at most once, keyed on the tag: pair a
    notice with the wrong tag and the two refusals silence each other.
    """
    first = ((refusal or "").splitlines() or [""])[0]
    for tag in (NO_VERDICT_TAG, NOT_FLEET_TAG, STALE_VERDICT_TAG):
        if first.startswith(f"🚨 {tag}:"):
            return tag
    return None


# --------------------------------------------------------------------------- #
# routing a card                                                               #
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class Decision:
    """One routing decision, and what produced it.

    `verdict` is None in exactly two cases, and they are different: an EPIC,
    which is never given a buildability verdict at all, and a JUDGEMENT call,
    which is the one case where a model is worth asking.
    """

    verdict: str | None
    source: str  # "label" | "title" | "declared" | "criteria" | "judgement" | "epic"
    reason: str
    needs_model: bool = False
    plan_questions: tuple = field(default_factory=tuple)


def acceptance_criteria(description: str) -> list:
    """The card's stated exit condition: its checkbox items, fenced code out.

    Fenced blocks are skipped for the same reason the repo-stamp reader skips
    them — a criterion inside a fence is an example of a criterion.
    """
    out: list[str] = []
    fenced = False
    for line in (description or "").splitlines():
        if _FENCE.match(line):
            fenced = not fenced
            continue
        if fenced:
            continue
        match = _CRITERION.match(line)
        if match:
            out.append(match.group("text"))
    return out


def acceptance_section(description: str) -> list | None:
    """The non-blank lines under the card's acceptance heading, or None when it
    has no such heading.

    Blank lines are dropped rather than counted: every card puts one straight
    after the heading, and a refusal that quoted three lines of which the first
    was empty would show two. The section ends at the next heading — `## Not in
    scope` is a different section and quoting it back would say nothing about
    the criteria.
    """
    lines = (description or "").splitlines()
    for i, line in enumerate(lines):
        if not _ACCEPTANCE_HEADING.match(line):
            continue
        out = []
        for nxt in lines[i + 1:]:
            if _ANY_HEADING.match(nxt):
                break
            if nxt.strip():
                out.append(nxt.strip())
        return out
    return None


def _phrase_re(phrase: str) -> re.Pattern:
    """A whole-phrase matcher: internal whitespace is flexible, the edges are
    hard. `sign in` must not fire on `sign-in`, and `log in` must not fire on
    `login` — those two are exactly the static-visual criteria this rule has to
    leave alone."""
    body = re.escape(phrase).replace("\\ ", r"\s+")
    return re.compile(rf"(?<![\w-]){body}(?![\w-])", re.IGNORECASE)


_PHRASE_CACHE: dict = {}


def _matches(text: str, phrases) -> str | None:
    for phrase in phrases:
        pattern = _PHRASE_CACHE.get(phrase)
        if pattern is None:
            pattern = _PHRASE_CACHE[phrase] = _phrase_re(phrase)
        if pattern.search(text):
            return phrase
    return None


def shape_of(comment_bodies) -> str | None:
    """The planning shape stamped on a card, read tolerantly — None when
    nothing has classified it, or when what is stamped cannot be read as one
    shape.

    ONE definition of that read, because `route()` is where epic-ness is
    decided and every caller holding a card's comments owes it the same answer
    (DRE-3038). Two shapes or a word the vocabulary does not carry is a fault
    `planning_shape.fault()` reports to the card's own thread; here it simply
    means nothing has classified this, which is exactly the case the title and
    the children answer.
    """
    import planning_shape

    try:
        return planning_shape.shape_on(comment_bodies or ())
    except Exception:  # noqa: BLE001 — an unreadable stamp is no stamp
        return None


def label_verdict(labels, doc: dict | None = None) -> str | None:
    """Precedence 1. An EXACT lower-cased label match — `no-codegen` is not
    `no-code`."""
    mapping = label_map(doc)
    for label in labels or ():
        hit = mapping.get((label or "").strip().lower())
        if hit:
            return hit
    return None


def title_verdict(title: str, doc: dict | None = None) -> str | None:
    """Precedence 2. Anchored at the start of the title, case-insensitive.
    Never a substring search — see the module docstring."""
    for convention in title_conventions(doc):
        if re.match(convention["pattern"], title or "", re.IGNORECASE):
            return convention["verdict"]
    return None


def declared_verdict(description: str, doc: dict | None = None) -> str | None:
    """Precedence 3 (DRE-9224). A line in the body that declares where the
    card goes — `**Operator step:** …` — read outside fenced code,
    case-insensitively, anchored at the start of its line.

    A fence closes only on the marker that opened it, the way
    `proof_and_demo.observe_after` reads one, so a `~~~` inside a ``` block
    does not end it.
    """
    patterns = [(re.compile(d["pattern"], re.IGNORECASE), d["verdict"])
                for d in declared_lines(doc)]
    if not patterns:
        return None
    fence = None
    for line in (description or "").splitlines():
        marker = _FENCE.match(line)
        if marker:
            if fence is None:
                fence = marker.group(1)
            elif marker.group(1) == fence:
                fence = None
            continue
        if fence is not None:
            continue
        for pattern, verdict in patterns:
            if pattern.match(line):
                return verdict
    return None


def _showable(text: str) -> bool:
    """Is this text fit to put in front of the CEO?

    `planning_escalation` owns that question — the reason this refusal states
    is relayed into the escalation the CEO reads, and its gate refuses
    code-shaped text. Imported late because that module reads `planning_route`,
    which reads this one; late is still one source, and the derivation stays
    where it belongs. An unreadable answer is read as "no", so a quote that
    cannot be vetted is never shown.
    """
    try:
        import planning_escalation

        return not planning_escalation.jargon(text)
    except Exception:  # noqa: BLE001 — cannot vet it, so do not show it
        return False


def _acceptance_evidence(description: str) -> str:
    """What the card actually carries under its acceptance heading, quoted.

    The refusal used to state a fact about the card and show none of it, so on
    2026-09-04 four cards reached the CEO saying "no acceptance criteria" over
    a section holding four or five each. Whoever reads the escalation can now
    tell at once whether the card is truly empty or merely written in a shape
    the reader does not know.

    The quote DEGRADES to a count when it would not survive the escalation
    gate: a card whose acceptance lines name files is common, and quoting one
    would make the whole reason unfit to show — costing the CEO the refusal
    itself, which is the opposite of the point.
    """
    lines = acceptance_section(description)
    if lines is None:
        return "The card has no `## Acceptance` section at all."
    if not lines:
        return "Its `## Acceptance` section is empty."
    shown = lines[:_QUOTED_LINES]
    quoted = "; ".join(f"“{line}”" for line in shown)
    more = " and more" if len(lines) > len(shown) else ""
    evidence = (
        f"Under `## Acceptance` the card reads: {quoted}{more} — none of it in "
        "a shape this reader can read as a criterion."
    )
    if _showable(evidence):
        return evidence
    return (
        f"Its `## Acceptance` section carries {len(lines)} "
        f"{'line' if len(lines) == 1 else 'lines'}, none of them in a shape "
        "this reader can read as a criterion. The text is not quoted here "
        "because it would not be plain English."
    )


def criteria_verdict(description: str, doc: dict | None = None) -> tuple:
    """Precedence 4 (3 until DRE-9224), as `(verdict, reason)`.

    `(None, reason)` means the criteria exist and name neither signal — a
    judgement call, and the only place a model is worth asking.
    """
    criteria = acceptance_criteria(description)
    if not criteria:
        return (
            "NEEDS WORK",
            "the card states no acceptance criteria, so there is no exit "
            "condition to route on. Name what must be true for this card to be "
            "done, as `- [ ]` items. " + _acceptance_evidence(description),
        )
    for key, signal in _signals(doc):
        for criterion in criteria:
            hit = _matches(criterion, signal["phrases"])
            if hit:
                return (
                    signal["verdict"],
                    f"a criterion says {hit!r} — {signal['why']}",
                )
    return (
        None,
        "the acceptance criteria name no rendered outcome a screenshot can "
        "check, so whether an unattended agent can satisfy them is a "
        "judgement call.",
    )


def plan_test(description: str, children_labels, doc: dict | None = None) -> tuple:
    """What an epic's PLAN is missing, or an empty tuple.

    Never a buildability test: "could an agent build this unattended" is
    meaningless for a card the planner owns, and answering it anyway is how a
    routing vocabulary quietly becomes a quality score.
    """
    missing: list[str] = []
    children = list(children_labels or [])
    if not children:
        missing.append(
            "it has no children — a plan is a set of cards, and this is one card"
        )
    for index, labels in enumerate(children, 1):
        lowered = [(l or "").lower() for l in (labels or [])]
        absent = [p for p in _INHERITABLE if not any(l.startswith(p) for l in lowered)]
        if absent:
            missing.append(
                f"child {index} carries no {' and no '.join(repr(p) for p in absent)} "
                "label — a child with nothing inheritable routes nowhere"
            )
    if not acceptance_criteria(description):
        missing.append(
            "it states no acceptance criterion for the set — an epic whose "
            "children each pass and whose whole is untested is a plan nobody "
            "can call finished"
        )
    return tuple(missing)


def route(title, description, labels=(), has_children: bool = False,
          doc: dict | None = None, *, shape: str | None = None) -> Decision:
    """The routing decision for one card, in strict precedence.

    `shape` is the card's planning stamp (DRE-2843) when the caller has read
    one. It is what says whether this is an epic; the title and any children
    answer only for a card nothing has classified. The `agent:planner` label is
    NOT read — it says who owns the card, and reading it as epic-ness sent
    every one-off down the epic branch with no verdict at all (DRE-3038).
    """
    labels = list(labels or [])
    if mid_epic.is_epic(title, has_children, shape):
        return Decision(
            verdict=None,
            source="epic",
            reason=(
                "this is an epic — the planner owns it, so it gets a plan test "
                "(children, inheritable labels, an acceptance criterion for the "
                "set) and never a buildability verdict"
            ),
            needs_model=False,
            plan_questions=tuple((doc or load())["epics"]["plan_test"]),
        )

    hit = label_verdict(labels, doc)
    if hit:
        return Decision(
            verdict=hit,
            source="label",
            reason=(
                "the card carries an explicit role label, which says where it "
                "goes — no judgement, and no model asked"
            ),
        )

    hit = title_verdict(title, doc)
    if hit:
        return Decision(
            verdict=hit,
            source="title",
            reason="the title declares a convention, anchored at its start",
        )

    hit = declared_verdict(description, doc)
    if hit:
        return Decision(
            verdict=hit,
            source="declared",
            reason=(
                "the card's body declares an operator step on a line of its own "
                "— no judgement, and no model asked"
            ),
        )

    verdict, reason = criteria_verdict(description, doc)
    return Decision(
        verdict=verdict,
        source="judgement" if verdict is None else "criteria",
        reason=reason,
        needs_model=verdict is None,
    )


# --------------------------------------------------------------------------- #
# the rendered document                                                        #
# --------------------------------------------------------------------------- #


def _code_span(text: str) -> str:
    """`text` as inline code, which a single backtick cannot hold when the
    text carries one — a declared line's pattern and example both do."""
    return f"`` {text} ``" if "`" in text else f"`{text}`"


def render_markdown(doc: dict | None = None) -> str:
    doc = doc if doc is not None else load()
    out: list[str] = []
    w = out.append
    w("# Routing verdicts")
    w("")
    w("<!-- GENERATED FILE — do not edit. Source: config/routing-verdicts.json.")
    w("     Regenerate with `python3 scripts/routing_verdict.py render`. -->")
    w("")
    w(
        "A verdict is a **routing decision, not a quality score**. It answers "
        "*who builds this, and how* — and every answer sends the card somewhere "
        "different. Framed as a score, a critic drifts toward marking things "
        "good so it looks useful; framed as routing there is no good or bad, "
        "only a wrong destination, which shows up immediately."
    )
    w("")
    w(
        "This document is rendered from the same file the sweep and the write "
        "path read, so it cannot drift from the enforcement. Destinations and "
        "actors are bound to `config/lane-contract.json`: a route whose "
        "destination is not a lane, or whose actor is not a permitted writer of "
        "that lane, fails `python3 scripts/routing_verdict.py check`."
    )
    w("")
    w(
        "The actor is who is **accountable for the card at the destination** — "
        "usually whoever picks it up, and where nobody does, the writer that "
        "performs the move. Being a writer somewhere is not enough: `operator` "
        "is a real writer and is not permitted on `Queued`, which is why "
        "PARKED naming it sent cards to a lane that actor may not write "
        "(DRE-2824)."
    )
    w("")

    w("## The five routes")
    w("")
    w("| Verdict | Means | Destination | Who handles it there | Dispatched? |")
    w("| --- | --- | --- | --- | --- |")
    for entry in _records(doc):
        w(
            f"| **{entry['name']}** | {entry['means']} | {entry['destination']} | "
            f"`{entry['actor']}` | {'yes' if entry['promotable'] else 'no'} |"
        )
    w("")
    for entry in _records(doc):
        marked = (
            "  Marked " + ", ".join(f"`{m}`" for m in entry["marks"]) + "."
            if entry["marks"]
            else ""
        )
        w(f"- **{entry['name']}** — {entry['why']}{marked}")
        if entry.get("revival"):
            w(f"  - **Who takes it back out:** {entry['revival']}")
    w("")

    w("## The rule, and it is mechanical")
    w("")
    w(
        "Route on whether an unattended agent can **satisfy the acceptance "
        "criteria** — not on whether it could write the code. That reads the "
        "card's own stated exit condition instead of guessing from the title."
    )
    w("")
    w("Read in strict precedence:")
    w("")
    for i, step in enumerate(precedence(doc), 1):
        w(f"{i}. {step}")
    w("")

    w("## Title conventions")
    w("")
    w(
        "Anchored at the start of the title, never a substring search. Each one "
        "ships an **adversarial fixture** — a title that mentions the token "
        "without declaring it — and `config_problems()` refuses a convention "
        "that has none, so the mutation test cannot be forgotten. A bare "
        "substring match over prose is what froze five cards for five days "
        "(DRE-2670)."
    )
    w("")
    w("| Verdict | Pattern | Matches | Must NOT match |")
    w("| --- | --- | --- | --- |")
    for convention in title_conventions(doc):
        hostile = "<br>".join(f"`{t}`" for t in convention["adversarial"])
        w(
            f"| {convention['verdict']} | `{convention['pattern']}` | "
            f"`{convention['example']}` | {hostile} |"
        )
    w("")
    for convention in title_conventions(doc):
        w(f"- `{convention['pattern']}` — {convention['means']}")
    w("")

    w("## Lines declared in the body")
    w("")
    w(
        "Read after the role label and the title, and before the acceptance "
        "criteria (DRE-9224). A planner's revision can only rewrite a card's "
        "description, so a line there is where it says the card goes. The line "
        "opens its own line — a list marker and bold markup may precede it — "
        "is matched case-insensitively, sits outside fenced code and carries "
        "text after the colon. `config_problems()` refuses a pattern that is "
        "not anchored, ships no adversarial line, or does not match its own "
        "example."
    )
    w("")
    for declared in declared_lines(doc):
        w(f"### {declared['verdict']} — {_code_span(declared['pattern'])}")
        w("")
        w(declared["means"])
        w("")
        w(f"Matches: {_code_span(declared['example'])}")
        w("")
        w("Must NOT match:")
        w("")
        for hostile in declared["adversarial"]:
            if "\n" in hostile:
                w("- inside fenced code:")
                w("")
                for line in hostile.splitlines():
                    w(f"  {line}")
            else:
                w(f"- {_code_span(hostile)}")
        w("")

    w("## Labels read first")
    w("")
    w("| Label | Verdict |")
    w("| --- | --- |")
    for label, verdict in label_map(doc).items():
        w(f"| `{label}` | {verdict} |")
    w("")
    w(
        "Exact match, lower-cased. `no-codegen` is not `no-code`, and reading it "
        "as one is the same mistake class as a substring blocker match, one "
        "field over."
    )
    w("")

    w("## What the acceptance criteria are read for")
    w("")
    w(
        "Checkbox criteria only, never free prose, matched on whole words. "
        "Signals are tried in the order below. A criterion that can only be "
        "met by watching the change run after it ships is a **proof "
        "observation or a follow-up card, never a reason to hold the build** — "
        "so no criterion routes a card to a person (DRE-6227)."
    )
    w("")
    w(
        "**Every phrase names the real cards that write it (DRE-2831).** The "
        "first version of this rule was written from phrases a card author "
        "imagined, and six of the nine visual ones appear in zero of this "
        "workspace's 1,561 carded issues — so the FLEET half almost never "
        "fired and real UI cards were routed by a model instead. A phrase with "
        "no card behind it now fails "
        "`python3 scripts/routing_verdict.py check`."
    )
    w("")
    for key, signal in _signals(doc):
        w(f"### {key} → {signal['verdict']}")
        w("")
        w(signal["why"])
        w("")
        evidence = signal.get("evidence") or {}
        attested = evidence.get("phrases") or {}
        w("| Phrase | Cards that write it | Read from |")
        w("| --- | --- | --- |")
        for phrase in signal["phrases"]:
            entry = attested.get(phrase) or {}
            examples = ", ".join(entry.get("examples") or ()) or "—"
            w(f"| `{phrase}` | {entry.get('cards', '—')} | {examples} |")
        w("")
        if evidence:
            w(f"Read on {evidence.get('read_on')} across {evidence.get('corpus')}.")
            w("")
            w(evidence.get("note", ""))
            w("")
    w(
        "Criteria that name neither signal are a judgement call — the one place "
        "a model is worth asking. A card with no acceptance criteria at all is "
        "NEEDS WORK: there is no exit condition to route on."
    )
    w("")

    w("## Epics get a different question")
    w("")
    w(
        "\"Could an agent build this unattended\" is meaningless for a card the "
        "planner owns. An epic gets a **plan test**, never a buildability test "
        "and never one of the five routes:"
    )
    w("")
    for question in doc["epics"]["plan_test"]:
        w(f"- {question}")
    w("")
    return "\n".join(out) + "\n"


# --------------------------------------------------------------------------- #
# CLI                                                                          #
# --------------------------------------------------------------------------- #


def stamp_card(identifier: str, name: str, why: str, *,
               title: str | None = None) -> int:
    """Write `name` onto `identifier`: the verdict comment plus the labels the
    card receives (`card_marks`). Returns 0 when it wrote, 1 when it refused.

    The marks depend on the card's title — a proof card never receives a
    person marker (DRE-6225) — so a caller that does not pass `title` has the
    card read here, once, before anything is written: its callers keep calling
    with three arguments.

    THE one write path, and it has two callers: this module's `stamp`
    subcommand, and `proof_and_demo.py`, which stamps the two cards it already
    computed a verdict for (DRE-3039). A second implementation of "post the
    comment and apply the marks" would be two writers of one record, free to
    disagree about the marks.
    """
    import linear_ops

    refusal = stamp_refusal(name, linear_ops.comment_bodies(identifier))
    if refusal is not None:
        print(f"refusing to stamp {identifier}: {refusal}", file=sys.stderr)
        return 1
    if title is None:
        title = (linear_ops.get_issue(identifier) or {}).get("title") or ""
    linear_ops.cmd_comment(identifier, verdict_comment(name, why))
    for label in card_marks(name, title):
        linear_ops.add_label(identifier, label)
    print(
        f"stamped {identifier} {name} → {destination(name)} "
        f"(handled there by {actor(name)})"
    )
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("render")
    sub.add_parser("check")

    classify = sub.add_parser("classify")
    classify.add_argument("--title", default="")
    classify.add_argument("--body-file")
    classify.add_argument("--label", action="append", default=[])
    classify.add_argument("--has-children", action="store_true")
    # What the card is stamped (DRE-2843). The CLI is a caller like any other,
    # and epic-ness is read off the stamp before the title and the children.
    classify.add_argument("--shape", default=None)

    stamp = sub.add_parser("stamp")
    stamp.add_argument("identifier")
    stamp.add_argument("verdict")
    stamp.add_argument("--why", required=True)

    args = parser.parse_args(argv)
    command = args.command or "check"

    if command == "render":
        rendered = render_markdown()
        with open(DOC_PATH, "w", encoding="utf-8") as fh:
            fh.write(rendered)
        print(f"wrote {DOC_PATH} ({len(rendered.splitlines())} lines)")
        return 0

    if command == "check":
        problems = config_problems()
        for problem in problems:
            print(f"  [FAIL] {problem}")
        print(
            f"{len(verdicts())} route(s) checked against the lane contract, "
            f"{len(problems)} problem(s)"
        )
        return 1 if problems else 0

    if command == "classify":
        body = ""
        if args.body_file:
            with open(args.body_file, encoding="utf-8") as fh:
                body = fh.read()
        decision = route(args.title, body, args.label,
                         has_children=args.has_children, shape=args.shape)
        print(json.dumps({
            "verdict": decision.verdict,
            "source": decision.source,
            "reason": decision.reason,
            "needs_model": decision.needs_model,
            "destination": destination(decision.verdict) if decision.verdict else None,
            "actor": actor(decision.verdict) if decision.verdict else None,
            "plan_questions": list(decision.plan_questions),
        }, indent=2))
        return 0

    if command == "stamp":
        return stamp_card(args.identifier, args.verdict, args.why)

    parser.print_usage(sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
