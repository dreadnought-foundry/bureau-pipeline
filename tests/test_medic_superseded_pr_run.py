"""Regression pin (DRE-10783): the medic ignores a failed `pull_request` run on
a commit the pull request has already moved past.

On 2026-12-14 at 5:04 PM PT the medic parked DeltaSolv card DRE-10544 in
Triage over CI run 49433656299. That run tested `06f9abd`, the branch's
test-first commit, which fails by design; the pull request (#367) was already
at `5701dfb`, whose own CI run was going. The card was parked for a failure
that no longer described the pull request, and a person moved it back.

DRE-6882's superseded rule read only a `push` run on the default branch. This
card widens that one rule — same string, `superseded-on-default` — to a
`pull_request` run whose head repository is this repository:

  * the retry gate reads the HEAD BRANCH's tip (one call) and, when the run's
    commit is no longer it, declines the retry: no rerun, no refusal receipt,
    no diagnosis, one sentence in the medic's own run summary;
  * the diagnosis can run twenty minutes, so the `diagnose` job asks again
    after its verdict (step `moved`), and a late supersession skips every
    step that acts on the card;
  * a commit at the tip, a tip that could not be read and a fork's run keep
    today's retry and diagnosis.
"""

import contextlib
import io
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

os.environ.setdefault("LINEAR_API_KEY", "test-key")

import medic_retry  # noqa: E402
import runner_service  # noqa: E402

MEDIC = os.path.join(ROOT, ".github", "workflows", "medic.yml")

REPO = "dreadnought-foundry/deltasolv"
FORK = "someone-else/deltasolv"
DEFAULT = "main"
BRANCH = "agent/DRE-10544-photo-quality"
# The executed gate step reads the real card door; a branch that names no card
# keeps it off Linear, and the tip read is the same call for any branch.
GATE_BRANCH = "feature/photo-quality"
CARD = "DRE-10544"
RUN_ID = "49433656299"
# The test-first commit the failed run tested, and the head the PR moved to.
HEAD_SHA = "06f9abd3c1e2b4a5968778695a4b3c2d1e0f9a8b"
TIP_SHA = "5701dfb8e9d0c1b2a3948576a6b5c4d3e2f1a0b9"

# A failed CI run on the test-first commit: the test imports a module the next
# commit adds. An ordinary test failure — the path to the diagnosis.
FAILED_LOG = (
    "test\tRun the suite\t2026-12-15T01:02:12.1000000Z "
    "FAILED mobile/src/capture/photoQuality.test.ts - Cannot find module "
    "'./photoQuality'\n"
    "test\tRun the suite\t2026-12-15T01:02:12.2000000Z "
    "##[error]Process completed with exit code 1.\n"
)

#: The six steps of `diagnose` that act on the card (DRE-10783 item 4).
CARD_ACTING = ("resume", "deliver", "planning", "redmain", "ask", "receipt")


def _decide(*, event="pull_request", branch=BRANCH, head_repository=REPO,
            head_sha=HEAD_SHA, tip_sha=TIP_SHA, attempt="1", err=None):
    """`medic_retry.py decide` as medic.yml's gate step runs it, with the
    card read faked as an unparked card in progress."""
    with tempfile.NamedTemporaryFile("w", suffix=".log", delete=False) as f:
        f.write(FAILED_LOG)
        path = f.name
    argv = ["decide", "--branch", branch, "--log", path,
            "--run-started-at", "2026-12-15T00:58:02Z",
            "--run-id", RUN_ID, "--run-attempt", attempt,
            "--workflow", "CI",
            "--event", event, "--head-sha", head_sha,
            "--default-branch", DEFAULT, "--tip-sha", tip_sha,
            "--head-repository", head_repository, "--repository", REPO]
    out = io.StringIO()
    facts = {"state": "In Progress", "labels": [], "comments": []}
    try:
        with mock.patch.object(medic_retry, "card_facts", return_value=facts), \
                contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err if err is not None else io.StringIO()):
            rc = medic_retry.main(argv)
    finally:
        os.unlink(path)
    assert rc == 0
    return dict(line.split("=", 1) for line in out.getvalue().splitlines() if "=" in line)


# ── an Actions `if:` evaluated the way Actions evaluates it ─────────────────
_IDENT = re.compile(r"'[^']*'|\b[a-z_]+(?:\.[a-z_]+)+\b")


def _runs(condition: str, ctx: dict) -> bool:
    py = _IDENT.sub(
        lambda m: m.group(0) if m.group(0).startswith("'")
        else f"ctx.get({m.group(0)!r})", str(condition))
    py = py.replace("||", " or ").replace("&&", " and ")
    py = " ".join(py.split())
    return bool(eval(py, {"ctx": ctx, "always": lambda: True}))  # noqa: S307


def _jobs() -> dict:
    with open(MEDIC, encoding="utf-8") as f:
        return yaml.safe_load(f)["jobs"]


def _jobs_that_run(outputs: dict, *, attempt: int) -> set:
    ctx = {
        "github.event.workflow_run.conclusion": "failure",
        "github.event.workflow_run.run_attempt": attempt,
        "needs.classify.outputs.infra_crash": "false",
        "needs.classify.outputs.class": "normal",
        "needs.classify.outputs.limit": "false",
    }
    for key, value in outputs.items():
        ctx[f"needs.classify.outputs.{key}"] = value
    return {name for name, job in _jobs().items()
            if name != "classify" and _runs(job.get("if", "true"), ctx)}


def _diagnose_steps() -> list:
    return _jobs()["diagnose"]["steps"]


def _step(step_id: str) -> dict:
    return next(s for s in _diagnose_steps() if s.get("id") == step_id)


def _index(step_id: str) -> int:
    return next(i for i, s in enumerate(_diagnose_steps()) if s.get("id") == step_id)


def _flat(text) -> str:
    return " ".join(str(text).split())


GH_SHIM = r"""#!/bin/bash
printf '%s\n' "$*" >> "$SHIM_LOG"
case "$1" in
  api) case "$*" in
         *"/git/ref/heads/"*)
           [ "${FAKE_TIP_RC:-0}" = 0 ] || exit "$FAKE_TIP_RC"
           printf '%s\n' "$FAKE_TIP" ;;
         *) exit 1 ;;
       esac ;;
  run) printf '%s\n' "Run the suite" ;;
esac
exit 0
"""


def _render(text: str, values: dict) -> str:
    def sub(match):
        key = match.group(1).strip()
        if key not in values:
            raise AssertionError(f"the step reads {key!r}, which this test does not fake")
        return values[key]

    return re.sub(r"\$\{\{\s*([^}]+?)\s*\}\}", sub, text)


def _execute(step: dict, values: dict, *, tip: str, tip_rc: int = 0,
             log_text: str = FAILED_LOG):
    """Execute one medic step under the workflow's shell flags, with a fake
    `gh` and the real pipeline scripts. Returns the process, the `gh` calls,
    the `$GITHUB_OUTPUT` it wrote and its step summary."""
    env = {k: _render(str(v), values) for k, v in (step.get("env") or {}).items()}
    with tempfile.TemporaryDirectory() as raw:
        td = Path(raw)
        (td / "bin").mkdir()
        (td / "bin" / "gh").write_text(GH_SHIM)
        os.chmod(td / "bin" / "gh", 0o755)
        (td / ".bureau-pipeline").symlink_to(ROOT)
        log = td / "medic-log.txt"
        log.write_text(log_text)
        calls, output, summary = td / "calls.log", td / "output", td / "summary.md"
        for f in (calls, output, summary):
            f.touch()
        script = step["run"].replace("/tmp/medic-log.txt", str(log))
        proc = subprocess.run(
            ["bash", "--noprofile", "--norc", "-e", "-o", "pipefail", "-c", script],
            cwd=td, capture_output=True, text=True, check=False,
            env={**os.environ, **env, "PATH": f"{td / 'bin'}:{os.environ['PATH']}",
                 "SHIM_LOG": str(calls), "FAKE_TIP": tip, "FAKE_TIP_RC": str(tip_rc),
                 "GITHUB_REPOSITORY": REPO, "GITHUB_OUTPUT": str(output),
                 "GITHUB_STEP_SUMMARY": str(summary), "RUNNER_TEMP": str(td)},
        )
        written = dict(line.split("=", 1) for line in output.read_text().splitlines()
                       if "=" in line)
        return (proc, [c for c in calls.read_text().splitlines() if c], written,
                summary.read_text())


def _tip_reads(calls):
    return [c for c in calls if c.startswith("api ") and "/git/ref/heads/" in c]


def _gate(*, event="pull_request", branch=GATE_BRANCH, head_repository=REPO,
          tip=TIP_SHA, tip_rc=0):
    """The classify job's gate step, executed, with the real `medic_retry.py`."""
    step = next(s for s in _jobs()["classify"]["steps"] if s.get("id") == "r")
    values = {
        "secrets.LINEAR_API_KEY": "test-key",
        "github.event.workflow_run.head_branch": branch,
        "github.event.workflow_run.run_started_at": "2026-12-15T00:58:02Z",
        "github.event.workflow_run.id": RUN_ID,
        "github.event.workflow_run.run_attempt": "1",
        "github.event.workflow_run.name": "CI",
        "github.event.workflow_run.event": event,
        "github.event.workflow_run.head_sha": HEAD_SHA,
        "github.event.workflow_run.head_repository.full_name": head_repository,
        "github.event.repository.default_branch": DEFAULT,
        "github.token": "test-token",
        "github.event.workflow_run.path": ".github/workflows/ci.yml",
        # The columns' value forms (DRE-10979): HEAVY's in `ci`, LIGHT's in
        # `short` and `long`, each as the public repository renders it.
        runner_service.HEAVY[len("${{ fromJSON("):-len(") }}")]: '["ubuntu-latest"]',
        runner_service.LIGHT[len("${{ fromJSON("):-len(") }}")]: '["ubuntu-latest"]',
    }
    proc, calls, out, _ = _execute(step, values, tip=tip, tip_rc=tip_rc)
    return proc, calls, out


def _moved(*, event="pull_request", head_repository=REPO, tip=TIP_SHA, tip_rc=0):
    """The diagnose job's `moved` step, executed after a diagnosis."""
    values = {
        "github.token": "test-token",
        "github.event.workflow_run.head_branch": BRANCH,
        "github.event.workflow_run.id": RUN_ID,
        "github.event.workflow_run.event": event,
        "github.event.workflow_run.head_sha": HEAD_SHA,
        "github.event.workflow_run.head_repository.full_name": head_repository,
        "github.event.workflow_run.html_url": f"https://github.com/{REPO}/actions/runs/{RUN_ID}",
        "github.event.repository.default_branch": DEFAULT,
        "github.repository": REPO,
    }
    return _execute(_step("moved"), values, tip=tip, tip_rc=tip_rc)


# ── 1. the decision ─────────────────────────────────────────────────────────
class ThePullRequestDecisionTest(unittest.TestCase):
    def test_a_run_the_branch_has_moved_past_is_not_retried(self):
        out = _decide()
        self.assertEqual("false", out["retry"])
        self.assertEqual("superseded-on-default", out["rule"])
        self.assertEqual(medic_retry.RULE_SUPERSEDED, out["rule"])

    def test_the_sentence_names_the_run_both_commits_and_the_branch(self):
        detail = _decide()["detail"]
        self.assertIn(RUN_ID, detail)
        self.assertIn(HEAD_SHA[:12], detail)
        self.assertIn(TIP_SHA[:12], detail)
        self.assertNotIn(HEAD_SHA[:13], detail)
        self.assertNotIn(TIP_SHA[:13], detail)
        self.assertIn(BRANCH, detail)
        self.assertIn("pull request", detail)
        self.assertNotIn("\n", detail)

    def test_a_commit_at_the_branch_tip_keeps_its_retry(self):
        err = io.StringIO()
        out = _decide(tip_sha=HEAD_SHA, err=err)
        self.assertEqual(("true", "none"), (out["retry"], out["rule"]))
        self.assertNotIn("::warning", err.getvalue())

    def test_an_unreadable_branch_tip_keeps_the_retry_and_says_so(self):
        err = io.StringIO()
        out = _decide(tip_sha="", err=err)
        self.assertEqual(("true", "none"), (out["retry"], out["rule"]))
        said = err.getvalue()
        self.assertIn("::warning::", said)
        self.assertIn(BRANCH, said)
        self.assertIn("tip could not be read", said)

    def test_a_forks_run_is_never_read(self):
        for head_repository in (FORK, ""):
            with self.subTest(head_repository=head_repository):
                err = io.StringIO()
                out = _decide(head_repository=head_repository, err=err)
                self.assertEqual(("true", "none"), (out["retry"], out["rule"]))
                self.assertNotIn("::warning", err.getvalue())

    def test_the_head_repository_is_compared_without_case(self):
        self.assertEqual("false", _decide(head_repository=REPO.upper())["retry"])

    def test_schedule_dispatch_and_other_branch_pushes_stay_out(self):
        for event, branch in (("schedule", BRANCH), ("workflow_dispatch", BRANCH),
                              ("push", BRANCH), ("schedule", DEFAULT),
                              ("workflow_dispatch", DEFAULT)):
            with self.subTest(event=event, branch=branch):
                out = _decide(event=event, branch=branch)
                self.assertEqual(("true", "none"), (out["retry"], out["rule"]))

    def test_a_parked_card_still_outranks_it(self):
        decision = medic_retry.decide(parked_because="x", superseded="y")
        self.assertEqual(medic_retry.RULE_PARKED, decision.rule)


class TheRuleFunctionsTest(unittest.TestCase):
    def test_reads_the_tip(self):
        self.assertTrue(medic_retry.reads_the_tip(
            "pull_request", BRANCH, DEFAULT, head_repository=REPO, repository=REPO))
        self.assertTrue(medic_retry.reads_the_tip("push", DEFAULT, DEFAULT))
        for args, kwargs in (
            (("pull_request", BRANCH, DEFAULT), {"head_repository": FORK, "repository": REPO}),
            (("pull_request", BRANCH, DEFAULT), {"head_repository": "", "repository": REPO}),
            (("pull_request", BRANCH, DEFAULT), {"head_repository": REPO, "repository": ""}),
            (("pull_request", "", DEFAULT), {"head_repository": REPO, "repository": REPO}),
            (("schedule", BRANCH, DEFAULT), {"head_repository": REPO, "repository": REPO}),
            (("workflow_dispatch", BRANCH, DEFAULT), {"head_repository": REPO, "repository": REPO}),
            (("push", BRANCH, DEFAULT), {"head_repository": REPO, "repository": REPO}),
        ):
            with self.subTest(args=args, kwargs=kwargs):
                self.assertFalse(medic_retry.reads_the_tip(*args, **kwargs))

    def test_superseded_on_default_for_a_pull_request(self):
        said = medic_retry.superseded_on_default(
            "pull_request", BRANCH, DEFAULT, HEAD_SHA, TIP_SHA, run_id=RUN_ID,
            head_repository=REPO, repository=REPO)
        self.assertIn(RUN_ID, said)
        self.assertIn(BRANCH, said)
        for tip in (HEAD_SHA, ""):
            self.assertEqual("", medic_retry.superseded_on_default(
                "pull_request", BRANCH, DEFAULT, HEAD_SHA, tip,
                head_repository=REPO, repository=REPO))
        self.assertEqual("", medic_retry.superseded_on_default(
            "pull_request", BRANCH, DEFAULT, HEAD_SHA, TIP_SHA,
            head_repository=FORK, repository=REPO))


# ── 2. the gate step, executed ──────────────────────────────────────────────
class TheGateStepTest(unittest.TestCase):
    def test_the_head_repository_comes_from_env_never_inline(self):
        step = next(s for s in _jobs()["classify"]["steps"] if s.get("id") == "r")
        self.assertEqual("${{ github.event.workflow_run.head_repository.full_name }}",
                         step["env"]["HEAD_REPOSITORY"])
        self.assertIn('--head-repository "$HEAD_REPOSITORY"', step["run"])
        self.assertNotIn("${{", step["run"])

    def test_a_superseded_pull_request_run_is_declined_after_one_branch_read(self):
        proc, calls, out = _gate()
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual([f"api repos/{REPO}/git/ref/heads/{GATE_BRANCH} --jq .object.sha"],
                         _tip_reads(calls))
        self.assertEqual("false", out["retry"])
        self.assertEqual("superseded-on-default", out["rule"])
        self.assertIn(TIP_SHA[:12], out["detail"])

    def test_a_pull_request_run_at_the_tip_is_retried(self):
        proc, calls, out = _gate(tip=HEAD_SHA)
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual(1, len(_tip_reads(calls)))
        self.assertEqual(("true", "none"), (out["retry"], out["rule"]))

    def test_a_failed_branch_read_is_a_retry_and_a_warning(self):
        proc, calls, out = _gate(tip="", tip_rc=1)
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual(1, len(_tip_reads(calls)))
        self.assertEqual(("true", "none"), (out["retry"], out["rule"]))
        self.assertIn("::warning::", proc.stderr)
        self.assertIn("tip could not be read", proc.stderr)

    def test_a_forks_run_makes_no_tip_read(self):
        proc, calls, out = _gate(head_repository=FORK)
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual([], _tip_reads(calls))
        self.assertEqual(("true", "none"), (out["retry"], out["rule"]))

    def test_schedule_dispatch_and_other_pushes_make_no_tip_read(self):
        for event, branch in (("schedule", DEFAULT), ("workflow_dispatch", DEFAULT),
                              ("push", GATE_BRANCH), ("schedule", GATE_BRANCH)):
            with self.subTest(event=event, branch=branch):
                proc, calls, out = _gate(event=event, branch=branch)
                self.assertEqual(0, proc.returncode, proc.stderr)
                self.assertEqual([], _tip_reads(calls))
                self.assertEqual(("true", "none"), (out["retry"], out["rule"]))


# ── 3. the medic's jobs ─────────────────────────────────────────────────────
class TheJobsTest(unittest.TestCase):
    def test_a_superseded_run_is_not_retried_receipted_or_diagnosed(self):
        outputs = _decide()
        for attempt in (1, 2):
            with self.subTest(attempt=attempt):
                running = _jobs_that_run(dict(outputs, card=CARD), attempt=attempt)
                self.assertNotIn("retry", running)
                self.assertNotIn("retry_declined", running)
                self.assertNotIn("diagnose", running)
                self.assertIn("superseded", running)

    def test_a_test_first_failure_seen_at_the_gate_never_starts_a_diagnosis(self):
        # Attempt 2: a person re-ran the red test-first commit, and the gate
        # sees the later head. The diagnosis — what parked DRE-10544 — never
        # starts, so nothing can move the card.
        running = _jobs_that_run(dict(_decide(attempt="2"), card=CARD), attempt=2)
        self.assertNotIn("diagnose", running)
        self.assertNotIn("retry_declined", running)

    def test_a_run_at_the_tip_is_retried_then_diagnosed(self):
        outputs = dict(_decide(tip_sha=HEAD_SHA), card=CARD)
        self.assertIn("retry", _jobs_that_run(outputs, attempt=1))
        self.assertIn("diagnose", _jobs_that_run(outputs, attempt=2))
        self.assertNotIn("superseded", _jobs_that_run(outputs, attempt=1))

    def test_an_unread_tip_and_a_fork_are_retried_then_diagnosed(self):
        for kwargs in ({"tip_sha": ""}, {"head_repository": FORK}):
            with self.subTest(**kwargs):
                outputs = dict(_decide(**kwargs), card=CARD)
                self.assertIn("retry", _jobs_that_run(outputs, attempt=1))
                self.assertIn("diagnose", _jobs_that_run(outputs, attempt=2))

    def test_the_superseded_job_writes_one_sentence_and_touches_no_card(self):
        job = _jobs()["superseded"]
        step = job["steps"][0]
        self.assertIn("branch has moved past", step["name"])
        self.assertNotIn("default branch", step["name"])
        detail = _decide()["detail"]
        proc, calls, _, summary = _execute(
            step, {"needs.classify.outputs.detail": detail,
                   "github.event.workflow_run.html_url": "https://x/run"}, tip="")
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual(1, len(summary.strip().splitlines()), summary)
        self.assertIn(detail, summary)
        self.assertIn(f"::notice::{detail}", proc.stdout)
        self.assertEqual([], calls)
        body = yaml.safe_dump(job)
        for never in ("linear_ops.py", "gh run rerun", "LINEAR_API_KEY"):
            self.assertNotIn(never, body)


# ── 4. the late check, inside the diagnosis ─────────────────────────────────
def _late_ctx(superseded, *, step="ask-person") -> dict:
    return {
        "github.event.workflow_run.run_attempt": 2,
        "github.event.workflow_run.name": "CI",
        "needs.classify.outputs.retry": "true",
        "steps.target.outputs.kind": "card",
        "steps.target.outputs.target": CARD,
        "steps.verdict.outputs.step": step,
        "steps.waiting.outputs.waiting": "false",
        "steps.moved.outputs.superseded": superseded,
    }


class TheLateCheckTest(unittest.TestCase):
    def test_it_sits_directly_after_the_verdict(self):
        self.assertEqual(_index("verdict") + 1, _index("moved"))
        self.assertEqual("Has the pull request moved past the failed run?",
                         _step("moved")["name"])

    def test_it_runs_only_for_a_same_repository_pull_request_run(self):
        cond = _step("moved")["if"]
        self.assertTrue(_flat(cond).startswith("always() &&"))
        base = {"github.event.workflow_run.event": "pull_request",
                "github.event.workflow_run.head_repository.full_name": REPO,
                "github.repository": REPO}
        self.assertTrue(_runs(cond, base))
        for change in ({"github.event.workflow_run.head_repository.full_name": FORK},
                       {"github.event.workflow_run.event": "push"},
                       {"github.event.workflow_run.event": "schedule"},
                       {"github.event.workflow_run.event": "workflow_dispatch"}):
            with self.subTest(change=change):
                self.assertFalse(_runs(cond, {**base, **change}))

    def test_its_facts_come_from_env_on_the_workflow_token(self):
        # A branch ref is a `contents: read` read, which the stub grants, so it
        # rides github.token like the gate's own tip read — the bot is kept for
        # the pull-request reads no stub grants (DRE-8004,
        # tests/test_readers_on_the_pool.py).
        step = _step("moved")
        self.assertEqual("${{ github.token }}", step["env"]["GH_TOKEN"])
        self.assertNotIn("${{", step["run"])
        self.assertIn("medic_retry.py superseded", step["run"])

    def test_a_head_that_landed_during_the_diagnosis_is_read(self):
        proc, calls, out, summary = _moved()
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual([f"api repos/{REPO}/git/ref/heads/{BRANCH} --jq .object.sha"],
                         _tip_reads(calls))
        self.assertEqual("true", out["superseded"])
        self.assertIn(TIP_SHA[:12], out["detail"])
        self.assertIn(out["detail"], summary)
        self.assertIn(f"::notice::{out['detail']}", proc.stdout)

    def test_a_late_head_skips_all_six_card_steps_on_ask_person(self):
        # What parked DRE-10544: an `ask-person` verdict on the test-first
        # commit's failure, the later head already pushed.
        _, _, out, _ = _moved()
        ctx = _late_ctx(out["superseded"])
        for sid in CARD_ACTING:
            with self.subTest(step=sid):
                self.assertFalse(_runs(_step(sid)["if"], ctx), sid)
        # Every verdict, not only `ask-person`.
        for verdict in ("requeue-once", "send-to-planning", "fix-path", "ask-person"):
            ctx = _late_ctx("true", step=verdict)
            for sid in CARD_ACTING:
                with self.subTest(verdict=verdict, step=sid):
                    self.assertFalse(_runs(_step(sid)["if"], ctx), sid)

    def test_without_a_late_head_the_card_is_asked_as_today(self):
        _, _, out, _ = _moved(tip=HEAD_SHA)
        self.assertEqual("false", out["superseded"])
        ctx = _late_ctx(out["superseded"])
        for sid in ("deliver", "redmain", "ask", "receipt"):
            with self.subTest(step=sid):
                self.assertTrue(_runs(_step(sid)["if"], ctx), sid)

    def test_a_failed_read_delivers_the_diagnosis_with_a_warning(self):
        proc, calls, out, summary = _moved(tip="", tip_rc=1)
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual(1, len(_tip_reads(calls)))
        self.assertEqual("false", out["superseded"])
        self.assertIn("::warning", proc.stdout + proc.stderr)
        self.assertEqual("", summary)
        for sid in ("deliver", "ask", "receipt"):
            self.assertTrue(_runs(_step(sid)["if"], _late_ctx(out["superseded"])), sid)

    def test_each_card_step_is_gated_beside_the_wait(self):
        for sid in CARD_ACTING:
            with self.subTest(step=sid):
                self.assertIn("steps.waiting.outputs.waiting != 'true' && "
                              "steps.moved.outputs.superseded != 'true'",
                              _flat(_step(sid)["if"]))


class TheSupersededSubcommandTest(unittest.TestCase):
    def _run(self, *extra, tip=TIP_SHA, head_repository=REPO, event="pull_request"):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = medic_retry.main(
                ["superseded", "--event", event, "--branch", BRANCH,
                 "--default-branch", DEFAULT, "--head-sha", HEAD_SHA,
                 "--tip-sha", tip, "--run-id", RUN_ID,
                 "--head-repository", head_repository, "--repository", REPO, *extra])
        self.assertEqual(0, rc)
        lines = out.getvalue().splitlines()
        return lines, err.getvalue()

    def test_true_with_the_sentence(self):
        lines, _ = self._run()
        self.assertEqual(2, len(lines))
        self.assertEqual("superseded=true", lines[0])
        self.assertTrue(lines[1].startswith("detail=") and RUN_ID in lines[1])

    def test_false_at_the_tip_for_a_fork_and_on_an_unread_tip(self):
        self.assertEqual(["superseded=false", "detail="], self._run(tip=HEAD_SHA)[0])
        self.assertEqual(["superseded=false", "detail="], self._run(head_repository=FORK)[0])
        lines, err = self._run(tip="")
        self.assertEqual(["superseded=false", "detail="], lines)
        self.assertIn("::warning::", err)


# ── 5. the words that state the rule ────────────────────────────────────────
class TheRuleIsWrittenDownTest(unittest.TestCase):
    def test_the_rule_constant_says_it_covers_a_pull_request_branch(self):
        with open(os.path.join(ROOT, "scripts", "medic_retry.py"), encoding="utf-8") as f:
            source = f.read()
        before = source.split('RULE_SUPERSEDED = "superseded-on-default"', 1)[0]
        comment = " ".join(before.rsplit("\n\n", 1)[1].replace("#", " ").split())
        self.assertIn("DRE-10783", comment)
        self.assertIn("pull request", comment)

    def test_the_event_comment_withdraws_the_old_premise(self):
        with open(os.path.join(ROOT, "scripts", "medic_retry.py"), encoding="utf-8") as f:
            source = f.read()
        before = source.split('SUPERSEDED_EVENT = "push"', 1)[0]
        comment = " ".join(before.rsplit("\n\n", 1)[1].replace("#", " ").split())
        self.assertNotIn("neither is \"behind\" anything", comment)
        self.assertIn("pull_request", comment)
        self.assertIn("fork", comment)

    def test_the_superseded_job_comment_names_the_pull_request(self):
        with open(MEDIC, encoding="utf-8") as f:
            text = f.read()
        comment = text.split("\n  superseded:\n", 1)[0].rsplit("\n\n", 1)[1]
        flat = " ".join(comment.replace("#", " ").split())
        self.assertIn("DRE-10783", flat)
        self.assertIn("pull request", flat)


if __name__ == "__main__":
    unittest.main()
