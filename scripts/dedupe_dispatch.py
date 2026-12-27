#!/usr/bin/env python3
"""Duplicate-dispatch guard for agent-task (DRE-2057).

A single card's promotion into a start lane (`lane_contract.START_LANES` —
the old start lane before the flip, In Progress after it) sometimes produces TWO agent-execute
dispatches ~60s apart (webhook double-fire around create/state-set, or a
relay retry). The stub's per-card concurrency group serializes them —
cancel-in-progress stays false on purpose (DRE-2032) — so the dup doesn't
die, it QUEUES and builds the card AGAIN after the first run finishes:
twin PRs, one hand-closed after the other merges. Five known occurrences
(bureau-pipeline PRs #76, #83, #90, #97, #103); the pipeline must be
idempotent at the consumer regardless of the dup's source.

The decision (any condition skips; all unreadable → proceed):

(a) LIVE RUN — the card's newest 🧠 model-attempt heartbeat maps the card
    to its Actions run (the DRE-2032 contract reconcile.agent_run_alive
    reads; agent-task posts it at Card → In Progress). If that run is NOT
    this run and GitHub says it has not completed (queued / in_progress /
    waiting / …), another attempt is live — skip. Our own run id never
    counts: a job re-run reuses its id and must not skip on its own
    earlier heartbeat.
(b) THE WORK ALREADY SHIPPED — the card's agent PR (head branch
    agent/<DRE-N>-*, the identifier \\b-anchored, the DRE-1034 vs DRE-10345
    near-miss guard from reconcile.pr_for) is OPEN or MERGED. Open means
    the card is built and in review and a second build could only produce
    the twin. MERGED means it is built and landed, and a second build is
    strictly worse than the twin: the branch it pushes to is a merged
    branch, so the work goes nowhere anybody will read it (DRE-4830, below).
    A CLOSED-unmerged PR is an abandoned attempt and still rebuilds — the
    same OPEN-or-MERGED line card_pr.has_work_pr draws for DRE-2316.
(c) THE CARD IS PAST BUILDING — the card's own lane is the review lane or
    Done. The lanes are sliced from the flow at the review lane rather than
    listed, so a board rename is a change to the contract file and not to
    this guard (DRE-2726).
(g) THE CARD IS HELD FOR A PERSON (DRE-9340) — asked first, before every
    other condition: `hold.respects(labels, bodies, "build")`. The reader
    `build` is named on exactly the registry rows carrying `dead-run-cap` or
    `turn-cap-park`, and `respects` fails closed, so a `needs-human` with no
    live stamp (a person's own hold) and a stamp no row registers are refused
    too. Every other registered hold builds as before.
(h) THE CLAUDE SIGN-IN IS REFUSED (DRE-9415) — asked LAST, and only when
    nothing above refused: `sign_in_gate` calls `sign_in_health.probe` once,
    so a run already refused for its own reason spends no call on the serving
    account, and the guard adds at most one call per build started. Only
    `refused` skips, with a reason opening `sign-in refused — `; agent-task.yml
    then writes the card back to the queue lane with `--park`, where the
    sweep's sign-in hold (DRE-9341) keeps it until the sign-in works. `healthy`
    and `unknown` (an empty token included) proceed. This is the one step every
    BUILD run passes, whoever dispatched it — fix, review, plan, medic and
    proof runs do not pass it.

## WHY (g): THE DRE-9331 LOOP (2026-11-30)

DRE-9331 was built 110 times in two hours while it wore `needs-human` and a
`🔒 hold: reason=dead-run-cap` stamp. Each build run moved its own card —
agent-task.yml's `Card → In Progress` step runs unless this guard skips — and
the move fired the relay's build trigger again (`lane_guard.DISPATCH_FROM`
includes `Queued`). The next dispatch waited in the per-card concurrency group
until the run ahead of it died and parked the card, then started and moved it
again, 25–30 seconds after every park.

The hold is read as the card stood after this gate began (`_hold_facts`),
never from the snapshot or `_live_card`: a twin dispatch is CREATED before
the park it waits behind, and both of those can be a copy from before it.
Once the gate has begun, the run ahead is over (the concurrency group), and
that run parked the card before it ended. An unreadable hold proceeds, as
every other half of this guard does. A skipped held card stays where it is.

## WHY (b) GREW A SECOND HALF (DRE-4830, portico, 2026-09-24)

Seven portico cards were promoted to the old start lane at 14:59 PT and dispatched. The
mini was saturated — 78 jobs waiting at 17:00 — so every run sat `queued`,
posted no heartbeat, and the reconcile sweep's start-lane branch read "no run
receipt" as "no run" and re-dispatched six of them sixteen minutes later.
That writer is fixed at its own end (`reconcile.build_run_refusal`); this
is the consumer's half, and it is what catches whatever produces the next
duplicate.

Five of those duplicates skipped here on the OPEN half, hours later. The
sixth did not: DRE-4518's run 36066445856 started at 17:44, after
DRE-4518's PR #700 had merged at 17:24, and this guard's only PR condition
was "is one OPEN" — so it proceeded and rebuilt the same three tools from
scratch onto the merged branch, commits 31eda89a and e4bcd37b. That is the
stranded-commit card DRE-4828, cancelled as a duplicate.

"Closed/merged twin PRs are invisible by design" was the rule until that
happened, and the reasoning was sound for CLOSED and wrong for MERGED: a
closed PR means the attempt was abandoned and the card still owes work,
while a merged one means the card owes nothing at all.

FAIL-OPEN by design, the opposite of the merge gate: this guard gates a
BUILD, not a merge. A missed skip (unreadable status, PR-list blip) is
exactly the pre-DRE-2057 status quo — at worst a twin PR; a false skip
would strand a healthy card with no run at all. So unverifiable data
always proceeds, and the guard itself exits 0 always.

## THE SAME CLASS, ON THE PLANNER (DRE-3409, seed incident DRE-3244)

`plan-gate` is this guard reused for `plan.yml`, and it exists because the
planner rail hit the identical defect with a worse blast radius. On
2026-09-08 DRE-3244 ran the planner FIVE times in 42 minutes and the epic
was pulled out of `Green Light` back into `Planning` eight times, all by the
pipeline's own Linear identity, with no critic and no person sending it
back — the thread carries all eight moves and all five runs:
https://linear.app/dreadnoughtfoundry/issue/DRE-3244

The mover was `plan.yml`'s own `Route — plan or activate` step
(`linear_ops.py state "$EPIC" "Planning"`), running inside a run that had
been QUEUED for a quarter of an hour behind the run ahead of it:

    21:38:22  Green Light → Planning   ← the move
    21:38:27  run 34281711446 created  (the relay, on that Planning entry)
    21:52:45  run 34279893974 completes — the epic is in Green Light
    21:52:50  run 34281711446's job STARTS (14 minutes queued)
    21:53:00  `Route — plan or activate`, FROM="planning"
    21:53:02  `DRE-3244 → Planning`    ← plan.yml, and the loop's next turn

Every queued run undid the `Green Light` the run ahead of it had written,
and the relay turned that `Planning` entry into yet another dispatch. The
loop is self-sustaining and only a person killed it.

THREE CONDITIONS, any of which refuses (all unreadable → proceed):

(c) QUEUED BEHIND A LIVE RUN — another run of this same workflow, on this
    same card, was already in flight when THIS dispatch was created. Read
    against the dispatch's own creation time, not against the clock at
    start: `cancel-in-progress: false` means a queued run only starts once
    the run ahead of it has finished, so "is one live right now" sees
    nothing at exactly the moment that matters. Runs are matched to the
    card by their job name, which plan.yml sets to `bureau-card: <DRE-N>`
    (DRE-3223). A run that only refused at this guard as a duplicate is not
    counted (DRE-11553): it planned nothing, and counting it let one skip
    cause the next — DRE-10495 sat in Planning with no planner running, twice
    on 2026-12-18. The signal is the duplicate-dispatch skip receipt the
    refusing run posted, which names it: the per-card concurrency group starts
    this run only once that run has ended, so its receipt is on the card by
    then — on Linear, which is where it is read, never the read door's copy,
    which is routinely older than a receipt seconds old. A receipt for any
    other skip still counts the run: a hand-back (f) fired a build on its way
    out. Only a receipt the pipeline's own identity wrote counts, a re-run of
    the refusing run counts again, and a thread that cannot be read counts
    every run, as before.
(d) THE LANE MOVED ON — the dispatch names the lane the card ENTERED
    (`client_payload.trigger_state`); if the card is somewhere else by the
    time the run gets a runner, the entry it was fired for has already been
    served. This is the backstop, and it is what keeps an epic a planner run
    left in `Green Light` there.
(e) PARKED FOR A PERSON (DRE-5277) — the dispatch was fired for the card
    ENTERING Triage, and the card carries `needs-human` or its newest
    comment carries `STALL_PARK_TAG`. The relay dispatches a plan run when
    an `agent:planner` card enters Triage, and the route reads `triage` as
    plan mode: back to Planning and a full re-plan. Under DRE-5268 every
    pipeline park of an epic lands in Triage. A park `plan.yml` writes is
    already refused by (c), because the parking run is still in flight; a
    park the SWEEP writes (DRE-5278, DRE-5286) has no such cover, and a plan
    that will not converge would loop between Planning and Triage with no
    bound. The labels and the newest comment are read only for a `triage`
    dispatch, so no other plan dispatch costs an extra read. A person moving
    the card on to Planning is a `planning` dispatch and never meets this.

ONE MORE, WHICH HANDS THE CARD BACK RATHER THAN DROPPING IT:

(f) A ONE-OFF SENT TO THE PLANNER (DRE-7110) — the dispatch was fired for the
    card ENTERING In Progress, the card is still there, and it has no children
    and a `one-off` stamp. Until the relay carrying DRE-7107 is live, the relay
    reads `agent:planner` alone as an epic approval, and every classified
    one-off wears it — so once the flip promotes into In Progress, the sweep's
    `Queued → In Progress` move on a one-off is answered with this dispatch.
    The plan run is skipped with the one receipt below, and the guard fires at
    most one `agent-execute` for the card: none when its build is already
    running (a build run in flight, or a start receipt newer than its entry
    into In Progress) or when that cannot be read, where the sweep's
    not-started re-fire (DRE-7108) is the backstop. Either read of the card
    failing, an epic by `mid_epic.is_epic`, or a stamp other than `one-off`
    (none included) leaves the decision as it was. The children and the stamp
    are read only for an In Progress dispatch.

Contract with agent-task.yml / plan.yml (the validate_card.py gate
convention):
  gate <DRE-N>        exit 0 always; prints `skip=true|false` and
                      `reason=...` to $GITHUB_OUTPUT (and stdout) so every
                      downstream step can skip a duplicate. On skip, posts a
                      `🤖 Dispatch skipped:` receipt to the card (machine-marker prefix —
                      reconcile's blocker gate reads any non-machine comment
                      as a human reply); reporting failures never flip the
                      decision.
  plan-gate <DRE-N>   the same, for a planner dispatch, on (c)–(f) above.
                      Reads the trigger lane from $TRIGGER_STATE, and from
                      $SENT_BY_RUN the planner run that asked for this one,
                      which is never its duplicate (DRE-4573).
  env: GITHUB_RUN_ID (this run), REPO or GITHUB_REPOSITORY, GH_TOKEN,
       LINEAR_API_KEY; TRIGGER_STATE and SENT_BY_RUN for `plan-gate`.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Optional

import card_pr  # ONE line between "abandoned" and "shipped" (DRE-2316)
import dead_run
import door_reads  # the read door's Linear copy, for the hand-back (DRE-9311)
import hold  # the hold registry's one answer to "may a build run go" (DRE-9340)
import lane_contract
import lane_scope
import linear_ops
import mid_epic  # ONE answer to "is this an epic" (DRE-3038)
import plan_run  # ONE build dispatch, for the hand-back (DRE-7110)
import planning_route  # the one-off shape's name
import routing_verdict  # ONE tolerant read of the shape stamp
import sign_in_health  # ONE answer to "does the sign-in still work" (DRE-9341)
import stranded_fix  # the run statuses that are in flight

# The heartbeat contract, shared with reconcile.py (RUN_MARKER / _RUN_ID) —
# tests/test_dedupe_dispatch.py pins byte-parity so drift can't blind either
# reader.
RUN_MARKER = "🧠 model-attempt:"
_RUN_ID = re.compile(r"/actions/runs/(\d+)\b")

#: The lanes whose occupancy means this card is past being built: the review
#: lane and everything after it. SLICED from the flow at the review lane, never
#: enumerated — a lane's position is part of what the lane IS (DRE-2726), so a
#: board rename is one edit in `config/lane-contract.json` and none here.
SHIPPED_LANES = lane_scope.LANE_FLOW[
    lane_scope.LANE_FLOW.index(lane_contract.lane("In Review")["name"]):
]


@dataclass
class Decision:
    skip: bool
    reason: str
    #: The planner's guard skipped this run because the card is a one-off that
    #: belongs to the build path (DRE-7110): `cmd_plan_gate` fires at most one
    #: build for it after the receipt.
    hand_back: bool = False


def heartbeat_run_id(comment_bodies: list) -> Optional[str]:
    """Run id from the card's NEWEST 🧠 model-attempt heartbeat (input is
    oldest→newest, per linear_ops.comment_bodies). None when no attempt ever
    posted one, or the newest carries no run URL (legacy heartbeat) — nothing
    verifiable to skip on."""
    for body in reversed(comment_bodies):
        b = (body or "").lstrip()
        if not b.startswith(RUN_MARKER):
            continue
        m = _RUN_ID.search(b)
        return m.group(1) if m else None
    return None


def agent_pr(prs: list, identifier: str) -> Optional[dict]:
    """The card's newest agent PR, WHATEVER its state: head branch
    agent/<DRE-N>… with the identifier \\b-anchored so DRE-205 never matches
    agent/DRE-2053-*. Repair/* and other non-agent branches never gate a build,
    and neither does a pull request that GitHub says is not our own.

    The state is the caller's to read (`card_pr.pr_state`): since DRE-4830 OPEN
    and MERGED both refuse and CLOSED still rebuilds, so a list filtered to open
    PRs before it got here would hide half the answer."""
    rx = re.compile(rf"^agent/{re.escape(identifier)}\b")
    matches = [pr for pr in prs if rx.match(pr.get("headRefName") or "")
               and card_pr.whose(pr) != card_pr.OTHER]
    return max(matches, key=lambda pr: pr["number"]) if matches else None


def shipped_lane(card_lane: str) -> str:
    """The contract's name for `card_lane` when the card is past being built —
    the review lane or Done — else ''. An unreadable lane is '' (fail-open), and
    the name is resolved through the contract's rename aliases so a board
    mid-rename does not read as a card still in its start lane."""
    name = _canonical_lane(card_lane)
    return name if name in SHIPPED_LANES else ""


def decide(
    identifier: str,
    own_run_id: str,
    comment_bodies: list,
    run_status: Callable[[str], str],
    prs: list,
    card_lane: str = "",
    labels: Optional[list] = None,
    hold_bodies: Optional[list] = None,
) -> Decision:
    """The skip decision. `run_status` answers a run id with GitHub's
    .status ('' when unreadable — proceeds, fail-open); it is consulted only
    when the newest heartbeat names a run that is not this one.

    `prs` is the card's pull requests in EVERY state (`_card_prs`), and
    `card_lane` the card's lane as it is now ('' when unreadable). Both of the
    cheap, already-read conditions run before the API status: a card whose work
    has shipped needs no run status to be refused.

    `labels` and `hold_bodies` are the card as `_hold_facts` read it, for the
    hold rule (g) alone, which is decided before everything else; None when
    that read failed, and then the rule is not applied (fail-open). The other
    conditions keep `comment_bodies` and `card_lane`.
    """
    if labels is not None and hold.respects(labels, hold_bodies or [], "build"):
        return Decision(
            True,
            f"{identifier} is held (reason={hold.reason_of(labels, hold_bodies or [])}) "
            "— it wears needs-human, and a build run does not move a card held "
            "for a person — it builds again once the hold is lifted",
        )
    lane = shipped_lane(card_lane)
    if lane:
        return Decision(
            True,
            f"{identifier} is in {lane} — this card is past being built, so a "
            "build run could only rebuild work that has already shipped — "
            "duplicate dispatch",
        )
    pr = agent_pr(prs, identifier)
    state = card_pr.pr_state(pr)
    if state == card_pr.OPEN:
        return Decision(
            True,
            f"open agent PR #{pr['number']} ({pr['headRefName']}) already "
            f"exists for {identifier} — duplicate dispatch",
        )
    if state == card_pr.MERGED:
        return Decision(
            True,
            f"agent PR #{pr['number']} ({pr['headRefName']}) for {identifier} "
            "has already MERGED — a second build would push to a merged branch "
            "and strand there (DRE-4828) — duplicate dispatch",
        )
    run_id = heartbeat_run_id(comment_bodies)
    if run_id and run_id != str(own_run_id):
        status = run_status(run_id)
        if status and status != "completed":
            return Decision(
                True,
                f"agent-task run {run_id} for {identifier} is {status} — "
                "duplicate dispatch",
            )
    return Decision(
        False,
        f"no live run, no open or merged agent PR, and {identifier} is not past "
        "being built — proceeding",
    )


#: How a sign-in skip's reason opens. agent-task.yml's step that returns the
#: card to the queue lane runs on exactly this opening (DRE-9415).
SIGN_IN_REFUSED = "sign-in refused — "


def sign_in_gate(identifier: str, decision: Decision,
                 probe: Callable[[], str]) -> Decision:
    """`decision`, or a skip when the repo's Claude sign-in is refused (DRE-9415).

    A build reaches the model through more than one door — the sweep's
    promotion, a twin waiting in the card's concurrency group, limit
    recovery's re-entry, the sweep's not-started re-dispatch — and the sweep's
    sign-in hold (DRE-9341) closes only the first. This guard is the one step
    every build run passes, so it closes the rest.

    A decision that already skips comes back as it is and `probe` is never
    called: a duplicate, a shipped card or a held card is refused for its own
    reason, and spends no call on the serving account. Otherwise `probe()` is
    called once — so the guard adds at most one probe per build started —
    and only `refused` skips. `healthy` and `unknown` proceed (fail open)."""
    if decision.skip:
        return decision
    if probe() != sign_in_health.REFUSED:
        return decision
    return Decision(
        True,
        f"{SIGN_IN_REFUSED}{identifier}'s Claude sign-in is refused, so this run "
        "starts no build, spends no strike and returns the card to "
        f"{lane_contract.QUEUE_LANE}",
    )


# --- the planner's duplicate guard (DRE-3409; pure core) ----------------------

# plan.yml names its job after the card (DRE-3223), and agent-task.yml does too
# since DRE-4830. Through a stub the jobs API reports it as
# `call / bureau-card: DRE-3244`, so the identifier is matched \\b-anchored
# inside the name — the DRE-1034 vs DRE-10345 near-miss guard again. ONE parse of
# the convention, for every reader of it: `reconcile.build_run_refusal` asks this
# module rather than growing a regex of its own.
PLAN_JOB_MARKER = "bureau-card:"


def _moment(stamp: str) -> Optional[datetime]:
    """A GitHub ISO-8601 timestamp, or None when it is not one. Unreadable
    never means 'now' and never means 'forever' — it means the caller has
    nothing to decide on, and the caller fails open."""
    try:
        return datetime.fromisoformat((stamp or "").replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def in_flight_when_dispatched(runs: list, own_run_id: str,
                              own_created_at: str) -> list:
    """The other runs on this card that were ALREADY GOING when this dispatch
    was created — the question a start-time liveness check cannot answer,
    because a queued run only starts once the run ahead of it has finished.

    `runs` are this workflow's runs for THIS card: dicts with `id`,
    `created_at`, `updated_at` and `status`. A run counts when it was created
    no later than this one and had not finished by the time this one arrived.
    Ties on creation second are broken on run id — the lower one proceeds and
    the higher refuses, so exactly one of a double-fired pair survives.
    """
    mine = _moment(own_created_at)
    if mine is None:
        return []
    live = []
    for run in runs or []:
        run_id = str(run.get("id") or "")
        if not run_id or run_id == str(own_run_id):
            continue
        started = _moment(run.get("created_at") or "")
        if started is None or started > mine:
            continue
        if started == mine and not _earlier_id(run_id, own_run_id):
            continue
        if (run.get("status") or "") != "completed":
            live.append(run)
            continue
        ended = _moment(run.get("updated_at") or "")
        if ended is not None and ended > mine:
            live.append(run)
    return live


def _earlier_id(run_id: str, own_run_id: str) -> bool:
    """Run ids are monotonic, so the lower one is the earlier dispatch. Falls
    back to a string compare when either is not a number."""
    try:
        return int(run_id) < int(own_run_id)
    except (TypeError, ValueError):
        return str(run_id) < str(own_run_id)


def _canonical_lane(lane: str) -> str:
    """The contract's name for a lane, matched case-insensitively and through
    the contract's own rename aliases. The relay lower-cases the lane it
    sends; Linear answers in the board's own casing; and a board mid-rename
    must not read as a card that moved. The aliases are read first: a lane
    being replaced stays live on the board until no card is left under its
    old name (the queue, DRE-4125), and it is still the lane it aliases."""
    if not lane:
        return ""
    for old, new in lane_scope.LANE_ALIASES.items():
        if old.casefold() == lane.casefold():
            return new
    for known in (*lane_scope.LANE_FLOW, *lane_scope.OFF_FLOW):
        if known.casefold() == lane.casefold():
            return known
    return lane


def lane_left_behind(trigger_state: str, current_lane: str) -> bool:
    """True when the card is no longer in the lane whose ENTRY fired this
    dispatch — the entry has already been served, by whichever run got a
    runner first. Either side unreadable is not a move (fail-open)."""
    fired_for = _canonical_lane(trigger_state)
    now_in = _canonical_lane(current_lane)
    if not fired_for or not now_in:
        return False
    return fired_for.casefold() != now_in.casefold()


def job_names_this_card(job_names: list, identifier: str) -> bool:
    """Whether a run's jobs say it is this card's run (DRE-3223's job name)."""
    rx = re.compile(rf"{re.escape(PLAN_JOB_MARKER)}\s*{re.escape(identifier)}\b")
    return any(rx.search(name or "") for name in job_names or [])


#: How many of the workflow's recent runs the overlap window reads. It has to
#: cover every planner run that could still have been in flight when this
#: dispatch was created — a repo-wide number bounded by the WIP cap, not by
#: this card.
_RUNS_PAGE = 50

#: How many candidate runs are worth a jobs read. `self-plan.yml` is ONE
#: workflow file shared by every card (only the concurrency GROUP is per-card,
#: `agent-<identifier>`), so the in-flight candidates arrive mixed across every
#: card being planned and THIS card's duplicate can sit anywhere among them.
#: The budget therefore cannot be spent before `job_names_this_card` has
#: narrowed them: truncating first drops the one run the guard exists to find,
#: and the duplicate plan proceeds silently (DRE-3409). It is the window size,
#: so every candidate the window returned is readable; the scan stops at the
#: first match, so a busy repo still cannot turn this guard into an API storm.
_MAX_JOB_READS = _RUNS_PAGE


def sibling_on_this_card(candidates: list, identifier: str,
                         job_names_of) -> list:
    """The first candidate whose jobs say it is THIS card's run, as a 0-or-1
    list. One sibling is the whole of what `plan_decide` needs — and the whole of
    what `reconcile.build_run_refusal` needs of the build workflow (DRE-4830) —
    so the scan short-circuits on it and the read budget is only ever spent in
    full when this card has no duplicate at all.

    `candidates` is every in-flight run of the shared workflow, across every
    card, newest first. `job_names_of` takes a run id and returns its job
    names — injected so the ordering this function fixes is testable without
    GitHub, and so each caller can bring its own token (reconcile's Actions
    reads need the dispatch token; this module's do not). A truncated scan says
    so on stderr rather than reading as a clean
    'no duplicate': "the read ran out" and "there is no duplicate" are
    different facts and get different output (`standards/console-honesty.md`
    rule 2).
    """
    runs = candidates or []
    for read, run in enumerate(runs, start=1):
        if job_names_this_card(job_names_of(run["id"]), identifier):
            return [run]
        if read >= _MAX_JOB_READS and read < len(runs):
            print(f"job-name scan stopped after {read} of {len(runs)} in-flight "
                  f"planner runs without finding one for {identifier} — a "
                  "duplicate past that point would not be seen",
                  file=sys.stderr)
            break
    return []


#: How the skip receipt opens. `_receipt` writes it — its literal stays on
#: that line, where the act registry's anchor finds it — and `refused_runs`
#: reads it; a test holds that what one writes the other parses (DRE-11553).
SKIP_RECEIPT = "🤖 Dispatch skipped:"

#: How condition (c)'s reason ends — `plan_decide` writes it and
#: `refused_runs` looks for it, the one skip that did nothing at all
#: (DRE-11553). A hand-back (f) skips the plan but fires a build.
DUPLICATE_DISPATCH = "— duplicate dispatch"

#: The run a skip receipt names: its closing `Run: <url>` — the LAST run URL
#: in the receipt, so a run named inside the reason is never taken for it.
_RECEIPT_RUN = re.compile(r"Run:\s*\S*/actions/runs/(\d+)\b")


def refused_runs(records: list) -> frozenset:
    """The run ids the card's own duplicate-dispatch skip receipts name — the
    runs that refused at this guard as condition (c) and did nothing at all
    (DRE-11553). A receipt for any other reason names a run that still counts:
    a hand-back (f) fired a build on its way out, and passing it over would
    let a second dispatch for the same move hand it back again.

    `records` is `linear_ops.comment_records`: only a receipt the pipeline's own
    identity posted counts. Anyone with comment access can type the receipt's
    words, and a stray one must not let a duplicate plan run; a viewer nobody
    could name vouches for nobody, so then nothing is passed over."""
    ids = set()
    for record in records or []:
        if not record.get("authored_by_pipeline"):
            continue
        body = (record.get("body") or "").lstrip()
        if not body.startswith(SKIP_RECEIPT) or f"{DUPLICATE_DISPATCH}. " not in body:
            continue
        named = _RECEIPT_RUN.findall(body)
        if named:
            ids.add(named[-1])
    return frozenset(ids)


def _first_attempt(run: dict) -> bool:
    """A run on its first attempt. A re-run keeps its id and passes the guard
    (the re-run carve-out), so a receipt from its first attempt no longer says
    what it is doing. A run that names no attempt is on its first."""
    try:
        return int(run.get("run_attempt") or 1) <= 1
    except (TypeError, ValueError):
        return False


def planning_sibling(candidates: list, identifier: str, job_names_of,
                     refused) -> list:
    """`sibling_on_this_card`, passing over a run that only refused at this
    guard as a duplicate (DRE-11553). Such a run planned nothing; counting it made one skip
    cause the next, and on 2026-12-18 left DRE-10495 in Planning with no
    planner running at all, twice.

    `refused` is called once, and only when a candidate is this card's run —
    a dispatch with no sibling costs no Linear read. It answers with
    `refused_runs`. When it raises, nothing is passed over: a run whose state
    cannot be read still counts, as before. A pass-over goes on scanning, so a
    real planner run further down the list is still found — a double fire
    behind a run that is planning skips twice, as it always did."""
    remaining = list(candidates or [])
    passed_over = None
    while remaining:
        found = sibling_on_this_card(remaining, identifier, job_names_of)
        if not found:
            return []
        run = found[0]
        if passed_over is None:
            try:
                passed_over = frozenset(str(r) for r in refused())
            except Exception as e:  # noqa: BLE001 — unreadable counts, as today
                print(f"skip-receipt read failed ({e}) — every in-flight run "
                      "still counts", file=sys.stderr)
                passed_over = frozenset()
        if not (str(run.get("id")) in passed_over and _first_attempt(run)):
            return found
        print(f"run {run.get('id')} refused at this guard (its skip receipt is "
              f"on {identifier}) and planned nothing — not counted as in flight")
        remaining = remaining[remaining.index(run) + 1:]
    return []


def window_may_be_short(runs: list, own_created_at: str) -> bool:
    """Whether the run window could have cut a candidate off at its edge.

    The window is the newest `_RUNS_PAGE` runs of the shared workflow, and only
    a run created no later than this dispatch can be a candidate. So a FULL
    page whose OLDEST entry is still newer than this dispatch means the
    candidates begin past the edge and none of them were read at all — an
    answer of 'no sibling' that nothing actually looked for. Anything short of
    a full page reached the end of the workflow's history and is complete.
    """
    if len(runs or []) < _RUNS_PAGE:
        return False
    mine = _moment(own_created_at)
    oldest = _moment((runs[-1] or {}).get("created_at") or "")
    if mine is None or oldest is None:
        return False
    return oldest > mine


#: The tag the Planning stall exit's park note carries (DRE-5286). Declared
#: here, where the guard that honors it lives; `reconcile.py` already imports
#: this module and reads it from here.
STALL_PARK_TAG = "planning-stall-park"

#: The label a card parked for a person carries — `dead_run`'s, the one every
#: other reader of the hold uses.
HOLD_LABEL = dead_run.HOLD_LABEL

#: The lane every pipeline park of an epic lands in (DRE-5268). From the
#: contract, so a rename is one edit there.
PARK_LANE = lane_contract.lane("Triage")["name"]


def fired_for_park_lane(trigger_state: str) -> bool:
    """Whether this dispatch was fired for the card ENTERING the park lane —
    the only dispatch condition (e) reads the card's labels and comment for."""
    return _canonical_lane(trigger_state).casefold() == PARK_LANE.casefold()


def parked_for_a_person(labels: list | None, newest_comment: str) -> bool:
    """`needs-human` on the card, or the stall exit's tag on its newest
    comment."""
    return (HOLD_LABEL in (labels or [])
            or STALL_PARK_TAG in (newest_comment or ""))


#: The lane a dispatch fired for its entry may be a one-off sent to the
#: planner (DRE-7110): the build path's dispatch lane, from the contract.
HAND_BACK_LANE = lane_contract.DISPATCH_LANE


def fired_for_hand_back_lane(trigger_state: str, current_lane: str) -> bool:
    """Whether this dispatch was fired for the card ENTERING the dispatch lane
    and the card is still there — the only dispatch condition (f) reads the
    card's children and shape stamp for."""
    want = HAND_BACK_LANE.casefold()
    return (_canonical_lane(trigger_state).casefold() == want
            and _canonical_lane(current_lane).casefold() == want)


def stamped_one_off(title: str, has_children: bool, shape: Optional[str]) -> bool:
    """A card the planner has nothing to do with on entering In Progress: no
    children, a `one-off` stamp, and not an epic by `mid_epic.is_epic`. A card
    nothing classified is not one — that is the planner's fallback for an epic
    approved before it was planned."""
    if mid_epic.is_epic(title, has_children, shape):
        return False
    return (not has_children
            and (shape or "").strip().lower() == planning_route.ONE_OFF_SHAPE)


def plan_decide(identifier: str, trigger_state: str, current_lane: str,
                in_flight: list, sent_by_run: str = "",
                labels: list | None = None,
                newest_comment: str = "",
                one_off: bool = False) -> Decision:
    """The planner's skip decision. `in_flight` is what
    `in_flight_when_dispatched` returned for this card; the lane pair is the
    dispatch's trigger lane against the card's lane as it is NOW.

    `sent_by_run` is the planner run that asked for this one, if one did
    (DRE-4573). A re-review or review-retry is always sent by a planner run on
    the same card before that run ends, so it is always in flight here, and
    counting it dropped every revised plan's round-2 review as a duplicate
    (DRE-4467, 2026-09-21). That ONE run is dropped before deciding; any other
    planner run in flight is still a duplicate, and the lane check is
    unchanged.

    `labels` and `newest_comment` are read for condition (e) only, and only of
    a dispatch fired for the park lane (DRE-5277): a card a person must look at
    is not re-planned because it arrived where it was parked.

    `one_off` is condition (f)'s answer (`stamped_one_off`), read only of a
    dispatch fired for the dispatch lane on a card still in it (DRE-7110): a
    one-off whose move into In Progress was sent to the planner is handed back
    as a build. It is decided last, so a second dispatch for the same move is
    the first's duplicate (c) and never a second hand-back: the first run's
    receipt is a hand-back's, not a duplicate's, so `planning_sibling` still
    counts it (DRE-11553)."""
    if sent_by_run:
        in_flight = [r for r in in_flight
                     if str(r.get("id")) != str(sent_by_run)]
    if in_flight:
        names = ", ".join(str(r.get("id")) for r in in_flight)
        return Decision(
            True,
            f"a planner run for {identifier} was already in flight when this "
            f"dispatch arrived (run {names}) {DUPLICATE_DISPATCH}",
        )
    if lane_left_behind(trigger_state, current_lane):
        return Decision(
            True,
            f"{identifier} was dispatched on entering {trigger_state!r} and is "
            f"now in {current_lane!r} — that entry has already been planned",
        )
    if (fired_for_park_lane(trigger_state)
            and parked_for_a_person(labels, newest_comment)):
        return Decision(
            True,
            f"{identifier} is parked in {PARK_LANE} for a person — it "
            "re-enters planning when a person moves it to Planning",
        )
    if one_off and fired_for_hand_back_lane(trigger_state, current_lane):
        return Decision(
            True,
            f"{identifier} is a one-off, not an epic — its move into "
            f"{HAND_BACK_LANE} was sent to the planner; handed back as a build",
            hand_back=True,
        )
    return Decision(
        False,
        f"no planner run was in flight for {identifier} and it is still in "
        f"{current_lane or trigger_state!r} — proceeding",
    )


# --- GitHub-touching CLI (thin wrapper; the logic above is pure) --------------


def _repo() -> str:
    return os.environ.get("REPO") or os.environ.get("GITHUB_REPOSITORY", "")


def _run_status(run_id: str) -> str:
    """GitHub's .status for the run — '' on any failure (fail-open)."""
    p = subprocess.run(  # nosec B603 B607 — fixed-arg gh call, shell=False
        ["gh", "api", f"repos/{_repo()}/actions/runs/{run_id}", "--jq", ".status"],
        capture_output=True, text=True, check=False,
    )
    if p.returncode != 0:
        print(f"run-status read failed (rc={p.returncode}) — proceeding "
              "on fail-open", file=sys.stderr)
        return ""
    return p.stdout.strip()


#: The fields `decide` reads off a pull request. `state` is not optional since
#: DRE-4830: OPEN and MERGED are different decisions, and `gh pr list` defaults
#: to open-only — the DRE-2316 blindness, which is exactly how a merged PR came
#: to be invisible to this guard.
_PR_FIELDS = "number,headRefName,state,isCrossRepository"


def _pr_list(*args: str) -> list:
    """One `gh pr list --state all` read; [] on any failure (fail-open)."""
    p = subprocess.run(  # nosec B603 B607 — fixed-arg gh call, shell=False
        ["gh", "pr", "list", "--repo", _repo(), "--state", "all",
         "--json", _PR_FIELDS, *args],
        capture_output=True, text=True, check=False,
    )
    if p.returncode != 0:
        print(f"PR read failed (rc={p.returncode}: gh pr list "
              f"{' '.join(args)}) — proceeding on fail-open", file=sys.stderr)
        return []
    try:
        prs = json.loads(p.stdout or "[]")
    except json.JSONDecodeError:
        return []
    return prs if isinstance(prs, list) else []


def _card_prs(identifier: str) -> list:
    """The card's pull requests in EVERY state (number, head branch, state).

    A PLAIN LIST FIRST, not a search query: the twin PR may be seconds old and
    search-index lag would hide exactly the PR this guard exists to see. The
    `head:agent/<DRE-N>` search is the second read, and only when the plain list
    carried nothing for this card — a merged PR for an old card can fall off the
    newest-100 window, which is the half `reconcile.pr_for` covers with the same
    two queries in the other order.

    [] on any failure (fail-open — a blip parsed as no-PR reproduces the status
    quo, never strands the card).
    """
    prs = _pr_list("--limit", "100")
    if agent_pr(prs, identifier):
        return prs
    searched = _pr_list("--limit", "100", "--search", card_pr.head_search(identifier))
    if not agent_pr(searched, identifier) and card_pr.full(searched, 100):
        print(f"PR read for {identifier}: the listing is full and holds none of ours — "
              "proceeding on fail-open", file=sys.stderr)
    return prs + searched


def _gh_json(*args: str):
    """`gh` read → parsed JSON, or None on any failure (fail-open)."""
    p = subprocess.run(  # nosec B603 B607 — fixed-arg gh call, shell=False
        ["gh", *args], capture_output=True, text=True, check=False,
    )
    if p.returncode != 0:
        print(f"gh read failed (rc={p.returncode}: {' '.join(args)}) — "
              "proceeding on fail-open", file=sys.stderr)
        return None
    try:
        return json.loads(p.stdout or "null")
    except json.JSONDecodeError:
        return None


def _run_meta(run_id: str) -> dict:
    """This run's `created_at` and `workflow_id`. The workflow id, not the
    workflow NAME: a product stub may call the reusable planner under any
    name, and the run's own workflow is the one thing that is always right."""
    data = _gh_json("api", f"repos/{_repo()}/actions/runs/{run_id}")
    if not isinstance(data, dict):
        return {}
    return {"created_at": data.get("created_at") or "",
            "workflow_id": str(data.get("workflow_id") or "")}


def _workflow_runs(workflow_id: str) -> list:
    """The recent runs of the same workflow, newest first. Not filtered by
    status: a run that finished seconds ago may still have been in flight
    when this dispatch was created, which is exactly the case at issue."""
    data = _gh_json(
        "api",
        f"repos/{_repo()}/actions/workflows/{workflow_id}/runs"
        f"?per_page={_RUNS_PAGE}",
    )
    runs = (data or {}).get("workflow_runs") if isinstance(data, dict) else None
    return [
        {"id": str(r.get("id") or ""), "created_at": r.get("created_at") or "",
         "updated_at": r.get("updated_at") or "", "status": r.get("status") or "",
         "run_attempt": r.get("run_attempt") or 1}
        for r in (runs or [])
    ]


def _run_job_names(run_id: str) -> list:
    data = _gh_json("api", f"repos/{_repo()}/actions/runs/{run_id}/jobs")
    jobs = (data or {}).get("jobs") if isinstance(data, dict) else None
    return [j.get("name") or "" for j in (jobs or [])]


def _is_rerun() -> bool:
    """GitHub counts attempts from 1; anything above it was asked for again.
    An unreadable value is attempt 1 — the guard, not the carve-out."""
    try:
        return int(os.environ.get("GITHUB_RUN_ATTEMPT", "1")) > 1
    except (TypeError, ValueError):
        return False


def _door_opted_in() -> bool:
    """Would `linear_ops.card_via_door` ask the door in this step? Its own
    two conditions: the step names `BUREAU_READ_CARD_MAX_AGE`, and the door's
    mode is `on`. Neither prints anything."""
    return linear_ops._card_max_age() is not None and linear_ops._door_mode() == "on"


#: `_dispatched_at`'s answer per run id: a run's `created_at` never changes,
#: so the lane, the labels and the hand-back's card share one GitHub read.
_DISPATCHED_AT: dict = {}


def _dispatched_at() -> Optional[datetime]:
    """The instant this dispatch was made — the run's `created_at` — or None:
    a re-run, which carries the ORIGINAL dispatch's creation time and so says
    nothing about the card now, and a creation time that cannot be read.
    Read off GitHub once per process (`_DISPATCHED_AT`)."""
    if _is_rerun():
        return None
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    if not run_id:
        return None
    if run_id not in _DISPATCHED_AT:
        try:
            at = _moment(_run_meta(run_id).get("created_at") or "")
        except Exception:  # noqa: BLE001 — unreadable is live, as today
            at = None
        _DISPATCHED_AT[run_id] = at if at is not None and at.tzinfo is not None else None
    return _DISPATCHED_AT[run_id]


def _door_seen_after() -> Optional[datetime]:
    """The floor a door answer must have seen for a read about this dispatch
    — the run's `created_at` — or None, and then the door is not asked: a
    step that does not opt in to it (and costs no read of the run here), a
    re-run, a `created_at` that cannot be read. Never `seen_after=None`,
    which is no floor at all."""
    return _dispatched_at() if _door_opted_in() else None


def _live_card(identifier: str) -> dict:
    """The card as it is NOW, for the question whether it moved while this
    dispatch sat in the queue.

    Off the read door (DRE-8904) only when the door has SEEN the dispatch:
    its answer is taken when its `as_of` is at or after the run's
    `created_at` (`card_via_door`'s `seen_after`). A store that has applied
    every change up to a moment after the dispatch answers "did it move
    since" as well as a live read made at that moment. A step that does not
    opt in to the door costs no read of the run here. Otherwise — an older
    `as_of`, an unreadable `created_at`, a re-run, no door answer —
    `get_issue(fresh=True)`, exactly as before."""
    dispatched = _door_seen_after()
    if dispatched is not None:
        served = linear_ops.card_via_door(identifier, comments=1, seen_after=dispatched)
        if served is not None:
            return served[0]
    return linear_ops.get_issue(identifier, fresh=True)


def _current_lane(identifier: str) -> str:
    """The card's lane as it is NOW (`_live_card`) — because the whole
    question is whether it moved while this dispatch sat in the queue."""
    issue = _live_card(identifier)
    return (issue.get("state") or {}).get("name") or ""


def _card_labels(identifier: str) -> list:
    """The card's label names, as they are NOW (`_live_card`)."""
    issue = _live_card(identifier)
    return [n.get("name") or "" for n in
            ((issue.get("labels") or {}).get("nodes") or [])]


def _now() -> datetime:
    """The runner's clock, in UTC."""
    return datetime.now(timezone.utc)


def _hold_facts(identifier: str, since: datetime) -> tuple:
    """`(labels, comment_bodies, lane)` — the card's label names and its
    newest comment window, oldest→newest — as the card stood at or after
    `since`, the instant the build gate began (DRE-9340).

    `lane` is the card's lane off the live read, None when the door answered.
    The live read is `get_issue(fresh=True)` made after the gate began, a
    later floor than `_live_card`'s, so `cmd_gate` takes the lane and the
    thread off it rather than asking Linear the same two questions again.

    Never the snapshot and never `_live_card`: both may be a copy from before
    the park this read exists to see, because a twin dispatch is created
    before the run ahead of it dies. The door is asked for an answer that has
    seen `since` (`card_via_door`'s floor, replacing the job-start floor) when
    this step opts in to it; an older `as_of`, no answer, or the door off
    reads Linear live — `get_issue(fresh=True)` for the labels and
    `comment_bodies` for the thread. Raises when Linear cannot be read.

    Both paths read a fifty-comment window, so on a busy card the hold's
    stamp can fall out of it. That fails closed: with `needs-human` on and no
    stamp in view, `hold.reason_of` answers `manual`, `hold.respects` holds
    it, and the gate skips — a buried stamp never builds a held card."""
    if _door_opted_in():
        served = linear_ops.card_via_door(identifier, seen_after=since)
        if served is not None:
            node = served[0]
            return (
                [n.get("name") or "" for n in ((node.get("labels") or {}).get("nodes") or [])],
                [c.get("body") or "" for c in linear_ops.window_nodes(node.get("comments"))],
                None,
            )
    issue = linear_ops.get_issue(identifier, fresh=True)
    labels = [n.get("name") or "" for n in ((issue.get("labels") or {}).get("nodes") or [])]
    lane = (issue.get("state") or {}).get("name") or ""
    return labels, linear_ops.comment_bodies(identifier), lane


def _newest_comment(identifier: str) -> str:
    """The card's newest comment body, or '' when it has none."""
    bodies = linear_ops.comment_bodies(identifier)
    return bodies[-1] if bodies else ""


def _plan_siblings(identifier: str, own_run_id: str,
                   refused=frozenset) -> list:
    """The runs of this workflow, on this card, that were in flight when this
    dispatch was created. [] on any unreadable answer — fail-open.

    The workflow is shared by every card, so the in-flight candidates are
    repo-wide and `planning_sibling` is what narrows them to this one,
    passing over a run whose skip receipt `refused` names (DRE-11553).
    """
    meta = _run_meta(own_run_id)
    if not meta.get("created_at") or not meta.get("workflow_id"):
        return []
    runs = _workflow_runs(meta["workflow_id"])
    if window_may_be_short(runs, meta["created_at"]):
        print(f"every one of the {len(runs)} planner runs read is newer than "
              f"this dispatch — {identifier}'s own cohort is past the window's "
              "edge and a sibling there would not be seen", file=sys.stderr)
    candidates = in_flight_when_dispatched(runs, own_run_id, meta["created_at"])
    return planning_sibling(candidates, identifier, _run_job_names, refused)


def _refused_on_card(identifier: str) -> frozenset:
    """`refused_runs` off the card's thread as it is now — off Linear, never
    the read door (`door=False`). plan.yml runs this step with the door on and
    a 120 s card max age, and the receipt wanted is seconds old, written by
    another job, so no floor of this one's demands it: the door's copy would
    routinely miss it and count the run that refused, the 6:41 PM PT sequence
    over again. Raises when Linear cannot be read, and `planning_sibling` then
    counts every run."""
    return refused_runs(linear_ops.comment_records(identifier, door=False))


# --- condition (f): the hand-back's reads and its one fire (DRE-7110) ---------

def _one_off_card(identifier: str) -> Optional[dict]:
    """The card, when it is a stamped one-off with no children
    (`stamped_one_off`); None otherwise, and None when either read fails —
    an unreadable card is decided exactly as it was before the hand-back.

    The shape stamp is read off the WHOLE thread (DRE-5644): it is written
    once, when the card enters Planning, and a busy card buries it.

    Off the read door first (DRE-8904): one `comments="all"` read carries
    the fields, the whole thread and whether the card has a child — the door
    lists children by id, and only whether there is one is needed. This card
    is what the build is dispatched with, so it holds to `_live_card`'s
    floor: the door's copy only once its `as_of` is at or after the run's
    `created_at` (`_door_seen_after`) — a copy from before the planner's
    last edits would send the build the old title, description or labels.
    A thread the door cannot vouch for, an older `as_of`, a re-run or an
    unreadable `created_at` read the same card from the door's Linear copy,
    `door_reads.linear_cards` with every comment (DRE-9311) — one read of
    the fields and the whole thread, without asking the door a second time.
    A card Linear does not return is an unreadable card."""
    try:
        dispatched = _door_seen_after()
        served = (linear_ops.card_via_door(identifier, comments="all", seen_after=dispatched)
                  if dispatched is not None else None)
        if served is not None:
            issue = served[0]
        else:
            found = door_reads.linear_cards([identifier], comments="all")
            if not found:
                raise linear_ops.LinearError(f"Linear returned no card {identifier}")
            issue = found[0]
        bodies = [c.get("body") or "" for c in linear_ops.window_nodes(issue.get("comments"))]
    except Exception as e:  # noqa: BLE001 — an unreadable card is today's decision
        print(f"hand-back read failed ({e}) — deciding as before",
              file=sys.stderr)
        return None
    has_children = bool(((issue.get("children") or {}).get("nodes")) or [])
    shape = routing_verdict.shape_of(bodies)
    return issue if stamped_one_off(issue.get("title") or "", has_children,
                                    shape) else None


def _build_workflow() -> str:
    """The BUILD stub's filename in this repo — `reconcile.build_workflow`'s
    rule, read off `REPO` because a planner run carries no `REPO_SLUG`: in
    bureau-pipeline `agent-task.yml` is the reusable definition and its runs
    exist under `self-agent-task.yml`."""
    name = _repo().rsplit("/", 1)[-1].lower()
    return "self-agent-task.yml" if name == "bureau-pipeline" else "agent-task.yml"


def _build_job_names(run_id: str) -> list:
    """One build run's job names. Raises when they cannot be read: a run the
    hand-back cannot attribute might be this card's build."""
    data = _gh_json("api", f"repos/{_repo()}/actions/runs/{run_id}/jobs")
    jobs = data.get("jobs") if isinstance(data, dict) else None
    if jobs is None:
        raise RuntimeError(f"the jobs of build run {run_id} could not be read")
    return [j.get("name") or "" for j in jobs if isinstance(j, dict)]


def _build_in_flight(identifier: str) -> bool:
    """Is a build run for this card queued or running? The question
    `reconcile.build_run_refusal` answers, asked with this guard's own reads:
    reconcile's Actions read is silent without the sweep's dispatch token, and
    a planner run has none, so an unreadable listing would read as an empty
    one. Here it raises, and the caller fires nothing."""
    data = _gh_json(
        "api",
        f"repos/{_repo()}/actions/workflows/{_build_workflow()}/runs"
        f"?per_page={_RUNS_PAGE}",
    )
    runs = data.get("workflow_runs") if isinstance(data, dict) else None
    if runs is None:
        raise RuntimeError(f"the {_build_workflow()} run listing could not be read")
    live = [{"id": str(r.get("id") or ""), "status": r.get("status") or ""}
            for r in runs
            if isinstance(r, dict) and r.get("status") in stranded_fix.IN_FLIGHT_STATUSES]
    return bool(sibling_on_this_card(live, identifier, _build_job_names))


def _build_started(card: dict) -> bool:
    """A start receipt newer than the card's newest entry into its lane —
    DRE-7108's definition of started, `reconcile.build_started`, which raises
    when the lane history cannot be read."""
    import reconcile  # noqa: PLC0415 — the sweep's module; it imports this one

    return reconcile.build_started(card)


def _hand_back(identifier: str, card: dict) -> None:
    """Fire at most one build for a one-off the planner was sent (DRE-7110).

    Nothing is fired when the build is already running — a build run in
    flight, or a start receipt newer than the card's entry into In Progress
    (today: the build run's own start-lane → In Progress move on a labeled one-off)
    — or when either cannot be read. The sweep's not-started re-fire (DRE-7108)
    starts the card as `agent-execute` within `START_MINUTES` then, and is the
    backstop for a failed fire too."""
    try:
        running = _build_in_flight(identifier) or _build_started(card)
    except Exception as e:  # noqa: BLE001 — unreadable liveness fires nothing
        print(f"plan-gate: whether {identifier}'s build is running could not be "
              f"read ({e}) — nothing fired; the sweep's not-started re-fire "
              f"starts it within {lane_contract.START_MINUTES} minutes",
              file=sys.stderr)
        return
    if running:
        print(f"plan-gate: {identifier}'s build is already running — nothing fired")
        return
    ok, err = plan_run.fire(card, _repo(), event=plan_run.EXECUTE_EVENT)
    if ok:
        print(f"plan-gate: {identifier} handed back as {plan_run.EXECUTE_EVENT}")
    else:
        print(f"plan-gate: {identifier} hand-back failed — {err}", file=sys.stderr)


def _emit(skip: bool, reason: str) -> None:
    lines = [f"skip={'true' if skip else 'false'}", f"reason={reason}"]
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a") as f:
            f.write("\n".join(lines) + "\n")
    for line in lines:
        print(line)


def _receipt(identifier: str, decision: Decision, did_nothing: str) -> None:
    """The ONE skip receipt both gates post — one call site, so the act
    registry's single `🤖 Dispatch skipped` declaration keeps matching
    exactly one site (check_act_receipts.py refuses a declaration that
    matches two). It opens the same way for every reason: a real duplicate
    says so in its reason, and a held card (DRE-9340) is not one.
    `did_nothing` is what this rail did not do."""
    run_url = (
        f"{os.environ.get('GITHUB_SERVER_URL', 'https://github.com')}"
        f"/{_repo()}/actions/runs/{os.environ.get('GITHUB_RUN_ID', '')}"
    )
    try:
        linear_ops.cmd_comment(
            identifier,
            f"🤖 Dispatch skipped: {decision.reason}. {did_nothing} "
            f"Run: {run_url}",
        )
    except Exception as e:  # noqa: BLE001 — reporting never blocks the skip
        print(f"skip receipt failed ({e}) — skipping anyway", file=sys.stderr)


def cmd_gate(identifier: str) -> None:
    """The build guard. Every read fails open on its own, so a Linear blip costs
    the comment half or the lane half and a GitHub blip costs the PR half, and
    none of them costs a healthy card its build.

    The comments come from agent-task's card snapshot when this step was
    handed one (Stage 2 #10): taken at the top of this same job, seconds ago.
    A twin dispatch waits in the per-card concurrency group until the first
    run is over, so the first run's heartbeat is on the card before the twin's
    snapshot is taken. The LANE is always this step's own fresh
    read — whether the card moved while the dispatch sat queued is the
    question.

    The HOLD is read as of the instant this step began (`_hold_facts`, DRE-9340),
    which is read off the runner's clock before anything else: the run ahead of
    a twin parks the card before it ends, and the twin's snapshot can predate
    that park. When that read went to Linear live it is also the lane and,
    with no snapshot, the comments: the same two reads, made later."""
    import agent_task_snapshot

    since = _now()
    try:
        labels, hold_bodies, live_lane = _hold_facts(identifier, since)
    except Exception as e:  # noqa: BLE001 — an unreadable hold proceeds
        print(f"hold read failed ({e}) — proceeding on fail-open",
              file=sys.stderr)
        labels, hold_bodies, live_lane = None, None, None
    snap = agent_task_snapshot.load(identifier)
    try:
        if snap:
            bodies = agent_task_snapshot.comment_bodies(snap)
        elif live_lane is not None:
            bodies = list(hold_bodies or [])
        else:
            bodies = linear_ops.comment_bodies(identifier)
    except Exception as e:  # noqa: BLE001 — an unreadable card proceeds
        print(f"comment read failed ({e}) — proceeding on fail-open",
              file=sys.stderr)
        bodies = []
    if live_lane is not None:
        lane = live_lane
    else:
        try:
            lane = _current_lane(identifier)
        except Exception as e:  # noqa: BLE001 — an unreadable lane proceeds
            print(f"lane read failed ({e}) — proceeding on fail-open",
                  file=sys.stderr)
            lane = ""
    decision = decide(
        identifier,
        os.environ.get("GITHUB_RUN_ID", ""),
        bodies,
        _run_status,
        _card_prs(identifier),
        card_lane=lane,
        labels=labels,
        hold_bodies=hold_bodies,
    )
    decision = sign_in_gate(identifier, decision,
                            lambda: sign_in_health.probe(os.environ))
    if decision.skip:
        _receipt(identifier, decision, "This run created no branch or PR.")
    _emit(decision.skip, decision.reason)


def cmd_plan_gate(identifier: str) -> None:
    """The planner's gate (DRE-3409). Every read fails open on its own, so a
    GitHub blip costs the run-overlap half and a Linear blip costs the lane
    half or the park half, and none of them costs the epic its plan. The
    hand-back (f) is the one fire this guard makes, and an unreadable answer
    there fires nothing (DRE-7110)."""
    own_run_id = os.environ.get("GITHUB_RUN_ID", "")
    if _is_rerun():
        # A re-run is somebody ASKING for this run again — a person in the
        # Actions UI, or limit_recovery.py bringing a limit death back by
        # re-running the original run rather than re-planning a card past
        # Planning exit. Both questions below are about the DISPATCH, and a
        # re-run answers neither: it carries the original run's creation time
        # and the original trigger lane, so both checks would read the world
        # having moved on since a dispatch nobody is making again.
        _emit(False, f"run attempt {os.environ.get('GITHUB_RUN_ATTEMPT')} for "
                     f"{identifier} is a re-run — proceeding")
        return
    try:
        in_flight = _plan_siblings(identifier, own_run_id,
                                   lambda: _refused_on_card(identifier))
    except Exception as e:  # noqa: BLE001 — an unreadable run list proceeds
        print(f"run-overlap read failed ({e}) — proceeding on fail-open",
              file=sys.stderr)
        in_flight = []
    try:
        lane = _current_lane(identifier)
    except Exception as e:  # noqa: BLE001 — an unreadable card proceeds
        print(f"lane read failed ({e}) — proceeding on fail-open",
              file=sys.stderr)
        lane = ""
    trigger_state = os.environ.get("TRIGGER_STATE", "")
    labels, newest = [], ""
    if fired_for_park_lane(trigger_state):
        # Condition (e)'s two reads, made for a park-lane dispatch only.
        try:
            labels = _card_labels(identifier)
        except Exception as e:  # noqa: BLE001 — an unreadable card proceeds
            print(f"label read failed ({e}) — proceeding on fail-open",
                  file=sys.stderr)
        try:
            newest = _newest_comment(identifier)
        except Exception as e:  # noqa: BLE001 — an unreadable card proceeds
            print(f"comment read failed ({e}) — proceeding on fail-open",
                  file=sys.stderr)
    card = None
    if fired_for_hand_back_lane(trigger_state, lane):
        # Condition (f)'s reads, made for an In Progress dispatch only.
        card = _one_off_card(identifier)
    decision = plan_decide(
        identifier, trigger_state, lane, in_flight,
        sent_by_run=os.environ.get("SENT_BY_RUN", ""),
        labels=labels, newest_comment=newest, one_off=card is not None,
    )
    if decision.skip:
        _receipt(identifier, decision,
                 "This run planned nothing and moved no lane.")
    if decision.hand_back and card is not None:
        _hand_back(identifier, card)
    _emit(decision.skip, decision.reason)


def main(argv: list) -> int:
    if len(argv) == 3 and argv[1] == "gate":
        cmd_gate(argv[2])
        return 0
    if len(argv) == 3 and argv[1] == "plan-gate":
        cmd_plan_gate(argv[2])
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
