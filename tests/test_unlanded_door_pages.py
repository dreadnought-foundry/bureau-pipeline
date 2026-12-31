"""The unlanded watchdog asks the read door for at most fifty cards at a time.

The door's `/cards` takes 1 to 50 identifiers and answers any longer list
HTTP 400. One 400 closes the door for the rest of the run, so a repo with many
open branches read every one of their cards from Linear, one by one, and a full
sweep ran into its time limit before its last steps.

`_unlanded_door_lanes` now asks in questions of `bureau_read.CARDS_IDS_MAX`
cards. A question the door can't answer leaves only its own cards to Linear.

Run: cd bureau-pipeline && python3 -m pytest tests/test_unlanded_door_pages.py -v
"""
from __future__ import annotations

import contextlib
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/portico")
os.environ.setdefault("REPO_SLUG", "portico")

import bureau_read  # noqa: E402
import linear_ops  # noqa: E402
import reconcile  # noqa: E402
from bureau_read_fakes import FakeDoor, FakeIssuer, card, door_env  # noqa: E402

#: The door's own limit, spelled here and not read off the client.
DOOR_LIMIT = 50
REFUSAL = {"error": {"code": "BAD_REQUEST",
                     "message": "ids must be 1-50 card identifiers like DRE-123"}}


def names(count: int) -> list[str]:
    return sorted(f"DRE-{n}" for n in range(1001, 1001 + count))


class LimitedDoor(FakeDoor):
    """The door with its rule on how many cards one question may name."""

    def answer(self, endpoint, query):
        if endpoint == "/cards":
            ids = [x for x in query.get("ids", "").split(",") if x]
            if not 1 <= len(ids) <= DOOR_LIMIT:
                return 400, dict(REFUSAL)
        return super().answer(endpoint, query)

    def questions(self) -> list[list[str]]:
        return [r["query"]["ids"].split(",") for r in self.asked("/cards")]


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("BUREAU_READ", "BUREAU_READ_URL", "BUREAU_READ_AUDIENCE",
                 "BUREAU_PIPELINE_REF", "ACTIONS_ID_TOKEN_REQUEST_URL",
                 "ACTIONS_ID_TOKEN_REQUEST_TOKEN", "GITHUB_REPOSITORY",
                 "GITHUB_EVENT_NAME", "MERGED_CARD"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(bureau_read, "TOTAL_TIMEOUT", 5.0)
    monkeypatch.setattr(reconcile, "REPO_SLUG", "portico")
    bureau_read.reset_for_tests()
    reconcile.reset_sweep_cards()
    linear_ops.open_pass()
    yield
    linear_ops.reset_pass_cache()
    bureau_read.reset_for_tests()
    reconcile.reset_sweep_cards()


@contextlib.contextmanager
def door_with(monkeypatch, idents):
    world = {i: card(i, "In Progress", labels=("repo:portico",)) for i in idents}
    with FakeIssuer() as issuer, LimitedDoor(world) as door:
        for key, value in door_env(door_url=door.url, issuer=issuer, mode="on").items():
            monkeypatch.setenv(key, value)
        yield door


@pytest.fixture
def from_linear(monkeypatch):
    """Every card whose lane the watchdog reads from Linear."""
    read: list[str] = []

    def one_branch(branch, _pr_refs, door_lanes, to_linear, **_kw):
        ident = reconcile.branch_card(branch["name"])
        if ident not in door_lanes:
            to_linear.append(ident)
            read.append(ident)

    monkeypatch.setattr(reconcile, "_flag_one_unlanded_branch", one_branch)
    monkeypatch.setattr(reconcile, "pr_head_refs", set)
    for name in ("_flag_hand_built_idle", "_lift_unlanded_notices"):
        monkeypatch.setattr(reconcile, name, lambda *_a, **_kw: None)
    monkeypatch.setattr(reconcile.hold_deadline, "settle", lambda *_a, **_kw: None)
    return read


def run_step(monkeypatch, idents):
    monkeypatch.setattr(reconcile, "card_branches", lambda: [
        {"name": f"agent/{i}-work", "sha": "a" * 40} for i in idents])
    reconcile.flag_unlanded_work()


def test_212_cards_are_asked_fifty_at_a_time_and_none_from_linear(
        monkeypatch, from_linear, capsys):
    cards = names(212)
    with door_with(monkeypatch, cards) as door:
        run_step(monkeypatch, cards)
    asked = door.questions()
    assert [len(q) for q in asked] == [50, 50, 50, 50, 12]
    assert sorted(i for q in asked for i in q) == cards, "each card once"
    assert from_linear == []
    assert bureau_read.enabled(), "the door stays open for the rest of the run"
    assert ("unlanded: card lanes — 212 from the door in 5 reads, 0 read from Linear"
            in capsys.readouterr().out)


def test_a_question_that_cannot_be_answered_leaves_only_its_own_cards(
        monkeypatch, from_linear):
    """The door doesn't hold one card of the second question."""
    cards = names(120)
    with door_with(monkeypatch, cards) as door:
        del door.world[cards[60]]
        run_step(monkeypatch, cards)
    assert [len(q) for q in door.questions()] == [50, 50, 20], "the third is still asked"
    assert from_linear == cards[50:100]


@pytest.mark.parametrize("count", [1, 212])
def test_a_door_that_stopped_earlier_counts_no_read(
        monkeypatch, from_linear, capsys, count):
    """The line names the questions sent, never the ones there would have been."""
    cards = names(count)
    with door_with(monkeypatch, cards) as door:
        monkeypatch.setitem(bureau_read._state, "disabled", "stopped-earlier")
        run_step(monkeypatch, cards)
    assert door.questions() == []
    assert from_linear == cards
    assert (f"unlanded: card lanes — 0 from the door in 0 reads, {count} read from Linear"
            in capsys.readouterr().out)


def test_no_card_to_ask_about_counts_no_read(monkeypatch, from_linear, capsys):
    with door_with(monkeypatch, []) as door:
        run_step(monkeypatch, [])
    assert door.questions() == [] and from_linear == []
    assert ("unlanded: card lanes — 0 from the door in 0 reads, 0 read from Linear"
            in capsys.readouterr().out)


def test_a_door_that_stops_is_not_asked_again(monkeypatch, from_linear, capsys):
    """The first question is answered; the second closes the door for the run."""
    cards = names(200)
    with door_with(monkeypatch, cards) as door:
        answer = door.answer

        def second_fails(endpoint, query):
            if len(door.questions()) > 1:
                return 503, {"error": {"code": "UNAVAILABLE"}}
            return answer(endpoint, query)

        monkeypatch.setattr(door, "answer", second_fails)
        run_step(monkeypatch, cards)
        assert not bureau_read.enabled()
        assert door.questions() == [cards[:50], cards[50:100]]
    assert from_linear == cards[50:]
    assert ("unlanded: card lanes — 50 from the door in 2 reads, 150 read from Linear"
            in capsys.readouterr().out)


def test_a_held_linear_key_still_skips_the_step(monkeypatch, from_linear):
    cards = names(120)
    with door_with(monkeypatch, cards) as door:
        door.routes["/cards"] = door.unknown("linear-hold")
        with pytest.raises(reconcile.BoardHeld):
            reconcile._unlanded_door_lanes(cards)
        # The limit is checked before the route, so a longer list would be 400.
        assert len(door.questions()) == 1
    assert from_linear == []


@pytest.mark.parametrize("count", [1, 49, 50])
def test_fifty_cards_or_fewer_are_one_question_as_before(monkeypatch, from_linear, count):
    cards = names(count)
    with door_with(monkeypatch, cards) as door:
        run_step(monkeypatch, cards)
    assert door.questions() == [cards]
    assert from_linear == []


def test_the_clients_limit_is_the_doors():
    assert bureau_read.CARDS_IDS_MAX == DOOR_LIMIT
