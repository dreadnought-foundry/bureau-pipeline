"""RED-first tests: the sweep's Linear request count must not scale with the
board (DRE-2929).

THE INCIDENT (2026-09-01). The reconcile sweep spent one Linear request per
card, per sweep, per repo, fetching comment bodies it usually threw away. Four
repos' sweeps together exhausted the 2,500/hour workspace quota and every card
in the fleet stopped for seven hours. The peak hour was ~85% of the ceiling
with every unmeasured term at its floor, so this is structural rather than a
bad day — and `flag_stalled_planning` was the pathological term: it has no repo
filter at all, so every repo's sweep paid one request for every Planning card
on the whole board, including repos with no candidates.

WHAT IS UNDER TEST:
  * `active_cards` selects the fifty-comment window inline — the shape
    `backlog_children` already uses — so one paged read replaces every per-card
    comment fetch in both watchdogs.
  * `flag_stalled_planning` filters by repo, the way `flag_stranded` does: a
    card labelled for another repo is that repo's sweep's business.
  * The age gate runs BEFORE anything reads the card's comments, in both
    watchdogs.
  * `active_cards()` is read ONCE per sweep, shared across its call sites —
    `SWEPT_LANES` already unions the lane sets those callers ask for. The
    planner line's Green Light read (DRE-5178), the one sanctioned board read
    outside it, went with the line's drain (DRE-8622).
  * A whole sweep over a fixed fake board stays inside a stated request budget,
    and tripling the board does not move it. The next N+1 fails this suite
    rather than the quota.

None of these tests may change WHICH cards the sweep promotes, holds or
comments on — this card is cost only.

Run: cd bureau-pipeline && python3 -m pytest tests/test_sweep_request_budget.py -v
"""
from __future__ import annotations

import contextlib
import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/agent-bureau")
os.environ.setdefault("REPO_SLUG", "agent-bureau")
os.environ.setdefault("GH_TOKEN", "x")

import door_reads  # noqa: E402
import linear_ops  # noqa: E402
import reconcile  # noqa: E402
import validate_card  # noqa: E402


@pytest.fixture(autouse=True)
def _pin_repo_slug(monkeypatch):
    """reconcile.REPO_SLUG is bound at import; pin it so these cards are
    recognised regardless of collection order (the hazard test_human_hold.py
    pins for the same reason)."""
    monkeypatch.setattr(reconcile, "REPO_SLUG", "agent-bureau")


@pytest.fixture(autouse=True)
def _pin_valid_slugs(monkeypatch):
    monkeypatch.setattr(
        validate_card, "VALID_SLUGS", {"agent-bureau", "atlas", "bureau-pipeline"}
    )


@pytest.fixture(autouse=True)
def _pin_live_snapshot(monkeypatch):
    """No live gh fetch from a test run (DRE-2260's canonical-snapshot
    re-check)."""
    monkeypatch.setattr(
        reconcile,
        "live_rail_slugs",
        lambda: frozenset({"agent-bureau", "atlas", "bureau-pipeline"}),
        raising=False,
    )


@pytest.fixture(autouse=True)
def _clean_ledgers():
    reconcile._write_failures.clear()
    reconcile._read_failures.clear()
    reconcile._stale_defects.clear()
    yield
    reconcile._write_failures.clear()
    reconcile._read_failures.clear()
    reconcile._stale_defects.clear()


def _iso(minutes_ago: float) -> str:
    return (
        (datetime.now(UTC) - timedelta(minutes=minutes_ago))
        .isoformat()
        .replace("+00:00", "Z")
    )


def _card(
    identifier="DRE-2929",
    state="In Progress",
    labels=("repo:agent-bureau",),
    minutes_stale=45.0,
    bodies=(),
):
    """A card in the shape `active_cards` returns it — comments included,
    because that is the whole point of this card."""
    return {
        "id": f"uuid-{identifier}",
        "identifier": identifier,
        "title": "a card the sweep must not pay per-card for",
        "description": "work",
        "createdAt": _iso(minutes_stale),
        "updatedAt": _iso(minutes_stale),
        "state": {"name": state},
        "labels": {"nodes": [{"name": n} for n in labels]},
        # NEWEST FIRST, the order Linear answers a comment window in
        # (DRE-3250); `bodies` is written oldest→newest.
        "comments": {"nodes": [{"body": b} for b in reversed(list(bodies))]},
    }


# The single-issue comment query every per-card fetch in the pipeline sends
# (linear_ops.comment_bodies / count_comments). Recognised by its filter so the
# fake can count it separately from the board reads — a fetch of this shape,
# once per card, is exactly what exhausted the quota.
_PER_CARD_COMMENTS = "query($id: String!) { issue(id: $id) {"
_BOARD_READ = "state: {name: {in: $states}}"
_BACKLOG_READ = reconcile.QUEUE_STATE_FILTER


def _BACKLOG_COPY_READ(query, variables) -> bool:  # noqa: N802 — reads as the constants above
    """Is this `backlog_children`'s read — the read door's board copy
    (`door_reads.linear_board`) of exactly the queue's lanes, with their
    relations (DRE-9308)? The lift pass reads the same lanes through the same
    copy with no relations (DRE-9554), and is a lane read of its own."""
    return (query.startswith(door_reads._BOARD_QUERY.split("%s")[0])
            and "inverseRelations" in query
            and set((variables or {}).get("states") or ()) == set(reconcile.QUEUE_LANES))


class FakeLinear:
    """A Linear that answers the sweep's reads and counts every request.

    It honours the lane filter the way Linear does, so a query for one lane set
    never sees another's cards — the property the sweep's correctness rests on.
    """

    def __init__(self, active=(), backlog=()):
        self.active = list(active)
        self.backlog = list(backlog)
        self.queries: list[str] = []
        #: The variables every board read was sent with, in order.
        self.board_variables: list[dict] = []
        #: The Backlog reads through the read door's copy (DRE-9308).
        self.backlog_copy_reads = 0

    # -- counters ---------------------------------------------------------
    @property
    def requests(self) -> int:
        return len(self.queries)

    @property
    def board_reads(self) -> int:
        return sum(1 for q in self.queries if _BOARD_READ in q)

    @property
    def per_card_reads(self) -> int:
        return sum(1 for q in self.queries if q.lstrip().startswith(_PER_CARD_COMMENTS))

    # -- the seam ---------------------------------------------------------
    def gql(self, query, variables=None):
        self.queries.append(query)
        if _BACKLOG_COPY_READ(query, variables):
            # The Backlog read, through the read door's copy since DRE-9308:
            # the queue's lanes, read with their relations.
            self.backlog_copy_reads += 1
            return {"issues": {"nodes": list(self.backlog),
                               "pageInfo": {"hasNextPage": False}}}
        if _BOARD_READ in query:
            self.board_variables.append(dict(variables or {}))
            wanted = set((variables or {}).get("states") or ())
            nodes = [c for c in self.active if c["state"]["name"] in wanted]
            return {"issues": {"nodes": nodes, "pageInfo": {"hasNextPage": False}}}
        if _BACKLOG_READ in query:
            return {
                "issues": {
                    "nodes": list(self.backlog),
                    "pageInfo": {"hasNextPage": False},
                }
            }
        if "history(first:" in query and "$numbers" in query:
            # The read door's lane-history copy (DRE-9554): each card's moves.
            wanted = {int(n) for n in (variables or {}).get("numbers") or ()}
            return {"issues": {"nodes": [
                {"identifier": c["identifier"],
                 "history": {"pageInfo": {"hasNextPage": False},
                             "nodes": (c.get("history") or {}).get("nodes") or []}}
                for c in self.active + self.backlog
                if int(c["identifier"].split("-")[1]) in wanted]}}
        if query.lstrip().startswith(_PER_CARD_COMMENTS):
            ident = (variables or {}).get("id")
            for card in self.active + self.backlog:
                if card["identifier"] == ident:
                    return {"issue": {"comments": card["comments"]}}
            return {"issue": {"comments": {"nodes": []}}}
        raise AssertionError(f"unexpected Linear query: {query}")


@contextlib.contextmanager
def _linear(fake):
    """Point every Linear read at `fake` and stub every write."""
    with patch.object(
        reconcile.linear_ops, "gql", side_effect=fake.gql
    ), patch.object(
        reconcile.linear_ops, "cmd_comment"
    ), patch.object(
        reconcile.linear_ops, "cmd_advance"
    ), patch.object(
        reconcile.linear_ops, "cmd_state"
    ), patch.object(
        reconcile.linear_ops, "add_label"
    ):
        reconcile.reset_sweep_cards()
        yield


# --------------------------------------------------------------------------
# 1: the board read carries the comments
# --------------------------------------------------------------------------
def test_active_cards_selects_the_cards_comments_inline():
    """The shape `backlog_children` already uses (`linear_ops.COMMENT_WINDOW_GQL`),
    so the watchdogs read bodies off the card they were handed."""
    fake = FakeLinear()
    with _linear(fake):
        reconcile.active_cards(reconcile.WATCHDOG_LANES)
    assert fake.board_reads == 1
    assert linear_ops.COMMENT_WINDOW_GQL in " ".join(fake.queries[0].split()), (
        "active_cards must select the card's comments inline — without them "
        "every watchdog pays one request per card"
    )


def test_card_comment_bodies_reads_the_query_the_card_came_from():
    """Same list `linear_ops.comment_bodies` returns, oldest→newest, for zero
    requests."""
    card = _card(bodies=("first", "second"))
    assert reconcile.card_comment_bodies(card) == ["first", "second"]
    assert reconcile.card_comment_bodies(_card()) == []


# --------------------------------------------------------------------------
# 2: neither watchdog issues a per-card comment fetch
# --------------------------------------------------------------------------
def _watchdog_requests(card_count: int) -> FakeLinear:
    """Run the whole watchdog (both passes) over `card_count` Todo cards and
    `card_count` Planning cards, and report what it cost."""
    active = [
        _card(f"DRE-{9000 + n}", state="In Progress", minutes_stale=45.0)
        for n in range(card_count)
    ] + [
        _card(f"DRE-{9500 + n}", state="Planning", minutes_stale=6000.0)
        for n in range(card_count)
    ]
    fake = FakeLinear(active=active)
    with _linear(fake):
        reconcile.flag_stranded()
    return fake


@pytest.mark.parametrize("card_count", [1, 12, 60])
def test_neither_watchdog_fetches_comments_per_card(card_count):
    """THE COST BUG: one request per card, per sweep, per repo."""
    fake = _watchdog_requests(card_count)
    assert fake.per_card_reads == 0, (
        f"{fake.per_card_reads} per-card comment fetch(es) for {card_count} "
        "cards — the bodies come with the board read now"
    )


def test_watchdog_request_count_is_independent_of_card_count():
    """The regression this card exists to make impossible: a bigger board must
    cost the same number of requests."""
    small = _watchdog_requests(2).requests
    large = _watchdog_requests(60).requests
    assert small == large, (
        f"2 cards cost {small} request(s) and 60 cost {large} — the sweep is "
        "still paying per card"
    )


# --------------------------------------------------------------------------
# 3: the Planning watchdog has a repo filter
# --------------------------------------------------------------------------
def test_planning_watchdog_ignores_another_repos_cards():
    """A sweep for repo A must make no request on account of repo B's Planning
    cards, and must not speak on them either — that is B's sweep's job, exactly
    as it already is in flag_stranded."""
    mine = _card("DRE-1000", state="Planning", labels=("repo:agent-bureau",),
                 minutes_stale=6000.0)
    theirs = _card("DRE-1001", state="Planning", labels=("repo:atlas",),
                   minutes_stale=6000.0)
    fake = FakeLinear(active=[mine, theirs])
    with _linear(fake), patch.object(
        reconcile.routing_verdict, "is_parked", side_effect=lambda b: False
    ) as parked, patch.object(
        reconcile.linear_ops, "cmd_comment"
    ) as comment:
        flagged = reconcile.flag_stalled_planning()
    assert flagged == {"DRE-1000"}, "this repo's stalled Planning card still flags"
    assert parked.call_count == 1, (
        "another repo's Planning card must not be examined at all — its "
        "comments are a request this sweep has no business paying for"
    )
    assert [c.args[0] for c in comment.call_args_list] == ["DRE-1000"]


def test_planning_watchdog_still_sees_a_card_with_no_repo_label():
    """The whole front path arrives in Planning without a `repo:` label —
    assigning one is what Planning does — so the filter must skip only cards
    labelled for a DIFFERENT repo (flag_stranded's exact rule)."""
    unlabelled = _card("DRE-1002", state="Planning", labels=(), minutes_stale=6000.0)
    fake = FakeLinear(active=[unlabelled])
    with _linear(fake):
        flagged = reconcile.flag_stalled_planning()
    assert flagged == {"DRE-1002"}


# --------------------------------------------------------------------------
# 4: the age gate runs before any comment read
# --------------------------------------------------------------------------
def test_stranded_watchdog_gates_on_age_before_reading_comments():
    """A card too young to flag must reach NO check that reads what it says.

    flag_stranded's age gate is "elapsed time OR a prior redispatch receipt"
    (DRE-2736 — a redispatch resets updatedAt every cycle and would otherwise
    hide the strand forever), so the receipt is an INPUT to the gate rather
    than something read past it. What must not happen before the gate is any
    other reading of the card's comments, and — since DRE-2929 — any request at
    all: the receipt is read off the board snapshot the card arrived in."""
    young = _card("DRE-1003", state="In Progress",
                  minutes_stale=reconcile.WATCHDOG_MINUTES - 5)
    fake = FakeLinear(active=[young])
    with _linear(fake), patch.object(
        reconcile.routing_verdict, "is_parked", side_effect=lambda b: False
    ) as parked:
        reconcile.flag_stranded()
    assert parked.call_count == 0, (
        "the age gate must run before anything past it reads the card's comments"
    )
    assert fake.per_card_reads == 0


def test_planning_watchdog_reads_a_young_card_off_the_board_read_only():
    """A young Planning card costs no request of its own.

    It used to cost nothing at all: the age gate ran before the comments were
    looked at. Since DRE-5177 the planner line is read BEFORE the clock — a
    card dispatched from the line five minutes ago has a fresh `updatedAt` and
    may still have waited past the line's bound — so a young card's comments
    ARE read. They are read off the window the board query already returned,
    once, and never fetched per card: the request budget is unchanged."""
    young = _card("DRE-1004", state="Planning",
                  minutes_stale=reconcile.PLANNING_MINUTES - 5)
    fake = FakeLinear(active=[young])
    real_bodies = reconcile.card_comment_bodies
    with _linear(fake), patch.object(
        reconcile, "card_comment_bodies", side_effect=real_bodies
    ) as bodies:
        reconcile.flag_stalled_planning()
    assert bodies.call_count == 1, "read once, off the board read"
    assert fake.per_card_reads == 0


def test_planning_watchdog_reads_the_comments_once_it_is_past_the_gate():
    """Guard the guard: the assertion above must be about ORDER, not about a
    watchdog that stopped reading comments altogether — a stale card's PARKED
    verdict and prior WATCHDOG_TAG both still have to be read."""
    stale = _card("DRE-1006", state="Planning", minutes_stale=6000.0)
    fake = FakeLinear(active=[stale])
    real_bodies = reconcile.card_comment_bodies
    with _linear(fake), patch.object(
        reconcile, "card_comment_bodies", side_effect=real_bodies
    ) as bodies:
        reconcile.flag_stalled_planning()
    assert bodies.call_count == 1


# --------------------------------------------------------------------------
# 5: one board read per sweep, across every call site
# --------------------------------------------------------------------------
def _sweep_mocks():
    """Every seam a full sweep touches that would reach GitHub. The Linear
    reads under test — both watchdogs, the Intake gate, the nudge loop's own
    read and the promotion gate — stay REAL, or this measures nothing."""
    return [
        mock.patch.object(reconcile, name)
        for name in (
            "drain_retiring_lanes", "unstick_conflicts", "retrigger_dead_heads",
            "flag_no_checks_prs", "flag_unowned_prs", "flag_unlanded_work",
            "fix_approved_but_red", "retry_dead_fix_runs",
            "restart_answered_blockers", "review_dependabot_prs",
            "card_dependabot_prs", "file_dependabot_takeovers", "settle_dependabot_takeovers",
            "recover_crashed_reviews", "check_dependabot_capacity",
            "close_finished_epics", "report_break_glass",
            "report_fix_concurrency", "report_evicted_fix_runs",
            "report_epic_growth",
        )
    ]


def _run_sweep(fake) -> FakeLinear:
    with contextlib.ExitStack() as stack:
        for m in _sweep_mocks():
            stack.enter_context(m)
        # The WIP cap is a different mechanism with its own tests, and it short-
        # circuits the promotion gate's read — which would let a board that
        # tripled its way over the cap look CHEAPER. Pinned high so what is
        # measured here is request count and nothing else.
        stack.enter_context(mock.patch.object(reconcile, "MAX_WIP", 1000))
        stack.enter_context(_linear(fake))
        reconcile.main()
    return fake


#: An Intake card far past any window the lane ever had. A literal since
#: DRE-4141: the sweep has no opinion about how old an Intake card is any
#: more, so a fixture that asked the code for one would have nothing to ask.
_THIRTY_DAYS = 30 * 24 * 60


def _fixed_board(scale: int = 1):
    """A board whose every card is one the sweep must LOOK at: stale Todo
    cards with no run receipt (the watchdog's own case, which then makes the
    nudge loop skip them), stale Planning cards, and long-waiting Intake
    cards."""
    active = []
    for n in range(4 * scale):
        active.append(_card(f"DRE-{7000 + n}", state="In Progress", minutes_stale=600.0))
        active.append(_card(f"DRE-{7300 + n}", state="Planning",
                            minutes_stale=6000.0))
        active.append(_card(f"DRE-{7600 + n}", state="Intake", labels=(),
                            minutes_stale=_THIRTY_DAYS))
    backlog = [
        _card(f"DRE-{8000 + n}", state="Backlog", labels=("repo:atlas",))
        for n in range(4 * scale)
    ]
    return active, backlog


def test_the_board_is_read_once_per_sweep():
    """Four call sites — both watchdogs, the Intake gate and the nudge loop —
    and SWEPT_LANES already unions the lanes they ask for, so one read serves
    all of them.

    There was ONE sanctioned exception (DRE-5178): the planner line's backstop
    read Green Light, which is outside SWEPT_LANES on purpose — widening the
    union would hand the CEO's queue to every reader of it, the hand-built
    move to In Review first. The backstop's drain was deleted with the cap
    (DRE-8622), so no lane read is of Green Light now.

    The one read is of BOARD_READ_LANES since DRE-6576 — SWEPT_LANES plus the
    outage alarm's Triage lane, so the alarm finds its own open card in it.

    And the idle check (CEO, 2026-10-02): one read of `reconcile.IDLE_LANES`
    asks whether a card of this repo is in motion or in Backlog — through the
    read door's copy since DRE-9308. It serves no reader; it is what lets an
    idle repo skip the board read altogether.

    And the Intake blocker notice (DRE-4152): one read of
    `reconcile.INTAKE_BLOCKED_READ_LANES` — the work lanes, and the queue for
    a card under a running epic — WITH their relations, which the board read
    does not carry, through the read door's copy since DRE-9308. Asked only
    when Intake and a work lane both hold a card on the board read.

    And the lift pass (DRE-7755): on a full pass that is not idle,
    `repo_held_epics.lift_pass` reads this repo's Queued cards wearing the
    hold, once, straight after the idle check — so the cards it lifts reach
    promotion unheld on the same pass."""
    active, backlog = _fixed_board()
    fake = _run_sweep(FakeLinear(active=active, backlog=backlog))
    lanes = [tuple(v["states"]) for v in fake.board_variables]
    swept = [s for s in lanes if s == tuple(reconcile.BOARD_READ_LANES)]
    others = [s for s in lanes if s != tuple(reconcile.BOARD_READ_LANES)]
    assert len(swept) == 1, (
        f"{len(swept)} reads of BOARD_READ_LANES in one sweep — active_cards() "
        "must be read once and shared"
    )
    assert others == [tuple(reconcile.IDLE_LANES), tuple(reconcile.QUEUE_LANES),
                      tuple(reconcile.INTAKE_BLOCKED_READ_LANES)], (
        f"the only lane reads outside SWEPT_LANES are the idle check's, the "
        f"lift pass's held Queued cards (DRE-7755) and the Intake blocker "
        f"notice's: {others}"
    )


def test_a_lane_outside_the_swept_union_still_gets_its_own_read():
    """The cache serves the union it read. A caller asking for a lane outside
    SWEPT_LANES must still get a real query rather than a silently empty
    answer. `drain_retiring_lanes` was that caller until DRE-6753 put the
    retiring lanes in the read itself; a lane no phase reads stands in."""
    outside = _card("DRE-1005", state="Duplicate")
    fake = FakeLinear(active=[outside])
    with _linear(fake):
        reconcile.active_cards(reconcile.WATCHDOG_LANES)
        got = reconcile.active_cards(("Duplicate",))
    assert [c["identifier"] for c in got] == ["DRE-1005"]
    assert fake.board_reads == 2


# --------------------------------------------------------------------------
# 6: the budget itself
# --------------------------------------------------------------------------
# What one full sweep may spend on Linear, over ANY board. THREE paged reads —
# the active lanes, the Backlog and Green Light — and nothing else. It used to
# be two plus the Intake age-out's per-card stated-reason reads, capped per
# sweep by construction; DRE-4141 deleted the age-out, so the lane costs the
# count it takes off the board read it already paid for and nothing more.
# Raising this number is a decision, and it is made here rather than discovered
# by a quota exhaustion at 11am (2026-09-01: 2,500/hr, seven hours of a stopped
# fleet).
#
# 2 -> 3 (DRE-5178): the planner line's backstop reads Green Light, because a
# run whose epic has just moved there still holds its planner slot until its
# release step, and a line that could not see that claim would hand the slot
# out twice. It is one paged read per sweep, a function of the lane and never of
# the cards in it, and Green Light stays outside SWEPT_LANES so no other reader
# starts acting on the CEO's queue.
#
# 3 -> 4 (the CEO, 2026-10-02 ~18:00 PT; Stage 2 BP-2): the idle check. "An
# idle sweep costs almost nothing" — the demo repo's sweep always runs — so a
# full pass first asks ONE existence question (`reconcile.IDLE_QUERY`, `first:
# 1`, ids only): is any card of this repo in Todo, In Progress, In Review or
# Backlog? On a repo with work that is one request more than before; on an
# idle repo it skips promotion and the repo's work-lane phases, while the
# fleet-wide Planning and Intake phases still run — the check plus their two
# reads, three in all (`test_reconcile_idle_sweep.py`). With the read door on,
# the check is asked of the door and costs no Linear request.
#
# 4 -> 5 (DRE-4152, point 4 of the CEO's signed answer of 2026-09-17): the
# Intake blocker notice. An Intake card that blocks this repo's work in flow is
# named once on the blocked card's epic, and which cards block which is a
# RELATION — the board read carries none. So the phase reads this repo's cards
# in Todo, In Progress and In Review, and Backlog under an In Progress epic,
# with their relations inline: one paged read, filtered by the repo label, and
# asked only when the board read already holds a card in Intake and one in a
# work lane. A function of the lanes, never of the cards in them.
#
# 5 -> 6 (DRE-7755): the lift pass. A repo whose cap was 0 holds its approved
# epics' Queued children `wip-cap-held` (DRE-7754); once the cap is above 0,
# every full pass that is not idle reads this repo's Queued cards wearing the
# hold — one paged read, filtered by the repo label — and lifts the cap's
# holds before promotion. An idle pass skips it: it has no Queued card of this
# repo waiting, so none held for the cap. The read is not served from the door,
# which is off by default fleet-wide, and a whole-thread read is added only
# for a held card whose comment window is partial — none on this board.
#
# 6 -> 5 (DRE-8622): the planner line's Green Light read is gone. The cap was
# removed (epic DRE-8539), nothing joins the line since DRE-8617, and the
# sweep's one-way drain of what it still held was deleted with the ledger it
# read, so the read added in 2 -> 3 is no longer asked.
SWEEP_REQUEST_BUDGET = 5


def test_one_sweep_stays_within_the_request_budget():
    active, backlog = _fixed_board()
    fake = _run_sweep(FakeLinear(active=active, backlog=backlog))
    assert fake.requests <= SWEEP_REQUEST_BUDGET, (
        f"one sweep spent {fake.requests} Linear requests, budget "
        f"{SWEEP_REQUEST_BUDGET}: {fake.queries}"
    )


def test_the_budget_does_not_move_when_the_board_triples():
    """The structural claim, stated as a test: sweep cost is a function of the
    LANES, not of the cards in them."""
    small = _run_sweep(FakeLinear(*_fixed_board(1))).requests
    large = _run_sweep(FakeLinear(*_fixed_board(3))).requests
    assert small == large, (
        f"a board of 12 active cards cost {small} request(s) and one of 36 "
        f"cost {large} — the sweep still scales with the board"
    )


# --------------------------------------------------------------------------
# 7: a finished epic in Backlog closes off the Backlog read the pass already
#    makes (DRE-6410)
# --------------------------------------------------------------------------
# The close reads its epics' children off the pass's epic record
# (`reconcile.epic_records`). Off the door — this suite's mode — the record is
# the read door's three copies since DRE-9554: one cards request for up to
# EPIC_RECORD_PAGE epics, one lane-history request for them, and one children
# request per epic. The Backlog itself is read once, by the promotion phase,
# and the Backlog epics are closed off that same list — so a board with
# Backlog epics of this repo costs their record and nothing else.
_EPIC_RECORD_READ = "comments(first: 250)"
_EPIC_HISTORY_READ = "history(first: 50)"
_EPIC_CHILDREN_READ = "trashed"


def _epic(identifier, state="Backlog", labels=("repo:agent-bureau",)):
    """An epic in the shape the board and Backlog reads return it: one child
    node is all `children(first: 1)` selects, and all `card_is_epic` asks."""
    card = _card(identifier, state=state, labels=labels, minutes_stale=600.0)
    card["title"] = f"[EPIC] {identifier}: a container, never built"
    card["children"] = {"nodes": [{"id": f"kid-of-{identifier}"}]}
    card["parent"] = None
    return card


class EpicBoard(FakeLinear):
    """`FakeLinear` that also answers the epic record, from `kids`: each epic's
    children's lanes. The record carries the epic's own lane, read off the
    board the epic sits on."""

    def __init__(self, active=(), backlog=(), kids=None):
        super().__init__(active=active, backlog=backlog)
        self.kids = dict(kids or {})

    @property
    def epic_record_reads(self) -> int:
        """The record's cards requests, `EPIC_RECORD_PAGE` epics each."""
        return sum(1 for q in self.queries if _EPIC_RECORD_READ in q)

    @property
    def epic_history_reads(self) -> int:
        return sum(1 for q in self.queries if _EPIC_HISTORY_READ in q)

    @property
    def epic_children_reads(self) -> int:
        return sum(1 for q in self.queries if _EPIC_CHILDREN_READ in q)

    @property
    def backlog_reads(self) -> int:
        """The Backlog lane's own read — `backlog_children`'s. The Intake
        blocker notice's read names Backlog too, beside the work lanes, and
        is a board read of its own (DRE-4152)."""
        return self.backlog_copy_reads

    def gql(self, query, variables=None):
        reads = (_EPIC_RECORD_READ, _EPIC_HISTORY_READ, _EPIC_CHILDREN_READ)
        if not any(read in query for read in reads):
            return super().gql(query, variables)
        self.queries.append(query)
        v = variables or {}
        if _EPIC_CHILDREN_READ in query:
            # `door_reads.linear_children`: one epic's children, one page.
            return {"issue": {"children": {
                "pageInfo": {"hasNextPage": False, "endCursor": None},
                "nodes": [
                    {"identifier": f"{v['id']}-kid-{n}", "createdAt": _iso(600.0),
                     "state": {"name": s}, "trashed": None}
                    for n, s in enumerate(self.kids.get(v["id"], ()))]}}}
        numbers = {int(n) for n in v.get("numbers") or ()}
        lanes = {c["identifier"]: c["state"]["name"] for c in self.active + self.backlog}
        nodes = [
            {
                "id": f"uuid-{ident}",
                "identifier": ident,
                "description": "epic",
                "state": {"name": lanes.get(ident, "Backlog")},
                "history": {"pageInfo": {"hasNextPage": False}, "nodes": []},
                "inverseRelations": {"nodes": [], "pageInfo": {"hasNextPage": False}},
                "comments": {"nodes": [], "pageInfo": {"hasNextPage": False}},
            }
            for ident in self.kids
            if int(ident.split("-")[1]) in numbers
        ]
        return {"issues": {"nodes": nodes, "pageInfo": {"hasNextPage": False}}}


def _run_closing_sweep(fake, *, advance=None) -> EpicBoard:
    """`_run_sweep` with the epic close REAL — the phase under test — and the
    chain advance it makes on a close recorded rather than read. The state
    and comment writes are left on the fake, as `fake.state` and
    `fake.comment`."""
    with contextlib.ExitStack() as stack:
        for m in _sweep_mocks():
            if m.attribute != "close_finished_epics":
                stack.enter_context(m)
        stack.enter_context(mock.patch.object(reconcile, "MAX_WIP", 1000))
        stack.enter_context(mock.patch.object(
            reconcile, "advance_unblocked_epics", advance or mock.MagicMock()))
        stack.enter_context(_linear(fake))
        # Inside `_linear`, which stubs the writes too: these are the ones read.
        fake.state = stack.enter_context(mock.patch.object(linear_ops, "cmd_state"))
        fake.comment = stack.enter_context(mock.patch.object(linear_ops, "cmd_comment"))
        reconcile.main()
    return fake


def _board_with_backlog_epics(count: int, kids=("Done", "In Progress")) -> EpicBoard:
    """The budget's fixed board plus `count` Backlog epics of this repo, each
    with a child still open — so the record is read and nothing is written."""
    active, backlog = _fixed_board()
    epics = [_epic(f"DRE-{8800 + n}") for n in range(count)]
    return EpicBoard(active=active, backlog=backlog + epics,
                     kids={e["identifier"]: kids for e in epics})


def test_the_board_with_no_backlog_epic_stays_at_the_budget():
    fake = _run_closing_sweep(_board_with_backlog_epics(0))
    assert fake.requests <= SWEEP_REQUEST_BUDGET, fake.queries
    assert fake.epic_record_reads == 0


def test_backlog_epics_cost_one_record_page_and_the_same_page_for_eight():
    """Two Backlog epics of this repo: one cards page and one lane-history
    request for both, and one children request each, more than the same board
    with none — and eight cost the same one page and one history request,
    and their eight children reads (DRE-9554)."""
    none = _run_closing_sweep(_board_with_backlog_epics(0)).requests
    two = _run_closing_sweep(_board_with_backlog_epics(2))
    eight = _run_closing_sweep(_board_with_backlog_epics(reconcile.EPIC_RECORD_PAGE))
    for fake, count in ((two, 2), (eight, reconcile.EPIC_RECORD_PAGE)):
        assert fake.epic_record_reads == 1, fake.queries
        assert fake.epic_history_reads == 1, fake.queries
        assert fake.epic_children_reads == count, fake.queries
        assert fake.requests == none + 2 + count, (none, count, fake.requests)


def test_a_full_sweep_reads_backlog_exactly_once_with_backlog_epics():
    """The close is made off the promotion phase's own Backlog read, never a
    second read of the lane."""
    fake = _run_closing_sweep(_board_with_backlog_epics(2))
    assert fake.backlog_reads == 1, fake.queries


def test_another_repos_backlog_epic_costs_nothing():
    active, backlog = _fixed_board()
    theirs = _epic("DRE-8850", labels=("repo:atlas",))
    none = _run_closing_sweep(EpicBoard(active=active, backlog=backlog)).requests
    fake = _run_closing_sweep(EpicBoard(active=active, backlog=backlog + [theirs],
                                        kids={"DRE-8850": ("Done",)}))
    assert fake.epic_record_reads == 0
    assert fake.requests == none


# --------------------------------------------------------------------------
# 8: a held repo's pass (DRE-7755)
# --------------------------------------------------------------------------
# A repo held at max_wip 0 is idle, so the board read and promotion are
# skipped, and the held repo's pass runs after the idle check: ONE read when no
# epic of this repo is In Progress (the board of its In Progress and Queued
# cards), TWO when one is (the epic's lane moves, DRE-9554), each plus a
# whole-thread read per partial window. The cost is stated and accepted
# on DRE-7754. A cap above 0 that is idle pays nothing for either pass.
def _run_held_sweep(fake, monkeypatch, *, hold_pass=None) -> FakeLinear:
    """A full pass as the live sweep runs it at a cap of 0: the stub's "0"
    handed in as `MAX_WIP`. `hold_pass` stands in for the module's pass."""
    monkeypatch.setenv("MAX_WIP", "0")
    monkeypatch.delenv("GITHUB_WORKSPACE", raising=False)
    monkeypatch.delenv("BUREAU_MAX_WIP", raising=False)
    with contextlib.ExitStack() as stack:
        for m in _sweep_mocks():
            stack.enter_context(m)
        stack.enter_context(mock.patch.object(reconcile, "MAX_WIP", 0))
        if hold_pass is not None:
            stack.enter_context(mock.patch.object(
                reconcile.repo_held_epics, "hold_pass", hold_pass))
        stack.enter_context(_linear(fake))
        reconcile.main()
    return fake


def _held_epic_board(with_epic: bool) -> FakeLinear:
    active, backlog = _fixed_board()
    if with_epic:
        epic = _epic("DRE-8900", state="In Progress")
        epic["history"] = {"nodes": [{"createdAt": _iso(6000.0),
                                      "toState": {"name": "In Progress"}}]}
        kid = _card("DRE-8901", state="Queued")
        kid["parent"] = {"id": epic["id"], "identifier": epic["identifier"]}
        active += [epic, kid]
    return FakeLinear(active=active, backlog=backlog)


@pytest.mark.parametrize("with_epic, gained", [(False, 1), (True, 2)],
                         ids=["no-epic-in-progress", "one-epic-in-progress"])
def test_a_held_pass_gains_one_read_or_two(monkeypatch, with_epic, gained):
    before = _run_held_sweep(_held_epic_board(with_epic), monkeypatch,
                             hold_pass=lambda *a, **k: []).requests
    held = _run_held_sweep(_held_epic_board(with_epic), monkeypatch)
    # Through the read door's copies off the door (DRE-9554): the board of
    # this repo's In Progress and Queued cards, then the epic's lane moves.
    hold_lanes = tuple(reconcile.repo_held_epics._EPIC_LANES
                       + reconcile.repo_held_epics._QUEUE_LANES)
    boards = [v for v in held.board_variables if tuple(v["states"]) == hold_lanes]
    histories = [q for q in held.queries if "history(first:" in q and "$numbers" in q]
    assert len(boards) + len(histories) == gained, held.queries
    assert held.requests == before + gained, (before, held.requests)
