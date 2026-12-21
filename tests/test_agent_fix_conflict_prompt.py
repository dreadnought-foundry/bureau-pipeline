"""The fix agent's step 2b follows the declared merge plan (DRE-10640).

THE FAULT (DeltaSolv PR #193 and PR #194, 2026-12-13). Step 2b of the `Fix`
prompt in `.github/workflows/agent-fix.yml` told the agent to check for a
conflict with the base and merge it by hand, and its whole-side resolutions
dropped drawings. DRE-10608 put `Merge the base by the repo's declaration` in
front of the agent: it merges by `.github/bureau/conflict-paths.json` and,
when it leaves work for the agent, writes `.bureau-pipeline/conflict-plan.md`.
Nothing in step 2b said to read it.

FIX UNDER TEST. Two rules in step 2b, ahead of its merge instruction, and
nothing else in the workflow:

  1. The plan rule. When `.bureau-pipeline/conflict-plan.md` exists, follow
     it, do not run `git merge` again, never resolve a file it names by
     taking one whole side, and run `conflict_paths.py rebuild` before
     committing when files remain, with the Bash tool's `timeout` set to
     `600000`.
  2. Fix mode in a declared repo. When the pull request is DIRTY and
     `git cat-file -e origin/<base_ref>:.github/bureau/conflict-paths.json`
     succeeds, do not merge the base in this round: push the critic's fixes
     alone, and the next dispatch is a conflict round that merges by the
     declaration.

A repo with no declaration is told what it was told before: step 2b is
compared with today's copy, kept below as a fixture.

Run: python3 -m pytest tests/test_agent_fix_conflict_prompt.py -v
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import conflict_paths  # noqa: E402

WF_REL = ".github/workflows/agent-fix.yml"
AGENT_FIX = ROOT / WF_REL
CARD = "DRE-10640"

BASE = "${{ steps.pr.outputs.base_ref }}"
PLAN = ".bureau-pipeline/conflict-plan.md"
DECLARATION = ".github/bureau/conflict-paths.json"
CAT_FILE = f"git cat-file -e origin/{BASE}:{DECLARATION}"
REBUILD = f"python3 .bureau-pipeline/scripts/conflict_paths.py rebuild --base origin/{BASE}"
MERGE_INSTRUCTION = f"git merge origin/{BASE}"

#: Step 2b of the `Fix` prompt as it stood on `main` before this card
#: (056af10e), whitespace collapsed. A fixture: the words a repo with no
#: declaration is told, and must go on being told.
TODAY_2B = (
    "2b. Check for a merge conflict with the pull request's own base "
    "branch, ${{ steps.pr.outputs.base_ref }} (gh pr view ${{ "
    "steps.pr.outputs.number }} --json mergeStateStatus). If DIRTY: git "
    "fetch origin && git merge origin/${{ steps.pr.outputs.base_ref }}, "
    "never the default branch unless it IS the base: a stacked pull "
    "request's base is another agent branch, and merging the default branch "
    "into it puts the default branch's own work into this pull request's "
    "diff (DRE-8503). Resolve conflicts preserving BOTH sides' intent (if "
    "the conflict is an alembic migration number, renumber THIS branch's "
    "migration to the base's head + 1 and chain down_revision accordingly), "
    "and include the resolution in your commit. A generated lockfile in "
    "conflict (package-lock.json, yarn.lock, pnpm-lock.yaml, poetry.lock, "
    "Cargo.lock) must never be resolved hunk-by-hunk: take the base "
    "branch's copy (git checkout origin/${{ steps.pr.outputs.base_ref }} -- "
    "<lockfile>) and regenerate it from this branch's manifest with the "
    "package manager (e.g. npm install) so it matches both. If you end "
    "without a push — the merge would not go green, or you judged it unsafe "
    "— then before you end, write one short paragraph to ${{ "
    "steps.handoff.outputs.reason }}: what conflicted, what you tried, and "
    "why you did not push. The pull request's escalation quotes it verbatim "
    "(DRE-4849); without it a person redoes your diagnosis from scratch."
)

#: Where the new sentences go: after the mergeStateStatus check, ahead of
#: the merge instruction.
SEAM = "--json mergeStateStatus). "
TODAY_HEAD = TODAY_2B[:TODAY_2B.index(SEAM) + len(SEAM)]
TODAY_TAIL = TODAY_2B[len(TODAY_HEAD):]

#: Today's lockfile sentence, word for word.
LOCKFILE_SENTENCE = (
    "A generated lockfile in conflict (package-lock.json, yarn.lock, "
    "pnpm-lock.yaml, poetry.lock, Cargo.lock) must never be resolved "
    "hunk-by-hunk: take the base branch's copy (git checkout "
    "origin/${{ steps.pr.outputs.base_ref }} -- <lockfile>) and regenerate "
    "it from this branch's manifest with the package manager (e.g. npm "
    "install) so it matches both."
)

PLAN_OPENS = f"If {PLAN} exists"
FIX_MODE_OPENS = "If the pull request is DIRTY"

#: The plan rule's never-take-a-side prohibition and the lockfile sentence
#: after it must not contradict each other: `conflict_paths.partial_report()`
#: lists every unmerged path the plan leaves, so an undeclared lockfile can
#: be one the plan names. The prohibition excepts it, in both copies of the
#: rule (this prompt and `scripts/resolve_fix_pr.sh`'s conflict mode).
NEVER = "never resolve a file it names by taking one whole side"
LOCKFILE_EXCEPTION = "except a generated lockfile, which is resolved as below"
RESOLVE_FIX_PR = ROOT / "scripts" / "resolve_fix_pr.sh"


def never_clause(text: str) -> str:
    """The prohibition, from its opening words to its closing parenthesis."""
    tail = text[text.index(NEVER):]
    return tail[:tail.index(")") + 1]


def _steps(doc: dict) -> list[dict]:
    return doc["jobs"]["fix"]["steps"]


def _fix_step(doc: dict) -> dict:
    for step in _steps(doc):
        if step.get("name") == "Fix":
            return step
    raise AssertionError("agent-fix.yml has no step named 'Fix'")


def _workflow() -> dict:
    return yaml.safe_load(AGENT_FIX.read_text(encoding="utf-8"))


def step_2b(doc: dict | None = None) -> str:
    """Step 2b of the `Fix` prompt, whitespace collapsed."""
    prompt = _fix_step(doc or _workflow())["with"]["prompt"]
    start = prompt.index("2b. Check for a merge conflict")
    end = prompt.index("\n3. ", start)
    return " ".join(prompt[start:end].split())


def added_sentences() -> str:
    """What step 2b says beyond today's copy, or fails if anything of today's
    copy changed around it."""
    step = step_2b()
    assert step.startswith(TODAY_HEAD), "step 2b's opening is not today's"
    assert step.endswith(TODAY_TAIL), "step 2b from its merge instruction on is not today's"
    return step[len(TODAY_HEAD):len(step) - len(TODAY_TAIL)].strip()


def plan_rule() -> str:
    added = added_sentences()
    start = added.find(PLAN_OPENS)
    assert start != -1, f"step 2b has no rule opening {PLAN_OPENS!r}"
    end = added.find(FIX_MODE_OPENS, start)
    return added[start:end if end != -1 else len(added)].strip()


def fix_mode_rule() -> str:
    added = added_sentences()
    start = added.find(FIX_MODE_OPENS)
    assert start != -1, f"step 2b has no rule opening {FIX_MODE_OPENS!r}"
    end = added.find(PLAN_OPENS, start)
    return added[start:end if end != -1 else len(added)].strip()


# --------------------------------------------------------------------------
# AC1 — the plan rule
# --------------------------------------------------------------------------
class ThePlanRuleTest(unittest.TestCase):

    def test_it_follows_the_plan_and_does_not_merge_again(self):
        rule = plan_rule()
        self.assertIn("follow that file", rule)
        self.assertIn("do NOT run git merge again", rule)
        self.assertIn("do NOT run git merge --abort", rule)

    def test_it_never_takes_one_whole_side_of_a_file_the_plan_names(self):
        rule = plan_rule()
        never = "never resolve a file it names by taking one whole side"
        self.assertIn(never, rule)
        tail = rule[rule.index(never):]
        clause = tail[:tail.index(")") + 1]
        for way in ("git checkout --ours", "--theirs", "the base's copy"):
            self.assertIn(way, clause)

    def test_a_lockfile_the_plan_names_is_left_to_the_lockfile_sentence(self):
        clause = never_clause(plan_rule())
        self.assertIn(LOCKFILE_EXCEPTION, clause)
        self.assertLess(step_2b().index(LOCKFILE_EXCEPTION),
                        step_2b().index(LOCKFILE_SENTENCE))

    def test_the_prohibition_is_word_for_word_the_conflict_modes(self):
        conflict_mode = RESOLVE_FIX_PR.read_text(encoding="utf-8")
        self.assertEqual(never_clause(plan_rule()), never_clause(conflict_mode))

    def test_step_2b_never_tells_the_agent_to_take_a_side(self):
        step = step_2b()
        # The only mention of either side is inside the prohibition.
        self.assertEqual(step.count("--ours"), 1)
        self.assertEqual(step.count("--theirs"), 1)
        for taking in ("take theirs", "take ours", "keep theirs", "keep ours",
                       "take the base's copy of a file it names"):
            self.assertNotIn(taking, step.lower())

    def test_it_runs_the_rebuild_before_committing_when_files_remain(self):
        rule = plan_rule()
        self.assertIn("files remain", rule)
        self.assertIn(REBUILD, rule)
        rebuild_at = rule.index(REBUILD)
        self.assertIn("before committing", rule[rebuild_at:])

    def test_it_sets_the_bash_tools_timeout_to_600000(self):
        rule = plan_rule()
        self.assertRegex(rule, r"Bash tool's timeout set to 600000\b")
        self.assertEqual(conflict_paths.AGENT_COMMAND_CEILING_SECONDS * 1000, 600000)

    def test_it_names_the_rebuilds_own_limit(self):
        limit = re.search(r"(\d+)-second limit", plan_rule())
        self.assertIsNotNone(limit, "the rule names the rebuild's own limit")
        self.assertEqual(int(limit.group(1)), conflict_paths.REBUILD_LIMIT_SECONDS)

    def test_it_comes_before_the_merge_instruction(self):
        step = step_2b()
        self.assertLess(step.index(PLAN_OPENS), step.index(MERGE_INSTRUCTION))


# --------------------------------------------------------------------------
# AC2 — the rebuild fits the agent's command
# --------------------------------------------------------------------------
class TheRebuildFitsTheCommandTest(unittest.TestCase):
    CEILING_MS = 600000

    def setUp(self):
        self.env = _fix_step(_workflow()).get("env") or {}

    def test_the_rebuild_limit_is_below_the_ceiling(self):
        self.assertLess(conflict_paths.REBUILD_LIMIT_SECONDS, 600)

    def test_no_bash_timeout_is_set_below_the_ceiling(self):
        # A regression guard: today the `Fix` step's env sets neither
        # variable, so this asserts nothing until someone adds one.
        for name in ("BASH_MAX_TIMEOUT_MS", "BASH_DEFAULT_TIMEOUT_MS"):
            if name in self.env:
                self.assertGreaterEqual(int(str(self.env[name])), self.CEILING_MS, name)

    def test_background_tasks_stay_off(self):
        self.assertEqual(str(self.env.get("CLAUDE_CODE_DISABLE_BACKGROUND_TASKS")), "1")


# --------------------------------------------------------------------------
# AC3 — fix mode on a conflicted pull request in a declared repo
# --------------------------------------------------------------------------
class TheFixModeRuleTest(unittest.TestCase):

    def test_it_is_conditioned_on_dirty_and_the_base_declaring(self):
        rule = fix_mode_rule()
        self.assertTrue(rule.startswith(FIX_MODE_OPENS), rule[:80])
        self.assertIn(CAT_FILE, rule)
        self.assertIn("succeeds", rule)
        # The conjunct that keeps this rule from contradicting the plan rule:
        # on a plan, the agent follows the plan, never this rule.
        self.assertIn(f"there is no {PLAN}", rule)
        self.assertIn("after git fetch origin", rule)

    def test_it_does_not_merge_and_pushes_the_fixes_alone(self):
        rule = fix_mode_rule()
        self.assertIn("do NOT merge the base in this round", rule)
        self.assertIn("critic's findings", rule)
        self.assertIn("push them alone", rule)
        self.assertNotIn("git merge origin/", rule)

    def test_it_says_the_next_round_merges_by_the_declaration(self):
        rule = fix_mode_rule()
        self.assertIn("conflict mode", rule)
        self.assertIn("merges by the declaration", rule)

    def test_it_comes_before_the_merge_instruction(self):
        step = step_2b()
        self.assertLess(step.index(CAT_FILE), step.index(MERGE_INSTRUCTION))
        self.assertEqual(step.index(MERGE_INSTRUCTION),
                         step.index(MERGE_INSTRUCTION, len(TODAY_HEAD)))


# --------------------------------------------------------------------------
# AC4 — a repo with no declaration is told what it is told today
# --------------------------------------------------------------------------
class AnUndeclaredRepoIsToldTodaysWordsTest(unittest.TestCase):

    def test_step_2b_is_todays_plus_the_two_declared_rules(self):
        added = added_sentences()
        # Everything added is one of the two rules, each opening with its
        # condition on the plan file or the base's declaration.
        self.assertTrue(added.startswith(PLAN_OPENS), added[:80])
        self.assertEqual(" ".join([plan_rule(), fix_mode_rule()]), added)
        self.assertTrue(plan_rule().startswith(PLAN_OPENS))
        self.assertTrue(fix_mode_rule().startswith(FIX_MODE_OPENS))
        self.assertIn(DECLARATION, fix_mode_rule())

    def test_the_lockfile_sentence_is_unchanged(self):
        self.assertIn(LOCKFILE_SENTENCE, step_2b())
        # The one new mention is the plan rule's exception, which defers to
        # this sentence.
        self.assertEqual(plan_rule().count("lockfile"), 1)
        self.assertEqual(step_2b().count("lockfile"),
                         TODAY_2B.count("lockfile") + 1)


# --------------------------------------------------------------------------
# AC5 — the diff to agent-fix.yml is inside the Fix step's prompt
# --------------------------------------------------------------------------
def _git(*args: str) -> str | None:
    proc = subprocess.run(["git", "-C", str(ROOT), *args],
                          capture_output=True, text=True)
    return proc.stdout if proc.returncode == 0 else None


def _skeleton(text: str) -> tuple[list[tuple], dict]:
    """The steps' (name, id, if) and the whole workflow with the `Fix`
    prompt blanked."""
    doc = yaml.safe_load(text)
    shape = [(s.get("name"), s.get("id"), s.get("if")) for s in _steps(doc)]
    _fix_step(doc)["with"]["prompt"] = "<prompt>"
    return shape, doc


def _card_pairs() -> list[tuple[str, str, str]]:
    """(label, before, after) for every change this card made to the
    workflow: each of its commits against its parent, and the working tree
    against HEAD when it differs."""
    pairs = []
    log = _git("log", "--no-merges", "--format=%H %s", "--", WF_REL)
    if log is None:
        return pairs
    for line in log.splitlines():
        sha, _, subject = line.partition(" ")
        if f"({CARD})" not in subject:
            continue
        before, after = _git("show", f"{sha}^:{WF_REL}"), _git("show", f"{sha}:{WF_REL}")
        if before is not None and after is not None:
            pairs.append((sha[:8], before, after))
    head = _git("show", f"HEAD:{WF_REL}")
    now = AGENT_FIX.read_text(encoding="utf-8")
    if head is not None and head != now:
        pairs.append(("working tree", head, now))
    return pairs


class TheDiffIsInsideTheFixPromptTest(unittest.TestCase):

    def test_names_ids_and_conditions_are_the_bases(self):
        pairs = _card_pairs()
        if not pairs:
            if os.environ.get("BUREAU_REQUIRE_GIT_HISTORY") and PLAN in step_2b():
                self.fail(f"no {CARD} change to {WF_REL} found in git history")
            self.skipTest(f"no {CARD} change to {WF_REL} in this checkout's history")
        for label, before, after in pairs:
            with self.subTest(change=label):
                old_shape, old_doc = _skeleton(before)
                new_shape, new_doc = _skeleton(after)
                self.assertEqual(new_shape, old_shape)
                self.assertEqual(new_doc, old_doc,
                                 "the change reaches past the Fix step's prompt")


if __name__ == "__main__":
    unittest.main()
