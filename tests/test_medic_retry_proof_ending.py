"""The medic and a proof run that ended red on purpose (DRE-13670).

The log here is what the proof run's own check prints, never a copy of its
line: a canceled or skipped reading in a run where nothing else failed starts
no repair, and every other red proof run keeps its one re-run.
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

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import medic_classify  # noqa: E402
import medic_retry  # noqa: E402
import proof_run_ending  # noqa: E402

MEDIC = ROOT / ".github" / "workflows" / "medic.yml"


def _log(**env) -> str:
    """The failed step's log as `gh run view --log-failed` prints it."""
    full = {"READING_OUTCOME": "success", "JOB_STATUS": "success",
            "STEP_FAILED": "false", "SCREEN_ASKED": "false",
            "LOCAL_DECLARED": "true", "LOCAL_STATUS": "up", "LOCAL_NOTE": "",
            "RUN_ID": "42", **env}
    out = io.StringIO()
    with mock.patch.dict(os.environ, full), contextlib.redirect_stdout(out):
        code = proof_run_ending.main(["check"])
    assert code == 1, "the run ends red"
    lines = out.getvalue().replace("::error::", "##[error]").splitlines()
    lines.append("##[error]Process completed with exit code 1.")
    return "".join(f"call / bureau-card: DRE-77\tCheck\t2026-12-31T18:00:00.1234567Z {l}\n"
                   for l in lines)


def _decide(log: str, *, attempt: str = "1", labels=(), workflow: str = "Proof Task") -> dict:
    facts = {"state": "Hand-work", "labels": list(labels), "comments": []}
    out = io.StringIO()
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "log.txt"
        path.write_text(log)
        with mock.patch.object(medic_retry, "card_facts", return_value=facts), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            assert medic_retry.main(
                ["decide", "--branch", "main", "--log", str(path), "--run-id", "42",
                 "--run-attempt", attempt, "--workflow", workflow,
                 "--event", "repository_dispatch"]) == 0
    return dict(l.split("=", 1) for l in out.getvalue().splitlines() if "=" in l)


class CanceledOrSkippedReadingTest(unittest.TestCase):
    def test_no_repair_run_and_the_outcome_is_named(self):
        for outcome, word in (("cancelled", "canceled"), ("skipped", "skipped")):
            for attempt in ("1", "2"):
                with self.subTest(outcome=outcome, attempt=attempt):
                    got = _decide(_log(READING_OUTCOME=outcome), attempt=attempt)
                    self.assertEqual("false", got["retry"])
                    self.assertEqual(medic_retry.RULE_REFUSED_BY_DESIGN, got["rule"])
                    self.assertIn(word, got["detail"])

    def test_it_outranks_a_held_card_whose_second_attempt_would_be_diagnosed(self):
        got = _decide(_log(READING_OUTCOME="cancelled"), attempt="2", labels=["needs-human"])
        self.assertEqual(medic_retry.RULE_REFUSED_BY_DESIGN, got["rule"])

    def test_medic_yml_starts_neither_a_re_run_nor_a_diagnosis_on_that_answer(self):
        jobs = yaml.safe_load(MEDIC.read_text())["jobs"]
        self.assertIn("needs.classify.outputs.retry != 'false'", jobs["retry"]["if"])
        self.assertIn("needs.classify.outputs.rule != 'refused-by-design'",
                      jobs["diagnose"]["if"])

    def test_the_log_reads_as_no_other_class(self):
        for outcome in ("cancelled", "skipped"):
            self.assertEqual("normal", medic_classify.classify(
                "Proof Task", _log(READING_OUTCOME=outcome)))

    def test_another_workflows_log_carrying_the_line_keeps_its_re_run(self):
        got = _decide(_log(READING_OUTCOME="cancelled"), workflow="Agent Task")
        self.assertEqual("true", got["retry"])


class StillRepairedTest(unittest.TestCase):
    def test_a_failed_token_or_install_that_skipped_the_reading_keeps_its_one_re_run(self):
        for failed in ("##[error]Failed to create token for \"bureau\": 401",
                       "##[error]Claude Code did not install: claude --version did not answer"):
            with self.subTest(failed=failed):
                log = (f"call / bureau-card: DRE-77\tEarlier\t2026-12-31T17:00:00.1234567Z {failed}\n"
                       + _log(READING_OUTCOME="skipped", JOB_STATUS="failure",
                              STEP_FAILED="true"))
                got = _decide(log)
                self.assertEqual(("true", medic_retry.RULE_NONE), (got["retry"], got["rule"]))

    def test_a_missing_screen_keeps_its_one_re_run_alone_or_beside_a_canceled_reading(self):
        for reading in ("success", "cancelled"):
            with self.subTest(reading=reading):
                got = _decide(_log(READING_OUTCOME=reading, SCREEN_ASKED="true",
                                   LOCAL_DECLARED="false", LOCAL_STATUS=""))
                self.assertEqual(("true", medic_retry.RULE_NONE), (got["retry"], got["rule"]))


if __name__ == "__main__":
    unittest.main()
