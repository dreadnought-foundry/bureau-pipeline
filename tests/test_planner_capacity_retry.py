"""RED-first: a planner step refused for capacity re-runs on the next rung IN THE SAME JOB (DRE-3970).

The classifier and the groomer already make the same call again on Opus when
Fable refuses for capacity. The four planner steps in plan.yml are
claude-code-action steps, and until this file they had two ways to reach Opus
after a refusal:

  * the CLI's own `--fallback-model`, which the CLI documents for a model that
    is "overloaded or unavailable" — nothing says it fires on "You've hit your
    monthly spend limit", and the compiled CLI cannot be read to find out;
  * the DRE-3824 death marker, which moves the NEXT attempt, after the medic
    reruns the whole job.

Neither is a guarantee inside the run. So each planner step now has the
classifier's guarantee, as steps:

  1. the original step carries `continue-on-error`, so a refusal does not end
     the job before anything can read it;
  2. `<site> — out of capacity?` reads the step's execution record with the
     one detector (`model_fallback.capacity_refusal`) and names the next rung;
  3. a fresh token is minted (the positional rule, DRE-3486's
     tests/test_plan_token_remint.py);
  4. `<site> — on the next rung` is the SAME step — same prompt, same
     arguments — on that rung;
  5. `<site> — finished?` picks the attempt that counts, posts a receipt naming
     the model that ANSWERED (read from the record, not the request), and fails
     the job exactly where the original step used to when neither attempt
     succeeded (the step that was already `continue-on-error` keeps that).

A long genuine failure — turn cap, many turns, real spend — is not out of
capacity, gets no second run, and fails the job as before.

The decisions run in a fixture tree (tests/model_fixture.py) built with
`regenerate=False`, its selector on the frozen home document
(`model_fixture.fixture_home()`, handed over through `home_env`, DRE-6990), so
a console save that moves the planner or reorders its group leaves these rules
standing: every model id below is a model of the document's judgement group,
named for its place on it.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
WF = ROOT / ".github" / "workflows" / "plan.yml"
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import model_fixture  # noqa: E402

# The planner's walk in the frozen document: its top rung, the one below it,
# and the last, which has nowhere to fall.
HOME = model_fixture.fixture_home()
JUDGEMENT = model_fixture.ladder(HOME, HOME["agents"]["planner"])
TOP, SECOND, LAST = JUDGEMENT[0], JUDGEMENT[1], JUDGEMENT[-1]
# A model the run also used a little of, on no rung of the planner's walk.
HELPER = next(m for group in HOME["groups"] for m in model_fixture.ladder(HOME, group)
              if m not in JUDGEMENT)
SPEND_LIMIT = ("You've hit your monthly spend limit. Switch to another model to "
               "continue.")
MODEL_ACTION = "anthropics/claude-code-action"

# (site name, original id, cap id, re-mint id, retry id, done id, original mint id,
#  the original already continue-on-error)
SITES = [
    ("Plan epic", "claude", "plan_cap", "app_plan_retry", "claude_retry",
     "plan_done", "app_plan", False),
    ("Re-plan after send-back", "replan", "replan_cap", "app_replan_retry",
     "replan_retry", "replan_done", "app_replan", False),
    ("Re-plan after the second critic sent it back", "postreplan",
     "postreplan_cap", "app_post_retry", "postreplan_retry", "postreplan_done",
     "app_post", True),
    ("Roll-up route — split into child epics", "rollup", "rollup_cap",
     "app_rollup_retry", "rollup_retry", "rollup_done", "app_rollup", False),
]
SITE_IDS = [s[1] for s in SITES]


def _refusal(model=TOP):
    return [{"type": "system", "subtype": "init", "model": model},
            {"type": "result", "subtype": "success", "is_error": True,
             "num_turns": 1, "total_cost_usd": 0, "duration_ms": 646,
             "result": SPEND_LIMIT}]


def _long_failure():
    return [{"type": "result", "subtype": "success", "is_error": True,
             "num_turns": 64, "total_cost_usd": 7.9, "duration_ms": 1_900_000,
             "result": "API Error: 500 — after reading the standard that quotes "
                       + SPEND_LIMIT,
             "modelUsage": {TOP: {"outputTokens": 41000}}}]


def _turn_cap():
    return [{"type": "result", "subtype": "error_max_turns", "is_error": True,
             "num_turns": 141, "total_cost_usd": 18.2,
             "result": "Reached maximum number of turns (140)"}]


def _success(answered):
    return [{"type": "result", "subtype": "success", "is_error": False,
             "num_turns": 40, "total_cost_usd": 4.1, "result": "planned",
             "modelUsage": {answered: {"outputTokens": 30000},
                            HELPER: {"outputTokens": 90}}}]


def _write(tmp: Path, name: str, payload) -> str:
    path = tmp / name
    path.write_text(json.dumps(payload))
    return str(path)


def _pipeline_tree(dest: Path) -> Path:
    """Today's scripts on the frozen model files, with the rest of the repo's
    config beside them — the lane contract and the others the steps read."""
    tree = model_fixture.fixture_tree(dest, regenerate=False)
    for path in sorted((ROOT / "config").iterdir()):
        if path.is_file() and not (tree / "config" / path.name).exists():
            shutil.copy2(path, tree / "config" / path.name)
    return tree


# The script every decision runs: the copy in one such tree, built once for
# the module.
_TREE = None
SCRIPT = None


def setup_module():
    global _TREE, SCRIPT
    _TREE = tempfile.TemporaryDirectory()
    SCRIPT = _pipeline_tree(Path(_TREE.name) / "tree") / "scripts" / "planner_capacity.py"


def teardown_module():
    _TREE.cleanup()


def _cli(*args, env_extra=None):
    env = model_fixture.home_env(SCRIPT.parent.parent, HOME)
    env.update(env_extra or {})
    return subprocess.run([sys.executable, str(SCRIPT), *map(str, args)],
                          capture_output=True, text=True, env=env)


def _outputs(path: Path) -> dict:
    if not path.exists():
        return {}
    return dict(line.split("=", 1) for line in path.read_text().splitlines()
                if "=" in line)


# --------------------------------------------------------------------------- #
# the decision: out of capacity, or not                                        #
# --------------------------------------------------------------------------- #

def test_a_spend_limit_refusal_retries_on_the_next_rung(tmp_path):
    out = tmp_path / "out"
    proc = _cli("decide", _write(tmp_path, "x.json", _refusal()), "--model", TOP,
                "--github-output", out)
    assert proc.returncode == 0, proc.stderr
    got = _outputs(out)
    assert got["retry"] == "true"
    assert got["model"] == SECOND
    assert got["because"] == "monthly spend limit"
    # The rung below was read off the document, not the defaults in the code.
    assert "model-home: read" in proc.stderr, proc.stderr


@pytest.mark.parametrize("payload", [_long_failure(), _turn_cap()],
                         ids=["long-genuine-failure", "turn-cap"])
def test_a_genuine_failure_gets_no_retry(tmp_path, payload):
    out = tmp_path / "out"
    proc = _cli("decide", _write(tmp_path, "x.json", payload), "--model", TOP,
                "--github-output", out)
    assert proc.returncode == 0, proc.stderr
    assert _outputs(out)["retry"] == "false"
    assert _outputs(out)["model"] == ""


def test_a_credential_failure_gets_no_retry(tmp_path):
    payload = [{"type": "result", "subtype": "success", "is_error": True,
                "num_turns": 1, "total_cost_usd": 0, "duration_ms": 300,
                "result": "Invalid API key · Please run /login"}]
    out = tmp_path / "out"
    _cli("decide", _write(tmp_path, "x.json", payload), "--model", TOP,
         "--github-output", out)
    assert _outputs(out)["retry"] == "false"


def test_the_last_rung_has_nowhere_to_fall(tmp_path):
    out = tmp_path / "out"
    _cli("decide", _write(tmp_path, "x.json", _refusal(LAST)), "--model", LAST,
         "--github-output", out)
    assert _outputs(out)["retry"] == "false"


def test_a_missing_record_gets_no_retry(tmp_path):
    out = tmp_path / "out"
    proc = _cli("decide", tmp_path / "absent.json", "--model", TOP,
                "--github-output", out)
    assert proc.returncode == 0
    assert _outputs(out)["retry"] == "false"


def test_the_retry_asks_for_the_held_level_not_the_models(tmp_path):
    """The planner is held at `high` whatever its group or its model says
    (DRE-9756), and the retry is a planner run like the first. So in a tree
    whose levels are spread off `high` — the rung below declares `low`, every
    group a level of its own — the retry still asks for `high`. Asked for the
    model's level alone, it would ask for `low`."""
    tree = _pipeline_tree(tmp_path / "tree")
    path = tree / "config" / "models.yaml"
    cfg = yaml.safe_load(path.read_text())
    cfg["effort"] = {model: "low" for model in cfg["effort"]}
    cfg["effort_groups"] = {"workhorse": "low", "advisory": "medium",
                            "judgement": "xhigh", "proof": "max"}
    cfg["effort_agents"] = {"medic": "low", "verifier": "xhigh"}
    cfg["effort_held"] = ["planner", "critic", "plan-critic-pre", "plan-critic-post"]
    path.write_text(yaml.safe_dump(cfg, sort_keys=False))
    # Guard: the rung below declares a level, and it is not the held one.
    assert cfg["effort"][SECOND] == "low"

    out = tmp_path / "out"
    script = tree / "scripts" / "planner_capacity.py"
    proc = subprocess.run(
        [sys.executable, str(script), "decide",
         _write(tmp_path, "x.json", _refusal()), "--model", TOP,
         "--github-output", str(out)],
        capture_output=True, text=True, env=model_fixture.home_env(tree, HOME))
    assert proc.returncode == 0, proc.stderr
    assert "REFUSING" not in proc.stderr, proc.stderr
    got = _outputs(out)
    assert (got["retry"], got["model"]) == ("true", SECOND)
    assert got["effort_arg"] == "--effort high"


# --------------------------------------------------------------------------- #
# the finish: which attempt counts, the receipt, and the exit                  #
# --------------------------------------------------------------------------- #

def _finish(tmp_path, *, first, second="skipped", first_exec="", second_exec="",
            second_model="", because="", required=True):
    out = tmp_path / "finish-out"
    args = ["finish", "--first-outcome", first, "--second-outcome", second,
            "--first-execution-file", first_exec,
            "--second-execution-file", second_exec,
            "--asked", TOP, "--second-model", second_model,
            "--because", because, "--github-output", out]
    if required:
        args.append("--required")
    proc = _cli(*args)
    return proc, _outputs(out)


def test_fable_refused_and_opus_planned_is_a_success_with_a_degraded_receipt(tmp_path):
    proc, got = _finish(
        tmp_path, first="failure", second="success",
        first_exec=_write(tmp_path, "a.json", _refusal()),
        second_exec=_write(tmp_path, "b.json", _success(SECOND)),
        second_model=SECOND, because="monthly spend limit")
    assert proc.returncode == 0, proc.stderr
    assert got["outcome"] == "success"
    assert got["model"] == SECOND
    assert got["execution_file"].endswith("b.json")
    receipt = got["receipt"]
    assert receipt.startswith("DEGRADED"), receipt
    assert f"{TOP} (asked) / {SECOND} (answered)" in receipt
    assert "out of capacity (monthly spend limit)" in receipt
    assert "model-error:" not in receipt
    assert "planner agent starting" not in receipt, "the DRE-3824 --since needle"


def test_both_rungs_refused_fails_required_and_names_the_second(tmp_path):
    proc, got = _finish(
        tmp_path, first="failure", second="failure",
        first_exec=_write(tmp_path, "a.json", _refusal()),
        second_exec=_write(tmp_path, "b.json", _refusal(SECOND)),
        second_model=SECOND, because="monthly spend limit")
    assert proc.returncode == 1
    assert got["outcome"] == "failure"
    assert got["model"] == SECOND, "the death marker names the model that died last"


def test_a_genuine_failure_with_no_retry_still_fails_the_job(tmp_path):
    proc, got = _finish(tmp_path, first="failure",
                        first_exec=_write(tmp_path, "a.json", _long_failure()))
    assert proc.returncode == 1
    assert got["outcome"] == "failure"
    assert got["model"] == TOP
    assert got["receipt"] == ""


def test_the_step_that_was_already_continue_on_error_never_fails_here(tmp_path):
    proc, got = _finish(tmp_path, first="failure",
                        first_exec=_write(tmp_path, "a.json", _long_failure()),
                        required=False)
    assert proc.returncode == 0
    assert got["outcome"] == "failure"


def test_a_clean_run_on_fable_posts_no_receipt(tmp_path):
    proc, got = _finish(tmp_path, first="success",
                        first_exec=_write(tmp_path, "a.json", _success(TOP)))
    assert proc.returncode == 0
    assert got["outcome"] == "success"
    assert got["receipt"] == ""


def test_a_silent_cli_fallback_is_named_by_the_model_that_answered(tmp_path):
    # Gap 2: the CLI's own --fallback-model fired inside the step, so the
    # heartbeat said Fable while Opus planned. The record's modelUsage says who.
    payload = [{"type": "result", "subtype": "success", "is_error": False,
                "num_turns": 40, "total_cost_usd": 4.1,
                "modelUsage": {TOP: {"outputTokens": 0},
                               SECOND: {"outputTokens": 28000}}}]
    proc, got = _finish(tmp_path, first="success",
                        first_exec=_write(tmp_path, "a.json", payload))
    assert proc.returncode == 0
    assert got["receipt"].startswith("DEGRADED"), got
    assert f"{TOP} (asked) / {SECOND} (answered)" in got["receipt"]


# --------------------------------------------------------------------------- #
# the wiring, at every planner site                                            #
# --------------------------------------------------------------------------- #

def _steps() -> list[dict]:
    return yaml.safe_load(WF.read_text())["jobs"]["plan"]["steps"]


def _index(step_id: str) -> int:
    for i, step in enumerate(_steps()):
        if step.get("id") == step_id:
            return i
    raise AssertionError(f"plan.yml has no step with id {step_id!r}")


def _by_id(step_id: str) -> dict:
    return _steps()[_index(step_id)]


@pytest.mark.parametrize("site", SITES, ids=SITE_IDS)
def test_the_five_steps_sit_in_order_right_after_the_planner_step(site):
    # The capacity read selects a model, so the model-home token is minted
    # again between it and the planner step that may have aged the first one
    # past its hour (DRE-6940), and only when the capacity read runs. Each of
    # the two model steps is followed by the step that keeps its transcript
    # before the next model step overwrites it (DRE-9857).
    name, orig, cap, mint, retry, done, _mint0, _coe = site
    at = _index(orig)
    home = f"model_home_{cap}"
    assert [_steps()[at + k].get("id") for k in range(8)] == [
        orig, f"capture_{orig}", home, cap, mint, retry, f"capture_{retry}", done]
    assert _by_id(home).get("if") == _by_id(cap).get("if")


@pytest.mark.parametrize("site", SITES, ids=SITE_IDS)
def test_the_planner_step_does_not_end_the_job_before_it_is_read(site):
    assert _by_id(site[1]).get("continue-on-error") is True


@pytest.mark.parametrize("site", SITES, ids=SITE_IDS)
def test_the_capacity_read_runs_only_on_a_failed_attempt(site):
    name, orig, cap, *_ = site
    step = _by_id(cap)
    assert f"steps.{orig}.outcome == 'failure'" in step["if"]
    assert "!cancelled()" in step["if"]
    assert "planner_capacity.py decide" in step["run"]
    assert "${{" not in step["run"], "substitutions go in env: (DRE-3484)"


@pytest.mark.parametrize("site", SITES, ids=SITE_IDS)
def test_the_retry_is_the_same_step_on_the_next_rung(site):
    name, orig, cap, mint, retry, done, mint0, _coe = site
    a, b = _by_id(orig), _by_id(retry)
    assert b["uses"] == a["uses"]
    assert b["if"] == f"({a['if']}) && steps.{cap}.outputs.retry == 'true'", (
        "gated on the original's route too (tests/test_planning_route.py)")
    assert b.get("continue-on-error") is True
    assert b["env"] == a["env"]
    for key in a["with"]:
        if key in ("github_token", "claude_args"):
            continue
        assert b["with"][key] == a["with"][key], f"{retry}.with.{key} drifted from {orig}"
    assert a["with"]["github_token"] == f"${{{{ steps.{mint0}.outputs.token }}}}"
    assert b["with"]["github_token"] == f"${{{{ steps.{mint}.outputs.token }}}}"
    # The retry runs on the NEXT RUNG, so both arguments that name a model move
    # with it: the id, and the effort level that rung declares (DRE-4836).
    expected = (a["with"]["claude_args"]
                .replace("--model ${{ steps.model.outputs.model }}",
                         f"--model ${{{{ steps.{cap}.outputs.model }}}}")
                .replace("${{ steps.model.outputs.effort_arg }}",
                         f"${{{{ steps.{cap}.outputs.effort_arg }}}}")
                .replace("${{ steps.model.outputs.fallback_arg }}\n", ""))
    assert b["with"]["claude_args"] == expected


@pytest.mark.parametrize("site", SITES, ids=SITE_IDS)
def test_the_retry_reads_a_token_minted_after_the_failed_attempt(site):
    name, orig, cap, mint, retry, *_ = site
    step = _by_id(mint)
    assert step["uses"] == _by_id("app_plan")["uses"]
    assert step["with"] == _by_id("app_plan")["with"]
    assert step["if"] == _by_id(retry)["if"], "minted exactly when it is spent"


@pytest.mark.parametrize("site", SITES, ids=SITE_IDS)
def test_the_finish_decides_and_posts_the_receipt(site):
    name, orig, cap, mint, retry, done, _mint0, already_coe = site
    step = _by_id(done)
    assert f"steps.{orig}.outcome == 'success'" in step["if"]
    assert f"steps.{orig}.outcome == 'failure'" in step["if"]
    assert "planner_capacity.py finish" in step["run"]
    assert "${{" not in step["run"], "substitutions go in env: (DRE-3484)"
    env = step["env"]
    assert env["FIRST_OUTCOME"] == f"${{{{ steps.{orig}.outcome }}}}"
    assert env["SECOND_OUTCOME"] == f"${{{{ steps.{retry}.outcome }}}}"
    assert env["SECOND_MODEL"] == f"${{{{ steps.{cap}.outputs.model }}}}"
    assert env["BECAUSE"] == f"${{{{ steps.{cap}.outputs.because }}}}"
    assert "🧠 model-attempt:" in step["run"]
    if already_coe:
        assert step.get("continue-on-error") is True
        assert "--required" not in step["run"]
    else:
        assert not step.get("continue-on-error")
        assert "--required" in step["run"]


def test_the_death_step_reads_the_attempt_that_counted():
    env = next(s for s in _steps() if s.get("name") == "Record is_error death")["env"]
    assert env["MODEL_USED"] == ("${{ steps.plan_done.outputs.model || "
                                 "steps.model.outputs.model }}")
    assert env["EXEC_FILE_USED"] == ("${{ steps.plan_done.outputs.execution_file || "
                                     "steps.claude.outputs.execution_file }}")


def test_the_second_critic_decision_reads_the_re_plan_that_counted():
    uses = [s for s in _steps()
            if "REPLAN_OUTCOME" in (s.get("env") or {})]
    assert uses, "the send-back step still reads the re-plan outcome"
    for step in uses:
        assert step["env"]["REPLAN_OUTCOME"] == (
            "${{ steps.postreplan_done.outputs.outcome || steps.postreplan.outcome }}")


# --------------------------------------------------------------------------- #
# the two run blocks, executed                                                 #
# --------------------------------------------------------------------------- #

def _bash(step: dict, tmp: Path, env_extra: dict):
    tree = tmp / ".bureau-pipeline"
    root = tree / "scripts"
    if not root.exists():
        _pipeline_tree(tree)
        (root / "linear_ops.py").write_text(
            "import json,os,sys\n"
            "open(os.environ['STUB_LINEAR_LOG'],'a').write(json.dumps(sys.argv[1:])+'\\n')\n")
    out = tmp / "gh_output"
    env = model_fixture.home_env(tree, HOME)
    env.update({"GITHUB_OUTPUT": str(out), "RUNNER_TEMP": str(tmp),
                "GITHUB_SERVER_URL": "https://github.com",
                "GITHUB_REPOSITORY": "dreadnought-foundry/portico",
                "GITHUB_RUN_ID": "34924370626",
                "LINEAR_API_KEY": "stub", "STUB_LINEAR_LOG": str(tmp / "linear.log")})
    for key, value in (step.get("env") or {}).items():
        env.setdefault(key, "")
    env.update(env_extra)
    proc = subprocess.run(["bash", "-e", "-c", step["run"]], cwd=tmp, env=env,
                          capture_output=True, text=True)
    return proc, _outputs(out)


def test_the_plan_epic_steps_run_end_to_end_on_a_refusal(tmp_path):
    first = _write(tmp_path, "first.json", _refusal())
    proc, cap = _bash(_by_id("plan_cap"), tmp_path, {
        "EXEC_FILE": first, "MODEL": TOP, "EPIC": "DRE-3949"})
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert cap["retry"] == "true" and cap["model"] == SECOND

    second = _write(tmp_path, "second.json", _success(SECOND))
    (tmp_path / "gh_output").unlink()
    proc, done = _bash(_by_id("plan_done"), tmp_path, {
        "FIRST_OUTCOME": "failure", "SECOND_OUTCOME": "success",
        "FIRST_EXEC": first, "SECOND_EXEC": second, "ASKED": TOP,
        "SECOND_MODEL": SECOND, "BECAUSE": cap["because"], "EPIC": "DRE-3949"})
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert done["model"] == SECOND and done["outcome"] == "success"
    posted = [json.loads(l) for l in (tmp_path / "linear.log").read_text().splitlines()]
    assert len(posted) == 1
    assert posted[0][0] == "comment" and posted[0][1] == "DRE-3949"
    body = posted[0][2]
    assert body.startswith("🧠 model-attempt: DEGRADED")
    assert "/actions/runs/34924370626" in body, "dedupe_dispatch reads the run id"


def test_the_plan_epic_finish_fails_the_job_on_a_genuine_failure(tmp_path):
    first = _write(tmp_path, "first.json", _long_failure())
    proc, cap = _bash(_by_id("plan_cap"), tmp_path, {
        "EXEC_FILE": first, "MODEL": TOP, "EPIC": "DRE-3949"})
    assert cap["retry"] == "false"
    (tmp_path / "gh_output").unlink()
    proc, done = _bash(_by_id("plan_done"), tmp_path, {
        "FIRST_OUTCOME": "failure", "SECOND_OUTCOME": "skipped",
        "FIRST_EXEC": first, "SECOND_EXEC": "", "ASKED": TOP,
        "SECOND_MODEL": "", "BECAUSE": "", "EPIC": "DRE-3949"})
    assert proc.returncode != 0
    assert not (tmp_path / "linear.log").exists(), "no receipt for a run nobody fell from"


@pytest.mark.parametrize("site", SITES, ids=SITE_IDS)
def test_every_capacity_retry_step_carries_its_planner_steps_route(site):
    """The re-run steps belong to their planner step's route and no other.

    The retired wave route's own wiring test caught `wave_cap` and `wave_done`
    gated only on the wave step's outcome; nothing pinned the same for the
    plan epic and the two re-plans, so dropping the route from any of their
    four steps would have passed. A step off its route runs for a card on
    another one — a finished? step that fails the job, or a re-run nobody's
    route asked for."""
    name, orig, cap, mint, retry, done, _mint0, _coe = site
    route = _by_id(orig)["if"]
    assert route, f"{orig} is gated on a route"
    for step_id in (cap, mint, retry, done):
        gate = str(_by_id(step_id).get("if") or "")
        assert f"({route})" in gate, (
            f"{step_id} is not gated on {orig}'s route `{route}`: `{gate}`")


# --------------------------------------------------------------------------- #
# the retry on a planner-sweep arm: --fallback-file (DRE-9856)                 #
# --------------------------------------------------------------------------- #

# The declared model of the planner sweep, on no rung of the planner's walk —
# the test's own input, read off the frozen document like every other model
# here and never spelled as a literal (test_model_fixture's seven-file scan),
# and not HELPER, so the two roles never share a model. On a sweep arm the
# `Select model` step's fallback file holds the ladder's own choice; SECOND
# stands for it here (in the frozen document it is the rung the CEO's Opus
# answer names).
SWEEP_MODEL = next(m for group in HOME["groups"] for m in model_fixture.ladder(HOME, group)
                   if m not in JUDGEMENT and m != HELPER)


def _decide(tmp_path, record, model, fallback=None, name="fallback.txt"):
    """`decide` on `record` for `model`, with `--fallback-file` when
    `fallback` is not None — the file is written with `fallback` as its text,
    or not written at all when `fallback` is the `_ABSENT` marker."""
    out = tmp_path / "decide-out"
    out.unlink(missing_ok=True)
    args = ["decide", _write(tmp_path, "x.json", record), "--model", model,
            "--github-output", out]
    if fallback is not None:
        path = tmp_path / name
        path.unlink(missing_ok=True)
        if fallback is not _ABSENT:
            path.write_text(fallback)
        args += ["--fallback-file", path]
    proc = _cli(*args)
    assert proc.returncode == 0, proc.stderr
    return _outputs(out)


_ABSENT = object()


def test_a_sweep_model_refused_retries_on_the_fallback_files_model(tmp_path):
    got = _decide(tmp_path, _refusal(SWEEP_MODEL), SWEEP_MODEL, fallback=SECOND + "\n")
    assert got["retry"] == "true"
    assert got["model"] == SECOND
    # A fresh session at the role's level on that model: `high`, the held
    # planner's, never the arm's.
    assert got["effort_arg"] == "--effort high"
    assert got["because"] == "monthly spend limit"


def test_a_sweep_model_refused_with_no_fallback_file_does_not_retry(tmp_path):
    got = _decide(tmp_path, _refusal(SWEEP_MODEL), SWEEP_MODEL)
    assert got["retry"] == "false"
    assert got["model"] == ""


@pytest.mark.parametrize("fallback", [_ABSENT, "", "\n", SWEEP_MODEL + "\n"],
                         ids=["missing", "empty", "blank-line", "the-refused-model"])
def test_a_sweep_model_with_an_unusable_fallback_file_does_not_retry(tmp_path, fallback):
    got = _decide(tmp_path, _refusal(SWEEP_MODEL), SWEEP_MODEL, fallback=fallback)
    assert got["retry"] == "false"
    assert got["model"] == ""


def _today(tmp_path, record, model):
    return _decide(tmp_path, record, model)


FILES = [None, _ABSENT, "", f"{TOP}\n", f"{SECOND}\n", f"{LAST}\n", f"{SWEEP_MODEL}\n"]
FILE_IDS = ["no-flag", "missing", "empty", "names-top", "names-second",
            "names-last", "names-the-sweep-model"]


@pytest.mark.parametrize("fallback", FILES, ids=FILE_IDS)
def test_a_model_on_the_walk_falls_to_its_own_next_rung(tmp_path, fallback):
    got = _decide(tmp_path, _refusal(TOP), TOP, fallback=fallback)
    assert got == _today(tmp_path, _refusal(TOP), TOP)
    assert (got["retry"], got["model"]) == ("true", SECOND)


@pytest.mark.parametrize("fallback", FILES, ids=FILE_IDS)
def test_the_last_rung_still_has_nowhere_to_fall(tmp_path, fallback):
    got = _decide(tmp_path, _refusal(LAST), LAST, fallback=fallback)
    assert got == _today(tmp_path, _refusal(LAST), LAST)
    assert got["retry"] == "false"


@pytest.mark.parametrize("payload", [_long_failure(), _turn_cap()],
                         ids=["long-genuine-failure", "turn-cap"])
@pytest.mark.parametrize("model", [TOP, SWEEP_MODEL], ids=["on-the-walk", "sweep-model"])
def test_a_genuine_failure_gets_no_retry_with_a_fallback_file(tmp_path, payload, model):
    got = _decide(tmp_path, payload, model, fallback=f"{SECOND}\n")
    assert got["retry"] == "false"
    assert got["model"] == ""


# A sweep's model may also be a rung of the walk. The file then holds today's
# planner, and today's planner is where the retry goes (DRE-9859).

@pytest.fixture(scope="module")
def sweep_tree(tmp_path_factory):
    return _pipeline_tree(tmp_path_factory.mktemp("sweep") / "tree")


def _decide_in_sweep(tree, tmp_path, model, *, fallback, declares, window=(-5, 5)):
    """`decide` on a refusal of `model`, in a tree that declares a sweep of
    `declares` — or carries `declares` as the file's text when it isn't an id."""
    day = datetime.now(ZoneInfo("America/Los_Angeles")).date()
    start, end = (str(day + timedelta(days=n)) for n in window)
    (tree / "config" / "planner-sweep.json").write_text(
        declares if declares.startswith("{") else json.dumps(
            {"model": declares, "arms": ["held", "medium"], "from": start, "until": end}))
    out = tmp_path / "sweep-out"
    out.unlink(missing_ok=True)
    (tmp_path / "fallback.txt").write_text(fallback)
    proc = subprocess.run(
        [sys.executable, str(tree / "scripts" / "planner_capacity.py"), "decide",
         _write(tmp_path, "x.json", _refusal(model)), "--model", model,
         "--fallback-file", str(tmp_path / "fallback.txt"), "--github-output", str(out)],
        capture_output=True, text=True, env=model_fixture.home_env(tree, HOME))
    assert proc.returncode == 0, proc.stderr
    got = _outputs(out)
    return got["retry"], got["model"], got["effort_arg"]


@pytest.mark.parametrize("model", [SECOND, LAST], ids=["a-middle-rung", "the-last-rung"])
def test_the_open_sweeps_model_on_the_walk_falls_to_todays_planner(sweep_tree, tmp_path, model):
    got = _decide_in_sweep(sweep_tree, tmp_path, model, fallback=f"{TOP}\n", declares=model)
    # TOP declares no level in the frozen document, so none is asked for: never
    # the arm's.
    assert got == ("true", TOP, "")


def test_a_window_that_closed_after_the_choice_changes_no_retry(sweep_tree, tmp_path):
    """Chosen on the last day, refused after midnight: the file still says
    what the run was given, whatever today's date is."""
    got = _decide_in_sweep(sweep_tree, tmp_path, LAST, fallback=f"{TOP}\n",
                           declares=LAST, window=(-9, -1))
    assert got == ("true", TOP, "")


@pytest.mark.parametrize("window", [(-9, -1), (1, 9)], ids=["closed", "not-open-yet"])
@pytest.mark.parametrize("model, below", [(SECOND, LAST), (LAST, "")],
                         ids=["a-middle-rung", "the-last-rung"])
def test_outside_the_window_the_retry_is_todays(sweep_tree, tmp_path, window, model, below):
    """`Select model` then writes the rung below, or nothing under the last."""
    today = _today(tmp_path, _refusal(model), model)
    got = _decide_in_sweep(sweep_tree, tmp_path, model, fallback=f"{below}\n",
                           declares=model, window=window)
    assert got == (today["retry"], today["model"], today["effort_arg"])
    assert got[1] == below


def test_any_other_model_falls_to_its_own_next_rung_in_the_window(sweep_tree, tmp_path):
    got = _decide_in_sweep(sweep_tree, tmp_path, TOP, fallback=f"{LAST}\n", declares=LAST)
    assert got == ("true", SECOND, "--effort high")


@pytest.mark.parametrize("fallback", ["", "\n", f"{TOP}\n"], ids=["empty", "blank-line", "itself"])
def test_the_open_sweeps_model_with_no_planner_in_the_file_falls_as_today(
        sweep_tree, tmp_path, fallback):
    got = _decide_in_sweep(sweep_tree, tmp_path, TOP, fallback=fallback, declares=TOP)
    assert got == ("true", SECOND, "--effort high")


def test_a_declaration_the_checks_refuse_sweeps_nothing(sweep_tree, tmp_path):
    got = _decide_in_sweep(sweep_tree, tmp_path, LAST, fallback=f"{TOP}\n",
                           declares=json.dumps({"model": LAST}))
    assert got == ("false", "", "")


def _default_walk():
    """The planner's walk under the defaults in the code — what a run with no
    home selects from — read off them, never written as a literal."""
    import model_fallback

    defaults = model_fallback.code_defaults()
    return list(defaults["ladders"][defaults["kinds"][defaults["agents"]["planner"]]])


@pytest.mark.parametrize("fallback", FILES, ids=FILE_IDS)
def test_on_the_defaults_in_the_code_the_top_rung_falls_to_the_second(tmp_path, fallback):
    """With no home, the walk is the code's: its top rung (Claude Opus 5.5
    today) falls to its second (Claude Fable 5.1), with or without the file."""
    walk = _default_walk()
    out = tmp_path / "decide-out"
    args = [sys.executable, str(SCRIPT), "decide",
            _write(tmp_path, "x.json", _refusal(walk[0])), "--model", walk[0],
            "--github-output", str(out)]
    if fallback is not None:
        path = tmp_path / "fallback.txt"
        if fallback is not _ABSENT:
            path.write_text(fallback)
        args += ["--fallback-file", str(path)]
    env = {k: v for k, v in os.environ.items()
           if k not in ("BUREAU_MODEL_HOME_TOKEN", "BUREAU_MODEL_HOME_FILE")}
    proc = subprocess.run(args, capture_output=True, text=True, env=env)
    assert proc.returncode == 0, proc.stderr
    got = _outputs(out)
    assert (got["retry"], got["model"]) == ("true", walk[1])
