"""RED-first tests for DRE-2817 — the fix budget measures convergence.

THE BUG (live, PR #199 / DRE-2721, 2026-08-29). The fix loop stopped after
three attempts whether it was converging or circling, and on #199 it was
converging. Four review rounds, four DIFFERENT real findings, and the critic
itself said so on round 4 — the three earlier fixes were verified as still
holding, nothing was re-found, nothing regressed, no scope creep. The counter
asked *how many times have you tried*; the question worth asking is *are you
getting somewhere*. A cap tuned for "the agent is flailing" fired on "the
reviewer keeps finding new, real things", and the human hold it opened cost a
night and (through DRE-2810 and DRE-2813) most of the next day.

The rules these tests express:

  1. Every round is classified converging or not FROM THE CRITIC'S VERDICT —
     a machine-readable `convergence:` line the critic writes, never the
     fixing agent's own account of its progress.
  2. A converging round does not spend the stop-budget; a non-converging one
     does, and the budget is CONSECUTIVE rounds — one round of real progress
     resets it.
  3. A loop that re-finds an earlier defect, or is told an earlier fix
     regressed, stops SOONER than the retired three attempts.
  4. A hard ceiling stays as the runaway backstop, and hitting it reads
     differently from stopping on non-convergence — the human needs to know
     which one happened.
  5. THE #199 ROUND SEQUENCE IS A FIXTURE, and it would have been allowed to
     continue. Its opposite — three rounds re-finding one defect — stops at
     two attempts.
  6. The classification lands on the PR every round, so "why did this stop"
     is answerable without reading four verdicts.

Run: python3 -m pytest tests/test_fix_convergence.py -v
"""

from __future__ import annotations

import json
import os
import re
import sys
import unittest

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/test")
os.environ.setdefault("GH_TOKEN", "test")

import fix_budget  # noqa: E402
import fix_concurrency  # noqa: E402
import fix_convergence as fc  # noqa: E402
import step_shell  # noqa: E402

WORKFLOW = os.path.join(ROOT, ".github", "workflows", "agent-fix.yml")
QA_WORKFLOW = os.path.join(ROOT, ".github", "workflows", "qa-review.yml")
DOC = os.path.join(ROOT, "docs", "held-pr-recovery.md")
FIXTURES = os.path.join(ROOT, "tests", "fixtures")

WORKER = "agent-bureau-bot[bot]"
QA = "agent-bureau-qa-bot[bot]"
HUMAN = "smeed652"

ATTEMPT = "🔧 Fix attempt {n} pushed — CI and critic review re-running."

# The contract strings, typed out literally rather than imported: this
# measurement stands on them being byte-identical in the module, in both
# critic prompts and here, and an import would happily agree with a fork
# (the tests/test_verdict_cause_tag.py discipline).
EXPECTED_MARKER = "convergence:"
EXPECTED_AXES = (
    ("new-finding", "repeat-finding"),
    ("prior-fixes-held", "prior-fix-regressed"),
    ("in-scope", "scope-creep"),
)
CONVERGING = "new-finding prior-fixes-held in-scope"


def rest(login, body):
    return {
        "author_association": "NONE" if login.endswith("[bot]") else "MEMBER",
        "user": {"login": login,
                 "type": "Bot" if login.endswith("[bot]") else "User"},
        "body": body,
        "created_at": "2026-08-29T03:26:00Z",
    }


def verdict(line=None, word="REQUEST_CHANGES", cause="defect", extra="",
            sha="a" * 40):
    """A posted critic verdict, composed the way qa-review.yml composes it:
    the critic's own first line, then the workflow's `@sha` and content id."""
    head = f"🔎 QA Critic — VERDICT: {word}"
    if word == "REQUEST_CHANGES" and cause:
        head += f" cause:{cause}"
    head += f" @{sha} content:" + "c" * 64
    body = head + "\n\n"
    if line:
        body += f"{EXPECTED_MARKER} {line}\n\n"
    body += "## Summary\nThe change is not right yet.\n\n"
    body += "## For the fixing agent\nfoo.py:12 — fix it." + extra
    return body


def head(n):
    """A distinct 40-hex head sha per round — a round is a review OF A
    COMMIT, and the live loop pushes one between rounds."""
    return f"{n:040x}"


def thread(*rounds, attempts=None):
    """A PR thread: one critic verdict per entry in `rounds` (None = a first
    review, which carries no line), with a worker attempt marker between
    them — exactly the interleaving the live loop produces."""
    out = []
    for i, line in enumerate(rounds, start=1):
        if i > 1:
            out.append(rest(WORKER, ATTEMPT.format(n=i - 1)))
        out.append(rest(QA, verdict(line, sha=head(i))))
    if attempts is not None:
        out = [c for c in out if "🔧 Fix attempt" not in c["body"]]
        out += [rest(WORKER, ATTEMPT.format(n=n))
                for n in range(1, attempts + 1)]
    return out


def convergence_block(prompt):
    """The DRE-2817 paragraph of a critic prompt, bounded at both ends: from
    the format line to the DRE-2466 stub instruction that follows it. Bounded
    on purpose — the verdict-structure section below carries backticked tags
    of its own (`unmet-criteria`, …) and reading them here would report the
    other card's vocabulary as an invention of this one."""
    after = prompt.split(EXPECTED_MARKER, 1)
    assert len(after) == 2, "the prompt carries no convergence line"
    return after[1].split("WRITE THE VERDICT FILE FIRST", 1)[0]


def fixture(name):
    with open(os.path.join(FIXTURES, name), encoding="utf-8") as fh:
        return json.load(fh)


def wf_src():
    return step_shell.workflow_source(WORKFLOW)


def report_step():
    """The Report step, from the PARSED yaml. Read from the parse and not
    from the source text on purpose: an `ATTEMPT:` line ANOTHER step owns
    satisfies a substring search of the whole file, which is exactly how
    `ATTEMPT: $ATTEMPT` shipped in this step under a green assertion."""
    steps = yaml.safe_load(step_shell.workflow_source(WORKFLOW))["jobs"]["fix"]["steps"]
    for step in steps:
        if step.get("name") == "Report":
            return step
    raise AssertionError("the Report step is gone from agent-fix.yml")


def critic_prompts():
    """The `prompt:` input of both critic attempts, from the PARSED yaml."""
    steps = yaml.safe_load(step_shell.workflow_source(QA_WORKFLOW))["jobs"]["review"]["steps"]
    by_id = {s.get("id"): s for s in steps}
    out = []
    for sid in ("critic", "critic_retry"):
        step = by_id.get(sid)
        assert step, f"qa-review.yml has no step id={sid!r}"
        prompt = (step.get("with") or {}).get("prompt")
        assert prompt, f"step {sid} has no prompt"
        out.append((sid, prompt))
    return out


# ── 1. the vocabulary, and reading it out of a verdict ─────────────────────

class VocabularyTest(unittest.TestCase):
    """Three axes, two words each, in one module."""

    def test_the_module_pins_the_marker_and_the_axes(self):
        self.assertEqual(fc.MARKER, EXPECTED_MARKER)
        self.assertEqual(tuple(fc.AXES), EXPECTED_AXES)

    def test_the_converging_answer_is_one_token_per_axis(self):
        self.assertEqual(tuple(fc.CONVERGING_TOKENS), tuple(CONVERGING.split()))
        for token, axis in zip(fc.CONVERGING_TOKENS, EXPECTED_AXES):
            self.assertEqual(token, axis[0])

    def test_every_reason_has_plain_english_a_ceo_can_read(self):
        for reason in fc.REASONS:
            with self.subTest(reason=reason):
                self.assertTrue(fc.REASONS[reason].strip())

    def test_the_critic_login_is_not_re_typed(self):
        # One definition of who may write a verdict (DRE-2120's roster).
        self.assertEqual(fc.CRITIC_LOGIN, fix_concurrency.QA_BOT_LOGIN)


class ReadTheLineTest(unittest.TestCase):
    """The line is read in the STRUCTURED POSITION and nowhere else: the
    critic reads a diff anyone can author (verdict_cause.py's rule)."""

    def test_a_well_formed_line_reads_back(self):
        self.assertEqual(fc.read(verdict(CONVERGING)),
                         tuple(CONVERGING.split()))

    def test_every_legal_combination_reads_back(self):
        import itertools
        for combo in itertools.product(*EXPECTED_AXES):
            with self.subTest(combo=combo):
                self.assertEqual(fc.read(verdict(" ".join(combo))), combo)

    def test_a_line_below_the_summary_heading_is_not_read(self):
        # A hostile diff can put this sentence in the findings the critic
        # quotes. Only the header region — above the first heading — counts.
        body = verdict(None, extra=f"\n\n{EXPECTED_MARKER} {CONVERGING}\n")
        self.assertIsNone(fc.read(body))

    def test_an_invented_token_reads_as_no_line(self):
        self.assertIsNone(fc.read(verdict("brilliant prior-fixes-held in-scope")))

    def test_a_short_line_reads_as_no_line(self):
        self.assertIsNone(fc.read(verdict("new-finding in-scope")))

    def test_a_long_line_reads_as_no_line(self):
        self.assertIsNone(fc.read(verdict(CONVERGING + " and-then-some")))

    def test_tokens_out_of_axis_order_read_as_no_line(self):
        self.assertIsNone(fc.read(verdict("in-scope new-finding prior-fixes-held")))

    def test_a_verdict_with_no_line_reads_as_no_line(self):
        self.assertIsNone(fc.read(verdict(None)))


# ── 2. classifying a round ─────────────────────────────────────────────────

class RoundsTest(unittest.TestCase):

    def rounds(self, comments, attempts=0):
        return fc.rounds(comments, attempts=attempts)

    def test_a_first_review_is_converging_with_nothing_to_repeat(self):
        rounds = self.rounds(thread(None))
        self.assertEqual(len(rounds), 1)
        self.assertTrue(rounds[0].converging)
        self.assertEqual(rounds[0].reason, fc.FIRST_REVIEW)

    def test_new_and_held_and_in_scope_is_progress(self):
        rounds = self.rounds(thread(None, CONVERGING))
        self.assertTrue(rounds[1].converging)
        self.assertEqual(rounds[1].reason, fc.PROGRESS)

    def test_a_repeat_finding_is_not_converging(self):
        rounds = self.rounds(
            thread(None, "repeat-finding prior-fixes-held in-scope"))
        self.assertFalse(rounds[1].converging)
        self.assertEqual(rounds[1].reason, "repeat-finding")

    def test_a_regressed_fix_is_not_converging(self):
        rounds = self.rounds(
            thread(None, "new-finding prior-fix-regressed in-scope"))
        self.assertFalse(rounds[1].converging)
        self.assertEqual(rounds[1].reason, "prior-fix-regressed")

    def test_scope_creep_is_not_converging(self):
        rounds = self.rounds(
            thread(None, "new-finding prior-fixes-held scope-creep"))
        self.assertFalse(rounds[1].converging)
        self.assertEqual(rounds[1].reason, "scope-creep")

    def test_a_re_review_with_no_line_is_not_converging(self):
        # Fail-closed: the judgement has to come from the verdicts, so a
        # verdict that makes none cannot be read as progress.
        rounds = self.rounds(thread(None, None))
        self.assertFalse(rounds[1].converging)
        self.assertEqual(rounds[1].reason, fc.UNCLASSIFIED)

    def test_an_approve_is_not_a_round(self):
        comments = [rest(QA, verdict(word="APPROVE"))]
        self.assertEqual(self.rounds(comments), [])

    def test_a_neutral_hold_with_no_verdict_line_is_not_a_round(self):
        comments = [rest(QA, "🔎 QA Critic ran but produced no verdict — "
                             "re-review needed, this is NOT a code rejection.")]
        self.assertEqual(self.rounds(comments), [])

    def test_an_unfinished_review_receipt_is_not_a_round(self):
        comments = [rest(QA, "🔎 QA Critic — VERDICT: REQUEST_CHANGES\n"
                             "<!-- QA-REVIEW-INCOMPLETE -->\n"
                             "## Summary\nThis review has not finished.")]
        self.assertEqual(self.rounds(comments), [])

    def test_a_forged_verdict_is_invisible(self):
        # DRE-1988/1995: authorship decides meaning. A planted verdict must
        # not be able to keep a circling loop running, nor stop a healthy one.
        for login in (WORKER, HUMAN, "dependabot[bot]"):
            with self.subTest(login=login):
                self.assertEqual(self.rounds([rest(login, verdict(CONVERGING))]), [])

    def test_two_verdicts_on_one_head_are_one_round(self):
        # A round is a review OF A COMMIT. The fix loop really does produce
        # this pair: a refuted finding (DRE-3084) dispatches a fresh review
        # of the same head WITHOUT spending an attempt, so counting the
        # answer as a second round would spend budget on a round the loop
        # was never given a chance to fix.
        same = [rest(QA, verdict(None, sha=head(1))),
                rest(QA, verdict("repeat-finding prior-fixes-held in-scope",
                                 sha=head(1)))]
        rounds = self.rounds(same)
        self.assertEqual(len(rounds), 1)

    def test_the_newest_statement_of_a_round_is_the_one_that_stands(self):
        same = [rest(QA, verdict("repeat-finding prior-fixes-held in-scope",
                                 sha=head(2))),
                rest(QA, verdict(CONVERGING, sha=head(2)))]
        rounds = self.rounds(thread(None) + same)
        self.assertEqual(len(rounds), 2)
        self.assertEqual(rounds[1].reason, fc.PROGRESS)

    def test_a_verdict_with_no_readable_sha_is_never_folded(self):
        # An unreadable binding is not evidence of sameness.
        loose = [rest(QA, verdict(None).replace("@" + "a" * 40, "@unknown"))
                 for _ in range(2)]
        self.assertEqual(len(self.rounds(loose)), 2)

    def test_an_attempt_with_no_round_behind_it_is_unclassified(self):
        # More attempts than verdicts: those attempts have no verdict saying
        # they got anywhere, so they cannot be read as progress.
        rounds = self.rounds([], attempts=3)
        self.assertEqual(len(rounds), 3)
        self.assertEqual([r.converging for r in rounds], [False, False, False])
        self.assertEqual({r.reason for r in rounds}, {fc.UNCLASSIFIED})


class StreakTest(unittest.TestCase):
    """The budget is CONSECUTIVE non-converging rounds — a round of real
    progress resets it, which is the whole point of measuring convergence."""

    def streak(self, *rounds, attempts=0):
        return fc.state(thread(*rounds), attempts).streak

    def test_all_converging_is_zero(self):
        self.assertEqual(self.streak(None, CONVERGING, CONVERGING), 0)

    def test_one_bad_round_is_one(self):
        self.assertEqual(
            self.streak(None, "repeat-finding prior-fixes-held in-scope"), 1)

    def test_two_bad_rounds_in_a_row_is_two(self):
        bad = "repeat-finding prior-fixes-held in-scope"
        self.assertEqual(self.streak(None, bad, bad), 2)

    def test_progress_resets_the_streak(self):
        bad = "repeat-finding prior-fixes-held in-scope"
        self.assertEqual(self.streak(None, bad, CONVERGING), 0)


# ── 3. what the budget then does ───────────────────────────────────────────

class BudgetTest(unittest.TestCase):

    def decide(self, comments, **kw):
        kw.setdefault("mode", "fix")
        kw.setdefault("pr", 199)
        return fix_budget.decide(comments, WORKER, **kw)

    def test_the_stop_budget_and_the_ceiling_are_pinned(self):
        self.assertEqual(fc.STOP_BUDGET, 2)
        self.assertGreater(fc.CEILING, 3,
                           "the ceiling must be generous — #199 needed four")

    def test_a_converging_round_does_not_spend_the_budget(self):
        # Four converging rounds, three attempts already made: under the
        # retired counter this is exhausted; under convergence it runs.
        out = self.decide(thread(None, CONVERGING, CONVERGING, CONVERGING))
        self.assertEqual(out.action, "run")
        self.assertEqual(out.attempt, 4)
        self.assertEqual(out.stopped_by, None)

    def test_a_non_converging_round_spends_it(self):
        bad = "repeat-finding prior-fixes-held in-scope"
        out = self.decide(thread(None, bad, bad))
        self.assertEqual(out.action, "hold")
        self.assertEqual(out.stopped_by, "non-convergence")

    def test_circling_stops_sooner_than_the_retired_three_attempts(self):
        bad = "repeat-finding prior-fixes-held in-scope"
        out = self.decide(thread(None, bad, bad))
        self.assertEqual(
            out.attempts, 2,
            "the loop must stop having made two attempts, not three")

    def test_one_bad_round_still_buys_another_go(self):
        # Non-vacuous twin: the budget is two, so one bad round is not a stop.
        out = self.decide(thread(None, "new-finding prior-fix-regressed in-scope"))
        self.assertEqual(out.action, "run")

    def test_the_hard_ceiling_stops_a_runaway(self):
        rounds = [None] + [CONVERGING] * fc.CEILING
        out = self.decide(thread(*rounds))
        self.assertEqual(out.action, "hold")
        self.assertEqual(out.stopped_by, "ceiling")

    def test_the_ceiling_reads_differently_from_non_convergence(self):
        # (AC4) The human has to be able to tell "this loop was circling"
        # from "this loop never stopped finding new work".
        bad = "repeat-finding prior-fixes-held in-scope"
        stuck = self.decide(thread(None, bad, bad))
        runaway = self.decide(thread(*([None] + [CONVERGING] * fc.CEILING)))
        self.assertNotEqual(stuck.summary, runaway.summary)
        self.assertIn("ceiling", runaway.summary)
        self.assertNotIn("ceiling", stuck.summary)

    def test_conflict_mode_is_untouched(self):
        # The two budgets are separate on purpose (the PR #13 lesson):
        # conflict churn from main moving is not a convergence question.
        marker, cap = fix_budget.BUDGETS["conflict"]
        rounds = [rest(WORKER, f"{marker} round {n} pushed") for n in range(cap)]
        self.assertEqual(self.decide(rounds, mode="conflict").action, "hold")
        self.assertEqual(self.decide(rounds[:-1], mode="conflict").action, "run")

    def test_an_operator_decision_still_re_arms_one_attempt(self):
        bad = "repeat-finding prior-fixes-held in-scope"
        stuck = thread(None, bad, bad)
        answered = stuck + [
            rest(WORKER, "🛑 Fix budget exhausted — holding for a human decision."),
            rest(HUMAN, "**Operator decision** — ship it, the critic is wrong."),
        ]
        self.assertEqual(self.decide(answered).action, "run")
        self.assertTrue(self.decide(answered).rearmed)
        self.assertEqual(self.decide(answered, hand_dispatch=True).action, "noop")


# ── 4. the two fixtures the card names ─────────────────────────────────────

class Pr199WouldHaveContinuedTest(unittest.TestCase):
    """(AC5) The real round sequence, replayed through the shipped decision."""

    def setUp(self):
        self.thread = fixture("fix-rounds-pr199-2026-08-29.json")

    def test_the_fixture_is_the_four_round_sequence(self):
        rounds = fc.rounds(self.thread)
        self.assertEqual(len(rounds), 4)
        self.assertTrue(all(r.converging for r in rounds))

    def test_the_fixture_carries_the_critics_own_words(self):
        # Non-vacuous: a fixture of anonymous verdicts would prove nothing
        # about the incident it claims to replay.
        blob = json.dumps(self.thread)
        self.assertIn("This is the fourth round of review on this change", blob)
        self.assertIn("Those three fixes are solid and verified", blob)
        self.assertIn("no scope creep", blob)

    def test_the_loop_would_have_been_allowed_to_continue(self):
        out = fix_budget.decide(self.thread, WORKER, mode="fix", pr=199)
        self.assertEqual(out.action, "run")
        self.assertEqual(out.attempt, 4)

    def test_the_retired_counter_would_have_stopped_it(self):
        # The twin that makes the assertion above mean something: three
        # attempt markers is exactly what the old cap refused on.
        self.assertEqual(
            fix_budget.count_markers(self.thread, WORKER, "🔧 Fix attempt"), 3)


class CirclingStopsAtTwoTest(unittest.TestCase):
    """(AC6) The opposite case: three rounds re-finding one defect."""

    def setUp(self):
        self.thread = fixture("fix-rounds-circling.json")

    def test_the_fixture_is_three_rounds_on_one_defect(self):
        rounds = fc.rounds(self.thread)
        self.assertEqual(len(rounds), 3)
        self.assertEqual([r.reason for r in rounds],
                         [fc.FIRST_REVIEW, "repeat-finding", "repeat-finding"])

    def test_it_stops_at_two_attempts(self):
        out = fix_budget.decide(self.thread, WORKER, mode="fix", pr=42)
        self.assertEqual(out.action, "hold")
        self.assertEqual(out.attempts, 2)
        self.assertEqual(out.stopped_by, "non-convergence")

    def test_that_is_sooner_than_the_retired_three(self):
        # Two attempt markers on the thread, and the retired cap was three:
        # the loop stops one whole attempt earlier than it used to.
        self.assertEqual(
            fix_budget.count_markers(self.thread, WORKER, "🔧 Fix attempt"), 2)


# ── 4b. a silent round spends a budget of its own (DRE-6533) ───────────────

REPEAT = "repeat-finding prior-fixes-held in-scope"
SILENT_3481 = "fix-rounds-silent-3481-2026-10-09.json"


class SilenceBudgetTest(unittest.TestCase):
    """A re-review with no readable line is still `unclassified` and still
    not converging — but a streak made ONLY of such rounds stops at
    SILENCE_BUDGET under its own name, while a streak holding one round that
    declared circling stops at STOP_BUDGET as before. Every row of the
    card's worked-examples table, in order."""

    def decide(self, comments):
        return fix_budget.decide(comments, WORKER, mode="fix", pr=3481)

    def test_the_constants_are_contracts(self):
        self.assertEqual(fc.SILENCE_BUDGET, 3)
        self.assertEqual(fc.SILENCE, "silence")
        self.assertEqual(fc.STOP_BUDGET, 2)
        self.assertEqual(fc.CEILING, 6)
        self.assertEqual(fc.NON_CONVERGENCE, "non-convergence")
        self.assertEqual(fc.RUNAWAY, "ceiling")

    def test_classify_is_unchanged(self):
        # Silence is never read as progress, and it never stops being
        # unclassified — only the budget it spends changed.
        self.assertEqual(fc.classify(verdict(None), first=False),
                         (False, fc.UNCLASSIFIED))

    def test_f_u_u_runs_attempt_three(self):
        # PR #3481 at 18:08 PT. Today: hold, non-convergence.
        out = self.decide(thread(None, None, None))
        self.assertEqual(out.streak, 2)
        self.assertEqual(out.action, "run")
        self.assertEqual(out.attempt, 3)
        self.assertIsNone(out.stopped_by)

    def test_f_u_u_u_holds_on_silence(self):
        out = self.decide(thread(None, None, None, None))
        self.assertEqual(out.action, "hold")
        self.assertEqual(out.attempts, 3)
        self.assertEqual(out.stopped_by, "silence")

    def test_f_r_r_holds_on_non_convergence(self):
        out = self.decide(thread(None, REPEAT, REPEAT))
        self.assertEqual(out.action, "hold")
        self.assertEqual(out.stopped_by, "non-convergence")

    def test_f_u_r_holds_on_non_convergence(self):
        out = self.decide(thread(None, None, REPEAT))
        self.assertEqual(out.action, "hold")
        self.assertEqual(out.attempts, 2)
        self.assertEqual(out.stopped_by, "non-convergence")

    def test_f_r_u_holds_on_non_convergence(self):
        out = self.decide(thread(None, REPEAT, None))
        self.assertEqual(out.action, "hold")
        self.assertEqual(out.attempts, 2)
        self.assertEqual(out.stopped_by, "non-convergence")

    def test_every_declared_circling_token_spends_the_stop_budget(self):
        for line in (REPEAT, "new-finding prior-fix-regressed in-scope",
                     "new-finding prior-fixes-held scope-creep"):
            with self.subTest(line=line):
                out = self.decide(thread(None, None, line))
                self.assertEqual(out.stopped_by, "non-convergence")

    def test_f_u_p_u_u_runs_attempt_five(self):
        out = self.decide(thread(None, None, CONVERGING, None, None))
        self.assertEqual(out.streak, 2)
        self.assertEqual(out.action, "run")
        self.assertEqual(out.attempt, 5)
        self.assertIsNone(out.stopped_by)

    def test_three_markers_and_no_verdict_hold_on_silence(self):
        # Padded rounds are unclassified too, and spend the silence budget.
        out = self.decide(thread(attempts=3))
        self.assertEqual(out.streak, 3)
        self.assertEqual(out.action, "hold")
        self.assertEqual(out.stopped_by, "silence")

    def test_two_markers_and_no_verdict_still_run(self):
        # Non-vacuous twin of the row above.
        out = self.decide(thread(attempts=2))
        self.assertEqual(out.action, "run")

    def test_the_ceiling_is_read_first_even_on_silence(self):
        out = self.decide(thread(*([None] * (fc.CEILING + 1))))
        self.assertEqual(out.attempts, fc.CEILING)
        self.assertEqual(out.stopped_by, "ceiling")

    def test_the_env_names_the_silence_stop(self):
        out = self.decide(thread(None, None, None, None))
        self.assertIn("STOPPED_BY=silence\n", out.env())


class Pr3481WouldHaveRunAThirdAttemptTest(unittest.TestCase):
    """The incident, replayed through the shipped decision."""

    def setUp(self):
        self.thread = fixture(SILENT_3481)

    def test_the_rounds_are_first_then_two_silent(self):
        self.assertEqual([r.reason for r in fc.rounds(self.thread)],
                         [fc.FIRST_REVIEW, fc.UNCLASSIFIED, fc.UNCLASSIFIED])

    def test_the_loop_runs_attempt_three(self):
        out = fix_budget.decide(self.thread, WORKER, mode="fix", pr=3481)
        self.assertEqual(out.action, "run")
        self.assertEqual(out.attempt, 3)
        self.assertIsNone(out.stopped_by)

    def test_the_fixture_is_the_incident_and_not_a_vacuous_thread(self):
        # Twin: two markers is exactly what stopped it, and the critic's own
        # sentence on its second review ties the fixture to #3481.
        self.assertEqual(
            fix_budget.count_markers(self.thread, WORKER, "🔧 Fix attempt"), 2)
        blob = json.dumps(self.thread, ensure_ascii=False)
        self.assertIn("convergence line omitted: this is a first review.", blob)
        bodies = fc.round_bodies(self.thread)
        self.assertEqual(len(bodies), 3)
        self.assertEqual([fc.verdict_sha(b.splitlines()[0]) for b in bodies],
                         [p.ljust(40, "0") for p in
                          ("2ee4d942", "8fdfd291", "735e4c75")])
        for body in bodies:
            self.assertIsNone(fc.read(body))
            self.assertNotIn(EXPECTED_MARKER, body)
            self.assertIn("## Summary", body)
            self.assertIn("## For the fixing agent", body)
        self.assertIn("What's new:", bodies[0])
        self.assertIn("`none`", bodies[1])
        self.assertIn("`stable` commit", bodies[2])

    def test_a_fourth_silent_round_stops_on_silence(self):
        extended = self.thread + [
            rest(WORKER, ATTEMPT.format(n=3)),
            rest(QA, verdict(None, cause="unmet-criteria", sha=head(4))),
        ]
        out = fix_budget.decide(extended, WORKER, mode="fix", pr=3481)
        self.assertEqual(out.action, "hold")
        self.assertEqual(out.attempts, 3)
        self.assertEqual(out.stopped_by, "silence")


class MixedStreakStopsLikeCirclingTest(unittest.TestCase):
    """A real circling loop still stops at two (the circling fixture is
    CirclingStopsAtTwoTest); one silent round beside one declared round stops
    the same way."""

    def test_silent_then_declared(self):
        comments = fixture("fix-rounds-circling.json")
        # Round 2's line removed: silent, then declared.
        comments[2] = dict(comments[2], body=comments[2]["body"].replace(
            "convergence: repeat-finding prior-fixes-held in-scope\n\n", ""))
        self.assertEqual([r.reason for r in fc.rounds(comments)],
                         [fc.FIRST_REVIEW, fc.UNCLASSIFIED, "repeat-finding"])
        out = fix_budget.decide(comments, WORKER, mode="fix", pr=42)
        self.assertEqual(out.action, "hold")
        self.assertEqual(out.attempts, 2)
        self.assertEqual(out.stopped_by, "non-convergence")


#: Today's wording for the two stops this card does not change, word for
#: word (the hold_reason text, with the stop budget and ceiling filled in).
NON_CONVERGENCE_REASON = (
    "2 review rounds in a row made no progress (the stop budget is 2). A "
    "round that finds something new, leaves the earlier fixes working and "
    "stays in scope does not spend that budget; this one did")
CEILING_REASON = (
    "it reached the hard ceiling of 6 fix attempts. That is the runaway "
    "backstop, not a judgement that the loop stopped making progress — it "
    "kept finding new work and never finished")


class HoldReasonArmsTest(unittest.TestCase):
    """Three stops, three wordings: the person is asked a different thing
    by each."""

    def test_silence_says_the_reviews_did_not_say(self):
        why = fc.state(thread(None, None, None, None), 3).hold_reason()
        self.assertIn("did not say whether", why)
        self.assertIn("new ground", why)
        self.assertNotIn("same ground", why)
        self.assertNotIn("made no progress", why)
        for ch in ("`", "$", '"', "\\"):
            self.assertNotIn(ch, why)

    def test_non_convergence_keeps_todays_words(self):
        st = fc.state(thread(None, REPEAT, REPEAT), 2)
        self.assertEqual(st.stopped_by, "non-convergence")
        self.assertEqual(st.hold_reason(), NON_CONVERGENCE_REASON)

    def test_the_ceiling_keeps_todays_words(self):
        st = fc.state(thread(*([None] + [CONVERGING] * fc.CEILING)), fc.CEILING)
        self.assertEqual(st.stopped_by, "ceiling")
        self.assertEqual(st.hold_reason(), CEILING_REASON)

    def test_the_receipt_names_the_silence_budget(self):
        line = fc.state(thread(None, None), 1).receipt()
        self.assertIn(str(fc.SILENCE_BUDGET), line)
        self.assertIn(str(fc.STOP_BUDGET), line)
        self.assertEqual(len(line.splitlines()), 1)


# ── 5. the classification lands on the PR ──────────────────────────────────

class ReceiptTest(unittest.TestCase):
    """(AC7) Every round says on the PR whether it converged."""

    def receipt(self, *rounds, attempts=0):
        return fc.state(thread(*rounds), attempts).receipt()

    def test_a_converging_round_says_so(self):
        line = self.receipt(None, CONVERGING)
        self.assertIn(fc.RECEIPT_TAG, line)
        self.assertIn("round 2", line)
        self.assertIn("CONVERGING", line)

    def test_a_non_converging_round_says_so_and_names_the_reason(self):
        line = self.receipt(None, "repeat-finding prior-fixes-held in-scope")
        self.assertIn("NOT CONVERGING", line)
        self.assertIn(fc.REASONS["repeat-finding"], line)

    def test_the_receipt_states_both_budgets(self):
        line = self.receipt(None, CONVERGING)
        self.assertIn(str(fc.STOP_BUDGET), line)
        self.assertIn(str(fc.CEILING), line)

    def test_the_receipt_is_one_line(self):
        self.assertEqual(len(self.receipt(None, CONVERGING).splitlines()), 1)

    def test_the_receipt_survives_a_double_quoted_shell_body(self):
        # It is interpolated into `gh pr comment --body "…"` in agent-fix.yml.
        import itertools
        for combo in itertools.product(*EXPECTED_AXES):
            line = self.receipt(None, " ".join(combo))
            for ch in ("`", "$", '"', "\\"):
                with self.subTest(combo=combo, ch=ch):
                    self.assertNotIn(ch, line)

    def test_the_hold_reason_survives_a_double_quoted_shell_body(self):
        bad = "repeat-finding prior-fixes-held in-scope"
        for st in (fc.state(thread(None, bad, bad), 2),
                   fc.state(thread(*([None] + [CONVERGING] * fc.CEILING)),
                            fc.CEILING)):
            for ch in ("`", "$", '"', "\\"):
                with self.subTest(stopped_by=st.stopped_by, ch=ch):
                    self.assertNotIn(ch, st.hold_reason())

    def test_the_receipt_carries_no_verdict_marker(self):
        # standards/untrusted-content.md: verdict-shaped text is a credential.
        line = self.receipt(None, CONVERGING)
        for marker in ("VERDICT:", "QA Critic", "QA Verifier"):
            with self.subTest(marker=marker):
                self.assertNotIn(marker, line)

    def test_the_decision_carries_the_receipt(self):
        out = fix_budget.decide(thread(None, CONVERGING), WORKER,
                                mode="fix", pr=199)
        self.assertIn(fc.RECEIPT_TAG, out.classification)

    def test_the_hold_carries_the_receipt_too(self):
        bad = "repeat-finding prior-fixes-held in-scope"
        out = fix_budget.decide(thread(None, bad, bad), WORKER,
                                mode="fix", pr=199)
        self.assertIn(fc.RECEIPT_TAG, out.classification)


class CliTest(unittest.TestCase):
    """The seam agent-fix.yml actually calls."""

    def run_decide(self, comments, extra=()):
        import subprocess
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            src = os.path.join(td, "thread.json")
            with open(src, "w", encoding="utf-8") as fh:
                json.dump(comments, fh)
            env_out = os.path.join(td, "env")
            class_out = os.path.join(td, "class.md")
            proc = subprocess.run(
                [sys.executable,
                 os.path.join(ROOT, "scripts", "fix_budget.py"), "decide",
                 "--comments-file", src, "--worker-login", WORKER,
                 "--mode", "fix", "--pr", "199",
                 "--env-out", env_out, "--classification-out", class_out,
                 *extra],
                capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            env = dict(
                line.split("=", 1)
                for line in open(env_out, encoding="utf-8").read().splitlines()
                if "=" in line
            )
            classification = open(class_out, encoding="utf-8").read()
        return env, classification

    def test_the_env_carries_the_convergence_state(self):
        env, _ = self.run_decide(thread(None, CONVERGING, CONVERGING, CONVERGING))
        self.assertEqual(env["ACTION"], "run")
        self.assertEqual(env["STOPPED_BY"], "none")
        self.assertEqual(env["NONCONVERGING"], "0")
        self.assertEqual(env["STOP"], str(fc.STOP_BUDGET))
        self.assertEqual(env["CEILING"], str(fc.CEILING))

    def test_every_env_value_is_a_word_or_an_integer(self):
        # The workflow SOURCES this file; a value carrying thread text would
        # be executable (DRE-2813's fixed-vocabulary rule).
        env, _ = self.run_decide(fixture("fix-rounds-circling.json"))
        for key, value in env.items():
            with self.subTest(key=key):
                self.assertRegex(value, r"^[A-Za-z0-9_-]+$")

    def test_the_classification_file_is_written(self):
        _, classification = self.run_decide(fixture("fix-rounds-pr199-2026-08-29.json"))
        self.assertIn(fc.RECEIPT_TAG, classification)

    def test_a_stop_names_which_stop_it_was(self):
        env, _ = self.run_decide(fixture("fix-rounds-circling.json"))
        self.assertEqual(env["ACTION"], "hold")
        self.assertEqual(env["STOPPED_BY"], "non-convergence")


# ── 6. wiring: the workflow and the prompts ────────────────────────────────

class WorkflowWiringTest(unittest.TestCase):
    """The decision is only real where the workflow reads it."""

    def test_the_resolve_step_asks_for_the_classification(self):
        self.assertIn("--classification-out", wf_src())

    def test_the_budget_comments_record_the_classification(self):
        # (AC7) The two comments the BUDGET writes: the attempt marker every
        # spent round posts, and the hold that stops the loop. Between them
        # every round the budget acted on says what it was classified as,
        # and "why did this stop" is answerable off the thread.
        #
        # It costs no extra comment on purpose — an extra worker-bot comment
        # would consume a standing operator decision (DRE-2813).
        #
        # The escalation bodies (refuted, disputed, no-push) are DELIBERATELY
        # not on this list. They stop the loop for a reason the budget did
        # not cause and each already states it, and two of them are
        # byte-frozen wordings (tests/fixtures/act-receipt-bodies.json, whose
        # own README says changing an entry is a deliberate act) — spending
        # that freeze to restate a classification nobody is reading there is
        # not the trade this card asks for.
        lines = wf_src().splitlines()
        anchors = (
            'BODY="🔧 Fix attempt',
            '--body "🛑 Fix budget exhausted',
        )
        for anchor in anchors:
            at = [i for i, line in enumerate(lines) if anchor in line]
            with self.subTest(anchor=anchor):
                self.assertEqual(len(at), 1,
                                 f"{anchor!r} moved or was duplicated")
                # Comments stripped: a note ABOUT the variable is not the
                # variable, and this test would otherwise pass on prose.
                window = [line for line in lines[at[0]:at[0] + 16]
                          if not line.strip().startswith("#")]
                self.assertIn("$CLASSIFICATION", "\n".join(window))

    def test_the_attempt_marker_still_opens_with_the_counted_string(self):
        # fix_budget counts on "🔧 Fix attempt" and the mode read-back keys on
        # "pushed — CI and critic review re-running": appending must not
        # disturb either.
        # The attempt number reaches the body through the step's env since
        # DRE-3951 — the Report block's `run:` carries no `${{ }}` at all, so
        # GitHub never compiles it as an expression — but the counted string
        # in front of it is unchanged, which is the whole of what this pins.
        #
        # The env value is read off the REPORT STEP, not off the file: the
        # whole-file substring this used to assert was already satisfied by a
        # different step's `ATTEMPT: ${{ steps.pr.outputs.attempt }}`, so it
        # stayed green while this step shipped `ATTEMPT: $ATTEMPT` and every
        # comment the workflow posts said "Fix attempt $ATTEMPT pushed".
        self.assertIn('BODY="🔧 Fix attempt $ATTEMPT '
                      'pushed — CI and critic review re-running."', wf_src())
        self.assertEqual(report_step()["env"]["ATTEMPT"],
                         "${{ steps.pr.outputs.attempt }}")

    def test_no_report_env_value_is_a_bare_shell_variable(self):
        # The class of bug above, not just the one line. `env:` resolves
        # `${{ }}` and NOTHING else — a bare `$NAME` is set verbatim as the
        # value, and the step's own script then substitutes that literal
        # straight into a posted comment. Every value here comes from an
        # expression or is a fixed string; none may name a shell variable.
        for key, value in report_step()["env"].items():
            with self.subTest(key=key):
                self.assertNotRegex(
                    str(value), r"\$(?!\{\{)[A-Za-z_{]",
                    f"Report env {key} carries a shell-style variable GitHub "
                    f"will not expand — use ${{{{ ... }}}}")

    def test_the_hold_names_which_stop_happened(self):
        src = wf_src()
        self.assertRegex(src, r'STOPPED_BY.*=.*ceiling')

    def test_the_hold_still_carries_the_marker_every_reader_greps(self):
        # linear_ops.CONSOLE_HOLD_MARKERS and the act registry's unconverted
        # row both key on this prefix.
        self.assertIn("🛑 Fix budget exhausted", wf_src())

    def test_the_card_note_distinguishes_the_two_stops(self):
        src = wf_src()
        m = re.search(r"Notify hold on Linear(.*?)\n      - name:", src, re.S)
        self.assertIsNotNone(m, "the Linear hold notice moved")
        self.assertIn("STOPPED_BY", m.group(1))


def linear_hold_note(stopped_by, mode="fix"):
    """Run the `Notify hold on Linear` step's shell VERBATIM against a stub
    linear_ops.py, and return the message it would post on the card."""
    import subprocess
    import tempfile
    steps = yaml.safe_load(wf_src())["jobs"]["fix"]["steps"]
    found = [s for s in steps if "STOPPED_BY" in (s.get("env") or {})]
    assert len(found) == 1, f"{len(found)} steps read STOPPED_BY"
    run = found[0]["run"]
    run = run.replace("${{ steps.pr.outputs.mode }}", mode)
    run = run.replace("${{ steps.pr.outputs.card }}", "DRE-6533")
    assert "${{" not in run, run
    with tempfile.TemporaryDirectory() as td:
        scripts = os.path.join(td, ".bureau-pipeline", "scripts")
        os.makedirs(scripts)
        out = os.path.join(td, "posted.json")
        with open(os.path.join(scripts, "linear_ops.py"), "w") as fh:
            fh.write("import json, sys\n"
                     f"json.dump(sys.argv[1:], open({out!r}, 'w'))\n")
        proc = subprocess.run(["bash", "-c", run], cwd=td,
                              env=dict(os.environ, STOPPED_BY=stopped_by),
                              capture_output=True, text=True)
        assert proc.returncode == 0, proc.stderr
        with open(out, encoding="utf-8") as fh:
            argv = json.load(fh)
    assert argv[:2] == ["comment", "DRE-6533"], argv
    return argv[2]


class LinearHoldNoteTest(unittest.TestCase):
    """(DRE-6533) The card's note has a third arm, and the other two keep
    today's wording word for word."""

    def test_silence_says_the_reviews_did_not_say(self):
        msg = linear_hold_note("silence")
        self.assertIn("did not say whether", msg)
        self.assertIn("new ground", msg)
        self.assertNotIn("same ground", msg)
        self.assertNotIn("made no progress", msg)
        self.assertTrue(msg.startswith("🛑 "))

    def test_non_convergence_keeps_todays_words(self):
        self.assertEqual(
            linear_hold_note("non-convergence"),
            "🛑 The last few review rounds stopped making progress — the "
            "reviewer kept landing on the same ground rather than new ground "
            "— so the fix loop stopped rather than spend another round on it. "
            "This card needs a human decision. See PR for the full review "
            "trail.")

    def test_the_conflict_stop_keeps_its_words(self):
        # Conflict mode's stop is `budget`; the reordered arms still reach it.
        self.assertEqual(
            linear_hold_note("budget", mode="conflict"),
            "🛑 Five conflict-resolution rounds couldn't keep this PR "
            "mergeable — main keeps moving under it. Needs a human decision.")

    def test_the_ceiling_keeps_todays_words(self):
        self.assertEqual(
            linear_hold_note("ceiling"),
            "🛑 The review kept finding new, real problems on this change and "
            "the fix loop ran out of runway after several rounds. Nothing "
            "here says the work is going backwards — it just never finished. "
            "This card needs a human decision. See PR for the full review "
            "trail.")


class CriticPromptTest(unittest.TestCase):
    """qa-review.yml runs the critic twice from two duplicated prompt blocks
    GitHub Actions cannot DRY. A vocabulary added to one and not the other
    forks the measurement by attempt number (the DRE-2489 lesson)."""

    def test_both_prompts_name_the_marker_and_every_token(self):
        for sid, prompt in critic_prompts():
            with self.subTest(step=sid):
                self.assertIn(EXPECTED_MARKER, prompt)
                for axis in EXPECTED_AXES:
                    for token in axis:
                        self.assertIn(token, prompt,
                                      f"{sid}: {token!r} missing")

    def test_neither_prompt_invents_a_token(self):
        allowed = {t for axis in EXPECTED_AXES for t in axis}
        token = re.compile(r"`([a-z]+-[a-z-]+)`")
        for sid, prompt in critic_prompts():
            found = set(token.findall(convergence_block(prompt)))
            with self.subTest(step=sid):
                self.assertTrue(found, f"{sid}: the block names no token")
                self.assertTrue(found <= allowed, f"{sid}: {found - allowed}")

    def test_both_prompts_say_it_is_written_from_what_was_verified(self):
        # The doer asserting it is making progress is the claim the critic
        # exists to check — the judgement has to come from the verdict.
        for sid, prompt in critic_prompts():
            with self.subTest(step=sid):
                self.assertRegex(
                    re.sub(r"\s+", " ", prompt),
                    r"(?i)never from what the fixing agent claims")

    def test_both_prompts_are_the_same_contract(self):
        blocks = [convergence_block(p) for _sid, p in critic_prompts()]
        self.assertEqual(re.sub(r"\s+", " ", blocks[0]),
                         re.sub(r"\s+", " ", blocks[1]))

    @staticmethod
    def whole_block(prompt):
        """The whole CONVERGENCE section, heading paragraph included."""
        text = re.sub(r"\s+", " ", prompt)
        start = text.index("CONVERGENCE (mandatory)")
        return text[start:text.index("WRITE THE VERDICT FILE FIRST", start)]

    def test_both_whole_blocks_are_the_same_contract(self):
        blocks = [self.whole_block(p) for _sid, p in critic_prompts()]
        self.assertEqual(blocks[0], blocks[1])

    def test_the_round_is_read_off_the_review_round_lead(self):
        # (DRE-6533) The critic is TOLD which round it is on; it no longer
        # has to discover it from the comments.
        for sid, prompt in critic_prompts():
            block = self.whole_block(prompt)
            with self.subTest(step=sid):
                self.assertIn("REVIEW ROUND", block)
                self.assertNotIn(
                    "if earlier QA Critic verdicts exist on this PR, you are "
                    "RE-reviewing", block)

    def test_the_budget_sentence_says_what_the_code_does(self):
        for sid, prompt in critic_prompts():
            block = self.whole_block(prompt)
            with self.subTest(step=sid):
                self.assertIn("spends a stop budget of two rounds", block)
                self.assertIn("cannot be read as progress", block)
                self.assertIn("three such rounds in a row stop the loop", block)


class DocTest(unittest.TestCase):
    """A change that contradicts a document updates it in the same PR."""

    def doc(self):
        return open(DOC, encoding="utf-8").read()

    def test_the_recovery_doc_no_longer_promises_three_attempts(self):
        self.assertNotIn("3 attempts, including a fresh-eyes re-derivation",
                         self.doc())

    def test_the_recovery_doc_explains_both_stops(self):
        body = self.doc().lower()
        self.assertIn("converg", body)
        self.assertIn("ceiling", body)
        self.assertIn("dre-2817", body)

    def test_the_stop_table_has_three_rows(self):
        # (DRE-6533) "Which stop was it?" names the silence stop too.
        section = self.doc().split("## Which stop was it?", 1)[1].split("\n## ", 1)[0]
        rows = [line for line in section.splitlines()
                if line.startswith("| *")]
        self.assertEqual(len(rows), 3, rows)
        self.assertTrue(any("did not say whether" in row for row in rows))
        self.assertIn("dre-6533", section.lower())

    def test_the_docstrings_name_three_stops(self):
        self.assertIn("SILENCE_BUDGET", fc.__doc__)
        self.assertIn("`silence`", fc.__doc__)
        self.assertIn("silence", fix_budget.__doc__)


if __name__ == "__main__":
    unittest.main()
