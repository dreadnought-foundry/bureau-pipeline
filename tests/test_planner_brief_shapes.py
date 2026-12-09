"""What briefs/planner.md must tell the planner about the SHIPPED model
(DRE-2832).

DRE-2727 updated every brief to the model that had already shipped and
deliberately left this half out: the three shapes, the artifact gate and the
execution plan describe a mechanism that did not exist when it was written.
The mechanism exists now — `config/planning-shapes.json` (DRE-2843),
`scripts/planning_route.py` (DRE-2844) and `scripts/plan_artifact.py`
(DRE-2720) — so the brief owes the description.

Every assertion here binds the brief to something that is not the brief: the
shape vocabulary, the lane contract, the standard that owns a rule, or the
write layer's own source. A document is the one consumer of a pipeline change
that no import, no schema and no call site checks, so the check has to be the
test — and a test that only read the brief back to itself would pass on a brief
that describes a pipeline nobody built. That is the exact defect this card was
carved out of DRE-2727 to avoid.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BRIEF = ROOT / "briefs" / "planner.md"
SHAPES = ROOT / "config" / "planning-shapes.json"
CONTRACT = ROOT / "config" / "lane-contract.json"
OPS = ROOT / "scripts" / "linear_ops.py"
ENGINEERING = ROOT / "standards" / "engineering.md"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _brief() -> str:
    return _read(BRIEF)


def _shapes() -> list[dict]:
    with open(SHAPES, encoding="utf-8") as fh:
        return json.load(fh)["shapes"]


def _lane(name: str) -> dict:
    with open(CONTRACT, encoding="utf-8") as fh:
        lanes = json.load(fh)["lanes"]
    return next(lane for lane in lanes if lane["name"] == name)


def _row(body: str, label: str) -> str | None:
    """The brief's markdown table row whose first cell is `**<label>**`."""
    match = re.search(rf"^\|\s*\*\*{re.escape(label)}\*\*\s*\|.*$", body, re.M)
    return match.group(0) if match else None


def _sentences(body: str) -> list[str]:
    return re.split(r"(?<=[.!?])\s+", body)


def _section(body: str, needle: str) -> str:
    """The `##` section of the brief whose heading contains `needle`.

    Scoped rather than whole-file on purpose: `DIRTY` and `blockedBy` already
    appear elsewhere in this brief, so a whole-file search for either would
    pass on a brief that never gained the execution plan at all.
    """
    headings = [m for m in re.finditer(r"^## .*$", body, re.M)]
    for i, m in enumerate(headings):
        if needle.lower() in m.group(0).lower():
            end = headings[i + 1].start() if i + 1 < len(headings) else len(body)
            return body[m.start() : end]
    return ""


class TestTheThreeShapes:
    """A planner that has never been told the vocabulary plans every card as
    an epic — which is the run and the CEO decision DRE-2844 exists to stop
    spending on a one-liner."""

    def test_it_names_every_shape_in_the_vocabulary(self):
        body = _brief()
        for shape in _shapes():
            assert shape["name"] in body, (
                f"planner.md never names the {shape['name']!r} shape"
            )

    def test_each_shape_row_carries_the_destination_the_file_declares(self):
        body = _brief()
        for shape in _shapes():
            row = _row(body, shape["name"])
            assert row, (
                f"planner.md has no table row for the {shape['name']!r} shape"
            )
            assert shape["destination"] in row, (
                f"planner.md's {shape['name']!r} row does not name its "
                f"destination {shape['destination']!r}"
            )

    def test_it_points_at_the_vocabulary_file_rather_than_only_its_own_table(self):
        # The table in a document is a copy, and the copy is what drifts.
        assert "config/planning-shapes.json" in _brief(), (
            "planner.md restates the shapes without pointing at the file they "
            "are declared in"
        )

    def test_a_card_with_no_shape_is_refused_and_never_defaulted(self):
        body = _brief()
        assert re.search(r"refus\w+", body, re.I), (
            "planner.md never says an unclassified card is refused"
        )
        # Whitespace-insensitive: the brief hard-wraps, and "never defaulted"
        # falling across a line break is not a brief that stopped saying it.
        assert re.search(r"never\s+default(ed)?\b|not\s+defaulted", body, re.I), (
            "planner.md must say a card carrying no shape is REFUSED rather "
            "than defaulted to one — a defaulted shape is a classification "
            "nobody made"
        )

    def test_the_shape_axis_is_kept_apart_from_the_size_axis(self):
        body = _brief()
        assert "`size:" in body, (
            "planner.md never names the `size:` labels the shape axis must "
            "not be confused with"
        )
        assert re.search(r"shape is not size|not size|effort", body, re.I), (
            "planner.md must say shape is STRUCTURE and `size:` is EFFORT — "
            "two questions behind one word is the DRE-1494 naming failure"
        )


class TestWhatEachShapeProduces:
    """Naming the shapes is half of it; the other half is the artifact each
    owes, and that the run refuses the exit without it."""

    def test_the_epic_owes_the_plan_artifact_and_is_bounced_without_one(self):
        body = _brief()
        assert (ROOT / "standards" / "plan-artifact.md").exists()
        assert "standards/plan-artifact.md" in body
        assert "plan_artifact.py" in body, (
            "planner.md must name the check that reads the artifact"
        )
        assert re.search(
            r"(no artifact, no exit|does not leave|refus\w+|bounce\w*|fails?)"
            r"[^.]{0,160}artifact|artifact[^.]{0,160}"
            r"(no exit|does not leave|refus\w+|bounce\w*|fails?)",
            body,
            re.I,
        ), (
            "planner.md must say an epic with no artifact does not leave "
            "Planning"
        )

    def test_the_roll_up_owes_a_split_into_child_epics(self):
        """Waves are retired (the CEO, 2026-09-23). A roll-up owes no artifact
        and no green light of its own: the planner files two or more child
        epics with `subissue --epic`, and the run checks and activates the
        split with `epic_split.py` (DRE-4717)."""
        section = _section(_brief(), "roll-up split")
        assert section, (
            "planner.md has no artifact section naming the roll-up split"
        )
        assert re.search(r"subissue\s+<PARENT>.*--epic", section, re.S), (
            "planner.md must name the command a roll-up's children are filed "
            "with — `linear_ops.py subissue <PARENT> … --epic` (DRE-4698)"
        )
        assert "epic_split.py check" in section, (
            "planner.md must name the checker the split is read by"
        )
        assert "epic_split.py activate" in section, (
            "planner.md must name the activator the split is started by"
        )
        assert re.search(
            r"no\s+artifact\s+and\s+no\s+green\s+light", section, re.I
        ), "planner.md must say the parent owes no artifact and no green light"
        assert not re.search(r"\bwaves?\b", section, re.I), (
            "the artifact section still says wave — waves are retired"
        )


class TestWhereThePlannerOutputLands:
    """The brief's claim about a lane is checked against the writer, not
    against another document. A brief that says a card lands where the code
    does not put it is the producer/consumer drift this card was split off to
    avoid — and it reads as true to every planner until a card goes missing."""

    def _create_card_default_lane(self) -> str:
        source = _read(OPS)
        match = re.search(r'def _create_card\(.*?lane: str = "([^"]+)"', source, re.S)
        assert match, "linear_ops._create_card no longer declares a default lane"
        return match.group(1)

    def _subissue_lane(self) -> str:
        source = _read(OPS)
        body = source[source.index("def cmd_subissue(") :]
        body = body[: body.index("\ndef ")]
        match = re.search(r'lane=(?:"([^"]+)"|(QUEUE_LANE)\b)', body)
        if match is None:
            # No explicit lane means the child rides `_create_card`'s default.
            return self._create_card_default_lane()
        if match.group(2):
            # The queue lane by its contract name (DRE-6744) — read where the
            # write layer reads it, so the brief is held to the lane it writes.
            sys.path.insert(0, str(ROOT / "scripts"))
            import lane_contract

            return lane_contract.QUEUE_LANE
        return match.group(1)

    def test_the_children_row_names_the_lane_subissue_actually_creates_in(self):
        row = _row(_brief(), "subissue")
        assert row, (
            "planner.md has no row saying where the children it creates with "
            "`subissue` land"
        )
        lane = self._subissue_lane()
        assert lane in row, (
            f"planner.md says the children land somewhere other than {lane!r}, "
            "which is where scripts/linear_ops.py actually creates them"
        )

    def test_the_oneoff_row_names_the_lane_oneoff_actually_creates_in(self):
        row = _row(_brief(), "oneoff")
        assert row, (
            "planner.md has no row saying where a parentless one-off it "
            "creates with `oneoff` lands"
        )
        lane = self._create_card_default_lane()
        assert lane in row, (
            f"planner.md says a parentless one-off lands somewhere other than "
            f"{lane!r}, which is where scripts/linear_ops.py creates it"
        )

    def test_it_names_intake_as_the_front_door_new_work_arrives_by(self):
        body = _brief()
        assert "Intake" in body
        intake = _lane("Intake")
        assert intake["clauses"]["entrance"]["enforced_from"] is not None
        assert re.search(
            r"Intake[^.]{0,200}(front door|creates work|first lane|arrives)",
            body,
            re.I,
        ), (
            "planner.md must name Intake as the lane every writer that "
            "creates work writes to first"
        )

    def test_it_tells_the_planner_to_read_the_phase_before_believing_a_document(self):
        # The front-door clauses are enforced from a phase the board has not
        # reached, and the phase is data. A brief that describes them as live
        # is the same defect from the other direction.
        body = _brief()
        assert "phases" in body and "config/lane-contract.json" in body, (
            "planner.md must point at the lane contract's own phase record "
            "rather than asserting how far the front door has shipped"
        )


class TestTheExecutionPlan:
    """Declared footprints per card, parallel where they are disjoint, a
    native relation where they overlap — and restructuring tried before
    serializing."""

    def test_every_card_declares_the_files_it_will_touch(self):
        body = _brief()
        plan = _section(body, "execution plan")
        assert plan, "planner.md has no `## The execution plan` section"
        assert "**Files:**" in plan, (
            "planner.md does not require a declared file footprint on each card"
        )
        template = _section(body, "Sub-issue description template")
        assert "**Files:**" in template, (
            "the sub-issue template in planner.md carries no `**Files:**` line, "
            "so the footprint is a rule with nowhere to be written"
        )

    def test_parallelism_is_derived_from_the_footprints(self):
        plan = _section(_brief(), "execution plan")
        assert re.search(r"disjoint[^.]{0,200}parallel|parallel[^.]{0,200}disjoint",
                         plan, re.I | re.S), (
            "planner.md must derive parallelism from the footprints — "
            "disjoint runs in parallel"
        )
        assert re.search(r"(intersect|overlap)[^.]{0,240}blockedBy", plan, re.I | re.S), (
            "planner.md must say that overlapping footprints get a native "
            "`blockedBy` relation, not prose"
        )

    def test_restructuring_is_preferred_over_serializing(self):
        plan = _section(_brief(), "execution plan")
        hits = [
            s for s in _sentences(plan)
            if re.search(r"restructur", s, re.I) and re.search(r"serializ", s, re.I)
        ]
        assert hits, (
            "planner.md never states the preference: restructure the sharing "
            "away before you serialize two cards on it"
        )
        assert any(re.search(r"prefer|before|rather than|first", s, re.I) for s in hits), (
            "planner.md names both options without saying which is preferred"
        )

    def test_it_cites_the_standard_section_that_owns_the_rule(self):
        plan = _section(_brief(), "execution plan")
        heading = "## Don't fight over shared files"
        assert heading in _read(ENGINEERING), (
            "standards/engineering.md no longer carries the section the brief "
            "cites — move the citation with it"
        )
        assert heading.lstrip("# ") in plan, (
            "planner.md must cite `Don't fight over shared files` in "
            "standards/engineering.md, which owns this rule"
        )

    def test_it_names_what_ignoring_the_footprints_cost(self):
        # Three PRs that passed full review went DIRTY within an hour of each
        # other purely on merge order, with no defect in any of them. A rule
        # with no cost attached is a rule a planner under pressure drops. Since
        # DRE-9684 the story is told once, in card-quality.md's size tells, and
        # the brief cites it there rather than telling it a second time.
        plan = " ".join(_section(_brief(), "execution plan").split())
        section = "When a card is too big for one run"
        standard = _read(ROOT / "standards" / "card-quality.md")
        told = standard[standard.index(f"## {section}"):]
        assert re.search(r"DRE-2837 and DRE-2838[^.]*DIRTY", " ".join(told.split())), (
            "card-quality.md no longer tells the footprint incident the brief cites"
        )
        assert f"`standards/card-quality.md`, `{section}`" in plan, (
            "planner.md states the footprint rule without citing the incident "
            "that produced it"
        )
        assert "DRE-2837" in plan
        assert not re.search(r"DIRTY|merge order", plan, re.I), (
            "planner.md tells the DRE-2837/DRE-2838 story again instead of "
            "citing card-quality.md, which tells it"
        )


# --------------------------------------------------------------------------- #
# DRE-9684 — the first half states each rule once; its stories moved to an ADR #
# --------------------------------------------------------------------------- #

ADR = ROOT / "architecture" / "decisions" / "adr-planner-brief-incidents.md"
CARD_QUALITY = ROOT / "standards" / "card-quality.md"
CLASSIFY_HEADING = "## Classifying the card itself (DRE-3029)"
PROOF_HEADING = "## Every epic ends with a proof card (DRE-2746, halved by DRE-3669)"

#: The classification section at 74ee2b8, by length and sha256: it is the
#: classifier's prompt (`scripts/planning_classify.py`) and must not change by
#: one byte when the brief around it is rewritten. Re-pinned deliberately by
#: DRE-10034, which adds the `recommendation` answer key to the prompt — a
#: change to the prompt itself, not a rewrite around it.
CLASSIFY_LEN = 4544
CLASSIFY_SHA256 = "f489ce05eb7e849c51d8e26f0657ce86bf38ffd4ef75e7c77cd79283186a4fe6"

#: Each story the first half told, by the heading key the brief cites it by,
#: and a phrase only the telling carried — so a story told again fails here.
MOVED = {
    "DRE-608": "DRE-611",
    "DRE-1572": "DRE-1569",
    "DRE-1537": "DRE-1545",
    "DRE-1277": "#1348",
    "DRE-1442": "#1600",
    "DRE-3278": "DRE-3275",
    "DRE-1477": "DRE-1478",
    "DeltaSolv gap audit, 2026-07-13": "67 designed screens",
}

#: The two stories a planner standard already tells: the brief cites the
#: section, and the phrase that told the story stays out of the brief.
TOLD_IN_CARD_QUALITY = {
    "DRE-3164": ("When a plan is two epics — the observation-gated seam",
                 "thirteen build cards"),
    "DRE-2837": ("When a card is too big for one run", "#2206"),
}


def _flat(text: str) -> str:
    return " ".join(text.split())


def _first_half(body: str) -> str:
    return body[: body.index(PROOF_HEADING)]


class TestTheIncidentStoriesLiveInTheirRecord:
    def test_the_record_has_the_shape_of_the_other_decisions(self):
        text = _read(ADR)
        assert text.startswith("# ADR: ")
        for field in ("- **Status:**", "- **Date:**", "- **Cards:**"):
            assert field in text, field
        context = text[text.index("## Context"):]
        assert "DRE-9620" in context[: context.index("\n## ", 1)]

    def test_each_story_has_its_own_heading_and_the_brief_cites_it(self):
        record = _read(ADR)
        brief = _flat(_brief())
        for key in MOVED:
            assert re.search(rf"^## {re.escape(key)} — \S", record, re.M), (
                f"the record has no `## {key} — <short title>` heading"
            )
            assert f"(adr-planner-brief-incidents.md, {key})" in brief, (
                f"the brief does not cite the record's {key!r} heading"
            )

    def test_no_moved_story_is_still_told_in_the_brief(self):
        brief = _brief()
        for key, phrase in MOVED.items():
            assert phrase not in brief, f"the brief still tells the {key} story"
            assert phrase in _read(ADR), f"the record does not tell the {key} story"
        assert "Bureau origin" not in _first_half(brief)

    def test_the_stories_a_standard_tells_are_cited_not_copied(self):
        brief = _flat(_brief())
        standard = _read(CARD_QUALITY)
        for key, (section, phrase) in TOLD_IN_CARD_QUALITY.items():
            assert f"## {section}" in standard
            assert phrase in standard, f"card-quality.md no longer tells {key}"
            assert phrase not in brief, f"the brief tells {key} a second time"
            assert f"`standards/card-quality.md`, `{section}`" in brief, section
            assert key in brief, f"the brief's citation does not name {key}"
            assert f"## {key}" not in _read(ADR), (
                f"the record copies {key}, which card-quality.md already tells"
            )


class TestTheFirstHalfStatesEachRuleOnce:
    def test_the_classification_section_is_byte_for_byte_74ee2b8(self):
        body = _brief()
        start = body.index(CLASSIFY_HEADING)
        section = body[start: body.index("\n## ", start + 1)]
        assert len(section) == CLASSIFY_LEN
        assert hashlib.sha256(section.encode("utf-8")).hexdigest() == CLASSIFY_SHA256

    def test_no_repeated_run_starts_in_the_first_half(self):
        sys.path.insert(0, str(ROOT / "scripts"))
        import planner_rules_once

        proof_line = _brief().split("\n").index(PROOF_HEADING) + 1
        runs = planner_rules_once.measure(ROOT).runs
        first_half = []
        for run in runs:
            for side in (run.first, run.second):
                match = re.match(r"brief:(\d+) ", side)
                if match and int(match.group(1)) < proof_line:
                    first_half.append(run.line())
        assert not first_half, "\n".join(first_half)

    def test_the_fixture_holds_29_unique_records(self):
        # tests/fixtures/planner-never-rules/brief-part-1.json holds the 29
        # first-half lines outside the classification section that said
        # `never` at 74ee2b8; tests/test_planner_never_rules.py holds each.
        # This counts the fixture; it does not re-derive the 29 from the brief.
        records = json.loads((ROOT / "tests" / "fixtures" / "planner-never-rules"
                              / "brief-part-1.json").read_text(encoding="utf-8"))
        assert len(records) == 29
        assert len({r["rule"] for r in records}) == 29


# --------------------------------------------------------------------------- #
# DRE-9684 review — what a citation or a shortened rule must still carry      #
# --------------------------------------------------------------------------- #

LIFECYCLE_SECTION = "Lifecycle — build by default; escalate by exception (DRE-1655)"
ENGINEERING = ROOT / "standards" / "engineering.md"


def _standard_section(text: str, heading: str) -> str:
    start = text.index(f"## {heading}")
    end = text.find("\n## ", start + 1)
    return text[start:] if end == -1 else text[start:end]


class TestTheFirstHalfCitesWhatTheSectionStates:
    def test_every_lane_the_lifecycle_citation_names_is_in_that_section(self):
        # A citation that sends the planner to a section which does not state
        # the thing it was sent for is a dropped rule with a pointer on it.
        brief = _flat(_brief())
        match = re.search(
            r"What ([^.]*?) mean is in `standards/card-quality\.md`, "
            + re.escape(f"`{LIFECYCLE_SECTION}`"), brief)
        assert match, "the brief no longer cites the lifecycle section for the lanes"
        section = _flat(_standard_section(_read(CARD_QUALITY), LIFECYCLE_SECTION))
        lanes = re.findall(r"`([^`]+)`", match.group(1))
        assert lanes
        missing = [lane for lane in lanes if lane not in section]
        assert not missing, (
            f"card-quality.md's {LIFECYCLE_SECTION!r} does not state {missing}"
        )

    def test_the_blocker_reason_rule_keeps_the_ledger_case_the_gate_enforces(self):
        # scripts/plan_blocker_footprint.py admits an edge between cards that
        # share only a declared ledger, lines apart, on a reason alone.
        plan = _flat(_section(_brief(), "execution plan"))
        start = plan.index("A blocker between disjoint footprints")
        rule = plan[start: plan.index("4. **Restructuring", start)]
        assert "config/ledger-files.json" in rule, rule
        assert "three words or more" in rule, rule
        owner = "Don't fight over shared files"
        assert f"`standards/engineering.md`, `{owner}`" in rule, rule
        assert "config/ledger-files.json" in _standard_section(
            _read(ENGINEERING), owner)

    def test_the_operator_only_rule_has_a_heading_of_its_own(self):
        bullets = [ln for ln in _brief().splitlines()
                   if ln.startswith("- **The operator-only set is exactly what "
                                    "the `OPERATOR` verdict names**")]
        assert len(bullets) == 1, bullets

    def test_the_rewritten_text_is_american_english(self):
        for path in (BRIEF, ADR):
            assert "labelled" not in _read(path), path.name
