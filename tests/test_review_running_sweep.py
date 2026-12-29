"""DRE-14286: the sweep starts no review and updates no branch while a review of
that pull request is waiting or running.

A pull request has one review slot and whatever takes it cancels what is in it.
On 2026-12-24 the In Review reminder cut off the running reviews of
agent-bureau #5337 and #5393 (DRE-13184, built here too).

`reconcile._review_look` is the one read; `conftest.py` answers "no review" for
every other suite, and this one says what is in the slot.

Run: python3 -m pytest tests/test_review_running_sweep.py -v
"""
from __future__ import annotations

import sys
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_crashed_review_recovery as crashed  # noqa: E402
import test_dependabot_review_dispatch as dependabot  # noqa: E402
from test_review_lane_nudge_cap import (  # noqa: E402
    HEAD, IDENT, NEW_HEAD, _Board, _clean_failure_state, _pr, reconcile)

import limit_recovery  # noqa: E402
import review_running as rr  # noqa: E402

__all__ = ["_clean_failure_state"]

#: Taken before `conftest.py` puts "no review" in its place for each test.
REAL_LOOK = getattr(reconcile, "_review_look", None)

RUNNING = rr.Look(rr.RUNNING, "the review in run 7 has been running for 25 minutes", 7, 25)
WAITING = rr.Look(rr.WAITING, "the review in run 7 has waited 5 minutes for a machine", 7, 5)
LONG_WAIT = rr.Look(rr.WAITING, "the review in run 7 has waited 95 minutes for a machine", 7, 95)
UNREAD = rr.Look(rr.UNREAD, "could not read the reviews of the last day")
HUNG = rr.Look(rr.HUNG, "the review in run 7 has been running for 120 minutes, past its own "
                        "limit, and counts as hung", 7, 120)
CLEAR = rr.Look(rr.CLEAR)
HOLDS = [pytest.param(RUNNING, id="running"), pytest.param(WAITING, id="waiting"),
         pytest.param(UNREAD, id="unread")]


@pytest.fixture
def slot(monkeypatch):
    """What is in the review slot, and which pull requests were asked about."""
    held = SimpleNamespace(look=CLEAR, asked=[])

    def look(pr):
        held.asked.append(pr["number"])
        return held.look

    monkeypatch.setattr(reconcile, "_review_look", look, raising=False)

    def refused(*_args, **_kw):
        raise reconcile.linear_ops.LinearError("no Linear in this test")

    # What a run without a real key gets, on every machine and at no request.
    monkeypatch.setattr(reconcile.linear_ops, "_send", refused)
    return held


def sweep(board, pr):
    """One sweep; an unread look ends it red, after the work is done."""
    try:
        nudge, _, posted = board.sweep(pr)
    except SystemExit:
        return None, [c for c in board.comments]
    return nudge, posted


class TestTheReminder:
    @pytest.mark.parametrize("look", HOLDS)
    def test_it_starts_nothing_and_spends_nothing(self, slot, look, capsys):
        slot.look = look
        board, pr = _Board(), _pr()
        for _ in range(5):
            sweep(board, pr)
        assert not [c for c in board.comments if "review-nudge @" in c]
        assert f"PR #42 {HEAD[:8]}: {look.why}" in capsys.readouterr().out
        slot.look = CLEAR
        reconcile._read_failures.clear()
        nudge, posted = sweep(board, pr)
        nudge.assert_called_once_with("qa-review.yml", 42)
        assert f"review-nudge @{HEAD} (1/3)" in posted[-1]

    def test_an_unread_answer_ends_the_sweep_red(self, slot):
        slot.look = UNREAD
        with pytest.raises(SystemExit):
            _Board().sweep(_pr())

    def test_a_running_review_leaves_no_note(self, slot):
        slot.look = RUNNING
        board = _Board()
        sweep(board, _pr())
        assert board.comments == []

    def test_a_long_wait_for_a_machine_is_said_once_a_commit(self, slot):
        slot.look = LONG_WAIT
        board = _Board()
        for _ in range(3):
            sweep(board, _pr())
        assert len(board.comments) == 1 and LONG_WAIT.why in board.comments[0]
        assert f"cancel run {LONG_WAIT.run}" in board.comments[0]
        sweep(board, _pr(head=NEW_HEAD))
        assert len(board.comments) == 2

    def test_an_answer_unread_for_two_hours_is_said_once(self, slot):
        slot.look = UNREAD
        board = _Board()
        for _ in range(3):
            reconcile._read_failures.clear()
            sweep(board, _pr())
        assert len(board.comments) == 1 and UNREAD.why in board.comments[0]

    def test_a_hung_review_is_replaced_and_the_card_says_why(self, slot):
        slot.look = HUNG
        board = _Board()
        nudge, posted = sweep(board, _pr())
        nudge.assert_called_once_with("qa-review.yml", 42)
        assert len(posted) == 2 and HUNG.why in posted[0]
        assert "review-nudge @" in posted[1]

    def test_the_merge_gates_reminder_and_a_draft_do_not_ask(self, slot):
        slot.look = RUNNING
        nudge, _ = sweep(_Board(), _pr(critic="APPROVE"))
        nudge.assert_called_once_with("merge-gate.yml", 42)
        sweep(_Board(), _pr(draft=True))
        assert slot.asked == []


class TestACardStuckInProgress:
    @pytest.mark.parametrize("look", HOLDS)
    def test_the_card_moves_on_and_no_review_is_started(self, slot, look):
        slot.look = look
        board = _Board()
        board.state = "In Progress"
        sweep(board, _pr())
        assert board.state == "In Review"
        assert not [c for c in board.comments if "critic re-triggered" in c]

    def test_with_nothing_running_it_starts_one_as_before(self, slot):
        board = _Board()
        board.state = "In Progress"
        nudge, posted = sweep(board, _pr())
        nudge.assert_called_once_with("qa-review.yml", 42)
        assert "critic re-triggered" in posted[0]


class TestACrashedReview:
    @pytest.fixture(autouse=True)
    def _repo(self, monkeypatch):
        monkeypatch.setattr(reconcile, "REPO", "dreadnought-foundry/atlas")
        monkeypatch.setattr(reconcile, "REPO_SLUG", "atlas")

    @pytest.mark.parametrize("look", HOLDS)
    def test_one_that_started_since_the_pass_began_is_left_alone(self, slot, look):
        # `runs` is the pass's own first reading, and it names no live run.
        slot.look = look
        state = crashed._sweep([crashed._pr()])
        assert state["dispatches"] == [] and state["receipts"] == []
        assert not [c for c in state["gh_calls"] if c[:2] == ("run", "rerun")]

    def test_with_nothing_running_it_is_restarted_as_before(self, slot):
        state = crashed._sweep([crashed._pr()])
        assert len(state["dispatches"]) == 1 and len(state["receipts"]) == 1
        assert slot.asked == [141]


class TestDependabotsFirstReview:
    @pytest.fixture(autouse=True)
    def _repo(self, monkeypatch):
        monkeypatch.setattr(reconcile, "REPO", "dreadnought-foundry/bureau-pipeline")
        monkeypatch.setattr(reconcile, "REPO_SLUG", "bureau-pipeline")

    @pytest.mark.parametrize("look", HOLDS)
    def test_it_waits_and_leaves_no_receipt(self, slot, look):
        slot.look = look
        state = dependabot._sweep([dependabot._pr()])
        assert state["dispatches"] == [] and state["receipts"] == []

    def test_with_nothing_running_it_starts_as_before(self, slot):
        state = dependabot._sweep([dependabot._pr()])
        assert len(state["dispatches"]) == 1 and len(state["receipts"]) == 1


class TestTheBranchUpdate:
    DECISION = SimpleNamespace(reason="behind", main_sha="d" * 40, base_sha="e" * 40,
                               inherited=["ci"], evidence=[])

    def refresh(self, monkeypatch):
        puts = []

        def run(argv, **_kw):
            puts.append(argv)
            return SimpleNamespace(returncode=1, stdout="", stderr="stop here")

        clear = SimpleNamespace(kind=reconcile.server_merge_check.CLEAR, reason="")
        monkeypatch.setattr(reconcile, "_server_merge_answer", lambda _pr: clear)
        monkeypatch.setattr(reconcile.subprocess, "run", run)
        reconcile._refresh_one_merge_ref(_pr(), self.DECISION)
        return puts

    @pytest.mark.parametrize("look", [*HOLDS, pytest.param(LONG_WAIT, id="long wait")])
    def test_it_waits_with_a_line_in_the_log_only(self, slot, look, monkeypatch, capsys):
        slot.look = look
        assert self.refresh(monkeypatch) == []
        assert look.why in capsys.readouterr().out

    def test_with_nothing_running_the_branch_is_updated_as_before(self, slot, monkeypatch):
        puts = self.refresh(monkeypatch)
        assert len(puts) == 1 and puts[0][-1] == f"expected_head_sha={HEAD}"


class TestTheRestartAfterALimit:
    def recover(self, waits, stage="review"):
        card = {"identifier": IDENT, "state": {"name": "In Review"}}
        marker = {"stage": stage, "run": "99", "kind": "claude"}
        rerun = MagicMock(return_value=True)
        try:
            what = limit_recovery._reenter(card, marker, rerun=rerun, move=None, dispatch=None,
                                           review_waits=lambda _card: waits)
        except limit_recovery.ReviewWaits as e:
            what = e
        return rerun, what

    def test_a_running_review_holds_the_restart(self):
        rerun, what = self.recover("the review in run 7 has been running for 25 minutes")
        rerun.assert_not_called()
        assert isinstance(what, limit_recovery.ReviewWaits)

    def test_with_nothing_running_it_restarts_as_before(self):
        rerun, what = self.recover("")
        rerun.assert_called_once_with("99")
        assert "Re-ran the original run 99" in what

    def test_a_fix_run_is_not_asked_about(self):
        rerun, _ = self.recover("a review is running", stage="fix")
        rerun.assert_called_once_with("99")

    @pytest.mark.parametrize("pull, look, waits", [
        (_pr(), RUNNING, True), (_pr(), UNREAD, True), (_pr(), CLEAR, False),
        (None, RUNNING, False), ({**_pr(), "state": "MERGED"}, RUNNING, False)])
    def test_the_sweep_asks_about_the_cards_open_pull_request(self, slot, monkeypatch, pull,
                                                              look, waits):
        slot.look = look
        monkeypatch.setattr(reconcile, "pr_for", lambda _ident: pull)
        assert bool(reconcile._card_review_waits({"identifier": IDENT})) is waits

    def test_a_wait_is_no_error_and_closes_nothing(self):
        """An `ERROR:` line turns the sweep red, and a receipt closes the marker."""
        import test_limit_recovery as limits
        posted = []
        lines = limit_recovery.recover(
            SimpleNamespace(cmd_comment=lambda *a: posted.append(a)), datetime.now(UTC), None, 1,
            rerun=MagicMock(side_effect=AssertionError("restarted")), move=None, dispatch=None,
            cards=[limits.wall_card()], wall_down_at=datetime.now(UTC),
            review_waits=lambda _card: "the review in run 7 is running")
        assert posted == []
        assert len(lines) == 1 and "the review in run 7 is running" in lines[0]
        assert not lines[0].startswith("ERROR:")


def test_the_look_reads_with_the_sign_in_that_may_read_runs(monkeypatch):
    """The App's own token is refused there, so it goes through the sweep's
    Actions read, which records a refusal."""
    seen = {}

    def look(read, repo, workflow, **kw):
        seen.update(kw, repo=repo, workflow=workflow, answer=read(["gh", "api", "x"]))
        return CLEAR

    monkeypatch.setattr(rr, "look", look)
    with patch.object(reconcile, "gh_actions_read", return_value="{}") as read:
        assert REAL_LOOK(_pr()) == CLEAR
    read.assert_called_once_with("api", "x")
    assert (seen["number"], seen["head"], seen["branch"], seen["workflow"]) == (
        42, HEAD, "agent/DRE-5231-review-nudge-cap", "qa-review.yml")
