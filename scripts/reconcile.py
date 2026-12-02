#!/usr/bin/env python3
"""Reconcile sweep: Linear card states vs pipeline reality (stdlib + gh CLI).

For every atlas card in an active state, verify reality matches and nudge the
pipeline when it doesn't. Self-limiting: every nudge comments on the card,
which bumps updatedAt past the staleness threshold for the next sweep.

Checks (card must carry **Repo:** atlas, any owner-prefix form):
  In Progress not started past its start window -> re-fire dispatch
              (DRE-7108); stale >1h: PR open -> advance to the review lane +
              trigger qa-review; no PR -> requeued (the next promotion
              re-dispatches it)
  In Review   stale >2h: PR merged -> Done; verdict bound to the current
              head (DRE-1990) -> merge-gate; verdict missing OR stale/
              unbound -> re-trigger qa-review; no PR -> requeued,
              capped by the shared dead-run cap (DRE-2034)

The old start lane retires (DRE-7129): `drain_retiring_lanes` moves every
card still in it to In Progress, except an epic, which
`carry_epics_out_of_todo` carries by its own rule.

The review lane is ONE lane since DRE-2726 — the two that preceded it both
meant "a pull request is open and being checked", and the split made the
sweep's job depend on which of them a card happened to sit in rather than on
the evidence. It keeps the longer of the two stall windows.

No-checks watchdog (DRE-2261): every open, non-draft agent/* PR whose head
commit has ZERO check runs after NO_CHECKS_MINUTES gets ONE plain-English
comment on its linked card — regardless of the card's park state, because a
human-parked card suppresses every repair without raising a hand (DRE-2180
sat invisible five hours; portico PR #21 thirteen days). Alert-only: never
dispatches, so the DRE-2024 fix-loop cannot come back.

Unlanded-work watchdog (DRE-2682): every gate here keys off a PULL REQUEST, so
a pushed branch that never became one is outside the system entirely — DRE-2655
sat that way nineteen hours with the work finished, found by eye. Any
`agent/DRE-*` branch carrying commits with no PR ever opened (open, closed or
merged) is reported on its card after UNLANDED_MINUTES, naming the route out;
and a hand-built card in a working lane with no branch and no PR is reported
after HAND_IDLE_MINUTES, which is the alarm that replaces what `hand-built`
suppresses (DRE-2524). Alert-only, and nothing here reads git authorship — it
misleads in both directions. Each notice names what its re-test found, and a
later pass answers it once under `unlanded-cleared` when the work it asked for
appears (DRE-9273). The full census of ways work escapes the one path is
docs/escape-census.md.

Crashed-review recovery (DRE-2282): an open agent PR whose review CRASHED
(FAILURE review check, no verdict at the head — the critic fails its job on
purpose and the medic correctly skips it, DRE-1921) gets ONE re-dispatch of
the review stub per head sha, receipted like the dependabot retries
(DRE-2071); a head that caps out, or one whose only verdict binds an older
sha with nothing running, is reported once on its card in plain English.
Never merges, never starts a build agent.

Answered-blocker restart (DRE-2409): a held agent PR whose latest fix-loop 🛑
blocker now carries a human operator decision after it gets ONE re-dispatch of
the fix agent, receipted on the PR, and its card released from the human queue
— the escalate-by-exception exit door used to need a hand `workflow_dispatch`
on top of the answer. A human comment that mentions an operator decision but
does not parse as one is reported on the PR instead of held in silence.

Stranded-card watchdog (DRE-1993): every card/epic in a start lane / Hand-work whose
repo has no route in the routing snapshot, or (this repo's cards) with no run
receipt, gets — after 30 minutes either way — ONE plain-English comment naming
the reason plus the needs-human label, so the board never says work is
happening while nothing runs. Planning has its OWN rule (DRE-2736): a card
there owes a classification, not a repo label or a run receipt, and is flagged
only after PLANNING_MINUTES with nothing happening to it (DRE-1978 sat in
Planning 7 days unseen).

Also runs the dependency gate: Queued children whose parent epic is ACTIVATED
(= plan approved) are auto-promoted to In Progress once every blocker is Done — blockers
read from Linear's native "blocks" relations AND from "Blocked by: DRE-N" /
"serialize after DRE-N" lines in the description. A WIP cap (MAX_WIP, default
DEFAULT_MAX_WIP active cards) throttles promotion so the pipeline never floods.
The calling workflow passes the repo's own cap through its `max_wip` input;
every promotion path in the pipeline uses that one value (DRE-2529). When the
input is empty — a plan.yml stub that passes nothing — the
cap is read from the caller's own reconcile.yml stub, so a repo held at "0"
builds nothing on any path (DRE-3994), and when the stub names no cap either,
from the caller's BUREAU_MAX_WIP Actions variable (DRE-6631; see
`cap_and_source`).

Mid-epic discovery (DRE-2739): a Queued child created AFTER its epic's most
recent green light is a card the approved plan never described, and promoting it
dispatches an agent within fifteen minutes whether or not anyone has read it. So
it promotes only once it carries a verdict — the `mid-epic-verdict` the
mid-epic route records for it, or the `🧭 routing-verdict` Planning's exit
stamps (DRE-5900) — the green light is waived, Layer 1 is not. A card carrying
neither is told so once and sent to Planning for a routing verdict, never
refused on every pass. The green light is the epic's newest `In Progress`
entry, read off its newest history. An epic whose green light Linear cannot
report abstains rather than refusing. Every
full sweep also refreshes each active epic's growth record on the epic itself:
green-lit at N cards, running M, plus any card that joined without the plan
moving with it (scripts/mid_epic.py owns the whole mechanism).

An epic counts as ACTIVATED in In Progress and nowhere else (DRE-5347). The
CEO's approval is the move of an epic to **In Progress**, and only that — what
standards/card-quality.md and the planner brief tell them, and what the plan
comment asks for (DRE-2727). DRE-1893 once let the old start lane activate an
epic too; that convention is retired. An epic found in that lane
(`epic_todo_gate.TODO`) is carried out of it on every full
sweep (`carry_epics_out_of_todo`) — back to In Progress when it was approved, to
Planning when it was not — and while it sits there it activates nothing: an
approved epic's children wait at most one sweep, and an unapproved epic's
children are never released. MAX_WIP and the blocker checks are unchanged.

EPIC-LEVEL dependencies (DRE-1772): the gate also honours dependencies between
EPICS. Before promoting an epic's children, it checks that EPIC's own
"blocked-by" relations (read the same way as a card's); if any blocker epic is
neither Done nor BUILT OUT, none of that epic's children promote this sweep —
regardless of the epic's own state. BUILT OUT (DRE-6407) is a blocker whose
relation and own read both say In Progress, with at least one child, its
children read to the end, no child `epic_cap.buildable()` and no open child
epic — a proof card or a hand-built card left open does not hold.
`_not_built_out` says which of those held it. The code dependencies ride
card-level relations, which the card gate honors as before — with the same
rule for a card whose blocker is an approved epic (DRE-7774): an In Progress
epic blocker that is built out is `released at build-done`, its proof still
open, and one with work left holds as `not built out`
(`card_relation_blockers`, read by the gate and by its live re-check alike).
A blocker that is not an epic, or an epic in any other state, holds as before.

The auto-advance is not held by a proof either (DRE-7831): when a blocker
epic reaches Done, every epic blocked-by it that no blocker still holds — each
one closed, or a built-out In Progress epic, or a PROOF card of a Done or
built-out epic — is auto-advanced out of Queued to Planning (which dispatches
the planner, who can still read the blocker's proof record). Never to In
Progress, so the Green Light human-approval gate is preserved. Both the
promotion hold and the advance fail SAFE on unreadable relation data (don't
promote / don't advance on uncertainty).

Env: LINEAR_API_KEY, GH_TOKEN, REPO (owner/name).
"""

from __future__ import annotations

import contextlib
import functools
import json
import math
import os
import re
import subprocess  # nosec B404 — fixed-arg calls to the gh CLI only
import sys
import tempfile
import time
import urllib.parse
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import NamedTuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import blocker_class  # noqa: E402 — DRE-6448: ONE reader of an open blocker and its class
import blocker_resolve  # noqa: E402 — DRE-6448: the class's action, behind one call
import break_glass  # noqa: E402 — ONE source for the sanctioned gate bypass (DRE-2737)
import bureau_read  # noqa: E402 — the read door: the board from our database (Stage 2 #5/#6a)
import canceled_check  # noqa: E402 — DRE-3072: a canceled check is re-run once, never sent a fix agent
import card_pr  # noqa: E402 — ONE source for "does this card have a PR?" (DRE-2316)
import console_receipt  # noqa: E402 — an unchecked receipt is not a refused one (DRE-4153)
# DRE-2687: ONE source for the critic's own alert tag — the aged-Intake
# escalation carries the reason the critic already stated, and must read the
# marker from the module that writes it.
import critic_score  # noqa: E402
import dead_run  # noqa: E402 — ONE source for the dead-run tags and cap
import dedupe_dispatch  # noqa: E402 — ONE parse of the `bureau-card:` job name (DRE-4830)
import dependabot_card  # noqa: E402 — ONE join between a dependabot PR and its card (DRE-3665)
import dependency_cycle  # noqa: E402 — DRE-3539: the loop across the epic and card gates
import door_reads  # noqa: E402 — DRE-9308: the read door's Linear copies, the sweep's fallback
# DRE-3262: ONE grammar for "the rescue could not push and the work is in an
# artifact" — written by the failing run's last step, read back here.
import deliver_rescue  # noqa: E402
import dispatch_pool  # noqa: E402 — DRE-9214: the one case-insensitive header reader
import epic_growth  # noqa: E402 — DRE-6414: the question an epic grown past its green light asks
import epic_todo_gate  # noqa: E402 — ONE rule for an epic in Todo (DRE-5316, DRE-5347)
import failure_tally  # noqa: E402 — DRE-8635: a failure already on a card adds a count to it
import fix_budget  # noqa: E402 — ONE reading of what a fix run may still do
import fix_concurrency  # noqa: E402 — ONE source for the fix loop's grouping (DRE-2810)
import fix_context  # noqa: E402 — ONE parser for what an operator decision is
import fix_convergence  # noqa: E402 — ONE spelling of a fix run's no-commit line (DRE-6583)
import fix_dead_run  # noqa: E402
import fix_exit  # noqa: E402 — DRE-8785: the one reader of a quiet line's outcome
import gh_read_retry  # noqa: E402 — ONE read-retry seam, shared with agent-fix.yml (DRE-4157)
import groom_lookups  # noqa: E402 — DRE-9214: the one reader of `gh api -i`'s status, headers and body
# DRE-4150: the Urgent fast path reads the CEO's per-card exclusions off the
# groomer's standing card with the groomer's OWN reader (`decision_records`,
# `standing_decisions`) — a second reading of his markers would be a second
# answer to "did he exclude this card", waiting to disagree with the first.
import groom_schedule_gate  # noqa: E402 — the standing card's variable name
import groomer  # noqa: E402
import head_desync  # noqa: E402 — DRE-6217: a pull request GitHub left behind its branch
import hold  # noqa: E402 — DRE-6173: ONE writer of the hold's label and its stamp; DRE-6182: its one reader
import hold_deadline  # noqa: E402 — DRE-7965: the due dates, and the one writer of the late-hold alert
# DRE-2726: ONE source for the lanes, their order and their stall windows —
# config/lane-contract.json, the file the harness asserts the live board against
# and docs/lane-contract.md is rendered from.
import lane_contract  # noqa: E402
from lane_contract import QUEUE_LANE, QUEUE_LANES  # noqa: E402,F401 — re-exported (DRE-6743)
import limit_death_record  # noqa: E402 — DRE-5837: a limit death Linear would not let the medic mark
import limit_recovery  # noqa: E402 — DRE-3171: re-enter the stage a limit death left
import linear_ops  # noqa: E402
# DRE-2340: ONE implementation of the verdict binding — the sweep must read
# a verdict exactly the way the gate does (DRE-1998 had to fix an
# independent copy once already).
import merge_gate  # noqa: E402
# DRE-3236: ONE reading of "what did this merge touch" — the merged card's
# dependents and its parent, off the query the merge-sweep gate already makes.
# The event-driven passes are scoped to exactly that, never re-derived here.
import merge_sweep_gate  # noqa: E402
# DRE-2739: ONE source for the mid-epic discovery route — what counts as a card
# added after the green light, and the verdict it must carry before it promotes.
import mid_epic  # noqa: E402
# DRE-3059: ONE source for the second critic's round markers and for what they
# say about releasing an epic's children. The sweep reads them; it never
# re-derives the grammar.
import plan_critic  # noqa: E402
import plan_footprint  # noqa: E402 — ONE parse of a card's `**Files:**` line (DRE-6186)
# ONE source for the planner's dispatch payload and the dispatch itself
# (`redispatch` below, and `review_rerun.py dispatch`). The wave's turns no
# longer ask through it — the relay dispatches on the lane entry (DRE-3659,
# DRE-3664).
import plan_run  # noqa: E402
import plan_restart  # noqa: E402 — DRE-9486: the one receipt for a restarted plan run
# DRE-2825/2826: ONE writer for an act's receipt. Every notice this sweep posts
# for one of the ten acts declared in config/pipeline-acts.json goes through
# receipt(), which returns the body BYTE-IDENTICALLY and appends the trailer.
# The tags below stay exactly where they are — they are live idempotency keys
# and per-sha budget counters, not prose.
import pipeline_act  # noqa: E402
# DRE-7455: the notice door's ONE client (DRE-7451). The fleet reviewer outage
# is a console alert raised and resolved through it, not a card; when the door
# cannot take a raise it files the card it filed before. (The groom stall was
# the other, until DRE-8619 removed the groom queue it watched.)
import pipeline_notice  # noqa: E402
from pipeline_notice import Fallback as NoticeFallback  # noqa: E402
import planning_escalation  # noqa: E402 — the plain-English check for CEO-facing text
# DRE-8616: ONE reading of a planner held by the planners' Linear allowance —
# the quiet notices stay quiet while it holds, and only then.
import planner_allowance  # noqa: E402
# DRE-5152: the repo that starts waiting epics, named once there; its two
# phases read the epic line and the count of epics in motion through it.
import epic_cap  # noqa: E402
# DRE-5152: the lane the activate route is asked for in, when the sweep
# re-dispatches a start the relay never activated.
import review_rerun  # noqa: E402
# DRE-6181: the question a spent review budget asks, built from the evidence
# the sweep holds and never from a model call (DRE-6189).
import review_cap_question  # noqa: E402
# DRE-2676: ONE source for "what is a dependency" — the formal `blocks`
# relations are the gate, the description's declaring lines are evidence, and a
# claim the board does not corroborate is a defect in the card.
import prose_blockers  # noqa: E402
# DRE-8646: ONE source for why a Queued card whose blockers are all finished
# waits — the hold line's predicate, and the comment said once per reason.
import promotion_wait  # noqa: E402
# DRE-6225: ONE reader of the `PROOF:` title — a proof card receives no person
# marker, so `hand_built` reads it as a person's card by its title.
import proof_and_demo  # noqa: E402
# DRE-2291: ONE source for the head-bound review check's name — the sweep
# must read the same record qa-review.yml writes.
from publish_review_check import CHECK_NAME as HEAD_REVIEW_CHECK_NAME  # noqa: E402
# DRE-4411: ONE source for "what does a Red-Main Repair card look like, and
# when is its repair over by other means?" — the title anchor the loop files
# its cards under, how the workflow and the failing commit read back off one,
# and the whole four-way decision. This file is the wrapper: it supplies the
# board snapshot and the `gh` reads and makes the two writes.
import repair_card  # noqa: E402
import runner_service  # noqa: E402 — DRE-8817: never re-run back onto the service a job failed on
# DRE-4492: ONE reading of "the second critic promised a re-review and nothing
# ran it" — the grace window, the credential it reads a round under and every
# line it says live there, pure. This file is the wrapper: it supplies the
# epics, the lanes and the thread reader, and makes the one write. DRE-5278
# widened it to Planning and gave it `under_review`, the one answer to "is
# this epic with the critics", which the Planning stall exit reads (DRE-5286).
import rereview_watch  # noqa: E402
# DRE-2724: ONE source for the routing vocabulary — where a verdict sends a
# card, who picks it up there, and which of the five may be dispatched at all.
import routing_verdict  # noqa: E402
# DRE-5901: ONE rule for a default-branch CI run GitHub never gave a machine —
# re-run once, report a second loss once. This file reads and re-runs.
import runner_lost  # noqa: E402
# DRE-3433: ONE reading of "is the reviewer down across the FLEET, and what
# should the ONE card say?" — the threshold, the two witness shapes, the
# file/append/close decision and every line the card carries live there, pure.
# This file is the wrapper (DRE-3435): it reads the payloads, and since
# DRE-7455 raises the console alert with the title and body it composes.
import reviewer_down  # noqa: E402
# DRE-3428: ONE reading of "the runner cannot run Claude" — the four
# signatures, the medic's evidence note and how to read a cause back off it,
# the hold receipt and its one writer, and the operator act that releases a
# hold. This file is the wrapper (DRE-3431): it reads the cause off the card
# the sweep already reads, decides whether the head is held, and posts through
# that module's writer. It composes no hold body and spells none of its
# strings.
import reviewer_environment  # noqa: E402
import spoken_thread  # noqa: E402 — DRE-6414: whose voice answered the growth question
import standing_defect_alert  # noqa: E402 — DRE-8632: a standing card defect is a console alert
import crashed_review_alert  # noqa: E402 — DRE-8690: a review stuck at its cap is a console alert
import held_verdict  # noqa: E402 — DRE-9230: a verdict the evidence gate held is not a crashed review
import review_too_large  # noqa: E402 — DRE-9328: a review refused for size is not a crashed review
import read_fallback_alert  # noqa: E402 — DRE-8798/DRE-9251: whether this pass may settle that alert
# DRE-3138/3144: ONE reading of "is this pull request red only on a fault
# `main` has since fixed?" — the geometry, the three check-run comparisons,
# the marker and the receipt body all live there. This file is the wrapper:
# it reads the payloads, makes the write and posts what the module composed.
import stale_merge_ref  # noqa: E402
# DRE-4486: ONE source for "a fix ended up only on a merged branch" — the
# merge gate's condition F, the fix loop's pre-push guard and this sweep all
# read the same detector and compose the same card.
import stranded_fix  # noqa: E402
# DRE-2682: ONE source for "this card is finished" — the terminal states the
# structural sweep already names, read here rather than spelled a fifth time.
import structural_repair  # noqa: E402
import unfixable_checks  # noqa: E402 — DRE-6532: ONE reader of a check-runs payload, every page
import validate_card  # noqa: E402 — VALID_SLUGS, the canonical routing snapshot
import verdict_content  # noqa: E402 — the content-binding algorithm

REPO = os.environ["REPO"]
REPO_SLUG = os.environ.get("REPO_SLUG", "atlas")

#: What a caller MUST put in the environment before running this sweep — this
#: module's argument list, in the only form a workflow step can pass one.
#:
#: Declared because absence is not uniformly loud: `REPO` raises at import,
#: while `REPO_SLUG` **defaults**, and a wrong default is silent. linear-sync's
#: conflict sweep never set it, so on bureau-pipeline `fix_workflow()` computed
#: `agent-fix.yml` — a `workflow_call` reusable with no dispatch trigger — the
#: dispatch exited non-zero and the step died having dispatched nothing. PR #244
#: then sat DIRTY with no critic and no fix loop, because a conflicted pull
#: request emits no workflow events for anything else to notice (DRE-3042).
#:
#: A missing variable on a call site is a missing argument, so every workflow
#: step that runs this file is checked against this tuple in CI
#: (`scripts/check_reconcile_env.py`) rather than at 19:19 on a Thursday.
REQUIRED_ENV = ("REPO", "REPO_SLUG", "LINEAR_API_KEY")

# The stall windows come from the lane contract (DRE-2726), not from a second
# copy here: a lane's stall budget is part of what the lane IS, and the file the
# harness asserts the board against is where it belongs. In Progress dropped
# 180→60 because silent agent deaths now requeue instantly from the run itself;
# this timer is only the backstop for lost run outcomes. The review lane keeps
# 120 — the longer of the two windows the fold merged.
STALE_MINUTES = lane_contract.stale_minutes()

# The ONE review lane (DRE-2726). Read THROUGH the contract rather than written
# down here: lane_contract.lane() raises UnknownLane if the board ever stops
# carrying it, so a rename fails at import instead of leaving a dead literal
# that writes into a state Linear no longer has.
REVIEW_LANE = lane_contract.lane("In Review")["name"]
# DRE-7750: the WIP cap reading — the ONE fallback (DRE-2529), the caller's
# reconcile stub and `cap_and_source` (DRE-3994, DRE-6631) — lives in
# sweep_holds, which imports without REPO or LINEAR_API_KEY so planning can
# ask the same question. These names are its objects, not copies.
from sweep_holds import (  # noqa: E402,F401 — re-exported, the moved names
    DEFAULT_MAX_WIP,
    _RECONCILE_STUB_USES,
    _STUB_MAX_WIP,
    _stub_cap,
    _whole_number,
    cap_and_source,
)
import sweep_holds  # noqa: E402 — DRE-7755: the hold record the held repo's pass quotes
# DRE-7754: an approved epic in a repo held at max_wip 0 is told once, and its
# Queued children are held until the cap is restored. The two passes live
# there; the full sweep calls them right after its idle check (DRE-7755).
import repo_held_epics  # noqa: E402
# DRE-8849: a card the medic held in Triage because its pull request was red
# only on checks `main` was red on too goes back to In Review once `main` is
# green on them (`return_inherited_red_main_holds`, a full-sweep backstop).
import inherited_red_main  # noqa: E402
# DRE-9283: a medic stop the card has already moved on from is closed with one
# receipt whose trailer discharges the diagnosis (`discharge_medic_stops`).
import medic_discharge  # noqa: E402


def resolve_max_wip(raw):
    """The cap from the environment, falling back to the one default.

    Empty is NOT zero. `MAX_WIP` now comes from a workflow_call input, and on
    any event where the `inputs` context is empty the interpolation yields the
    empty string — `int("")` would crash the promotion step outright, turning
    a cap question into a red run. Unset, empty, and anything that is not a
    whole number of 0 or more all mean "the one default" (DRE-6631).
    """
    cap = _whole_number(raw)
    return DEFAULT_MAX_WIP if cap is None else cap


# The `promotion: ignored …` lines cap_and_source wrote, printed just before
# the cap line so the run log says what it skipped (DRE-6631).
MAX_WIP_IGNORED: list[str] = []
MAX_WIP, MAX_WIP_SOURCE = cap_and_source(
    os.environ.get("MAX_WIP"),
    os.environ.get("GITHUB_WORKSPACE"),
    os.environ.get("BUREAU_MAX_WIP"),
    ignored=MAX_WIP_IGNORED,
)

# Parent-epic states that count as ACTIVATED for the dependency gate (DRE-1893,
# narrowed by DRE-5347). The CEO approves an epic by moving it to **In Progress**
# (DRE-2727 — the verb the standard, the planner brief and the plan comment all
# name), and that move is the only approval. An epic in Todo is carried out of
# it every full sweep (`carry_epics_out_of_todo`) and activates nothing: one
# dragged there from Green Light is unapproved, and counting Todo here would
# release its verdict-carrying children in the window before the carry.
# Anything else (Backlog, Planning, Green Light, Todo, Done, …) is not active
# and its children stay parked — save one: a Done epic's follow-on child
# (`epic_parent_admits`, DRE-7948).
EPIC_ACTIVE_STATES = ("In Progress",)

#: The one closed lane whose children still move: an epic closes once its
#: builds are Done, and its proof and person-marked cards carry on under it.
EPIC_DONE_STATE = "Done"


def epic_parent_admits(card: dict, epic_state: str | None) -> bool:
    """Whether `card`'s epic, in `epic_state`, lets the sweep promote it.

    An active epic admits every child (DRE-1893). A Done epic admits only its
    follow-on work — `epic_cap.follow_on`: a proof, or a card marked for a
    person (DRE-7948). The epic closes on the pass after its last build card
    is Done, and refusing those here would strand them under it. A buildable
    child of a Done epic is still refused, and every gate after this one reads
    the card exactly as before."""
    if epic_state in EPIC_ACTIVE_STATES:
        return True
    return epic_state == EPIC_DONE_STATE and epic_cap.follow_on(card)

# Human-hold (DRE-1403). A card whose agent keeps dying with no PR — whether it
# crashes (counted by agent-task) or HANGS/times out (seen only here) — is
# requeued at most REQUEUE_CAP times. After that it goes to Planning once per
# budget (DRE-6186, `hand_dead_run_to_planner`), and the next time it is parked
# in Backlog with HOLD_LABEL so neither the relay nor this sweep re-dispatch it
# into the same wall. Both paths count the shared DEAD_TAG so the cap is unified. A human
# splits/fixes the card and releases it with `linear_ops.py unpark <CARD>`,
# which posts RESET_TAG — every death count below is taken SINCE that marker, so
# a released card gets a genuinely fresh budget instead of re-holding on its
# first death (DRE-2308/2309/2310, held by a fleet-wide model misconfiguration).
# Aliases, not copies: the strings live once, in dead_run.
HOLD_LABEL = dead_run.HOLD_LABEL
DEAD_TAG = dead_run.DEAD_TAG
RESET_TAG = dead_run.RESET_TAG
REQUEUE_CAP = int(os.environ.get("DEAD_RUN_CAP", "2"))

# Review-lane nudges, per head sha (DRE-5231). The nudge loop's open-PR branch
# re-triggers the merge gate (a critic verdict is bound) or the review (none
# is), and before this nothing counted: the receipt touched the card, the
# STALE_MINUTES["In Review"] window ran out again, and an APPROVE sitting on a
# Verifier FAIL was nudged every two hours forever. Three on purpose: one fix
# round (a fix run of up to 120 minutes plus a review of up to 65) fits inside
# two windows, so three windows with the same head unmoved is a stall, not a
# slow round. Counted off the card's own receipts carrying the tag AND the
# head, so a new commit re-arms the budget — the CRASHED_REVIEW_RETRY_CAP
# shape. At the cap nothing is dispatched: HOLD_LABEL goes on and a person is
# told once per head. `0` dispatches nothing and hands off on the first stale
# sweep. The words are `_KEY`, not `_TAG`: pipeline_act reads every `*_TAG`
# literal as a declared act, and these three ship as `unconverted` sites in
# config/pipeline-acts.json until the console gives them a row.
REVIEW_NUDGE_CAP = int(os.environ.get("REVIEW_NUDGE_CAP", "3"))
GATE_NUDGE_KEY = "gate-nudge"
REVIEW_NUDGE_KEY = "review-nudge"
REVIEW_NUDGE_CAP_KEY = "review-nudge-cap"
# A draft is nudged by neither budget (DRE-6423): the critic skips drafts by
# design (DRE-5801) and the merge gate never merges one, so a re-trigger there
# is spent on nothing. The sweep says so once per head under this key, and
# review_nudges_spent counts only the receipts after it, so marking the pull
# request ready restarts the budget at the same head. Spelled with no `(`
# after the head, so `_review_nudge_key` never reads it as a spend.
REVIEW_NUDGE_DRAFT_KEY = "review-nudge-draft"
# At the gate's cap, a head whose only non-green checks were stopped rather
# than failed — a canceled job, a summary job red only because of one, a
# Verify run that finished with no verdict — is re-run once instead of asked
# about (DRE-9191). Its own count, once per head, off the card's notes: the
# approved-but-red sweep's re-run count (`canceled_check.RERUN_TAG`) is never
# read here. Spelled so it matches none of the four keys above.
REVIEW_NUDGE_CAP_RERUN_KEY = "review-nudge-cap-rerun"
#: The Verify stub whose runs the cap reads at the head (DRE-9191).
VERIFY_WORKFLOW = "verify.yml"

# Per-card isolation for the dependency gate (DRE-2035). One bad "Blocked by:"
# reference used to kill the WHOLE sweep: card_state() on a nonexistent id made
# linear_ops raise SystemExit, which sails past every `except Exception`
# (BaseException subclass) — promotion, nudges, and the dead-run machinery all
# died every run until a human found the offending card. linear_ops now raises
# LinearError instead, and the gate SKIPS just the unevaluable card: a loud
# ERROR line, ONE explanatory comment on the card (keyed on this tag, like
# DEAD_TAG), a sweep-level skip count — and the rest of the sweep proceeds.
BAD_REF_TAG = "unresolvable-blocker-reference"
_card_skips: list[str] = []

# Engineer-blocker guard (DRE-1585). When the engineer agent hits a genuine,
# deterministic blocker it posts this exact marker (see agent-task.yml) and
# parks the card back in Backlog ON PURPOSE — re-dispatching would walk the
# next agent straight into the same wall. The dependency gate, however, only
# looks at FORMAL blockers (blocks relations + "Blocked by:" lines); when those
# happen to be Done and the epic is active it re-promoted the card anyway.
# Real incident: DRE-1572 looped Backlog→Todo→In Progress→Backlog FIVE times,
# burning five engineer runs. So before promoting we also check for an
# *unresolved* agent-blocker (latest blocker marker newer than any human reply).
BLOCKER_MARKER = "🛑 Agent blocked"

# Comments the pipeline itself authors all start with one of these emoji
# markers (engineer/QA/reconcile receipts). A blocker is "resolved" only when a
# HUMAN (CEO/operator) weighs in afterward — i.e. a comment that is NOT one of
# our own machine markers. The gate's own "🧹 Auto-promoted" receipt is a
# machine marker, so it can never clear the blocker and re-arm the loop. So is
# 🙋 (DRE-6448): the sweep's own ask and the build run's escalation open with it.
_AGENT_COMMENT_PREFIXES = ("🤖", "🛑", "🧹", "🪦", "🚨", "🏁", "🙋")

# Live-run liveness gate (DRE-2032). agent-task's "Card → In Progress" step
# posts this heartbeat with the run's URL, so the card itself maps to its
# Actions run. ⏳ (phase receipts) and 🧠 (model-attempt) are the only
# PROOF-OF-LIFE prefixes — the sweep's own 🪦/🧹/🚨 receipts must never count,
# or every requeue comment would suppress the next requeue forever.
RUN_MARKER = "🧠 model-attempt:"
_RUN_ID = re.compile(r"/actions/runs/(\d+)\b")
_LIFE_PREFIXES = ("⏳", "🧠")

# Stranded-card watchdog (DRE-1993). A card/epic parked in an ACTIVE lane
# with NO evidence any matching run ever started is invisible to every other
# backstop: the board says work is happening while nothing runs. Live
# incident: DRE-1978 sat in Planning for SEVEN DAYS with zero planner runs
# (its repo label routed nowhere at the time) — the CEO found it by asking.
# Budget blocks, quota exhaustion, relay outages, and any future off-map repo
# all strand cards the same silent way. flag_stranded() below alarms on both
# classes, ONCE per card (the WATCHDOG_TAG comment is the idempotency
# marker), and adds HOLD_LABEL so the sweep stops re-dispatching into the
# same wall.
#
# A LANE'S STRAND RULE MATCHES WHAT THAT LANE'S OCCUPANTS OWE (DRE-2736).
# Planning used to be swept here, and the no-route class fired on the first
# sweep that saw a card — fine while almost nothing sat in Planning, fatal
# under DRE-2719, where every card enters through Planning and a card in
# Planning has NO repo: label yet, because assigning one is what Planning
# does. Every card on the front path would have collected the hold label
# within fifteen minutes, and promote_ready() skips a held card permanently:
# a front door that manufactures unpromotable cards. (With DRE-2725's
# move-to-Triage upgrade it is worse — Triage's exit re-classifies into
# Planning, so the flag becomes a loop.) So the lanes below own the two
# classes a Todo / In Progress card really does owe, and Planning gets its
# own rule in flag_stalled_planning(). The nudge loop / WIP cap still never
# see Planning (it is not in SWEEP_STATES, and there is no defined nudge) — the
# contract's stall window for it feeds flag_stalled_planning() alone.
#
# `Hand-work` (DRE-5322) is where a WORKBENCH or OPERATOR card now waits for
# its person. It is watched for the one alarm a hand-built card owes —
# `_flag_hand_built_idle`, idle with neither branch nor pull request — and read
# by `move_hand_built_to_review`, which carries it to In Review once its pull
# request opens (HAND_BUILT_REVIEW_LANES derives from SWEPT_LANES, which this
# feeds). It carries no stall window in the contract, so it is NOT in
# SWEEP_STATES: the nudge loop never dispatches at it, and `flag_stranded`
# skips a hand-built card outright.
#
# The build's lanes are the contract's start lanes (DRE-7108) — every lane a
# card may sit in once its build was started, Todo among them until the flip —
# laid out in the board's flow order, so deleting Todo's entry drops it here
# with no edit.
WATCHDOG_LANES = tuple(
    lane for lane in lane_contract.flow_lanes()
    if lane in (*lane_contract.START_LANES, "Hand-work")
)
WATCHDOG_MINUTES = int(os.environ.get("WATCHDOG_MINUTES", "30"))
WATCHDOG_TAG = "stranded-watchdog"

# A re-sent build is owed a full start window (DRE-5743). The re-send receipt
# used to stand in for the whole of WATCHDOG_MINUTES the moment it was posted,
# and on 2026-10-02 the sweep re-sent DRE-5595 at 14:47 PT and stamped it
# needs-human at 14:48 — inside a Linear quota outage that was refusing the
# build's own "I have started" write. Three more Todo cards were stamped the
# same half hour, none of them needing a person, and the hold stopped the
# sweep re-sending any of them. The window is the contract's start window
# (`build_start.start_minutes`, DRE-7108) — the one the nudge loop re-sends a
# not-started card on — so the watchdog judges a re-send no sooner than the
# sweep would send the next one.
START_WINDOW_MINUTES = lane_contract.START_MINUTES

# The start lanes ahead of the dispatch lane (DRE-7108): a card in one was
# promoted and is waiting for the run its lane sends — Todo until the flip, and
# none once Todo's entry is gone.
PROMOTED_LANES = tuple(
    lane for lane in lane_contract.START_LANES if lane != lane_contract.DISPATCH_LANE
)

# How far back a failure, or a run GitHub lists, still speaks for the no-run
# reading (DRE-5743): the watchdog's own window, plus the start window of a
# build sent at its beginning. Bounded, so one dead run cannot silence the
# alarm for good.
WATCHDOG_LOOKBACK_MINUTES = WATCHDOG_MINUTES + START_WINDOW_MINUTES

# Planning's own lane and threshold (DRE-2736). Longer than WATCHDOG_MINUTES
# on purpose: what a Planning card owes is a CLASSIFICATION, and producing one
# is a planner run — plan.yml's job alone is capped at 45 minutes (DRE-2721
# widened it for the pre-approval critic's two rounds and the one re-plan
# between them), so sharing the 30-minute threshold would alarm on runs that
# are simply still going.
# Every receipt the planner posts bumps updatedAt, so this clock only runs on
# a card nothing is happening to.
# The default is the contract's own stall window for the lane (DRE-2726), so
# the number a reader finds in docs/lane-contract.md is the number that runs.
PLANNING_LANE = ("Planning",)
PLANNING_MINUTES = int(
    os.environ.get("PLANNING_MINUTES", STALE_MINUTES["Planning"])
)
# How long a dead plan run, or a card's entry into Planning, stands before the
# sweep restarts its plan run (DRE-9492): one sweep interval, so the medic,
# which acts within minutes of a failed run, goes first.
PLAN_RESTART_MINUTES = int(os.environ.get("PLAN_RESTART_MINUTES", "15"))
# A log prefix, not a `_TAG`: the restart pass's line is a log record, not a
# pipeline act, and `pipeline_act.py` reads every module-level `*_TAG` as one.
PLAN_RESTART_PREFIX = "plan-restart"

# Intake's own lane (DRE-2687), and what the sweep is allowed to do with it
# (DRE-4141). Until DRE-2687, Intake was in NO lane set any live sweep read:
# SWEEP_STATES is the work-segment lanes and WATCHDOG_LANES is Todo /
# In Progress, so a card that entered Intake was examined by nothing, ever. The
# lane is still read here, and that half stands — what went is the TIMER.
#
# NO CARD LEAVES INTAKE FOR BEING OLD. The CEO's signed console answer of
# 2026-09-17 09:57 PT, point 1: no 48 hours, no window of any length. A card
# with no parent epic leaves Intake when the groomer proposes a batch and he
# approves it in Green Light — `groomer.py drain` performs that, in its own
# workflow, against an approval thread. A card whose PARENT EPIC is being
# planned leaves by adoption: the planning exit writes its routing verdict and
# moves it to Backlog, where this sweep still holds it until the epic reaches
# In Progress (DRE-4668, the CEO's signed answer of 2026-09-23). Both are an
# approval he gives, and THIS SWEEP PERFORMS NEITHER. It moves nothing out of
# Intake on age. The one card it does move is point 2 of the same signed
# answer: a card RAISED to Urgent after that rule shipped goes to Planning on
# the next pass (DRE-4150, `advance_urgent_intake` below) — urgency skips the
# groom queue, never Planning's classifier and critic.
#
# WHY THE TIMER WENT. DRE-2687 moved an Intake card past the contract's
# `stale_minutes` into Green Light, three per sweep, on the argument that a
# report is a record and a move is a gate. As a gate it fired on the whole
# lane: about 130 cards reached the CEO's queue on the morning of 2026-09-10,
# and from that day it was held shut by a hand-set `INTAKE_HOLD` on every repo.
# On 2026-09-17 one repo's hold was deleted for eight minutes and three more
# cards went through — two of them belonging to a repo whose own hold was still
# set, because an Intake card carries no `repo:` label and ANY repo's sweep
# ages the whole fleet's. 221 cards were past the window behind them. A valve
# held shut by four hand-set variables, that floods the queue the moment one of
# them is touched, is not a valve, and the fear it answered — a lane nothing
# drains — is answered instead by the groomer running on a schedule (DRE-3586)
# and by the count below being visible.
#
# So the count IS the mechanism now, and `report_intake_depth` prints it once
# per pass. A report that moves nothing needs no cap, no window and no fence:
# the three knobs that guarded the move went with it, and `INTAKE_HOLD` is left
# with one job — pausing the groomer's drain (`intake_controls`).
INTAKE_LANE = ("Intake",)

# Opens the one line the Intake phase prints, so a run log is greppable for it
# and the tests can count lines rather than match prose — the shape
# `intake_controls.TAG` already follows for the hold.
#
# A PREFIX, not an act tag, and the name says which. The act registry
# (config/pipeline-acts.json) is the vocabulary of RECEIPTS: something the
# pipeline did, announced on the card or the pull request, leaving the work in
# a state and handing it to an actor. This line is a record in a run log. It
# posts nothing, holds nothing and hands the work to nobody, so a row in the
# registry would have to invent a `state` and a `next_actor` it does not have.
INTAKE_DEPTH_PREFIX = "intake-depth"

# THE HOLD IS NOT READ HERE ANY MORE (DRE-4141). `INTAKE_HOLD` closed the pen
# against BOTH things that moved a card out of Intake — this sweep's age-out
# and the groomer's drain — and one of those two is gone, so the switch has one
# reader left: `groomer.INTAKE_HOLD`, over in the workflow that performs the
# one remaining exit. A constant here that nothing consulted would be a dial
# wired to nothing, in the module whose dial it used to be.
#
# And the Urgent fast path (DRE-4150) does not read it EITHER, by the signed
# answer's own word: the hold pauses the groomer's drain, and an Urgent card
# waiting behind a pause is the opposite of the rule.

# The Urgent fast path out of Intake (DRE-4150). Every knob lives in
# config/urgent-fast-path.json, read once at import like every other knob
# here — the ship moment above all, which is a DATED constant and never "now":
# on 2026-09-17 24 of 286 Intake cards already carried Urgent, because on this
# board Urgent has meant "important", and a rule keyed on the label would have
# moved all 24 on its first sweep. What the rule reads is the ACT of raising a
# card to Urgent after that moment, off the card's own Linear history.
with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       "config", "urgent-fast-path.json"), encoding="utf-8") as _fh:
    _URGENT_FAST_PATH = json.load(_fh)
URGENT_SHIPS_AT = datetime.fromisoformat(
    _URGENT_FAST_PATH["ships_at"].replace("Z", "+00:00"))
URGENT_SWEEP_CAP = int(_URGENT_FAST_PATH["per_sweep_cap"])
URGENT_WINDOW_MINUTES = int(_URGENT_FAST_PATH["window_minutes"])
URGENT_MAX_ATTEMPTS = int(_URGENT_FAST_PATH["max_attempts"])

# Urgent is priority 1 in Linear (0 is "no priority", 4 is "low").
URGENT_PRIORITY = 1

# The receipt the moved card carries, the attempt count that bounds a move that
# did not land, AND the marker the cross-repo cap counts. One string, three
# jobs, so none of them can drift from the others.
#
# An OPENER, not yet an act tag, and the name says which: a new act reaches the
# console's receipts.py:ACTS before the registry declares it (DRE-3091), and
# that is a change in another repository. Until its row lands with its console
# half, this receipt is declared in config/pipeline-acts.json's `unconverted`
# block as an undeclared act — the DRE-4492 / DRE-4647 precedent — and a
# `*_TAG` constant here would be read as an act the registry never declared.
URGENT_FAST_PATH_OPENER = "urgent-fast-path"

# The repository variable naming the groomer's standing card — the thread the
# CEO's per-card exclusions are written on. Read at call time, so a sweep that
# is not given it says so rather than reading "no exclusions".
GROOM_CARD_ENV = groom_schedule_gate.CARD_VARIABLE

# Hand-built work is not stranded work (DRE-2524). On 2026-08-17 five portico
# cards (DRE-2499/2500/2501/2505/2507) each collected a 🚨 notice plus the hold
# label and ALL FIVE were false alarms: the work had been built by hand before
# the card existed, and the run the watchdog reported as "never started" opened
# a PR forty minutes later. Both strand classes are wrong on that work — no
# dispatched run is coming BY DESIGN, and routing is irrelevant when nothing is
# being routed. The NO-ROUTE notice even prescribes "so it must be hand-built",
# so on a card labelled hand-built it tells us to do what we did.
#
# This label suppresses two things: flag_stranded's alarm, and — in main()'s
# nudge loop — the sweep's OWN dispatch on a card with no PR yet. Silencing the
# alarm alone leaves the engine that raised it running: "Todo, no PR" past 15
# minutes is the normal state of hand-built work, and the loop answers it with
# a real repository_dispatch, i.e. a second agent run competing with the human
# on the same card; "In Progress, no PR" past 3 hours requeues to Todo (feeding
# that same dispatch next sweep) and, past REQUEUE_CAP, parks the card to
# Backlog with the hold label — the sweep overriding the human's own placement.
#
# It is deliberately not a second HOLD_LABEL: hold means "a human owes this
# card an action" and stands down repairs; hand-built means "no agent was ever
# coming". Everything that keys on a PULL REQUEST stays label-blind — the
# PR-level backstops below (flag_no_checks_prs, flag_unowned_prs,
# unstick_conflicts, retrigger_dead_heads, …) and the nudge loop's own
# PR-carrying branches (merged → Done, open PR → In Review + critic). So a
# hand-built card whose PR wedges is still caught, and once the human opens a
# PR the sweep shepherds it exactly as before — see
# test_hand_built_not_stranded.py, which asserts both halves structurally.
#
# WHAT SUPPRESSION OWES (DRE-2682). Silencing an alarm without replacing it is
# how DRE-2655's finished work sat invisible for nineteen hours: the label that
# says "no agent is coming" also switched off the only thing that would have
# said the work had stopped. So this label now has a counterpart alarm that
# measures what hand-built work actually owes — _flag_hand_built_idle, plus the
# branch half beside it — and the suppression above is legitimate only for as
# long as that counterpart exists.
#
# ONE SPELLING (DRE-6225). The label is the routing vocabulary's, aliased here
# and never spelled again, and `hand_built` reads the vocabulary's hand marks
# (`routing_verdict.hand_marks` — its person marks but `no-code`), so the
# OPERATOR marker moving to `operator-step` is a data change.
HAND_BUILT_LABEL = routing_verdict.HAND_BUILT_LABEL

# The sweep's own not-started re-dispatch receipt (posted in main() below). It bumps
# updatedAt every ~15-minute cycle, so a silently-failing dispatch loop never
# LOOKS WATCHDOG_MINUTES stale — a prior receipt with still no proof-of-life
# is the same evidence as the elapsed time: dispatch fired, nothing ran.
# Since DRE-7108 it is posted for a not-started card in any start lane, so it
# names no lane; the words it carried before stay in `_TODO_REDISPATCH_NOTES`,
# which is what the watchdog matches, because a card re-sent before the change
# still carries them. Those words named the old start lane, and the contract
# no longer carries it (DRE-7660), so the tail after the lane is what is matched.
_TODO_REDISPATCH_NOTE = "card was promoted and no run started — re-dispatched"
_TODO_REDISPATCH_NOTES = (
    _TODO_REDISPATCH_NOTE,
    "with no run — re-dispatched",
)

# The runner line (DRE-7108): a card whose intent the relay is holding until a
# runner is free has no run and no start receipt, and only the console's hold
# comment on the card says it is alive. The pattern is the console's own
# `runner_line.RECEIPT_RE` (agent-bureau, console/backend/runner_line.py, the
# B1 contract), copied, never re-derived; a hold younger than the console's
# six-hour maximum plus an hour is standing.
RUNNER_LINE_RE = re.compile(r"^(⏸|▶|⏹)️?\s*runner-line:\s*(held|released|dropped)\b")
RUNNER_LINE_HELD_MINUTES = 7 * 60

# And its failure receipt's words (DRE-5743): GitHub refused the re-send, so
# no build was sent and a missing run receipt says nothing about one. The
# receipt itself stays a literal — config/pipeline-acts.json's `unconverted`
# block matches it by its text — and tests/test_watchdog_start_window.py pins
# these words inside it.
_TODO_REDISPATCH_FAILED_NOTE = "re-dispatch FAILED"


def held(card: dict) -> bool:
    """True if the sweep stands down for the card's hold — it must not
    requeue, nudge, or auto-promote it until the hold is lifted.

    The reason decides, not the bare label (DRE-6182): `hold.respects` reads
    HOLD_LABEL and the card's live stamp off the window the board read already
    carries, and `config/holds.json`'s `readers` says whether `sweep` honors
    that reason. The label with no stamp, or a reason the registry does not
    know, is held — fail closed.

    A card without the label is answered before its comments are read, so
    a caller that reads them once itself still reads them once (the
    planning watchdog's budget, tests/test_sweep_request_budget.py)."""
    labels = (card.get("labels") or {}).get("nodes", [])
    if not any((lbl.get("name") or "").lower() == HOLD_LABEL for lbl in labels):
        return False
    return hold.respects(labels, card_comment_bodies(card), "sweep")


def hand_built(card: dict) -> bool:
    """True if the card carries a person's mark (DRE-2524) — any of
    `routing_verdict.hand_marks()`, compared lower-cased (DRE-6225):
    HAND_BUILT_LABEL, and every mark but `no-code` the vocabulary gives a
    verdict a person acts on. `no-code` alone is not a person's card — a run
    may author its runbook, and `counts_against_wip` reads it apart.

    And a `PROOF:` card (`proof_and_demo.is_proof`) whatever it carries. It
    receives no person marker (`routing_verdict.card_marks`: `no-code` alone
    on OPERATOR, nothing on WORKBENCH), because the proof run takes it and
    `proof_dispatch` — never this sweep — starts that run; and a proof card
    may not route FLEET (`proof_and_demo` rule 3). So the sweep leaves it as
    it did when every proof card wore `hand-built`.

    And a card sitting in the lane a person's verdict sends it to
    (`routing_verdict.is_person_verdict`), read off the verdict comment the
    board read already carries, at no request. WORKBENCH declares no marks
    since DRE-6227, so the label alone would leave a WORKBENCH card in
    Hand-work unmarked, and the watchdog would hold it as a build that never
    started. Only in that lane: a card a person moved on to a start lane has
    been handed to the fleet, and its old verdict must not hold the dispatch back.

    The work is done by a human or a local agent rather than a dispatched
    pipeline agent, so "no run receipt", "no dispatch route" and "no PR yet"
    are all the normal state, not evidence of a stall. Read by the callers that
    answer "should the pipeline start or restart an agent on this card":
    flag_stranded and flag_stalled_planning (the alarms) and main()'s nudge
    loop on a card with no PR (the dispatch those alarms were reporting on) —
    plus `_flag_hand_built_idle`, which is the other direction and fires only
    on this label. The Intake walk used to read it too, and does not any more:
    its exemption was about what the age-out might MOVE, and DRE-4141 left it
    with nothing to move and a whole-lane count to take. Never read by a PR-keyed repair path, or this
    would silently become a second, wider hold.

    `counts_against_wip` reads it too (DRE-3385), and that one is neither a
    dispatch nor a repair: it asks whether the card occupies one of MAX_WIP's
    slots, and work no run is coming for occupies none. Same label, one
    spelling — tests/test_hand_built_not_stranded.py names every owner, so a
    reader added later is a finding at the diff.

    The answer is `hand_built_reason`'s, as a boolean: one rule, so the
    watchdog's line and this answer cannot disagree (DRE-6424).
    """
    return hand_built_reason(card) is not None


#: `hand_built_reason`'s answer for an unmarked `PROOF:` card. Named so the
#: unlanded watchdog's notice can say the proof run takes it (DRE-6777) by
#: comparing the answer, never by reading the title a second time.
_PROOF_REASON = "a PROOF: card"


def hand_built_reason(card: dict) -> str | None:
    """Why `hand_built` answers true, in the words the watchdog prints after
    "<card> is" — or None when it answers false (DRE-6424).

    `labeled '<mark>'`, naming the person mark the card really carries as it
    carries it; `a PROOF: card`; or `routed <VERDICT> to <lane>`. The line
    used to print `labeled 'hand-built'` for all of them, so DRE-6364 — a
    PROOF: card nobody had marked — was logged as wearing the CEO's mark.

    A mark on the card is named first, so a proof card that does wear one is
    logged with it: the label is really there. The verdict last, so a card in
    any other lane is never read twice (tests/test_sweep_request_budget.py
    counts the reads).
    """
    marked = {m.lower() for m in routing_verdict.hand_marks()}
    for lbl in (card.get("labels") or {}).get("nodes", []):
        if lbl["name"].lower() in marked:
            return hold_deadline.labeled_reason(lbl["name"])
    if proof_and_demo.is_proof(card.get("title")):
        return _PROOF_REASON
    lane = (card.get("state") or {}).get("name")
    persons = {
        name for name in routing_verdict.verdicts()
        if routing_verdict.is_person_verdict(name)
        and routing_verdict.destination(name) == lane
    }
    if not persons:
        return None
    for name in routing_verdict.verdicts_on(card_comment_bodies(card)):
        if name in persons:
            return hold_deadline.routed_reason(name, lane)
    return None


def counts_against_wip(card: dict) -> bool:
    """Does this card occupy one of MAX_WIP's slots? (DRE-3385)

    The cap exists to stop the pipeline flooding itself with concurrent AGENT
    RUNS. A card marked `hand-built` or `no-code` has no run to count — nothing
    was dispatched for it and nothing will be — so counting it budgets the
    fleet's capacity against work a person is doing by hand.

    Measured on 2026-09-08: 19 such cards sat in the start lanes / In Review
    against agent-bureau's cap of 12, so the sweep printed "WIP at cap — none
    promoted" and no engineer card could ever promote again. The two labels are
    exactly the marks the OPERATOR and WORKBENCH verdicts stamp
    (`routing_verdict.marks`), which is how a promoted operator card stops
    counting the moment it is promoted.

    `no-code` comes from `linear_ops`, the one place that label is spelled —
    the same constant `auto_done_skip_reason` reads to leave an operator card
    open when its runbook merges.

    A card held at the review cap (`review-cap-spent`) has no run coming
    either: it waits In Review for a person to push a new head (DRE-9459).
    Parked in Green Light before that, it was outside `active_cards()` and
    cost no slot; held In Review it is inside, so it is read apart here, off
    the comments the board read already carries. Any other hold still counts.
    """
    if hand_built(card):
        return False
    labels = (card.get("labels") or {}).get("nodes", [])
    if hold.reason_of(labels, card_comment_bodies(card)) == "review-cap-spent":
        return False
    return not any(
        lbl["name"].lower() == linear_ops.NO_CODE_LABEL
        for lbl in (card.get("labels") or {}).get("nodes", [])
    )


def wip_count(cards) -> int:
    """How many of `cards` take a slot under the cap — the number every
    promotion budget is computed from."""
    return sum(1 for card in cards if counts_against_wip(card))


def automation_card(card: dict) -> bool:
    """True if the card carries `dependabot_card.LABEL` (DRE-3665): the sweep
    filed it for a dependabot pull request, and that pull request is
    shepherded by `card_dependabot_prs`, not by the nudge loop.

    Read where the WIP base is built — `wip_base`, which promotion and
    limit-recovery both count (DRE-4934), and `main()`'s board read that
    hands it `mine` — with two effects: the card is out of the WIP base (a dependabot batch of 27 would
    otherwise saturate MAX_WIP and stop promotion fleet-wide), and out of the
    nudge loop, whose In Review no-PR branch would requeue it for a build after
    STALE_MINUTES and dispatch an agent onto a dependency bump (`pr_for`
    searches `head:agent/DRE-n`, which a dependabot head never matches).
    Distinct from `hand_built` on purpose: that label means a PERSON does the
    work and no run is coming; this one means a bot's pull request that the
    critic and the gate already handle.
    """
    return any(
        lbl["name"].lower() == dependabot_card.LABEL
        for lbl in (card.get("labels") or {}).get("nodes", [])
    )

# "**Blocked by:** DRE-1204 + DRE-1205", "Serialize after: DRE-1226", "Depends
# on DRE-N" — blockers are every DRE-N on a line that DECLARES a dependency.
#
# THE GRAMMAR LIVES IN `blocker_prose` NOW (DRE-2922) — this gate's own regex,
# moved verbatim, not rewritten. It stayed anchored (DRE-2670) and it kept the
# ordered-list clause; what changed is that the CREATE SEAM reads the same
# grammar instead of a narrower one of its own. That narrowness was never
# "safe": it was how a prose-only blocker got created in the first place, since
# the sentence this gate would honour never became a relation at the door.
# `blocker_prose.blocker_ids` is the one answer, and its fixture corpus is
# driven through every consumer at once.


def gh(*args: str) -> str:
    # B603/B607: args are program-constructed (no user input), shell=False,
    # and "gh" resolves via PATH on the runner by design.
    # SILENT by design — safe only where an empty answer means "do nothing"
    # (the PR-level backstops) or the caller has its own fallback
    # (agent_run_alive's receipt path). The card PR lookup and every write
    # use the LOUD helpers below instead (DRE-1254, DRE-2034).
    return subprocess.run(  # nosec B603 B607
        ["gh", *args], capture_output=True, text=True, check=False
    ).stdout.strip()


def _gh_as_reader(*args: str) -> str:
    """`gh()`, spending the READ token's hour when reconcile.yml sets one.

    DRE-4577. `_workflows_on_default_branch()` is the one read that proves a
    stub ABSENT (DRE-2525) — and it went out as GH_TOKEN, the main App, while
    every other read of the sweep rides GH_READ_TOKEN through `gh_read`
    (DRE-4282). On 2026-09-21 the sandbox's sweeps 35659096980, 35668039488,
    35669089551 and 35674045821 each printed `slot1=refused`, got nothing
    back from this read, and recorded the agent-fix.yml 404 as UNREADABLE —
    the sweeps between them, with slot 1 healthy, proved the same absence
    green. Two harness runs ended BLOCKED BY SANDBOX on those red sweeps.

    Same contract as `gh()` — silent, an empty answer on failure, for a caller
    with its own fallback — and the same env swap as `gh_read`'s (line for
    line: GH_READ_TOKEN when set, else the ambient GH_TOKEN). Not routed
    through `gh_read` itself because that seam RAISES and spends the sweep's
    retry budget; the listing's caller already answers None on nothing.
    Without a read token it IS `gh()` — the same call, through the same
    seam every existing test of the callers stubs.
    """
    read_token = os.environ.get("GH_READ_TOKEN")
    if not read_token:
        return gh(*args)
    return subprocess.run(  # nosec B603 B607
        ["gh", *args], capture_output=True, text=True, check=False,
        env={**os.environ, "GH_TOKEN": read_token} if read_token else None,
    ).stdout.strip()


class ReconcileWriteError(RuntimeError):
    """A write-path gh call failed — surface it; never pretend success."""


class ReconcileReadError(RuntimeError):
    """A read-path gh call failed — surface it; never act on the fabricated
    empty result (a 403 is NOT "this card has no PR")."""


class ReconcileRateLimited(ReconcileReadError):
    """A read-path gh call was refused for GitHub quota and the refusal
    outlasted `gh_read`'s retry (DRE-4214).

    Still a `ReconcileReadError` — every caller that catches the parent, and
    every rule about an unreadable answer, holds unchanged. The subclass
    exists so a caller can tell the ONE fault the read seam already
    classifies and handles (`_is_rate_limit_refusal`: an hourly bucket that
    refills on its own) from a fault nothing handles (a permission 403, a
    404, a network error). A step that fails closed on the first may degrade
    — say what it could not read, report nothing, and leave the run green;
    a step that fails on the second still fails the run.
    """


#: Write failures collected during the sweep; non-empty -> exit 1 so the
#: Actions run goes red and medic picks it up.
_write_failures: list[str] = []

#: Read failures (unreadable PR lookups) collected the same way — the sweep
#: skips the unreadable card, sweeps the rest, and still exits 1 (DRE-2034).
_read_failures: list[str] = []

#: Card defects the sweep has been reporting for longer than the window and
#: nobody has fixed (DRE-2676). A THIRD ledger rather than a write failure,
#: because it is neither: nothing failed, a card is wrong. It joins the same
#: exit-1 so there is one place a red sweep is decided — the escalation an EPIC
#: gets in place of the lane move a defective CARD gets, since Triaging an epic
#: would dispatch a planning run at a problem that is a sentence.
_stale_defects: list[str] = []

#: What kept `_stale_defects` from being complete this pass (DRE-8632): a
#: gate that appends to it and was skipped or failed partway — promotion on a
#: held board, a limit recovery that stopped — or a defect it found and could
#: not date. An empty ledger beside one of these is absence, not green, so
#: `standing_defect_alert.settle` resolves no alert on it. Never decides the
#: exit. Cleared at the top of `main`.
_ledger_unread: list[str] = []

#: What this sweep could not read and HANDLED (DRE-4214): the step that owns
#: the read said so, reported nothing for it, and the rest of the sweep went
#: on. A FOURTH ledger, and the one that does NOT decide the exit. On
#: 2026-09-18 six sweeps in two hours exited 1 over the unlanded watchdog's
#: branch listing, refused for GitHub quota past the DRE-4109 retry — after
#: the watchdog had printed "reporting nothing this sweep" and every other
#: phase had finished normally. Six medic diagnoses, one card, and a lesson
#: nobody wants taught: that a red run can be ignored. A refusal an outside
#: service will lift on its own, handled by a step that fails closed, is not
#: a failure of the sweep; it is a reading the sweep did not get, and the
#: whole of what it owes is to SAY SO — the `DEGRADED:` line each entry
#: prints, and the one summary line `main` prints before it decides the
#: exit. Nothing goes on this ledger for a reason the step did not handle:
#: a permission 403 on the same listing is a wrong token, a wrong token
#: would leave the watchdog blind for good, and that stays on
#: `_write_failures` — red run, medic, card.
_degraded: list[str] = []


def _degrade(step: str, what: str, err: object,
             then: str = "reporting nothing this sweep",
             state: str = "unreadable") -> None:
    """Record that `step` could not read `what`, handled it by reporting
    nothing this sweep, and carried on — one ledger entry, one run-log line.
    Stdout, not stderr: it is a reading the sweep did not get, not an error.

    `then` is what the step did about it, in the step's own words. The default
    is the watchdog's (DRE-4214) — a report this sweep simply does not make. A
    step whose whole answer is to make the same attempt on the next pass says
    THAT instead (DRE-4278): "reporting nothing" and "retried next sweep" are
    different facts to whoever reads the line, and only one of them tells the
    reader nobody owes the pull request an action.

    `state` is why `what` was not read. "unreadable" says nothing about why;
    a step that knows GitHub rate-limited the read says "rate-limited"
    instead (DRE-9214). The runner-lost step logged "unreadable" four times
    on 2026-11-04 for limits that had lifted minutes later."""
    entry = f"{step}: {what} {state} — {then}: {err}"
    # Deduped (DRE-4486): the ledger records distinct missed READINGS, not
    # call sites. Two backstops share the branch listing — the unlanded-work
    # watchdog and the stranded-fix sweep — so one refused listing reached
    # this twice, and `_report_degraded` would have said "2 step(s) degraded"
    # about one thing the sweep could not read.
    if entry in _degraded:
        return
    _degraded.append(entry)
    print(f"DEGRADED: {entry}")


def _print_recorded_failures() -> None:
    """Every recorded write and read failure as an `ERROR:` line on stderr,
    printed just before a red exit whose summary says "see ERROR lines
    above" (DRE-8570). Some sites record a failure without printing it (the
    crashed-review hold post), and one printed it as `CRITICAL:` — the
    summary then pointed at nothing. A failure its site already printed
    prints twice, which is the cheap side of that trade. `_stale_defects`
    are not here: each prints its own `ERROR:` line where it is recorded."""
    for failure in _write_failures:
        print(f"ERROR: write failure: {failure}", file=sys.stderr)
    for failure in _read_failures:
        print(f"ERROR: read failure: {failure}", file=sys.stderr)


def _report_degraded() -> None:
    """One line, only when there is something to say — the run stays green
    and this is where a reader learns it was not a complete one."""
    if _degraded:
        print(
            f"reconcile: {len(_degraded)} step(s) degraded — a fault each step "
            "handled by reporting nothing; see the DEGRADED lines above for "
            "what this sweep could not read. Not a red run."
        )

#: How long a prose defect may stand before the sweep goes red for it. Two
#: hours ≈ eight sweeps: long enough that the run that FINDS one stays green
#: and whoever is looking at the card can fix it, short enough that an ignored
#: defect reaches the medic the same working day.
PROSE_DEFECT_RED_MINUTES = 120


#: How many times a read-path gh call is attempted when GitHub answers with a
#: BRIEF refusal, and how long it waits between attempts (DRE-4109). Three
#: attempts, ~15s then ~45s: under a minute of waiting in the worst case, which
#: sits well inside the sweep's 10-minute job timeout, and long enough that a
#: secondary-rate-limit blip has cleared. An hourly bucket that is genuinely
#: empty will NOT clear in that minute — that run still raises, and it raises
#: `ReconcileRateLimited` so the caller knows which fault it is (DRE-4214). What
#: the caller does with it is the caller's: a step that only ever ADDS a notice
#: degrades — says what it could not read, reports nothing, and the run stays
#: green — while a read the sweep ACTS on (`pr_for`) still lands on the read
#: ledger and still exits 1. "Only tell me if it persists" (signed console
#: answer, 2026-09-16) is then told by the `DEGRADED:` line on every sweep it
#: persists through, not by a red run and a medic card per sweep.
#:
#: The numbers, the classifier and the loop live in scripts/gh_read_retry.py
#: since DRE-4157 — agent-fix.yml's comment reads needed the same retry, and
#: a second copy of it in bash is the drift the two-copies rule is about. The
#: names below are kept so nothing that reads the sweep's numbers moves.
GH_READ_ATTEMPTS = gh_read_retry.ATTEMPTS
GH_READ_BACKOFF_SECONDS = gh_read_retry.BACKOFF_SECONDS

#: And how many retries the WHOLE sweep may spend. Per-read the budget above is
#: the card's; this is the bound `standards/vendor-boundaries.md` Q5 requires of
#: every retry at a vendor boundary, and it exists because `pr_for` runs once
#: PER CARD: a genuinely empty hourly bucket refuses every read of the sweep,
#: not one. Unbounded, a dozen refused reads would spend a dozen minutes of
#: waiting and the sweep's 10-minute job timeout would KILL the run — turning
#: today's loud, fast, correctly-filed failure into a hung one that never
#: prints its ledger, which is strictly worse than what DRE-4109 set out to
#: fix. Six retries is the worst case this sweep will wait for — about three
#: minutes, leaving seven — and it is spent only by refusals: a sweep of clean
#: reads spends none, and six separate one-blip reads all get their retry.
#: Past it, gh_read behaves exactly as it did before this card. (DRE-1921:
#: re-running against an exhausted limit cannot succeed and deepens it.)
GH_READ_RETRY_BUDGET = 6

#: Retries spent by THIS process. Module state, like the failure ledgers above:
#: one sweep is one process.
_gh_read_retries_spent = 0

#: GitHub's rate-limit wording, and ONLY that (DRE-4109). Deliberately narrower
#: than medic_classify's log-scanning patterns: this one decides whether to
#: spend another request, so it matches the refusals that a wait actually fixes
#: — `API rate limit exceeded`, `secondary rate limit`, an HTTP 429. The OTHER
#: 403, `Resource not accessible by integration`, is a permission failure that
#: no amount of waiting repairs; retrying it would only deepen the quota burn
#: DRE-1921 was filed for. Defined once, in gh_read_retry (DRE-4157).
_RATE_LIMIT_REFUSAL = gh_read_retry.RATE_LIMIT_REFUSAL
_is_rate_limit_refusal = gh_read_retry.is_rate_limit_refusal


def gh_read(*args: str) -> str:
    """Run a read-path gh command LOUDLY: raise ReconcileReadError on rc!=0
    (its `ReconcileRateLimited` subclass when the refusal is GitHub's
    rate-limit wording, DRE-4214), after retrying a brief rate-limit refusal
    a couple of times.

    Origin (2026-06-28, twice live / DRE-2034): the silent gh() helper
    discarded exit code and stderr, so a 403/rate-limit on the PR lookup
    parsed as "[]" — indistinguishable from "this card has no PR" — and the
    sweep requeued healthy cards off that fabricated emptiness.

    The retry (DRE-4109, and DRE-4107 the same hour on portico): the unlanded
    watchdog's `repos/:r/branches --paginate` listing came back `HTTP 403: API
    rate limit exceeded for installation ID 123249480` — the SHARED App
    installation, momentarily throttled — `card_branches` recorded it as a
    write failure, the sweep exited 1 and the medic filed a pipeline-failure
    card, while every other phase of that sweep had run normally. A brief
    refusal from an outside service is a retry, not a failure. The CEO's
    answer named the remedy and its limits: back off and try again a couple of
    times, do NOT ask for the data any less often (the freshness is worth more
    than the occasional blip), and say so in the run log each time so the
    pattern is visible without a card.

    This is the ONE seam that retries, and it covers every read that goes
    through it. `gh()` keeps its own fallbacks; `gh_actions_read()` /
    `_actions_read()` run under GH_DISPATCH_TOKEN — a different GitHub quota
    from the App installation that was refused — and their contract stays
    "answer None and fail closed", never "raise".

    Bounded twice: three attempts per read, and GH_READ_RETRY_BUDGET retries
    per sweep. The second bound is there because a refusal is rarely alone —
    `pr_for` runs once per card, so an empty bucket refuses every read of the
    sweep, and unbounded waiting would run the job into its own timeout.

    The loop itself is gh_read_retry.read (DRE-4157) — the same one
    agent-fix.yml's comment reads run through. What is the SWEEP's here is
    the per-process budget, supplied as the callback the loop asks before
    each wait, and the ReconcileReadError the ledgers are built on.

    WHOSE hour the read spends (DRE-4282): `GH_READ_TOKEN`, when reconcile.yml
    sets it, is the token of a dispatch-pool App with headroom
    (`dispatch_pool.py select`, the verify.yml shape), and every read through
    this seam goes out as that App — `pr_for` once per card, the unlanded
    watchdog's branch listing, the reads that emptied installation 123249480
    on 2026-09-17 (DRE-4132). The WRITES do not move: the receipts
    `_worker_receipt_count` counts are counted by `WORKER_BOT_LOGIN` (only
    the crashed-review re-dispatch receipt counts every pool slot, DRE-7510), so the
    App that writes them must be the App that login names, and they stay on
    `GH_TOKEN`. Unset — a stub without the pool pairs, linear-sync.yml's and
    plan.yml's reconcile steps, a local run — the read goes out as GH_TOKEN,
    exactly as before; that is why it is not in REQUIRED_ENV.
    """

    def spend_one_retry() -> bool:
        global _gh_read_retries_spent
        if _gh_read_retries_spent >= GH_READ_RETRY_BUDGET:
            # Say it once per read, so nobody reads the missing retry line as
            # the retry having silently stopped working.
            print(
                f"gh-read: this sweep's retry budget of {GH_READ_RETRY_BUDGET} "
                f"is spent — `gh {' '.join(args)}` was refused for rate limit "
                "and is NOT being retried; the bucket is empty, not blipping"
            )
            return False
        _gh_read_retries_spent += 1
        return True

    read_token = os.environ.get("GH_READ_TOKEN")
    read_env = {**os.environ, "GH_TOKEN": read_token} if read_token else None
    try:
        # ONE line per retry, to the run log, naming the command and where we
        # are in the budget — this is the whole of the visibility the CEO asked
        # for in place of a card. `print` is the run log here.
        return gh_read_retry.read(
            args, may_retry=spend_one_retry, log=print, env=read_env
        )
    except gh_read_retry.GhReadError as e:
        # Named by the STDERR, not by whether a retry was afforded: a
        # rate-limit refusal past the sweep's budget is still the fault the
        # seam handles (DRE-4214). `rate_limited` is the loop's own reading
        # of the stderr, taken before it asked whether a retry was affordable.
        fault = ReconcileRateLimited if e.rate_limited else ReconcileReadError
        raise fault(str(e)) from e


def gh_dispatch(*args: str) -> None:
    """Run a write-path gh command LOUDLY: raise ReconcileWriteError on rc!=0.

    Origin (2026-06-12, PR #48 / DRE-1254): every `gh workflow run` in this
    sweep executed under the minted App token, which lacks Actions:write —
    GitHub answered "HTTP 403: Resource not accessible by integration" and
    the silent gh() helper discarded it. The sweep printed "dispatching fix
    agent" (and posted "re-triggered" Linear comments) while nothing ran,
    so conflicted PRs sat stuck through sweep after green sweep.

    Two-part fix: (1) failures raise instead of vanishing; (2) dispatch runs
    under GH_DISPATCH_TOKEN when set — the calling stub grants actions:write
    to the workflow's github.token, which the reusable workflow passes
    through (see reconcile.yml Sweep env).
    """
    env = None
    dispatch_token = os.environ.get("GH_DISPATCH_TOKEN")
    if dispatch_token:
        env = {**os.environ, "GH_TOKEN": dispatch_token}
    p = subprocess.run(  # nosec B603 B607 — fixed-arg gh call, shell=False
        ["gh", *args], capture_output=True, text=True, check=False, env=env
    )
    if p.returncode != 0:
        raise ReconcileWriteError(
            f"gh {' '.join(args)} failed rc={p.returncode}: {p.stderr.strip()[:400]}"
        )


def gh_actions_read(*args: str) -> str | None:
    """Read the Actions API under a token that can actually read it.

    Origin (2026-08-17): DRE-1254 found `gh workflow run` executing under the
    minted App token, which lacks Actions:write — "HTTP 403: Resource not
    accessible by integration", discarded by the silent gh() helper. It fixed
    the dispatch and left every Actions READ behind. The App token 403s there
    too (reproduced live against DeltaSolv/deltasolv; the workflow-scoped AND
    repo-wide runs endpoints both refuse), and the silent helper turned that
    into fabricated data at six call sites:

      * ``json.loads(gh(...) or "[]")`` -> [] -> "no run is busy" -> the
        backoff that exists because of the 2026-06-28 quota burn never
        engaged (FAIL-OPEN);
      * ``json.loads("")`` -> ValueError -> "a review is in flight" forever;
      * a status read of "" -> never "completed" -> the run looks alive forever.

    So: swap in GH_DISPATCH_TOKEN exactly as gh_dispatch does (the calling
    stub grants actions:write to the workflow's github.token), and return
    **None** — never "" and never "[]" — when the read fails, so no caller can
    mistake unreadable for a real empty answer (the DRE-2034 discipline). The
    failure is recorded, so the sweep exits 1 and medic sees it.

    Callers choose their own safe answer for None; every one of them must fail
    CLOSED (assume busy / assume in flight / assume alive), because acting on
    an unreadable listing is what burst-dispatches and cancels live runs.

    Structure mirrors gh_dispatch: swap the token only when there IS one, and
    that is also the only path that can tell "unreadable" from "empty". With a
    token we see rc and stderr, so a 403 is recorded and answered None. With no
    GH_DISPATCH_TOKEN the call goes through the ordinary gh() seam, which
    discards rc — so an empty answer stays ambiguous and is passed through
    unchanged rather than guessed at.

    That split is deliberate and it lands the guard where the bug lives: the
    calling stub always passes github.token, so every pipeline run takes the
    loud path. The quiet path is local runs and unit tests, which stub gh() and
    legitimately return "" for calls they do not model.
    """
    out, detail = _actions_read(args)
    if detail is not None:
        _note_actions_read_failure(args, detail)
    return out


def _actions_read(args: tuple[str, ...]) -> tuple[str | None, str | None]:
    """One Actions read, WITHOUT deciding what its failure means.

    Returns (output, failure detail). `detail` is None on success and on the
    quiet no-token path; when it is a string the read failed loudly and
    `output` is None. Split out of gh_actions_read (DRE-2525) for the one
    caller that must inspect a failure before it is recorded — see
    _actions_runs_busy, where a 404 can mean "this repo has no such stub"
    rather than "unreadable". Everyone else keeps the old contract: the
    failure is recorded the moment it happens.
    """
    dispatch_token = os.environ.get("GH_DISPATCH_TOKEN")
    if not dispatch_token:
        return gh(*args), None
    p = subprocess.run(  # nosec B603 B607 — fixed-arg gh call, shell=False
        ["gh", *args], capture_output=True, text=True, check=False,
        env={**os.environ, "GH_TOKEN": dispatch_token},
    )
    if p.returncode != 0:
        return None, f"rc={p.returncode}: {p.stderr.strip()[:400]}"
    return p.stdout.strip(), None


def _note_actions_read_failure(args: tuple[str, ...], detail: str) -> None:
    """Record an unreadable Actions read so the sweep exits 1 (DRE-2034)."""
    err = (
        f"gh {' '.join(args)} (Actions read) failed — {detail}. Treating as "
        "UNREADABLE; callers fail closed, and the sweep goes red rather than "
        "act on fabricated data."
    )
    _read_failures.append(err)
    print(f"ERROR: {err}", file=sys.stderr)


#: Where a consumer repo's pipeline stubs live. The contents API answers for
#: the DEFAULT BRANCH when no ref is given — the same branch `gh run list
#: --workflow` resolves a workflow name against, which is the question here.
_WORKFLOWS_DIR = ".github/workflows"
#: This sweep's `.github/workflows` listing, memoised (DRE-4378). It used to be
#: read once per FAILING workflow per sweep; a repo with no fix agent 404s the
#: Actions read at every one of the five dispatch sites plus the busy-guard, so
#: the same listing was fetched six times to answer one question. `None` is
#: "not read yet", and a FAILED read is never memoised — `_open_pr_listing`'s
#: rule, for its reason: caching the failure would turn one transient 403 into
#: a silent answer for every later reader in the pass. Cleared by
#: `reset_sweep_cards()`.
_workflows_listing: set | None = None


def _workflows_on_default_branch() -> set | None:
    """The filenames in REPO's `.github/workflows`, or None if unreadable.

    One read per sweep, shared by every caller of
    `workflow_on_default_branch()` below — see `_workflows_listing`.
    """
    global _workflows_listing
    if _workflows_listing is not None:
        return _workflows_listing
    raw = _gh_as_reader("api", f"repos/{REPO}/contents/{_WORKFLOWS_DIR}")
    try:
        entries = json.loads(raw) if raw else None
    except ValueError:
        entries = None
    if not isinstance(entries, list) or not entries:
        return None  # unreadable/empty — never provable absence, never memoised
    _workflows_listing = {
        e.get("name") for e in entries if isinstance(e, dict)
    }
    return _workflows_listing


def workflow_on_default_branch(workflow: str) -> bool | None:
    """Is `workflow` a file in .github/workflows on REPO's default branch?

    True / False / **None when it cannot be proved either way** (DRE-2525).

    Drawn positively, off the CONTENTS API, rather than by reading gh's error
    text: `gh run list --workflow X` 404s both when the workflow file is not on
    the default branch AND when the token may not read that ref, and the two
    must not be conflated. Asking a different API a different question settles
    it — the file is either listed or it is not.

    Absence is proved only by a listing that was read, parsed, and does not
    contain the file. An unreadable, empty, unparseable or non-list answer
    proves NOTHING and returns None, so the caller carries on to the Actions
    read and fails closed exactly as it did before: git cannot store an empty
    directory, so `[]` from a real repo is a failure wearing a success's
    clothes, not evidence.

    Called when an Actions read has already failed, and (DRE-4378) by
    `fix_agent_absent()` before a dispatch. That second caller is the one new
    cost: a sweep that reaches a dispatch pays ONE contents read, where it
    used to pay none. One per sweep, not one per pull request and not one per
    site — the listing is memoised for the pass (`_workflows_listing`) and
    every caller answers out of it, so a repo with no fix stub, which 404s the
    Actions read at all six dispatch sites, still reads the listing once.

    Silent gh() by design — this helper HAS its own fallback (None), and it
    reads the contents API, not the Actions API the AST guard in
    test_reconcile_actions_reads_403.py polices.
    """
    listing = _workflows_on_default_branch()
    return None if listing is None else workflow in listing


def _actions_runs_busy(workflow: str) -> bool:
    """True when a run of `workflow` is queued/in_progress — or unreadable.

    The single busy-guard used by every dispatch site. Unreadable answers
    BUSY on purpose: deferring one sweep costs 15 minutes, while dispatching
    off a fabricated empty list burst-drains the App and LLM quotas.

    A workflow that is ABSENT from the target repo is a third answer, not a
    failure (DRE-2525): a consumer may legitimately lack an optional stub, and
    no run of a file that does not exist can be in flight. bureau-harness has
    no agent-fix stub, so this guard asked for its runs, got a 404, recorded it
    as UNREADABLE and took the sweep red — 61 consecutive failed runs over
    18h37m on 2026-08-18, ~61 emails a day, in the repo that produced 3,074
    runs in seven days, 23% of all fleet workflow runs, while GitHub spend sat
    at 90% of budget.

    So a FAILED read is adjudicated before it is recorded: if the workflow file
    is provably not on the default branch, there was nothing to read and the
    sweep stays green. Everything else — a revoked permission, a missing scope,
    an unreadable ref, an absence the contents API could not confirm — is still
    UNREADABLE: recorded, answered BUSY, sweep red. Collapsing the two would
    hide a real permission failure, which is the same mistake pointing the
    other way.

    The six dispatch sites now draw the same distinction (DRE-4378). This
    docstring used to say they deliberately did not, because "a repo with no
    fix agent and a stuck pull request is a real problem and must not be
    swallowed by this quieting". Right about the problem, wrong about the
    channel: bureau-harness #2255 held one blocking review in the sandbox that
    has no agent-fix stub by design, `redispatch_standing_verdicts` answered it
    with `gh workflow run agent-fix.yml`, GitHub answered `HTTP 404: workflow
    agent-fix.yml not found on the default branch`, and the receipt that
    disarms that route is posted only after a SUCCESSFUL dispatch — so nothing
    stood it down. About 75 consecutive failed sweeps and 75 CEO emails over
    18 hours on 2026-09-18/19, beside the 61 failed runs over 18h37m this
    guard's own quieting ended. Loud every fifteen minutes with no message a
    person can act on is the same noise arriving by the write path.

    So a provable absence now posts the `fix-agent-absent` hold on the pull
    request once per head and stays green (`fix_agent_absent_hold`), and the
    problem reaches a person instead of the CEO's inbox. An absence that CANNOT
    be proved is unchanged at every site: the dispatch is attempted, and its
    failure is still LOUD.
    """
    args = ("run", "list", "--repo", REPO, "--workflow", workflow,
            "--limit", "10", "--json", "status")
    out, detail = _actions_read(args)
    if detail is not None:
        if workflow_on_default_branch(workflow) is False:
            print(
                f"busy-guard: {workflow} is not on {REPO}'s default branch — "
                "this repo has no such stub, so no run of it can be in "
                "flight. Nothing to check, and nothing to report."
            )
            return False
        _note_actions_read_failure(args, detail)
        return True
    if out is None:
        return True
    try:
        busy = json.loads(out or "[]")
    except ValueError:
        _read_failures.append(
            f"unparseable run listing for {workflow}: {out[:200]!r}")
        return True
    return any(r.get("status") in ("queued", "in_progress") for r in busy)


def _nudge(workflow: str, pr_number: int) -> bool:
    """Dispatch a workflow for a PR; True only when it actually went through.

    Callers MUST gate their "re-triggered" Linear comments on this — a
    comment claiming a re-trigger that 403'd is how DRE-1254 looked
    "self-healing" while fully stalled.
    """
    try:
        gh_dispatch("workflow", "run", workflow, "--repo", REPO,
                    "-f", f"pr_number={pr_number}")
        return True
    except ReconcileWriteError as e:
        _write_failures.append(str(e))
        print(f"ERROR: {e}", file=sys.stderr)
        return False


def review_workflow() -> str:
    """The DISPATCHABLE critic stub's filename for this sweep's repo.

    Product repos name their qa-review stub qa-review.yml. bureau-pipeline
    itself can't: that filename IS the reusable definition (workflow_call
    only — `gh workflow run qa-review.yml` 422s there), so its stub is
    pr-review.yml (test_self_host_stubs.py). Every review dispatch in this
    sweep must resolve through here or the self-host repo's re-reviews and
    dependabot reviews (DRE-2047) silently never fire.
    """
    return "pr-review.yml" if REPO_SLUG == "bureau-pipeline" else "qa-review.yml"


def fix_workflow() -> str:
    """The DISPATCHABLE fix stub's filename for this sweep's repo.

    Same resolution as review_workflow(), same reason: product repos name
    their agent-fix stub agent-fix.yml, but in bureau-pipeline that filename
    IS the reusable definition (workflow_call only — `gh workflow run
    agent-fix.yml` 422'd every sweep, run 29198533233 / DRE-2056), so its
    stub is self-agent-fix.yml. Both the dispatches AND the busy-guard
    `run list` calls must resolve through here — runs only ever exist under
    the stub's filename, so a guard watching the reusable reads permanently
    idle.
    """
    return "self-agent-fix.yml" if REPO_SLUG == "bureau-pipeline" else "agent-fix.yml"


def build_workflow() -> str:
    """The BUILD stub's filename for this sweep's repo (DRE-4830).

    Same resolution as review_workflow()/fix_workflow(), same reason: in
    bureau-pipeline `agent-task.yml` IS the reusable definition (workflow_call
    only), so its runs exist under `self-agent-task.yml`. Nothing here
    DISPATCHES the build — the not-started branch fires a repository_dispatch, which
    the relay and `plan_run.fire` own — this is the name the `run list` below
    resolves, and a guard watching the reusable would read permanently idle.
    """
    return "self-agent-task.yml" if REPO_SLUG == "bureau-pipeline" else "agent-task.yml"


#: The hold a pull request gets when this repo has no fix agent to hand it to
#: (DRE-4378). An idempotency key like every other tag in this file: the notice
#: carries it beside the head sha, and `_worker_receipt_count` counts the pair.
FIX_AGENT_ABSENT_TAG = "fix-agent-absent"


def fix_agent_absent() -> bool:
    """Does this repo PROVABLY have no fix agent? Asked once per sweep.

    True ONLY when the repo's `.github/workflows` listing was read, parsed, and
    does not contain `fix_workflow()`. An unreadable, empty or unparseable
    listing proves nothing and answers False, so the caller dispatches and
    fails loudly exactly as it does today — the DRE-2525 line, in the one place
    the six dispatch sites now share.

    The listing itself is memoised for the pass (`_workflows_listing`), so a
    sweep over a repo with no stub pays one contents read for all five sites
    and the busy-guard, not one per pull request.
    """
    return workflow_on_default_branch(fix_workflow()) is False


def fix_agent_absent_hold(pr: dict) -> bool:
    """True when `pr` must NOT be dispatched because this repo has no fix agent.

    The one guard the six dispatch sites — the conflict sweep,
    `fix_approved_but_red`, `retry_dead_fix_runs`,
    `redispatch_standing_verdicts`, the answered-blocker restart and
    `redispatch_committed_not_pushed` (DRE-6352) — ask immediately before
    `gh workflow run`. Two lines at each site, one reading here: the seventh
    site somebody adds inherits it by asking the same question.

    On a provable absence: nothing is dispatched, nothing is recorded as a
    write failure, and the pull request gets the `fix-agent-absent` hold ONCE
    per (pull request, head sha) — the notice carries the tag and the sha, and
    `_worker_receipt_count` suppresses the repeat, so the fifteen-minute sweep
    says it one time and a new commit says it again. That receipt is the whole
    point: a sweep made silently green by a log line would hand this case to
    nobody (`verdict-left-behind` covers a verdict on an OLDER commit, which is
    a different fault).
    """
    if not fix_agent_absent():
        return False
    number = pr.get("number")
    sha = pr.get("headRefOid") or ""
    print(
        f"{FIX_AGENT_ABSENT_TAG}: {REPO} has no {fix_workflow()} on its "
        f"default branch, so PR #{number} cannot be handed to a fix agent — "
        "not dispatching, and not recording a write failure (DRE-4378)"
    )
    if not sha:
        # No head to bind the notice to, so no way to say it once. Say nothing
        # rather than say it every fifteen minutes — the failure this fixes.
        print(
            f"{FIX_AGENT_ABSENT_TAG}: PR #{number} came back with no head sha, "
            "so this sweep cannot say the hold once — leaving it to the next"
        )
        return True
    if _worker_receipt_count(pr, FIX_AGENT_ABSENT_TAG):
        return True  # this head has been reported already — idempotent forever
    _post_pr_note(number, pipeline_act.receipt("repo-has-no-fix-agent", (
        f"🛑 {FIX_AGENT_ABSENT_TAG} PR #{number} @{sha}: this repository has "
        f"no fix agent, so nothing automatic is coming for this pull request. "
        f"The reconcile sweep hands a held pull request to the fix agent, and "
        f"{REPO} carries no {fix_workflow()} on its default branch to hand it "
        "to — by design, not by accident. Nothing is broken and nothing is "
        "retrying: this pull request needs a person to take it from here. "
        "Said once per commit; a new commit says it again."
    )))
    return True


def gate_workflow() -> str:
    """The DISPATCHABLE merge-gate stub's filename for this sweep's repo.

    Third member of the review_workflow()/fix_workflow() family (DRE-2056):
    the In Review nudges dispatch merge-gate.yml, which in
    bureau-pipeline is the workflow_call-only reusable — the stub is
    self-merge-gate.yml.
    """
    return "self-merge-gate.yml" if REPO_SLUG == "bureau-pipeline" else "merge-gate.yml"


def card_repo_slug(description: str) -> str | None:
    stripped = re.sub(r"```.*?```", "", description or "", flags=re.DOTALL)
    m = re.search(r"^\*\*Repo:\*\*\s*([a-z0-9._/-]+)\s*$", stripped, re.MULTILINE | re.IGNORECASE)
    return m.group(1).lower().rsplit("/", 1)[-1] if m else None


def card_repo(card: dict) -> str | None:
    """A card's repo slug, LABEL-first (DRE-1879).

    The `repo:<slug>` label is the canonical repo signal — the `**Repo:**`
    description stamp is a deprecated relic that cards created the modern way no
    longer carry (DRE-1699/DRE-1697). The event-driven promotion gate matched ONLY
    the stamp, so a label-only card (e.g. DeltaSolv's DRE-1811, `repo:deltasolv`,
    no stamp) returned None and was silently skipped — its blocker went Done on a
    merge but it never promoted, stranding the chain until the operator did it by
    hand. Read the label first; fall back to the legacy stamp for old cards.
    """
    for lbl in (card.get("labels") or {}).get("nodes", []):
        name = (lbl.get("name") or "").lower()
        if name.startswith("repo:"):
            return name[len("repo:"):].rsplit("/", 1)[-1] or None
    return card_repo_slug(card.get("description") or "")


def age_minutes(iso: str, now: str | None = None) -> float:
    """Minutes since `iso`. `now` (an ISO string) makes the age testable
    without freezing the clock — every existing caller omits it."""
    then = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    at = (datetime.fromisoformat(now.replace("Z", "+00:00"))
          if now else datetime.now(UTC))
    return (at - then).total_seconds() / 60


# The nudge loop's lanes: the work-segment lanes that carry a stall window,
# derived from the contract rather than listed here (DRE-2726). A lane with a
# declared window is a lane the sweep owes a nudge; Done carries no window
# because there is nothing to nudge a finished card toward, and Planning is a
# planning-segment lane with its own rule in flag_stalled_planning(). The
# watchdog passes WATCHDOG_LANES instead to also see Planning.
SWEEP_STATES = tuple(
    name
    for name in lane_contract.flow_lanes()
    if name in STALE_MINUTES and lane_contract.lane(name)["segment"] == "work"
)

# Every lane a full sweep actually READS, declared once (DRE-2687). Four lane
# sets had grown up beside each other — the nudge loop's, the watchdog's,
# Planning's and now Intake's — and no single place answered "is this lane
# looked at by anything?". That question has a live cost: Intake was in none of
# them, so a card that entered it was examined by no mechanism, ever. This is
# the union, and tests/test_intake_no_age_out.py asserts it against the states
# the sweep really queries rather than against this tuple alone.
SWEPT_LANES = tuple(
    dict.fromkeys(SWEEP_STATES + WATCHDOG_LANES + PLANNING_LANE + INTAKE_LANE)
)

#: The lane the outage's FALLBACK card is created in (DRE-5292, DRE-7455): the
#: card `pipeline_notice` files when the console door cannot take the alert.
#: Created there, never moved there: Planning entry is what the relay
#: dispatches the planner on, and DRE-5273 — created in Planning, moved to
#: Triage one second later — got an Agent Plan run (36658173529) off that one
#: second. The relay dispatches from Triage only for an `agent:planner` card
#: (the DRE-3013 probe's reading of it), and this card wears no `agent:*` role.
FLEET_OUTAGE_LANE = "Triage"

# What the sweep's ONE paged board read covers (DRE-6576): every lane it acts
# on, and Triage, where the outage card used to sit. Since DRE-7455 the outage
# is a console alert and nothing reads Triage off this read any more; the
# lane stays in it until a card of its own takes it out, so this card does
# not also change the read every sweep suite pins. SWEPT_LANES stays what the
# sweep ACTS on, and the lane sets derived from it stay as they are: the limit
# recovery reads `active_cards(SWEPT_LANES)` and replans from Triage
# (`limit_recovery.REPLAN_FROM`), so handing it this read would start moving
# parked Triage cards to Planning.
#
# And the lanes the contract is retiring (DRE-6753), which `drain_retiring_lanes`
# empties into their replacements. The queue's old name is one for good — Linear
# keeps a team's only backlog-type status, so the state is never archived — and
# a drain with a read of its own would spend a Linear request on every repo's
# sweep, forever, for a lane that should be empty. In this read it costs none.
# Only the drain asks for these lanes, and `active_cards` filters to the lanes
# asked, so no other reader starts acting on a card in one.
RETIRING_LANES = tuple(
    lane["name"] for lane in lane_contract.lanes(status="retiring")
    if lane.get("replaced_by")
)
BOARD_READ_LANES = tuple(
    dict.fromkeys(SWEPT_LANES + (FLEET_OUTAGE_LANE,) + RETIRING_LANES)
)

# How the read door serves those lanes (Stage 2 #6a, DRE-5848). The work
# lanes, where this repo's own cards are, are one `scope=repo` read. Intake and
# Planning hold every repo's cards and the unlabeled ones — the Urgent fast
# path and the Planning watchdog read them on purpose — so they are one
# `scope=fleet` read: the whole team's cards in those lanes, which
# the console has stored since AB-2b and serves to steward repos once its
# `PIPELINE_READ_UNROUTED` is open. The pipeline keeps no list of which repos
# those are; the door's answer decides. A repo it declines that scope to reads
# the two lanes from Linear in the one paged read the sweep always made
# (`_fleet_or_linear`). Backlog is the promotion read's own lane.
DOOR_LINEAR_LANES = tuple(lane for lane in SWEPT_LANES if lane in INTAKE_LANE + PLANNING_LANE)
DOOR_WORK_LANES = tuple(lane for lane in SWEPT_LANES if lane not in DOOR_LINEAR_LANES)

# The queue, read under every name it carries and written under one (DRE-6743).
# `QUEUE_LANES` and `QUEUE_LANE` are `lane_contract`'s own (DRE-6741),
# re-exported and never defined here: every read of the queue tests membership
# in `QUEUE_LANES`, and every lane and receipt the sweep writes is
# `QUEUE_LANE`, which follows the planning exit — so the sweep moves to the new
# lane the day DRE-6742 flips the exit, with no edit to this file. A move OUT
# of the queue is guarded on every name (`QUEUE_FROM`), so a card waiting under
# either one leaves it.
QUEUE_FROM = ",".join(QUEUE_LANES)
# The state filter every Linear read of the queue carries, built off the
# contract so the query names each lane the queue may sit under.
QUEUE_STATE_FILTER = "state: {name: {in: %s}}" % json.dumps(list(QUEUE_LANES))

# The lanes a finished epic closes FROM, declared once and read by both close
# sites — the full sweep and the merge path's `--close-only` (DRE-6410). The
# work lanes the sweep has always closed from, and Backlog: an epic there is
# blocked on another epic, dropped there, or dragged, and one whose every child
# is closed with at least one Done is finished whichever it is (DRE-4819 sat
# there with six of six Done). NOT SWEPT_LANES, which is what the sweep READS:
# Intake, Planning and Green Light hold an epic whose plan is still being
# written, reviewed or approved — a re-plan may be about to add children — and
# Hand-work is a person's lane the sweep never puts an epic in. Green Light is
# not read at all, and Triage only as part of the one board read
# (BOARD_READ_LANES, DRE-6576): neither holds a finished epic by design, so
# neither is closed from.
EPIC_CLOSE_LANES = SWEEP_STATES + QUEUE_LANES

# The lanes `move_hand_built_to_review` reads a hand-built card OUT of
# (DRE-4356): every flow lane strictly upstream of the review lane that the
# sweep already reads. Derived from the contract's own order — the file lists
# the flow in flow order, so "upstream of In Review" is a slice of it, never a
# list written down here that a lane rename would leave pointing at nothing.
#
# Intersected with SWEPT_LANES, and that is the whole cost control. The board
# snapshot this pass looks a card up in is the one the sweep already paid for,
# so the move costs no Linear read at all; the two upstream lanes outside the
# union — Backlog and Green Light — are left alone rather than bought, and
# both are lanes a card sits in ON PURPOSE (a PARKED verdict, a question
# waiting on the CEO). Taking a card out of the CEO's own queue because a
# branch exists is not this card's business.
_FLOW = lane_contract.flow_lanes()
HAND_BUILT_REVIEW_LANES = tuple(
    name for name in _FLOW[: _FLOW.index(REVIEW_LANE)] if name in SWEPT_LANES
)

# The receipt that says this move happened, and the idempotency key that keeps
# it to one. Keyed on the CARD rather than on the pull request: agent-bureau's
# `lane_guard` returns an unpoliced card to Intake when it carries no routing
# verdict, and a hand-built card filed straight into Intake has none — so if
# the guard ever undoes this move, the sweep must say nothing rather than
# re-post every fifteen minutes. One move, one line, per card, for ever.
_HAND_BUILT_REVIEW_NOTE = (
    f"hand-built work with an open pull request — moved to {REVIEW_LANE}"
)
# The same receipt for a Red-Main Repair card (DRE-6228). It wears `automation`
# now, never `hand-built`, and its own key, so the line never calls a repair
# "hand-built work".
_REPAIR_REVIEW_NOTE = (
    f"repair work with an open pull request — moved to {REVIEW_LANE}"
)
REPAIR_BRANCH_PREFIX = "repair/"


def drain_retiring_lanes() -> None:
    """Move every card out of a lane the contract is retiring (DRE-2726).

    A retiring lane is one the pipeline no longer writes to. The board still
    has it — archiving a Linear state is a workspace change in another repo —
    so cards the PREVIOUS pipeline put there would sit forever with nothing
    coming for them. The contract names each retiring lane's replacement and
    this drains into it, every sweep, until the board catches up.

    Order matters and is the reason this exists at all: the code stops writing
    the lane first, the sweep drains it second, the board archives the state
    third, and the contract entry is deleted fourth. Archiving before the drain
    would fail every in-flight write instead.

    DRE-2818 finished DRE-2726's retirement: the operator confirmed the drain
    was done, Linear archived both states, and the two entries were deleted —
    a retiring entry whose state Linear already dropped is itself drift, and
    `board.retired_entry_is_deleted` fails on it. This function stayed as step
    two of the protocol, and DRE-6753 is its next use: the queue's old name
    retires into Queued. Linear keeps a team's only backlog-type status, so
    that state stays on the board and its entry stays with it — the drain
    moves any card that lands there, on every sweep, for as long as it does.
    So the read costs nothing of its own: the lane rides the sweep's one board
    read (RETIRING_LANES in BOARD_READ_LANES), and in `BUREAU_READ=on` the
    door serves it (`_door_retiring_cards`). With an empty retiring set it
    returns before it reads anything at all, and
    tests/test_lane_fold_in_review.py pins both that inertness and the drain
    against the real retiring entry.

    DRE-7129 is the third use: the old start lane retires into In Progress,
    the dispatch lane, so a card drained there is dispatched by the move, and
    one that is not started is re-fired by the start window (DRE-7108) unless
    its run is already in flight. EXCEPT AN EPIC: a move into the dispatch lane
    is the CEO's approval of an epic, and a drag must never stand in for it, so
    the drain leaves an epic where it is (`epic_todo_gate.is_epic_card`, over
    the title, the children and the comment bodies the board read carries) and
    `carry_epics_out_of_todo`, later in the same sweep, carries it by its own
    rule. A retirement into any other lane drains an epic like any card.

    Idempotent by construction — `cmd_advance` moves a card only while it is
    still in the lane named, so a second sweep finds nothing and a race between
    two repos' sweeps costs one no-op.
    """
    draining = {
        lane["name"]: lane
        for lane in lane_contract.lanes(status="retiring")
        if lane.get("replaced_by")
    }
    if not draining:
        # Still no Linear read for nothing — but one line, so the log tells
        # "ran and found nothing" from "never ran" (DRE-5519).
        print("drain: nothing to move — the lane contract names no retiring lane")
        return
    try:
        stranded = active_cards(tuple(draining))
    except BoardNotRead:
        raise  # skipped by its phase (Stage 2 item 34; an idle pass)
    except Exception as e:  # a read failure here must not kill the sweep
        raise ReconcileWriteError(f"drain: could not list retiring lanes: {e}") from e
    left: list[str] = []
    for card in stranded:
        ident = card["identifier"]
        was = card["state"]["name"]
        lane = draining.get(was)
        if lane is None:
            continue  # not a retiring lane: the state filter is the query's job
        to = lane["replaced_by"]
        if to == lane_contract.DISPATCH_LANE and epic_todo_gate.is_epic_card(
            card.get("title") or "",
            bool(((card.get("children") or {}).get("nodes")) or []),
            card_comment_bodies(card),
        ):
            left.append(ident)
            continue
        try:
            linear_ops.cmd_advance(ident, to, was)
            linear_ops.cmd_comment(
                ident,
                f"🧹 Reconcile: the '{was}' lane is being retired "
                f"({lane['retired_by']}) and nothing writes to it any more — "
                f"moved to '{to}', which is where the work now continues.",
            )
        except Exception as e:
            raise ReconcileWriteError(f"{ident} drain {was}->{to}: {e}") from e
    if left:
        print(f"drain: left {len(left)} epic(s) for the epic carry, which moves "
              f"them by approval: {', '.join(left)}")
    if len(stranded) > len(left):
        print(f"drain: moved {len(stranded) - len(left)} card(s) out of retiring lane(s)")
    elif not stranded:
        print("drain: nothing to move — 0 card(s) in the retiring lane(s) "
              f"{', '.join(draining)}")


# ONE board read per sweep (DRE-2929). Four callers ask active_cards() for
# four lane sets, SWEPT_LANES is already their union, and every one of them was
# its own paged query — so a fleet of four repos paid four board reads per
# sweep for the same rows. The read is of BOARD_READ_LANES, which adds Triage
# to that union (DRE-6576). None of them mutates the list it
# gets back, and the writes that DO happen mid-sweep are already read from the
# pre-write snapshot on purpose (flag_stranded's hold labels are the documented
# example: main() skips a card flagged this very sweep off the returned
# `flagged` set, never off a re-read). Reset at the top of every main() so a second sweep in one
# process — which is what a test run is — never inherits the first one's board.
_swept_cards: list[dict] | None = None

# ONE open-pull-request listing per sweep for the crashed-review region
# (DRE-3435), the board snapshot's GitHub-side twin. `recover_crashed_reviews`
# walks it per head and re-dispatches; `report_fleet_reviewer_outage` counts
# could-not-run outcomes across it — the same thirty pull requests, asked two
# questions. Filled and read ONLY through `_open_pr_listing()` below, and reset
# here for the same reason `_swept_cards` is: in production a sweep is a
# process, in a test run one process is hundreds of sweeps.
_pr_listing: list[dict] | None = None


# ONE read per pass for every active epic (DRE-3642), the board snapshot's
# per-epic twin. The board read carries every epic ALREADY — what it does not
# carry is the epic's children states, its relations and its history, so each
# consumer bought its own read per epic: one children read per active epic in
# `close_finished_epics` (9 on the 2026-09-12 board) and one relations read per
# epic with Backlog children in the epic gate (9 more). Both scale with the
# number of active epics, and that number is what grew. Filled and read ONLY
# through `epic_records()` below, and reset with the rest of the pass's state.
_epic_records: dict[str, dict] = {}

# WHY an epic is not in the record above, for the consumer that must say so.
# Deliberately NOT a record with no fields: "Linear did not answer for this
# epic" and "this epic has no children" are different facts, and an empty
# record renders them identically — which is how a fail-safe becomes a close
# (DRE-3148, DRE-1772). It doubles as the pass's "already asked" set, so one
# unreadable epic costs one read per pass rather than one per consumer.
_epic_record_gaps: dict[str, str] = {}

# The In Progress blocker epics the promotion gate has read this pass, each in
# `epic_cap.IN_MOTION_NODE`'s shape (DRE-6407), and why one could not be read.
# One single-issue read per distinct blocker per pass, filled and read ONLY
# through `_blocker_epic()`, and reset with the epic record.
_blocker_epics: dict[str, dict] = {}
_blocker_epic_gaps: dict[str, str] = {}

# A waiting epic's open blockers that are not In Progress epics, each read for
# its title and parent (DRE-7831), and why one could not be read. Filled and
# read ONLY through `_blocker_card()`, and reset with the blocker epics.
_blocker_cards: dict[str, dict] = {}
_blocker_card_gaps: dict[str, str] = {}

# What the strict epic gate released for each waiting epic it last cleared
# this pass (DRE-7831), blocker → how the return pass's receipt names it.
_waiting_releases: dict[str, dict[str, str]] = {}

# This repo's epics the promotion phase read in Backlog, less the ones it
# closed — the set `return_waiting_epics` is handed (DRE-6653) — and the epics
# this pass already returned to Planning, so the hook and the pass never move
# one twice. Both reset with the epic record.
_backlog_epics: set[str] = set()
_returned_epics: set[str] = set()

# The whole Queued read the promotion phase made this pass, kept for the
# proof-waiting late list (DRE-7965) — None when the lane was not read, which
# is not the same fact as a lane with nothing in it. Reset with the board.
_queued_cards: list[dict] | None = None

# The loops across the epic gate and the card gate the promotion pass found
# (DRE-3539) — what `cycles_line()` counts for the full sweep's summary.
# Replaced by each pass, reset with the sweep's board.
_cycles: list = []

# ── The read door's per-pass state (Stage 2 #6a) ────────────────────────────
# Which cards this pass decided on the DOOR's facts rather than Linear's. Every
# state write about one of them is from-lane-conditional (item 33), and every
# promotion that read one of them re-reads its whole predicate live first
# (items 32, 37). Empty in `off` and `shadow`: those modes decide on Linear's
# read, so nothing below changes for them — the rollback is byte-identical.
_door_sourced: set[str] = set()
# The WIP base came from the door: a promotion budgeted on it is a decision
# with a door input even when its candidates came from Linear (item 37).
_door_wip: list[bool] = [False]
# Set when the door said Linear is held (`linear-hold`): every read of the work
# lanes this pass raises BoardHeld, and its phase is skipped (item 34).
_door_hold: list[str] = []
# Set when the busy-thread read (`_door_busy_threads`) was told `linear-hold`
# (DRE-8907): the board it completes still serves, but the epic-thread read
# this pass is held off that answer instead of spending a second `/cards`
# request on the same held key.
_thread_hold: list[str] = []
# Intake and Planning (`DOOR_LINEAR_LANES`) when the work-lane read fell back
# to Linear's whole-board read, which carries them too (DRE-5848).
_linear_lane_cards: list[dict] | None = None
# The `scope=fleet` reads this pass, one per lane group — Intake and Planning
# today, and the old planner line's Green Light until DRE-8622 deleted its
# drain — each the door's answer or Linear's (`_fleet_or_linear`, DRE-5848).
# A group the door said `linear-hold` for is in `_fleet_hold` instead, and
# every ask of it this pass is skipped.
_fleet_lane_cards: dict[tuple[str, ...], list[dict]] = {}
_fleet_hold: dict[tuple[str, ...], str] = {}
# Set when this pass found the repo IDLE (`sweep_idle`): the repo-scoped phases
# — this repo's slice of the board, promotion, the hand-built move, the
# re-review watcher, the break-glass count — are skipped without a word (the
# one `idle:` line already said why). The FLEET-WIDE phases still run: the
# Urgent fast path, the Planning stall watchdog and the frozen-holds repair
# act on every repo's cards, and an idle sweep must not
# leave them to nobody (coordinator's decision, 2026-10-02 ~19:10 PT).
_idle_pass: list[str] = []
# The cards `recover_limit_deaths` wrote to this pass — a re-entry's moves and
# receipt, or a hand-off receipt (DRE-5841). The board snapshot still shows
# their old marker, so the Planning watchdog reads this set, not the thread.
_limit_recovered: set[str] = set()
# The cards `restart_dead_plan_runs` restarted a plan run for this pass
# (DRE-9492). The snapshot predates the restart's receipt, so the Planning
# watchdog reads this set, not the thread.
_plan_restarted: set[str] = set()

# How old an answer from the read door each Sweep decision can take, in
# seconds (DRE-8907), sent as `X-Bureau-Max-Age`. A quiet board is about 35 to
# 95 seconds old (DRE-8810), so a read that leads to a dispatch holds the
# board's 120; one that only feeds an alarm, a comment or a lane-conditional
# move can take longer and stay on the door while the store briefly lags.
# Relations keep `bureau_read.RELATIONS_MAX_AGE`, and the shadow comparison
# (`_shadow_board`) keeps `bureau_read.BOARD_MAX_AGE`.
DOOR_MAX_AGES: dict[str, int] = {
    # `_door_work_cards`: the WIP count, the nudges and the dispatches read it.
    "work-lanes": 120,
    # `_door_backlog_read`: the promotion candidates; each promotion still
    # re-reads its card live (`live_promotion_refusal`).
    "queue": 120,
    # `sweep_idle`: decides whether the pass runs at all.
    "idle-check": 120,
    # `_fleet_or_linear`: the Urgent fast path and the planning clocks; every
    # move from it is lane-conditional (`_door_guard`).
    "planning-intake": 300,
    # `_door_epic_threads`: the gated epics' threads, read for refusals and
    # receipts already posted.
    "epic-threads": 300,
    # `_door_retiring_cards`: the retiring lanes' drain; its moves are
    # lane-conditional.
    "retiring-lanes": 900,
    # `_unlanded_door_lanes`: the unlanded-work alarm only.
    "unlanded-lanes": 900,
    # `card_parked_for_human`: the last check before a fix agent is
    # dispatched (`bureau_read.DISPATCH_CARDS_MAX_AGE`'s bound).
    "parked-check": 60,
    # `_release_card`: read just before a label is removed.
    "release-card": 60,
    # `_blocker_card`: holds or releases a promotion.
    "blocker-card": 120,
    # `advance_unblocked_epics`: returns waiting epics to Planning.
    "epic-dependents": 120,
    # `_door_busy_threads`: the same bound as the work-lanes board whose
    # windows it completes.
    "busy-threads": 120,
    # `report_intake_blockers` (DRE-9308): the cards that could be blocked,
    # and the blockers' titles; it only ever posts a notice.
    "intake-blockers": 300,
    "intake-blocker-titles": 300,
    # `_redispatch_epic_start` (DRE-9308): the epic a missed activation is
    # dispatched for.
    "epic-start": 120,
}


def door_read_line(decision: str, max_age: int, *, read=None, error=None) -> str:
    """The one line a Sweep door read prints, printed (stdout) and returned:

        read-door: read decision=<d> verdict=<FRESH|UNKNOWN> age=<s|-> max-age=<s> reason=<r|->

    FRESH for `read` (a `bureau_read.DoorRead`), its age rounded to a whole
    second, or `-` when the door sent none; UNKNOWN for `error` (a
    `bureau_read.ReadUnknown`), with its reason. A contract (DRE-8907): the
    workflow's Sweep summary lifts every `^read-door` line, and the epic's
    proof cards read these."""
    if error is not None:
        verdict, age, reason = "UNKNOWN", "-", error.reason
    else:
        seconds = getattr(read, "age_seconds", None)
        verdict, reason = "FRESH", "-"
        age = "-" if seconds is None else str(int(round(seconds)))
    line = (f"read-door: read decision={decision} verdict={verdict} age={age} "
            f"max-age={max_age} reason={reason}")
    print(line, flush=True)
    return line


def _door_asked(decision: str, read, *args, **kwargs):
    """`read(*args, max_age=DOOR_MAX_AGES[decision], **kwargs)` — one door
    request — and its `door_read_line`, printed after the answer and before
    the caller falls back to anything. The ReadUnknown is re-raised for the
    caller to decide on. A read never sent to the door prints nothing: mode
    `off` and `shadow` (Linear is the source there), and a door already
    stopped for the run, whose `read-fallback:` line names that case."""
    max_age = DOOR_MAX_AGES[decision]
    sent = bureau_read.mode() == "on" and bureau_read.enabled()
    try:
        answer = read(*args, max_age=max_age, **kwargs)
    except bureau_read.ReadUnknown as e:
        if sent:
            door_read_line(decision, max_age, error=e)
        raise
    if sent:
        door_read_line(decision, max_age, read=answer)
    return answer


def _door_card(decision: str, identifier: str, **kwargs) -> dict | None:
    """`identifier`'s node off ONE door `/cards` read for `decision` in
    `BUREAU_READ=on` (DRE-8907) — the node a Linear `issue(id:)` read selects
    the same fields of. None in `off` and `shadow`, which ask nothing, and on
    any UNKNOWN: the caller then makes the Linear read it always made, so its
    fail-safe is where it was."""
    if bureau_read.mode() != "on":
        return None
    try:
        read = _door_asked(decision, bureau_read.cards, [identifier], relations=False,
                           **kwargs)
    except bureau_read.ReadUnknown:
        return None
    return read.nodes[0] if read.nodes else None


class BoardNotRead(Exception):
    """The board is not read this pass, and the phase that wanted it is
    skipped by `SweepSpend.phase`. Never an empty board: a phase that catches
    this must not carry on as if the lanes were empty."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class BoardHeld(BoardNotRead):
    """The door says Linear is held, and the work-lane board is not read this
    pass — not from the door (it could not say) and not from Linear (the same
    exhausted bucket). The phase it interrupts is skipped and says so in one
    line (`bureau_read.note_skip`)."""


class BoardIdle(BoardNotRead):
    """This repo has nothing in motion and nothing to promote (`sweep_idle`),
    so a repo-scoped phase is skipped. Silent: the pass's one `idle:` line
    said it."""


def reset_sweep_cards() -> None:
    """Drop the sweep's board snapshot — and with it the pass's comment cache
    in linear_ops (DRE-3236), the sweep's open-PR listing (DRE-3435), its epic
    records (DRE-3642), blocker epics (DRE-6407), blocker cards and what the
    strict gate released (DRE-7831) and waiting epics (DRE-6653), the loops
    the promotion pass found (DRE-3539), its workflows listing
    (DRE-4378), its in-flight build runs (DRE-4830), its Queued read
    (DRE-7965) and its plan runs (DRE-8815). Called once at the top of main()."""
    global _swept_cards, _pr_listing, _workflows_listing, _queued_cards
    global _build_runs, _build_runs_unreadable, _build_runs_listed, _linear_lane_cards
    global _plan_runs, _plan_runs_unreadable
    _swept_cards = None
    _queued_cards = None
    _linear_lane_cards = None
    _fleet_lane_cards.clear()
    _fleet_hold.clear()
    _door_sourced.clear()
    _door_wip[0] = False
    _door_hold.clear()
    _thread_hold.clear()
    _shadow_door.clear()
    _idle_pass.clear()
    _limit_recovered.clear()
    _plan_restarted.clear()
    _pr_listing = None
    _workflows_listing = None
    _build_runs = None
    _build_runs_unreadable = None
    _build_runs_listed = None
    _build_job_names.clear()
    _build_job_unreadable.clear()
    _plan_runs = None
    _plan_runs_unreadable = None
    _plan_job_names.clear()
    _epic_records.clear()
    _epic_record_gaps.clear()
    _blocker_epics.clear()
    _blocker_epic_gaps.clear()
    _blocker_cards.clear()
    _blocker_card_gaps.clear()
    _waiting_releases.clear()
    _backlog_epics.clear()
    _returned_epics.clear()
    _cycles.clear()
    _inverse_topup_refused.clear()
    linear_ops.reset_pass_cache()


def card_comment_bodies(card: dict) -> list[str]:
    """The card's comment bodies, oldest→newest, off the query that fetched it.

    The same list `linear_ops.comment_bodies` returns — same
    `linear_ops.COMMENT_WINDOW_GQL` window, the card's fifty NEWEST comments —
    for zero requests, because `active_cards` and `backlog_children` both
    select it inline. A card fetched by a query that did NOT select comments
    reads as having none, which is why nothing here falls back to a per-card
    fetch: a silent fallback would put back exactly the request this exists to
    remove (DRE-2929).

    The order comes from `linear_ops.window_nodes`, the one place the API's
    newest-first ordering is reversed (DRE-3250) — every caller below reads
    this list as "the card's recent history, newest last", and on a card past
    fifty comments the untouched window is the OLDEST fifty.
    """
    return [
        node.get("body") or ""
        for node in linear_ops.window_nodes(card.get("comments"))
    ]


def card_is_epic(card: dict, bodies: list[str] | None = None) -> bool:
    """Is this card an epic — the question the sweep must never promote a yes to.

    ONE helper answers it, `mid_epic.is_epic()` as DRE-3038 left it, the same
    one `routing_verdict.route()` asks. The sweep used to keep a second spelling
    — `if "agent:planner" in labels` — and that label is the one the RELAY
    REQUIRES before it will dispatch the planner at all, so every card that
    comes out of Planning wears it. Every one-off among them was therefore
    skipped as an epic and sat in Queued forever: the label it needed to get
    classified was the label that stopped it being built (DRE-3044, observed on
    DRE-3018 and DRE-3020 across every sweep from 2026-09-03 17:32 PT).

    So epic-ness is read off the SHAPE STAMP (DRE-2843) first, and off the two
    facts `validate_card.infer_agent_label` derives `agent:planner` FROM second
    — `[EPIC]` in the title, or any children at all. A card nothing has
    classified therefore keeps exactly the answer it had, including the
    invariant `mid_epic.subissue_refusal` rests on: give a card sub-issues and
    it stops being promoted.

    `bodies` is the card's comment bodies when the caller has already read them
    (they come free with the candidates query); absent, they are read off the
    card here.
    """
    kids = ((card.get("children") or {}).get("nodes")) or []
    return mid_epic.is_epic(
        card.get("title"),
        bool(kids),
        routing_verdict.shape_of(card_comment_bodies(card) if bodies is None else bodies),
    )


def carry_epics_out_of_todo() -> None:
    """Carry every epic found in the old start lane to its right lane (DRE-5347).

    The write layer refuses to put an epic in `epic_todo_gate.TODO` (DRE-5316),
    but a person can still drag one there — in Linear, or from the console's
    epic move menu — and nothing comes for it: the relay dispatches nothing for
    an epic there, and the promoter and the nudge loop skip epics. DRE-3621 sat
    there seventeen days. So every full sweep reads that lane's cards it has
    already fetched and, for each one `epic_todo_gate` calls an epic (never the
    planner-ownership label), writes In Progress when the lane before it says
    it was approved
    and Planning when it does not. A move to In Progress re-fires `plan.yml`'s
    activate route, the intended re-activation; a move to Planning starts the
    planner, the cost DRE-5316 accepts. Each lane is a literal, so the
    lane-writer check reads it.

    The refusal is posted through `epic_todo_gate.post_refusal`, once per card
    and move, and only after the write landed: it names the lane the card is
    now in. A write that fails is recorded and the next epic is still carried.

    Another repo's epic is left to that repo's sweep, which reads the same
    board; an epic with no `repo:` label is everybody's (`_another_repos_card`).

    A pass that finds no epic says so in one line (DRE-5519).
    """
    if epic_todo_gate.TODO is None:
        # The entry is deleted, and with it the lane: nothing can be in it.
        print("epic-not-todo: nothing to carry — the contract names no retiring start lane")
        return
    in_todo = 0
    epics = 0
    for card in active_cards((epic_todo_gate.TODO,)):
        # The lane this read says the card is in, asked again: every write
        # below is made on the strength of it, so it is never taken on trust.
        if (card.get("state") or {}).get("name") != epic_todo_gate.TODO:
            continue
        in_todo += 1
        if _another_repos_card(card):
            continue
        ident = card["identifier"]
        title = card.get("title") or ""
        kids = bool(((card.get("children") or {}).get("nodes")) or [])
        bodies = card_comment_bodies(card)
        if not epic_todo_gate.is_epic_card(title, kids, bodies):
            continue
        epics += 1
        before = epic_todo_gate.lane_before_todo(linear_ops, ident)
        try:
            # From-lane-conditional when the board came from the read door
            # (Stage 2 item 33): "found in Todo" was the door's reading, so the
            # move lands only on an epic still in Todo — never on one a person
            # carried out of it since. `{}` (unconditional) on Linear's read.
            if epic_todo_gate.approved(before):
                moved = linear_ops.cmd_state(ident, "In Progress", **_door_guard(card))
                carried = "In Progress"
            else:
                moved = linear_ops.cmd_state(ident, "Planning", **_door_guard(card))
                carried = "Planning"
        except Exception as e:  # noqa: BLE001 — one epic must not stop the rest
            _write_failures.append(
                f"epic-not-todo: carrying {ident} out of {epic_todo_gate.TODO}: {e}")
            print(f"ERROR: carry_epics_out_of_todo: {ident}: {e}", file=sys.stderr)
            continue
        if moved is False and _door_guard(card):
            print(f"epic-not-todo: {ident} is no longer in {epic_todo_gate.TODO} "
                  "as the door read it — "
                  "not carried, no refusal posted")
            continue
        print(f"epic-not-todo: {ident} found in {epic_todo_gate.TODO} "
              f"(before: {before}) — carried to {carried}")
        body = epic_todo_gate.refusal(
            ident, epic_todo_gate.TODO, title, kids, bodies, before, carried_to=carried
        )
        if body is not None:
            epic_todo_gate.post_refusal(linear_ops, ident, body)
    if not epics:
        print("epic-not-todo: nothing to carry — no epic among the "
              f"{in_todo} card(s) in {epic_todo_gate.TODO}")


#: The sweep's own paged board read: `_fetch_active_cards`' query, and the
#: stranded watchdog's (`_unrouted_watchdog_cards`).
_ACTIVE_CARDS_QUERY = """query($states: [String!]!, $after: String) {
           issues(first: 100, after: $after, filter: {
             team: {key: {eq: "DRE"}},
             state: {name: {in: $states}}
           }) { nodes {
             id identifier title description createdAt updatedAt priority
             state { name } labels { nodes { name } }
             children(first: 1) { nodes { id } }
             %s
           } pageInfo { hasNextPage endCursor } } }""" % linear_ops.COMMENT_WINDOW_GQL


def _fetch_active_cards(states: tuple[str, ...]) -> list[dict]:
    """The paged board read itself, for a lane outside the sweep's door groups
    and nothing else (DRE-9308): `active_cards` calls it for a lane outside
    `BOARD_READ_LANES` in every mode (Green Light), and for one outside
    `SWEPT_LANES` in `on` (Triage) — lanes the door is never asked for. The
    sweep's other board reads of Linear are `_linear_board`'s.

    `linear_ops.COMMENT_WINDOW_GQL` is inline —
    the shape backlog_children already uses — so every reader downstream gets
    the bodies with the card instead of buying them one request at a time
    (DRE-2929).

    `children(first: 1)` is selected for the same reason `backlog_children`
    selects it (DRE-3044): `repo_epics()` and `flag_stranded()` read epic-ness
    off these cards through `card_is_epic`, the gate asks whether a card has ANY
    children, and reading a field the query never fetched would report "no
    children" for every epic on the board.

    The comment window is `linear_ops.COMMENT_WINDOW_GQL` — the ONE definition,
    so the direction is not re-decided here (DRE-3250) — and every card's
    window is handed to the pass's read cache (DRE-3236): a reader downstream
    that takes an identifier — a receipt count, a clock, an epic's thread with
    its authors — is then served from this read instead of buying the same
    comments again, one request per card."""
    cards = linear_ops.gql_paged(_ACTIVE_CARDS_QUERY, {"states": list(states)})
    for card in cards:
        linear_ops.remember_comments(card.get("identifier"), card.get("comments"))
    return cards


def _linear_board(lanes) -> list[dict]:
    """Every card in `lanes`, the whole team's, from Linear through the read
    door's copy (`door_reads.linear_board`, DRE-9308): the sweep's board read
    in `off` and `shadow`, and the one its door reads fall back to. Every
    card's window goes to the pass cache, as `_fetch_active_cards` hands its
    own (DRE-3236)."""
    cards = door_reads.linear_board(list(lanes), lops=linear_ops)
    for card in cards:
        linear_ops.remember_comments(card.get("identifier"), card.get("comments"))
    return cards


def active_cards(states: tuple[str, ...] = SWEEP_STATES) -> list[dict]:
    """EVERY card in `states`, not the first page of them (DRE-2681).

    This list is the sweep's whole world: the nudge loop, the WIP count that
    budgets promotion, and the stranded-card watchdog all read it. A single
    unpaginated page silently truncated every one of them at 100 rows.

    Served from ONE read of BOARD_READ_LANES per sweep (DRE-2929, DRE-6576),
    filtered here to the lanes the caller asked for — so the answer is
    byte-identical to its own query's, and the sweep's Linear cost is a
    function of the lanes rather than of the cards in them. A caller asking
    for a lane OUTSIDE that read gets a real query: the read is what was read,
    and answering from it would be a confident empty. The retiring lanes are
    IN the read since DRE-6753, so drain_retiring_lanes is no longer that
    caller.

    THE READ DOOR (Stage 2 #6a, DRE-5848). In `BUREAU_READ=on` the work lanes
    come from the console's door at `scope=repo`, and Intake/Planning
    (`DOOR_LINEAR_LANES`) from its `scope=fleet` read; a door that cannot give
    the whole answer falls back to exactly the one Linear read above, and a
    door that declines the fleet scope to this repo to the one Linear read of
    those two lanes (`_fleet_or_linear`). In `shadow` the door is read FIRST
    and compared, and Linear's answer is the one used. In `off` (the default)
    nothing changes. The retiring lanes, which neither of the door's groups
    carries, are a read of their own (`_door_retiring_cards`).
    """
    global _swept_cards
    wanted = set(states)
    if not wanted <= set(BOARD_READ_LANES):
        return _fetch_active_cards(states)
    if bureau_read.mode() != "on":
        if _swept_cards is None:
            if bureau_read.mode() == "shadow":
                _shadow_board()
            _swept_cards = _linear_board(BOARD_READ_LANES)
            if bureau_read.mode() == "shadow":
                _shadow_compare_board(_swept_cards)
        return [card for card in _swept_cards if card["state"]["name"] in wanted]
    if wanted and wanted <= set(RETIRING_LANES):
        return [c for c in _door_retiring_cards() if c["state"]["name"] in wanted]
    if not wanted <= set(SWEPT_LANES):
        # The door serves DOOR_WORK_LANES and DOOR_LINEAR_LANES, and neither
        # holds the outage lane: a real query, never a confident empty.
        return _fetch_active_cards(states)
    out: list[dict] = []
    work = wanted & set(DOOR_WORK_LANES)
    if work:
        out += [c for c in _door_work_cards() if c["state"]["name"] in work]
    lin = wanted & set(DOOR_LINEAR_LANES)
    if lin:
        out += [c for c in _linear_lanes() if c["state"]["name"] in lin]
    return out


def board_read_cards() -> list[dict] | None:
    """The pass's board read as an earlier phase already read it, or None when
    no phase has — never a read of its own (DRE-9273).

    For a reader that only looks again at what the pass already holds: the
    two watchdogs' lifts re-check a standing notice on a card in this read,
    off its comment window, and leave every other card alone, so a pass adds
    no Linear request for them."""
    return _swept_cards


def _door_work_cards() -> list[dict]:
    """The work lanes, from the door — or, when it cannot answer, from the one
    Linear board read the sweep has always made, of BOARD_READ_LANES. Raises
    BoardHeld when the door says Linear is held (no Linear fallback, item 34)."""
    global _swept_cards, _linear_lane_cards
    if _door_hold:
        raise BoardHeld(_door_hold[0])
    if _swept_cards is not None:
        return _swept_cards
    try:
        read = _door_asked("work-lanes", bureau_read.board, DOOR_WORK_LANES, scope="repo")
    except bureau_read.ReadUnknown as e:
        if e.skip:
            _door_hold.append(e.reason)
            raise BoardHeld(e.reason) from e
        print(f"read-door: board unknown ({e}) — read from Linear this pass")
        _swept_cards = _linear_board(BOARD_READ_LANES)
        if _linear_lane_cards is None and DOOR_LINEAR_LANES not in _fleet_lane_cards:
            _linear_lane_cards = [c for c in _swept_cards
                                  if c["state"]["name"] in DOOR_LINEAR_LANES]
        return _swept_cards
    _swept_cards = list(read.nodes)
    for card in _swept_cards:
        _door_sourced.add(card["identifier"])
        linear_ops.remember_comments(card.get("identifier"), card.get("comments"))
    _door_wip[0] = True
    _door_busy_threads(_swept_cards)
    return _swept_cards


def _door_busy_threads(cards: list[dict]) -> None:
    """Put the WHOLE thread of every card in `cards` whose comment window is
    partial in the pass cache from the door (DRE-8907), so a card past fifty
    comments costs no Linear thread read when a later phase asks for its
    comments. `_door_epic_threads`' rules: one `/cards?comments=all` read;
    `thread-incomplete` naming some leaves those to Linear and asks the door
    once more for the rest, at most two door reads a pass; any other UNKNOWN
    leaves every one to Linear, read as today when a reader asks. A
    `linear-hold` here skips nothing — the board read it completes already
    served — and the threads are Linear's, as they were; it is kept in
    `_thread_hold`, so `_door_epic_threads` skips its phase this pass with no
    second `/cards` request on the held key."""
    ask = sorted({c["identifier"] for c in cards
                  if c.get("identifier") and linear_ops.window_is_partial(c.get("comments"))})
    for attempt in (1, 2):
        if not ask or not bureau_read.enabled():
            return
        try:
            read = _door_asked("busy-threads", bureau_read.cards, ask,
                               comments="all", relations=False)
        except bureau_read.ReadUnknown as e:
            if e.skip:
                _thread_hold.append(e.reason)
                return
            named = set(_IDENTIFIER.findall(e.detail)) & set(ask)
            if e.reason != "thread-incomplete" or not named or attempt == 2:
                return
            ask = [ident for ident in ask if ident not in named]
            continue
        for node in read.nodes:
            linear_ops.remember_comments(node.get("identifier"), node.get("comments"))
        return


def _linear_lanes() -> list[dict]:
    """Intake and Planning in `BUREAU_READ=on` (DRE-5848): off the door's
    `scope=fleet` read, or — when the door declines that scope to this repo —
    the one Linear read of the two lanes (`_fleet_or_linear`). When the
    work-lane read already fell back to Linear's whole board, which carries
    both lanes, they are taken from it and nothing more is asked."""
    if _linear_lane_cards is not None:
        return _linear_lane_cards
    return _fleet_or_linear(DOOR_LINEAR_LANES, "Intake/Planning")


def _fleet_or_linear(lanes: tuple[str, ...], label: str) -> list[dict]:
    """Every card in `lanes`, the whole team's: the door's `scope=fleet` read
    in `BUREAU_READ=on`, else the one paged Linear read of them (DRE-5848).

    Asked at most once per lane group per pass, and cached for it the way the
    work lanes are. A served card is door-sourced — every lane move decided on
    it is from-lane-conditional (item 33) — and its comment window goes to the
    pass cache, exactly like a work-lane card.

    Which repos the door serves the fleet to is the console's to say
    (`PIPELINE_FLEET_REPOS`, and `PIPELINE_READ_UNROUTED` open); no list of
    them is kept here. A declined scope — UNKNOWN for any reason but
    `linear-hold`, or a 401/403/404 the client reads as `refused` or
    `not-found` — sends this read to Linear with one line naming the reason,
    and leaves the door in use for every other read. `linear-hold` raises
    BoardHeld for this group (no Linear fallback, item 34). A door that
    stopped answering — on this read or earlier in the run — sends it to
    Linear as every read is sent, under the line that stop already printed.
    `off` and `shadow` make no fleet read: the Linear read they always made,
    through `active_cards` as it always was — the seam the sweep's own tests
    stand in for, so `off` stays byte-identical.
    """
    if bureau_read.mode() != "on":
        return active_cards(lanes)
    if lanes in _fleet_lane_cards:
        return _fleet_lane_cards[lanes]
    if lanes in _fleet_hold:
        raise BoardHeld(_fleet_hold[lanes])
    cards = None
    if bureau_read.enabled():
        try:
            read = _door_asked("planning-intake", bureau_read.board, lanes, scope="fleet")
        except bureau_read.ReadUnknown as e:
            if e.skip:
                _fleet_hold[lanes] = e.reason
                raise BoardHeld(e.reason) from e
            if e.unavailable:
                print(f"read-door: board unknown ({e}) — read from Linear this pass")
            else:
                print(f"read-door: {label} read from Linear this pass — the door does "
                      f"not serve scope=fleet to this repo ({e.reason})")
        else:
            cards = list(read.nodes)
            for card in cards:
                _door_sourced.add(card["identifier"])
                linear_ops.remember_comments(card.get("identifier"), card.get("comments"))
    else:
        # A stopped door is never asked, so the client cannot name this
        # Linear read: it is named here (DRE-8796).
        bureau_read.note_fallback("board", bureau_read.disabled_reason() or "unavailable")
    if cards is None:
        cards = _linear_board(lanes)
    _fleet_lane_cards[lanes] = cards
    return cards


def _door_retiring_cards() -> list[dict]:
    """The retiring lanes in `BUREAU_READ=on` (DRE-6753), with no Linear
    request of their own: the door's `scope=fleet` read, every repo's card —
    or, when the door declines that scope to this repo, its `scope=repo` read,
    this repo's own. A card in one that no repo owns is then drained by the
    next sweep that reads Linear's board, whose one read carries these lanes.

    Asked once per pass and cached with the fleet groups. A door that cannot
    answer at all sends the read to Linear, as every read is sent; a
    `linear-hold` raises BoardHeld and the drain skips this pass (item 34).
    """
    if RETIRING_LANES in _fleet_lane_cards:
        return _fleet_lane_cards[RETIRING_LANES]
    cards = None
    stopped = None
    for scope in ("fleet", "repo"):
        if not bureau_read.enabled():
            stopped = bureau_read.disabled_reason() or "unavailable"
            break
        try:
            read = _door_asked("retiring-lanes", bureau_read.board, RETIRING_LANES,
                               scope=scope)
        except bureau_read.ReadUnknown as e:
            if e.skip:
                raise BoardHeld(e.reason) from e
            if e.unavailable or scope == "repo":
                print(f"read-door: board unknown ({e}) — read from Linear this pass")
                break
            print("read-door: the retiring lanes read at scope=repo this pass — the "
                  f"door does not serve scope=fleet to this repo ({e.reason})")
            continue
        cards = list(read.nodes)
        for card in cards:
            _door_sourced.add(card["identifier"])
            linear_ops.remember_comments(card.get("identifier"), card.get("comments"))
        break
    if cards is None:
        if _door_hold:
            raise BoardHeld(_door_hold[0])
        if stopped is not None:
            # A stopped door is never asked, so the client cannot name this
            # Linear read: it is named here, once it is sure to be made
            # (DRE-8796) — a held bucket above is a skip, not a fallback.
            bureau_read.note_fallback("board", stopped)
        cards = _linear_board(RETIRING_LANES)
    _fleet_lane_cards[RETIRING_LANES] = cards
    return cards


# ── The shadow comparison (Stage 2 item 36) ─────────────────────────────────
# In `shadow` the door is read FIRST and Linear second, so the door is never
# the newer of the two and a lane move between the reads classes as
# `door-older` (explained). Only THIS repo's cards are compared: the door
# answers for this repo's tenant, Linear's board read is the whole team's, and
# a card with no `repo:` label is not stored at all in phase 1 (design D1).
_shadow_door: dict[str, object] = {}


def _shadow_board() -> None:
    try:
        _shadow_door["board"] = bureau_read.board(
            DOOR_WORK_LANES, scope="repo", max_age=bureau_read.BOARD_MAX_AGE)
    except bureau_read.ReadUnknown as e:
        _shadow_door["board"] = None
        print(f"read-door-diff: board door-unknown ({e.reason}) — nothing compared")


def _shadow_compare_board(linear_cards: list[dict]) -> None:
    read = _shadow_door.pop("board", None)
    if read is None:
        return
    mine = [c for c in linear_cards
            if c["state"]["name"] in DOOR_WORK_LANES and card_repo(c) == REPO_SLUG]
    door = [c for c in read.nodes if card_repo(c) == REPO_SLUG]
    bureau_read.report_diffs(
        "board", bureau_read.compare(door, mine, door_as_of=read.as_of),
        len({c["identifier"] for c in door} | {c["identifier"] for c in mine}))


def _door_guard(card: dict | None, *, labels_absent: tuple = ()) -> dict:
    """The keywords that make a state write from-lane-conditional (item 33).

    `{}` for a card this pass decided on Linear's read — the call is then
    exactly the unconditional `cmd_state(ident, lane)` it always was, which is
    what keeps `off` and `shadow` byte-identical. For a card decided on the
    door's facts: the lane it was read in, and the labels the decision read as
    absent."""
    ident = (card or {}).get("identifier")
    if not ident or ident not in _door_sourced:
        return {}
    lane = ((card or {}).get("state") or {}).get("name")
    return {"expect": (lane,), "labels_absent": tuple(labels_absent)}


def _door_lane_still(card: dict, *, labels_absent: tuple = ()) -> bool:
    """For a door-decided card, ONE live read before a write that comes in two
    halves (a label, then a lane): is it still in the lane, without the labels,
    the decision read? Always True for a card decided on Linear's read, with
    no request — a park's label must never land on a card the park will then
    refuse to move (it would leave `needs-human` on a card in review)."""
    guard = _door_guard(card, labels_absent=labels_absent)
    if not guard:
        return True
    ident = card["identifier"]
    live = linear_ops.get_issue(ident, fresh=True)
    lane = ((live.get("state") or {}).get("name")) or ""
    names = {(lbl.get("name") or "").lower()
             for lbl in ((live.get("labels") or {}).get("nodes") or [])}
    if lane != guard["expect"][0] or names & {lbl.lower() for lbl in labels_absent}:
        print(f"read-door: {ident} is in {lane!r} now, not {guard['expect'][0]!r} as "
              "the door's board read it — nothing written; the next sweep decides")
        return False
    return True


# Live-snapshot re-check for NO-ROUTE claims (DRE-2260). Fleet repos pin the
# reusable workflows to a release tag, so THIS checkout's routing snapshot
# (validate_card.VALID_SLUGS — the bundled repo-map.json, or its fallback
# literal) can predate a repo's onboarding: atlas's and deltasolv's v4 sweeps
# called live `portico` cards "not on the dispatch rail" and parked nine of
# them needs-human, which made fix_dispatch_blocked() skip them and silently
# disabled unstick_conflicts for the life of each card (DRE-2180 sat five
# hours on a conflicted PR mid-build). A pinned sweep cannot tell "not on the
# rail" from "onboarded after my pin", so before any NO-ROUTE claim about a
# labeled card, flag_stranded re-checks the slug against the CANONICAL
# snapshot: config/repo-map.json at bureau-pipeline@main, the published
# mirror of the relay's SSM map (public repo, raw read needs no scopes).
# ONE literal for one fact (DRE-2681): the Todo gate confirms an unknown
# `repo:` label against the same snapshot for the same reason, so the endpoint
# is defined once, in validate_card, and read here.
_CANONICAL_SNAPSHOT_ENDPOINT = validate_card.CANONICAL_SNAPSHOT_ENDPOINT


def live_rail_slugs() -> frozenset[str] | None:
    """The slug set of the canonical routing snapshot at bureau-pipeline@main,
    or None when it can't be read/parsed. The silent gh() is fine here — None
    is this caller's own fallback (defer the claim, per flag_stranded), and it
    must never collapse to an empty set, which would read as "flag everything".
    """
    raw = gh(
        "api", "-H", "Accept: application/vnd.github.raw+json",
        _CANONICAL_SNAPSHOT_ENDPOINT,
    )
    try:
        parsed = json.loads(raw) if raw else None
    except ValueError:
        parsed = None
    if not isinstance(parsed, dict) or not parsed:
        return None
    return frozenset(str(slug).lower() for slug in parsed)


def _watchdog_cards() -> list[dict]:
    """The cards `flag_stranded` walks: the start lanes and Hand-work, EVERY repo's.

    Off and shadow read those lanes from Linear, the whole team's, so this is
    `active_cards(WATCHDOG_LANES)` unchanged. With the door ON and serving, the
    work lanes hold only this repo's tenant, and the door stores no card
    without a `repo:` label (design D1) — so the NO-ROUTE class, which exists
    for exactly the cards no repo can pick up, would be fed by no sweep (the
    PR #687 critic's item 2). Then one paged Linear read of the two lanes adds
    the cards no repo can route: no label, or a slug off this sweep's map.
    Every decision about one of them is made on Linear's card alone; the door's
    cards and Linear's are never mixed in one decision. Cost: that one read per
    `on` pass, and only when the door served (a door that fell back already
    read the whole board from Linear). That read is `_unrouted_watchdog_cards`.
    """
    cards = active_cards(WATCHDOG_LANES)
    if bureau_read.mode() != "on" or not _door_wip[0]:
        return cards
    seen = {c["identifier"] for c in cards}
    return cards + [c for c in _unrouted_watchdog_cards() if c["identifier"] not in seen]


def _unrouted_watchdog_cards() -> list[dict]:
    """The cards in `WATCHDOG_LANES` no repo can route — no `repo:` label, or
    a slug off this sweep's map — read from Linear (DRE-9308).

    The door stores no card without a `repo:` label (design D1) and serves
    this repo's work lanes alone, so this read stays on Linear, under a name
    of its own, and never through `door_reads`: it is `_fetch_active_cards`'
    query over those lanes, every card's window handed to the pass cache."""
    cards = linear_ops.gql_paged(_ACTIVE_CARDS_QUERY, {"states": list(WATCHDOG_LANES)})
    for card in cards:
        linear_ops.remember_comments(card.get("identifier"), card.get("comments"))
    return [c for c in cards
            if (slug := card_repo(c)) is None or slug not in validate_card.VALID_SLUGS]


def _pt(iso: str) -> str:
    """An API timestamp as the Pacific time a person reads (DRE-5743)."""
    return dead_run.pacific(datetime.fromisoformat(iso.replace("Z", "+00:00")))


def _newest_receipt_at(nodes: list[dict], words: str) -> str | None:
    """When the newest comment carrying `words` was posted, or None."""
    for node in reversed(nodes):
        if words in (node.get("body") or ""):
            return node.get("createdAt") or None
    return None


def _no_run_reading(ident: str, nodes: list[dict], sent: str | None) -> tuple[str, str]:
    """Can "nothing has started" be trusted for this card? (DRE-5743)

    `(verdict, evidence)`: `stamp` — it can, and `evidence` is the sentence
    the stamp carries; `wait` — a build was sent less than a start window ago;
    `alive` — GitHub says the card's build is queued or running; `unknown` —
    Linear or GitHub was failing in the window, so a missing run receipt is
    not evidence of anything. `sent` is the newest re-send receipt's time.

    A build's FIRST act is a Linear write (agent-task's `Card → In Progress`
    posts the run receipt), so a Linear outage is exactly what makes a started
    build look like one that never started. On 2026-10-02 that is how four
    promoted cards were stamped needs-human — DRE-5595 a minute after its re-send.
    The questions are asked cheapest first: what this sweep's own Linear
    requests met, what the card's own thread records inside the lookback, and
    only then the one GitHub listing the nudge loop already shares.
    """
    if linear_ops._budget.get("refused_after") is not None:
        return "unknown", (
            "Linear refused this sweep's own requests for quota, and the same "
            "refusal keeps a build from recording that it started")
    for node in reversed(nodes):
        created = node.get("createdAt") or ""
        if not created or age_minutes(created) > WATCHDOG_LOOKBACK_MINUTES:
            continue
        body = node.get("body") or ""
        marker = dead_run.parse_limit_marker(body)
        if marker is not None and marker["kind"] == "linear":
            return "unknown", (
                f"a run on this card hit Linear's request limit (recorded "
                f"{_pt(created)}), so its writes to Linear were being refused")
        if _TODO_REDISPATCH_FAILED_NOTE in body:
            return "unknown", (
                f"GitHub refused the sweep's re-send at {_pt(created)}, so no "
                "build was sent for a receipt to come from")
    workflow = build_workflow()
    runs = _build_runs_recent()
    if runs is None:
        return "unknown", (
            f"run lookup: {workflow}'s runs could not be read from GitHub")
    candidates = [
        r for r in runs
        if r["status"] in IN_FLIGHT_STATUSES
        or (r["createdAt"] and age_minutes(r["createdAt"]) <= WATCHDOG_LOOKBACK_MINUTES)
    ]
    found = dedupe_dispatch.sibling_on_this_card(candidates, ident, _build_run_job_names)
    if found:
        run = found[0]
        named = f"{workflow} run {run['id']}"
        if run["status"] in IN_FLIGHT_STATUSES:
            return "alive", f"run lookup: {named} for this card is {run['status']}"
        ran_at, sent_at = _moment(run["createdAt"]), _moment(sent)
        if ran_at is not None and (sent_at is None or ran_at > sent_at):
            sent = run["createdAt"]
        if sent and age_minutes(sent) < START_WINDOW_MINUTES:
            return "wait", (
                f"last dispatch {_pt(sent)}, inside its {START_WINDOW_MINUTES}-"
                f"minute start window; run lookup: {named}")
        return "unknown", (
            f"run lookup: {named} for this card was created "
            f"{_pt(run['createdAt']) if run['createdAt'] else 'at an unknown time'}"
            f" and finished {run['conclusion'] or run['status']}, but no "
            "receipt from it reached the card — its write to Linear did not land")
    unread = [r["id"] for r in candidates if r["id"] in _build_job_unreadable]
    if unread:
        return "unknown", (
            f"run lookup: the jobs of {workflow} run(s) {', '.join(unread)} "
            "could not be read, so whether one is this card's is not known")
    last = f"last dispatch {_pt(sent)}" if sent else "last dispatch: none on record"
    return "stamp", (
        f"{last}; run lookup: {workflow} lists no run for this card in the "
        f"last {WATCHDOG_LOOKBACK_MINUTES} minutes ({len(candidates)} run(s) "
        "checked)")


# The age limit on a person's card in Hand-work, and the standing cards that
# never alarm (DRE-6409). Read on every call, so the file is the number.
HAND_WORK_AGE_CONFIG = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "config", "hand-work-age.json")


def placed_row(kind: str, group: str, ident: str) -> dict | None:
    """The row of `config/hold-placements.json` that places `group` of `kind`
    (DRE-9295), through `hold_placement.placement`, or None. None is said on
    stderr, and its writer writes `placed: unplaced` — never a guessed reason."""
    import hold_placement  # noqa: PLC0415 — it reads hold_waits, which imports this module

    try:
        row = hold_placement.placement(kind, group)
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(f"hold-placement: {ident} — the table could not be read ({e}), so "
              f"{kind} — {group} is written placed: unplaced", file=sys.stderr)
        return None
    if row is None:
        print(f"hold-placement: {ident} — no row in config/hold-placements.json places "
              f"{kind} — {group}, so it is written placed: unplaced", file=sys.stderr)
    return row


def _why(row: dict) -> str:
    """A row's `why` inside a `Kind:` line, whose own closing period ends it."""
    return row["why"].rstrip(".")


def placed_clause(group: str, ident: str) -> str:
    """` — placed: <bucket>, <who>: <why>` for a `hand-work-overdue` alarm's
    own group, its `Kind:` lead (DRE-9295)."""
    row = placed_row(hold_deadline.HAND_WORK_TAG, group, ident)
    if row is None:
        return " — placed: unplaced"
    return f" — placed: {row['bucket']}, {row['who']}: {_why(row)}"


def class_receipts(card: dict, *, author: str | None = None) -> list:
    """The card's `hyg-hand-step` class receipts in its window, read through
    `hold_waits.receipt_of` — an unreadable one as its `unreadable receipt`
    group. Given `author`, only the comments whose `user.id` is that author
    count (DRE-9293)."""
    import hold_waits  # noqa: PLC0415 — it imports hygiene_hand_step, which imports this module

    nodes = [n for n in linear_ops.window_nodes(card.get("comments"))
             if author is None or ((n or {}).get("user") or {}).get("id") == author]
    return [r for r in (hold_waits.receipt_of(n, card) for n in nodes)
            if r is not None and r.kind == hold_waits.HAND_STEP]


def step_clause(card: dict, *, author: str | None = None) -> str:
    """` — its step: <bucket>, <why>` off the group of the card's newest
    `hyg-hand-step` class receipt in its window (DRE-9295) — `author`'s
    newest, when given (DRE-9293). With none in view,
    ` — its step: not read` for a card that wears its class label or whose
    window is partial — its receipt may lie beyond the window — and ` — its
    step: not classed yet` only for a whole window and no class label."""
    import hold_waits  # noqa: PLC0415 — it imports hygiene_hand_step, which imports this module
    import hygiene_hand_step  # noqa: PLC0415 — it imports this module

    found = class_receipts(card, author=author)
    if not found:
        marks = {(lbl.get("name") or "").lower()
                 for lbl in (card.get("labels") or {}).get("nodes", [])}
        if (linear_ops.window_is_partial(card.get("comments"))
                or marks & {hygiene_hand_step.MACHINE_LABEL, hygiene_hand_step.PERSON_LABEL}):
            return " — its step: not read"
        return " — its step: not classed yet"
    newest = max(found, key=lambda r: r.at or datetime.min.replace(tzinfo=UTC))
    row = placed_row(hold_waits.HAND_STEP, newest.group, card["identifier"])
    return f" — its step: {row['bucket']}, {_why(row)}" if row else " — its step: unplaced"


def _hand_work_age(card: dict, reason: str, *, judged: list | None = None) -> str:
    """The tail `flag_stranded` appends to a Hand-work card's line, after
    posting the one `hand-work-overdue` alarm the card is owed (DRE-6409).

    The watchdog skips the RUN check on a person's card, rightly — no run is
    expected — and nothing kept time in its place: on 2026-10-09 one sweep
    printed `not a strand` for 18 cards and raised nothing. This is the clock,
    called only for a card IN Hand-work and only by its own repo's sweep.

    The clock is the ENTRY, never `updatedAt`, which moves on every comment:
    the newest `🧹 Auto-promoted <queue> → Hand-work:` receipt in the window
    (`promote_ready`'s, the mark `proof_dispatch._entered` reads), at no
    request; only without one, and only for a card that can alarm,
    `routing_verdict.lane_moves`' newest move into the lane, one request. An
    unreadable history judges nothing.

    In the card's order, first match wins: a standing card in
    `config/hand-work-age.json` and the CEO's own `hand-built` card never
    alarm — his pace is his own, and nothing is written to any queue of his;
    a `PROOF:` card alarms only when the proof dispatcher's own reading
    (`proof_run_state.reading` over the whole thread, `proof_dispatch.FREE`)
    says no run is in flight, read only once it is past the limit and not yet
    alarmed; an `operator-step` card, or one routed to the lane on a verdict
    whose actor is the operator (WORKBENCH carries no mark since DRE-6227),
    alarms past the limit. One comment per entry, for the operator: no label,
    no lane move, nothing in Green Light, and only a failed write counts
    against the sweep.

    `judged`, when given, gains one `(ident, entered, alarmed)` for a card
    this judges (DRE-7965): `entered` the entry's ISO time as read here, and
    `alarmed` the `createdAt` of the alarm newer than that entry — the one
    this call posts, at its time — or None. A card it could not judge, by an
    unreadable entry, an alarm it could not post, or a `PROOF:` card past the
    limit whose proof run could not be read, gains `(ident, None, None)`. The
    tail and the comments are the same either way.
    """
    with open(HAND_WORK_AGE_CONFIG, encoding="utf-8") as fh:
        rule = json.load(fh)
    limit = int(rule["hours"])
    ident, lane = card["identifier"], card["state"]["name"]

    def note(entered_at: str | None, alarmed_at: str | None) -> None:
        if judged is not None:
            judged.append((ident, entered_at, alarmed_at))

    nodes = linear_ops.window_nodes(card.get("comments"))
    at = lambda iso: datetime.fromisoformat(iso.replace("Z", "+00:00"))  # noqa: E731
    marks = {(lbl.get("name") or "").lower()
             for lbl in (card.get("labels") or {}).get("nodes", [])}
    # The receipt names `QUEUE_LANE` (DRE-6743), so a card promoted on either
    # side of the planning exit's flip carries one or the other.
    receipts = tuple(f"🧹 Auto-promoted {name} → {lane}:" for name in QUEUE_LANES)
    entered = next((n.get("createdAt") for n in reversed(nodes)
                    if (n.get("body") or "").lstrip().startswith(receipts)), None)
    exempt = ("a standing card" if ident in {s["card"] for s in rule["standing"]}
              else "the CEO's own hand-built card" if HAND_BUILT_LABEL.lower() in marks
              else "")
    if exempt:
        # A card that never alarms is told its age off the free receipt only:
        # a history read per card, every sweep, buys nothing but the number
        # (the real-board ceiling, tests/test_sweep_real_board.py).
        waited_for = f" {int(age_minutes(entered) // 60)}h" if entered else ""
        return f"; in Hand-work{waited_for} — never alarms ({exempt})"
    if not entered:
        into = [m["at"] for m in routing_verdict.lane_moves(ident) or ()
                if m.get("to") == lane and m.get("at")]
        entered = max(into, key=at) if into else None
    if not entered:
        note(None, None)
        return "; entry time could not be read — not judged"
    waited = age_minutes(entered)
    hours = int(waited // 60)
    proof = proof_and_demo.is_proof(card.get("title"))
    if not (proof or routing_verdict.OPERATOR_STEP_LABEL in marks or any(
            routing_verdict.actor(name) == "operator"
            and routing_verdict.destination(name) == lane
            for name in routing_verdict.verdicts_on(card_comment_bodies(card)))):
        return ""  # no person's card this rule knows — today's line, unjudged
    if waited < limit * 60:
        note(entered, None)
        due = dead_run.pacific(at(entered) + timedelta(hours=limit))
        return f"; in Hand-work {hours}h of {limit}, alarms at {due}"
    alarmed = [n["createdAt"] for n in nodes
               if (n.get("body") or "").lstrip().startswith("🚨 hand-work-overdue:")
               and n.get("createdAt") and at(n["createdAt"]) > at(entered)]
    if alarmed:
        note(entered, alarmed[-1])
        return f"; in Hand-work {hours}h, past {limit} — alarmed {_pt(alarmed[-1])}"
    if proof:
        import proof_dispatch  # noqa: PLC0415 — proof_dispatch imports this module
        import proof_run_state  # noqa: PLC0415
        try:
            comments, viewer = proof_dispatch.LinearReads().thread(ident)
            got = proof_run_state.reading(REPO, ident, comments, viewer,
                                          read=proof_dispatch.github_read)
        except Exception as e:  # noqa: BLE001 — an unread run is not a free one
            print(f"watchdog: {ident}'s proof run could not be read ({e})",
                  file=sys.stderr)
            got = SimpleNamespace(state="unknown", lines=[])
        if got.state not in proof_dispatch.FREE:
            why = "could not be read" if got.state == "unknown" else "is in flight"
            note(None if got.state == "unknown" else entered, None)
            return f"; in Hand-work {hours}h, past {limit} — no alarm: its proof run {why}"
        lead = hold_deadline.KIND_LEAD_PROOF_NOT_IN_FLIGHT
        kind = f"{lead} — {'; '.join(got.lines)}{placed_clause(lead, ident)}."
    else:
        lead = hold_deadline.kind_lead_operators_card(reason)
        kind = (f"{lead} — it entered Hand-work {_pt(entered)}, and no run is dispatched "
                f"for it{placed_clause(lead, ident)}{step_clause(card)}.")
    try:
        linear_ops.cmd_comment(ident, pipeline_act.receipt("hand-work-overdue", (
            f"🚨 hand-work-overdue: {ident} has waited in Hand-work {hours} hours, "
            f"past its {limit} — the operator's to look at.\nKind: {kind}"
        )))
    except Exception as e:  # noqa: BLE001 — recorded like every other failed write
        _write_failures.append(f"{ident} hand-work-overdue alarm: {e}")
        print(f"ERROR: hand-work-overdue alarm on {ident}: {e}", file=sys.stderr)
        note(None, None)
        return f"; in Hand-work {hours}h, past {limit} — the alarm could not be posted"
    posted = datetime.now(UTC)
    note(entered, posted.isoformat())
    return f"; in Hand-work {hours}h, past {limit} — alarmed {dead_run.pacific(posted)}"


#: The kind `_held_for_operator` names a hold on the CEO's press by (DRE-7741).
PRESS_HOLD_KIND = "CEO's-press hold"


def _held_for_operator(card: dict, *, press_only: bool = False) -> tuple[dict | None, str, str]:
    """`(clock, kind, note)` for one proof card outside Green Light, off
    its window.

    `clock` is the comment that makes the card held for the operator and
    `kind` names it — `cause hold`, `operator's-press hold`,
    `operator's-reading hold`, `review-cap-spent stamp` or `CEO's-press
    hold`; with no such comment `clock` is None and `note` says why ("" when
    the card carries no hold of any kind). With a clock, `note` is "" or, on
    a CEO's-press hold, `proof_dispatch.UNCHECKED_NOTE`. `press_only` reads
    the CEO's-press hold alone, for a card in a lane other than In Review.

    A `🔬 proof-waiting` hold is the operator's when its needs half — the text
    after ` — needs ` — OPENS `proof_cause_park.CAUSE_HOLD_OPENING` (DRE-6837's
    park), `proof_dispatch.OPERATOR_PRESS` (the dispatcher's `_waiting` over
    a `waiting for the operator's press` row, as it wrote one before
    DRE-7951 — since then that hold waits for a time and nothing else, and a
    standing one lifts itself 12 hours after its post), or any other of
    `proof_dispatch.OPERATOR_NEEDS` — the dispatcher's holds for an
    operator's reading once a dispatch or re-run budget is spent or a re-run
    answered nothing (DRE-7739). That tuple is the dispatcher's own
    vocabulary, read here and never copied. Only the opening is read: the
    dispatcher joins several events with `; ` in the record's row order, so a
    hold naming the operator's press first is the operator's and one naming a
    dated event first is the event's. Any other hold is an event wait, and
    does not alarm on its own.

    The NEWEST operator's hold is the clock, and three things after it spend
    it: a `🔬 proof-observed`, a newer operator's hold (which is then the
    clock), and a `🔬 proof-run:` dispatch receipt (`proof_run_state.receipt`,
    the re-run an amended record earned). A newer EVENT hold spends nothing —
    in DRE-6694's shape the dispatcher posts it after the cause hold for the
    record's other rows, and the operator's question still stands. A standing
    `review-cap-spent` stamp (`hold.reason_of`, DRE-6841) holds too.

    A hold naming `proof_record.CEO_PRESS` anywhere on its line, as
    `proof_record.open_holds` reads it, is held for the operator too
    (DRE-7741): only his signed console answer discharges it, the return
    branch that waits for that answer reads Green Light only, and this card
    is not there. The NEWEST such hold is its clock, and the one thing that
    spends it is a comment after it that `spoken_thread.voices` reads as his
    signed answer — not a `🔬 proof-observed`, not a re-run, and not a
    thread that could not be read. When more than one stands, the newest is
    the clock. A console answer after it that the check could not RUN on
    (`spoken_thread.UNCHECKED`, DRE-4153) spends nothing either, and is the
    note, so the alarm says an answer came that could not be checked rather
    than that none came.
    """
    import proof_cause_park  # noqa: PLC0415 — the hold grammar, spelled once
    import proof_dispatch  # noqa: PLC0415 — proof_dispatch imports this module
    import proof_record  # noqa: PLC0415
    import proof_run_state  # noqa: PLC0415

    nodes = linear_ops.window_nodes(card.get("comments"))
    first = lambda n: (n.get("body") or "").strip().split("\n", 1)[0].strip()  # noqa: E731
    operator, spent, newest = None, "", None
    press, press_at = None, -1
    for at, node in enumerate(nodes):
        line = first(node)
        if line.startswith(proof_record.HOLD_MARK) and node.get("createdAt"):
            needs = line.partition(" — needs ")[2].strip()
            newest = needs
            if needs.startswith(proof_cause_park.CAUSE_HOLD_OPENING):
                operator, spent = (node, "cause hold"), ""
            elif needs.startswith(proof_dispatch.OPERATOR_PRESS):
                operator, spent = (node, "operator's-press hold"), ""
            elif needs.startswith(proof_dispatch.OPERATOR_NEEDS):
                operator, spent = (node, "operator's-reading hold"), ""
            elif proof_record.CEO_PRESS in line:
                press, press_at = node, at
        elif operator and line.startswith(proof_record.OBSERVED_MARK):
            spent = "a 🔬 proof-observed followed it"
        elif operator and proof_run_state.receipt(line) is not None:
            spent = "re-run dispatched after it"
    answered, unchecked = "", False
    if press is not None:
        try:
            voices = spoken_thread.voices(nodes, None, card=card["identifier"])
        except Exception as e:  # noqa: BLE001 — an unread answer discharges nothing
            print(f"held-proof: {card['identifier']}'s thread could not be read for "
                  f"his answer ({e}) — its CEO's-press hold stands", file=sys.stderr)
            voices = []
        after = [v.kind for v in voices[press_at + 1:]]
        if spoken_thread.CEO_VIA_CONSOLE in after:
            answered = "his signed answer followed it"
        unchecked = spoken_thread.UNCHECKED in after
    standing = [operator] if operator and not spent and not press_only else []
    if press is not None and not answered:
        standing.append((press, PRESS_HOLD_KIND))
    labels = (card.get("labels") or {}).get("nodes") or []
    bodies = [node.get("body") or "" for node in nodes]
    if not press_only and hold.reason_of(labels, bodies) == "review-cap-spent":
        stamp = hold.read_stamp(bodies)["line"]
        stamped = next((n for n in reversed(nodes) if first(n) == stamp), None)
        if stamped is not None and stamped.get("createdAt"):
            standing.append((stamped, "review-cap-spent stamp"))
    if standing:
        node, kind = max(standing, key=lambda held: held[0].get("createdAt") or "")
        return node, kind, (proof_dispatch.UNCHECKED_NOTE
                            if unchecked and kind == PRESS_HOLD_KIND else "")
    if operator and not press_only:
        return None, "", f"its {operator[1]} of {_pt(operator[0]['createdAt'])} is spent: {spent}"
    if press is not None:
        return None, "", f"its {PRESS_HOLD_KIND} of {_pt(press['createdAt'])} is spent: {answered}"
    if newest is None or press_only:
        return None, "", ""
    return None, "", f"its hold waits on an event ({newest}), not the operator"


#: The hold kind `_proof_wait_clock` reads, and its late list's tag (DRE-7965)
#: — the key `linear_ops` owns, aliased rather than restated.
PROOF_WAITING_TAG = linear_ops.PROOF_WAITING_TAG
#: The Hand-work clock's late list's tag (DRE-7965), as `hold_deadline` owns it.
HAND_WORK_OVERDUE_TAG = hold_deadline.HAND_WORK_TAG
#: The lanes the board read carries beyond `mine`'s (SWEEP_STATES) — Hand-work
#: — whose `PROOF:` cards `main` also hands `alarm_held_proofs` for its late
#: list, from the same snapshot, beside the Queued cards promotion read
#: (DRE-7965). Its 24-hour alarm keeps `mine`'s.
LATE_PROOF_LANES = tuple(lane for lane in WATCHDOG_LANES if lane not in SWEEP_STATES)
#: Who the window's comments are read as when no read named the key's own
#: user: `open_holds_at` takes the pipeline's note and a person's alike, so
#: only a comment with no Linear user — an integration's — discharges nothing.
_ANY_KEY = "a key that is no comment's author"


def _proof_open_holds(card: dict) -> list:
    """The card's open `🔬 proof-waiting` holds as `(first line, createdAt)`:
    `proof_record.open_holds_at` over `spoken_thread.voices`. The one read
    `_proof_wait_clock` and `waiting_proof_off_pr` share (DRE-8438).

    A window `linear_ops.window_is_partial` calls whole is read at no
    request. A partial one is never judged on its own: the whole thread is
    read once (the read `proof_dispatch.LinearReads.thread` makes, served
    from the pass's cache when a reader already paid for it). A thread that
    cannot be read raises `ReconcileReadError` — an unread thread is not an
    empty one."""
    import proof_record  # noqa: PLC0415 — the hold grammar, spelled once

    ident = card["identifier"]
    nodes, viewer = linear_ops.window_nodes(card.get("comments")), None
    if linear_ops.window_is_partial(card.get("comments")):
        try:
            nodes, viewer = linear_ops._thread_and_viewer(
                ident, "body", "user", "createdAt", whole=True)
        except Exception as e:  # noqa: BLE001 — an unread thread is not an empty one
            raise ReconcileReadError(
                f"{ident}'s whole thread could not be read ({e})") from e
    try:
        voices = spoken_thread.voices(nodes, viewer or _ANY_KEY, card=ident)
    except Exception as e:  # noqa: BLE001 — an unread thread is not an empty one
        raise ReconcileReadError(
            f"{ident}'s thread could not be read for its holds ({e})") from e
    return proof_record.open_holds_at(voices)


def _proof_wait_clock(card: dict, *, now: datetime | None = None
                      ) -> tuple[datetime | None, str, bool]:
    """`(clock, waits_on, read)` for a `PROOF:` card, on the card alone: the
    one reading `alarm_held_proofs` and `flag_stranded` share (DRE-7965).

    The holds are the card's open `🔬 proof-waiting` holds with their times,
    `proof_record.open_holds_at` over `spoken_thread.voices`. A hold qualifies
    unless it names `proof_record.CEO_PRESS` (his queue, never escalated
    here) or is time-only (`proof_record.time_only`) with its time still
    ahead of `now`; an operator's hold and an event wait both do. Its clock
    is its `createdAt` — for a time-only hold whose time has passed, the
    LATER of that and its time, because the dispatcher lifts such a hold
    itself on its next pass (`proof_dispatch._lift_or_hold`): it is late only
    when it still stands `due_hours` after its time. The card's clock is the
    EARLIEST qualifying clock, so a re-posted hold never resets it, and
    `waits_on` is that hold's first line, `proof_record._cut` to 120. With no
    qualifying hold `clock` is None.

    A window `linear_ops.window_is_partial` calls whole is read at no
    request. A partial one is never judged on its own: the whole thread is
    read once (the read `proof_dispatch.LinearReads.thread` makes, served
    from the pass's cache when a reader already paid for it), and a read that
    raises answers `read=False` — the card is unjudged, and the pass that
    asked is not complete. A hold whose time cannot be read is unjudged too:
    the others still give the clock, and `read` is False. Nothing reads the
    card's lane or its epic's state.
    """
    import proof_record  # noqa: PLC0415 — the hold grammar, spelled once

    now = now or datetime.now(UTC)
    try:
        holds = _proof_open_holds(card)
    except ReconcileReadError as e:
        print(f"held-proof: {e} — its {PROOF_WAITING_TAG} holds are not judged",
              file=sys.stderr)
        return None, "", False
    read, clocks = True, []
    for line, created in holds:
        if proof_record.CEO_PRESS in line:
            continue
        posted = _moment(created)
        if posted is None or posted.tzinfo is None:
            read = False
            continue
        until = proof_record.time_only(line)
        if until is not None and until > now:
            continue
        clocks.append((max(posted, until) if until is not None else posted, line))
    if not clocks:
        return None, "", read
    clock, line = min(clocks, key=lambda held: held[0])
    return clock, proof_record._cut(line, 120), read


def alarm_held_proofs(cards: list[dict], *, board_read: bool = True,
                      queued_read: bool = True) -> None:
    """A `PROOF:` card held In Review for the operator gets the Hand-work bound
    and the Hand-work receipt (DRE-6852).

    DRE-6837, DRE-6841 and DRE-6842 leave a stopped proof card in `In Review`
    for the operator — under a cause hold, a hold for the operator's press, or
    the sweep's `review-cap-spent` stamp on a proof record — and `In Review`
    had no clock: `WATCHDOG_LANES` does not hold it, and the review nudge reads
    pull requests, not holds. So a held proof card could wait with nobody told.

    `cards` is `main`'s `mine`, the board read's own cards: this repo's
    `In Review` cards whose title opens `PROOF:` are read, off the comment
    window that read carries — no request of its own. Which hold makes a card
    held, and which spends it, is `_held_for_operator`'s; the clock is that
    hold's own time, never the lane entry and never `updatedAt`. Past
    `config/hand-work-age.json`'s `hours` (read on every call, as
    `_hand_work_age` reads it) one `hand-work-overdue` comment is posted per
    hold, for the operator — an alarm newer than the hold is the once. The
    standing cards in that file and the CEO's own `HAND_BUILT_LABEL` card never
    alarm, for the Hand-work clock's reason. No label, no lane move, nothing in
    Green Light, and only a failed write counts against the sweep.

    A hold naming the CEO's press is read on a proof card in any lane `cards`
    carries but Green Light (DRE-7741): the return branch reads that lane
    only, so outside it the hold waits on an answer nobody will ask for.
    In Review it is one more kind of hold; in another lane it is the only
    one read, because the operator's holds are this pass's In Review alone.
    Its alarm names the card, the lane and the hold, and says what the
    operator can do: get his signed answer, or re-sort the hold. In Green
    Light nothing changes — the card is the return branch's, and this pass
    reads nothing of it.

    One `held-proof:` line per proof card with a hold, and `held-proof: nothing
    held` when no card is held for the operator.

    The late list (DRE-7965). That alarm is the chase, once per hold; what
    comes after it is `hold_deadline`'s `proof-waiting` due date. `main`
    hands this `mine` plus this repo's `LATE_PROOF_LANES` cards (Hand-work)
    off the same snapshot and its Queued cards off `promote_ready`'s read,
    and the alarm above reads only a card in `SWEEP_STATES`, the lanes
    `mine` carries, so it reaches what it always did. Every `PROOF:` card of this repo in `cards`, in any lane but Green
    Light, is judged on `_proof_wait_clock` — the earliest clock among its qualifying
    holds, operator's and event waits alike — and is late when
    `hold_deadline.phase` says so on that clock. A standing card and a
    hand-built card are never listed. After the loop `settle` is called once
    with the late ones: `complete` is false when any card was unjudged —
    `_proof_wait_clock` answered `read=False`, or judging the card raised
    (recorded in `_write_failures`, and the loop goes on) — or when
    `queued_read=False`: the pass's Queued read was skipped, so a late card
    there went unjudged. `board_read=False` — the board read held or idle —
    calls `settle` not at all.
    """
    import proof_dispatch  # noqa: PLC0415 — the return branch's lane
    import proof_record  # noqa: PLC0415 — the one cut a proof line is quoted by

    with open(HAND_WORK_AGE_CONFIG, encoding="utf-8") as fh:
        rule = json.load(fh)
    limit = int(rule["hours"])
    standing = {s["card"] for s in rule["standing"]}
    at = lambda iso: datetime.fromisoformat(iso.replace("Z", "+00:00"))  # noqa: E731
    any_held = False
    now = datetime.now(UTC)
    late: list[hold_deadline.LateHold] = []
    complete = queued_read
    for card in cards:
        lane = (card.get("state") or {}).get("name")
        if (card_repo(card) != REPO_SLUG
                or lane == proof_dispatch.RETURN_LANE
                or not proof_and_demo.is_proof(card.get("title"))):
            continue
        ident = card["identifier"]
        marks = {(lbl.get("name") or "").lower()
                 for lbl in (card.get("labels") or {}).get("nodes", [])}
        if ident not in standing and HAND_BUILT_LABEL.lower() not in marks:
            try:
                started, waits_on, read = _proof_wait_clock(card, now=now)
                complete = complete and read
                if (started is not None and hold_deadline.phase(
                        PROOF_WAITING_TAG, started, now) == hold_deadline.LATE):
                    late.append(hold_deadline.LateHold(ident, started, waits_on))
            except Exception as e:  # noqa: BLE001 — one unjudged card, never the pass
                complete = False
                _write_failures.append(f"{ident} {PROOF_WAITING_TAG} reading: {e}")
                print(f"ERROR: {PROOF_WAITING_TAG} reading of {ident}: {e}", file=sys.stderr)
        if lane not in SWEEP_STATES:
            continue  # read for the late list alone: the alarm keeps `mine`'s lanes
        clock, kind, note = _held_for_operator(card, press_only=lane != REVIEW_LANE)
        if clock is None:
            if note:
                print(f"held-proof: {ident} not held for the operator — {note}")
            continue
        any_held = True
        held_at = clock["createdAt"]
        hours = int(age_minutes(held_at) // 60)
        exempt = ("a standing card" if ident in standing
                  else "the CEO's own hand-built card" if HAND_BUILT_LABEL.lower() in marks
                  else "")
        if exempt:
            print(f"held-proof: {ident} held {lane} for the operator {hours}h — "
                  f"never alarms ({exempt})")
            continue
        said = f"(clock: its {kind} of {_pt(held_at)}{f'; {note}' if note else ''})"
        if age_minutes(held_at) < limit * 60:
            due = dead_run.pacific(at(held_at) + timedelta(hours=limit))
            print(f"held-proof: {ident} held {lane} for the operator {hours}h of "
                  f"{limit}, alarms at {due} {said}")
            continue
        nodes = linear_ops.window_nodes(card.get("comments"))
        alarmed = [n["createdAt"] for n in nodes
                   if (n.get("body") or "").lstrip().startswith("🚨 hand-work-overdue:")
                   and n.get("createdAt") and at(n["createdAt"]) > at(held_at)]
        past = f"held-proof: {ident} held {lane} for the operator {hours}h, past {limit}"
        if alarmed:
            print(f"{past} — alarmed {_pt(alarmed[-1])} {said}")
            continue
        quoted = proof_record._cut(
            (clock.get("body") or "").strip().split("\n", 1)[0].strip(), 120)
        lead = (hold_deadline.kind_lead_ceo_press(lane) if kind == PRESS_HOLD_KIND
                else hold_deadline.KIND_LEAD_PROOF_HELD)
        held_by = (f"{lead} — only his signed console answer "
                   f"lifts it, and the return branch reads {proof_dispatch.RETURN_LANE} "
                   f"only: get his answer, or re-sort the hold — {quoted}"
                   f"{f'; {note}' if note else ''}"
                   if kind == PRESS_HOLD_KIND
                   else f"{lead} — {quoted}")
        try:
            linear_ops.cmd_comment(ident, pipeline_act.receipt("hand-work-overdue", (
                f"🚨 hand-work-overdue: {ident} has waited {lane} for the operator "
                f"{hours} hours, past its {limit} — the operator's to look at.\n"
                f"Kind: {held_by}{placed_clause(lead, ident)}.")))
        except Exception as e:  # noqa: BLE001 — recorded like every other failed write
            _write_failures.append(f"{ident} hand-work-overdue alarm: {e}")
            print(f"ERROR: hand-work-overdue alarm on {ident}: {e}", file=sys.stderr)
            print(f"{past} — the alarm could not be posted {said}")
            continue
        print(f"{past} — alarmed {dead_run.pacific(datetime.now(UTC))} {said}")
    if not any_held:
        print("held-proof: nothing held")
    if board_read:
        hold_deadline.settle(PROOF_WAITING_TAG, REPO_SLUG, late, complete=complete, now=now)


def flag_stranded() -> set[str]:
    """DRE-1993 watchdog: flag active-lane cards with no evidence of work.

    Two strand classes, checked over WATCHDOG_LANES on every full sweep,
    plus Planning's own rule (flag_stalled_planning, called at the end —
    Planning is not one of these lanes since DRE-2736):
      (a) NO ROUTE — the card's repo slug is not in the routing snapshot
          (validate_card.VALID_SLUGS, mirroring the relay's map), so no
          dispatch can EVER start a run. Flagged after WATCHDOG_MINUTES,
          the same grace class (b) always had: a card is genuinely
          unroutable for a real interval between creation and the start
          gate's repair pass (validate_card infers a missing repo label and
          repairs it), and flagging on the first sweep RACES that repair —
          for a permanent consequence, since promote_ready() skips a held
          card forever (DRE-2736). Every repo's sweep checks this (an
          off-map card belongs to no sweep's `mine`); the once-ever gate
          makes whichever sweep gets there first the only one that speaks.
          Because fleet sweeps run PINNED checkouts whose snapshot can
          predate an onboarding (DRE-2260), a labeled slug is claimed
          unroutable only after the canonical @main snapshot confirms it:
          slug present
          there → stale pin, leave the card to a current sweep; snapshot
          unreadable → defer the claim to a later sweep. Only a label-less
          card — unroutable under ANY snapshot — needs no confirmation.
      (b) NO RUN — a dispatchable card of THIS sweep's repo with zero run
          receipts (the DRE-2032 🧠/⏳ proof-of-life comments; agent-task
          and plan both post them at run start) after WATCHDOG_MINUTES —
          or after a prior re-dispatch receipt, which resets updatedAt
          every cycle and would otherwise hide the strand forever, once
          that re-send is START_WINDOW_MINUTES old (DRE-5743). Before it
          stamps, `_no_run_reading` asks whether the missing receipt is
          evidence at all: a build GitHub lists as queued or running is
          not stranded, one sent inside its start window is not judged
          yet, and a reading Linear or GitHub was failing under is
          recorded UNKNOWN on the degraded ledger and holds nothing.
          Epics in these lanes are containers — no run ever targets them,
          so their receipt-less state is normal, not a strand. Epic-ness
          is the SHAPE (card_is_epic), never the planner-ownership label
          this used to test — that label is on every card out of
          Planning, one-offs included, and exempting those went blind on
          the work this watchdog is for (DRE-3044).

    Neither class applies to HAND-BUILT work (DRE-2524): a card labelled
    HAND_BUILT_LABEL is skipped outright, because no dispatched run is coming
    by design and routing is irrelevant when nothing is being routed. That
    label suppresses this watchdog and nothing else — the PR-level backstops
    further down key on the pull request, not on card labels.

    A card with ANY receipt started a run once (live or dead) and is never
    flagged by EITHER class: started-then-died is the dead-run requeue's
    case, and a stale-pinned sweep computes routable=False for a repo it
    has never heard of — parking a mid-build card would disable
    unstick_conflicts for its whole life (DRE-2260/DRE-2180, flagged 16s
    after a live ⏳ receipt).

    Flagging = one plain-English comment (🚨 + WATCHDOG_TAG) naming the
    reason — and, for the no-run class, the evidence it was read off: the
    last dispatch time and the run lookup's result (DRE-5743) — plus
    HOLD_LABEL and its `🔒 hold:` stamp, through `hold.apply` (DRE-6177), so
    the card says which of the two holds it is. A NO RUN card is not moved
    and never canceled: a false positive costs a label a human removes, the
    run itself is untouched, and once the hygiene agent's holds lane lands
    (DRE-6180) the stamp lifts on the first run receipt newer than it. A NO ROUTE card is a mechanical fix — a person corrects
    its `repo:` label, or the repo joins the rail — and not a decision, so
    after the stamp it is moved to Triage, the operator's queue, out of a
    start lane only (`cmd_advance`). A card the read door's board put in
    its lane is read live once before the first write (`_door_lane_still`):
    one that left the lane since gets no receipt, no label and no stamp.
    Fail loud beats fail silent (DRE-1979).

    Returns the identifiers flagged THIS sweep so the caller's nudge loop
    can skip them — their fetched labels predate the hold label.

    The late list (DRE-7965). `_hand_work_age`'s alarm is the chase, once
    per entry; what comes after it is `hold_deadline`'s `hand-work-overdue`
    due date. A card of this repo in Hand-work that `_hand_work_age` judges,
    that carries the alarm for its current entry (one newer than the entry,
    or the one posted on this pass), is late once its ENTRY — the clock as
    `_hand_work_age` reads it — is `due_hours` old. A `PROOF:` card that
    `_proof_wait_clock` gives a clock is left out, late or not: it is judged
    on the proof-waiting clock only, by `alarm_held_proofs`, so it is never
    listed twice. After the loop `settle` is called once with the late ones:
    `complete` is false when a card was not judged — an unreadable entry, an
    alarm that could not be posted, a `PROOF:` card past the limit whose
    proof run could not be read — or when `_proof_wait_clock` answered
    `read=False` or raised for a `PROOF:` card it asked about. A card `held`
    stands the sweep down for is skipped before it is judged, on purpose: it
    is already in a person's queue, so it is neither listed nor unjudged. An
    idle pass calls `settle` not at all, and a held board never reaches it
    (`BoardHeld`).
    """
    flagged: set[str] = set()
    live: frozenset[str] | None = None
    live_fetched = False  # one canonical-snapshot read per sweep, and only if needed
    judged: list[tuple[str, str | None, str | None]] = []
    hand_work: dict[str, dict] = {}
    for card in _watchdog_cards():
        ident, state = card["identifier"], card["state"]["name"]
        if state == "Planning":
            continue  # Planning has its own rule (DRE-2736) — never these two
        if held(card):
            continue  # already in a human's queue — never spam
        reason = hand_built_reason(card)
        if reason:
            # DRE-2524: neither class applies to work built by hand — no
            # dispatched run is coming and nothing is being routed. The line
            # names why, never a label the card may not carry (DRE-6424).
            # In Hand-work the card's own repo's sweep keeps time on it
            # instead, and the line says how long it has waited (DRE-6409).
            aged = ""
            if state == "Hand-work" and card_repo(card) == REPO_SLUG:
                hand_work[ident] = card
                aged = _hand_work_age(card, reason, judged=judged)
            print(
                f"watchdog: {ident} is {reason} — no "
                "dispatched run is expected, so a missing run receipt and an "
                f"off-rail repo are both normal here, not a strand{aged}"
            )
            continue
        if automation_card(card):
            continue  # filed by automation — no run is coming, and it is no person's (DRE-6225)
        slug = card_repo(card)
        routable = slug is not None and slug in validate_card.VALID_SLUGS
        if routable and slug != REPO_SLUG:
            continue  # that repo's own sweep runs the no-run check for its cards
        # The bodies come with the card (DRE-2929) — `active_cards` selects the
        # comment window inline, so this whole loop costs zero requests
        # however many cards the board holds. It used to be one Linear request
        # per card, per sweep, per repo, and on 2026-09-01 that plus its
        # siblings exhausted the workspace quota for seven hours.
        bodies = card_comment_bodies(card)
        if routable and card_is_epic(card, bodies):
            # An epic in these lanes carries no run — normal, not stranded.
            # Read off the SHAPE, never the planner-ownership label this used to
            # test (DRE-3044; `card_is_epic` documents why): the relay requires
            # that label before it will dispatch the planner, so every card out
            # of Planning wears it — one-offs included. Keying the exemption on
            # it went blind on exactly the cards promote_ready now promotes: a
            # one-off IS work with a run to wait for, so its missing receipt is
            # the DRE-1993 strand this watchdog exists to catch.
            continue
        # ONE age gate, both classes (DRE-2736), and it runs FIRST (DRE-2929).
        # It used to sit inside the routable branch, so NO ROUTE fired on the
        # first sweep that saw a card and raced the Todo gate's repair pass. A
        # prior redispatch receipt substitutes for the elapsed time on either
        # class: it resets updatedAt every cycle, so "dispatch fired, nothing
        # ran" is already the evidence the clock was there to gather — which is
        # why the gate reads the receipt and the receipt alone before any of
        # the checks below look at what the card says.
        redispatched = any(note in b for note in _TODO_REDISPATCH_NOTES for b in bodies)
        if not redispatched and age_minutes(card["updatedAt"]) < WATCHDOG_MINUTES:
            continue  # young — give the dispatch (and the gate's repair) time
        # …but never sooner than a full start window after the newest re-send
        # (DRE-5743): the receipt stands in for the elapsed time, not for the
        # re-sent build's own chance to start. Its own timestamp when the
        # board read carried one, else updatedAt — which the receipt bumped,
        # so it is never earlier than the re-send.
        nodes = linear_ops.window_nodes(card.get("comments"))
        sent = max(
            (at for at in (_newest_receipt_at(nodes, note) for note in _TODO_REDISPATCH_NOTES)
             if at),
            key=lambda at: _moment(at) or datetime.min.replace(tzinfo=UTC),
            default=None,
        ) if redispatched else None
        if redispatched and age_minutes(sent or card["updatedAt"]) < START_WINDOW_MINUTES:
            print(
                f"watchdog: {ident} was re-sent "
                f"{_pt(sent or card['updatedAt'])} — inside its "
                f"{START_WINDOW_MINUTES}-minute start window, not judged yet"
            )
            continue
        if routing_verdict.is_parked(bodies):
            # DRE-2724: a PARKED card is well-formed and sitting still ON
            # PURPOSE. Reporting the intended state as a defect costs the card
            # a hold label a human has to remove, and promote_ready() skips a
            # held card forever — so the alarm would make the deliberate
            # decision permanent by accident.
            print(
                f"watchdog: {ident} is routed PARKED — deliberately not built, "
                "so time spent sitting still is not a strand"
            )
            continue
        if any(WATCHDOG_TAG in b for b in bodies):
            continue  # flagged once already — idempotent forever
        if any(b.lstrip().startswith(_LIFE_PREFIXES) for b in bodies):
            continue  # a run DID start (either class) — the dead-run machinery owns it now
        if routable:
            # Is the missing receipt evidence at all? (DRE-5743) A build whose
            # write to Linear was refused looks exactly like one that never
            # started, and needs-human also stops the sweep re-sending it — so
            # an untrustworthy reading is recorded UNKNOWN and holds nothing.
            verdict, evidence = _no_run_reading(ident, nodes, sent)
            if verdict == "unknown":
                _degrade("flag_stranded", f"whether {ident}'s build started",
                         evidence, then="UNKNOWN recorded, nothing held")
                continue
            if verdict != "stamp":
                print(f"watchdog: {ident} not judged — {evidence}")
                continue
            # Says what was OBSERVED and nothing more (DRE-2524). The old text
            # offered three suspects — the Actions budget, the LLM quota, the
            # relay — with no evidence for any of them, so the reader had to
            # check all three. One cause or "I don't know"; this is the latter.
            # The evidence it was read off is named (DRE-5743), so a false
            # stamp is visible at a glance.
            reason = (
                f"no agent run has started. Observed: this card has sat in "
                f"{state} for {WATCHDOG_MINUTES}+ minutes with no run receipt "
                "on it — every agent posts one the moment it starts, so as far "
                "as this sweep can see, nothing has begun. Why it has not "
                "started is not known from here, so this card needs a human "
                f"to look. Evidence: {evidence}. "
                # The way back, for the person who reads it (DRE-6177): the
                # re-send is the one move that starts the run the stamp waits on.
                # Nothing lifts the hold by itself until the hygiene agent's
                # holds lane lands (DRE-6180), so today's re-send clears it.
                f"To re-send it, run `linear_ops.py unpark {ident}`, which "
                f"clears the hold for you, or remove the '{HOLD_LABEL}' label "
                f"and move the card out of {state} and back. Once the hygiene "
                "agent's holds lane is live (DRE-6172), a re-send needs no "
                "clearing: the hold lifts itself on the first run receipt "
                "newer than its stamp."
            )
            code, at = "stranded-no-run", "none"
        else:
            live_confirmed = ""
            if slug is not None:
                if not live_fetched:
                    live, live_fetched = live_rail_slugs(), True
                if live is None:
                    print(
                        f"watchdog: {ident} repo '{slug}' unknown to this "
                        "snapshot and the canonical snapshot is unreadable — "
                        "deferring the no-route claim to a later sweep"
                    )
                    continue  # can't tell dead route from stale pin — don't guess
                if slug in live:
                    print(
                        f"watchdog: {ident} repo '{slug}' onboarded after this "
                        "checkout's snapshot — left to a current sweep"
                    )
                    continue  # a stale pin, not a dead route (DRE-2260)
                live_confirmed = " and from the canonical snapshot at bureau-pipeline@main"
            snapshot = ", ".join(sorted(validate_card.VALID_SLUGS))
            reason = (
                f"repo '{slug or 'none — no repo label'}' isn't on the dispatch "
                "rail — no agent can ever pick this card up, so it must be "
                "hand-built (or the repo onboarded to the routing map first). "
                f"Absent from this sweep's routing snapshot [{snapshot}]"
                f"{live_confirmed}. Labeled '{HOLD_LABEL}' for a human. "
                # Both fixes, and who lifts the hold today (DRE-6177): the
                # holds lane's lift lands with DRE-6180 and DRE-6273.
                "This is a fix, not a decision: correct the card's `repo:` "
                "label to a slug on the rail, or add the repo to "
                "config/repo-map.json. Once the hygiene agent's holds lane is "
                "live (DRE-6172), the hold lifts itself on the next hygiene "
                "pass after that fix; until then, remove the "
                f"'{HOLD_LABEL}' label and move the card to Planning yourself."
            )
            # The qualifier records what the sweep read; the lift reads the
            # card's live `repo:` label (DRE-6173). A slug the stamp cannot
            # carry is no route either, and is stamped as none.
            code, at = "no-route", f"repo:{slug or 'none'}"
            try:
                hold.stamp_line(code, at, "reconcile.py")
            except ValueError:
                at = "repo:none"
            # A write in three parts — the receipt, the hold, the lane — so a
            # card the door's read put here is read live once first: one that
            # left its lane since gets none of them (item 33).
            if not _door_lane_still(card, labels_absent=(HOLD_LABEL, *routing_verdict.hand_marks())):
                continue
        linear_ops.cmd_comment(ident, pipeline_act.receipt(
            "card-stranded", f"🚨 {WATCHDOG_TAG}: {reason}"))
        hold.apply(ident, code, at, "reconcile.py")
        if not routable:
            # Triage, the operator's queue, and only out of the lanes this
            # watchdog walks for it — a hand-built card is skipped above, and
            # Planning has its own rule. The hygiene agent's Triage lane
            # leaves a stamped no-route card where this puts it (DRE-6190).
            try:
                linear_ops.cmd_advance(ident, "Triage", ",".join(lane_contract.START_LANES))
            except linear_ops.LinearError as e:
                _write_failures.append(f"{ident} no-route move to Triage: {e}")
                print(f"ERROR: watchdog: {ident} was not moved to Triage: {e}",
                      file=sys.stderr)
        flagged.add(ident)
        print(f"watchdog: {ident} in {state} flagged ({'no-run' if routable else 'no-route'})")
    if not _idle_pass:
        _settle_hand_work(judged, hand_work)
    return flagged | flag_stalled_planning()


def _settle_hand_work(judged: list[tuple[str, str | None, str | None]],
                      cards: dict[str, dict]) -> None:
    """`flag_stranded`'s one `hand-work-overdue` settle, off what
    `_hand_work_age` judged (DRE-7965; the rule is in `flag_stranded`'s
    docstring). `cards` maps each judged identifier to its card."""
    now = datetime.now(UTC)
    late: list[hold_deadline.LateHold] = []
    complete = True
    for ident, entered, alarmed in judged:
        started = _moment(entered)
        if started is None:
            complete = False
            continue
        if alarmed is None or hold_deadline.phase(
                HAND_WORK_OVERDUE_TAG, started, now) != hold_deadline.LATE:
            continue
        card = cards[ident]
        if proof_and_demo.is_proof(card.get("title")):
            try:
                proof_clock, _, read = _proof_wait_clock(card, now=now)
            except Exception as e:  # noqa: BLE001 — one unjudged card, never the pass
                complete = False
                _write_failures.append(f"{ident} {PROOF_WAITING_TAG} reading: {e}")
                print(f"ERROR: {PROOF_WAITING_TAG} reading of {ident}: {e}", file=sys.stderr)
                continue
            complete = complete and read
            if proof_clock is not None or not read:
                continue  # the proof-waiting clock's, or not judged
        late.append(hold_deadline.LateHold(
            ident, started, f"a person, in Hand-work — alarmed {_pt(alarmed)}"))
    hold_deadline.settle(HAND_WORK_OVERDUE_TAG, REPO_SLUG, late, complete=complete, now=now)


def _another_repos_card(card: dict) -> bool:
    """Does this card belong to a DIFFERENT repo's sweep? (DRE-2929)

    One reading, shared by Planning's two passes below, because they walk the
    same lane on the same board read and a filter spelled twice is a filter
    that drifts. It reads oddly on purpose: a card in Planning usually has no
    `repo:` label — assigning one is what Planning does — so filtering on "is
    this mine" would fire on nothing. It filters on the OTHER answer: a card
    whose slug is on the routing rail and is not this repo's belongs to that
    repo's sweep, which reads the same board and applies the same rule. An
    unlabelled card is nobody's in particular and stays everybody's.
    """
    slug = card_repo(card)
    return slug is not None and slug in validate_card.VALID_SLUGS and slug != REPO_SLUG


def flag_stalled_planning() -> set[str]:
    """DRE-2736 watchdog: ESCALATE cards stalled in Planning, on Planning's terms.

    Planning's occupants owe a CLASSIFICATION — the decision about what the
    card is and where it goes — and nothing else. Not a `repo:` label
    (assigning one is what Planning does, so the whole front path arrives
    without one), and not a run receipt (a planner-created child is a piece of
    work, not a container, so the no-run class's epic exemption never covered
    it — that was true when the exemption read a label and stays true now it
    reads the shape, DRE-3044). Judging Planning by those two rules is what
    made the watchdog flag every card on the new front path.

    So the only question asked here is the lane's own: has anything happened
    to this card in PLANNING_MINUTES? Every planner receipt, comment and state
    move bumps updatedAt, so the clock runs only on a card that is genuinely
    sitting still — the DRE-1978 shape, which sat in Planning for SEVEN DAYS
    with no planner run and which this rule must still catch. Removing
    Planning from the sweep instead of re-keying it would have given those
    seven days back.

    Same manners as flag_stranded: held and hand-built cards are skipped, the
    repo filter leaves another repo's card to that repo's own sweep, and the
    WATCHDOG_TAG comment left by an older sweep is still honoured as a
    once-ever marker.

    WHAT IT DOES WITH A STALLED CARD IS A MOVE (DRE-4124). It used to post one
    comment and add HOLD_LABEL — "no state move, no cancel" — and that label is
    a permanent freeze, because everything else skips a held card: this same
    watchdog on the next pass, promotion, limit recovery, and the console's
    operator runner. Planning is deliberately outside the nudge loop, so
    nothing else was watching either. Measured on 2026-09-16/17: twenty-three
    cards across the fleet carried `needs-human`, every one applied by the
    pipeline and none by a person, and thirteen were sitting here — the oldest
    for thirty-five days, looking like work in flight and asking nobody
    anything.

    The same defect was fixed one lane upstream by DRE-2687, and this is that
    remedy: `escalate_out_of_planning` posts the reason and moves the card. A
    card nobody can move belongs in the queue for the person who can. No
    label: `needs-human` goes back to meaning a person put it there.

    THAT QUEUE IS TRIAGE, NOT GREEN LIGHT (DRE-5286, epic DRE-5268). A card
    that stalled here has been read by no planner and no critic, so it carries
    no recommendation and is not a decision for the CEO; it is the operator's
    to send back through Planning. And an epic the plan route has handed to
    the second critic is not this rule's at all: it belongs to the re-review
    watcher (`rereview_watch.under_review`, DRE-5278), which asks for the
    missing review itself and parks the second silence. Putting such an epic
    in front of the CEO would be a plan the second critic never read reaching
    Green Light — the row DRE-5268 exists to forbid. So after the age gate an
    epic under review is skipped with one line naming its owner.

    That skip reads the card's thread WITH authorship (`comment_records`):
    the critic's records are a credential, and the board read's raw window
    carries the author's id but not the verdict on it. Inside a sweep the
    thread is served from that same board read, so the skip costs no
    per-card request. It is asked only of a card the watcher is handed —
    this repo's label, not an automation card, with children, the one
    predicate both read (`_watched_planning_epic`) — so a card the watcher is
    never shown, an unlabelled epic included, is never left to it.

    Everything else is handed over rather than re-read — the board read
    already carries the card and its comments, and a per-card read here is the
    cost DRE-2929 removed. The move itself is guarded live all the same.

    Idempotent by construction, the second reason a move beats a report: a
    parked card is no longer in Planning, so nothing needs to remember it.
    Returns the identifiers parked this sweep.

    THE STALL CLOCK ALONE MEASURES A CARD IN PLANNING (DRE-8618). The planner
    line's rule (DRE-5177) is gone with the cap it served: no card is skipped
    for waiting in a line, and none is parked for waiting too long in one. A
    card whose only recent comment is an old `waiting` receipt is parked by
    the clock exactly as a card with nothing on it would be. A held planner
    is not a strand either: DRE-8616's `check` keeps `hold_max_minutes` plus
    `wait_minutes` (the bound and its stagger) below the stall window, and
    the `held` receipt, when Linear accepts it, bumps the card's `updatedAt`
    (on a refused read none is posted, and the bound alone keeps the hold
    inside the window).

    THE REPO FILTER IS flag_stranded's, EXACTLY (DRE-2929), and the reason it
    reads oddly here is the reason it was missing: a card in Planning usually
    has no `repo:` label — assigning one is what Planning does — so filtering
    on "is this mine" would fire on nothing. It filters on the OTHER answer:
    a card whose slug is on the routing rail and is NOT this repo's belongs to
    that repo's sweep, which reads the same board and applies the same rule. An
    unlabelled card is nobody's in particular and stays everybody's, so the
    front path is untouched and the once-ever tag makes whichever sweep gets
    there first the only one that speaks. Without it, every repo's sweep paid a
    request for every Planning card on the whole board — including repos with
    no candidates at all — and the cutover (DRE-2728) put every new card
    through this lane, inflating the single most expensive term in the sweep's
    budget on the day it landed.

    A CARD WAITING ON A LIMIT DEATH IS THE RECOVERY'S (DRE-5841). A classify
    or plan death leaves its card here, and `recover_limit_deaths` brings it
    back once the marker's reset passes — five hours after the run when the
    run named none (DRE-5455). Measured by `updatedAt` alone, that card was
    parked two hours into its wait, and the park note (`🧹`, a receipt glyph)
    closed the marker, so the recovery never brought it back. So after the
    under-review skip, a card whose newest receipt is a limit marker is
    skipped with one line until the wait's end (`limit_wait_ends`). At or past
    it, the recovery has failed to bring it back, and it goes through the
    stall exit as it stands, under `limit_wait_overran_reason`. A marker whose
    age cannot be read is past its wait too: the age gate above has already
    found the card a window still, and posting the marker bumped `updatedAt`.

    The recovery runs among the backstops BEFORE `flag_stranded` on every
    pass, but this rule does NOT see what it wrote: `active_cards()` serves
    the one board snapshot, so a card the recovery re-entered or handed off
    a moment ago still reads its old marker and its old `updatedAt` here. A
    card in `_limit_recovered` — one the recovery wrote to this pass — is
    therefore skipped with one line, and the next pass reads its receipt.

    The same holds for a card `restart_dead_plan_runs` restarted a plan run
    for this pass (DRE-9492): right after the age gate, a card in
    `_plan_restarted` is skipped with one line. From the next pass on, the
    restart's receipt is the last thing that happened to the card, so the
    stall clock runs from it.
    """
    flagged: set[str] = set()
    for card in active_cards(PLANNING_LANE):
        ident, state = card["identifier"], card["state"]["name"]
        if state != "Planning":
            continue  # this rule speaks for one lane only
        if held(card):
            continue  # already in a human's queue — never spam
        reason = hand_built_reason(card)
        if reason:
            print(
                f"watchdog: {ident} is {reason} — the "
                "pipeline is not planning this card, so time spent in "
                "Planning is not a strand"
            )
            continue
        if _another_repos_card(card):
            continue  # that repo's own sweep applies this same rule to its cards
        # Off the card the board read already returned (DRE-2929): no per-card
        # request, however many cards Planning holds.
        bodies = card_comment_bodies(card)
        # The stall clock needs `updatedAt` and nothing else, and a young card
        # is the common case — so every check below it is work the lane's own
        # question has already made unnecessary.
        if age_minutes(card["updatedAt"]) < PLANNING_MINUTES:
            continue  # planning is young — let it produce its classification
        if ident in _plan_restarted:
            # Restarted earlier in this pass (DRE-9492): the snapshot predates
            # the receipt, so the next pass judges it from that receipt.
            print(f"watchdog: {ident}'s plan run was restarted this pass — the "
                  "next pass reads its receipt")
            continue
        # An epic with the critics is the re-review watcher's (DRE-5286).
        reviewing = _with_the_critics(card)
        if reviewing is None:
            continue  # its thread could not be read — the next sweep asks again
        if reviewing:
            print(f"watchdog: {ident} is with the critics — the re-review "
                  "watcher owns it")
            continue
        # A limit death is a wait, and the recovery owns it (DRE-5841) until
        # a window past its reset. Past that, the recovery failed to bring it
        # back, and the stall exit below parks it with a reason of its own.
        reason = stalled_planning_reason()
        marker = limit_recovery.waiting(bodies)
        if marker is not None:
            if ident in _limit_recovered:
                # Re-entered or handed off earlier in this pass: the snapshot
                # predates the receipt, so the next pass judges it.
                print(f"watchdog: {ident} was answered by the limit recovery "
                      "this pass — the next pass reads its receipt")
                continue
            created_at = _limit_marker_created_at(card)
            ends = limit_wait_ends(marker, created_at)
            if ends is not None and datetime.now(UTC) < ends:
                print(_limit_wait_line(ident, marker, ends))
                continue
            reason = limit_wait_overran_reason(marker, created_at)
        if routing_verdict.is_parked(bodies):
            # DRE-2724, same rule as flag_stranded: PARKED is a decision, not a
            # stall. A parked card in Planning owes nobody a classification —
            # it has one.
            print(
                f"watchdog: {ident} is routed PARKED — deliberately not built, "
                "so time spent in Planning is not a strand"
            )
            continue
        if any(WATCHDOG_TAG in b for b in bodies):
            continue  # flagged once already — idempotent forever
        if escalate_out_of_planning(card, reason, bodies):
            flagged.add(ident)
            print(
                f"watchdog: {ident} stalled in Planning "
                f"({'limit-wait-overran' if marker else 'no-classification'}) — "
                f"parked in {PARKED_STATE}"
            )
    return flagged


def _with_the_critics(card: dict) -> bool | None:
    """Is this Planning card an epic under review — the re-review watcher's
    (DRE-5286)? None when its thread could not be read.

    `rereview_watch.under_review` is the whole answer and is not restated
    here. It is handed `comment_records`, the one reader that says who wrote
    each comment, because a critic's record counts only when the pipeline
    wrote it; the board read's raw window carries no such verdict, so it
    would read as "no record" on every card. Inside a sweep the thread comes
    off that same board read, at no per-card cost.

    A card the watcher is never handed answers False without a read: the
    watcher is handed exactly the cards `_watched_planning_epic` admits
    (`rereview_watch_scope`), so a card it never sees must stay this rule's,
    or nobody would own it. That includes an epic with no `repo:` label or an
    off-rail one — this sweep's filter keeps it as everybody's, but no
    repo's watcher is handed it, so it parks in Triage rather than stranding.
    An unreadable thread abstains for this sweep, the same abstention the
    watcher makes for the same read.
    """
    if not _watched_planning_epic(card):
        return False
    ident = card["identifier"]
    try:
        records = linear_ops.comment_records(ident)
    except Exception as e:  # noqa: BLE001 — unknown is not "no record"
        print(f"watchdog: {ident}'s thread could not be read ({e}) — not "
              "parked this sweep; the next sweep asks again", file=sys.stderr)
        return None
    return rereview_watch.under_review(records, ident)


def _watched_planning_epic(card: dict) -> bool:
    """Is this Planning card one the re-review watcher is handed? (DRE-5286)

    One reading, shared by the stall watchdog's skip (`_with_the_critics`) and
    the watcher's scope (`rereview_watch_scope`), because the skip is safe only
    while it covers no card the watcher is not shown. This repo's label, not
    an automation card, with children. Narrower than `_another_repos_card` on
    purpose: the watcher re-asks into this sweep's own repo, so an unlabelled
    epic handed to every repo's watcher would be re-asked into the wrong ones.
    """
    return (
        card_repo(card) == REPO_SLUG
        and not automation_card(card)
        and bool((card.get("children") or {}).get("nodes"))
    )


def stalled_planning_reason() -> str:
    """What the operator reads on a card that has stood still in Planning.

    For the operator, not the CEO (DRE-5286): no planner run and no critic has
    read this card, so it carries no recommendation and is not a business
    question. It does not mention a label, because since DRE-4124 this rule
    writes none — the card moves instead.
    """
    return (
        "planning has produced nothing. This card has sat in Planning for "
        f"{PLANNING_MINUTES}+ minutes with nothing posted or changed on it — a "
        "card in Planning owes a decision about what it is and where it goes, "
        "and none has been recorded. No planner run and no critic has read it, "
        "and why is not known from here."
    )


def _limit_marker_created_at(card: dict) -> datetime | None:
    """When the card's newest limit marker was posted, off the board read's
    own comment nodes (no request), or None when the node carries no
    readable `createdAt` (DRE-5841). The newest marker is the one
    `limit_recovery.waiting` answers with."""
    for node in reversed(linear_ops.window_nodes(card.get("comments"))):
        if dead_run.parse_limit_marker(node.get("body") or "") is None:
            continue
        try:
            return datetime.fromisoformat((node.get("createdAt") or "").replace("Z", "+00:00"))
        except ValueError:
            return None
    return None


def limit_wait_ends(marker: dict, created_at: datetime | None) -> datetime | None:
    """When a limit-dead Planning card's wait ends and the stall clock may
    judge it again (DRE-5841): the marker's reset, stated or assumed, plus
    PLANNING_MINUTES. A marker with no reset is re-entered (Linear) or handed
    off (a Claude marker from before DRE-5455) on the recovery's next pass
    with room, so its wait ends PLANNING_MINUTES after the marker was posted.
    None when neither is known."""
    window = timedelta(minutes=PLANNING_MINUTES)
    if marker.get("reset") is not None:
        return marker["reset"] + window
    if created_at is not None:
        return created_at + window
    return None


def _limit_wall(marker: dict) -> str:
    return ("the Claude account's usage limit" if marker.get("kind") == "claude"
            else f"the {marker.get('kind')} request limit")


def _limit_wait_line(ident: str, marker: dict, ends: datetime) -> str:
    """The one log line for a card the watchdog leaves to the recovery."""
    death = (f"watchdog: {ident} is waiting on a {marker.get('kind')} limit "
             f"death ({marker.get('stage')} stage)")
    owner = "the limit recovery owns it, not a strand"
    reset = marker.get("reset")
    if reset is None:
        return f"{death} until {dead_run.pacific(ends)} — {owner}"
    return (f"{death} until {dead_run.pacific(reset)} — {owner} (the stall "
            f"clock resumes at {dead_run.pacific(ends)})")


def limit_wait_overran_reason(marker: dict, created_at: datetime | None) -> str:
    """What the operator reads on a limit-dead card the recovery never
    brought back (DRE-5841): when its wait should have ended, and that the
    sweep has not brought it back since. Like `stalled_planning_reason`, for
    the operator, not the CEO."""
    death = (f"this card hit {_limit_wall(marker)} during its "
             f"{marker.get('stage')} stage, and the limit recovery was to bring "
             "it back on its own.")
    reset = marker.get("reset")
    ends = limit_wait_ends(marker, created_at)
    if reset is not None:
        how = (" (assumed, five hours after the run, which named no reset time)"
               if marker.get("assumed") else "")
        when = (f" The window reset at {dead_run.pacific(reset)}{how}, so the "
                f"wait should have ended by {dead_run.pacific(ends)}, "
                f"{PLANNING_MINUTES} minutes later.")
    elif ends is not None:
        when = (f" The marker named no reset time and was posted at "
                f"{dead_run.pacific(created_at)}, so the wait should have ended "
                f"by {dead_run.pacific(ends)}, the marker's time plus the "
                f"{PLANNING_MINUTES}-minute Planning window.")
    else:
        when = (" The marker named no reset time and its time could not be "
                "read, but nothing has happened to the card for more than the "
                f"{PLANNING_MINUTES}-minute Planning window since it was posted.")
    return (
        f"{death}{when} The sweep has not brought it back since: either no "
        "pass found room to re-enter it, or every re-entry failed. Why is not "
        "known from here."
    )


def stall_park_note(identifier: str, reason: str) -> str:
    """The note the Planning stall exit posts before it parks a card in Triage
    (DRE-5286). Written for the operator, whose queue Triage is.

    Opened with its own tag, `dedupe_dispatch.STALL_PARK_TAG`, read from the
    module whose plan-gate honors it: the relay dispatches a plan run the
    moment an `agent:planner` card enters Triage, and that gate refuses the
    run only because the card's newest comment carries this tag (DRE-5277).
    """
    return (
        f"🧹 {dedupe_dispatch.STALL_PARK_TAG}: {identifier} — {reason}\n\n"
        f"Parked in **{PARKED_STATE}**, the operator's queue, and not in front "
        "of the CEO: a card no planner and no critic has finished reading "
        "carries no recommendation, so there is no decision here for him "
        "(DRE-5268). The way back is to move it to **Planning**, where the "
        "relay starts a fresh plan run."
    )


def escalate_out_of_planning(card: dict, reason: str,
                             bodies: list[str] | None = None, *,
                             live_checked: bool = False) -> bool:
    """Post the reason and park the card in Triage. True when it moved.

    ONE seam for every way out of Planning the sweep takes — the stall
    watchdog's, the planner line's bound (DRE-5177) and the repair pass's —
    so a card that stalled today and a card frozen five weeks ago reach the
    same queue by the same route and read the same way there.

    THE QUEUE IS THE OPERATOR'S (DRE-5286). It used to be the CEO's, through
    the planner's own hand-planning escalation, whose one job is a business
    question the planner recommends an answer to. Nothing this sweep parks
    carries one: no planner run and no critic has read the card. So the card
    goes to PARKED_STATE with no label, and the note says what was seen and
    the way back.

    The note lands BEFORE the move, and the order is load-bearing: the relay
    dispatches a plan run the moment an `agent:planner` card enters Triage,
    and the plan-gate refuses it only because the card's NEWEST comment
    carries `dedupe_dispatch.STALL_PARK_TAG` (DRE-5277). Without that a
    stalled epic would be re-planned on the spot and could stall again every
    PLANNING_MINUTES with no bound. A card without `agent:planner` gets no
    dispatch on entering Triage and simply rests there.

    Posted once per PLANNING ATTEMPT — counted among the comments after the
    card's newest fresh-attempt boundary (`plan_critic.current_cycle_entries`
    over the board read's bodies; a forged boundary buys one duplicate note,
    never a silent move) — and the move is re-asserted every time, because
    the crash this guards against is the one between the two writes.

    The card and its comment window come off the board read rather than a
    re-read (DRE-2929); `bodies` is that window's text when the caller has
    already read it, so it is not read twice. The state write is still
    guarded on a live re-read (`linear_ops.cmd_state`). A write that did not
    happen never reads as done: the failure goes on the fail-loudly rail,
    which exits the sweep red for the medic.

    A card the read door's fleet read served (DRE-5848) is read live once
    before the note — skipped when the caller already did (`live_checked`) —
    and its move is from-lane-conditional on Planning (item 33): a card that
    left Planning since the door's read gets no note and no move, and False.
    """
    ident = card["identifier"]
    if not live_checked and not _door_lane_still(card):
        return False
    if bodies is None:
        bodies = card_comment_bodies(card)
    attempt = plan_critic.current_cycle_entries(bodies, ident)
    try:
        if any(dedupe_dispatch.STALL_PARK_TAG in body for body in attempt):
            print(f"planning: {ident} already carries this attempt's park note — "
                  "re-asserting the move only")
        else:
            linear_ops.cmd_comment(ident, stall_park_note(ident, reason))
        moved = linear_ops.cmd_state(ident, PARKED_STATE, **_door_guard(card))
    except linear_ops.LinearError as e:
        _write_failures.append(f"{ident} planning stall park: {e}")
        print(
            f"ERROR: failed to park {ident} out of Planning: {e}",
            file=sys.stderr,
        )
        return False
    if moved is False and _door_guard(card):
        print(f"planning: {ident} left Planning since the door's read — not parked")
        return False
    return True


#: What the operator reads on a card the OLD rule froze. Same seam, different
#: sentence: nothing has changed on this card for weeks because the pipeline
#: stopped looking at it, and saying "planning has produced nothing" would be a
#: confident wrong answer about why (`standards/console-honesty.md`).
FROZEN_PLANNING_REASON = (
    "this card was held for a person weeks ago and then nobody was asked. Our "
    "own watchdog marked it as needing a human and left it sitting in Planning, "
    "where every other part of the pipeline is built to leave a held card "
    "alone — so it looked like work in flight and nobody ever looked at it. "
    "Nothing is wrong with the card, and no planner has a recommendation on "
    "it. It is parked here now so that a person decides whether it goes back "
    "through Planning."
)


def repair_frozen_planning_holds() -> set[str]:
    """Park the cards the OLD Planning rule froze (DRE-4124). Once each.

    THE BACKLOG THIS DEFECT CREATED. Measured 2026-09-16/17: twenty-three cards
    across the fleet carried HOLD_LABEL, every one applied by the pipeline and
    none by a person, and thirteen were sitting in Planning — the oldest,
    DRE-2415, for thirty-five days. `flag_stalled_planning` above stops making
    more of them; this empties the pen.

    A card is repaired when ALL FOUR hold:

      * it is in Planning — the lane the old rule left it in;
      * it carries HOLD_LABEL;
      * it carries the watchdog's own WATCHDOG_TAG receipt. THIS IS HOW
        "BOT-APPLIED" IS KNOWN: the label arrived with that comment, so a card
        without one is a person's hold and is left alone. The pipeline does not
        get to decide it knows better than whoever typed the label;
      * it has no open pull request. Work in flight is work in flight whatever
        the label says, and a card being built is nobody's decision to take.

    Hand-built cards are skipped on DRE-2524's rule, the same one every other
    member of this family honours: no agent was ever coming for that card, a
    person owns it, and parking it would take it out of their hands. PARKED
    cards are skipped on DRE-2724's: a card routed PARKED is deliberately not
    built and is "never reported as stalled by any sweep", so it is not one a
    sweep gets to park either.

    Each one is parked through `escalate_out_of_planning` with its reason —
    in Triage, the operator's queue, since DRE-5286 — the label is removed,
    and the card is printed. Idempotent by construction: a repaired card is
    no longer in Planning, so the next pass never sees it — and the label it
    no longer carries is the second reason.

    An UNREADABLE pull-request listing repairs nothing (DRE-2034): "could not
    read" is not "no open pull requests", so the pass acts on nothing and the
    next sweep asks again.

    The label comes off AFTER the move, never before: a label removed on a card
    that then fails to move is a card no longer held and no longer flagged,
    which is worse than the freeze (`dead_run.park`'s both-or-neither rule,
    read in the other direction).

    THE REPO FILTER IS flag_stalled_planning's, EXACTLY, and it leaves the same
    residual: a frozen card usually has no `repo:` label — it never got far
    enough to be given one — so it is nobody's in particular and every repo's
    sweep sees it. The escalation is keyed on its own tag and the move is
    guarded on the from-lane, so the cost of two sweeps landing together is a
    duplicated comment on a card that has just left the lane, never a double
    move (the Intake age-out removed by DRE-4141 stated the same trade).
    """
    repaired: set[str] = set()
    planning = [card for card in active_cards(PLANNING_LANE)
                if card["state"]["name"] == "Planning"]
    candidates = [
        card for card in planning
        if held(card)
        and not hand_built(card)
        and not _another_repos_card(card)
        and not routing_verdict.is_parked(card_comment_bodies(card))
        and any(WATCHDOG_TAG in b for b in card_comment_bodies(card))
    ]
    if not candidates:
        # No candidate, no GitHub read — but one line, so the log tells "ran
        # and found nothing" from "never ran" (DRE-5519).
        print(
            "planning-repair: nothing to repair — 0 frozen card(s) among the "
            f"{len(planning)} card(s) in Planning"
        )
        return repaired
    prs = _open_pr_listing()
    if prs is None:
        print(
            f"planning-repair: {len(candidates)} frozen card(s) found and none "
            "touched — the open pull requests could not be read, and unreadable "
            "is not 'no open pull request'"
        )
        return repaired
    building = {
        branch_card(pr.get("headRefName") or "")
        for pr in prs
        if card_branch(pr.get("headRefName"))
    }
    for card in candidates:
        ident = card["identifier"]
        if ident in building:
            print(
                f"planning-repair: {ident} has an open pull request — work in "
                "flight is not a frozen card; left alone"
            )
            continue
        if not escalate_out_of_planning(card, FROZEN_PLANNING_REASON):
            continue
        try:
            linear_ops.remove_label(ident, HOLD_LABEL)
        except linear_ops.LinearError as e:
            # The card is in the operator's queue either way, which is the
            # point of the repair; a label left on it is recorded rather than
            # retried here, because the next pass no longer sees this card.
            _write_failures.append(f"{ident} planning-repair label: {e}")
            print(
                f"ERROR: {ident} was parked but the '{HOLD_LABEL}' label "
                f"could not be removed: {e}",
                file=sys.stderr,
            )
        repaired.add(ident)
        print(
            f"planning-repair: {ident} was frozen in Planning by our own "
            f"watchdog — parked in {PARKED_STATE} and the "
            f"'{HOLD_LABEL}' label removed"
        )
    return repaired


# Human-park dispatch gate (DRE-2024). The PR backstops below dispatch
# agent-fix from PR state alone (DIRTY / approved-but-red / dead-fix-run),
# blind to the card — so a card the fix loop had already escalated to
# needs-human / Triage kept getting the identical doomed run every
# sweep (DeltaSolv PR #120 / DRE-2009: five max-turns deaths in one evening,
# runs 29115842272×2, 29122046329, 29125603420, 29128546908). Human-parked
# means the loop is over until a human acts: look the card up by the DRE-N
# in the head ref and skip the dispatch. Same family as the medic↔critic
# loop-break (bureau-pipeline #50).
#
# There are TWO human queues, and this gate asks the one question they both
# answer yes to: does a person owe this card an action before automation may
# act again? **Triage** holds a card that went WRONG — unroutable, held,
# bounced by the readiness guard (DRE-2723). **Green Light** holds a card that
# is waiting on a JUDGEMENT: an epic's plan awaiting approval, and — since
# DRE-2776 — an agent's escalate-by-exception question. Different reasons, same
# consequence for the loop: it is over until the human acts.
#
# Recognising only one of them is silent, and the failure is a bill: every
# doomed fix run this gate exists to stop dispatches again, every sweep,
# forever (DeltaSolv PR #120 / DRE-2009). So both lanes are declared here, once,
# and `card_parked_for_human` tests membership rather than equality.
#
# Green Light stays declared because this gate still READS it as a human
# queue. Nothing in this module writes it any more (DRE-5286): the Planning
# stall exit parks in Triage, and `destinations()` below says so.
PARKED_STATE = "Triage"
ESCALATED_STATE = "Green Light"
PARKED_STATES = (PARKED_STATE, ESCALATED_STATE)
_BRANCH_CARD = re.compile(r"DRE-\d+", re.IGNORECASE)


# The lanes this module's COMPUTED writes can reach (DRE-5286), published as
# `ready_lane_writers.DESTINATIONS_HOOK`. `ready_lane_writers._published_destinations`
# reads this set for EVERY call site in this module whose lane it cannot read
# at the call — today `drain_retiring_lanes`'s `to`, `REVIEW_LANE` at three
# sites, and the `move` handed to `limit_recovery.recover`. So a new computed
# write here must either name its lane at the call site or add that lane to
# this set; one left out is attributed a lane it does not write. Green Light is not in it, and must not
# be: nothing here writes the CEO's queue.
def destinations() -> tuple[str, ...]:
    """Every lane a computed write in this module can put a card in.

    Pure: no Linear call and no environment read. The retiring lanes'
    replacements come off the lane contract, the same reading
    `drain_retiring_lanes` makes (none today). Canceled and Done were the two
    lanes the fleet-outage card's close and duplicate cancel passed until
    DRE-7455 made the outage a console alert; they stay published, because a
    lane here that no computed write reaches costs nothing and one missing
    misattributes a write. The dead-run park writes
    `QUEUE_LANE`, read here when asked so it follows the planning exit
    (DRE-6743).
    """
    lanes = [
        QUEUE_LANE,
        REVIEW_LANE,
        limit_recovery.PLANNING_LANE,
        limit_recovery.BOUNCE_LANE,
        limit_recovery.BUILD_LANE,
        "Canceled",
        "Done",
    ]
    lanes += [
        lane["replaced_by"]
        for lane in lane_contract.lanes(status="retiring")
        if lane.get("replaced_by")
    ]
    # `promote_ready` advances to the verdict's own destination (DRE-5322):
    # every lane the sweep carries a Backlog card into, read off the routing
    # vocabulary — Todo for FLEET, Hand-work for WORKBENCH and OPERATOR.
    lanes += list(routing_verdict.sweep_lanes())
    return tuple(dict.fromkeys(lanes))


# --- Intake's depth, reported (DRE-4141) -----------------------------------
#
# What stood here was the age-out: `intake_stated_reason`, the overdue
# receipt, the candidate walk with its window and its per-sweep cap, and the
# `cmd_advance` that put an old card in the CEO's queue. All of it is gone,
# and none of it is replaced — the exit it claimed to be was never the exit,
# and the groomer's approved batch is (`groomer.py drain`).
#
# WHAT IS LEFT IS A COUNT. The fear the timer answered — "Intake becomes the
# new Backlog, a lane nothing drains" — is answered by the groomer running on
# a schedule (DRE-3586) and by the size of the lane being visible in every
# sweep's own log. One line, every full pass, naming how many cards are in
# Intake and how old the oldest of them is. A report, never a move.
#
# It reads the WHOLE lane, with no exemption. The old walk skipped
# `hand-built` and PARKED cards because those were cards it must not MOVE; a
# count that skipped them would answer a different question from the one a
# reader is asking, which is how big the lane is.
#
# Costs the sweep NOTHING: `active_cards` serves Intake out of the one board
# read the pass already made (DRE-2929), and no card's comments are read at
# all now that there is no reason to carry anywhere.


def intake_depth_line(waiting: int, oldest_minutes: float | None) -> str:
    """The one line the Intake phase prints per pass.

    Absent data renders as absent (console-honesty rule 2): an empty lane has
    no oldest card, and `0.0 days` would be an age nobody measured. "The query
    returned nothing" and "the thing is in state X" get visibly different
    renderings.
    """
    if not waiting or oldest_minutes is None:
        return (
            f"{INTAKE_DEPTH_PREFIX}: 0 cards waiting in Intake, so there is no "
            "oldest — nothing leaves this lane on age; the groomer's approved "
            "batch is the way out, and the Urgent fast path for a card raised "
            "to Urgent since it shipped"
        )
    return (
        f"{INTAKE_DEPTH_PREFIX}: {waiting} card{'' if waiting == 1 else 's'} "
        f"waiting in Intake, oldest {oldest_minutes / 1440:.1f} days — nothing "
        "leaves this lane on age; the groomer's approved batch is the way out, "
        "and the Urgent fast path for a card raised to Urgent since it shipped"
    )


def report_intake_depth() -> None:
    """Say how deep Intake is. Move nothing (DRE-4141).

    THE RULE IS THE CEO'S SIGNED CONSOLE ANSWER of 2026-09-17 09:57 PT, point
    1: no card leaves Intake because it is old. No 48 hours, no timer. Cards
    leave Intake when the groomer proposes them and he approves the batch in
    Green Light, and `groomer.py drain` performs that. The one move this sweep
    makes out of Intake is point 2 of the same answer, and it is not this
    phase: `advance_urgent_intake` below, for a card raised to Urgent after
    that rule shipped (DRE-4150).

    This phase is what DRE-2687's age-out became. That gate moved any Intake
    card past the lane contract's `stale_minutes` into Green Light, oldest
    first, three per sweep, on the argument that a report is a record and a
    move is a gate. The argument was sound and the gate was still wrong: it
    put about 130 cards into the CEO's queue on the morning of 2026-09-10 and
    spent every day after that switched off by hand, because an Intake card
    carries no `repo:` label and so ANY repo's sweep aged the whole fleet's
    lane — including, on 2026-09-17, cards whose own repo's hold was set.

    Nothing here writes to Linear and nothing here reads a knob. There is no
    window, no cap, no per-repo fence and no hold to honour: those existed to
    bound a move, and there is no move. `INTAKE_HOLD` keeps one job, on the
    other side of the pen, where it pauses the drain.

    Raises whatever the lane read raises — `main` records an unreadable Intake
    as a READ failure, never as an empty one (DRE-2034).
    """
    waiting = [
        card for card in active_cards(INTAKE_LANE)
        if card["state"]["name"] == "Intake"
    ]
    oldest = max(
        (age_minutes(card["updatedAt"]) for card in waiting), default=None
    )
    print(intake_depth_line(len(waiting), oldest))


# --- the Urgent fast path out of Intake (DRE-4150) --------------------------
#
# Point 2 of the CEO's signed console answer of 2026-09-17 09:57 PT, recorded
# on DRE-4141: an Urgent card should not wait for the next groom batch and its
# approval. So the sweep moves it to Planning on its next pass — and Planning
# reads it exactly as it reads any card, classifier and critic both. Urgency
# skips the QUEUE, not the checks.
#
# WHY IT IS NARROW. Measured 2026-09-17 05:55 PT: 24 of 286 Intake cards
# already carried Urgent — six the CEO had excluded from the 2026-09-15 groom
# batch with signed receipts, four epics, eleven children of epics still in
# Intake. A fast path keyed on the label would have moved all 24 at once, so a
# card moves only when EVERY one of these holds:
#
#   * it is not an epic (`card_is_epic`, the sweep's one answer);
#   * it is at Urgent, and was RAISED to Urgent — or created at it — after
#     URGENT_SHIPS_AT, read off its own Linear history, never off the label;
#   * the CEO has not excluded it on the groomer's standing card, read with
#     the groomer's own reader, signature and all;
#   * its parent epic, if it has one, is In Progress.
#
# THE CAP HOLDS ACROSS REPOS. An Intake card carries no `repo:` label, so
# every product repo's sweep reads the whole fleet's lane (the incident DRE-4141
# records). The receipt a moved card carries is therefore also the ledger: a
# sweep counts the receipts posted ANYWHERE on the board inside
# URGENT_WINDOW_MINUTES — one fresh comment search, taken just before it acts,
# never off its own board snapshot — and moves only what is left of the cap.
# A second repo sweeping in the same minute finds the first one's three and
# moves none. The candidates are ordered the same way in every repo (oldest
# raised first, then card number), so two sweeps that read the board at the
# very same instant pick the SAME three cards rather than three each, and the
# move itself is guarded on the from-lane. The residue is two sweeps writing in
# the same second both commenting on one card — never a fourth card moved.
#
# COST: nothing on the common pass. `priority` rides the one board read, and a
# card whose last update predates the ship moment cannot have been raised
# since, so the history read (one request) happens only when an Urgent card
# was touched after the rule shipped; the exclusion and receipt reads happen
# only when one is actually eligible.

_URGENT_HISTORY_QUERY = """query($ids: [ID!], $after: String) {
  issues(first: 25, after: $after, filter: {id: {in: $ids}}) { nodes {
    id identifier priority createdAt
    parent { identifier state { name } }
    history(first: 50) { nodes {
      createdAt fromPriority toPriority toState { name } } }
  } pageInfo { hasNextPage endCursor } } }"""

_URGENT_RECEIPTS_QUERY = """query($since: DateTimeOrDuration!, $after: String) {
  comments(first: 100, after: $after, filter: {
    body: {contains: "%s:"}, createdAt: {gt: $since}
  }) { nodes { createdAt body issue { identifier } }
       pageInfo { hasNextPage endCursor } } }""" % URGENT_FAST_PATH_OPENER


def _moment(iso: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat((iso or "").replace("Z", "+00:00"))
    except ValueError:
        return None


def _is_urgent_receipt(body: str | None) -> bool:
    """Anchored at the start, like every marker this pipeline reads: a comment
    that QUOTES the tag is not the receipt."""
    return (body or "").lstrip().startswith(f"{URGENT_FAST_PATH_OPENER}:")


def urgent_raised_at(issue: dict) -> datetime | None:
    """When this card was last raised to Urgent — None when it is not at it.

    `history(first: 50)` is the fifty NEWEST entries, newest first, so the
    first entry that set priority to Urgent is the most recent raise: a card
    lowered and raised again was raised at the second one. Linear records no
    priority change on a card created at Urgent, so with no such entry the
    card's creation IS the raise. That fallback can only ever be too EARLY —
    creation precedes every raise — so a card whose raise has scrolled out of
    fifty entries reads as raised before the rule, and waits for the groomer:
    the safe direction.
    """
    if issue.get("priority") != URGENT_PRIORITY:
        return None
    for node in ((issue.get("history") or {}).get("nodes") or []):
        if node.get("toPriority") == URGENT_PRIORITY:
            return _moment(node.get("createdAt"))
    return _moment(issue.get("createdAt"))


def urgent_reached_planning(issue: dict, since: datetime | None) -> bool:
    """Did this card enter Planning at or after `since` — its first receipt —
    off its own history, the one record of a move that the receipt, posted
    BEFORE the move, cannot be. A card that did and is back in Intake was put
    there by a person; one that never did carries a receipt for a move that
    did not land. A receipt with no readable moment reads as the ship moment:
    any Planning entry since the rule shipped counts, the side that leaves the
    card where it is.
    """
    since = since or URGENT_SHIPS_AT
    for node in ((issue.get("history") or {}).get("nodes") or []):
        if ((node.get("toState") or {}).get("name")) != "Planning":
            continue
        at = _moment(node.get("createdAt"))
        if at is not None and at >= since:
            return True
    return False


def urgent_fast_path_note(identifier: str, raised: datetime,
                          attempt: int = 1) -> str:
    """What the card carries, posted just BEFORE the move — so a claim, never
    a report that the move happened. A retry says which attempt it is."""
    retry = (
        f" This is attempt {attempt} of {URGENT_MAX_ATTEMPTS} — the earlier "
        "move did not land, and the card was still in Intake."
        if attempt > 1 else ""
    )
    return (
        f"{URGENT_FAST_PATH_OPENER}: {identifier} was raised to Urgent at "
        f"{dead_run.pacific(raised)}, after the Urgent fast path shipped "
        f"({dead_run.pacific(URGENT_SHIPS_AT)}), so it skips the groom queue "
        f"and the sweep is moving it from Intake to Planning (DRE-4150).{retry}"
        "\n\n"
        "Urgency skips the queue, not the checks — Planning's classifier and "
        "critic read this card exactly as they read any other. The rule is "
        "point 2 of the CEO's signed console answer of 2026-09-17 09:57 PT, "
        "recorded on DRE-4141. It takes a card out of Intake once: a card that "
        "reached Planning and is put back is left where it is put."
    )


def _urgent_exclusions() -> tuple[set[str] | None, str]:
    """`(excluded, "")`, or `(None, why)` when the answer cannot be read.

    The CEO's per-card answers live on the groomer's standing card, and the
    groomer's own reader answers them: `decision_records` verifies every
    console receipt, `standing_decisions` returns the cards whose newest
    marker is `groom-excluded` — a signed Don't do, which a later
    `groom-added` undoes. A marker the fleet wrote for itself decides nothing,
    exactly as it decides nothing for a batch.

    Absent is not empty (DRE-2034). A sweep with no standing card named, or
    one whose receipt could not be CHECKED because the console's key was
    unreadable (DRE-4153), cannot tell an excluded card from an eligible one —
    so it moves none. A Linear read that fails raises to the caller.
    """
    card = (os.environ.get(GROOM_CARD_ENV) or "").strip()
    if not card:
        return None, (
            f"{GROOM_CARD_ENV} is not set for this sweep, so the CEO's "
            "exclusions on the groomer's standing card cannot be read")
    records = groomer.decision_records(linear_ops, card, whole_thread=True)
    for record in records:
        body = record.get("body") or ""
        if (console_receipt.is_unchecked(record.get("receipt_refused"))
                and any(groomer.decision_match(tag, body)
                        for tag in groomer.PER_CARD_TAGS)):
            return None, (
                f"a per-card decision on {card} carries a console receipt "
                f"that could not be checked — {record['receipt_refused']}")
    return set(groomer.standing_decisions(records)["excluded"]), ""


def _recent_urgent_moves(now: datetime) -> set[str]:
    """Every card that carries a fast-path receipt posted inside the window —
    by THIS repo's sweep or any other's. Read fresh, never off the board
    snapshot: the snapshot is exactly what another repo's writes are not in."""
    since = now - timedelta(minutes=URGENT_WINDOW_MINUTES)
    nodes = linear_ops.gql_paged(
        _URGENT_RECEIPTS_QUERY,
        {"since": since.isoformat().replace("+00:00", "Z")},
        connection="comments",
    )
    return {
        ((node.get("issue") or {}).get("identifier"))
        for node in nodes
        if _is_urgent_receipt(node.get("body"))
        and (node.get("issue") or {}).get("identifier")
    }


def _card_number(identifier: str) -> int:
    tail = identifier.rsplit("-", 1)[-1]
    return int(tail) if tail.isdigit() else 0


def advance_urgent_intake() -> set[str]:
    """Move Intake cards raised to Urgent after the rule shipped to Planning,
    at most URGENT_SWEEP_CAP per sweep across the fleet (DRE-4150).

    Does NOT read `INTAKE_HOLD` — the signed answer says so: the hold pauses
    the groomer's drain, and an Urgent card waiting behind a pause is the
    opposite of the rule.

    The receipt is posted BEFORE the move — it is the claim the cross-repo
    cap counts — and the move is then read BACK off the card's lane, because
    `cmd_advance` returns normally when it stands down (an epic, a card no
    longer in Intake, a guarded write that refused). Only a card read back in
    Planning is reported as moved. One still in Intake is a write failure on
    the fail-loudly rail; one that left Intake some other way is said so.
    Either way the sweep carries on with the next card.

    A card that reached Planning is never touched by this rule again: a second
    sweep adds nothing, and a card a person puts back in Intake stays where
    they put it — its history shows the move. A card whose receipt claims a
    move its history never shows is tried again once that receipt's window has
    passed, with a fresh receipt, until it carries URGENT_MAX_ATTEMPTS of them;
    then it is left to the groomer.

    Returns the identifiers moved this sweep. Raises whatever a Linear READ
    raises — `main` records it as a read failure, never as "nothing eligible".
    """
    moved: set[str] = set()
    tag = URGENT_FAST_PATH_OPENER
    ship = URGENT_SHIPS_AT
    candidates = []
    attempts: dict[str, int] = {}
    first_receipt: dict[str, datetime | None] = {}
    for card in active_cards(INTAKE_LANE):
        if card["state"]["name"] != "Intake":
            continue
        if card.get("priority") != URGENT_PRIORITY:
            continue
        touched = _moment(card.get("updatedAt"))
        if touched is not None and touched <= ship:
            continue  # untouched since the rule shipped, so never raised since
        ident = card["identifier"]
        bodies = card_comment_bodies(card)
        if card_is_epic(card, bodies):
            print(f"{tag}: {ident} is an epic — an epic is never fast-pathed; "
                  "the CEO moves an epic")
            continue
        receipts = [
            _moment(node.get("createdAt"))
            for node in linear_ops.window_nodes(card.get("comments"))
            if _is_urgent_receipt(node.get("body"))
        ]
        if receipts:
            first_receipt[ident] = receipts[0]
        if len(receipts) >= URGENT_MAX_ATTEMPTS:
            print(f"{tag}: {ident} carries {len(receipts)} of this rule's receipts "
                  "and is still in Intake — no more attempts; it goes through "
                  "the groomer")
            continue
        attempts[ident] = len(receipts) + 1
        candidates.append(card)
    if not candidates:
        print(f"{tag}: no card in Intake has been raised to Urgent since "
              f"{dead_run.pacific(ship)} — nothing to move")
        return moved

    issues = {
        issue.get("identifier"): issue
        for issue in linear_ops.gql_paged(
            _URGENT_HISTORY_QUERY, {"ids": [c["id"] for c in candidates]})
    }
    eligible: list[tuple[datetime, str]] = []
    for card in candidates:
        ident = card["identifier"]
        issue = issues.get(ident)
        if issue is None:
            print(f"{tag}: {ident}'s history did not come back — not moved "
                  "on a raise nobody read")
            continue
        raised = urgent_raised_at(issue)
        if raised is None or raised <= ship:
            print(f"{tag}: {ident} was already Urgent before "
                  f"{dead_run.pacific(ship)} — it goes through the groomer")
            continue
        if attempts[ident] > 1 and urgent_reached_planning(
                issue, first_receipt.get(ident)):
            print(f"{tag}: {ident} already carries this rule's receipt and "
                  "reached Planning — it moves a card once, so it is left "
                  "where it is")
            continue
        parent = issue.get("parent")
        if parent:
            lane = ((parent.get("state") or {}).get("name")) or "an unread lane"
            if lane != "In Progress":
                print(f"{tag}: {ident}'s epic {parent.get('identifier')} is in "
                      f"{lane}, not In Progress — it waits for its epic")
                continue
        eligible.append((raised, ident))
    if not eligible:
        print(f"{tag}: no Urgent card in Intake is eligible this sweep")
        return moved

    excluded, why = _urgent_exclusions()
    if excluded is None:
        print(f"{tag}: {len(eligible)} card(s) eligible and none moved — {why}")
        return moved
    for _raised, ident in eligible:
        if ident in excluded:
            print(f"{tag}: {ident} was excluded by the CEO on the groomer's "
                  "standing card — left in Intake")
    eligible = [e for e in eligible if e[1] not in excluded]
    eligible.sort(key=lambda e: (e[0], _card_number(e[1])))

    recent = _recent_urgent_moves(datetime.now(UTC))
    eligible = [e for e in eligible if e[1] not in recent]
    budget = max(0, URGENT_SWEEP_CAP - len(recent))
    taking, waiting = eligible[:budget], eligible[budget:]
    by_ident = {card["identifier"]: card for card in candidates}
    for raised, ident in taking:
        # The receipt is a claim the cap counts, so a card the door's fleet
        # read put in Intake is read live first (DRE-5848, item 33): one that
        # left Intake since gets no receipt and no move.
        if not _door_lane_still(by_ident[ident]):
            continue
        try:
            # The receipt first: it is the claim the cross-repo cap counts,
            # and a move that then fails still leaves the reason on the card.
            linear_ops.cmd_comment(ident, urgent_fast_path_note(ident, raised, attempts[ident]))
            linear_ops.cmd_advance(ident, "Planning", "Intake", "--not-epic")
            # Read back: `cmd_advance` returns normally when it stands down.
            lane = linear_ops.get_issue(ident)["state"]["name"]
        except linear_ops.LinearError as e:
            _write_failures.append(f"{ident} urgent fast path: {e}")
            print(f"ERROR: {tag}: failed to move {ident} to Planning: {e}",
                  file=sys.stderr)
            continue
        if lane == "Intake":
            _write_failures.append(
                f"{ident} urgent fast path: the move stood down and the card "
                "is still in Intake")
            print(f"ERROR: {tag}: {ident} is still in Intake after the move "
                  "to Planning — a later sweep tries it again",
                  file=sys.stderr)
            continue
        if lane != "Planning":
            print(f"{tag}: {ident} left Intake for {lane} before this sweep "
                  "moved it — not moved by this rule")
            continue
        moved.add(ident)
        print(f"{tag}: {ident} raised to Urgent {dead_run.pacific(raised)} — "
              "moved Intake → Planning")
    if waiting:
        print(
            f"{tag}: {len(waiting)} card(s) waited for the next sweep — "
            f"{', '.join(ident for _raised, ident in waiting)} (at most "
            f"{URGENT_SWEEP_CAP} per sweep across the fleet; {len(recent)} "
            f"already moved in the last {URGENT_WINDOW_MINUTES} min, "
            f"{len(moved)} by this sweep)"
        )
    return moved


# --- an Intake card that blocks work in flow, named (DRE-4152) --------------
#
# Point 4 of the CEO's signed console answer of 2026-09-17 09:57 PT, recorded
# on DRE-4141. A card waiting in Intake can be the `blockedBy` of a card that is
# already being worked, and nothing said so: the blocked card just sat, and the
# blocker looked like any other Intake card. Measured that day, six Intake
# cards blocked work in flow and none was a child of a running epic, so the
# running-epic rule did not reach them.
#
# Whether the blocker jumps the queue is a judgement about that card, and the
# judgement stays with a person. So this phase SAYS it, once per (blocker,
# blocked) pair, where the CEO already reads — the blocked card's epic, or the
# blocked card itself when it has none — names the two ways on (raise it to
# Urgent, which the fast path above then carries to Planning, or approve it in
# the next groom batch), and moves nothing. No lane write, no label, nothing
# filed in Triage or Green Light: a notification is not a card.
#
# WHAT COUNTS AS IN FLOW: a card in Todo, In Progress or In Review, or a
# Backlog child of an In Progress epic — the card's own list, written here
# because it IS the rule. A Backlog card under no running epic is waiting like
# its blocker is, and a card in Intake or Planning is not being worked at all.
#
# ONLY THE RELATION COUNTS. A `**Blocked by:**` line or a sentence saying
# "blocked by" is prose (standards/card-quality.md), and prose never reaches
# this phase: it reads the board's `blocks` relations and nothing else.
#
# THIS REPO'S CARDS ONLY. An Intake card carries no `repo:` label, so the
# blocker is anybody's; the BLOCKED card carries one, and the pair belongs to
# that repo's sweep. One owner per pair is what keeps "once" from being two
# sweeps racing to the same epic — and it keeps this phase off the fleet-wide
# writer list (`OFF_RAIL_SKIPPED`): it writes on its own repo's cards and their
# epics, and nowhere else.
#
# COST: nothing on a pass with an empty Intake or nothing in a work lane — both
# answered off the one board read the pass already made. Otherwise one board
# read of the cards that could be blocked, relations inline, and one cards read
# of the blockers' titles, each the read door's first and its Linear copy's on
# fallback (DRE-9308); each target's thread comes off the pass's cache, read
# whole only when it is past the window.

# Opens the notice and every run-log line, and keys "once": a notice carries
# `<opener>: <blocker> holds up <blocked>` on its first line, and the sweep
# reads that pair back off the target's whole thread before posting another.
# An OPENER, not an act tag: the notice is a report — it holds nothing, hands
# the work to nobody and leaves every card exactly where it was — and is
# declared `not-an-act` in config/pipeline-acts.json's `unconverted` block.
INTAKE_BLOCKER_OPENER = "intake-blocker"

#: The work lanes a blocked card is in flow in, by the card's own list: the
#: contract's start lanes and the review lane, in flow order (DRE-7108).
INTAKE_BLOCKED_LANES = tuple(
    lane for lane in lane_contract.flow_lanes()
    if lane in (*lane_contract.START_LANES, REVIEW_LANE)
)

_INTAKE_BLOCKER_KEY = re.compile(
    rf"{re.escape(INTAKE_BLOCKER_OPENER)}: (DRE-\d+) holds up (DRE-\d+)(?!\d)"
)

#: The lanes a card that could be blocked sits in: the work lanes, or the
#: queue under a running epic. One board read of them, relations inline — the
#: door's at `scope=repo`, or Linear's whole team's through the copy — and the
#: sweep checks the rule and the repo again on every card (`intake_blocker_pairs`).
INTAKE_BLOCKED_READ_LANES = tuple(dict.fromkeys(INTAKE_BLOCKED_LANES + QUEUE_LANES))


def _in_flow(card: dict) -> bool:
    """Is this card being worked, by the rule's own reading?"""
    lane = (card.get("state") or {}).get("name")
    if lane in INTAKE_BLOCKED_LANES:
        return True
    parent = card.get("parent") or {}
    return lane in QUEUE_LANES and (
        (parent.get("state") or {}).get("name") in EPIC_ACTIVE_STATES
    )


def intake_blocker_pairs(cards: list[dict]) -> list[tuple[dict, dict]]:
    """Every (blocker, blocked) pair in `cards`: an Intake card on a `blocks`
    relation of a card of this repo's that is in flow. Read off the relation
    alone — a description is never consulted. Ordered by blocked card, then
    blocker, so every pass lists them the same way."""
    pairs = []
    for blocked in cards:
        if not _in_flow(blocked) or card_repo(blocked) != REPO_SLUG:
            continue
        for rel in (blocked.get("inverseRelations") or {}).get("nodes") or []:
            blocker = rel.get("issue") or {}
            if rel.get("type") != "blocks" or not blocker.get("identifier"):
                continue
            if (blocker.get("state") or {}).get("name") != INTAKE_LANE[0]:
                continue
            pairs.append((blocker, blocked))
    return sorted(pairs, key=lambda p: (_card_number(p[1]["identifier"]),
                                        _card_number(p[0]["identifier"])))


def _intake_blocker_target(blocked: dict) -> str:
    """The card the notice goes on: the blocked card's epic, else itself."""
    return (blocked.get("parent") or {}).get("identifier") or blocked["identifier"]


def intake_blocker_notice(blocker: dict, blocked: dict, *, titles: bool = True) -> str:
    """The one comment for a pair, written to standards/comms.md: purpose in the
    first sentence, the two ways on, one ask last. Business terms, no code.

    `titles` names each card by its title as well as its number. A title is
    somebody's text and can carry a path or a command, so the caller sends the
    notice with numbers alone when the plain-English check refuses it.
    """
    def named(card: dict) -> str:
        title = (card.get("title") or "").strip()
        ident = card["identifier"]
        return f"{ident} (\u201c{title}\u201d)" if titles and title else ident

    stop = blocker["identifier"]
    work = blocked["identifier"]
    lane = (blocked.get("state") or {}).get("name")
    if lane in QUEUE_LANES:
        epic = (blocked.get("parent") or {}).get("identifier")
        where = f"waiting in {lane} under {epic}, an epic already In Progress"
    else:
        where = f"already {lane}"
    return (
        f"🧹 {INTAKE_BLOCKER_OPENER}: {stop} holds up {work}\n\n"
        f"{named(blocker)} is still waiting in Intake, and it holds up "
        f"{named(blocked)}, which is {where}. Nothing has been moved.\n\n"
        f"Whether {stop} goes ahead of the queue is a person's call. "
        "Two ways to send it on:\n"
        f"- Raise {stop} to Urgent — the Urgent fast path then takes it to "
        "Planning without waiting for a groom batch, and Planning still reads "
        "it like any card.\n"
        f"- Approve {stop} in the next groom batch.\n\n"
        f"Until one of those happens, {work} waits. This is said once for this pair."
    )


def _intake_blocker_body(blocker: dict, blocked: dict) -> str:
    """The notice with titles when it reads as plain English, else without."""
    body = intake_blocker_notice(blocker, blocked)
    if planning_escalation.refusal(body) is None:
        return body
    return intake_blocker_notice(blocker, blocked, titles=False)


def _intake_pairs_said(target: str) -> set[tuple[str, str]]:
    """The (blocker, blocked) pairs already said on `target`, off its WHOLE
    thread — "never repeated" must hold on a busy epic too.

    Inside a sweep the default read already is the whole thread (the pass's
    cache never holds a partial one, DRE-3236), at no request for a card the
    board read carried. Only an answer as long as the window — one that could
    have been cut there — is read again whole.
    """
    bodies = linear_ops.comment_bodies(target)
    if len(bodies) >= linear_ops.COMMENT_WINDOW:
        bodies = linear_ops.comment_bodies(target, whole_thread=True)
    return {
        m.groups()
        for body in bodies
        for m in _INTAKE_BLOCKER_KEY.finditer(body or "")
    }


def report_intake_blockers() -> list[tuple[str, str]]:
    """Name each Intake card that blocks this repo's work in flow, once, and
    move nothing (DRE-4152).

    Every pass lists every pair in the run log, said already or said now, and
    ends with the count — so how many there are is visible without opening
    Linear. Returns the pairs as (blocker, blocked) identifiers.

    Raises whatever a Linear READ raises — `main` records it as a read
    failure, never as "no pairs". A notice that could not be posted is a write
    failure on the fail-loudly rail; the next pass finds the pair unsaid and
    tries again.
    """
    tag = INTAKE_BLOCKER_OPENER
    if _idle_pass:
        raise BoardIdle(_idle_pass[0])  # nothing of this repo's is in flow
    intake = [c for c in active_cards(INTAKE_LANE) if c["state"]["name"] == INTAKE_LANE[0]]
    working = active_cards(INTAKE_BLOCKED_LANES)
    if not intake or not working:
        print(f"{tag}: 0 Intake cards hold up work in flow — "
              f"{len(intake)} in Intake, {len(working)} in "
              f"{', '.join(INTAKE_BLOCKED_LANES)}, so nothing was read")
        return []
    cards = _intake_blocked_cards()
    pairs = _titled(intake_blocker_pairs(cards))
    said: dict[str, set[tuple[str, str]]] = {}
    for blocker, blocked in pairs:
        stop, work = blocker["identifier"], blocked["identifier"]
        target = _intake_blocker_target(blocked)
        if target not in said:
            said[target] = _intake_pairs_said(target)
        if (stop, work) in said[target]:
            print(f"{tag}: {stop} (Intake) holds up {work} "
                  f"({blocked['state']['name']}) — already said on {target}")
            continue
        try:
            full = linear_ops.cmd_comment(target, _intake_blocker_body(blocker, blocked))
        except linear_ops.LinearError as e:
            _write_failures.append(f"{tag}: {stop} holds up {work} — notice on {target}: {e}")
            print(f"ERROR: {tag}: could not say {stop} holds up {work} on {target}: {e}",
                  file=sys.stderr)
            continue
        if full is not None:
            # Linear refused the comment because the thread is full (DRE-3343):
            # nothing landed, so nothing is claimed — the next pass tries again.
            print(f"{tag}: {stop} (Intake) holds up {work} "
                  f"({blocked['state']['name']}) — NOT said on {target}: {full}")
            continue
        said[target].add((stop, work))
        print(f"{tag}: {stop} (Intake) holds up {work} "
              f"({blocked['state']['name']}) — said on {target} now")
    print(f"{tag}: {len(pairs)} pair(s) of an Intake card holding up work in flow "
          f"across {len(cards)} card(s) read — nothing moved, nothing labeled")
    return [(b["identifier"], w["identifier"]) for b, w in pairs]


def _intake_door_read(decision: str, read, *args, **kwargs):
    """The nodes of one door read for the Intake blocker report in `on`, or
    None when the door could not answer — the caller then reads the Linear
    copy. `linear-hold` raises BoardHeld: the phase is skipped this pass and
    Linear is not asked (item 34). `off` and `shadow` ask the door nothing."""
    if bureau_read.mode() != "on":
        return None
    try:
        read = _door_asked(decision, read, *args, **kwargs)
    except bureau_read.ReadUnknown as e:
        if e.skip:
            raise BoardHeld(e.reason) from e
        print(f"read-door: {decision} unknown ({e}) — read from Linear this pass")
        return None
    return list(read.nodes)


def _intake_blocked_cards() -> list[dict]:
    """The cards that could be blocked, with their relations read to the end
    (DRE-9308): the door's board of `INTAKE_BLOCKED_READ_LANES` at
    `scope=repo`, its single relation page completed from Linear
    (`complete_inverse_relations`), else the Linear copy of the same lanes,
    the whole team's, which reads a full page to the end itself."""
    cards = _intake_door_read("intake-blockers", bureau_read.board,
                              INTAKE_BLOCKED_READ_LANES, scope="repo", relations=True)
    if cards is None:
        # One comment a card: the report reads relations and labels alone.
        return door_reads.linear_board(INTAKE_BLOCKED_READ_LANES, comments=1,
                                       relations=True, lops=linear_ops)
    complete_inverse_relations(cards)
    return cards


def _titled(pairs: list[tuple[dict, dict]]) -> list[tuple[dict, dict]]:
    """`pairs` with each blocker's title, off ONE cards read of the blockers —
    the door's first, else the Linear copy's (DRE-9308). A relation names a
    blocker by identifier and lane alone, and the notice names it by title."""
    blockers = sorted({b["identifier"] for b, _ in pairs}, key=_card_number)
    if not blockers:
        return pairs
    nodes = _intake_door_read("intake-blocker-titles", bureau_read.cards, blockers,
                              relations=False)
    if nodes is None:
        nodes = door_reads.linear_cards(blockers, lops=linear_ops)
    titles = {n.get("identifier"): n.get("title") for n in nodes}
    return [({**b, "title": titles.get(b["identifier"]) or b.get("title")}, w)
            for b, w in pairs]


# --- branch ownership: ONE definition, three named questions (DRE-2426) ------
#
# "Does automation touch this branch?" used to be hand-written eight times
# across reconcile.py, merge-gate.yml, agent-fix.yml and linear-sync.yml — and
# the eight copies gave FOUR different answers. On 2026-08-12 four PRs
# (agent-bureau #2035/#2036/#2041, portico #270) sat up to ten hours holding
# real REQUEST_CHANGES verdicts because every layer skipped hand-named
# branches independently, INCLUDING this sweep, which exists to catch exactly
# that. The operator found them by eye, twice.
#
# Three questions, deliberately NOT collapsed into one predicate: merging them
# would silently widen each caller. `unstick_conflicts` must never hand a
# dependabot PR to the fix agent (no card to work, and Dependabot recreates
# its own conflicted PRs), so the narrow questions stay narrow. What changed
# is that each one is now NAMED and defined here, instead of spelled out at
# the call site where the next sweep copies it.
#
# `bot/standards-sync` is the nightly dreadnought-standards regeneration
# (DRE-2777). The merge gate merges it, so the broad question must say so —
# otherwise the sweep tells a PR "nothing is coming" on a branch the gate is
# actively merging. It stays OUT of the two narrow tuples for the same reason
# `dependabot/` does: no card to work, and no fix agent to hand it to. It is
# the LITERAL branch, not a `bot/` prefix — auto-merge is not a permission any
# future `bot/…` branch should inherit by name alone.
#
# The two scheduled jobs' own branches that joined it on the same terms
# (DRE-3879, CEO's signed answer 2026-09-15 13:12 PT: exactly two literal
# names, no wildcard) left with their jobs — the weekly catalog snapshot's
# with DRE-6049, the daily split ledger's with DRE-6056, once the planner
# derived the ledger from the console's record at plan time. Removing them
# narrows the list that answer set and contradicts nothing in it.
#
# `bot/onboard` joined on the same terms (DRE-7209): the onboarding process's
# routing pull requests, here and in agent-bureau, which the merge gate merges
# card-less. Broad tuple only — no card to work, no fix agent — and a literal
# name, as that answer allows. Its per-slug branches, `bot/onboard-<slug>`
# (DRE-8658), are owned through this entry's prefix match: `_has_prefix` asks
# `startswith`, so a separate `bot/onboard-` entry would change nothing. The
# merge gate admits that family by name and re-checks the slug.
#
# `bot/test-durations` joined on the same terms (DRE-7577): the nightly
# Pipeline Tests run re-measures config/unit-test-durations.json on it before
# the record falls under its 90% floor, and the merge gate merges it
# card-less. Broad tuple only, and a literal name.
CARD_BRANCH_PREFIXES = ("agent/",)
FIX_BRANCH_PREFIXES = ("agent/", "repair/")
PIPELINE_BRANCH_PREFIXES = (
    "agent/", "repair/", "dependabot/", "bot/standards-sync", "bot/onboard",
    "bot/test-durations",
)


def _has_prefix(head_ref: str | None, prefixes: tuple[str, ...]) -> bool:
    return (head_ref or "").lower().startswith(prefixes)


def card_branch(head_ref: str | None) -> bool:
    """A card's OWN branch (`agent/…`) — the narrowest question, and the one
    every sweep in this file used to ask inline."""
    return _has_prefix(head_ref, CARD_BRANCH_PREFIXES)


def fix_eligible(head_ref: str | None) -> bool:
    """A branch `agent-fix.yml` will act on: `agent/` or `repair/`."""
    return _has_prefix(head_ref, FIX_BRANCH_PREFIXES)


def pipeline_owns(head_ref: str | None) -> bool:
    """Will ANY automation touch this branch — merge gate, fix loop, sync?

    The broad question, asked by :func:`flag_unowned_prs`. False means the PR
    is invisible to the entire pipeline: no merge gate, no fix agent, no
    automatic Done, and — before DRE-2426 — no sweep to notice either.
    """
    return _has_prefix(head_ref, PIPELINE_BRANCH_PREFIXES)


#: Lines where the branch test may legitimately be spelled out, for the AST
#: guard in tests/test_pipeline_ownership.py. Empty on purpose: `_has_prefix`
#: uses a tuple, not a literal, so nothing needs an exemption. A new entry
#: here should be argued for, not added to make a test pass.
PIPELINE_OWNS_DEFINITION_LINES: frozenset[int] = frozenset()


def branch_card(head_ref: str) -> str | None:
    """The DRE-N a head ref carries (upper-cased), or None (repair/* etc.)."""
    m = _BRANCH_CARD.search(head_ref or "")
    return m.group(0).upper() if m else None


def card_parked_for_human(identifier: str) -> bool:
    """True if the card sits in either human queue (:data:`PARKED_STATES`) OR
    holds a hold the fix loop honors — a person owes it an action either way,
    so no fix agent may be dispatched for its PR. The hold is asked of
    `hold.respects(…, "fix-dispatch")` (DRE-6182): the labels and the comment
    window come back on the ONE read, so the stamp costs no request. Fails
    SAFE on an unreadable card: treat as parked (skip this sweep; the next one
    retries) rather than dispatch into a possibly-parked card.

    In `BUREAU_READ=on` the read is the door's first (DRE-8907): the same
    state, labels and fifty-comment window, at most `parked-check` old. An
    UNKNOWN, and `off` and `shadow`, read the door's Linear copy
    (`door_reads.linear_cards`, DRE-9308), and a Linear failure is still
    parked."""
    issue = _door_card("parked-check", identifier, comments=linear_ops.COMMENT_WINDOW)
    if issue is None:
        try:
            # The copy's window is the same fifty newest comments.
            found = door_reads.linear_cards([identifier], lops=linear_ops)
            issue = found[0] if found else {}
        except Exception as e:  # noqa: BLE001 — any Linear/transport error -> fail safe
            print(f"park-gate: could not read {identifier}: {e} — skipping dispatch")
            return True
    if ((issue.get("state") or {}).get("name")) in PARKED_STATES:
        return True
    return hold.respects(
        (issue.get("labels") or {}).get("nodes", []),
        card_comment_bodies(issue),
        "fix-dispatch",
    )


def fix_dispatch_blocked(pr: dict, *, red_checks=()) -> bool:
    """True when the PR's card is human-parked and the caller must NOT
    dispatch agent-fix for it. A ref with no card (repair/*, experiments)
    has no park state to consult and never blocks.

    A proof record (`agent/DRE-<n>-proof-record`) is blocked, before any
    Linear read (DRE-5927): its defects are rows only the proof run can
    observe again, and a fix agent sent at one can only establish that.
    The one exception is `red_checks`, which only the approved-but-red sweep
    passes: the checks `proof_dispatch.record_red_checks` says the record is
    red on (DRE-6571). A failed check is the fix agent's, for the check
    only, so the record refusal lifts and the human park is read as for any
    card. Imported here, not at the top: proof_dispatch imports this module."""
    import proof_dispatch  # noqa: PLC0415 — the import cycle above

    if proof_dispatch.proof_record_branch(pr.get("headRefName")):
        if not red_checks:
            print(
                f"park-gate: PR #{pr['number']} is a proof record — the proof run "
                "re-observes it, not the fix agent"
            )
            return True
        print(
            f"park-gate: PR #{pr['number']} is a proof record red on "
            f"{', '.join(red_checks)} — the fix agent has it, for the check only "
            "(DRE-6571)"
        )
    card = branch_card(pr.get("headRefName") or "")
    if card and card_parked_for_human(card):
        print(
            f"park-gate: PR #{pr['number']} card {card} is human-parked "
            f"({' / '.join(PARKED_STATES)} / {HOLD_LABEL}) — not dispatching agent-fix"
        )
        return True
    return False


def pr_for(identifier: str) -> dict | None:
    """The card's PR, looked up by HEAD BRANCH (agent/DRE-N-*), reads LOUD.

    Both reads raise ReconcileReadError on failure — acting on a 403 parsed
    as "no PR" is what falsely requeued healthy cards on 2026-06-28.

    Search by head branch first (`head:agent/DRE-N` matches branch-name
    tokens): an old card's PR must never fall off a list window and read as
    missing. The newest-100 scan survives ONLY as a fallback for search-index
    lag on a just-opened PR. Either way the \\b-anchored confirm keeps
    near-miss identifiers out (DRE-1034 vs DRE-10345), and among matches the
    highest PR number wins — the newest attempt; an older merged PR must not
    shadow a newer open one and flip the card to Done.

    Attribution and the newest-wins rule come from card_pr, the ONE predicate
    the run's own Report step now shares (DRE-2316) — this sweep and that step
    disagreeing about whether a card has a PR is the bug that requeued
    DRE-2316 onto a second agent.
    """
    # baseRefName: the content binding (DRE-2340) compares base...head —
    # without it verdict_bound has nothing to compare and the carry never
    # fires, so the In Review sweep would re-review every carried head.
    # isDraft: the review lane nudges no draft (DRE-6423).
    fields = "number,url,headRefName,state,comments,headRefOid,baseRefName,isDraft"

    def newest_match(out: str) -> dict | None:
        return card_pr.newest([
            pr for pr in json.loads(out or "[]")
            if card_pr.matches_card(pr.get("headRefName"), identifier)
        ])

    found = newest_match(gh_read(
        "pr", "list", "--repo", REPO, "--state", "all", "--limit", "30",
        "--search", f"head:agent/{identifier}", "--json", fields,
    ))
    if found:
        return found
    return newest_match(gh_read(
        "pr", "list", "--repo", REPO, "--state", "all", "--limit", "100",
        "--json", fields,
    ))


def agent_run_alive(identifier: str) -> bool:
    """True if the card's agent-task run is ACTUALLY still running — in which
    case the card is NOT dead, regardless of elapsed time, and the sweep must
    leave it alone (DRE-2032).

    Origin (2026-07-10 20:07–22:22Z, DRE-2023 on agent-bureau): three builds
    each ran ~45 minutes with real progress receipts on the card; the
    In-Progress-no-PR branch read the staleness as death, requeued the card,
    and the fresh dispatch CANCELLED the still-running build via the per-card
    concurrency group (run 29125285930 concluded cancelled at "Gate on agent
    result"). The dead-run cap then parked the card needs-human — the watchdog
    caused all three deaths it was counting.

    Detection, authoritative first:
      1. The newest 🧠 model-attempt heartbeat carries the run's URL
         (agent-task.yml posts it at Card → In Progress). Ask GitHub for THAT
         run's status: queued/in_progress/etc. → alive; completed → dead (a
         concluded run with no PR is the real requeue case, and a fresh
         receipt must not shadow it).
      2. When no run id is readable (legacy heartbeat, comment never posted)
         or the status read fails (API blip), fall back to receipts: a ⏳/🧠
         comment younger than the In Progress staleness window is proof of
         life without a GitHub call. The sweep's own 🪦/🧹/🚨 receipts never
         count. With neither signal the card is dead, exactly as before.
    """
    # Off the pass's board read (DRE-3236); one request only when the card was
    # not in it, or its inline window was full.
    nodes = linear_ops.comment_timeline(identifier)
    for node in reversed(nodes):  # newest → oldest: the CURRENT attempt's run
        body = (node.get("body") or "").lstrip()
        if not body.startswith(RUN_MARKER):
            continue
        m = _RUN_ID.search(body)
        if not m:
            break  # legacy heartbeat without a run URL — receipts decide
        # None = unreadable (the App token 403s here): the run is NOT provably
        # concluded, so it stays "alive" and no dead-run retry fires off a
        # fabricated answer. Recorded by gh_actions_read, so the sweep is red.
        status = gh_actions_read("api", f"repos/{REPO}/actions/runs/{m.group(1)}",
                                 "--jq", ".status")
        if status == "completed":
            return False  # concluded with no PR: the real dead-run case
        if status:
            return True  # queued / in_progress / waiting / … — a live run
        break  # unreadable status — receipts decide
    for node in reversed(nodes):
        body = (node.get("body") or "").lstrip()
        created = node.get("createdAt") or ""
        if (
            body.startswith(_LIFE_PREFIXES)
            and created
            and age_minutes(created) < STALE_MINUTES["In Progress"]
        ):
            return True
    return False


# ── The card's build run, BEFORE it has said anything (DRE-4830) ─────────────
# `agent_run_alive` above answers off the card's own `🧠 model-attempt`
# heartbeat, and already counts a `queued` run exactly as it counts an
# `in_progress` one. What it cannot see is a run that has posted NOTHING,
# because agent-task posts that heartbeat at "Card → In Progress" — after the
# runner is allocated. A run waiting for a runner is therefore indistinguishable
# from no run at all on the evidence the card carries.
#
# THE INCIDENT. On 2026-09-24 seven portico cards were promoted to Todo at
# 14:59 PT and dispatched; the mini was saturated all afternoon (78 jobs waiting
# at 17:00) and every run sat queued. Sixteen minutes later — the lane
# contract's Todo stall window — the nudge loop's Todo branch found each card
# still in Todo with no pull request, read that as no run, and re-dispatched six
# of them (`🧹 Reconcile: card sat in Todo with no run — re-dispatched.` on
# DRE-4518 and DRE-4519 at 22:15:5xZ, on DRE-4526 at 22:29:19Z). Five duplicates
# later skipped on the open-PR half of the duplicate guard, each having held a
# queue place and a runner slot; DRE-4518's started at 17:44, after its own
# PR #700 had merged at 17:24, and pushed a from-scratch second build onto the
# merged branch (the stranded commits of DRE-4828).
#
# So the question is asked of GITHUB instead, and the run is bound to the card
# by the one thing a queued run does carry: its job NAME, `bureau-card: <DRE-N>`
# (agent-task.yml, plan.yml's DRE-3223 convention). The match itself is
# `dedupe_dispatch`'s, not a second parse of the same string.

#: GitHub's statuses for a run that has not finished, from the ONE declaration
#: (`stranded_fix.IN_FLIGHT_STATUSES`). Listed rather than inverted off
#: `completed` for the reason declared there, and shared rather than restated so
#: `queued` can never come to mean one thing to the merge gate and another here.
IN_FLIGHT_STATUSES = stranded_fix.IN_FLIGHT_STATUSES

#: How many of the build workflow's recent runs the listing covers. One
#: workflow serves every card, so the window is repo-wide; the newest page is
#: where a run dispatched minutes ago lives, and `sibling_on_this_card` stops at
#: the first match so a busy repo cannot turn this into a jobs-API storm.
_BUILD_RUNS_PAGE = "50"

#: This sweep's unfinished build runs and their job names, memoised — the
#: question is about the WORKFLOW, so one listing answers every Todo card in the
#: pass (`_workflows_listing`'s rule, for the DRE-2929 reason). A FAILED read is
#: never memoised as data: `_build_runs_unreadable` remembers only that the
#: answer is unknown, so no later reader in the pass mistakes it for emptiness.
_build_runs: list | None = None
_build_runs_unreadable: str | None = None
_build_job_names: dict[str, list] = {}
#: Every run the same listing returned, finished or not, with when it was
#: created — the watchdog's dispatch time when a re-send's receipt never
#: reached Linear (DRE-5743). And the runs whose jobs could not be read, so an
#: unattributed run is never mistaken for another card's.
_build_runs_listed: list | None = None
_build_job_unreadable: set[str] = set()


def _build_runs_in_flight() -> list | None:
    """The build stub's runs GitHub says have NOT finished, newest first.

    `[{"id": "...", "status": "queued"}, ...]`, or **None when the answer could
    not be read** — which is not an empty list, and the caller fails closed on
    it exactly as every other Actions reader in this file does.

    A workflow that is provably ABSENT from the target repo is the third answer
    (DRE-2525/DRE-4378, `_actions_runs_busy`'s adjudication): no run of a file
    that does not exist can be in flight, so the sweep answers "none" and stays
    green rather than going red every fifteen minutes forever.
    """
    global _build_runs, _build_runs_unreadable, _build_runs_listed
    if _build_runs is not None:
        return _build_runs
    if _build_runs_unreadable is not None:
        return None
    workflow = build_workflow()
    args = ("run", "list", "--repo", REPO, "--workflow", workflow,
            "--limit", _BUILD_RUNS_PAGE, "--json",
            "databaseId,status,conclusion,createdAt")
    out, detail = _actions_read(args)
    if detail is not None:
        if workflow_on_default_branch(workflow) is False:
            print(
                f"build-run guard: {workflow} is not on {REPO}'s default branch "
                "— this repo has no build stub, so no build run can be in "
                "flight. Nothing to check, and nothing to report."
            )
            _build_runs, _build_runs_listed = [], []
            return _build_runs
        _note_actions_read_failure(args, detail)
        _build_runs_unreadable = detail
        return None
    if out is None:
        _build_runs_unreadable = f"gh run list --workflow {workflow} answered nothing"
        _read_failures.append(_build_runs_unreadable)
        return None
    try:
        runs = json.loads(out or "[]")
    except ValueError:
        _build_runs_unreadable = (
            f"unparseable run listing for {workflow}: {out[:200]!r}")
        _read_failures.append(_build_runs_unreadable)
        return None
    # A POSITIVE set, not `!= "completed"`. `agent_run_alive` may use the
    # negative form because it reads `gh api .../runs/<id> --jq .status`, where
    # the value is unambiguously the REST status. This reads `gh run list --json
    # status`, the same payload `_actions_runs_busy` filters positively, and a
    # positive set cannot mistake a CONCLUSION that arrived in that field for a
    # live run — which would refuse the card's re-dispatch forever.
    _build_runs_listed = [
        {"id": str(r.get("databaseId")), "status": str(r.get("status") or ""),
         "conclusion": str(r.get("conclusion") or ""),
         "createdAt": str(r.get("createdAt") or "")}
        for r in runs
        if isinstance(r, dict) and r.get("databaseId")
    ]
    _build_runs = [
        {"id": r["id"], "status": r["status"]}
        for r in _build_runs_listed
        if r["status"] in IN_FLIGHT_STATUSES
    ]
    return _build_runs


def _build_runs_recent() -> list | None:
    """Every run the build listing returned, newest first — finished ones too,
    each with its `createdAt` and `conclusion` — or None when the listing
    could not be read (DRE-5743). The same one read `_build_runs_in_flight`
    makes, so asking both costs one listing per sweep."""
    if _build_runs_in_flight() is None:
        return None
    return _build_runs_listed or []


def _build_run_job_names(run_id: str) -> list:
    """One build run's job names, memoised for the pass.

    Unreadable reads as no names, which makes the run UNATTRIBUTED rather than
    "not this card's" — the distinction matters only for the log, because an
    unattributed run cannot refuse anything, and that is the fail-open half the
    not-started branch needs: a run this guard could not attribute must never strand a
    card whose work has genuinely not started.
    """
    if run_id in _build_job_names:
        return _build_job_names[run_id]
    raw = gh_actions_read("api", f"repos/{REPO}/actions/runs/{run_id}/jobs")
    if raw is None:
        _build_job_unreadable.add(run_id)
    try:
        data = json.loads(raw) if raw else None
    except ValueError:
        data = None
    jobs = data.get("jobs") if isinstance(data, dict) else None
    names = [j.get("name") or "" for j in (jobs or []) if isinstance(j, dict)]
    _build_job_names[run_id] = names
    return names


def build_run_refusal(identifier: str) -> str:
    """Why this card must NOT be dispatched a second time right now, or ''.

    A log-ready sentence, in the shape `stranded_fix.lane_refusal` and
    `fix_agent_absent_hold` already use: the caller prints it and does nothing
    else. Empty means nothing GitHub knows about stops the dispatch — no run of
    this card's build workflow is queued, waiting, pending or in progress — and
    that emptiness is what keeps a genuinely stalled card moving.

    An UNREADABLE listing refuses, and the failure is already recorded, so the
    sweep exits red for the medic. Deferring one dispatch costs fifteen minutes
    and the next sweep asks again; dispatching off a fabricated empty listing is
    the incident this function exists to end.
    """
    runs = _build_runs_in_flight()
    if runs is None:
        return (
            f"whether a build run for {identifier} is already in flight could "
            f"not be read from GitHub ({build_workflow()}), so this sweep is not "
            "dispatching a second one — the next sweep asks again"
        )
    if not runs:
        return ""
    # The listing arrives mixed across every card the repo is building, so the
    # job names are what narrow it — and the scan short-circuits on the first
    # match, so the read budget is only ever spent in full when this card has no
    # run at all.
    found = dedupe_dispatch.sibling_on_this_card(
        runs, identifier, _build_run_job_names)
    if not found:
        return ""
    run = found[0]
    return (
        f"Agent Task run {run['id']} for {identifier} is {run['status']} — "
        f"https://github.com/{REPO}/actions/runs/{run['id']}"
    )


#: The plan stub's display name, the same in every repo (`dead_run`'s
#: `_STAGE_BY_WORKFLOW` relies on it too); `gh run list --workflow` resolves a
#: display name as readily as a filename. The second critic's review runs on
#: the same workflow under the same job name, so its runs are the epic's too.
PLAN_WORKFLOW_NAME = "Agent Plan"

#: The plan stub's newest runs and their job names, memoised for the pass
#: (DRE-8815): one listing answers every epic past the stall clock's age gate,
#: and two epics share the jobs reads. A failed read is never memoised as
#: data — `_plan_runs_unreadable` remembers only that it failed.
_plan_runs: list | None = None
_plan_runs_unreadable: str | None = None
_plan_job_names: dict[str, list] = {}


class PlanRunsUnreadable(Exception):
    """The plan stub's listing, or one run's jobs, could not be read."""


def _plan_actions_json(args: tuple[str, ...]):
    """One Actions read for the plan clock, parsed, or PlanRunsUnreadable.
    An empty answer is a failure too: on the quiet no-token path `gh()`
    discards the exit code, and a real listing is never empty text."""
    out, detail = _actions_read(args)
    if detail is None and not out:
        detail = "the read answered nothing"
    if detail is None:
        try:
            return json.loads(out)
        except ValueError:
            detail = f"an unparseable answer: {out[:200]!r}"
    raise PlanRunsUnreadable(detail)


def _plan_runs_listed() -> list:
    """The plan stub's newest runs, newest first, as
    `[{"id", "status", "conclusion", "updatedAt"}]`, or PlanRunsUnreadable."""
    global _plan_runs, _plan_runs_unreadable
    import promotion_stall  # noqa: PLC0415 — the stall clock's page size

    if _plan_runs is not None:
        return _plan_runs
    if _plan_runs_unreadable is not None:
        raise PlanRunsUnreadable(_plan_runs_unreadable)
    try:
        runs = _plan_actions_json((
            "run", "list", "--repo", REPO, "--workflow", PLAN_WORKFLOW_NAME,
            "--limit", str(promotion_stall.PLAN_RUNS_PAGE), "--json",
            "databaseId,status,conclusion,createdAt,updatedAt,url"))
        if not isinstance(runs, list):
            raise PlanRunsUnreadable(f"a listing that is not a list: {runs!r:.200}")
    except PlanRunsUnreadable as e:
        _plan_runs_unreadable = f"the {PLAN_WORKFLOW_NAME} run listing — {e}"
        raise PlanRunsUnreadable(_plan_runs_unreadable) from None
    _plan_runs = [
        {"id": str(r["databaseId"]), "status": str(r.get("status") or ""),
         "conclusion": str(r.get("conclusion") or ""),
         "updatedAt": r.get("updatedAt") or None}
        for r in runs if isinstance(r, dict) and r.get("databaseId")
    ]
    return _plan_runs


def _plan_run_job_names(run_id: str) -> list:
    """One plan run's job names, memoised for the pass, or PlanRunsUnreadable
    — never "no names", which would read as another card's run."""
    if run_id in _plan_job_names:
        return _plan_job_names[run_id]
    try:
        data = _plan_actions_json(("api", f"repos/{REPO}/actions/runs/{run_id}/jobs"))
    except PlanRunsUnreadable as e:
        raise PlanRunsUnreadable(f"run {run_id}'s jobs — {e}") from None
    jobs = data.get("jobs") if isinstance(data, dict) else None
    if not isinstance(jobs, list):
        raise PlanRunsUnreadable(f"run {run_id}'s jobs — no jobs in the answer")
    names = [j.get("name") or "" for j in jobs if isinstance(j, dict)]
    _plan_job_names[run_id] = names
    return names


def newest_plan_run(epic: str):
    """The newest run of the plan stub whose jobs name `epic`, as a
    `promotion_stall.PlanRun`, or None when none of the listed runs does.
    PlanRunsUnreadable when the listing or a jobs read failed. The match is
    `dedupe_dispatch`'s, the one parse of the `bureau-card:` job name."""
    import promotion_stall  # noqa: PLC0415

    found = dedupe_dispatch.sibling_on_this_card(
        _plan_runs_listed(), epic, _plan_run_job_names)
    if not found:
        return None
    run = found[0]
    return promotion_stall.PlanRun(run["id"], run["status"], run["conclusion"],
                                   run["updatedAt"])


QA_BOT_LOGIN = "agent-bureau-qa-bot"


def is_qa_bot_comment(comment: dict) -> bool:
    """True iff the PR comment was AUTHORED by the qa-bot App (DRE-1998).

    The verdict reads below previously trusted any comment whose BODY
    mentioned "QA Critic" — a forged comment (worker bot, human) could
    suppress the In Review re-review nudge (card stalls in In Review) or read as
    APPROVE to the approved-but-red sweep (spurious agent-fix dispatches).
    Merge was never at risk — merge-gate enforces authorship itself
    (DRE-1987) — this closes the stall/waste vector.

    Login shape: reconcile's comments come from `gh pr list --json
    comments` (GraphQL-backed), where a GitHub App's author.login carries
    NO "[bot]" suffix — "agent-bureau-qa-bot", unlike the REST user.login
    "agent-bureau-qa-bot[bot]" merge-gate reads. The suffix is stripped
    before comparing so either payload shape matches; a literal
    "agent-bureau-qa-bot[bot]" compare would match NOTHING here and wedge
    every In Review card in review churn.

    Why a literal login instead of merge-gate's app-slug derivation:
    merge-gate learns the slug from the qa-bot token it mints in order to
    merge; reconcile mints only the WORKER bot token (reconcile.yml) and
    never acts as the qa-bot, so deriving the slug would mean minting a
    qa-bot token solely to learn its own name. If the App is ever renamed
    this fails CLOSED and visibly: reconcile sees no verdict and re-nudges
    qa-review (fresh-review churn on the card), never a merge.
    """
    login = (comment.get("author") or {}).get("login") or ""
    return login.removesuffix("[bot]") == QA_BOT_LOGIN


def critic_comments(pr: dict) -> list[dict]:
    """The PR's QA Critic comments, oldest→newest — counting ONLY comments
    authored by the qa-bot App. Forged critic comments are invisible (not
    merely non-approving), so a forged trailing comment can never shadow or
    mask a genuine verdict (DRE-1998).

    The comment RECORD, not just its body, because a caller that has to know
    WHEN the newest verdict landed (redispatch_standing_verdicts) must not
    re-derive this predicate to get at `createdAt` — one implementation of
    "which comment is the critic's latest word", or the two readers can
    disagree about which comment that is.
    """
    return [
        c
        for c in pr.get("comments", [])
        if is_qa_bot_comment(c) and "QA Critic" in (c.get("body") or "")
    ]


def verifier_comments(pr: dict) -> list[dict]:
    """The PR's QA Verifier comments, oldest→newest — the same qa-bot-only
    filter as critic_comments, so a forged FAIL is invisible (DRE-1998).

    The marker must OPEN the first line (merge_gate.opens_with_marker), not
    merely appear: the critic, the Verifier and the merge gate's status note
    all post as the qa-bot, so a later note mentioning the Verifier would
    otherwise become its "newest word" and mask a standing FAIL. It is the
    same comment agent-fix's fetch step picks (DRE-5229)."""
    return [
        c
        for c in pr.get("comments", [])
        if is_qa_bot_comment(c)
        and merge_gate.opens_with_marker(c.get("body"), merge_gate.VERIFIER_MARKER)
    ]


def critic_comment_bodies(pr: dict) -> list[str]:
    """Bodies of the PR's QA Critic comments, oldest→newest (critic_comments)."""
    return [c.get("body") or "" for c in critic_comments(pr)]


def has_verdict(
    pr: dict,
    head_content_id: str | None = None,
    pr_commit_shas=frozenset(),
) -> bool:
    """True iff the latest qa-bot-authored QA Critic comment is a verdict
    that BINDS the PR's current head — by SHA (`@<full-sha>`, DRE-1990) or,
    when the head has moved but the PR's own contribution has not, by
    CONTENT (DRE-2340). Forged/non-qa-bot comments are invisible
    (DRE-1998).

    An unbound verdict (legacy/neutral comment with no SHA) or one bound to
    an older commit whose content no longer matches is NOT a verdict:
    merge-gate ignores those fail-closed, so nudging merge-gate would spin
    forever. Returning False routes the In Review re-nudge to qa-review
    instead, producing a fresh, bound verdict — this is also the automatic
    one-time re-review path for APPROVEs posted before DRE-1990 shipped.

    `head_content_id` is the id of the PR's own contribution at its current
    head (head_content_id_for), and `pr_commit_shas` the sha set of the PR's
    own commit record (pr_commit_shas_for) — together the four conditions
    merge_gate.carries_content applies, applied BY that function. Omitted =
    SHA binding only, which is exactly the pre-DRE-2340 answer.

    Both records, not just the content id (the review finding on this PR):
    a sweep that carried on content alone disagreed with the gate on any
    content-preserving head rewrite — the gate refused the carry for want
    of condition 4, so it waited for a fresh review, while this sweep read
    the PR as healthy and nudged the GATE instead of qa-review. Nothing
    ordered the review, every 15 minutes, forever. Applying the same four
    conditions routes that state back to qa-review, and one fresh review
    unsticks it with no human in the loop.

    The binding itself is read through merge_gate / verdict_content — trap
    4: there is ONE implementation, and DRE-1998 already had to fix an
    independent copy of a verdict read once.
    """
    bodies = critic_comment_bodies(pr)
    if not bodies:
        return False
    line = merge_gate.first_line(bodies[-1])
    sha = merge_gate.verdict_sha(line)
    if not sha:
        return False
    if sha == (pr.get("headRefOid") or ""):
        return True
    return merge_gate.carries_content(
        line, sha, head_content_id, pr_commit_shas
    )


def head_content_id_for(pr: dict) -> str | None:
    """The content id of the PR's own contribution at its current head, or
    None when it cannot be proved (DRE-2340).

    Costs one compare read, so callers ask for it ONLY when the cheap SHA
    binding has already failed — the common case (a verdict bound to the
    head) spends nothing. `baseRefName` must be in the PR listing's --json
    fields or there is nothing to compare against and the carry silently
    never fires; verdict_bound() is the paired reader.
    """
    base = pr.get("baseRefName")
    head = pr.get("headRefOid")
    if not base or not head:
        return None
    raw = gh("api", f"repos/{REPO}/compare/{base}...{head}")
    if not raw:
        return None  # unreadable — never act on fabricated data (DRE-2034)
    try:
        payload = json.loads(raw)
    except ValueError:
        return None
    return verdict_content.content_id(payload)


def pr_commit_shas_for(pr: dict) -> frozenset:
    """The sha set of the PR's own commit record — the carry's condition 4,
    read exactly as merge-gate.yml reads it (DRE-2340).

    Costs one read, and like head_content_id_for it is paid ONLY on the
    stale-sha path that already pays a compare read; the common case (a
    verdict bound to the head) spends nothing. An unreadable record yields
    the empty set, which carries_content refuses — fail closed, and the
    sweep then routes the nudge to qa-review (a fresh review), never to a
    gate that would wait for one nobody ordered.
    """
    number = pr.get("number")
    if not number:
        return frozenset()
    raw = gh("api", f"repos/{REPO}/pulls/{number}/commits?per_page=100")
    if not raw:
        return frozenset()  # unreadable — never act on fabricated data
    try:
        payload = json.loads(raw)
    except ValueError:
        return frozenset()
    return merge_gate.commit_shas(payload)


def verdict_bound(pr: dict) -> bool:
    """has_verdict, resolving the content binding from GitHub's own compare
    and commit records when the SHA binding is stale (DRE-2340).

    Without this the sweep would fight the gate: after a base merge into
    the branch (the fix agent reconciling a conflict; the gate's own
    `update-branch` — on any behind branch before DRE-2416, and since
    DRE-4912 only on an order-sensitive fork) the standing verdict still binds the PR's
    content, the gate is about to merge on it, and reconcile would spend a
    re-review (In Review nudge) or report a false "a fresh review is needed" on
    the card (crashed-review recovery) roughly every 15 minutes.

    Both records are resolved because the gate applies both; a sweep that
    honoured a carry the gate refuses reports a stalled PR as healthy (see
    has_verdict). The content id is resolved first and short-circuits: no
    id means no carry under any commit record, so the second read is never
    paid on the common truncated/blipped compare."""
    if has_verdict(pr):
        return True
    head_content_id = head_content_id_for(pr)
    if not head_content_id:
        return False
    return has_verdict(pr, head_content_id, pr_commit_shas_for(pr))


def standing_verdict(comments: list[dict], marker: str, head: str) -> str:
    """What the newest of `comments` (critic_comments / verifier_comments)
    says, for the review-nudge receipts that name what stands on `head` in
    plain words (DRE-5231): its token — APPROVE, REQUEST_CHANGES, PASS, FAIL,
    SKIP — when it names `head`; the token and the commit it names when that
    is an earlier one; else "none".

    The earlier commit is spelled out rather than dropped: verdict_bound also
    carries a verdict across a head change by content (DRE-2340), and a
    receipt reading "critic none" while the sweep nudges the gate on that very
    APPROVE told a person the opposite of the truth. Whether the carry holds is
    verdict_bound's call, not this one's — the receipt says only which commit
    the verdict was written about. Read through merge_gate's grammar, so a
    quoted verdict is inert and a forged one is already gone from
    `comments`."""
    if not comments or not head:
        return "none"
    line = merge_gate.first_line(comments[-1].get("body") or "")
    sha = merge_gate.verdict_sha(line)
    token = merge_gate.verdict_token(line, marker)
    if not sha or not token:
        return "none"
    if sha == head:
        return token
    return f"{token} from earlier head {sha[:7]}"


def _review_nudge_key(tag: str, head: str) -> str:
    """What a review-lane nudge receipt carries for `tag` on `head` — the one
    spelling the receipt writes and the count reads (DRE-5231). The opening
    parenthesis keeps `review-nudge` from matching `review-nudge-cap`."""
    return f"{tag} @{head} ("


def review_nudges_spent(card: dict, tag: str, head: str) -> int:
    """How many `tag` nudges this head has had: the card's own receipts carrying
    the tag AND the head sha, off the comments the sweep already holds — no
    request (DRE-5231). A new commit is a new key, so it re-arms the budget,
    the CRASHED_REVIEW_RETRY_CAP shape. The window is the card's fifty newest
    comments, so the count can only read low, never high.

    Only the receipts after the newest draft notice for this head count
    (DRE-6423): a pull request marked ready restarts its budget at the same
    head, and one never seen as a draft counts every receipt."""
    key = _review_nudge_key(tag, head)
    bodies = card_comment_bodies(card)
    noticed = _review_nudge_draft_index(bodies, head)
    return sum(1 for body in bodies[noticed + 1:] if key in body)


def _review_nudge_draft_index(bodies: list[str], head: str) -> int:
    """The index of the newest draft notice for `head` in `bodies` (oldest →
    newest), or -1 when there is none (DRE-6423)."""
    key = f"{REVIEW_NUDGE_DRAFT_KEY} @{head}"
    for index in range(len(bodies) - 1, -1, -1):
        if key in bodies[index]:
            return index
    return -1


def review_nudge_draft_standing(card: dict, head: str) -> bool:
    """A draft notice for `head` stands on the card newer than its newest
    review or gate receipt for that head, so the draft is already said
    (DRE-6423). One with a receipt after it no longer stands: the pull
    request was ready since, and a second trip to draft is said again."""
    bodies = card_comment_bodies(card)
    noticed = _review_nudge_draft_index(bodies, head)
    if noticed < 0:
        return False
    keys = (_review_nudge_key(REVIEW_NUDGE_KEY, head),
            _review_nudge_key(GATE_NUDGE_KEY, head))
    return not any(key in body for body in bodies[noticed + 1:] for key in keys)


#: What the merge gate's hold note opens with, after its ⏸️ badge
#: (scripts/evaluate_and_merge.sh: `Merge gate: declined @<sha> — <reason>`).
#: Its first line is what the review-cap question quotes (DRE-6181).
GATE_HOLD_NOTE_MARKER = "Merge gate: declined"


def gate_hold_note_line(pr: dict) -> str | None:
    """The first line of the gate's newest hold note on the pull request, or
    None. Read off the comments the sweep already holds, qa-bot only and
    anchored on the first line, so a person quoting the note is not it."""
    for comment in reversed(pr.get("comments") or []):
        body = comment.get("body") or ""
        if is_qa_bot_comment(comment) and merge_gate.opens_with_marker(
            body, GATE_HOLD_NOTE_MARKER
        ):
            return merge_gate.first_line(body)
    return None


#: The gate's hold note's first line, after its badge: the head it was posted
#: at and the reason (scripts/evaluate_and_merge.sh's HOLD_LINE).
_GATE_HOLD_NOTE_RE = re.compile(
    rf"{GATE_HOLD_NOTE_MARKER} @(?P<sha>[0-9a-f]+) — (?P<reason>.*)")


def stacked_base_hold(pr: dict) -> str | None:
    """The base the gate holds this pull request on, when its newest hold
    note is condition B's AT the head and the pull request is still based on
    the branch it names — or None (DRE-8503).

    The gate holds a stacked pull request until it is retargeted, and a
    re-trigger cannot retarget it, so the review lane spends none of the
    head's budget on one: no gate nudge, no receipt, no cap, no park. A
    stack can wait on its parent for hours, and three sweeps at the cap
    would otherwise ask the CEO a review-cap question that is not his. Once
    the base moves — GitHub retargets the child when the parent merges with
    --delete-branch, and the head does not move — the note names a base the
    pull request no longer has, and the nudge resumes at the head's unspent
    budget. The UNKNOWN hold is not this one: a re-read can answer it."""
    line = gate_hold_note_line(pr)
    head = pr.get("headRefOid") or ""
    found = _GATE_HOLD_NOTE_RE.search(line or "")
    if not (found and head and found.group("sha") == head):
        return None
    base = merge_gate.stacked_base_named(found.group("reason"))
    if not base or base != pr.get("baseRefName"):
        return None
    return base


def critic_token(pr: dict) -> str | None:
    """The newest critic verdict's token — APPROVE, REQUEST_CHANGES — whatever
    commit it names, or None (DRE-6650). Whether it binds the head is
    verdict_bound's call; standing_verdict's `APPROVE from earlier head` is a
    receipt string, never a reading to test by prefix."""
    verdicts = critic_comments(pr)
    if not verdicts:
        return None
    return merge_gate.verdict_token(
        merge_gate.first_line(verdicts[-1].get("body") or ""),
        merge_gate.CRITIC_MARKER)


def proof_record_owned_by_proof_run(card: dict, pr: dict, tag: str,
                                    critic: str) -> bool:
    """Is this a proof record the proof run's re-run branch owns (DRE-6406,
    DRE-6650)? When it is, say so in one line and answer True: the review
    lane writes nothing on it — no nudge, no receipt, no hold, no question,
    no park.

    The contract with `proof_dispatch.rerunning`, in both files: a proof
    record the critic sent back at its head, or one whose `APPROVE` is bound
    to the head and which the gate's note declines at that head as not
    proven, is the proof run's.

      * Sent back: `critic` is `review_standing`'s reading, and only its
        exact `REQUEST_CHANGES` counts. No gate re-trigger can change a
        record nothing has amended, and the fix agent is kept off it
        (`fix_dispatch_blocked`).
      * Declined as not proven: `tag` is GATE_NUDGE_KEY — verdict_bound
        holds, written at the head or carried to it (DRE-2340) — the newest
        critic verdict's token is `APPROVE`, and `proof_dispatch.not_proven_at`
        reads the gate's decline at the head: the dispatcher's own reader, so
        the two halves cannot read the note differently.

    Every other record keeps the nudge and the cap: an `APPROVE` with no
    gate note at the head, a decline for another reason, a conflict, a red
    check (DRE-6571's approved-but-red sweep sends the fix agent) and a
    record with no verdict at its head, which still reaches a person at the
    cap — that is how a critic that never answers is found. Imported here,
    not at the top: proof_dispatch imports this module, and the branch rule
    lives in its leaf."""
    import proof_record  # noqa: PLC0415 — see fix_dispatch_blocked

    if not proof_record.proof_record_branch(pr.get("headRefName")):
        return False
    head = pr.get("headRefOid") or ""
    if critic == "REQUEST_CHANGES":
        trigger = f"the critic sent back at {head[:7]}"
    elif tag == GATE_NUDGE_KEY and critic_token(pr) == "APPROVE":
        import proof_dispatch  # noqa: PLC0415 — proof_dispatch imports this module

        if not proof_dispatch.not_proven_at(pr, head):
            return False
        trigger = f"the critic approved and the gate declined as not proven at {head[:7]}"
    else:
        return False
    print(
        f"review-nudge: {card['identifier']} PR #{pr['number']} is a proof record "
        f"{trigger} — the proof run's re-run branch owns it (proof_dispatch.py) "
        "on the critic's send-back or the gate's not-proven decline; no nudge, "
        "no hold, no park"
    )
    return True


def waiting_proof_off_pr(card: dict, pr: dict | None) -> str | None:
    """The first line of the hold a waiting proof sits under, `proof_record._cut`
    to 120, when its record pull request was closed while it waits — or None
    (DRE-8438).

    It answers only when all three hold, judged in this order so that only
    the last can cost a request:

      * the card's title is a proof's (`proof_and_demo.is_proof`);
      * `pr`, the pull request `pr_for` found, is CLOSED and not merged, on a
        proof-record branch (`proof_record.proof_record_branch`);
      * the card carries at least one open `🔬 proof-waiting` hold, read the
        way `_proof_wait_clock` reads them (`_proof_open_holds`).

    The record pull request opens only when the record can merge, and the
    proof run and the sweep close one whose proof still waits (DRE-8441,
    DRE-8452). Such a card is not a dead run: the hold says what it waits on,
    and the proof dispatcher re-runs it from its branch. A proof card with no
    open hold is not answered for — nothing says what it waits on — and is
    judged as before. A thread that cannot be read raises
    `ReconcileReadError`. `proof_record` is imported here, not at the top:
    proof_dispatch imports this module."""
    import proof_record  # noqa: PLC0415 — the branch rule, spelled once

    if not proof_and_demo.is_proof(card.get("title")):
        return None
    if pr is None or card_pr.pr_state(pr) != "CLOSED":
        return None
    if not proof_record.proof_record_branch(pr.get("headRefName")):
        return None
    holds = _proof_open_holds(card)
    if not holds:
        return None
    return proof_record._cut(holds[0][0], 120)


def hand_review_nudge_to_person(
    card: dict, pr: dict, tag: str, critic: str, verifier: str,
    rerun_jobs: tuple = (),
) -> None:
    """REVIEW_NUDGE_CAP is spent on this head: dispatch nothing, hold the card
    In Review for the operator, and ask (DRE-5231, DRE-6181, DRE-6841,
    DRE-9459).

    The writes, in order, each once:

      1. the hold — HOLD_LABEL and its `🔒 hold: reason=review-cap-spent`
         stamp bound to the head (`hold.apply`). held() skips the card on
         every later sweep and fix_dispatch_blocked() keeps the fix agent's
         dispatches off its pull request;
      2. the question on the card — `review_cap_question.compose` over the
         evidence in hand, in the one Green Light format (DRE-3893);
      3. the same question on the pull request as a fix-loop blocker
         (`review_cap_question.pr_blocker`, through `_post_pr_note`), so a
         person's Operator decision has a blocker to answer — without one,
         `fix_context.operator_decision` reads nothing.

    No lane is written. Until DRE-9459 a code pull request's card was then
    parked In Review → Green Light, the CEO's queue; the stop is the
    operator's to clear, so the card now stays In Review under the hold, as
    a proof record's has since DRE-6841. The way back is a new head: the
    holds lane lifts the stamp (DRE-6180, DRE-6273), and the card is already
    in the lane the review resumes in, so the lift moves nothing. A card
    parked in Green Light before DRE-9459 still comes back to In Review on
    a new head (`hygiene_holds.RETURNS`).

    Once per head: the key on a worker-bot comment of the pull request, with
    the label on the card, means nothing is written again — a held, asked
    card is a finished hold, whatever lane it is in. A person who lifts the
    label with the head unmoved is re-held; the question and the blocker are
    not repeated.

    A hold that stopped part-way — the run died, a Linear write raised, or
    the blocker did not post — leaves the card held In Review, where the
    nudge loop skips it. main() comes back here for every card held In
    Review under the stamp (`review_cap_park_unfinished`), and this writes
    only what is missing: a blocker that did not post is posted on the next
    sweep, and nothing moves.

    Never on a proof record the proof run's re-run branch owns — sent back
    by the critic at its head, or approved and declined by the gate there as
    not proven (`proof_record_owned_by_proof_run`, DRE-6406, DRE-6650): the
    loop does not come here for one, and neither does the held-card path
    finishing an older hold.

    Every other proof record (`agent/DRE-<n>-proof-record`) at the cap — no
    critic verdict at the head, a decline for another reason, a verdict the
    carry cannot bind — is held the same way (DRE-6841), and its question
    and blocker are `review_cap_question`'s proof-record variant.

    `rerun_jobs` names the jobs the cap re-ran once on this head and found
    still not green (`review_cap_rerun`, DRE-9191); the question's Finding
    says so. Empty, the question is as it was.
    """
    if proof_record_owned_by_proof_run(card, pr, tag, critic):
        return
    import proof_record  # noqa: PLC0415 — see proof_record_owned_by_proof_run

    record = proof_record.proof_record_branch(pr.get("headRefName"))
    ident = card["identifier"]
    number = pr["number"]
    head = pr.get("headRefOid") or ""
    if not head:
        # The stamp is bound to the head: with none, the hold cannot be said
        # once. Say nothing rather than every fifteen minutes.
        print(f"review-nudge: {ident} PR #{number} came back with no head sha — "
              "leaving the park to the next sweep")
        return
    if REVIEW_NUDGE_CAP <= 0:
        print(
            "review-nudge: REVIEW_NUDGE_CAP is 0 — the cap is off; "
            f"{ident} PR #{number} gets no re-trigger and goes to a person"
        )
    else:
        print(
            f"review-nudge: {ident} PR #{number} spent {REVIEW_NUDGE_CAP} "
            f"{tag} re-triggers on {head} — handing to a person"
        )
    asked = any(
        is_worker_bot_comment(c)
        and f"{REVIEW_NUDGE_CAP_KEY} @{head}" in (c.get("body") or "")
        for c in pr.get("comments") or []
    )
    labeled = any(
        (lbl.get("name") or "").lower() == HOLD_LABEL
        for lbl in (card.get("labels") or {}).get("nodes") or []
    )
    if asked and labeled:
        print(f"review-nudge: {ident} already held and asked for {head} — not repeating")
        return
    # On the door's reading, the lane is confirmed live BEFORE the first write
    # (item 33), as hand_dead_run_to_planner does: a hold must never land on a
    # card that has already left the review lane.
    if not _door_lane_still(card, labels_absent=() if labeled else (HOLD_LABEL,)):
        return
    if not labeled:
        hold.apply(ident, "review-cap-spent", head, "reconcile.py")
    notice = f"🚨 {REVIEW_NUDGE_CAP_KEY} PR #{number} @{head}:"
    told = any(notice in body for body in card_comment_bodies(card))
    if not (told and asked):
        key = _review_nudge_key(tag, head)
        receipts = [
            node for node in linear_ops.window_nodes(card.get("comments"))
            if key in (node.get("body") or "")
        ]
        first = receipts[0].get("createdAt") if receipts else None
        evidence = dict(
            card=ident, pr_number=number, head=head, tag=tag, critic=critic,
            verifier=verifier, spent=len(receipts),
            hours=age_minutes(first) / 60 if first else 0.0,
            gate_note_line=(gate_hold_note_line(pr)
                            if tag == GATE_NUDGE_KEY else None),
            cap=REVIEW_NUDGE_CAP,
        )
        if rerun_jobs:
            evidence["rerun_jobs"] = tuple(rerun_jobs)
        if told:
            print(f"review-nudge: {ident} already asked on the card for {head}")
        else:
            review_question = (
                review_cap_question.compose_proof_record(**evidence) if record
                else review_cap_question.compose(**evidence))
            linear_ops.cmd_comment(ident, review_question)
        if not asked:
            review_blocker = (
                review_cap_question.pr_blocker_proof_record(**evidence)
                if record else review_cap_question.pr_blocker(**evidence))
            if not _post_pr_note(number, review_blocker):
                print(f"review-nudge: {ident} PR #{number} blocker did not post — "
                      "held In Review; the next sweep posts it")
                return
    # DRE-6841, DRE-9459: the stop is the operator's to clear — the card stays
    # In Review under the hold, and no lane is written.
    what = "a proof record" if record else "a code pull request"
    print(f"review-nudge: {ident} PR #{number} is {what} at the cap — "
          "held In Review for the operator, not parked")


def review_cap_park_unfinished(card: dict) -> str | None:
    """The head a `review-cap-spent` hold is stamped on, when the card is still
    in the review lane under it; else None (DRE-6181).

    `hand_review_nudge_to_person` writes the hold first and the blocker
    last, and moves no lane (DRE-6841, DRE-9459): a card held In Review for
    the operator is a finished hold, and the card alone cannot tell it from
    one that stopped part-way — the run died, or the blocker did not post.
    The nudge loop skips a held card, so this is how main() finds it: its
    head is answered here, and `hand_review_nudge_to_person`, reading the
    pull request, finds it held and asked and writes nothing — or writes
    what is missing, the blocker included, and still moves nothing. Asked
    only of a card held() already answered, so its comments are read no
    earlier than before. A card parked in Green Light before DRE-9459 is
    not in the review lane, and is the holds lane's to return on a new head.

    Two costs follow from holding a code card here rather than parking it,
    and both are intended. main() looks its pull request up (`pr_for`) on
    every sweep for as long as the hold stands — one GitHub search per held
    card per pass, as a held proof record has cost since DRE-6841. And a
    lookup that fails lands on `_read_failures` and exits the sweep red for
    the medic, where a card parked in Green Light was never read: an unread
    held card is one whose missing blocker nobody would post.
    """
    if (card.get("state") or {}).get("name") != REVIEW_LANE:
        return None
    labels = (card.get("labels") or {}).get("nodes") or []
    bodies = card_comment_bodies(card)
    if hold.reason_of(labels, bodies) != "review-cap-spent":
        return None
    return hold.read_stamp(bodies)["at"]


class CapRerun(NamedTuple):
    """`review_cap_rerun`'s answer (DRE-9191). `handled`: the cap re-ran the
    head's runs or waits on them, and this pass writes nothing more on the
    card. Otherwise the question goes, and `rerun_jobs` names each job the
    cap re-ran once on this head that is still not green, for its Finding."""

    handled: bool
    rerun_jobs: tuple = ()


#: The question goes as it did before DRE-9191.
_CAP_ASK = CapRerun(False)
#: Nothing is written on this pass; the next one reads again.
_CAP_WAIT = CapRerun(True)

#: How the cap's note names what it re-ran (DRE-9191): a CI run by the
#: `(run <id>)` after its jobs, the Verify run by its own words. The second
#: pass reads the run ids back off the note.
_CAP_RERUN_CI = re.compile(r"\(run (\d+)\)")
_CAP_RERUN_VERIFY = re.compile(r"the Verify run (\d+)")


def _cap_rerun_noted(card: dict, head: str) -> tuple[list, int | None] | None:
    """The CI run ids and the Verify run id the newest `review-nudge-cap-rerun
    @<head>` note names, or None when the card carries no note for `head`."""
    key = f"{REVIEW_NUDGE_CAP_RERUN_KEY} @{head}"
    for body in reversed(card_comment_bodies(card)):
        if key in body:
            verify = _CAP_RERUN_VERIFY.search(body)
            return ([int(i) for i in _CAP_RERUN_CI.findall(body)],
                    int(verify.group(1)) if verify else None)
    return None


def _cap_read_run(run_id) -> dict | None:
    """GitHub's record of one workflow run, or None when it could not be read
    — on the Actions read `_tend_canceled_runs` uses."""
    out, detail = _actions_read(("api", f"repos/{REPO}/actions/runs/{run_id}"))
    try:
        run = json.loads(out) if detail is None and out else None
    except ValueError:
        run = None
    return run if isinstance(run, dict) else None


def _verify_run_at_head(sha: str) -> dict | None:
    """The newest `verify.yml` run at `sha`, as `gh run list --json` gives it,
    or None when the listing cannot be read or finds no run — read the way
    `_crashed_review_run_at_head` reads the critic's. A repository with no
    Verify stub has no run to find, so a failed read is said and not recorded:
    no Verify run is re-runnable, and the question goes as before."""
    out, detail = _actions_read((
        "run", "list", "--repo", REPO, "--workflow", VERIFY_WORKFLOW,
        "--commit", sha, "--limit", "20",
        "--json", "databaseId,status,conclusion,createdAt,attempt",
    ))
    if detail is not None:
        print(f"review-nudge-cap-rerun: the {VERIFY_WORKFLOW} runs at "
              f"{sha[:7]} could not be read ({detail}) — no Verify run is re-run")
    try:
        runs = json.loads(out) if detail is None and out else []
    except ValueError:
        runs = []
    runs = [r for r in runs if isinstance(r, dict)
            and str(r.get("databaseId") or "").isdigit()] if isinstance(runs, list) else []
    if not runs:
        return None
    return max(runs, key=lambda r: r.get("createdAt") or "")


def _not_green(check_runs) -> list:
    """The head's finished check runs whose conclusion the gate does not count
    as green (`merge_gate.GREEN_CONCLUSIONS`)."""
    return [c for c in check_runs or () if isinstance(c, dict)
            and c.get("status") == "completed"
            and (c.get("conclusion") or "") not in merge_gate.GREEN_CONCLUSIONS]


def _cap_still_red(card: dict, pr: dict, head: str, ci: list,
                   verify: int | None) -> CapRerun:
    """The second pass at the cap (DRE-9191): the note stands, so nothing is
    re-run again on this head. While a run it names is still going, nothing
    is written; once every one has finished, the question goes, naming each
    job still not green in them."""
    ident, number = card["identifier"], pr["number"]
    records = {}
    for run_id in [*ci, *([verify] if verify else [])]:
        run = _cap_read_run(run_id)
        if run is not None and run.get("status") != "completed":
            print(f"review-nudge-cap-rerun: {ident} PR #{number} run {run_id} "
                  f"re-run at the cap is still {run.get('status') or 'going'} — "
                  "nothing written this pass")
            return _CAP_WAIT
        records[run_id] = run
    checks = _head_check_runs(head)
    named: list = []
    for check in _not_green(checks or ()):
        if canceled_check.run_of(check) in ci:
            named.append(str(check.get("name") or f"job {check.get('id')}"))
    if verify and (checks is None or (records.get(verify) or {}).get("conclusion")
                   not in merge_gate.GREEN_CONCLUSIONS):
        named.append(f"the Verify run {verify}")
    if checks is None:
        # The head's checks could not be read: the runs are named instead.
        named[:0] = [f"run {i}" for i in ci]
    named = list(dict.fromkeys(named))
    print(f"review-nudge-cap-rerun: {ident} PR #{number} was re-run once at the "
          f"cap on {head[:7]}, and {', '.join(named) or 'nothing it re-ran'} "
          "is still not green — the question goes")
    return CapRerun(False, tuple(named))


def review_cap_rerun(card: dict, pr: dict, tag: str) -> CapRerun:
    """Before the gate's cap asks a person, re-run what was stopped rather
    than failed (DRE-9191).

    agent-bureau #4663, 2026-11-03: the critic approved head e911378, CI run
    41708617138 lost only `Console backend shard 3` to a cancel, `Console
    backend (pytest)` was red only because it sums that shard, and Verify run
    41708617694 finished three times without posting a verdict. The cap spent
    three nudges over 6.3 h and asked the CEO whether "the red check" was to
    be fixed. There was nothing to fix and nothing for him to decide.

    Asked only when `tag` is GATE_NUDGE_KEY (a critic verdict is bound to the
    head), the newest critic verdict is APPROVE, and the pull request is not
    a proof record (those stay the operator's, DRE-6841). The readings are
    the approved-but-red sweep's (DRE-3072, DRE-6780, DRE-7018): the head's
    check runs (`_head_check_runs`), split by `canceled_check.split`, and the
    log of every `cancelled` and `failure` check in each run `split` puts in
    `unknown` (`_read_job_log`). Such a run is re-runnable when it has
    finished and no log shows a failed test. The newest `verify.yml` run at
    the head is re-runnable when it finished `failure`, `timed_out` or
    `cancelled` (`_REVIEW_CRASH_CONCLUSIONS`) and no verifier verdict is
    bound to the head. A Verify run whose own job was canceled is both, and
    is re-run once and named as the Verify run.

    When every non-green check belongs to a re-runnable run, each is re-run
    once (`gh run rerun <id> --failed`, through `gh_dispatch`) and one note
    names the jobs and run ids — no hold, no question, no blocker, no park. A
    re-run GitHub refuses is recorded on `_write_failures`; when none went
    through, the question goes. The answer is `_CAP_ASK`, the question as
    before, for a failed test in a log, a log or a run record that could not
    be read, a `timed_out` check, a red check outside a re-runnable run, a
    verifier FAIL, or a run under a held receipt (`canceled_check.held_at`)
    `canceled_check.HELD_HOURS` old or more. It is `_CAP_WAIT`, nothing
    written, while a run or the Verify run is still going, or under a held
    receipt younger than that.

    Once per head, on its own count: the note carries
    `review-nudge-cap-rerun @<head>`, read off the card, and neither of
    `canceled_check`'s two receipts is read as that count —
    by the cap, hours after the cancel, the run is past the attempt
    `canceled_check.decide` re-runs. With the note standing, `_cap_still_red`
    answers. A new head re-arms it, as it does the nudge budget."""
    import proof_record  # noqa: PLC0415 — see proof_record_owned_by_proof_run

    head = pr.get("headRefOid") or ""
    if (not head or tag != GATE_NUDGE_KEY or critic_token(pr) != "APPROVE"
            or proof_record.proof_record_branch(pr.get("headRefName"))):
        return _CAP_ASK
    ident, number = card["identifier"], pr["number"]
    noted = _cap_rerun_noted(card, head)
    if noted is not None:
        return _cap_still_red(card, pr, head, *noted)

    def ask(why: str) -> CapRerun:
        print(f"review-nudge-cap-rerun: {ident} PR #{number} @{head[:7]} — {why}; "
              "the question goes")
        return _CAP_ASK

    def wait(why: str) -> CapRerun:
        print(f"review-nudge-cap-rerun: {ident} PR #{number} @{head[:7]} — {why}; "
              "nothing written this pass")
        return _CAP_WAIT

    _tag, _critic, verifier = review_standing(pr)
    if verifier == "FAIL":
        return ask("the verifier failed this head")
    checks = _head_check_runs(head)
    if checks is None:
        return ask("the head's check runs could not be read")
    not_green = _not_green(checks)
    if not not_green:
        return ask("no check on the head is red")
    limits = _collateral_limits(checks)
    failed_inside = _failed_inside(pr, checks, limits)
    split = canceled_check.split(checks, limits, failed_inside)
    worker = [{"body": c.get("body") or "", "createdAt": c.get("createdAt")}
              for c in pr.get("comments") or [] if is_worker_bot_comment(c)]
    now = datetime.now(UTC)
    rerun: dict = {}
    waits: list = []
    for run_id, run_checks in split.unknown.items():
        if run_id is None:
            return ask("a canceled check has no workflow run to re-run")
        held = canceled_check.held_at(worker, head, run_id)
        if held is not None:
            if held is canceled_check.HELD_UNTIMED or (
                    now - held < timedelta(hours=canceled_check.HELD_HOURS)):
                waits.append(f"run {run_id} is held off its runner service")
                continue
            return ask(f"run {run_id} was held {canceled_check.HELD_HOURS} or more "
                       "hours ago and is an operator's")
        run = _cap_read_run(run_id)
        if run is None:
            return ask(f"run {run_id} could not be read")
        if run.get("status") != "completed":
            waits.append(f"run {run_id} is still {run.get('status') or 'going'}")
            continue
        jobs = []
        for check in run_checks:
            name = str(check.get("name") or f"job {check.get('id')}")
            conclusion = check.get("conclusion")
            if conclusion not in (canceled_check.CANCELLED, canceled_check.FAILURE):
                return ask(f"{name!r} concluded {conclusion}")
            tests = failed_inside.get(check.get("id"))
            if tests is None:
                text, why = _read_job_log(check)
                if text is None:
                    return ask(f"the log of {name!r} could not be read ({why})")
                tests = canceled_check.failed_tests(text)
            if tests:
                return ask(f"{name!r} shows a failed test: {', '.join(tests)}")
            jobs.append(name)
        rerun[run_id] = jobs
    verify_id = going_verify = None
    found = _verify_run_at_head(head)
    if found is not None:
        if found.get("status") != "completed":
            going_verify = int(found["databaseId"])
            waits.append(f"Verify run {going_verify} is still "
                         f"{found.get('status') or 'going'}")
        elif (found.get("conclusion") in _REVIEW_CRASH_CONCLUSIONS
              and verifier not in ("PASS", "FAIL", "SKIP")):
            verify_id = int(found["databaseId"])
            # Its own job may be the canceled one, so `split` named it too:
            # it is re-run once, and noted as the Verify run.
            rerun.pop(verify_id, None)
    for check in not_green:
        owner = canceled_check.run_of(check)
        if owner in rerun or (owner is not None and owner == verify_id):
            continue
        if owner in split.unknown or (owner is not None and owner == going_verify):
            continue  # waited on
        return ask(f"{check.get('name')!r} concluded {check.get('conclusion')} "
                   "outside any run the cap re-runs")
    if waits:
        return wait(", ".join(waits))
    went_ci, went_verify = {}, None
    for run_id in [*rerun, *([verify_id] if verify_id else [])]:
        try:
            gh_dispatch("run", "rerun", str(run_id), "--failed", "--repo", REPO)
        except ReconcileWriteError as e:
            _write_failures.append(
                f"review-nudge-cap-rerun: re-running run {run_id} on PR "
                f"#{number} was refused: {e}")
            print(f"ERROR: review-nudge-cap-rerun: re-running run {run_id} on PR "
                  f"#{number} was refused ({e})", file=sys.stderr)
            continue
        if run_id == verify_id:
            went_verify = run_id
        else:
            went_ci[run_id] = rerun[run_id]
    if not went_ci and went_verify is None:
        return ask("no re-run went through")
    ran = [f"{', '.join(f'`{j}`' for j in jobs)} (run {run_id})"
           for run_id, jobs in went_ci.items()]
    if went_verify is not None:
        ran.append(f"the Verify run {went_verify}, which finished without "
                   "posting a verdict")
    linear_ops.cmd_comment(
        ident,
        f"🧹 Reconcile: {REVIEW_NUDGE_CAP_RERUN_KEY} @{head} — the merge-gate "
        f"re-trigger budget is spent on PR #{number}, and nothing holding the "
        f"merge failed: {'; '.join(ran)}. The sweep re-ran each once, failed "
        "and canceled jobs only, rather than ask a person about a check with "
        "nothing in it to fix. If a job is still not green once these runs "
        "finish, the question goes to Green Light; while one is still going, "
        "nothing more is said. Said once per commit (DRE-9191).",
    )
    print(f"review-nudge-cap-rerun: {ident} PR #{number} @{head[:7]} re-ran "
          f"{len(went_ci) + (went_verify is not None)} run(s) at the cap — no hold, "
          "no question, no park")
    return CapRerun(True)


# DRE-6414: the lane the growth question is created in — the CEO's "needs you"
# queue. The QUESTION goes there, on a card of its own; the epic never does,
# because a Green Light epic stops promoting its children and a move back to
# In Progress reads as a fresh green light.
EPIC_GROWTH_LANE = "Green Light"
# Where the sweep closes a question the CEO answered.
EPIC_GROWTH_CLOSED_LANE = "Done"


def ask_epic_growth_question(epic: str, report: dict) -> str:
    """The epic has grown past the size the CEO approved: ask him, once, on a
    card of its own in Green Light, and record the asking on the epic
    (DRE-6414).

    The card is CREATED in Green Light in the one write that mints it, as the
    fleet-outage card is created in Triage (DRE-5292): `no-code` and no
    `agent:*` role, so no run is ever dispatched for it, and no parent — a
    child of the epic would be one more card in it, and would be promoted.
    Its description is `epic_growth.body`, the three declared lines, which
    name every card it has and the cards still open (DRE-6501) — the count it
    crossed on. The epic stays In Progress and keeps promoting: nothing is
    paused, labeled or held.

    The marker is the `open` line on the epic's growth record, and while it
    stands nothing is asked again. A card created on a pass that died, or
    whose record write was contended, carries no line yet — so an open card
    by this epic's title prefix that no line names is that card, and is
    recorded rather than asked twice. Returns the question card.
    """
    approved, running, still_open = report["approved"], report["current"], report["open"]
    asked = mid_epic._now()
    named = {q["id"] for q in report.get("questions") or []}
    found = linear_ops.find_open_prefix(epic_growth.title_prefix(epic))
    if found and found["identifier"] not in named:
        question = found["identifier"]
        print(f"epic-growth: {epic} question {question} was created and never "
              "recorded — recording it, not asking twice")
    else:
        issue = linear_ops.create_card(
            epic_growth.title(epic, approved, running),
            epic_growth.body(epic, approved, running, report.get("joined") or [],
                             still_open=still_open),
            repo_slug=REPO_SLUG,
            labels=(linear_ops.NO_CODE_LABEL,),
            lane=EPIC_GROWTH_LANE,
        )
        question = issue["identifier"]
    recorded = mid_epic.refresh_epic_growth(linear_ops, epic, question={
        "id": question, "asked": asked, "at": running,
        "status": mid_epic.QUESTION_OPEN, "settled": None,
    })
    if recorded.get("contended"):
        print(f"epic-growth: {epic} question {question} not recorded on the "
              f"epic — {recorded['contended']}; the next sweep records it")
    print(f"epic-growth: {epic} grew past its green light — approved at "
          f"{approved} cards, running {running}, {still_open} still open; "
          f"asked {question} in {EPIC_GROWTH_LANE}")
    return question


def settle_epic_growth_question(epic: str, question: dict,
                                approved: int | None) -> str | None:
    """Read the CEO's answer to the open growth question and act on it
    (DRE-6414). Returns the outcome, or None while the question is open.
    `approved` is the size the question was asked against, for the
    amendment's line.

    One read of the question card's thread, the whole of it, and his newest
    signed comment since it was asked decides (`epic_growth.answer`, the
    qualifying rule `green_light_reply` uses):

      * `re-approve` — the card is closed `Done` under one closing comment
        and the record's line becomes `re-approved`, so the next question is
        measured from the count he answered at. The epic stays In Progress.
      * `split` — a mid-epic amendment is filed on the epic
        (`mid_epic.discovery`), which moves it to Planning for a re-plan
        along its seam; then the card closes the same way and the line
        becomes `split`.
      * his words neither rule reads, or a console answer that was refused or
        could not be checked — left for a person, with one line, and nothing
        is asked again.
      * no answer, and the card has left Green Light — closed, canceled or
        dragged anywhere by hand: the question is withdrawn. Nothing is moved
        or posted; the record's line changes, and the next question is
        measured from the count this one was asked at.

    The closing comment is read back off the thread before anything is
    written: a pass that filed the amendment and stopped before settling the
    record files no second one, and posts no second comment.
    """
    import green_light_reply  # noqa: PLC0415 — the CEO's declared Linear ids

    ident = question["id"]
    nodes, viewer = linear_ops._thread_and_viewer(
        ident, "body", "user", "createdAt", whole=True)
    voices = spoken_thread.voices(nodes, viewer, card=ident)
    outcome = epic_growth.answer(nodes, voices, green_light_reply.ceo_user_ids(),
                                 after=question["asked"])
    now = mid_epic._now()
    if outcome == epic_growth.UNREADABLE:
        print(f"epic-growth: {epic} question {ident} answered in words this "
              "cannot read — left")
        return None
    if outcome is None:
        lane = (linear_ops.get_issue(ident, fresh=True).get("state") or {}).get("name")
        if lane in mid_epic.GREEN_LIGHT_LANES:
            return None
        mid_epic.refresh_epic_growth(linear_ops, epic, question=dict(
            question, status=mid_epic.QUESTION_WITHDRAWN, settled=now))
        print(f"epic-growth: {epic} question {ident} left {EPIC_GROWTH_LANE} "
              f"({lane}) unanswered — withdrawn at {question['at']} cards")
        return mid_epic.QUESTION_WITHDRAWN
    closed = any(epic_growth.CLOSING_MARK in (node.get("body") or "") for node in nodes)
    if outcome == epic_growth.SPLIT and not closed:
        mid_epic.discovery(
            linear_ops, epic, kind=mid_epic.AMENDMENT,
            because=epic_growth.split_because(
                approved if approved is not None else "an unknown size",
                question["at"], ident),
        )
    if not closed:
        linear_ops.cmd_comment(ident, epic_growth.closing_comment(
            outcome, epic=epic, running=question["at"], at=_pt(now)))
    linear_ops.cmd_state(ident, EPIC_GROWTH_CLOSED_LANE)
    status = (mid_epic.QUESTION_RE_APPROVED if outcome == epic_growth.RE_APPROVE
              else mid_epic.QUESTION_SPLIT)
    mid_epic.refresh_epic_growth(linear_ops, epic, question=dict(
        question, status=status, settled=now))
    print(f"epic-growth: {epic} question {ident} answered {outcome} at "
          f"{question['at']} cards — closed")
    return status


def review_standing(pr: dict) -> tuple[str, str, str]:
    """`(tag, critic, verifier)` on the pull request's head: which budget the
    review lane spends — the merge gate's when a critic verdict is bound to
    the head, the review's when none is — and the verdicts standing on it."""
    head = pr.get("headRefOid") or ""
    tag = GATE_NUDGE_KEY if verdict_bound(pr) else REVIEW_NUDGE_KEY
    critic = standing_verdict(critic_comments(pr), merge_gate.CRITIC_MARKER, head)
    verifier = standing_verdict(
        verifier_comments(pr), merge_gate.VERIFIER_MARKER, head)
    return tag, critic, verifier


def hand_dead_run_to_planner(card: dict, dead: int, bodies: list[str]) -> bool:
    """The dead-run cap is reached on a card with no pull request: hand it to
    the planner once on this budget, and hold it the second time (DRE-6186).

    Both of main()'s no-PR caps call this — In Progress with no live run and
    the rescue route spent, and the review lane with its pull request gone —
    so a card cannot be handed off by one path and held by the other. The
    answer is `dead_run.decide`'s, the rule the Report step's cap asks too
    (DRE-6178). What the sweep sees is always the silent death — no pull
    request, no blocker note — so it passes no class flag; the classes of the
    earlier deaths its count includes ride on the receipt as their first
    lines, for the planner to read, and never branch the decision.

    `replan`: the decision's body, which opens `hold.DEAD_SPLIT_MARK`, then
    Planning from the lane the card is in. No label. The receipt carries no
    budget tag, so the next death on this budget still counts, finds the mark
    through `split_tried`, and holds; `dead-run-budget-reset` makes the
    planner tryable once more.

    `hold`: the label and its `🔒 hold:` stamp (`hold.apply`), the `--park`
    move to `QUEUE_LANE`, and the lane's `🚨 held-for-human` receipt, worded as it
    always was.

    A card the read door's board put here is read live once before either
    write (`_door_lane_still`). False when nothing was written, or the park
    was refused.
    """
    ident = card["identifier"]
    lane = (card.get("state") or {}).get("name") or ""
    decision = dead_run.decide(
        dead,
        split_tried=dead_run.split_tried(bodies),
        deaths=dead_run.death_lines(bodies),
        footprint=plan_footprint.footprint_section(card.get("description") or "") or "",
        run_url="",
        cap=REQUEUE_CAP,
    )
    # On the door's reading, the lane is confirmed live BEFORE the first
    # write (item 33): a hold label must never land on a card the park then
    # refuses to move, and a hand-off must not post on a card that left.
    if not _door_lane_still(card, labels_absent=(HOLD_LABEL,)):
        return False
    replan = decision.action == "replan"
    if not replan:
        hold.apply(ident, "dead-run-cap", "none", "reconcile.py")
        # --park: a deliberate HOLD-cap park (DRE-1403). Without it the
        # DRE-1885 building-card guard would re-route this In Progress →
        # Backlog move to Todo and re-loop forever.
        if linear_ops.cmd_state(
            ident, QUEUE_LANE, "--park", **_door_guard(card)
        ) is False and _door_guard(card):
            return False
    # ONE post for the three bodies: config/pipeline-acts.json names this
    # site by the two lanes' hold phrases, kept verbatim. The hand-off goes up
    # BEFORE the move, so the mark the medic and `split_tried` read is on the
    # card by the time it is in Planning; the hold receipt goes up after the
    # park, as it always did.
    linear_ops.cmd_comment(ident, decision.comments[0] if replan else (
        f"🚨 held-for-human: {REVIEW_LANE} with no PR after {dead} "
        f"requeues — parked in {QUEUE_LANE} with the '{HOLD_LABEL}' label "
        "so the sweep stops looping. A human must split/fix the card "
        "and clear the label to retry."
        if lane == REVIEW_LANE else
        f"🚨 held-for-human: agent keeps dying with no PR (hung or "
        f"silent) after {dead} requeues — parked in {QUEUE_LANE} with the "
        f"'{HOLD_LABEL}' label so the sweep stops looping. A human must "
        "split/fix the card and clear the label to retry."
    ))
    if replan:
        linear_ops.cmd_advance(ident, "Planning", lane)
        print(f"dead-run: {ident} at the cap ({dead}) — handed to Planning once")
    return True


def build_started(card: dict) -> bool:
    """Has this card's build started in the lane it is in now? (DRE-7108)

    STARTED means a start receipt — the build run's `🧠 model-attempt`
    comment, posted at its `Card → In Progress` step — newer than the card's
    newest entry into its current lane. A receipt from an earlier trip through
    the lane says nothing about this one.

    No receipt in the window answers False without the lane's history, so the
    common not-started card costs no request. With one, the entry time is read
    off Linear's history (`linear_ops.lane_history`, one request); a card whose
    history holds no entry into the lane was created there, and its creation
    is the entry. A history read that fails raises `ReconcileReadError`: an
    unreadable answer is neither started nor not.
    """
    receipts = [
        _moment(node.get("createdAt"))
        for node in linear_ops.window_nodes(card.get("comments"))
        if (node.get("body") or "").lstrip().startswith(RUN_MARKER)
    ]
    receipts = [at for at in receipts if at is not None]
    if not receipts:
        return False
    ident = card["identifier"]
    lane = (card.get("state") or {}).get("name") or ""
    try:
        moves = linear_ops.lane_history(ident)
    except Exception as e:  # noqa: BLE001 — any Linear/transport error is unread
        raise ReconcileReadError(
            f"lane history of {ident}: {e} — whether its build started is unknown"
        ) from e
    entered = next(
        (move.get("createdAt") for move in moves
         if ((move.get("toState") or {}).get("name")) == lane),
        card.get("createdAt"),
    )
    entered_at = _moment(entered)
    return entered_at is None or max(receipts) > entered_at


def runner_line_held_since(card: dict) -> str | None:
    """When the console put this card on the runner line, while that hold
    stands; None otherwise (DRE-7108).

    The card's NEWEST runner-line comment by `createdAt`, matched by the
    console's `RECEIPT_RE` (`RUNNER_LINE_RE`), decides: `held` and younger
    than `RUNNER_LINE_HELD_MINUTES` stands. `released`, `dropped`, an older
    hold, or no runner-line comment at all does not. Read off the window the
    board read carried, so it costs nothing.
    """
    newest = None
    for node in linear_ops.window_nodes(card.get("comments")):
        match = RUNNER_LINE_RE.match((node.get("body") or "").lstrip())
        at = _moment(node.get("createdAt"))
        if match and at is not None and (newest is None or at > newest[0]):
            newest = (at, match.group(2), node["createdAt"])
    if newest is None or newest[1] != "held":
        return None
    if age_minutes(newest[2]) >= RUNNER_LINE_HELD_MINUTES:
        return None
    return newest[2]


def redispatch(card: dict) -> bool:
    """Re-fire the card's repository_dispatch; True ONLY on confirmed success.

    Callers MUST gate their "re-dispatched" receipt on the return value — the
    old silent gh() meant a 403'd dispatch still told the CEO the card was
    restarted (the DRE-1254 false-receipt class, DRE-2034). A failure is
    recorded so the sweep run goes red for medic.

    Runs under the default App token on purpose: the dispatches API needs
    contents:write, which the App token holds — GH_DISPATCH_TOKEN (the
    stub's github.token) is contents:read and exists only for
    `gh workflow run` (actions:write), so gh_dispatch would 403 here.

    The dispatch itself is `plan_run.fire`, shared with `review_rerun.py
    dispatch` — one payload, one event rule, one place to fix. (It was shared
    with the wave's turns too, until DRE-3659 and DRE-3664 found those were
    the second of two dispatches for one lane entry.) What stays here is the
    sweep's half: a failure lands in the write ledger, so the run goes red
    for medic.

    The re-fire is a BUILD (DRE-7108): the event is named outright as
    `plan_run.EXECUTE_EVENT`, never left to the labels. Its one caller is the
    nudge loop's not-started branch, whose cards are `wip_base`'s and so never
    an epic; left to the labels, a one-off wearing `agent:planner` would be
    sent to the planner, whose workflow moves it back to Planning.
    """
    ok, err = plan_run.fire(card, REPO, event=plan_run.EXECUTE_EVENT)
    if not ok:
        _write_failures.append(err)
        print(f"ERROR: {err}", file=sys.stderr)
    return ok


def redeliver_rescued_work(identifier: str, bodies: list[str]) -> bool:
    """Hand an undelivered rescue to the delivery workflow; True if it went.

    THE RE-CHECK THE INCIDENT WAS PROMISED (DRE-3262). On 2026-09-06 the
    DRE-3165 run's rescue was refused with 400 on both of its own fresh mints,
    the work went into `rescue-DRE-3165.patch`, and the card's last comment said
    the PR state could not be read "so this run is NOT being recorded as a dead
    agent — the reconcile sweep will re-check". The sweep's re-check is the
    In-Progress-no-PR branch in main(), and all it could see was an absent pull
    request: it requeues, which rebuilds from nothing work that already exists
    (~90 minutes and the run's cost again).

    So it reads the ARTIFACT FACT first, off the card's own
    `rescue-push-failed` marker — the artifact and the run holding it — and
    dispatches the delivery instead of a fresh agent. Never off a pull-request
    listing: that read is the one that failed, and it answered the opposite of
    the truth.

    BOUNDED, like every dispatch at a vendor boundary (DRE-1921). One attempt
    per card: if a delivery was already dispatched and the card still has no
    pull request, the follow-up did not work and rebuilding is the only remedy
    left — this returns False and the caller's requeue proceeds exactly as
    before. The `rescue-delivery-dispatched` receipt is both the record and the
    counter, so nothing dispatches in a loop.

    A refused dispatch is also False (DRE-1254: a receipt claiming a re-trigger
    that 403'd is worse than none) and is recorded, so the sweep run goes red
    for the medic.
    """
    marker = deliver_rescue.pending_delivery(bodies)
    if marker is None:
        return False
    try:
        prior = linear_ops.count_comments(identifier, deliver_rescue.DISPATCH_TAG)
    except linear_ops.LinearError as e:
        # Unreadable is not zero: dispatching again could be the second, third
        # or tenth attempt. Fall through to the requeue the card would have had.
        print(f"ERROR: could not count {identifier}'s delivery attempts: {e}",
              file=sys.stderr)
        return False
    if prior:
        print(
            f"rescue delivery: {identifier} was already handed to "
            f"{deliver_rescue.delivery_workflow(REPO)} and still has no pull "
            f"request — the artifact route did not work, so the card takes the "
            f"ordinary requeue from here"
        )
        return False
    workflow = deliver_rescue.delivery_workflow(REPO)
    try:
        gh_dispatch(*deliver_rescue.dispatch_argv(
            REPO, run_id=marker.run_id, card=identifier,
            artifact=marker.artifact,
        )[1:])
    except ReconcileWriteError as e:
        _write_failures.append(str(e))
        print(f"ERROR: could not dispatch {workflow} for {identifier}: {e}",
              file=sys.stderr)
        return False
    _surface_once(
        identifier, deliver_rescue.DISPATCH_TAG,
        f"🚚 {deliver_rescue.DISPATCH_TAG}: this card's work is in artifact "
        f"{marker.artifact} on run {marker.run_id} and never reached GitHub, so "
        f"the sweep dispatched `{workflow}` to download it, apply it on a fresh "
        f"branch and open the pull request. NOT requeued: a fresh agent would "
        f"rebuild work that already exists.",
    )
    print(f"rescue delivery: dispatched {workflow} for {identifier} "
          f"(run {marker.run_id}, artifact {marker.artifact})")
    return True


#: A card's inverse relations, as the sweep's batched reads ask for them
#: (DRE-5379). The page counts EVERY relation type — `related`, `duplicate`,
#: `blocks` — so a card with many `related` links loses blockers off its end:
#: live on 2026-09-30, DRE-4580's page carried 11 of its 13 `blocks` relations
#: and DRE-5136's 11 of 16. So the page says whether it is full, and a full one
#: is read to the end by `complete_inverse_relations`. Twenty, not more: every
#: card on the board pays for this page in the batched reads' node weight, and
#: almost none of them fill it. `board_snapshot` reads this one number.
INVERSE_PAGE = 20

#: How many further pages one card's relations are read for, and how deep
#: each is — Linear's own maximum. Twenty plus three hundred relations; a card
#: past that is a card whose blockers the sweep says it does not know.
INVERSE_TOPUP_PAGES = 3
INVERSE_TOPUP_PAGE = 100

INVERSE_RELATIONS_GQL = """inverseRelations(first: %d) {
               pageInfo { hasNextPage endCursor }
               nodes { type issue { identifier state { name } } }
             }""" % INVERSE_PAGE

_INVERSE_TOPUP_QUERY = """query($id: String!, $after: String) { issue(id: $id) {
             inverseRelations(first: %d, after: $after) {
               pageInfo { hasNextPage endCursor }
               nodes { type issue { identifier state { name } } }
             } } }""" % INVERSE_TOPUP_PAGE

#: Set once a top-up read is refused by the quota, for the rest of the pass:
#: more requests against a spent bucket cannot answer and deepen it (DRE-1921).
#: Dropped by `reset_sweep_cards()`.
_inverse_topup_refused: list[str] = []


def complete_inverse_relations(cards: list[dict]) -> None:
    """Read every card whose relation page came back FULL to the end, in place
    (DRE-5379).

    A card whose page is not full costs nothing. One that is costs one request
    per hundred further relations, up to `INVERSE_TOPUP_PAGES`. A card still
    full after that, or whose read failed, keeps `hasNextPage: True` — which
    `prose_blockers.relations_unknown` reads as UNKNOWN, and the gates neither
    refuse nor promote it. Never raises: this runs inside the reads every gate
    takes its candidates from, and one card's relations must not cost the rest
    of the board its sweep.
    """
    for card in cards:
        page = card.get("inverseRelations")
        if not isinstance(page, dict) or not prose_blockers.relations_unknown(card):
            continue
        identifier = card.get("identifier")
        if _inverse_topup_refused:
            print(
                f"inverse-relations: {identifier}'s relation page is full and not "
                f"read to the end — the quota is spent ({_inverse_topup_refused[0]}); "
                "its blockers are UNKNOWN this sweep",
                file=sys.stderr,
            )
            continue
        nodes = list(page.get("nodes") or [])
        after = (page.get("pageInfo") or {}).get("endCursor")
        if not after:
            nodes = []  # no cursor to resume from: read the set from its start
        more_pages, failed = True, False
        try:
            for _ in range(INVERSE_TOPUP_PAGES):
                data = linear_ops.gql(_INVERSE_TOPUP_QUERY, {"id": identifier, "after": after})
                rest = ((data or {}).get("issue") or {}).get("inverseRelations") or {}
                nodes.extend(rest.get("nodes") or [])
                info = rest.get("pageInfo") or {}
                more_pages = info.get("hasNextPage") is True
                after = info.get("endCursor")
                if not more_pages or not after:
                    break
        except linear_ops.LinearRateLimited as e:
            _inverse_topup_refused.append(str(e) or type(e).__name__)
            more_pages, failed = True, True
            print(
                f"inverse-relations: could not read the rest of {identifier}'s "
                f"relations — the quota refused it ({e}); no further card's is "
                "read this sweep, and their blockers are UNKNOWN",
                file=sys.stderr,
            )
        except Exception as e:  # noqa: BLE001 — unknown, said, and the sweep goes on
            more_pages, failed = True, True
            print(
                f"inverse-relations: could not read the rest of {identifier}'s "
                f"relations ({e}) — its blockers are UNKNOWN this sweep",
                file=sys.stderr,
            )
        card["inverseRelations"] = {
            "pageInfo": {"hasNextPage": more_pages, "endCursor": after},
            "nodes": nodes,
        }
        if more_pages and not failed:
            print(
                f"inverse-relations: {identifier} holds more than "
                f"{len(nodes)} inverse relation(s) and was not read to the end — "
                "its blockers are UNKNOWN this sweep",
                file=sys.stderr,
            )


def backlog_children(
    only: list[str] | None = None, *, from_linear: bool = False,
) -> list[dict]:
    """EVERY Queued card, not the first page of them (DRE-2681).

    promote_ready() picks its candidates from this list, so an unpaginated page
    made "every Queued card" mean "the first 100 Linear happened to return" —
    126 of the 226 cards on the 2026-08-26 census were not promotion
    candidates, and nothing said so.

    `children(first: 1)` is selected for `card_is_epic` (DRE-3044): the gate
    asks whether a card has ANY children, so one node answers it, and reading a
    field the query never fetched would report "no children" for every epic on
    the board.

    `priority` is selected for the promotion order (DRE-6567): `promote_ready`
    takes Urgent cards first, and this read is where it learns which those are.

    `only` — identifiers — narrows the read to those cards, still in Queued,
    in one request (DRE-3236): the merge path asks for the merged card's own
    dependents and nothing else. Same node shape, so the gate that reads them
    cannot tell the two apart. An empty scope reads nothing.

    The comment window is handed to the pass's read cache, as the active read's
    is (DRE-3236).

    THE READ DOOR (Stage 2 #6a): in `on` the cards come from the door — the
    whole queue as `/board?lanes=<every name in QUEUE_LANES>&relations=1`, a
    named set as `/cards?ids=` kept to the ones still in Queued — in the same
    node shape, and a door that cannot answer whole falls back to the Linear
    read below.
    Every card served this way is door-decided: its promotion re-reads its
    predicate live before it writes (`live_promotion_refusal`). A relation page
    the door marks unknown (`hasNextPage`) is read to its end LIVE, as Linear's
    own full page is. In `shadow` the door is read first and compared.

    `from_linear` is the Linear read itself, whatever the mode — the fallback
    and the shadow's comparand ask for it. It reads through the read door's
    Linear copies (DRE-9308): `door_reads.linear_board` of `QUEUE_LANES` for
    the whole queue, `door_reads.linear_cards` for a named set, in one
    request, never a paged read of the whole queue. Either answer is kept to
    the cards in `QUEUE_LANES`, as the door's is, and carries `updatedAt` and
    the lane, which the shadow comparison reads. A full relation page the copy
    has already read to the end, to `complete_inverse_relations`' own bound,
    so that is not asked a second time — the door's single page still is
    (`_door_backlog_children`). The live re-check of one card before a write
    is not this read: it is `_live_queued_card`'s.
    """
    if only is not None and not only:
        return []
    if not from_linear:
        if _idle_pass:
            raise BoardIdle(_idle_pass[0])
        mode = bureau_read.mode()
        if mode == "on":
            return _door_backlog_children(only)
        if mode == "shadow":
            door = _shadow_backlog(only)
            cards = _fetch_backlog_linear(only)
            if door is not None:
                _shadow_compare_backlog(door, cards)
            return cards
    if only is not None:
        cards = door_reads.linear_cards(only, relations=True, lops=linear_ops)
    else:
        cards = door_reads.linear_board(QUEUE_LANES, relations=True, lops=linear_ops)
    cards = [c for c in cards if (c.get("state") or {}).get("name") in QUEUE_LANES]
    for card in cards:
        linear_ops.remember_comments(card.get("identifier"), card.get("comments"))
    return cards


def _fetch_backlog_linear(only: list[str] | None) -> list[dict]:
    """`backlog_children`'s Linear read, whatever the mode."""
    return backlog_children(only, from_linear=True)


#: The live re-check's read of one Queued card: the query `backlog_children`
#: sent for `only=[<card>]` before DRE-9308 moved it onto the read door's
#: copies, the same selection and the Queued filter.
_LIVE_QUEUED_QUERY = """query($after: String, $numbers: [Float!]) {
           issues(first: 100, after: $after, filter: {
             team: {key: {eq: "DRE"}},
             number: {in: $numbers},
             %s
           }) { nodes {
             id identifier title description createdAt priority
             parent { identifier state { name } }
             children(first: 1) { nodes { id } }
             labels { nodes { name } }
             %s
             %s
           } pageInfo { hasNextPage endCursor } } }""" % (
    QUEUE_STATE_FILTER, linear_ops.COMMENT_WINDOW_GQL, INVERSE_RELATIONS_GQL)


def _live_queued_card(identifier: str) -> list[dict]:
    """`identifier` as Linear holds it NOW, if it is still Queued — `[card]`,
    or `[]` when it is not (DRE-9308).

    The live re-check a promotion (`live_promotion_refusal`), a prose-claim
    refusal (`fresh_undeclared_claims`) and an agent-blocker resolve decide
    their write on, in every mode. The console's store trails Linear by its
    sync, so this read stays on Linear and never reads through `door_reads`:
    a door answer can never stand in for it. ONE request, plus a relation
    top-up only for a card past twenty relations; the window goes to the pass
    cache, as the board read's does."""
    cards = linear_ops.gql_paged(_LIVE_QUEUED_QUERY,
                                 {"numbers": [int(identifier.split("-")[1])]})
    for card in cards:
        linear_ops.remember_comments(card.get("identifier"), card.get("comments"))
    complete_inverse_relations(cards)
    return cards


def _door_backlog_children(only: list[str] | None) -> list[dict]:
    """`backlog_children` in `on`: the door's answer, or Linear's on fallback."""
    if _door_hold:
        raise BoardHeld(_door_hold[0])
    try:
        read = _door_backlog_read(only)
    except bureau_read.ReadUnknown as e:
        if e.skip:
            _door_hold.append(e.reason)
            raise BoardHeld(e.reason) from e
        print(f"read-door: backlog unknown ({e}) — read from Linear this pass")
        return _fetch_backlog_linear(only)
    cards = [c for c in read.nodes if (c.get("state") or {}).get("name") in QUEUE_LANES]
    for card in cards:
        _door_sourced.add(card["identifier"])
        linear_ops.remember_comments(card.get("identifier"), card.get("comments"))
    complete_inverse_relations(cards)
    return cards


def _door_backlog_read(only: list[str] | None):
    if only is not None:
        return _door_asked("queue", bureau_read.cards, only, relations=True)
    return _door_asked("queue", bureau_read.board, list(QUEUE_LANES), scope="repo",
                       relations=True)


def _shadow_backlog(only: list[str] | None):
    try:
        return _door_backlog_read(only)
    except bureau_read.ReadUnknown as e:
        print(f"read-door-diff: backlog door-unknown ({e.reason}) — nothing compared")
        return None


def _shadow_compare_backlog(read, linear_cards: list[dict]) -> None:
    mine = [c for c in linear_cards if card_repo(c) == REPO_SLUG]
    door = [c for c in read.nodes
            if (c.get("state") or {}).get("name") in QUEUE_LANES
            and card_repo(c) == REPO_SLUG]
    bureau_read.report_diffs(
        "backlog", bureau_read.compare(door, mine, door_as_of=read.as_of),
        len({c["identifier"] for c in door} | {c["identifier"] for c in mine}))


def live_promotion_refusal(card: dict, bodies: list[str]) -> tuple[dict | None, str | None]:
    """Read `card`'s promotion predicate LIVE and say why it no longer passes.

    `(live, None)` when it still does; `(live-or-None, reason)` when it does
    not. ONE request — `_live_queued_card`, the gate's shape for this one
    card — plus a relation top-up only for a card past twenty relations. Everything the card-level gate decided on is asked
    again of the live card: the lane (the query filters to Queued), epic-ness,
    the hold label, the label set, the parent and its lane, the prose claims,
    the blockers with their CURRENT lanes, an agent-blocker, and the verdict.

    What this does NOT re-read, said so nobody assumes it: the epic-level gate
    and the epic's green light (read from Linear already, `epic_records`),
    the stale-verdict lane history (a Linear read already), and the WIP count
    (the door's board, up to `DOOR_MAX_AGES["work-lanes"]` old).
    """
    ident = card["identifier"]
    try:
        found = _live_queued_card(ident)
    except linear_ops.LinearRateLimited:
        raise  # the run's own exit code (DRE-2923), never one card's problem
    except linear_ops.LinearError as e:
        return None, f"it could not be read live ({e})"
    if not found:
        return None, f"it is no longer in {QUEUE_LANE}"
    live = found[0]
    live_bodies = card_comment_bodies(live)
    if card_is_epic(live, live_bodies):
        return live, "it is an epic now"
    labels = {(lbl.get("name") or "").lower() for lbl in live["labels"]["nodes"]}
    # The board read's own question, asked of the live card (DRE-6182), so
    # the two reads give one answer — a person's card under a hand-applied
    # hold passes both (DRE-8646).
    if (hold.respects(live["labels"]["nodes"], live_bodies, "sweep")
            and not promotion_wait.admits_manual_hold(live["labels"]["nodes"], live_bodies)):
        return live, f"it carries '{HOLD_LABEL}' now"
    before = {(lbl.get("name") or "").lower()
              for lbl in ((card.get("labels") or {}).get("nodes") or [])}
    if labels != before:
        return live, (f"its labels changed since the board was read "
                      f"({sorted(before)} → {sorted(labels)})")
    was, now = card.get("parent") or {}, live.get("parent") or {}
    if was.get("identifier") != now.get("identifier"):
        return live, (f"its epic changed since the board was read "
                      f"({was.get('identifier')} → {now.get('identifier')})")
    # The gate's own question (DRE-7948): a Done epic's follow-on child passes.
    if now and not epic_parent_admits(live, (now.get("state") or {}).get("name")):
        return live, (f"its epic {now.get('identifier')} is "
                      f"{(now.get('state') or {}).get('name')} now, not active")
    if prose_blockers.relations_unknown(live):
        return live, "its relations could not be read to the end"
    undeclared = prose_blockers.undeclared_claims(live)
    if undeclared:
        # The gate's own rule (DRE-9319): an archived, closed claim is history,
        # so this read cannot hold a card the first one released.
        history, unread = archived_history(undeclared)
        if unread is not None:
            return live, (f"its description claims {', '.join(sorted(undeclared))} "
                          f"with no relation, and {unread}")
        if undeclared - history:
            return live, "its description now claims a blocker the board does not hold"
    # The gate's own reading (DRE-7774): an epic blocker built out is released
    # here as it was there, off the same pass's read.
    unmet, _ = card_relation_blockers(live)
    if unmet:
        states = prose_blockers.blocker_states(live)
        return live, "it is blocked by " + ", ".join(
            f"{b} ({states.get(b)})" + (f" — not built out: {why}" if why else "")
            for b, why in unmet.items())
    if has_unresolved_blocker(live):
        return live, "it carries an unresolved agent-blocker now"
    try:
        changed = routing_verdict.verdict_on(live_bodies) != routing_verdict.verdict_on(bodies)
    except Exception as e:  # noqa: BLE001 — two verdicts: not one to promote on
        return live, f"its routing verdict could not be read live ({e})"
    if changed:
        return live, "its routing verdict changed since the board was read"
    return live, None


def fresh_undeclared_claims(card: dict) -> tuple[set, str | None]:
    """Ask Linear again before refusing `card` for a prose claim (DRE-8851).

    `(claims, None)` — the claims a FRESH read of the card still finds no
    `blocks` relation for, empty when it holds them all; `(set(), reason)`
    when there is no fresh answer to refuse on. ONE request, the gate's own
    query for this one card (`_live_queued_card`), asked only of a card
    the pass's board read would refuse, so a corroborated declaration costs
    nothing.

    The board read is not enough to refuse on. In `on` it is the door's
    cached board, and on 2026-11-02 it refused DRE-8635 for lacking DRE-8848
    eight minutes after an operator had linked it — a passed card moved to
    Triage on a relation Linear already held. A refusal moves the card, so
    it is decided on Linear's answer from this pass, never on a copy.

    The fresh description and relations replace the board read's on `card`,
    so every gate after this one — the dependency gate first — reads the
    relation the fresh read found, not the page that lacked it.
    """
    ident = card["identifier"]
    try:
        found = _live_queued_card(ident)
    except linear_ops.LinearRateLimited:
        raise  # the run's own exit code (DRE-2923), never one card's problem
    except linear_ops.LinearError as e:
        return set(), f"it could not be read fresh ({e})"
    if not found:
        return set(), f"it is no longer in {QUEUE_LANE}"
    live = found[0]
    card["description"] = live.get("description")
    card["inverseRelations"] = live.get("inverseRelations")
    if prose_blockers.relations_unknown(card):
        return set(), (f"its relations could not be read to the end "
                       f"({prose_blockers.UNKNOWN_TAG})")
    return prose_blockers.undeclared_claims(card), None


def archived_history(claims: Iterable[str]) -> tuple[set, str | None]:
    """Of a defect's `claims`, the ones that are HISTORY (DRE-9319).

    `(history, None)` — the claimed cards Linear has ARCHIVED and that are
    closed (`prose_blockers.TERMINAL`); `(set(), reason)` when a claim could
    not be read, so there is no answer to call the line a defect on.

    An archived card drops off every `inverseRelations` page, so a relation
    the board held stops corroborating its prose the day Linear archives the
    blocker, with nobody touching either card. On 2026-11-09 at about 1:46 AM
    PT Linear's own auto-archive took DRE-3777 and DRE-3949, Done since
    2026-09-29; epic DRE-3919's `**Blocked by:**` line naming them read as a
    defect from that sweep on, held the epic's PROOF, and every portico
    Reconcile run went red. A dependency that shipped and was archived is the
    case `prose_blockers.undeclared_claims` already calls documentation when
    its relation is visible; this reads the one field that tells it apart
    when the relation is not.

    An archived card that is still open is NOT history — its relation is
    hidden and it may still block — and a card that is not archived has a
    relation the page would show: both stay defects, exactly as before.
    A claim Linear answers "not found" for is a defect too (a typo is not
    unknown). Asked only of a suspected defect, one `linear_ops.get_issue`
    per claim — a listed read site, so a corroborated line costs nothing and
    the Linear-reads ledger gains no row.
    """
    history: set = set()
    for identifier in sorted(claims):
        try:
            issue = linear_ops.get_issue(identifier, fresh=True)
        except linear_ops.LinearRateLimited:
            raise  # the run's own exit code (DRE-2923), never one claim's problem
        except linear_ops.LinearError as e:
            if "not found" in str(e).lower():
                continue  # Linear answered: there is no such card
            return set(), f"{identifier} could not be read ({e})"
        if not issue:
            continue
        state = (issue.get("state") or {}).get("name")
        if issue.get("archivedAt") and state in prose_blockers.TERMINAL:
            history.add(identifier)
    return history, None


def card_state(identifier: str) -> str:
    data = linear_ops.gql(
        "query($id: String!) { issue(id: $id) { state { name } } }", {"id": identifier}
    )
    return data["issue"]["state"]["name"]


#: EVERYTHING the sweep's per-epic readers need, selected ONCE (DRE-3642).
#: The union, not the intersection: the close needs the children's states, the
#: epic gate needs the description and the inverse relations, and the growth
#: record needs the children's `createdAt` and the epic's state history. A
#: consumer that needs a field nobody selected reads `None` and decides on it —
#: which is how `children(first: 1)` once reported "no children" for every epic
#: on the board (DRE-3044) — so the shape is stated here, once, and the two
#: queries below are the same selection asked for many epics or for one.
#:
#: `id` and the first comment page are the growth report's (DRE-3644): the
#: UUID is what `linear_ops.comment_count` filters on, and a first page that
#: is also the last answers the count with no request at all — every epic
#: under 250 comments. An epic past it is the one near the cap, and its count
#: is paged exactly as DRE-3343 built it.
#:
#: `history(first: 50)` is the fifty NEWEST entries, and `last: 50` was the
#: fifty OLDEST (DRE-5034): an epic past fifty entries had its latest green
#: light outside the read, and the gate refused planned children as added
#: after an older one (DRE-3624's, DRE-5900).
EPIC_RECORD_GQL = """
             id identifier description state { name }
             children(first: 250) { nodes { identifier createdAt state { name } } }
             history(first: 50) { nodes { createdAt toState { name } } }
             %s
             comments(first: 250) { nodes { id } pageInfo { hasNextPage endCursor } }""" % (
    INVERSE_RELATIONS_GQL,
)

#: How many epics one PAGE of the record asks for. Eight, not the 100 every
#: other paged read here uses, because this selection is far heavier per node:
#: 250 children + 50 history entries + 20 relations + 250 comment ids = 570
#: apiece. Linear prices a request on the nodes it could return, so an
#: oversized page is a query it can refuse outright — and a refused batch
#: would fall back to the per-epic reads this cut exists to remove,
#: permanently and quietly. The yardstick is the one heavy query this repo
#: KNOWS Linear answers: `backlog_children`, at 100 cards × a 50-comment
#: window = 5,000 nodes, live since DRE-2929. 8 × 570 = 4,560 is at or under
#: it; 9 × 570 = 5,130 is not (DRE-3644 — it was 25 × 320 before the comment
#: page joined the record). `tests/test_growth_rides_the_record.py` recomputes
#: the weight off the query's own `first:`/`last:` numbers, so a connection
#: widened later fails there rather than here. A board with more active epics
#: than this pages, exactly as the 260-card Backlog read pages, and still
#: costs the pass a handful of requests rather than two per epic. It cannot be
#: measured from CI — no test here reaches Linear — so it is set
#: conservatively on purpose.
EPIC_RECORD_PAGE = 8

_EPIC_RECORDS_QUERY = """query($after: String, $numbers: [Float!]) {
           issues(first: %d, after: $after, filter: {
             team: {key: {eq: "DRE"}},
             number: {in: $numbers}
           }) { nodes {%s
           } pageInfo { hasNextPage endCursor } } }""" % (
    EPIC_RECORD_PAGE, EPIC_RECORD_GQL,
)

_EPIC_RECORD_QUERY = """query($id: String!) { issue(id: $id) {%s
         } }""" % EPIC_RECORD_GQL


def epic_records(identifiers: Iterable[str]) -> dict[str, dict]:
    """The named epics, keyed by identifier, for ONE paged read per pass.

    The number of reads follows the number of PASSES, never the number of
    epics: the same shape `backlog_children(only=…)` uses, asked for the epics
    the pass is about to walk. Every identifier not already in the pass's cache
    is read together; the cache is dropped by `reset_sweep_cards()`.

    An identifier Linear did not answer is ABSENT from the returned dict, never
    present as an empty record — `epic_record_gap()` says why, and the consumer
    treats it exactly as it treats an unreadable read today: skipped for the
    close (DRE-3148), fail-safe blocked for the gate (DRE-1772). Both out loud;
    a batched read cannot be allowed to turn nine loud skips into one silent
    one.
    """
    wanted = sorted({ident for ident in identifiers if ident})
    unknown = [
        ident for ident in wanted
        if ident not in _epic_records and ident not in _epic_record_gaps
    ]
    if unknown:
        _read_epic_records(unknown)
    return {ident: _epic_records[ident] for ident in wanted if ident in _epic_records}


def epic_record_gap(identifier: str) -> str:
    """Why `identifier` is not in this pass's epic record — the sentence the
    consumer prints. Never empty: "we did not look" is itself the answer, and a
    blank reason reads like no reason at all."""
    return _epic_record_gaps.get(identifier, "this pass did not read it")


def _read_epic_records(identifiers: list[str]) -> None:
    """Fill the pass's record for `identifiers` — one paged read, or the old
    per-epic reads once if that read fails as a whole.

    The fallback is the point of the guard: a Linear hiccup on the batch would
    otherwise take EVERY epic's record out at once, which is a fail-safe gate
    blocking every child on the board and an epic close that closes nothing.
    Paying the old per-epic price for one sweep is the cheap outcome.

    The one error it does NOT retry is a spent quota: nine more requests
    against an exhausted limit cannot succeed and deepen it, which is the medic
    loop DRE-1921 ended. Those epics are gaps, the fail-safes hold, and the
    next sweep reads a refilled bucket.
    """
    askable, numbers = [], []
    for ident in identifiers:
        try:
            numbers.append(int(ident.split("-")[1]))
        except (IndexError, ValueError):
            _epic_record_gaps[ident] = (
                f"{ident!r} is not a Linear identifier the batched read can ask for"
            )
            continue
        askable.append(ident)
    if not askable:
        return
    try:
        nodes = linear_ops.gql_paged(_EPIC_RECORDS_QUERY, {"numbers": numbers})
    except linear_ops.LinearRateLimited as e:
        # Not a hiccup — the bucket is dry. Retrying per epic cannot answer and
        # deepens it (DRE-1921); every epic is a gap and the consumers say so.
        for ident in askable:
            _epic_record_gaps[ident] = str(e)
        print(
            f"epic-records: the batched read of {len(askable)} epic(s) was "
            f"refused by the quota ({e}) — NOT retried one at a time, which "
            f"cannot succeed against a spent bucket",
            file=sys.stderr,
        )
        return
    except Exception as e:  # noqa: BLE001 — any other failure falls back, once
        # The count, never the identifiers: the epics that ARE read are not a
        # failure and must not appear in a failure line (DRE-3148's log reads
        # "this epic was skipped", and every name in it means that).
        print(
            f"epic-records: the batched read of {len(askable)} epic(s) failed "
            f"({e}) — reading them one at a time this sweep, once",
            file=sys.stderr,
        )
        for ident in askable:
            _read_one_epic_record(ident)
        return
    answered = {
        node.get("identifier"): node for node in nodes if node.get("identifier")
    }
    for ident in askable:
        record = answered.get(ident)
        if record is None:
            _epic_record_gaps[ident] = (
                "Linear did not answer for it in this pass's batched epic read"
            )
        else:
            _epic_records[ident] = record
    complete_inverse_relations([_epic_records[i] for i in askable if i in _epic_records])


def _read_one_epic_record(identifier: str) -> None:
    """One epic, the old way — the fallback's unit, and isolated like the phase
    it replaces: one epic Linear will not answer for is a gap in the record,
    never the other eight epics' gap too."""
    try:
        issue = (linear_ops.gql(_EPIC_RECORD_QUERY, {"id": identifier}) or {}).get("issue")
    except Exception as e:  # noqa: BLE001 — the reason travels to the consumer
        _epic_record_gaps[identifier] = str(e) or type(e).__name__
        return
    if not issue:
        _epic_record_gaps[identifier] = "Linear returned no issue for it"
        return
    complete_inverse_relations([issue])
    _epic_records[identifier] = issue


def _fetch_epic_relations(epic_identifier: str) -> dict | None:
    """An epic's identifier, description, and `blocked-by` relations.

    Returns the same shape `prose_blockers` consumes (identifier, description,
    inverseRelations) so the epic-level gate reads a card and an epic with one
    set of functions. Returns None when the epic is not in this pass's record
    so callers can fail SAFE (DRE-1772) — an unread epic and an unreadable one
    are the same fact to this gate, and it says which epic and why.

    Read off `epic_records()` since DRE-3642: this was one request per epic
    with Queued children, every sweep, for three fields of a card the board
    read had already returned. A NEW dict, not the cached record, because
    `epic_blockers_unmet` fills in the fields prose_blockers expects and a
    consumer must not be able to edit the pass's record for everyone else.
    """
    record = epic_records([epic_identifier]).get(epic_identifier)
    if record is None:
        print(
            f"epic-gate: could not read relations for {epic_identifier}: "
            f"{epic_record_gap(epic_identifier)}"
        )
        return None
    return {
        "identifier": record.get("identifier") or epic_identifier,
        "description": record.get("description"),
        "inverseRelations": record.get("inverseRelations"),
    }


#: The promotion gate's read of an In Progress blocker (DRE-6407): the shape
#: `epic_cap.buildable()` and `counts_against_cap()` already read, children
#: page `hasNextPage` included. Its own single-issue read, never a widening of
#: `EPIC_RECORD_GQL` — that page is weighed against the 5,000-node yardstick
#: and `tests/test_growth_rides_the_record.py` pins the weight.
_BLOCKER_EPIC_QUERY = """query($id: String!) { issue(id: $id) {%s
         } }""" % epic_cap.IN_MOTION_NODE


def _blocker_epic(identifier: str) -> dict | None:
    """The blocker epic, read once per pass; None when it could not be read,
    with the reason in `_blocker_epic_gaps`. Isolated like
    `_read_one_epic_record`: an unreadable blocker holds the epics it blocks,
    and is never asked for twice in a pass."""
    if identifier in _blocker_epics:
        return _blocker_epics[identifier]
    if identifier in _blocker_epic_gaps:
        return None
    try:
        issue = (linear_ops.gql(_BLOCKER_EPIC_QUERY, {"id": identifier}) or {}).get("issue")
    except Exception as e:  # noqa: BLE001 — the reason travels to the epic-gate line
        _blocker_epic_gaps[identifier] = str(e) or type(e).__name__
        return None
    if not issue:
        _blocker_epic_gaps[identifier] = "Linear returned no issue for it"
        return None
    _blocker_epics[identifier] = issue
    return issue


def _not_built_out(blocker: str, state: str) -> str | None:
    """Why blocker epic `blocker` is not BUILT OUT, or None when it is
    (DRE-6407).

    Built out is `epic_cap.counts_against_cap(record, count_rollup_parents=True)`
    false for an In Progress epic with children: no child `buildable()` — the
    one definition, DRE-5918's — no open child epic, and a children page read
    to the end. The roll-up flag is pinned true here, never read off
    `config/epic-cap.json`: how the cap counts a parent is a cap accounting
    choice, and a roll-up parent is never built out before it is Done.

    The state comes off the relation, so a blocker that has built nothing —
    Queued, Planning, Green Light — costs no read.
    """
    if state != epic_cap.IN_PROGRESS:
        return f"its state is {state}, not {epic_cap.IN_PROGRESS}"
    record = _blocker_epic(blocker)
    if record is None:
        return f"its children could not be read: {_blocker_epic_gaps.get(blocker)}"
    children = epic_cap._children(record)
    in_progress = epic_cap._state(record) == epic_cap.IN_PROGRESS
    if in_progress and children and not epic_cap.counts_against_cap(
        record, count_rollup_parents=True
    ):
        return None
    # Held: the first of the five that failed, naming the child where there is one.
    if not in_progress:
        return (f"its state now reads {epic_cap._state(record) or 'unknown'}, "
                f"not {epic_cap.IN_PROGRESS}")
    if not children:
        return "it has no children"
    left = [c.get("identifier") or "?" for c in children if epic_cap.buildable(c)]
    if left:
        return f"a buildable child is open: {', '.join(left)}"
    if epic_cap._truncated(record.get("children")):
        return "its children page was not read to the end"
    epics = [c.get("identifier") or "?" for c in children
             if epic_cap._is_open(c) and epic_cap._child_is_epic(c)]
    return f"an open child epic: {', '.join(epics) or 'unnamed'}"


def _open_children(blocker: str) -> str:
    """The children a built-out blocker still has open, each with why it does
    not hold: a proof, or a person's mark. Built out, its open children are
    exactly its `epic_cap.follow_on` ones, and those are the ones named — the
    epic close names the same (DRE-7948)."""
    named = []
    for child in epic_cap._children(_blocker_epics.get(blocker)):
        if not epic_cap.follow_on(child):
            continue
        labels = {(n.get("name") or "").lower()
                  for n in ((child.get("labels") or {}).get("nodes") or [])}
        why = (["PROOF"] if proof_and_demo.is_proof(child.get("title") or "") else []) + \
            sorted(labels.intersection(epic_cap.unbuilt_labels()))
        named.append(" ".join([child.get("identifier") or "?", *why]))
    return ", ".join(named) or "none"


#: What the strict gate takes off a waiting epic's open blocker that is not an
#: In Progress epic (DRE-7831): its title, to tell a PROOF card, and its
#: parent, the epic that proof confirms.
_BLOCKER_CARD_FIELDS = ("identifier", "title", "state", "parent")


def _blocker_card(identifier: str) -> dict | None:
    """The blocker's title and parent, read once per pass; None when it could
    not be read, with the reason in `_blocker_card_gaps`. Isolated like
    `_blocker_epic`: an unreadable blocker holds the epics it blocks, and is
    never asked for twice in a pass. In `BUREAU_READ=on` the door is asked
    first (DRE-8907); an UNKNOWN, and `off` and `shadow`, read the door's
    Linear copy (`door_reads.linear_cards`, DRE-9308). Either node is cut to
    `_BLOCKER_CARD_FIELDS`."""
    if identifier in _blocker_cards:
        return _blocker_cards[identifier]
    if identifier in _blocker_card_gaps:
        return None
    node = _door_card("blocker-card", identifier)
    if node is None:
        try:
            found = door_reads.linear_cards([identifier], lops=linear_ops)
        except Exception as e:  # noqa: BLE001 — the reason travels to the epic-gate line
            _blocker_card_gaps[identifier] = str(e) or type(e).__name__
            return None
        if not found:
            _blocker_card_gaps[identifier] = "Linear returned no issue for it"
            return None
        node = found[0]
    _blocker_cards[identifier] = {key: node.get(key) for key in _BLOCKER_CARD_FIELDS}
    return _blocker_cards[identifier]


def _proof_blocker(blocker: str) -> tuple[str | None, str | None]:
    """`(parent, why)` for a waiting epic's open blocker that is not an In
    Progress epic (DRE-7831).

    `(parent, None)`: `blocker` is a PROOF card whose epic, `parent`, is Done
    or built out (`_not_built_out`, the one definition) — released.
    `(None, why)`: a proof that still holds, or a blocker whose own read
    failed, and why. `(None, None)`: an ordinary blocker, which waits for Done.
    """
    card = _blocker_card(blocker)
    if card is None:
        return None, (f"its title and parent could not be read: "
                      f"{_blocker_card_gaps.get(blocker)}")
    if not proof_and_demo.is_proof(card.get("title") or ""):
        return None, None
    parent = card.get("parent") or {}
    epic = parent.get("identifier")
    if not epic:
        return None, "a proof with no parent epic"
    state = (parent.get("state") or {}).get("name") or "unknown"
    if state == "Done":
        return epic, None
    why = _not_built_out(epic, state)
    if why is None:
        return epic, None
    return None, f"a proof of {epic} ({state}), which is **not built out**: {why}"


def card_relation_blockers(card: dict) -> tuple[dict[str, str | None], dict[str, str]]:
    """The card gate's reading of `card`'s unmet `blockedBy` relations
    (DRE-7774): `(held, released)`.

    `held` maps each blocker that still holds to `None` — an ordinary hold,
    today's line — or to why an epic blocker is `_not_built_out`. `released`
    maps each In Progress EPIC blocker that is built out to its open children
    (`_open_children`): its proof may still be open, and an open proof never
    holds back the next work once the build it proves is done — the rule
    DRE-6407 gave an epic blocked by an epic, and the card-level `blockedBy`
    relations are the one reading that never had it (the Tasks screens sat
    three days behind DRE-7685's open proof, 2026-10-22).

    Only an In Progress blocker is read, once per pass (`_blocker_epic`), so a
    blocker in any other state costs nothing, as before. One that cannot be
    read holds, with the reason. Both card-gate reads — `promote_ready`'s and
    `live_promotion_refusal`'s — ask this, so the second cannot hold a card the
    first released.
    """
    states = prose_blockers.blocker_states(card)
    held: dict[str, str | None] = {}
    released: dict[str, str] = {}
    for blocker in sorted(prose_blockers.relation_blockers(card)):  # sorted: deterministic
        state = states[blocker]
        if state != epic_cap.IN_PROGRESS:
            held[blocker] = None
            continue
        record = _blocker_epic(blocker)
        if record is not None and not mid_epic.is_epic(
            record.get("title") or "", has_children=bool(epic_cap._children(record))
        ):
            held[blocker] = None
            continue
        why = _not_built_out(blocker, state)
        if why is None:
            released[blocker] = _open_children(blocker)
        else:
            held[blocker] = why
    return held, released


def epic_blockers_unmet(epic_identifier: str, *, release_at_build_done: bool = True) -> bool:
    """True if EPIC `epic_identifier` may not release its children this sweep
    (DRE-1772, epic-level gate).

    Two different facts, both of which hold the children, and the log says which:

      * a formal `blocks` relation to something that is not terminal — an
        ordinary, correct dependency. The relation carries its blocker's state
        inline, so a relation blocker needs no extra read to evaluate — except
        an unfinished one, under either rule below;
      * a PROSE DEFECT (DRE-2676) — the description declares a dependency the
        board holds no relation for. That is not a dependency, it is a sentence
        that is wrong, and the sweep will not release work under an epic that
        says something about itself the board contradicts.

    The second is the same rule the card gate now applies, and it must be: if
    the card gate stops honouring prose and this one keeps honouring it, the
    system holds two answers to "is prose authoritative" — the drift this work
    exists to end. What differs is the ESCALATION. A card is routed to Triage;
    an epic is not moved at all, because `advance_unblocked_epics` moves an epic
    to Planning to dispatch the planner (DRE-6653) and a planning run cannot
    fix a sentence.
    The epic's escalation is time: `_report_epic_prose_defect` turns the run red
    once the defect has stood for PROSE_DEFECT_RED_MINUTES.

    Two rules for an unfinished blocker, one per caller (DRE-6407), each named
    on the `epic-gate:` line:

      * `release_at_build_done=True` — the promotion gate. It releases the
        children of an epic the CEO already approved, so an In Progress
        blocker counts as cleared once it is BUILT OUT (`_not_built_out`):
        the proof those cards would otherwise wait on confirms the blocker's
        own work, not theirs, and a card that really needs an earlier one
        carries a card-level `blockedBy` relation the card gate still reads.
        A blocker it holds for its state is then asked `_proof_blocker`
        (DRE-9284): a PROOF card whose parent epic is Done or built out is
        released too, a proof that still holds is named with its reason, and
        an ordinary blocker holds with the line it always had;
      * `release_at_build_done=False` — the auto-advance and the return pass
        (`return_waiting_epics`, DRE-6653). Its dependent is an epic still to
        be PLANNED, and it is never held by a proof (DRE-7831, the CEO's
        decisions of 2026-10-13 and 2026-10-22): the planner can still read
        the blocker's proof record when it plans. Two blockers count as
        cleared — an In Progress blocker EPIC that is built out, told from a
        card by `card_relation_blockers` (the card gate's own reading), and a
        PROOF card whose parent epic is Done or built out (`_proof_blocker`,
        one single-issue read per distinct blocker per pass). Every other
        blocker waits for Done, and the line says `waits for Done`; a proof
        or epic that still holds is named with its reason. What it released
        is kept for the return pass's receipt (`_waiting_releases`).

    Fails SAFE: if the epic's relation data can't be read, returns True (treat
    as blocked, do not promote).
    """
    epic = _fetch_epic_relations(epic_identifier)
    if epic is None:
        return True  # ambiguous/unreadable -> fail safe (blocked)
    epic.setdefault("parent", None)
    epic.setdefault("identifier", epic_identifier)
    # Half a page decides nothing (DRE-5379): the unread rest may hold the
    # blocker the prose names, or a live one the page does not show. Held, and
    # never called a defect — no notice, no stale clock.
    if prose_blockers.relations_unknown(epic):
        print(
            f"epic-gate: {epic_identifier}'s blockers are UNKNOWN "
            f"({prose_blockers.UNKNOWN_TAG}) — its inverse relations were not "
            "read to the end; holding its children, and no prose defect is "
            "recorded on half a page"
        )
        return True
    # The defect first: an epic can be BOTH legitimately blocked and wrong about
    # itself, and the wrong sentence is the one nobody is coming to fix unless
    # something says so.
    undeclared = prose_blockers.undeclared_claims(epic)
    if undeclared:
        # A claim on a card Linear archived after it closed is history, not a
        # defect (DRE-9319): the relation is hidden, not missing. A claim that
        # cannot be read is neither — held, and no defect clock is started.
        history, unread = archived_history(undeclared)
        if unread is not None:
            print(
                f"epic-gate: {epic_identifier}'s description declares "
                f"{', '.join(sorted(undeclared))} a blocker with no relation on "
                f"the page, and {unread} — holding its children, and no prose "
                "defect is recorded on a claim nobody could read"
            )
            return True
        if history:
            print(
                f"epic-gate: {epic_identifier}'s prose names "
                f"{', '.join(sorted(history))}, archived by Linear after it "
                "closed — its relation is off the page, and the line is "
                "history, not a defect"
            )
        undeclared -= history
    if undeclared:
        print(
            f"epic-gate: {epic_identifier} is held by a PROSE DEFECT "
            f"({prose_blockers.CARD_TAG}) — its description declares "
            f"{', '.join(sorted(undeclared))} a blocker and no formal blockedBy "
            "relation corroborates it; set the relation or reword the line"
        )
        _report_epic_prose_defect(epic_identifier, undeclared)
        return True
    states = prose_blockers.blocker_states(epic)
    held = sorted(prose_blockers.relation_blockers(epic))  # sorted: deterministic
    if not held:
        return False
    if not release_at_build_done:
        _waiting_releases.pop(epic_identifier, None)
        # Rule 1 is the card gate's own reading, so an epic is told from a
        # card one way: a built-out In Progress epic is `released`.
        unbuilt, built_out = card_relation_blockers(epic)
        waits, holds, proofs = [], {}, {}
        for blocker, why in unbuilt.items():
            if why is not None:
                holds[blocker] = f"**not built out**: {why}"
                continue
            parent, why = _proof_blocker(blocker)  # rule 2: a proof of a built-out epic
            if parent is not None:
                proofs[blocker] = parent
            elif why is not None:
                holds[blocker] = why
            else:
                waits.append(blocker)
        if waits:
            named = "; ".join(f"{blocker} ({states[blocker]})" for blocker in waits)
            print(
                f"epic-gate: {epic_identifier} is held by a formal blockedBy "
                f"relation on {named} — not Done, and this epic **waits for Done** "
                "(still to be planned)"
            )
        for blocker, why in holds.items():
            print(
                f"epic-gate: {epic_identifier} is held by a formal blockedBy "
                f"relation on {blocker} ({states[blocker]}) — {why}"
            )
        if waits or holds:
            return True
        released: dict[str, str] = {}
        for blocker, open_children in built_out.items():
            print(
                f"epic-gate: {epic_identifier} is **released at build-done**: "
                f"{blocker} ({states[blocker]}) has no buildable child left — open: "
                f"{open_children}"
            )
            released[blocker] = f"is built out (open: {open_children})"
        for blocker, parent in sorted(proofs.items()):
            print(
                f"epic-gate: {epic_identifier} is **released**: {blocker} is a "
                f"proof of a built-out epic, {parent}"
            )
            released[blocker] = f"is a proof of built-out epic {parent}"
        _waiting_releases[epic_identifier] = released
        return False
    # Every blocker is asked, not just the first: each is one read per pass at
    # most, and the log then names every one that holds.
    unbuilt = {blocker: _not_built_out(blocker, states[blocker]) for blocker in held}
    holds, proofs = {}, {}
    for blocker, why in unbuilt.items():
        if why is None:
            continue
        if states[blocker] != epic_cap.IN_PROGRESS:
            # A proof of a built-out epic holds no approved epic (DRE-9284):
            # the planning branch's rule 2, asked of the same one read.
            parent, proof_why = _proof_blocker(blocker)
            if parent is not None:
                proofs[blocker] = parent
                continue
            if proof_why is not None:
                holds[blocker] = proof_why
                continue
        holds[blocker] = f"**not built out**: {why}"
    for blocker, why in holds.items():
        print(
            f"epic-gate: {epic_identifier} is held by a formal blockedBy "
            f"relation on {blocker} ({states[blocker]}) — {why}"
        )
    if holds:
        return True
    for blocker in held:
        if blocker in proofs:
            print(
                f"epic-gate: {epic_identifier} is **released**: {blocker} is a "
                f"proof of a built-out epic, {proofs[blocker]}"
            )
            continue
        print(
            f"epic-gate: {epic_identifier} is **released at build-done**: "
            f"{blocker} ({states[blocker]}) has no buildable child left — open: "
            f"{_open_children(blocker)}"
        )
    return False


def _report_epic_prose_defect(epic_identifier: str, claims: set[str]) -> None:
    """Say the epic's prose defect ONCE, and turn the run red once it is stale.

    Everything here is reporting, so nothing here may raise: `epic_blockers_unmet`
    is called per epic per sweep from the promotion gate AND from
    `advance_unblocked_epics`, which has no read-guard of its own.

    The clock is the receipt's own age. "How long has this stood" is a question
    only the record can answer, and the record is the comment the first sweep
    that noticed posted — never elapsed time since some adjacent event
    (`standards/console-honesty.md`, rule 1). A defect found this minute is not
    an ignored defect; one still standing two hours later is, and by then it has
    survived roughly eight sweeps.
    """
    _surface_once(
        epic_identifier,
        prose_blockers.EPIC_TAG,
        prose_blockers.epic_refusal(epic_identifier, claims),
    )
    try:
        first_seen = linear_ops.first_comment_at(epic_identifier, prose_blockers.EPIC_TAG)
    except linear_ops.LinearError as e:
        # Unknown is not "fresh" and it is not "stale" either — it is unknown,
        # so nothing is claimed. The next sweep asks again.
        print(
            f"ERROR: could not read how long {epic_identifier}'s prose defect "
            f"has stood: {e}",
            file=sys.stderr,
        )
        _ledger_unread.append(f"{epic_identifier}'s prose defect age ({type(e).__name__})")
        return
    if first_seen is None:
        return  # nothing on the card yet — this sweep is the one that spoke
    age = age_minutes(first_seen)
    if age >= PROSE_DEFECT_RED_MINUTES:
        entry = (
            f"{epic_identifier}: a prose blocker declaring "
            f"{', '.join(sorted(claims))} with no blockedBy relation has stood "
            f"for {age / 60:.1f}h"
        )
        _stale_defects.append(entry)
        print(f"ERROR: {entry}", file=sys.stderr)


def advance_unblocked_epics(done_epic: str) -> None:
    """When epic `done_epic` reaches Done, pull the next epics in the chain into
    the pipeline (DRE-1772, auto-advance).

    For each epic that `done_epic` `blocks` (its forward `relations`): if NO
    blocker still holds it — each one closed, or a built-out epic or a proof
    of one (DRE-7831) — AND it is still in Queued, return it to **Planning**,
    whose arrival dispatches the planner (DRE-6653). Triage was the planner's
    trigger once; it is the broken-card lane now, and the
    relay's dispatch on entering it is refused by the plan gate (DRE-5277).
    Every dependent takes that one path — the wave route that sent some
    elsewhere is retired (DRE-4700). NEVER to In Progress — the Green Light
    approval gate stays human-owned. Idempotent and safe:
      * only acts on epics still in Queued (never re-advances one already past
        it, never moves an epic parked in Green Light or Triage, or one already
        running). It reads the lane and the relations and nothing else, so an
        epic a person sent to Queued — a rejected plan, a hand park — whose
        blockers are all closed is returned to Planning too: the planner plans
        it again and a person still approves it. Dropping an epic is
        Canceled, which nothing here revives (DRE-6653);
      * never revives a Canceled/Duplicate/Done dependent;
      * fails SAFE on unreadable relation data (advances nothing).

    This is the merge-time hook, and it fires only when the sweep itself
    closes a blocker epic. `return_waiting_epics` is the full sweep's backstop
    for every other way a blocker closes; both move through
    `_return_epic_to_planning`, so both post the one receipt.

    In `BUREAU_READ=on` the dependents are the door's first (DRE-8907): its
    `/dependents` nodes are exactly the cards `done_epic` blocks. An UNKNOWN,
    and `off` and `shadow`, read the same set from the door's Linear copy
    (`door_reads.linear_dependents`, DRE-9308). Before that, the fallback took
    `issue` off the epic's forward relations — the epic itself, which Linear
    puts there (`merge_sweep_gate.dependents`) — so this hook advanced nothing
    off the door, and `return_waiting_epics` did it a pass later.
    """
    dependents = None
    if bureau_read.mode() == "on":
        try:
            read = _door_asked("epic-dependents", bureau_read.dependents, done_epic)
        except bureau_read.ReadUnknown:
            pass
        else:
            dependents = {node["identifier"] for node in read.nodes}
    if dependents is None:
        try:
            dependents = {node["identifier"]
                          for node in door_reads.linear_dependents(done_epic, lops=linear_ops)}
        except Exception as e:  # noqa: BLE001 — fail safe
            print(f"epic-advance: could not read the cards {done_epic} blocks: {e}")
            return
    for dep in sorted(dependents):
        if card_state(dep) not in QUEUE_LANES:
            continue  # idempotent: only ever advance a still-Backlog epic
        # The strict rule, asked for by name (DRE-6407): `dep` is still to be
        # planned, so a blocker holds it until Done — unless it is a built-out
        # epic or a proof of one, which never hold a waiting epic (DRE-7831).
        if epic_blockers_unmet(dep, release_at_build_done=False):
            continue  # another blocker still holds it
        _return_epic_to_planning(dep, f"blocker epic {done_epic} is Done")


def _return_epic_to_planning(dep: str, because: str) -> None:
    """Move waiting epic `dep` Queued → Planning and post the one receipt
    that says so (DRE-6653). `because` names the blocker(s) that released it.
    The trailing clause says no blocker still holds it, true for both writers
    whether the other blockers are closed or released: a built-out epic or a
    proof of one never holds a waiting epic (DRE-7831).

    The ONE site for both writers — the hook and the full sweep's pass — on
    purpose: `config/pipeline-acts.json` carries an `unconverted` row anchored
    on this receipt's first line, and that row must match exactly one site.
    The move is from the queue alone, so an epic somebody moved meanwhile is
    left where it is; the pass remembers what it moved, so the hook and the
    pass never move one twice in a sweep. The receipt says the epic is back
    in Planning, so it is posted only when `cmd_advance` reports the move
    written — a refused move posts nothing (`standards/console-honesty.md`),
    and the next sweep tries it again.
    """
    if dep in _returned_epics:
        return
    if not linear_ops.cmd_advance(dep, "Planning", QUEUE_FROM):
        print(f"epic-return: {dep} was not moved to Planning — no receipt posted")
        return
    _returned_epics.add(dep)
    linear_ops.cmd_comment(
        dep,
        f"🧹 Auto-advanced {QUEUE_LANE} → Planning: {because}, and no blocker still "
        "holds it.\n\nThe epic is back in Planning, and its arrival there "
        "dispatches the planner; a person still approves the plan (→ In Progress).",
    )


def _released_by(states: dict[str, str], released: dict[str, str] | None = None,
                 removed: Iterable[str] = ()) -> str:
    """The blockers that released a waiting epic, for its receipt's first line.

    A blocker the strict gate released (`released`, DRE-7831) is named as
    released — built out, or a proof of a built-out epic — never by its
    state, which would say it is In Progress; a closed one keeps `is <state>`,
    so the line says Done, Canceled or Duplicate. A blocker the epic's hold
    named whose relation is gone (`removed`, DRE-9223) is named as removed.
    """
    released = released or {}
    removed = sorted(removed)
    ways = []
    if len(states) == 1 or (states and (released or removed)):
        ways.append("; ".join(
            f"blocker {blocker} {released.get(blocker) or f'is {states[blocker]}'}"
            for blocker in sorted(states)
        ))
    elif states:
        named = ", ".join(f"{blocker} ({states[blocker]})" for blocker in sorted(states))
        ways.append(f"blockers {named} are closed")
    if len(removed) == 1:
        ways.append(f"the blocker relation on {removed[0]} was removed")
    elif removed:
        ways.append(f"the blocker relations on {', '.join(removed)} were removed")
    elif not states:
        ways.append("its blocker relations were removed")
    return "; ".join(ways)


#: The `⏸️ epic-waits:` hold's first words, as plan.yml posts it, and the act
#: whose trailer it carries (`pipeline_act.receipt`).
_EPIC_HOLD_OPENER = "⏸️ epic-waits:"
_EPIC_HOLD_ACT = "epic-waits-on-blocker"
#: The blockers the hold names: `… on its formal blocker(s) <id> (<state>), …. It is planned …`.
_EPIC_HOLD_BLOCKERS = re.compile(r"formal blocker\(s\) (.*?)\. It is planned")
_CARD_ID = re.compile(r"\b[A-Z][A-Z0-9]*-\d+\b")


def _standing_hold(epic: str, record: dict) -> set[str] | None:
    """The blockers `epic`'s standing `⏸️ epic-waits:` hold named, or None
    when no hold of its stands (DRE-9223).

    The hold stands when its newest one is a receipt of the act — opening with
    the hold's words and carrying its trailer — and the epic's lane history
    (`record`, newest first) moves it to no lane but the queue after it was
    posted: an epic that went on to Planning, Green Light or anywhere else
    since, and came back, is in Queued for some other reason. The thread is
    `linear_ops.comment_timeline`'s, off the pass's board read. It is not
    judged by author: plan.yml posts the hold on the planner's key, not the
    sweep's, and the most a copy could do is send an epic nothing blocks to
    Planning, where a person still approves its plan.

    Raises on a thread that cannot be read; the caller decides what that
    means.
    """
    hold = None
    for node in linear_ops.comment_timeline(epic):  # oldest -> newest
        body = node.get("body") or ""
        if (body.lstrip().startswith(_EPIC_HOLD_OPENER)
                and (pipeline_act.read_trailer(body) or {}).get("act") == _EPIC_HOLD_ACT):
            hold = node
    if hold is None:
        return None
    held_at = _moment(hold.get("createdAt"))
    if held_at is None:
        return None
    for row in (record.get("history") or {}).get("nodes") or ():
        lane = (row.get("toState") or {}).get("name")
        moved_at = _moment(row.get("createdAt"))
        if lane and lane not in QUEUE_LANES and (moved_at is None or moved_at > held_at):
            return None
    match = _EPIC_HOLD_BLOCKERS.search(hold.get("body") or "")
    return set(_CARD_ID.findall(match.group(1))) if match else set()


def return_waiting_epics(epics: set[str]) -> None:
    """Return this repo's Queued epics no blocker still holds to Planning
    (DRE-6653) — the full sweep's backstop for the auto-advance.

    `advance_unblocked_epics` fires only when the sweep itself closes a
    blocker EPIC. A blocker that is an ordinary card, an epic a person closed
    by hand, or a blocker that was Canceled never fires it, and the dependent
    waited in Queued forever. This pass reads the lane and the formal
    `blockedBy` relations and nothing else — never whether an `⏸️ epic-waits:`
    receipt stands — so it covers DRE-6591's placement, DRE-6651's wait and
    every one of those blockers alike.

    `epics` is this repo's Queued epics off the promotion phase's read, the
    set `closable_epics(cards, QUEUE_LANE)` hands `close_finished_epics`.
    Their relations come off the pass's epic record — one read for them all,
    and none at all when the close already made it. An epic moves when:
      * the record still reads it in Queued;
      * it carries at least one formal `blockedBy` relation, or its
        `⏸️ epic-waits:` hold still stands (`_standing_hold`, DRE-9223): a
        held epic whose relation was removed has nothing left to wait for, and
        DRE-7695 sat twelve days in Queued that way. An epic nothing blocks
        and nothing held has nothing to wait for either, and a roll-up child
        waiting for its parent's activation is the split's to send
        (DRE-6591), so it is left;
      * `epic_blockers_unmet(epic, release_at_build_done=False)` is False, the
        strict rule: every blocker in `prose_blockers.TERMINAL`, or a built-out
        In Progress epic, or a PROOF card of a Done or built-out epic — a
        waiting epic is never held by a proof (DRE-7831). The receipt names a
        released blocker as released (`_released_by`), never as In Progress,
        a closed one by its state, and a blocker the hold named whose
        relation is gone as removed. The release is the live relations'
        alone: the hold only says the epic was held, and on what.

    Per-epic isolation, as `close_finished_epics` has it (DRE-3148): one epic
    that cannot be read or moved is logged and skipped, and the rest are swept.
    Never on the merge path (`--close-only`), which keeps the hook alone.
    """
    waiting = sorted(epics)
    if waiting:
        epic_records(waiting)  # ONE read for every epic below (DRE-3642)
    for epic in waiting:
        try:
            if epic in _returned_epics:
                continue  # the hook returned it this pass
            record = epic_records([epic]).get(epic)
            relations = _fetch_epic_relations(epic)
            if record is None or relations is None:
                print(f"epic-return: {epic} could not be read — left in {QUEUE_LANE} this sweep")
                continue
            if ((record.get("state") or {}).get("name")) not in QUEUE_LANES:
                continue  # moved since the promotion read: not waiting here
            states = prose_blockers.blocker_states(relations)
            hold = None
            if not states:
                try:
                    hold = _standing_hold(epic, record)
                except Exception as exc:  # noqa: BLE001 — unknown is not released
                    print(f"epic-return: {epic} has no blockedBy relation and its "
                          f"thread could not be read ({exc}) — left in {QUEUE_LANE} "
                          "this sweep")
                    continue
                if hold is None:
                    continue  # nothing blocks it, and no epic-waits hold of its stands
            if epic_blockers_unmet(epic, release_at_build_done=False):
                continue  # the gate's own `epic-gate:` line says which holds
            if states:
                try:
                    hold = _standing_hold(epic, record)  # only to name a removed relation
                except Exception:  # noqa: BLE001 — the live relations already release it
                    hold = None
            removed = set(hold or ()) - set(states)
            _return_epic_to_planning(
                epic, _released_by(states, _waiting_releases.get(epic) if states else None,
                                   removed))
        except Exception as exc:  # noqa: BLE001 — isolate one epic, sweep the rest
            print(
                f"epic-return: could not return {epic} ({exc}) — skipped this sweep",
                file=sys.stderr,
            )


def open_agent_blocker(card: dict) -> blocker_class.Blocker | None:
    """The card's open agent blocker and its class (DRE-6448), or None — pure
    computation over the comments the candidates query already returned. A
    comment newer than the marker carrying the resolver's receipt tag closes it."""
    bodies = [node.get("body") or "" for node in linear_ops.window_nodes(card.get("comments"))]
    return blocker_class.open_blocker(
        bodies, machine_prefixes=_AGENT_COMMENT_PREFIXES,
        resolved_tag=pipeline_act.tag("agent-blocker-resolved"))


def has_unresolved_blocker(card: dict) -> bool:
    """True if the card's latest engineer-blocker marker has no human reply after
    it — i.e. the card was parked in Queued on a genuine blocker and nobody has
    resolved it yet. Promoting such a card just re-dispatches the engineer into
    the identical wall (DRE-1585 / DRE-1572's five-run loop).

    Reads the card's `comments` through `linear_ops.window_nodes`
    (oldest→newest, the card's fifty NEWEST — DRE-3250), which the
    dependency-gate query fetches inline so no extra per-card API call is
    needed. Detection walks them
    newest→oldest and stops at the first decisive comment — either the blocker
    marker or a HUMAN comment (any comment NOT prefixed with one of the
    pipeline's own machine markers). If that first decisive comment is the
    blocker marker, the blocker is still open; a later human comment (or a human
    moving/editing the card and commenting) flips it to resolved. A card with no
    `comments` key (e.g. a hand-built test fixture) is treated as unblocked.
    The walk is `open_agent_blocker`'s (DRE-6448).
    """
    return open_agent_blocker(card) is not None


def skip_bad_reference(identifier: str, err: Exception) -> None:
    """Record a card the gate could not evaluate (a blocker reference that
    doesn't resolve, or any other per-card Linear failure): a loud ERROR line,
    the sweep-level skip counter, and ONE plain-English comment on the card
    across repeated sweeps (keyed on BAD_REF_TAG, the DEAD_TAG pattern).
    Reporting must never kill the sweep, so the comment path is itself guarded
    (DRE-2035)."""
    _card_skips.append(f"{identifier}: {err}")
    print(
        f"ERROR: {identifier} skipped — blocker reference doesn't resolve: {err}",
        file=sys.stderr,
    )
    try:
        if linear_ops.count_comments(identifier, BAD_REF_TAG) == 0:
            linear_ops.cmd_comment(
                identifier,
                pipeline_act.receipt(
                    "blocker-reference-broken",
                    f"🚨 {BAD_REF_TAG}: a blocker reference on this card doesn't "
                    "resolve in Linear (likely a typo'd card id on a blocker "
                    "line) — fix the reference. The reconcile sweep skips this "
                    "card until then; the rest of the fleet is unaffected.",
                ),
            )
    except Exception as e:  # noqa: BLE001 — reporting never blocks the sweep
        print(f"ERROR: could not post skip comment on {identifier}: {e}", file=sys.stderr)


def _surface_once(identifier: str, tag: str | None, notice: str) -> None:
    """Post a promotion refusal to the card, at most once across sweeps.

    Keyed on the tag the notice OPENS with (read off the notice by its own
    module, never inferred here) — pair a notice with the wrong tag and two
    refusals silence each other. A WRITE, deliberately outside the promotion
    gate's read-guard: a failure here is a write failure, not a bad blocker
    reference, and reporting must never block the sweep.
    """
    try:
        if linear_ops.count_comments(identifier, tag) == 0:
            linear_ops.cmd_comment(identifier, notice)
    except linear_ops.LinearError as e:
        print(
            f"ERROR: could not surface the promotion refusal on {identifier}: {e}",
            file=sys.stderr,
        )


def _say_promotion_wait(card: dict, bodies: list[str], reason: str | None,
                        **facts) -> None:
    """Say on the card, once per reason, why it waits (DRE-8646).

    Only for a card whose blockers are all terminal, read off the relations
    the candidates query returned — a blocker still open is the wait, and the
    blockers line already names it. Nothing for a card whose relations were
    not read to the end (the next pass reads it again), for an epic, or for
    no reason at all. Keyed `(card, reason)` through `_surface_once`, so each
    reason is said once and a second reason gets its own comment. A WRITE that
    never raises a LinearError — `_surface_once` reports its own failure — so
    it is safe inside the gate's read-guard. `facts` is `notice`'s: the WIP
    count at the budget exit."""
    if reason is None or not promotion_wait.blockers_terminal(card):
        return
    if prose_blockers.relations_unknown(card) or card_is_epic(card, bodies):
        return
    ident = card["identifier"]
    parent = card.get("parent") or {}
    _surface_once(ident, promotion_wait.key(reason), promotion_wait.notice(
        reason, ident, epic=parent.get("identifier"),
        epic_lane=(parent.get("state") or {}).get("name"), **facts))


def _route_to_defect_lane(identifier: str) -> None:
    """Move a card whose own text is malformed into the broken-card lane
    (DRE-2676).

    Triage, not Green Light: the lane contract's Triage entrance is exactly
    this — "the card itself is malformed and cannot proceed as written" — and a
    sentence that claims a dependency the board does not hold is a mechanical
    fix, not a decision. Green Light is the queue that costs CEO time.

    A move rather than a comment alone, for DRE-2687's reason: about 480
    consecutive green sweeps once printed, in plain English, the exact reason
    five cards were frozen, and nobody read one. A report is a record; a move is
    a gate.

    IDEMPOTENT BY CONSTRUCTION, which is why the move is not tag-guarded the
    way the notice is: `cmd_advance` is guarded on the from-lane, so a card
    already in Triage — or one a human moved mid-sweep — is left alone, and a
    card that IS still in Queued with the defect unfixed is one the sweep
    should route again rather than leave sitting (the failure mode where the
    first sweep's comment landed and its move did not). The next sweep does not
    see the card at all: it is no longer a Queued candidate.

    A WRITE, so its failure is a write failure: the ledger fails the run red for
    medic, and it never blocks the rest of the sweep.
    """
    try:
        linear_ops.cmd_advance(identifier, prose_blockers.DEFECT_LANE, QUEUE_FROM)
    except linear_ops.LinearError as e:
        _write_failures.append(f"{identifier} prose-blocker triage move: {e}")
        print(
            f"ERROR: failed to move {identifier} to "
            f"{prose_blockers.DEFECT_LANE}: {e}",
            file=sys.stderr,
        )


def _send_to_planning(identifier: str) -> None:
    """Move a mid-epic card nobody has signed off to Planning (DRE-5900).

    Planning is where a card missing its verdict gets one (DRE-2858): it reads
    the card and its exit stamps the routing verdict and lands it back in
    Queued, where `mid_epic.carries_verdict` now lets it through. Not Triage —
    the card is not malformed; not Green Light — no decision is owed, the epic
    was already approved. Refusing it on every pass instead left DRE-5806 in
    Queued for a day with nothing able to clear it.

    The same from-lane-guarded move `_route_to_defect_lane` makes, for the same
    reasons: a card a person moved mid-sweep is left alone, a card still in
    Queued is moved again rather than left sitting, and a write failure lands
    on the ledger and never blocks the rest of the sweep.
    """
    try:
        linear_ops.cmd_advance(identifier, mid_epic.SIGN_OFF_STATE, QUEUE_FROM)
    except linear_ops.LinearError as e:
        _write_failures.append(f"{identifier} mid-epic Planning move: {e}")
        print(
            f"ERROR: failed to move {identifier} to "
            f"{mid_epic.SIGN_OFF_STATE}: {e}",
            file=sys.stderr,
        )


#: How long an approved epic may carry no post-critic round before the sweep
#: says so ON THE CARDS as well as in its own log (DRE-3059).
#:
#: The hold itself is immediate and needs no window — a plan nobody has read is
#: a plan nobody has read. What the window buys is silence while the reading is
#: still HAPPENING: the activate route posts the round record minutes after the
#: CEO's approval, and a sweep landing in that gap would stamp "the second
#: critic has not passed it" on every child of a perfectly healthy epic, then
#: promote them on the next sweep with the refusal left standing. Thirty
#: minutes is longer than the route's own run (the review's ceiling is sized
#: per plan since DRE-3241 — up to plan_critic.POST_REVIEW_TURNS_CAP, 120
#: turns at the ~9 s/turn measured on DRE-3164, plus about two minutes of
#: setup) and short enough that a genuinely stuck epic — the DRE-3058 case,
#: where the route never ran at all — is named on its cards within two sweeps.
#: A review that DIED does not wait on this window at all: it leaves a
#: tombstone the run wrote, and `plan_critic.POST_DIED_TAG` speaks at once.
#:
#: This is a decision about when to SPEAK, never about what is true: the log
#: line prints on every sweep from the first one (console-honesty rule 1).
POST_CRITIC_GRACE_MINUTES = int(os.environ.get("POST_CRITIC_GRACE_MINUTES", "30"))


def post_critic_hold_is_overdue(tag: str | None, green_lit_at: str | None,
                                bodies: list | None = None) -> bool:
    """Should this second-critic refusal be posted to the card, or only logged?

    Only the "no round at all" refusal waits (DRE-3059). A SEND_BACK is a
    decision the critic already made, so it speaks at once; and an unreadable
    green light speaks too — unknown must not silence a refusal.

    `bodies` is the epic's own thread, and it changes WHEN the notice speaks,
    never whether the hold holds. An approved epic whose activate run is held
    by the planners' Linear allowance (DRE-8616) has not started its review —
    so while `planner_allowance.held` is true the notice is logged and not
    posted, since telling the CEO to re-run a review that is merely held is
    the wrong instruction. Only then (DRE-8618): a `started` planner-hold
    receipt, an expired `held`, or none at all is timed from the green light
    as before. The planner line's rule this replaces (DRE-5177) went with the
    cap.
    """
    if tag != plan_critic.POST_UNREAD_TAG:
        return True
    if bodies and planner_allowance.held(bodies, datetime.now(UTC)):
        print(
            "promotion: the epic's activate run is held by the planners' Linear "
            "allowance — the second critic's review has not started, so the "
            "hold on its children is logged and not posted"
        )
        return False
    if not green_lit_at:
        return True
    try:
        return age_minutes(green_lit_at) >= POST_CRITIC_GRACE_MINUTES
    except ValueError:
        return True


def undecided_hold_is_overdue(green_lit_at: str | None) -> bool:
    """Should the epic cap's hold (DRE-6493) be posted to the card, or only
    logged? The activate route asks the cap and writes its note within
    minutes of the approval, so inside `POST_CRITIC_GRACE_MINUTES` the hold
    is the race this gate exists for and says nothing on the card. An
    unreadable green light speaks — unknown must not silence a refusal."""
    if not green_lit_at:
        return True
    try:
        return age_minutes(green_lit_at) >= POST_CRITIC_GRACE_MINUTES
    except ValueError:
        return True


def ask_cap_for_released_epic(epic: str, green_lit_at: str | None,
                              thread: list | None) -> str | None:
    """Ask the epic cap for an approved epic a blocker released, and record
    the answer (DRE-6618). `start`, `queue`, or None when it was not asked or
    the answer could not be recorded — the hold then stands, on the stall
    clock.

    The epic gate released `epic` this pass, and the cap's hold
    (`epic_cap.promotion_refusal`) found no start since its approval. On
    2026-10-10 that was DRE-6064: approved on 10-07 while blocked by the epic
    DRE-6063, released at build-done three days later, and its children
    refused `epic-cap-undecided` with nothing left to ask the cap again but a
    person. So the sweep asks — the four rules the activate route asks at
    approval, `epic_cap.decision` — and only where nothing else is asking:

      * the epic waited on a formal `blockedBy` relation, now met or built
        out (the gate above). An epic that waited on nothing is its activate
        route's, and the re-run act is how a person asks again;
      * its green light is known, and older than the activate route's window
        (`undecided_hold_is_overdue` is the caller's);
      * no `⏸️ epic-queued:` receipt follows the approval — a decision on
        record, whatever lane the epic is in now;
      * its activate run is not held by the planners' Linear allowance
        (`planner_allowance.held`, DRE-8616): a held run asks the cap itself
        when it starts. The planner line's rule this replaces (DRE-5177)
        went with the cap (DRE-8618).

    Then the answer is written the way it is written at approval: on `start`
    the `▶️ epic-started:` receipt, which lifts the hold for every child on
    this pass; on `queue` the label, the queued receipt and Green Light, in
    `plan.yml`'s order, where `start_queued_epics` starts it in its turn.
    Asked once per epic per pass (the caller caches the answer); the next
    pass finds the decision on record and asks nothing. Never raises: every
    read and write here is the sweep's own, and a failure is said and
    ledgered, never a bad blocker reference on the child.
    """
    record = epic_records([epic]).get(epic) or {}
    waited_on = sorted(prose_blockers.relation_ids(record))
    if not waited_on:
        print(f"epic-cap: {epic} waited on no epic, so the sweep does not ask "
              "the cap for it — its activate route asks, or the re-run act")
        return None
    if not green_lit_at:
        print(f"epic-cap: {epic}'s approval time is unknown — the sweep does not "
              "ask the cap for it this pass")
        return None
    if epic_cap.queue_on_record(thread, green_lit_at):
        print(f"epic-cap: {epic} was queued in line since its approval — that "
              "decision is on record, so the sweep does not ask again")
        return None
    if planner_allowance.held([r.get("body") or "" for r in thread or []],
                              datetime.now(UTC)):
        print(f"epic-cap: {epic}'s activate run is held by the planners' Linear "
              "allowance — it asks the cap itself when it starts")
        return None
    try:
        fleet = epic_cap.fleet_state()
        asked = epic_cap.read_epic(epic)
    except epic_cap.EpicCapError as e:
        print(f"epic-cap: the epic cap could not be read ({e}) — {epic} is not "
              "asked about this pass")
        return None
    except Exception as e:  # noqa: BLE001 — a read that failed decided nothing
        _read_failures.append(f"epic cap {epic}: {e}")
        print(f"ERROR: ask_cap_for_released_epic: {epic}: {e}", file=sys.stderr)
        return None
    answer = epic_cap.decision(fleet, epic, asked)
    try:
        if answer == "start":
            linear_ops.cmd_comment(epic, pipeline_act.receipt(
                epic_cap.STARTED_ACT,
                epic_cap.released_started_receipt(fleet, epic, waited_on)))
        else:
            linear_ops.add_label(epic, epic_cap.QUEUED_LABEL)
            linear_ops.cmd_comment(epic, pipeline_act.receipt(
                epic_cap.QUEUED_ACT, epic_cap.receipt_for(fleet, epic, asked)))
            linear_ops.cmd_advance(epic, epic_cap.GREEN_LIGHT, epic_cap.IN_PROGRESS)
    except Exception as e:  # noqa: BLE001 — one epic's write, the run red
        _write_failures.append(f"{epic} epic-cap {answer}: {e}")
        print(f"ERROR: {epic}: the cap answered {answer}, and it could not be "
              f"recorded: {e}", file=sys.stderr)
        return None
    print(f"epic-cap: {epic} — released by {', '.join(waited_on)} with no "
          f"decision on record; the sweep asked the cap, which answered {answer}")
    return answer


def epic_thread(epic: str) -> list | None:
    """The epic's comment thread WITH authorship, or None when Linear cannot
    say (DRE-3059).

    `--with-authors`, always: the second critic's round markers are this gate's
    credential, and a comment anyone with access to the epic could have left
    must not read as one (DRE-2721 review). `comment_records` is the one place
    that authorship question is answered.

    Never raises. The promotion gate calls this once per epic per sweep, and a
    read that failed is not a critic that refused — refusing every child of
    every epic on an unreadable thread would freeze the board, which is the
    same abstention `mid_epic.last_green_light` makes for the same reason
    (standards/console-honesty.md rule 1). `None` is that unknown, and
    `plan_critic.promotion_refusal` reads it as one; an epic with no comments
    at all is a DIFFERENT fact and returns `[]`.

    Where the thread comes from (DRE-5850). In `BUREAU_READ=on` the pass
    cache already holds it: whole off the work-lane board read when the epic
    has fifty comments or fewer, or off `_door_epic_threads`' one
    `comments=all` door read, made before the gate's loop, when it has more.
    Only an epic the door could not prove whole is read from Linear here —
    the newest fifty, then older pages, exactly as in `off` and `shadow`,
    where every thread past the window always is. The viewer is Linear's in
    every mode: authorship is judged against THIS process's key.
    """
    try:
        return linear_ops.comment_records(epic)
    except Exception as exc:  # noqa: BLE001 — an unreadable thread is unknown
        print(
            f"plan-critic: could not read {epic}'s review thread ({exc}) — "
            "the second-critic gate abstains on this epic this sweep",
            file=sys.stderr,
        )
        return None


def whole_epic_thread(epic: str, window: list | None) -> list | None:
    """The epic's thread for the epic cap's promotion hold (DRE-6493): the
    whole of it, never the fifty-comment window `epic_thread` may have read.

    The hold looks for ONE start note, written once, on an epic that has not
    moved a child — so markers pile up on top of it, and once fifty follow
    it a windowed read would hold every child for good (the window cost two
    approved epics on 2026-10-02, DRE-5639). A window shorter than fifty is
    the whole thread already, and inside a pass the whole read is the
    cache's. None when the window was unreadable or the whole read fails —
    the hold abstains on it, as `epic_thread` explains.
    """
    if window is None or len(window) < linear_ops.COMMENT_WINDOW:
        return window
    try:
        return linear_ops.comment_records(epic, whole_thread=True)
    except Exception as exc:  # noqa: BLE001 — an unreadable thread is unknown
        print(
            f"epic-cap: could not read {epic}'s whole thread ({exc}) — "
            "the cap's promotion hold abstains on this epic this sweep",
            file=sys.stderr,
        )
        return None


#: The fields `comment_records` reads off every comment: a cached thread that
#: lacks one is not a thread the gate can be served from.
_EPIC_THREAD_FIELDS = ("body", "user", "createdAt")
_IDENTIFIER = re.compile(r"\b[A-Z][A-Z0-9]*-\d+\b")


def _door_epic_threads(epic_ids: Iterable[str]) -> None:
    """Put the named epics' WHOLE threads in the pass cache from the door
    (DRE-5850), so `epic_thread` costs no Linear request in `on`.

    One `/cards?comments=all` read for every epic whose thread the pass does
    not already hold whole. The door answers all-or-nothing, so:

    * FRESH — every thread is whole and goes to the cache
      (`linear_ops.remember_comments`).
    * `thread-incomplete` naming some — those are left to Linear, read as
      today when the gate asks; the rest are asked of the door ONCE more, so
      this costs at most two door reads per pass.
    * any other UNKNOWN, or a door that is unavailable — every epic is left
      to Linear this pass; the client's own rules decide whether the door is
      used again.
    * `linear-hold` (or a 429 with the key held) — BoardHeld: the phase is
      skipped with no Linear call (Stage 2 item 34). A hold the busy-thread
      read already got this pass (`_thread_hold`, DRE-8907) is that answer,
      with no request at all.

    The viewer is never taken from the door: its `viewer.id` is the
    console's key, and authorship is judged against THIS process's.
    `off` and `shadow` ask nothing and print nothing.
    """
    if bureau_read.mode() != "on":
        return
    wanted = sorted({
        ident for ident in epic_ids
        if ident and linear_ops._cached_thread(ident, _EPIC_THREAD_FIELDS) is None
    })
    if not wanted:
        return
    if _thread_hold:
        raise BoardHeld(_thread_hold[0])
    served: list[str] = []
    to_linear: list[str] = []
    incomplete: list[str] = []
    other: str | None = None
    ask = wanted
    for attempt in (1, 2):
        if not bureau_read.enabled():
            # A stopped door is never asked, so the client cannot name this
            # Linear read: it is named here (DRE-8796).
            bureau_read.note_fallback("cards", bureau_read.disabled_reason() or "unavailable")
            other, to_linear = "door unavailable", to_linear + ask
            break
        try:
            read = _door_asked("epic-threads", bureau_read.cards, ask,
                               comments="all", relations=False)
        except bureau_read.ReadUnknown as e:
            if e.skip:
                raise BoardHeld(e.reason) from e
            named = sorted(set(_IDENTIFIER.findall(e.detail)) & set(ask))
            if e.reason == "thread-incomplete" and named:
                incomplete += named
                to_linear += named
                ask = [ident for ident in ask if ident not in named]
                if ask and attempt == 1:
                    continue
            else:
                other = "door unavailable" if e.unavailable else e.reason
            # The second answer was not whole either: what is left is Linear's
            # this pass — never a third door read.
            to_linear += ask
            break
        for node in read.nodes:
            linear_ops.remember_comments(node.get("identifier"), node.get("comments"))
        served += ask
        break
    reasons = []
    if incomplete:
        reasons.append(f"thread-incomplete: {', '.join(incomplete)}")
    if other:
        reasons.append(other)
    print(f"promotion: epic threads — {len(served)} from the door in one read, "
          f"{len(to_linear)} read from Linear ({'; '.join(reasons) or 'none'})")


def takes_no_slot(bodies) -> bool:
    """Is this card bound for a PERSON — moved by the sweep, never dispatched?

    WORKBENCH and OPERATOR, read off the vocabulary rather than spelled here:
    a verdict the sweep promotes (`sweep_promotes`) that no run is dispatched
    at (`is_promotable`). Such a card takes no slot under MAX_WIP, so a fleet
    at its cap does not hold it (DRE-3385). False for a FLEET card, for a
    verdict bound somewhere else, and for a card carrying no verdict at all —
    none of those passes a full cap. Pure: `bodies` came with the candidates
    query, so asking spends no Linear read.
    """
    verdict = routing_verdict.verdict_on(bodies)
    return (
        verdict is not None
        and routing_verdict.sweep_promotes(verdict)
        and not routing_verdict.is_promotable(verdict)
    )


def _newest_limit_marker_at(records: list) -> datetime | None:
    """When the thread's newest limit marker was posted, or None — the
    reading `_limit_marker_created_at` makes off a board card, made here off
    `comment_records`' rows."""
    for row in reversed(records):
        if dead_run.parse_limit_marker(row.get("body") or "") is None:
            continue
        try:
            return datetime.fromisoformat((row.get("created_at") or "").replace("Z", "+00:00"))
        except ValueError:
            return None
    return None


def _planning_read_card(identifier: str) -> dict | None:
    """`identifier` off this pass's Planning/Intake board read
    (`_fleet_or_linear`'s cached answer) in `BUREAU_READ=on`, for no request
    at all (DRE-8907) — or None: `off` and `shadow`, a pass that has not made
    that read, or a card not on it."""
    if bureau_read.mode() != "on":
        return None
    for card in _fleet_lane_cards.get(DOOR_LINEAR_LANES) or ():
        if card.get("identifier") == identifier:
            return card
    return None


def clock_planning_epics(candidates: list[dict], now: str) -> None:
    """The epic its children wait on, read back as a clock (DRE-8815).

    On 2026-11-01 epic DRE-8698's plan run died after posting the plan, in a
    shell step that left no limit-death marker, and nothing moved the epic
    on. Its nine children waited five hours behind their ordinary
    `epic-not-active` receipts, each a declared wait, and nothing else was
    said until a person found it.

    So the full sweep groups the Queued cards it already read — every repo's
    — by their parent epic, and builds ONE `promotion_stall.EpicWait` per epic
    in Planning, never one per child. Cheapest first: the children's oldest
    receipt comes off the pass's board read, and an epic under
    `STALL_MINUTES` or undated stops there. Only past that gate are the epic
    (`get_issue`, for its lane and labels — in `BUREAU_READ=on` taken off the
    pass's Planning board read when the epic is on it, DRE-8907), its thread
    and the plan stub's runs read. It is clocked when the epic is this
    sweep's (its `repo:` label names this repo, where the relay dispatches
    its plan runs), carries neither `needs-human` nor `hand-built`, has no
    limit-death marker still inside its wait (the Planning watchdog's
    reading), and its newest plan run is dead or absent. Then the epic gets
    one `🚨 promotion-stalled:` receipt
    per newest run and one ledger entry per pass, which
    `standing_defect_alert.settle` raises as one console alert for the epic.

    A read that fails says one ERROR line and puts the epic on
    `_ledger_unread`, so the alert is neither raised nor resolved on a guess.
    """
    import promotion_stall  # noqa: PLC0415 — the stall clock's records

    waiting: dict[str, list[str]] = {}
    for card in candidates:
        parent = card.get("parent") or {}
        if ((parent.get("state") or {}).get("name") == promotion_stall.EPIC_CLOCKED_LANE
                and parent.get("identifier")):
            waiting.setdefault(parent["identifier"], []).append(card["identifier"])
    key = promotion_wait.key(promotion_wait.EPIC_NOT_ACTIVE)
    at = datetime.fromisoformat(now.replace("Z", "+00:00"))
    for epic in sorted(waiting, key=lambda e: int(e.split("-")[1])):
        kids = waiting[epic]
        try:
            receipt_at = promotion_stall.oldest(
                linear_ops.first_comment_at(kid, key) for kid in kids)
        except linear_ops.LinearError as e:
            print(f"ERROR: could not read when {epic}'s children were first told "
                  f"they wait on it — not clocked this sweep: {e}", file=sys.stderr)
            _ledger_unread.append(f"{epic}'s waiting children's receipt age ({type(e).__name__})")
            continue
        record = promotion_stall.EpicWait(epic, promotion_stall.EPIC_CLOCKED_LANE,
                                          len(kids), receipt_at, None)
        if not promotion_stall.receipt_aged(record, now):
            continue  # young or undated: nothing more is read for it
        issue = _planning_read_card(epic)
        if issue is None:
            try:
                issue = linear_ops.get_issue(epic)
            except linear_ops.LinearError as e:
                print(f"ERROR: could not read epic {epic}, which {len(kids)} Queued "
                      f"card(s) wait on — not clocked this sweep: {e}", file=sys.stderr)
                _ledger_unread.append(f"epic {epic} ({type(e).__name__})")
                continue
        lane = (issue.get("state") or {}).get("name")
        if lane != promotion_stall.EPIC_CLOCKED_LANE:
            continue  # it left Planning since the board read: nothing to clock
        repo = card_repo(issue)
        if repo is None or repo not in validate_card.VALID_SLUGS:
            print(f"promotion: epic {epic} stands in {lane} with {len(kids)} "
                  "card(s) waiting on it and carries no repo: label the repo map "
                  "routes — no sweep clocks it")
            continue
        if repo != REPO_SLUG:
            continue  # the sweep of the repo its plan runs go to speaks for it
        labels = {(lbl.get("name") or "").lower()
                  for lbl in (issue.get("labels") or {}).get("nodes", [])}
        owned = labels & {HOLD_LABEL.lower(), HAND_BUILT_LABEL.lower()}
        if owned:
            print(f"promotion: epic {epic} carries {', '.join(sorted(owned))} — a "
                  "person owns it, so it is not clocked")
            continue
        try:
            thread = linear_ops.comment_records(epic)
        except Exception as e:  # noqa: BLE001 — unknown is not "no marker"
            print(f"ERROR: could not read epic {epic}'s thread — whether a limit "
                  f"recovery owns it is unknown, so it is not clocked this sweep: {e}",
                  file=sys.stderr)
            _ledger_unread.append(f"epic {epic}'s thread ({type(e).__name__})")
            continue
        marker = limit_recovery.waiting([row.get("body") or "" for row in thread])
        if marker is not None:
            ends = limit_wait_ends(marker, _newest_limit_marker_at(thread))
            if ends is not None and at < ends:
                print(_limit_wait_line(epic, marker, ends))
                continue
        try:
            run = newest_plan_run(epic)
        except PlanRunsUnreadable as e:
            print(f"ERROR: could not read epic {epic}'s newest plan run ({e}) — "
                  "not clocked this sweep", file=sys.stderr)
            _ledger_unread.append(f"epic {epic}'s newest plan run")
            continue
        record = record._replace(lane=lane, run=run)
        age = promotion_stall.epic_stalled(record, now)
        if age is None:
            if run is not None and not promotion_stall.run_dead(run):
                print(f"promotion: epic {epic}'s newest plan run {run.id} is "
                      f"{run.conclusion or run.status} — Planning is working, not clocked")
            continue
        _surface_once(
            epic,
            promotion_stall.epic_once_key(record),
            pipeline_act.receipt("promotion-stalled", promotion_stall.epic_notice(record, now)),
        )
        entry = promotion_stall.epic_ledger_line(record, age)
        _stale_defects.append(entry)
        print(f"ERROR: {entry}", file=sys.stderr)


def promote_ready(
    active_count: int, candidates: list[dict] | None = None, *, close_epics: bool = False,
    resolve_blockers: bool = False, ask_cap: bool = False, clock_epics: bool = False,
) -> int:
    """Auto-promote Queued cards whose blockers are all Done.

    Two gates, because there are two ways a card can have been approved
    (DRE-2735). A CHILD is gated on its parent epic's state: a human moved that
    epic, and that decision covers everything under it (DRE-1893). A PARENTLESS
    card — the one-off, which goes straight to Queued and which nothing
    escalates by design — has no approval to inherit, so its VERDICT is the
    approval, written at Planning exit. Refusing it for want of a parent left
    the most common thing anyone files sitting in Queued forever.

    `candidates` — Queued cards in `backlog_children`'s shape — replaces the
    whole-Queued read when the caller already knows which cards a moment can
    have changed (the merge path, DRE-3236). Every gate below is the same.

    `close_epics` — the full sweep's — closes this repo's finished epics among
    the candidates first, off the same list (DRE-6410): Queued is one of
    `EPIC_CLOSE_LANES`, and this is the pass's one read of it, made after
    `carry_epics_out_of_todo` (DRE-5347). Their children come off the pass's
    epic record, one paged request for them all, and an epic it closes is no
    longer a candidate.

    THREE verdicts leave this lane, not one (DRE-3385). FLEET is promoted and
    dispatched; WORKBENCH and OPERATOR are promoted and NOT dispatched — the
    marks their verdict declares go on first, so the card never sits in
    Hand-work unmarked, and the receipt says whose turn it is. Only a verdict routed
    somewhere else (PARKED, NEEDS WORK) or no verdict at all is refused. The
    hand-built promotions do not spend the WIP budget either: nothing is
    dispatched for them, so they take no slot, and a Queued holding 33
    operator cards must not eat the fleet's promotion budget on its way out.

    And they do not WAIT on it. The cap is asked per card, never once for the
    sweep: a fleet at — or over — its cap holds every card a run would be
    dispatched for, and still carries a WORKBENCH or OPERATOR card to Hand-work,
    because "a hand-built card needs no room" (the lane contract's words). An
    early return at the cap starved a person's card on every ordinary busy day
    (PR #430's review); so did breaking out of the loop once the budget was
    spent, since a person's card can stand anywhere in the order.

    And a refusal is read back as a clock (DRE-4210). Every exit that leaves a
    card of this repo in Queued for a reason that is NOT a declared wait —
    a refusal no sweep can clear, or a hold a person must lift — is recorded,
    dated by its receipt. After the loop a clocked refusal standing two hours
    is named on the card ONCE and on the red-run ledger every sweep, and a
    board at WIP 0 with nothing dispatched and cards standing refused or held
    says so, and goes red once the oldest receipt is an hour old
    (`promotion_stall`, DRE-4207). The red is `_stale_defects`, which `main`
    already exits on; the medic reads it as a standing defect (DRE-6467).

    `resolve_blockers` — the full sweep's alone — hands a card carrying an
    open agent blocker to its class's action module (DRE-6448). Never on a
    `--promote-only` pass: the merge path runs those under the qa-bot's token.

    `ask_cap` — the full sweep's alone too — asks the epic cap for an approved
    epic a blocker released with no decision on record, once per epic, when
    its children meet the cap's hold (`ask_cap_for_released_epic`, DRE-6618).
    Never on a `--promote-only` pass: the activate route runs one right after
    asking the cap itself.

    `clock_epics` — the full sweep's alone as well — reads back the epics in
    Planning that this pass's Queued cards wait on, one record per epic,
    and clocks the one whose plan run is dead (`clock_planning_epics`,
    DRE-8815). Never on a `--promote-only` pass, which reads only a merge's
    dependents.
    """
    global _queued_cards
    # The clock is the pure half (DRE-4207); imported here because this pass is
    # its only caller.
    import promotion_stall  # noqa: PLC0415 — the stall clock's one caller (DRE-4210)

    # ONE time for the whole pass, so every record is aged against the same
    # instant — and a test pins it by patching the module's clock.
    now = datetime.now(UTC).isoformat()
    # Every card this pass left in Backlog refused or held (DRE-4210) — never
    # a declared wait: a `blockedBy`, an inactive epic, the WIP budget, a PARKED
    # verdict, an epic, another repo's card, or a card the pass moved.
    refused: list = []

    def stand(identifier: str, tag: str, needle: str | None,
              epic: str | None = None) -> None:
        """Record `identifier` as standing refused or held under `tag`, dated
        by the oldest comment carrying `needle` — the receipt the refusal or
        the hold left. No needle, no receipt: unknown, which is never stale.
        Served from the pass's board read inside a sweep; a read that fails
        is said once and the card stays undated, never the sweep's end.
        `epic` names the epic a refusal is lifted on, for the stall notice."""
        first_seen = None
        if needle is not None:
            try:
                first_seen = linear_ops.first_comment_at(identifier, needle)
            except linear_ops.LinearError as e:
                print(
                    f"ERROR: could not read when {identifier}'s {tag} receipt was "
                    f"first posted — its age is unknown, so it is not clocked "
                    f"this sweep: {e}",
                    file=sys.stderr,
                )
                if promotion_stall.clocked(tag):
                    _ledger_unread.append(
                        f"{identifier}'s {tag} receipt age ({type(e).__name__})")
        refused.append(promotion_stall.Refused(identifier, tag, first_seen, epic))

    # Which cap, and from where (DRE-3994): a run that holds or promotes must
    # say what it was holding to, or a repo at "0" promoting at 8 reads exactly
    # like a repo at 8.
    for line in MAX_WIP_IGNORED:
        print(line)
    print(f"promotion: WIP cap {MAX_WIP}, read from {MAX_WIP_SOURCE}")
    budget = MAX_WIP - active_count
    if budget <= 0:
        # Said, not returned on (DRE-3385): this holds the cards a run would be
        # dispatched for. A card bound for a person is still read below.
        print(
            f"promotion: WIP at cap ({active_count}/{MAX_WIP}) — no card is "
            "dispatched this sweep; a hand-built card needs no room and is "
            "still considered"
        )
    promoted = 0
    parentless = 0  # of `promoted` — the new path, reported rather than inferred
    by_hand = 0  # of `promoted` — WORKBENCH/OPERATOR, moved but never dispatched
    spent = 0  # of `budget` — only a card a run IS dispatched for takes a slot
    waiting_reported = False  # the budget-spent line is ONE per sweep (DRE-2918)
    # Cache the epic-level gate per parent epic: it is the same answer for every
    # child of that epic, so consult Linear once per epic per sweep (DRE-1772).
    epic_gate: dict[str, bool] = {}
    # Same shape, same reason, for the epic's green light (DRE-2739) — one
    # history read per epic per sweep, shared by all its children.
    green_light: dict[str, str | None] = {}
    # And for the second critic's round markers (DRE-3059) — one comment read
    # per epic per sweep. `None` means the read FAILED, which is not the same
    # fact as an epic with no comments and must not be cached as one.
    post_critic: dict[str, list | None] = {}
    # The same thread whole, for the epic cap's hold (DRE-6493) — read past
    # the window only for an epic whose window is full, once per sweep.
    cap_thread: dict[str, list | None] = {}
    # And the cap's answer, where this pass asked it (DRE-6618) — once per
    # epic: `start`, `queue`, or None for a hold the pass left standing.
    cap_asked: dict[str, str | None] = {}
    # THE ORDER, and the only rule that decides it (DRE-6567): Urgent first,
    # then card number ascending within each. Every gate below decides
    # WHETHER a card goes, never in what order. By number alone, an Urgent
    # fix filed today waited behind every older ready card — on 2026-10-09
    # DRE-6560 was the 31st of 31 at a full cap, and the fix the cap was
    # waiting on. A card read with no `priority` sorts among the rest.
    if candidates is None:
        # The whole lane, kept for the proof-waiting late list (DRE-7965),
        # which reads it after this pass at no request of its own.
        candidates = _queued_cards = backlog_children()
    candidates = sorted(
        candidates,
        key=lambda c: (c.get("priority") != URGENT_PRIORITY,
                       int(c["identifier"].split("-")[1])),
    )
    if close_epics:
        backlog_epics = closable_epics(candidates, QUEUE_LANE)
        closed = set(close_finished_epics(backlog_epics) or ())
        candidates = [c for c in candidates if c["identifier"] not in closed]
        # The same set, less what just closed, for the full sweep's return
        # pass (DRE-6653): an epic waiting on a blocker is one of these.
        _backlog_epics.update(backlog_epics - closed)
    # ONE read for every epic this gate will ask about (DRE-3642), before the
    # loop rather than inside it: `epic_gate` above already made it one read
    # per EPIC per sweep, and on a board with nine active epics that was still
    # nine requests. Pure computation over cards the pass has already read —
    # this repo's candidates, with a parent whose lane the gate would consult —
    # so a card the loop never reaches costs nothing extra to have named here.
    # On a full sweep the close ran first and every one of them is already in
    # the record, so this line spends nothing at all.
    #
    # The same read serves the epic's green light below (DRE-3644) — a Done
    # epic's too, for the follow-on child the parent check admits (DRE-7948).
    gated_epics = {
        (card.get("parent") or {}).get("identifier")
        for card in candidates
        if card_repo(card) == REPO_SLUG
        and card.get("parent")
        and epic_parent_admits(
            card, ((card.get("parent") or {}).get("state") or {}).get("name"))
    }
    epic_records(gated_epics)
    # And the same epics' whole threads, for the second critic's gate below:
    # ONE door read in `on`, so a thread past fifty comments is not paged
    # from Linear every pass (DRE-5850). Nothing in `off` and `shadow`.
    _door_epic_threads(gated_epics)
    for index, card in enumerate(candidates):
        # The ONE deliberately silent exit in this loop (DRE-2918). The sweep is
        # per-repo over the whole team's Backlog, so speaking here would make
        # every repo print a line for every other repo's every card, every
        # fifteen minutes — burying the exits that must speak.
        if card_repo(card) != REPO_SLUG:
            continue  # deliberately silent: another repo's card, see above
        labels = [lbl["name"].lower() for lbl in card["labels"]["nodes"]]
        # The comments come free with the candidates query (DRE-2929), and two
        # gates below read them — the epic test and the verdict. One
        # comprehension, hoisted to the first of them.
        bodies = card_comment_bodies(card)
        blocker = open_agent_blocker(card)
        # The cap, asked PER CARD (DRE-3385). With the budget gone, only a card
        # bound for a person goes on — WORKBENCH or OPERATOR: the sweep moves
        # it and no run is dispatched at it, so it takes no slot. Everything
        # else stops here, before any gate below spends a Linear read or posts
        # a refusal on a sweep with no room to act: a FLEET card, and equally a
        # card with no verdict or one bound somewhere else, exactly as when
        # the loop broke. The verdict is read off comments the candidates query
        # already returned, so asking costs nothing. `budget` may be negative
        # (a cap lowered under work in flight); `spent >= budget` holds then too.
        # A card carrying an open blocker takes no slot (DRE-6448): it is
        # resolved below and never promoted on this pass.
        if spent >= budget and not takes_no_slot(bodies) and blocker is None:
            # ONE line per sweep, not one per card (DRE-2918): a 200-card
            # Backlog must not print 200 lines. Said at the FIRST card held —
            # the count is already exact there, because `spent` never falls and
            # a hand-built promotion never raises it, so every later card of
            # this repo's that needs a slot is held too. `candidates` is in
            # promotion order — Urgent first, then by number (DRE-6567) — so
            # the first card left waiting is not always the lowest-numbered,
            # and the line asks for that by number rather than by position.
            if not waiting_reported:
                waiting_reported = True
                unconsidered = [
                    c for c in candidates[index:]
                    if card_repo(c) == REPO_SLUG
                    and not takes_no_slot(card_comment_bodies(c))
                    and open_agent_blocker(c) is None
                ]
                lowest = min(
                    unconsidered, key=lambda c: int(c["identifier"].split("-")[1]))
                print(
                    f"promotion: WIP budget spent ({spent}/{max(budget, 0)} "
                    f"dispatched) — {len(unconsidered)} candidate(s) not "
                    f"considered this sweep, lowest-numbered {lowest['identifier']}"
                )
                # A waiting Urgent card is named in the sweep's own log
                # (DRE-6567), so a person can see it and decide — whether one
                # may take a slot over the cap is theirs, not this line's.
                # Every Urgent card the cap held, not only the ready ones: the
                # cap stops a card before any gate below is asked, and asking
                # them here would spend reads on a sweep with no room to act.
                urgent = [c["identifier"] for c in unconsidered
                          if c.get("priority") == URGENT_PRIORITY]
                if urgent:
                    print(
                        "promotion: Urgent card(s) held at the cap, gates not "
                        f"yet asked: {', '.join(urgent)}"
                    )
            # Said on the card, once (DRE-8646), off two facts already in
            # hand and no Linear read: a hand-applied hold names `held`, an
            # epic that does not admit the card `epic-not-active`, and only
            # then the budget. The epic gate and the cap's queue each cost a
            # read, so they are said past this exit, on a pass with room.
            waiting_on = card.get("parent")
            _say_promotion_wait(card, bodies, promotion_wait.budget_reason(
                labels, bodies,
                not waiting_on or epic_parent_admits(
                    card, (waiting_on.get("state") or {}).get("name"))),
                active=active_count, cap=MAX_WIP)
            continue
        if card_is_epic(card, bodies):
            print(
                f"promotion: {card['identifier']} is an epic — epics are "
                "promoted by humans, never by the sweep; skipping"
            )
            continue
        # The hold's REASON decides, not the bare label (DRE-6182, DRE-6427):
        # the registry's answer, asked the way `live_promotion_refusal` asks
        # it. A card held as an operator step is one the sweep does not stand
        # down for — it goes on through the gates below, and is lifted just
        # before the move. Asked of `hold` directly and never through the
        # module-level `held()`: this function binds a local `held` (the
        # blockers message below), so that name here is UnboundLocalError.
        #
        # A person's card under a hand-applied hold goes on too (DRE-8646):
        # OPERATOR or WORKBENCH, `needs-human` with no stamp. It meets every
        # gate below and is carried to Hand-work with its label kept — the
        # lane a person works from, which dispatches nothing. One predicate,
        # asked here and at the live re-check, so the two reads agree.
        if (hold.respects(labels, bodies, "sweep")
                and not promotion_wait.admits_manual_hold(labels, bodies)):
            # A deliberately held card is exactly what "why is this not moving"
            # is asking about, so it says so (DRE-1403 held it, DRE-2918 made
            # the hold legible).
            print(
                f"promotion: {card['identifier']} is held for a human "
                f"('{HOLD_LABEL}' label, reason={hold.reason_of(labels, bodies)}) "
                "— never auto-promoted; skipping"
            )
            # And on the card, once, for a hold a person applied by hand
            # (DRE-8646). A stamped hold already says why on the card.
            if hold.reason_of(labels, bodies) == "manual":
                _say_promotion_wait(card, bodies, promotion_wait.HELD)
            # Left in Backlog wearing the label (DRE-4210): dated by the stamp a
            # pipeline park writes; a label applied by hand has none.
            stand(card["identifier"], HOLD_LABEL, hold.STAMP_PREFIX)
            continue
        parent = card.get("parent")
        if parent and not epic_parent_admits(card, parent["state"]["name"]):
            # DRE-1893 unchanged: a child must not build while its epic is
            # unapproved, whatever verdict the child itself carries. Said out
            # loud so the sweep log distinguishes this from the parentless
            # refusal below — different facts, different next actions. A Done
            # epic's follow-on child goes on to the gates below (DRE-7948).
            print(
                f"promotion: {card['identifier']}'s epic {parent['identifier']} is "
                f"not active ({parent['state']['name']}) — skipping"
            )
            _say_promotion_wait(card, bodies, promotion_wait.EPIC_NOT_ACTIVE)  # DRE-8646
            continue
        # A dependency is a `blockedBy` relation (DRE-2676). A description line
        # that CLAIMS one the board does not hold is a defect in the card, not a
        # dependency — so it refuses the card, out loud, and routes it, rather
        # than adding a phantom blocker nothing will ever clear.
        #
        # Checked first, and outside the read-guard below, because the sentence
        # is wrong whatever the card's epic, verdict or blockers say. Suspected
        # on the board read, which costs nothing, and confirmed on a FRESH read
        # of the card before anything is posted or moved (DRE-8851): the board
        # read can predate a relation an operator has since added, and a card
        # was once refused for lacking one Linear already held. No fresh
        # answer, no refusal — and no promotion either.
        #
        # Unless the card's relations were not read to the end (DRE-5379). Then
        # neither answer is safe — the prose may name a blocker the unread rest
        # holds, and the page may show no live blocker while the card has one —
        # so the card is neither refused nor promoted, and the log says why.
        if prose_blockers.relations_unknown(card):
            print(
                f"promotion: {card['identifier']}'s blockers are UNKNOWN "
                f"({prose_blockers.UNKNOWN_TAG}) — its inverse relations were "
                "not read to the end; neither refused nor promoted — skipping"
            )
            continue
        undeclared = prose_blockers.undeclared_claims(card)
        if undeclared:
            suspected = undeclared
            undeclared, unread = fresh_undeclared_claims(card)
            if unread is not None:
                print(
                    f"promotion: {card['identifier']}'s board read holds no "
                    f"relation for {', '.join(sorted(suspected))}, and {unread} "
                    f"— no {prose_blockers.CARD_TAG} refusal on the board read "
                    "alone; neither refused nor promoted — skipping"
                )
                continue
            if suspected - undeclared:
                print(
                    f"promotion: {card['identifier']}'s board read held no "
                    f"relation for {', '.join(sorted(suspected - undeclared))}; "
                    "a fresh read does — not refused"
                )
        if undeclared:
            # The epic gate's rule (DRE-9319): an archived, closed claim is
            # history, and an unreadable one decides nothing.
            history, unread = archived_history(undeclared)
            if unread is not None:
                print(
                    f"promotion: {card['identifier']}'s description claims "
                    f"{', '.join(sorted(undeclared))} with no relation, and "
                    f"{unread} — no {prose_blockers.CARD_TAG} refusal on a "
                    "claim nobody could read; neither refused nor promoted — "
                    "skipping"
                )
                continue
            if history:
                print(
                    f"promotion: {card['identifier']}'s prose names "
                    f"{', '.join(sorted(history))}, archived by Linear after "
                    "it closed — history, not a defect; not refused"
                )
            undeclared -= history
        if undeclared:
            notice = prose_blockers.card_refusal(card["identifier"], undeclared)
            print(
                f"promotion: {card['identifier']} is not being promoted — "
                f"{notice.splitlines()[0]}"
            )
            # Told once, then routed. Both are WRITES, so both sit outside the
            # read-guard and neither may end the sweep for anyone else.
            _surface_once(card["identifier"], prose_blockers.CARD_TAG, notice)
            _route_to_defect_lane(card["identifier"])
            continue
        # An open agent blocker (DRE-1585) is never promoted on the pass that
        # reads it — that redispatches into the same wall (DRE-1572). The full
        # sweep hands it to its class's module (DRE-6448), outside the read
        # guard: the resolver WRITES, and a refused write is no bad reference.
        if blocker is not None:
            ident = card["identifier"]
            head = f"promotion: {ident} agent-blocker class={blocker.cls}"
            stands = True  # left in Backlog with its marker open (DRE-4210)
            if not resolve_blockers:
                print(f"{head} — not resolved this pass: blockers are resolved by the full sweep")
            else:
                try:  # ONE live read in the gate's shape: decide on the card as it is NOW
                    found = _live_queued_card(ident)
                except linear_ops.LinearRateLimited:
                    raise  # the run's own exit code (DRE-2923), never one card's problem
                except linear_ops.LinearError as e:
                    found = None
                    print(f"{head} — not resolved this pass: it could not be read live ({e})")
                if found == []:
                    stands = False
                    print(f"{head} — no longer in {QUEUE_LANE} since the board was read — skipping")
                elif found and (blocker := open_agent_blocker(found[0])) is None:
                    stands = False
                    print(f"{head} — resolved since the board was read — skipping")
                elif found:
                    try:
                        pair = blocker_resolve.resolve_blocker(found[0], blocker, repo=REPO)
                    except linear_ops.LinearRateLimited:
                        raise  # as above, and a LinearError, so caught first
                    except Exception as e:  # noqa: BLE001 — one card's failure, the run red
                        _write_failures.append(f"{ident} agent-blocker class={blocker.cls}: {e}")
                        print(f"ERROR: {ident} agent-blocker class={blocker.cls} — not "
                              f"resolved: {e}", file=sys.stderr)
                    else:
                        # None: the resolver printed its own line, marker open.
                        if pair is not None:
                            stands = False
                            print(f"promotion: {ident} agent-blocker class={blocker.cls} "
                                  f"resolved — {pair[0]}: {pair[1]}")
            if stands:
                stand(ident, "agent-blocker", BLOCKER_MARKER)
            continue
        # Per-card isolation (DRE-2035): everything from here on may read Linear
        # per THIS card, and a LinearError from any of those gate-evaluation
        # reads must skip this one card (loudly, with a one-time comment), never
        # kill the gate for the rest of the fleet. The mutations that follow are
        # DELIBERATELY outside it — a write failure there is a write failure,
        # not a bad reference, and must not stamp the card with a false
        # "reference doesn't resolve" diagnostic (critic PR #89).
        #
        # Since DRE-2676 the reads inside report their own failures and return
        # (`_fetch_epic_relations`, `mid_epic.last_green_light`), and the gate
        # no longer resolves a prose reference's state at all — so the typo'd id
        # this guard was built for is now caught above and routed. The guard
        # stays because this is where the gate's reads live, and an unguarded
        # one added later is what took the whole fleet's sweep down.
        #
        # Two refusals can hold a card here, each with its own idempotency tag
        # so one does not silence the other's notice (DRE-2739, DRE-2724).
        refusal: str | None = None
        refusal_tag = mid_epic.NO_VERDICT_TAG
        # Whether the refusal is also POSTED, or only logged this sweep. Every
        # refusal here speaks on the card by default; the one exception is the
        # second critic's review still being IN FLIGHT (DRE-3059) — see
        # POST_CRITIC_GRACE_MINUTES.
        surface_refusal = True
        # Whether the refusal is the mid-epic one, which is the only refusal
        # here that also MOVES the card — to Planning, for the routing verdict
        # it lacks (DRE-5900).
        to_planning = False
        try:
            # Epic-level gate (DRE-1772): even an active (plan-approved) epic
            # must not start its children while the epic itself is blocked-by a
            # prerequisite epic that has not shipped. Composes with the
            # card-level gate, MAX_WIP, and the DRE-1585 agent-blocker guard
            # below. A parentless card has no epic to gate on — asking Linear
            # about one would be a query about a card that does not exist.
            epic_id = parent["identifier"] if parent else None
            if epic_id is not None:
                if epic_id not in epic_gate:
                    epic_gate[epic_id] = epic_blockers_unmet(epic_id)
                if epic_gate[epic_id]:
                    # The epic gate printed WHICH fact holds the epic — an
                    # unfinished blocker epic, or a prose defect on the epic
                    # itself (DRE-2676) — so this line points at it rather
                    # than naming one of the two and being wrong half the time.
                    print(
                        f"promotion: {card['identifier']}'s epic {epic_id} is not "
                        "releasing its children — see the epic-gate line above "
                        "for which — skipping"
                    )
                    # A write inside the read-guard, safe there: it reports
                    # its own failure and never raises one (DRE-8646).
                    _say_promotion_wait(card, bodies, promotion_wait.EPIC_GATE)
                    continue
            # THE GATE (DRE-2676): the non-terminal formal `blocks` relations,
            # and nothing else. Read inline off the query the candidates came
            # from — a relation carries its blocker's state, so a blocker it
            # returns is unmet by construction and the gate never spends a
            # read per blocker per card per sweep to learn what it was handed.
            # The one exception is an In Progress blocker (DRE-7774): an epic
            # there is released at build-done, as an epic's blocker epic is
            # (DRE-6407), and learning that it is an epic costs one read per
            # blocker per pass — `card_relation_blockers`.
            states = prose_blockers.blocker_states(card)
            unmet, released = card_relation_blockers(card)
            for b, still_open in released.items():
                print(
                    f"promotion: {card['identifier']}'s blocker {b} ({states[b]}) is "
                    "released at build-done: it has no buildable child left — "
                    f"open: {still_open}"
                )
            if unmet:
                # This is the exit that froze DRE-2826 for a sweep while saying
                # nothing at all (DRE-2918): the card was held by a formal
                # blockedBy relation to DRE-2825, then In Review, and the run
                # mentioned the card zero times. Name the blocker, its state,
                # and its SOURCE — which since DRE-2676 is always a relation,
                # said out loud rather than assumed, because "declared by a
                # description line" is now a defect and never a hold.
                held = "; ".join(
                    f"{b} ({states[b]}), declared by a formal blockedBy relation"
                    + (f" — not built out: {why}" if why else "")
                    for b, why in unmet.items()
                )
                print(f"promotion: {card['identifier']} is held by {held} — skipping")
                continue
            # Mid-epic discovery (DRE-2739): a card added to an epic AFTER it was
            # green-lit dispatches an agent on this very sweep — within fifteen
            # minutes — whether or not anyone has read it. Right for a card the
            # plan anticipated, wrong for one nobody has seen. So it carries a
            # verdict before it joins: Layer 1 is not waived, only the green
            # light is. An epic whose green light Linear cannot report abstains
            # (mid_epic.promotion_refusal) — never refuses the whole roster.
            # There is no green light to read for a card with no epic.
            # `bodies` is read once above, at the epic test — a pure
            # comprehension over the query's own inline comments, so hoisting
            # it buys the second reader nothing and costs nothing.
            if epic_id is not None:
                if epic_id not in green_light:
                    # Off the record the epic gate above just read (DRE-3644).
                    green_light[epic_id] = mid_epic.last_green_light(
                        linear_ops, epic_id,
                        issue=epic_records([epic_id]).get(epic_id),
                    )
                # The second critic's release (DRE-3059), asked FIRST because
                # it is the epic-level fact: a plan the second critic has not
                # passed releases no child, whatever that child carries. Under
                # DRE-5268 the second critic reads a plan before it reaches
                # Green Light, and the sweep releases children only on its PASS
                # for the epic's current planning attempt. Before this call
                # nothing read that rule, so the sweep promoted DRE-3026 and
                # DRE-3027 eighty-two seconds after their epic was approved,
                # with no second-critic verdict on it at all.
                if epic_id not in post_critic:
                    post_critic[epic_id] = epic_thread(epic_id)
                refusal = plan_critic.promotion_refusal(
                    card["identifier"],
                    epic_id,
                    green_light[epic_id],
                    post_critic[epic_id],
                )
                if refusal is not None:
                    refusal_tag = plan_critic.refusal_tag(refusal)
                    # The epic's own thread, already in hand — whether its
                    # review is held by the planners' allowance (DRE-8618).
                    surface_refusal = post_critic_hold_is_overdue(
                        refusal_tag, green_light[epic_id],
                        [r.get("body") or "" for r in post_critic[epic_id] or []])
                else:
                    # The cap's decision, asked before any child moves
                    # (DRE-6493): the relay sends this sweep and `plan.yml` at
                    # once, and a child promoted first made rule 1 start the
                    # epic past the cap. Logged at once; said on the card after
                    # the activate route's window, as the second critic's is.
                    if epic_id not in cap_thread:
                        cap_thread[epic_id] = whole_epic_thread(
                            epic_id, post_critic[epic_id])
                    refusal = epic_cap.promotion_refusal(
                        card["identifier"],
                        epic_id,
                        epic_records([epic_id]).get(epic_id),
                        cap_thread[epic_id],
                        green_light[epic_id],
                    )
                    # A blocker epic released this one with no decision on
                    # record (DRE-6618): the full sweep asks the cap itself,
                    # once per epic, past the activate route's window.
                    if (refusal is not None and ask_cap
                            and undecided_hold_is_overdue(green_light[epic_id])):
                        if epic_id not in cap_asked:
                            cap_asked[epic_id] = ask_cap_for_released_epic(
                                epic_id, green_light[epic_id], cap_thread[epic_id])
                        if cap_asked[epic_id] == "start":
                            refusal = None  # the start is on record now
                        elif cap_asked[epic_id] == "queue":
                            # A declared wait: the epic is in line in Green
                            # Light, and its children wait for its start.
                            print(
                                f"promotion: {card['identifier']}'s epic {epic_id} "
                                "was queued in line by the epic cap this pass — "
                                "skipping"
                            )
                            # Said once, as the epic gate's is (DRE-8646).
                            _say_promotion_wait(
                                card, bodies, promotion_wait.EPIC_CAP_QUEUED)
                            continue
                    if refusal is not None:
                        refusal_tag = epic_cap.UNDECIDED_TAG
                        surface_refusal = undecided_hold_is_overdue(green_light[epic_id])
                if refusal is None:
                    refusal = mid_epic.promotion_refusal(
                        card["identifier"],
                        card.get("createdAt"),
                        green_light[epic_id],
                        bodies,
                        epic=epic_id,
                    )
                    to_planning = refusal is not None
            # Routing verdict (DRE-2724): the verdict answers WHO builds this
            # card and WHERE it goes, and the sweep refuses only a card bound
            # somewhere it does not go. PARKED is deliberately not built and
            # NEEDS WORK belongs back with the planner; WORKBENCH and OPERATOR
            # are bound for Todo like FLEET and are carried there, marked
            # `hand-built`, with nothing dispatched (DRE-3385).
            #
            # NO VERDICT is the other refusal, and since DRE-3385 it holds for a
            # child as well as a one-off. "A child with no verdict promotes
            # exactly as before" was right while nothing wrote a verdict at
            # planning exit and wrong once everything did — it dispatched an
            # engineer agent at a `PROOF:` card the moment its siblings reached
            # Done (DRE-3039).
            #
            # The no-verdict refusal still READS differently on each (DRE-2735):
            # a child has an epic's approval to name, and a one-off has none to
            # inherit, so its verdict IS the approval. Same tag, same outcome,
            # different sentence — and the sentence is what a person acts on.
            if refusal is None:
                refusal = (
                    routing_verdict.promotion_refusal(
                        card["identifier"], bodies,
                        title=card.get("title"), epic=epic_id,
                    )
                    if epic_id is not None
                    else routing_verdict.parentless_promotion_refusal(
                        card["identifier"], bodies
                    )
                )
                if refusal is not None:
                    refusal_tag = routing_verdict.refusal_tag(refusal)
        except linear_ops.LinearError as e:
            skip_bad_reference(card["identifier"], e)
            continue
        if refusal is not None:
            print(
                f"promotion: {card['identifier']} is not being promoted — "
                f"{refusal.splitlines()[0]}"
            )
            # Surfaced ONCE, the DEAD_TAG shape: the card is invisible otherwise,
            # and an invisible refusal is the silent-accretion problem wearing a
            # different hat. A WRITE, so deliberately outside the read-guard —
            # and guarded itself, because reporting never blocks the sweep.
            if surface_refusal:
                _surface_once(card["identifier"], refusal_tag, refusal)
            # Told once, then sent to Planning (DRE-5900): a card carrying
            # neither verdict is not refused forever — Planning is the lane
            # that gives it one. Both are writes, outside the read-guard.
            if to_planning:
                _send_to_planning(card["identifier"])
            # Read back as a clock (DRE-4210): only the refusals no sweep can
            # clear, and never one this pass moved to Planning. A refusal
            # logged and not posted has no receipt yet: undated, by design.
            elif promotion_stall.clocked(refusal_tag):
                stand(card["identifier"], refusal_tag,
                      refusal_tag if surface_refusal else None,
                      epic_id if refusal_tag == epic_cap.UNDECIDED_TAG else None)
            continue
        # Stale verdict (DRE-4962), asked LAST: it is the one gate that buys a
        # read per card — the lane history, on the quota every sweep shares —
        # so only a card every other gate has passed pays for it. A verdict
        # approves one trip through Planning; a card back in Intake, Green
        # Light, Triage or a closed lane since is one somebody took out of the
        # build path, and on 2026-09-26 the sweep built DRE-2897 five minutes
        # after the console sent it back. The history reader never raises, and
        # None is UNKNOWN: held this sweep, logged, nothing said on the card.
        # The epic's green light is the approval an adopted child carries.
        nodes = linear_ops.window_nodes(card.get("comments"))
        if routing_verdict.newest_verdict_at(nodes) is not None:
            moves = routing_verdict.lane_moves(card["identifier"])
            if moves is None:
                print(
                    f"promotion: {card['identifier']}'s lane history could not "
                    "be read, so whether its verdict is still an approval is "
                    "unknown — not promoted this sweep"
                )
                continue
            stale = routing_verdict.stale_verdict_refusal(
                card["identifier"], nodes, moves,
                approved_at=green_light.get(epic_id) if epic_id else None,
            )
            if stale is not None:
                print(
                    f"promotion: {card['identifier']} is not being promoted — "
                    f"{stale.splitlines()[0]}"
                )
                _surface_once(card["identifier"], routing_verdict.STALE_VERDICT_NEEDLE, stale)
                stand(card["identifier"], "stale-verdict", routing_verdict.STALE_VERDICT_NEEDLE)
                continue
        # THE LIVE RE-CHECK (Stage 2 items 32 and 37, review C2/C3). When any
        # input to this promotion came from the read door — the candidate, or
        # the board the WIP budget was counted on — the card's whole predicate
        # is read again from Linear, ONE request, and the card is promoted only
        # if it still passes: still in Backlog, not an epic, no hold label, the
        # same labels, the same parent still active, every blocker read live
        # and Done, the same verdict. A relation added since the console's
        # poll, a blocker reopened, a `needs-human` added a minute ago, an epic
        # sent back to Green Light — each is caught here, and none of them can
        # be mixed with a door fact in the decision that writes. On Linear's
        # own read (`off`, `shadow`) this costs nothing and does not run.
        if card["identifier"] in _door_sourced or _door_wip[0]:
            live, why = live_promotion_refusal(card, bodies)
            if why is not None:
                print(f"promotion: {card['identifier']} is not being promoted — "
                      f"the live re-check refused it: {why}")
                stand(card["identifier"], "live-recheck", None)
                continue
            labels = [lbl["name"].lower() for lbl in live["labels"]["nodes"]]
            bodies = card_comment_bodies(live)
        # Gate passed — now mutate. A LinearError here is a WRITE failure, not a
        # bad reference: record it on the existing _write_failures path (fails
        # the run red for medic) instead of the bad-reference diagnostic.
        #
        # The verdict is on the card by now — the gate above refuses one that
        # carries none — and it decides both halves of this move: whether the
        # marks go on, and what the receipt says.
        verdict = routing_verdict.verdict_on(bodies)
        by_hand_note = routing_verdict.hand_built_promotion(verdict, title=card.get("title"))
        # WHERE the card goes is the verdict's own destination (DRE-5322), read
        # off the vocabulary: Todo for FLEET, Hand-work for WORKBENCH and
        # OPERATOR. The lane is never spelled here — a person's card landing in
        # Todo is what made Todo read as a stuck build queue (DRE-5240).
        destination = routing_verdict.destination(verdict)
        # A card still wearing the hold here is held as an operator step —
        # every other reason stood the sweep down above (DRE-6427). It is
        # lifted only on its way to where an operator step lands (Hand-work,
        # read off the vocabulary): routed anywhere else (a FLEET verdict on a
        # held card), the hold and the verdict disagree about whose turn it
        # is, and a person reads that, not the sweep.
        #
        # Or held by hand (DRE-8646): a person's card under a `manual` hold
        # is carried to Hand-work wearing it. A person applied it with no
        # stamp, so only a person removes it — never lifted here.
        kept_hold = HOLD_LABEL in labels and hold.reason_of(labels, bodies) == "manual"
        lift_hold = HOLD_LABEL in labels and hold.reason_of(labels, bodies) != "manual"
        if lift_hold and destination != routing_verdict.destination("OPERATOR"):
            print(
                f"promotion: {card['identifier']} is held as an operator step "
                f"but routed {verdict} → {destination}; a person reads it — skipping"
            )
            # Left in Backlog wearing the label, like the stand-down above.
            stand(card["identifier"], HOLD_LABEL, hold.STAMP_PREFIX)
            continue
        try:
            # MARKS FIRST, then the move (DRE-3385). The nudge loop leaves a
            # hand-built card alone BECAUSE of the label, so a card that lands
            # in a work lane unmarked is a card the next sweep — fifteen minutes later
            # — dispatches an agent at. The labels the card already carries came
            # free with the candidates query; `add_label` is idempotent but
            # costs a Linear read to find that out.
            if by_hand_note is not None:
                for label in routing_verdict.card_marks(verdict, card.get("title")):
                    if label.lower() not in labels:
                        linear_ops.add_label(card["identifier"], label)
            # Then the lift, before the move (DRE-6427): the label off and the
            # lift line on. Decided by the blockers gate above, so `lift_due`
            # — which answers None for this reason by design — is not asked.
            # A run that dies after this leaves an unheld OPERATOR card in
            # Backlog, which the next sweep carries like any other.
            if lift_hold:
                hold.lift(card["identifier"], hold.BLOCKERS_TERMINAL, "reconcile.py",
                          reason=hold.OPERATOR_STEP_REASON)
            linear_ops.cmd_advance(card["identifier"], destination, QUEUE_FROM)
            # The receipt names what actually approved this card, and — for the
            # two verdicts nothing is dispatched for — whose turn it now is.
            # "parent epic active" on a card with no parent would be a confident
            # wrong answer about the one thing the reader is asking.
            reason = by_hand_note or (
                "no parent epic, a FLEET verdict, and all blockers Done."
                if not parent
                else "parent epic Done, follow-on work, and all blockers Done."
                if parent["state"]["name"] == EPIC_DONE_STATE
                else "parent epic active and all blockers Done."
            )
            if lift_hold:
                reason += (
                    f" Its `{HOLD_LABEL}` hold (reason={hold.OPERATOR_STEP_REASON}) "
                    "was lifted: every blocker is terminal."
                )
            if kept_hold:
                reason += (
                    f" Its `{HOLD_LABEL}` label was kept: a person applied it with "
                    "no hold stamp, and only a person removes it."
                )
            linear_ops.cmd_comment(
                card["identifier"],
                f"🧹 Auto-promoted {QUEUE_LANE} → {destination}: {reason}",
            )
        except linear_ops.LinearError as e:
            _write_failures.append(f"{card['identifier']} advance/comment: {e}")
            print(
                f"ERROR: failed to advance/comment on {card['identifier']}: {e}",
                file=sys.stderr,
            )
            continue
        promoted += 1
        if by_hand_note is not None:
            by_hand += 1
        else:
            spent += 1
        if not parent:
            parentless += 1
    # The parentless count is printed on EVERY sweep, zero included: the new
    # path is meant to be visible rather than inferred from a total, and "no
    # line" and "none promoted" must not render the same (DRE-2735). The
    # hand-built count is there for the same reason (DRE-3385) — and it is the
    # one number that explains a sweep promoting more cards than the cap has
    # room for, because none of them took a slot.
    print(
        f"promotion: {promoted} card(s) promoted, {parentless} parentless "
        f"one-off(s), {by_hand} hand-built (nothing dispatched) "
        f"(WIP {active_count}+{spent}/{MAX_WIP})"
    )
    # The loop neither gate sees alone (DRE-3539): an epic held behind a
    # blocker epic that cannot finish because one of its own children is held
    # behind the first epic's child. Each gate prints a correct "held by" line
    # and nothing releases — DRE-3420/3421 held ten cards for 38 hours that
    # way. Pure computation over the candidates and the epic records this pass
    # already read (`epic_records` answers from its cache), so a pass with no
    # loop spends nothing. The full sweep alone tells the epics, once per PT
    # day; nothing here edits a relation — a person or the planner does.
    _cycles[:] = dependency_cycle.find_cycles(candidates, epic_records(gated_epics))
    for cycle in _cycles:
        print(dependency_cycle.line(cycle))
        if close_epics:
            date = dependency_cycle.pacific_date(now)
            for epic in dependency_cycle.epics(cycle):
                _surface_once(epic, dependency_cycle.notice_tag(date),
                              dependency_cycle.notice(cycle, date))
    # The stall clock (DRE-4210), the shape `_report_epic_prose_defect` runs on
    # an epic: a clocked refusal two hours old is named on the card ONCE, and
    # its ledger entry and ERROR line recur on every sweep it still stands —
    # which is what keeps the run red until a person acts.
    for record in refused:
        age = promotion_stall.stalled(record, now)
        if age is not None:
            _surface_once(
                record.identifier,
                promotion_stall.STALL_TAG,
                pipeline_act.receipt(
                    "promotion-stalled",
                    promotion_stall.notice(record, age, active_count, MAX_WIP),
                ),
            )
            entry = promotion_stall.ledger_line(record, age)
            _stale_defects.append(entry)
            print(f"ERROR: {entry}", file=sys.stderr)
    # The epics its children wait on in Planning (DRE-8815): one record per
    # epic, apart from `refused`, so the idle-board line still counts only
    # cards standing in the queue.
    if clock_epics:
        clock_planning_epics(candidates, now)
    # The idle board: WIP 0 with nothing dispatched this pass, and cards
    # standing refused or held. `spent` as it stands after the loop, so a pass
    # that dispatched is not idle. Which records count for what is the clock's.
    line, entry = promotion_stall.idle_board(active_count, spent, MAX_WIP, refused, now)
    if line is not None:
        print(line)
    if entry is not None:
        _stale_defects.append(entry)
        print(f"ERROR: {entry}", file=sys.stderr)
    if _card_skips:
        # A red pattern the run log can't miss (DRE-2035) — pairs with the
        # per-card ERROR lines above; the sweep itself stays alive and green.
        print(
            f"promotion: {len(_card_skips)} card(s) SKIPPED on unresolvable "
            "blocker references — see ERROR lines above",
            file=sys.stderr,
        )
    return promoted


def cycles_line() -> str:
    """The full sweep's count of the loops its promotion pass found (DRE-3539),
    printed just before `sweep complete:` on every full sweep — `cycles: 0`
    included, so a sweep that found no loop says so rather than nothing."""
    return f"cycles: {len(_cycles)}"


def close_finished_epics(epic_identifiers: set[str]) -> set[str]:
    """An epic whose children are all terminal closes itself — from
    In Progress, In Review or Queued, the lanes `EPIC_CLOSE_LANES` declares,
    and from no other (DRE-6410). The callers choose the epics by lane: the
    full sweep hands over the work lanes' epics off its board read and
    Queued's off the promotion phase's read, the merge path its parent when
    it sits in one of them. Returns the epics it closed: on the merge path a
    close is the moment a slot in the epic cap opens, and the next waiting
    epic starts (DRE-5152).

    Per-epic isolation (DRE-3148): this was the one Linear call in the sweep
    with no guard, so a single `TimeoutError` from Linear killed the whole
    run — twice in a row on 2026-09-06. An epic that cannot be read or closed
    this sweep is logged and skipped; the input is recomputed every pass, so
    the next sweep closes it and nothing is lost.

    ONE read for all of them (DRE-3642): the children states come off the
    pass's epic record, read here for every epic at once instead of one request
    per epic per sweep. The isolation above is unchanged — an epic the record
    does not carry raises below, which is the same skip, with the same line,
    for the same reason.
    """
    epics = sorted(epic_identifiers)
    if epics:
        # Outside the per-epic guard on purpose, and safe there: every failure
        # this read can have is already a per-epic gap by the time it returns,
        # and the guard below turns each one back into the skip it was.
        epic_records(epics)
    closed: set[str] = set()
    for epic in epics:
        try:
            if _close_epic_if_finished(epic):
                closed.add(epic)
        except Exception as exc:  # noqa: BLE001 — isolate one epic, sweep the rest
            print(
                f"epic-close: could not close {epic} ({exc}) — skipped this sweep",
                file=sys.stderr,
            )
    return closed


def _close_epic_if_finished(epic: str) -> bool:
    """Close `epic` if every child is closed and one is Done; True when it
    closed. Every child Canceled and none Done is not a completion, in any
    lane.

    The test is the same whichever lane the epic sits in, and the lanes it is
    asked about are `EPIC_CLOSE_LANES` — In Progress, In Review and
    Queued — chosen by the callers of `close_finished_epics` (DRE-6410).

    One more case, for an In Progress epic alone (DRE-7948): built out — the
    one definition, `_not_built_out`'s (DRE-6407) — with a child Done, it
    closes on the same pass, and its open proof and person-marked cards are
    named on the receipt as follow-on work that carries on by itself. The
    pass's record carries only the children's states, so that case reads the
    epic once through `_blocker_epic`, cached for the pass, and only when its
    children are not all closed, one is Done and none is in the dispatch
    lane."""
    record = epic_records([epic]).get(epic)
    if record is None:
        # The same skip an unreadable children read has always taken: raised so
        # the caller's guard prints the one line, with the reason the read
        # itself gave, and the next sweep tries again (DRE-3148).
        raise LookupError(
            f"not in this pass's epic record — {epic_record_gap(epic)}"
        )
    kids = (record.get("children") or {}).get("nodes") or []
    states = [(k.get("state") or {}).get("name") for k in kids]
    if not states or "Done" not in states:
        return False
    if all(s in epic_cap.CLOSED_STATES for s in states):
        receipt = (f"all {len(states)} children are closed "
                   f"({states.count('Done')} done).")
    else:
        follow_on = _built_out_follow_on(epic, record)
        if follow_on is None:
            return False
        receipt = (f"every build card is closed ({states.count('Done')} of "
                   f"{len(states)} children done), and follow-on work carries "
                   f"on by itself: {follow_on}.")
    linear_ops.cmd_state(epic, "Done")
    linear_ops.cmd_comment(
        epic,
        f"🏁 Epic complete: {receipt} Closed automatically by the reconcile sweep.",
    )
    # This epic just shipped — pull the next epics in the dependency
    # chain into the pipeline (DRE-1772). Merge-time hook; the full
    # sweep is the backstop: `return_waiting_epics`, its own phase, which
    # returns a waiting epic however its blocker closed (DRE-6653).
    advance_unblocked_epics(epic)
    return True


def _built_out_follow_on(epic: str, record: dict) -> str | None:
    """The follow-on work an In Progress `epic` leaves open once it is built
    out, named the way `_open_children` names it; None when it is not In
    Progress or not built out (DRE-7948).

    Built out is `_not_built_out`'s answer, never a second definition: no
    `buildable()` child, no open child epic, the children page read to the
    end. A state off the record that is not In Progress costs no read, and
    nor does a child in the dispatch lane: a card there is a build in flight,
    since a proof or a person's card is never dispatched, so the epic is not
    built out and every epic mid-build keeps the pass at one read (DRE-3642).
    A read that fails raises, so the caller's guard says so and the next
    sweep tries again (DRE-3148)."""
    state = epic_cap._state(record)
    if state != epic_cap.IN_PROGRESS:
        return None
    if any(epic_cap._state(k) == lane_contract.DISPATCH_LANE
           for k in epic_cap._children(record)):
        return None
    if _blocker_epic(epic) is None:
        raise LookupError(f"its children could not be read: {_blocker_epic_gaps.get(epic)}")
    if _not_built_out(epic, state) is not None:
        return None
    return _open_children(epic)


# ── The epic line: the sweep starts the next waiting epic (DRE-5152) ────────
# DRE-5136 leaves an epic approved at the cap waiting in Green Light, labeled
# `epic-queued`. These two phases are the other half. `start_queued_epics`
# moves the head of the line to In Progress when the count of epics in motion
# is under the cap, and posts the `▶️ epic-started:` receipt. The move IS the
# trigger: the relay fires `plan.yml`'s activate route on every In Progress
# entry of an epic, whoever made it, and that route's cap gate removes the
# label. So the start fires no `repository_dispatch` of its own — one
# dispatcher per transition (DRE-3659, DRE-3664).
#
# The relay lives in agent-bureau and cannot be read from here, so
# `tend_epic_queue` confirms instead of assuming: the label still on an In
# Progress epic is an activation that has not run. Past the act's cadence,
# with nothing the pipeline wrote since the start — the activation is such a
# comment, and so is the activate route's hand-back note — the epic's own
# repo's sweep asks for the activate run itself, ONCE, and says so with
# `▶️ epic-start-redispatched:`. A start carrying that receipt is never asked
# for again (DRE-2071: a receipt
# that knows the outcome, a retry bounded per transition); the console shows
# it overdue.
#
# Both read Linear directly, through `epic_cap` and `linear_ops`, never the
# pass's board snapshot, and neither reads `_idle_pass`: they are fleet-wide,
# and the owner's own sweep is often idle. What they cost is stated on the card
# and measured in tests/test_sweep_real_board.py.

#: Why the sweep asked for the activate run itself — the dispatch's `reason`.
EPIC_START_RELAY_MISSED = "epic-start-relay-missed"


def _epic_labels(issue: dict) -> set[str]:
    return {
        (label.get("name") or "").lower()
        for label in ((issue or {}).get("labels") or {}).get("nodes") or []
    }


def tend_epic_queue(now: datetime | None = None) -> None:
    """Keep `epic-queued` honest, and confirm the starts of this repo's epics.

    One read, `epic_cap.labeled_elsewhere()`: every card carrying the label
    outside Green Light, with its lane. Outside In Progress too, it has left
    the line — an epic the CEO parked or canceled, a card labeled by hand —
    and the label comes off. In Progress, it is a start whose activation has
    not run yet: each is read for its `repo:` label, and only the sweep of
    that repo reads its thread and confirms it (`_confirm_epic_start`), because
    only that repo's sweep can dispatch to that repo's stub. Nothing else is
    ever written to an In Progress epic.

    Every on-rail repo's full sweep runs this; `--close-only` never does.
    """
    now = now or datetime.now(UTC)
    try:
        labeled = epic_cap.labeled_elsewhere()
    except epic_cap.EpicCapError as e:
        print(f"epic-queue: the epic cap could not be read ({e}) — skipped this pass")
        return
    except linear_ops.LinearError as e:
        _read_failures.append(f"epic queue: {e}")
        print(f"ERROR: tend_epic_queue: {e}", file=sys.stderr)
        return
    for issue in labeled:
        ident = issue.get("identifier") or ""
        lane = ((issue.get("state") or {}).get("name")) or ""
        if lane == epic_cap.GREEN_LIGHT:
            continue  # in the line: the start's to move, never this phase's
        if lane != epic_cap.IN_PROGRESS:
            try:
                linear_ops.remove_label(ident, epic_cap.QUEUED_LABEL)
            except Exception as e:  # noqa: BLE001 — isolate one card, tend the rest
                print(f"epic-queue: could not remove the label from {ident} ({e}) "
                      "— skipped this pass", file=sys.stderr)
                continue
            print(f"epic-queue: {ident} left the line ({lane}) — label removed")
            continue
        try:
            epic = linear_ops.get_issue(ident, fresh=True)
        except linear_ops.LinearError as e:
            _read_failures.append(f"epic queue {ident}: {e}")
            print(f"ERROR: tend_epic_queue: {ident}: {e}", file=sys.stderr)
            continue
        repo = card_repo(epic)
        if repo != REPO_SLUG:
            print(f"epic-queue: {ident} is started and not yet activated — "
                  f"{repo or 'its own repo'}'s sweep confirms it")
            continue
        if ((epic.get("state") or {}).get("name")) != epic_cap.IN_PROGRESS:
            continue  # it moved since the list was read; the next pass reads it again
        try:
            thread = linear_ops.comment_records(ident)
        except linear_ops.LinearError as e:
            _read_failures.append(f"epic queue {ident}: {e}")
            print(f"ERROR: tend_epic_queue: {ident}: {e}", file=sys.stderr)
            continue
        _confirm_epic_start(epic, thread, now)


def _epic_receipt_at(thread: list[dict], tag: str) -> datetime | None:
    """When the newest pipeline-written `▶️ <tag>:` receipt was posted."""
    times = [
        _moment(row.get("created_at")) for row in thread
        if row.get("authored_by_pipeline")
        and (row.get("body") or "").lstrip().startswith(f"▶️ {tag}:")
    ]
    return max((t for t in times if t is not None), default=None)


def _confirm_epic_start(epic: dict, thread: list[dict], now: datetime) -> None:
    """Did the activate route run on a start the sweep made? Re-dispatch it,
    once, when the answer is no.

    Read off the thread, pipeline-written comments only — a person asking
    "is this running?" says nothing about whether it is:
      * no `epic-started` receipt — not a start the sweep made; `plan.yml`'s
        gate owns an epic moved to In Progress any other way;
      * an `epic-start-redispatched` receipt newer than it — asked for once
        already, and never again for this start;
      * anything else the pipeline wrote newer than it — the route ran (the
        activation, the hand-back note);
      * younger than the act's cadence — still within its run's bound.
    Otherwise the relay never fired, and the activate run is asked for here.
    """
    ident = epic["identifier"]
    started = _epic_receipt_at(thread, epic_cap.STARTED_TAG)
    if started is None:
        print(f"epic-queue: {ident} is In Progress with the label but no start "
              "receipt — not a start the sweep made, so plan.yml's gate owns it")
        return
    retried = _epic_receipt_at(thread, epic_cap.REDISPATCHED_TAG)
    if retried is not None and retried > started:
        print(f"epic-queue: {ident} — its activation was already asked for again "
              "after its start; one re-dispatch per start, so it stays an overdue "
              "act in the console")
        return
    since = [
        row for row in thread
        if row.get("authored_by_pipeline")
        and (_moment(row.get("created_at")) or started) > started
    ]
    if since:
        print(f"epic-queue: {ident} — the pipeline has written on it since its "
              "start, so the start took")
        return
    cadence = pipeline_act.cadence_s(epic_cap.STARTED_ACT)
    waited = (now - started).total_seconds()
    if waited < cadence:
        print(f"epic-queue: {ident} started {waited / 60:.0f} minute(s) ago — its "
              f"activation has {cadence // 60} minutes before the sweep asks again")
        return
    _redispatch_epic_start(ident, waited)


def _redispatch_epic_start(ident: str, waited: float) -> None:
    """Ask for the activate run the relay never fired, and post the receipt
    only on a confirmed dispatch (the DRE-1254 false-receipt class).

    The whole card, description included: `plan.yml` reads the epic's text
    off the dispatch payload. In `BUREAU_READ=on` it is the door's first, at
    most `epic-start` old; an UNKNOWN, and `off` and `shadow`, read the
    door's Linear copy (`door_reads.linear_cards`, DRE-9308)."""
    card = _door_card("epic-start", ident)
    if card is None:
        try:
            found = door_reads.linear_cards([ident], lops=linear_ops)
        except linear_ops.LinearError as e:
            _read_failures.append(f"epic queue {ident}: {e}")
            print(f"ERROR: tend_epic_queue: {ident}: {e}", file=sys.stderr)
            return
        card = found[0] if found else None
    if not card:
        _read_failures.append(f"epic queue {ident}: Linear returned no such card")
        print(f"ERROR: tend_epic_queue: {ident}: Linear returned no such card",
              file=sys.stderr)
        return
    try:
        ok, err = plan_run.fire(card, REPO,
                                trigger_state=review_rerun.TRIGGER_STATE_ACTIVATE,
                                reason=EPIC_START_RELAY_MISSED, event=plan_run.PLAN_EVENT)
    except Exception as e:  # noqa: BLE001 — a dispatch that raised did not happen
        ok, err = False, f"redispatch {ident}: {e}"
    if not ok:
        _write_failures.append(err)
        print(f"ERROR: {err}", file=sys.stderr)
        return
    body = (
        f"▶️ {epic_cap.REDISPATCHED_TAG}: this epic was started from the line "
        f"{waited / 60:.0f} minutes ago and its activation never ran — the "
        f"`{epic_cap.QUEUED_LABEL}` label is still on it and the pipeline has "
        "posted nothing since — so the sweep asked for the activate run itself. "
        "It asks once per start: if this run does not take either, the epic "
        "shows as overdue in the console."
    )
    try:
        linear_ops.cmd_comment(ident, pipeline_act.receipt(epic_cap.REDISPATCHED_ACT, body))
    except Exception as e:  # noqa: BLE001 — the dispatch went; the receipt did not
        _write_failures.append(f"{ident} epic-start receipt: {e}")
        print(f"ERROR: {ident} was re-dispatched but its receipt did not post: {e}",
              file=sys.stderr)
        return
    print(f"epic-queue: {ident} — the relay never activated its start; "
          f"re-dispatched the activate run at {REPO}")


def start_queued_epics(close_pass: bool = False) -> None:
    """Start the next waiting epics while the cap has room.

    The periodic sweep of ONE repo runs it (`epic_cap.START_OWNER_SLUG`): the
    start is pure Linear and fleet-wide, and every repo asking would pay the
    fleet-wide read six times over for one answer. `close_pass` is the
    exception — any repo's `--close-only` pass that closed an epic, the moment
    a slot opened. A race between the two is bounded twice: `cmd_advance`
    refuses a card no longer in Green Light, and `plan.yml`'s cap gate queues
    again an epic a race started past the cap.

    The line is read first, so a pass with nobody waiting never counts the
    fleet. Then the first `free` epics of the line, in its order, never
    re-derived: each is re-read and must still be waiting, is moved, and the
    move is confirmed before the receipt is posted. Anything else stops the
    pass — another sweep got there first, and the next pass re-reads; the
    next in line is never taken instead. The label stays on: the activate
    route removes it, and `tend_epic_queue` reads it as the start not taken.
    An In Progress epic is never moved here, whatever the count.
    """
    if not close_pass and REPO_SLUG != epic_cap.START_OWNER_SLUG:
        print(f"epic-start: not the owner (REPO_SLUG={REPO_SLUG}) — "
              f"{epic_cap.START_OWNER_SLUG} starts the line")
        return
    try:
        line = epic_cap.waiting_line()
        if not line:
            print("epic-start: nobody waiting")
            return
        fleet = epic_cap.fleet_state()
    except epic_cap.EpicCapError as e:
        print(f"epic-start: the epic cap could not be read ({e}) — skipped this pass")
        return
    except linear_ops.LinearError as e:
        _read_failures.append(f"epic start: {e}")
        print(f"ERROR: start_queued_epics: {e}", file=sys.stderr)
        return
    cap, waiting = fleet["cap"], fleet["waiting"]
    in_motion = len(fleet["in_motion"])
    free = epic_cap.free_slots(fleet)
    if free == 0:
        print(f"epic-start: {in_motion} of {cap} in motion, {len(waiting)} "
              "waiting — nothing to start")
        return
    for place, queued in enumerate(waiting[:free], start=1):
        ident = queued.get("identifier") or ""
        try:
            fresh = linear_ops.get_issue(ident, fresh=True)
        except linear_ops.LinearError as e:
            _read_failures.append(f"epic start {ident}: {e}")
            print(f"ERROR: start_queued_epics: {ident}: {e}", file=sys.stderr)
            return
        lane = ((fresh.get("state") or {}).get("name")) or ""
        if lane != epic_cap.GREEN_LIGHT or epic_cap.QUEUED_LABEL not in _epic_labels(fresh):
            print(f"epic-start: {ident} is no longer waiting ({lane}) — another "
                  "sweep got there first; stopped this pass")
            return
        try:
            linear_ops.cmd_advance(ident, epic_cap.IN_PROGRESS, epic_cap.GREEN_LIGHT)
            if card_state(ident) != epic_cap.IN_PROGRESS:
                print(f"epic-start: {ident} did not move to In Progress — stopped "
                      "this pass")
                return
            in_motion += 1
            linear_ops.cmd_comment(ident, pipeline_act.receipt(
                epic_cap.STARTED_ACT, epic_cap.started_receipt(place, in_motion, cap)))
        except Exception as e:  # noqa: BLE001 — one epic's write stops the pass, not the sweep
            print(f"epic-start: could not start {ident} ({e}) — stopped this pass",
                  file=sys.stderr)
            return
        print(f"epic-start: {ident} started (was {place} of {len(waiting)} in line; "
              f"{in_motion} of {cap} in motion)")


# UNKNOWN-mergeable polling bounds (DRE-2121). GitHub computes a PR's
# mergeable state LAZILY, so the merge-triggered sweep must wait out the
# recompute — but bounded, so linear-sync stays fast. 3 × 20s covers the
# recompute comfortably; anything slower belongs to the cron backstop.
CONFLICT_POLL_TRIES = 3
CONFLICT_POLL_SECONDS = 20


#: How many Agent Fix runs may be in flight before the conflict sweep stops
#: dispatching (DRE-2908). This is the quota protection that used to be a
#: workflow-wide boolean: the old guard's cap was effectively ONE, which is
#: why a fix run on any branch stranded every other conflicted PR. Three
#: keeps the burst bounded — the fix lane serializes per PR on its own
#: concurrency group, so three in flight are three distinct branches — while
#: leaving the queue able to drain. Overridable for a repo that wants a
#: different ceiling.
CONFLICT_FIX_CAP = int(os.environ.get("CONFLICT_FIX_CAP", "3"))


class FixLane:
    """What the Agent Fix lane is working right now, per pull request.

    The conflict route dispatches PER PR (`-f pr_number=N`), so "is the fix
    agent busy?" was always the wrong question: runs on different branches are
    independent work. This answers the right one — is a run in flight FOR THIS
    PR — and falls back to a cap for the runs GitHub will not attribute.

    `by_pr` is exact and suppresses: two fix agents must never push one
    branch. `unattributed` is a count and only ever bounds: a run pending on
    its concurrency group lists zero jobs, and a repo on a release tag older
    than DRE-2908 names its job without the PR number, so "unattributed" means
    "could be any PR" — treating it as "is this PR" is the defect this class
    replaces.
    """

    def __init__(self, by_pr: dict[int, object], unattributed: int) -> None:
        self.by_pr = dict(by_pr)
        self.unattributed = int(unattributed)

    def in_flight(self) -> int:
        return len(self.by_pr) + self.unattributed

    def defer_reason(self, number: int) -> str | None:
        """Why this PR must not be dispatched now, in words that name it —
        or None to go ahead. The old line ("fix agent busy") named no PR at
        all, so a reader could not tell "this PR is being worked" from "some
        other PR is being worked" (DRE-2908)."""
        run = self.by_pr.get(number)
        if run is not None:
            return (
                f"conflict sweep: PR #{number} — Agent Fix run {run} is already "
                f"in flight FOR THIS PR; not dispatching a second agent onto "
                f"one branch"
            )
        if self.in_flight() >= CONFLICT_FIX_CAP:
            others = ", ".join(f"#{n}" for n in sorted(self.by_pr)) or "none"
            return (
                f"conflict sweep: PR #{number} deferred — {self.in_flight()} "
                f"Agent Fix run(s) in flight at the cap of {CONFLICT_FIX_CAP}, "
                f"none of them #{number} (attributed: {others}; "
                f"{self.unattributed} unattributed) — retry next sweep"
            )
        return None

    def record_dispatch(self, number: int) -> None:
        """A dispatch this sweep just made is in flight too — it counts
        against the cap for the PRs after it, and it must never be dispatched
        twice in one pass."""
        self.by_pr[number] = "dispatched this sweep"


def _fix_runs_in_flight(workflow: str) -> list[dict] | None:
    """The Agent Fix runs GitHub says are queued or in progress.

    **None means UNREADABLE and every caller fails closed** — the same answer
    `_actions_runs_busy` gives, and for the same reason: deferring one sweep
    costs 15 minutes, while dispatching off a fabricated empty list
    burst-drains the App and LLM quotas (2026-06-28). Only the SCOPE of the
    deferral changed (DRE-2908), never this.

    A workflow ABSENT from the target repo is a third answer, not a failure
    (DRE-2525): no run of a file that does not exist can be in flight, so the
    lane is empty and the sweep stays green.
    """
    args = ("run", "list", "--repo", REPO, "--workflow", workflow,
            "--limit", "10", "--json", "status,databaseId")
    out, detail = _actions_read(args)
    if detail is not None:
        if workflow_on_default_branch(workflow) is False:
            print(
                f"busy-guard: {workflow} is not on {REPO}'s default branch — "
                "this repo has no such stub, so no run of it can be in "
                "flight. Nothing to check, and nothing to report."
            )
            return []
        _note_actions_read_failure(args, detail)
        return None
    if out is None:
        return None
    try:
        runs = json.loads(out or "[]")
    except ValueError:
        _read_failures.append(
            f"unparseable run listing for {workflow}: {out[:200]!r}")
        return None
    if not isinstance(runs, list):
        _read_failures.append(
            f"unparseable run listing for {workflow}: {out[:200]!r}")
        return None
    return [
        r for r in runs
        if isinstance(r, dict) and r.get("status") in ("queued", "in_progress")
    ]


def _fix_run_pr(run_id) -> int | None:
    """Which PR one in-flight Agent Fix run is working — read from its job
    name, the only place the number survives into the Actions API (see
    fix_concurrency.JOB_PR_PREFIX). None is UNATTRIBUTED, never "no PR".

    One extra call per IN-FLIGHT run only, so a healthy sweep with an idle
    lane costs exactly what it did before. Same shape as
    `_fix_run_job_count`, which reads the same endpoint for DRE-2810.
    """
    args = ("api", f"repos/{REPO}/actions/runs/{run_id}/jobs",
            "--jq", "[.jobs[].name]")
    out, detail = _actions_read(args)
    if detail is not None:
        _note_actions_read_failure(args, detail)
        return None
    try:
        names = json.loads(out) if out else []
    except ValueError:
        names = []
    return fix_concurrency.pr_of_job_names(
        names if isinstance(names, list) else [])


def fix_lane_state() -> FixLane | None:
    """Read the fix lane once per sweep. None when the listing is unreadable —
    the caller defers the WHOLE sweep, unchanged."""
    runs = _fix_runs_in_flight(fix_workflow())
    if runs is None:
        return None
    by_pr: dict[int, object] = {}
    unattributed = 0
    for run in runs:
        number = _fix_run_pr(run.get("databaseId"))
        if number is None:
            unattributed += 1
        else:
            by_pr.setdefault(number, run.get("databaseId"))
    return FixLane(by_pr, unattributed)


def _dispatch_conflict_fix(pr: dict, lane: FixLane) -> None:
    """Dispatch the fix agent for one DIRTY agent PR (human-park + per-PR
    busy gated)."""
    if fix_dispatch_blocked(pr):
        return  # human-parked card (DRE-2024) — the loop is over
    reason = lane.defer_reason(pr["number"])
    if reason:
        print(reason)
        return
    if fix_agent_absent_hold(pr):
        return  # no fix agent in this repo — a person is told once (DRE-4378)
    print(f"conflict: PR #{pr['number']} ({pr['headRefName']}) DIRTY — dispatching fix agent")
    gh_dispatch("workflow", "run", fix_workflow(), "--repo", REPO,
                "-f", f"pr_number={pr['number']}")
    lane.record_dispatch(pr["number"])


def unstick_conflicts() -> None:
    """A conflicted (DIRTY) PR emits no workflow events at all — GitHub
    cannot build its test-merge commit, so pull_request workflows silently
    never run, and the merge gate's DIRTY path (which fires on those very
    events) never gets a chance. This sweep is the backstop: dispatch the
    fix agent for any open agent PR sitting in conflict. (Origin: PR #25 /
    DRE-1218 sat 35 minutes with pushes firing nothing.)

    UNKNOWN is "not yet computed", never "not dirty" (DRE-2121). GitHub
    computes mergeable lazily, so the merge-triggered sweep (linear-sync
    fires this seconds after a merge — the exact event that conflicts
    siblings) races the recompute: bp#109 merged 00:56:57, the sweep listed
    at 00:57:10, #110 read UNKNOWN, and the sweep honestly found nothing
    DIRTY while the conflicted PR sat 17 minutes for a hand-nudge. Reading
    a PR triggers the recompute, so agent PRs reading UNKNOWN are re-read
    (bounded: CONFLICT_POLL_TRIES × CONFLICT_POLL_SECONDS) until each
    resolves, then acted on — at most one dispatch per PR per invocation.
    Still UNKNOWN at the cap: log loudly and leave it to the cron backstop.

    The busy guard is PER PR (DRE-2908). It used to ask "is any Agent Fix run
    queued or in progress?" — workflow-wide — while the dispatch below is per
    PR number, so a fix run on PR A blocked the sweep from ever reaching
    conflicted PR B. On a busy night the lane is rarely idle and the sweep
    deferred forever: agent-bureau #2206 sat 1h40m carrying an APPROVING
    verdict and took a hand dispatch, while its sibling #2207 resolved only
    because the lane happened to clear. Every agent in that trace behaved
    correctly; the wrong loop answered. What did NOT change is what an
    unreadable read means — still BUSY, still the whole sweep.
    """
    # Unreadable answers BUSY (gh_actions_read): the App token 403s on this
    # API, and the old `or "[]"` turned that into "nothing running" — the
    # backoff failed OPEN at every one of these sites.
    lane = fix_lane_state()
    if lane is None:
        print(
            "conflict sweep: the Agent Fix run listing was unreadable — "
            "treating as BUSY and deferring the whole sweep; no PR dispatched"
        )
        return
    prs = json.loads(gh(
        "pr", "list", "--repo", REPO, "--state", "open", "--limit", "30",
        # headRefOid + comments since DRE-4378: the no-fix-agent hold is said
        # once per (pull request, head sha) and counted off this same thread,
        # the way every other receipt in this sweep is.
        "--json", "number,headRefName,headRefOid,mergeStateStatus,comments",
    ) or "[]")
    pending = []  # agent PRs whose mergeable GitHub hasn't computed yet
    for pr in prs:
        if not card_branch(pr["headRefName"]):
            continue
        status = pr.get("mergeStateStatus")
        if status == "UNKNOWN":
            pending.append(pr)
        elif status == "DIRTY":
            _dispatch_conflict_fix(pr, lane)
    for attempt in range(1, CONFLICT_POLL_TRIES + 1):
        if not pending:
            return
        print(
            f"conflict sweep: {len(pending)} PR(s) mergeable UNKNOWN — GitHub "
            f"is still computing; re-read {attempt}/{CONFLICT_POLL_TRIES} "
            f"in {CONFLICT_POLL_SECONDS}s"
        )
        time.sleep(CONFLICT_POLL_SECONDS)
        still_unknown = []
        for pr in pending:
            fresh = json.loads(gh(
                "pr", "view", str(pr["number"]), "--repo", REPO,
                "--json", "number,headRefName,headRefOid,mergeStateStatus,comments",
            ) or "{}")
            status = fresh.get("mergeStateStatus")
            if status == "DIRTY":
                _dispatch_conflict_fix(fresh, lane)
            elif status in (None, "UNKNOWN"):
                # Unreadable counts as unresolved — keep polling, never guess.
                still_unknown.append(fresh or pr)
        pending = still_unknown
    if pending:
        nums = ", ".join(f"#{p['number']}" for p in pending)
        print(
            f"ERROR: conflict sweep: mergeable still UNKNOWN after "
            f"{CONFLICT_POLL_TRIES}×{CONFLICT_POLL_SECONDS}s for {nums} — "
            "leaving to the cron backstop",
            file=sys.stderr,
        )


#: Lifetime refreshes per pull request, and the operator's off switch
#: (DRE-3144). `0` disables the rule fleet-wide without a deploy: a branch
#: refreshed onto three different `main` commits and still red is not waiting
#: on a stale merge ref, it is waiting on somebody.
STALE_MERGE_REFRESH_CAP = int(os.environ.get("STALE_MERGE_REFRESH_CAP", "3"))
#: Per-sweep pacing, the CRASHED_REVIEW_SWEEP_CAP shape and the same DRE-2049
#: reasoning: every refresh is a full CI run and possibly a critic run, so an
#: unpaced sweep after a bad `main` would burst-drain the Actions and LLM
#: quotas. Oldest PR first; the tail waits for the next ~15-min sweep.
STALE_MERGE_REFRESH_SWEEP_CAP = 3
#: An ALIAS, deliberately. The literal lives once, in the module the act
#: registry declares as this act's emitter and reads the constant off
#: (pipeline_act._TAG_CONSTANT); a second spelling here would be a second
#: idempotency key for one act.
STALE_MERGE_REF_TAG = stale_merge_ref.REFRESH_TAG


def return_inherited_red_main_holds() -> None:
    """DRE-8849: a card the medic held in Triage because its pull request was
    red only on checks `main` was red on too goes back to In Review once
    `main` is green on them.

    Origin (live, 2026-11-01). Four foundry cards sat in Triage for four to
    eight hours with nothing wrong with any of them: each had an approved
    pull request that went red because foundry's own `main` was broken.
    `main` was green again by 9:22 PM PT and nothing moved them back; an
    operator moved each by hand at about 12:20 AM PT on 11-02. While a card
    is in Triage it is human-parked (`fix_dispatch_blocked`), so the fix loop
    and `refresh_stale_merge_refs` stay off its pull request.

    THE CANDIDATES: this repo's Triage cards wearing the hold whose live
    stamp is `inherited-red-main` (`medic.yml#Hold the card on an inherited
    red main`), in one Linear read (`inherited_red_main.held_cards`, the
    shape `repo_held_epics.lift_pass` reads with). A card in any other lane,
    or held for any other reason, is not read further. Each card's open pull
    request is found with `pr_for`.

    THE DECISION is `stale_merge_ref.decide`, through the reads
    `refresh_stale_merge_refs` makes (`_MergeRefReads`):

      * the head still equals the stamped sha and `decide` answers `refresh`
        — every failing check was red on `main` and is green on a newer
        `main` commit — lift (`because=inherited-checks-green`), move to In
        Review, one note naming the checks and where each is green;
      * the head differs from the stamped sha — something pushed, and the
        medic's reading no longer describes the head — lift
        (`because=new-head`), move, one note naming both heads, with no
        check-run read at all;
      * any other answer (`main-still-red`, `unevaluated`, `cap-spent`, …) is
        one log line: nothing is written and the card stays held.

    The writes go in that order — the label and the lift line, then the
    move, then the note — and a failed one stops the sequence and lands in
    `_write_failures`. The lift and the move are the whole of re-arming the
    fix loop: once the card is out of Triage with no label,
    `refresh_stale_merge_refs`, next in this same pass, updates the branch
    with `main`, and the fix loop reaches the pull request as any other.
    This path dispatches nothing itself.

    An unreadable read is handled as `refresh_stale_merge_refs` handles it:
    a rate-limit refusal degrades (the next sweep reads it again), and any
    other read failure goes to `_read_failures`. FULL SWEEPS ONLY, run right
    before the refresh, for the reason the refresh gives.
    """
    prefix = inherited_red_main.LOG_PREFIX
    try:
        found = inherited_red_main.held_cards(REPO_SLUG, gql=linear_ops.gql)
    except linear_ops.LinearRateLimited as e:
        _degrade("inherited-red-main", "this repo's held Triage cards", e,
                 then="nothing returned this sweep; the next sweep retries")
        return
    except linear_ops.LinearError as e:
        _read_failures.append(f"inherited-red-main: held Triage cards: {e}")
        print(f"ERROR: {prefix} this repo's held Triage cards unreadable — {e}",
              file=sys.stderr)
        return
    reads = _MergeRefReads(prefix.rstrip(":"))
    for entry in found:
        ident = entry.get("identifier") or ""
        if entry.get("unread"):
            _read_failures.append(f"inherited-red-main on {ident}: {entry['unread']} unreadable")
            print(f"ERROR: {prefix} {ident} — {entry['unread']} unreadable; held",
                  file=sys.stderr)
            continue
        stamped = (entry["stamp"].get("at") or "").lower()
        try:
            pr = pr_for(ident)
            if not pr or (pr.get("state") or "").upper() != "OPEN":
                print(f"{prefix} {ident} — no open pull request read back; held")
                continue
            head = (pr.get("headRefOid") or "").lower()
            if not head:
                print(f"{prefix} {ident} — PR #{pr.get('number')} has no head read "
                      "back; held")
                continue
            decision = None
            if head != stamped:
                because = inherited_red_main.NEW_HEAD
            else:
                decision = reads.decide(pr)
                if decision is None:
                    continue  # the compare named no merge base; said above
                if decision.action != stale_merge_ref.REFRESH:
                    print(f"{prefix} {ident} — PR #{pr.get('number')} "
                          f"{decision.action}: {decision.reason}; held")
                    continue
                because = inherited_red_main.LIFT_KIND
        except ReconcileRateLimited as e:
            _degrade("inherited-red-main", ident, e,
                     then="left held; the next sweep reads it again")
            continue
        except (ReconcileReadError, ValueError) as e:
            _read_failures.append(f"inherited-red-main on {ident}: {e}")
            print(f"ERROR: {prefix} {ident} unevaluated — {e}", file=sys.stderr)
            continue
        try:
            _return_inherited_red_main(ident, pr, stamped, because, decision)
        except Exception as e:  # noqa: BLE001 — one card must not cost the rest
            _write_failures.append(f"inherited-red-main on {ident}: {e}")
            print(f"ERROR: {prefix} {ident}: {e}", file=sys.stderr)


def _return_inherited_red_main(ident: str, pr: dict, stamped: str, because: str,
                               decision) -> None:
    """The lift (the label, then the lift line), the move, then the note. In
    that order and no other; a write that fails raises and stops the rest."""
    hold.lift(ident, because=because, by=inherited_red_main.WRITER,
              reason=inherited_red_main.HOLD_REASON)
    if not linear_ops.cmd_advance(ident, REVIEW_LANE, PARKED_STATE):
        raise ReconcileWriteError(
            f"{ident} was not moved to {REVIEW_LANE}: it is no longer in "
            f"{PARKED_STATE}")
    head = pr.get("headRefOid") or ""
    body = pipeline_act.receipt(inherited_red_main.ACT, inherited_red_main.return_note(
        ident,
        pr_number=pr.get("number"),
        old_head=stamped,
        decision=decision,
        new_head=head if because == inherited_red_main.NEW_HEAD else None,
    ))
    linear_ops.cmd_comment(ident, body)
    print(f"{inherited_red_main.LOG_PREFIX} {ident} — lifted ({because}) and returned "
          f"to {REVIEW_LANE}; PR #{pr.get('number')} at {head[:8]}")


#: DRE-9283: at most this many medic stops are discharged per sweep, oldest
#: receipt first, so the first sweep after release does not post a burst of
#: comments on old cards. The tail waits for the next sweep.
MEDIC_DISCHARGE_SWEEP_CAP = 10


def discharge_medic_stops() -> None:
    """DRE-9283: close a medic stop once the medic's own step, or a later
    merge, head or sweep dispatch, has moved the card.

    Origin: the week ending 2026-11-07 counted 170 medic stops standing
    still for 1,488.3 hours (DRE-9269), every one read as waiting on the
    operator. The stop is the medic's diagnosis, `run-failure-diagnosed`, a
    hold nothing discharged — though the medic had acted on most, and a merge
    or a sweep had carried most of those on.

    THE CANDIDATES (`medic_discharge_cards`): this repo's cards in
    `medic_discharge.BOARD_LANES` and the queue (`QUEUE_LANES`), and its
    `medic_discharge.DONE_LANE` cards completed in the last day — the board
    lanes off the pass's own board read (`active_cards`, no request of its
    own), and the queue and Done in one paged Linear read scoped by repo
    label as `inherited_red_main.held_cards` scopes it. A card in both reads
    is decided once, on the fresher. Every `medic-next-step`
    receipt on a card's comment window is one stop; a window that carries one
    and is not the whole thread is read whole first. A fix-path stop's pull
    request is read with `pr_for`, and its `mergedAt` and commits beside it.

    THE DECISION is `medic_discharge.decide`; each stop it closes gets one
    card comment, `medic_discharge.body` composed through
    `pipeline_act.receipt`, whose trailer reads
    `discharges: run-failure-diagnosed`. At most `MEDIC_DISCHARGE_SWEEP_CAP`
    per sweep, oldest receipt first. Nothing moves and nothing is dispatched.

    A card waiting out a limit is left alone this pass: the discharge is a
    pipeline receipt, and one posted after a `🪦 limit-death:` marker would
    supersede it (`limit_recovery.waiting`), so the card would never be
    brought back. Its stop is decided once the recovery has spoken.

    An unreadable thread or pull request lands in `_read_failures`, and a
    rate-limit refusal degrades — the next sweep reads it again. FULL SWEEPS
    ONLY, right after the stale-merge-ref refresh, so a refresh this pass
    posted is already on the thread it reads.
    """
    prefix = medic_discharge.LOG_PREFIX
    try:
        cards = medic_discharge_cards()
    except linear_ops.LinearRateLimited as e:
        _degrade("medic-discharge", "this repo's cards", e,
                 then="nothing discharged this sweep; the next sweep retries")
        return
    except linear_ops.LinearError as e:
        _read_failures.append(f"medic-discharge: this repo's cards: {e}")
        print(f"ERROR: {prefix} this repo's cards unreadable — {e}", file=sys.stderr)
        return
    pending: list = []
    for card in sorted(cards, key=lambda c: repo_held_epics._number(c.get("identifier"))):
        ident = card.get("identifier") or ""
        window = [{"body": n.get("body") or "", "createdAt": n.get("createdAt") or ""}
                  for n in linear_ops.window_nodes(card.get("comments"))]
        if not medic_discharge.stops(ident, window):
            continue  # no receipt in the window: nothing here to decide
        try:
            thread = repo_held_epics._thread(card)
        except repo_held_epics._Unreadable as unread:
            _read_failures.append(f"medic-discharge on {ident}: {unread.what} unreadable")
            print(f"ERROR: {prefix} {ident} — {unread.what} unreadable; left waiting",
                  file=sys.stderr)
            continue
        stops = medic_discharge.stops(ident, thread)
        if limit_recovery.waiting([c["body"] for c in thread]):
            print(f"{prefix} {ident} — waiting out a limit; left waiting until the "
                  "limit recovery has spoken")
            continue
        pending += [(stop, thread) for stop in stops]
    pending.sort(key=lambda item: medic_discharge._ts(item[0].created_at)
                 or datetime.max.replace(tzinfo=UTC))
    acts = medic_discharge.sweep_dispatch_acts()
    prs: dict = {}
    posted = 0
    for n, (stop, thread) in enumerate(pending):
        if posted >= MEDIC_DISCHARGE_SWEEP_CAP:
            print(f"{prefix} the cap of {MEDIC_DISCHARGE_SWEEP_CAP} is spent; "
                  f"{len(pending) - n} stop(s) wait for the next sweep")
            break
        pr = None
        if medic_discharge.needs_pull_request(stop, thread):
            try:
                if stop.card not in prs:
                    prs[stop.card] = _medic_discharge_pr(stop.card)
                pr = prs[stop.card]
            except ReconcileRateLimited as e:
                _degrade("medic-discharge", stop.card, e,
                         then="left waiting; the next sweep reads it again")
                continue
            except (ReconcileReadError, ValueError) as e:
                _read_failures.append(f"medic-discharge on {stop.card}: {e}")
                print(f"ERROR: {prefix} {stop.card} unevaluated — {e}", file=sys.stderr)
                continue
        found = medic_discharge.decide(stop, thread, pr=pr, dispatch_acts=acts)
        if found is None:
            continue
        body = pipeline_act.receipt(medic_discharge.ACT, medic_discharge.body(found))
        try:
            linear_ops.cmd_comment(stop.card, body)
        except Exception as e:  # noqa: BLE001 — one card must not cost the rest
            _write_failures.append(f"medic-discharge on {stop.card}: {e}")
            print(f"ERROR: {prefix} {stop.card}: {e}", file=sys.stderr)
            continue
        posted += 1
        print(f"{prefix} {stop.card} — run {stop.run} ({stop.step}) discharged "
              f"because={found.because}")


def medic_discharge_cards() -> list:
    """The cards `discharge_medic_stops` decides over, this repo's only: its
    cards in `medic_discharge.BOARD_LANES` off the pass's board read, which a
    full pass makes anyway — none on an idle pass, which has no card of this
    repo's in motion — then its Queued cards and its Done cards completed
    inside `medic_discharge.DONE_WINDOW`, which that read does not hold, in
    one paged read (`medic_discharge.CARDS_QUERY`) through the reader
    `inherited_red_main.held_cards` uses. A failed read raises
    `linear_ops.LinearError`.

    The board read was made at the top of the pass and this one is made now,
    so a card that moved in between — its pull request merged and it went to
    Done, or it left Planning for the queue — is in both, as two windows.
    Each is one card, kept once, and the later read wins: its window is the
    current one, so a discharge posted since the board read is in it."""
    live = [] if _idle_pass else active_cards(medic_discharge.BOARD_LANES)
    own = repo_held_epics._paged(
        linear_ops.gql, medic_discharge.CARDS_QUERY % linear_ops.COMMENT_WINDOW_GQL,
        medic_discharge.query_variables(REPO_SLUG, datetime.now(UTC), QUEUE_LANES))
    by_ident: dict = {}
    for card in [*live, *own]:
        if card_repo(card) == REPO_SLUG:
            by_ident[card.get("identifier")] = card
    return list(by_ident.values())


def _medic_discharge_pr(ident: str) -> dict | None:
    """The card's pull request as `pr_for` reads it, with `mergedAt` and
    `commits` beside — or None when the card has none."""
    pr = pr_for(ident)
    if not pr:
        return None
    extra = json.loads(gh_read("pr", "view", str(pr.get("number")), "--repo", REPO,
                               "--json", "mergedAt,commits") or "{}")
    return {**pr, **extra}


class _MergeRefReads:
    """The reads `stale_merge_ref.decide()` needs for one pull request, made
    once and shared by the two backstops that ask it (DRE-8849):
    `refresh_stale_merge_refs` and `return_inherited_red_main_holds`.

    THE READS (DRE-6513), in order and all through `gh_read`: the compare;
    the head's check runs; and only when the head has a failing check and
    `main` has moved, the merge base's runs of each failing check BY NAME,
    `main`'s commit listing at the compared tip, and each first-parent
    commit's runs of each failing check by name. The listing and the by-name
    reads are cached on this object for one sweep, keyed by what was read —
    the listing per tip sha, a by-name read per `(sha, check name)`. A read
    that fails raises out of `decide`, and the caller decides which ledger it
    lands on."""

    def __init__(self, step: str):
        self.step = step
        self.listings: dict = {}  # main sha -> `commits?sha=` listing
        self.named_runs: dict = {}  # (sha, check name) -> that check's runs on sha

    def runs_named(self, sha: str, name: str) -> list:
        """Every run of one check on one commit, paged, read once a sweep."""
        key = (sha, name)
        if key not in self.named_runs:
            payload = json.loads(gh_read(
                "api", f"repos/{REPO}/commits/{sha}/check-runs"
                f"?check_name={urllib.parse.quote(name, safe='')}"
                "&per_page=100") or "{}")
            self.named_runs[key] = stale_merge_ref._check_runs(payload)
        return self.named_runs[key]

    def runs_for(self, sha: str, names: list) -> dict:
        return {"check_runs": [run for name in names
                               for run in self.runs_named(sha, name)]}

    def decide(self, pr: dict):
        """`stale_merge_ref.decide()` for the pull request as the listing
        read it, or None when the compare names no merge base or no `main`
        tip — said in one line, never guessed at."""
        number = pr.get("number")
        head, base = pr.get("headRefOid") or "", pr.get("baseRefName") or ""
        compare = json.loads(gh_read(
            "api", f"repos/{REPO}/compare/{base}...{head}") or "{}")
        # The module's own reader, borrowed for the same reason it borrows
        # `unfixable_checks._check_runs`: the two shas below address the next
        # three reads, and a second derivation of "what this compare says" is
        # how two readers come to disagree about one payload. `decide()` reads
        # it again and is the authority; this only picks the URLs.
        read = stale_merge_ref._read_compare(compare)
        if read is None:
            print(
                f"{self.step}: PR #{number} — the compare payload carries no "
                "merge base or no `main` tip; unevaluated"
            )
            return None
        behind, base_sha, main_sha = read
        head_checks = json.loads(gh_read(
            "api", f"repos/{REPO}/commits/{head}/check-runs?per_page=100")
            or "{}")
        try:
            names = stale_merge_ref.failing_set(head_checks)
        except ValueError:
            names = []  # decide() reads the head again and says so
        base_checks: dict = {"check_runs": []}
        main_window: list = []
        # Nothing more is read when nothing could come of it: decide()
        # answers `current` or `no-failure` before it looks at either.
        if names and behind > 0:
            base_checks = self.runs_for(base_sha, names)
            if main_sha not in self.listings:
                self.listings[main_sha] = json.loads(gh_read(
                    "api", f"repos/{REPO}/commits?sha={main_sha}"
                    "&per_page=100") or "[]")
            main_window = [
                (sha, self.runs_for(sha, names))
                for sha in stale_merge_ref.first_parent_window(
                    self.listings[main_sha], tip_sha=main_sha,
                    base_sha=base_sha)
            ]
        return stale_merge_ref.decide(
            compare=compare,
            head_checks=head_checks,
            base_checks=base_checks,
            main_window=main_window,
            # Only the worker bot's own receipts are read back: a forged
            # comment must not be able to freeze a branch (DRE-1998).
            receipts=[c.get("body") or "" for c in pr.get("comments") or []
                      if is_worker_bot_comment(c)],
            cap=STALE_MERGE_REFRESH_CAP,
        )


def refresh_stale_merge_refs() -> None:
    """DRE-3144: `main` fixed the fault this PR is red on — give it a fresh
    merge ref, once, and say so.

    Origin (live, 2026-09-02 00:00–00:23 PT): agent-bureau #2240 and #2241
    both went red on `Console backend (pytest)` because of a fault on `main`
    (DRE-2962). The fix merged at 00:02 and both stayed red, because their CI
    had run against a merge ref computed before it — `gh run rerun` re-runs
    the same jobs against the SAME merge commit, so only a new head helps.
    An operator ran `gh pr update-branch` by hand at 00:23. #2240 had a critic
    APPROVE sitting behind a failure that no longer existed anywhere.

    The DECISION is not made here. `stale_merge_ref.decide()` owns the three
    facts that make a refresh safe (`main` has moved · every failing check
    was red on `main` too, on the merge base or on one of `main`'s own merges
    after it · every one of them is green on `main` again), the
    per-`main`-commit marker and the lifetime cap; this function reads the
    payloads it needs, makes the write, and posts the body it composed. Every
    answer other than `refresh` is one line of log.

    THE READS (DRE-6513) are `_MergeRefReads`', which
    `return_inherited_red_main_holds` makes too (DRE-8849), in order and all
    through `gh_read`: the compare;
    the head's check runs; and only when the head has a failing check and
    `main` has moved, the merge base's runs of each failing check BY NAME,
    `main`'s commit listing at the compared tip, and each first-parent
    commit's runs of each failing check by name. By name and paged because a
    `main` commit collects the runs of every workflow that fired while it was
    the tip — 143 to 789 of them on 2026-10-09 — and an unpaged read sees the
    newest 30, from which the CI checks had fallen: the sweep printed
    `Console backend (pytest)` as green on #3397's merge base, which held a
    red run of it. The listing and the by-name reads are cached for this
    sweep, keyed by what was read — the listing per tip sha, a by-name read
    per `(sha, check name)` — so pull requests behind one tip share them and
    pull requests compared against two tips each get their own. Nothing here
    reads `actions/`: the App token cannot, and check runs answer it.

    FULL SWEEPS ONLY, and never `--conflicts-only`: at merge time `main`'s CI
    on the fixing commit has not finished, so the decision would read
    `unevaluated` there anyway. The cron sweep is where `main` is green.

    The write is a LOUD `PUT …/update-branch` carrying `expected_head_sha`, so
    a concurrent push is a 422 rather than an update of a head we never read,
    and it runs under the sweep's DEFAULT `GH_TOKEN` — never
    `GH_DISPATCH_TOKEN`. That is premortem Q1 (`standards/vendor-boundaries.md`)
    and it is the whole point of the refresh: the App token's push initiates
    the `pull_request: synchronize` as `agent-bureau-bot`, which
    `qa-review.yml`'s `allowed_bots` admits, while a `github.token`-authored
    update fires no workflows at all (DRE-2037's lesson, from the other side).
    A failed PUT posts NO receipt and lands in `_write_failures` (DRE-1254).

    DIRTY PRs belong to `unstick_conflicts` — `update-branch` cannot resolve a
    conflict (DRE-2416) — drafts and non-`agent/` branches are not ours, and a
    human-parked card is nobody's to touch (DRE-2024). An unreadable read is
    UNEVALUATED, recorded and skipped, never guessed at (DRE-2034) — and
    WHICH ledger it is recorded on is decided by the fault, the same way
    `card_branches` decides it (DRE-4278/DRE-4214). A rate-limit refusal that
    outlasted the retry is degraded: this check only ever adds a refresh, so a
    pull request it could not read this sweep is simply read again on the next
    one, and the run stays green. Every other reason — a permission 403, a
    404, a malformed payload — stays a read failure and takes the sweep red.
    """
    if STALE_MERGE_REFRESH_CAP <= 0:
        print(
            "stale-merge-ref: STALE_MERGE_REFRESH_CAP is 0 — the operator's "
            "off switch; no pull request is read and none is refreshed"
        )
        return
    try:
        prs = json.loads(gh(
            "pr", "list", "--repo", REPO, "--state", "open", "--limit", "30",
            "--json", "number,headRefName,headRefOid,baseRefName,"
            "mergeStateStatus,isDraft,comments",
        ) or "[]")
    except Exception as e:  # noqa: BLE001 — record loudly, never kill the sweep
        _write_failures.append(f"stale-merge-ref: PR listing failed: {e}")
        print(f"ERROR: stale-merge-ref: PR listing failed: {e}", file=sys.stderr)
        return

    reads = _MergeRefReads("stale-merge-ref")
    eligible = []  # (pr, decision) — refreshed paced below, oldest PR first
    for pr in prs:
        number = pr.get("number")
        try:
            # Every skip below comes BEFORE the API reads: a PR this rule
            # may not act on must not cost a compare and the check-run
            # payloads to find that out.
            if not card_branch(pr.get("headRefName")) or pr.get("isDraft"):
                continue
            if pr.get("mergeStateStatus") == "DIRTY":
                continue  # unstick_conflicts owns it; update-branch cannot help
            head, base = pr.get("headRefOid") or "", pr.get("baseRefName") or ""
            if not head or not base:
                continue
            if fix_dispatch_blocked(pr):
                continue  # human-parked card (DRE-2024)
            decision = reads.decide(pr)
            if decision is None:
                continue  # the compare named no merge base; said above
            if decision.action != stale_merge_ref.REFRESH:
                print(
                    f"stale-merge-ref: PR #{number} — {decision.action}: "
                    f"{decision.reason}"
                )
                continue
            eligible.append((pr, decision))
        except ReconcileRateLimited as e:
            # The ONE fault the read seam classifies and handles (DRE-4278,
            # the DRE-4214 pattern the branch listing above already follows).
            # This check only ever ADDS a refresh, and it runs every ~15
            # minutes: a pull request it could not evaluate is evaluated again
            # on the next pass, by which time GitHub's hourly bucket has
            # refilled. So the reading the sweep did not get is worth a line
            # and nothing more — on 2026-09-19 it was worth two red runs and
            # two medic diagnoses instead, over `compare/main...62aeca1a` on
            # PR #445, while every other phase of both sweeps finished
            # normally. Nothing is written here for the same reason nothing is
            # written below: the check never reached a decision.
            _degrade(
                "stale-merge-ref", f"PR #{number}", e,
                then="skipping this check; the next sweep retries it",
            )
        except (ReconcileReadError, ValueError) as e:
            # Unreadable is never "nothing to do" (DRE-2034): recorded so the
            # sweep exits red, skipped so nothing is acted on.
            _read_failures.append(f"stale-merge-ref on PR #{number}: {e}")
            print(
                f"ERROR: stale-merge-ref: PR #{number} unevaluated — {e}",
                file=sys.stderr,
            )
        except Exception as e:  # noqa: BLE001 — isolate the PR, sweep the rest
            _write_failures.append(f"stale-merge-ref on PR #{number}: {e}")
            print(f"ERROR: stale-merge-ref on PR #{number}: {e}", file=sys.stderr)

    eligible.sort(key=lambda item: item[0]["number"])  # oldest first
    for pr, decision in eligible[:STALE_MERGE_REFRESH_SWEEP_CAP]:
        try:
            _refresh_one_merge_ref(pr, decision)
        except Exception as e:  # noqa: BLE001 — one PR must not cost the rest
            _write_failures.append(f"stale-merge-ref on PR #{pr['number']}: {e}")
            print(
                f"ERROR: stale-merge-ref on PR #{pr['number']}: {e}",
                file=sys.stderr,
            )
    deferred = len(eligible) - STALE_MERGE_REFRESH_SWEEP_CAP
    if deferred > 0:
        print(
            f"stale-merge-ref: {deferred} eligible PR(s) deferred past the "
            f"per-sweep cap ({STALE_MERGE_REFRESH_SWEEP_CAP}) — the next sweep "
            "picks them up oldest-first (DRE-2049)"
        )


def _refresh_one_merge_ref(pr: dict, decision) -> None:
    """The write, then the two receipts. In that order and no other: a
    receipt for a refresh that never happened is the DRE-1254 false-receipt
    class, and `gh api` exits non-zero on anything but the 202 that says
    GitHub accepted the update."""
    number, head = pr["number"], pr["headRefOid"]
    print(
        f"stale-merge-ref: PR #{number} {head[:8]} — {decision.reason}; "
        f"refreshing the merge ref onto `main` {decision.main_sha[:8]}"
    )
    put = subprocess.run(  # nosec B603 B607 — fixed-arg gh call, shell=False
        ["gh", "api", "-X", "PUT",
         f"repos/{REPO}/pulls/{number}/update-branch",
         "-f", f"expected_head_sha={head}"],
        capture_output=True, text=True, check=False,
        # env unset ON PURPOSE: the sweep's default GH_TOKEN is the App
        # token, and the `synchronize` its push fires must initiate as
        # agent-bureau-bot. GH_DISPATCH_TOKEN (the stub's github.token)
        # would fire no workflows at all — see the docstring above.
    )
    if put.returncode != 0:
        err = (
            f"update-branch on PR #{number} failed rc={put.returncode}: "
            f"{put.stderr.strip()[:400]}"
        )
        _write_failures.append(err)
        print(f"ERROR: {err}", file=sys.stderr)
        return
    spent = sum(
        1 for c in pr.get("comments") or []
        if is_worker_bot_comment(c) and STALE_MERGE_REF_TAG in (c.get("body") or "")
    )
    body = pipeline_act.receipt("merge-ref-refreshed", stale_merge_ref.receipt_detail(
        pr_number=number,
        head_sha=head,
        main_sha=decision.main_sha,
        base_sha=decision.base_sha,
        inherited=decision.inherited,
        used=spent + 1,
        cap=STALE_MERGE_REFRESH_CAP,
        evidence=decision.evidence,
    ))
    # The PR carries the idempotency key the next sweep reads back; the card
    # carries the same body because the console reads the card.
    _post_pr_note(number, body)
    card = branch_card(pr["headRefName"])
    if card:
        linear_ops.cmd_comment(card, body)


#: The re-push's commit message — the string the loop's own commits carry, so
#: the cap below can count them at the head. One definition: the message is
#: the marker, and a second copy is how a counter comes to miss its own work.
RETRIGGER_MESSAGE = "chore: retrigger CI + review (push event was lost)"

#: Consecutive re-pushes allowed at one head (DRE-2767). Every re-push RESETS
#: the head's age, so a PR the backstop misdiagnoses re-qualifies 15 minutes
#: later, forever — bp #191 took one empty commit and agent-bureau #2143 two,
#: none of which produced a single check run. The mergeability guard below is
#: the fix; this is the bound, so any FUTURE misdiagnosis costs three commits
#: and a loud line instead of a stream nobody can explain. Three matches
#: STALE_MERGE_REFRESH_CAP for the same reason: a head re-pushed three times
#: with nothing arriving is not waiting on a lost event, it is waiting on a
#: person, and flag_no_checks_prs is the surface that says so.
RETRIGGER_CAP = int(os.environ.get("RETRIGGER_CAP", "3"))


def merge_ref_built(number: int) -> bool | None:
    """Whether GitHub currently holds a test-merge commit for PR `number` —
    True (the ref exists), False (404: it could not build one), None (the
    read failed for any other reason).

    A DIRECT OBSERVATION rather than a cached opinion, which is why it is
    worth a request (DRE-2767). `mergeStateStatus` is computed lazily and
    answers UNKNOWN for long stretches; `git/ref/pull/{n}/merge` answers 404
    exactly when GitHub could not build the merge commit, which is the
    unambiguous statement that the PR is conflicted. On bp #191 the two
    disagreed live: UNKNOWN at 15:52 PT while the ref 404'd.

    Read LOUDLY (gh_read) so a 403/blip is distinguishable from a 404 — an
    unreadable answer is None and every caller must treat it as "not proved
    mergeable", never as a licence to act (DRE-2034). "404"/"Not Found" is
    matched in gh's own message shape (`gh: Not Found (HTTP 404)`) and not
    as a bare substring, so PR #404 does not report itself conflicted.
    """
    try:
        raw = gh_read("api", f"repos/{REPO}/git/ref/pull/{number}/merge")
    except ReconcileReadError as e:
        text = str(e)
        if "(HTTP 404)" in text or "Not Found" in text:
            return False
        return None
    return True if raw else None


def _repush_refusal(pr: dict, commit: dict) -> str | None:
    """Why the lost-event backstop must NOT re-push this head, or None when
    GitHub has told us — definitely — that it can build the merge commit and
    the head is not already carrying a stack of re-pushes.

    THE RULE (DRE-2767): never act on an indefinite mergeability. It is the
    rule `unstick_conflicts` has held since DRE-2121, stated one function up
    and unreachable from here: GitHub computes mergeability lazily, so
    UNKNOWN means "not yet computed", never "not conflicted". The old guard
    compared against DIRTY alone, so a genuinely conflicted PR reading
    UNKNOWN fell straight through it — and a conflicted PR emits NO events,
    so the re-push produced nothing, reset the head's age, and re-qualified
    the PR every 15 minutes (bp #191, agent-bureau #2143, 2026-08-26).

    Reading a PR is what forces GitHub's recompute, so an indefinite answer
    is re-read once — without a sleep, unlike unstick_conflicts: this sweep
    runs every ~15 minutes and IS the poll interval, and the next pass asks
    again. Then the merge ref is consulted as the second, independent check.
    """
    number = pr["number"]
    status = pr.get("mergeStateStatus")
    if status in (None, "", "UNKNOWN"):
        fresh = json.loads(gh(
            "pr", "view", str(number), "--repo", REPO,
            "--json", "number,headRefName,mergeStateStatus",
        ) or "{}")
        status = fresh.get("mergeStateStatus")
        if status in (None, "", "UNKNOWN"):
            return (
                "mergeability is still UNKNOWN after a re-read — GitHub has "
                "not computed it, and UNKNOWN is not 'not conflicted'"
            )
    if status == "DIRTY":
        return (
            "the re-read says DIRTY — a conflicted PR emits no events at all, "
            "so a re-push adds a commit and fires nothing (unstick_conflicts "
            "owns it)"
        )
    built = merge_ref_built(number)
    if built is None:
        return (
            f"refs/pull/{number}/merge was unreadable — unreadable is never "
            "'nothing wrong here'"
        )
    if not built:
        return (
            f"GitHub holds no refs/pull/{number}/merge — it could not build "
            f"the test-merge commit, which is conflict however "
            f"mergeStateStatus reads ({status})"
        )
    depth = _repush_depth(commit)
    if depth >= RETRIGGER_CAP:
        return (
            f"the head already carries {depth} re-push(es), the cap "
            f"(RETRIGGER_CAP={RETRIGGER_CAP}) — nothing is arriving and "
            "another empty commit will not change that"
        )
    return None


def _repush_depth(commit: dict) -> int:
    """How many of this backstop's own re-pushes sit at the head, walking
    first parents while the message is ours (DRE-2767).

    Counted from the commits themselves rather than from a receipt ledger:
    the empty commits ARE the record, and they are what the cap bounds. The
    walk stops at the cap — the caller only needs to know whether it has been
    reached — and at a merge, an unreadable parent or a foreign message, each
    of which ends the run of re-pushes by definition.
    """
    depth, node = 0, commit
    while depth < RETRIGGER_CAP and (node.get("message") or "") == RETRIGGER_MESSAGE:
        depth += 1
        parents = node.get("parents") or []
        if len(parents) != 1:
            break
        node = json.loads(
            gh("api", f"repos/{REPO}/git/commits/{parents[0]['sha']}") or "{}"
        )
    return depth


def retrigger_dead_heads() -> None:
    """Lost-event backstop: an open agent PR whose head commit is >15 min
    old with ZERO check-runs means GitHub dropped the push event — CI and
    review will never run on that commit, so no downstream trigger can ever
    fire. Re-push the same tree as an empty commit via the git data API: a
    real push event that restarts the whole chain. Signature-based, so it
    acts within one 15-min sweep instead of waiting out a staleness timer.
    (Origin: PR #25 — two pushes fired nothing.)

    That signature has TWO causes and this backstop repairs only one of them.
    The other is a conflicted PR, which emits no events because GitHub cannot
    build its test-merge commit — there, a re-push fires nothing and resets
    the head's clock, so the PR re-qualifies next sweep forever. The
    mergeability guard is therefore load-bearing and it is `_repush_refusal`,
    which never acts on an indefinite answer (DRE-2767): the listing's DIRTY
    is skipped free, and every remaining candidate must prove it is mergeable
    before a commit is written. A refused PR is left to `unstick_conflicts`
    and, at 30 minutes, reported by `flag_no_checks_prs` — surfacing the
    stall instead of masking it with a commit that looks like progress.

    The proof costs a request or two per candidate, and it is paid LAST, after
    the check-run and commit reads have already established that the PR is a
    candidate at all — the common case (a PR with checks) spends nothing.
    """
    prs = json.loads(gh(
        "pr", "list", "--repo", REPO, "--state", "open", "--limit", "30",
        "--json", "number,headRefName,mergeStateStatus,headRefOid",
    ) or "[]")
    for pr in prs:
        if not card_branch(pr["headRefName"]) or pr.get("mergeStateStatus") == "DIRTY":
            continue
        sha = pr["headRefOid"]
        total = gh("api", f"repos/{REPO}/commits/{sha}/check-runs", "--jq", ".total_count")
        if total.strip() not in ("", "0"):
            continue
        commit = json.loads(gh("api", f"repos/{REPO}/git/commits/{sha}") or "{}")
        when = (commit.get("committer") or {}).get("date")
        if not when or age_minutes(when) < 15:
            continue  # fresh push — give GitHub a minute to spin up checks
        refusal = _repush_refusal(pr, commit)
        if refusal:
            print(
                f"dead head: PR #{pr['number']} {sha[:8]} has no check-runs "
                f"after {age_minutes(when):.0f}m, but NOT re-pushing — "
                f"{refusal}"
            )
            continue
        print(
            f"dead head: PR #{pr['number']} {sha[:8]} has no check-runs after "
            f"{age_minutes(when):.0f}m — re-pushing as empty commit"
        )
        new = gh(
            "api", "-X", "POST", f"repos/{REPO}/git/commits",
            "-f", f"message={RETRIGGER_MESSAGE}",
            "-f", f"tree={commit['tree']['sha']}",
            "-f", f"parents[]={sha}",
            "--jq", ".sha",
        )
        if new:
            gh("api", "-X", "PATCH", f"repos/{REPO}/git/refs/heads/{pr['headRefName']}",
               "-f", f"sha={new}")


def resync_desynced_heads() -> None:
    """DRE-6217: a pull request GitHub never moved to its branch's newest
    commit is closed and reopened — once per (pull request, branch commit).

    Origin (bureau-pipeline #780, 2026-10-07): a push landed at 9:58 AM PT
    while GitHub Actions was failing to start runs fleet-wide. The branch ref
    moved to `d1754c31`; `pulls/780` kept `head.sha = 79764952` for six hours.
    Every check, the critic, the fix loop and the merge gate read the stale
    commit, the fix agent was dispatched against it and asked for "a new
    commit on the branch" the branch already held, and `retrigger_dead_heads`
    one step up never fired — it reads the pull request's own `headRefOid`,
    and that commit HAD check runs. `update-branch` refused on both APIs with
    `head sha didn't match the current head ref`. The operator's close and
    reopen moved the head within a minute; that is the remedy here.

    One ref read per open card-branch pull request, and nothing else unless
    the two commits differ. A mismatch is acted on only when every one of
    these holds, each read LOUDLY so unreadable is UNKNOWN and never "in
    sync" (DRE-2034):

      * the branch commit is over `head_desync.MIN_AGE_MINUTES` old — under
        that is GitHub's normal synchronize lag;
      * a fresh read of the pull request still shows the old head — the
        listing is a snapshot, and GitHub may have caught up since;
      * no worker-bot `head-desync` receipt names this branch commit — the
        receipt is the idempotency key, and only the worker bot's own count,
        so a planted one cannot freeze a pull request (DRE-1998);
      * the branch is a descendant of the old head (compare reads `ahead`):
        GitHub can refuse to reopen a pull request whose head was rewritten,
        and a pull request left closed is invisible to every sweep that lists
        open ones.

    Still desynced after the one resync, or rewritten rather than extended:
    one `head-desync-unresolved` notice, once per branch commit, and nothing
    else — a person hears about it and the sweep does not repeat itself.

    The writes run under the sweep's default `GH_TOKEN`, the App token, so the
    `pull_request: reopened` the reopen fires initiates as `agent-bureau-bot`,
    which the review stub's `allowed_bots` admits (premortem Q1,
    `standards/vendor-boundaries.md`). Closing an unmerged pull request fires
    linear-sync's `closed` trigger, whose jobs all require `merged == true`.
    """
    try:
        prs = json.loads(gh(
            "pr", "list", "--repo", REPO, "--state", "open", "--limit", "30",
            "--json", "number,headRefName,headRefOid,comments",
        ) or "[]")
    except ValueError as e:
        _read_failures.append(f"head-desync: PR listing unreadable: {e}")
        print(f"ERROR: head-desync: PR listing UNKNOWN — {e}", file=sys.stderr)
        return
    for pr in prs:
        number = pr.get("number")
        if not card_branch(pr.get("headRefName")):
            continue
        try:
            _resync_one_head(pr)
        except ReconcileRateLimited as e:
            print(f"{head_desync.TAG}: PR #{number} UNKNOWN — {e}")
            _degrade(head_desync.TAG, f"PR #{number}", e,
                     then="no resync this sweep; the next sweep reads it again")
        except (ReconcileReadError, ValueError, KeyError, TypeError) as e:
            print(f"{head_desync.TAG}: PR #{number} UNKNOWN — unreadable, "
                  f"nothing done: {e}")
            _read_failures.append(f"head-desync on PR #{number}: {e}")
        except Exception as e:  # noqa: BLE001 — isolate the PR, sweep the rest
            _write_failures.append(f"head-desync on PR #{number}: {e}")
            print(f"ERROR: head-desync on PR #{number}: {e}", file=sys.stderr)


def _resync_one_head(pr: dict) -> None:
    """Evaluate ONE pull request; raises ReconcileReadError on any read the
    decision needs and cannot have."""
    number, ref = pr["number"], pr["headRefName"]
    branch = json.loads(gh_read(
        "api", f"repos/{REPO}/git/ref/heads/{ref}") or "{}")
    # An exact ref answers one object; anything else (a list of partial
    # matches, an empty body) is not an answer about THIS branch.
    tip = ((branch.get("object") or {}).get("sha") or ""
           if isinstance(branch, dict) else "")
    if not tip:
        raise ReconcileReadError(f"git/ref/heads/{ref} carried no commit")
    head = pr.get("headRefOid") or ""
    if tip == head:
        return
    commit = json.loads(gh_read("api", f"repos/{REPO}/git/commits/{tip}") or "{}")
    when = (commit.get("committer") or {}).get("date")
    if not when:
        raise ReconcileReadError(f"commit {tip[:8]} carried no committer date")
    age = age_minutes(when)
    line = head_desync.log_line(number, head, tip)
    if age < head_desync.MIN_AGE_MINUTES:
        print(f"{line} — the branch commit is {age:.0f}m old; GitHub's "
              f"synchronize lag gets {head_desync.MIN_AGE_MINUTES}m")
        return
    receipts = [c.get("body") or "" for c in pr.get("comments") or []
                if is_worker_bot_comment(c)]
    if head_desync.told(receipts, tip):
        print(f"{line} — UNRESOLVED, a person was already told; nothing more")
        return
    fresh = json.loads(gh_read(
        "pr", "view", str(number), "--repo", REPO, "--json", "headRefOid,state",
    ) or "{}")
    if not fresh.get("state") or not fresh.get("headRefOid"):
        raise ReconcileReadError(f"pr view {number} carried no head or state")
    if fresh["state"] != "OPEN" or fresh["headRefOid"] == tip:
        print(f"{line} — a fresh read says GitHub has caught up; nothing done")
        return
    head = fresh["headRefOid"]
    line = head_desync.log_line(number, head, tip)
    if head_desync.resynced(receipts, tip):
        print(f"{line} — UNRESOLVED after the one resync; telling a person, once")
        _post_pr_note(number, head_desync.unresolved_notice(number, head, tip, "after"))
        return
    status = json.loads(gh_read(
        "api", f"repos/{REPO}/compare/{head}...{tip}") or "{}").get("status")
    if not status:
        raise ReconcileReadError(f"compare {head[:8]}...{tip[:8]} carried no status")
    if status != "ahead":
        print(f"{line} — UNRESOLVED: the branch is {status}, not ahead, of the "
              "head; not closing a pull request GitHub may refuse to reopen")
        _post_pr_note(number, head_desync.unresolved_notice(number, head, tip, "diverged"))
        return
    print(f"{line} — the branch commit is {age:.0f}m old and the pull request "
          "never followed it; closing and reopening once")
    if not _pr_state_write(number, "close"):
        return
    if not _pr_state_write(number, "reopen") and not _pr_state_write(number, "reopen"):
        err = (f"head-desync: PR #{number} was closed and could not be "
               "reopened — it is CLOSED and needs reopening by hand")
        _write_failures.append(err)
        print(f"ERROR: {err}", file=sys.stderr)
        return
    _post_pr_note(number, head_desync.resync_notice(number, head, tip, age))


def _pr_state_write(number: int, verb: str) -> bool:
    """`gh pr close|reopen`, LOUD: a refusal is recorded, never read as done
    (DRE-1254). The sweep's default GH_TOKEN on purpose — see
    resync_desynced_heads."""
    p = subprocess.run(  # nosec B603 B607 — fixed-arg gh call, shell=False
        ["gh", "pr", verb, str(number), "--repo", REPO],
        capture_output=True, text=True, check=False,
    )
    if p.returncode != 0:
        err = (f"head-desync: gh pr {verb} #{number} failed rc={p.returncode}: "
               f"{p.stderr.strip()[:400]}")
        _write_failures.append(err)
        print(f"ERROR: {err}", file=sys.stderr)
        return False
    return True


# No-checks watchdog (DRE-2261). A PR the pipeline cannot see: 30 minutes,
# the same reasoning as WATCHDOG_MINUTES — long enough for GitHub's check
# spin-up lag and the 15-minute lost-event re-push (retrigger_dead_heads) to
# get their chance first, short enough that a human hears within a sweep or
# two instead of the five hours DRE-2180 sat / thirteen days portico PR #21
# sat. False positive cost is one comment on the card, nothing else.
NO_CHECKS_MINUTES = int(os.environ.get("NO_CHECKS_MINUTES", "30"))
NO_CHECKS_TAG = "no-checks-watchdog"

# --- unowned-branch watchdog (DRE-2426) --------------------------------------
# A PR on a hand-named branch gets NO merge gate, NO fix agent and NO automatic
# Done — and, until this sweep, no notice either, because every backstop in
# this file skipped it exactly the same way. Four PRs sat up to ten hours like
# that on 2026-08-12 holding real REQUEST_CHANGES verdicts; the operator found
# them by eye. Noticing is not fixing: this reports and does nothing else.
#
# Two hours, not thirty minutes: a hand-named branch is a legitimate choice
# (cardless hotfixes live there), so the sweep waits until the PR has plainly
# stopped moving rather than greeting every push. The cost of a false positive
# is one comment; the cost of firing too eagerly is a warning nobody reads,
# which is the failure this whole card is about.
UNOWNED_MINUTES = int(os.environ.get("UNOWNED_MINUTES", "120"))
UNOWNED_MARKER = "unowned-branch-watchdog"

# --- unlanded-work watchdog (DRE-2682) ---------------------------------------
# Every gate in this pipeline keys off a PULL REQUEST — CI, the critic, the
# merge gate and linear-sync all read one — so a pushed branch that never
# became a PR is outside the system entirely. On 2026-08-22 that is exactly
# where DRE-2655's finished work sat: three files, tests green, pushed to
# `agent/DRE-2655-drift-count-out-of-the-pill`, for NINETEEN HOURS, while the
# card read "In Progress" — true, and carrying no information. An operator
# found it by eye. The branch was named perfectly and that bought nothing:
# every gate matches the head ref OF A PULL REQUEST, so the naming convention
# only starts paying once one exists.
#
# The unowned-branch watchdog above covers the MIRROR case (a PR on a branch
# the pipeline does not own). This covers the branch that never became a PR —
# and the hand-built card with nothing to point at at all, which is the alarm
# that REPLACES what HAND_BUILT_LABEL suppresses. DRE-2524 correctly silenced
# flag_stranded for hand-built work and left nothing measuring the HAND thing
# (no branch, or a branch with no PR) in place of the FLEET thing (in a
# working lane with no dispatched run, which for hand-built work is normal).
#
# Alert-only, like both backstops above: one comment per branch (or per card
# for the no-branch half), no state move, no hold label — the hold label would
# stand down repairs and block promotion forever, and noticing is not parking.
#
# AUTHORSHIP IS NEVER THE SIGNAL. DRE-2655's commits were authored
# `agent-bureau-bot[bot]` and were written by hand; DRE-2694's hand-built work
# wore the operator's identity. Git authorship misleads in BOTH directions, so
# nothing here reads it: the facts are the branch, the pull request, and the
# card's own label.
#
# One hour, not thirty minutes: pushing a branch and opening its PR are two
# deliberate acts a person does minutes apart, and an agent run that pushes
# opens the PR in the same run — so an hour of a branch with no PR is already
# a stall, while anything shorter greets a normal push.
UNLANDED_MINUTES = int(os.environ.get("UNLANDED_MINUTES", "60"))
# Longer again for the no-branch half: what a hand-built card owes is a
# person's own work, and a person who picked a card up an hour ago is not
# late. The clock only runs on a card nothing is happening to — every comment
# on it bumps updatedAt.
HAND_IDLE_MINUTES = int(os.environ.get("HAND_IDLE_MINUTES", "180"))
UNLANDED_TAG = "unlanded-work-watchdog"
#: The unlanded-work notices' lift (DRE-9273): one comment per notice key,
#: `unlanded-cleared branch <name>:` or `unlanded-cleared no branch:`, once a
#: later pass sees the work it asked for. `_KEY`, not `_TAG`, for
#: STALE_VERDICT_LIFT_KEY's reason: an `unconverted` row until the console
#: gives it one.
UNLANDED_LIFT_KEY = "unlanded-cleared"
#: What `_flag_one_unlanded_branch` answers for a branch it could not judge
#: (DRE-7966): the pass's late list is then incomplete.
UNLANDED_UNREAD = "unread"
#: What each half's late hold waits on, in words (DRE-7966).
UNLANDED_BRANCH_WAITS_ON = "a pull request from {branch}"
UNLANDED_CARD_WAITS_ON = "a branch and a pull request"

#: REPO's default branch, read at most once per sweep (see default_branch()).
_default_branch: str | None = None


def open_prs(limit: int = 50) -> list[dict]:
    """Open PRs with the fields the watchdogs need.

    Uses the SILENT ``gh`` with an empty-list fallback, the same shape every
    sibling PR-level backstop uses and the case ``gh``'s own docstring blesses:
    an unreadable listing means this sweep reports nothing, not that it invents
    a finding. The sweep only ever ADDS a notice, so a blip costs one delayed
    warning — and the next sweep is fifteen minutes away.
    """
    return json.loads(gh(
        "pr", "list", "--repo", REPO, "--state", "open", "--limit", str(limit),
        "--json", "number,headRefName,isDraft,updatedAt,comments",
    ) or "[]")


def comment_on_pr(number: int, body: str) -> None:
    """One comment on a PR, through the write path that records failures."""
    gh("pr", "comment", str(number), "--repo", REPO, "--body", body)


def _suggested_rename(ref: str, card: str | None) -> str:
    """The `agent/…` name that would put this PR back on the rail.

    The card id is taken OUT of the ref's tail before it is put back in front:
    `fix/DRE-2405-dev-loads-ws-ingest` (agent-bureau #2041, one of the four
    strandings) must suggest `agent/DRE-2405-dev-loads-ws-ingest`, not the
    doubled `agent/DRE-2405-DRE-2405-dev-loads-ws-ingest` a blind recombination
    produces. A ref that NAMES a card in the wrong position is precisely the
    case this notice exists for, so a suggestion that is itself still unowned
    would fail the one reader it was written for.
    """
    slug = ref.split("/", 1)[-1] if "/" in ref else ref
    if not card:
        return "agent/DRE-<n>-<slug>"
    # Only THIS card's id, anywhere in the tail and in any case — a second,
    # different DRE-N in the slug is someone's deliberate cross-reference.
    slug = re.sub(re.escape(card), "", slug, flags=re.IGNORECASE)
    slug = re.sub(r"[-_]{2,}", "-", slug).strip("-_")
    return f"agent/{card}-{slug}" if slug else f"agent/{card}-<slug>"


def _unowned_notice(pr: dict) -> str:
    ref = pr["headRefName"]
    card = branch_card(ref)
    want = _suggested_rename(ref, card)
    names = (
        f"This branch names **{card}**, but not in the position the pipeline reads."
        if card else
        "This branch carries no card id."
    )
    return (
        f"⚠️ `{UNOWNED_MARKER}` — nothing is coming for this PR.\n\n"
        f"`{ref}` is not an `agent/` branch, so the pipeline skips it at every "
        f"layer:\n\n"
        f"* **no merge gate** — it will never be merged automatically\n"
        f"* **no fix agent** — a REQUEST_CHANGES verdict here is nobody's work\n"
        f"* **no automatic Done** — the card stays open after you merge\n\n"
        f"{names} All three gates read the head ref, anchored: "
        f"`^agent/DRE-<n>-<slug>`.\n\n"
        f"Either rename to `{want}` and the pipeline takes over, or expect to "
        f"review, merge and close this by hand. Both are fine — this notice "
        f"exists so the choice is deliberate rather than discovered hours "
        f"later.\n\n"
        f"_Posted once per PR. Renaming the branch silences it._"
    )


def name_unmovable_proof_records() -> None:
    """DRE-7742: name, on its card, an open proof record no part of the
    pipeline will move — its card in a lane the proof dispatcher does not
    read, carrying needs-human, a draft with no hold, or no record the gate
    can read. The rule is `proof_record_stuck`'s; its failures are the
    sweep's. Imported here: it imports this module."""
    import proof_record_stuck  # noqa: PLC0415 — the import cycle above

    _write_failures.extend(proof_record_stuck.sweep())


def flag_unowned_prs(now: str | None = None) -> None:
    """DRE-2426 watchdog: report open PRs no automation will ever touch.

    The gap this closes is not that hand-named branches exist — they are a
    legitimate choice — but that choosing one was INVISIBLE. Every other
    backstop in this file asks ``card_branch()`` and moves on, so the PR that
    most needs a human is the one nothing mentions.
    """
    prs = open_prs()  # deliberately un-caught: fail closed, never "all clear"
    for pr in prs:
        try:
            _flag_one_unowned_pr(pr, now=now)
        except Exception as e:  # noqa: BLE001 — isolate one PR, sweep the rest
            _write_failures.append(
                f"unowned watchdog on PR #{pr.get('number')}: {e}"
            )
            print(
                f"ERROR: unowned watchdog on PR #{pr.get('number')}: {e}",
                file=sys.stderr,
            )


def _flag_one_unowned_pr(pr: dict, now: str | None = None) -> None:
    """Evaluate ONE open PR and report it if the pipeline owns nothing here."""
    if pipeline_owns(pr.get("headRefName")):
        return  # automation has it — every other backstop applies
    if pr.get("isDraft"):
        return  # a draft is work in progress, not a stranding
    updated = pr.get("updatedAt")
    if not updated or age_minutes(updated, now=now) < UNOWNED_MINUTES:
        return  # still moving; someone may be mid-push
    bodies = [c.get("body") or "" for c in (pr.get("comments") or [])]
    if any(UNOWNED_MARKER in b for b in bodies):
        return  # said once, and once is the point
    comment_on_pr(pr["number"], _unowned_notice(pr))
    print(
        f"unowned: PR #{pr['number']} ({pr['headRefName']}) has no owning "
        f"automation and has not moved in {UNOWNED_MINUTES}m — reported"
    )


def flag_no_checks_prs() -> None:
    """DRE-2261 watchdog: report an open agent PR the pipeline cannot see.

    A conflicted PR emits no workflow events at all — GitHub cannot build
    its test-merge commit, so CI, the critic, and the merge gate silently
    never run: no red check, no verdict, no failed run. unstick_conflicts
    is the repair, but it (correctly) stands down on a human-parked card
    (fix_dispatch_blocked, DRE-2024 — that gate STAYS), and nothing else
    ever looked: parking suppressed the repair without raising a hand.
    DRE-2180 sat that way five hours; portico PR #21 thirteen days.

    Noticing is not dispatching. This backstop only ALERTS — one comment on
    the linked card per PR (the NO_CHECKS_TAG + "PR #N:" marker is the
    idempotency key, the flag_stranded pattern), naming the PR, branch,
    mergeStateStatus, and how long it has been silent, plus the card's park
    state — reported parked or not, because parked IS the invisible case.
    Deliberately NO hold label: on an unparked card that label would stand
    down unstick_conflicts and CREATE the very invisibility this alarms on.

    Checks merely queued/in progress mean the pipeline CAN see the PR — only
    a head commit with zero check runs at all counts. Unreadable check-run /
    commit reads skip the PR (DRE-2034: a 403 is not "zero checks"). A
    genuinely event-starved head normally never reaches the threshold —
    retrigger_dead_heads re-pushes it at 15 minutes, which resets the head
    commit's clock here — so this fires exactly when every repair path has
    silently failed or been stood down. Since DRE-2767 that includes the
    class this alert is FOR: a PR whose mergeability GitHub will not commit
    to (UNKNOWN, or a 404 on its merge ref) is refused the re-push, so its
    head keeps ageing and this watchdog reports it at 30 minutes — instead
    of a stream of empty commits resetting the clock and hiding it.

    A watchdog must never take the sweep down with it: any unexpected
    per-PR (or listing) failure is recorded on the fail-loudly rail — red
    run, medic — and the sweep continues (the DRE-2035 isolation
    discipline, applied at the backstop level).
    """
    try:
        prs = json.loads(gh(
            "pr", "list", "--repo", REPO, "--state", "open", "--limit", "30",
            "--json", "number,headRefName,headRefOid,mergeStateStatus,isDraft",
        ) or "[]")
    except Exception as e:  # noqa: BLE001 — record loudly, never kill the sweep
        _write_failures.append(f"no-checks watchdog: PR listing failed: {e}")
        print(f"ERROR: no-checks watchdog: PR listing failed: {e}", file=sys.stderr)
        return
    for pr in prs:
        try:
            _flag_one_silent_pr(pr)
        except Exception as e:  # noqa: BLE001 — isolate the one PR, sweep the rest
            _write_failures.append(
                f"no-checks watchdog on PR #{pr.get('number')}: {e}"
            )
            print(
                f"ERROR: no-checks watchdog on PR #{pr.get('number')}: {e}",
                file=sys.stderr,
            )


def _flag_one_silent_pr(pr: dict) -> None:
    """Evaluate ONE open PR for flag_no_checks_prs and report if silent."""
    if not card_branch(pr["headRefName"]) or pr.get("isDraft"):
        return
    sha = pr.get("headRefOid") or ""
    if not sha:
        return
    statuses = gh("api", f"repos/{REPO}/commits/{sha}/check-runs",
                  "--jq", "[.check_runs[].status]")
    if not statuses:
        return  # unreadable — never alarm on a fabricated empty (DRE-2034)
    try:
        if json.loads(statuses):
            return  # check runs exist (completed or in flight) — visible
    except ValueError:
        return
    commit = json.loads(gh("api", f"repos/{REPO}/git/commits/{sha}") or "{}")
    when = (commit.get("committer") or {}).get("date")
    if not when or age_minutes(when) < NO_CHECKS_MINUTES:
        return  # fresh head — spin-up and the re-push repair go first
    card = branch_card(pr["headRefName"])
    if not card:
        print(
            f"WARNING: no-checks: PR #{pr['number']} "
            f"({pr['headRefName']}) carries no card id — nowhere to report"
        )
        return
    # ":"-terminated so #21's marker never substring-matches #210's.
    marker = f"{NO_CHECKS_TAG} PR #{pr['number']}:"
    if any(marker in b for b in linear_ops.comment_bodies(card)):
        return  # reported once already — idempotent forever
    park_note = (
        "The card is human-parked (waiting on a person in "
        f"{' or '.join(PARKED_STATES)}, or stamped {HOLD_LABEL}), so every "
        "automatic repair is standing down on purpose (DRE-2024) — the PR "
        "stays frozen until a human acts on the card."
        if card_parked_for_human(card) else
        "The card is NOT human-parked — the repair backstops should be "
        "acting; if this alert recurs, check the fix-agent rail."
    )
    silent = age_minutes(when)
    linear_ops.cmd_comment(card, pipeline_act.receipt("pr-without-checks", (
        f"🚨 {marker} open PR #{pr['number']} "
        f"(branch {pr['headRefName']}, mergeStateStatus "
        f"{pr.get('mergeStateStatus')}) has had ZERO completed check "
        f"runs on its head commit for {silent:.0f} minutes — the "
        "pipeline cannot see it: no CI, no critic verdict, no merge "
        f"gate will ever fire on this commit. {park_note}"
    )))
    print(
        f"no-checks: PR #{pr['number']} ({pr['headRefName']}) silent "
        f"{silent:.0f}m — reported on {card}"
    )


def default_branch() -> str:
    """REPO's default branch, read at most once per sweep.

    Silent gh() with a `main` fallback: this helper HAS its own answer, and a
    wrong base only makes the compare below unreadable, which the caller
    already treats as "say nothing this sweep".
    """
    global _default_branch
    if _default_branch is None:
        _default_branch = gh("api", f"repos/{REPO}", "--jq", ".default_branch") or "main"
    return _default_branch


def card_branches() -> list[dict] | None:
    """Every `agent/DRE-*` branch head in REPO — `{name, sha}` each, or None
    when the listing is unreadable.

    Emitted as JSON LINES (a per-object `--jq`) rather than one array: gh
    `--paginate` concatenates one array PER PAGE, so a whole-array jq hands
    back a stream no json.loads can read — and the sweep would then see zero
    branches on exactly the busy repos this watchdog is for.

    Read LOUDLY (gh_read), and None — never [] — on failure. Those JSON lines
    are exactly why: an array listing betrays a failed read by parsing to
    nothing, but a per-object stream makes a 403 and a genuinely branchless
    repo byte-identical empty stdout. The silent gh() helper would hand both
    back as [], and _flag_hand_built_idle would then tell a person "no branch,
    no pull request" about a branch it simply could not see. Same discipline,
    same reason, as pr_head_refs below (DRE-2034).

    WHICH ledger the failure lands on is decided by the fault (DRE-4214). A
    rate-limit refusal that outlasted the retry is the one fault this read
    handles: the caller fails closed, reports nothing this sweep, and the
    bucket refills on its own — so it is recorded as DEGRADED and the run
    stays green (six red sweeps and six medic diagnoses on 2026-09-18 said
    nothing a `DEGRADED:` line does not). Every other reason — a permission
    403, a 404, a network error — is one nothing handles, and it stays a
    write failure: red run, medic, card, because a wrong token that only
    ever printed a green run would leave this watchdog blind for good.
    """
    try:
        out = gh_read(
            "api", f"repos/{REPO}/branches", "--paginate",
            "--jq", ".[] | {name: .name, sha: .commit.sha}",
        )
    except ReconcileRateLimited as e:
        _degrade("unlanded watchdog", "branch listing", e)
        return None
    except Exception as e:  # noqa: BLE001 — record loudly, never kill the sweep
        _write_failures.append(f"unlanded watchdog: branch listing failed: {e}")
        print(
            f"ERROR: unlanded watchdog: branch listing failed: {e}",
            file=sys.stderr,
        )
        return None
    found: list[dict] = []
    for line in (out or "").splitlines():
        try:
            branch = json.loads(line)
        except ValueError:
            continue  # a partial page or an error body — not a branch
        if not isinstance(branch, dict):
            continue
        name = branch.get("name") or ""
        if card_branch(name) and branch_card(name):
            found.append(branch)
    return found


def pr_head_refs() -> dict[str, int | None] | None:
    """Head refs of every PR in ANY state, or None when the listing is unreadable.

    `--state all`, not `open`, is the load-bearing part: a squash-merged
    branch stays "ahead" of the default branch forever, so an open-only
    listing would report every merged branch that was not deleted. None
    (never an empty set) on an unreadable answer — a blip must not read as
    "nothing here has a pull request" (DRE-2034).

    Keyed by ref, each with the number of its newest pull request off the
    same listing (DRE-9273), which the unlanded lift names — so it reads as
    the set of refs it always was, and asks GitHub nothing more.
    """
    try:
        raw = gh(
            "pr", "list", "--repo", REPO, "--state", "all",
            "--limit", "100", "--json", "headRefName,number",
        )
    except Exception as e:  # noqa: BLE001 — record loudly, never kill the sweep
        _write_failures.append(f"unlanded watchdog: PR listing failed: {e}")
        print(f"ERROR: unlanded watchdog: PR listing failed: {e}", file=sys.stderr)
        return None
    try:
        prs = json.loads(raw) if raw else None
    except ValueError:
        prs = None
    if not isinstance(prs, list):
        return None
    refs: dict[str, int | None] = {}
    for pr in prs:
        if isinstance(pr, dict):
            # Newest first, as gh lists them: a ref's first PR is its newest.
            refs.setdefault(pr.get("headRefName") or "", pr.get("number"))
    return refs


def flag_unlanded_work() -> None:
    """DRE-2682 watchdog: report work that never became a pull request.

    Two halves over one branch listing and one PR listing:

      (A) an `agent/DRE-*` branch carrying commits that are not on the default
          branch, with NO pull request ever opened for it — open, closed or
          merged — is reported on its card after UNLANDED_MINUTES. This is the
          hole DRE-2655 fell through: nineteen hours of finished work on a
          correctly-named branch that no gate could see.
      (C) a HAND-BUILT card in a working lane with nothing to point at — no
          card branch, no PR — is reported after HAND_IDLE_MINUTES
          (_flag_hand_built_idle). That is the alarm which replaces what the
          label suppresses; without it, routing work to a hand-built lane
          makes DRE-2655's failure mode more common, not less.

    Both halves only ever ADD a notice, so every unreadable answer means "say
    nothing this sweep" rather than "nothing has a PR": the PR listing, the
    BRANCH listing, the per-branch confirm, the compare and the card read each
    fail closed. A per-branch failure is recorded on the fail-loudly rail and
    the rest of the sweep continues (the DRE-2035 isolation discipline).

    THE READ DOOR (DRE-5847): in `BUREAU_READ=on` the lanes of every PR-less
    branch's card come from ONE door `/cards` read (`_unlanded_door_lanes`),
    and a card the door could not answer is read from Linear exactly as
    before, when its branch reaches the lane check. In `off` and `shadow`
    nothing changes: one Linear lane read per stale branch, no new line.

    THE LATE LIST (DRE-7966). Those comments are the chase, once each; what
    comes after them is `hold_deadline`'s `unlanded-work-watchdog` due date.
    Two clocks: a branch's is its last commit's time, the watchdog's own
    clock; a no-branch card's is its `🚨 unlanded-work-watchdog no branch:`
    notice's `createdAt`, never `updatedAt` (any comment moves that). The
    notice's time is read off a time-bearing read — the board read's comment
    window when `linear_ops.window_is_partial` calls it whole, and the whole
    thread (`linear_ops._thread_and_viewer`, the pass's cached thread where a
    reader already paid for it) when it is partial. The standing cards in
    `config/hand-work-age.json` are never listed. After both halves `settle`
    is called once with the late ones, and the pass is incomplete
    (`complete=False`) when any branch or card was unread: a branch whose
    `commits/{sha}/pulls` read or compare answered nothing or could not be
    parsed, whose `card_state` raised, or whose evaluation raised; a card
    whose whole-thread read raised or whose evaluation raised. An unreadable
    or rate-limited PR or branch listing (the two returns above) and a held
    board (`BoardHeld`) call `settle` not at all.

    THE RE-TEST AND THE LIFT (DRE-9273). Each half re-tests before it writes
    — the branch half re-reads `commits/{sha}/pulls` and the compare, the
    card half the branch and PR listings — and each notice says, in one
    line, what that re-test found. A standing notice on a card in the pass's
    board read is lifted once its condition clears (`_lift_unlanded_notices`),
    off the listings and the per-branch reads this pass already made. The
    late list is untouched: it already drops a branch the moment a pull
    request exists.
    """
    pr_refs = pr_head_refs()
    if pr_refs is None:
        print("unlanded: PR listing unreadable — reporting nothing this sweep")
        return  # fail closed: a blip is not "nothing has a pull request"
    branches = card_branches()
    if branches is None:
        print("unlanded: branch listing unreadable — reporting nothing this sweep")
        return  # fail closed: a blip is not "this card has no branch"
    door_lanes = _unlanded_door_lanes(sorted({
        branch_card(b["name"]) for b in branches
        if b["name"] not in pr_refs and b.get("sha")
    }))
    now = datetime.now(UTC)
    late: list[hold_deadline.LateHold] = []
    unread: list[str] = []
    from_linear: list[str] = []
    seen: dict[str, dict] = {}
    for branch in branches:
        try:
            found = _flag_one_unlanded_branch(branch, pr_refs, door_lanes, from_linear,
                                              now=now, seen=seen)
        except Exception as e:  # noqa: BLE001 — isolate one branch, sweep the rest
            found = UNLANDED_UNREAD
            _write_failures.append(
                f"unlanded watchdog on branch {branch.get('name')}: {e}"
            )
            print(
                f"ERROR: unlanded watchdog on branch {branch.get('name')}: {e}",
                file=sys.stderr,
            )
        if isinstance(found, hold_deadline.LateHold):
            late.append(found)
        elif found == UNLANDED_UNREAD:
            unread.append(branch.get("name") or "")
    if bureau_read.mode() == "on":
        print(f"unlanded: card lanes — {len(door_lanes)} from the door in one read, "
              f"{len(from_linear)} read from Linear (the door could not answer them)")
    _flag_hand_built_idle(branches, pr_refs, late=late, unread=unread, now=now)
    _lift_unlanded_notices(branches, pr_refs, seen)
    hold_deadline.settle(UNLANDED_TAG, REPO_SLUG, late, complete=not unread, now=now)


def _unlanded_door_lanes(cards: list[str]) -> dict[str, str]:
    """`{identifier: lane}` for the unlanded watchdog's cards, from ONE door
    `/cards` read (DRE-5847) — or `{}`, and every card's lane is then read
    from Linear as it always was.

    `{}` in `off` and `shadow`, with no cards to ask about, and when the door
    cannot answer whole: `/cards` is all-or-nothing, so UNKNOWN (a card it
    does not hold included) and unavailable both mean "Linear, for these".
    `linear-hold` is the exception (Stage 2 item 34): the fallback would
    spend the held bucket, so the phase raises BoardHeld and is skipped.

    Only a lane and the comment window are read off the answer. Nothing here
    moves a card — the watchdog only ever adds a notice — so there is no lane
    move for a live re-read to guard.
    """
    if bureau_read.mode() != "on":
        return {}
    if _door_hold:
        raise BoardHeld(_door_hold[0])
    if not cards:
        return {}
    if not bureau_read.enabled():
        # A stopped door is never asked, so the client cannot name this
        # Linear read: it is named here (DRE-8796).
        bureau_read.note_fallback("cards", bureau_read.disabled_reason() or "unavailable")
        return {}
    try:
        read = _door_asked("unlanded-lanes", bureau_read.cards, cards, relations=False)
    except bureau_read.ReadUnknown as e:
        if e.skip:
            _door_hold.append(e.reason)
            raise BoardHeld(e.reason) from e
        print(f"read-door: unlanded card lanes unknown ({e}) — the {len(cards)} "
              "card(s) are read from Linear this pass")
        return {}
    lanes: dict[str, str] = {}
    for node in read.nodes:
        lanes[node["identifier"]] = node["state"]["name"]
        linear_ops.remember_comments(node.get("identifier"), node.get("comments"))
    return lanes


def _flag_one_unlanded_branch(branch: dict, pr_refs,
                              door_lanes: dict[str, str] | None = None,
                              from_linear: list[str] | None = None, *,
                              now: datetime | None = None,
                              seen: dict[str, dict] | None = None
                              ) -> hold_deadline.LateHold | str | None:
    """Evaluate ONE card branch and report it if no PR was ever opened.

    `door_lanes` is `_unlanded_door_lanes`'s answer; a card missing from it is
    read from Linear and appended to `from_linear`. `seen` gets what the
    re-test read for the branch — `{"pr": <n>}` when `commits/{sha}/pulls`
    names a pull request, `{"ahead": <n>}` off the compare — for
    `_lift_unlanded_notices` (DRE-9273); an unread answer records nothing.

    Returns what it found (DRE-7966): a `hold_deadline.LateHold` waiting on
    `a pull request from <branch>` when the branch is late — its clock is the
    last commit's time, the watchdog's own clock, `due_hours` old at `now` —
    `UNLANDED_UNREAD` when it could not judge the branch, and None otherwise.
    It could not judge it when the `commits/{sha}/pulls` read or the compare
    answered nothing or could not be parsed, or when `card_state` raised; an
    evaluation that raises is caught by `flag_unlanded_work` and is unread
    too, so either makes the pass's late list incomplete. The late judgement
    is made after the lane checks and BEFORE the "already posted" marker
    check, so a branch notified weeks ago is still judged: the marker skips
    only the comment. The card half's clock — its notice's `createdAt`, read
    off the comment window when `linear_ops.window_is_partial` calls it whole
    and off the whole thread otherwise — and its standing cards, never
    listed, are `_flag_hand_built_idle`'s.

    A proof's record branch, `agent/DRE-<n>-proof-record`
    (`proof_record.proof_record_branch`), answers None before anything is
    read (DRE-8438): the proof dispatcher owns it, its pull request opens only
    when the record can merge, and while the proof waits the card's own
    `🔬 proof-waiting` hold says what it waits on. Imported here, not at the
    top: proof_dispatch imports this module."""
    import proof_record  # noqa: PLC0415 — the branch rule, spelled once

    name, sha = branch["name"], branch.get("sha") or ""
    if proof_record.proof_record_branch(name):
        return None  # the proof dispatcher's branch, and the hold says why
    if name in pr_refs or not sha:
        return None  # a PR exists (any state) — every other backstop applies
    pulls = gh("api", f"repos/{REPO}/commits/{sha}/pulls", "--jq", "[.[].number]")
    if not pulls:
        return UNLANDED_UNREAD  # a 403 is not "no PR was ever opened" (DRE-2034)
    try:
        numbers = json.loads(pulls)
    except ValueError:
        return UNLANDED_UNREAD
    if numbers:
        if seen is not None and isinstance(numbers, list):
            seen[name] = {"pr": numbers[0]}
        return None  # a PR older than the listing window — confirmed, not guessed
    base = default_branch()
    raw = gh(
        "api", f"repos/{REPO}/compare/{base}...{name}",
        "--jq", "{ahead: .ahead_by, last: ([.commits[].commit.committer.date] | last)}",
    )
    try:
        compared = json.loads(raw) if raw else None
    except ValueError:
        compared = None
    if not isinstance(compared, dict):
        return UNLANDED_UNREAD  # never alarm on a fabricated empty
    ahead, last = compared.get("ahead") or 0, compared.get("last")
    if seen is not None:
        seen[name] = {"ahead": ahead}
    if ahead < 1 or not last:
        return None  # nothing of its own on this branch — an old or empty ref
    idle = age_minutes(last)
    if idle < UNLANDED_MINUTES:
        return None  # still moving; the PR may be seconds away
    card = branch_card(name)
    state = (door_lanes or {}).get(card)
    if state is None:
        if from_linear is not None:
            from_linear.append(card)
        try:
            state = card_state(card)
        except Exception as e:  # noqa: BLE001 — any Linear/transport error -> defer
            print(f"unlanded: could not read {card}: {e} — deferring to a later sweep")
            return UNLANDED_UNREAD
    if state in structural_repair.TERMINAL_STATES:
        return None  # a finished card's leftover branch is route F/I, not this alarm
    if state in PROMOTED_LANES:
        # DRE-4368: a dead run's card waits here for the resume run that
        # continues THIS branch, so "open a pull request from it" names the
        # wrong action. A Todo card never dispatched at all is flag_stranded's
        # no-run class (it carries no run receipt), not this alarm's.
        return None
    # Judged before the marker check (DRE-7966): the marker skips the comment,
    # never the late list.
    started = _moment(last)
    if started is None or started.tzinfo is None:
        return UNLANDED_UNREAD  # a time that cannot be read is not a clock
    found = (hold_deadline.LateHold(card, started, UNLANDED_BRANCH_WAITS_ON.format(branch=name))
             if hold_deadline.phase(UNLANDED_TAG, started, now or datetime.now(UTC))
             == hold_deadline.LATE else None)
    # Keyed on the BRANCH, not the card: a card whose first attempt was
    # reported must still speak when a second branch strands the same way.
    marker = f"{UNLANDED_TAG} branch {name}:"
    if any(marker in b for b in linear_ops.comment_bodies(card)):
        return found  # said once, and once is the point
    linear_ops.cmd_comment(card, pipeline_act.receipt("work-never-landed", (
        f"🚨 {marker} the branch `{name}` carries {ahead} commit(s) that are "
        f"not on `{base}`, and no pull request has ever been opened for it — "
        f"so nothing in the pipeline can see this work. CI, the critic, the "
        f"merge gate and the Linear sync all key off a pull request; a branch "
        f"on its own passes through no gate at all and closes no card. Last "
        f"commit {idle:.0f} minutes ago.\n\n"
        f"Re-tested before posting: no pull request from `{name}` in this "
        f"pass's listing or by `commits/{sha[:8]}/pulls`, {ahead} commit(s) "
        f"ahead of `{base}`, and {card} is in {state}.\n\n"
        f"Where it goes from here: open a pull request from `{name}` into "
        f"`{base}`. Hand-built work lands exactly the way dispatched work "
        f"does — the branch, then the pull request, then the same checks and "
        f"the same critic verdict. What changes is who writes the code, never "
        f"how it lands.\n\n"
        f"_Posted once per branch. Opening the pull request ends it._"
    )))
    print(
        f"unlanded: branch {name} has {ahead} commit(s), no PR, idle "
        f"{idle:.0f}m — reported on {card}"
    )
    return found


def _no_branch_notice_at(card: dict) -> tuple[datetime | None, bool]:
    """`(createdAt, read)` of the card's OLDEST `🚨 unlanded-work-watchdog no
    branch:` notice — None when it carries none — for `_flag_hand_built_idle`'s
    late list (DRE-7966).

    Off a time-bearing read, because `linear_ops.comment_bodies` carries no
    time: the board read's own comment window when
    `linear_ops.window_is_partial` calls it whole, at no request, and the
    whole thread otherwise (`linear_ops._thread_and_viewer`, served from the
    pass's cache when a reader already paid for it). A thread read that
    raises, or a notice whose time cannot be read, answers `read=False`."""
    ident = card["identifier"]
    nodes = linear_ops.window_nodes(card.get("comments"))
    if linear_ops.window_is_partial(card.get("comments")):
        try:
            nodes, _ = linear_ops._thread_and_viewer(ident, "body", "createdAt", whole=True)
        except Exception as e:  # noqa: BLE001 — an unread thread is not an empty one
            print(f"unlanded: {ident}'s whole thread could not be read ({e}) — its "
                  f"{UNLANDED_TAG} notice is not timed", file=sys.stderr)
            return None, False
    marker = f"🚨 {UNLANDED_TAG} no branch:"
    read, times = True, []
    for node in nodes:
        if marker not in (node.get("body") or ""):
            continue
        posted = _moment(node.get("createdAt"))
        if posted is None or posted.tzinfo is None:
            read = False
            continue
        times.append(posted)
    return (min(times) if times else None), read


def _flag_hand_built_idle(branches: list[dict], pr_refs: set[str], *,
                          late: list | None = None, unread: list[str] | None = None,
                          now: datetime | None = None) -> None:
    """The alarm that replaces what HAND_BUILT_LABEL suppresses (DRE-2682).

    A hand-built card in a start lane / Hand-work with NO card branch and NO pull
    request has nothing to point at: the board says work is happening and
    there is no artifact anywhere that agrees. flag_stranded cannot say so —
    it is silenced on this label by design and correctly, because the thing it
    measures (no dispatched run receipt) is normal here. So this measures what
    hand-built work actually owes, and says what is missing rather than
    calling the card "stalled".

    A card with a branch is the other half's business (it names the specific
    gap), a card with a PR belongs to the PR-level backstops, and a card
    without the label belongs to flag_stranded — one alarm per card, always
    the one that knows what is wrong.

    The notice names why the card is a person's in `hand_built_reason`'s
    words (DRE-6777). It used to say "labelled 'hand-built'" for every card
    `hand_built` answers true for, so an operator step was told it wore the
    one mark only the CEO applies.

    The late list (DRE-7966). A card these rules would report — a person's,
    not held, this repo's, no branch, no pull request — that carries its
    notice is late once that notice is `due_hours` old at `now`, and is
    appended to `late` waiting on `a branch and a pull request`. The clock is
    the notice's `createdAt`, never `updatedAt`: any comment moves that, and
    the branch half's clock, the last commit's time, is
    `_flag_one_unlanded_branch`'s. The time is read off a time-bearing read
    (`_no_branch_notice_at`): the board read's comment window when
    `linear_ops.window_is_partial` calls it whole, else the whole thread. The
    judgement is made BEFORE the `HAND_IDLE_MINUTES` gate on `updatedAt`, which
    still decides only whether the notice is posted, so a card with an old
    notice and a fresh comment is still judged. Standing cards in
    `config/hand-work-age.json` `standing` are never listed. A card whose
    whole-thread read raised, whose notice's time could not be read, or whose
    evaluation raised (recorded in `_write_failures`) is appended to `unread`,
    and that makes the pass incomplete.
    """
    with_branch = {branch_card(b["name"]) for b in branches}
    with_pr = {branch_card(ref) for ref in pr_refs if branch_card(ref)}
    with open(HAND_WORK_AGE_CONFIG, encoding="utf-8") as fh:
        standing = {s["card"] for s in json.load(fh)["standing"]}
    now = now or datetime.now(UTC)
    for card in active_cards(WATCHDOG_LANES):
        ident = card["identifier"]
        try:
            reason = hand_built_reason(card)
            if reason is None:
                continue  # a dispatched card with no run is flag_stranded's case
            if held(card):
                continue  # already in a human's queue — never spam
            if card_repo(card) != REPO_SLUG:
                continue  # that repo's own sweep sees its own branches
            if ident in with_branch or ident in with_pr:
                continue  # there IS something to point at
            if ident not in standing:
                # Judged before the updatedAt gate (DRE-7966): a fresh comment
                # holds back the notice, never the late list.
                noticed, read = _no_branch_notice_at(card)
                if not read and unread is not None:
                    unread.append(ident)
                if (noticed is not None and late is not None and hold_deadline.phase(
                        UNLANDED_TAG, noticed, now) == hold_deadline.LATE):
                    late.append(hold_deadline.LateHold(ident, noticed, UNLANDED_CARD_WAITS_ON))
            if age_minutes(card["updatedAt"]) < HAND_IDLE_MINUTES:
                continue  # a person picked this up recently — not a stall
            marker = f"{UNLANDED_TAG} no branch:"
            if any(marker in b for b in linear_ops.comment_bodies(ident)):
                continue  # reported once already — idempotent forever
            state, idle = card["state"]["name"], age_minutes(card["updatedAt"])
            who = (
                "which the proof run takes, so no build run is dispatched for it"
                if reason == _PROOF_REASON
                else "a person's card, so no dispatched run is coming by design"
            )
            linear_ops.cmd_comment(ident, pipeline_act.receipt("work-never-landed", (
                f"🚨 {marker} this card has sat in {state} for {idle:.0f} "
                f"minutes with nothing to point at: no branch, no pull "
                f"request. It is {reason}, {who} — which also means the "
                f"stranded-card watchdog stays silent on it (DRE-2524). This "
                f"notice is what stands in its place.\n\n"
                f"Re-tested before posting: no card branch and no pull request "
                f"for {ident} in this pass's branch and pull-request listings, "
                f"and the card is in {state}.\n\n"
                f"What is missing, in order: a branch named "
                f"`agent/{ident}-<slug>`, then a pull request from it. "
                f"Hand-built work meets the same checks and the same critic "
                f"verdict as dispatched work — the only difference is who "
                f"writes the code. If the work is deliberately paused, say so "
                f"on the card, so the pause is a decision rather than a "
                f"silence.\n\n"
                f"_Posted once per card._"
            )))
            print(
                f"unlanded: {ident} is {reason}, in {state} {idle:.0f}m with "
                f"no branch and no PR — reported"
            )
        except Exception as e:  # noqa: BLE001 — isolate one card, sweep the rest
            if unread is not None:
                unread.append(ident)
            _write_failures.append(f"unlanded watchdog on {ident}: {e}")
            print(f"ERROR: unlanded watchdog on {ident}: {e}", file=sys.stderr)


def _unlanded_cleared(ident: str, bodies: list[str], branches: list[dict], pr_refs,
                      seen: dict[str, dict]) -> list[tuple[str, str, str]]:
    """`(key, subject, what changed)` for each standing unlanded-work notice
    in `bodies` whose condition has cleared on this pass (DRE-9273).

    A branch notice clears when a pull request now exists from the branch —
    by the listing or by `commits/{sha}/pulls` — when the branch is no
    longer ahead of the default branch, or when it is gone from the branch
    listing. A no-branch notice clears when the card now has a card branch
    or a pull request. A notice stands while no lift for its key follows it;
    an answer this pass could not read (`seen` holds nothing) leaves it
    standing."""
    numbers = pr_refs if isinstance(pr_refs, dict) else {}

    def pr_named(ref: str) -> str:
        number = numbers.get(ref)
        return f"pull request #{number}" if number else "a pull request"

    def lifted(key: str) -> bool:
        return any(f"{UNLANDED_LIFT_KEY} {key}:" in b for b in bodies)

    cleared = []
    listed = {b["name"] for b in branches}
    notice = re.compile(rf"🚨 {re.escape(UNLANDED_TAG)} branch ([^\s:]+):")
    for name in dict.fromkeys(m.group(1) for b in bodies for m in notice.finditer(b)):
        key = f"branch {name}"
        if lifted(key):
            continue
        found = seen.get(name) or {}
        if name in pr_refs:
            what = f"{pr_named(name)} now exists from it"
        elif name not in listed:
            what = "it is gone from the branch listing"
        elif found.get("pr"):
            what = f"pull request #{found['pr']} now exists from it"
        elif "ahead" in found and found["ahead"] < 1:
            what = f"it is no longer ahead of `{default_branch()}`"
        else:
            continue  # still stands, or unread this pass
        cleared.append((key, f"the branch `{name}`", what))
    if f"🚨 {UNLANDED_TAG} no branch:" in "\n".join(bodies) and not lifted("no branch"):
        own = [b["name"] for b in branches if branch_card(b["name"]) == ident]
        prs = [ref for ref in pr_refs if branch_card(ref) == ident]
        found = ([f"the card branch `{own[0]}`"] if own else []) + [
            f"{pr_named(ref)} from `{ref}`" for ref in prs[:1]]
        if found:
            cleared.append(("no branch", f"{ident} having nothing to point at",
                            f"it now has {' and '.join(found)}"))
    return cleared


def _lift_unlanded_notices(branches: list[dict], pr_refs, seen: dict[str, dict]) -> None:
    """Answer each standing unlanded-work notice whose condition has cleared
    (DRE-9273): ONE comment per notice key, under `unlanded-cleared branch
    <name>:` or `unlanded-cleared no branch:`, naming what changed
    (`_unlanded_cleared`). It moves no card and changes no label — the
    notice set none — and it opens no pull request.

    Off this pass's reads only: the branch listing, the PR listing and what
    `_flag_one_unlanded_branch` read per branch (`seen`), and the comments of
    this repo's cards in the pass's board read (`board_read_cards`). A card
    whose window carries no unlanded notice is not read further, so the lift
    adds no request. A card no longer in the board read — finished, or moved
    off the board — is never re-checked: that move is the visible change. The
    lift never repeats the notice's marker, so each notice's once-per-key
    check and `hold_deadline`'s reader still count one notice."""
    for card in board_read_cards() or ():
        ident = card["identifier"]
        try:
            if card_repo(card) != REPO_SLUG:
                continue  # that repo's own sweep holds its listings
            if not any(UNLANDED_TAG in b for b in card_comment_bodies(card)):
                continue
            bodies = linear_ops.comment_bodies(ident)
            for key, subject, what in _unlanded_cleared(ident, bodies, branches,
                                                        pr_refs, seen):
                linear_ops.cmd_comment(ident, (
                    f"🧹 Reconcile: {UNLANDED_LIFT_KEY} {key}: the notice about "
                    f"{subject} no longer holds — {what}. Nothing was moved or "
                    "relabeled; this only answers that notice."
                ))
                print(f"unlanded: {ident} {key} lifted — {what}")
        except Exception as e:  # noqa: BLE001 — isolate one card, sweep the rest
            _write_failures.append(f"unlanded lift on {ident}: {e}")
            print(f"ERROR: unlanded lift on {ident}: {e}", file=sys.stderr)


# --- stranded-fix watchdog (DRE-4486) ----------------------------------------
# A fix run can still be working a pull request when the merge gate merges it.
# When the fix finishes it pushes to the PR's branch — which has already
# merged — and the commit sits on `origin`, on no path to the default branch,
# while the card reads Done. Four times: portico #611 (DRE-4183) took
# `9f1b7542` nine minutes after its merge, and the bug that fix was for went
# live and was refiled as DRE-4460; portico #351 (DRE-2637) took `72964abd`
# four minutes after; DRE-2227 was recovered as DRE-2989; DRE-2591 "stranded a
# better version on a dead branch". Every one of them was found by a person
# looking at stale branches, weeks later.
#
# The merge gate's condition F now refuses to merge while a fix run is live,
# and agent-fix.yml's pre-push guard refuses the push. This is the NET under
# both: it needs no knowledge of why the race happened and it catches a repo
# riding a release tag that predates either.
#
# The unlanded-work watchdog above cannot see this class and correctly so:
# `_flag_one_unlanded_branch` returns the moment the branch has a pull request
# in ANY state, and a stranded fix's branch has a MERGED one. That line is
# right — every other backstop does apply to a branch with a PR — and this is
# the one case where none of them does, because the PR is closed and nothing
# reads a closed PR again.
#
# Alert-only, like every watchdog in this file: it files ONE card per branch
# and moves nothing. The card it files is a real piece of work (re-apply the
# commits, or write down why not), which is why it is a card and not a comment
# on a card that reads Done.

#: How many recently-merged pull requests each sweep looks back over. The
#: window only has to outlast one sweep interval several times over — a fix
#: pushed nine minutes after a merge is seen by the next pass — and every
#: candidate past the first costs nothing unless its branch still exists.
STRANDED_MERGED_LIMIT = int(os.environ.get("STRANDED_MERGED_LIMIT", "30"))


def merged_prs(limit: int = STRANDED_MERGED_LIMIT) -> list[dict] | None:
    """Recently-merged pull requests with the fields `stranded_fix.detect`
    reads, or None when the listing is unreadable.

    None, never [] — the DRE-2034 discipline: a blip must not read as "nothing
    has merged", which here would mean "nothing is stranded".
    """
    try:
        raw = gh(
            "pr", "list", "--repo", REPO, "--state", "merged",
            "--limit", str(limit), "--json",
            "number,headRefName,baseRefName,mergedAt,url",
        )
    except Exception as e:  # noqa: BLE001 — record loudly, never kill the sweep
        _write_failures.append(f"stranded-fix watchdog: PR listing failed: {e}")
        print(f"ERROR: stranded-fix watchdog: PR listing failed: {e}",
              file=sys.stderr)
        return None
    try:
        prs = json.loads(raw) if raw else None
    except ValueError:
        prs = None
    return prs if isinstance(prs, list) else None


def flag_stranded_fixes() -> None:
    """DRE-4486 watchdog: a merged pull request whose head branch carries
    commits dated AFTER the merge.

    That is the finding, and nothing but a push after the merge can produce
    it. The reappearing branch is the symptom the 2026-09-21 audit found these
    by — portico has `delete_branch_on_merge` on, so GitHub deletes the branch
    at the merge and the late push recreates it — but the symptom is
    repo-configuration-dependent and the commit date is not, so the commit
    date is what `stranded_fix.detect` reads.

    Every unreadable answer says nothing this sweep: the PR listing, the
    branch listing and each compare. This only ever ADDS a card, so a
    fabricated finding is the only way it can do harm.
    """
    prs = merged_prs()
    if prs is None:
        print("stranded-fix: merged PR listing unreadable — nothing this sweep")
        return
    branches = card_branches()
    if branches is None:
        print("stranded-fix: branch listing unreadable — nothing this sweep")
        return
    live = {b.get("name") for b in branches}
    for pr in prs:
        if not isinstance(pr, dict) or pr.get("headRefName") not in live:
            continue  # the branch is gone, which is the healthy outcome
        try:
            found = _stranded_on(pr)
            if found is None:
                continue
            # PARKED is a decision, not a stall — the rule flag_stranded and
            # flag_stalled_planning already apply, applied here for the same
            # reason rather than because it fires often (a card whose pull
            # request MERGED is rarely routed PARKED). Read only AFTER a
            # finding, so a clean sweep spends no Linear request on it
            # (DRE-2929) — which matters on a repo that does not auto-delete
            # merged branches, where every merged PR reaches this loop.
            card = branch_card(found.branch) or ""
            if card and routing_verdict.is_parked(
                    linear_ops.comment_bodies(card)):
                print(f"stranded-fix: {card} is routed PARKED — deliberately "
                      f"not built, so a commit left on {found.branch} is not "
                      f"a finding to route")
                continue
            _file_stranded_fix_card(found, card)
        except Exception as e:  # noqa: BLE001 — isolate one PR, sweep the rest
            _write_failures.append(
                f"stranded-fix watchdog on PR #{pr.get('number')}: {e}")
            print(f"ERROR: stranded-fix watchdog on PR #{pr.get('number')}: {e}",
                  file=sys.stderr)


def _stranded_on(pr: dict):
    """The finding for ONE merged pull request whose head branch still
    exists, or None. One compare per candidate, and an unreadable one says
    nothing — never alarm on a fabricated empty (DRE-2034)."""
    branch, base = pr.get("headRefName"), pr.get("baseRefName")
    raw = gh("api", f"repos/{REPO}/compare/{base}...{branch}")
    try:
        compare = json.loads(raw) if raw else None
    except ValueError:
        compare = None
    if not isinstance(compare, dict):
        return None
    return stranded_fix.detect(pr, compare)


def _file_stranded_fix_card(found, card: str) -> None:
    """One card per branch, composed by the one composer the fix loop's own
    re-route uses, and filed through `failure_tally` (DRE-8635): a branch
    whose card is already filed, in any state, gains a count on that card
    for a new stranded commit and nothing at all for the same one."""
    slug = stranded_fix.slug_for_repo(REPO)
    if slug is None:
        print(f"stranded-fix: {REPO} is not in config/repo-map.json — "
              f"PR #{found.pr}'s stranded commits cannot be routed to a card")
        return
    title = stranded_fix.card_title(slug, found.branch)
    body = stranded_fix.card_body(
        repo=REPO, stranded=found, card=card, pushed=True,
    )
    tally = failure_tally.file_or_tally(
        title, body, occurrence=stranded_fix.occurrence(found),
        repo_slug=slug, labels=[f"repo:{slug}", "agent:engineer"],
    )
    if tally.outcome == failure_tally.UNREAD:
        # The read that used to raise here: the sweep still says so.
        _write_failures.append(
            f"stranded-fix: the card search for {title!r} did not answer")
        return
    if tally.outcome != failure_tally.FILED:
        return  # said once, and once is the point — keyed on the branch
    print(f"stranded-fix: PR #{found.pr} merged at {found.merged_at} and "
          f"{found.branch} carries {len(found.commits)} commit(s) pushed "
          f"after it — filed {title!r}")


#: The label that says the PLANNER owns a card. Read here, and nowhere else in
#: this file, for one narrow purpose: refusing to move a card DRE-4356 names as
#: an epic tell. `card_is_epic` deliberately does not read it (DRE-3044 — every
#: one-off the relay dispatches to plan.yml wears it, and reading it as
#: epic-ness left DRE-3018 and DRE-3020 in Backlog for ever), and that rule is
#: about PROMOTION, where the label stopped work being built at all. Here the
#: only consequence of refusing is that a card stays exactly where a person put
#: it — the direction that fails closed — and the card asks for it by name.
PLANNER_LABEL = "agent:planner"


def _planner_owned(card: dict) -> bool:
    """True if the card wears PLANNER_LABEL. Case-folded like `held()`."""
    return any(
        (lbl.get("name") or "").lower() == PLANNER_LABEL
        for lbl in (card.get("labels") or {}).get("nodes", [])
    )


def _advance_to_review(identifier: str) -> bool:
    """Move `identifier` into the review lane, and say whether it LANDED there.

    `cmd_advance` is the guarded write (DRE-2316): it re-reads the card and
    declines unless it is still in one of the from-lanes, so a card that went
    Done, Canceled or Duplicate between the board read and this write is not
    dragged back into review. The read-back is what makes the receipt follow
    the REAL outcome (DRE-1254) — a line saying "moved to In Review" on a card
    that did not move is the false-receipt class, and one extra Linear read
    per card MOVED (never per card read) is what it costs to not write one.
    """
    linear_ops.cmd_advance(
        identifier, REVIEW_LANE, ",".join(HAND_BUILT_REVIEW_LANES)
    )
    return card_state(identifier) == REVIEW_LANE


def move_hand_built_to_review() -> None:
    """A hand-built card with an open pull request belongs in review (DRE-4356).

    THE GAP. A fleet-built card is put in the review lane by the run that opens
    its pull request. A hand-built card has no run, so the lane it was filed in
    is the lane it keeps until `linear-sync` reads its branch name off the
    merge event and writes Done. On 2026-09-20 the CEO opened the console and
    saw four cards — DRE-4348, DRE-4349, DRE-4350, DRE-4352 — each with an open
    pull request at CI or the merge gate, all reading "in Intake". Whether the
    board tells the truth about hand-built work depended on every session
    remembering to move its own card.

    Neither existing path reaches it. `main()`'s nudge loop already carries
    "open PR → In Review" and is label-blind, but it walks only the lanes it
    sweeps and had no open-PR branch for the old start lane at all; the stranded watchdog is
    silenced on this label by design. So this starts from the OTHER end: the
    open-pull-request listing the sweep already keeps (`_open_pr_listing`),
    and the card is looked up in the board snapshot it already read. Widening
    `SWEPT_LANES` to include Intake would have been the other route and is the
    wrong one — it would put every Intake card through every nudge in the
    sweep, for one question that only a pull request can answer.

    The evidence is the pull request, which is exactly what the lane contract
    asks of In Review. Open, not a draft (a draft is not being checked by
    anybody, so marking it ready is what moves the card), on a branch that
    names a card, on a card that carries `hand-built` and is not an epic. A
    Red-Main Repair card on its own `repair/` branch moves too: it carries
    `automation` since DRE-6228, and no run moves it either.

    Every failure is fail-closed and says UNKNOWN (DRE-2034): an unreadable
    listing, an unreadable board and an unreadable comment thread each move
    nothing and post nothing, and the run exits red so the medic sees it. An
    unreadable answer is never "no pull request".
    """
    prs = _open_pr_listing()
    if prs is None:
        # _open_pr_listing already recorded the failure and reddened the run.
        print(
            "hand-built → review: the open pull request listing is UNKNOWN — "
            "nothing moved, nothing posted"
        )
        return
    try:
        board = {
            card["identifier"]: card
            for card in active_cards(HAND_BUILT_REVIEW_LANES)
        }
    except BoardNotRead:
        raise  # skipped by its phase (Stage 2 item 34; an idle pass)
    except Exception as e:  # noqa: BLE001 — a board we cannot read is UNKNOWN
        _read_failures.append(f"hand-built → review: board read failed: {e}")
        print(
            f"ERROR: hand-built → review: the board is UNKNOWN ({e}) — nothing "
            "moved, nothing posted",
            file=sys.stderr,
        )
        return
    for pr in prs:
        ref = pr.get("headRefName") or ""
        if pr.get("isDraft"):
            continue  # not being checked by anything yet — no evidence
        if not fix_eligible(ref):
            continue  # `agent/` and `repair/` are the card-carrying prefixes
        identifier = branch_card(ref)
        if not identifier:
            continue  # `repair/<sha>` and friends name no card
        card = board.get(identifier)
        if card is None:
            continue  # already in review or past it, or in a lane this pass leaves alone
        # A Red-Main Repair card wears `automation`, not `hand-built`
        # (DRE-6228), and no run moves it either: qa-review.yml's "Card → In
        # Review" step reads `agent/` heads only. Its own `repair/` pull
        # request is the same evidence. An `automation` card on an `agent/`
        # head is a record card, and that step moves it.
        repair = automation_card(card) and ref.startswith(REPAIR_BRANCH_PREFIX)
        if not (hand_built(card) or repair):
            continue  # the fleet's own run owns that move
        if card_is_epic(card) or _planner_owned(card):
            continue  # an epic's lane is its plan's, whatever its branch is named
        if hand_built(card):
            note, mark = _HAND_BUILT_REVIEW_NOTE, HAND_BUILT_LABEL
        else:
            note, mark = _REPAIR_REVIEW_NOTE, dependabot_card.LABEL
        try:
            said = linear_ops.comment_bodies(identifier)
        except Exception as e:  # noqa: BLE001 — isolate one card, sweep the rest
            _read_failures.append(
                f"hand-built → review: {identifier} comments unreadable: {e}"
            )
            print(
                f"ERROR: hand-built → review: whether {identifier} was already "
                f"moved is UNKNOWN ({e}) — nothing moved, nothing posted",
                file=sys.stderr,
            )
            continue
        if any(note in body for body in said):
            continue  # said once, and once is the point
        lane = card["state"]["name"]
        try:
            landed = _advance_to_review(identifier)
        except Exception as e:  # noqa: BLE001 — isolate one card, sweep the rest
            _write_failures.append(f"hand-built → review on {identifier}: {e}")
            print(
                f"ERROR: hand-built → review: {identifier} could not be moved: {e}",
                file=sys.stderr,
            )
            continue
        if not landed:
            print(
                f"hand-built → review: {identifier} is not in {REVIEW_LANE} after "
                "the guarded write — it left the lane while this sweep ran; "
                "nothing posted"
            )
            continue
        url = f"https://github.com/{REPO}/pull/{pr['number']}"
        linear_ops.cmd_comment(identifier, (
            f"🧹 {note}. Pull request #{pr['number']} is open "
            f"on `{ref}` ({url}), so this card has moved from {lane} to "
            f"{REVIEW_LANE}.\n\n"
            f"Why it had not moved by itself: this card is labelled "
            f"'{mark}', so no pipeline run was ever coming to move "
            f"it, and the board only changed when somebody remembered to change "
            f"it. An open pull request is the evidence {REVIEW_LANE} asks for — "
            f"the same evidence the lane contract already demands of every other "
            f"card in it — so the board now says what is actually happening.\n\n"
            f"Nothing else about this card changes: the pull request goes through "
            f"the same checks and the same critic verdict, and the merge is what "
            f"closes the card.\n\n"
            f"_Posted once per card._"
        ))
        # The snapshot is the sweep's own picture of the board, and the board
        # just changed. Without this the nudge loop a few lines later would
        # still see this card in its old lane and re-do the transition with a
        # second receipt of its own (DRE-2929 — one read, so one truth).
        card["state"]["name"] = REVIEW_LANE
        print(
            f"hand-built → review: {identifier} moved {lane} → {REVIEW_LANE} on "
            f"open PR #{pr['number']} ({ref})"
        )


def _head_check_runs(sha: str) -> list[dict] | None:
    """Every check run on `sha`, every page — or None when the read fails.

    DRE-6532. GitHub pages a commit's check runs 30 at a time, newest first,
    so a read that stops at one page loses the oldest runs: the CI jobs. On
    2026-10-09 agent-bureau's `main` commit 21ca627e carried 143 and the
    unpaged read returned 30, none of them a `Console backend` check. A raised
    `per_page` alone is the same cut with a higher ceiling. The pages are
    flattened by `unfixable_checks._check_runs`, which the merge gate reads
    through too. Silent `gh()`, as the reads this replaced were: an empty or
    unreadable answer is None, and each caller keeps its own answer for it."""
    out = gh("api", "--paginate", "--slurp",
             f"repos/{REPO}/commits/{sha}/check-runs?per_page=100")
    if not out:
        return None
    try:
        return unfixable_checks._check_runs(json.loads(out))
    except ValueError:
        return None


#: The card note's mark: a proof record red on a check went to the fix agent.
#: Not yet a declared act — the registry names the note in its `unconverted`
#: block, since a row ships console-first (docs/pipeline-acts.md).
PROOF_RECORD_RED_MARK = "🔧 proof-record-red"


def _record_red_marker(pr: dict) -> str:
    """Binds the card note to the pull request and its head. `" @"` ends the
    number, so #89's marker never substring-matches #896's."""
    return f"{PROOF_RECORD_RED_MARK} #{pr['number']} @{(pr.get('headRefOid') or '')[:8]}"


def _record_red_untold(pr: dict, red: list) -> bool:
    """True when the card has not yet been told about this head (DRE-6571).
    The note is the once-per-head key for the dispatch too, so an
    unreadable thread dispatches nothing: a second fix run at one head is
    the waste the busy-guard alone cannot rule out."""
    card = branch_card(pr.get("headRefName") or "")
    marker = _record_red_marker(pr)
    try:
        told = linear_ops.count_comments(card, marker)
    except Exception as error:  # noqa: BLE001 — unread is never "untold"
        print(f"approved-but-red: PR #{pr['number']} is a proof record red on "
              f"{', '.join(red)}, and {card}'s thread could not be read "
              f"({error}) — dispatching nothing this sweep")
        return False
    if told:
        print(f"approved-but-red: PR #{pr['number']} is a proof record red at "
              f"{(pr.get('headRefOid') or '')[:8]}, and {card} was told already "
              "— the fix agent was sent for this head, nothing dispatched")
        return False
    return True


def _record_red_note(pr: dict, red: list) -> str:
    """The card note (DRE-6571): in plain English, the record's pull request
    is red on a check, which one, and that the fix agent has it."""
    checks = " and ".join(red) if len(red) < 3 else (
        ", ".join(red[:-1]) + f" and {red[-1]}")
    return (
        f"{_record_red_marker(pr)}: the proof record's pull request #{pr['number']} "
        "is red on a check, and the fix agent has it.\n\n"
        f"The failed {'check is' if len(red) == 1 else 'checks are'} {checks}. "
        "The critic approved the record and the merge gate has not declined it "
        "as unproven, so this is a check to repair, not a row to observe again. "
        "The fix agent is sent for the failing checks only and is told the "
        "record is not its file. Said once per commit — a new commit says it again."
    )


def _tell_record_red(pr: dict, red: list) -> None:
    """The card note, once per head. A note that does not land is said in the
    log, never raised: the dispatch it reports has already been made."""
    card = branch_card(pr.get("headRefName") or "")
    try:
        linear_ops.cmd_comment(card, _record_red_note(pr, red))
    except Exception as error:  # noqa: BLE001 — the dispatch is already made
        print(f"approved-but-red: could not tell {card} that PR #{pr['number']} "
              f"went to the fix agent: {error}")


#: `_read_job_limit`'s answer for annotations that could not be read.
_LIMIT_UNREAD = object()


def _read_job_limit(check: dict):
    """The time limit one job's annotations name ("15-minute"), None when they
    name none, or `_LIMIT_UNREAD` when they could not be read. A job's id IS
    its check run's id; silent `gh()`, on GH_TOKEN, as `_check_run_annotations`
    reads — an empty answer is a failed read, since an empty list is `[]`."""
    notes = gh("api", f"repos/{REPO}/check-runs/{check.get('id')}"
               "/annotations?per_page=100")
    if not notes:
        return _LIMIT_UNREAD
    try:
        return canceled_check.limit(json.loads(notes))
    except (ValueError, AttributeError, TypeError):
        return _LIMIT_UNREAD


def _canceled_job_limit(checks) -> str | None:
    """The time limit a canceled job's annotations name ("15-minute"), for the
    re-run receipt's wording only — so an unreadable answer is None and the
    receipt reads "canceled, re-running" (DRE-3072)."""
    for check in checks:
        if check.get("conclusion") != canceled_check.CANCELLED:
            continue
        limit = _read_job_limit(check)
        if limit and limit is not _LIMIT_UNREAD:
            return limit
    return None


def _collateral_limits(runs) -> dict:
    """The limits `canceled_check.split` reads fail-fast collateral off
    (DRE-6780): check id → the time limit its annotations name, or None when
    they name none. Read only for a canceled check that finished after a
    `failure` in its own run, so a pass with no such run reads nothing new. A
    read that failed is left out, and the check stays UNKNOWN as before."""
    limits: dict = {}
    for check in canceled_check.collateral_candidates(runs):
        limit = _read_job_limit(check)
        if limit is _LIMIT_UNREAD:
            print(f"canceled-check: the annotations of {check.get('name')!r} "
                  "could not be read — its run stays unknown this sweep")
            continue
        limits[check.get("id")] = limit
    return limits


def _read_job_log(check: dict) -> tuple[str | None, str | None]:
    """One canceled job's log, as (text, why it could not be read). A job's
    id IS its check run's id; read through `_actions_read`, on the token the
    run read in `_tend_canceled_runs` uses. `gh api` refuses a body holding
    terminal escape sequences unless told to allow them, and every Actions
    log holds them in its step headers — the flag is what makes it readable.
    An empty answer is a failed read: a finished job's log is never empty."""
    out, detail = _actions_read((
        "api", "--allow-escape-sequences",
        f"repos/{REPO}/actions/jobs/{check.get('id')}/logs"))
    if detail is not None or not out:
        return None, detail or "the Actions read answered nothing"
    return out, None


def _failed_inside(pr: dict, runs, limits: dict) -> dict:
    """The tests each canceled job's log shows failing (DRE-7018): check id →
    `canceled_check.failed_tests` of its log. Read for every `cancelled` check
    on the head with a workflow run behind it that is not fail-fast
    collateral; one whose log could not be read is left out, and its run
    stays UNKNOWN as before."""
    dropped = {id(c) for c in canceled_check.collateral(runs, limits)}
    found: dict = {}
    for check in runs or ():
        if (not isinstance(check, dict) or canceled_check.is_review(check)
                or check.get("conclusion") != canceled_check.CANCELLED
                or canceled_check.run_of(check) is None or id(check) in dropped):
            continue
        name = check.get("name") or f"job {check.get('id')}"
        text, why = _read_job_log(check)
        if text is None:
            print(f"canceled-check: PR #{pr['number']} the log of {name!r} "
                  f"could not be read ({why}) — its run stays unknown this sweep")
            continue
        tests = canceled_check.failed_tests(text)
        found[check.get("id")] = tests
        if tests:
            print(f"canceled-check: PR #{pr['number']} {name!r} was canceled "
                  f"after {len(tests)} test(s) had already failed — counted as "
                  f"a failure, not a cancellation: {', '.join(tests)}")
    return found


def _read_run_workflow(run: dict) -> tuple[str | None, str, str | None]:
    """The text of the run's own workflow file at its head commit, as (text,
    the file's path, why it could not be read) — the Contents API, raw, read
    the way the run itself was (DRE-8817). An empty answer is a failed read:
    a workflow file is never empty."""
    path = str(run.get("path") or "").split("@", 1)[0]
    head = str(run.get("head_sha") or "")
    if not path or not head:
        return None, path or "(no path)", "the run record names no workflow file or head"
    out, detail = _actions_read((
        "api", "-H", "Accept: application/vnd.github.raw",
        f"repos/{REPO}/contents/{urllib.parse.quote(path)}?ref={head}"))
    if detail is not None or not out:
        return None, path, detail or "the Contents read answered nothing"
    return out, path, None


def _runner_gate(pr: dict, run_id, run: dict) -> runner_service.Gate:
    """Whether re-running `run` would send a job back onto the runner service
    it just had a hang, an out-of-memory kill or a lost runner on (DRE-8817).
    Asked by `canceled_check.decide` only for a run it would re-run. Reads,
    in order and only as far as the answer needs: the run's workflow file
    (which column its jobs read), its attempt-1 jobs, each failed or canceled
    job's annotations, and the log of a failed job whose annotations name no
    bad end. Any read that fails is `runner_service.unread`, naming it."""
    text, path, why = _read_run_workflow(run)
    if text is None:
        return runner_service.unread(f"the workflow file {path} could not be read ({why})")
    column, column_why = runner_service.read_column(text)
    if column is None:
        print(f"canceled-check: PR #{pr['number']} run {run_id} — {path}: "
              f"{column_why}, so it reads no single runner column and re-runs as before")
        return runner_service.gate((), None, {})
    out, detail = _actions_read((
        "api", f"repos/{REPO}/actions/runs/{run_id}/attempts/1/jobs?per_page=100"))
    try:
        jobs = (json.loads(out) or {}).get("jobs") if detail is None and out else None
    except (ValueError, AttributeError):
        jobs = None
    if not isinstance(jobs, list):
        return runner_service.unread(
            f"the jobs of run {run_id} attempt 1 could not be read "
            f"({detail or 'no jobs in the answer'})")
    failed = []
    for job in jobs:
        if not isinstance(job, dict) or job.get("conclusion") not in runner_service.FAILED:
            continue
        name = job.get("name") or f"job {job.get('id')}"
        notes = gh("api", f"repos/{REPO}/check-runs/{job.get('id')}/annotations?per_page=100")
        try:
            notes = json.loads(notes) if notes else None
        except ValueError:
            notes = None
        if not isinstance(notes, list):
            return runner_service.unread(f"the annotations of {name!r} could not be read")
        end = runner_service.bad_end(job, notes)
        if end is None and job.get("conclusion") == "failure":
            log, why = _read_job_log(job)
            if log is None:
                return runner_service.unread(f"the log of {name!r} could not be read ({why})")
            end = runner_service.bad_end(job, notes, log)
        failed.append((job, end))
    return runner_service.gate(failed, column, runner_service.columns_from_env(os.environ))


def _tend_canceled_runs(pr: dict, sha: str, unknown: dict) -> bool:
    """Re-run, or tell once, each workflow run on `pr`'s head that holds a
    canceled check (DRE-3072). The rule is `canceled_check`'s; the reads and
    writes are here, in the shape `rerun_runner_lost_ci` gave them (DRE-5901):
    the run is read on GH_DISPATCH_TOKEN, re-run with `gh run rerun --failed`,
    and a refused re-run is a write failure that turns the sweep red.

    DRE-8817: a run that would be re-run is first asked `_runner_gate`, and
    one whose column still names the service a job just failed on is held —
    said once with `canceled_check.held_receipt` and re-run on a
    later pass inside `canceled_check.HELD_HOURS` once the column has moved.
    A gate read that fails re-runs nothing and posts nothing on this pass.

    Returns False when a re-run was refused, so the caller sends no fix agent
    for this pull request on this pass."""
    worker = [{"body": c.get("body") or "", "createdAt": c.get("createdAt")}
              for c in pr.get("comments", []) if is_worker_bot_comment(c)]
    now = datetime.now(UTC)
    ok = True
    for run_id, checks in unknown.items():
        run = None
        if run_id is not None:
            out, detail = _actions_read(("api", f"repos/{REPO}/actions/runs/{run_id}"))
            try:
                run = json.loads(out) if detail is None and out else None
            except ValueError:
                run = None
            if not isinstance(run, dict):
                run = None
                _degrade("canceled-check", f"run {run_id} on PR #{pr['number']}",
                         detail or "the Actions read answered nothing",
                         then="re-running nothing for it this sweep")
        jobs = canceled_check.canceled_jobs(checks)
        step = canceled_check.decide(
            run_id, run, sha, worker, now=now,
            gate=(lambda r=run, i=run_id: _runner_gate(pr, i, r)))
        print(f"canceled-check: PR #{pr['number']} {step.action} — {step.why} "
              f"({', '.join(jobs)}); no fix agent for it")
        if step.action == "rerun":
            limit = _canceled_job_limit(checks)
            try:
                gh_dispatch("run", "rerun", str(run_id), "--failed", "--repo", REPO)
            except ReconcileWriteError as e:
                ok = False
                _write_failures.append(
                    f"canceled-check: re-running run {run_id} on PR "
                    f"#{pr['number']} was refused: {e}")
                print(f"ERROR: canceled-check: re-running run {run_id} on PR "
                      f"#{pr['number']} was refused ({e}) — tried again next "
                      "sweep, and no fix agent", file=sys.stderr)
                continue
            _post_pr_note(pr["number"], pipeline_act.receipt(
                canceled_check.RERUN_ACT,
                canceled_check.rerun_receipt(pr["number"], sha, run_id, jobs, limit)))
        elif step.action == "tell":
            _post_pr_note(pr["number"], pipeline_act.receipt(
                canceled_check.AGAIN_ACT,
                canceled_check.again_receipt(pr["number"], sha, run, jobs)))
        elif step.action == "held":
            _post_pr_note(pr["number"], pipeline_act.receipt(
                canceled_check.AGAIN_ACT,
                canceled_check.held_receipt(pr["number"], sha, run_id, step.why, now)))
    return ok


def fix_approved_but_red() -> None:
    """Dead-zone repair: a PR with critic APPROVE but a failed CI check has
    no automatic fixer — agent-fix's trigger is a REQUEST_CHANGES comment,
    and the gate (correctly) won't merge red. Dispatch the fix agent for any
    open agent PR in that state whose head is >20 min old (gives medic's
    auto-retry time to clear transient flakes first). Origin: PR #46 sat
    approved-but-red with nothing coming. Skips when a fix run is already
    queued/in_progress (same busy-guard as the conflict sweep).

    DRE-6583: a pull request whose last fix run at its CURRENT head pushed no
    commit (`_no_commit_fix_runs`) is passed over — named in the log, nothing
    posted — and the pass goes on to the next one in listing order. Before
    this, the newest such pull request (bureau-pipeline #918, red on a check
    whose fix lives in another repo) took the one dispatch of every pass, and
    an older approved-but-red pull request (#912) never got a fix run. One
    such line is enough here, deliberately stricter than the fix run's own
    halt at `fix_convergence.HALT_AFTER`: the sweep's reading decides who gets
    the pass's one dispatch, and a run that will halt still spends it.
    A run the critic overtook — its quiet line marked `approved`, DRE-8785 —
    had nothing to fix, so it never passes the head over.

    A proof record is the proof run's, except when it is red on a check
    (DRE-6571): `proof_dispatch.record_red_checks` is the one rule, and the
    sweep holds no copy of it. Such a record is dispatched once per head,
    and the card is told so, once per head.

    A canceled check is not red (DRE-3072): a workflow run holding one is
    re-run once, or told once on a later attempt, and never counted toward a
    fix dispatch — the rule is `canceled_check`'s. Except a check canceled by
    its run's fail-fast after a sibling failed (DRE-6780): it is dropped, and
    the run is red on the failures beside it. And a canceled check whose log
    already shows a failed test (DRE-7018) is a failure, sent the fix agent
    through the same gates as any red check.

    DRE-7617: among the pull requests that pass every guard, the one dispatch
    goes to the one red longest — the oldest `_red_since` time. Walking the
    listing and taking the first, newest first, let a stream of newer red
    pull requests take every free pass (agent-bureau #3953 waited an hour
    behind #3955 and #3956 on 2026-10-18). A tie keeps listing order, and a
    time that cannot be read sorts after every readable one, in listing
    order: it cannot show it has waited, and it is never dropped for that."""
    import proof_dispatch  # noqa: PLC0415 — proof_dispatch imports this module

    # Unreadable answers BUSY (gh_actions_read): the App token 403s on this
    # API, and the old `or "[]"` turned that into "nothing running" — the
    # backoff failed OPEN at every one of these sites.
    if _actions_runs_busy(fix_workflow()):
        return
    prs = json.loads(gh(
        "pr", "list", "--repo", REPO, "--state", "open", "--limit", "30",
        "--json", "number,headRefName,headRefOid,mergeStateStatus,comments",
    ) or "[]")
    eligible: list[tuple[dict, list, list, datetime | None]] = []
    for pr in prs:
        if not card_branch(pr["headRefName"]) or pr.get("mergeStateStatus") == "DIRTY":
            continue
        # qa-bot-authored comments only (DRE-1998): a forged APPROVE must
        # not spawn agent-fix dispatches, and a forged trailing non-APPROVE
        # must not mask a genuine one.
        verdicts = critic_comment_bodies(pr)
        if not verdicts or "VERDICT: APPROVE" not in verdicts[-1]:
            continue
        sha = pr["headRefOid"]
        runs = _head_check_runs(sha)
        if runs is None:
            continue  # unreadable: skip this PR, as an empty read always did
        # DRE-3072: a workflow run holding a `cancelled` check is UNKNOWN, not
        # red — a `failure` beside it included, because a canceled shard turns
        # its summary job red (agent-bureau #3502, 2026-10-09). It is re-run
        # once, or told once on a later attempt, and never sent a fix agent.
        # DRE-6780's one exception: a check canceled AFTER a `failure` in its
        # own run finished, whose annotations name no time limit, is the
        # matrix's fail-fast collateral (agent-bureau #3563, 2026-10-10). It is
        # dropped, the run is red on its failures, and it is neither re-run
        # nor told — the gates below decide the fix dispatch as for any red.
        # DRE-7018: a canceled check whose log already shows a failed test is
        # a failure (bureau-pipeline #1042, 2026-10-11) — red as any other,
        # neither re-run nor told; a log that cannot be read changes nothing.
        limits = _collateral_limits(runs)
        failed_inside = _failed_inside(pr, runs, limits)
        split = canceled_check.split(runs, limits, failed_inside)
        if not _tend_canceled_runs(pr, sha, split.unknown):
            continue  # a refused re-run never falls through to a fix dispatch
        failed = list(dict.fromkeys(
            str(r.get("name") or "") for r in split.red
        ))
        if not failed:
            continue
        if _no_commit_fix_runs(pr):
            print(
                f"approved-but-red: PR #{pr['number']} @{sha[:8]} is red on "
                f"{', '.join(failed)} — the last fix run at this head pushed no "
                "commit, so the fix agent is not sent again until the head "
                "moves; going on to the next (DRE-6583)"
            )
            continue
        commit = json.loads(gh("api", f"repos/{REPO}/git/commits/{sha}") or "{}")
        when = (commit.get("committer") or {}).get("date")
        if not when or age_minutes(when) < 20:
            continue
        # A proof record red on a check is the fix agent's (DRE-6571); on
        # any other branch this is [] and nothing below changes. The rule
        # reads the same logs split did, so a canceled part with a failed
        # test inside stays red there too (DRE-8177).
        red = proof_dispatch.record_red_checks(pr, runs, failed_inside)
        eligible.append((pr, failed, red, _red_since(split.red)))
    # DRE-7617: longest red first. `sorted` is stable, so a tie and every
    # unreadable time keep listing order. The guards below read Linear or
    # post, so they are asked in this order and stop at the first dispatch.
    eligible.sort(key=lambda e: (e[3] is None, e[3] or datetime.min.replace(tzinfo=UTC)))
    for pr, failed, red, since in eligible:
        if fix_dispatch_blocked(pr, red_checks=red):
            continue  # human-parked card (DRE-2024) — the loop is over
        if fix_agent_absent_hold(pr):
            return  # no fix agent in this repo — a person is told once (DRE-4378)
        if red and not _record_red_untold(pr, red):
            continue
        waited = "" if since is None else (
            f", red for {int((datetime.now(UTC) - since).total_seconds() // 60)} min")
        print(f"approved-but-red: PR #{pr['number']} has APPROVE + {len(failed)} "
              f"failed check(s){waited} — dispatching fix agent")
        gh_dispatch("workflow", "run", fix_workflow(), "--repo", REPO,
                    "-f", f"pr_number={pr['number']}")
        if red:
            _tell_record_red(pr, red)
        return  # one dispatch per sweep; the busy-guard handles the rest


def _red_since(checks) -> datetime | None:
    """When a head went red (DRE-7617): the latest `completed_at` among its
    failed check runs, the ones `fix_approved_but_red` already read. None when
    there is none, or any one of them carries no time or one that will not
    parse — the latest cannot be known then, and the caller orders it last."""
    latest = None
    for check in checks or ():
        try:
            at = datetime.fromisoformat(str(check.get("completed_at") or "").replace("Z", "+00:00"))
        except ValueError:
            return None
        if at.tzinfo is None:
            return None
        latest = at if latest is None or at > latest else latest
    return latest


WORKER_BOT_LOGIN = "agent-bureau-bot"


def is_worker_bot_comment(comment: dict) -> bool:
    """True iff the PR comment was authored by the WORKER bot App — the
    identity agent-fix's Report step posts with. Same login-shape tolerance
    as is_qa_bot_comment: `gh pr list --json comments` is GraphQL-backed and
    carries no "[bot]" suffix; the suffix is stripped so either shape
    matches. Same literal-login rationale too (reconcile never re-mints a
    token just to learn its own slug; a rename fails CLOSED — no dispatch)."""
    login = (comment.get("author") or {}).get("login") or ""
    return login.removesuffix("[bot]") == WORKER_BOT_LOGIN


#: The fleet's own worker bots: the four slots of the dispatch pool
#: (`dispatch_pool.py`, DRE-2013). An explicit list, never a pattern: the
#: GraphQL comment shape carries no `[bot]` suffix, so `agent-bureau-bot-<n>`
#: would also admit a person's account named that way. A fifth slot is added
#: here (DRE-7510).
WORKER_BOT_POOL_LOGINS = (
    WORKER_BOT_LOGIN,
    f"{WORKER_BOT_LOGIN}-2",
    f"{WORKER_BOT_LOGIN}-3",
    f"{WORKER_BOT_LOGIN}-4",
)


def is_worker_pool_comment(comment: dict) -> bool:
    """True iff the PR comment was authored by ANY slot of the worker pool.

    DRE-7510. `is_worker_bot_comment` matches slot 1 alone, so a
    `crashed-review-redispatch` receipt written by `agent-bureau-bot-2/3/4`
    never counted toward its head's cap: PR #981 carried seven at one head.
    Read only for that receipt — every other tag still counts slot 1 alone.
    Anyone outside the four (a person, the qa-bot, a look-alike) stays
    invisible, the DRE-1998 rule."""
    login = (comment.get("author") or {}).get("login") or ""
    return login.removesuffix("[bot]") in WORKER_BOT_POOL_LOGINS


def retry_dead_fix_runs() -> None:
    """DRE-2018: re-dispatch the fix agent for a PR whose last fix run died
    of a model/API error (is_error — an outage, not an agent failure), or
    (DRE-2312) ran out of turns before it could push.

    A dying fix run pushes nothing, and the qa-bot's REQUEST_CHANGES comment
    that triggered it is consumed — nothing event-driven ever re-fires
    agent-fix for that PR (the medic does not watch Agent Fix; merge-gate
    dispatches it only for merge conflicts), so the PR would stall in In Review
    forever. agent-fix's Report step posts a retry marker instead of parking;
    this sweep is the promised retry.

    Dispatch iff the NEWEST worker-bot comment on the PR carries one of
    fix_dead_run.RETRY_MARKERS: any later fix outcome (pushed / blocked /
    held) posts a newer worker-bot comment and switches the sweep off. The
    caps live in agent-fix's Report step — the death after
    fix_dead_run.RETRY_CAP, and the second turn exhaustion (DRE-2312), each
    post a hold WITHOUT any marker — so the sweep stays dumb. Non-worker authors are invisible —
    a planted marker must not spawn fix runs (DRE-1995/1998 discipline).
    Skips DIRTY PRs (unstick_conflicts owns those) and backs off while a fix
    run is queued/in_progress; one dispatch per sweep, like
    fix_approved_but_red.

    A lost machine (DRE-6572, fix_dead_run.RUNNER_LOST_TAG) is dispatched only
    once its marker is RUNNER_LOST_WAIT_MINUTES old: RunsOn retries the same
    run by itself a few minutes after the attempt ends, and by the wait that
    retry is in progress (the busy guard stands down) or has posted a newer
    worker-bot comment (the marker is no longer the newest)."""
    # Unreadable answers BUSY (gh_actions_read): the App token 403s on this
    # API, and the old `or "[]"` turned that into "nothing running" — the
    # backoff failed OPEN at every one of these sites.
    if _actions_runs_busy(fix_workflow()):
        return
    prs = json.loads(gh(
        "pr", "list", "--repo", REPO, "--state", "open", "--limit", "30",
        # headRefOid since DRE-4378: the no-fix-agent hold binds the head it
        # was said about, so a new commit is told again and this one is not.
        "--json", "number,headRefName,headRefOid,mergeStateStatus,comments",
    ) or "[]")
    for pr in prs:
        if not card_branch(pr["headRefName"]) or pr.get("mergeStateStatus") == "DIRTY":
            continue
        worker = [c for c in pr.get("comments", []) if is_worker_bot_comment(c)]
        newest = (worker[-1].get("body") or "") if worker else ""
        if not newest or not any(t in newest for t in fix_dead_run.RETRY_MARKERS):
            continue
        if fix_dead_run.RUNNER_LOST_TAG in newest:
            # DRE-6572: RunsOn starts its own retry of the same run minutes
            # after the attempt ends, and the busy guard cannot see a retry
            # that has not started. Wait it out; an unreadable timestamp waits.
            when = worker[-1].get("createdAt")
            if not when or age_minutes(when) < fix_dead_run.RUNNER_LOST_WAIT_MINUTES:
                print(f"dead fix run: PR #{pr['number']} lost its machine — "
                      f"waiting {fix_dead_run.RUNNER_LOST_WAIT_MINUTES} minutes "
                      "for the runner's own retry")
                continue
        if fix_dispatch_blocked(pr):
            continue  # human-parked card (DRE-2024) — the loop is over
        if fix_agent_absent_hold(pr):
            return  # no fix agent in this repo — a person is told once (DRE-4378)
        if fix_dead_run.TURN_CAP_TAG in newest:
            why = "ran out of turns"
        elif fix_dead_run.RUNNER_LOST_TAG in newest:
            why = "lost its machine"
        else:
            why = "died of a model/API error"
        print(
            f"dead fix run: PR #{pr['number']} last fix run {why} — "
            f"re-dispatching fix agent"
        )
        gh_dispatch("workflow", "run", fix_workflow(), "--repo", REPO,
                    "-f", f"pr_number={pr['number']}")
        return  # one dispatch per sweep; the busy-guard handles the rest


def redispatch_standing_verdicts() -> None:
    """DRE-3130: re-dispatch the fix agent for a PR carrying a REQUEST_CHANGES
    verdict on its current head that nobody is working — or, since DRE-5230,
    a Verifier FAIL on it, which DRE-5229 made a fix-loop trigger and the
    same eviction can strand.

    The fourth fix-loop recovery route, beside fix_approved_but_red,
    retry_dead_fix_runs and restart_answered_blockers, and it covers the case
    none of them can see: the verdict's OWN trigger never produced a run. On
    portico PR #407 (DRE-3004) GitHub cancelled the qa-bot's trigger while it
    was still pending (the DRE-2810 eviction), so there was no dead run to
    retry, no blocker to answer and no APPROVE to reconcile — just a verdict
    with nothing coming. The sweep printed the right diagnosis every fifteen
    minutes for ten hours and a person eventually ran `gh workflow run
    agent-fix.yml -f pr_number=407` by hand. A detector that only prints
    (DRE-2564).

    It reads the PULL REQUEST, never the eviction report and never the run
    listing: a route that fires on a detector's output can only be as right as
    the detector, and the PR's own thread is the thing the fix job itself
    reads. All of these must hold:

      * the newest qa-bot-authored QA Critic comment carries
        `VERDICT: REQUEST_CHANGES` and BINDS THE CURRENT HEAD SHA — read
        through merge_gate's own grammar, so a quoted verdict in prose is
        inert and a forged one is invisible (DRE-1998: a forged verdict must
        not spawn dispatches) — OR the newest qa-bot-authored QA Verifier
        comment (verifier_comments) carries `VERDICT: FAIL` bound to the
        current head, read the same way. Each verdict is judged by every
        rule below on its own; either one standing is one dispatch;
      * NO worker-bot comment is newer than that verdict. A fix attempt, a
        hold, a retry marker, DRE-2813's no-work notice — every one of them
        means the loop already moved, and this sweep stays quiet;
      * the verdict is older than 20 minutes. The fix run normally starts
        within seconds of the verdict, so a fresh verdict is not a stalled
        one. A literal, matching fix_approved_but_red — DRE-3129 owns the
        eviction window constant and this route never reads it;
      * the fix budget still has room, decided by fix_budget — the same
        reading the fix job's own gate makes, so the sweep can never dispatch
        a run that will refuse to work.

    Self-disarming is the whole safety story: the dispatch posts a worker-bot
    receipt, which is newer than the verdict, so the same verdict can never be
    dispatched twice. DIRTY PRs are left to unstick_conflicts, a human-parked
    card stands the route down (DRE-2024), the fix lane's busy-guard backs it
    off, and it is one dispatch per sweep — the house pattern, to the letter.
    """
    # Unreadable answers BUSY (gh_actions_read): the App token 403s on this
    # API, and the old `or "[]"` turned that into "nothing running" — the
    # backoff failed OPEN at every one of these sites.
    if _actions_runs_busy(fix_workflow()):
        return
    prs = json.loads(gh(
        "pr", "list", "--repo", REPO, "--state", "open", "--limit", "30",
        "--json", "number,headRefName,headRefOid,mergeStateStatus,comments",
    ) or "[]")
    for pr in prs:
        if not card_branch(pr["headRefName"]) or pr.get("mergeStateStatus") == "DIRTY":
            continue
        comments = pr.get("comments") or []
        standing = None
        for verdicts, marker, token in (
            (critic_comments(pr), merge_gate.CRITIC_MARKER, "REQUEST_CHANGES"),
            (verifier_comments(pr), merge_gate.VERIFIER_MARKER, "FAIL"),
        ):
            if not verdicts:
                continue
            newest = verdicts[-1]
            line = merge_gate.first_line(newest.get("body") or "")
            if merge_gate.verdict_token(line, marker) != token:
                continue
            # The CURRENT head only — no content carry. A verdict that binds
            # an older commit was written about code this PR no longer
            # proposes, and qa-review / verify own the next word on it.
            if merge_gate.verdict_sha(line) != (pr.get("headRefOid") or ""):
                continue
            at = next((i for i, c in enumerate(comments) if c is newest), -1)
            if any(is_worker_bot_comment(c) for c in comments[at + 1:]):
                continue  # the loop already spoke about this verdict
            when = newest.get("createdAt")
            # 20 minutes, the fix_approved_but_red literal. An unreadable
            # timestamp is not an old one (DRE-2034) — it waits for the next
            # sweep.
            if not when or age_minutes(when) < 20:
                continue
            standing = token
            break
        if standing is None:
            continue
        # The budget, in the fix job's own shape. The GraphQL listing above
        # already proved this thread has comments, so an EMPTY REST read is
        # unreadable rather than empty — and a fabricated fresh budget is how
        # a dispatch burst starts.
        thread = _pr_thread(pr["number"])
        if not thread:
            print(
                f"evicted-verdict: PR #{pr['number']} thread unreadable — "
                "not dispatching on an unread budget"
            )
            continue
        if fix_budget.decide(thread, WORKER_REST_LOGIN, mode="fix").action != "run":
            continue  # no attempt left to spend; the hold path owns it
        if fix_dispatch_blocked(pr):
            continue  # human-parked card (DRE-2024) — the loop is over
        if fix_agent_absent_hold(pr):
            return  # no fix agent in this repo — a person is told once (DRE-4378)
        age = int(age_minutes(when))
        print(
            f"evicted-verdict: PR #{pr['number']} has a standing "
            f"{standing} on {pr['headRefOid']} from {age}m ago with no "
            "fix run — re-dispatching fix agent"
        )
        gh_dispatch("workflow", "run", fix_workflow(), "--repo", REPO,
                    "-f", f"pr_number={pr['number']}")
        _post_pr_note(pr["number"], pipeline_act.receipt("fix-loop-restarted", (
            "🔁 The reconcile sweep re-dispatched the fix agent (DRE-3130). "
            "This pull request has carried a blocking verdict (the critic's "
            "REQUEST_CHANGES or the Verifier's FAIL) on its "
            f"current head for {age} minutes with no fix run working it, so "
            "the run that verdict should have started never arrived — most "
            "often because GitHub cancelled the trigger while it was pending "
            "(DRE-2810). Nothing is needed from you. One dispatch per "
            "verdict: this note is newer than the verdict, so the sweep will "
            "not do it again until the critic or the Verifier speaks next."
        )))
        return  # one dispatch per sweep; the busy-guard handles the rest


#: What the sweep's send-back receipt carries for a head (DRE-9123): its first
#: line opens `🔁 regate @<head>:`, the once-per-head key.
REGATE_KEY = "regate"
#: How long an approved, verified, green, CLEAN head may stay unmerged after
#: its last check finished before the sweep sends it back to the gate. The
#: gate merges such a head within a minute of the wake its last check raises,
#: so fifteen minutes is a wake that never came, not a slow one.
REGATE_MINUTES = int(os.environ.get("REGATE_MINUTES", "15"))


#: How far either side of the first receipt the gate run its dispatch started
#: is looked for (DRE-9205). The dispatch goes out seconds before the receipt
#: is posted; any regate passed REGATE_MINUTES of quiet before it, so nothing
#: else this close is the same head's.
REGATE_RUN_WINDOW_MINUTES = 5

#: The gate's last `decision=` / `reason=` lines in a run log, and its wait on
#: a fix run in `stranded_fix.lane_refusal`'s own words — the reading
#: `hygiene_prs_held` makes of the same log (DRE-9205).
_GATE_DECISION_LINE = re.compile(r"(?:^|\s)decision=([a-z_]+)\s*$")
_GATE_REASON_LINE = re.compile(r"(?:^|\s)reason=(.*)$")
_GATE_FIX_WAIT = re.compile(r"Agent Fix run (\d+) is queued or running FOR #(\d+)\b")


def _regate_receipt_opener(head: str) -> str:
    return f"🔁 {REGATE_KEY} @{head}:"


def _regate_again_opener(head: str) -> str:
    """The second, and last, send-back's opener for a head (DRE-9205)."""
    return f"🔁 {REGATE_KEY} @{head} again:"


def _regate_receipts(pr: dict, head: str) -> tuple[dict | None, bool]:
    """The head's first regate receipt, or None, and whether it has been
    sent back the second time. Only the worker pool's receipts count."""
    first, again = None, False
    opener, again_opener = _regate_receipt_opener(head), _regate_again_opener(head)
    for c in pr.get("comments") or []:
        if not is_worker_pool_comment(c):
            continue
        line = merge_gate.first_line(c.get("body") or "")
        if line.startswith(again_opener):
            again = True
        elif line.startswith(opener) and first is None:
            first = c
    return first, again


def _gate_waited_on_fix(log: str, number: int) -> int | None:
    """The Agent Fix run a gate run's log says it waited on for THIS pull
    request — the last `decision=` is `wait` and the last `reason=` names
    the run FOR #number — or None."""
    decision = reason = None
    for line in (log or "").splitlines():
        if (m := _GATE_DECISION_LINE.search(line)):
            decision = m.group(1)
        elif (m := _GATE_REASON_LINE.search(line)):
            reason = m.group(1).strip()
    match = _GATE_FIX_WAIT.search(reason or "") if decision == "wait" else None
    if match is None or int(match.group(2)) != int(number):
        return None
    return int(match.group(1))


def _regate_again_reason(pr: dict, receipt: dict) -> str | None:
    """Why a head already sent back once goes back the second time, or None
    (DRE-9205).

    On 2026-11-04 the regate's own comment on agent-bureau #4725 woke an
    Agent Fix run, the gate run that regate dispatched answered `wait` on it
    (DRE-4486), and the fix run finished `skipped` three minutes later.
    Nothing woke the gate again, and #4725 waited 24 minutes for the
    stuck-work sweep.

    So: among the gate's dispatched runs within REGATE_RUN_WINDOW_MINUTES of
    the first receipt, every one finished, and one printed `decision=wait` on
    an Agent Fix run FOR this pull request; that fix run has finished. The
    caller holds the head to the receipt's, so the fix run pushed nothing.
    Any read that fails, or a fix run still queued or running, is None —
    the next sweep looks again."""
    number = pr["number"]
    at = datetime.fromisoformat(receipt["createdAt"].replace("Z", "+00:00"))
    window = timedelta(minutes=REGATE_RUN_WINDOW_MINUTES)
    lo, hi = at - window, at + window
    stamp = "%Y-%m-%dT%H:%M:%SZ"
    out = gh_actions_read(
        "api", f"repos/{REPO}/actions/workflows/{gate_workflow()}/runs"
        f"?event=workflow_dispatch&created={lo.strftime(stamp)}..{hi.strftime(stamp)}"
        "&per_page=100")
    try:
        runs = json.loads(out).get("workflow_runs") if out else None
    except (ValueError, AttributeError):
        runs = None
    if not isinstance(runs, list):
        print(f"regate: PR #{number} the gate's runs after its first send-back "
              "could not be read — not sending it back on an unread run")
        return None
    near = sorted((r for r in runs if r.get("created_at") and lo <= datetime.fromisoformat(
        r["created_at"].replace("Z", "+00:00")) <= hi), key=lambda r: r["created_at"])
    if any(r.get("status") != "completed" for r in near):
        return None  # the gate is still looking
    for run in near:
        log = gh_actions_read("run", "view", str(run.get("id")), "--repo", REPO, "--log")
        if not log:
            print(f"regate: PR #{number} gate run {run.get('id')}'s log could not "
                  "be read — not sending it back on an unread run")
            return None
        fix_id = _gate_waited_on_fix(log, number)
        if fix_id is not None:
            gate_id = run.get("id")
            break
    else:
        return None  # the gate's run waited on no fix run for this pull request
    out = gh_actions_read("run", "view", str(fix_id), "--repo", REPO,
                          "--json", "status,conclusion,updatedAt")
    try:
        fix = json.loads(out) if out else None
    except ValueError:
        fix = None
    if not isinstance(fix, dict):
        print(f"regate: PR #{number} Agent Fix run {fix_id} could not be read — "
              "not sending it back on an unread run")
        return None
    if fix.get("status") != "completed" or not fix.get("updatedAt"):
        print(f"regate: PR #{number} the gate's run {gate_id} waits on Agent Fix "
              f"run {fix_id}, still {fix.get('status') or 'unknown'} — the sweep "
              "looks again once it finishes")
        return None
    return (f"the gate's run {gate_id} waited on Agent Fix run {fix_id}, which "
            f"finished `{fix.get('conclusion') or 'none'}` at "
            f"{_pt(fix['updatedAt'])} with no new commit on this head, so the "
            "gate evaluates it once more, the last time for this head (DRE-9205)")


def refresh_pending(pr: dict) -> bool:
    """True when the merge gate's newest note on the pull request is one a
    branch write of its own left (DRE-9123): a refresh, or the out-of-date
    update, opening with merge_gate.REFRESH_NOTE_OPENER. The gate updated
    the branch and stopped without merging, and that note is its ask to be
    evaluated again once the new head's checks finish. Any later gate note —
    a decline, a hold — means it has looked again and spoken, and the ask is
    kept. Only the qa-bot's notes count (DRE-1998)."""
    for c in reversed(pr.get("comments") or []):
        line = merge_gate.first_line(c.get("body") or "")
        if is_qa_bot_comment(c) and merge_gate.GATE_NOTE_MARK in line:
            return line.startswith(merge_gate.REFRESH_NOTE_OPENER)
    return False


def _head_workflow_runs(sha: str) -> list[dict] | None:
    """The head's workflow runs, the gate's own condition 1 record — or None
    when the read fails, which condition 1 waits on (DRE-5045)."""
    out = gh_actions_read("api", f"repos/{REPO}/actions/runs?head_sha={sha}&per_page=100")
    if not out:
        return None
    try:
        runs = json.loads(out).get("workflow_runs")
    except (ValueError, AttributeError):
        return None
    return runs if isinstance(runs, list) else None


def _regate_reason(pr: dict) -> str | None:
    """Why this pull request goes back to the merge gate now, or None.

    The cheap reads first, off the listing: an `agent/` branch, open, not a
    draft, its whole thread read, CLEAN, no receipt for this head yet, the
    critic's newest word APPROVE and the Verifier's, when it has spoken,
    PASS or SKIP. Then the head's check runs and workflow runs, judged by
    the gate's own condition 1 (`merge_gate.precheck`): every gating check
    finished green and no CI run still going. Then the time: a head the gate
    refreshed goes back as soon as that holds, any other once its last check
    finished more than REGATE_MINUTES ago. Then, because it can cost two
    reads, the APPROVE must bind this head — by sha, or carried by content
    exactly as the gate carries it (`verdict_bound`). A head sent back once
    already goes back only by `_regate_again_reason`, last because it reads
    run logs; a head sent back twice never again (DRE-9205)."""
    number, head = pr.get("number"), pr.get("headRefOid") or ""
    if (not card_branch(pr.get("headRefName")) or pr.get("isDraft")
            or pr.get(THREAD_UNREADABLE) or not head
            or pr.get("mergeStateStatus") != "CLEAN"):
        return None
    receipt, again = _regate_receipts(pr, head)
    if again:
        return None  # sent back twice for this head — never a third time
    verdicts = critic_comments(pr)
    if not verdicts or merge_gate.verdict_token(
            merge_gate.first_line(verdicts[-1].get("body") or ""),
            merge_gate.CRITIC_MARKER) != "APPROVE":
        return None
    checked = verifier_comments(pr)
    if checked and merge_gate.verdict_token(
            merge_gate.first_line(checked[-1].get("body") or ""),
            merge_gate.VERIFIER_MARKER) not in ("PASS", "SKIP"):
        return None
    checks = _head_check_runs(head)
    if checks is None:
        print(f"regate: PR #{number} check runs at {head[:8]} could not be "
              "read — not sending it back on an unread head")
        return None
    runs = _head_workflow_runs(head)
    if merge_gate.precheck(checks, runs, pr.get("mergeStateStatus") or "",
                           pr.get("headRefName") or "") is not None:
        return None  # a check red or running, or the runs unread: condition 1 waits
    counted, _ = merge_gate.gating_check_runs(checks, runs)
    finished = [c.get("completed_at") for c in counted if c.get("completed_at")]
    if not finished:
        return None
    last = max(finished, key=lambda at: datetime.fromisoformat(at.replace("Z", "+00:00")))
    idle = int(age_minutes(last))
    refreshed = refresh_pending(pr)
    if not refreshed and idle < REGATE_MINUTES:
        return None
    if not verdict_bound(pr):
        return None  # the APPROVE is for code this head no longer proposes
    if receipt is not None:
        return _regate_again_reason(pr, receipt)
    if refreshed:
        return (f"the gate refreshed this branch and stopped without merging, "
                f"and every check on the new head finished green at {_pt(last)} "
                "with the critic's APPROVE standing, so the gate evaluates it "
                "again now (DRE-9123)")
    return (f"approved, verified, green and CLEAN, and still unmerged {idle} "
            f"minutes after its last check finished at {_pt(last)}, so the "
            "gate evaluates it again (DRE-9123)")


def regate_green_unmerged() -> None:
    """DRE-9123: send an approved, verified, green, CLEAN pull request the
    merge gate has not merged back to the gate, once per head.

    On 2026-11-03 the gate refreshed agent-bureau #4639 and #4641 from `main`
    for new tests (DRE-6871) at 7:56 AM PT. Every check on the new heads was
    green by about 8:04, the critic's APPROVE carried and the Verifier's
    check passed, both read CLEAN — and no gate run evaluated either again.
    The gate's next look hangs on a wake from the last check's completion,
    and those green checks raised none that reached it. Four sweeps between
    8:22 and 9:01 left them alone: the review lane's own gate nudge waits for
    the card to sit idle two hours. A person merged both at 9:19, 75 minutes
    after they went green.

    The rule is `_regate_reason`'s. A head the gate refreshed goes back as
    soon as its checks finish green — the gate's refresh note is its ask to
    be evaluated again (`refresh_pending`) — and any other head once its last
    check finished more than REGATE_MINUTES ago. One dispatch per head: the
    dispatch posts one `🔁 regate @<head>:` line on the pull request naming
    why, and a head carrying it is not dispatched again while that gate run
    is in flight. After it, one exception (DRE-9205): when that gate run
    answered `wait` on an Agent Fix run that has since finished with the
    head unchanged — #4725's, which the regate's own comment woke — the
    head goes back once more under one `🔁 regate @<head> again:` line
    naming the fix run, and never a third time. A new head starts again. A
    dispatch that does not go through posts nothing and is recorded, so the
    next sweep tries again. One summary line per sweep, including one that
    finds nothing."""
    prs = _open_pr_listing()
    if prs is None:
        print("regate: the open pull requests could not be read")
    candidates = dispatched = 0
    for pr in prs or []:
        why = _regate_reason(pr)
        if not why:
            continue
        candidates += 1
        number, head = pr["number"], pr["headRefOid"]
        opener = (_regate_again_opener(head) if _regate_receipts(pr, head)[0]
                  else _regate_receipt_opener(head))
        print(f"regate: PR #{number} @{head[:8]} sent back to the merge gate — {why}")
        if _nudge(gate_workflow(), number):
            dispatched += 1
            _post_pr_note(number, f"{opener} PR #{number} "
                                  f"sent back to the merge gate — {why}.")
    print(f"regate: {candidates} candidate(s), {dispatched} dispatched")


#: The head a committed-not-pushed marker names on its first line, in
#: DRE-6351's grammar (`fix_budget.committed_not_pushed_body`).
COMMITTED_HEAD_RE = re.compile(r"head still at ([0-9a-f]{8})\b")


def redispatch_committed_not_pushed() -> None:
    """DRE-6352: restart the fix loop, once, for a PR whose last fix run
    finished its fix, committed it, could not push it — and whose delivery
    never landed.

    The fifth fix-loop recovery route, beside fix_approved_but_red,
    retry_dead_fix_runs, redispatch_standing_verdicts and
    restart_answered_blockers, and it follows the standing-verdict route to
    the letter. All four of those read the newest worker-bot comment as the
    loop's last word. That is right for a push, a blocker or a hold, and wrong
    for DRE-6351's committed-not-pushed marker: the Report handed
    the commits to the `deliver-rescue` follow-up, and if that never lands
    (its dispatch 403s, the job fails, the patch does not apply) the PR sits
    with a blocking verdict, a newer worker-bot comment and no run coming.
    DRE-4883 waited twenty-five minutes on exactly that for a person.

    All of these must hold:

      * the newest worker-bot comment carries
        fix_dead_run.COMMITTED_NOT_PUSHED_TAG on its FIRST line — a quoted
        marker is not one, and only the worker bot's count (DRE-1995);
      * the PR's head still starts with the `head still at <sha8>` that line
        names. A moved head means the delivery landed (or someone pushed),
        and the push-triggered review owns the next word;
      * the marker is older than COMMITTED_NOT_PUSHED_WAIT_MINUTES. The
        delivery job's ceiling is ten minutes, so thirty is a finished
        attempt, not a slow one. An unreadable timestamp waits (DRE-2034);
      * no more than COMMITTED_NOT_PUSHED_RESTARTS worker-bot markers stand
        for that head, counted over the REST thread by
        fix_dead_run.committed_not_pushed_markers — the bound. A lost push
        spends no `🔧 Fix attempt` and leaves no critic verdict, so neither
        fix_budget nor fix_convergence can stop a push refused every time.
        The Report posts a marker only under the cap and parks the card with
        the real reason at it; this route reads the same constant and never
        dispatches past it. A thread at the cap is counted, never parked here;
      * fix_budget.decide says `run`, the card is not human-parked, the fix
        lane is not busy and the repo has a fix agent.

    Self-disarming, like its sibling: the `fix-loop-restarted` receipt is a
    newer worker-bot comment, so the same marker is never dispatched twice.
    One dispatch per sweep, and one summary line per sweep — including a
    sweep that finds nothing — so the log shows the route ran.
    """
    tag = fix_dead_run.COMMITTED_NOT_PUSHED_TAG
    wait = fix_dead_run.COMMITTED_NOT_PUSHED_WAIT_MINUTES
    restarts = fix_dead_run.COMMITTED_NOT_PUSHED_RESTARTS
    candidates = waiting = capped = dispatched = 0
    # The sweep's one open-PR listing (the same thirty, a superset of the
    # fields): read once for every PR-side backstop, and None — recorded
    # loudly by the listing itself — when it could not be read.
    prs = _open_pr_listing()
    if prs is None:
        print("committed-not-pushed: the open pull requests could not be read")
    busy = None  # asked once, and only when a pull request is due a dispatch
    for pr in prs or []:
        if not card_branch(pr["headRefName"]) or pr.get("mergeStateStatus") == "DIRTY":
            continue
        worker = [c for c in pr.get("comments") or [] if is_worker_bot_comment(c)]
        if not worker:
            continue
        newest = worker[-1]
        line = merge_gate.first_line(newest.get("body") or "")
        if tag not in line:
            continue  # the loop's last word is something else
        candidates += 1
        named = COMMITTED_HEAD_RE.search(line)
        head = pr.get("headRefOid") or ""
        if not named:
            print(f"committed-not-pushed: PR #{pr['number']} marker names no "
                  "head — not dispatching on a marker it cannot bind")
            continue
        sha8 = named.group(1)
        if not head.startswith(sha8):
            print(f"committed-not-pushed: PR #{pr['number']} moved past {sha8} "
                  f"to {head[:8]} — the delivery landed; the review owns it")
            continue
        when = newest.get("createdAt")
        if not when or age_minutes(when) < wait:
            waiting += 1
            continue
        # The cap and the budget off the REST thread, in the fix job's own
        # shape. The listing above already proved this thread has comments,
        # so an EMPTY REST read is unreadable rather than empty.
        thread = _pr_thread(pr["number"])
        if not thread:
            print(f"committed-not-pushed: PR #{pr['number']} thread unreadable "
                  "— not dispatching on an uncounted cap")
            continue
        if fix_dead_run.committed_not_pushed_markers(thread, sha8) > restarts:
            capped += 1
            continue  # the Report's park owns it, never this route
        if fix_budget.decide(thread, WORKER_REST_LOGIN, mode="fix").action != "run":
            continue  # no attempt left to spend; the hold path owns it
        if fix_dispatch_blocked(pr):
            continue  # human-parked card (DRE-2024) — the loop is over
        if busy is None:
            # Unreadable answers BUSY (gh_actions_read).
            busy = _actions_runs_busy(fix_workflow())
        if busy:
            break
        if fix_agent_absent_hold(pr):
            break  # no fix agent in this repo — a person is told once (DRE-4378)
        age = int(age_minutes(when))
        print(
            f"committed-not-pushed: PR #{pr['number']} last fix run committed "
            f"and could not push {age}m ago, head still at {sha8} — "
            "restarting the fix loop"
        )
        gh_dispatch("workflow", "run", fix_workflow(), "--repo", REPO,
                    "-f", f"pr_number={pr['number']}")
        dispatched += 1
        _post_pr_note(pr["number"], pipeline_act.receipt("fix-loop-restarted", (
            "🔁 The reconcile sweep re-dispatched the fix agent (DRE-6352). "
            "The last fix run finished its work, but its push never reached "
            f"the branch, and the delivery did not land within {wait} minutes "
            f"— this pull request is still at {sha8}. So the fix loop is being "
            "restarted once, and the next run will redo the fix. Nothing is "
            "needed from you. If that run's push is refused too, its report "
            "parks the card with the reason rather than this sweep restarting "
            "it again."
        )))
        break  # one dispatch per sweep; the busy-guard handles the rest
    print(
        f"committed-not-pushed: {candidates} candidate(s), {waiting} waiting "
        f"on delivery, {capped} at the restart cap, {dispatched} dispatched"
    )


# Answered-blocker restart (DRE-2409). The escalate-by-exception exit door
# only opened halfway: a recognised operator decision reached the NEXT fix
# dispatch, but nothing ever fired one. The REQUEST_CHANGES comment that
# triggers agent-fix is consumed by the run that held, merge-gate dispatches
# only for conflicts, and the card is parked — so both live incidents
# (portico #132 / DRE-2199, agent-bureau #2034 / DRE-2399) needed a hand
# `workflow_dispatch` on top of a correctly-phrased answer. This sweep is the
# missing half: the answer itself restarts the loop.
DECISION_RESTART_TAG = "fix-restart-on-operator-decision"
# The worker bot in REST shape. fix_context reads GitHub's REST payload
# (user.login carries the "[bot]" suffix and user.type says Bot vs User),
# unlike the GraphQL-backed `gh pr list --json comments` the sibling sweeps
# read — which is exactly why this sweep re-fetches the thread over REST
# rather than guessing humanity from a login string.
WORKER_REST_LOGIN = f"{WORKER_BOT_LOGIN}[bot]"


def _post_pr_note(pr_number: int, body: str) -> bool:
    """Post a PR comment as the worker bot (the sweep's default GH_TOKEN).
    A failed post is recorded, never raised — same shape as the dependabot
    receipt: the caller's dispatch already happened."""
    p = subprocess.run(  # nosec B603 B607 — fixed-arg gh call, shell=False
        ["gh", "pr", "comment", str(pr_number), "--repo", REPO, "--body", body],
        capture_output=True, text=True, check=False,
    )
    if p.returncode != 0:
        err = (
            f"PR note on #{pr_number} failed rc={p.returncode}: "
            f"{p.stderr.strip()[:400]}"
        )
        _write_failures.append(err)
        print(f"ERROR: {err}", file=sys.stderr)
        return False
    return True


def _thread_worth_fetching(pr: dict) -> bool:
    """Cheap pre-filter before the per-PR REST fetch: only a PR that already
    shows a fix-loop blocker or ANY mention of the decision phrase can have
    an answer (or a near miss) to find.

    Reads the GraphQL-backed comments the PR list already carries. Fails
    OPEN — a payload with no `comments` key at all is fetched rather than
    skipped, because "we could not see" is not "there is nothing there"."""
    if "comments" not in pr:
        return True
    for c in pr["comments"] or []:
        body = c.get("body") or ""
        if is_worker_bot_comment(c) and body.lstrip().startswith(
            fix_context.BLOCKER_PREFIX
        ):
            return True
        if fix_context.mentions_decision(body):
            return True
    return False


def _pr_thread(pr_number: int) -> list:
    """The PR's comments in REST shape — the payload fix_context parses."""
    raw = gh("api", "--paginate", "--slurp",
             f"repos/{REPO}/issues/{pr_number}/comments?per_page=100")
    try:
        return fix_context.flatten_pages(json.loads(raw or "[]"))
    except (ValueError, json.JSONDecodeError) as e:
        print(f"restart sweep: unreadable thread on PR #{pr_number}: {e}")
        return []


def _review_cap_release_note(number, lane: str) -> str:
    """What `_release_card` says on a card under a live `review-cap-spent`
    stamp, naming the lane the card is in: `In Review` for a card the sweep
    holds there (DRE-9459), `Green Light` for one it parked before that."""
    picked = (f"🔓 Your answer on PR #{number} was picked up — the fix agent is "
              "running on your decision.")
    if lane == "Green Light":
        stays = ("This card stays in Green Light under its hold and comes back "
                 "to In Review on its own when the fix lands as a new head.")
    else:
        stays = (f"This card stays in the {lane or REVIEW_LANE} lane under "
                 "its hold, and the hold lifts on its own when the fix lands "
                 "as a new head.")
    return f"{picked} {stays} Nothing more needed from you."


def _release_card(pr: dict, note: str) -> None:
    """Take the PR's card out of the human queue: the operator HAS acted, so
    leaving needs-human + Triage on it would keep every other repair
    sweep standing down (DRE-2024) and keep the card in the CEO's queue
    claiming it still needs them.

    Except a live review-cap hold (DRE-6247). The sweep holds that card In
    Review under a `review-cap-spent` stamp (DRE-9459) — or parked it in
    Green Light, before DRE-9459 — and the way back is the new head the fix
    pushes: the hygiene lane lifts it there, and it pages only the cards
    carrying the label. Taking the label off here would leave the stamp live
    with nothing to lift it. So the hold's reason is read first, labels,
    lane and comment window in ONE read, and on `review-cap-spent` only the
    note is posted, naming the lane the card is in. Every other
    answer — no label, a bare label, `fix-dispute`, a spent stamp — releases
    exactly as before. In `BUREAU_READ=on` that one read is the door's first
    (DRE-8907); an UNKNOWN, and `off` and `shadow`, read the door's Linear
    copy (`door_reads.linear_cards`, DRE-9308)."""
    card = branch_card(pr.get("headRefName") or "")
    if not card:
        return
    # The dispatch and its receipt already happened; a Linear outage here must
    # be recorded (the run goes red, medic sees it) and must NOT abort the
    # remaining backstops in this sweep.
    try:
        issue = _door_card("release-card", card, comments=linear_ops.COMMENT_WINDOW)
        if issue is None:
            # The copy's window is the same fifty newest comments.
            found = door_reads.linear_cards([card], lops=linear_ops)
            issue = found[0] if found else {}
        reason = hold.reason_of(
            (issue.get("labels") or {}).get("nodes", []),
            card_comment_bodies(issue),
        )
        if reason == "review-cap-spent":
            note = _review_cap_release_note(
                pr.get("number"), (issue.get("state") or {}).get("name") or "")
        else:
            linear_ops.remove_label(card, HOLD_LABEL)
            linear_ops.cmd_advance(card, REVIEW_LANE, PARKED_STATE)
        linear_ops.cmd_comment(card, note)
    except Exception as e:  # noqa: BLE001 — any Linear/transport error
        err = f"releasing {card} after an operator decision failed: {e}"
        _write_failures.append(err)
        print(f"ERROR: {err}", file=sys.stderr)


def _report_decision_near_miss(pr: dict, thread: list) -> None:
    """Fail LOUDLY on a near miss (DRE-2409). A human comment that mentions
    an operator decision but does not parse as one is the exact case that
    burned both incidents — and silence is indistinguishable from "the
    operator has not answered yet". One notice per new near miss: the sweep's
    own notice is a worker-bot comment, so a newer near miss re-arms it."""
    near = fix_context.near_misses(thread, WORKER_REST_LOGIN)
    if not near:
        return
    near_ids = {id(c) for c in near}
    newest = max(i for i, c in enumerate(thread) if id(c) in near_ids)
    told = max(
        (
            i
            for i, c in enumerate(thread)
            if (c.get("user") or {}).get("login") == WORKER_REST_LOGIN
            and fix_context.NEAR_MISS_TAG in (c.get("body") or "")
        ),
        default=-1,
    )
    if newest < told:
        return
    print(
        f"near miss: PR #{pr['number']} has {len(near)} comment(s) that "
        "mention an operator decision but do not parse — saying so on the PR"
    )
    _post_pr_note(pr["number"], fix_context.near_miss_notice(near))


def restart_answered_blockers() -> None:
    """DRE-2409: re-dispatch the fix agent for a held PR whose latest fix-loop
    blocker now carries an operator decision after it.

    The decision is read by fix_context — the SAME predicate the fix agent's
    own thread render uses, so "the sweep saw an answer" and "the fixer sees
    an answer" can never disagree. Everything that grants the answer its
    authority is unchanged: a non-bot human author, on a PR the loop has
    escalated, newer than the critic verdict that escalation is about
    (DRE-3412 — the 🛑 receipt lands seconds to minutes after the verdict an
    operator reads, and anchoring on the receipt discarded every answer
    written in that gap).

    This sweep deliberately does NOT consult fix_dispatch_blocked. The card is
    human-parked precisely BECAUSE the loop escalated, and DRE-2024's gate
    exists to stop identical doomed re-runs — an operator decision is new
    input and the human act that gate is waiting for. Runaway is bounded by
    the receipt instead: the restart posts a worker-bot comment, and the sweep
    only fires when NO worker-bot comment is newer than the decision (bar the
    🛑 receipt for the round being answered, which is the question rather than
    the loop moving), so each answer buys exactly one dispatch (a further
    answer re-arms it).

    The one exception is DRE-2813's no-work notice. That arming rule was
    satisfied in the wrong direction by a hand `workflow_dispatch` on a
    budget-exhausted PR: the run fixed nothing but posted a fresh 🛑 hold, and
    the hold outranked a standing answer, so this sweep stood down forever
    (PR #199, 2026-08-29). The fix job now posts a tagged "I did nothing"
    notice instead of that hold, and fix_context.decision_consumed skips it —
    the loop saying it did not move must not read as the loop moving.

    DIRTY PRs are released but not dispatched — unstick_conflicts owns
    conflicted PRs, and un-parking the card is what lets it act on the next
    sweep. Otherwise the house pattern: back off while a fix run is in flight,
    one dispatch per sweep."""
    # Unreadable answers BUSY (gh_actions_read): the App token 403s on this
    # API, and the old `or "[]"` turned that into "nothing running" — the
    # backoff failed OPEN at every one of these sites.
    if _actions_runs_busy(fix_workflow()):
        return
    prs = json.loads(gh(
        "pr", "list", "--repo", REPO, "--state", "open", "--limit", "30",
        # headRefOid since DRE-4378: the no-fix-agent hold binds the head it
        # was said about, so a new commit is told again and this one is not.
        "--json", "number,headRefName,headRefOid,mergeStateStatus,comments",
    ) or "[]")
    for pr in prs:
        if not card_branch(pr["headRefName"]):
            continue
        if not _thread_worth_fetching(pr):
            continue
        thread = _pr_thread(pr["number"])
        decision = fix_context.operator_decision(thread, WORKER_REST_LOGIN)
        if decision is None:
            _report_decision_near_miss(pr, thread)
            continue
        # Consumed? Any worker-bot comment newer than the decision means the
        # loop already moved on it — this sweep's receipt, a fix attempt, a
        # push marker. Only an UNANSWERED-side-newest decision restarts. The
        # predicate lives in fix_context (identity-located, DRE-2813's
        # no-work notice exempted) so this sweep and the fix job's own budget
        # gate read one rule: a dispatch that did nothing must not be able to
        # tell this sweep the loop has moved.
        if fix_context.decision_consumed(thread, decision, WORKER_REST_LOGIN):
            continue
        if pr.get("mergeStateStatus") == "DIRTY":
            print(
                f"answered blocker: PR #{pr['number']} is DIRTY — releasing "
                "the card and leaving the dispatch to the conflict sweep"
            )
            _post_pr_note(pr["number"], pipeline_act.receipt(
                "fix-loop-restarted", (
                f"🔓 {DECISION_RESTART_TAG}: your decision was picked up. This "
                "PR is conflicted with the default branch, so the conflict "
                "sweep resolves it first and the fix loop follows (DRE-2409)."
            )))
            _release_card(pr, (
                f"🔓 Your answer on PR #{pr['number']} was picked up — this "
                "card is out of your queue. The PR needs a merge conflict "
                "resolved first; the pipeline does that on its own."
            ))
            continue
        if fix_agent_absent_hold(pr):
            return  # no fix agent in this repo — a person is told once (DRE-4378)
        print(
            f"answered blocker: PR #{pr['number']} has an operator decision "
            "newer than the verdict it answers — restarting the fix loop"
        )
        gh_dispatch("workflow", "run", fix_workflow(), "--repo", REPO,
                    "-f", f"pr_number={pr['number']}")
        _post_pr_note(pr["number"], pipeline_act.receipt(
            "fix-loop-restarted", (
            f"🔓 {DECISION_RESTART_TAG}: an operator decision landed after the "
            "verdict it answers, so the reconcile sweep re-dispatched the fix agent "
            "(DRE-2409) — no hand dispatch needed. One restart per answer; a "
            "further decision comment re-arms it."
        )))
        _release_card(pr, (
            f"🔓 Your answer on PR #{pr['number']} was picked up — the fix "
            "agent is running again and this card is out of your queue. "
            "Nothing more needed from you."
        ))
        return  # one dispatch per sweep; the busy-guard handles the rest


# Dependabot review routing (DRE-2047). A workflow run triggered by
# dependabot[bot]'s pull_request events receives GitHub's separate Dependabot
# secrets store — EMPTY for us — plus a read-only token, so the critic stub's
# `secrets: inherit` passes nothing and the reusable dies at required-secret
# validation with ZERO steps (bp PRs #93–#96, run 29168433294). The stub now
# SKIPS that doomed run; THIS backstop is the real review path. Same branch/
# author discipline as merge_gate.py's condition D.
DEPENDABOT_BRANCH_PREFIX = "dependabot/"
DEPENDABOT_DISPATCH_TAG = "dependabot-review-dispatch"
# Per-sweep dispatch pacing (DRE-2049). Dependabot arrives in batches —
# agent-bureau's first sweep opened 27 PRs at once — and every dispatch is a
# full critic run, so an unpaced backstop would burst-drain the LLM
# subscription in a single reconcile pass. At most this many dispatches per
# sweep, oldest PR first; the tail waits for the next sweep (~15 min cron).
DEPENDABOT_DISPATCH_CAP = 3
# Outcome-aware retry bound (DRE-2071). A dispatched review that CRASHES
# (infra failure — the run concludes with no verdict ever posted) must not
# freeze the head behind its receipt forever (bit twice live 2026-07-12:
# 27 agent-bureau reviews crashed pre-DRE-2052, then 6 atlas/deltasolv
# reviews on the v3 actor/secrets gaps — both needed an operator). But a
# persistently crashing reviewer must never be retried unboundedly either
# (bp#50, the medic-loop lesson): at most this many dispatched reviews per
# head sha, counted by the worker-bot receipts; hitting the cap surfaces on
# the fail-loudly rail instead of looping. A rebase changes the sha and
# re-arms a fresh budget.
DEPENDABOT_RECEIPT_CAP = 2


def is_dependabot_pr(pr: dict) -> bool:
    """True iff the PR is on a dependabot-named branch AND authored by
    dependabot[bot]. gh's PR listings surface a Bot author's login variously
    as "dependabot" (GraphQL), "dependabot[bot]" (REST shape) or
    "app/dependabot" (gh's bot marker) — normalize all three. A human's
    branch merely NAMED dependabot/... is not dependabot's: its
    pull_request events run with normal secrets, so the event-driven review
    already works and a sweep dispatch would double-review it."""
    if not (pr.get("headRefName") or "").startswith(DEPENDABOT_BRANCH_PREFIX):
        return False
    login = (pr.get("author") or {}).get("login") or ""
    return login.removeprefix("app/").removesuffix("[bot]") == "dependabot"


def _worker_receipt_count(pr: dict, tag: str, by=is_worker_bot_comment) -> int:
    """How many WORKER-BOT receipts carrying `tag` cover the PR's current
    head — the per-sha dispatch count the receipt caps bound (DRE-2071,
    generalised for DRE-2282). Forged receipts by other authors are
    invisible (DRE-1998 discipline): a forger can neither suppress a review
    nor exhaust the retry budget — the worst achieved is one extra review.
    Receipts bound to a superseded sha don't count either: a new head
    re-arms a fresh budget. `by` is who counts as the worker — slot 1 unless
    the caller passes `is_worker_pool_comment` (DRE-7510)."""
    sha = pr.get("headRefOid") or ""
    if not sha:
        return 0
    return sum(
        1
        for c in pr.get("comments", [])
        if by(c)
        and tag in (c.get("body") or "")
        and sha in (c.get("body") or "")
    )


def _no_commit_fix_runs(pr: dict) -> int:
    """How many fix runs at the PR's current head ended without pushing a
    commit (DRE-6583) — `fix_convergence.is_no_progress`'s three conditions,
    read over the sweep's GraphQL comment shape (`author.login`, no `[bot]`)
    rather than the REST one it reads. Worker bot only, so a planted line
    cannot pass a pull request over. Matched on the head's FIRST EIGHT
    characters, not `_worker_receipt_count`'s full sha: the quiet line
    (`fix_exit.py`, `(head `<sha8>`)`) and the escalation line (`fix_budget.py`,
    `(branch still at `<sha8>`)`) carry only those, and a moved head re-arms.

    DRE-8785: a quiet line whose round the critic overtook — the head was
    approved after the round was sent, so it had nothing to fix — is not a
    fix that failed, and is not counted. Read off the marker its writer owns
    (`fix_exit.overtaken_by_approval`); every other no-commit line counts."""
    sha8 = (pr.get("headRefOid") or "")[:8]
    if not sha8:
        return 0
    return sum(
        1
        for c in pr.get("comments", [])
        if is_worker_bot_comment(c)
        and fix_convergence.NO_PROGRESS in (c.get("body") or "")
        and sha8 in (c.get("body") or "")
        and not fix_exit.overtaken_by_approval(c.get("body"))
    )


def dependabot_receipt_count(pr: dict) -> int:
    """The DEPENDABOT_RECEIPT_CAP's per-sha count (DRE-2071) — see
    _worker_receipt_count for the counting discipline."""
    return _worker_receipt_count(pr, DEPENDABOT_DISPATCH_TAG)


def _review_dispatch_in_flight() -> bool:
    """True iff a workflow_dispatch run of this repo's review stub is still
    queued/in progress — or the listing is unreadable.

    This is how a receipt-bearing head resolves its dispatched run's outcome
    at sweep time (DRE-2071): no in-flight run + no bound verdict means the
    dispatched review CONCLUDED without one — a green review always posts
    its verdict, so that is the failure/cancelled crash case. Fails CLOSED
    on an unreadable listing (DRE-2034 read discipline): re-dispatching
    while the prior run is live would CANCEL it via the stub's per-PR
    concurrency group (cancel-in-progress) — the DRE-2032
    watchdog-kills-its-patient class. Repo-wide on purpose: the In Review
    re-review nudges share the same stub, and deferring a retry one sweep
    is always cheaper than cancelling a live review.

    TOKEN + LOUDNESS (2026-08-17): this is DRE-1254 on the read path. That
    card found every `gh workflow run` here executing under the minted App
    token, which lacks Actions:write; GitHub answered "HTTP 403: Resource
    not accessible by integration" and the silent gh() helper discarded it.
    This read hits the SAME Actions API and had neither half of the fix.
    Reproduced live against DeltaSolv/deltasolv with a real bot token — the
    workflow-scoped AND repo-wide runs endpoints both 403, so it is the
    token, not the query shape. The empty stdout then parsed as ValueError
    and became "in flight" on EVERY sweep, wedging dependabot PRs #211,
    #212 and #213 for a day behind a green sweep and a reassuring log line.

    So: run under GH_DISPATCH_TOKEN like gh_dispatch does, and RECORD an
    unreadable listing in _read_failures (the sweep then exits 1 and medic
    sees it). The fail-closed answer itself is unchanged and deliberate —
    visibility is the fix, not recklessness."""
    out = gh_actions_read("run", "list", "--repo", REPO,
                          "--workflow", review_workflow(),
                          "--event", "workflow_dispatch", "--limit", "50",
                          "--json", "status")
    # None (loud path: rc!=0, already recorded) and "" (quiet path: gh()
    # discarded the rc, so an empty answer is all we get) are both UNREADABLE.
    # Either way the answer is "in flight": a re-dispatch on that fabricated
    # emptiness would cancel a live review (DRE-2034 read discipline, pinned by
    # test_unreadable_run_listing_reads_as_in_flight).
    if not out:
        return True
    try:
        runs = json.loads(out)
    except ValueError:
        _read_failures.append(
            f"unparseable review run listing: {out[:200]!r}")
        return True  # unreadable — never risk cancelling a live review
    return any(r.get("status") != "completed" for r in runs)


def _post_dependabot_receipt(pr: dict) -> None:
    """Post the once-per-sha dispatch receipt on the PR (as the worker bot —
    the sweep's default GH_TOKEN). A failed post is recorded, not raised:
    the dispatch DID happen; the next sweep merely re-dispatches one extra
    review, and the red run tells medic why."""
    body = pipeline_act.receipt("dependabot-review-forced", (
        f"🔁 {DEPENDABOT_DISPATCH_TAG} @{pr['headRefOid']}: dependabot-triggered "
        "pull_request runs get GitHub's empty Dependabot secrets store, so the "
        "reconcile sweep dispatched the critic via workflow_dispatch instead "
        f"(DRE-2047). At most {DEPENDABOT_RECEIPT_CAP} dispatches per head sha "
        "— a crashed review run earns one retry (DRE-2071); a rebase re-arms "
        "a fresh budget."
    ))
    p = subprocess.run(  # nosec B603 B607 — fixed-arg gh call, shell=False
        ["gh", "pr", "comment", str(pr["number"]), "--repo", REPO, "--body", body],
        capture_output=True, text=True, check=False,
    )
    if p.returncode != 0:
        err = (
            f"dependabot receipt on PR #{pr['number']} failed "
            f"rc={p.returncode}: {p.stderr.strip()[:400]}"
        )
        _write_failures.append(err)
        print(f"ERROR: {err}", file=sys.stderr)


def review_dependabot_prs() -> None:
    """DRE-2047: dispatch the critic for dependabot PRs — their own
    pull_request events can never produce a review (empty Dependabot secrets
    store; the stub skips those doomed runs), and with no Linear card the
    In Review nudges never see them either. workflow_dispatch runs with full
    secrets against the PR ref — deliberately NOT pull_request_target, which
    would attach secrets to a checkout of untrusted head code.

    Every open dependabot-authored PR whose CURRENT head has no sha-bound
    verdict gets a dispatch bounded per head sha by the worker-bot receipts,
    OUTCOME-AWARE since DRE-2071: while the dispatched run is still in
    flight the receipt blocks (re-dispatching would cancel the live run via
    the stub's concurrency group), a run that concluded with no verdict
    (crashed) earns ONE retry, and at DEPENDABOT_RECEIPT_CAP receipts the
    head stops and surfaces on the fail-loudly rail instead of looping
    (bp#50); a rebase changes the sha and re-arms. Dispatches are PACED
    (DRE-2049): at most DEPENDABOT_DISPATCH_CAP per sweep, oldest PR first,
    so a batch sweep can't burst-drain the critic's LLM quota — settled PRs
    (verdict, or receipt with its run unresolved) consume no slot, and the
    deferred tail is reported, never silently dropped. DIRTY PRs are
    skipped: dependabot rebases its own conflicts, which re-arms the new
    head."""
    prs = json.loads(gh(
        "pr", "list", "--repo", REPO, "--state", "open", "--limit", "30",
        "--json", "number,headRefName,headRefOid,baseRefName,author,"
        "mergeStateStatus,comments",
    ) or "[]")
    eligible = []
    in_flight = None  # lazy — fetched once, only when a receipt needs its outcome
    for pr in prs:
        if not is_dependabot_pr(pr):
            continue
        if pr.get("mergeStateStatus") == "DIRTY":
            print(f"dependabot: PR #{pr['number']} is DIRTY — dependabot's own "
                  "rebase will re-arm the new head")
            continue
        if not pr.get("headRefOid"):
            continue  # no sha to bind a receipt to — retry next sweep
        if verdict_bound(pr):
            continue
        receipts = dependabot_receipt_count(pr)
        if receipts == 0:
            eligible.append(pr)
            continue
        # Receipt(s) but no bound verdict: the dispatched review has not
        # produced one. Resolve its outcome before deciding (DRE-2071).
        if in_flight is None:
            in_flight = _review_dispatch_in_flight()
        if in_flight:
            print(
                f"dependabot: PR #{pr['number']} head {pr['headRefOid'][:8]} "
                "has a dispatch receipt and a workflow_dispatch review run "
                "is still in flight — waiting, never double-dispatching"
            )
            continue
        if receipts >= DEPENDABOT_RECEIPT_CAP:
            err = (
                f"dependabot: PR #{pr['number']} head {pr['headRefOid'][:8]} — "
                f"{receipts} dispatched reviews concluded with no verdict "
                f"(crashed) and the retry cap ({DEPENDABOT_RECEIPT_CAP}) is "
                f"reached; NOT re-dispatching (bp#50). A human must fix the "
                f"reviewer, then rebase the PR (a new head re-arms) or "
                f"dispatch {review_workflow()} by hand."
            )
            _write_failures.append(err)
            print(f"ERROR: {err}", file=sys.stderr)
            continue
        print(
            f"dependabot: PR #{pr['number']} head {pr['headRefOid'][:8]} — "
            f"dispatched review concluded with no verdict (crashed run); "
            f"retry {receipts + 1}/{DEPENDABOT_RECEIPT_CAP}"
        )
        eligible.append(pr)
    eligible.sort(key=lambda p: p["number"])  # oldest first — drain in arrival order
    for pr in eligible[:DEPENDABOT_DISPATCH_CAP]:
        print(
            f"dependabot: PR #{pr['number']} head {pr['headRefOid'][:8]} has no "
            f"bound verdict — its pull_request review runs are doomed (empty "
            f"Dependabot secrets store), dispatching {review_workflow()}"
        )
        if _nudge(review_workflow(), pr["number"]):
            _post_dependabot_receipt(pr)
    deferred = len(eligible) - DEPENDABOT_DISPATCH_CAP
    if deferred > 0:
        print(
            f"dependabot: {deferred} eligible PR(s) deferred past the "
            f"per-sweep dispatch cap ({DEPENDABOT_DISPATCH_CAP}) — the next "
            f"sweep picks them up oldest-first (DRE-2049)"
        )


# A dependabot pull request gets a Linear card of its own (DRE-3665). The
# pipeline reads a pull request's card out of its head ref, and dependabot
# cannot name its branch after a card — so every dependency bump in the fleet
# was a bare pull request row on the console ("CARD —", atlas #154), nothing
# advanced on its journey and nothing went Done on its merge. THIS sweep is
# the filer, because the pull request's own events cannot be: a run triggered
# by dependabot[bot] gets GitHub's empty Dependabot secrets store (DRE-2047),
# and the fleet Linear key lives here. The join is one machine-written first
# line in the pull request body (`dependabot_card.marker_line`), read by
# linear-sync's Card → Done step, by this sweep, and — its own sibling card —
# by the console.
#
# Per-sweep filing pace (the DRE-2049 lesson): a dependabot batch opens
# dozens of pull requests at once, and each card is several Linear requests
# (team, lane, one per label, the create). At most this many per sweep,
# oldest first; the tail waits for the next sweep and is reported.
DEPENDABOT_CARD_CAP = 5


def _dependabot_pr_listing() -> list[dict]:
    """Dependabot's recent pull requests in EVERY state — open ones to file
    for, closed ones to close the card of. `gh pr list --state all` does not
    filter by author, so the search qualifier does; `sort:updated-desc` keeps
    the 30 most recently touched, which is where every transition is.

    The SILENT `gh()`, exactly as `review_dependabot_prs` reads the same
    listing: this is a PR-level backstop where an empty answer means "do
    nothing" — no card is filed, none is closed, and the next sweep asks
    again. That is the one place the silent helper is sanctioned (see `gh`);
    the loud read discipline (DRE-2034) is for readers whose fabricated
    emptiness would be ACTED on, which a filer's never is.
    """
    out = gh(
        "pr", "list", "--repo", REPO, "--state", "all", "--limit", "30",
        "--search", "author:app/dependabot sort:updated-desc",
        "--json", "number,url,title,body,headRefName,author,state",
    )
    try:
        return json.loads(out or "[]")
    except ValueError:
        print("dependabot cards: listing unparseable — nothing filed this sweep",
              file=sys.stderr)
        return []


def _stamp_dependabot_pr(pr: dict, identifier: str) -> bool:
    """Prepend the join line to the pull request body (as the worker bot).
    `--body-file`, never argv: a grouped bump's body is tens of KB of quoted
    release notes. A failed edit is recorded, not raised — the card exists,
    and the next sweep finds it by URL and stamps again."""
    body = dependabot_card.stamped_body(identifier, pr.get("body") or "")
    with tempfile.NamedTemporaryFile(
        "w", suffix=".md", prefix="dependabot-card-", delete=False,
        dir=os.environ.get("RUNNER_TEMP") or None, encoding="utf-8",
    ) as fh:
        fh.write(body)
        path = fh.name
    try:
        p = subprocess.run(  # nosec B603 B607 — fixed-arg gh call, shell=False
            ["gh", "pr", "edit", str(pr["number"]), "--repo", REPO, "--body-file", path],
            capture_output=True, text=True, check=False,
        )
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass
    if p.returncode != 0:
        err = (
            f"dependabot card: stamping PR #{pr['number']} with {identifier} failed "
            f"rc={p.returncode}: {p.stderr.strip()[:400]}"
        )
        _write_failures.append(err)
        print(f"ERROR: {err}", file=sys.stderr)
        return False
    print(f"dependabot card: PR #{pr['number']} now names {identifier} on its first line")
    return True


def card_dependabot_prs() -> None:
    """DRE-3665: one Linear card per dependabot pull request, joined by the
    body's first line, and closed the way its pull request closed.

    Per pull request, in arrival order:

      * no marker, OPEN  → find the card by URL in Linear (any state — a wiped
        marker on a regenerated body, or a re-opened pull request whose card
        is Canceled, must be found rather than re-filed); file one if none;
        stamp the body. Paced by DEPENDABOT_CARD_CAP.
      * no marker, closed → never filed for: a pull request that closed
        before any sweep saw it never had a card to carry, and filing one now
        would put a finished bump on the board as work. But dependabot wipes
        the marker when it regenerates a body (`@dependabot recreate`, a group
        change), and a pull request that merges before the next sweep
        re-stamps it left its card open (DRE-8394: DRE-8130, foundry #70, sat
        In Review two days after its merge). So while the board holds a live
        automation card that no listed marker names, its card is looked up by
        URL and closed below exactly as a marked one is. A settled board —
        every live automation card named by a marker — looks nothing up, so
        the closed pull requests that stay in the listing cost no request.
        The bound is only as tight as the listing's window: a live automation
        card whose pull request has fallen out of it, or whose open pull
        request is wiped and not yet re-stamped, is unnamed too, and until it
        settles every closed, unmarked pull request in the window costs one
        lookup per sweep — at most the listing's 30.
      * marker, OPEN     → nothing. (A re-opened pull request whose card is
        Canceled keeps that card: a finished card is never reopened by an
        automated transition — DRE-1877 — and its merge moves it to Done.)
      * marker, MERGED   → `card-done`, if the card is still live: the merge
        event's linear-sync normally did this already; this is the backstop
        for a marker the event could not read.
      * marker, CLOSED   → Canceled, if the card is still live, with the
        reason on the card. Dependabot supersedes its own pull requests; a
        person may close one; either way the work is not being done.

    "Still live" is read off the sweep's ONE board read (`active_cards`),
    so a settled board costs zero Linear requests: a card absent from the
    swept lanes is terminal or a person moved it, and either way it is not
    this sweep's to touch. Only a dependabot-authored `dependabot/*` head is
    ever considered (`is_dependabot_pr`); a pull request that already carries
    a card in its head ref, or a human's branch merely named dependabot/…, is
    left alone. Fleet repos only: the harness sandbox runs this sweep and is
    not on the repo map, and a refused create every 15 minutes would be a red
    run every 15 minutes. Every Linear failure is recorded on the sweep's
    rails and the next pull request is still handled.
    """
    if REPO_SLUG not in validate_card.VALID_SLUGS:
        print(
            f"dependabot cards: {REPO_SLUG!r} is not a repo on the repo map — "
            "no card is filed here (the harness sandbox runs this sweep too)"
        )
        return
    prs = sorted(
        (p for p in _dependabot_pr_listing() if is_dependabot_pr(p)),
        key=lambda p: p.get("number") or 0,
    )
    if not prs:
        return
    # The board is read only when a CLOSED pull request's card needs it — never
    # to file a card for an open one. So an idle pass (`sweep_idle`), which
    # reads no board, still files the card a new dependabot pull request needs.
    live_cards: dict[str, dict] = {}

    def live() -> dict[str, dict]:
        if not live_cards:
            live_cards.update({c["identifier"]: c for c in active_cards()})
            live_cards.setdefault("", {})  # read once, even when empty
        return live_cards
    named = {dependabot_card.marker_card(p.get("body")) for p in prs}

    def unnamed_live_card() -> bool:
        """A live automation card no listed marker names — the only kind a
        wiped marker can have left open (DRE-8394)."""
        return any(ident and ident not in named and automation_card(c)
                   for ident, c in live().items())
    filed = 0
    deferred = 0
    for pr in prs:
        number, url = pr.get("number"), pr.get("url") or ""
        state = (pr.get("state") or "").upper()
        card = dependabot_card.marker_card(pr.get("body"))
        if card is None and state != "OPEN":
            if not unnamed_live_card():
                continue  # no card of this pull request's can still be open
            try:
                card = linear_ops.find_by_pr_url(url)
            except linear_ops.LinearRateLimited:
                raise
            except linear_ops.LinearError as e:
                err = f"dependabot card: PR #{number} — looking its card up by URL failed: {e}"
                _write_failures.append(err)
                print(f"ERROR: {err}", file=sys.stderr)
                continue
            if not card:
                continue  # closed before any card existed: nothing to carry
            print(f"dependabot card: PR #{number} is {state.lower()} and its marker was "
                  f"wiped — found {card} by its URL")
        if card is None:
            if filed >= DEPENDABOT_CARD_CAP:
                deferred += 1
                continue
            try:
                card = linear_ops.find_by_pr_url(url)
                if card:
                    print(f"dependabot card: PR #{number} already has {card} in Linear "
                          "(its marker was wiped — dependabot regenerates a grouped "
                          "body); re-stamping, not re-filing")
                else:
                    issue = linear_ops.create_card(
                        dependabot_card.card_title(REPO_SLUG, pr.get("title")),
                        dependabot_card.card_body(pr, REPO_SLUG),
                        repo_slug=REPO_SLUG,
                        labels=dependabot_card.card_labels(REPO_SLUG),
                        lane=dependabot_card.LANE,
                    )
                    card = issue["identifier"]
                    filed += 1
            except linear_ops.LinearRateLimited:
                raise  # the run's own exit code (DRE-2923), never swallowed here
            except linear_ops.LinearError as e:
                err = f"dependabot card: PR #{number} — Linear refused: {e}"
                _write_failures.append(err)
                print(f"ERROR: {err}", file=sys.stderr)
                continue
            _stamp_dependabot_pr(pr, card)
            continue
        if state == "OPEN" or card not in live():
            continue
        try:
            if state == "MERGED":
                print(f"dependabot card: PR #{number} merged and {card} is still open — closing it")
                linear_ops.cmd_card_done(card, url)
            elif state == "CLOSED":
                print(f"dependabot card: PR #{number} closed unmerged — canceling {card}")
                # "Still open" was the board's reading; on the door's, the
                # cancel lands only from the lane it was read in (item 33).
                guard = _door_guard(live().get(card))
                if linear_ops.cmd_state(card, "Canceled", **guard) is False and guard:
                    continue
                linear_ops.cmd_comment(card, dependabot_card.cancel_note(url))
        except linear_ops.LinearRateLimited:
            raise
        except linear_ops.LinearError as e:
            err = f"dependabot card: PR #{number} — closing {card} failed: {e}"
            _write_failures.append(err)
            print(f"ERROR: {err}", file=sys.stderr)
    if deferred:
        print(
            f"dependabot cards: {deferred} pull request(s) deferred past the "
            f"per-sweep filing cap ({DEPENDABOT_CARD_CAP}) — the next sweep files "
            "them oldest-first"
        )


# Crashed-review recovery for agent PRs (DRE-2282). A PR whose critic
# CRASHED — as opposed to returning a verdict — has green CI, a FAILURE
# review check, and no verdict: nothing anywhere goes red for a human, and
# two CORRECT behaviours combine into a permanent stall. The critic retries
# twice internally then deliberately fails its job "for medic visibility";
# the medic then skips a crashed critic ON PURPOSE (the DRE-1921 fix for
# the medic↔critic infra-crash loop that burned the App quota on
# 2026-06-28 — that skip STAYS). Live incident 2026-08-07: portico's
# critic token stopped authenticating and EIGHT PRs (#128, #141, #144,
# #145, #149, #150, #151, #152) sat green-CI/no-verdict until a human
# hand-dispatched qa-review.yml for each. recover_crashed_reviews() below
# automates exactly that hand remedy, bounded per head sha the same way
# DEPENDABOT_RECEIPT_CAP bounds dependabot retries (DRE-2071): the crashed
# review earns ONE re-dispatch, a new commit re-arms, and a head that caps
# out is REPORTED in the flag_no_checks_prs shape instead of looped on.
CRASHED_REVIEW_DISPATCH_TAG = "crashed-review-redispatch"
#: Automatic re-dispatches per head sha. ONE on purpose: the original
#: review already ran and crashed once (often twice, counting the critic's
#: internal retries), so a second sweep dispatch failing too is an outage,
#: not a flake — escalate, never loop (the DRE-1921 quota lesson).
CRASHED_REVIEW_RETRY_CAP = 1
#: Per-sweep dispatch pacing (the DRE-2049 lesson): the 2026-08-07 outage
#: crashed eight reviews at once, and every re-dispatch is a full critic
#: run — an unpaced sweep would burst-drain the LLM quota. Oldest PR
#: first; the tail waits for the next ~15-min sweep.
CRASHED_REVIEW_SWEEP_CAP = 3
REVIEWER_DOWN_TAG = "reviewer-down"
STALE_VERDICT_TAG = "stale-verdict-watchdog"
#: The stale-verdict notice's lift (DRE-9273): one comment per notice key,
#: `verdict-caught-up PR #<n> @<sha>:`, once a later pass sees that PR's
#: verdict bound to its head or its head moved on. Spelled `_KEY`, not `_TAG`:
#: pipeline_act reads every `*_TAG` literal as a declared act, and this one
#: ships as an `unconverted` row of config/pipeline-acts.json until the
#: console gives it a row (docs/pipeline-acts.md, console-first).
STALE_VERDICT_LIFT_KEY = "verdict-caught-up"
#: Review-check conclusions that mean "concluded without ever posting a
#: verdict" — the same set fix_approved_but_red treats as failed. A green
#: review always posts its verdict before its job completes (DRE-1994), so
#: any of these with no bound verdict is the crash case.
_REVIEW_CRASH_CONCLUSIONS = ("failure", "timed_out", "cancelled")
#: How many comments `gh pr list --json comments` answers per pull request:
#: its FIRST page, and no more. A listing carrying this many may be cut short.
GH_LIST_COMMENT_PAGE = 100
#: Set on a listed pull request whose thread is at least a page long and whose
#: full read failed (DRE-7510): its comments may be missing a verdict or a
#: receipt, so the crashed-review sweep acts on nothing there.
THREAD_UNREADABLE = "_threadUnreadable"


def _read_whole_threads(prs: list[dict]) -> None:
    """Replace each cut-short thread in the listing with the whole of it.

    DRE-7510, PR #1134 on 2026-10-18: `gh pr list --json comments` answered
    100 of its 115 comments, and every one from #101 on — three critic
    verdicts at the head and the sweep's own re-dispatch receipts — was
    invisible. The sweep read "no verdict, no receipt" and re-dispatched the
    critic again. `gh pr view <n> --json comments` pages through the whole
    thread in the same `author.login` / `body` / `createdAt` shape, so no
    reader changes. A thread shorter than the page is already whole and costs
    no read.

    A read that fails marks the pull request `THREAD_UNREADABLE` and is
    recorded on the fail-loudly rail naming it — never acted on as though the
    page were the thread (DRE-2034).
    """
    for pr in prs:
        if len(pr.get("comments") or []) < GH_LIST_COMMENT_PAGE:
            continue
        try:
            thread = json.loads(gh_read(
                "pr", "view", str(pr["number"]), "--repo", REPO,
                "--json", "comments",
            ))["comments"]
            if not isinstance(thread, list):
                raise ValueError(f"comments is {type(thread).__name__}, not a list")
        except Exception as e:  # noqa: BLE001 — record loudly, never kill the sweep
            pr[THREAD_UNREADABLE] = True
            err = (
                f"crashed-review recovery: PR #{pr.get('number')} has "
                f"{GH_LIST_COMMENT_PAGE}+ comments and its full thread could "
                f"not be read: {e}"
            )
            _write_failures.append(err)
            print(f"ERROR: {err}", file=sys.stderr)
            continue
        pr["comments"] = thread


def _open_pr_listing() -> list[dict] | None:
    """The crashed-review region's open pull requests, read ONCE per sweep.

    Lifted verbatim out of `recover_crashed_reviews()` (DRE-3435), which is the
    only edit this card makes inside that function: same repo, same `--state
    open --limit 30`, the same seven `--json` fields, and the same failure path
    — a failed listing records the same `crashed-review recovery: PR listing
    failed: …` line on the fail-loudly rail, prints it, and answers **None**
    rather than `[]`, so no caller can mistake unreadable for "no open pull
    requests" (the DRE-2034 discipline).

    Two readers now ask the same thirty pull requests two different questions —
    `recover_crashed_reviews` re-dispatches per head, `report_fleet_reviewer_outage`
    counts could-not-run outcomes across the fleet — so a sweep that listed
    twice would pay twice and, worse, could get two different answers about one
    moment. The memo is the sweep's (`_pr_listing`, cleared by
    `reset_sweep_cards`).

    A FAILURE is not memoised. Caching None would turn one transient 403 into a
    silent skip for every later reader in the sweep, and the rail already
    records each failure loudly; the honest cost of an unreadable listing is
    that the next caller tries again.

    Every thread the listing cut short at gh's page is read whole before the
    memo is filled (`_read_whole_threads`, DRE-7510), so each reader sees a
    pull request's complete thread; one whose full read failed carries
    `THREAD_UNREADABLE` and its first page.
    """
    global _pr_listing
    if _pr_listing is not None:
        return _pr_listing
    try:
        prs = json.loads(gh(
            "pr", "list", "--repo", REPO, "--state", "open", "--limit", "30",
            "--json", "number,headRefName,headRefOid,baseRefName,"
            "mergeStateStatus,isDraft,comments",
        ) or "[]")
    except Exception as e:  # noqa: BLE001 — record loudly, never kill the sweep
        _write_failures.append(f"crashed-review recovery: PR listing failed: {e}")
        print(f"ERROR: crashed-review recovery: PR listing failed: {e}", file=sys.stderr)
        return None
    _read_whole_threads(prs)
    _pr_listing = prs
    return prs


def _review_checks_at_head(sha: str) -> list[tuple[str, ...]] | None:
    """[(status, conclusion, name)] of the review-named check runs at `sha`,
    or None when the read fails (DRE-2034: a 403 parsed as emptiness is not
    "no crashed review" — act on nothing, never on fabricated data).

    Name-based (endswith "review"), like fix_approved_but_red's exclusion
    on this same surface. DRE-1994's forged-name caveat is accepted here
    because the blast radius is tiny and safe: a PR-authored check named
    "…review" can at worst earn one bounded review dispatch and a comment —
    never a merge (the gate verifies origin itself) and never a build agent.

    The name rides along since DRE-2291 so callers can prefer the
    head-bound record over the run's own event-attributed check.
    """
    runs = _head_check_runs(sha)  # every page (DRE-6532)
    if runs is None:
        return None
    return [
        (str(r.get("status")), str(r.get("conclusion") or ""), str(r.get("name")))
        for r in runs
        if str(r.get("name") or "").endswith("review")
    ]


def _authoritative_review_checks(
    checks: list[tuple[str, ...]],
) -> list[tuple[str, ...]]:
    """The checks that actually speak for this head (DRE-2291).

    qa-review's own `call / review` is created against the RUN's head, so a
    workflow_dispatch re-review never touches it: the superseded
    pull_request run's CANCELLED check sits on the commit forever, saying
    the review died long after a dispatched one succeeded. The head-bound
    check qa-review now publishes is written against the reviewed sha on
    every trigger, so where it exists it is the review's outcome and the
    run-attributed checks are stale noise.

    Falls back to everything when no head-bound check is present, so every
    head reviewed before DRE-2291 shipped behaves exactly as before.
    """
    bound = [c for c in checks if len(c) > 2 and c[2] == HEAD_REVIEW_CHECK_NAME]
    return bound or list(checks)


def _crashed_review_run_at_head(sha: str) -> str:
    """The run id of the NEWEST crashed review run at this head, or "".

    DRE-5802. A crashed `pull_request` review leaves its red `call / review`
    on the head, and only a new attempt of THAT run replaces it: a
    workflow_dispatch re-review is attributed to the default branch, so its
    check lands on main and the red one stays. The console then reads the PR
    as APPROVED_BLOCKED and the "approved PR not merging" alert cannot fire
    (proof DRE-5232, docs/verifier-fail-proof-2026-10.md §7).

    Read off the run listing at the head commit, never a check run's
    `details_url` (DRE-5292 — it can be the App's homepage). The newest
    crashed run is the one whose check GitHub reads for the name. An
    unreadable listing answers "" and the caller falls back to the dispatch.
    """
    out = gh_actions_read(
        "run", "list", "--repo", REPO, "--workflow", review_workflow(),
        "--commit", sha, "--limit", "20",
        "--json", "databaseId,status,conclusion,createdAt",
    )
    try:
        runs = json.loads(out or "[]")
    except ValueError:
        return ""
    crashed = [
        r for r in runs if isinstance(r, dict)
        and r.get("status") == "completed"
        and r.get("conclusion") in _REVIEW_CRASH_CONCLUSIONS
        and str(r.get("databaseId") or "").isdigit()
    ]
    if not crashed:
        return ""
    return str(max(crashed, key=lambda r: r.get("createdAt") or "")["databaseId"])


def _retry_crashed_review(pr: dict, noun: str = "crashed review") -> str:
    """Retry one crashed review; the receipt's wording for what was done, or
    "" when nothing went through.

    DRE-5802: re-run the crashed run itself (`gh run rerun --failed`, the call
    limit recovery already makes) so its new attempt replaces the red check on
    the head. With no run to re-run, or a re-run GitHub refuses (a run past
    its re-run window), the review stub is dispatched as before: a fresh
    verdict beside a stale red check still beats no review at all.

    `noun` names the run in the wording: a held verdict's run failed the job
    the same way and is re-run the same way, but it did not crash (DRE-9230).
    """
    run_id = _crashed_review_run_at_head(pr["headRefOid"])
    if run_id:
        try:
            gh_dispatch("run", "rerun", run_id, "--failed", "--repo", REPO)
            return f"re-ran the {noun} run {run_id}"
        except ReconcileWriteError as e:
            print(
                f"WARNING: crashed-review: PR #{pr['number']} — re-running "
                f"run {run_id} was refused ({e}); dispatching "
                f"{review_workflow()} instead, which leaves that run's red "
                "check on the head"
            )
    if _nudge(review_workflow(), pr["number"]):
        return f"re-dispatched {review_workflow()}"
    return ""


def _post_rereview_receipt(pr: dict, how: str = "") -> None:
    """Post the per-sha re-dispatch receipt on the PR (as the worker bot —
    the sweep's default GH_TOKEN). A failed post is recorded, not raised:
    the dispatch DID happen; the next sweep merely re-dispatches one extra
    review, and the red run tells medic why."""
    how = how or f"re-dispatched {review_workflow()}"
    body = pipeline_act.receipt("review-retried-after-crash", (
        f"🔁 {CRASHED_REVIEW_DISPATCH_TAG} @{pr['headRefOid']}: the review "
        "run for this head crashed (an infra failure — it never produced a "
        "verdict, so this is NOT a code rejection), and the reconcile sweep "
        f"{how} (DRE-2282). At most "
        f"{CRASHED_REVIEW_RETRY_CAP} automatic re-dispatch per head sha — a "
        "new commit re-arms a fresh budget; past the cap the stall is "
        "reported on the Linear card instead of retried."
    ))
    p = subprocess.run(  # nosec B603 B607 — fixed-arg gh call, shell=False
        ["gh", "pr", "comment", str(pr["number"]), "--repo", REPO, "--body", body],
        capture_output=True, text=True, check=False,
    )
    if p.returncode != 0:
        err = (
            f"re-review receipt on PR #{pr['number']} failed "
            f"rc={p.returncode}: {p.stderr.strip()[:400]}"
        )
        _write_failures.append(err)
        print(f"ERROR: {err}", file=sys.stderr)


def _report_reviewer_down(pr: dict, receipts: int, bodies=None) -> None:
    """Cap spent = a real outage, not a flake: ONE plain-English report on
    the linked card per head sha (the flag_no_checks_prs shape — the
    TAG + "PR #N @sha:" marker is the idempotency key). Report-only: no
    hold label, no state move, and above all no dispatch — the budget is
    spent and looping past it is the DRE-1921 quota burn.

    `bodies` is the card's comments when the caller has already read them —
    `_report_crashed_review_cap` reads them to ask what CAUSED the crash
    (DRE-3431) and this idempotency check asks the same list a second
    question. Omitted, they are read here exactly as they always were, which
    is what the CLI and any future caller get."""
    card = branch_card(pr["headRefName"])
    print(
        f"ERROR: crashed-review: PR #{pr['number']} head "
        f"{pr['headRefOid'][:8]} — the review crashed and {receipts} "
        f"re-dispatch(es) crashed too (cap {CRASHED_REVIEW_RETRY_CAP}); "
        "the reviewer is down and a human must fix it",
        file=sys.stderr,
    )
    if not card:
        print(
            f"WARNING: crashed-review: PR #{pr['number']} "
            f"({pr['headRefName']}) carries no card id — nowhere to report"
        )
        return
    marker = f"{REVIEWER_DOWN_TAG} PR #{pr['number']} @{pr['headRefOid']}:"
    if bodies is None:
        bodies = linear_ops.comment_bodies(card)
    if any(marker in b for b in bodies):
        return  # reported once for this head already — idempotent forever
    linear_ops.cmd_comment(card, pipeline_act.receipt("reviewer-unavailable", (
        f"🚨 {marker} the adversarial reviewer is DOWN for open PR "
        f"#{pr['number']} (branch {pr['headRefName']}). Its review run "
        f"crashed on this commit and the sweep's {receipts} automatic "
        "re-dispatch(es) crashed too — an infrastructure outage, NOT a "
        "code rejection of the PR. CI is green but no verdict can post, "
        "so the merge gate will never fire on this commit. A human must "
        "fix the reviewer (check the critic's auth/token and its run "
        "logs), then push a new commit to the PR or dispatch "
        f"{review_workflow()} by hand — either re-arms the review."
    )))
    print(
        f"crashed-review: PR #{pr['number']} reviewer-down reported on {card}"
    )


# The runner-environment hold (DRE-3431, the sweep half of epic DRE-3420).
# `reviewer-down` above is right about a reviewer whose CREDENTIAL broke: a
# person has to fix it, and nothing the sweep can do will. It is wrong about
# the other cause. On 2026-09-08 (DRE-3416) the floating claude-code-action
# tag moved and every Claude-running job in the fleet died about thirteen
# seconds in — the report told the operator to check the critic's auth/token,
# the one thing that was not wrong, and when the pin landed nothing re-armed
# the four held heads: they waited for a hand push or a hand dispatch.
#
# So when the medic's evidence note (DRE-3430) says the cause is the runner's
# environment, the cap posts a HOLD that names the cause and the one command
# that confirms it — and the sweep releases the hold by itself on the first
# proof that Claude can run here again. Two refinements the receipts make
# cheap: a hold already STANDING anywhere in this repository holds the next
# crashed head for free (one runner, one environment — the retry has already
# been spent next door and has already crashed), and a head whose hold was
# released and crashed again is held a second time rather than dispatched a
# third.
#
# Every string is `reviewer_environment`'s. This region reads receipts and
# timestamps, decides, and posts through that module's one writer.


def _newest_worker_receipt_at(pr: dict, tag: str, by=is_worker_bot_comment) -> str:
    """When the NEWEST worker-bot receipt carrying `tag` and bound to this
    head was posted, or "" when there is none.

    `_worker_receipt_count`'s question asked about time instead of a count,
    with the same three discriminations for the same reasons: the worker
    bot's authorship (DRE-1998 — a forged receipt can neither manufacture a
    hold nor release one), the tag, and the FULL head sha (a receipt on a
    superseded commit is history and a new commit re-arms everything).
    `by` is the same authorship seam as there (DRE-7510).

    ISO-8601 UTC strings sort as text, which is how `_hold_state` below
    compares two comment times; every timestamp here comes from the same
    GraphQL comment payload (`gh pr list --json comments`, or `gh pr view`'s
    for a thread longer than the listing's page), so they are one clock.
    """
    sha = pr.get("headRefOid") or ""
    if not sha:
        return ""
    times = [
        (c.get("createdAt") or "")
        for c in pr.get("comments", [])
        if by(c)
        and tag in (c.get("body") or "")
        and sha in (c.get("body") or "")
    ]
    return max(times) if times else ""


def _newest_repo_verdict(prs: list[dict]) -> tuple[str, int] | None:
    """When the newest critic VERDICT landed anywhere in this repository, and
    on which pull request — release signal (a).

    The sweep runs per repository under that repository's credentials, so
    "the reviewer can run again anywhere in the fleet" is read as "anywhere
    in this repository": the open-PR listing it already holds, for zero extra
    requests. `critic_comments` is the authorship read (DRE-1998 — a forged
    QA Critic comment is invisible, so nobody releases a hold by writing
    one), and `VERDICT:` is what makes such a comment a verdict rather than
    one of the critic's own notices.
    """
    newest = None
    for pr in prs:
        for comment in critic_comments(pr):
            if "VERDICT:" not in (comment.get("body") or ""):
                continue
            at = comment.get("createdAt") or ""
            if at and (newest is None or at > newest[0]):
                newest = (at, pr.get("number"))
    return newest


def _newest_release_act(pr: dict) -> str:
    """When the re-run act was last posted on THIS pull request, or "".

    Release signal (b), and the route for a repository with nothing else left
    to review — a verdict cannot arrive where no review can run. The
    whole-body rule is `reviewer_environment.is_release_act`'s, and the act is
    accepted from ANY author on purpose (the DRE-3428 contract): the bounded
    harm is one review dispatch, the same caveat `_review_checks_at_head`
    already accepts on this surface.
    """
    times = [
        (c.get("createdAt") or "")
        for c in pr.get("comments", [])
        if reviewer_environment.is_release_act(c.get("body"))
    ]
    return max(times) if times else ""


class _HoldState(NamedTuple):
    """Where one head stands with its runner-environment hold."""

    #: When the hold that covers this head was posted; "" = no hold stands.
    held_at: str
    #: The signal that released it, in words for the log; "" while it stands.
    release: str


def _hold_state(pr: dict, verdict: tuple | None) -> _HoldState:
    """Is this head HELD, RELEASED, or neither of the two?

    The card's definition, read off the receipts and nothing else: a head is
    held when its newest worker-bot `runner-environment-hold` receipt for the
    current head is newer than any `crashed-review-redispatch` receipt for it
    and newer than any release signal. A re-dispatch receipt NEWER than the
    hold is a hold already spent — that head is back on the ordinary bounded
    path, which is exactly how a crash after a release comes to be held a
    second time rather than dispatched a third.

    The signal is named in the answer because the log line has to say WHICH
    one fired: an operator who typed the act wants to see the act, and a hold
    that lifted because a verdict posted on some other pull request is a
    different story with the same outcome.
    """
    held_at = _newest_worker_receipt_at(pr, reviewer_environment.HOLD_TAG)
    if not held_at:
        return _HoldState("", "")
    # Any pool slot may have posted that re-dispatch receipt (DRE-7510).
    redispatched_at = _newest_worker_receipt_at(
        pr, CRASHED_REVIEW_DISPATCH_TAG, by=is_worker_pool_comment
    )
    if redispatched_at > held_at:
        return _HoldState("", "")  # released once already, and re-dispatched
    if _newest_release_act(pr) > held_at:
        return _HoldState(held_at, f"the re-run act on PR #{pr['number']}")
    if verdict and verdict[0] > held_at:
        return _HoldState(held_at, f"a critic verdict on PR #{verdict[1]}")
    return _HoldState(held_at, "")


def _hold_crashed_review(pr: dict, card: str, bodies: list[str]) -> bool:
    """Hold this crashed head with the cause NAMED — or answer False.

    False means the card carries no evidence note for this head, or one whose
    cause this pipeline cannot resolve, and the caller then takes the path
    that was here before it. A hold receipt naming the wrong cause sends an
    operator to the wrong check — that is the whole of what DRE-3416 cost —
    so an unreadable cause is reported, never invented.

    `reviewer_environment` owns every string: the cause is read through it,
    the body is composed by its one writer, and `post_hold` writes the
    sha-bound PR counter this sweep reads back and the card mirror the console
    and the fleet alarm read. A failed post is recorded there and drained onto
    this sweep's fail-loudly rail here, so the run goes red — a hold nobody
    can see is a stall nobody can act on (DRE-1254).
    """
    sha = pr["headRefOid"]
    signature = reviewer_environment.signature_from_evidence(bodies, sha)
    if signature is None:
        return False
    # `twice` for the second crash on a head, `again after release` for a
    # later one — `reviewer_environment._how_many` tells them apart off this
    # number, so existing holds + 2: the first hold IS the second crash.
    count = _worker_receipt_count(pr, reviewer_environment.HOLD_TAG) + 2
    print(
        f"crashed-review: PR #{pr['number']} head {sha[:8]} — "
        f"{signature.slug}: this runner cannot run Claude, so the review is "
        "HELD and nothing is being re-dispatched. It releases on the first "
        "critic verdict in this repository, or on the re-run act posted on "
        "the pull request"
    )
    reviewer_environment.post_hold(
        repo=REPO,
        pr_number=pr["number"],
        card=card,
        body=reviewer_environment.hold_receipt(signature, sha, count),
    )
    while reviewer_environment.POST_FAILURES:
        err = f"crashed-review hold: {reviewer_environment.POST_FAILURES.pop(0)}"
        _write_failures.append(err)
    return True


def _hold_without_spending_the_retry(pr: dict) -> bool:
    """A crashed head that carries evidence, while an unreleased hold already
    stands somewhere in this repository: hold it now, for free.

    One runner, one environment — the re-dispatch this head would spend has
    already been spent on the pull request next door and has already crashed,
    and the second identical failure anywhere on this runner is the proof.
    Without this the outage costs one wasted critic run per open PR, which is
    the DRE-2049 burst the pacing cap exists to prevent.

    False (and the ordinary one re-dispatch) when the card carries no evidence
    for this head: a crash with no named cause is not this class, however
    broken the runner next door is.
    """
    card = branch_card(pr["headRefName"])
    if not card:
        return False
    return _hold_crashed_review(pr, card, linear_ops.comment_bodies(card))


def _limit_recovery_owns(pr: dict, bodies: list[str], run_id: str) -> bool:
    """Is this capped head's review a Claude limit death limit recovery is
    still waiting on? Says so on one line when it is (DRE-8690).

    Yes when the card's live marker (`limit_recovery.waiting`) is `kind=claude
    stage=review` and names `run_id`, the crashed review run at this head. On
    2026-11-01 the `🚨 reviewer-down` this cap posted closed both such markers
    — `🚨` is a receipt glyph — and limit recovery stopped watching the two
    reviews it would have re-run. Posting nothing leaves the marker open,
    which keeps its reset clock, the wall-down trigger (a later verdict in the
    repository) and its six-hour stood clock, which reaches a console alert
    on its own (DRE-8632)."""
    marker = limit_recovery.waiting(bodies)
    if (not run_id or marker is None or marker.get("kind") != "claude"
            or marker.get("stage") != "review" or marker.get("run") != run_id):
        return False
    print(
        f"crashed-review: PR #{pr['number']} head {pr['headRefOid'][:8]} — the "
        f"review died on the Claude limit (run {run_id}); limit-recovery owns it "
        "and re-runs it once the wall is down"
    )
    return True


def _report_crashed_review_cap(pr: dict, receipts: int) -> crashed_review_alert.Capped | None:
    """The one automatic re-dispatch is spent: HOLD when the cause is the
    runner's environment, WAIT when it is a Claude limit death limit recovery
    owns, `reviewer-down` when it is neither.

    ONE card read serves every question. `_report_reviewer_down`'s
    idempotency check already fetched `linear_ops.comment_bodies(card)`, and
    the cause is read off the same bodies, so naming the cause costs nothing
    new: an evidence note for THIS head means the medic has already said this
    runner cannot run Claude here, and the report that named no cause and no
    check is replaced by the hold that names both.

    The limit question (DRE-8690) costs one Actions run listing, the crashed
    review run at this head (`_crashed_review_run_at_head`), which the medic's
    marker has to name. The same run id goes into the head's console alert.

    Returns the head's alert row when it reached `_report_reviewer_down` with
    a card to name, else None. With no evidence and no live limit marker the
    existing path runs exactly as it did — the behaviour
    `tests/test_crashed_review_recovery.py` holds unchanged.
    """
    card = branch_card(pr["headRefName"])
    if not card:
        _report_reviewer_down(pr, receipts)  # its own no-card warning
        return None
    bodies = linear_ops.comment_bodies(card)
    if _hold_crashed_review(pr, card, bodies):
        return None
    run_id = _crashed_review_run_at_head(pr["headRefOid"])
    if _limit_recovery_owns(pr, bodies, run_id):
        return None
    _report_reviewer_down(pr, receipts, bodies=bodies)
    return crashed_review_alert.Capped(card, pr["number"], pr["headRefOid"], run_id)


def _read_pr_for_alert(number: int) -> dict:
    """One pull request the open listing does not hold, for the reviewer-down
    alert's resolve (DRE-8690): its state, head and comments. Raises when the
    read fails, and the alert then stays open."""
    pr = json.loads(gh_read(
        "pr", "view", str(number), "--repo", REPO,
        "--json", "number,state,headRefName,headRefOid,baseRefName,comments",
    ))
    if not isinstance(pr, dict):
        raise ValueError(f"PR #{number} read back as {type(pr).__name__}")
    return pr


def _settle_reviewer_down_alerts(capped: list, prs: list[dict], unread: set,
                                 refused: set = frozenset()) -> None:
    """Hand this pass's capped heads to `crashed_review_alert.settle`
    (DRE-8690), with the heads it read as refused for size (DRE-9328). An
    alert never decides the sweep: a fault is one line."""
    try:
        crashed_review_alert.settle(
            capped, REPO_SLUG, unread, repo=REPO, prs=prs,
            read_pr=_read_pr_for_alert, bound=verdict_bound, refused=refused,
        )
    except Exception as e:  # noqa: BLE001 — an alert never fails the sweep
        print(f"{crashed_review_alert.TAG} not settled this pass — "
              f"{type(e).__name__}: {e}")


def _holds_at_head(pr: dict) -> list:
    """The held verdicts bound to this head, oldest first (DRE-9230).

    Read off the critic's own comments only (`critic_comments`, DRE-1998): a
    hold anybody else wrote can neither earn a re-ask nor send a card to
    Triage. A hold carries the head it reviewed on its last line
    (`held_verdict.footer`), so a new commit re-arms everything.
    """
    return held_verdict.holds_at(
        ((c.get("createdAt") or "", c.get("body") or "") for c in critic_comments(pr)),
        pr.get("headRefOid") or "",
    )


def _triage_held_twice(pr: dict, holds: list) -> None:
    """A second held verdict on one head: the card goes to Triage with one
    line naming the pull request, both runs and the held finding (DRE-9230).

    Once per pull request and head — `held_verdict.twice_marker` on the card
    is the key. The move is out of the review lane only, so a card somebody
    already moved is left where it is and nothing is written on it. The line
    is written after the move, so a card the move refused never reads as
    parked. Nothing is dispatched: a third review told the same thing is the
    blind loop #1107 sat in.
    """
    number, sha = pr["number"], pr["headRefOid"]
    card = branch_card(pr["headRefName"])
    if not card:
        print(
            f"WARNING: held-verdict: PR #{number} ({pr['headRefName']}) was "
            "held twice and carries no card id — nowhere to send it"
        )
        return
    if any(held_verdict.twice_marker(number, sha) in b
           for b in linear_ops.comment_bodies(card)):
        print(f"held-verdict: PR #{number} head {sha[:8]} — held twice; "
              f"{card} was sent to Triage for this head already")
        return
    try:
        moved = linear_ops.cmd_advance(card, "Triage", REVIEW_LANE)
    except linear_ops.LinearError as e:
        err = f"held-verdict: {card} (PR #{number}) was not moved to Triage: {e}"
        _write_failures.append(err)
        print(f"ERROR: {err}", file=sys.stderr)
        return
    if not moved:
        print(f"held-verdict: PR #{number} head {sha[:8]} — held twice, but "
              f"{card} is not in {REVIEW_LANE}; left where it is")
        return
    linear_ops.cmd_comment(card, held_verdict.triage_line(number, sha, holds))
    runs = ", ".join(h.where() for h in holds)
    print(f"held-verdict: PR #{number} head {sha[:8]} — held twice ({runs}); "
          f"{card} moved to Triage")


def _size_refusal_at_head(pr: dict) -> str | None:
    """The measured size when the critic refused this head for size, else
    None (DRE-9328).

    Free for every other head: the critic's newest comment, already in the
    listing, has to open the refusal before the head's check runs are read
    again for the head-bound check's title (`review_too_large.size_at_head`
    holds both records to the head). An unreadable second read answers None,
    and the head is read as it always was."""
    bodies = critic_comment_bodies(pr)
    if not bodies or not review_too_large.opens_refusal(bodies[-1]):
        return None
    sha = pr.get("headRefOid") or ""
    return review_too_large.size_at_head(_head_check_runs(sha) or [], bodies, sha)


def _report_review_too_large(pr: dict, size: str) -> None:
    """A head the critic refused for size: its own line on every pass, and ONE
    Green Light question on the card per head (DRE-9328).

    Nothing is re-dispatched — a re-run cannot change the size — nothing is
    raised, and nothing goes on a ledger that turns the sweep red: the
    question is the escalation, asked once. Once per pull request and head —
    `review_too_large.marker` on the card is the key, so a new head that is
    still too large is asked again.

    The move comes first and the question after it, as `_triage_held_twice`
    writes its line: the marker is the only key, so a question posted before
    a move Linear failed would read as done on every later pass, with the
    card still In Review. A move Linear failed writes nothing, and the next
    pass makes the whole park. The move is out of the review lane only, so a
    card somebody already moved stays where it is and is not asked. A
    question that does not post after the move leaves a card in Green Light
    no later pass can tell from a parked one — that goes on the ledger, once."""
    number, sha = pr["number"], pr["headRefOid"]
    print(review_too_large.log_line(number, sha, size))
    card = branch_card(pr["headRefName"])
    if not card:
        print(f"WARNING: {review_too_large.KEY}: PR #{number} "
              f"({pr['headRefName']}) carries no card id — nowhere to ask")
        return
    key = review_too_large.marker(number, sha)
    if any(key in b for b in linear_ops.comment_bodies(card)):
        print(f"{review_too_large.KEY}: PR #{number} head {sha[:8]} — {card} "
              "was asked for this head already")
        return
    try:
        moved = linear_ops.cmd_advance(card, ESCALATED_STATE, REVIEW_LANE)
    except linear_ops.LinearError as e:
        print(f"{review_too_large.KEY}: PR #{number} head {sha[:8]} — {card} "
              f"was not moved to {ESCALATED_STATE} ({e}); nothing asked, the "
              "next pass tries again")
        return
    if not moved:
        print(f"{review_too_large.KEY}: PR #{number} head {sha[:8]} — {card} "
              f"is not in {REVIEW_LANE}; left where it is, nothing asked")
        return
    try:
        linear_ops.cmd_comment(card, review_too_large.question(
            card=card, number=number, sha=sha, size=size))
    except linear_ops.LinearError as e:
        err = (f"{review_too_large.KEY}: {card} (PR #{number}) was moved to "
               f"{ESCALATED_STATE}, and its question did not post: {e}")
        _write_failures.append(err)
        print(f"ERROR: {err}", file=sys.stderr)
        return
    print(f"{review_too_large.KEY}: PR #{number} head {sha[:8]} — {card} moved "
          f"to {ESCALATED_STATE}, asked")


def _report_stale_verdict(pr: dict) -> None:
    """A PR whose newest verdict binds an OLDER sha than its head, with no
    review running or dispatched, is invisible the same way a crashed one
    is: the merge gate rightly ignores the stale verdict (DRE-1990), no
    check is red, and nothing re-reviews on its own (#128 carried an
    APPROVE two commits behind its head through the 2026-08-07 outage).
    ONE report per head, same marker discipline as _report_reviewer_down.

    Re-tested first (DRE-9273): the In Review nudge DOES re-review a head
    with no bound verdict, so the notice is written only when the sweep will
    not (`_stale_verdict_retest`), and it names the re-test that failed. When
    the sweep will, nothing is written and the pass says so in one
    `stale-verdict:` line. Report-only either way: nothing is dispatched."""
    card = branch_card(pr["headRefName"])
    if not card:
        print(
            f"WARNING: stale-verdict: PR #{pr['number']} "
            f"({pr['headRefName']}) carries no card id — nowhere to report"
        )
        return
    sha = pr["headRefOid"]
    marker = f"{STALE_VERDICT_TAG} PR #{pr['number']} @{sha}:"
    if any(marker in b for b in linear_ops.comment_bodies(card)):
        return  # reported once for this head already — idempotent forever
    will, found = _stale_verdict_retest(pr, card)
    if will:
        print(f"stale-verdict: PR #{pr['number']} @{sha[:8]} — {card} is in "
              f"{REVIEW_LANE}, not held, {found} review re-triggers spent at "
              f"this head; the {REVIEW_LANE} nudge re-reviews it, no notice written")
        return
    bodies = critic_comment_bodies(pr)
    reviewed = merge_gate.verdict_sha(
        merge_gate.first_line(bodies[-1]) if bodies else ""
    )
    old = f"an older commit ({reviewed[:8]})" if reviewed else "an older commit"
    linear_ops.cmd_comment(card, pipeline_act.receipt("verdict-left-behind", (
        f"🚨 {marker} open PR #{pr['number']} (branch {pr['headRefName']}) "
        f"has its newest review verdict bound to {old}, not to the current "
        f"head ({sha[:8]}), and no review is running or queued. The merge "
        "gate rightly ignores stale verdicts, so nothing will re-review or "
        "merge this PR on its own — a fresh review of the current commit "
        "is needed. This is NOT a code rejection.\n\n"
        f"Re-tested before posting: {found}, so the sweep will not re-review "
        "this head on its own."
    )))
    print(f"stale-verdict: PR #{pr['number']} reported on {card} — {found}")


def _review_nudge_card(ident: str) -> dict | None:
    """The card as this pass's nudge loop holds it — this repo's, off the
    board read, not a dependabot card (`main`'s `mine`) — or None when the
    loop holds no such card (DRE-9273).

    An idle pass has nothing of this repo's in motion, In Review included,
    and is never made to buy the board read it skipped. A board the door
    held is not read either. Both answer None: the nudge loop reaches no
    card this pass either way."""
    if _idle_pass:
        return None
    try:
        cards = active_cards()
    except BoardNotRead:
        return None
    return next((c for c in cards if c["identifier"] == ident
                 and card_repo(c) == REPO_SLUG and not automation_card(c)), None)


def _stale_verdict_retest(pr: dict, ident: str) -> tuple[bool, str]:
    """Will the sweep re-review this head itself? `(True, "<k>/<cap>")` when
    it will, else `(False, <the re-test that failed, and what it found>)`
    (DRE-9273).

    It will when the card is in the review lane, not held, and its In Review
    nudge has re-triggered the review at this head fewer than
    REVIEW_NUDGE_CAP times (`review_nudges_spent`, off the receipts the
    board read already holds). The nudge loop re-triggers it once the lane's
    window passes, and at the cap holds the card and asks a person
    (`hand_review_nudge_to_person`). Nothing here dispatches."""
    card = _review_nudge_card(ident)
    if card is None:
        return False, f"{ident} is not in this pass's board read"
    lane = card["state"]["name"]
    if lane != REVIEW_LANE:
        return False, f"{ident} is in {lane}, not {REVIEW_LANE}"
    if held(card):
        return False, f"{ident} carries `{HOLD_LABEL}`"
    # REVIEW_NUDGE_CAP, read and never copied: three windows with the head
    # unmoved is a stall, not a slow round (the reasoning beside the
    # constant), so at the cap the nudge stops re-triggering and asks a
    # person — and the notice is written. `0` fails at once: written on the
    # first pass, as before this re-test existed.
    spent = review_nudges_spent(card, REVIEW_NUDGE_KEY, pr["headRefOid"])
    budget = f"{spent}/{REVIEW_NUDGE_CAP}"
    if spent >= REVIEW_NUDGE_CAP:
        return False, f"{budget} review re-triggers are spent at this head"
    return True, budget


def _lift_stale_verdicts(pr: dict, bound: bool, swept: dict[str, dict]) -> None:
    """Answer each standing stale-verdict notice for this open PR whose
    condition has cleared (DRE-9273): ONE comment per notice key, under
    `verdict-caught-up PR #<n> @<sha>:`, naming what changed.

    A notice for `@<sha>` stands while no lift for that key follows it. It
    lifts when the PR's verdict now binds its head (`bound`, the
    `verdict_bound` answer the caller already paid for) — naming the verdict
    and the commit it was written at — or when its head is no longer `<sha>`,
    naming the new head. It moves nothing and removes no label: the notice
    set none.

    Only cards in `swept` — this repo's cards in the pass's board read — are
    re-checked, and one whose window carries no notice for this PR is not
    read further, so the lift adds no request. A PR no longer open, or a card
    no longer in the board read, is never re-checked: its merge, close or
    lane move is the visible change. The lift never repeats the notice's
    marker, so the once-per-head check and routing_verdict's substring reader
    of `stale-verdict` still count one notice."""
    ident = branch_card(pr.get("headRefName") or "")
    card = swept.get(ident) if ident else None
    if card is None:
        return
    number, head = pr["number"], pr.get("headRefOid") or ""
    prefix = f"{STALE_VERDICT_TAG} PR #{number} @"
    if not any(prefix in b for b in card_comment_bodies(card)):
        return
    bodies = linear_ops.comment_bodies(ident)
    notice = re.compile(rf"{re.escape(prefix)}([0-9a-f]+):")
    for sha in dict.fromkeys(m.group(1) for b in bodies for m in notice.finditer(b)):
        if any(f"{STALE_VERDICT_LIFT_KEY} PR #{number} @{sha}:" in b for b in bodies):
            continue  # lifted once already
        if sha != head:
            what = f"its head is now {head[:8]}, no longer {sha[:8]}"
        elif bound:
            critic = critic_comment_bodies(pr)
            line = merge_gate.first_line(critic[-1]) if critic else ""
            token = merge_gate.verdict_token(line, merge_gate.CRITIC_MARKER) or "a verdict"
            at = merge_gate.verdict_sha(line) or head
            what = (f"its newest critic verdict, {token} written at {at[:8]}, "
                    f"now binds its head {head[:8]}")
        else:
            continue  # still stands
        linear_ops.cmd_comment(ident, (
            f"🧹 Reconcile: {STALE_VERDICT_LIFT_KEY} PR #{number} @{sha}: the "
            f"notice about PR #{number} at {sha[:8]} no longer holds — {what}. "
            "Nothing was moved or relabeled; this only answers that notice."
        ))
        print(f"stale-verdict: PR #{number} @{sha[:8]} lifted on {ident} — {what}")


def recover_crashed_reviews() -> None:
    """DRE-2282 backstop: un-park agent PRs whose critic CRASHED, bounded.

    For every open, non-draft, non-DIRTY agent/* PR with no verdict bound
    to its current head (has_verdict, DRE-1990):

      * review check still queued/in_progress at the head, or a
        workflow_dispatch review run in flight anywhere → LEAVE ALONE.
        The review stub is cancel-in-progress per PR, so dispatching over
        a live review would cancel it and manufacture the very crash being
        recovered (the DRE-2032 watchdog-kills-its-patient class);
        _review_dispatch_in_flight is deliberately repo-wide and
        fail-closed, exactly as on the dependabot path.
      * crashed review check (completed failure/timed_out/cancelled) →
        ONE retry per head sha — a re-run of the crashed run itself, so its
        new attempt replaces the red check on the head (DRE-5802), or a
        dispatch of the review stub when no such run can be re-run —
        receipted by a
        worker-bot PR comment (CRASHED_REVIEW_RETRY_CAP, the
        DEPENDABOT_RECEIPT_CAP shape — DRE-2071). A new commit changes the
        sha and re-arms the budget. The cap is per HEAD, never per sweep:
        the count lives in the sha-bound receipts, so repeated sweeps can
        never accumulate dispatches the way the DRE-1921 loop did.
      * cap spent → the outage is REPORTED, once per head, on the linked
        card in plain English (_report_reviewer_down) — never looped on —
        and raised as a WARN console alert naming the card on every pass
        (`crashed_review_alert`, DRE-8690), which resolves only on positive
        evidence the review is no longer stuck.
      * cap spent AND the card's live limit marker says the review died on
        the Claude limit (DRE-8690) → nothing posted and nothing raised:
        limit recovery re-runs it once the wall is down.
      * cap spent AND the medic's evidence note says the cause is the
        RUNNER'S ENVIRONMENT (DRE-3431) → a HOLD naming the cause and the one
        command that confirms it, instead of that report. A hold standing
        anywhere in this repository holds the next crashed head with evidence
        for free, and the sweep RELEASES held heads itself on the first critic
        verdict in this repository after the hold, or the re-run act posted on
        the held pull request. A released head that crashes again is held a
        second time, never dispatched a third.
      * a failed check whose run the evidence gate HELD (DRE-9230) — the
        critic's newest word on this head is a hold carrying the head's line
        (`held_verdict`) → not a crash, and never logged or receipted as one.
        The first hold is re-asked ONCE per head under its own
        `held-verdict-reask` receipt, and the re-run review reads why it was
        held (`review_card_context.held_verdict_block`); the re-ask does not
        spend the crash budget. A second hold on the same head moves the card
        to Triage with one line naming the pull request, both runs and the
        held finding, and nothing more is dispatched.
      * a failed check that is the critic's SIZE REFUSAL (DRE-9328) — the
        head-bound check says the head was too large to review, and the
        critic's newest comment says so too (`review_too_large`) → not a
        crash, and never logged, re-dispatched, alerted or receipted as one.
        It is named `review-too-large` on every pass, a standing
        reviewer-down alert for it resolves, and the card is asked once per
        head in Green Light; nothing goes on a red ledger.
      * no crashed check but the newest verdict binds an older sha →
        reported once per head (_report_stale_verdict) — unless the In
        Review nudge will re-review the head itself, which is re-tested
        first and named in the notice when it fails (DRE-9273).
      * a standing stale-verdict notice whose PR, in this listing, now has a
        verdict bound to its head or a new head → lifted once per notice key
        (_lift_stale_verdicts), on a card in the pass's board read only.

    Dispatches — the first re-dispatch and the released ones alike — are paced
    per sweep (CRASHED_REVIEW_SWEEP_CAP, oldest PR
    first — the DRE-2049 burst lesson) and the deferred tail is logged,
    never silently dropped. DIRTY PRs belong to unstick_conflicts; a PR
    with unreadable check runs is skipped (DRE-2034). This path never
    merges, never fires repository_dispatch, and never dispatches a fix or
    build agent — the only workflow it may start is the review, re-run or
    dispatched, i.e. the same hand remedy the 2026-08-07 outage needed eight
    times over.
    The medic's deliberate skip of crashed critics (DRE-1921) is untouched.

    A backstop must never take the sweep down with it: per-PR failures are
    recorded on the fail-loudly rail and the sweep continues (the DRE-2035
    isolation discipline)."""
    prs = _open_pr_listing()
    if prs is None:
        return  # unreadable listing — recorded there, never acted on here
    in_flight = None  # lazy — one workflow_dispatch listing per sweep, only if needed
    eligible = []  # crashed heads with retry budget, dispatched paced below
    # DRE-3431, all three read off the listing already in hand and BEFORE the
    # loop: a hold standing on the last pull request must hold the first one
    # too, so this cannot be an answer that accumulates as the loop walks.
    verdict = _newest_repo_verdict(prs)  # release signal (a), repo-wide
    holds = {p.get("number"): _hold_state(p, verdict) for p in prs}
    standing = any(h.held_at and not h.release for h in holds.values())
    released = []  # held heads whose signal arrived — they join `eligible`
    reasks = {}  # PR number -> the evidence hold its re-ask answers (DRE-9230)
    capped = []  # heads that reached `_report_reviewer_down` (DRE-8690)
    unread = set()  # PRs this pass holds only part of — their alert stays open
    refused = set()  # PRs whose head the critic refused for size (DRE-9328)
    # DRE-9273: the lift re-checks only what an earlier phase already read.
    swept = {c["identifier"]: c for c in board_read_cards() or ()
             if card_repo(c) == REPO_SLUG}
    for pr in prs:
        try:
            if not card_branch(pr.get("headRefName")) or pr.get("isDraft"):
                continue
            if pr.get(THREAD_UNREADABLE):
                # DRE-7510: the verdict or the receipt may sit past the page
                # we hold — recorded by the listing, never acted on here.
                unread.add(pr.get("number"))
                print(
                    f"crashed-review: PR #{pr['number']} — its full comment "
                    "thread could not be read; nothing dispatched, nothing posted"
                )
                continue
            if pr.get("mergeStateStatus") == "DIRTY":
                continue  # unstick_conflicts owns conflicted PRs; the fix re-arms
            sha = pr.get("headRefOid") or ""
            if not sha:
                continue
            bound = verdict_bound(pr)
            try:
                _lift_stale_verdicts(pr, bound, swept)
            except Exception as e:  # noqa: BLE001 — a lift never costs the PR its recovery
                _write_failures.append(f"stale-verdict lift on PR #{pr.get('number')}: {e}")
                print(f"ERROR: stale-verdict lift on PR #{pr.get('number')}: {e}",
                      file=sys.stderr)
            if bound:
                continue  # a verdict still binding this head settles the PR
            checks = _review_checks_at_head(sha)
            if checks is None:
                continue  # unreadable — never act on fabricated data (DRE-2034)
            # A LIVE check at the head is read before DRE-2291's filter: a
            # re-run's new attempt (DRE-5802) is a pull_request run, so its
            # live `call / review` is the only sign of it, and the bound
            # check beside it still records the crash being retried.
            live = any(status != "completed" for status, *_ in checks)
            # DRE-2291: where the head carries the review's own bound check,
            # that IS the outcome — a run-attributed check the dispatch
            # cancelled must not keep speaking for this commit.
            checks = _authoritative_review_checks(checks)
            if live:
                print(
                    f"crashed-review: PR #{pr['number']} head {sha[:8]} has a "
                    "review still running — leaving alone (dispatching would "
                    "cancel it)"
                )
                continue
            if any(c in _REVIEW_CRASH_CONCLUSIONS for _, c, *_rest in checks):
                if in_flight is None:
                    in_flight = _review_dispatch_in_flight()
                if in_flight:
                    print(
                        f"crashed-review: PR #{pr['number']} head {sha[:8]} — "
                        "a workflow_dispatch review run is still in flight; "
                        "waiting, never double-dispatching"
                    )
                    continue
                # DRE-9328: a review the critic REFUSED for size fails its
                # check exactly as a crash does, and it is not one — nobody is
                # down, and a re-run cannot change the size.
                size = _size_refusal_at_head(pr)
                if size is not None:
                    refused.add(pr["number"])
                    _report_review_too_large(pr, size)
                    continue
                # DRE-9230: a verdict the evidence gate HELD fails the review
                # job exactly as a crash does, and it is not one — the critic
                # ran, reviewed and wrote a verdict. The first hold on a head
                # is re-asked once, told why; the second goes to Triage. A
                # re-ask already spent with no second hold behind it is a
                # re-asked review that crashed for real: the crash path below.
                gate_holds = _holds_at_head(pr)
                if len(gate_holds) > held_verdict.REASK_CAP:
                    _triage_held_twice(pr, gate_holds)
                    continue
                if gate_holds and _worker_receipt_count(
                        pr, held_verdict.REASK_TAG, by=is_worker_pool_comment
                ) < held_verdict.REASK_CAP:
                    reasks[pr["number"]] = gate_holds[-1]
                    eligible.append(pr)
                    continue
                # DRE-3431: a runner-environment hold on this head answers the
                # question before the retry budget is consulted — it is an
                # explicit decision to stop, and it stands until a signal
                # says Claude can run here again.
                hold = holds.get(pr.get("number")) or _HoldState("", "")
                if hold.held_at and not hold.release:
                    print(
                        f"crashed-review: PR #{pr['number']} head {sha[:8]} — "
                        "HELD: this runner cannot run Claude and nothing has "
                        "been re-dispatched. Waiting for a critic verdict in "
                        "this repository or the re-run act on the pull request"
                    )
                    continue
                if hold.held_at:
                    released.append((pr, hold.release))
                    continue
                # DRE-7510: a receipt by any slot of the worker pool spends
                # the head's one re-dispatch — #981 carried seven at one head,
                # six of them by slots 2-4 that slot 1 alone never counted.
                receipts = _worker_receipt_count(
                    pr, CRASHED_REVIEW_DISPATCH_TAG, by=is_worker_pool_comment
                )
                if receipts >= CRASHED_REVIEW_RETRY_CAP:
                    stuck = _report_crashed_review_cap(pr, receipts)
                    if stuck is not None:
                        capped.append(stuck)
                    continue
                if standing and _hold_without_spending_the_retry(pr):
                    continue  # the crash next door already spent this retry
                eligible.append(pr)
                continue
            # No crashed review at this head and nothing in flight at it:
            # a verdict bound to a SUPERSEDED sha is the remaining
            # invisible stall (#128's shape). Report-only.
            if critic_comment_bodies(pr):
                if in_flight is None:
                    in_flight = _review_dispatch_in_flight()
                if in_flight:
                    continue  # a live dispatch may be posting the fresh verdict
                _report_stale_verdict(pr)
        except Exception as e:  # noqa: BLE001 — isolate the one PR, sweep the rest
            unread.add(pr.get("number"))
            _write_failures.append(
                f"crashed-review recovery on PR #{pr.get('number')}: {e}"
            )
            print(
                f"ERROR: crashed-review recovery on PR #{pr.get('number')}: {e}",
                file=sys.stderr,
            )
    # DRE-3431: the released heads join the SAME list, so they inherit the
    # pacing, the oldest-first order and the `crashed-review-redispatch`
    # receipt — and that receipt is the counter that lets a head which crashes
    # again be held again rather than dispatched a third time.
    for pr, signal in released:
        print(
            f"crashed-review: PR #{pr['number']} head {pr['headRefOid'][:8]} — "
            f"the runner-environment hold was RELEASED by {signal}; the held "
            "review re-joins the dispatch queue"
        )
        eligible.append(pr)
    from_a_hold = {pr["number"] for pr, _ in released}
    eligible.sort(key=lambda p: p["number"])  # oldest first — drain in arrival order
    for pr in eligible[:CRASHED_REVIEW_SWEEP_CAP]:
        hold = reasks.get(pr["number"])
        if hold is not None:
            # DRE-9230: worded as a hold, never as a crash.
            print(held_verdict.reask_line(pr["number"], pr["headRefOid"], hold))
            how = _retry_crashed_review(pr, noun="held review")
            if how:
                print(f"held-verdict: PR #{pr['number']} — {how}")
                _post_pr_note(pr["number"], held_verdict.reask_notice(pr["headRefOid"], how, hold))
            continue
        # A released head is NOT on its first re-dispatch, and a line saying
        # so would be the kind of reassuring log DRE-1254 was made of.
        budget = (
            "the runner-environment hold is released"
            if pr["number"] in from_a_hold
            else f"1/{CRASHED_REVIEW_RETRY_CAP} for this head"
        )
        print(
            f"crashed-review: PR #{pr['number']} head {pr['headRefOid'][:8]} — "
            "review crashed with no verdict; re-running the crashed run "
            f"({budget})"
        )
        how = _retry_crashed_review(pr)
        if how:
            print(f"crashed-review: PR #{pr['number']} — {how}")
            _post_rereview_receipt(pr, how)
    deferred = len(eligible) - CRASHED_REVIEW_SWEEP_CAP
    if deferred > 0:
        print(
            f"crashed-review: {deferred} eligible PR(s) deferred past the "
            f"per-sweep dispatch cap ({CRASHED_REVIEW_SWEEP_CAP}) — the next "
            "sweep picks them up oldest-first (DRE-2049)"
        )
    # DRE-8690: every capped head is a console alert naming its card, and an
    # alert resolves only on positive evidence — never because a head was
    # skipped this pass.
    _settle_reviewer_down_alerts(capped, prs, unread, refused)


# The fleet-outage backstop (DRE-3435, the sweep half of epic DRE-3420).
# recover_crashed_reviews() above answers "is THIS pull request's review
# stuck?" and re-dispatches per head. It cannot answer the question the
# 2026-09-08 outage actually asked (DRE-3416): seven runs across two
# repositories died the same way inside 68 minutes, every one of them got its
# neutral could-not-run receipt, and NOTHING aggregated them — so no surface
# anywhere said "the reviewer is down". This is that sentence, said once.
#
# Since DRE-7455 it is said as ONE console alert, `reviewer_outage:fleet` at
# CRITICAL, raised and resolved through `pipeline_notice` — no longer as a
# Linear card the sweep filed, appended to, retitled and closed. The alert's
# one row per key is the dedupe: every sweep that finds the outage raises the
# key again, and the door answers a raise while the row is open with a
# `repeat` that delivers nothing, so two repositories' sweeps crossing the
# threshold in the same minute are one alert, not two cards to reconcile.
#
# The DECISION is not here. `scripts/reviewer_down.py` (DRE-3433) is pure:
# given the outcomes a sweep can see, it answers whether the threshold is met
# and composes the title and body, with the threshold read off the act row in
# config/pipeline-acts.json so an operator retunes the alarm by editing a
# number. This is the wrapper.


def _fleet_outage_crashed_run(sha: str) -> tuple[str, str]:
    """(run id, run url) of the head's first crashed review run, or ("", "").

    Read off the Actions run listing for the review workflow at the crashed
    head's commit — the run itself, in the repository it crashed in. NEVER off
    the review check run's `details_url`: when the posting App sets none,
    GitHub fills in the App's homepage, which is not a run (DRE-5292 — DRE-5273
    sent its reader to https://github.com/dreadnought-foundry/agent-bureau).

    The earliest FAILED run is the crash: a head also collects the green
    re-review that ends an outage and runs still in flight, and neither of
    those has a log that ended on the error. An unreadable listing is `None`
    from `gh_actions_read` (already recorded there) and answers the same as an
    empty one — no run found — because naming a run nobody read would be the
    guess this card is filed to remove.
    """
    if not sha:
        return "", ""
    out = gh_actions_read(
        "run", "list", "--repo", REPO, "--workflow", review_workflow(),
        "--commit", sha, "--limit", "20",
        "--json", "databaseId,url,conclusion,createdAt",
    )
    try:
        runs = json.loads(out or "[]")
    except ValueError:
        return "", ""
    crashed = sorted(
        (r for r in runs if isinstance(r, dict)
         and r.get("conclusion") == "failure" and r.get("databaseId")),
        key=lambda r: r.get("createdAt") or "",
    )
    for run in crashed:
        url = str(run.get("url") or "")
        match = _RUN_ID.search(url)
        if match and match.group(1) == str(run["databaseId"]):
            return match.group(1), url
    return "", ""


def _fleet_outage_first_run(outcome, prs: list[dict]) -> reviewer_down.FirstRun:
    """The evidence the FIRST crashed run leaves, for the alert's body.

    Read only on a sweep that raises the outage — three reads (a run listing,
    an Actions log, a file), made while the outage holds and never on a quiet
    sweep. Every one of them degrades to a stated absence rather than to a
    guess:

      * the run url is the head's own crashed review workflow run
        (`_fleet_outage_crashed_run`, DRE-5292) — not the run that happens to
        be newest, and never a check run's `details_url`. No run found is
        said as exactly that, with no url printed in its place;
      * the log tail goes through `gh_actions_read`, i.e. the GH_DISPATCH_TOKEN
        swap, because the App token 403s the Actions API (DRE-2525). `None`
        there means UNREADABLE, and an unreadable log says so and points at the
        run. A fabricated error line on an outage alert would send the operator
        to the wrong one of the three suspects, which is exactly what DRE-3416
        cost;
      * the action reference is read off THIS checkout's own qa-review.yml —
        the pipeline repo is where the pin lives, and the vendor tag moving
        under us is suspect number one.
    """
    pr = next((p for p in prs if p.get("number") == outcome.pr), None)
    sha = (pr or {}).get("headRefOid") or ""
    run_id, run_url = _fleet_outage_crashed_run(sha)
    if run_id:
        log_line = f"log tail unreadable — see {run_url}"
        tail = gh_actions_read("run", "view", run_id, "--repo", REPO,
                               "--log-failed")
        if tail is not None:
            log_line = reviewer_down.error_line(tail)
    else:
        log_line = (
            f"no run found — no failed {review_workflow()} run on this head's "
            "commit could be read, so there is no log to quote"
        )
    workflow = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        ".github", "workflows", "qa-review.yml",
    )
    try:
        with open(workflow, encoding="utf-8") as handle:
            ref = reviewer_down.action_ref(handle.read())
    except OSError:
        ref = ""  # a product-repo checkout has no qa-review.yml of its own
    return reviewer_down.FirstRun(
        repo=outcome.repo, pr=outcome.pr, at=outcome.at,
        run_url=run_url, log_line=log_line, action_ref=ref,
    )


def _fleet_outage_failed(what: str, exc: BaseException) -> None:
    """One failed write on this path, RECORDED rather than raised.

    A failed write lands on the fail-loudly rail and takes the sweep red (the
    DRE-1254 discipline). Since DRE-7455 the one write is the alert: a raise
    the door refused AND whose fallback card could not be filed either comes
    back `lost`, and that is what lands here.
    """
    err = f"reviewer-outage: {what} failed: {exc}"
    _write_failures.append(err)
    print(f"ERROR: {err}", file=sys.stderr)


#: The all-clear's title, word for word as the notice contract gives it: the
#: CEO was emailed when the outage was raised, and is emailed this when it
#: clears, rather than the "Reviewer down since …" text again or nothing.
FLEET_OUTAGE_RECOVERY_TITLE = "Reviewer back — reviews are running again"


def report_fleet_reviewer_outage() -> None:
    """Is the reviewer down across the FLEET? Raise the alert, or clear it.

    FULL sweeps only, immediately after `recover_crashed_reviews` — the two
    read the SAME open-pull-request listing (`_open_pr_listing`), that one
    re-dispatching per head, this one counting across the fleet.

    What it reads, in order:

      1. LOCAL outcomes — `reviewer_down.outcomes_from_pr` over the shared
         listing. Only the neutral could-not-run receipt and critic verdicts
         count; the runner-environment HOLD receipt (DRE-3428) is NOT an
         outcome — it records a second crash whose evidence note is already
         counted, so reading it would count one outage twice.
      2. THE FLEET WITNESS — a second repository's crashes reach this sweep
         only through the medic's note on the Linear card, attributed to the
         repository its run link names (DRE-5291), and `active_cards()`
         has already been read once for this sweep and is served from the pass
         cache. So this step costs ZERO Linear requests, which is the whole
         reason the fleet half is affordable at all.

    What it does with them (DRE-7455):

      * NO could-not-run inside the window from either source, AND a local
        verdict after the newest crash this sweep can see
        (`reviewer_down.back_after`): the outage does not hold, so
        `reviewer_outage:fleet` is resolved with the all-clear copy, timed at
        this sweep in PT. The door answers `not-open` when nothing was raised
        and delivers nothing, so a quiet sweep — the common case, every
        fifteen minutes, in every repo — costs one POST and no Linear request.
        No verdict since the last crash is not proof the reviewer is back,
        only that nobody asked it, so nothing is resolved then.
      * The threshold met: the alert is raised at CRITICAL with the title and
        body `reviewer_down` composes, the first crashed run's evidence and
        the run list included. A long run list is cut to fit by the client,
        never refused. When the door cannot take it, the client files the
        card this sweep used to file — the same title, in Triage, labelled
        `repo:<slug>` and `no-code` — and a raise that could file neither is
        recorded on the fail-loudly rail.
      * Crashes in the window that do not meet the threshold: neither. A
        sweep sees its own repository's crashes on its pull requests and
        another's only through the medic's notes, so two sweeps can read the
        same outage differently; while any crash is still in the window
        another sweep may be raising, and a resolve between two of its raises
        would open the alert again and deliver the outage to the CEO twice.

    A backstop must never take the sweep down with it (DRE-2035): a lost
    raise is recorded on the fail-loudly rail and the sweep continues, red.
    """
    prs = _open_pr_listing()
    if prs is None:
        return  # unreadable listing — recorded there, never acted on here

    local = []
    for pr in prs:
        local.extend(reviewer_down.outcomes_from_pr(pr, REPO_SLUG))
    witness = []
    for card in active_cards():
        # THIS sweep's repository, never the card's `repo:` label (DRE-5291):
        # a note is attributed to the run it links, and one naming this repo
        # is skipped — its crashes are already counted off the listing above.
        witness.extend(reviewer_down.witness_from_comments(
            REPO_SLUG, card["identifier"],
            linear_ops.window_nodes(card.get("comments")),
        ))
    threshold = reviewer_down.threshold_from_registry()
    now = datetime.now(UTC).isoformat().replace("+00:00", "Z")
    # The DECIDER's own window question, asked with the decider's own function:
    # a second "is this recent?" spelled here would be a second answer waiting
    # to disagree with the one that raises the alert.
    fresh = [
        o for o in reviewer_down._window(local + witness, now, threshold.window_s)
        if o.kind == reviewer_down.COULD_NOT_RUN
    ]
    if not fresh:
        back = reviewer_down.back_after(local, witness)
        if back is None:
            print(
                "reviewer-outage: nothing to report — 0 could-not-run in "
                f"the last {threshold.window_s // 60} min, and no verdict after "
                "the last crash, so nothing is cleared"
            )
            return
        print(
            "reviewer-outage: nothing to report — 0 could-not-run in "
            f"the last {threshold.window_s // 60} min, and a verdict at "
            f"{reviewer_down.pt(back.at)} after the last crash ({back.src})"
        )
        pipeline_notice.resolve_notice(
            "reviewer_outage:fleet",
            recovery_title=FLEET_OUTAGE_RECOVERY_TITLE,
            recovery_body=(f"The reconcile sweep at {reviewer_down.pt(now)} found "
                           "the fleet-wide reviewer outage cleared."),
        )
        return

    decision = reviewer_down.decide(local, witness, None, now, threshold)
    if decision.action != reviewer_down.FILE:
        print(
            f"reviewer-outage: {len(fresh)} could-not-run in the window, below "
            "the threshold — nothing raised, and nothing cleared while a crash "
            "is still in the window"
        )
        return
    if REPO_SLUG not in validate_card.VALID_SLUGS:
        # The sandbox (DRE-4577). bureau-harness is outside config/repo-map.json
        # BY DESIGN, so the alert's fallback — a card under its slug — is one
        # `linear_ops.create_card` refuses, and on 2026-09-22 (run
        # 35670916057) that refused write took the sandbox's sweep red, which
        # a harness run waiting on the sandbox read as "sandbox down". What it
        # saw is on this log, and a served repo's sweep — which counts the
        # same fleet witness — raises the alert. Not a failure: nothing was
        # attempted, so nothing lands on the fail-loudly rail.
        print(
            f"reviewer-outage: {len(fresh)} could-not-run in the window, "
            f"but {REPO_SLUG!r} is not a repo the pipeline serves "
            "(config/repo-map.json), so nothing is raised from here — the "
            "outage is on this log, and a served repo's sweep raises the alert"
        )
        return
    # The evidence is read only on a sweep that raises: three reads, while the
    # outage holds. The earliest LOCAL crash, because a witness outcome is a
    # note about a run in another repository — this sweep can read neither
    # its check runs nor its log, and the alert would carry a first run with
    # no evidence at all under it.
    first = next((o for o in fresh if o.pr is not None and o.repo == REPO_SLUG),
                 None)
    decision = reviewer_down.decide(
        local, witness, None, now, threshold,
        first_run=_fleet_outage_first_run(first, prs) if first else None,
    )
    # The fallback is the card this sweep filed before the door existed:
    # Triage, the red-main-repair precedent — the CARD is not broken, the
    # pipeline is. `no-code` and no `agent:*` role: not work to build or plan,
    # and every gate reads `no-code` as "no run is coming for this card".
    outcome = pipeline_notice.raise_notice(
        "reviewer_outage:fleet", severity="CRITICAL",
        title=decision.title, body=decision.body,
        # The title carries its counts, which move from sweep to sweep, so the
        # client finds the open card by the part that does not.
        fallback=NoticeFallback(
            title=decision.title, lane=FLEET_OUTAGE_LANE,
            labels=(f"repo:{REPO_SLUG}", linear_ops.NO_CODE_LABEL),
            dedupe_prefix=reviewer_down.TITLE_PREFIX),
    )
    if outcome == "lost":
        _fleet_outage_failed("raise", RuntimeError(
            "the console door did not take the alert and its fallback card "
            "was not filed — the pipeline-notice line above says why"))
        return
    print(f"reviewer-outage: {outcome} — {decision.title}")


# Dependabot slot-capacity monitor (DRE-2119, found by the DRE-2110
# vendor-boundary audit, checklist Q3/Q5). Vendor behavior at the bound:
# once open-pull-requests-limit PRs are open for an ecosystem, Dependabot
# silently stops opening NEW version-update PRs — including the weekly
# grouped minor/patch (security-relevant) PR. Majors are deliberately
# excluded from the groups, arrive as singles, and the merge gate parks
# them as `human` (condition D) — so unattended majors eat the slots until
# the patch stream starves, with no signal anywhere. No-silent-killers:
# WARN (console-only) at ~80% of the CONFIGURED limit, CRITICAL on the
# fail-loudly rail AT the limit, naming the parked PRs.
DEPENDABOT_CONFIG = ".github/dependabot.yml"  # cwd = the target repo checkout
#: Dependabot's documented default when open-pull-requests-limit is omitted.
DEPENDABOT_DEFAULT_PR_LIMIT = 5
DEPENDABOT_WARN_FRACTION = 0.8

# dependabot.yml names ecosystems by manifest keyword; branch names carry the
# vendor's INTERNAL package-manager token (dependabot/<token>/...). Most pairs
# differ only by "-" vs "_"; these diverge entirely.
_DEPENDABOT_BRANCH_TOKENS = {
    "npm": "npm_and_yarn",
    "gomod": "go_modules",
    "gitsubmodule": "submodules",
    "mix": "hex",
}


def dependabot_branch_token(ecosystem: str) -> str:
    """The branch-segment spelling of a dependabot.yml ecosystem name
    (github-actions -> github_actions, npm -> npm_and_yarn, ...)."""
    return _DEPENDABOT_BRANCH_TOKENS.get(ecosystem, ecosystem.replace("-", "_"))


def parse_dependabot_entries(text: str) -> list[dict]:
    """The `updates` entries of a dependabot.yml body, in file order, each
    {"ecosystem", "directory", "limit": int|None, "groups": [names]}.

    One record per ENTRY, never per ecosystem (DRE-8570): Dependabot applies
    open-pull-requests-limit to each entry, and Foundry runs six npm entries,
    one per manifest folder — keyed by ecosystem, the last overwrote the other
    five. Stdlib on purpose: this sweep runs on the runner's bare python3 —
    reconcile.yml has no pip-install step, so PyYAML is not guaranteed. The
    shape understood here is the one the config guard pins
    (tests/test_dependabot_config.py), and parser drift against the LIVE
    file turns tests/test_dependabot_limit_alerts.py red. The plural
    `directories:` key is not read."""
    result: list[dict] = []
    entry = None
    item_indent = None    # indent of the `- ` update-entry dashes
    groups_indent = None  # indent of the current entry's `groups:` key
    name_indent = None    # indent where that block's group NAMES live
    in_updates = False
    for raw in text.splitlines():
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        if indent == 0:
            in_updates = stripped == "updates:"
            entry = item_indent = groups_indent = name_indent = None
            continue
        if not in_updates:
            continue
        if stripped.startswith("- ") and (item_indent is None or indent == item_indent):
            item_indent = indent
            entry = {"ecosystem": None, "directory": None, "limit": None, "groups": []}
            result.append(entry)
            groups_indent = name_indent = None
            indent += 2
            stripped = stripped[2:].strip()
            if not stripped:
                continue
        if entry is None:
            continue
        if groups_indent is not None and indent <= groups_indent:
            groups_indent = name_indent = None
        key, sep, val = stripped.partition(":")
        if not sep:
            continue  # e.g. a nested list item — not a key
        key = key.strip()
        val = val.split(" #", 1)[0].strip().strip("\"'")
        if groups_indent is not None:
            # The first keyed child of `groups:` sets the name level; only
            # keys AT that level are group names (deeper = patterns/...).
            if not val and (name_indent is None or indent == name_indent):
                name_indent = indent
                entry["groups"].append(key)
            continue
        if key == "package-ecosystem" and val:
            entry["ecosystem"] = val
        elif key == "directory" and val:
            entry["directory"] = val
        elif key == "open-pull-requests-limit":
            try:
                entry["limit"] = int(val)
            except ValueError:
                pass
        elif key == "groups" and not val:
            groups_indent = indent
    return [e for e in result if e["ecosystem"]]


def _dependabot_entry_dir(entry: dict) -> str:
    """The entry's directory as branch segments: "templates/company/web" for
    `/templates/company/web`, "" for the root `/`."""
    return (entry.get("directory") or "").strip("/")


def _dependabot_entry_label(entry: dict) -> str:
    """`npm /templates/company/web` — the ecosystem and the entry's folder,
    `/` for a root entry, so an alert names the one entry it is about."""
    return f"{entry['ecosystem']} /{_dependabot_entry_dir(entry)}"


def dependabot_entry_for(branch: str, entries: list[dict]) -> dict | None:
    """The update entry a Dependabot branch belongs to, or None (DRE-8570).

    A branch reads `dependabot/<token>/<directory>/<name>`, the directory
    segment left out for `/`. Only entries whose ecosystem maps to <token>
    are candidates. An entry with directory `/a/b` matches when the rest of
    the branch starts with the whole segments `a/b/`; a root entry matches
    every branch. The longest matching directory wins, so a root entry gets
    only what no nested entry claims, and `/libraries/js/offline` beats
    `/libraries/js`. A non-default branch-name separator is not read."""
    parts = (branch or "").split("/")
    if len(parts) < 3:
        return None
    token, rest = parts[1], "/".join(parts[2:])
    best, best_depth = None, -1
    for entry in entries:
        if entry.get("directory") is None:
            continue
        if dependabot_branch_token(entry["ecosystem"]) != token:
            continue
        d = _dependabot_entry_dir(entry)
        if d and not rest.startswith(f"{d}/"):
            continue
        depth = len(d.split("/")) if d else 0
        if depth > best_depth:  # ties keep the first entry in the file
            best, best_depth = entry, depth
    return best


def _is_grouped_dependabot_branch(pr: dict, groups: list) -> bool:
    """True when the PR is one of its entry's grouped updates — its branch's
    final segment is `<group-name>-<hash>`. Everything else is a
    single-dependency PR: the human-merge lane condition D parks."""
    last = (pr.get("headRefName") or "").rsplit("/", 1)[-1]
    return any(last.startswith(f"{g}-") for g in groups)


def check_dependabot_capacity() -> None:
    """DRE-2119: WARN/CRITICAL before open-pull-requests-limit starves the
    minor/patch group.

    Read-only monitor, per configured update ENTRY (DRE-8570 — Dependabot
    applies the limit to each entry, not to an ecosystem): count(open
    dependabot-authored PRs whose branch `dependabot_entry_for` places on the
    entry) against that entry's CONFIGURED limit (vendor default 5 when the
    key is omitted; 0 = version updates disabled, skipped). At ceil(80%): a
    WARNING sweep line, console-only. AT the limit: a CRITICAL on the
    fail-loudly rail (_write_failures -> red run -> medic -> Linear), printed
    as an `ERROR:` line, naming the parked human-lane PRs — the singles the
    merge gate never auto-merges, judged by the PR's own entry's groups — so
    the operator decision (merge, or a config `ignore` rule) is forced BEFORE
    Dependabot silently stops opening new version-update PRs.

    Fail-safe per the DRE-2034 read discipline: no config file = the repo
    doesn't run Dependabot, silence; an EXISTING config that parses to
    nothing, or an unreadable PR listing, is a recorded read failure (red
    run), never a quiet zero. Security-update PRs share the branch
    namespace and count too — they occupy slots the same way. A sustained
    at-limit condition re-fires each sweep by design: the pressure IS the
    operator forcing function (same shape as the DEPENDABOT_RECEIPT_CAP
    alert)."""
    try:
        with open(DEPENDABOT_CONFIG, encoding="utf-8") as fh:
            config_text = fh.read()
    except FileNotFoundError:
        return  # no dependabot config -> no limit to starve
    entries = parse_dependabot_entries(config_text)
    if not entries:
        err = (
            f"{DEPENDABOT_CONFIG} exists but no update entries parsed — the "
            "slot-capacity check is blind (parser drift or malformed "
            "config); fix one of them (DRE-2119)"
        )
        _read_failures.append(err)
        print(f"ERROR: {err}", file=sys.stderr)
        return
    try:
        out = gh_read(
            "pr", "list", "--repo", REPO, "--state", "open", "--limit", "100",
            "--json", "number,title,headRefName,author",
        )
        prs = json.loads(out or "[]")
    except (ReconcileReadError, ValueError) as e:
        # An unreadable listing is NOT "0 open PRs — all quiet" (DRE-2034).
        err = f"check_dependabot_capacity: PR listing unreadable: {e}"
        _read_failures.append(err)
        print(f"ERROR: {err}", file=sys.stderr)
        return
    counted: dict[int, list[dict]] = {id(entry): [] for entry in entries}
    for pr in prs:
        if not is_dependabot_pr(pr):
            continue
        entry = dependabot_entry_for(pr.get("headRefName") or "", entries)
        if entry is None:
            # A genuine dependabot PR the mapping can't place still occupies
            # a slot somewhere — invisible would mean undercounting, so say so.
            print(
                f"WARNING: dependabot PR #{pr['number']} "
                f"({pr.get('headRefName')}) matches no configured entry "
                "— the slot count may be low (token mapping or config drift)"
            )
            continue
        counted[id(entry)].append(pr)
    for entry in entries:
        limit = entry["limit"] if entry["limit"] is not None else DEPENDABOT_DEFAULT_PR_LIMIT
        if limit <= 0:
            continue  # 0 disables version updates for the entry
        label = _dependabot_entry_label(entry)
        open_prs = sorted(counted[id(entry)], key=lambda p: p["number"])
        n = len(open_prs)
        if n >= limit:
            parked = [
                p for p in open_prs
                if not _is_grouped_dependabot_branch(p, entry["groups"])
            ]
            listing = ", ".join(
                f"#{p['number']} ({(p.get('title') or '').strip()[:80]})"
                for p in parked
            ) or "none identified — every slot is a grouped PR"
            err = (
                f"CRITICAL: dependabot {label} is at its open-PR limit "
                f"({n}/{limit}) — Dependabot now silently opens NO new "
                f"version-update PRs for {label}, the grouped minor/patch "
                f"(security-relevant) stream included. Parked human-lane "
                f"PR(s) holding slots: {listing}. Operator decision needed "
                "per the majors playbook: merge each, or add a config "
                "`ignore` rule in dependabot.yml (`@dependabot ignore` "
                "does not work on grouped PRs — DRE-2062 — and a per-major "
                "ignore walks down to the next major — DRE-2064)."
            )
            _write_failures.append(err)
            # An ERROR line, because the red exit's summary says "see ERROR
            # lines above" (DRE-8570).
            print(f"ERROR: {err}", file=sys.stderr)
        elif n >= max(1, math.ceil(limit * DEPENDABOT_WARN_FRACTION)):
            print(
                f"WARNING: dependabot {label}: {n}/{limit} open-PR slots used "
                f"— at {limit} Dependabot silently stops opening new "
                "version-update PRs (grouped minor/patch included); merge "
                "or config-ignore the parked PRs before the limit bites "
                "(DRE-2119)"
            )


def report_break_glass() -> None:
    """Print the break-glass count on every full sweep (DRE-2737).

    The number has to be readable without anyone applying a filter or
    remembering to look, so it rides the sweep that already runs. A read that
    fails prints UNKNOWN and returns — a KPI is never worth failing a sweep
    for, and a break-glass count that renders 0 because Linear was down would
    say "the front door is fine", the one conclusion it must never invent.
    """
    try:
        c = break_glass.counts(linear_ops)
        print(break_glass.count_line(c["recorded"], c["owing"]))
        if c["owing_cards"]:
            print("break-glass still owing: " + ", ".join(c["owing_cards"]))
    except Exception as exc:  # noqa: BLE001 — a KPI read never fails the sweep
        print(break_glass.count_line(None, None, error=str(exc)))

#: How far back the eviction report looks — a full day, because the failure it
#: exists to catch outlasts a sweep by hours (DRE-3129). On portico PR #407
#: (DRE-3004) the qa-bot's verdict trigger was evicted at 23:49 PT on
#: 2026-09-02; the old 180-minute window had forgotten it by 02:50, and for the
#: next seven hours of a ten-hour stall the sweep printed "evicted-fix-run: 0
#: verdict trigger(s) … in the last 180 minutes" while the only other signal
#: was the generic `fix-concurrency: WARN`. A detector whose memory is shorter
#: than the failure reports nothing precisely when it matters. Bounded on
#: purpose all the same: the per-run jobs read below is paid once per cancelled
#: run in the window. A run named twice costs a log line; one never named is
#: the DRE-2810 stall.
FIX_EVICTION_WINDOW_MIN = 1440

#: GitHub's maximum page size for an Actions run listing.
FIX_RUNS_PER_PAGE = 100

#: The ceiling on listing pages for ONE eviction report. The depth is derived
#: from the window (see _fix_runs_in_window), so it cannot drift from it; this
#: only stops a repo busy enough to fill the whole window with runs from
#: turning one sweep into an unbounded read. Reaching it is reported as
#: UNKNOWN, never as "nothing was evicted".
FIX_RUNS_MAX_PAGES = 5


def report_fix_concurrency(workflows: str = _WORKFLOWS_DIR) -> None:
    """Audit THIS repo's agent-fix stub on every full sweep (DRE-2810).

    The concurrency group is written in each consumer repo's stub, not in the
    reusable workflow, so "every stub in the fleet carries the grouping" cannot
    be answered from one repository. It can be answered in every repository, on
    the sweep that already runs there: the stub is in the checkout this sweep
    is standing in.

    A stub that still groups on the PR alone is a WARN, not a failure. The
    condition is latent — it costs nothing until a critic returns a verdict
    while a fix run is finishing — and taking a fleet of sweeps red over a
    stub only that repo's own PR can change would be an alarm people learn to
    ignore (standards: WARN at the threshold, CRITICAL when it breaks).
    """
    try:
        problems = fix_concurrency.audit_workflows_dir(workflows)
    except Exception as exc:  # noqa: BLE001 — a report never fails the sweep
        print(f"fix-concurrency: UNKNOWN — could not audit {workflows} ({exc})")
        return
    if not problems:
        print(
            "fix-concurrency: this repo carries no agent-fix stub — nothing "
            "to check."
        )
        return
    for name, found in sorted(problems.items()):
        if not found:
            print(
                f"fix-concurrency: {name} groups Agent Fix runs by PR and "
                "commenter — a bot notice cannot evict a pending "
                "REQUEST_CHANGES trigger."
            )
            continue
        for line in found:
            print(f"fix-concurrency: WARN — {line}")


def _fix_run_job_count(run_id) -> int | None:
    """How many jobs GitHub listed for a run. None when unreadable — never 0,
    which is the very fact the caller is looking for."""
    args = ("api", f"repos/{REPO}/actions/runs/{run_id}/jobs", "--jq", ".total_count")
    out, detail = _actions_read(args)
    if detail is not None:
        _note_actions_read_failure(args, detail)
        return None
    try:
        return int((out or "").strip())
    except ValueError:
        return None


def _eviction_age_minutes(run: dict, now: str | None) -> float | None:
    """How old a run is, or None when GitHub's timestamp did not parse.
    Unreadable is never a fact (DRE-2034), so a run with no usable
    `created_at` is neither inside the window nor evidence the walk is past
    it — one definition, used by both readers below."""
    try:
        return age_minutes(run.get("created_at") or "", now)
    except ValueError:
        return None


def _fix_runs_in_window(
    workflow: str, now: str | None
) -> tuple[list[dict] | None, str | None]:
    """Every Agent Fix run GitHub lists back to the edge of the window.

    The window and the listing's depth are ONE decision (DRE-3129). Pages are
    read newest-first and the walk stops at the first page that reaches past
    `FIX_EVICTION_WINDOW_MIN`, so widening the window widens the listing by
    construction. The fixed `per_page=30` this replaced was a few hours of a
    busy repo's Agent Fix traffic — a 24-hour window read off it would have
    been the same blindness wearing a bigger number.

    Only the listing is paged; the per-run jobs read stays where it was, paid
    once per CANCELLED run inside the window and never for the rest.

    Returns `(runs, gap)`:
      * `(None, None)`   — this repo has no Agent Fix stub. Absence is a third
                           answer, never a failure (DRE-2525).
      * `(None, line)`   — the first page was unreadable; `line` is what the
                           sweep should say instead of a count.
      * `(runs, None)`   — the walk reached the far edge of the window.
      * `(runs, line)`   — a partial read: what was listed is real, and `line`
                           names the part of the window this sweep could not
                           see.
    """
    runs: list[dict] = []
    for page in range(1, FIX_RUNS_MAX_PAGES + 1):
        args = ("api",
                f"repos/{REPO}/actions/workflows/{workflow}/runs"
                f"?per_page={FIX_RUNS_PER_PAGE}&page={page}",
                "--jq", fix_concurrency.RUNS_JQ)
        out, detail = _actions_read(args)
        if detail is not None:
            # Absence is adjudicated BEFORE the failure is recorded, or a repo
            # with no fix stub takes the sweep red (DRE-2525).
            if page == 1 and workflow_on_default_branch(workflow) is False:
                return None, None
            _note_actions_read_failure(args, detail)
            gap = (
                "evicted-fix-run: UNKNOWN — the Agent Fix run listing was "
                "unreadable, so this sweep cannot say whether a verdict "
                "trigger was evicted."
                if page == 1 else
                f"evicted-fix-run: UNKNOWN — page {page} of the Agent Fix run "
                f"listing was unreadable, so this sweep read back less than "
                f"the {FIX_EVICTION_WINDOW_MIN}-minute window."
            )
            return (None, gap) if page == 1 else (runs, gap)
        try:
            listed = json.loads(out) if out else None
        except ValueError:
            listed = None
        if not isinstance(listed, list):
            gap = (
                "evicted-fix-run: UNKNOWN — the Agent Fix run listing did not "
                "parse, so this sweep cannot say whether a verdict trigger was "
                "evicted."
                if page == 1 else
                f"evicted-fix-run: UNKNOWN — page {page} of the Agent Fix run "
                f"listing did not parse, so this sweep read back less than the "
                f"{FIX_EVICTION_WINDOW_MIN}-minute window."
            )
            return (None, gap) if page == 1 else (runs, gap)
        runs.extend(listed)
        past_the_edge = any(
            (age := _eviction_age_minutes(run, now)) is not None
            and age > FIX_EVICTION_WINDOW_MIN
            for run in listed
        )
        if past_the_edge or len(listed) < FIX_RUNS_PER_PAGE:
            return runs, None
    oldest = runs[-1].get("created_at") if runs else "?"
    return runs, (
        f"evicted-fix-run: UNKNOWN — the listing stopped at "
        f"{FIX_RUNS_MAX_PAGES} pages of {FIX_RUNS_PER_PAGE} runs, back only as "
        f"far as {oldest}, without reaching the {FIX_EVICTION_WINDOW_MIN}-minute "
        "window. An eviction older than that was not read."
    )


def report_evicted_fix_runs(now: str | None = None) -> None:
    """Name every Agent Fix run cancelled before it started a job (DRE-2810).

    A `cancelled` Agent Fix run has two meanings and GitHub records them
    identically: a duplicate dispatch nobody was waiting on, and a
    REQUEST_CHANGES verdict evicted from the concurrency queue by a run that
    went on to skip. The second one stalls a PR indefinitely with every run
    reporting success, and on PR #199 it read as the first.

    The actor tells them apart — on an `issue_comment` run it is the commenter
    — so a run triggered by the qa-bot and cancelled before any job started is
    a verdict that never reached the fix agent, and it is reported as one.

    It looks back `FIX_EVICTION_WINDOW_MIN`, over a listing read to the same
    depth (`_fix_runs_in_window`) — the memory has to outlast the stall, or the
    report goes quiet exactly while the PR is stuck (DRE-3129).

    This is a report, not a repair: the grouping fix is what stops the
    eviction, and re-dispatching off a log line would race the sweeps that
    already own PR recovery.
    """
    runs, gap = _fix_runs_in_window(fix_workflow(), now)
    if gap:
        print(gap)
    if runs is None:
        return

    lost = duplicates = 0
    for run in runs:
        if not fix_concurrency.is_cancelled(run):
            continue
        age = _eviction_age_minutes(run, now)
        if age is None or age > FIX_EVICTION_WINDOW_MIN:
            continue
        jobs = _fix_run_job_count(run.get("id"))
        if jobs is None:
            print(
                f"evicted-fix-run: UNKNOWN — could not read the job list for "
                f"run {run.get('id')}, so whether it ever started is unknown."
            )
            continue
        if not fix_concurrency.never_started(jobs):
            continue  # cancelled mid-work: a timeout or a human, not an eviction
        if fix_concurrency.trigger_kind(run) != fix_concurrency.TRIGGER_VERDICT:
            duplicates += 1
            continue
        lost += 1
        print(fix_concurrency.eviction_report(
            run, fix_concurrency.evictor_of(run, runs)))
    print(
        f"evicted-fix-run: {lost} verdict trigger(s) and {duplicates} no-op "
        f"trigger(s) were cancelled before starting in the last "
        f"{FIX_EVICTION_WINDOW_MIN} minutes."
    )


def report_epic_growth(epics: set[str]) -> list[tuple[str, int]]:
    """Refresh each active epic's growth artifact on every full sweep (DRE-2739).

    The epic shows what it was green-lit at and what it is now — approved at
    nine cards, running at fourteen. Nobody polices the number; it just has to
    be visible, because silent accretion turns an approved scope into an
    unapproved one with no single decision being wrong. Riding the sweep that
    already runs is what makes it visible without anyone remembering to look.

    Far past the approval the CEO is asked (DRE-6414): an epic whose cards
    still open (DRE-6501 — not Done, Canceled or Duplicate) are past the
    threshold in `config/epic-growth.json` with no growth question open gets
    one (`ask_epic_growth_question`), and an open one is settled on his
    answer (`settle_epic_growth_question`) — after the refresh, never on an
    idle pass, and never off a refresh that reported `contended`.

    A read that fails prints and moves on: a KPI is never worth failing a sweep
    for, and one epic's unreadable history must not cost the others theirs.

    Returns the epics at or above `COMMENT_CAP_WARN` comments, as
    `(identifier, count)` pairs, for the one summary line at the end of the
    sweep (DRE-3343). An epic whose count Linear did not answer with is NOT in
    that list: absent data is not a number, and a warning nobody can act on is
    worse than the silence it replaces.

    Read off the pass's epic record (DRE-3644): ONE batched read for every
    epic — none at all on a full sweep, where the close has already read them
    — instead of the epic's own read plus its comment count, per epic, every
    pass (26 of the 56 reads the live sweep of 2026-09-20 spent). An epic the
    batch did not answer is read alone, as before, and says so.
    """
    near_cap: list[tuple[str, int]] = []
    try:
        records = epic_records(epics)
    except Exception:  # noqa: BLE001 — a KPI read never fails the sweep
        # Every epic is then read alone below, and each one says why.
        records = {}
    for epic in sorted(epics):
        record = records.get(epic)
        if record is None:
            print(f"epic-growth: {epic} read alone — {epic_record_gap(epic)}")
        try:
            report = mid_epic.refresh_epic_growth(linear_ops, epic, issue=record)
        except Exception as exc:  # noqa: BLE001 — a KPI read never fails the sweep
            print(f"epic-growth: {epic} unknown — Linear did not answer ({exc})")
            continue
        if report["unrecorded"]:
            print(
                f"epic-growth: {epic} grew without its plan changing — "
                + ", ".join(report["unrecorded"])
            )
        if report.get("capped"):
            # The epic refused the notices this refresh owed it. The sweep says
            # so and carries on — before DRE-3343 this raised, and one full epic
            # took the whole phase down with it.
            print(f"epic-growth: {epic} took no comment — {report['capped']}")
        # The growth question (DRE-6414): an open one is settled on his answer,
        # and an epic past the threshold with none open is asked. What crosses
        # is the cards still open, never every card (DRE-6501): DRE-4721 was
        # asked at 50 with 48 finished. Never on an idle pass, and never off a
        # contended refresh — its numbers came from a read already known to be
        # stale.
        if not _idle_pass and not report.get("contended"):
            try:
                open_question = next(
                    (q for q in report.get("questions") or []
                     if q.get("status") == mid_epic.QUESTION_OPEN), None)
                if open_question is not None:
                    settle_epic_growth_question(epic, open_question, report.get("approved"))
                elif epic_growth.crossed(report.get("approved"), report.get("open")):
                    ask_epic_growth_question(epic, report)
            except Exception as exc:  # noqa: BLE001 — one epic's question never ends the phase
                _write_failures.append(f"epic-growth question on {epic}: {exc}")
                print(f"ERROR: epic-growth: {epic} question — {exc}", file=sys.stderr)
        total = report.get("comments")
        if total is None:
            continue
        warning = linear_ops.comment_cap_warning(epic, total)
        if warning:
            print(warning)
            near_cap.append((epic, total))
    return near_cap


def repo_epics(active: list[dict]) -> set[str]:
    """Identifiers of THIS repo's active epics — read off the SHAPE.

    Epics are containers, not work: they carry no PR and sit In Progress for
    the life of their children — never nudged, never counted against the WIP
    cap. They DO close themselves when finished.

    Epic-ness is `card_is_epic()`, the one helper (DRE-3044). This kept a second
    spelling — a label test over the planner-ownership label `card_is_epic`
    documents — and that label answers a different question: every card the
    relay dispatches to `plan.yml` from Planning wears it, one-offs included. It
    only ever LOOKED right because `promote_ready` held the same wrong test, so
    nothing wearing the label could reach an active lane to be miscounted here.
    Fix promotion alone and this set swallows every promoted one-off — each one
    subtracted from the WIP count fed to `promote_ready(active_count=...)` in
    `main`, so MAX_WIP silently admits more concurrent work than it caps.
    """
    mine = [c for c in active if card_repo(c) == REPO_SLUG]
    return {c["identifier"] for c in mine if card_is_epic(c)}


def closable_epics(cards: list[dict], lane: str) -> set[str]:
    """This repo's epics among `cards`, all read from `lane`, when that lane is
    one an epic closes from (`EPIC_CLOSE_LANES`, DRE-6410) — otherwise none.

    The lane is the read's, not the card's: `backlog_children`' Linear query
    selects no lane, because every row it returns is in Queued."""
    return repo_epics(cards) if lane in EPIC_CLOSE_LANES else set()


def rereview_watch_scope(epics) -> tuple[set[str], Callable[[str], str | None]]:
    """The epics the re-review watcher is handed, and the lane reader handed
    beside them (DRE-5286).

    `epics` is `repo_epics(mine)`, read off `active_cards()` over
    SWEEP_STATES — which never holds Planning. Under DRE-5268 the second
    critic reads a plan while its epic sits in Planning, so without this the
    watcher DRE-5278 built is never handed an epic whose hand-off dropped,
    and the stall watchdog leaves exactly those epics to it
    (`_with_the_critics`). So this repo's Planning epics WITH CHILDREN join
    them — the same set that skip covers, read through the one predicate both
    share (`_watched_planning_epic`) — off the Planning board read the
    watchdog already paid for. The lane reader answers for both off the same
    snapshot, and `rereview_watch.report` does the lane filtering, so this
    costs no request.
    """
    board = active_cards(SWEEP_STATES + PLANNING_LANE)
    planning = {
        c["identifier"] for c in board
        if c["state"]["name"] in PLANNING_LANE and _watched_planning_epic(c)
    }
    lanes = {c["identifier"]: c["state"]["name"] for c in board}
    return set(epics) | planning, lanes.get


def wip_base(active: list[dict]) -> list[dict]:
    """The cards the WIP room is counted over — ONE answer for every path that
    asks how much room this sweep has (DRE-4934).

    This repo's cards, minus the automation cards (`automation_card`) and minus
    the epics (`repo_epics`). `wip_count` of this list is what promotion is
    budgeted against, and it is the list main()'s nudge loop walks.

    limit-recovery used to count the WIDER set — every active card of the
    repo, epics and automation cards included — so the two disagreed about the
    same number. DRE-4811 died on Linear's hourly quota and sat promoted for
    about twenty hours, every sweep printing "the WIP room is spent" beside a
    promotion step reading `WIP 3+0/12`, with seven cards blocked behind it.
    Both now read this helper, so a card promotion would dispatch is
    re-dispatched too.
    """
    mine = [c for c in active if card_repo(c) == REPO_SLUG and not automation_card(c)]
    epics = repo_epics(mine)
    return [c for c in mine if c["identifier"] not in epics]


def _check_run_annotations(job_id) -> list | None:
    """One job's annotations (a job's id IS its check run's id), or None when
    they could not be read.

    On GH_TOKEN, the main App, because it is the token proven to hold the
    Checks permission (it writes the head-bound review check,
    publish_review_check.py). Not GH_DISPATCH_TOKEN: the stub grants the
    workflow's own token `actions` and `contents` and no `checks`. Not
    GH_READ_TOKEN: the pool Apps' checks permission was never verified.
    Read only for a cancelled default-branch CI run, so it costs nothing on a
    pass with none.
    """
    args = ("api", f"repos/{REPO}/check-runs/{job_id}/annotations?per_page=100")
    p = subprocess.run(  # nosec B603 B607 — fixed-arg gh call, shell=False
        ["gh", *args], capture_output=True, text=True, check=False,
    )
    if p.returncode != 0:
        _degrade("runner-lost", f"job {job_id}'s annotations",
                 f"rc={p.returncode}: {p.stderr.strip()[:400]}",
                 then="re-running nothing for its run this sweep")
        return None
    try:
        data = json.loads(p.stdout or "[]")
    except ValueError:
        _degrade("runner-lost", f"job {job_id}'s annotations",
                 f"unparseable answer: {p.stdout[:200]!r}",
                 then="re-running nothing for its run this sweep")
        return None
    return data if isinstance(data, list) else None


class _RunnerLostOps:
    """`runner_lost.Client` for this sweep (DRE-5901): the Actions reads and
    the re-run go out on GH_DISPATCH_TOKEN, as every other Actions call here
    does (`_actions_read`, `gh_dispatch` — the App token 403s on Actions);
    the annotations on GH_TOKEN (`_check_run_annotations`). An unreadable
    answer is None and a `DEGRADED:` line, never an empty list.

    `branch` is the default branch the step read (DRE-9214), which after a
    rate limit is its own re-read, not `default_branch()`'s cached answer.
    None reads `default_branch()`, as before."""

    def __init__(self, branch: str | None = None):
        self._branch = branch

    def _read(self, path: str, what: str, key: str | None = None):
        out, detail = _actions_read(("api", path))
        if detail is not None or out is None:
            _degrade("runner-lost", what, detail or "the Actions read answered nothing",
                     then="re-running nothing for it this sweep")
            return None
        if out == "":
            # The quiet no-token path (a local run): passed through as empty,
            # `gh_actions_read`'s rule, rather than guessed at.
            return [] if key else None
        try:
            data = json.loads(out)
        except ValueError:
            _degrade("runner-lost", what, f"unparseable listing: {out[:200]!r}",
                     then="re-running nothing for it this sweep")
            return None
        if key is None:
            return data if isinstance(data, dict) else None
        found = data.get(key) if isinstance(data, dict) else None
        return found if isinstance(found, list) else None

    def runs(self):
        branch = urllib.parse.quote(self._branch or default_branch(), safe="")
        return self._read(
            f"repos/{REPO}/actions/runs?branch={branch}&event=push&per_page=100",
            "the default branch's CI runs", "workflow_runs")

    def jobs(self, run_id, attempt):
        return self._read(
            f"repos/{REPO}/actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100",
            f"run {run_id}'s jobs", "jobs")

    def annotations(self, job_id):
        return _check_run_annotations(job_id)

    def rerun(self, run_id) -> None:
        gh_dispatch("run", "rerun", str(run_id), "--failed", "--repo", REPO)

    def report_window(self):
        """This pass's report window, off GitHub's record of this sweep's own
        runs (`runner_lost.window_from`), or None when it could not be read."""
        own_id = os.environ.get("GITHUB_RUN_ID") or ""
        if not own_id.isdigit():
            return runner_lost.Window(defer="this pass is not an Actions run")
        own = self._read(f"repos/{REPO}/actions/runs/{own_id}", "this sweep's own run")
        if own is None:
            return None
        if own.get("event") != "schedule":
            return runner_lost.window_from(own, [])
        previous = self._read(
            f"repos/{REPO}/actions/workflows/{own.get('workflow_id')}/runs"
            "?event=schedule&status=completed&per_page=20",
            "this sweep's earlier scheduled runs", "workflow_runs")
        if previous is None:
            return None
        return runner_lost.window_from(own, previous)


#: What a default branch's name looks like here — enough to tell a branch
#: from a gh error body, not git's whole ref grammar.
_BRANCH_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._/+-]*")

#: How long, in all, the runner-lost step waits on GitHub's rate limit when
#: its read of the default branch is refused, and how many times it asks
#: again (DRE-9214). On 2026-11-04 agent-bureau's step was refused four times
#: with `API rate limit exceeded for installation ID 123249480`, and each time
#: the installation had about 4,800–5,400 of its 5,500 calls left minutes
#: later: limits that lift in seconds to a minute or two, each of which cost
#: the pass every stranded-run re-run.
#:
#: The step's share of the sweep's 10-minute job is two minutes at worst:
#: 60 s of waiting plus two re-reads that each run to their timeout. That
#: share is the step's own — `gh_read`'s per-sweep retry budget
#: (GH_READ_RETRY_BUDGET) does not pay for it and is not spent by it, and a
#: pass whose read answers spends nothing at all. An hour's bucket that is
#: truly empty asks for its reset, which no wait here could reach; the step
#: does not wait it, and says what GitHub asked for.
RUNNER_LOST_RATE_LIMIT_WAIT_SECONDS = 60
RUNNER_LOST_RATE_LIMIT_WAITS = 2
#: The wait when the refused answer names none — always the first, because
#: `default_branch()`'s silent read kept no headers — doubled each time:
#: 20 s, then 40 s, exactly the bound above.
RUNNER_LOST_RATE_LIMIT_BACKOFF = 20
#: The `subprocess.run` timeout on each re-read, so a hung call cannot carry
#: the step past its share.
RUNNER_LOST_READ_TIMEOUT = 15


def _is_branch_name(name: str) -> bool:
    return bool(_BRANCH_NAME.fullmatch(name)) and ".." not in name


def _rate_limit_ask(headers: dict, waited: int) -> int:
    """The seconds a rate-limited answer asks for: its `retry-after`; else,
    when `x-ratelimit-remaining` is 0, until its `x-ratelimit-reset`; else
    the backoff, doubled for each wait already made. The groom lookups' rule
    (`groom_lookups._rate_limit_wait`, DRE-8859), on this step's backoff."""
    after = dispatch_pool._int_or_none(dispatch_pool._header(headers, "retry-after"))
    if after is not None and after >= 0:
        return after
    remaining = dispatch_pool._int_or_none(
        dispatch_pool._header(headers, "x-ratelimit-remaining"))
    reset = dispatch_pool._int_or_none(dispatch_pool._header(headers, "x-ratelimit-reset"))
    if remaining == 0 and reset is not None:
        return max(0, math.ceil(reset - time.time()))
    return RUNNER_LOST_RATE_LIMIT_BACKOFF * 2 ** waited


def _asks_for_a_wait(headers: dict) -> bool:
    """True when a refused answer's headers say it is a rate limit: a
    `retry-after`, or no calls left. Not `x-ratelimit-reset` alone — every
    GitHub answer carries it, a permission refusal included."""
    if dispatch_pool._header(headers, "retry-after") is not None:
        return True
    return dispatch_pool._int_or_none(
        dispatch_pool._header(headers, "x-ratelimit-remaining")) == 0


def _reread_default_branch() -> tuple[str | None, dict, str, bool]:
    """One `gh api -i repos/:r`, on the same token `default_branch()` reads
    with: (the branch or None, the answer's headers, what GitHub said when it
    refused, whether that refusal was a rate limit — by its words or by its
    headers). `-i` because the headers are what say how long a limit wants."""
    try:
        p = subprocess.run(  # nosec B603 B607 — fixed-arg gh call, shell=False
            ["gh", "api", "-i", f"repos/{REPO}"], capture_output=True, text=True,
            check=False, timeout=RUNNER_LOST_READ_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        return None, {}, f"no answer in {RUNNER_LOST_READ_TIMEOUT} s", False
    head, body = groom_lookups._split(p.stdout)
    headers = groom_lookups._headers(head)
    if p.returncode != 0:
        said = " ".join((p.stderr.strip() or body).split())[:400]
        limited = _is_rate_limit_refusal(f"{p.stderr}\n{body}") or _asks_for_a_wait(headers)
        return None, headers, said, limited
    try:
        name = json.loads(body).get("default_branch")
    except (ValueError, AttributeError):
        name = None
    if isinstance(name, str) and _is_branch_name(name):
        return name, headers, "", False
    return None, headers, f"not a branch name: {body[:200]!r}", False


def _runner_lost_branch() -> str | None:
    """The default branch for the runner-lost step, or None after one
    `DEGRADED:` line saying why the step re-runs nothing this pass.

    `default_branch()` first, as before: a name is the answer, at no cost.
    When it handed back GitHub's rate-limit refusal instead (DRE-9214), the
    step waits as GitHub asks and reads again, at most
    RUNNER_LOST_RATE_LIMIT_WAITS times and RUNNER_LOST_RATE_LIMIT_WAIT_SECONDS
    in all. A wait past what is left is not waited. Still refused at the
    bound, the line says "rate-limited" and the waits it made — never
    "unreadable", which hid four short limits in one day.

    The re-read is the step's own: `default_branch()`'s cached answer is left
    exactly as it was, so no other step reads the branch differently."""
    branch = default_branch()
    if _is_branch_name(branch):
        return branch
    what = f"{REPO}'s default branch"
    if not _is_rate_limit_refusal(branch):
        _degrade("runner-lost", what, f"not a branch name: {branch[:200]!r}",
                 then="re-running nothing this sweep")
        return None
    budget = RUNNER_LOST_RATE_LIMIT_WAIT_SECONDS
    refusal = " ".join(branch.split())[:400]
    headers: dict = {}
    waits: list[int] = []
    asked = None
    while len(waits) < RUNNER_LOST_RATE_LIMIT_WAITS:
        seconds = _rate_limit_ask(headers, len(waits))
        left = budget - sum(waits)
        if seconds > left:
            asked = (seconds, left)
            break
        waits.append(seconds)
        print(f"gh-read: GitHub refused the runner-lost step's read of {what} "
              f"for rate limit — waiting {seconds} s and asking again (wait "
              f"{len(waits)} of {RUNNER_LOST_RATE_LIMIT_WAITS}, {sum(waits)} s "
              f"of its {budget} s)")
        time.sleep(seconds)
        found, headers, said, limited = _reread_default_branch()
        if found is not None:
            return found
        if not limited:
            _degrade("runner-lost", what, said, then="re-running nothing this sweep")
            return None
        refusal = said
    waited = ", then ".join(f"{w} s" for w in waits)
    if asked is not None:
        then = (f"re-running nothing this sweep after waiting {waited}; GitHub "
                f"then asked for {asked[0]} s, past the {asked[1]} s left of "
                f"the step's {budget} s")
    else:
        then = (f"re-running nothing this sweep after waiting {waited} "
                f"({sum(waits)} s of the step's {budget} s) and asking again each time")
    _degrade("runner-lost", what, refusal, then=then, state="rate-limited")
    return None


def rerun_runner_lost_ci() -> None:
    """DRE-5901: re-run, once, a default-branch CI run whose every non-green
    job GitHub cancelled "not acquired by Runner" — and report, once, a re-run
    attempt lost the same way. The rule is `runner_lost`'s; this is the wiring.

    The medic never sees such a run (its door wakes on failure and timed_out,
    in every repo's stub), and nothing else re-runs a main CI run, so the
    release train had nothing to ship until the next merge (2026-10-05, run
    37362862791, more than two hours). This sweep runs in every repo that
    consumes the pipeline, so the rule does too. Not a Linear writer, so not
    behind the off-rail fence; and not behind the idle check, because an idle
    board is exactly when a stranded train goes unnoticed. A refused re-run is
    a write failure and turns the run red.

    The branch is `_runner_lost_branch()`'s: `default_branch()` is the silent
    gh(), and a refused call hands back its JSON error body, which would
    otherwise go into the listing's URL as the branch and come back as an
    empty list that says nothing was lost. A rate-limited one is waited out
    and read again first (DRE-9214).
    """
    branch = _runner_lost_branch()
    if branch is None:
        return
    for line in runner_lost.sweep(REPO, branch, _RunnerLostOps(branch)):
        if line.startswith("ERROR:"):
            _write_failures.append(line)
            print(line, file=sys.stderr)
        else:
            print(line)


def recover_limit_deaths() -> None:
    """DRE-3171: re-enter the stage a limit death left, once the window has
    reset or the account has switched. The decision lives in limit_recovery;
    this is the sweep's half — the board it already read, this repo's cards
    (an unlabelled Planning card is everybody's, flag_stalled_planning's rule),
    the WIP room, and the three writes made AS the sweep (DRE-2859: the lane
    contract names the actor, and the actor is this module). Its own guard: a
    fault in recovery is logged and never costs the sweep the rest of its
    pass. `CLAUDE_ACCOUNT` is the seam DRE-3170 fills; unset, only the clock
    can trigger.

    The board is every lane the sweep reads, `SWEPT_LANES`, not the default
    `SWEEP_STATES` (DRE-4211). A classify or plan death leaves its card in
    Planning, and the recovery re-enters it from there by bouncing it through
    Intake. Handed only the start lanes and In Review, the pass never saw
    those cards, and every planner run a limit killed had to be re-sent by
    hand. `SWEPT_LANES` is exactly what the sweep's one board read covers, so
    the wider list costs no Linear request.

    The WIP room is promotion's own — the cap minus `wip_count(wip_base(...))`
    over `active_cards()`, the lanes promotion counts — never a count of this
    repo's whole board (DRE-4934), and never of the Planning and Intake cards
    this pass now also sees: a card waiting on a plan holds no build slot.

    A limit death whose marker Linear refused (DRE-5837) is read first, off
    the run's own record (`backfill_limit_records`), so the card it names
    carries its marker before the recovery reads the board.

    A pass that re-enters nothing says so in one line (DRE-5519).

    An `ERROR:` line carrying `limit_recovery.STOOD_PHRASE` is a marker past
    its clock (DRE-4208) and goes on `_stale_defects`, which the medic reads
    as a deliberate red (DRE-6467); every other `ERROR:` line is a re-entry
    that did not land and goes on `_write_failures`.

    Every card it moves or posts a receipt on is recorded in
    `_limit_recovered` (DRE-5841), so the Planning watchdog later in this pass,
    reading the same snapshot and its old marker, leaves the card alone.

    The wall-down trigger (DRE-8690) is the time of the newest critic verdict
    in this repository, read by `_newest_repo_verdict` off the sweep's own
    open-PR listing (`_open_pr_listing`) — the listing the crashed-review pass
    reads later anyway, so it costs no GitHub call. An unreadable listing hands
    over None, and the clock alone decides, as before.
    """
    def move(ident: str, lane: str) -> None:
        _limit_recovered.add(ident)
        _moved_or_raise(ident, lane, lanes_now, linear_ops.cmd_state(
            ident, lane, **_door_guard(lanes_now.get(ident))))

    try:
        cards = [c for c in active_cards(SWEPT_LANES) if card_repo(c) in (None, REPO_SLUG)]
        backfill_limit_records(cards)
        wall_down_at = _wall_down_at(_open_pr_listing())
        # The lane each card is in NOW, as this pass knows it: the board's
        # reading, then each move this pass makes. A move decided on the read
        # door's facts is from-lane-conditional on it (item 33), and a refused
        # one raises, so the receipt never claims a re-entry that did not land.
        lanes_now = {c["identifier"]: c for c in cards}
        acted = False
        for line in limit_recovery.recover(
            SimpleNamespace(cmd_comment=_post_limit_receipt), datetime.now(UTC),
            os.environ.get("CLAUDE_ACCOUNT") or None,
            MAX_WIP - wip_count(wip_base(active_cards())),
            rerun=lambda run_id: gh_dispatch(
                "run", "rerun", run_id, "--failed", "--repo", REPO) is None,
            move=move, dispatch=redispatch, cards=cards, wall_down_at=wall_down_at,
        ):
            acted = True
            print(line)
            if line.startswith("ERROR:"):
                # A marker past its clock is a standing defect, not a failed
                # write: nothing failed, a card has stood too long (DRE-4208).
                if limit_recovery.STOOD_PHRASE in line:
                    _stale_defects.append(line)
                else:
                    _write_failures.append(line)
        if not acted:
            print(f"limit-recovery: nothing to re-enter — {len(cards)} card(s) read, "
                  "none with a limit death to recover")
    except BoardHeld as held:
        # Its stood markers were not read, so the ledger is short of them
        # (DRE-8632). An idle pass is not: nothing of this repo's is in motion.
        _ledger_unread.append(f"recover_limit_deaths ({held.reason})")
        raise  # skipped by its phase (Stage 2 item 34)
    except BoardNotRead:
        raise  # an idle pass, skipped by its phase
    except Exception as e:  # noqa: BLE001 — a backstop never aborts the sweep
        _ledger_unread.append(f"recover_limit_deaths ({type(e).__name__})")
        print(f"limit-recovery: skipped this pass ({type(e).__name__}: {e})", file=sys.stderr)


def _wall_down_at(prs: list[dict] | None) -> datetime | None:
    """When the newest critic verdict in this repository landed, or None when
    the listing is unreadable, holds no verdict, or names an unreadable time
    (DRE-8690). A review that succeeded is the proof the Claude wall is down."""
    newest = _newest_repo_verdict(prs) if prs is not None else None
    if not newest:
        return None
    try:
        at = datetime.fromisoformat(newest[0].replace("Z", "+00:00"))
    except ValueError:
        return None
    return at if at.tzinfo is not None else at.replace(tzinfo=UTC)


def _post_limit_receipt(ident: str, receipt: str):
    """The limit recovery's comment write: `receipt` is the recovery's own,
    and the card is recorded as answered this pass (DRE-5841)."""
    _limit_recovered.add(ident)
    return linear_ops.cmd_comment(ident, receipt)


def _limit_record(run_id: str) -> str | None:
    """One run's `limit-death-record` file, or None when it could not be read."""
    with tempfile.TemporaryDirectory() as into:
        _, failed = _actions_read(("run", "download", run_id, "-n",
                                   limit_death_record.RECORD_NAME, "-D", into, "--repo", REPO))
        if failed is not None:
            _degrade("limit-death-record", f"run {run_id}'s record", failed,
                     then="the record is read again next sweep")
            return None
        try:
            with open(os.path.join(into, limit_death_record.RECORD_FILE), encoding="utf-8") as f:
                return f.read()
        except OSError as e:
            _degrade("limit-death-record", f"run {run_id}'s record", e,
                     then="the record is read again next sweep")
            return None


def backfill_limit_records(cards: list[dict]) -> None:
    """DRE-5837: give a card the limit-death marker Linear refused the medic.

    The medic keeps such a death on its own run, as a `limit-death-record`
    artifact; this reads every one in ONE Actions listing and hands them to
    `limit_death_record.backfill`, which writes the marker (put on `cards`
    too, so the recovery below sees it this pass) and deletes what it
    settled. The listing and the downloads go under GH_DISPATCH_TOKEN, the
    token reconcile.yml always sets with Actions access; without it the
    Actions API cannot be told "unreadable" from "none" (`_actions_read`),
    so nothing is read. An unreadable listing is DEGRADED, never red: the
    records are read again next pass, and the recovery still runs — and so it
    does after any other fault in here, which is logged and swallowed.
    """
    if not os.environ.get("GH_DISPATCH_TOKEN"):
        return
    try:
        _backfill_limit_records(cards)
    except BoardNotRead:
        raise
    except Exception as e:  # noqa: BLE001 — the recovery after this must still run
        print(f"limit-death-record: skipped this pass ({type(e).__name__}: {e})",
              file=sys.stderr)


def _backfill_limit_records(cards: list[dict]) -> None:
    listing, failed = _actions_read((
        "api", f"repos/{REPO}/actions/artifacts?name={limit_death_record.RECORD_NAME}&per_page=100"))
    if failed is not None:
        _degrade("limit-death-record", "the artifact listing", failed,
                 then="the records are read again next sweep")
        return
    records = limit_death_record.records_from_listing(listing, _limit_record)
    for line in limit_death_record.backfill(
        linear_ops, cards, records,
        delete=lambda artifact: gh_dispatch(
            "api", "-X", "DELETE", f"repos/{REPO}/actions/artifacts/{artifact}"),
    ):
        print(line)
        if line.startswith("ERROR:"):
            _write_failures.append(line)


def _moved_or_raise(ident: str, lane: str, lanes_now: dict, moved) -> None:
    """After a limit-recovery move: a door-decided move a guard refused
    raises (the recovery records it as not landed); a move that landed
    updates the lane this pass knows the card to be in."""
    card = lanes_now.get(ident)
    if moved is False and _door_guard(card):
        raise ReconcileWriteError(
            f"{ident} was not moved to {lane}: it left "
            f"{((card or {}).get('state') or {}).get('name')!r} since the board was read")
    if card is not None:
        lanes_now[ident] = {**card, "state": {"name": lane}}


def _plan_restart_say(line: str) -> None:
    """The restart pass's one log line, opening `plan-restart: ` (DRE-9492)."""
    print(f"{PLAN_RESTART_PREFIX}: {line}")


def _planning_entered_at(card: dict) -> datetime | None:
    """When the card last entered Planning: its newest move there in Linear's
    history (`linear_ops.lane_history`, one request), else its creation, else
    None. A history read that fails raises — an unreadable entry is not an old
    one."""
    moves = linear_ops.lane_history(card["identifier"])
    entered = next(
        (move.get("createdAt") for move in moves
         if ((move.get("toState") or {}).get("name")) == PLANNING_LANE[0]),
        card.get("createdAt"),
    )
    return _moment(entered)


def _plan_run_status(run_id: str) -> str | None:
    """One plan run's status read fresh, or None when it could not be read.
    The pass's listing is memoised, so a rerun GitHub refused is read again
    here rather than off it."""
    try:
        data = _plan_actions_json(("api", f"repos/{REPO}/actions/runs/{run_id}"))
    except PlanRunsUnreadable:
        return None
    return str(data.get("status") or "") if isinstance(data, dict) else None


def restart_dead_plan_runs() -> None:
    """DRE-9492: restart a card's dead plan run once, within one pass.

    On 2026-12-01 epic DRE-9339 stood in Planning with its plan run dead, and
    two sweeps passed printing nothing about it: `clock_planning_epics` reads
    an epic's plan run only once its children's wait receipt has stood
    `promotion_stall.STALL_MINUTES`, only for an epic with children in Queued,
    and then raises an alarm and restarts nothing. That alarm stays as it is;
    this pass notices such a card within one sweep and restarts its plan once.

    It reads Planning off the pass's board read — every card there is read and
    counted, and every card it leaves alone gets one `plan-restart:` line
    saying why. It keeps the epics (`card_is_epic`) and the cards no
    classifier has shaped yet: a new card is an epic only once its first plan
    run's classifier stamps it, so a run that died before classifying leaves
    an unshaped card. A card shaped anything else (a one-off) is left alone,
    because its run classifies and moves it and plans nothing. Then, cheapest
    first: not another repo's card (`_another_repos_card`, Planning's one
    reading — an unlabelled card is everybody's, since assigning a `repo:`
    label is what Planning does); no `needs-human` or `hand-built`; not
    routed PARKED, whose plan runs are never read; no limit death, whether or
    not its wait has ended, and not answered by the limit recovery this pass
    (`_limit_recovered`) — a re-run skips the planner's duplicate guard, so a
    restart beside the recovery could put two planners on one epic; not with
    the critics, and a thread that could not be read is never "not with the
    critics"; a readable newest plan run, because an unreadable listing read
    as "no plan run" would fresh-dispatch every card in Planning; a run that
    is dead or absent and ended `PLAN_RESTART_MINUTES` ago, so the medic goes
    first; no restart receipt for that run, whoever wrote it — read off the
    board's own comment window, so it comes before the one Linear request
    left; and `PLAN_RESTART_MINUTES` since the card entered Planning. The
    receipt names a run, so it cannot be asked before the run is known: the
    run listing is read once per pass whatever this pass asks of it.

    A dead run in THIS repo's plan listing is this repo's to re-run, label or
    no label: the listing matched the card by its `bureau-card:` job name, and
    only this repo's sweep can see it. A card with no run in the listing is
    dispatched a fresh plan run only when it carries this repo's label, since
    nothing else says which repo should plan it and every repo's sweep reads
    the same card.

    The card is read again through the door before either write, and nothing
    is written for a card that has left Planning since the board was read. A
    dead run is re-run, failed jobs only, the call limit recovery makes. A
    rerun GitHub refuses on a run that is going again was restarted
    elsewhere. A rerun refused on a run still dead — a conclusion with no
    failed jobs to re-run, or a run past its re-run window — gets one fresh
    plan dispatch in its place, under the same run's receipt, so no later
    pass asks GitHub again (DRE-1921: every retry at a vendor boundary is
    bounded). That fresh start is the sweep's once per card: on a card that
    already carries a sweep receipt, a refused rerun is recorded as degraded
    and left to the Planning stall exit, because restarting fresh after every
    refusal would never end and its receipts would keep the stall clock from
    running. A card with no plan run among the listed ones gets a fresh plan
    dispatch with `trigger_state="planning"`, so the planner's duplicate guard
    drops it if the card has left Planning by the time it starts. A restart
    that went through puts the card on `_plan_restarted`, which the Planning
    watchdog reads later in the pass, then posts `plan_restart`'s receipt
    once. A failed dispatch goes on `_write_failures`. A card whose one
    restart also dies is the `promotion-stalled` alarm's when children wait on
    it in Queued, and the Planning stall exit's otherwise.

    Its own guard, as `recover_limit_deaths` has: a fault in here is logged
    and never costs the sweep the rest of its pass.
    """
    import promotion_stall  # noqa: PLC0415 — the stall clock's run reading

    now = datetime.now(UTC)
    window = timedelta(minutes=PLAN_RESTART_MINUTES)
    say = _plan_restart_say

    def restart(card: dict) -> bool:
        ident = card["identifier"]
        bodies = card_comment_bodies(card)
        shape = routing_verdict.shape_of(bodies)
        if shape is not None and not card_is_epic(card, bodies):
            say(f"{ident} is stamped {shape} — its run classifies and moves it "
                "and plans nothing, so it is not restarted")
            return False
        slug = card_repo(card)
        if _another_repos_card(card):
            say(f"{ident} is labeled repo:{slug} — that repo's sweep restarts its "
                "plan run")
            return False
        labels = {(lbl.get("name") or "").lower()
                  for lbl in (card.get("labels") or {}).get("nodes", [])}
        owned = labels & {HOLD_LABEL.lower(), HAND_BUILT_LABEL.lower()}
        if owned:
            say(f"{ident} carries {', '.join(sorted(owned))} — a person owns it, "
                "so its plan run is not restarted")
            return False
        if routing_verdict.is_parked(bodies):
            say(f"{ident} is routed PARKED — deliberately not built, so its plan "
                "runs are not read and nothing is restarted")
            return False
        if ident in _limit_recovered:
            say(f"{ident} was answered by the limit recovery this pass — the limit "
                "recovery owns it, and the next pass reads its receipt")
            return False
        marker = limit_recovery.waiting(bodies)
        if marker is not None:
            death = f"a {marker.get('kind')} limit death ({marker.get('stage')} stage)"
            ends = limit_wait_ends(marker, _limit_marker_created_at(card))
            if ends is not None and now < ends:
                say(f"{ident} is waiting on {death} until {dead_run.pacific(ends)} — "
                    "the limit recovery owns it; this pass never restarts a run a "
                    "limit killed")
            else:
                say(f"{ident}'s wait on {death} has ended — the limit recovery owns "
                    "it, and past its wait the Planning stall exit parks it under "
                    "limit_wait_overran_reason; this pass never restarts a run a "
                    "limit killed")
            return False
        reviewing = _with_the_critics(card)
        if reviewing is None:
            say(f"{ident}'s thread could not be read — left alone this pass; the "
                "next pass asks again whether it is with the critics")
            return False
        if reviewing:
            say(f"{ident} is with the critics — the re-review watcher owns it")
            return False
        try:
            run = newest_plan_run(ident)
        except PlanRunsUnreadable as e:
            say(f"{ident}'s plan runs could not be read ({e}) — left alone this "
                "pass; an unreadable listing is never read as no plan run")
            print(f"ERROR: could not read {ident}'s newest plan run ({e}) — not "
                  "restarted this sweep", file=sys.stderr)
            _ledger_unread.append(f"{ident}'s newest plan run")
            return False
        if not promotion_stall.run_dead(run):
            say(f"{ident}'s newest plan run {run.id} is "
                f"{run.conclusion or run.status} — Planning is working")
            return False
        if run is None and slug != REPO_SLUG:
            unrouted = ("carries no repo: label" if slug is None
                        else f"is labeled repo:{slug}, which is not on the routing rail")
            say(f"{ident} {unrouted} and has no plan run among {REPO}'s newest "
                f"{promotion_stall.PLAN_RUNS_PAGE} — nothing says which repo should "
                "plan it, so no sweep dispatches it a fresh one")
            return False
        subject = f"plan run {run.id}" if run is not None else "missing plan run"
        ended = _moment(run.updated_at) if run is not None else None
        if ended is not None and now - ended < window:
            say(f"{ident}'s {subject} ended {(now - ended).total_seconds() / 60:.0f} "
                f"minute(s) ago — too young; the medic goes first, and this pass "
                f"waits {PLAN_RESTART_MINUTES} minutes")
            return False
        run_id = run.id if run is not None else None
        if plan_restart.restarted(bodies, run_id, epic=ident):
            say(f"{ident}'s {subject} was already restarted once — "
                f"{_plan_restart_backstop(card)}")
            return False
        try:
            entered = _planning_entered_at(card)
        except Exception as e:  # noqa: BLE001 — unread is not old
            say(f"{ident}'s lane history could not be read ({e}) — left alone this "
                "pass; the next pass asks again")
            print(f"ERROR: could not read when {ident} entered Planning ({e}) — not "
                  "restarted this sweep", file=sys.stderr)
            _ledger_unread.append(f"{ident}'s lane history")
            return False
        if entered is not None and now - entered < window:
            say(f"{ident} entered Planning {(now - entered).total_seconds() / 60:.0f} "
                f"minute(s) ago — too young; the medic goes first, and this pass "
                f"waits {PLAN_RESTART_MINUTES} minutes")
            return False
        fresh = _planning_card_now(ident)
        if fresh is None:
            return False
        if run is not None:
            return _rerun_dead_plan_run(fresh, run, bodies)
        return _dispatch_fresh_plan_run(fresh, None)

    try:
        read = mine = restarted = 0
        for card in active_cards(PLANNING_LANE):
            if card["state"]["name"] != PLANNING_LANE[0]:
                continue
            read += 1
            mine += card_repo(card) == REPO_SLUG
            restarted += restart(card)
        counted = f"read {read} card(s) in Planning, {mine} of them {REPO_SLUG}'s"
        if restarted:
            say(f"restarted {restarted} plan run(s) — {counted}")
        else:
            say(f"nothing restarted — {counted}; none had a dead plan run this pass "
                "restarts")
    except BoardHeld as held:
        _ledger_unread.append(f"restart_dead_plan_runs ({held.reason})")
        raise  # skipped by its phase (Stage 2 item 34)
    except BoardNotRead:
        raise  # an idle pass, skipped by its phase
    except Exception as e:  # noqa: BLE001 — a backstop never aborts the sweep
        _ledger_unread.append(f"restart_dead_plan_runs ({type(e).__name__})")
        print(f"{PLAN_RESTART_PREFIX}: skipped this pass ({type(e).__name__}: {e})",
              file=sys.stderr)


def _plan_restart_backstop(card: dict) -> str:
    """Which alarm takes a card the sweep already restarted once, named off the
    children the board read carries — the Queued lane is never read to word a
    log line (DRE-2929: a per-card read there is the sweep's dearest term)."""
    if ((card.get("children") or {}).get("nodes")):
        return ("the promotion-stalled alarm takes it from here once its children "
                "have waited on it in Queued, and the Planning stall exit if none do")
    return (f"the Planning stall exit takes it from here, parking it in "
            f"{PARKED_STATE} once it stands {PLANNING_MINUTES} minutes unchanged")


def _planning_card_now(ident: str) -> dict | None:
    """The card read fresh, or None — with its line — when it could not be read
    or has left Planning since the board was read: a card promoted earlier in
    this pass must not be re-planned on the snapshot.

    Read the way `_redispatch_epic_start` reads its epic, through the read
    door's Linear copy (`door_reads.linear_cards`), which selects every field
    `plan_run.payload` sends. A `plan_run.CARD_QUERY` read here would be a new
    direct Linear read site, which `check_linear_reads.py` refuses until its
    ledger row has merged on its own (DRE-9164) — so the card is read through
    a listed one."""
    try:
        found = door_reads.linear_cards([ident], lops=linear_ops)
    except Exception as e:  # noqa: BLE001 — an unread card is not restarted
        found, why = None, f"{type(e).__name__}: {e}"
    else:
        why = "Linear returned no such card"
    fresh = found[0] if found else None
    if fresh is None:
        _read_failures.append(f"plan restart {ident}: {why}")
        print(f"ERROR: plan restart: {ident} could not be read ({why})", file=sys.stderr)
        _plan_restart_say(f"{ident} could not be read before its restart ({why}) — "
                          "nothing restarted; the next pass asks again")
        return None
    lane = (fresh.get("state") or {}).get("name")
    if lane and lane != PLANNING_LANE[0]:
        _plan_restart_say(f"{ident} is in {lane} now, not Planning — nothing restarted")
        return None
    return fresh


def _sweep_restarted(bodies: list[str], ident: str) -> bool:
    """Has the sweep restarted this card's plan before, for any run?"""
    for body in bodies:
        found = plan_restart.parse(body)
        if found and found["epic"] == ident and found["by"] == plan_restart.BY_SWEEP:
            return True
    return False


def _rerun_dead_plan_run(card: dict, run, bodies: list[str]) -> bool:
    """Re-run a dead plan run's failed jobs, the call limit recovery makes,
    then post the receipt. True only when a restart went through.

    A refusal is classified before anything is retried (DRE-1921). A run
    whose status could not be read is left to the next pass, degraded, since
    unknown is never still dead. A run going again was restarted elsewhere.
    A run still dead is one GitHub will
    not re-run — no failed jobs to re-run, or past its re-run window — and
    asking again next pass would get the same answer, so the plan is started
    fresh in its place, once, under that run's receipt. A card the sweep has
    restarted before is not started fresh again: its refusal is degraded,
    not red, and the Planning stall exit, whose clock this pass leaves
    running, parks it with its reason."""
    ident = card["identifier"]
    try:
        gh_dispatch("run", "rerun", run.id, "--failed", "--repo", REPO)
    except ReconcileWriteError as e:
        status = _plan_run_status(run.id)
        # None (the read failed) and "" (no status in the answer) are UNREAD,
        # never still dead: the refusal and this read cross one boundary, so
        # the blip that refused the rerun can fail the read of a run that is
        # going again, and a fresh dispatch or receipt here would write on a
        # guess.
        if not status:
            _degrade("restart_dead_plan_runs", f"{ident}'s plan run {run.id} status", e,
                     then="leaving the card to the next pass")
            _plan_restart_say(f"{ident}'s plan run {run.id} rerun was refused ({e}) and "
                              "its status could not be read — left alone this pass; "
                              "an unread status is never read as still dead, and the "
                              "next pass asks again")
            return False
        if status != "completed":
            _plan_restart_say(f"{ident}'s plan run {run.id} is {status} again — "
                              "restarted elsewhere; GitHub refused this pass's "
                              "rerun, and nothing is posted")
            return False
        if _sweep_restarted(bodies, ident):
            _degrade("restart_dead_plan_runs", f"{ident}'s plan run {run.id} rerun", e,
                     then="the sweep has restarted this card once already, so the "
                          "Planning stall exit takes it", state="refused")
            _plan_restart_say(f"{ident}'s plan run {run.id} ended "
                              f"{run.conclusion or 'dead'} and GitHub refused its "
                              "rerun; the sweep has restarted this card once already, "
                              f"so nothing more — {_plan_restart_backstop(card)}")
            return False
        _plan_restart_say(f"{ident}'s plan run {run.id} ended {run.conclusion or 'dead'} "
                          f"and GitHub refused its rerun ({e}) — starting a fresh plan "
                          "run in its place")
        return _dispatch_fresh_plan_run(card, run)
    _plan_restarted.add(ident)
    _surface_once(ident, plan_restart.once_key(ident, run.id), plan_restart.receipt(
        ident, run.id, by=plan_restart.BY_SWEEP, cause=plan_restart.CAUSE_DEAD_RUN))
    _plan_restart_say(f"{ident}'s plan run {run.id} ended {run.conclusion or 'dead'} — "
                      "re-ran its failed jobs once and posted the receipt")
    return True


def _dispatch_fresh_plan_run(card: dict, run) -> bool:
    """Dispatch a fresh plan run for `card`, read fresh by `_planning_card_now`,
    then post the receipt. True only on a confirmed dispatch.

    `run` is None for a card with no plan run among the newest listed — the
    `[no-run]` receipt — or the dead run GitHub refused to re-run, whose own
    receipt this dispatch posts, so no later pass asks GitHub to re-run it."""
    ident = card["identifier"]
    try:
        ok, err = plan_run.fire(card, REPO,
                                trigger_state=review_rerun.TRIGGER_STATE_PLANNING,
                                event=plan_run.PLAN_EVENT)
    except Exception as e:  # noqa: BLE001 — a dispatch that raised did not happen
        ok, err = False, f"dispatch {ident}: {e}"
    if not ok:
        err = f"{ident}: {err}"
        _write_failures.append(err)
        print(f"ERROR: {err}", file=sys.stderr)
        _plan_restart_say(f"{ident}'s fresh plan run was not dispatched — no receipt "
                          "posted")
        return False
    run_id = run.id if run is not None else None
    cause = plan_restart.CAUSE_NO_RUN if run is None else plan_restart.CAUSE_DEAD_RUN
    _plan_restarted.add(ident)
    _surface_once(ident, plan_restart.once_key(ident, run_id), plan_restart.receipt(
        ident, run_id, by=plan_restart.BY_SWEEP, cause=cause))
    if run is None:
        import promotion_stall  # noqa: PLC0415 — the listing's page size
        why = f"{ident} has no plan run among the newest {promotion_stall.PLAN_RUNS_PAGE}"
    else:
        why = f"{ident}'s plan run {run.id} could not be re-run"
    _plan_restart_say(f"{why} — dispatched a fresh plan run once and posted the receipt")
    return True


#: What this step does about a read it could not make, in its own words — the
#: `then` half of every `_degrade` line below (DRE-4278: "reporting nothing"
#: and "re-read next sweep" are different facts to whoever reads the line).
_SETTLE_DEGRADE_THEN = "the card is left exactly as it is and re-read next sweep"


class _RepairSettleOps:
    """The seams `repair_card.settle` reads, wired to this sweep's own.

    Every read here is one this pass has already paid for, or pays for once.
    `active_cards()` is the ONE board read (DRE-2929) and costs nothing extra.
    The two GitHub reads are LAZY and memoised on this object, so a sweep whose
    repo has no open repair card — almost every sweep — pays for neither: one
    pull-request listing however many cards are settled, and one run listing
    per DISTINCT workflow named on one.

    The pull-request listing is its own, not `_open_pr_listing()`'s thirty
    (DRE-3435). Thirty is the right window for re-dispatching crashed reviews
    and the wrong one here: a repair pull request that fell off the end of it
    would read as "no repair in flight", and this step would cancel the card
    of a repair that is about to merge — precisely the one thing rule 1 exists
    to prevent.

    Unreadable answers come back as **None**, never `[]`, so `settle` can tell
    "GitHub said no runs" from "GitHub would not answer" (the DRE-2034
    discipline). A failed read is DEGRADED rather than red: the step handles it
    by settling nothing for that card and re-reading next sweep, which is the
    whole of what an UNKNOWN owes, and six red sweeps an hour over a bucket
    that refills on its own said nothing a `DEGRADED:` line does not
    (DRE-4214).

    Rule 3's three branch reads (DRE-6524) — `branch_heads`, `pulls_for_head`
    and `compare` — follow the same two rules: lazy, because `settle` makes
    them only after a red reading, and memoised for the pass, failures
    included, for the reason `workflow_runs` gives below.
    """

    def __init__(self) -> None:
        self._refs: list | None = None
        self._refs_read = False
        self._runs: dict = {}
        self._cards: dict = {}
        self._heads: dict | None = None
        self._heads_read = False
        self._pulls: dict = {}
        self._compared: dict = {}

    def repair_cards(self) -> list:
        """This sweep's repair cards, normalised — discovered by the title
        anchor `repair_card` itself defines, never by a list kept here."""
        found = [card for card in active_cards(SWEPT_LANES)
                 if repair_card.is_repair_card(card.get("title") or "")]
        self._cards = {card["identifier"]: card for card in found}
        return [
            {
                "identifier": card["identifier"],
                "title": card.get("title") or "",
                "description": card.get("description") or "",
                "state": (card.get("state") or {}).get("name") or "",
                "repo": card_repo(card),
                "created_at": card.get("createdAt") or "",
                "comments": card_comment_bodies(card),
            }
            for card in found
        ]

    def open_pull_head_refs(self):
        """Every OPEN pull request's head ref, read once per pass, or None.

        `gh_read`, loudly, and None on any failure — the DRE-2034 rule, and the
        one that matters most on this path: a listing fabricated as empty says
        "no repair is in flight" about a repo where one is.
        """
        if self._refs_read:
            return self._refs
        self._refs_read = True
        try:
            raw = gh_read(
                "pr", "list", "--repo", REPO, "--state", "open",
                "--limit", "100", "--json", "headRefName",
            )
            listing = json.loads(raw or "[]")
        except Exception as e:  # noqa: BLE001 — an unreadable answer is UNKNOWN
            _degrade("repair settle", "the open pull requests", e,
                     then=_SETTLE_DEGRADE_THEN)
            return None
        if not isinstance(listing, list):
            return None
        self._refs = [pr.get("headRefName") or "" for pr in listing
                      if isinstance(pr, dict)]
        return self._refs

    def workflow_runs(self, workflow_name: str):
        """The named workflow's newest runs on the default branch, or None.

        `workflow_name` is the DISPLAY name off the card's own title, which is
        what `gh run list --workflow` resolves against as readily as a filename
        — the card carries no filename to give it. Memoised per name: two cards
        naming the same workflow are one read.
        """
        if not workflow_name:
            return None
        if workflow_name in self._runs:
            return self._runs[workflow_name]
        args = ("run", "list", "--repo", REPO, "--workflow", workflow_name,
                "--branch", default_branch(), "--limit", "20",
                "--json", "status,conclusion,headSha,url")
        out, detail = _actions_read(args)
        runs = None
        if detail is not None or out is None:
            _degrade("repair settle", f"the runs of {workflow_name!r}",
                     detail or "the Actions read answered nothing",
                     then=_SETTLE_DEGRADE_THEN)
        else:
            try:
                parsed = json.loads(out or "[]")
            except ValueError:
                _degrade("repair settle", f"the runs of {workflow_name!r}",
                         f"unparseable listing: {out[:200]!r}",
                         then=_SETTLE_DEGRADE_THEN)
                parsed = None
            runs = parsed if isinstance(parsed, list) else None
        # A FAILED read is memoised here, unlike everywhere else in this file:
        # the memo is one PASS long, every card naming this workflow would get
        # the same refusal, and repeating it would buy a second identical
        # `DEGRADED:` line and nothing else.
        self._runs[workflow_name] = runs
        return runs

    def _settle_json(self, what: str, *args: str):
        """One `gh_read` parsed, or None with a `DEGRADED:` line saying so."""
        try:
            return json.loads(gh_read(*args) or "null")
        except Exception as e:  # noqa: BLE001 — an unreadable answer is UNKNOWN
            _degrade("repair settle", what, e, then=_SETTLE_DEGRADE_THEN)
            return None

    def branch_heads(self):
        """Every `repair/` branch on the remote → its head sha, read once per
        pass, or None."""
        if self._heads_read:
            return self._heads
        self._heads_read = True
        listing = self._settle_json(
            "the repair branches",
            "api", f"repos/{REPO}/git/matching-refs/heads/repair/")
        if isinstance(listing, list):
            self._heads = {
                (ref.get("ref") or "").removeprefix("refs/heads/"):
                    (ref.get("object") or {}).get("sha") or ""
                for ref in listing if isinstance(ref, dict)
            }
        return self._heads

    def pulls_for_head(self, branch: str):
        """The state of every pull request of ANY state whose head is
        `branch`, or None. A closed one counts: somebody already looked."""
        if branch not in self._pulls:
            listing = self._settle_json(
                f"the pull requests on {branch!r}",
                "pr", "list", "--repo", REPO, "--head", branch,
                "--state", "all", "--json", "state")
            self._pulls[branch] = (
                [pr.get("state") or "" for pr in listing if isinstance(pr, dict)]
                if isinstance(listing, list) else None)
        return self._pulls[branch]

    def compare(self, base: str, head: str):
        """GitHub's compare payload for `base...head` (`status`, `ahead_by`),
        or None."""
        key = (base, head)
        if key not in self._compared:
            payload = self._settle_json(
                f"how far {head!r} is ahead of {base!r}",
                "api", f"repos/{REPO}/compare/"
                       f"{urllib.parse.quote(base, safe='/')}..."
                       f"{urllib.parse.quote(head, safe='/')}",
                "--jq", "{status: .status, ahead_by: .ahead_by}")
            self._compared[key] = payload if isinstance(payload, dict) else None
        return self._compared[key]

    def cancel(self, identifier: str) -> None:
        # From-lane-conditional on the door's reading (item 33). Refused, it
        # raises: `settle` then records it rather than posting a cancel note
        # for a cancellation that did not happen.
        guard = _door_guard(self._cards.get(identifier))
        if linear_ops.cmd_state(identifier, "Canceled", **guard) is False and guard:
            raise linear_ops.LinearError(
                f"{identifier} was not canceled: it left {guard['expect'][0]!r} "
                "since the board was read — re-read next sweep")

    # Named for the seam it IS (see repair_card._SettleOps.cmd_comment): the
    # completeness guard reads a `cmd_comment` as a pass-through and judges its
    # caller, which is where the body is composed.
    def cmd_comment(self, identifier: str, body: str) -> None:
        linear_ops.cmd_comment(identifier, body)

    def repair_card_history(self, repo_slug: str, since):
        """This repo's repair cards filed since `since`, in any state, or None
        (DRE-6870). One Linear read, made only when a card listing failing
        tests is about to be canceled green — a pass with nothing to cancel
        sends no request. A spent quota is the run's own exit code."""
        try:
            return linear_ops.repo_cards_by_title_prefix(
                repair_card.TITLE_ANCHOR, repo_slug=repo_slug, since=since)
        except linear_ops.LinearRateLimited:
            raise
        except Exception as e:  # noqa: BLE001 — an unreadable answer is UNKNOWN
            _degrade("repair settle", "the earlier repair cards", e,
                     then=_SETTLE_DEGRADE_THEN)
            return None

    def find_open(self, title: str):
        """A flaky test's fix card already open by `title` (DRE-6870)."""
        return linear_ops.find_open(title)

    def create_card(self, title, description, *, repo_slug, labels=(),
                    lane=linear_ops.CREATE_LANE):
        """A flaky test's fix card, through the one create seam (DRE-6870)."""
        return linear_ops.create_card(title, description, repo_slug=repo_slug,
                                      labels=labels, lane=lane)


def settle_repair_cards() -> None:
    """DRE-4411: a repair card whose repair is over by other means closes
    itself, instead of sitting In Progress until a person cancels it.

    One call, once per pass, beside the other backstops. The decision — and
    every string it writes — lives in `repair_card.settle`; this is the wiring.
    A Linear quota exhaustion is the run's own exit code and is never one
    card's problem (DRE-2923), so it passes straight through.
    """
    report = repair_card.settle(
        repo_slug=REPO_SLUG, ops=_RepairSettleOps(),
        fatal=(linear_ops.LinearRateLimited, BoardNotRead),
        base=default_branch(),
    )
    for failure in report.failures:
        _write_failures.append(failure)
        print(f"ERROR: {failure}", file=sys.stderr)


class MergeScope(NamedTuple):
    """What the merge that triggered this pass can have changed (DRE-3236)."""

    card: str
    dependents: list[str]  # the cards the merged card `blocks`
    parent: str | None  # its epic, if any
    parent_state: str | None


def _door_dependents(merged: str) -> dict | None:
    """The merged card, rebuilt from the read door in `merge_sweep_gate.QUERY`'s
    shape — or None (mode off, door unavailable, or unknown: Linear answers).
    Raises BoardHeld on `linear-hold` in `on`: no Linear fallback (item 34).

    The rebuild is `merge_sweep_gate.door_card` — ONE rebuild for the merge
    path (Stage 2 #15): the gate decides on it, and the pass the gate starts
    scopes itself on it here — both inside the relay's card-done pass since
    DRE-9254. This wrapper only turns the door's
    hold into this pass's skip.
    """
    try:
        return merge_sweep_gate.door_card(merged)
    except bureau_read.ReadUnknown as e:  # `linear-hold` in `on`, nothing else
        _door_hold.append(e.reason)
        raise BoardHeld(e.reason) from e


def _linear_merged_card(merged: str) -> dict | None:
    """The merged card from the read door's Linear copies, rebuilt in
    `merge_sweep_gate.QUERY`'s shape the way `merge_sweep_gate.door_card`
    rebuilds the door's answer (DRE-9308) — or None when Linear returns no
    such card.

    Two copy reads: `door_reads.linear_cards` for its own lane and its
    parent's identifier and lane, and `door_reads.linear_dependents`, with no
    lanes, for every card it blocks, in any lane, as its forward relations
    gave them. The rebuild is the door's own (`merge_sweep_gate.rebuild`):
    the copy reads every dependent, so the relations say `hasNextPage` false,
    and a relation page it could not read to the end raises — the caller
    runs the whole pass."""
    found = door_reads.linear_cards([merged], relations=False, lops=linear_ops)
    if not found:
        return None
    return merge_sweep_gate.rebuild(
        found[0], door_reads.linear_dependents(merged, lops=linear_ops))


def merged_card_scope() -> MergeScope | None:
    """The merged card's dependents and parent, off one door read, else off
    three Linear requests at least (`_linear_merged_card`: the card, its
    relations, then its dependents) — or None.

    None means "run the whole pass": a pass with no merged card (the cron, the
    plan-activate hook), and — out loud — a merged card that cannot be read or
    whose relations fill the page. That is the merge-sweep gate's own rule:
    "we could not look" is not "nothing there", and the whole pass is exactly
    what ran before this scoping existed. A rate-limited read is the one
    exception and propagates: a whole pass against a spent quota cannot
    succeed and deepens it (DRE-1921); `run()` exits 75 on it as it does for
    any other.

    The card is the read door's first in `on` (`_door_dependents`); an
    UNKNOWN, and `off` and `shadow`, read it from the door's Linear copies
    (`_linear_merged_card`, DRE-9308), in `merge_sweep_gate.QUERY`'s shape.
    The relation is read by `merge_sweep_gate.dependents` — one reading of
    which side of a `blocks` relation is the dependent, because getting it
    backwards here would make every merge promote nothing, silently and
    permanently.
    """
    merged = (os.environ.get("MERGED_CARD") or "").strip().upper()
    if not merged:
        return None
    # The read door's `/cards/<id>/dependents` (Stage 2 #15, the reconcile
    # side) answers the same card in the same shape. In `on` its answer is
    # used; the dependents it names are then read through the door too, and
    # each is promoted only after its own live re-check (item 45 — the merge
    # path has no gate of its own). In `shadow` the two are compared.
    door_card = _door_dependents(merged)
    if bureau_read.mode() == "on" and door_card is not None:
        card = door_card
    else:
        card = None
    try:
        if card is None:
            card = _linear_merged_card(merged)
            if door_card is not None and card:
                merge_sweep_gate.shadow_compare(merged, door_card, card)
    except linear_ops.LinearRateLimited:
        raise
    except Exception as e:  # noqa: BLE001 — an unreadable scope falls OPEN
        print(
            f"merge-scope: could not read {merged} ({e}) — running the whole "
            "pass, which is what ran before the merge path was scoped",
            file=sys.stderr,
        )
        return None
    if not card:
        print(
            f"merge-scope: Linear returned no issue for {merged} — running the "
            "whole pass",
            file=sys.stderr,
        )
        return None
    if ((card.get("relations") or {}).get("pageInfo") or {}).get("hasNextPage"):
        print(
            f"merge-scope: {merged}'s relations fill the page, so its dependents "
            "are not all known — running the whole pass",
            file=sys.stderr,
        )
        return None
    dependents = sorted({
        dep["identifier"]
        for dep in merge_sweep_gate.dependents(card)
        if dep.get("identifier")
    })
    parent = card.get("parent") or {}
    return MergeScope(
        merged, dependents, parent.get("identifier") or None,
        (parent.get("state") or {}).get("name") or None,
    )


# ── What the pass spent, phase by phase (DRE-3639) ──────────────────────────
# `linear_ops`' own `linear-budget:` line says what the whole PROCESS spent and
# nothing about where it went. Measured read-only on 2026-09-12 against this
# repo's board, one full pass cost 65 Linear reads: 18 in `promote_ready`, 18
# in `report_epic_growth`, 15 in the Intake age-out DRE-4141 has since
# deleted, 9 in `close_finished_epics`, 4 for the board itself and 1 for the
# break-glass count. Not one of those numbers was readable from the run log, so a cut could
# not show its effect live and a regression could not be placed against a
# single total.
#
# So every phase a pass runs is wrapped, and the difference between two
# readings of `linear_ops.requests_made()` is what that phase cost. A phase
# that spent nothing says nothing — a quiet sweep must not grow a screenful of
# zeroes to be greppable — and the total is printed on every pass, zero
# included, because a pass that says nothing at all reads exactly like a pass
# nobody instrumented.
class SweepSpend:
    """One pass's Linear spend, attributed to the phase that made it.

    Both lines go to STDOUT, unlike the `linear-budget:` trailer, which stays
    on stderr because the workflows read some of this script's stdout through
    `$(...)` — the sweep's own stdout is a run log nobody parses.

    The phase name is the function's name as it appears in this file
    (`promote_ready`, `report_intake_depth`, …), plus `board_read` and
    `nudge_loop` for the two phases that are not a single call. A phase is
    charged where the request is actually sent, which matters for the board
    snapshot: it is read once per pass and shared (DRE-2929), so whichever
    phase reaches it first pays for it and the later `board_read` line is
    absent rather than double-counted.
    """

    def __init__(self) -> None:
        # A DIFFERENCE, never the raw count: `requests_made()` is the
        # process's ledger, and in production one process is one pass but a CLI
        # caller — or a test session, which is hundreds of passes — is neither.
        self._start = linear_ops.requests_made()
        self._phases = 0

    @contextlib.contextmanager
    def phase(self, name: str, enabled: bool = True):
        """Charge what happens inside to `name`, and print the one line.

        In a `finally`, so a phase that raises is still charged: the sweep's
        backstops swallow their own failures and a pass that died mid-phase is
        exactly when the number is worth having.

        `enabled=False` runs the body uncharged — the `--promote-only` board
        read, which exists only to size the gate's own WIP budget. It stays in
        the total; it does not earn a line of its own.
        """
        before = linear_ops.requests_made()
        try:
            yield
        except BoardHeld as held:
            # The read door says Linear is held (Stage 2 item 34): this phase
            # needed the work-lane board, and neither the door nor Linear can
            # give it without spending the held bucket. Skipped, one line.
            bureau_read.note_skip(name, held.reason)
        except BoardIdle:
            pass  # an idle pass reads no board; its one line is already said
        finally:
            spent = linear_ops.requests_made() - before
            if enabled and spent > 0:
                self._phases += 1
                print(f"sweep-spend: {name} {spent} request(s)")

    def report_total(self) -> None:
        """The last line of every pass. `<k>` counts the phase lines above it,
        so a reader can add them up and see what is unattributed."""
        total = linear_ops.requests_made() - self._start
        print(f"sweep-spend: total {total} request(s) over {self._phases} phase(s)")


def _phase_name(fn) -> str:
    """A backstop's own name, for the line that says what it cost. `getattr`
    rather than `fn.__name__`: several suites stand a backstop in for itself
    with a stub that has no `__name__`, and a spend line is telemetry — it must
    never be the thing that fails a sweep."""
    return getattr(fn, "__name__", "backstop")


# ── A sweep off the routing rail (DRE-3632) ─────────────────────────────────
# The harness sandbox runs this sweep with a `REPO_SLUG` that is not a key of
# config/repo-map.json, and its README promises zero Linear writes. Most of a
# pass is scoped to this repo's own cards or pull requests and does nothing
# there. Ten phases are not: eight write to any card whose `repo:` label is
# absent, because an unlabeled card is everybody's (`_another_repos_card`) —
# and the 130+ cards aged out of Intake on 2026-09-09/10 were that promise
# broken by one such writer — and the epic line's two (DRE-5152) change any
# repo's waiting epic. `main()` skips exactly these ten when the sweep is off
# the rail, and says so once per phase.


def off_rail() -> bool:
    """Is this sweep's repo off the routing rail?

    The bundled snapshot, the same test `card_dependabot_prs` and
    `report_fleet_reviewer_outage` spell inline — never `live_rail_slugs()`:
    a sweep must not spend a request to decide whether it may spend requests.
    """
    return REPO_SLUG not in validate_card.VALID_SLUGS


# A log prefix, not a `_TAG`: the skip line is not a pipeline act, and
# `pipeline_act.py` reads every module-level `*_TAG` as one.
OFF_RAIL_PREFIX = "off-rail"

#: The fleet-wide board writers a sweep off the rail skips, in the order
#: `main()` runs them, each with what it would have done. A tenth joins
#: here deliberately, by name; tests/test_off_rail_writers.py pins the set.
OFF_RAIL_SKIPPED: dict[str, str] = {
    "drain_retiring_lanes":
        "moved every card out of a retiring lane, whoever owns it",
    "recover_limit_deaths":
        "re-entered the stage a limit death left on unlabeled cards",
    "report_fleet_reviewer_outage":
        "raised or cleared the fleet's reviewer-outage console alert",
    "flag_stranded":
        "labeled off-rail cards and escalated stalled unlabeled Planning cards",
    "advance_urgent_intake":
        "moved Urgent Intake cards to Planning board-wide",
    "repair_frozen_planning_holds":
        "escalated and un-held unlabeled Planning cards our watchdog froze",
    "tend_epic_queue":
        "removed the epic-queued label from any repo's card that left the line",
    "start_queued_epics":
        "started the next waiting epic of any repo, Green Light to In Progress",
    "carry_epics_out_of_todo":
        "carried unlabeled epics out of the old start lane",
}


# ── An idle sweep costs almost nothing (CEO, 2026-10-02 ~18:00 PT) ──────────
# The demo repo is the fleet's sandbox and its sweep always runs, so a sweep
# with nothing to do must cost next to nothing. ONE cheap check decides, before
# the board is read: the WIP cap (0 = this repo builds nothing — no request at
# all), then whether any card of this repo is IN MOTION (Todo, In Progress,
# In Review) or waiting in Backlog to be promoted. Neither → promotion and the
# repo-scoped phases are skipped, and the pass says so in one line.
#
# The FLEET-WIDE phases still run on an idle pass (the coordinator's decision,
# 2026-10-02 ~19:10 PT, the CEO may overrule): the Urgent fast path, the
# Planning stall watchdog and the frozen-holds repair act on every repo's
# cards, and with most sweeps paused an idle repo may be the only
# one running them. They read the board as they always have, so an idle pass
# costs the check plus that read (about two requests), not one. The
# GitHub-side backstops still run too: an open pull request is work whatever
# the board says.
#
# "In motion" includes `Hand-work` (DRE-5322). A person's card used to wait in
# Todo, which is in SWEEP_STATES, so it kept its repo's sweep awake; in
# Hand-work, which carries no stall window, it would not — and an idle pass
# skips `hand_built_to_review` and the hand-built idle alarm, the two phases
# that card is owed. So the in-motion lanes are the nudge loop's plus the
# watchdog's, every lane this repo's own work can sit in on the way to review.
IN_MOTION_LANES = tuple(dict.fromkeys(SWEEP_STATES + WATCHDOG_LANES))
IDLE_LANES = IN_MOTION_LANES + QUEUE_LANES

#: Off the door, the question is asked of the read door's Linear copy
#: (DRE-9308): every card in those lanes, the whole team's, read to the end,
#: and `sweep_idle` keeps the cards whose `card_repo` is exactly this repo —
#: the label matched the way ROUTING matches it, never as one exact string
#: (the PR #687 critic): `card_repo` lowercases the label and drops an owner,
#: so `repo:dreadnought-foundry/<slug>` and `repo:<Slug>` route here too.


def sweep_idle() -> str | None:
    """Why this pass is idle, or None when it has work (or cannot tell).

    From the read door when it is `on` (no Linear request): this repo's cards
    in the work lanes, and its Queued cards not held for a human — a held
    card is never promoted — or held `wip-cap-held`, which the lift pass
    releases on this pass (DRE-7755). Otherwise from Linear through the door's
    copy (`door_reads.linear_board` of `IDLE_LANES`, the whole team's,
    DRE-9308), where any of this repo's cards in those lanes counts — a
    Queued one as promotable — exactly as the one-page Linear check it
    replaced counted them. So an idle pass holds no card for the lift pass to
    lift, and skips it.

    An answer nobody could get is NOT idle: the pass runs in full, exactly as
    it did before this check existed. A card known only by the retired
    `**Repo:**` description stamp, with no `repo:` label, is invisible to the
    check — the relay routes on the label, so such a card is not dispatched
    to this repo either.
    """
    if MAX_WIP <= 0:
        return f"the WIP cap is {MAX_WIP}, so nothing here is built or promoted"
    if bureau_read.mode() == "on" and not bureau_read.enabled():
        # A stopped door is never asked, so the client cannot name this
        # Linear read: it is named here (DRE-8796).
        bureau_read.note_fallback("board", bureau_read.disabled_reason() or "unavailable")
    elif bureau_read.mode() == "on":
        try:
            read = _door_asked("idle-check", bureau_read.board,
                               DOOR_WORK_LANES + QUEUE_LANES, scope="repo")
        except bureau_read.ReadUnknown as e:
            if e.skip:
                _door_hold.append(e.reason)
                raise BoardHeld(e.reason) from e
            print(f"read-door: idle check unknown ({e}) — asking Linear")
        else:
            mine = [c for c in read.nodes if card_repo(c) == REPO_SLUG]
            moving = [c for c in mine if c["state"]["name"] in IN_MOTION_LANES]
            # A card held for the cap waits too: the cap is above 0 here, so
            # the lift pass releases it on this very pass (DRE-7755).
            waiting = [c for c in mine if c["state"]["name"] in QUEUE_LANES
                       and (not held(c) or _wip_cap_held(c))]
            if moving or waiting:
                return None
            return ("no card of this repo is in motion or waiting to be promoted "
                    "(read from the door)")
    try:
        # One comment a card: the check reads labels alone.
        nodes = door_reads.linear_board(IDLE_LANES, comments=1, lops=linear_ops)
    except linear_ops.LinearError as e:
        # Unknown is not idle. A rate limit included: the stop is armed now,
        # so the full pass sends nothing more and exits 75 exactly as it did
        # before this check existed (DRE-2923).
        print(f"idle: the check could not be read ({e}) — running the full pass")
        return None
    if any(card_repo(node) == REPO_SLUG for node in nodes):
        return None
    return (f"no card of repo:{REPO_SLUG} (any spelling routing accepts) is in "
            f"{', '.join(IDLE_LANES)}")


def _wip_cap_held(card: dict) -> bool:
    """Is the card's live hold the cap's (`wip-cap-held`)? Read off the
    comments the board read already carries, at no request."""
    labels = (card.get("labels") or {}).get("nodes", [])
    return (hold.reason_of(labels, card_comment_bodies(card))
            == repo_held_epics.HOLD_REASON)


# ── A repo held at max_wip 0 says so on the board (DRE-7755) ───────────────
# The two passes are DRE-7754's (`repo_held_epics`); these wrappers are where
# the full sweep calls them, right after its idle check. A held pass tells its
# approved epics once and holds their waiting children. A pass at a cap above
# 0 that is not idle lifts the cap's holds before the backstops and the board
# read, so the cards it lifts are promotable on this same pass. Neither runs on
# the scoped `--promote-only` or `--close-only` passes.
#
# Unknown is not held: a read that fails prints one line and fails nothing.
# The module sends every read through the `gql` it is handed and writes only
# through `hold` and `linear_ops`, so a read is told from a write by the seam
# it failed in, and a failed write lands on `_write_failures`.


class _RepoHeldUnread(Exception):
    """A read of the held repo's pass that did not answer."""


def _repo_held_read(query: str, variables: dict | None = None) -> dict:
    try:
        return linear_ops.gql(query, variables)
    except linear_ops.LinearError as e:
        raise _RepoHeldUnread(str(e)) from e


def _run_repo_held(what: str, act: str, run) -> None:
    """Run one of the two passes and print its lines; say a failed read in
    one line, and record a failed write under `act`."""
    try:
        lines = run()
    except _RepoHeldUnread as e:
        print(f"{repo_held_epics.LOG_PREFIX} the board could not be read ({e}) — "
              f"nothing {what} this pass")
        return
    except linear_ops.LinearError as e:
        _write_failures.append(f"{act}: {e}")
        print(f"ERROR: {act}: {e}", file=sys.stderr)
        return
    for line in lines:
        print(line)


def post_repo_held_notice() -> None:
    """A pass held at max_wip 0: hold the waiting children of this repo's
    approved epics and tell each epic once (`repo_held_epics.hold_pass`).

    The hold record is read from the same inputs as the module's cap: on the
    live sweep `MAX_WIP` is the stub's own literal, and `read` still quotes
    the stub's cap line and its hold comment because they name the same cap.
    No Intake hold is passed — the `max_wip` hold is the one that stops
    building; the Intake hold pauses only the groomer's drain (DRE-4141)."""
    holds = sweep_holds.read(os.environ.get("GITHUB_WORKSPACE"),
                             os.environ.get("MAX_WIP"),
                             os.environ.get("BUREAU_MAX_WIP"))
    _run_repo_held("held", "repo-held notice", lambda: repo_held_epics.hold_pass(
        REPO_SLUG, holds, gql=_repo_held_read))


def lift_wip_cap_holds() -> None:
    """A pass at a cap above 0 that is not idle: lift every `wip-cap-held`
    hold on this repo's Queued cards (`repo_held_epics.lift_pass`)."""
    _run_repo_held("lifted", f"{repo_held_epics.HOLD_REASON} lift",
                   lambda: repo_held_epics.lift_pass(
        REPO_SLUG, MAX_WIP, gql=_repo_held_read))


def off_rail_notice(phase: str, would: str) -> str:
    """The one line a skipped phase prints instead of running."""
    return (
        f"{OFF_RAIL_PREFIX}: {REPO_SLUG!r} is not on the routing rail "
        "(config/repo-map.json), so this sweep writes to no board card it does "
        f"not own — skipped {phase}, which would have {would}"
    )


# The pass in flight, or None between passes. One process is one pass in
# production; a test session is hundreds, and each opens its own.
_pass_spend: SweepSpend | None = None


def _phase(name: str, enabled: bool = True):
    """The spend context for `name` in the pass in flight (`SweepSpend.phase`).

    A no-op when there is no pass — nothing in `main()` reaches it that way,
    and a helper called straight from a CLI or a test must not have to know
    the sweep exists to run.
    """
    if _pass_spend is None:
        return contextlib.nullcontext()
    return _pass_spend.phase(name, enabled)


@contextlib.contextmanager
def _fills_ledger(name: str):
    """A phase whose gates append to `_stale_defects`: a held board skips it,
    and that skip goes on `_ledger_unread` before its phase swallows it
    (DRE-8632). An idle pass does not — nothing of this repo's is in motion or
    waiting, so no gate of its can be standing."""
    try:
        yield
    except BoardHeld as held:
        _ledger_unread.append(f"{name} ({held.reason})")
        raise


def _reports_spend(pass_fn):
    """Open a spend ledger for the pass, and print its total on every way out.

    A decorator rather than a `try` wrapped round `main()`'s body, for one
    blunt reason: that body is some four hundred lines and several suites read
    it out of this file as TEXT (`for backstop in (`, `repo_epics(mine)`,
    `drain_retiring_lanes,`). Indenting all of it into a `try` would rewrite
    the file under them for no change in behaviour. Here the body keeps its
    shape and every exit still prints the total last — the three event-driven
    modes' early returns, the red `sys.exit`, and an exception on its way up.
    """
    @functools.wraps(pass_fn)
    def wrapper(*args, **kwargs):
        global _pass_spend
        _pass_spend = SweepSpend()
        try:
            return pass_fn(*args, **kwargs)
        finally:
            spend, _pass_spend = _pass_spend, None
            spend.report_total()

    return wrapper


@_reports_spend
def main(
    promote_only: bool = False, conflicts_only: bool = False, close_only: bool = False
) -> None:
    """Full sweep by default; promote_only runs JUST the dependency gate.

    promote_only exists because GitHub's cron is best-effort — the "*/15"
    schedule delivers sweeps 78-100 minutes apart in practice. Eligibility
    changes at two precise events, so those workflows invoke this directly:
      - plan.yml, the moment an epic activates (In Progress, the one lane the
        gate counts an epic as active in — DRE-5347)
      - the relay's card-done dispatch (`sweep_scope`), the moment a merge
        flips a card to Done — linear-sync.yml's inline pass until DRE-9254
    Promotion is pure Linear (the Queued→In Progress transition rides the Linear
    webhook → relay → repository_dispatch for the actual agent start), so
    the event hooks need only LINEAR_API_KEY. (Origin: DRE-1260 activated
    9s after a sweep checked and faced an ~80-minute wait, 2026-06-12.)

    close_only runs JUST the epic-close pass, for the SAME cron-drift reason:
    a merge that flips the last child to Done is the exact moment its parent
    epic becomes all-Done, yet epic-close otherwise runs only on the drifting
    full sweep — so an epic read "still working" for up to ~an hour after it
    shipped (DRE-1496 sat In Progress with 9/9 children Done). The relay's
    card-done pass invokes this when the merge-sweep gate names it. Pure Linear, like promote_only — needs only
    LINEAR_API_KEY. (Origin: DRE-1552.)

    conflicts_only runs JUST the DIRTY-PR backstop, for the same cron-drift
    reason: a merge to the default branch is the exact event that conflicts
    sibling PRs touching the same files, so linear-sync invokes this on
    every merge. Needs a dispatch-capable GH token, unlike promote_only.
    (Origin: PR #1348 / DRE-1277 sat conflicted ~1h waiting on the cron.)

    Every mode says what it spent: one `sweep-spend:` line per phase that
    made a Linear request, and a total as the pass's last line (DRE-3639 —
    `SweepSpend` and `_reports_spend` above).
    """
    # One board read serves this whole sweep (DRE-2929), and the next sweep
    # must not inherit it — every invocation starts from a fresh snapshot,
    # including the two event-driven ones above.
    reset_sweep_cards()
    _ledger_unread.clear()  # DRE-8632: what this pass's ledger is short of
    # The read door's mode, read ONCE per process and said (Stage 2 item 35):
    # a pass keeps the mode it started in, whatever the variable does next.
    bureau_read.mode()
    # The pass's comment cache (DRE-3236) is opened HERE and nowhere else: the
    # board reads below fill it, every identifier-taking reader is served from
    # it, and a CLI caller outside a sweep never sees it.
    linear_ops.open_pass()
    if conflicts_only:
        try:
            with _phase("unstick_conflicts"):
                unstick_conflicts()
        except ReconcileWriteError as e:
            sys.exit(f"reconcile --conflicts-only: {e}")
        return
    if close_only:
        # The epic close is the whole of this pass, scope read included, so it
        # is one phase (DRE-3639) — the same shape `--promote-only` takes below.
        closed: set[str] = set()
        with _phase("close_finished_epics"):
            # Scoped to the merged card's own parent on the merge path
            # (DRE-3236): that is the only epic this merge can have finished,
            # and the gate that chose this pass already read that it has. The
            # parent is closed wherever it is labelled — the same close its own
            # repo's cron would make — and only from a lane the cron closes
            # from: `EPIC_CLOSE_LANES`, the one constant both sites read
            # (DRE-6410). Backlog among them, and Planning not.
            scope = merged_card_scope()
            if scope is not None:
                epics = (
                    {scope.parent}
                    if scope.parent and scope.parent_state in EPIC_CLOSE_LANES
                    else set()
                )
                closed = set(close_finished_epics(epics) or ())
                print(
                    f"close-only: epic close evaluated for {scope.card}'s parent "
                    f"({len(epics)} epic(s))"
                )
            else:
                epics = repo_epics(active_cards())
                closed = set(close_finished_epics(epics) or ())
                print(f"close-only: epic close evaluated ({len(epics)} active epic(s))")
        # A close is the moment a slot in the epic cap opens, so whichever
        # repo's merge closed an epic starts the next one in line (DRE-5152),
        # owner or not — the owner's next periodic pass is up to fifteen
        # minutes away. OUTSIDE the close's phase on purpose: everything
        # inside one is charged to it, and the start has its own spend line.
        if closed:
            if off_rail() and "start_queued_epics" in OFF_RAIL_SKIPPED:
                print(off_rail_notice("start_queued_epics",
                                      OFF_RAIL_SKIPPED["start_queued_epics"]))
            else:
                try:
                    with _phase("start_queued_epics"):
                        start_queued_epics(close_pass=True)
                except Exception as e:  # noqa: BLE001 — the close already happened
                    _write_failures.append(f"epic start: {e}")
                    print(f"ERROR: start_queued_epics: {e}", file=sys.stderr)
        return
    nudges = 0
    flagged: set[str] = set()
    if not promote_only:
        # The idle check (CEO, 2026-10-02): one cheap question before the
        # board is read. Idle → promotion and the repo-scoped phases are
        # skipped (they raise BoardIdle, silently) while the fleet-wide ones
        # run, and this is the pass's one line about it. Full passes only:
        # the merge path's scoped passes are about a card that just moved.
        why: str | None = None
        with _phase("sweep_idle"):
            why = sweep_idle()
            if why is not None:
                _idle_pass.append(why)
                print(f"idle: {REPO_SLUG} — {why}; skipped promotion and this repo's "
                      "work-lane phases this pass (the fleet-wide Planning and "
                      "Intake phases still run)")
        # A repo held at 0 says so on its approved epics, once; a restored
        # cap lifts the cap's holds before anything reads the board, so the
        # lifted cards are promotable on this pass (DRE-7755). An idle pass
        # at a cap above 0 has no card held for the cap, and pays nothing.
        # Nor does a pass the door held (`BoardHeld`, skipped above, `why`
        # never set): Linear's bucket is spent, and the next pass lifts.
        if MAX_WIP <= 0 and why is not None:
            with _phase("post_repo_held_notice"):
                post_repo_held_notice()
        elif MAX_WIP > 0 and why is None and not _door_hold:
            with _phase("lift_wip_cap_holds"):
                lift_wip_cap_holds()
    if not promote_only:
        # Backstops run independently: one failing must not silence the
        # others, but every write failure is recorded and fails the run.
        for backstop in (
            drain_retiring_lanes,
            unstick_conflicts,
            # DRE-8849, immediately before the refresh: a card the medic held
            # in Triage on a red `main` is returned to In Review once `main`
            # is green, and the refresh below then updates its branch on this
            # same pass. Full sweeps only, for the refresh's reason.
            return_inherited_red_main_holds,
            # DRE-3144, beside the conflict sweep because they answer the same
            # question — why is this pull request stuck with nothing coming?
            # FULL sweeps only: on the merge event `main`'s CI has not
            # finished, so the decision would read `unevaluated` anyway.
            refresh_stale_merge_refs,
            # DRE-9283, beside the return of held cards and after the refresh,
            # so a refresh this pass posted is on the thread it reads: a medic
            # stop the card has already moved on from is closed with one
            # receipt. Full sweeps only, like both of them.
            discharge_medic_stops,
            retrigger_dead_heads,
            # DRE-6217, beside the dead-head re-push because it is the case
            # that one cannot see: it reads the pull request's own head, and
            # bp #780's stale head HAD check runs while its branch had moved.
            resync_desynced_heads,
            flag_no_checks_prs,
            flag_unowned_prs,
            # DRE-7742, beside the unowned-PR watchdog because it is the same
            # question asked of a proof record: open, and nothing will move it.
            name_unmovable_proof_records,
            flag_unlanded_work,
            # DRE-4486, beside the unlanded-work watchdog because they are the
            # two halves of "work that no gate can see": that one is a branch
            # with no pull request, this one is a branch whose pull request
            # MERGED and then took a commit anyway. The unlanded sweep
            # correctly returns the moment a branch has a PR in any state, so
            # this class fell between every backstop in the file.
            flag_stranded_fixes,
            fix_approved_but_red,
            retry_dead_fix_runs,
            # DRE-3130, beside the dead-fix-run retry because they answer the
            # same question from the other end: that one restarts a fix run
            # that DIED, this one starts the fix run a standing verdict never
            # got (portico #407 sat ten hours on a diagnosis nobody acted on).
            redispatch_standing_verdicts,
            # DRE-9123, beside it because it is the same question asked of an
            # APPROVE: a verdict that should have ended in a run of the gate,
            # and nothing is coming (agent-bureau #4639 and #4641 sat green
            # and CLEAN for 75 minutes after a refresh).
            regate_green_unmerged,
            # DRE-3171: a run that hit a usage or request limit comes back on
            # its own once the wall is down — the stage it died in, re-entered.
            recover_limit_deaths,
            # DRE-9492, immediately after it: a plan run that died of anything
            # but a limit is restarted once. After the recovery, because a card
            # it answered this pass (`_limit_recovered`) is its, not this one's;
            # before `flag_stranded`, because the Planning watchdog reads
            # `_plan_restarted` so it does not park a card restarted a moment ago.
            restart_dead_plan_runs,
            # DRE-5901, beside the limit recovery and the plan restart
            # because it answers their question for the default branch's CI:
            # a run that GitHub never gave a machine is re-run once, so the
            # release train is not stranded on it.
            rerun_runner_lost_ci,
            restart_answered_blockers,
            # DRE-3665, beside the review dispatch because they read the same
            # pull requests: this one gets a dependabot PR its card — and
            # closes the card the way the PR closed — and the next one gets
            # it its critic. Card FIRST, so the join line is on the body
            # before the dispatched review snapshots it (DRE-3005's footer
            # would otherwise flag the stamp as an edit after the read).
            card_dependabot_prs,
            review_dependabot_prs,
            recover_crashed_reviews,
            # DRE-3435, immediately after it because the two read the SAME
            # open-pull-request listing: that one re-dispatches per head, this
            # one counts could-not-run outcomes across the fleet and files ONE
            # card when the reviewer is down everywhere at once.
            report_fleet_reviewer_outage,
            check_dependabot_capacity,
            # DRE-4411, beside the dependabot card seam because they close a
            # card the same way — off what actually happened to the work,
            # rather than off a merge that is never coming. A repair card
            # whose main went green on its own, or by somebody else's merge,
            # is Canceled here instead of by a person: nine of the last
            # seventeen were cancelled by hand.
            settle_repair_cards,
        ):
            # Off the rail (DRE-3632): a fleet-wide writer is not entered, so
            # it prints no spend line and records no failure.
            if off_rail() and _phase_name(backstop) in OFF_RAIL_SKIPPED:
                print(off_rail_notice(_phase_name(backstop),
                                      OFF_RAIL_SKIPPED[_phase_name(backstop)]))
                continue
            try:
                with _phase(_phase_name(backstop)):
                    backstop()
            except ReconcileWriteError as e:
                _write_failures.append(str(e))
                print(f"ERROR: {backstop.__name__}: {e}", file=sys.stderr)
        # Stranded-card watchdog (DRE-1993) — BEFORE the nudge loop, so a
        # card flagged this very sweep is skipped below (its fetched labels
        # predate the hold label the watchdog just added).
        if off_rail() and "flag_stranded" in OFF_RAIL_SKIPPED:
            print(off_rail_notice("flag_stranded", OFF_RAIL_SKIPPED["flag_stranded"]))
        else:
            with _phase("flag_stranded"):
                flagged = flag_stranded()
        # Intake's depth (DRE-2687, emptied of its move by DRE-4141). Full
        # sweeps only, exactly as the age-out that stood here was: the event
        # hooks run the dependency gate alone and nothing else. Its own try,
        # like the backstops above — an Intake read that fails must not cost
        # the sweep the rest of its work.
        try:
            with _phase("report_intake_depth"):
                report_intake_depth()
        except ReconcileWriteError as e:
            _write_failures.append(str(e))
            print(f"ERROR: report_intake_depth: {e}", file=sys.stderr)
        except linear_ops.LinearError as e:
            # An unreadable Intake is not an empty Intake (DRE-2034): recorded
            # as a read failure — the sweep finishes its other work and still
            # exits red, so medic sees it and the next sweep retries. A count
            # nobody could take must never render as a lane with nothing in it.
            _read_failures.append(f"intake: {e}")
            print(f"ERROR: report_intake_depth: {e}", file=sys.stderr)
        # The Urgent fast path (DRE-4150), beside the count and on the same
        # board read. Full sweeps only, like the count. Its own try: a fast
        # path that cannot read must not cost the sweep the rest of its work,
        # and an unreadable history, exclusion list or receipt search is a
        # READ failure — never "nothing was eligible".
        if off_rail() and "advance_urgent_intake" in OFF_RAIL_SKIPPED:
            print(off_rail_notice("advance_urgent_intake",
                                  OFF_RAIL_SKIPPED["advance_urgent_intake"]))
        else:
            try:
                with _phase("advance_urgent_intake"):
                    advance_urgent_intake()
            except ReconcileWriteError as e:
                _write_failures.append(str(e))
                print(f"ERROR: advance_urgent_intake: {e}", file=sys.stderr)
            except linear_ops.LinearError as e:
                _read_failures.append(f"urgent fast path: {e}")
                print(f"ERROR: advance_urgent_intake: {e}", file=sys.stderr)
        # An Intake card that blocks this repo's work in flow, named once on
        # the blocked card's epic (DRE-4152). After the fast path, so a card it
        # just carried to Planning is not named as waiting. Moves nothing, so
        # it is not on the off-rail list: it writes on this repo's cards only.
        # Its own try: an unreadable relation set is a READ failure — never
        # "no pairs" — and must not cost the sweep the rest of its work.
        try:
            with _phase("report_intake_blockers"):
                report_intake_blockers()
        except linear_ops.LinearError as e:
            _read_failures.append(f"intake blockers: {e}")
            print(f"ERROR: report_intake_blockers: {e}", file=sys.stderr)
        except Exception as e:  # noqa: BLE001 — one phase must not stop the sweep
            _write_failures.append(f"intake blockers: {e}")
            print(f"ERROR: report_intake_blockers: {e}", file=sys.stderr)
        # The pen the OLD Planning rule filled (DRE-4124), emptied one card at
        # a time. Immediately after the watchdog that stopped filling it, and
        # on the same board read: the cards it repairs are exactly the ones
        # that watchdog now skips as already held.
        if off_rail() and "repair_frozen_planning_holds" in OFF_RAIL_SKIPPED:
            print(off_rail_notice("repair_frozen_planning_holds",
                                  OFF_RAIL_SKIPPED["repair_frozen_planning_holds"]))
        else:
            try:
                with _phase("repair_frozen_planning_holds"):
                    repair_frozen_planning_holds()
            except ReconcileWriteError as e:
                _write_failures.append(str(e))
                print(f"ERROR: repair_frozen_planning_holds: {e}", file=sys.stderr)
            except linear_ops.LinearError as e:
                _read_failures.append(f"planning-repair: {e}")
                print(f"ERROR: repair_frozen_planning_holds: {e}", file=sys.stderr)
    # Automation cards (DRE-3665) are out of `mine` — and `mine` is BOTH the
    # WIP base promotion is budgeted against and the list the nudge loop
    # walks. A dependabot card has no agent run to count and no `agent/`
    # head for `pr_for` to find: counted, a dependabot batch saturates
    # MAX_WIP; walked, the In Review no-PR branch below requeues it into Todo
    # and dispatches an agent onto a dependency bump. `card_dependabot_prs`
    # shepherds those cards off the pull request itself.
    #
    # `enabled=not promote_only` (DRE-3639): on the event-driven gate path this
    # read exists only to size the gate's own WIP budget, and that pass says
    # `promote_ready` and its total, nothing else. The requests are still in
    # the total. On a full sweep the snapshot is usually already warm — the
    # backstops and the watchdog above read the same one board (DRE-2929) — so
    # this line appears only when this is the phase that paid for it.
    mine = None
    with _phase("board_read", enabled=not promote_only):
        if _idle_pass:
            raise BoardIdle(_idle_pass[0])  # this repo has nothing on the board
        mine = [
            c for c in active_cards()
            if card_repo(c) == REPO_SLUG and not automation_card(c)
        ]
        epics = repo_epics(mine)
    board_was_read = mine is not None
    if mine is None:
        # The read door said Linear is held, and the board was not read
        # (Stage 2 item 34; the phase said so). NOTHING below may decide on an
        # empty board — an empty WIP base would let promotion fill every slot
        # at once — so the board-dependent phases each skip on their own read
        # (BoardHeld) and the promotion is not entered at all.
        mine, epics = [], set()
    if not promote_only:
        with _phase("close_finished_epics"):
            close_finished_epics(epics)
        # The epic line (DRE-5152): the label kept honest and the last starts
        # confirmed, then the next waiting epic started if the cap has room —
        # after the close, which is what opens a slot, and before the carry.
        # Fleet-wide, so neither reads `_idle_pass` (the owner's sweep is
        # often idle) and both stop at the rail. The start is the owner's
        # alone; `start_queued_epics` says so in other repos' sweeps.
        if off_rail() and "tend_epic_queue" in OFF_RAIL_SKIPPED:
            print(off_rail_notice("tend_epic_queue", OFF_RAIL_SKIPPED["tend_epic_queue"]))
        else:
            try:
                with _phase("tend_epic_queue"):
                    tend_epic_queue()
            except Exception as e:  # noqa: BLE001 — one phase must not stop the sweep
                _write_failures.append(f"epic queue: {e}")
                print(f"ERROR: tend_epic_queue: {e}", file=sys.stderr)
        if off_rail() and "start_queued_epics" in OFF_RAIL_SKIPPED:
            print(off_rail_notice("start_queued_epics",
                                  OFF_RAIL_SKIPPED["start_queued_epics"]))
        else:
            try:
                with _phase("start_queued_epics"):
                    start_queued_epics()
            except Exception as e:  # noqa: BLE001 — one phase must not stop the sweep
                _write_failures.append(f"epic start: {e}")
                print(f"ERROR: start_queued_epics: {e}", file=sys.stderr)
        # BEFORE promote_ready reads its candidates, and that order is
        # load-bearing (DRE-5347): a child's parent lane is read after the
        # carry, never before it, so an approved epic dragged into Todo is back
        # in In Progress by the time its children are asked about.
        if off_rail() and "carry_epics_out_of_todo" in OFF_RAIL_SKIPPED:
            print(off_rail_notice("carry_epics_out_of_todo",
                                  OFF_RAIL_SKIPPED["carry_epics_out_of_todo"]))
        else:
            with _phase("carry_epics_out_of_todo"):
                carry_epics_out_of_todo()
    # The WIP base and the nudge list, from the helper limit-recovery counts
    # its room from too (DRE-4934) — so the two cannot disagree. It drops the
    # epics `repo_epics(mine)` found above, the same set on the same cards.
    # `swept` keeps the board read's own list for the held-proof pass below.
    swept = mine
    mine = wip_base(mine)
    # On the merge path the candidates are the merged card's own dependents
    # (DRE-3236) — read in one request by identifier, through the same gates.
    # A card promotable for any other reason waits for the cron, which
    # merge_sweep_gate already made the backstop for what the gate declines.
    with _phase("promote_ready"), _fills_ledger("promote_ready"):
        if _door_hold:
            raise BoardHeld(_door_hold[0])  # skipped, one line — never on an empty board
        if _idle_pass:
            raise BoardIdle(_idle_pass[0])  # nothing to promote: the idle line said so
        scope = merged_card_scope() if promote_only else None
        if scope is not None:
            print(
                f"promote-only: scoped to {scope.card}'s "
                f"{len(scope.dependents)} dependent(s)"
            )
            promote_ready(
                active_count=wip_count(mine),
                candidates=backlog_children(only=scope.dependents),
            )
        elif promote_only:
            promote_ready(active_count=wip_count(mine))
        else:
            # A finished epic in Backlog closes off the Backlog read promotion
            # makes anyway (DRE-6410) — the full sweep's alone, so the gate
            # path stays the gate. The active epics closed above, before
            # `start_queued_epics`; a Backlog close opens its slot in the cap
            # for the next pass to fill.
            promote_ready(active_count=wip_count(mine), close_epics=True,
                          resolve_blockers=True, ask_cap=True, clock_epics=True)
    if promote_only:
        print(f"promote-only: gate evaluated (WIP base {wip_count(mine)})")
        _report_degraded()
        # The event-driven gate runs the epic gate too, so it can find a stale
        # prose defect — and a red run is the epic's whole escalation, so it
        # must be red on this path as well (DRE-2676). `_degraded` is not read
        # here or below (DRE-4214): a step that handled its fault owes the
        # line above, not a red run.
        if _write_failures or _stale_defects:
            _print_recorded_failures()
            sys.exit(
                f"reconcile: {len(_write_failures)} write failure(s), "
                f"{len(_stale_defects)} unfixed card defect(s) — see ERROR lines above"
            )
        return
    # A proof card held In Review for the operator gets the Hand-work bound
    # (DRE-6852), and so does one held on the CEO's press outside Green
    # Light, which the return branch never reads (DRE-7741). Over `swept`,
    # the board read's own cards, so the pass reads only the cards that read
    # already narrowed to this repo, with their comment windows, and spends
    # no request: the one shared read stays charged to `board_read`, and a
    # held or idle read hands it an empty list. Its late list (DRE-7965) also
    # reads this repo's Hand-work cards off the same snapshot, and its Queued
    # cards off promotion's read — which is why this pass runs AFTER
    # `promote_ready`, the one read of that lane; a Queued lane that was not
    # read leaves the list incomplete. It pays one paged read for a `PROOF:`
    # card whose window is not its whole thread, from the pass's cache when
    # `flag_stranded` already paid for it. Full sweeps only: the event modes
    # have returned above.
    try:
        with _phase("alarm_held_proofs"):
            if board_was_read:
                # Once each: a card promotion moved is in two of these reads.
                held_cards = list(swept)
                seen = {c["identifier"] for c in held_cards}
                for card in [*active_cards(LATE_PROOF_LANES), *(_queued_cards or ())]:
                    if (card["identifier"] not in seen and card_repo(card) == REPO_SLUG
                            and not automation_card(card)):
                        seen.add(card["identifier"])
                        held_cards.append(card)
                if _queued_cards is None:
                    alarm_held_proofs(held_cards, queued_read=False)
                else:
                    alarm_held_proofs(held_cards)
            else:
                alarm_held_proofs(swept, board_read=False)
    except Exception as e:  # noqa: BLE001 — one phase must not stop the sweep
        _write_failures.append(f"held-proof alarm: {e}")
        print(f"ERROR: alarm_held_proofs: {e}", file=sys.stderr)
    # The auto-advance's backstop (DRE-6653): a Backlog epic whose blockers
    # are all terminal goes back to Planning, whoever closed the blocker. Off
    # the promotion phase's Backlog read, so after it; full sweeps only — the
    # merge path's `--close-only` keeps the hook alone and has returned above.
    with _phase("return_waiting_epics"):
        return_waiting_epics(set(_backlog_epics))
    # BEFORE the nudge loop, and that order is load-bearing (DRE-4356): this
    # pass moves a hand-built card into the review lane off its open pull
    # request, and updates the snapshot when it does — so the loop below reads
    # the card in the lane it is now really in and shepherds it as a card in
    # review, instead of re-making the transition with a receipt of its own.
    # Full sweeps only: `--promote-only`, `--close-only` and `--conflicts-only`
    # have all returned above, which is what keeps a board-wide pass off the
    # merge path that runs on every merge in the fleet.
    with _phase("hand_built_to_review"):
        if _idle_pass:
            raise BoardIdle(_idle_pass[0])  # this repo's own pull requests' cards
        move_hand_built_to_review()
    # The nudge loop (DRE-3639): one phase, because a sweep's per-card
    # work is one question — what is stuck and what does it need — and a
    # line per card is a log nobody greps.
    with _phase("nudge_loop"):
        for card in mine:
            ident, state = card["identifier"], card["state"]["name"]
            if held(card) or ident in flagged:
                # DRE-6181: the one held card the loop comes back to — a
                # review-cap hold, held In Review on the head it is bound to
                # (DRE-9459), which may have stopped before its blocker. It
                # writes only what is missing and moves nothing; a new head
                # is the holds lane's to lift.
                at = None if ident in flagged else review_cap_park_unfinished(card)
                if at:
                    try:
                        pr = pr_for(ident)
                    except ReconcileReadError as e:
                        _read_failures.append(str(e))
                        print(f"ERROR: pr_for {ident}: {e}", file=sys.stderr)
                        continue
                    if (card_pr.has_work_pr(pr)
                            and card_pr.pr_state(pr) == card_pr.OPEN
                            and pr.get("headRefOid") == at):
                        hand_review_nudge_to_person(card, pr, *review_standing(pr))
                continue  # human-hold: untouched until a human removes the label
            if limit_recovery.waiting(card_comment_bodies(card)):
                continue  # DRE-3171: a limit death is a wait, and the wall is not down yet
            # A card in a start lane is first owed its start window (DRE-7108):
            # a promoted card nobody built is re-fired then, whichever of the
            # start lanes it sits in. updatedAt is never older than the card's
            # entry into its lane, and the re-dispatch receipt bumps it, so this
            # one clock is both the quiet wait after the entry and the gap
            # between two re-fires. Every other card keeps its lane's window.
            idle = age_minutes(card["updatedAt"])
            window = STALE_MINUTES.get(state, 9999)
            if idle < (min(window, START_WINDOW_MINUTES)
                       if state in lane_contract.START_LANES else window):
                continue

            try:
                pr = pr_for(ident)
            except ReconcileReadError as e:
                # An unreadable answer is NOT "no PR": act on nothing for this
                # card (no requeue, no receipt), sweep the rest, exit red at the
                # end so medic sees it (DRE-2034; happened live twice 2026-06-28).
                _read_failures.append(str(e))
                print(f"ERROR: pr_for {ident}: {e}", file=sys.stderr)
                continue
            # card_pr.has_work_pr is the ONE "this card produced a PR" predicate
            # (DRE-2316): OPEN or MERGED. Every no-PR branch below is reachable
            # only when it is False, so a merged PR can never read as a dead run
            # here — the mistake the run's own Report step made ten seconds after
            # PR #137 merged.
            has_pr = card_pr.has_work_pr(pr)
            merged = has_pr and card_pr.pr_state(pr) == card_pr.MERGED
            is_open = has_pr and card_pr.pr_state(pr) == card_pr.OPEN
            # THE ONE QUESTION FIRST (DRE-7108): has the build started in this
            # lane? A card with no pull request in a start lane and no start
            # receipt newer than its entry is NOT STARTED — promoted, and no run
            # began. A card that has started, or carries a pull request, is
            # judged on its lane's own window, exactly as before.
            not_started = False
            if state in lane_contract.START_LANES and not has_pr:
                try:
                    not_started = not build_started(card)
                except ReconcileReadError as e:
                    # Unread is not "not started": act on nothing for this card,
                    # sweep the rest, and exit red (DRE-2034's rule).
                    _read_failures.append(str(e))
                    print(f"ERROR: {e}", file=sys.stderr)
                    continue
            if not not_started and idle < window:
                continue
            print(f"stale: {ident} in {state} (pr={pr['number'] if pr else None})")

            if state == REVIEW_LANE and not is_open:
                # A WAITING PROOF IS NOT A DEAD RUN (DRE-8438). Its record pull
                # request was closed while the proof waits (DRE-8441, DRE-8452),
                # its `🔬 proof-waiting` hold says on what, and the proof
                # dispatcher re-runs it from its branch — so it keeps its lane.
                # Ahead of the hand-built skip and the dead-run arm below: that
                # skip keeps a proof card off the arm for a different reason
                # (who starts its run), and the hold is the reason here.
                try:
                    waiting = waiting_proof_off_pr(card, pr)
                except ReconcileReadError as e:
                    # Unread is not "no hold": act on nothing for this card,
                    # sweep the rest, exit red (DRE-2034's rule).
                    _read_failures.append(str(e))
                    print(f"ERROR: {e}", file=sys.stderr)
                    continue
                if waiting:
                    print(
                        f"proof-waiting: {ident} in {REVIEW_LANE} with its record "
                        f"pull request #{pr['number']} closed — left to the proof "
                        f"dispatcher; held by {waiting}"
                    )
                    continue

            if hand_built(card) and not has_pr:
                # DRE-2524, second half: the label suppresses the sweep's own
                # dispatch, not just the watchdog's alarm about it. Every no-PR
                # branch below starts or restarts an agent — a not-started card is
                # re-dispatched, a dead run is requeued to the queue (which the
                # next sweep promotes, and so dispatches) and then parked with
                # HOLD_LABEL (DRE-7108). On hand-built work that is
                # a competing run on a card the label says no run is coming for.
                # Scoped to `not has_pr` on purpose: once there IS a pull request
                # the branches below are ordinary PR shepherding (merged → Done,
                # open → In Review) and stay label-blind like every PR-level backstop.
                print(
                    f"hand-built: {ident} in {state} with no PR — no dispatched "
                    "run is coming by design, leaving alone"
                )
                continue

            if merged:
                # Same guard as linear-sync's card-done (the six portico false
                # closes — DRE-2242 ×2, DRE-2241, DRE-2218, DRE-2253, DRE-2252):
                # for a `no-code` operator card or a `DEMO:`-titled card the merge
                # is not the work, and this backstop must not re-close one sweep
                # later what linear-sync deliberately left open. The marker
                # comment posts at most once (card-done normally already did);
                # the card then sits here, correctly open, until the operator
                # closes it by hand. The same ruling card-done makes, so a
                # `PROOF:` card whose record merged with the critic's APPROVE
                # at the merged head closes here too (DRE-5919) — and one whose
                # GitHub read failed at card-done gets another ask each sweep.
                merged_url = f"https://github.com/{REPO}/pull/{pr['number']}"
                skip, proof_note = linear_ops.merge_close_ruling(
                    ident,
                    card.get("title") or "",
                    [l["name"] for l in (card.get("labels") or {}).get("nodes", [])],
                    merged_url,
                )
                if skip is not None:
                    print(
                        f"AUTO-DONE SKIPPED for {ident}: {skip} — the operator "
                        "closes this card by hand (see linear_ops.merge_close_ruling)."
                    )
                    if not linear_ops.count_comments(
                        ident, linear_ops.MERGED_NOT_CLOSED_MARKER
                    ):
                        linear_ops.cmd_comment(
                            ident,
                            linear_ops.merged_not_closed_comment(merged_url, skip),
                        )
                    continue
                # Break-glass debt (DRE-2737): the same call linear-sync's
                # card-done makes, for the same reason the no-code guard is
                # mirrored here — linear-sync can be down, and this backstop must
                # not close a card that owes the classification it skipped. Read
                # off the `break-glass:used` receipt, so a marker removed
                # mid-flight neither strands the card nor cancels the debt.
                if break_glass.owes_review(
                    [l["name"] for l in (card.get("labels") or {}).get("nodes", [])]
                ):
                    if not linear_ops.count_comments(ident, break_glass.REVIEW_TAG):
                        linear_ops.cmd_comment(
                            ident,
                            break_glass.review_notice(
                                f"https://github.com/{REPO}/pull/{pr['number']}"
                            ),
                        )
                    # From-lane-conditional on the door's reading (item 33).
                    linear_ops.cmd_state(ident, break_glass.REVIEW_STATE, **_door_guard(card))
                    continue
                # Unconditional on purpose, door or not: the merge is GitHub's
                # ground truth and Done is terminal — the same close the cron
                # makes on Linear's read, which also re-reads nothing first.
                linear_ops.cmd_state(ident, "Done")
                linear_ops.cmd_comment(
                    ident,
                    proof_note or "🧹 Reconcile: PR was already merged — moved to Done.",
                )
            elif state in lane_contract.START_LANES and not is_open and not_started:
                # PROMOTED, NOT STARTED (DRE-7108) — the same path in every start
                # lane, Todo and In Progress alike, and never a dead run: nothing
                # ran, so there is no death to count. It was the Todo branch's
                # until the flip put promoted cards in In Progress, where the
                # dead-run branch below would have requeued them after an hour.
                #
                # LIVENESS FIRST (DRE-4830). A card whose first run is still QUEUED has posted
                # no heartbeat, so "no run receipt" and "no run" look identical
                # from here — and on 2026-09-24 this branch re-dispatched six
                # portico cards sixteen minutes after their dispatch, while all
                # seven runs sat behind a saturated runner pool. The duplicate
                # queues behind the original, holds a queue place and a runner
                # slot, and if the original's pull request merges first it builds
                # the card a second time onto the merged branch (DRE-4828).
                # No receipt: this is a quiet wait, and a comment every fifteen
                # minutes for the hours a run can sit queued is noise on the
                # card. flag_stranded still says it once, in plain English.
                #
                # NO-CODE FIRST (DRE-9154). A person builds a `no-code` card,
                # and the relay refuses to dispatch one; on 2026-11-03 this
                # branch re-dispatched DRE-7083 anyway. No dispatch, no
                # comment, and the card keeps its lane: one
                # `no-code-in-build-lane:` line (limit_recovery.NO_CODE_TAG,
                # declared in config/proof-reach.json) says it was held back.
                if limit_recovery.no_code(card):
                    print(limit_recovery.no_code_line(ident, state, "reconcile"))
                    continue
                refusal = build_run_refusal(ident)
                if refusal:
                    print(f"live: {ident} — {refusal}; not re-dispatching")
                    continue
                # Then the runner line: a card the relay is holding until a
                # runner is free has no run to list, and only the console's
                # hold comment says it is alive. Quiet, like the wait above.
                held_since = runner_line_held_since(card)
                if held_since:
                    print(f"start-window: {ident} held on the runner line since "
                          f"{_pt(held_since)}")
                    continue
                # The receipt follows the dispatch's REAL outcome: a 🧹 success
                # receipt on a 403'd dispatch is the DRE-1254 false-receipt class.
                # The success note is _TODO_REDISPATCH_NOTE so the watchdog's
                # prior-redispatch detection (see flag_stranded) still matches it.
                if redispatch(card):
                    linear_ops.cmd_comment(ident, f"🧹 Reconcile: {_TODO_REDISPATCH_NOTE}.")
                else:
                    linear_ops.cmd_comment(
                        ident,
                        "🚨 Reconcile: re-dispatch FAILED — the dispatch call did not "
                        "go through, so no run was started. The sweep run is red; "
                        "medic will pick it up, and the next sweep retries.",
                    )
            elif state == "In Progress" and is_open:
                linear_ops.cmd_advance(ident, REVIEW_LANE, "In Progress")
                if _nudge(review_workflow(), pr["number"]):
                    linear_ops.cmd_comment(
                        ident,
                        "🧹 Reconcile: PR exists but card was stuck In Progress — "
                        f"advanced to {REVIEW_LANE}, critic re-triggered.",
                    )
            elif state in lane_contract.START_LANES and not is_open:
                # STARTED, and no PR past the staleness window: dead (silent
                # crash), HUNG (timed out — never reached agent-task's report
                # step, so only we see it) — or STILL RUNNING a legitimately long
                # build. Check liveness FIRST: a queued/in_progress run means not
                # dead regardless of elapsed time, and a requeue would kill it
                # (the Todo transition re-dispatches; the fresh run cancels
                # the live one via the per-card concurrency group — DRE-2032,
                # run 29125285930 / DRE-2023's three-loop death). Otherwise
                # requeue a couple of times; after the shared cap, HOLD
                # instead of looping forever (DRE-1403).
                if agent_run_alive(ident):
                    print(f"live: {ident} agent run still going — leaving alone")
                    continue
                # THE ARTIFACT FACT, BEFORE THE ABSENT PR (DRE-3262). "No pull
                # request" is the only thing this branch could see, and on
                # 2026-09-06 it was true of a card whose 93 minutes of green
                # work were sitting in `rescue-DRE-3165.patch` — the rescue push
                # was refused with 400 on both of its own fresh mints. A requeue
                # there rebuilds from nothing what the artifact is holding. The
                # card's own marker says where the work is; dispatch the
                # delivery, once, and requeue only if that route is spent.
                if redeliver_rescued_work(ident, card_comment_bodies(card)):
                    continue
                # since=RESET_TAG: only deaths after the last un-park count.
                dead = linear_ops.count_comments(ident, DEAD_TAG, since=RESET_TAG)
                if dead >= REQUEUE_CAP:
                    # The planner once, then the hold (DRE-6186).
                    if not hand_dead_run_to_planner(card, dead, card_comment_bodies(card)):
                        continue
                else:
                    # To the queue (DRE-7108): `promote_ready` promotes it again
                    # on the same gates as the first time, the WIP cap among
                    # them. `--park` because the move is deliberate: the
                    # building-card reroute (DRE-1885) would otherwise turn an In
                    # Progress → queue move into a Todo one.
                    # From-lane-conditional on the door's reading (item
                    # 33): requeued only if still in its lane and still
                    # neither held nor hand-built — no receipt otherwise.
                    if linear_ops.cmd_state(ident, QUEUE_LANE, "--park", **_door_guard(
                        card, labels_absent=(HOLD_LABEL, *routing_verdict.hand_marks())
                    )) is False and _door_guard(card):
                        continue
                    linear_ops.cmd_comment(
                        ident,
                        f"🪦 {DEAD_TAG}: {state} with no PR past the "
                        f"{STALE_MINUTES[state]}-minute window — agent run "
                        f"appears dead (hung or lost). Requeued to {QUEUE_LANE} "
                        f"(dead run {dead + 1}/{REQUEUE_CAP + 1}).",
                    )
            elif state == REVIEW_LANE and is_open:
                # ONE review lane since DRE-2726, and the branch it takes is decided
                # by the EVIDENCE rather than by which of two lanes the card sat in.
                # The two lanes both meant "a pull request is open and being
                # checked"; what actually differs is whether a verdict is bound to
                # the head yet.
                #
                # Both nudges are capped per head (REVIEW_NUDGE_CAP, DRE-5231):
                # the receipt says what stands on the head and how much of the
                # budget is spent, and at the cap the card goes to a person
                # instead of round again. Why the gate declined is NOT this
                # receipt's job — the gate's own note on the pull request says
                # what it holds on (DRE-5228); the sweep reports only what it
                # can read off the thread and that no merge followed.
                head = pr.get("headRefOid") or ""
                if pr.get("isDraft"):
                    # DRE-6423: the critic skips a draft by design (DRE-5801)
                    # and the gate never merges one, so neither budget is
                    # spent here and a draft at the cap is not handed to a
                    # person. Said once per head; review_nudges_spent counts
                    # only the receipts after it, so ready restarts the count.
                    if review_nudge_draft_standing(card, head):
                        print(f"review-nudge: {ident} PR #{pr['number']} is a "
                              "draft — already said, nothing spent")
                    else:
                        linear_ops.cmd_comment(
                            ident,
                            f"🧹 Reconcile: {REVIEW_NUDGE_DRAFT_KEY} @{head} — "
                            f"PR #{pr['number']} is a draft, and "
                            "the critic skips a draft by design, so no review "
                            "or merge-gate re-trigger is spent on it. Nothing "
                            "is counted here until it is marked ready; this "
                            f"head's budget then starts again at 0/{REVIEW_NUDGE_CAP}.",
                        )
                    continue
                tag, critic, verifier = review_standing(pr)
                if proof_record_owned_by_proof_run(card, pr, tag, critic):
                    # DRE-6406, DRE-6650: the proof run's re-run branch
                    # amends it; a gate re-trigger cannot, and the park would
                    # put a question in front of the CEO that is not his.
                    continue
                bound = tag == GATE_NUDGE_KEY
                base = stacked_base_hold(pr) if bound else None
                if base:
                    # DRE-8503: the gate holds a stack until it is
                    # retargeted, which no re-trigger does; the budget waits
                    # for the base to move, and the CEO is not asked.
                    print(f"review-nudge: {ident} PR #{pr['number']} is held "
                          f"on its base {base} until it is retargeted — "
                          "no nudge, nothing spent")
                    continue
                spent = review_nudges_spent(card, tag, head)
                if spent >= REVIEW_NUDGE_CAP:
                    # DRE-9191: a head held only by what was stopped, not
                    # failed, is re-run once before anybody is asked.
                    rerun = review_cap_rerun(card, pr, tag)
                    if not rerun.handled:
                        hand_review_nudge_to_person(
                            card, pr, tag, critic, verifier,
                            rerun_jobs=rerun.rerun_jobs)
                elif bound:
                    if _nudge(gate_workflow(), pr["number"]):
                        linear_ops.cmd_comment(
                            ident,
                            f"🧹 Reconcile: {GATE_NUDGE_KEY} @{head} "
                            f"({spent + 1}/{REVIEW_NUDGE_CAP}) — critic {critic}, "
                            f"verifier {verifier}, and the gate "
                            "has not merged it; merge gate re-triggered.",
                        )
                else:
                    # review_workflow(), not a hardcoded qa-review.yml: in the
                    # self-host repo that filename is the reusable and the
                    # dispatch would 422 silently into _write_failures (DRE-2047).
                    if _nudge(review_workflow(), pr["number"]):
                        linear_ops.cmd_comment(
                            ident,
                            f"🧹 Reconcile: {REVIEW_NUDGE_KEY} @{head} "
                            f"({spent + 1}/{REVIEW_NUDGE_CAP}) — "
                            "no critic verdict bound to this head after "
                            f"{STALE_MINUTES[REVIEW_LANE] // 60}h; review re-triggered.",
                        )
            elif state == REVIEW_LANE and not is_open:
                # Capped like the In Progress dead-run path (DRE-1403 mechanics,
                # same shared DEAD_TAG counter): uncapped, a card whose PR keeps
                # reading as gone laps the review lane → Todo → In Progress → the
                # review lane forever, burning an agent run per lap (DRE-2034).
                # since=RESET_TAG: only deaths after the last un-park count.
                dead = linear_ops.count_comments(ident, DEAD_TAG, since=RESET_TAG)
                if dead >= REQUEUE_CAP:
                    # The same helper as the In Progress cap (DRE-6186).
                    if not hand_dead_run_to_planner(card, dead, card_comment_bodies(card)):
                        continue
                else:
                    # To the queue, deliberately, as the dead-run branch above
                    # does it (DRE-7108): `promote_ready` brings it back.
                    if linear_ops.cmd_state(ident, QUEUE_LANE, "--park", **_door_guard(
                        card, labels_absent=(HOLD_LABEL, *routing_verdict.hand_marks())
                    )) is False and _door_guard(card):
                        continue
                    linear_ops.cmd_comment(
                        ident,
                        f"🪦 {DEAD_TAG}: {REVIEW_LANE} with no PR — requeued to {QUEUE_LANE} "
                        f"(dead run {dead + 1}/{REQUEUE_CAP + 1}).",
                    )
            nudges += 1
    # The fifth fix-loop recovery route (DRE-6352), a backstop like the four
    # in the tuple above and run the same way — but here, after the nudge
    # loop, because it must come after redeliver_rescued_work's branch and
    # never before it: a fix run's work that is still on its way to the
    # branch is delivered before the loop that would redo it is restarted.
    with _phase("redispatch_committed_not_pushed"):
        try:
            redispatch_committed_not_pushed()
        except ReconcileWriteError as e:
            _write_failures.append(str(e))
            print(f"ERROR: redispatch_committed_not_pushed: {e}", file=sys.stderr)
    # The break-glass KPI, beside the sweep's own numbers (DRE-2737): a rising
    # count is a finding about the front door, not about the people using it.
    with _phase("report_break_glass"):
        if _idle_pass:
            raise BoardIdle(_idle_pass[0])  # a Linear count an idle pass does not buy
        report_break_glass()
    # The promise nothing kept (DRE-4492, DRE-5278): an epic with the critics
    # whose review never ran. The watcher is handed this repo's active epics
    # and its Planning epics with children, with their lanes, off the board
    # read this sweep already paid for (DRE-5286, `rereview_watch_scope`).
    # NOT skipped on an idle pass (the PR #687 critic's item 3): the stall
    # watchdog is fleet-wide and runs, and it leaves this repo's Planning epics
    # with children to this watcher (`_with_the_critics`). Idle means nothing
    # in motion or Backlog; a Planning epic is neither. The scope reads the
    # lanes the fleet phases' board read already paid for, so it costs nothing.
    with _phase("report_rereview_missing"):
        try:
            watched, lane_of = rereview_watch_scope(epics)
            rereview_watch.report(watched, epic_thread, lane_of)
        except BoardNotRead:
            raise  # skipped by its phase (Stage 2 item 34; an idle pass)
        except Exception as e:  # noqa: BLE001 — a notice we could not post is a write
            _write_failures.append(f"rereview-missing: {e}")
            print(f"ERROR: report_rereview_missing: {e}", file=sys.stderr)
    # The epic-growth KPI (DRE-2739), beside the sweep's own numbers: green-lit
    # at N, running M, and any card that joined without the plan moving with it.
    with _phase("report_epic_growth"):
        near_cap = report_epic_growth(epics)
    # The fix loop's own grouping (DRE-2810), audited where the stub lives —
    # the only way "every stub in the fleet carries it" is checked rather than
    # remembered — and any REQUEST_CHANGES trigger GitHub cancelled before it
    # could start, which otherwise reads as a harmless duplicate dispatch.
    with _phase("report_fix_concurrency"):
        report_fix_concurrency()
    with _phase("report_evicted_fix_runs"):
        report_evicted_fix_runs()
    # The epics approaching Linear's comment cap, in the sweep's own summary
    # (DRE-3343). One line, and only when there is one to write: a thread that
    # fills cannot be emptied, so the warning has to arrive while moving the
    # receipts is still cheap. Silent below the line, by design.
    if near_cap:
        print(
            "epic-comment-cap: "
            + ", ".join(f"{epic} at {total}" for epic, total in near_cap)
            + f" of {linear_ops.COMMENT_CAP} comments — move the receipts "
            "before the line (docs/epic-comment-cap.md)"
        )
    print(cycles_line())
    print(f"sweep complete: {nudges} nudge(s)")
    _report_degraded()
    # Each card on the standing-defect ledger is a console alert, and an alert
    # whose card has left it is resolved (DRE-8632). The full sweep's alone:
    # the `--promote-only` gate returned above, so it cannot flap the alert.
    # A pass whose ledger is short (`_ledger_unread`) resolves nothing.
    # Nothing it raises moves the exit below.
    try:
        standing_defect_alert.settle(_stale_defects, REPO_SLUG, unread=_ledger_unread)
    except Exception as e:  # noqa: BLE001 — an alert never decides the exit
        print(f"{standing_defect_alert.TAG} not settled this pass — "
              f"{type(e).__name__}: {e}")
    # The reads the sweep job fell back to Linear on are one console alert for
    # the repo, and a full pass that fell back on none resolves it (DRE-8798).
    # The job's last step settles it, over every door-reading step's lines
    # (DRE-9251); this process only says whether this pass may. The full
    # sweep's alone, like the standing-defect alert: the card-scoped,
    # `--promote-only` and `--close-only` passes returned above and write
    # nothing, and an idle pass skips the board read, so it says `idle` and
    # would flap the alert otherwise. Nothing here moves the exit below: a
    # file that is not written leaves the alert as it stands.
    try:
        read_fallback_alert.write_settle(f"idle ({_idle_pass[0]})" if _idle_pass else None)
    except Exception:  # noqa: BLE001 — the Settle step says `no settle file`
        pass
    if _write_failures or _read_failures or _stale_defects:
        # Red run -> medic's failed-workflow path picks it up. Never exit 0
        # when a write we claimed to make didn't happen (DRE-1254 lesson), when
        # a card's PR state was unreadable (DRE-2034 lesson), or when a card
        # defect the sweep reported hours ago is still standing (DRE-2676 —
        # a report nobody reads is how five cards froze for five days).
        # `_degraded` is deliberately not in this list (DRE-4214): a fault a
        # step handled by reporting nothing is said above, not exited on.
        _print_recorded_failures()
        sys.exit(
            f"reconcile: {len(_write_failures)} write / {len(_read_failures)} read "
            f"failure(s), {len(_stale_defects)} unfixed card defect(s) — see "
            "ERROR lines above"
        )


# ── What a dispatched pass is about (DRE-3645) ──────────────────────────────
# The relay fires `repository_dispatch: reconcile` every time a card reaches
# Done, carrying `{reason: "card-done", identifier: "DRE-…"}`, and the
# reusable puts both in this pass's environment (DRE-3640). Until they were
# read here, every one of those dispatches bought a FULL board pass — 67 to 92
# Linear requests — for one card: about 460 of the fleet's 2,500 an hour on
# 2026-09-15, six of them on portico inside fourteen minutes.
#
# A card going Done can change exactly two things: whether the cards it blocks
# are promotable, and whether its parent epic is finished. That is the scoped
# pass a merge has run since DRE-2930 and DRE-3236 — the gate, then one pass per
# flag it names, each with `MERGED_CARD` set — and the dispatch runs it and
# nothing else. Since DRE-9254 this is the ONLY place those passes run on a
# merge: `linear-sync.yml` ran them inline too, in the merge's `pull_request`
# run, where the read door refuses every read but the merged card's own, so
# they read Linear. The `*/15` sweep is the backstop when a dispatch is lost.
# The backstops, the watchdogs, the Intake age-out and the nudge loop are the
# cron's: a Done changes nothing any of them reads. The dispatch could never
# simply be dropped: a `no-code` card the operator closes by hand reaches the
# board through the relay alone.
CARD_DONE = "card-done"


class SweepScope(NamedTuple):
    """What this pass is about. `card` is None for a full pass."""

    reason: str  # `card-done`, or why the pass is full (`schedule` when unsaid)
    card: str | None  # the card that went Done, when the pass is scoped to it
    passes: tuple[str, ...]  # the merge-sweep gate's flags for that card


def sweep_scope() -> SweepScope:
    """Read `SWEEP_REASON` / `SWEEP_CARD`, decide, and print the one line.

    Only `card-done` WITH a card narrows anything. `epic-activated`, an empty
    reason (the cron, `workflow_dispatch`), a word this file does not know, and
    card-done with no card to narrow to are all the full pass that ran before
    this existed — both variables stay optional, and absence is the safe case.

    The narrowing is `merge_sweep_gate.decide`, the merge path's own gate, so
    an unreadable card falls OPEN to both passes and an exhausted quota falls
    CLOSED to none, exactly as it does there.
    """
    raw = (os.environ.get("SWEEP_REASON") or "").strip()
    card = (os.environ.get("SWEEP_CARD") or "").strip().upper()
    if raw.lower() != CARD_DONE:
        reason = raw or "schedule"
        print(f"sweep-scope: full pass ({reason})")
        return SweepScope(reason, None, ())
    if not card:
        print(f"sweep-scope: full pass ({CARD_DONE} — no card named, nothing to narrow to)")
        return SweepScope(CARD_DONE, None, ())
    passes = tuple(merge_sweep_gate.decide(card))
    print(
        f"sweep-scope: {CARD_DONE} {card} — scoped to its dependents and parent "
        f"({len(passes)} pass(es))"
    )
    return SweepScope(CARD_DONE, card, passes)


def _run_card_done(scope: SweepScope) -> None:
    """The merge path's scoped passes for `scope.card`, in-process.

    `MERGED_CARD` is how `merged_card_scope` learns the card; it is restored
    afterwards so it cannot scope anything else in this process. A pass that
    exits red stops the rest, as linear-sync's `bash -e` loop over the same
    flags did until DRE-9254 left this the only place they run.
    """
    before = os.environ.get("MERGED_CARD")
    os.environ["MERGED_CARD"] = scope.card or ""
    try:
        for flag in scope.passes:
            main(
                promote_only=flag == merge_sweep_gate.PROMOTE,
                close_only=flag == merge_sweep_gate.CLOSE_EPICS,
            )
    finally:
        if before is None:
            os.environ.pop("MERGED_CARD", None)
        else:
            os.environ["MERGED_CARD"] = before


# A rate-limited sweep exits with its OWN code (DRE-2923). Non-zero, because a
# board that has stopped being reconciled must never go quiet — but distinct
# from the generic 1 every real failure exits, so the condition is readable
# from the exit status alone. 75 is EX_TEMPFAIL: "the failure is temporary,
# try again later", which is exactly what a quota exhaustion is. The number
# is gh_read_retry's (DRE-4157): a workflow step that cannot read GitHub for
# quota stops with the same code, so the two are one reading.
RATE_LIMITED_EXIT = gh_read_retry.RATE_LIMITED_EXIT


def run(argv: list[str]) -> None:
    """The CLI edge. Its whole job is the ONE failure that is not a defect
    (DRE-2923): a Linear quota exhaustion, which used to escape as
    `urllib.error.HTTPError: HTTP Error 400: Bad Request` with a traceback
    ending inside urllib — no endpoint, no reason, and not even the name of the
    call that failed. Four consecutive sweeps failed that way on 2026-09-01 and
    none of them could say the estate was fine and we were merely over quota.

    Everything else keeps its ordinary loud path: a real Linear failure, a
    write failure, a read failure all still surface exactly as before.

    It is also where a DISPATCHED pass is narrowed (DRE-3645, `sweep_scope`).
    Only a full-pass request is: a caller that named a mode already asked for
    exactly one pass, and the environment neither widens nor narrows it.
    """
    modes = ("--promote-only", "--conflicts-only", "--close-epics")
    try:
        if not any(flag in argv for flag in modes):
            scope = sweep_scope()
            if scope.card is not None:
                _run_card_done(scope)
                return
        main(
            promote_only="--promote-only" in argv,
            conflicts_only="--conflicts-only" in argv,
            close_only="--close-epics" in argv,
        )
    except linear_ops.LinearRateLimited as e:
        print(f"reconcile: {e}", file=sys.stderr)
        print(
            # WHICH user (DRE-3321). "The workspace API quota" was the right
            # noun for one Linear user and the wrong one since DRE-3172 made
            # two: the limit is PER USER, so a dry bucket belongs to one of
            # them and the reader's next question is which. The run declares
            # it in LINEAR_IDENTITY; an undeclared run says so rather than
            # guessing.
            f"reconcile: the {linear_ops.declared_identity()} user's Linear "
            "quota is exhausted — this is a transient, self-healing condition, "
            "NOT a defect in the estate. Nothing to retry: the quota refills "
            "on its own and the next scheduled sweep reconciles the board.",
            file=sys.stderr,
        )
        raise SystemExit(RATE_LIMITED_EXIT) from e


if __name__ == "__main__":
    run(sys.argv[1:])
