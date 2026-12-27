"""RED-first (DRE-9487): a plan run's diagnosis goes to its epic, never moves it,
and still reaches a person — and the medic re-runs a plan run only if nobody
else has.

A plan run is a `repository_dispatch` on the default branch, so its head branch
names no card. The retry gate already knew the epic — `card_for_run(branch,
log_text)` reads `bureau-card: DRE-N` off the plan job's name in the failed log
(DRE-3223) — but `medic_retry.py diagnosis-target` read the head branch alone,
so on 2026-12-01 run 46696542091's diagnosis resolved to `kind=notice`, the
step came out `none`, and "Resume the failed run once" was skipped.

What this file pins, in the `diagnose` job of medic.yml:

  1. `diagnosis_target` resolves through `card_for_run`, the gate's own
     function, and the target step fetches the failed log and passes it as
     `--log`. A run whose branch and log name no card keeps today's path.
  2. A plan run's diagnosis never moves its epic: the three card-moving steps
     are skipped for `Agent Plan`, and the medic's receipt says ` moved=no`
     with the epic's lane. Every other workflow's conditions are unchanged.
  3. A plan run the medic did not restart still reaches a person: "Deliver
     the diagnosis" posts the report on the epic AND raises the console
     notice it raises today, unless the run was resumed, or `attempt-current`
     says someone else already re-ran it.
  4. `attempt-current` gates "Resume the failed run once" for a plan run, and
     a resume that started posts the shared `transient-infrastructure`
     receipt on the epic once.

The steps are run as the job runs them — in file order, each `if:` evaluated
against what the steps before it wrote — with every Linear, GitHub and
card-PR call a stub that logs what it was asked (the harness of
tests/test_medic_acts_on_diagnosis.py, extended to the steps this card adds).

Run: cd bureau-pipeline && python3 -m pytest tests/test_medic_plan_diagnosis_target.py -v
"""

from __future__ import annotations

import contextlib
import io
import itertools
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import linear_ops  # noqa: E402
import medic_next_step  # noqa: E402
import medic_retry  # noqa: E402
import plan_restart  # noqa: E402
from test_medic_acts_on_diagnosis import STUBS, STUB_GH, STUB_HEAD, _runs  # noqa: E402
from test_medic_plan_rotation_rerun import EPIC, MINT_LOG, ROTATION_LOG, RUN_ID  # noqa: E402

MEDIC = ROOT / ".github" / "workflows" / "medic.yml"
REPORT = ".bureau-pipeline/medic-report.md"
VERDICT = ".bureau-pipeline/medic-verdict.txt"
RUN_URL = f"https://github.com/dreadnought-foundry/agent-bureau/actions/runs/{RUN_ID}"
PLAN_PATH = ".github/workflows/agent-plan.yml"
REPORT_TEXT = "The planner's Claude token was revoked mid-run.\n\nTechnical: a 401.\n"
CLASS_OF = {"requeue-once": "transient-infrastructure",
            "send-to-planning": "bad-card",
            "fix-path": "bad-code",
            "ask-person": "platform-fault"}
MOVING = ("planning", "redmain", "ask")


def _steps() -> list:
    return yaml.safe_load(MEDIC.read_text(encoding="utf-8"))["jobs"]["diagnose"]["steps"]


def _step(step_id: str) -> dict:
    return next(s for s in _steps() if s.get("id") == step_id)


def _index(step_id: str) -> int:
    return next(i for i, s in enumerate(_steps()) if s.get("id") == step_id)


def _flat(text) -> str:
    return " ".join(str(text).split())


# ── 1. diagnosis_target ─────────────────────────────────────────────────────
def target_cli(branch: str, log_text: str | None, *, workflow: str = "Agent Plan",
               repair: str | None = None, search_error: Exception | None = None) -> tuple:
    """`medic_retry.py diagnosis-target` as the target step calls it, with the
    card read and the repair-card search faked. The printed keys, the card
    reads made, and stderr."""
    with tempfile.TemporaryDirectory() as raw:
        argv = ["diagnosis-target", "--branch", branch, "--workflow", workflow,
                "--head-sha", "a1b2c3d4e5f6a1b2c3d4", "--default-branch", "main",
                "--snapshot", str(Path(raw) / "snap.json")]
        if log_text is not None:
            path = Path(raw) / "medic-target-log.txt"
            path.write_text(log_text, encoding="utf-8")
            argv += ["--log", str(path)]
        finder = (mock.patch.object(linear_ops, "find_open", side_effect=search_error)
                  if search_error else
                  mock.patch.object(linear_ops, "find_open", return_value=repair))
        buf, err = io.StringIO(), io.StringIO()
        with mock.patch.object(medic_retry, "card_facts",
                               return_value={"state": "In Progress", "labels": [],
                                             "comments": []}) as read, finder, \
                contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
            rc = medic_retry.main(argv)
    assert rc == 0, rc
    out = dict(ln.split("=", 1) for ln in buf.getvalue().splitlines() if "=" in ln)
    return out, [c.args[0] for c in read.call_args_list], err.getvalue()


class TheDiagnosisTargetTest(unittest.TestCase):
    def test_a_plan_runs_diagnosis_goes_to_its_epic(self):
        out, reads, _ = target_cli("main", ROTATION_LOG)
        self.assertEqual("card", out["kind"])
        self.assertEqual(EPIC, out["target"])
        self.assertEqual([EPIC], reads)

    def test_the_gate_and_the_diagnosis_name_the_same_card(self):
        for branch, log in (("main", ROTATION_LOG), ("main", MINT_LOG),
                            ("agent/DRE-123-x", "x\tstep\t2026-12-01T18:00:00.0Z bureau-card: DRE-456\n")):
            with self.subTest(branch=branch):
                out, _, _ = target_cli(branch, log)
                self.assertEqual(medic_retry.card_for_run(branch, log), out["target"])

    def test_a_build_run_keeps_its_branchs_card(self):
        log = "build\tRun claude\t2026-12-01T18:00:00.0000000Z bureau-card: DRE-456\n"
        out, _, _ = target_cli("agent/DRE-123-x", log, workflow="Agent Task")
        self.assertEqual(("card", "DRE-123"), (out["kind"], out["target"]))

    def test_a_default_branch_run_whose_log_names_no_card_is_a_notice(self):
        log = "tests\tRun the suite\t2026-12-01T18:00:00.0000000Z ##[error]exit code 1\n"
        out, reads, _ = target_cli("main", log, workflow="Pipeline Tests")
        self.assertEqual(("notice", ""), (out["kind"], out["target"]))
        self.assertEqual([], reads)

    def test_or_the_repair_card_when_it_is_open(self):
        log = "tests\tRun the suite\t2026-12-01T18:00:00.0000000Z ##[error]exit code 1\n"
        out, reads, _ = target_cli("main", log, workflow="Pipeline Tests", repair="DRE-6511")
        self.assertEqual(("repair-card", "DRE-6511"), (out["kind"], out["target"]))

    def test_a_search_that_failed_is_unknown_as_before(self):
        out, _, _ = target_cli("main", "", workflow="Pipeline Tests",
                               search_error=RuntimeError("503"))
        self.assertEqual("unknown", out["kind"])

    def test_no_log_flag_and_an_empty_log_are_todays_path(self):
        for log in (None, ""):
            with self.subTest(log=log):
                out, _, _ = target_cli("main", log)
                self.assertEqual(("notice", ""), (out["kind"], out["target"]))

    def test_the_function_takes_the_logs_text(self):
        with mock.patch.object(medic_retry, "card_facts", return_value={}):
            found = medic_retry.diagnosis_target("main", "Agent Plan", "",
                                                 log_text=ROTATION_LOG)
        self.assertEqual(("card", EPIC), (found["kind"], found["target"]))


# ── 2. the target step ──────────────────────────────────────────────────────
TARGET_GH = """#!/usr/bin/env bash
echo "gh $*" >> "$CALLS"
if [ "${FAKE_LOG_RC:-0}" != 0 ]; then echo "HTTP 502: Bad Gateway" >&2; exit "$FAKE_LOG_RC"; fi
printf '%s' "$FAKE_LOG"
echo "a warning gh printed" >&2
"""

TARGET_MEDIC_RETRY = """#!/usr/bin/env python3
import os, shutil, sys
args = sys.argv[1:]
with open(os.environ["CALLS"], "a", encoding="utf-8") as f:
    f.write("medic_retry.py " + " ".join(args) + "\\n")
log = args[args.index("--log") + 1] if "--log" in args else ""
if log:
    shutil.copy(log, os.environ["SEEN_LOG"])
print("kind=card")
print("target=DRE-9339")
print("title=Pipeline failure: Agent Plan")
"""


def run_target_step(*, log="the failed log\n", log_rc=0) -> dict:
    step = _step("target")
    values = {
        "secrets.LINEAR_API_KEY": "test-key",
        "github.token": "test-token",
        "github.repository": "dreadnought-foundry/agent-bureau",
        "github.event.workflow_run.id": RUN_ID,
        "github.event.workflow_run.head_branch": "main",
        "github.event.workflow_run.name": "Agent Plan",
        "github.event.workflow_run.event": "repository_dispatch",
        "github.event.workflow_run.head_repository.full_name": "dreadnought-foundry/agent-bureau",
        "github.event.workflow_run.head_sha": "a1b2c3",
        "github.event.repository.default_branch": "main",
    }

    def render(text):
        def sub(m):
            key = m.group(1).strip()
            if key not in values:
                raise AssertionError(f"the step reads {key!r}, which this test does not fake")
            return values[key]
        return re.sub(r"\$\{\{\s*([^}]+?)\s*\}\}", sub, text)

    with tempfile.TemporaryDirectory() as raw:
        td = Path(raw)
        scripts, bin_ = td / ".bureau-pipeline" / "scripts", td / "bin"
        scripts.mkdir(parents=True)
        bin_.mkdir()
        (scripts / "medic_retry.py").write_text(TARGET_MEDIC_RETRY, encoding="utf-8")
        (bin_ / "gh").write_text(TARGET_GH, encoding="utf-8")
        os.chmod(bin_ / "gh", 0o755)
        calls, output, seen = td / "calls.log", td / "output", td / "seen-log.txt"
        calls.touch()
        output.touch()
        env = {k: render(str(v)) for k, v in (step.get("env") or {}).items()}
        proc = subprocess.run(
            ["bash", "--noprofile", "--norc", "-e", "-o", "pipefail", "-c", step["run"]],
            cwd=td, capture_output=True, text=True, check=False,
            env={**os.environ, **env,
                 "PATH": f"{bin_}:{os.path.dirname(sys.executable)}:{os.environ['PATH']}",
                 "CALLS": str(calls), "SEEN_LOG": str(seen), "GITHUB_OUTPUT": str(output),
                 "GITHUB_REPOSITORY": values["github.repository"], "RUNNER_TEMP": str(td),
                 "FAKE_LOG": log, "FAKE_LOG_RC": str(log_rc)})
        return {"proc": proc,
                "calls": [ln for ln in calls.read_text(encoding="utf-8").splitlines() if ln],
                "seen": seen.read_text(encoding="utf-8") if seen.exists() else None,
                "outputs": dict(ln.split("=", 1) for ln in
                                output.read_text(encoding="utf-8").splitlines() if "=" in ln)}


class TheTargetStepReadsTheLogTest(unittest.TestCase):
    def test_it_fetches_the_failed_log_and_passes_it(self):
        done = run_target_step(log=ROTATION_LOG)
        self.assertEqual(0, done["proc"].returncode, done["proc"].stderr)
        self.assertEqual(f"gh run view {RUN_ID} --log-failed --repo dreadnought-foundry/agent-bureau",
                         done["calls"][0])
        self.assertIn("--log", done["calls"][1].split())
        # stderr is kept, as the classify step keeps it.
        self.assertEqual(ROTATION_LOG + "a warning gh printed\n", done["seen"])
        self.assertEqual(EPIC, done["outputs"]["target"])

    def test_a_fetch_that_fails_leaves_an_empty_file_and_never_a_failed_step(self):
        done = run_target_step(log_rc=1)
        self.assertEqual(0, done["proc"].returncode, done["proc"].stderr)
        self.assertEqual("", done["seen"])
        self.assertIn("--log", done["calls"][1].split())

    def test_the_run_id_reaches_the_shell_through_env(self):
        self.assertNotIn("${{", _step("target")["run"])
        self.assertEqual("${{ github.event.workflow_run.id }}", _step("target")["env"]["RUN_ID"])


# ── 3. the conditions ───────────────────────────────────────────────────────
#: Today's conditions, byte for byte — every workflow but `Agent Plan` keeps them.
TODAY = {
    "planning": ("always() && steps.target.outputs.kind == 'card' && "
                 "steps.verdict.outputs.step == 'send-to-planning' && "
                 "steps.waiting.outputs.waiting != 'true'"),
    "redmain": ("always() && steps.target.outputs.kind == 'card' && "
                "steps.verdict.outputs.step == 'ask-person' && "
                "steps.waiting.outputs.waiting != 'true'"),
    "ask": ("always() && steps.target.outputs.kind == 'card' && "
            "steps.verdict.outputs.step == 'ask-person' && "
            "steps.waiting.outputs.waiting != 'true' && "
            "steps.redmain.outputs.held != 'true'"),
    "resume": ("github.event.workflow_run.run_attempt == 2 && "
               "needs.classify.outputs.retry != 'false' && "
               "steps.verdict.outputs.step == 'requeue-once' && "
               "steps.waiting.outputs.waiting != 'true'"),
}


def _grid(names):
    for name, kind, step, waiting, held, attempt, retry, current in itertools.product(
            names, ("card", "repair-card", "notice", ""),
            (*medic_next_step.STEPS, ""), ("true", "false", None), ("true", None),
            (1, 2, 3), ("true", "false", ""), ("true", "false", None)):
        yield {"github.event.workflow_run.name": name,
               "github.event.workflow_run.run_attempt": attempt,
               "needs.classify.outputs.retry": retry,
               "steps.target.outputs.kind": kind,
               "steps.verdict.outputs.step": step,
               "steps.waiting.outputs.waiting": waiting,
               "steps.redmain.outputs.held": held,
               "steps.current.outputs.current": current}


class TheConditionsTest(unittest.TestCase):
    def test_no_card_moving_step_runs_for_a_plan_run(self):
        for sid in MOVING:
            cond = _step(sid)["if"]
            fired = [c for c in _grid(("Agent Plan",)) if _runs(cond, c)]
            self.assertEqual([], fired[:3], sid)

    def test_every_other_workflows_conditions_are_unchanged(self):
        for sid, today in TODAY.items():
            cond = _step(sid)["if"]
            for ctx in _grid(("Agent Task", "CI", "Agent Fix", "")):
                self.assertEqual(_runs(today, ctx), _runs(cond, ctx), (sid, ctx))

    def test_a_plan_runs_resume_waits_on_current_true(self):
        cond = _step("resume")["if"]
        for ctx in _grid(("Agent Plan",)):
            expected = _runs(TODAY["resume"], ctx) and ctx["steps.current.outputs.current"] == "true"
            self.assertEqual(expected, _runs(cond, ctx), ctx)

    def test_the_attempt_check_runs_only_where_a_plan_run_would_resume(self):
        cond = _step("current")["if"]
        for ctx in _grid(("Agent Plan", "Agent Task")):
            expected = (ctx["github.event.workflow_run.name"] == "Agent Plan"
                        and _runs(TODAY["resume"], ctx))
            self.assertEqual(expected, _runs(cond, ctx), ctx)

    def test_the_new_steps_sit_where_they_act(self):
        self.assertLess(_index("verdict"), _index("current"))
        self.assertLess(_index("current"), _index("resume"))
        self.assertLess(_index("resume"), _index("resume_receipt"))
        self.assertLess(_index("resume_receipt"), _index("deliver"))
        self.assertEqual(_index("target") + 1, _index("waiting"))

    def test_only_the_resume_step_reruns(self):
        rerunners = [s.get("id") for s in _steps() if "gh run rerun" in yaml.safe_dump(s)]
        self.assertEqual(["resume"], rerunners)


# ── 4. the job, run ─────────────────────────────────────────────────────────
STUB_MEDIC_RETRY = STUB_HEAD + """
if cmd == "attempt-current":
    print(os.environ.get("FAKE_CURRENT", "current=true"))
elif cmd == "restart-receipt":
    sys.exit(int(os.environ.get("FAKE_RECEIPT_RC", "0")))
elif cmd == "repair-card":
    print(os.environ.get("FAKE_REPAIR", ""))
else:
    real = os.path.join(os.environ["REAL_SCRIPTS"], "medic_retry.py")
    sys.exit(subprocess.call([sys.executable, real, *sys.argv[1:]]))
"""

SIMULATED = ("waiting", "verdict", "current", "resume", "resume_receipt", "held",
             "deliver", "planning", "redmain", "ask", "receipt")


class Run:
    def __init__(self, calls, ran, ctx, log):
        self.calls, self.ran, self.ctx, self.log = calls, ran, ctx, log

    def called(self, script, cmd=None):
        return [c for c in self.calls
                if c[0] == script and (cmd is None or c[1:2] == [cmd])]

    @property
    def comments(self):
        out = []
        for c in self.called("linear_ops.py", "comment"):
            act = next((a.split("=", 1)[1] for a in c[4:] if a.startswith("--act=")), None)
            out.append((c[2], c[3], act))
        return out

    @property
    def raises(self):
        return self.called("pipeline_notice.py", "raise")

    def flag(self, call, name):
        return [call[i + 1] for i in range(len(call) - 1) if call[i] == name]


def run_job(*, cls, workflow="Agent Plan", attempt=2, retry="true", current="current=true",
            gh_rc=0, receipt_rc=0, state="Planning", find_out="", kind="card") -> Run:
    target = EPIC if kind == "card" else ""
    ctx = {
        "secrets.LINEAR_API_KEY": "test-linear-key",
        "github.token": "test-token",
        "github.repository": "dreadnought-foundry/agent-bureau",
        "github.event.workflow_run.id": RUN_ID,
        "github.event.workflow_run.run_attempt": attempt,
        "github.event.workflow_run.html_url": RUN_URL,
        "github.event.workflow_run.name": workflow,
        "github.event.workflow_run.path": PLAN_PATH,
        "github.event.workflow_run.head_branch": "main",
        "github.event.workflow_run.head_sha": "a1b2c3",
        "github.event.workflow_run.event": "repository_dispatch",
        "github.event.repository.default_branch": "main",
        "vars.BUREAU_READ_URL": "",
        "needs.classify.outputs.retry": retry,
        "steps.app.outputs.token": "test-bot-token",
        "steps.claude.outcome": "success",
        "steps.repo.outputs.slug": "agent-bureau",
        "steps.target.outputs.kind": kind,
        "steps.target.outputs.target": target,
        "steps.target.outputs.title": "",
    }

    def render(text):
        def sub(m):
            key = m.group(1).strip()
            if key.startswith("steps."):
                return str(ctx.get(key) or "")
            if key not in ctx:
                raise AssertionError(f"the step reads {key!r}, which this test does not fake")
            return str(ctx[key])
        return re.sub(r"\$\{\{\s*([^}]+?)\s*\}\}", sub, text)

    ran, log = {}, []
    with tempfile.TemporaryDirectory() as raw:
        td = Path(raw)
        scripts, bin_ = td / ".bureau-pipeline" / "scripts", td / "bin"
        scripts.mkdir(parents=True)
        bin_.mkdir()
        for name, body in {**STUBS, "medic_retry.py": STUB_MEDIC_RETRY}.items():
            (scripts / name).write_text(body, encoding="utf-8")
            os.chmod(scripts / name, 0o755)
        (bin_ / "gh").write_text(STUB_GH, encoding="utf-8")
        os.chmod(bin_ / "gh", 0o755)
        (td / REPORT).write_text(REPORT_TEXT, encoding="utf-8")
        (td / VERDICT).write_text(cls + "\n", encoding="utf-8")
        calls, summary = td / "calls.log", td / "summary.md"
        calls.touch()
        summary.touch()
        fake = {"FAKE_THREAD": "[]", "FAKE_DUMP_RC": "0", "FAKE_GH_RC": str(gh_rc),
                "FAKE_ADVANCE": "land", "FAKE_STATE": state, "FAKE_STATE_RC": "0",
                "FAKE_FIND_OUT": find_out, "FAKE_FIND_RC": "0", "FAKE_COMMENT_RC": "0",
                "FAKE_REPAIR": "", "FAKE_CURRENT": current, "FAKE_RECEIPT_RC": str(receipt_rc)}
        for sid in sorted(SIMULATED, key=_index):
            step_ = _step(sid)
            cond = step_.get("if")
            if cond is not None and not _runs(str(cond), ctx):
                ran[sid] = False
                continue
            ran[sid] = True
            output = td / f"output-{sid}"
            output.touch()
            env = {k: render(str(v)) for k, v in (step_.get("env") or {}).items()}
            proc = subprocess.run(
                ["bash", "--noprofile", "--norc", "-e", "-o", "pipefail", "-c", step_["run"]],
                cwd=td, capture_output=True, text=True, check=False,
                env={**os.environ, **env, **fake,
                     "PATH": f"{bin_}:{os.path.dirname(sys.executable)}:{os.environ['PATH']}",
                     "PYTHONIOENCODING": "utf-8",
                     "REAL_SCRIPTS": str(ROOT / "scripts"),
                     "CALLS": str(calls), "GITHUB_OUTPUT": str(output),
                     "GITHUB_STEP_SUMMARY": str(summary), "RUNNER_TEMP": str(td)})
            if proc.returncode != 0:
                raise AssertionError(f"step {sid} exited {proc.returncode}:\n"
                                     f"{proc.stdout}\n{proc.stderr}")
            log.append(proc.stdout + proc.stderr)
            for line in output.read_text(encoding="utf-8").splitlines():
                if "=" in line:
                    k, v = line.split("=", 1)
                    ctx[f"steps.{sid}.outputs.{k}"] = v
        parsed = [json.loads(ln) for ln in calls.read_text(encoding="utf-8").splitlines() if ln]
        return Run(parsed, ran, ctx, "\n".join(log))


def _first_line(body: str) -> str:
    return body.splitlines()[0]


class ThePlanRunIsResumedTest(unittest.TestCase):
    """Attempt 2, `kind=card`, class `transient-infrastructure`, a gate
    answer that is not `false`."""

    def test_the_verdict_is_requeue_once_and_the_run_is_resumed(self):
        for retry in ("true", ""):
            with self.subTest(retry=retry):
                r = run_job(cls="transient-infrastructure", retry=retry)
                self.assertEqual("requeue-once", r.ctx["steps.verdict.outputs.step"])
                self.assertTrue(r.ran["current"])
                self.assertTrue(r.ran["resume"])
                self.assertEqual("true", r.ctx["steps.resume.outputs.resumed"])
                self.assertEqual(1, len(r.called("gh")))

    def test_the_transient_receipt_follows_the_resume(self):
        r = run_job(cls="transient-infrastructure")
        (call,) = r.called("medic_retry.py", "restart-receipt")
        self.assertEqual(EPIC, r.flag(call, "--card")[0])
        self.assertEqual(RUN_ID, r.flag(call, "--run-id")[0])
        self.assertEqual("2", r.flag(call, "--attempt")[0])
        self.assertEqual(plan_restart.CAUSE_TRANSIENT, r.flag(call, "--cause")[0])
        self.assertLess(r.calls.index(r.called("gh")[0]), r.calls.index(call))

    def test_a_resume_that_did_not_start_posts_no_receipt(self):
        r = run_job(cls="transient-infrastructure", gh_rc=1)
        self.assertEqual("false", r.ctx["steps.resume.outputs.resumed"])
        self.assertEqual([], r.called("medic_retry.py", "restart-receipt"))

    def test_a_receipt_that_fails_is_a_warning(self):
        r = run_job(cls="transient-infrastructure", receipt_rc=1)
        self.assertIn("::warning", r.log)

    def test_a_resumed_plan_run_raises_no_notice_and_posts_on_the_epic(self):
        r = run_job(cls="transient-infrastructure")
        self.assertEqual([], r.raises)
        self.assertEqual([(EPIC, REPORT_TEXT.rstrip("\n"), "run-failure-diagnosed")],
                         [c for c in r.comments if c[2] == "run-failure-diagnosed"])

    def test_another_workflows_resume_posts_no_plan_receipt(self):
        r = run_job(cls="transient-infrastructure", workflow="Agent Task")
        self.assertFalse(r.ran["current"])
        self.assertTrue(r.ran["resume"])
        self.assertFalse(r.ran["resume_receipt"])
        self.assertEqual([], r.called("medic_retry.py", "attempt-current"))


class SomeoneElseReRanItTest(unittest.TestCase):
    def test_current_false_with_a_number_resumes_nothing_and_raises_nothing(self):
        r = run_job(cls="transient-infrastructure", current="current=false latest=3")
        self.assertFalse(r.ran["resume"])
        self.assertEqual([], r.called("gh"))
        self.assertEqual([], r.called("medic_retry.py", "restart-receipt"))
        self.assertEqual([], r.raises)
        (posted,) = [b for t, b, act in r.comments if act == "run-failure-diagnosed"]
        self.assertIn(REPORT_TEXT.strip().splitlines()[0], posted)
        self.assertIn("attempt 3", posted)
        self.assertIn("did not resume", posted)

    def test_an_unread_attempt_still_raises_the_notice(self):
        r = run_job(cls="transient-infrastructure", current="current=false latest=unread")
        self.assertFalse(r.ran["resume"])
        self.assertEqual([], r.called("gh"))
        self.assertEqual(1, len(r.raises))
        self.assertEqual(1, len([c for c in r.comments if c[2] == "run-failure-diagnosed"]))

    def test_a_resume_that_did_not_start_raises_the_notice(self):
        r = run_job(cls="transient-infrastructure", gh_rc=1)
        self.assertEqual(1, len(r.raises))


class ThePlanRunReachesAPersonTest(unittest.TestCase):
    def test_every_other_step_posts_on_the_epic_and_raises_the_notice(self):
        for step, cls in (("ask-person", "platform-fault"), ("send-to-planning", "bad-card"),
                          ("fix-path", "bad-code")):
            with self.subTest(step=step):
                r = run_job(cls=cls, find_out="OPEN\thttps://github.com/o/r/pull/1")
                self.assertEqual(step, r.ctx["steps.verdict.outputs.step"])
                self.assertEqual(1, len([c for c in r.comments
                                         if c[2] == "run-failure-diagnosed" and c[0] == EPIC]))
                (raised,) = r.raises
                self.assertEqual([medic_retry.notice_key("agent-bureau", PLAN_PATH)],
                                 r.flag(raised, "--notice"))
                self.assertEqual(["WARN"], r.flag(raised, "--severity"))
                self.assertIn(EPIC, r.flag(raised, "--title")[0])

    def test_a_build_cards_diagnosis_raises_nothing_as_today(self):
        r = run_job(cls="platform-fault", workflow="Agent Task")
        self.assertEqual([], r.raises)


class TheEpicIsNeverMovedTest(unittest.TestCase):
    def test_no_move_on_any_class_and_the_receipt_says_moved_no_with_the_lane(self):
        for cls in ("platform-fault", "bad-card", "bad-code", "unreadable", "operator-action"):
            if cls not in medic_next_step.CLASSES:
                continue
            with self.subTest(cls=cls):
                r = run_job(cls=cls, state="In Progress",
                            find_out="OPEN\thttps://github.com/o/r/pull/1")
                for sid in MOVING:
                    self.assertFalse(r.ran[sid], sid)
                self.assertEqual([], r.called("linear_ops.py", "advance"))
                self.assertEqual([], r.called("hold.py"))
                receipts = [b for t, b, act in r.comments if act == "medic-next-step"]
                self.assertEqual(1, len(receipts), r.comments)
                # The step passes ` moved=no` and the epic's lane, read once.
                (rendered,) = r.called("medic_next_step.py", "receipt")
                self.assertIn("--moved-no", rendered)
                self.assertEqual(["In Progress"], r.flag(rendered, "--lane"))
                self.assertEqual([], r.flag(rendered, "--moved-to"))
                self.assertEqual(1, len(r.called("linear_ops.py", "state-of")))
                if r.ctx["steps.verdict.outputs.step"] != "fix-path":
                    # `fix-path` moves nothing by design and its line never
                    # carries it (medic_next_step.receipt); every other does.
                    self.assertTrue(_first_line(receipts[0]).endswith(" moved=no"), receipts[0])
                    self.assertIn("In Progress", receipts[0])

    def test_requeue_once_is_not_a_move(self):
        r = run_job(cls="transient-infrastructure")
        (receipt,) = [b for t, b, act in r.comments if act == "medic-next-step"]
        self.assertFalse(_first_line(receipt).endswith(" moved=no"), receipt)

    def test_a_build_card_is_still_moved(self):
        r = run_job(cls="bad-card", workflow="Agent Task")
        self.assertTrue(r.ran["planning"])
        self.assertEqual(1, len(r.called("linear_ops.py", "advance")))


if __name__ == "__main__":
    unittest.main()
