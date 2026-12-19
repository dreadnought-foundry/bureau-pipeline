"""Every Green Light row is a declared arrival (DRE-5282, epic DRE-5268).

`scripts/green_light_rows.py check` proves, the way `ready_lane_writers.py
check` proves its absence for the ready-work lanes, that every write the
pipeline makes into Green Light is one of the arrivals the lane contract
declares on that lane's entrance: a plan both critics passed, the planner's
business question, a build's escalation to a person, or (while the CEO's
acceptance of kind (c) stands) an approved epic queued under the cap.

Discovery is not re-proved here. `ready_lane_writers.writes()` finds the write
sites and `lane_callers.callers_of()` finds the callers of a lane-writing
function; their own suites prove them (`tests/test_no_unplanned_ready_lane_writer.py`,
`tests/test_lane_callers.py`). What is proved is the reconciliation, in two
files (DRE-10743):

* THIS FILE, the half that reads the repository and the records:
  the repository itself, which passes, with the callers found exactly the
  ones the contract declares on all three function records; the caller rules
  with `lane_callers.callers_of` STUBBED, so a borrowed write (the DRE-4124
  stall exit reached Green Light through `planning_escalation.escalate`) is
  named by its caller; the arrival records themselves; unreadable
  destinations; and the three asking sites (the epic-growth question, the
  deferred release, the infra delete question);
* `tests/test_green_light_row_gates.py`, the other half: the site rules on
  THROWAWAY COPIES of the repository (scripts, workflows and config), so a new
  writer, a weakened gate or a reconcile.py write is added where the check
  actually reads and watched being named.

The two were one file until DRE-10743. It had grown to about 16 minutes on the
runner, and `scripts/unit_test_parts.py` never splits a file, so no number of
unit-test parts could put the heaviest part under it. Every test moved
verbatim; the helpers both halves use live in `tests/green_light_rows_helpers.py`.

Run: cd bureau-pipeline && python3 -m pytest tests/test_green_light_rows.py -v
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

# The shared helpers set the environment `reconcile` reads at import and put
# `scripts/` on the path, so they are imported before any script module.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from green_light_rows_helpers import (  # noqa: E402
    ROOT,
    UNREAD_AT_9EDF221,
    PASSED_STEP,
    _contract,
    _entrance,
    _copy_repo,
    _edit,
    _named,
    _declared,
    _stub_callers,
    ESCALATE,
    CMD_EXIT,
    PARK,
    EPIC_GROWTH,
    BLOCKER_ASK,
    RELEASED_EPIC,
    DEFERRAL,
    REVIEW_TOO_LARGE,
    INFRA_QUESTION,
    declared_callers,  # noqa: F401 — a fixture, found by name
)
import green_light_rows as grl  # noqa: E402
import lane_callers  # noqa: E402
import lane_contract  # noqa: E402
import ready_lane_writers as rlw  # noqa: E402


# --------------------------------------------------------------------------- #
# the repository passes                                                        #
# --------------------------------------------------------------------------- #


class TestTheRepositoryPasses:
    def test_the_check_finds_no_problem(self):
        assert grl.problems() == []

    def test_the_cli_exits_zero_and_lists_every_write_with_its_kind(self):
        lines = []
        assert grl.run_check(out=lines.append) == 0
        found = grl.green_light_writes()
        assert found, "the discovery found no Green Light write at all"
        kinds = {r["where"]: r["kind"] for r in grl.arrivals()}
        for write, unit in found:
            assert any(unit in line and kinds[unit] in line and write.where in line
                       for line in lines), (unit, lines)
        summary = [line for line in lines if "write(s) into Green Light discovered" in line]
        assert len(summary) == 1, lines
        assert f"{len(found)} write(s) into Green Light discovered" in summary[0]
        assert f"{len(grl.arrivals())} arrival(s) declared" in summary[0]
        assert summary[0].rstrip().endswith("0 problem(s)")

    def test_the_lane_is_read_off_the_contract(self):
        # The one live lane whose entrance declares its arrivals.
        assert grl.lane_name() == "Green Light"
        contract = _contract()
        for lane in contract["lanes"]:
            if lane.get("name") == "Green Light":
                lane["name"] = "Decisions"
        assert grl.lane_name(contract) == "Decisions"

    def test_every_discovered_write_sits_at_a_declared_arrival(self):
        wheres = {r["where"] for r in grl.arrivals()}
        units = {unit for _, unit in grl.green_light_writes()}
        assert units <= wheres, units - wheres
        # The five sites the contract declares, each found as a write.
        assert units == wheres

    def test_a_kind_with_no_record_and_no_write_is_not_a_problem(self):
        # `weekly-report` is in the vocabulary, and its write site lives in
        # agent-bureau, so this repository declares no record for it.
        assert "weekly-report" in grl.kinds()
        assert not [r for r in grl.arrivals() if r["kind"] == "weekly-report"]
        assert grl.problems() == []

    def test_the_queued_epic_is_declared_with_the_write_it_lands(self):
        # DRE-5136 declared kind (c)'s record in the pull request that added
        # its write: the route step's queue answer. DRE-6618 added the sweep's
        # for an approved epic a blocker released, the same way.
        queued = [r for r in grl.arrivals() if r["kind"] == "queued-epic"]
        assert [r["where"] for r in queued] == [
            "plan.yml#Route — plan or activate",
            "reconcile.py#ask_cap_for_released_epic",
        ]
        units = {unit for _, unit in grl.green_light_writes()}
        assert "plan.yml#Route — plan or activate" in units
        assert "reconcile.py#ask_cap_for_released_epic" in units

    def test_the_callers_found_are_exactly_the_ones_declared(self):
        contract = _contract()
        declared = _declared(contract)
        # DRE-9459: the review cap writes no Green Light, so it is no caller.
        assert set(declared) == {ESCALATE, CMD_EXIT, PARK, EPIC_GROWTH,
                                 BLOCKER_ASK, RELEASED_EPIC, DEFERRAL,
                                 REVIEW_TOO_LARGE, INFRA_QUESTION}
        # The cause park writes no lane since DRE-6837, so it has no record.
        # The Triage repair's question is the eighth caller of the escalation
        # (DRE-7178). The operator agent's apply was the ninth (DRE-8746) until
        # DRE-9730 removed it with the model path.
        counts = {ESCALATE: 8, CMD_EXIT: 2, PARK: 2, EPIC_GROWTH: 1,
                  BLOCKER_ASK: 1, RELEASED_EPIC: 1, DEFERRAL: 1,
                  REVIEW_TOO_LARGE: 1, INFRA_QUESTION: 1}
        for (module, function), callers in declared.items():
            report = lane_callers.callers_of(module, function, str(ROOT))
            assert report.unread == frozenset(), (module, report.unread)
            found = {grl.short_unit(c) for c in report.callers}
            assert found == set(callers), (module, function, found ^ set(callers))
            assert len(found) == counts[(module, function)]

    def test_no_destination_is_unread(self):
        unread = [w for w in rlw.writes() if w.lane is None]
        assert unread == [], (
            "ready_lane_writers.writes() could not read these destinations, and "
            "any one of them could be Green Light. At 9edf221, before DRE-5286 "
            "published reconcile.destinations(), the unread sites were "
            + "; ".join(UNREAD_AT_9EDF221)
            + f". Found now: {unread}"
        )

    def test_the_bare_cli_exits_zero_from_a_terminal_with_no_repo_set(self):
        # `reconcile` reads REPO at import; the CLI supplies a placeholder so
        # its pure `destinations()` is read rather than six sites coming back
        # unread from a bare terminal.
        env = {k: v for k, v in os.environ.items() if k != "REPO"}
        done = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "green_light_rows.py"), "check"],
            cwd=ROOT, env=env, capture_output=True, text=True, timeout=300,
        )
        assert done.returncode == 0, done.stdout + done.stderr
        assert "0 problem(s)" in done.stdout

    def test_the_unseen_writers_are_reported_as_the_sibling_reads_them(self, monkeypatch):
        monkeypatch.setattr(rlw, "unseen_writers", lambda contract=None: ("operator", "relay"))
        lines = []
        grl.run_check(out=lines.append)
        assert any(line.strip() == "not checkable from here: operator, relay"
                   for line in lines), lines


# --------------------------------------------------------------------------- #
# each site's own gate is read, not trusted                                    #
# --------------------------------------------------------------------------- #


@pytest.mark.usefixtures("declared_callers")
class TestTheEpicGrowthQuestion:
    """The sweep's question about an epic grown past the size the CEO approved
    (DRE-6414): a `no-code` card of its own, created in Green Light by one
    function and no other."""

    UNIT = "reconcile.py#ask_epic_growth_question"

    def test_the_site_is_discovered_and_declared_as_its_own_kind(self):
        assert grl.EPIC_GROWTH_SITE == self.UNIT
        assert "epic-growth" in grl.kinds()
        records = [r for r in grl.arrivals() if r["kind"] == "epic-growth"]
        assert [(r["where"], r["writer"], r["card"], r["callers"]) for r in records] == [
            (self.UNIT, "reconcile.py", "DRE-6414", ["reconcile.py#report_epic_growth"])]
        assert self.UNIT in {unit for _, unit in grl.green_light_writes()}
        assert grl._gate_problems(records[0], [], str(ROOT), grl.lane_name()) == []

    def test_an_epic_growth_row_anywhere_else_fails_by_word(self):
        contract = _contract()
        _entrance(contract)["arrivals"].append({
            "kind": "epic-growth", "writer": "reconcile.py",
            "where": "reconcile.py#flag_stalled_planning", "evidence": "x",
            "card": "DRE-0",
        })
        found = grl.problems(contract=contract)
        assert _named(found, "reconcile.py#flag_stalled_planning", "epic-growth",
                      self.UNIT), found

    def test_an_undeclared_question_fails_by_location(self, tmp_path):
        root = _copy_repo(tmp_path)
        contract = _contract()
        _entrance(contract)["arrivals"] = [
            r for r in _entrance(contract)["arrivals"] if r["where"] != self.UNIT]
        found = grl.problems(str(root), contract)
        assert _named(found, self.UNIT, "no arrival on its entrance declares it"), found


@pytest.mark.usefixtures("declared_callers")
class TestTheDeferredRelease:
    """A release the train deferred (DRE-5234): the train files one `no-code`
    card of its own in Green Light, from one function and no other. DRE-5235
    landed the site and its record together; the tests below that need a
    record elsewhere hand the check one themselves."""

    UNIT = "release_deferral.py#file_deferral"

    def _record(self, where: str) -> dict:
        return {"kind": "deferred-release", "writer": "release-train.yml",
                "where": where, "evidence": "x", "card": "DRE-0"}

    def test_the_kind_is_declared_with_its_one_record_at_the_site(self):
        assert grl.DEFERRED_RELEASE_SITE == self.UNIT
        assert "deferred-release" in grl.kinds()
        records = [r for r in grl.arrivals() if r["kind"] == "deferred-release"]
        assert [(r["where"], r["writer"], r["card"]) for r in records] == [
            (self.UNIT, "release-train.yml", "DRE-5235")]
        assert records[0]["callers"] == ["release_deferral.py#_deferred"]

    def test_a_deferred_release_row_anywhere_else_fails_naming_the_site(self):
        contract = _contract()
        _entrance(contract)["arrivals"].append(
            self._record("release_train.py#run_surface"))
        found = grl.problems(contract=contract)
        site = _named(found, grl.DEFERRED_RELEASE_SITE)
        assert len(site) == 1, found
        assert _named(site, "release_train.py#run_surface", "deferred-release"), site

    def test_a_deferred_release_row_at_the_site_raises_no_site_problem(self):
        contract = _contract()
        _entrance(contract)["arrivals"].append(self._record(self.UNIT))
        found = grl.problems(contract=contract)
        assert _named(found, "is declared a 'deferred-release' arrival") == [], found
        assert grl._gate_problems(self._record(self.UNIT), [], str(ROOT),
                                  grl.lane_name()) == []

    def test_the_contract_names_the_kind_and_the_train_as_its_writer(self):
        green = lane_contract.lane(grl.lane_name())["clauses"]
        text = green["entrance"]["text"]
        assert text.startswith("Eight kinds of row, and no other")
        for needle in ("(g) The release train deferred a surface",
                       "RELEASE ROLLED BACK:", "RELEASE BROKEN:",
                       "release deferred — <first 80 characters of the reason>",
                       "`Released as <tag>`", "approval of DRE-5234"):
            assert needle in text, needle
        assert "release-train.yml" in green["writers"]["who"]
        assert "DRE-5234" in green["writers"]["text"]
        done = lane_contract.lane("Done")["clauses"]
        assert "release-train.yml" in done["writers"]["who"]
        assert "`Released as <tag>` comment (DRE-5234)" in done["entrance"]["text"]
        assert "the verified tag its `Released as <tag>` comment names" in (
            done["evidence"]["text"])

    def test_the_glossary_no_longer_says_the_train_moves_no_card(self):
        writers = lane_contract.load()["writers"]
        what = writers["release-train.yml"]["what"]
        assert "it moves no card" not in what
        assert "straight into Green Light" in what and "closes that card Done" in what
        readme = " ".join(writers["_readme"])
        assert "`release-train.yml` is one" not in readme
        assert "until DRE-5234 made it a writer of Green Light and Done" in readme
        # The glossary renders; its `_readme` prose does not.
        rendered = (ROOT / "docs" / "lane-contract.md").read_text(encoding="utf-8")
        assert "closes that card Done when the surface next cuts a verified tag" in rendered
        assert "it moves no card, and is here as the actor" not in rendered


@pytest.mark.usefixtures("declared_callers")
class TestTheInfraDeleteQuestion:
    """The delete an infrastructure deploy stops for (DRE-10165, epic
    DRE-10145): asked on a `no-code` card of its own in Green Light, never on
    the release train's deferral card, which is a notice (kind (g))."""

    UNIT = "infra_question.py#ask"

    def _green(self) -> dict:
        return lane_contract.lane(grl.lane_name())["clauses"]

    def test_the_kind_is_declared_with_its_one_record_at_the_site(self):
        assert "infra-delete-question" in grl.kinds()
        records = [r for r in grl.arrivals() if r["kind"] == "infra-delete-question"]
        assert [(r["where"], r["writer"], r["card"], r["callers"]) for r in records] == [
            (self.UNIT, "infra-deploy.yml", "DRE-10165", ["infra_deploy.py#ask_on_stop"])]
        assert self.UNIT in {unit for _, unit in grl.green_light_writes()}
        assert grl._gate_problems(records[0], [], str(ROOT), grl.lane_name()) == []

    def test_the_entrance_names_kind_h(self):
        text = self._green()["entrance"]["text"]
        assert text.startswith("Eight kinds of row, and no other")
        assert "Seven kinds" not in text
        for needle in ("(h) The shared infrastructure deploy stopped",
                       "<repo>: <surface> infrastructure delete waits for the CEO — "
                       "<k> resource(s)",
                       "`🛑 infra-delete-question: <surface> at <short sha> · base=<tag> · "
                       "fingerprint=<fingerprint>`",
                       "no `escalation-choices` block",
                       "`deploy`, `yes`, `approve` or `approved`",
                       "`hold`, `no` or `wait`",
                       "surface, base tag and fingerprint",
                       "leave it in Green Light",
                       "reads held", "DRE-10165"):
            assert needle in text, needle

    def test_kind_g_says_an_infrastructure_deferral_stays_a_notice(self):
        text = self._green()["entrance"]["text"]
        g = text[text.index("(g) The release train"):text.index("(h) The shared")]
        for needle in ("declares `infra` (DRE-10145)", "`agent:ops`, without `needs-human`",
                       "tells no one to run anything", "(DRE-10151)",
                       "`🚀 infra-deploy-started:`", "`🛑 infra-deploy-asked:`",
                       "`❌ infra-deploy-failed:`", "the card stays a notice",
                       "The question itself is never on it"):
            assert needle in g, needle

    def test_the_exit_names_kind_h_s_three_ways_out(self):
        text = self._green()["exit"]["text"]
        for needle in ("A delete question (kind (h))", "`Released as <tag>`",
                       "`infra-deploy.yml`", "Canceled", "DRE-10155", "DRE-10150",
                       "answered `deploy`"):
            assert needle in text, needle

    def test_the_rendered_contract_carries_it(self):
        rendered = (ROOT / "docs" / "lane-contract.md").read_text(encoding="utf-8")
        assert "Eight kinds of row, and no other" in rendered
        assert "(h) The shared infrastructure deploy stopped" in rendered
        assert "infra-deploy.yml" in rendered


# --------------------------------------------------------------------------- #
# the records themselves                                                       #
# --------------------------------------------------------------------------- #


@pytest.mark.usefixtures("declared_callers")
class TestTheRecords:
    def test_an_arrival_whose_site_is_gone_fails_by_name(self):
        contract = _contract()
        _entrance(contract)["arrivals"].append({
            "kind": "passed-plan", "writer": "plan.yml",
            "where": "plan.yml#A step nobody wrote", "evidence": "x", "card": "DRE-0",
        })
        found = grl.problems(contract=contract)
        # Named once, by name: a gate read off a step that is not there would
        # only repeat it.
        assert len(_named(found, "plan.yml#A step nobody wrote")) == 1, found

    def test_a_kind_outside_the_vocabulary_fails_by_word(self):
        contract = _contract()
        for record in _entrance(contract)["arrivals"]:
            if record["where"] == f"plan.yml#{PASSED_STEP}":
                record["kind"] = "look-again"
        found = grl.problems(contract=contract)
        assert _named(found, "'look-again'", f"plan.yml#{PASSED_STEP}", "vocabulary"), found

    def test_a_question_record_that_is_not_the_planner_s_escalate_fails_by_word(self):
        contract = _contract()
        _entrance(contract)["arrivals"].append({
            "kind": "question", "writer": "reconcile.py",
            "where": "reconcile.py#flag_stalled_planning", "evidence": "x", "card": "DRE-4124",
        })
        found = grl.problems(contract=contract)
        assert _named(found, "reconcile.py#flag_stalled_planning", "question",
                      "planning_escalation.py#escalate"), found


# --------------------------------------------------------------------------- #
# unreadable destinations are problems, never passed                           #
# --------------------------------------------------------------------------- #


@pytest.mark.usefixtures("declared_callers")
class TestUnreadDestinations:
    def test_without_reconcile_s_destinations_every_unread_site_is_a_problem(
            self, tmp_path, monkeypatch):
        import reconcile

        root = _copy_repo(tmp_path)
        path = root / "scripts" / "reconcile.py"
        text = path.read_text(encoding="utf-8")
        assert "\ndef destinations(" in text
        path.write_text(text.replace("\ndef destinations(", "\ndef _was_destinations(", 1),
                        encoding="utf-8")
        # `writes()` reads the hook off the imported module, so the import must
        # say what the copy says.
        monkeypatch.delattr(reconcile, rlw.DESTINATIONS_HOOK)
        unread = sorted({w.where for w in rlw.writes(str(root)) if w.lane is None})
        assert len(unread) >= 6, unread
        assert all(w.startswith("scripts/reconcile.py:") for w in unread), unread
        found = grl.problems(str(root))
        for where in unread:
            assert len(_named(found, where, "destinations()")) == 1, (where, found)
        assert grl.run_check(str(root), out=lambda _l: None) == 1

    def test_an_unread_write_from_a_writer_permitted_everywhere_is_still_reported(
            self, tmp_path):
        # agent-task.yml is permitted in the fleet's ready-work lanes (Queued
        # and In Progress since the old start lane began retiring, DRE-7129),
        # which is exactly the
        # writer the sibling check skips when it
        # cannot read the destination. (Hand-work joined the ready lanes with
        # DRE-5321 and is a person's lane, so the build run is not its writer.)
        # Green Light is not a ready-work lane, so that escape does not carry
        # here.
        assert "agent-task.yml" in set.intersection(
            *[set(lane_contract.lane_writers(n)) for n in ("Queued", "In Progress")])
        root = _copy_repo(tmp_path)
        _edit(root / ".github" / "workflows" / "agent-task.yml",
              "      - name: Report result to Linear\n",
              "      - name: Park somewhere computed\n"
              "        run: |\n"
              "          python3 .bureau-pipeline/scripts/linear_ops.py state \"$CARD\" \"$WHERE\"\n"
              "      - name: Report result to Linear\n")
        found = grl.problems(str(root))
        assert _named(found, "agent-task.yml", "$WHERE", "destinations()"), found


# --------------------------------------------------------------------------- #
# callers: a borrowed write is attributed to its caller                        #
# --------------------------------------------------------------------------- #


class TestCallers:
    def test_the_stubbed_declared_answers_pass_and_all_three_are_asked(self, monkeypatch):
        contract = _contract()
        asked = _stub_callers(monkeypatch, contract)
        assert grl.problems(contract=contract) == []
        assert {ESCALATE, CMD_EXIT, PARK} <= set(asked)

    def test_the_sweep_calling_escalate_fails_by_caller(self, monkeypatch):
        contract = _contract()
        _stub_callers(monkeypatch, contract, extra={
            ESCALATE: ["scripts/reconcile.py#escalate_out_of_planning"]})
        found = grl.problems(contract=contract)
        assert _named(found, "reconcile.py#escalate_out_of_planning",
                      "planning_escalation.py#escalate", "does not declare"), found
        lines = []
        assert grl.run_check(contract=contract, out=lines.append) == 1

    def test_an_undeclared_workflow_step_fails_naming_the_step(self, monkeypatch):
        contract = _contract()
        _stub_callers(monkeypatch, contract, extra={
            ESCALATE: [".github/workflows/plan.yml#Look again — re-run the critic"]})
        found = grl.problems(contract=contract)
        assert _named(found, "plan.yml#Look again — re-run the critic",
                      "planning_escalation.py#escalate"), found

    def test_a_declared_caller_that_is_gone_fails_by_name(self, monkeypatch):
        contract = _contract()
        _stub_callers(monkeypatch, contract, missing={
            PARK: ["scripts/code_owner_hold.py#_cmd_hold"]})
        found = grl.problems(contract=contract)
        assert _named(found, "code_owner_hold.py#_cmd_hold", "code_owner_hold.py#park",
                      "no longer"), found

    def test_an_unread_module_is_a_problem_naming_it(self, monkeypatch):
        contract = _contract()
        _stub_callers(monkeypatch, contract, unread={
            ESCALATE: ["scripts/planning_escalation.py"]})
        found = grl.problems(contract=contract)
        assert _named(found, "scripts/planning_escalation.py", "could not"), found

    def test_one_hop_a_handler_s_steps_are_never_on_escalate_s_record(self, monkeypatch):
        # A step running `planning_route.py exit` reaches escalate through
        # _cmd_exit. Put it on escalate's answer and it is an undeclared caller
        # THERE: the hop is applied, never flattened.
        contract = _contract()
        _stub_callers(monkeypatch, contract, extra={
            ESCALATE: [".github/workflows/plan.yml#Roll-up route — hand off"]})
        found = grl.problems(contract=contract)
        assert _named(found, "plan.yml#Roll-up route — hand off",
                      "planning_escalation.py#escalate", "does not declare"), found

    def test_one_hop_a_handler_s_steps_are_reconciled_on_its_own_record(self, monkeypatch):
        contract = _contract()
        _stub_callers(monkeypatch, contract, missing={
            CMD_EXIT: [".github/workflows/plan.yml#One-off route — checked on the way out"]})
        found = grl.problems(contract=contract)
        assert _named(found, "plan.yml#One-off route — checked on the way out",
                      "planning_route.py#_cmd_exit", "no longer"), found
        assert not _named(found, "planning_escalation.py#escalate")
