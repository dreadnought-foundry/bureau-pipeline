"""The helpers both halves of the Green Light row tests share (DRE-10743).

`tests/test_green_light_rows.py` and `tests/test_green_light_row_gates.py` were
one file until DRE-10743 split it so the unit-test parts could place its two
halves apart. The constants, the throwaway-repository helpers, the caller stub
and the `declared_callers` fixture they both use live here, imported by name
the way `tests/alarm_repair_fakes.py` is. The name matches neither
`test_*.py` nor `*_test.py`, so pytest does not collect it.

Importing this module sets the environment `reconcile` reads at import and
puts `scripts/` on the path, so a test file imports it before any script
module.
"""
from __future__ import annotations

import copy
import os
import shutil
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
# `reconcile` reads these at import, and `ready_lane_writers` imports it to read
# its published `destinations()`.
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")
os.environ.setdefault("REPO_SLUG", "bureau-pipeline")
os.environ.setdefault("GH_TOKEN", "x")

import green_light_rows as grl  # noqa: E402
import lane_callers  # noqa: E402
import lane_contract  # noqa: E402
import step_shell  # noqa: E402

#: The six `reconcile.py` sites whose destination `writes()` could not read at
#: 9edf221, before DRE-5286 published `reconcile.destinations()`. Named so a
#: regression says which came back.
UNREAD_AT_9EDF221 = (
    "scripts/reconcile.py:1534 (a retiring lane's replaced_by)",
    "scripts/reconcile.py:6151 (REVIEW_LANE)",
    "scripts/reconcile.py:6599 (REVIEW_LANE)",
    "scripts/reconcile.py:7934 (_fleet_outage_state's lane)",
    "scripts/reconcile.py:8740 (the move handed to limit_recovery.recover)",
    "scripts/reconcile.py:9480 (REVIEW_LANE)",
)

PASSED_STEP = "Epic → Green Light — both critics passed"
PASSED_IF = (
    "if: steps.route.outputs.mode == 'review' && steps.post1.outputs.result == 'PASS' "
    "&& steps.post1.outputs.pre_passed == 'true'"
)


# --------------------------------------------------------------------------- #
# helpers                                                                      #
# --------------------------------------------------------------------------- #


def _contract() -> dict:
    """A private copy of the lane contract: `load()` is cached and shared."""
    return copy.deepcopy(lane_contract.load())


def _entrance(contract: dict) -> dict:
    for lane in contract["lanes"]:
        if lane.get("name") == grl.lane_name(contract):
            return lane["clauses"]["entrance"]
    raise AssertionError("no Green Light lane in the contract")


def _copy_repo(tmp_path: Path) -> Path:
    """A throwaway copy of what the check reads: scripts, workflows, config."""
    root = tmp_path / "repo"
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
    for part in ("scripts", ".github", "config"):
        shutil.copytree(ROOT / part, root / part, ignore=ignore)
    return root


def _edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text, f"{old!r} not in {path}"
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def _workflow(root: Path, name: str, steps: str) -> None:
    (root / ".github" / "workflows" / name).write_text(
        "name: throwaway\n"
        "on: workflow_dispatch\n"
        "jobs:\n"
        "  go:\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n" + steps,
        encoding="utf-8",
    )


#: The comment that opens the step after the passed-plan step in plan.yml: a
#: step inserted before it sits straight after a declared arrival.
AFTER_PASSED_STEP = "      # PASS, but the first critic has not passed the plan: its last record is"

#: A shell line a sneaked-in step carries, so the test can find its step.
SNEAK = "echo ZZ-SNEAK"


def _sneak(opening: str) -> str:
    """An ungated step that writes Green Light, opening with `opening`."""
    return (
        f"      {opening}\n"
        "        run: |\n"
        f"          {SNEAK}\n"
        "          python3 .bureau-pipeline/scripts/linear_ops.py state \"$EPIC\" "
        "\"Green Light\"\n\n"
    )


def _job_index_of_sneak(root: Path, name: str) -> str:
    """`<job>[<index>]` of the step carrying SNEAK, read off the parsed workflow."""
    path = root / ".github" / "workflows" / name
    doc = yaml.safe_load(step_shell.workflow_source(path.resolve(), root))
    for job, body in doc["jobs"].items():
        for index, step in enumerate(body.get("steps") or []):
            if SNEAK in str(step.get("run") or ""):
                return f"{job}[{index}]"
    raise AssertionError(f"no step carries {SNEAK} in {name}")


def _named(problems, *needles) -> list:
    return [p for p in problems if all(n in p for n in needles)]


def _full(unit: str) -> str:
    """A contract caller unit (`plan.yml#Step`) in `callers_of`'s grammar."""
    file, _, rest = unit.partition("#")
    folder = ".github/workflows" if file.endswith(".yml") else "scripts"
    return f"{folder}/{file}#{rest}"


def _declared(contract: dict) -> dict:
    """(module path, function) → the callers its arrival record declares."""
    out = {}
    for record in _entrance(contract)["arrivals"]:
        file, _, function = record["where"].partition("#")
        if file.endswith(".py"):
            out[(f"scripts/{file}", function)] = list(record.get("callers") or [])
    return out


def _stub_callers(monkeypatch, contract, *, extra=None, missing=None, unread=None):
    """Replace `lane_callers.callers_of` with an answer built off the declared
    callers, plus `extra`, less `missing`, with `unread` — each keyed by
    (module path, function)."""
    declared = _declared(contract)
    asked = []

    def fake(module_path, function, root="."):
        key = (module_path, function)
        asked.append(key)
        units = [_full(u) for u in declared.get(key, [])]
        units += list((extra or {}).get(key, []))
        units = [u for u in units if u not in set((missing or {}).get(key, []))]
        return lane_callers.CallerReport(
            callers=frozenset(units),
            unread=frozenset((unread or {}).get(key, [])),
        )

    monkeypatch.setattr(lane_callers, "callers_of", fake)
    return asked


@pytest.fixture
def declared_callers(monkeypatch):
    """Caller discovery answers exactly what the contract declares, so a
    site-rule test reads the site rule alone. The callers themselves are proved
    by `TestCallers` and over the real repository."""
    _stub_callers(monkeypatch, _contract())


ESCALATE = ("scripts/planning_escalation.py", "escalate")
CMD_EXIT = ("scripts/planning_route.py", "_cmd_exit")
PARK = ("scripts/code_owner_hold.py", "park")
EPIC_GROWTH = ("scripts/reconcile.py", "ask_epic_growth_question")
BLOCKER_ASK = ("scripts/blocker_ask.py", "resolve")
RELEASED_EPIC = ("scripts/reconcile.py", "ask_cap_for_released_epic")
DEFERRAL = ("scripts/release_deferral.py", "file_deferral")
REVIEW_TOO_LARGE = ("scripts/reconcile.py", "_report_review_too_large")
#: The delete question (DRE-10165): its one caller is the deploy driver's
#: `infra_deploy.py#ask_on_stop` (DRE-10150).
INFRA_QUESTION = ("scripts/infra_question.py", "ask")
