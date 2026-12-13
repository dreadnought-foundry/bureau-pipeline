"""RED-first tests: the sweep restarts an epic's dead plan run within one pass
(DRE-9492, epic DRE-9481).

THE BUG: on 2026-12-01 epic DRE-9339 stood in Planning with its plan run
(agent-bureau `Agent Plan` run 46696542091) dead, and the reconcile sweep
passed at 9:21 and 9:35 AM PT printing nothing about it.
`clock_planning_epics` reads an epic's newest plan run only after its
children's wait receipt has stood `promotion_stall.STALL_MINUTES`, only for an
epic with children in Queued, and then raises an alarm and restarts nothing.

FIX UNDER TEST: `reconcile.restart_dead_plan_runs`, a full-sweep backstop run
right after `recover_limit_deaths`. It reads every card in Planning off the
pass's board read, keeps the epics and the cards no classifier has shaped
yet, and restarts a dead or absent plan run ONCE — re-running a dead run's
failed jobs, or dispatching a fresh plan run — under the
`🔁 plan-run-restarted:` receipt `scripts/plan_restart.py` writes. A card it
restarts goes on `reconcile._plan_restarted`, which the Planning stall
watchdog reads so it does not park the card it just restarted on the same
pass.

Run: cd bureau-pipeline && python3 -m pytest tests/test_restart_dead_plan_runs.py -v
"""
from __future__ import annotations

import ast
import json
import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/agent-bureau")
os.environ.setdefault("REPO_SLUG", "agent-bureau")
os.environ.setdefault("GH_TOKEN", "x")

import dead_run  # noqa: E402
import dedupe_dispatch  # noqa: E402
import limit_recovery  # noqa: E402
import plan_restart  # noqa: E402
import plan_run  # noqa: E402
import promotion_stall  # noqa: E402
import reconcile  # noqa: E402
import review_rerun  # noqa: E402
import routing_verdict  # noqa: E402
import validate_card  # noqa: E402

SLUG = "agent-bureau"
REPO = "dreadnought-foundry/agent-bureau"
EPIC = "DRE-9339"
RUN = "46696542091"
PREFIX = "plan-restart: "


@pytest.fixture(autouse=True)
def _pin_repo(monkeypatch):
    monkeypatch.setattr(reconcile, "REPO_SLUG", SLUG)
    monkeypatch.setattr(reconcile, "REPO", REPO)
    monkeypatch.setattr(validate_card, "VALID_SLUGS", {SLUG, "atlas", "bureau-pipeline"})
    monkeypatch.setattr(reconcile, "PLAN_RESTART_MINUTES", 15, raising=False)
    reconcile.reset_sweep_cards()
    reconcile._write_failures.clear()
    reconcile._read_failures.clear()
    reconcile._ledger_unread.clear()
    reconcile._degraded.clear()
    yield
    reconcile.reset_sweep_cards()
    reconcile._write_failures.clear()
    reconcile._read_failures.clear()
    reconcile._ledger_unread.clear()
    reconcile._degraded.clear()


def _iso(when: datetime) -> str:
    return when.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _ago(minutes: float) -> datetime:
    return datetime.now(UTC) - timedelta(minutes=minutes)


def card(ident=EPIC, *comments, title=None, labels=(f"repo:{SLUG}",), children=1,
         minutes_stale=20, lane="Planning"):
    """A Planning card as the board read returns it. `comments` are bodies,
    or `(body, createdAt)` pairs, oldest→newest; the window is stored NEWEST
    FIRST, the order Linear answers in (DRE-3250)."""
    nodes = []
    for entry in comments:
        body, at = entry if isinstance(entry, tuple) else (entry, _ago(30))
        nodes.append({"body": body, "createdAt": _iso(at)})
    return {
        "id": f"id-{ident}",
        "identifier": ident,
        "title": title if title is not None else f"[EPIC] {ident} plan the thing",
        "description": "work",
        "createdAt": _iso(_ago(600)),
        "updatedAt": _iso(_ago(minutes_stale)),
        "state": {"name": lane},
        "labels": {"nodes": [{"name": name} for name in labels]},
        "children": {"nodes": [{"id": f"child-{i}"} for i in range(children)]},
        "parent": None,
        "comments": {"nodes": list(reversed(nodes))},
    }


def new_card(ident="DRE-9481", *comments, **kw):
    """The production shape of a new card: no `[EPIC]` title, no children, no
    planning-shape stamp — epic-ness is not yet known — and no `repo:` label,
    because assigning one is what Planning does."""
    kw.setdefault("title", f"{ident} bureau-pipeline: a newly filed card")
    kw.setdefault("children", 0)
    kw.setdefault("labels", ())
    return card(ident, *comments, **kw)


def mine(ident, *comments, **kw):
    """A new card that does carry this repo's label."""
    return new_card(ident, *comments, labels=(f"repo:{SLUG}",), **kw)


def plan(run_id=RUN, status="completed", conclusion="failure", ended=20):
    return promotion_stall.PlanRun(run_id, status, conclusion,
                                   None if ended is None else _iso(_ago(ended)))


def one_off_stamp() -> str:
    return "🧩 planning-shape: **one-off** — a single piece of work"


def parked_verdict() -> str:
    return "🧭 routing-verdict: **PARKED** — not to be built"


def receipt(ident=EPIC, run_id=RUN, by=plan_restart.BY_SWEEP,
            cause=plan_restart.CAUSE_DEAD_RUN) -> str:
    return plan_restart.receipt(ident, run_id, by=by, cause=cause)


def claude_marker(reset: datetime, run_id: str = "33912345678") -> str:
    return dead_run.LimitDeath(kind="claude", stage="plan", reset=reset,
                               run_id=run_id, reset_assumed=True).marker()


class Pass:
    """One `restart_dead_plan_runs()` over a stubbed board: the Planning
    cards, each one's newest plan run (a PlanRun, None, or an exception to
    raise), when each entered Planning, and the Queued cards. Records every
    rerun, dispatch and comment."""

    def __init__(self, cards, runs=None, entered=None, *,
                 rerun_error=None, fire_result=(True, ""), run_view=None, lanes_now=None):
        self.cards = list(cards)
        self.runs = dict(runs or {})
        self.entered = dict(entered or {})
        self.rerun_error = rerun_error
        self.fire_result = fire_result
        self.run_view = run_view
        self.lanes_now = dict(lanes_now or {})
        self.reruns: list[tuple] = []
        self.fired: list[tuple] = []
        self.posted: list[tuple[str, str]] = []
        self.run_reads: list[str] = []
        self.history_reads: list[str] = []
        self.queue_reads: list[tuple] = []

    # -- stubs ------------------------------------------------------------
    def active_cards(self, states=reconcile.SWEEP_STATES):
        return [c for c in self.cards if c["state"]["name"] in states]

    def newest_plan_run(self, ident):
        self.run_reads.append(ident)
        found = self.runs.get(ident)
        if isinstance(found, Exception):
            raise found
        return found

    def lane_history(self, ident, *a, **kw):
        self.history_reads.append(ident)
        minutes = self.entered.get(ident, 20)
        return [{"createdAt": _iso(_ago(minutes)), "toState": {"name": "Planning"}},
                {"createdAt": _iso(_ago(minutes + 60)), "toState": {"name": "Intake"}}]

    def comment_records(self, ident, *a, **kw):
        for c in self.cards:
            if c["identifier"] == ident:
                return [{"body": n.get("body") or "", "created_at": n.get("createdAt")}
                        for n in reversed(c["comments"]["nodes"])]
        return []

    def gh_dispatch(self, *args):
        self.reruns.append(args)
        if self.rerun_error is not None:
            raise self.rerun_error

    def fire(self, card, repo, **kw):
        self.fired.append((card, repo, kw))
        return self.fire_result

    def linear_cards(self, ids, **kw):
        return [{**c, "state": {"name": self.lanes_now[c["identifier"]]}}
                if c["identifier"] in self.lanes_now else c
                for c in self.cards if c["identifier"] in ids]

    def backlog_children(self, *a, **kw):
        self.queue_reads.append((a, kw))
        return []

    def count_comments(self, ident, needle, **kw):
        bodies = [b for i, b in self.posted if i == ident]
        for c in self.cards:
            if c["identifier"] == ident:
                bodies += [n.get("body") or "" for n in c["comments"]["nodes"]]
        return sum(needle in b for b in bodies)

    def cmd_comment(self, ident, body):
        self.posted.append((ident, body))

    def plan_actions_json(self, args):
        if self.run_view is None:
            raise reconcile.PlanRunsUnreadable("no run view stubbed")
        return self.run_view

    def patches(self):
        return [
            patch.object(reconcile, "active_cards", side_effect=self.active_cards),
            patch.object(reconcile, "newest_plan_run", side_effect=self.newest_plan_run),
            patch.object(reconcile, "gh_dispatch", side_effect=self.gh_dispatch),
            patch.object(reconcile, "backlog_children", side_effect=self.backlog_children),
            patch.object(reconcile, "_plan_actions_json", side_effect=self.plan_actions_json),
            patch.object(reconcile.plan_run, "fire", side_effect=self.fire),
            patch.object(reconcile.door_reads, "linear_cards", side_effect=self.linear_cards),
            patch.object(reconcile.linear_ops, "lane_history", side_effect=self.lane_history),
            patch.object(reconcile.linear_ops, "comment_records",
                         side_effect=self.comment_records),
            patch.object(reconcile.linear_ops, "count_comments",
                         side_effect=self.count_comments),
            patch.object(reconcile.linear_ops, "cmd_comment", side_effect=self.cmd_comment),
            patch.object(reconcile.linear_ops, "cmd_state"),
            patch.object(reconcile.linear_ops, "add_label"),
        ]

    def run(self):
        ps = self.patches()
        for p in ps:
            p.start()
        try:
            reconcile.restart_dead_plan_runs()
        finally:
            for p in reversed(ps):
                p.stop()
        return self

    # -- reading what happened -------------------------------------------
    def receipts(self, ident=None):
        return [b for i, b in self.posted
                if (ident is None or i == ident) and plan_restart.parse(b)]

    def rerun_calls(self):
        return [a for a in self.reruns if a[:2] == ("run", "rerun")]


def _lines(out: str) -> list[str]:
    return [line for line in out.splitlines() if line.startswith(PREFIX)]


def _line_for(out: str, ident: str) -> str:
    found = [line for line in _lines(out) if ident in line]
    assert found, f"no `plan-restart:` line names {ident}: {out!r}"
    return "\n".join(found)


def _assert_left_alone(p: Pass, ident: str = EPIC):
    assert p.rerun_calls() == [], p.reruns
    assert p.fired == [], p.fired
    assert p.receipts() == [], p.posted
    assert ident not in reconcile._plan_restarted


# --------------------------------------------------------------------------
# the restart itself
# --------------------------------------------------------------------------
def test_a_dead_epic_run_is_rerun_once_with_one_receipt(capsys):
    """THE CARD THIS FIX EXISTS FOR. An epic of this repo in Planning, entered
    20 minutes ago, whose newest plan run failed 20 minutes ago. RED on
    `main`: the pass prints nothing about it and restarts nothing."""
    p = Pass([card()], runs={EPIC: plan()}).run()
    assert p.rerun_calls() == [("run", "rerun", RUN, "--failed", "--repo", REPO)]
    receipts = p.receipts(EPIC)
    assert len(receipts) == 1, p.posted
    assert receipts[0].split("\n", 1)[0] == (
        f"🔁 plan-run-restarted: {EPIC} [run {RUN}] by=sweep cause=dead-plan-run")
    line = _line_for(capsys.readouterr().out, EPIC)
    assert RUN in line, line
    assert EPIC in reconcile._plan_restarted
    assert reconcile._write_failures == []


def test_a_new_unshaped_card_whose_run_died_before_classifying_is_rerun(capsys):
    """The production shape (DRE-9481 itself): no `[EPIC]` title, no
    children, no shape stamp, and a plan run that died at `Mint read token`,
    before the classifier. `card_is_epic` says no — the card is read anyway."""
    fresh = new_card()
    assert not reconcile.card_is_epic(fresh)
    p = Pass([fresh], runs={"DRE-9481": plan()}).run()
    assert p.rerun_calls() == [("run", "rerun", RUN, "--failed", "--repo", REPO)]
    receipts = p.receipts("DRE-9481")
    assert len(receipts) == 1, p.posted
    assert receipts[0].startswith(
        f"🔁 plan-run-restarted: DRE-9481 [run {RUN}] by=sweep cause=dead-plan-run")
    assert "DRE-9481" in _line_for(capsys.readouterr().out, "DRE-9481")


def test_a_one_off_is_left_alone_and_counted(capsys):
    one_off = new_card("DRE-9500", one_off_stamp())
    assert routing_verdict.shape_of(reconcile.card_comment_bodies(one_off)) == "one-off"
    p = Pass([one_off], runs={"DRE-9500": plan()}).run()
    _assert_left_alone(p, "DRE-9500")
    assert p.run_reads == []
    out = capsys.readouterr().out
    assert "one-off" in _line_for(out, "DRE-9500")
    summary = [line for line in _lines(out) if "DRE-9500" not in line]
    assert len(summary) == 1 and "1 card(s) in Planning" in summary[0], out


# --------------------------------------------------------------------------
# once: a receipt for the run stands the pass down
# --------------------------------------------------------------------------
def test_a_second_pass_finds_the_receipt_and_does_nothing(capsys):
    first = Pass([card()], runs={EPIC: plan()}).run()
    posted = first.receipts(EPIC)[0]
    reconcile.reset_sweep_cards()
    capsys.readouterr()
    second = Pass([card(EPIC, posted)], runs={EPIC: plan()}).run()
    _assert_left_alone(second)
    line = _line_for(capsys.readouterr().out, EPIC)
    assert "already restarted once" in line, line
    assert "Planning stall exit" in line, line


@pytest.mark.parametrize("by", [plan_restart.BY_MEDIC, plan_restart.BY_SWEEP])
def test_a_receipt_by_either_writer_stands_the_pass_down(capsys, by):
    cause = (plan_restart.CAUSE_TRANSIENT if by == plan_restart.BY_MEDIC
             else plan_restart.CAUSE_DEAD_RUN)
    p = Pass([card(EPIC, receipt(by=by, cause=cause))], runs={EPIC: plan()}).run()
    _assert_left_alone(p)
    assert "already restarted once" in _line_for(capsys.readouterr().out, EPIC)


def test_the_backstop_named_for_an_epic_with_children_is_promotion_stalled(capsys):
    """Named off the children the board read already carries: the Queued lane
    is never read to word a log line."""
    p = Pass([card(EPIC, receipt(), children=1)], runs={EPIC: plan()}).run()
    _assert_left_alone(p)
    line = _line_for(capsys.readouterr().out, EPIC)
    assert "promotion-stalled" in line, line
    assert p.queue_reads == [], p.queue_reads


def test_the_backstop_named_is_the_stall_exit_for_a_childless_card(capsys):
    p = Pass([new_card("DRE-9481", receipt("DRE-9481"))],
             runs={"DRE-9481": plan()}).run()
    _assert_left_alone(p, "DRE-9481")
    line = _line_for(capsys.readouterr().out, "DRE-9481")
    assert "Planning stall exit" in line, line
    assert "promotion-stalled" not in line, line
    assert p.queue_reads == [], p.queue_reads


def test_a_receipt_stands_the_pass_down_before_the_lane_history_is_read(capsys):
    """The receipt is read off the board's own comment window, so a card
    already restarted once costs no Linear history request."""
    p = Pass([card(EPIC, receipt())], runs={EPIC: plan()}).run()
    _assert_left_alone(p)
    assert p.history_reads == [], p.history_reads


# --------------------------------------------------------------------------
# left alone, each with its reason
# --------------------------------------------------------------------------
# Built when the case runs, never at collection: a run that "ended 5 minutes
# ago" when the file was collected is old by the time a long CI shard reaches
# it, and the young-run case then reads a run old enough to restart.
@pytest.mark.parametrize("name,board,run,words", [
    ("in flight", card, lambda: plan(status="in_progress", conclusion="", ended=1),
     "Planning is working"),
    ("succeeded", card, lambda: plan(conclusion="success"), "Planning is working"),
    ("needs-human", lambda: card(labels=(f"repo:{SLUG}", "needs-human")), plan,
     "needs-human"),
    ("hand-built", lambda: card(labels=(f"repo:{SLUG}", "hand-built")), plan,
     "hand-built"),
    ("another repo", lambda: card(labels=("repo:atlas",)), plan, "atlas"),
    ("young run", card, lambda: plan(ended=5), "too young"),
])
def test_each_is_left_alone_with_its_reason(capsys, name, board, run, words):
    p = Pass([board()], runs={EPIC: run()}).run()
    _assert_left_alone(p)
    line = _line_for(capsys.readouterr().out, EPIC)
    assert words in line, (name, line)


def test_a_card_that_entered_planning_moments_ago_is_too_young(capsys):
    p = Pass([card()], runs={EPIC: plan(ended=60)}, entered={EPIC: 5}).run()
    _assert_left_alone(p)
    assert "too young" in _line_for(capsys.readouterr().out, EPIC)


def test_an_epic_with_the_critics_is_the_watchers(capsys):
    p = Pass([card()], runs={EPIC: plan()})
    with patch.object(reconcile, "_with_the_critics", return_value=True):
        p.run()
    _assert_left_alone(p)
    assert "with the critics" in _line_for(capsys.readouterr().out, EPIC)


def test_an_unreadable_thread_is_never_read_as_not_with_the_critics(capsys):
    p = Pass([card()], runs={EPIC: plan()})
    with patch.object(reconcile, "_with_the_critics", return_value=None):
        p.run()
    _assert_left_alone(p)
    line = _line_for(capsys.readouterr().out, EPIC)
    assert "thread could not be read" in line, line


def test_a_parked_card_is_never_dispatched_and_its_runs_never_read(capsys):
    parked = new_card("DRE-9501", parked_verdict())
    assert routing_verdict.is_parked(reconcile.card_comment_bodies(parked))
    p = Pass([parked], runs={"DRE-9501": None}, entered={"DRE-9501": 600}).run()
    _assert_left_alone(p, "DRE-9501")
    assert p.run_reads == []
    assert "PARKED" in _line_for(capsys.readouterr().out, "DRE-9501")


# --------------------------------------------------------------------------
# limit recovery owns a limit death, whether or not its wait has ended
# --------------------------------------------------------------------------
def test_a_limit_wait_still_standing_is_the_recoverys(capsys):
    marker = claude_marker(datetime.now(UTC) + timedelta(minutes=90))
    p = Pass([card(EPIC, (marker, _ago(30)))], runs={EPIC: plan()}).run()
    _assert_left_alone(p)
    assert "limit recovery" in _line_for(capsys.readouterr().out, EPIC)


def test_a_limit_wait_ended_with_a_dead_run_is_still_never_restarted_here(capsys):
    window = reconcile.PLANNING_MINUTES
    marker = claude_marker(_ago(window + 30))
    p = Pass([card(EPIC, (marker, _ago(window + 400)))], runs={EPIC: plan()}).run()
    _assert_left_alone(p)
    line = _line_for(capsys.readouterr().out, EPIC)
    assert "limit recovery" in line, line
    assert "Planning stall exit" in line, line


def test_a_card_the_limit_recovery_answered_this_pass_is_left_alone(capsys):
    reconcile._limit_recovered.add(EPIC)
    p = Pass([card()], runs={EPIC: plan()}).run()
    _assert_left_alone(p)
    assert "limit recovery" in _line_for(capsys.readouterr().out, EPIC)


# --------------------------------------------------------------------------
# an unreadable plan-run read is never "no plan run"
# --------------------------------------------------------------------------
def test_one_unreadable_card_does_not_stop_the_others(capsys):
    cards = [card("DRE-9601"), card("DRE-9602"), new_card("DRE-9603")]
    p = Pass(cards, runs={
        "DRE-9601": plan("1001"),
        "DRE-9602": reconcile.PlanRunsUnreadable("run 1002's jobs — rc=1"),
        "DRE-9603": plan("1003"),
    }).run()
    assert [a[2] for a in p.rerun_calls()] == ["1001", "1003"]
    assert p.receipts("DRE-9602") == []
    assert p.fired == []
    captured = capsys.readouterr()
    line = _line_for(captured.out, "DRE-9602")
    assert "plan runs could not be read" in line, line
    assert any(e.startswith("ERROR:") and "DRE-9602" in e
               for e in captured.err.splitlines()), captured.err
    assert any("DRE-9602" in u for u in reconcile._ledger_unread), reconcile._ledger_unread


def test_an_unreadable_listing_dispatches_nothing_fresh(capsys):
    """The real `newest_plan_run` over a listing that failed: every card is
    left alone, none is read as having no plan run."""
    cards = [mine("DRE-9611"), mine("DRE-9612")]
    p = Pass(cards, entered={"DRE-9611": 600, "DRE-9612": 600})
    ps = [x for x in p.patches() if getattr(x, "attribute", "") != "newest_plan_run"]
    with patch.object(reconcile, "_actions_read", return_value=(None, "rc=1: boom")):
        for x in ps:
            x.start()
        try:
            reconcile.restart_dead_plan_runs()
        finally:
            for x in reversed(ps):
                x.stop()
    assert p.fired == []
    assert p.receipts() == []
    out = capsys.readouterr().out
    for ident in ("DRE-9611", "DRE-9612"):
        assert "plan runs could not be read" in _line_for(out, ident)


# --------------------------------------------------------------------------
# no plan run at all: a fresh dispatch, once
# --------------------------------------------------------------------------
def test_a_card_with_no_plan_run_is_dispatched_fresh_once(capsys):
    fresh = mine("DRE-9620")
    p = Pass([fresh], runs={"DRE-9620": None}, entered={"DRE-9620": 30}).run()
    assert p.rerun_calls() == []
    assert len(p.fired) == 1, p.fired
    sent, repo, kw = p.fired[0]
    assert sent["identifier"] == "DRE-9620" and repo == REPO
    assert kw["event"] == plan_run.PLAN_EVENT
    assert kw["trigger_state"] == review_rerun.TRIGGER_STATE_PLANNING == "planning"
    receipts = p.receipts("DRE-9620")
    assert len(receipts) == 1
    assert receipts[0].startswith(
        "🔁 plan-run-restarted: DRE-9620 [no-run] by=sweep cause=no-plan-run")
    assert "DRE-9620" in reconcile._plan_restarted
    capsys.readouterr()

    reconcile.reset_sweep_cards()
    again = Pass([mine("DRE-9620", receipts[0])], runs={"DRE-9620": None},
                 entered={"DRE-9620": 45}).run()
    _assert_left_alone(again, "DRE-9620")
    assert "already restarted once" in _line_for(capsys.readouterr().out, "DRE-9620")


def test_a_failed_dispatch_posts_nothing_and_is_a_write_failure():
    p = Pass([mine("DRE-9621")], runs={"DRE-9621": None}, entered={"DRE-9621": 30},
             fire_result=(False, "dispatch DRE-9621: rc=1 403")).run()
    assert len(p.fired) == 1
    assert p.receipts() == []
    assert "DRE-9621" not in reconcile._plan_restarted
    assert any("DRE-9621" in f for f in reconcile._write_failures), reconcile._write_failures


# --------------------------------------------------------------------------
# a rerun GitHub refuses
# --------------------------------------------------------------------------
def test_a_refused_rerun_on_a_run_going_again_was_restarted_elsewhere(capsys):
    p = Pass([card()], runs={EPIC: plan()},
             rerun_error=reconcile.ReconcileWriteError("rc=1: run is already running"),
             run_view={"id": int(RUN), "status": "in_progress", "conclusion": None}).run()
    assert len(p.rerun_calls()) == 1
    assert p.receipts() == []
    assert reconcile._write_failures == []
    assert "restarted elsewhere" in _line_for(capsys.readouterr().out, EPIC)


REFUSED = reconcile.ReconcileWriteError("rc=1: HTTP 403: this run cannot be retried")
STILL_DEAD = {"id": int(RUN), "status": "completed", "conclusion": "failure"}


def _assert_restarted_fresh_in_place_of(p: Pass, ident: str, run_id: str = RUN):
    assert len(p.rerun_calls()) == 1, p.reruns
    assert len(p.fired) == 1, p.fired
    sent, repo, kw = p.fired[0]
    assert sent["identifier"] == ident and repo == REPO
    assert kw["event"] == plan_run.PLAN_EVENT
    assert kw["trigger_state"] == review_rerun.TRIGGER_STATE_PLANNING
    receipts = p.receipts(ident)
    assert len(receipts) == 1, p.posted
    assert receipts[0].split("\n", 1)[0] == (
        f"🔁 plan-run-restarted: {ident} [run {run_id}] by=sweep cause=dead-plan-run")
    assert ident in reconcile._plan_restarted
    assert reconcile._write_failures == []


def test_a_refused_rerun_is_answered_by_one_fresh_dispatch_in_its_place(capsys):
    """A run GitHub will not re-run is still dead: the plan is started fresh
    instead, under the receipt for THAT run, so no pass asks GitHub again."""
    p = Pass([card()], runs={EPIC: plan()}, rerun_error=REFUSED, run_view=STILL_DEAD).run()
    _assert_restarted_fresh_in_place_of(p, EPIC)
    line = _line_for(capsys.readouterr().out, EPIC)
    assert "refused" in line and "fresh plan run" in line, line


def test_a_refused_rerun_is_tried_once_and_never_again_on_the_next_pass(capsys):
    """The bound (DRE-1921: every retry at a vendor boundary is bounded). The
    second pass over the same board finds the first pass's receipt: no second
    rerun attempt, no dispatch, no write failure."""
    first = Pass([card()], runs={EPIC: plan()}, rerun_error=REFUSED,
                 run_view=STILL_DEAD).run()
    posted = first.receipts(EPIC)
    assert len(posted) == 1, first.posted
    reconcile.reset_sweep_cards()
    capsys.readouterr()
    second = Pass([card(EPIC, posted[0])], runs={EPIC: plan()}, rerun_error=REFUSED,
                  run_view=STILL_DEAD).run()
    assert second.rerun_calls() == [], second.reruns
    assert second.fired == [] and second.receipts() == []
    assert reconcile._write_failures == []
    assert "already restarted once" in _line_for(capsys.readouterr().out, EPIC)


@pytest.mark.parametrize("conclusion", [
    "startup_failure", "cancelled", "timed_out", "action_required", "stale"])
def test_every_dead_conclusion_reaches_a_restart(capsys, conclusion):
    """`promotion_stall.run_dead` admits every conclusion but success, neutral
    and skipped. Whatever GitHub does with `--failed` on each, the run is
    re-run when GitHub takes it and started fresh when it refuses."""
    dead = plan(conclusion=conclusion)
    assert promotion_stall.run_dead(dead)
    taken = Pass([card()], runs={EPIC: dead}).run()
    assert taken.rerun_calls() == [("run", "rerun", RUN, "--failed", "--repo", REPO)]
    assert taken.fired == [] and len(taken.receipts(EPIC)) == 1
    reconcile.reset_sweep_cards()
    refused = Pass([card()], runs={EPIC: dead}, rerun_error=REFUSED,
                   run_view={"id": int(RUN), "status": "completed",
                             "conclusion": conclusion}).run()
    _assert_restarted_fresh_in_place_of(refused, EPIC)


def test_a_refused_rerun_on_a_card_the_sweep_already_restarted_is_not_chained(capsys):
    """A fresh run started in place of a refused one that dies the same way
    would be refused again; restarting fresh each time would never end, and its
    receipts would keep the stall clock from ever running. So the fresh start
    in place of a refused rerun is the sweep's once per card: a later refusal
    is said, recorded as degraded rather than red, and left to the Planning
    stall exit, which the pass's own silence lets run."""
    earlier = receipt(EPIC, "1001")
    p = Pass([card(EPIC, earlier)], runs={EPIC: plan()}, rerun_error=REFUSED,
             run_view=STILL_DEAD).run()
    assert len(p.rerun_calls()) == 1
    assert p.fired == [] and p.receipts() == []
    assert EPIC not in reconcile._plan_restarted
    assert reconcile._write_failures == []
    assert any(EPIC in d for d in reconcile._degraded), reconcile._degraded
    line = _line_for(capsys.readouterr().out, EPIC)
    assert "Planning stall exit" in line or "promotion-stalled" in line, line


@pytest.mark.parametrize("run_view", [None, {"id": int(RUN)}],
                         ids=["status-read-failed", "status-missing"])
def test_a_refused_rerun_whose_status_could_not_be_read_is_left_alone(capsys, run_view):
    """The refusal and the status read go to the same boundary, so the blip
    that refused the rerun can fail the read too, while the run is going
    again. An unread status is never read as still dead: no fresh dispatch
    and no receipt, which would stand the medic down on a run nobody read —
    degraded, not red, and the next pass asks again."""
    p = Pass([card()], runs={EPIC: plan()}, rerun_error=REFUSED, run_view=run_view).run()
    assert len(p.rerun_calls()) == 1, p.reruns
    assert p.fired == [] and p.receipts() == []
    assert EPIC not in reconcile._plan_restarted
    assert reconcile._write_failures == []
    assert any(EPIC in d for d in reconcile._degraded), reconcile._degraded
    line = _line_for(capsys.readouterr().out, EPIC)
    assert "status could not be read" in line and "next pass" in line, line


def test_a_failed_dispatch_in_place_of_a_refused_rerun_is_a_write_failure():
    p = Pass([card()], runs={EPIC: plan()}, rerun_error=REFUSED, run_view=STILL_DEAD,
             fire_result=(False, f"dispatch {EPIC}: rc=1 403")).run()
    assert len(p.fired) == 1
    assert p.receipts() == []
    assert EPIC not in reconcile._plan_restarted
    assert any(EPIC in f for f in reconcile._write_failures), reconcile._write_failures


# --------------------------------------------------------------------------
# the lane is read again before any write
# --------------------------------------------------------------------------
def test_a_card_that_left_planning_since_the_board_read_is_not_rerun(capsys):
    """The snapshot is older than the write: a card promoted out of Planning
    earlier in the pass must not have its plan run re-run."""
    p = Pass([card()], runs={EPIC: plan()}, lanes_now={EPIC: "Green Light"}).run()
    _assert_left_alone(p)
    assert "Green Light" in _line_for(capsys.readouterr().out, EPIC)


# --------------------------------------------------------------------------
# no `repo:` label: the whole front path (DRE-2929)
# --------------------------------------------------------------------------
@pytest.mark.parametrize("labels", [(), ("repo:nowhere",)], ids=["unlabelled", "off-rail"])
def test_a_card_nobody_has_labeled_is_rerun_when_its_run_is_in_this_listing(capsys, labels):
    """An unlabelled card is everybody's (`_another_repos_card`), and a run in
    THIS repo's plan listing naming it is evidence its plan is this repo's —
    so its dead run is re-run here, label or no label. An off-rail slug reads
    the same."""
    p = Pass([card(labels=labels)], runs={EPIC: plan()}).run()
    assert p.rerun_calls() == [("run", "rerun", RUN, "--failed", "--repo", REPO)]
    assert len(p.receipts(EPIC)) == 1, p.posted
    assert EPIC in reconcile._plan_restarted


@pytest.mark.parametrize("labels", [(), ("repo:nowhere",)], ids=["unlabelled", "off-rail"])
def test_a_card_nobody_has_labeled_with_no_run_here_is_never_dispatched(capsys, labels):
    """With no run in this listing there is no evidence which repo plans it,
    and every repo's sweep reads the same card: a fresh dispatch from each
    would race. Left alone, with that reason."""
    p = Pass([new_card("DRE-9640", labels=labels)], runs={"DRE-9640": None},
             entered={"DRE-9640": 600}).run()
    _assert_left_alone(p, "DRE-9640")
    line = _line_for(capsys.readouterr().out, "DRE-9640")
    assert "no sweep dispatches" in line, line


# --------------------------------------------------------------------------
# the pass as a whole
# --------------------------------------------------------------------------
def test_a_pass_that_restarts_nothing_says_so_with_the_count(capsys):
    cards = [card("DRE-9631"), card("DRE-9632"), card("DRE-9633", labels=("repo:atlas",))]
    Pass(cards, runs={"DRE-9631": plan(conclusion="success"),
                      "DRE-9632": plan(status="queued", conclusion="")}).run()
    summary = [line for line in _lines(capsys.readouterr().out)
               if not any(i in line for i in ("DRE-9631", "DRE-9632", "DRE-9633"))]
    assert len(summary) == 1, summary
    assert "nothing restarted" in summary[0], summary
    assert "3 card(s) in Planning" in summary[0], summary
    assert f"2 of them {SLUG}'s" in summary[0], summary


def test_a_fault_is_logged_and_never_ends_the_pass(capsys):
    with patch.object(reconcile, "active_cards", side_effect=RuntimeError("boom")):
        reconcile.restart_dead_plan_runs()
    err = capsys.readouterr().err
    assert "plan-restart: skipped this pass" in err and "boom" in err, err
    assert any("restart_dead_plan_runs" in u for u in reconcile._ledger_unread)


def test_the_prefix_is_a_prefix_and_never_an_act_tag():
    assert reconcile.PLAN_RESTART_PREFIX == "plan-restart"
    tree = ast.parse((ROOT / "scripts" / "reconcile.py").read_text())
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id.endswith("_TAG"):
                    assert node.value.value != "plan-restart", target.id


def test_the_log_line_is_declared_for_proofs():
    doc = json.loads((ROOT / "config" / "proof-reach.json").read_text())
    rows = [e for e in doc["log_lines"] if e["tag"] == "plan-restart:"]
    assert len(rows) == 1, rows
    assert rows[0]["printed_by"] == "scripts/reconcile.py"
    assert rows[0]["constant"] == "PLAN_RESTART_PREFIX"


def test_reset_sweep_cards_empties_the_restarted_set():
    reconcile._plan_restarted.add(EPIC)
    reconcile.reset_sweep_cards()
    assert reconcile._plan_restarted == set()


# --------------------------------------------------------------------------
# the stall watchdog's one new skip
# --------------------------------------------------------------------------
def test_the_watchdog_skips_a_card_restarted_this_pass(capsys):
    stale = card(minutes_stale=reconcile.PLANNING_MINUTES + 30)
    reconcile._plan_restarted.add(EPIC)
    with patch.object(reconcile, "active_cards",
                      side_effect=lambda states=reconcile.SWEEP_STATES:
                      [stale] if "Planning" in states else []), \
         patch.object(reconcile, "_with_the_critics", return_value=False), \
         patch.object(reconcile.linear_ops, "cmd_comment") as comment, \
         patch.object(reconcile.linear_ops, "cmd_state") as state:
        flagged = reconcile.flag_stalled_planning()
    assert flagged == set()
    comment.assert_not_called()
    state.assert_not_called()
    assert (f"watchdog: {EPIC}'s plan run was restarted this pass — the next pass "
            "reads its receipt") in capsys.readouterr().out


# --------------------------------------------------------------------------
# a whole pass: main()'s order, and what the backstops around it do
# --------------------------------------------------------------------------
def _full_sweep_mocks(cards):
    return {
        "unstick_conflicts": MagicMock(),
        "retrigger_dead_heads": MagicMock(),
        "check_dependabot_capacity": MagicMock(),
        "fix_approved_but_red": MagicMock(),
        "close_finished_epics": MagicMock(),
        "promote_ready": MagicMock(return_value=0),
        "pr_for": MagicMock(return_value=None),
        "agent_run_alive": MagicMock(return_value=False),
        "active_cards": MagicMock(side_effect=lambda states=reconcile.SWEEP_STATES:
                                  [c for c in cards if c["state"]["name"] in states]),
    }


def _sweep(p: Pass, **extra):
    """One `main()` over `p`'s board, with `p`'s GitHub and Linear stubs.
    Returns the lane moves."""
    stubs = [x for x in p.patches() if getattr(x, "attribute", "") != "active_cards"]
    with patch.multiple(reconcile, **_full_sweep_mocks(p.cards), **extra):
        for x in stubs:
            x.start()
        try:
            reconcile.main()
        finally:
            moves = [tuple(c.args) for c in reconcile.linear_ops.cmd_state.call_args_list]
            for x in reversed(stubs):
                x.stop()
    return moves


def test_main_runs_the_restart_after_the_limit_recovery_and_before_flag_stranded():
    events: list[str] = []
    p = Pass([])
    _sweep(p,
           recover_limit_deaths=MagicMock(side_effect=lambda: events.append("recover")),
           restart_dead_plan_runs=MagicMock(side_effect=lambda: events.append("restart")),
           flag_stranded=MagicMock(side_effect=lambda: events.append("stranded") or set()))
    assert events == ["recover", "restart", "stranded"], events


def test_main_skips_the_restart_on_every_event_pass():
    for mode in ({"promote_only": True}, {"close_only": True}, {"conflicts_only": True}):
        restart = MagicMock()
        with patch.object(reconcile, "restart_dead_plan_runs", restart), \
             patch.multiple(reconcile, **_full_sweep_mocks([])), \
             patch.object(reconcile, "unstick_conflicts"), \
             patch.object(reconcile, "promote_ready", return_value=0):
            try:
                reconcile.main(**mode)
            except SystemExit:
                pass
        restart.assert_not_called()


def test_a_whole_pass_restarts_a_stale_card_and_the_watchdog_does_not_park_it(capsys):
    """Stood unchanged past PLANNING_MINUTES with a dead run: the restart pass
    re-runs it, and the watchdog, reading the same snapshot later in the same
    pass, must not also park it in Triage. RED without the skip."""
    stale = card(minutes_stale=reconcile.PLANNING_MINUTES + 30)
    p = Pass([stale], runs={EPIC: plan(ended=reconcile.PLANNING_MINUTES + 30)},
             entered={EPIC: reconcile.PLANNING_MINUTES + 60})
    moves = _sweep(p)
    assert len(p.rerun_calls()) == 1, p.reruns
    assert len(p.receipts(EPIC)) == 1
    assert moves == [], moves
    assert not any(dedupe_dispatch.STALL_PARK_TAG in b for _, b in p.posted), p.posted
    assert (f"watchdog: {EPIC}'s plan run was restarted this pass"
            in capsys.readouterr().out)


def test_a_whole_pass_reruns_a_limit_killed_run_exactly_once():
    """Case (b): a limit-death marker whose wait has ended, and a dead plan
    run. The limit recovery re-runs the run; this pass, reading the snapshot
    taken before that, must not re-run it a second time."""
    window = reconcile.PLANNING_MINUTES
    marker = claude_marker(_ago(window + 30), run_id=RUN)
    dead = card(EPIC, (marker, _ago(window + 400)), minutes_stale=window + 400)
    p = Pass([dead], runs={EPIC: plan(ended=window + 400)}, entered={EPIC: 900})

    def recover(lops, now, account, room, *, rerun, move, dispatch, cards, wall_down_at):
        for c in cards:
            if limit_recovery.waiting(reconcile.card_comment_bodies(c)) is not None:
                assert rerun(RUN)
                lops.cmd_comment(c["identifier"],
                                 f"{limit_recovery.RECOVERY_MARK} re-ran run {RUN}")
                yield f"limit-recovery: {c['identifier']} re-ran {RUN}"

    with patch.object(reconcile.limit_recovery, "recover", side_effect=recover):
        _sweep(p)
    assert p.rerun_calls() == [("run", "rerun", RUN, "--failed", "--repo", REPO)]
    assert p.receipts() == []
    assert EPIC in reconcile._limit_recovered


def test_the_planning_lane_contract_names_the_same_pass_restart_skip():
    """The stall exit's skip for a card restarted this pass is a clause of
    Planning's exit, beside the limit recovery's, so the contract the guard,
    the sweep and the harness read says it too."""
    doc = json.loads((ROOT / "config" / "lane-contract.json").read_text())
    planning = next(lane for lane in doc["lanes"] if lane["name"] == "Planning")
    text = planning["clauses"]["exit"]["text"]
    assert "DRE-9492" in text, text[-600:]
    assert "plan-run-restarted" in text, text[-600:]


# --------------------------------------------------------------------------
# DRE-10531: a one-off whose critic call the model refused is waiting out a
# backoff inside its plan run. A run lost during that wait is restarted, so
# the card is read again rather than parked for the operator.
# --------------------------------------------------------------------------
REFUSED_ONE_OFF = "DRE-10531"


def one_off_round(result: str, n: int = 1, run_id: int = 49137447078) -> str:
    """The round record `plan_critic.py decide --stage one-off` writes."""
    import plan_critic
    return plan_critic.marker(plan_critic.STAGE_ONE_OFF, n, result, run_id=run_id)


def refused_one_off(*more):
    import plan_critic
    return mine(REFUSED_ONE_OFF, one_off_stamp(),
                one_off_round(plan_critic.NO_RESULT, 1, 49137447000),
                one_off_round(plan_critic.MODEL_REFUSED, 2), *more)


def test_a_refused_one_offs_lost_re_read_is_restarted_once(capsys):
    """The run sleeping out its backoff was cancelled 20 minutes ago, and the
    card entered Planning 20 minutes ago: its run is re-run once, under one
    receipt, and its line says why a one-off was read at all."""
    one_off = refused_one_off()
    p = Pass([one_off], runs={REFUSED_ONE_OFF: plan(conclusion="cancelled")}).run()
    assert p.rerun_calls() == [("run", "rerun", RUN, "--failed", "--repo", REPO)]
    assert len(p.receipts(REFUSED_ONE_OFF)) == 1, p.posted
    line = _line_for(capsys.readouterr().out, REFUSED_ONE_OFF)
    assert "MODEL_REFUSED" in line, line
    assert (f"{REFUSED_ONE_OFF} is stamped one-off and its newest critic round is "
            "MODEL_REFUSED — its re-read is restarted if its run died") in line, line
    assert REFUSED_ONE_OFF in reconcile._plan_restarted

    posted = p.receipts(REFUSED_ONE_OFF)[0]
    reconcile.reset_sweep_cards()
    again = Pass([refused_one_off(posted)],
                 runs={REFUSED_ONE_OFF: plan(conclusion="cancelled")}).run()
    _assert_left_alone(again, REFUSED_ONE_OFF)
    assert "already restarted once" in _line_for(capsys.readouterr().out, REFUSED_ONE_OFF)


def test_a_refused_one_off_still_sleeping_is_not_restarted(capsys):
    sleeping = promotion_stall.PlanRun(RUN, "in_progress", None, None)
    p = Pass([refused_one_off()], runs={REFUSED_ONE_OFF: sleeping}).run()
    _assert_left_alone(p, REFUSED_ONE_OFF)
    assert "Planning is working" in _line_for(capsys.readouterr().out, REFUSED_ONE_OFF)


@pytest.mark.parametrize("rounds", [
    pytest.param(("NO_RESULT",), id="newest-round-no-result"),
    pytest.param(("MODEL_REFUSED", "NO_RESULT"), id="refused-then-no-result"),
    pytest.param((), id="no-round"),
])
def test_every_other_one_off_is_still_left_alone(capsys, rounds):
    one_off = mine(REFUSED_ONE_OFF, one_off_stamp(),
                   *[one_off_round(r, i + 1) for i, r in enumerate(rounds)])
    p = Pass([one_off], runs={REFUSED_ONE_OFF: plan(conclusion="cancelled")}).run()
    _assert_left_alone(p, REFUSED_ONE_OFF)
    assert p.run_reads == []
    line = _line_for(capsys.readouterr().out, REFUSED_ONE_OFF)
    assert f"{REFUSED_ONE_OFF} is stamped one-off — its run classifies" in line, line
    assert "MODEL_REFUSED —" not in line, line


def test_a_refused_one_off_still_passes_every_later_check(capsys):
    """The kept one-off goes through the same checks as any card: a person's
    label stands the pass down."""
    held = refused_one_off()
    held["labels"]["nodes"].append({"name": reconcile.HOLD_LABEL})
    p = Pass([held], runs={REFUSED_ONE_OFF: plan(conclusion="cancelled")}).run()
    _assert_left_alone(p, REFUSED_ONE_OFF)
    assert "a person owns it" in _line_for(capsys.readouterr().out, REFUSED_ONE_OFF)
