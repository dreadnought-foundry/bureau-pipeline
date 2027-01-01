"""The unlanded watchdog asks GitHub nothing about a finished card's branch.

For every branch without a listed pull request the step asked GitHub one or two
questions, and looked at the card only afterward. A finished card's branch is
never reported, so in a project with many old branches most of those questions
changed nothing, and the full sweep spent minutes of its limited time on them.

The read door has named every card's lane before the first of these questions.
So a branch whose card the door calls finished is left out, and every other
branch is checked as before.

Run: cd bureau-pipeline && python3 -m pytest tests/test_unlanded_finished_cards.py -v
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from unittest import mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/portico")
os.environ.setdefault("REPO_SLUG", "portico")

import reconcile  # noqa: E402
from bureau_read_fakes import card  # noqa: E402
from test_unlanded_watchdog_read_door import (  # noqa: E402, F401
    A,
    B,
    _clean,
    _posted,
    door_at,
    sweep,
)

BOTH = {A[0]: "a" * 40, B[0]: "b" * 40}
FINISHED = ("Done", "Canceled", "Duplicate")


@pytest.fixture
def asked(monkeypatch):
    """Every question about one branch that goes to GitHub, in order."""
    questions: list[str] = []
    real = reconcile._gh_as_reader

    def recorded(*args):
        path = args[1]
        if path.endswith("/pulls") or "/compare/" in path:
            questions.append(path.split(f"repos/{reconcile.REPO}/")[1])
        return real(*args)

    monkeypatch.setattr(reconcile, "_gh_as_reader", recorded)
    return questions


def github_answers(monkeypatch, about_a_branch: str) -> None:
    """One answer to every question about a branch; the listings stay as they are."""
    real = reconcile._gh_as_reader
    monkeypatch.setattr(
        reconcile, "_gh_as_reader",
        lambda *args: about_a_branch
        if args[1].endswith("/pulls") or "/compare/" in args[1] else real(*args))


def both_questions(name: str, sha: str) -> list[str]:
    return [f"commits/{sha}/pulls", f"compare/main...{name}"]


@pytest.mark.parametrize("lane", FINISHED)
def test_a_finished_cards_branch_costs_no_question(monkeypatch, asked, lane):
    with door_at(monkeypatch, card(A[1], lane), card(B[1], "In Progress")):
        comments, live = sweep(BOTH)
    assert asked == both_questions(B[0], "b" * 40)
    live.assert_not_called()
    assert _posted(comments) == [B[1]]


@pytest.mark.parametrize("lane", ["Intake", "Planning", "Queued", "In Progress",
                                  "In Review", "Hand-work", "Green Light", "Triage"])
def test_an_open_cards_branch_is_asked_about_as_before(monkeypatch, asked, lane):
    with door_at(monkeypatch, card(A[1], lane)):
        comments, _ = sweep({A[0]: "a" * 40})
    assert asked == both_questions(A[0], "a" * 40)
    assert _posted(comments) == [A[1]]


def test_a_lane_the_door_cannot_name_is_asked_about_as_before(monkeypatch, asked):
    """Linear calls A finished, and it's read only after GitHub's answers."""
    with door_at(monkeypatch, card(A[1], "Done"), card(B[1], "In Progress")) as door:
        door.routes["/cards"] = door.unknown("stale")
        comments, live = sweep(BOTH, linear_lanes={A[1]: "Done"})
    assert asked == both_questions(A[0], "a" * 40) + both_questions(B[0], "b" * 40)
    assert sorted(c.args[0] for c in live.call_args_list) == [A[1], B[1]]
    assert _posted(comments) == [B[1]]


@pytest.mark.parametrize("mode", ["off", "shadow"])
def test_without_the_door_nothing_changes(monkeypatch, asked, capsys, mode):
    with door_at(monkeypatch, card(A[1], "Done"), card(B[1], "Done"), mode=mode):
        sweep(BOTH, linear_lanes={A[1]: "Done", B[1]: "Done"})
    assert asked == both_questions(A[0], "a" * 40) + both_questions(B[0], "b" * 40)
    assert "left out" not in capsys.readouterr().out


def test_the_log_counts_what_was_left_out_and_what_was_asked_about(
        monkeypatch, asked, capsys):
    """A branch with a pull request and a proof's record branch were never
    asked about, so neither number holds them."""
    branches = {**BOTH, "agent/DRE-701-second-attempt": "c" * 40,
                "agent/DRE-703-third": "d" * 40,
                "agent/DRE-704-proof-record": "e" * 40}
    with door_at(monkeypatch, card("DRE-701", "Done"), card("DRE-702", "In Progress"),
                 card("DRE-704", "Done")):
        sweep(branches, pr_refs=["agent/DRE-703-third"])
    assert asked == both_questions(B[0], "b" * 40)
    assert ("unlanded: branches — 2 left out, their card is finished; "
            "1 asked about at GitHub" in capsys.readouterr().out)


def test_a_finished_cards_branch_never_makes_the_late_list_incomplete(monkeypatch):
    """GitHub answers nothing about any branch; only the open card's is unread."""
    settled = []
    github_answers(monkeypatch, "")
    monkeypatch.setattr(reconcile.hold_deadline, "settle",
                        lambda *_a, complete, **_kw: settled.append(complete))
    with door_at(monkeypatch, card(A[1], "Done"), card(B[1], "In Progress")):
        sweep({A[0]: "a" * 40})
        sweep(BOTH)
    assert settled == [True, False]


def test_an_open_cards_standing_notice_is_still_lifted(monkeypatch):
    """The lift reads the same answers GitHub gave about that branch."""
    notice = f"🚨 {reconcile.UNLANDED_TAG} branch {A[0]}: the branch carries work"
    on_board = {"identifier": A[1], "state": {"name": "In Progress"},
                "labels": {"nodes": [{"name": "repo:portico"}]},
                "comments": {"nodes": [{"body": notice}]}}
    monkeypatch.setattr(reconcile, "board_read_cards", lambda: [on_board])
    github_answers(monkeypatch, json.dumps([413]))
    lifted = []
    with door_at(monkeypatch, card(A[1], "In Progress"), card(B[1], "Done")), \
            mock.patch.object(reconcile, "_unlanded_cleared",
                              side_effect=lambda _i, _b, _br, _pr, seen:
                              lifted.append(dict(seen)) or []):
        sweep(BOTH)
    assert lifted == [{A[0]: {"pr": 413}}]


def test_the_lift_never_looks_at_a_finished_card():
    """So leaving its branch out takes no answer away from the lift."""
    assert not set(reconcile.BOARD_READ_LANES) & set(
        reconcile.structural_repair.TERMINAL_STATES)
    assert set(FINISHED) == set(reconcile.structural_repair.TERMINAL_STATES)
