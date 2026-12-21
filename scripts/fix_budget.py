#!/usr/bin/env python3
"""Decide what a dispatched fix run may do on a held PR (DRE-2813).

Origin (2026-08-29, PR #199 / DRE-2721): the two documented ways to release a
held PR cancelled each other out, and doing both left the PR held forever with
no notice.

    04:17:37  🛑 Fix budget exhausted — held for a human decision
    15:27:14  a human posts **Operator decision** — the sweep is now armed
    15:29:35  a hand `workflow_dispatch` of agent-fix: the budget is still
              spent, so the run fixes nothing and concludes `success`
    15:29:46  that run posts a FRESH 🛑 hold as the worker bot
    15:33:55  reconcile.restart_answered_blockers sees a worker-bot comment
              newer than the answer and correctly stands down — permanently

Every component behaved as designed. What was wrong is that a dispatch which
could not do any work still manufactured a bot comment that outranked a
standing answer, and it punished exactly the right instinct: answering AND
pushing the button left the operator worse off than answering alone.

WHAT "BUDGET LEFT" MEANS, in fix mode (DRE-2817). It used to mean "fewer
than three attempt markers on the thread". It now means the loop has not had
`fix_convergence.STOP_BUDGET` CONSECUTIVE non-converging review rounds and
has not reached `fix_convergence.CEILING` attempts. A round that finds
something new, leaves the earlier fixes holding and stays in scope spends
nothing; a round that re-finds an earlier defect or reports a regression
spends one, so a circling loop now stops at two attempts where it used to
get three. A streak of rounds that said nothing either way spends
`fix_convergence.SILENCE_BUDGET` instead (DRE-6533), so it stops at three,
as the retired counter did, under the stop name `silence`. Everything below is unchanged by that: the operator-decision
re-arm, the hand-dispatch noop, and the conflict budget (five rounds,
counted by attempt — main moving under a branch is not a convergence
question and the two budgets have been separate since PR #13).

A REFUSED CONFLICT ROUND (DRE-10750). The pre-push guard refuses a conflict
round's commit that is not a real merge with the base
(`conflict_push_guard.py`), or since DRE-10810 a merged result that fails
the repo's declared check (`conflict_round_check.py`, whose refusal line
opens the same way), and the Report then posts one
`⛔ Conflict round N refused:` line instead of a round marker. Such a round
pushed nothing, so it spends none of the five rounds and the next one reuses
its number. What bounds a loop of them is their own count: at
`conflict_push_guard.REFUSAL_LIMIT` (two) worker-authored refusal lines the
conflict loop stops with STOPPED_BY=refused and holds for a person, through
the same hold path and the same operator-decision re-arm as the budget stop.
After an answer, a refusal line uses the attempt it bought just as a round
marker does.

THE RULE, in one place, read by the fix job through the CLI below:

  * budget left            → run (unchanged)
  * budget spent, no answer standing or already used
                           → hold (unchanged: the 🛑 the workflow posts)
  * budget spent, an answer the loop has not acted on, dispatched BY HAND
                           → noop. Post no hold. Post one tagged notice
                             (fix_context.NOOP_TAG) that the arming rule
                             ignores, saying the sweep owns this restart.
  * budget spent, an answer the loop has not acted on, dispatched by the
    pipeline (the reconcile sweep, github-actions)
                           → run, on ONE re-armed attempt. Without this the
                             restart the noop defers to would itself find the
                             budget spent and repeat the same hold, and "the
                             sweep will act" would be a promise the loop
                             cannot keep. Exactly one: a further attempt after
                             the same answer holds again, so an answer buys
                             one attempt the way it buys one dispatch.

Hand-vs-pipeline is the caller's to determine; the workflow reads it from the
event (`gh workflow run` under a workflow's github.token initiates as
`github-actions` — DRE-2053), never from anything a commenter can write.

Contract with agent-fix.yml:
  argv: decide --comments-file (the raw REST payload of
    GET /repos/{repo}/issues/{pr}/comments — flat, or the array-of-pages
    `gh api --paginate --slurp` emits) --worker-login --mode fix|conflict
    --hand-dispatch true|false --pr N [--critic-login L] [--env-out F]
    [--note-out F] [--summary-out F] [--classification-out F].
  --env-out    shell-sourceable ACTION/ATTEMPT/ATTEMPTS/REARMED/POST and
               STOPPED_BY/NONCONVERGING/STOP/CEILING lines, every value from
               a fixed vocabulary (a word or an integer), so sourcing it can
               never execute thread text. STOPPED_BY is `none` or the stop's
               name — in fix mode `ceiling`, `non-convergence` (a streak that
               declared circling) or `silence` (a streak of rounds that said
               nothing, DRE-6533), in conflict mode `budget` — and
               resolve_fix_pr.sh and the Linear note each word the hold by it.
               Conflict mode's other stop is `refused` (DRE-10750): REFUSED
               carries how many refusal lines the thread holds.
               STOP stays `fix_convergence.STOP_BUDGET`.
  --note-out   the PR comment body to post, EMPTY when nothing should be
               posted (the notice is idempotent per answer).
  --classification-out
               the one-line convergence receipt (DRE-2817), appended to the
               attempt marker on a run and to the hold on a stop, so the
               pull request records every round's classification and "why
               did this stop" needs no reading of four verdicts. EMPTY in
               conflict mode, which is not a convergence question.
  --summary-out the one-line run-record note; on a refusal it opens with
               "NO WORK DONE:" so a dispatch that did nothing cannot read as
               a plain success.
  exit 0 = decided; exit 2 = malformed input (loud — a silently absent thread
    is how a held PR looks exactly like an unanswered one).

  argv: no-push --mode fix|conflict --attempt N --head SHA
    --reason-file F --run-url U --out F (DRE-4849).
  --out        the "pushed no new commit" escalation body, composed by
               no_push_body. An absent or blank reason file is no reason.

  argv: committed-not-pushed --attempt N --head PRE_SHA --commit SHA
    [--status S] --error-file F [--artifact A] --run-url U
    [--delivery dispatched|failed|skipped] [--delivery-reason-file F]
    [--note-file F] [--pr-state STATE] [--hold] --out F (DRE-6351).
  --out        the tagged marker a run posts when it committed and GitHub
               refused the push, composed by committed_not_pushed_body; with
               --hold, the cap's hold, composed by committed_not_pushed_hold.
               GitHub's words, the handoff's reason and the agent's note all
               travel by file. An empty --artifact means no patch was written.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Optional

import conflict_push_guard
import fix_context
import fix_convergence
import fix_dead_run
import secret_shapes

# The two budgets, kept separate on purpose (the PR #13 lesson): conflict
# churn from main moving must not consume the review budget. The markers are
# the comment bodies the Report step posts, counted by the worker identity
# only (DRE-1995 — a planted marker must never burn a budget).
#
# The number beside each marker is the ATTEMPT CEILING. For conflict mode it
# is the whole budget, unchanged. For fix mode it is only the runaway
# backstop since DRE-2817 — what normally stops that loop is consecutive
# non-convergence, decided by fix_convergence, and the ceiling exists so a
# loop that keeps producing new findings forever still ends.
BUDGETS = {
    "fix": ("🔧 Fix attempt", fix_convergence.CEILING),
    "conflict": ("🔀 Conflict resolution", 5),
}

# The conflict round's not-started notes (DRE-10760, DRE-10791) share one
# first-line prefix; the draft note is the one that goes on with these words.
CONFLICT_NOT_STARTED = "⏸️ Conflict round not started:"
DRAFT_CONFLICT_NOTE = CONFLICT_NOT_STARTED + " this pull request is a draft"


def is_draft_conflict_note(body: Optional[str]) -> bool:
    """True when a comment's first line is DRE-10791's draft waiting note."""
    return fix_context.first_line(body).startswith(DRAFT_CONFLICT_NOTE)


def draft_conflict_note_standing(comments, is_bot) -> bool:
    """True when a conflicted draft's waiting note is already said (DRE-10791).

    The ONE reader of it, asked by `resolve_fix_pr.sh` step 6b before it posts
    the note and by reconcile's conflict sweep before it dispatches a draft at
    all, so the sweep stops exactly where the run would have posted nothing.
    `is_bot(comment)` says who may have written it — each caller reads its own
    comment shape (REST `user.type`, the sweep's GraphQL worker pool) — and a
    person's comment never counts either way.

    Read newest first over the bot's comments whose FIRST line opens a
    not-started note or a `🔀 Conflict resolution` round marker: the note is
    standing when the newest of those is a draft note. A round that ran since,
    or a stacked or unknown note (DRE-10760) since, re-arms it once. First
    line only, so a verdict that quotes the marker in its body re-arms
    nothing."""
    marker = BUDGETS["conflict"][0]
    for c in reversed(list(comments or [])):
        if not is_bot(c):
            continue
        first = fix_context.first_line(c.get("body"))
        if first.startswith(CONFLICT_NOT_STARTED) or first.startswith(marker):
            return first.startswith(DRAFT_CONFLICT_NOTE)
    return False


class Outcome:
    """What this dispatch may do, and what it owes the PR and the run log."""

    def __init__(self, action, attempt, attempts, rearmed, note, summary,
                 classification="", stopped_by=None, streak=0, ceiling=0,
                 refused=0):
        self.action = action          # run | hold | noop
        self.attempt = attempt        # the 1-based number of THIS attempt
        self.attempts = attempts      # markers already on the thread
        self.rearmed = rearmed        # running on an operator decision
        self.note = note              # PR comment body, or None
        self.summary = summary        # one line for the run record
        self.classification = classification  # the DRE-2817 receipt line
        self.stopped_by = stopped_by  # None | non-convergence | silence | ceiling | budget | refused
        self.streak = streak          # consecutive non-converging rounds
        self.ceiling = ceiling        # the attempt ceiling for this mode
        self.refused = refused        # conflict rounds the guard refused (DRE-10750)

    def env(self) -> str:
        return (
            f"ACTION={self.action}\n"
            f"ATTEMPT={self.attempt}\n"
            f"ATTEMPTS={self.attempts}\n"
            f"REARMED={'true' if self.rearmed else 'false'}\n"
            f"POST={'true' if self.note else 'false'}\n"
            f"STOPPED_BY={self.stopped_by or 'none'}\n"
            f"NONCONVERGING={self.streak}\n"
            f"STOP={fix_convergence.STOP_BUDGET}\n"
            f"CEILING={self.ceiling}\n"
            f"REFUSED={self.refused}\n"
        )


def _is_worker(c: dict, worker_login: str) -> bool:
    return (c.get("user") or {}).get("login") == worker_login


def count_markers(comments, worker_login: str, marker: str, start: int = 0) -> int:
    """Budget markers on the thread, WORKER-AUTHORED ONLY (DRE-1995): any
    commenter can mimic "🔧 Fix attempt" or "🔀 Conflict resolution", and a
    forged one would burn a budget and park the card. Pinned by
    tests/test_agent_fix_identity_gate.py, which follows this counter here
    from the workflow's inline jq."""
    return sum(
        1
        for c in comments[start:]
        if _is_worker(c, worker_login) and marker in (c.get("body") or "")
    )


def count_refusals(comments, worker_login: str, start: int = 0) -> int:
    """The Report's `⛔ Conflict round N refused:` lines (DRE-10750), worker-
    authored only, for the same reason as `count_markers`."""
    return sum(
        1
        for c in comments[start:]
        if _is_worker(c, worker_login)
        and conflict_push_guard.is_refusal_line(c.get("body") or "")
    )


def _index_of(comments, comment) -> int:
    return next((i for i, c in enumerate(comments) if c is comment), -1)


def _already_noticed(comments, worker_login: str, since: int) -> bool:
    return any(
        fix_context.is_noop_notice(c, worker_login) for c in comments[since + 1 :]
    )


def _notice(pr: Optional[int], standing: bool) -> str:
    """The PR comment a no-work dispatch posts INSTEAD of a repeat hold.

    It has to tell the two states of a held PR apart — "already answered, the
    sweep will act" and "still waiting for an answer" — because a repeated
    hold made the first look exactly like the second."""
    where = f"PR #{pr}" if pr else "this PR"
    if standing:
        next_step = (
            "The pipeline sweep has it: it reads your answer on its next pass "
            "and starts the fix loop for you, normally within about 15 "
            "minutes. Nothing more is needed from you."
        )
    else:
        next_step = (
            "The pipeline sweep has already picked your answer up and a fix "
            "run is on its way. Nothing more is needed from you."
        )
    return (
        f"🟡 {fix_context.NOOP_TAG}: this Agent Fix run did nothing, and that "
        "is the correct outcome.\n\n"
        f"The fix budget for {where} is spent AND an operator decision is "
        f"already standing here, so a hand dispatch has no attempt to add. "
        f"{next_step}\n\n"
        "This notice is deliberately the one comment the restart sweep "
        "ignores (DRE-2813), so it cannot cancel your answer the way a "
        "repeated hold comment would. See docs/held-pr-recovery.md."
    )


def decide(
    comments,
    worker_login: str,
    mode: str = "fix",
    hand_dispatch: bool = False,
    pr: Optional[int] = None,
    critic_login: str = fix_convergence.CRITIC_LOGIN,
) -> Outcome:
    """The whole rule (see the module docstring). Pure: every input is the
    thread, the mode and how the run was started."""
    marker, cap = BUDGETS[mode]
    attempts = count_markers(comments, worker_login, marker)
    where = f"PR #{pr}" if pr else "this PR"

    # WHAT SPENDS THE BUDGET, per mode. Fix mode measures convergence off the
    # critic's own verdicts (DRE-2817); conflict mode counts rounds, because
    # main moving under a branch says nothing about whether the work is
    # converging.
    if mode == "fix":
        state = fix_convergence.state(comments, attempts, critic_login)
        stopped_by, streak = state.stopped_by, state.streak
        budget = state.budget
        classification = state.receipt()
        spent_because = state.hold_reason()
    else:
        # A refused round pushed nothing and is no round (DRE-10750); their
        # own count bounds a loop of them.
        refused = count_refusals(comments, worker_login)
        limit = conflict_push_guard.REFUSAL_LIMIT
        streak = budget = 0
        classification = ""
        if attempts >= cap:
            stopped_by = "budget"
            spent_because = f"all {cap} rounds are spent"
        elif refused >= limit:
            stopped_by = "refused"
            spent_because = (
                f"{refused} conflict rounds were refused before anything was "
                f"pushed (the limit is {limit}): each round's ⛔ line names "
                "the commit and why, either not a real merge with the base or "
                "a result that fails the repo's declared check (DRE-10810)")
        else:
            stopped_by = None

    kw = dict(classification=classification, stopped_by=stopped_by,
              streak=streak, ceiling=cap,
              refused=refused if mode != "fix" else 0)

    if stopped_by is None:
        room = (f"round {attempts + 1} of {cap}, {cap - attempts} of {cap} "
                f"attempts left, {refused} of {limit} refusals"
                if mode != "fix"
                else f"{streak} of {budget} stop-budget "
                     f"spent, attempt {attempts + 1} of a {cap} ceiling")
        return Outcome(
            "run", attempts + 1, attempts, False, None,
            f"{mode} budget: {room} on {where}", **kw,
        )

    # Budget spent. An operator decision is new input — the human act the
    # hold was written to ask for — but only until the loop acts on it.
    decision = fix_context.operator_decision(comments, worker_login)
    after = _index_of(comments, decision) + 1 if decision is not None else 0
    used = (
        count_markers(comments, worker_login, marker, after)
        # A refused round after the answer used the attempt it bought too.
        + (count_refusals(comments, worker_login, after) if mode != "fix" else 0)
        if decision is not None
        else 0
    )
    if decision is None or used:
        why = (
            "no operator decision is standing"
            if decision is None
            else "the standing operator decision already bought an attempt"
        )
        return Outcome(
            "hold", attempts + 1, attempts, False, None,
            f"NO WORK DONE: the {mode} loop on {where} stopped because "
            f"{spent_because}, and {why} — holding for a human decision.",
            **kw,
        )

    if hand_dispatch:
        standing = fix_context.standing_decision(comments, worker_login) is not None
        at = _index_of(comments, decision)
        note = (
            None
            if _already_noticed(comments, worker_login, at)
            else _notice(pr, standing)
        )
        return Outcome(
            "noop", attempts + 1, attempts, False, note,
            f"NO WORK DONE: an operator decision is already standing on "
            f"{where} — the reconcile sweep owns this restart, so this hand "
            "dispatch changed nothing.",
            **kw,
        )

    return Outcome(
        "run", attempts + 1, attempts, True, None,
        f"{mode} budget: re-armed by an operator decision on {where} "
        f"(attempt {attempts + 1}, one per answer)",
        **kw,
    )


def no_push_body(mode: str, attempt, head: str, reason: str, run_url: str) -> str:
    """The escalation a fix run posts when it ended with no new commit.

    THE FAULT (DRE-4849, 2026-09-24): the conflict agent ended "success" with
    no push on portico #699 and #701 twice each and #687 twice, about 30 turns
    and $0.60 a run on a conflict the operator then resolved in minutes. The
    action's output is hidden and the agent-log upload had failed, so every one
    of these reached a person with no reason attached.

    In conflict mode the agent is now asked for a reason file before it ends
    without a push, and this quotes it verbatim — each line blockquoted, never
    reflowed. With no reason (absent, or only whitespace) it says the agent
    left none and names the run log, so the person at least starts there.
    Fix mode keeps today's wording: that agent already has the blocker file.
    """
    body = (
        f"🛑 Fix attempt {attempt} pushed no new commit (branch still at "
        f"`{head[:8]}`) — the reviewer will not re-run and the last verdict "
        "stands. Escalating to a human rather than leaving this PR stuck."
    )
    if mode != "conflict":
        return body
    if reason.strip():
        quoted = "\n".join(f"> {line}" if line else ">"
                           for line in reason.strip("\n").splitlines())
        return (f"{body}\n\nWhy the conflict agent did not push, in its own "
                f"words:\n\n{quoted}")
    return (f"{body}\n\nWhy the conflict agent did not push: the agent left no "
            f"reason — its run log is {run_url}")


#: What became of the `deliver-rescue` handoff, as the Report tells it (DRE-6351).
DELIVERY_DISPATCHED = "dispatched"
DELIVERY_FAILED = "failed"
DELIVERY_SKIPPED = "skipped"
DELIVERIES = (DELIVERY_DISPATCHED, DELIVERY_FAILED, DELIVERY_SKIPPED)

#: How much of GitHub's refusal is quoted — push_rescue's own one-line limit.
_REFUSAL_LIMIT = 300


def _refusal(status: str, error: str) -> str:
    """GitHub's status and words on the refused push, one clause, redacted."""
    named = f"status {status}" if str(status or "").strip() else "no HTTP status"
    words = " ".join((error or "").split())
    words = secret_shapes.SHAPES["github-token"].sub("<redacted>", words)
    words = words.replace("`", "'")[:_REFUSAL_LIMIT]
    return f"{named}: `{words}`" if words else f"{named}, and gave no words for it"


def _kept(artifact: str, run_url: str) -> str:
    if artifact:
        return f"The commits are saved in artifact `{artifact}` on this run: {run_url}"
    return ("The `Push rescue` step wrote no patch, so this run kept no copy of "
            f"the commit: {run_url}")


def committed_not_pushed_body(attempt, head: str, commit: str, *, status: str = "",
                              error: str = "", artifact: str = "", run_url: str = "",
                              delivery: str = DELIVERY_SKIPPED,
                              delivery_reason: str = "", note: str = "",
                              pr_open: bool = False) -> str:
    """The one comment a fix run posts when it committed and GitHub refused the push.

    THE FAULT (DRE-6351): the DRE-4883 run ended on a blocker written after its
    push answered 401 and was parked as `🛑 Fix attempt N blocked`, and the
    DRE-3898 run left no file and was parked as `pushed no new commit`. Both
    had a commit. Both were final, because the sweep reads a park as the end.

    The first line opens with the tag and carries `head still at <sha8>`: the
    Report counts the cap off it, and the reconcile sweep compares it against
    the pull request's head (DRE-6352). It names the three mechanisms that
    exist — the `Push rescue` step, the artifact and the `deliver-rescue`
    follow-up — and the agent's own words as its note, never as an
    escalation. It is no `🔧 Fix attempt` marker, so no attempt is spent.

    On an open pull request the closing says what happens if the delivery
    does not land: the reconcile sweep's `redispatch_committed_not_pushed`
    restarts the fix loop once after COMMITTED_NOT_PUSHED_WAIT_MINUTES
    (DRE-6352). It no longer asks a person to restart it by hand — a hand
    dispatch beside the sweep's would put two fix runs on one branch.
    """
    parts = [
        f"{fix_dead_run.COMMITTED_NOT_PUSHED_TAG}: fix attempt {attempt} finished "
        f"its fix and GitHub refused the push — head still at {head[:8]}",
        f"The run holds commit `{commit[:8]}`, and this pull request's branch "
        f"does not. The `Push rescue` step pushed it and GitHub refused with "
        f"{_refusal(status, error)}.",
        _kept(artifact, run_url),
    ]
    if delivery == DELIVERY_DISPATCHED:
        parts.append("The `deliver-rescue` follow-up was dispatched: it applies "
                     "that artifact onto this pull request's own branch if the "
                     "branch has not moved.")
    elif delivery == DELIVERY_FAILED:
        reason = " ".join((delivery_reason or "").split())[:_REFUSAL_LIMIT]
        parts.append("The `deliver-rescue` follow-up could not be dispatched: "
                     f"{reason or 'no reason given'}.")
    else:
        parts.append("The `deliver-rescue` follow-up was not dispatched: there "
                     "is nothing to hand over.")
    if note.strip():
        parts.append(f"The fix agent's own note, as it wrote it:\n\n> {note.strip()}")
    closing = "No fix attempt is spent and nothing is parked."
    if pr_open:
        closing += (
            " If this pull request's branch has not moved in "
            f"{fix_dead_run.COMMITTED_NOT_PUSHED_WAIT_MINUTES} minutes, the "
            "reconcile sweep restarts the fix loop once.")
    parts.append(closing)
    return "\n\n".join(parts)


def committed_not_pushed_hold(attempt, head: str, commit: str, *, status: str = "",
                              error: str = "", artifact: str = "",
                              run_url: str = "") -> str:
    """The hold at the cap: a marker for this head already stands (DRE-6351).

    The loop was restarted once for this head and the push was refused again,
    so a third delivery into the same refusal buys nothing. The Report appends
    the answer format and posts it as `fix-attempt-disputed`.
    """
    return "\n\n".join([
        f"🛑 Fix attempt {attempt} finished its fix and GitHub refused the push "
        "again.",
        f"The run holds commit `{commit[:8]}`, and the branch is still at "
        f"`{head[:8]}` — the head the fix loop was already restarted once for. "
        f"The `Push rescue` step pushed it and GitHub refused with "
        f"{_refusal(status, error)}.",
        _kept(artifact, run_url),
        "Two runs have now finished this fix and had the push refused, so the "
        "pipeline stops here rather than delivering into the same refusal a "
        "third time. A person decides.",
    ])


def _first_line(text: str) -> str:
    return next((line.strip() for line in (text or "").splitlines() if line.strip()), "")


def _write(path: Optional[str], text: str) -> None:
    if path:
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)


def _read_reason(path: str) -> str:
    """The reason file's text; an absent or unreadable file is no reason."""
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return ""


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    decider = sub.add_parser("decide", help="may this dispatch run?")
    decider.add_argument("--comments-file", required=True)
    decider.add_argument("--worker-login", required=True)
    decider.add_argument("--mode", choices=sorted(BUDGETS), default="fix")
    decider.add_argument("--hand-dispatch", default="false")
    decider.add_argument("--pr", type=int)
    # The critic identity, defaulted rather than passed: agent-fix.yml mints
    # only the worker App's token, so the fix job cannot derive this one from
    # an app-slug. The literal lives in fix_concurrency.py, on DRE-2120's
    # roster, and the flag exists so a test can drive a different one.
    decider.add_argument("--critic-login", default=fix_convergence.CRITIC_LOGIN)
    decider.add_argument("--env-out")
    decider.add_argument("--note-out")
    decider.add_argument("--summary-out")
    decider.add_argument("--classification-out")

    no_push = sub.add_parser("no-push", help="the no-new-commit escalation")
    no_push.add_argument("--mode", choices=sorted(BUDGETS), default="fix")
    no_push.add_argument("--attempt", required=True)
    no_push.add_argument("--head", required=True)
    no_push.add_argument("--reason-file", required=True)
    no_push.add_argument("--run-url", required=True)
    no_push.add_argument("--out", required=True)

    committed = sub.add_parser(
        "committed-not-pushed",
        help="the run committed and GitHub refused the push (DRE-6351)")
    committed.add_argument("--attempt", required=True)
    committed.add_argument("--head", required=True)
    committed.add_argument("--commit", required=True)
    committed.add_argument("--status", default="")
    committed.add_argument("--error-file", required=True)
    committed.add_argument("--artifact", default="")
    committed.add_argument("--run-url", required=True)
    committed.add_argument("--delivery", choices=DELIVERIES, default=DELIVERY_SKIPPED)
    committed.add_argument("--delivery-reason-file", default="")
    committed.add_argument("--note-file", default="")
    committed.add_argument("--pr-state", default="")
    committed.add_argument("--hold", action="store_true")
    committed.add_argument("--out", required=True)

    args = parser.parse_args(argv)

    if args.command == "committed-not-pushed":
        common = dict(status=args.status, error=_read_reason(args.error_file),
                      artifact=args.artifact, run_url=args.run_url)
        if args.hold:
            _write(args.out, committed_not_pushed_hold(
                args.attempt, args.head, args.commit, **common))
            return 0
        _write(args.out, committed_not_pushed_body(
            args.attempt, args.head, args.commit, **common,
            delivery=args.delivery,
            delivery_reason=_read_reason(args.delivery_reason_file),
            note=_first_line(_read_reason(args.note_file)),
            pr_open=args.pr_state == "OPEN"))
        return 0

    if args.command == "no-push":
        _write(args.out, no_push_body(args.mode, args.attempt, args.head,
                                      _read_reason(args.reason_file),
                                      args.run_url))
        return 0

    try:
        with open(args.comments_file, encoding="utf-8") as fh:
            comments = fix_context.flatten_pages(json.load(fh))
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"fix_budget: malformed comments payload: {exc}", file=sys.stderr)
        return 2

    outcome = decide(
        comments,
        args.worker_login,
        mode=args.mode,
        hand_dispatch=args.hand_dispatch == "true",
        pr=args.pr,
        critic_login=args.critic_login,
    )
    _write(args.env_out, outcome.env())
    _write(args.note_out, outcome.note or "")
    _write(args.summary_out, outcome.summary + "\n")
    _write(args.classification_out, outcome.classification)
    # Counts and the decision only — never a body (DRE-1996 log-amplification).
    print(
        f"fix-budget: mode={args.mode} attempts={outcome.attempts} "
        f"action={outcome.action} rearmed={str(outcome.rearmed).lower()} "
        f"notice={'yes' if outcome.note else 'no'} "
        f"nonconverging={outcome.streak} stopped_by={outcome.stopped_by or 'none'}"
    )
    print(outcome.summary)
    return 0


if __name__ == "__main__":
    sys.exit(main())
