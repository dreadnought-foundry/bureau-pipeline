#!/usr/bin/env python3
"""The groomer — it sequences the whole Intake population into cycles, and the
CEO approves each batch before anything leaves (DRE-2683).

Nothing else in the system answers *how much, in what order, all at once*. The
critic answers whether one card can be built — the expensive question, asked one
card at a time. Planning (DRE-2719) answers whether one card is still wanted.
Both read a single card. **A batch is not a list of individually-good cards**,
and the facts that decide a batch only exist BETWEEN cards: two cards editing one
file, eleven children of one epic that belong in one cycle, a repo that waits
three months because another repo goes first.

The independent Forms review (DRE-2649) found file collisions nobody had
spotted — cards scheduled as if independent that both land in
`Thread.tsx` — and something reading one card at a time structurally cannot see
that. This module is the reader that sees the set.

## What it does, in order

  1. **Reads the whole lane.** Paginated (`linear_ops.gql_paged`). The sweep's
     `issues(first: 100)` with no cursor made its world the first 100 rows of a
     226-card queue, and WHICH rows it never saw was decided by Linear's
     default ordering (DRE-2681). A groomer that sequences page one has
     sequenced nothing, so completeness is asserted: every card in the
     population comes out carrying exactly one outcome.
  2. **Groups into units.** An epic and its children are ONE unit. Classifying
     eleven children of one Forms epic in three separate batches spreads one
     deliverable across three cycles for no reason, so the epic — not the
     card — is the atom of cycle assignment. So are a repo's bugs at a
     confirmed P3 to P5, one `bugs:<repo>` unit (DRE-9970).
  3. **Finds the collisions.** Two cards citing the same file become an ORDER
     between those two cards, reported with the file that caused it.
  4. **Sequences.** Urgent first, then High, then everything else — NEWEST
     first — subject to the constraints above, deterministically (the CEO's
     decision of 2026-09-26, DRE-4965). Repo order is a tie-break inside a day
     and never the master key (DRE-3096).
  5. **Assigns cycles.** Linear's own primitive — cycles are enabled and cycle
     11 is running, so "which cycle" is expressible today without inventing a
     container.
  6. **Proposes.** Two lists (DRE-4727): the Planning list, its order and
     the WHY on every row, and the Cancel list, a one-line reason and its
     proof on every row. Then what is deferred and what brings each one
     back, what could not be ranked at all, and — said out loud rather than
     discovered — which repos wait and roughly how long (DRE-3152). Since
     DRE-7973 (epic DRE-6648) the Cancel list is drawn from the whole lane
     and holds no Planning slot, replacing DRE-4727's rule that both lists
     came from the morning's twenty: a dead card is placed wherever it
     stands, as a person's recorded Move to Cancel already was (DRE-7826).

## The order, top to bottom (DRE-3096, DRE-4725, reversed by DRE-4965)

The CEO's decision of 2026-09-26 (DRE-4965): "He should look at the cards that
are the most recent and go back from there so that he can find the ones we
really need to get done." It reverses the oldest first DRE-4725 built on the
CEO's decision on DRE-4669 (2026-09-23). Only the order changes: DRE-4725
also removed DRE-3096's 14-day window, which had left 74 of the 117 cards older
than 14 days out of every batch, for ever, and the window stays gone.

  1. **Urgent** (Linear priority 1) opens the batch, every repo, newest first.
     The production-issue lane: a card raised while debugging goes ahead of
     everything.
  2. **High** (2) next, newest first — otherwise High means nothing.
  3. **Then everything else, NEWEST creation day first**, going back from
     there. There is no window: no card is left out of the batch for being
     old — it is reached when its turn comes — and `--window-days` is still
     accepted but excludes and orders nothing.
  4. **Repo order is a tie-break inside a day** — Portico first only among
     cards of equal priority created on the same day; then the exact
     timestamp, newest first, then the identifier.
  5. **Collisions and blockers are ordering constraints**: the newer card of
     two naming one file goes first, a blocker goes before what it blocks, and
     an Urgent or High card waiting on an unprioritised card pulls that card
     forward ahead of itself. Never a membership filter.
  6. **The date is the CREATION date**, never the last update. A stray agent
     comment must not move a card.

Inside every band, a unit serving an epic already In Progress goes ahead of
the rest, which stay newest first (the CEO's decision of 2026-10-10 on
DRE-6643, DRE-6664, `serves_in_flight`). It orders inside a band and never
across one, and the constraints of step 5 stay on top of it.

The epic is still the unit, so an epic's band is the highest priority among
the epic and its children — one Urgent child pulls the whole unit into the
batch — and its age for ordering is its NEWEST card, so one new child brings
its old epic forward with it. Inside the unit the children still go oldest
child first: that is the order they are built in, not the order of the pile.

A Bug card is placed by its CONFIRMED level, never its Linear priority
(DRE-9970, `docs/groomer.md`'s *A bug's confirmed level, and the bug unit*):
a confirmed P0, P1 or P2 ranks in the Urgent band, and a confirmed P3, P4 or
P5 in the rest. Every parentless Bug card at a confirmed P3 to P5 in one repo
is ONE unit, `bugs:<repo>` — P3, then P4, then P5, the oldest card ahead
inside each level — aged by its newest member like an epic's unit. A Bug card
with no confirmed level takes no slot and is named `waiting for its bug
level` among the cards that could not be ranked.

## Three outcomes, and only what the CEO agreed moves

`now`, `not-now`, `dead`. **"Not now" is first-class**: a card can be
well-formed, wanted, and correctly left alone for a month, and without a "later"
the only way to say it is to say "no". **"Dead" is the Cancel list — a
recommendation `propose` never acts on, and the drain executes only once the
CEO agrees** (DRE-4727, DRE-4733). The CEO's decision on DRE-4669 (2026-09-23): when
the groomer looks at the morning's twenty cards it also decides whether each
one still applies. Since DRE-7973 (epic DRE-6648) it asks that of every card
on offer, and the Cancel list holds no slot: a card whose description carries
a `Superseded by:` line, that the read called `likely-done`, or that the check
before posting found done goes on the Cancel list wherever it stands, and the
Planning list is the first `capacity` cards left in the rules' order. That
replaces DRE-4727's rule — Planning plus Cancel together the morning's twenty,
a card outside them waiting its turn — which left dead cards in Intake for
weeks while the read had already judged them. Every Cancel row carries
a one-line reason naming the card or merged PR that replaced it, because a
recommendation nobody can check is one nobody should act on; the drain cancels
it once the CEO agrees — to `Canceled`, never `Done` — with that reason written
on the card first. In the 2026-08-22 sweep
the recommendation, the decision and the execution were three separate steps,
and the executing agent caught an error in its own brief precisely because it
was working from an explicit list rather than its own judgement — and they
still are: `propose` proposes, the CEO agrees, the drain executes.

## The approval gate

`propose` writes nothing but the proposal comment `--post` asks for, and writes
that one at most once: it reads the card first and skips a proposal already
there, so a retried run adds no duplicate (vendor boundary Q3).

`drain` moves the approved Planning list out of Intake and into Planning, and
the approved Cancel list into Canceled with each card's reason commented on it
(DRE-4733). It moves **the batch that was APPROVED, read from the record**
(DRE-3338): the approval names a proposal id, the proposal comment carrying that
id is the record, and the cards in its two tables are the cards that move, in
that order. An
approval written by the pipeline's own Linear identity is refused: a gate the
proposer can pass by itself is not a gate.

The CEO says more than yes or no (DRE-3370). Beside `groom-approved` the card
carries `groom-declined: <id> — <reason>`, `groom-excluded: <id> DRE-N` and
`groom-added: <id> DRE-N`, all read the same way — anchored at the start of the
comment, emoji optional — and all honoured only when their author is not the
pipeline. The drain moves the approved lists MINUS the exclusions (on either
list) PLUS the additions (to Planning), reads the WHOLE thread to find them,
and writes one
`groom-drained: <id>` record of what it did; every refusal is written down as
`groom-drain-refused: <id> — <reason>`, and a batch that already carries a
drained record is refused, so a second dispatch moves nothing.

And the CEO can switch a whole REPO off (DRE-3403). `🧺 groom-hold-repo: atlas`
on the card leaves atlas out of every proposal until
`🧺 groom-release-repo: atlas` switches it back on: the cards are removed
before the census is built, so none of them is sent to the model, ranked,
given a cycle or counted against `--capacity`, and the page lists the repo once
as held. The lane's population and census are untouched — the work is still
there, it is just not on offer. The drain reads the same markers at drain time,
so a hold written after the proposal was posted holds those cards back (`held
back`, `repo held: <slug>`) while the rest of the batch moves. Not to be
confused with the per-repo work-in-progress cap, which stops BUILDS after
classification; this stops the cards being proposed at all.

And a decision the CONSOLE writes counts as the CEO's (DRE-3754). The console
holds only the fleet's Linear key, so a signed-in owner's Approve, Decline or
"not this one" is authored by the pipeline's own identity — and refused by the
rule above, which is how the CEO came to be told to paste a Linear key before
every decision. Now the console signs: an Ed25519 receipt on the comment's last
line, over the marker, the card, the batch, the console user and the time,
made with a key no workflow or agent holds (`console_receipt.SPEC`). A
pipeline-written marker carrying a receipt that verifies decides; one without a
receipt is refused exactly as before; one whose receipt fails is refused with
the reason in the record. The CEO's own Linear user is read as it always was.

And the next proposal ANSWERS the last decline (DRE-3373). `propose --post`
reads the card first, and when it finds a decline newer than the last proposal
there — unapproved, reasoned, not written by the pipeline — the page opens with
the reason quoted back verbatim and one sentence naming what changed in this
batch relative to the declined one, by id, computed from the two batch lists
and never asked of a model. A proposal with no decline behind it renders byte
for byte as it did before.

It used to rebuild the proposal from live state and refuse when the id it
re-derived differed from the approved one. That is a real safety property —
"the batch on the page is not the batch the drain would move" — said the wrong
way round, and it made the drain fail on two ordinary events: a card entering
Intake between propose and drain (DRE-3337 was filed five minutes after
proposal `f673bfefa340` was read), and the model answering the same census
slightly differently, which a 260-card judgement does. Each failure cost
another ~$6 model call, another eight minutes and another CEO approval, and
threw away an approval for a reason that had nothing to do with the batch. The
property is kept where it belongs: the drain reads the list the CEO saw. A card
on it that has moved since is reported as `already gone`, with the lane it is
in now, and the rest of the agreement still moves (DRE-4733) — it used to
refuse the whole batch, and a card already Done cannot be moved either way.

The cadence is three decisions, in order. D5 (DRE-2683, approved 2026-08-23):
**on demand, until the groomer's judgement has been audited.** The amendment
(DRE-3337, green-lit 2026-09-08): the drain may also be fired by the CEO's
Approve on the console, as a `groom-drain` `repository_dispatch` that reaches
`drain` and nothing else. The morning proposal (DRE-3586's signed answer,
2026-09-21, absorbed by DRE-4677): a `schedule` in `self-groomer.yml` runs
`propose` — and only `propose` — at 06:00 PT, behind a gate job that reads the
PT clock and the standing card (`groom_schedule_gate.py`, DRE-4688), so the
proposal is on the card before the 06:30 briefing. D5's stated cost — on demand
means it runs when someone remembers — no longer applies to the proposal; the
drain still waits for the CEO's Approve, and a proposal moves nothing.

CLI:

    python3 scripts/groomer.py census  [--lane Intake]
    python3 scripts/groomer.py propose [--lane Intake] [--capacity 20]
                                       [--batch-cycles 1] [--priority portico]
                                       [--window-days 14] [--no-judgement]
                                       [--out proposal.json]
                                       [--post DRE-N | --card DRE-N]
                                       [--keep-answer judgement-answer.txt]
                                       [--hold-repo atlas] [--no-verify]
    python3 scripts/groomer.py post    --card DRE-N --proposal proposal.json
                                       [--dry-run]
    python3 scripts/groomer.py drain   --card DRE-N [--lane Intake]

`propose --card DRE-N` reads the card's thread exactly as `--post DRE-N` does
and posts nothing; `post` posts a record read from a file (DRE-4971). The run
is compute, verify, then post — the verify matrix (`groom_verify_agent.py`)
runs between the two, in its own jobs, and writes its verdicts onto the record
`post` reads. `--post` keeps its meaning, thread read plus post, and naming
both is refused.

`--keep-answer` writes the ranked read's raw answer — every piece of a
continued one, joined — beside the proposal, for the run artifact (DRE-3331).
The first run that ever answered kept nothing, and the answer had to be bought
again before anyone could see that 204 of its 260 lines had been read off the
wrong field. Written only when a call answered; the artifact step ignores
absence. It is model output over card text: an artifact, never a comment.

`drain` takes no shaping flags beyond the lane: the batch it moves is READ off
the approved proposal record, so there is nothing left for a flag to shape.
It makes no model call — a drain is a move, not a judgement.

## The ranked read (DRE-3150)

Everything above is the RULES, and they are all this module had. `propose` now
also makes ONE bounded model call — the whole population as a census, against a
context pack of what is already in flight (`groom_context.py`), read once
through `groom_judgement.py` — and since DRE-4725 the read decides neither
the batch's membership nor its order.

**The rules' order is the order.** The batch is the newest cards by the rules
above, `capacity` at a time; the model's `now` set no longer fills it, its
`now` order no longer reorders it, and a `not-now` no longer takes a card out.
What the read still does is per card: a card the answer omits or garbles is
`unranked` and comes OUT of the batch, and the next card in order takes its
slot — the proposed cards and the unranked ones are disjoint, asserted where
the proposal is written (DRE-3544); a card the read calls `likely-done` goes on
the Cancel list wherever it stands (DRE-7973), with its evidence as the
reason beside the regex's `superseded by DRE-N`; and every card carries the
read's reason. Every reason passes
`planning_escalation.refusal` before it is written, because the CEO reads
outcomes and never code.

`--no-judgement` makes no call at all and is today's groomer byte-for-byte, so
the audit card can run the two readings over one population.

## The check before posting, and the CEO's earlier answers (DRE-4966)

Before the proposal is posted, `verify_proposal` hands it to
`groom_verify.check`: every card on both lists, up to ten behind them and,
swept since DRE-7973, every other card on offer, is read against its own
comments, merged pull requests and other cards that name it. A card already
done or superseded goes to the Cancel list with that evidence wherever it
stood, and a Planning card's slot goes to the next card; a Cancel whose
replacement is not
Done, a merged PR, or approved and in flight goes back to the Planning list
with the reason. No model call, and the id is computed after, so an approval
covers the checked lists. A source it could not read is said on the page as
unread, never as clean. `--no-verify` posts without it.

`propose --post` also reads the CEO's per-card answers on EVERY earlier
proposal on the standing card (`standing_decisions`): `groom-excluded` is Don't
do — the card is not offered again until `groom-added` brings it back — and
`groom-held` is Hold — the drain holds it back exactly as an exclusion, and a
later proposal may offer it again, ranked after every card never held. Since
DRE-7826 a hold until a card or a date keeps the card off every proposal until
that card is Done or that Pacific date has come, and a `move to Cancel` puts it
on the next Cancel list (`read_memory`, `docs/groomer.md`'s *The memory*).
A per-card marker is read for the first card its line names, the rest of the
line its reason, dash or no dash; one whose line names no card is listed on
the next proposal and in the drain's record under `## Decisions I could not
read`, never dropped (DRE-6642).
"""

from __future__ import annotations

import argparse
import hashlib
import heapq
import itertools
import json
import os
import re
import signal
import sys
import threading
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import blocker_prose  # noqa: E402 — ONE anchored blocker-prose grammar (DRE-2922)
import bug_level  # noqa: E402 — ONE reader of a bug's confirmed level (DRE-9962)
import bureau_read  # noqa: E402 — the console's record of groom decisions (DRE-7821)
import console_receipt  # noqa: E402 — ONE reader of a console-signed decision (DRE-3754)
import dead_run  # noqa: E402 — ONE Pacific clock for a time a person reads
import door_reads  # noqa: E402 — the card reads the door answers whole (DRE-9313)
import groom_context  # noqa: E402 — the context pack (DRE-3150)
import groom_judgement  # noqa: E402 — the one ranked read (DRE-3150)
import groom_memory  # noqa: E402 — the newest decision per card (DRE-7822)
import groom_priority  # noqa: E402 — a stale Urgent or High ranks as Medium (DRE-5307)
import groom_sandbox  # noqa: E402 — the sandbox groom proposal's card and scope (DRE-8782)
import groom_verify  # noqa: E402 — the check before posting (DRE-4966)
import intake_controls  # noqa: E402 — ONE reading of the operator's Intake switch
import linear_ops  # noqa: E402
from linear_ops import join_parts, parts_missing  # noqa: E402 — pure, whatever Linear a caller hands in (DRE-13232)
import planning_classify  # noqa: E402 — the model receipt, one definition
import planning_escalation  # noqa: E402 — the plain-English write guard
import sanitize_untrusted  # noqa: E402 — ONE defang prefix for untrusted text

# Every command of this CLI may read the model home (DRE-6940): `_build` runs
# `groom_judgement`, which picks its model off the planner's ladder.
READS_MODEL_HOME = ("*",)

# --------------------------------------------------------------------------- #
# vocabulary                                                                   #
# --------------------------------------------------------------------------- #

# The three answers the groomer is allowed to give. Held here, in one place, so
# "later" cannot quietly collapse into "no": the moment those are the same
# answer, Intake is a pass/fail funnel again.
OUTCOMES = {
    "now": (
        "In the approved batch. Carries a cycle and a position in it, and it "
        "is the only outcome that moves a card."
    ),
    "not-now": (
        "Wanted, and deliberately not this batch. The batch is full, and it "
        "names the cycle it is reconsidered in — this is 'later', and it is "
        "not 'no'."
    ),
    "dead": (
        "Proposed for cancellation, on the Cancel list beside the batch. Names "
        "the card or merged PR that superseded it in a one-line reason; the "
        "drain cancels it once the CEO agrees, with the reason on the card."
    ),
}

# Where a dead RECOMMENDATION came from (DRE-3150). Two readers now propose
# one, and a recommendation the operator cannot attribute is one they have to
# re-derive: the description's own `Superseded by:` line, which a person wrote,
# and the ranked read, which a model wrote. Both land in the same list; only
# the first ever carries a `superseded_by` target.
DEAD_FROM_LINE = "superseded-line"
DEAD_FROM_JUDGEMENT = "judgement"
# …and a third, which reads rather than judges (DRE-4966): the check before
# posting found the card's own comments, a merged pull request or another card
# saying it is done or superseded. Its reason is that evidence.
DEAD_FROM_CHECK = "check"
# …and a fourth, which judges nothing (DRE-7826): a person already moved the
# card to Cancel on an earlier proposal, and the console recorded it. Its
# reason is that decision. `groom_verify.RECORDED_CANCEL_SOURCE` is the same
# string, written out because that module cannot import this one.
DEAD_FROM_RECORD = "console-record"

# The one sentence a reason the plain-English guard refused is replaced with.
# Written once, here, because the presentation card (DRE-3152) and the console
# cards render this exact string.
WITHHELD_REASON = groom_judgement.WITHHELD_REASON

# The heading the labelled reasons live under (DRE-3764). Written once and
# exported, because the console's reader finds the section by it — the same
# render-and-read-back contract `_BATCH_HEADING` carries for the table.
BATCH_REASONS_HEADING = "## Why each card is in the batch"

# The Cancel list's heading and header row (DRE-4727). Not ours to choose: the
# console's reader of the proposal comment (DRE-4682 in agent-bureau) is
# written against exactly these strings, and so is the drain that cancels an
# agreed card (DRE-4733). Exported so the console's mirroring tests can read
# them off the pipeline checkout. The section ends at the next `## ` heading,
# and it is ABSENT when nothing is proposed for cancellation — that absence is
# how the reader knows there is none.
CANCEL_HEADING = "## Cancel, with reasons"
CANCEL_COLUMNS = "| # | Card | Pri | Repo | Epic | Title | Reason |"

# The readiness rules' list (DRE-6665): cards that take no slot this morning,
# each with the rule, the reason and the condition that brings it back. After
# the Cancel list and before "Verified against main"; ABSENT on a morning with
# none, so such a page renders byte for byte as before. The proof card reads
# the Rule cell off the parsed record (`parse_proposal_comment`'s `not_ready`).
NOT_READY = "not-ready"
NOT_READY_HEADING = "## Not ready — and what would make it ready"
NOT_READY_COLUMNS = ("| # | Card | Rule | Repo | Epic | Title | Reason | "
                     "Ready when |")

# The verify step's list (DRE-6666): Planning cards the agent answered
# `partly-solved`, whose text no longer matches the code, so each is rewritten
# before it is planned. After the Cancel list and before the Not ready list;
# ABSENT on a morning with none, so such a page renders byte for byte as
# before. `parse_proposal_comment` reads the first two cells back as
# `rewrite`.
REWRITE = "rewrite"
REWRITE_HEADING = "## Rewrite first"
REWRITE_COLUMNS = "| # | Card | Pri | Repo | Epic | Title | What remains |"

# What the verify matrix found and spent (DRE-4971), after the Cancel table.
# Both strings are shared with the cards that write the record and wire the
# workflow, so they are written once. ABSENT when the record carries no
# `verify` block, so a run without the matrix renders as it always did.
VERIFIED_HEADING = "## Verified against main"
#: What `post` prints, last, on a morning the verify step withheld (DRE-5317):
#: this, then `proposal["verify"]["not_posted_why"]`.
NOT_POSTED = "groomer: not posted — "
VERIFY_COST_LINE = "Verify step: {cards} cards, {cost}, {clock} wall clock"

# The lane the drain writes the Planning list into: Intake's exit is a
# classification, and Planning is what produces one (DRE-2719).
DRAIN_TO = "Planning"

# The lane the drain writes an agreed Cancel row into (DRE-4733). `Canceled`
# and never `Done`: nothing was delivered, and `Canceled` clears the card
# without claiming it was. A module constant, and named at its ONE call site,
# because `ready_lane_writers.py` attributes a write by reading constants and
# parameter defaults — never a local.
CANCEL_TO = "Canceled"

# THE DRAIN'S PACE (DRE-10530). Each card the drain moves into Planning
# dispatches that card's plan run within seconds, and on 2026-12-13 a 14-card
# drain started 14 plan runs within ten seconds — every one-off critic in that
# burst (10 of 10) was refused by the model before it read a word. So the
# drain moves at most `at_once` cards, waits `gap_seconds`, then moves the
# next group, and its waiting never adds up to more than `max_wait_seconds`.
# The three numbers are read from this file, beside `scripts/` in the
# pipeline's own checkout and never off the working directory: a product
# repository runs the drain as `.bureau-pipeline/scripts/groomer.py` from its
# own checkout, where a cwd-relative path would be missing on every drain.
DRAIN_PACING_CONFIG = (Path(__file__).resolve().parent.parent / "config"
                       / "drain-pacing.json")
# The pace an unreadable or invalid file drains at: the shipped file's own
# values, never a slower pace.
DRAIN_PACE_FALLBACK = (3, 90, 1200)
# No accepted `max_wait_seconds`, the fallback's included, is above this —
# thirty minutes, which leaves the drain at least fifteen of the groom job's
# 45 for its reads and writes.
DRAIN_WAIT_CEILING_SECONDS = 1800
# The one line the drain prints before its first move, naming the pace it
# used (`config/proof-reach.json` declares it, so a proof run may quote it).
DRAIN_PACE_TAG = "drain-pace:"
# The drain's wait, looked up when the drain runs, so a test patches it the
# way `mid_epic._sleep` is patched (tests/conftest.py).
_sleep = time.sleep

# Terminal lanes the drain refuses outright. It cancels only what the CEO
# agreed, from the Cancel table, and it never closes a card: `Done` is what a
# merge says, and `Duplicate` is a judgement about two cards nobody asked it to
# make. Stated as data so the refusal is testable rather than implied by the
# absence of code.
NEVER_WRITES = ("Duplicate", "Done")

#: The lanes a card is finished in. A child in one of them is not open
#: (DRE-5306): an epic whose children are all here is a finished container,
#: judged like any card, and one with an open child is a live one.
CLOSED_STATES = ("Done", "Canceled", "Duplicate")


def open_children(card: dict) -> int:
    """How many of `card["children"]["nodes"]` are not in `CLOSED_STATES` —
    0 for a card with no `children` key. The one count of an epic's open
    children: the verify agent's exclusion (DRE-5306) and the cancel guard
    (DRE-5309) both read it."""
    nodes = ((card or {}).get("children") or {}).get("nodes") or []
    return sum(1 for node in nodes
               if ((node or {}).get("state") or {}).get("name")
               not in CLOSED_STATES)


def cancel_refusal(row: dict) -> str | None:
    """Why `row` may not go on the Cancel list, or None when it may (DRE-5309).

    One rule, read off the row's `open_children` count: an epic with an open
    child is a live one, whatever a `Superseded by:` line, the ranked read,
    the check or the verify agent says about its own text. DRE-4633 was put
    on the Cancel list on 2026-09-29 while its children were being built.
    Every writer of a Cancel row asks this, so none of them can skip it."""
    n = int(row.get("open_children") or 0)
    if n <= 0:
        return None
    return (f"{row['identifier']} is an epic with {n} open "
            f"{'child' if n == 1 else 'children'}")


def child_count(card: dict) -> int:
    """How many child nodes `card` has, in any state — 0 for a card with no
    `children` key (DRE-7241). Beside `open_children`, because a finished
    epic is still an epic: the three writers that cannot say whose work they
    point at may not cancel one (`cancel_proof_refusal`)."""
    return len(((card or {}).get("children") or {}).get("nodes") or [])


# The proof a Cancel row carries (DRE-7241): where each groomer writer's one
# item says it came from, and the two refusals `cancel_proof_refusal` gives.
# The verify agent's items are its verdict's own, so it has no entry here.
PROOF_FROM_LINE = "the card's Superseded by line"
PROOF_FROM_CHECK = "the deterministic check"
PROOF_FROM_JUDGEMENT = "the ranked read"
PROOF_FROM_RECORD = "the console's record"
NO_CANCEL_PROOF = "no proof on the row"
EPIC_CANCEL_REFUSED = "an epic is canceled only on the verify agent's check"
#: The writers whose evidence cannot say who did the work: a `Superseded
#: by:` line may name a child, and neither the check's reason nor the ranked
#: read's pointer says whose pull request it was. `DEAD_FROM_RECORD` is not
#: one: a person's Move to Cancel says whose call it is (DRE-7826).
UNATTRIBUTED_SOURCES = (DEAD_FROM_LINE, DEAD_FROM_CHECK, DEAD_FROM_JUDGEMENT)


def cancel_proof_refusal(row: dict) -> str | None:
    """Why `row` may not go on the Cancel list for its proof, or None when it
    may (DRE-7241). Beside `cancel_refusal`, and asked by every writer of a
    Cancel row after it, so none of them can skip it.

    No proof, no Cancel: a row whose `proof` holds no item with something in
    it is refused with `NO_CANCEL_PROOF` — 3 of 10 Cancel rows over 13
    mornings were wrong, and a reason that shows nothing cannot be checked.
    And an epic is canceled only on the verify agent's check: a row from
    `UNATTRIBUTED_SOURCES` whose card has any child, in any state, is refused
    with `EPIC_CANCEL_REFUSED`."""
    shown = [item for item in row.get("proof") or []
             if isinstance(item, dict)
             and " ".join(str(item.get("quote") or item.get("fact")
                              or "").split())]
    if not shown:
        return NO_CANCEL_PROOF
    if (row.get("source") in UNATTRIBUTED_SOURCES
            and int(row.get("children") or 0) > 0):
        return EPIC_CANCEL_REFUSED
    return None

MARK = "🧺"
PROPOSAL_TAG = "groom-proposal"

# --- the CEO's decision vocabulary (DRE-3370) -------------------------------
# One marker was a yes/no question, and a batch is not one. The CEO reading a
# twenty-card proposal wants to say *yes, except these two* and *yes, and this
# one as well*, and the only way to say either used to be to re-run the
# groomer, spend another ranked read (~$6, ~8 minutes) and ask for a second
# approval of a batch that was right apart from two rows.
#
# All four are read the SAME way — anchored at the start of the comment, emoji
# optional, id `[0-9a-f]{6,}` (`decision_match`) — and all four are honoured
# only when their author is not the pipeline's own Linear identity. That last
# clause is the whole gate (DRE-2721): a marker the proposer can write is a
# credential the proposer can mint, so it decides nothing — approval included,
# which is why the self-approval refusal is unchanged by any of this.
APPROVAL_TAG = "groom-approved"
DECLINE_TAG = "groom-declined"       # `<id> — <reason>`; the reason is required
EXCLUDE_TAG = "groom-excluded"       # `<id> DRE-N[ — <reason>]`, per card
ADD_TAG = "groom-added"              # `<id> DRE-N[ — <reason>]`, per card
# Hold and Don't do are two answers (the CEO's answer on DRE-4966, 2026-09-26
# 09:54 PT): "Hold means ask me again in a later cycle… Don't do means never
# propose it again." `groom-excluded` is Don't do — no later proposal offers
# the card until `groom-added` brings it back. `groom-held` is Hold — the drain
# leaves the card in Intake exactly as it does an excluded one, and a later
# proposal may offer it again, ranked behind every card that was never held —
# or, held `until DRE-M` or `until YYYY-MM-DD`, not before that card is Done or
# that date has come (DRE-7826). The console writes it (DRE-4979/DRE-4980);
# the string is a contract with the console, character for character.
HOLD_TAG = "groom-held"              # `<id> DRE-N[ — <reason>]`, per card
# The CEO's acceptance of a Rewrite first draft (DRE-6667): the drain writes
# the draft the pipeline posted on card DRE-N as its body and moves it to
# Planning. The console has no control for it, so it is typed by hand on the
# standing card, exactly as `groom-added` and `groom-excluded` can be.
REWRITE_ACCEPT_TAG = "groom-rewrite-accepted"   # `<id> DRE-N`, per card
DECISION_TAGS = (APPROVAL_TAG, DECLINE_TAG, EXCLUDE_TAG, ADD_TAG, HOLD_TAG,
                 REWRITE_ACCEPT_TAG)
# The per-card markers, and the ones that keep a card out of the drain.
PER_CARD_TAGS = (EXCLUDE_TAG, ADD_TAG, HOLD_TAG, REWRITE_ACCEPT_TAG)
HELD_BACK_TAGS = (EXCLUDE_TAG, HOLD_TAG)
# Where a per-card marker naming no card is quoted, on the next proposal and in
# the drain's record (DRE-6642) — said, never dropped.
UNREADABLE_HEADING = "## Decisions I could not read"
# Each per-card marker as `groom_memory`'s marker kind (DRE-7824).
MEMORY_KINDS = {EXCLUDE_TAG: "excluded", HOLD_TAG: "held", ADD_TAG: "added",
                REWRITE_ACCEPT_TAG: "rewrite-accepted"}
# The groomer's memory, said once per `propose` run on stderr, in the Groom
# step's log (DRE-7824): which source it read, how many decisions came from
# each, and every standing card it read. `config/proof-reach.json` names it,
# so the proof run may read it.
MEMORY_TAG = "groom-memory:"
# The opening of the page's line on a morning the door could not be read.
DOOR_UNREAD = ("The console's record of your decisions could not be read this "
               "morning")
PUT_BACK_LINE = "Put back on offer by you:"
REWRITTEN_BACK_LINE = "Back on offer because you accepted its rewrite:"
# A hold whose condition is met (DRE-7826), and the word for a hold card whose
# state could not be read this morning.
BACK_ON_OFFER_LINE = "Back on offer — the hold you set is met:"
STATE_NOT_READ = "state not read"
# The console's three controls, beside the markers each writes (DRE-7826) —
# the last sentence of the page's `To say more than yes` paragraph.
CONSOLE_CONTROLS = (
    f"On the console, **Not doing** writes `{EXCLUDE_TAG}` (don't do); "
    f"**Move to Cancel** writes `{EXCLUDE_TAG}` with `— "
    f"{groom_memory.CANCEL_TAIL}` and puts the card on the next proposal's "
    f"Cancel list; **Hold until** writes `{HOLD_TAG}` with `— until DRE-M` "
    f"or `— until YYYY-MM-DD` and keeps the card off every proposal until "
    f"that card is Done or that date (Pacific) has come.")
# The time a marker takes when no comment at or before it in the thread
# carried one — the oldest there is, so a stamped decision always outranks it.
NO_STAMP = "1970-01-01T00:00:00Z"

# --- the CEO's repo switch (DRE-3403) ---------------------------------------
# Beside the decision markers, and deliberately NOT one of them: these are not
# about a batch. The CEO said three times that the Bureau repos — agent-bureau
# and bureau-pipeline — are the only ones proposed until the groomer is solid,
# and atlas cards were proposed anyway, approved as part of a batch, drained,
# and one was mid-planning before it was pulled back by hand (CEO decision,
# 2026-09-08). Saying "not that repo" three times and having it happen anyway
# is a missing switch, not a communication problem.
#
# So a repo the CEO switches off is left out of every proposal until it is
# switched back on. The marker names a SLUG and no proposal id, because a hold
# outlives the proposal it was written on — that is the whole point of a
# switch — and the newest marker per slug wins, so `groom-release-repo` is not
# a second mechanism but the same switch the other way up.
#
# Read the way every other marker is read (anchored at the start of the
# comment, emoji optional) and honoured only when the author is not the
# pipeline's own Linear identity. That gate matters most in the RELEASE
# direction: a proposer that could switch a repo back on could undo the CEO's
# own answer and propose the cards anyway.
#
# DISTINCT from the per-repo work-in-progress cap, which stops BUILDS after
# classification. This stops the cards being proposed at all.
REPO_HOLD_TAG = "groom-hold-repo"
REPO_RELEASE_TAG = "groom-release-repo"
REPO_TAGS = (REPO_HOLD_TAG, REPO_RELEASE_TAG)

# The drain's OWN records — written by the drain, never by a person, and read
# by the console and by the next drain.
#
# `groom-drained` is what the drain wrote down afterwards (DRE-3326, landed by
# DRE-3338): a batch that moved and left no per-card record is a batch nobody
# can undo, and the operator is left diffing lanes to work out which cards this
# drain took. It is also the thing that makes a second dispatch a no-op: a
# record standing on the card refuses the next drain outright.
#
# `groom-drain-refused` is the other half. A drain that refuses a batch and
# says so only in a workflow log is a stall with an alibi, so every refusal the
# drain reaches after reading the card is written onto it, in one line, with
# the reason.
DRAINED_TAG = "groom-drained"
DRAIN_REFUSED_TAG = "groom-drain-refused"

# The note on a card the drain cancels (DRE-4733): `🧺 groom-cancelled:
# <proposal id> — <reason>`, one line, written on the card itself BEFORE its
# lane changes. The reason is the Cancel row's own, which is the line the CEO
# agreed to, so the card carries why it was closed and which batch closed it.
CANCELLED_TAG = "groom-cancelled"

# The note on a card moved into Planning (DRE-3326), the same discipline as the
# cancel note: `🧺 groom-moved: <proposal id> — <verdict> · Intake → Planning ·
# by <writer> · record on <batch card>`, one line, written on the card itself
# BEFORE its lane changes, by the drain. (Until DRE-8619 the sweep's release of
# the groom queue wrote it too; the queue is gone.)
# The batch-card records say which cards a batch took; this says, on each card,
# which batch took it — so reversing a batch is a search for
# `groom-moved: <id>` across the board, not a walk of a table on another card.
MOVED_TAG = "groom-moved"

# The drafted rewrite of a Rewrite first card's body (DRE-6666), on the card
# itself: `🧺 groom-rewrite-draft: <proposal id> body=<digest>`, a blank line,
# then the draft. The digest is `body_digest` of the description the draft
# was written against, so one draft stands per body, not one per morning.
# Written by `post` alone (`rewrite_draft_comment`); a draft counts as
# standing only when the pipeline's own identity wrote it.
REWRITE_DRAFT_TAG = "groom-rewrite-draft"

# The note on a card whose accepted draft the drain wrote (DRE-6667):
# `🧺 groom-rewritten: <proposal id> from draft <draft's proposal id>`, then
# the body the card carried before, verbatim under `## Body before the
# rewrite`. Written on the card itself BEFORE its description changes, so a
# rewritten body never stands without the one it replaced on record.
REWRITTEN_TAG = "groom-rewritten"

# Every marker this module writes or reads, in one tuple — the set a decline's
# reason is defanged against (DRE-3373). A reason is CEO-written free text that
# `propose` renders back into a Linear comment, and a Linear comment is exactly
# where all of these are read from.
ALL_MARKERS = (PROPOSAL_TAG, *DECISION_TAGS, *REPO_TAGS, DRAINED_TAG,
               DRAIN_REFUSED_TAG, CANCELLED_TAG, MOVED_TAG, REWRITE_DRAFT_TAG,
               REWRITTEN_TAG, console_receipt.TAG)

# The answering paragraph's opener (DRE-3373). A constant because the console
# finds the answer by this string, so a rename here is a rename there.
ANSWER_OPENER = "**Answering your decline of"

# The seven outcomes a card can carry in the drain's record. Data, so the render
# and the console mirror one list rather than two spellings of it. `already
# gone` is a card that left the lane after the proposal (DRE-4733): a ROW, and
# never a clause on the summary line the console parses. `rewritten` is a
# Rewrite first card whose accepted draft the drain wrote as its body and
# moved to Planning (DRE-6667).
DRAIN_OUTCOMES = ("moved", "held back", "added", "cancelled", "refused",
                  "already gone", "rewritten")

# The id a refusal names when the run could not read one at all — no approval,
# and no proposal comment on the card either. Deliberately NOT id-shaped
# (`[0-9a-f]{6,}`), so a reader matching ids cannot mistake it for a batch that
# exists.
NO_BATCH_ID = "no-batch"

# Said in the proposal AND in docs/groomer.md, from one string, because
# somebody will otherwise read cycle assignment as a return to sprint planning.
CYCLE_IS_NOT_SPRINT_PLANNING = (
    "Assigning cards to cycles is not a return to sprint planning. The cycle is "
    "the OKR heartbeat — a reporting rhythm, not a capacity commitment — and it "
    "still reports what moved. What the groomer needs from it is a native "
    "container for an ORDER, which Linear already has and nobody has to build."
)

# Portico is the business priority, and since DRE-3096 that is a TIE-BREAK and
# not the master key: it separates cards of equal priority created on the same
# day, and nothing else. As the first element of the sort key it put months-old
# Portico work at the head of a 200-card Intake and made a card raised Urgent
# this morning wait its turn.
REPO_PRIORITY = ("portico",)
DEFAULT_CAPACITY = 20
DEFAULT_CYCLE_DAYS = 14
NO_REPO = "(no repo label)"

# The default of `--window-days`, which since DRE-4725 excludes and orders
# nothing. It was how far back the batch reached (CEO decision, 2026-09-04:
# "14 days, creation date"); the CEO's decision on DRE-4669 (2026-09-23)
# replaced it with nothing hidden, and his decision of 2026-09-26 (DRE-4965)
# kept nothing hidden and ordered the whole pile newest first. Still accepted
# by `propose` and the CLI, and still written into the proposal as
# `window_days`, so every caller that passes it keeps running.
WINDOW_DAYS = 14

# Linear's own priority numbers. Only these two are lanes: Medium (3) and Low
# (4) are ordinary cards, and reading them as bands would make "High" mean
# nothing again.
URGENT = 1
HIGH = 2

# The bands, in the order they are applied. A unit's band is the whole of its
# rank's first element, so a band is never mixed with another one — the newest
# card in the pile cannot outrank Urgent however new it is. Everything that is
# neither Urgent nor High is ONE band, worked newest first (DRE-4965).
BAND_URGENT = 0
BAND_HIGH = 1
BAND_OLDER = 2
BAND_LABELS = {BAND_URGENT: "Urgent", BAND_HIGH: "High"}

# A bug's level (DRE-9970). Every parentless Bug card at a confirmed P3, P4 or
# P5 in one repo is ONE unit, keyed `bugs:<repo>` with `<repo>` as `repo_of`
# returns it, and a Bug card with no confirmed level waits off the Planning
# list for the triage pass, which rates it within 15 minutes. The levels are
# read from each Bug card's comment window, `linear_ops.COMMENT_WINDOW`
# comments deep — the window `door_reads.cards` serves by default.
BUG_UNIT_PREFIX = "bugs:"
BUG_LEVEL_WAITING = "waiting for its bug level"
#: What a held card's row says first: the CEO's Hold on an earlier proposal.
HELD_BEFORE_WORDS = "held on an earlier proposal"

# The epic states that put a card's work in flight for the order (DRE-6664,
# the CEO's decision of 2026-10-10 on DRE-6643): inside a band, a unit serving
# an epic in one of these goes ahead of the rest. Exactly In Progress — an
# approved epic being built — and held here once.
IN_FLIGHT_EPIC_STATES_FOR_ORDER = ("In Progress",)

# A path cited by more than this many cards is REFERENCE, not ownership: a
# branch-rule banner naming `.github/workflows/linear-sync.yml` sits on nineteen
# live cards and none of them edits it, and treating that as a collision
# serialises the whole batch on a boilerplate line.
#
# Tuned against the live population on 2026-08-29, and deliberately loose. At 5
# it discarded `responses_lib.ts` (8 cards) — a file the Forms review named as a
# REAL collision — so a tight threshold buys a shorter report by hiding the
# findings this exists to make. A false collision costs one ordering constraint;
# a missed one costs a merge conflict.
BOILERPLATE_THRESHOLD = 12


# The operator's switch on the whole lane (DRE-3035), read once at import, and
# since DRE-4141 this is its one reader. The drain and the sweep's age-out were
# the two things that moved a card out of Intake; the age-out is gone — no card
# leaves that lane for being old — so the drain is the exit and this switch is
# what holds it. `propose` is untouched: it writes nothing but a comment, and a
# held pen still wants a batch prepared for the day it opens.
INTAKE_HOLD = intake_controls.hold()


class DrainRefused(RuntimeError):
    """Every refusal the drain reaches AFTER it has read the proposal card.

    Each one carries the batch it is about, because each one is WRITTEN DOWN:
    the drain posts `🧺 groom-drain-refused: <id> — <reason>` before it
    re-raises, so a refusal is on the card the CEO approved on rather than in a
    workflow log nobody opens (DRE-3370). `batch` falls back to NO_BATCH_ID
    when the run could not read an id at all.
    """

    def __init__(self, message: str, *, batch: str | None = None):
        super().__init__(message)
        self.batch = batch or NO_BATCH_ID


class IntakeHeld(DrainRefused):
    """`INTAKE_HOLD` is set, so nothing leaves Intake. Raised BEFORE any write
    and ahead of the approval's own verdict: an operator who closed the pen has
    said "not this week" about every batch, including one approved last week."""


class NotApproved(DrainRefused):
    """The batch has no CEO approval — none was written, the only one was
    written by the pipeline itself, or the newest decision on the card is a
    DECLINE. Raised BEFORE any write: a gate that refuses after moving three
    cards is not a gate."""


class NoProposalRecord(DrainRefused):
    """The approval names a proposal id the card carries no proposal for, so
    there is no list to move (DRE-3338). Raised BEFORE any write: the drain
    moves a written-down batch and never a reconstructed one."""


class AlreadyDrained(DrainRefused):
    """A `groom-drained` record for this batch already stands on the card, so
    this dispatch is the second one and it moves nothing (DRE-3370). The record
    the first drain wrote is the receipt; re-executing an order that has
    already been executed moves cards nobody approved twice."""


class CycleRefused(DrainRefused, ValueError):
    """The record's cycle cannot be honoured: it names none, it spans several
    with no way to say which card is in which, or Linear carries no open cycle
    with that number. A ValueError as well, because it was one before DRE-3370
    made every refusal a written record and callers still catch it that way."""


class DrainInterrupted(DrainRefused):
    """The drain was stopped partway through its moves into Planning (DRE-10530):
    a KeyboardInterrupt, or SIGINT or SIGTERM, which `drain` turns into one,
    inside the move loop or one of its waits. Written onto the card as every
    refusal is, naming how many cards moved, the one that may have, and every
    card still in the lane. No drained record is written, so a drain of the
    same approval again moves only the cards still in the lane."""


class ProposalContradiction(RuntimeError):
    """The proposal both proposes a card and says the read could not place it
    (DRE-3544).

    Raised at write time, never repaired: the two lists are made disjoint where
    the batch is built, so an overlap here is a defect upstream of the page and
    the proposal it would write is one a drain must not be allowed to move.
    Failing the run costs a groom pass; posting it puts a card the model
    declined in front of the CEO as work, with "could not rank — needs a
    person" printed as the reason it is being proposed."""


class WillNotClose(RuntimeError):
    """The drain was pointed at a lane it never writes the Planning list into:
    one in `NEVER_WRITES` — it never closes a card — or `CANCEL_TO`, which it
    writes only for an agreed row of the Cancel table (DRE-4733).

    The ONE refusal that writes nothing: it is a bad invocation, caught before
    the card has been read, so there is no batch for a record to name."""


class SandboxNeverDrained(ValueError):
    """The drain was pointed at the sandbox groom card (DRE-8782). Nobody
    drains a sandbox proposal: it exists for the groomer's memory proofs to
    press on, and its batch never moves. Like `WillNotClose`, caught before
    the card is read, so it reads and writes nothing."""


# --------------------------------------------------------------------------- #
# reading the population                                                       #
# --------------------------------------------------------------------------- #

# The lane travels as a VARIABLE, never interpolated into the query text, and
# the query declares $after / selects pageInfo because `gql_paged` refuses one
# that cannot paginate.
#
# `children` is how the cancel guard knows a card is a live epic (DRE-5309):
# its children are rarely in the same lane, so the population cannot say. The
# nested selection multiplies what one page costs Linear, so a page is 50
# cards rather than 100 — `gql_paged` follows the cursor either way.
#
# The parent's state and both relation lists are how the order knows a card
# serves an epic In Progress (DRE-6664, `serves_in_flight`), and the readiness
# rules read the same fields as written (DRE-6665), and a child's title is how
# the roll-up rule knows a child is an epic. They widen every row again, so a page
# is 25. Measured on 2026-10-10 against the live Intake lane with the build
# run's key: X-Complexity 239 per page of this query, and 239 at 10 and 50
# rows too, against Linear's stated per-request limit of 10,000 — under half
# of it, so the page was not halved again.
POPULATION_PAGE = 25
POPULATION_QUERY = """query($lane: String!, $after: String) {
  issues(first: %d, after: $after, filter: {state: {name: {eq: $lane}}}) {
    nodes {
      identifier title description createdAt priority
      state { name }
      labels { nodes { name } }
      parent { identifier title state { name } }
      project { name }
      cycle { number }
      relations(first: 20) { nodes {
        type relatedIssue { identifier state { name } archivedAt
                            parent { identifier state { name } } }
      } }
      inverseRelations(first: 20) { nodes {
        type issue { identifier state { name } archivedAt
                     parent { identifier state { name } } }
      } }
      children(first: 50) { nodes { identifier title state { name } } }
    }
    pageInfo { hasNextPage endCursor }
  }
}""" % POPULATION_PAGE

CYCLES_QUERY = """query {
  cycles(first: 50) { nodes { id number startsAt endsAt completedAt } }
}"""

SET_CYCLE = """mutation($id: String!, $input: IssueUpdateInput!) {
  issueUpdate(id: $id, input: $input) { success }
}"""


def read_population(lops, lane: str = "Intake") -> list[dict]:
    """Every card in `lane`, followed to exhaustion, `POPULATION_PAGE` at a
    time."""
    return lops.gql_paged(POPULATION_QUERY, {"lane": lane})


def read_cycles(lops, *, now: str | None = None) -> list[dict]:
    """The cycles a batch may be placed into: the ones that have not started.

    The running cycle is excluded on purpose — dropping a freshly approved batch
    into a cycle that is already half over reports work as belonging to a period
    it could not have been done in.
    """
    now = now or _now()
    out = []
    for node in (lops.gql(CYCLES_QUERY)["cycles"]["nodes"] or []):
        if node.get("completedAt") or (node.get("startsAt") or "") <= now:
            continue
        out.append({"number": node["number"], "id": node["id"],
                    "startsAt": node.get("startsAt"), "endsAt": node.get("endsAt")})
    return sorted(out, key=lambda c: c["number"])


def cycle_ids(lops) -> dict:
    """`{cycle number: id}` for every cycle Linear still carries.

    The DRAIN's reading of the cycles, and deliberately NOT `read_cycles`: that
    one excludes the running cycle because a PROPOSAL must not schedule work
    into a period already half over. A drain is not scheduling — it writes a
    cycle number the CEO already approved, days after the proposal was read,
    and by then the cycle it names has often opened. Filtering it out here
    would refuse every batch that took a weekend to approve.

    A completed cycle is still excluded: writing work into a period that is
    over reports it as having been done then, which is the same lie from the
    other end.
    """
    out = {}
    for node in (lops.gql(CYCLES_QUERY)["cycles"]["nodes"] or []):
        if node.get("completedAt"):
            continue
        try:
            out[int(node["number"])] = node["id"]
        except (KeyError, TypeError, ValueError):
            continue
    return out


def repo_of(card: dict) -> str:
    for label in ((card.get("labels") or {}).get("nodes") or []):
        name = label.get("name") or ""
        if name.startswith("repo:"):
            return name.split(":", 1)[1]
    return NO_REPO


def census(cards: list[dict]) -> dict:
    return dict(sorted(Counter(repo_of(c) for c in cards).items(),
                       key=lambda kv: (-kv[1], kv[0])))


# --------------------------------------------------------------------------- #
# a bug's level — confirmed, or none (DRE-9970)                                #
# --------------------------------------------------------------------------- #

def read_bug_levels(cards: list[dict], *, lops=linear_ops) -> dict:
    """Read the confirmed level of every Bug card in `cards` and mark it on
    the card (`mark_bug_levels`). Returns what `mark_bug_levels` returns.

    The population read carries no comments, so the Bug cards are read once
    more, together, for their comment windows: `door_reads.cards` at the
    board's own bound, `linear_ops.COMMENT_WINDOW` deep — off the read
    door, else `door_reads.linear_cards` over `lops`. `viewer` is `lops.viewer_id()`, the
    fleet user the groomer runs as, whose voice a receipt must be in. Nothing
    is read, and no viewer asked, when `cards` hold no Bug card.

    Every doubt reads as "no level": a viewer that cannot be read, a window
    read that fails, and a card the read did not return each leave the card
    unconfirmed, said on the run log, and an unconfirmed bug waits off the
    Planning list for the triage pass. The windows are handed to
    `bug_level` beside the card and never written onto it.
    """
    bugs = [c for c in cards if bug_level.is_bug(c)]
    if not bugs:
        return {"confirmed": {}, "waiting": []}
    ids = [c["identifier"] for c in bugs]
    try:
        viewer = lops.viewer_id()
    except Exception as e:  # noqa: BLE001 — no viewer, no receipt is the pipeline's
        print(f"groomer: who the groomer runs as could not be read — "
              f"{' '.join(str(e).split())}; every bug's level is unconfirmed "
              f"this run: {', '.join(ids)}", file=sys.stderr)
        viewer = None
    nodes, read = [], False
    try:
        nodes = door_reads.cards(ids, max_age=bureau_read.BOARD_MAX_AGE,
                                 comments=linear_ops.COMMENT_WINDOW,
                                 lops=lops)
        read = True
    except bureau_read.ReadUnknown as held:  # a skip: Linear is not asked
        bureau_read.note_skip("the groom's bug levels", held.reason)
        print(f"groomer: the bug levels of {', '.join(ids)} could not be read "
              f"— the read door says {held.reason}; each waits for its level",
              file=sys.stderr)
    except Exception as e:  # noqa: BLE001 — an unread level is no level
        print(f"groomer: the bug levels of {', '.join(ids)} could not be read "
              f"— {' '.join(str(e).split())}; each waits for its level",
              file=sys.stderr)
    found = {str(n.get("identifier") or "").upper(): n
             for n in nodes or [] if isinstance(n, dict)}
    windows = {}
    for identifier in ids:
        node = found.get(identifier.upper())
        windows[identifier] = None if node is None else node.get("comments")
    missing = [i for i in ids if read and i.upper() not in found]
    if missing:
        print(f"groomer: the read did not return {', '.join(missing)} — each "
              f"waits for its level", file=sys.stderr)
    result = mark_bug_levels(cards, viewer, windows)
    print(f"groomer: {_plural(len(bugs), 'bug')} read — "
          f"{len(result['confirmed'])} at a confirmed level, "
          f"{len(result['waiting'])} waiting for one", file=sys.stderr)
    return result


def mark_bug_levels(cards: list[dict], viewer: str | None,
                    windows: dict) -> dict:
    """Mark each Bug card in `cards` with its confirmed level, in place.

    `windows` is `{identifier: comment window}`, the window as Linear answers
    it; a card missing from it, or mapped to None, was read with no window and
    is unconfirmed. Only `bug_level.confirmed_level`,
    `bug_level.front_of_queue` and `bug_level.batched_by_groomer` are asked —
    never the label as it stands — so a label a filer added, or one typed by
    hand, places nothing. The mark is `card["bug_level"]`, `{"level",
    "front", "batched"}`, and a card that is not a Bug card gets none.

    Returns `{"confirmed": {identifier: level}, "waiting": [identifier]}`.
    """
    confirmed, waiting = {}, []
    for card in cards:
        if not bug_level.is_bug(card):
            continue
        read = {**card, "comments": (windows or {}).get(card["identifier"])}
        level = bug_level.confirmed_level(read, viewer)
        card["bug_level"] = {
            "level": level,
            "front": bug_level.front_of_queue(read, viewer),
            "batched": bug_level.batched_by_groomer(read, viewer),
        }
        if level:
            confirmed[card["identifier"]] = level
        else:
            waiting.append(card["identifier"])
    return {"confirmed": confirmed,
            "waiting": sorted(waiting, key=_card_sort_key)}


def _bug_mark(card: dict) -> dict:
    """The card's `mark_bug_levels` mark — `{}` for a Bug card never marked,
    which reads as no level."""
    if not bug_level.is_bug(card):
        return {}
    return card.get("bug_level") or {}


def _parents(cards: list[dict]) -> set:
    """The identifiers `cards` name as a parent."""
    return {(c.get("parent") or {}).get("identifier") for c in cards}


def _bug_unit_kind(card: dict, parents: set) -> bool:
    """Is this the kind of card the bug unit places (DRE-9970)? A Bug card
    with no parent that is not itself the parent of a card in the population
    — `parents`, `_parents` over it. A bug inside an epic, or one that is an
    epic's own card, moves with its epic's unit instead, whatever its level.
    `units` and `waits_for_level` both ask this, so the two cannot drift."""
    return (bug_level.is_bug(card)
            and (card.get("parent") or {}).get("identifier") is None
            and card["identifier"] not in parents)


def waits_for_level(card: dict, cards: list[dict]) -> bool:
    """A card the bug unit would place (`_bug_unit_kind`) with no confirmed
    level: left off the Planning list until the triage pass rates it.

    `cards` is the population the card sits in, because the question is about
    it: a Bug card inside an epic's unit, or the epic card itself, does not
    wait — its unit never splits, so it goes with its siblings."""
    return card["identifier"] in waiting_for_level(cards)


def waiting_for_level(cards: list[dict]) -> set:
    """The identifiers in `cards` that `waits_for_level`, the parents read
    once for the whole population."""
    parents = _parents(cards)
    return {c["identifier"] for c in cards
            if _bug_unit_kind(c, parents) and not _bug_mark(c).get("level")}


def _batched_bug(card: dict) -> bool:
    """A Bug card at a confirmed P3, P4 or P5 (`bug_level.batched_by_groomer`)."""
    return bool(_bug_mark(card).get("batched"))


# --------------------------------------------------------------------------- #
# supersession — read, never inferred                                          #
# --------------------------------------------------------------------------- #

# A DECLARATION opens its own line and names its target. The blocker line learned
# this the hard way: a bare substring match over prose read a dependency out of
# the sentence "neither depends on the other" and froze five cards for five days
# (DRE-2670). A mention is not a declaration.
_SUPERSEDED_LINE = re.compile(
    r"^\s*(?:[-*+]\s*)?(?:\*\*)?\s*superseded\s+by\s*:?\s*(?:\*\*)?\s*(.+?)\s*$",
    re.I | re.M,
)
# A card SAYING it is superseded, near the start of a line — the shape of a
# declaration someone wrote about this card, as opposed to the word appearing
# deep inside a paragraph about something else (a card quoting "none marked
# superseded" is discussing ADRs, not itself).
_MENTIONS_SUPERSESSION = re.compile(r"^.{0,40}?\bsupersed(?:e|es|ed|ing)\b", re.I | re.M)
_CARD_REF = re.compile(r"\b(DRE-\d+)\b")
_PR_URL = re.compile(r"https://github\.com/\S+/pull/\d+")


def superseded_by(description: str | None) -> str | None:
    """The card or merged PR a `Superseded by:` line names, or None.

    None covers both "nothing was declared" and "something was declared and
    named nothing" — the second is reported separately (`unstated_supersessions`)
    rather than guessed at, because a dead recommendation nobody can check is a
    recommendation nobody should act on.
    """
    for line in _SUPERSEDED_LINE.findall(description or ""):
        pr = _PR_URL.search(line)
        if pr:
            return pr.group(0)
        card = _CARD_REF.search(line)
        if card:
            return card.group(1)
    return None


def superseded_line(description: str | None) -> str | None:
    """The `Superseded by:` line `superseded_by` read its target off, whole
    and on one line — the quote of a line Cancel's proof (DRE-7241)."""
    for match in _SUPERSEDED_LINE.finditer(description or ""):
        if _PR_URL.search(match.group(1)) or _CARD_REF.search(match.group(1)):
            return " ".join(match.group(0).split())
    return None


def supersession_gap(description: str | None) -> bool:
    """The card talks about being superseded but names nothing checkable."""
    text = description or ""
    return bool(_MENTIONS_SUPERSESSION.search(text)) and superseded_by(text) is None


# --------------------------------------------------------------------------- #
# collisions — the fact that only exists between two cards                     #
# --------------------------------------------------------------------------- #

_EXTENSIONS = (
    "ts|tsx|js|jsx|mjs|cjs|py|rb|go|java|php|vue|svelte|css|scss|html|md|"
    "json|ya?ml|toml|ini|cfg|sql|sh|tf"
)
# Backticked only: a path in prose is usually a description, a path in code
# ticks is a declaration. Trailing line references (`render.ts:341`) are kept
# out of the name.
_FILE_REF = re.compile(rf"`([A-Za-z0-9_@./-]+\.(?:{_EXTENSIONS}))(?::[\d,\s:-]*)?`")


def file_references(description: str | None) -> set[str]:
    """The files a card says it touches, by BASENAME.

    Basenames because cards cite the same file at different depths — one writes
    `Thread.tsx`, the next `rails/CommentsRail/Thread.tsx`. Comparing full paths
    would miss the collision that costs a merge conflict.
    """
    return {ref.split("/")[-1] for ref in file_paths(description)}


def file_paths(description: str | None) -> set[str]:
    """The files a card says it touches, each path as the card wrote it.

    What the readiness rule `file-named-by-in-flight-card` compares (DRE-6908):
    on 2026-10-11 the basename tied `scripts/runners/README.md` to
    `console/backend/monitors/README.md`, two files that share only a name.
    """
    return set(_FILE_REF.findall(description or ""))


def blockers_of(card: dict) -> set[str]:
    """Cards that must come before this one: formal `blocks` relations plus the
    description's own dependency declaration (`blocker_prose` — the ONE anchored
    grammar the sweep and the create seam also read, so no two readers can
    disagree about what counts as a declaration; DRE-2922)."""
    found = set()
    for rel in ((card.get("inverseRelations") or {}).get("nodes") or []):
        if rel.get("type") == "blocks":
            issue = rel.get("issue") or {}
            if (issue.get("state") or {}).get("name") not in ("Done", "Canceled",
                                                              "Duplicate"):
                found.add(issue.get("identifier"))
    found |= set(blocker_prose.blocker_ids(card.get("description")))
    found.discard(card.get("identifier"))
    parent = (card.get("parent") or {}).get("identifier")
    found.discard(parent)                    # an epic never blocks its own child
    return {f for f in found if f}


def serves_in_flight(card: dict) -> str | None:
    """The epic In Progress this card serves, or None (DRE-6664).

    Read off the board, never off text, and off two fields only: the card's
    `parent`, and its own `relations` — a `blocks` relation FROM this card to
    a card whose parent epic is In Progress. Being blocked by such a card
    (`inverseRelations`) is not serving it, and neither is `related`. A
    relation to an archived or closed card serves nothing: there is nothing
    left there to unblock. The parent is read first, then the relations in
    identifier order, so the answer is the same on every read.
    """
    parent = card.get("parent") or {}
    if (parent.get("state") or {}).get("name") in IN_FLIGHT_EPIC_STATES_FOR_ORDER \
            and parent.get("identifier"):
        return parent["identifier"]
    related = [(rel or {}).get("relatedIssue") or {}
               for rel in ((card.get("relations") or {}).get("nodes") or [])
               if (rel or {}).get("type") == "blocks"]
    for issue in sorted(related,
                        key=lambda i: _card_sort_key(i.get("identifier") or "")):
        if issue.get("archivedAt") or \
                (issue.get("state") or {}).get("name") in CLOSED_STATES:
            continue
        epic = issue.get("parent") or {}
        if (epic.get("state") or {}).get("name") in \
                IN_FLIGHT_EPIC_STATES_FOR_ORDER and epic.get("identifier"):
            return epic["identifier"]
    return None


def collision_report(cards: list[dict], *,
                     threshold: int = BOILERPLATE_THRESHOLD) -> dict:
    """Every pair of cards that names the same file, with a direction.

    Also returns what it could NOT see: the paths it discarded as boilerplate
    (with their counts) and the cards that name no files at all. Five of the
    eight collisions DRE-2649 found are invisible to this method because the
    cards name no files — a coverage gap that is stated is one somebody can
    close, and one that is silent is the whole failure this card exists for.
    """
    refs = {c["identifier"]: file_references(c.get("description")) for c in cards}
    by_id = {c["identifier"]: c for c in cards}
    counts: Counter = Counter()
    for names in refs.values():
        counts.update(names)
    boilerplate = {name: n for name, n in counts.items() if n > threshold}

    pairs = []
    for a, b in itertools.combinations(sorted(refs, key=_card_sort_key), 2):
        # SAME REPO ONLY. A shared basename across two repositories is not a
        # collision — `package.json` in portico and `package.json` in deltasolv
        # are different files that can never conflict. Measured live on
        # 2026-08-29: cross-repo matches on `CLAUDE.md`, `repo-map.json` and
        # `deploy.sh` pulled an agent-bureau card ahead of most of Portico,
        # breaking the one ordering rule the batch has.
        if repo_of(by_id[a]) != repo_of(by_id[b]):
            continue
        shared = (refs[a] & refs[b]) - set(boilerplate)
        if not shared:
            continue
        before, after = _order_of(by_id[a], by_id[b])
        pairs.append({"before": before, "after": after, "files": sorted(shared),
                      "why": _collision_why(by_id[before], by_id[after], shared)})
    return {
        "pairs": pairs,
        "boilerplate": dict(sorted(boilerplate.items())),
        "unreadable": sorted((i for i, names in refs.items() if not names),
                             key=_card_sort_key),
    }


def _order_of(a: dict, b: dict) -> tuple[str, str]:
    """Which of two colliding cards goes first. A recorded relation decides it;
    otherwise the newer card, which is arbitrary but explicit — the point is
    that SOME order exists and is written down with its reason. Newer, because
    the pile is worked newest first (DRE-4965): older first would make every
    collision drag an old card ahead of the new one (`_pulled_forward`), and
    old cards into every batch. Same creation time: the lower identifier."""
    if b["identifier"] in blockers_of(a):
        return b["identifier"], a["identifier"]
    if a["identifier"] in blockers_of(b):
        return a["identifier"], b["identifier"]
    created_a, created_b = _created(a), _created(b)
    if created_a == created_b:
        first = (_card_sort_key(a["identifier"])
                 <= _card_sort_key(b["identifier"]))
    else:
        first = created_a > created_b
    return ((a["identifier"], b["identifier"]) if first
            else (b["identifier"], a["identifier"]))


def _collision_why(before: dict, after: dict, shared: set[str]) -> str:
    files = ", ".join(sorted(shared))
    if after["identifier"] in blockers_of(before) or \
            before["identifier"] in blockers_of(after):
        return f"both touch {files}; a recorded blocks relation sets the order"
    return f"both touch {files}; newer card first, and the order is recorded"


# --------------------------------------------------------------------------- #
# units — the epic is the atom                                                 #
# --------------------------------------------------------------------------- #

def units(cards: list[dict]) -> list[dict]:
    """Cards grouped into the things a cycle is filled with: an epic with all
    of its children present, or a single parentless card.

    Each unit carries the band it is sequenced in and the age it is ordered
    by. The epic is the atom, so both are read across the whole unit: the band
    is the highest priority among the epic and its children — one Urgent child
    pulls its epic's unit into the batch (DRE-3096) — and the age is its NEWEST
    card, `created`. The pile is worked newest first (DRE-4965), so one new
    child brings its epic forward: an epic somebody added to today is work
    somebody wants today, however old the epic is.

    And a third kind (DRE-9970): every parentless Bug card at a confirmed P3,
    P4 or P5 (`_batched_bug`) in one repo is ONE unit, keyed `bugs:<repo>`.
    Its members go P3 first, then P4, then P5, oldest card first inside each
    level; it sequences in the band for everything that is neither Urgent nor
    High, and its age is its newest member, as an epic unit's is. A bug
    inside an epic stays in its epic's unit, and a Bug card that is itself
    the parent of a card here stays with its children. The unit carries
    `bug_batch: True`, and only it does.
    """
    parents = _parents(cards)
    grouped: dict[str, list[dict]] = {}
    for card in sorted(cards, key=lambda c: _card_sort_key(c["identifier"])):
        parent = (card.get("parent") or {}).get("identifier")
        if _bug_unit_kind(card, parents) and _batched_bug(card):
            key = BUG_UNIT_PREFIX + repo_of(card)
        else:
            key = parent or card["identifier"]
        grouped.setdefault(key, []).append(card)

    out = []
    for key, members in grouped.items():
        batch = key.startswith(BUG_UNIT_PREFIX)
        if batch:
            members = sorted(members, key=lambda c: (
                bug_level.rank(_bug_mark(c)["level"]), _created(c),
                _card_sort_key(c["identifier"])))
        # The first member that HAS a parent, not the first member: when the
        # epic card is itself in the lane it joins its own unit — which is
        # right, it should move with its children — and it is the one card in
        # the group with no parent to read the epic off.
        epic = next(((m.get("parent") or {}).get("identifier") for m in members
                     if (m.get("parent") or {}).get("identifier")), None)
        repos = Counter(repo_of(c) for c in members)
        repo = sorted(repos.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
        priority = min((p for p in (_priority(c) for c in members) if p),
                       default=0)
        # In flight when any member serves an epic In Progress (DRE-6664);
        # the members are already in identifier order, so the epic named is
        # the first one found by card identifier.
        serves = next((s for s in (serves_in_flight(c) for c in members) if s),
                      None)
        out.append({
            "key": key,
            "epic": epic,
            "repo": repo,
            "created": max(_created(c) for c in members),
            "priority": priority,
            "band": _band(priority),
            "in_flight": serves is not None,
            "serves": serves,
            "cards": [c["identifier"] for c in members],
            **({"bug_batch": True} if batch else {}),
        })
    return sorted(out, key=lambda u: (u["created"], u["key"]))


def _priority(card: dict) -> int:
    """The card's Linear priority, and only the two that are lanes.

    Linear numbers priority 0 none, 1 Urgent, 2 High, 3 Medium, 4 Low. Anything
    that is not Urgent or High reads as 0 here — an unset priority and a Medium
    one get the same treatment, which is the point: only two lanes exist.

    A card `groom_priority.annotate` marked `priority_stale` — an Urgent or
    High older than three weeks that nobody re-confirmed — reads as 0 too: it
    is ranked in the Medium band, and the page says so (DRE-5307).

    A Bug card's Linear priority is not read (DRE-9970): its confirmed level
    replaces it. A confirmed P0, P1 or P2 (`bug_level.front_of_queue`) ranks
    as Urgent — the sweep's fast path normally has it in Planning already, so
    this is one on the CEO's exclusion list — and every other Bug card reads
    as 0: a confirmed P3 to P5 ranks in the rest, and one with no confirmed
    level is left off the Planning list in `propose`. That holds for a Bug
    card inside an epic's unit too, on purpose: the level, not Linear's
    priority, is what a bug's urgency is, so a bug child pulls its epic into
    the Urgent band only at a confirmed P0 to P2, and one with no confirmed
    level lends its epic no band at all.
    """
    if bug_level.is_bug(card):
        return URGENT if _bug_mark(card).get("front") else 0
    if card.get("priority_stale"):
        return 0
    try:
        value = int(card.get("priority") or 0)
    except (TypeError, ValueError):
        return 0
    return value if value in (URGENT, HIGH) else 0


def _band(priority: int) -> int:
    """Which of the three bands a unit sequences in: Urgent, High, or the rest.

    Priority alone. Age orders cards INSIDE a band and never decides which
    band a card is in, so no card is left out of the batch for being old
    (DRE-4725).
    """
    if priority == URGENT:
        return BAND_URGENT
    if priority == HIGH:
        return BAND_HIGH
    return BAND_OLDER


# --------------------------------------------------------------------------- #
# sequencing                                                                   #
# --------------------------------------------------------------------------- #

def _repo_rank(cards: list[dict], priority) -> dict:
    rest = sorted({repo_of(c) for c in cards} - set(priority))
    return {name: i for i, name in enumerate(list(priority) + rest)}


def _break_cycles(keys: list[str], edges: set[tuple[str, str]], rank,
                  broken: list | None = None) -> set[tuple[str, str]]:
    """Drop the back-edges that make the constraint graph cyclic, FIRST.

    Three Portico epics constrain each other in a loop on the live board
    (DRE-2492 ↔ DRE-2628 ↔ DRE-2629, 2026-08-29). Leaving the loop in and
    breaking it only when the sort runs out of ready nodes is what happened
    first: nothing in the tangle was ever "ready", so the sort emptied every
    other repo first and the highest-priority work in the population came out
    at position 118 of 147. A cycle is a planning question — two things that
    each have to go first — and answering it late silently re-prioritises
    everything else.

    Deterministic: nodes and successors are walked in rank order, so the edge
    dropped is always the one that closes the loop against the ranked order.
    """
    adjacency = {k: [] for k in keys}
    for before, after in edges:
        if before in adjacency and after in adjacency:
            adjacency[before].append(after)
    for key in adjacency:
        adjacency[key].sort(key=lambda k: (rank(k), k))

    kept = set(edges)
    state = {k: 0 for k in keys}                     # 0 unseen, 1 on stack, 2 done
    for root in sorted(keys, key=lambda k: (rank(k), k)):
        if state[root]:
            continue
        stack = [(root, iter(adjacency[root]))]
        state[root] = 1
        while stack:
            node, children = stack[-1]
            nxt = next(children, None)
            if nxt is None:
                state[node] = 2
                stack.pop()
                continue
            if state[nxt] == 1:                      # a back edge: the loop
                kept.discard((node, nxt))
                if broken is not None:
                    broken.append({
                        "dropped": [node, nxt],
                        "why": "each constrains the other; the ranked order wins",
                    })
                continue
            if state[nxt] == 0:
                state[nxt] = 1
                stack.append((nxt, iter(adjacency[nxt])))
    return kept


def _topo(keys: list[str], edges: set[tuple[str, str]], rank,
          broken: list | None = None) -> list[str]:
    """Kahn's algorithm with a priority heap: the constraints decide what is
    POSSIBLE, the rank decides what happens first among the possible.

    Among the possible, a card is ranked by the best rank among ITSELF AND
    EVERYTHING IT MUST PRECEDE (`_pulled_forward`), so the card a constraint
    puts first is pulled forward to where the card it holds would have gone.
    Under newest first the newer card of a colliding pair is already ahead;
    where the two disagree — an Urgent or High card that collides with a
    newer unprioritised card, or is blocked by any unprioritised card — that
    card goes ahead of it rather than the Urgent card waiting behind the whole
    pile (DRE-4725, DRE-4965).

    A cycle in the graph — A must precede B and B must precede A, which happens
    when a collision and a recorded relation disagree — is broken by rank and
    RECORDED. An order that silently drops a constraint is worse than one that
    says which constraint it could not honour.
    """
    edges = _break_cycles(keys, edges, rank, broken)
    incoming = {k: set() for k in keys}
    outgoing = {k: set() for k in keys}
    for before, after in edges:
        if before in incoming and after in incoming and before != after:
            incoming[after].add(before)
            outgoing[before].add(after)
    pull = _pulled_forward(keys, outgoing, rank)
    heap = [(pull[k], rank(k), k) for k in keys if not incoming[k]]
    heapq.heapify(heap)
    order = []
    remaining = set(keys)
    while remaining:
        if not heap:                       # a constraint cycle: break it, loudly
            stuck = min(remaining, key=lambda k: (rank(k), k))
            for before in list(incoming[stuck]):
                incoming[stuck].discard(before)
                outgoing[before].discard(stuck)
                if broken is not None:
                    broken.append({"dropped": [before, stuck],
                                   "why": "mutual constraints; ranked order wins"})
            heapq.heappush(heap, (pull[stuck], rank(stuck), stuck))
            continue
        *_, key = heapq.heappop(heap)
        if key not in remaining:
            continue
        remaining.discard(key)
        order.append(key)
        for nxt in sorted(outgoing[key]):
            incoming[nxt].discard(key)
            if not incoming[nxt] and nxt in remaining:
                heapq.heappush(heap, (pull[nxt], rank(nxt), nxt))
    return order


def _pulled_forward(keys: list[str], outgoing: dict, rank) -> dict:
    """`{key: the best rank among the key and everything after it}`.

    "After it" is every card the constraints make wait on this one,
    transitively: a blocker of a card that collides with an Urgent card is
    pulled forward as far as the Urgent card, which is the only order that
    leaves neither the conflict nor the wait behind. Walked depth-first and
    without recursion; the edges arrive with their cycles already broken, and
    a node met again while still on the walk is skipped rather than trusted.
    """
    best: dict = {}
    for root in sorted(keys, key=lambda k: (rank(k), k)):
        if root in best:
            continue
        on_walk = {root}
        stack = [(root, iter(sorted(outgoing[root])))]
        while stack:
            node, children = stack[-1]
            nxt = next(children, None)
            if nxt is None:
                stack.pop()
                on_walk.discard(node)
                best[node] = min([rank(node)] + [best[c] for c in outgoing[node]
                                                 if c in best])
                continue
            if nxt in best or nxt in on_walk:
                continue
            on_walk.add(nxt)
            stack.append((nxt, iter(sorted(outgoing[nxt]))))
    return best


def sequence(cards: list[dict], *, collisions: dict | None = None,
             repo_priority=REPO_PRIORITY,
             broken: list | None = None) -> list[dict]:
    """The population as ONE order: unit before unit, card before card.

    Urgent first, then High, then everything else — NEWEST creation day
    first, then the repo priority as the tie-break within a day, then the
    exact timestamp, newest first, then the identifier (DRE-4965, the CEO's
    decision of 2026-09-26, reversing DRE-4725's order). A unit's age is its
    NEWEST card. Subject to the constraints throughout: a file collision (the
    newer card before the older one that names the same file) and a
    `blockedBy` relation are the edges `_topo`
    honours, at unit level and inside a unit, and the key above decides the
    order among what the edges leave possible — pulling the card a constraint
    puts first forward to where the card it holds would have gone.

    Every card comes out with a position and every row is batchable: nothing
    is left out for its age, so `deferred` is always False and kept only so
    the row keeps its shape. The batch is the first `capacity` of this order
    (`propose`), and the ranked read decides neither membership nor order —
    the model's `now` set no longer fills the batch, its `now` order no longer
    reorders it, and there is no "set the model picked" for a constraint to be
    filtered by. What the read still removes is per card, in `propose`: a card
    it declined.
    """
    collisions = collisions if collisions is not None else collision_report(cards)
    by_id = {c["identifier"]: c for c in cards}
    unit_list = units(cards)
    unit_of = {cid: u["key"] for u in unit_list for cid in u["cards"]}
    ranks = _repo_rank(cards, repo_priority)

    constraints = [(p["before"], p["after"]) for p in collisions["pairs"]]
    for card in cards:
        for blocker in blockers_of(card):
            if blocker in by_id:
                constraints.append((blocker, card["identifier"]))

    unit_edges = {(unit_of[b], unit_of[a]) for b, a in constraints
                  if unit_of[b] != unit_of[a]}
    unit_index = {u["key"]: u for u in unit_list}
    batchable = _batchable(unit_list)

    def unit_rank(key):
        # The band first, then the unit's NEWEST day, newest first, and the
        # repo only after the day: Portico separates two cards of the same
        # priority created on the same day, and decides nothing else. The day
        # is the granularity the tie-break is defined at, so the timestamp —
        # newest first too — only orders cards the day cannot separate. A unit
        # with no readable creation date is not the newest in the pile: it
        # goes to the back of its band, the reversible answer.
        #
        # Inside the band, a unit serving an epic In Progress goes first, and
        # the rest stay newest first (DRE-6664, the CEO's decision of
        # 2026-10-10 on DRE-6643). The band still comes before it, so the key
        # never moves a unit across bands.
        unit = unit_index[key]
        day = _day_ordinal(unit["created"])
        return (unit["band"], 0 if unit["in_flight"] else 1,
                -day if day else float("inf"),
                ranks[unit["repo"]], -_epoch(unit["created"]),
                _card_sort_key(key))

    ordered_units = _topo([u["key"] for u in unit_list], unit_edges, unit_rank,
                          broken)
    if broken is not None:
        broken += _in_flight_held_back(ordered_units, unit_index, constraints,
                                       unit_of)

    rows = []
    position = 0
    for key in ordered_units:
        unit = unit_index[key]
        inner_edges = {(b, a) for b, a in constraints
                       if unit_of.get(b) == key and unit_of.get(a) == key}

        # Inside a unit the order is the build order — oldest child first,
        # constraints on top, whatever order the pile is worked in (DRE-4965
        # left this alone). The band is a property of the unit, so it has
        # nothing left to say here. A bug unit's order is `units`' own — P3
        # first, then P4, then P5, the oldest card ahead inside each (DRE-9970).
        place = ({cid: i for i, cid in enumerate(unit["cards"])}
                 if unit.get("bug_batch") else None)

        def card_rank(cid, place=place):
            if place is not None:
                return (place[cid], _card_sort_key(cid))
            return (_created(by_id[cid]), _card_sort_key(cid))

        for cid in _topo(list(unit["cards"]), inner_edges, card_rank, broken):
            position += 1
            rows.append({
                "identifier": cid,
                "title": by_id[cid].get("title") or "",
                "position": position,
                "unit": key,
                "epic": unit["epic"],
                "repo": repo_of(by_id[cid]),
                "project": ((by_id[cid].get("project") or {}) or {}).get("name"),
                "band": unit["band"],
                # Only on a row the in-flight key placed (DRE-6664), so a
                # population with none sequences into the rows it always did.
                **({"serves": unit["serves"]} if unit["serves"] else {}),
                # Only on a bug unit's row (DRE-9970): its repo and how many
                # bugs it holds, which its reason names.
                **({"bug_batch": {"repo": unit["repo"],
                                  "size": len(unit["cards"])}}
                   if unit.get("bug_batch") else {}),
                "deferred": key not in batchable,
                # On every row, so each writer of a Cancel can ask
                # `cancel_refusal` without the card in hand (DRE-5309), and
                # `cancel_proof_refusal` (DRE-7241).
                "open_children": open_children(by_id[cid]),
                "children": child_count(by_id[cid]),
            })
    return rows


def _in_flight_held_back(ordered: list[str], unit_index: dict,
                         constraints: list[tuple[str, str]],
                         unit_of: dict) -> list[dict]:
    """Every constraint that put a unit not in flight ahead of one that is, in
    the same band (DRE-6664).

    The in-flight key orders among what the constraints leave possible, so a
    unit that collides with, or is blocked by, an earlier unit is placed after
    it, as before. That is the key not being honoured, and the page names the
    pair — card before card, with the epic the held-back card serves — rather
    than leaving the reader to wonder why work in flight did not go first.
    """
    place = {key: i for i, key in enumerate(ordered)}
    out = []
    for before, after in sorted(set(constraints),
                                key=lambda p: (_card_sort_key(p[1]),
                                               _card_sort_key(p[0]))):
        first, held = unit_of.get(before), unit_of.get(after)
        if first is None or held is None or first == held:
            continue
        a, b = unit_index[first], unit_index[held]
        if b["in_flight"] and not a["in_flight"] and a["band"] == b["band"] \
                and place[first] < place[held]:
            out.append({
                "before": before, "after": after, "serves": b["serves"],
                "why": f"{after} serves {b['serves']} (In Progress) but must "
                       f"follow {before}, so the constraint won",
            })
    return out


def _held_last(cards: list[dict], held, *, collisions: dict,
               broken: list | None = None,
               repo_priority=REPO_PRIORITY) -> list[dict]:
    """`sequence`, with every card the CEO HELD after every card that was never
    held (DRE-4966).

    "When it comes back it ranks behind the cards I haven't held" — whatever
    its priority or age, so the two groups are sequenced separately, each by
    the ordinary rules, and the held group is appended. A collision or blocker
    between the groups is not an ordering constraint here: honouring one would
    pull a held card back ahead of an unheld one, which is the answer the CEO
    just overruled. The dependency gate still holds a blocked card later.

    With nothing held this IS `sequence`, row for row.
    """
    held = set(held or ())
    if not held:
        return sequence(cards, collisions=collisions, broken=broken,
                        repo_priority=repo_priority)
    rows: list[dict] = []
    for group in ([c for c in cards if c["identifier"] not in held],
                  [c for c in cards if c["identifier"] in held]):
        if not group:
            continue
        ids = {c["identifier"] for c in group}
        pairs = [p for p in collisions["pairs"]
                 if p["before"] in ids and p["after"] in ids]
        rows += sequence(group, collisions={**collisions, "pairs": pairs},
                         broken=broken, repo_priority=repo_priority)
    for position, row in enumerate(rows, 1):
        row["position"] = position
        if row["identifier"] in held:
            row["held"] = True
    return rows


def _batchable(unit_list: list[dict]) -> set[str]:
    """The units the batch may contain: every one of them (DRE-4725).

    There is no window left to exclude a unit and no judgement that drops
    one: a unit the read ranked `not-now` is in the order like any other,
    because since DRE-4725 "not now" is not the model's call. What keeps
    a unit out of THIS batch is only its place in the order against
    `capacity`.

    The two things that used to pull an old unit in from outside the window —
    a file collision with a batched card, and being a Linear blocker of one —
    still put that unit ahead of what it constrains, and transitively: a card
    that blocks a card that collides with a batched card goes ahead of both.
    That is the order's doing now (`_topo`, `_pulled_forward`), because a
    unit that is always batchable needs no pulling into the set.

    The one exclusion that survives is per CARD, not per unit, and it lives in
    `propose`: a card the read declined comes out of the batch (DRE-3544) and
    the next card in order takes its slot.
    """
    return {u["key"] for u in unit_list}


def cycle_plan(rows: list[dict], cycles: list[dict], capacity: int) -> list[dict]:
    """Fill cycles in sequence order, never splitting a unit.

    A unit larger than the capacity gets a cycle to itself rather than being
    cut in half: eleven children of one Forms epic spread over three cycles is
    one deliverable reported three times.
    """
    slots = _slots(cycles)
    index, used = 0, 0
    placed = {}
    for _, group in itertools.groupby(rows, key=lambda r: r["unit"]):
        members = list(group)
        if used and used + len(members) > capacity:
            index, used = index + 1, 0
        number, cycle_id, projected = slots(index)
        for row in members:
            placed[row["identifier"]] = (number, cycle_id, projected)
        used += len(members)
        if used >= capacity:
            index, used = index + 1, 0
    out = []
    for row in rows:
        number, cycle_id, projected = placed[row["identifier"]]
        out.append({**row, "cycle": number, "cycle_id": cycle_id,
                    "projected": projected})
    return out


def _slots(cycles: list[dict]):
    known = list(cycles)
    last = known[-1]["number"] if known else 0

    def slot(index: int):
        if index < len(known):
            c = known[index]
            return c["number"], c["id"], False
        return last + (index - len(known) + 1), None, True

    return slot


def cycle_days(cycles: list[dict]) -> int:
    for c in cycles:
        try:
            start = datetime.fromisoformat(c["startsAt"].replace("Z", "+00:00"))
            end = datetime.fromisoformat(c["endsAt"].replace("Z", "+00:00"))
        except (AttributeError, KeyError, ValueError):
            continue
        days = (end - start).days
        if days > 0:
            return days
    return DEFAULT_CYCLE_DAYS


# --------------------------------------------------------------------------- #
# the proposal                                                                 #
# --------------------------------------------------------------------------- #

def propose(cards: list[dict], *, cycles: list[dict], capacity: int = DEFAULT_CAPACITY,
            batch_cycles: int = 1, repo_priority=REPO_PRIORITY,
            lane: str = "Intake", now: str | None = None,
            window_days: int = WINDOW_DAYS, judgement=None,
            held_repos=(), excluded=(), held_cards=(),
            unreadable_decisions=(),
            verified: dict | None = None,
            readiness: dict | None = None,
            memory: dict | None = None, excluded_reasons=None,
            put_back=None, rewritten_back=None,
            held_until=(), back_on_offer=(), recorded_cancel=(),
            sandbox: bool = False) -> dict:
    """The whole population, sequenced, with one outcome per card.

    `judgement` is a `groom_judgement.Judgement` (or a bare
    `dict[str, Verdict]`) and `None` is the rules-only path this has always
    taken — `--no-judgement`, kept byte-for-byte so the audit card can run the
    two readings over one population (DRE-3150).

    `window_days` is accepted and changes nothing (DRE-4725): the batch is
    the newest cards first (DRE-4965) and nothing is hidden for its age.

    `held_repos` is the slugs the CEO has switched off (DRE-3403). Their cards
    are removed HERE, before anything else reads them, so a held card is never
    ranked, never sequenced, never given a cycle, never counted against
    `capacity` and never half of a collision pair or a pull-forward. What stays
    the whole lane is `population` and the census: a held repo's cards are
    still visible as existing, and only the OFFER shrinks.

    `excluded` and `held_cards` are the CEO's per-card answers on EARLIER
    proposals on every standing card (`read_memory`, DRE-4966, DRE-7824). An
    excluded card — Don't do — leaves the offer here exactly as a held repo's
    card does. A held card — Hold — stays on offer and is sequenced after
    every card that was never held (`_held_last`).

    `unreadable_decisions` is the first line of each per-card marker on the
    standing card that names no card (`standing_decisions`, DRE-6642) — said
    on the page under `## Decisions I could not read`, and in no list.

    `memory`, `excluded_reasons`, `put_back` and `rewritten_back` are
    `read_memory`'s (DRE-7824): which source the memory came from, and the
    reason and time recorded for each card off the offer, each card a person
    brought back and each card back because its rewrite was accepted. Said on
    the page, and in neither list, so the id is the same with or without them.
    None is a proposal built with no memory read, which carries none of the
    four keys.

    `held_until`, `back_on_offer` and `recorded_cancel` are where
    `groom_memory.standing` says each remembered card stands this morning
    (`read_memory`, DRE-7826):

      * `held_until` — `{"identifier", "hold_until_card", "hold_until_date",
        "why"}` and an optional `lane`, the hold card's state: a hold whose
        condition is not met. The card leaves the offer here exactly as an
        excluded card does, and is never sequenced, counted or batched;
      * `back_on_offer` — `{"identifier", "why"}`: a hold whose condition is
        met. On offer and sequenced as any card, never ranked last;
      * `recorded_cancel` — `{"identifier", "actor_name", "recorded_at",
        "proposal_id"}`: a person's Move to Cancel. The card goes on the
        Cancel list wherever it stands in the order and takes no slot, the
        decision as its reason and proof (`DEAD_FROM_RECORD`).

    Each is said only for a card on offer this morning — in the lane, and not
    in a held repo — and absent when there is none.

    **The Cancel list is drawn from the whole lane and holds no Planning
    slot** (DRE-7973, epic DRE-6648). A card's own `Superseded by:` line, the
    read's `likely-done` and the check's evidence each put the card on the
    Cancel list wherever it stands in the order, and the Planning list holds
    up to `capacity` cards on its own. That replaces DRE-4727's rule — two
    lists drawn from the same twenty, a card outside them waiting its turn.
    The refusals are asked of every row and said under `cancels_refused`
    wherever the card stands; a refused card keeps its place.

    `verified` is `groom_verify.check`'s answer about a first proposal of the
    same lane (`verify_proposal`): `cancel` puts a card on the Cancel list with
    its evidence as the reason wherever it stood — a swept card too — and
    takes it out of the slots, so the next card in order fills its place;
    `keep` rejects a Cancel whose replacement is not real and leaves the card
    on the Planning list with the reason named. With it, `sweep` records what
    the sweep read and moved and every Cancel row DRE-4727's walk would not
    have put in the batch cycles (`outside_batch`).

    `sandbox` says this is the sandbox groom proposal (DRE-8782), which
    `_build` passes on a sandbox run only. It writes no key: `_build` marks
    the record afterwards, as it always has. False, the real proposal, and a
    card labeled `groom_sandbox.REPO_LABEL` is refused a Cancel row from
    every writer with `groom_sandbox.SANDBOX_CARD_REASON` (DRE-9563) — asked
    after `cancel_refusal` and before `cancel_proof_refusal`, so it keeps its
    place and is listed under `cancels_refused`. The sandbox proposal grooms
    those cards, and never asks it.

    `readiness` is the morning's board facts for the readiness rules
    (`groom_readiness.facts`, read in `_build`, DRE-6665). Every card left in
    the walk is evaluated against them after `_held_last` and before
    `cycle_plan`; a card that trips a rule takes no slot, whatever place the
    order gave it, and goes on `outcomes["not-ready"]` — one row per rule —
    and on no other list. None is today's groomer: nothing is evaluated, no
    fourth list is written and nothing renders.
    """
    now = now or _now()
    # The whole lane, kept under its own name — every read below this line is
    # of the offer, and the two must not be able to swap by accident.
    in_lane = list(cards)
    holds = held_repo_rows(in_lane, held_repos)
    excluded = set(excluded or ())
    left_out = sorted((c["identifier"] for c in offered(in_lane, held_repos)
                       if c["identifier"] in excluded), key=_card_sort_key)
    # A hold whose condition is not met leaves the offer the way an excluded
    # card does (DRE-7826), and is said only for a card that was on it.
    waiting = {h["identifier"]: h for h in held_until or ()}
    on_offer_ids = {c["identifier"] for c in offered(in_lane, held_repos)}
    waiting = {i: waiting[i] for i in sorted(waiting, key=_card_sort_key)
               if i in on_offer_ids and i not in excluded}
    cards = [c for c in offered(in_lane, held_repos)
             if c["identifier"] not in excluded
             and c["identifier"] not in waiting]
    offer_ids = {c["identifier"] for c in cards}
    held_cards = offer_ids & set(held_cards or ())
    met = [{"identifier": b["identifier"], "why": b["why"]}
           for b in sorted(back_on_offer or (),
                           key=lambda b: _card_sort_key(b["identifier"]))
           if b["identifier"] in offer_ids and b["identifier"] not in held_cards]
    # A person's Move to Cancel (DRE-7826), for a card on offer this morning,
    # with the row it puts on the Cancel list: the decision is the reason and
    # its one proof item, so `cancel_proof_refusal` passes it.
    recorded: dict = {}
    for entry in recorded_cancel or ():
        identifier = entry["identifier"]
        if identifier not in offer_ids:
            continue
        day = _decision_day(entry)
        pid = entry.get("proposal_id") or "not recorded"
        # A marker on a thread names no actor; the console's row does.
        actor = (_line(entry["actor_name"])
                 if (entry.get("actor_name") or "").strip() else "you")
        recorded[identifier] = (
            defang_reason(f"You moved this card to Cancel on {day} "
                          f"(proposal {pid})")[0],
            [{"source": PROOF_FROM_RECORD,
              "quote": defang_reason(
                  f"Move to Cancel recorded by {actor} on {day}, "
                  f"proposal {pid}")[0]}])
    checked = verified is not None
    verified = verified or {}
    check_cancel = dict(verified.get("cancel") or {})
    check_keep = dict(verified.get("keep") or {})
    verdicts = _verdicts_of(judgement)
    # Which cards would go on the Cancel list, and on whose word. Since
    # DRE-7973 (epic DRE-6648) every one of them goes on it wherever it
    # stands in the order, and none holds a Planning slot: the Cancel list is
    # drawn from the whole lane, beside a Planning list that holds up to
    # `capacity` cards on its own. That replaces DRE-4727's rule — two lists
    # drawn from the same twenty, a card outside them waiting its turn —
    # because the ranked read already judged every card on offer and only
    # the walk threw its `likely-done` calls away, while dead cards sat in
    # Intake for weeks. A check row and a person's recorded Move to Cancel
    # (`recorded`, DRE-7826) were already placed wherever they stood.
    to_cancel: dict = {}
    # …and what each would carry on its row as proof (DRE-7241), by card: one
    # item per writer, `[]` where nothing can be shown.
    proofs: dict = {}
    check_proofs = {identifier: [{"source": PROOF_FROM_CHECK,
                                  "quote": defang_reason(reason)[0]}]
                    if " ".join(str(reason or "").split()) else []
                    for identifier, reason in check_cancel.items()}
    unstated = []
    for card in sorted(cards, key=lambda c: _card_sort_key(c["identifier"])):
        target = superseded_by(card.get("description"))
        if target:
            to_cancel[card["identifier"]] = (DEAD_FROM_LINE, target)
            proofs[card["identifier"]] = [{
                "source": PROOF_FROM_LINE,
                "quote": defang_reason(
                    superseded_line(card.get("description")))[0]}]
            continue
        # The model's call lands in the SAME list as the regex's, with its
        # evidence as the reason beside the other's `Superseded by:` line. A
        # card the description already condemned is not re-judged: the
        # declaration on the card is the stronger of the two, because a person
        # wrote it.
        verdict = verdicts.get(card["identifier"]) if verdicts else None
        if verdict is not None and verdict.outcome == "likely-done":
            to_cancel[card["identifier"]] = (DEAD_FROM_JUDGEMENT, None)
            # The pointer the guard would withhold is no proof (DRE-7241):
            # the row would read only that nothing can be shown.
            proofs[card["identifier"]] = (
                [{"source": PROOF_FROM_JUDGEMENT, "quote": verdict.pointer}]
                if _showable(verdict.pointer) else [])
            continue
        if supersession_gap(card.get("description")):
            unstated.append(card["identifier"])
    # A Cancel the check rejected — its replacement is not Done, not a merged
    # PR and not approved and in flight — is not a Cancel (DRE-4966). Taken
    # out BEFORE the read's refusals are computed, so a rejected card the read
    # also declined is reported as declined rather than batched.
    for identifier in check_keep:
        to_cancel.pop(identifier, None)
    # An epic with an open child is never a Cancel, whoever proposed it
    # (DRE-5309). Taken out of both writers' lists HERE, before the slots are
    # filled, so a refused card is planned like any other and keeps the place
    # the order gave it; the refusal is said on the page wherever the card
    # stands, since it was going to be cancelled wherever it stood (DRE-7973).
    # The proof check (DRE-7241) is asked of the row each writer would write,
    # the same way and in the same place: a Cancel with no proof, and an
    # epic's Cancel from a writer that cannot say whose work it points at.
    # A recorded Move to Cancel is asked first and outranks every writer: a
    # person decided it, and nobody re-judges that.
    refusing: dict = {}
    for card in cards:
        identifier = card["identifier"]
        if identifier in recorded:
            source, proof = DEAD_FROM_RECORD, recorded[identifier][1]
        elif identifier in check_cancel:
            source, proof = DEAD_FROM_CHECK, check_proofs[identifier]
        elif identifier in to_cancel:
            source, proof = to_cancel[identifier][0], proofs[identifier]
        else:
            continue
        # A sandbox card on the real proposal (DRE-9563): the sandbox groom
        # proposal grooms it, so the real one cancels it on nobody's word.
        refusal = (cancel_refusal({"identifier": identifier,
                                   "open_children": open_children(card)})
                   or (groom_sandbox.SANDBOX_CARD_REASON
                       if not sandbox and groom_sandbox.labeled(card)
                       else None)
                   or cancel_proof_refusal({"identifier": identifier,
                                            "source": source, "proof": proof,
                                            "children": child_count(card)}))
        if refusal is None:
            continue
        refusing[identifier] = (source, refusal)
        recorded.pop(identifier, None)
        check_cancel.pop(identifier, None)
        to_cancel.pop(identifier, None)
    # What stands of a recorded cancel is taken out of every other writer's
    # list, so its row is the decision's and no one else's.
    for identifier in recorded:
        check_cancel.pop(identifier, None)
        to_cancel.pop(identifier, None)

    collisions = collision_report(cards)
    broken: list = []
    ordered = _held_last(cards, held_cards, collisions=collisions,
                         broken=broken, repo_priority=repo_priority)
    # Readiness outranks order (DRE-6665): a card a rule holds takes no slot,
    # and the next card in order fills it — the walk a declined card takes.
    # Evaluated only over cards with no Cancel decision standing: a card the
    # Cancel list claims is dead, not unready, and that list carries its own
    # check and the CEO's agreement. `check_keep` and `cancel_refusal` have
    # already taken their cards out of `to_cancel` above, so those are read
    # like any other. And before `declined`: a card the rules hold is a Not
    # ready row, never a `could not rank` one.
    not_ready: dict = {}
    if readiness is not None:
        import groom_readiness

        board = groom_readiness.board(readiness, population=cards,
                                      verdicts=verdicts)
        by_id = {c["identifier"]: c for c in cards}
        for row in ordered:
            if row["identifier"] in to_cancel \
                    or row["identifier"] in check_cancel \
                    or row["identifier"] in recorded:
                continue
            tripped = groom_readiness.evaluate(by_id[row["identifier"]], board)
            if tripped:
                not_ready[row["identifier"]] = tripped
    # A card the read DECLINED is not in the batch (DRE-3544). The rules put
    # DRE-3020 at position 32 of `f673bfefa340` — under the capacity — and the
    # model had said it could not place it, so the CEO was shown a batch row
    # whose own reason read "could not rank — needs a person" and a drain
    # would have moved it. The removal is HERE, before the cycles are filled,
    # so `outcomes["now"]` and `judgement["unranked"]` are disjoint by
    # construction rather than by where the sequence happened to land: batch 2
    # was clean by one position, which is the difference between a guard and a
    # coincidence (`docs/groomer-judged-batch.md`).
    #
    # Per CARD, not per unit: an epic is one unit for ORDER, and that is not a
    # way into the batch for a card the read refused to place. The declined
    # card is reported as `not-now` with no cycle and no trigger — what is
    # owed is a person — and named in its own section. And the walk goes on
    # without it: the declined card takes no slot, so the next card in order
    # fills it (DRE-4725). It is the ONLY thing the read removes — a `not-now`
    # verdict keeps its card in the order like any other.
    #
    # Except a card its own description condemned: the read never judged it
    # (the declaration a person wrote outranks it, `_mark`), so its answer —
    # or its silence — about that card cannot take it off the Cancel list.
    #
    # And a card the check found done or superseded (DRE-4966) takes no slot
    # either: it goes on the Cancel list with its evidence, and the next card
    # in order fills its place. Evidence a person wrote down outranks a
    # model's refusal to place the card, as the description's line does.
    # So does a person's recorded Move to Cancel (DRE-7826), the same way.
    declined = declined_cards(verdicts, getattr(judgement, "problem", None)) \
        - {cid for cid, (source, _) in to_cancel.items()
           if source == DEAD_FROM_LINE} - set(check_cancel) - set(not_ready) \
        - set(recorded)
    # A Bug card with no confirmed level (DRE-9970) takes no slot either, and
    # the walk goes on without it as it does without a declined card: it is
    # named under the cards that could not be ranked, `waiting for its bug
    # level`, because the triage pass rates it within 15 minutes. A Cancel or
    # a Not ready row says what it says about it first. Only a card the bug
    # unit would place waits (`waits_for_level`): a bug inside an epic, or an
    # epic's own Bug card, goes with its epic's unit, which never splits. A
    # card the CEO held keeps the hold's words on its row, with the wait
    # after them.
    waiting_level = waiting_for_level(cards) \
        - set(to_cancel) - set(check_cancel) - set(not_ready) - set(recorded)
    declined |= waiting_level
    walk = [r for r in ordered if r["identifier"] not in declined
            and r["identifier"] not in check_cancel
            and r["identifier"] not in recorded
            and r["identifier"] not in not_ready]
    # A Cancel row holds no slot (DRE-7973): the `Superseded by:` line's and
    # the ranked read's rows leave the walk before the cycles are filled, as
    # a check row and a recorded one already did, so the Planning list holds
    # up to `capacity` cards on its own.
    planned = {row["identifier"]: row for row in cycle_plan(
        [r for r in walk if r["identifier"] not in to_cancel], cycles,
        capacity)}
    # …and DRE-4727's walk, kept for the record only: the same cards with
    # those rows still holding their slots. A Cancel row it would not have
    # placed in the batch cycles is `outside_batch`.
    before = cycle_plan(walk, cycles, capacity)
    before_cycles = sorted({r["cycle"] for r in before})[:batch_cycles]
    in_batch_before = {r["identifier"] for r in before
                       if r["cycle"] in before_cycles}

    batch_numbers = sorted({r["cycle"] for r in planned.values()})[:batch_cycles]
    # The morning's Planning list is the batch cycle(s) — up to `capacity`
    # cards, units never split — and the Cancel list is every Cancel row on
    # offer, wherever it stands. Each card goes on exactly one list, and each
    # list is numbered from 1 in the rules' order, so the page reads as two
    # lists and not as one with holes in it.
    now_rows, later_rows, dead, refused, unready = [], [], [], [], []
    for row in ordered:
        # A refused Cancel is said wherever the card stands: it was going to
        # be cancelled wherever it stood (DRE-7826 for a Move to Cancel,
        # DRE-7973 for every other writer).
        if row["identifier"] in refusing:
            source, refusal = refusing[row["identifier"]]
            refused.append({"identifier": row["identifier"],
                            "refusal": refusal, "source": source})
        if row["identifier"] in recorded:
            reason, proof = recorded[row["identifier"]]
            dead.append({"identifier": row["identifier"],
                         "title": row["title"], "repo": row["repo"],
                         "superseded_by": None, "source": DEAD_FROM_RECORD,
                         "record_reason": reason,
                         "position": len(dead) + 1, "epic": row["epic"],
                         "band": row["band"],
                         "open_children": row["open_children"],
                         "children": row["children"], "proof": proof})
            continue
        if row["identifier"] in not_ready:
            for tripped in not_ready[row["identifier"]]:
                unready.append({"identifier": row["identifier"],
                                "title": row["title"], "repo": row["repo"],
                                "epic": row["epic"], "band": row["band"],
                                **tripped, "position": len(unready) + 1})
            continue
        if row["identifier"] in check_cancel:
            dead.append({"identifier": row["identifier"],
                         "title": row["title"], "repo": row["repo"],
                         "superseded_by": None, "source": DEAD_FROM_CHECK,
                         "check_reason": defang_reason(
                             check_cancel[row["identifier"]])[0],
                         "position": len(dead) + 1, "epic": row["epic"],
                         "band": row["band"],
                         "open_children": row["open_children"],
                         "children": row["children"],
                         "proof": check_proofs[row["identifier"]]})
            continue
        if row["identifier"] in to_cancel:
            source, target = to_cancel[row["identifier"]]
            dead.append({"identifier": row["identifier"],
                         "title": row["title"], "repo": row["repo"],
                         "superseded_by": target, "source": source,
                         "position": len(dead) + 1, "epic": row["epic"],
                         "band": row["band"],
                         "open_children": row["open_children"],
                         "children": row["children"],
                         "proof": proofs[row["identifier"]]})
            continue
        if row["identifier"] in declined:
            later_rows.append({"identifier": row["identifier"],
                               "title": row["title"], "repo": row["repo"],
                               "reconsidered_in": None, "projected": False,
                               "older_than_window": False,
                               "open_children": row["open_children"],
                               "children": row["children"]})
            continue
        row = planned[row["identifier"]]
        if row["cycle"] in batch_numbers:
            now_rows.append({**{k: row[k] for k in
                                ("identifier", "title", "position", "cycle",
                                 "cycle_id", "unit", "epic", "repo",
                                 "projected", "band", "open_children",
                                 "children")},
                             **({"held": True} if row.get("held") else {}),
                             **({"serves": row["serves"]}
                                if row.get("serves") else {}),
                             **({"bug_batch": row["bug_batch"]}
                                if row.get("bug_batch") else {}),
                             "position": len(now_rows) + 1})
        else:
            # Outside the batch is `not-now` with the cycle it is projected
            # into, whatever the card's age — nothing is held back unscheduled
            # any more, so `older_than_window` is False on every row.
            later_rows.append({"identifier": row["identifier"],
                               "title": row["title"], "repo": row["repo"],
                               "reconsidered_in": row["cycle"],
                               "projected": row["projected"],
                               "older_than_window": False,
                               "open_children": row["open_children"],
                               "children": row["children"],
                               **({"bug_batch": row["bug_batch"]}
                                  if row.get("bug_batch") else {})})

    # The declined rows carry no cycle here either: the sequence is what the
    # console and the audit read, and a row that says `not-now` beside a cycle
    # it was going to be batched in is the same contradiction one layer down.
    # A card on the Cancel list keeps its place in the order and carries no
    # cycle either: it is proposed for cancellation, not scheduled.
    sequence_rows = [{**r, "cycle": None, "cycle_id": None, "projected": False,
                      "reconsidered_in": None, "outcome": NOT_READY}
                     if r["identifier"] in not_ready
                     else {**r, "cycle": None, "cycle_id": None,
                           "projected": False, "outcome": "dead"}
                     if r["identifier"] in check_cancel
                     or r["identifier"] in recorded
                     or r["identifier"] in to_cancel
                     else {**r, "cycle": None, "cycle_id": None,
                           "projected": False, "outcome": "not-now"}
                     if r["identifier"] in declined
                     else {**planned[r["identifier"]],
                           "outcome": ("now" if planned[r["identifier"]]["cycle"]
                                       in batch_numbers else "not-now")}
                     for r in ordered]

    in_batch = {row["identifier"] for row in now_rows}
    proposal = {
        "generated_at": now,
        "lane": lane,
        # The LANE, not the offer: a held repo's cards are still there, and a
        # census that hid them would say the work had gone away.
        "population": len(in_lane),
        "census": census(in_lane),
        # …and what was actually put in front of the reader (DRE-3403).
        "held_repos": holds,
        "offered": len(cards),
        "held_blockers": [row for row in blocked_by_held(cards, in_lane,
                                                         held_repos)
                          if row["identifier"] in in_batch],
        "capacity": capacity,
        "cycle_days": cycle_days(cycles),
        # Accepted, and a receipt of nothing (DRE-4725): no card is held back
        # for its age, so the count is always 0 and there is no line to print.
        # Both keys stay so every reader of the proposal keeps its shape.
        "window_days": window_days,
        "older_than_window": {"days": window_days, "cards": 0, "line": ""},
        "batch": {"cycles": batch_numbers, "cards": len(now_rows)},
        "repo_order": [r for r in _repo_rank(cards, repo_priority)],
        "sequence": sequence_rows,
        "outcomes": {"now": now_rows, "not-now": later_rows, "dead": dead},
        "collisions": collisions,
        "unhonoured_constraints": broken,
        "unstated_supersessions": unstated,
        # Every Cancel the guard refused, wherever the card stands (DRE-5309,
        # DRE-7973) — `[]` on a morning with none. Not in the id's digest: the lists are.
        "cancels_refused": refused,
    }
    # The fourth list (DRE-6665), only when the rules ran: a proposal built
    # without `readiness` keeps the three lists it always had. Not in the id's
    # digest — a Not ready card is in neither list an approval moves.
    if readiness is not None:
        proposal["outcomes"][NOT_READY] = unready
    # What the check's sweep read and moved, and every Cancel row DRE-4727's
    # walk would not have put in the batch cycles — a `Superseded by:` or
    # ranked-read row it would have left waiting, a card only the sweep read,
    # and a recorded Move to Cancel, which never held a slot (DRE-7973).
    # Written when the check ran, so a proposal built without one keeps the
    # shape it had. Not in the id's digest: the Cancel list is.
    if checked:
        swept = list(verified.get("swept") or [])
        verdict_of = {r["identifier"]: r.get("verdict")
                      for r in verified.get("cards") or []
                      if r.get("list") == "sweep"}
        moved = {d["identifier"] for d in dead
                 if d["source"] == DEAD_FROM_CHECK}
        proposal["sweep"] = {
            "read": len(swept),
            "to_cancel": sum(1 for i in swept if i in moved),
            "unread": sum(1 for i in swept if verdict_of.get(i) == "unread"),
            "outside_batch": [d["identifier"] for d in dead
                              if d["identifier"] not in in_batch_before
                              and (d["source"] != DEAD_FROM_CHECK
                                   or d["identifier"] in swept)],
        }
    # The CEO's earlier answers, said on the page (DRE-4966) — and absent when
    # there are none, so a thread with no per-card marker proposes exactly
    # what it did before.
    if left_out:
        proposal["excluded_before"] = left_out
    if held_cards:
        proposal["held_before"] = sorted(held_cards, key=_card_sort_key)
    if unreadable_decisions:
        proposal["unreadable_decisions"] = list(unreadable_decisions)
    # The Bug cards waiting for a confirmed level (DRE-9970) — absent when
    # there are none, so a morning with no such bug proposes what it did.
    if waiting_level:
        proposal["bug_level_waiting"] = sorted(waiting_level,
                                               key=_card_sort_key)
    # The holds waiting on a card or a date, and the ones met this morning
    # (DRE-7826) — each absent when there is none, so a morning with neither
    # proposes exactly what it did before. `hold_lanes` is the state of each
    # card a waiting hold names, None where it could not be read.
    if waiting:
        proposal["held_until"] = [
            {key: h.get(key) for key in ("identifier", "hold_until_card",
                                         "hold_until_date", "why")}
            for h in waiting.values()]
        proposal["hold_lanes"] = {h["hold_until_card"]: h.get("lane")
                                  for h in waiting.values()
                                  if h.get("hold_until_card")}
    if met:
        proposal["back_on_offer"] = met
    # What the memory read and why each card is off the offer or back on it
    # (DRE-7824): the excluded cards this lane holds, and the put-back cards
    # it holds — a reason for a card nobody would see here is not said.
    if memory is not None:
        reasons = dict(excluded_reasons or {})
        back = dict(put_back or {})
        rewritten = dict(rewritten_back or {})
        lane_ids = {c["identifier"] for c in in_lane}
        proposal["memory"] = memory
        proposal["excluded_reasons"] = {c: reasons[c] for c in left_out
                                        if c in reasons}
        proposal["put_back"] = {c: back[c] for c in sorted(back, key=_card_sort_key)
                                if c in lane_ids}
        proposal["rewritten_back"] = {
            c: rewritten[c] for c in sorted(rewritten, key=_card_sort_key)
            if c in lane_ids}
    # The priorities ranked as Medium, and the ones not read (DRE-5307), off
    # the cards `groom_priority.annotate` marked — absent when there are none,
    # so a morning with neither proposes exactly what it did before.
    stale = stale_priority_rows(cards)
    if stale:
        proposal["stale_priorities"] = stale
    unread = priorities_unread(cards)
    if unread:
        proposal["priorities_unread"] = unread
    proposal["deprioritised"] = _deprioritised(proposal)
    proposal["judgement"] = _annotate(proposal, judgement, verdicts,
                                      declined=declined,
                                      not_ready=set(not_ready))
    # A rejected Cancel stays on the Planning list with the reason named
    # (DRE-4966): its Why is the rejection, whoever else wrote one.
    for rows in (proposal["outcomes"]["now"], proposal["outcomes"]["not-now"],
                 proposal["sequence"]):
        for row in rows:
            if row["identifier"] in check_keep:
                row["reason"] = defang_reason(check_keep[row["identifier"]])[0]
    # …and a refused Cancel's Why is the refusal (DRE-5309), on the same rows.
    said = {r["identifier"]: r["refusal"] for r in refused}
    for rows in (proposal["outcomes"]["now"], proposal["sequence"]):
        for row in rows:
            if row["identifier"] in said:
                row["reason"] = said[row["identifier"]]
    # …and a bug waiting for its level says that, whatever the read said
    # about it (DRE-9970).
    for rows in (proposal["outcomes"]["not-now"], proposal["sequence"]):
        for row in rows:
            if row["identifier"] in waiting_level:
                row["reason"] = (f"{HELD_BEFORE_WORDS} — {BUG_LEVEL_WAITING}"
                                 if row["identifier"] in held_cards
                                 else BUG_LEVEL_WAITING)
    # `proposed ∩ unranked = ∅`, checked on the thing that was actually built
    # rather than trusted from the filter above (DRE-3544).
    assert_disjoint(proposal)
    # LAST, and deliberately after the annotation: `proposal_id` digests the
    # two lists' cards, positions and (Planning's) cycles and NOTHING else, so
    # a reason that reads differently on a re-run cannot retire a CEO approval
    # of the same lists (DRE-3150's contract, DRE-4727's second list; the same
    # sha-binding idea the merge gate uses).
    proposal["id"] = proposal_id(proposal)
    return proposal


def stale_priority_rows(cards: list[dict]) -> list[dict]:
    """One row per card ranked as Medium for a stale priority (DRE-5307),
    longest-standing first."""
    rows = [{"identifier": c["identifier"], **{k: c["priority_stale"][k] for k
             in ("priority", "set_at", "days")}}
            for c in cards if c.get("priority_stale")]
    return sorted(rows, key=lambda r: (-r["days"],
                                       _card_sort_key(r["identifier"])))


def priorities_unread(cards: list[dict]) -> dict:
    """`{why: [ids]}` — the candidates that kept their priority because they
    were not read (DRE-5307)."""
    out: dict = {}
    for c in cards:
        if c.get("priority_unread"):
            out.setdefault(c["priority_unread"], []).append(c["identifier"])
    return {why: sorted(ids, key=_card_sort_key)
            for why, ids in sorted(out.items())}


# --------------------------------------------------------------------------- #
# the judgement, written onto the rows                                         #
# --------------------------------------------------------------------------- #


def declined_cards(verdicts: dict | None, problem: str | None) -> set:
    """The cards THE READ ITSELF refused to place (DRE-3544).

    The `unranked` cards of a run that ranked something — the five of
    `f673bfefa340`, one of which the rules batched anyway.

    **A run carrying a `problem` declined nothing.** `problem` is set on
    exactly the paths where no card in the population was ranked — no model
    could be chosen, the call never answered, the answer could not be read —
    and every card is `unranked` by default there. The proposal falls back to
    the rules exactly as it did before the read existed, and the page says so
    above the batch. Reading that list as refusals would empty the batch on
    the one path where the groomer most needs to propose something.
    """
    if problem:
        return set()
    return {identifier for identifier, verdict in (verdicts or {}).items()
            if verdict.outcome == "unranked"}


def assert_disjoint(proposal: dict) -> None:
    """`proposed ∩ unranked = ∅`, or refuse the proposal (DRE-3544).

    The two lists say opposite things about a card — *this is in the batch you
    are approving* and *nobody could place this* — and the drain reads the
    first while the CEO reads both. Asserted rather than repaired: the removal
    happens in `propose`, where the batch is made, so anything left here is a
    defect in a later change and dropping the row quietly would hide it.

    Called twice on purpose, at the two moments the batch becomes real: at the
    end of `propose`, and in `proposal_comment` — the one writer of the batch
    table a drain parses, whatever built the dict it is handed.

    Recomputed off the written proposal rather than trusted from the filter in
    `propose`: two derivations of one rule that disagree is exactly the bug
    this refuses.

    And the outcome lists are pairwise disjoint (DRE-6665): `now`, `not-now`,
    `dead`, `not-ready` and `rewrite` (DRE-6666) each say something different
    about a card, and a card on two of them is a card the page says two
    things about.
    """
    block = proposal.get("judgement") or {}
    lists = {name: {row["identifier"] for row in
                    (proposal["outcomes"].get(name) or [])}
             for name in ("now", "not-now", "dead", NOT_READY, REWRITE)}
    for a, b in itertools.combinations(lists, 2):
        twice = sorted(lists[a] & lists[b], key=_card_sort_key)
        if twice:
            raise ProposalContradiction(
                f"{_plural(len(twice), 'card')} would be listed both "
                f"`{a}` and `{b}`: {', '.join(twice)}")
    batch = {row["identifier"] for row in proposal["outcomes"]["now"]}
    # `declined_cards` says why a `problem` run declines nothing. The page for
    # one of those says, above the batch, that every card below is placed by
    # the rules alone.
    unranked = (set() if block.get("problem")
                else set(block.get("unranked") or ()))
    both = sorted(batch & unranked, key=_card_sort_key)
    if both:
        raise ProposalContradiction(
            f"{_plural(len(both), 'card')} would be proposed and reported as "
            f"one the read could not place: {', '.join(both)}")
    # …and a bug waiting for its level is never proposed (DRE-9970).
    waiting = sorted(batch & set(proposal.get("bug_level_waiting") or ()),
                     key=_card_sort_key)
    if waiting:
        raise ProposalContradiction(
            f"{_plural(len(waiting), 'card')} would be proposed while "
            f"{BUG_LEVEL_WAITING}: {', '.join(waiting)}")


def _verdicts_of(judgement) -> dict | None:
    """The `{id: Verdict}` map out of whatever `propose` was handed.

    A `groom_judgement.Judgement` carries the receipt beside the verdicts and
    is what the CLI passes; a bare mapping is the contracted `judge()` return,
    so both work and neither needs a wrapper at the call site.
    """
    if judgement is None:
        return None
    return getattr(judgement, "verdicts", judgement) or {}


def _showable(text: str | None) -> bool:
    """Is this fit to put in front of the CEO?

    ONE guard, `planning_escalation.refusal` — the same seam the planner's
    escalation goes through, because this text is written by a model and the
    CEO reads outcomes and risk, never code.
    """
    return bool(text) and planning_escalation.refusal(text) is None


def _rules_reason(outcome: str, row: dict) -> str:
    """Why the RULES put this card where they put it. Plain English, ours."""
    if outcome == "dead":
        return f"superseded by {row.get('superseded_by')}"
    if outcome == "now":
        if row.get("held"):
            return (f"{HELD_BEFORE_WORDS}, so it is ranked after every "
                    f"card that was not — position {row['position']}")
        band = BAND_LABELS.get(row.get("band"))
        if row.get("serves"):
            # Placed by the in-flight key (DRE-6664), naming the epic it serves.
            marked = f", marked {band}" if band else ""
            return (f"in flight — serves {row['serves']} (In Progress){marked}, "
                    f"position {row['position']}")
        opened = f"marked {band}" if band else "newest first"
        return f"in the batch by the rules — {opened}, position {row['position']}"
    return (f"wanted, and this batch was full — it is reconsidered in cycle "
            f"{row.get('reconsidered_in')}")


def bug_batch_words(batch: dict) -> str:
    """What a bug unit's row says first (DRE-9970): that it is batched with
    the other bugs of its repo, and how many there are."""
    return (f"batched with the other bugs of {batch['repo']} — "
            f"{_plural(batch['size'], 'bug')}, P3 first, then P4, then P5")


def _rules_trigger(row: dict) -> str:
    """What brings a deferred card back. Always present, because "later" with
    no trigger is "no" wearing a softer word."""
    return f"when cycle {row.get('reconsidered_in')} opens"


def _mark(outcome: str, row: dict, verdict, *, withheld: list,
          declined: bool = False) -> dict:
    """The five fields DRE-3150 and DRE-3764 put on every row: reason, trigger,
    evidence, judged, reasons.

    Every one of them that a model wrote passes `_showable` first. A refused
    REASON is replaced with the contract's exact sentence and the card is
    listed in `withheld`; a refused trigger falls back to the rules' own, and
    refused evidence is dropped to None — a ranked-read Cancel whose evidence
    cannot be shown is refused in `propose` and is a batch row here (DRE-7241),
    its pointer still counted in `withheld`, and the run log holds the text
    nobody could put on the page. A refused LABELLED reason is dropped and the
    card is listed in `withheld` too, and nothing stands in for it: a label
    with a sentence about the guard under it reads as an answer, and the whole
    point of the five is that the reader can tell what was said from what was
    not.

    `declined` is `propose`'s own answer to "did the READ refuse this card"
    (DRE-3544) — the one place that question is decided, so a row taken out of
    the batch and a row given no trigger are the same rows by construction.
    """
    identifier = row.get("identifier")
    # A card its OWN DESCRIPTION condemned was never placed by the read: the
    # declaration a person wrote outranks it, and the reason has to say what
    # superseded it rather than that a model could not rank it.
    # The same for a card the check found done: the evidence was read, not
    # judged (DRE-4966). And for a person's recorded Move to Cancel: a
    # decision already made is never re-judged (DRE-7826).
    if outcome == "dead" and row.get("source") in (DEAD_FROM_LINE,
                                                    DEAD_FROM_CHECK,
                                                    DEAD_FROM_RECORD):
        verdict = None
    judged = verdict is not None and verdict.outcome != "unranked"
    if outcome == "dead":
        return _cancel_mark(row, verdict, judged, withheld=withheld)
    reason = (verdict.reason if verdict is not None
              else _rules_reason(outcome, row))
    if not _showable(reason):
        if verdict is not None and verdict.outcome == "unranked":
            # The unranked sentence is ours and always showable; anything else
            # here is a model's words, refused.
            reason = verdict.reason
        else:
            withheld.append(identifier)
            reason = WITHHELD_REASON
    # A batch row the in-flight key placed says so whatever wrote its reason
    # (DRE-7397): the rules' reason already opens with the mark, and a
    # model's is prefixed with it, so the page shows why the unit went first.
    if (outcome == "now" and verdict is not None and row.get("serves")
            and not row.get("held")):
        reason = f"in flight — serves {row['serves']} (In Progress) — {reason}"
    # A bug unit's row says it is batched with the other bugs of its repo, and
    # how many, whatever wrote the rest of its reason (DRE-9970).
    if row.get("bug_batch") and not declined:
        reason = f"{bug_batch_words(row['bug_batch'])} — {reason}"

    trigger = None
    # A declined card is out of the batch (DRE-3544) and names NO trigger: it
    # is not a deferral somebody scheduled, and the rules' fallback here would
    # invent one ("when cycle N opens") for a card no cycle is waiting on.
    # `_render_not_now` lists only the rows that carry a trigger, so it is
    # reported once, under "Could not rank — needs a person", where what it is
    # owed — a person — is what the section says.
    if outcome == "not-now" and not declined:
        trigger = verdict.pointer if (judged and verdict.outcome == "not-now") \
            else None
        if trigger is not None and not _showable(trigger):
            withheld.append(identifier)
            trigger = None
        trigger = trigger or _rules_trigger(row)

    # The labelled reasons, and only on a card that is actually IN the batch —
    # a `now` the cap moved to `not-now` is not a card the section renders, so
    # its labels are not shown and not guarded (DRE-3764).
    reasons = {}
    # A `likely-done` in the batch is a refused Cancel (DRE-7241): the pointer
    # the guard refused is still a reason withheld, and counted as one.
    if (outcome == "now" and judged and verdict.outcome == "likely-done"
            and not _showable(verdict.pointer)):
        withheld.append(identifier)
    if outcome == "now" and judged:
        for label, text in (verdict.reasons or {}).items():
            if _showable(text):
                reasons[label] = text
            else:
                withheld.append(identifier)

    return {"reason": reason, "trigger": trigger, "evidence": None,
            "judged": judged, "reasons": reasons}


def _cancel_mark(row: dict, verdict, judged: bool, *, withheld: list) -> dict:
    """The marks on a Cancel row, whose reason is ONE line (DRE-4727).

    The line the CEO reads in the Cancel table and the drain later writes onto
    the card when he agrees, so it is the thing that makes the call checkable:
    `superseded by DRE-N` off the description's own line, or the evidence the
    ranked read named — the superseding card, the merged pull request, the
    decision. The model's `reason` field is not it: "the work already
    happened" names nothing anyone can check. Evidence the plain-English guard
    refuses is replaced with the contract's exact sentence and counted in
    `withheld`, so the reason is never empty.

    And it ends with each of the row's proof lines (DRE-7241,
    `proof_reason`), so what the CEO is asked to agree with is on the row
    itself. `propose` refuses a ranked-read Cancel whose pointer the guard
    would withhold, so the withheld sentence is no longer a Cancel's reason.
    """
    proof = row.get("proof")
    if row.get("source") == DEAD_FROM_LINE:
        return {"reason": proof_reason(_rules_reason("dead", row), proof),
                "trigger": None, "evidence": None, "judged": False,
                "reasons": {}}
    if row.get("source") == DEAD_FROM_CHECK:
        # The evidence the check read, already through the plain-English
        # guard in `groom_verify` and defanged in `propose`.
        return {"reason": proof_reason(row.get("check_reason")
                                       or WITHHELD_REASON, proof),
                "trigger": None, "evidence": row.get("check_reason"),
                "judged": False, "reasons": {}}
    if row.get("source") == DEAD_FROM_RECORD:
        # The person's decision, as `propose` wrote it (DRE-7826). Never
        # `_rules_reason`, which names a `superseded_by` this row has not.
        return {"reason": proof_reason(row.get("record_reason"), proof),
                "trigger": None, "evidence": row.get("record_reason"),
                "judged": False, "reasons": {}}
    evidence = (verdict.pointer
                if judged and verdict.outcome == "likely-done" else None)
    if evidence is not None and not _showable(evidence):
        withheld.append(row.get("identifier"))
        evidence = None
    return {"reason": proof_reason(evidence or WITHHELD_REASON, proof),
            "trigger": None, "evidence": evidence, "judged": judged,
            "reasons": {}}


def proof_reason(reason: str | None, proof) -> str:
    """`reason`, ending with each of the Cancel row's proof lines
    (`proof_line`, DRE-7241) — one line, the Reason cell's.

    A line the reason already carries is not written twice, so the verify
    agent's reason (`groom_verify_agent.cancel_reason`, which ends with its
    proof lines already) is returned as it is, and so is any reason this has
    already been through. A reason that is nothing but one item's quote is
    said once, by its proof line. What this adds is defanged with the rest
    of the line; a reason it adds nothing to is returned unchanged."""
    said = " ".join(str(reason or "").split())
    items = [item for item in proof or [] if isinstance(item, dict)]
    quotes = {" ".join(str(item.get("quote") or "").split())
              for item in items}
    keep = bool(said) and said not in quotes
    missing = [line for line in (proof_line(item) for item in items)
               if line not in said]
    if keep and not missing:
        return reason
    parts = ([said] if keep else []) + list(dict.fromkeys(missing))
    return defang_reason("; ".join(parts))[0] if parts else (reason or "")


def _annotate(proposal: dict, judgement, verdicts: dict | None, *,
              declined: set | frozenset = frozenset(),
              not_ready: set | frozenset = frozenset()) -> dict:
    """Write the reason, trigger, evidence and judged flag onto every row, and
    return the proposal's `judgement` block.

    One pass over one map, so a card's reason is the same string in
    `sequence`, in `outcomes` and in the rendered proposal — three copies of a
    reason is three chances for them to disagree.

    It walks `now`, `not-now` and `dead` only: a Not ready row (DRE-6665)
    carries the rule's own reason and condition and is never marked here.
    `not_ready` is the cards the readiness rules held — none of them is listed
    as `unranked`, because each is a Not ready row and not a `could not rank`
    one, whatever the read said about it.
    """
    import groom_readiness

    context: dict = {}
    for row in proposal["outcomes"]["now"]:
        context[row["identifier"]] = ("now", row)
    for row in proposal["outcomes"]["not-now"]:
        context[row["identifier"]] = ("not-now", row)
    for row in proposal["outcomes"]["dead"]:
        context[row["identifier"]] = ("dead", row)

    withheld: list = []
    marks = {
        identifier: _mark(outcome, row,
                          (verdicts or {}).get(identifier), withheld=withheld,
                          declined=identifier in declined)
        for identifier, (outcome, row) in context.items()
    }
    for rows in (proposal["outcomes"]["now"], proposal["outcomes"]["not-now"],
                 proposal["outcomes"]["dead"], proposal["sequence"]):
        for row in rows:
            row.update(marks.get(row["identifier"], {}))
    for row in proposal["outcomes"]["dead"]:
        row.setdefault("source", DEAD_FROM_LINE)
    for row in proposal["sequence"]:
        if row.get("outcome") == "dead":
            row["source"] = next(
                (d.get("source") for d in proposal["outcomes"]["dead"]
                 if d["identifier"] == row["identifier"]), DEAD_FROM_LINE)

    unranked = sorted({identifier for identifier, v in (verdicts or {}).items()
                       if v.outcome == "unranked"
                       and identifier not in not_ready}, key=_card_sort_key)
    return {
        "enabled": verdicts is not None,
        "calls": int(getattr(judgement, "calls", 0) or 0),
        "model_asked": getattr(judgement, "asked", None),
        "model_answered": getattr(judgement, "answered", None),
        "receipt": planning_classify.model_receipt(
            getattr(judgement, "asked", None),
            getattr(judgement, "answered", None)),
        "pack": getattr(judgement, "pack", None) or _EMPTY_PACK(),
        "unranked": unranked,
        "withheld": sorted(dict.fromkeys(withheld), key=_card_sort_key),
        "problem": getattr(judgement, "problem", None),
        # What the one call cost (DRE-3259). `output_budget` is the `max_tokens`
        # it was made with — 0 under `--no-judgement` and whenever no call was
        # made — and `truncated` is the ANSWER being cut at that budget. NOT
        # `pack["truncated"]`, which is the list of context-pack sections that
        # were capped: two facts, two types, and neither is read for the other.
        "output_budget": int(getattr(judgement, "output_budget", 0) or 0),
        "truncated": bool(getattr(judgement, "truncated", False)),
        # What the read DID with the population (DRE-3331): how many cards it
        # ranked, and why every other one is unranked — the model said so, the
        # answer never reached it, the line was garbled, the ceiling dropped
        # it. `unranked` above lists the cards; this says which of those four
        # facts each count is, because the per-card reason reads the same for
        # all of them. `continuations` is how many times the CLI carried the
        # answer into a fresh request; the pieces were joined before parsing.
        "ranked": int(getattr(judgement, "ranked", 0) or 0),
        "accounting": dict(getattr(judgement, "accounting", None) or {}),
        "continuations": int(getattr(judgement, "continuations", 0) or 0),
        # How many `now` verdicts carry no `depends on` line at all (DRE-6665):
        # what the readiness rule that reads that line could not see. A
        # diagnostic of the read, shown so the gap is visible every morning —
        # never a measure of the rule.
        "depends_on_missing": groom_readiness.depends_on_missing(verdicts),
    }


def _EMPTY_PACK() -> dict:
    """The pack summary of a run that read no pack — the same keys on both
    paths, so the sibling cards parse one shape, and every section UNKNOWN.

    Not zeros: a run holding no pack knows nothing about what is in flight, and
    a zero would say it asked and found nothing (DRE-3329).
    """
    out = {name: None for name in groom_context.SECTIONS}
    out["truncated"] = []
    out["cuts"] = {}
    out["unread"] = sorted(groom_context.SECTIONS)
    return out


def _deprioritised(proposal: dict) -> list[dict]:
    """Which repos are waiting, and roughly how long — derived from the
    sequence, not asserted by hand. Portico first means agent-bureau and
    bureau-pipeline wait, and that is said out loud rather than discovered by
    someone expecting their card to move."""
    in_batch = {row["repo"] for row in proposal["outcomes"]["now"]}
    first_cycle = min(proposal["batch"]["cycles"], default=0)
    days = proposal["cycle_days"]
    rows = []
    waiting: dict[str, list[int]] = {}
    for row in proposal["outcomes"]["not-now"]:
        # A card the read declined has no cycle to wait for — it is reported
        # under "Could not rank", not as a repo that waits.
        if row["repo"] in in_batch or row["reconsidered_in"] is None:
            continue
        waiting.setdefault(row["repo"], []).append(row["reconsidered_in"])
    for repo, numbers in waiting.items():
        starts = min(numbers)
        rows.append({
            "repo": repo,
            "cards": len(numbers),
            "first_cycle": starts,
            "weeks": round((starts - first_cycle) * days / 7),
        })
    return sorted(rows, key=lambda r: (-r["cards"], r["repo"]))


def proposal_id(proposal: dict) -> str:
    """A digest of BOTH LISTS — their cards, their order and the batch's cycles.

    The id is what an approval names, so an approval binds to a batch the way a
    critic verdict binds to a head sha: re-run the groomer after the population
    moves and the id changes, which retires the old approval instead of letting
    it authorise a batch nobody read.

    Since DRE-4727 an approval also cancels the Cancel list, so the list is in
    the digest — identifier and position, never the reason, for the same
    reason no `Why` cell ever was: a reason that reads differently on a re-run
    must not retire an approval of the same lists. Written only when there is
    a Cancel list, so a proposal with none keeps the id it always had.

    The Not ready list (DRE-6665) and the Rewrite first list (DRE-6666) are
    not in it: an approval moves neither, and a rewrite row that reads
    differently on a re-run must retire no approval.
    """
    body = {
        "lane": proposal["lane"],
        "batch": [[r["identifier"], r["position"], r["cycle"]]
                  for r in sorted(proposal["outcomes"]["now"],
                                  key=lambda r: r["position"])],
    }
    cancel = [[r["identifier"], r.get("position")]
              for r in sorted(proposal["outcomes"].get("dead") or [],
                              key=lambda r: r.get("position") or 0)]
    if cancel:
        body["cancel"] = cancel
    payload = json.dumps(body, sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()[:12]


def decision_comment(tag: str, pid: str, *, card: str | None = None,
                     reason: str | None = None) -> str:
    """ONE writer for the whole decision vocabulary (DRE-3370).

    `🧺 <tag>: <id>[ DRE-N][ — <reason>]`. The console writes these, the CEO
    writes them by hand, and `decision_match` reads them back — so the shape
    lives here once rather than in a writer and a reader that drift.
    """
    line = f"{MARK} {tag}: {pid}"
    if card:
        line += f" {card}"
    if reason:
        line += f" — {reason}"
    return line


def approval_comment(pid: str) -> str:
    return decision_comment(APPROVAL_TAG, pid)


def proposal_comment(proposal: dict) -> str:
    # The last gate before the batch table the drain parses exists as text
    # (DRE-3544). Every posting path comes through here.
    assert_disjoint(proposal)
    return (f"{MARK} {PROPOSAL_TAG}: {proposal['id']}\n\n"
            + render_proposal(proposal))


# The same anchoring as the approval line below, for the same reason: a comment
# that mentions the marker mid-sentence is prose ABOUT a proposal, not one.
_PROPOSAL_LINE = re.compile(rf"^\s*(?:{MARK}\s*)?{PROPOSAL_TAG}\s*:\s*([0-9a-f]{{6,}})")


def body_digest(description: str | None) -> str:
    """The first twelve hex characters of the SHA-256 of a card's description
    (DRE-6666) — what a drafted rewrite was written against. The verify read
    digests the description it saw, and `post` the one the card carries now:
    equal, and the standing draft still rewrites the body it would replace."""
    return hashlib.sha256((description or "").encode("utf-8")).hexdigest()[:12]


def rewrite_draft_comment(pid: str, digest: str, draft: str) -> str:
    """The ONE renderer of a drafted rewrite (DRE-6666): the marker line, a
    blank line, then the draft verbatim through `sanitize_body`. The draft is
    the agent's text about card text, so a fence-shaped line in it is
    defanged; nothing else is changed, because the CEO accepts it as is."""
    return (f"{MARK} {REWRITE_DRAFT_TAG}: {pid} body={digest}\n\n"
            + sanitize_untrusted.sanitize_body(draft))


# Anchored at the start of the comment, as every marker here is read: a draft
# line quoted mid-comment is prose about a draft, not one.
_REWRITE_DRAFT_LINE = re.compile(
    rf"^\s*(?:{MARK}\s*)?{REWRITE_DRAFT_TAG}\s*:\s*([0-9a-f]{{6,}})"
    rf"\s+body=([0-9a-f]{{12}})\b")


def standing_draft(records: list[dict], digest: str) -> dict | None:
    """The newest draft on the card that still rewrites its body — a
    `groom-rewrite-draft` comment the pipeline's own identity wrote whose
    `body=` digest is `digest`, whatever proposal id it names — or None.

    Only the pipeline's own comments count (`authored_by_pipeline`): a
    draft-shaped comment anybody else wrote is not a draft, so it can neither
    stand in for one nor stop one being posted."""
    for record in reversed(records):
        if not record.get("authored_by_pipeline"):
            continue
        match = _REWRITE_DRAFT_LINE.match(record.get("body") or "")
        if match and match.group(2) == digest:
            return record
    return None


#: The drain's read of an accepted card's description (DRE-6667), kept on
#: Linear: it reads the description it then rewrites. `post`'s read of a
#: Rewrite first card's description reads through the door (DRE-9313).
DESCRIPTION_QUERY = """query($id: String!) { issue(id: $id) { description } }"""


# The first line of `rewritten_note`, read back by the drain (DRE-10530):
# the proposal id it was written under and the draft's own proposal id.
_REWRITTEN_LINE = re.compile(
    rf"^\s*(?:{MARK}\s*)?{REWRITTEN_TAG}\s*:\s*([0-9a-f]{{6,}})"
    rf"\s+from draft\s+([0-9a-f]{{6,}})\b")


def _draft_text(body: str) -> str:
    """The draft itself off a `groom-rewrite-draft` comment: everything after
    its marker line and the blank line under it."""
    _, _, rest = (body or "").lstrip().partition("\n")
    return rest[1:] if rest.startswith("\n") else rest


def resumed_draft(records: list[dict], pid: str,
                  description: str) -> dict | None:
    """`{"resumed": True, "draft_pid"}` when a drain of proposal `pid` already
    wrote this card's draft (DRE-10530), else None.

    Both halves read off the card's own thread, and only what the pipeline's
    own identity wrote counts: a `🧺 groom-rewritten: <pid> from draft
    <draft id>` note, and the description equal to the draft text of the
    `groom-rewrite-draft` comment for `<draft id>`. A note whose description
    is not that draft is a drain stopped between the note and the write —
    not resumed, so the card is rewritten as it would have been."""
    current = (description or "").strip()
    if not current:
        return None
    noted = []
    for record in records:
        if not record.get("authored_by_pipeline"):
            continue
        match = _REWRITTEN_LINE.match(record.get("body") or "")
        if match and match.group(1) == pid:
            noted.append(match.group(2))
    for draft_pid in reversed(noted):
        for record in records:
            if not record.get("authored_by_pipeline"):
                continue
            match = _REWRITE_DRAFT_LINE.match(record.get("body") or "")
            if (match and match.group(1) == draft_pid
                    and _draft_text(record["body"]).strip() == current):
                return {"resumed": True, "draft_pid": draft_pid}
    return None


def accepted_draft(lops, identifier: str,
                   pid: str | None = None) -> dict | None:
    """The draft the drain writes over an accepted card's body (DRE-6667):
    `{"draft", "draft_pid", "previous"}`, or None when there is none — or,
    given the approved proposal's id `pid`, `{"resumed": True, "draft_pid"}`
    when a drain of that proposal already wrote the card's draft and was
    stopped before it moved the card (`resumed_draft`, DRE-10530), checked
    before the standing draft is looked for.

    Two reads, and nothing written: the card's current description, and its
    WHOLE thread, for the newest `groom-rewrite-draft` the pipeline's own
    identity wrote whose `body=` digest is that description's
    (`standing_draft`), whatever proposal id it names — so the draft was
    written against the body it replaces. A draft-shaped comment anybody
    else wrote is data, not a draft (`standards/untrusted-content.md`): if
    the drain took it, the CEO's acceptance would make a stranger's text the
    card's specification. An empty draft is no draft either — writing it
    would blank the card."""
    issue = (lops.gql(DESCRIPTION_QUERY, {"id": identifier})
             or {}).get("issue") or {}
    previous = issue.get("description") or ""
    records = join_lists(lops.comment_records(identifier, whole_thread=True))
    if pid:
        resumed = resumed_draft(records, pid, previous)
        if resumed:
            return resumed
    found = standing_draft(records, body_digest(previous))
    if found is None:
        return None
    body = found.get("body") or ""
    draft = _draft_text(body)
    if not draft.strip():
        return None
    return {"draft": draft,
            "draft_pid": _REWRITE_DRAFT_LINE.match(body).group(1),
            "previous": previous}


def rewritten_note(pid: str, draft_pid: str, previous_body: str) -> str:
    """The ONE renderer of the note on a card whose accepted draft the drain
    writes (DRE-6667): `🧺 groom-rewritten: <proposal id> from draft <draft's
    proposal id>`, then the body the card carried, verbatim under `## Body
    before the rewrite`, so nothing is lost. Posted BEFORE the description
    changes."""
    return (f"{MARK} {REWRITTEN_TAG}: {pid} from draft {draft_pid}\n\n"
            f"The CEO accepted the drafted rewrite of this card on proposal "
            f"`{pid}`, so the drain wrote the draft posted under proposal "
            f"`{draft_pid}` as the card's description. The body it replaced "
            f"follows, verbatim.\n\n"
            f"## Body before the rewrite\n\n"
            f"{previous_body or '(the card had no description)'}\n")


def already_proposed(proposal: dict, records: list[dict]) -> bool:
    """Is THIS batch already proposed on the card?

    And, when the proposal lists decisions it could not read, is there a page
    with this id that lists them too (DRE-6642)? A marker that names no card
    changes neither list, so the id stays the same — and if this answered yes
    off the id alone, the section would never reach the card. A second page
    with the same id is what lists them; `standing_decisions` starts counting
    again from it, so the next run's proposal lists nothing and is a repeat.
    """
    pid = proposal["id"]
    quoted = _quoted(proposal.get("unreadable_decisions") or [])
    for record in records:
        body = (record.get("body") or "").strip()
        match = _PROPOSAL_LINE.match(body)
        if match and match.group(1) == pid and all(q in body for q in quoted):
            return True
    return False


def post_proposal(lops, card: str, proposal: dict,
                  records: list[dict] | None = None) -> bool:
    """Post the proposal to `card` unless the same batch is already there.

    A retried `propose` must write nothing (vendor boundary Q3), and `--post` is
    how the tool is actually run — `docs/groomer.md` documents that command and
    `groomer.yml` passes `--post` whenever the `card` input is set. Linear's
    `commentCreate` carries no idempotency key, so without this read a
    re-dispatch after a crash (what `self-medic.yml` retries) posts a second
    copy of the same proposal and the thread collects one per retry.

    The proposal id is a digest of the batch's own contents, so "already
    proposed" is decidable from the thread — and a population that MOVED
    produces a different id and posts, because a retry that writes nothing must
    not become a groomer that cannot say anything new. The read is
    `comment_records`' last 50 comments; a proposal that has scrolled out of it
    is posted again. The DRAIN reads the whole thread instead (DRE-3370) — it
    has to, because the approval is the oldest of a card's decisions — and the
    two differ on purpose: a duplicate proposal costs a comment, while a missed
    approval costs a batch.

    One exception to "same id, nothing posted" (DRE-6642): a proposal that
    lists decisions it could not read is posted again under the same id
    unless a page with that id already lists them — see `already_proposed`.
    The second page carries the same lists, so an approval of the id means
    the same batch on either page, and the drain reads the first it finds.

    `records` is that same read, already in the caller's hand: `main` reads the
    thread once to find the decline this proposal answers (DRE-3373) and passes
    it here rather than asking Linear for the same fifty comments twice. Absent,
    the read happens here exactly as it always did — the idempotence rule is
    untouched either way.

    AND NOT AT ALL FOR AN EMPTY BATCH (DRE-3712). A proposal of nothing asks
    for a decision nobody has to make, and the console reads the marker rather
    than the page: `🧺 groom-proposal: 2b10ecfb36f6` — 0 of 0 cards, posted on
    2026-09-04 while Intake was empty — sat in the CEO's Green Light as
    "waiting 196.9 h" until he asked about it eight days later (DRE-3708, whose
    console half stops SHOWING such a row). The refusal lives here because this
    is the one writer of the marker, so it covers the CLI, the workflow and
    every retry. The lane is still sequenced, still written to `--out` and
    still printed — an empty Intake is a fact worth reporting, just not a
    decision worth queueing.

    Empty means NEITHER list (DRE-4727): a morning with nothing for Planning
    and one card to cancel still asks the CEO something, so it is posted.
    """
    if not proposal["batch"]["cards"] and not proposal["outcomes"]["dead"]:
        print(f"the proposal is empty — no proposal posted to {card} "
              "(a proposal of 0 cards is not a decision)")
        return False
    if records is None:
        records = join_lists(lops.comment_records(card))
    if already_proposed(proposal, records):
        print(f"proposal {proposal['id']} is already on {card} — not posting again")
        return False
    lops.cmd_comment(card, proposal_comment(proposal))
    return True


# --------------------------------------------------------------------------- #
# answering the last decline (DRE-3373)                                        #
# --------------------------------------------------------------------------- #
#
# DRE-3370 gave the CEO a way to say *no, because…*. The drain honours it and
# then the reason goes nowhere: the next `propose` posts a fresh twenty-card
# page that reads exactly like the one that was turned down, with no sign
# anybody read the objection, and the CEO is left diffing two proposal comments
# by eye to find out whether the thing they complained about was fixed.
#
# So the proposal opens by answering it — the reason quoted back verbatim, and
# then what changed in this batch relative to the declined one, BY ID and
# computed from the two batch lists. Never asked of a model: a sentence a model
# wrote about a difference it did not compute can be wrong in the one place the
# CEO is deciding, and it would be wrong in the CEO's own words.

# Broad on purpose, exactly as `sanitize_untrusted.SENTINEL_RE` is broad: an
# exact match is a bypass (a different id shape, extra spacing, no emoji still
# READS as a marker), and a false positive costs a visible, harmless prefix.
_MARKER_SHAPED = re.compile(
    rf"(?:{MARK}\s*)?(?:{'|'.join(re.escape(t) for t in ALL_MARKERS)})\s*:")


def defang_reason(reason: str | None) -> tuple[str, int]:
    """The reason as it is safe to render, and how many lines were defanged.

    Card text is data (`standards/untrusted-content.md`): the reason is quoted,
    never obeyed. A line inside it shaped like one of this module's own markers
    is prefixed with `[defanged] ` rather than dropped, so a reviewer still sees
    the attempt — and per the standard a `[defanged]` line is itself the
    strongest signal the text is hostile.

    Nothing downstream reads a marker from the middle of a comment (every
    reader here anchors at the start of one), so this is depth rather than the
    only wall. It is worth having anyway: the console and any later reader of
    this page are not bound by that anchoring, and the reason is the one string
    on the page written by somebody the pipeline does not authenticate.
    """
    normalized = (reason or "").replace("\r\n", "\n").replace("\r", "\n")
    lines, defanged = [], 0
    for line in normalized.split("\n"):
        if _MARKER_SHAPED.search(line):
            lines.append(sanitize_untrusted.DEFANG_PREFIX + line)
            defanged += 1
        else:
            lines.append(line)
    return "\n".join(lines), defanged


def decline_to_answer(records: list[dict]) -> dict | None:
    """The decline this run's proposal owes an answer to — `{"id", "reason"}`.

    Four conditions, and each one exists because its absence puts a wrong
    sentence at the top of the page:

      1. **Somebody other than the pipeline wrote it.** The authorship gate the
         whole vocabulary is read under (DRE-2721, DRE-3370) — a marker the
         proposer can write is a credential the proposer can mint, and this one
         would put the proposer's own words in the CEO's mouth.
      2. **It carries the reason the marker requires.** `read_decisions` reads a
         reasonless decline as absent and this reader agrees with it: there is
         nothing to quote.
      3. **It is NEWER than the last `groom-proposal:` on the card.** That
         proposal already answered it. Answering it again puts a complaint the
         CEO made two batches ago at the top of this one.
      4. **The card carries no `groom-approved:` naming that batch.** A decline
         the CEO settled with a yes is not an open argument. This is the card's
         own rule read literally, and it is the quiet direction: at worst a
         proposal renders as it did before this existed, where the other
         reading risks re-opening an argument in the CEO's name.

    The NEWEST decline that clears all four is the one answered — the same
    "last word wins" the approval has always used.
    """
    newest_proposal = -1
    declines: list[tuple[int, str, str]] = []
    approved: set[str] = set()

    for index, record in enumerate(records):
        body = record.get("body") or ""
        if _PROPOSAL_LINE.match(body.strip()):
            newest_proposal = index
            continue
        if not _decides(record):
            continue
        approval = decision_match(APPROVAL_TAG, body)
        if approval:
            approved.add(approval.group(1))
            continue
        marker = decision_match(DECLINE_TAG, body)
        if not marker:
            continue
        reason = _REASON_TAIL.match(marker.group(2))
        if reason:
            declines.append((index, marker.group(1), reason.group(1)))

    for index, pid, reason in reversed(declines):
        if index > newest_proposal and pid not in approved:
            return {"id": pid, "reason": reason}
    return None


def answer_decline(proposal: dict, records: list[dict]) -> dict | None:
    """Attach this proposal's answer to the CEO's last open decline, or not.

    Writes `proposal["answering"]` and returns it. With nothing to answer it
    returns None and leaves the proposal object untouched — which is what makes
    "a proposal with no decline behind it renders byte for byte as today" a
    property of the data rather than a promise about the renderer.

    The proposal id is a digest of the BATCH and is computed in `propose`, so a
    paragraph about a PREVIOUS batch cannot move it and cannot retire a CEO
    approval — the same property the render has always had.
    """
    decline = decline_to_answer(records)
    if decline is None:
        return None
    reason, defanged = defang_reason(decline["reason"])
    # The declined batch, read off its own proposal comment — the list the CEO
    # was looking at when they declined, not a rebuild of it.
    declined = proposal_record(decline["id"], records)
    before = {row["identifier"] for row in (declined or {}).get("batch", [])}
    now = {row["identifier"] for row in proposal["outcomes"]["now"]}
    answering = {
        "id": decline["id"],
        "reason": reason,
        "defanged": defanged,
        # False when the declined proposal has scrolled out of the read. The
        # page then says so instead of rendering an empty diff, which would be
        # indistinguishable from "nothing changed" (console-honesty rule 2).
        "batch_read": declined is not None,
        "cards_in": sorted(now - before, key=_card_sort_key) if declined else [],
        "cards_out": sorted(before - now, key=_card_sort_key) if declined else [],
    }
    proposal["answering"] = answering
    print(f"groomer: this proposal answers the decline of batch "
          f"{decline['id']} — {len(answering['cards_in'])} card(s) in, "
          f"{len(answering['cards_out'])} card(s) out", file=sys.stderr)
    if not answering["batch_read"]:
        print(f"groomer: batch {decline['id']} is on no proposal comment in the "
              f"thread that was read — the answer names no cards in or out",
              file=sys.stderr)
    if defanged:
        # The COUNT only, never the line. Echoing hostile content into a run log
        # is the amplification `sanitize_untrusted` exists to prevent.
        print(f"groomer: the declined reason carried {defanged} marker-shaped "
              f"line(s) — defanged before rendering, and never obeyed",
              file=sys.stderr)
    return answering


def _render_answer(answering: dict) -> list:
    """The block that opens a proposal following a decline.

    Two paragraphs, and the blank line between them is load-bearing: the reason
    is rendered VERBATIM, so it may end without punctuation — a CEO writes
    `two of these cards edit Thread.tsx` — and running the next sentence onto
    the end of it reads as one mangled sentence in the CEO's own words. The
    alternative is inventing a full stop inside quoted text, which is the one
    thing "verbatim" forbids.
    """
    return [f"{ANSWER_OPENER} `{answering['id']}`:** {answering['reason']}",
            "",
            _change_sentence(answering),
            ""]


def _change_sentence(answering: dict) -> str:
    """What changed in this batch relative to the declined one, by id.

    One grammar for all four shapes — cards in, cards out, both, neither — so
    "nothing changed" is a sentence the page says out loud rather than a
    sentence it omits.
    """
    if not answering["batch_read"]:
        return ("That batch's own proposal comment is not in the thread this "
                "run read, so the difference between the two is not computed "
                "here.")
    return (f"Relative to that batch: {_side(answering['cards_in'], 'in')} "
            f"and {_side(answering['cards_out'], 'out')}.")


def _side(identifiers: list[str], word: str) -> str:
    if not identifiers:
        return f"nothing {word}"
    return (f"{_plural(len(identifiers), 'card')} {word} "
            f"({', '.join(identifiers)})")


# --------------------------------------------------------------------------- #
# the proposal, as the CEO reads it                                            #
# --------------------------------------------------------------------------- #

def cycles_named(proposal: dict) -> str:
    """The cycles this batch covers, as the page names them — `12`, `12, 13`,
    or the empty string when the batch has no cycle because it has no cards."""
    return ", ".join(str(n) for n in proposal["batch"]["cycles"])


def title_line(proposal: dict) -> str:
    """The proposal's first line, well-formed for every input (DRE-3712).

    The console keeps the other copy of this pattern
    (`console/backend/groom_proposal.py` in agent-bureau) and reads the cycle
    off this line to title the decision it shows the CEO. A batch with no cycle
    used to render `— cycle ` and nothing after it, and the reader's `\\s*`
    walked across the blank line onto the paragraph below: the Green Light row
    for the 2026-09-04 proposal read *"0 cards for cycle 0 cards of 0 in
    Intake…"* for eight days (DRE-3708).

    So the clause is written only when there is a cycle to name. A trailing
    `— cycle` with nothing behind it is the whole of the bug, and the two
    copies of the pattern change together.
    """
    cycles = cycles_named(proposal)
    head = f"# Groom proposal `{proposal['id']}`"
    return f"{head} — cycle {cycles}" if cycles else head


def render_proposal(proposal: dict) -> str:
    batch = proposal["outcomes"]["now"]
    cancel = proposal["outcomes"]["dead"]
    cycles = cycles_named(proposal)
    w = []
    add = w.append
    add(title_line(proposal))
    add("")
    # The CEO's last open decline, answered before anything else on the page
    # (DRE-3373). Absent unless `answer_decline` found one, so a proposal with
    # no decline behind it renders byte for byte as it did before that card.
    if proposal.get("answering"):
        w.extend(_render_answer(proposal["answering"]))
    # The same clause one paragraph down, omitted on the same condition — it is
    # what the runaway title actually quoted, and "proposed for cycle ," reads
    # as broken to the person deciding even when nothing parses it.
    proposed = "are proposed" + (f" for cycle {cycles}" if cycles else "")
    # Both lists, named in the sentence both readers take the lane from
    # (DRE-4727): `<N> cards of <M> in <lane> are proposed` stays the opening
    # `_LANE_LINE` and the console's copy of it read. Nothing to split, nothing
    # said — the empty page reads as it always did.
    total = len(batch) + len(cancel)
    split = (f" Of those, {len(batch)} for Planning and {len(cancel)} for "
             f"Cancel." if total else "")
    add(f"{total} cards of {proposal['population']} in {proposal['lane']} "
        f"{proposed}, in the order below.{split} Nothing moves "
        f"until you approve it.")
    add("")
    # One line, before anything else, saying what did the ranking and what it
    # read — including the two things a page that stayed silent would let pass
    # for a model's opinion: a reason the guard withheld, and an answer the
    # budget cut short (DRE-3152).
    add(_receipt_line(proposal))
    add("")
    add("**To approve:** comment `" + approval_comment(proposal["id"])
        + "` on this card. Approval moves the Planning list to Planning and "
          "the Cancel list to Canceled. Anything else — including a comment "
          "that mentions the marker — leaves both lists where they are.")
    add("")
    # The rest of the vocabulary, at the one place the CEO is deciding
    # (DRE-3370). A marker nobody is told about is a marker nobody writes —
    # least of all the Rewrite first acceptance (DRE-6667), which the console
    # has no control for and the CEO types by hand.
    add(f"**To say more than yes:** `{MARK} {DECLINE_TAG}: {proposal['id']} — "
        f"<reason>` declines the batch (the reason is required); "
        f"`{MARK} {EXCLUDE_TAG}: {proposal['id']} DRE-N` keeps a card on "
        f"either list in Intake and out of every later proposal (don't do); "
        f"`{MARK} {HOLD_TAG}: {proposal['id']} DRE-N` keeps it in Intake and "
        f"ranks it last next time (hold); "
        f"`{MARK} {ADD_TAG}: {proposal['id']} DRE-N` pulls one in, after the "
        f"batch; `{MARK} {REWRITE_ACCEPT_TAG}: {proposal['id']} DRE-N` accepts "
        f"the draft posted on card DRE-N and sends it to Planning with the "
        f"new body. One comment each, and the newest one about a card "
        f"wins. {CONSOLE_CONTROLS}")
    add("")
    add("## The population")
    add("")
    add("| Repo | Cards |")
    add("| -- | -- |")
    for repo, count in proposal["census"].items():
        add(f"| {repo} | {count} |")
    add("")
    add("## The batch, in order")
    add("")
    add(f"The Planning list — approving moves these cards to Planning. "
        f"Urgent first, then High, then everything else — newest first, "
        f"whatever repo it is in, and no card is left out for its age. Repo "
        f"order ("
        + " → ".join(proposal.get("repo_order") or [])
        + ") breaks a tie between cards of equal priority created on the same "
          "day, and decides nothing else. "
        # Said only when the key placed a card in this batch (DRE-6664), so a
        # page with none renders byte for byte as it did before.
        + ("Within a band, a card serving an epic In Progress goes first, and "
           "the rest stay newest first (the CEO's decision of 2026-10-10). "
           if any(row.get("serves") for row in batch) else "")
        + "An epic and its children are one "
          "unit — unless a collision or a recorded blocks relation says "
          "otherwise, in which case the constraint wins.")
    add("")
    # `Why` is the row's own `reason` — the model's one line on a judged row,
    # the rule's on a rules-only one. Read, never recomputed: the same string
    # is in the JSON the console and the audit read.
    add("| # | Card | Pri | Repo | Epic | Title | Why |")
    add("| -- | -- | -- | -- | -- | -- | -- |")
    for row in sorted(batch, key=lambda r: r["position"]):
        add(f"| {row['position']} | {row['identifier']} | "
            f"{BAND_LABELS.get(row.get('band'), '—')} | {row['repo']} | "
            f"{row['epic'] or '—'} | {_trim(row['title'])} | "
            f"{_cell(row.get('reason'), 90)} |")
    add("")
    # Which priorities the order read as Medium, and which it could not read
    # (DRE-5307). After the table rather than between it and the paragraph:
    # the drain and the console read the table out of the batch's section.
    w.extend(_render_stale_priorities(proposal))
    # The same reasons, in full, in their own section — the table above is
    # unchanged, because the console and the drain both read it back
    # (DRE-3764).
    w.extend(_render_batch_reasons(proposal))
    # The other list, drawn from the whole lane since DRE-7973, and absent
    # when it is empty (DRE-4727) — the console's reader takes no section to mean no
    # cancellation, which is what most mornings are.
    w.extend(_render_cancel(proposal))
    # Every Cancel the guard refused (DRE-5309), right after the list it was
    # kept off — absent on a morning with none.
    w.extend(_render_cancels_refused(proposal))
    # The partly-solved cards the verify step took off the Planning list
    # (DRE-6666), after the Cancel list and before Not ready — absent on a
    # morning with none.
    w.extend(_render_rewrite(proposal))
    # The cards the readiness rules held (DRE-6665), after the Cancel list and
    # before the verify matrix — absent on a morning with none.
    w.extend(_render_not_ready(proposal))
    # What the verify matrix found and spent (DRE-4971). Absent when the record
    # carries no `verify` block, so a run without it renders as before.
    w.extend(_render_verified(proposal))
    # What the check before posting read, and what it could not (DRE-4966).
    # Absent when the check did not run, so `--no-verify` renders as before.
    w.extend(_render_check(proposal))
    # Only when a judgement ran. `--no-judgement` renders exactly what it
    # rendered before this card, so the audit (DRE-3151) compares two readings
    # of one population rather than two documents.
    w.extend(_render_judgement(proposal))
    add("## Collisions, and what the order does about them")
    add("")
    pairs = proposal["collisions"]["pairs"]
    if pairs:
        for pair in pairs:
            add(f"- {pair['before']} before {pair['after']} — {pair['why']}")
    else:
        add("- None found in this population.")
    # A card the hold took the blocker out from under. Named, never dropped —
    # the dependency gate holds it later (DRE-3403).
    for row in proposal.get("held_blockers") or []:
        add(f"- {row['identifier']} — blocked by a held repo: {row['blocked_by']} "
            f"is in {row['repo']}, which you switched off. It stays in the "
            f"batch, and the dependency gate holds it until that card is done.")
    add("")
    unreadable = proposal["collisions"]["unreadable"]
    if unreadable:
        add(f"Collision cover: {len(unreadable)} card(s) name no file, so a "
            f"collision involving one of them is invisible to this read — "
            + ", ".join(unreadable[:20])
            + ("…" if len(unreadable) > 20 else "") + ".")
        add("")
    if proposal["collisions"]["boilerplate"]:
        cited = ", ".join(f"{name} ({n} cards)" for name, n
                          in proposal["collisions"]["boilerplate"].items())
        add(f"Read as reference rather than ownership: {cited}.")
        add("")
    # The two kinds of entry, each said its own way: a loop the ranked order
    # broke, and work in flight a constraint held back (DRE-6664) — the second
    # absent on a morning with none, so the page reads as it did before.
    unhonoured = proposal.get("unhonoured_constraints") or []
    looped = [c for c in unhonoured if "serves" not in c]
    held_back = [c for c in unhonoured if "serves" in c]
    if looped:
        add(f"{len(looped)} constraint(s) point both "
            f"ways and could not all be honoured — the ranked order won, and "
            f"each one is in the JSON. Two cards that each have to go first is a "
            f"planning question, not an ordering one.")
        add("")
    if held_back:
        add("In flight, and still placed after a card it collides with or is "
            "blocked by — the constraint won over the in-flight key:")
        add("")
        for c in held_back:
            add(f"- {c['before']} before {c['after']} — {c['why']}")
        add("")
    add("## What waits, and roughly how long")
    add("")
    if proposal["deprioritised"]:
        for row in proposal["deprioritised"]:
            add(f"- **{row['repo']}** — {_plural(row['cards'], 'card')}, first "
                f"one in cycle {row['first_cycle']}, roughly "
                f"{_plural(row['weeks'], 'week')} out.")
    else:
        add("- Nothing: every repo has work in this batch.")
    add("")
    later = proposal["outcomes"]["not-now"]
    scheduled = [r for r in later if r["reconsidered_in"] is not None]
    add(f"{len(later)} cards are **not now** — wanted, deliberately not this "
        f"batch. That is 'later', and it is not 'no'."
        + (f" {len(scheduled)} of them carry the cycle they are reconsidered "
           f"in." if scheduled else ""))
    add("")
    w.extend(_render_not_now(proposal))
    # Only a card the page in fact sequences normally (DRE-6910): one held
    # Not ready, sent to Rewrite first or on the Cancel list is on a table
    # that says otherwise, and naming it here told the reader both.
    unstated = _sequenced_normally(proposal, proposal["unstated_supersessions"])
    if unstated:
        add("Named nothing: "
            + ", ".join(unstated)
            + " say they are superseded without naming what replaced them, so "
              "they are sequenced normally rather than proposed for Cancel.")
        add("")
    w.extend(_render_unranked(proposal))
    w.extend(_render_held(proposal))
    w.extend(_render_earlier(proposal))
    w.extend(_render_unreadable(proposal))
    add("## On cycles")
    add("")
    add(CYCLE_IS_NOT_SPRINT_PLANNING)
    add("")
    return "\n".join(w)


def _sequenced_normally(proposal: dict, identifiers: list) -> list:
    """`identifiers`, kept only where the page puts the card on the Planning
    list or leaves it waiting in `not-now` — read off the lists themselves,
    after the verify step has moved what it moved (DRE-6910). A card also on
    a list that says otherwise — Not ready, Rewrite first, Cancel — is not."""
    def ids(*names) -> set:
        return {row["identifier"] for name in names
                for row in proposal["outcomes"].get(name) or []}

    placed = ids("now", "not-now") - ids(NOT_READY, REWRITE, "dead")
    return [i for i in identifiers if i in placed]


def _render_stale_priorities(proposal: dict) -> list:
    """`## Priorities re-ranked as Medium` — one line per stale card, one per
    reason a card kept its priority unread. Absent when neither (DRE-5307)."""
    stale = proposal.get("stale_priorities") or []
    unread = proposal.get("priorities_unread") or {}
    if not stale and not unread:
        return []
    out = ["## Priorities re-ranked as Medium", ""]
    for row in stale:
        day = groom_priority._moment(row["set_at"])
        on = day.astimezone(timezone.utc).date().isoformat() if day else "an unknown day"
        out.append(f"- {row['identifier']} — {row['priority']} set on {on}, "
                   f"{row['days']} days ago, not re-confirmed — ranked as "
                   f"Medium")
    for why, ids in unread.items():
        out.append(f"- Kept their priority, not read — {why}: "
                   f"{', '.join(ids)}")
    return [*out, ""]


def _render_batch_reasons(proposal: dict) -> list:
    """Why each card is in the batch, in full and in labelled form (DRE-3764).

    The batch table carries one `Why`, cut at ninety characters to fit a
    column, and the CEO opening a row in the console wants the rest of it: why
    now, what it is worth, what it costs, what happens if it waits, what it
    waits on. So the same strings are written again here, uncut, one block per
    batch card, in the order the batch is in.

    Its own section, AFTER the table, on purpose. The table is read back by two
    parsers — the drain's (`parse_proposal_comment`) and the console's
    (`groom_proposal._BATCH_ROW`) — and a sixth column would have moved both;
    a section after it moves neither.

    A grammar, not a paragraph: `### <card id>`, then `- **<Label>:** <line>`.
    The console parses it, so it is fixed in tests rather than left to read
    well. Nothing is written for a label the read did not answer or the
    plain-English guard refused — an absent line is the honest rendering of an
    absent reason, and `withheld` already says how many there were.

    Absent on the `--no-judgement` path, like every other thing the ranked read
    writes: the rules place a card by priority and age and have no fifth
    labelled thing to say about it, and the audit (DRE-3151) compares two
    readings of one population rather than two documents — unless the verify
    matrix answered for a batch card (DRE-4971), whose verdict is said here
    on either path.

    The verdict is a plain line after the labelled ones, never a `- **Label:**`
    line: the console reads those against the five DRE-3764 labels and the
    `Why`, and a sixth label is not in the vocabulary it knows.

    A Cancel row the verify agent judged gets a block too (DRE-7823), after
    every batch card's and in Cancel list order: its Cancel reason as `Why`,
    then the same verdict line. The console finds a verdict here and nowhere
    else, and draws it on both lists. A Cancel row nobody judged gets none —
    an absent block, never an invented verdict — so the section renders when
    the ranked read ran or a row on either list was judged, and there is a
    block to write.
    """
    block = proposal.get("judgement") or {}
    batch = sorted(proposal["outcomes"]["now"], key=lambda r: r["position"])
    cancels = [row for row in sorted(proposal["outcomes"].get("dead") or [],
                                     key=lambda r: r.get("position") or 0)
               if row.get("verify")]
    verified = cancels or any(row.get("verify") for row in batch)
    if not (block.get("enabled") or verified) or not (batch or cancels):
        return []
    w = [BATCH_REASONS_HEADING, ""]
    w.append("The same reasons as the table above, in full — this is what the "
             "console shows when you open a row. A line the read did not give "
             "is left out rather than filled in.")
    w.append("")
    for row in batch:
        w.append(f"### {row['identifier']}")
        w.append(f"- **Why:** {_line(row.get('reason'))}")
        for label, text in (row.get("reasons") or {}).items():
            w.append(f"- **{groom_judgement.REASON_LABELS[label]}:** "
                     f"{_line(text)}")
        if row.get("verify"):
            w.append(_verdict_line(row["verify"]))
        w.append("")
    for row in cancels:
        w.append(f"### {row['identifier']}")
        w.append(f"- **Why:** {_line(row.get('reason'))}")
        w.append(_verdict_line(row["verify"]))
        w.append("")
    return w


def proof_line(item: dict) -> str:
    """One verify proof item as the page writes it: `path:line — quote` for a
    `file:line` item — `<repo>:path:line — quote` when it names its repo, as
    a line in bureau-pipeline does (DRE-8028) — `<fact> — quote` for a done-work or routing item
    (DRE-7240) — the runner's line from the data it supplied, never the
    agent's paraphrase — and `source — quote` for any other. The ONE form,
    read by the Cancel reason (`groom_verify_agent.cancel_reason`) and the
    verdict line alike (DRE-5746). A done-work item whose `whole` rests on
    the agent's reading alone says so. Not defanged here — the caller
    defangs the line it is part of."""
    def one(text) -> str:
        return " ".join(str(text or "").split())

    if "file" in item:
        repo = one(item.get("repo"))
        return (f"{repo + ':' if repo else ''}{one(item.get('file'))}:"
                f"{item.get('line')} — {one(item.get('quote'))}")
    if "done_card" in item:
        fact = one(item.get("fact")) or (f"{one(item.get('done_card'))} → "
                                         f"{one(item.get('pr'))}")
        line = f"{fact} — {one(item.get('quote'))}"
        if item.get("covers") == "whole" and item.get("covers_check") == "agent":
            line += " (whole card: the agent's reading)"
        return line
    if "routing" in item:
        fact = one(item.get("fact")) or one(item.get("routing"))
        return f"{fact} — {one(item.get('quote'))}"
    return f"{one(item.get('source'))} — {one(item.get('quote'))}"


def _verdict_line(mark: dict) -> str:
    """One judged card's verify verdict, with its summary or, when it went
    unverified, the reason — then every proof item, `path:line — quote`
    (DRE-5746), so the CEO reads on the page what the agent read on main.
    All of it is the agent's words about card text and code, so the line is
    defanged like every other reason on the page."""
    verdict = mark.get("verdict") or "unverified"
    said = mark.get("reason") if verdict == "unverified" else mark.get("summary")
    line = f"Verified against main: **{_line(verdict)}**"
    # A Cancel answer a partial pull request turned `partly-solved` says so in
    # words (DRE-7241), beside the verdict it explains.
    if mark.get("adjusted"):
        line += f" {ADJUSTED_WORDS}"
    proofs = [proof_line(item) for item in mark.get("proof") or []
              if isinstance(item, dict)]
    # A Cancel answer the guard refused (DRE-5309) says so instead: the card
    # is on the Planning list, and the summary argues for the other list.
    if mark.get("refused"):
        line += f" — Cancel refused: {_line(mark['refused'])}"
        said = None
    parts = [_line(said)] if said else []
    if parts or proofs:
        sep = "; " if mark.get("refused") else " — "
        line += sep + defang_reason("; ".join(parts + proofs))[0]
    return line + rested_on_words(mark)


#: What an `adjusted` verdict says on the page (DRE-7241): the agent answered
#: Cancel, and a pull request had done only part of the card.
ADJUSTED_WORDS = "(a pull request did part of it)"


def rested_on_words(mark: dict) -> str:
    """` — rested on: <words>` when the verdict carries `rested_on`, else
    nothing (DRE-7241): what the verdict line and "What remains" add."""
    words = [_line(w) for w in mark.get("rested_on") or []
             if isinstance(w, str) and w.strip()]
    return f" — rested on: {', '.join(words)}" if words else ""


def _render_judgement(proposal: dict) -> list:
    """The ranked read, as the CEO reads it — or nothing at all.

    Nothing at all is the `--no-judgement` path, and it is load-bearing: the
    audit card runs the two readings over one population and a section that
    rendered on both would make them differ on the page for no reason.
    """
    block = proposal.get("judgement") or {}
    if not block.get("enabled"):
        return []
    w = ["## What the ranked read said", ""]
    if block.get("problem"):
        w += [block["problem"], "",
              "Every card below is placed by the rules alone, exactly as it "
              "would have been before this read existed.", ""]
    # The batch's own Why is in the table above and every trigger is in "Not
    # now — and when to come back", so what is left to say here is why the
    # cards it did NOT batch are not in the batch: one line per card, and the
    # only place a deferred card's reason appears.
    later = proposal["outcomes"]["not-now"]
    if later:
        w += ["What it did not put in the batch, and why:", ""]
        w.append("| Card | Why |")
        w.append("| -- | -- |")
        for row in later[:20]:
            w.append(f"| {row['identifier']} | {_cell(row.get('reason'), 90)} |")
        if len(later) > 20:
            w.append(f"| … | and {len(later) - 20} more, each with its reason "
                     f"in the proposal JSON |")
        w.append("")
    if block.get("withheld"):
        w.append(f"{_plural(len(block['withheld']), 'card')} had a reason "
                 f"written in technical terms; it is in the run log rather "
                 f"than on this page — "
                 + ", ".join(block["withheld"][:20]) + ".")
        w.append("")
    return w


def _pack_count(pack: dict, name: str, noun: str) -> str:
    """One context section as the CEO reads it: a count, or UNKNOWN.

    A section the run could not read has no count, and the number it would
    otherwise default to is `0` — which reads as "the fleet shipped nothing
    this fortnight" on a night it merged several pull requests. That is the
    failure `standards/console-honesty.md` rule 2 exists to prevent: a
    plausible-looking default is indistinguishable from a real answer, and it
    also fed the ranking as if it were one (DRE-3329). A section that WAS read
    and held nothing still says `0` — the two facts get visibly different
    renderings.
    """
    if name in set(pack.get("unread") or ()) or pack.get(name) is None:
        return f"UNKNOWN {noun}s (could not be read this run)"
    return _plural(int(pack.get(name) or 0), noun)


# What the ranking reads of each row of a capped section, said where the line
# names the cut (DRE-6641). "Newest" only where the pack sorts by date
# (`groom_context._newest_first`): epics come in the order Linear returns them.
_CUT_PHRASES = {
    "epics_in_progress": "{kept} of {of} epics in flight (title and plan summary)",
    "merged_prs": "the newest {kept} of {of} merged PRs (titles only)",
    "closed_cards": "the newest {kept} of {of} closed cards (titles and reason lines)",
}


def _pack_section(pack: dict, name: str, noun: str, after: str = "") -> str:
    """One section of the receipt line: UNKNOWN, the cut, or the count.

    A section the pack cut to its cap says both numbers, read from
    `pack['cuts']` and never from the section's own count, which is the
    whole: "2539 merged PRs" over a ranking that saw the titles of 40 is a
    label on what the proposal rests on that is not true (DRE-6641). A
    proposal written before `cuts` existed says its one count as it did.
    """
    unread = name in set(pack.get("unread") or ()) or pack.get(name) is None
    cut = (pack.get("cuts") or {}).get(name)
    if cut and not unread:
        return _CUT_PHRASES[name].format(kept=f"{int(cut['kept']):,}",
                                         of=f"{int(cut['of']):,}")
    return _pack_count(pack, name, noun) + after


def _receipt_line(proposal: dict) -> str:
    """What ranked this batch, over how much, against what — in one line.

    The line the CEO reads before anything else, and the only place three
    facts about the read are said at all: that there WAS one (or was not), how
    many reasons the plain-English guard withheld, and whether the answer came
    back cut. A page that stayed silent about a cut would show a card as one
    the model declined to rank, when in fact the model never got to it.
    """
    block = proposal.get("judgement") or {}
    if not block.get("enabled"):
        return ("Ranked by the rules only (judgement off) — priority, "
                "creation date, file collisions and blocker relations, and "
                "nothing about what we are already doing.")
    pack = block.get("pack") or {}
    line = (f"Ranked by {block.get('receipt')} in "
            f"{_plural(int(block.get('calls') or 0), 'call')} over "
            f"{_plural(proposal['population'], 'card')}, against "
            f"{_pack_section(pack, 'epics_in_progress', 'epic', ' in flight')}"
            f", {_pack_section(pack, 'merged_prs', 'merged PR')}"
            f" and {_pack_section(pack, 'closed_cards', 'closed card')}")
    # `judgement.truncated` is the ANSWER being cut at the budget — never
    # `pack['truncated']`, which is the list of context sections that were
    # capped. A proposal written before DRE-3259 carries neither key, and this
    # line then says nothing about a budget and invents no number.
    if block.get("truncated"):
        cut = "— the answer was cut short"
        if block.get("output_budget"):
            cut += f" at {block['output_budget']} tokens"
        line += (f" {cut}; "
                 f"{_plural(len(block.get('unranked') or []), 'card')} could "
                 f"not be ranked for that reason")
    # The count (DRE-3331), read only when the proposal carries it: a run that
    # says `answered` says how many cards that answer ranked, and where the
    # rest went. A proposal written before this key invents no number.
    if "ranked" in block:
        line += (f" — {block['ranked']} of "
                 f"{_plural(proposal['population'], 'card')} ranked")
        counts = block.get("accounting") or {}
        rest = [f"{counts[key]} {label}" for key, label in (
            ("declined", "the model declined"),
            ("omitted", "never reached"),
            ("garbled", "unreadable"),
            ("ceiling", "over the ceiling"),
        ) if counts.get(key)]
        if rest:
            line += " (" + ", ".join(rest) + ")"
        # What the readiness rule could not see (DRE-6665): `now` answers with
        # no `depends on` line, beside the count it is a part of. Said only
        # above zero, so a morning with none reads as it did before.
        if int(block.get("depends_on_missing") or 0) > 0:
            line += (f"; {block['depends_on_missing']} ranked now without a "
                     f"depends-on line")
    line += "."
    if block.get("continuations"):
        line += (f" The answer came back in "
                 f"{_plural(int(block['continuations']) + 1, 'piece')} and "
                 f"was joined before it was read.")
    if block.get("withheld"):
        line += (f" {_plural(len(block['withheld']), 'reason')} written in "
                 f"technical terms were withheld and are in the run log.")
    return line


def _render_not_now(proposal: dict) -> list:
    """Every deferred card, grouped by the thing that brings it back.

    Grouped because four cards waiting on one card finishing is ONE fact, and
    printing it four times is how a CEO learns to skim the section. A row with
    no trigger at all — a card the read declined — is not listed here: "Could
    not rank" reports it, and inventing a trigger for a card nothing scheduled
    would say the groomer had made a plan for it.
    """
    later = proposal["outcomes"]["not-now"]
    groups: dict = {}
    for row in later:
        trigger = (row.get("trigger") or "").strip()
        if trigger:
            groups.setdefault(trigger, []).append(row["identifier"])
    if not groups:
        return []
    w = ["## Not now — and when to come back", ""]
    w.append("Wanted, deliberately not this batch — and each one names what "
             "brings it back. That is 'later', and it is not 'no'.")
    w.append("")
    for trigger, ids in sorted(groups.items(),
                               key=lambda kv: (-len(kv[1]), kv[0])):
        listed = ", ".join(sorted(ids, key=_card_sort_key)[:20])
        if len(ids) > 20:
            listed += f", and {len(ids) - 20} more"
        w.append(f"- {trigger} — {_plural(len(ids), 'card')}: {listed}")
    w.append("")
    return w


def _render_cancel(proposal: dict) -> list:
    """The Cancel list, as the table DRE-4682's reader parses (DRE-4727).

    `CANCEL_HEADING`, then `CANCEL_COLUMNS` — the batch table's seven columns
    with `Reason` last — one row per card in position order, positions from 1.
    The first six cells are the batch table's own, except that the title is
    pipe-escaped: the reader splits on an unescaped pipe and takes the reason
    from the seventh cell, so a `|` in a title must not move it. The reason is
    escaped the same way and never cut, because it is the line the drain
    writes onto the card when the CEO agrees.

    Nothing at all when the list is empty — no heading, no `- None.` — since
    the reader takes an absent section to mean no cancellation proposed.

    The Reason cell ends with each of the row's proof lines (DRE-7241),
    whoever wrote the reason: `proof_reason` adds what the reason does not
    already carry, and the columns are unchanged.
    """
    rows = sorted(proposal["outcomes"]["dead"],
                  key=lambda r: r.get("position") or 0)
    if not rows:
        return []
    w = [CANCEL_HEADING, ""]
    w.append(f"The rest of the same set: cards that no longer apply — "
             f"replaced, superseded or already done. Approving cancels each "
             f"one with its reason written on the card; `{MARK} {EXCLUDE_TAG}: "
             f"{proposal['id']} DRE-N` keeps one in {proposal['lane']}.")
    w.append("")
    w.append(CANCEL_COLUMNS)
    w.append("| -- | -- | -- | -- | -- | -- | -- |")
    for row in rows:
        w.append(f"| {row.get('position')} | {row['identifier']} | "
                 f"{BAND_LABELS.get(row.get('band'), '—')} | {row['repo']} | "
                 f"{row.get('epic') or '—'} | {_cell(row.get('title'))} | "
                 f"{_whole_cell(proof_reason(row.get('reason'), row.get('proof')))} |")
    w.append("")
    return w


#: Who proposed a Cancel the guard refused, as the page names them. The last
#: key is `groom_verify_agent.CANCEL_SOURCE`, written out because that module
#: imports this one.
_REFUSED_FROM = {
    DEAD_FROM_LINE: "its own `Superseded by:` line",
    DEAD_FROM_JUDGEMENT: "the ranked read",
    DEAD_FROM_CHECK: "the check before posting",
    DEAD_FROM_RECORD: "your Move to Cancel",
    "verify-agent": "the verify agent",
}


def _render_cancels_refused(proposal: dict) -> list:
    """`## Cancels refused` — one line per Cancel the guard kept off the list
    (DRE-5309): the refusal, who proposed the Cancel, and the source key. Nothing
    at all when none was refused, so such a morning renders as before."""
    rows = proposal.get("cancels_refused") or []
    if not rows:
        return []
    w = ["## Cancels refused", ""]
    for row in rows:
        source = row.get("source")
        w.append(f"- {row['identifier']}: {_line(row.get('refusal'))} — "
                 f"proposed for Cancel by "
                 f"{_REFUSED_FROM.get(source, 'a writer')} (`{source}`), and "
                 f"kept where the order put it.")
    w.append("")
    return w


#: The three endings of a Rewrite first row's "What remains" cell (DRE-6666).
DRAFT_POSTED = "(draft posted on the card)"
DRAFT_STANDS = "(draft of {day} stands on the card)"
NO_DRAFT = "(no draft — the agent wrote none)"


def _what_remains(row: dict) -> str:
    """The agent's summary, defanged, and what became of its draft: posted by
    this run, standing from an earlier one (`draft_stands`, the PT date `post`
    read off it), or never written. Between the two, what the verdict rested
    on, and a partial pull request said in words (DRE-7241)."""
    if row.get("draft") is None:
        ending = NO_DRAFT
    elif row.get("draft_stands"):
        ending = DRAFT_STANDS.format(day=row["draft_stands"])
    else:
        ending = DRAFT_POSTED
    said = defang_reason(_line(row.get("summary")))[0]
    verify = row.get("verify") or {}
    if verify.get("adjusted"):
        said += f" {ADJUSTED_WORDS}"
    said += rested_on_words(verify)
    return _whole_cell(f"{said} {ending}")


def _render_rewrite(proposal: dict) -> list:
    """`REWRITE_HEADING`, then `REWRITE_COLUMNS` — one row per partly-solved
    card the verify step took off the Planning list, in the rules' order,
    numbered from 1 (DRE-6666).

    The first two cells are load-bearing (`parse_proposal_comment`). The
    title is pipe-escaped, and "What remains" is the agent's summary,
    defanged and escaped, with what became of its draft. Nothing at all when
    the list is empty or absent: no heading, no table.
    """
    rows = proposal["outcomes"].get(REWRITE) or []
    if not rows:
        return []
    w = [REWRITE_HEADING, ""]
    w.append("Cards the verify agent found partly solved: part of what each "
             "describes is already on main, so its text no longer matches the "
             "code. Each takes no slot — the next card still needed takes it "
             "— and stays in Intake. The agent's drafted update of each body "
             "is a comment on the card itself.")
    w.append("")
    w.append(REWRITE_COLUMNS)
    w.append("| -- | -- | -- | -- | -- | -- | -- |")
    for row in rows:
        w.append(f"| {row['position']} | {row['identifier']} | "
                 f"{BAND_LABELS.get(row.get('band'), '—')} | {row['repo']} | "
                 f"{row.get('epic') or '—'} | {_cell(row.get('title'))} | "
                 f"{_what_remains(row)} |")
    w.append("")
    # What to type, because the console has no control for it (DRE-6667).
    w.append(f"To accept a draft: comment `{MARK} {REWRITE_ACCEPT_TAG}: "
             f"{proposal['id']} DRE-N` on this card, with the card's number "
             f"in place of DRE-N; the draft is the newest `{MARK} "
             f"{REWRITE_DRAFT_TAG}` comment on that card.")
    w.append("")
    return w


def _render_not_ready(proposal: dict) -> list:
    """`NOT_READY_HEADING`, then `NOT_READY_COLUMNS` — one row per rule a
    card tripped, in the rules' order, numbered from 1 (DRE-6665).

    The first three cells are load-bearing (`parse_proposal_comment`). Title,
    Reason and Ready when are pipe-escaped so a `|` in any of them cannot move
    a column, and Reason and Ready when pass `defang_reason`, because both
    quote card text — a question, a reason Linear gave for an unread read.
    Nothing at all when no card is held: no heading, no table.
    """
    rows = proposal["outcomes"].get(NOT_READY) or []
    if not rows:
        return []
    w = [NOT_READY_HEADING, ""]
    w.append("Cards the readiness rules keep out of this batch. Each takes no "
             "slot — the next card in order takes it — and each comes back by "
             "itself on the first morning its condition holds: the rules are "
             "read again from the board every morning, and nothing is "
             "remembered. Nothing here is sent anywhere.")
    w.append("")
    w.append(NOT_READY_COLUMNS)
    w.append("| -- | -- | -- | -- | -- | -- | -- | -- |")
    for row in rows:
        w.append(f"| {row['position']} | {row['identifier']} | {row['rule']} | "
                 f"{row['repo']} | {row.get('epic') or '—'} | "
                 f"{_cell(row.get('title'))} | "
                 f"{_whole_cell(defang_reason(row.get('reason'))[0])} | "
                 f"{_whole_cell(defang_reason(row.get('condition'))[0])} |")
    w.append("")
    return w


def _render_verified(proposal: dict) -> list:
    """What the verify matrix found and spent (DRE-4971) — or nothing, when
    the record carries no `verify` block.

    One line per verdict count, every card excluded without judgement by id
    with its reason, the cost line in the grammar the sibling cards share
    (`VERIFY_COST_LINE`), and every unverified card by id with its reason. A Cancel it proved is already in the table above, its `file:line`
    proof in the Reason cell. A cost or a clock the step could not read says
    `unknown` — never `$0.00` (`standards/console-honesty.md` rule 2).
    """
    # Here, not at the top: `groom_verify_agent` imports this module.
    import groom_verify_agent

    block = proposal.get("verify")
    if not block:
        return []
    counts = block.get("counts") or {}
    cost, clock = block.get("cost_usd"), block.get("wall_clock_seconds")
    w = [VERIFIED_HEADING, ""]
    w.append("A read-only agent read each card on the Planning list, and "
             "the spares behind it, against the code on main, asked whether "
             "the problem it describes can still be seen there, and answered "
             "still-needed, partly-solved, done-elsewhere, obsolete or "
             "not-worth-it with the file and line that proves it. A card it "
             "proved done-elsewhere, obsolete or not-worth-it is on the "
             "Cancel list with that proof as its reason; a partly-solved "
             "card on the Planning list goes on the Rewrite first list; a "
             "card it could not answer for is not in the batch and stays in "
             "Intake; a card excluded without judgement is dropped from the "
             "batch and stays where it is on the board.")
    w.append("")
    # `partly-solved` counts the cards the page lists for it and nothing else
    # (DRE-6910): the Rewrite first list — and, on a record written before
    # that list existed, a partly-solved card left on the Planning list. A
    # partly-solved spare held no Planning slot, so it got no draft and is not
    # on the Rewrite first list: it is named once, below, as left out of the
    # count.
    def partly(name: str) -> list:
        return [r["identifier"] for r in proposal["outcomes"].get(name) or []
                if (r.get("verify") or {}).get("verdict")
                == groom_verify_agent.PARTLY_SOLVED]

    listed = ([r["identifier"] for r in proposal["outcomes"].get(REWRITE)
               or []] + partly("now"))
    spares = [i for i in partly("not-now") if i not in listed]
    for verdict in groom_verify_agent.VERDICTS:
        n = (len(listed) if verdict == groom_verify_agent.PARTLY_SOLVED
             else int(counts.get(verdict) or 0))
        w.append(f"- {verdict}: {n}")
    w.append("")
    if spares:
        w.append(f"Not counted as partly-solved above: {', '.join(spares)} — "
                 f"the agent found each partly solved, but as a spare with no "
                 f"Planning slot it is not on the Rewrite first list and no "
                 f"draft was written; it stays where the order put it. The "
                 f"count above is only the cards listed as partly solved.")
        w.append("")
    excluded = block.get("excluded") or []
    if excluded:
        w.append("Excluded without judgement — each stays where it is on the "
                 "board and is not in this batch:")
        w.append("")
        for entry in excluded:
            w.append(f"- {entry.get('identifier')} — "
                     f"{defang_reason(_line(entry.get('reason')))[0]}")
        w.append("")
    w.append(VERIFY_COST_LINE.format(
        cards=int(block.get("cards") or 0),
        cost="cost unknown" if cost is None else f"${cost:.2f}",
        clock=("unknown" if clock is None
               else f"{int(clock) // 60} min {int(clock) % 60} s")))
    w.append("")
    if block.get("slots_unfilled"):
        w.append(f"{_plural(int(block['slots_unfilled']), 'slot')} a Cancel "
                 f"emptied had no still-needed card behind it to take it, so "
                 f"the Planning list is that much shorter.")
        w.append("")
    unverified = block.get("unverified") or []
    if unverified:
        marks = {row["identifier"]: row.get("verify") or {}
                 for row in proposal.get("sequence") or []}
        w.append("Not verified — not in the batch, each stays in Intake:")
        w.append("")
        for identifier in unverified:
            reason = (marks.get(identifier) or {}).get("reason")
            w.append(f"- {identifier} — "
                     f"{defang_reason(_line(reason))[0]}")
        w.append("")
    return w


def _render_check(proposal: dict) -> list:
    """What the check before posting read, found and could not read
    (DRE-4966) — or nothing, when it did not run.

    Every unread source is named with the cards it was unread for, and every
    Planning card the check never reached is named too: a card is only ever
    clean on a source that was read (`standards/console-honesty.md` rule 2).

    A record carrying `sweep` (DRE-7973) also says how many more cards on
    offer the sweep read, in the opening and on its own `- Swept:` line; one
    written before it renders as it did.
    """
    block = proposal.get("verification")
    if not block:
        return []
    rows = block.get("cards") or []
    by_id = {row["identifier"]: row for row in rows}
    sweep = proposal.get("sweep")
    lane = proposal.get("lane") or "Intake"
    w = ["## What the check read", ""]
    if sweep is None:
        w.append(f"Before this was posted, {_plural(len(rows), 'card')} — "
                 f"both lists and up to {block.get('spare')} behind them, in "
                 f"order — were read against their own comments, merged pull "
                 f"requests and other cards that name them. No model was "
                 f"asked.")
    else:
        w.append(f"Before this was posted, {_plural(len(rows), 'card')} — "
                 f"both lists, up to {block.get('spare')} behind them in "
                 f"order, and {sweep['read']} more in {lane} swept for "
                 f"dead-card evidence — were read against their own comments, "
                 f"merged pull requests and other cards that name them. No "
                 f"model was asked.")
    w.append("")
    if sweep is not None:
        w.append(f"- Swept: {sweep['read']} more "
                 f"{'card' if sweep['read'] == 1 else 'cards'} in {lane} "
                 f"{'was' if sweep['read'] == 1 else 'were'} read for "
                 f"dead-card evidence — {sweep['to_cancel']} moved to Cancel, "
                 f"{sweep['unread']} could not be read.")
    said = False
    for identifier in block.get("moved_to_cancel") or []:
        source = (by_id.get(identifier) or {}).get("source")
        w.append(f"- Moved to Cancel: {identifier} — found in "
                 f"{groom_verify.SOURCE_NAMES.get(source, 'its evidence')}; "
                 f"the reason is in the Cancel table.")
        said = True
    for identifier in block.get("cancels_rejected") or []:
        why = ((by_id.get(identifier) or {}).get("evidence") or [{}])[0]
        w.append(f"- Cancel rejected, kept on the Planning list: {identifier} "
                 f"— {_line(why.get('text'))}.")
        said = True
    for source in groom_verify.SOURCES:
        entry = (block.get("unread") or {}).get(source)
        if not entry:
            continue
        cards = sorted(entry["cards"], key=_card_sort_key)
        w.append(f"- Unread: {groom_verify.SOURCE_NAMES[source]} could not be "
                 f"read this run for {', '.join(cards)} — none of those cards "
                 f"is marked clean on that source.")
        said = True
    if block.get("not_checked"):
        w.append(f"- Not checked: {', '.join(block['not_checked'])} — on the "
                 f"Planning list past the cards the check read, so nothing is "
                 f"known about them either way.")
        said = True
    if not said:
        w.append("- Nothing found: every card read clean on all three "
                 "sources.")
    w.append("")
    return w


def _render_earlier(proposal: dict) -> list:
    """The CEO's per-card answers on earlier proposals, as they shaped this
    one (DRE-4966) — or nothing, when there are none.

    Since DRE-7824 each card off the offer is named with the reason recorded
    for it and the Pacific date of the decision; a card in the lane a person
    brought back is named in the `Put back on offer by you:` line, with its
    own reason and date, and one back because its rewrite was accepted in the
    `Back on offer because you accepted its rewrite:` line; and a morning the console's record could not be read
    says so first, with the door's reason, whether or not anything was left
    out."""
    left_out = proposal.get("excluded_before") or []
    held = proposal.get("held_before") or []
    reasons = proposal.get("excluded_reasons") or {}
    back = proposal.get("put_back") or {}
    rewritten = proposal.get("rewritten_back") or {}
    memory = proposal.get("memory") or {}
    door = memory.get("door_problem")
    waiting = proposal.get("held_until") or []
    met = proposal.get("back_on_offer") or []
    if not (left_out or held or back or rewritten or door or waiting or met):
        return []
    w = ["## Your earlier answers", ""]
    if door:
        w.append(f"{DOOR_UNREAD}: `{_line(door).replace('`', "'")}`. This "
                 f"proposal honors the decisions written on the standing cards "
                 f"instead — {', '.join(memory.get('standing_cards') or [])}.")
        w.append("")
    if back:
        w.append(f"{PUT_BACK_LINE} " + "; ".join(
            f"{card} — {_decision_said(entry)}" for card, entry in back.items())
            + ".")
        w.append("")
    if rewritten:
        w.append(f"{REWRITTEN_BACK_LINE} " + "; ".join(
            f"{card} ({_decision_day(entry)})"
            for card, entry in rewritten.items()) + ".")
        w.append("")
    if met:
        w.append(f"{BACK_ON_OFFER_LINE} " + "; ".join(
            f"{m['identifier']} ({_line(m['why'])})" for m in met) + ".")
        w.append("")
    if left_out:
        w.append(f"- Not proposed again — you said don't do. `{MARK} {ADD_TAG}: "
                 f"{proposal['id']} DRE-N` brings one back:")
        for card in left_out:
            entry = reasons.get(card)
            w.append(f"  - {card} — {_decision_said(entry)}" if entry
                     else f"  - {card}")
    w += _held_until_lines(waiting, proposal.get("hold_lanes") or {})
    if held:
        w.append(f"- Held on an earlier proposal, so ranked after every card "
                 f"you have not held: {', '.join(held)}.")
    w.append("")
    return w


def _held_until_lines(waiting: list, lanes: dict) -> list:
    """One line per hold card and per date the waiting holds name (DRE-7826),
    each naming its cards: a hold card still open, with its lane; a date not
    yet come; and a hold card Canceled, Duplicate or unread, with each card's
    own why — such a hold stays until a person decides again."""
    open_on: dict = {}
    stuck: dict = {}
    dates: dict = {}
    for h in waiting:
        card, until = h.get("hold_until_card"), h.get("hold_until_date")
        lane = lanes.get(card) if card else None
        if card and (lane is None or lane in groom_memory.GONE):
            stuck.setdefault(card, []).append(h)
        elif card and lane != groom_memory.DONE:
            open_on.setdefault(card, []).append(h["identifier"])
        elif until:
            dates.setdefault(until, []).append(h["identifier"])
    w = []
    for card in sorted(open_on, key=_card_sort_key):
        w.append(f"- Held until {card} ({_line(lanes[card])}) — not offered "
                 f"until it is Done: {', '.join(open_on[card])}.")
    for until in sorted(dates):
        w.append(f"- Held until {until} — not offered before then: "
                 f"{', '.join(dates[until])}.")
    for card in sorted(stuck, key=_card_sort_key):
        w.append(f"- Held until {card} ({_line(lanes.get(card) or STATE_NOT_READ)})"
                 f" — still held: " + "; ".join(
                     f"{h['identifier']} ({_line(h['why'])})"
                     for h in stuck[card]) + ".")
    return w


def _decision_said(entry: dict) -> str:
    """`<reason> (<Pacific date>)` for one remembered decision (DRE-7824) —
    the reason defanged and on one line, or "no reason recorded"."""
    label = _line(defang_reason(entry.get("reason_label"))[0]) \
        if (entry.get("reason_label") or "").strip() else "no reason recorded"
    return f"{label} ({_decision_day(entry)})"


def _decision_day(entry: dict) -> str:
    """The Pacific date of one remembered decision, or "date not recorded"."""
    stamp = entry.get("recorded_at")
    moment = _moment(stamp) if stamp and stamp != NO_STAMP else None
    return dead_run.pacific(moment).split(" ")[0] if moment else "date not recorded"


def _render_unreadable(proposal: dict) -> list:
    """`## Decisions I could not read` — every per-card marker written since
    the last proposal that names no card, its first line quoted (DRE-6642).
    Absent when there is none, so a thread with none renders as before."""
    lines = proposal.get("unreadable_decisions") or []
    if not lines:
        return []
    return [UNREADABLE_HEADING, "",
            (f"This decision names no card, so this proposal was made "
             f"without it. Write it again"
             if len(lines) == 1 else
             f"These {len(lines)} decisions name no card, so this proposal "
             f"was made without them. Write each again")
            + f" with the card after the batch id — `{MARK} {EXCLUDE_TAG}: "
              f"{proposal['id']} DRE-N — <reason>`.", "",
            *_quoted(lines), ""]


def _quoted(lines: list[str]) -> list[str]:
    """One bullet per line, each inside one code span: a backtick in the
    line cannot close the span early, and the line is cut, never wrapped."""
    return [f"- `{_trim(line.replace('`', "'"), 200)}`" for line in lines]


def _render_held(proposal: dict) -> list:
    """The repos the CEO switched off, and the marker that switches one back on.

    ONE section, and only when something is held — a proposal with no hold
    renders byte for byte as it did before this card, which is what makes the
    switch cheap to leave in place. The grammar is fixed because the console
    mirrors it: `- held: <slug> · <N> cards`, and a slug with no cards in the
    lane still gets its line.
    """
    rows = proposal.get("held_repos") or []
    if not rows:
        return []
    w = ["## Held repos — switched off by you", ""]
    for row in rows:
        w.append(f"- held: {row['repo']} · {_plural(row['cards'], 'card')}")
    w.append("")
    w.append(f"Their cards are still in {proposal['lane']} and were not ranked, "
             f"not counted against the capacity and not offered here — comment "
             f"`{MARK} {REPO_RELEASE_TAG}: <slug>` on this card to switch one "
             f"back on.")
    w.append("")
    return w


def _render_unranked(proposal: dict) -> list:
    """The cards the read could not rank, as their own section.

    Never folded into "not now": a card nobody could place is not a card
    deliberately deferred, and a refusal that renders as a deferral is a
    refusal nobody ever reads. None of them is in the batch — what is owed is
    a person, not a cycle (DRE-3544).

    Nothing at all on a run carrying a `problem`, and that is the same rule:
    there the list is the WHOLE population, the read declined none of it, and
    printing every batched card under a heading that says nobody could place
    it is the contradiction this section exists to report. The line above the
    batch says what happened to that run instead.

    A Bug card with no confirmed level (DRE-9970, `bug_level_waiting`) is
    named here on every run, the read's or the rules' alone, as `waiting for
    its bug level` and once only, whatever the read said about it.
    """
    block = proposal.get("judgement") or {}
    waiting = list(proposal.get("bug_level_waiting") or ())
    unranked = ([] if not block.get("enabled") or block.get("problem")
                else [i for i in block.get("unranked") or ()
                      if i not in waiting])
    if not unranked and not waiting:
        return []
    titles = {row["identifier"]: row.get("title") or ""
              for row in proposal["sequence"]}
    w = ["## Could not rank — needs a person", ""]
    if unranked:
        w.append(f"{_plural(len(unranked), 'card')} the read could not "
                 f"place. None of them is in the batch, and each one wants a "
                 f"human answer rather than another pass.")
        w.append("")
        for identifier in unranked:
            w.append(f"- {identifier} · {_trim(titles.get(identifier, ''))}")
        w.append("")
    # The bugs with no confirmed level (DRE-9970): a pass, not a person, is
    # what each one waits for, and the page says which.
    if waiting:
        w.append(f"{_plural(len(waiting), 'bug')} with no confirmed level. "
                 f"None of them is in the batch: the triage pass rates a bug "
                 f"within 15 minutes, and the next proposal places it by "
                 f"its level.")
        w.append("")
        for identifier in waiting:
            w.append(f"- {identifier} · {_trim(titles.get(identifier, ''))} — "
                     f"{BUG_LEVEL_WAITING}")
        w.append("")
    return w


# --------------------------------------------------------------------------- #
# the approval gate                                                            #
# --------------------------------------------------------------------------- #

# The marker must OPEN the comment — the same anchoring the routing verdict uses,
# for the same reason: a reader that matched it anywhere would read a sentence
# ABOUT approving as an approval. Group 1 is the proposal id; group 2 is the
# rest of THAT LINE (no `$`, no re.M: `.` stops at the newline, so a marker
# followed by paragraphs of prose still reads).
_DECISION_LINES = {
    tag: re.compile(rf"^\s*(?:{MARK}\s*)?{tag}\s*:\s*([0-9a-f]{{6,}})(.*)")
    for tag in (*DECISION_TAGS, DRAINED_TAG)
}
_APPROVAL_LINE = _DECISION_LINES[APPROVAL_TAG]
# The tail of an exclusion, a hold or an addition: the FIRST card it names, and
# everything after that card on the line as the reason — after an em dash, a
# hyphen, a colon or nothing at all (DRE-6642). A marker read only in its one
# tidy shape dropped `<id> DRE-N already done` without a word, and the card was
# offered again the next morning. And the tail of a decline: a reason, and
# nothing else.
_CARD_TAIL = re.compile(r"\b(DRE-\d+)\b\s*(?:[—–:-]+\s*)?(.*?)\s*$")
_REASON_TAIL = re.compile(r"^\s*—\s*(\S.*?)\s*$")


def decision_match(tag: str, body: str | None):
    """`re.Match` for `tag` opening `body`, or None — the ONE matcher.

    Every marker in the vocabulary is read the same way, so a new one cannot
    quietly arrive with looser anchoring than the approval it sits beside.
    """
    pattern = _DECISION_LINES.get(tag)
    if pattern is None:                                   # pragma: no cover
        raise KeyError(f"{tag} is not one of the groomer's markers")
    return pattern.match((body or "").strip())


def _ignored(tag: str, why: str, identifier: str | None = None) -> dict:
    return {"tag": tag, "identifier": identifier, "why": why}


_BY_THE_PIPELINE = ("written by the pipeline's own Linear identity — the "
                    "proposer decides nothing about its own proposal")


def _by_the_pipeline(tag: str, record: dict) -> str:
    """Why a pipeline-written marker was dropped — and, when it carried a
    console receipt that failed, which check it failed (DRE-3754)."""
    why = f"`{tag}` {_BY_THE_PIPELINE}"
    refused = record.get("receipt_refused")
    return f"{why}; its console receipt was refused: {refused}" if refused else why


# --------------------------------------------------------------------------- #
# the console receipt (DRE-3754)                                               #
# --------------------------------------------------------------------------- #
#
# The CEO, 2026-09-12 21:28 PT: "If I sign in, I am who I am by definition."
# The console writes a signed-in owner's decision on the only Linear key it
# holds — the fleet's — so the comment's AUTHOR is the pipeline, and the gate
# above refuses it. What makes it the owner's is the console's Ed25519
# signature on its last line, over the marker, the card, the batch, the user
# and the time (`console_receipt.SPEC`). No workflow or agent holds the key
# that makes one, so the fleet still cannot approve its own proposal.
#
# `vouch` is the ONE place a receipt is checked, at the three places a thread
# is read for decisions (`_drain`, `read_holds`, `main`'s propose read). The
# readers themselves ask `_decides`, which reads the verdict `vouch` left — so
# a reader handed a thread nobody vouched for reads every fleet marker as the
# fleet's, whatever it carries. Fail closed at the seam.

#: The verdict `vouch` leaves on a record whose receipt verified.
VOUCHED_BY_CONSOLE = "console receipt"

#: One verifier per run: the console's key is fetched at most once, lazily, on
#: the first receipt that needs it — never for a marker with no receipt.
_VERIFIER: console_receipt.Verifier | None = None


def _verifier() -> console_receipt.Verifier:
    global _VERIFIER
    if _VERIFIER is None:
        _VERIFIER = console_receipt.Verifier()
    return _VERIFIER


def _decides(record: dict) -> bool:
    """Is this comment a decision somebody other than the proposer made?

    Yes when a person wrote it (the author is not the pipeline's own Linear
    identity, exactly as before), or when the pipeline's key wrote it and
    `vouch` verified the console's receipt on it."""
    return (not record.get("authored_by_pipeline")
            or record.get("vouched_by") == VOUCHED_BY_CONSOLE)


def _marker_subject(body: str) -> str | None:
    """The batch a decision marker opening `body` names — `console_receipt.
    NO_PROPOSAL` for a repo switch, which names none — or None when the
    comment is not one of the CEO's markers at all."""
    for tag in DECISION_TAGS:
        found = decision_match(tag, body)
        if found:
            return found.group(1)
    for tag in REPO_TAGS:
        if repo_switch_match(tag, body):
            return console_receipt.NO_PROPOSAL
    return None


def vouch(records: list[dict], *, card: str,
          verifier: console_receipt.Verifier | None = None) -> list[dict]:
    """The thread, with every pipeline-written marker's console receipt checked.

    Returns copies. A record the pipeline did not write is untouched — the
    CEO's own marker decides exactly as it always has, and never makes this
    fetch a key. A pipeline-written marker with NO receipt is untouched too,
    and so refused exactly as today. One WITH a receipt gets either
    `vouched_by` (it decides) or `receipt_refused` (why it does not).

    A receipt decides ONCE, at the first comment in the thread that carries
    it. The key is the SIGNED CONTENT, not the signature's spelling — base64
    has more than one spelling of the same bytes — so the fleet re-posting the
    CEO's approval after the CEO declined cannot make the copy the newest word.
    """
    honoured: set[str] = set()
    out = []
    for record in records:
        row = dict(record)
        out.append(row)
        if not row.get("authored_by_pipeline"):
            continue
        body = row.get("body") or ""
        proposal = _marker_subject(body)
        if proposal is None or not console_receipt.has_trailer(body):
            continue
        receipt = console_receipt.parse(body)
        signed = (hashlib.sha256(console_receipt.signed_bytes(
            console_receipt.marker_line(body), card, proposal, receipt.user,
            receipt.at)).hexdigest() if receipt else None)
        if signed and signed in honoured:
            row["receipt_refused"] = (
                "its console receipt was already honoured on an earlier "
                "comment in this thread — a receipt decides once")
            continue
        why = (verifier or _verifier()).check(
            body, card=card, proposal=proposal,
            created_at=row.get("created_at"))
        if why:
            row["receipt_refused"] = why
            print(f"groomer: `{console_receipt.marker_line(body)}` on {card} "
                  f"was not honoured — {why}", file=sys.stderr)
            continue
        honoured.add(signed)
        row["vouched_by"] = VOUCHED_BY_CONSOLE
        print(f"groomer: `{console_receipt.marker_line(body)}` on {card} is "
              f"honoured on a console receipt — console user {receipt.user}, "
              f"signed {receipt.at}", file=sys.stderr)
    return out


def decision_records(lops, card: str, *, whole_thread: bool = False) -> list[dict]:
    """`lops.comment_records(card)`, vouched — the ONE read of a thread the
    CEO's decisions are taken from. The window read is asked for exactly as
    it always was, so a caller's reader sees the same call it did before.

    A comment posted in parts is one record again (`join_lists`,
    DRE-13232) before anything reads it. Vouching comes first: who wrote a
    comment is asked of every part."""
    raw = (lops.comment_records(card, whole_thread=True) if whole_thread
           else lops.comment_records(card))
    return join_lists(vouch(raw, card=card))


def read_decisions(records: list[dict]) -> dict:
    """Every decision the CEO wrote on this card, read in one pass.

    Returns `{"approved", "problem", "excluded", "added", "ignored",
    "drained"}`. `approved` is the id of the batch that is currently approved
    and `problem` says why there isn't one; `excluded` and `added` map a card
    identifier to the marker that named it LAST, because a card named by both
    follows the newest comment — and `excluded` carries a `groom-held` card
    too, under its own tag, because the drain holds both back (DRE-4966);
    `ignored` is every marker the drain would not
    honour, each with the reason, so the record can say what it dropped;
    `drained` is every batch a `groom-drained` record already stands for;
    `unreadable_decisions` is the first line of every per-card marker about
    the approved batch that names no card (DRE-6642); `rewritten` maps a card
    to the `groom-rewrite-accepted` marker that named it last (DRE-6667) —
    the CEO's acceptance of the draft posted on it, and the newest marker
    about a card still wins between that one and the others.

    The NEWEST human decision wins, for the approval as it always has and for
    the decline beside it — a thread carries several as batches are re-proposed
    and re-argued, and the last word is the one that is current.
    """
    # (thread index, id[, reason]) — the index is how "the newest decision"
    # is decided between the two lists without either of them being scanned
    # against the other.
    approvals: list[tuple[int, str]] = []
    declines: list[tuple[int, str, str]] = []
    by_pipeline_approval = False
    # Why the pipeline's own approval did not count when it carried a console
    # receipt that failed (DRE-3754) — named in the refusal, so a click that
    # did not count says which check it failed rather than only who wrote it.
    approval_receipt_refused: str | None = None
    per_card: list[tuple[str, str, str, str | None]] = []   # tag, pid, card, why
    ignored: list[dict] = []
    unread: list[tuple[str, str]] = []                      # pid, first line
    drained: list[str] = []

    for index, record in enumerate(records):
        body = record.get("body") or ""
        mine = not _decides(record)

        # A drained record with a part missing still says the batch was drained.
        drain = decision_match(DRAINED_TAG, record.get("opening") or body)
        if drain:
            drained.append(drain.group(1))
            continue

        for tag in DECISION_TAGS:
            match = decision_match(tag, body)
            if not match:
                continue
            pid, tail = match.group(1), match.group(2)
            if mine:
                # The gate, applied to the whole vocabulary and not only to the
                # approval: the proposer cannot approve, decline, exclude or
                # add anything — unless the console signed it (DRE-3754), in
                # which case `_decides` already said so.
                if tag == APPROVAL_TAG:
                    by_pipeline_approval = True
                    approval_receipt_refused = (record.get("receipt_refused")
                                                or approval_receipt_refused)
                else:
                    ignored.append(_ignored(
                        tag, _by_the_pipeline(tag, record),
                        _named_card(tail) if tag in PER_CARD_TAGS else None))
                break
            if tag == APPROVAL_TAG:
                approvals.append((index, pid))
            elif tag == DECLINE_TAG:
                reason = _REASON_TAIL.match(tail)
                if not reason:
                    # A decline nobody can act on. Read as absent rather than
                    # as a refusal: "no" with no reason leaves the CEO having
                    # stopped a batch and nobody able to fix it.
                    ignored.append(_ignored(
                        tag, f"`{tag}` carries no reason after the `—`, and a "
                             f"decline without one names nothing anybody can "
                             f"fix — it was read as absent"))
                else:
                    declines.append((index, pid, reason.group(1)))
            else:
                named = _card_tail(tail)
                if not named:
                    ignored.append(_ignored(
                        tag, f"`{tag}` names no card — the shape is "
                             f"`{MARK} {tag}: <id> DRE-N[ — <reason>]`"))
                    unread.append((pid, console_receipt.marker_line(body)))
                else:
                    per_card.append((tag, pid, *named))
            break

    approved, problem = _current_decision(approvals, declines,
                                          by_pipeline_approval,
                                          approval_receipt_refused)
    excluded, added, rewritten = {}, {}, {}
    for tag, pid, identifier, reason in per_card:
        if approved and pid != approved:
            ignored.append(_ignored(
                tag, f"`{tag}` names batch `{pid}`, and the batch approved on "
                     f"this card is `{approved}`", identifier))
            continue
        # The newest comment wins: a later marker replaces an earlier one for
        # the same card, whichever of the markers each of them is. A HOLD is
        # held back exactly as an exclusion is, for the batch it names
        # (DRE-4966) — the two differ only in what a LATER proposal does,
        # which is `standing_decisions`' question, not the drain's.
        excluded.pop(identifier, None)
        added.pop(identifier, None)
        rewritten.pop(identifier, None)
        bucket = (excluded if tag in HELD_BACK_TAGS
                  else rewritten if tag == REWRITE_ACCEPT_TAG else added)
        bucket[identifier] = {"tag": tag, "reason": reason}
    # A decider's per-card marker that names no card, about the approved
    # batch: quoted in the drain's record under its own heading (DRE-6642),
    # beside the `refused` row it has always had.
    unreadable = [line for p, line in unread if approved and p == approved]
    return {"approved": approved, "problem": problem, "excluded": excluded,
            "added": added, "rewritten": rewritten, "ignored": ignored,
            "drained": drained, "unreadable_decisions": unreadable}


def standing_decisions(records: list[dict]) -> dict:
    """The CEO's per-card answers on EVERY proposal on the standing card —
    `{"excluded": [...], "held": [...]}` (DRE-4966).

    `read_decisions` answers "what does the drain do with THIS batch", and
    reads a per-card marker only for the batch it names. This answers "what
    may the next proposal offer", and the answer outlives the proposal it was
    written on: a card excluded yesterday is not offered this morning.

      * `groom-excluded` is Don't do — the card is not proposed again;
      * `groom-held` is Hold — it may be proposed again, ranked last;
      * `groom-added` brings a card back from either, and so does
        `groom-rewrite-accepted` (DRE-6667), the newest word about it.

    The newest marker per card wins, on whichever proposal it was written,
    and only a decider's marker counts (`_decides`, DRE-2721 / DRE-3754): the
    proposer cannot take a card off its own offer. `records` is the WHOLE
    thread, vouched (`decision_records(..., whole_thread=True)`) — the
    answer about a card can be the oldest comment on the card.

    `unreadable` is the first line of every decider's per-card marker that
    names no card, written since the newest proposal on the thread — so the
    next proposal lists each one once, rather than nobody hearing that it did
    not count (DRE-6642).
    """
    last: dict[str, str] = {}
    unreadable: list[str] = []
    for record in records:
        body = record.get("body") or ""
        if _PROPOSAL_LINE.match(body.strip()):
            # Everything before this proposal was reported on it, or on one
            # before it.
            unreadable = []
            continue
        if not _decides(record):
            continue
        for tag in PER_CARD_TAGS:
            match = decision_match(tag, body)
            if not match:
                continue
            named = _card_tail(match.group(2))
            if named:
                last[named[0]] = tag
            else:
                unreadable.append(console_receipt.marker_line(body))
            break
    return {"excluded": sorted((c for c, t in last.items() if t == EXCLUDE_TAG),
                               key=_card_sort_key),
            "held": sorted((c for c, t in last.items() if t == HOLD_TAG),
                           key=_card_sort_key),
            "unreadable": unreadable}


def per_card_markers(records: list[dict], standing_card: str) -> list[dict]:
    """A vouched thread's per-card markers as `groom_memory`'s marker dicts
    (DRE-7824): `{"standing_card", "created_at", "kind", "proposal_id",
    "card", "tail"}`, in thread order.

    Read with the matcher every other reader uses (`decision_match`,
    `_card_tail`), and only for a record `_decides` accepts — the proposer
    cannot take a card off its own offer. A marker naming no card is not one
    here; `standing_decisions` lists it on the page (DRE-6642). A comment with
    no `created_at` takes the stamp of the newest comment before it that has
    one, or `NO_STAMP`, so it keeps its place rather than being dropped.
    """
    out = []
    stamp = NO_STAMP
    for record in records:
        stamp = record.get("created_at") or stamp
        if not _decides(record):
            continue
        body = record.get("body") or ""
        for tag in PER_CARD_TAGS:
            match = decision_match(tag, body)
            if not match:
                continue
            named = _card_tail(match.group(2))
            if named:
                out.append({"standing_card": standing_card, "created_at": stamp,
                            "kind": MEMORY_KINDS[tag],
                            "proposal_id": match.group(1), "card": named[0],
                            "tail": named[1]})
            break
    return out


def _card_tail(tail: str) -> tuple[str, str | None] | None:
    """`(card, reason)` off a per-card marker's tail, or None when the line
    names no card. The reason is None when nothing follows the card."""
    found = _CARD_TAIL.search(tail)
    if not found:
        return None
    return found.group(1), found.group(2) or None


def _named_card(tail: str) -> str | None:
    """The card an exclusion or addition names, for a marker being reported
    rather than honoured. None on a decline, which names none."""
    named = _card_tail(tail)
    return named[0] if named else None


def _current_decision(approvals: list[tuple[int, str]],
                      declines: list[tuple[int, str, str]],
                      by_pipeline_approval: bool,
                      receipt_refused: str | None = None,
                      ) -> tuple[str | None, str | None]:
    """The last word on this card: `(approved id, None)` or `(None, why not)`.

    A CEO who approves a batch and then declines it has declined it, and one
    who declines and then approves has approved it. Both lists carry the thread
    index each decision was written at, so "the newest" is a comparison and
    never an assumption about which marker outranks which.
    """
    if approvals or declines:
        newest_approval = approvals[-1][0] if approvals else -1
        if declines and declines[-1][0] > newest_approval:
            _, pid, reason = declines[-1]
            return None, (f"the newest decision on this card is a decline of "
                          f"batch `{pid}`: {reason}")
        return approvals[-1][1], None
    if by_pipeline_approval:
        refused = (f"; its console receipt was refused: {receipt_refused}"
                   if receipt_refused else "")
        return None, ("the only approval on this card was written by the "
                      "pipeline's own Linear identity — the proposer cannot "
                      f"approve its own proposal{refused}")
    return None, (f"no comment on this card opens with "
                  f"`{MARK} {APPROVAL_TAG}: <proposal id>` — nothing leaves "
                  f"Intake without the CEO approving a batch")


def approved_id(records: list[dict]) -> tuple[str | None, str | None]:
    """The proposal id the CEO approved on this card, or why there isn't one.

    Kept as the narrow reading of `read_decisions` for callers that only ask
    the yes/no question.
    """
    decisions = read_decisions(records)
    return decisions["approved"], decisions["problem"]


# --------------------------------------------------------------------------- #
# the repo switch (DRE-3403)                                                   #
# --------------------------------------------------------------------------- #

# The same anchoring `decision_match` uses, and for the same reason: a reader
# that matched the marker anywhere would read a sentence ABOUT holding a repo
# as a hold. What differs is the tail — a SLUG, `[a-z0-9][a-z0-9-]*`, and no
# proposal id, because a hold outlives the proposal it was written on. The
# lookahead is what stops `atlas.beta` reading as `atlas`: a slug that does not
# end where the label's own slug ends is not this repo's slug, and holding the
# wrong repo is worse than holding none.
_REPO_SWITCH_LINES = {
    tag: re.compile(rf"^\s*(?:{MARK}\s*)?{tag}\s*:\s*([a-z0-9][a-z0-9-]*)(?=\s|$)")
    for tag in REPO_TAGS
}


def repo_switch_match(tag: str, body: str | None):
    """`re.Match` for a repo switch opening `body`, or None — the ONE matcher.

    Group 1 is the repo slug. Both switches are read here, so a hold and a
    release cannot quietly arrive with different anchoring.
    """
    pattern = _REPO_SWITCH_LINES.get(tag)
    if pattern is None:                                   # pragma: no cover
        raise KeyError(f"{tag} is not one of the groomer's repo switches")
    return pattern.match((body or "").strip())


def held_repos(records: list[dict]) -> list[str]:
    """The repos that are switched off right now, read off a whole thread.

    The NEWEST marker per slug wins — a release after a hold switches the repo
    back on, and a hold after that switches it off again — so this is one
    switch read in thread order rather than two lists that can disagree.
    `records` is `linear_ops.comment_records(card, whole_thread=True)`: a hold
    is not bound to a proposal, so the current answer can be the OLDEST comment
    on the card, and the fifty-comment window would lose it.

    Honoured only when the author is not the pipeline's own Linear identity
    (DRE-2721). The gate matters most in the release direction: a proposer that
    could switch a repo back on could undo the CEO's own answer and propose the
    cards anyway. A marker it wrote is ignored and named in the run log, so a
    hold that did nothing is visible rather than silent.
    """
    switch: dict[str, bool] = {}
    ignored: list[tuple[str, str]] = []
    for record in records:
        body = record.get("body") or ""
        for tag in REPO_TAGS:
            match = repo_switch_match(tag, body)
            if not match:
                continue
            if not _decides(record):
                ignored.append((tag, match.group(1),
                                record.get("receipt_refused")))
            else:
                switch[match.group(1)] = tag == REPO_HOLD_TAG
            break
    for tag, slug, refused in ignored:
        receipt = (f" (its console receipt was refused: {refused})"
                   if refused else "")
        print(f"groomer: `{MARK} {tag}: {slug}` was written by the pipeline's "
              f"own Linear identity{receipt}, so it was ignored — the proposer "
              f"does not switch a repo off or back on", file=sys.stderr)
    return sorted(slug for slug, held in switch.items() if held)


def offered(cards: list[dict], held) -> list[dict]:
    """The lane minus every card whose repo is switched off (DRE-3403).

    ONE definition. `_build` filters before it builds the census the model
    reads and `propose` filters before it sequences, and two filters is two
    chances for a held card to reach the model or the batch.
    """
    slugs = set(held)
    return [card for card in cards if repo_of(card) not in slugs]


def held_repo_rows(cards: list[dict], held) -> list[dict]:
    """`[{"repo": <slug>, "cards": <n>}]` — one row per held slug, biggest
    first, then alphabetical.

    A slug with no cards in the lane still gets a row: the CEO switched that
    repo off, and a hold that rendered nothing would read as a hold nobody
    honoured.
    """
    counts = Counter(repo_of(card) for card in cards)
    return sorted(({"repo": slug, "cards": counts.get(slug, 0)}
                   for slug in dict.fromkeys(held)),
                  key=lambda row: (-row["cards"], row["repo"]))


def blocked_by_held(on_offer: list[dict], cards: list[dict], held) -> list[dict]:
    """Batchable cards a card in a HELD repo blocks, one row per pair.

    The hold takes the blocker out of the offer, and the ordering constraint
    goes with it — so the blocked card sequences as though nothing held it.
    It is NAMED rather than dropped: `blockedBy` is the relation the promotion
    gate reads, so the dependency gate holds it later anyway, and a groomer
    that quietly removed it would be answering a question nobody asked it.
    """
    slugs = set(held)
    held_cards = {card["identifier"]: repo_of(card) for card in cards
                  if repo_of(card) in slugs}
    rows = []
    for card in on_offer:
        for blocker in blockers_of(card):
            if blocker in held_cards:
                rows.append({"identifier": card["identifier"],
                             "blocked_by": blocker,
                             "repo": held_cards[blocker]})
    return sorted(rows, key=lambda row: (_card_sort_key(row["identifier"]),
                                         _card_sort_key(row["blocked_by"])))


# The proposal's own heading, and the one line that names the lane. Both are
# written by `render_proposal` a few dozen lines up, and read back here: the
# render and this parser are two halves of ONE contract, so the round trip is
# asserted in tests/test_groomer_approval_gate.py rather than assumed.
#
# `[ \t]`, NEVER `\s` (DRE-3712). `\s` matches a newline, so `cycle\s+(.*)`
# walked off the end of a heading with no cycle on it, across the blank line,
# and captured the paragraph below — which is how reading the 2026-09-04
# comment on DRE-2840 answers "cycles 0 and 0", two numbers quoted out of a
# sentence. The clause is optional here because `title_line` stops writing it
# when there is no cycle to name, and old comments do not re-render: the reader
# meets both shapes and must take a cycle from neither wrongly. This is the
# same fix as the console's copy of the pattern, which is where the CEO saw it
# (`console/backend/groom_proposal.py` in agent-bureau, DRE-3708).
_PROPOSAL_HEADING = re.compile(
    r"^#[ \t]+Groom proposal[ \t]+`([0-9a-f]{6,})`"
    r"(?:[ \t]+—[ \t]+cycle[ \t]*(.*))?$", re.M)
_LANE_LINE = re.compile(
    r"^\d+[ \t]+cards?[ \t]+of[ \t]+\d+[ \t]+in[ \t]+(.+?)[ \t]+are proposed"
    r"(?:[ \t]+for cycle\b|,)", re.M)
_BATCH_HEADING = "## The batch, in order"
_BATCH_ROW = re.compile(r"^\|\s*(\d+)\s*\|\s*(DRE-\d+)\s*\|")
# A cell boundary in the Cancel table: a pipe no backslash escapes. The render
# escapes every pipe inside a title or a reason (`_whole_cell`), so splitting
# here puts the reason in the seventh cell whatever the title says (DRE-4727).
_UNESCAPED_PIPE = re.compile(r"(?<!\\)\|")


def parse_proposal_comment(body: str | None) -> dict | None:
    """A posted proposal comment, read back as the record the drain moves.

    `{"id", "lane", "cycles", "batch": [{"identifier", "position", …}]}`, or
    None when the comment is not a proposal. The marker must OPEN the comment,
    the same anchoring `already_proposed` uses and for the same reason: a
    comment that mentions the marker mid-sentence is prose ABOUT a proposal.

    Only the first two cells of a batch row are load-bearing — the position and
    the card. The rest are read defensively, because a card title carrying a
    pipe would shift every column after it and the drain must not move a
    different card because somebody wrote a `|` in a title.

    Since DRE-4733 the record also carries `"cancel": [{"identifier",
    "position", "repo", "reason"}]`, read from the table under
    `CANCEL_HEADING` (DRE-4727): cells split on an unescaped pipe, the reason
    the SEVENTH cell with `\\|` unescaped, because the reason is the line the
    drain writes onto the card it cancels. No section reads as `[]` — the
    render leaves it out when nothing is proposed for cancellation.

    Since DRE-6665 it also carries `"not_ready": [{"identifier", "position",
    "rule", "reason", "condition"}]`, read from the table under
    `NOT_READY_HEADING` the same way — the first three cells load-bearing, the
    last two with `\\|` unescaped. No section reads as `[]`.

    Since DRE-6666 it also carries `"rewrite": [{"identifier", "position"}]`,
    read from the table under `REWRITE_HEADING` — the first two cells
    load-bearing. No section reads as `[]`. Each row also carries `repo`, its
    fourth cell (DRE-6667), so a repo the CEO switched off holds a rewrite
    back as it holds any other card.
    """
    text = body or ""
    marker = _PROPOSAL_LINE.match(text.strip())
    if not marker:
        return None
    heading = _PROPOSAL_HEADING.search(text)
    lane = _LANE_LINE.search(text)
    batch = []
    for line in _section(text, _BATCH_HEADING):
        row = _BATCH_ROW.match(line.strip())
        if not row:
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        batch.append({
            "position": int(row.group(1)),
            "identifier": row.group(2),
            "repo": cells[3] if len(cells) > 3 else "",
            "epic": cells[4] if len(cells) > 4 else "",
            "title": cells[5] if len(cells) > 5 else "",
        })
    cancel = []
    for line in _section(text, CANCEL_HEADING):
        row = _BATCH_ROW.match(line.strip())
        if not row:
            continue
        # The first and last pieces are the outside of the leading and
        # trailing pipes, so the seven cells are everything between.
        cells = [c.strip() for c in _UNESCAPED_PIPE.split(line.strip())[1:-1]]
        cancel.append({
            "identifier": row.group(2),
            "position": int(row.group(1)),
            "repo": cells[3] if len(cells) > 3 else "",
            "reason": cells[6].replace("\\|", "|") if len(cells) > 6 else "",
        })
    not_ready = []
    for line in _section(text, NOT_READY_HEADING):
        row = _BATCH_ROW.match(line.strip())
        if not row:
            continue
        cells = [c.strip() for c in _UNESCAPED_PIPE.split(line.strip())[1:-1]]
        not_ready.append({
            "identifier": row.group(2),
            "position": int(row.group(1)),
            "rule": cells[2] if len(cells) > 2 else "",
            "reason": cells[6].replace("\\|", "|") if len(cells) > 6 else "",
            "condition": cells[7].replace("\\|", "|") if len(cells) > 7 else "",
        })
    rewrite = []
    for line in _section(text, REWRITE_HEADING):
        row = _BATCH_ROW.match(line.strip())
        if row:
            cells = [c.strip() for c in _UNESCAPED_PIPE.split(line.strip())[1:-1]]
            rewrite.append({"identifier": row.group(2),
                            "position": int(row.group(1)),
                            "repo": cells[3] if len(cells) > 3 else ""})
    return {
        "id": marker.group(1),
        "lane": lane.group(1).strip() if lane else None,
        # `group(2)` is None on a heading that names no cycle — a batch with no
        # cards, and the drain has nothing to assign anyway (DRE-3712).
        "cycles": [int(n) for n in re.findall(r"\d+", heading.group(2) or "")]
                  if heading else [],
        "batch": sorted(batch, key=lambda r: r["position"]),
        "cancel": sorted(cancel, key=lambda r: r["position"]),
        "not_ready": sorted(not_ready, key=lambda r: r["position"]),
        "rewrite": sorted(rewrite, key=lambda r: r["position"]),
    }


def _section(text: str, heading: str) -> list:
    """The lines under `heading`, up to the next `## ` heading — none when the
    heading is absent."""
    lines, inside = [], False
    for line in text.splitlines():
        if line.strip() == heading:
            inside = True
            continue
        if inside and line.startswith("## "):
            break
        if inside:
            lines.append(line)
    return lines


def proposal_record(pid: str, records: list[dict]) -> dict | None:
    """The proposal comment on this card carrying `pid`, parsed — or None.

    The comment and not the run artifact, deliberately. Three reasons, and the
    first is the whole point: the comment is the thing the CEO actually READ
    before approving, and the approval is a reply to it in the same thread, so
    the record and the consent to it are one object read with one credential.
    The artifact is a by-product of a run — it expires (30 days), it needs a
    second credential into GitHub Actions, and finding the right one means
    searching runs for the id, which is a re-derivation of a different kind.
    """
    for record in records:
        parsed = parse_proposal_comment(record.get("body"))
        if parsed and parsed["id"] == pid:
            return parsed
    return None


def _whole(value) -> bool:
    """A whole number as JSON gives one: an int, never a bool or a float."""
    return isinstance(value, int) and not isinstance(value, bool)


def read_drain_pacing(path: Path | None = None
                      ) -> tuple[tuple[int, int, int], str | None]:
    """`((at_once, gap_seconds, max_wait_seconds), why)` off the drain's pace
    file (DRE-10530) — `DRAIN_PACING_CONFIG` unless `path` is given, read
    when called. `why` is None when the file was read as it stands, and
    otherwise says why the drain falls back to `DRAIN_PACE_FALLBACK`: an
    unreadable or invalid file never stops a drain.

    Invalid is `at_once` not a whole number of at least 1, `gap_seconds` not
    a whole number of at least 0, or `max_wait_seconds` not a whole number
    from 0 to `DRAIN_WAIT_CEILING_SECONDS`."""
    path = DRAIN_PACING_CONFIG if path is None else path
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return DRAIN_PACE_FALLBACK, f"{Path(path).name} could not be read ({e})"
    if not isinstance(data, dict):
        return DRAIN_PACE_FALLBACK, f"{Path(path).name} holds no JSON object"
    rules = (("at_once", 1, None), ("gap_seconds", 0, None),
             ("max_wait_seconds", 0, DRAIN_WAIT_CEILING_SECONDS))
    values = []
    for key, low, high in rules:
        value = data.get(key)
        if not _whole(value) or value < low or (high is not None
                                                and value > high):
            wanted = (f"a whole number from {low} to {high}" if high is not None
                      else f"a whole number of at least {low}")
            return DRAIN_PACE_FALLBACK, (
                f"{Path(path).name} `{key}` is {json.dumps(value)}, "
                f"not {wanted}")
        values.append(value)
    return (values[0], values[1], values[2]), None


def drain_pacing() -> tuple[int, int, int]:
    """`(at_once, gap_seconds, max_wait_seconds)` the drain moves cards into
    Planning at (DRE-10530): `config/drain-pacing.json`, read relative to
    this script's own repository root, or `DRAIN_PACE_FALLBACK` when that
    file is unreadable or invalid."""
    return read_drain_pacing()[0]


def drain_pace(n: int, at_once: int, gap_seconds: int,
               max_wait_seconds: int) -> tuple[int, int]:
    """`(waits, gap)` for `n` cards moved in groups of `at_once`: one wait
    between each two groups and never before the first or after the last,
    each `gap` seconds, so the waiting is at most `max_wait_seconds` for any
    `n`. With no wait the gap is `gap_seconds`, which is never used."""
    groups = -(-n // at_once) if n else 0
    waits = max(groups - 1, 0)
    if not waits:
        return 0, gap_seconds
    return waits, min(gap_seconds, max_wait_seconds // waits)


def drain_pace_line(n: int, *, to: str, at_once: int, gap: int,
                    gap_seconds: int, max_wait_seconds: int,
                    fell_back: str | None) -> str:
    """The one line the drain prints before its first move (DRE-10530),
    opening with `DRAIN_PACE_TAG`."""
    line = (f"{DRAIN_PACE_TAG} {n} card(s) to {to} in groups of {at_once}, "
            f"{gap} s apart, at most {max_wait_seconds} s of waiting "
            f"(config/{DRAIN_PACING_CONFIG.name})")
    if gap < gap_seconds:
        line += (f" — gap shortened from {gap_seconds} s to fit "
                 f"{max_wait_seconds} s")
    if fell_back:
        line += f" — fell back: {' '.join(fell_back.split())}"
    return line


#: The two signals a canceled run reaches the drain with: the runner's
#: SIGINT, then its SIGTERM, each forwarded by the Groom step as SIGTERM.
_STOP_SIGNALS = (signal.SIGINT, signal.SIGTERM)


def _ignore_stop_signals() -> None:
    """Both signals ignored from here, so the runner's second signal does not
    cut the refusal's write short. `drain` puts the old handlers back."""
    if threading.current_thread() is not threading.main_thread():
        return
    for signum in _STOP_SIGNALS:
        signal.signal(signum, signal.SIG_IGN)


def _stop_drain(signum, frame):
    """SIGINT or SIGTERM during a drain: a KeyboardInterrupt, whichever it
    was and whatever disposition the process inherited — a background job of
    a non-interactive shell starts with SIGINT ignored."""
    _ignore_stop_signals()
    raise KeyboardInterrupt(f"signal {signum}")


def _install_stop_handlers() -> dict:
    """The drain's own handlers for both signals, and the ones they replace.
    Only the main thread can install a handler, so elsewhere this is none."""
    if threading.current_thread() is not threading.main_thread():
        return {}
    before = {signum: signal.getsignal(signum) for signum in _STOP_SIGNALS}
    for signum in _STOP_SIGNALS:
        signal.signal(signum, _stop_drain)
    return before


def _restore_stop_handlers(before: dict) -> None:
    for signum, handler in before.items():
        if handler is not None:
            signal.signal(signum, handler)


def drain(lops, *, card: str, lane: str = "Intake", to: str = DRAIN_TO,
          sleep=None) -> dict:
    """Execute exactly what the CEO agreed: the approved Planning list to
    Planning and the approved Cancel list to Canceled — minus every exclusion
    on either list and every card in a repo the CEO has switched off, plus
    every addition — in the order the record carries.

    The batch is READ, never re-derived (DRE-3338): the approval names an id,
    the proposal comment carrying that id is the record, and its two tables
    are the two lists (DRE-4727). The CEO's per-card decisions (DRE-3370) are
    read off the same thread and adjust them: an excluded card stays where it
    is, whichever list it is on; an added card moves to Planning after the
    batch, on the batch's own cycle. The repo switch (DRE-3403) is read off
    that same thread at DRAIN time, so a hold written after the proposal was
    posted still holds its cards back — `held back`, `repo held: <slug>` —
    while the rest moves. No model is called and the population is never
    re-read — a drain is a move, not a judgement.

    A card moved to Planning has its `🧺 groom-moved: <id> — …` note written
    on it first (`moved_note`, DRE-3326), naming its position on the approved
    list, the drain as its writer and this card as the batch's, so the batch
    is findable from each card it moved.

    An agreed Cancel card is cancelled with its reason written on it first,
    as `🧺 groom-cancelled: <id> — <reason>`, and moves to `Canceled` — never
    `Done`, and never onto a cycle (DRE-4733). A card on either list that has
    already left the lane since the proposal is an `already gone` row naming
    the lane it is in now, and the rest of the agreement still stands.

    Every approved card goes to Planning on the one drain, with no slot
    count (DRE-8619): the batch in its order, then the additions, then the
    accepted rewrites. From DRE-5326 to DRE-8619 the drain moved no more
    cards than there were free planner slots and queued the rest in Intake,
    labelled, for the reconcile sweep to release (DRE-5435); the
    planner cap that rationing served was removed on 2026-10-31 (epic
    DRE-8539, `architecture/decisions/adr-planner-cap-removed.md`), so the
    queue went with it.

    Refuses, before any card moves: a closed pen, a closing destination, a
    missing / pipeline-written / declined approval, an approval whose proposal
    is not on the card, a batch already drained, and a cycle Linear does not
    carry. Every refusal but the destination is written onto the card as
    `🧺 groom-drain-refused: <id> — <reason>`.
    """
    sandbox = groom_sandbox.card()
    if sandbox and card.strip() == sandbox:
        # Before the card is read, as below: there is no batch to name.
        raise SandboxNeverDrained(
            f"{card} is the sandbox groom card ({groom_sandbox.CONFIG.name}) — "
            "a sandbox proposal is never drained, and nothing on it moves")
    if to in NEVER_WRITES or to == CANCEL_TO:
        # Before the card is read, so there is no batch to name and nothing to
        # write down: a bad invocation, not a refused batch.
        raise WillNotClose(
            f"the drain will not write the Planning list to {to!r}: it never "
            f"closes a card, and it writes {CANCEL_TO!r} only for an agreed row "
            f"of the approved Cancel table")
    # SIGINT and SIGTERM raise KeyboardInterrupt for the whole drain
    # (DRE-10530), and the handlers in place before it are put back once it
    # returns or raises, after any refusal is written.
    before = _install_stop_handlers()
    try:
        try:
            return _drain(lops, card=card, lane=lane, to=to, sleep=sleep)
        except DrainRefused as refusal:
            # ONE writer for every refusal, at the ONE place they all pass
            # through. A drain that refuses a batch and says so only in a
            # workflow log is a stall with an alibi, and a refusal each raiser
            # had to remember to post is a refusal one of them eventually
            # will not.
            lops.cmd_comment(card, drain_refused_record(refusal.batch, str(refusal)))
            raise
    finally:
        _restore_stop_handlers(before)


def _drain(lops, *, card: str, lane: str = "Intake", to: str = DRAIN_TO,
           sleep=None) -> dict:
    """`drain` proper — every exit is a return or a DrainRefused, or a
    KeyboardInterrupt from a signal outside the move loop (DRE-10530).

    `sleep` is the wait between paced groups; None is the module's `_sleep`,
    looked up now rather than when this was defined, so a test that patches
    it reaches it.

    The defaults are `drain`'s own, restated rather than dropped: the lane a
    write reaches is read off the call site's enclosing signature
    (`ready_lane_writers.py`), and a parameter with no default is a destination
    nothing can read. The Cancel list's destination is not a parameter at all:
    it is `CANCEL_TO`, named at its own call site.
    """
    # Reads only, and they decide nothing yet: the hold below has to be able to
    # say how big the batch behind the pen is, and the only place that number
    # exists now is the record itself. The WHOLE thread, paginated: a proposal
    # card carries one comment per per-card decision, and the approval is the
    # OLDEST of them — the first thing to fall out of a fifty-comment window.
    records = decision_records(lops, card, whole_thread=True)
    decisions = read_decisions(records)
    pid, problem = decisions["approved"], decisions["problem"]
    record = proposal_record(pid, records) if pid else None
    # The id a refusal names: the approved batch, else the newest proposal on
    # the card, else nothing readable at all.
    named = pid or _newest_proposal_id(records) or NO_BATCH_ID

    if INTAKE_HOLD is not None:
        # Ahead of the approval's verdict: the hold is the operator's answer
        # about the LANE, not about this batch. Said out loud once per pass so
        # a held drain reads as refused rather than as a run that moved nothing.
        raise IntakeHeld(intake_controls.notice(
            INTAKE_HOLD,
            len(record["batch"]) if record else 0,
            f"the batch approved on {card}" if record
            else f"no approved batch on {card}"), batch=named)
    if problem:
        raise NotApproved(problem, batch=named)
    if pid in decisions["drained"]:
        raise AlreadyDrained(
            f"batch {pid} has already been drained — a `{MARK} {DRAINED_TAG}: "
            f"{pid}` record stands on {card}, and that record is the receipt "
            f"for cards that have already moved; re-propose if the lane needs "
            f"draining again", batch=named)
    broken = broken_proposal(pid, records) if record is None else None
    if broken:
        raise NoProposalRecord(
            f"the approval on {card} names batch {pid}, which was posted in "
            f"parts, and {broken} — a list is never read short, so nothing "
            f"moved; re-post the proposal and approve it again", batch=named)
    if record is None:
        raise NoProposalRecord(
            f"the approval on {card} names batch {pid}, and no proposal comment "
            f"on this card carries that id — the drain moves the batch that was "
            f"written down, so re-post the proposal (it may have scrolled out of "
            f"the comments this reads) and approve it again", batch=named)

    lane = record["lane"] or lane
    cycle = _approved_cycle(lops, record)
    # The repo switch, read at DRAIN time off the same thread (DRE-3403), so a
    # hold written AFTER the proposal was posted never drains a card the CEO
    # has switched off.
    held = held_repos(records)
    # Every card the CEO agreed, before any draft is read: the lanes below
    # are read for all of them.
    plan = _drain_plan(record, decisions, lane=lane, held=held)

    # Every card the drain would write to, read ONCE and before anything
    # moves. A card that has left the lane since the proposal — Done, already
    # Canceled, moved by hand — cannot be moved, and the rest of what the CEO
    # agreed still stands (DRE-4733): it is an `already gone` row naming the
    # lane it is in now. It used to refuse the whole batch, which on 2026-09-16
    # cost the CEO a second approval of a batch two stale rows away from right.
    issues, gone = {}, {}
    for row in plan["moving"] + plan["cancelling"]:
        issues[row["identifier"]] = issue = lops.get_issue(row["identifier"])
        now = ((issue or {}).get("state") or {}).get("name")
        if now != lane:
            gone[row["identifier"]] = now or "a lane this run could not read"
    # A sandbox card (DRE-9563), off the same read: the real proposal never
    # offers one now, but an approved proposal posted before that could name
    # one on any route — the Planning list, the Cancel list, an addition or
    # an accepted rewrite. It is held back and nothing is written to it. A
    # card already gone keeps that row.
    sandboxed = {identifier for identifier, issue in issues.items()
                 if identifier not in gone and groom_sandbox.labeled(issue)}
    # Each accepted rewrite's draft (DRE-6667), read before anything is
    # written: the card's description and its whole thread, for the newest
    # draft the pipeline wrote against that very body. None is a refused
    # row, never a write.
    drafts = {row["identifier"]: accepted_draft(lops, row["identifier"],
                                                record["id"])
              for row in plan["moving"]
              if row["outcome"] == "rewritten" and row["identifier"] not in gone
              and row["identifier"] not in sandboxed}
    # The same pure plan with any gone card and any sandbox card taken out of
    # the writes, so each one's row says what happened to it and nothing is
    # written to it.
    plan = _drain_plan(record, decisions, lane=lane, held=held, gone=gone,
                       drafts=drafts, sandbox=sandboxed)

    rewritten = []
    for row in plan["moving"]:
        if row.get("outcome") != "rewritten" or row.get("resumed"):
            # A resumed rewrite (DRE-10530) already carries the draft an
            # earlier drain of this proposal wrote, under its note: no second
            # note and no second write.
            continue
        # The old body on record first, then the new body, and only then the
        # lane below. A crash leaves a card in Intake with its old body, or
        # with the new one and a note naming the old, never a moved card
        # nobody can explain.
        lops.cmd_comment(row["identifier"], rewritten_note(
            record["id"], row["draft_pid"], row["previous"]))
        lops.set_description(row["identifier"], row["draft"])
        rewritten.append(row["identifier"])

    # THE PACE (DRE-10530). Every row of `moving` — the batch, the additions
    # and the accepted rewrites alike — dispatches its plan run when it lands
    # in Planning, so every one is counted and paced: groups of `at_once`, a
    # wait between groups and never before the first or after the last, the
    # waiting capped at `max_wait_seconds` whatever the batch size. The
    # rewrite loop above and the Cancel loop below dispatch nothing and are
    # not paced.
    sleep = _sleep if sleep is None else sleep
    (at_once, gap_seconds, max_wait_seconds), fell_back = read_drain_pacing()
    moving = plan["moving"]
    _, gap = drain_pace(len(moving), at_once, gap_seconds, max_wait_seconds)
    print(drain_pace_line(len(moving), to=to, at_once=at_once, gap=gap,
                          gap_seconds=gap_seconds,
                          max_wait_seconds=max_wait_seconds,
                          fell_back=fell_back), flush=True)

    moved = []
    # A card is in flight from the start of its note until its `cmd_state`
    # returns: a stop inside that span may land after Linear moved it and
    # before `moved` names it, so the refusal names it on its own.
    in_flight = None
    try:
        for index, row in enumerate(moving):
            if index and index % at_once == 0:
                # After a group's last move, before the next card's note.
                sleep(gap)
            in_flight = row["identifier"]
            # The note first, as a cancelled card's reason is: a crash before
            # the lane write leaves a card in Intake naming the batch that
            # tried to move it, never a card in Planning nobody can say why
            # about.
            lops.cmd_comment(row["identifier"],
                             moved_note(record["id"], position=row["position"],
                                        of=len(record["batch"]),
                                        batch_card=card, frm=lane, to=to))
            if cycle[1]:
                # Only a cycle the record actually named. A proposal with an
                # empty batch resolves none, and writing `cycleId: null` onto a
                # card an addition reached in for would CLEAR the cycle it
                # already had — a silent edit nobody approved.
                lops.gql(SET_CYCLE, {"id": issues[row["identifier"]]["id"],
                                     "input": {"cycleId": cycle[1]}})
            lops.cmd_state(row["identifier"], to)
            moved.append(row["identifier"])
            in_flight = None
    except KeyboardInterrupt:
        # Both signals ignored until the refusal is written: the runner's
        # second signal comes 7500 ms after its first.
        _ignore_stop_signals()
        raise DrainInterrupted(
            stopped_partway_reason(moving, moved, in_flight, lane=lane, to=to),
            batch=record["id"]) from None

    cancelled = []
    for row in plan["cancelling"]:
        # The reason first, then the lane, and no cycle: a cancelled card is
        # not scheduled. A crash between the two leaves a card in Intake
        # carrying a note that names the batch — visible, and re-proposable —
        # never a Canceled card nobody can say why about.
        lops.cmd_comment(row["identifier"],
                         cancelled_note(record["id"], row["reason"]))
        lops.cmd_state(row["identifier"], CANCEL_TO)
        cancelled.append(row["identifier"])

    result = {"moved": moved,
              "held_back": [r["identifier"] for r in plan["held_back"]],
              "added": [r["identifier"] for r in plan["moving"]
                        if r["outcome"] == "added"],
              "rewritten": rewritten,
              "cancelled": cancelled,
              "already_gone": list(gone),
              "refused": plan["ignored"],
              "unreadable_decisions": decisions["unreadable_decisions"],
              "rows": plan["rows"], "to": to, "from": lane,
              "cycle": cycle[0], "proposal": record["id"]}
    lops.cmd_comment(card, drained_record(result))
    return result


def stopped_partway_reason(moving: list[dict], moved: list[str],
                           in_flight: str | None, *, lane: str,
                           to: str = DRAIN_TO) -> str:
    """The one-line reason of a drain stopped partway (DRE-10530): how many of
    `moving` reached `to`, the card in flight when it stopped, if any — it may
    have moved, so it is counted neither as moved nor as still in the lane —
    and every other card still in `lane`, in `moving`'s order."""
    done = set(moved)
    still = [row["identifier"] for row in moving
             if row["identifier"] not in done and row["identifier"] != in_flight]
    reason = f"stopped partway: moved {len(moved)} of {len(moving)} to {to}; "
    if in_flight:
        reason += f"in flight when stopped, may have moved: {in_flight}; "
    reason += (f"still in {lane}: {', '.join(still) or 'none'}; a drain of "
               f"this batch again moves only the cards still in {lane}")
    return reason


def _drain_plan(record: dict, decisions: dict, *, lane: str, held=(),
                gone: dict | None = None,
                drafts: dict | None = None, sandbox=()) -> dict:
    """Both lists minus the exclusions and the held repos, plus the additions,
    and the table row every card involved gets.

    Rows follow the PROPOSAL's own order first, so a reader can lay the record
    beside the proposal and go down both together: the Planning list, then the
    additions in the order the CEO wrote them, then the Cancel list, then any
    decision the drain would not honour. One row per card on either list.

    An exclusion holds a card back on EITHER list, and so does a repo the CEO
    has switched off — through the SAME per-card row (DRE-3403): one way for a
    card to stay behind, one row shape in the record. An addition only ever
    reaches the Planning list: one naming a card on the Cancel list is the
    CEO's word that it is wanted, so it moves to Planning and is not cancelled.

    `gone` maps a card to the lane it is in now when it has left `lane` since
    the proposal (DRE-4733): it is taken out of every write and its row says
    `already gone`, with that lane as the why.

    `sandbox` is the cards whose read carries `groom_sandbox.REPO_LABEL`
    and that are not gone (DRE-9563): on any route — the Planning list, the
    Cancel list, an addition, an accepted rewrite — each is `held back`
    with `groom_sandbox.SANDBOX_CARD_REASON` as its why, and is in neither
    `moving` nor `cancelling`. It is read last: the CEO's exclusion or hold,
    a switched-off repo, `rewrite not accepted` and `already gone` each keep
    the row they give.

    Nothing is rationed (DRE-8619): every card left after the exclusions,
    the held repos and the gone cards is in `moving`, in the record's order.

    The Rewrite first table (DRE-6667) follows the additions. A card on it
    the CEO accepted moves as an addition does — into `moving`, after the
    batch and the additions, with `"outcome": "rewritten"` and its draft —
    and one with no acceptance is `held back`,
    `rewrite not accepted`. `drafts` maps an accepted card to
    `accepted_draft`'s answer: None there is a `refused` row, `no draft of
    the pipeline's own for the card's current body`, and no write. `drafts`
    None is the first pass, before any draft is read: every accepted card is
    taken to have one, so its lane is read. An acceptance
    naming a card not on the table is ignored, as a stray exclusion is.
    A draft `{"resumed": True, "draft_pid"}` is a card an earlier drain of
    this proposal already rewrote and was stopped before it moved
    (DRE-10530): it moves as `rewritten`, with that as its why, and the
    drain writes it no second note and no second description.
    """
    excluded, added = decisions["excluded"], dict(decisions["added"])
    accepted = decisions.get("rewritten") or {}
    to_rewrite = record.get("rewrite") or []
    on_rewrite = {row["identifier"] for row in to_rewrite}
    gone = gone or {}
    sandbox = set(sandbox or ())
    switched_off = set(held)
    in_batch = {row["identifier"] for row in record["batch"]}
    to_cancel = record.get("cancel") or []
    on_a_list = (in_batch | {row["identifier"] for row in to_cancel}
                 | on_rewrite)
    ignored = list(decisions["ignored"])
    # Accepted cards with no draft to write — counted with the refused
    # decisions, but each already has its own row.
    no_draft: list[dict] = []

    # An exclusion can only take a card OFF a list. One naming a card on
    # neither holds nothing back — and reading it as a decision would let a
    # marker invent a card into a record it is not in.
    for identifier, mark in excluded.items():
        if identifier not in on_a_list:
            ignored.append(_ignored(
                mark["tag"],
                f"`{mark['tag']}` names a card on neither approved list, so "
                f"there was nothing to hold back", identifier))
    # An acceptance can only take a card off the Rewrite first table: one
    # naming any other card has no draft the CEO was shown to accept.
    for identifier, mark in accepted.items():
        if identifier not in on_rewrite:
            ignored.append(_ignored(
                mark["tag"],
                f"`{mark['tag']}` names a card not on the Rewrite first "
                f"table, so there was no draft to accept", identifier))

    moving, cancelling, held_back, rows = [], [], [], []

    def kept(row) -> bool:
        """Held back by an exclusion or a switched-off repo — its row written."""
        identifier = row["identifier"]
        mark = excluded.get(identifier)
        if mark:
            held_back.append(row)
            rows.append({"identifier": identifier, "outcome": "held back",
                         "why": _marker_why(mark)})
            return True
        # The record's own repo cell — the repo the CEO was looking at when
        # they approved the batch, and the one the hold is about.
        if row.get("repo") in switched_off:
            held_back.append(row)
            rows.append({"identifier": identifier, "outcome": "held back",
                         "why": f"repo held: {row['repo']}"})
            return True
        return False

    def left(identifier: str) -> bool:
        """Already out of the lane — its row written, and no write owed."""
        if identifier not in gone:
            return False
        rows.append({"identifier": identifier, "outcome": "already gone",
                     "why": gone[identifier]})
        return True

    def sandboxed(row) -> bool:
        """A sandbox card (DRE-9563) — held back, its row written, and
        nothing written to it."""
        if row["identifier"] not in sandbox:
            return False
        held_back.append(row)
        rows.append({"identifier": row["identifier"], "outcome": "held back",
                     "why": groom_sandbox.SANDBOX_CARD_REASON})
        return True

    for row in record["batch"]:
        identifier = row["identifier"]
        if kept(row):
            continue
        if identifier in added:
            # Already in the batch: the addition asks for something that is
            # happening anyway, so it is reported rather than acted on.
            ignored.append(_ignored(
                added.pop(identifier)["tag"],
                f"`{ADD_TAG}` names a card already in the approved batch",
                identifier))
        if left(identifier) or sandboxed(row):
            continue
        moving.append({**row, "outcome": "moved"})
        rows.append({"identifier": identifier, "outcome": "moved",
                     "why": f"proposal `{record['id']}` position "
                            f"{row['position']}"})

    for identifier, mark in added.items():
        if left(identifier) or sandboxed({"identifier": identifier,
                                          "position": None}):
            continue
        moving.append({"identifier": identifier, "position": None,
                       "outcome": "added"})
        rows.append({"identifier": identifier, "outcome": "added",
                     "why": _marker_why(mark)})

    for row in to_rewrite:
        identifier = row["identifier"]
        if identifier in added:
            # Its row is the addition's, written above: the CEO's newest word
            # about it moved it with the body it has.
            continue
        if kept(row):
            continue
        if identifier not in accepted:
            held_back.append(row)
            rows.append({"identifier": identifier, "outcome": "held back",
                         "why": "rewrite not accepted"})
            continue
        if left(identifier) or sandboxed(row):
            continue
        draft = drafts.get(identifier) if drafts is not None else {}
        if draft is None:
            no_draft.append(_ignored(
                accepted[identifier]["tag"],
                "no draft of the pipeline's own for the card's current body",
                identifier))
            rows.append({"identifier": identifier, "outcome": "refused",
                         "why": no_draft[-1]["why"]})
            continue
        # No position: the card was never on the Planning list, so its
        # `groom-moved` note says what an addition's says.
        moving.append({**row, **draft, "position": None,
                       "outcome": "rewritten"})
        if draft.get("resumed"):
            # An earlier drain of this proposal wrote the draft and was
            # stopped before the move (DRE-10530): moved with its body.
            why = (f"draft written by an earlier drain of proposal "
                   f"{record['id']} — moved with the body it carries")
        else:
            why = (f"proposal `{record['id']}` Rewrite first position "
                   f"{row['position']} — draft `{draft.get('draft_pid')}`")
        rows.append({"identifier": identifier, "outcome": "rewritten",
                     "why": why})

    for row in to_cancel:
        identifier = row["identifier"]
        if identifier in added:
            # Its row is the addition's, written above: it went to Planning.
            continue
        if kept(row) or left(identifier) or sandboxed(row):
            continue
        cancelling.append({**row, "outcome": "cancelled"})
        rows.append({"identifier": identifier, "outcome": "cancelled",
                     "why": f"proposal `{record['id']}` Cancel position "
                            f"{row['position']} — {_whole_cell(row['reason'])}"})

    for mark in ignored:
        if mark["identifier"] and mark["identifier"] in on_a_list:
            # The card has a row already, carrying what actually happened to
            # it. The dropped marker is named there rather than contradicted by
            # a second row for the same card.
            row = next(r for r in rows if r["identifier"] == mark["identifier"])
            row["why"] += f" — {mark['why']}, so it was ignored"
            continue
        rows.append({"identifier": mark["identifier"] or "—",
                     "outcome": "refused", "why": mark["why"]})
    return {"moving": moving, "cancelling": cancelling, "held_back": held_back,
            "rows": rows, "ignored": ignored + no_draft, "lane": lane}


def _marker_why(mark: dict) -> str:
    """The Why cell for a card an exclusion or addition named: the marker, and
    the CEO's reason when they wrote one."""
    why = f"`{MARK} {mark['tag']}`"
    return f"{why} — {mark['reason']}" if mark.get("reason") else why


#: The opening sentence's own count: every card on the Planning and Cancel lists.
_CARDS_LINE = re.compile(r"^(\d+)[ \t]+cards?[ \t]+of[ \t]+\d+[ \t]+in[ \t]+.+?[ \t]+are proposed", re.M)


def join_lists(records: list[dict]) -> list[dict]:
    """`linear_ops.join_parts`, and a proposal it joined has to hold as many
    cards as its opening sentence says (DRE-13232). One that does not is read
    as a series with a part missing is: another list's part stands in it, or a
    row was lost on the way. A proposal in one comment is not counted."""
    out = join_parts(records)
    for record in out:
        n = record.get("joined_parts")
        parsed = parse_proposal_comment(record["body"]) if n else None
        if parsed is None:
            continue
        said = _CARDS_LINE.search(record["body"])
        read = len(parsed["batch"]) + len(parsed["cancel"])
        if said and int(said.group(1)) == read:
            continue
        text = record["body"]
        record.update(
            body=f"{linear_ops.PART_HEADER.format(i=1, n=n)}\n{text}",
            missing_parts=[], of_parts=n, opening=text,
            miscounted=(f"it says {said.group(1)} cards and {read} can be read"
                        if said else "it does not say how many cards it holds"))
    return out


def broken_proposal(pid: str, records: list[dict]) -> str | None:
    """What is missing of the proposal `pid`, when it was posted in parts and
    not all of them are on the card, or None."""
    for record in records:
        parsed = parse_proposal_comment(record.get("opening"))
        if parsed and parsed["id"] == pid:
            return parts_missing(record)
    return None


def _posted_at(record: dict) -> str:
    """When a comment was posted, in Pacific time, for a sentence."""
    try:
        when = datetime.fromisoformat(str(record.get("created_at")).replace("Z", "+00:00"))
    except ValueError:
        return "a time nobody read"
    return dead_run.pacific(when)


def unreadable_newest(records: list[dict], lane: str) -> str | None:
    """Why the newest proposal for `lane` cannot be read, or None when it can
    (DRE-13232). An older one is never the answer in its place: a caller that
    gets a sentence here moves nothing.

    Unreadable is a series `join_lists` could not put together, and no whole
    proposal of the pipeline's own for the lane after it: a list any other
    account posted lifts nothing. One whose part 1 is missing says
    neither its id nor its lane, so it counts, named by when it was posted.
    One that opens as anything else, or names another lane, does not; nor
    does a second posting of a list that is on the card whole."""
    whole, why = set(), None
    for record in records:
        parsed = parse_proposal_comment(record.get("body"))
        if parsed:
            if parsed["lane"] == lane and record.get("authored_by_pipeline"):
                whole.add(parsed["id"])
                why = None
            continue
        missing = parts_missing(record)
        if missing is None:
            continue
        if not record["opening"]:
            at = _posted_at(record)
            why = f"a note posted at {at} may be the newest proposal, and {missing}"
            continue
        parsed = parse_proposal_comment(record["opening"])
        if parsed and parsed["lane"] in (lane, None) and parsed["id"] not in whole:
            why = f"proposal {parsed['id']} cannot be read: {missing}"
    return why


def _newest_proposal_id(records: list[dict]) -> str | None:
    """The id of the newest proposal comment on the card, for a refusal that
    has no approval to name a batch with."""
    found = None
    for entry in records:
        parsed = parse_proposal_comment(entry.get("opening") or entry.get("body"))
        if parsed:
            found = parsed["id"]
    return found


def _approved_cycle(lops, record: dict) -> tuple[int | None, str | None]:
    """The cycle the approved batch names, and Linear's id for it.

    The record carries the NUMBER, which is what a person reads; the id is a
    uuid that appears nowhere on the page, so it is resolved live. That is the
    one live read a drain makes about the batch, and it can only ever change
    which container the approved cards land in — never which cards they are.
    """
    if not record["batch"]:
        return None, None
    numbers = record["cycles"]
    if not numbers:
        raise CycleRefused(
            f"proposal {record['id']} names no cycle, so the drain has nothing "
            f"to assign its batch to", batch=record["id"])
    if len(numbers) > 1:
        raise CycleRefused(
            f"proposal {record['id']} spans cycles "
            f"{', '.join(str(n) for n in numbers)} and its batch table does not "
            f"say which card belongs to which — re-propose with --batch-cycles 1 "
            f"so the record answers the question the drain has to ask",
            batch=record["id"])
    known = cycle_ids(lops)
    if numbers[0] not in known:
        raise CycleRefused(
            f"the approved batch names cycle {numbers[0]} and Linear carries no "
            f"open cycle with that number — create it first; the groomer will "
            f"not invent one", batch=record["id"])
    return numbers[0], known[numbers[0]]


def drained_record(result: dict) -> str:
    """What the drain did, per card, on the proposal card (DRE-3326, DRE-3370,
    DRE-4733).

    ONE record per drain, in a fixed grammar the console mirrors: the marker,
    then the summary line, then a row per card on either list. Undoing a bad
    batch means knowing which cards THIS drain took and which it did not, and a
    run log is not on the card.

    The summary line is written for its reader, the console's (DRE-4682 in
    agent-bureau): `moved: N · held back: N · added: N · cancelled: N ·
    refused: N → Planning at <time PT>`. That is the line as it stood before
    DRE-4733 with ONE clause, `cancelled:`, placed before `refused:` — the
    reader takes it as optional and reads the other four exactly as they were,
    so no clause is ever reordered, respelled or added beside it.

    The counts answer five different questions and none of them substitutes
    for another: `moved` is the approved Planning list that went, `held back`
    is what the CEO excluded on either list, or what sits in a repo the CEO
    switched off, or a sandbox card (DRE-9563), and is still in the lane, `added`
    is what the CEO reached in for, `cancelled` is the agreed Cancel list that
    went to Canceled, and `refused` counts the DECISIONS the drain would not
    honour — a marker the pipeline wrote, a decline with no reason, an
    exclusion naming a card on neither list. That last count is of decisions
    and not of rows, because a refused decision about a card that moved anyway
    is named on that card's own row: no card gets two. A card that had
    already left the lane is an `already gone` row and is counted on no clause.

    `rewritten: N`, right after `moved:` and ONLY on a drain that wrote an
    accepted Rewrite first draft (DRE-6667), counts the cards whose body this
    drain wrote: each is a `rewritten` row. A drain that rewrote nothing
    writes the line exactly as before.
    """
    pid = result["proposal"]
    rows = result["rows"]
    counts = Counter(row["outcome"] for row in rows)
    # Only on a drain that rewrote a card (DRE-6667), so every other drain's
    # line reads byte for byte as before.
    wrote = (f"rewritten: {len(result['rewritten'])} · "
             if result.get("rewritten") else "")
    w = [f"{MARK} {DRAINED_TAG}: {pid}", "",
         f"moved: {counts['moved']} · {wrote}held back: {counts['held back']} · "
         f"added: {counts['added']} · cancelled: {counts['cancelled']} · "
         f"refused: {len(result['refused'])} → "
         f"{result['to']} at {dead_run.pacific(datetime.now(timezone.utc))}",
         ""]
    if result["cycle"]:
        w += [f"Out of {result['from']}, into cycle {result['cycle']}, in the "
              f"order proposal `{pid}` was approved in.", ""]
    w += ["| # | Card | Outcome | Why |", "| -- | -- | -- | -- |"]
    order = {identifier: n for n, identifier in enumerate(result["moved"], 1)}
    for row in rows:
        w.append(f"| {order.get(row['identifier'], '—')} | "
                 f"{row['identifier']} | {row['outcome']} | {row['why']} |")
    # After the table, never inside it: the rows are the console's contract
    # (DRE-6642). Each marker here is also a `refused` row above.
    unreadable = result.get("unreadable_decisions") or []
    if unreadable:
        w += ["", UNREADABLE_HEADING, "",
              ("This decision about this batch names no card, so it held "
               "no card back and added none:"
               if len(unreadable) == 1 else
               f"These {len(unreadable)} decisions about this batch name no "
               f"card, so they held no card back and added none:"), "",
              *_quoted(unreadable)]
    return "\n".join(w).rstrip() + "\n"


def cancelled_note(pid: str, reason: str) -> str:
    """`🧺 groom-cancelled: <proposal id> — <reason>`, on the card the drain
    cancels, and nothing else (DRE-4733).

    One line, whitespace collapsed, the reason whole: it is the Cancel row the
    CEO agreed to, so the card says why it was closed and which batch closed
    it. Written BEFORE the card's lane changes, so a card is never Canceled
    without it.
    """
    return (f"{MARK} {CANCELLED_TAG}: {pid} — "
            f"{' '.join((reason or 'no reason given').split())}\n")


_MOVED_LINE = re.compile(
    rf"^{MARK} {MOVED_TAG}: ([0-9a-f]{{6,}}) — (.+?) · (.+?) → (.+?) · "
    rf"by (.+?) · record on ([A-Z][A-Z0-9]*-\d+)\s*$")
_MOVED_POSITION = re.compile(
    r"^position (\d+) of (\d+) on the approved Planning list$")
_MOVED_ADDED = "added by the CEO, no position"
_MOVED_BY_DRAIN = "the drain"
# The writer the sweep's queue release named until DRE-8619 removed the
# queue. Nothing writes it now; cards already in Planning carry it, so the
# parser still reads it.
_MOVED_BY_RELEASE = re.compile(r"^the sweep's queue release, place (\d+)$")


def moved_note(pid: str, *, position: int | None, of: int | None,
               batch_card: str, frm: str = "Intake", to: str = DRAIN_TO) -> str:
    """`🧺 groom-moved: <proposal id> — <verdict> · <from> → <to> · by
    <writer> · record on <batch card>`, on a card moved into Planning, and
    nothing else (DRE-3326). The ONE renderer, and the drain's move loop is
    its one caller — the sweep's queue release was the second until DRE-8619
    removed the queue.

    The verdict is what the approved batch said about the card: `position
    <n> of <m> on the approved Planning list`, or `added by the CEO, no
    position` for a card the CEO reached in for. `of=None` is a card whose
    proposal record could not be read, and the note says so rather than
    calling the card an addition. The writer is `the drain`. Written BEFORE
    the card's lane changes, so a card is never in Planning without it.
    """
    if of is None:
        verdict = f"no position read: proposal {pid} is not on {batch_card}"
    elif position is None:
        verdict = _MOVED_ADDED
    else:
        verdict = f"position {position} of {of} on the approved Planning list"
    return (f"{MARK} {MOVED_TAG}: {pid} — {verdict} · {frm} → {to} · "
            f"by {_MOVED_BY_DRAIN} · record on {batch_card}\n")


def parse_moved_note(body: str | None) -> dict | None:
    """`{"id", "verdict", "position", "of", "added", "from", "to", "writer",
    "place", "batch_card"}` off a `moved_note`, or None when `body` is not
    one. Anchored at the first line: a comment that quotes the note is not
    the note. `position`/`of` are None unless the verdict names a position,
    and `place` is None but for a note the sweep's queue release wrote
    before DRE-8619, which named the card's place in the groom queue."""
    lines = (body or "").splitlines()
    found = _MOVED_LINE.match(lines[0].strip()) if lines else None
    if not found:
        return None
    pid, verdict, frm, to, writer, batch_card = found.groups()
    ranked = _MOVED_POSITION.match(verdict)
    released = _MOVED_BY_RELEASE.match(writer)
    return {"id": pid, "verdict": verdict,
            "position": int(ranked.group(1)) if ranked else None,
            "of": int(ranked.group(2)) if ranked else None,
            "added": verdict == _MOVED_ADDED,
            "from": frm, "to": to, "writer": writer,
            "place": int(released.group(1)) if released else None,
            "batch_card": batch_card}


def drain_refused_record(pid: str, reason: str) -> str:
    """`🧺 groom-drain-refused: <id> — <reason>`, and nothing else.

    One line, because the console reads its grammar and a refusal that ran to
    three paragraphs would be a shape nobody could parse. Whitespace in the
    reason is collapsed for the same reason — `intake_controls.notice` writes
    over several lines and all of it belongs on this one.
    """
    return (f"{MARK} {DRAIN_REFUSED_TAG}: {pid} — "
            f"{' '.join((reason or 'no reason given').split())}\n")


# --------------------------------------------------------------------------- #
# helpers                                                                      #
# --------------------------------------------------------------------------- #

def _now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _created(card: dict) -> str:
    """The CREATION date, and never the last update (DRE-3096). A stray agent
    comment bumps `updatedAt` and must not bump a card up the batch; the
    population query does not even ask for it."""
    return card.get("createdAt") or ""


def _moment(iso: str) -> datetime | None:
    try:
        return datetime.fromisoformat((iso or "").replace("Z", "+00:00"))
    except ValueError:
        return None


def _epoch(iso: str) -> float:
    moment = _moment(iso)
    return moment.timestamp() if moment else 0.0


def _day_ordinal(iso: str) -> int:
    """The UTC day a card was created on — the granularity the repo tie-break
    is defined at, so two cards created eleven hours apart on one day are a tie
    that Portico wins."""
    moment = _moment(iso)
    return moment.date().toordinal() if moment else 0


def _card_sort_key(identifier: str):
    """`DRE-9` before `DRE-11`: a lexical sort of identifiers is deterministic
    but reads as arbitrary in a proposal a human has to follow."""
    match = re.search(r"(\d+)$", identifier or "")
    return (int(match.group(1)) if match else 0, identifier or "")


def _plural(count: int, noun: str) -> str:
    return f"{count} {noun}" + ("" if count == 1 else "s")


def _trim(text: str, width: int = 60) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= width else text[:width - 1] + "…"


def _line(text: str | None) -> str:
    """One line of prose, whole. `_cell`'s opposite number: no width, and no
    pipe to escape, because this one is not in a table (DRE-3764)."""
    return " ".join((text or "—").split())


def _cell(text: str | None, width: int = 60) -> str:
    """One markdown table cell. A pipe inside it would end the column early and
    silently shift every cell after it, and this text is written by a model."""
    return _trim((text or "—").replace("|", "\\|"), width)


def _whole_cell(text: str | None) -> str:
    """`_cell` with no width: one line, pipes escaped, nothing cut. The Cancel
    table's reason is the line written onto the card, so it is never
    truncated (DRE-4727)."""
    return _line(text).replace("|", "\\|")


# --------------------------------------------------------------------------- #
# CLI                                                                          #
# --------------------------------------------------------------------------- #

def _shaping(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--lane", default="Intake")
    parser.add_argument("--capacity", type=int, default=DEFAULT_CAPACITY)
    parser.add_argument("--batch-cycles", type=int, default=1)
    parser.add_argument("--priority", default=",".join(REPO_PRIORITY),
                        help="comma-separated repo slugs, highest first — a "
                             "tie-break inside a day, not the master key")
    parser.add_argument("--window-days", type=int, default=WINDOW_DAYS,
                        help="accepted and changes nothing since DRE-4725: "
                             "the batch is newest first and no card is left "
                             "out for its age (default %(default)s)")
    parser.add_argument("--hold-repo", dest="hold_repo", action="append",
                        default=[], metavar="SLUG",
                        help="switch a repo off for this run, exactly as "
                             "`groom-hold-repo: <slug>` on the --post card "
                             "does — repeatable, and how a dry run with no "
                             "card to read exercises the switch (DRE-3403)")
    parser.add_argument("--no-verify", dest="verify", action="store_false",
                        default=True,
                        help="post without the check before posting — the "
                             "read of every proposed card's comments, merged "
                             "pull requests and other cards for evidence it "
                             "is already done or superseded (DRE-4966)")
    parser.add_argument("--no-judgement", dest="judgement",
                        action="store_false", default=True,
                        help="sequence by the rules alone and make NO model "
                             "call — today's groomer, kept byte-for-byte so "
                             "the two readings can be compared on one "
                             "population (DRE-3150)")


def _build(args) -> dict:
    """Read the lane and propose. ONE model call unless `--no-judgement`.

    `propose` only, since DRE-3338. The drain used to build through here so
    that the batch it moved was derived the same way the approved one was, and
    a read that answered differently produced a different `proposal_id` and a
    refusal — which cost a model call and a CEO approval every time a card
    joined Intake or the model phrased a 260-card census slightly differently.
    The drain reads the approved record instead, and never reaches this
    function or the model call inside it.
    """
    cards = read_population(linear_ops, args.lane)
    # THE SANDBOX GROOM (DRE-8782): only the sandbox's cards, its fixtures
    # among them, and never the sandbox groom card. `main` has already
    # refused a sandbox run whose config names no card.
    sandbox = groom_sandbox.card() if getattr(args, "sandbox", False) else None
    if sandbox:
        whole = len(cards)
        cards = groom_sandbox.scope(cards, card=sandbox)
        print(f"groomer: the sandbox groom — {_plural(len(cards), 'card')} "
              f"labeled {groom_sandbox.REPO_LABEL} of {whole} in "
              f"{args.lane}, {sandbox} left out", file=sys.stderr)
    # The memory, read once and BEFORE the census (DRE-7824): the console's
    # record and the WHOLE thread of every standing card, the current one
    # among them — the repo switch and the CEO's per-card answers both live
    # there, and either can be the oldest comment on the card.
    thread = _thread_card(args)
    memory = read_memory(linear_ops, thread)
    records = memory["records"]
    print(memory["line"], file=sys.stderr)
    # The repo switch, read BEFORE the census (DRE-3403), off the current
    # standing card only. A card the model never sees cannot be ranked,
    # cannot be given a cycle and cannot fill a slot in the batch — which is
    # the difference between this and the work-in-progress cap, that stops
    # builds after classification.
    holds = read_holds(linear_ops, args, records=records)
    # Don't do, Cancel and Hold, from every earlier proposal on every standing
    # card (DRE-4966, DRE-7824, DRE-7826). An excluded card, and a card held
    # until a card or a date that has not come, leave the offer before the
    # census, as a held repo's card does; a hold with no condition stays on
    # offer and is ranked last; a Move to Cancel stays on offer and goes on
    # the Cancel list.
    excluded = set(memory["excluded"])
    waiting = {h["identifier"] for h in memory["held_until"]}
    if memory["unreadable"]:
        print(f"groomer: {_plural(len(memory['unreadable']), 'decision')} "
              f"on {thread} name no card — listed on this proposal",
              file=sys.stderr)
    on_offer = [c for c in offered(cards, holds)
                if c["identifier"] not in excluded
                and c["identifier"] not in waiting]
    # Each Bug card's confirmed level (DRE-9970), read once off its comment
    # window and marked in place on the same dicts, as the priority annotation
    # below is: it places a P3 to P5 in its repo's bug unit, ranks a P0 to P2
    # as Urgent, and leaves a bug with no confirmed level off the Planning list.
    read_bug_levels(on_offer, lops=linear_ops)
    # An Urgent or High nobody re-confirmed in three weeks ranks as Medium
    # (DRE-5307). In place, on the same dicts `propose` reads, so the first
    # proposal and the one `verify_proposal` builds both see it.
    reads = groom_priority.annotate(on_offer, lops=linear_ops, now=_now())
    if reads["stale"] or reads["unread"]:
        print(f"groomer: {_plural(len(reads['stale']), 'card')} ranked as "
              f"Medium — {', '.join(reads['stale']) or 'none'}; "
              f"{_plural(len(reads['unread']), 'card')} kept their priority "
              f"unread", file=sys.stderr)
    if excluded:
        print(f"groomer: {_plural(len(excluded), 'card')} excluded on an "
              f"earlier proposal left out — {', '.join(memory['excluded'])}",
              file=sys.stderr)
    if waiting:
        print(f"groomer: {_plural(len(waiting), 'card')} held until a card or "
              f"a date left out — "
              f"{', '.join(h['identifier'] for h in memory['held_until'])}",
              file=sys.stderr)
    if holds:
        print(f"groomer: {_plural(len(holds), 'repo')} switched off — "
              f"{', '.join(holds)}; {_plural(len(cards) - len(on_offer), 'card')} "
              f"left out of this proposal", file=sys.stderr)
    cycles = read_cycles(linear_ops)
    judgement = None
    if getattr(args, "judgement", False):
        judgement = groom_judgement.run(
            groom_judgement.census(on_offer),
            groom_context.read_pack(linear_ops))
        if judgement.problem:
            print(f"groomer: {judgement.problem}", file=sys.stderr)
        # Beside it, what the call was sized with — the number that explains a
        # short answer, and the only place it is said in plain sight until
        # DRE-3152 renders it (DRE-3259).
        print(f"groomer: the one ranked read was made with an output budget of "
              f"{judgement.output_budget} token(s)", file=sys.stderr)
        if judgement.truncated:
            print(f"groomer: the answer was cut at that budget — "
                  f"{len(judgement.unranked)} card(s) came back unranked",
                  file=sys.stderr)
        # The number a run that says `answered` owes (DRE-3331), and the raw
        # answer it was read off, kept where the workflow can pick it up.
        print(f"groomer: the ranked read ranked {judgement.ranked} of "
              f"{len(on_offer)} card(s)", file=sys.stderr)
        keep = getattr(args, "keep_answer", None)
        if keep and judgement.answer is not None:
            with open(keep, "w", encoding="utf-8") as fh:
                fh.write(judgement.answer)
            print(f"groomer: kept the ranking answer at {keep} "
                  f"({len(judgement.answer.splitlines())} line(s))",
                  file=sys.stderr)
    shaping = dict(cycles=cycles, capacity=args.capacity,
                   batch_cycles=args.batch_cycles, lane=args.lane,
                   window_days=args.window_days, judgement=judgement,
                   held_repos=holds, excluded=memory["excluded"],
                   held_cards=memory["held"],
                   unreadable_decisions=memory["unreadable"],
                   memory=memory["memory"],
                   excluded_reasons=memory["excluded_reasons"],
                   put_back=memory["put_back"],
                   rewritten_back=memory["rewritten_back"],
                   held_until=memory["held_until"],
                   back_on_offer=memory["back_on_offer"],
                   recorded_cancel=memory["recorded_cancel"],
                   repo_priority=tuple(p for p in args.priority.split(",") if p),
                   readiness=_readiness(linear_ops, on_offer, judgement,
                                        population=cards))
    if sandbox:
        # Before either proposal is built, so `propose` — and both of
        # `verify_proposal`'s calls to it — knows it is the sandbox's and
        # cancels its own demo cards (DRE-9563). A real run passes nothing.
        shaping["sandbox"] = True
    if getattr(args, "verify", False):
        # After `propose` and before anything is posted, so the id the CEO
        # approves covers the checked lists (DRE-4966).
        proposal = verify_proposal(cards, shaping, lops=linear_ops)
    else:
        proposal = propose(cards, **shaping)
    if sandbox:
        # Read by `groom_verify_agent.targets`, which then judges a sandbox
        # fixture rather than excluding it (DRE-7783). Absent on the real
        # proposal, so its record is byte-for-byte what it was.
        proposal["sandbox"] = True
    return proposal


def _readiness(lops, on_offer: list[dict], judgement, *,
               population: list[dict] | None = None) -> dict:
    """The morning's board facts for the readiness rules (DRE-6665).

    Each in-flight lane read once, with `read_population` — its cards' files
    are what rule 2 compares a card's files against — and then the cards the
    ranked read's `depends on` lines name, in `groom_readiness`'s two bounded
    steps. Read here, once, and handed to `propose` as one argument, so the
    first proposal and the one `verify_proposal` builds read the same board.
    A named card that could not be read holds every card naming it; nothing
    is retried in the run.

    `population` is the whole Intake population the run read, not only the
    offer, so a batch card held or left off the offer still holds the cards
    its `Batch closes:` line names (DRE-10833). Each lane of
    `groom_readiness.BATCH_LANES` is read once, with `read_population`, for
    its batch lines only, on a morning where some repo reads `prelaunch`.
    """
    import groom_readiness

    lanes = {lane: read_population(lops, lane)
             for lane in groom_readiness.IN_FLIGHT_LANES}
    facts = groom_readiness.read(
        lops, on_offer, _verdicts_of(judgement), lanes=lanes,
        population=on_offer if population is None else population,
        batch_lanes=lambda: {lane: read_population(lops, lane)
                             for lane in groom_readiness.BATCH_LANES})
    unread = sorted((i for i, r in {**facts["named"], **facts["epics"]}.items()
                     if "unread" in r), key=_card_sort_key)
    in_flight = sum(len(cards) for cards in lanes.values())
    print(f"groomer: readiness read {_plural(in_flight, 'card')} in flight "
          f"and {_plural(len(facts['named']), 'named card')}"
          + (f" — could not read {', '.join(unread)}, which holds every card "
             f"naming it" if unread else ""), file=sys.stderr)
    prelaunch = sorted(repo for repo, stage in facts["stages"].items()
                       if stage == "prelaunch")
    print(f"groomer: readiness read the stage of "
          f"{_plural(len(facts['stages']), 'repo')} — pre-launch: "
          f"{', '.join(prelaunch) or 'none'}; "
          f"{_plural(len(facts['batches']), 'batch line')} read"
          + "".join(f"; {r} read live: {why}"
                    for r, why in sorted(facts["stage_reasons"].items())
                    if facts["stages"].get(r) != "prelaunch" and why),
          file=sys.stderr)
    return facts


def verify_proposal(cards: list[dict], shaping: dict, *, lops, run=None,
                    owners=None) -> dict:
    """Propose, check the proposal, and propose again with the answer
    (DRE-4966).

    `groom_verify.check` reads the first proposal's lists, the spares
    behind them and, with `sweep=True`, every other card on offer
    (DRE-7973); the second `propose` applies what it found — a done or
    superseded card to the Cancel list wherever it stood, its slot, if it
    held one, to the next card, a Cancel with no real replacement back to
    the Planning list — so the id is a
    digest of the lists as checked. `propose` is pure, so the second call is
    the first one plus the answer and nothing else: no second model call,
    no second read of the lane. The check's per-card record is written onto
    the proposal for the page, the proof and the audit.
    """
    first = propose(cards, **shaping)
    try:
        result = groom_verify.check(first, lops=lops, run=run, owners=owners,
                                    sweep=True)
    except Exception as e:  # noqa: BLE001 — a failed check is an unread one
        # Fail soft, and say so: the proposal posts with every card unread on
        # every source rather than not at all (vendor boundary Q5).
        print(f"groomer: the check before posting failed — {e}; every card "
              f"is reported unread", file=sys.stderr)
        result = groom_verify.unread_result(first, "the check failed this run",
                                            sweep=True)
    final = propose(cards, verified=result, **shaping)
    groom_verify.settle(final, result)
    moved = final["verification"]["moved_to_cancel"]
    kept = final["verification"]["cancels_rejected"]
    sweep = final["sweep"]
    print(f"groomer: the check read {_plural(len(result['cards']), 'card')} — "
          f"{len(moved)} moved to Cancel, {len(kept)} Cancel(s) rejected; "
          f"the sweep read {sweep['read']} more, {sweep['to_cancel']} to "
          f"Cancel, {sweep['unread']} unread"
          + "".join(f"; {_unread_line(source, entry)}" for source, entry
                    in sorted(final["verification"]["unread"].items())),
          file=sys.stderr)
    return final


def _unread_line(source: str, entry: dict) -> str:
    """One unread source, for the run log — the reason whole, because the log
    is where the technical half of it belongs."""
    return (f"{groom_verify.SOURCE_NAMES.get(source, source)} unread for "
            f"{_plural(len(entry['cards']), 'card')}: {entry['why']}")


def _thread_card(args) -> str | None:
    """The standing card whose thread `propose` reads: `--post`'s, or
    `--card`'s, which reads the same thread and posts nothing (DRE-4971)."""
    return getattr(args, "post", None) or getattr(args, "card", None)


#: The decisions that removed a card (DRE-7824): a later `put-back` on one of
#: them is said as brought back. Since DRE-7826 a `cancel` is no longer kept
#: off the offer — it goes on the Cancel list — but it removed the card all
#: the same.
OFF_THE_OFFER = ("not-doing", "cancel")

def hold_states(lops, ids: list[str]) -> dict[str, str | None]:
    """`{card: state name}` for every card a hold names, in one read
    (DRE-7826) — None for a card no state was read for, and for every card
    when the read failed: a hold whose card cannot be read stays, and the
    page says so. No read at all when no hold names one.

    Off the read door first (DRE-9313) at the board's own bound — no groom
    step names a card max-age — else `door_reads.linear_cards` over `lops`,
    one request. A `linear-hold` keeps every hold, as a failed read does,
    and Linear is not asked."""
    ids = list(dict.fromkeys(ids))
    if not ids:
        return {}
    try:
        nodes = door_reads.cards(ids, max_age=bureau_read.BOARD_MAX_AGE, comments=1,
                                 lops=lops)
    except bureau_read.ReadUnknown as held:  # a skip: Linear is not asked
        bureau_read.note_skip("the groom's hold states", held.reason)
        print(f"groomer: the states of {', '.join(ids)} could not be read — the read "
              f"door says {held.reason}; every hold on them stays", file=sys.stderr)
        return dict.fromkeys(ids)
    except Exception as e:  # noqa: BLE001 — an unread card keeps its hold
        print(f"groomer: the states of {', '.join(ids)} could not be read — "
              f"{' '.join(str(e).split())}; every hold on them stays",
              file=sys.stderr)
        return dict.fromkeys(ids)
    found = {str(n.get("identifier") or "").upper(): n for n in nodes if isinstance(n, dict)}
    return {card: (((found.get(str(card).upper()) or {}).get("state") or {}).get("name")
                   or None)
            for card in ids}


def pacific_day(iso: str) -> str:
    """The Pacific date of an ISO time, `YYYY-MM-DD` — the day a hold until a
    date is read against (DRE-7826)."""
    return dead_run.pacific(_moment(iso)).split(" ")[0]


def read_memory(lops, current: str | None) -> dict:
    """The groomer's memory, read once per run before the census (DRE-7824).

    The console's record first (`bureau_read.groom_removals`, DRE-7821); a
    `ReadUnknown` is this morning's `door_problem` — its reason and detail —
    and every decision is then taken off the threads. Then the WHOLE thread
    of each card in `groom_memory.standing_cards(current)`, each read once
    and vouched as itself (`decision_records`), so every console receipt is
    checked against the card it was written on. `groom_memory.remembered`
    gives the newest decision per card, whichever card it was written on.

    Returns `records` (the current card's thread, for the repo switch and the
    page's unreadable markers), `excluded`, `held`, `unreadable`,
    `excluded_reasons`, `put_back` (a door `put-back` row or a `groom-added`
    marker), `rewritten_back` (a `groom-rewrite-accepted` marker) — each
    naming only a card that was removed before — the proposal's `memory`
    block and the one
    `groom-memory:` `line`. The counts are the door's rows, and the newest
    decisions by the source they came from.

    Since DRE-7826 the decisions are read through `groom_memory.standing`,
    today the Pacific date of `_now()` and the states of every card a hold
    names read in one request (`hold_states`): `excluded` is the `not-doing`
    cards only, `held` the holds with no condition, and `held_until`,
    `back_on_offer` and `recorded_cancel` are `propose`'s arguments of those
    names — a hold not met (with its hold card's `lane`), a hold met, and a
    person's Move to Cancel.
    """
    standing = groom_memory.standing_cards(current)
    reason = detail = door_problem = None
    try:
        answer = bureau_read.groom_removals()
        rows, reasons = answer["decisions"], answer["reasons"]
    except bureau_read.ReadUnknown as e:
        rows, reasons = [], None
        reason, detail = e.reason, e.detail or ""
        door_problem = f"{reason}: {detail}" if detail else reason
    threads = {card: decision_records(lops, card, whole_thread=True)
               for card in standing}
    markers = [marker for card in standing
               for marker in per_card_markers(threads[card], card)]
    decided = groom_memory.remembered(rows, markers, reasons=reasons,
                                      door_problem=door_problem)
    # A `put-back` is a door row, a `groom-added` or a
    # `groom-rewrite-accepted`, and the page says only what is true of it: a
    # card is named as brought back only when it was ever removed, and an
    # accepted rewrite is said as one — never as "put back by you".
    kind_of = {(m["standing_card"], m["proposal_id"], m["card"],
                m["created_at"]): m["kind"] for m in markers}
    removed = ({r.get("card") for r in rows if r.get("decision") in OFF_THE_OFFER}
               | {m["card"] for m in markers if m["kind"] == "excluded"})

    def back_by(card: str) -> str | None:
        d = decided[card]
        if d["decision"] != "put-back" or card not in removed:
            return None
        if d["source"] == "record":
            return "added"
        return kind_of.get((d["standing_card"], d["proposal_id"], card,
                            d["recorded_at"]))

    def said(decision: dict) -> dict:
        return {key: decision[key]
                for key in ("reason_label", "recorded_at", "source")}

    def cards(*kinds: str) -> list[str]:
        return sorted((card for card, d in decided.items()
                       if d["decision"] in kinds), key=_card_sort_key)

    # Where each card stands this morning (DRE-7826): today the Pacific date,
    # and the state of every card a hold names, read in one request.
    named = sorted({d["hold_until_card"] for d in decided.values()
                    if d["decision"] == "hold" and d["hold_until_card"]},
                   key=_card_sort_key)
    states = hold_states(lops, named)
    now = groom_memory.standing(decided, today=pacific_day(_now()),
                                states=states)
    excluded = [d["card"] for d in now["excluded"]]
    held, holds = [d["card"] for d in now["held_last"]], cards("hold")
    held_until = [{"identifier": e["decision"]["card"],
                   "hold_until_card": e["decision"]["hold_until_card"],
                   "hold_until_date": e["decision"]["hold_until_date"],
                   "why": e["why"],
                   "lane": states.get(e["decision"]["hold_until_card"])}
                  for e in now["held"]]
    back_on_offer = [{"identifier": e["decision"]["card"],
                      "why": _met_why(e["decision"])} for e in now["back"]]
    recorded_cancel = [{"identifier": d["card"], "actor_name": d["actor_name"],
                        "recorded_at": d["recorded_at"],
                        "proposal_id": d["proposal_id"]} for d in now["cancel"]]
    counts = {"rows": len(rows)}
    for source in ("history", "thread", "fallback"):
        counts[source] = sum(d["source"] == source for d in decided.values())
    block = {"source": "fallback" if door_problem else "record",
             "door_problem": door_problem, "standing_cards": list(standing),
             "counts": counts}
    line = (f"{MEMORY_TAG} source={block['source']} rows={counts['rows']} "
            f"history={counts['history']} thread={counts['thread']} "
            f"fallback={counts['fallback']} excluded={len(excluded)} "
            f"held={len(holds)} standing={','.join(standing)}")
    if door_problem:
        # The detail last: it may hold spaces.
        line += f" door={reason} detail={' '.join(detail.split())}"
    records = threads.get(current, []) if current else []
    return {"records": records, "excluded": excluded, "held": held,
            # A marker naming no card, off the current card's thread since
            # its newest proposal, exactly as before (DRE-6642).
            "unreadable": standing_decisions(records)["unreadable"],
            "excluded_reasons": {card: said(decided[card]) for card in excluded},
            "put_back": {card: said(decided[card]) for card in cards("put-back")
                         if back_by(card) == "added"},
            "rewritten_back": {card: said(decided[card])
                               for card in cards("put-back")
                               if back_by(card) == "rewrite-accepted"},
            "held_until": held_until, "back_on_offer": back_on_offer,
            "recorded_cancel": recorded_cancel,
            "memory": block, "line": line}


def _met_why(decision: dict) -> str:
    """Why a met hold is back on offer, as the page says it (DRE-7826):
    `DRE-M is Done`, `<date> has come`, or both."""
    whys = []
    if decision["hold_until_card"]:
        whys.append(f"{decision['hold_until_card']} is {groom_memory.DONE}")
    if decision["hold_until_date"]:
        whys.append(f"{decision['hold_until_date']} has come")
    return "; ".join(whys)


def read_holds(lops, args, *, records: list[dict] | None = None) -> list[str]:
    """The repos switched off for this run (DRE-3403).

    Off the `--post` (or `--card`) card's WHOLE thread when there is a card: a
    hold is not bound to a proposal id and outlives the proposal it was written
    on, so the current answer can be the oldest comment on the card and the
    fifty-comment window would lose it. `--hold-repo` supplies the same thing on a dry run
    with no card to read, and is honoured beside a card's own markers rather
    than instead of them — a flag that silently dropped a hold standing on the
    card would be the failure this switch exists to prevent.
    """
    flags = {slug for slug in (getattr(args, "hold_repo", None) or ()) if slug}
    card = _thread_card(args)
    if not card:
        return sorted(flags)
    if records is None:
        records = decision_records(lops, card, whole_thread=True)
    return sorted(flags | set(held_repos(records)))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)

    p_census = sub.add_parser("census", help="what is in the lane, by repo")
    p_census.add_argument("--lane", default="Intake")

    p_propose = sub.add_parser("propose", help="sequence the lane; write nothing")
    _shaping(p_propose)
    p_propose.add_argument("--out", help="write the proposal JSON here")
    # DRE-4971. The verify matrix runs between computing the proposal and
    # posting it, in other jobs, so `--card` reads the card's thread exactly as
    # `--post` does and posts nothing; `post` posts the verified record later.
    # Naming both is a contradiction, and argparse refuses it.
    thread = p_propose.add_mutually_exclusive_group()
    thread.add_argument("--post", help="post the proposal to this card")
    thread.add_argument("--card",
                        help="read this card's thread as --post does, and "
                             "post NOTHING — `post` posts the record later "
                             "(DRE-4971)")
    # DRE-8782. The sandbox groom proposal: the lane's cards labeled
    # `repo:agent-bureau-demo`, sandbox fixtures included, never the sandbox
    # groom card `config/groom-sandbox.json` names.
    p_propose.add_argument("--sandbox", action="store_true",
                           help="groom only the sandbox's cards, and never "
                                "the sandbox groom card (DRE-8782)")
    p_propose.add_argument("--keep-answer", dest="keep_answer",
                           help="write the ranked read's raw answer here, for "
                                "the run artifact — only when a call answered "
                                "(DRE-3331)")
    # DRE-3712. A demonstration is not a decision: the 2026-09-04 dry run was
    # an ordinary `--post`, so what it demonstrated ended up in the CEO's Green
    # Light queue for eight days. With this, the same run renders the whole
    # page to the run log and writes nothing to the card.
    p_propose.add_argument("--dry-run", dest="dry_run", action="store_true",
                           help="post NOTHING, whatever --post names — the "
                                "proposal it would have posted goes to the run "
                                "log instead (DRE-3712)")

    # The second half of `propose --card` (DRE-4971): a record read from a
    # file, posted through `post_proposal`, so the idempotence and the refusal
    # of an empty proposal are exactly the ones `--post` has.
    p_post = sub.add_parser("post", help="post a proposal record to the card")
    p_post.add_argument("--card", required=True,
                        help="the card the proposal is posted to")
    p_post.add_argument("--proposal", required=True,
                        help="the proposal JSON — `propose --out`'s, or the "
                             "verify step's")
    p_post.add_argument("--dry-run", dest="dry_run", action="store_true",
                        help="read the thread and print the page, and post "
                             "NOTHING (DRE-3712)")

    # NO shaping flags (DRE-3338). The batch a drain moves is read off the
    # approved proposal record, so there is nothing left for a flag to shape —
    # and a flag that no longer shapes anything is a flag somebody will pass a
    # different value to and expect a different batch. `--lane` survives only as
    # the fallback for a record whose own lane line could not be read.
    p_drain = sub.add_parser("drain", help="move the APPROVED batch onward")
    p_drain.add_argument("--card", required=True,
                         help="the card the proposal and its approval live on")
    p_drain.add_argument("--lane", default="Intake",
                         help="the lane the batch is moved out of, when the "
                              "record does not name one (default %(default)s)")

    args = parser.parse_args(argv)

    if args.command == "drain":
        try:
            result = drain(linear_ops, card=args.card, lane=args.lane)
        except (DrainRefused, WillNotClose, ValueError) as e:
            print(f"groomer: refused — {e}", file=sys.stderr)
            return 2
        print(json.dumps(result, indent=2))
        return 0

    if args.command == "post":
        return post_record(linear_ops, args.card, args.proposal,
                           dry_run=args.dry_run)

    if args.command == "census":
        cards = read_population(linear_ops, args.lane)
        print(json.dumps({"lane": args.lane, "population": len(cards),
                          "by_repo": census(cards)}, indent=2))
        return 0

    if getattr(args, "sandbox", False) and groom_sandbox.card() is None:
        print(f"groomer: refused — config/{groom_sandbox.CONFIG.name} names "
              "no sandbox groom card, so a sandbox groom would list its own "
              "card and have nowhere to post", file=sys.stderr)
        return 2
    proposal = _build(args)
    # ONE read of the thread, and only when there is a card to read: it answers
    # both "is there a decline to open with" (DRE-3373) and "is this batch
    # already proposed here". Before `--out`, so the artifact the console reads
    # carries the answer the comment does.
    card = _thread_card(args)
    records = decision_records(linear_ops, card) if card else None
    if records is not None:
        answer_decline(proposal, records)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump(proposal, fh, indent=2)
        print(f"wrote {args.out} ({proposal['id']})")
    # A dry run reads everything a real one reads — the lane, the cycles, the
    # thread — and writes none of it (DRE-3712). Said out loud, because the
    # page below it is otherwise indistinguishable from one on the card.
    if args.post and getattr(args, "dry_run", False):
        print(f"dry run — nothing posted to {args.post}; the proposal it "
              "would have posted follows")
    elif args.post:
        post_proposal(linear_ops, args.post, proposal, records)
    print(render_proposal(proposal))
    return 0


def post_record(lops, card: str, path: str, *, dry_run: bool = False) -> int:
    """`post`: the record at `path`, posted to `card` (DRE-4971).

    The thread is read once, as `propose --post` reads it: the decline this
    proposal answers is recomputed against the record's own batch — the verify
    step may have changed it since `propose --card` wrote the file — and the
    same read decides "already proposed here". Everything else is
    `post_proposal`, so a re-run posts nothing and an empty record is refused.
    The page is printed either way, for the step summary.

    A record whose `verify.not_posted_why` is set is not posted, dry run or
    not (DRE-5317): no reader could see a merged pull request this morning.
    Nothing is read from Linear and nothing written; the page prints, then a
    warning annotation and the not-posted line, last. Exit 0 — a planned stop
    is not a failure, and a red run would wake the medic for a decision.

    After the proposal, one drafted rewrite on each Rewrite first card that
    has a draft (DRE-6666) — one per body, not one per morning: every card's
    description and thread are read first, so the page says which drafts it
    posted, and a draft the pipeline wrote for the body the card carries now
    stands, whatever proposal id it names. A dry run reads and posts none.
    """
    try:
        with open(path, encoding="utf-8") as fh:
            proposal = json.load(fh)
    except (OSError, ValueError) as e:
        print(f"groomer: refused — cannot read the proposal at {path}: {e}",
              file=sys.stderr)
        return 2
    why = (proposal.get("verify") or {}).get("not_posted_why")
    if isinstance(why, str) and why.strip():
        print(render_proposal(proposal))
        print(f"::warning::{NOT_POSTED}{why}")
        print(f"{NOT_POSTED}{why}")
        return 0
    records = decision_records(lops, card)
    answer_decline(proposal, records)
    drafts = _drafts_to_post(lops, proposal)
    if dry_run:
        print(f"dry run — nothing posted to {card}; the proposal it would "
              "have posted follows")
        for row in drafts:
            print(f"dry run — the drafted rewrite of {row['identifier']} is "
                  "not posted")
    else:
        post_proposal(lops, card, proposal, records)
        for row in drafts:
            lops.cmd_comment(row["identifier"], rewrite_draft_comment(
                proposal["id"], row["body_digest"], row["draft"]))
    print(render_proposal(proposal))
    return 0


def _drafts_to_post(lops, proposal: dict) -> list[dict]:
    """The Rewrite first rows whose draft `post` writes this run (DRE-6666).

    Each row with a draft is read twice — its description and its thread —
    before anything is written, so the page can say what became of it. A
    draft the pipeline wrote for the description the card carries now
    stands: the row carries its PT date as `draft_stands` and nothing is
    posted. A card whose body changed since gets a new draft, which
    supersedes the older one. An empty proposal is never posted, so neither
    is any draft of it.

    The description is read off the read door first (DRE-9313) at the
    board's own bound — no groom step names a card max-age — else
    `door_reads.linear_cards` over `lops`. The read has no phase to skip, so
    a `linear-hold` reads the copy, as `linear_ops.card_via_door` does."""
    if not proposal["batch"]["cards"] and not proposal["outcomes"]["dead"]:
        return []
    out = []
    for row in proposal["outcomes"].get(REWRITE) or []:
        if not isinstance(row.get("draft"), str) or not row.get("body_digest"):
            continue
        try:
            found = door_reads.cards([row["identifier"]], max_age=bureau_read.BOARD_MAX_AGE,
                                     comments=1, lops=lops)
        except bureau_read.ReadUnknown as held:
            print(f"read-door: {row['identifier']} unknown ({held.reason}) — read from "
                  "Linear: the draft read has no phase to skip", file=sys.stderr)
            bureau_read.note_fallback("cards", held.reason)
            found = door_reads.linear_cards([row["identifier"]], comments=1, lops=lops)
        issue = found[0] if found else {}
        standing = standing_draft(join_lists(
                                      lops.comment_records(row["identifier"])),
                                  body_digest(issue.get("description")))
        if standing is None:
            out.append(row)
            continue
        moment = _moment(standing.get("created_at") or "")
        row["draft_stands"] = (dead_run.pacific(moment).split(" ")[0]
                               if moment else "an earlier morning")
    return out


if __name__ == "__main__":                                  # pragma: no cover
    sys.exit(main())
