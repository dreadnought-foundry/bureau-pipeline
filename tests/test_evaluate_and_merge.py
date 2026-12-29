"""merge-gate.yml's `Evaluate and merge` runs scripts/evaluate_and_merge.sh (DRE-5383).

The step's 500-line `run: |` block moved into a file of its own, through
`scripts/step_shell.py move` (DRE-5380), and its comments were reorganized
into a header: what the script does today, then the incident history that
got it there. The behavior proof is the suites DRE-5222 and DRE-5381 pointed
at `step_shell`; this file proves the move itself:

  - the step's whole `run:` is the delegation line, so putting an inline
    block back fails here;
  - the step's `env:` still carries every input the script reads;
  - the script opens with the two lines the move contract fixes, carries no
    expression for Actions to fill in, and its header says what it does
    before it says how it got there;
  - the file runs AS A FILE, by path, end to end — one draft pull request,
    with the stubs tests/test_merge_gate_draft_scenario.py already uses.

Run: python3 -m pytest tests/test_evaluate_and_merge.py -v
"""

from __future__ import annotations

import json
import os
import re
import subprocess  # nosec B404 — fixed argv, our own script
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "merge-gate.yml"
SCRIPT = ROOT / "scripts" / "evaluate_and_merge.sh"
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import check_before_merge  # noqa: E402
import step_shell  # noqa: E402
import test_merge_gate_prelaunch as gate_world  # noqa: E402
from test_merge_gate_draft_scenario import (  # noqa: E402
    BRANCH, DRAFT_REFUSAL, GH_STUB, HEAD, HUMAN_MARK, PR, QA_LOGIN, REPO,
    WORKER_LOGIN,
)

DELEGATION = "bash .bureau-pipeline/scripts/evaluate_and_merge.sh"
ENV_KEYS = ("GH_TOKEN", "LINEAR_API_KEY", "PR", "REPO_FULL", "WORKFLOW_TOKEN", "QA_LOGIN")

# Every card the block carried on `main` at db6adf6, 2026-10-01. `step_shell
# verify` checks the references against whatever `main` carries; this list
# keeps the snapshot the card was written against.
REFERENCES = (
    "DRE-1927", "DRE-1990", "DRE-1992", "DRE-1994", "DRE-2037", "DRE-2039",
    "DRE-2056", "DRE-2117", "DRE-2121", "DRE-2340", "DRE-2416", "DRE-2426",
    "DRE-2508", "DRE-2681", "DRE-2777", "DRE-2810", "DRE-3130", "DRE-3138",
    "DRE-3467", "DRE-3879", "DRE-4103", "DRE-4139", "DRE-4341", "DRE-4407",
    "DRE-4486", "DRE-4912", "DRE-5045", "DRE-5070", "DRE-5228", "DRE-5230",
)


def the_step() -> dict:
    """The step as the workflow file spells it — never read through."""
    steps = yaml.safe_load(WORKFLOW.read_text())["jobs"]["evaluate"]["steps"]
    found = [s for s in steps if s.get("name") == "Evaluate and merge"]
    assert len(found) == 1, "expected exactly one 'Evaluate and merge' step"
    return found[0]


def header() -> list[str]:
    """The script's lines from line 3 up to its first code line."""
    lines = SCRIPT.read_text().splitlines()
    first_code = step_shell.code_lines(SCRIPT.read_text())[0]
    return lines[2:lines.index(first_code)]


class TheStepDelegatesTest(unittest.TestCase):
    def test_the_run_is_exactly_the_delegation_line(self):
        run = the_step()["run"]
        self.assertEqual(run.strip(), DELEGATION, "the step runs an inline block again")
        self.assertEqual(step_shell.delegated_script(run), "scripts/evaluate_and_merge.sh")

    def test_the_env_carries_every_input_the_script_reads(self):
        env = the_step().get("env") or {}
        for key in ENV_KEYS:
            with self.subTest(key=key):
                self.assertIn(key, env)


class TheScriptFileTest(unittest.TestCase):
    def test_it_opens_with_the_shebang_and_set_e(self):
        self.assertEqual(SCRIPT.read_text().splitlines()[:2], ["#!/usr/bin/env bash", "set -e"])

    def test_it_carries_no_expression_for_actions_to_fill_in(self):
        """Actions fills in `${{ }}` only inside the workflow file; in a
        script it would reach bash as a bad substitution."""
        self.assertNotIn("${{", SCRIPT.read_text())

    def test_the_body_keeps_its_own_strict_mode(self):
        self.assertEqual(step_shell.code_lines(SCRIPT.read_text())[0], "set -euo pipefail")

    def test_the_header_says_what_it_does_before_its_history(self):
        text = "\n".join(header())
        self.assertIn("What this script does", text)
        self.assertIn("Incident history", text)
        self.assertLess(text.index("What this script does"), text.index("Incident history"))

    def test_the_header_is_comments_only(self):
        lines = header()
        self.assertTrue(lines)
        for line in lines:
            with self.subTest(line=line):
                self.assertTrue(not line.strip() or line.startswith("#"), line)

    def test_the_header_names_each_env_input(self):
        what = "\n".join(header()).split("Incident history")[0]
        for key in ENV_KEYS:
            with self.subTest(key=key):
                self.assertIn(key, what)

    def test_the_header_says_a_proof_record_is_opened_before_it_merges(self):
        """DRE-6141: the step reads the proof record and the gate holds an
        unproven one. The header says so in both halves."""
        what, history = "\n".join(header()).split("Incident history", 1)
        self.assertIn("proof_record.py gather", what)
        self.assertRegex(history, r"DRE-6141(?!\d)")

    def test_the_header_names_the_fix_lane_recheck_knobs_beside_the_merge_retry(self):
        """DRE-6577: the gate looks at the Agent Fix lane again before a
        condition F wait stands. Its two knobs are named where the merge
        retry's is, with their defaults, and the history says why."""
        what, history = "\n".join(header()).split("Incident history", 1)
        knobs = [ln for ln in what.splitlines()
                 if re.search(r"\b(MERGE_RETRY_SECONDS|FIX_LANE_RECHECK_SECONDS|"
                              r"FIX_LANE_RECHECK_CEILING_SECONDS)\b", ln)]
        self.assertEqual(len(knobs), 3, knobs)
        self.assertIn("MERGE_RETRY_SECONDS", knobs[0])
        self.assertRegex(knobs[1], r"FIX_LANE_RECHECK_SECONDS\b.*\b15\b")
        self.assertRegex(knobs[2], r"FIX_LANE_RECHECK_CEILING_SECONDS\b.*\b60\b")
        lines = what.splitlines()
        rows = [lines.index(k) for k in knobs]
        self.assertEqual(rows, list(range(rows[0], rows[0] + 3)), knobs)
        self.assertRegex(history, r"DRE-6577(?!\d)")

    def test_the_fix_lane_recheck_defaults_are_15_and_60(self):
        code = "\n".join(step_shell.code_lines(SCRIPT.read_text()))
        self.assertIn("${FIX_LANE_RECHECK_SECONDS:-15}", code)
        self.assertIn("${FIX_LANE_RECHECK_CEILING_SECONDS:-60}", code)

    def test_every_history_reference_survives_in_the_header(self):
        history = "\n".join(header()).split("Incident history", 1)[1]
        for ref in REFERENCES:
            with self.subTest(ref=ref):
                self.assertRegex(history, re.escape(ref) + r"(?!\d)")


class TheFileRunsAsAFileTest(unittest.TestCase):
    """`bash scripts/evaluate_and_merge.sh`, by path, against a draft PR — the
    scenario of tests/test_merge_gate_draft_scenario.py (DRE-3467), with its
    stub `gh`. The gate decides `human`, leaves one note and never merges."""

    @classmethod
    def setUpClass(cls):
        fixture = {
            "pr": {
                "headRefName": BRANCH, "state": "OPEN", "mergeStateStatus": "DRAFT",
                "isDraft": True, "headRefOid": HEAD, "baseRefName": "main",
                "isCrossRepository": False,
            },
            "check_runs": [
                {"name": "scripts unit tests", "status": "completed",
                 "conclusion": "success", "check_suite": {"id": 1}},
            ],
            "compare": {"status": "ahead", "files": [{"filename": "a.py"}]},
            "pr_commits": [{"sha": HEAD}],
            "author": WORKER_LOGIN,
        }
        seed = [{"id": 1, "user": {"login": QA_LOGIN},
                 "body": f"🔎 QA Critic — VERDICT: APPROVE @{HEAD}"}]
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            (td / "bin").mkdir()
            stub = td / "bin" / "gh"
            stub.write_text(GH_STUB)
            stub.chmod(0o755)  # nosec B103 — a test stub on PATH
            os.symlink(ROOT, td / ".bureau-pipeline")
            (td / "fixture.json").write_text(json.dumps(fixture))
            (td / "comments.json").write_text(json.dumps(seed))
            (td / "gh.log").write_text("")
            cls.proc = subprocess.run(  # nosec B603 B607 — fixed argv, our own script
                ["bash", str(SCRIPT)],
                cwd=td, capture_output=True, text=True,
                env={
                    **os.environ,
                    "PATH": f"{td / 'bin'}{os.pathsep}{os.environ['PATH']}",
                    "PR": str(PR),
                    "GH_TOKEN": "qa-token",
                    "LINEAR_API_KEY": "test-key",
                    "REPO_FULL": REPO,
                    "WORKFLOW_TOKEN": "workflow-token",
                    "QA_LOGIN": QA_LOGIN,
                    "FIXTURE": str(td / "fixture.json"),
                    "COMMENTS": str(td / "comments.json"),
                    "GH_LOG": str(td / "gh.log"),
                    "MERGE_ERROR": DRAFT_REFUSAL,
                },
            )
            cls.calls = [json.loads(ln) for ln in (td / "gh.log").read_text().splitlines() if ln]
            cls.comments = json.loads((td / "comments.json").read_text())

    def explain(self) -> str:
        return f"stdout:\n{self.proc.stdout}\nstderr:\n{self.proc.stderr}"

    def test_it_exits_clean(self):
        self.assertEqual(self.proc.returncode, 0, self.explain())

    def test_it_reached_the_decision_and_held_for_a_person(self):
        self.assertIn("decision=human", self.proc.stdout, self.explain())

    def test_it_never_calls_the_merge_command(self):
        self.assertEqual([c for c in self.calls if c[:2] == ["pr", "merge"]], [], self.explain())

    def test_it_reads_every_page_of_the_check_runs(self):
        """DRE-6532: one call, every page of 100 — an unpaged read stops at 30."""
        reads = [c for c in self.calls
                 if c[:1] == ["api"] and any("/check-runs" in a for a in c)]
        self.assertEqual(len(reads), 1, self.calls)
        for flag in ("--paginate", "--slurp"):
            self.assertIn(flag, reads[0])
        self.assertTrue(any(a.endswith("/check-runs?per_page=100") for a in reads[0]), reads[0])

    def test_it_leaves_one_note_on_the_pull_request(self):
        notes = [c["body"] for c in self.comments if HUMAN_MARK in c["body"]]
        self.assertEqual(len(notes), 1, self.comments)


class ACardMarkedForACheckBeforeMergeTest(unittest.TestCase):
    """DRE-11687: the script, by path, on a pull request the gate decided to merge.
    The card's label and who marked the pull request ready are what differ."""

    LIVE, PRELAUNCH = {}, {"main": gate_world.PRELAUNCH_TEXT}

    def gate(self, *, ready=(), labels=check_before_merge.LABEL, release=None, seed=None,
             env=None, seen=check_before_merge.seen_note(True), **more):
        release = self.LIVE if release is None else release
        fx = {**gate_world.fixture(release=release), "ready_marks": ready, **more}
        if seed is None:
            seed = () if release is self.PRELAUNCH else (gate_world.APPROVE_HEAD,)
        if seen and "User" in ready:
            seed = (*seed, seen)
        return gate_world.run_gate(fx, seed=seed, env={"CARD_LABELS": labels, **(env or {})})

    def held(self, gate):
        self.assertEqual(gate.proc.returncode, 0, gate.explain())
        self.assertEqual(gate.decision(), "hold", gate.explain())
        self.assertEqual(gate.merges, [], gate.explain())
        [note] = gate.notes("⏸️ Merge gate: declined @")
        first = note["body"].splitlines()[0]
        for words in (check_before_merge.LABEL, "draft", "mark it ready", "take the label off"):
            self.assertIn(words, first)

    def merged(self, gate):
        self.assertEqual(gate.decision(), "merge", gate.explain())
        self.assertEqual(len(gate.merges), 1, gate.explain())

    def test_one_nobody_has_checked_is_held_in_either_stage(self):
        for stage, release in (("live", self.LIVE), ("prelaunch", self.PRELAUNCH)):
            for how, ready in (("never a draft", ()), ("marked ready by a bot", ("Bot",))):
                with self.subTest(stage=stage, how=how):
                    self.held(self.gate(ready=ready, release=release))

    def test_one_a_person_marked_ready_merges_in_either_stage(self):
        for release in (self.LIVE, self.PRELAUNCH):
            with self.subTest(release=release):
                self.merged(self.gate(ready=("Bot", "User"), release=release))

    def test_one_marked_ready_before_the_label_was_seen_is_held(self):
        self.held(self.gate(ready=("User",), seen=""))

    def test_label_off_merges_and_asks_nothing_of_the_timeline(self):
        for release in (self.LIVE, self.PRELAUNCH):
            with self.subTest(release=release):
                gate = self.gate(labels="agent:engineer", release=release)
                self.merged(gate)
                self.assertFalse([c for c in gate.calls if "READY_FOR_REVIEW_EVENT" in str(c)])

    def test_without_linear_a_live_project_waits_and_a_prelaunch_one_goes_by_what_was_seen(self):
        for name, seen, answer in (
                ("never seen", (), "merge"), ("seen with it", (True,), "wait"),
                ("seen without it since", (True, False), "merge")):
            for release in (self.LIVE, self.PRELAUNCH):
                with self.subTest(name, release=release):
                    seed = () if release is self.PRELAUNCH else (gate_world.APPROVE_HEAD,)
                    gate = self.gate(release=release, labels="unreadable",
                                     seed=(*seed, *map(check_before_merge.seen_note, seen)))
                    self.assertEqual(gate.proc.returncode, 0, gate.explain())
                    if answer == "merge" and release is self.PRELAUNCH:
                        self.merged(gate)
                    else:
                        self.assertEqual(gate.decision(), "wait", gate.explain())
                        self.assertEqual(gate.merges, [], gate.explain())
                        self.assertEqual(gate.notes("⏸️"), [])
                    self.assertEqual("::warning title=check-before-merge::" in gate.proc.stderr,
                                     release is self.PRELAUNCH and answer == "merge", gate.explain())

    def test_without_linear_an_approved_one_in_a_prelaunch_project_goes_on_too(self):
        """An approval needs no look at the stage, so the merge step hasn't read it yet."""
        for release, want in ((self.PRELAUNCH, 1), (self.LIVE, 0)):
            with self.subTest(prelaunch=bool(want)):
                gate = self.gate(release=release, labels="unreadable", seed=(gate_world.APPROVE_HEAD,))
                self.assertEqual(len(gate.merges), want, gate.explain())

    def test_without_linear_one_that_deletes_a_file_waits_in_prelaunch_too(self):
        compare = gate_world.fixture()["compare"]
        gone = {**compare, "files": [*compare["files"], {"filename": "scripts/b.py", "status": "removed"}]}
        gate = self.gate(release=self.PRELAUNCH, labels="unreadable", compare=gone)
        self.assertEqual((gate.decision(), gate.merges), ("wait", []), gate.explain())

    def test_what_the_gate_saw_is_kept_on_the_pull_request(self):
        gate = self.gate()
        self.held(gate)
        self.assertEqual([n["body"] for n in gate.notes(check_before_merge.SEEN_KEY)],
                         [check_before_merge.seen_note(True)])
        self.assertEqual(self.gate(labels="agent:engineer").notes(
            check_before_merge.SEEN_KEY), [])

    def test_an_unreadable_timeline_waits_and_the_log_says_why(self):
        for more, why in (({"ready_marks": "unreadable"}, "could not be read from GitHub"),):
            for release in (self.LIVE, self.PRELAUNCH):
                with self.subTest(why=why, release=release):
                    gate = self.gate(release=release, **more)
                    self.assertEqual(gate.proc.returncode, 0, gate.explain())
                    self.assertEqual(gate.decision(), "wait", gate.explain())
                    self.assertIn(why, gate.proc.stdout)
                    self.assertEqual(gate.merges, [], gate.explain())
                    self.assertEqual(gate.notes("⏸️"), [])

    def test_a_question_that_crashes_waits(self):
        gate = self.gate(ready=("User",), labels="crash")
        self.assertEqual(gate.decision(), "wait", gate.explain())
        self.assertEqual(gate.merges, [], gate.explain())

    def test_a_merge_set_is_answered_the_same(self):
        """`merge_set_run.py` asks this script about each member with
        MERGE_SET_MODE=check, and lands only a set whose every answer is `merge`."""
        for ready, answer in (((), "hold"), (("Bot",), "hold"), (("User",), "merge")):
            with self.subTest(ready=ready), tempfile.TemporaryDirectory() as td:
                says = Path(td) / "says"
                gate = self.gate(ready=ready, env={
                    "MERGE_SET_MODE": "check", "MERGE_SET_SAYS": str(says),
                    "MERGE_SET_FACTS": str(Path(td) / "facts")})
                self.assertEqual(says.read_text().strip(), answer, gate.explain())
                self.assertEqual(gate.merges, [])

    def test_a_branch_that_is_no_cards_build_is_not_asked_about(self):
        for branch in ("repair/DRE-10719-red-main", "bot/standards-sync"):
            with self.subTest(branch=branch):
                fx = gate_world.fixture(release=self.LIVE, headRefName=branch)
                gate = gate_world.run_gate(fx, seed=(gate_world.APPROVE_HEAD,),
                                           env={"CARD_LABELS": check_before_merge.LABEL})
                self.merged(gate)

    def test_a_card_on_the_batch_line_is_asked_about_too(self):
        """Another card's pull request brings it along, on a card's branch or a repair's."""
        for branch in (gate_world.CARD_BRANCH, "repair/DRE-10719-red-main"):
            for ready, answer in (((), "hold"), (("User",), "merge")):
                with self.subTest(branch=branch, ready=ready):
                    gate = self.gate(ready=ready, labels="", env={"CARD_LABELS_DRE_702": check_before_merge.LABEL},
                                     view=gate_world.view(files=[{"path": "scripts/a.py"}], headRefName=branch,
                                                          body=gate_world.view()["body"] + "\n\nBatch closes: DRE-702\n"))
                    if answer == "merge":
                        self.merged(gate)
                    else:
                        self.held(gate)
                        self.assertIn("DRE-702", gate.notes("⏸️ Merge gate: declined @")[0]["body"])

    def test_the_header_says_so(self):
        what, history = "\n".join(header()).split("Incident history", 1)
        self.assertIn("check_before_merge.py gate", what)
        self.assertRegex(history, r"DRE-11687(?!\d)")


class APrivateFixWhoseReasonIsNotOnTheCardTest(unittest.TestCase):
    """DRE-13906: the check found something, and the card didn't take it. Nothing merges,
    in a prelaunch project either, where a merge doesn't wait for a review."""

    def test_it_is_held_until_a_newer_verdict(self):
        import private_fix
        import test_merge_gate_prelaunch as gate_world

        lost = private_fix.unwritten("critic", "https://github.com/o/r/actions/runs/1")
        for name, release, seed, want in (
                ("prelaunch", {"main": gate_world.PRELAUNCH_TEXT}, (lost,), "hold"),
                ("live", {}, (gate_world.APPROVE_HEAD, private_fix.unwritten(
                    "tester", "https://github.com/o/r/actions/runs/1")), "hold"),
                ("answered", {"main": gate_world.PRELAUNCH_TEXT}, (lost, gate_world.APPROVE_HEAD), "merge")):
            with self.subTest(name):
                gate = gate_world.run_gate(gate_world.fixture(release=release), seed=seed)
                self.assertEqual(gate.decision(), want, gate.explain())
                self.assertEqual(len(gate.merges), 1 if want == "merge" else 0, gate.explain())

    def test_without_linear_it_is_held_too_and_nothing_says_the_card_was_not_read(self):
        """Both rules at once: this hold comes first, so the look afterward gets no mark."""
        import private_fix
        import test_merge_gate_prelaunch as gate_world

        lost = private_fix.unwritten("critic", "https://github.com/o/r/actions/runs/1")
        for name, labels, seen in (("no label known", "unreadable", ()),
                                   ("seen with the label", "unreadable", (check_before_merge.seen_note(True),)),
                                   ("the label is on", check_before_merge.LABEL, ())):
            with self.subTest(name):
                gate = gate_world.run_gate(gate_world.fixture(release={"main": gate_world.PRELAUNCH_TEXT}),
                                           seed=(lost, *seen), env={"CARD_LABELS": labels})
                self.assertEqual((gate.decision(), gate.merges), ("hold", []), gate.explain())
                self.assertIn("reason=waiting for Linear: ", gate.proc.stdout)
                self.assertNotIn(check_before_merge.UNREAD_MARK, str(gate.calls))


if __name__ == "__main__":
    unittest.main()
