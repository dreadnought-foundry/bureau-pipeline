"""No workflow has a model plan a card's step (DRE-9729, epic DRE-9716).

The CEO's decision of 2026-11-14 (agent-bureau's
`adr-machine-steps-as-code.md`, section 4) retired the Operator Agent's
model-driven executor: a machine step a card owes after its merge is a typed
row in its own pull request, applied by fixed code with no model (the Machine
Steps run, DRE-9722). This card deleted the Operator Agent's workflow, the
last one in which a model read a card and planned the commands a later step
of the same job ran. This file keeps that shape from coming back.

THE SEPARATION IT HOLDS: a variable is written only in a job no model
credential reaches. A job's steps share one runner, one workspace and the
job's tokens, so a model session in a job can shape what any later step of
that job runs, and a command that writes a repository variable, applies a
machine step or arms a switch has to sit where no model was. Jobs do not
share a workspace, which is why the line is drawn per job: `reconcile.yml`
holds both halves, and holds them apart. Its `sweep` job's `Sweep` step
carries `CLAUDE_CODE_OAUTH_TOKEN` for its one-token promotion probe
(DRE-9341), and no step of that job writes; the arming is in the `arm` job
(DRE-9720), which carries no model credential.

The rule is two lists and nothing else, read off each file under
`.github/workflows/` parsed as YAML, so a YAML comment is never read:

* A MODEL HALF is a step that `uses:` an action under `anthropics/`, whose
  `run:` runs `claude` or installs `@anthropic-ai/claude-code`, or whose
  `env:` names `ANTHROPIC_API_KEY` or `CLAUDE_CODE_OAUTH_TOKEN`. An `env:` at
  the job's or the workflow's level reaches every step of the job, so it is a
  model half too, named as `<job env>` or `<workflow env>`.
* A WRITE HALF is a step whose `run:` holds one of `WRITES`.

One job holding both fails, naming the file, the job and the step of each
half. No job is exempted by name, `reconcile.yml` included.

Run: cd bureau-pipeline && python3 -m pytest tests/test_no_model_plans_a_step.py -v
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"

#: A step that `uses:` an action under this owner runs a model.
MODEL_ACTION_OWNER = "anthropics/"
#: The npm package whose install puts the model's CLI on the runner.
MODEL_PACKAGE = "@anthropic-ai/claude-code"
#: The two credentials a model session signs in with.
MODEL_CREDENTIALS = ("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN")
#: `claude` run as a command: at the start of a line or after a shell
#: operator, `$(`, a backtick or a keyword that runs its argument, optionally
#: behind a path (`~/.local/bin/claude`), and ended by a space, a quote, an
#: operator or the line's end. `claude[bot]` and `step claude` in a message
#: are not commands.
_CLAUDE_COMMAND = re.compile(
    r"(?m)(?:^|[;&|(`]|\$\()\s*(?:(?:then|do|else|exec|npx|xargs|time|command|env)\s+)*"
    r"[\"']?(?:[\w./~${}-]*/)?claude(?=$|[\s;&|)\"'])")

#: The commands that write: run a machine step's plan, apply the merged rows
#: files, arm a switch, set or delete a repository variable.
WRITES = ("operator_do.py run", "machine_steps.py apply", "switch_reason.py arm",
          "gh variable set", "gh variable delete")

JOB_ENV = "<job env>"
WORKFLOW_ENV = "<workflow env>"


def _step_name(step: dict, index: int) -> str:
    return str(step.get("name") or step.get("id") or f"step {index + 1}")


def _names_a_credential(env) -> str | None:
    text = yaml.safe_dump(env) if env else ""
    return next((c for c in MODEL_CREDENTIALS if c in text), None)


def _model_half(step: dict) -> str | None:
    """Why `step` is a model half, or None when it is not one."""
    uses = str(step.get("uses") or "")
    if uses.startswith(MODEL_ACTION_OWNER):
        return f"uses {uses.split('@', 1)[0]}"
    run = str(step.get("run") or "")
    if MODEL_PACKAGE in run:
        return f"installs {MODEL_PACKAGE}"
    if _CLAUDE_COMMAND.search(run):
        return "runs claude"
    credential = _names_a_credential(step.get("env"))
    if credential:
        return f"env names {credential}"
    return None


def _write_half(step: dict) -> str | None:
    """The write command `step` runs, or None when it runs none."""
    run = str(step.get("run") or "")
    return next((w for w in WRITES if w in run), None)


def findings(directory: Path) -> list[str]:
    """One line per job, in every `*.yml`/`*.yaml` file of `directory`, that
    holds both a model half and a write half."""
    out = []
    paths = sorted([*directory.glob("*.yml"), *directory.glob("*.yaml")])
    for path in paths:
        doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        shown = (path.relative_to(ROOT) if path.is_relative_to(ROOT) else path).as_posix()
        workflow_credential = _names_a_credential(doc.get("env"))
        for job_id, job in (doc.get("jobs") or {}).items():
            job = job or {}
            models, writes = [], []
            if workflow_credential:
                models.append((WORKFLOW_ENV, f"env names {workflow_credential}"))
            job_credential = _names_a_credential(job.get("env"))
            if job_credential:
                models.append((JOB_ENV, f"env names {job_credential}"))
            for index, step in enumerate(job.get("steps") or []):
                if not isinstance(step, dict):
                    continue
                why = _model_half(step)
                if why:
                    models.append((_step_name(step, index), why))
                what = _write_half(step)
                if what:
                    writes.append((_step_name(step, index), what))
            for model_step, why in models:
                for write_step, what in writes:
                    out.append(f"{shown}: job `{job_id}` — model half in step "
                               f"`{model_step}` ({why}), write half in step "
                               f"`{write_step}` (runs `{what}`)")
    return out


# --------------------------------------------------------------------------- #
# the branch                                                                   #
# --------------------------------------------------------------------------- #


def test_no_workflow_has_a_job_holding_both_halves():
    assert findings(WORKFLOWS) == []


def test_it_reads_every_workflow_file():
    paths = sorted(WORKFLOWS.glob("*.yml"))
    assert len(paths) > 40, paths
    assert WORKFLOWS / "reconcile.yml" in paths


def test_reconcile_holds_both_halves_in_two_jobs():
    """Not vacuous over `reconcile.yml`: the model half and the write half are
    both there, each in its own job."""
    jobs = yaml.safe_load((WORKFLOWS / "reconcile.yml").read_text(encoding="utf-8"))["jobs"]
    sweep = [_step_name(s, i) for i, s in enumerate(jobs["sweep"]["steps"]) if _model_half(s)]
    arm = [_step_name(s, i) for i, s in enumerate(jobs["arm"]["steps"]) if _write_half(s)]
    assert "Sweep" in sweep
    assert arm == ["Arm the switches"]
    assert not any(_write_half(s) for s in jobs["sweep"]["steps"])
    assert not any(_model_half(s) for s in jobs["arm"]["steps"])
    assert not _names_a_credential(jobs["arm"].get("env"))


def test_the_operator_agent_workflow_is_gone():
    assert not list(WORKFLOWS.glob("operator-agent.*"))
    for path in WORKFLOWS.glob("*.y*ml"):
        name = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("name")
        assert name != "Operator Agent", path.name


# --------------------------------------------------------------------------- #
# the rule, over fixtures                                                      #
# --------------------------------------------------------------------------- #

ACTION = "anthropics/claude-code-action@0123456789abcdef0123456789abcdef01234567"


def _write(tmp_path: Path, text: str, name: str = "fixture.yml") -> Path:
    directory = tmp_path / "workflows"
    directory.mkdir(exist_ok=True)
    (directory / name).write_text(text, encoding="utf-8")
    return directory


def test_a_model_job_that_runs_operator_do_fails(tmp_path):
    directory = _write(tmp_path, f"""
name: Fixture
on: workflow_dispatch
jobs:
  do:
    runs-on: ubuntu-latest
    steps:
      - name: Plan the step
        uses: {ACTION}
        with:
          prompt: plan the card's step
      - name: Run the step
        run: python3 scripts/operator_do.py run "$CARD" plan.json
""")
    found = findings(directory)
    assert len(found) == 1, found
    line = found[0]
    assert "fixture.yml" in line and "job `do`" in line
    assert "`Plan the step` (uses anthropics/claude-code-action)" in line
    assert "`Run the step` (runs `operator_do.py run`)" in line


def test_an_oauth_token_on_one_step_and_an_arm_on_another_fails(tmp_path):
    directory = _write(tmp_path, """
name: Fixture
on: workflow_dispatch
jobs:
  sweep:
    runs-on: ubuntu-latest
    steps:
      - name: Probe
        env:
          CLAUDE_CODE_OAUTH_TOKEN: ${{ secrets.CLAUDE_CODE_OAUTH_TOKEN }}
        run: python3 scripts/probe.py
      - name: Arm the switches
        run: python3 scripts/switch_reason.py arm --root .
""")
    found = findings(directory)
    assert len(found) == 1, found
    line = found[0]
    assert "job `sweep`" in line
    assert "`Probe` (env names CLAUDE_CODE_OAUTH_TOKEN)" in line
    assert "`Arm the switches` (runs `switch_reason.py arm`)" in line


def test_an_anthropics_action_and_a_variable_set_fails(tmp_path):
    directory = _write(tmp_path, f"""
name: Fixture
on: workflow_dispatch
jobs:
  decide:
    runs-on: ubuntu-latest
    steps:
      - id: read
        uses: {ACTION}
      - name: Turn it on
        run: gh variable set SOME_LIVE --body true
""")
    found = findings(directory)
    assert len(found) == 1, found
    assert "job `decide`" in found[0]
    assert "`read` (uses anthropics/claude-code-action)" in found[0]
    assert "`Turn it on` (runs `gh variable set`)" in found[0]


def test_a_variable_set_only_in_a_comment_passes(tmp_path):
    directory = _write(tmp_path, f"""
name: Fixture
on: workflow_dispatch
jobs:
  decide:
    runs-on: ubuntu-latest
    steps:
      - id: read
        uses: {ACTION}
      # The switch is turned on by hand: gh variable set SOME_LIVE --body true
      - name: Print
        # gh variable delete SOME_LIVE is a person's, never this job's.
        run: echo "nothing written"
""")
    assert findings(directory) == []


@pytest.mark.parametrize("model", [
    "      - name: Install\n        run: npm install -g @anthropic-ai/claude-code\n",
    "      - name: Ask\n        run: claude -p \"plan it\" > plan.json\n",
    "      - name: Ask\n        run: |\n          set -e\n          ~/.local/bin/claude -p x\n",
    "      - name: Ask\n        run: echo x | claude -p y\n",
    "      - name: Key\n        env:\n          ANTHROPIC_API_KEY: ${{ secrets.ANTHROPIC_API_KEY }}\n"
    "        run: true\n",
    "      - name: Key\n        env:\n          KEY: ${{ secrets.ANTHROPIC_API_KEY }}\n"
    "        run: true\n",
])
@pytest.mark.parametrize("write", WRITES)
def test_every_model_half_with_every_write_half_fails(tmp_path, model, write):
    directory = _write(tmp_path, (
        "on: workflow_dispatch\njobs:\n  j:\n    runs-on: ubuntu-latest\n    steps:\n"
        f"{model}      - name: Write\n        run: {write} X\n"))
    found = findings(directory)
    assert len(found) == 1, found
    assert "job `j`" in found[0] and f"(runs `{write}`)" in found[0]


@pytest.mark.parametrize("env_at", ["job", "workflow"])
def test_a_credential_in_the_job_or_workflow_env_is_a_model_half(tmp_path, env_at):
    env = "env:\n  CLAUDE_CODE_OAUTH_TOKEN: x\n"
    job_env = "    env:\n      CLAUDE_CODE_OAUTH_TOKEN: x\n"
    directory = _write(tmp_path, (
        "on: workflow_dispatch\n" + (env if env_at == "workflow" else "")
        + "jobs:\n  j:\n    runs-on: ubuntu-latest\n"
        + (job_env if env_at == "job" else "")
        + "    steps:\n      - name: Write\n        run: gh variable delete X\n"))
    found = findings(directory)
    assert len(found) == 1, found
    assert f"`<{env_at} env>`" in found[0]


def test_the_two_halves_in_two_jobs_pass(tmp_path):
    directory = _write(tmp_path, f"""
on: workflow_dispatch
jobs:
  sweep:
    runs-on: ubuntu-latest
    steps:
      - name: Sweep
        env:
          CLAUDE_CODE_OAUTH_TOKEN: x
        run: python3 scripts/reconcile.py
      - uses: {ACTION}
  arm:
    runs-on: ubuntu-latest
    steps:
      - name: Arm the switches
        run: python3 scripts/switch_reason.py arm
      - name: Apply
        run: python3 scripts/machine_steps.py apply
""")
    assert findings(directory) == []


@pytest.mark.parametrize("run", [
    'git config --global user.name "claude[bot]"',
    'echo "scheduled-model-death: x.yml step claude is_error"',
    "ls .claude/ && cat claude-settings.json",
    "python3 scripts/claude_home.py",
])
def test_a_line_that_only_mentions_claude_is_no_model_half(tmp_path, run):
    directory = _write(tmp_path, (
        "on: workflow_dispatch\njobs:\n  j:\n    runs-on: ubuntu-latest\n    steps:\n"
        f"      - name: Mention\n        run: '{run}'\n"
        "      - name: Write\n        run: gh variable set X --body y\n"))
    assert findings(directory) == []


def test_a_job_named_like_an_exemption_is_still_read(tmp_path):
    """No job is exempted by name: a `sweep` job in a `reconcile.yml` that
    holds both halves fails like any other."""
    directory = _write(tmp_path, f"""
on: workflow_call
jobs:
  sweep:
    runs-on: ubuntu-latest
    steps:
      - uses: {ACTION}
      - name: Arm the switches
        run: python3 scripts/switch_reason.py arm
""", name="reconcile.yml")
    found = findings(directory)
    assert len(found) == 1 and "reconcile.yml: job `sweep`" in found[0], found
