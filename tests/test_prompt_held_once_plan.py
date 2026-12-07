"""The planner's four prompts are each written once (DRE-9630).

Until this card `.github/workflows/plan.yml` wrote four prompts out twice:
every planner step and its `— on the next rung` twin (DRE-3970's re-run on the
next model rung) carried byte-identical text. Now the first step of each pair
carries `prompt: &<name> |` and the twin carries `prompt: *<name>` — GitHub
Actions has accepted YAML anchors and aliases since 2025-09-18, though not
merge keys, so only the `prompt:` scalar is aliased and each twin's `with:`
(its model and turns) stays written out.

The proof is DRE-9628's `scripts/prompt_copies.py`: `copies(...)` names every
prompt written out whose text repeats one written out earlier, and must name
none in plan.yml. DRE-9629 did the same for the build, proof and verifier
prompts (tests/test_prompt_held_once_build.py).

Run: cd bureau-pipeline && python3 -m pytest tests/test_prompt_held_once_plan.py -v
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import prompt_copies as pc  # noqa: E402

PLAN = ROOT / ".github" / "workflows" / "plan.yml"

#: The step that writes the prompt out -> its anchor name. The twin is the same
#: name with ` — on the next rung` appended.
PAIRS = {
    "Plan epic": "plan_prompt",
    "Re-plan after send-back": "replan_prompt",
    "Re-plan after the second critic sent it back": "postreplan_prompt",
    "Roll-up route — split into child epics": "rollup_prompt",
}

NEXT_RUNG = " — on the next rung"


def _steps() -> dict:
    return {s.step: s for s in pc.prompt_steps([PLAN])}


def test_no_prompt_is_written_out_twice_in_plan_yml():
    found = pc.copies([PLAN])
    assert found == [], "\n".join(str(c) for c in found)


def test_check_prints_zero_copies_across_thirteen_prompt_steps():
    out = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "prompt_copies.py"), "check",
         "--workflow", ".github/workflows/plan.yml"],
        cwd=ROOT, capture_output=True, text=True)
    assert out.returncode == 0, out.stdout + out.stderr
    assert "prompt-copies: 0 copies across 13 prompt steps" in out.stdout


@pytest.mark.parametrize("first", sorted(PAIRS))
def test_the_first_step_writes_the_prompt_and_its_twin_aliases_it(first):
    steps = _steps()
    twin = first + NEXT_RUNG
    assert steps[first].form == "written", first
    assert steps[twin].form == "alias", twin
    assert steps[twin].text == steps[first].text, twin


def test_each_pair_carries_its_own_anchor_name_in_file_order():
    raw = PLAN.read_text(encoding="utf-8")
    names = list(PAIRS.values())
    assert re.findall(r"^ {10}prompt: &(\w+) \|$", raw, re.M) == names
    assert re.findall(r"^ {10}prompt: \*(\w+)$", raw, re.M) == names


def test_only_the_prompt_scalar_is_aliased():
    """Actions rejects merge keys, and each twin's `with:` stays written out."""
    raw = PLAN.read_text(encoding="utf-8")
    assert not re.search(r"^\s*(?:- )?<<:", raw, re.M), "a merge key"
    assert set(re.findall(r"^\s*([\w-]+): \*\w+\s*$", raw, re.M)) == {"prompt"}
    assert set(re.findall(r"^\s*(?:- )?([\w-]+): &\w+", raw, re.M)) == {"prompt"}
