"""DRE-9619 — the build prompt names the early stop, in one passage.

The census of DRE-9617 found 414 of 2,832 Opus 5.5 build runs ended their turn
with no exit, and about 285 of their last messages say the run is waiting on a
background test run and will open the pull request when it reports. Step 3 of
the build prompt already says never to end the turn while a background task is
running; that sentence was in the prompt for most of those runs. So the new
passage says more than step 3 does:

  * ending the turn ends the run;
  * a run that ends without one of the four exits — the pull request,
    `/tmp/agent-escalation.txt`, `/tmp/agent-blocker.txt`,
    `/tmp/agent-handback.txt` — is unfinished, and nothing wakes it later;
  * if the card's branch or the working tree already holds work from this run,
    the agent carries on from it and does not start over.

The last sentence is what lets the harness's continuation steps
(`claude_continue1`, `claude_continue2`) send the same prompt, held once under
the `&build_prompt` anchor.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = ROOT / ".github" / "workflows" / "agent-task.yml"

ANCHOR = "prompt: &build_prompt |"
EXITS = ("pull request", "/tmp/agent-escalation.txt", "/tmp/agent-blocker.txt",
         "/tmp/agent-handback.txt")

TURN_ENDS_RUN = re.compile(r"(?i)\bending (?:the|your) turn ends the run\b")
UNFINISHED = re.compile(r"(?i)\bwithout one of them\b[^.]{0,40}\bis unfinished\b")
NOTHING_WAKES = re.compile(
    r"(?i)\bnothing wakes it\b[^.]{0,40}\blater\b[^.]{0,20}:\s*no test run, notification, "
    r"check or review\b")
CARRY_ON = re.compile(
    r"(?i)\bif the card's branch or the working tree already holds work from this run\b"
    r"[^.]{0,20}\bcarry on from\b[^.]{0,40}\bdo not start over\b")


def anchored_block() -> str:
    """The raw block under `prompt: &build_prompt |`, up to the first line
    indented less than its body."""
    raw = WORKFLOW.read_text(encoding="utf-8")
    # The anchor as a YAML line, not the comment above the step that quotes it.
    found = list(re.finditer(rf"(?m)^ +{re.escape(ANCHOR)}$", raw))
    assert len(found) == 1, f"expected one {ANCHOR!r} line in {WORKFLOW.name}"
    lines = raw[found[0].start():].splitlines()[1:]
    body = []
    for line in lines:
        if line.strip() and not line.startswith(" " * 12):
            break
        body.append(line)
    return "\n".join(body)


def passages(block: str) -> list[str]:
    """The block's paragraphs, each with its hard wraps collapsed."""
    return [re.sub(r"\s+", " ", p).strip() for p in re.split(r"\n\s*\n", block) if p.strip()]


def the_passage(block: str) -> list[str]:
    return [p for p in passages(block) if TURN_ENDS_RUN.search(p)]


class TheEarlyStopPassage(unittest.TestCase):
    def setUp(self):
        self.block = anchored_block()

    def test_one_passage_says_ending_the_turn_ends_the_run(self):
        self.assertEqual(len(the_passage(self.block)), 1, the_passage(self.block))

    def test_the_passage_names_all_four_exits(self):
        (passage,) = the_passage(self.block)
        for exit_ in EXITS:
            with self.subTest(exit=exit_):
                self.assertIn(exit_, passage)

    def test_it_says_a_run_without_an_exit_is_unfinished(self):
        (passage,) = the_passage(self.block)
        self.assertRegex(passage, UNFINISHED)

    def test_it_says_nothing_wakes_the_run_later(self):
        (passage,) = the_passage(self.block)
        self.assertRegex(passage, NOTHING_WAKES)

    def test_it_says_to_carry_on_from_work_already_there(self):
        (passage,) = the_passage(self.block)
        self.assertRegex(passage, CARRY_ON)

    def test_it_says_more_than_step_3(self):
        """Step 3's sentence was in the prompt for most of the 414 runs: the
        passage is its own paragraph, not a rewording inside step 3."""
        (passage,) = the_passage(self.block)
        self.assertNotIn("Run the local checks", passage)
        self.assertNotIn("Never end your turn while a background task", passage)

    def test_the_passage_reaches_the_model_as_the_resolved_prompt(self):
        """YAML resolves the anchor; the first agent step's prompt carries the
        same words the raw block does."""
        steps = yaml.safe_load(WORKFLOW.read_text())["jobs"]["execute"]["steps"]
        prompt = next(s for s in steps if s.get("id") == "claude")["with"]["prompt"]
        self.assertEqual(len(the_passage(prompt)), 1)

    def test_a_block_without_the_passage_is_caught(self):
        """Non-vacuous: drop the passage's paragraph and the finder sees none."""
        (passage,) = the_passage(self.block)
        kept = [p for p in passages(self.block) if p != passage]
        self.assertEqual(the_passage("\n\n".join(kept)), [])


if __name__ == "__main__":
    unittest.main()
