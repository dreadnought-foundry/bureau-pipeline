"""The planner's instructions state each rule once, and CI holds them there
(DRE-9685).

Epic DRE-9620 shortens the planner's instructions so each rule appears once,
at the heading where it applies, with one sentence of reason. DRE-9683 cut the
`Plan epic` prompt to the run's own steps, DRE-9684 rewrote the first half of
`briefs/planner.md`, and DRE-9685 rewrote the second half — from
`## Every epic ends with a proof card (DRE-2746, halved by DRE-3669)` to the
end. This suite turns DRE-9682's `planner_rules_once.py check` on in CI, so a
later edit that restates a rule word for word fails here instead of drifting
back, and it pins what the second half's rewrite had to keep:

  1. `check` passes on the repo, and fails in a throwaway copy where one
     12-word sentence of the brief is copied into the `Plan epic` prompt.
  2. The brief no longer states the turn-ending rule: the `Plan epic` prompt is
     its home, and the brief points there, citing the record (DRE-5564).
  3. The six incident stories the second half told are told in
     `architecture/decisions/adr-planner-brief-incidents.md` — or, for
     DRE-6603, in `standards/card-quality.md` — and the brief cites where.
  4. Everything above the proof-card heading, the escalation-choices
     paragraph, and the initiative-context heading with its citation are
     byte for byte what they were.
  5. `tests/fixtures/planner-never-rules/brief-part-2.json` holds one record
     per second-half line that said `never` at 74ee2b8 (24 of them).

Run: cd bureau-pipeline && python3 -m pytest tests/test_planner_instructions_once.py -v
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import planner_rules_once as pro  # noqa: E402

BRIEF = ROOT / "briefs" / "planner.md"
ADR = ROOT / "architecture" / "decisions" / "adr-planner-brief-incidents.md"
CARD_QUALITY = ROOT / "standards" / "card-quality.md"
WF = ROOT / ".github" / "workflows" / "plan.yml"
NEVER_DIR = ROOT / "tests" / "fixtures" / "planner-never-rules"
SCRIPT = ROOT / "scripts" / "planner_rules_once.py"

PROOF_HEADING = "## Every epic ends with a proof card (DRE-2746, halved by DRE-3669)"
ESCALATION_HEADING = "## When NOT to plan — hand-planning is an escalation (DRE-2848)"
INITIATIVE_HEADING = "## The initiative's context and its approved designs (DRE-8304)"

#: The headings DRE-9683, DRE-9684, DRE-9685 and the epic's PROOF share as a
#: contract, byte for byte.
CONTRACT_HEADINGS = (
    "## Classifying the card itself (DRE-3029)",
    "## Creating each sub-issue — write the file's CONTENTS, never its path",
    PROOF_HEADING,
    "## The plan artifact (what the CEO green-lights) — and the roll-up split",
    "## The plan comment (for the CEO — non-technical)",
    ESCALATION_HEADING,
    INITIATIVE_HEADING,
)

#: Everything above the proof-card heading, by length and sha256: DRE-9685
#: rewrites only the second half. First pinned at DRE-9685's merge base
#: (22abac25, 24382 bytes, sha256 441d1e6a…), which held DRE-9684's rewrite.
#: Re-pinned deliberately by DRE-9725, which adds the section
#: `## Removing a mechanism: the Replaced by line (DRE-9725)` to the first
#: half beside the acceptance-criteria guidance it belongs with. A card that
#: legitimately edits the first half re-pins here and names itself, so a
#: deliberate re-pin stays distinguishable from a silenced guard. Re-pinned by
#: DRE-9734, which replaces the "Human/infra work is NOT agent:engineer"
#: bullet with the rule for a card for a person and limits the DRE-3075
#: follow-up card to a one-off card in the routing-verdict bullet. Re-pinned
#: by DRE-10034, which adds the `recommendation` key to the classification
#: section's answer list. Re-pinned by DRE-10832, which adds the section
#: `## A pre-launch project is planned in batches (DRE-10828)` after
#: `## What good decomposition looks like`. Re-pinned by DRE-12472, which has
#: that section fill a batch up to the critic's refusal line.
FIRST_HALF_LEN = 27122
FIRST_HALF_SHA256 = "9f56657a16f73412423824bd9a051bb4ae6fe7cc22db82c5856e0ca5896b89fd"

#: The escalation-choices paragraph, by length and sha256 — identical at
#: 74ee2b8 and at the merge base. `tests/test_escalation_choices.py` holds it
#: word for word to the roll-up and one-off prompts, which this epic does not
#: edit.
CHOICES_START = "Then write the choices as JSON"
CHOICES_END = "is parked for the operator, not put to the CEO."
CHOICES_LEN = 1504
CHOICES_SHA256 = "7d52a66281fab6fde8485ecdede9b99af5db587c2a48e5887bf5127359e2c9c6"

#: `tests/test_planner_no_background_wait.py`'s pattern for the rule.
NEVER_END_TURN_RE = re.compile(r"(?i)\bnever end your turn\b[^.]{0,80}\bstill running\b")

#: The six stories the second half told at 74ee2b8, by the heading key the
#: brief cites, and a phrase only the telling carried.
MOVED = {
    "DRE-7711": "six sandbox tasks",
    "DRE-6597": "--filter-pattern system-alert",
    "DRE-3039": "stamped nothing",
    "DRE-7600": "since 2026-09-08",
    "DRE-5564": "$5.17",
}

#: DRE-6603's story is told in card-quality.md, so the brief cites it there.
DRE_6603_SECTION = ("A PROOF criterion the run cannot observe is caught when "
                    "the plan is written (DRE-6603)")
DRE_6603_PHRASE = "Nine proofs stood open"

THINK_LESS = re.compile(
    r"(?i)\b(think less|less thinking|overthink|keep (?:your )?(?:reasoning|thinking) "
    r"(?:short|brief)|limit (?:your )?(?:exploration|reasoning|thinking)|"
    r"(?:reason|think) (?:briefly|quickly))\b")

#: The `Plan epic` prompt line the throwaway copy inserts a brief sentence after.
PROMPT_ANCHOR = "1. Explore this repo enough to ground the plan in reality."


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _flat(text: str) -> str:
    return " ".join(text.split())


def _brief() -> str:
    return _read(BRIEF)


def _second_half() -> str:
    body = _brief()
    return body[body.index(PROOF_HEADING):]


def _section(body: str, heading: str) -> str:
    start = body.index(heading)
    end = body.find("\n## ", start + 1)
    return body[start:] if end < 0 else body[start:end]


def _run(*args: str, root: Path = ROOT) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args, "--root", str(root)],
        capture_output=True, text=True, timeout=300)


# ===========================================================================
# 1. CI holds the planner's instructions to one statement per rule
# ===========================================================================
class TestCheckHoldsTheInstructions:
    def test_check_passes_on_this_branch(self):
        result = _run("check")
        assert result.returncode == 0, result.stdout + result.stderr
        assert result.stdout.startswith(pro.TAG), result.stdout
        assert pro.RUN_LINE not in result.stdout, result.stdout
        assert pro.NOT_HELD_LINE not in result.stdout, result.stdout

    def test_a_brief_sentence_copied_into_the_prompt_fails_check(self, tmp_path):
        # A throwaway copy, never the real workflow file.
        root = tmp_path / "copy"
        for rel in ("briefs/planner.md", ".github/workflows/plan.yml"):
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / rel, root / rel)
        shutil.copytree(ROOT / "standards", root / "standards")
        shutil.copytree(NEVER_DIR, root / "tests" / "fixtures" / "planner-never-rules")

        clean = _run("check", root=root)
        assert clean.returncode == 0, clean.stdout + clean.stderr

        sentence = _proof_sentence()
        workflow = root / ".github" / "workflows" / "plan.yml"
        text = _read(workflow)
        at = text.index(PROMPT_ANCHOR)
        line_start = text.rindex("\n", 0, at) + 1
        indent = text[line_start:at]
        line_end = text.index("\n", at)
        workflow.write_text(
            text[:line_end] + "\n" + indent + "   " + sentence + text[line_end:],
            encoding="utf-8")

        dirty = _run("check", root=root)
        assert dirty.returncode == 1, dirty.stdout + dirty.stderr
        runs = [ln for ln in dirty.stdout.splitlines() if ln.startswith(pro.RUN_LINE)]
        assert runs and all("prompt:" in ln and "brief:" in ln for ln in runs), dirty.stdout

    def test_report_prints_no_repeated_run(self):
        result = _run("report")
        assert result.returncode == 0
        assert [ln for ln in result.stdout.splitlines()
                if ln.startswith(pro.RUN_LINE)] == []


def _proof_sentence() -> str:
    """One sentence of 12 words or more from the brief's proof-card section."""
    section = _flat(_section(_brief(), PROOF_HEADING))
    for sentence in re.split(r"(?<=\.)\s+", section):
        if (len(sentence.split()) >= 12 and "`" not in sentence
                and "*" not in sentence and ":" not in sentence
                and not sentence.startswith("#")):
            return sentence
    raise AssertionError("the proof-card section has no plain 12-word sentence")


# ===========================================================================
# 2. The turn-ending rule lives in the Plan epic prompt, not the brief
# ===========================================================================
class TestTheTurnEndingRuleLeftTheBrief:
    def test_no_line_of_the_brief_states_it(self):
        lines = [ln for ln in _brief().splitlines() if NEVER_END_TURN_RE.search(ln)]
        assert lines == [], lines
        assert not NEVER_END_TURN_RE.search(_flat(_brief()))

    def test_the_brief_points_to_the_prompt_and_the_setting(self):
        section = _flat(_section(_brief(), ESCALATION_HEADING))
        sentence = next(
            (s for s in re.split(r"(?<=\.)\s+", section)
             if "(adr-planner-brief-incidents.md, DRE-5564)" in s), None)
        assert sentence, "the brief does not cite the record's DRE-5564 heading"
        for needed in ("`Plan epic`", "`.github/workflows/plan.yml`",
                       "`CLAUDE_CODE_DISABLE_BACKGROUND_TASKS`"):
            assert needed in sentence, needed

    def test_the_prompt_still_states_it(self):
        assert NEVER_END_TURN_RE.search(_flat(pro.plan_prompt(ROOT, None, pro.reader(ROOT, None))))


# ===========================================================================
# 3. The stories moved to their record
# ===========================================================================
class TestTheSecondHalfsStoriesMoved:
    def test_each_story_has_its_heading_and_the_brief_cites_it(self):
        record = _read(ADR)
        brief = _flat(_brief())
        for key, phrase in MOVED.items():
            assert re.search(rf"^## {re.escape(key)} — \S", record, re.M), key
            assert phrase in record, f"the record does not tell the {key} story"
            assert phrase not in _brief(), f"the brief still tells the {key} story"
            assert f"(adr-planner-brief-incidents.md, {key})" in brief, key

    def test_dre_6603_is_cited_in_card_quality_not_copied(self):
        standard = _read(CARD_QUALITY)
        assert f"### {DRE_6603_SECTION}" in standard
        assert DRE_6603_PHRASE in standard
        assert DRE_6603_PHRASE not in _brief()
        assert "## DRE-6603" not in _read(ADR)
        # Cited by its DRE number: the heading itself is a 12-word run the
        # check would count as a second copy.
        assert ("`standards/card-quality.md`, in the section its DRE-6603 heading "
                "opens") in _flat(_brief())

    def test_the_record_names_this_card(self):
        head = _read(ADR).split("\n## ", 1)[0]
        assert "DRE-9685" in head


# ===========================================================================
# 4. What the rewrite keeps byte for byte
# ===========================================================================
class TestWhatStaysByteForByte:
    def test_the_first_half_is_the_merge_bases(self):
        body = _brief()
        first = body[: body.index(PROOF_HEADING)]
        assert len(first) == FIRST_HALF_LEN
        assert hashlib.sha256(first.encode("utf-8")).hexdigest() == FIRST_HALF_SHA256

    def test_the_contract_headings_are_heading_lines(self):
        lines = set(_brief().split("\n"))
        for heading in CONTRACT_HEADINGS:
            assert heading in lines, heading

    def test_the_escalation_choices_paragraph_is_unchanged(self):
        body = _brief()
        start = body.index(CHOICES_START)
        paragraph = body[start: body.index(CHOICES_END, start) + len(CHOICES_END)]
        assert len(paragraph) == CHOICES_LEN
        assert hashlib.sha256(paragraph.encode("utf-8")).hexdigest() == CHOICES_SHA256

    def test_the_escalation_section_names_the_reason_file_first(self):
        section = _section(_brief(), ESCALATION_HEADING)
        assert "$RUNNER_TEMP/planner-escalation.txt" in section[: section.index(CHOICES_START)]

    def test_the_initiative_section_keeps_its_citation(self):
        assert "`Context (from the console)`" in _section(_brief(), INITIATIVE_HEADING)


# ===========================================================================
# 5. Every second-half `never` rule is held
# ===========================================================================
class TestTheSecondHalfsNeverRules:
    def _records(self) -> list[dict]:
        return json.loads(_read(NEVER_DIR / "brief-part-2.json"))

    def test_the_fixture_holds_24_unique_records(self):
        # The 24 lines from the proof-card heading to the end that said the
        # whole word `never`, in any case, at 74ee2b8.
        records = self._records()
        assert len(records) == 24
        assert len({r["rule"] for r in records}) == 24
        assert pro.never_rule_problems(ROOT) == []

    def test_the_turn_ending_record_names_the_workflow(self):
        found = [r for r in self._records()
                 if r["rule"].startswith("**Never end your turn while work you started")]
        assert len(found) == 1
        assert found[0]["now_in"] == ".github/workflows/plan.yml"
        assert "never end your turn while work you started is still running" in found[0]["phrase"]


# ===========================================================================
# 6. No sentence asks the model to think less
# ===========================================================================
def test_the_second_half_asks_no_one_to_think_less():
    assert not THINK_LESS.search(_second_half())
