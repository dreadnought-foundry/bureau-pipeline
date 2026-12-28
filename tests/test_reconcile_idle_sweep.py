"""An idle sweep costs almost nothing (the CEO, 2026-10-02 ~18:00 PT).

"The Agent Bureau demo is our sandbox so it should always run there." The demo
repo's sweep runs every fifteen minutes whether or not anything is happening,
so a pass with nothing to do must cost next to nothing. ONE cheap check
decides, before the board is read:

  * the WIP cap is 0 → idle, no request at all (the held repo's pass that
    runs after the check spends its own, DRE-7755);
  * no card of this repo is in motion (In Progress / In Review / Hand-work)
    and none waits in Backlog → idle, decided by ONE read of those lanes
    (the read door's Linear copy, `door_reads.linear_board`, since DRE-9308)
    — or none, when the read door answers it;
  * otherwise → the pass runs exactly as before.

Idle skips promotion and this repo's work-lane phases and says so in ONE
line. The FLEET-WIDE phases still run — the Urgent fast path, the Planning
stall watchdog and the frozen-holds repair act on every repo's cards, and
with most sweeps paused an idle repo may be the only one running them (the
coordinator's decision, 2026-10-02 ~19:10 PT). So an idle pass costs the
check plus their read: the one board read, two requests. It was three until
DRE-8622 deleted the planner line's drain and its Green Light read with the
cap. The same `sweep-spend:` accounting applies.

The repo here is demo-shaped: `agent-bureau-demo`, on a team board busy with
OTHER repos' cards — which must not make the demo's pass pay for them.
Every real `subprocess.run` is refused, so nothing here reaches GitHub; the
Linear fake refuses any query but the ones named, so a phase that slips past
the idle skip fails the test by name.
"""
from __future__ import annotations

import contextlib
import os
import sys
from pathlib import Path
from unittest import mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/agent-bureau-demo")
os.environ.setdefault("REPO_SLUG", "agent-bureau-demo")

import bureau_read  # noqa: E402
import door_reads  # noqa: E402
import linear_ops  # noqa: E402
import reconcile  # noqa: E402
import validate_card  # noqa: E402
from bureau_read_fakes import FakeDoor, FakeIssuer, card, door_env  # noqa: E402

DEMO = "agent-bureau-demo"

#: The backstops that read GitHub. Stood down: this file is about Linear's
#: cost, and none of them reads the board before GitHub answers them.
GITHUB_BACKSTOPS = (
    "unstick_conflicts", "refresh_stale_merge_refs", "retrigger_dead_heads",
    "flag_no_checks_prs", "flag_unowned_prs", "name_unmovable_proof_records", "look_at_unread_cards",
    "flag_unlanded_work",
    "flag_stranded_fixes", "report_dead_fix_runs", "fix_approved_but_red",
    "retry_dead_fix_runs",
    "redispatch_standing_verdicts", "rerun_runner_lost_ci", "resync_desynced_heads", "restart_answered_blockers",
    "review_dependabot_prs", "recover_crashed_reviews", "check_dependabot_capacity",
    "report_fix_concurrency", "report_evicted_fix_runs",
)


#: The idle check's lanes: off the door it is one read of them, through the
#: read door's Linear copy (DRE-9308).
IDLE = tuple(reconcile.IDLE_LANES)
#: How many cards one page of a paged board read carries, as Linear's does.
PAGE = 100


class TeamBoard:
    """Linear for the whole team: other repos busy, the demo as configured.
    Answers a board read by its lanes, a page of `PAGE` at a time, the way
    Linear filters and pages."""

    def __init__(self, *cards):
        self.cards = list(cards)
        self.queries: list[str] = []
        self.lanes: list[tuple | None] = []

    @property
    def requests(self) -> int:
        return len(self.queries)

    def gql(self, query, variables=None):
        self.queries.append(query)
        v = variables or {}
        self.lanes.append(tuple(v["states"]) if "states" in v else None)
        q = " ".join(query.split())
        if "state: {name: {in: $states}}" in q:
            nodes = [c for c in self.cards if c["state"]["name"] in v["states"]]
            start = int(v.get("after") or 0)
            more = len(nodes) > start + PAGE
            return {"issues": {"nodes": nodes[start:start + PAGE],
                               "pageInfo": {"hasNextPage": more,
                                            "endCursor": str(start + PAGE) if more else None}}}
        if reconcile.QUEUE_STATE_FILTER in q:
            nodes = [c for c in self.cards if c["state"]["name"] == "Backlog"]
            return {"issues": {"nodes": nodes, "pageInfo": {"hasNextPage": False}}}
        if "title: {startsWith: $prefix}" in q:
            # The outage alarm's open-card lookup under `BUREAU_READ=on`
            # (DRE-6576): the door's board does not hold its lane.
            nodes = [c for c in self.cards
                     if c.get("title", "").startswith(v["prefix"])]
            return {"issues": {"nodes": nodes}}
        raise AssertionError(f"a Linear read on an idle pass: {q[:160]}")


def _busy_elsewhere():
    return [card(f"DRE-{n}", lane, labels=("repo:portico",))
            for n, lane in ((1, "Todo"), (2, "In Progress"), (3, "In Review"),
                            (4, "Backlog"), (5, "Planning"), (6, "Intake"))]


@pytest.fixture(autouse=True)
def _demo(monkeypatch):
    for name in ("BUREAU_READ", "BUREAU_READ_URL", "MERGED_CARD",
                 "ACTIONS_ID_TOKEN_REQUEST_URL", "ACTIONS_ID_TOKEN_REQUEST_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(reconcile, "REPO_SLUG", DEMO)
    monkeypatch.setattr(reconcile, "MAX_WIP", 3)
    # The default branch is module state cached per sweep; pin it so this file
    # does not depend on an earlier file in the same process having warmed it.
    monkeypatch.setattr(reconcile, "_default_branch", "main")
    monkeypatch.setattr(validate_card, "VALID_SLUGS", {DEMO, "portico"})
    for ledger in (reconcile._write_failures, reconcile._read_failures,
                   reconcile._stale_defects):
        ledger.clear()
    bureau_read.reset_for_tests()
    yield
    bureau_read.reset_for_tests()


def _refuse_subprocess(*a, **k):
    raise AssertionError(f"a real subprocess on an idle pass: {a[0] if a else k}")


def _pass(board: TeamBoard, *, stub=()):
    with contextlib.ExitStack() as stack:
        for name in GITHUB_BACKSTOPS + tuple(stub):
            stack.enter_context(mock.patch.object(reconcile, name))
        stack.enter_context(mock.patch.object(reconcile.subprocess, "run", _refuse_subprocess))
        # The GitHub listings the PR-side backstops read first: empty, so they
        # run for real and find no pull request to act on.
        stack.enter_context(mock.patch.object(reconcile, "_dependabot_pr_listing",
                                              return_value=[]))
        stack.enter_context(mock.patch.object(reconcile, "_dependabot_takeover_listing",
                                              return_value=[]))
        stack.enter_context(mock.patch.object(reconcile, "_open_pr_listing", return_value=[]))
        # And the build-run listing the no-run watchdog asks before it stamps
        # (DRE-5743): empty, so a strand of this repo's is still stamped.
        stack.enter_context(mock.patch.object(reconcile, "_build_runs_in_flight",
                                              return_value=[]))
        stack.enter_context(mock.patch.object(linear_ops, "gql", side_effect=board.gql))
        stack.enter_context(mock.patch.object(linear_ops, "requests_made",
                                              lambda: board.requests))
        for write in ("cmd_comment", "cmd_advance", "cmd_state", "add_label", "remove_label"):
            stack.enter_context(mock.patch.object(linear_ops, write))
        reconcile.main()


def _lines(capsys, prefix):
    return [ln for ln in capsys.readouterr().out.splitlines() if ln.startswith(prefix)]


def test_an_idle_demo_pass_spends_two_requests_and_says_so_once(capsys):
    board = TeamBoard(*_busy_elsewhere())
    _pass(board)
    assert board.lanes[0] == IDLE
    assert board.requests == 2  # the check and the one board read
    assert tuple(reconcile.QUEUE_LANES) not in board.lanes  # no promotion read
    out = capsys.readouterr().out
    idle = [ln for ln in out.splitlines() if ln.startswith("idle:")]
    assert len(idle) == 1 and DEMO in idle[0]
    assert "the fleet-wide Planning and Intake phases still run" in idle[0]
    assert "sweep-spend: sweep_idle 1 request(s)" in out
    assert "sweep-spend: total 2 request(s) over 2 phase(s)" in out
    assert "promotion:" not in out
    assert "urgent-fast-path:" in out


def test_an_idle_pass_runs_the_fleet_phases_and_skips_the_repo_ones():
    board = TeamBoard(*_busy_elsewhere())
    # The re-review watcher runs on an idle pass too (the PR #687 critic's
    # item 3): the stall watchdog, which is fleet-wide and runs, leaves this
    # repo's Planning epics with children to it (`_with_the_critics`).
    fleet = ("flag_stranded", "advance_urgent_intake", "repair_frozen_planning_holds",
             "rereview_watch_scope")
    repo_scoped = ("promote_ready", "move_hand_built_to_review", "report_break_glass")
    with contextlib.ExitStack() as stack:
        spies = {name: stack.enter_context(mock.patch.object(
            reconcile, name, wraps=getattr(reconcile, name))) for name in fleet}
        skipped = {name: stack.enter_context(mock.patch.object(
            reconcile, name, side_effect=AssertionError(name))) for name in repo_scoped}
        _pass(board)
    for name, spy in spies.items():
        assert spy.call_count == 1, name
    for name, never in skipped.items():
        assert never.call_count == 0, name


def test_a_demo_card_in_motion_runs_the_pass_as_before(capsys):
    board = TeamBoard(*_busy_elsewhere(),
                      card("DRE-90", "In Progress", labels=(f"repo:{DEMO}",)))
    stubs = ("recover_limit_deaths", "card_dependabot_prs", "file_dependabot_takeovers", "settle_dependabot_takeovers", "report_fleet_reviewer_outage",
             "settle_repair_cards", "flag_stranded", "report_intake_depth",
             "advance_urgent_intake", "repair_frozen_planning_holds",
             "move_hand_built_to_review", "carry_epics_out_of_todo",
             "report_break_glass", "report_epic_growth", "pr_for", "agent_run_alive",
             "redeliver_rescued_work", "build_run_refusal", "redispatch")
    with mock.patch.object(reconcile, "rereview_watch_scope",
                           return_value=(set(), lambda e: None)):
        _pass(board, stub=stubs)
    out = capsys.readouterr().out
    assert not [ln for ln in out.splitlines() if ln.startswith("idle:")]
    assert board.lanes[0] == IDLE
    assert tuple(reconcile.BOARD_READ_LANES) in board.lanes  # the board read happened
    assert "promotion: WIP cap 3" in out


def _busy(board) -> bool:
    """True when the idle check says this pass has work."""
    with mock.patch.object(linear_ops, "gql", side_effect=board.gql):
        return reconcile.sweep_idle() is None


def test_a_demo_card_waiting_in_backlog_is_not_idle():
    board = TeamBoard(*_busy_elsewhere(), card("DRE-91", "Backlog", labels=(f"repo:{DEMO}",)))
    assert _busy(board)
    assert board.lanes == [IDLE]


def test_a_demo_card_in_planning_does_not_make_the_pass_busy():
    """Planning is not motion: the planner moves it, and the board phases that
    watch Planning are fleet-wide — every other repo's sweep runs them."""
    board = TeamBoard(*_busy_elsewhere(), card("DRE-92", "Planning", labels=(f"repo:{DEMO}",)))
    assert not _busy(board)


def test_a_wip_cap_of_zero_is_idle_and_the_check_asks_nothing(monkeypatch, capsys):
    """The check itself asks nothing at a cap of 0. The held repo's pass runs
    after it (DRE-7755) and costs one read when no epic of this repo is In
    Progress — DRE-90 is a one-off, not an epic — so the pass is the fleet
    phases' board read plus that one: 1 -> 2. The cap comes
    in as the live sweep hands it in, the stub's literal as `MAX_WIP`."""
    monkeypatch.setattr(reconcile, "MAX_WIP", 0)
    monkeypatch.setenv("MAX_WIP", "0")
    monkeypatch.delenv("GITHUB_WORKSPACE", raising=False)
    monkeypatch.delenv("BUREAU_MAX_WIP", raising=False)
    board = TeamBoard(*_busy_elsewhere(),
                      card("DRE-90", "In Progress", labels=(f"repo:{DEMO}",)))
    _pass(board)
    assert IDLE not in board.lanes
    assert board.requests == 2  # the fleet phases' read, and hold_pass's one
    out = capsys.readouterr().out
    assert "idle: agent-bureau-demo — the WIP cap is 0" in out
    assert "sweep-spend: sweep_idle" not in out
    assert "sweep-spend: post_repo_held_notice 1 request(s)" in out
    assert f"repo-held: no approved epic of {DEMO} is In Progress; nothing written" in out
    assert "sweep-spend: total 2 request(s)" in out
    assert "promotion:" not in out


def test_an_idle_pass_at_a_cap_above_zero_spends_nothing_on_the_lift(capsys):
    """An idle pass has no Queued card of this repo waiting, so none held for
    the cap to lift (DRE-7755): `lift_pass` is not called and the pass costs
    what it did, two requests."""
    board = TeamBoard(*_busy_elsewhere())
    with mock.patch.object(reconcile.repo_held_epics, "lift_pass") as lift:
        _pass(board)
    assert lift.call_count == 0
    assert board.requests == 2
    assert "sweep-spend: lift_wip_cap_holds" not in capsys.readouterr().out


def test_a_busy_pass_at_a_cap_above_zero_asks_the_lift_once(capsys):
    """A pass that is not idle reads this repo's held Queued cards once,
    straight after the idle check and before the board read (DRE-7755)."""
    board = TeamBoard(*_busy_elsewhere(),
                      card("DRE-90", "In Progress", labels=(f"repo:{DEMO}",)))
    stubs = ("recover_limit_deaths", "card_dependabot_prs", "file_dependabot_takeovers", "settle_dependabot_takeovers", "report_fleet_reviewer_outage",
             "settle_repair_cards", "flag_stranded", "report_intake_depth",
             "advance_urgent_intake", "repair_frozen_planning_holds",
             "move_hand_built_to_review", "carry_epics_out_of_todo",
             "report_break_glass", "report_epic_growth", "pr_for", "agent_run_alive",
             "redeliver_rescued_work", "build_run_refusal", "redispatch")
    with mock.patch.object(reconcile, "rereview_watch_scope",
                           return_value=(set(), lambda e: None)):
        _pass(board, stub=stubs)
    assert board.lanes[0] == IDLE
    # The lift's one read (DRE-9554): this repo's Queued cards through the
    # read door's board copy in mode `off`, at the comment window and with no
    # relations — the backlog read of the same lanes asks for relations.
    lift = door_reads._BOARD_QUERY % door_reads._card_selection(
        linear_ops.COMMENT_WINDOW, False)
    assert board.queries[1] == lift and board.lanes[1] == tuple(reconcile.QUEUE_LANES)
    assert "sweep-spend: lift_wip_cap_holds 1 request(s)" in capsys.readouterr().out


def test_an_unreadable_check_runs_the_full_pass():
    def broken(query, variables=None):
        raise linear_ops.LinearError("linear error from x: 502")
    with mock.patch.object(linear_ops, "gql", side_effect=broken):
        assert reconcile.sweep_idle() is None


def test_with_the_door_on_the_idle_check_costs_no_linear_request(monkeypatch, capsys):
    board = TeamBoard(*_busy_elsewhere())
    with FakeIssuer() as issuer, FakeDoor({}, repository=f"dreadnought-foundry/{DEMO}") as door:
        for key, value in door_env(door_url=door.url, issuer=issuer,
                                   repository=f"dreadnought-foundry/{DEMO}").items():
            monkeypatch.setenv(key, value)
        door.decline_fleet("lane-not-held")
        _pass(board)
        lanes = door.asked("/board")[0]["query"]["lanes"]
    assert lanes == ",".join(reconcile.DOOR_WORK_LANES + reconcile.QUEUE_LANES)
    # The check asked the door, not Linear. Linear answered only the fleet
    # phases' reads: the lanes this door declines at `scope=fleet` — it serves
    # the fleet to no repo while the console's PIPELINE_READ_UNROUTED is off
    # (DRE-5848) — Planning and Intake, and the NO-ROUTE watchdog's start
    # lanes, which the door cannot serve for cards no repo owns (the PR #687
    # critic's item 2). The outage alarm's
    # open-card lookup (DRE-6576) is gone: the outage is a console alert since
    # DRE-7455, so there is no card to look up.
    assert IDLE not in board.lanes
    assert board.requests == 2
    assert "idle: agent-bureau-demo — no card of this repo is in motion" in capsys.readouterr().out


def test_with_the_door_on_a_held_backlog_card_is_not_waiting(monkeypatch):
    held = card("DRE-93", "Backlog", labels=(f"repo:{DEMO}", "needs-human"))
    with FakeIssuer() as issuer, FakeDoor({"DRE-93": held},
                                          repository=f"dreadnought-foundry/{DEMO}") as door:
        for key, value in door_env(door_url=door.url, issuer=issuer,
                                   repository=f"dreadnought-foundry/{DEMO}").items():
            monkeypatch.setenv(key, value)
        assert reconcile.sweep_idle() is not None


def test_with_the_door_on_a_card_held_for_the_cap_is_waiting(monkeypatch):
    """A Queued card held `wip-cap-held` is about to be lifted at a cap above
    0, so it waits on this pass (DRE-7755). Any other hold is still skipped."""
    stamp = reconcile.hold.stamp_line("wip-cap-held", None, "scripts/repo_held_epics.py")
    held = card("DRE-93", "Queued", labels=(f"repo:{DEMO}", "needs-human"),
                comments=(stamp,))
    with FakeIssuer() as issuer, FakeDoor({"DRE-93": held},
                                          repository=f"dreadnought-foundry/{DEMO}") as door:
        for key, value in door_env(door_url=door.url, issuer=issuer,
                                   repository=f"dreadnought-foundry/{DEMO}").items():
            monkeypatch.setenv(key, value)
        assert reconcile.sweep_idle() is None


def test_an_idle_pass_still_files_the_card_a_new_dependabot_pr_needs(monkeypatch):
    """An open pull request is work whatever the board says: the PR-side
    backstops still run on an idle pass, and filing a card reads no board."""
    board = TeamBoard(*_busy_elsewhere())
    pr = {"number": 7, "url": "https://github.com/x/pull/7", "title": "Bump x",
          "body": "", "state": "OPEN", "headRefName": "dependabot/pip/x",
          "author": {"login": "app/dependabot", "is_bot": True}}
    monkeypatch.setattr(reconcile, "is_dependabot_pr", lambda p: True)
    created = []
    with mock.patch.object(linear_ops, "find_by_pr_url", return_value=None), \
            mock.patch.object(linear_ops, "create_card",
                              side_effect=lambda *a, **k: created.append(a) or
                              {"identifier": "DRE-99"}), \
            mock.patch.object(reconcile, "_stamp_dependabot_pr"), \
            mock.patch.object(linear_ops, "gql", side_effect=board.gql), \
            mock.patch.object(reconcile, "_dependabot_pr_listing", return_value=[pr]):
        reconcile.reset_sweep_cards()
        reconcile._idle_pass.append("no card in motion")
        reconcile.card_dependabot_prs()
    assert len(created) == 1
    assert board.queries == []  # no board read


def test_the_idle_check_is_one_read_of_the_idle_lanes_through_the_copy(monkeypatch):
    """Off the door, one read of the idle lanes through the read door's Linear
    copy (DRE-9308), the whole team's, read to the end. The label match is
    case-insensitive and owner-blind, as routing's is (`card_repo`): the
    sweep keeps the cards whose repo is exactly this one."""
    asked = []

    def board(lanes, **kw):
        asked.append((tuple(lanes), kw))
        return []
    monkeypatch.setattr(reconcile.door_reads, "linear_board", board)
    assert reconcile.sweep_idle() is not None
    # One comment a card: the check reads labels alone, and fifty per card
    # of the whole team would be paid for and thrown away.
    assert asked == [(IDLE, {"comments": 1, "lops": reconcile.linear_ops})]
    # Hand-work counts as in motion (DRE-5322): a person's card there is owed
    # the move to review and the idle alarm, which an idle pass skips.
    # Todo left it when it began retiring (DRE-7129): the drain and the epic
    # carry that empty it are fleet-wide and run on an idle pass too.
    assert reconcile.IDLE_LANES == ("In Progress", "In Review", "Hand-work",
                                   *reconcile.QUEUE_LANES)


# ── The label match is routing's, not an exact string (PR #687 critic, item 1) ──
# Routing (`card_repo`, `validate_card._repo_label_slugs`) lowercases the label
# and drops an owner, so `repo:dreadnought-foundry/agent-bureau-demo` and
# `repo:Agent-Bureau-Demo` both route here. An exact `eq` on `repo:<slug>` read
# such a repo as idle and skipped its promotion — the confident empty.


def test_an_owner_qualified_repo_label_is_not_idle():
    board = TeamBoard(*_busy_elsewhere(),
                      card("DRE-94", "In Progress",
                           labels=(f"repo:dreadnought-foundry/{DEMO}",)))
    assert _busy(board)


def test_a_capitalized_repo_label_waiting_in_backlog_is_not_idle():
    board = TeamBoard(*_busy_elsewhere(),
                      card("DRE-95", "Backlog", labels=("repo:Agent-Bureau-Demo",)))
    assert _busy(board)


def test_a_longer_slug_that_contains_this_one_is_another_repos_work(monkeypatch):
    """`agent-bureau` is a substring of `agent-bureau-demo`: the needle finds
    the demo's card, and the sweep's own repo test turns it away."""
    monkeypatch.setattr(reconcile, "REPO_SLUG", "agent-bureau")
    board = TeamBoard(*_busy_elsewhere(),
                      card("DRE-96", "In Progress", labels=(f"repo:{DEMO}",)))
    assert not _busy(board)


@pytest.mark.parametrize("ours, busy", [(False, False), (True, True)])
def test_a_full_page_of_near_misses_is_read_on_to_the_end(monkeypatch, ours, busy):
    """Every card on the first page is another repo's, and Linear says there
    is more: the copy reads on to the end (DRE-9308), so this repo's card on
    the next page is found, and a board with none of them is idle, not
    unknown."""
    monkeypatch.setattr(reconcile, "REPO_SLUG", "agent-bureau")
    cards = [card(f"DRE-{200 + n}", "In Progress", labels=(f"repo:{DEMO}",))
             for n in range(PAGE + 1)]
    if ours:
        cards.append(card("DRE-400", "Backlog", labels=("repo:agent-bureau",)))
    board = TeamBoard(*cards)
    assert _busy(board) is busy
    assert board.lanes == [IDLE, IDLE]  # two pages of one read


def test_an_idle_pass_still_hands_the_watcher_this_repos_planning_epic():
    """The PR #687 critic's item 3. A Planning epic with children is the stall
    watchdog's to SKIP (`_with_the_critics`) and the re-review watcher's to
    watch. The watchdog is fleet-wide and runs on an idle pass, so the watcher
    must run too, or that epic is watched by nobody."""
    epic = card("DRE-97", "Planning", labels=(f"repo:{DEMO}",), children=True)
    board = TeamBoard(*_busy_elsewhere(), epic)
    with mock.patch.object(reconcile.rereview_watch, "report") as report:
        _pass(board)
    assert report.call_count == 1
    watched = report.call_args[0][0]
    assert "DRE-97" in watched
