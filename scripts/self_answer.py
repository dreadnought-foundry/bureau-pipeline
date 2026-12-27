#!/usr/bin/env python3
"""The self-answer act (DRE-10082, epic DRE-9959): a build agent's question
that waited under the CEO's mandate, answered with the agent's own
recommendation once the reversible check agrees.

Decision 1 of agent-bureau's `adr-delegated-decisions-and-intake.md`.
`.github/workflows/delegated-acts.yml`'s `Self-answer` step runs this module
once an hour, under its switch `SELF_ANSWER_LIVE`, which only the CEO's go
turns on (`config/switches.json`, `"go": "ceo"`). Unless the variable is
exactly `true` the act is in SHADOW: it prints what it would do and writes
nothing.

    python3 scripts/self_answer.py sweep
    python3 scripts/self_answer.py replay --post

## Which questions are read

Non-epic cards in `Green Light`, fleet-wide (`door_reads.board`, then each
card's whole thread through `door_reads.linear_cards(..., comments="all")`).
Each thread is read through `spoken_thread.voices`, and the question is the
one `delegated_acts.question_of` returns — never this module's own reading —
so the check's `⏪ reversible-check:` receipt, posted after the question, is
never taken for it. A card whose thread holds an answer from the CEO via the
console (`spoken_thread.CEO_VIA_CONSOLE`) newer than the question is skipped:
he has answered. So is one holding a console answer newer than the question
whose check could not run (`spoken_thread.UNCHECKED`): it may be his, and it
is not a refused one. So is a card whose thread already holds the pipeline's
own `🤝 self-answer:` receipt newer than the question, so a card whose move did
not land is never answered twice.

## The decision

`decide(inputs) -> Decision(answer, condition, name, reason)` is pure: it
reads nothing live. Asked in this order, the first that fails leaves the
question for the CEO (`answer == CEO`):

  0. `build-agent-question` — the question's comment opens with
     `planner_score.ESCALATION_RECEIPT_PREFIX`, the build agent's escalation
     `report_agent_result.sh` posts. The live act answers by moving the card
     to In Progress, which is the right move for that asker alone, so any
     other asker's question is left here: `not the build agent's escalation`.
     A question whose recommended answer is `none given` is then left too
     (name `recommendation-given`, no condition number): there is nothing to
     take.
  1. `live-mandate` — `delegated_acts.mandates_for` read a live mandate for
     the card on the day of the pass, never the day it was asked.
  2. `marked-reversible` — the question carries an `asked` or `agreed` mark
     in place (`console_escalation.parse`).
  3. `no-kept-act` — neither the card's title and description nor the
     question's three lines name a kept act, read as `auto_start` condition
     4 reads one (`auto_start.kept_act`: `operator_rules.rule_outcome`, then
     a `**Kept act:**` line) with nothing allowed: a kept act always waits
     for the CEO, whatever the mandate lists. Neither declares any other step
     for the CEO, read by `auto_start.card_step` as the automatic start reads
     one (DRE-13771). The reason names the kind of line, never its words.
  4. `no-spending` — no phrase of `self_answer.spending_phrases` appears,
     case-insensitively, in the Finding, Question or Recommendation line.
     Only those three lines, unlike condition 3, which reads the title and
     description too: DRE-10082's condition 4 reads "no phrase in
     `self_answer.spending_phrases` appears, case-insensitively, in the
     Finding, Question or Recommendation line", where its condition 3 names
     "the card's title and description" as well.
  5. `four-hours` — at least `wait_hours` since the question's `createdAt`.
  6. `check-agreed` — `delegated_acts.verdict_for` reads `agreed`. None yet
     reads `no check yet`; a `refused` verdict fails here, never at 2.

All hold: `answer == ANSWER`, name `all-hold`, and the reason is the check's
why. The replay asks the same function with conditions 2 and 6 switched off
(`Inputs.judge_mark`, `Inputs.judge_check`).

## Live

Just before it writes, `still_open(...)` re-reads the card's own thread live
— the pass read it minutes earlier, before the mandates — and posts nothing
when the card has left `Green Light`, a newer question replaced this one, or
an answer (the CEO's, an unchecked console answer, or this act's own receipt)
has appeared since. `answer(...)` then posts the contract's `self-answer`
receipt (`pipeline_act.receipt`), quoting the recommendation's label and the
check's `**Check:**` line, then moves the card out of `Green Light` to `In
Progress` — the move the CEO's own answer makes. `cmd_advance`'s own result
decides whether the move was written (a refusal is said and never counted
as answered, whatever lane the card reads back in), and the lane is read back
as a second check: a card read back anywhere else is said so and never
counted as answered either. At most
`per_pass` cards are answered per pass, the oldest question first.

## The log lines

    self-answer: <shadow|live> — <n> questions read, <a> would answer|answered, <c> left for the CEO
    self-answer: DRE-N would answer|answered — the check agreed
    self-answer: DRE-N left for the CEO — condition <k> <name>: <reason>

None opens `shadow-run:`, the prefix DRE-9720's arm counts.

## The replay

`replay --post` runs `decide` over every build agent's escalation the CEO
answered through the console inside `config/delegated-acts.json`'s window,
and posts one `🔁 self-answer-replay:` comment on `post_on`, at most once per
fingerprint (the window, the act's own thresholds in `self_answer`, the
committed drafts and every mandate record read). It moves no card. It reads cheapest first and stops as early, as
`auto_start_replay.run` does:

  1. the fingerprint — `mandate.read()` and `post_on`'s thread; an unchanged
     one prints `unchanged — fingerprint <hex>` and reads nothing more;
  2. the window's cards — `admission.read_between(<opens>, <closes>)`;
  3. their lane histories — `auto_start_replay.read_pages`, at most 50 ids a
     request. A card is kept when its history shows it in `Green Light`
     inside the window (a move into it created in the window, or
     `auto_start_replay.lane_at` at the window's open), and also when it has
     no page or `auto_start_replay.cut_short_at` says its page is not whole
     for the window — the header counts those;
  4. the kept cards' whole threads — `door_reads.linear_cards(<ids>,
     comments="all")` — and nothing of a card that never sat in Green Light.

Epics are read through steps 2 to 4 like any card, because the header counts
the questions the CEO answered on an epic; no epic is ever a row. A row is a
pipeline-authored question opening the build agent's escalation on a
non-epic card, followed on the same card by a `ceo-via-console` answer
created in the window. Every other answered question is left out and
counted: those on epics, and those from other askers. Each row's inputs are
rebuilt as of the question: the initiative as it stands today, the mandate
signed then (`mandate.live` on the question's day) or else the committed
draft (`delegated_acts.draft_mandates`), named as a draft. Condition 5 is
judged at the CEO's answer: the act could have answered only once the four
hours had passed, and only if he had not answered first. Condition 6 is not
replayed (no model call). Condition 2 is not judged either: no brief told an
asker to write the `⏪ Reversible:` mark before DRE-10081, so every row reads
it `not judged — the mark did not exist in the window` and the totals count
`would answer if marked`.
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
from datetime import datetime, timedelta, timezone

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import admission  # noqa: E402 — the window's cards (DRE-9948)
import auto_start  # noqa: E402 — condition 4's kept-act reading, shared
import auto_start_replay  # noqa: E402 — the window, the pages, the mandate at T
import bureau_read  # noqa: E402 — the board's age
import console_escalation  # noqa: E402 — the three lines and the mark
import console_receipt  # noqa: E402 — the CEO's words in a console answer
import delegated_acts  # noqa: E402 — the shared library (DRE-10079)
import door_reads  # noqa: E402
import epic_initiative  # noqa: E402
import linear_ops  # noqa: E402
import mandate  # noqa: E402
import mid_epic  # noqa: E402 — ONE rule for "a card is an epic"
import pipeline_act  # noqa: E402 — the receipts
import planner_score  # noqa: E402 — the build agent's escalation opener
import spoken_thread  # noqa: E402 — who said each comment

#: The log tag every line of this act opens with (`config/proof-reach.json`).
TAG = "self-answer:"
#: The act's receipt, and the replay's (`config/pipeline-acts.json`).
ACT = "self-answer"
REPLAY_ACT = "self-answer-replay"
#: The two acts' adopted tags. `pipeline_act.receipt` writes each on its
#: receipt's trailer off the registry row, so nothing here composes with
#: them; they stand here because an adopted tag is read off the file that
#: emits it (`pipeline_act.problems`), and `tests/test_self_answer.py` pins
#: each equal to its row, so the two spellings cannot drift apart.
TAKEN_TAG = "self-answer-taken"
REPLAYED_TAG = "self-answer-replayed"
#: The switch; the act writes only when it is exactly `true`.
LIVE_VARIABLE = "SELF_ANSWER_LIVE"

#: The lane the act reads, and the one it writes — the move the CEO's own
#: answer makes. Named here, so the lane writers check reads each at its call.
GREEN_LIGHT = "Green Light"
IN_PROGRESS = "In Progress"

ANSWER = "answer"
CEO = "ceo"

NAMES = {
    0: "build-agent-question",
    1: "live-mandate",
    2: "marked-reversible",
    3: "no-kept-act",
    4: "no-spending",
    5: "four-hours",
    6: "check-agreed",
}
ALL_HOLD = "all-hold"
NO_RECOMMENDATION = "recommendation-given"

NOT_ESCALATION = "not the build agent's escalation"
NO_CHECK = "no check yet"
NOT_JUDGED = "not judged — the mark did not exist in the window"
NOT_REPLAYED = "not replayed (no model call)"

SAME, DIFFERENT, NOT_COMPARABLE = "same", "different", "not comparable"
LAST_LINE = "Moved 0 cards; this comment is the replay's only write."

_THREE = (console_escalation.FINDING_PREFIX, console_escalation.QUESTION_PREFIX,
          console_escalation.RECOMMENDATION_PREFIX)
_MARKED = (console_escalation.REVERSIBLE_ASKED, console_escalation.REVERSIBLE_AGREED)
_FINGERPRINT = re.compile(r"· fingerprint ([0-9a-f]+)")
_EPOCH = datetime.min.replace(tzinfo=timezone.utc)


# --------------------------------------------------------------------------- #
# the decision                                                                 #
# --------------------------------------------------------------------------- #

@dataclass(frozen=True)
class Inputs:
    """Everything `decide` reads, gathered by the caller for its moment."""
    identifier: str
    title: str
    description: str
    #: The question comment's whole body, as `delegated_acts.question_of` took it.
    question_body: str
    #: The question comment's `createdAt`.
    asked_at: datetime | None
    #: `mandate.Mandate` or `mandate.NoMandate`.
    mandate: object
    #: `delegated_acts.verdict_for`'s `(state, why)`, or None.
    verdict: tuple | None
    #: When the act would answer.
    now: datetime
    wait_hours: int
    spending_phrases: tuple
    #: The replay judges neither condition 2 nor condition 6.
    judge_mark: bool = True
    judge_check: bool = True


@dataclass(frozen=True)
class Decision:
    """`answer` is `ANSWER` or `CEO`; `condition` the number that decided
    (None when all hold, or for a question with no recommendation); `name`
    its name; `reason` why, in words."""
    answer: str
    condition: int | None
    name: str
    reason: str


def _first_line(body: str | None) -> str:
    return next((line.lstrip() for line in (body or "").split("\n") if line.strip()), "")


def three_lines(body: str | None) -> dict:
    """`{prefix: the whole line}` for the first Finding, Question and
    Recommendation line in the body."""
    found: dict = {}
    for line in (body or "").split("\n"):
        stripped = line.lstrip()
        for prefix in _THREE:
            if prefix not in found and stripped.startswith(prefix):
                found[prefix] = stripped
    return found


def _failed(k: int, inputs: Inputs, esc) -> str | None:
    """Why condition `k` fails for this question, or None when it holds."""
    if k == 0:
        opens = _first_line(inputs.question_body).startswith(
            planner_score.ESCALATION_RECEIPT_PREFIX)
        return None if opens else NOT_ESCALATION
    if k == 1:
        found = inputs.mandate
        if isinstance(found, mandate.Mandate):
            return None
        return f"no live mandate — {getattr(found, 'reason', '') or mandate.NO_COMMENT}"
    if k == 2:
        if esc.reversible in _MARKED:
            return None
        if esc.reversible:
            return f"the question's mark reads {esc.reversible}, not asked or agreed"
        return "the question carries no ⏪ Reversible: mark"
    if k == 3:
        lines = three_lines(inputs.question_body)
        for title, text in ((inputs.title, inputs.description),
                            ("", "\n".join(lines.values()))):
            _act, why = auto_start.kept_act(inputs.identifier, title or "", text or "",
                                            allowed=())
            if why:
                return f"{why} — a kept act always waits for the CEO"
            step = auto_start.card_step(title, text)
            if step:
                return (f"{inputs.identifier} declares a step for the CEO ({step}) — "
                        "it always waits for the CEO")
        return None
    if k == 4:
        for prefix, line in three_lines(inputs.question_body).items():
            low = line.lower()
            for phrase in inputs.spending_phrases:
                if phrase.lower() in low:
                    return f"“{phrase}” in the {prefix.strip(' :').split(' ', 1)[-1]} line"
        return None
    if k == 5:
        if inputs.asked_at is None:
            return "the question's time cannot be read"
        waited = inputs.now - inputs.asked_at
        if waited >= timedelta(hours=inputs.wait_hours):
            return None
        minutes = max(0, int(waited.total_seconds() // 60))
        return (f"asked {minutes // 60}h{minutes % 60:02d}m ago, under "
                f"{inputs.wait_hours} hours")
    if k == 6:
        if inputs.verdict is None:
            return NO_CHECK
        state = inputs.verdict[0]
        if state == console_escalation.REVERSIBLE_AGREED:
            return None
        return f"the check {state}"  # its reason is on the card, not in a public log
    raise ValueError(f"no condition {k}")


def condition(k: int, inputs: Inputs) -> str | None:
    """Condition `k` alone: why it fails, or None when it holds. The replay
    reads conditions 1 and 3 to 5 one by one through it."""
    esc = console_escalation.parse(inputs.question_body or "")
    if esc is None:
        return "no three-line question"
    return _failed(k, inputs, esc)


def decide(inputs: Inputs) -> Decision:
    """The decision for one question — see the module docstring. Pure."""
    esc = console_escalation.parse(inputs.question_body or "")
    if esc is None:
        return Decision(CEO, 0, NAMES[0], "no three-line question")
    why = _failed(0, inputs, esc)
    if why:
        return Decision(CEO, 0, NAMES[0], why)
    if esc.recommendation is None:
        return Decision(CEO, None, NO_RECOMMENDATION,
                        f"the recommended answer is {console_escalation.NONE_GIVEN}")
    for k in (1, 2, 3, 4, 5, 6):
        if (k == 2 and not inputs.judge_mark) or (k == 6 and not inputs.judge_check):
            continue
        why = _failed(k, inputs, esc)
        if why:
            return Decision(CEO, k, NAMES[k], why)
    if inputs.judge_check:
        return Decision(ANSWER, None, ALL_HOLD, inputs.verdict[1])
    return Decision(ANSWER, None, ALL_HOLD, "conditions 1 and 3 to 5 hold")


def left_line(identifier: str, decision: Decision) -> str:
    if decision.condition is None:
        return f"{TAG} {identifier} left for the CEO — {decision.name}: {decision.reason}"
    return (f"{TAG} {identifier} left for the CEO — condition {decision.condition} "
            f"{decision.name}: {decision.reason}")


def answer_line(identifier: str, *, live: bool) -> str:
    """The card and the outcome. The log is public: the answer taken and the
    check's reason are on the card, in the receipt."""
    return f"{TAG} {identifier} {'answered' if live else 'would answer'} — the check agreed"


# --------------------------------------------------------------------------- #
# times                                                                        #
# --------------------------------------------------------------------------- #

def _at(value) -> datetime | None:
    return auto_start_replay._at(value)


def _pt_minute(moment: datetime | None) -> str:
    """`YYYY-MM-DD HH:MM PT`."""
    return auto_start_replay._pt(moment)


# --------------------------------------------------------------------------- #
# the thread                                                                   #
# --------------------------------------------------------------------------- #

def _is_epic(card: dict) -> bool:
    return mid_epic.is_epic(card.get("title") or "",
                            has_children=bool(((card.get("children") or {}).get("nodes"))))


def _nodes(card: dict | None) -> list[dict]:
    """The card's comment nodes, oldest first — the order `voices` reads."""
    nodes = list((((card or {}).get("comments") or {}).get("nodes")) or [])
    return sorted(nodes, key=lambda n: _at((n or {}).get("createdAt")) or _EPOCH)


def _newer(voice, than: datetime | None) -> bool:
    when = _at(voice.created_at)
    return when is not None and than is not None and when > than


def ceo_answered(voices, question) -> object | None:
    """The CEO's console voice newer than the question, or None."""
    asked = _at(question.created_at)
    return next((v for v in voices if v.kind == spoken_thread.CEO_VIA_CONSOLE
                 and _newer(v, asked)), None)


def unchecked_answer(voices, question) -> object | None:
    """A console answer newer than the question whose check could not run
    (`spoken_thread.UNCHECKED`), or None. It may be the CEO's: it is not a
    refused one, so the act never answers over it."""
    asked = _at(question.created_at)
    return next((v for v in voices if v.kind == spoken_thread.UNCHECKED
                 and _newer(v, asked)), None)


def already_answered(voices, question) -> object | None:
    """The pipeline's own self-answer receipt newer than the question, or None."""
    asked = _at(question.created_at)
    return next((v for v in voices if v.kind == spoken_thread.PIPELINE
                 and _first_line(v.body).startswith(delegated_acts.SELF_ANSWER_OPENER)
                 and _newer(v, asked)), None)


def answered_since(voices, question) -> str | None:
    """Why the question is no longer the act's to answer — the CEO answered
    it, a console answer that could not be checked followed it, or the act's
    own receipt is already on it — or None."""
    said = ceo_answered(voices, question)
    if said is not None:
        return (f"the CEO answered through the console at "
                f"{_pt_minute(_at(said.created_at))}")
    unsure = unchecked_answer(voices, question)
    if unsure is not None:
        return (f"a console answer posted {_pt_minute(_at(unsure.created_at))} could not be "
                f"checked — it may be the CEO's, so it is left for a person")
    done = already_answered(voices, question)
    if done is not None:
        return (f"its self-answer receipt was posted at {_pt_minute(_at(done.created_at))}; "
                f"the card is still in {GREEN_LIGHT}")
    return None


# --------------------------------------------------------------------------- #
# live                                                                         #
# --------------------------------------------------------------------------- #

def still_open(identifier: str, question, me) -> str | None:
    """Re-read the card's own thread, live, just before the receipt is posted:
    the pass read it minutes earlier, before the mandates. None when the card
    is still in Green Light, the same question is still the newest, and
    nothing has answered it since; otherwise why nothing is posted."""
    card = next(iter(door_reads.linear_cards([identifier], comments="all")), None)
    if card is None:
        return "the card could not be re-read before the receipt; nothing was posted"
    lane = (card.get("state") or {}).get("name")
    if lane != GREEN_LIGHT:
        return (f"the card is now in {lane or 'an unknown lane'}, not {GREEN_LIGHT}; "
                f"nothing was posted")
    voices = spoken_thread.voices(_nodes(card), me, card=identifier)
    now_asked = delegated_acts.question_of(voices)
    if now_asked is None or now_asked.created_at != question.created_at:
        return "the question changed since this pass read it; nothing was posted"
    why = answered_since(voices, question)
    return f"{why}; nothing was posted" if why else None


def receipt_detail(identifier: str, *, initiative: str, label: str, why: str,
                   asked_at: datetime | None) -> str:
    """The contract's `self-answer` receipt, before its trailer."""
    return (f"{delegated_acts.SELF_ANSWER_OPENER} {identifier} — took its own recommendation "
            f"under the mandate of {initiative}\n"
            f"**Recommendation taken:** {label}\n"
            f"{delegated_acts.CHECK_PREFIX}{console_escalation.REVERSIBLE_AGREED} — {why}\n"
            f"**Asked:** {_pt_minute(asked_at)}")


def answer(identifier: str, *, initiative: str, label: str, why: str,
           asked_at: datetime | None) -> str | None:
    """Post the receipt, move the card to In Progress and read it back. None
    when `cmd_advance` says it wrote the move and the card reads back In
    Progress; otherwise why it is not answered."""
    body = pipeline_act.receipt(ACT, receipt_detail(
        identifier, initiative=initiative, label=label, why=why, asked_at=asked_at))
    # `cmd_comment` and the lane write say what they did on stdout; every line
    # this act prints opens with its tag, so theirs go to stderr.
    with contextlib.redirect_stdout(sys.stderr):
        refused = linear_ops.cmd_comment(identifier, body)
    if refused:
        return f"the receipt was not posted ({refused}); the card was not moved"
    with contextlib.redirect_stdout(sys.stderr):
        moved = linear_ops.cmd_advance(identifier, IN_PROGRESS, GREEN_LIGHT)
        lane = ((linear_ops.get_issue(identifier, fresh=True) or {}).get("state") or {}).get("name")
    # The write's own result decides; the read-back cannot tell this act's
    # move from somebody else's (DRE-6653).
    if not moved:
        return (f"the receipt is posted, but the move to {IN_PROGRESS} was refused; "
                f"the card reads back in {lane or 'an unknown lane'}")
    if lane != IN_PROGRESS:
        return (f"the receipt is posted, but the card reads back in "
                f"{lane or 'an unknown lane'}, not {IN_PROGRESS}")
    return None


# --------------------------------------------------------------------------- #
# the sweep                                                                    #
# --------------------------------------------------------------------------- #

def _say(text: str) -> None:
    print(f"{TAG} {text}", flush=True)


def sweep(*, now: datetime | None = None) -> int:
    """One pass, shadow or live."""
    live = os.environ.get(LIVE_VARIABLE) == "true"
    mode = "live" if live else "shadow"
    now = now or datetime.now(timezone.utc)
    cfg = delegated_acts.config()["self_answer"]

    board = door_reads.board([GREEN_LIGHT], scope="fleet",
                             max_age=bureau_read.BOARD_MAX_AGE, comments=1)
    wanted = [c for c in board or ()
              if ((c.get("state") or {}).get("name")) == GREEN_LIGHT and not _is_epic(c)]
    ids = list(dict.fromkeys(str(c.get("identifier") or "").upper() for c in wanted))
    read = {str(n.get("identifier") or "").upper(): n
            for n in (door_reads.linear_cards(ids, comments="all") if ids else [])}
    me = linear_ops.viewer_id() if ids else None

    lines: list[str] = []
    asked: list[tuple] = []
    for ident in ids:
        card = read.get(ident)
        if card is None:
            continue
        voices = spoken_thread.voices(_nodes(card), me, card=ident)
        question = delegated_acts.question_of(voices)
        if question is None:
            continue
        why = answered_since(voices, question)
        if why is not None:
            lines.append(f"{TAG} {ident} skipped — {why}")
            continue
        asked.append((_at(question.created_at) or _EPOCH, ident, card, voices, question))

    asked.sort(key=lambda a: (a[0], a[1]))
    mandates = delegated_acts.mandates_for([a[2] for a in asked], on=now) if asked else {}
    taken = left = tried = 0
    for when, ident, card, voices, question in asked:
        the_mandate = mandates.get(ident) or mandate.NoMandate("not read")
        inputs = Inputs(
            identifier=ident, title=card.get("title") or "",
            description=card.get("description") or "", question_body=question.body or "",
            asked_at=_at(question.created_at), mandate=the_mandate,
            verdict=delegated_acts.verdict_for(voices, question), now=now,
            wait_hours=cfg["wait_hours"], spending_phrases=tuple(cfg["spending_phrases"]))
        decision = decide(inputs)
        if decision.answer != ANSWER:
            left += 1
            lines.append(left_line(ident, decision))
            continue
        label = console_escalation.parse(question.body).recommendation
        if tried >= cfg["per_pass"]:
            lines.append(f"{TAG} {ident} waits for the next pass — {cfg['per_pass']} "
                         f"already {'answered' if live else 'would answer'} this pass")
            continue
        tried += 1
        if not live:
            taken += 1
            lines.append(answer_line(ident, live=False))
            continue
        try:
            why_not = still_open(ident, question, me) or answer(
                ident, initiative=the_mandate.initiative, label=label,
                why=decision.reason, asked_at=inputs.asked_at)
        except Exception as e:  # noqa: BLE001 — one card's failed write never ends the pass
            why_not = f"{type(e).__name__}: {e}"
        if why_not:
            left += 1
            lines.append(f"{TAG} {ident} not answered — {why_not}")
            continue
        taken += 1
        lines.append(answer_line(ident, live=True))

    verb = "answered" if live else "would answer"
    _say(f"{mode} — {len(asked)} questions read, {taken} {verb}, {left} left for the CEO")
    for line in lines:
        print(line, flush=True)
    return 0


# --------------------------------------------------------------------------- #
# the replay                                                                   #
# --------------------------------------------------------------------------- #

def fingerprint(cfg: dict, drafts: dict, groups: dict) -> str:
    """A hash of the window, the act's own thresholds (`self_answer`, which
    every row is computed from), the drafts and every mandate record read —
    each record's `id` and `createdAt`, as the replay's own fingerprint
    hashes them. A record carries no `body`, so none is filtered through a
    comment parser (DRE-10263)."""
    payload = {
        "window": cfg["window"],
        "self_answer": cfg["self_answer"],
        "drafts": {name: dataclasses.asdict(m) for name, m in sorted(drafts.items())},
        "mandate_comments": sorted([str(r.get("id") or ""), str(r.get("createdAt") or "")]
                                   for r in auto_start_replay.mandate_comments(groups)),
    }
    text = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def newest_replay(nodes) -> tuple[str | None, datetime | None] | None:
    """`(fingerprint, posted at)` of the newest comment holding a line that
    opens `delegated_acts.SELF_ANSWER_REPLAY_OPENER`, or None."""
    for node in sorted(nodes or [], key=lambda n: _at((n or {}).get("createdAt")) or _EPOCH,
                       reverse=True):
        for line in str((node or {}).get("body") or "").splitlines():
            if line.startswith(delegated_acts.SELF_ANSWER_REPLAY_OPENER):
                found = _FINGERPRINT.search(line)
                return (found.group(1) if found else None), _at(node.get("createdAt"))
    return None


def sat_in_green_light(page, window, today: str) -> bool:
    """Whether the history shows the card in `Green Light` inside the window:
    a move into it created in the window, or its lane at the window's open."""
    for move in page.moves:
        if (auto_start_replay._lane(move.get("toState")) == GREEN_LIGHT
                and window.holds(_at(move.get("createdAt")))):
            return True
    return auto_start_replay.lane_at(page, window.opens, today) == GREEN_LIGHT


def _words(body: str | None) -> str:
    """The first line of the CEO's own words in a console answer: the text
    above its trailer, the console's heading left out."""
    for line in console_receipt.answer_text(body).split("\n"):
        line = line.strip()
        if line and not console_receipt.HEADING_LINE.match(line):
            return line
    return ""


def _norm(text: str) -> str:
    return " ".join(text.split()).strip().rstrip(".").strip().casefold()


def compared(answer_body: str | None, esc) -> str:
    """`same` when his words are the recommendation, `different` when they
    are another of the question's choices, else `not comparable`."""
    said = _norm(_words(answer_body))
    if not said or esc is None or esc.recommendation is None:
        return NOT_COMPARABLE
    if said == _norm(esc.recommendation):
        return SAME
    others = [c.label for c in esc.choices if _norm(c.label) != _norm(esc.recommendation)]
    if any(said == _norm(label) for label in others):
        return DIFFERENT
    return NOT_COMPARABLE


@dataclass
class Row:
    identifier: str
    asked: datetime | None
    answered: datetime | None
    initiative: str
    cells: dict  # condition number → None (met) or why not
    his: str
    would: bool
    recommendation: str | None


def _cell(k: int, why: str | None) -> str:
    return f"{NAMES[k]}: met" if why is None else f"{NAMES[k]}: not met — {why}"


def row_line(row: Row) -> str:
    parts = [_cell(1, row.cells[1]), f"{NAMES[2]}: {NOT_JUDGED}",
             _cell(3, row.cells[3]), _cell(4, row.cells[4]), _cell(5, row.cells[5]),
             f"{NAMES[6]}: {NOT_REPLAYED}"]
    if row.recommendation is None:
        parts.append(f"recommendation: {console_escalation.NONE_GIVEN}")
    parts.append(f"his answer: {row.his}")
    outcome = "would answer if marked" if row.would else "left for the CEO"
    return (f"- {row.identifier} · asked {_pt_minute(row.asked)} · answered "
            f"{_pt_minute(row.answered)} · {row.initiative} — " + "; ".join(parts)
            + f" → {outcome}")


def body_of(*, cfg: dict, fp: str, rows: list[Row], epics: int, others: int,
            used: list[str], unproven: list[str], unread: list[tuple]) -> str:
    w = cfg["window"]
    left = epics + others
    lines = [
        f"{delegated_acts.SELF_ANSWER_REPLAY_OPENER} window {w['from']} to {w['to']} PT · "
        f"read {len(rows)} questions · fingerprint {fp}",
        "Condition 2 (marked-reversible) is not judged: no brief told an asker to write "
        "the reversible mark before DRE-10081, so every row reads it as not judged and "
        "conditions 1 and 3 to 5 are judged as if the mark were present; condition 6 "
        "(check-agreed) is not replayed, because it needs a model call.",
        f"Left out: {left} questions the CEO answered in the window — {epics} on an epic, "
        f"{others} from other askers",
        "Mandates used: " + (" · ".join(used) if used else "none"),
        "History not whole: " + (
            f"{len(unproven)} card{'' if len(unproven) == 1 else 's'}, kept and read in "
            f"full — {', '.join(unproven)}" if unproven else "none"),
        "Thread not read whole: " + (
            ", ".join(f"{i} ({why})" for i, why in unread) + " — no question counted for these"
            if unread else "none"),
        "",
    ]
    lines += [row_line(r) for r in rows] or ["No question the CEO answered in the window "
                                             "was a build agent's escalation."]
    would = sum(1 for r in rows if r.would)
    count = {k: sum(1 for r in rows if r.his == k) for k in (SAME, DIFFERENT, NOT_COMPARABLE)}
    lines += [
        "",
        f"Totals: {len(rows)} questions · would answer if marked {would} · left for the CEO "
        f"{len(rows) - would} · his answer the recommendation: same {count[SAME]} · "
        f"different {count[DIFFERENT]} · not comparable {count[NOT_COMPARABLE]}",
        LAST_LINE,
    ]
    return "\n".join(lines)


def replay(*, post: bool, now: datetime | None = None) -> int:
    """The window replay — see the module docstring."""
    cfg = delegated_acts.config()
    window = auto_start_replay.window_of(cfg)
    post_on = cfg["post_on"]
    phrases = tuple(cfg["self_answer"]["spending_phrases"])
    wait_hours = cfg["self_answer"]["wait_hours"]

    # 1. the fingerprint, first and cheap
    drafts = delegated_acts.draft_mandates()
    groups = mandate.read()
    fp = fingerprint(cfg, drafts, groups)
    prior = newest_replay(auto_start_replay._thread(post_on))
    if prior is not None and prior[0] == fp:
        _say(f"unchanged — fingerprint {fp}, posted {_pt_minute(prior[1])}; read nothing more")
        return 0
    read_at = now or datetime.now(timezone.utc)

    # 2. the window's cards
    records = admission.read_between(window.opens, window.closes - timedelta(milliseconds=1))
    by_id = {str(r.get("identifier") or "").upper(): r for r in records or ()}

    # 3. their lane histories: keep the cards that sat in Green Light
    pages = auto_start_replay.read_pages(list(by_id))
    kept: list[str] = []
    unproven: list[str] = []
    for ident, record in by_id.items():
        page = pages.get(ident)
        if page is None or auto_start_replay.cut_short_at(page, window, read_at) is not None:
            kept.append(ident)
            unproven.append(ident)
        elif sat_in_green_light(page, window, auto_start_replay._lane(record.get("state"))):
            kept.append(ident)

    # 4. the kept cards' whole threads
    cards = {str(n.get("identifier") or "").upper(): n
             for n in (door_reads.linear_cards(kept, comments="all") if kept else [])}
    me = linear_ops.viewer_id() if kept else None
    unread = [(i, why) for i, why in ((i, auto_start_replay.thread_unread(cards.get(i)))
                                      for i in kept) if why is not None]
    skipped = {i for i, _ in unread}

    found: list[tuple] = []  # (ident, question, his answer)
    epics = others = 0
    for ident in kept:
        if ident in skipped:
            continue
        voices = spoken_thread.voices(_nodes(cards[ident]), me, card=ident)
        seen: set[int] = set()
        for said in voices:
            when = _at(said.created_at)
            if said.kind != spoken_thread.CEO_VIA_CONSOLE or not window.holds(when):
                continue
            question = delegated_acts.question_of(
                [v for v in voices if (_at(v.created_at) or _EPOCH) < when])
            if question is None or id(question) in seen:
                continue
            seen.add(id(question))
            if auto_start_replay._is_epic(by_id[ident]) or _is_epic(cards[ident]):
                epics += 1
            elif _first_line(question.body).startswith(planner_score.ESCALATION_RECEIPT_PREFIX):
                found.append((ident, question, said))
            else:
                others += 1

    # 5. the rows, each as of its question
    row_ids = list(dict.fromkeys(f[0] for f in found))
    initiatives = epic_initiative.read(row_ids) if row_ids else {}
    names = sorted({i.name for i in initiatives.values()
                    if isinstance(i, epic_initiative.Initiative)})
    comments = auto_start_replay._comments_by_name(groups, initiatives, names)
    used: dict[str, list[str]] = {}
    rows: list[Row] = []
    for ident, question, said in sorted(found, key=lambda f: (_at(f[1].created_at) or _EPOCH,
                                                              f[0])):
        card = cards[ident]
        asked = _at(question.created_at)
        initiative = initiatives.get(ident) or epic_initiative.NoInitiative("not read")
        if isinstance(initiative, epic_initiative.Initiative):
            in_use, entry = auto_start_replay.mandate_for(
                initiative.name, comments.get(initiative.name), drafts, asked or read_at)
            in_use = delegated_acts.with_repo(card, in_use)
            if entry and entry not in used.setdefault(initiative.name, []):
                used[initiative.name].append(entry)
            name = initiative.name
        else:
            in_use, name = mandate.NoMandate(initiative.reason), "none"
        inputs = Inputs(
            identifier=ident, title=card.get("title") or "",
            description=card.get("description") or "", question_body=question.body or "",
            asked_at=asked, mandate=in_use, verdict=None, now=_at(said.created_at) or read_at,
            wait_hours=wait_hours, spending_phrases=phrases,
            judge_mark=False, judge_check=False)
        esc = console_escalation.parse(question.body or "")
        cells = {k: condition(k, inputs) for k in (1, 3, 4, 5)}
        would = decide(inputs).answer == ANSWER
        rows.append(Row(ident, asked, _at(said.created_at), name, cells,
                        compared(said.body, esc), would, esc.recommendation if esc else None))
        _say(f"replay {ident} asked {_pt_minute(asked)} — "
             f"{'would answer if marked' if would else 'left for the CEO'}")

    body = body_of(cfg=cfg, fp=fp, rows=rows, epics=epics, others=others,
                   used=[" / ".join(v) for v in used.values()], unproven=unproven,
                   unread=unread)
    _say(f"replay — read {len(rows)} questions, {sum(1 for r in rows if r.would)} would "
         f"answer if marked, left out {epics + others} ({epics} on an epic, {others} from "
         f"other askers); fingerprint {fp}")
    if not post:
        _say("not posted — run with --post to post the result")
        return 0
    with contextlib.redirect_stdout(sys.stderr):
        refused = linear_ops.cmd_comment(post_on, pipeline_act.receipt(REPLAY_ACT, body))
    if refused:
        _say(f"{post_on} took no comment ({refused}) — nothing posted")
        return 3
    _say(f"posted the replay on {post_on} — fingerprint {fp}")
    return 0


# --------------------------------------------------------------------------- #
# the CLI                                                                      #
# --------------------------------------------------------------------------- #

def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("sweep", help="one pass, shadow or live")
    p_replay = sub.add_parser("replay", help="the window replay")
    p_replay.add_argument("--post", action="store_true",
                          help="post the replay on post_on, once per fingerprint")
    args = parser.parse_args(argv)
    if args.command == "sweep":
        return sweep()
    return replay(post=args.post)


if __name__ == "__main__":
    sys.exit(main())
