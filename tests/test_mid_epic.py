"""RED-first tests: `agent:planner` says who OWNS a card, not that it IS an epic
(DRE-3038).

`mid_epic.is_epic()` answered "epic" for any card carrying `agent:planner`. Every
card the relay dispatches to `plan.yml` from Planning carries that label — the
relay requires it — so `routing_verdict.route()` answered "epic, no verdict" for
every ONE-OFF, the whole role-label → title → criteria precedence never ran, and
`planning_route._one_off_check()` fell to a fixed FLEET sentence. Observed on
DRE-3018 and DRE-3020: both carry zero `- [ ]` items, for which
`criteria_verdict()` documents NEEDS WORK, and both were stamped FLEET.

The label means the planner owns the card. The **shape stamp** (DRE-2843) says
what the card is. So:

  1. `is_epic()` no longer takes labels at all — it cannot read `agent:planner`
     because it is not given it.
  2. A caller that knows the card's shape passes it, and the stamp decides.
     Title and children are the fallback, for a card nothing has classified.
  3. Every caller is WALKED here, and the walk is DISCOVERED from the source
     rather than listed — a new caller that reads epic-ness some other way
     fails this file rather than shipping. That is two walks, not one:
     `is_epic()` itself, and `routing_verdict.route()`, which decides the same
     thing one level removed. A caller of `route()` that passes no shape gets
     title-and-children detection only, so it owes the same answer here.

Run: cd bureau-pipeline && python3 -m pytest tests/test_mid_epic.py -v
"""
from __future__ import annotations

import ast
import inspect
import os
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")

import linear_copy_adapter  # noqa: E402 — the old epic read, through the copies (DRE-9557)
import linear_ops  # noqa: E402
import mid_epic  # noqa: E402
import planning_route  # noqa: E402
import planning_shape  # noqa: E402
import reconcile  # noqa: E402
import routing_verdict  # noqa: E402

SCRIPTS = ROOT / "scripts"

# The card the finding was made on: a real one-off, sitting in Planning, wearing
# the label the relay requires and stamped for what it actually is.
PROBE_TITLE = (
    "PROOF-FD-4b — a one-off card in Planning WITH agent:planner: expect a "
    "routing verdict and Backlog, never Green Light (throwaway, safe to cancel)"
)
PROBE_LABELS = ["repo:agent-bureau-demo", "agent:planner"]
PROBE_BODY = (ROOT / "tests" / "fixtures" / "dre-3018-fd-4b-one-off-probe.md").read_text(
    encoding="utf-8"
)


def _stamp(name: str) -> str:
    """The comment that IS a shape, written by the module that owns it."""
    return planning_shape.shape_comment(name, "classified at Planning's front door")


# ===========================================================================
# 1: the label is not the classification
# ===========================================================================
class TestTheLabelIsNotTheClassification:
    def test_is_epic_is_not_given_the_labels_at_all(self):
        """The strongest form of "it stops reading `agent:planner`": the
        parameter is gone, so no future edit can quietly read it back."""
        params = inspect.signature(mid_epic.is_epic).parameters
        assert "parent_labels" not in params
        assert not any("label" in name for name in params), (
            f"is_epic still takes a label parameter: {list(params)}"
        )

    def test_a_planner_owned_card_with_no_children_is_not_an_epic(self):
        assert mid_epic.is_epic(PROBE_TITLE, has_children=False) is False

    def test_the_shape_stamp_decides_when_the_card_carries_one(self):
        assert mid_epic.is_epic(PROBE_TITLE, False, shape="one-off") is False
        assert mid_epic.is_epic("the intake front door", False, shape="epic") is True

    def test_the_stamp_is_read_before_the_title_and_the_children(self):
        """"Read the stamp first and the title/children second" — so a card
        stamped one-off is a one-off even if somebody typed [EPIC] into its
        title or hung a child off it by hand."""
        assert mid_epic.is_epic("[EPIC] mis-titled", True, shape="one-off") is False
        assert mid_epic.is_epic("a plain title", False, shape="epic") is True

    def test_the_epic_shape_it_reads_is_a_shape_the_vocabulary_carries(self):
        """`mid_epic` names the word rather than importing `planning_shape` —
        the vocabulary carries no "which of these is the epic" marker to derive
        it from, and parsing that config on every subissue create is a cost this
        module does not owe. So the binding is here instead. Rename the shape in
        `config/planning-shapes.json` and this fails rather than the stamp
        quietly ceasing to mean anything.

        Not a cycle, and the comment in `mid_epic.py` no longer says it is: the
        import would run fine. `test_no_cycle_stands_in_the_way` below pins that
        so the reason on the comment stays the real one.
        """
        import planning_route

        assert mid_epic.EPIC_SHAPE in planning_shape.shapes()
        stops = [r.shape for r in planning_route.routes() if r.owes_green_light]
        assert stops == [mid_epic.EPIC_SHAPE], (
            "the shape that stops for a human is the shape that is an epic"
        )

    def test_a_roll_up_is_an_epic(self):
        """A roll-up is an epic whose children are epics (DRE-4699): the
        planner hangs `[EPIC]` children off it, and the sweep must never
        promote it. The stamp alone carries that — no title, no children yet."""
        assert mid_epic.is_epic("the fleet programme", False, "roll-up") is True
        assert mid_epic.is_epic("the fleet programme", False, shape="roll-up") is True

    def test_the_roll_up_shape_it_reads_is_a_shape_the_vocabulary_carries(self):
        """Bound the same way as `EPIC_SHAPE`: rename the shape in
        `config/planning-shapes.json` and this fails rather than the stamp
        quietly ceasing to mean anything. The roll-up is the route that is
        neither the one-off nor the epic."""
        import planning_route

        assert mid_epic.ROLL_UP_SHAPE == "roll-up"
        assert mid_epic.ROLL_UP_SHAPE in planning_shape.shapes()
        others = [
            r.shape for r in planning_route.routes()
            if r.shape not in (planning_route.ONE_OFF_SHAPE, mid_epic.EPIC_SHAPE)
        ]
        assert others == [mid_epic.ROLL_UP_SHAPE]

    def test_no_cycle_stands_in_the_way(self):
        """The claim the `EPIC_SHAPE` comment used to make, tested rather than
        asserted in prose: importing `planning_shape` back into `mid_epic` would
        close no cycle. `planning_shape` reads only `lane_contract`, and neither
        reaches back here. A reason that is not true is the one the next reader
        stops at, so the comment now names the real one — the cost — and this
        keeps that honest."""
        for module in ("planning_shape", "lane_contract"):
            imported = {
                alias.name
                for node in ast.walk(ast.parse(
                    (SCRIPTS / f"{module}.py").read_text(encoding="utf-8")
                ))
                if isinstance(node, ast.Import)
                for alias in node.names
            }
            assert "mid_epic" not in imported, module
            assert "routing_verdict" not in imported, module

    def test_the_title_and_children_still_answer_an_unstamped_card(self):
        assert mid_epic.is_epic("[EPIC] the front door", False) is True
        assert mid_epic.is_epic("[epic] lowercase counts too", False) is True
        assert mid_epic.is_epic("an epic that already has children", True) is True
        assert mid_epic.is_epic("a plain card", False) is False


# ===========================================================================
# 2: every caller, walked — and the walk is discovered, not listed
# ===========================================================================
def _call_sites() -> set:
    """Every `is_epic` call in `scripts/`, as (module, enclosing function).

    Discovered rather than enumerated: the caller nobody remembered is exactly
    the one still reading `agent:planner` as epic-ness.
    """
    found: set = set()
    for path in sorted(SCRIPTS.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for inner in ast.walk(node):
                if not isinstance(inner, ast.Call):
                    continue
                func = inner.func
                name = (
                    func.attr if isinstance(func, ast.Attribute)
                    else func.id if isinstance(func, ast.Name)
                    else None
                )
                if name == "is_epic":
                    found.add((path.stem, node.name))
    return found


# The callers this file walks below. Kept in step with `_call_sites()` by the
# first test: a new reader of `is_epic` fails here until it is walked too.
WALKED = {
    ("mid_epic", "subissue_refusal"),
    ("routing_verdict", "route"),
    ("linear_ops", "cmd_subissue"),
    ("reconcile", "card_is_epic"),
    ("linear_ops", "epic_branch_refusal"),
    ("linear_ops", "cmd_advance"),
    ("planning_route", "returned_child"),
    ("epic_cap", "_child_is_epic"),
    ("epic_todo_gate", "is_epic_card"),
    ("groom_readiness", "_is_epic"),
    ("dedupe_dispatch", "stamped_one_off"),
    ("reconcile", "card_relation_blockers"),
    ("auto_start_replay", "_is_epic"),
    ("self_answer", "_is_epic"),
    ("batch_cards", "skip_reason"),
}


class TestEveryCallerIsWalked:
    def test_the_walk_covers_every_call_site_in_the_repo(self):
        assert _call_sites() == WALKED, (
            "a caller of is_epic is not walked below — every reader of "
            "epic-ness owes the one-off case a test"
        )

    def test_route_gives_a_planner_owned_one_off_a_real_verdict(self):
        """`routing_verdict.route` — the widest blast radius. It answered
        "epic, no verdict" for every one-off, which is what sent the whole
        precedence chain unread."""
        decision = routing_verdict.route(
            PROBE_TITLE, PROBE_BODY, PROBE_LABELS, False, shape="one-off"
        )
        assert decision.source != "epic"
        assert decision.verdict == "NEEDS WORK", (
            "DRE-3018 carries zero `- [ ]` items, and that is the criteria "
            "branch's own answer"
        )

    def test_route_still_answers_epic_for_a_card_stamped_epic(self):
        decision = routing_verdict.route(
            "the intake front door", PROBE_BODY, PROBE_LABELS, False, shape="epic"
        )
        assert decision.source == "epic"
        assert decision.verdict is None

    def test_subissue_refusal_refuses_a_child_of_a_planner_owned_one_off(self):
        """`mid_epic.subissue_refusal` — giving a one-off children is the
        reclassification the guard exists to stop, and `agent:planner` was
        waving it through."""
        refusal = mid_epic.subissue_refusal(PROBE_TITLE, False, shape="one-off")
        assert refusal is not None
        assert "sibling" in refusal.lower()

    def test_subissue_refusal_lets_a_stamped_epic_through(self):
        assert mid_epic.subissue_refusal(
            "the intake front door", False, shape="epic"
        ) is None

    def test_subissue_refusal_lets_a_stamped_roll_up_through(self):
        """The roll-up planner files its child epics with `subissue --epic`
        under a parent with no `[EPIC]` title and no children yet."""
        assert mid_epic.subissue_refusal(
            "the fleet programme", False, shape="roll-up"
        ) is None

    def _sweep_card(self, stamp: str, *, children: int = 0) -> dict:
        return {
            "identifier": "DRE-3018",
            "title": PROBE_TITLE,
            "labels": {"nodes": [{"name": n} for n in PROBE_LABELS]},
            "comments": {"nodes": [{"body": _stamp(stamp)}]},
            "children": {"nodes": [{"id": f"kid-{n}"} for n in range(children)]},
        }

    def test_card_is_epic_says_no_to_a_planner_owned_one_off(self):
        """`reconcile.card_is_epic` — the sweep's reader, and the caller
        DRE-3038 did not touch (DRE-3044). It answered "epic" for every card off
        the front door, so `promote_ready` skipped DRE-3018 on every sweep and
        the one-off never left Backlog."""
        assert reconcile.card_is_epic(self._sweep_card("one-off")) is False

    def test_card_is_epic_still_says_yes_to_a_stamped_epic(self):
        assert reconcile.card_is_epic(self._sweep_card("epic")) is True

    def test_card_is_epic_still_says_yes_to_an_unstamped_card_with_children(self):
        """The unstamped fallback the sweep keeps: `is_epic` reads the two facts
        `validate_card.infer_agent_label` derives `agent:planner` from."""
        card = self._sweep_card("one-off", children=2)
        card["comments"]["nodes"] = []
        assert reconcile.card_is_epic(card) is True

    def test_epic_branch_refusal_does_not_read_the_planner_label_either(self):
        """`linear_ops.epic_branch_refusal` — the merge→Done seam (DRE-3119),
        and the newest caller, which reads epic-ness the same way as the rest.

        It asks a different question — "may a merged branch named for this card
        close it", not "should this card be promoted" — but the label answers
        neither. A one-off keeps `agent:planner` through classification and
        promotion and is dispatched to a build agent wearing it (DRE-3044,
        DRE-3018/DRE-3020), so reading it here would refuse the merge of an
        ordinary card and leave it open telling its author it is an epic.
        """
        assert linear_ops.epic_branch_refusal(
            PROBE_TITLE, PROBE_LABELS, False
        ) is None

    def test_epic_branch_refusal_still_refuses_a_real_epic(self):
        """Guard the guard: the two facts it does read still answer. The
        childless case the label used to cover is the `[EPIC]` title's."""
        assert linear_ops.epic_branch_refusal(
            "[EPIC] the intake front door", PROBE_LABELS, False
        ) is not None
        assert linear_ops.epic_branch_refusal(
            "the intake front door", PROBE_LABELS, True
        ) is not None

    def test_epic_branch_refusal_still_lets_an_ordinary_card_close(self):
        """The everyday card the whole pipeline rides: no planner label, no
        children, no `[EPIC]` stamp — the merge closes it."""
        assert linear_ops.epic_branch_refusal(
            "One River: the design contract reaches main",
            ["repo:agent-bureau", "agent:engineer"],
            False,
        ) is None

    def _advance(self, *, title=PROBE_TITLE, labels=PROBE_LABELS, children=()):
        """Run `cmd_advance --not-epic` over one card; return the write mock."""
        issue = {
            "id": "card-uuid",
            "identifier": "DRE-3018",
            "title": title,
            "team": {"id": "team-1"},
            "state": {"name": "Intake", "type": "backlog"},
            "labels": {"nodes": [{"name": n} for n in labels]},
            "children": {"nodes": [{"id": c} for c in children]},
        }
        with patch.object(linear_ops, "get_issue", return_value=issue), \
             patch.object(
                 linear_ops, "state_id_and_type", return_value=("st-r", "started")
             ), \
             patch.object(
                 linear_ops, "guarded_state_write", return_value=True
             ) as write:
            linear_ops.cmd_advance(
                "DRE-3018", "In Review", "Intake,In Progress", "--not-epic"
            )
        return write

    def test_cmd_advance_does_not_read_the_planner_label_either(self):
        """`linear_ops.cmd_advance --not-epic` — the PR-side lane write
        (DRE-4179), and the newest caller.

        It is the one this label would hurt most directly: the cards it exists
        for are cards the relay never dispatched, and a classified one-off
        keeps `agent:planner` all the way through. Reading it here would leave
        exactly those cards in Intake — the defect, restored by its own fix.
        """
        assert self._advance().called

    def test_cmd_advance_still_refuses_a_real_epic(self):
        """Guard the guard: the two facts it does read still answer."""
        assert not self._advance(title="[EPIC] the intake front door").called
        assert not self._advance(children=("child-1",)).called

    def test_cmd_subissue_refuses_a_child_of_a_planner_owned_one_off(self):
        """`linear_ops.cmd_subissue` — the create seam, where the refusal is an
        enforcement rather than a convention. Nothing is written."""
        # `initiative:` included so the only thing that can refuse this is the
        # epic guard — the create seam's own validation would otherwise.
        card = _FakeParent(
            title=PROBE_TITLE, labels=[*PROBE_LABELS, "initiative:bureau"],
            comments=[_stamp("one-off")],
        )
        with card.patched(), pytest.raises(linear_ops.LinearError) as err:
            linear_ops.cmd_subissue("DRE-3018", "a finding", "## What\n- work")
        assert "agent:planner" in str(err.value)
        assert card.created == []

    def test_cmd_subissue_still_creates_the_first_child_of_a_stamped_epic(self):
        """Guard the guard, and the case the label used to cover: an epic whose
        title says nothing and whose children do not exist yet. The stamp is
        what carries it now, so the planner's own path is untouched."""
        card = _FakeParent(
            title="the intake front door",
            labels=["agent:planner", "repo:atlas", "initiative:bureau"],
            comments=[_stamp("epic")],
        )
        with card.patched():
            created = linear_ops.cmd_subissue("DRE-3013", "a child", "## What\n- work")
        assert created["identifier"] == "DRE-3040"


    def test_cmd_subissue_creates_the_first_child_of_a_stamped_roll_up(self):
        """DRE-4699: a roll-up-stamped parent with no `[EPIC]` title and no
        children is where the planner files its first child epic."""
        card = _FakeParent(
            title="the fleet programme",
            labels=["agent:planner", "repo:atlas", "initiative:bureau"],
            comments=[_stamp("roll-up")],
        )
        with card.patched():
            created = linear_ops.cmd_subissue("DRE-3013", "a child", "## What\n- work")
        assert created["identifier"] == "DRE-3040"

    def _returned_thread(self) -> list:
        """A card handed back and read afresh as an epic (DRE-5242)."""
        import planner_score

        return [
            planning_shape.shape_comment(
                "one-off", "first read", by=planning_shape.BY_PLANNER,
                model="claude-fable-5-1"),
            f"{planner_score.HANDBACK_RECEIPT_PREFIX} an epic's worth of work.",
            planning_shape.shape_comment(
                "epic", "read after the hand-back", by=planning_shape.BY_PLANNER,
                model="claude-fable-5-1"),
        ]

    def test_returned_child_does_not_read_a_planner_owned_one_off_parent_as_an_epic(self):
        """`planning_route.returned_child` (DRE-5242) — the newest caller. A
        returned card under a one-off wearing `agent:planner` is not a child
        of an epic, so it is not split into siblings under that one-off."""
        answer = planning_route.returned_child(
            self._returned_thread(),
            {"identifier": "DRE-3018", "title": PROBE_TITLE,
             "has_children": False, "shape": "one-off"},
        )
        assert answer.returned is False
        assert "not an epic" in answer.reason

    def test_returned_child_still_reads_a_stamped_epic_parent_as_one(self):
        answer = planning_route.returned_child(
            self._returned_thread(),
            {"identifier": "DRE-3013", "title": "the intake front door",
             "has_children": False, "shape": "epic"},
        )
        assert answer.returned is True
        assert answer.parent == "DRE-3013"

    def _epic_with_child(self, title: str, grandchildren: int = 0) -> dict:
        return {
            "identifier": "DRE-5134",
            "state": {"name": "In Progress"},
            "children": {"nodes": [{
                "identifier": "DRE-3018", "title": title,
                "labels": {"nodes": [{"name": n} for n in PROBE_LABELS]},
                "children": {"nodes": [{"id": f"g{n}"} for n in range(grandchildren)]},
            }]},
        }

    def test_epic_cap_counts_an_epic_whose_child_is_a_planner_owned_one_off(self):
        """`epic_cap._child_is_epic` (DRE-5134) — a one-off child is a card,
        so its parent holds work of its own and takes a slot, whatever the
        child's `agent:planner` label says."""
        import epic_cap

        assert epic_cap.counts_against_cap(
            self._epic_with_child(PROBE_TITLE), count_rollup_parents=False
        )

    def test_epic_cap_does_not_count_a_parent_whose_only_child_is_an_epic(self):
        import epic_cap

        assert not epic_cap.counts_against_cap(
            self._epic_with_child(PROBE_TITLE, grandchildren=1),
            count_rollup_parents=False,
        )

    def test_the_todo_gate_does_not_read_a_planner_owned_one_off_as_an_epic(self):
        """`epic_todo_gate.is_epic_card` (DRE-5316) — the rule that refuses an
        epic at Todo. Reading the label here would refuse every promoted
        one-off at the lane it is promoted into."""
        import epic_todo_gate

        assert epic_todo_gate.is_epic_card(
            PROBE_TITLE, False, [_stamp("one-off")]) is False
        assert epic_todo_gate.is_epic_card(
            PROBE_TITLE, False, [_stamp("epic")]) is True

    def test_the_planner_guard_hands_back_a_planner_owned_one_off(self):
        """`dedupe_dispatch.stamped_one_off` (DRE-7110) — the planner's guard
        hands a one-off sent to it on entering In Progress back as a build.
        Reading the label here would plan every one-off as an approved epic;
        reading an epic stamp as a one-off would build an epic."""
        import dedupe_dispatch

        assert dedupe_dispatch.stamped_one_off(PROBE_TITLE, False, "one-off") is True
        assert dedupe_dispatch.stamped_one_off(PROBE_TITLE, False, "epic") is False
        assert dedupe_dispatch.stamped_one_off(PROBE_TITLE, False, None) is False

    def _named_on_a_depends_on_line(self, title: str, *, children: int = 0):
        """A card whose ranked read waits on DRE-3018, In Progress and read
        as `groom_readiness.NAMED_NODE` returns it — no labels, no comments."""
        import groom_judgement
        import groom_readiness

        light = {"identifier": "DRE-3018", "title": title,
                 "state": {"name": "In Progress"},
                 "children": {"nodes": [{"id": f"c{n}"} for n in range(children)]}}
        verdicts = {"DRE-1": groom_judgement.Verdict(
            "now", "the read's reason", None,
            {"why now": "it is time", "depends on": "DRE-3018"})}
        board = groom_readiness.board(
            groom_readiness.facts(named={"DRE-3018": light}),
            verdicts=verdicts)
        card = {"identifier": "DRE-1", "title": "DRE-1 does a thing",
                "description": "", "labels": {"nodes": []}}
        return light, next(row for row in groom_readiness.evaluate(card, board)
                           if row["rule"] == "read-waits-on-open-card")

    def test_groom_readiness_does_not_read_a_planner_owned_one_off_as_an_epic(self):
        """`groom_readiness._is_epic` (DRE-6665) — a card waiting on a one-off
        waits for it to be Done. Read as an epic, its row would ask for it to
        be "built out", and the morning would spend a children read on it."""
        import groom_readiness

        light, row = self._named_on_a_depends_on_line(PROBE_TITLE)
        assert groom_readiness._is_epic(light) is False
        assert row["condition"] == "DRE-3018 is Done"
        assert "an epic" not in row["reason"]

        class _NoRead:
            def gql(self, *_a, **_k):
                raise AssertionError("a one-off costs no epic read")

        assert groom_readiness.read_epics(_NoRead(), {"DRE-3018": light}) == {}

    def test_groom_readiness_still_reads_a_card_with_children_as_an_epic(self):
        import groom_readiness

        light, row = self._named_on_a_depends_on_line(PROBE_TITLE, children=1)
        assert groom_readiness._is_epic(light) is True
        assert row["condition"] == "DRE-3018 is built out or Done"

    def test_the_replay_does_not_read_a_planner_owned_one_off_as_an_epic(self):
        """`auto_start_replay._is_epic` (DRE-9952) — the replay keeps the epics
        among the window's cards and looks back over their approvals. Read as
        an epic, a one-off wearing `agent:planner` would be replayed as an
        approval it never was."""
        import auto_start_replay

        record = {"identifier": "DRE-3018", "title": PROBE_TITLE,
                  "labels": {"nodes": [{"name": n} for n in PROBE_LABELS]},
                  "children": {"nodes": []}}
        assert auto_start_replay._is_epic(record) is False

    def test_the_replay_still_reads_a_card_with_children_as_an_epic(self):
        import auto_start_replay

        record = {"identifier": "DRE-3018", "title": PROBE_TITLE,
                  "children": {"nodes": [{"identifier": "DRE-3019"}]}}
        assert auto_start_replay._is_epic(record) is True

    def test_the_self_answer_does_not_read_a_planner_owned_one_off_as_an_epic(self):
        """`self_answer._is_epic` (DRE-10082) — the sweep leaves epics' Green
        Light questions to the CEO and the window replay counts them apart.
        Read as an epic, a one-off wearing `agent:planner` would never have its
        reversible question answered, and the replay would file it with the
        epics instead of scoring it."""
        import self_answer

        record = {"identifier": "DRE-3018", "title": PROBE_TITLE,
                  "labels": {"nodes": [{"name": n} for n in PROBE_LABELS]},
                  "children": {"nodes": []}}
        assert self_answer._is_epic(record) is False

    def test_the_self_answer_still_reads_a_card_with_children_as_an_epic(self):
        import self_answer

        record = {"identifier": "DRE-3018", "title": PROBE_TITLE,
                  "children": {"nodes": [{"identifier": "DRE-3019"}]}}
        assert self_answer._is_epic(record) is True
        assert self_answer._is_epic(
            {"title": "[EPIC] the front door", "children": {"nodes": []}}
        ) is True

    def test_the_batch_closer_does_not_read_a_planner_owned_one_off_as_an_epic(self):
        """`batch_cards.skip_reason` (DRE-10829) — a prelaunch merge's
        `Batch closes:` line skips epics, which reach Done through their
        children. Read as an epic, a one-off wearing `agent:planner` would
        never be closed by the merge that delivered it."""
        import batch_cards

        card = {"identifier": "DRE-3018", "title": PROBE_TITLE,
                "state": {"name": "Queued", "type": "unstarted"},
                "labels": {"nodes": [{"name": n} for n in PROBE_LABELS]},
                "children": {"nodes": []}}
        assert batch_cards.skip_reason(card, "agent-bureau-demo") is None

    def test_the_batch_closer_still_skips_a_card_with_children_as_an_epic(self):
        import batch_cards

        card = {"identifier": "DRE-3018", "title": PROBE_TITLE,
                "state": {"name": "Queued", "type": "unstarted"},
                "labels": {"nodes": [{"name": n} for n in PROBE_LABELS]},
                "children": {"nodes": [{"identifier": "DRE-3019"}]}}
        assert "an epic" in batch_cards.skip_reason(card, "agent-bureau-demo")

    def _card_blocked_by(self, title: str, *, children: int = 0) -> tuple:
        """`reconcile.card_relation_blockers` over a card blocked by DRE-3018,
        In Progress, every child of it Done — read as the gate reads it."""
        blocker = {
            "identifier": "DRE-3018", "title": title,
            "state": {"name": "In Progress"},
            "labels": {"nodes": [{"name": n} for n in PROBE_LABELS]},
            "children": {"nodes": [{
                "identifier": f"DRE-30{19 + n}", "title": "a build card",
                "state": {"name": "Done"},
                "labels": {"nodes": [], "pageInfo": {"hasNextPage": False}},
                "children": {"nodes": []},
            } for n in range(children)], "pageInfo": {"hasNextPage": False}},
        }
        card = {"identifier": "DRE-1", "inverseRelations": {"nodes": [{
            "type": "blocks",
            "issue": {"identifier": "DRE-3018", "state": {"name": "In Progress"}},
        }]}}
        reconcile.reset_sweep_cards()
        try:
            # The blocker epic's read, off the door through the read door's
            # Linear copies (DRE-9554): its own fields, then its children.
            with patch.object(reconcile.door_reads, "linear_cards",
                              lambda ids, **_kw: [blocker]), \
                    patch.object(reconcile.door_reads, "linear_children",
                                 lambda ident, **_kw: blocker["children"]["nodes"]), \
                    patch.object(linear_ops, "gql", side_effect=AssertionError(
                        "the gate's read of a blocker sends Linear no read of its own")):
                return reconcile.card_relation_blockers(card)
        finally:
            reconcile.reset_sweep_cards()

    def test_the_card_gate_holds_a_card_behind_a_planner_owned_one_off(self):
        """`reconcile.card_relation_blockers` (DRE-7774) — a card blocked by an
        epic is released once that epic is built out. A card blocked by a
        one-off waits for it to be Done, whatever its `agent:planner` label
        says: read as an epic, it would be held as "not built out" rather than
        on today's line, and given a Done child it would release the card."""
        held, released = self._card_blocked_by(PROBE_TITLE)
        assert held == {"DRE-3018": None}
        assert released == {}

    def test_the_card_gate_still_releases_a_card_behind_a_built_out_epic(self):
        held, released = self._card_blocked_by(PROBE_TITLE, children=1)
        assert held == {}
        assert list(released) == ["DRE-3018"]
        held, released = self._card_blocked_by("[EPIC] the intake front door", children=1)
        assert held == {}
        assert list(released) == ["DRE-3018"]


# ===========================================================================
# 3: the same walk, one level removed — every caller of routing_verdict.route()
# ===========================================================================
#
# `route()` is where `is_epic()` is READ, so a caller that does not pass the
# card's shape gets title-and-children detection and nothing else. That is
# right for a card with no comments to read a stamp from and wrong for one that
# has them — and the difference is invisible at the `is_epic` walk above,
# because these callers never name it.
def _route_call_sites() -> set:
    """Every `routing_verdict.route()` call in `scripts/`, as
    (module, enclosing function).

    An attribute call on the module, plus a bare `route(` inside
    `routing_verdict` itself. Deliberately not "any function named route" —
    `scripts/harness/scenarios/` ships a fixture of that name that has nothing
    to do with routing a card.
    """
    found: set = set()
    for path in sorted(SCRIPTS.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for inner in ast.walk(node):
                if not isinstance(inner, ast.Call):
                    continue
                func = inner.func
                if (isinstance(func, ast.Attribute) and func.attr == "route"
                        and isinstance(func.value, ast.Name)
                        and func.value.id == "routing_verdict"):
                    found.add((path.stem, node.name))
                elif (path.stem == "routing_verdict"
                        and isinstance(func, ast.Name) and func.id == "route"):
                    found.add((path.stem, node.name))
    return found


WALKED_ROUTE = {
    # DRE-4593 moved this call one function out of `_one_off_check` and into
    # `mechanical_verdict`, which the one-off exit and the batch stamper for an
    # epic's children now BOTH call — one classifier, two callers, so a card
    # cannot be routed two ways depending on which door it came through. The
    # call site moved; the answer it owes did not.
    ("planning_route", "mechanical_verdict"),
    ("critic_score", "observe"),
    ("critic_score", "judgement_from_body"),
    ("proof_and_demo", "_verdict"),
    ("routing_verdict", "main"),
    # DRE-6380: the one-off exit's own precheck. It is only ever handed a card
    # that already left as a one-off, so it passes that shape outright.
    ("plan_critic", "one_off_precheck"),
    # DRE-6654: the classifier's precedence-1 read. `planning_classify.run`
    # returns before it on a card that carries any stamp, so there is never one
    # to pass — title and children are the whole answer, and a card they call
    # an epic goes to the model as it always did.
    ("planning_classify", "label_routed"),
}


class TestEveryRouteCallerIsWalked:
    def test_the_walk_covers_every_call_site_in_the_repo(self):
        assert _route_call_sites() == WALKED_ROUTE, (
            "a caller of routing_verdict.route() is not walked below — it "
            "decides epic-ness one level removed and owes the same answer"
        )

    def test_the_audit_still_reads_a_stamped_epic_as_an_epic(self):
        """`critic_score.observe` grades how the critic classified real cards,
        and it already holds their comment bodies. An epic whose title says
        nothing and whose children do not exist yet is exactly the population
        it audits — read as a buildable card, it produces a wrong accuracy
        number, quietly."""
        import critic_score

        card = {
            "identifier": "DRE-3013", "title": "operator-proof the front door",
            "description": "## Acceptance criteria\n- [ ] every path is walked\n",
            "labels": ["agent:planner", "repo:agent-bureau"], "has_children": False,
        }
        seen = critic_score.observe(card, [_stamp("epic")])
        assert seen["source"] == "epic"
        assert seen["verdict"] is None

    def test_the_audit_reads_a_stamped_one_off_as_work(self):
        """The pairing: the stamp is what decides, not the label both cards
        wear."""
        import critic_score

        card = {
            "identifier": "DRE-3018", "title": PROBE_TITLE,
            "description": PROBE_BODY, "labels": PROBE_LABELS,
            "has_children": False,
        }
        seen = critic_score.observe(card, [_stamp("one-off")])
        assert seen["source"] != "epic"
        assert seen["verdict"] == "NEEDS WORK"

    def test_a_body_scored_for_an_epic_is_scored_as_a_plan_test(self):
        import critic_score

        assert critic_score.judgement_from_body(
            "## Acceptance criteria\n- [ ] every child ships green\n",
            title="the front door", labels=["agent:planner"], shape="epic",
        ) == "plan-test"

    def test_a_proof_card_wearing_the_planner_label_still_gets_a_verdict(self):
        """`proof_and_demo._verdict` reads records from `children-detail`,
        which carry no comments — so there is no stamp to pass, and there does
        not need to be: an epic's children are never epics. What it must not do
        is read the label as one."""
        import proof_and_demo

        verdict, _ = proof_and_demo._verdict({
            "identifier": "DRE-3019", "title": "PROOF: the front door holds",
            "body": "## Acceptance criteria\n- [ ] observed in production\n",
            # `agent:ops`, the role a proof card wears (rule 4): since DRE-6227
            # no criterion routes a card to a person, so the label decides.
            "labels": ["agent:planner", "agent:ops", "repo:agent-bureau"],
        })
        assert verdict in proof_and_demo.confirming_verdicts()

    def test_the_one_off_precheck_does_not_read_children_as_an_epic(self):
        """`plan_critic.one_off_precheck` reads a card the one-off exit is
        already holding. A planner-owned card with children and no criteria is
        still a one-off there, so it is sent to the rewrite, not let through as
        an epic."""
        import plan_critic

        assert plan_critic.one_off_precheck({
            "identifier": "DRE-6380", "title": "the front door",
            "description": "We should tidy the front door.\n",
            "labels": ["agent:planner", "repo:agent-bureau"],
            "has_children": True,
        })

    def test_the_label_routed_read_does_not_take_the_planner_label_for_an_epic(self):
        """`planning_classify.label_routed` reads a card nothing has stamped
        yet. The planner label every Planning card wears is not an epic, so the
        role label beside it still routes the card."""
        import planning_classify

        decision = planning_classify.label_routed({
            "identifier": "DRE-6654", "title": "switch the alarm off",
            "description": "## Acceptance criteria\n- [ ] the alarm is off\n",
            "labels": ["agent:planner", "agent:ops", "repo:agent-bureau"],
            "has_children": False,
        })
        assert decision is not None
        assert decision.shape == "one-off"

    def test_the_label_routed_read_leaves_a_card_with_children_to_the_model(self):
        """With no stamp to read, children are what say epic — and an epic is
        not answered on its label."""
        import planning_classify

        assert planning_classify.label_routed({
            "identifier": "DRE-6654", "title": "switch the alarm off",
            "description": "## Acceptance criteria\n- [ ] the alarm is off\n",
            "labels": ["agent:planner", "agent:ops", "repo:agent-bureau"],
            "has_children": True,
        }) is None

    def test_the_classify_command_can_be_given_the_stamp(self, capsys):
        """The CLI is a caller too, and it read `--has-children` but had no way
        to say what the card is stamped."""
        import json as _json

        routing_verdict.main(
            ["classify", "--title", "the front door", "--label", "agent:planner",
             "--shape", "epic"]
        )
        assert _json.loads(capsys.readouterr().out)["source"] == "epic"


class _FakeParent:
    """One parent epic as `cmd_subissue` reads it, with every write recorded."""

    def __init__(self, *, title: str, labels: list, comments: list):
        self.title = title
        self.labels = list(labels)
        self.comments = list(comments)
        self.created: list = []

    def _gql(self, query, variables=None, **_kw):
        self.created.append(variables)
        return {
            "issueCreate": {
                "success": True,
                "issue": {"id": "uuid-3040", "identifier": "DRE-3040",
                          "url": "https://linear.app/x/DRE-3040"},
            }
        }

    def patched(self):
        return _patch_all(
            patch.object(linear_ops, "get_issue", return_value={
                "id": "uuid-parent", "identifier": "DRE-PARENT",
                "title": self.title, "team": {"id": "team-1"},
                "labels": {"nodes": [{"name": n} for n in self.labels]},
            }),
            patch.object(linear_ops, "_issue_label_names", return_value=self.labels),
            patch.object(linear_ops, "_issue_has_children", return_value=False),
            patch.object(linear_ops, "comment_bodies", return_value=self.comments),
            patch.object(linear_ops, "state_id", return_value="state-backlog"),
            patch.object(linear_ops, "_team_label_ids", return_value=["l1"]),
            patch.object(linear_ops, "gql", side_effect=self._gql),
        )


class _patch_all:
    """Several patches as one context manager — the nesting these tests would
    otherwise repeat five times over."""

    def __init__(self, *patches):
        self._patches = patches

    def __enter__(self):
        for p in self._patches:
            p.__enter__()
        return self

    def __exit__(self, *exc):
        for p in reversed(self._patches):
            p.__exit__(*exc)
        return False


# =========================================================================== #
# DRE-6414: the growth record names every card, carries the question's marker #
# and reads the approved size                                                 #
# =========================================================================== #
#
# DRE-5577's record read **Green-lit at: 17 · Now running: 41** with "(none)"
# under "Added since green light": 24 cards joined that the record could not
# name, because `render_artifact` listed only the additions the discovery
# route filed. The record now lists every joined card, carries one line per
# growth question the sweep asked (the marker that keeps it from asking
# twice), and answers what size the CEO last approved.

GROWTH_GREEN_LIGHT = "2026-10-01T17:00:00.000Z"
GROWTH_BEFORE = "2026-10-01T16:00:00.000Z"
GROWTH_JOINED = "2026-10-03T18:30:00.000Z"
GROWTH_ASKED = "2026-10-05T17:00:00Z"
GROWTH_SETTLED = "2026-10-06T17:00:00Z"


class _GrowthEpic:
    """The `linear_ops` module for one epic's growth record: `gql` answers the
    epic read, `set_description` stores what was written."""

    def __init__(self, description, before, after, *, joined_at=GROWTH_JOINED,
                 green_lit_at=GROWTH_GREEN_LIGHT, state="In Progress"):
        self.description = description
        self.children = (
            [{"identifier": f"DRE-{100 + n}", "createdAt": GROWTH_BEFORE}
             for n in range(before)]
            + [{"identifier": f"DRE-{900 + n}", "createdAt": joined_at}
               for n in range(after)]
        )
        self.green_lit_at = green_lit_at
        self.state = state
        self.writes: list[str] = []
        self.comments: list[tuple[str, str]] = []

    def gql(self, query, variables=None, **kw):
        # The epic is read through `door_reads`' Linear copies since DRE-9557.
        return linear_copy_adapter.through_copies(
            self._legacy, linear_copy_adapter.MID_EPIC)(query, variables, **kw)

    def _legacy(self, query, variables=None, **_kw):
        history = ([{"createdAt": self.green_lit_at, "toState": {"name": "In Progress"}}]
                   if self.green_lit_at else [])
        return {"issue": {
            "identifier": "DRE-5577", "description": self.description,
            "state": {"name": self.state},
            "children": {"nodes": list(self.children)},
            "history": {"nodes": history},
            "comments": {"nodes": [], "pageInfo": {"hasNextPage": False}},
        }}

    def set_description(self, identifier, body):
        self.writes.append(body)
        self.description = body

    def cmd_comment(self, identifier, body):
        self.comments.append((identifier, body))

    def count_comments(self, identifier, needle, **kw):
        return sum(1 for i, b in self.comments if i == identifier and needle in b)

    def comment_count(self, identifier):
        # The epic read selects no comment page (DRE-9557, as `_EPIC_QUERY`
        # selected none), so the count is read by identifier.
        return len(self.comments)


class TestEveryJoinedCardIsListed:
    def test_a_count_that_rose_with_none_listed_lists_each_card_as_unrecorded(self):
        # DRE-5577's shape: green-lit at 17, running 41, nothing named.
        ops = _GrowthEpic("The plan.", 17, 24)
        report = mid_epic.refresh_epic_growth(ops, "DRE-5577")
        assert report["unrecorded"] == [f"DRE-{900 + n}" for n in range(24)]
        additions = mid_epic.parse_artifact(ops.description)["additions"]
        assert [a["id"] for a in additions] == [f"DRE-{900 + n}" for n in range(24)]
        when = linear_ops_pacific(GROWTH_JOINED)
        for a in additions:
            assert a["because"] == f"unrecorded: joined {when} with no discovery record"

    def test_the_unrecorded_notice_on_the_epic_is_unchanged(self):
        ops = _GrowthEpic("The plan.", 3, 1)
        mid_epic.refresh_epic_growth(ops, "DRE-5577")
        assert [b for _, b in ops.comments
                if f"{mid_epic.UNRECORDED_TAG}: DRE-900" in b], ops.comments

    def test_once_listed_the_record_converges(self):
        ops = _GrowthEpic("The plan.", 3, 2)
        mid_epic.refresh_epic_growth(ops, "DRE-5577")
        written = len(ops.writes)
        report = mid_epic.refresh_epic_growth(ops, "DRE-5577")
        assert len(ops.writes) == written
        assert report["unrecorded"] == []

    def test_the_route_of_each_joined_card_is_read_off_the_record(self):
        ops = _GrowthEpic("The plan.", 3, 2)
        mid_epic.refresh_epic_growth(
            ops, "DRE-5577", add={"id": "DRE-900", "because": "a second call site"})
        report = mid_epic.refresh_epic_growth(ops, "DRE-5577")
        assert [(j["id"], j["route"]) for j in report["joined"]] == [
            ("DRE-900", "addition"), ("DRE-901", "unrecorded")]
        assert report["joined"][0]["because"] == "a second call site"

    def test_an_unreadable_green_light_lists_nothing(self):
        ops = _GrowthEpic("The plan.", 3, 2, green_lit_at=None)
        report = mid_epic.refresh_epic_growth(ops, "DRE-5577")
        assert report["unrecorded"] == []
        assert mid_epic.parse_artifact(ops.description)["additions"] == []


def linear_ops_pacific(iso: str) -> str:
    """The Pacific time the record writes for a child's creation time."""
    import dead_run

    return dead_run.pacific(mid_epic._ts(iso))


class TestTheGrowthQuestionLine:
    def _record(self, *lines):
        return mid_epic.render_artifact(
            10, 25, [], [], questions=[mid_epic.parse_question_line(line)
                                       for line in lines])

    def test_none_when_no_question_was_asked(self):
        block = mid_epic.render_artifact(10, 12, [], [])
        assert f"{mid_epic.QUESTION_HEADING}\n- (none)" in block
        assert mid_epic.parse_artifact(block)["questions"] == []

    @pytest.mark.parametrize("bullet", ["-", "*"])
    def test_an_open_question_round_trips(self, bullet):
        line = f"{bullet} DRE-7001 — asked {GROWTH_ASKED} at 25 cards — open"
        parsed = mid_epic.parse_artifact(self._record(line))["questions"]
        assert parsed == [{"id": "DRE-7001", "asked": GROWTH_ASKED, "at": 25,
                           "status": "open", "settled": None}]

    @pytest.mark.parametrize("status", ["re-approved", "withdrawn", "split"])
    def test_a_settled_question_round_trips(self, status):
        line = f"- DRE-7001 — asked {GROWTH_ASKED} at 25 cards — {status} {GROWTH_SETTLED}"
        parsed = mid_epic.parse_artifact(self._record(line))["questions"]
        assert parsed == [{"id": "DRE-7001", "asked": GROWTH_ASKED, "at": 25,
                           "status": status, "settled": GROWTH_SETTLED}]

    def test_a_question_motion_is_recorded_and_then_settled_in_place(self):
        ops = _GrowthEpic("The plan.", 10, 15)
        asked = {"id": "DRE-7001", "asked": GROWTH_ASKED, "at": 25,
                 "status": "open", "settled": None}
        mid_epic.refresh_epic_growth(ops, "DRE-5577", question=asked)
        assert mid_epic.parse_artifact(ops.description)["questions"] == [asked]
        settled = dict(asked, status="re-approved", settled=GROWTH_SETTLED)
        report = mid_epic.refresh_epic_growth(ops, "DRE-5577", question=settled)
        assert mid_epic.parse_artifact(ops.description)["questions"] == [settled]
        assert report["questions"] == [settled]

    def test_a_question_older_than_the_newest_green_light_is_retired(self):
        old = f"- DRE-7001 — asked {GROWTH_BEFORE} at 25 cards — re-approved {GROWTH_BEFORE}"
        record = mid_epic.render_artifact(10, 25, [], [], questions=[
            mid_epic.parse_question_line(old)])
        ops = _GrowthEpic("The plan.\n\n" + record + "\n", 10, 15)
        report = mid_epic.refresh_epic_growth(ops, "DRE-5577")
        assert report["questions"] == []
        assert mid_epic.parse_artifact(ops.description)["questions"] == []


class TestTheApprovedSize:
    def _q(self, status, at, asked=GROWTH_ASKED, settled=GROWTH_SETTLED):
        return {"id": "DRE-7001", "asked": asked, "at": at, "status": status,
                "settled": None if status == "open" else settled}

    def test_the_green_lit_count_when_nothing_was_settled(self):
        assert mid_epic.approved_size({"questions": []}, 10, GROWTH_GREEN_LIGHT) == 10
        assert mid_epic.approved_size(
            {"questions": [self._q("open", 25)]}, 10, GROWTH_GREEN_LIGHT) == 10

    @pytest.mark.parametrize("status", ["re-approved", "withdrawn"])
    def test_a_settled_line_newer_than_the_green_light_is_the_approved_size(self, status):
        assert mid_epic.approved_size(
            {"questions": [self._q(status, 25)]}, 10, GROWTH_GREEN_LIGHT) == 25

    def test_a_split_is_not_an_approval(self):
        assert mid_epic.approved_size(
            {"questions": [self._q("split", 25)]}, 10, GROWTH_GREEN_LIGHT) == 10

    def test_the_newest_settled_line_wins(self):
        first = self._q("re-approved", 25)
        second = dict(self._q("withdrawn", 51), id="DRE-7002",
                      asked="2026-10-07T17:00:00Z", settled="2026-10-08T17:00:00Z")
        assert mid_epic.approved_size(
            {"questions": [second, first]}, 10, GROWTH_GREEN_LIGHT) == 51

    def test_a_line_older_than_the_green_light_does_not_count(self):
        stale = self._q("re-approved", 25, asked=GROWTH_BEFORE, settled=GROWTH_BEFORE)
        assert mid_epic.approved_size({"questions": [stale]}, 10, GROWTH_GREEN_LIGHT) == 10

    def test_an_unreadable_green_light_has_no_approved_size(self):
        assert mid_epic.approved_size({"questions": []}, None, None) is None

    def test_the_refresh_reports_the_approved_size(self):
        ops = _GrowthEpic("The plan.", 10, 15)
        mid_epic.refresh_epic_growth(ops, "DRE-5577", question=self._q("re-approved", 25))
        report = mid_epic.refresh_epic_growth(ops, "DRE-5577")
        assert (report["green_lit"], report["approved"], report["current"]) == (10, 25, 25)


class TestADiscoveryRecordReplacesAnUnrecordedLine:
    def test_the_filers_because_wins(self):
        # The sweep named DRE-900 before its filer's record write landed.
        ops = _GrowthEpic("The plan.", 3, 1)
        mid_epic.refresh_epic_growth(ops, "DRE-5577")
        assert mid_epic.parse_artifact(ops.description)["additions"][0][
            "because"].startswith("unrecorded:")
        report = mid_epic.refresh_epic_growth(
            ops, "DRE-5577", add={"id": "DRE-900", "because": "a second call site"})
        assert mid_epic.parse_artifact(ops.description)["additions"] == [
            {"id": "DRE-900", "because": "a second call site"}]
        assert [j["route"] for j in report["joined"]] == ["addition"]
