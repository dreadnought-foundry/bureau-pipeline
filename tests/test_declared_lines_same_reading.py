"""RED-first (DRE-13771): a card's declared lines are read one way everywhere.

The automatic start reads them the way the plan check does (DRE-13767). An
urgent bug card and an agent's own answer give the same answer here, and the
log names the card and the kind of line, never the card's words. Nothing here
is a real card.

Run: python3 -m pytest tests/test_declared_lines_same_reading.py -v
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "tests")]

import auto_start  # noqa: E402
import operator_rules  # noqa: E402
import plan_ceo_steps  # noqa: E402
import plan_held_repo  # noqa: E402
import plan_proof_reach  # noqa: E402
import self_answer  # noqa: E402
import test_auto_start as world  # noqa: E402
import test_bug_level_promotion as bugs  # noqa: E402
import test_self_answer as answers  # noqa: E402
from test_auto_start_declared_lines import asks, decide  # noqa: E402

WORDS = "blue lantern"
LABELS = [label.strip("*").rstrip(":") for label in plan_ceo_steps.DECLARED]
DECLARES = [*(f"{label} {WORDS}" for label in plan_ceo_steps.DECLARED),
            f"{plan_held_repo.OPENER} {WORDS}"]


# --- the spellings that were still missed --------------------------------------

@pytest.mark.parametrize("label", LABELS)
def test_a_line_that_opens_with_the_label_needs_no_mark_after_it(label):
    asks(decide({"description": f"Do it.\n\n{label} {WORDS}\n"}), "DRE-602")
    asks(decide({"description": f"Do it.\n\n- {label} {WORDS}\n"}), "DRE-602")


@pytest.mark.parametrize("quote", ['"{}"', "“{}”", "'{}'", "‘{}’", "`{}`"])
def test_a_step_in_quotes_in_the_middle_of_a_line_is_read(quote):
    text = f"One more: {quote.format(plan_held_repo.OPENER)} {WORDS}."
    asks(decide({"description": text}), "DRE-602")
    asks(decide(description=text), world.EPIC)


def test_a_second_kept_act_on_the_same_line_is_read():
    mandate = world._mandate(kept_acts=("github-secrets",))
    for between in (", ", " and ", "; ", " / "):
        body = f"**Kept act:** github-secrets{between}aws-access"
        asks(decide({"description": body}, mandate=mandate,
                    split=world._split(mandate)), "DRE-602", "aws-access")
    body = "**Kept act:** github-secrets\n"
    assert decide({"description": body}, mandate=mandate,
                  split=world._split(mandate)).answer == "start"


@pytest.mark.parametrize("text", [
    "The kept actions stay in the list.",
    "The page acts on productions of every size.",
    "We say who signs in, then the CEO signs his own page.",
    "The report names each step that needs the team.",
])
def test_ordinary_words_still_start(text):
    assert decide({"description": text}).answer == "start"


# --- the plan check's own example text -------------------------------------------

def examples():
    card = {"identifier": "DRE-9", "title": "Do it by hand", "state": "Queued",
            "labels": ["needs-human", "no-code"]}
    return plan_ceo_steps.person_findings([card], [{"identifier": "DRE-9", "body": "Ordinary."}])[0]


def test_the_plan_checks_examples_are_left_out_only_in_the_plans_thread():
    note = world._node(f"- {examples()}\n", "2026-12-08T08:30:00.000Z")
    assert decide(comments=world._records([*world._passed_nodes(), note])).answer == "start"
    asks(decide({"description": f"Do it.\n\n{examples()}\n"}), "DRE-602")
    asks(decide(description=f"The plan.\n\n{examples()}\n"), world.EPIC)


def criterion(row):
    return f"Do it.\n\n## Acceptance criteria\n\n- [ ] It works.\n- [ ] {row} {WORDS}\n"


# --- an agent's own answer --------------------------------------------------------

def left(**over):
    decision = self_answer.decide(answers.inputs(**over))
    assert (decision.answer, decision.condition, decision.name) == (
        self_answer.CEO, 3, "no-kept-act")
    assert WORDS not in self_answer.left_line("DRE-1", decision)
    return decision


@pytest.mark.parametrize("line", DECLARES)
def test_an_agent_never_answers_for_a_card_that_declares_a_step(line):
    left(description=f"Do it.\n\n{line}\n")
    left(title=line)
    left(question_body=answers.question(finding=f"One is left. {line}"))


@pytest.mark.parametrize("row", plan_proof_reach.PERSON_ROWS)
def test_an_agent_never_answers_for_a_card_with_a_criterion_on_a_persons_row(row):
    left(description=criterion(row))


def test_an_agent_never_answers_for_a_card_with_steps_after_its_merge():
    left(description="Do it.\n\n```machine-steps\n[]\n```\n")


def test_an_ordinary_question_is_still_answered():
    assert self_answer.decide(answers.inputs()).answer == self_answer.ANSWER


def test_the_line_about_spending_never_repeats_the_question():
    for field in ("finding", "ask", "why"):
        text = f"The budget for the {WORDS} is tight."
        decision = self_answer.decide(answers.inputs(
            question_body=answers.question(**{field: text})))
        assert (decision.condition, decision.name) == (4, "no-spending")
        assert WORDS not in self_answer.left_line("DRE-1", decision)
        assert "“budget”" in decision.reason


# --- an urgent bug card -------------------------------------------------------------

def skips(**over):
    return bugs.reconcile.bug_skips([bugs._bug("DRE-901", "P0", **over)], bugs.FLEET)


@pytest.mark.parametrize("line", DECLARES)
def test_an_urgent_bug_that_declares_a_step_skips_nothing(line):
    found, kept = skips(description=f"Fix it.\n\n{line}\n")
    assert found == {} and list(kept) == ["DRE-901"]
    said = bugs.reconcile.bug_skip_kept_line("DRE-901", *kept["DRE-901"])
    assert said.startswith("bug-skip: DRE-901 P0 — no skip: ")
    assert said.endswith("; left to the CEO") and "\n" not in said
    assert not any(word in said for word in WORDS.split())


@pytest.mark.parametrize("row", plan_proof_reach.PERSON_ROWS)
def test_an_urgent_bug_with_a_criterion_on_a_persons_row_skips_nothing(row):
    found, kept = skips(description=criterion(row))
    assert found == {} and list(kept) == ["DRE-901"]
    said = bugs.reconcile.bug_skip_kept_line("DRE-901", *kept["DRE-901"])
    assert "lantern" not in said and "a criterion that waits on a person" in said


def test_an_urgent_bug_with_a_line_nobody_knows_is_said_without_its_words():
    _, kept = skips(description=f"Fix it.\n\n**Kept act:** {WORDS.replace(' ', '-')}\n")
    said = bugs.reconcile.bug_skip_kept_line("DRE-901", *kept["DRE-901"])
    assert "not a kept act" in said and "lantern" not in said


def test_an_urgent_bug_still_names_a_kept_act_by_its_id():
    for act in operator_rules.KEPT_ACTS:
        _, kept = skips(description=f"Fix it.\n\n**Kept act:** {act}\n")
        assert act in bugs.reconcile.bug_skip_kept_line("DRE-901", *kept["DRE-901"])


def test_an_ordinary_urgent_bug_keeps_its_skip():
    assert skips() == ({"DRE-901": "P0"}, {})


def test_an_urgent_bug_with_no_text_keeps_its_skip():
    """A bug is often filed with a title alone; there is no line to read."""
    assert skips(description="") == ({"DRE-901": "P0"}, {})
