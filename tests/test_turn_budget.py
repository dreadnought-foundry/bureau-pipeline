"""RED-first tests for DRE-3097 — the turn budget is not a literal 150.

THE INCIDENT (DRE-3088, 2026-09-04 08:45–10:03 PT). Three runs in a row died
at the 150-turn cap — $19.12, $19.12, $17.53 — and every one of them reached
`⏳ 3/5 implementation green` and died in the two steps after it (the commit
ordering for the TDD check, then the PR). The THIRD death came after the card
had already been split to XS: two edits inside two existing steps of
`plan.yml`, plus tests. Splitting did not help, because the cost was never the
size of the change — it was the size of the file the agent has to read and
re-read (`plan.yml` is ~1,850 lines), and the fixed 150 turns were spent
before the PR opened.

`agent-task.yml` carried `--max-turns 150` as a literal. There was no
per-card, per-size or per-repo knob, and the park receipt itself said the card
would sit there *"until a human splits it into smaller pieces (or raises the
turn budget)"* — offering a second option with no handle on it.

WHAT THIS FILE PINS

1. **A per-card budget.** A `turns:<n>` label from a small allowed set
   overrides the default; absent that, the `size:` label maps to a budget;
   absent both, the default is unchanged at 150.
2. **The allowed set is closed.** `turns:10000` is not a budget — the guard on
   spend is the run's own cap (the job wall clock), and the knob may only pick
   from a reviewed set of rungs. A card cannot vote itself an unbounded run.
3. **The receipt says which.** The chosen budget is printed in the
   `🧠 model-attempt` receipt as `turns=<n>`, so a run's own thread answers
   "what budget did this get" without opening Actions.
4. **The park receipt distinguishes the two causes.** Three deaths that each
   reached implementation green are a BUDGET problem and the receipt says so,
   naming the label to raise. Deaths that stalled early are a SIZE problem and
   the receipt says split, exactly as it does today.

DRE-4361 (2026-09-23, on the CEO's instruction) MOVED THE DEFAULT TO 400.
Every run gets the top rung: in 22 days no run died at 400 (26 runs) and every
one of the 110 turn-cap deaths was at 150. `allowed` is unchanged — the lower
rungs stay reachable only by a card that asks for one with a `turns:` label,
which is how the PROOF card plants a death at `turns:150`. The 120-minute job
wall clock is untouched and remains the real ceiling.

Two more things landed with it, and both are pinned below:

5. **No note `budget_for` returns contains a backtick.** `agent-task.yml`
   interpolates the note inside a double-quoted shell string, where a backtick
   is command substitution — so the blank-label receipt reached the card
   reading "this card carries no  or  label". Fixed at the source, for every
   branch, not by quoting it differently at one call site.
6. **`decide_by(turns)`** — the turn by which the build agent must have decided
   to continue or hand back: `decide_by_fraction` (0.2) x the ceiling, rounded
   down, never below 10. At 400 it is the guard against a lost agent burning
   the whole budget.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
WORKFLOWS = ROOT / ".github" / "workflows"
sys.path.insert(0, str(SCRIPTS))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/test")
os.environ.setdefault("GH_TOKEN", "test")

import dead_run  # noqa: E402
import step_shell  # noqa: E402
import turn_budget  # noqa: E402


# --------------------------------------------------------------------------- #
# fixtures — a card thread, written the way the pipeline writes one            #
# --------------------------------------------------------------------------- #

def _attempt(run_id: int, turns: int = 150) -> str:
    """The `🧠 model-attempt` heartbeat agent-task.yml posts per run."""
    return (
        f"🧠 model-attempt: claude-opus-5 — engineer agent starting "
        f"(turns={turns}). preferred — the workhorse build model. "
        f"Run: https://github.com/dreadnought-foundry/x/actions/runs/{run_id}"
    )


def _thread(*runs: int, turns: int = 150) -> list[str]:
    """A card's comment thread, oldest→newest: one run per argument, each
    posting its phase receipts up to the milestone it reached and then dying
    at the turn cap. `runs` is the furthest `⏳ n/5` each run got to."""
    bodies: list[str] = []
    for i, reached in enumerate(runs, start=1):
        bodies.append(_attempt(i, turns))
        for n in range(1, reached + 1):
            bodies.append(f"⏳ {n}/5 phase {n}")
        bodies.append(
            f"🪦 {dead_run.TURN_TAG}: the agent ran out of steps — it hit the "
            f"150-turn cap after 151 turns and $19.12 and stopped before "
            f"opening a PR."
        )
    return bodies


#: DRE-3088 itself: three runs, each one reaching `⏳ 3/5 implementation
#: green`, each one dying in the two steps after it.
DRE_3088 = _thread(3, 3, 3)


# --------------------------------------------------------------------------- #
# 1 — label → budget, size → budget, both absent → 400                         #
# --------------------------------------------------------------------------- #

class BudgetFromLabelsTest(unittest.TestCase):

    def test_a_turns_label_sets_the_budget(self):
        """The headline knob: `turns:250` runs with 250 turns."""
        turns, why = turn_budget.budget_for(["repo:x", "agent:engineer", "turns:250"])
        self.assertEqual(250, turns)
        self.assertIn("turns:250", why)

    def test_every_allowed_rung_is_selectable_by_label(self):
        for n in turn_budget.allowed_budgets():
            with self.subTest(n=n):
                self.assertEqual(n, turn_budget.budget_for([f"turns:{n}"])[0])

    def test_every_size_label_gets_the_top_rung(self):
        """DRE-4361: XS through XL all map to 400. With one ceiling for
        everything there is no rung for a size to choose — the `size:` label
        still resolves, it just resolves to the same number the default does,
        so a card carrying one is never budgeted BELOW a card carrying none."""
        for size in ("XS", "S", "M", "L", "XL"):
            with self.subTest(size=size):
                turns, why = turn_budget.budget_for([f"size:{size}"])
                self.assertEqual(400, turns)
                self.assertIn(f"size:{size}", why)

    def test_both_absent_is_the_default_400(self):
        """The headline of DRE-4361: every run gets the top rung. In 22 days
        no run died at 400 (26 runs); all 110 turn-cap deaths were at 150."""
        turns, why = turn_budget.budget_for(["repo:bureau-pipeline", "agent:devops"])
        self.assertEqual(400, turns)
        self.assertEqual(400, turn_budget.DEFAULT_TURNS)
        self.assertIn("default", why.lower())

    def test_no_labels_at_all_is_the_default(self):
        self.assertEqual(400, turn_budget.budget_for([])[0])

    def test_the_lower_rungs_stay_reachable_by_an_explicit_turns_label(self):
        """`allowed` is unchanged, and that is the point: a card that WANTS a
        smaller ceiling can still ask for one. The PROOF card of this epic
        plants its turn-cap deaths with `turns:150`, which only works while
        the lower rungs remain selectable."""
        self.assertEqual(150, turn_budget.budget_for(["turns:150"])[0])
        self.assertEqual(250, turn_budget.budget_for(["turns:250"])[0])

    def test_the_turns_label_wins_over_the_size_label(self):
        """A `turns:` label is an explicit human decision about THIS card; the
        size is an estimate made before anyone had run it. Now that every size
        maps to 400, the direction that proves precedence is DOWNWARDS."""
        self.assertEqual(150, turn_budget.budget_for(["size:XL", "turns:150"])[0])

    def test_labels_are_matched_case_insensitively(self):
        self.assertEqual(250, turn_budget.budget_for(["Turns:250"])[0])
        self.assertEqual(400, turn_budget.budget_for(["Size:M"])[0])

    def test_a_budget_outside_the_allowed_set_is_refused_and_said_so(self):
        """THE COST CAP STAYS. The turn count is a knob, not a blank cheque: a
        card cannot label itself into a run nobody reviewed. An unrecognised
        value falls back to what the card would otherwise have got, and the
        note says which value was refused so it is visible rather than silent.
        """
        turns, why = turn_budget.budget_for(["turns:10000"])
        self.assertEqual(400, turns)
        self.assertIn("10000", why)
        self.assertNotIn(10000, turn_budget.allowed_budgets())

    def test_a_refused_turns_label_names_the_allowed_set(self):
        """`turns:300` is a plausible-looking number that is not a rung. The
        note has to name the set, or the human who applied it has no way to
        know what to apply instead."""
        turns, why = turn_budget.budget_for(["turns:300"])
        self.assertEqual(400, turns)
        self.assertIn("300", why)
        for rung in turn_budget.allowed_budgets():
            self.assertIn(str(rung), why)

    def test_a_refused_budget_still_falls_through_to_the_size(self):
        turns, why = turn_budget.budget_for(["turns:999", "size:M"])
        self.assertEqual(400, turns)
        self.assertIn("999", why)
        self.assertIn("size:M", why)

    def test_a_malformed_turns_label_never_raises(self):
        for label in ("turns:", "turns:abc", "turns:-5", "turns:250x"):
            with self.subTest(label=label):
                self.assertEqual(400, turn_budget.budget_for([label])[0])

    def test_the_allowed_set_is_exactly_the_three_reviewed_rungs(self):
        """The set is the guard, and DRE-4361 did NOT change it. Every rung is
        a reviewed spend decision in a config file, the same way membership of
        a model ladder is — moving the default does not retire the rungs."""
        allowed = turn_budget.allowed_budgets()
        self.assertEqual((150, 250, 400), allowed)
        self.assertIn(turn_budget.DEFAULT_TURNS, allowed)
        self.assertEqual(max(allowed), turn_budget.DEFAULT_TURNS,
                         "the default is the top rung")

    def test_every_size_maps_onto_an_allowed_rung(self):
        allowed = set(turn_budget.allowed_budgets())
        for size, turns in turn_budget.size_map().items():
            with self.subTest(size=size):
                self.assertIn(turns, allowed)


class NextRungTest(unittest.TestCase):
    """What the park receipt tells a human to label the card."""

    def test_the_next_rung_up_from_the_default(self):
        self.assertEqual(250, turn_budget.next_rung(150))

    def test_the_next_rung_up_from_a_raised_budget(self):
        self.assertEqual(400, turn_budget.next_rung(250))

    def test_the_top_rung_recommends_itself(self):
        """At the top there is nothing to raise to — the receipt must not
        invent a rung the selector would refuse."""
        top = max(turn_budget.allowed_budgets())
        self.assertEqual(top, turn_budget.next_rung(top))

    def test_the_label_it_names_is_one_the_selector_accepts(self):
        label = turn_budget.label_for(turn_budget.next_rung(150))
        self.assertEqual(250, turn_budget.budget_for([label])[0])


# --------------------------------------------------------------------------- #
# 2 — reading a card's own thread: progress markers and the budget it ran on   #
# --------------------------------------------------------------------------- #

class ThreadReadingTest(unittest.TestCase):

    def test_the_phase_receipts_of_each_run_are_grouped_by_run(self):
        """A run starts at its `🧠 model-attempt` heartbeat. Grouping is what
        makes "every dead run reached implementation green" answerable at
        all — the markers are otherwise one flat list."""
        self.assertEqual([3, 3, 3], turn_budget.runs_progress(DRE_3088))
        self.assertEqual([1, 2, 3], turn_budget.runs_progress(_thread(1, 2, 3)))

    def test_a_run_that_posted_no_phase_receipt_counts_as_zero(self):
        self.assertEqual([0, 2], turn_budget.runs_progress(_thread(0, 2)))

    def test_comments_before_the_first_run_are_not_a_run(self):
        thread = ["🧭 routing-verdict: FLEET", "⏳ 4/5 stray"] + _thread(3)
        self.assertEqual([3], turn_budget.runs_progress(thread))

    def test_the_budget_a_run_used_is_read_back_off_its_own_receipt(self):
        """The receipt is the record. A card already raised to 250 must be
        told to raise to 400, not back to 250."""
        self.assertEqual(250, turn_budget.current_budget(_thread(3, 3, turns=250)))

    def test_a_thread_with_no_receipt_reads_as_the_default(self):
        self.assertEqual(400, turn_budget.current_budget([]))
        self.assertEqual(400, turn_budget.current_budget(["nothing here"]))

    def test_the_phase_label_is_never_parsed_only_the_number(self):
        """The three build briefs spell phase 3 differently — "implementation
        green" (engineer), "code + synth green" (devops), "green" (the
        standard). The NUMBER is the contract; matching prose would make the
        diagnosis role-dependent."""
        self.assertEqual(3, turn_budget.progress_of("⏳ 3/5 code + synth green"))
        self.assertEqual(3, turn_budget.progress_of("⏳ 3/5 implementation green"))
        self.assertIsNone(turn_budget.progress_of("🤖 PR opened: https://x/1"))


# --------------------------------------------------------------------------- #
# 3 — budget, not size: the diagnosis                                          #
# --------------------------------------------------------------------------- #

class DiagnosisTest(unittest.TestCase):

    def test_three_implementation_green_deaths_are_a_budget_problem(self):
        """DRE-3088 itself. The work finishes; the run does not."""
        self.assertTrue(turn_budget.budget_not_size([3, 3, 3]))

    def test_runs_that_got_steadily_further_are_a_budget_problem(self):
        self.assertTrue(turn_budget.budget_not_size([1, 2, 3]))

    def test_deaths_that_stall_before_implementation_green_are_a_size_problem(self):
        """The DRE-2838 shape: capable runs that never finished the work.
        More turns buys more of the same; the card has to get smaller."""
        self.assertFalse(turn_budget.budget_not_size([1, 1]))
        self.assertFalse(turn_budget.budget_not_size([2, 2, 2]))

    def test_a_run_that_went_BACKWARDS_is_not_evidence_of_a_budget(self):
        """"Every dead run reached the same or a later marker" is the test. A
        run that got less far than the one before it is not a card being
        squeezed by a ceiling — it is variance, and variance is not a
        diagnosis."""
        self.assertFalse(turn_budget.budget_not_size([3, 1]))

    def test_one_death_never_diagnoses_anything(self):
        """The hold only fires on the SECOND turn-cap death. One data point
        cannot say "every run" — and the receipt would be claiming a pattern
        from a single sample."""
        self.assertFalse(turn_budget.budget_not_size([3]))
        self.assertFalse(turn_budget.budget_not_size([]))

    def test_the_diagnosis_names_the_label_to_raise_to(self):
        d = turn_budget.diagnose(DRE_3088)
        self.assertTrue(d["budget_not_size"])
        self.assertEqual([3, 3, 3], d["runs"])
        self.assertEqual(150, d["current"])
        self.assertEqual("turns:250", d["label"])

    def test_a_card_already_at_250_is_told_to_raise_to_400(self):
        d = turn_budget.diagnose(_thread(3, 3, turns=250))
        self.assertTrue(d["budget_not_size"])
        self.assertEqual("turns:400", d["label"])

    def test_an_early_stalling_card_diagnoses_size(self):
        d = turn_budget.diagnose(_thread(1, 1, 2))
        self.assertFalse(d["budget_not_size"])


# --------------------------------------------------------------------------- #
# 4 — the park receipt's two texts                                             #
# --------------------------------------------------------------------------- #

#: The exact wording the card asks the budget receipt to carry.
BUDGET_PHRASE = "budget, not size"

#: What a death before implementation green reads as (DRE-4366).
SIZE_PHRASE = "size, not budget"


def _hold(**kwargs) -> str:
    """The turn-cap hold receipt: the SECOND turn exhaustion on a card, past
    implementation green (DRE-4366 — the only death that is retried)."""
    kwargs.setdefault("last_progress", turn_budget.IMPLEMENTATION_GREEN)
    d = dead_run.decide(
        dead_run.TURN_REQUEUE_CAP,
        turn_exhaustion=True,
        turn_facts="the 150-turn cap after 151 turns and $17.53",
        **kwargs,
    )
    assert d.action == "hold", d.action
    return d.comments[0]


class ParkReceiptTest(unittest.TestCase):
    """DRE-4366 replaced the DRE-3097 fork: the first death is read, a death
    before implementation green goes to Planning and is never retried, so a
    park only ever follows two deaths past green — and its reading is budget."""

    def test_the_park_is_reported_as_a_budget_problem(self):
        body = _hold()
        self.assertIn(BUDGET_PHRASE, body)
        self.assertIn("the work finishes but the run does not", body)

    def test_the_park_never_calls_a_green_run_a_split(self):
        self.assertNotIn("split", _hold().lower())

    def test_the_park_keeps_the_marker_the_medic_and_the_ledger_read(self):
        """`medic_retry.HELD_RECEIPT_MARK` and `split_ledger.TURN_HOLD_MARK`
        both match on this prefix. A receipt that reworded it would be a park
        the medic no longer honours — it would retry a turn-cap death, which
        is the DRE-2954 incident."""
        import medic_retry
        import split_ledger

        body = _hold()
        self.assertIn(medic_retry.HELD_RECEIPT_MARK, body)
        self.assertIn(split_ledger.TURN_HOLD_MARK, body)
        self.assertIn(dead_run.TURN_TAG, body)
        self.assertIn(dead_run.HOLD_LABEL, body)

    def test_a_second_death_before_green_is_not_a_park(self):
        d = dead_run.decide(dead_run.TURN_REQUEUE_CAP, turn_exhaustion=True,
                            last_progress=2)
        self.assertEqual("replan", d.action)
        self.assertIn(SIZE_PHRASE, d.comments[0])


class DeadRunCliTest(unittest.TestCase):
    """The workflow calls `dead_run.py decide` and reads line 1 for the
    branch. The reading has to survive that seam."""

    def _decide(self, comments, prior=dead_run.TURN_REQUEUE_CAP):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "comments.json"
            path.write_text(json.dumps(comments))
            out = subprocess.run(
                [sys.executable, str(SCRIPTS / "dead_run.py"), "decide", str(prior),
                 "--turn-exhaustion", "--comments-file", str(path)],
                capture_output=True, text=True, check=True,
            ).stdout
        action, _, body = out.partition("\n\n")
        return action.strip(), body

    def test_dre_3088_second_green_death_parks_as_budget(self):
        action, body = self._decide(DRE_3088)
        self.assertEqual("hold", action)
        self.assertIn(BUDGET_PHRASE, body)

    def test_dre_3088_first_green_death_is_retried(self):
        action, body = self._decide(_thread(3), prior=0)
        self.assertEqual("requeue", action)
        self.assertIn(BUDGET_PHRASE, body)

    def test_early_deaths_go_to_planning(self):
        action, body = self._decide(_thread(1, 1))
        self.assertEqual("replan", action)
        self.assertIn(SIZE_PHRASE, body)

    def test_an_unreadable_comments_file_retries_nothing(self):
        """A missing/garbled thread is not evidence the work finished, so it
        is not a reason to spend another run."""
        out = subprocess.run(
            [sys.executable, str(SCRIPTS / "dead_run.py"), "decide", "1",
             "--turn-exhaustion", "--comments-file", "/nonexistent/x.json"],
            capture_output=True, text=True, check=True,
        ).stdout
        self.assertEqual("replan", out.splitlines()[0])


class TurnBudgetCliTest(unittest.TestCase):
    """`turn_budget.py select` is what the workflow runs. STDOUT is only the
    number — the workflow does `TURNS=$(… select …)`."""

    def _select(self, *args):
        return subprocess.run(
            [sys.executable, str(SCRIPTS / "turn_budget.py"), "select", *args],
            capture_output=True, text=True, check=True,
        )

    def test_stdout_is_only_the_number(self):
        p = self._select("--labels", "repo:x,agent:engineer,turns:250")
        self.assertEqual("250", p.stdout.strip())

    def test_the_note_goes_to_the_explain_file_not_to_stdout(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "why.txt"
            p = self._select("--labels", "size:M", "--explain-file", str(path))
            self.assertEqual("400", p.stdout.strip())
            self.assertIn("size:M", path.read_text())

    def test_no_labels_prints_the_default(self):
        self.assertEqual("400", self._select("--labels", "").stdout.strip())

    def test_an_unreadable_card_degrades_to_the_default_and_exits_zero(self):
        """A Linear read that fails must cost a run its RAISE, never its run.
        The selector fails open to today's behaviour."""
        env = dict(os.environ, LINEAR_API_KEY="")
        p = subprocess.run(
            [sys.executable, str(SCRIPTS / "turn_budget.py"), "select", "DRE-1"],
            capture_output=True, text=True, env=env,
        )
        self.assertEqual(0, p.returncode, p.stderr)
        self.assertEqual("400", p.stdout.strip())


# --------------------------------------------------------------------------- #
# 5 — the wiring: agent-task.yml actually uses it                              #
# --------------------------------------------------------------------------- #

def _step(workflow: str, job: str, ref: str) -> dict:
    """The step with `id: <ref>`, or failing that the one named `<ref>`. Steps
    the workflow itself reads outputs from carry ids; the Report step does
    not, and giving it one purely to be findable from a test is a change to
    the workflow for the test's convenience."""
    doc = yaml.safe_load(step_shell.workflow_source(WORKFLOWS / workflow))
    steps = doc["jobs"][job]["steps"]
    for step in steps:
        if step.get("id") == ref:
            return step
    for step in steps:
        if step.get("name") == ref:
            return step
    raise AssertionError(
        f"no step id/name {ref!r} in {workflow} job {job!r} — if the step was "
        f"renamed, update this test rather than deleting it"
    )


class WiringTest(unittest.TestCase):

    def test_the_turn_cap_is_no_longer_a_literal(self):
        """The whole card in one assertion: `--max-turns 150` was a literal
        with no per-card handle on it."""
        args = _step("agent-task.yml", "execute", "claude")["with"]["claude_args"]
        self.assertNotRegex(args, r"--max-turns\s+\d+\s*$|--max-turns\s+\d+\s")
        self.assertRegex(args, r"--max-turns\s+\$\{\{\s*steps\.model\.outputs\.turns")

    def test_no_agent_step_can_run_without_the_step_that_writes_the_budget(self):
        """What the inline `|| <default>` used to stand in for (DRE-4364).

        THIS TEST REPLACED ONE THAT ASSERTED THE FALLBACK EXISTED. DRE-3097
        wrote `--max-turns ${{ steps.model.outputs.turns || 150 }}` so that a
        bare `--max-turns` could never reach claude-code-action, and this test
        pinned the number in the expression. DRE-4364 deleted the fallback:
        it is a literal wearing a `||`, it could not fire on any path a run
        takes, and a ceiling nothing can reach is a ceiling nobody reviews.
        `tests/test_no_literal_turn_ceiling.py` now refuses it.

        So what is pinned here is the REASON the fallback was unnecessary,
        which is the thing that would have to break for a bare `--max-turns`
        to reach the action:

          * the first agent step carries the Select-model step's own `if`, so
            a run that skips the selector skips the agent with it;
          * the two retry steps carry `always()` — which DOES run a step after
            an earlier failure — and are gated on `install_claude` having
            SUCCEEDED. That step sits after the selector and carries no
            `always()`, so a `model` step that failed or was skipped takes
            `install_claude` with it and the retries never start.

        The other half — that `select` never exits non-zero, so an unreadable
        card degrades to the default INSIDE the module rather than out here —
        is `CliTest` above.
        """
        doc = yaml.safe_load(step_shell.workflow_source(WORKFLOWS / "agent-task.yml"))
        steps = doc["jobs"]["execute"]["steps"]
        ids = [s.get("id") for s in steps]
        selector = _step("agent-task.yml", "execute", "model")["if"]

        self.assertIn(selector, _step("agent-task.yml", "execute", "claude")["if"])

        self.assertLess(ids.index("model"), ids.index("install_claude"),
                        "the budget must be selected before the install step "
                        "the retries are gated on, or a failed selector no "
                        "longer stops them")
        install = _step("agent-task.yml", "execute", "install_claude")
        self.assertNotIn("always()", install["if"],
                         "install_claude runs `always()`, so it survives a "
                         "failed Select model step — and the retry steps it "
                         "gates would then run with `turns` unset")
        for step_id in ("claude_retry1", "claude_retry2", "claude_continue1",
                        "claude_continue2"):
            with self.subTest(step=step_id):
                condition = _step("agent-task.yml", "execute", step_id)["if"]
                self.assertIn("steps.install_claude.outcome == 'success'",
                              condition)
                self.assertIn(selector, condition)

    def test_the_budget_is_chosen_where_the_model_is_chosen(self):
        """One step reads the card's labels, so a run cannot select a model
        under one reading of the card and a budget under another."""
        step = _step("agent-task.yml", "execute", "model")
        self.assertIn("turn_budget.py", step_shell.step_shell(step))
        self.assertIn("turns=", step_shell.step_shell(step))
        self.assertIn("LINEAR_API_KEY", yaml.dump(step.get("env") or {}))

    def test_the_model_attempt_receipt_prints_the_budget(self):
        """The acceptance criterion: `turns=250` visible on the card."""
        step = _step("agent-task.yml", "execute", "inprogress")
        self.assertIn("🧠 model-attempt:", step_shell.step_shell(step))
        self.assertIn("turns=${{ steps.model.outputs.turns }}", step_shell.step_shell(step))

    def test_the_receipt_the_dedupe_guard_reads_is_still_parseable(self):
        """dedupe_dispatch pulls the run id out of this exact string. Adding
        the budget must not move the run URL out of its reach."""
        import dedupe_dispatch

        body = _attempt(33999, 250)
        self.assertTrue(body.lstrip().startswith(dedupe_dispatch.RUN_MARKER))
        self.assertEqual("33999", dedupe_dispatch.heartbeat_run_id([body]))
        self.assertEqual(250, turn_budget.current_budget([body]))

    def test_the_report_step_hands_the_thread_to_the_dead_run_decision(self):
        """Without the thread there is no diagnosis — the receipt would fall
        back to "split" on every card, including the ones it is wrong for."""
        run = step_shell.step_shell(
            _step("agent-task.yml", "execute", "Report result to Linear"))
        self.assertIn("dump-comments", run)
        self.assertIn("--comments-file", run)

    def test_the_cost_guard_is_untouched(self):
        """"Cost cap stays: a larger budget never exceeds the run's cap." The
        guard on spend is the job's wall clock, and this card does not move
        it — the turn count is the knob, the clock is the guard."""
        doc = yaml.safe_load(step_shell.workflow_source(WORKFLOWS / "agent-task.yml"))
        self.assertEqual(120, doc["jobs"]["execute"]["timeout-minutes"])

    def test_the_config_is_a_file_in_this_checkout(self):
        """Same constraint as models.yaml and repo-map.json: the workflows
        that read it run with no credentials for a private lookup."""
        self.assertTrue(turn_budget.CONFIG_PATH.exists())
        json.loads(turn_budget.CONFIG_PATH.read_text())

    def test_the_config_README_documents_the_file(self):
        readme = (ROOT / "config" / "README.md").read_text()
        self.assertIn(turn_budget.CONFIG_PATH.name, readme)


class ConfigDegradationTest(unittest.TestCase):
    """An unreadable config must never be the thing that stops a build."""

    def test_an_unreadable_config_degrades_to_the_default_map(self):
        turn_budget.clear_config_cache()
        with tempfile.TemporaryDirectory() as tmp:
            broken = Path(tmp) / "turn-budgets.json"
            broken.write_text("{ this is not json")
            cfg = turn_budget.load_config(broken)
        self.assertEqual(400, turn_budget.default_budget(cfg))
        self.assertEqual(400, turn_budget.budget_for(["size:XS"], cfg)[0])
        self.assertEqual(80, turn_budget.decide_by(400, cfg))
        turn_budget.clear_config_cache()

    def test_a_missing_config_degrades_to_the_default_map(self):
        cfg = turn_budget.load_config(Path("/nonexistent/turn-budgets.json"))
        self.assertEqual(400, turn_budget.budget_for([], cfg)[0])
        self.assertEqual(250, turn_budget.budget_for(["turns:250"], cfg)[0])

    def test_the_fallback_map_agrees_with_the_file_it_degrades_from(self):
        """The module's own comment requires it: a build that cannot read its
        config gets today's behaviour, never a surprise budget. Read BOTH and
        compare, rather than trusting two hand-maintained copies of one
        number to have been edited together."""
        on_disk = json.loads(turn_budget.CONFIG_PATH.read_text())
        fallback = turn_budget._FALLBACK_CONFIG
        self.assertEqual(on_disk["default"], fallback["default"])
        self.assertEqual(on_disk["size"], fallback["size"])
        self.assertEqual(on_disk["allowed"], fallback["allowed"])
        self.assertEqual(on_disk["decide_by_fraction"],
                         fallback["decide_by_fraction"])

    def test_the_file_carries_the_decide_by_fraction_under_that_exact_key(self):
        """The key name is a contract shared with the siblings that read it."""
        on_disk = json.loads(turn_budget.CONFIG_PATH.read_text())
        self.assertEqual(0.2, on_disk["decide_by_fraction"])


# --------------------------------------------------------------------------- #
# 6 — the blank-label receipt: no note carries a backtick (DRE-4361)           #
# --------------------------------------------------------------------------- #

#: Every branch `budget_for` can return a note from, and the labels that reach
#: it. Named so a new branch added without a note reviewed here is visible as a
#: missing row rather than as a silent gap.
NOTE_BRANCHES = {
    "default": [],
    "default with other labels": ["repo:bureau-pipeline", "agent:engineer"],
    "turns label accepted": ["turns:150"],
    "turns label refused": ["turns:300"],
    "turns label not a number": ["turns:abc"],
    "turns label empty": ["turns:"],
    "size label": ["size:M"],
    "refused turns falling through to size": ["turns:300", "size:XL"],
    "refused turns falling through to the default": ["turns:10000"],
    # THE HOLE THE FIRST FIX LEFT OPEN (DRE-4361 review round 1). Every row
    # above is a WELL-FORMED label, so removing the note's own hardcoded
    # backticks was enough to make all of them pass — while the label VALUE,
    # which is the card's own text and needs only a typo to carry a
    # metacharacter, went into the note unescaped. These rows are the inputs
    # that defeat that fix, one per character bash acts on inside a
    # double-quoted string.
    "turns label whose value carries a backtick": ["turns:1`id`"],
    "turns label whose value carries a command substitution": ["turns:$(id)"],
    "turns label whose value carries a quote": ['turns:1"; id; echo "'],
    "turns label whose value carries a backslash": ["turns:1\\2"],
    # A `size:` value only reaches a note when it MATCHES a rung key, so this
    # row cannot reproduce the hole today — it is the guard that keeps it that
    # way if a future branch ever names an unmatched size out loud.
    "size label whose value carries a backtick": ["size:M`id`"],
    "refused turns whose value carries a backtick, then a size":
        ["turns:10000`id`", "size:M"],
}


class NoteHasNoBacktickTest(unittest.TestCase):
    """THE DEFECT (DRE-4361). The `🧠 model-attempt` heartbeat on a card
    carrying neither label read *"this card carries no  or  label"* — both
    label names gone. The note held them in backticks, and `agent-task.yml`
    interpolates the note inside a DOUBLE-QUOTED shell string, where a
    backtick opens command substitution.

    Fixed at the source rather than by quoting it differently at one call
    site: the note is written into a GitHub output, a step summary, an
    --explain-file and a Linear comment, and only one of those four is a
    shell string. A note that is safe everywhere is the smaller contract.

    ROUND 1 OF THE REVIEW FOUND THE FIX HALF-DONE, and the half that was
    missing is the dangerous half. Removing the note's own hardcoded backticks
    made every well-formed label safe; the label VALUE was still spliced in
    raw, and it is the card's own text — `turns:1`+backtick+`id`+backtick is a
    label a person can apply by typo, and `agent-task.yml` runs the resulting
    note through GitHub's textual `${{ }}` substitution into a double-quoted
    `run:` string in a step that holds LINEAR_API_KEY. The tests below are the
    inputs the first fix passed and should not have.
    """

    def test_no_branch_of_budget_for_returns_a_backtick(self):
        for name, labels in NOTE_BRANCHES.items():
            with self.subTest(branch=name):
                _, why = turn_budget.budget_for(labels)
                self.assertNotIn("`", why, f"the {name} note carries a backtick")

    def test_every_note_still_names_the_labels_it_talks_about(self):
        """Dropping the backticks must not drop the label with them — a note
        that says nothing is the defect, not the fix."""
        self.assertIn("turns:", turn_budget.budget_for([])[1])
        self.assertIn("size:", turn_budget.budget_for([])[1])
        self.assertIn("turns:150", turn_budget.budget_for(["turns:150"])[1])
        self.assertIn("size:M", turn_budget.budget_for(["size:M"])[1])

    def test_the_note_survives_the_shell_string_the_workflow_puts_it_in(self):
        """The live seam, reproduced: `echo "…$NOTE…"` is what agent-task.yml
        does. Revert the fix and this goes red with the exact text that
        reached the card."""
        for name, labels in NOTE_BRANCHES.items():
            with self.subTest(branch=name):
                _, why = turn_budget.budget_for(labels)
                echoed = subprocess.run(
                    ["bash", "-c", f'echo "{why}"'],
                    capture_output=True, text=True,
                ).stdout.strip()
                self.assertEqual(why, echoed)

    def test_no_branch_returns_a_character_the_shell_string_would_act_on(self):
        """The backtick is one of four. Inside double quotes `$` opens an
        expansion, `"` closes the string and `\\` escapes what follows — and
        the note passes through GitHub's textual substitution BEFORE bash
        parses the line, so every one of them is syntax rather than text."""
        for name, labels in NOTE_BRANCHES.items():
            with self.subTest(branch=name):
                _, why = turn_budget.budget_for(labels)
                for hazard in "`$\"\\":
                    self.assertNotIn(hazard, why,
                                     f"the {name} note carries {hazard!r}")

    def test_a_label_cannot_run_a_command_through_the_note(self):
        """The proof, not the proxy. A label value chosen to write a file runs
        through the exact seam the workflow uses — `echo "<note>"` — and the
        file must not be there afterwards. Revert the escaping and this test
        finds the canary on disk."""
        with tempfile.TemporaryDirectory() as td:
            # A canary PER case: one shared path would let the first case's
            # file stand in for the third's and report a hole that case never
            # actually opened.
            for n, shape in enumerate(("turns:1`touch {c}`",
                                       "turns:1$(touch {c})",
                                       'turns:1"; touch {c}; echo "')):
                canary = Path(td) / f"pwned-{n}"
                label = shape.format(c=canary)
                with self.subTest(label=label):
                    _, why = turn_budget.budget_for([label])
                    subprocess.run(["bash", "-c", f'echo "{why}"'],
                                   capture_output=True, text=True)
                    self.assertFalse(
                        canary.exists(),
                        f"{label!r} executed a command through the note")

    def test_a_defanged_label_is_still_recognisable_in_the_note(self):
        """Escaping must not swallow the label. A human reading the heartbeat
        has to be able to see WHICH label they mistyped — the whole reason the
        note names the refused value at all. The hazard is neutered in place,
        so the rest of the value stays legible beside it."""
        _, why = turn_budget.budget_for(["turns:1`id`"])
        self.assertIn("turns:1", why)
        self.assertIn("id", why)
        self.assertIn("is not a number and was ignored", why)

    def test_a_note_is_always_a_single_line(self):
        """`echo "turns_why=$TURNS_WHY" >> "$GITHUB_OUTPUT"` is one line per
        output. A newline inside a label value would split the assignment and
        write the rest of the note as a second, forged output key."""
        _, why = turn_budget.budget_for(["turns:1\nturns=999\n"])
        self.assertNotIn("\n", why)
        self.assertNotIn("\r", why)

    def test_safe_for_note_leaves_ordinary_text_alone(self):
        """The escaping is not allowed to cost the notes their prose — the
        em-dash, the colons and the quotes the notes already use survive."""
        plain = "turn budget 400: the default — this card carries no 'turns:'"
        self.assertEqual(plain, turn_budget.safe_for_note(plain))


# --------------------------------------------------------------------------- #
# 7 — decide_by: the turn the agent must have decided by (DRE-4361)            #
# --------------------------------------------------------------------------- #

class DecideByTest(unittest.TestCase):
    """At 400 turns the ceiling stops being the thing that catches a lost
    agent, so the checkpoint has to be named instead: a fifth of the way in,
    the agent must have decided to continue or to hand back."""

    def test_every_rung_has_its_checkpoint(self):
        self.assertEqual(80, turn_budget.decide_by(400))
        self.assertEqual(50, turn_budget.decide_by(250))
        self.assertEqual(30, turn_budget.decide_by(150))

    def test_the_checkpoint_is_the_fraction_the_config_names(self):
        """The number is not a literal in the module: it is
        `decide_by_fraction` x the ceiling, and a config that moves the
        fraction moves every checkpoint with it."""
        cfg = dict(turn_budget.load_config(), decide_by_fraction=0.5)
        self.assertEqual(200, turn_budget.decide_by(400, cfg))
        self.assertEqual(75, turn_budget.decide_by(150, cfg))

    def test_it_rounds_DOWN_so_the_checkpoint_is_never_past_the_fraction(self):
        self.assertEqual(18, turn_budget.decide_by(93))
        self.assertEqual(20, turn_budget.decide_by(101))

    def test_it_never_falls_below_ten_turns(self):
        """A fifth of a tiny ceiling is a checkpoint before the agent has read
        anything — it would hand back every card it was given."""
        self.assertEqual(10, turn_budget.decide_by(40))
        self.assertEqual(10, turn_budget.decide_by(1))
        self.assertEqual(10, turn_budget.decide_by(0))

    def test_it_never_raises_on_a_value_it_cannot_read(self):
        """Same direction as everything else in this module: a checkpoint we
        cannot compute costs a run its checkpoint, never its run."""
        for bad in (None, "", "abc", []):
            with self.subTest(bad=bad):
                self.assertEqual(turn_budget.decide_by(turn_budget.DEFAULT_TURNS),
                                 turn_budget.decide_by(bad))

    def test_a_broken_fraction_falls_back_to_the_built_in_one(self):
        cfg = dict(turn_budget.load_config(), decide_by_fraction="a fifth")
        self.assertEqual(80, turn_budget.decide_by(400, cfg))


class DecideByCliTest(unittest.TestCase):
    """`turn_budget.py decide-by <turns>` — the seam DRE-4370 reads. STDOUT is
    the number alone, the same discipline `select` keeps."""

    def _decide_by(self, *args):
        return subprocess.run(
            [sys.executable, str(SCRIPTS / "turn_budget.py"), "decide-by", *args],
            capture_output=True, text=True,
        )

    def test_stdout_is_only_the_number(self):
        p = self._decide_by("400")
        self.assertEqual(0, p.returncode, p.stderr)
        self.assertEqual("80", p.stdout.strip())
        self.assertEqual("80\n", p.stdout)

    def test_the_other_rungs_through_the_same_seam(self):
        self.assertEqual("50", self._decide_by("250").stdout.strip())
        self.assertEqual("30", self._decide_by("150").stdout.strip())

    def test_no_argument_is_a_usage_error_and_prints_no_number(self):
        p = self._decide_by()
        self.assertEqual(2, p.returncode)
        self.assertEqual("", p.stdout.strip())


class StandardIsCurrentTest(unittest.TestCase):
    """A change that contradicts a document updates that document in the same
    PR. `standards/card-quality.md` told every reader that a second turn-cap
    park IS the signal to split — which is now only one of its two answers."""

    def test_the_split_standard_names_the_budget_answer(self):
        text = (ROOT / "standards" / "card-quality.md").read_text()
        self.assertIn("turns:", text)
        self.assertIn(BUDGET_PHRASE, text)

    def _turn_cap_sections(self) -> str:
        """The two turn-cap subsections, from the first one's heading to the
        `### How to split` heading that follows them, line wrapping collapsed."""
        text = (ROOT / "standards" / "card-quality.md").read_text()
        start = text.index("### A turn-cap death is read")
        end = text.index("### How to split", start)
        return " ".join(text[start:end].split())

    def test_the_standard_describes_the_reading_dre_4366_made(self):
        """The first death is READ: past implementation green it is retried
        once at the same budget, before it the card goes to Planning."""
        section = self._turn_cap_sections()
        self.assertIn("implementation green", section)
        self.assertIn("same budget", section)
        self.assertIn("Planning", section)
        self.assertIn(dead_run.REPLAN_MARK, section)
        self.assertIn(SIZE_PHRASE, section)

    def test_the_standard_no_longer_says_every_second_death_parks(self):
        section = self._turn_cap_sections()
        self.assertNotIn("the second death parks it in `Backlog`", section)
        self.assertNotIn("names the label to apply", section)


if __name__ == "__main__":
    unittest.main()
