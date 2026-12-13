#!/usr/bin/env python3
"""What the three delegated acts share, written once (DRE-10079, epic DRE-9959).

Epic DRE-9959 builds three acts the pipeline takes in the CEO's place, inside
a mandate he signed: the self-answer (a reversible question takes its own
recommendation after four hours, once a separate check agrees it can be
undone), the mandate Intake exit (a card on the groomer's Planning list leaves
Intake with no batch approval) and the groomer's cancellation (restorable for
30 days). Each is its own sibling card. This module is the one answer all of
them cite instead of three inventions, and it acts on nothing: it moves no
card, posts no comment and changes no workflow.

## What is here

* `config()` reads `config/delegated-acts.json` and refuses a file missing
  any key of the contract, or carrying one it does not name.
* `mandates_for(cards, *, on)` — each card's mandate, or why it has none. It
  reads the cards' initiatives through `epic_initiative.read` (any issue, not
  only an epic), those initiatives' mandate records — the console's own,
  through the read door — in one `mandate.read`, and judges them with
  `mandate.live` on `on`, handing it the CEO's Linear user ids from
  `green_light_reply.ceo_user_ids()`, which `mandate.live` accepts and
  ignores now that the console's owner rule is the signature (DRE-10263). It
  makes no Linear read of its own and keeps no list of anybody's ids. A live mandate
  whose `repos` does not hold the card's `repo:` label reads
  `NoMandate("repo <slug> is not in the mandate")`; a card under no
  initiative reads the `NoInitiative` reason as a `NoMandate`.
* **A Bug card's mandate** is its Linear initiative's signed mandate, the same
  as any card's. A standing bug mandate held in config (DRE-10067's
  `bug_initiative.mandate_of`, under DRE-9958) is never read here, even once
  it is on `main`: a P3 to P5 bug stays in the groomer's batch (DRE-9945).
* `draft_mandates()` — the drafts committed in `config/auto-start-replay.json`
  (`drafts`), built by the replay's own reader, for a replay to use for an
  initiative with no signed mandate, naming each as a draft. None is copied.
* `declined(records, proposal_id)` — the CEO's decline of one whole proposal,
  read the way the drain reads one (`groomer.read_decisions`): the matcher
  (`groomer.decision_match`), the decider gate (`groomer._decides`) and the
  reason rule (`groomer._REASON_TAIL`). It reads only that proposal's
  approvals and declines, never the card's newest decision about another
  batch, because the proposal both groom acts read is usually not approved
  yet.
* `verdict_of(body)` — the reversible check's verdict off one of its own
  receipts; `question_of(voices)` and `verdict_for(voices, question)` — the
  one reading of which comment on a card is its question, and which receipt
  is the check's verdict on it.
* `RECEIPT_OPENERS` and `CHECK_PREFIX` — the first-line openers of the nine
  acts' receipts, and the line the CEO's email quotes.

## Which comment is the question

The check's receipt is a pipeline-authored comment posted after the question
it checks. A reader that took "the newest pipeline-authored comment" as the
question would take the receipt instead: its four hours would count from the
check, and no verdict would ever be newer than it. So the receipt carries none
of the three Green Light lines (`console_escalation.parse` reads no question
in it), and `question_of` skips every comment whose first line opens one of
`RECEIPT_OPENERS` besides. Both the check and the self-answer pick the
question through `question_of`, and read its verdict through `verdict_for`.
Only a voice of kind `spoken_thread.PIPELINE` counts for either: a person's
three-line comment is never the question, and a person's copy of a receipt is
never a verdict. A console answer whose check could not run
(`spoken_thread.UNCHECKED`) is neither too: it is withheld, not the pipeline's
voice, and not a refusal either — `_said_by_pipeline` skips it by name.

## The nine acts

Each receipt is an act in `config/pipeline-acts.json`, composed with
`pipeline_act.receipt` at its posting call. Their posters are sibling cards,
so each row is declared `adopted: false` and anchored on its opener's
constant below; `check_act_receipts.pending_acts` exempts each until a
poster that spells its whole name or its tag outside a docstring lands, and
that card points the row at its real posting site.
"""

from __future__ import annotations

import copy
import json
import os
import re
import sys
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import console_escalation  # noqa: E402 — the mark's one-line reader
import epic_initiative  # noqa: E402 — a card's initiative (DRE-9947)
import green_light_reply  # noqa: E402 — the CEO's ids, declared once
import groomer  # noqa: E402 — the drain's matcher, decider gate and reason rule
import mandate  # noqa: E402 — the console's mandate records (DRE-9947, DRE-10263)
import plan_artifact  # noqa: E402 — the one fence reader
import spoken_thread  # noqa: E402 — who said each comment

_HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(_HERE)
CONFIG_PATH = os.path.join(ROOT, "config", "delegated-acts.json")

# --------------------------------------------------------------------------- #
# the receipts' openers                                                        #
# --------------------------------------------------------------------------- #

# One constant per act, each assigned exactly once: the registry anchors each
# act's row on its assignment line until the act's poster lands.
CHECK_OPENER = "⏪ reversible-check:"
SELF_ANSWER_OPENER = "🤝 self-answer:"
INTAKE_OPENER = "🚪 mandate-intake:"
CANCEL_OPENER = "🗑 mandate-cancel:"
RESTORED_OPENER = "↩️ mandate-cancel-restored:"
TALLY_OPENER = "🗑 mandate-cancel-tally:"
SELF_ANSWER_REPLAY_OPENER = "🔁 self-answer-replay:"
INTAKE_REPLAY_OPENER = "🔁 mandate-intake-replay:"
CANCEL_REPLAY_OPENER = "🔁 mandate-cancel-replay:"

#: The first-line openers of the nine acts' receipts, in the contract's order.
RECEIPT_OPENERS = (
    CHECK_OPENER, SELF_ANSWER_OPENER, INTAKE_OPENER, CANCEL_OPENER,
    RESTORED_OPENER, TALLY_OPENER, SELF_ANSWER_REPLAY_OPENER,
    INTAKE_REPLAY_OPENER, CANCEL_REPLAY_OPENER,
)

#: The line a self-answer or cancellation receipt quotes the check's verdict
#: on, and the CEO's email quotes under the row.
CHECK_PREFIX = "**Check:** "

#: The states the check writes on its own receipt (DRE-10079).
VERDICTS = (console_escalation.REVERSIBLE_AGREED, console_escalation.REVERSIBLE_REFUSED)


# --------------------------------------------------------------------------- #
# the config                                                                   #
# --------------------------------------------------------------------------- #


class ConfigError(ValueError):
    """`config/delegated-acts.json` does not have the contract's shape."""


#: Every key of the contract, and what each value must be. A nested dict is a
#: block whose keys are exactly its own.
_COUNT = "count"            # a positive whole number
_DAY = "day"                # a date YYYY-MM-DD
_ZONE = "zone"              # an IANA time zone
_CARD = "card"              # a card identifier
_PHRASES = "phrases"        # a non-empty list of non-empty strings

_SHAPE = {
    "window": {"from": _DAY, "to": _DAY, "zone": _ZONE},
    "post_on": _CARD,
    "self_answer": {"wait_hours": _COUNT, "per_pass": _COUNT, "spending_phrases": _PHRASES},
    "mandate_intake": {"per_pass": _COUNT},
    "mandate_cancel": {"weekly_cap": _COUNT, "restore_days": _COUNT, "per_pass": _COUNT},
    "reversible_check": {"per_run": _COUNT},
}

_DAY_TEXT = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_CARD_TEXT = re.compile(r"[A-Z][A-Z0-9]*-[1-9][0-9]*")


def _value_problem(kind: str, value) -> str | None:
    if kind == _COUNT:
        if not (isinstance(value, int) and not isinstance(value, bool) and value > 0):
            return "is not a positive whole number"
    elif kind == _DAY:
        if not isinstance(value, str) or not _DAY_TEXT.fullmatch(value):
            return "is not a date YYYY-MM-DD"
        try:
            date.fromisoformat(value)
        except ValueError:
            return "is not a real date"
    elif kind == _ZONE:
        try:
            ZoneInfo(str(value))
        except (ZoneInfoNotFoundError, ValueError):
            return "is not a time zone"
    elif kind == _CARD:
        if not isinstance(value, str) or not _CARD_TEXT.fullmatch(value):
            return "is not a card identifier"
    elif kind == _PHRASES:
        if (not isinstance(value, list) or not value
                or not all(isinstance(p, str) and p.strip() for p in value)):
            return "is not a non-empty list of phrases"
    return None


def _shape_problems(doc, shape: dict, where: str) -> list[str]:
    if not isinstance(doc, dict):
        return [f"{where or 'the file'} is not an object"]
    out = []
    for key in sorted(set(doc) - set(shape)):
        out.append(f"{where}{key} is not a key of the contract")
    for key, kind in shape.items():
        if key not in doc:
            out.append(f"{where}{key} is missing")
        elif isinstance(kind, dict):
            out.extend(_shape_problems(doc[key], kind, f"{where}{key}."))
        else:
            problem = _value_problem(kind, doc[key])
            if problem:
                out.append(f"{where}{key} {problem}: {doc[key]!r}")
    return out


def config(path: str | None = None) -> dict:
    """The contract's config, read from `config/delegated-acts.json` and
    checked: every key present, no other key, every value of its kind, and
    the window's first day no later than its last. A copy, so a caller may
    change it. Raises `ConfigError` naming each problem."""
    path = path or CONFIG_PATH
    try:
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, ValueError) as e:
        raise ConfigError(f"cannot read the delegated acts' config at {path}: {e}") from e
    problems = _shape_problems(doc, _SHAPE, "")
    if not problems and doc["window"]["from"] > doc["window"]["to"]:
        problems.append("window.from is after window.to")
    if problems:
        raise ConfigError(f"{path}: " + "; ".join(problems))
    return copy.deepcopy(doc)


# --------------------------------------------------------------------------- #
# the mandates                                                                 #
# --------------------------------------------------------------------------- #


def _repos(card: dict) -> list[str]:
    """Every `repo:` label on the card, in label order."""
    nodes = ((card or {}).get("labels") or {}).get("nodes") or []
    return [str(n.get("name") or "").split(":", 1)[1].strip()
            for n in nodes if str(n.get("name") or "").startswith("repo:")]


def with_repo(card: dict, found):
    """`found`, or the `NoMandate` naming the card's repo a live mandate does
    not hold. A card with no `repo:` label has nothing a mandate can hold."""
    if not isinstance(found, mandate.Mandate):
        return found
    repos = _repos(card)
    if not repos:
        return mandate.NoMandate("the card carries no repo: label")
    for slug in repos:
        if slug not in found.repos:
            return mandate.NoMandate(f"repo {slug} is not in the mandate")
    return found


def mandates_for(cards, *, on) -> dict:
    """Per card identifier, its `mandate.Mandate` or a `mandate.NoMandate`
    naming why, in the order `cards` gives them.

    `cards` are card records carrying `identifier` and `labels` (the
    `repo:` label is what a mandate's `repos` must hold). `on` is the day, or
    a moment read as its day in PT, the mandate is judged on. One
    `epic_initiative.read` for every card, one `mandate.read` for every
    initiative they sit under — none when they sit under none — and the CEO's
    ids from `green_light_reply.ceo_user_ids()`, read once."""
    records = [c for c in cards or () if isinstance(c, dict) and c.get("identifier")]
    if not records:
        return {}
    identifiers = list(dict.fromkeys(c["identifier"] for c in records))
    initiatives = epic_initiative.read(identifiers)
    ids = list(dict.fromkeys(
        i.id for i in initiatives.values() if isinstance(i, epic_initiative.Initiative)))
    groups = mandate.read(ids) if ids else {}
    ceo = green_light_reply.ceo_user_ids() if ids else frozenset()
    out: dict = {}
    for card in records:
        identifier = card["identifier"]
        if identifier in out:
            continue
        initiative = initiatives.get(identifier) or epic_initiative.NoInitiative("not read")
        if not isinstance(initiative, epic_initiative.Initiative):
            out[identifier] = mandate.NoMandate(initiative.reason)
            continue
        found = mandate.live(initiative, groups.get(initiative.id) or [], ceo_ids=ceo, on=on)
        out[identifier] = with_repo(card, found)
    return out


def draft_mandates() -> dict:
    """`{initiative name: mandate.Mandate}` for every draft committed in
    `config/auto-start-replay.json`, in the file's order, read and checked by
    the replay's own reader (`auto_start_replay.load_config`) and built as it
    builds one. A draft is signed by nobody: its `comment_id` and `signed_at`
    are empty, and a replay that uses one names it as a draft."""
    import auto_start_replay  # the replay's own reader; imported only here

    return {d["initiative"]: auto_start_replay._draft(d)
            for d in auto_start_replay.load_config()["drafts"]}


# --------------------------------------------------------------------------- #
# the CEO's decline of one proposal                                            #
# --------------------------------------------------------------------------- #


def declined(records, proposal_id: str) -> str | None:
    """The reason of the CEO's decline of the proposal `proposal_id`, or None.

    `records` are in `groomer.decision_records`' shape (vouched, whole thread,
    oldest first). Only a marker a decider wrote counts (`groomer._decides`):
    the pipeline's own identity decides nothing without a verified console
    receipt. Of the markers `groomer.decision_match` reads as
    `groomer.APPROVAL_TAG` or `groomer.DECLINE_TAG` naming this proposal, a
    decline counts only with a reason after its `—` (`groomer._REASON_TAIL`),
    as `groomer.read_decisions` reads one; a decline with none is read as
    absent. When the newest kept marker is a decline its reason is returned,
    so a decider's approval written after the decline lifts it. A marker
    naming another proposal is never read."""
    newest: tuple[str, str | None] | None = None
    for record in records or ():
        if not isinstance(record, dict) or not groomer._decides(record):
            continue
        body = record.get("body") or ""
        approval = groomer.decision_match(groomer.APPROVAL_TAG, body)
        if approval and approval.group(1) == proposal_id:
            newest = (groomer.APPROVAL_TAG, None)
            continue
        decline = groomer.decision_match(groomer.DECLINE_TAG, body)
        if decline and decline.group(1) == proposal_id:
            reason = groomer._REASON_TAIL.match(decline.group(2))
            if reason:
                newest = (groomer.DECLINE_TAG, reason.group(1))
    if newest and newest[0] == groomer.DECLINE_TAG:
        return newest[1]
    return None


# --------------------------------------------------------------------------- #
# the check's verdict, and which comment is the question                       #
# --------------------------------------------------------------------------- #


def _first_line(body: str | None) -> str | None:
    """The first non-blank line, leading whitespace removed."""
    return next((line.lstrip() for line in (body or "").split("\n") if line.strip()), None)


def _opens(body: str | None, opener: str) -> bool:
    first = _first_line(body)
    return first is not None and first.startswith(opener)


def _fenced(text: str) -> set[int]:
    """The index of every line inside a fenced block, fences included, read
    by `plan_artifact.fences` — the reader `console_escalation` reads with."""
    inside: set[int] = set()
    for fence in plan_artifact.fences(text):
        inside.update(range(fence.first, fence.last + 1))
    return inside


def verdict_of(body: str | None) -> tuple[str, str] | None:
    """`("agreed" | "refused", why)` off one reversible-check receipt, or None.

    The body's first non-blank line must open `CHECK_OPENER`. The verdict is
    the body's LAST line opening `console_escalation.REVERSIBLE_PREFIX`
    outside any fence, read with `console_escalation.mark_state` — never the
    receipt's last line, which is the act's trailer. A last mark whose state
    is neither verdict, or that carries no why, reads None: a malformed last
    mark never lets an earlier one stand."""
    if not isinstance(body, str) or not _opens(body, CHECK_OPENER):
        return None
    fenced = _fenced(body)
    marks = [line for i, line in enumerate(body.split("\n"))
             if i not in fenced
             and line.lstrip().startswith(console_escalation.REVERSIBLE_PREFIX)]
    if not marks:
        return None
    state, why = console_escalation.mark_state(marks[-1])
    if state not in VERDICTS or not why:
        return None
    return state, why


def _at(iso: str | None) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(iso or "").strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def _newest(voices: list) -> object | None:
    """The newest of `voices` by `created_at`, the later in thread order on a
    tie; a voice with no readable time sorts oldest."""
    if not voices:
        return None
    floor = datetime.min.replace(tzinfo=timezone.utc)
    return max(enumerate(voices), key=lambda iv: (_at(iv[1].created_at) or floor, iv[0]))[1]


def _said_by_pipeline(voice) -> bool:
    """Whether `voice` is the pipeline's own comment — the one kind either
    reading counts. A `spoken_thread.UNCHECKED` voice is a console answer whose
    check could not run: its text is withheld and nobody is known to have said
    it, so it is never the question and never the check's verdict."""
    if voice.kind == spoken_thread.UNCHECKED:
        return False
    return voice.kind == spoken_thread.PIPELINE


def _is_question(voice) -> bool:
    body = voice.body
    return (_said_by_pipeline(voice) and isinstance(body, str)
            and console_escalation.parse(body) is not None
            and not any(_opens(body, opener) for opener in RECEIPT_OPENERS))


def question_of(voices):
    """The card's question: of the voices `spoken_thread.voices` returns, the
    newest of kind `spoken_thread.PIPELINE` that `console_escalation.parse`
    reads as a question and whose first line opens none of
    `RECEIPT_OPENERS` — or None. A person's three-line comment is never the
    question, and neither is any act's receipt."""
    return _newest([v for v in voices or () if _is_question(v)])


def verdict_for(voices, question) -> tuple[str, str] | None:
    """`verdict_of` the newest voice of kind `spoken_thread.PIPELINE` whose
    first line opens `CHECK_OPENER` and whose `created_at` is later than the
    question's, or None when there is none. A person's copy of a receipt is
    never read."""
    if question is None:
        return None
    asked = _at(question.created_at)
    if asked is None:
        return None
    receipts = [v for v in voices or ()
                if _said_by_pipeline(v) and _opens(v.body, CHECK_OPENER)
                and (_at(v.created_at) or asked) > asked]
    newest = _newest(receipts)
    return verdict_of(newest.body) if newest is not None else None
