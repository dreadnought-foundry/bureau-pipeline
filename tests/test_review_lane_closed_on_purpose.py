"""RED-first: a pull request a person closed on purpose is not a run that died
(DRE-13094).

THE GAP: the sweep's nudge loop reads an `In Review` card with no OPEN pull
request as a dead run, posts `dead-run-requeue` and puts the card in Queued,
where `promote_ready` starts a build. A person who closed a stalled pull
request to keep its work therefore got that work built a second time.

FIX UNDER TEST — ahead of the dead-run count, the sweep reads the closed pull
request's timeline once and asks GitHub's own record who closed it:

  1. the head branch is gone                      -> requeued, as before
  2. its base branch was deleted at the close     -> requeued, as before
  3. the newest close is a person's account       -> the card stays In Review,
     with one `closed-on-purpose #<number>` comment, once per pull request
  4. a bot's account, or one GitHub cannot name   -> requeued, as before
  5. the pull request is not this repository's own -> requeued, as before
  6. another of its own is open or merged          -> requeued, as before

An unreadable pull request or timeline moves nothing and ends the pass red.

Driven through the real `main()` over a board that remembers what the sweep
wrote, with GitHub faked at `gh_read` so the lookup and the timeline reader
themselves run. `promote_ready` and `flag_stranded` are the real ones too.

Run: cd bureau-pipeline && python3 -m pytest tests/test_review_lane_closed_on_purpose.py -v
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/agent-bureau")
os.environ.setdefault("REPO_SLUG", "agent-bureau")
os.environ.setdefault("GH_TOKEN", "x")

import base_deleted_note  # noqa: E402
import reconcile  # noqa: E402
import routing_verdict  # noqa: E402

#: The real reader: tests/conftest.py answers it for every other suite.
REAL_CLOSE_RECORD = getattr(reconcile, "_close_record", None)

IDENT = "DRE-123"
EPIC = "DRE-100"
NUMBER = 62
BRANCH = f"agent/{IDENT}-the-work"
KEY = f"closed-on-purpose #{NUMBER}"
OPENING = f"🧹 Reconcile: {KEY}"
CLOSED_AT = "2026-12-01T18:00:00Z"
PERSON = {"__typename": "User", "login": "some-engineer"}
BOT = {"__typename": "Bot", "login": "some-worker-bot"}
FLEET = routing_verdict.verdict_comment("FLEET", "the acceptance criteria are unit-testable")


@pytest.fixture(autouse=True)
def _clean_sweep_state(monkeypatch):
    monkeypatch.setattr(reconcile, "REPO", "dreadnought-foundry/agent-bureau")
    monkeypatch.setattr(reconcile, "REPO_SLUG", "agent-bureau")
    if REAL_CLOSE_RECORD is not None:
        monkeypatch.setattr(reconcile, "_close_record", REAL_CLOSE_RECORD)
    # No phase of a pass reaches the network, whatever the shell carries: the
    # read door is off and no real credential is in reach.
    for name in ("GH_DISPATCH_TOKEN", "GH_READ_TOKEN", "BUREAU_READ",
                 "BUREAU_READ_URL", "BUREAU_READ_TOKEN_BROKER"):
        monkeypatch.delenv(name, raising=False)
    ledgers = (reconcile._write_failures, reconcile._read_failures,
               reconcile._stale_defects)
    for ledger in ledgers:
        ledger.clear()
    yield
    for ledger in ledgers:
        ledger.clear()


def _closed(at=CLOSED_AT, actor=PERSON):
    return {"__typename": "ClosedEvent", "createdAt": at, "actor": actor}


def _base_deleted(at=CLOSED_AT):
    return {"__typename": "BaseRefDeletedEvent", "createdAt": at}


def _pr(*, number=NUMBER, state="CLOSED", fork=False):
    return {
        "number": number,
        "url": f"https://github.com/dreadnought-foundry/agent-bureau/pull/{number}",
        "headRefName": BRANCH, "state": state, "comments": [],
        "headRefOid": "a" * 40, "baseRefName": "main", "isDraft": False,
        "author": {"login": f"app/{reconcile.WORKER_BOT_LOGIN}"},
        "isCrossRepository": fork,
    }


class World:
    """One card, its pull requests, and what GitHub answers about them."""

    def __init__(self, *prs, events=None, branch=True, comments=(), timeline=None,
                 fork=False):
        self.prs = list(prs)
        self.events = [_closed()] if events is None else events
        self.branch = branch
        #: `isCrossRepository` as the timeline read answers it
        self.fork = fork
        self.comments = list(comments)
        #: a verbatim answer, or an exception, in place of the built one
        self.timeline = timeline
        self.pr_list_error: Exception | None = None
        #: the same, for the look for another pull request on the card alone
        self.others_error: Exception | None = None
        #: that look's answer does not say whose pull request each one is
        self.others_unsaid = False
        self.state = "In Review"
        self.posted: list[str] = []
        self.moves: list[tuple] = []
        self.labels: list[tuple] = []
        self.timeline_reads: list[int] = []

    def card(self):
        return {
            "id": f"uuid-{IDENT}",
            "identifier": IDENT,
            "title": "Build the piece",
            "description": "**Repo:** agent-bureau\nwork\n\n## Acceptance criteria\n\n- [ ] it works\n",
            "createdAt": "2026-07-01T00:00:00.000Z",
            "updatedAt": "2026-12-01T18:00:00Z",
            "parent": {"identifier": EPIC, "state": {"name": "In Progress"}},
            "state": {"name": self.state},
            "labels": {"nodes": [{"name": "repo:agent-bureau"},
                                 {"name": "agent:engineer"}]},
            "children": {"nodes": []},
            "inverseRelations": {"nodes": []},
            "comments": {"nodes": [{"body": b} for b in reversed(self.comments)],
                         "pageInfo": {"hasNextPage": False, "endCursor": None}},
        }

    def gh_read(self, *args):
        if args[:2] == ("pr", "list"):
            if self.pr_list_error is not None:
                raise self.pr_list_error
            # As `gh` does: only the fields that were asked for.
            fields = args[args.index("--json") + 1].split(",")
            if "comments" not in fields and self.others_error is not None:
                raise self.others_error
            if "comments" not in fields and self.others_unsaid:
                fields.remove("isCrossRepository")
            return json.dumps([{k: v for k, v in pr.items() if k in fields}
                               for pr in self.prs])
        if args[:2] == ("api", "graphql"):
            query = next(a for a in args if a.startswith("query="))
            if "CLOSED_EVENT" not in query:
                raise reconcile.ReconcileReadError("not a read this test is about")
            self.timeline_reads.append(
                int(next(a for a in args if a.startswith("number=")).split("=")[1]))
            if isinstance(self.timeline, Exception):
                raise self.timeline
            if self.timeline is not None:
                return self.timeline
            asked = {"isCrossRepository": self.fork} if "isCrossRepository" in query else {}
            return json.dumps({"data": {"repository": {"pullRequest": {
                "headRef": {"name": BRANCH} if self.branch else None,
                "timelineItems": {"nodes": self.events}, **asked,
            }}}})
        return "[]"

    def _comment(self, ident, body, *_flags):
        self.posted.append(body)
        self.comments.append(body)

    def _move(self, ident, to, *rest, **_kw):
        self.moves.append((ident, to))
        self.state = to
        return True

    def sweep(self, capsys=None):
        """One full pass. Returns what it posted."""
        before = len(self.posted)
        reconcile._read_failures.clear()
        reconcile._write_failures.clear()
        self.nudge = MagicMock(return_value=True)
        self.redispatch = MagicMock(return_value=True)
        self.count_needles: list[str] = []

        def count(ident, needle, **_kw):
            self.count_needles.append(needle)
            return sum(1 for b in self.comments if needle in b)

        def active(states=reconcile.SWEEP_STATES, *_a, **_k):
            return [self.card()] if self.state in states else []

        phases = {name: MagicMock() for name in (
            "unstick_conflicts", "retrigger_dead_heads", "check_dependabot_capacity",
            "fix_approved_but_red", "close_finished_epics", "alarm_held_proofs",
            "report_fix_concurrency", "card_dependabot_prs", "review_dependabot_prs",
        )}
        ops = reconcile.linear_ops
        refused = subprocess.CompletedProcess([], 1, "", "HTTP 401: Bad credentials")
        with patch.multiple(
            reconcile, **phases,
            age_minutes=MagicMock(return_value=999),
            active_cards=MagicMock(side_effect=active),
            backlog_children=MagicMock(
                side_effect=lambda *a, **k: active((reconcile.QUEUE_LANE,))),
            gh_read=MagicMock(side_effect=self.gh_read),
            _nudge=self.nudge, redispatch=self.redispatch,
            epic_blockers_unmet=MagicMock(return_value=False),
            epic_thread=MagicMock(return_value=[]),
        ), patch.object(
            subprocess, "run", return_value=refused
        ), patch.object(
            reconcile.mid_epic, "last_green_light",
            return_value="2026-08-01T00:00:00.000Z",
        ), patch.object(
            reconcile.plan_critic, "promotion_refusal", return_value=None
        ), patch.object(
            ops, "gql", side_effect=ops.LinearError("Linear API returned 401")
        ), patch.object(ops, "lane_history", return_value=[]
        ), patch.object(ops, "count_comments", side_effect=count
        ), patch.object(ops, "cmd_comment", side_effect=self._comment
        ), patch.object(ops, "cmd_state", side_effect=self._move
        ), patch.object(ops, "cmd_advance", side_effect=self._move
        ), patch.object(
            ops, "add_label", side_effect=lambda *a, **k: self.labels.append(a)
        ):
            self.exit = None
            try:
                reconcile.main()
            except SystemExit as e:
                self.exit = e
        self.out = capsys.readouterr().out if capsys else ""
        return self.posted[before:]

    def assert_untouched(self):
        assert self.state == "In Review"
        assert self.moves == []
        assert self.labels == []
        self.nudge.assert_not_called()
        self.redispatch.assert_not_called()
        assert reconcile.DEAD_TAG not in self.count_needles, "no dead run is counted"

    def assert_requeued(self, posted):
        assert self.moves[0] == (IDENT, reconcile.QUEUE_LANE)
        assert any(b.startswith(f"🪦 {reconcile.DEAD_TAG}:") for b in posted), posted
        assert not any("closed-on-purpose" in b for b in posted), posted


# --------------------------------------------------------------------------- #
# the hold                                                                     #
# --------------------------------------------------------------------------- #

def test_the_replay_a_person_closed_it_and_kept_the_branch(capsys):
    """In Review, its pull request closed unmerged by a person's account, its
    branch kept. Before, it was requeued and built again."""
    world = World(_pr())
    posted = world.sweep(capsys)
    world.assert_untouched()
    assert len(posted) == 1, posted
    note = posted[0]
    assert note.startswith(OPENING)
    assert BRANCH not in note
    assert "kept" in note and "Planning" in note
    assert "Reopen" in note and "mark it ready if it's a draft" in note
    assert "Deleting the branch sends this card back to be built" in note
    assert _pr()["url"] in note
    assert reconcile.DEAD_TAG not in note, "it must never count as a strike"
    assert world.timeline_reads == [NUMBER], "one timeline read"
    assert KEY in world.out
    assert world.exit is None, world.exit


def test_two_full_sweeps_post_one_comment_and_nothing_else(capsys):
    """Promotion and the stranded watchdog run for real in both passes."""
    world = World(_pr())
    with patch.object(reconcile, "promote_ready", wraps=reconcile.promote_ready) as promote, \
            patch.object(reconcile, "flag_stranded", wraps=reconcile.flag_stranded) as stranded:
        first = world.sweep(capsys)
        world.assert_untouched()
        second = world.sweep(capsys)
        world.assert_untouched()
    assert promote.call_count == 2 and stranded.call_count == 2
    assert len(first) == 1 and second == []


def test_at_the_dead_run_cap_it_is_not_handed_to_the_planner():
    strikes = [f"🪦 {reconcile.DEAD_TAG}: gone"] * reconcile.REQUEUE_CAP
    world = World(_pr(), comments=strikes)
    posted = world.sweep()
    world.assert_untouched()
    assert [b.startswith(OPENING) for b in posted] == [True]


def test_another_pull_requests_comment_does_not_silence_this_one():
    """#62's line is not #629's, nor the other way round."""
    longer = f"🧹 Reconcile: closed-on-purpose #{NUMBER}9 — closed."
    world = World(_pr(), comments=[longer])
    assert len(world.sweep()) == 1
    world.assert_untouched()


def test_the_newest_close_is_the_one_judged():
    """A bot closed it, it was reopened, and then a person closed it."""
    world = World(_pr(), events=[_closed(CLOSED_AT, PERSON),
                                 _closed("2026-11-20T18:00:00Z", BOT)])
    assert len(world.sweep()) == 1
    world.assert_untouched()


@pytest.mark.parametrize("deleted_at", ["2026-12-01T18:00:01Z", "2026-12-01T17:54:59Z"],
                         ids=["after the close", "past the window"])
def test_a_base_deleted_outside_the_window_did_not_cause_the_close(deleted_at):
    assert base_deleted_note.WINDOW_SECONDS == 300
    world = World(_pr(), events=[_base_deleted(deleted_at), _closed()])
    assert len(world.sweep()) == 1
    world.assert_untouched()


# --------------------------------------------------------------------------- #
# what ends it                                                                 #
# --------------------------------------------------------------------------- #

def test_reopening_the_pull_request_ends_the_hold():
    world = World(_pr())
    world.sweep()
    world.prs = [_pr(state="OPEN")]
    posted = world.sweep()
    world.nudge.assert_called_once_with(reconcile.review_workflow(), NUMBER)
    assert len(posted) == 1 and reconcile.REVIEW_NUDGE_KEY in posted[0], posted
    assert world.moves == []


def test_a_newer_pull_request_ends_the_hold():
    world = World(_pr())
    world.sweep()
    world.prs = [_pr(), _pr(number=NUMBER + 1, state="OPEN")]
    world.sweep()
    world.nudge.assert_called_once_with(reconcile.review_workflow(), NUMBER + 1)


def test_sending_the_card_to_planning_ends_the_hold():
    """Back in Queued with a fresh FLEET verdict it is promoted like any other
    card, the closed pull request still its newest and the comment still on it."""
    world = World(_pr())
    world.sweep()
    assert any(b.startswith(OPENING) for b in world.comments)
    world.state = reconcile.QUEUE_LANE
    world.comments.append(FLEET)
    posted = world.sweep()
    assert world.moves == [(IDENT, "In Progress")], (world.moves, posted)
    assert any("Auto-promoted" in b for b in posted), posted


# --------------------------------------------------------------------------- #
# judged exactly as before                                                     #
# --------------------------------------------------------------------------- #

def test_no_pull_request_at_all_is_requeued_as_today():
    world = World()
    world.assert_requeued(world.sweep())
    assert world.timeline_reads == [], "nothing to read a timeline of"


@pytest.mark.parametrize("actor", [
    BOT, None, {"__typename": "Mannequin", "login": "x"},
], ids=["bot", "no longer named", "not a user"])
def test_a_close_by_anyone_but_a_person_is_requeued(actor):
    world = World(_pr(), events=[_closed(actor=actor)])
    world.assert_requeued(world.sweep())
    assert world.timeline_reads == [NUMBER]


@pytest.mark.parametrize("deleted_at", [CLOSED_AT, "2026-12-01T17:55:00Z"],
                         ids=["the same second", "the window's edge"])
def test_a_base_a_person_deleted_is_requeued(deleted_at):
    """GitHub names the person who deleted the base as the closer."""
    world = World(_pr(), events=[_base_deleted(deleted_at), _closed()])
    world.assert_requeued(world.sweep())


def test_a_head_branch_that_is_gone_is_requeued():
    world = World(_pr(), branch=False)
    world.assert_requeued(world.sweep())


def test_a_close_on_a_pull_request_that_is_not_our_own_is_requeued():
    world = World(_pr(fork=True), fork=True)
    world.assert_requeued(world.sweep())


@pytest.mark.parametrize("state", ["OPEN", "MERGED"])
def test_another_open_or_merged_pull_request_on_the_card_ends_the_hold(state):
    world = World(_pr(), _pr(number=NUMBER - 1, state=state))
    world.assert_requeued(world.sweep())


@pytest.mark.parametrize("other", [
    _pr(number=NUMBER - 1, state="OPEN", fork=True),
    _pr(number=NUMBER - 1, state="MERGED", fork=True),
    _pr(number=NUMBER - 1, state="CLOSED"),
    {**_pr(number=NUMBER - 1, state="OPEN"), "headRefName": f"agent/{IDENT}4-other"},
], ids=["not our own, open", "not our own, merged", "closed", "another card's"])
def test_a_pull_request_that_does_not_carry_the_card_leaves_the_hold(other):
    world = World(_pr(), other)
    assert len(world.sweep()) == 1
    world.assert_untouched()


# --------------------------------------------------------------------------- #
# an unread answer                                                             #
# --------------------------------------------------------------------------- #

def _answer(pull):
    if pull is not None:
        pull = {"isCrossRepository": False, **pull}
    return json.dumps({"data": {"repository": {"pullRequest": pull}}})


def _whole(**extra):
    return {"headRef": {"name": BRANCH}, "timelineItems": {"nodes": [_closed()]}, **extra}


@pytest.mark.parametrize("timeline", [
    reconcile.ReconcileReadError("gh api graphql failed rc=1: HTTP 502"),
    "not json",
    "[]",
    json.dumps({"errors": [{"message": "x"}], "data": None}),
    _answer(None),
    _answer({"timelineItems": {"nodes": [_closed()]}}),
    _answer({"headRef": {"name": BRANCH}, "timelineItems": None}),
    _answer({"headRef": {"name": BRANCH}, "timelineItems": {"nodes": []}}),
    _answer({"headRef": {"name": BRANCH}, "timelineItems": {"nodes": [None]}}),
    _answer({"headRef": {"name": BRANCH},
             "timelineItems": {"nodes": [_closed(at="yesterday")]}}),
    json.dumps({"data": {"repository": {"pullRequest": _whole()}}}),
    _answer(_whole(isCrossRepository=None)),
    _answer(_whole(isCrossRepository="false")),
], ids=["refused", "not-json", "a-list", "errors", "no-pull", "no-head-ref-answer",
        "no-items", "no-close", "null-event", "undated", "whose-not-said", "whose-null",
        "whose-a-word"])
def test_an_unread_timeline_moves_nothing_and_ends_the_pass_red(timeline, capsys):
    world = World(_pr(), timeline=timeline)
    assert world.sweep(capsys) == []
    world.assert_untouched()
    assert any(IDENT in f and f"#{NUMBER}" in f for f in reconcile._read_failures)
    assert f"{IDENT}" in world.out and "could not be read" in world.out
    assert world.exit is not None, "the pass ends red"


@pytest.mark.parametrize("how", ["refused", "whose-not-said"])
def test_an_unread_look_for_another_moves_nothing_and_ends_the_pass_red(how, capsys):
    world = World(_pr(), _pr(number=NUMBER - 1, state="OPEN"))
    world.others_unsaid = how == "whose-not-said"
    if how == "refused":
        world.others_error = reconcile.ReconcileReadError("gh pr list failed rc=1: HTTP 502")
    assert world.sweep(capsys) == []
    world.assert_untouched()
    assert any(IDENT in f and f"#{NUMBER}" in f for f in reconcile._read_failures)
    assert "could not be read" in world.out and world.exit is not None


def test_an_unread_pull_request_moves_nothing_and_ends_the_pass_red():
    world = World(_pr())
    world.pr_list_error = reconcile.ReconcileReadError("gh pr list failed rc=1: HTTP 403")
    assert world.sweep() == []
    world.assert_untouched()
    assert world.timeline_reads == []
    assert reconcile._read_failures and world.exit is not None


# --------------------------------------------------------------------------- #
# the records                                                                  #
# --------------------------------------------------------------------------- #

def test_the_comment_is_declared_an_undeclared_act_and_no_act_is_added():
    doc = json.loads((ROOT / "config" / "pipeline-acts.json").read_text(encoding="utf-8"))
    rows = [r for r in doc["unconverted"] if "CLOSED_ON_PURPOSE_KEY" in r.get("anchor", "")]
    assert [(r["file"], r["kind"]) for r in rows] == [
        ("scripts/reconcile.py", "undeclared-act")]
    assert not any("closed-on-purpose" in json.dumps(a) for a in doc["acts"])


def test_the_lane_contract_names_the_exception():
    doc = json.loads((ROOT / "config" / "lane-contract.json").read_text(encoding="utf-8"))
    lane = next(entry for entry in doc["lanes"] if entry["name"] == "In Review")
    assert "closed-on-purpose" in lane["clauses"]["exit"]["text"]


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
