"""RED-first: the automatic epic start's decision, as one function (DRE-9950).

`scripts/auto_start.py` answers, for an epic waiting in Green Light, whether
it would start, wait for room, or stay with the CEO — and which of the five
conditions decided it. The conditions are asked in order, the first that
fails decides:

  1 critics-passed   — `plan_critic.pre_passed` and `plan_critic.post_release`
  2 live-mandate     — `epic_initiative` and `mandate`
  3 fits-mandate     — the mandate's counts, then `epic_cap.room_for`
  4 no-kept-act      — `operator_rules.rule_outcome`, `plan_ceo_steps.declared`
  5 admission-room   — `admission.room`

It reads nothing live and moves nothing: the inputs are handed in.

Run: cd bureau-pipeline && python3 -m pytest tests/test_auto_start.py -v
"""
from __future__ import annotations

import ast
import os
import sys
from dataclasses import replace
from datetime import date
from pathlib import Path
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")

import admission  # noqa: E402
import auto_start  # noqa: E402
import epic_cap  # noqa: E402
import epic_initiative  # noqa: E402
import linear_ops  # noqa: E402
import mandate  # noqa: E402
import operator_rules  # noqa: E402
import plan_critic  # noqa: E402

EPIC = "DRE-500"
ME = "user-fleet"
OTHER = "user-stranger"
NAME = "DeltaSolv MVP"


# --------------------------------------------------------------------------- #
# fixtures                                                                     #
# --------------------------------------------------------------------------- #

def _node(body: str, at: str, user: str | None = ME) -> dict:
    return {"body": body, "createdAt": at, "user": {"id": user} if user else None}


def _passed_nodes(user: str | None = ME) -> list[dict]:
    """Both critics passed, newest first as the door returns them."""
    return [
        _node(plan_critic.marker(plan_critic.STAGE_POST, 1, plan_critic.PASS),
              "2026-12-08T10:00:00.000Z", user),
        _node(plan_critic.marker(plan_critic.STAGE_PRE, 1, plan_critic.PASS),
              "2026-12-08T09:00:00.000Z", user),
        _node("The plan, written up.", "2026-12-08T08:00:00.000Z", OTHER),
    ]


def _records(nodes=None, me: str | None = ME) -> list[dict]:
    return auto_start.comment_records(_passed_nodes() if nodes is None else nodes, me)


def _mandate(**overrides) -> mandate.Mandate:
    fields = dict(
        initiative=NAME, epics=2, cards_per_epic=3,
        repos=("bureau-pipeline", "foundry"), ends=date(2026, 12, 31),
        kept_acts=(), standing=False, comment_id="comment-1",
        signed_at="2026-12-01T00:00:00.000Z")
    fields.update(overrides)
    return mandate.Mandate(**fields)


def _child(n: int, **overrides) -> auto_start.Child:
    fields = dict(identifier=f"DRE-{600 + n}", title=f"Build part {n}",
                  description="Ordinary work.", labels=("repo:bureau-pipeline",),
                  state="Queued")
    fields.update(overrides)
    return auto_start.Child(**fields)


def _split(the_mandate=None, own: int = 0, fleet: int = 3, cap: int = 15):
    m = the_mandate or _mandate()
    by_initiative = {NAME: [f"DRE-{900 + k}" for k in range(own)],
                     None: [f"DRE-{800 + k}" for k in range(fleet - own)]}
    return epic_cap.split(cap, {m.initiative: m}, by_initiative)


def _inputs(**overrides) -> auto_start.Inputs:
    the_mandate = overrides.get("mandate", _mandate())
    fields = dict(
        identifier=EPIC,
        title="DeltaSolv onboarding",
        description="An ordinary epic.",
        labels=("repo:bureau-pipeline",),
        children=(_child(1), _child(2)),
        comments=_records(),
        initiative=epic_initiative.Initiative(
            id="init-1", name=NAME, status="Active", target_date=None),
        mandate=the_mandate,
        split=_split(the_mandate if isinstance(the_mandate, mandate.Mandate) else None),
        count=admission.Count(person_steps=2, unproven_epics=3, total=5),
        cap=10,
    )
    fields.update(overrides)
    return auto_start.Inputs(**fields)


# --------------------------------------------------------------------------- #
# all five hold                                                                #
# --------------------------------------------------------------------------- #

def test_all_five_hold_starts():
    decision = auto_start.decide(_inputs())
    assert (decision.answer, decision.condition, decision.name) == ("start", 0, "all-five")
    line = auto_start.shadow_line(EPIC, decision)
    assert line.startswith(f"auto-start: {EPIC} would start — all five hold: ")
    assert decision.reason and line.endswith(decision.reason)


# --------------------------------------------------------------------------- #
# condition 1 — critics-passed                                                 #
# --------------------------------------------------------------------------- #

def test_condition_1_fails_on_a_post_send_back_after_an_older_pass():
    nodes = [
        _node(plan_critic.marker(plan_critic.STAGE_POST, 2, plan_critic.SEND_BACK,
                                 "a gap"), "2026-12-08T11:00:00.000Z"),
        *_passed_nodes(),
    ]
    decision = auto_start.decide(_inputs(comments=_records(nodes)))
    assert (decision.answer, decision.condition, decision.name) == ("ceo", 1, "critics-passed")


def test_condition_1_fails_when_the_newest_pre_record_is_send_back():
    nodes = [
        _node(plan_critic.marker(plan_critic.STAGE_PRE, 2, plan_critic.SEND_BACK,
                                 "a gap"), "2026-12-08T11:00:00.000Z"),
        *_passed_nodes(),
    ]
    decision = auto_start.decide(_inputs(comments=_records(nodes)))
    assert (decision.answer, decision.condition, decision.name) == ("ceo", 1, "critics-passed")
    assert "first critic" in decision.reason


def test_condition_1_holds_when_pre_passed_and_post_released():
    records = _records()
    assert plan_critic.pre_passed(records) is True
    assert plan_critic.post_release(records, EPIC)[0] == plan_critic.POST_RELEASED
    assert auto_start.decide(_inputs(comments=records)).condition != 1


def test_condition_1_fails_on_markers_another_user_posted_and_holds_on_mine():
    theirs = auto_start.comment_records(_passed_nodes(user=OTHER), ME)
    decision = auto_start.decide(_inputs(comments=theirs))
    assert (decision.answer, decision.condition) == ("ceo", 1)
    mine = auto_start.comment_records(_passed_nodes(user=ME), ME)
    assert auto_start.decide(_inputs(comments=mine)).answer == "start"


def test_condition_1_ignores_a_boundary_naming_another_epic():
    """`post_release` is asked about THIS epic: a trusted `plan-cycle:`
    boundary naming another epic opens no fresh attempt here, so the second
    critic's pass before it still releases the plan (DRE-2721's scope)."""
    nodes = [
        _node(plan_critic.cycle_marker("DRE-999"), "2026-12-08T11:00:00.000Z"),
        *_passed_nodes(),
    ]
    records = _records(nodes)
    assert plan_critic.post_release(records)[0] != plan_critic.POST_RELEASED
    assert auto_start.decide(_inputs(comments=records)).answer == "start"
    own = [_node(plan_critic.cycle_marker(EPIC), "2026-12-08T11:00:00.000Z"),
           *_passed_nodes()]
    decision = auto_start.decide(_inputs(comments=_records(own)))
    assert (decision.answer, decision.condition, decision.name) == ("ceo", 1, "critics-passed")


def test_inputs_refuse_plain_string_comments():
    bodies = [plan_critic.marker(plan_critic.STAGE_PRE, 1, plan_critic.PASS),
              plan_critic.marker(plan_critic.STAGE_POST, 1, plan_critic.PASS)]
    with pytest.raises(TypeError):
        _inputs(comments=bodies)


# --------------------------------------------------------------------------- #
# comment_records                                                              #
# --------------------------------------------------------------------------- #

def test_comment_records_marks_only_me_and_puts_oldest_first():
    nodes = [
        _node("newest", "2026-12-08T12:00:00.000Z", ME),
        _node("middle", "2026-12-08T11:00:00.000Z", OTHER),
        _node("oldest", "2026-12-08T10:00:00.000Z", None),
    ]
    records = auto_start.comment_records(nodes, ME)
    assert [r["body"] for r in records] == ["oldest", "middle", "newest"]
    assert [r["authored_by_pipeline"] for r in records] == [False, False, True]
    assert records[0]["created_at"] == "2026-12-08T10:00:00.000Z"
    assert set(records[0]) == {"body", "authored_by_pipeline", "created_at"}


def test_comment_records_with_no_viewer_marks_nobody():
    nodes = [_node("mine", "2026-12-08T12:00:00.000Z", ME)]
    assert [r["authored_by_pipeline"] for r in auto_start.comment_records(nodes, None)] == [False]


def test_comment_records_sorts_by_created_at_not_by_position():
    nodes = [
        _node("b", "2026-12-08T11:00:00.000Z"),
        _node("c", "2026-12-08T12:00:00.000Z"),
        _node("a", "2026-12-08T10:00:00.000Z"),
    ]
    assert [r["body"] for r in auto_start.comment_records(nodes, ME)] == ["a", "b", "c"]


def test_comment_records_puts_an_unreadable_created_at_first():
    nodes = [
        _node("b", "2026-12-08T11:00:00.000Z"),
        _node("odd", "not a time"),
        _node("a", "2026-12-08T10:00:00.000Z"),
    ]
    records = auto_start.comment_records(nodes, ME)
    assert [r["body"] for r in records] == ["odd", "a", "b"]
    assert records[0]["created_at"] == "not a time"


# --------------------------------------------------------------------------- #
# condition 2 — live-mandate                                                   #
# --------------------------------------------------------------------------- #

def test_condition_2_fails_with_no_initiative():
    decision = auto_start.decide(_inputs(
        initiative=epic_initiative.NoInitiative("the epic is in no project")))
    assert (decision.answer, decision.condition, decision.name) == ("ceo", 2, "live-mandate")
    assert "the epic is in no project" in decision.reason


def test_condition_2_fails_with_no_live_mandate():
    decision = auto_start.decide(_inputs(
        mandate=mandate.NoMandate(mandate.DRAFT), split=_split()))
    assert (decision.answer, decision.condition, decision.name) == ("ceo", 2, "live-mandate")
    assert mandate.DRAFT in decision.reason


def test_condition_2_fails_on_a_mandate_for_another_initiative():
    """A caller that hands in another initiative's mandate gets no start. The
    split is keyed by that mandate's name, so condition 3 cannot mask it."""
    theirs = _mandate(initiative="Another Initiative")
    split = epic_cap.split(15, {theirs.initiative: theirs}, {None: ["DRE-801"]})
    decision = auto_start.decide(_inputs(mandate=theirs, split=split))
    assert (decision.answer, decision.condition, decision.name) == ("ceo", 2, "live-mandate")
    assert mandate.ANOTHER in decision.reason
    assert NAME in decision.reason


# --------------------------------------------------------------------------- #
# condition 3 — fits-mandate                                                   #
# --------------------------------------------------------------------------- #

def test_condition_3_fails_on_more_cards_than_the_mandate_allows():
    children = tuple(_child(k) for k in range(1, 5))  # four, over cards_per_epic=3
    decision = auto_start.decide(_inputs(children=children))
    assert (decision.answer, decision.condition, decision.name) == ("ceo", 3, "fits-mandate")


def test_condition_3_does_not_count_canceled_or_duplicate_children():
    children = (_child(1), _child(2), _child(3),
                _child(4, state="Canceled"), _child(5, state="Duplicate"))
    assert auto_start.decide(_inputs(children=children)).answer == "start"


def test_condition_3_fails_on_a_repo_outside_the_mandate():
    children = (_child(1), _child(2, labels=("repo:portico",)))
    decision = auto_start.decide(_inputs(children=children))
    assert (decision.answer, decision.condition, decision.name) == ("ceo", 3, "fits-mandate")
    assert "portico" in decision.reason


def test_condition_3_reads_the_epics_own_repo_labels():
    decision = auto_start.decide(_inputs(labels=("repo:portico",)))
    assert (decision.answer, decision.condition, decision.name) == ("ceo", 3, "fits-mandate")
    assert "portico" in decision.reason


def test_condition_3_reads_a_repo_label_whatever_its_case():
    """A `Repo:` prefix is still a repo label: reading it as no label at all
    would let an outside repo pass the mandate check."""
    decision = auto_start.decide(_inputs(labels=("Repo:portico",)))
    assert (decision.answer, decision.condition, decision.name) == ("ceo", 3, "fits-mandate")
    assert "portico" in decision.reason
    children = (_child(1), _child(2, labels=("REPO:Bureau-Pipeline",)))
    assert auto_start.decide(_inputs(children=children)).answer == "start"


def test_condition_3_queues_when_the_initiative_has_no_slot():
    the_mandate = _mandate()
    decision = auto_start.decide(_inputs(split=_split(the_mandate, own=2, fleet=4)))
    assert (decision.answer, decision.condition, decision.name) == ("queue", 3, "fits-mandate")


# --------------------------------------------------------------------------- #
# condition 4 — no-kept-act                                                    #
# --------------------------------------------------------------------------- #

def test_condition_4_fails_on_a_kept_act_the_mandate_does_not_list():
    children = (_child(1), _child(2, description="Set up branch protection on main."))
    decision = auto_start.decide(_inputs(children=children))
    assert (decision.answer, decision.condition, decision.name) == ("ceo", 4, "no-kept-act")
    assert "DRE-602" in decision.reason
    assert "github-branch-protection" in decision.reason
    assert "branch protection" in decision.reason


def test_condition_4_holds_for_a_kept_act_the_mandate_lists():
    the_mandate = _mandate(kept_acts=("github-branch-protection",))
    children = (_child(1), _child(2, description="Set up branch protection on main."))
    decision = auto_start.decide(_inputs(children=children, mandate=the_mandate,
                                         split=_split(the_mandate)))
    assert decision.answer == "start"


def test_condition_4_reads_a_childs_title():
    children = (_child(1), _child(2, title="Set up branch protection on main",
                                  description="Ordinary work."))
    decision = auto_start.decide(_inputs(children=children))
    assert (decision.answer, decision.condition, decision.name) == ("ceo", 4, "no-kept-act")
    assert "DRE-602" in decision.reason
    assert "github-branch-protection" in decision.reason


def test_condition_4_reads_the_epic_itself():
    decision = auto_start.decide(_inputs(description="Needs an IAM change first."))
    assert (decision.condition, decision.name) == (4, "no-kept-act")
    assert EPIC in decision.reason


def test_condition_4_destructive_go_fails_whatever_kept_acts_lists():
    text = "This step does a force-push; ask for the go again right before it."
    match = operator_rules.rule_outcome("Rewrite history", text)
    assert (match.outcome, match.act) == (operator_rules.CEO, operator_rules.DESTRUCTIVE_GO)
    the_mandate = _mandate(kept_acts=operator_rules.KEPT_ACTS)
    children = (_child(1), _child(2, title="Rewrite history", description=text))
    decision = auto_start.decide(_inputs(children=children, mandate=the_mandate,
                                         split=_split(the_mandate)))
    assert (decision.answer, decision.condition, decision.name) == ("ceo", 4, "no-kept-act")
    assert operator_rules.DESTRUCTIVE_GO in decision.reason


def test_condition_4_fails_on_a_kept_act_line_naming_an_unknown_id():
    the_mandate = _mandate(kept_acts=operator_rules.KEPT_ACTS)
    children = (_child(1), _child(2, description="Do it.\n\n**Kept act:** dns-change\n"))
    decision = auto_start.decide(_inputs(children=children, mandate=the_mandate,
                                         split=_split(the_mandate)))
    assert (decision.answer, decision.condition, decision.name) == ("ceo", 4, "no-kept-act")
    assert "dns-change" in decision.reason


def test_condition_4_kept_act_line_follows_the_mandate():
    body = "Do it.\n\n**Kept act:** `github-secrets`\n"
    children = (_child(1), _child(2, description=body))
    assert auto_start.decide(_inputs(children=children)).condition == 4
    the_mandate = _mandate(kept_acts=("github-secrets",))
    decision = auto_start.decide(_inputs(children=children, mandate=the_mandate,
                                         split=_split(the_mandate)))
    assert decision.answer == "start"


def test_condition_4_skips_a_canceled_child():
    children = (_child(1), _child(2, description="Needs an IAM change.", state="Canceled"))
    assert auto_start.decide(_inputs(children=children)).answer == "start"


# --------------------------------------------------------------------------- #
# condition 5 — admission-room                                                 #
# --------------------------------------------------------------------------- #

def test_condition_5_queues_when_admission_has_no_room():
    decision = auto_start.decide(_inputs(
        count=admission.Count(person_steps=6, unproven_epics=4, total=10), cap=10))
    assert (decision.answer, decision.condition, decision.name) == ("queue", 5, "admission-room")


# --------------------------------------------------------------------------- #
# order                                                                        #
# --------------------------------------------------------------------------- #

def test_the_lower_numbered_failing_condition_decides():
    decision = auto_start.decide(_inputs(
        mandate=mandate.NoMandate(mandate.NOT_CEO), split=_split(),
        count=admission.Count(person_steps=6, unproven_epics=4, total=10), cap=10))
    assert (decision.condition, decision.name) == (2, "live-mandate")
    kept = auto_start.decide(_inputs(
        description="Needs an IAM change first.",
        count=admission.Count(person_steps=6, unproven_epics=4, total=10), cap=10))
    assert (kept.answer, kept.condition) == ("ceo", 4)


# --------------------------------------------------------------------------- #
# shadow_line                                                                  #
# --------------------------------------------------------------------------- #

def test_shadow_line_prints_exactly_the_three_forms():
    assert auto_start.TAG == "auto-start:"
    start = auto_start.Decision("start", 0, "all-five", "why")
    queue = auto_start.Decision("queue", 5, "admission-room", "full")
    ceo = auto_start.Decision("ceo", 2, "live-mandate", "no mandate comment")
    assert auto_start.shadow_line("DRE-7", start) == (
        "auto-start: DRE-7 would start — all five hold: why")
    assert auto_start.shadow_line("DRE-7", queue) == (
        "auto-start: DRE-7 would wait (queued) — condition 5 admission-room: full")
    assert auto_start.shadow_line("DRE-7", ceo) == (
        "auto-start: DRE-7 would wait (left for the CEO) — condition 2 "
        "live-mandate: no mandate comment")


def test_shadow_line_refuses_an_unknown_answer():
    assert auto_start.ANSWERS == ("start", "queue", "ceo")
    with pytest.raises(ValueError):
        auto_start.shadow_line("DRE-7", auto_start.Decision("maybe", 0, "x", "y"))


def test_shadow_line_over_each_real_answer():
    for inputs in (_inputs(), _inputs(split=_split(own=2, fleet=4)),
                   _inputs(initiative=epic_initiative.NoInitiative("x"))):
        line = auto_start.shadow_line(EPIC, auto_start.decide(inputs))
        assert line.startswith(auto_start.TAG + " ")
        assert "\n" not in line


# --------------------------------------------------------------------------- #
# reads nothing live                                                           #
# --------------------------------------------------------------------------- #

def test_decide_makes_no_linear_request():
    def refuse(*_a, **_k):
        raise AssertionError("auto_start reached Linear")
    with mock.patch.object(linear_ops, "gql", refuse), \
         mock.patch.object(linear_ops, "gql_paged", refuse), \
         mock.patch.object(linear_ops, "viewer_id", refuse), \
         mock.patch("urllib.request.urlopen", refuse):
        for inputs in (_inputs(), _inputs(split=_split(own=2, fleet=4)),
                       _inputs(children=(_child(1, description="An IAM change."),))):
            auto_start.decide(inputs)
        auto_start.comment_records(_passed_nodes(), ME)


def test_auto_start_imports_no_linear_client():
    tree = ast.parse((ROOT / "scripts" / "auto_start.py").read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert not imported & {"linear_ops", "door_reads", "bureau_read", "urllib", "requests"}


def test_inputs_are_frozen():
    with pytest.raises(Exception):
        _inputs().identifier = "DRE-1"  # type: ignore[misc]
    assert replace(_inputs(), cap=3).cap == 3
