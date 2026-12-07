"""What every brief and standard must actually TELL an agent (DRE-2727).

The lanes, the flow and the routing changed. These assertions pin the parts of
the agents' operating instructions that had to change with them, so a later
edit that quietly drops one fails here rather than in a card nobody notices
went the old way.

Each assertion is content-shaped on purpose: a document is the only consumer of
a pipeline change that no import, no schema and no call site checks.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import agent_marker  # noqa: E402
import step_shell  # noqa: E402

BRIEFS = ROOT / "briefs"
STANDARDS = ROOT / "standards"

# The five briefs a card is actually built (or proved) under. planner.md is
# judged separately below — it owns the routing decision, not the build.
BUILD_BRIEFS = (
    "engineer.md",
    "frontend.md",
    "devops.md",
    "database-architect.md",
    "verifier.md",
)

# The four that run under agent-task.yml, and so have the workflow's hand-back
# file available to them. The verifier never opens a PR and never writes the
# card's lane, so it carries the rule without the file.
AGENT_TASK_BRIEFS = ("engineer.md", "frontend.md", "devops.md", "database-architect.md")


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _verdicts() -> list[dict]:
    with open(ROOT / "config" / "routing-verdicts.json", encoding="utf-8") as fh:
        return json.load(fh)["verdicts"]


def _repo_slugs() -> set[str]:
    with open(ROOT / "config" / "repo-map.json", encoding="utf-8") as fh:
        return set(json.load(fh))


class TestTheHandBackRule:
    """Open a one-off, find an epic, hand it back to Planning rather than
    sprawling. Without it a dispatched agent's only options are to build the
    whole thing badly in one PR or to blocker the card into Backlog."""

    def test_every_build_brief_carries_the_hand_back_rule(self):
        for name in BUILD_BRIEFS:
            body = _read(BRIEFS / name)
            assert "hand-back" in body.lower(), f"{name} never names the hand-back rule"
            assert re.search(r"hand it back\s+to\s+`?Planning`?", body), (
                f"{name} does not say where a card that outgrew itself goes"
            )

    def test_the_dispatched_briefs_name_the_hand_back_file(self):
        for name in AGENT_TASK_BRIEFS:
            body = _read(BRIEFS / name)
            assert "/tmp/agent-handback.txt" in body, (
                f"{name} states the rule with no mechanism — the agent has no "
                "way to actually hand the card back"
            )

    def test_the_hand_back_path_exists_in_the_build_workflow(self):
        # The brief may not promise a channel the workflow does not read.
        wf = step_shell.workflow_source(ROOT / ".github" / "workflows" / "agent-task.yml")
        assert "/tmp/agent-handback.txt" in wf
        assert re.search(r'advance "\$CARD" "Planning"', wf), (
            "agent-task.yml reads the hand-back file but never moves the card "
            "to Planning"
        )

    def test_planning_permits_the_build_run_as_a_writer(self):
        # A lane a workflow writes and is not a permitted writer of is a
        # contract violation the guard would bounce.
        with open(ROOT / "config" / "lane-contract.json", encoding="utf-8") as fh:
            contract = json.load(fh)
        planning = next(l for l in contract["lanes"] if l["name"] == "Planning")
        assert "agent-task.yml" in planning["clauses"]["writers"]["who"]


class TestTheObservabilityMarker:
    def test_every_build_brief_carries_the_machine_readable_marker(self):
        for name in BUILD_BRIEFS:
            body = _read(BRIEFS / name)
            assert agent_marker.ACTOR_MARKER in body, (
                f"{name} never shows the machine-readable form "
                f"({agent_marker.ACTOR_MARKER!r})"
            )
            assert "linear_ops.py actor" in body, (
                f"{name} names no command that records which agent acted"
            )

    def test_the_command_the_briefs_name_exists(self):
        ops = _read(ROOT / "scripts" / "linear_ops.py")
        assert '"actor"' in ops, "linear_ops.py has no `actor` command"


class TestACardWithNoVerdictIsADefect:
    def test_every_build_brief_says_so(self):
        for name in BUILD_BRIEFS:
            body = _read(BRIEFS / name)
            assert "routing verdict" in body.lower(), (
                f"{name} never mentions the routing verdict it should be "
                "arriving with"
            )
            assert re.search(r"no verdict|without a verdict|missing verdict", body, re.I), (
                f"{name} does not say what to do about a card that arrives "
                "with no verdict"
            )


#: The card-quality sections the planner brief cites instead of restating
#: them (DRE-9684): the verdict table and its rule, and the lanes.
VERDICT_SECTION = "Routing verdicts (DRE-2724)"
LIFECYCLE_SECTION = "Lifecycle — build by default; escalate by exception (DRE-1655)"


def _flat_text(text: str) -> str:
    return re.sub(r"\s+", " ", text)


class TestThePlannerBriefDescribesTheRoutingVerdict:
    """Since DRE-9684 the planner brief states no rule `standards/card-quality.md`
    states: the verdict table and the acceptance-criteria rule live in that
    standard, which the planner's assembled context prepends, and the brief
    names the section."""

    def test_the_brief_cites_the_standard_sections_it_no_longer_copies(self):
        brief = _flat_text(_read(BRIEFS / "planner.md"))
        standard = _read(STANDARDS / "card-quality.md")
        for section in (VERDICT_SECTION, LIFECYCLE_SECTION):
            assert f"## {section}" in standard, (
                f"card-quality.md lost the section {section!r} the brief cites"
            )
            assert f"`standards/card-quality.md`, `{section}`" in brief, (
                f"planner.md does not cite card-quality.md's {section!r}"
            )

    def test_the_brief_carries_no_copy_of_the_verdict_table(self):
        body = _read(BRIEFS / "planner.md")
        for verdict in _verdicts():
            assert not any(ln.startswith(f"| **{verdict['name']}** |")
                           for ln in body.splitlines()), (
                f"planner.md restates the {verdict['name']} row of the table "
                "card-quality.md owns"
            )

    def test_it_names_every_verdict_and_its_destination(self):
        body = _read(STANDARDS / "card-quality.md")
        for verdict in _verdicts():
            assert verdict["name"] in body, f"card-quality.md never names {verdict['name']}"
            assert verdict["destination"] in body, (
                f"card-quality.md names {verdict['name']} without its destination "
                f"{verdict['destination']!r}"
            )

    def test_parked_is_landed_by_the_planning_exit_writer_not_a_human(self):
        # DRE-2824: Backlog is process-controlled and no human may write it.
        body = _read(BRIEFS / "planner.md")
        parked = next(v for v in _verdicts() if v["name"] == "PARKED")
        assert parked["actor"] == "plan.yml"
        section = body[body.index("PARKED") : body.index("PARKED") + 600]
        assert "operator" not in section.lower(), (
            "planner.md still describes PARKED as an operator's lane; the "
            "planning-exit writer lands it and only a human revives it"
        )

    def test_it_states_the_acceptance_criteria_rule(self):
        assert re.search(r"acceptance criteria", _read(BRIEFS / "planner.md"), re.I)
        body = _read(STANDARDS / "card-quality.md")
        assert "SATISFY" in body, (
            "the mechanical rule is whether an unattended agent can SATISFY "
            "the acceptance criteria, not whether it could write the code"
        )

    def test_an_epic_activates_at_in_progress_not_todo(self):
        body = _read(BRIEFS / "planner.md")
        assert re.search(r"In Progress\b", body)
        assert not re.search(r"move (this|the) epic to `?Todo`?", body, re.I), (
            "planner.md still tells the CEO to start an epic from Todo"
        )


class TestTheCEOsRuleOnHandBuilt:
    """DRE-6229: the documents follow the vocabulary flip (DRE-6227).

    The CEO, 2026-10-07: `hand-built` is his mark, applied only when he asks.
    OPERATOR marks `operator-step` + `no-code`, WORKBENCH marks nothing, and
    the acceptance criteria no longer route a card WORKBENCH on a phrase. A
    planner reads the brief and the standard, not the JSON, so a sentence left
    describing the old pipeline writes cards to the old rule.
    """

    CEO_WORDS = (
        "Hand-built cards are typically when I tell them, 'Hey do that by "
        "hand.' It shouldn't come from anybody else."
    )

    # The files the card names, read the way its grep reads them.
    MARK_READERS = (
        sorted(STANDARDS.glob("*.md"))
        + sorted(BRIEFS.glob("*.md"))
        + [ROOT / "config" / "README.md", ROOT / "scripts" / "proof_dispatch.py"]
    )

    @staticmethod
    def _flat(text: str) -> str:
        return re.sub(r"\s+", " ", text)

    def test_the_standard_states_the_rule_with_its_date_and_words(self):
        body = self._flat(_read(STANDARDS / "card-quality.md"))
        assert self.CEO_WORDS in body, (
            "card-quality.md does not quote the CEO's rule on hand-built"
        )
        quote = body.index(self.CEO_WORDS)
        assert "2026-10-07" in body[max(0, quote - 400) : quote + 400], (
            "the CEO's words are quoted without the date he said them"
        )

    def test_the_standard_no_longer_calls_the_marks_the_protection(self):
        body = self._flat(_read(STANDARDS / "card-quality.md"))
        assert "marks are the protection" not in body, (
            "card-quality.md still says the hand-built mark protects a proof; "
            "the protection is its `no-code` and the proof dispatch"
        )

    def test_no_document_routes_a_proof_workbench_or_operator(self):
        pattern = re.compile(r"routes?(?: to)? `?WORKBENCH`? or `?OPERATOR`?")
        for doc in (STANDARDS / "card-quality.md", BRIEFS / "planner.md"):
            body = self._flat(_read(doc))
            assert not pattern.search(body), (
                f"{doc.name} still says a proof routes WORKBENCH or OPERATOR; "
                "its `agent:ops` label routes it OPERATOR"
            )

    def test_nothing_says_a_card_is_marked_hand_built(self):
        pattern = re.compile(r"marked .hand-built.")
        offenders = [
            f"{doc.relative_to(ROOT)}: {m.group(0)}"
            for doc in self.MARK_READERS
            for m in pattern.finditer(self._flat(_read(doc)))
        ]
        assert not offenders, (
            "a document still says the pipeline marks a card hand-built: "
            + "; ".join(offenders)
        )

    def test_the_verdict_tables_carry_the_vocabularys_marks(self):
        verdicts = _verdicts()
        labels = {m for v in verdicts for m in v["marks"]} | {"hand-built"}
        # The planner brief cites this table rather than copying it (DRE-9684).
        for doc in (STANDARDS / "card-quality.md",):
            body = _read(doc)
            for verdict in verdicts:
                rows = [
                    ln for ln in body.splitlines()
                    if ln.startswith(f"| **{verdict['name']}** |")
                ]
                assert len(rows) == 1, (
                    f"{doc.name} has {len(rows)} table rows for {verdict['name']}"
                )
                shown = {l for l in labels if f"`{l}`" in rows[0]}
                assert shown == set(verdict["marks"]), (
                    f"{doc.name}'s {verdict['name']} row shows marks "
                    f"{sorted(shown)}; config/routing-verdicts.json says "
                    f"{sorted(verdict['marks'])}"
                )

    def test_the_planner_rule_routes_no_card_workbench_on_a_phrase(self):
        body = _read(BRIEFS / "planner.md")
        start = body.index("**Every card leaving planning carries exactly one routing verdict**")
        rule = self._flat(body[start : body.index("## Creating each sub-issue", start)])
        for phrase in ('"sign in"', '"past expiry"', '"in production"', '"by hand"'):
            assert phrase not in rule, (
                f"planner.md's criteria rule still names {phrase} as WORKBENCH"
            )
        assert "interactive flow" not in rule
        assert "proof observation" in rule and "follow-up card" in rule, (
            "planner.md does not say where a criterion met only after the "
            "change ships goes"
        )

    def test_design_parity_routes_no_live_criterion_workbench(self):
        body = self._flat(_read(STANDARDS / "design-parity.md"))
        assert not re.search(r"routes\s+WORKBENCH", body), (
            "design-parity.md still routes a 'sign in' / 'verified live' card "
            "WORKBENCH"
        )

    def test_the_groomer_exclusion_names_the_operator_step(self):
        # The brief the verify agent reads, and the doc a person reads.
        for doc in (BRIEFS / "groom-verify.md", ROOT / "docs" / "groomer.md"):
            body = self._flat(_read(doc))
            assert re.search(r"`hand-built`[^.]*`operator-step`|`operator-step`[^.]*`hand-built`", body), (
                f"{doc.name}'s exclusion names `hand-built` without "
                "`operator-step` beside it"
            )


class TestCardQualityDerivesTheSlugList:
    def test_it_points_at_the_canonical_map(self):
        body = _read(STANDARDS / "card-quality.md")
        assert "config/repo-map.json" in body, (
            "card-quality.md must derive the valid slugs from the canonical "
            "map rather than restate them"
        )

    def test_it_restates_no_slug_that_the_map_does_not_carry(self):
        # The divergence test. A slug named here as a repo label that the live
        # map has dropped is a slug someone will write onto a card, and the
        # relay will bounce it.
        body = _read(STANDARDS / "card-quality.md")
        named = set(re.findall(r"`repo:([a-z0-9][a-z0-9-]*)`", body))
        # `repo:<slug>` is the placeholder form, not a slug.
        named.discard("slug")
        stale = named - _repo_slugs()
        assert not stale, (
            f"card-quality.md names repo slug(s) {sorted(stale)} that "
            "config/repo-map.json does not carry"
        )

    def test_no_agent_document_restates_a_stale_slug(self):
        slugs = _repo_slugs()
        offenders = []
        for doc in sorted(BRIEFS.glob("*.md")) + sorted(STANDARDS.glob("*.md")):
            named = set(re.findall(r"`repo:([a-z0-9][a-z0-9-]*)`", _read(doc)))
            named.discard("slug")
            for bad in sorted(named - slugs):
                offenders.append(f"{doc.name} names repo:{bad}")
        assert not offenders, "; ".join(offenders)


class TestTheStandardsTheWaveChanged:
    def test_engineering_checks_disjoint_file_ownership_at_plan_time(self):
        body = _read(STANDARDS / "engineering.md")
        assert re.search(r"plan time|at plan time|planning time", body, re.I), (
            "engineering.md still only ASKS the builder for disjoint files; "
            "the check happens when the plan is cut"
        )

    def test_design_parity_states_the_live_visual_qa_caveat(self):
        body = _read(STANDARDS / "design-parity.md")
        assert "visual-QA" in body or "visual QA" in body
        assert "DRE-2831" in body, (
            "design-parity.md must state that the mechanical FLEET signal "
            "rarely fires on real cards"
        )
        assert re.search(r"rarely fires|does not always|not a promise", body, re.I)

    def test_untrusted_content_names_fetched_web_content(self):
        body = _read(STANDARDS / "untrusted-content.md")
        assert re.search(r"fetched web|web content|web page|web search", body, re.I), (
            "untrusted-content.md never names fetched web content as "
            "untrusted data"
        )

    def test_architecture_shows_the_lane_flow(self):
        body = _read(STANDARDS / "architecture.md")
        assert "lane-contract" in body, (
            "architecture.md must point at the contract the flow is rendered "
            "from rather than carry a second copy that drifts"
        )

    def test_design_system_states_the_lock_and_multi_brand_rules(self):
        # DRE-3938: the CEO's 2026-09-14 decision, stated where agents read it.
        # The folder shape without the lock rule is a filing convention; the
        # lock rule is what makes a design's atoms a closed, checkable set.
        body = _read(STANDARDS / "design-system.md")
        assert "## The lock rule" in body
        assert "## The multi-brand rule" in body
        assert "LOCK.json" in body, (
            "design-system.md states a lock with nowhere to record it"
        )
        assert "adr-design-system-and-new-roles.md" in body, (
            "design-system.md must link the agent-bureau ADR that is the "
            "decision record, rather than be its own authority"
        )

    def test_the_design_checklist_is_answerable_from_the_files(self):
        # Every item is a file question on purpose. A gate that needs a live
        # tool, a login or a person's eye is not a gate (DRE-3075's shape: a
        # criterion nobody can answer at the moment it is asked).
        body = _read(STANDARDS / "design-system.md")
        assert "from the files alone" in body
        assert "blocking finding" in body, (
            "a checklist whose failure is not blocking gates nothing"
        )

    def test_the_unanswerable_design_check_stays_out_and_says_why(self):
        # The absence is a decision (CEO, 2026-09-16), and the ADR still
        # describes the published project — so a reader who finds this
        # checklist shorter than the ADR must find the reason here rather than
        # conclude the item was forgotten and put it back.
        body = _read(STANDARDS / "design-system.md")
        heading = "## Not on the checklist, deliberately"
        assert heading in body, (
            "design-system.md drops the published-Claude-Design check without "
            "recording that it was dropped"
        )
        checklist = body[body.index("checklist — what gates") : body.index(heading)]
        assert "Claude Design" not in checklist, (
            "the published-Claude-Design item is back in the checklist; it "
            "cannot be answered from the files"
        )
        record = body[body.index(heading) :]
        assert "cannot be answered from the files" in record
        assert re.search(r"Designer verifies it by hand", record), (
            "the record must name who does check it, or the check is simply "
            "gone rather than moved"
        )


class TestTheQueueIsCalledQueued:
    """DRE-6751: what people and briefed agents read names the queue `Queued`.

    The planning exit has landed in `Queued` since DRE-6742, and the pipeline's
    writers write it. A brief still teaching `Backlog` sends an agent, or a
    person, looking for the column the cards are no longer in. What stays is
    history — a measurement, a census, a split as it landed on a date — and
    the one sentence saying which name `Queued` replaced; each is declared
    below by a phrase on its line, so a new live mention has nowhere to hide.
    """

    # The documents the card names. A line naming `Backlog` must carry one of
    # its file's phrases.
    HISTORY = {
        "README.md": (
            "260 Backlog cards",  # DRE-3236's measured merge-sync
            "Backlog held **226** cards",  # the 2026-08-26 census
        ),
        # Once Backlog retired (DRE-6753) it is a retired alias, which no
        # brief or standard may name at all (test_agent_docs_lane_vocabulary),
        # so neither standard keeps a history line naming it.
        "standards/architecture.md": (),
        "standards/card-quality.md": (),
        "docs/groomer.md": ("of a 226-card Backlog",),
        "docs/hand-built-migration.md": ("were parked in Backlog",),
        "docs/hand-work-migration.md": (
            "  in Backlog.",  # DRE-5412's epic, 2026-09-30
            "Auto-promoted Backlog → Hand-work",  # receipts quoted as posted
            "`Backlog -> Hand-work`",  # Linear's history, quoted
        ),
        "docs/blocker-classes.md": (),
        "docs/epic-comment-cap.md": (),
    }

    # Since the flip (DRE-7120) nothing is built from `Todo`, so the board
    # line drawn for an agent goes from `Queued` straight to `In Progress`
    # (DRE-7122).
    LANE_ORDER = (
        "`Intake` → `Planning` → `Green Light` → `Queued` → "
        "`In Progress` → `In Review` → `Done`"
    )

    @staticmethod
    def _flat(text: str) -> str:
        return re.sub(r"\s+", " ", text)

    def _documents(self) -> list[Path]:
        named = [ROOT / rel for rel in self.HISTORY]
        return sorted(BRIEFS.glob("*.md")) + sorted(STANDARDS.glob("*.md")) + named

    def test_backlog_is_named_only_as_history(self):
        offenders = []
        for doc in self._documents():
            rel = str(doc.relative_to(ROOT))
            allowed = self.HISTORY.get(rel, ())
            for n, line in enumerate(_read(doc).splitlines(), 1):
                if re.search(r"\bBacklog\b", line) and not any(p in line for p in allowed):
                    offenders.append(f"{rel}:{n}: {line.strip()}")
        assert not offenders, (
            "a document still names `Backlog` as the live queue; the planning "
            "exit writes `Queued` (DRE-6742):\n" + "\n".join(offenders)
        )

    def test_every_declared_history_line_is_still_there(self):
        # A phrase that matches nothing is an exemption nobody needs, and the
        # next live mention could be written to fit it.
        stale = [
            f"{rel}: {phrase!r}"
            for rel, phrases in self.HISTORY.items()
            for phrase in phrases
            if phrase not in _read(ROOT / rel)
        ]
        assert not stale, "; ".join(stale)

    def test_the_planner_brief_reads_the_lanes_from_the_standard(self):
        # DRE-9684: the planner brief no longer draws the board; it cites the
        # card-quality section that states the lanes, and the lane order a
        # build brief draws is held by the test below.
        body = self._flat(_read(BRIEFS / "planner.md"))
        assert "The board is `Intake`" not in body
        assert f"`standards/card-quality.md`, `{LIFECYCLE_SECTION}`" in body
        assert "Queued → In Progress → In Review → Done" in self._flat(
            _read(STANDARDS / "card-quality.md")).replace("`", "")

    def test_every_brief_that_draws_the_board_draws_queued(self):
        drawn = []
        for brief in sorted(BRIEFS.glob("*.md")):
            body = self._flat(_read(brief))
            if "The board is `Intake`" not in body:
                continue
            drawn.append(brief.name)
            assert "`Green Light` → `Queued` → `In Progress`" in body, (
                f"{brief.name}'s board line does not put `Queued` between "
                "`Green Light` and `In Progress`"
            )
        assert set(BUILD_BRIEFS) <= set(drawn), (
            f"a build brief stopped drawing the board: {sorted(set(BUILD_BRIEFS) - set(drawn))}"
        )

    def test_the_planner_table_lands_a_subissue_in_queued(self):
        rows = [
            ln for ln in _read(BRIEFS / "planner.md").splitlines()
            if ln.startswith("| **subissue** |")
        ]
        assert len(rows) == 1
        assert rows[0].split("|")[3].strip() == "`Queued`"

    def test_the_parked_row_lands_in_queued(self):
        for doc in (STANDARDS / "card-quality.md",):
            rows = [ln for ln in _read(doc).splitlines() if ln.startswith("| **PARKED** |")]
            assert len(rows) == 1, f"{doc.name} has {len(rows)} PARKED rows"
            assert rows[0].split("|")[3].strip().startswith("`Queued`"), (
                f"{doc.name}'s PARKED row does not land the card in `Queued`"
            )

    def test_a_mechanical_blocker_parks_in_queued(self):
        # report_agent_result.sh parks the card in lane_contract.QUEUE_LANE.
        for name in AGENT_TASK_BRIEFS:
            body = self._flat(_read(BRIEFS / name))
            assert "parks the card in `Queued`" in body, (
                f"{name} does not say a mechanical blocker parks in `Queued`"
            )


class TestTheLifecycleStartsInProgress:
    """DRE-7122: what people and briefed agents read follows the flip (DRE-7120).

    The sweep promotes a FLEET card out of `Queued` into `In Progress`, and
    that move is the one the relay dispatches. A standard or brief still
    sending a card to `Todo` tells the CEO, the planner and every build agent
    to put work where nothing builds it. What stays is history: a sentence
    naming `Todo` must carry a DRE id and a date, so it reads as a record of
    what the board did then, not as how it works now.
    """

    LIFECYCLE = "Queued → In Progress → In Review → Done"
    # The planner brief cites card-quality.md for the lanes and the verdicts
    # rather than restating them (DRE-9684).
    DOCS = (STANDARDS / "card-quality.md",)

    @staticmethod
    def _flat(text: str) -> str:
        return re.sub(r"\s+", " ", text)

    @classmethod
    def _sentences(cls, text: str) -> list[str]:
        # A paragraph, list item, heading or table row is a block of its own,
        # and a block splits into sentences at the end of each.
        blocks, block = [], []
        for line in text.splitlines():
            if not line.strip() or re.match(r"\s*(\||#|[-*>] |\d+\. )", line):
                blocks.append(" ".join(block))
                block = []
            if re.match(r"\s*(\||#|```)", line):
                blocks.append(line)
            elif line.strip():
                block.append(line)
        blocks.append(" ".join(block))
        return [
            sentence
            for b in blocks
            for sentence in re.split(r"(?<=[.!?])\s+(?=[A-Z`*(\[])", cls._flat(b))
            if sentence
        ]

    def test_the_lifecycle_reads_queued_to_done_through_in_progress(self):
        for doc in self.DOCS:
            body = self._flat(_read(doc)).replace("`", "")
            assert self.LIFECYCLE in body, (
                f"{doc.name} does not state the lifecycle {self.LIFECYCLE!r}"
            )

    def test_fleet_routes_to_in_progress(self):
        for doc in self.DOCS:
            rows = [ln for ln in _read(doc).splitlines() if ln.startswith("| **FLEET** |")]
            assert len(rows) == 1, f"{doc.name} has {len(rows)} FLEET rows"
            assert rows[0].split("|")[3].strip().startswith("`In Progress`"), (
                f"{doc.name}'s FLEET row does not route the card to `In Progress`"
            )

    def test_the_contract_agrees_with_the_fleet_row(self):
        fleet = next(v for v in _verdicts() if v["name"] == "FLEET")
        assert fleet["destination"] == "In Progress"

    def test_the_ceo_proceeds_by_moving_the_card_back_to_in_progress(self):
        for doc in self.DOCS + (BRIEFS / "engineer.md",):
            body = self._flat(_read(doc))
            assert re.search(r"moves? the card back to `In Progress`", body), (
                f"{doc.name} does not tell the CEO to move an escalated card "
                "back to `In Progress` to proceed"
            )

    def test_no_brief_or_standard_sends_a_card_to_todo(self):
        offenders = []
        for doc in sorted(BRIEFS.glob("*.md")) + sorted(STANDARDS.glob("*.md")):
            for sentence in self._sentences(_read(doc)):
                if not re.search(r"\bTodo\b", sentence):
                    continue
                if re.search(r"\bDRE-\d+\b", sentence) and re.search(r"\b\d{4}-\d{2}-\d{2}\b", sentence):
                    continue
                offenders.append(f"{doc.relative_to(ROOT)}: {sentence[:160]}")
        assert not offenders, (
            "a brief or standard still names `Todo` as a live lane; mark a "
            "history sentence with its DRE id and date:\n" + "\n".join(offenders)
        )

    def test_no_agents_yaml_trigger_names_todo(self):
        triggers = {}
        role = None
        for line in _read(ROOT / "agents.yaml").splitlines():
            m = re.match(r"\s*-?\s*name:\s*(\S+)", line)
            if m:
                role = m.group(1)
            m = re.match(r"\s*trigger:\s*(.*)", line)
            if m:
                triggers[role] = m.group(1)
        assert triggers, "agents.yaml carries no trigger strings"
        stale = {r: t for r, t in triggers.items() if re.search(r"\bTodo\b", t)}
        assert not stale, f"agents.yaml triggers still name Todo: {stale}"
        for build in ("engineer", "frontend", "devops"):
            assert "→ Queued → In Progress → relay repository_dispatch (agent-execute)" in triggers[build], (
                f"the {build} trigger does not start the build at `In Progress`"
            )
        assert "→ In Progress → relay repository_dispatch (agent-plan)" in triggers["planner"], (
            "the planner trigger does not activate an epic at `In Progress`"
        )
