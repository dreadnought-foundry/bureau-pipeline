"""Promote Channel goes red when `stable` has stood more than a day behind
`main` with no proven commit (DRE-10930).

From 2026-12-13 3:22 PM PT no commit on `main` after 48fafde carried a green
`integration-harness` status, because the harness's critic could not sign in.
Every Promote Channel run in those two days concluded `success` while
promoting nothing (`no-harness-stamp`), so the run list looked healthy while
`main` drifted 134 commits past `stable`.

What these pin:

  * the verdict (`promote_channel.staleness`) — stale only when the decision
    does not promote, `stable` is behind `main`, the held-since time is MORE
    than `STALE_AFTER_HOURS` before now, and no commit newer than `stable` is
    proven; a deliberate hold, an unread time and an unread proof are never
    stale;
  * the held-since time is the oldest unpromoted FIRST-PARENT commit's time,
    never the age of the commit `stable` points at;
  * `promote_channel.py stale`, the run step's command, exits 1 with one
    `::error::` line opening `channel-stale:` and naming the hours, the
    commits ahead and the refusal; an unread time is one `::warning::` and 0;
  * the decision module still makes no network or git call;
  * promote-channel.yml's step reads the time with `channel_hold.py since` on
    `github.token`, and no step before "Decide" fetches deeper, fetches tags
    or runs `git rev-list` for it.
"""
from __future__ import annotations

import io
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
import urllib.request
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import promote_channel as pc  # noqa: E402

WORKFLOW = ROOT / ".github" / "workflows" / "promote-channel.yml"
NOW = datetime(2026, 12, 16, 18, 0, tzinfo=timezone.utc)
STEP = "Is the channel stale?"


def ago(hours: float) -> datetime:
    return NOW - timedelta(hours=hours)


def verdict(**kw):
    """The verdict for an ordinary refused run, `kw` overriding a part."""
    args = dict(promote=False, outcome=pc.OUTCOME_UNPROVEN, hold="",
                since=ago(25), ahead=134, proven=False, now=NOW)
    args.update(kw)
    return pc.staleness(**args)


def since_line(since: datetime | str, ahead: int | str) -> str:
    when = since if isinstance(since, str) else since.strftime("%Y-%m-%dT%H:%M:%SZ")
    return f"channel-hold-since: since={when} ahead={ahead}"


def run_stale(*, promote="false", outcome=pc.OUTCOME_UNPROVEN, hold="",
              since=None, proven="channel-hold-proven: proven=none"):
    """`promote_channel.py stale`, the command the run step runs."""
    argv = ["stale", "--promote", promote, "--outcome", outcome, "--hold", hold,
            "--hold-since", since if since is not None else since_line(ago(25), 134),
            "--hold-proven", proven, "--now", "2026-12-16T18:00:00Z"]
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = pc.main(argv)
    return code, out.getvalue(), err.getvalue()


# ── the verdict ─────────────────────────────────────────────────────────────


class TheVerdictTest(unittest.TestCase):
    def test_the_constants(self):
        self.assertEqual(pc.STALE_AFTER_HOURS, 24)
        self.assertEqual(pc.STALE_MARKER, "channel-stale:")

    def test_twenty_five_hours_behind_and_nothing_proven_is_stale(self):
        v = verdict()
        self.assertTrue(v.stale)
        self.assertEqual(v.level, "error")
        self.assertTrue(v.line.startswith(pc.STALE_MARKER), v.line)
        self.assertIn("25 hours", v.line)
        self.assertIn("134 first-parent commits", v.line)
        self.assertIn(pc.OUTCOME_UNPROVEN, v.line)

    def test_twenty_three_hours_is_not_stale(self):
        v = verdict(since=ago(23))
        self.assertFalse(v.stale)
        self.assertNotEqual(v.level, "error")

    def test_exactly_a_day_is_not_yet_more_than_a_day(self):
        self.assertFalse(verdict(since=ago(24)).stale)
        self.assertTrue(verdict(since=ago(24) - timedelta(seconds=1)).stale)

    def test_the_held_since_time_is_the_reading_not_stables_commit_age(self):
        """`stable` points at a commit made three days ago, and the one
        change it lacks landed an hour ago: read through `channel_hold.py
        since`, the hold is an hour old, and the run stays green."""
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import channel_hold
        from test_channel_hold import REPO, FakeGitHub, commit

        stable, newer = "5" * 40, "6" * 40
        fake = FakeGitHub(stable=stable, main=newer, commits=[
            commit(stable, ago(72).strftime("%Y-%m-%dT%H:%M:%SZ"), "4" * 40),
            commit(newer, ago(1).strftime("%Y-%m-%dT%H:%M:%SZ"), stable),
        ])
        out = io.StringIO()
        with redirect_stdout(out), \
                mock.patch.object(channel_hold, "_now", return_value=NOW):
            self.assertEqual(channel_hold.main(["since", "--repo", REPO],
                                               reader=fake), 0)
        line = out.getvalue().strip()
        self.assertEqual(line, since_line(ago(1), 1))
        self.assertFalse(verdict(since=ago(1), ahead=1).stale)
        code, printed, _err = run_stale(since=line)
        self.assertEqual(code, 0)
        self.assertNotIn("::error", printed)

    def test_an_unread_held_since_time_is_not_stale_and_warns(self):
        v = verdict(since=pc.SINCE_UNKNOWN, ahead=None)
        self.assertFalse(v.stale)
        self.assertEqual(v.level, "warning")
        self.assertIn("could not be read", v.line)

    def test_a_deliberate_hold_is_never_stale(self):
        for hours in (25, 72, 24 * 30):
            with self.subTest(hours=hours):
                self.assertFalse(verdict(since=ago(hours), outcome=pc.OUTCOME_HELD,
                                         hold="DRE-1 rebuilding the sandbox").stale)
                self.assertFalse(verdict(since=ago(hours),
                                         hold="DRE-1 rebuilding the sandbox").stale)
                self.assertFalse(verdict(since=ago(hours),
                                         outcome=pc.OUTCOME_HELD).stale)

    def test_an_unread_hold_is_a_warning_and_never_a_persons_pause(self):
        for kw in ({"outcome": pc.OUTCOME_HOLD_UNREAD},
                   {"hold": pc.HOLD_UNREAD}):
            with self.subTest(**kw):
                v = verdict(since=ago(72), **kw)
                self.assertFalse(v.stale)
                self.assertEqual(v.level, "warning")
                self.assertIn("could not be read", v.line)
                self.assertNotIn("on purpose", v.line)

    def test_stable_not_behind_main_is_never_stale(self):
        for hours in (25, 72, 24 * 30):
            with self.subTest(hours=hours):
                self.assertFalse(verdict(since=None, ahead=0).stale)
                self.assertFalse(verdict(since=ago(hours), ahead=0).stale)

    def test_a_proven_commit_newer_than_stable_is_not_stale(self):
        v = verdict(since=ago(72), proven=True)
        self.assertFalse(v.stale)

    def test_an_unread_proof_is_not_stale_and_warns(self):
        v = verdict(since=ago(72), proven=None)
        self.assertFalse(v.stale)
        self.assertEqual(v.level, "warning")

    def test_a_promoting_decision_is_never_stale(self):
        for outcome in pc.PROMOTING_OUTCOMES:
            with self.subTest(outcome=outcome):
                self.assertFalse(verdict(promote=True, outcome=outcome).stale)

    def test_every_other_refusal_can_be_stale(self):
        for outcome in (pc.OUTCOME_FAILED, pc.OUTCOME_CANCELLED,
                        pc.OUTCOME_BLOCKED, pc.OUTCOME_INCONCLUSIVE,
                        pc.OUTCOME_UNIT_RED, pc.OUTCOME_NOT_AHEAD):
            with self.subTest(outcome=outcome):
                v = verdict(outcome=outcome)
                self.assertTrue(v.stale)
                self.assertIn(outcome, v.line)


# ── the run step's command ──────────────────────────────────────────────────


class TheStaleCommandTest(unittest.TestCase):
    def test_a_stale_channel_exits_non_zero_with_one_error_line(self):
        code, out, _err = run_stale()
        self.assertEqual(code, 1)
        errors = [l for l in out.splitlines() if l.startswith("::error")]
        self.assertEqual(len(errors), 1, out)
        message = errors[0].split("::", 2)[2]
        self.assertTrue(message.startswith(pc.STALE_MARKER), errors[0])
        self.assertIn("25 hours", message)
        self.assertIn("134 first-parent commits", message)
        self.assertIn(pc.OUTCOME_UNPROVEN, message)
        self.assertNotIn("::warning", out)

    def test_twenty_three_hours_stays_green(self):
        code, out, _err = run_stale(since=since_line(ago(23), 134))
        self.assertEqual(code, 0)
        self.assertNotIn("::error", out)
        self.assertNotIn(pc.STALE_MARKER, out)

    def test_stable_promoted_an_hour_ago_onto_an_old_commit_stays_green(self):
        code, out, _err = run_stale(since=since_line(ago(1), 1))
        self.assertEqual(code, 0)
        self.assertNotIn("::error", out)

    def test_an_unread_time_prints_one_warning_and_stays_green(self):
        for line in ("channel-hold-since: since=unknown ahead=unknown", "",
                     "garbage"):
            with self.subTest(line=line):
                code, out, _err = run_stale(since=line, proven="")
                self.assertEqual(code, 0)
                self.assertEqual(out.count("::warning"), 1, out)
                self.assertIn("held-since time could not be read", out)
                self.assertNotIn("::error", out)
                self.assertNotIn(pc.STALE_MARKER, out)

    def test_the_hold_stays_green(self):
        code, out, _err = run_stale(outcome=pc.OUTCOME_HELD, hold="DRE-1 paused",
                                    since=since_line(ago(240), 300))
        self.assertEqual(code, 0)
        self.assertNotIn("::error", out)

    def test_carried_stays_green(self):
        code, out, _err = run_stale(
            since="channel-hold-since: since=none ahead=0", proven="")
        self.assertEqual(code, 0)
        self.assertNotIn("::", out)

    def test_a_proven_newer_commit_stays_green(self):
        code, out, _err = run_stale(
            since=since_line(ago(72), 10),
            proven="channel-hold-proven: proven=" + "a" * 40)
        self.assertEqual(code, 0)
        self.assertNotIn("::error", out)

    def test_a_promotion_stays_green(self):
        code, out, _err = run_stale(promote="true", outcome=pc.OUTCOME_PROMOTING)
        self.assertEqual(code, 0)
        self.assertNotIn("::", out)


# ── the decision module stays pure ──────────────────────────────────────────


class TheDecisionMakesNoCallTest(unittest.TestCase):
    def test_the_verdict_and_its_command_make_no_network_or_git_call(self):
        def refuse(*_a, **_k):
            raise AssertionError("the decision reached outside the process")

        with mock.patch.object(subprocess, "run", refuse), \
                mock.patch.object(subprocess, "Popen", refuse), \
                mock.patch.object(socket, "socket", refuse), \
                mock.patch.object(socket, "create_connection", refuse), \
                mock.patch.object(urllib.request, "urlopen", refuse):
            self.assertTrue(verdict().stale)
            self.assertEqual(run_stale()[0], 1)
            self.assertEqual(run_stale(since="")[0], 0)
            decision = pc.evaluate({}, "a" * 40, conclusion="failure",
                                   branch="main")
            self.assertEqual(decision.outcome, pc.OUTCOME_FAILED)


# ── promote-channel.yml ─────────────────────────────────────────────────────


def _steps() -> list:
    return yaml.safe_load(WORKFLOW.read_text())["jobs"]["promote"]["steps"]


def _names() -> list:
    return [s.get("name", "") for s in _steps()]


class TheWorkflowTest(unittest.TestCase):
    def setUp(self):
        self.steps = _steps()
        self.names = _names()
        self.step = self.steps[self.names.index(STEP)]

    def test_the_step_runs_since_on_the_jobs_own_token(self):
        self.assertIn("scripts/channel_hold.py since --repo", self.step["run"])
        self.assertEqual(self.step["env"]["GH_TOKEN"], "${{ github.token }}")

    def test_the_step_comes_after_decide_and_every_receipt(self):
        at = self.names.index(STEP)
        for before in ("Decide", "Move the channel", "Record the release",
                       "Record the decision", "Say what happened",
                       "Say the summary was not written"):
            self.assertGreater(at, self.names.index(before), before)
        # The blocked check keeps the last word on its own two outcomes: the
        # run it fails is red for a reason the medic still retries, so this
        # step does not run for them and never talks over that red.
        self.assertEqual(self.names[at + 1:], ["Fail a run the blocked check held"])
        cond = " ".join(str(self.step["if"]).split())
        for outcome in (pc.OUTCOME_MIRROR_BLOCKED, pc.OUTCOME_UNIT_UNPROVEN):
            self.assertIn(f"steps.decide.outputs.outcome != '{outcome}'", cond)

    def test_it_hands_the_verdict_the_decision_and_the_hold(self):
        env = self.step["env"]
        self.assertEqual(env["PROMOTED"], "${{ steps.decide.outputs.promote }}")
        self.assertEqual(env["OUTCOME"], "${{ steps.decide.outputs.outcome }}")
        # The hold the decision weighed, not only the one the run was queued with.
        self.assertEqual(env["HOLD"],
                         "${{ steps.hold_now.outputs.hold || vars.CHANNEL_HOLD }}")
        run = self.step["run"]
        for flag in ("-m promote_channel stale", "--promote", "--outcome",
                     "--hold", "--hold-since", "--hold-proven"):
            self.assertIn(flag, run)

    def test_it_runs_on_main_and_dispatch_runs_that_did_not_promote(self):
        cond = " ".join(str(self.step["if"]).split())
        self.assertIn("steps.decide.outputs.promote != 'true'", cond)
        self.assertIn("github.event_name == 'workflow_dispatch'", cond)
        self.assertIn("github.event.workflow_run.head_branch == 'main'", cond)

    def test_no_step_before_decide_reads_the_hold_through_git(self):
        before = self.steps[:self.names.index("Decide")]
        for step in before:
            with self.subTest(step=step.get("name") or step.get("uses")):
                options = step.get("with") or {}
                self.assertNotIn("fetch-depth", options)
                self.assertNotIn("fetch-tags", options)
                run = step.get("run") or ""
                self.assertNotIn("git rev-list", run)
                self.assertNotIn("--tags", run)
                self.assertNotIn("refs/tags", run)
        run = self.step["run"]
        self.assertNotIn("git ", run)
        self.assertNotIn("fetch-depth", yaml.safe_dump(self.step))

    def test_the_workflow_never_spells_the_marker(self):
        """A failed step's script is printed into its log, and the medic
        reads that log for the marker: only the verdict may print it."""
        self.assertNotIn(pc.STALE_MARKER, WORKFLOW.read_text())

    def test_the_by_hand_wiring_still_finds_the_decision_first(self):
        """test_promote_channel_by_hand finds the decision as the first step
        naming `promote_channel.py`; this step runs it as a module."""
        self.assertNotIn("promote_channel.py", self.step["run"])

    def _run_step(self, since_out: str, proven_out: str, *, promote="false",
                  outcome=pc.OUTCOME_UNPROVEN, hold=""):
        """The step's own script, with `channel_hold.py` answering fixed
        lines and the real `promote_channel` deciding."""
        with tempfile.TemporaryDirectory() as tmp:
            scripts = Path(tmp) / "scripts"
            scripts.mkdir()
            for name in ("promote_channel.py", "mirror_check.py"):
                shutil.copy(ROOT / "scripts" / name, scripts / name)
            # `None` is a reading that crashed: a traceback and exit 1.
            (scripts / "channel_hold.py").write_text(
                "import sys\n"
                f"line = {since_out!r} if sys.argv[1] == 'since' else {proven_out!r}\n"
                "if line is None:\n"
                "    raise SystemExit('Traceback: the reading crashed')\n"
                "print(line)\n")
            env = {key: "" for key in self.step["env"]}
            env.update(PROMOTED=promote, OUTCOME=outcome, HOLD=hold,
                       PYTHONPATH="scripts", GITHUB_REPOSITORY="o/r",
                       PATH=os.environ.get("PATH", "/usr/bin:/bin"))
            proc = subprocess.run(["bash", "-e", "-c", self.step["run"]], cwd=tmp,
                                  env=env, capture_output=True, text=True,
                                  timeout=60)
        return proc

    def test_the_step_goes_red_on_a_stale_channel(self):
        old = (datetime.now(timezone.utc) - timedelta(hours=49)).strftime(
            "%Y-%m-%dT%H:%M:%SZ")
        proc = self._run_step(f"channel-hold-since: since={old} ahead=134",
                              "channel-hold-proven: proven=none")
        self.assertEqual(proc.returncode, 1, proc.stderr)
        errors = [l for l in proc.stdout.splitlines() if l.startswith("::error::")]
        self.assertEqual(len(errors), 1, proc.stdout)
        self.assertTrue(errors[0].startswith(f"::error::{pc.STALE_MARKER}"))
        self.assertIn("49 hours", errors[0])
        self.assertIn("134", errors[0])
        self.assertIn(pc.OUTCOME_UNPROVEN, errors[0])

    def test_the_step_stays_green_with_one_warning_on_an_unread_time(self):
        proc = self._run_step("channel-hold-since: since=unknown ahead=unknown",
                              "channel-hold-proven: proven=none")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.count("::warning"), 1, proc.stdout)
        self.assertNotIn("::error", proc.stdout)

    def test_the_step_stays_green_when_the_reading_crashes(self):
        proc = self._run_step(None, None)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.count("::warning"), 1, proc.stdout)


if __name__ == "__main__":
    unittest.main()
