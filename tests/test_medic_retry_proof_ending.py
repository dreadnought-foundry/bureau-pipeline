"""The medic and a proof run that did not do its work (DRE-13670).

A reading is canceled only when its job is. It is skipped only in a canceled
job, or because an earlier step failed. What GitHub reports for the two:

  * **A canceled job stays `cancelled`, and so does its run, even when a later
    `always()` step fails.** Observed on agent-bureau run 53065129004, January
    1, 2027: checkout `cancelled`, `Fail on a refusal` `failure`, and the job
    and the run both `cancelled`. A job at its own time limit is canceled the
    same way: bureau-pipeline run 42050047370, attempt 1, part 3, "exceeded the
    maximum execution time of 30m0s", ended `cancelled`.
  * **A run with a failed step and no cancel ends `failure`,** and the medic
    gives it its one re-run.

So a canceled proof starts no repair because no job of the medic runs on
`cancelled`, and that is what the first test holds.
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

import medic_retry  # noqa: E402
import proof_run_ending  # noqa: E402

MEDIC = ROOT / ".github" / "workflows" / "medic.yml"
ACTS_ON = ("(github.event.workflow_run.conclusion == 'failure' || "
           "github.event.workflow_run.conclusion == 'timed_out')")


def _log(**env) -> str:
    """The failed step's log as `gh run view --log-failed` prints it."""
    full = {"READING_OUTCOME": "success", "SCREEN_ASKED": "false",
            "LOCAL_DECLARED": "true", "LOCAL_STATUS": "up", "LOCAL_NOTE": "", **env}
    out = io.StringIO()
    with mock.patch.dict(os.environ, full), contextlib.redirect_stdout(out):
        code = proof_run_ending.main(["check"])
    assert code == 1, "the run ends red"
    lines = out.getvalue().replace("::error::", "##[error]").splitlines()
    lines.append("##[error]Process completed with exit code 1.")
    return "".join(f"call / bureau-card: DRE-77\tCheck\t2026-12-31T18:00:00.1234567Z {l}\n"
                   for l in lines)


def _decide(log: str) -> dict:
    facts = {"state": "Hand-work", "labels": [], "comments": []}
    out = io.StringIO()
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "log.txt"
        path.write_text(log)
        with mock.patch.object(medic_retry, "card_facts", return_value=facts), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            assert medic_retry.main(
                ["decide", "--branch", "main", "--log", str(path), "--run-id", "42",
                 "--run-attempt", "1", "--workflow", "Proof Task",
                 "--event", "repository_dispatch"]) == 0
    return dict(l.split("=", 1) for l in out.getvalue().splitlines() if "=" in l)


class CanceledRunTest(unittest.TestCase):
    def test_no_job_of_the_medic_runs_on_a_canceled_run(self):
        jobs = yaml.safe_load(MEDIC.read_text())["jobs"]
        self.assertIn("retry", jobs)
        self.assertIn("diagnose", jobs)
        for name, job in jobs.items():
            with self.subTest(job=name):
                gate = " ".join(str(job.get("if", "")).split())
                self.assertIn(ACTS_ON, gate)
                # The two conclusions above are the only ones the gate reads,
                # and every other condition narrows it.
                self.assertEqual(2, gate.count("workflow_run.conclusion"))
                before, after = gate.split(ACTS_ON)
                self.assertTrue(before == "" or before.endswith("&& "), gate)
                self.assertTrue(after == "" or after.startswith(" &&"), gate)


class StillRepairedTest(unittest.TestCase):
    def test_a_failed_token_or_install_that_skipped_the_reading_keeps_its_one_re_run(self):
        for failed in ("##[error]Failed to create token for \"bureau\": 401",
                       "##[error]Claude Code did not install: claude --version did not answer"):
            with self.subTest(failed=failed):
                log = (f"call / bureau-card: DRE-77\tEarlier\t2026-12-31T17:00:00.1234567Z {failed}\n"
                       + _log(READING_OUTCOME="skipped"))
                got = _decide(log)
                self.assertEqual(("true", medic_retry.RULE_NONE), (got["retry"], got["rule"]))

    def test_a_missing_screen_keeps_its_one_re_run(self):
        got = _decide(_log(SCREEN_ASKED="true", LOCAL_DECLARED="false", LOCAL_STATUS=""))
        self.assertEqual(("true", medic_retry.RULE_NONE), (got["retry"], got["rule"]))


if __name__ == "__main__":
    unittest.main()
