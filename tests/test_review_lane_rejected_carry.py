"""A branch the merge gate holds for a closed pull request's rejected work goes
to the operator on the first sweep, with no re-trigger spent (DRE-10802).

DRE-10779 makes the gate hold a branch that carries work the critic rejected
on a pull request closed without merging, under a stack note bound to the
head: `⏸️ Merge gate: held @<head> for <#list> until the rejected commits are
fixed or dropped — <reason>`. Only a new head clears that hold, and a gate
re-trigger on the same head reads the same commits and holds again. So the
review lane recognizes the note (`reconcile.rejected_carry_hold`), spends no
re-trigger on it, and holds the card for the operator on the first sweep that
sees it — the review cap's own hold, asked through
`review_cap_question.compose_rejected_carry` and `pr_blocker_rejected_carry`.

The sweep is driven the way tests/test_review_lane_nudge_cap.py drives it:
the real `main()` over a board that remembers what each sweep wrote.

Run: cd bureau-pipeline && python3 -m pytest tests/test_review_lane_rejected_carry.py -v
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/agent-bureau")
os.environ.setdefault("REPO_SLUG", "agent-bureau")
os.environ.setdefault("GH_TOKEN", "x")

import console_escalation as ce  # noqa: E402
import fix_context  # noqa: E402
import reconcile  # noqa: E402
import review_cap_question as rcq  # noqa: E402
from test_review_lane_nudge_cap import (  # noqa: E402
    HEAD,
    IDENT,
    OLD_HEAD,
    VERDICT_MARKERS,
    _Board,
    _cap_notices,
    _clean_failure_state,  # noqa: F401 — the autouse fixture, used here too
    _pr,
    _qa,
    _stamps,
)

READING = "the critic sent it back at its final head"


def _reason(closed=(348,), open_blockers=()):
    """The ` — <reason>` the gate writes after its stack mark, in
    `merge_gate`'s own words (DRE-4103, DRE-10779): the open pull requests
    whose unapproved work the branch carries, then the rejected ones, each
    rejected one named `#<n> (closed without merging)`."""
    parts = []
    if open_blockers:
        named = "; ".join(f"#{n} — not yet approved" for n in open_blockers)
        parts.append(
            "this branch also carries other open pull requests, and merging "
            f"it would land their work in the base unapproved: {named}. "
            "Holding until each of them is approved or has merged on its own "
            "(DRE-4103)")
    if closed:
        named = "; ".join(f"#{n} (closed without merging) — {READING}"
                          for n in closed)
        parts.append(
            "this branch carries work the critic rejected on another pull "
            "request that has not merged, and merging it would land that work "
            f"in the base: {named}. Holding until each is cleared (DRE-10779)")
    return " ".join(parts)


REASON = _reason()

#: The live reader, kept before the fixture below stands in for it.
_REAL_STATE_READ = getattr(reconcile, "carried_pr_state", None)


@pytest.fixture(autouse=True)
def pr_states(monkeypatch):
    """What GitHub answers for each pull request a note names: closed without
    merging unless a test says otherwise. An exception is raised as the read's
    failure. `asked` is every number read, in order."""
    states = {348: "CLOSED", 350: "CLOSED"}
    asked: list[int] = []

    def read(number):
        asked.append(number)
        state = states[number]
        if isinstance(state, Exception):
            raise state
        return state

    monkeypatch.setattr(reconcile, "carried_pr_state", read, raising=False)
    return SimpleNamespace(states=states, asked=asked)


def _closed_note(at=HEAD, numbers=(348,), reason=None):
    """The gate's closed-form stack note, its marker off the gate's own
    `stack_mark` so the two cannot drift apart (DRE-10779). Its reason names
    every listed pull request closed without merging unless a test says
    otherwise."""
    mark = reconcile.merge_gate.stack_mark(numbers, True, at)
    return f"⏸️ {mark} — {_reason(closed=numbers) if reason is None else reason}"


def _open_note(numbers=(348,)):
    mark = reconcile.merge_gate.stack_mark(numbers, False, HEAD)
    return f"⏸️ {mark} — {REASON}"


def _carry_pr(note=None, author=None):
    """APPROVE bound to the head, and the gate's stack note on the thread."""
    pr = _pr(critic="APPROVE")
    body = note if note is not None else _closed_note()
    if author is None:
        pr["comments"].append(_qa(body))
    else:
        pr["comments"].append({"author": {"login": author}, "body": body})
    return pr


def _field(text: str, prefix: str) -> str:
    line = next(ln for ln in text.split("\n") if ln.startswith(prefix))
    return line[len(prefix):].strip()


def _gate_receipts(bodies):
    return [b for b in bodies if f"{reconcile.GATE_NUDGE_KEY} @" in b
            and "re-triggered" in b]


# --------------------------------------------------------------------------- #
# the reader                                                                   #
# --------------------------------------------------------------------------- #


class TestTheReader:
    def test_the_closed_form_at_the_head_is_read(self):
        assert reconcile.rejected_carry_hold(_carry_pr()) == _closed_note()

    def test_a_list_of_two_is_read(self):
        note = _closed_note(numbers=(348, 350))
        assert "for #348, #350 until" in note
        assert reconcile.rejected_carry_hold(_carry_pr(note)) == note

    def test_the_first_line_alone_is_answered(self):
        pr = _carry_pr(_closed_note() + "\n\nNot merged.")
        assert reconcile.rejected_carry_hold(pr) == _closed_note()

    def test_an_older_head_is_not_this_hold(self):
        assert reconcile.rejected_carry_hold(
            _carry_pr(_closed_note(at=OLD_HEAD))) is None

    def test_the_open_form_is_not_this_hold(self):
        assert reconcile.rejected_carry_hold(_carry_pr(_open_note())) is None

    def test_a_person_quoting_the_note_is_not_the_note(self):
        assert reconcile.rejected_carry_hold(
            _carry_pr(author="someone")) is None

    def test_the_worker_bot_quoting_the_note_is_not_the_note(self):
        assert reconcile.rejected_carry_hold(
            _carry_pr(author=reconcile.WORKER_BOT_LOGIN)) is None

    def test_the_note_below_another_first_line_is_not_the_note(self):
        pr = _carry_pr(f"Quoting the gate:\n{_closed_note()}")
        assert reconcile.rejected_carry_hold(pr) is None

    def test_another_hold_note_is_not_this_hold(self):
        pr = _carry_pr(f"⏸️ Merge gate: declined @{HEAD} — required check "
                       "tests concluded failure")
        assert reconcile.rejected_carry_hold(pr) is None

    def test_no_head_is_not_this_hold(self):
        pr = _carry_pr()
        pr["headRefOid"] = ""
        assert reconcile.rejected_carry_hold(pr) is None

    def test_the_newest_note_is_the_one_read(self):
        pr = _carry_pr(_closed_note(at=HEAD))
        pr["comments"].append(_qa(_closed_note(at=OLD_HEAD)))
        assert reconcile.rejected_carry_hold(pr) is None

    def test_a_reopened_pull_request_is_not_this_hold(self, pr_states):
        # The order gate_note.post_once leaves (DRE-10779): the open form
        # first, the closed form at the same head once #348 is closed, and
        # nothing written on the reopen — the open-form note already stands,
        # so the closed form stays the newest. The pull request's own state
        # is what says the hold went.
        pr = _carry_pr(_open_note())
        pr["comments"].append(_qa(_closed_note()))
        assert reconcile.rejected_carry_hold(pr) == _closed_note()
        pr_states.states[348] = "OPEN"
        assert reconcile.rejected_carry_hold(pr) is None

    def test_a_pull_request_merged_since_is_not_this_hold(self, pr_states):
        pr_states.states[348] = "MERGED"
        assert reconcile.rejected_carry_hold(_carry_pr()) is None

    def test_one_of_two_named_closed_still_closed_is_this_hold(
            self, pr_states):
        note = _closed_note(numbers=(348, 350))
        assert "#350 (closed without merging)" in note
        pr_states.states[348] = "OPEN"
        assert reconcile.rejected_carry_hold(_carry_pr(note)) == note
        pr_states.states[350] = "OPEN"
        assert reconcile.rejected_carry_hold(_carry_pr(note)) is None

    def test_a_closed_pull_request_the_note_holds_open_is_not_this_hold(
            self, pr_states):
        # #350 is held under DRE-4103 — open and unapproved when the gate
        # wrote the note — and #348 is the rejected one, closed. #348
        # reopened and #350 closed unmerged: nothing rejected and closed is
        # left, so the hold the note names no longer stands, and #350 is
        # never read.
        note = _closed_note(numbers=(348, 350),
                            reason=_reason(closed=(348,), open_blockers=(350,)))
        pr_states.states[348] = "OPEN"
        pr_states.states[350] = "CLOSED"
        assert reconcile.rejected_carry_hold(_carry_pr(note)) is None
        assert pr_states.asked == [348]

    def test_only_the_pull_requests_named_closed_are_read(self, pr_states):
        note = _closed_note(numbers=(348, 350),
                            reason=_reason(closed=(350,), open_blockers=(348,)))
        assert reconcile.rejected_carry_hold(_carry_pr(note)) == note
        assert pr_states.asked == [350]

    def test_a_reason_naming_none_closed_reads_the_whole_list(self, pr_states):
        # An unreadable reason never lifts a real hold: with no pull request
        # named closed without merging, every number on the list is read.
        note = _closed_note(numbers=(348, 350), reason="")
        pr_states.states[348] = "OPEN"
        assert reconcile.rejected_carry_hold(_carry_pr(note)) == note
        assert pr_states.asked == [348, 350]
        note = _closed_note(numbers=(348, 350), reason="held")
        assert reconcile.rejected_carry_hold(_carry_pr(note)) == note

    def test_a_number_named_closed_off_the_list_is_not_read(self, pr_states):
        # A mention in the reason the list does not carry is not the gate's
        # rejected group; the list is read instead.
        note = _closed_note(numbers=(348,),
                            reason="#999 (closed without merging) — quoted")
        pr_states.states[999] = "CLOSED"
        assert reconcile.rejected_carry_hold(_carry_pr(note)) == note
        assert pr_states.asked == [348]

    def test_an_unreadable_state_is_not_read_as_the_hold(self, pr_states,
                                                          capsys):
        pr_states.states[348] = reconcile.ReconcileReadError("HTTP 502")
        assert reconcile.rejected_carry_hold(_carry_pr()) is None
        out = capsys.readouterr().out
        assert "#348" in out and "HTTP 502" in out

    def test_a_closed_read_settles_it_without_reading_the_rest(self, pr_states):
        note = _closed_note(numbers=(348, 350))
        pr_states.states[350] = reconcile.ReconcileReadError("HTTP 502")
        assert reconcile.rejected_carry_hold(_carry_pr(note)) == note
        assert pr_states.asked == [348]

    def test_nothing_is_read_for_a_note_that_is_not_at_the_head(self, pr_states):
        reconcile.rejected_carry_hold(_carry_pr(_closed_note(at=OLD_HEAD)))
        reconcile.rejected_carry_hold(_carry_pr(_open_note()))
        assert pr_states.asked == []

    def test_a_person_quoting_the_open_form_does_not_hide_the_hold(self):
        pr = _carry_pr(_closed_note())
        pr["comments"].append({"author": {"login": "someone"},
                               "body": _open_note()})
        assert reconcile.rejected_carry_hold(pr) == _closed_note()


class TestTheStateRead:
    def test_it_asks_github_for_the_named_pull_request_s_state(
            self, monkeypatch):
        assert _REAL_STATE_READ is not None
        calls = []

        def gh_read(*args):
            calls.append(args)
            return '{"state": "CLOSED"}'

        monkeypatch.setattr(reconcile, "gh_read", gh_read)
        assert _REAL_STATE_READ(348) == "CLOSED"
        assert calls == [("pr", "view", "348", "--repo", reconcile.REPO,
                          "--json", "state")]


# --------------------------------------------------------------------------- #
# the review lane                                                              #
# --------------------------------------------------------------------------- #


class TestTheFirstSweepHoldsForTheOperator:
    def test_no_re_trigger_one_hold_one_question_one_blocker(self):
        board = _Board()
        pr = _carry_pr()
        nudge, cmd_state, posted = board.sweep(pr)

        nudge.assert_not_called()
        cmd_state.assert_not_called()
        assert _gate_receipts(posted) == [], posted
        assert board.state == "In Review"
        assert reconcile.HOLD_LABEL in board.labels
        stamps = _stamps(posted)
        assert len(stamps) == 1, posted
        assert f"at={HEAD}" in stamps[0]

        notices = _cap_notices(posted)
        assert len(notices) == 1, posted
        assert len(posted) == 2, posted  # the stamp, then the question
        notice = notices[0]
        assert notice.startswith(f"🚨 review-nudge-cap PR #42 @{HEAD}:")
        finding = _field(notice, ce.FINDING_PREFIX)
        assert _closed_note() in finding
        assert "no re-trigger was spent" in finding

        assert len(board.pr_notes) == 1
        blocker = board.pr_notes[0]
        assert blocker.startswith(
            f"{fix_context.BLOCKER_PREFIX} review-nudge-cap PR #42 @{HEAD}:")
        assert _closed_note() in _field(blocker, ce.FINDING_PREFIX)

    def test_a_second_sweep_writes_nothing(self):
        board = _Board()
        pr = _carry_pr()
        board.sweep(pr)
        comments, notes = list(board.comments), list(board.pr_notes)

        nudge, cmd_state, posted = board.sweep(pr)
        nudge.assert_not_called()
        cmd_state.assert_not_called()
        assert posted == []
        assert board.comments == comments
        assert board.pr_notes == notes

    def test_the_texts_carry_no_verdict_marker_and_spend_no_budget(self):
        board = _Board()
        board.sweep(_carry_pr())
        for text in _cap_notices(board.comments) + board.pr_notes:
            for marker in VERDICT_MARKERS:
                assert marker not in text
            assert "spent" not in text.replace("no re-trigger was spent", "")
            assert "budget" not in text


class TestEveryOtherNoteKeepsTheNudge:
    def _assert_re_triggered(self, pr):
        board = _Board()
        nudge, _, posted = board.sweep(pr)
        nudge.assert_called_once_with("merge-gate.yml", 42)
        assert len(posted) == 1, posted
        assert f"gate-nudge @{HEAD} (1/3)" in posted[0]
        assert reconcile.HOLD_LABEL not in board.labels
        assert board.pr_notes == []

    def test_the_note_at_an_older_head(self):
        self._assert_re_triggered(_carry_pr(_closed_note(at=OLD_HEAD)))

    def test_the_open_form(self):
        self._assert_re_triggered(_carry_pr(_open_note()))

    def test_a_person_quoting_the_note(self):
        self._assert_re_triggered(_carry_pr(author="someone"))

    def test_the_note_quoted_below_another_first_line(self):
        self._assert_re_triggered(
            _carry_pr(f"Quoting the gate:\n{_closed_note()}"))

    def test_a_closed_form_note_whose_pull_request_reopened(self, pr_states):
        # The thread post_once leaves after a reopen: the closed form newest.
        pr = _carry_pr(_open_note())
        pr["comments"].append(_qa(_closed_note()))
        pr_states.states[348] = "OPEN"
        self._assert_re_triggered(pr)

    def test_a_closed_pull_request_held_only_as_open_work(self, pr_states):
        # The rejected #348 reopened; #350, held only as open unapproved work
        # (DRE-4103), closed unmerged. No rejected pull request is closed, so
        # the review is re-triggered rather than handed to the operator.
        pr = _carry_pr(_closed_note(
            numbers=(348, 350),
            reason=_reason(closed=(348,), open_blockers=(350,))))
        pr_states.states[348] = "OPEN"
        pr_states.states[350] = "CLOSED"
        self._assert_re_triggered(pr)


class TestAHeadThatAlreadySpentReTriggersSaysSo:
    """The usual way in: the open form is re-triggered first, and the gate
    posts the closed form at the same head once #348 is closed. Or the review
    is re-triggered first, while no critic verdict is bound to the head, and
    the verdict lands with the closed form already on the thread. Both
    budgets' receipts on the head are counted."""

    def test_the_finding_names_the_re_triggers_already_spent(self):
        board = _Board()
        pr = _carry_pr(_open_note())
        for _ in range(2):
            board.sweep(pr)
        assert len(_gate_receipts(board.comments)) == 2

        pr["comments"].append(_qa(_closed_note()))
        nudge, _, posted = board.sweep(pr)
        nudge.assert_not_called()
        notice = _cap_notices(posted)[0]
        finding = _field(notice, ce.FINDING_PREFIX)
        assert "no re-trigger was spent" not in finding
        assert "spent 2 re-triggers on this head" in finding
        assert "same commits" in finding
        blocker = board.pr_notes[0]
        assert _field(blocker, ce.FINDING_PREFIX) == finding

    def test_review_re_triggers_spent_before_the_verdict_are_counted(self):
        board = _Board()
        pr = _pr()
        pr["comments"].append(_qa(_closed_note()))
        for _ in range(2):
            nudge, _, _ = board.sweep(pr)
            nudge.assert_called_once_with("qa-review.yml", 42)
        review_receipts = [b for b in board.comments
                           if f"{reconcile.REVIEW_NUDGE_KEY} @{HEAD} (" in b]
        assert len(review_receipts) == 2
        assert _gate_receipts(board.comments) == []

        pr["comments"].append(
            _qa(f"🔎 QA Critic — VERDICT: APPROVE @{HEAD}\n\nok"))
        nudge, _, posted = board.sweep(pr)
        nudge.assert_not_called()
        finding = _field(_cap_notices(posted)[0], ce.FINDING_PREFIX)
        assert "no re-trigger was spent" not in finding
        assert "spent 2 re-triggers on this head" in finding
        assert _field(board.pr_notes[0], ce.FINDING_PREFIX) == finding


class TestAHoldFinishedPartWayKeepsTheCardsVariant:
    """A hold whose question is already on the card is finished with the
    blocker that says the same thing, whatever note lands in between."""

    @pytest.mark.parametrize("critic", ["APPROVE", None])
    def test_a_generic_question_gets_the_generic_blocker(self, critic):
        board = _Board()
        pr = _pr(critic=critic)
        for _ in range(3):
            board.sweep(pr)
        board.refuse_pr_notes = 1
        board.sweep(pr)  # the cap: held and asked, the blocker refused
        assert reconcile.HOLD_LABEL in board.labels
        assert board.pr_notes == []
        card_notice = _cap_notices(board.comments)[0]

        pr["comments"].append(_qa(_closed_note()))
        _, _, posted = board.sweep(pr)
        assert posted == []
        assert len(board.pr_notes) == 1
        blocker = board.pr_notes[0]
        assert (_field(blocker, ce.FINDING_PREFIX)
                == _field(card_notice, ce.FINDING_PREFIX))
        assert "rejected" not in blocker

    def test_a_rejected_carry_question_keeps_its_blocker_after_a_reopen(
            self, pr_states):
        board = _Board()
        pr = _carry_pr()
        board.refuse_pr_notes = 1
        board.sweep(pr)
        card_notice = _cap_notices(board.comments)[0]

        pr_states.states[348] = "OPEN"
        pr["comments"].append(_qa(_open_note()))
        board.sweep(pr)
        assert len(board.pr_notes) == 1
        assert (_field(board.pr_notes[0], ce.FINDING_PREFIX)
                == _field(card_notice, ce.FINDING_PREFIX))


class TestNoVerdictBoundIsNotAsked:
    def test_with_no_critic_verdict_the_review_is_re_triggered(self):
        board = _Board()
        pr = _pr()
        pr["comments"].append(_qa(_closed_note()))
        nudge, _, posted = board.sweep(pr)
        nudge.assert_called_once_with("qa-review.yml", 42)
        assert reconcile.HOLD_LABEL not in board.labels
        assert board.pr_notes == []


class TestAPartWayHoldIsFinishedWithTheSameQuestion:
    def test_the_blocker_posted_on_the_next_sweep_is_the_rejected_carry_one(self):
        board = _Board()
        pr = _carry_pr()
        board.refuse_pr_notes = 1
        board.sweep(pr)
        assert reconcile.HOLD_LABEL in board.labels
        assert board.pr_notes == []
        assert len(_cap_notices(board.comments)) == 1

        nudge, cmd_state, posted = board.sweep(pr)
        nudge.assert_not_called()
        cmd_state.assert_not_called()
        assert posted == []  # the question is already on the card
        assert len(board.pr_notes) == 1
        blocker = board.pr_notes[0]
        expected = rcq.pr_blocker_rejected_carry(
            card=IDENT,
            pr_number=42, head=HEAD, critic="APPROVE", verifier="none",
            carried_note=_closed_note())
        assert blocker == expected
        assert "no re-trigger was spent" in _field(blocker, ce.FINDING_PREFIX)

        # And then it is finished: nothing more.
        _, _, posted = board.sweep(pr)
        assert posted == []
        assert len(board.pr_notes) == 1


# --------------------------------------------------------------------------- #
# the question                                                                 #
# --------------------------------------------------------------------------- #


def _kw(**over):
    base = dict(card="DRE-9001", pr_number=349, head=HEAD, critic="APPROVE",
                verifier="none", carried_note=_closed_note())
    base.update(over)
    return base


class TestTheQuestion:
    def test_the_card_comment_conforms_and_is_keyed_once_per_head(self):
        text = rcq.compose_rejected_carry(**_kw())
        assert ce.problems(text) == []
        esc = ce.parse(text)
        assert esc is not None and esc.choices == ()
        lines = text.split("\n")
        assert lines[0] == f"🚨 review-nudge-cap PR #349 @{HEAD}:"
        assert lines[-1] == f"review-nudge-cap @{HEAD}"
        assert ce.render(esc) in text

    def test_the_blocker_opens_the_fix_loop_s_prefix_and_ends_with_the_key(self):
        text = rcq.pr_blocker_rejected_carry(**_kw())
        lines = text.split("\n")
        assert lines[0] == (f"{fix_context.BLOCKER_PREFIX} review-nudge-cap "
                            f"PR #349 @{HEAD}:")
        assert lines[-1] == f"review-nudge-cap @{HEAD}"
        assert fix_context.DECISION_EXAMPLE in text
        assert ce.render(ce.parse(text)) in text

    def test_both_texts_say_the_same_three_lines(self):
        card = ce.render(ce.parse(rcq.compose_rejected_carry(**_kw())))
        blocker = ce.render(ce.parse(rcq.pr_blocker_rejected_carry(**_kw())))
        assert card == blocker

    def test_the_finding_names_the_head_the_carry_and_quotes_the_note(self):
        finding = ce.parse(rcq.compose_rejected_carry(**_kw())).finding
        assert HEAD[:7] in finding
        assert "rejected" in finding
        assert "closed without merging" in finding
        assert f'"{_closed_note()}"' in finding
        assert "no re-trigger was spent" in finding
        assert "same commits" in finding

    def test_the_question_asks_rebuild_or_drop(self):
        question = ce.parse(rcq.compose_rejected_carry(**_kw())).question
        assert "rebuilt" in question
        assert "gate's note" in question
        assert "closing the pull request and canceling the card by hand" in question

    def test_the_finding_names_the_re_triggers_spent_before_the_note(self):
        finding = ce.parse(rcq.compose_rejected_carry(**_kw(spent=2))).finding
        assert "no re-trigger was spent" not in finding
        assert "spent 2 re-triggers on this head" in finding
        assert "before it read the gate's note" in finding
        assert "spends no more" in finding
        one = ce.parse(rcq.compose_rejected_carry(**_kw(spent=1))).finding
        assert "spent 1 re-trigger on this head" in one

    @pytest.mark.parametrize("compose", ["compose_rejected_carry",
                                         "pr_blocker_rejected_carry"])
    def test_the_way_back_gives_each_route_to_who_can_take_it(self, compose):
        text = getattr(rcq, compose)(**_kw())
        # The fix agent adds commits: the merge route is its to take.
        assert "merge the closed pull request's final head" in text
        # The rebuild rewrites history, which the fix agent cannot push.
        assert "force-push" in text
        assert "a person's push" in text
        assert "will not produce a head" in text
        assert "the one the fix agent rebuilds" not in text

    def test_the_recommendation_is_to_rebuild_and_ends_with_the_new_head_ways(self):
        esc = ce.parse(rcq.compose_rejected_carry(**_kw()))
        assert esc.recommendation.startswith("Rebuild the branch")
        assert esc.why.endswith(rcq.NEW_HEAD_WAYS)

    def test_it_differs_from_the_generic_question(self):
        generic = rcq.escalation(
            card="DRE-9001", pr_number=349, head=HEAD, tag=rcq.GATE_NUDGE_KEY,
            critic="APPROVE", verifier="none", spent=3, hours=6.0,
            gate_note_line=None, cap=3)
        esc = ce.parse(rcq.compose_rejected_carry(**_kw()))
        assert esc.question != generic.question
        assert esc.recommendation != generic.recommendation

    @pytest.mark.parametrize("compose", ["compose_rejected_carry",
                                         "pr_blocker_rejected_carry"])
    def test_no_verdict_marker_and_no_budget_spent(self, compose):
        text = getattr(rcq, compose)(**_kw())
        for marker in VERDICT_MARKERS:
            assert marker not in text
        assert "budget" not in text
        assert "spent" not in text.replace("no re-trigger was spent", "")

    def test_the_fix_loop_reads_the_blocker(self):
        blocker = rcq.pr_blocker_rejected_carry(**_kw())
        worker = "bureau-worker[bot]"
        comments = [
            {"user": {"login": worker}, "author": {"login": worker},
             "body": blocker, "created_at": "2026-12-20T00:00:00Z",
             "createdAt": "2026-12-20T00:00:00Z"},
        ]
        assert fix_context.prior_blockers(comments, worker)
