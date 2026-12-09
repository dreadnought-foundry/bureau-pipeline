"""RED-first tests: the planning shape vocabulary — one-off, epic, roll-up — as
data (DRE-2843).

Planning treats every card the same today: it owes a full plan artifact and it
stops for a green light. There is no way to say "this one is a one-liner" or
"this one is a whole roll-up", because the vocabulary does not exist anywhere a
machine can read. `config/planning-shapes.json` is that vocabulary, and it is
built to the shape of `config/routing-verdicts.json` rather than to a second
one invented here.

WHAT THIS PINS, one section per acceptance criterion:

  1. The file declares EXACTLY THREE shapes, each with meaning, destination,
     actor, promotability and marks.
  2. Every destination is a lane in `config/lane-contract.json`, and every
     actor is a permitted writer OF THAT LANE — asserted here, not by
     inspection. OPERATOR and WORKBENCH shipped without that binding and sent
     cards to a turn that never came (DRE-2735); PARKED named an actor its own
     destination lane forbids (DRE-2824). Both were config, both were caught by
     a check like this one.
  3. A reader returns the single shape stamped on a card.
  4. A card carrying TWO shapes is refused, with the reason naming BOTH.
  5. A card carrying NONE is distinguishable from a card carrying an
     UNRECOGNISED one — different faults, different messages, different tags.
  6. The file carries its own `_readme` explaining why shape and size are
     separate axes, and the axis split is enforced mechanically, not hoped for:
     `size:XS`…`size:XL` mean EFFORT, and a `size:L` one-off is legitimate.

Run: cd bureau-pipeline && python3 -m pytest tests/test_planning_shape.py -v
"""
from __future__ import annotations

import inspect
import json
import os
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")
os.environ.setdefault("REPO_SLUG", "bureau-pipeline")
os.environ.setdefault("GH_TOKEN", "x")

import lane_contract  # noqa: E402
import linear_ops  # noqa: E402
import planning_shape  # noqa: E402
import reconcile  # noqa: E402

CONFIG = ROOT / "config" / "planning-shapes.json"

# The three shapes, written out ONCE here as the thing the module is compared
# against. Every other list in the pipeline is derived from the config file.
THE_THREE = ("one-off", "epic", "roll-up")


def _mutated() -> dict:
    """A private copy of the shipped vocabulary, for the mutation tests."""
    return json.loads(CONFIG.read_text(encoding="utf-8"))


def _entry(doc: dict, name: str) -> dict:
    return next(e for e in doc["shapes"] if e["name"] == name)


# ===========================================================================
# 1: exactly three shapes, each with the five things a shape owes
# ===========================================================================
class TestTheThreeShapes:
    def test_the_config_is_json_the_stdlib_can_read(self):
        # JSON, not YAML, for the same reason the lane contract and the routing
        # vocabulary are: these readers run on a product repo's agent job, where
        # there is no pip install and PyYAML is not guaranteed.
        with open(CONFIG, encoding="utf-8") as fh:
            doc = json.load(fh)
        assert doc["shapes"], "the vocabulary declares no shapes"

    def test_exactly_the_three_shapes_exist(self):
        assert planning_shape.shapes() == THE_THREE

    @pytest.mark.parametrize("name", THE_THREE)
    def test_every_shape_states_all_five_things(self, name):
        """Meaning, destination, actor, promotability, marks. A shape missing
        one of them is a word, not a route."""
        assert planning_shape.means(name).strip(), f"{name} means nothing"
        assert planning_shape.destination(name), f"{name} goes nowhere"
        assert planning_shape.actor(name), f"{name} names nobody to act"
        assert isinstance(planning_shape.is_promotable(name), bool)
        assert isinstance(planning_shape.marks(name), tuple)

    def test_an_unknown_shape_is_raised_not_defaulted(self):
        """Defaulting an unknown shape to promotable dispatches work nobody
        classified; defaulting it to not-promotable freezes a card with nothing
        saying why."""
        with pytest.raises(planning_shape.UnknownShape):
            planning_shape.destination("saga")


# ===========================================================================
# 2: every destination is a lane, every actor a permitted writer OF THAT LANE
# ===========================================================================
class TestBoundToTheLaneContract:
    def test_every_destination_is_a_lane_the_contract_carries(self):
        live = set(lane_contract.lane_names(status="live"))
        for name in planning_shape.shapes():
            assert planning_shape.destination(name) in live, (
                f"{name} routes to {planning_shape.destination(name)!r}, which "
                "is not a lane in config/lane-contract.json"
            )

    def test_every_actor_is_a_writer_the_contract_defines(self):
        known = set(lane_contract.writers())
        for name in planning_shape.shapes():
            assert planning_shape.actor(name) in known, (
                f"{name}'s actor {planning_shape.actor(name)!r} is not in the "
                "lane contract's writer glossary"
            )

    @pytest.mark.parametrize("name", THE_THREE)
    def test_every_actor_is_a_permitted_writer_of_its_own_destination(self, name):
        """The STRONG half, and the one DRE-2824 was written from: being in the
        glossary somewhere is not being allowed to write the lane this shape
        sends the card to."""
        permitted = set(lane_contract.lane_writers(planning_shape.destination(name)))
        assert planning_shape.actor(name) in permitted, (
            f"{name} goes to {planning_shape.destination(name)!r}, whose "
            f"permitted writers are {sorted(permitted)} — its actor "
            f"{planning_shape.actor(name)!r} is not among them"
        )

    def test_a_destination_that_is_not_a_lane_is_a_config_problem(self):
        doc = _mutated()
        _entry(doc, "one-off")["destination"] = "Somewhere"
        problems = planning_shape.config_problems(doc)
        assert any("one-off" in p and "Somewhere" in p for p in problems), problems

    def test_an_actor_the_destination_forbids_is_a_config_problem(self):
        """The mutation that matters: `operator` is a real writer and is not a
        `Queued` writer, so a one-off landed in Queued "for the operator"
        names somebody who may not legally write the lane."""
        doc = _mutated()
        _entry(doc, "one-off")["actor"] = "operator"
        problems = planning_shape.config_problems(doc)
        assert any(
            "one-off" in p and "operator" in p and "Queued" in p for p in problems
        ), f"a forbidden actor passed the check: {problems}"

    def test_a_one_off_lands_where_the_planning_exit_lands(self):
        """DRE-6742 moved the planning exit to Queued, and the one-off's
        destination with it, so the shape that leaves carrying its verdict
        waits in the lane every converted writer writes."""
        assert planning_shape.destination("one-off") == "Queued"
        assert planning_shape.destination("one-off") == lane_contract.QUEUE_LANE

    def test_the_one_off_says_where_it_lands(self):
        why = _entry(planning_shape.load(), "one-off")["why"]
        assert "It lands in Queued" in why
        assert "Backlog" not in why

    def test_an_actor_outside_the_glossary_is_a_config_problem(self):
        doc = _mutated()
        _entry(doc, "epic")["actor"] = "the-ceo"
        problems = planning_shape.config_problems(doc)
        assert any("epic" in p and "the-ceo" in p for p in problems), problems

    def test_a_shape_missing_a_field_is_a_config_problem(self):
        for key in ("means", "destination", "actor", "why"):
            doc = _mutated()
            _entry(doc, "roll-up")[key] = "  "
            assert any(
                "roll-up" in p and key in p for p in planning_shape.config_problems(doc)
            ), f"an empty {key!r} passed the check"

    def test_a_shape_that_does_not_say_whether_it_promotes_is_a_config_problem(self):
        doc = _mutated()
        _entry(doc, "epic").pop("promotable", None)
        assert any(
            "epic" in p and "promot" in p for p in planning_shape.config_problems(doc)
        )

    def test_a_duplicate_shape_name_is_a_config_problem(self):
        doc = _mutated()
        doc["shapes"].append(dict(_entry(doc, "epic")))
        assert any("twice" in p for p in planning_shape.config_problems(doc))

    def test_the_shipped_vocabulary_has_no_problems_at_all(self):
        assert planning_shape.config_problems() == []


# ===========================================================================
# 1 (cont.): promotability and marks are the existing signals, not new ones
# ===========================================================================
class TestPromotabilityAndMarks:
    def test_the_one_off_is_the_only_shape_the_sweep_may_promote(self):
        promotable = [n for n in planning_shape.shapes() if planning_shape.is_promotable(n)]
        assert promotable == ["one-off"], (
            "an epic and a roll-up are moved by the people who approve them; the "
            "sweep promotes neither"
        )

    def test_more_than_one_promotable_shape_is_a_config_problem(self):
        doc = _mutated()
        _entry(doc, "epic")["promotable"] = True
        assert any("promot" in p for p in planning_shape.config_problems(doc))

    @pytest.mark.parametrize("name", ["epic", "roll-up"])
    def test_the_planned_shapes_carry_the_planner_ownership_mark(self, name):
        """`agent:planner` is the existing signal that a card is a container the
        planner OWNS — reuse it rather than invent a second one, exactly as
        WORKBENCH reuses `hand-built` (DRE-2724).

        Ownership is all it says. It is deliberately NOT what stops the sweep
        (DRE-3044): the relay requires the label before it will dispatch the
        planner at all, so every card off the front door wears it, and reading
        it as "not promotable" made every one-off un-promotable."""
        assert "agent:planner" in planning_shape.marks(name)

    def test_the_shape_this_rests_on_really_stops_the_sweep(self):
        """What "promotable: false" rests on is the STAMP, and the claim is only
        true while the sweep honours it. `promote_ready` asks the one epic
        helper — `mid_epic.is_epic()`, which reads the shape first — so if that
        read goes away, marking an epic stops meaning "not promotable" and this
        vocabulary is lying."""
        source = inspect.getsource(reconcile.card_is_epic)
        assert "mid_epic.is_epic" in source, (
            "the sweep no longer asks the one epic helper — the epic and roll-up "
            "shapes no longer mean what this file says they mean"
        )
        assert "card_is_epic" in inspect.getsource(reconcile.promote_ready), (
            "promote_ready no longer consults the epic helper at all"
        )

    def test_a_one_off_carries_no_marks(self):
        assert planning_shape.marks("one-off") == ()


# ===========================================================================
# 6: shape is not size — a `size:L` one-off is legitimate
# ===========================================================================
class TestShapeIsNotSize:
    def test_the_file_explains_the_two_axes_in_its_own_readme(self):
        """AC6. The next reader must not merge them, and the place they will
        look is the file itself."""
        readme = "\n".join(planning_shape.load()["_readme"]).lower()
        assert "size" in readme and "effort" in readme
        assert "shape" in readme
        assert "size:" in readme, "the readme must name the label prefix it is not"

    @pytest.mark.parametrize("name", THE_THREE)
    def test_no_shape_is_named_with_the_size_prefix(self, name):
        assert not name.startswith("size")
        assert name == name.lower()

    def test_a_shape_named_with_the_size_prefix_is_a_config_problem(self):
        """Mechanical, so the merge cannot happen quietly later: `size:` is
        taken, it means effort, and putting two questions behind one word is
        the naming failure the Plan/Entitlement rule exists to prevent
        (DRE-1494)."""
        doc = _mutated()
        _entry(doc, "roll-up")["name"] = "size:XL"
        assert any("size" in p for p in planning_shape.config_problems(doc))

    def test_a_shape_that_applies_a_size_label_is_a_config_problem(self):
        """The other half of the same axis: a shape stamp must never write
        effort onto a card."""
        doc = _mutated()
        _entry(doc, "epic")["marks"].append("size:XL")
        assert any("size" in p for p in planning_shape.config_problems(doc))

    def test_a_size_label_on_the_card_does_not_disturb_the_shape_read(self):
        """A `size:L` one-off is legitimate — the two axes are read from
        different places and neither shadows the other."""
        body = planning_shape.shape_comment("one-off", "one card, one PR")
        assert planning_shape.shape_on([body, "size:L", "🏷️ size:XL applied"]) == "one-off"


# ===========================================================================
# 3: a reader returns the single shape stamped on a card
# ===========================================================================
class TestExactlyOneShape:
    def test_a_shape_comment_is_machine_readable(self):
        body = planning_shape.shape_comment("one-off", "one card, one PR")
        assert planning_shape.shape_on([body]) == "one-off"

    @pytest.mark.parametrize("name", THE_THREE)
    def test_every_shape_round_trips_through_a_comment(self, name):
        body = planning_shape.shape_comment(name, "because")
        assert planning_shape.shape_on([body]) == name

    def test_a_shape_comment_states_the_destination_and_the_actor(self):
        body = planning_shape.shape_comment("epic", "it is a set of cards")
        assert planning_shape.destination("epic") in body
        assert planning_shape.actor("epic") in body

    def test_a_shape_comment_requires_a_reason(self):
        with pytest.raises(planning_shape.ShapeError):
            planning_shape.shape_comment("roll-up", "   ")

    def test_a_card_with_no_shape_reads_as_none(self):
        assert planning_shape.shape_on(["🤖 dispatched", "looks like an epic to me"]) is None

    def test_the_marker_must_OPEN_the_comment_not_merely_appear_in_it(self):
        """The adversarial case, and the one that bites: this module's own fault
        notices NAME the shape they are complaining about. A reader that matched
        anywhere in the body would read a complaint back as the stamp."""
        chatty = (
            "🚨 planning-two-shapes: this card carries planning-shape: epic and "
            "planning-shape: roll-up, so nothing is reading a shape off it."
        )
        assert planning_shape.shape_on([chatty]) is None

    def test_the_same_shape_twice_is_still_one_shape(self):
        body = planning_shape.shape_comment("roll-up", "split into child epics")
        assert planning_shape.shape_on([body, body]) == "roll-up"

    def test_a_stamp_written_in_mixed_case_still_reads(self):
        """Tolerant on read, strict on write — a human retyping the marker in
        Linear must not silently produce a card with no shape."""
        assert planning_shape.shape_on(["🧩 planning-shape: **One-Off** — a one-liner"]) == "one-off"


# ===========================================================================
# 4: a card carrying two shapes is refused, and the reason names both
# ===========================================================================
class TestTwoShapesAreRefused:
    def _two(self):
        return [
            planning_shape.shape_comment("one-off", "one card, one PR"),
            planning_shape.shape_comment("roll-up", "split into child epics"),
        ]

    def test_two_shapes_are_a_conflict_not_a_pick(self):
        with pytest.raises(planning_shape.ConflictingShapes):
            planning_shape.shape_on(self._two())

    def test_the_conflict_names_both_shapes(self):
        with pytest.raises(planning_shape.ConflictingShapes) as caught:
            planning_shape.shape_on(self._two())
        message = str(caught.value)
        assert "one-off" in message and "roll-up" in message

    def test_the_fault_notice_names_both_shapes(self):
        fault = planning_shape.fault("DRE-1", self._two())
        assert fault is not None
        assert "one-off" in fault and "roll-up" in fault

    def test_the_write_path_refuses_a_second_conflicting_shape(self):
        existing = [planning_shape.shape_comment("one-off", "one card, one PR")]
        problem = planning_shape.stamp_refusal("epic", existing)
        assert problem is not None and "one-off" in problem

    def test_the_write_path_refuses_a_duplicate_stamp(self):
        existing = [planning_shape.shape_comment("epic", "it is a set of cards")]
        assert planning_shape.stamp_refusal("epic", existing) is not None

    def test_the_write_path_is_clean_on_a_fresh_card(self):
        assert planning_shape.stamp_refusal("epic", []) is None

    def test_the_write_path_refuses_a_shape_the_vocabulary_does_not_carry(self):
        with pytest.raises(planning_shape.UnknownShape):
            planning_shape.stamp_refusal("saga", [])


# ===========================================================================
# 5: none and unrecognised are different faults with different messages
# ===========================================================================
SAGA = "🧩 planning-shape: **saga** — several epics that share a database"


class TestNoneIsNotUnrecognised:
    def test_a_card_with_no_shape_reads_none_and_a_card_with_a_bad_one_raises(self):
        assert planning_shape.shape_on([]) is None
        with pytest.raises(planning_shape.UnknownShape):
            planning_shape.shape_on([SAGA])

    def test_the_unrecognised_name_is_reported_back(self):
        assert planning_shape.unrecognised_on([SAGA]) == ("saga",)
        assert planning_shape.unrecognised_on([]) == ()

    def test_the_two_faults_carry_different_tags(self):
        none = planning_shape.fault("DRE-1", [])
        unknown = planning_shape.fault("DRE-1", [SAGA])
        assert planning_shape.fault_tag(none) == planning_shape.NO_SHAPE_TAG
        assert planning_shape.fault_tag(unknown) == planning_shape.UNKNOWN_SHAPE_TAG
        assert planning_shape.NO_SHAPE_TAG != planning_shape.UNKNOWN_SHAPE_TAG

    def test_the_two_faults_say_different_things(self):
        none = planning_shape.fault("DRE-1", [])
        unknown = planning_shape.fault("DRE-1", [SAGA])
        assert none != unknown
        assert "saga" not in none, "a card with no shape must not be told about a word"
        assert "saga" in unknown, "the unrecognised word is the whole point of the message"

    def test_the_unrecognised_fault_names_the_shapes_that_do_exist(self):
        unknown = planning_shape.fault("DRE-1", [SAGA])
        for name in THE_THREE:
            assert name in unknown

    def test_the_no_shape_fault_says_how_to_stamp_one(self):
        none = planning_shape.fault("DRE-1", [])
        assert "DRE-1" in none
        assert "planning_shape.py" in none, "the fix belongs in the message"

    def test_a_conflict_is_a_third_fault_with_a_third_tag(self):
        both = [
            planning_shape.shape_comment("epic", "a set of cards"),
            planning_shape.shape_comment("roll-up", "split into child epics"),
        ]
        conflict = planning_shape.fault("DRE-1", both)
        assert planning_shape.fault_tag(conflict) == planning_shape.TWO_SHAPES_TAG
        assert planning_shape.TWO_SHAPES_TAG not in (
            planning_shape.NO_SHAPE_TAG,
            planning_shape.UNKNOWN_SHAPE_TAG,
        )

    def test_a_well_shaped_card_has_no_fault_at_all(self):
        body = planning_shape.shape_comment("one-off", "one card, one PR")
        assert planning_shape.fault("DRE-1", [body]) is None

    def test_a_fault_tag_is_read_off_the_notice_not_guessed(self):
        assert planning_shape.fault_tag("🤖 something else entirely") is None
        assert planning_shape.fault_tag(None) is None

    def test_an_unrecognised_shape_alongside_a_real_one_is_still_read(self):
        """The recognised stamp is the decision; an unknown word next to it is
        noise, and the fault says so rather than losing the real shape."""
        body = planning_shape.shape_comment("one-off", "one card, one PR")
        assert planning_shape.shape_on([body, SAGA]) == "one-off"
        fault = planning_shape.fault("DRE-1", [body, SAGA])
        assert fault is not None and "saga" in fault


# ===========================================================================
# The vocabulary is written down where the next reader will look
# ===========================================================================
class TestTheVocabularyIsWrittenDown:
    def test_the_config_readme_names_the_new_data_file(self):
        text = (ROOT / "config" / "README.md").read_text(encoding="utf-8")
        assert "planning-shapes.json" in text

    def test_a_fourth_shape_would_be_a_data_edit_and_nothing_else(self):
        """The vocabulary is the config file, not a list in the module. A
        reader that named its own members would be a second vocabulary, and the
        two would drift the first time one was edited."""
        doc = _mutated()
        doc["shapes"].append({
            "name": "spike",
            "means": "a timeboxed investigation that produces a finding, not a PR.",
            "destination": "Planning",
            "actor": "plan.yml",
            "promotable": False,
            "marks": ["agent:planner"],
            "why": "a fixture — proof the reader reads the file rather than itself.",
        })
        assert planning_shape.shapes(doc) == THE_THREE + ("spike",)
        assert planning_shape.config_problems(doc) == []
        assert planning_shape.destination("spike", doc) == "Planning"

    def test_a_document_passed_in_is_the_document_read(self):
        """`None` means "read the shipped file", and nothing else does. A doc
        that is merely EMPTY was still passed in deliberately — silently
        answering from the real config instead would answer a question nobody
        asked, which is the guessing this module exists to refuse."""
        with pytest.raises(planning_shape.ShapeError):
            planning_shape.shapes({})


# ===========================================================================
# The CLI — the half a caller actually runs, and where the shape gets lost
# ===========================================================================
class _Card:
    """One card's comments, with the CLI's writes recorded rather than posted.

    `_cmd_read`/`_cmd_stamp` import `linear_ops` inside the function body, so
    patching the module object is what reaches them.
    """

    def __init__(self, comments):
        self.comments = list(comments)
        self.posted: list[tuple[str, str]] = []
        self.labelled: list[tuple[str, str]] = []

    def run(self, fn):
        with patch.object(
            linear_ops, "comment_bodies",
            side_effect=lambda i, **_kw: list(self.comments)
        ), patch.object(
            linear_ops, "cmd_comment",
            side_effect=lambda i, b: self.posted.append((i, b)),
        ), patch.object(
            linear_ops, "add_label",
            side_effect=lambda i, label: self.labelled.append((i, label)),
        ):
            return fn()


class TestTheReadCommand:
    def test_a_clean_card_reads_the_whole_record(self, capsys):
        card = _Card([planning_shape.shape_comment("roll-up", "split into child epics")])
        assert card.run(lambda: planning_shape._cmd_read("DRE-1")) == 0
        out = capsys.readouterr()
        assert json.loads(out.out) == {
            "shape": "roll-up",
            "means": planning_shape.means("roll-up"),
            "destination": planning_shape.destination("roll-up"),
            "actor": planning_shape.actor("roll-up"),
            "promotable": planning_shape.is_promotable("roll-up"),
            "marks": list(planning_shape.marks("roll-up")),
        }
        assert out.err == "", "a card with nothing wrong with it says nothing"

    def test_a_stray_stamp_beside_a_real_one_does_not_lose_the_shape(self, capsys):
        """The recognised stamp IS the decision (`shape_on`), so a read that
        bailed on the noise beside it would report a fully classified card as
        unclassified — and anything downstream would stall on it."""
        body = planning_shape.shape_comment("one-off", "one card, one PR")
        card = _Card([body, SAGA])
        assert card.run(lambda: planning_shape._cmd_read("DRE-1")) == 0
        out = capsys.readouterr()
        assert json.loads(out.out)["shape"] == "one-off"
        assert "saga" in out.err, "the stray word is still worth saying"

    def test_an_unclassified_card_fails_the_read(self, capsys):
        card = _Card(["🤖 dispatched", "looks like an epic to me"])
        assert card.run(lambda: planning_shape._cmd_read("DRE-1")) == 1
        out = capsys.readouterr()
        assert out.out == "", "nothing may be printed as if it were a shape"
        assert planning_shape.fault_tag(out.err) == planning_shape.NO_SHAPE_TAG

    def test_a_card_stamped_only_with_an_unknown_word_fails_the_read(self, capsys):
        card = _Card([SAGA])
        assert card.run(lambda: planning_shape._cmd_read("DRE-1")) == 1
        out = capsys.readouterr()
        assert out.out == ""
        assert planning_shape.fault_tag(out.err) == planning_shape.UNKNOWN_SHAPE_TAG

    def test_two_shapes_fail_the_read_rather_than_one_being_picked(self, capsys):
        card = _Card([
            planning_shape.shape_comment("epic", "a set of cards"),
            planning_shape.shape_comment("roll-up", "split into child epics"),
        ])
        assert card.run(lambda: planning_shape._cmd_read("DRE-1")) == 1
        out = capsys.readouterr()
        assert out.out == ""
        assert planning_shape.fault_tag(out.err) == planning_shape.TWO_SHAPES_TAG


class TestTheStampCommand:
    def test_stamping_a_clean_card_writes_the_comment_and_the_marks(self, capsys):
        card = _Card([])
        assert card.run(
            lambda: planning_shape._cmd_stamp("DRE-1", "epic", "a set of cards")
        ) == 0
        assert [identifier for identifier, _ in card.posted] == ["DRE-1"]
        assert planning_shape.shape_on([body for _, body in card.posted]) == "epic"
        assert [label for _, label in card.labelled] == list(planning_shape.marks("epic"))

    def test_a_card_already_stamped_is_refused_and_nothing_is_written(self, capsys):
        card = _Card([planning_shape.shape_comment("roll-up", "split into child epics")])
        assert card.run(
            lambda: planning_shape._cmd_stamp("DRE-1", "epic", "a set of cards")
        ) == 1
        assert card.posted == [] and card.labelled == []
        assert "roll-up" in capsys.readouterr().err

    def test_a_stamp_written_over_a_stray_word_reads_back(self, capsys):
        """The round trip the two halves have to agree on: an unrecognised stray
        does not stop a real stamp being WRITTEN (`stamp_refusal` reads
        recognised shapes only), so it must not stop that same stamp being READ
        a moment later."""
        card = _Card([SAGA])
        assert card.run(
            lambda: planning_shape._cmd_stamp("DRE-1", "one-off", "one card, one PR")
        ) == 0
        card.comments.extend(body for _, body in card.posted)
        capsys.readouterr()
        assert card.run(lambda: planning_shape._cmd_read("DRE-1")) == 0
        assert json.loads(capsys.readouterr().out)["shape"] == "one-off"


class TestTheCommandLine:
    def test_check_is_the_default_command_and_the_shipped_file_passes(self, capsys):
        assert planning_shape.main([]) == 0
        assert "0 problem(s)" in capsys.readouterr().out
        assert planning_shape.main(["check"]) == 0

    def test_read_reaches_the_read_command(self, capsys):
        card = _Card([planning_shape.shape_comment("epic", "a set of cards")])
        assert card.run(lambda: planning_shape.main(["read", "DRE-1"])) == 0
        assert json.loads(capsys.readouterr().out)["shape"] == "epic"

    def test_stamp_reaches_the_stamp_command_and_owes_a_reason(self):
        card = _Card([])
        assert card.run(
            lambda: planning_shape.main(
                ["stamp", "DRE-1", "roll-up", "--why", "split into child epics"]
            )
        ) == 0
        assert planning_shape.shape_on([body for _, body in card.posted]) == "roll-up"
        with pytest.raises(SystemExit):
            planning_shape.main(["stamp", "DRE-1", "roll-up"])


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))


# ===========================================================================
# DRE-9993: a planner restamp replaces the planner's own earlier stamp
# ===========================================================================
RESTAMP_MODEL = "restamp-model-under-test"


class _Thread:
    """A card's thread as `stamp` reads and writes it: every comment posted
    lands on the thread, so a second read sees the first write."""

    def __init__(self, comments=()):
        self.comments = list(comments)
        self.posted: list[str] = []
        self.labelled: list[str] = []

    def comment_bodies(self, identifier, *, whole_thread=False):
        return list(self.comments)

    def cmd_comment(self, identifier, body):
        self.posted.append(body)
        self.comments.append(body)

    def add_label(self, identifier, label):
        self.labelled.append(label)


def _planner(shape: str) -> str:
    return planning_shape.shape_comment(shape, "the classifier's read",
                                        by=planning_shape.BY_PLANNER, model="label")


def _hand(shape: str) -> str:
    return planning_shape.shape_comment(shape, "the operator's call",
                                        by=planning_shape.BY_HAND)


def _restamp(thread: _Thread, shape: str = "epic") -> str | None:
    return planning_shape.stamp(
        thread, "DRE-9244", shape, "the Triage repair read it as one feature",
        by=planning_shape.BY_PLANNER, model=RESTAMP_MODEL, restamp=True)


class TestARestampReplacesThePlannersStamp:
    def test_a_restamp_voids_an_older_planner_stamp(self):
        one_off = _planner("one-off")
        thread = _Thread([one_off])
        assert _restamp(thread) is None
        assert len(thread.posted) == 1
        assert planning_shape.shape_on(thread.comments) == "epic"
        assert one_off not in planning_shape.live(thread.comments)
        assert planning_shape.stamped_by(thread.comments) == ("planner", RESTAMP_MODEL)
        assert thread.labelled == list(planning_shape.marks("epic"))

    def test_the_restamp_names_the_stamp_it_replaces(self):
        thread = _Thread([_planner("one-off")])
        _restamp(thread)
        assert "**Replaces:** the planner's `one-off` stamp" in thread.posted[0].splitlines()
        assert thread.posted[0].startswith("🧩 planning-shape: **epic**")

    def test_a_restamp_never_voids_a_hand_stamp(self):
        hand = _hand("roll-up")
        one_off = _planner("one-off")
        restamp = planning_shape.shape_comment(
            "epic", "the repair's read", by=planning_shape.BY_PLANNER,
            model=RESTAMP_MODEL)
        restamp = restamp.replace(
            "\n\n**Where it goes:**",
            "\n**Replaces:** the planner's `one-off` stamp\n\n**Where it goes:**", 1)
        bodies = [hand, one_off, restamp]
        kept = planning_shape.live(bodies)
        assert hand in kept and restamp in kept
        assert one_off not in kept
        # The hand stamp is the override, so it still answers.
        assert planning_shape.shape_on(bodies) == "roll-up"

    def test_a_restamp_over_a_hand_stamp_of_another_shape_is_refused(self):
        thread = _Thread([_hand("one-off")])
        refusal = _restamp(thread)
        assert refusal is not None and "one-off" in refusal and "hand" in refusal
        assert thread.posted == [] and thread.labelled == []

    def test_a_restamp_of_the_shape_already_standing_writes_nothing(self):
        thread = _Thread([_planner("epic")])
        assert _restamp(thread) is not None
        assert thread.posted == []

    def test_a_restamp_with_nothing_to_replace_writes_nothing(self):
        thread = _Thread([])
        assert _restamp(thread) is not None
        assert thread.posted == []

    def test_only_the_planner_restamps(self):
        thread = _Thread([_planner("one-off")])
        with pytest.raises(planning_shape.ShapeError):
            planning_shape.stamp(thread, "DRE-1", "epic", "a person's call",
                                 by=planning_shape.BY_HAND, restamp=True)
        assert thread.posted == []

    def test_the_plain_stamp_still_refuses_a_second_shape(self):
        thread = _Thread([_planner("one-off")])
        refusal = planning_shape.stamp(
            thread, "DRE-1", "epic", "the classifier's read",
            by=planning_shape.BY_PLANNER, model=RESTAMP_MODEL)
        assert refusal is not None and "one-off" in refusal
        assert thread.posted == []
        assert "**Replaces:**" not in "\n".join(thread.comments)

    def test_a_plain_stamp_over_a_restamped_card_is_refused_too(self):
        thread = _Thread([_planner("one-off")])
        _restamp(thread)
        assert planning_shape.stamp(
            thread, "DRE-1", "one-off", "the classifier's read",
            by=planning_shape.BY_PLANNER, model=RESTAMP_MODEL) is not None

    def test_a_restamp_is_never_a_return(self):
        thread = _Thread([_planner("one-off")])
        _restamp(thread)
        assert planning_shape.return_receipt(thread.comments) is None
        marks = planning_shape.return_marks()
        assert not [b for b in thread.comments if b.lstrip().startswith(marks)]

    def test_a_return_receipt_newer_than_a_restamp_still_cuts(self):
        import planner_score

        thread = _Thread([_planner("one-off")])
        _restamp(thread)
        thread.comments.append(f"{planner_score.HANDBACK_RECEIPT_PREFIX} an epic's worth.")
        assert planning_shape.shape_on(thread.comments) is None

    def test_the_restamp_posts_through_the_one_shape_comment_call(self):
        """`config/pipeline-acts.json`'s `not-an-act` row pins this call, once."""
        source = (ROOT / "scripts" / "planning_shape.py").read_text(encoding="utf-8")
        assert source.count("shape_comment(name, reason, doc, by=by, model=model)") == 1


# ===========================================================================
# DRE-10015: a person retires a shape stamp that no longer holds
# ===========================================================================
RETIRE_WHY = "the Triage repair rewrote it into an epic"


def _retire(thread: _Thread, why: str = RETIRE_WHY) -> str | None:
    return planning_shape.retire(thread, "DRE-9244", why)


def _retired(*shape_names: str, why: str = RETIRE_WHY) -> str:
    """A retirement comment, written by the module's own composer."""
    return planning_shape.retirement_comment(shape_names, why)


class TestARetirementVoidsTheStampsBeforeIt:
    def test_the_mark_is_in_the_verdict_retired_family(self):
        assert planning_shape.RETIRE_MARK == "🪦 shape-retired:"

    def test_a_planner_stamp_then_a_retirement_reads_no_shape(self):
        bodies = [_planner("one-off"), _retired("one-off")]
        assert planning_shape.shape_on(bodies) is None
        notice = planning_shape.fault("DRE-1", bodies)
        assert planning_shape.fault_tag(notice) == planning_shape.NO_SHAPE_TAG

    def test_a_hand_stamp_then_a_retirement_reads_no_shape(self):
        """A retirement is a person's own recorded decision, so unlike a
        return receipt or a restamp it voids a hand stamp too."""
        bodies = [_hand("roll-up"), _retired("roll-up")]
        assert planning_shape.shape_on(bodies) is None
        assert planning_shape.stamped_by(bodies) == (None, None)

    def test_two_hand_stamps_then_a_retirement_have_no_two_shapes_fault(self):
        two = [_hand("one-off"), _hand("roll-up")]
        assert planning_shape.fault_tag(
            planning_shape.fault("DRE-1", two)) == planning_shape.TWO_SHAPES_TAG
        bodies = two + [_retired("one-off", "roll-up")]
        assert planning_shape.shape_on(bodies) is None
        notice = planning_shape.fault("DRE-1", bodies)
        assert planning_shape.fault_tag(notice) == planning_shape.NO_SHAPE_TAG

    @pytest.mark.parametrize("writer", ["planner", "hand"])
    def test_a_stamp_written_after_the_retirement_is_the_shape(self, writer):
        after = _planner("epic") if writer == "planner" else _hand("epic")
        bodies = [_hand("one-off"), _planner("roll-up"), _retired("one-off", "roll-up"),
                  after]
        assert planning_shape.shape_on(bodies) == "epic"
        assert planning_shape.fault("DRE-1", bodies) is None

    def test_the_newest_retirement_is_the_cut(self):
        bodies = [_planner("one-off"), _retired("one-off"), _hand("roll-up"),
                  _retired("roll-up"), _planner("epic")]
        assert planning_shape.shape_on(bodies) == "epic"
        assert planning_shape.live(bodies)[0] == bodies[3]

    def test_a_comment_quoting_the_mark_voids_nothing(self):
        quoting = ("Should we post a `🪦 shape-retired:` here? "
                   + planning_shape.RETIRE_MARK + " one-off")
        bodies = [_hand("one-off"), quoting]
        assert planning_shape.shape_on(bodies) == "one-off"
        assert _hand("one-off") in planning_shape.live(bodies)

    def test_a_return_receipt_still_keeps_an_older_hand_stamp(self):
        """Unchanged by this card: only a retirement voids a hand stamp."""
        import planner_score

        bodies = [_hand("one-off"),
                  f"{planner_score.HANDBACK_RECEIPT_PREFIX} an epic's worth."]
        assert planning_shape.shape_on(bodies) == "one-off"


class TestARetirementIsNeverAReturn:
    def test_the_mark_is_not_a_return_mark(self):
        marks = planning_shape.return_marks()
        assert not planning_shape.RETIRE_MARK.startswith(marks)
        assert not _retired("one-off").startswith(marks)

    def test_a_thread_whose_only_cut_is_a_retirement_has_no_return_receipt(self):
        bodies = [_planner("one-off"), _retired("one-off")]
        assert planning_shape.return_receipt(bodies) is None

    def test_a_return_receipt_older_than_the_retirement_is_still_the_receipt(self):
        import planner_score

        receipt = f"{planner_score.HANDBACK_RECEIPT_PREFIX} an epic's worth."
        bodies = [_planner("one-off"), receipt, _retired("one-off")]
        assert planning_shape.return_receipt(bodies) is receipt


class TestTheRetireFunction:
    def test_a_card_with_no_stamp_is_refused_and_nothing_is_written(self):
        thread = _Thread(["🤖 dispatched", "looks like an epic to me"])
        refusal = _retire(thread)
        assert refusal is not None
        assert thread.posted == [] and thread.labelled == []

    def test_a_card_whose_only_stamp_is_already_retired_is_refused(self):
        thread = _Thread([_planner("one-off"), _retired("one-off")])
        assert _retire(thread) is not None
        assert thread.posted == []

    def test_an_unrecognised_stamp_can_be_retired(self):
        thread = _Thread([SAGA])
        assert _retire(thread) is None
        assert len(thread.posted) == 1 and "saga" in thread.posted[0]
        assert planning_shape.fault_tag(
            planning_shape.fault("DRE-1", thread.comments)) == planning_shape.NO_SHAPE_TAG

    def test_a_stamped_card_gets_exactly_one_retirement(self):
        thread = _Thread([_planner("one-off")])
        assert _retire(thread) is None
        assert len(thread.posted) == 1
        body = thread.posted[0]
        assert body.startswith("🪦 shape-retired:")
        assert "one-off" in body and RETIRE_WHY in body
        assert "**Retired by:** hand" in body.splitlines()
        assert thread.labelled == []
        assert planning_shape.shape_on(thread.comments) is None

    def test_no_label_is_removed_either(self):
        removed = []

        class _Lops(_Thread):
            def remove_label(self, identifier, label):
                removed.append(label)

        thread = _Lops([_planner("epic")])
        assert _retire(thread) is None
        assert removed == [] and thread.labelled == []

    def test_it_reads_the_whole_thread(self):
        seen = []

        class _Lops(_Thread):
            def comment_bodies(self, identifier, *, whole_thread=False):
                seen.append(whole_thread)
                return list(self.comments)

        _retire(_Lops([_planner("one-off")]))
        assert seen == [True]

    def test_a_retirement_owes_a_reason(self):
        thread = _Thread([_planner("one-off")])
        with pytest.raises(planning_shape.ShapeError):
            _retire(thread, why="   ")
        assert thread.posted == []

    def test_two_shapes_are_both_named(self):
        thread = _Thread([_hand("one-off"), _hand("roll-up")])
        assert _retire(thread) is None
        assert "one-off" in thread.posted[0] and "roll-up" in thread.posted[0]


class TestTheRetireCommand:
    def test_retire_reaches_the_command_and_writes_the_retirement(self, capsys):
        card = _Card([_planner("one-off")])
        assert card.run(lambda: planning_shape.main(
            ["retire", "DRE-1", "--why", RETIRE_WHY])) == 0
        assert len(card.posted) == 1
        assert card.posted[0][1].startswith(planning_shape.RETIRE_MARK)
        assert card.labelled == []

    def test_retire_refuses_an_unstamped_card(self, capsys):
        card = _Card([])
        assert card.run(lambda: planning_shape.main(
            ["retire", "DRE-1", "--why", RETIRE_WHY])) == 1
        assert card.posted == []
        assert "DRE-1" in capsys.readouterr().err

    def test_retire_without_a_reason_fails(self):
        card = _Card([_planner("one-off")])
        with pytest.raises(SystemExit):
            card.run(lambda: planning_shape.main(["retire", "DRE-1"]))
        assert card.posted == []

    def test_the_docstring_lists_the_retire_command(self):
        assert ("python3 scripts/planning_shape.py retire DRE-N --why"
                in planning_shape.__doc__)


class TestTheMessagesNameTheCommand:
    def test_the_two_shapes_notice_names_the_command(self):
        notice = planning_shape.fault("DRE-1", [_hand("one-off"), _hand("roll-up")])
        assert "python3 scripts/planning_shape.py retire" in notice
        assert "let a human retire" not in notice

    def test_the_stamp_refusal_names_the_command(self):
        refusal = planning_shape.stamp_refusal("epic", [_planner("one-off")])
        assert "python3 scripts/planning_shape.py retire" in refusal
        assert "let a human retire" not in refusal


class TestTheDRE9244Replay:
    """The live case: a planner `one-off` stamp, the Triage repair's epic
    stamp refused with the old wording and its run ending `unfinished`, then
    the operator's retirement — after which the planner stamps `epic`."""

    UNFINISHED = (
        "🧰 triage-repair: unfinished — the repair could not stamp the card "
        "`epic`: this card is already stamped one-off; refusing to add epic. "
        "Exactly one shape is stamped per card. If the classification changed, "
        "say so on the card and let a human retire the old one."
    )

    def test_after_the_retirement_the_planner_stamps_epic(self):
        thread = _Thread([_planner("one-off"), self.UNFINISHED])
        # Before: the plain stamp is refused, as it was on 2026-12-08.
        assert planning_shape.stamp(
            thread, "DRE-9244", "epic", "the repair's read",
            by=planning_shape.BY_PLANNER, model=RESTAMP_MODEL) is not None
        assert _retire(thread) is None
        refusal = planning_shape.stamp(
            thread, "DRE-9244", "epic", "the repair's read",
            by=planning_shape.BY_PLANNER, model=RESTAMP_MODEL)
        assert refusal is None
        assert thread.posted[-1].startswith("🧩 planning-shape: **epic**")
        assert planning_shape.shape_on(thread.comments) == "epic"
        assert planning_shape.return_receipt(thread.comments) is None
