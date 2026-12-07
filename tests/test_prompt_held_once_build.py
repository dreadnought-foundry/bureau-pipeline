"""The build, proof and verifier prompts are each written once (DRE-9629).

Until this card `.github/workflows/agent-task.yml` wrote the build prompt out
three times (`Implement card` and its two rate-limit retries),
`proof-task.yml` did the same with the proof prompt, and `verify.yml` wrote
the verifier's twice. The copies were byte-identical and only tests held them
so. Now the first step of each group carries `prompt: &<name> |` and every
retry carries `prompt: *<name>` — GitHub Actions has accepted YAML anchors and
aliases since 2025-09-18, though not merge keys, so only the `prompt:` scalar
is aliased and never the `with:` mapping. DRE-9619 added the build's two
early-stop continuations, `Implement card (continue 1)` and `(continue 2)`,
which alias the same anchor — ten prompt steps across the three workflows.

The proof is DRE-9628's `scripts/prompt_copies.py`: `copies(...)` names every
prompt written out whose text repeats one written out earlier, and must name
none across these three workflows.

Run: cd bureau-pipeline && python3 -m pytest tests/test_prompt_held_once_build.py -v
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

WORKFLOWS = ROOT / ".github" / "workflows"

#: Each workflow -> (anchor name, the step that writes the prompt out, the
#: retries that alias it).
GROUPS = {
    "agent-task.yml": ("build_prompt", "Implement card",
                       ["Implement card (retry 1)", "Implement card (retry 2)",
                        "Implement card (continue 1)", "Implement card (continue 2)"]),
    "proof-task.yml": ("proof_prompt", "Implement proof card",
                       ["Implement proof card (retry 1)",
                        "Implement proof card (retry 2)"]),
    "verify.yml": ("verifier_prompt", "Verifier run", ["Verifier run (retry)"]),
}

PATHS = [WORKFLOWS / name for name in GROUPS]


def test_no_prompt_is_written_out_twice_across_the_three_workflows():
    found = pc.copies(PATHS)
    assert found == [], "\n".join(str(c) for c in found)


def test_check_prints_zero_copies_across_ten_prompt_steps():
    args = [sys.executable, str(ROOT / "scripts" / "prompt_copies.py"), "check"]
    for path in PATHS:
        args += ["--workflow", str(path.relative_to(ROOT))]
    out = subprocess.run(args, cwd=ROOT, capture_output=True, text=True)
    assert out.returncode == 0, out.stdout + out.stderr
    assert "prompt-copies: 0 copies across 10 prompt steps" in out.stdout


@pytest.mark.parametrize("workflow", sorted(GROUPS))
def test_the_first_step_writes_the_prompt_and_every_retry_aliases_it(workflow):
    anchor, first, retries = GROUPS[workflow]
    steps = {s.step: s for s in pc.prompt_steps([WORKFLOWS / workflow])}
    assert steps[first].form == "written"
    for retry in retries:
        assert steps[retry].form == "alias", retry
        assert steps[retry].text == steps[first].text, retry
    # The alias names THIS card's anchor, and nothing else is anchored.
    raw = (WORKFLOWS / workflow).read_text()
    assert re.findall(r"^ {10}prompt: &(\w+) \|$", raw, re.M) == [anchor]
    assert re.findall(r"^ {10}prompt: \*(\w+)$", raw, re.M) == [anchor] * len(retries)


@pytest.mark.parametrize("workflow", sorted(GROUPS))
def test_only_the_prompt_scalar_is_aliased(workflow):
    """Actions rejects merge keys, and the `with:` mapping stays written out."""
    raw = (WORKFLOWS / workflow).read_text()
    assert not re.search(r"^\s*(?:- )?<<:", raw, re.M), "a merge key"
    aliases = re.findall(r"^\s*([\w-]+): \*\w+\s*$", raw, re.M)
    assert set(aliases) == {"prompt"}
    anchors = re.findall(r"^\s*(?:- )?([\w-]+): &\w+", raw, re.M)
    assert anchors == ["prompt"]
