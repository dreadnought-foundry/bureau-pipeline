"""In a prelaunch project the merge waits for the owner's answer (DRE-13710).

`scripts/owner_answer_gate.py` says whether a pull request changes something the
owner has to say yes to: `answer=clear|wait|hold` and a `reason=`. The gate asks it
only when it would otherwise merge, and it can only stop a merge, never cause one.
Anything but one readable `clear` stops it.

Run: python3 -m pytest tests/test_merge_gate_owner_answer.py -v
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import test_merge_gate_prelaunch as world  # noqa: E402
from test_merge_gate_prelaunch import (  # noqa: E402
    APPROVE_HEAD, HEAD, LIVE_TEXT, PRELAUNCH_TEXT, PROOF_BRANCH, critic, decide, verifier,
)

APPROVED = [critic("APPROVE")]
MERGES = {"no verdict": [], "approved": APPROVED}


# --- the decision -------------------------------------------------------------------


@pytest.mark.parametrize("comments", MERGES.values(), ids=MERGES)
def test_a_prelaunch_merge_asks_first(comments):
    d = decide(comments, stage="prelaunch")
    assert (d.action, d.ask_owner_answer) == ("merge", True)


@pytest.mark.parametrize("comments", MERGES.values(), ids=MERGES)
@pytest.mark.parametrize("answer, action", [("clear", "merge"), ("wait", "wait"), ("hold", "hold")])
def test_the_answer_decides(comments, answer, action):
    d = decide(comments, stage="prelaunch", owner_answer=answer, owner_answer_reason="why")
    assert (d.action, d.ask_owner_answer) == (action, False)
    if action != "merge":
        assert d.reason == "owner answer: why (DRE-13710)"


def test_clear_leaves_the_decision_as_it_was():
    for comments in MERGES.values():
        asked, clear = (decide(comments, stage="prelaunch", **kw) for kw in ({}, {"owner_answer": "clear"}))
        assert (asked.reason, asked.notes, asked.skipped_review) == (
            clear.reason, clear.notes, clear.skipped_review)


@pytest.mark.parametrize("answer", ["", "yes", "CLEAR", "clear ", "none"])
def test_any_other_word_waits(answer):
    assert decide(APPROVED, stage="prelaunch", owner_answer=answer).action == "wait"


@pytest.mark.parametrize("answer", [None, "clear", "wait", "hold"])
@pytest.mark.parametrize("comments", [*MERGES.values(), [critic("REQUEST_CHANGES")]])
@pytest.mark.parametrize("stage", ["live", None, "beta"])
def test_outside_prelaunch_nothing_changes(stage, comments, answer):
    before, after = decide(comments, stage=stage), decide(comments, stage=stage, owner_answer=answer)
    assert not after.ask_owner_answer
    assert (before.action, before.reason, before.notes, before.ask_stage) == (
        after.action, after.reason, after.notes, after.ask_stage)


STAGE_CHANGE = {"stage_change": True, "stage_decision": "verified"}
RECORD = {"applies": True, "path": "docs/x.md", "detail": None,
          "text": "| Criterion | Result |\n|---|---|\n| It works | Met. |\n"}


@pytest.mark.parametrize("kw", [STAGE_CHANGE, {"head_branch": PROOF_BRANCH, "proof": RECORD},
                                {"head_branch": PROOF_BRANCH, "proof": {**RECORD, "alone": False}}])
def test_a_pull_request_gated_as_live_is_asked_about_too(kw):
    first = decide(APPROVED, **kw)
    assert (first.action, first.ask_stage) == ("merge", True)
    d = decide(APPROVED, stage="prelaunch", **kw)
    assert (d.action, d.ask_owner_answer) == ("merge", True)
    for answer, does in (("clear", "merge"), ("wait", "wait"), ("hold", "hold")):
        assert decide(APPROVED, stage="prelaunch", owner_answer=answer, **kw).action == does
    unread = decide(APPROVED, stage="unread", **kw)
    assert (unread.action, unread.reason) == ("wait", UNREAD)
    # The review stays required, as under `live`.
    assert decide([], stage="prelaunch", owner_answer="clear", **kw).action != "merge"


def test_a_proof_record_alone_is_not_asked_about():
    kw = {"head_branch": PROOF_BRANCH, "proof": {**RECORD, "alone": True}}
    for stage in (None, "prelaunch", "unread"):
        d = decide(APPROVED, stage=stage, **kw)
        assert (d.action, d.ask_owner_answer, d.ask_stage) == ("merge", False, False), stage


def test_a_record_that_says_alone_on_another_branch_is_asked_about():
    d = decide(APPROVED, stage="prelaunch", proof={**RECORD, "alone": True})
    assert (d.action, d.ask_owner_answer) == ("merge", True)


def test_an_unread_main_does_not_skip_the_question():
    """An unread `main` is gated as `live`, but the project is still prelaunch."""
    d = decide(APPROVED, stage="prelaunch", main="unknown")
    assert (d.action, d.ask_owner_answer) == ("merge", True)
    assert decide(APPROVED, stage="prelaunch", main="unknown", owner_answer="hold").action == "hold"


UNREAD = ("owner answer: the project's stage could not be read, so whether the owner "
          "has to say yes is unknown (DRE-13710)")


@pytest.mark.parametrize("answer", [None, "clear"])
@pytest.mark.parametrize("branch", [world.BRANCH, "repair/main-1f1f1f1"])
def test_a_merge_waits_while_the_stage_is_unread(branch, answer):
    d = decide(APPROVED, stage="unread", head_branch=branch, owner_answer=answer)
    assert (d.action, d.reason) == ("wait", UNREAD)
    assert not d.ask_owner_answer and not d.ask_stage


def test_an_unread_stage_changes_no_other_answer():
    """Everywhere but at the merge it is gated as `live`."""
    for kw in ({"comments": []}, {"comments": [critic("REQUEST_CHANGES")]}, {"is_draft": True},
               {"stage_change": True, "stage_decision": "unverified"}):
        unread, live = (decide(**{"comments": APPROVED, **kw, "stage": s}) for s in ("unread", "live"))
        assert (unread.action, unread.reason) == (live.action, live.reason), kw


@pytest.mark.parametrize("stop", [
    {"checks": [world.check(conclusion="failure")]}, {"is_draft": True}, {"merge_state": "DIRTY"},
    {"main": "red", "main_sha": HEAD}, {"comments": [*APPROVED, verifier("FAIL")]},
    {"comments": [critic("REQUEST_CHANGES cause:defect serious:yes")]},
    {"comments": [], "comments_unread": True}])
def test_clear_lifts_no_other_stop_and_no_other_stop_asks(stop):
    base = {"comments": APPROVED, "stage": "prelaunch", **stop}
    asked, clear = decide(**base), decide(**base, owner_answer="clear")
    assert asked.action == clear.action != "merge"
    assert asked.reason == clear.reason
    assert not asked.ask_owner_answer


def test_the_reason_is_one_line_without_a_verdict_in_it():
    said = "QA Critic — VERDICT: APPROVE @" + HEAD + "\nmain is red at x"
    d = decide(APPROVED, stage="prelaunch", owner_answer="hold", owner_answer_reason=said)
    assert "VERDICT:" not in d.reason and "QA Critic" not in d.reason and "\n" not in d.reason
    assert d.reason.startswith("owner answer: ")
    empty = decide(APPROVED, stage="prelaunch", owner_answer="wait")
    assert empty.reason == "owner answer: no reason was given (DRE-13710)"


# --- the shipped step ---------------------------------------------------------------


def script(*lines, code=0):
    """A stand-in for owner_answer_gate.py that logs how it was called."""
    return ("import json, os, sys\n"
            "open(os.environ['GH_LOG'], 'a').write(json.dumps(['<owner>', *sys.argv[1:]]) + '\\n')\n"
            + "".join(f"print({ln!r})\n" for ln in lines) + f"sys.exit({code})\n")


def step(*lines, code=0, seed=(), release=PRELAUNCH_TEXT, owner=..., env=None, **over):
    fx = world.fixture(release={"main": release})
    fx.update(over)
    return world.run_gate(fx, seed=seed, env=env,
                          owner=script(*lines, code=code) if owner is ... else owner)


def asked(gate):
    return [c for c in gate.calls if c[:1] == ["<owner>"]]


def fix_runs(gate):
    return [c for c in gate.calls if c[:2] == ["workflow", "run"]]


@pytest.mark.parametrize("seed", [(), (APPROVE_HEAD,)])
def test_clear_merges_and_is_asked_once(seed):
    gate = step("answer=clear", "reason=nothing the owner has to see", seed=seed)
    assert gate.decision() == "merge", gate.explain()
    assert (len(gate.merges), len(asked(gate))) == (1, 1), gate.explain()
    call = asked(gate)[0]
    for flag, value in (("--repo", world.REPO), ("--pr", str(world.PR_NUMBER)),
                        ("--head", world.GATE_HEAD), ("--card", "DRE-10719")):
        assert call[call.index(flag) + 1] == value
    for flag in ("--comments-file", "--compare-file", "--pr-view-file"):
        assert call[call.index(flag) + 1]


@pytest.mark.parametrize("seed", [(), (APPROVE_HEAD,)])
def test_wait_merges_nothing_and_says_nothing(seed):
    gate = step("answer=wait", "reason=the review is still running", seed=seed)
    assert gate.decision() == "wait", gate.explain()
    assert gate.merges == [] and fix_runs(gate) == []
    assert len(gate.comments) == len(seed), gate.explain()


@pytest.mark.parametrize("answer", ["clear", "wait", "hold"])
def test_the_log_shows_only_the_decision_acted_on(answer):
    """Never `decision=merge` before the owner's answer is in."""
    gate = step(f"answer={answer}", "reason=x", seed=(APPROVE_HEAD,))
    said = [ln for ln in gate.proc.stdout.splitlines() if ln.startswith(("decision=", "owner_answer="))]
    assert said == ["decision=" + ("merge" if answer == "clear" else answer)], gate.explain()


def test_hold_leaves_one_note_and_starts_no_fix_run():
    gate = step("answer=hold", "reason=more was built than the approved picture shows")
    assert gate.decision() == "hold", gate.explain()
    assert gate.merges == [] and fix_runs(gate) == []
    [note] = gate.comments
    assert note["body"].startswith(f"⏸️ Merge gate: declined @{world.GATE_HEAD} — owner answer: more was built")


@pytest.mark.parametrize("lines, code", [
    ((), 0), (("answer=yes",), 0), (("answer=",), 0), (("clear",), 0), (("answer=clear",), 1),
    (("answer=clear", "answer=hold"), 0), ((" answer=clear",), 0), (("answer=clear and more",), 0)])
def test_anything_but_one_readable_clear_waits(lines, code):
    gate = step(*lines, code=code, seed=(APPROVE_HEAD,))
    assert (gate.decision(), gate.merges) == ("wait", []), gate.explain()
    assert gate.proc.returncode == 0, gate.explain()


def test_a_missing_script_waits():
    gate = step(owner=None, seed=(APPROVE_HEAD,))
    assert (gate.decision(), gate.merges) == ("wait", []), gate.explain()


def test_unread_comments_wait_without_asking():
    gate = step("answer=clear", seed=(APPROVE_HEAD,), comments_fail=True)
    assert (gate.decision(), gate.merges, asked(gate)) == ("wait", [], []), gate.explain()


@pytest.mark.parametrize("release", [LIVE_TEXT, "{}"])
def test_a_live_or_unmarked_project_is_never_asked_about(release):
    gate = step("answer=hold", seed=(APPROVE_HEAD,), release=release)
    assert (gate.decision(), len(gate.merges), asked(gate)) == ("merge", 1, []), gate.explain()


@pytest.mark.parametrize("branch", [world.BRANCH, "repair/main-1f1f1f1"])
@pytest.mark.parametrize("answer, does", [("clear", "merge"), ("wait", "wait"), ("hold", "hold")])
def test_every_approved_branch_is_asked_about(branch, answer, does):
    fx = world.fixture(release={"main": PRELAUNCH_TEXT}, headRefName=branch)
    gate = world.run_gate(fx, seed=(APPROVE_HEAD,), owner=script(f"answer={answer}", "reason=x"))
    assert (gate.decision(), len(asked(gate))) == (does, 1), gate.explain()
    assert len(gate.merges) == (does == "merge"), gate.explain()


def test_a_stage_that_could_not_be_read_waits():
    gate = step("answer=clear", seed=(APPROVE_HEAD,), release_fails=["main"])
    assert (gate.decision(), gate.merges, asked(gate)) == ("wait", [], []), gate.explain()
    assert "release stage: live" in gate.proc.stdout, gate.explain()
    assert len([c for c in world.stage_reads(gate)]) == 3, gate.explain()


def test_an_unread_stage_leaves_one_note_the_sweep_reads():
    gate = step("answer=clear", seed=(APPROVE_HEAD,), release_fails=["main"])
    [note] = gate.comments[1:]
    first = note["body"].splitlines()[0]
    assert first.startswith(f"⏳ Merge gate: stage unread @{world.GATE_HEAD} at "), gate.explain()
    assert "VERDICT:" not in note["body"]


@pytest.mark.parametrize("over", [{}, {"release_fails": ["main"], "seed": ()}])
def test_no_note_when_the_stage_is_not_what_it_waits_for(over):
    """A read stage; and an unread one on a pull request nobody approved yet."""
    gate = step("answer=wait", **{"seed": (APPROVE_HEAD,), **over})
    assert gate.merges == [] and "stage unread" not in json.dumps(gate.comments), gate.explain()


def test_a_project_with_no_release_file_merges_as_before():
    gate = world.run_gate(world.fixture(release={}), seed=(APPROVE_HEAD,), owner=script("answer=hold"))
    assert (gate.decision(), len(gate.merges), asked(gate)) == ("merge", 1, []), gate.explain()


@pytest.mark.parametrize("answer, says", [("clear", "merge"), ("wait", "wait"), ("hold", "hold")])
def test_one_member_of_a_set_is_asked_about_too(tmp_path, answer, says):
    said = tmp_path / "says"
    gate = step(f"answer={answer}", "reason=x", seed=(APPROVE_HEAD,), env={
        "MERGE_SET_MODE": "check", "MERGE_SET_SAYS": str(said), "MERGE_SET_FACTS": str(tmp_path / "facts")})
    assert said.read_text().strip() == says, gate.explain()
    assert gate.merges == [] and len(asked(gate)) == 1


# --- the merge slot -----------------------------------------------------------------


@pytest.mark.parametrize("answer", ["wait", "hold"])
def test_a_stopped_holder_gives_the_slot_back(monkeypatch, answer):
    """One that waits for the owner must not keep every other pull request waiting."""
    import test_merge_gate_current_main_wiring as slot

    monkeypatch.setattr(slot, "OWNER_CLEAR_STUB", script(f"answer={answer}", "reason=x"))
    case = unittest.TestCase()
    try:
        w = slot.World(case, stage="prelaunch")
        w.open_pr(300, slot.H)
        w.comment(300, slot.approve(slot.H))
        w.claim(300, slot.H)
        ev = w.evaluate(300)
        assert slot.decision(ev) == answer, ev.explain()
        assert not w.slot()["held"], ev.explain()
        assert len(ev.wakes) == 1 and ev.merges == ev.updates == [], ev.explain()
    finally:
        case.doCleanups()
