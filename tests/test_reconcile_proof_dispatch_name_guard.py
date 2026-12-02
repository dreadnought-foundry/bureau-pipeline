"""The reconcile sweep's proof dispatch reads the name guard's switch (DRE-9603).

The `Dispatch proof runs` step now opens a finished run's record left on its
branch (`proof_record_pr.open_left`) with the record's body, composed by
`proof_pr_body.guarded`, which sends it through the name guard (DRE-8168) only
when `name_redact.live()` reads `NAME_GUARD_LIVE` as `true`. That variable
comes from the step's environment: without it, on a repository where the
guard is live, the dispatcher would write the body unredacted and log
`name-guard: dry`. The proof run's `Refresh the record pull request's body`
step passes it the same way.

Run: cd bureau-pipeline && python3 -m pytest tests/test_reconcile_proof_dispatch_name_guard.py -v
"""

from __future__ import annotations

import json
import subprocess  # nosec B404 — fixed argv, our own script
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
RECONCILE = ROOT / ".github" / "workflows" / "reconcile.yml"
PROOF_TASK = ROOT / ".github" / "workflows" / "proof-task.yml"
SWITCHES_MD = ROOT / "docs" / "switches.md"
SWITCHES_JSON = ROOT / "config" / "switches.json"
PIPELINE_ACTS = ROOT / "docs" / "pipeline-acts.md"
EXPECTED = "${{ vars.NAME_GUARD_LIVE }}"


def _step(path: Path, name: str) -> dict:
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    found = [step for job in doc["jobs"].values() for step in job.get("steps", [])
             if step.get("name") == name]
    assert len(found) == 1, (path.name, name, len(found))
    return found[0]


def test_the_dispatch_step_carries_the_name_guard_switch():
    env = _step(RECONCILE, "Dispatch proof runs")["env"]
    assert env["NAME_GUARD_LIVE"] == EXPECTED
    # Beside the dispatcher's own switch, which it does not replace.
    assert env["PROOF_DISPATCH_LIVE"] == "${{ vars.PROOF_DISPATCH_LIVE }}"


def test_it_is_the_switch_the_proof_runs_body_refresh_reads():
    env = _step(PROOF_TASK, "Refresh the record pull request's body")["env"]
    assert env["NAME_GUARD_LIVE"] == EXPECTED


def test_the_line_says_why_it_is_there():
    text = RECONCILE.read_text(encoding="utf-8")
    at = text.index(f"          NAME_GUARD_LIVE: {EXPECTED}\n",
                    text.index("- name: Dispatch proof runs"))
    comment = text[:at].rstrip("\n").rsplit("\n", 1)[1]
    assert comment.strip().startswith("#") and "DRE-8168" in comment, comment


def test_the_switch_catalog_check_passes():
    done = subprocess.run([sys.executable, str(ROOT / "scripts" / "switch_reason.py"),  # nosec B603
                           "check"], capture_output=True, text=True, cwd=ROOT, timeout=120)
    assert done.returncode == 0, done.stdout + done.stderr


def test_the_switch_catalog_names_the_dispatch_step_as_a_reader():
    """`switch_reason.py check` matches a read to its row by name only, so
    the row's prose is what says the dispatch step reads it (the critic's
    finding 3 on #1593)."""
    (row,) = [line for line in SWITCHES_MD.read_text(encoding="utf-8").splitlines()
              if line.startswith("| `NAME_GUARD_LIVE` |")]
    assert "`reconcile.yml`'s `Dispatch proof runs`" in row and "DRE-9603" in row, row
    (entry,) = [e for e in json.loads(SWITCHES_JSON.read_text(encoding="utf-8"))["switches"]
                if e["name"] == "NAME_GUARD_LIVE"]
    assert "Dispatch proof runs" in entry["means"], entry["means"]


def test_the_pipeline_acts_say_the_dispatch_opens_a_finished_runs_record():
    text = PIPELINE_ACTS.read_text(encoding="utf-8")
    start = text.index("**A waiting record with no pull request is read on its branch**")
    section = text[start:text.index("**…and re-armed there**", start)]
    assert "DRE-9603" in section and "`BRANCH_OPENED`" in section, section
    assert "`_dead_on_branch`" in section and "`rerunning`" in section, section
