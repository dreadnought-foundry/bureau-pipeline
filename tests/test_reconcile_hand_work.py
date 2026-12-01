"""RED-first: the sweep carries a WORKBENCH or OPERATOR card to Hand-work, and
watches it there (DRE-5322, epic DRE-5240).

Todo is the build button: a card that enters it makes the relay dispatch a run.
Since DRE-3385 the sweep has carried a person's card (WORKBENCH, OPERATOR) into
Todo marked `hand-built`, so Todo meant both "about to build" and "waiting on a
person, for days". DRE-5321 pointed those two verdicts at `Hand-work`; this card
makes the promoter go where the verdict says.

WHAT IS UNDER TEST:
  * `promote_ready` advances to `routing_verdict.destination(verdict)`: a
    WORKBENCH card to Hand-work, marks first, one advance, the receipt
    `🧹 Auto-promoted Backlog → Hand-work: …`, no WIP slot; OPERATOR marked
    `operator-step` and `no-code`, WORKBENCH marked nothing, and neither ever
    `hand-built`, the CEO's own mark (DRE-6227); FLEET to In Progress since
    the flip (DRE-7120), spending a slot.
  * Hand-work is watched, never nudged: in `WATCHDOG_LANES` and
    `HAND_BUILT_REVIEW_LANES`, not in `SWEEP_STATES`. A hand-built card there
    with no pull request is left alone by the nudge loop and by
    `flag_stranded` — three of these facts are silence, so each is pinned.
  * `move_hand_built_to_review` carries a Hand-work card with an open pull
    request to In Review once; `_flag_hand_built_idle` still raises on one idle
    past `HAND_IDLE_MINUTES` with neither branch nor pull request.
  * The idle check counts a card in Hand-work as in motion, so a repo whose
    only work is a person's card is not skipped (an idle pass skips the two
    phases that card is owed).
  * The act registry and the ready-lane writer check still pass.

Run: cd bureau-pipeline && python3 -m pytest tests/test_reconcile_hand_work.py -v
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/portico")
os.environ.setdefault("REPO_SLUG", "portico")
os.environ.setdefault("GH_TOKEN", "x")

import lane_contract  # noqa: E402
import linear_ops  # noqa: E402
import pipeline_act  # noqa: E402
import ready_lane_writers  # noqa: E402
import reconcile  # noqa: E402
import routing_verdict  # noqa: E402
import validate_card  # noqa: E402

# The harnesses are IMPORTED, not copied: each is the one statement of how its
# phase is driven offline, and a second copy here would drift from it.
import test_hand_built_not_stranded as stranded  # noqa: E402
import test_hand_built_open_pr_to_review as review  # noqa: E402
import test_operator_card_promotion as promo  # noqa: E402

HAND_WORK = "Hand-work"
HAND_BUILT = "hand-built"
OPERATOR_STEP = "operator-step"


@pytest.fixture(autouse=True)
def _hermetic(monkeypatch):
    """The pins the imported harnesses' own autouse fixtures apply in their
    modules: this sweep owns portico, portico is on the rail, and the canonical
    snapshot is never fetched."""
    monkeypatch.setattr(reconcile, "REPO_SLUG", "portico")
    monkeypatch.setattr(validate_card, "VALID_SLUGS", {"portico", "atlas", "bureau-pipeline"})
    monkeypatch.setattr(reconcile, "live_rail_slugs",
                        lambda: frozenset({"portico", "atlas", "bureau-pipeline"}),
                        raising=False)
    reconcile._write_failures.clear()
    reconcile._read_failures.clear()
    yield
    reconcile._write_failures.clear()
    reconcile._read_failures.clear()


# --------------------------------------------------------------------------
# 1: the promoter goes where the verdict says
# --------------------------------------------------------------------------
class TestThePromoterReadsTheDestination:
    def test_a_workbench_card_is_advanced_to_hand_work_once(self):
        board = promo._Board(promo._card(comments=[promo.WORKBENCH]))
        assert board.promote() == 1
        advances = [(k, i, w) for k, i, w in board.writes if k == "advance"]
        assert advances == [("advance", "DRE-3385", HAND_WORK)]

    def test_the_advance_is_cmd_advance_to_hand_work_from_backlog(self):
        """The exact call: `_Board` records only the destination, so the gate
        is driven here with the same seams and a spy that keeps all three
        arguments."""
        calls = []
        card = promo._card(comments=[promo.WORKBENCH])
        with mock.patch.object(reconcile, "REPO_SLUG", "bureau-pipeline"), \
                mock.patch.object(reconcile, "backlog_children", return_value=[card]), \
                mock.patch.object(reconcile, "epic_blockers_unmet", return_value=False), \
                mock.patch.object(reconcile.mid_epic, "last_green_light",
                                  return_value=promo.GREEN_LIGHT), \
                mock.patch.object(reconcile, "epic_thread", return_value=[]), \
                mock.patch.object(reconcile.plan_critic, "promotion_refusal",
                                  return_value=None), \
                mock.patch.object(reconcile, "card_state", return_value="Done"), \
                mock.patch.object(reconcile.linear_ops, "cmd_advance",
                                  side_effect=lambda *a: calls.append(a)), \
                mock.patch.object(reconcile.linear_ops, "add_label"), \
                mock.patch.object(reconcile.linear_ops, "cmd_comment"), \
                mock.patch.object(reconcile.linear_ops, "count_comments", return_value=0):
            assert reconcile.promote_ready(active_count=0) == 1
        assert calls == [("DRE-3385", HAND_WORK, reconcile.QUEUE_FROM)]

    def test_a_workbench_card_is_stamped_nothing_and_moved(self):
        """WORKBENCH declares no marks since DRE-6227: `hand-built` is the
        CEO's mark, and nothing automatic applies it."""
        board = promo._Board(promo._card(comments=[promo.WORKBENCH]))
        board.promote()
        kinds = [(k, w) for k, i, w in board.writes if i == "DRE-3385"]
        assert kinds == [("advance", HAND_WORK)]

    def test_an_operator_card_is_stamped_operator_step_and_no_code_before_the_move(self):
        board = promo._Board(promo._card(comments=[promo.OPERATOR]))
        board.promote()
        kinds = [(k, w) for k, i, w in board.writes if i == "DRE-3385"]
        assert kinds == [("label", OPERATOR_STEP), ("label", linear_ops.NO_CODE_LABEL),
                         ("advance", HAND_WORK)]
        assert ("label", HAND_BUILT) not in kinds

    def test_the_receipt_names_hand_work(self):
        board = promo._Board(promo._card(comments=[promo.WORKBENCH]))
        board.promote()
        receipt = board.receipt_for("DRE-3385")
        assert receipt.startswith(f"🧹 Auto-promoted Queued → {HAND_WORK}: ")
        assert "→ Todo" not in receipt

    def test_a_persons_card_spends_no_wip_slot(self, capsys):
        """At the cap, with one run in flight, the person's card still leaves."""
        with mock.patch.object(reconcile, "MAX_WIP", 1):
            board = promo._Board(promo._card(comments=[promo.WORKBENCH]))
            assert board.promote(active_count=1) == 1
        assert board.lane_of("DRE-3385") == HAND_WORK
        assert "budget spent" not in capsys.readouterr().out

    def test_fleet_goes_to_in_progress_and_spends_a_slot(self):
        with mock.patch.object(reconcile, "MAX_WIP", 1):
            board = promo._Board(
                promo._card(identifier="DRE-1", comments=[promo.FLEET]),
                promo._card(identifier="DRE-2", comments=[promo.FLEET]),
            )
            assert board.promote(active_count=0) == 1
        assert board.lane_of("DRE-1") == "In Progress"
        assert board.lane_of("DRE-2") == "Backlog"
        assert board.receipt_for("DRE-1").startswith(
            "🧹 Auto-promoted Queued → In Progress: ")

    def test_the_lane_is_never_spelled_in_the_promoter(self):
        import inspect
        source = inspect.getsource(reconcile.promote_ready)
        assert 'cmd_advance(card["identifier"], "Todo"' not in source
        assert "Auto-promoted Backlog → Todo" not in source
        assert "routing_verdict.destination(verdict)" in source


    @pytest.mark.parametrize("queue", lane_contract.QUEUE_LANES)
    def test_the_age_clock_reads_the_entry_receipt_under_either_queue_name(self, queue):
        """The Hand-work age reads the card's entry off the newest promotion
        receipt in its window (DRE-6409). That receipt names `QUEUE_LANE`, so
        it read `Backlog` until DRE-6742 and `Queued` after — and a card
        promoted on either side of the flip is dated, never left unknown."""
        entered = "2026-10-12T01:00:00.000Z"
        card = {
            "identifier": "DRE-6820",
            "state": {"name": HAND_WORK},
            "labels": {"nodes": [{"name": HAND_BUILT}]},
            "comments": {"nodes": [{
                "body": f"🧹 Auto-promoted {queue} → {HAND_WORK}: routed **WORKBENCH**",
                "createdAt": entered,
            }]},
        }
        with mock.patch.object(reconcile, "age_minutes",
                               side_effect=lambda at: 30 * 60 if at == entered else None):
            tail = reconcile._hand_work_age(card, "")
        assert tail.startswith("; in Hand-work 30h — never alarms"), tail


# --------------------------------------------------------------------------
# 2: watched, never nudged
# --------------------------------------------------------------------------
class TestTheLaneSets:
    def test_hand_work_has_no_stall_window_so_the_nudge_loop_never_sees_it(self):
        assert HAND_WORK not in lane_contract.stale_minutes()
        assert HAND_WORK not in reconcile.SWEEP_STATES

    def test_the_watchdog_lanes(self):
        # Todo left it when it began retiring (DRE-7129): the drain empties it.
        assert reconcile.WATCHDOG_LANES == (HAND_WORK, "In Progress")

    def test_the_review_move_reads_hand_work(self):
        assert HAND_WORK in reconcile.HAND_BUILT_REVIEW_LANES
        assert HAND_WORK in reconcile.SWEPT_LANES

    def test_a_card_in_hand_work_does_not_count_against_wip(self):
        card = stranded._card(state=HAND_WORK)
        assert not reconcile.counts_against_wip(card)


class TestSilence:
    def test_the_nudge_loop_leaves_a_hand_built_card_in_hand_work_alone(self):
        s = stranded._run_sweep([stranded._card(state=HAND_WORK)])
        s.redispatch.assert_not_called()
        s.cmd_state.assert_not_called()
        s.cmd_advance.assert_not_called()
        s.add_label.assert_not_called()

    def test_flag_stranded_reports_nothing_for_it(self):
        flagged, comment, add_label = stranded._run_watchdog(
            [stranded._card(state=HAND_WORK)], bodies=[])
        assert flagged == set()
        comment.assert_not_called()
        add_label.assert_not_called()


def _unmarked_workbench_card(state=HAND_WORK, verdict=None):
    """A card the sweep carried to Hand-work on a WORKBENCH verdict since
    DRE-6227: the verdict comment on it and no person's label, because
    WORKBENCH declares no marks."""
    card = stranded._card(state=state, labels=("repo:portico",))
    card["comments"] = {"nodes": [{"body": verdict or promo.WORKBENCH}]}
    return card


class TestAnUnmarkedPersonsCard:
    """WORKBENCH marks nothing since DRE-6227, so the label can no longer be
    the only thing that says a card in Hand-work is a person's. Its verdict
    says so: a card sitting in the lane its person verdict sends it to is
    no run's, and a missing run receipt there is not a strand (the critic on
    #836 reproduced the stranded-watchdog hold on exactly this card)."""

    def test_it_reads_as_a_persons_card(self):
        assert reconcile.hand_built(_unmarked_workbench_card())

    def test_flag_stranded_reports_nothing_for_it(self):
        flagged, comment, add_label = stranded._run_watchdog(
            [_unmarked_workbench_card()], bodies=[])
        assert flagged == set()
        comment.assert_not_called()
        add_label.assert_not_called()

    def test_the_nudge_loop_leaves_it_alone(self):
        s = stranded._run_sweep([_unmarked_workbench_card()])
        s.redispatch.assert_not_called()
        s.cmd_state.assert_not_called()
        s.cmd_advance.assert_not_called()
        s.add_label.assert_not_called()

    def test_it_takes_no_wip_slot(self):
        assert not reconcile.counts_against_wip(_unmarked_workbench_card())

    def test_a_fleet_card_in_hand_work_is_still_flagged(self):
        """Narrow: only a person's verdict reads this way, never any verdict."""
        flagged, _, _ = stranded._run_watchdog(
            [_unmarked_workbench_card(verdict=promo.FLEET)], bodies=[])
        assert flagged == {"DRE-2499"}

    def test_a_workbench_card_moved_to_in_progress_is_still_dispatched(self):
        """Narrow on the lane too: a person who moved the card to a start lane has
        handed it to the fleet, so the old verdict does not hold it back
        (DRE-6143 and DRE-5952 were moved, not reworded)."""
        card = _unmarked_workbench_card(state="In Progress")
        assert not reconcile.hand_built(card)
        s = stranded._run_sweep([card])
        s.redispatch.assert_called_once()


# --------------------------------------------------------------------------
# 3: what the lane is still owed
# --------------------------------------------------------------------------
class TestWhatTheLaneIsOwed:
    def test_an_open_pull_request_carries_it_to_in_review_once(self):
        first = review._run([review._pr()], [review._card(state=HAND_WORK)])
        first.cmd_advance.assert_called_once()
        ident, to_lane, from_lanes = first.cmd_advance.call_args.args
        assert (ident, to_lane) == (review.CARD, reconcile.REVIEW_LANE)
        assert HAND_WORK in [lane.strip() for lane in from_lanes.split(",")]
        first.cmd_comment.assert_called_once()
        said = first.cmd_comment.call_args.args[1]
        again = review._run([review._pr()], [review._card(state=HAND_WORK)], bodies=[said])
        again.cmd_advance.assert_not_called()
        again.cmd_comment.assert_not_called()

    def test_idle_with_no_branch_and_no_pull_request_raises_the_alarm(self):
        card = stranded._card(state=HAND_WORK,
                              minutes_stale=reconcile.HAND_IDLE_MINUTES + 60)
        posted = []
        with mock.patch.object(reconcile, "active_cards",
                               side_effect=lambda states=None: [
                                   c for c in [card]
                                   if c["state"]["name"] in (states or ())]), \
                mock.patch.object(reconcile.linear_ops, "comment_bodies", return_value=[]), \
                mock.patch.object(reconcile.linear_ops, "cmd_comment",
                                  side_effect=lambda i, b: posted.append((i, b))):
            reconcile._flag_hand_built_idle([], set())
        assert len(posted) == 1
        ident, body = posted[0]
        assert ident == card["identifier"]
        assert f"{reconcile.UNLANDED_TAG} no branch:" in body
        assert HAND_WORK in body


# --------------------------------------------------------------------------
# 4: a repo whose only work is a person's card is not idle
# --------------------------------------------------------------------------
class TestTheIdleCheck:
    def test_hand_work_is_in_motion(self):
        assert HAND_WORK in reconcile.IN_MOTION_LANES
        assert HAND_WORK in reconcile.IDLE_LANES

    def test_the_linear_check_asks_about_hand_work(self):
        asked = []

        def gql(query, variables=None):
            asked.append(variables)
            return {"issues": {"nodes": [{"id": "x", "labels": {"nodes": [
                {"name": "repo:portico"}]}}], "pageInfo": {"hasNextPage": False}}}
        with mock.patch.object(reconcile, "MAX_WIP", 3), \
                mock.patch.object(reconcile.bureau_read, "mode", return_value="off"), \
                mock.patch.object(reconcile.linear_ops, "gql", side_effect=gql):
            assert reconcile.sweep_idle() is None
        assert HAND_WORK in asked[0]["states"]


# --------------------------------------------------------------------------
# 5: the registries still agree
# --------------------------------------------------------------------------
class TestTheRegistries:
    def test_the_act_registry_anchors_the_new_receipt(self):
        assert pipeline_act.main(["check"]) == 0

    def test_reconcile_may_write_both_lanes_it_promotes_into(self):
        for lane in ("In Progress", HAND_WORK):
            assert "reconcile.py" in lane_contract.lane_writers(lane)

    def test_the_ready_lane_writer_check_passes(self):
        """`writer_problems`, the part of `check` that reads this repository:
        the promoter's destination is read through `routing_verdict.destination`
        and attributed to reconcile.py, a permitted writer of both lanes. (The
        CLI's other half asks agent-bureau's workspace file about `operator`,
        which is not on disk in this checkout.)"""
        assert HAND_WORK in ready_lane_writers.ready_lanes()
        problems = ready_lane_writers.writer_problems()
        assert problems == [], "\n".join(problems)
        promoted = {w.lane for w in ready_lane_writers.writes()
                    if w.writer == "reconcile.py" and "destination" in w.expression}
        assert {"In Progress", HAND_WORK} <= promoted, promoted


# --------------------------------------------------------------------------
# 6: the Hand-work age alarm says why a person is needed (DRE-9295)
# --------------------------------------------------------------------------
PLACEMENTS = ROOT / "config" / "hold-placements.json"
HAND_STEP_ACT = "hygiene-hand-step-class"
OVERDUE_KIND = "hand-work-overdue"
STEP_KIND = "hyg-hand-step"


def _row(kind: str, group: str) -> dict:
    """The table's row for `group`, read off the file itself — never through
    the reader under test. A template's `<…>` part matches any text."""
    import json
    import re

    for row in json.loads(PLACEMENTS.read_text(encoding="utf-8"))["rows"]:
        parts = re.split(r"<[^<>]+>", row["group"])
        if row["kind"] == kind and re.fullmatch(
                ".+?".join(map(re.escape, parts)), group):
            return row
    raise AssertionError(f"no row places {kind} — {group}")


def _sentence(row: dict) -> str:
    """A `why` inside the `Kind:` line, whose own closing period ends it."""
    return row["why"].rstrip(".")


def _ago(hours: float) -> str:
    from datetime import UTC, datetime, timedelta

    return (datetime.now(UTC) - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _class_receipt(cause: str, phrase: str) -> str:
    import hygiene

    return hygiene.receipt(HAND_STEP_ACT, cause, [phrase, "placed: a former reading"],
                           "09:00 PT")


def _overdue_card(*bodies: str, entered: float = 30.0) -> dict:
    """An `operator-step` card in Hand-work `entered` hours ago, with `bodies`
    after its promotion receipt — newest first, as Linear answers."""
    nodes = [{"body": "🧹 Auto-promoted Queued → Hand-work: routed **OPERATOR**",
              "createdAt": _ago(entered)}]
    nodes += [{"body": b, "createdAt": _ago(entered - 1 - i)} for i, b in enumerate(bodies)]
    return {"identifier": "DRE-9295", "title": "OPERATOR: an operator step",
            "state": {"name": HAND_WORK},
            "labels": {"nodes": [{"name": "repo:portico"}, {"name": OPERATOR_STEP}]},
            "comments": {"nodes": list(reversed(nodes))}}


def _alarmed(card: dict) -> tuple:
    """`(first line, Kind: line)` of the one alarm `_hand_work_age` posts."""
    posted = []
    with mock.patch.object(reconcile.linear_ops, "cmd_comment",
                           side_effect=lambda ident, body: posted.append((ident, body))):
        reconcile._hand_work_age(card, "labeled 'operator-step'")
    assert len(posted) == 1, posted
    first, second, *_ = posted[0][1].split("\n")
    return first, second


def _today(card: dict) -> str:
    entered = card["comments"]["nodes"][-1]["createdAt"]
    return (f"Kind: the operator's card, labeled 'operator-step' — it entered Hand-work "
            f"{reconcile._pt(entered)}, and no run is dispatched for it")


class TestTheAlarmSaysWhy:
    """The alarm's `Kind:` line keeps today's words and gains, before its
    closing period, where its own group is placed and — for an operator's
    card — where its classed step is placed."""

    OWN = _row(OVERDUE_KIND, "the operator's card, labeled 'operator-step'")

    def _placed(self) -> str:
        return f" — placed: operator, {self.OWN['who']}: {_sentence(self.OWN)}"

    def test_a_card_classed_a_deploy_says_its_step_is_the_operators(self):
        card = _overdue_card(_class_receipt("machine, kind deploy", "deploy"))
        first, second = _alarmed(card)
        assert first == ("🚨 hand-work-overdue: DRE-9295 has waited in Hand-work 30 "
                         "hours, past its 24 — the operator's to look at.")
        step = _row(STEP_KIND, "machine, kind deploy")
        assert step["bucket"] == "operator"
        assert second == (f"{_today(card)}{self._placed()} — its step: operator, "
                          f"{_sentence(step)}.")

    def test_a_card_classed_a_variable_says_the_pipeline_does_its_step(self):
        card = _overdue_card(_class_receipt("machine, kind variable", "environment variable"))
        _, second = _alarmed(card)
        step = _row(STEP_KIND, "machine, kind variable")
        assert step["bucket"] == "pipeline"
        assert second == (f"{_today(card)}{self._placed()} — its step: pipeline, "
                          f"{_sentence(step)}.")

    def test_a_card_not_yet_classed_says_so(self):
        card = _overdue_card()
        _, second = _alarmed(card)
        assert second == f"{_today(card)}{self._placed()} — its step: not classed yet."

    @pytest.mark.parametrize("label", ["hand-step:person", "Hand-Step:Machine"])
    def test_a_card_wearing_its_class_label_with_no_receipt_in_view_is_not_read(self, label):
        card = _overdue_card()
        card["labels"]["nodes"].append({"name": label})
        _, second = _alarmed(card)
        assert second == f"{_today(card)}{self._placed()} — its step: not read."

    def test_a_partial_window_with_no_receipt_in_view_is_not_read(self):
        card = _overdue_card()
        card["comments"]["pageInfo"] = {"hasNextPage": True, "endCursor": "x"}
        _, second = _alarmed(card)
        assert second == f"{_today(card)}{self._placed()} — its step: not read."

    def test_a_whole_window_says_not_classed_yet(self):
        card = _overdue_card()
        card["comments"]["pageInfo"] = {"hasNextPage": False, "endCursor": None}
        _, second = _alarmed(card)
        assert second == f"{_today(card)}{self._placed()} — its step: not classed yet."

    def test_the_newest_class_receipt_is_the_one_read(self):
        card = _overdue_card(_class_receipt("person, kind person", "the operator's Mac"),
                             _class_receipt("machine, kind variable", "environment variable"))
        _, second = _alarmed(card)
        assert second.endswith(" — its step: pipeline, "
                               f"{_sentence(_row(STEP_KIND, 'machine, kind variable'))}.")

    def test_an_author_counts_only_the_receipts_that_author_wrote(self):
        """`hygiene_blockers` reads the clause with the pipeline's own user as
        `author` (DRE-9293): another author's newer receipt changes nothing,
        and with none of the author's in view the label and window rules hold."""
        card = _overdue_card(_class_receipt("machine, kind deploy", "deploy"),
                             _class_receipt("machine, kind variable", "environment variable"))
        newest, older = card["comments"]["nodes"][0], card["comments"]["nodes"][1]
        newest["user"], older["user"] = {"id": "user-dana"}, {"id": "user-fleet"}
        deploy = _sentence(_row(STEP_KIND, "machine, kind deploy"))
        variable = _sentence(_row(STEP_KIND, "machine, kind variable"))
        assert reconcile.step_clause(card) == f" — its step: pipeline, {variable}"
        assert reconcile.step_clause(card, author="user-fleet") == \
            f" — its step: operator, {deploy}"
        assert reconcile.step_clause(card, author="user-sam") == " — its step: not classed yet"
        card["labels"]["nodes"].append({"name": "hand-step:machine"})
        assert reconcile.step_clause(card, author="user-sam") == " — its step: not read"

    def test_the_lead_hold_waits_reads_is_todays(self):
        card = _overdue_card(_class_receipt("machine, kind deploy", "deploy"))
        _, second = _alarmed(card)
        lead = second[len("Kind:"):].split("—", 1)[0].strip()
        assert lead == "the operator's card, labeled 'operator-step'"

    def test_a_group_with_no_row_is_unplaced_and_says_so(self, monkeypatch, capsys):
        import hold_placement

        rows = [r for r in hold_placement.load()
                if not (r["kind"] == OVERDUE_KIND and "labeled" in r["group"])
                and not (r["kind"] == STEP_KIND and r["group"] == "machine, kind deploy")]
        index = hold_placement.placements(rows, hold_placement.groups())[0]
        monkeypatch.setattr(hold_placement, "_shipped", lambda: index)
        card = _overdue_card(_class_receipt("machine, kind deploy", "deploy"))
        _, second = _alarmed(card)
        assert second == f"{_today(card)} — placed: unplaced — its step: unplaced."
        err = capsys.readouterr().err
        assert "the operator's card, labeled 'operator-step'" in err
        assert "machine, kind deploy" in err
        assert "unplaced" in err
