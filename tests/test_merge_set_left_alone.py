"""Only the merge gate's own set step acts on a set's pull request (DRE-12939).

The sweep keeps three lists of branches: those the gate evaluates, those with a card,
and those a fix agent may work on. A set is on none of them.

Run: python3 -m pytest tests/test_merge_set_left_alone.py -v
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/test")
os.environ.setdefault("GH_TOKEN", "test")

import merge_set  # noqa: E402
import reconcile  # noqa: E402
from test_merge_gate_onboard_branch import shell_admits  # noqa: E402


@pytest.mark.parametrize("asks", [
    reconcile.pipeline_owns, reconcile.card_branch, reconcile.fix_eligible])
def test_the_sweep_does_not_count_it_among_its_own(asks):
    assert not asks(merge_set.BRANCH)
    assert asks("agent/DRE-1-x")


def test_it_names_no_card():
    assert reconcile.branch_card(merge_set.BRANCH) is None


def test_the_gate_never_evaluates_it_as_one_of_its_own():
    assert not shell_admits(merge_set.BRANCH)
