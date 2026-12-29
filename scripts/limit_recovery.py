#!/usr/bin/env python3
"""Bring a limit death back when the world changes (DRE-3171, stdlib only).

A limit death (dead_run.py, class `limit`) leaves ONE marker on the card and
moves nothing: the run hit the Claude account's usage limit or Linear's request
budget, which was never the card's fault, and retrying into the same wall is
what the medic used to do — once, immediately, spending an attempt, after which
nothing ever came back to the card. The CEO's instruction, verbatim: "Once I
release [the account] it should automatically pick that up."

This is the other half. (When Linear refuses the medic's marker write, the
run keeps the death as its own record and the sweep writes the marker from it
before this pass reads the board — `limit_death_record.py`, DRE-5837.) Once
per pass the reconcile sweep hands `recover()` the board it already read; for every card whose NEWEST `🪦 limit-death:` marker
is the latest pipeline receipt on it, the stage that died is re-entered when
EITHER

  * the marker's reset time has passed, or
  * the active account differs from the one the marker recorded — the seam
    DRE-3170 fills; `None` means only the clock can trigger, and a marker that
    recorded no account cannot be "switched from", or
  * the marker is a Linear limit with no reset time at all. Linear's quota is
    hourly and its reset header is rarely in the error text; the sweep running
    this has just READ the board through that same quota, which is the
    evidence it refilled. A Claude limit with no reset time waits for the
    account switch, because nothing here has evidence about it. Since
    DRE-5455 a Claude marker always carries a reset — an `assumed=yes` one,
    five hours after the run, when the run named none — so that wait is now
    only for markers written before it.

## A review that succeeded is the wall coming down (DRE-8690)

On 2026-11-01 the fleet's Claude account hit its monthly spend limit at 11:34
AM PT, the credential was rotated at 1:08 PM, and a review on PR #4470
succeeded at 1:25 PM. The two reviews the medic had marked waited for their
markers' reset, 5:00 PM, because the account switch above is unwired on
purpose (DRE-5456: no sweep holds the Claude credential). So the sweep hands
`recover()` one more fact, `wall_down_at`: when the newest critic verdict in
this repository landed. A verdict is a Claude run that succeeded, so a
`kind=claude stage=review` marker whose own comment is older than it is
re-entered now — the stage a re-run answers, and the one the verdict speaks
for. Every other marker keeps the triggers above: a verdict says nothing of
Linear's quota, and a build is not re-entered on a review's word. `None`, an
unreadable listing or a repository with no verdict, leaves the clock alone,
and so does a marker whose comment carries no readable time.

It is bounded the way every review re-run is: a re-run keeps its run id, the
medic marks a run id once, and this pass's `🔁` receipt closes the marker, so a
review re-run here that dies on the wall again is not re-run again. The sweep's
crashed-review pass finds it at its retry cap with no live marker and reports
it to a person.

## Re-entry is the stage's own front door

  * `classify` / `plan` — the card re-enters Planning. The relay's planner
    trigger is Planning ENTRY (agent-bureau `cloud/relay`: "card enters
    Planning → agent-plan"), so a card already sitting in Planning — which is
    where plan.yml's failure paths leave it — is bounced out through Intake,
    the lane before Planning exit that nothing polices, and straight back.
    Two writes, said out loud on the receipt, because a same-lane write fires
    no webhook and the planner would never start. A card in Intake, Queued
    (under either of its names, `QUEUE_LANES`) or Triage simply enters
    Planning. A card in a WORK lane is different: an epic
    already In Progress is one the CEO has approved, through plan.yml's
    ACTIVATE route (which runs no review after DRE-5281 — the second critic
    reads the plan while the epic is still in Planning, DRE-5268), and
    dragging that back to Planning would undo the approval and fire a
    plan-mode run — so there the ORIGINAL run is re-run, which keeps its own
    trigger.

## Nothing waits without a clock, a switch, or a person being told

The nudge loop leaves a limit-parked card alone, which is right while a
trigger can still fire and wrong forever if none can. A marker with no reset
time and no recorded account (an API `rate_limit_error` carries no `resets …`;
so does a reset in a zone the parser does not read), or a PR-stage marker
naming no run to re-run, gets ONE `⚠️ limit-recovery:` receipt saying what a
person does. That receipt opens with a glyph, so it CLOSES the marker: the card
is back on the sweep's ordinary clock rather than hidden from it, and the sweep
is not red on every pass for a card nobody was told about.
  * `build` — the card moves to the start lane, `lane_contract.START_LANE`
    (DRE-7111), whose entry dispatches its build. A card already there gets
    the sweep's own re-dispatch instead, because a same-lane write fires no
    webhook — the rule the write layer's restart follows (DRE-7109). Under the
    shipped contract that is a card in the lane the start lane names (DRE-3062
    died at `Card → In Progress` and never left it); once the flip sets
    `build_start.lane` to In Progress, it is every card that died building.
    A card carrying `no-code` is never re-entered (DRE-9154): a person builds
    it, so it gets one hand-off receipt closing the marker and one
    `no-code-in-build-lane:` line (`NO_CODE_TAG`), and keeps its lane.
  * `fix` / `review` / `sync` — the ORIGINAL GitHub run the marker names is
    re-run, failed jobs only. Never a workflow_dispatch: the rerun keeps the
    run's own event, PR and head, which is what the fix loop, the critic and
    linear-sync all read.
  * `review` on a card in Planning (DRE-5640) is the second critic's review,
    and nothing here re-enters it. A re-run keeps its run id, and the medic
    marks a run id once, so a re-run dying on the same wall would leave no
    marker and nothing would bring it back. The re-review watcher asks for the
    review again as a fresh run (`rereview_watch`, DRE-5842), and it reads
    the Claude wall: while the marker's reset is ahead it waits, and once the
    reset has passed it asks at once, its own grace (`REREVIEW_GRACE_MINUTES`)
    behind the tombstone long run out. A hand-off receipt from this pass
    parks the epic for a person instead. A review that dies again on the
    same wall is marked again, so the bound below still counts it; this pass
    says so on its line and makes no write. The hand-off checks still come
    first, so a review death a person must see is told.

## The assumed clock is bounded (DRE-5640)

An assumed reset is a guess that the wall is the five-hour usage window.
Claude has caps nothing here has the wording of — a weekly cap, a monthly
spend limit — and under one of those a card would die, wait five hours and
come back, for days. So when the newest marker is an assumed Claude one and
the window holds CLAUDE_ASSUMED_DEATHS_MAX of them created within the last
CLAUDE_ASSUMED_SPAN_HOURS, after the newest hand-off receipt, the card is
handed to a person. The hand-off closes the marker and the count starts over
behind it; a comment with no `createdAt` is not counted, so an unknown age
never hands a card off.

## Every marker has a clock (DRE-4208)

DRE-3682 stood five days on a Linear classify marker with nothing under it:
a waiting card printed `is waiting until …` on every pass, a held card was
skipped silently, and a Planning review death was left to a watcher nothing
checked had come. So every marker's age is read off its own comment node
(`marker_node`, `marker_age_minutes` — the node's `createdAt`, through
`_created`), and one that has stood LIMIT_DEATH_CLOCK_MINUTES (six hours; the
Claude window is five) with no re-entry this pass can make gets ONE hand-off
receipt whose reason opens on STOOD_PHRASE, plus an `ERROR:` line the sweep
files as a standing defect, never a write failure. That covers a card still
waiting on its trigger, a held card (exempt from being re-entered, never from
being noticed) and a Planning review death the watcher never answered. A card
whose trigger has fired is re-entered as before — the re-entry answers the
clock — or, with no WIP room, keeps its `ready` line and gains an `ERROR:`
line but no receipt, because a hand-off would close the marker and stop the
recovery. An unknown age is never stale, and neither is a marker whose
stated reset is still ahead (a day out, on a weekly cap): the re-entry is
coming, and a hand-off would close the marker before it did. Only a held
card is handed off before its reset. A Planning review death's clock runs
from the later of the marker and its reset, because the watcher asks for the
review only once the reset has passed: a reset that only just arrived has not
yet given the watcher its turn. The marker's own paragraph names the clock.

## The writes are injected, and why

The lane contract (DRE-2859, `ready_lane_writers.py`) attributes a lane write
to the ACTOR that runs the module, and the actor here is the sweep:
`reconcile.py` is a declared writer of the start lane, this module is not and
should not be. So `move`, `dispatch` and `rerun` arrive from the caller — the sweep passes
`linear_ops.cmd_state`, its own `redispatch` and `gh run rerun` — and the only
seam this module touches itself is the comment writer, for the receipt. The
same shape makes the whole decision testable without Linear or GitHub.

## What a "newer receipt" is

The board read carries comment bodies in order and no timestamps, so newer is
positional. A later comment closes the marker when the PIPELINE wrote it, and
without an authorship read (one request per card, against the very quota this
module exists to spare) that is read off the body itself, two ways: the
`📎 pipeline-act:` trailer every composed act ends with, or an opening glyph
from RECEIPT_GLYPHS — the finite set the pipeline's card writers open with
(🧹 the sweep, 🧠 ⏳ the run's heartbeats, 🤖 the report step, 🪦 🚨 🛑 🙋 the
dead-run, hold, blocker and escalation receipts, and this module's own 🔁 and
⚠️). It used to be "any non-ASCII first character", and the critic on #279
showed what that does: a person's "👍 approved, go ahead" read as the
pipeline's own receipt, closed the marker, and the sweep silently stopped
bringing the card back — the stall this module exists to end. So the set is
enumerated as data, a glyph people reach for (👍 🎉 👀 ✅ ❌ 🙏) is not in it, and
a receipt the pipeline opens with a glyph not listed here simply does not close
the marker — the safe direction, because the recovery's own receipt always does.

Bounded by `wip_room` per pass — except a `review` re-entry, which re-runs an
existing review run, starts no build and takes no build's slot, so it neither
waits on the room nor spends it (DRE-8690); skips terminal cards (Done / Canceled /
Duplicate) and cards held for a human (`needs-human`), which the sweep leaves
alone everywhere else too — EXCEPT a held card's `sync` stage (Stage 2 fix
#23, `hold_blocks_stage`): re-running Linear Sync's card-done is bookkeeping
for a PR that already merged, not agent work the hold was put there to stop. A write that does not land is reported on an
`ERROR:` line — the sweep adds it to its write ledger and goes red, like every
other write — and no receipt is posted for it, so the next pass retries.
"""

from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dead_run  # noqa: E402 — the marker's one definition
from lane_contract import QUEUE_LANE, QUEUE_LANES  # noqa: E402 — the queue, written and read (DRE-6745)
from lane_contract import START_LANE  # noqa: E402 — the lane a build re-enters through (DRE-7111)
import hold  # noqa: E402 — DRE-6182: the one answer to "does this reader honor the hold"
import linear_ops  # noqa: E402 — the comment window's one direction (DRE-3250)
import medic_retry  # noqa: E402 — the park rule's one definition (Stage 2 fix #23)
import pipeline_act  # noqa: E402 — the trailer is the one claim of pipeline authorship
import review_rerun  # noqa: E402 — the re-run-the-review act's one spelling

RECOVERY_TAG = "limit-recovery"
RECOVERY_MARK = f"🔁 {RECOVERY_TAG}:"
# The hand-off: one receipt, a glyph first so it closes the marker.
HANDOFF_MARK = f"⚠️ {RECOVERY_TAG}:"

TERMINAL_LANES = ("Done", "Canceled", "Duplicate")
PLANNING_STAGES = ("classify", "plan")
RERUN_STAGES = ("fix", "review", "sync")
PLANNING_LANE = "Planning"
BOUNCE_LANE = "Intake"   # before Planning exit: not policed, and Planning entry re-fires the planner
# The lanes a planning-stage card may ENTER Planning from. Anything else is a
# card past Planning exit (Green Light, the start lanes, In Review), and a
# plan death there is re-run in place — never re-planned. The queue is read by
# membership in `QUEUE_LANES`, so a card parked under either name re-enters
# (DRE-6745).
REPLAN_FROM = ("Intake", *QUEUE_LANES, "Triage")
# A build re-enters through the start lane, the contract's and never a name
# here (DRE-7111): a card already in it is re-dispatched in place.
BUILD_LANE = START_LANE
# The bound on DRE-5455's assumed Claude clock (DRE-5640): this many assumed
# deaths inside this many hours is a wall that is not the five-hour window.
CLAUDE_ASSUMED_DEATHS_MAX = 3
CLAUDE_ASSUMED_SPAN_HOURS = 24
# The clock on every marker (DRE-4208): one definition, in dead_run, because
# the marker's own paragraph names it too.
LIMIT_DEATH_CLOCK_MINUTES = dead_run.LIMIT_DEATH_CLOCK_MINUTES
# The clock's hand-off reason and its red-run line both open on this phrase,
# and the sweep routes the line to its standing-defect ledger by it.
STOOD_PHRASE = "the limit-death marker has stood"
# DRE-9154: a `no-code` card is a person's to build, and the relay refuses
# to dispatch one. Both sweep paths that start a build — this pass's build
# re-entry and reconcile's not-started re-dispatch — hold it back with one
# line opening on this tag, spelled here once and declared in
# config/proof-reach.json `log_lines` so the epic's proof run may read it.
NO_CODE_TAG = "no-code-in-build-lane:"
# Moving the card there is a person's act — the console's Answer or a board move.
HAND_WORK_LANE = "Hand-work"
_COUNT_WORDS = ("no", "one", "two", "three", "four", "five", "six", "seven",
                "eight", "nine")


class RecoveryFailed(RuntimeError):
    """A re-entry that did not land. Reported, never swallowed, never receipted."""


class ReviewWaits(RuntimeError):
    """A review of the pull request is waiting or running, so a restart would
    cancel it (DRE-14286). Nothing failed: the marker stays for the next pass."""


# The glyphs the pipeline's card writers open a receipt with — the finite
# set, as data (see the module docstring for why "any non-ASCII character"
# was the wrong proxy). Kept to the writers a limit-parked card can actually
# hear from: the sweep, the run itself, the report step, the medic and the
# dead-run/hold/blocker/escalation receipts. ✅ and ❌ are deliberately absent:
# people reach for them, and the one pipeline ✅ (card-done) lands on a card
# that is already Done and skipped here.
RECEIPT_GLYPHS = (
    "🧹", "🧠", "⏳", "🤖", "🪦", "🚨", "🛑", "🙋", "🧯", "🔌", "♻️", "🩺",
    "🔧", "🔀", "⚡", "🔓", "🚫", "🏁",
    RECOVERY_MARK[:1], HANDOFF_MARK[:2],
)


def is_receipt(body: str) -> bool:
    """True when `body` is something the PIPELINE wrote on the card: it
    carries the act trailer, or opens with one of RECEIPT_GLYPHS."""
    text = body or ""
    if pipeline_act.read_trailer(text) is not None:
        return True
    stripped = text.lstrip()
    return any(stripped.startswith(glyph) for glyph in RECEIPT_GLYPHS)


def waiting(bodies) -> dict | None:
    """The newest limit-death marker on the card, or None when a later
    pipeline receipt has superseded it (or there never was one)."""
    newest = None
    for body in bodies or []:
        parsed = dead_run.parse_limit_marker(body)
        if parsed is not None:
            newest = parsed
        elif is_receipt(body):
            newest = None
    return newest


def trigger(marker: dict, now: datetime, active_account: str | None) -> str | None:
    """Why the card may come back now — one plain sentence — or None."""
    recorded = marker.get("account")
    if recorded and active_account and recorded != active_account:
        return f"account switched {recorded} → {active_account}"
    reset = marker.get("reset")
    if reset is not None:
        return f"window reset at {dead_run.pacific(reset)}" if now >= reset else None
    if marker.get("kind") == "linear":
        return ("Linear's quota answered this sweep's own board read, so it has "
                "refilled")
    return None


def wall_down(card: dict, marker: dict, wall_down_at: datetime | None) -> str | None:
    """The wall-down trigger (DRE-8690) — one plain sentence — or None.

    Only a `kind=claude stage=review` marker takes it, and only when its own
    comment is older than `wall_down_at`, the newest critic verdict in this
    repository: a review on the same account succeeded after this death."""
    if (wall_down_at is None or marker.get("kind") != "claude"
            or marker.get("stage") != "review"):
        return None
    node = marker_node(card)
    created = _created(node) if node is not None else None
    if created is None:
        return None  # an unknown age is never "older than" anything
    if created.tzinfo is None:
        created = created.replace(tzinfo=wall_down_at.tzinfo)
    if created >= wall_down_at:
        return None
    return (f"the wall is down: a review on the same account succeeded after "
            f"this death, at {dead_run.pacific(wall_down_at)}")


def _until(marker: dict) -> str:
    reset = marker.get("reset")
    if reset is not None:
        assumed = " (assumed — the run named no reset)" if marker.get("assumed") else ""
        return f"until {dead_run.pacific(reset)}{assumed}"
    if marker.get("account"):
        return f"until the account switches away from {marker['account']}"
    return "for an account switch, and the marker recorded no account"


def _bodies(card: dict) -> list[str]:
    """The card's comment window, oldest→newest — `waiting()` reads the NEWEST
    marker and the receipts that supersede it, so the order and WHICH fifty
    both matter (`linear_ops.window_nodes`, DRE-3250)."""
    return [n.get("body") or "" for n in linear_ops.window_nodes(card.get("comments"))]


def _created(node: dict) -> datetime | None:
    try:
        return datetime.fromisoformat((node.get("createdAt") or "").replace("Z", "+00:00"))
    except ValueError:
        return None


def marker_node(card: dict) -> dict | None:
    """The comment node the card's waiting marker was parsed from — the walk
    `waiting()` makes, over nodes instead of bodies — so it is None exactly
    when `waiting(_bodies(card))` is (DRE-4208)."""
    newest = None
    for node in linear_ops.window_nodes(card.get("comments")):
        body = node.get("body") or ""
        if dead_run.parse_limit_marker(body) is not None:
            newest = node
        elif is_receipt(body):
            newest = None
    return newest


def marker_age_minutes(node: dict | None, now: datetime) -> float | None:
    """How long the marker has stood, or None when its node carries no
    readable `createdAt` — an unknown age is never stale (DRE-4208)."""
    created = _created(node) if node is not None else None
    if created is None:
        return None
    return (now - created).total_seconds() / 60


def count_assumed_deaths(card: dict, now: datetime) -> int:
    """How many assumed-clock Claude deaths the card's window holds that were
    created within the last CLAUDE_ASSUMED_SPAN_HOURS and after the newest
    hand-off receipt (DRE-5640). A node with no readable `createdAt` is not
    counted: an unknown age never hands a card off."""
    span = timedelta(hours=CLAUDE_ASSUMED_SPAN_HOURS)
    count = 0
    for node in linear_ops.window_nodes(card.get("comments")):
        body = node.get("body") or ""
        if body.lstrip().startswith(HANDOFF_MARK):
            count = 0
            continue
        parsed = dead_run.parse_limit_marker(body)
        if parsed is None or parsed.get("kind") != "claude" or not parsed.get("assumed"):
            continue
        created = _created(node)
        if created is not None and now - created <= span:
            count += 1
    return count


def _held(card: dict) -> bool:
    """Does this pass stand down for the card's hold? The reason decides, read
    off the window the pass already holds for its markers (DRE-6182)."""
    return hold.respects(
        (card.get("labels") or {}).get("nodes", []), _bodies(card), "limit-recovery"
    )


def hold_blocks_stage(stage: str) -> bool:
    """Does a `needs-human` hold stop this pass from re-entering `stage`?

    Stage 2 fix #23. The hold is a person saying "no more agent work here",
    and re-entering a build, fix, review or plan stage IS agent work. Re-running
    a `sync` stage is not: it is Linear Sync's card-done finishing bookkeeping
    for a PR that already merged. On 2026-10-02 DRE-5620 and DRE-5622 sat In
    Review behind a leftover hold label because this pass skipped every held
    card, sync deaths included.

    The rule is the medic retry gate's, not a copy: the stage is mapped back
    to the workflow it was read from (`dead_run.workflow_for_stage`, the same
    table the marker was written from) and asked of
    `medic_retry.park_rule_applies`. An unknown stage maps to no workflow,
    and no workflow keeps the hold — fail closed, as the gate does.
    """
    return medic_retry.park_rule_applies(dead_run.workflow_for_stage(stage or ""))


def _lane(card: dict) -> str:
    return (card.get("state") or {}).get("name") or ""


def no_code(card: dict) -> bool:
    """Does the card carry `no-code` (DRE-9154)? Compared lower-cased, the
    way the sweep's `counts_against_wip` reads it."""
    return any(
        (lbl.get("name") or "").lower() == linear_ops.NO_CODE_LABEL
        for lbl in (card.get("labels") or {}).get("nodes", [])
    )


def no_code_line(ident: str, lane: str, path: str) -> str:
    """The one line a path that held back a `no-code` card prints (DRE-9154).
    `path` names it: `reconcile` or `limit-recovery`."""
    return (f"{NO_CODE_TAG} {ident} in {lane} — carries {linear_ops.NO_CODE_LABEL}, "
            f"so {path} dispatched nothing; a person moves it to {HAND_WORK_LANE}")


def _needs_rerun(card: dict, marker: dict) -> bool:
    """Whether re-entry means re-running the original run: every PR stage,
    and a planning stage whose card is already past Planning exit."""
    stage = marker.get("stage")
    if stage in RERUN_STAGES:
        return True
    return stage in PLANNING_STAGES and _lane(card) not in (PLANNING_LANE, *REPLAN_FROM)


def _way_back(card: dict, stage: str) -> str:
    """What a person does to bring the card back by hand."""
    if stage == "review" and _lane(card) == PLANNING_LANE:
        # The second critic's review: a re-run keeps its run id, which the
        # medic has already marked, so a re-run is the one way NOT back.
        return (f"the second critic's review comes back as a fresh run: "
                f"the re-review watcher asks for it on its own, or a "
                f"person posts `{review_rerun.RERUN_REVIEW_ACT}` on the "
                f"epic. Not Re-run failed jobs: a re-run keeps the dead "
                f"run's id, and a second death on it is never marked")
    return ("a person re-enters the card by hand: Intake then "
            f"Planning for a classify or plan stage, {BUILD_LANE} for a build, "
            "and Re-run failed jobs for a fix, review or sync run")


def _stood(age: float) -> str:
    return f"{STOOD_PHRASE} {age / 60:.1f} hours"


def stood_reason(card: dict, marker: dict, age: float, *, held: bool) -> str:
    """The clock's hand-off reason (DRE-4208): it opens on STOOD_PHRASE and
    the age, says what kept the card from coming back, and the way back."""
    stage = marker.get("stage") or ""
    if held:
        why = (f"the card is held for a person ({dead_run.HOLD_LABEL}), so this "
               f"sweep never re-enters the {stage} stage")
    elif stage == "review" and _lane(card) == PLANNING_LANE:
        why = "the re-review watcher has not asked for the review again"
    else:
        why = f"nothing has brought it back ({_until(marker)})"
    hours = f"{LIMIT_DEATH_CLOCK_MINUTES / 60:g}"
    return (f"{_stood(age)}, past the {hours}-hour clock its own paragraph "
            f"named, and {why}. A person must act. Once the account can run "
            f"again, {_way_back(card, stage)}")


def handoff_reason(card: dict, marker: dict, *, assumed_deaths: int = 0) -> str | None:
    """Why nothing here can ever bring this card back — the ONE sentence a
    person is told — or None when a trigger and a re-entry both exist.

    `assumed_deaths` is `count_assumed_deaths(card, now)`, read by `recover()`; the
    bound only applies when the marker itself is an assumed Claude one."""
    stage = marker.get("stage")
    if stage not in PLANNING_STAGES and stage != "build" and stage not in RERUN_STAGES:
        return f"the marker names a stage this sweep does not know ({stage!r})"
    if (marker.get("kind") == "claude" and marker.get("assumed")
            and assumed_deaths >= CLAUDE_ASSUMED_DEATHS_MAX):
        times = (_COUNT_WORDS[assumed_deaths] if assumed_deaths < len(_COUNT_WORDS)
                 else str(assumed_deaths))
        return (f"the run has died {times} times in a day on a Claude limit that "
                f"named no reset time, each time brought back on an assumed "
                f"five-hour clock, and a wall still standing after that is not the "
                f"five-hour usage window. Once the account can run again, "
                f"{_way_back(card, stage)}")
    if _needs_rerun(card, marker) and not (marker.get("run") or "").isdigit():
        return (f"the marker names no GitHub run to re-run, so the failed {stage} "
                f"run has to be re-run by hand (Actions → Re-run failed jobs), or "
                f"the branch pushed to start it fresh")
    if (marker.get("reset") is None and marker.get("kind") != "linear"
            and not marker.get("account")):
        return ("the marker names no reset time and no account, so nothing here "
                "can tell when the wall comes down. The card is back on the "
                "sweep's ordinary clock; if the account is still limited, park it "
                f"in {QUEUE_LANE} until the account is released, then return it to "
                f"{BUILD_LANE}")
    return None


def handoff_receipt(marker: dict, reason: str) -> str:
    return (
        f"{HANDOFF_MARK} cannot bring this card back on its own — {reason}. "
        f"(Limit death: {marker.get('kind')} limit in the {marker.get('stage')} "
        f"stage, run {marker.get('run') or 'unknown'}.)"
    )


def _hand_off(lops, ident: str, marker: dict, reason: str) -> None:
    """Post the hand-off receipt — the one site for every reason, the clock's,
    the no-trigger kind and a `no-code` card's (DRE-9154)."""
    lops.cmd_comment(ident, handoff_receipt(marker, reason))


def _reenter(card: dict, marker: dict, *, rerun, move, dispatch, review_waits=None) -> str:
    """Re-enter the stage the marker names; return what was done, for the
    receipt. Raises RecoveryFailed when the write did not go through, and
    ReviewWaits when a review is in the way of restarting one."""
    ident = card["identifier"]
    stage = marker["stage"]
    lane = _lane(card)
    if _needs_rerun(card, marker):
        run_id = marker.get("run") or ""
        if not run_id.isdigit():  # handoff_reason() answers this first; belt and braces
            raise RecoveryFailed("the marker names no GitHub run id to re-run")
        waits = review_waits(card) if stage == "review" and review_waits else ""
        if waits:
            raise ReviewWaits(waits)
        if not rerun(run_id):
            raise RecoveryFailed(f"gh run rerun {run_id} --failed did not go through")
        kept = (" in place, because a card past Planning exit is never re-planned"
                if stage in PLANNING_STAGES else "")
        return f"Re-ran the original run {run_id}, failed jobs only{kept}"
    if stage in PLANNING_STAGES:
        if lane == PLANNING_LANE:
            move(ident, BOUNCE_LANE)
            move(ident, PLANNING_LANE)
            return (f"Bounced {PLANNING_LANE} → {BOUNCE_LANE} → {PLANNING_LANE}, "
                    f"because entering {PLANNING_LANE} is what starts the planner")
        move(ident, PLANNING_LANE)
        return f"Moved {lane} → {PLANNING_LANE}, which starts the planner"
    if stage == "build":
        if lane == BUILD_LANE:
            if not dispatch(card):
                raise RecoveryFailed("the re-dispatch did not go through")
            return f"Re-dispatched from {BUILD_LANE} (a same-lane write fires no webhook)"
        move(ident, BUILD_LANE)
        return f"Moved {lane} → {BUILD_LANE}, which dispatches a fresh run"
    raise RecoveryFailed(f"unknown stage {stage!r} in the marker")


def recovery_receipt(marker: dict, why: str, what: str) -> str:
    """The recovery's own receipt: a pipeline glyph first (it must close the
    marker), the trigger, what was done, and the run it came back from.

    Not composed through pipeline_act.receipt() YET: a registry row is a
    console-first change (DRE-3091), so this and the hand-off below are
    declared in config/pipeline-acts.json's `unconverted` block until the
    console knows the act — never named `receipt`, so the receipt guard
    cannot mistake it for the one writer."""
    return (
        f"{RECOVERY_MARK} re-entered {marker['stage']} — {why}. {what}. The "
        f"limit that stopped run {marker.get('run') or 'unknown'} is no longer "
        f"in the way, so this is the same work carrying on, not a new attempt."
    )


def recover(lops, now: datetime, active_account: str | None, wip_room: int, *,
            rerun, move, dispatch, cards,
            wall_down_at: datetime | None = None, review_waits=None) -> list[str]:
    """One pass. Returns the lines the sweep prints; `ERROR:` lines are the
    writes that did not land, which the sweep adds to its ledger.

    `lops` posts the receipt (`cmd_comment`). `rerun(run_id) -> bool`,
    `move(identifier, lane)` and `dispatch(card) -> bool` are the sweep's own
    writes, injected — see the module docstring for why. `wall_down_at` is
    when the newest critic verdict in this repository landed, or None
    (DRE-8690). `review_waits(card) -> str` says what is in the way of
    restarting the card's review, or "" (DRE-14286).
    """
    lines: list[str] = []
    room = wip_room
    for card in cards or []:
        ident = card["identifier"]
        if _lane(card) in TERMINAL_LANES:
            continue
        marker = waiting(_bodies(card))
        if marker is None:
            continue
        if marker.get("stage") == "build" and no_code(card):
            # DRE-9154: a person builds a `no-code` card, so its build is
            # never re-entered — no write, no WIP room. Told once, before any
            # trigger or clock: the hand-off closes the marker, so it never
            # stands to the six-hour clock. The card keeps its lane.
            _hand_off(lops, ident, marker, (
                f"the card carries `{linear_ops.NO_CODE_LABEL}`, so no agent "
                f"builds it and a person builds it. Moving it to "
                f"{HAND_WORK_LANE} is a person's act"))
            lines.append(no_code_line(ident, _lane(card), RECOVERY_TAG))
            continue
        # DRE-4208: the clock, read off the marker's own comment node. An
        # unknown age is never stale.
        age = marker_age_minutes(marker_node(card), now)
        # Stage 2 fix #23: a hold stops agent work, not bookkeeping. Asked
        # after the marker is read because the answer depends on its stage.
        # A held card is exempt from being re-entered, never from being
        # noticed: past the clock it is handed to a person below.
        held = _held(card) and hold_blocks_stage(marker.get("stage") or "")
        watchers = marker.get("stage") == "review" and _lane(card) == PLANNING_LANE
        # The watcher asks for the review only once the reset has passed, so
        # its clock runs from the later of the marker and the reset: a reset
        # that has only just arrived has not yet given it its turn. A held
        # card keeps the marker's own age — nothing re-enters it.
        clock = age
        if watchers and not held and age is not None and marker.get("reset") is not None:
            clock = min(age, (now - marker["reset"]).total_seconds() / 60)
        stood = clock is not None and clock >= LIMIT_DEATH_CLOCK_MINUTES
        if held and not stood:
            continue
        reason = handoff_reason(card, marker, assumed_deaths=count_assumed_deaths(card, now))
        # A stated reset still to come is a real wait however long the marker
        # has stood: this sweep (or the watcher) answers it when it arrives,
        # and a hand-off now would close the marker before it does. Only a
        # held card, which nothing here re-enters, is handed off before it.
        ahead = marker.get("reset") is not None and now < marker["reset"]
        why = (trigger(marker, now, active_account)
               or wall_down(card, marker, wall_down_at))
        alarm = None
        if (reason is None and stood
                and (held or (not ahead and (watchers or why is None)))):
            # Past the clock with no re-entry this pass can make: the hand-off
            # is the clock's, and the run goes red on a standing defect.
            reason = stood_reason(card, marker, age, held=held)
            alarm = (f"ERROR: {RECOVERY_TAG} {ident}: {_stood(age)} "
                     f"({marker['kind']} limit, {marker['stage']} stage) — handed "
                     f"to a person")
        if reason is not None:
            # Told once, and the receipt closes the marker — no WIP spent, and
            # the card is the sweep's again next pass.
            _hand_off(lops, ident, marker, reason)
            lines.append(f"{RECOVERY_TAG}: {ident} handed to a human — {reason.split('. ')[0].rstrip('.')}")
            if alarm:
                lines.append(alarm)
            continue
        # DRE-5640: the second critic's review is re-entered by the re-review
        # watcher as a fresh run, never re-run here (see the module docstring).
        if watchers:
            lines.append(f"{RECOVERY_TAG}: {ident} review death ({marker['kind']} limit) "
                         f"is the re-review watcher's — it waits out the marker's reset, "
                         f"then asks for the review again")
            continue
        if why is None:
            lines.append(f"{RECOVERY_TAG}: {ident} is waiting {_until(marker)} "
                         f"({marker['kind']} limit, {marker['stage']} stage)")
            continue
        # DRE-8690: a review re-entry re-runs an existing review run and
        # starts no build, so it neither waits on the WIP room nor spends it.
        review = marker.get("stage") == "review"
        if room <= 0 and not review:
            lines.append(f"{RECOVERY_TAG}: {ident} is ready ({why}) but the WIP room "
                         f"is spent this pass — next sweep")
            if stood:
                # No hand-off: it would close the marker and stop the recovery.
                lines.append(f"ERROR: {RECOVERY_TAG} {ident}: {_stood(age)} "
                             f"({marker['kind']} limit, {marker['stage']} stage) — "
                             f"ready, waiting on WIP room")
            continue
        try:
            what = _reenter(card, marker, rerun=rerun, move=move, dispatch=dispatch,
                            review_waits=review_waits)
        except ReviewWaits as waits:
            lines.append(f"{RECOVERY_TAG}: {ident} is ready ({why}) but {waits} — next sweep")
            continue
        except Exception as exc:  # noqa: BLE001 — one card's failure never costs the next its turn
            lines.append(f"ERROR: {RECOVERY_TAG} {ident}: {marker['stage']} re-entry "
                         f"did not land: {exc}")
            continue
        if not review:
            room -= 1
        lops.cmd_comment(ident, recovery_receipt(marker, why, what))
        lines.append(f"{RECOVERY_TAG}: {ident} {marker['stage']} re-entered — {why}")
    return lines
