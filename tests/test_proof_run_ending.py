"""How a proof run ends: red when it saw no screen its card asks for, and red
when its reading was canceled or skipped (DRE-13670).

`scripts/proof_run_ending.py` holds the two readings. The steps that call it are
pinned and executed in tests/test_proof_task_workflow.py, and what the medic
does with such a run is tests/test_medic_retry_proof_ending.py.
"""

from __future__ import annotations

import contextlib
import io
import os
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
    full = {"READING_OUTCOME": "success", "SCREEN_ASKED": "false",
            "LOCAL_DECLARED": "true", "LOCAL_STATUS": "up", "LOCAL_NOTE": "", **env}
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


class ReadingEndingTest(unittest.TestCase):
    def test_canceled_and_skipped_end_red_and_say_only_which_it_was(self):
        # One line, for a person. Nothing is printed for the medic to read: a
        # canceled run never reaches it (tests/test_medic_retry_proof_ending.py).
        for outcome, word in (("cancelled", "canceled"), ("skipped", "skipped")):
            with self.subTest(outcome=outcome):
                code, said = _check(READING_OUTCOME=outcome)
                self.assertEqual(1, code)
                self.assertEqual(
                    [f"::error::The proof's reading was {word}, so this run did not do its work."],
                    said.splitlines())

    def test_both_at_once_names_both(self):
        code, said = _check(READING_OUTCOME="cancelled", SCREEN_ASKED="true",
                            LOCAL_DECLARED="false", LOCAL_STATUS="")
        self.assertEqual(1, code)
        self.assertIn(MISSING, said)
        self.assertIn("canceled", said)

    def test_a_finished_and_a_failed_reading_are_not_this_checks(self):
        # `failure` is the job's last step's to report.
        for outcome in ("success", "failure"):
            with self.subTest(outcome=outcome):
                self.assertEqual(0, _check(READING_OUTCOME=outcome)[0])


if __name__ == "__main__":
    unittest.main()
