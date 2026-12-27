"""DRE-13620: a red review that shows no findings, because the card or the pull
request couldn't be read, is asked again once per commit.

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
    state = _run([_pr(comments=[comment])])
    assert asked(state) == 0 and state["receipts"] == []


def test_a_review_that_is_running_is_left_alone(monkeypatch):
    running(monkeypatch, "in_progress")
    assert asked(_run([_pr(comments=[review(pf.CARD_UNREAD)])])) == 0


def test_a_note_somebody_else_wrote_does_not_count(monkeypatch):
    running(monkeypatch, "completed")
    note = _run([_pr(comments=[review(pf.CARD_UNREAD)])])["receipts"][0]
    assert asked(_run([_pr(comments=[review(pf.CARD_UNREAD), said("somebody", _body(note))])])) == 1


def running(monkeypatch, status: str) -> None:
    monkeypatch.setattr(reconcile, "_review_checks_at_head", lambda sha: [(status, "", "call / review")])
