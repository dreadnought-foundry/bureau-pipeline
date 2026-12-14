"""Every Green Light row is a declared arrival: the site rules (DRE-5282,
epic DRE-5268; split out of `tests/test_green_light_rows.py` by DRE-10743).

`scripts/green_light_rows.py check` proves that every write the pipeline makes
into Green Light is one of the arrivals the lane contract declares on that
lane's entrance. The reconciliation is proved in two files:

* THIS FILE, the half that edits the repository: the site rules on THROWAWAY
  COPIES of the repository (scripts, workflows and config), so a new writer,
  a weakened gate or a reconcile.py write is added where the check actually
  reads and watched being named — a new writer named by location, and each
  site's own gate read rather than trusted (the passed plan, the queued epic,
  the sweep's queued epic, the agent escalation, the proof-run park and the
  medic park). Caller discovery is stubbed to answer exactly what the contract
  declares (`declared_callers`), so each test reads the site rule alone;
* `tests/test_green_light_rows.py`, the other half: the repository itself,
  which passes, the caller rules, the records, unreadable destinations and
  the three asking sites.

The two were one file until DRE-10743. It had grown to about 16 minutes on the
runner, and `scripts/unit_test_parts.py` never splits a file, so no number of
unit-test parts could put the heaviest part under it. Every test moved
verbatim; the helpers both halves use live in `tests/green_light_rows_helpers.py`.

Run: cd bureau-pipeline && python3 -m pytest tests/test_green_light_row_gates.py -v
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

# The shared helpers set the environment `reconcile` reads at import and put
# `scripts/` on the path, so they are imported before any script module.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from green_light_rows_helpers import (  # noqa: E402
    ROOT,
    PASSED_STEP,
    PASSED_IF,
    _contract,
    _entrance,
    _copy_repo,
    _edit,
    _workflow,
    AFTER_PASSED_STEP,
    _sneak,
    _job_index_of_sneak,
    _named,
    _stub_callers,
    BLOCKER_ASK,
    declared_callers,  # noqa: F401 — a fixture, found by name
)
import green_light_rows as grl  # noqa: E402


# --------------------------------------------------------------------------- #
# a new writer is named by location                                            #
# --------------------------------------------------------------------------- #


@pytest.mark.usefixtures("declared_callers")
class TestANewWriterIsNamed:
    def test_a_script_that_writes_green_light_is_named_by_file_and_function(self, tmp_path):
        root = _copy_repo(tmp_path)
        (root / "scripts" / "zz_new_writer.py").write_text(
            "import linear_ops\n\n\n"
            "def put_it_in_front_of_the_ceo(card):\n"
            f"    linear_ops.cmd_state(card, {grl.lane_name()!r})\n",
            encoding="utf-8",
        )
        found = grl.problems(str(root))
        assert _named(found, "zz_new_writer.py#put_it_in_front_of_the_ceo", "no arrival"), found

    def test_a_workflow_step_that_writes_green_light_is_named_by_file_and_step(self, tmp_path):
        root = _copy_repo(tmp_path)
        _workflow(root, "zz-new.yml", (
            "      - name: Ask the CEO to look again\n"
            "        run: |\n"
            "          python3 .bureau-pipeline/scripts/linear_ops.py state \"$CARD\" "
            f"\"{grl.lane_name()}\"\n"
        ))
        found = grl.problems(str(root))
        assert _named(found, "zz-new.yml#Ask the CEO to look again", "no arrival"), found
        assert grl.run_check(str(root), out=lambda _l: None) == 1

    @pytest.mark.parametrize("opening, unit", [
        ("- id: sneak\n        name: Look again — straight to the CEO",
         "Look again — straight to the CEO"),
        ("- if: always()\n        name: Look again", "Look again"),
        ("- env:\n          X: y\n        name: Look again", "Look again"),
        ("- id: sneak", "sneak"),
    ], ids=["id-first", "if-first", "env-first", "id-only"])
    def test_a_step_not_opened_by_its_name_is_its_own_unit_not_the_step_above(
            self, tmp_path, opening, unit):
        # Straight after the passed-plan step: read upward to the nearest
        # `- name:`, this write was that declared, gated step's.
        root = _copy_repo(tmp_path)
        _edit(root / ".github" / "workflows" / "plan.yml", AFTER_PASSED_STEP,
              _sneak(opening) + AFTER_PASSED_STEP)
        found = grl.problems(str(root))
        assert _named(found, f"plan.yml#{unit} (", "no arrival"), found
        units = {u for _, u in grl.green_light_writes(str(root))}
        assert f"plan.yml#{unit}" in units, units

    def test_an_unnamed_step_is_named_as_lane_callers_names_it(self, tmp_path):
        # `name or id or <job>[<index>]` — the grammar the contract's callers use.
        root = _copy_repo(tmp_path)
        path = root / ".github" / "workflows" / "agent-task.yml"
        text = path.read_text(encoding="utf-8")
        start = text.index("      - name: Report result to Linear\n")
        after = text.index("\n      - ", start + 1) + 1
        path.write_text(text[:after] + _sneak("- if: always()") + text[after:],
                        encoding="utf-8")
        unit = f"agent-task.yml#{_job_index_of_sneak(root, 'agent-task.yml')}"
        found = grl.problems(str(root))
        assert _named(found, f"{unit} (", "no arrival"), found
        assert not _named(found, "agent-task.yml#Report result to Linear"), found

    def test_a_reconcile_write_into_green_light_is_named_by_location(self, tmp_path):
        root = _copy_repo(tmp_path)
        path = root / "scripts" / "reconcile.py"
        path.write_text(
            path.read_text(encoding="utf-8")
            + "\n\ndef _stalled_planning_to_the_ceo(card):\n"
            + f"    linear_ops.cmd_state(card, {grl.lane_name()!r})\n",
            encoding="utf-8",
        )
        found = grl.problems(str(root))
        assert _named(found, "reconcile.py#_stalled_planning_to_the_ceo", "no arrival"), found


# --------------------------------------------------------------------------- #
# each site's own gate is read, not trusted                                    #
# --------------------------------------------------------------------------- #


@pytest.mark.usefixtures("declared_callers")
class TestThePassedPlanGate:
    @pytest.mark.parametrize("weakened", [
        "if: steps.route.outputs.mode == 'review' && steps.post1.outputs.action == 'proceed'",
        "if: steps.route.outputs.mode == 'review' && steps.post1.outputs.result == 'PASS'",
        "if: steps.route.outputs.mode == 'review' && steps.post1.outputs.pre_passed == 'true'",
        "if: steps.route.outputs.mode == 'review' && steps.post1.outputs.result == 'PASS' "
        "|| steps.post1.outputs.pre_passed == 'true'",
        "if: steps.route.outputs.mode == 'review' && "
        "(steps.post1.outputs.result == 'PASS' || steps.post1.outputs.pre_passed == 'true')",
        "if: steps.route.outputs.mode == 'review' && !(steps.post1.outputs.result == 'PASS') "
        "&& steps.post1.outputs.pre_passed == 'true'",
        "if: steps.route.outputs.mode == 'review' && steps.post1.outputs.result == 'PASS' "
        "&& !(steps.post1.outputs.pre_passed == 'true')",
        "if: steps.route.outputs.mode == 'review' && steps.post1.outputs.result == 'PASS' "
        "&& steps.post1.outputs.pre_passed == 'true' || always()",
    ], ids=["proceed-alone", "no-pre-passed", "no-result-pass", "either-pass",
            "either-pass-in-parens", "result-negated", "pre-passed-negated",
            "or-always"])
    def test_a_step_missing_either_critic_s_pass_fails_naming_the_step(self, tmp_path, weakened):
        root = _copy_repo(tmp_path)
        _edit(root / ".github" / "workflows" / "plan.yml", PASSED_IF, weakened)
        found = grl.problems(str(root))
        assert _named(found, f"plan.yml#{PASSED_STEP}", "passed-plan"), found

    def test_the_step_as_it_stands_carries_both(self, tmp_path):
        root = _copy_repo(tmp_path)
        assert not _named(grl.problems(str(root)), "passed-plan")

    @pytest.mark.parametrize("same", [
        "if: ${{ steps.route.outputs.mode == 'review' && steps.post1.outputs.result == 'PASS' "
        "&& steps.post1.outputs.pre_passed == 'true' }}",
        "if: steps.route.outputs.mode == 'review' && (steps.post1.outputs.result == 'PASS' "
        "&& steps.post1.outputs.pre_passed == 'true')",
    ], ids=["expression-syntax", "redundant-parens"])
    def test_the_same_gate_written_another_way_still_carries_both(self, tmp_path, same):
        root = _copy_repo(tmp_path)
        _edit(root / ".github" / "workflows" / "plan.yml", PASSED_IF, same)
        assert not _named(grl.problems(str(root)), "passed-plan")


def _queued_contract(where: str) -> dict:
    contract = _contract()
    _entrance(contract)["arrivals"].append({
        "kind": "queued-epic",
        "writer": where.partition("#")[0],
        "where": where,
        "evidence": "the epic-queued label, added before the move",
        "card": "DRE-5136",
    })
    return contract


@pytest.mark.usefixtures("declared_callers")
class TestTheQueuedEpicGate:
    WHERE = "zz-queue.yml#Approved at the cap — wait in line"

    def _steps(self, *lines):
        return (
            "      - name: Approved at the cap — wait in line\n"
            "        run: |\n" + "".join(f"          {line}\n" for line in lines)
        )

    def test_a_step_that_labels_before_it_writes_passes(self, tmp_path):
        root = _copy_repo(tmp_path)
        _workflow(root, "zz-queue.yml", self._steps(
            "python3 .bureau-pipeline/scripts/linear_ops.py add-label \"$EPIC\" epic-queued",
            f"python3 .bureau-pipeline/scripts/linear_ops.py state \"$EPIC\" \"{grl.lane_name()}\"",
        ))
        assert grl.problems(str(root), _queued_contract(self.WHERE)) == []

    def test_a_step_that_writes_without_the_label_fails_naming_the_step(self, tmp_path):
        root = _copy_repo(tmp_path)
        _workflow(root, "zz-queue.yml", self._steps(
            f"python3 .bureau-pipeline/scripts/linear_ops.py state \"$EPIC\" \"{grl.lane_name()}\"",
        ))
        found = grl.problems(str(root), _queued_contract(self.WHERE))
        assert _named(found, self.WHERE, "epic-queued"), found

    def test_a_label_added_after_the_write_fails_too(self, tmp_path):
        root = _copy_repo(tmp_path)
        _workflow(root, "zz-queue.yml", self._steps(
            f"python3 .bureau-pipeline/scripts/linear_ops.py state \"$EPIC\" \"{grl.lane_name()}\"",
            "python3 .bureau-pipeline/scripts/linear_ops.py add-label \"$EPIC\" epic-queued",
        ))
        found = grl.problems(str(root), _queued_contract(self.WHERE))
        assert _named(found, self.WHERE, "epic-queued"), found

    def test_a_label_wrapped_onto_a_continuation_line_passes(self, tmp_path):
        root = _copy_repo(tmp_path)
        _workflow(root, "zz-queue.yml", self._steps(
            "python3 .bureau-pipeline/scripts/linear_ops.py add-label \"$EPIC\" \\",
            "  epic-queued",
            f"python3 .bureau-pipeline/scripts/linear_ops.py state \"$EPIC\" \"{grl.lane_name()}\"",
        ))
        assert grl.problems(str(root), _queued_contract(self.WHERE)) == []

    @pytest.mark.parametrize("comment", [
        "# python3 .bureau-pipeline/scripts/linear_ops.py add-label \"$EPIC\" epic-queued",
        "true  # python3 .bureau-pipeline/scripts/linear_ops.py add-label \"$EPIC\" epic-queued",
    ], ids=["whole-line", "trailing"])
    def test_a_commented_out_label_fails(self, tmp_path, comment):
        root = _copy_repo(tmp_path)
        _workflow(root, "zz-queue.yml", self._steps(
            comment,
            f"python3 .bureau-pipeline/scripts/linear_ops.py state \"$EPIC\" \"{grl.lane_name()}\"",
        ))
        found = grl.problems(str(root), _queued_contract(self.WHERE))
        assert _named(found, self.WHERE, "epic-queued"), found

    def test_a_label_added_in_the_step_above_is_not_this_step_s(self, tmp_path):
        # The write's step opens with `- if:`; its text starts there, not at
        # the `- name:` of the step above that labels.
        root = _copy_repo(tmp_path)
        _workflow(root, "zz-queue.yml", (
            "      - name: Label it\n"
            "        run: |\n"
            "          python3 .bureau-pipeline/scripts/linear_ops.py add-label \"$EPIC\" epic-queued\n"
            "      - if: always()\n"
            "        name: Approved at the cap — wait in line\n"
            "        run: |\n"
            f"          python3 .bureau-pipeline/scripts/linear_ops.py state \"$EPIC\" \"{grl.lane_name()}\"\n"
        ))
        found = grl.problems(str(root), _queued_contract(self.WHERE))
        assert _named(found, self.WHERE, "epic-queued"), found

    def test_the_vocabulary_is_read_off_the_contract(self, tmp_path):
        # Take `queued-epic` out of the vocabulary and the same, correctly
        # gated record fails by word: the count is never hardcoded.
        root = _copy_repo(tmp_path)
        _workflow(root, "zz-queue.yml", self._steps(
            "python3 .bureau-pipeline/scripts/linear_ops.py add-label \"$EPIC\" epic-queued",
            f"python3 .bureau-pipeline/scripts/linear_ops.py state \"$EPIC\" \"{grl.lane_name()}\"",
        ))
        contract = _queued_contract(self.WHERE)
        _entrance(contract)["kinds"].remove("queued-epic")
        found = grl.problems(str(root), contract)
        assert _named(found, "'queued-epic'", self.WHERE, "vocabulary"), found


@pytest.mark.usefixtures("declared_callers")
class TestTheSweepsQueuedEpicGate:
    """A Python queued-epic writer (DRE-6618): the function that writes the
    lane must call `add_label` with the queued label on an earlier line."""

    WHERE = "reconcile.py#ask_cap_for_released_epic"
    LABEL = "            linear_ops.add_label(epic, epic_cap.QUEUED_LABEL)\n"
    MOVE = ("            linear_ops.cmd_advance(epic, epic_cap.GREEN_LIGHT, "
            "epic_cap.IN_PROGRESS)\n")

    def test_the_sweep_labels_before_it_writes(self):
        assert not _named(grl.problems(), self.WHERE)

    def test_without_the_label_it_fails_naming_the_function(self, tmp_path):
        root = _copy_repo(tmp_path)
        _edit(root / "scripts" / "reconcile.py", self.LABEL, "")
        found = grl.problems(str(root))
        assert _named(found, self.WHERE, "epic-queued"), found

    def test_a_label_added_after_the_write_fails_too(self, tmp_path):
        root = _copy_repo(tmp_path)
        _edit(root / "scripts" / "reconcile.py", self.LABEL + "            linear_ops.cmd_comment(",
              "            linear_ops.cmd_comment(")
        _edit(root / "scripts" / "reconcile.py", self.MOVE, self.MOVE + self.LABEL)
        found = grl.problems(str(root))
        assert _named(found, self.WHERE, "epic-queued"), found

    def test_a_constant_that_names_another_label_fails_closed(self, tmp_path):
        root = _copy_repo(tmp_path)
        _edit(root / "scripts" / "epic_cap.py", 'QUEUED_LABEL = "epic-queued"',
              'QUEUED_LABEL = "epic-waiting"')
        found = grl.problems(str(root))
        assert _named(found, self.WHERE, "epic-queued"), found


@pytest.mark.usefixtures("declared_callers")
class TestTheAgentEscalationGate:
    #: Where `agent-task.yml#Report result to Linear`'s shell lives since
    #: DRE-5223: the step is one delegation line, and the check reads the
    #: script through it, so a weakened gate is planted here.
    REPORT_SCRIPT = Path("scripts") / "report_agent_result.sh"

    def test_the_build_run_s_escalation_must_post_the_question_first(self, tmp_path):
        import planner_score

        root = _copy_repo(tmp_path)
        _edit(root / self.REPORT_SCRIPT,
              planner_score.ESCALATION_RECEIPT_PREFIX, "The agent stopped")
        found = grl.problems(str(root))
        assert _named(found, "agent-task.yml#Report result to Linear",
                      "agent-escalation"), found

    RECEIPT_LINE = (
        'echo "🙋 The agent paused for a decision before building — it judged '
        'this needs your call rather than a guess."'
    )

    def test_a_receipt_left_only_as_a_whole_line_comment_fails(self, tmp_path):
        import planner_score

        root = _copy_repo(tmp_path)
        _edit(root / self.REPORT_SCRIPT, self.RECEIPT_LINE,
              f'# {planner_score.ESCALATION_RECEIPT_PREFIX}\n'
              '    echo "Status update"')
        found = grl.problems(str(root))
        assert _named(found, "agent-task.yml#Report result to Linear",
                      "agent-escalation"), found

    def test_a_receipt_left_only_as_a_trailing_comment_fails(self, tmp_path):
        import planner_score

        root = _copy_repo(tmp_path)
        _edit(root / self.REPORT_SCRIPT, self.RECEIPT_LINE,
              f'echo "Status update"  # {planner_score.ESCALATION_RECEIPT_PREFIX}')
        found = grl.problems(str(root))
        assert _named(found, "agent-task.yml#Report result to Linear",
                      "agent-escalation"), found

    def test_a_receipt_written_and_never_posted_fails(self, tmp_path):
        root = _copy_repo(tmp_path)
        _edit(root / self.REPORT_SCRIPT,
              'python3 .bureau-pipeline/scripts/linear_ops.py comment "$CARD" \\\n'
              '    --body-file="${RUNNER_TEMP:-/tmp}/escalation-comment.md"',
              'cat "${RUNNER_TEMP:-/tmp}/escalation-comment.md"')
        found = grl.problems(str(root))
        assert _named(found, "agent-task.yml#Report result to Linear",
                      "agent-escalation"), found

    def test_the_sweeps_review_cap_is_no_agent_escalation_site(self):
        # DRE-6181 parked a card whose review budget is spent in Green Light;
        # since DRE-9459 the sweep holds it In Review for the operator, so the
        # cap is neither a site nor a declared arrival, and a record declaring
        # it is refused like any other unknown site.
        unit = "reconcile.py#hand_review_nudge_to_person"
        assert not hasattr(grl, "REVIEW_CAP_SITE")
        assert unit not in {r["where"] for r in grl.arrivals()}
        assert unit not in {unit for _, unit in grl.green_light_writes()}
        record = {"kind": "agent-escalation", "writer": "reconcile.py",
                  "where": unit}
        found = grl._gate_problems(record, [], str(ROOT), grl.lane_name())
        assert len(found) == 1 and unit in found[0], found

    def test_the_sweeps_blocker_ask_is_an_agent_escalation_site(self):
        # DRE-6459: the sweep asks, in the one Green Light format, a blocker it
        # cannot act on — reached from the resolver and nowhere else.
        assert grl.BLOCKER_ASK_SITE == "blocker_ask.py#resolve"
        record = next(r for r in grl.arrivals() if r["where"] == grl.BLOCKER_ASK_SITE)
        assert record["kind"] == "agent-escalation"
        assert record["writer"] == "reconcile.py"
        assert record["callers"] == ["blocker_resolve.py#resolve_blocker"]
        assert grl.BLOCKER_ASK_SITE in {unit for _, unit in grl.green_light_writes()}
        assert grl._gate_problems(record, [], str(ROOT), grl.lane_name()) == []

    def test_the_sweeps_review_too_large_park_is_an_agent_escalation_site(self):
        # DRE-9328: the sweep parks a card whose pull request the critic
        # declined to review for size, with the question in the one Green
        # Light format — reached from the crashed-review pass and nowhere else.
        assert grl.REVIEW_TOO_LARGE_SITE == "reconcile.py#_report_review_too_large"
        record = next(r for r in grl.arrivals()
                      if r["where"] == grl.REVIEW_TOO_LARGE_SITE)
        assert record["kind"] == "agent-escalation"
        assert record["writer"] == "reconcile.py"
        assert record["card"] == "DRE-9328"
        assert record["callers"] == ["reconcile.py#recover_crashed_reviews"]
        assert grl.REVIEW_TOO_LARGE_SITE in {unit for _, unit in grl.green_light_writes()}
        assert grl._gate_problems(record, [], str(ROOT), grl.lane_name()) == []

    def test_the_blocker_ask_with_no_record_fails_by_location(self):
        contract = _contract()
        _entrance(contract)["arrivals"] = [
            r for r in _entrance(contract)["arrivals"]
            if r["where"] != grl.BLOCKER_ASK_SITE]
        found = grl.problems(contract=contract)
        assert _named(found, grl.BLOCKER_ASK_SITE,
                      "no arrival on its entrance declares it"), found

    def test_the_blocker_ask_with_a_second_caller_fails_by_caller(self, monkeypatch):
        contract = _contract()
        _stub_callers(monkeypatch, contract, extra={
            BLOCKER_ASK: ["scripts/reconcile.py#promote_ready"]})
        found = grl.problems(contract=contract)
        assert _named(found, "reconcile.py#promote_ready", grl.BLOCKER_ASK_SITE,
                      "does not declare"), found

    def test_the_python_agent_escalation_sites_are_pinned(self):
        record = {"kind": "agent-escalation", "where": "zz.py#ask"}
        found = grl._gate_problems(record, [], str(ROOT), grl.lane_name())
        assert len(found) == 1, found
        for site in (grl.CODE_OWNER_SITE, grl.BLOCKER_ASK_SITE,
                     grl.REVIEW_TOO_LARGE_SITE, *grl.AGENT_ESCALATION_STEPS):
            assert site in found[0], site
            assert grl._gate_problems({**record, "where": site}, [], str(ROOT),
                                      grl.lane_name()) == [], site

    def test_an_agent_escalation_anywhere_else_fails_by_word(self, tmp_path):
        root = _copy_repo(tmp_path)
        _workflow(root, "zz-esc.yml", (
            "      - name: Escalate\n"
            "        run: |\n"
            "          python3 .bureau-pipeline/scripts/linear_ops.py state \"$CARD\" "
            f"\"{grl.lane_name()}\"\n"
        ))
        contract = _contract()
        _entrance(contract)["arrivals"].append({
            "kind": "agent-escalation", "writer": "zz-esc.yml",
            "where": "zz-esc.yml#Escalate", "evidence": "x", "card": "DRE-0",
        })
        found = grl.problems(str(root), contract)
        assert _named(found, "zz-esc.yml#Escalate", "agent-escalation"), found


@pytest.mark.usefixtures("declared_callers")
class TestTheProofRunPark:
    """The proof run's park (DRE-5925): a press only the CEO can make parks the
    card in Green Light, from the result step of `proof-task.yml`. It is an
    `agent-escalation` row like the build run's, and its own gate is read off
    the step: the `🔬 proof-waiting` hold and the 🙋 escalation comment, both
    posted before the lane moves."""

    #: Where the result step's shell lives since DRE-6613: the step is one
    #: delegation line, and the check reads the script through it, so a
    #: weakened gate is planted here.
    REPORT_SCRIPT = Path("scripts") / "report_proof_result.sh"
    UNIT = "proof-task.yml#Report proof result to Linear"

    def test_the_park_is_discovered_and_declared(self):
        units = {unit for _, unit in grl.green_light_writes()}
        assert self.UNIT in units
        records = [r for r in grl.arrivals() if r["where"] == self.UNIT]
        assert [(r["kind"], r["writer"], r["card"]) for r in records] == [
            ("agent-escalation", "proof-task.yml", "DRE-5925")]
        assert grl.problems() == []

    def test_its_gate_is_the_proof_run_s_own(self):
        assert self.UNIT in grl.AGENT_ESCALATION_STEPS
        assert grl.AGENT_ESCALATION_STEPS[self.UNIT].startswith("🙋 The proof run")

    def test_an_undeclared_park_fails_by_location(self, tmp_path):
        root = _copy_repo(tmp_path)
        contract = _contract()
        _entrance(contract)["arrivals"] = [
            r for r in _entrance(contract)["arrivals"] if r["where"] != self.UNIT]
        found = grl.problems(str(root), contract)
        assert _named(found, self.UNIT, "no arrival on its entrance declares it"), found

    def test_a_park_without_the_hold_fails(self, tmp_path):
        root = _copy_repo(tmp_path)
        _edit(root / self.REPORT_SCRIPT, "linear_ops.py proof-waiting", "linear_ops.py comment")
        found = grl.problems(str(root))
        assert _named(found, self.UNIT, "agent-escalation", "proof-waiting"), found

    def test_a_park_without_the_question_fails(self, tmp_path):
        root = _copy_repo(tmp_path)
        _edit(root / self.REPORT_SCRIPT, grl.AGENT_ESCALATION_STEPS[self.UNIT],
              "The proof run stopped")
        found = grl.problems(str(root))
        assert _named(found, self.UNIT, "agent-escalation"), found


@pytest.mark.usefixtures("declared_callers")
class TestTheMedicPark:
    """The medic's park (DRE-7794): a diagnosis only a person can settle parks
    the card in Green Light from the `ask` step of `medic.yml`. It is an
    `agent-escalation` row like the proof run's, and its gate is read off the
    step's own shell: the 🙋 question, echoed and posted through
    `linear_ops.py comment`, before the lane moves."""

    MEDIC = Path(".github") / "workflows" / "medic.yml"
    UNIT = "medic.yml#Ask a person about the diagnosis"
    RECEIPT = "🙋 The medic diagnosed a failure only a person can settle"
    POST = ('python3 .bureau-pipeline/scripts/linear_ops.py comment "$TARGET" '
            '--body-file="$RUNNER_TEMP/medic-ask-comment.md"')

    def test_the_park_is_discovered_and_declared(self):
        assert self.UNIT in {unit for _, unit in grl.green_light_writes()}
        records = [r for r in grl.arrivals() if r["where"] == self.UNIT]
        assert [(r["kind"], r["writer"], r["card"]) for r in records] == [
            ("agent-escalation", "medic.yml", "DRE-7794")]
        assert grl.problems() == []

    def test_its_gate_is_the_medic_s_own_receipt(self):
        assert grl.MEDIC_PARK_STEP == self.UNIT
        assert grl.AGENT_ESCALATION_STEPS[self.UNIT] == self.RECEIPT

    def test_an_undeclared_park_fails_by_location(self, tmp_path):
        root = _copy_repo(tmp_path)
        contract = _contract()
        _entrance(contract)["arrivals"] = [
            r for r in _entrance(contract)["arrivals"] if r["where"] != self.UNIT]
        found = grl.problems(str(root), contract)
        assert _named(found, self.UNIT, "no arrival on its entrance declares it"), found

    def test_a_reworded_receipt_fails(self, tmp_path):
        root = _copy_repo(tmp_path)
        _edit(root / self.MEDIC, self.RECEIPT, "🙋 The medic has a question")
        found = grl.problems(str(root))
        assert _named(found, self.UNIT, "agent-escalation"), found

    def test_the_question_posted_after_the_move_fails(self, tmp_path):
        root = _copy_repo(tmp_path)
        path = root / self.MEDIC
        text = path.read_text(encoding="utf-8")
        assert self.POST in text
        # The post leaves its place and comes back after the move.
        text = text.replace(self.POST, "true", 1)
        move = 'echo "moved=$MOVED" >> "$GITHUB_OUTPUT"'
        at = text.index(move, text.index(self.UNIT.partition("#")[2]))
        indent = text[text.rindex("\n", 0, at) + 1:at]
        text = text[:at] + f"{self.POST}\n{indent}" + text[at:]
        path.write_text(text, encoding="utf-8")
        found = grl.problems(str(root))
        assert _named(found, self.UNIT, "agent-escalation"), found

    def test_another_medic_step_declared_agent_escalation_fails_by_word(self):
        record = {"kind": "agent-escalation", "writer": "medic.yml",
                  "where": "medic.yml#Send the card back to Planning",
                  "evidence": "x", "card": "DRE-0"}
        found = grl._gate_problems(record, [], str(ROOT), grl.lane_name())
        assert _named(found, "medic.yml#Send the card back to Planning",
                      "the only agent-escalation sites are", self.UNIT), found
