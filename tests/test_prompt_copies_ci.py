"""CI fails when a second copy of a fleet prompt appears (DRE-9631).

DRE-9628 built `scripts/prompt_copies.py check`; DRE-9629 and DRE-9630 brought
`main` to zero copies by holding each repeated prompt once, as a YAML anchor
and its aliases. This pins the step in `tests.yml` that keeps it at zero: a
pull request that pastes a prompt a second time goes red instead of drifting.

The step sits in the same job as `python3 scripts/check_workflow_prompts.py`
(the other check that reads the prompts inside the workflow files), runs the
check with no `--workflow` filter so every workflow is read, and has neither
`continue-on-error` nor an `if:` that could skip it on a pull request. That
job runs on every pull request and on the nightly schedule.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
TESTS_YML = ROOT / ".github" / "workflows" / "tests.yml"
WORKFLOWS = ROOT / ".github" / "workflows"
SCRIPT = ROOT / "scripts" / "prompt_copies.py"

sys.path.insert(0, str(ROOT / "scripts"))
import prompt_copies as pc  # noqa: E402

STEP = "Fleet prompts are held once"
COMMAND = "python3 scripts/prompt_copies.py check"
NEIGHBOUR = "python3 scripts/check_workflow_prompts.py"

_ALIAS_LINE = re.compile(r"^(?P<indent>[ \t]+)prompt: \*(?P<anchor>[A-Za-z0-9_-]+)[ \t]*$",
                         re.M)


def _doc() -> dict:
    return yaml.safe_load(TESTS_YML.read_text(encoding="utf-8"))


def _jobs_running(command: str) -> list[str]:
    return [name for name, job in _doc()["jobs"].items()
            if any(command in (s.get("run") or "") for s in job.get("steps", []))]


def _step() -> tuple[str, dict]:
    found = [(name, s) for name, job in _doc()["jobs"].items()
             for s in job.get("steps", []) if s.get("name") == STEP]
    assert len(found) == 1, f"tests.yml has {len(found)} steps named {STEP!r}"
    return found[0]


def test_the_step_is_named_and_runs_the_check_with_no_filter():
    _, step = _step()
    assert step["run"].strip() == COMMAND
    assert "--workflow" not in step["run"]
    assert "--root" not in step["run"]


def test_the_step_sits_in_the_job_that_checks_the_workflow_prompts():
    job, _ = _step()
    assert _jobs_running(NEIGHBOUR) == [job]
    # It is the only place the check runs, so the name is the one to look for.
    assert _jobs_running("scripts/prompt_copies.py") == [job]


def test_the_step_cannot_be_skipped_or_go_green_on_a_failure():
    job_name, step = _step()
    assert "if" not in step, "a pull request must always run the check"
    assert not step.get("continue-on-error"), "a copy must turn the run red"
    assert "|| true" not in step["run"]
    job = _doc()["jobs"][job_name]
    # The job runs on a pull request and on the nightly: no condition, or one
    # that keeps it running whatever came before it.
    assert job.get("if") in (None, "always()"), job.get("if")
    assert not job.get("continue-on-error")


def test_the_workflow_runs_on_every_pull_request_and_nightly():
    on = _doc()[True]  # PyYAML reads the bare key `on` as the boolean True
    assert "pull_request" in on
    assert on["pull_request"] in (None, {}) or not set(on["pull_request"]) & {
        "paths", "paths-ignore", "branches", "branches-ignore"}
    assert on.get("schedule"), "the nightly full run must run the check too"


def _paste_one_prompt_twice(workflows: Path) -> tuple[str, str]:
    """Replace the first alias in the copied workflows with its prompt's text
    written out in full, and return (workflow, step) of the pasted copy."""
    for path in sorted(workflows.glob("*.yml")):
        text = path.read_text(encoding="utf-8")
        match = _ALIAS_LINE.search(text)
        if match is None:
            continue
        aliases = [s for s in pc.prompt_steps([path]) if s.form == "alias"]
        assert aliases, f"{path.name} has an alias line but no alias step"
        first = aliases[0]
        pasted = (f"{match['indent']}prompt: "
                  f"{json.dumps(first.text, ensure_ascii=False)}")
        path.write_text(text[:match.start()] + pasted + text[match.end():],
                        encoding="utf-8")
        return path.name, first.step
    raise AssertionError("no workflow holds a prompt alias to paste over")


def test_a_prompt_pasted_a_second_time_fails_the_check(tmp_path):
    shutil.copytree(WORKFLOWS, tmp_path / ".github" / "workflows")
    workflow, step = _paste_one_prompt_twice(tmp_path / ".github" / "workflows")

    done = subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(tmp_path), "check"],
        capture_output=True, text=True, timeout=120,
    )

    assert done.returncode == 1, done.stdout + done.stderr
    lines = [ln for ln in done.stdout.splitlines() if ln.startswith("prompt-copy:")]
    assert len(lines) == 1, done.stdout
    assert lines[0].startswith(f"prompt-copy: {workflow} | {step} | repeats "), lines


def test_the_unchanged_tree_passes_the_same_check(tmp_path):
    shutil.copytree(WORKFLOWS, tmp_path / ".github" / "workflows")
    done = subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(tmp_path), "check"],
        capture_output=True, text=True, timeout=120,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stdout.strip().splitlines()[-1].startswith("prompt-copies: 0 copies across ")
