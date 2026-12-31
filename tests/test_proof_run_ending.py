"""How a proof run ends: red when it saw no screen its card asks for, and red
when its reading was canceled or skipped (DRE-13670).

`scripts/proof_run_ending.py` holds the two readings and the one line the medic
reads. The steps that call it are pinned and executed in
tests/test_proof_task_workflow.py, and the medic's half is
tests/test_medic_retry_proof_ending.py.
"""

from __future__ import annotations

import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import proof_run_ending as ending  # noqa: E402

MISSING = ".github/bureau/proof-local.json"

SCREEN_CARD = """\
Observe the release.

## Acceptance criteria

- [ ] Live request: the request succeeds as the proof-reader identity
- [ ] Local screen: on the `home` page the upload lands in the list
"""

#: Names the row in prose and inside another criterion, and asks for none.
NO_SCREEN_CARD = """\
Local screen: rows are not needed here.

## Acceptance criteria

- [ ] The release page names v3
- [ ] The record says why it has no `Local screen:` row

## Not in scope

- [ ] Local screen: the settings page
"""


def _check(**env) -> tuple[int, str]:
    """The `check` command under `env`, over a run in which all went well."""
    full = {"READING_OUTCOME": "success", "JOB_STATUS": "success",
            "STEP_FAILED": "false", "SCREEN_ASKED": "false",
            "LOCAL_DECLARED": "true", "LOCAL_STATUS": "up", "LOCAL_NOTE": "",
            "RUN_ID": "42", **env}
    out = io.StringIO()
    with mock.patch.dict(os.environ, full), contextlib.redirect_stdout(out):
        code = ending.main(["check"])
    return code, out.getvalue()


class AsksForAScreenTest(unittest.TestCase):
    def test_a_local_screen_criterion_asks(self):
        self.assertTrue(ending.asks_for_screen(SCREEN_CARD))

    def test_the_marks_a_criterion_can_wear(self):
        for item in ("- [x] Local screen: the page", "* [ ] **Local screen:** the page",
                     "- [ ] `Local screen:` the page", "- [ ] local screen: the page"):
            with self.subTest(item=item):
                self.assertTrue(ending.asks_for_screen(f"## Acceptance criteria\n\n{item}\n"))

    def test_a_mention_is_not_a_criterion(self):
        self.assertFalse(ending.asks_for_screen(NO_SCREEN_CARD))
        self.assertFalse(ending.asks_for_screen(""))

    def test_the_screens_command_writes_one_output(self):
        for card, answer in ((SCREEN_CARD, "true"), (NO_SCREEN_CARD, "false")):
            with tempfile.TemporaryDirectory() as td:
                path = Path(td) / "output"
                with mock.patch.dict(os.environ, {"CARD_DESCRIPTION": card}), \
                        contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(0, ending.main(["screens", "--github-output", str(path)]))
                self.assertEqual(f"asked={answer}\n", path.read_text())


class ScreenEndingTest(unittest.TestCase):
    def test_no_declaration_ends_red_naming_the_file(self):
        code, said = _check(SCREEN_ASKED="true", LOCAL_DECLARED="false", LOCAL_STATUS="")
        self.assertEqual(1, code)
        self.assertIn("::error::", said)
        self.assertIn(MISSING, said)

    def test_an_app_that_did_not_start_ends_red_naming_the_reason(self):
        code, said = _check(SCREEN_ASKED="true", LOCAL_STATUS="failed",
                            LOCAL_NOTE="`setup` exited 2 in the released worktree")
        self.assertEqual(1, code)
        self.assertIn("`setup` exited 2 in the released worktree", said)

    def test_a_start_that_left_no_status_ends_red(self):
        code, said = _check(SCREEN_ASKED="true", LOCAL_STATUS="", LOCAL_DECLARED="")
        self.assertEqual(1, code)
        self.assertIn("left no status", said)

    def test_an_app_that_is_up_ends_green(self):
        self.assertEqual(0, _check(SCREEN_ASKED="true")[0])

    def test_a_card_that_asks_for_no_screen_ends_green_whatever_the_local_run_did(self):
        for env in ({"LOCAL_DECLARED": "false", "LOCAL_STATUS": ""},
                    {"LOCAL_STATUS": "failed", "LOCAL_NOTE": "no"}):
            with self.subTest(env=env):
                code, said = _check(**env)
                self.assertEqual(0, code)
                self.assertNotIn("::error::", said)

    def test_it_keeps_its_one_re_run(self):
        _code, said = _check(SCREEN_ASKED="true", LOCAL_DECLARED="false", LOCAL_STATUS="")
        self.assertNotIn(ending.NO_REPAIR_MARK, said)


class ReadingEndingTest(unittest.TestCase):
    def test_canceled_and_skipped_end_red_name_the_outcome_and_ask_for_no_repair(self):
        for outcome, word in (("cancelled", "canceled"), ("skipped", "skipped")):
            for status in ("success", "cancelled"):
                with self.subTest(outcome=outcome, status=status):
                    code, said = _check(READING_OUTCOME=outcome, JOB_STATUS=status)
                    self.assertEqual(1, code)
                    self.assertIn(f"::error::The proof's reading was {word}", said)
                    self.assertIn(f"{ending.NO_REPAIR_MARK} run=42 reading={word}",
                                  said.splitlines())

    def test_another_failed_step_keeps_the_repair(self):
        # GitHub's job.status reads `cancelled` for a canceled job even when a
        # step had failed, so the steps' own conclusions are read beside it.
        for env in ({"JOB_STATUS": "failure"},
                    {"JOB_STATUS": "cancelled", "STEP_FAILED": "true"},
                    {"JOB_STATUS": ""}, {"STEP_FAILED": ""}):
            with self.subTest(env=env):
                code, said = _check(READING_OUTCOME="skipped", **env)
                self.assertEqual(1, code)
                self.assertIn("skipped", said)
                self.assertNotIn(ending.NO_REPAIR_MARK, said)

    def test_both_at_once_is_handled_as_the_missing_screen(self):
        code, said = _check(READING_OUTCOME="cancelled", SCREEN_ASKED="true",
                            LOCAL_DECLARED="false", LOCAL_STATUS="")
        self.assertEqual(1, code)
        self.assertIn(MISSING, said)
        self.assertIn("canceled", said)
        self.assertNotIn(ending.NO_REPAIR_MARK, said)

    def test_a_finished_and_a_failed_reading_are_not_this_checks(self):
        # `failure` is the job's last step's to report.
        for outcome in ("success", "failure"):
            with self.subTest(outcome=outcome):
                self.assertEqual(0, _check(READING_OUTCOME=outcome)[0])


class ImportTest(unittest.TestCase):
    def test_the_medic_imports_it_without_the_proof_runs_modules(self):
        # medic_retry.py imports this module, and `proof_local` alone brings
        # `release_train` and `linear_ops` into the medic's gate.
        done = subprocess.run(
            [sys.executable, "-c",
             "import sys; import proof_run_ending; "
             "print(sorted({'linear_ops', 'proof_local', 'plan_proof_reach'} & set(sys.modules)))"],
            cwd=ROOT / "scripts", capture_output=True, text=True, timeout=60)
        self.assertEqual("[]", done.stdout.strip(), done.stderr)


class NoRepairTest(unittest.TestCase):
    LINE = f"{ending.NO_REPAIR_MARK} run=42 reading=canceled"

    def test_it_is_read_off_a_github_log_line(self):
        for log in (self.LINE,
                    f"bureau-card: DRE-77\tCheck\t2026-12-31T18:00:00.1234567Z {self.LINE}\n"):
            with self.subTest(log=log):
                self.assertIn("canceled", ending.no_repair(log, run_id="42", workflow="Proof Task"))

    def test_another_run_another_workflow_and_a_quote_are_not_it(self):
        for log, run_id, workflow in (
                (self.LINE, "43", "Proof Task"), (self.LINE, "", "Proof Task"),
                (self.LINE, "42", "Agent Task"), (self.LINE, "42", ""),
                (f"  LOCAL_NOTE: {self.LINE}", "42", "Proof Task"),
                (f"{self.LINE} and more", "42", "Proof Task"), ("", "42", "Proof Task")):
            with self.subTest(log=log, run_id=run_id, workflow=workflow):
                self.assertEqual("", ending.no_repair(log, run_id=run_id, workflow=workflow))


if __name__ == "__main__":
    unittest.main()
