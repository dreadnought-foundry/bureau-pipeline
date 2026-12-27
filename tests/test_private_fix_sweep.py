"""DRE-13620: a red review that shows no findings, because the card or the pull
request couldn't be read, is asked again once per commit. And an open pull
request whose red verdict no agent can work from gets one card for a person.

The verdict binds its commit, so nothing else would start that review. It runs
the sweep of tests/test_held_verdict_sweep.py, with its `gh` and Linear.
"""

from __future__ import annotations

import pytest

from test_held_verdict_sweep import SHA, _body, _pr, _product_repo, _run  # noqa: F401

import private_fix as pf
import reconcile

NEW = "b" * 40
RUN = "https://github.com/o/r/actions/runs/1"
REASON = "the made-up door opens without a key"


def said(author: str, body: str) -> dict:
    return {"author": {"login": author}, "createdAt": "2026-12-26T00:00:00Z", "body": body}


def review(case: str | None, word: str = "REQUEST_CHANGES", sha: str = SHA) -> dict:
    full = f"🔎 QA Critic — VERDICT: {word} @{sha}\n\n{REASON}"
    return said("agent-bureau-qa-bot", pf.shorten(full, case, RUN) if case else full)


def asked(state: dict) -> int:
    return len(state["dispatches"])


@pytest.mark.parametrize("case", [pf.CARD_UNREAD, pf.PULL_UNREAD])
def test_the_review_is_asked_again_once_and_says_so(case, monkeypatch):
    running(monkeypatch, "completed")
    state = _run([_pr(comments=[review(case)])])
    assert asked(state) == 1 and "pr_number=141" in state["dispatches"][0]
    [note] = map(_body, state["receipts"])
    assert SHA in note and "couldn't be read" in note and REASON not in note
    assert "crash" not in note
    note = said("agent-bureau-bot-2", note)
    assert asked(_run([_pr(comments=[review(case), note])])) == 0
    assert asked(_run([_pr(comments=[review(case), note, review(case)])])) == 0
    # A new commit whose review couldn't read either has its own.
    assert asked(_run([_pr(sha=NEW, comments=[review(case), note, review(case, sha=NEW)])])) == 1


@pytest.mark.parametrize("comment", [
    review(None), review(pf.PRIVATE), review(pf.CARD_MISSING), review(pf.CARD_UNREAD, "APPROVE")])
def test_no_other_review_is_asked_again(comment, monkeypatch):
    running(monkeypatch, "completed")
    assert asked(_run([_pr(comments=[comment])])) == 0


def test_a_review_that_is_running_is_left_alone(monkeypatch):
    running(monkeypatch, "in_progress")
    assert asked(_run([_pr(comments=[review(pf.CARD_UNREAD)])])) == 0


def test_a_note_somebody_else_wrote_does_not_count(monkeypatch):
    running(monkeypatch, "completed")
    note = _run([_pr(comments=[review(pf.CARD_UNREAD)])])["receipts"][0]
    assert asked(_run([_pr(comments=[review(pf.CARD_UNREAD), said("somebody", _body(note))])])) == 1


# --- the card for a person ------------------------------------------------------------


@pytest.fixture(autouse=True)
def cards(monkeypatch):
    import review_follow_up as rf

    made: list = []
    monkeypatch.setattr(rf.linear_ops, "find_open",
                        lambda title: next((f"DRE-{90 + i}" for i, c in enumerate(made) if c[0] == title), None))

    def create(title, text, **how):
        made.append((title, text, how))
        return {"identifier": f"DRE-{89 + len(made)}", "url": "u"}

    monkeypatch.setattr(rf.linear_ops, "create_card", create)
    reconcile._asked_a_person.clear()
    return made


def refused_by_the_tester(word: str = "FAIL", case: str = pf.PRIVATE, sha: str = SHA) -> dict:
    return said("agent-bureau-qa-bot", pf.shorten(f"🧪 QA Verifier — VERDICT: {word} @{sha}\n\n{REASON}", case, RUN))


@pytest.mark.parametrize("comment", [review(pf.PRIVATE), review(pf.CARD_MISSING), refused_by_the_tester(), refused_by_the_tester(case=pf.CARD_UNREAD)])
@pytest.mark.parametrize("merge_state", ["CLEAN", "DIRTY"])
def test_a_refused_private_fix_gets_one_card_and_a_note_for_each_version(comment, merge_state, monkeypatch, cards):
    def pull(*comments, sha=SHA):
        return {**_pr(sha=sha, comments=comments), "mergeStateStatus": merge_state}

    running(monkeypatch, "completed")
    monkeypatch.setattr(reconcile, "active_cards", lambda *a, **k: [])  # the last version's nudge reads it
    pr = pull(comment)
    [note] = map(_body, _run([pr])["receipts"])
    [(title, text, how)] = cards
    assert "#141" in title and SHA in text and "A person" in text
    assert REASON not in title + text + note and SHA in note and "DRE-90" in note
    assert {"needs-human", "no-code"} <= set(how["labels"]) and how["lane"] == "Intake"
    note = said("agent-bureau-bot-2", note)
    again = pull(comment, note)
    assert _run([again])["receipts"] == [] and len(cards) == 1
    # Asked twice in one sweep, or the note was lost and the card is still open: no second card.
    _run([pr])
    reconcile._asked_a_person.clear()
    _run([pr])
    assert len(cards) == 1
    new = dict(comment, body=comment["body"].replace(SHA, NEW))
    [told] = map(_body, _run([pull(comment, note, new, sha=NEW)])["receipts"])
    assert len(cards) == 1 and NEW in told and "DRE-90" in told  # the open card stands for both
    cards.clear()  # that card is closed
    _run([pull(comment, note, new, sha="c" * 40)])
    assert cards == []  # and nobody refused this version
    reconcile._asked_a_person.clear()
    _run([pull(comment, note, new, sha=NEW)])
    assert len(cards) == 1


@pytest.mark.parametrize("comments", [
    [review(None)], [review(pf.PRIVATE, "APPROVE")], [refused_by_the_tester("PASS")],
    [review(pf.PRIVATE), review(pf.PRIVATE, "APPROVE")],
    [said("somebody", review(pf.PRIVATE)["body"])],  # a person outside can't start it
    [review(None), said("somebody", refused_by_the_tester()["body"])]])
def test_nothing_else_gets_a_card(comments, monkeypatch, cards):
    running(monkeypatch, "completed")
    _run([_pr(comments=comments)])
    assert cards == []


def test_a_review_that_could_not_read_gets_its_card_after_the_second_try(monkeypatch, cards):
    from datetime import UTC, datetime

    running(monkeypatch, "completed")
    first = review(pf.CARD_UNREAD)
    note = said("agent-bureau-bot-2", _body(_run([_pr(comments=[first])])["receipts"][0]))
    note["createdAt"] = "2026-12-26T01:00:00Z"
    clock = {"now": datetime(2026, 12, 26, 2, 59, tzinfo=UTC)}
    monkeypatch.setattr(reconcile, "_review_resend_now", lambda: clock["now"])
    _run([_pr(comments=[first, note])])  # the second review hasn't answered yet
    assert cards == []
    second = dict(first, createdAt="2026-12-26T02:00:00Z")
    _run([_pr(comments=[first, note, second])])
    assert len(cards) == 1
    cards.clear()
    reconcile._asked_a_person.clear()
    clock["now"] = datetime(2026, 12, 26, 3, 1, tzinfo=UTC)  # two hours without an answer
    _run([_pr(comments=[first, note])])
    assert len(cards) == 1


@pytest.mark.parametrize("tester, waits", [(pf.CARD_UNREAD, True), (pf.PULL_UNREAD, True), (pf.PRIVATE, False)])
def test_a_tester_who_could_not_read_waits_for_the_second_review_too(tester, waits, monkeypatch, cards):
    running(monkeypatch, "completed")
    first, refused = review(pf.CARD_UNREAD), refused_by_the_tester(case=tester)
    _run([_pr(comments=[refused, first])])
    assert len(cards) == (0 if waits else 1)
    if waits:
        note = said("agent-bureau-bot-2", pf.reread_note(SHA))
        again = dict(review(pf.PRIVATE, "APPROVE"), createdAt="2026-12-26T02:00:00Z")
        _run([_pr(comments=[refused, first, note, again])])
        assert len(cards) == 1


def test_a_card_that_cannot_be_filed_is_recorded_and_asked_for_again(monkeypatch, cards):
    import review_follow_up as rf

    def down(title):
        raise RuntimeError("Linear is down")

    pr = _pr(comments=[review(pf.PRIVATE)])
    with monkeypatch.context() as m:
        m.setattr(rf.linear_ops, "find_open", down)
        reconcile._ask_a_person(pr)
    assert cards == [] and "Linear is down" in reconcile._write_failures.pop()
    monkeypatch.setattr(reconcile, "_post_pr_note", lambda number, body: True)
    reconcile._ask_a_person(pr)
    assert len(cards) == 1


def test_a_verdict_on_an_older_version_gets_no_card(cards):
    reconcile._hand_to_a_person(_pr(comments=[review(pf.PRIVATE, sha=NEW), refused_by_the_tester(sha=NEW)]))
    assert cards == []


@pytest.mark.parametrize("comment, dispatches", [(review(pf.PRIVATE), 0), (review(None), 1)])
@pytest.mark.parametrize("merge_state", ["CLEAN", "DIRTY"])
def test_an_answer_says_the_fixer_runs_only_when_it_does(comment, dispatches, merge_state, monkeypatch, cards):
    import json

    sent, said_there, released = [], [], []
    pr = {**_pr(comments=[comment]), "mergeStateStatus": merge_state}
    monkeypatch.setattr(reconcile, "_actions_runs_busy", lambda workflow: False)
    monkeypatch.setattr(reconcile, "_gh_as_reader", lambda *a: json.dumps([pr]))
    monkeypatch.setattr(reconcile, "_thread_worth_fetching", lambda pr: True)
    monkeypatch.setattr(reconcile, "_pr_thread", lambda number: [{"body": "an answer"}])
    monkeypatch.setattr(reconcile.fix_context, "operator_decision", lambda *a: {"body": "an answer"})
    monkeypatch.setattr(reconcile.fix_context, "decision_consumed", lambda *a: False)
    monkeypatch.setattr(reconcile, "fix_agent_absent_hold", lambda pr: False)
    monkeypatch.setattr(reconcile, "gh_dispatch", lambda *a: sent.append(a))
    monkeypatch.setattr(reconcile, "_post_pr_note", lambda number, body: said_there.append(body))
    monkeypatch.setattr(reconcile, "_release_card", lambda pr, body: released.append(body))
    reconcile.restart_answered_blockers()
    assert len(released) == dispatches and len(cards) == 1 - dispatches
    assert len(sent) == (dispatches if merge_state == "CLEAN" else 0)
    assert len(said_there) == 1 and (pf.PERSON_TAG in said_there[0]) is (dispatches == 0)


@pytest.mark.parametrize("reads", [True, False])
def test_the_count_is_read_from_the_whole_thread(monkeypatch, cards, reads):
    import json

    first = [review(pf.PRIVATE), *[said("somebody", "hello")] * (reconcile.GH_LIST_COMMENT_PAGE - 1)]
    note = said("agent-bureau-bot-2", pf.person_note(SHA, "DRE-1"))

    def read(*args):
        if not reads:
            raise RuntimeError("no answer")
        return json.dumps({"comments": [*first, note]})

    monkeypatch.setattr(reconcile, "gh_read", read)
    monkeypatch.setattr(reconcile, "_post_pr_note", lambda *a: pytest.fail("said twice"))
    reconcile._ask_a_person(_pr(comments=first))
    assert cards == []
    if not reads:
        assert "no answer" in reconcile._write_failures.pop()


def test_a_note_from_outside_does_not_stop_the_card(monkeypatch, cards):
    running(monkeypatch, "completed")
    _run([_pr(comments=[review(pf.PRIVATE), said("somebody", pf.person_note(SHA, "DRE-1"))])])
    assert len(cards) == 1


def running(monkeypatch, status: str) -> None:
    monkeypatch.setattr(reconcile, "_review_checks_at_head", lambda sha: [(status, "", "call / review")])
