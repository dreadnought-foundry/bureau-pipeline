"""A card another card's pull request delivers waits for it, and isn't built again (DRE-13580).

THE GAP: several pull requests are joined into one, which names the other cards on its
`Batch closes:` line, and their own are closed. The sweep finds a card's pull request by
branch name, so it read such a card as a build that died, requeued it and built it again.

UNDER TEST: `joined_pull.JoinedPulls.carrying`, then every place the sweep asks it — the
promotion of a Queued card, the WIP cap's exit, a start lane, and the review lane's requeue,
driven through the real `promote_ready` and `main()`.

Run: python3 -m pytest tests/test_joined_pull.py -v
"""
from __future__ import annotations

import json
import os
import re
import sys
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")
os.environ.setdefault("REPO_SLUG", "bureau-pipeline")

import joined_pull  # noqa: E402
import promotion_stall  # noqa: E402
import promotion_wait  # noqa: E402
import reconcile  # noqa: E402
import test_review_lane_closed_on_purpose as review  # noqa: E402
from test_promotion_wait import CARD, FLEET, _card  # noqa: E402
from test_stable_wait import _StableBoard  # noqa: E402

#: The real one: tests/conftest.py answers it for every other suite.
REAL = reconcile._joined_pulls
REPO = "dreadnought-foundry/bureau-pipeline"
KEY = "🧾 promotion-wait: in-joined-pull —"
JOINED = 500


@pytest.fixture(autouse=True)
def _the_real_read(monkeypatch):
    monkeypatch.setattr(reconcile, "_joined_pulls", REAL)
    for name in ("GH_DISPATCH_TOKEN", "GH_READ_TOKEN", "BUREAU_READ",
                 "BUREAU_READ_URL", "BUREAU_READ_TOKEN_BROKER"):
        monkeypatch.delenv(name, raising=False)
    ledgers = (reconcile._write_failures, reconcile._read_failures, reconcile._stale_defects)
    for ledger in ledgers:
        ledger.clear()
    yield
    for ledger in ledgers:
        ledger.clear()


def _pull(*cards, number=JOINED, state="open", merged=False, fork=False, body=None,
          branch="agent/DRE-900-four-in-one", landed=True):
    line = f"**Batch closes:** {', '.join(cards)}" if cards else ""
    return {"number": number, "state": state, "merged_at": "2026-12-27T01:00:00Z" if merged else None,
            "body": f"What's new: none\n\n{line}\n" if body is None else body,
            "isCrossRepository": fork, "branch": branch, "landed": landed}


def _old(pull):
    """Merged so long ago that the newest closed ones no longer list it."""
    return pull | {"old": True}


class GitHub:
    """The three reads `JoinedPulls` makes, answered from one list of pull requests."""

    def __init__(self, *pulls, fail=()):
        self.pulls, self.fail, self.calls = list(pulls), set(fail), []

    def __call__(self, *args):
        path = args[1] if args[0] == "api" else ""
        one = re.search(r"/pulls/(\d+)$", path)
        kind = "one" if one else "open" if "state=open" in path else "closed" \
            if "state=closed" in path else None
        if kind is None:
            return "[]"
        self.calls.append(kind)
        if kind in self.fail:
            raise reconcile.ReconcileReadError("gh api failed rc=1: HTTP 502")
        if one:
            return "\n".join(json.dumps(p) for p in self.pulls if p["number"] == int(one[1]))
        return "\n".join(json.dumps(p) for p in self.pulls
                         if p["state"] == kind and not (kind == "closed" and p.get("old")))


def _carrying(github, *bodies, card=CARD):
    return joined_pull.JoinedPulls(REPO, github).carrying(card, [FLEET, *bodies])


def _notice(number=JOINED, merged=False, card=CARD):
    return promotion_wait.notice("in-joined-pull", card, pull=number, merged=merged)


# --------------------------------------------------------------------------- #
# who carries a card                                                           #
# --------------------------------------------------------------------------- #

def test_an_open_pull_request_that_names_it_carries_it():
    assert _carrying(GitHub(_pull("DRE-7", CARD))) == (JOINED, False)


def test_one_that_merged_before_the_card_was_told_still_carries_it():
    """It merged between two passes, so no open one names the card any more."""
    assert _carrying(GitHub(_pull(CARD, state="closed", merged=True))) == (JOINED, True)


def test_one_closed_without_merging_carries_nothing():
    assert _carrying(GitHub(_pull(CARD, state="closed"))) is None
    assert _carrying(GitHub(_pull(CARD, state="closed")), _notice()) is None


def test_the_one_the_card_was_told_about_is_read_by_its_number():
    """However old it is."""
    github = GitHub(_old(_pull(CARD, state="closed", merged=True)))
    assert _carrying(github, _notice()) == (JOINED, True)
    assert "one" in github.calls


def test_a_card_taken_off_an_open_ones_line_is_free_again():
    """A mistaken id that somebody corrected. The card was told, and that one is still open."""
    assert _carrying(GitHub(_pull("DRE-7")), _notice()) is None


@pytest.mark.parametrize("old", [False, True])
def test_a_card_taken_off_the_line_stays_free_once_that_one_merges(old):
    done = _pull("DRE-7", state="closed", merged=True)
    assert _carrying(GitHub(_old(done) if old else done), _notice()) is None


@pytest.mark.parametrize("told", [False, True], ids=["never-told", "told"])
def test_a_merge_into_another_branch_delivers_nothing(told):
    done = _pull(CARD, state="closed", merged=True, landed=False)
    assert _carrying(GitHub(done), *[_notice()][:told]) is None


def test_a_new_routing_verdict_after_the_notice_lets_it_be_built_again():
    done = _pull(CARD, state="closed", merged=True)
    assert _carrying(GitHub(done), _notice(merged=True), FLEET) is None


def test_an_open_one_wins_over_one_that_was_closed():
    github = GitHub(_pull(CARD, state="closed"), _pull(CARD, number=501))
    assert _carrying(github, _notice()) == (501, False)


@pytest.mark.parametrize("pull", [
    _pull(body=f"It builds on {CARD}, and closes nothing else."),
    _pull(body=f"```\n**Batch closes:** {CARD}\n```"),
    _pull(body=f"**Batch closes:** {CARD} and more"),
    _pull(body=None) | {"body": None},
    _pull(CARD + "9"),
    _pull(CARD, fork=True),
    _pull(CARD, branch=f"agent/{CARD}-its-own-work"),
    _pull(CARD, branch="bot/merge-set"),
    _pull(CARD, branch="feature/agent/DRE-900-x"),
    _pull(CARD, branch="repair/0a146cadb"),
], ids=["prose", "fenced", "malformed", "no-body", "a-longer-number", "not-ours", "its-own",
        "a-bots", "no-card-branch", "a-repair-with-no-card"])
def test_only_our_own_declared_line_counts(pull):
    assert _carrying(GitHub(pull)) is None


def test_a_notice_that_only_quotes_the_line_is_not_one():
    done = _old(_pull(CARD, state="closed", merged=True))
    assert _carrying(GitHub(done), f"> {_notice()}") is None


def test_the_two_lists_are_read_once_for_a_whole_pass():
    github = GitHub(_pull(CARD))
    pulls = joined_pull.JoinedPulls(REPO, github)
    for n in range(20):
        pulls.carrying(f"DRE-{n}", [FLEET])
    assert github.calls == ["open", "closed"]


def test_a_list_that_failed_is_not_asked_again_for_the_next_card():
    github = GitHub(fail=["open"])
    pulls = joined_pull.JoinedPulls(REPO, github)
    for n in range(5):
        with pytest.raises(reconcile.ReconcileReadError):
            pulls.carrying(f"DRE-{n}", [FLEET])
    assert github.calls == ["open"]


@pytest.mark.parametrize("fail", ["open", "closed", "one"])
def test_a_read_that_fails_is_never_no(fail):
    with pytest.raises(reconcile.ReconcileReadError):
        _carrying(GitHub(fail=[fail]), _notice())


@pytest.mark.parametrize("answer", [
    "not json", '{"number": 5}', '"words"', "7", json.dumps(_pull(CARD, fork=None))])
def test_an_answer_that_cannot_be_read_is_never_no(answer):
    with pytest.raises(joined_pull.Unread):
        joined_pull.JoinedPulls(REPO, lambda *_a: answer).carrying(CARD, [FLEET])


# --------------------------------------------------------------------------- #
# a Queued card                                                                #
# --------------------------------------------------------------------------- #

class Board(_StableBoard):
    def __init__(self, github, *bodies, epic_gate=False, **card):
        super().__init__(_card(bodies=bodies, **card))
        self.answers, self.epic_gate, self.card = github, epic_gate, card

    def promote(self, *a, **kw):
        # As the next pass finds them: what was said is on the card.
        self.cards = [_card(bodies=tuple(self.comments_on()), **self.card)] if self.comments_on() else self.cards
        with patch.object(reconcile, "_gh_for_joined", self.answers):
            return super().promote(*a, **kw)

    def said(self):
        return [c for c in self.comments_on() if c.startswith(KEY)]


def test_a_queued_card_waits_and_is_told_once():
    board = Board(GitHub(_pull(CARD)))
    assert board.promote() == 0 and board.promote() == 0
    assert board.advanced() == [] and board.stood == []
    [said] = board.said()
    assert f"#{JOINED}" in said.splitlines()[0]
    assert "by hand" in said, "a live project closes no card this way"


def test_it_still_waits_once_that_one_merged_and_says_to_close_it():
    board = Board(GitHub(_pull(CARD)))
    board.promote()
    board.answers = GitHub(_pull(CARD, state="closed", merged=True))
    assert board.promote() == 0 and board.promote() == 0
    assert board.advanced() == []
    first, second = board.said()
    assert "has merged" in second and "close" in second.lower()


def test_it_is_promoted_when_that_one_closes_without_merging():
    board = Board(GitHub(_pull(CARD)))
    board.promote()
    board.answers = GitHub(_pull(CARD, state="closed"))
    assert board.promote() == 1
    assert board.advanced() == ["In Progress"]


def test_a_card_nobody_names_is_promoted_as_before():
    board = Board(GitHub(_pull("DRE-7")))
    assert board.promote() == 1 and board.said() == []


def test_an_unread_answer_promotes_nothing_and_is_on_the_read_ledger():
    board = Board(GitHub(fail=["open"]))
    assert board.promote() == 0
    assert board.advanced() == [] and board.comments_on() == []
    assert any(CARD in f for f in board.read_failures)


@pytest.mark.parametrize("claims", [set(), {"DRE-6427"}],
                         ids=["the-fresh-read-holds-it", "no-read-holds-it"])
def test_a_prose_claim_never_forgets_the_failed_read(claims):
    """The prose gate makes fresh reads of its own. Their success is not this read's, so the
    card is neither promoted (the claim holds) nor sent to Triage (it doesn't)."""
    board = Board(GitHub(fail=["open"]), description="Build it.\n\n**Blocked by:** DRE-6427\n")
    with patch.object(reconcile, "fresh_undeclared_claims", return_value=(claims, None)) as fresh, \
            patch.object(reconcile, "archived_history", return_value=(set(), None)):
        assert board.promote() == 0
    assert fresh.called, "the card never reached the prose gate"
    assert board.advanced() == [] and board.comments_on() == []
    assert any(CARD in f for f in board.read_failures)


def _mid_epic(_board):
    return patch.object(reconcile.mid_epic, "promotion_refusal", return_value="no verdict")


@contextmanager
def _sent_back(board):
    with patch.multiple(reconcile.routing_verdict,
                        newest_verdict_at=lambda *_a: "2026-12-01T00:00:00.000Z",
                        stale_verdict_refusal=lambda *_a, **_k: "stale",
                        sent_back_at=lambda *_a: "2026-12-02T00:00:00.000Z"), \
            patch.object(reconcile, "_park_in_intake", side_effect=lambda ident: board.writes.append(
                ("advance", ident, "Intake"))):
        yield


def _agent_blocker(board):
    blocker = reconcile.blocker_class.Blocker("question", "which one?", "")
    act = lambda card, *_a, **_k: board.writes.append(  # noqa: E731
        ("advance", card["identifier"], "Green Light"))
    return patch.multiple(reconcile, open_agent_blocker=lambda _card: blocker,
                          promote_ready=partial(reconcile.promote_ready, resolve_blockers=True),
                          blocker_resolve=type("R", (), {"resolve_blocker": staticmethod(act)}))


@pytest.mark.parametrize("gate, lane, card", [
    (_mid_epic, "Planning", {"epic_lane": "In Progress"}),
    (_sent_back, "Intake", {}),
    (_agent_blocker, "Green Light", {}),
], ids=["to-planning", "sent-back", "agent-blocker"])
def test_a_gate_that_moves_a_card_waits_for_the_answer(gate, lane, card):
    """A card another pull request delivers never reaches these, so unread it isn't moved."""
    control = Board(GitHub(), **card)
    with gate(control):
        control.promote()
    assert control.advanced() == [lane], "the gate moves the card when the read answers"

    board = Board(GitHub(fail=["open"]), **card)
    with gate(board):
        assert board.promote() == 0
    assert board.advanced() == [] and board.comments_on() == []
    assert any(CARD in f for f in board.read_failures)


def test_a_card_the_cap_holds_is_told_too():
    """Else, once the merged one falls off the newest-closed list, it would be built."""
    board = Board(GitHub(_pull(CARD, state="closed", merged=True)))
    assert board.promote(reconcile.MAX_WIP) == 0
    [said] = board.said()
    assert f"#{JOINED}" in said and "has merged" in said
    board.answers = GitHub(_old(_pull(CARD, state="closed", merged=True)))
    assert board.promote() == 0 and board.advanced() == []


@pytest.mark.parametrize("held", [
    {"epic_lane": "Green Light"},
    {"epic_lane": "In Progress", "epic_gate": True},
    {"blockers": {"DRE-6426": "In Progress"}},
], ids=["its-epic-is-not-active", "the-epic-gate", "an-open-blocker"])
def test_a_card_another_gate_holds_is_told_too(held):
    """Told while the gate holds it, so it isn't built the day the gate opens."""
    board = Board(GitHub(_pull(CARD, state="closed", merged=True)), **held)
    assert board.promote() == 0 and board.promote() == 0
    assert len(board.said()) == 1


def test_a_failed_read_leaves_a_card_another_gate_holds_to_that_gate():
    board = Board(GitHub(fail=["open"]), epic_lane="Green Light")
    assert board.promote() == 0
    assert board.said() == [] and board.read_failures == []
    assert any("epic-not-active" in c for c in board.comments_on())


def test_an_epic_is_never_asked_about():
    github = GitHub(_pull(CARD))
    board = Board(github, title="[EPIC] Rotate the secrets")
    assert board.promote() == 0
    assert board.said() == [] and github.calls == []


def test_a_failed_read_leaves_a_card_the_cap_holds_to_the_cap():
    board = Board(GitHub(fail=["open"]))
    assert board.promote(reconcile.MAX_WIP) == 0
    assert board.said() == [] and board.read_failures == []
    assert any("wip-cap" in c for c in board.comments_on())


def test_while_it_is_open_the_notice_says_how_to_free_the_card():
    said = _notice()
    assert "off that line" in said and "Planning" not in said
    assert "Planning" in _notice(merged=True)


# --------------------------------------------------------------------------- #
# a start lane                                                                 #
# --------------------------------------------------------------------------- #

def _start_lane(github, *, started, alive=False):
    world = review.World()
    world.state = "In Progress"
    with patch.object(reconcile, "_gh_for_joined", github), \
            patch.object(reconcile, "REPO", "dreadnought-foundry/agent-bureau"), \
            patch.object(reconcile, "REPO_SLUG", "agent-bureau"), \
            patch.object(reconcile, "build_started", return_value=started), \
            patch.object(reconcile, "build_run_refusal", return_value="it runs" if alive else None), \
            patch.object(reconcile, "agent_run_alive", return_value=alive), \
            patch.object(reconcile, "promote_ready", return_value=0), \
            patch.object(reconcile, "flag_stranded", return_value=set()):
        world.sweep()
    return world


@pytest.mark.parametrize("started", [False, True], ids=["never-started", "its-run-is-gone"])
@pytest.mark.parametrize("merged", [False, True])
def test_a_start_lane_card_goes_to_queued_and_is_not_built_again(started, merged):
    github = GitHub(_pull(review.IDENT, state="closed" if merged else "open", merged=merged))
    world = _start_lane(github, started=started)
    assert world.moves == [(review.IDENT, reconcile.QUEUE_LANE)]
    world.redispatch.assert_not_called()
    assert [b.startswith(KEY) for b in world.posted] == [True]
    assert reconcile.DEAD_TAG not in world.count_needles


@pytest.mark.parametrize("started", [False, True], ids=["never-started", "its-run-is-gone"])
def test_a_start_lane_card_is_left_alone_while_nobody_can_say(started):
    world = _start_lane(GitHub(fail=["open"]), started=started)
    assert world.moves == [] and world.posted == [] and world.exit is not None
    world.redispatch.assert_not_called()


@pytest.mark.parametrize("started", [False, True], ids=["never-started", "its-run-is-gone"])
def test_a_start_lane_card_whose_run_is_alive_is_not_asked_about(started):
    github = GitHub(_pull(review.IDENT))
    world = _start_lane(github, started=started, alive=True)
    assert world.moves == [] and world.posted == [] and github.calls == []


def test_a_start_lane_card_nobody_names_is_started_again_as_before():
    world = _start_lane(GitHub(), started=False)
    world.redispatch.assert_called_once()
    world = _start_lane(GitHub(), started=True)
    assert world.moves == [(review.IDENT, reconcile.QUEUE_LANE)]
    assert any(b.startswith(f"🪦 {reconcile.DEAD_TAG}:") for b in world.posted)


# --------------------------------------------------------------------------- #
# the review lane                                                              #
# --------------------------------------------------------------------------- #

def _sweep(github, *prs, capsys=None, **kw):
    world = review.World(*prs, **kw)
    with patch.object(reconcile, "_gh_for_joined", github), \
            patch.object(reconcile, "REPO", "dreadnought-foundry/agent-bureau"), \
            patch.object(reconcile, "REPO_SLUG", "agent-bureau"), \
            patch.object(reconcile, "_close_record", review.REAL_CLOSE_RECORD):
        world.sweep(capsys)
    return world


@pytest.mark.parametrize("how", ["branch-deleted", "a-bot-closed-it", "a-person-closed-it",
                                 "never-had-one"])
@pytest.mark.parametrize("merged", [False, True])
def test_a_review_lane_card_goes_to_queued_without_a_dead_run(how, merged):
    prs, kw = [review._pr()], {}
    if how == "branch-deleted":
        kw["branch"] = False
    elif how == "a-bot-closed-it":
        kw["events"] = [review._closed(actor=review.BOT)]
    elif how == "never-had-one":
        prs = []
    github = GitHub(_pull(review.IDENT, state="closed" if merged else "open", merged=merged))
    world = _sweep(github, *prs, **kw)
    assert world.moves == [(review.IDENT, reconcile.QUEUE_LANE)], "queued, and not built"
    assert [b.startswith(KEY) for b in world.posted] == [True]
    assert not any(reconcile.DEAD_TAG in b for b in world.posted)
    assert reconcile.DEAD_TAG not in world.count_needles
    assert world.exit is None, world.exit


def test_an_unread_answer_moves_no_review_lane_card_and_ends_the_pass_red():
    world = _sweep(GitHub(fail=["open"]), review._pr())
    world.assert_untouched()
    assert world.posted == [] and world.exit is not None


def test_a_review_lane_card_nobody_names_is_requeued_as_before():
    world = _sweep(GitHub(), review._pr(), branch=False)
    world.assert_requeued(world.posted)


# --------------------------------------------------------------------------- #
# the records                                                                  #
# --------------------------------------------------------------------------- #

def test_it_is_a_declared_wait_and_never_clocked():
    assert promotion_wait.REASONS[-1] == promotion_wait.IN_JOINED_PULL == "in-joined-pull"
    assert promotion_wait.IN_JOINED_PULL not in promotion_stall.CLOCKED_TAGS
    assert promotion_wait.IN_JOINED_PULL not in promotion_stall.HELD_TAGS


def test_the_documents_and_the_registry_name_it():
    for path in ("config/pipeline-acts.json", "docs/holds.md", "standards/card-quality.md"):
        assert "in-joined-pull" in (ROOT / path).read_text(encoding="utf-8"), path
    lanes = json.loads((ROOT / "config" / "lane-contract.json").read_text(encoding="utf-8"))["lanes"]
    [lane] = [entry for entry in lanes if entry["name"] == "In Review"]
    assert "in-joined-pull" in lane["clauses"]["exit"]["text"]
