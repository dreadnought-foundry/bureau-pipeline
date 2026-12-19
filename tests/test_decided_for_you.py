"""The decisions the pipeline already makes for the CEO, declared once (DRE-9963).

`config/decided-for-you.json` is the table the CEO's emailed "decided for you"
list is read from: one row per kind of decision, naming how a pipeline-authored
comment is recognized as that kind and the plain words the email shows.
`scripts/decided_for_you.py` loads it and answers which kind a comment body is.
agent-bureau's morning briefing reads its copy of the same table (DRE-9966).

What this file proves:

* the four writers' REAL output for a sample card is each read as its kind —
  the planner's one-off stamp, the PARKED routing verdict, the mid-epic
  addition verdict and the Alarm Repair's `repaired` receipt;
* the three delegated acts' receipts (DRE-10079, epic DRE-9959) — the
  self-answer, the mandate Intake exit and the groomer's cancellation — are
  read as `self-answered`, `intake-exit` and `groomer-canceled`. Their writers
  land in sibling cards, so until then each is held to the receipt first line
  the epic's contract states, composed through `pipeline_act.receipt` exactly
  as its poster will compose it; the sibling that lands the writer swaps the
  contract's line for its real output here;
* each new kind's `words` is the contract's sentence word for word, read from
  the file, because the CEO's morning email shows it under each row;
* their near neighbors are not: a hand stamp, an epic stamp, a FLEET verdict,
  a mid-epic amendment and the other three Alarm Repair receipts;
* every opener and requires string in the table is a line prefix of what its
  writer prints NOW. Nothing here restates those strings: each is derived
  from the writer's own output, so a writer that changes its words turns this
  file red instead of silently emptying the CEO's list;
* the matching rule — line-prefix, first non-blank line, never mid-line;
* `decisions_on` reads a whole thread: only pipeline-authored receipts are
  entries, and a receipt whose decision no longer stands is not — a PARKED
  verdict a retirement note names, a planner one-off a person's hand stamp
  overrode, or a planner one-off on a card whose shape cannot be read;
* the module refuses a malformed table, one test per shape check;
* the table and the module name no person: no email address, no UUID, and the
  module does not import `green_light_reply`.

Run: cd bureau-pipeline && python3 -m pytest tests/test_decided_for_you.py -v
"""
from __future__ import annotations

import ast
import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import alarm_repair  # noqa: E402
import decided_for_you  # noqa: E402
import mid_epic  # noqa: E402
import pipeline_act  # noqa: E402
import planning_shape  # noqa: E402
import routing_verdict  # noqa: E402

CONFIG = ROOT / "config" / "decided-for-you.json"
MODULE = ROOT / "scripts" / "decided_for_you.py"
# Any string the stamp carries: the reader never looks at which model it was,
# so this is a placeholder, not a ladder id (a real one would pin a console
# choice — tests/test_no_test_pins_a_console_choice.py).
MODEL = "a-model-the-stamp-names"
EPIC = "DRE-1234"


# --------------------------------------------------------------------------- #
# the writers' real output, for a sample card                                  #
# --------------------------------------------------------------------------- #


def _one_off() -> str:
    return planning_shape.shape_comment(
        "one-off", "One file and one test; nothing to plan.",
        by=planning_shape.BY_PLANNER, model=MODEL)


def _parked() -> str:
    return routing_verdict.verdict_comment(
        "PARKED", "Well-formed, but the CEO decided not to build it this quarter.")


def _addition() -> str:
    return mid_epic.verdict_comment(
        mid_epic.ADDITION, "a second call site of the same helper", EPIC)


def _repaired() -> str:
    return alarm_repair.finished_line(
        alarm_repair.REPAIRED, "red-main", "2026-12-09T08:00:00-08:00",
        alarm_repair.PIPELINE)


# The three delegated acts (DRE-9959). Their posters are sibling cards, so the
# body is the receipt the epic's contract states — its first line and the
# lines after it — composed through `pipeline_act.receipt` as each poster
# will compose it, trailer and all.


def _self_answered() -> str:
    return pipeline_act.receipt("self-answer", (
        "🤝 self-answer: DRE-1234 — took its own recommendation under the "
        "mandate of Loops\n"
        "**Recommendation taken:** Keep it a week\n"
        "**Check:** agreed — the export can be switched back on in a minute.\n"
        "**Asked:** 2026-12-09 08:00 PT"))


def _intake_exit() -> str:
    return pipeline_act.receipt("mandate-intake", (
        "🚪 mandate-intake: DRE-1234 — left Intake for Planning without a batch "
        "approval, under the mandate of Loops\n"
        "**Proposal:** a1b2c3d4"))


def _groomer_canceled() -> str:
    return pipeline_act.receipt("mandate-cancel", (
        "🗑 mandate-cancel: DRE-1234 — canceled by the groomer under the mandate "
        "of Loops; restorable until 2027-01-08 PT\n"
        "**Reason:** shipped already under DRE-1200\n"
        "**From:** Intake\n"
        "**Week:** 3 of 10 for Loops\n"
        "**To restore:** write on this card in the console (Write on this card) "
        "by 2027-01-08 PT and it goes back to Intake"))


def _restored() -> str:
    return pipeline_act.receipt(
        "mandate-cancel-restored", "↩️ mandate-cancel-restored: DRE-1234 — back to Intake")


#: Each kind's writer, by kind id — the outputs the table is held to.
WRITERS = {
    "one-off": _one_off,
    "parked": _parked,
    "mid-epic-addition": _addition,
    "alarm-repaired": _repaired,
    "self-answered": _self_answered,
    "intake-exit": _intake_exit,
    "groomer-canceled": _groomer_canceled,
}

#: The three new kinds' `words`, word for word as the contract's
#: Decided-for-you bullet gives them (DRE-9959).
CONTRACT_WORDS = {
    "self-answered": (
        "A build agent's question waited four hours under your mandate, a "
        "separate check agreed the answer could be undone, and the pipeline "
        "took the agent's own recommendation in your place."),
    "intake-exit": (
        "This card was filed under an initiative you signed a mandate for, so "
        "it left Intake for Planning without waiting for your batch approval."),
    "groomer-canceled": (
        "The groomer canceled this card under your mandate, and any word from "
        "you on it in the console within 30 days puts it back in Intake."),
}

#: The three new kinds' openers, as the contract's bullet names them.
CONTRACT_OPENERS = {
    "self-answered": "🤝 self-answer:",
    "intake-exit": "🚪 mandate-intake:",
    "groomer-canceled": "🗑 mandate-cancel:",
}


def _lines(body: str) -> list[str]:
    return [line.strip() for line in body.splitlines()]


def _first_line(body: str) -> str:
    return next(line for line in _lines(body) if line)


def _table_problems(outputs: dict[str, str]) -> list[str]:
    """Every way the table has drifted from what its writers print."""
    problems = []
    for kind in decided_for_you.kinds():
        body = outputs[kind["id"]]
        if not _first_line(body).startswith(kind["opener"]):
            problems.append(f"{kind['id']}: opener {kind['opener']!r} does not "
                            f"start the writer's first line {_first_line(body)!r}")
        for needed in kind["requires"]:
            if not any(line.startswith(needed) for line in _lines(body)):
                problems.append(f"{kind['id']}: requires {needed!r} starts no "
                                "line of the writer's output")
    return problems


# --------------------------------------------------------------------------- #
# the table                                                                    #
# --------------------------------------------------------------------------- #


class TestTable:
    def test_the_file_is_the_contract_shape(self):
        doc = json.loads(CONFIG.read_text(encoding="utf-8"))
        assert doc["schema"] == "decided-for-you/1"
        assert set(doc) == {"schema", "kinds"}
        for kind in doc["kinds"]:
            assert set(kind) == {"id", "opener", "requires", "words"}
            assert isinstance(kind["requires"], list)
            assert kind["opener"].strip() and kind["words"].strip()

    def test_the_seven_kinds_today_in_order(self):
        # The three delegated acts' kinds come after the four that were there.
        assert [k["id"] for k in decided_for_you.kinds()] == [
            "one-off", "parked", "mid-epic-addition", "alarm-repaired",
            "self-answered", "intake-exit", "groomer-canceled"]

    def test_the_four_kinds_that_were_there_are_unchanged(self):
        before = {
            "one-off": ("🧩 planning-shape: **one-off** —",
                        ["**Stamped by:** `planner`"],
                        "The planning run judged this card a one-off and sent "
                        "it straight to be built, with no plan for you to "
                        "approve."),
            "parked": ("🧭 routing-verdict: **PARKED** —", [],
                       "The planning run judged this card well-formed and "
                       "decided not to build it, so it waits until a person "
                       "revives it."),
            "mid-epic-addition": ("🔎 mid-epic-verdict: filed as an **addition** to",
                                  [], "This card joined an epic you had already "
                                  "approved, without asking you for a new green "
                                  "light."),
            "alarm-repaired": ("🔩 alarm-repair: repaired ·", [],
                               "The Alarm Repair fixed an open alarm by itself."),
        }
        rows = {k["id"]: (k["opener"], k["requires"], k["words"])
                for k in decided_for_you.kinds()}
        for kind, row in before.items():
            assert rows[kind] == row, kind

    def test_the_new_kinds_words_are_the_contracts_sentences(self):
        doc = json.loads(CONFIG.read_text(encoding="utf-8"))
        rows = {k["id"]: k for k in doc["kinds"]}
        for kind, words in CONTRACT_WORDS.items():
            assert rows[kind]["words"] == words, kind

    def test_the_new_kinds_openers_and_requires_are_the_contracts(self):
        rows = {k["id"]: k for k in decided_for_you.kinds()}
        for kind, opener in CONTRACT_OPENERS.items():
            assert rows[kind]["opener"] == opener, kind
            assert rows[kind]["requires"] == [], kind

    def test_kinds_reads_the_file(self):
        doc = json.loads(CONFIG.read_text(encoding="utf-8"))
        assert decided_for_you.kinds() == doc["kinds"]

    def test_only_one_off_requires_anything(self):
        requires = {k["id"]: k["requires"] for k in decided_for_you.kinds()}
        assert requires["parked"] == []
        assert requires["mid-epic-addition"] == []
        assert requires["alarm-repaired"] == []
        assert requires["self-answered"] == []
        assert requires["intake-exit"] == []
        assert requires["groomer-canceled"] == []
        assert len(requires["one-off"]) == 1

    def test_kinds_hands_out_a_copy(self):
        decided_for_you.kinds()[0]["opener"] = "mutated"
        decided_for_you.kinds()[0]["requires"].append("mutated")
        assert decided_for_you.kinds()[0]["opener"] != "mutated"
        assert "mutated" not in decided_for_you.kinds()[0]["requires"]


class TestTableIsHeldToTheWriters:
    def test_every_opener_and_requires_is_a_prefix_of_its_writers_output(self):
        outputs = {kind: write() for kind, write in WRITERS.items()}
        assert _table_problems(outputs) == []

    def test_every_kind_in_the_table_has_a_writer_here(self):
        assert {k["id"] for k in decided_for_you.kinds()} == set(WRITERS)

    def test_the_one_off_requires_is_the_planners_stamp_line_less_its_model(self):
        # Derived from the writer: the line that names the stamper, cut before
        # the model the writer appends — so a model change never breaks it.
        stamp = next(line for line in _lines(_one_off())
                     if line.startswith("**Stamped by:**"))
        hand = next(line for line in _lines(planning_shape.shape_comment(
            "one-off", "why", by=planning_shape.BY_HAND))
            if line.startswith("**Stamped by:**"))
        (needed,) = next(k for k in decided_for_you.kinds()
                         if k["id"] == "one-off")["requires"]
        assert stamp.startswith(needed) and stamp != needed
        assert MODEL in stamp and MODEL not in needed
        assert not hand.startswith(needed)

    @pytest.mark.parametrize("kind", list(WRITERS))
    def test_a_writer_that_changes_its_words_fails_the_check(self, kind):
        outputs = {k: write() for k, write in WRITERS.items()}
        first = _first_line(outputs[kind])
        # The writer reworded the first words of its opener.
        outputs[kind] = outputs[kind].replace(first, "Reworded: " + first[3:], 1)
        assert any(p.startswith(kind + ":") for p in _table_problems(outputs))

    def test_a_planner_that_rewords_its_stamp_line_fails_the_check(self):
        outputs = {k: write() for k, write in WRITERS.items()}
        outputs["one-off"] = outputs["one-off"].replace(
            "**Stamped by:**", "**Stamped:**")
        assert any("requires" in p for p in _table_problems(outputs))


# --------------------------------------------------------------------------- #
# kind_of                                                                      #
# --------------------------------------------------------------------------- #


class TestKindOf:
    @pytest.mark.parametrize("kind", list(WRITERS))
    def test_each_writers_real_output_is_its_kind(self, kind):
        assert decided_for_you.kind_of(WRITERS[kind]()) == kind

    def test_the_repaired_receipts_full_body_is_alarm_repaired(self):
        body = alarm_repair.finished_body(
            alarm_repair.REPAIRED, "red-main", "2026-12-09T08:00:00-08:00",
            alarm_repair.PIPELINE, title="main is red", classes=["flaky"],
            done=["reran the job"], why="the test was flaky")
        assert decided_for_you.kind_of(body) == "alarm-repaired"

    def test_a_hand_stamped_one_off_is_not_a_decision(self):
        body = planning_shape.shape_comment(
            "one-off", "A person said so.", by=planning_shape.BY_HAND)
        assert decided_for_you.kind_of(body) is None

    def test_an_epic_stamp_by_the_planner_is_not_a_decision(self):
        body = planning_shape.shape_comment(
            "epic", "Three PRs with a contract between them.",
            by=planning_shape.BY_PLANNER, model=MODEL)
        assert decided_for_you.kind_of(body) is None

    def test_a_fleet_verdict_is_not_a_decision(self):
        body = routing_verdict.verdict_comment("FLEET", "Ready to build.")
        assert decided_for_you.kind_of(body) is None

    def test_a_mid_epic_amendment_is_not_a_decision(self):
        body = mid_epic.verdict_comment(
            mid_epic.AMENDMENT, "the plan no longer holds", EPIC)
        assert decided_for_you.kind_of(body) is None

    def test_the_other_alarm_repair_receipts_are_not_decisions(self):
        raised = "2026-12-09T08:00:00-08:00"
        bodies = [
            alarm_repair.started_line("red-main", raised),
            alarm_repair.started_body("red-main", raised),
            alarm_repair.finished_line(alarm_repair.DIAGNOSED, "red-main", raised, "none"),
            alarm_repair.finished_line(alarm_repair.UNFINISHED, "red-main", raised, "none"),
        ]
        assert [decided_for_you.kind_of(b) for b in bodies] == [None] * 4

    @pytest.mark.parametrize("body", ["", "   \n\n  ", "just a comment"])
    def test_an_ordinary_or_empty_body_is_nothing(self, body):
        assert decided_for_you.kind_of(body) is None


class TestTheMatchingRule:
    def _parts(self):
        body = _one_off()
        stamp = next(line for line in _lines(body)
                     if line.startswith("**Stamped by:**"))
        return body, _first_line(body), stamp

    def test_the_planners_real_stamp_line_with_its_model_suffix_is_one_off(self):
        _, first, stamp = self._parts()
        assert f"· **model:** `{MODEL}`" in stamp
        assert decided_for_you.kind_of(f"{first}\n\n{stamp}") == "one-off"

    def test_leading_blank_lines_and_indentation_are_ignored(self):
        _, first, stamp = self._parts()
        body = f"\n   \n   {first}\n\n    {stamp}   \n"
        assert decided_for_you.kind_of(body) == "one-off"

    def test_the_stamp_text_mid_line_is_not_one_off(self):
        _, first, stamp = self._parts()
        body = f"{first}\n\nA person quoted it: {stamp}"
        assert decided_for_you.kind_of(body) is None

    def test_the_opener_on_the_second_line_is_not_one_off(self):
        _, first, stamp = self._parts()
        body = f"Forwarded:\n{first}\n\n{stamp}"
        assert decided_for_you.kind_of(body) is None

    def test_the_opener_mid_line_is_not_a_kind(self):
        assert decided_for_you.kind_of("see: " + _parked()) is None

    def test_matching_is_case_sensitive(self):
        assert decided_for_you.kind_of(_parked().replace("PARKED", "parked", 1)) is None


# --------------------------------------------------------------------------- #
# decisions_on — is the decision a receipt records still the card's decision   #
# --------------------------------------------------------------------------- #


def _pipeline(body: str) -> dict:
    return {"body": body, "authored_by_pipeline": True}


def _person(body: str) -> dict:
    return {"body": body, "authored_by_pipeline": False}


def _words(kind: str) -> str:
    return next(k["words"] for k in decided_for_you.kinds() if k["id"] == kind)


def _retired_parked_thread() -> list[dict]:
    """A PARKED card revived: Planning's exit retired the verdict and wrote
    FLEET (DRE-4884). The old comment stays on the card as the record."""
    parked = _parked()
    nodes = [{"body": parked, "createdAt": "2026-12-01T00:00:00Z"}]
    retire = routing_verdict.retirement_comment(
        nodes, "2026-12-02T00:00:00Z", now=datetime(2026, 12, 3, tzinfo=UTC))
    fresh = routing_verdict.verdict_comment(
        "FLEET", "Now worth building.", replaces=routing_verdict.retired_pairs(nodes))
    return [_pipeline(parked), _pipeline(retire), _pipeline(fresh)]


class TestDecisionsOn:
    @pytest.mark.parametrize("kind", list(WRITERS))
    def test_each_live_receipt_is_an_entry_with_its_words(self, kind):
        thread = [_person("Looks fine to me."), _pipeline(WRITERS[kind]())]
        assert decided_for_you.decisions_on(thread) == [(kind, _words(kind))]

    def test_entries_come_in_thread_order(self):
        thread = [_pipeline(_repaired()), _pipeline(_addition()), _pipeline(_parked())]
        assert [k for k, _ in decided_for_you.decisions_on(thread)] == [
            "alarm-repaired", "mid-epic-addition", "parked"]

    def test_an_empty_thread_has_no_entries(self):
        assert decided_for_you.decisions_on([]) == []
        assert decided_for_you.decisions_on(None) == []

    @pytest.mark.parametrize("kind", list(WRITERS))
    def test_a_persons_comment_carrying_a_receipt_is_never_an_entry(self, kind):
        assert decided_for_you.decisions_on([_person(WRITERS[kind]())]) == []

    def test_a_record_with_no_authorship_is_not_an_entry(self):
        assert decided_for_you.decisions_on([{"body": _parked()}]) == []

    def test_a_retired_parked_verdict_is_not_an_entry(self):
        thread = _retired_parked_thread()
        # The card's one live verdict is FLEET: it is being built.
        assert routing_verdict.verdict_on([c["body"] for c in thread]) == "FLEET"
        assert decided_for_you.kind_of(thread[0]["body"]) == "parked"
        assert decided_for_you.decisions_on(thread) == []

    def test_a_parked_verdict_written_after_a_retirement_is_an_entry(self):
        thread = _retired_parked_thread()[:2]
        again = routing_verdict.verdict_comment(
            "PARKED", "Still not this quarter.",
            replaces=routing_verdict.retired_pairs(
                [{"body": thread[0]["body"], "createdAt": "2026-12-01T00:00:00Z"}]))
        thread.append(_pipeline(again))
        assert decided_for_you.decisions_on(thread) == [("parked", _words("parked"))]

    def test_a_retirement_naming_another_verdict_leaves_this_one_live(self):
        # Retirement is read off the thread the way routing_verdict reads it:
        # a note naming a different verdict leaves this one live.
        other = routing_verdict.verdict_comment("PARKED", "An older reason.")
        nodes = [{"body": other, "createdAt": "2026-12-01T00:00:00Z"}]
        retire = routing_verdict.retirement_comment(
            nodes, "2026-12-02T00:00:00Z", now=datetime(2026, 12, 3, tzinfo=UTC))
        thread = [_pipeline(retire), _pipeline(_parked())]
        assert decided_for_you.decisions_on(thread) == [("parked", _words("parked"))]

    def test_a_planner_one_off_a_person_overrode_is_not_an_entry(self):
        machine = _one_off()
        hand = planning_shape.shape_comment(
            "epic", "A person saw three pull requests in it.", by=planning_shape.BY_HAND)
        thread = [_pipeline(machine), _person(hand)]
        assert planning_shape.shape_on([c["body"] for c in thread]) == "epic"
        assert decided_for_you.kind_of(machine) == "one-off"
        assert decided_for_you.decisions_on(thread) == []

    def test_a_hand_stamp_agreeing_with_the_planner_keeps_the_entry(self):
        hand = planning_shape.shape_comment(
            "one-off", "Agreed.", by=planning_shape.BY_HAND)
        thread = [_pipeline(_one_off()), _person(hand)]
        assert decided_for_you.decisions_on(thread) == [("one-off", _words("one-off"))]

    def test_a_planner_one_off_on_a_card_whose_shape_cannot_be_read_is_not_an_entry(self):
        # Two machine stamps that disagree: planning_shape refuses to pick, so
        # nothing says the one-off still stands.
        epic = planning_shape.shape_comment(
            "epic", "Three PRs.", by=planning_shape.BY_PLANNER, model=MODEL)
        thread = [_pipeline(_one_off()), _pipeline(epic)]
        with pytest.raises(planning_shape.ConflictingShapes):
            planning_shape.shape_on([c["body"] for c in thread])
        assert decided_for_you.decisions_on(thread) == []

    def test_the_three_delegated_acts_are_events(self):
        for kind in ("self-answered", "intake-exit", "groomer-canceled"):
            assert decided_for_you.LIVENESS[kind] is decided_for_you.LIVENESS[
                "mid-epic-addition"], kind

    def test_a_later_restore_does_not_un_happen_a_cancellation(self):
        thread = [_pipeline(_groomer_canceled()), _person("put it back please"),
                  _pipeline(_restored())]
        assert decided_for_you.kind_of(_restored()) is None
        assert decided_for_you.decisions_on(thread) == [
            ("groomer-canceled", _words("groomer-canceled"))]

    def test_the_other_delegated_act_receipts_are_not_decisions(self):
        bodies = [
            _restored(),
            pipeline_act.receipt("mandate-cancel-tally",
                                 "🗑 mandate-cancel-tally: a1b2c3d4\nLoops: DRE-1, DRE-2"),
            pipeline_act.receipt("self-answer-replay",
                                 "🔁 self-answer-replay: window 2026-11-10 to "
                                 "2026-12-09 PT · read 4 questions · fingerprint ab12"),
            pipeline_act.receipt("reversible-check", (
                "⏪ reversible-check: DRE-1234 — agreed\n"
                "**Question asked:** 2026-12-09 08:00 PT\n"
                "**Recommendation checked:** Keep it a week\n"
                "⏪ Reversible: agreed — it can be undone")),
        ]
        assert [decided_for_you.kind_of(b) for b in bodies] == [None] * 4

    def test_events_have_no_liveness_question(self):
        # A filed addition and a finished repair happened; a later receipt on
        # the card does not un-happen them.
        thread = [_pipeline(_addition()), _pipeline(_repaired()),
                  *_retired_parked_thread()]
        assert [k for k, _ in decided_for_you.decisions_on(thread)] == [
            "mid-epic-addition", "alarm-repaired"]

    def test_the_docstring_names_the_kinds_with_no_liveness_question(self):
        doc = decided_for_you.decisions_on.__doc__
        for name in ("routing_verdict.retired_fingerprints",
                     "planning_shape.shape_on", "mid-epic-addition", "alarm-repaired",
                     "self-answered", "intake-exit", "groomer-canceled", "restore"):
            assert name in doc

    def test_every_kind_has_a_declared_liveness_rule(self):
        assert set(decided_for_you.LIVENESS) == {
            k["id"] for k in decided_for_you.kinds()}


# --------------------------------------------------------------------------- #
# a malformed table is refused, never read                                     #
# --------------------------------------------------------------------------- #


def _row(**over) -> dict:
    row = {"id": "x", "opener": "🧭 x —", "requires": [], "words": "A sentence."}
    row.update(over)
    return row


@pytest.fixture
def table(tmp_path, monkeypatch):
    """Point the module at a temporary table; the cached load is cleared on
    the way in and out so neither the real table nor a bad one leaks."""
    path = tmp_path / "t.json"

    def write(doc) -> None:
        path.write_text(doc if isinstance(doc, str) else json.dumps(doc),
                        encoding="utf-8")

    decided_for_you._load.cache_clear()
    monkeypatch.setattr(decided_for_you, "CONFIG", str(path))
    yield write
    decided_for_you._load.cache_clear()


class TestTableShapeIsEnforced:
    def test_a_well_formed_table_loads(self, table):
        table({"schema": "decided-for-you/1", "kinds": [_row()]})
        assert [k["id"] for k in decided_for_you.kinds()] == ["x"]

    @pytest.mark.parametrize("doc", [
        [],
        {"kinds": [_row()]},
        {"schema": "decided-for-you/2", "kinds": [_row()]},
    ], ids=["not-an-object", "no-schema", "wrong-schema"])
    def test_a_wrong_schema_is_refused(self, table, doc):
        table(doc)
        with pytest.raises(decided_for_you.TableError, match="schema is not"):
            decided_for_you.kinds()

    @pytest.mark.parametrize("kinds", [None, {"x": 1}, []],
                             ids=["absent", "not-a-list", "empty"])
    def test_kinds_must_be_a_non_empty_list(self, table, kinds):
        doc = {"schema": "decided-for-you/1"}
        if kinds is not None:
            doc["kinds"] = kinds
        table(doc)
        with pytest.raises(decided_for_you.TableError, match="non-empty list"):
            decided_for_you.kinds()

    @pytest.mark.parametrize("row", [
        "x",
        {"id": "x", "opener": "o", "words": "w"},
        _row(extra="field"),
    ], ids=["not-an-object", "missing-field", "extra-field"])
    def test_every_kind_has_exactly_the_four_fields(self, table, row):
        table({"schema": "decided-for-you/1", "kinds": [row]})
        with pytest.raises(decided_for_you.TableError, match="exactly id, opener"):
            decided_for_you.kinds()

    @pytest.mark.parametrize("field", ["id", "opener", "words"])
    @pytest.mark.parametrize("value", ["", "   ", 3])
    def test_id_opener_and_words_must_be_text(self, table, field, value):
        table({"schema": "decided-for-you/1", "kinds": [_row(**{field: value})]})
        with pytest.raises(decided_for_you.TableError, match="needs an id, opener and words"):
            decided_for_you.kinds()

    @pytest.mark.parametrize("requires", ["one", [""], ["ok", 3], None],
                             ids=["string", "blank", "non-string", "null"])
    def test_requires_must_be_a_list_of_strings(self, table, requires):
        table({"schema": "decided-for-you/1", "kinds": [_row(requires=requires)]})
        with pytest.raises(decided_for_you.TableError, match="requires must be a list"):
            decided_for_you.kinds()

    def test_a_kind_declared_twice_is_refused(self, table):
        table({"schema": "decided-for-you/1",
               "kinds": [_row(id="dup"), _row(id="other"), _row(id="dup", opener="🧭 y —")]})
        with pytest.raises(decided_for_you.TableError, match="'dup' is declared twice"):
            decided_for_you.kinds()

    def test_kind_of_refuses_a_malformed_table_too(self, table):
        table({"schema": "decided-for-you/1", "kinds": []})
        with pytest.raises(decided_for_you.TableError):
            decided_for_you.kind_of(_parked())

    def test_the_real_table_loads_again_afterwards(self):
        assert decided_for_you.CONFIG == str(CONFIG)
        assert len(decided_for_you.kinds()) == 7


# --------------------------------------------------------------------------- #
# no person in the table or the module                                         #
# --------------------------------------------------------------------------- #

_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
_UUID = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")


class TestNoPerson:
    @pytest.mark.parametrize("path", [CONFIG, MODULE], ids=lambda p: p.name)
    def test_no_email_or_uuid_shaped_string(self, path):
        text = path.read_text(encoding="utf-8")
        assert _EMAIL.findall(text) == []
        assert _UUID.findall(text) == []

    def test_the_patterns_would_catch_one(self):
        assert _EMAIL.search("send to someone@example.com today")
        assert _UUID.search("user 3f2b6c1e-9a4d-4e8b-b1c2-0d9e8f7a6b5c")

    def test_the_module_does_not_import_green_light_reply(self):
        tree = ast.parse(MODULE.read_text(encoding="utf-8"))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                imported.add((node.module or "").split(".")[0])
                imported |= {a.name for a in node.names}
        assert "green_light_reply" not in imported
        assert "green_light_reply" not in MODULE.read_text(encoding="utf-8")
