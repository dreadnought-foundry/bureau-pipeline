"""The Machine Steps workflow (DRE-9722, epic DRE-9716).

`.github/workflows/machine-steps.yml` runs `scripts/machine_steps.py`
(DRE-9783, first built as DRE-9721) after every merge to `main` and once an
hour, one run at a time, through this repository's stub
`.github/workflows/self-machine-steps.yml`. No model is anywhere in it. While
`MACHINE_STEPS_LIVE` is off each run is a dry run that prints the shadow line
the sweep's `arm` job counts (DRE-9720).

These tests read the two workflow files as they are committed, and run the
two step scripts whose behaviour matters — `Decide dry run` and the output
half of `List pending rows` — under bash with stand-ins.
"""

from __future__ import annotations

import copy
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import machine_steps  # noqa: E402
import proof_reach  # noqa: E402
import switch_reason  # noqa: E402

WORKFLOWS = ROOT / ".github" / "workflows"
REUSABLE = WORKFLOWS / "machine-steps.yml"
STUB = WORKFLOWS / "self-machine-steps.yml"
OPERATOR = WORKFLOWS / "operator-agent.yml"
SWITCH = "MACHINE_STEPS_LIVE"

READER_ENV = ("LINEAR_API_KEY", "LINEAR_API_KEY_FALLBACK", "BUREAU_READ",
              "BUREAU_READ_URL", "BUREAU_READ_AUDIENCE")
APPLY_ONLY = ("GH_TOKEN", "GH_DISPATCH_TOKEN", "BUREAU_NOTICE_AUDIENCE")


def _load(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _on(doc: dict) -> dict:
    return doc.get("on", doc.get(True)) or {}


def _job(doc: dict | None = None) -> dict:
    doc = doc if doc is not None else _load(REUSABLE)
    jobs = doc["jobs"]
    assert len(jobs) == 1, list(jobs)
    return next(iter(jobs.values()))


def _steps(doc: dict | None = None) -> list[dict]:
    return _job(doc)["steps"]


def _step(name: str, doc: dict | None = None) -> dict:
    found = [s for s in _steps(doc) if s.get("name") == name]
    assert len(found) == 1, f"{name!r} is not one step"
    return found[0]


def _close_job() -> dict:
    return _load(OPERATOR)["jobs"]["close"]


def _close_step_env() -> dict:
    steps = [s for s in _close_job()["steps"] if s.get("name") == "Close the card"]
    assert len(steps) == 1
    return steps[0]["env"]


# --------------------------------------------------------------------------- #
# no model                                                                     #
# --------------------------------------------------------------------------- #

_MODEL_USES = re.compile(r"anthropic|claude", re.IGNORECASE)
_MODEL_RUN = re.compile(r"(?<![\w-])claude(?![\w-])|claude-code|@anthropic-ai", re.IGNORECASE)
_MODEL_REF = re.compile(r"\b(?:secrets|vars|env)\.(?:ANTHROPIC|CLAUDE)_\w*", re.IGNORECASE)
_MODEL_ENV = re.compile(r"^(?:ANTHROPIC|CLAUDE)_", re.IGNORECASE)


def model_reach(doc: dict) -> list[str]:
    """Every step of every job that reaches a model, one line each."""
    found = []
    for job_name, job in (doc.get("jobs") or {}).items():
        where_job = f"job {job_name}"
        if _MODEL_USES.search(str(job.get("uses") or "")):
            found.append(f"{where_job}: uses {job['uses']}")
        if _MODEL_REF.search(yaml.safe_dump(job.get("env") or {})) or any(
                _MODEL_ENV.match(str(k)) for k in (job.get("env") or {})):
            found.append(f"{where_job}: env reaches a model credential")
        for step in job.get("steps") or []:
            where = f"{where_job} step {step.get('name') or step.get('id') or step.get('uses')}"
            if _MODEL_USES.search(str(step.get("uses") or "")):
                found.append(f"{where}: uses {step['uses']}")
            if _MODEL_RUN.search(str(step.get("run") or "")):
                found.append(f"{where}: runs claude")
            if _MODEL_REF.search(yaml.safe_dump(step)):
                found.append(f"{where}: reads an ANTHROPIC_* or CLAUDE_* secret or variable")
            if any(_MODEL_ENV.match(str(k)) for k in (step.get("env") or {})):
                found.append(f"{where}: holds an ANTHROPIC_* or CLAUDE_* variable")
    return found


class TestNoModel:
    def test_no_step_reaches_a_model(self):
        assert model_reach(_load(REUSABLE)) == []

    def test_the_text_names_no_model_secret_or_variable(self):
        text = REUSABLE.read_text(encoding="utf-8")
        assert not _MODEL_REF.search(text)
        assert "anthropics/" not in text.lower()

    @pytest.mark.parametrize("step", [
        {"name": "Think", "uses": "anthropics/claude-code-action@0123456789abcdef0123456789abcdef01234567"},
        {"name": "Think", "uses": "someone/claude-runner@0123456789abcdef0123456789abcdef01234567"},
        {"name": "Think", "run": "claude -p 'apply the rows'"},
        {"name": "Think", "run": "npm install -g @anthropic-ai/claude-code"},
        {"name": "Think", "run": "echo hi", "env": {"KEY": "${{ secrets.ANTHROPIC_API_KEY }}"}},
        {"name": "Think", "run": "echo hi", "env": {"T": "${{ secrets.CLAUDE_CODE_OAUTH_TOKEN }}"}},
        {"name": "Think", "run": "echo hi", "env": {"M": "${{ vars.CLAUDE_AUTH_MODE }}"}},
        {"name": "Think", "run": "echo hi", "env": {"ANTHROPIC_BASE_URL": "x"}},
    ])
    def test_an_added_model_step_is_caught(self, step):
        doc = copy.deepcopy(_load(REUSABLE))
        next(iter(doc["jobs"].values()))["steps"].append(step)
        assert model_reach(doc), step


# --------------------------------------------------------------------------- #
# the dry-run decision                                                         #
# --------------------------------------------------------------------------- #


def _decide(value: str | None, tmp_path: Path) -> str:
    step = _step("Decide dry run")
    out = tmp_path / "out"
    out.write_text("")
    env = {"PATH": os.environ["PATH"], "GITHUB_OUTPUT": str(out)}
    for name, expr in (step.get("env") or {}).items():
        if f"vars.{SWITCH}" in str(expr):
            if value is not None:
                env[name] = value
        elif "github.event_name" in str(expr):
            env[name] = "schedule"
    done = subprocess.run(["bash", "-e", "-c", step["run"]], env=env,
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr
    lines = [l for l in out.read_text().splitlines() if l.startswith("dry_run=")]
    assert len(lines) == 1, out.read_text()
    return lines[0].split("=", 1)[1]


class TestDecide:
    def test_the_switch_is_read_once_in_decide_dry_run(self):
        readers = [s.get("name") for s in _steps()
                   if SWITCH in yaml.safe_dump(s)]
        assert readers == ["Decide dry run"]
        assert _step("Decide dry run")["id"] == "mode"
        assert _step("Decide dry run")["env"][SWITCH] == f"${{{{ vars.{SWITCH} }}}}"

    def test_live_only_on_exactly_true(self, tmp_path):
        assert _decide("true", tmp_path) == "false"

    @pytest.mark.parametrize("value", [None, "", "false", "TRUE", "True", " true",
                                       "true ", "yes", "1", "shadow"])
    def test_anything_else_is_a_dry_run(self, tmp_path, value):
        assert _decide(value, tmp_path) == "true"

    def test_apply_reads_the_decision_and_is_dry_unless_false(self):
        step = _step("Apply")
        values = [v for v in step["env"].values() if "steps.mode.outputs.dry_run" in str(v)]
        assert len(values) == 1
        assert "--dry-run" in step["run"]
        assert '!= "false"' in step["run"] or "!= 'false'" in step["run"]

    def test_apply_passes_dry_run_unless_live(self, tmp_path):
        step = _step("Apply")
        name = next(k for k, v in step["env"].items() if "steps.mode.outputs.dry_run" in str(v))
        seen = {}
        for value in ("true", "", "garbage", "false"):
            bin_dir = tmp_path / "bin"
            bin_dir.mkdir(exist_ok=True)
            log = tmp_path / f"args-{value or 'empty'}"
            fake = bin_dir / "python3"
            fake.write_text(f"#!/bin/sh\nprintf '%s\\n' \"$@\" > {log}\n")
            fake.chmod(0o755)
            env = {"PATH": f"{bin_dir}:{os.environ['PATH']}", name: value}
            done = subprocess.run(["bash", "-e", "-c", step["run"]], env=env,
                                  capture_output=True, text=True, cwd=tmp_path)
            assert done.returncode == 0, done.stdout + done.stderr
            seen[value] = log.read_text().split()
        for value in ("true", "", "garbage"):
            assert "--dry-run" in seen[value], value
        assert "--dry-run" not in seen["false"]
        for args in seen.values():
            assert args[:4] == [".bureau-pipeline/scripts/machine_steps.py", "apply",
                                "--pending", "pending.json"]


# --------------------------------------------------------------------------- #
# the job                                                                      #
# --------------------------------------------------------------------------- #


class TestJob:
    def test_it_is_a_reusable_workflow_with_a_pipeline_ref(self):
        on = _on(_load(REUSABLE))
        assert set(on) == {"workflow_call"}
        assert on["workflow_call"]["inputs"]["pipeline_ref"]["type"] == "string"

    def test_the_permissions(self):
        assert _job()["permissions"] == {"contents": "read", "actions": "write",
                                         "id-token": "write"}

    def test_runs_on_and_identity_are_the_close_jobs(self):
        job, close = _job(), _close_job()
        assert job["runs-on"] == close["runs-on"]
        assert job["env"]["LINEAR_IDENTITY"] == "fleet"
        assert job["env"] == close["env"]

    def test_the_step_order(self):
        names = [s.get("name") for s in _steps()]
        order = ["Check no AWS credential is in reach", "Check out the caller",
                 "Check out bureau-pipeline", "Decide dry run", "List pending rows",
                 "Mint the bureau App token", "Apply"]
        assert names == order

    def test_the_caller_is_checked_out_with_full_history(self):
        step = _step("Check out the caller")
        assert step["uses"].startswith("actions/checkout@")
        assert step["with"]["fetch-depth"] == 0
        assert step["with"]["persist-credentials"] is False
        assert "repository" not in step["with"] and "path" not in step["with"]

    def test_the_pipeline_is_checked_out_at_pipeline_ref(self):
        step = _step("Check out bureau-pipeline")
        assert step["with"]["repository"] == "dreadnought-foundry/bureau-pipeline"
        assert step["with"]["ref"] == "${{ inputs.pipeline_ref || 'main' }}"
        assert step["with"]["path"] == ".bureau-pipeline"
        assert step["with"]["persist-credentials"] is False

    def test_no_aws_credential_check_is_the_close_jobs(self):
        ours = _step("Check no AWS credential is in reach")["run"]
        theirs = next(s for s in _close_job()["steps"]
                      if s.get("name") == "Check no AWS credential is in reach")["run"]
        assert "compgen -e | grep -q '^AWS_'" in ours and '"$HOME/.aws"' in ours
        assert ours == theirs.replace("operator-agent: do env", "machine-step: env")

    def test_every_action_is_pinned_to_a_sha(self):
        for step in _steps():
            if "uses" in step:
                assert re.fullmatch(r"[\w.-]+/[\w./-]+@[0-9a-f]{40}", step["uses"]), step["uses"]

    def test_the_pins_check_passes(self):
        done = subprocess.run([sys.executable, str(ROOT / "scripts" / "check_action_pins.py")],
                              capture_output=True, text=True, cwd=ROOT)
        assert done.returncode == 0, done.stdout + done.stderr


# --------------------------------------------------------------------------- #
# the env                                                                      #
# --------------------------------------------------------------------------- #


def _env_holders(name: str) -> list[str]:
    return [s.get("name") for s in _steps() if name in (s.get("env") or {})]


class TestEnv:
    @pytest.mark.parametrize("name", READER_ENV)
    def test_the_readers_hold_the_five_and_no_other_step_does(self, name):
        assert _env_holders(name) == ["List pending rows", "Apply"]

    @pytest.mark.parametrize("name", READER_ENV)
    def test_the_five_carry_the_close_steps_values(self, name):
        want = _close_step_env()[name]
        assert _step("List pending rows")["env"][name] == want
        assert _step("Apply")["env"][name] == want

    def test_bureau_read_reads_off_by_default(self):
        for step in ("List pending rows", "Apply"):
            assert _step(step)["env"]["BUREAU_READ"] == "${{ vars.BUREAU_READ || 'off' }}"

    @pytest.mark.parametrize("name", APPLY_ONLY)
    def test_the_write_credentials_are_apply_only(self, name):
        assert _env_holders(name) == ["Apply"]

    def test_apply_env(self):
        env = _step("Apply")["env"]
        assert env["GH_TOKEN"] == "${{ steps.app.outputs.token }}"
        assert env["GH_DISPATCH_TOKEN"] == "${{ github.token }}"
        assert env["BUREAU_NOTICE_AUDIENCE"] == _close_step_env()["BUREAU_NOTICE_AUDIENCE"]
        assert env["BUREAU_APP_ID"] == "${{ secrets.BUREAU_APP_ID }}"
        assert env["BUREAU_APP_PRIVATE_KEY"] == "${{ secrets.BUREAU_APP_PRIVATE_KEY }}"

    def test_the_app_key_reaches_only_apply_and_the_mint(self):
        for step in _steps():
            text = yaml.safe_dump(step)
            if "secrets.BUREAU_APP_PRIVATE_KEY" in text:
                assert step.get("name") in ("Apply", "Mint the bureau App token"), step.get("name")

    def test_pending_holds_no_github_credential(self):
        step = _step("List pending rows")
        assert step["id"] == "pending"
        text = yaml.safe_dump(step)
        for needle in ("GH_TOKEN", "GITHUB_TOKEN", "github.token", "steps.app",
                       "BUREAU_APP_", "GH_DISPATCH_TOKEN"):
            assert needle not in text, needle

    def test_no_secret_reaches_the_job_env(self):
        assert "secrets." not in yaml.safe_dump(_job()["env"])


# --------------------------------------------------------------------------- #
# the pending step's outputs and the mint                                      #
# --------------------------------------------------------------------------- #


def _pending(tmp_path: Path, said: dict) -> dict:
    """Run `List pending rows` with a stand-in `machine_steps.py` that writes
    `said` to its `--out`, and return the step's outputs."""
    scripts = tmp_path / ".bureau-pipeline" / "scripts"
    scripts.mkdir(parents=True)
    (scripts / "machine_steps.py").write_text(
        "import json, sys\n"
        "args = sys.argv[1:]\n"
        "assert args[0] == 'pending', args\n"
        f"open(args[args.index('--out') + 1], 'w').write({json.dumps(json.dumps(said))})\n")
    out = tmp_path / "github_output"
    out.write_text("")
    env = {"PATH": os.environ["PATH"], "GITHUB_OUTPUT": str(out)}
    done = subprocess.run(["bash", "-e", "-c", _step("List pending rows")["run"]],
                          env=env, capture_output=True, text=True, cwd=tmp_path)
    assert done.returncode == 0, done.stdout + done.stderr
    outputs = {}
    for line in out.read_text().splitlines():
        key, _, value = line.partition("=")
        outputs[key] = value
    return outputs


def _said(repos: list[str], names: str) -> dict:
    return {"files": [], "closes": [], "claimed": [], "repos": repos, "repo_names": names}


class TestPendingOutputs:
    def test_the_command(self):
        run = _step("List pending rows")["run"]
        assert ".bureau-pipeline/scripts/machine_steps.py pending --out pending.json" in run

    def test_two_repositories_read_as_names_without_the_owner(self, tmp_path):
        repos = ["dreadnought-foundry/bureau-pipeline", "dreadnought-foundry/agent-bureau-demo"]
        outputs = _pending(tmp_path, _said(repos, "bureau-pipeline,agent-bureau-demo"))
        assert outputs["repo_names"] == "bureau-pipeline,agent-bureau-demo"
        assert json.loads(outputs["repos"]) == repos

    def test_none_pending_writes_both_empty(self, tmp_path):
        outputs = _pending(tmp_path, _said([], ""))
        assert outputs["repo_names"] == ""
        assert json.loads(outputs["repos"]) == []

    @pytest.mark.parametrize("names", [
        "dreadnought-foundry/bureau-pipeline", "a,,b", ",a", "a,", "a b",
        "a\nGITHUB_TOKEN=x", "a;rm -rf /", "a$(id)", 7])
    def test_a_name_list_that_does_not_match_is_written_empty(self, tmp_path, names):
        outputs = _pending(tmp_path, _said(["dreadnought-foundry/a"], names))
        assert outputs["repo_names"] == ""
        assert set(outputs) == {"repos", "repo_names"}

    def test_the_mint(self):
        step = _step("Mint the bureau App token")
        assert step["id"] == "app"
        assert step["uses"].startswith("actions/create-github-app-token@")
        with_ = step["with"]
        assert with_["owner"] == "dreadnought-foundry"
        assert with_["repositories"] == "${{ steps.pending.outputs.repo_names }}"
        assert with_["app-id"] == "${{ secrets.BUREAU_APP_ID }}"
        assert with_["private-key"] == "${{ secrets.BUREAU_APP_PRIVATE_KEY }}"
        assert not [k for k in with_ if k.startswith("permission-")]
        assert step["if"] == "steps.pending.outputs.repo_names != ''"

    def test_the_mint_uses_the_action_pin_operator_agent_uses(self):
        theirs = {s["uses"] for job in _load(OPERATOR)["jobs"].values()
                  for s in job.get("steps") or []
                  if str(s.get("uses", "")).startswith("actions/create-github-app-token@")}
        assert _step("Mint the bureau App token")["uses"] in theirs


# --------------------------------------------------------------------------- #
# the stub                                                                     #
# --------------------------------------------------------------------------- #


class TestStub:
    def test_name_and_triggers(self):
        doc = _load(STUB)
        assert doc["name"] == "Machine Steps"
        on = _on(doc)
        assert set(on) == {"push", "schedule", "workflow_dispatch"}
        assert on["push"] == {"branches": ["main"]}
        assert on["schedule"] == [{"cron": "41 * * * *"}]
        assert not (on["workflow_dispatch"] or {}).get("inputs")

    def test_it_calls_the_reusable_at_main(self):
        jobs = _load(STUB)["jobs"]
        assert len(jobs) == 1
        job = next(iter(jobs.values()))
        assert job["uses"] == ("dreadnought-foundry/bureau-pipeline/.github/workflows/"
                               "machine-steps.yml@main")
        assert job["with"] == {"pipeline_ref": "main"}
        assert job["secrets"] == "inherit"

    def test_one_run_at_a_time_queued(self):
        assert _load(STUB)["concurrency"] == {"group": "machine-steps",
                                              "cancel-in-progress": False}

    def test_it_grants_what_the_reusable_asks(self):
        granted = _load(STUB)["permissions"]
        assert granted == {"contents": "read", "actions": "write", "id-token": "write"}
        for scope, level in _job()["permissions"].items():
            assert granted.get(scope) == level, scope

    def test_the_switch_arms_off_this_file(self):
        row = next(r for r in switch_reason.load()["switches"] if r["name"] == SWITCH)
        assert row["arm"]["runs_of"] == [STUB.name]


# --------------------------------------------------------------------------- #
# the switch and the proof-reach rows                                          #
# --------------------------------------------------------------------------- #


class TestRecords:
    def test_the_switch_row(self):
        row = next(r for r in switch_reason.load()["switches"] if r["name"] == SWITCH)
        assert row["reader"] == ".github/workflows/machine-steps.yml"
        assert row["step"] == "Decide dry run"
        assert row["means"].strip().endswith(".")
        assert row["arm"] == {"clean_runs": 5, "runs_of": ["self-machine-steps.yml"]}
        assert machine_steps.load_config()["switch"] == SWITCH

    def test_the_doc_carries_the_row(self):
        text = (ROOT / "docs" / "switches.md").read_text(encoding="utf-8")
        assert f"| `{SWITCH}` | `machine-steps.yml`, `Decide dry run` |" in text

    @pytest.mark.parametrize("tag,constant", [("shadow-run:", "SHADOW"),
                                              ("machine-step:", "TAG")])
    def test_the_log_lines_are_registered(self, tag, constant):
        doc = json.loads((ROOT / "config" / "proof-reach.json").read_text(encoding="utf-8"))
        rows = [r for r in doc["log_lines"] if r["tag"] == tag]
        assert len(rows) == 1
        assert rows[0]["printed_by"] == "scripts/machine_steps.py"
        assert rows[0]["constant"] == constant
        assert getattr(machine_steps, constant) == tag

    def test_the_machine_step_row_names_operator_do_run(self):
        doc = json.loads((ROOT / "config" / "proof-reach.json").read_text(encoding="utf-8"))
        when = next(r for r in doc["log_lines"] if r["tag"] == "machine-step:")["when"]
        for needle in ("`ran:`", "`would run:`", "`do refused`", "operator_do.run"):
            assert needle in when, needle

    def test_the_proof_reach_check_passes(self):
        assert proof_reach.check(ROOT) == []
