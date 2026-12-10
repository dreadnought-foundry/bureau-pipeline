"""The triage pass's own workflow (DRE-9967): `.github/workflows/bug-triage.yml`.

`scripts/bug_triage.py run` (DRE-9965) rates every open bug. This file holds
the workflow that runs it to the card's contract: every 15 minutes on
`1,16,31,46 * * * *`, on a hand dispatch whose `dry_run` adds `--dry-run`, as
the fleet Linear user, never two passes at once, and in a workflow that runs
nothing that files a card — so the run that rates a bug is never the run that
filed it.

Every test reads the LIVE workflow file. The step's shell is EXECUTED under
bash with a stub `python3` on the PATH, so the command it runs is what the
runner would run and not what the YAML looks like it says. The minutes no
other workflow may fire on are read off every other `cron:` line in
`.github/workflows/`, never off a list kept here.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import bug_triage  # noqa: E402
import check_death_receipts  # noqa: E402
import check_linear_reads  # noqa: E402
import check_model_home_scope  # noqa: E402
import check_workflow_contexts  # noqa: E402
import check_workflow_watchers  # noqa: E402

WORKFLOWS = ROOT / ".github" / "workflows"
WORKFLOW = WORKFLOWS / "bug-triage.yml"
MEDIC_STUB = WORKFLOWS / "self-medic.yml"
PLAN = WORKFLOWS / "plan.yml"
DOC = ROOT / "docs" / "bug-triage.md"

NAME = "Bug Triage"
CRON = "1,16,31,46 * * * *"
MINUTES = {1, 16, 31, 46}
COMMAND = "python3 scripts/bug_triage.py run"
RUN_STEP = "Rate every open bug"
FLEET_KEY = "${{ secrets.LINEAR_API_KEY }}"
MODEL_HOME_TOKEN = "${{ steps.model_home.outputs.token }}"
#: The scripts that file a card, and `linear_ops.py`'s three filing commands.
FILERS = re.compile(
    r"\brepair_card\.py\b|\bmirror_check\.py\b"
    r"|\blinear_ops\.py\s+(?:create|oneoff|subissue)\b")


def _doc() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def _on(doc: dict) -> dict:
    return check_death_receipts.on_block(doc)


def _jobs(doc: dict) -> dict:
    return doc.get("jobs") or {}


def _steps(doc: dict):
    for job_id, job in _jobs(doc).items():
        for step in (job or {}).get("steps") or []:
            yield job_id, step


def _step(doc: dict, name: str) -> tuple[str, dict]:
    found = [(j, s) for j, s in _steps(doc) if s.get("name") == name]
    assert len(found) == 1, f"exactly one step named {name!r}, found {len(found)}"
    return found[0]


def _expression(value) -> str:
    text = " ".join(str(value or "").split())
    m = re.fullmatch(r"\$\{\{\s*(.*?)\s*\}\}", text)
    return m.group(1) if m else text


def _scope_env(doc: dict, job_id: str, step: dict) -> dict:
    """What a step's `env` resolves to: workflow, then job, then step."""
    env = dict(doc.get("env") or {})
    env.update((_jobs(doc)[job_id] or {}).get("env") or {})
    env.update(step.get("env") or {})
    return env


# ── the minute field of a cron line ─────────────────────────────────────── #

def minutes(field: str) -> set[int]:
    """Every minute a cron minute field fires on: lists, ranges, steps and
    `*/n`, the way GitHub's POSIX cron reads them."""
    out: set[int] = set()
    for part in field.split(","):
        base, _, step = part.partition("/")
        every = int(step) if step else 1
        if base == "*":
            lo, hi = 0, 59
        elif "-" in base:
            lo, hi = (int(x) for x in base.split("-", 1))
        else:
            lo = int(base)
            hi = 59 if step else lo
        out.update(range(lo, hi + 1, every))
    return out


@pytest.mark.parametrize("field,expected", [
    ("*/15", {0, 15, 30, 45}),
    ("4-59/10", {4, 14, 24, 34, 44, 54}),
    ("4,19,34,49", {4, 19, 34, 49}),
    ("12,42", {12, 42}),
    ("23", {23}),
    ("1-3", {1, 2, 3}),
    ("5/20", {5, 25, 45}),
    ("*", set(range(60))),
    ("1,16,31,46", MINUTES),
])
def test_the_minute_reader_expands_every_cron_form(field, expected):
    assert minutes(field) == expected


def _cron_lines(path: Path) -> list[str]:
    """Every `cron:` value in a workflow file, read off the text so a file
    whose YAML another guard owns is still read."""
    return re.findall(r"""^\s*-?\s*cron:\s*["']?([^"'#\n]+?)["']?\s*(?:#.*)?$""",
                      path.read_text(encoding="utf-8"), flags=re.M)


# ── the trigger ─────────────────────────────────────────────────────────── #

def test_it_runs_on_the_schedule_and_on_a_dispatch():
    on = _on(_doc())
    assert set(on) == {"schedule", "workflow_dispatch"}
    assert [e.get("cron") for e in on["schedule"]] == [CRON]
    assert _cron_lines(WORKFLOW) == [CRON]


def test_the_dispatch_offers_a_boolean_dry_run():
    inputs = (_on(_doc())["workflow_dispatch"] or {}).get("inputs") or {}
    assert set(inputs) == {"dry_run"}
    assert inputs["dry_run"]["type"] == "boolean"
    # A dispatch with the box left alone is a real pass, like the schedule.
    assert inputs["dry_run"].get("default") is False


def test_no_other_workflow_fires_on_its_minutes():
    others = sorted(p for p in WORKFLOWS.glob("*.yml") if p != WORKFLOW)
    read = 0
    clashes = []
    for path in others:
        for cron in _cron_lines(path):
            read += 1
            hit = minutes(cron.split()[0]) & MINUTES
            if hit:
                clashes.append(f"{path.name}: {cron!r} fires on {sorted(hit)}")
    # A reader pointed at nothing would pass vacuously.
    assert read >= 10, f"only {read} cron lines read in {WORKFLOWS}"
    assert not clashes, clashes


def test_it_stays_off_the_hour():
    assert 0 not in minutes(CRON.split()[0])


def test_the_medic_watches_it():
    assert _doc()["name"] == NAME
    watched = (_on(yaml.safe_load(MEDIC_STUB.read_text()))
               ["workflow_run"]["workflows"])
    assert NAME in watched
    violations, _stats = check_workflow_watchers.check_dir(WORKFLOWS, "main")
    assert not [v for v in violations if WORKFLOW.name in v]


# ── the one command ─────────────────────────────────────────────────────── #

def _run_step_argv(tmp_path: Path, dry_run: str) -> list[str]:
    """Run the step's own shell with a stub `python3` that records argv."""
    job_id, step = _step(_doc(), RUN_STEP)
    script = step["run"]
    assert "${{" not in script, "every value reaches the shell through env:"
    tmp_path = tmp_path / f"dry-run-{dry_run or 'unset'}"
    bindir = tmp_path / "bin"
    bindir.mkdir(parents=True)
    record = tmp_path / "argv"
    stub = bindir / "python3"
    stub.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > "{record}"\n')
    stub.chmod(0o755)
    env = {"PATH": f"{bindir}:{os.environ['PATH']}", "DRY_RUN": dry_run}
    subprocess.run(["bash", "-e", "-c", script], cwd=tmp_path, env=env,
                   check=True)
    return ["python3", *record.read_text().splitlines()]


def test_the_step_runs_the_pass(tmp_path):
    assert _run_step_argv(tmp_path, "") == COMMAND.split()
    assert _run_step_argv(tmp_path, "false") == COMMAND.split()


def test_dry_run_adds_the_flag(tmp_path):
    assert _run_step_argv(tmp_path, "true") == [*COMMAND.split(), "--dry-run"]


def test_dry_run_comes_from_the_dispatch_input():
    job_id, step = _step(_doc(), RUN_STEP)
    assert _expression(_scope_env(_doc(), job_id, step)["DRY_RUN"]) == "inputs.dry_run"


def test_the_pass_is_the_only_bug_triage_command():
    runs = [s.get("run") or "" for _, s in _steps(_doc())]
    assert sum("bug_triage.py" in r for r in runs) == 1


def test_the_step_holds_the_fleet_key():
    doc = _doc()
    job_id, step = _step(doc, RUN_STEP)
    assert (step.get("env") or {}).get("LINEAR_API_KEY") == FLEET_KEY
    # The fleet key only: no planner token in front of it, so every receipt
    # is in the PIPELINE voice the sweep and the groomer count (DRE-9962).
    assert "LINEAR_PLANNER_KEY" not in WORKFLOW.read_text()


def test_no_step_runs_a_script_that_files_a_card():
    runs = [(j, s.get("name"), s.get("run") or "") for j, s in _steps(_doc())]
    assert runs, "no run: steps were read"
    assert not [(j, n) for j, n, r in runs if FILERS.search(r)]


@pytest.mark.parametrize("run", [
    "python3 scripts/repair_card.py file --card X",
    "python3 .bureau-pipeline/scripts/mirror_check.py run",
    "python3 scripts/linear_ops.py create 'T' 'D'",
    "python3 scripts/linear_ops.py oneoff 'T'",
    "python3 scripts/linear_ops.py   subissue DRE-1 'T'",
])
def test_the_filer_pattern_catches_every_filer(run):
    assert FILERS.search(run)


def test_the_filer_pattern_passes_a_comment():
    assert not FILERS.search("python3 scripts/linear_ops.py comment DRE-1 x")


def test_two_passes_never_overlap():
    concurrency = _doc().get("concurrency") or {}
    assert concurrency.get("group")
    assert concurrency.get("cancel-in-progress") is False


# ── the read door, the model and the model home ─────────────────────────── #

def test_the_read_door_settings_are_handed_to_the_step():
    doc = _doc()
    job_id, step = _step(doc, RUN_STEP)
    env = _scope_env(doc, job_id, step)
    assert _expression(env["BUREAU_READ"]) == "vars.BUREAU_READ || 'off'"
    assert _expression(env["BUREAU_READ_URL"]) == "vars.BUREAU_READ_URL"
    assert _expression(env["BUREAU_READ_AUDIENCE"]) == "vars.BUREAU_READ_AUDIENCE"
    # A standalone workflow checks out no pipeline_ref: no ref check.
    assert "BUREAU_PIPELINE_REF" not in env
    perms = (_jobs(doc)[job_id] or {}).get("permissions") or doc.get("permissions")
    assert perms.get("id-token") == "write"
    assert perms.get("contents") == "read"


def _plan_credentials() -> dict:
    plan = yaml.safe_load(PLAN.read_text())
    for _job_id, job in (plan.get("jobs") or {}).items():
        for step in (job or {}).get("steps") or []:
            env = step.get("env") or {}
            if "ANTHROPIC_API_KEY" in env and "CLAUDE_CODE_OAUTH_TOKEN" in env:
                return {k: _expression(env[k])
                        for k in ("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN")}
    raise AssertionError("plan.yml has no step holding both model credentials")


def test_the_model_credential_is_chosen_the_way_plan_yml_chooses_it():
    doc = _doc()
    _job_id, step = _step(doc, RUN_STEP)
    env = step.get("env") or {}
    got = {k: _expression(env.get(k))
           for k in ("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN")}
    assert got == _plan_credentials()
    assert "CLAUDE_AUTH_MODE" in got["ANTHROPIC_API_KEY"]


def test_the_step_holds_the_model_home_token():
    doc = _doc()
    _job_id, step = _step(doc, RUN_STEP)
    assert (step.get("env") or {}).get("BUREAU_MODEL_HOME_TOKEN") == MODEL_HOME_TOKEN
    _job_id, mint = _step(doc, "Mint the model-home read token")
    assert mint.get("id") == "model_home"


def test_the_model_home_check_reads_the_step_and_passes_it():
    root = ROOT
    violations, _found, scripts = check_model_home_scope.check_declarations(
        root / "scripts")
    packages = check_model_home_scope.star_packages(scripts)
    doc = _doc()
    reading = check_model_home_scope.reading_steps(doc, scripts, packages)
    assert [s.get("name") for _j, _i, s, _r in reading] == [RUN_STEP]
    assert check_model_home_scope.check_workflow(
        doc, WORKFLOW.name, scripts, packages) == []


# ── the death-cause receipt ─────────────────────────────────────────────── #

def test_the_job_writes_its_death_cause_receipt():
    doc = _doc()
    job_id, _step_ = _step(doc, RUN_STEP)
    steps = _jobs(doc)[job_id]["steps"]
    model = [i for i, s in enumerate(steps) if check_death_receipts.runs_a_model(s)]
    assert model, "the pass's step holds the model credential"
    mj = check_death_receipts.ModelJob(WORKFLOW.name, job_id, steps, max(model))
    assert check_death_receipts._violations(mj) == []
    receipt = next(s for s in steps if check_death_receipts.writes_a_receipt(s))
    env = receipt.get("env") or {}
    assert _expression(env.get("MODEL_STEP_OUTCOME")) == "steps.triage.outcome"
    assert _step(doc, RUN_STEP)[1].get("id") == "triage"


def test_a_job_that_spends_the_model_writes_a_receipt_even_here():
    """The directory check reads reusable workflows only; this job is not
    one, so the test above is what holds its receipt. Removing the receipt
    step must turn that check red."""
    doc = _doc()
    job_id, _ = _step(doc, RUN_STEP)
    steps = [s for s in _jobs(doc)[job_id]["steps"]
             if not check_death_receipts.writes_a_receipt(s)]
    model = [i for i, s in enumerate(steps) if check_death_receipts.runs_a_model(s)]
    mj = check_death_receipts.ModelJob(WORKFLOW.name, job_id, steps, max(model))
    assert check_death_receipts._violations(mj)


# ── the repo's own workflow checks ──────────────────────────────────────── #

def test_the_workflow_contexts_check_passes_the_file():
    assert check_workflow_contexts.check_file(WORKFLOW) == []


def test_the_repo_checks_pass_with_the_file_in_place():
    for script in ("check_death_receipts.py", "check_model_home_scope.py",
                   "check_workflow_contexts.py", "check_workflow_watchers.py"):
        done = subprocess.run([sys.executable, str(ROOT / "scripts" / script)],
                              capture_output=True, text=True, cwd=ROOT)
        assert done.returncode == 0, (script, done.stdout, done.stderr)


def test_the_workflow_is_no_new_linear_read_site():
    """A step that runs an existing script is not a new read site."""
    assert WORKFLOW.is_file()
    sites = check_linear_reads.scan_workflows(ROOT)
    assert not [s for s in sites if s.path.endswith(WORKFLOW.name)]


# ── the header and the doc ──────────────────────────────────────────────── #

def test_the_header_answers_the_vendor_premortem():
    header = WORKFLOW.read_text().split("\nname:", 1)[0]
    for q in ("Q1", "Q2", "Q3", "Q4", "Q5"):
        assert re.search(rf"^#\s+{q}\b", header, flags=re.M), q
    assert "standards/vendor-boundaries.md" in header


def test_the_doc_says_when_what_which_lanes_and_how_to_stop():
    text = DOC.read_text(encoding="utf-8")
    assert CRON in text
    assert COMMAND in text
    assert ".github/workflows/bug-triage.yml" in text
    for lane in bug_triage.LANES:
        assert f"`{lane}`" in text, lane
    assert re.search(r"disable", text, flags=re.I)
    assert "--dry-run" in text


# ── the type step and the count (DRE-10071) ─────────────────────────────── #

def test_the_header_q4_counts_three_model_calls_for_an_untyped_new_bug():
    header = WORKFLOW.read_text().split("\nname:", 1)[0]
    q4 = header.split("#   Q4", 1)[1].split("#   Q5", 1)[0]
    q4 = " ".join(q4.replace("#", " ").split())
    assert "at most three model calls" in q4, q4
    assert "no receipt and no type" in q4, q4
    assert "at most two model calls" not in q4, q4


def test_the_doc_names_the_type_step_and_the_count():
    text = " ".join(DOC.read_text(encoding="utf-8").split())
    assert "bug-type:" in text
    assert "bug-count:" in text
    assert "bug-count: 0 open bug(s) across 0 project(s)" in text
    assert "type refused" in text
