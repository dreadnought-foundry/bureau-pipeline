"""The lane contract is DATA, and everything else reads it (DRE-2726).

A contract written in English is not enforcement. `config/lane-contract.json`
declares, per lane, the entrance condition, the exit condition, the permitted
writers and the evidence that justifies occupancy — plus, per clause, the
`enforced_from` phase that says whether the harness may assert it yet.

These tests pin the three consumers named on the card:

  * the FILE itself — every live lane carries all four clauses, and every
    clause carries a phase the contract's own phase order knows;
  * the GUARD (`lane_scope.py`) — it derives its flow, its off-flow lanes and
    its rename aliases FROM the contract instead of carrying a second copy;
  * the SWEEP (`reconcile.py`) — its staleness windows come from the same file,
    so a lane's stall budget cannot drift from the lane's own declaration.

The lane cleanup is pinned here too, and it is now FINISHED (DRE-2818). `In
Design Review` and `In QA` were `retiring` entries — a different thing from a
lane, kept only while the board still carried the states. Linear has archived
both, so the entries are gone: a retiring entry whose state Linear already
dropped is the last copy of a lane that no longer exists, and the conformance
rule `board.retired_entry_is_deleted` failed on `main` until it was deleted.
"""

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")
os.environ.setdefault("GH_TOKEN", "x")

import lane_contract  # noqa: E402
import lane_scope  # noqa: E402
import reconcile  # noqa: E402


CONTRACT = os.path.join(
    os.path.dirname(__file__), "..", "config", "lane-contract.json"
)

# The board after the cleanup this card ships: thirteen states become eleven
# lanes. Written out ONCE, here, as the thing the tests below compare against —
# every other list in the pipeline is derived from the contract file.
# DRE-5320 made it twelve: `Hand-work`, the person-work lane after Todo.
# DRE-6740 made it thirteen: `Queued`, the queue that replaces Backlog.
# DRE-6753 made it twelve again: Backlog is retiring, no longer live.
# DRE-7129 made it eleven: Todo is retiring, replaced by In Progress.
LIVE_LANES = (
    "Intake",
    "Planning",
    "Green Light",
    "Queued",
    "Hand-work",
    "In Progress",
    "In Review",
    "Done",
    "Triage",
    "Canceled",
    "Duplicate",
)

# The two states DRE-2726 retired and DRE-2818 finished retiring. Spelled out
# HERE, in the test, because the contract no longer spells them anywhere — a
# scan keyed off the contract's own lane list could not find a name the contract
# has forgotten, and a vacuous green is how the next cleanup gets missed.
RETIRED_LANES = ("In Design Review", "In QA")

CLAUSE_KINDS = ("entrance", "exit", "writers", "evidence")


class TestTheFileExists:
    def test_the_contract_is_json_the_stdlib_can_read(self):
        # JSON, not YAML, on purpose: linear_ops.py imports lane_scope.py and
        # runs on every product repo's agent job with no pip install. A PyYAML
        # import there would be a new runtime dependency on the hot path.
        with open(CONTRACT, encoding="utf-8") as fh:
            doc = json.load(fh)
        assert doc["lanes"], "the contract declares no lanes"

    def test_every_live_lane_declares_all_four_clauses(self):
        for lane in lane_contract.lanes(status="live"):
            missing = [k for k in CLAUSE_KINDS if k not in lane["clauses"]]
            assert not missing, f"{lane['name']} is missing clause(s) {missing}"

    def test_every_clause_carries_an_enforced_from_phase(self):
        # The amendment's load-bearing field. Without it the harness either
        # fails red on the whole board for three phases, or silently asserts
        # only the subset that exists.
        order = lane_contract.phase_order()
        for clause in lane_contract.clauses():
            assert clause.enforced_from, f"{clause.id} carries no enforced_from"
            assert clause.enforced_from in order, (
                f"{clause.id} is enforced_from {clause.enforced_from!r}, which "
                f"is not one of the contract's phases {order}"
            )

    def test_every_clause_says_what_it_requires_in_english(self):
        for clause in lane_contract.clauses():
            assert clause.text.strip(), f"{clause.id} has no text"

    def test_the_current_phase_is_one_of_the_declared_phases(self):
        assert lane_contract.current_phase() in lane_contract.phase_order()

    def test_a_lanes_permitted_writers_are_readable_on_their_own(self):
        """DRE-2824: binding an actor to a lane needs the lane's OWN writer
        list, not the glossary of every writer anywhere. Reading it out of the
        clause dict at each call site is how a second copy starts."""
        # `agent-task.yml` joined the list on DRE-2859: it has parked a stated
        # blocker and a past-the-cap dead run in Backlog since long before the
        # contract existed, and nothing named it until a check that DISCOVERS
        # writers rather than listing them went looking
        # (tests/test_no_unplanned_ready_lane_writer.py). `hygiene.py` joined
        # it on DRE-5368: the hygiene agent returns a Triage card whose
        # mechanical defect it fixed, never to Todo (tests/test_hygiene.py).
        # `hand_work_migration.py` joined it on DRE-6227: the migration returns
        # a code card with a critic pass from Hand-work here, carrying a fresh
        # FLEET verdict, for the sweep to promote (DRE-6230).
        # The list moved to Queued with the lane (DRE-6740); the lane it
        # replaced is retiring and permits no writer (DRE-6753).
        assert lane_contract.lane_writers("Queued") == (
            "plan.yml", "mid_epic.py", "reconcile.py", "dead_run.py",
            "linear_ops.py", "agent-task.yml", "hygiene.py", "hand_work_migration.py",
        )
        # `reconcile.py` joined Canceled on DRE-3665: it cancels the card it
        # filed for a dependabot pull request when that pull request closes
        # unmerged. `groomer.py` joined it on DRE-4689, for the second class of
        # the same shape: the CEO agrees to a proposed cancellation card by
        # card and the drain records his decision
        # (tests/test_lane_contract_groomer_cancels.py). `plan.yml` joined it
        # on DRE-5242: a returned child of an epic is split into siblings
        # under its parent, and the planner cancels the original once they
        # are filed (tests/test_returned_child_split.py). `hygiene.py` joined
        # it on DRE-5368, for one class only: a childless card under a
        # Canceled or Duplicate parent (tests/test_hygiene.py).
        # `model-adoption.yml` joined it on DRE-6943, for one class only: the
        # record card of a daily adoption run that wrote nothing into the home
        # (tests/test_model_adoption_actions.py).
        assert lane_contract.lane_writers("Canceled") == (
            "operator", "reconcile.py", "groomer.py", "plan.yml", "hygiene.py",
            "model-adoption.yml",
            "delegated-acts.yml",  # DRE-9959: the groomer's cancel under a mandate
            "infra_approval.py",  # DRE-10155: a held or superseded delete question
        )

    def test_every_lanes_permitted_writers_are_defined_in_the_glossary(self):
        known = set(lane_contract.writers())
        for name in lane_contract.lane_names(status="live"):
            for writer in lane_contract.lane_writers(name):
                assert writer in known, f"{name} permits undefined writer {writer!r}"

    def test_an_unknown_lane_raises_rather_than_returning_no_writers(self):
        # An empty tuple would read as "this lane permits nobody", which is a
        # different and much quieter wrong answer than "there is no such lane".
        with pytest.raises(lane_contract.UnknownLane):
            lane_contract.lane_writers("Nowhere In Particular")

    def test_a_phase_at_or_before_the_current_one_has_shipped(self):
        order = lane_contract.phase_order()
        current = order.index(lane_contract.current_phase())
        for i, phase in enumerate(order):
            assert lane_contract.phase_has_shipped(phase) is (i <= current)


class TestLaneCleanup:
    def test_neither_retired_lane_is_a_live_lane(self):
        for name in RETIRED_LANES:
            assert name not in lane_contract.lane_names(status="live")

    def test_neither_retired_lane_is_carried_as_a_retiring_entry(self):
        # DRE-2818. The board half (agent-bureau's config/linear-workspace.json)
        # is done — Linear no longer has either state — so the entries were the
        # last copy of two lanes that do not exist. Keeping them is drift, and
        # the harness said so by rule id on every trunk commit. The retiring
        # entry left is the queue's old name (DRE-6753); the old start lane's
        # (DRE-7129) went with its board state (DRE-7660).
        retiring = lane_contract.lane_names(status="retiring")
        for name in RETIRED_LANES:
            assert name not in retiring
        assert retiring == ("Backlog",)

    def test_the_contract_file_spells_neither_name_anywhere(self):
        # Not just the entries. The rationale prose named them too, and a grep
        # of this file is how the next reader decides whether a lane exists.
        text = open(CONTRACT, encoding="utf-8").read()
        for name in RETIRED_LANES:
            assert name not in text, (
                f"config/lane-contract.json still names {name!r}, which Linear "
                "no longer has"
            )

    def test_the_eleven_live_lanes_are_exactly_the_board(self):
        assert set(lane_contract.lane_names(status="live")) == set(LIVE_LANES)

    def test_the_merged_lane_keeps_the_longer_stall_window(self):
        # In QA had 120 minutes, In Review 60. The fold keeps 120 — a shorter
        # window on the merged lane would re-nudge reviews that are simply
        # still running.
        assert lane_contract.stale_minutes()["In Review"] == 120


class TestTheGuardReadsTheFile:
    """`lane_scope.py` is the guard's copy of the rules — it must not be one."""

    def test_the_flow_is_the_contracts_flow_in_the_contracts_order(self):
        flow = tuple(
            l["name"]
            for l in lane_contract.lanes(status="live")
            if l["segment"] in ("planning", "work")
        )
        assert lane_scope.LANE_FLOW == flow

    def test_off_flow_lanes_and_their_reasons_come_from_the_contract(self):
        expected = {
            l["name"]: l["off_flow_reason"]
            for l in lane_contract.lanes(status="live")
            if l["segment"] == "off-flow"
        }
        assert lane_scope.OFF_FLOW == expected

    def test_the_rename_aliases_come_from_the_contract(self):
        assert lane_scope.LANE_ALIASES == lane_contract.aliases()

    def test_planning_exit_is_named_by_the_contract(self):
        assert lane_scope.PLANNING_EXIT_FROM == lane_contract.planning_exit()[0]
        assert lane_scope.PLANNING_EXIT_TO == lane_contract.planning_exit()[1]

    def test_the_guard_carries_no_second_copy_of_the_lane_names(self):
        # The whole point of the card: the document and the enforcement are one
        # object. A lane name spelled out in the guard's source is a second
        # copy, and a second copy drifts.
        source = open(
            os.path.join(os.path.dirname(__file__), "..", "scripts", "lane_scope.py"),
            encoding="utf-8",
        ).read()
        code = "\n".join(
            line for line in source.splitlines() if not line.lstrip().startswith("#")
        )
        # The docstring is prose ABOUT the boundary and may name it; the code
        # below must not enumerate lanes.
        body = code.split('"""', 2)[-1]
        for name in ("Intake", "Backlog", "Todo", "In Progress", "Done", "Triage"):
            assert f'"{name}"' not in body, (
                f"lane_scope.py still hardcodes {name!r} — it must read the "
                "contract file instead"
            )


class TestTheSweepReadsTheFile:
    def test_stale_windows_come_from_the_contract(self):
        assert reconcile.STALE_MINUTES == lane_contract.stale_minutes()

    def test_the_sweep_no_longer_knows_the_folded_lane(self):
        assert "In QA" not in reconcile.STALE_MINUTES
        assert "In QA" not in reconcile.SWEEP_STATES

    def test_every_swept_state_is_a_live_lane(self):
        for state in reconcile.SWEEP_STATES:
            assert state in lane_contract.lane_names(status="live")


class TestLoaderRefusesToGuess:
    def test_an_unknown_lane_raises_rather_than_defaulting(self):
        with pytest.raises(lane_contract.UnknownLane):
            lane_contract.lane("In Design Review", status="live")

    def test_a_contract_with_a_clause_missing_enforced_from_is_rejected(self, tmp_path):
        doc = json.loads(open(CONTRACT, encoding="utf-8").read())
        doc["lanes"][0]["clauses"]["entrance"].pop("enforced_from")
        broken = tmp_path / "lane-contract.json"
        broken.write_text(json.dumps(doc), encoding="utf-8")
        with pytest.raises(lane_contract.ContractError):
            lane_contract.load(str(broken))


class TestTheQueueLanes:
    """DRE-6741: the switch the Backlog → Queued cutover turns on. A READER
    tests membership in `QUEUE_LANES`; a WRITER writes `QUEUE_LANE`. The first
    is read off the alias, the second off the planning exit, so the readers
    read both names from the day the alias lands and no writer moved until
    DRE-6742 moved the planning exit."""

    def fixture(self, **planning_exit):
        doc = json.loads(open(CONTRACT, encoding="utf-8").read())
        doc["planning_exit"].update(planning_exit)
        return doc

    def test_backlog_is_an_alias_for_queued(self):
        assert lane_contract.aliases()["Backlog"] == "Queued"

    def test_the_alias_line_carries_its_shim_marker(self):
        lines = [
            line for line in open(CONTRACT, encoding="utf-8").read().splitlines()
            if '"from": "Backlog"' in line
        ]
        assert len(lines) == 1
        assert '"to": "Queued"' in lines[0]
        assert "lane-rename-shim DRE-4125" in lines[0]

    def test_the_planning_exit_lands_in_queued(self):
        assert lane_contract.planning_exit() == ("Green Light", "Queued")

    def test_the_new_name_is_live_and_the_old_one_retiring(self):
        # DRE-6753: the old name stays on the board and in the alias, so a
        # reader still resolves it, but it is no longer a lane anybody writes.
        assert lane_contract.lane("Queued")["status"] == "live"
        assert lane_contract.lane("Backlog", status="retiring")["replaced_by"] == "Queued"
        assert "Backlog" not in lane_contract.lane_names()

    def test_queue_lanes_reads_queued_then_every_name_aliased_to_it(self):
        assert lane_contract.queue_lanes() == ("Queued", "Backlog")
        assert lane_contract.QUEUE_LANES == ("Queued", "Backlog")

    def test_queue_lanes_is_derived_from_the_alias(self):
        doc = self.fixture()
        doc["aliases"]["entries"] = [
            entry for entry in doc["aliases"]["entries"] if entry["to"] != "Queued"
        ]
        assert lane_contract.queue_lanes(doc) == ("Queued",)

    def test_queue_lanes_ignores_an_alias_for_another_lane(self):
        assert "Plan " + "Review" not in lane_contract.QUEUE_LANES

    def test_queue_lane_is_the_planning_exit(self):
        assert lane_contract.queue_lane() == lane_contract.planning_exit()[1]
        assert lane_contract.QUEUE_LANE == "Queued"

    def test_queue_lane_follows_the_planning_exit_when_it_moves(self):
        assert lane_contract.queue_lane(self.fixture(to="Backlog")) == "Backlog"

    def test_the_queue_lane_is_always_one_of_the_queue_lanes(self):
        assert lane_contract.QUEUE_LANE in lane_contract.QUEUE_LANES
        doc = self.fixture(to="Queued")
        assert lane_contract.queue_lane(doc) in lane_contract.queue_lanes(doc)

    def test_todo_left_the_contract_and_the_start_lanes_with_it(self):
        # DRE-7105 declared what replaces it; DRE-7129 set it retiring. It was
        # a start lane until its entry was deleted (DRE-7660).
        with pytest.raises(lane_contract.UnknownLane):
            lane_contract.lane("Todo", status="retiring")
        assert lane_contract.START_LANES == (lane_contract.DISPATCH_LANE,)

    def test_the_offline_check_passes(self):
        report = lane_contract.check(vocabulary=lane_contract.pipeline_vocabulary())
        board_rules = {
            f.clause_id for f in report.failures() if f.clause_id.startswith("board.")
        }
        assert {f.clause_id for f in report.failures()} == board_rules


class TestTheContractScriptsNameNoRetiringLane:
    """DRE-6741: `_scan_python` reads every string constant, docstrings
    included, so the two scripts that carry the contract say Queued."""

    @pytest.mark.parametrize("script", ["lane_contract.py", "lane_scope.py"])
    def test_no_string_constant_names_backlog(self, script):
        path = os.path.join(os.path.dirname(__file__), "..", "scripts", script)
        assert lane_contract._scan_python(path, ["Backlog"]) == set()

    def test_the_scan_would_see_a_docstring(self, tmp_path):
        probe = tmp_path / "probe.py"
        probe.write_text('"""Cards wait in Backlog."""\n', encoding="utf-8")
        assert lane_contract._scan_python(str(probe), ["Backlog"]) == {"Backlog"}
