"""A Helm ask leaves Intake for Planning: the fifth Intake exit (DRE-11753).

The owner's decision of 2026-12-21: "B: yes. A Helm ask goes straight to
planning." Helm's "New ask" box makes two writes under Helm's own Linear
identity: it creates the card in Intake, then moves that card to Planning.

A lane's `who` list is the permission. So these tests pin the glossary key,
the two lanes whose `who` names it, what their clauses say about it, and
that every other lane — read off the contract, never listed — refuses it.
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

import lane_contract  # noqa: E402


DOC = os.path.join(os.path.dirname(__file__), "..", "docs", "lane-contract.md")

KEY = "helm"
#: The lane the box creates a card in, and the lane it moves that card to.
LANES = ("Intake", "Planning")
#: Read off the contract, so a lane added later is covered.
OTHER_LANES = [name for name in lane_contract.lane_names() if name not in LANES]


def _text(lane: str, kind: str) -> str:
    return lane_contract.lane(lane)["clauses"][kind]["text"]


def _sentences_naming_helm(text: str) -> str:
    return " ".join(s for s in text.split(". ") if "Helm" in s or f"`{KEY}`" in s)


class TestTheWriterIsInTheGlossary:
    def test_the_entry_has_the_console_entrys_shape(self):
        entry = lane_contract.writers()[KEY]
        assert set(entry) == set(lane_contract.writers()["console"])
        assert entry["path"] is None
        assert "helm repository" in entry["note"]

    def test_its_what_names_the_box_and_the_identity(self):
        what = lane_contract.writers()[KEY]["what"]
        assert '"New ask"' in what and "Helm's own Linear identity" in what


class TestOnlyIntakeAndPlanningAdmitIt:
    @pytest.mark.parametrize("name", LANES)
    def test_the_two_lanes_permit_it(self, name):
        assert KEY in lane_contract.lane_writers(name)

    def test_there_are_other_lanes_to_refuse_it(self):
        assert {"Green Light", "Queued", "In Progress", "Done"} <= set(OTHER_LANES)

    @pytest.mark.parametrize("name", OTHER_LANES)
    def test_every_other_lane_refuses_it(self, name):
        assert KEY not in lane_contract.lane_writers(name)


class TestTheIntakeClauses:
    def test_the_exit_is_the_fifth_of_five(self):
        text = _text("Intake", "exit")
        assert "exactly FIVE ways out" in text
        assert "exactly FOUR ways out" not in text
        fifth = text[text.index("The fifth is"):text.index("AGE IS NOT AN EXIT")]
        assert f"`{KEY}`" in fifth and '"New ask"' in fifth
        assert "signed in" in fifth and "no batch approval" in fifth
        assert "Planning is the only lane" in fifth

    def test_the_four_older_exits_are_still_there(self):
        text = _text("Intake", "exit")
        for needle in ("groomer.py drain", "the way out is adoption",
                       "The third is the Urgent fast path",
                       "The fourth is the mandate Intake exit"):
            assert needle in text, f"Intake's exit lost {needle!r}"

    def test_the_entrance_admits_a_card_from_the_box(self):
        said = _sentences_naming_helm(_text("Intake", "entrance"))
        assert f"`{KEY}`" in said and '"New ask"' in said

    def test_the_writers_text_admits_it_only_to_create_a_card(self):
        text = _text("Intake", "writers")
        said = _sentences_naming_helm(text)
        assert f"`{KEY}`" in said and '"New ask"' in said
        assert "only to create a card" in said

    def test_the_writers_text_no_longer_says_one_writer_moves_a_card_on(self):
        assert "ONE of them also moves a card onward" not in _text("Intake", "writers")


class TestThePlanningClauses:
    @pytest.mark.parametrize("kind", ["entrance", "writers"])
    def test_each_clause_admits_it_for_the_fifth_exit_only(self, kind):
        said = _sentences_naming_helm(_text("Planning", kind))
        assert f"`{KEY}`" in said and '"New ask"' in said
        assert "fifth Intake exit" in said and "only" in said


class TestTheDocumentIsRendered:
    def test_the_rendered_document_matches_and_carries_the_key(self):
        with open(DOC, encoding="utf-8") as fh:
            doc = fh.read()
        assert doc == lane_contract.render_markdown()
        assert f"| `{KEY}` |" in doc
