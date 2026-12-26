#!/usr/bin/env python3
"""A review that could not run, sent again once its cause clears (DRE-10708,
stdlib only).

Origin (2026-12-14). After a Claude outage from 6:47 to 7:47 AM PT, about 14
DeltaSolv reviews were re-sent by hand. `reconcile.recover_crashed_reviews`
re-runs a crashed review once per head, usually within 15 minutes, while the
cause is still there; when that retry dies too, a head with no evidence note
and no limit marker gets one `reviewer-down` report on its card, and nothing
ever sent its review again.

This module is the decision behind the missing step and nothing else: pure
functions over the pull request's comments, no I/O, in the shape of
`stale_merge_ref.py`. The sweep is the caller. For a card's pull request it
consults this only for a head `_report_crashed_review_cap` returned a `Capped`
row for — after the runner-environment hold, after limit recovery and after
the report. For a Dependabot pull request, which has no card and none of
those, `review_dependabot_prs` asks as soon as a dispatched review ends with
no verdict: it says once that it waits (`wait_note`), and `revoked` never
waits there, because nothing resets it. `renewed` is no limit, so it is
retried there as a crash is.

THE NOTICE. When the critic cannot run, `scripts/post_verdict.sh` posts the
could-not-run notice: its first line carries
`medic_classify.CRITIC_NEUTRAL_MARKER`, and branch 9 names the wall
`death_cause.py` read — `throttled`, `capped` or `revoked` — or carries the
`review-ended: token-renewed-mid-review` line (`renewed`, DRE-9865). The
sweep hands over the critic's own comments only (`critic_comments`,
DRE-1998), so a notice anybody else wrote is invisible.

BOUND BY TIME. A notice names no head sha, and a review that ended
`cancelled` or `timed_out` posts none, so the newest notice on a pull request
can belong to an older head or an older crash. A notice counts only when it
was posted after the head's newest `crashed-review-redispatch` receipt (a
Dependabot head's is `dependabot-review-dispatch`) and,
when there is one, after its newest note of this act (`bound_notice`). A head
with no bound notice has no cause, and nothing is sent.

WHICH SIGNAL CLEARS WHICH CAUSE (`cleared`):

  * a critic verdict in the repository after the notice — a Claude run that
    worked — clears every cause, `revoked` included;
  * the stated reset passing clears `capped` with a stated reset, and the
    hour never does: a retry before the reset meets the same wall;
  * `REVIEW_RESEND_WAIT_MINUTES` since the notice clears `throttled`,
    `renewed` and `capped` with no stated reset. It matters when every review
    in the repository is stuck, so no verdict can arrive. It never clears
    `revoked`: nothing resets a refused credential, and a verdict is the
    proof a new one is in place.

At most `REVIEW_RESEND_CAP` re-sends per head, counted by the sweep from the
sha-bound notes any worker-pool slot posted; a new commit starts afresh.
"""

from __future__ import annotations

import os
import re
import sys
from datetime import UTC, datetime, timedelta
from typing import Iterable, NamedTuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import medic_classify  # noqa: E402
import reviewer_down  # noqa: E402

#: The note's tag: `review-resend-after-clear @<head sha>:` opens the note,
#: and the tag plus the full sha is the per-head count. It contains neither
#: `crashed-review-redispatch` nor `runner-environment-hold`, so the retry's
#: count and the hold's reading are what they were before a re-send.
TAG = "review-resend-after-clear"
#: The act's name in `config/pipeline-acts.json`.
ACT = "review-resent-after-cause-cleared"
#: Re-sends per head sha.
REVIEW_RESEND_CAP = 2
#: What opens the note that a review waits (`wait_note`). Read back so each
#: cut-off is said once; no act, so it is a key and not a tag.
WAIT_KEY = "review-waits-for-limit"
#: Signal 3: minutes since the bound notice.
REVIEW_RESEND_WAIT_MINUTES = 60

THROTTLED = "throttled"
CAPPED = "capped"
REVOKED = "revoked"
RENEWED = "renewed"

VERDICT_SIGNAL = "verdict"
RESET_SIGNAL = "reset"
HOUR_SIGNAL = "hour"

RESEND = "resend"
WAIT = "wait"
SPENT = "spent"
#: No bound notice, or one naming no cause this reads: today's path.
NO_CAUSE = "no-cause"

#: Branch 9's sentence, word for word.
_WALL = re.compile(
    r"death_cause\.py read the execution records as `(throttled|capped|revoked)`"
)
#: `The limit resets at <YYYY-MM-DD HH:MM> UTC, and a retry …` — the text up
#: to the comma that follows `UTC`, never a match that expects a full stop.
_RESET = re.compile(r"The limit resets at (\d{4}-\d{2}-\d{2} \d{2}:\d{2}) UTC,")
_RESET_SAID = "The limit resets at "


class Cause(NamedTuple):
    """What stopped the review, read off its notice."""

    word: str
    #: The stated reset for `capped`, or None.
    reset: datetime | None = None


class Decision(NamedTuple):
    """What the sweep does about one head on the reviewer-down path."""

    action: str
    cause: Cause | None = None
    #: The signal that cleared the cause, for `resend`; "" otherwise.
    signal: str = ""
    #: When the bound notice was posted; "" when there is none.
    notice_at: str = ""


def _when(stamp: str) -> datetime | None:
    """A comment's `createdAt` as an aware time, or None."""
    try:
        when = datetime.fromisoformat((stamp or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    return when if when.tzinfo else when.replace(tzinfo=UTC)


def is_notice(body: str | None) -> bool:
    """Does the comment's FIRST line carry the could-not-run marker?"""
    first = (body or "").split("\n", 1)[0]
    return medic_classify.CRITIC_NEUTRAL_MARKER in first


def cause_of(body: str | None) -> Cause | None:
    """The cause a could-not-run notice names, or None.

    `renewed` first: `post_verdict.sh` lets it win over every wall, and such
    a body carries no backticked cause word. A `capped` notice that says the
    limit resets but whose time cannot be read answers None — guessing the
    reset away would let the hour send a review into the same wall."""
    if not is_notice(body):
        return None
    if reviewer_down.renewed_mid_review(body or ""):
        return Cause(RENEWED)
    wall = _WALL.search(body or "")
    if wall is None:
        return None
    word = wall.group(1)
    if word != CAPPED or _RESET_SAID not in body:
        return Cause(word)
    reset = _RESET.search(body)
    if reset is None:
        return None
    try:
        when = datetime.strptime(reset.group(1), "%Y-%m-%d %H:%M").replace(tzinfo=UTC)
    except ValueError:
        return None
    return Cause(CAPPED, when)


def bound_notice(comments: Iterable[tuple[str, str]],
                 since: Iterable[str]) -> tuple[str, str] | None:
    """The newest could-not-run notice posted after every time in `since`,
    as `(createdAt, body)`, or None.

    `comments` are the critic's own, `(createdAt, body)`. `since` holds the
    head's newest `crashed-review-redispatch` receipt time and its newest
    note of this act ("" for none). With no time at all nothing is bound:
    a head on the reviewer-down path always carries the receipt."""
    floor = max((t for t in (_when(s) for s in since if s) if t), default=None)
    if floor is None:
        return None
    bound = None
    for at, body in comments:
        when = _when(at)
        if when is None or when <= floor or not is_notice(body):
            continue
        if bound is None or when > bound[0]:
            bound = (when, (at, body))
    return bound[1] if bound else None


def cleared(cause: Cause, notice_at: str, verdict_at: str, now: datetime) -> str:
    """The signal that says `cause` has cleared, or "" while it stands."""
    notice = _when(notice_at)
    if notice is None:
        return ""
    verdict = _when(verdict_at)
    if verdict is not None and verdict > notice:
        return VERDICT_SIGNAL
    if cause.word == REVOKED:
        return ""
    if cause.word == CAPPED and cause.reset is not None:
        return RESET_SIGNAL if now >= cause.reset else ""
    if now - notice >= timedelta(minutes=REVIEW_RESEND_WAIT_MINUTES):
        return HOUR_SIGNAL
    return ""


def decide(notice: tuple[str, str] | None, *, verdict_at: str, now: datetime,
           sent: int, cap: int = REVIEW_RESEND_CAP) -> Decision:
    """`resend` naming its signal, `wait`, `spent` once `cap` re-sends stand
    for the head, or `no-cause` when there is nothing to read.

    `notice` is `bound_notice`'s answer, `verdict_at` the repository's newest
    critic verdict ("" for none), `sent` the head's re-sends so far."""
    if sent >= cap:
        return Decision(SPENT)
    if notice is None:
        return Decision(NO_CAUSE)
    at, body = notice
    cause = cause_of(body)
    if cause is None:
        return Decision(NO_CAUSE, notice_at=at)
    signal = cleared(cause, at, verdict_at, now)
    return Decision(RESEND if signal else WAIT, cause, signal, at)


def _signal_words(decision: Decision) -> str:
    if decision.signal == VERDICT_SIGNAL:
        return "a critic verdict has landed in this repository since it stopped"
    if decision.signal == RESET_SIGNAL and decision.cause and decision.cause.reset:
        return (f"the usage limit's stated reset, "
                f"{decision.cause.reset:%Y-%m-%d %H:%M} UTC, has passed")
    return "an hour has passed since its could-not-run notice"


def note(sha: str, decision: Decision, k: int, cap: int = REVIEW_RESEND_CAP) -> str:
    """The pull request note for the `k`th re-send: one line of prose. The
    caller composes it with `pipeline_act.receipt`, which adds the trailer."""
    word = decision.cause.word if decision.cause else "unknown"
    return (f"{TAG} @{sha}: the review of this head could not run ({word}) "
            f"and was sent again because {_signal_words(decision)}, {k} of {cap}")


def wait_note(sha: str, decision: Decision, reset: str = "") -> str:
    """What a Dependabot pull request says while its review waits. `reset` is
    the stated reset as a person reads it, "" when the notice states none."""
    when = (f"once the limit resets, at {reset}" if reset
            else f"about {REVIEW_RESEND_WAIT_MINUTES} minutes after it stopped")
    word = decision.cause.word if decision.cause else "unknown"
    return (f"⏳ {WAIT_KEY} @{sha}: the review of this head was cut off by a limit "
            f"({word}), not by a fault in the reviewer. The sweep sends it again "
            f"{when}, or sooner if another review here finishes first. After two "
            "tries, a person has to send it.")


def log_line(number: int, sha: str, decision: Decision, sent: int,
             cap: int = REVIEW_RESEND_CAP) -> str:
    """The sweep's one line for a head this decided to leave alone."""
    head = f"{TAG}: PR #{number} head {sha[:8]}"
    if decision.action == SPENT:
        return f"{head} — {sent} of {cap} re-sends spent; nothing more is sent"
    word = decision.cause.word if decision.cause else ""
    return (f"{head} — could not run ({word}) and the cause has not cleared; "
            f"waiting ({sent} of {cap} re-sends spent)")
