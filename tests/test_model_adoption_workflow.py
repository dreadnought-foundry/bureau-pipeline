"""RED-first tests for DRE-3898 — the model adoption workflow.

THE PROBLEM. The CEO gave three rules on 2026-09-14 for a model the catalog
offers that the pipeline has never configured, and two sibling cards built
them as code: `scripts/model_adoption.py` (DRE-3895) sorts every candidate into
`adopt` / `ignore` / `ask`, and `scripts/model_adoption_actions.py` (DRE-3903)
applies, renders and files. `model-trial.yml` (DRE-3897) runs a candidate for
real. Nothing ran any of it. `.github/workflows/model-adoption.yml` is the
schedule that makes the three rules happen without him:

  * `ignore` — a line in the summary table and nothing else;
  * `ask`    — ONE question card per candidate, for the CEO's queue;
  * `adopt`  — the FIRST candidate only, one in flight at a time: a trial,
               then (passed) ONE write of the model home under the adoption's
               own name and a record card (DRE-6943 — no branch, no pull
               request), or (failed) ONE `model_trial:<candidate>` console
               alert, its `Model trial failed:` card the fallback (DRE-7456);
  * a `degraded` trial, or a pinned Claude Code that cannot run the candidate
    at full strength, opens DRE-5121's pin-raise pull request instead.

WHY SOME OF THIS FILE EXECUTES THE WORKFLOW'S SCRIPTS. "A day with no `adopt`
candidate runs no trial" and "an adoption already open holds the rail" are
claims about behaviour. The `run:` blocks are extracted from the YAML and run
under bash against synthetic Decision records and a fake `gh`, the discipline
`tests/test_model_trial_workflow.py` applies to the trial's own scoring script.
The rest parses the YAML, in the style of `tests/test_model_catalog.py`'s
workflow tests.

Run: cd bureau-pipeline && python3 -m pytest tests/test_model_adoption_workflow.py -v
"""

from __future__ import annotations

import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"
WORKFLOW = WORKFLOWS / "model-adoption.yml"
MEDIC_STUB = WORKFLOWS / "self-medic.yml"

sys.path.insert(0, str(ROOT / "scripts"))

import check_workflow_watchers as watchers  # noqa: E402
import claude_code_pin  # noqa: E402

NAME = "Model adoption"
CRON = "17 7 * * *"
TRIAL_USES = "./.github/workflows/model-trial.yml"

# Every write the workflow may make, and the only ones. `ignore` has none. A
# failed trial raises a console alert, not a card (DRE-7456), and a passed one
# resolves it — both through the notice client.
CARD_WRITES = ("open-question-card", "open-record-card", "pipeline_notice.py raise",
               "pipeline_notice.py resolve")
GITHUB_WRITES = ("git push", "gh pr create")

# The adoption, in the order DRE-6943 fixes (after the trial job): the home is
# written, then the record card says what the write did.
ADOPT_ORDER = (
    "model_adoption_actions.py apply",
    "model_adoption_actions.py open-record-card",
)

# The three scripts whose every step holds the model-home read token — one
# rule for the file (DRE-6943), named with or without `.py`, so a heredoc
# that imports one is held to it too.
HOME_SCRIPTS = re.compile(r"\b(model_adoption_actions|model_adoption|claude_code_pin)\b")
HOME_TOKEN = "${{ steps.model_home.outputs.token }}"
CANDIDATE_EXPR = "${{ needs.classify.outputs.candidate }}"
# The ref the pin trials run on: the pin-raise branch, or the ref an operator
# hands a hand-started run (DRE-9462).
PIN_TRIAL_REF = "${{ inputs.pin_trial_ref || needs.pin-raise.outputs.branch }}"
WRITE_TOKEN = "${{ steps.model_home_write.outputs.token }}"
# The steps that built the adoption's pull request, gone with it.
PR_STEPS = (
    "Render the adoption pull request",
    "Create the adoption branch off origin/main, or reuse it",
    "Regenerate the derived model regions",
    "Run the model tests (informational)",
    "Commit and push the adoption branch",
    "Open the adoption pull request",
)


# --------------------------------------------------------------------------- #
# Reading the workflow                                                         #
# --------------------------------------------------------------------------- #

def _doc() -> dict:
    return yaml.safe_load(WORKFLOW.read_text())


def _text() -> str:
    return WORKFLOW.read_text()


def _uncommented() -> str:
    return "\n".join(line for line in _text().splitlines()
                     if not line.lstrip().startswith("#"))


def _on(doc: dict) -> dict:
    # YAML 1.1 parses the bare key `on` as boolean True.
    on = doc.get("on", doc.get(True))
    return on if isinstance(on, dict) else {}


def _jobs(doc: dict | None = None) -> dict:
    return (doc or _doc()).get("jobs") or {}


def _job(name: str) -> dict:
    job = _jobs().get(name)
    assert isinstance(job, dict), f"{WORKFLOW.name} has no `{name}` job"
    return job


def _steps(job: dict) -> list[dict]:
    return [s for s in job.get("steps") or [] if isinstance(s, dict)]


def _all_steps() -> list[dict]:
    return [s for job in _jobs().values() for s in _steps(job or {})]


def _run_steps(job: dict | None = None) -> str:
    steps = _steps(job) if job is not None else _all_steps()
    return "\n".join(s.get("run", "") for s in steps)


def _step_by_id(job: dict, step_id: str) -> dict:
    for step in _steps(job):
        if step.get("id") == step_id:
            return step
    raise AssertionError(f"no step with id {step_id!r}")


def _steps_running(needle: str) -> list[dict]:
    return [s for s in _all_steps() if needle in (s.get("run") or "")]


def _job_if(name: str) -> str:
    return str(_job(name).get("if") or "")


def _trial_jobs() -> dict:
    return {name: job for name, job in _jobs().items()
            if (job or {}).get("uses") == TRIAL_USES}


# --------------------------------------------------------------------------- #
# 1. Schedule, dispatch, concurrency, timeout                                  #
# --------------------------------------------------------------------------- #

def test_the_workflow_is_named_model_adoption():
    assert _doc().get("name") == NAME


def test_it_runs_daily_at_07_17_utc():
    schedule = _on(_doc()).get("schedule")
    assert schedule == [{"cron": CRON}], (
        "the CEO on 2026-09-28: 'it needs to look at it almost every day' — "
        f"daily at 07:17 UTC, `{CRON}`")


def test_it_is_dispatchable_with_a_boolean_dry_run_defaulting_false():
    dispatch = _on(_doc()).get("workflow_dispatch") or {}
    dry_run = (dispatch.get("inputs") or {}).get("dry_run")
    assert dry_run, "workflow_dispatch must take a `dry_run` input"
    assert dry_run.get("type") == "boolean"
    assert dry_run.get("default") is False


def test_one_run_at_a_time_in_the_model_adoption_group():
    concurrency = _doc().get("concurrency")
    assert isinstance(concurrency, dict)
    assert concurrency.get("group") == "model-adoption"
    assert concurrency.get("cancel-in-progress") is False, (
        "a queued run must not cancel one between its push and its pull request")


def test_every_job_that_runs_steps_is_capped_at_30_minutes():
    for name, job in _jobs().items():
        if "uses" in job:
            continue  # a reusable-workflow call takes no timeout of its own
        assert job.get("timeout-minutes") == 30, name


# --------------------------------------------------------------------------- #
# 2. One live catalog read, classified — never the committed snapshot          #
# --------------------------------------------------------------------------- #

def test_it_snapshots_the_live_catalog_into_runner_temp_then_classifies_it():
    runs = _run_steps(_job("classify"))
    snapshot = 'python3 scripts/model_catalog.py snapshot "$RUNNER_TEMP/catalog.json"'
    classify = ('python3 scripts/model_adoption.py classify --snapshot '
                '"$RUNNER_TEMP/catalog.json"')
    assert snapshot in runs
    assert classify in runs
    assert runs.index(snapshot) < runs.index(classify)


def test_the_catalog_is_fetched_exactly_once():
    assert _run_steps().count("model_catalog.py snapshot") == 1


def test_it_never_reads_the_committed_models_json():
    """The committed snapshot stopped updating on 2026-08-10 (DRE-3879)."""
    assert "models.json" not in _uncommented()


def test_apply_edits_against_the_same_catalog_the_rule_classified():
    for step in _steps_running("model_adoption_actions.py apply"):
        assert '--snapshot "$RUNNER_TEMP/catalog.json"' in step["run"]


# --------------------------------------------------------------------------- #
# 3. A quiet day: no trial, no model call                                      #
# --------------------------------------------------------------------------- #

def test_the_only_model_call_is_the_trial_and_it_is_gated_on_an_adopt_route():
    """No step in this file runs a model itself; the two trial jobs do, and
    each runs only when the classify job handed on a candidate to act on."""
    assert "claude-code-action" not in _uncommented()
    trials = _trial_jobs()
    assert set(trials) == {"trial", "pin-trial"}
    assert _job_if("trial") == "${{ !inputs.pin_trial_ref && needs.classify.outputs.route == 'trial' }}"
    assert "needs.pin-raise.outputs.branch != ''" in _job_if("pin-trial-models")
    assert "needs.pin-trial-models.result == 'success'" in _job_if("pin-trial")


def test_the_pin_raise_runs_only_for_a_degraded_trial_or_a_pin_route():
    cond = _job_if("pin-raise")
    assert "needs.classify.outputs.route == 'pin'" in cond
    assert "needs.trial.outputs.outcome == 'degraded'" in cond


def test_the_trial_is_model_trial_yml_with_the_candidate_and_inherited_secrets():
    trial = _job("trial")
    assert trial["uses"] == TRIAL_USES
    assert trial["with"]["model"] == "${{ needs.classify.outputs.candidate }}"
    assert trial.get("secrets") == "inherit"
    assert trial["with"].get("pipeline_ref"), "model-trial.yml requires pipeline_ref"


def test_the_pin_trial_runs_on_the_raised_pin_branch():
    trial = _job("pin-trial")
    assert trial["with"]["pipeline_ref"] == PIN_TRIAL_REF
    assert "needs.pin-raise.outputs.branch" in trial["with"]["pipeline_ref"]
    assert trial.get("secrets") == "inherit"


def test_the_pin_trial_is_one_trial_per_listed_model_not_only_the_candidate():
    """DRE-9462: a pin raise changes the Claude Code every agent run executes,
    so every ladder's top rung is trialled on it beside the candidate —
    one model-trial.yml call per model `trial-models` lists."""
    trial = _job("pin-trial")
    assert trial["with"]["model"] != CANDIDATE_EXPR, "not the candidate alone"
    assert trial["with"]["model"] == "${{ matrix.model }}"
    strategy = trial.get("strategy") or {}
    assert strategy.get("fail-fast") is False, "one model failing cancels no other"
    assert strategy["matrix"] == {
        "model": "${{ fromJSON(needs.pin-trial-models.outputs.models) }}"}
    assert trial["with"]["result_artifact"] == "pin-trial-${{ matrix.model }}"
    assert "pin-trial-models" in trial["needs"]


def _write_fake_gh(tmp_path: Path, prs: list[dict]) -> Path:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    gh = bin_dir / "gh"
    gh.write_text("#!/usr/bin/env bash\ncat \"$FAKE_GH_PRS\"\n")
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    (tmp_path / "prs.json").write_text(json.dumps(prs))
    return bin_dir


def _run_step(tmp_path: Path, step: dict, env_extra: dict | None = None,
              prs: list[dict] | None = None):
    """Run a step's real `run:` block from the repo root, with RUNNER_TEMP,
    GITHUB_OUTPUT and GITHUB_STEP_SUMMARY in `tmp_path`. Returns (proc,
    outputs, summary)."""
    script = tmp_path / "step.sh"
    script.write_text("set -eo pipefail\n" + step["run"])
    out = tmp_path / "github_output"
    out.write_text("")
    summary = tmp_path / "step_summary"
    summary.write_text("")
    env = {k: v for k, v in os.environ.items()
           if k not in ("GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY")}
    env.update({
        "RUNNER_TEMP": str(tmp_path),
        "GITHUB_OUTPUT": str(out),
        "GITHUB_STEP_SUMMARY": str(summary),
        "GITHUB_REPOSITORY": "dreadnought-foundry/bureau-pipeline",
        "FAKE_GH_PRS": str(tmp_path / "prs.json"),
    })
    if prs is not None:
        env["PATH"] = f"{_write_fake_gh(tmp_path, prs)}{os.pathsep}{env['PATH']}"
    env.update(env_extra or {})
    proc = subprocess.run(["bash", str(script)], cwd=ROOT, env=env,
                          capture_output=True, text=True)
    outputs = dict(line.split("=", 1)
                   for line in out.read_text().splitlines() if "=" in line)
    return proc, outputs, summary.read_text()


def _decision(candidate: str, rule: str, reason: str = "evidence") -> dict:
    return {
        "candidate": candidate, "display_name": candidate.title(),
        "created_at": "2026-11-01T00:00:00Z", "family": "sonnet", "rule": rule,
        "replaces": ([{"ladder": "workhorse", "model": "old-sonnet",
                       "created_at": "2026-06-29T00:00:00Z",
                       "price": {"input": 2.0, "output": 10.0}}]
                     if rule == "adopt" else []),
        "price": {"input": 2.0, "output": 10.0},
        "reason": reason,
    }


HOME_READ = {"state": "read", "written_at": "2026-10-11T18:03:12Z",
             "line": "model-home: read — written 2026-10-11T18:03:12Z by console"}


def _pick(tmp_path: Path, decisions: list[dict], home: dict | None = None):
    (tmp_path / "decisions.json").write_text(json.dumps(decisions))
    (tmp_path / "home-read.json").write_text(json.dumps(home or HOME_READ))
    return _run_step(tmp_path, _step_by_id(_job("classify"), "pick"))


def _route(tmp_path: Path, **env):
    step = _step_by_id(_job("classify"), "route")
    full = {"CANDIDATE": "", "IN_FLIGHT": "", "SUPPORTS": "", "SUPPORTS_WHY": "",
            "STABLE": "", "STABLE_VERSION": "", "MAIN_VERSION": ""}
    full.update(env)
    return _run_step(tmp_path, step, full)


def test_a_day_with_no_candidate_hands_nothing_on(tmp_path):
    proc, out, summary = _pick(tmp_path, [])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert out["candidate"] == ""
    assert out["asks"] == "0"
    assert out["written_at"] == HOME_READ["written_at"]
    assert "No candidate today" in summary
    _, route, _ = _route(tmp_path, CANDIDATE=out["candidate"])
    assert route["route"] == "", "no candidate must route to no trial"


def test_an_ignore_only_day_is_a_summary_line_and_nothing_else(tmp_path):
    proc, out, summary = _pick(tmp_path, [
        _decision("old-haiku-3", "ignore", "superseded by what we run")])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert out == {"candidate": "", "asks": "0", "written_at": HOME_READ["written_at"]}
    assert "| `old-haiku-3` | ignore | superseded by what we run |" in summary
    assert not list(tmp_path.glob("ask-*.json"))
    assert not (tmp_path / "decision.json").exists()


def test_every_candidate_is_a_row_with_its_id_rule_and_reason(tmp_path):
    decisions = [_decision("new-sonnet-9", "adopt", "newer at the same price"),
                 _decision("new-family-1", "ask", "new model family nobody runs"),
                 _decision("old-haiku-3", "ignore", "older | superseded")]
    _, _, summary = _pick(tmp_path, decisions)
    assert "| Candidate | Rule | Reason |" in summary
    for d in decisions:
        assert f"| `{d['candidate']}` | {d['rule']} |" in summary
    assert "older \\| superseded" in summary, "a pipe in a reason must not split the row"


def test_each_ask_gets_its_own_decision_file(tmp_path):
    proc, out, _ = _pick(tmp_path, [
        _decision("new-family-1", "ask", "new model family"),
        _decision("new-family-2", "ask", "no declared price")])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert out["asks"] == "2"
    assert out["candidate"] == "", "an ask is a question, never a trial"
    files = sorted(tmp_path.glob("ask-*.json"))
    assert [json.loads(f.read_text())["candidate"] for f in files] == [
        "new-family-1", "new-family-2"]


def test_only_the_first_adopt_decision_is_acted_on(tmp_path):
    proc, out, summary = _pick(tmp_path, [
        _decision("new-sonnet-9", "adopt"), _decision("new-opus-9", "adopt")])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert out["candidate"] == "new-sonnet-9"
    assert json.loads((tmp_path / "decision.json").read_text())["candidate"] == "new-sonnet-9"
    assert "new-opus-9" in summary, "the waiting candidate is named, not dropped"


def test_an_unreadable_classification_fails_the_run(tmp_path):
    (tmp_path / "decisions.json").write_text("not json")
    (tmp_path / "home-read.json").write_text(json.dumps(HOME_READ))
    proc, _, _ = _run_step(tmp_path, _step_by_id(_job("classify"), "pick"))
    assert proc.returncode != 0


@pytest.mark.parametrize("state, line", [
    ("unreadable", "model-home: unreadable — the GitHub API answered HTTP 403 for "
                   "BUREAU_MODEL_CHOICES; running on the defaults in the code"),
    ("not set", "model-home: not set — running on the defaults in the code"),
])
def test_a_home_that_was_not_read_stops_green_with_its_line(tmp_path, state, line):
    """An adoption is never decided against the defaults in the code: the run
    classifies nothing, says the home's line in its summary, and stays green."""
    proc, out, summary = _pick(tmp_path, [], {"state": state, "written_at": None,
                                              "line": line})
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert out == {"candidate": "", "asks": "0", "written_at": ""}
    assert line in summary
    assert "No candidate today" not in summary
    _, route, _ = _route(tmp_path, CANDIDATE=out["candidate"])
    assert route["route"] == ""


def test_the_classify_step_records_the_home_it_read():
    step = next(s for s in _steps(_job("classify"))
                if "model_adoption.py classify" in (s.get("run") or ""))
    assert '--home-out "$RUNNER_TEMP/home-read.json"' in step["run"]
    assert _job("classify")["outputs"]["written_at"] == "${{ steps.pick.outputs.written_at }}"


def test_the_route_trials_a_supported_or_unknown_candidate(tmp_path):
    for supports in ("yes", "unknown", ""):
        _, out, _ = _route(tmp_path, CANDIDATE="new-sonnet-9", SUPPORTS=supports,
                           STABLE="yes", STABLE_VERSION="2.1.354",
                           MAIN_VERSION="2.1.354")
        assert out["route"] == "trial", supports


@pytest.mark.parametrize("stable", ["no", "unknown", ""])
@pytest.mark.parametrize("supports", ["yes", "unknown", ""])
def test_the_route_trials_nothing_until_stable_carries_the_pin(tmp_path, stable, supports):
    """DRE-11847: a candidate the pinned Claude Code runs is trialled only when
    `stable` carries that pin. Otherwise no route — nothing is trialled,
    written or opened — and the run says what it waits for."""
    proc, out, summary = _route(tmp_path, CANDIDATE="claude-opus-5-6", SUPPORTS=supports,
                                STABLE=stable, STABLE_VERSION="2.1.321" if stable == "no" else "none",
                                MAIN_VERSION="2.1.354")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert out["route"] == ""
    shown = "2.1.321" if stable == "no" else "none"
    line = (f"Waiting for stable to carry Claude Code 2.1.354 (it carries {shown}) "
            "before trialling claude-opus-5-6 — the next run checks again.")
    assert line in proc.stdout
    assert line in summary


def test_a_stable_version_that_was_never_read_is_said_as_none(tmp_path):
    proc, out, _ = _route(tmp_path, CANDIDATE="claude-opus-5-6", SUPPORTS="yes",
                          STABLE="", STABLE_VERSION="", MAIN_VERSION="")
    assert out["route"] == ""
    assert ("Waiting for stable to carry Claude Code none (it carries none) before "
            "trialling claude-opus-5-6 — the next run checks again.") in proc.stdout


@pytest.mark.parametrize("stable", ["yes", "no", "unknown", ""])
def test_the_route_raises_the_pin_when_the_pinned_claude_code_says_no(tmp_path, stable):
    # The pin raise is how `stable` comes to carry the version, so it never
    # waits for `stable`.
    _, out, summary = _route(tmp_path, CANDIDATE="new-sonnet-9", SUPPORTS="no",
                             SUPPORTS_WHY="not in its model table", STABLE=stable)
    assert out["route"] == "pin"
    assert "not in its model table" in summary


def test_the_route_reads_the_stable_answer_from_the_stable_step():
    env = _step_by_id(_job("classify"), "route")["env"]
    assert env["STABLE"] == "${{ steps.stable.outputs.answer }}"
    assert env["STABLE_VERSION"] == "${{ steps.stable.outputs.stable }}"
    assert env["MAIN_VERSION"] == "${{ steps.stable.outputs.main }}"


# --------------------------------------------------------------------------- #
# The `stable` channel (DRE-11847)                                             #
# --------------------------------------------------------------------------- #

STABLE_FETCH = "git fetch --no-tags --depth=1 origin +refs/tags/stable:refs/tags/stable"


def _stable_step() -> dict:
    return _step_by_id(_job("classify"), "stable")


def test_the_classify_job_asks_stable_pin_before_the_route():
    steps = _steps(_job("classify"))
    stable = _stable_step()
    route = _step_by_id(_job("classify"), "route")
    assert steps.index(stable) < steps.index(route)
    run = stable["run"]
    assert STABLE_FETCH in run
    assert "git show refs/tags/stable:.github/actions/install-claude-code/action.yml" in run
    assert '"$RUNNER_TEMP/' in run
    assert "model_adoption_actions.py stable-pin --stable-installer" in run
    assert '>> "$GITHUB_OUTPUT"' in run
    assert stable["env"]["CANDIDATE"] == "${{ steps.pick.outputs.candidate }}"


def test_the_stable_step_runs_on_every_run_with_a_candidate_dry_runs_included():
    cond = _stable_step()["if"]
    assert cond == "steps.pick.outputs.candidate != ''"
    assert "DRY_RUN" not in cond


def _fake_git(tmp_path: Path) -> Path:
    bin_dir = tmp_path / "gitbin"
    bin_dir.mkdir(exist_ok=True)
    git = bin_dir / "git"
    git.write_text(
        "#!/usr/bin/env bash\n"
        'echo "$*" >> "$FAKE_GIT_LOG"\n'
        'case "$1" in\n'
        '  fetch) exit "${FAKE_GIT_FETCH_RC:-0}" ;;\n'
        '  show) [ -n "$FAKE_GIT_SHOW" ] && cat "$FAKE_GIT_SHOW" && exit 0; '
        'echo "fatal: invalid object name" >&2; exit 128 ;;\n'
        "esac\n"
        "exit 1\n")
    git.chmod(git.stat().st_mode | stat.S_IEXEC)
    return bin_dir


def _run_stable(tmp_path: Path, *, version: str | None, fetch_rc: int = 0):
    """The `stable` step's real `run:`, with `git` faked: the tag's installer
    pins `version` (None: `git show` finds nothing)."""
    installer = ROOT / ".github" / "actions" / "install-claude-code" / "action.yml"
    main = claude_code_pin.installed_claude_code(ROOT)
    shown = ""
    if version is not None:
        path = tmp_path / "tag-action.yml"
        path.write_text(installer.read_text().replace(
            f'default: "{main}"', f'default: "{version}"', 1))
        shown = str(path)
    env = {
        "CANDIDATE": "claude-opus-5-6",
        "BUREAU_MODEL_HOME_TOKEN": "",
        "FAKE_GIT_LOG": str(tmp_path / "git.log"),
        "FAKE_GIT_SHOW": shown,
        "FAKE_GIT_FETCH_RC": str(fetch_rc),
        "PATH": f"{_fake_git(tmp_path)}{os.pathsep}{os.environ['PATH']}",
    }
    proc, out, summary = _run_step(tmp_path, _stable_step(), env)
    return proc, out, main


def test_the_stable_step_as_written_answers_yes_on_the_same_pin(tmp_path):
    proc, out, main = _run_stable(tmp_path, version=claude_code_pin.installed_claude_code(ROOT))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert out == {"answer": "yes", "stable": main, "main": main}
    assert (f"stable-pin: answer=yes stable={main} main={main} "
            "candidate=claude-opus-5-6") in proc.stderr
    log = (tmp_path / "git.log").read_text()
    assert STABLE_FETCH.split(" ", 1)[1] in log


def test_the_stable_step_as_written_answers_no_on_an_older_pin(tmp_path):
    proc, out, main = _run_stable(tmp_path, version="2.1.1")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert out == {"answer": "no", "stable": "2.1.1", "main": main}


@pytest.mark.parametrize("fetch_rc, version", [(128, "2.1.1"), (0, None)])
def test_a_stable_tag_that_cannot_be_read_is_unknown_and_green(tmp_path, fetch_rc, version):
    proc, out, main = _run_stable(tmp_path, version=version, fetch_rc=fetch_rc)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert out == {"answer": "unknown", "stable": "none", "main": main}


def test_the_classify_job_hands_stables_version_to_the_record_card():
    assert _job("classify")["outputs"]["stable_claude_code"] == (
        "${{ steps.stable.outputs.stable }}")
    step = _step_by_id(_job("adopt"), "record")
    assert step["env"]["STABLE_CLAUDE_CODE"] == (
        "${{ needs.classify.outputs.stable_claude_code }}")
    assert '--stable "$STABLE_CLAUDE_CODE"' in step["run"]


def test_the_header_says_the_old_model_stays_below_and_the_switch_waits_for_stable():
    header = " ".join(" ".join(line.lstrip("# ").split())
                      for line in _text().split("\nname:", 1)[0].splitlines())
    assert "stays in each group directly below the new one" in header
    assert ("a switch waits until `stable` carries the Claude Code this "
            "checkout pins") in header
    assert "when it has left the home" not in header


def test_an_adoption_in_flight_routes_to_nothing(tmp_path):
    _, out, _ = _route(tmp_path, CANDIDATE="new-sonnet-9", IN_FLIGHT="true",
                       SUPPORTS="yes")
    assert out["route"] == ""


def test_the_pinned_support_is_asked_of_the_candidate_before_any_trial():
    step = _step_by_id(_job("classify"), "pin")
    assert 'claude_code_pin.py supports "$CANDIDATE"' in step["run"]
    assert "steps.inflight.outputs.in_flight != 'true'" in step["if"]


# --------------------------------------------------------------------------- #
# 4. One adoption in flight at a time                                          #
# --------------------------------------------------------------------------- #

def _inflight(tmp_path: Path, prs: list[dict]):
    (tmp_path / "decision.json").write_text(json.dumps(_decision("new-sonnet-9", "adopt")))
    return _run_step(tmp_path, _step_by_id(_job("classify"), "inflight"), prs=prs)


def test_no_open_adoption_leaves_the_rail_free(tmp_path):
    proc, out, _ = _inflight(tmp_path, [
        {"title": "fix(DRE-1): something else", "headRefName": "agent/DRE-1-else"}])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert out["in_flight"] == "false"


def test_an_open_pr_with_the_rendered_title_holds_the_rail(tmp_path):
    title = "Adopt new-sonnet-9 on the workhorse ladder (replaces old-sonnet)"
    proc, out, _ = _inflight(tmp_path, [{"title": title, "headRefName": "some/branch"}])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert out["in_flight"] == "true"


def test_any_open_adoption_head_holds_the_rail(tmp_path):
    proc, out, summary = _inflight(tmp_path, [
        {"title": "Adopt another", "headRefName": "agent/DRE-77-adopt-new-opus-9"}])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert out["in_flight"] == "true"
    assert "skipped" in summary


def test_the_card_owed_fallback_head_holds_the_rail(tmp_path):
    """Linear down when an adoption opened: its PR sits on the fallback head,
    `agent/model-adoption-<id>`, and still holds the rail."""
    proc, out, summary = _inflight(tmp_path, [
        {"title": "Adopt another", "headRefName": "agent/model-adoption-new-opus-9"}])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert out["in_flight"] == "true"
    assert "skipped" in summary


def test_the_in_flight_title_is_the_rendered_pr_title():
    run = _step_by_id(_job("classify"), "inflight")["run"]
    assert "model_adoption_actions.py render pr-title" in run
    assert "from model_adoption_actions import fallback_branch, record_branch" in run


# --------------------------------------------------------------------------- #
# 5. ask — ONE question card per candidate; ignore — no write at all           #
# --------------------------------------------------------------------------- #

def test_ask_opens_one_question_card_per_candidate():
    steps = _steps_running("model_adoption_actions.py open-question-card")
    assert len(steps) == 1
    step = steps[0]
    assert 'for DECISION in "$RUNNER_TEMP"/ask-*.json' in step["run"]
    assert "steps.pick.outputs.asks != '0'" in step["if"]
    assert "LINEAR_API_KEY" in (step.get("env") or {})


def test_the_workflow_writes_only_the_cards_the_three_rules_name():
    """`ignore` has no card write of any kind: the only Linear writes in the
    file are the question card (ask) and the record card (adopt, passed). A
    failed trial is a console alert (DRE-7456), whose card is the notice
    client's fallback and never this file's."""
    runs = _run_steps()
    writes = re.findall(r"open-question-card|open-record-card|linear_ops\.py \w[\w-]*",
                        runs)
    assert sorted(set(writes)) == sorted({"open-question-card", "open-record-card"})
    assert "ignore" not in " ".join(str(s.get("if") or "") for s in _all_steps())
    assert "linear_ops" not in runs


def test_every_card_write_push_and_pr_is_guarded_by_dry_run():
    for needle in CARD_WRITES + GITHUB_WRITES:
        steps = _steps_running(needle)
        assert steps, f"nothing runs {needle}"
        for step in steps:
            assert "env.DRY_RUN != 'true'" in str(step.get("if") or ""), (
                f"`{step.get('name')}` runs {needle} without the dry-run guard")
    # The home write too: every `apply` but the `--check` preview.
    writes = [s for s in _steps_running("model_adoption_actions.py apply")
              if "--check" not in s["run"]]
    assert writes
    for step in writes:
        assert "env.DRY_RUN != 'true'" in str(step.get("if") or ""), step.get("name")


def test_dry_run_is_false_on_a_schedule():
    assert _doc()["env"]["DRY_RUN"] == "${{ inputs.dry_run && 'true' || 'false' }}"


def test_a_dry_run_still_prints_the_rendered_texts():
    runs = _run_steps()
    assert "render question-title" in runs and "render question-body" in runs
    assert "render pr-title" in runs
    assert ('apply "$CANDIDATE" --snapshot "$RUNNER_TEMP/catalog.json" '
            '--expect-written-at "$EXPECT_WRITTEN_AT" --check') in runs
    for needle in ("render question-title", "--check"):
        for step in _steps_running(needle):
            if "sync_model_config" in step["run"]:
                continue
            assert "env.DRY_RUN == 'true'" in str(step.get("if")), step.get("name")


# --------------------------------------------------------------------------- #
# 6. adopt — passed: record card, edit, branch, PR, in that order             #
# --------------------------------------------------------------------------- #

def test_the_adopt_job_runs_only_on_a_passed_trial():
    adopt = _job("adopt")
    assert "trial" in adopt["needs"]
    assert "needs.trial.outputs.outcome == 'passed'" in _job_if("adopt")


def test_the_adoption_runs_in_the_card_order():
    runs = _run_steps(_job("adopt"))
    positions = []
    for needle in ADOPT_ORDER:
        assert needle in runs, needle
        positions.append(runs.index(needle))
    assert positions == sorted(positions), dict(zip(ADOPT_ORDER, positions))


def test_the_trial_result_is_written_to_runner_temp_trial_json():
    runs = _run_steps(_job("adopt"))
    assert '"trial.json"' in runs
    for key in ("model", "outcome", "run_url", "summary"):
        assert f'"{key}"' in runs
    record = _step_by_id(_job("adopt"), "record")["run"]
    assert '--trial "$RUNNER_TEMP/trial.json"' in record


def test_the_record_card_names_this_run_and_says_what_apply_did():
    step = _step_by_id(_job("adopt"), "record")
    assert '--run-url "$RUN_URL"' in step["run"]
    assert '--applied "$RUNNER_TEMP/applied.json"' in step["run"]
    assert '>> "$GITHUB_OUTPUT"' in step["run"]
    assert "actions/runs/${{ github.run_id }}" in step["env"]["RUN_URL"]
    assert "env.DRY_RUN != 'true'" in step["if"]


def _apply_step() -> dict:
    return _step_by_id(_job("adopt"), "apply")


def test_apply_writes_the_home_with_the_written_at_classify_recorded():
    step = _apply_step()
    assert step["name"] == "Apply the adoption to the home"
    assert "env.DRY_RUN != 'true'" in step["if"]
    env = step["env"]
    assert env["EXPECT_WRITTEN_AT"] == "${{ needs.classify.outputs.written_at }}"
    assert env["BUREAU_MODEL_HOME_WRITE_TOKEN"] == WRITE_TOKEN
    run = step["run"]
    assert 'apply "$CANDIDATE" --snapshot "$RUNNER_TEMP/catalog.json"' in run
    assert '--expect-written-at "$EXPECT_WRITTEN_AT"' in run
    assert '--result "$RUNNER_TEMP/applied.json"' in run
    preview = [s for s in _steps(_job("adopt")) if "--check" in (s.get("run") or "")]
    assert len(preview) == 1
    assert '--expect-written-at "$EXPECT_WRITTEN_AT"' in preview[0]["run"]
    assert preview[0]["env"]["EXPECT_WRITTEN_AT"] == env["EXPECT_WRITTEN_AT"]


def test_the_adopt_job_mints_the_write_token_for_the_home():
    steps = _steps(_job("adopt"))
    mint = _step_by_id(_job("adopt"), "model_home_write")
    assert mint["uses"].split("@")[0] == "actions/create-github-app-token"
    assert mint["with"]["owner"] == "dreadnought-foundry"
    assert mint["with"]["repositories"] == "bureau-pipeline"
    # DRE-7230: no permission subset — v3.2.0 declares no variables input, so
    # the token carries the installation's own permissions, variables: write
    # among them. No continue-on-error: a refused write is red.
    assert not [k for k in mint["with"] if k.startswith("permission-")], mint["with"]
    assert "continue-on-error" not in mint
    assert "env.DRY_RUN != 'true'" in mint["if"]
    assert steps.index(mint) < steps.index(_apply_step())
    # The write token reaches the one step that writes, and no other.
    holders = [s.get("name") for s in _all_steps()
               if "BUREAU_MODEL_HOME_WRITE_TOKEN" in (s.get("env") or {})]
    assert holders == ["Apply the adoption to the home"]


def test_the_adopt_job_opens_no_pull_request():
    names = [s.get("name") for s in _steps(_job("adopt"))]
    for gone in PR_STEPS:
        assert gone not in names, gone
    assert "Apply the adoption to config/models.yaml" not in names
    runs = _run_steps(_job("adopt"))
    for needle in ("git checkout -B", "sync_model_config", "pytest", "git commit",
                   "git push", "gh pr create", "render pr-body"):
        assert needle not in runs, needle


def _home_doc(tmp_path: Path, written_at: str) -> Path:
    sys.path.insert(0, str(ROOT / "tests"))
    import model_fixture

    doc = model_fixture.fixture_home()
    doc["written_at"] = written_at
    path = tmp_path / "home.json"
    path.write_text(json.dumps(doc))
    return path


def test_the_apply_step_as_written_writes_nothing_on_a_home_changed_mid_trial(tmp_path):
    """The step's real `run:`, against a home a console save moved on: it
    ends green, says the one sentence in the summary and writes the result
    the record card reads — and with no write made, no network is touched."""
    home = _home_doc(tmp_path, "2026-10-12T09:30:00Z")
    proc, _, summary = _run_step(tmp_path, _apply_step(), {
        "CANDIDATE": "claude-opus-5-6",
        "EXPECT_WRITTEN_AT": "2026-10-11T00:00:00Z",
        "BUREAU_MODEL_HOME_FILE": str(home),
        "BUREAU_MODEL_HOME_WRITE_TOKEN": "",
    })
    assert proc.returncode == 0, proc.stdout + proc.stderr
    sentence = ("the home changed at 2026-10-12T09:30:00Z while the trial ran; "
                "nothing written; tomorrow's run sorts again")
    assert sentence in proc.stdout
    assert sentence in summary
    applied = json.loads((tmp_path / "applied.json").read_text())
    assert applied["outcome"] == "home-changed"


def test_every_step_that_runs_an_adoption_script_holds_the_read_token():
    """One rule for the file: a step that runs or imports model_adoption.py,
    model_adoption_actions.py or claude_code_pin.py holds
    BUREAU_MODEL_HOME_TOKEN from its job's mint, whatever it runs."""
    held = {}
    for job_name, job in _jobs().items():
        for step in _steps(job or {}):
            run = "\n".join(line for line in (step.get("run") or "").splitlines()
                            if not line.lstrip().startswith("#"))
            if HOME_SCRIPTS.search(run):
                env = {**(job.get("env") or {}), **(step.get("env") or {})}
                held.setdefault(job_name, []).append(step.get("name"))
                assert env.get("BUREAU_MODEL_HOME_TOKEN") == HOME_TOKEN, (
                    f"{job_name}: {step.get('name')}")
    assert set(held) == {"classify", "adopt", "pin-raise", "pin-trial-models",
                         "pin-trial-results", "pin-pr"}
    # The steps the card names, by what they run.
    for name in ("Classify every candidate", "Is an adoption already in flight",
                 "Does the pinned Claude Code run it at full strength",
                 "Does the stable channel carry the pinned Claude Code",
                 "Ask the CEO — one question card per candidate",
                 "Dry run — print the questions"):
        assert name in held["classify"], name
    for name in ("Apply the adoption to the home", "Open the record card",
                 "Dry run — preview the home write"):
        assert name in held["adopt"], name
    for name in ("Find the oldest release that runs it at full strength",
                 "Render the pin-raise pull request",
                 "Raise the pin on its branch and push it"):
        assert name in held["pin-raise"], name
    assert "Open the pin-raise pull request" in held["pin-pr"]
    assert "List the models to trial on the raised pin" in held["pin-trial-models"]
    assert "Write the trial list to the run's summary" in held["pin-trial-results"]


@pytest.mark.parametrize("job_name", ["classify", "adopt", "pin-raise", "pin-trial-models",
                                      "pin-trial-results", "pin-pr"])
def test_each_job_that_runs_one_mints_the_read_token_before_it(job_name):
    steps = _steps(_job(job_name))
    mint = _step_by_id(_job(job_name), "model_home")
    assert mint["name"] == "Mint the model-home read token"
    assert mint["uses"].split("@")[0] == "actions/create-github-app-token"
    assert mint["continue-on-error"] is True
    assert mint["with"]["owner"] == "dreadnought-foundry"
    assert mint["with"]["repositories"] == "bureau-pipeline"
    assert not [k for k in mint["with"] if k.startswith("permission-")], mint["with"]
    first = next(i for i, s in enumerate(steps) if HOME_SCRIPTS.search(s.get("run") or ""))
    assert steps.index(mint) < first


def test_the_model_home_scope_check_passes():
    proc = subprocess.run([sys.executable, str(ROOT / "scripts" / "check_model_home_scope.py")],
                          cwd=ROOT, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_the_action_pin_check_passes():
    proc = subprocess.run([sys.executable, str(ROOT / "scripts" / "check_action_pins.py")],
                          cwd=ROOT, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_nothing_pushes_to_main():
    text = _uncommented()
    assert "HEAD:main" not in text
    assert not re.search(r"git\s+push[^\n]*\bmain\b", text)
    for step in _steps_running("git push"):
        assert 'git push origin "HEAD:refs/heads/$BRANCH"' in step["run"]


def test_the_pr_is_made_with_the_app_token():
    for job_name in ("adopt", "pin-raise", "pin-pr"):
        steps = _steps(_job(job_name))
        app = steps[0]
        assert app.get("id") == "app", f"{job_name}: the App token is minted first"
        assert app["uses"].startswith("actions/create-github-app-token@")
        assert app["with"]["app-id"] == "${{ secrets.BUREAU_APP_ID }}"
        assert app["with"]["private-key"] == "${{ secrets.BUREAU_APP_PRIVATE_KEY }}"
        checkout = next(s for s in steps if str(s.get("uses", "")).startswith("actions/checkout@"))
        assert checkout["with"]["token"] == "${{ steps.app.outputs.token }}"
    for step in _steps_running("gh pr create"):
        assert step["env"]["GH_TOKEN"] == "${{ steps.app.outputs.token }}"


def test_an_open_pr_on_the_branch_is_not_duplicated():
    for step in _steps_running("gh pr create"):
        run = step["run"]
        assert 'gh pr list --repo "$GITHUB_REPOSITORY" --head "$BRANCH" --state open' in run
        assert run.index("gh pr list") < run.index("gh pr create")


# --------------------------------------------------------------------------- #
# 7. adopt — failed: ONE trial-failure card and nothing else                   #
# --------------------------------------------------------------------------- #

def test_a_failed_trial_raises_one_notice_and_does_nothing_else():
    job = _job("trial-failed")
    assert "needs.trial.outputs.outcome == 'failed'" in _job_if("trial-failed")
    runs = _run_steps(job)
    assert len(_notice_steps(job, "raise")) == 1
    assert "linear_ops.py create" not in runs
    assert "linear_ops" not in runs
    for other in ("open-record-card", "open-question-card", "git push",
                  "gh pr create", "model_adoption_actions.py apply",
                  "pipeline_notice.py resolve"):
        assert other not in runs, other


def _failure_body(tmp_path: Path, **env) -> str:
    step = next(s for s in _steps(_job("trial-failed"))
                if "trial-failed.md" in (s.get("run") or "")
                and "pipeline_notice" not in s["run"])
    proc, _, _ = _run_step(tmp_path, step, env)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return (tmp_path / "trial-failed.md").read_text()


def test_the_failure_card_names_the_run_and_the_death_class(tmp_path):
    body = _failure_body(
        tmp_path, CANDIDATE="new-sonnet-9",
        SUMMARY="new-sonnet-9: failed — api_death, 1 turns, 3s",
        TRIAL_RUN_URL="https://github.com/o/r/actions/runs/42", ON_RAISED_PIN="false")
    assert "https://github.com/o/r/actions/runs/42" in body
    assert "- Death class: api_death" in body
    assert "on the pinned Claude Code" in body
    assert "## Acceptance criteria" in body


def test_a_failed_trial_on_the_raised_pin_says_so(tmp_path):
    body = _failure_body(
        tmp_path, CANDIDATE="new-sonnet-9",
        SUMMARY="new-sonnet-9: degraded — ran at 200,000 of 1,000,000, 5 turns, 9s",
        TRIAL_RUN_URL="https://github.com/o/r/actions/runs/43", ON_RAISED_PIN="true")
    assert "raised Claude Code pin" in body


def test_a_pin_raise_whose_trial_did_not_pass_reaches_the_failure_card():
    """The candidate's own result, read out of the gathered list: a matrix
    job's outputs keep only one leg's values (DRE-9462)."""
    cond = _job_if("trial-failed")
    assert "!cancelled()" in cond
    assert "needs.pin-trial-results.outputs.candidate_outcome != 'passed'" in cond
    assert "needs.pin-trial-results.outputs.candidate_outcome != ''" in cond
    assert "pin-trial-results" in _job("trial-failed")["needs"]
    assert "needs.pin-trial.outputs" not in _text()


# --------------------------------------------------------------------------- #
# 7b. the trial's console alert — raised on a failure, resolved on a pass      #
# --------------------------------------------------------------------------- #
#
# DRE-7456: a failed trial raises `model_trial:<candidate>` at WARN instead of
# filing its card, and the card it filed before is the notice client's
# fallback, exactly. The two jobs that run on a passed trial resolve the same
# key for the candidate they acted on, with no all-clear copy — a WARN never
# leaves the console — so a candidate that failed and later passes leaves no
# alert standing.

NOTICE_JOBS = ("trial-failed", "adopt", "pin-pr")
READ_URL = "${{ vars.BUREAU_READ_URL }}"
# What every one of the three held before: no job-level block, so the
# workflow's own `permissions:`.
WORKFLOW_PERMISSIONS = {"contents": "read", "pull-requests": "read"}

# A fake `scripts/pipeline_notice.py` and `scripts/linear_ops.py`: each call is
# one JSON line in $FAKE_CALLS, with the body file's text read at call time.
FAKE_SCRIPT = r'''
import json, os, sys
argv = sys.argv[1:]
call = {"script": os.path.basename(__file__), "argv": argv}
if "--body-file" in argv:
    with open(argv[argv.index("--body-file") + 1], encoding="utf-8") as fh:
        call["body"] = fh.read()
with open(os.environ["FAKE_CALLS"], "a", encoding="utf-8") as fh:
    fh.write(json.dumps(call) + "\n")
'''


def _notice_steps(job: dict, verb: str) -> list[dict]:
    return [s for s in _steps(job)
            if f"pipeline_notice.py {verb}" in (s.get("run") or "")]


def _flag(argv: list, name: str) -> list:
    return [argv[i + 1] for i in range(len(argv) - 1) if argv[i] == name]


def _run_with_fake_client(tmp_path: Path, step: dict, env: dict) -> list[dict]:
    """Run a step's real `run:` block in a checkout whose notice client and
    Linear layer are fakes. Returns every call they recorded."""
    checkout = tmp_path / "checkout"
    (checkout / "scripts").mkdir(parents=True)
    for name in ("pipeline_notice.py", "linear_ops.py"):
        (checkout / "scripts" / name).write_text(FAKE_SCRIPT)
    calls = tmp_path / "calls.jsonl"
    calls.write_text("")
    script = tmp_path / "notice-step.sh"
    script.write_text("set -eo pipefail\n" + step["run"])
    full = {k: v for k, v in os.environ.items()
            if k not in ("GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY")}
    full.update({"RUNNER_TEMP": str(tmp_path),
                 "GITHUB_REPOSITORY": "dreadnought-foundry/bureau-pipeline",
                 "FAKE_CALLS": str(calls)})
    full.update(env)
    proc = subprocess.run(["bash", str(script)], cwd=checkout, env=full,
                          capture_output=True, text=True)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return [json.loads(line) for line in calls.read_text().splitlines()]


def test_the_failure_raises_model_trial_candidate_at_warn(tmp_path):
    (step,) = _notice_steps(_job("trial-failed"), "raise")
    (tmp_path / "trial-failed.md").write_text("the trial of new-sonnet-9 failed\n")
    calls = _run_with_fake_client(tmp_path, step, {"CANDIDATE": "new-sonnet-9"})
    assert [c["script"] for c in calls] == ["pipeline_notice.py"]
    argv = calls[0]["argv"]
    assert argv[0] == "raise"
    assert _flag(argv, "--notice") == ["model_trial:new-sonnet-9"]
    assert _flag(argv, "--severity") == ["WARN"]
    assert _flag(argv, "--title") == ["Model trial failed: new-sonnet-9"]
    # Today's body, as written by the step before it.
    assert calls[0]["body"] == "the trial of new-sonnet-9 failed\n"
    assert "--recovery-title" not in argv


def test_the_failure_runs_no_linear_ops_create():
    runs = _run_steps(_job("trial-failed"))
    assert "linear_ops.py create" not in runs
    assert "find-open" not in runs


def test_the_failure_fallback_is_exactly_todays_card(tmp_path):
    """Title `Model trial failed: <candidate>`, lane `Planning` (where
    `linear_ops.py create` filed it), labels `repo:<slug>` — derived from the
    run's own repository, as `--repo` was — and `agent:devops`."""
    (step,) = _notice_steps(_job("trial-failed"), "raise")
    (tmp_path / "trial-failed.md").write_text("body\n")
    (call,) = _run_with_fake_client(tmp_path, step, {"CANDIDATE": "new-sonnet-9"})
    argv = call["argv"]
    assert _flag(argv, "--fallback-title") == ["Model trial failed: new-sonnet-9"]
    assert _flag(argv, "--fallback-lane") == ["Planning"]
    assert _flag(argv, "--fallback-label") == ["repo:bureau-pipeline", "agent:devops"]
    assert 'basename "$GITHUB_REPOSITORY"' in step["run"]


def test_the_failure_raise_reads_the_candidate_and_the_body_it_wrote():
    (step,) = _notice_steps(_job("trial-failed"), "raise")
    assert step["env"]["CANDIDATE"] == CANDIDATE_EXPR
    names = [s.get("name") for s in _steps(_job("trial-failed"))]
    writer = next(s for s in _steps(_job("trial-failed"))
                  if "trial-failed.md" in (s.get("run") or "")
                  and "pipeline_notice" not in s["run"])
    assert names.index(writer["name"]) < names.index(step["name"])


@pytest.mark.parametrize("job_name", ["adopt", "pin-pr"])
def test_a_passed_trial_resolves_the_candidates_alert(tmp_path, job_name):
    (step,) = _notice_steps(_job(job_name), "resolve")
    assert step["env"]["CANDIDATE"] == CANDIDATE_EXPR, \
        "the candidate the job acted on — the one the trial ran"
    calls = _run_with_fake_client(tmp_path, step, {"CANDIDATE": "new-sonnet-9"})
    assert [c["argv"] for c in calls] == [
        ["resolve", "--notice", "model_trial:new-sonnet-9"]]


@pytest.mark.parametrize("job_name", ["adopt", "pin-pr"])
def test_the_resolve_carries_no_all_clear_copy(job_name):
    (step,) = _notice_steps(_job(job_name), "resolve")
    assert 'pipeline_notice.py resolve --notice "model_trial:$CANDIDATE"' in step["run"]
    assert "--recovery-title" not in step["run"]
    assert "--recovery-body-file" not in step["run"]


@pytest.mark.parametrize("job_name", ["adopt", "pin-pr"])
def test_the_resolve_waits_for_the_trial_record_and_nothing_else(job_name):
    """It runs as soon as the job has recorded the passed trial, so a home
    write or a pull request that fails later does not leave the alert of a
    trial that passed standing."""
    steps = _steps(_job(job_name))
    names = [s.get("name") for s in steps]
    (step,) = _notice_steps(_job(job_name), "resolve")
    record = next(s for s in steps if '"trial.json"' in (s.get("run") or "")
                  or '"trials.json"' in (s.get("run") or ""))
    assert names.index(record["name"]) < names.index(step["name"])
    for later in ("model_adoption_actions.py apply", "gh pr create"):
        for s in steps:
            if later in (s.get("run") or ""):
                assert names.index(step["name"]) < names.index(s["name"]), later


@pytest.mark.parametrize("job_name", NOTICE_JOBS)
def test_every_notice_job_grants_id_token_write_and_keeps_what_it_held(job_name):
    assert _job(job_name).get("permissions") == {**WORKFLOW_PERMISSIONS,
                                                 "id-token": "write"}


def test_the_workflow_permissions_are_what_the_jobs_held_before():
    assert _doc()["permissions"] == WORKFLOW_PERMISSIONS


def test_exactly_the_three_jobs_raise_or_resolve():
    raising = {name for name, job in _jobs().items()
               if _notice_steps(job or {}, "raise") or _notice_steps(job or {}, "resolve")}
    assert raising == set(NOTICE_JOBS)


def test_every_raising_or_resolving_step_reads_the_console_url():
    steps = _steps_running("pipeline_notice.py")
    assert len(steps) == 3
    for step in steps:
        assert (step.get("env") or {}).get("BUREAU_READ_URL") == READ_URL, step.get("name")


def test_the_notice_writers_report_reads_the_trial_as_repointed():
    out = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "notice_writers.py"), "report"],
        cwd=ROOT, capture_output=True, text=True, check=True).stdout
    assert "notice-writers: model-trial repointed" in out.splitlines()


# --------------------------------------------------------------------------- #
# 8. degraded / unsupported — DRE-5121's pin-raise PR, one in flight           #
# --------------------------------------------------------------------------- #

def test_the_pin_raise_finds_applies_and_dedupes_on_the_modules_own_prefix():
    runs = _run_steps(_job("pin-raise"))
    assert 'claude_code_pin.py latest-supporting "$CANDIDATE"' in runs
    assert 'claude_code_pin.py apply --pin "$RUNNER_TEMP/pin.json"' in runs
    assert "from claude_code_pin import PR_TITLE_PREFIX" in runs
    assert claude_code_pin.PR_TITLE_PREFIX not in runs, "read the prefix, never restate it"
    assert runs.index("PR_TITLE_PREFIX") < runs.index("latest-supporting")


def test_the_pin_raise_branch_is_an_agent_branch_named_for_its_target():
    runs = _run_steps(_job("pin-raise"))
    assert "agent/claude-code-pin-{pin['to']['claude_code']}" in runs


def test_the_pin_raise_pr_needs_a_passed_trial_on_the_raised_pin():
    assert "needs.pin-trial-results.outputs.candidate_outcome == 'passed'" in _job_if("pin-pr")
    runs = _run_steps(_job("pin-pr"))
    assert ('claude_code_pin.py render pr-body --pin "$RUNNER_TEMP/pin.json" \\\n'
            '            --trials "$RUNNER_TEMP/trials.json"') in _text()
    assert ('--title "$(python3 scripts/claude_code_pin.py render pr-title '
            '--pin "$RUNNER_TEMP/pin.json")"') in runs


def _pin_inflight(tmp_path: Path, prs: list[dict]):
    return _run_step(tmp_path, _step_by_id(_job("pin-raise"), "inflight"), prs=prs)


def test_one_pin_raise_in_flight_at_a_time(tmp_path):
    title = f"{claude_code_pin.PR_TITLE_PREFIX} to 9.9.9 (claude-code-action v9.9.9)"
    proc, out, _ = _pin_inflight(tmp_path, [{"title": title, "headRefName": "x"}])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert out["in_flight"] == "true"
    proc, out, _ = _pin_inflight(tmp_path, [{"title": "Adopt x", "headRefName": "y"}])
    assert out["in_flight"] == "false"


# --------------------------------------------------------------------------- #
# 9. Hygiene the fleet already enforces elsewhere                              #
# --------------------------------------------------------------------------- #

def test_no_literal_model_id_follows_model_anywhere():
    assert not re.search(r"--model\s+claude-", _text())


def test_no_expression_inside_a_run_block():
    """DRE-3484: a `run:` with an interpolation compiles to one `format()`
    with a 21,000-character ceiling. Values arrive through `env:`."""
    for step in _all_steps():
        assert "${{" not in (step.get("run") or ""), step.get("name")


def test_the_medic_watches_the_workflow():
    watched = _on(yaml.safe_load(MEDIC_STUB.read_text()))["workflow_run"]["workflows"]
    assert NAME in watched


def test_the_watcher_check_passes():
    proc = subprocess.run([sys.executable, str(ROOT / "scripts" / "check_workflow_watchers.py")],
                          cwd=ROOT, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert watchers  # the checker the medic list is read against


@pytest.mark.parametrize("job", ["classify", "adopt", "pin-raise", "pin-trial-models",
                                 "pin-trial-results", "pin-pr"])
def test_python_tooling_is_installed_through_the_shared_cached_action(job):
    names = [s.get("name") for s in _steps(_job(job))
             if s.get("uses") == "./.github/actions/setup-python-cached"]
    assert names and all(names), f"{job}: a named setup-python-cached step"


def test_a_written_at_that_is_not_one_plain_line_never_reaches_the_output(tmp_path):
    proc, out, _ = _pick(tmp_path, [], dict(HOME_READ, written_at="x\nroute=pin"))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert out["written_at"] == "unusable"
    assert "route" not in out


# --------------------------------------------------------------------------- #
# 10. A pin raise trials the candidate and every ladder's top rung (DRE-9462) #
# --------------------------------------------------------------------------- #
#
# PR #1532 (the pin to 2.1.321) promised a trial "against the top rung of every
# ladder", and only the candidate was trialled: the one `pin-trial` call passed
# the candidate as its model. `pin-trial` is now a matrix over the list
# `claude_code_pin.py trial-models` prints, each leg hands its result back as
# an artifact, `pin-trial-results` gathers them into one list, and the pull
# request lists every trial. `pin_trial_ref` runs those trials alone, on a ref
# an operator names, and writes nothing.

FABLE_52 = "claude-fable-5-2"
# The top rungs the gather and pull request tests hand in: their own input.
TOP_A, TOP_B = "claude-rung-a-1", "claude-rung-b-1"
RUN = "https://github.com/dreadnought-foundry/bureau-pipeline/actions/runs/46599164815"
PIN_TRIAL_GUARD = "!inputs.pin_trial_ref"
# Every job that may write a card, a notice, a branch, a pull request or the
# home — and `classify`, which files the CEO's question cards.
WRITING_JOBS = ("classify", "trial", "trial-failed", "adopt", "pin-raise", "pin-pr")


def _fixture_home(tmp_path: Path) -> tuple[Path, list[str]]:
    sys.path.insert(0, str(ROOT / "tests"))
    import model_fixture

    doc = model_fixture.fixture_home()
    path = tmp_path / "home.json"
    path.write_text(json.dumps(doc))
    return path, [group["models"][0] for group in doc["groups"].values()]


def _list_models(tmp_path: Path, **env):
    step = _step_by_id(_job("pin-trial-models"), "models")
    return _run_step(tmp_path, step, env)


def test_the_list_step_prints_the_candidate_and_every_top_rung(tmp_path):
    home, tops = _fixture_home(tmp_path)
    proc, out, summary = _list_models(tmp_path, CANDIDATE=FABLE_52,
                                      BUREAU_MODEL_HOME_FILE=str(home))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert json.loads(out["models"]) == [FABLE_52, *tops]
    assert len(tops) == 3
    for model in [FABLE_52, *tops]:
        assert model in summary


def test_the_list_step_with_no_candidate_lists_the_top_rungs(tmp_path):
    home, tops = _fixture_home(tmp_path)
    proc, out, _ = _list_models(tmp_path, CANDIDATE="", BUREAU_MODEL_HOME_FILE=str(home))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert json.loads(out["models"]) == tops


def test_an_unreadable_home_turns_the_list_step_red_with_no_list(tmp_path):
    proc, out, _ = _list_models(tmp_path, CANDIDATE=FABLE_52,
                                BUREAU_MODEL_HOME_FILE=str(tmp_path / "missing.json"))
    assert proc.returncode != 0
    assert "models" not in out
    assert "does not exist" in proc.stderr


def test_the_list_names_no_model_id_in_the_workflow():
    step = _step_by_id(_job("pin-trial-models"), "models")
    assert "claude_code_pin.py trial-models" in step["run"]
    assert not re.search(r"claude-[a-z]+-\d", _uncommented())
    assert _job("pin-trial-models")["outputs"]["models"] == "${{ steps.models.outputs.models }}"


def _gather(tmp_path: Path, results: dict, models: list[str], candidate: str,
            trials_result: str = "success"):
    results_dir = tmp_path / "pin-trials"
    results_dir.mkdir()
    for model, result in results.items():
        (results_dir / f"pin-trial-{model}.json").write_text(json.dumps(result))
    step = _step_by_id(_job("pin-trial-results"), "gather")
    return _run_step(tmp_path, step, {"MODELS": json.dumps(models), "CANDIDATE": candidate,
                                      "RUN_URL": RUN, "TRIALS_RESULT": trials_result})


def _result(model: str, outcome: str, job: str) -> dict:
    return {"model": model, "outcome": outcome, "run_url": RUN,
            "job_url": f"{RUN}/job/{job}",
            "summary": f"{model}: {outcome} — completed, 3 turns, 7s"}


def test_the_results_are_gathered_into_one_list_in_the_models_order(tmp_path):
    models = [FABLE_52, TOP_A, TOP_B]
    results = {FABLE_52: _result(FABLE_52, "passed", "1"),
               TOP_A: _result(TOP_A, "passed", "2"),
               TOP_B: _result(TOP_B, "failed", "3")}
    proc, out, _ = _gather(tmp_path, dict(reversed(results.items())), models, FABLE_52)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    gathered = json.loads((tmp_path / "trials.json").read_text())
    assert gathered == [results[m] for m in models]
    assert json.loads(out["trials"]) == gathered
    assert out["candidate_outcome"] == "passed"
    assert out["candidate_job_url"] == f"{RUN}/job/1"
    assert out["candidate_summary"] == results[FABLE_52]["summary"]


def test_the_candidates_failure_is_read_from_the_list(tmp_path):
    models = [FABLE_52, TOP_A]
    results = {FABLE_52: _result(FABLE_52, "degraded", "1"),
               TOP_A: _result(TOP_A, "passed", "2")}
    proc, out, _ = _gather(tmp_path, results, models, FABLE_52)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert out["candidate_outcome"] == "degraded"


def test_a_leg_that_uploaded_nothing_is_listed_as_missing_never_passed(tmp_path):
    models = [FABLE_52, TOP_A]
    proc, out, _ = _gather(tmp_path, {FABLE_52: _result(FABLE_52, "passed", "1")},
                           models, FABLE_52, trials_result="failure")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    gathered = json.loads((tmp_path / "trials.json").read_text())
    assert gathered[1]["model"] == TOP_A
    assert gathered[1]["outcome"] == "missing"
    assert gathered[1]["job_url"] == RUN


def test_every_leg_dead_before_its_upload_still_gathers_the_missing_rows(tmp_path):
    """The case the fetch step's `continue-on-error` is for: no artifact at
    all because every leg failed. The legs' own failure leaves the run red."""
    models = [FABLE_52, TOP_A]
    proc, out, _ = _gather(tmp_path, {}, models, FABLE_52, trials_result="failure")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    gathered = json.loads((tmp_path / "trials.json").read_text())
    assert [t["outcome"] for t in gathered] == ["missing", "missing"]
    assert out["candidate_outcome"] == ""


def test_a_result_missing_after_every_leg_succeeded_turns_the_gather_red(tmp_path):
    """Every leg succeeded, so every leg uploaded: a missing row then means the
    fetch failed, which `continue-on-error` would otherwise end green with no
    pull request and no alert. Nothing is decided, and the run is red."""
    models = [FABLE_52, TOP_A]
    proc, out, _ = _gather(tmp_path, {FABLE_52: _result(FABLE_52, "passed", "1")},
                           models, FABLE_52, trials_result="success")
    assert proc.returncode != 0
    assert "candidate_outcome" not in out
    assert "could not be fetched" in proc.stdout + proc.stderr


def test_the_gather_step_reads_whether_every_leg_succeeded():
    gather = _step_by_id(_job("pin-trial-results"), "gather")
    assert gather["env"]["TRIALS_RESULT"] == "${{ needs.pin-trial.result }}"
    assert "pin-trial" in _job("pin-trial-results")["needs"]


def test_a_hand_started_run_has_no_candidate_outcome(tmp_path):
    models = [TOP_A, TOP_B]
    results = {m: _result(m, "passed", str(i)) for i, m in enumerate(models)}
    proc, out, _ = _gather(tmp_path, results, models, "")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert out["candidate_outcome"] == ""


def test_the_gather_job_downloads_every_legs_artifact_into_one_directory():
    job = _job("pin-trial-results")
    downloads = [s for s in _steps(job)
                 if str(s.get("uses", "")).startswith("actions/download-artifact@")]
    assert len(downloads) == 1
    assert downloads[0]["with"]["pattern"] == "pin-trial-*"
    assert downloads[0]["with"]["merge-multiple"] is True
    assert downloads[0]["with"]["path"] == "${{ runner.temp }}/pin-trials"
    # No artifact at all is every leg's `missing` row, not a red step with no
    # list; a fetch that failed after the legs succeeded is the gather's red.
    assert downloads[0]["continue-on-error"] is True
    assert "needs.pin-trial-models.result == 'success'" in _job_if("pin-trial-results")
    assert "!cancelled()" in _job_if("pin-trial-results")


def test_the_gather_job_writes_the_trial_list_to_the_step_summary_and_nothing_else():
    runs = _run_steps(_job("pin-trial-results"))
    assert ('python3 scripts/claude_code_pin.py render trials --trials '
            '"$RUNNER_TEMP/trials.json" >> "$GITHUB_STEP_SUMMARY"') in runs
    for write in CARD_WRITES + GITHUB_WRITES + ("linear_ops", "apply", "git "):
        assert write not in runs, write


def _fake_gh_recording(tmp_path: Path) -> Path:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    gh = bin_dir / "gh"
    gh.write_text('#!/usr/bin/env bash\nprintf "%s\\n" "$@" >> "$FAKE_GH_ARGS"\n'
                  'printf -- "--\\n" >> "$FAKE_GH_ARGS"\n')
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    return bin_dir


def _open_pin_pr(tmp_path: Path, trials: list[dict]):
    pin = {"model": FABLE_52, "answer": "found", "why": "",
           "from": {"claude_code": "2.1.320", "action": "v1.0.270", "sha": "a" * 40},
           "to": {"claude_code": "2.1.321", "action": "v1.0.271", "sha": "b" * 40}}
    (tmp_path / "pin.json").write_text(json.dumps(pin))
    (tmp_path / "trials.json").write_text(json.dumps(trials))
    args = tmp_path / "gh-args.txt"
    args.write_text("")
    bin_dir = _fake_gh_recording(tmp_path)
    step = next(s for s in _steps(_job("pin-pr")) if "gh pr create" in (s.get("run") or ""))
    proc, _, _ = _run_step(tmp_path, step, {
        "BRANCH": "agent/claude-code-pin-2.1.321", "FAKE_GH_ARGS": str(args),
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"})
    assert proc.returncode == 0, proc.stdout + proc.stderr
    calls = [c.strip("\n").splitlines() for c in args.read_text().split("--\n") if c.strip()]
    (create,) = [c for c in calls if c[:2] == ["pr", "create"]]
    return create, (tmp_path / "pin-pr-body.md").read_text()


def test_a_failed_top_rung_opens_the_pull_request_as_a_draft_naming_it(tmp_path):
    trials = [_result(FABLE_52, "passed", "1"),
              _result(TOP_A, "passed", "2"),
              _result(TOP_B, "failed", "3")]
    create, body = _open_pin_pr(tmp_path, trials)
    assert "--draft" in create
    above = body[:body.index("| Model |")]
    assert f"`{TOP_B}`" in above and f"{RUN}/job/3" in above
    for trial in trials:
        assert trial["job_url"] in body


def test_every_trial_passed_opens_the_pull_request_ready(tmp_path):
    trials = [_result(FABLE_52, "passed", "1"),
              _result(TOP_A, "passed", "2"),
              _result(TOP_B, "passed", "3")]
    create, body = _open_pin_pr(tmp_path, trials)
    assert "--draft" not in create
    for trial in trials:
        assert trial["job_url"] in body


def test_the_pin_pr_records_the_gathered_list():
    step = next(s for s in _steps(_job("pin-pr")) if '"trials.json"' in (s.get("run") or ""))
    assert step["env"]["TRIALS"] == "${{ needs.pin-trial-results.outputs.trials }}"
    assert "pin-trial-results" in _job("pin-pr")["needs"]


def test_the_failure_card_reads_the_candidates_gathered_result():
    step = next(s for s in _steps(_job("trial-failed"))
                if "trial-failed.md" in (s.get("run") or "")
                and "pipeline_notice" not in s["run"])
    env = step["env"]
    assert "needs.pin-trial-results.outputs.candidate_summary" in env["SUMMARY"]
    assert "needs.pin-trial-results.outputs.candidate_job_url" in env["TRIAL_RUN_URL"]
    assert "needs.pin-trial-results.outputs.candidate_outcome" in env["ON_RAISED_PIN"]


# --- the hand-started path ------------------------------------------------- #

def test_it_is_dispatchable_with_a_pin_trial_ref_defaulting_empty():
    inputs = (_on(_doc()).get("workflow_dispatch") or {}).get("inputs") or {}
    spec = inputs.get("pin_trial_ref")
    assert spec, "workflow_dispatch must take a `pin_trial_ref` input"
    assert spec.get("type") == "string"
    assert spec.get("default") == ""
    assert spec.get("required") in (None, False)


@pytest.mark.parametrize("job_name", WRITING_JOBS)
def test_a_pin_trial_ref_run_skips_every_job_that_writes(job_name):
    assert PIN_TRIAL_GUARD in _job_if(job_name), (
        f"{job_name} must be skipped when pin_trial_ref is set")


def test_every_job_with_a_write_step_carries_the_pin_trial_guard():
    """Derived from the steps, so a writing job added later without the
    guard fails here rather than writing on a hand-started trial run."""
    writes = CARD_WRITES + GITHUB_WRITES + ("open-question-card", "linear_ops",
                                            "model_adoption_actions.py apply")
    writers = {name for name, job in _jobs().items()
               if any(w in _run_steps(job or {}) for w in writes)}
    assert writers, "not vacuous"
    for name in writers:
        assert PIN_TRIAL_GUARD in _job_if(name), name
    assert set(WRITING_JOBS) >= writers


def test_a_pin_trial_ref_run_trials_on_that_ref_with_no_candidate():
    assert "inputs.pin_trial_ref" in _job("pin-trial")["with"]["pipeline_ref"]
    assert _job("pin-trial")["with"]["pipeline_ref"].startswith("${{ inputs.pin_trial_ref ||")
    models_if = _job_if("pin-trial-models")
    assert "inputs.pin_trial_ref" in models_if
    assert "!cancelled()" in models_if, "it runs when classify and pin-raise were skipped"
    step = _step_by_id(_job("pin-trial-models"), "models")
    assert step["env"]["CANDIDATE"] == (
        "${{ !inputs.pin_trial_ref && needs.classify.outputs.candidate || '' }}")
    gather = _step_by_id(_job("pin-trial-results"), "gather")
    assert gather["env"]["CANDIDATE"] == step["env"]["CANDIDATE"]


def test_the_trial_jobs_and_the_gather_job_write_nothing():
    for name in ("pin-trial-models", "pin-trial-results"):
        job = _job(name)
        runs = _run_steps(job)
        for write in CARD_WRITES + GITHUB_WRITES + ("linear_ops", "git push"):
            assert write not in runs, (name, write)
        assert "BUREAU_MODEL_HOME_WRITE_TOKEN" not in json.dumps(job)
        assert "steps.app.outputs.token" not in json.dumps(job)
