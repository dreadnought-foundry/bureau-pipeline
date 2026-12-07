"""The proof card, wired into the plan run (DRE-2746, halved by DRE-3669).

`scripts/proof_and_demo.py` is worth nothing unless a real planner is TOLD to
emit the closing card and the run REFUSES an epic that has not. The card's own
reason for existing is that a brief line is not enough: "briefs are guidance a
model can skip, and this wave's own finding is that a convention nothing checks
is a convention that drifts."

So these tests pin both halves, and the second one is the load-bearing one:

  1. The BRIEF and the STANDARD say what the planner owes — ONE closing card,
     last, blocked by every sibling, not fleet-buildable. Neither may still ask
     for a demo card: the CEO decided on 2026-09-12 that there is no demo
     sitting, and the pre-approval critic reads the shape out of these two
     documents.
  2. The RUN checks the PLANNER'S OUTPUT — the cards it created, read out of
     Linear — and an epic missing the proof card is bounced back to Planning
     with the reason named. The check does not read the brief.
  3. The read seam exists: `linear_ops.py children-detail` hands the gate the
     titles, labels and formal `blocks` relations it needs. Ordering is by
     creation, not by whatever Linear returns first.
"""

import os
import re
import sys
import unittest

import yaml

REPO = os.path.join(os.path.dirname(__file__), "..")
WF = os.path.join(REPO, ".github", "workflows", "plan.yml")
PLANNER_BRIEF = os.path.join(REPO, "briefs", "planner.md")
STANDARD = os.path.join(REPO, "standards", "card-quality.md")
ARTIFACT_STANDARD = os.path.join(REPO, "standards", "plan-artifact.md")
MODULE = os.path.join(REPO, "scripts", "proof_and_demo.py")
SCRIPTS = os.path.join(REPO, "scripts")
sys.path.insert(0, SCRIPTS)

os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")
os.environ.setdefault("GH_TOKEN", "x")

import assemble_context as ac  # noqa: E402
import linear_ops  # noqa: E402

GATE = "Proof card"
#: The two steps whose prompt plans an epic, named exactly: `step_named` reads
#: a fragment, and "Plan epic" alone is the first of four.
PLAN_STEPS = ("Plan epic", "Plan epic — on the next rung")


def wf_src() -> str:
    return open(WF).read()


def wf_steps() -> list:
    doc = yaml.safe_load(wf_src())
    return [s for job in doc["jobs"].values() for s in job.get("steps") or []]


def proof_card_section() -> str:
    """The standard's `Every epic ends with a proof card` section, up to the
    next `## ` heading."""
    text = open(STANDARD).read()
    section = re.search(r"^## Every epic ends with a proof card.*?(?=^## )",
                        text, re.S | re.M)
    assert section, "the standard must still carry the proof-card section"
    return section.group(0)


def plan_prompt(name: str) -> str:
    """The prompt of the plan.yml step named exactly `name`."""
    (step,) = [s for s in wf_steps() if (s.get("name") or "") == name]
    return step["with"]["prompt"]


def step_named(fragment: str) -> dict:
    for step in wf_steps():
        if fragment.lower() in (step.get("name") or "").lower():
            return step
    raise AssertionError(
        f"no plan.yml step whose name contains {fragment!r}; have: "
        + ", ".join(repr(s.get("name")) for s in wf_steps())
    )


class BriefAndStandardTest(unittest.TestCase):
    """1 — the planner is told, in the two documents it is handed."""

    def test_the_planner_brief_names_the_closing_card(self):
        text = open(PLANNER_BRIEF).read()
        self.assertIn("PROOF:", text)

    def test_the_brief_names_the_three_conditions(self):
        text = open(PLANNER_BRIEF).read().lower()
        self.assertIn("last child", text)
        self.assertIn("blocked by every", text)
        # `never `FLEET`` — markdown emphasis around the verdict is allowed.
        self.assertRegex(text, r"(never|not|no)\W{0,3}fleet")

    def test_the_card_standard_carries_the_convention(self):
        text = open(STANDARD).read()
        self.assertIn("PROOF:", text)

    def test_neither_document_still_asks_for_a_demo_card(self):
        """INVERTED (DRE-3669). Both used to be asserted to CONTAIN `DEMO:`.
        The CEO's decision of 2026-09-12 is that there is no demo sitting — he
        reads the proof record and closes the proof card himself — and the
        pre-approval critic reads the epic shape out of exactly these two
        documents, so a demo card named here is a critic asking where the demo
        is on every plan."""
        for path in (PLANNER_BRIEF, STANDARD, ARTIFACT_STANDARD):
            self.assertNotIn("DEMO:", open(path).read(), path)

    def test_the_standard_names_the_decision_that_halved_the_shape(self):
        text = open(STANDARD).read()
        self.assertIn("2026-09-12", text)

    def test_the_standard_does_not_still_describe_a_second_closing_card(self):
        """`DEMO:` gone from the section is not the same as the section reading
        as one card. The paragraphs BELOW the numbered conditions described the
        pair in prose — "onto both cards", "leaves the pair in `Backlog`", "an
        epic missing either card" — which contradicts the five conditions above
        them and invites a planner to file the second card back. The section is
        what the pre-approval critic reads the epic shape out of, so it has to
        say one card all the way down."""
        section = proof_card_section()
        for phrase in ("both cards", "either card", "the pair was dispatched",
                       "leaves the pair"):
            self.assertNotIn(phrase, section.lower(),
                             f"{phrase!r} still describes a second closing card")

    def test_the_standard_rides_the_context_rail_for_the_planner(self):
        """card-quality.md is already assembled for the planner and both plan
        critics — the convention lands in every context that reads a plan."""
        for role in ("planner", "plan-critic-pre", "plan-critic-post"):
            self.assertIn("card-quality.md", ac.ROLE_STANDARDS[role], role)

    def test_the_code_that_reads_the_shape_does_not_still_describe_a_pair(self):
        """The standard reading as one card is not enough when the files that
        IMPLEMENT the shape still say otherwise. The second review of #397 found
        the pair language surviving in a CLI help string, two docstrings, a
        module docstring, a scored-dimension message and a workflow comment —
        each one an engineer or agent reads to learn how the gate works. Pinned
        per file, per phrase, so a new mention is named where it lands."""
        stale = {
            os.path.join(SCRIPTS, "proof_and_demo.py"): ("onto the pair",),
            os.path.join(SCRIPTS, "planner_score.py"): ("without the pair",
                                                        "pair exists"),
            os.path.join(SCRIPTS, "plan_seam.py"): ("for the pair",),
            os.path.join(SCRIPTS, "linear_ops.py"): ("last two children",
                                                     "creates the pair last"),
            WF: ("after the pair", "drops one of them"),
        }
        for path, phrases in stale.items():
            text = " ".join(open(path).read().split())
            for phrase in phrases:
                self.assertFalse(
                    phrase in text,
                    f"{os.path.relpath(path, REPO)} still says {phrase!r} — "
                    "the epic closes on ONE proof card")


class TheRunChecksThePlannersOutputTest(unittest.TestCase):
    """2 — the gate, and what it reads."""

    def test_the_gate_step_exists(self):
        step_named(GATE)

    def test_it_reads_the_cards_the_planner_created(self):
        run = step_named(GATE)["run"]
        self.assertIn("children-detail", run)
        self.assertIn("proof_and_demo.py check", run)

    def test_it_does_not_read_the_brief(self):
        """The check runs on the planner's output, not on the brief's text."""
        run = step_named(GATE)["run"]
        self.assertNotIn("briefs/", run)
        self.assertNotIn("briefs/", open(MODULE).read())

    def test_it_runs_after_the_children_exist_and_only_when_there_are_some(self):
        """A planner that escalated created no cards (DRE-2848) and must not be
        failed for the absence of two."""
        gate = step_named(GATE).get("if", "")
        self.assertIn("steps.kids.outputs.count", gate)
        self.assertIn("!= '0'", gate)
        self.assertIn("steps.route.outputs.mode == 'plan'", gate)

        names = [s.get("name") or "" for s in wf_steps()]
        self.assertLess(
            names.index(next(n for n in names if "Validate created children" in n)),
            names.index(next(n for n in names if GATE in n)),
            "the proof/demo gate must run after the children are validated",
        )

    def test_it_runs_before_the_plan_reaches_the_ceo(self):
        names = [s.get("name") or "" for s in wf_steps()]
        self.assertLess(
            names.index(next(n for n in names if GATE in n)),
            names.index(next(n for n in names if "Plan → second critic" in n)),
            "an epic missing the proof card must not reach the second critic",
        )

    def test_the_bounce_names_the_reason_and_returns_the_card_to_planning(self):
        run = step_named(GATE)["run"]
        self.assertIn("linear_ops.py comment", run)
        self.assertRegex(run, r'linear_ops\.py state "\$EPIC" "Planning"')
        self.assertIn("exit 1", run)

    def test_a_crash_posts_no_reason(self):
        """console-honesty rule 1: a check that produced no finding decided
        nothing, and must never be the reason a plan is bounced."""
        run = step_named(GATE)["run"]
        self.assertRegex(run, r'\[ -s "\$[A-Z_]*(COMMENT|BOUNCE)[A-Z_]*" \]')

    def test_the_gate_is_not_silently_optional(self):
        step = step_named(GATE)
        self.assertNotIn("continue-on-error", step)

    def test_a_revised_plan_is_checked_again(self):
        """A revision is the planner's output too. The re-check step already
        re-runs the child validation and the artifact check for exactly this
        reason — a re-plan that adds a card after the proof card, or drops it,
        must not reach the CEO because the first pass was clean."""
        run = step_named("Re-check the revised plan")["run"]
        self.assertIn("children-detail", run)
        self.assertIn("proof_and_demo.py check", run)
        self.assertRegex(run, r'linear_ops\.py state "\$EPIC" "Planning"')


class TheReadSeamTest(unittest.TestCase):
    """3 — `children-detail`, the one query that answers the gate's question."""

    def test_the_command_is_registered(self):
        src = open(os.path.join(SCRIPTS, "linear_ops.py")).read()
        self.assertIn('"children-detail": cmd_children_detail', src)

    def test_it_asks_for_everything_the_gate_reads(self):
        """The door's `children` read with relations (DRE-9555): each child a
        `/cards` node, which carries every field the gate reads."""
        import bureau_read

        src = open(os.path.join(SCRIPTS, "linear_ops.py")).read()
        body = re.search(
            r"^def cmd_children_detail\(.*?(?=^def )", src, re.S | re.M)
        self.assertIsNotNone(body, "cmd_children_detail must exist")
        self.assertIn("relations=True", body.group(0))
        for field in ("identifier", "title", "description", "createdAt", "labels"):
            self.assertIn(field, bureau_read.CARD_FIELDS, field)
        self.assertIn("inverseRelations", bureau_read.RELATION_FIELDS)

    def test_it_orders_by_creation_not_by_whatever_linear_returns(self):
        """`the last two children` is only meaningful against a stable order,
        and the planner creates the pair last."""
        nodes = [
            {"identifier": "DRE-2", "title": "b", "description": "",
             "createdAt": "2026-08-31T10:00:00.000Z",
             "labels": {"nodes": []}, "inverseRelations": {"nodes": []}},
            {"identifier": "DRE-1", "title": "a", "description": "",
             "createdAt": "2026-08-31T09:00:00.000Z",
             "labels": {"nodes": []}, "inverseRelations": {"nodes": []}},
        ]
        records = linear_ops.child_detail_records(nodes)
        self.assertEqual([r["identifier"] for r in records], ["DRE-1", "DRE-2"])

    def test_it_reports_only_formal_blocks_relations(self):
        node = {
            "identifier": "DRE-9", "title": "PROOF: x", "description": "",
            "createdAt": "2026-08-31T09:00:00.000Z",
            "labels": {"nodes": [{"name": "repo:bureau-pipeline"}]},
            "inverseRelations": {"nodes": [
                {"type": "blocks", "issue": {"identifier": "DRE-1"}},
                {"type": "related", "issue": {"identifier": "DRE-2"}},
            ]},
        }
        record = linear_ops.child_detail_records([node])[0]
        self.assertEqual(record["blocked_by"], ["DRE-1"])
        self.assertEqual(record["labels"], ["repo:bureau-pipeline"])
        self.assertEqual(record["title"], "PROOF: x")


class ThePlannerIsToldInTheRunTest(unittest.TestCase):
    """The prompt the planner actually receives — the brief is guidance a model
    can skip, so the run's own numbered process names the closing card too."""

    def test_the_plan_prompt_names_the_closing_card(self):
        prompt = step_named("Plan epic")["with"]["prompt"]
        self.assertIn("PROOF:", prompt)
        self.assertIn("proof_and_demo.py check", prompt)

    def test_the_plan_prompt_no_longer_asks_for_a_demo_card(self):
        """INVERTED (DRE-3669): the prompt used to require `DEMO:` beside the
        proof card. The planner files one closing child now."""
        self.assertNotIn("DEMO:", step_named("Plan epic")["with"]["prompt"])

    def test_neither_plan_prompt_asks_for_the_closing_line(self):
        """INVERTED (DRE-7773): the prompt used to give `CLOSING_LINE` verbatim
        because the gate refused a proof card without it. The card closes on
        its approved, all-met record now, so neither planning prompt asks for
        the line or for a criterion saying the CEO closes the card."""
        sys.path.insert(0, SCRIPTS)
        import proof_and_demo  # noqa: E402

        for name in PLAN_STEPS:
            prompt = plan_prompt(name)
            self.assertNotIn(proof_and_demo.CLOSING_LINE, prompt, name)
            self.assertNotIn("closes it after reading the record", prompt, name)

    def test_both_plan_prompts_point_to_where_the_card_closes_on_its_record(self):
        """DRE-9683: the rule is stated once, in the brief's proof-card
        section, and both planning prompts name that section instead of
        restating it."""
        heading = "## Every epic ends with a proof card (DRE-2746, halved by DRE-3669)"
        with open(PLANNER_BRIEF, encoding="utf-8") as f:
            brief = f.read()
        start = brief.index(heading + "\n")
        end = brief.find("\n## ", start + 1)
        section = " ".join(brief[start:end].split())
        self.assertIn("no criterion about merging, reading or closing the record", section)
        self.assertIn("closes on its approved all-met record", section)
        for name in PLAN_STEPS:
            self.assertIn(f"`{heading}`", plan_prompt(name), name)


class NoDocumentAsksAPersonToCloseTheProofTest(unittest.TestCase):
    """DRE-7773. The CEO decided on 2026-10-22 that he does not close every
    card: a proof card closes on its approved, all-met record (DRE-5919), and
    nothing in a PROOF card or its record asks him to read or close it. So no
    document that tells a planner how to write the card, or a proof run how to
    write the record, still asks for the closing line, a criterion saying a
    person closes the card, or a closing row."""

    PHRASES = (
        "The CEO reads this record and closes this card",
        "closes the proof card himself",
        "closes the card himself",
        "the CEO reads the merged record",
        "the CEO reads it and closes the card",
        "the CEO closes this card after reading",
        "the CEO closes it after reading",
        "the closing line",
        "accountable readers",
        "Open: the CEO's step",
    )
    DOCUMENTS = (
        PLANNER_BRIEF,
        os.path.join(REPO, "briefs", "proof.md"),
        STANDARD,
        os.path.join(REPO, "README.md"),
        os.path.join(REPO, "standards", "plan-artifact.md"),
    )

    def assertSaysNone(self, text: str, where: str):
        flat = " ".join(text.split()).lower()
        for phrase in self.PHRASES:
            self.assertNotIn(" ".join(phrase.split()).lower(), flat,
                             f"{where} still says {phrase!r}")

    def test_no_document_says_it(self):
        for path in self.DOCUMENTS:
            self.assertSaysNone(open(path, encoding="utf-8").read(),
                                os.path.relpath(path, REPO))

    def test_neither_plan_prompt_says_it(self):
        for name in PLAN_STEPS:
            self.assertSaysNone(plan_prompt(name), f"the {name!r} prompt")

    def test_the_comment_above_the_proof_gate_says_it_closes_on_its_record(self):
        text = wf_src()
        above = text[:text.index("- name: Proof card — the epic's last child")]
        block = re.sub(r"(?m)^\s*#", " ", above[above.rindex("\n\n"):])
        self.assertSaysNone(block, "the comment above the proof gate")
        self.assertIn("closes on its approved all-met record", " ".join(block.split()))
