"""A merge that waited only because the project's stage could not be read goes back
to the merge gate once the stage reads again (DRE-13710).

The gate leaves one note, `⏳ Merge gate: stage unread @<head> at <time>`. The sweep
reads the stage itself first, so while it can't be read nothing is sent, and it
answers each note once. Every branch the pipeline owns is covered.

Run: python3 -m pytest tests/test_regate_unread_stage.py -v
"""

from __future__ import annotations

import contextlib
import io
import sys
from pathlib import Path
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import test_regate_green_unmerged as world  # noqa: E402
from test_regate_green_unmerged import OTHER_HEAD, QA_BOT, WORKER_BOT, comment, pr_payload  # noqa: E402

import merge_gate  # noqa: E402
import reconcile  # noqa: E402
import release_stage  # noqa: E402

READ = release_stage.Reading(release_stage.PRELAUNCH, "stage is prelaunch", None)
LIVE = release_stage.read(None)
UNREAD = release_stage.Reading(release_stage.LIVE, "release.json could not be read (HTTP 502) — live", None)


def waiting(head=OTHER_HEAD, minutes_ago=10, by=QA_BOT, at="2026-12-27T23:00:00Z"):
    return comment(by, f"{merge_gate.STAGE_UNREAD_NOTE} @{head} at {at}\n\nwhy", minutes_ago)


def sweep(prs, stage=READ, dispatch=True):
    """One pass: the pull requests sent to the gate, the notes left, the stage reads."""
    sent, notes = [], []
    with mock.patch.object(reconcile, "_every_open_pr", return_value=prs), \
            mock.patch.object(reconcile.release_stage, "read_repo", return_value=stage) as read, \
            mock.patch.object(reconcile, "_nudge", side_effect=lambda w, n: sent.append((w, n)) or dispatch), \
            mock.patch.object(reconcile, "_post_pr_note", side_effect=lambda n, b: notes.append((n, b)) or True), \
            contextlib.redirect_stdout(io.StringIO()):
        reconcile.regate_unread_stage()
    return sent, notes, read.call_count


@pytest.mark.parametrize("branch", ["agent/DRE-1-a", "repair/1f1f1f1", "bot/onboard-x", "dependabot/pip/a"])
@pytest.mark.parametrize("stage", [READ, LIVE])
def test_it_goes_back_once_the_stage_reads(branch, stage):
    sent, notes, _ = sweep([pr_payload([waiting()], branch=branch)], stage)
    assert sent == [(reconcile.gate_workflow(), 4639)]
    [(number, body)] = notes
    assert number == 4639 and OTHER_HEAD in body and len(body.splitlines()) == 1


def test_nothing_is_sent_while_the_stage_cannot_be_read():
    assert sweep([pr_payload([waiting()])], UNREAD) == ([], [], 1)


def test_each_note_is_answered_once_and_a_new_note_again():
    _, [(_, body)], _ = sweep([pr_payload([waiting()])])
    answered = [waiting(), comment(WORKER_BOT, body, 5)]
    assert sweep([pr_payload(answered)]) == ([], [], 0)
    again = [*answered, waiting(minutes_ago=2, at="2026-12-27T23:08:00Z")]
    assert len(sweep([pr_payload(again)])[0]) == 1


def test_a_dispatch_that_fails_is_tried_again():
    sent, notes, _ = sweep([pr_payload([waiting()])], dispatch=False)
    assert len(sent) == 1 and notes == []


def test_it_is_not_counted_as_the_heads_one_send_back():
    _, [(_, body)], _ = sweep([pr_payload([waiting()])])
    assert reconcile._regate_receipts(pr_payload([comment(WORKER_BOT, body, 1)]), OTHER_HEAD) == (None, False)


@pytest.mark.parametrize("pr", [
    pr_payload([]), pr_payload([waiting(head="a" * 40)]), pr_payload([waiting(by="someone")]),
    pr_payload([waiting()], draft=True), pr_payload([waiting()], branch="ui/a"),
    {**pr_payload([waiting()]), reconcile.THREAD_UNREADABLE: True}])
def test_nothing_else_is_sent_and_no_stage_is_read(pr):
    assert sweep([pr]) == ([], [], 0)


def test_the_sweep_runs_it_beside_the_other_send_backs():
    body = (ROOT / "scripts" / "reconcile.py").read_text(encoding="utf-8")
    assert body.count("            regate_unread_stage,\n") == 1
    assert world.reconcile is reconcile
