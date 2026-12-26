#!/usr/bin/env python3
"""Hand-planning is an escalation and nothing else (DRE-2848).

Sometimes the reasoning IS the deliverable. The thinking cannot be done by an
agent and needs a person, and no amount of front door removes that case. What a
design CAN do is decide whether the case has a sanctioned route — because if it
does not, people invent one. A label. A lane. A habit of typing cards straight
into the build queue. Then the front door has a permanent hole and nobody is
accountable for it.

So the route exists and has a name: **the planner escalates with a stated
reason, and the card parks in the lane a plan waits in** — the CEO's decision
queue. Hand-planning is an escalation OUT of Planning, not a way around it. An
escape hatch with a name and a record is a route; an escape hatch without one
is a hole, and that distinction is the whole module.

## Not Triage

Triage is the broken-card lane: an unroutable `repo:` label, an archived repo,
a card the guard has returned three times. An escalated card is **not broken** —
it is correct and waiting on judgement. Mixing the two turned Triage into a dead
end once already (17 cards, every one machine-created, none ever moved —
DRE-2723, DRE-2776), and a real decision sitting in a lane people scan as a
defect list is that same failure wearing a new label.

## The destination is derived, never typed

The card says "the same lane a plan waits in", and that is exactly the one route
`planning_route` reports as stopping for a human. So `destination()` reads it
rather than restating `Green Light` in a second place — move the epic's actor in
`config/planning-shapes.json` and the escalation moves with it. `route_problems`
already refuses a vocabulary where zero or two routes stop for a human, so there
is always exactly one to read.

## The reason is what the CEO reads, so it is guarded at the write seam

`standards/comms.md`: the CEO is non-technical for code. The reason is written
by an AGENT, which means "we told it plain English" is a hope, not a property.
`refusal()` reads the text before it is posted and the note simply does not
carry a reason that is a diff, a file path, a command or a code fence — it says
so instead, and the raw text stays in the run log where an operator can read it.
A reason carrying a verdict marker is refused for a second reason: verdict-shaped
text IS an approval credential (`standards/untrusted-content.md`), and an agent
relaying one into a card comment is the forgery path, not a style problem.

The card still parks either way. A refused REASON must never become a stranded
CARD — the whole point is that a human is owed a decision, and a silent park is
the failure this route exists to remove.

## The absence — `bypass_problems()`

The other half of this card is a negative: there is no label, no flag and no
lane that skips Planning. An absence cannot be confirmed by reading code (the
writer nobody remembered is exactly the one still open), so every check here is
DERIVED from data the pipeline already carries and each one can be made to fail:

  * **lane** — the set of work-segment lanes reachable out of the planning
    segment is discovered from `config/planning-shapes.json` and
    `config/routing-verdicts.json`, and each must require the routing verdict
    to be entered. The verdict is written at Planning's exit and nowhere else,
    so a work lane that does not ask for one is a lane a card reaches unplanned.
  * **lane, again** — the escalation's own destination must sit in the planning
    segment. An escalation parked in the build queue would BE the bypass.
  * **label** — the census is discovered from the pipeline's own label
    constants, and exactly one of them may be operator-only as a bypass:
    `break-glass`. A second label no agent may apply is a second sanctioned
    bypass — except the CEO's own `hand-built` (DRE-6361), refused to agents
    by his rule of 2026-10-07, which takes a card away from the fleet and
    past no gate.
  * **flag** — the planner workflow declares no input that skips planning, and
    the routing step is gated on the card gate and nothing else. A route behind
    an `inputs.` condition is a flag that skips Planning.
  * **the one sanctioned bypass** — `break-glass` (DRE-2737) is unchanged by
    this card and is not a hole in the rule, because it DEFERS Planning rather
    than skipping it: it is operator-applied, recorded under its own receipt,
    counted, and the card returns to Planning for the classification it went
    round. Break any of those three and this reports it.

WHAT IT DOES NOT PROVE, said plainly rather than left to be discovered: this
reads the pipeline's own DECLARATIONS — the vocabularies, the labels, the
planner workflow's inputs. It says nothing about the WRITERS that act on them,
which is the other half and is `ready_lane_writers.py`'s (DRE-2859, splitting
DRE-2847 with DRE-2858): that module discovers every writer that can put a card
in a ready-work lane and checks each against the contract, and it reads its
definition of "ready work" from `work_lanes_reachable_from_planning` below so
the two checks cannot end up policing different lanes. Between them a writer
outside this repository is still out of reach — the relay, a Linear automation,
a person dragging a card — and both modules say so. What this module guarantees
is that nothing HERE declares a way past
Planning.

## The card may have moved on (DRE-3654)

`escalate()` posts its note and then re-asserts the move every time, so a crash
between the two writes converges on the retry. On 2026-09-11 that rule parked a
card that was no longer Planning's to park: DRE-3604's classifier could not
reach its model at 18:05:32 PT, a routing verdict was stamped by hand at
18:05:33, the card was moved to In Progress by hand at 18:05:38 and its build
started — and at 18:06:23 the escalation dragged it In Progress → Green Light,
45 seconds after it had left, with a PR on the way. The move never re-read the
lane; it wrote from the state the run began in.

So the lane is read LIVE, once, immediately before both writes, and the card is
parked only if it is still in the segment the escalation is about — the one
`ORIGIN` sits in, read from the lane contract rather than named here — and
carries no routing verdict. A verdict means Planning has already answered, so
the card is past this step whatever lane the board shows it in; the verdict is
read by `routing_verdict`'s own reader, never matched here. A card that has
moved on gets NO state write. It gets one note saying it had moved on and
where to (or a follow-up withdrawing the ask, if the escalation note had landed
before the hand move), and a retry converges on "left alone" the way it
converges on "parked". The read sits before the note as well as the move, so
the first note is the honest one rather than an escalation and a retraction;
the residual window is the comment write itself. The "re-assert every time"
rule stands for the case it was written for: a card still in the segment.

## "Already escalated" means on THIS attempt (DRE-4223)

The note is posted once and the move re-asserted every time, so a retry
converges. "Once" used to be read over the whole comment window, and on
2026-09-18 09:24 PT that moved DRE-2428 Planning → Green Light with nothing
posted: its first escalation (20:42 PT the night before) had carried a reason,
the CEO answered it, the card went back to Planning, a limit death left it
standing, and when the stall watchdog fired again `escalate()` found the old
receipt, printed `already escalated`, skipped the note and ran the move. The
CEO's decision queue held a card with nothing to answer.

Every planning attempt opens with a boundary the card carries — plan.yml
posts `plan_critic.cycle_marker` as its own comment the moment a card is
routed to plan, first attempt and every re-plan alike — so the receipt count
is scoped to the comments AFTER the newest boundary (`_this_attempt`), read
through `plan_critic.CYCLE_PREFIX` and never a copied string. The scope is
the thread's ORDER, which is how `plan_critic.current_cycle` and
`linear_ops.count_comments(since=)` already read it: a receipt whose time cannot be read is still somewhere in
the thread, and "treat it as this attempt's" would be the silent move again.
The two rules resolve one way only — when they disagree, a duplicate question
is the cheap failure and a card in the queue with nothing to answer is not.

## A card back in Planning is on a new attempt (DRE-6490)

Only a card routed to plan gets a boundary. A card the classifier refuses never
does, and on 2026-10-08 that parked DRE-4710 in Green Light twice with nothing
on it: refused at 12:07 (note posted), answered by the CEO, back to Planning,
refused at 12:24 — `already escalated` off the 12:07 note, no note, moved — and
the same again at 18:23. So the attempt opens at the newer of the boundary and
the card's newest return to Planning, read off its lane history
(`linear_ops.lane_history`, `back_in_planning_at`): an entry into the segment
other than the destination, because a move into the destination is this
module's own park. A note older than that return is a spent attempt's and a
fresh one is posted before the move; a note newer than it is this attempt's,
and the move is re-asserted as before. The history is read only when there is
a note to place, and a history or note time that cannot be read counts as a
spent attempt — the same direction as above.

CLI:

    python3 scripts/planning_escalation.py check
    python3 scripts/planning_escalation.py escalate DRE-N --why "…"
    python3 scripts/planning_escalation.py escalate DRE-N --reason-file <path>
    python3 scripts/planning_escalation.py escalate DRE-N --reason-file <path> \
        --execution-file <path>   # no reason written: quote the planner (DRE-5564)
    python3 scripts/planning_escalation.py requeue  DRE-N --reason-file <path>

The last one is DRE-3074's: a classification that never reached a model records
that and stays where it is, instead of asking a human to decide our plumbing.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys
from dataclasses import dataclass
from datetime import UTC, datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import break_glass  # noqa: E402
import check_before_merge  # noqa: E402
import console_escalation  # noqa: E402 — the three lines a park opens with (DRE-3909)
import lane_contract  # noqa: E402
import plan_critic  # noqa: E402 — the attempt boundary is its record (DRE-4223)
import planning_route  # noqa: E402
import planning_shape  # noqa: E402
import routing_verdict  # noqa: E402

_HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(_HERE)
PLAN_WORKFLOW = os.path.join(ROOT, ".github", "workflows", "plan.yml")

# The record this module writes on a card it escalates. Same grammar as
# `planning_route.ROUTE_TAG` and `routing_verdict.VERDICT_TAG`, and
# deliberately neither of them: a note opening with either marker would be read
# back as a stamp the card never earned.
ESCALATION_TAG = "planning-escalation"
ESCALATION_MARK = "🙋"

# The mark a REWRITE park opens with (DRE-4058), and the reason it is not
# `ESCALATION_MARK`: 🙋 is a question the reader can answer where they sit, 📝
# is a card that has to be rewritten before any answer means anything. A reader
# scanning the thread should be able to tell the two apart without reading
# either. ONE definition — `plan_critic` reads it for the note it posts just
# above this park, because a note and the park that follows it opening with
# different icons is exactly the drift the icon was for. The TAG is unchanged
# on purpose: counting is keyed on it (`escalate`), so a second tag here would
# hand the same card a second escalation budget.
REWRITE_MARK = "📝"

# The lane the escalation leaves FROM. Hand-planning is an escalation OUT of
# Planning, so the card has been through Planning by the time it parks — which
# is also the lane `break-glass` repays its skipped classification to, and
# `bypass_problems` binds the two rather than letting them drift apart.
ORIGIN = "Planning"

#: When this process started, which is the default answer to "when did the
#: current planning attempt begin" (`attempt_started_at`, DRE-4124). Captured
#: at import so every read inside one run agrees, and so a verdict posted while
#: this run was working still reads as current.
_PROCESS_STARTED_AT = datetime.now(UTC).isoformat()

# What the note says when the planner stated no reason at all, and when it
# stated one the CEO must not be handed. Named constants because the tests and
# the workflow both read for them, and because a reader of the card deserves the
# same sentence every time.
NO_REASON_STATED = (
    "The planner ended without creating any cards and without stating a reason."
)
NOT_PLAIN_ENGLISH = (
    "The planner's reason was written in technical terms, so it is not repeated "
    "here — it is in the run's own log."
)

# --------------------------------------------------------------------------- #
# the planner's own last words (DRE-5564)                                      #
# --------------------------------------------------------------------------- #
#
# On 2026-10-01 at 7:24 pm PT epic DRE-5490 went to the CEO under
# NO_REASON_STATED, and the sentence was untrue: the planner had said exactly
# why it stopped — "Everything I need next depends on the three exploration
# reports … so I'm waiting on those before drafting the cards." It had started
# helpers in the background and ended its turn, which in a headless run ends
# the run (plan.yml now turns background tasks off). It wrote no reason file,
# because it did not think it was finished, and the run threw its last message
# away. So a no-card run with no reason file is quoted in its own words, read
# off the result record the action already writes, and "no reason" is said
# only when there is nothing to quote.

#: What the note says above the planner's last message when it wrote no reason.
LAST_WORDS_LEAD = (
    "The planner ended without creating any cards and wrote no reason of its "
    "own. Its last message, as it wrote it:"
)
LAST_WORDS_NOT_PLAIN_ENGLISH = (
    "The planner ended without creating any cards and wrote no reason of its "
    "own. Its last message was written in technical terms, so it is not "
    "repeated here — it is in the run's own log."
)
#: What the note says under last words quoted only up to their first
#: technical term (DRE-9715).
LAST_WORDS_REST_HELD = (
    "The rest of its last message was written in technical terms, so it is "
    "not repeated here — it is in the run's own log."
)

#: Where a closing message may be quoted up to: the end of a sentence, or the
#: end of a line.
_LAST_WORDS_BREAK = re.compile(r"[.!?](?=\s)|\n")

# --------------------------------------------------------------------------- #
# the OTHER reason a classification produced nothing (DRE-3074)                #
# --------------------------------------------------------------------------- #
#
# Until this card there was one reason, and it was said for two different facts.
# On 2026-09-03 21:14 three planner runs escalated to the CEO inside twenty
# seconds with "We could not get an answer from the system that reads new
# cards" — and the truth was that the classifier's call was a raw POST to
# `/v1/messages` made with a subscription token, which answers 429 to every
# request whatever the load. Nothing had read a card, nothing could, and the
# CEO was being asked to decide something no human decision would fix.
#
# So the two are separated at the source:
#
#   * the MODEL read the card and could not tell — a judgement, and the CEO's.
#     `escalation_comment` above, unchanged, parking the card in their queue.
#   * the TRANSPORT never reached a model — 429, 401, a 5xx, a CLI that did not
#     run. That is our plumbing, it names itself as such, and it buys ONE more
#     run rather than a place in a human's queue.
#
# The requeue is the run's own failure: `Agent Plan` is on the medic's watch
# list, so a red run IS the retry, and `planning_classify` spends the second
# failure on the escalation above rather than looping.
TRANSPORT_TAG = "planning-classify-transport"
TRANSPORT_MARK = "🔌"

#: How many transport failures a card absorbs before the question does go to a
#: human. One: an infrastructure failure that survives a retry has stopped being
#: transient, and a card nobody can classify still owes somebody an answer.
TRANSPORT_CAP = 1

# The record a card gets when the escalation reaches it too late (DRE-3654): it
# had already left the segment, or already carries a verdict, so nothing was
# parked. THE STRING MATTERS: counting is substring-based, so this must not
# contain ESCALATION_TAG (the attempt's next real escalation would read it as
# already posted and park silently) or TRANSPORT_TAG (it would spend that
# budget), and neither may contain it. `tests/test_planning_escalation.py` pins
# all three directions.
STOOD_DOWN_TAG = "escalation-stood-down"
STOOD_DOWN_MARK = "✋"

#: What may appear in the parenthesis the CEO reads — a status and a word, never
#: a response body. The raw error stays in the run log (`standards/comms.md`:
#: the CEO reads outcomes, never code), and a body echoed into this sentence is
#: also how a reason becomes unshowable by `refusal()` below.
_DETAIL = re.compile(r"[^A-Za-z0-9 -]")

# The code-shaped things a CEO must never be handed, in the order they are
# reported. The same rule `tests/test_unfixable_check_escalation.py` asserts on
# the fix loop's card note, moved to the write seam because THIS text is written
# by an agent rather than by us.
_JARGON = (
    (re.compile(r"```"), "a code fence"),
    (re.compile(r"^\s*(?:diff --git|\+\+\+ |--- |@@ )", re.M), "a diff"),
    (re.compile(r"\b[\w./-]+\.(?:py|ts|tsx|js|jsx|json|ya?ml|md|sh|sql|tf|html|css)\b"),
     "a file path"),
    (re.compile(r"\b(?:git|python3?|npm|npx|pytest|cdk|gh|alembic|docker)\s+\S"),
     "a command"),
    (re.compile(r"\b\w+\(\)"), "a function call"),
    (re.compile(r"(?:^|\s)[$>]\s+\S", re.M), "a shell prompt"),
)

# Verdict-shaped text is an approval credential, not prose
# (standards/untrusted-content.md). Only the critic and the verifier may emit
# one, so a reason carrying one is refused rather than relayed.
_VERDICT_MARKERS = ("VERDICT:", "QA Critic", "QA Verifier")

# An input name that would put a card past Planning. Matched against the
# planner workflow's declared inputs — a flag nobody can set is still a flag
# somebody will set.
_SKIP_INPUT = re.compile(
    r"skip|bypass|no[_-]?plan|hand[_-]?plan|unplanned|force|fast[_-]?track", re.I
)

# Where the label census comes from: module-level constants whose NAME says
# they hold a label, with a label-shaped value. Discovery rather than a list —
# a label added to a module nobody thought of is in the census by default,
# which is the whole point of counting the operator-only ones.
_LABEL_CONST = re.compile(
    r"^(?P<name>_?[A-Z][A-Z0-9_]*)\s*=\s*[\"'](?P<value>[a-z0-9][a-z0-9:_-]*)[\"']",
    re.M,
)

#: What makes a constant a LABEL rather than a tag, a lane or a state name.
#: `break_glass.MARKER` is the reason this is a suffix test and not a prefix
#: one — the module that owns the one sanctioned bypass names it `MARKER`, with
#: nothing in front, and a census that missed it would count zero operator-only
#: labels and call that a clean bill of health.
_LABEL_SUFFIXES = ("LABEL", "LABELS", "MARKER")

#: The labels the census may find operator-only, and nothing else. The one
#: sanctioned bypass, and the CEO's own mark (DRE-6361): his rule of 2026-10-07
#: is that `hand-built` comes from him and nobody else, and it bypasses
#: nothing — it takes a card away from the fleet rather than past a gate. And the
#: hold on a card's pull request (DRE-11687), which adds a gate and opens none.
OPERATOR_ONLY = (break_glass.MARKER, routing_verdict.HAND_BUILT_LABEL,
                 check_before_merge.LABEL)


class EscalationError(RuntimeError):
    """The escalation cannot be composed — the vocabulary it derives its
    destination from is unreadable. Raised rather than defaulted: guessing a
    lane would park a decision somewhere nobody is looking."""


# --------------------------------------------------------------------------- #
# where an escalation goes                                                     #
# --------------------------------------------------------------------------- #


def destination(doc: dict | None = None) -> str:
    """The lane an escalated card parks in — the one a plan waits in.

    Derived from `planning_route`: exactly one route stops for a human, and
    that route's destination IS the CEO's decision queue. `route_problems()`
    already refuses a vocabulary declaring any other number of them, so there
    is always exactly one to read.
    """
    try:
        stopping = [r for r in planning_route.routes(doc) if r.owes_green_light]
    except (planning_shape.ShapeError, planning_shape.UnknownShape) as e:
        raise EscalationError(
            f"the shape vocabulary could not be read, so an escalation has "
            f"nowhere to park: {e}"
        ) from e
    if len(stopping) != 1:
        raise EscalationError(
            "an escalation parks in the lane a plan waits in, and the shape "
            f"vocabulary declares {[r.shape for r in stopping] or 'no'} route(s) "
            "that stop for a human — so there is no such lane to read"
        )
    return stopping[0].destination


# --------------------------------------------------------------------------- #
# what the CEO reads                                                           #
# --------------------------------------------------------------------------- #


def jargon(reason: str | None) -> tuple:
    """The code-shaped things this reason leaks, in the order reported.

    Empty when the text is plain English. Deliberately a LIST of what was
    found, not a boolean: the planner is told what to rewrite, and the operator
    reading the run log can tell a file path from a forged verdict marker.
    """
    text = reason or ""
    found = [what for pattern, what in _JARGON if pattern.search(text)]
    for marker in _VERDICT_MARKERS:
        if marker in text:
            found.append("a verdict marker")
            break
    return tuple(dict.fromkeys(found))


def refusal(reason: str | None) -> str | None:
    """Why this reason must not be put in front of the CEO, or None to post it.

    Refusing the TEXT is never refusing the escalation — see `escalate()`. The
    card still parks; the note simply says the reason was not fit to show.
    """
    if not (reason or "").strip():
        return "no reason was stated"
    leaks = jargon(reason)
    if leaks:
        return (
            "the reason was written in technical terms — it carries "
            + ", ".join(leaks)
            + ". The CEO reads outcomes and risk, never code"
        )
    return None


def final_message(path: str | None) -> str | None:
    """The planner's closing message from its run's execution file, or None.

    The `result` of a run that ended WITHOUT an error is the agent's own last
    message. A run that died carries the provider's error there instead, which
    is not the planner speaking, so it yields nothing — as does a missing or
    unreadable file.

    Never cut (DRE-9715): when the planner wrote no reason, its last words are
    the only explanation the CEO gets, and nobody is left to ask for a shorter
    one. They are posted as a block quote (`_quoted`), every line opened with
    `> `, so none of them opens a line of its own.
    """
    if not path:
        return None
    import execution_result

    record = execution_result.load_execution(path)
    if not record or record.get("is_error") is True:
        return None
    text = record.get("result")
    if not isinstance(text, str) or not text.strip():
        return None
    return text.strip()


def _quoted(text: str) -> str:
    """`text` as a Markdown block quote, blank lines kept inside it."""
    return "\n".join(f"> {line}" if line.strip() else ">"
                     for line in text.splitlines())


def _plain_lead(text: str) -> str:
    """The longest opening of `text`, ended at a sentence or a line, that
    `refusal()` passes — "" when its first sentence already leaks.

    A closing message is carried whole (DRE-9715), so the screen reads all of
    it, and one file path in its last sentence must not withhold the plain
    English before it: when the planner wrote no reason, its last words are
    the only explanation the CEO gets. Read in order and stopped at the first
    opening that leaks, so nothing after a leak is ever shown."""
    plain = ""
    ends = [m.end() for m in _LAST_WORDS_BREAK.finditer(text)]
    for end in ends + [len(text)]:
        opening = text[:end].strip()
        if not opening or opening == plain:
            continue
        if refusal(opening) is not None:
            break
        plain = opening
    return plain


def _why_lines(heading: str, reason: str | None,
               last_words: str | None) -> list[str]:
    """The reason block of a note: the stated reason when there is one that
    may be shown, else the planner's last words (DRE-5564), else the plain
    statement that nothing was said. Every text an agent wrote passes
    `refusal()` before it is shown. Last words that leak are quoted up to the
    first sentence that does, with the rest said to be held back (DRE-9715),
    and withheld whole only when their first sentence leaks."""
    if (reason or "").strip():
        if refusal(reason) is None:
            return [f"{heading} {reason.strip()}", ""]
        return [f"{heading} {NOT_PLAIN_ENGLISH}", ""]
    if (last_words or "").strip():
        if refusal(last_words) is None:
            return [f"{heading} {LAST_WORDS_LEAD}", "",
                    _quoted(last_words.strip()), ""]
        plain = _plain_lead(last_words.strip())
        if plain:
            return [f"{heading} {LAST_WORDS_LEAD}", "", _quoted(plain), "",
                    LAST_WORDS_REST_HELD, ""]
        return [f"{heading} {LAST_WORDS_NOT_PLAIN_ENGLISH}", ""]
    return [f"{heading} {NO_REASON_STATED}", ""]


# --------------------------------------------------------------------------- #
# the three lines a park opens with (DRE-3909)                                 #
# --------------------------------------------------------------------------- #
#
# Every note `escalation_comment` writes carries DRE-3908's Finding, Question
# and Recommendation directly under its opening sentence, so the CEO reads what
# was found, what is asked and what we recommend before the detail. The
# prefixes and the `none given` grammar are `console_escalation`'s and are
# never restated here. Where the lines come from, in precedence: lifted out of
# a reason that declares them; completed from the choices block in hand;
# otherwise completed from the reason's first sentence, the question it asks
# past that sentence or the fixed `SETTLE_QUESTION` (`fallback_question`; the
# rewrite route keeps its fixed one) and the recommendation the reason states
# in its own prose — read the way the Green Light lane reads it — or `none
# given` when it states none.
# The completed question is used only in that last case, so a note never
# carries two asks.

#: The sentence the ordinary note used to close every completed Question line
#: with, whatever was found (retired by DRE-6358 for `fallback_question`). Kept
#: bound for the tests that assert its absence; nothing renders it.
ORDINARY_QUESTION = (
    "Is this something you want to settle yourself, or should we put it back "
    "in the queue as it stands?"
)
#: What a completed Question asks when the reason asks nothing past its first
#: sentence (DRE-10034). It names "the finding above" and never pastes it: the
#: pasted form (DRE-6358) read, on DRE-9936, "Do you want to settle this
#: yourself — This card asks for a decision … — or should we put …".
SETTLE_QUESTION = (
    "Do you want to settle the finding above yourself, or should we put the "
    "card back in the queue as it stands?"
)
#: What the rewrite note asks (DRE-4058).
REWRITE_QUESTION = (
    "Rewrite the card and send it back through, or park it for good?"
)
#: The transport note's lines (DRE-3074): nothing read the card, so the
#: finding and the recommendation are ours to state.
TRANSPORT_FINDING = "the step that reads new cards failed twice to reach its model"
TRANSPORT_QUESTION = "Leave it parked until the classifier is reading cards again?"
TRANSPORT_RECOMMENDATION = "leave it parked"
TRANSPORT_WHY = "nothing has read the card; this is our plumbing, not a judgement"

#: Why a completed Recommendation is `none given`.
NO_RECOMMENDATION = "the run that parked this card stated no recommendation"
#: The why on a Recommendation completed from the reason's own prose: the
#: run recommended it in its own words and gave the line no why of its own.
RECOMMENDED_IN_REASON = "the run that parked this card recommended it in its reason"


def _leaked(name: str) -> str:
    """What stands for a lifted line that is not fit to show."""
    return f"{name} was written in technical terms; it is in the run log"


def _lift(reason: str | None) -> tuple:
    """`(shown, lifted)`: the reason the note shows and the lines it declared.

    `console_escalation.split` lifts the lines and the one accepted block out
    of the prose, and `refusal` reads the prose that remains — exactly as it
    read the whole reason before the lines existed. A reason whose prose is
    refused is never lifted: it is shown, and refused, whole. A reason that is
    nothing but its lines shows its Finding as the reason."""
    if not (reason or "").strip():
        return reason, None
    prose, lifted = console_escalation.split(reason)
    if lifted is None:
        return reason, None
    prose = prose.strip() or lifted.finding
    if refusal(prose) is not None:
        return reason, None
    return prose, lifted


def lifted_choices(reason: str | None) -> dict | None:
    """The `escalation-choices` block `split` lifts out of this reason, or
    None. The last block `choices_problem` accepts — the one `split` reads."""
    _, lifted = _lift(reason)
    if lifted is None or not lifted.choices:
        return None
    import plan_artifact

    for raw in reversed(plan_artifact.fenced_blocks(reason, CHOICES_FENCE)):
        try:
            block = json.loads(raw)
        except ValueError:
            continue
        if choices_problem(block) is None:
            return block
    return None


def _plain_lines(
        esc: console_escalation.Escalation) -> console_escalation.Escalation:
    """The lifted lines with any that leak replaced by `_leaked`. A choice's
    label has already passed `choices_problem`, so only the why is replaced
    on a Recommendation that carries choices."""
    finding, question = esc.finding, esc.question
    recommendation, why = esc.recommendation, esc.why
    if jargon(finding):
        finding = _leaked("Finding")
    if jargon(question):
        question = _leaked("Question")
    if jargon(f"{recommendation or ''}\n{why}"):
        recommendation, why = None, _leaked("Recommendation")
    return console_escalation.Escalation(
        finding, question, recommendation, why, esc.choices, esc.recommended)


def _from_block(block: dict) -> console_escalation.Escalation:
    """The lines a choices block states: its question, its context as the
    Finding, and its recommended choice's label with its why."""
    return console_escalation.Escalation(
        finding=block["context"],
        question=block["question"],
        recommendation=None,
        why=block["why"],
        choices=tuple(console_escalation.Choice(
            c["id"], c["label"], c["effect"], c["outcome"], c.get("preview", ""))
            for c in block["choices"]),
        recommended=block["recommended"],
    )


def _stated_recommendation(shown: str | None) -> str | None:
    """What a plain reason recommends in its own prose — a `Recommendation:`
    line or an "I recommend" sentence — read exactly as the Green Light lane
    reads it (`hygiene_green_light.recommendation`, DRE-6196), or None when it
    recommends nothing or is refused. Imported here, not at the top: the lane
    imports this module."""
    if not (shown or "").strip() or refusal(shown) is not None:
        return None
    import hygiene_green_light

    stated = hygiene_green_light.recommendation(shown)
    return None if stated == hygiene_green_light.NO_RECOMMENDATION else stated


def fallback_question(shown: str) -> str:
    """The Question line when the reason declared none (DRE-6358, DRE-10034).

    The reason's own question: the LAST sentence that ends in `?` and is not
    the reason's first sentence, wherever it sits — the classifier's refusal
    carries its question in its prose, and on DRE-9936 more prose followed it.
    The first sentence is the Finding, so a question there is already on the
    line above and is never asked twice. Flattened onto one line.

    Otherwise `SETTLE_QUESTION`, which points at the Finding rather than
    pasting it in: the Finding line sits directly above it on every note, so
    two parks with different findings still read differently. `shown` is the
    text the reason block shows, never a reason `refusal()` held back.

    Never cut (DRE-9715): on DRE-9695 the part past the cut was the part that
    said what was being asked. The flattening stays — it is what keeps the
    text off a line of its own."""
    flat = console_escalation._flat(shown or "")
    asked = [sentence for sentence in _sentences(flat)[1:]
             if sentence.endswith("?") and not sentence[:1].islower()]
    return asked[-1] if asked else SETTLE_QUESTION


#: The full stops `_sentences` never ends a sentence at (DRE-10034): `e.g.`,
#: `i.e.`, `vs.`, `cf.` and runs of initials (`U.S.`) — the abbreviations that
#: cannot end a sentence, and whose cut can leave a piece starting uppercase
#: ("Beta, or both?") that the lowercase guard would ask. On a cut after one
#: the Question line read "team or the London team own it?". `etc.` and
#: `approx.` are left out: `etc.` often IS a sentence's last word, and joining
#: there glued prose onto the question or swallowed it; mid-clause, the piece
#: after either starts lowercase and the guard refuses it. Initials count only
#: as a run, so "we chose plan A." still ends its sentence.
_ABBREVIATION = re.compile(r"(?:e\.g|i\.e|vs|cf|(?:[a-z]\.)+[a-z])\.", re.I)


def _sentences(flat: str) -> list[str]:
    """`flat` split into sentences at `console_escalation._SENTENCE_END`, with
    a piece that ends in one of `_ABBREVIATION`'s (`e.g.`, `i.e.`, `U.S.` …)
    joined back onto the one after it. A full stop the list does not know still
    cuts; `fallback_question` then refuses the piece that starts mid-clause.
    The Finding line is cut by `console_escalation._whole_first_sentence`,
    which knows no abbreviations — a pre-existing gap this card leaves alone."""
    pieces: list[str] = []
    for piece in console_escalation._SENTENCE_END.split(flat):
        last = (pieces[-1].split() or [""])[-1] if pieces else ""
        last = last.lstrip("([{\"'")
        if _ABBREVIATION.fullmatch(last):
            pieces[-1] = f"{pieces[-1]} {piece}"
        else:
            pieces.append(piece)
    return pieces


def _three_lines(shown: str | None,
                 lifted: console_escalation.Escalation | None,
                 choices: dict | None,
                 transport: bool, rewrite: bool,
                 last_words: str | None) -> str:
    """The three lines for one note, in the precedence above."""
    if lifted is not None:
        esc = _plain_lines(lifted)
    elif choices is not None and refusal(shown) is None:
        esc = _from_block(choices)
    elif transport:
        esc = console_escalation.Escalation(
            TRANSPORT_FINDING, TRANSPORT_QUESTION, TRANSPORT_RECOMMENDATION,
            TRANSPORT_WHY)
    else:
        # The first sentence of what the reason block states — the reason
        # itself, or the sentence that stands for one refused or never written,
        # whole and on one line (DRE-9715). The Question is the one that text
        # asks past its first sentence, else `SETTLE_QUESTION` (DRE-10034),
        # which points at that Finding without pasting it. The Recommendation is
        # the one the reason states in prose, and `none given` only when it
        # states none.
        stated = _why_lines("", shown, last_words)[0].strip()
        recommended = _stated_recommendation(shown)
        esc = console_escalation.Escalation(
            console_escalation._whole_first_sentence(stated),
            REWRITE_QUESTION if rewrite else fallback_question(stated),
            recommended,
            NO_RECOMMENDATION if recommended is None else RECOMMENDED_IN_REASON)
    return console_escalation.render(esc)


# --------------------------------------------------------------------------- #
# whether he has answered on this card before (DRE-6358)                       #
# --------------------------------------------------------------------------- #
#
# On DRE-3879 five different objections reached the CEO reading as one question
# asked five times, and rounds 4 and 5 arrived 4 and 10 minutes after his
# 13:12 PT answer; on 2026-10-08 DRE-6288 was parked back in his queue twice
# within a minute of each answer. So every park's note carries one block under
# its three lines: his earlier signed answer, quoted, on the record and older
# than the question above; or that there is none; or that it could not be
# checked.
#
# It says "on the record" and never "stands". Whether his earlier answer still
# settles the matter is not readable off the thread — a decision-class finding
# can exist precisely because that answer ran into something it did not settle
# — so the block claims only what the thread establishes: he answered, at that
# signed time, in those words; it is on the record; and this note was posted
# after it, so the question above is a later ask and not that answer re-asked.
#
# Its thread is the WHOLE thread, read for it alone (`_prior_answer`): a
# signed answer is often the oldest comment on a busy card, and the
# fifty-newest window `escalate` holds for its attempt count would tell him he
# never answered once it had scrolled away.

#: The second form: the thread holds no answer of his that verifies.
NO_PRIOR_ANSWER = "There is no earlier signed answer from you on this card."
#: The third form's two reasons.
PRIOR_ANSWER_KEY_UNREAD = "the console's key could not be read"
PRIOR_ANSWER_THREAD_UNREAD = "this card's comments could not be read"
#: How much of his words the block quotes.
PRIOR_ANSWER_CUT = 300


def _unchecked_prior_answer(why: str) -> str:
    return f"Whether you answered on this card before could not be checked — {why}."


def _first_line_of_answer(body: str) -> str:
    """The first line of his words: the answer text with the console's
    "Answer from …" or "Comment from …" heading removed
    (`console_receipt.HEADING_LINE`, and the blank line after it), cut to
    one line and defanged — the only words in the note the pipeline did not
    write."""
    import console_receipt
    import sanitize_untrusted

    lines = [line.strip() for line in
             console_receipt.answer_text(body).split("\n")]
    if lines and console_receipt.HEADING_LINE.match(lines[0]):
        lines = lines[1:]
        if lines and not lines[0]:
            lines = lines[1:]
    first = lines[0] if lines else ""
    return sanitize_untrusted.sanitize_line(
        console_escalation._one_line(first, PRIOR_ANSWER_CUT))


def prior_answer_block(comments, viewer, *, card, verifier=None) -> str:
    """The block saying whether the CEO answered on this card before.

    `comments` are `{"body", "createdAt"}` records, oldest first — the card's
    whole thread — read by `spoken_thread.voices`, to which `verifier` is
    forwarded (None builds the process's own, which fetches the key). A
    `ceo-via-console` voice is his answer; an `unchecked` voice with none of
    his after it makes the block say the check could not run; every other
    voice is nobody's answer. `comments=None` is the caller saying the thread
    could not be read. Pure: it reads nothing but what it is handed."""
    if comments is None:
        return _unchecked_prior_answer(PRIOR_ANSWER_THREAD_UNREAD)
    import console_receipt
    import spoken_thread

    answers = []
    unchecked = False
    for voice in spoken_thread.voices(list(comments), viewer, card=card,
                                      verifier=verifier):
        if voice.kind == spoken_thread.CEO_VIA_CONSOLE:
            answers.append(voice)
            unchecked = False
        elif voice.kind == spoken_thread.UNCHECKED:
            unchecked = True
    if unchecked:
        return _unchecked_prior_answer(PRIOR_ANSWER_KEY_UNREAD)
    if not answers:
        return NO_PRIOR_ANSWER
    newest = answers[-1].body
    when = spoken_thread.pacific_label(console_receipt.parse_answer(newest).at)
    words = _first_line_of_answer(newest)
    if len(answers) == 1:
        return (f'Your earlier answer on this card, {when}: "{words}". It is on '
                "the record, and the question above was raised after it; "
                "nothing here asks you to answer it again.")
    return (f"Your earlier answers on this card: {len(answers)}. The newest, "
            f'{when}: "{words}". They are on the record, and the question above '
            "was raised after the newest; nothing here asks you to answer any "
            "of them again.")


def _prior_answer(linear_ops, identifier: str) -> str:
    """The block over the card's whole thread, read here and nowhere else.

    Fails open on the read and never on the park: a thread that cannot be
    read, or a `voices` call that raises over it, is the third form, and the
    card still parks with its question."""
    try:
        thread = linear_ops.comment_timeline(identifier, whole_thread=True)
    except Exception as exc:  # noqa: BLE001 — a read failure must not strand the card
        print(f"{identifier}: could not read the whole thread for an earlier "
              f"answer ({exc})", file=sys.stderr)
        thread = None
    try:
        return prior_answer_block(thread, None, card=identifier)
    except Exception as exc:  # noqa: BLE001 — same rule, over the reader
        print(f"{identifier}: could not read who said what on the thread "
              f"({exc})", file=sys.stderr)
        return prior_answer_block(None, None, card=identifier)


def escalation_comment(identifier: str, reason: str | None,
                       transport: bool = False, rewrite: bool = False,
                       last_words: str | None = None,
                       choices: dict | None = None,
                       prior_answer: str | None = None) -> str:
    """The note that IS the escalation. One card, one of these.

    Written to `standards/comms.md`: purpose in the first sentence, the reason
    in its own block, and exactly one ask as the closing line.

    `transport` is DRE-3074's second arrival at this door, and it changes what
    the note CLAIMS rather than what it does. The sentences below were written
    for hand-planning, where the reasoning is genuinely the deliverable; said
    over a classifier that failed to reach a model twice running they would be
    plainly untrue, and a confident wrong answer is worse than none
    (`standards/console-honesty.md`). The card still parks — an infrastructure
    failure that outlived its retry needs a person — it just parks saying what
    happened.

    `rewrite` is DRE-4058's third arrival, and it is the same lesson a third
    time. The one-off route spent its bound and then asked for a REWRITTEN card
    rather than another answer — until DRE-5376 moved that bound to Triage, so
    no caller in this repository passes the flag today — and
    this wrapper, written for the question case, closed that request with
    "Answer it here and move the card back to be picked up" over the words "it
    is correct and waiting on judgement". Read quickly, that is an instruction
    to do the one thing the bound exists to stop. So the wrapper branches where
    it makes a claim, on the flag the decision already published, rather than
    re-reading the text to guess which kind of park this is.

    `last_words` is the planner's closing message (`final_message`), quoted
    only when no reason was written (DRE-5564).

    The three lines (DRE-3909) sit directly under the opening sentence, above
    the reason block `hygiene_green_light.escalation_reason` reads. `choices`
    is the block `escalate` chose; the lines complete from it when the reason
    declared none, and the block itself is appended by `escalate`, not here.
    A reason that declares the lines has them lifted out of its prose and
    shown once, in this position.

    `prior_answer` is the block `prior_answer_block` composed (DRE-6358),
    placed directly under the three lines and above the reason block, so the
    reason the Green Light lane reads is unchanged by it. `escalate` passes it
    on every park; without it the note is exactly what it was.
    """
    lane = destination()
    shown, lifted = _lift(reason)
    if rewrite:
        opening = (
            f"{REWRITE_MARK} {ESCALATION_TAG}: {identifier} has been sent back "
            "as many times as this route allows, and what it needs now is a "
            "rewrite rather than another answer — the card itself is what has "
            "to change."
        )
    elif transport:
        opening = (
            f"{ESCALATION_MARK} {ESCALATION_TAG}: {identifier} could not be "
            "classified and needs you to look — the step that reads new cards "
            "has now failed twice to reach the model it asks, so nothing has "
            "read this card at all."
        )
    else:
        opening = (
            f"{ESCALATION_MARK} {ESCALATION_TAG}: {identifier} needs a decision "
            "from you before it can be planned — the reasoning itself is the "
            "deliverable here, and that part is not work an agent can do."
        )
    lines = [opening, "",
             _three_lines(shown, lifted, choices, transport, rewrite, last_words),
             ""]
    if prior_answer:
        lines += [prior_answer, ""]
    lines += _why_lines("**Why it needs you:**", shown, last_words)
    if rewrite:
        lines += [
            f"This card is parked in **{lane}** — your decision queue, the "
            "same place a plan waits for you. It is not waiting on an answer: "
            "the questions it could ask have all been asked, and it still is "
            "not something an agent can build as it stands.",
            "",
            "Rewrite it and move the card back to be picked up, or park it if "
            "we should not do this at all.",
        ]
    elif transport:
        lines += [
            f"This card is parked in **{lane}** — your decision queue, the "
            "same place a plan waits for you. There is nothing wrong with the "
            "card and no judgement is being asked of you: something on our "
            "side is down, and it is here so it is not forgotten while we fix "
            "it.",
            "",
            "Move it back to be picked up once we tell you the classifier is "
            "reading cards again.",
        ]
    else:
        lines += [
            f"This card is parked in **{lane}** — your decision queue, the "
            "same place a plan waits for you. It is not broken and it has not "
            "failed anything; it is correct and waiting on judgement.",
            "",
            "Answer it here and move the card back to be picked up, or park it "
            "if we should not do this at all.",
        ]
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# the question as buttons (DRE-6168)                                           #
# --------------------------------------------------------------------------- #
#
# The console shows a card waiting on the CEO with its question, its choices as
# buttons and the recommended one on top, and one click answers it. Until this
# card the choices lived inside sentences — DRE-5260's question read "May we
# add … Or the time alone? I recommend the pair" — so nothing could render them
# without guessing. The planner now writes them as JSON beside its reason, and
# the note carries them as ONE fenced block after the closing ask: the prose a
# Linear reader sees is unchanged, and so is the reason `hygiene_green_light`
# reads. A fenced block, not a hidden comment: Linear rewrites comment markdown
# into its own dialect, and a fence survives that verbatim. The contract the
# console parses is `docs/escalation-choices.md`.

#: The fenced block's info-string — the console parses exactly this.
CHOICES_FENCE = "escalation-choices"

#: The keys a block carries, and no others.
CHOICES_KEYS = ("question", "context", "choices", "recommended", "why")
CHOICE_KEYS = ("id", "label", "effect", "preview", "outcome")
_CHOICE_OPTIONAL = ("preview",)

#: What a click does to the card: back to the build queue, back to Planning, or
#: canceled.
OUTCOMES = ("proceed", "replan", "close")

#: How many buttons a question may offer.
MIN_CHOICES, MAX_CHOICES = 2, 4

_SLUG = re.compile(r"[a-z][a-z0-9-]*")
_CARD_NUMBER = re.compile(r"\b[A-Z]{2,}-\d+\b")


def choices_problem(block) -> str | None:
    """The rule this block breaks, or None when the console may show it.

    One rule, named, so the run log says what the planner got wrong. Every
    word a person reads passes the same plain-words check the reason does.
    """
    if not isinstance(block, dict):
        return "the block is not a JSON object"
    extra = sorted(set(block) - set(CHOICES_KEYS))
    if extra:
        return f"the key {extra[0]!r} is not in the contract"
    for key in ("question", "context", "why"):
        problem = _words_problem(key, block.get(key))
        if problem:
            return problem
    choices = block.get("choices")
    if not isinstance(choices, list) or not (
            MIN_CHOICES <= len(choices) <= MAX_CHOICES):
        has = (f"this one has {len(choices)}" if isinstance(choices, list)
               else "this one has no list of them")
        return f"a block offers {MIN_CHOICES} to {MAX_CHOICES} choices, and {has}"
    seen: list[str] = []
    for n, choice in enumerate(choices, 1):
        if not isinstance(choice, dict):
            return f"choice {n} is not a JSON object"
        extra = sorted(set(choice) - set(CHOICE_KEYS))
        if extra:
            return f"choice {n}'s key {extra[0]!r} is not in the contract"
        ident = choice.get("id")
        if not isinstance(ident, str) or not _SLUG.fullmatch(ident):
            return f"choice {n}'s id {ident!r} is not a slug"
        if ident in seen:
            return f"two choices share the id {ident!r}"
        seen.append(ident)
        for key in ("label", "effect"):
            problem = _words_problem(f"choice {ident!r}'s {key}",
                                     choice.get(key))
            if problem:
                return problem
            if _CARD_NUMBER.search(choice[key]):
                return f"choice {ident!r}'s {key} names a card number"
        if choice.get("outcome") not in OUTCOMES:
            return (f"choice {ident!r}'s outcome {choice.get('outcome')!r} is "
                    f"not one of {', '.join(OUTCOMES)}")
        if "preview" in choice:
            problem = _preview_problem(ident, choice["preview"])
            if problem:
                return problem
    if block.get("recommended") not in seen:
        return (f"recommended names {block.get('recommended')!r}, which is "
                "not one of the choices")
    return None


def _words_problem(what: str, text) -> str | None:
    """Why `text` is not a non-empty, plain-words string, or None."""
    if not isinstance(text, str) or not text.strip():
        return f"the {what} is empty or missing"
    leaks = jargon(text)
    if leaks:
        return f"the {what} carries {', '.join(leaks)}"
    return None


def _preview_problem(ident: str, preview) -> str | None:
    """A preview renders the result, so a time or a product string is fine —
    only a code fence and a verdict marker are refused."""
    if not isinstance(preview, str):
        return f"choice {ident!r}'s preview is not text"
    if "```" in preview:
        return f"choice {ident!r}'s preview carries a code fence"
    if any(marker in preview for marker in _VERDICT_MARKERS):
        return f"choice {ident!r}'s preview carries a verdict marker"
    return None


def _choices_tail(reason: str | None, choices: dict | None) -> str:
    """What follows the note's closing ask: the block, set off by a blank
    line, when there are choices and the reason itself was fit to post —
    otherwise nothing, and the note is exactly the prose. The reason is read
    as the note shows it, with any declared lines and block lifted out
    (DRE-3909), so a block the reason carried is not refused as a code fence."""
    if choices is None or refusal(_lift(reason)[0]) is not None:
        return ""
    return "\n\n" + choices_block(choices)


def choices_block(block: dict) -> str:
    """The block as it is appended to the note: one fenced JSON object."""
    body = json.dumps(block, indent=2, ensure_ascii=False)
    return f"```{CHOICES_FENCE}\n{body}\n```"


def parse_choices(body: str | None) -> dict | None:
    """The last `escalation-choices` block in a comment, or None when it
    carries none or the block is not a JSON object."""
    import plan_artifact

    blocks = plan_artifact.fenced_blocks(body or "", CHOICES_FENCE)
    if not blocks:
        return None
    try:
        block = json.loads(blocks[-1])
    except ValueError:
        return None
    return block if isinstance(block, dict) else None


def _load_choices(path: str | None) -> tuple:
    """`(block, problem)` for the file at `path`: the block when it passes
    `choices_problem`, else None and the rule it breaks — None for both when
    there is no file. One reading, shared by `read_choices` and `screen`."""
    if not path or not os.path.exists(path):
        return None, None
    try:
        with open(path, encoding="utf-8") as fh:
            block = json.load(fh)
    except (OSError, ValueError) as exc:
        return None, f"the file is not JSON ({exc})"
    problem = choices_problem(block)
    return (None, problem) if problem else (block, None)


def read_choices(path: str | None) -> dict | None:
    """The planner's choices from `path`, when they are fit to show.

    A missing file says nothing here. Anything else that cannot be shown is
    logged to the run as one line naming the rule, and nothing about it
    reaches the card. On a screened call (`screen`, DRE-7961) either one sends
    the card to the operator; on any other the escalation goes ahead as prose
    alone.
    """
    block, problem = _load_choices(path)
    if problem:
        print(f"escalation-choices refused: {problem}", file=sys.stderr)
    return block


# --------------------------------------------------------------------------- #
# the screen — a decision for the CEO, or housekeeping (DRE-7961)              #
# --------------------------------------------------------------------------- #
#
# The weekly agent report (DRE-7960) found planner questions in front of the
# CEO with no options at all, and one that said it was not a real question.
# The choices were optional: a missing file posted prose, a refused one posted
# prose, and either way the card parked in Green Light. So a planner question
# that passed a choices file is screened before it is posted. It goes to the
# CEO only when it passes all three rules below; breaking any one makes it
# housekeeping, parked in Triage for the operator the way `park_unread` parks
# a card nothing could read.
#
# The screen runs only where a choices file is asked for — the CLI's
# `--choices-file`, whether or not the file exists — and never on a
# `--transport` or `--rewrite` call. Every other caller of `escalate` passes
# no path and is unchanged. The judgment the code cannot make — is this a real
# business choice — is the planner's, in its brief and the three prompt copies
# that carry the choices paragraph.

#: How many choices a screened question offers. The screen's own limit, inside
#: the console's `MIN_CHOICES` to `MAX_CHOICES`, which stays the contract
#: `choices_problem` holds a block to.
SCREENED_CHOICES = (2, 3)

#: Words an escalation uses to say it is not a decision, matched
#: case-insensitively in the reason and the block's question, context and why.
NOT_A_DECISION_PHRASES = (
    "not a real question",
    "not really a question",
    "not a decision",
    "nothing to decide",
    "nothing for you to decide",
    "housekeeping",
)

#: The three rules, in plain words, as the operator's note names them.
RULE_NO_DECISION = "it names no decision"
RULE_OPTIONS = "it does not offer two or three options"
RULE_SAYS_NOT = "it says it is not a decision"

#: Where housekeeping goes: the operator's queue. A literal, as `UNREAD_LANE`
#: is, so `ready_lane_writers` and `green_light_rows` can read the destination.
HOUSEKEEPING_LANE = "Triage"


def _said_not_a_decision(texts) -> str | None:
    """The first phrase from `NOT_A_DECISION_PHRASES` any of `texts` says."""
    said = " ".join(t for t in texts if isinstance(t, str)).lower()
    return next((p for p in NOT_A_DECISION_PHRASES if p in said), None)


def screen(reason: str | None, path: str | None,
           writer: str = "the planner") -> str | None:
    """The rule this escalation breaks, in plain words, or None when it is a
    decision for the CEO. `path` is the choices file the caller passed;
    `writer` is who wrote it, as the rule names them — the medic screens its
    own question here too (DRE-8592)."""
    if not path or not os.path.exists(path):
        return f"{RULE_NO_DECISION}: {writer} wrote no choices for it"
    block, problem = _load_choices(path)
    if block is None:
        return f"{RULE_NO_DECISION}: its choices could not be shown — {problem}"
    low, high = SCREENED_CHOICES
    if not low <= len(block["choices"]) <= high:
        return f"{RULE_OPTIONS}: it offers {len(block['choices'])}"
    phrase = _said_not_a_decision(
        [reason] + [block.get(key) for key in ("question", "context", "why")])
    if phrase:
        return f"{RULE_SAYS_NOT}: it reads “{phrase}”"
    return None


def screened(reason: str | None, choices_file: str | None,
             transport: bool = False, rewrite: bool = False) -> str | None:
    """`screen`'s answer for a call to `escalate`, or None when the call is
    not screened: it passed no choices file path, or it is a `transport` or
    `rewrite` call. One reading of "which calls are screened", for `escalate`
    and for the CLI that reports where the card went."""
    if choices_file is None or transport or rewrite:
        return None
    return screen(reason, choices_file)


def housekeeping_note(identifier: str, broken: str, reason: str | None,
                      last_words: str | None = None) -> str:
    """The note a screened-out escalation carries, written for the operator.

    It opens with the stall exit's tag, `dedupe_dispatch.STALL_PARK_TAG`, for
    `unread_park_note`'s reason: the plan-gate reads it on the card's newest
    comment and does not re-plan a card entering Triage. The reason is quoted
    as written — the operator reads code — unless it carries a verdict marker,
    which is an approval credential and never relayed."""
    import dedupe_dispatch

    said = (reason or "").strip() or (last_words or "").strip()
    if not said:
        quoted = "The planner stated no reason."
    elif any(marker in said for marker in _VERDICT_MARKERS):
        quoted = ("The planner's reason carries a verdict marker, so it is not "
                  "repeated here — it is in the run's own log.")
    else:
        quoted = "**What the planner wrote:**\n\n" + _quoted(said)
    return (
        f"🧹 {dedupe_dispatch.STALL_PARK_TAG}: {identifier} — the planner's "
        f"question is housekeeping, not a decision: {broken}.\n\n"
        f"Parked in **{HOUSEKEEPING_LANE}** for the operator, not the CEO: a "
        "question goes to the CEO only when it names a decision, offers two or "
        "three options and does not say it is not one.\n\n"
        f"{quoted}\n\n"
        "The way back is to move it to **Planning**, where the relay starts a "
        "fresh plan run."
    )


# --------------------------------------------------------------------------- #
# the transport failure — a requeue, not a park (DRE-3074)                     #
# --------------------------------------------------------------------------- #


def transport_detail(detail: str | None) -> str:
    """The status, made safe to put inside the CEO's sentence.

    A 429 body is JSON and a 401 body sometimes carries a URL; either one echoed
    into the reason would trip `refusal()` and the CEO would be shown nothing at
    all. So only a status and a word survive here — the rest is in the run log,
    which is where an operator reads it.
    """
    cleaned = " ".join(_DETAIL.sub(" ", str(detail or "")).split())[:60]
    return cleaned or "no answer"


def transport_reason(detail: str | None) -> str:
    """What a transport failure says. Plain English, and it names ITSELF as
    plumbing — the whole point of the split is that the reader can tell an
    infrastructure failure from a question about the work."""
    return (
        f"The classifier could not reach its model ({transport_detail(detail)}, "
        "transport), so nothing has read this card yet. That is our own plumbing "
        "failing, not a question about the work."
    )


#: What may stand for the CLI's own ending in a reason (DRE-5975): `transport_detail`'s rule plus the underscore, so
#: `error_max_turns` reads as the CLI wrote it.
_SUBTYPE = re.compile(r"[^A-Za-z0-9_ -]")


def no_answer_reason(subtype: str | None) -> str:
    """What a call that reached the model and came back with no classification says (DRE-5975).

    Not `transport_reason`: the model was reached, and on 2026-10-05 that sentence told the reader the opposite of
    what happened on every card it parked. It names the CLI's ending and says nothing read the card."""
    cleaned = " ".join(_SUBTYPE.sub(" ", str(subtype or "")).split())[:60] or "no answer"
    return (
        f"The classifier's model answered without a classification ({cleaned}), so nothing has read this card yet. "
        "That is our own plumbing failing, not a question about the work."
    )


def transport_comment(identifier: str, reason: str | None) -> str:
    """The receipt a requeued card carries. It is also the COUNTER: the cap on
    how many times this may happen is read back off these comments, so the note
    and the budget are one thing rather than two that can disagree."""
    lines = [
        f"{TRANSPORT_MARK} {TRANSPORT_TAG}: {identifier} was not classified this "
        "run — the step that reads new cards got no classification from its model.",
        "",
    ]
    why = refusal(reason)
    lines += [
        f"**What happened:** {(reason or '').strip()}" if why is None
        else f"**What happened:** {NOT_PLAIN_ENGLISH}",
        "",
        "**What happens next:** this run is failed on purpose so it runs again. "
        "The card has not moved and nothing has been decided about it. If the "
        "next run fails the same way, the card goes to Triage for the operator "
        "(DRE-5975), not to you.",
        "",
        "Nothing is needed from you yet.",
    ]
    return "\n".join(lines)


def requeue(linear_ops, identifier: str, reason: str | None) -> bool:
    """Record the transport failure on the card. True when the note was written.

    Deliberately writes NO state: a requeue is not a park, and a card moved into
    the CEO's queue by our own plumbing is the failure DRE-3074 removes. Posted
    at most once per card, keyed on the tag, exactly as `escalate` is — the count
    is the budget, so a note posted twice would spend it twice.
    """
    already = 0
    try:
        already = linear_ops.count_comments(identifier, TRANSPORT_TAG)
    except Exception as exc:  # noqa: BLE001 — a read failure must not strand the card
        print(f"{identifier}: could not read prior transport failures ({exc})",
              file=sys.stderr)
    if already:
        print(f"{identifier}: already recorded, under {TRANSPORT_TAG}")
        return False
    linear_ops.cmd_comment(identifier, transport_comment(identifier, reason))
    return True


# --------------------------------------------------------------------------- #
# the escalation itself                                                        #
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class Outcome:
    """What `escalate()` did, so a caller can say it in its own words.

    `parked` — the move to the decision queue was written (or re-asserted).
    `posted` — a note was written THIS call: the escalation, or the stand-down.
    `stood_down` — why the card was left where it is, in the words the note
    used, or None when it parked. Exactly one of `parked` / `stood_down` holds.
    """

    parked: bool
    posted: bool
    stood_down: str | None


def in_escalation_segment(name: str, contract: dict | None = None) -> bool:
    """Is this lane in the segment the escalation is about?

    The segment is the one `ORIGIN` sits in, read from the lane contract — no
    lane is named here, so a lane added to or moved out of that segment moves
    this answer with it. A retired board name resolves through the contract's
    aliases first. A lane the contract does not carry is NOT in the segment:
    unknown is never a pass, because the only thing this answer licenses is
    moving a card, and a card nobody can place is left where it is.
    """
    name = lane_contract.aliases(contract).get(name, name)
    try:
        ours = lane_contract.lane(ORIGIN, contract=contract)["segment"]
        return lane_contract.lane(name, contract=contract).get("segment") == ours
    except lane_contract.UnknownLane:
        return False


def attempt_started_at() -> str:
    """When the attempt THIS process is making began, ISO-8601.

    The card's own planning history is not readable from here — Linear's issue
    query carries no lane-entry time — so the honest answer to "when did the
    current planning attempt begin" is the one fact this process can state
    about itself: when it started. A caller that knows better (a workflow that
    can hand over its run's start) passes `attempt_since` explicitly.
    """
    return _PROCESS_STARTED_AT


def _body(record) -> str:
    """One comment's text, whether it arrived as a string or as a
    `{"body", "createdAt"}` record (`linear_ops.comment_timeline`'s shape)."""
    if isinstance(record, dict):
        return record.get("body") or ""
    return record or ""


def _this_attempt(records) -> list:
    """The comments that belong to the card's CURRENT planning attempt.

    Everything after the newest fresh-attempt boundary — the `plan-cycle:`
    record plan.yml posts as its own comment when a card is routed to plan,
    recognised through `plan_critic.CYCLE_PREFIX`. A thread with no boundary
    is one attempt: a card that has never been re-planned keeps the reading it
    always had.

    The scope is POSITIONAL, the same reading `plan_critic.current_cycle` and
    `linear_ops.count_comments(since=)` make: both readers that hand comments
    here (`linear_ops.window_nodes`, `comment_timeline`) order them oldest →
    newest, so the newest boundary's index is the attempt's start and nothing
    has to parse a clock. That is deliberate (DRE-4223): the only thing this
    scope licenses is SKIPPING the question before a move, and a receipt whose
    time cannot be read, treated as this attempt's, is a card moved with
    nothing to answer — the exact failure the scope exists to end. A prefix
    test rather than `plan_critic`'s sole-record shape, because the failure a
    forged boundary can buy here is one duplicate question, never a silent
    move, and a reading that follows the constant is what the tests pin.
    """
    records = list(records or ())
    start = 0
    for i, record in enumerate(records):
        if _body(record).startswith(plan_critic.CYCLE_PREFIX):
            start = i + 1
    return records[start:]


def back_in_planning_at(history, contract: dict | None = None) -> str | None:
    """When the card last came back to be planned, off its lane history, or
    None when the history shows no such move (DRE-6490).

    `history` is `linear_ops.lane_history`'s answer, newest first. The move
    that counts is an entry into the escalation's segment
    (`in_escalation_segment`) other than the destination: a move into the lane
    the card parks in is this module's own move, and the CEO's answer is the
    move OUT of it, back to where the card is planned. That move with no time
    on it answers `""`: the card did come back, at a time nobody can read.
    """
    lane = destination()
    for node in history or ():
        name = ((node or {}).get("toState") or {}).get("name") or ""
        name = lane_contract.aliases(contract).get(name, name)
        if name != lane and in_escalation_segment(name, contract):
            return node.get("createdAt") or ""
    return None


def _asked_this_attempt(linear_ops, identifier: str, records) -> int:
    """How many of this attempt's comments are an escalation note.

    The attempt opens at the newer of two things (DRE-6490). One is the
    `plan-cycle:` boundary (`_this_attempt`, DRE-4223), which only a card
    routed to plan ever gets. The other is the card's newest return to
    Planning (`back_in_planning_at`): on 2026-10-08 DRE-4710 was refused by the
    classifier, answered by the CEO, moved back to Planning and refused again
    — twice — and with no boundary on the thread each refusal after the first
    found the 12:07 note, printed `already escalated` and parked the card with
    nothing on it. A note older than that return is a spent attempt's.

    The history is read only when there is a note to place, so the ordinary
    first park costs no request. A note whose time cannot be read, a return
    to Planning whose time cannot be, or a history that cannot be read at
    all, counts as spent — the same direction DRE-4223 resolves: a duplicate
    question is the cheap failure.
    """
    notes = [r for r in _this_attempt(records) if ESCALATION_TAG in _body(r)]
    if not notes:
        return 0
    try:
        since = back_in_planning_at(linear_ops.lane_history(identifier))
    except Exception as exc:  # noqa: BLE001 — unreadable is never "already asked"
        print(f"{identifier}: could not read where the card has been ({exc}) — "
              "asking again", file=sys.stderr)
        return 0
    if since is None:
        return len(notes)
    if not since:
        # Back in Planning at a time that cannot be read: `_stale` reads an
        # empty attempt as no attempt at all, so it is settled here.
        return 0
    return sum(1 for note in notes if not _stale(note, since))


def _stale(record, attempt_since: str | None) -> bool:
    """Was this comment posted BEFORE the current planning attempt began?

    With no attempt stated, nothing is stale — the two seams that predate
    DRE-4124 keep the reading they have always had. With one stated, a comment
    whose time cannot be read is stale: unknown is never a pass
    (`standards/console-honesty.md` rule 2), and the only thing a fresh verdict
    licenses is leaving a card standing in the lane it is stuck in.
    """
    if not attempt_since:
        return False
    when = record.get("createdAt") if isinstance(record, dict) else None
    try:
        posted = datetime.fromisoformat(str(when).replace("Z", "+00:00"))
        began = datetime.fromisoformat(str(attempt_since).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return True
    return posted < began


def moved_on(issue: dict, comment_bodies, contract: dict | None = None,
             *, attempt_since: str | None = None,
             from_lane: str | None = None) -> str | None:
    """Why this card is past the escalation, or None when it is still ours.

    Two facts, and both are said when both hold: the lane the board shows the
    card in is outside the segment (`in_escalation_segment`), and/or the card
    carries a routing verdict FROM THE CURRENT PLANNING ATTEMPT — read by
    `routing_verdict`'s own reader, never matched here, so a note that merely
    quotes one carries none.

    THE VERDICT USED TO BE READ "whatever lane it is in" (DRE-4124). On
    2026-09-16 23:42 PT that stood DRE-2415 down on a verdict from 09-08 while
    the board plainly showed the card still in Planning, where it had then sat
    for thirty-five days. A verdict is the answer to one planning attempt, and
    an attempt that ended thirty-five days ago is not evidence about this one —
    the card is still here, which is the fact the lane reports and the verdict
    cannot overrule. So the lane is the load-bearing read, and a verdict older
    than `attempt_since` is stale.

    It is still a real fact when it is CURRENT: a verdict stamped since this
    attempt began is this attempt's answer, and a card that has just been
    classified is past this step even if the move has not landed yet — the
    five-second window DRE-3654 was written for. `attempt_since=None` states no
    attempt, and then nothing is stale and the reading is exactly the one the
    two pre-DRE-4124 callers have always had.

    `from_lane` is the one lane outside the segment the caller is moving the
    card FROM (DRE-7178): a card standing there is still the escalation's to
    move, as a card in the segment is. Two callers name one. The Triage
    repair names Triage — a repaired card parked there by the plan critic's
    bound, whose planner found a decision only the CEO can make. The operator
    agent's apply (DRE-8746) names the lane the card waits on a person in.
    Without it Triage, in `off-flow`, reads as moved on, and the question is
    stood down with nothing asked. It excuses that one lane and nothing else:
    a card in any other lane outside the segment is still moved on, and the
    routing-verdict fact below is unchanged.
    """
    lane = ((issue or {}).get("state") or {}).get("name") or ""
    aliases = lane_contract.aliases(contract)
    leaving = aliases.get(from_lane, from_lane) if from_lane else None
    facts: list[str] = []
    if not in_escalation_segment(lane, contract) and (
            leaving is None or aliases.get(lane, lane) != leaving):
        facts.append(f"it is in {lane or 'no lane the board reports'}")
    current = [_body(c) for c in (comment_bodies or ())
               if not _stale(c, attempt_since)]
    verdicts = routing_verdict.verdicts_on(current)
    if verdicts:
        facts.append(
            "it already carries a routing verdict (" + ", ".join(verdicts) + ")"
        )
    return " and ".join(facts) or None


def stood_down_comment(identifier: str, where: str, reason: str | None,
                       withdrawn: bool = False, transport: bool = False,
                       rewrite: bool = False,
                       last_words: str | None = None,
                       from_lane: str | None = None) -> str:
    """The record a card gets when the escalation reached it too late.

    `where` is `moved_on()`'s sentence. `withdrawn` is the crash-between-the-
    writes case with a hand move in the gap: the escalation note is already on
    the card, so this one withdraws the ask instead of leaving a question
    standing over a card someone is building. Same plain-English rule as the
    escalation note — the reason is shown only if `refusal()` lets it through.
    `from_lane` is `escalate`'s: the lane named where `ORIGIN` is, so a
    stand-down from the Triage repair says the card moved on from Triage.
    """
    lane = destination()
    origin = from_lane or ORIGIN
    if withdrawn:
        lines = [
            f"{STOOD_DOWN_MARK} {STOOD_DOWN_TAG}: {identifier} — the ask above "
            f"is withdrawn. Since that note was posted the card has moved on "
            f"from {origin}: {where}. It has been left there and was not moved "
            f"back to **{lane}**.",
            "",
        ]
    else:
        lines = [
            f"{STOOD_DOWN_MARK} {STOOD_DOWN_TAG}: {identifier} was not parked — "
            f"by the time this run went to escalate it, the card had already "
            f"moved on from {origin}: {where}. It has been left there.",
            "",
        ]
    # `rewrite` sits with `transport` rather than with the question: neither one
    # ASKED anything, so "what this run had to ask" over either of them is the
    # same wrong sentence the rewrite park was flagged for (DRE-4058).
    heading = "**What this run had found:**" if (transport or rewrite) else \
        "**What this run had to ask:**"
    lines += _why_lines(heading, reason, last_words)
    lines.append(
        "Nothing is needed from you. A card past this step is being handled by "
        "whoever moved it on, and parking it now would only have dragged it "
        "back out of their hands."
    )
    return "\n".join(lines)


def escalate(linear_ops, identifier: str, reason: str | None,
             transport: bool = False, rewrite: bool = False, *,
             issue: dict | None = None, comments=None,
             attempt_since: str | None = None,
             last_words: str | None = None,
             choices: dict | None = None,
             from_lane: str | None = None,
             choices_file: str | None = None) -> Outcome:
    """Post the escalation and park the card — if the card is still ours.

    `issue` and `comments` let a caller that has ALREADY read the card hand
    over what it read instead of paying for it again (DRE-4124). The reconcile
    sweep was that caller until DRE-5286 moved its stall exit to Triage
    through its own seam: its board read returned every Planning card's lane
    and its comment window inline, and a second per-card read here would put back
    exactly the request DRE-2929 took out — one per card, per sweep, per repo,
    the term that exhausted the workspace quota for seven hours. The state
    write below is guarded on its own live re-read (`linear_ops.cmd_state` →
    `guarded_state_write`), so the move is no less careful; what is traded is
    the freshness of the STAND-DOWN decision, against a snapshot taken seconds
    earlier in the same pass.

    Otherwise the lane is read LIVE first (`fresh=True`, never the command's
    memo — the memo is the state the card was in when the run began, and that
    is the read DRE-3604 was wrong by), and the comments come from
    `comment_timeline` — WITH their `createdAt`, because since DRE-4124 a
    verdict is only a stand-down while it is CURRENT and `_stale` reads a time
    it cannot parse as stale. `comment_bodies` is the same one window with the
    times thrown away, so reading it here made EVERY verdict stale and parked
    cards a fresh verdict had just stood down — the two non-sweep callers
    (`planning_route._cmd_exit`, `_cmd_escalate`) lost DRE-3604/DRE-3654's
    five-second window entirely. Both read the same thread read, so the
    switch costs no extra request inside a pass; outside one it is the same
    read `comment_bodies` would have made. Nothing is written until it has
    been. A card
    that has moved on — out of the segment, or already carrying a verdict —
    gets NO state write and one stand-down note, keyed on its own tag so a
    retry converges on "left alone"; if the escalation note had already
    landed, the stand-down withdraws it. A failed read raises: nothing has
    been written yet, the run goes red, and the retry converges — the same
    shape as the pre-write re-read in `linear_ops.guarded_state_write`.

    For a card still ours the rule is unchanged: the note lands BEFORE the
    move, always — moving the card without the question is a silent park, and
    the CEO sees something appear in their queue with nothing to answer.
    Posted at most once per PLANNING ATTEMPT, keyed on the tag and scoped to
    the comments after the card's newest fresh-attempt boundary
    (`_this_attempt`, DRE-4223) — a retried run must converge rather than turn
    one decision into a thread, and a card re-planned after the CEO answered
    must be asked again rather than parked silently on the answered receipt —
    and the move is re-asserted every time, because the crash this guards
    against is the one between the two writes. The attempt also opens at the
    card's newest return to Planning (`_asked_this_attempt`, DRE-6490), so a
    card the classifier refuses again after the CEO answered — a card that
    never gets a boundary — is asked again too.

    `last_words` is the planner's closing message, shown in either note when
    no reason was written (DRE-5564).

    `choices` is the planner's question as a block the console shows as
    buttons (DRE-6168, `read_choices`). It is appended after the closing ask,
    so the prose above it is exactly what it would be without, and only when
    the reason itself was fit to post. The stand-down note never carries it:
    it asks nothing.

    The block is chosen ONCE (DRE-3909): the one the reason carried and
    `split` lifts out of it when there is one, else `choices`, else none. That
    one block completes the note's three lines and is the one appended, so a
    reason carrying a block and a run passing a choices file never post two.

    The note carries whether the CEO has answered on this card before
    (DRE-6358, `prior_answer_block`), read off the WHOLE thread by its own
    read — never `bodies`, which is the window the attempt count and
    `moved_on` ask about, and never the handed `comments`. The read is made
    only here, on the path that posts a note, so a stand-down and a retry
    whose note is already on the card cost nothing.

    `from_lane` (DRE-7178) is handed to `moved_on` and to the stand-down
    note: a card standing in that lane is still this escalation's to move to
    the destination. `triage_repair.py` passes it, always Triage; every other
    caller passes nothing and reads as before. `operator_agent_apply.py`
    (DRE-8746) passed the lane a card waited on a person in, until DRE-9730
    removed that caller with the Operator Agent's model path.

    `choices_file` is the path the CLI's `--choices-file` names (DRE-7961).
    Passed, it is read as `choices`, and — unless the call is `transport` or
    `rewrite` — the escalation is screened (`screen`) after the stand-down
    check: one that breaks a rule posts no escalation note and makes no write
    to the CEO's queue. It gets one `housekeeping_note`, once per attempt,
    then the move to `HOUSEKEEPING_LANE`, re-asserted every time. A call
    passing no path is never screened.
    """
    if choices_file is not None and choices is None:
        choices = read_choices(choices_file)
    choices = lifted_choices(reason) or choices
    lane = destination()
    handed = comments is not None
    if issue is None:
        issue = linear_ops.get_issue(identifier, fresh=True)
    bodies = list(comments) if handed else linear_ops.comment_timeline(identifier)
    elsewhere = moved_on(
        issue, bodies, attempt_since=attempt_since or attempt_started_at(),
        from_lane=from_lane)

    def _count(tag: str, what: str) -> int:
        """How many of `tag` the card already carries. Counted off the handed
        comments when there are any — same substring test `count_comments`
        makes, for no request."""
        if handed:
            return sum(1 for record in bodies if tag in _body(record))
        try:
            return linear_ops.count_comments(identifier, tag)
        except Exception as exc:  # noqa: BLE001 — a read failure must not strand the card
            print(f"{identifier}: could not read prior {what} ({exc})",
                  file=sys.stderr)
            return 0

    # The escalation count is scoped to THIS attempt (DRE-4223), and it is
    # read off `bodies` on both paths: handed, that is the window the sweep
    # read; otherwise it is `comment_timeline`, the same window
    # `count_comments` would read, already in hand — so the CLI callers get the
    # same scope rather than an unscoped count through a second reader.
    already = sum(
        1 for record in _this_attempt(bodies) if ESCALATION_TAG in _body(record)
    )
    posted = False
    if elsewhere is not None:
        recorded = _count(STOOD_DOWN_TAG, "stand-downs")
        if recorded:
            print(f"{identifier}: already recorded, under {STOOD_DOWN_TAG}")
        else:
            linear_ops.cmd_comment(identifier, stood_down_comment(
                identifier, elsewhere, reason, withdrawn=bool(already),
                transport=transport, rewrite=rewrite, last_words=last_words,
                from_lane=from_lane))
            posted = True
        return Outcome(parked=False, posted=posted, stood_down=elsewhere)
    broken = screened(reason, choices_file, transport, rewrite)
    if broken is not None:
        import dedupe_dispatch

        print(f"{identifier}: screened out — {broken}", file=sys.stderr)
        if any(dedupe_dispatch.STALL_PARK_TAG in _body(r)
               for r in _this_attempt(bodies)):
            print(f"{identifier}: this attempt's park note is already on the "
                  "card — re-asserting the move only")
        else:
            linear_ops.cmd_comment(identifier, housekeeping_note(
                identifier, broken, reason, last_words))
            posted = True
        linear_ops.cmd_state(identifier, HOUSEKEEPING_LANE)
        return Outcome(parked=True, posted=posted, stood_down=None)
    if already:
        # Scoped once more, to the card's newest return to Planning (DRE-6490).
        already = _asked_this_attempt(linear_ops, identifier, bodies)
    if already:
        print(f"{identifier}: already escalated, under {ESCALATION_TAG}")
    else:
        linear_ops.cmd_comment(
            identifier,
            escalation_comment(identifier, reason, transport, rewrite,
                               last_words=last_words, choices=choices,
                               prior_answer=_prior_answer(linear_ops, identifier))
            + _choices_tail(reason, choices))
        posted = True
    linear_ops.cmd_state(identifier, lane)
    return Outcome(parked=True, posted=posted, stood_down=None)


# --------------------------------------------------------------------------- #
# the card nothing could read — Triage, not the CEO (DRE-5975)                 #
# --------------------------------------------------------------------------- #


#: Where a card the classifier could not read after its one retry rests: the operator's queue. A literal, as
#: `reconcile.PARKED_STATE` is, so `ready_lane_writers` and `green_light_rows` can read the destination.
UNREAD_LANE = "Triage"


def unread_park_note(identifier: str, reason: str | None) -> str:
    """The note a card parked unread carries. Written for the operator, whose queue Triage is.

    It opens with the Planning stall exit's tag, `dedupe_dispatch.STALL_PARK_TAG`, because that tag on the card's
    NEWEST comment is what the plan-gate honors (DRE-5277): the relay dispatches a plan run the moment an
    `agent:planner` card enters Triage, and without it a card that cannot be read would be re-planned on the spot and
    fail the same way. Same tag, same reader, same reason as `reconcile.stall_park_note`: no planner and no critic has
    read the card, so it carries no recommendation and there is no decision in it for the CEO."""
    import dedupe_dispatch

    why = (reason or "").strip()
    if not why or refusal(why) is not None:
        why = "the step that reads new cards could not get a classification for it, twice"
    return (
        f"🧹 {dedupe_dispatch.STALL_PARK_TAG}: {identifier} — {why}\n\n"
        f"Parked in **{UNREAD_LANE}**, the operator's queue, and not in front of the CEO: nothing has read this "
        "card, so it carries no recommendation and there is no decision here for him. The way back is to move it "
        "to **Planning**, where the relay starts a fresh plan run."
    )


def park_unread(linear_ops, identifier: str, reason: str | None) -> Outcome:
    """Post the note and park the card in Triage — if the card is still ours (DRE-5975).

    The shape is `escalate`'s, minus the CEO: the lane is read live first and a card that has moved on gets no write;
    the note lands BEFORE the move, because the plan-gate reads the newest comment when the card enters Triage; and it
    is posted once per planning attempt while the move is re-asserted every time, because the crash this guards
    against is the one between the two writes. It never posts `ESCALATION_TAG`, so nothing reaches Green Light."""
    import dedupe_dispatch

    issue = linear_ops.get_issue(identifier, fresh=True)
    bodies = linear_ops.comment_timeline(identifier)
    elsewhere = moved_on(issue, bodies, attempt_since=attempt_started_at())
    if elsewhere is not None:
        print(f"{identifier}: left where it is — {elsewhere}")
        return Outcome(parked=False, posted=False, stood_down=elsewhere)
    posted = False
    if any(dedupe_dispatch.STALL_PARK_TAG in _body(r) for r in _this_attempt(bodies)):
        print(f"{identifier}: this attempt's park note is already on the card — re-asserting the move only")
    else:
        linear_ops.cmd_comment(identifier, unread_park_note(identifier, reason))
        posted = True
    linear_ops.cmd_state(identifier, UNREAD_LANE)
    return Outcome(parked=True, posted=posted, stood_down=None)


# --------------------------------------------------------------------------- #
# the absence: nothing here skips Planning                                     #
# --------------------------------------------------------------------------- #


def label_census(paths=None) -> tuple:
    """Every label the pipeline's own modules declare, discovered not listed.

    A module-level constant whose NAME says it holds a label and whose value is
    label-shaped. Discovery is the point: the check that matters counts how
    many of these are operator-only, and a hand-written list would count only
    the ones somebody remembered.
    """
    sources = paths if paths is not None else sorted(
        glob.glob(os.path.join(_HERE, "*.py"))
    )
    found: list[str] = []
    for path in sources:
        try:
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
        except OSError:
            continue
        for match in _LABEL_CONST.finditer(text):
            if not match.group("name").endswith(_LABEL_SUFFIXES):
                continue
            value = match.group("value")
            if value not in found:
                found.append(value)
    for name in planning_shape.shapes():
        for label in planning_shape.marks(name):
            if label not in found:
                found.append(label)
    for name in routing_verdict.verdicts():
        for label in routing_verdict.marks(name):
            if label not in found:
                found.append(label)
    return tuple(found)


def work_lanes_reachable_from_planning(
    contract: dict | None = None, doc: dict | None = None
) -> tuple:
    """The work-segment lanes the planning segment can send a card to.

    Discovered from the two vocabularies rather than named here: a new shape or
    a new routing verdict pointing at a lane nothing gates is caught without
    anybody remembering to widen a list.

    Public because it is the definition of "a lane the pipeline treats as ready
    work" and `ready_lane_writers.py` (DRE-2859) asks the same question of the
    writers. Two derivations of one set is how the two checks end up policing
    different lanes.
    """
    wanted: list[str] = []
    for route in planning_route.routes(doc):
        wanted.append(route.destination)
    for verdict in routing_verdict.verdicts():
        wanted.append(routing_verdict.destination(verdict))
    out: list[str] = []
    for name in dict.fromkeys(wanted):
        try:
            entry = lane_contract.lane(name, contract=contract)
        except lane_contract.UnknownLane:
            continue  # a destination that is not a live lane is planning_route's finding
        if entry.get("segment") == "work" and name not in out:
            out.append(name)
    return tuple(out)


def workflow_problems(text: str) -> list:
    """Everything in the planner workflow that would let a card skip Planning.

    Two questions: does it declare a flag that means "do not plan this", and is
    the routing step gated on anything other than the card gate. A route behind
    an `inputs.` condition is a flag that skips Planning even when no input is
    named for it.
    """
    problems: list[str] = []
    for name in re.findall(r"^ {6}([a-z][a-z0-9_]*):\s*$", text or "", re.M):
        if _SKIP_INPUT.search(name):
            problems.append(
                f"the planner workflow declares the input {name!r}, which reads "
                "as a way past Planning — hand-planning is an escalation, and "
                "there is no flag that skips the lane"
            )
    # One alternative per kind of body line, never two that admit the same
    # line: `\1  ` already covers deeper indents, and a second branch for them
    # made every failed start backtrack exponentially (DRE-5948).
    match = re.search(
        r"\n( +)- name: [^\n]*\n(?:\1  [^\n]*\n)*?\1  if: ([^\n]*)\n"
        r"(?:\1  [^\n]*\n| *\n)*?[^\n]*planning_route\.py decide",
        text or "",
    )
    if match is None:
        problems.append(
            "no step in the planner workflow routes the card out of Planning — "
            "a card that is never routed is a card that skipped the lane"
        )
    else:
        condition = match.group(2).strip()
        if "inputs." in condition or "label" in condition.lower():
            problems.append(
                f"the routing step is gated on {condition!r} — every card that "
                "passes the card gate is routed, and a condition naming an "
                "input or a label is a flag that skips Planning"
            )
    return problems


def bypass_problems(
    *,
    contract: dict | None = None,
    doc: dict | None = None,
    workflow_text: str | None = None,
    census=None,
) -> list:
    """Everything in this repository that would let a card skip Planning.

    An empty list is the claim this card makes. Every entry names the thing it
    found and why it is a bypass — see the module header for what this does and
    does not reach.
    """
    problems = list(planning_route.route_problems(doc))

    # The escalation itself is a route OUT of Planning, so both ends have to be
    # in the planning segment. One in the build queue would BE the bypass.
    try:
        lane_contract.lane(ORIGIN, contract=contract)
    except lane_contract.UnknownLane as e:
        problems.append(
            f"an escalation leaves from {ORIGIN!r}, which is not a live lane: {e}"
        )
    try:
        parked = destination(doc)
        entry = lane_contract.lane(parked, contract=contract)
        if entry.get("segment") != "planning":
            problems.append(
                f"an escalation would park in {parked!r}, which is in the "
                f"{entry.get('segment')!r} segment — a decision parked in the "
                "build queue is picked up rather than decided on, which is the "
                "bypass this card closes"
            )
    except (EscalationError, lane_contract.UnknownLane) as e:
        problems.append(str(e))

    # The lane half: the routing verdict is written at Planning's exit and
    # nowhere else, so a work lane that does not require one can be entered by
    # a card that was never planned.
    for name in work_lanes_reachable_from_planning(contract, doc):
        clauses = lane_contract.lane(name, contract=contract)["clauses"]
        stated = " ".join(
            (clauses.get(kind) or {}).get("text") or "" for kind in ("entrance", "evidence")
        )
        if "verdict" not in stated.lower():
            problems.append(
                f"the lane {name!r} can be reached out of the planning segment "
                "and its entrance asks for no routing verdict — the verdict is "
                "what Planning's exit writes, so a lane that does not require "
                "one is a lane that skips Planning"
            )

    # The label half: exactly one label may be operator-only BECAUSE it is a
    # bypass, and it is the one sanctioned bypass. The CEO's own mark is the
    # another (DRE-6361): it takes a card away from the fleet, past no gate. The
    # hold on a card's pull request is the last (DRE-11687): it adds a gate.
    try:
        import linear_ops

        operator_only = [
            label for label in (census if census is not None else label_census())
            if linear_ops.agent_label_refusal(label) is not None
        ]
    except Exception as e:  # noqa: BLE001 — an unreadable seam is a problem, not a crash
        problems.append(
            f"the label write seam could not be read, so no label can be "
            f"checked against it: {e}"
        )
        operator_only = None
    if operator_only is not None and sorted(operator_only) != sorted(OPERATOR_ONLY):
        problems.append(
            "exactly one label may be operator-only as a bypass — the one "
            f"sanctioned bypass, {break_glass.MARKER!r} — beside the CEO's own "
            f"mark, {routing_verdict.HAND_BUILT_LABEL!r}, and the hold on a card's "
            f"pull request, {check_before_merge.LABEL!r}. These are: "
            f"{', '.join(operator_only) or 'none'}. A second label no agent may "
            "apply is a second way past the front door, with nobody accountable "
            "for it"
        )

    # The one sanctioned bypass, unchanged by this card: recorded, counted, and
    # it still owes the classification it skipped.
    if break_glass.REVIEW_STATE != ORIGIN:
        problems.append(
            f"{break_glass.MARKER!r} returns a bypassed card to "
            f"{break_glass.REVIEW_STATE!r}, not to {ORIGIN!r} — the one "
            "sanctioned bypass is only a deferral while the card still comes "
            "back for the classification it skipped. Sent anywhere else it "
            "becomes a skip"
        )
    if not (break_glass.RECEIPT_LABEL or "").strip():
        problems.append(
            f"{break_glass.MARKER!r} writes no receipt, so nothing recorded the "
            "bypass — an escape hatch with a name and a record is a route, one "
            "without them is a hole"
        )

    # The flag half.
    text = workflow_text
    if text is None:
        try:
            with open(PLAN_WORKFLOW, encoding="utf-8") as fh:
                text = fh.read()
        except OSError as e:
            problems.append(f"the planner workflow could not be read: {e}")
            text = None
    if text is not None:
        problems.extend(workflow_problems(text))
    return problems


# --------------------------------------------------------------------------- #
# CLI                                                                          #
# --------------------------------------------------------------------------- #


def _read_reason(args) -> str | None:
    if args.why is not None:
        return args.why
    if not args.reason_file:
        return None
    try:
        with open(args.reason_file, encoding="utf-8") as fh:
            return fh.read()
    except OSError as exc:
        # Reported, never fatal: a card whose reason file went missing still
        # needs a human, and a stranded card is the failure this route removes.
        print(f"could not read {args.reason_file}: {exc}", file=sys.stderr)
        return None


def _cmd_requeue(args) -> int:
    import linear_ops

    reason = _read_reason(args)
    why = refusal(reason)
    if why is not None:
        print(f"the stated reason is not fit for the card: {why}", file=sys.stderr)
        print(f"--- the classifier wrote ---\n{reason}", file=sys.stderr)
    requeue(linear_ops, args.identifier, reason)
    print(f"{args.identifier} stays in {ORIGIN} — recorded under {TRANSPORT_TAG}")
    return 0


def _cmd_escalate(args) -> int:
    import linear_ops

    reason = _read_reason(args)
    why = refusal(reason)
    if why is not None:
        # The raw text goes to the run log and nowhere near the card.
        print(f"the stated reason is not fit for the card: {why}", file=sys.stderr)
        print(f"--- the planner wrote ---\n{reason}", file=sys.stderr)
    # DRE-5564: a planner that wrote no reason is quoted in its own words.
    last_words = None
    if not (reason or "").strip():
        last_words = final_message(args.execution_file)
        # The cause only, never the text: a clean run's closing message can
        # quote whatever the planner read, which is why execution_result keeps
        # it out of the job log. It stays in the run's scrubbed working log.
        if last_words is not None and refusal(last_words) is not None:
            print("the planner's last message is not fit for the card: "
                  f"{refusal(last_words)}", file=sys.stderr)
    outcome = escalate(linear_ops, args.identifier, reason, args.transport,
                       args.rewrite, last_words=last_words,
                       choices_file=args.choices_file)
    broken = screened(reason, args.choices_file, args.transport, args.rewrite)
    if outcome.parked and broken is not None:
        print(f"{args.identifier} is housekeeping, not a decision — parked in "
              f"{HOUSEKEEPING_LANE} for the operator: {broken}")
    elif outcome.parked:
        print(f"{args.identifier} escalated out of {ORIGIN} → {destination()}")
    else:
        print(
            f"{args.identifier} left where it is — by the time this run went to "
            f"escalate it, the card had moved on from {ORIGIN}: {outcome.stood_down}"
        )
    return 0


def _cmd_park_unread(args) -> int:
    import linear_ops

    reason = _read_reason(args)
    outcome = park_unread(linear_ops, args.identifier, reason)
    if outcome.parked:
        print(f"{args.identifier} could not be read — parked in {UNREAD_LANE} for the operator, not the CEO")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("check")

    # DRE-5975: a card the classifier could not read after its one retry. Triage, never the CEO's queue.
    unread = sub.add_parser("park-unread")
    unread.add_argument("identifier")
    unread.add_argument("--why", default=None)
    unread.add_argument("--reason-file", dest="reason_file", default=None)

    esc = sub.add_parser("escalate")
    esc.add_argument("identifier")
    esc.add_argument("--why", default=None)
    esc.add_argument("--reason-file", dest="reason_file", default=None)
    # DRE-3074: the same park, said honestly. A transport failure that outlived
    # its one retry still needs a person, and telling that person the reasoning
    # is the deliverable would be a confident wrong answer.
    esc.add_argument("--transport", action="store_true")
    # DRE-4058: the same park again, said honestly again. The one-off route's
    # bound asks for a rewritten CARD, and the note that parks it must not close
    # by telling the reader to answer it and move it back — that is the round
    # trip the bound was added to end. Passed by the step that already knows,
    # off `plan_critic`'s published action, never guessed from the reason text.
    esc.add_argument("--rewrite", action="store_true")
    # DRE-5564: the planner run's execution file. When no reason was written
    # its closing message is the reason, quoted rather than called "none".
    esc.add_argument("--execution-file", dest="execution_file", default=None)
    # DRE-6168: the planner's question as JSON, beside its reason. Valid, it is
    # appended as a fenced block the console shows as buttons. DRE-7961: a
    # call that passes it is screened, so a missing or refused file, a count
    # other than 2 or 3, or a reason saying it is not a decision parks the
    # card in Triage for the operator. A route that passes none is unscreened.
    esc.add_argument("--choices-file", dest="choices_file", default=None)

    req = sub.add_parser("requeue")
    req.add_argument("identifier")
    req.add_argument("--why", default=None)
    req.add_argument("--reason-file", dest="reason_file", default=None)

    args = parser.parse_args(argv)
    command = args.command or "check"

    if command == "check":
        problems = bypass_problems()
        for problem in problems:
            print(f"  [FAIL] {problem}")
        print(
            f"{len(label_census())} label(s) and the planner workflow checked "
            f"for a way past {ORIGIN}, {len(problems)} problem(s)"
        )
        return 1 if problems else 0

    if command == "escalate":
        return _cmd_escalate(args)

    if command == "requeue":
        return _cmd_requeue(args)

    if command == "park-unread":
        return _cmd_park_unread(args)

    parser.print_usage(sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
