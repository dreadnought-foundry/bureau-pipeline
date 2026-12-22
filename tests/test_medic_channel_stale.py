"""A Promote Channel run that is red because `stable` is stale is the alarm
working, not a crash (DRE-10930) — the medic neither reruns it nor spends a
diagnosis on it.

From 2026-12-13 3:22 PM PT the harness proved no commit for two days, and
every Promote Channel run concluded `success` while promoting nothing. DRE-10930
turns such a run red once the hold is more than a day old, and that red is
the signal. "Promote Channel" is in self-medic.yml's watch list, so without a
class of its own every stale run — one per Pipeline Tests and Integration
Harness completion on `main` — would cost a retry and, on attempt 2, a paid
diagnosis of an alarm doing its job.

What these pin, the DRE-6467 `standing_defect` shape again:

  * `classify` answers `channel_stale` for a Promote Channel log carrying the
    line that opens with `promote_channel.STALE_MARKER`, `normal` for a
    Promote Channel log without it, the crash's own class for a log carrying
    both, and never `channel_stale` for another workflow's log;
  * the marker is imported, never a second copy of its text;
  * medic.yml's retry and diagnosis gates are false for the class, and one
    job gated on it writes one `::notice::` and re-runs and diagnoses nothing.
"""

import contextlib
import io
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import medic_classify  # noqa: E402
import promote_channel  # noqa: E402

# The gate evaluator DRE-3430 built over medic.yml's own `if:` expressions.
from test_medic_environment_hold import fired_jobs, fires  # noqa: E402

MEDIC = ROOT / ".github" / "workflows" / "medic.yml"
CLASSIFIER = ROOT / "scripts" / "medic_classify.py"
PROMOTE = "Promote Channel"
STEP = "Is the channel stale?"
STAMP = "2026-12-16T18:04:11.2345678Z"


def _line(text: str, step: str = STEP) -> str:
    """One line as `gh run view --log-failed` prints it."""
    return f"promote\t{step}\t{STAMP} {text}\n"


def _stale_line() -> str:
    return (f"{promote_channel.STALE_MARKER} stable has stood 49 hours behind "
            f"main — 134 first-parent commits ahead, refused as "
            f"{promote_channel.OUTCOME_UNPROVEN}")


def stale_log() -> str:
    """The red Promote Channel run: the step's script, the reads, the error."""
    return "".join([
        _line("\x1b[36;1m##[group]Run SINCE_LINE=\"$(python3 scripts/"
              "channel_hold.py since --repo \"$GITHUB_REPOSITORY\")\"\x1b[0m"),
        _line("channel-hold-since: since=2026-12-14T18:21:00Z ahead=134"),
        _line("channel-hold-proven: proven=none"),
        _line(f"##[error]{_stale_line()}"),
        _line("##[error]Process completed with exit code 1."),
    ])


def blocked_log() -> str:
    """A Promote Channel run red for another reason: the blocked check."""
    return "".join([
        _line("##[error]not promoting abc1234: the agent-bureau mirror check "
              "could not run", step="Fail a run the blocked check held"),
        _line("##[error]Process completed with exit code 1.",
              step="Fail a run the blocked check held"),
    ])


def outage_line() -> str:
    """GitHub's own 5xx, on the line shape `is_upstream_5xx` reads."""
    return _line("failed to get runs: HTTP 503: No server is currently "
                 "available to service your request. "
                 "(https://api.github.com/repos/o/r/actions/runs)")


def _medic() -> dict:
    return yaml.safe_load(MEDIC.read_text(encoding="utf-8"))


# ── the classifier ──────────────────────────────────────────────────────────
class ChannelStaleClassifierTest(unittest.TestCase):
    def test_a_promote_channel_log_with_the_line_is_the_class(self):
        self.assertTrue(medic_classify.is_channel_stale(PROMOTE, stale_log()))
        self.assertEqual(medic_classify.classify(PROMOTE, stale_log()),
                         "channel_stale")

    def test_the_line_printed_bare_is_the_class_too(self):
        log = _line(_stale_line())
        self.assertEqual(medic_classify.classify(PROMOTE, log), "channel_stale")

    def test_a_promote_channel_log_without_it_is_normal(self):
        self.assertEqual(medic_classify.classify(PROMOTE, blocked_log()), "normal")

    def test_a_crash_beside_the_line_keeps_the_crash_class(self):
        log = stale_log() + outage_line()
        self.assertEqual(medic_classify.classify(PROMOTE, log), "upstream_5xx")

    def test_an_out_of_memory_kill_beside_the_line_keeps_its_class(self):
        log = stale_log() + _line(
            "##[error]Process completed with exit code 137.")
        self.assertEqual(medic_classify.classify(PROMOTE, log), "out_of_memory")

    def test_another_workflows_log_carrying_the_line_is_never_the_class(self):
        for name in ("Agent Task (reusable)", "Channel Watch", "Reconcile",
                     "Pipeline Tests", "Integration Harness"):
            with self.subTest(workflow=name):
                self.assertFalse(medic_classify.is_channel_stale(name, stale_log()))
                self.assertNotEqual(
                    medic_classify.classify(name, stale_log()), "channel_stale")

    def test_the_marker_quoted_mid_line_is_not_the_class(self):
        """The marker must open the line the run printed: an echoed script
        or a quoted card body that merely mentions it is not the alarm."""
        log = _line(f"echo \"the marker is {promote_channel.STALE_MARKER} and "
                    f"nothing more\"")
        self.assertEqual(medic_classify.classify(PROMOTE, log), "normal")

    def test_the_marker_is_imported_never_copied(self):
        source = CLASSIFIER.read_text(encoding="utf-8")
        self.assertNotIn(promote_channel.STALE_MARKER, source)
        self.assertIn("promote_channel.STALE_MARKER", source)
        self.assertIs(medic_classify.promote_channel, promote_channel)

    def test_the_cli_prints_the_class_and_leaves_the_dre_1921_gate_false(self):
        with tempfile.TemporaryDirectory() as raw:
            log = Path(raw) / "medic-log.txt"
            log.write_text(stale_log(), encoding="utf-8")
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = medic_classify.main([PROMOTE, str(log)])
        self.assertEqual(rc, 0)
        self.assertIn("infra_crash=false", out.getvalue())
        self.assertIn("class=channel_stale", out.getvalue())
        self.assertIn("CHANNEL STALE", err.getvalue())

    def test_the_docstring_names_the_class(self):
        self.assertIn("channel_stale", medic_classify.__doc__)
        self.assertIn("DRE-10930", medic_classify.__doc__)


# ── medic.yml: no retry, no diagnosis, one notice, ends green ───────────────
def _context(kind: str, attempt: int) -> dict:
    return {
        "github.event.workflow_run.conclusion": "failure",
        "github.event.workflow_run.run_attempt": attempt,
        "needs.classify.outputs.infra_crash": "false",
        "needs.classify.outputs.class": kind,
        "needs.classify.outputs.limit": "false",
        "needs.classify.outputs.retry": "true",
        "needs.classify.outputs.rule": "",
        "needs.classify.outputs.card": "",
    }


class MedicChannelStaleWiringTest(unittest.TestCase):
    def setUp(self):
        self.jobs = _medic()["jobs"]

    def test_the_retry_and_diagnose_gates_are_false_for_the_class(self):
        for job in ("retry", "diagnose"):
            for attempt in (1, 2):
                with self.subTest(job=job, attempt=attempt):
                    self.assertFalse(fires(self.jobs[job]["if"],
                                           _context("channel_stale", attempt)))

    def test_the_same_gates_still_fire_for_a_normal_promote_channel_failure(self):
        self.assertTrue(fires(self.jobs["retry"]["if"], _context("normal", 1)))
        self.assertTrue(fires(self.jobs["diagnose"]["if"], _context("normal", 2)))

    def test_the_stall_records_copy_of_the_retry_gate_excludes_it_too(self):
        (step,) = [s for s in self.jobs["stall_record"]["steps"]
                   if s.get("name") == "Record the stall on the card"]
        self.assertIn("needs.classify.outputs.class != 'channel_stale'",
                      step["env"]["RETRYING"])

    def test_no_job_reruns_or_diagnoses_without_excluding_it(self):
        for name, job in self.jobs.items():
            body = yaml.safe_dump(job)
            if "gh run rerun" in body or "claude-code-action" in body:
                with self.subTest(job=name):
                    self.assertIn("class != 'channel_stale'", job.get("if", ""))

    def test_the_channel_stale_job_notices_once_and_ends_green(self):
        job = self.jobs["channel_stale"]
        self.assertIn("needs.classify.outputs.class == 'channel_stale'", job["if"])
        self.assertEqual(job.get("needs"), "classify")
        self.assertNotIn("run_attempt", job["if"])
        steps = job["steps"]
        self.assertEqual(len(steps), 1)
        run = steps[0]["run"]
        self.assertEqual(len(re.findall(r"::notice", run)), 1)
        for phrase in ("stale", "the alarm", "not a crash", "not retrying",
                       "not diagnosing", "${RUN_URL}"):
            self.assertIn(phrase, run)
        self.assertEqual(steps[0]["env"]["RUN_URL"],
                         "${{ github.event.workflow_run.html_url }}")
        body = yaml.safe_dump(job)
        for never in ("gh run rerun", "claude-code-action", "anthropics/",
                      "exit 1", "medic_diagnose", "linear_ops"):
            self.assertNotIn(never, body)

    def test_a_stale_run_fires_only_the_classifier_and_the_notice(self):
        for attempt in (1, 2, 3):
            with self.subTest(attempt=attempt):
                fired, outputs = fired_jobs(workflow_name=PROMOTE,
                                            log_text=stale_log(), attempt=attempt)
                self.assertEqual(outputs["class"], "channel_stale")
                self.assertEqual(fired, {"classify", "channel_stale"})

    def test_any_other_promote_channel_failure_keeps_its_retry_and_diagnosis(self):
        fired, outputs = fired_jobs(workflow_name=PROMOTE,
                                    log_text=blocked_log(), attempt=1)
        self.assertEqual(outputs["class"], "normal")
        self.assertIn("retry", fired)
        self.assertNotIn("channel_stale", fired)
        fired, _ = fired_jobs(workflow_name=PROMOTE, log_text=blocked_log(),
                              attempt=2)
        self.assertIn("diagnose", fired)

    def test_self_medic_still_watches_promote_channel(self):
        text = (ROOT / ".github" / "workflows" / "self-medic.yml").read_text()
        watched = yaml.safe_load(text)[True]["workflow_run"]["workflows"]
        self.assertIn(PROMOTE, watched)


if __name__ == "__main__":
    unittest.main()
