"""Every rows file a pull request commits is checked by CI (DRE-9783, epic DRE-9716).

A machine step a card owes after merge is written as a rows file under
`config/machine-steps.json`'s `dir` in the card's own pull request.
`scripts/machine_steps.py check` reads that directory offline — each file's
name, its one plan's shape, every op rendering, no `never` switch, `max_ops`
and `max_repos` — and this test runs it over the committed directory, so a bad
rows file fails the pull request that adds it, before anything applies it.

Run: cd bureau-pipeline && python3 -m pytest tests/test_machine_steps_files.py -v
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_the_committed_rows_directory_passes_check():
    done = subprocess.run([sys.executable, str(ROOT / "scripts" / "machine_steps.py"), "check",
                           "--root", str(ROOT)], capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stdout.splitlines()[-1].endswith(
        f" rows file(s) pass in {ROOT}/.github/bureau/machine-steps/"), done.stdout
