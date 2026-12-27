"""A spent review budget holds the card In Review for the operator, with a
question (DRE-6181, DRE-9459).

At REVIEW_NUDGE_CAP the sweep used to label the card `needs-human`, leave it
In Review and post a bare `🚨 review-nudge-cap` notice — a hold a person found
only by scanning Linear. `hand_review_nudge_to_person` now writes, in order:

  1. the hold — `hold.apply(ident, "review-cap-spent", <head>, "reconcile.py")`,
     the label and its `🔒 hold:` stamp bound to the head;
  2. the question — `review_cap_question.compose(...)` over the evidence the
     sweep already holds, in the one Green Light format (DRE-3893);
  3. the pull request blocker — `review_cap_question.pr_blocker(...)` over the
     same evidence, through `_post_pr_note`, so a person's Operator decision
     has a blocker to answer (`fix_context.operator_decision`).

No lane is written. From DRE-6181 to DRE-9459 a code pull request's card was
then parked In Review → Green Light, the CEO's queue; the stop is the
operator's, so the card now stays In Review under the hold, as a proof
record's has since DRE-6841.

Once per head: the key on a worker-bot comment of the pull request, with the
label on the card, means nothing is written a second time.

WHAT THIS PINS, one section per acceptance criterion of the card:

  1. The order of the writes and no lane write among them, every Linear
     write recorded (DRE-9459); a second sweep over the same head writing
     nothing; the read door's live lane gating the first write; and a hold
     that stopped part-way — the run died, or the blocker did not post —
     finished by the next sweep, which writes only what is missing and
     still moves nothing.
  2. The real `fix_context` readers over a REST thread holding the posted
     blocker and a person's decision: PROCEED with it, SKIP `no-blocker`
     without it.
  3. The question is `compose`'s return value over the evidence gathered —
     tag, head, verdicts, count, age, the gate's hold note when it declined —
     and, unpatched, a body `console_escalation` reads.
  4. REVIEW_NUDGE_CAP=0 holds on the first stale sweep with `cap=0`.
  5. The lane contract declares no Green Light arrival for the cap, its In
     Review entrance says the card stays there, and the two comment sites
     are declared `not-an-act`.
  6. A proof record the critic sent back at its head is the proof run's
     (DRE-6406): the sweep nudges nothing, holds nothing and parks nothing on
     it, in the loop and in the park itself.
  7. So is one whose critic `APPROVE` is bound to the head and which the
     gate declines at that head as not proven (DRE-6650): DRE-6042 and
     DRE-6364, replayed from tests/fixtures/green-light-2026-10-10/ as the
     sweep parked them, write nothing; the same records without the
     decline are still nudged and capped.
  8. Every other proof record at the cap (DRE-6841) is held In Review for
     the operator, never parked in Green Light: the hold, the proof-record
     question on the card and its blocker on the pull request, and no lane
     move — DRE-6364's #844 replayed with the critic's verdict removed, and
     with the gate's notes removed too. The same replay on a code branch is
     held the same way with the code question (DRE-9459), and a second sweep
     writes nothing.
  9. A code card held at the cap takes no slot under MAX_WIP: it waits on a
     person, as a hand-built card does (DRE-3385), so eight of them at a cap
     of eight leave promotion its room. Any other hold still counts.

Run: cd bureau-pipeline && python3 -m pytest tests/test_review_cap_green_light.py -v
"""
from __future__ import annotations

import contextlib
import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/agent-bureau")
os.environ.setdefault("REPO_SLUG", "agent-bureau")
os.environ.setdefault("GH_TOKEN", "x")

import console_escalation  # noqa: E402
import fix_context  # noqa: E402
import green_light_rows  # noqa: E402
import hold  # noqa: E402
import lane_contract  # noqa: E402
import reconcile  # noqa: E402
import review_cap_question  # noqa: E402
from test_review_lane_nudge_cap import _Board, _pr  # noqa: E402

HEAD = "a" * 40
IDENT = "DRE-5231"
NUMBER = 42
UNIT = "reconcile.py#hand_review_nudge_to_person"
GATE_NOTE = (f"⏸️ Merge gate: declined @{HEAD} — required check tests "
             "concluded failure")
STAMP = f"🔒 hold: reason=review-cap-spent at={HEAD} lifts=new-head by=reconcile.py"


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setattr(reconcile, "REPO_SLUG", "agent-bureau")
    monkeypatch.setattr(reconcile, "_door_sourced", set())
    reconcile._write_failures.clear()
    yield
    reconcile._write_failures.clear()


def _receipt(tag, n):
    return {"body": f"🧹 Reconcile: {tag} @{HEAD} ({n}/3) — re-triggered.",
            "createdAt": "2026-09-30T00:00:00Z"}


def _card(tag=reconcile.GATE_NUDGE_KEY, labels=(), extra=(), spent=3):
    """An In Review card carrying `spent` receipts of `tag` on HEAD."""
    nodes = [_receipt(tag, n) for n in range(1, spent + 1)] + list(extra)
    return {
        "identifier": IDENT,
        "state": {"name": reconcile.REVIEW_LANE},
        "labels": {"nodes": [{"name": n} for n in labels]},
        # The API's order — newest first; window_nodes reverses it.
        "comments": {"nodes": list(reversed(nodes))},
    }


def _qa(body):
    return {"author": {"login": reconcile.QA_BOT_LOGIN}, "body": body}


def _worker(body):
    return {"author": {"login": reconcile.WORKER_BOT_LOGIN}, "body": body}


def _pr_with(*comments):
    return {"number": NUMBER, "headRefOid": HEAD, "comments": list(comments)}


class _Writes:
    """Every write the park can make, in one ordered log."""

    def __init__(self):
        self.log: list = []

    def run(self, card, pr, tag=reconcile.GATE_NUDGE_KEY,
            critic="APPROVE", verifier="FAIL"):
        log = self.log
        with patch.object(reconcile.linear_ops, "add_label",
                          side_effect=lambda i, n: log.append(("label", i, n))), \
             patch.object(reconcile.linear_ops, "cmd_comment",
                          side_effect=lambda i, b, *f: log.append(("comment", i, b))), \
             patch.object(reconcile.linear_ops, "cmd_advance",
                          side_effect=lambda i, to, frm, *f, **k:
                          log.append(("advance", i, to, frm))), \
             patch.object(reconcile.linear_ops, "cmd_state",
                          side_effect=lambda *a, **k: log.append(("state",) + a)), \
             patch.object(reconcile, "_post_pr_note",
                          side_effect=lambda n, b: log.append(("pr", n, b)) or True), \
             patch.object(reconcile, "age_minutes", return_value=375):
            reconcile.hand_review_nudge_to_person(card, pr, tag, critic, verifier)
        return log


def _evidence(**over):
    base = dict(card=IDENT, pr_number=NUMBER, head=HEAD,
                tag=reconcile.GATE_NUDGE_KEY, critic="APPROVE", verifier="FAIL",
                spent=3, hours=6.25, gate_note_line=GATE_NOTE, cap=3)
    base.update(over)
    return base


# --------------------------------------------------------------------------- #
# 1. the order of the writes, once per head                                    #
# --------------------------------------------------------------------------- #


class TestTheParkWritesInOrder:
    def test_hold_stamp_question_blocker_and_no_move(self):
        log = _Writes().run(_card(), _pr_with(_qa(GATE_NOTE)))
        assert [entry[0] for entry in log] == [
            "label", "comment", "comment", "pr"], log
        assert log[0] == ("label", IDENT, reconcile.HOLD_LABEL)
        assert log[1] == ("comment", IDENT, STAMP)
        assert log[2] == ("comment", IDENT,
                          review_cap_question.compose(**_evidence()))
        assert log[3] == ("pr", NUMBER,
                          review_cap_question.pr_blocker(**_evidence()))

    def test_every_linear_write_is_recorded_and_none_moves_the_card(self):
        # DRE-9459: every write the park makes goes through linear_ops, and
        # each one is recorded here — the lane writers by name, and any other
        # through the one request every write ends in. The old
        # `cmd_advance(ident, "Green Light", REVIEW_LANE)` put back is an
        # `advance` row, and this fails on it.
        log: list = []
        ops = reconcile.linear_ops
        lane_writers = ("cmd_advance", "cmd_state", "set_state", "move",
                        "cmd_move")
        patches = [patch.object(ops, name, side_effect=lambda *a, _n=name, **k:
                                log.append((_n,) + a))
                   for name in lane_writers if hasattr(ops, name)]
        with contextlib.ExitStack() as stack:
            for p in patches:
                stack.enter_context(p)
            stack.enter_context(patch.object(
                ops, "add_label",
                side_effect=lambda i, n: log.append(("label", i, n))))
            stack.enter_context(patch.object(
                ops, "cmd_comment",
                side_effect=lambda i, b, *f: log.append(("comment", i, b))))
            stack.enter_context(patch.object(
                ops, "gql", side_effect=lambda *a, **k: log.append(("gql",) + a)
                or {}))
            stack.enter_context(patch.object(
                reconcile, "_post_pr_note",
                side_effect=lambda n, b: log.append(("pr", n, b)) or True))
            stack.enter_context(patch.object(reconcile, "age_minutes",
                                             return_value=375))
            reconcile.hand_review_nudge_to_person(
                _card(), _pr_with(_qa(GATE_NOTE)), reconcile.GATE_NUDGE_KEY,
                "APPROVE", "FAIL")
        assert [entry[0] for entry in log] == [
            "label", "comment", "comment", "pr"], log
        assert not [e for e in log if e[0] in lane_writers], log
        assert not [e for e in log if "Green Light" in e[1:]], log

    def test_the_hold_is_said_held_in_review_for_the_operator(self, capsys):
        _Writes().run(_card(), _pr_with(_qa(GATE_NOTE)))
        assert (f"review-nudge: {IDENT} PR #{NUMBER} is a code pull request at "
                "the cap — held In Review for the operator, not parked"
                ) in capsys.readouterr().out

    def test_the_stamp_is_the_live_hold_the_readers_see(self):
        log = _Writes().run(_card(), _pr_with())
        bodies = [entry[2] for entry in log if entry[0] == "comment"]
        stamp = hold.read_stamp(bodies)
        assert stamp["reason"] == "review-cap-spent"
        assert stamp["at"] == HEAD
        assert hold.reason_of([reconcile.HOLD_LABEL], bodies) == "review-cap-spent"

    def test_a_second_sweep_over_the_same_head_writes_nothing(self):
        first = _Writes().run(_card(), _pr_with(_qa(GATE_NOTE)))
        bodies = [entry[2] for entry in first if entry[0] == "comment"]
        blocker = next(entry[2] for entry in first if entry[0] == "pr")
        again = _card(
            labels=(reconcile.HOLD_LABEL,),
            extra=[{"body": b, "createdAt": "2026-09-30T01:00:00Z"} for b in bodies])
        assert again["state"] == {"name": reconcile.REVIEW_LANE}
        log = _Writes().run(again, _pr_with(_qa(GATE_NOTE), _worker(blocker)))
        assert log == []

    def test_held_and_asked_in_review_is_a_finished_hold(self, capsys):
        # DRE-9459: everything is said and the card is where it is held —
        # there is no park left to make.
        first = _Writes().run(_card(), _pr_with(_qa(GATE_NOTE)))
        bodies = [entry[2] for entry in first if entry[0] == "comment"]
        blocker = next(entry[2] for entry in first if entry[0] == "pr")
        stopped = _card(
            labels=(reconcile.HOLD_LABEL,),
            extra=[{"body": b, "createdAt": "2026-09-30T01:00:00Z"} for b in bodies])
        capsys.readouterr()
        log = _Writes().run(stopped, _pr_with(_qa(GATE_NOTE), _worker(blocker)))
        assert log == []
        assert (f"review-nudge: {IDENT} already held and asked for {HEAD} — "
                "not repeating") in capsys.readouterr().out

    def test_a_card_parked_in_green_light_before_writes_nothing(self):
        # A card parked before DRE-9459, held and asked: nothing is written,
        # and it is the holds lane's to return on a new head.
        first = _Writes().run(_card(), _pr_with(_qa(GATE_NOTE)))
        bodies = [entry[2] for entry in first if entry[0] == "comment"]
        blocker = next(entry[2] for entry in first if entry[0] == "pr")
        parked = _card(
            labels=(reconcile.HOLD_LABEL,),
            extra=[{"body": b, "createdAt": "2026-09-30T01:00:00Z"} for b in bodies])
        parked["state"] = {"name": "Green Light"}
        log = _Writes().run(parked, _pr_with(_qa(GATE_NOTE), _worker(blocker)))
        assert log == []

    def test_a_blocker_that_did_not_post_moves_nothing(self):
        # `_post_pr_note` records a failed post and answers False. The card
        # stays held In Review, where the next sweep posts the blocker.
        log: list = []
        with patch.object(reconcile.linear_ops, "add_label",
                          side_effect=lambda i, n: log.append(("label", i, n))), \
             patch.object(reconcile.linear_ops, "cmd_comment",
                          side_effect=lambda i, b, *f: log.append(("comment", i, b))), \
             patch.object(reconcile.linear_ops, "cmd_advance") as advance, \
             patch.object(reconcile, "_post_pr_note",
                          side_effect=lambda n, b: log.append(("pr", n, b)) and False), \
             patch.object(reconcile, "age_minutes", return_value=375):
            reconcile.hand_review_nudge_to_person(
                _card(), _pr_with(_qa(GATE_NOTE)), reconcile.GATE_NUDGE_KEY,
                "APPROVE", "FAIL")
        assert [entry[0] for entry in log] == [
            "label", "comment", "comment", "pr"], log
        advance.assert_not_called()

    def test_a_key_quoted_by_a_person_is_not_the_blocker(self):
        # Only the worker bot's own comment counts as asked; a person quoting
        # the key does not silence the blocker.
        quoted = {"author": {"login": "someone"},
                  "body": f"see review-nudge-cap @{HEAD}"}
        log = _Writes().run(_card(), _pr_with(quoted))
        assert [entry[0] for entry in log].count("pr") == 1

    def test_a_lifted_label_with_the_head_unmoved_re_holds(self):
        first = _Writes().run(_card(), _pr_with())
        bodies = [entry[2] for entry in first if entry[0] == "comment"]
        blocker = next(entry[2] for entry in first if entry[0] == "pr")
        # A person took the label off; nothing pushed.
        back = _card(extra=[{"body": b, "createdAt": "2026-09-30T01:00:00Z"}
                            for b in bodies])
        log = _Writes().run(back, _pr_with(_worker(blocker)))
        assert [entry[0] for entry in log] == ["label", "comment"], log
        assert log[1] == ("comment", IDENT, STAMP)

    def test_the_door_reading_a_card_that_left_writes_nothing(self, monkeypatch):
        monkeypatch.setattr(reconcile, "_door_sourced", {IDENT})
        live = {"state": {"name": "Green Light"}, "labels": {"nodes": []}}
        with patch.object(reconcile.linear_ops, "get_issue", return_value=live):
            log = _Writes().run(_card(), _pr_with())
        assert log == []

    def test_the_door_reading_a_card_still_in_review_holds_it(self, monkeypatch):
        monkeypatch.setattr(reconcile, "_door_sourced", {IDENT})
        live = {"state": {"name": reconcile.REVIEW_LANE}, "labels": {"nodes": []}}
        with patch.object(reconcile.linear_ops, "get_issue", return_value=live):
            log = _Writes().run(_card(), _pr_with())
        assert [entry[0] for entry in log] == [
            "label", "comment", "comment", "pr"], log


class TestAnUnfinishedParkIsFinished:
    """The whole sweep, twice: the first stops part-way after the hold, and
    the next — which skips every other held card — writes what is missing,
    repeats nothing the first one wrote, and moves nothing (DRE-9459)."""

    def _spent_board(self):
        board = _Board()
        for n in range(1, 4):
            board.comments.append(_receipt(reconcile.GATE_NUDGE_KEY, n)["body"])
        return board, _pr(critic="APPROVE", verifier="FAIL")

    def _held_in_review(self, board):
        assert board.state == reconcile.REVIEW_LANE
        assert reconcile.held(board.card())
        assert reconcile.review_cap_park_unfinished(board.card()) == HEAD

    def _held_once(self, board):
        """Held once, In Review: the hold, the question and the blocker each
        written once, and no lane written."""
        assert board.state == reconcile.REVIEW_LANE
        assert reconcile.HOLD_LABEL in board.labels
        assert [b for b in board.comments if b.startswith("🔒 hold:")] == [STAMP]
        assert len([b for b in board.comments
                    if b.startswith(f"🚨 review-nudge-cap PR #{NUMBER} @{HEAD}:")]) == 1
        assert len(board.pr_notes) == 1
        assert board.pr_notes[0] == review_cap_question.pr_blocker(
            # _Board's age_minutes answers 999.
            **_evidence(gate_note_line=None, hours=999 / 60))

    def test_a_run_that_died_right_after_the_hold_is_finished(self):
        board, pr = self._spent_board()
        board.die_on_comment = "🚨 review-nudge-cap"
        with pytest.raises(RuntimeError):
            board.sweep(pr)
        self._held_in_review(board)
        assert board.pr_notes == []
        board.die_on_comment = None
        nudge, cmd_state, posted = board.sweep(pr)
        nudge.assert_not_called()
        cmd_state.assert_not_called()
        # The question only: the hold it died after is not written twice.
        assert len(posted) == 1, posted
        assert posted[0].startswith(f"🚨 review-nudge-cap PR #{NUMBER} @{HEAD}:")
        self._held_once(board)

    def test_a_blocker_that_did_not_post_is_posted_next_sweep_and_nothing_moves(self):
        board, pr = self._spent_board()
        board.refuse_pr_notes = 1
        board.sweep(pr)
        self._held_in_review(board)
        assert board.pr_notes == []
        _, cmd_state, posted = board.sweep(pr)
        cmd_state.assert_not_called()
        assert posted == []  # the hold and the question are not repeated
        self._held_once(board)

    def test_a_run_that_died_at_the_blocker_is_finished(self):
        board, pr = self._spent_board()
        board.die_on_pr_note = True
        with pytest.raises(RuntimeError):
            board.sweep(pr)
        self._held_in_review(board)
        board.die_on_pr_note = False
        board.sweep(pr)
        self._held_once(board)

    def test_a_held_card_is_not_touched_again(self):
        board, pr = self._spent_board()
        board.sweep(pr)
        self._held_once(board)
        assert reconcile.review_cap_park_unfinished(board.card()) == HEAD
        before = (list(board.comments), list(board.pr_notes), board.state,
                  list(board.labels))
        for _ in range(2):
            nudge, cmd_state, posted = board.sweep(pr)
            nudge.assert_not_called()
            cmd_state.assert_not_called()
            assert posted == []
        assert (board.comments, board.pr_notes, board.state,
                board.labels) == before

    def test_a_new_head_leaves_the_unfinished_park_to_the_holds_lane(self):
        board, pr = self._spent_board()
        board.refuse_pr_notes = 1
        board.sweep(pr)
        self._held_in_review(board)
        nudge, _, posted = board.sweep(_pr(head="c" * 40, critic="APPROVE",
                                          verifier="FAIL"))
        nudge.assert_not_called()
        assert posted == [] and board.pr_notes == []
        assert board.state == reconcile.REVIEW_LANE

    def test_a_persons_hold_in_review_is_not_parked(self):
        board, pr = self._spent_board()
        board.labels.append(reconcile.HOLD_LABEL)  # no stamp: a person's hold
        assert reconcile.review_cap_park_unfinished(board.card()) is None
        nudge, _, posted = board.sweep(pr)
        nudge.assert_not_called()
        assert posted == [] and board.pr_notes == []
        assert board.state == reconcile.REVIEW_LANE


# --------------------------------------------------------------------------- #
# 2. the way back the question names is the one both restarts read             #
# --------------------------------------------------------------------------- #


def _rest(login, kind, body):
    return {"user": {"login": login, "type": kind}, "body": body,
            "author_association": "MEMBER" if kind == "User" else "NONE"}


class TestAnOperatorDecisionAnswersTheBlocker:
    def _thread(self, with_blocker):
        log = _Writes().run(_card(), _pr_with())
        blocker = next(entry[2] for entry in log if entry[0] == "pr")
        thread = [_rest("someone", "User", "looking at this now")]
        if with_blocker:
            thread.append(_rest(reconcile.WORKER_REST_LOGIN, "Bot", blocker))
        thread.append(_rest("someone", "User",
                            "**Operator decision** — fix the red tests check"))
        return thread

    def test_the_decision_after_the_blocker_is_read_and_proceeds(self):
        thread = self._thread(with_blocker=True)
        decision = fix_context.operator_decision(thread, reconcile.WORKER_REST_LOGIN)
        assert decision is thread[-1]
        verdict, _ = fix_context.decision_trigger(thread, reconcile.WORKER_REST_LOGIN)
        assert verdict == fix_context.TRIGGER_PROCEED

    def test_without_the_blocker_the_decision_steers_nothing(self):
        thread = self._thread(with_blocker=False)
        assert fix_context.decision_trigger(thread, reconcile.WORKER_REST_LOGIN) == (
            fix_context.TRIGGER_SKIP, fix_context.SKIP_NO_BLOCKER)


# --------------------------------------------------------------------------- #
# 3. the question is the composer's, over the evidence the sweep gathered      #
# --------------------------------------------------------------------------- #


class TestTheQuestionIsComposed:
    def _composed(self, card, pr, **kw):
        compose = MagicMock(return_value="THE QUESTION")
        blocker = MagicMock(return_value="THE BLOCKER")
        with patch.object(reconcile.review_cap_question, "compose", compose), \
             patch.object(reconcile.review_cap_question, "pr_blocker", blocker):
            log = _Writes().run(card, pr, **kw)
        return compose, blocker, log

    def test_the_gate_budget_passes_the_evidence_and_the_hold_note(self):
        older = f"⏸️ Merge gate: declined @{'b' * 40} — an older hold"
        compose, blocker, log = self._composed(
            _card(), _pr_with(_qa(older), _qa(GATE_NOTE + "\n\nNot merged.")))
        compose.assert_called_once_with(**_evidence())
        blocker.assert_called_once_with(**_evidence())
        assert ("comment", IDENT, "THE QUESTION") in log
        assert ("pr", NUMBER, "THE BLOCKER") in log

    def test_the_review_budget_passes_no_gate_note(self):
        compose, _, _ = self._composed(
            _card(tag=reconcile.REVIEW_NUDGE_KEY), _pr_with(_qa(GATE_NOTE)),
            tag=reconcile.REVIEW_NUDGE_KEY, critic="none", verifier="none")
        compose.assert_called_once_with(**_evidence(
            tag=reconcile.REVIEW_NUDGE_KEY, critic="none", verifier="none",
            gate_note_line=None))

    def test_a_gate_note_forged_by_a_person_is_not_read(self):
        forged = {"author": {"login": "someone"}, "body": GATE_NOTE}
        compose, _, _ = self._composed(_card(), _pr_with(forged))
        assert compose.call_args.kwargs["gate_note_line"] is None

    def test_unpatched_the_question_reads_as_the_green_light_format(self):
        log = _Writes().run(_card(), _pr_with(_qa(GATE_NOTE)))
        question = log[2][2]
        assert console_escalation.problems(question) == []
        assert console_escalation.parse(question) is not None
        assert question.startswith(f"🚨 review-nudge-cap PR #{NUMBER} @{HEAD}:")
        assert question.rstrip().endswith(f"review-nudge-cap @{HEAD}")


# --------------------------------------------------------------------------- #
# 4. a cap of 0 holds on the first stale sweep                                 #
# --------------------------------------------------------------------------- #


class TestTheCapIsOffAtZero:
    def test_holds_on_the_first_stale_sweep_with_cap_zero(self, monkeypatch):
        monkeypatch.setattr(reconcile, "REVIEW_NUDGE_CAP", 0)
        board = _Board()
        compose = MagicMock(wraps=review_cap_question.compose)
        with patch.object(reconcile.review_cap_question, "compose", compose):
            nudge, cmd_state, _ = board.sweep(_pr(critic="APPROVE", verifier="FAIL"))
        nudge.assert_not_called()
        cmd_state.assert_not_called()
        assert board.state == reconcile.REVIEW_LANE
        assert reconcile.HOLD_LABEL in board.labels
        assert compose.call_args.kwargs["cap"] == 0
        assert compose.call_args.kwargs["spent"] == 0


# --------------------------------------------------------------------------- #
# 5. the contract declares no Green Light arrival; the act registry the sites #
# --------------------------------------------------------------------------- #


class TestTheLaneContractDeclaresNoPark:
    """DRE-9459: the cap writes no Green Light, so no arrival declares it, and
    the In Review entrance says a code pull request's card stays there."""

    def test_no_arrival_record_names_the_cap(self):
        assert [r for r in green_light_rows.arrivals()
                if r.get("where") == UNIT] == []
        assert not hasattr(green_light_rows, "REVIEW_CAP_SITE")

    def test_the_discovery_finds_no_park_and_the_rows_check_is_green(self):
        units = {unit for _, unit in green_light_rows.green_light_writes(str(ROOT))}
        assert UNIT not in units
        assert green_light_rows.problems() == []

    def test_the_in_review_entrance_says_the_card_stays(self):
        text = " ".join(lane_contract.lane(reconcile.REVIEW_LANE)[
            "clauses"]["entrance"]["text"].split())
        assert ("Since DRE-9459 a code pull request's card whose review "
                "re-trigger budget is spent is no longer parked in Green "
                "Light: it stays here under the sweep's `review-cap-spent` "
                "hold") in text
        # The return a card parked before DRE-9459 still makes is kept.
        assert ("only on a card the sweep parked there itself, before "
                "DRE-9459, when the review lane's re-trigger budget was "
                "spent") in text


class TestTheTwoNewCommentSitesAreDeclared:
    def _ours(self):
        doc = json.loads((ROOT / "config" / "pipeline-acts.json").read_text(encoding="utf-8"))
        return [e for e in doc["unconverted"]
                if e.get("file") == "scripts/reconcile.py"
                and e.get("anchor") in ("cmd_comment(ident, review_question)",
                                        "_post_pr_note(number, review_blocker)")]

    def test_both_are_not_an_act(self):
        ours = self._ours()
        assert len(ours) == 2, ours
        assert all(e["kind"] == "not-an-act" for e in ours), ours

    def test_the_registry_check_is_green(self):
        result = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "check_act_receipts.py")],
            capture_output=True, text=True, cwd=ROOT,
        )
        assert result.returncode == 0, result.stdout + result.stderr


# --------------------------------------------------------------------------- #
# 6. a proof record the critic sent back is the proof run's (DRE-6406)         #
# --------------------------------------------------------------------------- #

RECORD_BRANCH = f"agent/{IDENT}-proof-record"
OLD_HEAD = "b" * 40
#: What the one line the sweep prints on a sent-back record names.
OWNER = "the proof run's re-run branch owns it"


def _record(**kw):
    """`_pr`, on the card's proof-record branch."""
    pr = _pr(**kw)
    pr["headRefName"] = RECORD_BRANCH
    return pr


def _owned(out: str) -> list:
    return [line for line in out.splitlines()
            if OWNER in line and IDENT in line and f"#{NUMBER}" in line]


#: The two Question lines a proof record at the cap is asked (DRE-6841).
ACCEPT_OR_OBSERVE = ("Accept the unmet rows by operator decision, record the "
                     "event with proof-observed, or drop the record?")
START_AGAIN = ("Start the review again by hand, push the record to a new head, "
               "or drop the record?")
#: What the sweep's line ends with when it holds a proof record In Review.
HELD_LINE = "held In Review for the operator, not parked"


def _cap_question(bodies) -> str:
    """The one `🚨 review-nudge-cap` question among `bodies`."""
    asked = [b for b in bodies if b.startswith(f"🚨 {reconcile.REVIEW_NUDGE_CAP_KEY} ")]
    assert len(asked) == 1, asked
    return asked[0]


def _question_of(text: str) -> str:
    return console_escalation.parse(text).question


def _finding_of(text: str) -> str:
    return console_escalation.parse(text).finding


def _assert_held_for_the_operator(state, labels, bodies, pr_notes, head,
                                  question):
    """Held In Review under the sweep's own `review-cap-spent` stamp on
    `head`, with the proof-record question on the card and its blocker on
    the pull request — never parked in Green Light, never the CEO's."""
    assert state == reconcile.REVIEW_LANE
    assert reconcile.HOLD_LABEL in labels
    stamp = hold.read_stamp(list(bodies))
    assert stamp["reason"] == "review-cap-spent" and stamp["at"] == head
    asked = _cap_question(bodies)
    assert console_escalation.problems(asked) == []
    assert _question_of(asked) == question
    assert len(pr_notes) == 1
    assert pr_notes[0].startswith(f"{fix_context.BLOCKER_PREFIX} ")
    assert _question_of(pr_notes[0]) == question
    for text in (asked, pr_notes[0]):
        assert "only the CEO can make" not in text
        assert "CEO" not in text


class TestASentBackProofRecordIsTheProofRuns:
    """The sweep stands down on a proof record whose critic verdict at the
    head is exactly REQUEST_CHANGES: no nudge, no receipt, no hold, no
    question, no park — one line per pass naming whose it is."""

    def test_four_sweeps_past_the_window_write_nothing(self, capsys):
        board = _Board()
        pr = _record(critic="REQUEST_CHANGES")
        for _ in range(4):
            nudge, cmd_state, posted = board.sweep(pr)
            out = capsys.readouterr().out
            nudge.assert_not_called()
            cmd_state.assert_not_called()
            assert posted == [], posted
            assert board.comments == [] and board.pr_notes == []
            assert board.labels == []
            assert board.state == reconcile.REVIEW_LANE
            assert len(_owned(out)) == 1, out

    def test_a_verdict_from_an_earlier_head_still_gets_the_review_nudge(self, capsys):
        board = _Board()
        pr = _record(critic="REQUEST_CHANGES", reviewed=OLD_HEAD)
        nudge, _, posted = board.sweep(pr)
        nudge.assert_called_once_with(reconcile.review_workflow(), NUMBER)
        assert len(posted) == 1, posted
        assert f"{reconcile.REVIEW_NUDGE_KEY} @{HEAD} (1/3)" in posted[0]
        assert _owned(capsys.readouterr().out) == []

    def test_no_verdict_at_all_still_reaches_the_operator_held_in_review(
            self, capsys):
        # DRE-5643's shape: the critic never answered on this head. The
        # backstop is how that reaches a person, and it stays — the operator,
        # with the card held In Review (DRE-6841).
        board = _Board()
        pr = _record()
        for n in (1, 2, 3):
            _, _, posted = board.sweep(pr)
            assert f"{reconcile.REVIEW_NUDGE_KEY} @{HEAD} ({n}/3)" in posted[0]
        _, cmd_state, _ = board.sweep(pr)
        cmd_state.assert_not_called()
        _assert_held_for_the_operator(board.state, board.labels, board.comments,
                                      board.pr_notes, HEAD, START_AGAIN)
        assert HELD_LINE in capsys.readouterr().out

    def test_an_approve_at_the_head_is_the_merge_gates_as_today(self):
        board = _Board()
        nudge, _, posted = board.sweep(_record(critic="APPROVE"))
        nudge.assert_called_once_with(reconcile.gate_workflow(), NUMBER)
        assert f"{reconcile.GATE_NUDGE_KEY} @{HEAD} (1/3)" in posted[0]

    def test_a_code_pull_request_sent_back_is_still_nudged(self):
        board = _Board()
        nudge, _, posted = board.sweep(_pr(critic="REQUEST_CHANGES"))
        nudge.assert_called_once_with(reconcile.gate_workflow(), NUMBER)
        assert f"{reconcile.GATE_NUDGE_KEY} @{HEAD} (1/3)" in posted[0]


def _held_card():
    """In Review under the sweep's own review-cap stamp on HEAD — a park
    that stopped after its hold."""
    return _card(labels=(reconcile.HOLD_LABEL,),
                 extra=[{"body": STAMP, "createdAt": "2026-09-30T01:00:00Z"}])


class TestTheParkItselfStandsDown:
    def test_a_held_record_sent_back_at_the_head_writes_nothing(self, capsys):
        pr = {**_pr_with(), "headRefName": RECORD_BRANCH}
        log = _Writes().run(_held_card(), pr, critic="REQUEST_CHANGES")
        assert log == []
        assert len(_owned(capsys.readouterr().out)) == 1

    def test_an_unheld_record_sent_back_writes_nothing_either(self):
        pr = {**_pr_with(), "headRefName": RECORD_BRANCH}
        assert _Writes().run(_card(), pr, critic="REQUEST_CHANGES") == []

    def test_a_code_pull_request_on_the_same_path_is_still_asked(self):
        pr = {**_pr_with(), "headRefName": f"agent/{IDENT}-build"}
        log = _Writes().run(_held_card(), pr, critic="REQUEST_CHANGES")
        assert [entry[0] for entry in log] == ["comment", "pr"], log
        assert ("pr", NUMBER) == log[-1][:2]

    def test_a_record_with_no_verdict_at_its_head_is_held_in_review(self):
        pr = {**_pr_with(), "headRefName": RECORD_BRANCH}
        log = _Writes().run(_held_card(), pr, tag=reconcile.REVIEW_NUDGE_KEY,
                            critic=f"REQUEST_CHANGES from earlier head {OLD_HEAD[:7]}")
        assert [entry[0] for entry in log] == ["comment", "pr"], log
        assert _question_of(log[0][2]) == START_AGAIN
        assert _question_of(log[1][2]) == START_AGAIN

    def test_the_held_card_path_of_the_sweep_does_not_finish_the_park(self, capsys):
        board = _Board()
        board.labels.append(reconcile.HOLD_LABEL)
        board.comments.append(STAMP)
        assert reconcile.review_cap_park_unfinished(board.card()) == HEAD
        nudge, cmd_state, posted = board.sweep(_record(critic="REQUEST_CHANGES"))
        nudge.assert_not_called()
        cmd_state.assert_not_called()
        assert posted == [] and board.pr_notes == []
        assert board.state == reconcile.REVIEW_LANE
        assert len(_owned(capsys.readouterr().out)) == 1


# --------------------------------------------------------------------------- #
# 7. an approved record the gate declined as not proven is the proof run's     #
#    (DRE-6650) — DRE-6042 and DRE-6364 replayed as the sweep parked them      #
# --------------------------------------------------------------------------- #

FIXTURES = ROOT / "tests" / "fixtures" / "green-light-2026-10-10"
#: What the stand-down line names for the gate's trigger.
NOT_PROVEN_TRIGGER = "the gate's not-proven decline"


def _fixture(card: str) -> dict:
    return json.loads((FIXTURES / f"{card.lower()}.json").read_text(encoding="utf-8"))


def _without_the_decline_at_the_head(pr: dict) -> dict:
    """The fixture's pull request with the gate's decline note at its head
    removed; the notes on earlier heads stay."""
    note = f"⏸️ {reconcile.GATE_HOLD_NOTE_MARKER} @{pr['headRefOid']} "
    return {**pr, "comments": [c for c in pr["comments"]
                               if not c["body"].startswith(note)]}


def _replay(monkeypatch, doc: dict, *, pr: dict | None = None, carried=False,
            receipts=True):
    """The review-lane branch of main() over `doc` as it stood at `as_of`:
    the card's own thread, its labels, In Review, and its record pull request.
    `carried` stubs verdict_bound True — the carry itself is DRE-2340's.
    `receipts=False` drops the card's gate-nudge receipts, so the budget is
    unspent."""
    import test_review_lane_nudge_cap as nudge_cap

    monkeypatch.setattr(nudge_cap, "IDENT", doc["card"])
    monkeypatch.setattr(reconcile, "REPO_SLUG", doc["pr"]["url"].split("/")[4])
    board = _Board()
    board.labels = list(doc["labels"])
    spend = f"🧹 Reconcile: {reconcile.GATE_NUDGE_KEY} @"
    board.comments = [c["body"] for c in doc["comments"]
                      if receipts or not c["body"].startswith(spend)]
    pr = json.loads(json.dumps(pr or doc["pr"]))
    applied = MagicMock(wraps=hold.apply)
    bound = (patch.object(reconcile, "verdict_bound", return_value=True)
             if carried else contextlib.nullcontext())
    with bound, patch.object(hold, "apply", applied):
        tag, _, _ = reconcile.review_standing(pr)
        spent = reconcile.review_nudges_spent(board.card(), tag, pr["headRefOid"])
        nudge, cmd_state, posted = board.sweep(pr)
    return board, applied, nudge, posted, (tag, spent)


def _record_owned(out: str, doc: dict) -> list:
    return [line for line in out.splitlines()
            if OWNER in line and doc["card"] in line
            and f"#{doc['pr']['number']}" in line and NOT_PROVEN_TRIGGER in line]


class TestTheFixturesAreTheContractsShape:
    @pytest.mark.parametrize("card", ["DRE-6042", "DRE-6364"])
    def test_the_keys_the_six_card_replay_reads(self, card):
        doc = _fixture(card)
        assert doc["card"] == card
        assert doc["arrival"] == "review-cap" and doc["for"] == "proof-run"
        assert doc["as_of"].endswith("Z") and doc["lane"] == reconcile.REVIEW_LANE
        assert all(set(row) == {"body", "authored_by_pipeline", "created_at"}
                   for row in doc["comments"])
        pr = doc["pr"]
        assert {"number", "url", "headRefName", "headRefOid", "createdAt",
                "isDraft", "state", "comments", "statusCheckRollup",
                "files"} <= set(pr)
        assert pr["state"] == "OPEN" and pr["isDraft"] is False
        assert {"headRefOid", "state", "isDraft", "statusCheckRollup"} <= set(doc["rebuilt"])
        assert set(doc["rebuilt"]) <= set(pr)


class TestAnApprovedRecordTheGateDeclinedIsTheProofRuns:
    """At the spent cap, both cards parked on 2026-10-10. Neither question
    was the CEO's: the gate's not-proven decline at the head is the proof
    run's re-run branch's trigger (DRE-6488)."""

    @pytest.mark.parametrize("card, carried", [("DRE-6042", False),
                                               ("DRE-6364", True)])
    def test_the_sweep_holds_nothing_asks_nothing_and_parks_nothing(
            self, monkeypatch, capsys, card, carried):
        doc = _fixture(card)
        board, applied, nudge, posted, (tag, spent) = _replay(
            monkeypatch, doc, carried=carried)
        assert tag == reconcile.GATE_NUDGE_KEY
        assert spent >= reconcile.REVIEW_NUDGE_CAP
        applied.assert_not_called()
        nudge.assert_not_called()
        assert [b for b in posted if reconcile.REVIEW_NUDGE_CAP_KEY in b] == []
        assert posted == [] and board.pr_notes == []
        assert board.state == reconcile.REVIEW_LANE
        assert reconcile.HOLD_LABEL not in board.labels
        assert len(_record_owned(capsys.readouterr().out, doc)) == 1

    def test_the_approve_on_dre_6364_is_carried_not_written_at_the_head(self):
        # The difference between the two replays: the verdict line names an
        # earlier head, and the receipt string says so — never tested by prefix.
        pr = _fixture("DRE-6364")["pr"]
        critic = reconcile.standing_verdict(
            reconcile.critic_comments(pr), reconcile.merge_gate.CRITIC_MARKER,
            pr["headRefOid"])
        assert critic == "APPROVE from earlier head 2ae86ef"

    @pytest.mark.parametrize("card, carried", [("DRE-6042", False),
                                               ("DRE-6364", True)])
    def test_with_the_decline_removed_the_cap_still_holds_in_review(
            self, monkeypatch, capsys, card, carried):
        doc = _fixture(card)
        board, applied, _, posted, _ = _replay(
            monkeypatch, doc, pr=_without_the_decline_at_the_head(doc["pr"]),
            carried=carried)
        head = doc["pr"]["headRefOid"]
        applied.assert_called_once_with(doc["card"], "review-cap-spent", head,
                                        "reconcile.py")
        assert len([b for b in posted if b.startswith(
            f"🚨 {reconcile.REVIEW_NUDGE_CAP_KEY} PR #{doc['pr']['number']} @{head}:")]) == 1
        _assert_held_for_the_operator(board.state, board.labels, posted,
                                      board.pr_notes, head, START_AGAIN)
        out = capsys.readouterr().out
        assert _record_owned(out, doc) == []
        assert HELD_LINE in out

    @pytest.mark.parametrize("card, carried", [("DRE-6042", False),
                                               ("DRE-6364", True)])
    def test_with_the_decline_removed_the_gate_is_still_nudged(
            self, monkeypatch, card, carried):
        doc = _fixture(card)
        _, applied, nudge, posted, _ = _replay(
            monkeypatch, doc, pr=_without_the_decline_at_the_head(doc["pr"]),
            carried=carried, receipts=False)
        nudge.assert_called_once_with(reconcile.gate_workflow(), doc["pr"]["number"])
        assert f"{reconcile.GATE_NUDGE_KEY} @{doc['pr']['headRefOid']} (1/3)" in posted[0]
        applied.assert_not_called()

    def test_a_decline_for_another_reason_at_the_head_still_holds_in_review(
            self, monkeypatch):
        doc = _fixture("DRE-6042")
        pr = _without_the_decline_at_the_head(doc["pr"])
        note = (f"⏸️ {reconcile.GATE_HOLD_NOTE_MARKER} @{pr['headRefOid']} — "
                "required check tests concluded failure")
        pr["comments"].append({**doc["pr"]["comments"][-1], "body": note})
        board, applied, _, posted, _ = _replay(monkeypatch, doc, pr=pr)
        applied.assert_called_once()
        _assert_held_for_the_operator(board.state, board.labels, posted,
                                      board.pr_notes, pr["headRefOid"],
                                      START_AGAIN)
        assert note in _finding_of(_cap_question(posted))

    def test_a_decline_by_another_login_still_holds_in_review(self, monkeypatch):
        doc = _fixture("DRE-6042")
        pr = json.loads(json.dumps(doc["pr"]))
        pr["comments"][-1]["author"] = {"login": "someone"}
        board, applied, _, posted, _ = _replay(monkeypatch, doc, pr=pr)
        applied.assert_called_once()
        _assert_held_for_the_operator(board.state, board.labels, posted,
                                      board.pr_notes, pr["headRefOid"],
                                      START_AGAIN)

    def test_an_approve_not_bound_to_the_head_is_the_reviews_and_holds_in_review(
            self, monkeypatch, capsys):
        # DRE-6364 with no carry: the APPROVE names an earlier head, so the
        # review budget is spent and the decline at the head does not stand
        # the sweep down.
        doc = _fixture("DRE-6364")
        review = f"🧹 Reconcile: {reconcile.REVIEW_NUDGE_KEY} @{doc['pr']['headRefOid']}"
        doc["comments"] += [{"body": f"{review} ({n}/3) — re-triggered.",
                             "authored_by_pipeline": True,
                             "created_at": doc["as_of"]} for n in (1, 2, 3)]
        board, applied, _, posted, (tag, _) = _replay(monkeypatch, doc)
        assert tag == reconcile.REVIEW_NUDGE_KEY
        applied.assert_called_once()
        head = doc["pr"]["headRefOid"]
        _assert_held_for_the_operator(board.state, board.labels, posted,
                                      board.pr_notes, head, START_AGAIN)
        assert f"no critic verdict at {head[:7]}" in _finding_of(
            _cap_question(posted))
        assert _record_owned(capsys.readouterr().out, doc) == []

    def test_the_park_itself_stands_down_on_the_declined_record(self, capsys):
        doc = _fixture("DRE-6042")
        pr = doc["pr"]
        card = {**_card(), "identifier": doc["card"]}
        log = _Writes().run(card, pr, tag=reconcile.GATE_NUDGE_KEY,
                            critic="APPROVE", verifier="none")
        assert log == []
        assert len(_record_owned(capsys.readouterr().out, doc)) == 1

    def test_the_sent_back_line_names_the_critics_trigger(self, capsys):
        pr = {**_pr_with(), "headRefName": RECORD_BRANCH}
        _Writes().run(_card(), pr, critic="REQUEST_CHANGES")
        line = _owned(capsys.readouterr().out)[0]
        assert "the critic's send-back" in line and NOT_PROVEN_TRIGGER in line


# --------------------------------------------------------------------------- #
# 8. every other proof record at the cap is held In Review for the operator    #
#    (DRE-6841) — DRE-6364's #844 replayed with its critic verdict removed     #
# --------------------------------------------------------------------------- #

#: What a gate hold note opens with, after its badge.
GATE_NOTE_OPENING = f"⏸️ {reconcile.GATE_HOLD_NOTE_MARKER} @"


def _pr_844(*, notes=True, branch=None) -> dict:
    """DRE-6364's record pull request #844 with the critic's verdicts removed,
    in memory: three gate-nudge re-triggers declined `proof record not
    proven`, and no verdict bound to the head. `notes=False` removes the
    gate's hold notes as well; `branch` puts the pull request on another
    head branch."""
    pr = json.loads(json.dumps(_fixture("DRE-6364")["pr"]))
    pr["comments"] = [
        c for c in pr["comments"]
        if not c["body"].startswith("🔎 QA Critic")
        and (notes or not c["body"].startswith(GATE_NOTE_OPENING))]
    if branch:
        pr["headRefName"] = branch
    return pr


def _card_6364(**over) -> dict:
    """DRE-6364 as it stood at `as_of`: In Review, its labels and thread."""
    doc = _fixture("DRE-6364")
    card = {
        "identifier": doc["card"],
        "state": {"name": reconcile.REVIEW_LANE},
        "labels": {"nodes": [{"name": n} for n in doc["labels"]]},
        # The API's order — newest first; window_nodes reverses it.
        "comments": {"nodes": [{"body": c["body"], "createdAt": c["created_at"]}
                               for c in reversed(doc["comments"])]},
    }
    card.update(over)
    return card


def _replay_844(pr: dict, card: dict | None = None) -> list:
    """`hand_review_nudge_to_person` over #844 on its gate-nudge budget,
    with the verdicts read off the pull request as the sweep reads them."""
    head = pr["headRefOid"]
    critic = reconcile.standing_verdict(
        reconcile.critic_comments(pr), reconcile.merge_gate.CRITIC_MARKER, head)
    verifier = reconcile.standing_verdict(
        reconcile.verifier_comments(pr), reconcile.merge_gate.VERIFIER_MARKER, head)
    return _Writes().run(card or _card_6364(), pr, tag=reconcile.GATE_NUDGE_KEY,
                         critic=critic, verifier=verifier)


def _lane_writes(log) -> list:
    return [entry for entry in log if entry[0] in ("advance", "state")]


def _written(log) -> list:
    """Every body the replay wrote, on the card and on the pull request."""
    return [entry[-1] for entry in log if entry[0] in ("comment", "pr")]


class TestAProofRecordAtTheCapIsHeldInReview:
    def test_the_replay_holds_asks_the_operator_and_moves_nothing(self, capsys):
        pr = _pr_844()
        assert reconcile.critic_comments(pr) == []
        log = _replay_844(pr)
        head = pr["headRefOid"]
        assert [entry[0] for entry in log] == ["label", "comment", "comment",
                                               "pr"], log
        assert log[0] == ("label", "DRE-6364", reconcile.HOLD_LABEL)
        assert hold.read_stamp([log[1][2]])["reason"] == "review-cap-spent"
        assert hold.read_stamp([log[1][2]])["at"] == head
        assert _lane_writes(log) == []
        assert not [e for e in log if "Green Light" in e[2:]]
        out = capsys.readouterr().out
        assert (f"review-nudge: DRE-6364 PR #844 is a proof record at the cap — "
                f"{HELD_LINE}") in out

    def test_the_question_quotes_the_not_proven_decline(self):
        pr = _pr_844()
        log = _replay_844(pr)
        question, blocker = log[2][2], log[3][2]
        assert console_escalation.problems(question) == []
        esc = console_escalation.parse(question)
        assert esc.question == ACCEPT_OR_OBSERVE
        assert esc.recommendation and esc.why
        assert "proof record not proven" in esc.finding
        assert reconcile.gate_hold_note_line(pr) in esc.finding
        assert "critic none, verifier none" in esc.finding
        assert console_escalation.parse(blocker) == esc
        assert blocker.startswith(f"{fix_context.BLOCKER_PREFIX} ")

    def test_with_the_notes_removed_too_it_asks_to_start_again(self, capsys):
        pr = _pr_844(notes=False)
        assert reconcile.gate_hold_note_line(pr) is None
        log = _replay_844(pr)
        head = pr["headRefOid"]
        assert [entry[0] for entry in log] == ["label", "comment", "comment",
                                               "pr"], log
        assert _lane_writes(log) == []
        esc = console_escalation.parse(log[2][2])
        assert esc.question == START_AGAIN
        assert f"no critic verdict at {head[:7]}" in esc.finding
        assert HELD_LINE in capsys.readouterr().out

    @pytest.mark.parametrize("notes", [True, False])
    def test_nothing_written_on_the_record_asks_the_ceo(self, notes):
        for body in _written(_replay_844(_pr_844(notes=notes))):
            assert "only the CEO can make" not in body
            assert "CEO" not in body

    def test_the_same_replay_on_a_code_branch_is_held_with_the_code_question(
            self, capsys):
        # DRE-9459: held In Review like the record, with the code question.
        pr = _pr_844(branch="agent/DRE-6364-fix")
        log = _replay_844(pr)
        assert [entry[0] for entry in log] == ["label", "comment", "comment",
                                               "pr"], log
        assert _lane_writes(log) == []
        evidence = dict(card="DRE-6364", pr_number=844, head=pr["headRefOid"],
                        tag=reconcile.GATE_NUDGE_KEY, critic="none",
                        verifier="none", spent=3, hours=375 / 60,
                        gate_note_line=reconcile.gate_hold_note_line(pr), cap=3)
        assert log[2][2] == review_cap_question.compose(**evidence)
        assert log[3][2] == review_cap_question.pr_blocker(**evidence)
        for body in _written(log):
            assert "Green Light" not in body and "CEO" not in body
        out = capsys.readouterr().out
        assert (f"review-nudge: DRE-6364 PR #844 is a code pull request at the "
                f"cap — {HELD_LINE}") in out

    def test_a_second_sweep_over_the_held_record_writes_nothing(self, capsys):
        pr = _pr_844()
        first = _replay_844(pr)
        bodies = [entry[2] for entry in first if entry[0] == "comment"]
        blocker = next(entry[2] for entry in first if entry[0] == "pr")
        doc = _fixture("DRE-6364")
        held = _card_6364(labels={"nodes": [
            {"name": n} for n in doc["labels"] + [reconcile.HOLD_LABEL]]})
        held["comments"]["nodes"] = [
            {"body": b, "createdAt": "2026-10-10T10:00:00Z"}
            for b in reversed(bodies)] + held["comments"]["nodes"]
        again = {**pr, "comments": pr["comments"] + [_worker(blocker)]}
        capsys.readouterr()
        # The held-card path finds it — the stamp is live and the card is In
        # Review — and the park itself reads it as finished.
        assert reconcile.review_cap_park_unfinished(held) == pr["headRefOid"]
        assert _replay_844(again, held) == []
        assert (f"review-nudge: DRE-6364 already held and asked for "
                f"{pr['headRefOid']} — not repeating") in capsys.readouterr().out

    def test_a_lifted_label_on_the_held_record_is_re_held_not_parked(self):
        pr = _pr_844()
        first = _replay_844(pr)
        bodies = [entry[2] for entry in first if entry[0] == "comment"]
        blocker = next(entry[2] for entry in first if entry[0] == "pr")
        back = _card_6364()
        back["comments"]["nodes"] = [
            {"body": b, "createdAt": "2026-10-10T10:00:00Z"}
            for b in reversed(bodies)] + back["comments"]["nodes"]
        log = _replay_844({**pr, "comments": pr["comments"] + [_worker(blocker)]},
                          back)
        assert [entry[0] for entry in log] == ["label", "comment"], log

    def test_the_fixture_is_read_never_written(self):
        path = FIXTURES / "dre-6364.json"
        before = path.read_bytes()
        _replay_844(_pr_844(notes=False))
        assert path.read_bytes() == before
        assert reconcile.critic_comments(_fixture("DRE-6364")["pr"])


class TestTheWholeSweepLeavesAHeldRecordAlone:
    def test_the_held_card_path_writes_nothing_on_the_next_sweeps(self, capsys):
        board = _Board()
        pr = _record()
        for _ in range(4):
            board.sweep(pr)
        _assert_held_for_the_operator(board.state, board.labels, board.comments,
                                      board.pr_notes, HEAD, START_AGAIN)
        assert reconcile.review_cap_park_unfinished(board.card()) == HEAD
        before = (list(board.comments), list(board.pr_notes), board.state,
                  list(board.labels))
        capsys.readouterr()
        for _ in range(2):
            nudge, cmd_state, posted = board.sweep(pr)
            nudge.assert_not_called()
            cmd_state.assert_not_called()
            assert posted == []
        assert (board.comments, board.pr_notes, board.state,
                board.labels) == before
        assert "not repeating" in capsys.readouterr().out

    def test_a_blocker_that_did_not_post_is_posted_next_sweep_still_in_review(self):
        board = _Board()
        pr = _record()
        for _ in range(3):
            board.sweep(pr)
        board.refuse_pr_notes = 1
        board.sweep(pr)
        assert board.state == reconcile.REVIEW_LANE and board.pr_notes == []
        _, _, posted = board.sweep(pr)
        assert posted == []  # the hold and the question are not repeated
        _assert_held_for_the_operator(board.state, board.labels, board.comments,
                                      board.pr_notes, HEAD, START_AGAIN)


class TestTheSweepReadsTheDispatchersReader:
    def test_one_reader_of_the_note_and_the_old_name_is_gone(self):
        import proof_dispatch

        source = (ROOT / "scripts" / "reconcile.py").read_text(encoding="utf-8")
        assert "proof_dispatch.not_proven_at(" in source
        assert "proof_record_sent_back" not in source
        assert not hasattr(proof_dispatch, "_not_proven_at")


# --------------------------------------------------------------------------- #
# 9. a code card held at the cap takes no WIP slot                             #
# --------------------------------------------------------------------------- #


def _held_code_card(identifier: str) -> dict:
    """A code card the sweep held In Review at the cap, as the board reads it."""
    board = _Board()
    pr = _pr(critic="APPROVE", verifier="FAIL")
    for _ in range(4):
        board.sweep(pr)
    assert board.state == reconcile.REVIEW_LANE
    assert reconcile.HOLD_LABEL in board.labels
    return {**board.card(), "identifier": identifier, "title": "feat: a code card"}


class TestAHeldCodeCardTakesNoWipSlot:
    """In Green Light the card was outside `active_cards()` and cost no slot.
    Held In Review it is inside, and nothing is dispatched for it until a
    person pushes a new head — so it must not count (DRE-9459, DRE-3385)."""

    def test_the_held_card_does_not_count(self):
        card = _held_code_card(IDENT)
        assert card["state"]["name"] in reconcile.SWEEP_STATES
        assert not reconcile.counts_against_wip(card)
        assert reconcile.wip_count([card]) == 0

    def test_the_same_card_before_the_cap_still_counts(self):
        board = _Board()
        board.sweep(_pr(critic="APPROVE", verifier="FAIL"))
        assert reconcile.HOLD_LABEL not in board.labels
        assert reconcile.wip_count([board.card()]) == 1

    def test_a_held_card_whose_stamp_is_another_reason_still_counts(self):
        """Narrow: only the cap's reason frees the slot, never any hold."""
        card = _held_code_card(IDENT)
        bodies = [n["body"].replace("reason=review-cap-spent", "reason=manual")
                  for n in card["comments"]["nodes"]]
        card["comments"] = {"nodes": [{"body": b} for b in bodies]}
        assert reconcile.wip_count([card]) == 1

    def test_a_person_hold_with_no_stamp_still_counts(self):
        card = _card(labels=(reconcile.HOLD_LABEL,))
        assert reconcile.wip_count([card]) == 1

    def test_eight_held_cards_do_not_starve_promotion(self, monkeypatch):
        """The failure the cap's move would have caused: eight cards held at
        the cap at a MAX_WIP of eight, and the FLEET card behind them still
        promotes."""
        import test_operator_card_promotion as promo

        held = [_held_code_card(f"DRE-{n}") for n in range(100, 108)]
        counted = reconcile.wip_count(held)
        assert counted == 0
        monkeypatch.setattr(reconcile, "MAX_WIP", 8)
        board = promo._Board(promo._card(comments=[promo.FLEET]))
        assert board.promote(active_count=counted) == 1

    def test_the_sweep_budgets_promotion_without_the_held_card(self):
        working = {**_held_code_card("DRE-1"), "labels": {"nodes": []},
                   "comments": {"nodes": []}}
        cards = [working, _held_code_card("DRE-2")]
        mocks = {
            "active_cards": MagicMock(return_value=cards),
            "close_finished_epics": MagicMock(),
            "promote_ready": MagicMock(return_value=0),
        }
        with patch.multiple(reconcile, **mocks):
            reconcile.main(promote_only=True)
        mocks["promote_ready"].assert_called_once_with(active_count=1)


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
