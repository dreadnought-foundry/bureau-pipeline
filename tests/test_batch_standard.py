"""A pre-launch project builds one pull request per batch (DRE-10830, epic DRE-10828).

The CEO, 2026-12-14, under `group-prs`: "I don't think we need to be as
granular as one code, one card = one PR. Definitely not in the pre-launch
phase." He then agreed to "group and freeze". This card writes both rules into
the standards once, and reaches the roles that plan, build and review by
putting them where those roles already read:

- `standards/card-quality.md` carries the one full statement of the rule.
  The planner and the three build roles read it.
- `standards/engineering.md` carries the short form, the definition of a
  first-version flow and the fix agent's rule. The critic and the fix agent
  read that standard and not card-quality.md (`assemble_context.ROLE_STANDARDS`).
- The three build briefs carry a section right after their hand-back rule,
  because that rule's words describe a batch exactly.
- The critic brief carries the verdict's two finding headings, which
  `scripts/review_follow_up.py` (DRE-10842) reads.

Every assertion reads the shipped text, so a section removed or a contract
sentence reworded goes red here, and not in a sibling card's reader.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CARD_QUALITY = ROOT / "standards" / "card-quality.md"
ENGINEERING = ROOT / "standards" / "engineering.md"
BRIEFS = ROOT / "briefs"
SCRIPT = ROOT / "scripts" / "assemble_context.py"

sys.path.insert(0, str(ROOT / "scripts"))
import planning_classify  # noqa: E402
import pr_size_strategy  # noqa: E402

CQ_HEADING = "## A pre-launch project builds in batches (DRE-10828)"
# The section follows the size tells, not `## Body` directly:
# `tests/test_card_too_big_tells.py` pins `## Body`'s one-PR rule and its
# tells as neighbors, with no section between them (DRE-2893).
CQ_AFTER = "## When a card is too big for one run"
CQ_BEFORE = "## An acceptance criterion the card cannot satisfy before merge"
CQ_BODY = "## Body"

ENG_HEADING = "## A pre-launch project: one pull request per batch (DRE-10828)"
ENG_AFTER = "## Build discipline"

BRIEF_HEADING = "### A pre-launch batch is one card, not an epic you found (DRE-10828)"
HAND_BACK = "### The hand-back rule — you opened a one-off and found an epic"
RECORD = "### Record that you acted, machine-readably"
BUILD_BRIEFS = ("engineer.md", "devops.md", "frontend.md")

CRITIC_HEADING = "## A pre-launch pull request (DRE-10828)"
PLANNER_HEADING = "## A pre-launch project is planned in batches (DRE-10828)"

NEEDED = "### Needed for the first version"
POLISH = "### Polish"

# The contract sentences, word for word.
SIZE_SENTENCE = (
    "The size limit binds only a batch: a card holding one ruling and no "
    "Batch closes: line is built and reviewed as it is today, whatever its size."
)
LIMIT_SENTENCE = (
    "A batch stays within the critic's refusal line: at most "
    "`pr_size_strategy.OVERSIZED_FILES` files and "
    "`pr_size_strategy.OVERSIZED_LINES` changed lines"
)
SPLIT_SENTENCE = (
    "When the critic's review of a batch names files it did not review, that "
    "batch is split and reviewed again."
)
MERGED_SENTENCE = (
    "Once the batch has merged, the review follow-up writer, "
    "scripts/review_follow_up.py, files that finding on one card, and the "
    "engineer who builds the card reads each file it names against the criteria "
    "of the cards the batch closed."
)
OPEN_SENTENCE = (
    "While the pull request is open, the fix run cannot split it, because it "
    "opens no pull request, so it asks the operator to, through its blocker file."
)
LIMIT_OF_THE_PROMISE = (
    "Nothing holds the batch's cards open meanwhile: until the unread files are "
    "read, a card the batch closed can read Done with its work unreviewed."
)
# Both branches, word for word in every role's short form.
BOTH_BRANCHES = (
    "the batch is split and reviewed again, or, once it has merged, those files "
    "get a review of their own"
)
INTAKE_SENTENCE = "Absorb only cards still in Intake."
REPO_SENTENCE = "Absorb only a card that carries the batch card's repo: label."
FLOW_SENTENCE = (
    "A first-version flow is what the cards filed for the project's first "
    "version ask for, read from their acceptance criteria."
)
FIX_SENTENCE = (
    "A fix run on a prelaunch pull request builds only the findings under "
    "### Needed for the first version."
)
CRITERION_SENTENCE = (
    "An acceptance criterion of the branch's card, or of a card the Batch "
    "closes: line names, that the pull request does not meet always goes under "
    "### Needed for the first version."
)
APPROVE_SENTENCE = (
    "In a prelaunch repo an APPROVE whose findings sit under ### Polish still "
    "carries the ## For the fixing agent section, with ### Polish under it."
)

# What `planning_classify` reads from card-quality.md on main before this card.
# The new section sits right after the too-big section, so a heading that
# matched `_TOO_BIG_HEADING` or `_SEAM_HEADING` would silently replace
# these with nothing.
SIZE_TELLS = {
    1: "Contracts between the pieces.",
    2: "Two languages or two tiers.",
    3: "A criterion counting something never enumerated.",
    4: "An unbounded quantifier",
    5: "Specific is not small.",
    6: "Cut on FILE FOOTPRINT, not only on concern.",
}
SEAM_TELLS = {
    1: "A clean-days or clean-releases criterion.",
    2: "An operator card in the middle of the chain.",
    3: 'A second surface or repo that joins "after the first is proven".',
    4: "More than about eight build cards under one parent.",
}


def _words(text: str) -> str:
    """Whitespace collapsed, so a sentence wrapped across lines still reads
    word for word."""
    return re.sub(r"\s+", " ", text)


def _flat(text: str) -> str:
    """Whitespace collapsed and inline markdown dropped, for names and phrases
    that may be set in code or bold."""
    return _words(text.replace("`", "").replace("**", ""))


def _lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines()


def _index(lines: list[str], heading: str) -> int:
    for i, line in enumerate(lines):
        if line.rstrip() == heading or line.startswith(heading + " "):
            return i
    raise AssertionError(f"no heading {heading!r}")


def _section(path: Path, heading: str) -> str:
    """From `heading` to the next heading of the same or a higher level."""
    lines = _lines(path)
    start = _index(lines, heading)
    level = len(heading) - len(heading.lstrip("#"))
    stop = re.compile(r"^#{1,%d} " % level)
    end = len(lines)
    for j in range(start + 1, len(lines)):
        if stop.match(lines[j]):
            end = j
            break
    return "\n".join(lines[start:end])


def _next_heading(path: Path, heading: str) -> str:
    lines = _lines(path)
    start = _index(lines, heading)
    level = len(heading) - len(heading.lstrip("#"))
    stop = re.compile(r"^#{1,%d} " % level)
    for line in lines[start + 1:]:
        if stop.match(line):
            return line
    raise AssertionError(f"nothing follows {heading!r}")


def _assemble(role: str) -> str:
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "assemble", role, "--root", str(ROOT)],
        capture_output=True, text=True, timeout=60, check=False,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


# ---------------------------------------------------------------------------
# Who reads the rule
# ---------------------------------------------------------------------------

class TestEveryRoleReadsTheRule:
    def test_every_planning_building_and_reviewing_role_reads_both_sections(self):
        for role in ("planner", "engineer", "devops", "frontend", "critic", "fix"):
            text = _assemble(role)
            assert ENG_HEADING in text, f"{role} does not read {ENG_HEADING!r}"
            if role in ("planner", "engineer", "devops", "frontend"):
                assert CQ_HEADING in text, f"{role} does not read {CQ_HEADING!r}"

    def test_fix_prints_its_sentence(self):
        assert FIX_SENTENCE in _words(_assemble("fix"))

    def test_critic_and_fix_print_the_first_version_flow(self):
        for role in ("critic", "fix"):
            assert FLOW_SENTENCE in _words(_assemble(role)), role


# ---------------------------------------------------------------------------
# standards/card-quality.md
# ---------------------------------------------------------------------------

class TestCardQualitySection:
    def test_sits_after_the_size_section_and_before_dre_3075(self):
        lines = _lines(CARD_QUALITY)
        body = _index(lines, CQ_BODY)
        size = _index(lines, CQ_AFTER)
        here = _index(lines, CQ_HEADING)
        after = _index(lines, CQ_BEFORE)
        assert body < size < here < after
        assert _next_heading(CARD_QUALITY, CQ_AFTER) == CQ_HEADING
        assert _next_heading(CARD_QUALITY, CQ_HEADING).startswith(CQ_BEFORE)

    def test_names_the_size_section_without_a_position(self):
        words = _words(_section(CARD_QUALITY, CQ_HEADING))
        assert "the section after this one" not in words
        assert "The size tells in `## When a card is too big for one run` still apply" in words

    def test_names_the_batch_and_its_parts(self):
        section = _section(CARD_QUALITY, CQ_HEADING)
        flat = _flat(section)
        for name in (
            "OVERSIZED_FILES", "OVERSIZED_LINES", "pr_size_strategy",
            "Batch closes:", "scripts/batch_cards.py",
            "scripts/review_follow_up.py", "scripts/polish_list.py",
            "polish-list", "one pull request per lane per batch",
            "repo:", "agent:", "standards/release-stage.md",
        ):
            assert name in flat, name

    def test_carries_the_three_sentences_word_for_word(self):
        words = _words(_section(CARD_QUALITY, CQ_HEADING))
        for sentence in (INTAKE_SENTENCE, REPO_SENTENCE, SIZE_SENTENCE):
            assert sentence in words, sentence

    def test_work_over_the_line_is_two_batches(self):
        flat = _flat(_section(CARD_QUALITY, CQ_HEADING))
        assert re.search(r"\blarge\b", flat)
        assert "work that would go over the refusal line is two batches" in flat

    def test_carries_no_subheading(self):
        for line in _section(CARD_QUALITY, CQ_HEADING).splitlines():
            assert not line.startswith("### "), (
                f"the batch section opens a subheading, and its reader "
                f"(DRE-10832) stops at the first one: {line!r}"
            )

    def test_heading_does_not_read_as_a_size_or_seam_section(self):
        assert "too big" not in CQ_HEADING.lower()
        assert "observation-gated seam" not in CQ_HEADING.lower()
        heading = next(
            line for line in _lines(CARD_QUALITY) if line.startswith(CQ_HEADING))
        assert not planning_classify._TOO_BIG_HEADING.match(heading)
        assert not planning_classify._SEAM_HEADING.match(heading)

    def test_classifier_tells_are_unchanged(self):
        assert planning_classify.size_tells() == SIZE_TELLS
        assert planning_classify.seam_tells() == SEAM_TELLS


# ---------------------------------------------------------------------------
# The size of a batch (DRE-12472)
# ---------------------------------------------------------------------------

class TestBatchSize:
    """The CEO, 2026-12-22 4:26 PM PT, under `group-size`: a batch may go up to
    200 files and 20,000 lines, and one the reviewer couldn't finish is split.

    No script measures a batch before it is built. The planner's classifier is
    handed the standard's batch section word for word (`batch_block`), so the
    limit that text names is the limit the planner applies."""

    def _places(self) -> dict[str, str]:
        places = {
            "card-quality.md": _section(CARD_QUALITY, CQ_HEADING),
            "engineering.md": _section(ENGINEERING, ENG_HEADING),
            "the classifier's batch rule": planning_classify.batch_block(),
        }
        for name in BUILD_BRIEFS:
            places[name] = _section(BRIEFS / name, BRIEF_HEADING)
        places["planner.md"] = _section(BRIEFS / "planner.md", PLANNER_HEADING)
        places["critic.md"] = _section(BRIEFS / "critic.md", CRITIC_HEADING)
        return {name: _flat(text) for name, text in places.items()}

    def test_no_place_limits_a_batch_to_the_one_pass_line(self):
        for name, flat in self._places().items():
            for old in ("LARGE_FILES", "LARGE_LINES", "10 files", "1,500",
                        "within the critic's one-pass"):
                assert old not in flat, f"{name}: {old}"

    def test_every_place_names_the_refusal_line(self):
        for name, flat in self._places().items():
            assert "refusal line" in flat, name

    def test_the_planner_is_handed_the_limit(self):
        for text in (_section(CARD_QUALITY, CQ_HEADING), planning_classify.batch_block()):
            assert LIMIT_SENTENCE in _words(text)
            assert (f"{pr_size_strategy.OVERSIZED_FILES:,} files and "
                    f"{pr_size_strategy.OVERSIZED_LINES:,} changed lines") in _words(text)

    def test_the_line_is_the_one_the_critic_refuses_at(self):
        """Each side of it: at the line the critic reviews from the file list,
        past it on either count the critic refuses the pull request."""
        files, lines = pr_size_strategy.OVERSIZED_FILES, pr_size_strategy.OVERSIZED_LINES

        def strategy(review_files: int, review_lines: int) -> str:
            return pr_size_strategy.choose(
                {"review_files": review_files, "review_lines": review_lines})

        between = (pr_size_strategy.LARGE_FILES + 1, pr_size_strategy.LARGE_LINES + 1)
        assert strategy(*between) == "large"
        assert strategy(files, lines) == "large"
        assert strategy(files + 1, lines) == "oversized"
        assert strategy(files, lines + 1) == "oversized"

    def test_the_planner_fills_a_batch_up_to_the_line(self):
        flat = _flat(_section(BRIEFS / "planner.md", PLANNER_HEADING))
        assert "one card per lane per batch, not one card per ruling" in flat
        assert ("Put a lane's related rulings on one card until the next would take "
                "its pull request past the critic's refusal line") in flat
        assert ("This is a ceiling, not a target: group only related rulings, and "
                "stop sooner when the work is done.") in flat

    def test_a_card_that_is_no_batch_is_refused_only_at_the_critics_line(self):
        flat = _flat(_section(CARD_QUALITY, CQ_HEADING))
        assert ("Such a card is never handed back for its size by this rule. The "
                "critic still refuses any pull request past its refusal line.") in flat
        assert "line below" not in flat

    def test_the_critic_files_unread_files_as_a_needed_finding(self):
        """`review_follow_up.py` files a merged pull request's findings only on
        REQUEST_CHANGES, so an APPROVE naming unread files would reach nobody."""
        words = _flat(_section(BRIEFS / "critic.md", CRITIC_HEADING))
        assert ("List them as one finding under ### Needed for the first version, "
                "never under ### Polish, so the verdict is REQUEST_CHANGES") in words
        assert "An APPROVE with unread files" not in words
        assert ("the files of a batch the critic did not review"
                in _flat(_section(ENGINEERING, ENG_HEADING)))

    def test_an_unfinished_review_splits_the_batch(self):
        flat = _flat(_section(CARD_QUALITY, CQ_HEADING))
        for sentence in (SPLIT_SENTENCE, OPEN_SENTENCE, MERGED_SENTENCE,
                         LIMIT_OF_THE_PROMISE):
            assert sentence in flat, sentence
        assert "Yes, the bigger size, and split any push the reviewer couldn't finish" in flat

    def test_every_role_reads_both_branches(self):
        for name in ("engineering.md", "critic.md", *BUILD_BRIEFS):
            flat = self._places()[name]
            assert "names files it did not review" in flat, name
            assert BOTH_BRANCHES in flat, name

    def test_no_place_hands_the_job_to_a_role_nobody_holds(self):
        for name, flat in self._places().items():
            for phrase in ("Whoever coordinates", "Whoever holds the pull request",
                           "no file of a batch is left unread"):
                assert phrase not in flat, f"{name}: {phrase}"

    def test_the_fix_run_hands_the_split_to_the_operator(self):
        assert ("A finding that names unread files is not one a fix run can build: "
                "it fixes the other findings, and when that one is all that is left "
                "it asks the operator, in its blocker file, to split the batch."
                ) in _flat(_section(ENGINEERING, ENG_HEADING))

    def test_the_rule_is_for_a_prelaunch_repo_only(self):
        flat = _flat(_section(CARD_QUALITY, CQ_HEADING))
        assert ("A repo marked live, or with no mark, reads every other section "
                "of this standard exactly as before.") in flat


# ---------------------------------------------------------------------------
# standards/engineering.md
# ---------------------------------------------------------------------------

class TestEngineeringSection:
    def test_sits_right_after_build_discipline(self):
        assert _next_heading(ENGINEERING, ENG_AFTER) == ENG_HEADING

    def test_defines_the_flow_and_the_fix_rule(self):
        words = _words(_section(ENGINEERING, ENG_HEADING))
        assert FLOW_SENTENCE in words
        assert FIX_SENTENCE in words

    def test_names_both_headings_and_the_unclear_rule(self):
        flat = _flat(_section(ENGINEERING, ENG_HEADING))
        assert NEEDED in flat
        assert POLISH in flat
        assert "When it is unclear, it is needed." in flat
        assert CQ_HEADING.lstrip("# ") in flat


# ---------------------------------------------------------------------------
# The three build briefs
# ---------------------------------------------------------------------------

class TestBuildBriefs:
    def test_batch_section_sits_between_hand_back_and_record(self):
        for name in BUILD_BRIEFS:
            path = BRIEFS / name
            lines = _lines(path)
            assert _index(lines, HAND_BACK) < _index(lines, BRIEF_HEADING) < _index(lines, RECORD), name
            assert _next_heading(path, HAND_BACK) == BRIEF_HEADING, name
            assert _next_heading(path, BRIEF_HEADING) == RECORD, name

    def test_batch_section_names_the_rule(self):
        for name in BUILD_BRIEFS:
            flat = _flat(_section(BRIEFS / name, BRIEF_HEADING))
            for word in ("prelaunch", "Batch closes:", "one ruling",
                         "batch_cards.py check --body-file",
                         ".github/bureau/release.json"):
                assert word in flat, f"{name}: {word}"
            assert "never handed back for its size" in flat, name


# ---------------------------------------------------------------------------
# The critic brief
# ---------------------------------------------------------------------------

class TestCriticBrief:
    def test_names_the_headings_and_the_line(self):
        flat = _flat(_section(BRIEFS / "critic.md", CRITIC_HEADING))
        for word in ("prelaunch", "Batch closes:", NEEDED, POLISH,
                     "DRE-<n>:", "REQUEST_CHANGES"):
            assert word in flat, word
        assert re.search(
            r"A verdict whose every finding sits under ### Polish is APPROVE", flat)

    def test_carries_the_two_sentences_word_for_word(self):
        words = _words(_section(BRIEFS / "critic.md", CRITIC_HEADING))
        assert CRITERION_SENTENCE in words
        assert APPROVE_SENTENCE in words

    def test_no_line_of_the_section_opens_an_accidental_heading(self):
        # The section quotes `## For the fixing agent` and `### Polish` in
        # prose. Wrapped onto the start of a line, either would end it.
        section = _section(BRIEFS / "critic.md", CRITIC_HEADING)
        for line in section.splitlines()[1:]:
            assert not line.startswith("#"), line
