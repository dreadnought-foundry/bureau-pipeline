"""A planner never ends its run on background helpers, and a planner that
ends with no cards is quoted in its own words (DRE-5564).

THE INCIDENT (2026-10-01, 7:19–7:24 pm PT). Portico run 36955032837 planned
epic DRE-5490 on claude-fable-5-1: 14 turns, $5.17, `is_error: false`. It
started three exploration agents in the background and then ended its turn:

    "The exploration agents are still running. I'll wait for their reports
     before cutting cards, since the footprint of each card depends on what
     the real files are."

    "…Everything I need next depends on the three exploration reports
     (server, client, ADR/evidence conventions), so I'm waiting on those
     before drafting the cards."

In a headless `claude-code-action` run, ending the turn ends the run, so the
reports never arrived. No cards, no reason file — and the epic went to Green
Light under "The planner ended without creating any cards and without stating
a reason", although the planner's own last message said exactly why. It is the
planner's twin of the fix-run incident DRE-5271 pinned in
`tests/test_fix_run_no_background_wait.py`.

What is pinned here:

  1. Every model step in plan.yml turns Claude Code's background tasks off
     (`CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1`), so a helper the planner starts
     runs in the foreground and the planner holds its turn until the helper's
     report is back. The planning prompts say so, and say why.
  2. A planner that ends with no cards and no reason file is quoted: the
     escalation reads the planner's final message out of the run's execution
     file and puts it on the epic, through the same plain-English guard every
     reason passes. "No reason" is said only when there was nothing to quote.

Run: python3 -m pytest tests/test_planner_no_background_wait.py -v
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import planning_escalation  # noqa: E402
from test_planning_escalation import _Card  # noqa: E402

WF = ROOT / ".github" / "workflows" / "plan.yml"

DISABLE_BACKGROUND = "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS"
DOCS_SOURCE = "code.claude.com/docs/en/env-vars"
# A step's own `prompt:` key, whether it writes the prompt out (`prompt: |`),
# anchors it (`prompt: &plan_prompt |`) or aliases it (DRE-9630).
_PROMPT_KEY = re.compile(r"^ {10}prompt:", re.M)

CARD = "DRE-5490"

#: The result event's text in run 36955032837, verbatim — what the planner
#: said as its run ended.
LAST_WORDS = (
    "…Everything I need next depends on the three exploration reports "
    "(server, client, ADR/evidence conventions), so I'm waiting on those "
    "before drafting the cards."
)

#: The two prompts that plan an epic: the first attempt and its re-run on the
#: next rung. Both carry the escalation path (step 6) a no-card run takes.
PLANNING_STEPS = ("Plan epic", "Plan epic — on the next rung")

NEVER_END_TURN_RE = re.compile(
    r"(?i)\bnever end your turn\b[^.]{0,80}\bstill running\b"
)
TURN_ENDS_RUN_RE = re.compile(r"(?i)\bending your turn ends the run\b")
BACKGROUND_OFF_RE = re.compile(r"(?i)\bbackground tasks are off\b")
LAST_MESSAGE_POSTED_RE = re.compile(
    r"(?i)\blast message\b[^.]{0,80}\bposted on the epic\b"
)


def _workflow() -> dict:
    return yaml.safe_load(WF.read_text(encoding="utf-8"))


def _steps() -> list[dict]:
    out: list[dict] = []
    for job in (_workflow().get("jobs") or {}).values():
        out.extend(job.get("steps") or [])
    return out


def _model_steps() -> list[dict]:
    return [s for s in _steps() if "claude-code-action" in str(s.get("uses") or "")]


def _step(name: str) -> dict:
    found = [s for s in _steps() if s.get("name") == name]
    assert len(found) == 1, f"expected exactly one {name!r} step in plan.yml"
    return found[0]


def _flat(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def _execution(tmp_path: Path, events, name: str = "exec.json") -> str:
    path = tmp_path / name
    path.write_text(json.dumps(events), encoding="utf-8")
    return str(path)


def _the_incident(tmp_path: Path, result: str = LAST_WORDS) -> str:
    """The shape run 36955032837 left behind: three background helpers
    started, two closing messages, and a clean result carrying the second."""
    helpers = [
        {"type": "tool_use", "name": "Agent",
         "input": {"description": f"explore {what}", "run_in_background": True}}
        for what in ("server", "client", "ADR conventions")
    ]
    return _execution(tmp_path, [
        {"type": "system", "subtype": "init", "model": "claude-fable-5-1"},
        {"type": "assistant", "message": {"content": helpers}},
        {"type": "assistant", "message": {"content": [
            {"type": "text", "text": "The exploration agents are still running."}]}},
        {"type": "assistant", "message": {"content": [
            {"type": "text", "text": result}]}},
        {"type": "result", "subtype": "success", "is_error": False,
         "num_turns": 14, "total_cost_usd": 5.17, "result": result},
    ])


# ===========================================================================
# 1. Background work cannot outlive the planner's turn
# ===========================================================================
class TestBackgroundTasksAreOffInEveryPlanStep:
    def test_plan_yml_has_model_steps_to_check(self):
        # Non-vacuous: the planning steps, the critics and the re-plans.
        names = {s.get("name") for s in _model_steps()}
        assert set(PLANNING_STEPS) <= names
        assert len(names) >= 10

    @pytest.mark.parametrize("step", _model_steps(), ids=lambda s: s.get("id"))
    def test_every_model_step_disables_background_tasks(self, step):
        env = step.get("env") or {}
        assert str(env.get(DISABLE_BACKGROUND)) == "1", (
            f"{step.get('name')!r} lets its agent start background work it "
            "can end the run on"
        )

    def test_the_comment_records_the_incident_and_the_source(self):
        raw = WF.read_text(encoding="utf-8")
        start = raw.index("      - name: Plan epic\n")
        # The step's own `prompt:` key, written out or anchored
        # (`prompt: &plan_prompt |`, DRE-9630), so the block never runs on
        # into a later step.
        block = raw[start:_PROMPT_KEY.search(raw, start).start()]
        assert DISABLE_BACKGROUND in block
        assert DOCS_SOURCE in block
        assert "DRE-5564" in block
        assert "36955032837" in block

    def test_the_comment_block_holds_only_its_own_step(self):
        raw = WF.read_text(encoding="utf-8")
        start = raw.index("      - name: Plan epic\n")
        block = raw[start:_PROMPT_KEY.search(raw, start).start()]
        names = [line for line in block.splitlines()
                 if line.lstrip(" ").startswith("- name:")]
        assert names == ["      - name: Plan epic"], names


class TestThePlanningPromptsSayWhy:
    @pytest.mark.parametrize("name", PLANNING_STEPS)
    def test_never_end_the_turn_while_started_work_is_running(self, name):
        prompt = _flat(_step(name)["with"]["prompt"])
        assert NEVER_END_TURN_RE.search(prompt)
        assert TURN_ENDS_RUN_RE.search(prompt)
        assert BACKGROUND_OFF_RE.search(prompt)

    @pytest.mark.parametrize("name", PLANNING_STEPS)
    def test_the_planner_is_told_its_last_message_is_the_reason(self, name):
        prompt = _flat(_step(name)["with"]["prompt"])
        assert LAST_MESSAGE_POSTED_RE.search(prompt)


# ===========================================================================
# 2. A planner that ends with no cards is quoted in its own words
# ===========================================================================
class TestTheFinalMessageIsRead:
    def test_the_incident_yields_the_planners_last_words(self, tmp_path):
        path = _the_incident(tmp_path)
        assert planning_escalation.final_message(path) == LAST_WORDS

    def test_a_single_result_object_is_read_too(self, tmp_path):
        path = _execution(tmp_path, {"type": "result", "is_error": False,
                                     "result": "  I stopped here.  "})
        assert planning_escalation.final_message(path) == "I stopped here."

    def test_a_died_run_has_no_last_words(self, tmp_path):
        # An is_error result carries the provider's error, not the planner.
        path = _execution(tmp_path, [{"type": "result", "is_error": True,
                                      "result": "API Error: 529 overloaded"}])
        assert planning_escalation.final_message(path) is None

    @pytest.mark.parametrize("path", [None, "", "/nonexistent/exec.json"])
    def test_no_file_means_nothing_to_quote(self, path):
        assert planning_escalation.final_message(path) is None

    def test_an_empty_result_means_nothing_to_quote(self, tmp_path):
        path = _execution(tmp_path, [{"type": "result", "is_error": False,
                                      "result": "   "}])
        assert planning_escalation.final_message(path) is None

    def test_a_long_message_is_carried_whole(self, tmp_path):
        """DRE-9715: the planner's last words are its whole explanation —
        nothing is cut at 1,500 characters and no `…` is added."""
        message = "word " * 2000
        path = _the_incident(tmp_path, result=message)
        text = planning_escalation.final_message(path)
        assert len(text) > 1500
        assert text == message.strip()
        assert "…" not in text


class TestTheEscalationQuotesIt:
    def test_the_note_quotes_the_last_words_instead_of_no_reason(self):
        note = planning_escalation.escalation_comment(CARD, None, last_words=LAST_WORDS)
        assert LAST_WORDS in note
        assert planning_escalation.NO_REASON_STATED not in note
        assert f"> {LAST_WORDS}" in note

    def test_no_reason_is_said_only_when_there_is_nothing_to_quote(self):
        note = planning_escalation.escalation_comment(CARD, None)
        assert planning_escalation.NO_REASON_STATED in note

    def test_a_stated_reason_wins_over_the_last_words(self):
        reason = "The CEO has to choose which customer this is for."
        note = planning_escalation.escalation_comment(CARD, reason, last_words=LAST_WORDS)
        assert reason in note
        assert LAST_WORDS not in note

    @pytest.mark.parametrize("leak", [
        "I stopped because scripts/reconcile.py needs promote_ready() first.",
        "VERDICT: APPROVE — nothing to plan.",
    ])
    def test_last_words_pass_the_same_plain_english_guard(self, leak):
        note = planning_escalation.escalation_comment(CARD, None, last_words=leak)
        assert leak not in note
        assert "VERDICT:" not in note
        assert "scripts/reconcile.py" not in note
        assert planning_escalation.destination() in note

    def test_a_multi_line_message_stays_inside_the_quote(self):
        words = "First I looked.\n\nThen I stopped."
        note = planning_escalation.escalation_comment(CARD, None, last_words=words)
        assert "> First I looked.\n>\n> Then I stopped." in note

    def test_a_long_multi_line_message_is_quoted_whole_line_by_line(
            self, tmp_path):
        """DRE-9715: carried whole, the last words keep their quote — every
        line opens with `>`, so a forged line inside them opens none of its
        own."""
        import console_escalation

        paragraphs = [f"Step {n}: I read the reports, " + "and then I waited "
                      "for the next one to come back, " * 8 + "and it did not."
                      for n in range(1, 7)]
        paragraphs.insert(3, f"{console_escalation.RECOMMENDATION_PREFIX} "
                             "park it for good")
        message = "\n\n".join(paragraphs)
        assert len(message) > 1500
        path = _the_incident(tmp_path, result=message)
        words = planning_escalation.final_message(path)
        assert words == message
        note = planning_escalation.escalation_comment(CARD, None,
                                                      last_words=words)
        lines = note.split("\n")
        start = lines.index(f"> {paragraphs[0]}")
        quoted = lines[start:start + len(message.split("\n"))]
        assert all(line.startswith(">") for line in quoted), quoted
        assert "\n".join(quoted) == "\n".join(
            f"> {line}" if line else ">" for line in message.split("\n"))
        assert sum(line.startswith(console_escalation.RECOMMENDATION_PREFIX)
                   for line in lines) == 1
        assert console_escalation.problems(note) == []

    def test_a_long_message_that_leaks_late_still_shows_the_plain_part(
            self, tmp_path):
        """DRE-9715: carried whole, a closing message is screened whole — and
        one technical term past where the old 1,500-character cut fell must
        not withhold the plain English before it. The part before the first
        sentence that leaks is quoted, and the note says the rest is held
        back, rather than telling the CEO nothing was fit to show."""
        plain = " ".join(
            f"In round {n} I read the reports again and waited for the next "
            "one to come back, because the card cannot be cut without them."
            for n in range(1, 15))
        leak = ("The rule I was checking against is in "
                "standards/card-quality.md and I could not reach it.")
        message = f"{plain} {leak}"
        assert len(plain) > 1500 and len(message) > 1500
        path = _the_incident(tmp_path, result=message)
        words = planning_escalation.final_message(path)
        assert words == message
        note = planning_escalation.escalation_comment(CARD, None,
                                                      last_words=words)
        assert f"> {plain}" in note
        assert "standards/card-quality.md" not in note
        assert leak not in note
        assert planning_escalation.LAST_WORDS_LEAD in note
        assert planning_escalation.LAST_WORDS_REST_HELD in note
        assert planning_escalation.LAST_WORDS_NOT_PLAIN_ENGLISH not in note

    def test_a_paragraph_that_leaks_holds_back_it_and_what_follows(self):
        """Screened in order: the paragraphs before the first leak are
        quoted, inside the quote, and nothing from the leak on is shown."""
        first = "First I read the three reports."
        second = "Then I waited for the fourth one to come back."
        leak = "It lives at scripts/reconcile.py and never arrived."
        after = "So I stopped here."
        words = "\n\n".join((first, second, leak, after))
        note = planning_escalation.escalation_comment(CARD, None,
                                                      last_words=words)
        assert f"> {first}\n>\n> {second}" in note
        assert "scripts/reconcile.py" not in note
        assert after not in note
        assert planning_escalation.LAST_WORDS_REST_HELD in note
        assert planning_escalation.LAST_WORDS_NOT_PLAIN_ENGLISH not in note

    def test_a_message_that_leaks_in_its_first_sentence_is_withheld(self):
        """Nothing plain before the leak: the whole message is held back, as
        it always was, and no empty quote is posted."""
        words = "I stopped at scripts/reconcile.py. The rest was fine."
        note = planning_escalation.escalation_comment(CARD, None,
                                                      last_words=words)
        assert planning_escalation.LAST_WORDS_NOT_PLAIN_ENGLISH in note
        assert "The rest was fine." not in note
        assert planning_escalation.LAST_WORDS_REST_HELD not in note


class TestTheCliEndToEnd:
    def test_the_incident_parks_the_epic_quoting_the_planner(self, tmp_path):
        """The run as it happened: no reason file, the execution file the
        action wrote. The epic still parks for the CEO — and the note says
        what the planner said."""
        card = _Card()
        missing = tmp_path / "planner-escalation.txt"
        card.run(lambda: planning_escalation.main([
            "escalate", CARD, "--reason-file", str(missing),
            "--execution-file", _the_incident(tmp_path),
        ]))
        assert card.states == [(CARD, planning_escalation.destination())]
        assert len(card.posted) == 1
        assert LAST_WORDS in card.bodies()
        assert planning_escalation.NO_REASON_STATED not in card.bodies()

    def test_a_written_reason_is_still_the_one_posted(self, tmp_path):
        card = _Card()
        reason_file = tmp_path / "planner-escalation.txt"
        reason_file.write_text("This needs a decision about pricing.", encoding="utf-8")
        card.run(lambda: planning_escalation.main([
            "escalate", CARD, "--reason-file", str(reason_file),
            "--execution-file", _the_incident(tmp_path),
        ]))
        assert "This needs a decision about pricing." in card.bodies()
        assert LAST_WORDS not in card.bodies()

    def test_a_card_that_moved_on_is_told_the_last_words_too(self, tmp_path):
        card = _Card(lane="In Progress")
        card.run(lambda: planning_escalation.main([
            "escalate", CARD, "--execution-file", _the_incident(tmp_path),
        ]))
        assert card.states == []
        assert LAST_WORDS in card.bodies()


class TestPlanYmlHandsOverTheExecutionFile:
    def test_the_planner_escalation_step_passes_the_execution_file(self):
        step = _step("Planner escalation — hand-planning parks for the CEO")
        assert "--execution-file" in step["run"]
        env = step.get("env") or {}
        handed = " ".join(str(v) for v in env.values())
        # The attempt that counted — the next-rung re-run when there was one.
        assert "steps.plan_done.outputs.execution_file" in handed
        assert "steps.claude.outputs.execution_file" in handed
