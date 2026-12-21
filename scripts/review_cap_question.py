#!/usr/bin/env python3
"""The question a spent review budget asks (DRE-6189, DRE-6841).

When the review lane's re-trigger budget is spent on a head (REVIEW_NUDGE_CAP,
DRE-5231), the sweep holds the card In Review for the operator — a code pull
request's since DRE-9459, a proof record's since DRE-6841 — asks on the card,
and posts the same question on the pull request as a fix-loop blocker. Until
DRE-9459 a code pull request's card was parked in Green Light, the CEO's
queue, instead (DRE-6181); the stop is the operator's. This module composes
both texts from the evidence the sweep already holds — the budget, the head,
what the critic and the Verifier say on it, the gate's newest hold note —
and never from a model call. It reads nothing and writes nothing: no Linear,
no GitHub, no lane.

The question is the one Green Light format (DRE-3908): one
`console_escalation.Escalation`, rendered by `console_escalation.render`, so
the Finding, Question and Recommendation lines are declared there and
restated nowhere here. No choices block, for the reason DRE-5204 gives for
the code-owner hold: the answer is a push or a comment on the pull request,
never a click on the card. Both texts render the same `Escalation`, so the
three lines are identical in each.

  * `compose(...)` — the Linear comment: the `🚨 review-nudge-cap` notice the
    sweep looks for, the three lines, the way back, and the per-head key.
  * `pr_blocker(...)` — the pull request comment: its first line opens
    `fix_context.BLOCKER_PREFIX`, so `fix_context.prior_blockers` lists it
    and `fix_context.operator_decision` reads a person's answer after it;
    then the same three lines, the way back, `fix_context.DECISION_EXAMPLE`,
    and the same key.

The question follows the evidence. A REQUEST_CHANGES or a Verifier FAIL
standing asks whether the finding is fixed; an APPROVE asks whether the red
check is fixed; no verdict asks whether a person reads the pull request and
says what to change. A verdict written about an earlier head is no verdict on
this one. Each offers dropping the change — closing the pull
request and canceling the card by hand, the one answer no mechanism makes,
and the cancel is what lifts the hold (`card-closed`). The merge gate reads
no Operator decision, so nothing here offers one as a way past a check.

A head the cap already re-ran once (DRE-9191) — a canceled job, a summary
job red only because of one, a Verify run that finished with no verdict — is
asked about only once those runs finish and a check is still not green; the
Finding then names each such job (`rerun_jobs`) and says it was re-run once
at the cap. One case asks in the same pass (DRE-9529): a Verify run the
sweep already re-ran once at the head and still with no verdict is not
re-run again, so the cap re-runs the canceled jobs beside it and asks at
once, and the Finding names those jobs and the Verify run.

A proof record (`agent/DRE-<n>-proof-record`) is held the same way
(DRE-6841), and asked through the variant
— `compose_proof_record(...)` and `pr_blocker_proof_record(...)`, the same
evidence, the same notice, blocker line and key, its own three lines. The
gate's refusal of a record is "proof record not proven", which is the
operator's to answer, so the variant words two cases apart:

  * the gate declined the record at the head as not proven
    (`declined_not_proven`): the Finding quotes the note and asks whether to
    accept the unmet rows by operator decision, record the event with
    `🔬 proof-observed`, or drop the record;
  * any other way to the cap — no critic verdict at the head, a decline for
    another reason, a verdict the carry cannot bind: there is no row to
    accept, so it asks whether to start the review again by hand, push the
    record to a new head, or drop it.

A branch the merge gate holds because it carries work the critic rejected
on a pull request closed without merging (DRE-10779) is held the same way on
the first sweep that sees the gate's note at the head, with no re-trigger
spent (DRE-10802): `compose_rejected_carry(...)` and
`pr_blocker_rejected_carry(...)`, the same notice, blocker line and key. The
Finding quotes the note and says how many re-triggers the sweep spent on the
head before the note named it — none, on the first pass; the Question asks
whether the branch is rebuilt as the note says or the change dropped; the
Recommendation is to rebuild it. Of the two routes the note names, merging
the closed pull request's final head in only adds commits, so the fix agent
takes it once on an Operator decision; rebuilding the branch without that
pull request's commits rewrites its history, which needs the force-push the
fix agent does not have (`unfixable_checks.py` records the same fact for
commit order), so that route is a person's push.

Neither asks a person to read the change. No text here names the CEO or
Green Light: every card at the cap is held In Review for the operator.

Readers: the hygiene agent's Green Light lane, through
`hygiene_green_light.recommendation(reason, note=<the comment>)` (DRE-6196),
for a card parked there before DRE-9459;
a person reading the card or the pull request; and DRE-3893's discovery
test (DRE-3915).
"""
from __future__ import annotations

import console_escalation
import fix_context

#: The words the sweep writes and reads (reconcile.py, DRE-5231): the key a
#: spent budget is said under, once per head, and the two budgets' tags.
#: Restated because this module imports nothing that reaches Linear; the
#: tests hold them to reconcile's own literals.
REVIEW_NUDGE_CAP_KEY = "review-nudge-cap"
GATE_NUDGE_KEY = "gate-nudge"
REVIEW_NUDGE_KEY = "review-nudge"

#: The lane the card is held in, and the review resumes in (DRE-6273,
#: DRE-9459).
REVIEW_LANE = "In Review"

#: What every Recommendation's why ends with: the two ways to the new head
#: that lifts the hold.
NEW_HEAD_WAYS = (
    "push a fix, or write an Operator decision comment on the pull request, "
    "which starts the fix agent once on your words, and the fix it pushes is "
    "that head."
)

_BUDGET = {GATE_NUDGE_KEY: "merge-gate re-trigger",
           REVIEW_NUDGE_KEY: "review re-trigger"}

_DROP = "closing the pull request and canceling the card by hand"

# What the person decides, by what stands on the head: (question, the
# sweep's pick, why).
_FINDING_STANDS = (
    "Does the finding standing on this head stand and get fixed, or is the "
    f"change dropped, {_DROP}?",
    "Fix the finding",
    "the finding stands on this head and reviewing the same head again "
    "would say it again",
)
_RED_CHECK = (
    "Is the red check holding the merge to be fixed, or is the change "
    f"dropped, {_DROP}?",
    "Fix the red check",
    "the review approved this head and only the red check stands between it "
    "and the merge",
)
_NO_VERDICT = (
    "Will a person read the pull request themselves and say what to change, "
    f"or is the change dropped, {_DROP}?",
    "Read the pull request and say what to change",
    "no review verdict is bound to this head, so a person's reading is what "
    "it lacks",
)


#: What `reconcile.standing_verdict` appends when the newest verdict names an
#: earlier commit than the head.
_EARLIER_HEAD = "from earlier head"


def _token(verdict: str | None) -> str:
    """The verdict word `reconcile.standing_verdict` leads with — APPROVE,
    REQUEST_CHANGES, PASS, FAIL, SKIP — or `none`. A verdict written about an
    earlier head is `none` here: it is not bound to this head, so it neither
    approves it nor stands a finding on it. The Finding still quotes it as
    the sweep gave it."""
    if _EARLIER_HEAD in (verdict or ""):
        return "none"
    words = (verdict or "").split()
    return words[0] if words else "none"


def _ask(critic: str, verifier: str) -> tuple:
    if _token(critic) == "REQUEST_CHANGES" or _token(verifier) == "FAIL":
        return _FINDING_STANDS
    if _token(critic) == "APPROVE":
        return _RED_CHECK
    return _NO_VERDICT


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}" if n == 1 else f"{n} {noun}s"


def _listed(names) -> str:
    names = list(names)
    if len(names) < 3:
        return " and ".join(names)
    return ", ".join(names[:-1]) + f" and {names[-1]}"


def _finding(*, head, tag, critic, verifier, spent, hours, gate_note_line,
             cap, rerun_jobs=()) -> str:
    budget = _BUDGET[tag]
    short = head[:7]
    if cap <= 0:
        rest = ("the gate has not merged it." if tag == GATE_NUDGE_KEY
                else "no critic verdict is bound to this head.")
        what = (f"There is no {budget} budget on head {short} because the cap "
                "is off: REVIEW_NUDGE_CAP is 0, so the sweep re-triggers "
                f"nothing, and {rest}")
    else:
        took = (f"the sweep spent {_count(spent, 're-trigger')} over "
                f"{hours:.1f}h")
        did = ("on the merge gate, and the gate declined to merge on those "
               "re-triggers." if tag == GATE_NUDGE_KEY else
               "on the review, and no critic verdict bound to this head came "
               "back.")
        what = f"The {budget} budget is spent on head {short}: {took} {did}"
    parts = [what, f"Standing on it: critic {critic}, verifier {verifier}."]
    if tag == GATE_NUDGE_KEY and (gate_note_line or "").strip():
        parts.append("The gate's newest hold note on the pull request reads "
                     f"\"{gate_note_line.strip()}\".")
    if rerun_jobs:
        # DRE-9191: the cap re-ran these once, as stopped rather than failed,
        # and they are still not green — so the question is a real one.
        parts.append(f"Still not green: {_listed(rerun_jobs)}, each re-run "
                     "once at the cap because it had been stopped rather than "
                     "failed.")
    if cap > 0:
        parts.append("The sweep has stopped re-triggering, because "
                     f"{_count(cap, 'window')} on the same head is a stall, "
                     "not a slow round.")
    return " ".join(parts)


def escalation(*, card, pr_number, head, tag, critic, verifier, spent, hours,
               gate_note_line, cap,
               rerun_jobs=()) -> console_escalation.Escalation:
    """The one reading of the evidence both texts render. `rerun_jobs` names
    the jobs the cap re-ran once on this head and found still not green
    (DRE-9191); empty, the Finding reads as before."""
    if tag not in _BUDGET:
        raise ValueError(f"unknown re-trigger tag {tag!r}; expected "
                         f"{GATE_NUDGE_KEY!r} or {REVIEW_NUDGE_KEY!r}")
    question, pick, reason = _ask(critic, verifier)
    return console_escalation.Escalation(
        finding=_finding(head=head, tag=tag, critic=critic, verifier=verifier,
                         spent=spent, hours=hours,
                         gate_note_line=gate_note_line, cap=cap,
                         rerun_jobs=rerun_jobs),
        question=question,
        recommendation=pick,
        why=f"{reason} — the hold lifts only on a new head, so "
            f"{NEW_HEAD_WAYS}",
    )


def _way_back(card) -> str:
    return (
        f"{card} is held {REVIEW_LANE} for the operator, and the sweep "
        "re-triggers nothing more on this head. The hold lifts on its own once "
        "a new head lands on the pull request — the fix you push, or the one "
        "the fix agent pushes on your Operator decision — and the decision "
        f"alone lifts nothing. Dropping the change means {_DROP}: the cancel "
        "is what lifts the hold, and no comment on this card or the pull "
        "request does it."
    )


def _key(head: str) -> str:
    return f"{REVIEW_NUDGE_CAP_KEY} @{head}"


def compose(*, card, pr_number, head, tag, critic, verifier, spent, hours,
            gate_note_line, cap, rerun_jobs=()) -> str:
    """The Linear comment the review cap posts on the card it holds In
    Review for the operator (DRE-9459)."""
    lines = console_escalation.render(escalation(
        card=card, pr_number=pr_number, head=head, tag=tag, critic=critic,
        verifier=verifier, spent=spent, hours=hours,
        gate_note_line=gate_note_line, cap=cap, rerun_jobs=rerun_jobs))
    notice = f"🚨 {REVIEW_NUDGE_CAP_KEY} PR #{pr_number} @{head}:"
    return "\n\n".join((notice, lines, _way_back(card), _key(head)))


def _blocker(lines, way_back, pr_number, head) -> str:
    answer = ("To answer here, comment on this pull request opening with: "
              f"{fix_context.DECISION_EXAMPLE}")
    blocker = (f"{fix_context.BLOCKER_PREFIX} {REVIEW_NUDGE_CAP_KEY} "
               f"PR #{pr_number} @{head}:")
    return "\n\n".join((blocker, lines, way_back, answer, _key(head)))


def pr_blocker(*, card, pr_number, head, tag, critic, verifier, spent, hours,
               gate_note_line, cap, rerun_jobs=()) -> str:
    """The fix-loop blocker the same hold posts on the pull request."""
    lines = console_escalation.render(escalation(
        card=card, pr_number=pr_number, head=head, tag=tag, critic=critic,
        verifier=verifier, spent=spent, hours=hours,
        gate_note_line=gate_note_line, cap=cap, rerun_jobs=rerun_jobs))
    return _blocker(lines, _way_back(card), pr_number, head)


# --------------------------------------------------------------------------- #
# the proof-record variant (DRE-6841)                                          #
# --------------------------------------------------------------------------- #

#: What the gate's decline reason opens with when a proof record's unmet rows
#: are what hold it — `proof_dispatch.NOT_PROVEN`, restated for the reason the
#: keys above are; the tests hold the two equal.
NOT_PROVEN = "proof record not proven:"

#: The gate's hold note up to the head it names, and what follows the head.
_DECLINED_AT = "Merge gate: declined @"
_REASON_AFTER = " — "

_DROP_RECORD = "closing the pull request and canceling the card by hand"

# What the operator decides about a proof record at the cap: (question, the
# sweep's pick, why). The two questions are the card's contract, word for word.
_NOT_PROVEN_ROWS = (
    "Accept the unmet rows by operator decision, record the event with "
    "proof-observed, or drop the record?",
    "Record the event with proof-observed",
    "the gate declined the record only because rows are unmet, and an "
    "observed event proves a row where an operator decision only accepts it; "
    "accept the rows when the event cannot happen, and drop the record when "
    "it should not ship",
)
_START_AGAIN = (
    "Start the review again by hand, push the record to a new head, or drop "
    "the record?",
    "Start the review again by hand",
    "the budget was spent on reviews that never answered on this head, so "
    "there is no unmet row to accept, and one review started by hand is the "
    "shortest way to an answer",
)
_PUSH_AGAIN = (
    _START_AGAIN[0],
    "Push the record to a new head",
    "the gate declined this head for a reason other than unmet rows, and a "
    "new head is what the gate and the review read again",
)


def declined_not_proven(gate_note_line: str | None, head: str) -> bool:
    """Is `gate_note_line` the gate declining the record AT `head` as not
    proven — `Merge gate: declined @<head> — proof record not proven: …`?
    A decline at an earlier head says nothing about this one."""
    _, found, rest = (gate_note_line or "").partition(_DECLINED_AT)
    sha, after, reason = rest.partition(_REASON_AFTER)
    return bool(found and after and head) and sha.strip() == head \
        and reason.startswith(NOT_PROVEN)


def _ask_record(*, head, critic, gate_note_line) -> tuple:
    if declined_not_proven(gate_note_line, head):
        return _NOT_PROVEN_ROWS
    if _token(critic) == "none":
        return _START_AGAIN
    return _PUSH_AGAIN


def proof_record_escalation(*, card, pr_number, head, tag, critic, verifier,
                            spent, hours, gate_note_line,
                            cap) -> console_escalation.Escalation:
    """The one reading of a proof record's evidence both its texts render."""
    if tag not in _BUDGET:
        raise ValueError(f"unknown re-trigger tag {tag!r}; expected "
                         f"{GATE_NUDGE_KEY!r} or {REVIEW_NUDGE_KEY!r}")
    question, pick, reason = _ask_record(head=head, critic=critic,
                                         gate_note_line=gate_note_line)
    parts = [f"Pull request #{pr_number} is a proof record."]
    if _token(critic) == "none":
        parts.append(f"There is no critic verdict at {head[:7]}.")
    parts.append(_finding(head=head, tag=tag, critic=critic, verifier=verifier,
                          spent=spent, hours=hours,
                          gate_note_line=gate_note_line, cap=cap))
    return console_escalation.Escalation(
        finding=" ".join(parts),
        question=question,
        recommendation=pick,
        why=f"{reason} — the hold lifts only on a new head of the record, "
            f"and {card} stays {REVIEW_LANE} until then",
    )


def _way_back_record(card) -> str:
    return (
        f"{card} is held In Review for the operator, and the sweep "
        "re-triggers nothing more on this head. The hold lifts on its own "
        "once a new head lands on the pull request — a row accepted or "
        "reworded and pushed — and no comment on this card or the pull "
        f"request lifts it. Dropping the record means {_DROP_RECORD}: the "
        "cancel is what lifts the hold."
    )


def compose_proof_record(*, card, pr_number, head, tag, critic, verifier,
                         spent, hours, gate_note_line, cap) -> str:
    """The Linear comment the review cap posts on a proof record's card,
    which it holds In Review instead of parking (DRE-6841)."""
    lines = console_escalation.render(proof_record_escalation(
        card=card, pr_number=pr_number, head=head, tag=tag, critic=critic,
        verifier=verifier, spent=spent, hours=hours,
        gate_note_line=gate_note_line, cap=cap))
    notice = f"🚨 {REVIEW_NUDGE_CAP_KEY} PR #{pr_number} @{head}:"
    return "\n\n".join((notice, lines, _way_back_record(card), _key(head)))


def pr_blocker_proof_record(*, card, pr_number, head, tag, critic, verifier,
                            spent, hours, gate_note_line, cap) -> str:
    """The fix-loop blocker the same hold posts on the proof record's pull
    request, so a person's Operator decision has a blocker to answer."""
    lines = console_escalation.render(proof_record_escalation(
        card=card, pr_number=pr_number, head=head, tag=tag, critic=critic,
        verifier=verifier, spent=spent, hours=hours,
        gate_note_line=gate_note_line, cap=cap))
    return _blocker(lines, _way_back_record(card), pr_number, head)


# --------------------------------------------------------------------------- #
# the rejected-carry variant (DRE-10802)                                       #
# --------------------------------------------------------------------------- #

# What the operator decides about a branch the gate holds because it carries
# work the critic rejected on a pull request closed without merging
# (DRE-10779): (question, the sweep's pick, why). Rebuilding is a person's
# pick because the two routes land different work on main — the closed pull
# request's later work, or none of it.
_REBUILD = (
    "Is the branch rebuilt as the gate's note says, or is the change "
    f"dropped, {_DROP}?",
    "Rebuild the branch as the gate's note says",
    "only a new head clears this hold — the branch made to carry the closed "
    "pull request's final head, or rebuilt without that pull request's "
    "commits — and which of the two lands the right work on main is yours to "
    "say",
)


#: The words that tell the rejected-carry question from the review cap's
#: others on a card or pull request already asked (DRE-10802): a hold
#: finished on a later sweep says what the first half of it said.
REJECTED_CARRY_FINDING = (
    "because the branch carries work the critic rejected on a pull request "
    "closed without merging")

_NOTE_OPENS = "The gate's note on the pull request reads \""
_NOTE_CLOSES = "\". The sweep "


def rejected_carry_note_in(text) -> str | None:
    """The gate's note a rejected-carry question already posted quotes, or
    None when `text` is another variant of the review cap's question."""
    text = text or ""
    if REJECTED_CARRY_FINDING not in text:
        return None
    line = next((ln for ln in text.split("\n") if _NOTE_OPENS in ln), "")
    start = line.find(_NOTE_OPENS)
    end = line.rfind(_NOTE_CLOSES)
    if start < 0 or end < start + len(_NOTE_OPENS):
        return None
    return line[start + len(_NOTE_OPENS):end]


def _spent_on_head(spent) -> str:
    """What the sweep spent on the head before it read the note. `spent`
    counts the review's and the merge gate's re-trigger receipts on the head
    together. The loop reads the note before it spends, so a head first seen
    held this way spent nothing; a head held first in the open form, or
    nudged for its review before a critic verdict was bound to it, spent
    what its receipts say."""
    if not spent:
        return ("The sweep held it on the first pass, and no re-trigger was "
                "spent on this head")
    plural = "" if spent == 1 else "s"
    return (f"The sweep spent {spent} re-trigger{plural} on this head before "
            "it read the gate's note, and it spends no more")


def rejected_carry_escalation(*, card, pr_number, head, critic, verifier,
                              carried_note,
                              spent=0) -> console_escalation.Escalation:
    """The one reading both rejected-carry texts render. `carried_note` is the
    first line of the gate's stack note bound to `head`
    (`reconcile.rejected_carry_hold`). `spent` is the re-trigger receipts
    already on the card for this head, the review's and the gate's together,
    so the Finding says what the record says."""
    question, pick, reason = _REBUILD
    finding = " ".join((
        f"The merge gate holds head {head[:7]} of pull request #{pr_number} "
        f"{REJECTED_CARRY_FINDING}.",
        f"Standing on it: critic {critic}, verifier {verifier}.",
        "The gate's note on the pull request reads "
        f"\"{(carried_note or '').strip()}\".",
        f"{_spent_on_head(spent)}: the same head reads the same commits and "
        "holds again.",
    ))
    return console_escalation.Escalation(
        finding=finding,
        question=question,
        recommendation=pick,
        why=f"{reason}; the hold lifts only on a new head, so {NEW_HEAD_WAYS}",
    )


def _way_back_carry(card) -> str:
    return (
        f"{card} is held {REVIEW_LANE} for the operator, and the sweep "
        "re-triggers nothing on this head. The hold lifts on its own once a "
        "new head lands on the pull request. The two routes the gate's note "
        "names are not the same work. To merge the closed pull request's "
        "final head into this branch only adds commits: the fix agent does "
        "that once on your Operator decision naming that route, and the head "
        "it pushes lifts the hold. To rebuild this branch without that pull "
        "request's commits rewrites its history, which needs a force-push "
        "the fix agent does not have: that route is a person's push, and an "
        "Operator decision naming it will not produce a head. When the note "
        "says the hold clears only on a rebuild, the closed pull request's "
        "final head is the rejected commit, and only a person's push clears "
        "it. The decision alone lifts nothing. Dropping the change means "
        f"{_DROP}: the cancel is what lifts the hold, and no comment on this "
        "card or the pull request does it."
    )


def compose_rejected_carry(*, card, pr_number, head, critic, verifier,
                           carried_note, spent=0) -> str:
    """The Linear comment the review lane posts on the card it holds In
    Review for a rejected carry (DRE-10802) — the review cap's notice and
    key, so the once-per-head checks read it unchanged."""
    lines = console_escalation.render(rejected_carry_escalation(
        card=card, pr_number=pr_number, head=head, critic=critic,
        verifier=verifier, carried_note=carried_note, spent=spent))
    notice = f"🚨 {REVIEW_NUDGE_CAP_KEY} PR #{pr_number} @{head}:"
    return "\n\n".join((notice, lines, _way_back_carry(card), _key(head)))


def pr_blocker_rejected_carry(*, card, pr_number, head, critic, verifier,
                              carried_note, spent=0) -> str:
    """The fix-loop blocker the same hold posts on the pull request, so a
    person's Operator decision starts the fix agent once on those words."""
    lines = console_escalation.render(rejected_carry_escalation(
        card=card, pr_number=pr_number, head=head, critic=critic,
        verifier=verifier, carried_note=carried_note, spent=spent))
    return _blocker(lines, _way_back_carry(card), pr_number, head)
