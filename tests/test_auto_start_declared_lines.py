"""RED-first: the automatic start reads a plan's declared lines the way the
plan check does.

`auto_start.decide` answers `ceo` on condition 4 when the plan names a step
for the owner, in any of the places `plan_ceo_steps`, `plan_held_repo` and
`plan_machine_steps` read one. Nothing here is a real plan.

Run: python3 -m pytest tests/test_auto_start_declared_lines.py -v
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "tests")]

import auto_start  # noqa: E402
import operator_rules  # noqa: E402
import plan_ceo_steps  # noqa: E402
import plan_held_repo  # noqa: E402
import plan_machine_steps  # noqa: E402
import test_auto_start as world  # noqa: E402

ROWS = "```machine-steps\n[]\n```"


def decide(second=None, **overrides):
    children = (world._child(1), world._child(2, **(second or {})))
    return auto_start.decide(world._inputs(**{"children": children, **overrides}))


def asks(decision, *words):
    assert (decision.answer, decision.condition, decision.name) == ("ceo", 4, "no-kept-act")
    for word in words:
        assert word in decision.reason
    assert "\n" not in decision.reason


# --- the declared lines ------------------------------------------------------

@pytest.mark.parametrize("line", [
    f"{plan_ceo_steps.SIGN_IN} the store's console",
    f"{plan_ceo_steps.PRODUCTION} sends the first notice",
    f"- {plan_ceo_steps.PRODUCTION} sends the first notice",
    f"> {plan_ceo_steps.SIGN_IN} the store's console",
    "**Acts on production**: sends the first notice",
    "Acts on production: sends the first notice",
    "* [ ] **CEO Sign-In:** the store's console",
    "1. **CEO sign-in:** the store's console",
    "**Acts on production:**",
])
def test_a_declared_line_stays_with_the_owner(line):
    asks(decide({"description": f"Do it.\n\n{line}\n"}), "DRE-602")
    asks(decide(description=f"The plan.\n\n{line}\n"), world.EPIC)


def test_a_declared_line_in_a_fence_that_never_closes_still_counts():
    body = f"```\nan example\n\n{plan_ceo_steps.PRODUCTION} sends the first notice\n"
    assert plan_ceo_steps.declared(body) == {}
    asks(decide({"description": body}), "DRE-602")


def test_no_mandate_can_list_a_declared_line_away():
    mandate = world._mandate(kept_acts=operator_rules.KEPT_ACTS)
    asks(decide({"description": f"{plan_ceo_steps.SIGN_IN} the store's console"},
                mandate=mandate, split=world._split(mandate)), "DRE-602")


def test_a_kept_act_line_the_plan_check_cannot_read_stays_with_the_owner():
    asks(decide({"description": "**Kept act**: `github-secrets`"}), "DRE-602")
    asks(decide({"description": "**Kept act:**"}), "DRE-602")


def test_a_second_kept_act_line_is_read_too():
    mandate = world._mandate(kept_acts=("github-secrets",))
    body = "**Kept act:** github-secrets\n\n**Kept act:** aws-access\n"
    asks(decide({"description": body}, mandate=mandate,
                split=world._split(mandate)), "DRE-602", "aws-access")


# --- the plan's own paragraphs -----------------------------------------------

@pytest.mark.parametrize("opener", [
    plan_held_repo.OPENER, f"**{plan_held_repo.OPENER}**", f"- {plan_held_repo.OPENER}",
    f"### {plan_held_repo.OPENER}", "Steps that need the CEO:", "step that needs the ceo -",
])
def test_a_paragraph_naming_a_step_stays_with_the_owner(opener):
    text = f"The plan.\n\n{opener} DRE-602 — choose the name.\n"
    asks(decide(description=text), world.EPIC)
    asks(decide({"description": text}), "DRE-602")
    note = world._node(text, "2026-12-08T08:30:00.000Z")
    asks(decide(comments=world._records([*world._passed_nodes(), note])), world.EPIC)


def test_the_plan_checks_own_notes_are_no_paragraph():
    note = world._node(
        f'{plan_ceo_steps.NOTE_PREFIX} none — no open child is an operator card\n'
        f'- ceo-step: DRE-9 — no "{plan_held_repo.OPENER}" paragraph names DRE-9\n',
        "2026-12-08T08:30:00.000Z")
    decision = decide(comments=world._records([*world._passed_nodes(), note]))
    assert decision.answer == "start"


# --- a card for a person -----------------------------------------------------

@pytest.mark.parametrize("labels", [
    ("repo:bureau-pipeline", "operator-step"),
    ("repo:bureau-pipeline", "needs-human", "no-code"),
    ("repo:bureau-pipeline", "Operator-Step"),
    ("repo:bureau-pipeline", "agent:ops", "no-code"),
])
def test_a_card_for_a_person_stays_with_the_owner(labels):
    asks(decide({"labels": labels}), "DRE-602")


def test_a_proof_waiting_for_the_owners_press_stays_with_the_owner():
    body = ("## Acceptance criteria\n\n"
            "- [ ] needs the CEO's press: the price is chosen on the page\n")
    asks(decide({"title": "PROOF: it works", "description": body,
                 "labels": ("repo:bureau-pipeline", "agent:ops", "no-code")}), "DRE-602")


def test_an_ordinary_proof_starts():
    body = "## Acceptance criteria\n\n- [ ] The page shows the new word.\n"
    decision = decide({"title": "PROOF: it works", "description": body,
                       "labels": ("repo:bureau-pipeline", "agent:ops", "no-code")})
    assert decision.answer == "start"


# --- a step that runs by itself after the merge --------------------------------

def test_rows_that_run_after_the_merge_stay_with_the_owner():
    assert plan_machine_steps.blocks(ROWS)
    asks(decide({"description": f"Do it.\n\n{ROWS}\n"}), "DRE-602")


def test_rows_inside_another_fence_stay_with_the_owner():
    body = f"````\n{ROWS}\n"
    assert plan_machine_steps.blocks(body) == [] and plan_machine_steps.swallowed(body)
    asks(decide({"description": body}), "DRE-602")


# --- what can't be read -------------------------------------------------------

@pytest.mark.parametrize("body", ["", "   \n", None])
def test_a_card_with_no_text_stays_with_the_owner(body):
    asks(decide({"description": body}), "DRE-602")


# --- every route, and what stays as it is ---------------------------------------

def test_a_confirmed_bug_that_skips_the_limits_is_asked_the_same():
    asks(decide({"description": f"{plan_ceo_steps.PRODUCTION} sends a notice"},
                bug_level="P0"), "DRE-602")
    assert decide(bug_level="P0").answer == "start"


@pytest.mark.parametrize("state", auto_start.NOT_COUNTED)
def test_a_dropped_card_is_not_asked(state):
    assert decide({"description": f"{plan_ceo_steps.SIGN_IN} a console",
                   "state": state}).answer == "start"


@pytest.mark.parametrize("text", [
    "Ordinary work.",
    "The page says who signs in, and the kept actions stay in the list.",
    "The report names each step that needs the team.",
    "```python\nprint('ordinary')\n```",
])
def test_ordinary_words_start(text):
    assert decide({"description": text}).answer == "start"


# --- every spelling, and every place a step can be named -------------------------

LABELS = [label.strip("*").rstrip(":") for label in plan_ceo_steps.DECLARED]


@pytest.mark.parametrize("label", LABELS)
@pytest.mark.parametrize("shape", [
    "**{}:** the thing", "**{}** — the thing", "**{}** the thing", "{} - the thing",
    "• {}: the thing", "a) {}: the thing", "| 1 | {} | the thing |",
    "| **{}:** the thing |", "Then, once it is in, **{}:** the thing.",
    "Then, once it is in, {}: the thing.", "## {}", "__{}__: the thing",
])
def test_every_declared_line_is_read_in_every_shape(label, shape):
    """Walks `plan_ceo_steps.DECLARED`, so a line added there is read here."""
    line = shape.format(label)
    asks(decide({"description": f"Do it.\n\n{line}\n"}), "DRE-602")
    asks(decide(description=f"The plan.\n\n{line}\n"), world.EPIC)


def test_a_line_added_to_the_plan_check_is_read_here(monkeypatch):
    monkeypatch.setattr(plan_ceo_steps, "DECLARED",
                        (*plan_ceo_steps.DECLARED, "**Fourth kind:**"))
    asks(decide({"description": "**Fourth kind:** the thing"}), "DRE-602")


@pytest.mark.parametrize("spelled", [
    "CEO sign in", "CEO signin", "CEO sign\u2011in", "CEO sign\u2010in", "CEO sign\u2013in",
    "CEO\u00a0sign-in", "CEO's sign-in", "ceo  sign-in", "CEO sign\u00ad-in",
])
def test_every_spelling_of_the_sign_in_is_read(spelled):
    asks(decide({"description": f"**{spelled}:** the thing"}), "DRE-602")


@pytest.mark.parametrize("title", [
    *LABELS, *(f"{label}: the thing" for label in LABELS),
    plan_held_repo.OPENER + " the thing", "bureau-pipeline: a step that needs the CEO",
])
def test_a_title_naming_a_step_stays_with_the_owner(title):
    asks(decide({"title": title}), "DRE-602")
    asks(decide(title=title), world.EPIC)


@pytest.mark.parametrize("text", [
    "| 1 | " + plan_held_repo.OPENER + " the thing |", "• " + plan_held_repo.OPENER + " it",
    "a) " + plan_held_repo.OPENER + " it", "And one **step that needs the CEO** is left.",
    "One more. Step that needs the CEO: the thing.",
])
def test_a_step_named_inside_a_line_stays_with_the_owner(text):
    asks(decide(description=text), world.EPIC)


@pytest.mark.parametrize("body", ["", "  \n", None])
def test_a_plan_with_no_text_stays_with_the_owner(body):
    asks(decide(description=body), world.EPIC)


def test_the_plan_checks_finding_about_a_person_card_is_no_declared_line():
    """The finding spells out all three lines as examples; the card it was
    about is read by itself."""
    card = {"identifier": "DRE-9", "title": "Do it by hand", "state": "Queued",
            "labels": ["needs-human", "no-code"]}
    for body in ("Ordinary.", "**Kept act:** not-an-act"):
        found = plan_ceo_steps.person_findings([card], [{"identifier": "DRE-9", "body": body}])
        assert len(found) == 1 and "**Kept act:**" in found[0]
        note = world._node(f"Sent back.\n\n- {found[0]}\n", "2026-12-08T08:30:00.000Z")
        assert decide(comments=world._records([*world._passed_nodes(), note])).answer == "start"
        more = world._node(f"- {found[0]} {plan_ceo_steps.SIGN_IN} the thing",
                           "2026-12-08T08:30:00.000Z")
        asks(decide(comments=world._records([*world._passed_nodes(), more])), world.EPIC)


# --- the reason names the card and the kind, never the words -----------------------

WORDS = "blue lantern"


@pytest.mark.parametrize("second", [
    *({"description": f"{label} {WORDS}"} for label in plan_ceo_steps.DECLARED),
    {"description": f"{plan_held_repo.OPENER} {WORDS}"},
    {"title": f"CEO sign-in: {WORDS}"},
    {"title": WORDS, "labels": ("repo:bureau-pipeline", "operator-step")},
    {"title": "PROOF: it works", "labels": ("repo:bureau-pipeline", "agent:ops", "no-code"),
     "description": f"## Acceptance criteria\n\n- [ ] needs the CEO's press: {WORDS}\n"},
    {"description": f"Set up branch protection on main for {WORDS}."},
    {"description": f"**Kept act:** aws-access {WORDS}"},
])
def test_the_reason_never_repeats_the_cards_words(second):
    decision = decide(second)
    asks(decision, "DRE-602")
    assert WORDS not in decision.reason and "“" not in decision.reason


def test_the_reason_never_repeats_the_plans_words():
    text = f"{plan_held_repo.OPENER} {WORDS}"
    note = world._node(text, "2026-12-08T08:30:00.000Z")
    for decision in (decide(description=text), decide(title=text),
                     decide(comments=world._records([*world._passed_nodes(), note]))):
        asks(decision, world.EPIC)
        assert WORDS not in decision.reason and "“" not in decision.reason


def test_a_long_row_of_symbols_is_read_quickly():
    text = "\n".join(("|" * 20000, "- " * 20000, "*" * 20000, "a kept " * 5000))
    began = time.monotonic()
    assert decide({"description": text}).answer == "start"
    assert time.monotonic() - began < 5
