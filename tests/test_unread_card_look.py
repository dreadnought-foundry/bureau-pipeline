"""DRE-11687: a pull request that merged while its card couldn't be read is looked at once,
when the card can be read again."""
from __future__ import annotations

import inspect
import json
import os
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")

import check_before_merge as cbm  # noqa: E402
import linear_ops  # noqa: E402
import reconcile  # noqa: E402
import unread_card_look as look  # noqa: E402

#: The sweep's own step, kept before `conftest.py` puts one that asks nothing in its place.
STEP = reconcile.look_at_unread_cards
DOWN = linear_ops.LinearError("HTTP 502: a private title")
BATCH = "What's new: none\n\n**Batch closes:** DRE-702\n"


class World:
    def __init__(self):
        self.pulls = [{"number": 7, "headRefName": "agent/DRE-701-x", "body": BATCH, "url": "u/7"}]
        self.cards = {"DRE-701": (), "DRE-702": ()}
        self.listing = None
        self.asked, self.comments, self.notices, self.unmarked = [], [], [], []
        self.outcome, self.comment_fails, self.unmark = "raised", None, (0, "", "")
        #: Who marked it ready and when, and when the label was seen. Nobody did, and never.
        self.ready, self.seen, self.pull_answer = None, None, None

    def get_issue(self, card, *, fresh=False):
        assert fresh
        labels = self.cards[card]
        if isinstance(labels, Exception):
            raise labels
        return {"identifier": card, "assignee": {"name": "A Person"}, "creator": {"name": "Another"},
                "labels": {"nodes": [{"name": n} for n in labels]}}

    def gh(self, argv):
        self.asked.append(argv)
        if argv[1:3] == ["pr", "list"]:
            assert argv[argv.index("--state") + 1] == "merged"
            assert argv[argv.index("--label") + 1] == cbm.UNREAD_MARK
            return self.listing or (0, json.dumps(self.pulls), "")
        if argv[1:3] == ["api", "graphql"]:
            who, at = self.ready or ("Bot", "2026-12-27T10:00:00Z")
            return self.pull_answer or (0, json.dumps({"data": {"repository": {"pullRequest": {
                "state": "MERGED", "isDraft": False, "timelineItems": {"nodes": [
                    {"createdAt": at, "actor": {"__typename": who, "login": "x"}}]}}}}}), "")
        if "--slurp" in argv:
            return 0, json.dumps([[{"body": cbm.seen_note(True), "created_at": self.seen,
                                    "user": {"login": cbm.PIPELINE_LOGINS[0]}}] if self.seen else []]), ""
        assert argv[1:] == ["api", f"repos/{look.reconcile.REPO}/issues/7/labels/{cbm.UNREAD_MARK}",
                            "--method", "DELETE"]
        self.unmarked.append(7)
        return self.unmark

    def notice(self, key, **said):
        self.notices.append((key, said))
        return self.outcome

    def comment(self, card, body, *_):
        if self.comment_fails:
            raise self.comment_fails
        self.comments.append((card, body))


@pytest.fixture
def world(monkeypatch):
    w = World()
    monkeypatch.setattr(linear_ops, "get_issue", w.get_issue)
    monkeypatch.setattr(linear_ops, "cmd_comment", w.comment)
    monkeypatch.setattr(linear_ops, "count_comments", lambda card, needle, **k: sum(
        needle in body for c, body in w.comments if c == card))
    monkeypatch.setattr(look.pipeline_notice, "raise_notice", w.notice)
    monkeypatch.setattr(look, "_gh", w.gh)
    return w


def test_a_card_without_the_label_ends_the_look(world):
    assert look.sweep() == []
    assert (world.unmarked, world.comments, world.notices) == ([7], [], [])


@pytest.mark.parametrize("card", ["DRE-701", "DRE-702"])
def test_one_that_asked_for_the_check_reaches_a_named_person(world, card):
    world.cards[card] = (cbm.LABEL,)
    assert look.sweep() == []
    [(key, said)] = world.notices
    assert key.endswith(f":{card}") and said["severity"] == "CRITICAL" and said["action_url"] == "u/7"
    assert "A Person" in said["body"] and card in said["title"] and "#7" in said["title"]
    [(told, body)] = world.comments
    assert told == card and "#7" in body and body.startswith("🚨 ")
    assert world.unmarked == [7]


def test_one_a_person_checked_after_all_raises_no_alarm(world):
    """It went on without Linear but didn't merge then. Linear came back, the label was seen,
    and a person checked it before it merged."""
    world.cards["DRE-701"] = (cbm.LABEL,)
    world.ready, world.seen = ("User", "2026-12-27T12:00:00Z"), "2026-12-27T11:00:00Z"
    assert look.sweep() == []
    assert (world.notices, world.comments, world.unmarked) == ([], [], [7])


@pytest.mark.parametrize("ready, seen", [
    (("User", "2026-12-27T10:00:00Z"), "2026-12-27T11:00:00Z"),
    (("User", "2026-12-27T12:00:00Z"), None), (("Bot", "2026-12-27T12:00:00Z"), "2026-12-27T11:00:00Z")])
def test_a_ready_mark_that_was_no_check_still_raises_it(world, ready, seen):
    world.cards["DRE-701"] = (cbm.LABEL,)
    world.ready, world.seen = ready, seen
    look.sweep()
    assert len(world.notices) == len(world.comments) == 1


def test_whether_it_was_checked_cannot_be_read_so_the_person_is_told(world):
    world.cards["DRE-701"] = (cbm.LABEL,)
    world.pull_answer = (1, "", "HTTP 502")
    look.sweep()
    assert len(world.notices) == 1


def test_a_card_nobody_is_assigned_to_names_who_filed_it(world, monkeypatch):
    world.cards["DRE-701"] = (cbm.LABEL,)
    whole = world.get_issue
    monkeypatch.setattr(linear_ops, "get_issue", lambda *a, **k: {**whole(*a, **k), "assignee": None})
    look.sweep()
    assert "Another" in world.notices[0][1]["body"]


def test_the_public_log_names_no_person_and_no_word_of_linears(world, capsys):
    world.cards = {"DRE-701": (cbm.LABEL,), "DRE-702": DOWN}
    said = " ".join(look.sweep())
    out = capsys.readouterr()
    for private in ("A Person", "Another", "private title"):
        assert private not in out.out + out.err + said


def test_while_one_card_cannot_be_read_the_look_is_not_over(world):
    world.cards = {"DRE-701": (cbm.LABEL,), "DRE-702": DOWN}
    assert look.sweep() == []
    assert world.unmarked == [] and len(world.notices) == 1, "the one it could read is said at once"
    look.sweep()
    assert len(world.comments) == 1, "the card is told once"
    world.cards["DRE-702"] = ()
    look.sweep()
    assert world.unmarked == [7]


def test_an_alert_that_was_lost_is_tried_again(world):
    world.cards["DRE-701"] = (cbm.LABEL,)
    world.outcome = "lost"
    assert look.sweep() and world.unmarked == []


def test_a_comment_that_was_refused_is_tried_again(world):
    world.cards["DRE-701"] = (cbm.LABEL,)
    world.comment_fails = DOWN
    [failure] = look.sweep()
    assert "private title" not in failure and world.unmarked == [] and len(world.notices) == 1


@pytest.mark.parametrize("answer", [(1, "", "HTTP 502"), (0, "", ""), (0, "{}", ""), (0, "[1]", "")])
def test_a_listing_that_cannot_be_read_is_a_failure(world, answer):
    world.listing = answer
    assert len(look.sweep()) == 1 and world.unmarked == []


def test_a_look_that_fails_turns_the_sweep_red_and_the_next_one_looks_again(world, monkeypatch):
    monkeypatch.setattr(reconcile, "_write_failures", [])
    world.listing = (1, "", "HTTP 502")
    STEP()  # it returns, so the sweep's other steps still run
    [failure] = reconcile._write_failures  # what `main` ends red on
    assert failure.startswith(look.TAG) and "HTTP 502" in failure
    reconcile._write_failures.clear()
    world.listing = None
    STEP()
    assert reconcile._write_failures == [] and world.unmarked == [7]


def test_a_mark_that_stays_on_is_a_failure(world):
    world.unmark = (1, "", "HTTP 403")
    assert "403" in look.sweep()[0]


#: What GitHub says when its hourly limit is used up, and what it says of a right the App lacks.
USED_UP = "gh pr list failed rc=1: gh: API rate limit exceeded for installation ID 1 (HTTP 403)"
NO_RIGHT = "gh pr list failed rc=1: gh: Resource not accessible by integration (HTTP 403)"


@pytest.fixture
def ledgers(monkeypatch):
    for name in ("_write_failures", "_degraded"):
        monkeypatch.setattr(reconcile, name, [])


@pytest.mark.parametrize("refused", ["listing", "unmark"])
def test_a_used_up_limit_is_said_and_the_sweep_stays_green(world, ledgers, capsys, refused):
    setattr(world, refused, (1, "", USED_UP))
    STEP()
    assert reconcile._write_failures == []
    [said] = reconcile._degraded
    assert "rate-limited" in said and f"DEGRADED: {said}" in capsys.readouterr().out
    setattr(world, refused, None if refused == "listing" else (0, "", ""))
    world.unmarked.clear()
    STEP()
    assert world.unmarked == [7], "the next sweep looks again"


@pytest.mark.parametrize("refused", ["listing", "unmark"])
def test_a_missing_right_stays_red(world, ledgers, refused):
    setattr(world, refused, (1, "", NO_RIGHT))
    STEP()
    assert len(reconcile._write_failures) == 1 and reconcile._degraded == []


def test_a_used_up_limit_is_said_by_the_sweep_that_runs(world, ledgers, monkeypatch):
    """The sweep runs as `__main__` and the look imports a second copy of it, whose own
    ledger nobody reads at the end."""
    def second_copys(*_a, **_k):
        raise AssertionError("said to the copy")

    copy = types.SimpleNamespace(**{**vars(reconcile), "_degrade": second_copys})
    monkeypatch.setattr(look, "reconcile", copy)
    world.listing = (1, "", USED_UP)
    STEP()
    assert len(reconcile._degraded) == 1 and reconcile._write_failures == []


@pytest.mark.parametrize("odd", [
    {"headRefName": "agent/DRE-703-private-words", "body": ""},
    {"number": 8, "headRefName": ["private-words"], "body": ""}], ids=["no-number", "branch-no-text"])
def test_one_odd_row_cannot_end_the_sweep(world, ledgers, odd):
    world.pulls.insert(0, odd)
    STEP()
    [failure] = reconcile._write_failures
    assert failure.startswith(look.TAG) and "private-words" not in failure
    assert world.unmarked == [7], "the row after it is still looked at"


def test_nothing_marked_asks_nothing_more(world):
    world.pulls = []
    assert look.sweep() == [] and len(world.asked) == 1


def test_a_repairs_branch_asks_about_its_line_only(world):
    world.pulls[0]["headRefName"] = "repair/main-1f1f1f1"
    world.cards["DRE-701"] = (cbm.LABEL,)
    look.sweep()
    assert world.notices == [] and world.unmarked == [7]


def test_the_sweep_takes_the_look():
    assert "look_at_unread_cards," in inspect.getsource(reconcile.main)
