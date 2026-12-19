"""RED-first: a pre-launch project's polish card waits on its polish list (DRE-10831).

THE RULE. The CEO agreed "group and freeze" on 2026-12-14 (epic DRE-10828, key
`group-prs`): until a `prelaunch` project's first version ships, a follow-up is
built only when a first-version flow needs it, and the rest goes on a polish
list. The list's home is the `polish-list` label, and `scripts/polish_list.py`
is the one reader of it — the sweep, the follow-up writer (DRE-10842) and the
groomer (DRE-10833) all ask it.

WHAT IS UNDER TEST, and every one of these fails before the change:

  1. `polish_list` itself: `labeled` in any case, `frozen` only for the label
     together with `release_stage.PRELAUNCH`, and `reason(repo)`;
  2. `promote_ready` leaves a Queued FLEET card wearing the label in Queued
     while its own repo reads `prelaunch`, says one `promotion: <card>
     polish-list — ` line, posts nothing and records no refusal; promotes it
     as any card when the stage reads `live` or cannot be read, or once the
     label is gone; and reads the stage once per pass;
  3. the Urgent fast path never moves a polish card, in any stage, and leaves
     a card a batch absorbed in Intake — off one team-wide read of open
     cards' `Batch closes:` lines, whichever repo's sweep meets it, with no
     stage read at all. Neither hold posts a receipt or spends a cap slot;
  4. the ledger row the new read rides on says so, and the proof may quote
     the promotion line.

Run: cd bureau-pipeline && python3 -m pytest tests/test_polish_list.py -v
"""
from __future__ import annotations

import json
import os
import re
import sys
from datetime import timedelta
from pathlib import Path
from unittest import mock
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")
os.environ.setdefault("REPO_SLUG", "bureau-pipeline")
os.environ.setdefault("GH_TOKEN", "x")

import bureau_read  # noqa: E402
import linear_teams  # noqa: E402
import polish_list  # noqa: E402
import promotion_stall  # noqa: E402
import reconcile  # noqa: E402
import release_stage  # noqa: E402
import routing_verdict  # noqa: E402
import test_reconcile_read_door as door_world  # noqa: E402 — the door-on world
from test_intake_urgent_fast_path import (  # noqa: E402,F401 — `_standing_card` is a fixture
    Board,
    _ship,
    _standing_card,
    card,
    wired,
)

FLEET = routing_verdict.verdict_comment("FLEET", "the acceptance criteria are unit-testable")
DELTASOLV = "DeltaSolv/deltasolv"
PIPELINE = "dreadnought-foundry/bureau-pipeline"
HOLD_OPENER = "promotion: {} polish-list — "


# --------------------------------------------------------------------------- #
# 1. the reader                                                                #
# --------------------------------------------------------------------------- #

def test_the_label_is_spelled_once():
    assert polish_list.LABEL == "polish-list"


@pytest.mark.parametrize("labels", [
    ["polish-list"], ["POLISH-LIST"], ["repo:deltasolv", "Polish-List"],
    [{"name": "polish-list"}],
])
def test_labeled_reads_the_label_in_any_case(labels):
    assert polish_list.labeled(labels) is True


@pytest.mark.parametrize("labels", [[], None, ["repo:deltasolv"], ["polish"],
                                    ["polish-list-2"], [{"name": "hand-built"}]])
def test_labeled_is_false_without_the_label(labels):
    assert polish_list.labeled(labels) is False


def test_frozen_only_for_the_label_and_prelaunch():
    assert polish_list.frozen(["polish-list"], release_stage.PRELAUNCH) is True
    assert polish_list.frozen(["Polish-List"], "prelaunch") is True


@pytest.mark.parametrize("labels,stage", [
    (["polish-list"], release_stage.LIVE),
    (["polish-list"], None),
    (["polish-list"], "Prelaunch"),
    (["polish-list"], ""),
    ([], release_stage.PRELAUNCH),
    (["repo:deltasolv"], release_stage.PRELAUNCH),
    (None, None),
])
def test_frozen_is_false_for_every_other_pairing(labels, stage):
    assert polish_list.frozen(labels, stage) is False


def test_reason_is_the_promotion_lines_text():
    said = polish_list.reason(DELTASOLV)
    assert said == (f"{DELTASOLV} is prelaunch; frozen until the project is marked "
                    "live or a person removes the label")


# --------------------------------------------------------------------------- #
# 2. promote_ready — the sweep's own repo                                      #
# --------------------------------------------------------------------------- #

def _queued(identifier="DRE-7001", *, polish=True):
    """A Queued one-off: a FLEET verdict, its one blocker Done, this repo's."""
    labels = ["repo:deltasolv"] + (["polish-list"] if polish else [])
    return {
        "id": f"uuid-{identifier}",
        "identifier": identifier,
        "title": f"follow-up {identifier}",
        "description": "A follow-up the review asked for.\n\n**Blocked by:** DRE-7000",
        "createdAt": "2026-12-01T00:00:00.000Z",
        "parent": None,
        "labels": {"nodes": [{"name": n} for n in labels]},
        "comments": {"nodes": [{"body": FLEET}]},
        "inverseRelations": {"nodes": [
            {"type": "blocks",
             "issue": {"identifier": "DRE-7000", "state": {"name": "Done"}}}]},
    }


class _Stage:
    """`release_stage.read_repo`, stubbed: counts every read and names the repo."""

    def __init__(self, stage=release_stage.PRELAUNCH):
        self.stage = stage
        self.asked: list[str] = []

    def __call__(self, repo):
        self.asked.append(repo)
        return release_stage.Reading(self.stage, "stubbed", None)


class _Queue:
    """`promote_ready` over a Queued roster, every gate not under test open."""

    def __init__(self, *cards):
        self.cards = list(cards)
        self.moved: list[tuple[str, str]] = []
        self.posted: list[tuple[str, str]] = []
        self.refused: list[str] = []

    def promote(self, stage_reader, active_count=0):
        real_idle = promotion_stall.idle_board

        def idle(active, spent, cap, refused, now):
            self.refused = [r.identifier for r in refused]
            return real_idle(active, spent, cap, refused, now)

        with patch.object(reconcile, "REPO", DELTASOLV), patch.object(
            reconcile, "REPO_SLUG", "deltasolv"
        ), patch.object(
            reconcile.release_stage, "read_repo", side_effect=stage_reader
        ), patch.object(
            reconcile, "backlog_children", return_value=self.cards
        ), patch.object(
            reconcile, "epic_blockers_unmet", return_value=False
        ), patch.object(
            reconcile, "card_state", return_value="Done"
        ), patch.object(
            reconcile.plan_critic, "promotion_refusal", return_value=None
        ), patch.object(
            reconcile.routing_verdict, "lane_moves", return_value=[]
        ), patch.object(
            promotion_stall, "idle_board", side_effect=idle
        ), patch.object(
            reconcile.linear_ops, "cmd_advance",
            side_effect=lambda i, to, frm, *a: self.moved.append((i, to)),
        ), patch.object(
            reconcile.linear_ops, "add_label", return_value=None
        ), patch.object(
            reconcile.linear_ops, "cmd_comment",
            side_effect=lambda i, b, *a: self.posted.append((i, b)),
        ), patch.object(
            reconcile.linear_ops, "first_comment_at", return_value=None
        ), patch.object(
            reconcile.linear_ops, "count_comments", return_value=0
        ):
            return reconcile.promote_ready(active_count=active_count)


@pytest.fixture(autouse=True)
def _clear():
    ledgers = (reconcile._write_failures, reconcile._read_failures,
               reconcile._degraded, reconcile._stale_defects)
    for ledger in ledgers:
        ledger.clear()
    yield
    for ledger in ledgers:
        ledger.clear()


@pytest.fixture(autouse=True)
def _door_off(monkeypatch):
    monkeypatch.delenv("BUREAU_READ", raising=False)


def _promotion_lines(out, ident):
    return [line for line in out.splitlines()
            if line.startswith(HOLD_OPENER.format(ident))]


class TestAPolishCardInAPrelaunchRepoIsFrozen:
    def test_it_is_not_moved_and_says_one_line(self, capsys):
        queue = _Queue(_queued())
        assert queue.promote(_Stage()) == 0
        assert queue.moved == []
        [line] = _promotion_lines(capsys.readouterr().out, "DRE-7001")
        assert line == ("promotion: DRE-7001 polish-list — " + polish_list.reason(DELTASOLV))
        assert "deltasolv is prelaunch" in line.lower()

    def test_nothing_is_posted_on_the_card(self):
        queue = _Queue(_queued())
        queue.promote(_Stage())
        assert [b for i, b in queue.posted if i == "DRE-7001"] == []

    def test_it_is_a_declared_wait_never_a_refusal(self, capsys):
        queue = _Queue(_queued())
        queue.promote(_Stage(), active_count=0)
        assert "DRE-7001" not in queue.refused
        assert promotion_stall.IDLE_LINE_OPENER not in capsys.readouterr().out
        assert reconcile._stale_defects == []

    def test_a_card_without_the_label_beside_it_is_promoted(self):
        queue = _Queue(_queued("DRE-7001"), _queued("DRE-7002", polish=False))
        assert queue.promote(_Stage()) == 1
        assert queue.moved == [("DRE-7002", "In Progress")]

    def test_the_stage_is_read_for_the_sweeps_own_repo(self):
        stage = _Stage()
        _Queue(_queued()).promote(stage)
        assert stage.asked == [DELTASOLV]


class TestOtherwiseItPromotesAsAnyCard:
    def test_live_promotes_it(self, capsys):
        queue = _Queue(_queued())
        assert queue.promote(_Stage(release_stage.LIVE)) == 1
        assert queue.moved == [("DRE-7001", "In Progress")]
        assert _promotion_lines(capsys.readouterr().out, "DRE-7001") == []

    def test_a_stage_that_cannot_be_read_reads_live_and_promotes_it(self):
        """The real reader, its `gh` failing: the reader's own rule says `live`."""
        def refused(args):
            raise RuntimeError("HTTP 502: bad gateway")

        queue = _Queue(_queued())
        with patch.object(release_stage, "_gh", side_effect=refused):
            assert queue.promote(release_stage.read_repo) == 1
        assert queue.moved == [("DRE-7001", "In Progress")]

    def test_the_label_removed_promotes_it_on_the_next_pass(self):
        held = _queued()
        queue = _Queue(held)
        assert queue.promote(_Stage()) == 0
        held["labels"]["nodes"] = [{"name": "repo:deltasolv"}]
        assert queue.promote(_Stage()) == 1
        assert queue.moved == [("DRE-7001", "In Progress")]

    def test_the_same_card_unlabeled_promotes_the_same_way(self):
        unlabeled = _Queue(_queued(polish=False))
        labeled_live = _Queue(_queued())
        assert unlabeled.promote(_Stage()) == labeled_live.promote(
            _Stage(release_stage.LIVE)) == 1
        assert unlabeled.moved == labeled_live.moved


@pytest.mark.parametrize("count", [1, 2, 5])
def test_the_stage_is_read_once_per_pass_whatever_the_number_of_cards(count):
    stage = _Stage()
    cards = [_queued(f"DRE-70{n:02d}") for n in range(1, count + 1)]
    queue = _Queue(*cards, _queued("DRE-7099", polish=False))
    queue.promote(stage)
    assert len(stage.asked) == 1
    queue.promote(stage)
    assert len(stage.asked) == 2


def test_a_frozen_card_is_never_counted_or_named_waiting_for_a_slot(capsys):
    """With the cap full, the `WIP budget spent` line counts the cards waiting
    for a slot — a frozen card waits for a launch, not a slot. DRE-7005 is
    Urgent, so it is ordered ahead of the lower-numbered frozen DRE-7001."""
    urgent = _queued("DRE-7005", polish=False)
    urgent["priority"] = reconcile.URGENT_PRIORITY
    queue = _Queue(urgent, _queued("DRE-7001"))
    assert queue.promote(_Stage(), active_count=reconcile.MAX_WIP) == 0
    assert queue.moved == []
    out = capsys.readouterr().out
    [spent] = [line for line in out.splitlines()
               if line.startswith("promotion: WIP budget spent")]
    assert spent.endswith(
        "1 candidate(s) not considered this sweep, lowest-numbered DRE-7005")
    assert "DRE-7001" not in spent
    assert _promotion_lines(out, "DRE-7001")


# --------------------------------------------------------------------------- #
# 3. the Urgent fast path — every repo's Intake                                #
# --------------------------------------------------------------------------- #

BATCH = "DRE-8800"


def _batch(identifier=BATCH, *, names=("DRE-202",), repo="deltasolv",
           state_type="started", line=None):
    """An open card carrying a `Batch closes:` line — absent from the board."""
    if line is None:
        line = f"**Batch closes:** {', '.join(names)}"
    return {
        "identifier": identifier,
        "description": f"Group of follow-ups.\n\n{line}\n",
        "labels": {"nodes": [{"name": f"repo:{repo}"}]},
        "state": {"type": state_type},
    }


class BatchBoard(Board):
    """The fast path's board, plus the one team-wide read of open cards'
    `Batch closes:` lines. Every such read is counted."""

    def __init__(self, cards, batches=(), *, fail=None):
        super().__init__(cards)
        self.batches = list(batches)
        self.fail = fail
        self.batch_reads: list[dict] = []

    def gql_paged(self, query, variables=None, *, connection="issues"):
        if "Batch closes:" in query:
            self.batch_reads.append({"query": query, "variables": variables})
            if self.fail is not None:
                raise self.fail
            return [dict(b) for b in self.batches]
        return super().gql_paged(query, variables, connection=connection)


def _urgent(identifier, *, hours=2, labels=("repo:deltasolv",)):
    c = card(identifier, raised=_ship() + timedelta(hours=hours))
    c["labels"] = {"nodes": [{"name": n} for n in labels]}
    return c


def _run(board, repo=PIPELINE, slug="bureau-pipeline", stage=None):
    """`advance_urgent_intake` as `repo`'s sweep. Every stage read is a mock,
    asserted on afterwards: the fast path makes none."""
    stage = stage or mock.Mock(return_value=release_stage.Reading(
        release_stage.LIVE, "stubbed", None))
    gh = mock.Mock(side_effect=AssertionError("no stage read in the fast path"))
    with patch.object(reconcile, "REPO", repo), patch.object(
            reconcile, "REPO_SLUG", slug), patch.object(
            release_stage, "read_repo", stage), patch.object(
            release_stage, "_gh", gh), wired(board):
        moved = reconcile.advance_urgent_intake()
    assert stage.call_count == 0, "the fast path read a stage"
    assert gh.call_count == 0, "the fast path read a stage"
    return moved


def _lines(out, opener):
    return [line for line in out.splitlines() if line.startswith(opener)]


def _the_two():
    """DRE-201 wears the label; DRE-202 rides in DRE-8800's batch. Both raised
    first, so a slot either took would cost one of the three plain cards."""
    return [_urgent("DRE-201", hours=1, labels=("repo:deltasolv", "polish-list")),
            _urgent("DRE-202", hours=1),
            _urgent("DRE-203", hours=3), _urgent("DRE-204", hours=4),
            _urgent("DRE-205", hours=5)]


class TestTheFastPathHoldsBoth:
    def test_neither_is_moved_and_each_says_its_line(self, capsys):
        board = BatchBoard(_the_two(), [_batch()])
        moved = _run(board)
        assert board.lane("DRE-201") == "Intake"
        assert board.lane("DRE-202") == "Intake"
        assert "DRE-201" not in moved and "DRE-202" not in moved
        out = capsys.readouterr().out
        [polish] = _lines(out, "urgent-fast-path: DRE-201 polish-list — ")
        assert polish == (
            "urgent-fast-path: DRE-201 polish-list — on its project's polish list; "
            "the fast path never moves a polish card, and a person removes the label "
            "to send it by Urgent")
        [rides] = _lines(out, "urgent-fast-path: DRE-202 rides in ")
        assert rides == (
            f"urgent-fast-path: DRE-202 rides in {BATCH} — named on its Batch "
            "closes: line; left in Intake for the batch's pull request to close")

    def test_neither_gets_a_receipt(self):
        board = BatchBoard(_the_two(), [_batch()])
        _run(board)
        assert board.rule_comments("DRE-201") == []
        assert board.rule_comments("DRE-202") == []
        assert [i for i, _ in board.posted if i in ("DRE-201", "DRE-202")] == []

    def test_neither_spends_a_slot_of_the_cap(self):
        board = BatchBoard(_the_two(), [_batch()])
        moved = _run(board)
        assert reconcile.URGENT_SWEEP_CAP == 3
        assert moved == {"DRE-203", "DRE-204", "DRE-205"}

    def test_the_batch_card_is_absent_from_the_sweeps_board(self):
        board = BatchBoard(_the_two(), [_batch()])
        _run(board)
        assert BATCH not in board.cards
        assert len(board.batch_reads) == 1


def test_the_absorbed_card_is_held_by_deltasolvs_own_sweep_too(capsys):
    board = BatchBoard([_urgent("DRE-202")], [_batch()])
    moved = _run(board, repo=DELTASOLV, slug="deltasolv")
    assert moved == set() and board.lane("DRE-202") == "Intake"
    assert _lines(capsys.readouterr().out, "urgent-fast-path: DRE-202 rides in DRE-8800 — ")


def test_the_polish_card_is_held_when_its_repo_would_read_live(capsys):
    live = mock.Mock(return_value=release_stage.Reading(release_stage.LIVE, "live", None))
    board = BatchBoard([_urgent("DRE-201", labels=("repo:deltasolv", "Polish-List"))])
    moved = _run(board, repo=DELTASOLV, slug="deltasolv", stage=live)
    assert moved == set() and board.lane("DRE-201") == "Intake"
    assert _lines(capsys.readouterr().out, "urgent-fast-path: DRE-201 polish-list — ")


def test_the_polish_card_is_decided_before_the_history_read():
    board = BatchBoard([_urgent("DRE-201", labels=("polish-list",))])
    with patch.object(board, "gql_paged", wraps=board.gql_paged) as paged:
        _run(board)
    assert paged.call_count == 0, "a polish card alone costs no Linear read"


@pytest.mark.parametrize("batch", [
    _batch(repo="agent-bureau"),
    _batch(line="**Batch closes:** DRE-202, and the rest later"),
    _batch(line="**Batch closes:** DRE-202\n\nBatch closes: DRE-203"),
    _batch(state_type="completed"),
    _batch(state_type="canceled"),
], ids=["another-repo", "refused-text", "refused-twice", "completed", "canceled"])
def test_the_absorbed_card_moves_as_today_otherwise(batch):
    board = BatchBoard([_urgent("DRE-202")], [batch])
    assert _run(board) == {"DRE-202"}
    assert board.lane("DRE-202") == "Planning"


def test_a_card_with_no_repo_label_is_never_held_by_a_batch():
    board = BatchBoard([_urgent("DRE-202", labels=())], [_batch()])
    assert _run(board) == {"DRE-202"}


def test_a_line_naming_another_card_holds_nothing():
    board = BatchBoard([_urgent("DRE-202")], [_batch(names=("DRE-999",))])
    assert _run(board) == {"DRE-202"}


@pytest.mark.parametrize("count", [1, 2, 3, 5])
def test_the_batch_read_is_made_once_per_pass(count):
    cards = [_urgent(f"DRE-3{n:02d}") for n in range(count)]
    board = BatchBoard(cards, [_batch()])
    _run(board)
    assert len(board.batch_reads) == 1


def test_no_batch_read_on_a_pass_with_no_eligible_card():
    board = BatchBoard([_urgent("DRE-201", labels=("polish-list",))], [_batch()])
    _run(board)
    assert board.batch_reads == []
    empty = BatchBoard([], [_batch()])
    _run(empty)
    assert empty.batch_reads == []


def test_the_read_is_team_wide_open_cards_and_case_insensitive():
    board = BatchBoard([_urgent("DRE-202")], [_batch()])
    _run(board)
    [read] = board.batch_reads
    query = read["query"]
    assert 'containsIgnoreCase: "Batch closes:"' in query
    # Every team `config/linear-teams.json` names (DRE-7162), sent at call
    # time — never one quoted team key, which a second company's board misses.
    assert "team: {key: {in: $teams}}" in query
    assert "$teams: [String!]!" in query
    assert not re.search(r"""(["'])DRE\1""", query)
    assert read["variables"]["teams"] == linear_teams.team_keys()
    assert '"completed"' in query and '"canceled"' in query
    for field in ("identifier", "description", "labels", "type"):
        assert field in query
    assert query is reconcile._URGENT_BATCH_LINES_QUERY


def test_no_batch_read_when_the_exclusions_refuse_the_sweep():
    """Nothing can move on such a pass, so the team-wide read is not spent."""
    board = BatchBoard([_urgent("DRE-202"), _urgent("DRE-203")], [_batch()])
    with patch.object(reconcile, "_urgent_exclusions",
                      return_value=(None, "the standing card could not be read")):
        assert _run(board) == set()
    assert board.batch_reads == []


def test_no_batch_read_when_the_fleets_count_is_spent_and_no_bug_can_skip_it():
    """The cross-repo cap is spent and no confirmed P0 or P1 can go past it:
    every eligible card waits, so the team-wide read is not spent."""
    board = BatchBoard([_urgent("DRE-202"), _urgent("DRE-203")], [_batch()])
    spent = {f"DRE-90{n}" for n in range(reconcile.URGENT_SWEEP_CAP)}
    with patch.object(reconcile, "_recent_urgent_moves", return_value=spent):
        assert _run(board) == set()
    assert board.batch_reads == []
    assert board.lane("DRE-202") == "Intake" and board.lane("DRE-203") == "Intake"


def test_the_batch_read_comes_after_the_exclusions_and_the_recent_moves():
    order: list[str] = []
    board = BatchBoard([_urgent("DRE-202"), _urgent("DRE-203")], [_batch()])
    real_paged = board.gql_paged

    def paged(query, variables=None, *, connection="issues"):
        if "Batch closes:" in query:
            order.append("batch")
        return real_paged(query, variables, connection=connection)

    real_exclusions = reconcile._urgent_exclusions
    real_recent = reconcile._recent_urgent_moves

    def exclusions():
        order.append("exclusions")
        return real_exclusions()

    def recent(now):
        order.append("recent")
        return real_recent(now)

    with patch.object(board, "gql_paged", side_effect=paged), patch.object(
            reconcile, "_urgent_exclusions", side_effect=exclusions), patch.object(
            reconcile, "_recent_urgent_moves", side_effect=recent):
        assert _run(board) == {"DRE-203"}
    assert order == ["exclusions", "recent", "batch"]


def test_a_failed_batch_read_raises_and_moves_no_card():
    board = BatchBoard([_urgent("DRE-202"), _urgent("DRE-203")], [_batch()],
                       fail=reconcile.linear_ops.LinearError("HTTP 500"))
    with pytest.raises(reconcile.linear_ops.LinearError):
        _run(board)
    assert board.moved() == []
    assert board.posted == []


@pytest.fixture
def _door_world(monkeypatch):
    """`test_reconcile_read_door`'s own clean slate: the door's mode is read
    once per run, so it is reset either side."""
    monkeypatch.setattr(reconcile, "REPO_SLUG", "portico")
    monkeypatch.setattr(routing_verdict, "lane_moves", lambda ident: [])
    bureau_read.reset_for_tests()
    reconcile.reset_sweep_cards()
    yield
    bureau_read.reset_for_tests()
    reconcile.reset_sweep_cards()


def _door_on_pass(monkeypatch, batches):
    """One fast-path pass with the read door ON: Intake off the door's fleet
    read, the batch-line read answered by Linear, every batch read counted."""
    linear, gql = door_world._urgent_linear(monkeypatch, "Intake")
    batch_reads: list[dict] = []

    def answer(query, variables=None):
        if "Batch closes:" in query:
            batch_reads.append(dict(variables or {}))
            return {"issues": {"nodes": [dict(b) for b in batches],
                               "pageInfo": {"hasNextPage": False, "endCursor": None}}}
        return gql(query, variables)

    with door_world.door_at(monkeypatch, door_world._urgent("Intake")), \
            door_world.wired(linear), \
            mock.patch.object(reconcile.linear_ops, "gql", side_effect=answer):
        moved = reconcile.advance_urgent_intake()
    return moved, linear, batch_reads


@pytest.mark.usefixtures("_door_world")
class TestWithTheReadDoorOn:
    """The batch-line read is kept on Linear by name (its `kept` ledger row),
    so with `BUREAU_READ=on` it is still Linear's, and still holds."""

    def test_an_absorbed_card_is_held(self, monkeypatch, capsys):
        moved, linear, batch_reads = _door_on_pass(
            monkeypatch, [_batch(names=("DRE-531",), repo="portico")])
        assert moved == set()
        assert len(batch_reads) == 1
        assert batch_reads[0]["teams"] == linear_teams.team_keys()
        assert linear.comments == [] and linear.writes == []
        assert _lines(capsys.readouterr().out,
                      f"urgent-fast-path: DRE-531 rides in {BATCH} — ")

    def test_a_card_no_batch_names_moves(self, monkeypatch):
        moved, linear, batch_reads = _door_on_pass(monkeypatch, [])
        assert moved == {"DRE-531"}
        assert len(batch_reads) == 1
        assert linear.writes == [("advance", "DRE-531", "Planning", "Intake")]


# --------------------------------------------------------------------------- #
# 4. the ledger row and the proof's line                                       #
# --------------------------------------------------------------------------- #

def test_the_fast_paths_kept_row_names_both_reads():
    rows = json.loads((ROOT / "config" / "linear-direct-reads.json").read_text())
    rows = rows["reads"] if isinstance(rows, dict) else rows
    [row] = [r for r in rows if r["caller"] == "reconcile.advance_urgent_intake"]
    assert row["class"] == "kept"
    assert row["card"] == "DRE-9551"
    assert "priority history" in row["reason"]
    assert "Batch closes:" in row["reason"]
    assert "DRE-10831" in row["reason"]


def test_the_proof_may_quote_the_promotion_line():
    doc = json.loads((ROOT / "config" / "proof-reach.json").read_text())
    [entry] = [e for e in doc["log_lines"] if e["tag"] == "promotion:"]
    assert entry["printed_by"] == "scripts/reconcile.py"
    assert entry["constant"] is None
    assert "DRE-10831" in entry["when"]
    assert "polish-list" in entry["when"]
