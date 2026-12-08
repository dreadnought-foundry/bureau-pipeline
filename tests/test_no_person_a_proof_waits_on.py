"""No person a proof waits on, in the three proof-facing documents (DRE-7955, epic DRE-7944).

A proof row, a proof hold and a proof card wait on nobody but the pipeline,
and on the CEO only for a business decision of his. DRE-7773 took "the CEO
reads and closes this card" out of the documents. DRE-7954 took the operator
out of the proof run's own brief. This card finishes the job for the planner's
brief and the card standard, which state the new rules once:

- an epic closes on the sweep pass after its last build card is Done, and its
  open PROOF and OPERATOR cards carry on under it (DRE-7948);
- the record's critic accepts a wording-only row in its verdict, and a person
  never does (DRE-7949);
- a record whose unmet rows all carry a cause, or are history rows, closes its
  card with one fix card in Intake (DRE-7952);
- a press only a person can make after merge is never a row, and the plan
  critic refuses the row (DRE-7950); since DRE-9734 it is written where the
  standard sends a step for a person, and never as an operator card in front
  of the PROOF.

DRE-9734 (the CEO's decision of 2026-11-14, agent-bureau's
`adr-no-person-work-from-planning.md`) adds: a plan writes no card for a
person except a kept act, his own sign-in or a step that acts on production;
a proof's setup on the sandbox repository is a `proof-stage` block on the
PROOF card (DRE-9733); and inside an epic a DRE-3075 observation is a
criterion on the PROOF, the follow-up card kept for a one-off card only.

The phrases are matched the way DRE-7954's test matches them: lowercased,
backticks removed, whitespace collapsed. Before this card the planner's brief
and the standard said them; the proof brief had stopped with DRE-7954.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
# `reconcile` reads `os.environ["REPO"]` at import, and `proof_dispatch`
# imports it; `test_proof_press_rule.py` sets it the same way.
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")

import epic_cap  # noqa: E402
import plan_proof_reach  # noqa: E402
import proof_dispatch  # noqa: E402
import proof_gap  # noqa: E402
import proof_record  # noqa: E402

PROOF = ROOT / "briefs" / "proof.md"
PLANNER = ROOT / "briefs" / "planner.md"
STANDARD = ROOT / "standards" / "card-quality.md"
DOCUMENTS = (PROOF, PLANNER, STANDARD)

PROOF_CARD_HEADING = "## Every epic ends with a proof card"
EPICS_HEADING = "## Epics"

#: The phrases no proof-facing document may say — identical to DRE-7954's list
#: (`tests/test_proof_press_rule.py`'s `NO_PERSON_WAIT`).
NO_PERSON_WAIT = (
    "waiting for the operator's press",
    "accepted by operator decision",
    "put to the operator",
    "held for the operator",
    "the operator writes the decision",
    "for the operator's decision",
    "holds the card for the operator",
    "the operator runs a proof",
)

#: The CEO's row, read from the plan critic's own list.
CEO_ROW = plan_proof_reach.PERSON_ROWS[1]
BUSINESS = "business decision"

#: Each name the standard states, the card that owns it, and the module that
#: holds it — read there, never restated as code here.
OWNERS = (
    ("DRE-7948", "epic_cap.follow_on", epic_cap, "follow_on"),
    ("DRE-7949", "ACCEPTANCE_MARK", proof_record, "ACCEPTANCE_MARK"),
    ("DRE-7949", "WORDING_OPENING", proof_record, "WORDING_OPENING"),
    ("DRE-7952", "proof_gap.file_fix_card", proof_gap, "file_fix_card"),
    ("DRE-7950", "FINDING_PERSON_PRESS", plan_proof_reach, "FINDING_PERSON_PRESS"),
    ("DRE-7951", "RECHECK_REASON", proof_dispatch, "RECHECK_REASON"),
    ("DRE-7951", "LAST_TIMED_REASON", proof_dispatch, "LAST_TIMED_REASON"),
)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _flat(text: str) -> str:
    return " ".join(text.split())


def _plain(text: str) -> str:
    """Lowercased, backticks removed, whitespace collapsed (DRE-7954)."""
    return _flat(text.replace("`", "")).lower()


def _section(path: Path, heading: str) -> str:
    """From the line opening `heading` to the next `## ` heading of `path`."""
    found = re.search(rf"^{re.escape(heading)}.*?(?=^## )", _read(path), re.S | re.M)
    assert found, f"{path.name} has no `{heading}` section"
    return found.group(0)


def _paragraphs(text: str) -> list[str]:
    """The text cut at blank lines, each paragraph flattened."""
    return [_flat(p) for p in re.split(r"\n\s*\n", text) if p.strip()]


def _says_together(text: str, *needles: str) -> bool:
    """One paragraph of `text` carries every needle."""
    return any(all(n in p for n in needles) for p in _paragraphs(text))


def _name(path: Path) -> str:
    return str(path.relative_to(ROOT))


# --- DRE-9734: no operator card in front of a proof -------------------------

PLAN_CRITIC = ROOT / "standards" / "plan-critic.md"
REACH = ROOT / "scripts" / "plan_proof_reach.py"

#: What no text the planner, the critics or the proof run reads may say.
BANNED = ("is its own OPERATOR card", "an OPERATOR card the PROOF is blocked by")
BANNED_IN = (PLANNER, STANDARD, PLAN_CRITIC, PROOF, REACH)

#: The bold opening of the standard's one full statement of the rule.
RULE_OPENING = ("A plan writes no card for a person except a kept act, the CEO's own "
                "sign-in or a step that acts on production (DRE-9734).")

#: How every other text names the rule when it sends a step to it.
RULE_NAME = "rule for a card for a person"

#: The rule's sentence on the three declared lines, pinned.
RULE_SENTENCE = ("A person-marked card in a plan carries, on a line of its own outside "
                 "fenced code, one of three declared lines:")

#: The proof-stage paragraph's opening, exactly.
STAGE_OPENING = ("**A proof's setup on the sandbox repository is a `proof-stage` block "
                 "on the PROOF card (DRE-9733).**")
WHICH_ROW = "**Which row a press gets.**"

#: DRE-9728's paragraph, linked from the rule and never restated.
MACHINE_PARAGRAPH = "**A machine step is never an OPERATOR card (DRE-9728).**"

#: The DRE-3075 follow-up card, and the limit every mention of it carries.
FOLLOW_UP = "carrying `needs-human` and `no-code`"
ONE_OFF = "for a one-off card only"
IN_AN_EPIC = "is never filed as a `needs-human` card"


def _plain_case(text: str) -> str:
    return " ".join(text.split()).casefold()


@pytest.mark.parametrize("path", BANNED_IN, ids=_name)
@pytest.mark.parametrize("phrase", BANNED)
def test_no_text_writes_an_operator_card_in_front_of_a_proof(path, phrase):
    assert _plain_case(phrase) not in _plain_case(_read(path)), (
        f"{_name(path)} still says {phrase!r} — a step for a person goes where "
        "standards/card-quality.md's rule sends it (DRE-9734)")


def test_the_banned_reading_catches_a_sentence_split_across_lines():
    split = "a press is its own\nOPERATOR card the PROOF is blocked\n   by, and"
    assert _plain_case(BANNED[0]) in _plain_case(split)
    assert _plain_case(BANNED[1]) in _plain_case(split.replace("is its own", "is an"))


class TestTheRuleForACardForAPerson:
    """`standards/card-quality.md` states the rule once."""

    def setup_method(self):
        self.text = _read(STANDARD)
        self.flat = _flat(self.text)

    def rule(self) -> str:
        at = self.flat.index(f"**{RULE_OPENING}**")
        return self.flat[at:at + 4000]

    def test_the_rule_is_stated_once(self):
        assert self.flat.count(f"**{RULE_OPENING}**") == 1
        assert RULE_SENTENCE in self.flat

    def test_the_three_declared_lines(self):
        rule = self.rule()
        for line in ("`**Kept act:** <id>`", "`**CEO sign-in:**", "`**Acts on production:**"):
            assert line in rule, line

    def test_the_kept_acts_are_the_tables(self):
        import operator_rules
        rule = self.rule()
        for act in operator_rules.load_rules()["ceo_acts"]:
            assert f"`{act['id']}`" in rule, act["id"]
        for kept in ("AWS access", "billing and account settings",
                     "GitHub organization membership and App permissions",
                     "creating a GitHub organization", "GitHub secrets",
                     "branch protection", "the CEO's own sign-in"):
            assert kept in rule, kept

    def test_a_repository_variable_is_never_a_kept_act(self):
        rule = self.rule()
        assert "`gh variable set`" in rule and "`gh variable delete`" in rule
        assert "GitHub secrets stay kept" in rule

    def test_the_variable_rule_reads_the_kinds_file_and_overrides_every_line(self):
        rule = self.rule()
        assert "`config/operator-step-kinds.json`" in rule
        assert ("refused whichever of the three declared lines it carries — "
                "`**Kept act:**`, `**CEO sign-in:**` or `**Acts on production:**`") in rule

    def test_the_channel_pause_is_named_and_is_a_row(self):
        rule = self.rule()
        assert any("`CHANNEL_HOLD`" in s and "machine-step row" in s
                   for s in rule.split(". ")), (
            "the rule does not say the channel pause, in a plan, is a machine-step row")

    def test_the_documents_that_keep_the_pause_a_persons_call_agree(self):
        """`standards/engineering.md` and `docs/self-hosting.md` keep the call
        to pause the channel a person's; inside a plan the act is a row."""
        for path in (ROOT / "standards" / "engineering.md", ROOT / "docs" / "self-hosting.md"):
            assert _says_together(_read(path), "`CHANNEL_HOLD`", "machine-step row",
                                  "DRE-9734"), (
                f"{_name(path)} does not say a plan sets `CHANNEL_HOLD` by a "
                "machine-step row (DRE-9734)")

    def test_a_bad_kept_act_id_is_refused_whatever_else_the_card_carries(self):
        assert "whatever other declared line the card carries" in self.rule()

    def test_production_stays_out_of_the_sandbox_rule(self):
        assert "stays out of the sandbox rule" in self.rule()

    def test_it_links_dre_9728s_paragraph_and_restates_no_block(self):
        rule = self.rule()
        assert "A machine step is never an OPERATOR card" in rule
        assert "```machine-steps" not in rule
        assert self.flat.count(MACHINE_PARAGRAPH) == 1

    def test_the_check_is_named(self):
        rule = self.rule()
        for needle in ("`scripts/plan_ceo_steps.py`", "`person-card:`", "`Person cards: none`"):
            assert needle in rule, needle


class TestTheProofStageParagraph:

    def paragraph(self) -> str:
        found = [p for p in _paragraphs(_read(STANDARD)) if p.startswith(STAGE_OPENING)]
        assert len(found) == 1, f"{len(found)} paragraphs open {STAGE_OPENING!r}"
        return found[0]

    def test_it_is_there_exactly_once_after_which_row_a_press_gets(self):
        flat = _flat(_read(STANDARD))
        assert flat.count(STAGE_OPENING) == 1
        paras = _paragraphs(_read(STANDARD))
        which = next(i for i, p in enumerate(paras) if p.startswith(WHICH_ROW))
        assert paras[which + 1].startswith(STAGE_OPENING)

    def test_it_names_the_contract(self):
        para = self.paragraph()
        for needle in ("`bot-pr`", "declared sandbox", "`config/onboarding/<name>.json`",
                       "`sandbox.of`", "`config/repo-map.json`", "`agent/`",
                       '"stage"', '"cleanup"', "`FINDING_PROOF_STAGE`",
                       "`$RUNNER_TEMP/proof-stage.json`", "`Sandbox press:`",
                       "machine-step row", "DRE-9736"):
            assert needle in para, needle

    def test_it_links_the_table_and_lists_no_op(self):
        para = self.paragraph()
        assert "(../config/operator-do.json)" in para
        for op in ("file-put", "branch-delete"):
            assert f"`{op}`" not in para, op

    def test_the_planner_links_it_and_restates_no_key(self):
        brief = _read(PLANNER)
        assert _says_together(brief, "`proof-stage` block", "DRE-9733",
                              "[`standards/card-quality.md`](../standards/card-quality.md)")
        assert '"stage"' not in brief and '"cleanup"' not in brief


# --- DRE-9835: a declared sandbox, read from its declaration ----------------

#: What the standard and the planner brief said while agent-bureau-demo was the
#: one sandbox, and must not say now that a sandbox is declared (DRE-9835).
ONE_SANDBOX = (
    "the sandbox project `agent-bureau-demo`",
    "`agent-bureau-demo`, and only there",
    "only on the sandbox project",
    "exactly `dreadnought-foundry/agent-bureau-demo`",
    "the sandbox repository `dreadnought-foundry/agent-bureau-demo`",
)

#: The sandbox-press paragraph's opening.
PRESS_OPENING = "The third kind is a **sandbox press**"


def _kept(text: str) -> str:
    """Backticks kept, any letter case, whitespace and line breaks collapsed."""
    return " ".join(text.split()).casefold()


@pytest.mark.parametrize("path", (STANDARD, PLANNER), ids=_name)
@pytest.mark.parametrize("phrase", ONE_SANDBOX)
def test_no_text_names_one_sandbox(path, phrase):
    assert _kept(phrase) not in _kept(_read(path)), (
        f"{_name(path)} still says {phrase!r} — the sandbox is a declared sandbox, read "
        "from its declaration in agent-bureau (DRE-9835)")


def test_the_one_sandbox_reading_catches_a_phrase_split_across_lines():
    split = "a press on the Sandbox Project\n   `agent-bureau-demo`, inside"
    assert _kept(ONE_SANDBOX[0]) in _kept(split)


class TestADeclaredSandbox:
    """The `proof-stage` paragraph and the sandbox-press paragraph each say a
    declared sandbox, read from its declaration (DRE-9835)."""

    def _one(self, opening: str) -> str:
        found = [p for p in _paragraphs(_read(STANDARD)) if p.startswith(opening)]
        assert len(found) == 1, f"{len(found)} paragraphs open {opening!r}"
        return found[0]

    @pytest.mark.parametrize("opening", (STAGE_OPENING, PRESS_OPENING))
    def test_each_paragraph_says_a_declared_sandbox_read_from_its_declaration(self, opening):
        para = self._one(opening)
        assert "declared sandbox" in para, opening
        assert "declaration" in para.replace("declared sandbox", ""), opening
        assert "DRE-9835" in para, opening

    def test_the_stage_paragraph_names_what_reads_it_and_when(self):
        para = self._one(STAGE_OPENING)
        for needle in ("before anything is minted", "`scripts/proof_stage.py sandbox`",
                       "the App's one organization"):
            assert needle in para, needle

    def test_the_press_paragraph_names_the_project_flag_and_the_card_making_press(self):
        para = self._one(PRESS_OPENING)
        for needle in ("`--project <slug>`", "DRE-9838", "sandbox workspace", "Demo tenant",
                       "agent-bureau's sandbox", "`repo:agent-bureau-demo`", "DRE-7783",
                       "`SANDBOX FIXTURE (proof DRE-`"):
            assert needle in para, needle

    def test_the_planner_example_names_a_declared_sandbox(self):
        section = _section(PLANNER, PROOF_CARD_HEADING)
        assert "- [ ] Sandbox press: on the declared sandbox `<slug>`," in section
        assert _says_together(section, "**Write a press by the row the standard gives it.**",
                              "declared sandbox the criterion names")


@pytest.mark.parametrize("path", (STANDARD, PLAN_CRITIC), ids=_name)
def test_a_follow_up_card_is_for_a_one_off_card_only(path):
    paras = [p for p in _paragraphs(_read(path)) if FOLLOW_UP in p]
    assert paras, f"{_name(path)} no longer names the one-off follow-up card"
    for para in paras:
        assert ONE_OFF in para, (
            f"{_name(path)} asks for a follow-up {FOLLOW_UP} without the one-off "
            f"limit: {para[:200]!r}")


@pytest.mark.parametrize("path", (STANDARD, PLAN_CRITIC), ids=_name)
def test_inside_an_epic_the_observation_is_on_the_proof(path):
    assert _says_together(_read(path), "`PROOF:` card", IN_AN_EPIC), (
        f"{_name(path)} does not say inside an epic the observation is a criterion on "
        "the epic's PROOF card, never a needs-human card")


def test_the_list_is_dre_7954s():
    import test_proof_press_rule
    assert NO_PERSON_WAIT == test_proof_press_rule.NO_PERSON_WAIT


@pytest.mark.parametrize("path", DOCUMENTS, ids=_name)
@pytest.mark.parametrize("phrase", NO_PERSON_WAIT)
def test_no_document_names_a_person_a_proof_waits_on(path, phrase):
    count = _plain(_read(path)).count(phrase)
    assert count == 0, (
        f"{_name(path)} still says {phrase!r} ({count}×) — a proof row, hold or card waits "
        "on nobody but the pipeline, and on the CEO only for a business decision of his")


@pytest.mark.parametrize("path", (STANDARD, PLANNER), ids=_name)
def test_the_ceos_press_stays_for_his_business_decisions(path):
    text = _read(path)
    assert CEO_ROW in _flat(text), f"{_name(path)} no longer quotes `{CEO_ROW}`"
    assert _says_together(_section(path, PROOF_CARD_HEADING), CEO_ROW, BUSINESS), (
        f"{_name(path)}'s proof section no longer scopes `{CEO_ROW}` to a {BUSINESS} of his")
    for para in _paragraphs(text):
        if CEO_ROW not in para:
            continue
        assert BUSINESS in para or "Step that needs the CEO:" in para, (
            f"{_name(path)} quotes `{CEO_ROW}` in a paragraph about neither a {BUSINESS} "
            f"of his nor the plan's `Step that needs the CEO:` check: {para[:160]!r}")


@pytest.mark.parametrize("card,name,module,attr", OWNERS, ids=[o[1] for o in OWNERS])
def test_the_standard_names_each_owner_beside_its_card(card, name, module, attr):
    assert hasattr(module, attr), f"{module.__name__} no longer defines {attr}"
    text = _read(STANDARD)
    assert card in text, f"standards/card-quality.md does not name {card}"
    assert _says_together(text, f"`{name}`", card), (
        f"standards/card-quality.md does not name `{name}` beside its owner {card}")


class TestTheStandard:
    """`standards/card-quality.md` — the one full statement."""

    def test_an_epic_closes_once_its_build_cards_are_done(self):
        epics = _section(STANDARD, EPICS_HEADING)
        assert _says_together(epics, "DRE-7948", "last build card is Done",
                              "`epic_cap.follow_on`"), (
            "the standard's Epics section does not say an epic closes on the pass "
            "after its last build card is Done (DRE-7948)")
        for needle in ("PROOF", "OPERATOR", "promoted and dispatched", "close on their own"):
            assert _says_together(epics, "DRE-7948", needle), (
                f"the standard's epic close does not say {needle!r} of the follow-on cards")
        assert _says_together(epics, "Roll-up", "every child is Done"), (
            "the standard no longer says a roll-up parent closes when every child is Done")

    def test_the_records_critic_accepts_a_wording_only_row(self):
        proof = _section(STANDARD, PROOF_CARD_HEADING)
        assert _says_together(proof, proof_record.WORDING_OPENING, "DRE-7949"), (
            f"the standard does not name the `{proof_record.WORDING_OPENING}` row")
        assert _says_together(proof, proof_record.ACCEPTANCE_MARK, "record's critic"), (
            f"the standard does not say the record's critic accepts the row with a "
            f"`{proof_record.ACCEPTANCE_MARK}` line")
        assert _says_together(proof, "a person never does"), (
            "the standard does not say a person never accepts a row")

    def test_a_gap_closes_with_one_fix_card_in_intake(self):
        proof = _section(STANDARD, PROOF_CARD_HEADING)
        assert _says_together(proof, "DRE-7952", "one fix card", "`Intake`",
                              "`proof_gap.file_fix_card`"), (
            "the standard does not say a record of cause or history rows closes its "
            "card with one fix card in Intake (DRE-7952)")
        assert "DRE-6837" not in proof, "the standard still puts a gap record to a person"

    def test_an_after_merge_press_is_never_a_row(self):
        proof = _section(STANDARD, PROOF_CARD_HEADING)
        assert _says_together(proof, "never a row", "DRE-7950", RULE_NAME), (
            "the standard does not say a press only a person can make after merge is "
            "never a row and goes where the rule for a card for a person sends it")
        assert _says_together(proof, "`FINDING_PERSON_PRESS`", "refuses"), (
            "the standard does not say the plan critic refuses the person's row")

    def test_which_row_a_press_gets_keeps_two_rows(self):
        proof = _section(STANDARD, PROOF_CARD_HEADING)
        which = next((p for p in _paragraphs(proof)
                      if p.startswith("**Which row a press gets.**")), None)
        assert which, "the standard has no `Which row a press gets` paragraph"
        assert "`Sandbox press:`" in which and f"`{CEO_ROW}`" in which
        assert "operator's row" not in which, "the operator's row is still a row a press gets"

    def test_the_pipeline_dispatches_the_proof_and_the_holds_name_no_person(self):
        proof = _section(STANDARD, PROOF_CARD_HEADING)
        assert _says_together(proof, "2026-09-30", "pipeline dispatches",
                              "as soon as its build cards finish"), (
            "the standard does not say the pipeline dispatches a proof as soon as its "
            "build cards finish")
        assert _says_together(proof, "`🔬 proof-waiting`", "never a person"), (
            "the standard does not say the proof's hold waits on no person")


class TestThePlannerBrief:
    """`briefs/planner.md` — how the planner writes the proof card."""

    def setup_method(self):
        self.proof = _section(PLANNER, PROOF_CARD_HEADING)

    def test_an_after_merge_step_goes_where_the_standard_sends_it(self):
        assert _says_together(self.proof, RULE_NAME, "DRE-9734",
                              "reading of its result"), (
            "the planner brief does not send an after-merge person-step to the "
            "standard's rule and read its result")
        assert _says_together(self.proof, "`proof-stage` block", "DRE-9733",
                              "[`standards/card-quality.md`](../standards/card-quality.md)"), (
            "the planner brief does not point to the standard's proof-stage paragraph")

    def test_never_a_waiting_row_on_a_person(self):
        assert _says_together(self.proof, "Never write a waiting row on a person"), (
            "the planner brief does not forbid a waiting row on a person")

    def test_every_waiting_row_is_stamped(self):
        assert _says_together(self.proof, "waiting row", "stamped", "[not-before="), (
            "the planner brief does not say every waiting row the run writes is stamped")

    def test_the_operators_row_paragraph_is_gone(self):
        assert "DRE-6663" not in self.proof, (
            "the planner brief still carries the DRE-6638/DRE-6663 operator's-row paragraph")

    def test_the_held_repo_check_keeps_the_ceos_press(self):
        held = _section(PLANNER, "## A held repo: lifting the hold is a step that needs the CEO")
        assert _says_together(held, "DRE-7523", f"`{CEO_ROW}`"), (
            f"the planner brief's DRE-7523 paragraph no longer names `{CEO_ROW}`")
