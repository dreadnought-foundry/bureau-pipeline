"""DRE-14286: every step that starts a review asks first whether one is in the
pull request's slot, or is named here with the reason it doesn't. A new start
that does neither turns this red.

It reads the scripts' own text, so it finds a start written the way they write
one: the sweep's `_nudge(review_workflow(), …)`, a `gh workflow run` of the
review's file, a failed run started again, a branch updated from its base.

Run: python3 -m pytest tests/test_every_review_start_asks_first.py -v
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
ASKS = "_review_in_the_way("

#: Function in reconcile.py -> why it starts or restarts one without asking.
WITHOUT = {
    "pick_up_orphan_draft": "the pull request was a draft, which gets no review to cut off",
    "_retry_crashed_review": "its one caller, recover_crashed_reviews, asks right before it",
    "review_cap_rerun": "canceled_check leaves reviews out, and the Verify run has its own slot",
    "_tend_canceled_runs": "canceled_check leaves reviews out",
    "rerun_no_verdict_verify": "the Verify run has its own slot",
    "rerun": "runs of the default branch's push only, and never a review",
    "_rerun_dead_plan_run": "a plan run",
}
STARTS = re.compile(r"_nudge\(review_workflow\(\)|\"rerun\"|/update-branch\"")


def _functions():
    source = (SCRIPTS / "reconcile.py").read_text(encoding="utf-8")
    lines = source.splitlines()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.FunctionDef):
            code = "\n".join(line for line in lines[node.lineno - 1:node.end_lineno]
                             if not line.lstrip().startswith("#"))
            yield node.name, code


FOUND = {name: code for name, code in _functions() if STARTS.search(code)}


def test_the_search_finds_the_steps_it_is_about():
    assert {"_refresh_one_merge_ref", "recover_crashed_reviews", "review_dependabot_prs",
            "recover_limit_deaths", "_take_waiting_second_look", "main"} <= set(FOUND)


@pytest.mark.parametrize("name", sorted(FOUND))
def test_each_start_in_the_sweep_asks_or_says_why_not(name):
    asks = ASKS in FOUND[name] or "review_waits=_card_review_waits" in FOUND[name]
    assert asks != (name in WITHOUT), f"{name}: ask first, or name the reason in WITHOUT"


def test_both_starts_in_the_main_pass_ask():
    """It is one long function, so one question there could stand for two starts."""
    assert len(STARTS.findall(FOUND["main"])) == FOUND["main"].count(ASKS) == 2


def test_no_reason_outlives_its_step():
    assert set(WITHOUT) <= set(FOUND)


#: The one start that replaces a running review on purpose. There is no second.
ON_PURPOSE = {
    "design_answer.py": "a review that began without the CEO's answer is meant to be replaced",
}
#: Every other script that starts a review -> what holds it, or why nothing does.
ELSEWHERE = {**ON_PURPOSE, "report_fix_result.sh": "asks `review_running.py`"}

#: File -> how many commands in it start a run again or update a branch, and
#: what holds them. The first is a known gap, with its owner.
AGAIN = {
    "medic.yml": (2, "NOT YET: both of the medic's restarts are changed by DRE-14206"),
    "evaluate_and_merge.sh": (2, "asks before both (test_merge_gate_asks_before_an_update.py)"),
    "hygiene.py": (4, "two commands and their two checks; the cleanup looks right before each"),
    "hung_job.py": (1, "the pipeline's own tests on the default branch, never a review"),
    "merged_review_resend.py": (1, "a merged pull request, which has no open review to cut off"),
}
AGAIN_COMMAND = re.compile(
    r'"run", "rerun"|/update-branch"|rerun-failed-jobs"|gh run rerun ["$]')


def test_only_one_start_replaces_a_running_review_on_purpose():
    assert list(ON_PURPOSE) == ["design_answer.py"]
    source = (SCRIPTS / "design_answer.py").read_text(encoding="utf-8")
    assert source.count('"workflow", "run", workflow') == 1


def test_every_other_restart_and_branch_update_is_named():
    files = [*SCRIPTS.glob("*.py"), *SCRIPTS.glob("*.sh"),
             *(SCRIPTS.parent / ".github" / "workflows").glob("*.yml")]
    found = {path.name: n for path in files if path.name != "reconcile.py"
             and (n := len(AGAIN_COMMAND.findall(path.read_text(encoding="utf-8"))))}
    assert found == {name: count for name, (count, _why) in AGAIN.items()}


def test_every_other_script_that_starts_a_review_is_named():
    starts = re.compile(r'"workflow", "run", workflow|gh workflow run "\$REVIEW_WF"')
    found = {path.name for path in sorted(SCRIPTS.iterdir())
             if path.suffix in (".py", ".sh") and starts.search(path.read_text(encoding="utf-8"))}
    assert found >= set(ELSEWHERE)
    unnamed = {name for name in found - set(ELSEWHERE)
               if re.search(r"(qa|pr)-review\.yml|review_workflow",
                            (SCRIPTS / name).read_text(encoding="utf-8"))}
    assert unnamed - {"reconcile.py"} == set()
