"""RED-first tests: the verdict is a ROUTING decision, not a quality score
(DRE-2724).

A card leaving the planning segment answers one question — *who builds this,
and how* — and every answer sends it somewhere different. Framed as a score a
critic drifts toward marking things good so it looks useful; framed as routing
there is no good or bad, only a wrong destination, which shows up immediately.

WHAT THIS PINS, one section per acceptance criterion:

  1. Every card leaving Planning carries EXACTLY ONE verdict, machine-readable.
     A marker comment is the record; two different verdicts on one card is a
     conflict the reader raises rather than resolves, and the one write path
     refuses to add a second.
  2. A card whose acceptance names an interactive flow or live state no longer
     routes WORKBENCH (DRE-6227): the `interactive` signal is retired, so such
     a card routes FLEET or to a judgement call. A criterion met only by
     watching the change run after it ships is a proof observation or a
     follow-up card, never a reason to hold the build.
  3. A card whose acceptance names only STATIC VISUAL FIDELITY routes FLEET —
     `qa-review.yml` screenshots the changed screens and hands the critic both
     images (`visual_qa_context.py`), so a static comparison is FLEET-checkable.
     Screenshotting a screen is not driving a flow, and the split is the one
     this card had wrong first time round.
  4. A card labelled `agent:ops` is routed WITHOUT A MODEL BEING ASKED.
  5. Each title convention ships a MUTATION TEST whose fixture is an
     adversarial title — one that mentions the token without declaring it.
     `_BLOCKER_LINE` was a bare substring match over prose and it deadlocked a
     live epic for five days by matching "neither depends on the other"
     (DRE-2670, anchored 2026-08-23). We do not build a second one: the config
     refuses an unanchored pattern, and refuses a convention with no
     adversarial fixture.
  6. A PARKED card is NEVER REPORTED AS STALLED by any sweep.
  7. An EPIC is never given a buildability verdict — it gets a plan test.

Plus the two verdicts that had nowhere to go. OPERATOR and WORKBENCH used to
"enter Backlog and await their turn"; per DRE-2735 the turn never comes, so
each declares a destination lane and an actor, both drawn from the lane
contract rather than invented here.

Run: cd bureau-pipeline && python3 -m pytest tests/test_routing_verdict.py -v
"""
from __future__ import annotations

import inspect
import json
import os
import re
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
import reconcile  # noqa: E402
import routing_verdict  # noqa: E402

CONFIG = ROOT / "config" / "routing-verdicts.json"

# The five routes, written out ONCE here as the thing the module is compared
# against. Every other list in the pipeline is derived from the config file.
THE_FIVE = ("FLEET", "WORKBENCH", "OPERATOR", "PARKED", "NEEDS WORK")


# ===========================================================================
# The vocabulary: five routes, each with a destination and an actor
# ===========================================================================
class TestTheFiveRoutes:
    def test_the_config_is_json_the_stdlib_can_read(self):
        # JSON, not YAML, for the same reason the lane contract is: this module
        # is imported on the product-repo agent job, where there is no pip
        # install and PyYAML is not guaranteed.
        with open(CONFIG, encoding="utf-8") as fh:
            doc = json.load(fh)
        assert doc["verdicts"], "the vocabulary declares no verdicts"

    def test_exactly_the_five_routes_exist(self):
        assert routing_verdict.verdicts() == THE_FIVE

    def test_every_verdict_states_a_destination_and_an_actor(self):
        """The amendment's demand: OPERATOR and WORKBENCH both used to route to
        Backlog to await "its turn", and per DRE-2735 the turn never comes.
        Each needs a stated destination and a stated actor, or it is the
        one-off dead end wearing a different label."""
        for name in routing_verdict.verdicts():
            assert routing_verdict.destination(name), f"{name} goes nowhere"
            assert routing_verdict.actor(name), f"{name} names nobody to act"

    def test_every_destination_is_a_lane_the_contract_carries(self):
        live = set(lane_contract.lane_names(status="live"))
        for name in routing_verdict.verdicts():
            assert routing_verdict.destination(name) in live, (
                f"{name} routes to {routing_verdict.destination(name)!r}, which "
                "is not a lane in config/lane-contract.json"
            )

    def test_every_actor_is_a_writer_the_contract_permits(self):
        known = set(lane_contract.writers())
        for name in routing_verdict.verdicts():
            assert routing_verdict.actor(name) in known, (
                f"{name}'s actor {routing_verdict.actor(name)!r} is not in the "
                "lane contract's writer glossary"
            )

    @pytest.mark.parametrize("name", THE_FIVE)
    def test_every_actor_is_a_permitted_writer_of_its_own_destination(self, name):
        """The check that caught DRE-2824, and it is the STRONG half: being in
        the glossary somewhere is not the same as being allowed to write the
        lane this verdict routes to. PARKED named `operator` on `Backlog`, a
        lane whose writers are all process — so the card was sent to a lane the
        actor named to handle it could not legally write.

        Parametrized over all five ON PURPOSE: the Phase 3 gate found PARKED
        because it checked every verdict, and the repo confirming only the one
        it already knows about is how the next contradiction ships.
        """
        permitted = set(lane_contract.lane_writers(routing_verdict.destination(name)))
        assert routing_verdict.actor(name) in permitted, (
            f"{name} routes to {routing_verdict.destination(name)!r}, whose "
            f"permitted writers are {sorted(permitted)} — its actor "
            f"{routing_verdict.actor(name)!r} is not among them"
        )

    def test_fleet_is_the_only_promotable_verdict(self):
        promotable = [v for v in routing_verdict.verdicts()
                      if routing_verdict.is_promotable(v)]
        assert promotable == ["FLEET"]

    def test_no_route_marks_the_ceo_s_label(self):
        """`hand-built` is the CEO's mark: applied only when he asks for it, and
        nothing automatic applies it (his rule of 2026-10-07, DRE-6227). So no
        verdict's marks carry it. OPERATOR carries `operator-step`, the
        vocabulary's own marker, which the sweep reads as a person's card
        (`routing_verdict.hand_marks`); WORKBENCH carries nothing."""
        for name in routing_verdict.verdicts():
            assert reconcile.HAND_BUILT_LABEL not in routing_verdict.marks(name), name
        assert routing_verdict.marks("OPERATOR")[0] == routing_verdict.OPERATOR_STEP_LABEL
        assert routing_verdict.OPERATOR_STEP_LABEL in routing_verdict.hand_marks()
        assert routing_verdict.marks("WORKBENCH") == ()
        assert routing_verdict.marks("FLEET") == ()

    def test_an_operator_card_is_also_marked_no_code(self):
        assert "no-code" in routing_verdict.marks("OPERATOR")

    def test_an_unknown_verdict_is_raised_not_defaulted(self):
        with pytest.raises(routing_verdict.UnknownVerdict):
            routing_verdict.destination("PROBABLY FINE")


# ===========================================================================
# DRE-2824: Backlog is process-written, so PARKED cannot name a human
# ===========================================================================
class TestTheSweepCarriesAPromotableCardIntoTheDispatchLane:
    """The flip (DRE-7120): FLEET's destination is the dispatch lane, and the
    sweep's carried lanes stay bounded below it for every verdict that is not
    promotable — so a one-word vocabulary edit still cannot carry a card to
    In Review or Done (the critic on #703)."""

    @pytest.mark.parametrize("name", ["FLEET", "WORKBENCH", "OPERATOR"])
    def test_the_sweep_carries_the_three(self, name):
        assert routing_verdict.sweep_promotes(name) is True

    @pytest.mark.parametrize("name", ["PARKED", "NEEDS WORK"])
    def test_the_sweep_leaves_the_two(self, name):
        assert routing_verdict.sweep_promotes(name) is False

    def test_the_build_lane_is_the_dispatch_lane(self):
        """Read off the contract, never a literal of its own."""
        import ast

        assert routing_verdict.BUILD_LANE == lane_contract.DISPATCH_LANE
        tree = ast.parse(Path(routing_verdict.__file__).read_text(encoding="utf-8"))
        value = next(
            node.value for node in tree.body
            if isinstance(node, ast.Assign)
            and any(getattr(t, "id", None) == "BUILD_LANE" for t in node.targets)
        )
        assert ast.unparse(value) == "lane_contract.DISPATCH_LANE"

    def test_fleet_lands_in_the_start_lane(self):
        assert routing_verdict.destination("FLEET") == lane_contract.START_LANE
        assert routing_verdict.sweep_lanes() == ("In Progress", "Hand-work")

    @pytest.mark.parametrize("name", ["WORKBENCH", "OPERATOR", "PARKED", "NEEDS WORK"])
    def test_a_verdict_that_is_not_promotable_is_never_carried_to_in_progress(self, name):
        doc = json.loads(json.dumps(routing_verdict.load()))
        routing_verdict.record(name, doc)["destination"] = "In Progress"
        assert routing_verdict.sweep_promotes(name, doc) is False

    @pytest.mark.parametrize("lane", ["In Review", "Done"])
    def test_fleet_pointed_past_the_dispatch_lane_is_not_carried(self, lane):
        doc = json.loads(json.dumps(routing_verdict.load()))
        routing_verdict.record("FLEET", doc)["destination"] = lane
        assert routing_verdict.sweep_promotes("FLEET", doc) is False

    def test_fleet_pointed_anywhere_but_the_start_lane_is_a_config_problem(self):
        doc = json.loads(json.dumps(routing_verdict.load()))
        routing_verdict.record("FLEET", doc)["destination"] = "Hand-work"
        problems = routing_verdict.config_problems(doc)
        assert any("FLEET" in p and "lane_contract.START_LANE" in p for p in problems), problems

    def test_the_shipped_vocabulary_points_fleet_at_the_start_lane(self):
        assert not [p for p in routing_verdict.config_problems()
                    if "START_LANE" in p]


class TestParkedNamesTheProcessWriter:
    """Two shipped files contradicted each other and the Phase 3 gate caught it.

    `PARKED` routed to `Backlog` with the actor `operator`; the lane contract
    permits no human writer on `Backlog`, because every card now enters through
    Intake and Backlog became a lane only the process writes. The contract is
    right, so the fix is on the verdict side: `operator` was written into the
    actor field to capture *only a human revives it*, but the field means who
    handles the card at the destination — and for PARKED the honest answer is
    that nobody does. Revival is a separate, later, human act.
    """

    def test_operator_is_not_a_queue_writer(self):
        """The decided change, pinned so a future fix cannot take the easy road
        of widening the lane instead of correcting the verdict. Queued carries
        Backlog's writers word for word (DRE-6740), and Backlog is retiring and
        names no writer at all (DRE-6753), so neither name admits one."""
        for lane in lane_contract.QUEUE_LANES:
            if lane in lane_contract.lane_names("retiring"):
                assert "clauses" not in lane_contract.lane(lane, status="retiring")
                continue
            assert "operator" not in lane_contract.lane_writers(lane), (
                f"{lane} is process-controlled — re-opening by-hand writes would "
                "make the lane contract describe the old model"
            )

    def test_parked_lands_in_queued(self):
        """DRE-6742 moved the planning exit to Queued, and PARKED's
        destination with it: a parked card waits where the exit lands."""
        assert routing_verdict.destination("PARKED") == "Queued"
        assert routing_verdict.destination("PARKED") == lane_contract.QUEUE_LANE

    def test_the_vocabulary_names_queued_as_the_lane_the_sweep_reads(self):
        """The prose moves with the destination (DRE-6742): FLEET is promoted
        out of Queued, PARKED waits there and nothing takes it back out, and
        the file's own account of the sweep says it promotes past Queued."""
        doc = json.loads(CONFIG.read_text(encoding="utf-8"))
        records = {entry["name"]: entry for entry in doc["verdicts"]}
        assert "out of Queued" in records["FLEET"]["why"]
        for field in ("why", "revival"):
            assert "Queued" in records["PARKED"][field], field
            assert "Backlog" not in records["PARKED"][field], field
        readme = " ".join(doc["_readme"])
        assert "a work lane past Queued" in readme

    def test_parked_is_landed_by_a_process_writer(self):
        actor = routing_verdict.actor("PARKED")
        assert actor != "operator"
        assert actor in lane_contract.lane_writers(routing_verdict.destination("PARKED"))

    def test_parked_names_the_planning_exit_writer_that_really_lands_it(self):
        """Not any permitted writer — the one that actually performs the move.

        `plan.yml` owns planning exit: it creates the children in Backlog and
        runs the two plan critics, and the contract's own Backlog-entrance
        clause names that writer as the one still owed. The sweep only READS a
        verdict (`promotion_refusal`, `is_parked`); `dead_run.py` parks with a
        `needs-human` hold, which is not a routing verdict at all.
        """
        assert routing_verdict.actor("PARKED") == "plan.yml"

    def test_only_a_human_revives_a_parked_card_is_still_stated(self):
        """The meaning the old actor field was carrying must not be lost when
        the actor changes. A later reader still learns that a person, and only
        a person, takes a card out of PARKED."""
        revival = routing_verdict.revival("PARKED")
        assert revival and revival.strip(), "PARKED states nothing about revival"
        assert "human" in revival.lower()

    def test_the_other_four_routes_carry_no_revival_note(self):
        """The field is not decoration: it exists because PARKED is the one
        route where nobody picks the card up."""
        for name in THE_FIVE:
            if name != "PARKED":
                assert routing_verdict.revival(name) is None

    def test_the_parked_comment_on_the_card_says_a_human_revives_it(self):
        body = routing_verdict.verdict_comment("PARKED", "deliberately not built")
        assert "human" in body.lower()

    def test_the_sweeps_refusal_notice_says_a_human_revives_it(self):
        """The refusal is where a reader meets a PARKED card in the wild."""
        parked = [routing_verdict.verdict_comment("PARKED", "deliberately inert")]
        notice = routing_verdict.promotion_refusal("DRE-1", parked)
        assert notice is not None and "human" in notice.lower()

    def test_an_actor_the_destination_forbids_is_a_config_problem(self):
        """The mutation test, and the exact contradiction that shipped: revert
        the fix and the repo must go red on its own, without waiting for the
        Phase 3 gate's next live run."""
        doc = json.loads(CONFIG.read_text(encoding="utf-8"))
        for entry in doc["verdicts"]:
            if entry["name"] == "PARKED":
                entry["actor"] = "operator"
        problems = routing_verdict.config_problems(doc)
        assert any(
            "PARKED" in p and "operator" in p and "Queued" in p for p in problems
        ), f"a forbidden actor passed the check: {problems}"

    def test_a_glossary_writer_is_not_enough_on_any_lane(self):
        """Generalised: `qa-review.yml` is a real writer, and it is not a
        Planning writer — so NEEDS WORK naming it must fail too."""
        doc = json.loads(CONFIG.read_text(encoding="utf-8"))
        for entry in doc["verdicts"]:
            if entry["name"] == "NEEDS WORK":
                entry["actor"] = "qa-review.yml"
        problems = routing_verdict.config_problems(doc)
        assert any("NEEDS WORK" in p and "Planning" in p for p in problems)

    def test_the_shipped_vocabulary_has_no_problems_at_all(self):
        """AC3: the other four were CHECKED, not assumed."""
        assert routing_verdict.config_problems() == []


# ===========================================================================
# 1: exactly one verdict, machine-readable
# ===========================================================================
class TestExactlyOneVerdict:
    def test_a_verdict_comment_is_machine_readable(self):
        body = routing_verdict.verdict_comment("FLEET", "the criteria are unit-testable")
        assert routing_verdict.verdict_on([body]) == "FLEET"

    def test_a_verdict_comment_states_the_destination_and_the_actor(self):
        body = routing_verdict.verdict_comment("WORKBENCH", "it drives an auth flow")
        assert routing_verdict.destination("WORKBENCH") in body
        assert routing_verdict.actor("WORKBENCH") in body

    def test_a_verdict_comment_requires_a_reason(self):
        with pytest.raises(routing_verdict.RoutingError):
            routing_verdict.verdict_comment("NEEDS WORK", "   ")

    def test_a_card_with_no_verdict_reads_as_none(self):
        assert routing_verdict.verdict_on(["🤖 dispatched", "looks fine"]) is None

    def test_the_marker_must_OPEN_the_comment_not_merely_appear_in_it(self):
        """The adversarial case, and it is the one that bites: the sweep's own
        refusal notice NAMES the verdict it is refusing. A reader that matched
        anywhere in the body would read that notice as the verdict itself."""
        chatty = (
            "🚨 routing-not-fleet: this card's routing-verdict: WORKBENCH says a "
            "person builds it, so the sweep is not promoting it."
        )
        assert routing_verdict.verdict_on([chatty]) is None

    def test_two_different_verdicts_are_a_conflict_not_a_pick(self):
        bodies = [
            routing_verdict.verdict_comment("FLEET", "unit-testable"),
            routing_verdict.verdict_comment("WORKBENCH", "drives an auth flow"),
        ]
        with pytest.raises(routing_verdict.ConflictingVerdicts):
            routing_verdict.verdict_on(bodies)

    def test_the_same_verdict_twice_is_still_one_verdict(self):
        body = routing_verdict.verdict_comment("PARKED", "deliberately not built")
        assert routing_verdict.verdict_on([body, body]) == "PARKED"

    def test_every_route_round_trips_through_a_comment(self):
        for name in THE_FIVE:
            body = routing_verdict.verdict_comment(name, "because")
            assert routing_verdict.verdict_on([body]) == name

    def test_the_write_path_refuses_a_second_conflicting_verdict(self):
        existing = [routing_verdict.verdict_comment("FLEET", "unit-testable")]
        problem = routing_verdict.stamp_refusal("WORKBENCH", existing)
        assert problem is not None and "FLEET" in problem

    def test_the_write_path_refuses_a_duplicate_stamp(self):
        existing = [routing_verdict.verdict_comment("FLEET", "unit-testable")]
        assert routing_verdict.stamp_refusal("FLEET", existing) is not None

    def test_the_write_path_is_clean_on_a_fresh_card(self):
        assert routing_verdict.stamp_refusal("FLEET", []) is None


# ===========================================================================
# 4 (precedence 1): a label routes without a model being asked
# ===========================================================================
class TestLabelsAreReadFirst:
    def test_agent_ops_routes_operator_with_no_model(self):
        decision = routing_verdict.route(
            "Rotate the CloudFront key group",
            "## Acceptance criteria\n- [ ] the key group exists in prod",
            ["repo:agent-bureau", "agent:ops"],
        )
        assert decision.verdict == "OPERATOR"
        assert decision.source == "label"
        assert decision.needs_model is False

    def test_no_code_routes_operator_with_no_model(self):
        decision = routing_verdict.route(
            "Run the tenant backfill", "- [ ] rows backfilled", ["no-code"]
        )
        assert decision.verdict == "OPERATOR"
        assert decision.needs_model is False

    def test_the_label_match_is_exact_not_a_prefix(self):
        """`no-codegen` is not `no-code`. Same mistake class as the substring
        blocker match, one field over."""
        assert routing_verdict.label_verdict(["no-codegen"]) is None
        assert routing_verdict.label_verdict(["agent:opsgenie"]) is None

    def test_a_label_beats_the_criteria_rule(self):
        """Precedence is strict: the critic is not paid to rediscover what the
        card already says."""
        decision = routing_verdict.route(
            "Rotate the key",
            "## Acceptance criteria\n- [ ] the screen renders identically to the design",
            ["agent:ops"],
        )
        assert decision.verdict == "OPERATOR"
        assert decision.source == "label"


# ===========================================================================
# 5 (precedence 2): title conventions, anchored, each with a mutation fixture
# ===========================================================================
class TestTitleConventions:
    def test_there_is_at_least_one_convention(self):
        assert routing_verdict.title_conventions()

    @pytest.mark.parametrize(
        "convention",
        routing_verdict.title_conventions(),
        ids=lambda c: c["pattern"],
    )
    def test_every_pattern_is_anchored_at_the_start(self, convention):
        """Never a substring search. `_BLOCKER_LINE` in reconcile.py WAS a bare
        substring match over prose and it deadlocked a live epic for five days
        by matching "neither depends on the other" (DRE-2670) — it was anchored
        on 2026-08-23. Do not build a second one."""
        assert convention["pattern"].startswith("^"), (
            f"{convention['pattern']!r} is not anchored — a title convention "
            "that matches mid-string is the DRE-2670 bug in a new field"
        )

    @pytest.mark.parametrize(
        "convention",
        routing_verdict.title_conventions(),
        ids=lambda c: c["verdict"],
    )
    def test_every_convention_matches_its_own_example(self, convention):
        assert routing_verdict.title_verdict(convention["example"]) == convention["verdict"]

    @pytest.mark.parametrize(
        "convention",
        routing_verdict.title_conventions(),
        ids=lambda c: c["verdict"],
    )
    def test_every_convention_ships_an_adversarial_fixture(self, convention):
        """THE MUTATION TEST, data-driven so a new convention cannot be added
        without one: the fixture is a title that MENTIONS the token without
        DECLARING it."""
        assert convention.get("adversarial"), (
            f"the {convention['verdict']} convention ships no adversarial title"
        )
        for title in convention["adversarial"]:
            assert routing_verdict.title_verdict(title) is None, (
                f"{title!r} merely mentions the token — it must not match"
            )

    def test_the_config_check_refuses_an_unanchored_pattern(self):
        """Guard the guard: the validator is what stops the next convention
        being written as a substring match."""
        doc = routing_verdict.load()
        broken = json.loads(json.dumps(doc))
        broken["title_conventions"][0]["pattern"] = "SIGN-OFF"
        problems = routing_verdict.config_problems(broken)
        assert any("anchor" in p for p in problems), problems

    def test_the_config_check_refuses_a_convention_with_no_adversarial_fixture(self):
        doc = routing_verdict.load()
        broken = json.loads(json.dumps(doc))
        broken["title_conventions"][0].pop("adversarial", None)
        problems = routing_verdict.config_problems(broken)
        assert any("adversarial" in p for p in problems), problems

    def test_the_committed_config_is_clean(self):
        assert routing_verdict.config_problems() == []

    def test_a_title_convention_routes_with_no_model(self):
        convention = routing_verdict.title_conventions()[0]
        decision = routing_verdict.route(convention["example"], "- [ ] done", [])
        assert decision.source == "title"
        assert decision.needs_model is False


# ===========================================================================
# DRE-9224 (precedence 3): a line in the body that declares an operator step
# ===========================================================================
#
# DRE-9222's revision rewrote it as an operator step and said so on the card,
# but a revision can only rewrite the description: the labels and the title
# the router read were unchanged, the exit stamped FLEET, and a build agent
# ran only to ask whether the card could be re-routed OPERATOR. The planner's
# declaration is a line in the body, so the router reads one there.
OPERATOR_STEP_CARD = """\
The console deploy and the onboarding re-run are a person's work.

**Operator step:** run `make deploy-console`, then re-run `onboard.yml` for the repo.

## Acceptance criteria
- [ ] `make deploy-console` has run against the live account
- [ ] `onboard.yml` has been re-run and finished green
"""


def _with_line(line: str) -> str:
    """PLAIN_CARD with `line` added to its prose."""
    return PLAIN_CARD.replace("Widen alembic_version.\n", f"Widen alembic_version.\n\n{line}\n")


class TestADeclaredOperatorStep:
    def test_the_declared_line_routes_operator_with_no_model(self):
        decision = routing_verdict.route("Deploy the console", OPERATOR_STEP_CARD,
                                         ["repo:bureau-pipeline"])
        assert decision.verdict == "OPERATOR"
        assert decision.source == "declared"
        assert decision.needs_model is False

    @pytest.mark.parametrize(
        "line",
        [
            "**Operator step:** run the tenant backfill",
            "Operator step: run the tenant backfill",
            "operator step: run the tenant backfill",
            "**OPERATOR STEP:** run the tenant backfill",
            "- **Operator step:** run the tenant backfill",
            "* Operator step: run the tenant backfill",
            "1. **Operator step**: run the tenant backfill",
            "  **Operator step:**   rotate the key",
        ],
    )
    def test_the_line_is_read_with_its_optional_markup(self, line):
        decision = routing_verdict.route("Widen alembic_version", _with_line(line), [])
        assert (decision.verdict, decision.source) == ("OPERATOR", "declared"), line

    @pytest.mark.parametrize(
        "line",
        [
            "No operator step: this is code",
            "The operator step: is below",
            "**Operator step:**",
            "Operator step:   ",
            "```\n**Operator step:** run make deploy-console\n```",
            "~~~\nOperator step: re-run onboard.yml\n~~~",
        ],
    )
    def test_a_line_that_does_not_declare_routes_as_it_does_today(self, line):
        """THE MUTATION TEST: a mention, an empty declaration and a declaration
        inside fenced code each leave the card routed exactly as it was."""
        before = routing_verdict.route("Widen alembic_version", PLAIN_CARD, [])
        after = routing_verdict.route("Widen alembic_version", _with_line(line), [])
        assert (after.verdict, after.source) == (before.verdict, before.source), line
        assert routing_verdict.declared_verdict(_with_line(line)) is None, line

    def test_the_line_beats_the_criteria_rule(self):
        """The criteria alone would route this card FLEET."""
        assert routing_verdict.route("Fix the board columns", VISUAL_CARD, []).verdict == "FLEET"
        card = VISUAL_CARD.replace(
            "## Acceptance criteria",
            "**Operator step:** deploy the console\n\n## Acceptance criteria",
        )
        decision = routing_verdict.route("Fix the board columns", card, [])
        assert (decision.verdict, decision.source) == ("OPERATOR", "declared")

    def test_a_card_with_no_criteria_is_still_declared_operator(self):
        """Read before the criteria rule, so a missing exit condition does not
        talk over a declared step."""
        decision = routing_verdict.route("Rotate the key", "**Operator step:** rotate the key\n", [])
        assert (decision.verdict, decision.source) == ("OPERATOR", "declared")

    def test_the_role_label_is_read_before_the_line(self):
        decision = routing_verdict.route("Rotate the key", OPERATOR_STEP_CARD, ["agent:ops"])
        assert decision.source == "label"

    def test_the_title_convention_is_read_before_the_line(self):
        decision = routing_verdict.route("DEMO: walk the board", OPERATOR_STEP_CARD, [])
        assert (decision.verdict, decision.source) == ("WORKBENCH", "title")

    def test_agent_engineer_does_not_outrank_the_line(self):
        """`agent:engineer` is not in the label map, so a revised card keeps it
        and still leaves as an operator's."""
        assert "agent:engineer" not in routing_verdict.label_map()
        decision = routing_verdict.route("Deploy the console", OPERATOR_STEP_CARD,
                                         ["repo:bureau-pipeline", "agent:engineer"])
        assert (decision.verdict, decision.source) == ("OPERATOR", "declared")


class TestTheDeclaredLineIsData:
    def test_the_vocabulary_ships_the_operator_step_line(self):
        lines = routing_verdict.declared_lines()
        assert [line["verdict"] for line in lines] == ["OPERATOR"]

    @pytest.mark.parametrize("line", routing_verdict.declared_lines(),
                             ids=lambda line: line["verdict"])
    def test_every_pattern_is_anchored_at_the_start(self, line):
        assert line["pattern"].startswith("^")

    @pytest.mark.parametrize("line", routing_verdict.declared_lines(),
                             ids=lambda line: line["verdict"])
    def test_every_line_matches_its_own_example(self, line):
        assert routing_verdict.declared_verdict(line["example"]) == line["verdict"]

    @pytest.mark.parametrize("line", routing_verdict.declared_lines(),
                             ids=lambda line: line["verdict"])
    def test_every_line_ships_the_adversarial_lines_the_card_names(self, line):
        hostile = line.get("adversarial") or []
        assert "No operator step: this is code" in hostile
        assert "The operator step: is below" in hostile
        assert any(h.strip().strip("*").rstrip().endswith(":") for h in hostile), (
            "no adversarial line with nothing after the colon"
        )
        assert any(h.lstrip().startswith(("```", "~~~")) for h in hostile), (
            "no adversarial line inside fenced code"
        )
        for text in hostile:
            assert routing_verdict.declared_verdict(text) is None, text

    def _broken(self) -> dict:
        return json.loads(json.dumps(routing_verdict.load()))

    def test_the_config_check_refuses_an_unanchored_pattern(self):
        broken = self._broken()
        broken["declared_lines"]["lines"][0]["pattern"] = "operator step:"
        problems = routing_verdict.config_problems(broken)
        assert any("declared line" in p and "anchor" in p for p in problems), problems

    def test_the_config_check_refuses_a_line_with_no_adversarial_fixture(self):
        broken = self._broken()
        broken["declared_lines"]["lines"][0].pop("adversarial", None)
        problems = routing_verdict.config_problems(broken)
        assert any("declared line" in p and "adversarial" in p for p in problems), problems

    def test_the_config_check_refuses_a_line_that_misses_its_own_example(self):
        broken = self._broken()
        broken["declared_lines"]["lines"][0]["example"] = "Nothing declared here."
        problems = routing_verdict.config_problems(broken)
        assert any("declared line" in p and "example" in p for p in problems), problems

    def test_the_config_check_refuses_an_adversarial_line_that_matches(self):
        broken = self._broken()
        broken["declared_lines"]["lines"][0]["adversarial"].append(
            "**Operator step:** this one declares")
        problems = routing_verdict.config_problems(broken)
        assert any("adversarial" in p and "this one declares" in p for p in problems), problems

    def test_the_published_order_names_the_line_third(self):
        order = routing_verdict.precedence()
        assert len(order) == 5
        assert "Operator step:" in order[2]
        assert "acceptance-criteria" in order[3]
        rendered = routing_verdict.render_markdown()
        assert f"3. {order[2]}" in rendered


# ===========================================================================
# 2 and 3 (precedence 3): read what the acceptance criteria actually require
# ===========================================================================
INTERACTIVE_CARD = """\
The console signs you out every hour.

## Acceptance criteria
- [ ] sign in, force the access token past `exp`, and confirm the session
      continues with no prompt
"""

# Written the way this workspace's UI cards are really written — the phrases
# come from DRE-1829 and DRE-1289, not from imagination. The first version of
# this fixture said "pixel-identical", which no card in the workspace has ever
# written (DRE-2831); the rule passed the test and fired on nothing.
VISUAL_CARD = """\
The board columns do not match the design.

## Acceptance criteria
- [ ] the board renders one column per lane at desktop width
- [ ] no hardcoded hex — all colours via design tokens
"""

PLAIN_CARD = """\
Widen alembic_version.

## Acceptance criteria
- [ ] the column is varchar(255)
- [ ] a single-head test guards the chain
"""


class TestTheAcceptanceCriteriaAreTheRule:
    def test_an_interactive_flow_is_no_longer_routed_to_a_person(self):
        """DRE-6227: the `interactive` signal sent six code cards in a week to
        Hand-work on a phrase. A criterion that names a flow is now read like
        any other: it names no rendered outcome, so it is a judgement call."""
        decision = routing_verdict.route("Refresh the session", INTERACTIVE_CARD, [])
        assert decision.verdict is None
        assert decision.source == "judgement"
        assert decision.needs_model is True

    def test_static_visual_fidelity_routes_fleet(self):
        """`qa-review.yml` runs a visual-QA stage (DRE-1481): it installs
        chromium via Playwright, screenshots the changed screens, and hands the
        critic both the design PNG and the render. Screenshotting a screen is
        not driving a flow."""
        decision = routing_verdict.route("Fix the board columns", VISUAL_CARD, [])
        assert decision.verdict == "FLEET"
        assert decision.source == "criteria"

    def test_the_visual_stage_this_rests_on_really_exists(self):
        """The claim above is only true while the stage is live. If the critic
        stops being handed both images, static visual fidelity stops being
        FLEET-checkable and this rule is wrong."""
        source = (ROOT / "scripts" / "visual_qa_context.py").read_text(encoding="utf-8")
        assert "Read BOTH images and compare" in source

    def test_a_static_visual_criterion_that_mentions_signing_in_still_routes_fleet(self):
        """THE ADVERSARIAL CASE for the split this card had wrong. "the sign-in
        screen renders identically to the design" names a screen, not a flow."""
        card = (
            "## Acceptance criteria\n"
            "- [ ] the sign-in screen renders identically to the design PNG\n"
        )
        assert routing_verdict.route("Restyle the login screen", card, []).verdict == "FLEET"

    def test_a_card_with_no_interactive_or_visual_signal_is_a_judgement_call(self):
        decision = routing_verdict.route("Widen alembic_version", PLAIN_CARD, [])
        assert decision.verdict is None
        assert decision.source == "judgement"
        assert decision.needs_model is True

    def test_a_card_with_no_acceptance_criteria_needs_work(self):
        """Route on the card's own stated exit condition. No exit condition, no
        route — and the missing thing is named."""
        decision = routing_verdict.route("Make search better", "Search is slow.", [])
        assert decision.verdict == "NEEDS WORK"
        assert "acceptance criteria" in decision.reason.lower()
        assert decision.needs_model is False

    def test_criteria_inside_a_code_fence_are_not_criteria(self):
        card = (
            "## Acceptance criteria\n"
            "```\n"
            "- [ ] sign in and confirm the session continues\n"
            "```\n"
        )
        assert routing_verdict.acceptance_criteria(card) == []

    def test_only_checkbox_items_count_as_criteria(self):
        """Prose that happens to state a rendered outcome is not the card's
        stated exit condition — the same mention-versus-declaration line
        DRE-2670 turned on."""
        card = (
            "The wizard renders a blank step today.\n\n"
            "## Acceptance criteria\n"
            "- [ ] the wizard state machine has unit tests\n"
        )
        assert routing_verdict.route("Wizard state machine", card, []).verdict is None

    @pytest.mark.parametrize(
        "criterion",
        [
            "- [ ] sign in, force the token past expiry, and confirm the session holds",
            "- [ ] confirm in production that the alert fires",
            # The prose this workspace really writes for the same thing —
            # `walk through` is one of the phrases DRE-2831 found matching no
            # card at all, and the vocabulary no longer carries it.
            "- [ ] the invite flow is driven by hand and the email arrives",
        ],
    )
    def test_live_state_and_interactive_criteria_route_fleet_or_judgement(self, criterion):
        """Each of these routed WORKBENCH until DRE-6227. Watching a change run
        after it ships is a proof observation or a follow-up card, never a
        reason to hold the build."""
        card = f"## Acceptance criteria\n{criterion}\n"
        decision = routing_verdict.route("A card", card, [])
        assert decision.verdict in ("FLEET", None), decision.reason
        assert decision.verdict != "WORKBENCH"

    @pytest.mark.parametrize(
        "criterion",
        [
            "- [ ] the sign-in screen renders identically to the design",
            "- [ ] the login button matches the design PNG",
            "- [ ] the production config is read from an env var",
        ],
    )
    def test_criteria_that_merely_mention_the_words_do_not_route_workbench(self, criterion):
        card = f"## Acceptance criteria\n{criterion}\n"
        assert routing_verdict.route("A card", card, []).verdict != "WORKBENCH"


# ===========================================================================
# 7: an epic is never given a buildability verdict
# ===========================================================================
EPIC_BODY = """\
The wave that makes intake honest.

## Acceptance criteria
- [ ] every child ships behind a green harness
"""


class TestAnEpicGetsAPlanTest:
    def test_an_epic_is_never_given_a_buildability_verdict(self):
        """"Could an agent build this unattended" is meaningless for a card the
        planner owns."""
        for title, labels, children, shape in (
            ("[EPIC] Wave 1.5", [], False, None),
            ("Wave 1.5", [], True, None),
            # The stamp, not the label: `agent:planner` says the planner owns
            # the card (DRE-3038), and every card dispatched to `plan.yml` from
            # Planning carries it — including every one-off.
            ("Wave 1.5", ["agent:planner"], False, "epic"),
        ):
            decision = routing_verdict.route(
                title, EPIC_BODY, labels, has_children=children, shape=shape
            )
            assert decision.verdict is None, f"{title!r} was given {decision.verdict}"
            assert decision.source == "epic"

    def test_the_planner_label_alone_does_not_make_a_card_an_epic(self):
        """The finding DRE-3038 closed: every one-off dispatched from Planning
        wears `agent:planner`, so this branch answered "epic, no verdict" for
        all of them and the whole precedence below never ran."""
        decision = routing_verdict.route(
            "Trim the trailing slash", EPIC_BODY, ["agent:planner"], has_children=False
        )
        assert decision.source != "epic"
        assert decision.plan_questions == (), "it is not given a plan test either"
        # It reaches the criteria rule, which is the whole point — a body with
        # no criteria at all lands on NEEDS WORK rather than on silence.
        assert routing_verdict.route(
            "Trim the trailing slash", "Just do the thing.", ["agent:planner"]
        ).verdict == "NEEDS WORK"

    def test_an_epic_carrying_a_role_label_is_still_not_routed(self):
        """Precedence 1 must not fire on an epic: an epic labelled `agent:ops`
        is an epic, not an operator card."""
        decision = routing_verdict.route(
            "[EPIC] The ops wave", EPIC_BODY, ["agent:ops"], has_children=True
        )
        assert decision.verdict is None
        assert decision.source == "epic"

    def test_a_well_formed_epic_passes_its_plan_test(self):
        assert routing_verdict.plan_test(
            EPIC_BODY,
            [["repo:bureau-pipeline", "agent:engineer"],
             ["repo:bureau-pipeline", "agent:devops"]],
        ) == ()

    def test_an_epic_with_no_children_fails_the_plan_test(self):
        missing = routing_verdict.plan_test(EPIC_BODY, [])
        assert any("child" in m for m in missing), missing

    def test_a_child_with_no_inheritable_labels_fails_the_plan_test(self):
        missing = routing_verdict.plan_test(EPIC_BODY, [["agent:engineer"], []])
        assert any("label" in m for m in missing), missing

    def test_an_epic_with_no_acceptance_criterion_for_the_set_fails(self):
        missing = routing_verdict.plan_test(
            "A wave.", [["repo:bureau-pipeline", "agent:engineer"]]
        )
        assert any("acceptance" in m for m in missing), missing

    def test_the_plan_test_never_asks_whether_an_agent_could_build_it(self):
        """The findings name plan defects — children, labels, a criterion for
        the set. None of the five buildability routes may appear."""
        missing = routing_verdict.plan_test("A wave.", [])
        for finding in missing:
            for name in THE_FIVE:
                assert name not in finding


# ===========================================================================
# 6: a PARKED card is never reported as stalled by any sweep
# ===========================================================================
PARKED_COMMENT = routing_verdict.verdict_comment(
    "PARKED", "well-formed and deliberately not to be built until the wave closes"
)


class TestParkedIsNeverStalled:
    def test_is_parked_reads_the_marker(self):
        assert routing_verdict.is_parked([PARKED_COMMENT]) is True
        assert routing_verdict.is_parked(["🤖 dispatched", "parked, I think"]) is False

    def test_the_stranded_watchdog_leaves_a_parked_card_alone(self):
        board = _StallBoard("Todo", [PARKED_COMMENT])
        assert board.run(reconcile.flag_stranded) == set()
        assert board.posted == [] and board.labelled == []

    def test_the_planning_watchdog_leaves_a_parked_card_alone(self):
        board = _StallBoard("Planning", [PARKED_COMMENT])
        assert board.run(reconcile.flag_stalled_planning) == set()
        assert board.posted == [] and board.labelled == []

    def test_guard_the_guard_an_unparked_card_in_the_same_shape_is_flagged(self):
        assert _StallBoard("Todo", []).run(reconcile.flag_stranded) == {"DRE-2799"}
        planning = _StallBoard("Planning", [])
        assert planning.run(reconcile.flag_stalled_planning) == {"DRE-2799"}
        assert planning.states == [("DRE-2799", reconcile.PARKED_STATE)], (
            "an unparked stalled card is escalated, not left in Planning"
        )

    def test_every_stall_reporter_consults_the_parked_check(self):
        """Structural, so a THIRD stall sweep cannot be added that skips it —
        the criterion says "any sweep", not "the two that exist today"."""
        reporters = [
            name for name in dir(reconcile)
            if name.startswith("flag_stranded") or name.startswith("flag_stalled")
        ]
        assert len(reporters) >= 2, reporters
        for name in reporters:
            source = inspect.getsource(getattr(reconcile, name))
            assert "is_parked" in source, (
                f"reconcile.{name} reports stalls without consulting "
                "routing_verdict.is_parked — a PARKED card would be reported"
            )


# ===========================================================================
# The promoter reads the verdict: WORKBENCH must not be DISPATCHED
#
# DRE-3385 separated the two questions this class used to run together. The
# sweep carries a card to the lane its verdict names, and WORKBENCH/OPERATOR
# name `Hand-work` (DRE-5322; `Todo` before) — so they are promoted, marked with
# their verdict's own marks (`operator-step` + `no-code` for OPERATOR, none for
# WORKBENCH since DRE-6227), and no run is sent at them. What "must not be
# dispatched" protects is the RUN, and that is now the lane plus the relay's own
# guard (DRE-3341), not the card being left in a lane nothing ever moves it out
# of.
# ===========================================================================
class TestThePromoterRoutesOnTheVerdict:
    def test_a_fleet_card_promotes(self):
        board = _PromotionBoard([routing_verdict.verdict_comment("FLEET", "unit-testable")])
        assert board.promote() == 1
        assert board.advanced == [("DRE-2799", "In Progress", reconcile.QUEUE_FROM)]
        assert board.labelled == []

    @pytest.mark.parametrize("verdict", ["WORKBENCH", "OPERATOR"])
    def test_a_person_s_card_is_promoted_and_marked_but_never_dispatched(self, verdict):
        board = _PromotionBoard([routing_verdict.verdict_comment(verdict, "because")])
        assert board.promote() == 1
        # To the verdict's own lane, Hand-work, since DRE-5322.
        assert board.advanced == [("DRE-2799", routing_verdict.destination(verdict), reconcile.QUEUE_FROM)]
        assert board.advanced[0][1] == "Hand-work"
        assert [l for _, l in board.labelled] == list(routing_verdict.marks(verdict))
        receipt = "\n".join(b for _, b in board.posted)
        assert "nothing was dispatched" in receipt

    @pytest.mark.parametrize("verdict", ["PARKED", "NEEDS WORK"])
    def test_a_card_routed_away_from_todo_is_not_moved_at_all(self, verdict):
        board = _PromotionBoard([routing_verdict.verdict_comment(verdict, "because")])
        assert board.promote() == 0
        assert board.advanced == []
        assert board.labelled == []

    def test_the_refusal_names_the_destination_and_the_actor_once(self):
        board = _PromotionBoard(
            [routing_verdict.verdict_comment("PARKED", "deliberately not built")]
        )
        board.promote()
        assert board.surfaced_once(routing_verdict.NOT_FLEET_TAG)
        notice = "\n".join(b for _, b in board.posted)
        assert routing_verdict.destination("PARKED") in notice
        assert routing_verdict.actor("PARKED") in notice

    def test_a_card_with_no_verdict_at_all_is_refused(self):
        """It used to promote: "refusing the whole verdictless board today
        would freeze it rather than route it" was true while nothing wrote a
        verdict at planning exit, and stopped being true once everything did.
        What it cost in between is DRE-3039 — a `PROOF:` card handed to an
        engineer agent the moment its siblings reached Done."""
        board = _PromotionBoard([])
        assert board.promote() == 0
        assert board.advanced == []
        assert board.surfaced_once(routing_verdict.NO_VERDICT_TAG)

    def test_a_conflicting_pair_of_verdicts_is_refused_not_guessed(self):
        board = _PromotionBoard([
            routing_verdict.verdict_comment("FLEET", "unit-testable"),
            routing_verdict.verdict_comment("WORKBENCH", "drives an auth flow"),
        ])
        assert board.promote() == 0

    def test_the_backlog_query_still_fetches_the_comments_the_verdict_lives_in(self):
        import door_reads
        import linear_ops

        # The window is `linear_ops.COMMENT_WINDOW_GQL` — one definition, and
        # the fifty NEWEST comments, which is where a re-planned card's live
        # verdict is (DRE-3250). The Backlog read is the read door's copy since
        # DRE-9308, and the live re-check of one card keeps its own query.
        assert linear_ops.COMMENT_WINDOW_GQL in door_reads._card_selection(
            linear_ops.COMMENT_WINDOW, True)
        assert linear_ops.COMMENT_WINDOW_GQL in reconcile._LIVE_QUEUED_QUERY


# ===========================================================================
# A verdict approves one trip through Planning (DRE-4962)
# ===========================================================================
#: When the verdict was written, and the moments either side of it. DRE-2897's
#: real shape: one FLEET verdict at its Planning exit on 2026-09-04, then weeks
#: in Intake, a night in Green Light, and a console move back to Backlog.
VERDICT_AT = "2026-09-04T16:00:00.000Z"
EXIT_AT = "2026-09-04T16:00:05.000Z"


def _move(at, frm, to):
    return {"at": at, "from": frm, "to": to}


#: The history the first criterion names, all of it AFTER the verdict.
SENT_BACK = [
    _move(EXIT_AT, "Planning", "Backlog"),
    _move("2026-09-05T10:00:00.000Z", "Backlog", "Intake"),
    _move("2026-09-25T22:00:00.000Z", "Intake", "Green Light"),
    _move("2026-09-26T08:00:00.000Z", "Green Light", "Intake"),
    _move("2026-09-26T15:35:34.000Z", "Intake", "Backlog"),
]


class TestAStaleVerdictIsNotAnApproval:
    """The sweep promoted DRE-2897 on a 22-day-old verdict five minutes after
    the console moved it to Backlog. A card that has been back in Intake,
    Green Light, Triage or a closed lane since its newest verdict stays in
    Backlog, says why once, and nothing is built."""

    def test_the_lanes_it_names_are_lanes_the_contract_carries(self):
        lanes = set(lane_contract.lane_names(contract=lane_contract.load()))
        assert set(routing_verdict.STALE_VERDICT_LANES) <= lanes
        assert set(routing_verdict.STALE_VERDICT_LANES) == {
            "Intake", "Green Light", "Triage", "Canceled", "Duplicate", "Done",
        }

    def test_the_verdict_time_is_the_newest_verdict_comment(self):
        nodes = [
            {"body": "a note", "createdAt": "2026-09-10T00:00:00.000Z"},
            {"body": routing_verdict.verdict_comment("FLEET", "one PR"),
             "createdAt": "2026-09-04T16:00:00.000Z"},
            {"body": routing_verdict.verdict_comment("FLEET", "again"),
             "createdAt": "2026-09-06T16:00:00.000Z"},
            {"body": "🚨 routing-not-fleet: quotes 🧭 routing-verdict: **FLEET**",
             "createdAt": "2026-09-09T00:00:00.000Z"},
        ]
        assert routing_verdict.newest_verdict_at(nodes) == "2026-09-06T16:00:00.000Z"
        assert routing_verdict.newest_verdict_at(nodes[:1]) is None

    def test_entering_a_listed_lane_after_the_verdict_is_stale(self):
        assert routing_verdict.lanes_entered_since(SENT_BACK, VERDICT_AT) == (
            "Intake", "Green Light",
        )

    def test_a_listed_lane_entered_before_the_verdict_is_not(self):
        """An epic child adopted from Intake: the verdict is written while it
        is already there, and its next move enters Backlog."""
        moves = [
            _move("2026-09-01T00:00:00.000Z", None, "Intake"),
            _move("2026-09-04T16:00:09.000Z", "Intake", "Backlog"),
        ]
        assert routing_verdict.lanes_entered_since(moves, VERDICT_AT) == ()

    def test_a_second_planning_exit_is_a_fresh_approval(self):
        """The planning exit does not re-stamp a verdict the card already
        carries (`stamp_refusal`: "nothing to add"), so the exit itself is
        what a second trip leaves behind. Without this a re-planned card
        would be refused forever, and the notice's own remedy would be a lie."""
        moves = SENT_BACK + [
            _move("2026-09-26T16:00:00.000Z", "Backlog", "Planning"),
            _move("2026-09-26T16:30:00.000Z", "Planning", "Backlog"),
        ]
        assert routing_verdict.lanes_entered_since(moves, VERDICT_AT) == ()

    def test_a_planning_exit_into_a_listed_lane_approves_nothing(self):
        moves = SENT_BACK[:-1] + [
            _move("2026-09-26T09:00:00.000Z", "Intake", "Planning"),
            _move("2026-09-26T09:30:00.000Z", "Planning", "Green Light"),
            _move("2026-09-26T10:00:00.000Z", "Green Light", "Backlog"),
        ]
        assert "Green Light" in routing_verdict.lanes_entered_since(moves, VERDICT_AT)

    def test_an_epic_green_light_after_the_lane_is_a_fresh_approval(self):
        """A child cut over to Intake and adopted under an epic keeps the
        verdict it already had; the epic's green light is its approval."""
        assert routing_verdict.lanes_entered_since(
            SENT_BACK, VERDICT_AT, approved_at="2026-09-26T16:00:00.000Z"
        ) == ()

    def test_the_refusal_opens_with_its_own_tag(self):
        notice = routing_verdict.stale_verdict_refusal(
            "DRE-2897", _nodes_with_verdict("FLEET"), SENT_BACK)
        assert notice.startswith(f"🚨 {routing_verdict.STALE_VERDICT_TAG}: DRE-2897")
        assert routing_verdict.refusal_tag(notice) == "stale-verdict"
        assert "2026-09-04" in notice
        assert "Intake" in notice and "Green Light" in notice
        assert "Planning" in notice

    def test_its_needle_cannot_match_the_critic_verdict_watchdog(self):
        """The sweep already posts `stale-verdict-watchdog` on cards whose PR
        verdict is behind its head, and the once-only check counts by
        substring. A bare `stale-verdict` needle would read that comment as
        this notice and never post it."""
        needle = routing_verdict.STALE_VERDICT_NEEDLE
        assert needle not in f"🚨 {reconcile.STALE_VERDICT_TAG} PR #1 @abc: x"
        assert reconcile.STALE_VERDICT_TAG not in needle

    # --- the sweep ---------------------------------------------------------

    def test_a_parentless_card_sent_back_is_refused_and_not_moved(self):
        board = _StaleBoard("FLEET", SENT_BACK, parent=None)
        assert board.promote() == 0
        assert board.advanced == []
        assert board.surfaced_once(routing_verdict.STALE_VERDICT_NEEDLE)

    def test_a_child_escalated_after_its_verdict_and_sent_back_is_parked(self):
        """Green Light → Backlog after the verdict is the console's Send back,
        and a send-back means no: the card leaves the queue for Intake under
        its own notice, never the stale-verdict refusal (DRE-9986)."""
        moves = [
            _move(EXIT_AT, "Planning", "Backlog"),
            _move("2026-09-10T00:00:00.000Z", "Backlog", "Todo"),
            _move("2026-09-10T00:05:00.000Z", "Todo", "In Progress"),
            _move("2026-09-10T00:40:00.000Z", "In Progress", "Green Light"),
            _move("2026-09-11T09:00:00.000Z", "Green Light", "Backlog"),
        ]
        board = _StaleBoard(
            "FLEET", moves,
            parent={"identifier": "DRE-2700", "state": {"name": "In Progress"}},
            green_light="2026-09-01T00:00:00.000Z",
        )
        assert board.promote() == 0
        assert board.advanced == [("DRE-2799", "Intake", reconcile.QUEUE_FROM)]
        assert board.surfaced_once(routing_verdict.SENT_BACK_NEEDLE)
        assert not any(routing_verdict.STALE_VERDICT_NEEDLE in b for _, b in board.posted)

    def test_a_planning_exit_promotes_as_today(self):
        board = _StaleBoard("FLEET", [_move(EXIT_AT, "Planning", "Backlog")], parent=None)
        assert board.promote() == 1
        assert board.advanced == [("DRE-2799", "In Progress", reconcile.QUEUE_FROM)]
        assert board.reads == ["DRE-2799"]

    def test_a_build_run_s_park_promotes_once_its_blockers_clear(self):
        moves = [
            _move(EXIT_AT, "Planning", "Backlog"),
            _move("2026-09-10T00:00:00.000Z", "Backlog", "Todo"),
            _move("2026-09-10T00:05:00.000Z", "Todo", "In Progress"),
            _move("2026-09-10T00:50:00.000Z", "In Progress", "Backlog"),
        ]
        board = _StaleBoard("FLEET", moves, parent=None, blocker_state="In Progress")
        assert board.promote() == 0
        assert board.advanced == []
        board.card["inverseRelations"]["nodes"][0]["issue"]["state"]["name"] = "Done"
        assert board.promote() == 1
        assert board.advanced == [("DRE-2799", "In Progress", reconcile.QUEUE_FROM)]
        assert not any(routing_verdict.STALE_VERDICT_NEEDLE in b for _, b in board.posted)

    def test_the_history_is_read_only_for_a_card_that_passed_every_other_gate(self):
        """The read costs the quota every sweep shares, so it is the LAST gate:
        a card any other gate holds never buys it."""
        held = {
            "DRE-2801": _stale_card("DRE-2801", [], parent=None),  # no verdict
            "DRE-2802": _stale_card("DRE-2802", _nodes_with_verdict("PARKED"), parent=None),
            "DRE-2803": _stale_card("DRE-2803", _nodes_with_verdict("FLEET"), parent=None,
                                    labels=[reconcile.HOLD_LABEL]),
            "DRE-2804": _stale_card("DRE-2804", _nodes_with_verdict("FLEET"), parent=None,
                                    blocker_state="In Progress"),
            "DRE-2805": _stale_card(
                "DRE-2805", _nodes_with_verdict("FLEET"),
                parent={"identifier": "DRE-2700", "state": {"name": "Planning"}}),
        }
        passing = _stale_card("DRE-2806", _nodes_with_verdict("FLEET"), parent=None)
        board = _StaleBoard("FLEET", SENT_BACK, parent=None,
                            cards=[*held.values(), passing])
        assert board.promote() == 0
        assert board.reads == ["DRE-2806"]

    def test_a_card_the_wip_cap_holds_never_buys_the_read(self):
        board = _StaleBoard("FLEET", SENT_BACK, parent=None)
        assert board.promote(active_count=reconcile.MAX_WIP) == 0
        assert board.reads == []

    def test_the_refusal_is_posted_once_across_sweeps(self):
        board = _StaleBoard("FLEET", SENT_BACK, parent=None)
        board.promote()
        board.promote()
        board.promote()
        notices = [b for _, b in board.posted if routing_verdict.STALE_VERDICT_NEEDLE in b]
        assert len(notices) == 1
        assert "2026-09-04" in notices[0]
        assert "Intake" in notices[0] and "Green Light" in notices[0]

    def test_a_card_carrying_a_watchdog_comment_still_hears_it(self):
        board = _StaleBoard("FLEET", SENT_BACK, parent=None)
        board.card["comments"]["nodes"].append({
            "body": f"🚨 {reconcile.STALE_VERDICT_TAG} PR #9 @abc: behind its head",
            "createdAt": "2026-09-12T00:00:00.000Z",
        })
        board.posted.append(("DRE-2799", board.card["comments"]["nodes"][-1]["body"]))
        board.promote()
        assert board.surfaced_once(routing_verdict.STALE_VERDICT_NEEDLE)

    def test_a_person_s_card_sent_back_is_refused_too(self):
        board = _StaleBoard("WORKBENCH", SENT_BACK, parent=None)
        assert board.promote() == 0
        assert board.advanced == []

    def test_an_unreadable_history_holds_the_card_and_says_nothing_on_it(self):
        """Unknown is not "not stale". The card waits one sweep; a notice
        claiming a lane it may never have entered would be a confident wrong
        answer (standards/console-honesty.md)."""
        board = _StaleBoard("FLEET", None, parent=None)
        assert board.promote() == 0
        assert board.advanced == []
        assert board.posted == []

    def test_the_history_reader_never_raises(self):
        with patch.object(routing_verdict, "_read_state_history",
                          side_effect=RuntimeError("linear down")):
            assert routing_verdict.lane_moves("DRE-2799") is None


# ===========================================================================
# The route is written down
# ===========================================================================
class TestTheRouteIsWrittenDown:
    def test_the_queue_clauses_state_the_stale_verdict_rule(self):
        # The queue's clauses are Queued's since Backlog began retiring (DRE-6753).
        backlog = lane_contract.lane("Queued", contract=lane_contract.load())
        assert "`stale-verdict`" in backlog["clauses"]["exit"]["text"]
        assert "Green Light" in backlog["clauses"]["writers"]["text"]
        assert "send" in backlog["clauses"]["writers"]["text"].lower()
        rendered = (ROOT / "docs" / "lane-contract.md").read_text(encoding="utf-8")
        assert "`stale-verdict`" in rendered

    def test_the_standard_names_the_five_routes(self):
        text = (ROOT / "standards" / "card-quality.md").read_text(encoding="utf-8")
        for name in THE_FIVE:
            assert name in text, f"{name} is not in the card-quality standard"

    def test_the_lane_contract_no_longer_waits_on_this_card_for_the_vocabulary(self):
        """Four of the contract's Backlog and Todo clauses named DRE-2724 as the
        thing they were waiting on. The vocabulary exists now, so a `pending`
        that still reads "waiting on DRE-2724" is the drift this wave keeps
        arriving at. Naming the card as what SHIPPED is fine — what may not
        survive is the clause saying it is still owed."""
        stale = ("DRE-2724", "DRE-2724 writes routing verdicts")
        for clause in lane_contract.clauses(lane_contract.load()):
            if clause.lane in ("Queued", "Todo"):
                assert (clause.pending or "").strip() not in stale, clause.id

    def test_the_lane_contract_carries_the_vocabulary_it_used_to_wait_for(self):
        contract = lane_contract.load()
        backlog = lane_contract.lane("Queued", contract=contract)
        assert "routing verdict" in backlog["clauses"]["entrance"]["text"]
        # The queue's exit names all three routes the sweep carries, and says
        # where each goes: FLEET to In Progress, WORKBENCH and OPERATOR to
        # Hand-work (DRE-5322) — the old start lane said so too until it began
        # retiring (DRE-7129) — and Hand-work's entrance is the clause that
        # names the person's mark: `operator-step` since DRE-6227, never
        # `hand-built`.
        for name in ("FLEET", "WORKBENCH", "OPERATOR"):
            assert name in backlog["clauses"]["exit"]["text"]
        assert "Hand-work" in backlog["clauses"]["exit"]["text"]
        hand_work = lane_contract.lane("Hand-work", contract=contract)
        assert (f"`{routing_verdict.OPERATOR_STEP_LABEL}`"
                in hand_work["clauses"]["entrance"]["text"])

    def test_no_claim_is_made_that_a_specific_card_proved_the_need(self):
        """DRE-2695 was cited as a card that "could not have closed". It closed:
        attempt 2 opened PR #2133 and the card went Done. There is no baseline
        yet, and pretending otherwise is the failure this wave exists to
        remove."""
        for path in (CONFIG, ROOT / "scripts" / "routing_verdict.py",
                     ROOT / "docs" / "routing-verdicts.md"):
            assert "DRE-2695" not in path.read_text(encoding="utf-8"), path

    def test_the_blocker_regex_is_described_in_the_past_tense(self):
        """`_BLOCKER_LINE` is anchored — it stopped being a bare substring match
        on 2026-08-23, a day before this card was written. Say "was"."""
        source = (ROOT / "scripts" / "routing_verdict.py").read_text(encoding="utf-8")
        if "_BLOCKER_LINE" in source:
            assert re.search(r"_BLOCKER_LINE\b[^.]*\bWAS\b", source), (
                "the reference to _BLOCKER_LINE must say it WAS a substring "
                "match — it was anchored by DRE-2670 before this card existed"
            )


# ===========================================================================
# harnesses
# ===========================================================================
def _card(state, comments):
    return {
        "id": "uuid-2799",
        "identifier": "DRE-2799",
        "title": "a card",
        "description": "## Acceptance criteria\n- [ ] it works",
        "createdAt": "2026-08-01T00:00:00.000Z",
        "updatedAt": "2026-01-01T00:00:00.000Z",  # ancient: past every window
        "state": {"name": state},
        "parent": {"identifier": "DRE-2700", "state": {"name": "In Progress"}},
        "labels": {"nodes": [{"name": "repo:bureau-pipeline"},
                             {"name": "agent:engineer"}]},
        "comments": {"nodes": [{"body": b} for b in comments]},
        "inverseRelations": {"nodes": []},
    }


class _StallBoard:
    """One ancient card in a swept lane, with every other exemption closed — so
    the only thing that can spare it is its routing verdict."""

    def __init__(self, state, comments):
        self.card = _card(state, comments)
        self.comments = list(comments)
        self.posted: list[tuple[str, str]] = []
        self.labelled: list[tuple[str, str]] = []
        #: The stalled-Planning watchdog MOVES the card since DRE-4124 rather
        #: than labelling it, so the move is a write this board has to record.
        #: Unpatched it reached the live API, the escalation's write failed,
        #: and the card read as un-flagged — a guard-the-guard that went green
        #: on a card the sweep never spared.
        self.states: list[tuple[str, str]] = []

    def run(self, fn):
        with patch.object(reconcile, "REPO_SLUG", "bureau-pipeline"), patch.object(
            reconcile, "active_cards", return_value=[self.card]
        ), patch.object(
            reconcile.linear_ops, "comment_bodies", return_value=self.comments
        ), patch.object(
            reconcile.linear_ops, "cmd_comment",
            side_effect=lambda i, b: self.posted.append((i, b)),
        ), patch.object(
            reconcile.linear_ops, "cmd_state",
            side_effect=lambda i, lane, *rest: self.states.append((i, lane)),
        ), patch.object(
            reconcile.linear_ops, "add_label",
            side_effect=lambda i, label: self.labelled.append((i, label)),
        ):
            # flag_stranded folds in flag_stalled_planning, which skips this
            # card on its own `state != "Planning"` clause — no patch needed.
            return fn()


class _PromotionBoard:
    """`reconcile.promote_ready` over ONE Backlog child of an active epic, with
    every other gate open — so the only thing that can hold the card is its
    routing verdict."""

    def __init__(self, comments):
        self.card = _card("Backlog", comments)
        self.advanced: list[tuple[str, str, str]] = []
        self.posted: list[tuple[str, str]] = []
        self.labelled: list[tuple[str, str]] = []

    def promote(self) -> int:
        with patch.object(reconcile, "REPO_SLUG", "bureau-pipeline"), patch.object(
            reconcile, "backlog_children", return_value=[self.card]
        ), patch.object(
            reconcile, "epic_blockers_unmet", return_value=False
        ), patch.object(
            reconcile.mid_epic, "last_green_light", return_value=None
        ), patch.object(
            # The promoter stamps a hand-built card's marks before it moves it
            # (DRE-3385). Unmocked, the real write fails and the refusal under
            # test would be indistinguishable from a broken label call.
            reconcile.linear_ops, "add_label",
            side_effect=lambda i, label: self.labelled.append((i, label)),
        ), patch.object(
            reconcile.linear_ops, "cmd_advance",
            side_effect=lambda i, to, frm: self.advanced.append((i, to, frm)),
        ), patch.object(
            reconcile.linear_ops, "cmd_comment",
            side_effect=lambda i, b: self.posted.append((i, b)),
        ), patch.object(
            reconcile.linear_ops, "count_comments",
            side_effect=lambda i, needle, **kw: sum(
                1 for pi, pb in self.posted if pi == i and needle in pb
            ),
        ):
            return reconcile.promote_ready(active_count=0)

    def surfaced_once(self, tag):
        return len([b for i, b in self.posted if tag in b]) == 1


def _nodes_with_verdict(name):
    return [
        {"body": "filed", "createdAt": "2026-09-01T00:00:00.000Z"},
        {"body": routing_verdict.verdict_comment(name, "because"), "createdAt": VERDICT_AT},
    ]


def _stale_card(identifier, nodes, *, parent, labels=(), blocker_state=None):
    card = _card("Backlog", [])
    card["identifier"] = identifier
    card["parent"] = parent
    card["comments"] = {"nodes": [dict(n) for n in nodes]}
    card["labels"]["nodes"] += [{"name": label} for label in labels]
    if blocker_state is not None:
        card["inverseRelations"]["nodes"] = [{
            "type": "blocks",
            "issue": {"identifier": "DRE-2798", "state": {"name": blocker_state}},
        }]
    return card


class _StaleBoard:
    """`reconcile.promote_ready` with every other gate open and the card's lane
    history served from `moves` — None is a history Linear could not return.
    `reads` records every card the history was bought for."""

    def __init__(self, verdict, moves, *, parent, green_light=None,
                 blocker_state=None, cards=None):
        self.card = _stale_card("DRE-2799", _nodes_with_verdict(verdict),
                                parent=parent, blocker_state=blocker_state)
        self.cards = cards if cards is not None else [self.card]
        self.moves = moves
        self.green_light = green_light
        self.reads: list[str] = []
        self.advanced: list[tuple[str, str, str]] = []
        self.posted: list[tuple[str, str]] = []

    def _read(self, identifier):
        self.reads.append(identifier)
        return None if self.moves is None else list(self.moves)

    def promote(self, active_count=0) -> int:
        with patch.object(reconcile, "REPO_SLUG", "bureau-pipeline"), patch.object(
            reconcile, "backlog_children", return_value=self.cards
        ), patch.object(
            reconcile, "epic_blockers_unmet", return_value=False
        ), patch.object(
            reconcile.mid_epic, "last_green_light", return_value=self.green_light
        ), patch.object(
            # The epic's own gates are not under test here; the green light is
            # only what the stale check reads as the epic's approval.
            reconcile.plan_critic, "promotion_refusal", return_value=None
        ), patch.object(
            reconcile.mid_epic, "promotion_refusal", return_value=None
        ), patch.object(
            reconcile, "epic_thread", return_value=[]
        ), patch.object(
            reconcile.routing_verdict, "lane_moves", side_effect=self._read
        ), patch.object(
            reconcile.linear_ops, "add_label", return_value=None
        ), patch.object(
            reconcile.linear_ops, "cmd_advance",
            side_effect=lambda i, to, frm, *flags: self.advanced.append((i, to, frm)),
        ), patch.object(
            reconcile.linear_ops, "cmd_comment",
            side_effect=lambda i, b: self.posted.append((i, b)),
        ), patch.object(
            reconcile.linear_ops, "count_comments",
            side_effect=lambda i, needle, **kw: sum(
                1 for pi, pb in self.posted if pi == i and needle in pb
            ),
        ):
            return reconcile.promote_ready(active_count=active_count)

    def surfaced_once(self, needle):
        return len([b for i, b in self.posted if needle in b]) == 1


# ===========================================================================
# A proof card's no-verdict receipt names the repair that works (DRE-6604)
# ===========================================================================
#: The repair line every no-verdict receipt carried, which on a proof card is
#: the one verdict the proof check exists to refuse.
FLEET_REPAIR = "routing_verdict.py stamp <CARD> FLEET"
PROOF_REPAIR = (
    "python3 scripts/linear_ops.py children-detail DRE-6022 | "
    "python3 scripts/proof_and_demo.py check --epic DRE-6022"
)


class TestAProofCardSReceiptNamesTheProofCheck:
    """DRE-6048, 2026-10-09 23:54 PT: the sweep refused the epic's proof card
    on `routing-no-verdict`, and the receipt told a person to stamp it FLEET.
    What cleared it at 03:43 was the proof check, run by hand over the epic's
    children."""

    def _receipt(self, title, epic="DRE-6022"):
        return routing_verdict.promotion_refusal(
            "DRE-6048", [], title=title, epic=epic)

    def test_it_carries_the_proof_check_with_the_epic_s_real_id(self):
        receipt = self._receipt(
            "PROOF: a Portico proof the sweep dispatched sees both halves")
        assert receipt.startswith(f"🚨 {routing_verdict.NO_VERDICT_TAG}: DRE-6048")
        assert PROOF_REPAIR in receipt
        assert "<EPIC>" not in receipt

    def test_it_says_what_the_command_writes(self):
        receipt = self._receipt("PROOF: the record")
        assert "no-code" in receipt
        assert "DEMO:" in receipt
        assert "already carrying" in receipt
        assert "build children are never touched" in receipt

    def test_it_does_not_tell_a_person_to_stamp_it_fleet(self):
        assert FLEET_REPAIR not in self._receipt("PROOF: the record")

    def test_the_title_is_read_by_the_proof_check_s_own_reader(self):
        """Anchored, case-insensitive — `proof_and_demo.is_proof` and nothing
        restated. A title that only mentions a proof is a build card."""
        assert PROOF_REPAIR in self._receipt("  proof: lowercase still opens it")
        assert FLEET_REPAIR in self._receipt("bureau-pipeline: the PROOF: record")

    def test_a_build_child_s_receipt_is_unchanged(self):
        before = routing_verdict.promotion_refusal("DRE-6048", [])
        assert self._receipt("bureau-pipeline: proof_session.py login") == before
        assert FLEET_REPAIR in before
        assert "proof_and_demo.py check" not in before

    def test_a_proof_card_carrying_a_verdict_is_not_refused(self):
        operator = routing_verdict.verdict_comment("OPERATOR", "a proof card")
        assert routing_verdict.promotion_refusal(
            "DRE-6048", [operator], title="PROOF: the record",
            epic="DRE-6022") is None

    def test_the_promoter_passes_the_title_and_the_epic(self):
        """The one caller, `reconcile.promote_ready`, has both in hand."""
        board = _PromotionBoard([])
        board.card["title"] = "PROOF: a Portico proof the sweep dispatched"
        assert board.promote() == 0
        assert board.surfaced_once(routing_verdict.NO_VERDICT_TAG)
        receipt = "\n".join(b for _, b in board.posted)
        assert ("python3 scripts/linear_ops.py children-detail DRE-2700 | "
                "python3 scripts/proof_and_demo.py check --epic DRE-2700") in receipt
        assert FLEET_REPAIR not in receipt

    def test_the_promoter_s_receipt_on_a_build_child_is_unchanged(self):
        board = _PromotionBoard([])
        board.promote()
        receipt = "\n".join(b for _, b in board.posted)
        assert receipt == routing_verdict.promotion_refusal("DRE-2799", [])


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
