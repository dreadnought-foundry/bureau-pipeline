"""Inline agent prompts are agent instructions too (DRE-2727).

`briefs/` and `standards/` are the obvious surface. They miss a whole class:
prompts written in prose inside `.github/workflows/`. Nothing that checks a
brief reaches them, and nothing that checks a lane name reaches a prompt.

The live example this card was opened on: medic.yml told its agent to search
Linear for an existing failure card in Triage, Todo or In Progress before
creating a new one. Point the create seam at a lane that is not on that list
and a repeatedly-failing workflow mints a fresh card on every failure instead
of commenting on the one that already exists.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import check_workflow_prompts as cwp  # noqa: E402

WORKFLOWS = ROOT / ".github" / "workflows"

# Named, not counted: the point of the criterion is that the list is written
# down so the next person does not rediscover it. A prompt added to a workflow
# that is not here fails this test and has to be classified deliberately.
EXPECTED_PROMPT_FILES = {
    "agent-fix.yml": 1,
    # DRE-8634: the repair agent's one decision on an alert open 2 hours.
    "alarm-repair.yml": 1,
    # One since DRE-9629: the agent step and its two retries for a GitHub
    # rate-limit refusal (DRE-4108) send the same prompt, but only
    # `Implement card` writes it out (`prompt: &build_prompt |`). The retries
    # alias it (`prompt: *build_prompt`), and an alias line carries no prose
    # for the lane check to read.
    "agent-task.yml": 1,
    # DRE-4972: the groom verify agent, one per proposed card.
    "groomer.yml": 1,
    "medic.yml": 1,
    # DRE-8747: the Operator Agent's one read of the cards waiting on a person,
    # and DRE-8928's planner for each `do` card.
    "operator-agent.yml": 2,
    # DRE-3897: the model trial's prompt. It names no lane and no card — it is
    # a fixed, checkable task on a candidate model — but it is an inline agent
    # prompt like any other and belongs in the enumeration.
    "model-trial.yml": 1,
    # 6 → 7 with DRE-3041: the pre-approval critic reads the one-off exit.
    # 8 → 12 with DRE-3970: the four planner steps' re-runs on the next rung.
    # 12 → 13 with DRE-5376: the planner's revision of a sent-back one-off.
    # 13 → 9 with DRE-9630: the four next-rung twins became aliases of their first step's prompt.
    "plan.yml": 9,
    # DRE-5924: the proof run's agent step and its two rate-limit retries.
    # One since DRE-9629: the retries alias the first step's prompt
    # (`prompt: *proof_prompt`), so it is written out once.
    "proof-task.yml": 1,
    "qa-review.yml": 2,
    "red-main-repair.yml": 1,
    # DRE-7179: the planner's rewrite of a card the plan critic parked.
    "triage-repair.yml": 1,
    # One since DRE-9629: the verifier's retry aliases the first step's
    # prompt (`prompt: *verifier_prompt`), so it is written out once.
    "verify.yml": 1,
}

# Same convention as tests/test_lane_contract.py: spelled out here because the
# contract deliberately no longer spells them anywhere.
RETIRED_LANES = ("In Design Review", "In QA")


class TestTheEnumeration:
    def test_every_inline_agent_prompt_is_found(self):
        found: dict[str, int] = {}
        for prompt in cwp.prompts(WORKFLOWS):
            found[prompt.workflow] = found.get(prompt.workflow, 0) + 1
        assert found == EXPECTED_PROMPT_FILES

    def test_each_prompt_carries_its_body_and_a_line_number(self):
        for prompt in cwp.prompts(WORKFLOWS):
            assert prompt.line > 0
            assert prompt.body.strip(), f"{prompt.workflow}:{prompt.line} is empty"


class TestAnchoredAndAliasedPrompts:
    """DRE-9628: sibling cards hold a repeated prompt once — the first step
    writes `prompt: &build_prompt |` and every repeat says `prompt:
    *build_prompt`. The anchored prompt is still prose an agent reads, so the
    lane check must keep reading it; the alias line carries no prose of its
    own, so it is read nowhere (its text is checked where it is written)."""

    ANCHORED = (
        "jobs:\n"
        "  build:\n"
        "    steps:\n"
        "      - name: Implement card\n"
        "        with:\n"
        "          prompt: &build_prompt |\n"
        "            Move the card to {lane} when the review starts.\n"
        "      - name: Implement card (retry 1)\n"
        "        with:\n"
        "          prompt: *build_prompt\n"
        "      - name: After\n"
        "        run: echo done\n"
    )

    def _dir(self, tmp_path, lane: str):
        directory = tmp_path / "workflows"
        directory.mkdir()
        (directory / "agent-task.yml").write_text(
            self.ANCHORED.format(lane=lane), encoding="utf-8")
        return directory

    def test_an_anchored_prompt_is_read(self, tmp_path):
        found = cwp.prompts(self._dir(tmp_path, "Green Light"))
        assert len(found) == 1
        assert found[0].line == 6
        assert found[0].body.strip() == "Move the card to Green Light when the review starts."

    def test_an_anchored_prompt_naming_a_retired_lane_is_still_reported(self, tmp_path):
        directory = self._dir(tmp_path, RETIRED_LANES[0])
        found = cwp.findings(directory, extra=RETIRED_LANES)
        assert [(f.prompt.line, f.lane) for f in found] == [(6, RETIRED_LANES[0])]

    def test_an_alias_line_contributes_no_prompt(self, tmp_path):
        found = cwp.prompts(self._dir(tmp_path, "Green Light"))
        assert all(p.line != 10 for p in found)
        assert not any("echo done" in p.body for p in found)


class TestNoPromptNamesALaneThatDoesNotExist:
    def test_the_repository_is_clean(self):
        findings = cwp.findings(WORKFLOWS)
        assert not findings, "\n".join(str(f) for f in findings)

    def test_no_prompt_names_a_retired_lane_either(self):
        # The deleted-outright half. It is passed IN rather than held in
        # scripts/, because nothing under scripts/ or .github/workflows/ may
        # spell a retired lane name — tests/test_lane_contract_conformance.py
        # reads Python as an AST and would flag the constant itself.
        found = cwp.findings(WORKFLOWS, extra=RETIRED_LANES)
        assert not found, "\n".join(str(f) for f in found)

    def test_a_retired_lane_in_a_prompt_fails_red(self):
        # The whole point of the check: this class drifts again the next time a
        # lane is renamed unless something goes red.
        for name in RETIRED_LANES:
            body = f"Move the card to {name} when the review starts."
            found = cwp.lanes_that_do_not_exist(body, extra=RETIRED_LANES)
            assert name in found, f"a prompt naming {name!r} passed the check"

    def test_a_live_lane_in_a_prompt_is_fine(self):
        assert cwp.lanes_that_do_not_exist("Park it in Green Light for the CEO.") == []
        assert cwp.lanes_that_do_not_exist("Park it in Green Light.", extra=RETIRED_LANES) == []

    def test_the_denylist_covers_every_alias_the_contract_declares(self):
        # A rename is done by adding an alias entry. Feeding the denylist from
        # there is what makes this check survive the NEXT rename with no edit to
        # the script — the standalone CI step catches it on its own.
        with open(ROOT / "config" / "lane-contract.json", encoding="utf-8") as fh:
            aliases = [e["from"] for e in json.load(fh)["aliases"]["entries"]]
        # An alias still live while its lane is replaced (Backlog → Queued,
        # DRE-6741) is on the board, and test_an_alias_readopted_as_a_live_lane_
        # is_not_a_finding already says a prompt may name it.
        aliases = [a for a in aliases if a not in cwp.live_lanes()]
        denied = cwp.not_lanes()
        missing = [a for a in aliases if a not in denied]
        assert not missing, f"aliases absent from the denylist: {missing}"

    def test_an_alias_readopted_as_a_live_lane_is_not_a_finding(self):
        # The board has the name again; a prompt may use it.
        live = cwp.live_lanes()[0]
        assert live not in cwp.not_lanes(extra=[live])

    def test_a_live_lane_is_never_on_the_denylist(self):
        assert not (set(cwp.live_lanes()) & set(cwp.not_lanes()))


class TestMedicDuplicateSuppression:
    """A repeated failure must comment on the card that exists, not mint a
    second one. The search has to look wherever a failure card can be.

    Since Stage 2 fix #23 the search is not the agent's to run. It used to be
    prose in the diagnosis prompt, which named the lanes to search, and these
    tests bound that list to the lane `cmd_create` writes. The agent no longer
    holds a Linear key: `medic_retry.py diagnosis-target` runs
    `linear_ops.find_open` before the agent, and the delivery step creates a
    card only when that search answered "none". `find_open` asks by title and
    by the state's TYPE (not completed, not canceled), never by a lane name,
    so it covers every lane a failure card can sit in, including whichever one
    `cmd_create` writes, by construction."""

    def _medic_prompt(self) -> str:
        return next(p.body for p in cwp.prompts(WORKFLOWS) if p.workflow == "medic.yml")

    def _medic_text(self) -> str:
        return (WORKFLOWS / "medic.yml").read_text(encoding="utf-8")

    def test_the_search_asks_by_title_and_openness_never_by_lane(self):
        import inspect

        import linear_ops

        source = inspect.getsource(linear_ops.find_open)
        assert "title: {eq: $t}" in source
        assert 'state: {type: {nin: ["completed", "canceled"]}}' in source
        named = [lane for lane in cwp.live_lanes() if f'"{lane}"' in source]
        assert not named, f"find_open filters by lane names {named}"

    def test_the_create_seams_lane_is_open_so_the_search_sees_it(self):
        # Read as a VALUE (DRE-3533): the lane `cmd_create` writes must be one
        # the search's state-type filter keeps, i.e. not a terminal lane.
        import linear_ops

        assert linear_ops.CREATE_LANE in cwp.live_lanes()
        assert linear_ops.CREATE_LANE not in ("Done", "Canceled", "Duplicate")

    def test_the_search_runs_before_the_diagnosis_is_delivered(self):
        # DRE-7453: the medic files no card of its own any more. A diagnosis
        # with no card to go to is raised as a console alert, whose repeat
        # the console suppresses; the repair-card search still runs first.
        import medic_retry

        assert "find_open(" in Path(medic_retry.__file__).read_text(encoding="utf-8")
        text = self._medic_text()
        assert "linear_ops.py create" not in text
        assert "medic_retry.py diagnosis-target" in text
        assert text.index("medic_retry.py diagnosis-target") < text.index(
            "pipeline_notice.py raise"
        )

    def test_the_prompt_no_longer_sends_the_agent_searching(self):
        assert "find-open" not in self._medic_prompt()
        assert "linear_ops.py" not in self._medic_prompt()

    def test_the_lanes_the_prompt_names_are_all_live(self):
        assert cwp.lanes_that_do_not_exist(self._medic_prompt()) == []


class TestPlanPromptMatchesTheNewModel:
    def _planner_prompt(self) -> str:
        # Selected by what the prompt SAYS, not by where it sits. It used to be
        # "the first prompt in plan.yml", which held until DRE-3041 put the
        # pre-approval critic's prompt on the one-off route ahead of it — and
        # the symptom was these assertions quietly checking a critic.
        return next(p.body for p in cwp.prompts(WORKFLOWS)
                    if p.workflow == "plan.yml"
                    and "standards for the planner" in p.body)

    def test_the_epic_activates_at_in_progress(self):
        import re

        body = self._planner_prompt()
        assert not re.search(r"move this epic to `?\*{0,2}Todo", body, re.I), (
            "the planner still tells the CEO to start an epic from Todo"
        )
        assert re.search(r"In Progress", body)

    def test_the_deprecated_repo_stamp_is_not_demanded(self):
        # DRE-1699 made the `repo:<slug>` LABEL canonical and `subissue`
        # inherits it. The prompt demanding the body stamp contradicts both
        # briefs/planner.md and standards/card-quality.md.
        assert "**Repo:**" not in self._planner_prompt()


class TestTheWorkflowsSayQueued:
    """DRE-6750: since DRE-6742 the pipeline writes `Queued`, so what the
    workflows tell an agent, print in a message and write to a card says it
    too. Read by the contract's own vocabulary scan — `_scan_yaml` reads every
    non-comment line — so this goes red on exactly what the retirement card
    (DRE-6753) will read. `qa-review.yml` is the sweep card's (DRE-6743)."""

    OLD = "Backlog"
    NOT_HERE = {"qa-review.yml"}

    def _text(self, name: str) -> str:
        return (WORKFLOWS / name).read_text(encoding="utf-8")

    def test_no_workflow_line_names_the_old_queue(self):
        import lane_contract

        named = sorted(
            path.name for path in WORKFLOWS.glob("*.yml")
            if path.name not in self.NOT_HERE
            and lane_contract._scan_yaml(str(path), [self.OLD])
        )
        assert named == [], f"non-comment lines still say {self.OLD!r}: {named}"

    def test_the_scan_would_see_the_old_name(self, tmp_path):
        # Not vacuous: the same scan, on one line that says it, finds it.
        probe = tmp_path / "probe.yml"
        probe.write_text("  # parks in Backlog\n  run: echo parks in Backlog\n",
                         encoding="utf-8")
        import lane_contract

        assert lane_contract._scan_yaml(str(probe), [self.OLD]) == {self.OLD}

    def test_each_build_prompt_parks_a_mechanical_blocker_in_queued(self):
        bodies = [p.body for p in cwp.prompts(WORKFLOWS) if p.workflow == "agent-task.yml"]
        assert len(bodies) == 1
        for body in bodies:
            assert "A mechanical class (the first three) parks the card in Queued," in body
            assert self.OLD not in body

    def test_the_rereview_message_keeps_the_children_in_queued(self):
        text = self._text("plan.yml")
        assert "the children stay in Queued until then" in text
        assert "the children stay in Backlog" not in text


class TestTheWorkflowsStopNamingTodo:
    """DRE-7121: since the flip (DRE-7120) no writer puts a card in `Todo`, so
    the lane lists these six workflows run no longer read it. A card the board
    still answers `Todo` for is drained to `In Progress` by the retirement
    card, whose repo-wide test asserts this for every workflow; this reads the
    same `_scan_yaml` over the six this card owns. `agent-task.yml` is
    DRE-7110's."""

    OLD = "Todo"
    OWNED = (
        "plan.yml",
        "qa-review.yml",
        "proof-task.yml",
        "agent-fix.yml",
        "deliver-rescue.yml",
        "linear-sync.yml",
    )

    def test_no_non_comment_line_names_todo(self):
        import lane_contract

        named = sorted(
            name for name in self.OWNED
            if lane_contract._scan_yaml(str(WORKFLOWS / name), [self.OLD])
        )
        assert named == [], f"non-comment lines still say {self.OLD!r}: {named}"

    def test_the_scan_would_see_todo_in_a_lane_list(self, tmp_path):
        # Not vacuous: the same scan, on the advance this card rewrites, finds it.
        probe = tmp_path / "probe.yml"
        probe.write_text(
            '  # requeued to Todo\n'
            '            "In Review" "In Progress,Todo" || true\n',
            encoding="utf-8",
        )
        import lane_contract

        assert lane_contract._scan_yaml(str(probe), [self.OLD]) == {self.OLD}

    def test_the_three_advances_read_the_lanes_a_card_is_in_after_the_flip(self):
        qa = (WORKFLOWS / "qa-review.yml").read_text(encoding="utf-8")
        assert '"Intake,Triage,Planning,Queued,Hand-work,In Progress"' in qa
        rescue = (WORKFLOWS / "deliver-rescue.yml").read_text(encoding="utf-8")
        assert '"In Review" "In Progress" || true' in rescue
        fix = (WORKFLOWS / "agent-fix.yml").read_text(encoding="utf-8")
        assert 'advance "$CARD" "Triage" "In Review,In Progress" ||' in fix
