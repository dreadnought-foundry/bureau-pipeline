#!/usr/bin/env python3
"""The automatic epic start's decision, as one pure function (DRE-9950).

The automatic epic start (DRE-9942) asks, for an epic waiting in Green Light,
whether it would start, wait for room, or stay with the CEO — and which of
five conditions decided it. The sweep's shadow (DRE-9951) and the replay
(DRE-9952) both ask it here, so they cannot answer one epic two ways.

This module reads nothing live and moves nothing. It imports no Linear client
and makes no request: each caller gathers the `Inputs` for its own moment and
hands them in.

## The decision

`decide(inputs) -> Decision(answer, condition, name, reason)`. The conditions
are asked in this order, and the first that fails decides:

  1. `critics-passed` — `plan_critic.pre_passed(comments)` (the newest
     `stage=pre` record) and `plan_critic.post_release(comments, identifier)`
     answering `POST_RELEASED` (the newest `stage=post` round on the current
     planning attempt). Fails → `ceo`.
  2. `live-mandate` — the epic sits under one initiative (`epic_initiative`)
     and that initiative has a live mandate (`mandate.live`). Fails → `ceo`.
  3. `fits-mandate` — the counted children are no more than the mandate's
     `cards_per_epic` and every `repo:` label is one of its `repos` (fails →
     `ceo`); then the initiative has a slot (`epic_cap.room_for`, fails →
     `queue`).
  4. `no-kept-act` — neither the epic nor a counted child names a kept act the
     mandate's `kept_acts` does not list, and the plan declares no step for
     the owner. Fails → `ceo`.
  5. `admission-room` — `admission.room` has room. Fails → `queue`.

All five hold → `start`, condition `0`, name `all-five`. The counted children
are the epic's children not Canceled or Duplicate; the repos are the `repo:`
labels of the epic and those children.

## The kept acts condition 4 reads

For the epic and each counted child, from its title and description:
`operator_rules.rule_outcome`, where a `ceo` outcome names its `act` — one of
`operator_rules.KEPT_ACTS`, or `destructive-go`, which is not a `ceo_acts` id,
so no mandate can list it and it always fails. A `studio` outcome, or none,
names no act. Then the card's `**Kept act:**` line
(`plan_ceo_steps.declared`, key `plan_ceo_steps.KEPT_ACT`) names the first
word of its text, and an id outside `KEPT_ACTS` fails as well.

## The owner's steps condition 4 reads

The same cards are read for a step the plan declares for the owner, the way
the plan check reads one (`owner_step`). No mandate lists one away. It is any
of: a `**CEO sign-in:**` or `**Acts on production:**` line, or a
`**Kept act:**` line `kept_act` did not clear; a `Step that needs the CEO:`
paragraph, on a card or in the epic's thread; a child that is an operator card
or carries a person's row (`plan_ceo_steps.steps`); a `machine-steps` block on
a child, whose rows run by themselves after the merge. The labels are the plan
check's own (`plan_ceo_steps.DECLARED`, `plan_held_repo.OPENER`), matched more
loosely than the plan check matches them: in a title, anywhere in a line, with
a dash for the colon, inside fenced code too. A plan or a child with no text
is asked about: in doubt, the plan stays with the CEO. The reason names the
card and the kind of step, never the card's own words.

## The comment records condition 1 reads

`Inputs.comments` is the epic's whole thread as `{"body",
"authored_by_pipeline", "created_at"}` records, oldest first —
`comment_records(nodes, me)` builds them. Never plain strings:
`plan_critic.trusted_bodies` trusts every plain string, so a critic marker
anyone posted would pass condition 1. `Inputs` refuses them.

## The line

`shadow_line(identifier, decision)` opens with `TAG` and reads one of:

    auto-start: DRE-N would start — all five hold: <reason>
    auto-start: DRE-N would wait (queued) — condition <k> <name>: <reason>
    auto-start: DRE-N would wait (left for the CEO) — condition <k> <name>: <reason>

With the switch live (DRE-10076), `live_line(identifier, decision)` composes
the sweep's own line for a decision it acted on, in the same shape:

    auto-start: DRE-N started — all five hold: <reason>
    auto-start: DRE-N waits (queued) — condition <k> <name>: <reason>
    auto-start: DRE-N waits (left for the CEO) — condition <k> <name>: <reason>

`at_cap(cap)` is the decision the sweep puts in place of a `start` when the
fleet is already at its cap: the floor it never passes, whatever a read got
wrong.

## A confirmed P0 or P1 bug skips the limits (DRE-10068)

The caller hands in `Inputs.bug_level`, the epic's confirmed level, and the
initiative and mandate the bug sits under — its project's standing Bugs and
defects initiative (`bug_initiative`). This module reads no level itself.
When `bug_level.skips(inputs.bug_level)` holds (P0, P1), conditions 1, 2 and
4 are asked as for any epic, and 3 and 5 — the cards per epic, the repos,
the initiative's slot, and the admission room — are not. All three holding
answers `start`, condition `0`, name `BUG_SKIP`, with a reason naming in
numbers the slot and the admission count it did not wait for. Every other
epic, a P2 to P5 bug among them, is decided by all five. Its lines:

    auto-start: DRE-N would start — confirmed bug, limits skipped: <reason>
    auto-start: DRE-N started — confirmed bug, limits skipped: <reason>

`kept_act_named` is condition 4's test for one card, public so the sweep's
single bug cards (DRE-10069) ask the same question; `kept_act` is the same
test handing back the act it found beside that sentence.
"""

from __future__ import annotations

import os
import re
import sys
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import admission  # noqa: E402
import bug_level  # noqa: E402 — `skips`, the levels that skip the limits
import epic_cap  # noqa: E402
import epic_initiative  # noqa: E402
import mandate  # noqa: E402
import operator_rules  # noqa: E402
import plan_ceo_steps  # noqa: E402
import plan_critic  # noqa: E402
import plan_held_repo  # noqa: E402
import plan_machine_steps  # noqa: E402

#: Opens every line `shadow_line` prints. `config/proof-reach.json` declares
#: the tag against this constant (DRE-9951).
TAG = "auto-start:"

START = "start"
QUEUE = "queue"
CEO = "ceo"
ANSWERS = (START, QUEUE, CEO)

#: Each condition's name, by its number. `0` is all five holding.
NAMES = {
    0: "all-five",
    1: "critics-passed",
    2: "live-mandate",
    3: "fits-mandate",
    4: "no-kept-act",
    5: "admission-room",
}

#: The name of a `start` that skipped conditions 3 and 5: a confirmed P0 or
#: P1 bug (DRE-10068). Not in `NAMES`: it is no condition.
BUG_SKIP = "bug-skips-limits"

#: A child in one of these states is not counted: not toward the cards, the
#: repos, or the kept acts.
NOT_COUNTED = ("Canceled", "Duplicate")

REPO_PREFIX = "repo:"

_WAIT = {QUEUE: "would wait (queued)", CEO: "would wait (left for the CEO)"}
_LIVE_WAIT = {QUEUE: "waits (queued)", CEO: "waits (left for the CEO)"}


@dataclass(frozen=True)
class Child:
    """One child of the epic, as the decision reads it."""
    identifier: str
    title: str
    description: str
    labels: tuple
    state: str


@dataclass(frozen=True)
class Inputs:
    """Everything `decide` reads, gathered by the caller for its moment."""
    identifier: str
    title: str
    description: str
    labels: tuple
    children: tuple
    comments: list  # `comment_records` rows, oldest first — never plain strings
    initiative: object  # `epic_initiative.Initiative` or `NoInitiative`
    mandate: object  # `mandate.Mandate` or `NoMandate`
    #: `epic_cap.split` over the LIVE mandates, this initiative's among them:
    #: a split built without it reads "has no live mandate" at condition 3,
    #: one condition after condition 2 found it.
    split: epic_cap.Split
    count: admission.Count
    cap: int
    #: The epic's confirmed bug level, set by the caller (`bug_level.
    #: confirmed_level`), or None for an epic that is no bug or unconfirmed.
    bug_level: str | None = None

    def __post_init__(self):
        for entry in self.comments or ():
            if not isinstance(entry, dict):
                raise TypeError(
                    "Inputs.comments must be comment_records rows, never plain "
                    "strings: plan_critic.trusted_bodies trusts every plain string")


@dataclass(frozen=True)
class Decision:
    """What `decide` answers: `answer` is `start`, `queue` or `ceo`;
    `condition` the number that decided (`0` when all five hold); `name` its
    name; `reason` why, in words."""
    answer: str
    condition: int
    name: str
    reason: str


# --------------------------------------------------------------------------- #
# the comment records                                                          #
# --------------------------------------------------------------------------- #

def _when(node: dict) -> datetime:
    stamp = str((node or {}).get("createdAt") or "")
    try:
        when = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return datetime.min.replace(tzinfo=timezone.utc)
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


#: Not `linear_ops.comment_records`, which reads a card by its identifier: this
#: one builds the same three-key record from nodes already read, because this
#: module may not import the Linear client.
def comment_records(nodes, me: str | None) -> list[dict]:
    """The epic's thread as the records condition 1 reads, oldest first.

    `nodes` are the comment nodes `door_reads.linear_cards(...,
    comments="all")` returns (`body createdAt user { id }`, newest first);
    `me` is `linear_ops.viewer_id()`, read once by the caller. A record is the
    pipeline's only when its node's `user.id` is `me`: a comment with no user
    is nobody's, and with no viewer named no comment is. Sorted by
    `createdAt`, because `plan_critic.parse_markers` reads its last row as the
    newest."""
    ordered = sorted(reversed(list(nodes or [])), key=_when)
    return [{
        "body": (node or {}).get("body") or "",
        "authored_by_pipeline": bool(me) and (((node or {}).get("user") or {}).get("id") == me),
        "created_at": (node or {}).get("createdAt") or None,
    } for node in ordered]


# --------------------------------------------------------------------------- #
# the five conditions                                                          #
# --------------------------------------------------------------------------- #

def _decided(answer: str, condition: int, reason: str) -> Decision:
    return Decision(answer, condition, NAMES[condition], reason)


def _critics(inputs: Inputs) -> Decision | None:
    if not plan_critic.pre_passed(inputs.comments):
        word = plan_critic.pre_word(inputs.comments)
        said = f"is {word}" if word else "is missing"
        return _decided(CEO, 1, f"the first critic's newest record {said}")
    state, detail = plan_critic.post_release(inputs.comments, inputs.identifier)
    if state != plan_critic.POST_RELEASED:
        words = f" — {detail}" if detail else ""
        return _decided(CEO, 1, f"the second critic has not released the plan "
                                f"({state}){words}")
    return None


def _live_mandate(inputs: Inputs) -> Decision | None:
    initiative = inputs.initiative
    if not isinstance(initiative, epic_initiative.Initiative):
        reason = getattr(initiative, "reason", "") or "not read"
        return _decided(CEO, 2, f"no initiative — {reason}")
    found = inputs.mandate
    if not isinstance(found, mandate.Mandate):
        reason = getattr(found, "reason", "") or mandate.NO_COMMENT
        return _decided(CEO, 2, f"{initiative.name} has no live mandate — {reason}")
    if found.initiative != initiative.name:
        return _decided(CEO, 2, f"{initiative.name} has no live mandate — {mandate.ANOTHER}")
    return None


def _counted(inputs: Inputs) -> list[Child]:
    return [c for c in inputs.children or () if c.state not in NOT_COUNTED]


def _repos(labels) -> list[str]:
    """The repos the `repo:` labels name, lowercased like the repo-map keys a
    mandate's `repos` holds. The prefix is matched whatever its case: a
    `Repo:` label read as no label would pass an outside repo."""
    return [str(label)[len(REPO_PREFIX):].strip().lower() for label in labels or ()
            if str(label).lower().startswith(REPO_PREFIX)]


def _fits(inputs: Inputs, counted: list[Child]) -> Decision | None:
    the_mandate = inputs.mandate
    name = inputs.initiative.name
    if len(counted) > the_mandate.cards_per_epic:
        return _decided(CEO, 3, f"{len(counted)} cards counted; {name}'s mandate "
                                f"allows {the_mandate.cards_per_epic} per epic")
    repos = list(dict.fromkeys(
        _repos(inputs.labels) + [r for c in counted for r in _repos(c.labels)]))
    outside = [r for r in repos if r not in the_mandate.repos]
    if outside:
        return _decided(CEO, 3, f"repo {', '.join(outside)} is outside {name}'s "
                                f"mandate ({', '.join(the_mandate.repos)})")
    ok, why = epic_cap.room_for(name, inputs.split)
    if not ok:
        return _decided(QUEUE, 3, f"no slot for {name} — {why}")
    return None


def kept_act(identifier: str, title: str, description: str, allowed=(),
             rules=None) -> tuple[str | None, str | None]:
    """`(act, why)` when this card names a kept act outside `allowed`, else
    `(None, None)` — condition 4's test for one card. `act` is the id the
    card names, handed back as is: an id in `operator_rules.KEPT_ACTS`,
    `operator_rules.DESTRUCTIVE_GO`, or what a `**Kept act:**` line names
    that is not a kept act. `why` is `kept_act_named`'s sentence; it names the
    card and the act, and repeats nothing the card says. `rules`
    defaults to `operator_rules.load_rules()`."""
    if rules is None:
        rules = operator_rules.load_rules()
    match = operator_rules.rule_outcome(title, description, rules)
    if match is not None and match.outcome == operator_rules.CEO and match.act not in allowed:
        return match.act, f"{identifier} names the kept act {match.act}"
    line = plan_ceo_steps.declared(description).get(plan_ceo_steps.KEPT_ACT)
    if line is not None:
        act = plan_ceo_steps._act_id(line)
        if act not in operator_rules.KEPT_ACTS:
            return act, (f"{identifier}'s {plan_ceo_steps.KEPT_ACT} line names "
                         "something that is not a kept act")
        if act not in allowed:
            return act, f"{identifier} names the kept act {act}"
    return None, None


def kept_act_named(identifier: str, title: str, description: str, allowed=(),
                   rules=None) -> str | None:
    """Why this card names a kept act outside `allowed`, or None — `kept_act`'s
    sentence alone."""
    return kept_act(identifier, title, description, allowed, rules)[1]


#: What may stand between two words of a label: spaces, any dash, or nothing.
_BETWEEN = r"(?:['’]s)?[\s_\-‐‑‒–—―]*"
_MARK = r"[*_`]"
_STOP = r"[:\-‐‑‒–—―]"
_SYMBOLS = r"(?:[^\w\n]|_)*"
_LIST = rf"^{_SYMBOLS}(?:[^\W_]{{1,3}}[.)]{_SYMBOLS})?"


def _words(label: str) -> str:
    return _BETWEEN.join(re.escape(w) for w in re.findall(r"\w+", label))


def _anywhere(words: str, before: str = "") -> re.Pattern:
    """`words` as a label: at the start of a line, with a colon or a dash after
    them, emphasized, or alone in a table cell. `before` is what may not stand
    in front of the second shape."""
    return re.compile(
        rf"{_LIST}{words}\b"
        rf"|{before}\b{words}\b(?:\s|{_MARK})*{_STOP}"
        rf"|{_MARK}\s*{words}\s*{_MARK}"
        rf"|\|(?:[^\w\n|]|_)*{words}(?:[^\w\n|]|_)*\|", re.I | re.M)


#: `plan_held_repo.OPENER`, in the singular and the plural.
_STEP_WORDS = re.sub("^Step", "Steps?", _words(plan_held_repo.OPENER)).replace(
    "needs", "needs?")
#: As a label anywhere on a card. In a plan's thread the plan check's own notes
#: quote the words in the middle of a line, and that is a note about the
#: paragraph, never the paragraph.
_STEP = _anywhere(_STEP_WORDS)
_STEP_IN_THREAD = _anywhere(_STEP_WORDS, "(?<![\"“'‘`])")

#: The plan check's own finding about a card for a person spells out the three
#: lines as examples. Exactly these words are no declared line.
_EXAMPLES = (plan_ceo_steps.PERSON_FINDING.partition("{why}")[2],
             plan_ceo_steps.UNKNOWN_ACT.partition("{act}")[0])


def _plain(text: str) -> str:
    """`text` with one spelling of each character and no invisible ones."""
    flat = unicodedata.normalize("NFKC", str(text or ""))
    return "".join(c for c in flat if unicodedata.category(c) != "Cf")


def _refused_act(rest: str, allowed=()) -> str | None:
    """The first kept act outside `allowed` that `rest`, what follows a
    `**Kept act:**` label on its line, names; "" when what it opens with is no
    kept act; None when every act it names is allowed."""
    act = plan_ceo_steps._act_id(rest.lstrip(" \t:*_`-‐–—"))
    if act not in operator_rules.KEPT_ACTS:
        return ""
    named = [act, *(a for a in operator_rules.KEPT_ACTS
                    if re.search(rf"(?<![\w-]){re.escape(a)}(?![\w-])", rest))]
    return next((a for a in named if a not in allowed), None)


def _declared_step(text: str, allowed=(), title: bool = False,
                   thread: bool = False) -> str | None:
    """The kind of step `text` declares for the owner, or None. The kinds are
    `plan_ceo_steps.DECLARED`'s labels and `plan_held_repo.OPENER`, read here
    so that a label added there is read too. A kept act the mandate lists is
    none. In a title the words alone are enough. In a plan's `thread` the plan
    check's own examples and quotes are not read; on a card they are."""
    text = str(text or "")
    for example in _EXAMPLES if thread else ():
        text = text.replace(example, " ")
    text = _plain(text)
    for label in plan_ceo_steps.DECLARED:
        words = _words(label)
        pattern = re.compile(rf"\b{words}\b", re.I) if title else _anywhere(words)
        for found in pattern.finditer(text):
            if label == plan_ceo_steps.KEPT_ACT:
                act = _refused_act(text[found.end():].split("\n", 1)[0], allowed)
                if act is None:
                    continue
                if act:
                    return f"{label.strip('*:')} {act}"
            return label.strip("*:")
    steps = (re.compile(rf"\b{_STEP_WORDS}\b", re.I) if title
             else _STEP_IN_THREAD if thread else _STEP)
    return plan_held_repo.OPENER.rstrip(":") if steps.search(text) else None


#: `card_step`'s kind for a card one of whose criteria stands on a person's row.
PERSON_CRITERION = "a criterion that waits on a person"
#: `card_step`'s kind for a card whose after-merge steps run by themselves.
AFTER_MERGE = "steps that run after its merge"


def card_step(title: str | None, description: str | None, allowed=()) -> str | None:
    """What one card's own words declare for the owner, or None: the kind of
    line in its title or text, a criterion on a person's row, or the steps that
    run after its merge. The one reading an urgent bug card and an agent's own answer share with the
    automatic start (DRE-13771). It is a kind, never the card's words."""
    text = description or ""
    kind = _declared_step(title, allowed, title=True) or _declared_step(text, allowed)
    if kind:
        return kind
    if plan_ceo_steps.person_criteria(text):
        return PERSON_CRITERION
    if plan_machine_steps.blocks(text) or plan_machine_steps.swallowed(text):
        return AFTER_MERGE
    return None


def owner_step(child: Child, allowed=()) -> str | None:
    """Why this child holds a step for the owner, or None — see the module
    docstring. It names the card and the kind of step, and repeats nothing the
    card says."""
    ident, text = child.identifier, child.description or ""
    if not text.strip():
        return f"{ident} has no text to read"
    kind = _declared_step(child.title, allowed, title=True) or _declared_step(text, allowed)
    if kind:
        return f"{ident} declares a step for the CEO ({kind})"
    if plan_ceo_steps.steps({
            "identifier": ident, "title": child.title or "", "body": text,
            "labels": list(child.labels or ()), "state": child.state}):
        return f"{ident} needs a person"
    if plan_machine_steps.blocks(text) or plan_machine_steps.swallowed(text):
        return f"{ident} carries steps that run after its merge"
    return None


def _no_owner_step(inputs: Inputs, counted: list[Child]) -> str | None:
    """Why the plan stays with the CEO, or None. The epic's own title, text and
    thread are read for declared lines and paragraphs, and every counted child
    by `owner_step`."""
    allowed = tuple(inputs.mandate.kept_acts)
    ident = inputs.identifier
    if not (inputs.description or "").strip():
        return f"{ident} has no text to read"
    for where, text, how in ((ident, inputs.title, {"title": True}),
                             (ident, inputs.description, {}),
                             *((f"{ident}'s thread", c.get("body"), {"thread": True})
                               for c in inputs.comments or ())):
        kind = _declared_step(text, allowed, **how)
        if kind:
            return f"{where} names a step for the CEO ({kind})"
    return next(filter(None, (owner_step(c, allowed) for c in counted)), None)


def _no_kept_act(inputs: Inputs, counted: list[Child]) -> Decision | None:
    allowed = tuple(inputs.mandate.kept_acts)
    rules = operator_rules.load_rules()
    cards = [(inputs.identifier, inputs.title, inputs.description),
             *((c.identifier, c.title, c.description) for c in counted)]
    for identifier, title, description in cards:
        why = kept_act_named(identifier, title or "", description or "", allowed, rules)
        if why:
            listed = ", ".join(allowed) or "none"
            return _decided(CEO, 4, f"{why}; the mandate's kept_acts lists {listed}")
    why = _no_owner_step(inputs, counted)
    return _decided(CEO, 4, why) if why else None


def _admission(inputs: Inputs) -> Decision | None:
    ok, why = admission.room(inputs.count, inputs.cap)
    return None if ok else _decided(QUEUE, 5, f"no admission room — {why}")


def _bug_skip(inputs: Inputs) -> Decision:
    """A confirmed P0 or P1 bug: conditions 1, 2 and 4 only (DRE-10068)."""
    counted = _counted(inputs)
    found = (_critics(inputs) or _live_mandate(inputs)
             or _no_kept_act(inputs, counted))
    if found:
        return found
    name = inputs.initiative.name
    _, slot = epic_cap.room_for(name, inputs.split)
    _, room = admission.room(inputs.count, inputs.cap)
    return Decision(START, 0, BUG_SKIP,
                    f"{inputs.bug_level} bug under {name}'s standing mandate; "
                    f"{len(counted)} cards; {slot}; admission {room}")


def decide(inputs: Inputs) -> Decision:
    """The decision for one epic — see the module docstring. Pure."""
    if bug_level.skips(inputs.bug_level):
        return _bug_skip(inputs)
    found = _critics(inputs) or _live_mandate(inputs)
    if found:
        return found
    counted = _counted(inputs)
    found = (_fits(inputs, counted) or _no_kept_act(inputs, counted)
             or _admission(inputs))
    if found:
        return found
    name = inputs.initiative.name
    _, slot = epic_cap.room_for(name, inputs.split)
    _, room = admission.room(inputs.count, inputs.cap)
    return _decided(START, 0, f"{name}'s mandate; {len(counted)} cards; {slot}; "
                              f"admission {room}")


def shadow_line(identifier: str, decision: Decision) -> str:
    """The one line the shadow and the replay print for a decision."""
    if decision.answer not in ANSWERS:
        raise ValueError(f"shadow_line: unknown answer {decision.answer!r}")
    if decision.answer == START and decision.name == BUG_SKIP:
        return (f"{TAG} {identifier} would start — confirmed bug, limits skipped: "
                f"{decision.reason}")
    if decision.answer == START:
        return f"{TAG} {identifier} would start — all five hold: {decision.reason}"
    return (f"{TAG} {identifier} {_WAIT[decision.answer]} — condition "
            f"{decision.condition} {decision.name}: {decision.reason}")


def live_line(identifier: str, decision: Decision) -> str:
    """The one line the sweep's live start prints for a decision (DRE-10076)."""
    if decision.answer not in ANSWERS:
        raise ValueError(f"live_line: unknown answer {decision.answer!r}")
    if decision.answer == START and decision.name == BUG_SKIP:
        return (f"{TAG} {identifier} started — confirmed bug, limits skipped: "
                f"{decision.reason}")
    if decision.answer == START:
        return f"{TAG} {identifier} started — all five hold: {decision.reason}"
    return (f"{TAG} {identifier} {_LIVE_WAIT[decision.answer]} — condition "
            f"{decision.condition} {decision.name}: {decision.reason}")


def at_cap(cap: int) -> Decision:
    """What a `start` becomes when the fleet already has `cap` epics in
    motion: queued on condition 3, the slot half of `fits-mandate`."""
    return _decided(QUEUE, 3, f"the fleet is at its cap of {cap} epics in motion")
