"""RED-first tests: every act in the registry declares its cadence (DRE-3298).

The One River row's pulse and its journey-bar sweep are both switched on by ONE
derived verdict, `deriveLiveness` (DRE-2852): a recent act, INSIDE THAT ACT'S
DECLARED CADENCE. The verdict has two inputs and the pipeline supplies neither
yet. This is the first — the cadence — and without it the console cannot tell a
card that is working from a card that died forty minutes ago, so every row reads
`unknown` and nothing on the river moves.

Two new fields per act, and nothing else:

  * `cadence_s` — the longest silence, in seconds, after which this act's work
    should be read as stuck. A positive integer, or `null` when nothing is
    expected to follow. `null` is a DECLARATION, not an omission: the console
    renders it as "parked", never as "overdue".
  * `cadence_why` — one sentence saying where the number comes from. A number
    nobody can explain is a guess wearing a data type, so every one of them is
    read off something that already runs in this repo and the test below proves
    the sentence names a file that exists.

THE RULE IS MECHANICAL, and it is pinned here rather than remembered: an act
whose declared `state` is `dispatched` has a run coming back and takes that
run's own job timeout; every other act hands the work to a person, and a person
has no declared bound, so it declares `null`. Nothing is invented and nothing is
defaulted.

WHAT MUST NOT CHANGE. The trailer grammar carries no cadence and receipt bodies
are byte-identical — the DRE-2825 warning stands, and the tests here pin it from
this side too: the tags are live idempotency keys and per-sha budget counters,
so a receipt whose body moved by one byte is a budget that re-arms from zero.

Run: cd bureau-pipeline && python3 -m pytest tests/test_act_cadence.py -v
"""
from __future__ import annotations

import copy
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")
os.environ.setdefault("REPO_SLUG", "bureau-pipeline")
os.environ.setdefault("GH_TOKEN", "x")

import pipeline_act  # noqa: E402

# A repo-relative path as a sentence would spell one. Deliberately narrow: the
# point is to catch a `cadence_why` that gestures at "the workflow timeout"
# without naming which, so a reader can go and check the number themselves.
# The leading dot is admitted on purpose — every workflow this repo declares
# lives under `.github/`, and a class that excluded it would silently match
# `github/workflows/qa-review.yml`, which is not a path that exists.
_PATH = re.compile(r"[A-Za-z0-9_.][A-Za-z0-9_./-]*\.(?:yml|yaml|py|json|md)")

# The state that means a run was dispatched and is expected to report back —
# the one state that reads its bound off a workflow's own job timeout.
_DISPATCHED = "dispatched"

# The kind added by DRE-3389: an act that says the ordinary work is still
# moving. It leaves the work `unchanged` and still declares a number, because
# something IS expected to speak next — the number is measured rather than read
# off a timeout.
_PROGRESS = "progress"

# The progress acts that expect NOTHING to follow them (DRE-3521). A progress
# act normally declares a number because ordinary work is still moving and will
# speak again; `live` is the end of a release journey — the tag is cut, the
# deployment record is written, and there is no next stage. So it declares
# `null`, which is the same "nothing is expected to speak" every other null in
# this file means, and the console renders it as complete rather than overdue.
# Named, not inferred: a second progress act quietly going null is exactly what
# this list has to fail on.
#
# DRE-4717 named the second one: a roll-up's split is recorded once, when the
# parent's children are sent to be planned, and nothing times what follows — a
# planner run per child and then the CEO's green light on each.
#
# DRE-10717 named the third: the comment that names the follow-up card a merged
# pull request's review findings were filed as. The card waits in Intake for
# the groomer and the CEO, and nothing on the pull request speaks after it.
#
# DRE-10719 named the fourth and fifth: the note a prelaunch merge that did
# not wait for review leaves, and the announcement of a merged stage change.
# Each is the last thing the gate says on a merged head — the review that
# follows a prelaunch merge is timed by its own act, `review-run`.
#
# DRE-10718 named the sixth: the comment red-main repair leaves on a merged pull
# request it named as a merge that broke main. The repair card carries the
# work, and nothing on the named pull request speaks after it.
#
# DRE-10842 named the seventh: the comment that names a polish card the follow-up
# writer filed alone. The card waits frozen on the polish list, and nothing on
# the pull request speaks after it.
_TERMINAL_PROGRESS = frozenset({"release-live", "roll-up-activated", "review-follow-up",
                                "prelaunch-merge", "stage-change",
                                "red-main-breaker", "polish-follow-up"})

# A dispatched act whose run reports back through acts of its own, so nothing
# is owed after THIS receipt and the console must read it as parked, never
# overdue (DRE-10151). `infra-deploy-start` dispatches `infra-deploy.yml`, and
# that run speaks for itself — `infra-deploy-ask` when it stops, and
# `infra-deploy-failure` when it fails — while the train re-reads the run by
# its title on its next lap. Its own job timeout would also be the wrong
# bound: the run can queue in the surface's release lane behind a train lap
# for longer than it runs. The card declared it null with the console's act
# (DRE-10169); a number here would render as overdue in a console that never
# declared one. Named, not inferred, like the list above.
#
# DRE-10155 named the second one: `infra-deploy-dispatch` is the reconcile
# sweep starting the same `infra-deploy.yml` on the CEO's typed `deploy`, and
# that run speaks for itself on the question card the same way — it closes the
# card when it releases, or posts its own failure comment.
_DISPATCHED_REPORTS_ITSELF = frozenset({"infra-deploy-start", "infra-deploy-dispatch"})


def _doc() -> dict:
    return copy.deepcopy(pipeline_act.load())


def _first(doc: dict) -> dict:
    return doc["acts"][0]


# --------------------------------------------------------------------------- #
# 1. every act carries the two fields                                          #
# --------------------------------------------------------------------------- #


class TestEveryActDeclaresItsCadence:
    def test_the_registry_still_declares_fifty_acts(self):
        """The card counts them. If an act is added, it declares a cadence with
        the rest of its row or this goes red — which is the whole point of the
        field being data rather than a default.

        Nineteen when DRE-3298 wrote this; twenty-two since DRE-3389 added the
        three LIFECYCLE acts under the `progress` kind; twenty-eight since
        DRE-3521 added the six RELEASE acts under the same kind, one per stage
        of a train run; twenty-nine since DRE-3428 added the
        runner-environment hold; thirty since DRE-3433 added the fleet-wide
        reviewer outage; back to twenty-nine since DRE-4141 removed the Intake
        age-out, which was the one act nothing performs any more; thirty since
        DRE-4378 added the hold a pull request gets in a repo that has no fix
        agent to dispatch; thirty-one since DRE-4717 added the receipt a
        roll-up's split leaves on its parent; forty-three since DRE-5368
        added the hygiene agent's twelve acts, every one of them null;
        forty-four since DRE-5136 added the hold an epic approved at the cap
        waits under; forty-six since DRE-5152 added the start that ends it and
        the one re-dispatch of a start the relay never activated;
        forty-seven since DRE-5926 added the sweep's dispatch of a proof run;
        forty-eight since DRE-6180 added the hygiene agent's lift of a hold;
        forty-nine since DRE-4210 added the promotion stall receipt; fifty
        since DRE-6437 added the receipt a cleared switch posts; fifty-one
        since DRE-6451 added the alarm on a planning hold aged in Triage;
        fifty-two since DRE-6409 added the alarm on a person's card overdue
        in Hand-work; fifty-three since DRE-6452 added the receipt of the one
        planner rewrite the plan-critic bound grants; fifty-five since
        DRE-6508 added the receipt the blocker resolver posts; fifty-six since
        DRE-3072 added the one re-run of a canceled check on an approved pull
        request and the hold a check canceled again is told once under;
        fifty-seven since DRE-6651 added the hold an epic still to be planned
        waits under while a formal blocker of it is open; fifty-eight since
        DRE-7178 added the receipt of the one repair a plan-critic park in
        Triage gets; fifty-nine since DRE-7754 added the notice an approved
        epic in a repo held at max_wip 0 is told once; sixty since DRE-7799
        added the receipt of the step the medic takes on its diagnosis;
        sixty-one since DRE-7952 added the receipt of the one fix card a
        PROOF closes with when its unmet rows are all gaps; sixty-two since
        DRE-8648 added the notice a blocker parked in Intake or Hand-work
        gives its owner; sixty-four since DRE-8650 added the receipt that
        marks an operator step in Hand-work as a machine's or a person's, and
        DRE-8633 the receipt of the Alarm Repair's one attempt on an alarm left
        open on a card; sixty-five since DRE-8635 added the count a failure
        already filed as a card gains on that card; sixty-six since DRE-8746
        added the receipt of the operator agent's pass on a card waiting on a
        person; sixty-seven since DRE-8849 added the note the sweep posts
        when it returns a card the medic held on an inherited red main; and
        sixty-eight since DRE-9283 added the receipt that closes a medic stop
        the card has already moved on from; sixty-nine since DRE-9294
        added the receipt that ends a hold whose wait is over; seventy
        since DRE-9486 added the receipt of a restarted plan run; and
        seventy-one since DRE-9541 added the receipt of a takeover card filed
        for a rejected Dependabot pull request; and seventy-two since DRE-9783
        added the receipt of a machine step applied after merge from a rows
        file; and seventy-four since DRE-10165 added the two comments the
        delete question card gets, the move to a newer commit and the
        supersession; eighty-three since DRE-10079 declared the nine
        receipts of the three delegated acts (epic DRE-9959) — the reversible
        check, the self-answer, the mandate Intake exit, the groomer's
        cancellation, its restore and its weekly tally, and the three acts'
        window replays — before any of their writers exists; and eighty-five
        since DRE-10150 added the two comments the infrastructure deploy
        posts on a deferral card, the asked notice and the failure; and
        eighty-six since DRE-10151 added the comment the train posts on a
        deferral card when it starts the infrastructure deploy itself; and
        eighty-eight since DRE-10155 added the two comments the reconcile
        sweep's infra approval step posts on a delete question card, the
        started deploy and the hold; and ninety since DRE-10442 added the
        success reading's two comments on DRE-9946, the day comment and the
        verdict; ninety-one since DRE-10708 added the note of a review that
        could not run, re-sent once its cause cleared; and ninety-two since
        DRE-10717 added the comment that names the follow-up card a merged
        pull request's review findings are filed as; and ninety-four since
        DRE-10719 added the note of a prelaunch merge that did not wait for
        review and the announcement of a merged stage change; and ninety-five
        since DRE-10718 added the comment on a merge that broke main; and
        ninety-six since DRE-10842 added the comment that names a polish card
        filed alone; and ninety-seven since DRE-13771 added the note a plan
        gets when its second reading takes it out of the cap's line."""
        assert len(pipeline_act.acts()) == 97

    def test_every_act_carries_a_cadence_and_a_reason(self):
        for name in pipeline_act.acts():
            entry = pipeline_act.record(name)
            assert "cadence_s" in entry, f"{name}: absent is null, never missing"
            assert "cadence_why" in entry, f"{name}: a number nobody can explain"
            value = entry["cadence_s"]
            assert value is None or (
                isinstance(value, int) and not isinstance(value, bool) and value > 0
            ), f"{name}: cadence_s is a positive integer or null, got {value!r}"
            assert (entry["cadence_why"] or "").strip(), (
                f"{name}: a cadence with no reason is a guess wearing a data type"
            )

    def test_every_cadence_why_names_a_file_that_exists(self):
        """Traceable, not plausible. Each sentence names the file the number was
        read off — a workflow's job timeout, a sweep's cron, the script that
        declines to act — and that file is in this repo."""
        for name in pipeline_act.acts():
            why = pipeline_act.record(name)["cadence_why"]
            named = [p for p in _PATH.findall(why) if (ROOT / p).exists()]
            assert named, (
                f"{name}: {why!r} names no file or workflow that exists in the "
                "repo, so nobody can check where the number came from"
            )

    def test_a_dispatched_act_declares_a_number_and_every_other_declares_null(self):
        """The mechanical rule, pinned. A `dispatched` act has a run coming back
        and takes that run's own bound; every other act has handed the work to a
        person, and no workflow declares how long a person takes.

        A `progress` act (DRE-3389) is the one exception, and it is an exception
        to the REASON rather than to the rule: it announces that ordinary work
        is still moving, so something IS expected to speak next — the next
        heartbeat, the next review run, the next gate wake. Its bound is not a
        job timeout, because nothing times a healthy build; it is measured, and
        `test_the_numbers_are_the_ones_the_workflows_declare` below is where the
        measurement has to show itself.

        And the exception has its own exception (DRE-3521): a progress act at
        the END of a journey has no next stage to expect, so `release-live`
        declares `null` like every other act nothing is coming back to."""
        for name in pipeline_act.acts():
            entry = pipeline_act.record(name)
            if name in _TERMINAL_PROGRESS:
                assert entry["kind"] == _PROGRESS, (
                    f"{name} is listed as a terminal progress act and is not a "
                    "progress act at all"
                )
                assert entry["cadence_s"] is None, (
                    f"{name} is the last stage of its journey — nothing speaks "
                    "after it, so the console must read it as complete, not "
                    "overdue"
                )
            elif name in _DISPATCHED_REPORTS_ITSELF:
                assert entry["state"] == _DISPATCHED and entry["cadence_s"] is None, (
                    f"{name} is listed as a dispatched act whose run reports "
                    "back on acts of its own, so it is dispatched and null"
                )
            elif entry["state"] == _DISPATCHED or entry["kind"] == _PROGRESS:
                assert isinstance(entry["cadence_s"], int), (
                    f"{name} expects something to speak next — a dispatched run "
                    "reads as stuck past its own job timeout, and ordinary work "
                    "past the silence that was measured for it"
                )
            else:
                assert entry["cadence_s"] is None, (
                    f"{name} leaves the work {entry['state']!r} with "
                    f"{entry['next_actor']!r} next — nothing is expected to "
                    "speak, so the console must read it as parked, not overdue"
                )

    def test_the_numbers_are_the_ones_the_workflows_declare(self):
        """Read off the source, never invented. `timeout-minutes: 65` on
        qa-review's review job and `timeout-minutes: 120` on agent-fix's fix job
        are the two bounds the dispatching acts in this registry wait on.

        A `progress` act has no such bound to read — no workflow declares how
        long a healthy build may go quiet — so its number is MEASURED instead,
        and the row owes the measurement in its `why`: how many runs, when, and
        the longest green gap the sample held. Either way nothing is invented:
        the number is read off something, and the row says off what.

        A progress act this repo did not choose at all (DRE-3521's six release
        acts) owes the same thing one step removed: the console declared the
        number first and the row names the card that did it, so a reader can
        follow it to the source the console cites."""
        bounds = {
            ".github/workflows/qa-review.yml": 65 * 60,
            ".github/workflows/agent-fix.yml": 120 * 60,
            # The plan job a started epic's activate run is (DRE-5152): the
            # planner's own 115 plus the allowance hold in front of it
            # (DRE-8617). No row waits on the whole job — see below.
            ".github/workflows/plan.yml": 180 * 60,
            # The proof job a dispatched proof run is (DRE-5926).
            ".github/workflows/proof-task.yml": 120 * 60,
        }
        for workflow, seconds in bounds.items():
            text = (ROOT / workflow).read_text(encoding="utf-8")
            assert f"timeout-minutes: {seconds // 60}" in text, (
                f"{workflow} no longer declares timeout-minutes: {seconds // 60}"
                " — the cadences read off it move with it"
            )
        # The planner's own share of plan.yml's job, declared once as
        # PLANNER_OWN_MINUTES and summed against every turn ceiling there
        # (DRE-8617). The four rows a plan.yml run follows wait on this, not on
        # the whole job: the allowance hold before it is at most 65 minutes,
        # posts `held` at its first answered read, and an activation run has
        # removed the epic-queued label well inside 115.
        own = "tests/test_plan_critic_wiring.py"
        own_text = (ROOT / own).read_text(encoding="utf-8")
        own_minutes = re.search(r"^PLANNER_OWN_MINUTES = (\d+)$", own_text, re.M)
        assert own_minutes, f"{own} no longer declares PLANNER_OWN_MINUTES"
        bounds[own] = int(own_minutes.group(1)) * 60
        # A threshold the pipeline declares as data rather than as a job
        # timeout: the switch alarm's `alarm_after_hours` (DRE-6437).
        switches = json.loads((ROOT / "config" / "switches.json").read_text())
        bounds["config/switches.json"] = int(switches["alarm_after_hours"] * 3600)
        for name in pipeline_act.acts():
            entry = pipeline_act.record(name)
            if entry["cadence_s"] is None:
                continue
            source = [p for p in _PATH.findall(entry["cadence_why"]) if p in bounds]
            if source:
                assert entry["cadence_s"] == bounds[source[0]], (
                    f"{name}: declares {entry['cadence_s']}s but {source[0]} "
                    f"declares {bounds[source[0]]}s"
                )
                continue
            assert entry["kind"] == _PROGRESS, (
                f"{name}: its reason names no workflow carrying a bound, and only "
                "a measured progress act is allowed to have none"
            )
            assert "DRE-3388" in entry["why"] or "DRE-3518" in entry["why"], (
                f"{name}: a progress cadence that names no bounded workflow "
                "owes its source in `why` — the measurement that produced it "
                "(DRE-3388), or the console declaration it was copied from "
                "(DRE-3518)"
            )


# --------------------------------------------------------------------------- #
# 2. the check refuses a cadence it cannot trust                               #
# --------------------------------------------------------------------------- #


class TestCheckRefusesABadCadence:
    def test_the_shipped_file_is_clean(self):
        assert pipeline_act.problems() == []

    def test_a_missing_cadence_fails(self):
        doc = _doc()
        del _first(doc)["cadence_s"]
        assert any("cadence" in p for p in pipeline_act.problems(doc))

    def test_a_missing_reason_fails(self):
        doc = _doc()
        del _first(doc)["cadence_why"]
        assert any("cadence_why" in p for p in pipeline_act.problems(doc))

    @pytest.mark.parametrize("value", [0, -1, -3900])
    def test_a_non_positive_cadence_fails(self, value):
        doc = _doc()
        _first(doc)["cadence_s"] = value
        assert any("cadence_s" in p for p in pipeline_act.problems(doc)), (
            f"a cadence of {value} declares a silence that has already elapsed"
        )

    @pytest.mark.parametrize("value", [60.5, 3900.0, "3900", True, [3900], {}])
    def test_a_non_integer_cadence_fails(self, value):
        """`True` is in the list on purpose: `isinstance(True, int)` is True in
        Python, so a check that asks only "is it an int" reads a boolean as one
        second and the console reads every act as overdue."""
        doc = _doc()
        _first(doc)["cadence_s"] = value
        assert any("cadence_s" in p for p in pipeline_act.problems(doc)), (
            f"{value!r} is not a positive integer of seconds"
        )

    def test_a_null_cadence_with_an_empty_reason_fails(self):
        """`null` is a declaration, not an omission. Without the sentence there
        is no way to tell a deliberate park from a field somebody skipped."""
        doc = _doc()
        entry = next(a for a in doc["acts"] if a["cadence_s"] is None)
        entry["cadence_why"] = "   "
        assert any("cadence_why" in p for p in pipeline_act.problems(doc))

    def test_a_number_with_an_empty_reason_fails(self):
        doc = _doc()
        entry = next(a for a in doc["acts"] if a["cadence_s"] is not None)
        entry["cadence_why"] = ""
        assert any("cadence_why" in p for p in pipeline_act.problems(doc))

    def test_the_check_command_exits_one_on_a_bad_cadence(self, tmp_path, monkeypatch):
        """The acceptance criterion names the command, so the command is what is
        run — not only the function underneath it."""
        doc = _doc()
        _first(doc)["cadence_s"] = 0
        path = tmp_path / "pipeline-acts.json"
        path.write_text(json.dumps(doc), encoding="utf-8")
        monkeypatch.setattr(pipeline_act, "CONFIG_PATH", str(path))
        assert pipeline_act.main(["check"]) == 1

    def test_the_check_command_exits_zero_on_the_shipped_file(self):
        r = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "pipeline_act.py"), "check"],
            capture_output=True, text=True, cwd=str(ROOT), check=False,
        )
        assert r.returncode == 0, r.stdout + r.stderr


# --------------------------------------------------------------------------- #
# 3. the cadence rides with the rest of the row                                #
# --------------------------------------------------------------------------- #


class TestTheCadenceRidesWithTheRow:
    def test_the_accessors_return_what_the_row_declares(self):
        for name in pipeline_act.acts():
            entry = pipeline_act.record(name)
            assert pipeline_act.cadence_s(name) == entry["cadence_s"]
            assert pipeline_act.cadence_why(name) == entry["cadence_why"]

    def test_rows_carries_the_two_fields_with_the_rest_of_the_row(self):
        """The row-shaped read, for the console's mirror (DRE-3091): the cadence
        arrives on the same row as the tag, the kind and the state, off one
        parse. `acts()` keeps returning NAMES — a dozen call sites here and in
        `check_act_receipts.py` build sets and join strings out of it — so the
        row shape is its own function rather than a change of meaning under
        readers that would go on working and be wrong."""
        rows = pipeline_act.rows()
        assert [r["name"] for r in rows] == list(pipeline_act.acts())
        for row in rows:
            entry = pipeline_act.record(row["name"])
            assert row == entry
            assert "cadence_s" in row and "cadence_why" in row
            assert row["tag"] and row["kind"] and row["state"]

    def test_rows_hands_back_a_copy_nobody_can_corrupt(self):
        """The registry is cached per path and read per card by the sweep. A
        caller that mutated a row would be editing every later reader's copy."""
        pipeline_act.rows()[0]["cadence_s"] = 1
        assert pipeline_act.cadence_s(pipeline_act.acts()[0]) != 1

    def test_list_carries_the_two_fields_with_the_rest_of_the_row(self):
        """The console's mirror (DRE-3091) reads a row, not a second parser: the
        cadence arrives in the same row as the tag, the kind and the state."""
        r = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "pipeline_act.py"), "list"],
            capture_output=True, text=True, cwd=str(ROOT), check=False,
        )
        assert r.returncode == 0, r.stdout + r.stderr
        rows = json.loads(r.stdout)
        assert len(rows) == len(pipeline_act.acts())
        for row in rows:
            entry = pipeline_act.record(row["act"])
            assert row["cadence_s"] == entry["cadence_s"]
            assert row["cadence_why"] == entry["cadence_why"]
            # …with the rest of the row, in one read.
            assert row["tag"] == entry["tag"]
            assert row["kind"] == entry["kind"]
            assert row["state"] == entry["state"]


# --------------------------------------------------------------------------- #
# 4. the trailer grammar does not change (the DRE-2825 warning stands)         #
# --------------------------------------------------------------------------- #


class TestTheTrailerGrammarDoesNotChange:
    def test_no_trailer_carries_a_cadence(self):
        """The cadence is data the console reads off the registry, never a field
        on a receipt. Adding it to the trailer would change every receipt body
        this pipeline has ever posted."""
        for name in pipeline_act.acts():
            body = pipeline_act.trailer(name)
            assert "cadence" not in body
            fields = pipeline_act.read_trailer(body)
            assert set(fields) == {
                "act", "kind", "state", "next", "discharges", "subscriber", "tag",
            }

    def test_receipt_bodies_are_byte_identical(self):
        body = "  \U0001f6a8 leading space, inner  gap, no trailing newline  "
        for name in pipeline_act.acts():
            out = pipeline_act.receipt(name, body)
            trailer = pipeline_act.trailer(name)
            assert out == f"{body}\n\n{trailer}"
            assert len(out) == len(body) + 2 + len(trailer)


# --------------------------------------------------------------------------- #
# 5. no act promises a pass of the retired Operator Agent (DRE-9729)            #
# --------------------------------------------------------------------------- #

# The words a sentence uses to promise the run will pick a card up. DRE-9049's
# `hand-work-overdue` row said the alarm "is also a trigger for the Operator
# Agent's next pass", and its rendered section in docs/pipeline-acts.md said the
# same of "the agent"; after DRE-9729 deleted the workflow nothing reads it.
_LIVE_PASS = re.compile(r"\bis also a trigger for the (?:Operator )?agent", re.I)
_OPERATOR_AGENT = re.compile(r"\boperator agent\b", re.I)
_RETIRED_BY = "DRE-9729"
_PROSE = ("means", "why", "cadence_why")


class TestNoActPromisesARetiredOperatorAgentPass:
    def test_no_act_says_it_triggers_an_operator_agent_pass(self):
        for act in _doc()["acts"]:
            for field in _PROSE:
                assert not _LIVE_PASS.search(act[field]), (act["name"], field)

    def test_the_rendered_sections_say_it_neither(self):
        text = (ROOT / "docs" / "pipeline-acts.md").read_text()
        assert not _LIVE_PASS.search(" ".join(text.split()))

    def test_another_act_names_the_operator_agent_only_beside_its_retirement(self):
        """The `operator-agent` row is the act's own record and says what it
        recorded. Any other row that names the agent says, in the same field,
        that DRE-9729 retired it — so a reader is never told to expect a pass."""
        for act in _doc()["acts"]:
            if act["name"] == "operator-agent":
                continue
            for field in _PROSE:
                if _OPERATOR_AGENT.search(act[field]):
                    assert _RETIRED_BY in act[field], (act["name"], field)

    def test_the_operator_agent_row_has_no_subscriber_and_says_why(self):
        act = next(a for a in _doc()["acts"] if a["name"] == "operator-agent")
        assert act["subscriber"] == "none"
        for field in ("why", "cadence_why"):
            assert _RETIRED_BY in act[field], field
