"""RED-first: the merge gate never moves an epic out of its lane (DRE-10098).

THE INCIDENT (DRE-9851, 2026-12-08 to 12-10). A triage repair turned DRE-9851
into an epic while its own pull request, bureau-pipeline#1677, was still open.
The CEO approved the epic at 3:28 PM PT on 12-08, so it sat In Progress. At
3:40:34 PM PT the merge gate merged #1677, and in the same minute the epic
moved In Progress → In Review. linear-sync then left it there on purpose
("Merged — card deliberately left open"), its PROOF child DRE-9932 is only
promoted while its epic is In Progress, and the epic only closes when that
proof does. Nothing moves an epic out of In Review, so DRE-9932 and four
cards behind it waited two days, until the operator moved the epic by hand.

THE MOVE. `scripts/evaluate_and_merge.sh` runs
`linear_ops.py advance "$CARD" "In Review" "In Progress"` just before it
merges. `$CARD` comes off the branch name, so an approved epic whose own
branch merges is dragged out of In Progress. qa-review.yml's PR-side lane
write passes `--not-epic` for exactly this reason (DRE-4179); the merge
gate's line did not.

THE FIX UNDER TEST. The merge gate's line passes `--not-epic`, so an epic
keeps whatever lane it had when its branch merged: an approved one stays In
Progress, where the sweep promotes its proof, and an unapproved one stays in
Planning or Green Light. Nothing here moves an epic INTO In Progress.

How it is driven: the advance line is read off the script itself, never
restated, and run by bash in a temp tree whose `linear_ops.py` is the REAL
module over the Linear double `tests/test_pr_side_in_review.py` uses. The
epic's lane after that move is handed to one real `reconcile.promote_ready`
pass, with the fixtures `tests/test_epic_follow_on.py` drives it with.

Run: cd bureau-pipeline && python3 -m pytest tests/test_merge_gate_epic_lane.py -v
"""
from __future__ import annotations

import inspect
import json
import os
import subprocess  # nosec B404 — fixed argv, our own script's line
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "evaluate_and_merge.sh"

sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")
os.environ.setdefault("REPO_SLUG", "bureau-pipeline")

import reconcile  # noqa: E402
import test_epic_follow_on as follow_on  # noqa: E402
import test_pr_side_in_review as pr_side  # noqa: E402

# The sweep's per-test state, exactly as the follow-on suite resets it.
from test_epic_follow_on import _epic_record_copies, _fresh_pass  # noqa: E402,F401

# The epic is the card the merging branch is named for; the sweep's fixtures
# name it the same way, so the lane the move leaves is the lane the sweep reads.
EPIC = follow_on.EPIC
PROOF = follow_on.PROOF_CARD
NOT_EPIC = "--not-epic"


# --------------------------------------------------------------------------
# the merge gate's own line, read off the script
# --------------------------------------------------------------------------
def advance_line() -> str:
    """The one `linear_ops.py advance` line in the merge gate, verbatim."""
    found = [ln.strip() for ln in SCRIPT.read_text().splitlines()
             if "linear_ops.py advance" in ln and not ln.lstrip().startswith("#")]
    assert len(found) == 1, f"expected one advance line in {SCRIPT.name}: {found}"
    return found[0]


def run_advance(state: str, *, line: str | None = None, **card) -> dict:
    """Run the merge gate's advance line for real against a one-card board.

    Returns the card's lane after the line ran and every state write made.
    """
    td = Path(tempfile.mkdtemp())
    scripts = td / ".bureau-pipeline" / "scripts"
    scripts.mkdir(parents=True)
    board = td / "board.json"
    board.write_text(json.dumps({"state": state, **card}))
    (scripts / "linear_ops.py").write_text(
        "import json, pathlib, sys\n"
        f"sys.path.insert(0, {str(ROOT / 'scripts')!r})\n"
        "from unittest.mock import patch\n"
        "import linear_ops\n"
        f"CARD = {EPIC!r}\n"
        + inspect.getsource(pr_side._Linear)
        + f"\nboard = pathlib.Path({str(board)!r})\n"
        "opened = json.loads(board.read_text())\n"
        "fake = _Linear(opened.pop('state'), **opened)\n"
        "assert sys.argv[1] == 'advance', sys.argv\n"
        "with patch.object(linear_ops, 'gql', side_effect=fake.gql):\n"
        "    linear_ops.cmd_advance(*sys.argv[2:])\n"
        "board.write_text(json.dumps("
        "{'state': fake.current, 'updates': fake.updates, 'argv': sys.argv[1:]}))\n"
    )
    proc = subprocess.run(  # nosec B603 B607 — our own script's line
        ["bash", "-c", line if line is not None else advance_line()],
        cwd=td, capture_output=True, text=True,
        # The read door off: every read is the double's, wherever this runs.
        env={**os.environ, "CARD": EPIC, "LINEAR_API_KEY": "test-key",
             "BUREAU_READ": "off"},
    )
    assert proc.returncode == 0, proc.stderr
    after = json.loads(board.read_text())
    assert "argv" in after, f"the line never reached linear_ops: {proc.stderr}"
    return {**after, "stdout": proc.stdout}


def sweep(epic_state: str) -> list:
    """One promotion pass over the epic's queued PROOF child, the epic in
    `epic_state`; the lane moves the pass made (its log goes to stdout)."""
    moves, _, _ = follow_on._sweep(follow_on._proof(epic_state=epic_state),
                                   state=epic_state)
    return moves


def skip_line(epic_state: str) -> str:
    return f"promotion: {PROOF}'s epic {EPIC} is not active ({epic_state}) — skipping"


# --------------------------------------------------------------------------
# criterion 1 — DRE-9851, replayed
# --------------------------------------------------------------------------
def test_the_merge_gates_line_carries_not_epic():
    assert NOT_EPIC in advance_line().split()


def test_an_approved_epic_stays_in_progress_when_its_own_branch_merges(capsys):
    after = run_advance("In Progress", title="bureau-pipeline: each run logs its tags",
                        children=["DRE-9930", "DRE-9932"])
    assert after["argv"][:4] == ["advance", EPIC, "In Review", "In Progress"]
    assert after["updates"] == [], after
    assert after["state"] == "In Progress", after
    assert "EPIC" in after["stdout"], after["stdout"]

    # The sweep then reads the epic in the lane the merge left it in.
    proof = follow_on._proof(epic_state=after["state"])
    assert reconcile.epic_parent_admits(proof, after["state"]) is True
    capsys.readouterr()
    sweep(after["state"])
    out = capsys.readouterr().out
    assert "is not active" not in out, out
    assert skip_line("In Review") not in out, out


def test_without_not_epic_the_same_merge_strands_the_proof(capsys):
    """Mutation check: the script's own line with `--not-epic` cut out is the
    line as it stood on 12-08. It moves the epic to In Review, and the sweep
    then refuses its proof with the line DRE-9932 sat behind for two days."""
    line = advance_line()
    assert f" {NOT_EPIC}" in line
    pre_fix = line.replace(f" {NOT_EPIC}", "")
    after = run_advance("In Progress", line=pre_fix, children=["DRE-9930", "DRE-9932"])
    assert after["updates"] == ["In Review"], after
    assert after["state"] == "In Review"
    proof = follow_on._proof(epic_state=after["state"])
    assert reconcile.epic_parent_admits(proof, after["state"]) is False
    capsys.readouterr()
    moves = sweep(after["state"])
    out = capsys.readouterr().out
    assert moves == []
    assert skip_line("In Review") in out, out


def test_an_epic_by_title_alone_is_not_moved_either():
    after = run_advance("In Progress", title="[EPIC] the tags census")
    assert after["updates"] == [], after
    assert after["state"] == "In Progress"


# --------------------------------------------------------------------------
# criterion 2 — an epic the CEO has not approved
# --------------------------------------------------------------------------
@pytest.mark.parametrize("lane", ["Planning", "Green Light"])
def test_an_unapproved_epic_keeps_its_lane_and_its_children_stay_parked(capsys, lane):
    after = run_advance(lane, children=["child-1"])
    assert after["updates"] == [], after
    assert after["state"] == lane
    assert after["state"] != "In Progress"
    proof = follow_on._proof(epic_state=after["state"])
    assert reconcile.epic_parent_admits(proof, after["state"]) is False
    capsys.readouterr()
    moves = sweep(after["state"])
    out = capsys.readouterr().out
    assert moves == [], out
    assert skip_line(lane) in out, out


# --------------------------------------------------------------------------
# criterion 3 — an ordinary card moves exactly as it does today
# --------------------------------------------------------------------------
def test_an_ordinary_card_in_progress_gets_one_write_to_in_review():
    after = run_advance("In Progress", title="bureau-pipeline: a one-off")
    assert after["updates"] == ["In Review"], after
    assert after["state"] == "In Review"


def test_an_ordinary_card_already_in_review_gets_no_write():
    after = run_advance("In Review", title="bureau-pipeline: a one-off")
    assert after["updates"] == [], after
    assert after["state"] == "In Review"


# --------------------------------------------------------------------------
# the header says so
# --------------------------------------------------------------------------
def test_the_header_step_7_says_an_epic_is_never_moved():
    text = SCRIPT.read_text()
    start = text.index("#  7.")
    step7 = text[start:text.index("\n#\n", start)]
    assert "epic" in step7.lower(), step7
    assert "DRE-10098" in step7, step7
