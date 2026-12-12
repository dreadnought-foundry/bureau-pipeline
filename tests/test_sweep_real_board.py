"""RED-first: the request ceiling is measured on the real board — every phase
of one sweep, replayed over a committed board (DRE-3641).

THE DEFECT THIS REPLACES. `tests/test_sweep_request_cuts.py` says a busy sweep
costs at most 30 Linear reads, and it is not wrong about its own fixture: that
board is hand-built, carries no wave-committed cards and no long-waiting
Intake cards,
and 18 of the sweep's phases are mocked out of the pass entirely. A live pass
costs 65 requests here and 92 on agent-bureau. A ceiling that passes on a board
nobody sweeps is the defect; this one runs EVERY phase, live, over a committed
board, with only GitHub stubbed.

WHICH BOARD. The card named the snapshot DRE-3638 committed. DRE-3918 deleted
it — it was the real Linear board, every card's text, in a PUBLIC repository —
and left `board_snapshot.synthetic()` in its place, in the snapshot's exact
contract, naming this replay as its reader. So the board replayed here is
`synthetic()`: the same shapes a real board has (epics with a dozen children,
relations both ways, exhausted comment windows, null descriptions, a card in
every lane) and no real words. `tests/test_no_real_board_in_repo.py` is the
guard that keeps it that way.

WHAT IS UNDER TEST:
  * One full `reconcile.main()` over that board — no `reconcile` function
    mocked, every backstop and every phase live — spends at most
    `REAL_BOARD_SWEEP_BUDGET` Linear READ requests. Only the GitHub seams
    (`gh_read`, `gh`, `gh_dispatch`, `gh_actions_read`, `_nudge`) and the
    Linear writes are stubbed, the way the existing suite stubs them.
  * The failure prints a per-phase table — reads attributed to the `main()`
    function that spent them, off the sweep's own `sweep-spend:` lines
    (DRE-3639), the way the read-only measurement on 2026-09-12 attributed
    them — so the next reader sees where the spend went rather than a number.
  * The sweep's DECISIONS over that board — which cards it promotes, holds,
    escalates and closes — equal the list recorded in
    `tests/fixtures/board-snapshot-synthetic.decisions.json`. The ceiling
    alone can be met by a sweep that does less work; this is what makes such a
    cut fail by name.
  * The replay runs in under `SECONDS_CEILING` seconds and touches no network:
    `urllib.request.urlopen` is never called.
  * The epic queue's two phases (DRE-5152) run on their REAL reads too:
    `tests/conftest.py` answers `epic_cap.labeled_elsewhere` and
    `epic_cap.waiting_line` with an empty queue for every other suite, and
    this replay puts the real ones back and answers their queries off the board.

THE CEILING IS HONEST, NOT ASPIRATIONAL. `REAL_BOARD_SWEEP_BUDGET` is what
this replay measured on the day it landed. Each cut sibling lowers it to what
IT measures, ending at 30. A ceiling that fails on the real board before the
cuts exist is just a red build.

Run: cd bureau-pipeline && python3 -m pytest tests/test_sweep_real_board.py -v
Re-measure and re-record (what a cut sibling runs once its cut is green):
     cd bureau-pipeline && python3 tests/test_sweep_real_board.py --record
"""
from __future__ import annotations

import contextlib
import functools
import io
import json
import os
import sys
import time
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")
os.environ.setdefault("REPO_SLUG", "bureau-pipeline")
os.environ.setdefault("GH_TOKEN", "x")

import board_snapshot  # noqa: E402
import epic_cap  # noqa: E402
import linear_ops  # noqa: E402
import mid_epic  # noqa: E402
import reconcile  # noqa: E402
import validate_card  # noqa: E402

# The fake Linear is IMPORTED, never copied: it is the one statement of how
# Linear answers this pipeline's reads, and a second copy would drift the day a
# query changes shape. This subclass adds only the shapes the cuts suite's
# hand-built board never provoked.
from test_sweep_request_cuts import FakeLinear  # noqa: E402

#: The epic queue's two reads as `epic_cap` defines them, kept at import —
#: before `tests/conftest.py` stands them in with an empty queue (DRE-5152).
REAL_LABELED_ELSEWHERE = epic_cap.labeled_elsewhere
REAL_WAITING_LINE = epic_cap.waiting_line

#: What ONE full sweep may spend on Linear READS over the committed board, with
#: no phase mocked. MEASURED BY THIS REPLAY ON 2026-09-17: 52 requests — the
#: number the pass really spent that day, not the 30 the hand-built ceiling
#: says and not a round number anybody hoped for. (A live pass on this repo's
#: own board cost 65 on 2026-09-12 and 92 on agent-bureau; the replay lands on
#: the same order because the board it replays is sized to that one.)
#:
#: It was 66 until DRE-3642 batched the epic reads: the epic close cost nine
#: children reads and the epic gate six relations reads over this board, and
#: the two now share ONE paged read of the epics they name. The card projected
#: 50 off the LIVE board's nine-and-nine; the replay's board gives the gate six
#: epics with Backlog children rather than nine, so 66 − 9 − 6 + 1 = 52 is what
#: this pass really spends. The ceiling is what was measured, never what was
#: projected — a number nobody measured is the defect this file replaced.
#:
#: It was 52 until DRE-3644 (measured 2026-09-28: 37) put the growth report and
#: the green light on that same record: the pass read the single-epic shape
#: fifteen times over this board — nine in `report_epic_growth`, six for the
#: gate's green light in `promote_ready` — for epics the batch had already
#: answered, and 52 − 9 − 6 = 37. The nudge loop's 18 are exhausted comment
#: windows this board builds on purpose and are not that card's. The fake here
#: serves the whole batch as one page; the live board's 13 epics take two at
#: `EPIC_RECORD_PAGE` = 8, which this number does not see.
#:
#: It was 37 until DRE-5178 (measured 2026-09-30: 38) added the planner line's
#: backstop, which reads Green Light — outside SWEPT_LANES on purpose — for the
#: slot a run still holds after its epic moved there: one paged read, charged
#: to `serve_planner_line`, and 37 + 1 = 38. It is the same one read
#: `test_sweep_request_budget.SWEEP_REQUEST_BUDGET` states the reason for.
#:
#: It was 38 until DRE-5347 (measured 2026-09-30: 41) added the carry of an
#: epic found in Todo. This board keeps three of its epics in Todo, so
#: `carry_epics_out_of_todo` reads each one's history for the lane before Todo
#: (3), and the refusal's once-only count pages the one exhausted comment window
#: among them (2). `promote_ready` spends 2 fewer: Todo no longer activates an
#: epic, so those epics' children stop at the parent-lane check before the
#: second critic's markers are read. 38 + 5 − 2 = 41. On a live board the
#: carry's cost is the number of epics a person has dragged into Todo, which
#: the write layer keeps at zero for the pipeline's own writers (DRE-5316).
#:
#: It was 41 until DRE-5286 (measured 2026-10-01: 42) gave the Planning stall
#: exit its under-review skip. The skip reads a stalled epic's critic records
#: WITH authorship (`linear_ops.comment_records`), because a record counts only
#: when the pipeline wrote it — and authorship needs the viewer. Every thread
#: is served from the board read (no per-card read: 56 stalled epics with
#: children on this board, 0 requests between them); the one new request is
#: the pass's single `viewer` read, which nothing else on this board had paid
#: for, charged to `flag_stranded`. 41 + 1 = 42.
#:
#: It was 42 until the idle check (the CEO, 2026-10-02; Stage 2 BP-2): one
#: `first: 1` existence query before the board read, charged to `sweep_idle`,
#: which on an idle repo skips promotion and the repo's work-lane phases (the
#: fleet-wide ones still run) and on this busy board is one request more.
#: 42 + 1 = 43.
#:
#: It was 43 until DRE-5152 (measured 2026-10-06: 45) let the sweep start the
#: next waiting epic. Two phases read Linear directly, off the board read on
#: purpose: `tend_epic_queue` asks `epic_cap.LABELED_QUERY` for every card
#: carrying `epic-queued` outside Green Light (one request, in every repo's
#: full sweep), and `start_queued_epics`, because this replay sweeps as the
#: owner (`epic_cap.START_OWNER_SLUG`), asks `epic_cap.WAITING_QUERY` for the
#: line (one request). This board labels nobody, so neither reads further —
#: no per-epic read and no `fleet_state`. 43 + 2 = 45.
#:
#: It was 45 until DRE-4152 (measured 2026-10-06: 47) named an Intake card
#: that blocks work in flow. Which card blocks which is a RELATION, and the
#: board read carries none, so `report_intake_blockers` reads this repo's cards
#: in Todo, In Progress and In Review — and Backlog under an In Progress epic —
#: with their relations: one paged read, filtered by the repo label. This board
#: puts 197 of this repo's cards there, two pages at a hundred; a live repo
#: under its WIP cap has far fewer. Each target's thread comes off the pass's
#: cache, so no per-card read. 45 + 2 = 47.
#:
#: It was 47 until DRE-6410 (measured 2026-10-09: 48) closed a finished epic
#: from Backlog too. The Backlog epics come off the promotion phase's own
#: Backlog read, which is not a new read, and their children off the pass's
#: epic record: one more paged request, for every Backlog epic of this repo at
#: once (`EPIC_RECORD_PAGE` of them to a page). It cannot ride the active
#: epics' page, because Backlog is read after the carry on purpose (DRE-5347)
#: and the active close runs before it. 47 + 1 = 48.
#:
#: It was 48 until DRE-6742 (measured 2026-10-13: 54) moved the planning exit
#: to Queued. The board deals its queue cards into the lane the queue is
#: written to (`board_snapshot._SYNTHETIC_DEAL`), so the few cards it deals
#: into the queue's other name are now under `Backlog`, where they were under
#: `Queued` before; and the queue read answers under both names, as Linear's
#: `in` filter does, where the fake used to answer under `Backlog` alone. Those
#: six cards are read for the first time, each is promoted, and each promotion
#: re-reads its card live before it moves: six more requests in
#: `promote_ready`. 48 + 6 = 54.
#:
#: It stays 54 under DRE-7755 (measured 2026-10-21: 52 before, 53 after). The
#: lift pass reads this repo's Queued cards that wear the hold, once, on a
#: full pass that is not idle, charged to `lift_wip_cap_holds`. The board
#: holds none whose window is partial, so no whole-thread read: 52 + 1 = 53.
#: The replay answers that read with Linear's own filter (the repo label and
#: `needs-human`); a lane read in its place paid 22 whole-thread reads for
#: Queued cards no hold was ever on.
#:
#: It was 54 until DRE-8646 (measured 2026-11-01: 53 before, 59 after) said
#: on the card why a Queued card whose blockers are all finished waits. This
#: board keeps 16 such cards under an epic that is not active, and each gets
#: one `🧾 promotion-wait: epic-not-active —` comment, said once by
#: `_surface_once` counting its key on the card's whole thread. Thirteen
#: threads come off the board read; three are exhausted comment windows,
#: DRE-900077, DRE-900203 and DRE-900287, each read whole in two pages, all
#: charged to `promote_ready`: 53 + 6 = 59. The count runs on every pass that
#: refuses the card, so a live board pays it each pass for each such card
#: past the window, whether or not the comment is already there.
#:
#: It was 59 until DRE-8622 (measured 2026-11-02: 58) deleted the planner
#: line's backstop with the cap. Its one paged read of Green Light, charged to
#: `serve_planner_line` since DRE-5178, is no longer asked, and no other phase
#: reads that lane: 59 − 1 = 58.
#:
#: It is 59 since DRE-8849 (measured 2026-11-02: 58 before, 59 after) returned
#: a card the medic held in Triage on an inherited red main. The return pass
#: (`reconcile.return_inherited_red_main_holds`) reads this repo's Triage
#: cards that wear `needs-human`, once, on a full pass, charged to
#: `return_inherited_red_main_holds` — the one-filtered-read shape
#: `lift_wip_cap_holds` took under DRE-7755. The board holds no such stamp, so
#: no card is read further: 58 + 1 = 59.
#:
#: It is 60 since DRE-9283 (measured 2026-11-19: 59 before, 60 after) closed a
#: medic stop the card has already moved on from. The close pass
#: (`reconcile.discharge_medic_stops`) takes In Progress, In Review and
#: Planning off the pass's own board read, and reads this repo's Queued cards
#: and its Done cards of the last day once, on a full pass, charged to
#: `discharge_medic_stops`. The board holds no medic receipt, so no thread is
#: read whole: 59 + 1 = 60.
#:
#: It is 63 since DRE-9308 (measured 2026-12-01: 60 before, 63 after) moved
#: the sweep's door-answerable reads onto the read door, with Linear behind
#: them only through its copies. Off the door — this replay's mode — the idle
#: check reads every card of the team in its lanes, to the end, where its own
#: one bounded page of this repo's labels stood: three pages of this board,
#: 1 + 2, charged to `sweep_idle`. The Intake blocker notice reads its lanes
#: the team's way too, and its blockers' titles once by number, where one
#: label-filtered read carried both: 5 + 1, charged to
#: `report_intake_blockers`. With the door on, as the fleet runs, each of
#: those is a door read and no Linear request: 60 + 2 + 1 = 63.
#:
#: It is 77 since DRE-9554 (measured 2026-12-02: 63 before, 77 after) moved
#: the epic record onto the read door: the epics' own fields through
#: `door_reads.cards`, their lane moves through `door_reads.lane_history`, and
#: each epic's children through `door_reads.children`. Off the door — this
#: replay's mode — each is its Linear copy. The cards and the lane moves are
#: one request a page each, where one paged read carried both, and the
#: children are one request per epic, `door_reads.linear_children`: the gate's
#: two epics cost 1 + 1 + 2 where they cost 1, charged to `promote_ready`
#: (+3), and the close's active and Queued epics cost 12 where they cost 1,
#: charged to `close_finished_epics` (+11). With the door on, as the fleet
#: runs, all three are door reads and no Linear request: 63 + 3 + 11 = 77.
#:
#: It is 82 since DRE-9951 (measured 2026-12-09: 77 before, 82 after) printed
#: the automatic epic start's shadow on the owner's pass, charged to
#: `shadow_auto_start` — since DRE-10077 put the switch live, the owner's pass
#: runs `start_auto_epics` in its place and the same five reads are charged
#: there; the arithmetic and the 82 are unchanged. Its admission count reads the open board through
#: `door_reads.board` — off the door, this replay's mode, the Linear copy in
#: four pages of this board — and the Green Light lane once,
#: `_fetch_active_cards`' one page. This board holds no epic in Green Light,
#: so no thread, children, fleet, initiative or mandate read follows. With
#: the door on, as the fleet runs, the board is a door read and no Linear
#: request: 77 + 4 + 1 = 82.
#:
#: It is the ONLY place the real-board ceiling lives. Each cut sibling lowers
#: it to what IT measures, ending at 30.
REAL_BOARD_SWEEP_BUDGET = 82

#: The replay is a CI test, not a benchmark: the card's 30 seconds, asserted so
#: a sweep that starts walking the board per card fails here rather than slowing
#: every run by a minute.
SECONDS_CEILING = 30.0

#: The decisions this sweep makes over that board, recorded beside the test.
DECISIONS_PATH = ROOT / "tests" / "fixtures" / "board-snapshot-synthetic.decisions.json"

#: The repo the replay sweeps as. The board's cards carry `repo:bureau-pipeline`.
SLUG = "bureau-pipeline"

#: How big the replayed board is: the card count DRE-3638's snapshot recorded
#: for the real 2026-09-12 board (406 cards in the lanes the sweep reads). The
#: ceiling is a number about SCALE — the sweep's spend rises with the board —
#: so the stand-in board is sized to the one it stands in for, rather than to
#: `board_snapshot.SYNTHETIC_CARDS`, which is the size that suite's own fixture
#: tests happen to want.
REAL_BOARD_CARDS = 406


# --------------------------------------------------------------------------
# The board, and the Linear that serves it
# --------------------------------------------------------------------------
class ReplayLinear(FakeLinear):
    """`FakeLinear` over a board SNAPSHOT, answering the query shapes a full
    sweep makes that a hand-built board never provokes.

    Every one of them is a read the cuts suite's fixture never reached because
    18 phases were mocked out of its pass: the epic's history read, the
    label-filtered break-glass count, the Backlog read scoped by identifier,
    and the pass's batched epic record. The base class answers the rest,
    and counts every request — including the ones handled here, which are
    appended to the same ledger exactly once.
    """

    def __init__(self, snapshot: dict):
        super().__init__(snapshot["cards"])
        self.snapshot = snapshot

    @property
    def reads(self) -> int:
        """Requests that read. A mutation reaching here at all is a write the
        replay failed to stub, and `test_every_linear_write_is_stubbed` says so
        by name rather than letting it ride in the ceiling."""
        return sum(
            1 for q, _ in self.queries if "mutation" not in " ".join(q.split())
        )

    def _epic_record(self, card: dict) -> dict:
        """The base record, plus the two fields DRE-3644 added to the
        selection: the epic's UUID and its first page of comment ids.

        The page lists every comment the board holds for the epic and says
        there is no next page. The inline 50-comment window's `hasNextPage`
        is NOT carried over: that flag means "more than fifty", and the
        record's page is 250 wide — no epic on this board comes near it, so
        the growth report's comment count is answered off the page, as it is
        for every live epic under 250 comments.
        """
        comments = [
            *((card.get("comments") or {}).get("nodes") or []),
            *(card.get("older_comments") or []),
        ]
        return {
            **super()._epic_record(card),
            "id": card["id"],
            "comments": {
                "nodes": [{"id": f"{card['id']}-c{n}"} for n in range(len(comments))],
                "pageInfo": {"hasNextPage": False, "endCursor": None},
            },
        }

    def gql(self, query, variables=None):
        q = " ".join((query or "").split())
        v = variables or {}
        if "issues(" in q and "labels" in q and "$labels" in q:
            # the break-glass count: issues filtered by label, not by lane
            self.queries.append((query, v))
            return {"issues": {"nodes": [], "pageInfo": {"hasNextPage": False}}}
        if "history(first: " in q and "fromState" in q and "$numbers" not in q:
            # The carry's read of the lane an epic was in before Todo
            # (DRE-5347), off the card's recorded history, newest first. The
            # snapshot records `toState` alone, so no lane before it is known —
            # read as not approved, exactly as the carry reads one it cannot get.
            self.queries.append((query, v))
            card = self._find(v.get("id", "")) or {}
            nodes = list(reversed((card.get("history") or {}).get("nodes") or []))
            return {"issue": {"history": {"nodes": nodes}}}
        if 'labels: {name: {eq: "%s"}}' % epic_cap.QUEUED_LABEL in q:
            # The epic queue's two reads (DRE-5152): the cards carrying
            # `epic-queued` outside Green Light, or the waiting line in it.
            self.queries.append((query, v))
            waiting = 'state: {name: {eq: "Green Light"}}' in q
            nodes = [
                card for card in self.cards.values()
                if any(l["name"] == epic_cap.QUEUED_LABEL
                       for l in (card.get("labels") or {}).get("nodes") or [])
                and (card["state"]["name"] == "Green Light") == waiting
            ]
            return {"issues": {"nodes": nodes,
                               "pageInfo": {"hasNextPage": False, "endCursor": None}}}
        if "$epicStates" in q:
            # The Intake blocker notice's read (DRE-4152): this repo's cards in
            # the work lanes, or in Backlog under an epic in `epicStates`, with
            # their relations. Answered with the filter Linear applies — the
            # repo label, the lanes and the parent's lane — so the replay
            # measures the pages a live board would cost.
            self.queries.append((query, v))
            needle = (v.get("needle") or "").lower()
            nodes = []
            for card in self.cards.values():
                labels = [l["name"].lower()
                          for l in (card.get("labels") or {}).get("nodes") or []]
                if not any(needle in name for name in labels):
                    continue
                lane = card["state"]["name"]
                parent_lane = ((card.get("parent") or {}).get("state") or {}).get("name")
                if lane in v.get("states", ()) or (
                        lane in reconcile.QUEUE_LANES
                        and parent_lane in v.get("epicStates", ())):
                    nodes.append(card)
            return self._page(nodes, v.get("after"))
        if query == reconcile.medic_discharge.CARDS_QUERY % linear_ops.COMMENT_WINDOW_GQL:
            # The medic-stop discharge's one read of its own (DRE-9283): this
            # repo's Queued cards, and its Done cards completed in the last
            # day, with the filter Linear applies — the repo label and the two
            # lanes. The snapshot records no completion time, so every Done
            # card of the repo is inside the window, which is the dearer answer.
            self.queries.append((query, v))
            needle = (v.get("needle") or "").lower()
            nodes = [card for card in self.cards.values()
                     if card["state"]["name"] in (v.get("queue"), v.get("done"))
                     and any(needle in l["name"].lower()
                             for l in (card.get("labels") or {}).get("nodes") or [])]
            return self._page(nodes, v.get("after"))
        return super().gql(query, variables)


# --------------------------------------------------------------------------
# The decisions: what the sweep would DO to the board, off its write seams
# --------------------------------------------------------------------------
#: The two lanes an escalation reaches, named by the sweep rather than here:
#: the CEO's queue and the broken-card lane (the prose-blocker defect route).
#: DRE-4141 deleted the Intake age-out, which was the first one's only writer
#: here; DRE-4124 gave it another, Planning's stall escalation — and DRE-5286
#: moved that one to the second lane, Triage, which is what this board's 68
#: stalled Planning cards reach now. Nothing reaches the first off this board —
#: and both lanes stay named, because a lane missing from this tuple is a
#: decision the record cannot see.
_ESCALATION_LANES = (
    reconcile.ESCALATED_STATE, reconcile.prose_blockers.DEFECT_LANE,
)


def _decisions(advance, state, label, refusals) -> dict[str, list[str]]:
    """The four decisions the sweep made, read off the stubbed writes.

      promote  — a Backlog card advanced to In Progress by the dependency
                 gate (to Todo until the flip, DRE-7120).
      hold     — a card told why it is NOT being promoted (the refusal's own
                 tag, so a cut that changes the reason fails too), or parked
                 behind the hold label.
      escalate — a card moved into the CEO's queue or into the broken-card
                 lane: the prose-blocker defect route and Planning's stall
                 escalation (the Intake age-out was a third, until DRE-4141
                 deleted it).
      close    — a card or epic moved to Done.

    BOTH move seams are read, and that is not tidiness (DRE-4124). A lane can
    be reached by walking a card along the rail (`cmd_advance`); Planning's
    stall exit writes the lane directly (`cmd_state`), because it parks a card
    rather than walking it along the rail. Reading
    only the first is what made 68 stalled Planning
    cards — held under `needs-human` until this card, escalated after it —
    drop out of the record entirely rather than move buckets. A decision this
    file cannot see is a decision a cut can delete for free, which is the one
    thing the record exists to stop.
    """
    promote, hold, escalate, close = [], [], [], []
    # A park is the hold label and the move together. A dead run's requeue
    # makes the same deliberate `--park` move to the queue since DRE-7108, but
    # holds nothing — the sweep promotes it again — so it is no decision here,
    # exactly as its requeue to Todo was not.
    labelled = {call.args[0] for call in label.call_args_list
                if call.args[1:2] == (reconcile.HOLD_LABEL,)}
    for call in advance.call_args_list:
        ident, to = call.args[0], call.args[1]
        if to == "In Progress":
            promote.append(ident)
        elif to in _ESCALATION_LANES:
            escalate.append(f"{ident} → {to}")
    for call in state.call_args_list:
        ident, to = call.args[0], call.args[1]
        if to == "Done":
            close.append(ident)
        elif to in _ESCALATION_LANES:
            escalate.append(f"{ident} → {to}")
        elif (to == reconcile.QUEUE_LANE and "--park" in call.args[2:]
              and ident in labelled):
            hold.append(f"{ident} parked")
    for call in label.call_args_list:
        if call.args[1:2] == (reconcile.HOLD_LABEL,):
            hold.append(f"{call.args[0]} {reconcile.HOLD_LABEL}")
    hold.extend(f"{ident} {tag}" for ident, tag in refusals)
    return {
        "promote": sorted(set(promote)),
        "hold": sorted(set(hold)),
        "escalate": sorted(set(escalate)),
        "close": sorted(set(close)),
    }


class Replay:
    """One replayed sweep: what it spent, where, what it decided, how long it
    took, and whether it reached the network."""

    def __init__(
        self, fake, decisions, spend_lines, seconds, urlopen, stubbed, printed,
        spy_delegates,
    ):
        self.fake = fake
        self.decisions = decisions
        self.spend_lines = spend_lines
        self.seconds = seconds
        self.urlopen = urlopen
        #: `(reconcile, linear_ops, mid_epic)` — the names that were mocks
        #: during the pass.
        self.stubbed = stubbed
        #: Everything the pass printed, so a test can check it reached its end.
        self.printed = printed
        #: Whether the refusal recorder wrapped the real `_surface_once`.
        self.spy_delegates = spy_delegates

    @property
    def requests(self) -> int:
        """READS. Writes are stubbed and not counted, the convention
        `test_sweep_request_budget` set and `test_sweep_request_cuts` kept: a
        write is work the pass did — a promotion, an epic close, a receipt —
        and it scales with what happened, never with the board."""
        return self.fake.reads

    @property
    def mutations(self) -> list[str]:
        return [q for q, _ in self.fake.queries if "mutation" in " ".join(q.split())]

    @property
    def phases(self) -> dict[str, int]:
        """The per-phase attribution, off the sweep's own `sweep-spend:` lines
        — the same phase names the live run log carries."""
        out: dict[str, int] = {}
        for line in self.spend_lines:
            parts = line.split()
            if parts[1] == "total":
                continue
            out[parts[1]] = int(parts[2])
        return out

    def table(self) -> str:
        """The per-phase table, printed on failure: every phase that spent a
        request, dearest first, and what the lines do not account for."""
        rows = sorted(self.phases.items(), key=lambda kv: (-kv[1], kv[0]))
        width = max([len(name) for name, _ in rows] or [1])
        lines = [f"  {name.ljust(width)}  {n:>4}" for name, n in rows]
        attributed = sum(self.phases.values())
        lines.append(f"  {'(unattributed)'.ljust(width)}  {self.requests - attributed:>4}")
        lines.append(f"  {'TOTAL'.ljust(width)}  {self.requests:>4}")
        return "\n".join(["  phase" + " " * (width - 5) + "  reads"] + lines)


def _changed_names(module, before: dict) -> tuple[str, ...]:
    """Every name in `module` that is not the object it was in `before`.

    Identity, not `isinstance(..., Mock)`: a stub does not have to be a mock to
    replace a phase, and the card's claim is about what this replay CHANGED
    about the sweep, not about which library it changed it with.
    """
    return tuple(sorted(
        name for name, value in vars(module).items() if before.get(name) is not value
    ))


def _gh_read(*args):
    """Every GitHub listing the sweep makes: no pull requests, no branches.

    The board is what is under measurement; a PR fixture would add GitHub
    behaviour the ceiling is not about.
    """
    return "[]"


@contextlib.contextmanager
def _github_stubbed():
    """The five GitHub seams, and nothing else. Every `reconcile` function
    stays live — that is the whole point of this replay."""
    with patch.object(reconcile, "gh_read", side_effect=_gh_read), \
            patch.object(reconcile, "gh", return_value=""), \
            patch.object(reconcile, "gh_dispatch"), \
            patch.object(reconcile, "gh_actions_read", return_value=None), \
            patch.object(reconcile, "_nudge", return_value=False):
        yield


#: The sweep's own process-level ledgers. Cleared around the replay: in
#: production one process is one pass, and a ledger this pass filled would
#: otherwise be read by whatever suite runs next in the same session.
_LEDGERS = (
    reconcile._write_failures, reconcile._read_failures,
    reconcile._stale_defects, reconcile._card_skips,
)


def _run_replay() -> Replay:
    """One full sweep over the committed board, measured."""
    for ledger in _LEDGERS:
        ledger.clear()
    fake = ReplayLinear(board_snapshot.synthetic(REAL_BOARD_CARDS))
    refusals: list[tuple[str, str]] = []
    real_surface = reconcile._surface_once

    @functools.wraps(real_surface)
    def surface_once(identifier, tag, notice):
        refusals.append((identifier, str(tag)))
        return real_surface(identifier, tag, notice)

    before_reconcile = dict(vars(reconcile))
    before_linear = dict(vars(linear_ops))
    before_mid_epic = dict(vars(mid_epic))
    out = io.StringIO()
    with contextlib.ExitStack() as stack:
        enter = stack.enter_context
        enter(_github_stubbed())
        enter(patch.object(reconcile, "REPO_SLUG", SLUG))
        # The WIP cap is a per-repo INPUT, not a phase: this repo's stub runs
        # at the default 8, and a board with more than eight active cards
        # saturates it, so the dependency gate returns before it reads the
        # Backlog at all. Measuring that would be measuring a gate that never
        # ran — the live 2026-09-12 pass spent 18 requests in it. Raised the
        # way `test_sweep_request_cuts` raises it, so the gate is exercised.
        enter(patch.object(reconcile, "MAX_WIP", 1000))
        enter(patch.object(reconcile, "_surface_once", surface_once))
        enter(patch.object(
            validate_card, "VALID_SLUGS", {"agent-bureau", "atlas", SLUG}))
        enter(patch.object(linear_ops, "gql", side_effect=fake.gql))
        # Every phase live means the epic queue's reads too: the real ones,
        # answered by the fake above (conftest stands them in elsewhere).
        enter(patch.object(epic_cap, "labeled_elsewhere", REAL_LABELED_ELSEWHERE))
        enter(patch.object(epic_cap, "waiting_line", REAL_WAITING_LINE))
        # The sweep attributes a phase's spend to the difference between two
        # readings of its own ledger, and that ledger counts what the REAL seam
        # sent. With the seam replaced by the fake, the fake's count is the
        # pass's count — the same substitution `test_sweep_spend_lines` makes.
        enter(patch.object(linear_ops, "requests_made", lambda: fake.requests))
        enter(patch.object(linear_ops, "cmd_comment"))
        advance = enter(patch.object(linear_ops, "cmd_advance"))
        state = enter(patch.object(linear_ops, "cmd_state"))
        label = enter(patch.object(linear_ops, "add_label"))
        enter(patch.object(linear_ops, "remove_label"))
        # The growth record's write, stubbed like the rest (DRE-3643 writes it
        # only when the record MOVED). On this board no epic carries the region
        # yet, so every epic would take one — a `get_issue` and an
        # `issueUpdate` apiece for a record a live epic already has.
        enter(patch.object(linear_ops, "set_description"))
        # …and the read that guards it (DRE-6162). The growth write re-reads
        # the epic first and writes only if the description has not moved, so
        # that re-read is part of the write: an epic whose record has not moved
        # owes no write and pays for neither. Every epic here owes one only
        # because the board carries no region, so the guarded write is stubbed
        # as a write that landed, the same as `set_description` above.
        enter(patch.object(mid_epic, "_write_unless_moved", return_value=None))
        urlopen = enter(patch.object(urllib.request, "urlopen"))
        # WHAT THIS REPLAY CHANGED, read off the modules themselves while the
        # pass is live — never a list this file keeps. "No phase is mocked" is
        # the card's central claim, and a claim checked against its own
        # declaration is not checked at all: a stub added later would be added
        # to the list too.
        stubbed = (
            _changed_names(reconcile, before_reconcile),
            _changed_names(linear_ops, before_linear),
            _changed_names(mid_epic, before_mid_epic),
        )
        # …and that the one non-mock replacement really is a spy: it wraps the
        # function it stands in for, so the refusals are recorded BY watching
        # the real one rather than instead of it. Checked here, while the patch
        # is live — outside the stack the name is the real function again and
        # the question cannot be asked.
        spy_delegates = (
            reconcile._surface_once.__wrapped__ is before_reconcile["_surface_once"]
        )
        reconcile.reset_sweep_cards()
        started = time.monotonic()
        with contextlib.redirect_stdout(out), contextlib.suppress(SystemExit):
            reconcile.main()
        seconds = time.monotonic() - started
    for ledger in _LEDGERS:
        ledger.clear()
    printed = out.getvalue().splitlines()
    lines = [l for l in printed if l.startswith("sweep-spend:")]
    return Replay(
        fake, _decisions(advance, state, label, refusals), lines, seconds,
        urlopen, stubbed, printed, spy_delegates,
    )


@pytest.fixture(scope="session")
def replay() -> Replay:
    """The replay runs ONCE for this module: it is a full sweep over a
    406-card board, and every test below reads that same pass."""
    return _run_replay()


def _recorded() -> dict:
    return json.loads(DECISIONS_PATH.read_text(encoding="utf-8"))


# --------------------------------------------------------------------------
# 1: the ceiling
# --------------------------------------------------------------------------
def test_a_full_sweep_over_the_real_board_stays_inside_the_budget(replay):
    """The card's ceiling, measured on the board the sweep really sweeps."""
    assert replay.requests <= REAL_BOARD_SWEEP_BUDGET, (
        f"one full sweep over the committed board spent {replay.requests} "
        f"Linear read request(s), budget {REAL_BOARD_SWEEP_BUDGET}. Where it "
        f"went:\n{replay.table()}"
    )


def test_the_failure_names_the_phase_that_spent_it(replay):
    """The table is the point: a total nobody can place is a number, not a
    finding. Every phase in it is a `reconcile` function `main()` called."""
    assert replay.phases, (
        f"the replay attributed nothing to any phase: {replay.spend_lines}"
    )
    for name in replay.phases:
        assert callable(getattr(reconcile, name, None)) or name in (
            "board_read", "nudge_loop"
        ), f"phase {name!r} is not a function main() calls"
    assert sum(replay.phases.values()) <= replay.requests
    table = replay.table()
    assert "TOTAL" in table and str(replay.requests) in table


# --------------------------------------------------------------------------
# 2: no phase is mocked
# --------------------------------------------------------------------------
def test_every_linear_write_is_stubbed(replay):
    """The ceiling counts READS. A write that reached the fake is one the
    replay failed to stub — it would ride in the total and, on the one board
    this repo has, would also be a write nobody asked for."""
    assert not replay.mutations, (
        f"{len(replay.mutations)} Linear write(s) reached the board: "
        f"{sorted({' '.join(q.split())[:80] for q in replay.mutations})}"
    )


def test_no_reconcile_function_is_stubbed(replay):
    """THE CARD'S CENTRAL CLAIM, checked against the modules rather than
    against a list this file keeps: while the pass ran, the only things about
    `reconcile` that were not the real thing were the five GitHub seams, two
    config VALUES, and one call-through spy. Every backstop, watchdog, gate and
    report is the real function — which is what `test_sweep_request_cuts`
    cannot say, with 18 of them mocked out of its pass."""
    in_reconcile, in_linear, in_mid_epic = replay.stubbed
    assert set(in_reconcile) == {
        # GitHub, and only GitHub
        "gh", "gh_actions_read", "gh_dispatch", "gh_read", "_nudge",
        # values the run takes from its environment, not phases
        "MAX_WIP", "REPO_SLUG",
        # the refusal recorder, which calls the real one (asserted below)
        "_surface_once",
    }, f"the replay changed something else about the sweep: {in_reconcile}"
    assert replay.spy_delegates, (
        "the refusal recorder replaced `_surface_once` instead of wrapping it "
        "— then the holds below are this test's behaviour, not the sweep's"
    )
    assert set(in_linear) == {
        # the read seam and the counter that reads its ledger
        "gql", "requests_made",
        # the writes, stubbed the way the existing suite stubs them
        "cmd_comment", "cmd_advance", "cmd_state",
        "add_label", "remove_label", "set_description",
    }, f"a Linear READER other than the seam was stubbed: {in_linear}"
    # The growth record's guarded write, and nothing else about the growth
    # report: its re-read is the write's own (DRE-6162).
    assert set(in_mid_epic) == {"_write_unless_moved"}, (
        f"the replay changed something else about the growth report: {in_mid_epic}"
    )


def test_the_pass_ran_to_its_end(replay):
    """A sweep that died in phase three would spend little and decide little,
    and both numbers below would read as a win. The pass prints one line when
    it has finished its own work, and the total is the last thing it prints."""
    assert any(l.startswith("sweep complete:") for l in replay.printed), (
        "the pass never reached its end: " + "\n".join(replay.printed[-8:])
    )
    assert replay.spend_lines[-1].startswith("sweep-spend: total ")


def test_the_full_sweep_counts_its_dependency_cycles(replay):
    """DRE-3539: every full sweep says how many loops across the epic and
    card gates it found, just before its summary — `cycles: 0` included. The
    synthetic board holds none."""
    done = next(i for i, l in enumerate(replay.printed) if l.startswith("sweep complete:"))
    assert replay.printed[done - 1] == "cycles: 0", replay.printed[done - 3:done + 1]
    assert not any(l.startswith("dependency-cycle:") for l in replay.printed)


def test_the_epic_reads_do_not_follow_the_number_of_epics(replay):
    """DRE-3642's cut, measured where the ceiling is: however many epics are
    active, the epic close and the epic gate's relations ride ONE batched
    record between them, and not one relations read per epic each.

    Since DRE-9554 the record is three door reads, and off the door — this
    replay's mode — three Linear copies: the epics' cards and their lane
    moves are read in batches, `EPIC_RECORD_PAGE` epics to a cards request,
    and each epic's children are one request of their own
    (`door_reads.linear_children`). With the door on, as the fleet runs,
    none of the three is a Linear request.

    The guard on the guard is the identifier count: a pass that batched one
    epic would satisfy "one read" and prove nothing, so the read has to be
    asked for the whole active set.
    """
    batched = [
        v for q, v in replay.fake.queries
        if "$numbers" in q and "inverseRelations" in q
    ]
    # The active epics' pages, and the page for this repo's Backlog epics,
    # which are known only once promotion reads Backlog after the carry.
    backlog_epics = {
        int(c["identifier"].split("-")[1]) for c in replay.fake.cards.values()
        if (c.get("state") or {}).get("name") in reconcile.QUEUE_LANES
        and reconcile.card_repo(c) == SLUG and reconcile.card_is_epic(c)
    }
    assert backlog_epics, "the board holds no Backlog epic — the second page proves nothing"
    assert batched and all(len(v["numbers"]) <= reconcile.EPIC_RECORD_PAGE for v in batched)
    assert {int(n) for n in batched[-1]["numbers"]} <= backlog_epics, (
        "the last batched read is the Backlog epics' page and nothing else")
    active = [n for v in batched[:-1] for n in v["numbers"]]
    assert len(active) >= 9, (
        f"the record was read for {len(active)} epic(s) — the 2026-09-12 board "
        "had nine active, and a one-epic batch proves nothing")
    pages = -(-len(active) // reconcile.EPIC_RECORD_PAGE) + 1
    assert len(batched) == pages, f"{len(batched)} batched epic read(s) in one pass"
    # The lane moves: one request for every epic a batch asked for. The
    # record asks for 50 moves an epic; the stale-verdict reads of a card's
    # every lane move (`rereview_watch._state_history`) read the same copy
    # for 250 since DRE-9557, and are not the record's.
    histories = [v for q, v in replay.fake.queries
                 if "$numbers" in q and "history(first: 50)" in q]
    assert sorted(n for v in histories for n in v["numbers"]) == sorted(
        n for v in batched for n in v["numbers"])
    assert len(histories) <= len(batched)
    # The children: one request per epic, each asked once a pass.
    children = [v["id"] for q, v in replay.fake.queries
                if "issue(id: $id)" in q and "trashed" in q]
    assert sorted(children) == sorted(f"DRE-{n}" for v in batched for n in v["numbers"])
    per_epic = [
        q for q, _ in replay.fake.queries
        if "issue(id: $id)" in q and "inverseRelations" in q
    ]
    assert not per_epic, (
        f"{len(per_epic)} per-epic relations read(s) survived the cut"
    )


def test_no_epic_is_read_alone_for_its_growth_or_its_green_light(replay):
    """DRE-3644's cut: the growth report and every green light read the pass's
    batched epic record. On 2026-09-17 this pass read the single-epic shape
    (`mid_epic._EPIC_QUERY`) fifteen times — nine for the growth report, six
    for the gate's green light — for epics the batch had already answered.

    Zero across the WHOLE pass, which is stronger than zero inside those two
    phases, and the batch guard in the test above still proves the record was
    read for the full active set rather than for nobody.
    """
    alone = [
        v.get("id") for q, v in replay.fake.queries
        if "issue(id: $id)" in q and "history(first: 50)" in q
        and "children(first: 250)" in q and "inverseRelations" not in q
    ]
    assert not alone, (
        f"{len(alone)} epic(s) read alone for their growth or green light: "
        f"{sorted(alone)}\n{replay.table()}"
    )


def test_the_expensive_phases_really_ran(replay):
    """Guard the guard: a ceiling met by a pass that skipped the expensive
    phases measures nothing. The phases the 2026-09-12 measurement found the
    spend in are in this pass's own attribution, and the two phases that
    spend nothing at all — the Intake phase, which counts a lane the board
    read already carried, and since DRE-3644 the growth report, which reads
    the pass's epic record — are proved by the lines they printed instead.

    The age-out used to be proved by the cards it MOVED, and three of this
    board's Intake cards used to reach Green Light on every replay. DRE-4141
    deleted it: no card leaves Intake for being old, so the proof is the depth
    report, measured here against a board with a real Intake in it rather than
    against a fixture.

    The escalation check below is keyed on INTAKE rather than on an empty list
    (DRE-4124). Green Light has a second writer now — Planning's stall
    escalation — so "nothing escalates" would no longer state the age-out's
    absence, it would forbid a different rule. Scoped to Intake it still fails
    as loudly if the timer is ever restored, which is the thing it guards."""
    for name in ("promote_ready", "close_finished_epics", "nudge_loop"):
        assert name in replay.phases, (
            f"{name} spent nothing — it did not run: {replay.spend_lines}"
        )
    # The growth report spends NOTHING since DRE-3644 — it reads the record
    # the close already bought — so, like the Intake phase, it is proved by
    # what it printed: one growth line per active epic this repo swept.
    growth = [
        line for line in replay.printed
        if line.startswith("epic-growth: ") and " green-lit at " in line
    ]
    assert len(growth) >= 9, (
        f"the growth report reported {len(growth)} epic(s): {replay.spend_lines}"
    )
    depth = [
        line for line in replay.printed
        if line.startswith(f"{reconcile.INTAKE_DEPTH_PREFIX}:")
    ]
    assert len(depth) == 1, f"the Intake phase said nothing: {replay.spend_lines}"
    assert " waiting in Intake" in depth[0], depth[0]
    intake = {
        card["identifier"] for card in replay.fake.snapshot["cards"]
        if card["state"]["name"] in reconcile.INTAKE_LANE
    }
    from_intake = [
        entry for entry in replay.decisions["escalate"]
        if entry.split(" → ")[0] in intake
    ]
    assert not from_intake, (
        f"an Intake card was escalated off this board: {from_intake}"
    )


# --------------------------------------------------------------------------
# 3: the decisions
# --------------------------------------------------------------------------
def _decision_diff(made: dict, recorded: dict) -> str:
    """What moved, by name and by key — never the two 233-line lists side by
    side, which is a wall nobody reads."""
    out = []
    for key in sorted(set(made) | set(recorded)):
        mine, theirs = set(made.get(key, ())), set(recorded.get(key, ()))
        for label, gap in (("no longer", theirs - mine), ("newly", mine - theirs)):
            if gap:
                shown = sorted(gap)
                out.append(
                    f"  {key}: {len(gap)} {label} decided — "
                    + ", ".join(shown[:8]) + (", …" if len(shown) > 8 else "")
                )
    return "\n".join(out)


def test_the_sweeps_decisions_match_the_recorded_ones(replay):
    """The ceiling alone can be met by a sweep that does less work. This is
    what makes such a cut fail by name — and what makes a cut that changes no
    decision pass, which is the whole point of the cut siblings."""
    recorded = _recorded()["decisions"]
    # A boolean, so the failure is the diff below and not pytest's own
    # side-by-side repr of two 233-line lists.
    unchanged = replay.decisions == recorded
    assert unchanged, (
        "the sweep's decisions over the committed board changed:\n"
        + _decision_diff(replay.decisions, recorded)
        + f"\n(re-record with the replay if the change is intended: {DECISIONS_PATH.name})"
    )


def test_the_recorded_decisions_say_something(replay):
    """Guard the guard: four empty lists would pass the comparison above
    against a sweep that did nothing at all. The recorded holds are the weight
    — one line per card the gate refused, naming the card AND the reason — so a
    cut that meets the ceiling by not evaluating the Backlog fails by name.

    `promote` and `close` are recorded EMPTY on this board and each is a pinned
    decision too: no epic here carries a second-critic round and no one-off
    carries a verdict the fleet wrote, so nothing is promotable; and no lane the
    board holds is Done, so no epic is finished. A cut that started moving cards
    under those conditions fails here as loudly.

    `escalate` used to be recorded empty as the evidence the age-out was gone —
    three Intake cards past the 48-hour window reached Green Light on every
    replay until DRE-4141 deleted the rule. Since DRE-4124 the lane has a
    second writer, Planning's stall escalation, so the evidence is no longer an
    empty list but the ABSENCE OF INTAKE from a list that is otherwise full:
    still no card leaving Intake for being old, and a restored timer still
    fails here.
    """
    recorded = _recorded()["decisions"]
    assert set(recorded) == {"promote", "hold", "escalate", "close"}
    assert len(recorded["hold"]) > 100, recorded["hold"][:5]
    intake = {
        card["identifier"] for card in replay.fake.snapshot["cards"]
        if card["state"]["name"] in reconcile.INTAKE_LANE
    }
    assert not [
        entry for entry in recorded["escalate"]
        if entry.split(" → ")[0] in intake
    ], recorded["escalate"]
    for entry in recorded["hold"]:
        ident, _, reason = entry.partition(" ")
        assert ident.startswith("DRE-") and reason, entry


# --------------------------------------------------------------------------
# 4: it is a test, not an expedition
# --------------------------------------------------------------------------
def test_the_replay_runs_in_under_thirty_seconds(replay):
    assert replay.seconds < SECONDS_CEILING, (
        f"the replay took {replay.seconds:.1f}s, ceiling {SECONDS_CEILING}s"
    )


def test_the_epic_queue_ran_on_its_real_reads(replay):
    """DRE-5152: both phases ran, each on the one query it makes over a board
    that labels nobody — so the line was read and the fleet was not."""
    asked = [" ".join(q.split()) for q, _ in replay.fake.queries]
    labeled = [q for q in asked if " ".join(epic_cap.LABELED_QUERY.split()) == q]
    waiting = [q for q in asked if " ".join(epic_cap.WAITING_QUERY.split()) == q]
    in_motion = [q for q in asked if " ".join(epic_cap.IN_MOTION_QUERY.split()) == q]
    assert len(labeled) == 1 and len(waiting) == 1, replay.table()
    assert in_motion == [], "nobody is waiting, so the fleet is never counted"
    assert "epic-start: nobody waiting" in replay.printed


def test_the_replay_never_touches_the_network(replay):
    assert not replay.urlopen.called, (
        f"the replay reached the network {replay.urlopen.call_count} time(s) — "
        "every Linear request must be served by the fake"
    )


# --------------------------------------------------------------------------
# Re-recording, for the cut siblings
# --------------------------------------------------------------------------
def _record() -> int:
    """Measure the replay and write both halves of its record: the decisions
    file, and the number a cut sibling puts in `REAL_BOARD_SWEEP_BUDGET`.

    Here rather than in a script of its own, because the thing that measures
    and the thing that records must be the same pass: a recorder that built the
    board its own way would record a board the ceiling was never measured over.
    """
    replay = _run_replay()
    DECISIONS_PATH.write_text(
        json.dumps(
            {
                "record": "what one full reconcile sweep DECIDES over the "
                          "replayed board: which cards it promotes, holds, "
                          "escalates and closes",
                "produced_by": "tests/test_sweep_real_board.py --record",
                "board": f"board_snapshot.synthetic({REAL_BOARD_CARDS}) — the "
                         "board DRE-3918 left in place of the real 2026-09-12 "
                         "snapshot, sized to the card count that snapshot "
                         "recorded",
                "recorded_on": datetime.now(UTC).date().isoformat(),
                "no_request_count_here": "the ceiling lives once, in "
                                         "REAL_BOARD_SWEEP_BUDGET; a second "
                                         "number in this file could disagree "
                                         "with it",
                "decisions": replay.decisions,
            },
            indent=1,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"recorded {DECISIONS_PATH.relative_to(ROOT)}: "
          + ", ".join(f"{k} {len(v)}" for k, v in replay.decisions.items()))
    print(f"REAL_BOARD_SWEEP_BUDGET is {REAL_BOARD_SWEEP_BUDGET}; this pass "
          f"spent {replay.requests}:")
    print(replay.table())
    return 0


if __name__ == "__main__":
    if sys.argv[1:] != ["--record"]:
        sys.exit("usage: python3 tests/test_sweep_real_board.py --record")
    sys.exit(_record())
