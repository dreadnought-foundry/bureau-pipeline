"""The sweep's Dependabot-takeover cancel is a declared class of `Canceled` (DRE-9542).

`reconcile.settle_dependabot_takeovers` cancels a takeover card when the
Dependabot pull request it was filed for closed or merged before any agent
started it: the update already landed or was withdrawn, so the card is work
nobody needs. That is an eighth way into a terminal lane, and the lane
contract is the data the pipeline enforces (`standards/architecture.md`), so
the class is named there in the same pull request that writes it.

`reconcile.py` already sits in the lane's `who` list for the dependabot and
`nothing-to-change` classes, so `lane.writers_exist` cannot see a new class
arriving — these tests are what keeps it declared. They pin the sentence that
names the class, the lanes it cancels from — the CEO's own `Green Light`
queue and the broken-card `Triage` lane among them, each said out loud — and
the tuple in `scripts/dependabot_takeover.py` those sentences describe, so a
lane added to the tuple without the contract turns the build red.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

import dependabot_takeover  # noqa: E402
import lane_contract  # noqa: E402


ROOT = os.path.join(os.path.dirname(__file__), "..")
DOC = os.path.join(ROOT, "docs", "lane-contract.md")


def _text(kind: str) -> str:
    return lane_contract.lane("Canceled")["clauses"][kind]["text"]


def _eighth(kind: str) -> str:
    """The clause's sentence for this class, from its card number on."""
    text = _text(kind)
    assert "DRE-9542" in text, f"the Canceled {kind} clause does not name the takeover class"
    start = text.rindex(". ", 0, text.index("DRE-9542")) + 2
    return text[start:]


class TestTheEighthClassIsDeclared:
    def test_the_entrance_names_the_eighth_class(self):
        sentence = _eighth("entrance")
        assert sentence.lower().startswith("or, eighth")
        assert "takeover" in sentence
        assert "Dependabot pull request" in sentence
        assert "closed or merged" in sentence

    def test_the_writers_text_names_the_sweep_for_that_one_class(self):
        sentence = _eighth("writers")
        assert "reconcile.py" in sentence
        assert "eighth class" in sentence
        assert "before any agent started it" in sentence

    def test_it_is_the_pipelines_own_act_and_drops_no_work(self):
        for kind in ("entrance", "writers"):
            sentence = _eighth(kind)
            assert "no human decided" in sentence.lower(), kind
            assert "drops no work" in sentence, kind
            assert "reopening the card" in sentence, kind
        assert "pipeline's own act, narrowed to that one class" in _eighth("writers")

    def test_the_writer_is_the_sweep_and_the_who_list_is_unchanged(self):
        assert lane_contract.lane_writers("Canceled") == (
            "operator",
            "reconcile.py",
            "groomer.py",
            "plan.yml",
            "hygiene.py",
            "model-adoption.yml",
            "delegated-acts.yml",  # DRE-9959: the groomer's cancel under a mandate
            "infra_approval.py",  # DRE-10155: a held or superseded delete question
        )


class TestTheLanesItCancelsFromAreSaid:
    """The code's tuple and the contract's sentence are one list."""

    def test_the_tuple_is_the_one_the_contract_describes(self):
        assert dependabot_takeover.TAKEOVER_CANCEL_LANES == (
            "Intake", "Planning", "Green Light", "Triage", "Queued", "Backlog",
        ), "a lane added to TAKEOVER_CANCEL_LANES must be named in the Canceled clause first"

    def test_every_lane_is_named_in_the_writers_sentence(self):
        sentence = _eighth("writers")
        for lane in ("Intake", "Planning", "Green Light", "Triage", "Queued"):
            assert f"`{lane}`" in sentence, lane

    def test_green_light_is_said_to_cancel_without_the_ceos_answer(self):
        sentence = _eighth("writers")
        green = sentence[sentence.index("`Green Light`"):]
        assert "CEO" in green
        assert "unanswered" in green

    def test_triage_is_said_to_cancel_a_card_held_for_a_person(self):
        sentence = _eighth("writers")
        triage = sentence[sentence.index("`Triage`"):]
        assert "`needs-human`" in triage

    def test_a_started_card_is_said_never_to_be_canceled(self):
        sentence = _eighth("writers")
        assert "never" in sentence
        assert "open pull request" in sentence

    def test_the_conditional_write_is_said(self):
        assert "conditional on the card still being in the lane it was read in" in _eighth("writers")


class TestTheConformanceRunAndTheRender:
    def test_the_canceled_writers_clause_still_passes(self):
        report = lane_contract.check(vocabulary=lane_contract.pipeline_vocabulary())
        canceled = [f for f in report.findings if f.clause_id == "Canceled.writers"]
        assert [f.status for f in canceled] == ["pass"], canceled

    def test_the_committed_render_carries_the_eighth_class(self):
        with open(DOC, encoding="utf-8") as fh:
            rendered = fh.read()
        section = rendered.split("### Canceled")[1].split("\n### ")[0]
        assert "DRE-9542" in section
        assert "eighth" in section
