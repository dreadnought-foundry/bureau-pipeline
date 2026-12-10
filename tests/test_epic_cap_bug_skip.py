"""RED-first: at the CEO's approval, a confirmed P0 or P1 bug epic starts with
the cap and the admission limit full (DRE-10068).

`epic_cap.decision` asks a rule 0 before rule 1, and so before the admission
limit's rule 5 (DRE-10075): when it is handed who this run is (`viewer`) and
the epic is a Bug card whose level `bug_level` confirms at P0 or P1, the
answer is `start`. With no viewer, rules 1 to 5 answer exactly as before.
`epic_cap.py decide` reads the viewer only for a Bug card, and for a confirmed
P0 or P1 makes no admission read, so an admission count that cannot be read
never holds one.

Every read is faked: the fleet and the asked epic (`epic_cap.fleet_state`,
`epic_cap.read_epic`), who this run is (`linear_ops.viewer_id`) and the
admission board (`admission.read`, with the switch file pointed at through
`auto_start_switch.SWITCH_PATH`).

Run: cd bureau-pipeline && python3 -m pytest tests/test_epic_cap_bug_skip.py -v
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/agent-bureau")
os.environ.setdefault("REPO_SLUG", "agent-bureau")

import admission  # noqa: E402
import epic_cap  # noqa: E402
import linear_ops  # noqa: E402
from test_epic_cap_admission import (  # noqa: E402
    ADMISSION_CAP,
    CAP,
    _Admission,
    _approved,
    _in_motion,
    _switch,
)

ME = "user-the-fleet"
EPIC = "DRE-9100"
RUN = "https://github.com/dreadnought-foundry/bureau-pipeline/actions/runs/1"


def bug_epic(level: str | None = "P0", *, receipt: str | None = None,
             by: str = ME, ident: str = EPIC, bug: bool = True) -> dict:
    """An approved epic labeled Bug at `bug-level:<level>`, carrying the
    pipeline's receipt for `receipt` (default the label's level; "" for no
    receipt), as `read_epic` returns it."""
    labels = (["Bug"] if bug else []) + ["repo:bureau-pipeline"]
    if level:
        labels.append(f"bug-level:{level}")
    said = level if receipt is None else receipt
    nodes = ([{"body": f"🐞 bug-level: {said} · confirmed by the critic · run {RUN}",
               "createdAt": "2026-12-10T16:00:00.000Z", "user": {"id": by}}]
             if said else [])
    return {**_approved(ident, 0),
            "labels": {"nodes": [{"name": n} for n in labels]},
            "comments": {"nodes": nodes, "pageInfo": {"hasNextPage": False}}}


def _waiting(n: int) -> list[dict]:
    """`n` epics in line, each approved before `bug_epic`, so ahead of it."""
    return [{"identifier": f"DRE-{8000 + k}", "priority": 1,
             "createdAt": "2026-11-01T00:00:00.000Z",
             "state": {"name": epic_cap.GREEN_LIGHT}, "history": {"nodes": []}}
            for k in range(n)]


def full_fleet() -> dict:
    """15 of 15 in motion, two waiting ahead."""
    return {"cap": CAP, "count_rollup_parents": False,
            "in_motion": _in_motion(CAP), "waiting": epic_cap.queue_order(_waiting(2))}


NO_ROOM = (False, "admission: 10 open — 10 person-steps + 0 unproven epics; cap 10; no room")


# --------------------------------------------------------------------------- #
# the rule                                                                     #
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("level", ["P0", "P1"])
def test_rule_0_starts_a_confirmed_p0_or_p1_bug_with_everything_full(level, capsys):
    epic = bug_epic(level)
    answer = epic_cap.decision(full_fleet(), EPIC, epic, admission=NO_ROOM, viewer=ME)
    assert answer == "start"
    assert capsys.readouterr().err.strip() == (
        f"epic-cap: start — rule 0: {EPIC} is a bug at a confirmed {level}, which "
        "skips the cap and the admission limit")
    assert epic_cap._rule(full_fleet(), EPIC, epic, admission=NO_ROOM,
                          viewer=ME)[:2] == ("start", 0)


def test_with_no_viewer_the_same_epic_is_queued_by_rule_2(capsys):
    answer = epic_cap.decision(full_fleet(), EPIC, bug_epic("P0"), admission=NO_ROOM)
    assert answer == "queue"
    assert "rule 2:" in capsys.readouterr().err


def test_a_p2_bug_epic_is_queued_by_rule_2(capsys):
    answer = epic_cap.decision(full_fleet(), EPIC, bug_epic("P2"), admission=NO_ROOM,
                               viewer=ME)
    assert answer == "queue"
    assert "rule 2:" in capsys.readouterr().err


@pytest.mark.parametrize("epic", [
    bug_epic("P0", receipt=""),                 # a label with no receipt
    bug_epic("P0", receipt="P2"),               # a receipt naming another level
    bug_epic("P0", by="user-somebody"),         # a receipt someone else typed
    bug_epic("P0", bug=False),                  # not a Bug card
], ids=["no-receipt", "other-level", "not-the-pipeline", "not-a-bug"])
def test_an_unconfirmed_p0_is_not_started_by_rule_0(epic, capsys):
    assert epic_cap.decision(full_fleet(), EPIC, epic, admission=NO_ROOM,
                             viewer=ME) == "queue"
    assert "rule 0" not in capsys.readouterr().err


def test_rule_0_is_asked_before_rule_1():
    """An epic that has run AND is a confirmed P0 answers by rule 0."""
    epic = {**bug_epic("P0"), "children": {"nodes": [{"state": {"name": "Done"}}]}}
    assert epic_cap._rule(full_fleet(), EPIC, epic, viewer=ME)[:2] == ("start", 0)
    assert epic_cap._rule(full_fleet(), EPIC, epic)[:2] == ("start", 1)


@pytest.mark.parametrize("make", [
    lambda: bug_epic("P0"), lambda: bug_epic("P2"), lambda: _approved(EPIC, 0)])
@pytest.mark.parametrize("fleet", [
    full_fleet,
    lambda: {"cap": CAP, "count_rollup_parents": False,
             "in_motion": _in_motion(5), "waiting": []},
    lambda: {"cap": CAP, "count_rollup_parents": False,
             "in_motion": _in_motion(13), "waiting": epic_cap.queue_order(_waiting(2))},
], ids=["full", "room", "owed"])
def test_with_neither_keyword_every_answer_is_todays(make, fleet):
    """The keywords default to None, and then the rules are DRE-10075's: the
    same epic with its bug labels and comments stripped answers the same."""
    epic = make()
    plain = {k: v for k, v in epic.items() if k not in ("labels", "comments")}
    assert epic_cap._rule(fleet(), EPIC, epic) == epic_cap._rule(fleet(), EPIC, plain)
    assert epic_cap.receipt_for(fleet(), EPIC, epic) == \
        epic_cap.receipt_for(fleet(), EPIC, plain)


def test_receipt_for_takes_the_same_keywords():
    p2 = bug_epic("P2")
    assert epic_cap.receipt_for(full_fleet(), EPIC, p2, admission=NO_ROOM, viewer=ME) == \
        epic_cap.receipt_for(full_fleet(), EPIC, p2, admission=NO_ROOM)


def test_bug_started_receipt_is_the_contracts_body():
    body = epic_cap.bug_started_receipt("why it starts", 16, 15)
    assert body == (
        "▶️ epic-started: a confirmed P0 or P1 bug skips the limits, so the sweep "
        "started this epic with no press — why it starts. 16 of 15 epics are now "
        "in motion, this one included.")
    # The opener the replay and the promotion hold read as the sweep's start.
    assert epic_cap.start_on_record(
        [{"body": body, "authored_by_pipeline": True, "created_at": None}], None)


# --------------------------------------------------------------------------- #
# the asked epic's read                                                        #
# --------------------------------------------------------------------------- #

def test_read_epic_carries_labels_and_the_comment_window(monkeypatch):
    import door_reads

    labels = {"nodes": [{"name": "Bug"}, {"name": "bug-level:P0"}]}
    comments = {"nodes": [{"body": "🐞 bug-level: P0 · set by triage",
                           "createdAt": "2026-12-10T16:00:00.000Z", "user": {"id": ME}}],
                "pageInfo": {"hasNextPage": False}}
    asked = []
    monkeypatch.setattr(door_reads, "cards", lambda ids, **kw: asked.append(kw) or [
        {"identifier": EPIC, "title": "t", "priority": 2, "createdAt": "x",
         "state": {"name": "In Progress"}, "labels": labels, "comments": comments}])
    monkeypatch.setattr(door_reads, "lane_history", lambda ids, **kw: [
        {"identifier": EPIC, "history": {"nodes": []}}])
    monkeypatch.setattr(door_reads, "children", lambda ident, **kw: [])
    epic = epic_cap.read_epic(EPIC)
    assert asked[0]["comments"] == linear_ops.COMMENT_WINDOW
    assert epic["labels"] == labels and epic["comments"] == comments
    import bug_level
    assert bug_level.confirmed_level(epic, ME) == "P0"


# --------------------------------------------------------------------------- #
# `epic_cap.py decide`                                                         #
# --------------------------------------------------------------------------- #

def _decide(tmp_path, epic: dict, *, viewer=ME, board: _Admission, live=True):
    viewer_reads = []

    def who():
        viewer_reads.append(1)
        if isinstance(viewer, BaseException):
            raise viewer
        return viewer

    receipt = tmp_path / "receipt.md"
    with patch.object(epic_cap, "fleet_state", side_effect=full_fleet), \
            patch.object(epic_cap, "read_epic", side_effect=lambda i: dict(epic)), \
            patch.object(linear_ops, "viewer_id", side_effect=who):
        patchers = board.patches(_switch(tmp_path, live=live))
        for p in patchers:
            p.start()
        try:
            code = epic_cap.main(["decide", "--epic", EPIC, "--receipt-file", str(receipt)])
        finally:
            for p in reversed(patchers):
                p.stop()
    body = receipt.read_text(encoding="utf-8") if receipt.exists() else None
    return code, body, len(viewer_reads)


@pytest.mark.parametrize("level", ["P0", "P1"])
def test_decide_starts_a_confirmed_bug_with_no_admission_read(level, tmp_path, capsys):
    board = _Admission(ADMISSION_CAP, fail=linear_ops.LinearError("HTTP 503"))
    code, body, viewer_reads = _decide(tmp_path, bug_epic(level), board=board)
    out, err = capsys.readouterr()
    assert (code, out) == (0, "start\n")
    assert board.reads == 0
    assert viewer_reads == 1
    assert body is None
    assert "rule 0:" in err


def test_decide_with_the_viewer_read_failing_answers_as_before(tmp_path, capsys):
    code, body, _ = _decide(tmp_path, bug_epic("P0"),
                            viewer=linear_ops.LinearError("HTTP 500"),
                            board=_Admission(ADMISSION_CAP))
    out, err = capsys.readouterr()
    assert ("epic-cap: who this run is could not be read — HTTP 500; no bug level "
            "counts") in err
    # As DRE-10075 leaves it: live, no admission room, the cap full.
    plain = _decide(tmp_path, _approved(EPIC, 0), board=_Admission(ADMISSION_CAP))
    plain_out = capsys.readouterr().out
    assert (code, out, body) == (plain[0], plain_out, plain[1])
    assert out == "queue\n"
    assert body.startswith("⏸️ epic-queued: approved and waiting for room under the "
                           "admission limit")


def test_decide_with_the_viewer_read_failing_still_exits_3_on_a_failed_admission_read(
        tmp_path, capsys):
    board = _Admission(ADMISSION_CAP, fail=linear_ops.LinearError("HTTP 503"))
    code, body, _ = _decide(tmp_path, bug_epic("P0"),
                            viewer=linear_ops.LinearError("HTTP 500"), board=board)
    assert code == 3
    assert board.reads == 1
    assert body == epic_cap.admission_unread_receipt("HTTP 503")


def test_decide_reads_no_viewer_for_an_epic_that_is_not_a_bug(tmp_path, capsys):
    _, _, viewer_reads = _decide(tmp_path, _approved(EPIC, 0),
                                 board=_Admission(ADMISSION_CAP))
    assert viewer_reads == 0


def test_decide_reads_admission_for_a_p2_bug(tmp_path, capsys):
    board = _Admission(ADMISSION_CAP)
    code, body, viewer_reads = _decide(tmp_path, bug_epic("P2"), board=board)
    assert (code, capsys.readouterr().out) == (0, "queue\n")
    assert board.reads == 1 and viewer_reads == 1
    assert body == epic_cap.admission_queued_receipt(
        3, 3, admission.line(admission.count(
            [{"identifier": f"DRE-{7000 + n}", "title": f"a person's step {n}",
              "state": {"name": admission.person_lanes()[0]}, "labels": {"nodes": []},
              "children": {"nodes": []}} for n in range(ADMISSION_CAP)]), ADMISSION_CAP))
