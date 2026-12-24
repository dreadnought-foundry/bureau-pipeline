"""The Delegated Acts run is a declared writer of four lanes (DRE-10087, epic DRE-9959).

The hourly Delegated Acts run (`.github/workflows/delegated-acts.yml`,
DRE-10080) carries three acts, each behind its own switch and each acting
only under a live mandate: the self-answer returns a reversible Green Light
question to `In Progress`, the mandate Intake exit moves a card to
`Planning`, and the groomer's mandate cancel writes `Canceled` and, on a
restore within 30 days, `Intake`.

`scripts/ready_lane_writers.py` names a module that is not a glossary key
by the workflow that runs it, so every write the three acts make is made as
the ONE key `delegated-acts.yml`. These tests pin that key, the four lanes
whose `who` names it and the clause text each of them carries, and that no
other lane names it. `Green Light` gains no writer — no act writes into it
— but its exit text names the self-answer as a way out.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

import lane_contract  # noqa: E402


ROOT = os.path.join(os.path.dirname(__file__), "..")
DOC = os.path.join(ROOT, "docs", "lane-contract.md")

#: The writer key, spelled once: the workflow that runs all three acts.
KEY = "delegated-acts.yml"
#: The four lanes the three acts write, and no others.
LANES = ("Planning", "Canceled", "Intake", "In Progress")


def _text(lane: str, kind: str) -> str:
    return lane_contract.lane(lane)["clauses"][kind]["text"]


class TestTheWriterIsInTheGlossary:
    def test_the_key_is_the_workflows_and_its_path_exists(self):
        entry = lane_contract.writers()[KEY]
        assert entry["path"] == ".github/workflows/delegated-acts.yml"
        assert os.path.exists(os.path.join(ROOT, entry["path"]))

    def test_its_what_names_the_hourly_run_and_its_three_acts(self):
        what = lane_contract.writers()[KEY]["what"]
        assert "hourly" in what and "Delegated Acts" in what
        for act in ("self-answer", "mandate Intake exit", "mandate cancel"):
            assert act in what, f"the glossary entry does not name {act!r}"

    def test_no_act_module_or_function_is_a_key(self):
        glossary = lane_contract.writers()
        for module in ("self_answer.py", "mandate_intake.py", "mandate_cancel.py"):
            assert module not in glossary, f"{module} would write as itself"
        assert "linear_ops.reopen_canceled" not in glossary
        dotted = [k for k in glossary
                  if "." in k and not k.endswith((".py", ".yml")) and k != "_readme"]
        assert dotted == [], f"a module.function key: {dotted}"


class TestExactlyFourLanesNameIt:
    def test_the_four_lanes_permit_it(self):
        for name in LANES:
            assert KEY in lane_contract.lane_writers(name), f"{name} does not permit {KEY}"

    def test_no_other_lane_names_it(self):
        others = [name for name in lane_contract.lane_names()
                  if name not in LANES and KEY in lane_contract.lane_writers(name)]
        assert others == [], f"{KEY} is a writer of {others}"

    def test_green_light_gains_no_writer(self):
        assert lane_contract.lane_writers("Green Light") == (
            "plan.yml", "agent-task.yml", "agent-fix.yml", "merge-gate.yml",
            "proof-task.yml", "reconcile.py", "operator", "console",
            "triage_repair.py", "release-train.yml", "medic.yml",
            # The shared infrastructure deploy's delete question (DRE-10150).
            "infra-deploy.yml",
        )


class TestEachLaneSaysWhatTheRunWrites:
    def test_every_writers_clause_names_the_key_its_mandate_and_its_switch(self):
        for name in LANES:
            text = _text(name, "writers")
            assert KEY in text, f"{name}'s writers text does not name {KEY}"
            assert "live mandate" in text, f"{name}'s writers text names no live mandate"
            assert "switch" in text, f"{name}'s writers text names no switch"

    def test_planning_names_the_mandate_intake_exit(self):
        text = _text("Planning", "writers")
        assert "mandate Intake exit" in text
        assert "no batch approval" in text

    def test_canceled_names_the_groomers_cancellation_restorable_for_30_days(self):
        text = _text("Canceled", "writers")
        assert "groomer" in text and "30 days" in text

    def test_intake_names_the_restore_and_the_ways_it_is_asked(self):
        text = _text("Intake", "writers")
        assert "restore" in text and "30 days" in text
        assert "console" in text and "restore_card" in text
        assert "only lane a restore writes" in text

    def test_in_progress_names_the_self_answer(self):
        text = _text("In Progress", "writers")
        assert "reversible" in text and "own recommendation" in text


class TestTheExitAndEntranceTexts:
    def test_intake_has_five_ways_out_the_fourth_under_a_live_mandate(self):
        text = _text("Intake", "exit")
        assert "exactly FOUR ways out" not in text
        assert "exactly FIVE ways out" in text
        # Cut at the fifth (DRE-11753), so its words cannot stand in for these.
        fourth = text[text.index("The fourth"):text.index("The fifth")]
        assert "mandate Intake exit" in fourth
        assert KEY in fourth and "live mandate" in fourth and "Planning" in fourth

    def test_canceled_is_terminal_with_one_exception_the_restore(self):
        text = _text("Canceled", "exit")
        assert text != "None. Terminal."
        assert "Terminal" in text
        for needle in (KEY, "linear_ops.reopen_canceled", "30 days",
                       "🗑 mandate-cancel:", "Intake", "DRE-1877"):
            assert needle in text, f"Canceled's exit does not name {needle!r}"
        assert "pipeline-authored" in text

    def test_intake_entrance_names_two_cards_that_are_not_new(self):
        text = _text("Intake", "entrance")
        assert "One card arrives here that is not new" not in text
        assert "Two cards arrive here that are not new" in text
        assert "DRE-9986" in text
        assert KEY in text and "30 days" in text and "Canceled" in text

    def test_green_light_exit_names_the_self_answer_beside_the_ceos_answer(self):
        text = _text("Green Light", "exit")
        assert text.startswith("The CEO answers")
        assert KEY in text and "self-answer" in text
        assert "reversible" in text and "live mandate" in text and "switch" in text
        assert "In Progress" in text


class TestTheDocumentIsRendered:
    def test_the_rendered_document_matches_the_contract(self):
        with open(DOC, encoding="utf-8") as fh:
            assert fh.read() == lane_contract.render_markdown()

    def test_the_document_carries_the_key(self):
        with open(DOC, encoding="utf-8") as fh:
            assert KEY in fh.read()
