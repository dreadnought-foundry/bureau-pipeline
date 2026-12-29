"""DRE-14286: the fix agent's second look waits for a review in the slot, and
then happens exactly once.

When the fix agent answers a finding with evidence, `report_fix_result.sh`
starts one more review of the same commit (DRE-3084). Started while a review is
waiting or running, it cancels that one. So it posts the evidence and leaves the
second look unspent. If the review says no again, the next fix round still has
its look. If the slot empties with no newer verdict, the sweep takes the look.

Run: python3 -m pytest tests/test_second_look_waits_for_a_review.py -v
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "scripts")]
import fix_budget  # noqa: E402
import fix_context  # noqa: E402
import merge_gate  # noqa: E402
import reconcile  # noqa: E402
import review_running as rr  # noqa: E402
import test_redispatch_standing_verdict as standing  # noqa: E402
import test_refuted_verdict_rereview as refuted  # noqa: E402

WAITS_KEY = "refutation-waits @"


def report(tmp_path, monkeypatch, runs, comments=()):
    monkeypatch.setenv("GH_RUNS", runs)
    proc, calls, linear = refuted.run_report(str(tmp_path), list(comments))
    assert proc.returncode == 0, proc.stderr
    return calls, linear, refuted.posted_bodies(str(tmp_path), calls)


class TestTheFixAgentsReport:
    @pytest.mark.parametrize("runs", ["running", "waiting", "unread"])
    def test_it_posts_the_evidence_and_starts_nothing(self, tmp_path, monkeypatch, runs):
        calls, linear, bodies = report(tmp_path, monkeypatch, runs)
        assert refuted.dispatches(calls) == []
        assert len(bodies) == 1 and refuted.REFUTATION in bodies[0]
        assert WAITS_KEY + refuted.SHA8 in bodies[0]
        assert refuted.REFUTE_KEY not in bodies[0], "the second look is not spent"
        assert not [c for c in linear if c[:1] in (["add-label"], ["hold.py"], ["state"])]

    def test_the_evidence_is_the_runs_own_word_and_no_attempt_or_blocker(self, tmp_path,
                                                                         monkeypatch):
        _, _, bodies = report(tmp_path, monkeypatch, "running")
        line = merge_gate.first_line(bodies[0])
        assert fix_context._FIX_RUN_REPORT_RE.match(line)
        assert not line.startswith(fix_context.BLOCKER_PREFIX)
        rest = [standing.rest(standing.WORKER_BOT, bodies[0])]
        assert fix_budget.decide(rest, reconcile.WORKER_REST_LOGIN, mode="fix").attempts == 0
        # The fix agent reads this phrase as "the one second look is spent".
        assert refuted.REFUTED_MARKER not in bodies[0]

    def test_the_next_round_still_gets_its_second_look(self, tmp_path, monkeypatch):
        _, _, bodies = report(tmp_path / "one", monkeypatch, "running")
        prior = [refuted.comment("agent-bureau-bot[bot]", bodies[0])]
        calls, _, bodies = report(tmp_path / "two", monkeypatch, "none", prior)
        assert len(refuted.dispatches(calls)) == 1 and refuted.REFUTE_KEY in bodies[0]

    def test_a_second_refutation_goes_to_a_person_also_while_one_runs(self, tmp_path,
                                                                     monkeypatch):
        prior = [refuted.comment("agent-bureau-bot[bot]", f"x\n\n{refuted.REFUTE_KEY}")]
        calls, _, bodies = report(tmp_path, monkeypatch, "running", prior)
        assert refuted.dispatches(calls) == [] and "SECOND refutation" in bodies[0]


def test_a_branch_that_could_not_be_read_is_a_wait(monkeypatch, capsys):
    """With no branch, a review a push started could not be told apart."""
    monkeypatch.setattr(rr, "look", lambda *_a, **_k: rr.Look(rr.CLEAR))
    asked = ["--repo", "o/r", "--workflow", "qa-review.yml", "--number", "1", "--head", "a" * 40]
    for branch, says in (("", "wait: "), ("agent/x", "go")):
        assert rr.main([*asked, "--branch", branch]) == 0
        assert capsys.readouterr().out.startswith(says)


class TestTheSweepTakesTheLookOnce:
    SHA8 = standing.HEAD[:8]

    @pytest.fixture(autouse=True)
    def _slot(self, monkeypatch):
        self.look = rr.Look(rr.CLEAR)
        monkeypatch.setattr(reconcile, "_review_look", lambda _pr: self.look, raising=False)

    def waits(self, minutes=30, sha8=None, login=standing.WORKER_BOT):
        return standing.comment(
            login, f"🔧 Evidence from fix attempt 1: it is green.\n\n{WAITS_KEY}{sha8 or self.SHA8}",
            minutes)

    def sweep(self, *after):
        thread = [*standing.STANDING, *after]
        return standing.StandingVerdictSweepTest().sweep([standing.pr_payload(thread)])

    def test_once_the_slot_is_empty_the_review_starts_with_the_evidence(self):
        calls, notes, _ = self.sweep(self.waits())
        assert len(calls) == 1 and reconcile.review_workflow() in calls[0]
        assert len(notes) == 1
        assert "it is green." in notes[0][1] and f"refuted-finding @{self.SHA8}" in notes[0][1]

    def test_the_evidence_is_posted_before_the_review_starts(self, monkeypatch):
        order = []
        monkeypatch.setattr(reconcile, "_post_pr_note", lambda *_a: order.append("note") or True)
        monkeypatch.setattr(reconcile, "_nudge", lambda *_a: order.append("review") or True)
        pr = standing.pr_payload([*standing.STANDING, self.waits()])
        assert reconcile._take_waiting_second_look(pr, [self.waits()]) is True
        assert order == ["note", "review"]

    def test_it_is_never_taken_twice(self):
        spent = standing.comment(standing.WORKER_BOT, f"x\n\nrefuted-finding @{self.SHA8}", 5)
        calls, notes, _ = self.sweep(self.waits(), spent)
        assert calls == [] and notes == []

    def test_a_start_that_fails_is_tried_once_more_and_then_a_person_is_asked(self, monkeypatch):
        """Else the look would count as spent with no review behind it."""
        thread, tried = [self.waits()], []
        monkeypatch.setattr(reconcile, "_post_pr_note", lambda _n, body: thread.append(
            standing.comment(standing.WORKER_BOT, body, 1)) or True)
        monkeypatch.setattr(reconcile, "_nudge", lambda *_a: tried.append(1) and False)
        pr = standing.pr_payload([])
        took = [reconcile._take_waiting_second_look(pr, list(thread)) for _pass in range(4)]
        assert took == [True, True, False, False] and len(tried) == 2
        blockers = [c for c in thread if c["body"].startswith(fix_context.BLOCKER_PREFIX)]
        assert blockers == thread[-1:]

    def test_the_note_quotes_the_evidence_and_not_the_wait(self, tmp_path, monkeypatch):
        """Read off the report script's own words, so the two can't drift."""
        _, _, bodies = report(tmp_path, monkeypatch, "running")
        waits = standing.comment(standing.WORKER_BOT, bodies[0], 5)
        pr, notes = {**standing.pr_payload([]), "headRefOid": refuted.SHA}, []
        monkeypatch.setattr(reconcile, "_post_pr_note", lambda _n, b: notes.append(b) or True)
        monkeypatch.setattr(reconcile, "_nudge", lambda *_a: True)
        reconcile._take_waiting_second_look(pr, [waits])
        assert refuted.REFUTATION in notes[0]
        assert "isn't started now" not in notes[0] and WAITS_KEY not in notes[0]

    @pytest.mark.parametrize("kind", [rr.RUNNING, rr.WAITING, rr.UNREAD])
    def test_it_still_waits_while_a_review_is_in_the_slot(self, kind):
        self.look = rr.Look(kind, "a review", 7, 5)
        calls, notes, _ = self.sweep(self.waits())
        assert calls == [] and notes == []

    def test_a_newer_verdict_leaves_the_look_to_the_next_round(self):
        """The review that was in the slot was this one's, and it said no again."""
        again = standing.comment(standing.QA_BOT, standing.verdict_body(), 5)
        calls, notes, _ = self.sweep(self.waits(), again)
        assert calls == [] and notes == []

    def look_at(self, *thread, **pull):
        pr = {**standing.pr_payload(list(thread)), **pull}
        calls, _, _ = standing.StandingVerdictSweepTest().sweep([pr])
        return [c for c in calls if reconcile.review_workflow() in c]

    @pytest.mark.parametrize("branch", ["repair/main-red-1", "bot/onboard-acme"])
    def test_every_branch_the_fix_agent_works_on_is_reached(self, branch):
        assert len(self.look_at(*standing.STANDING, self.waits(), headRefName=branch)) == 1

    @pytest.mark.parametrize("line", [
        f"🔎 {merge_gate.CRITIC_MARKER} — VERDICT: REQUEST_CHANGES cause:defect serious:no "
        f"@{standing.HEAD}",
        f"🔎 {merge_gate.VERIFIER_MARKER} — VERDICT: FAIL @{standing.HEAD}"])
    def test_whatever_verdict_the_evidence_answers_is_reached(self, line):
        verdict = standing.comment(standing.QA_BOT, line, 42)
        assert len(self.look_at(verdict, self.waits())) == 1

    @pytest.mark.parametrize("line", [
        f"🔎 {merge_gate.VERIFIER_MARKER} — VERDICT: PASS @{standing.HEAD}",
        f"🔎 {merge_gate.CRITIC_MARKER} — the review could not run"])
    def test_a_later_word_that_is_no_review_does_not_end_the_wait(self, line):
        later = standing.comment(standing.QA_BOT, line, 5)
        assert len(self.look_at(*standing.STANDING, self.waits(), later)) == 1

    def test_a_pull_request_in_conflict_is_left_to_the_conflict_round(self):
        assert not self.look_at(*standing.STANDING, self.waits(), mergeStateStatus="DIRTY")

    def test_the_review_reads_the_note(self):
        """Through the review's own filter, taken from its file."""
        _, notes, _ = self.sweep(self.waits())
        [expr] = [e for e in re.findall(r"jq -r --arg sha8 \"\$SHA8\" '([^']*)'",
                                        refuted.workflow_src(refuted.QA_REVIEW))
                  if "refuted-finding" in e]
        thread = [[refuted.comment("agent-bureau-bot[bot]", body)
                   for body in (self.waits()["body"], notes[0][1])]]
        read = subprocess.run(["jq", "-r", "--arg", "sha8", self.SHA8, expr],
                              input=json.dumps(thread), capture_output=True, text=True, check=True)
        assert read.stdout.strip() == notes[0][1].strip()

    def test_a_planted_note_or_one_for_another_commit_starts_nothing(self):
        for note in (self.waits(login="somebody"), self.waits(sha8="0" * 8)):
            calls, _, _ = self.sweep(note)
            assert not [c for c in calls if reconcile.review_workflow() in c]
