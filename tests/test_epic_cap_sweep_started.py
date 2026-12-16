"""RED-first: a plan run honors the start the sweep already made under the
admission limit, instead of asking an older limit again (DRE-10931).

On 2026-12-15 the admission limit on bureau-pipeline's `main` went from 70 to
87 (DRE-10857), and the `stable` channel the product repos run still carried
70. The sweep reads the limit from `main` and started DeltaSolv's DRE-10564
and DRE-10565 under 87; each start dispatched DeltaSolv's plan run, whose
`epic_cap.py decide` read the limit from its `stable` checkout, answered
`queue` under rule 5 and sent the epic back to Green Light — about 18 times
each.

The sweep's start is an admission decision already made: it advances the epic
to In Progress and then posts the `▶️ epic-started:` receipt. So `decide`
reads the epic's thread, and when a pipeline-authored `▶️ epic-started:`
receipt is newer than the epic's newest entry into In Progress — the move this
run was dispatched on — it does not ask the admission limit again. Rules 1 to
4 still answer as they always do. The activate route's own `▶️ Epic activated`
note is never such a decision: it is the plan run's earlier answer.

Every read is faked: the fleet and the asked epic (`epic_cap.fleet_state`,
`epic_cap.read_epic`), the thread (`linear_ops.comment_records`) and the
admission gate (`auto_start_switch.gate`), answering 74 open against the
checkout's cap of 70.

Run: cd bureau-pipeline && python3 -m pytest tests/test_epic_cap_sweep_started.py -v
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/agent-bureau")
os.environ.setdefault("REPO_SLUG", "agent-bureau")

import auto_start_switch  # noqa: E402
import epic_cap  # noqa: E402
import linear_ops  # noqa: E402

IN_PROGRESS, GREEN_LIGHT = epic_cap.IN_PROGRESS, epic_cap.GREEN_LIGHT
PLANNING = epic_cap.PLANNING
EPIC = "DRE-10564"
CAP = 15
IN_MOTION = 5

#: The checkout's admission limit: 74 open against a cap of 70.
NO_ROOM = (False, "admission: 74 open — 51 person-steps + 23 unproven epics; "
                  "cap 70; no room")

#: The epic's lane moves: approved, started by the sweep, bounced to Green
#: Light by a plan run under the older limit, and started again.
PLANNED_AT = "2026-12-14T20:00:00.000Z"
FIRST_START = "2026-12-15T17:04:00.000Z"
BOUNCED_AT = "2026-12-15T17:06:00.000Z"
NEWEST_START = "2026-12-15T17:19:00.000Z"

STARTED = ("▶️ epic-started: all five conditions of the automatic start held, "
           "so the sweep started this epic — 74 of 87 under the admission limit.")
ACTIVATED = f"{epic_cap.ACTIVATED_NOTE} — the plan's children are released."


def _entry(at: str, lane: str) -> dict:
    return {"createdAt": at, "toState": {"name": lane}}


def _history(*entries) -> dict:
    return {"nodes": [_entry(at, lane) for at, lane in entries]}


BOUNCED_HISTORY = _history((PLANNED_AT, PLANNING), (FIRST_START, IN_PROGRESS),
                           (BOUNCED_AT, GREEN_LIGHT), (NEWEST_START, IN_PROGRESS))


def _epic(history: dict | None = None) -> dict:
    return {
        "identifier": EPIC, "title": "[EPIC] deltasolv: an approved epic",
        "priority": 3, "createdAt": "2026-12-01T00:00:00.000Z",
        "state": {"name": IN_PROGRESS},
        "history": BOUNCED_HISTORY if history is None else history,
        "children": {"nodes": [{"state": {"name": "Backlog"}},
                               {"state": {"name": "Backlog"}}]},
    }


def _fleet(in_motion: int = IN_MOTION) -> dict:
    return {"cap": CAP, "count_rollup_parents": False,
            "in_motion": [{"identifier": f"DRE-{1000 + k}",
                           "state": {"name": IN_PROGRESS}} for k in range(in_motion)],
            "waiting": []}


def _row(body: str, at: str | None, *, pipeline: bool = True) -> dict:
    return {"body": body, "authored_by_pipeline": pipeline, "created_at": at}


def _after(at: str, seconds: int = 30) -> str:
    """`at` plus `seconds`, in Linear's own stamp."""
    return at.replace(":00.000Z", f":{seconds:02d}.000Z")


def _decide(tmp_path, *, thread=None, thread_fails: BaseException | None = None,
            in_motion: int = IN_MOTION, history: dict | None = None):
    """`epic_cap.py decide --epic EPIC`: (exit, stdout, stderr, receipt or
    None, the gate mock, the thread mock). `capsys` is read by the caller."""
    receipt = tmp_path / "receipt.md"
    records = MagicMock(name="comment_records",
                        side_effect=thread_fails,
                        return_value=list(thread or ()))
    gate = MagicMock(name="gate", return_value=NO_ROOM)
    with patch.object(epic_cap, "fleet_state", return_value=_fleet(in_motion)), \
            patch.object(epic_cap, "read_epic", return_value=_epic(history)), \
            patch.object(linear_ops, "comment_records", records), \
            patch.object(auto_start_switch, "gate", gate):
        code = epic_cap.main(["decide", "--epic", EPIC,
                              "--receipt-file", str(receipt)])
    body = receipt.read_text(encoding="utf-8") if receipt.exists() else None
    return code, body, gate, records


# --------------------------------------------------------------------------- #
# the anchor: the newest entry into a lane                                     #
# --------------------------------------------------------------------------- #

class TestNewestEntryInto:

    def test_answers_the_newest_in_progress_entry(self):
        epic = _epic(_history((FIRST_START, IN_PROGRESS), (BOUNCED_AT, GREEN_LIGHT),
                              (NEWEST_START, IN_PROGRESS)))
        assert epic_cap._newest_entry_into(epic, IN_PROGRESS) == NEWEST_START

    def test_answers_the_newest_whatever_order_the_window_reads(self):
        epic = _epic(_history((NEWEST_START, IN_PROGRESS), (BOUNCED_AT, GREEN_LIGHT),
                              (FIRST_START, IN_PROGRESS)))
        assert epic_cap._newest_entry_into(epic, IN_PROGRESS) == NEWEST_START

    def test_answers_none_with_no_in_progress_entry(self):
        epic = _epic(_history((PLANNED_AT, PLANNING), (BOUNCED_AT, GREEN_LIGHT)))
        assert epic_cap._newest_entry_into(epic, IN_PROGRESS) is None
        assert epic_cap._newest_entry_into({}, IN_PROGRESS) is None
        assert epic_cap._newest_entry_into(None, IN_PROGRESS) is None


# --------------------------------------------------------------------------- #
# the reader: the sweep's receipt, and nothing else                            #
# --------------------------------------------------------------------------- #

class TestSweepStartOnRecord:

    def test_a_pipeline_receipt_after_the_anchor_counts(self):
        thread = [_row(STARTED, _after(NEWEST_START))]
        assert epic_cap.sweep_start_on_record(thread, NEWEST_START)

    def test_the_activate_routes_note_never_counts(self):
        thread = [_row(ACTIVATED, _after(NEWEST_START))]
        assert not epic_cap.sweep_start_on_record(thread, NEWEST_START)
        # ...while the promotion hold's reader still counts it (unchanged).
        assert epic_cap.start_on_record(thread, NEWEST_START)

    def test_a_receipt_before_the_anchor_does_not_count(self):
        thread = [_row(STARTED, _after(FIRST_START))]
        assert not epic_cap.sweep_start_on_record(thread, NEWEST_START)

    def test_a_receipt_anyone_else_wrote_does_not_count(self):
        thread = [_row(STARTED, _after(NEWEST_START), pipeline=False)]
        assert not epic_cap.sweep_start_on_record(thread, NEWEST_START)

    def test_a_receipt_whose_time_cannot_be_read_does_not_count(self):
        for at in (None, "", "yesterday"):
            assert not epic_cap.sweep_start_on_record([_row(STARTED, at)],
                                                      NEWEST_START), at

    def test_with_no_anchor_nothing_counts(self):
        thread = [_row(STARTED, _after(NEWEST_START))]
        assert not epic_cap.sweep_start_on_record(thread, None)
        assert not epic_cap.sweep_start_on_record(thread, "")


# --------------------------------------------------------------------------- #
# decide: the sweep's start is the admission decision                          #
# --------------------------------------------------------------------------- #

class TestDecideHonorsTheSweepsStart:

    def test_the_sweeps_receipt_starts_it_without_asking_the_limit(self, tmp_path,
                                                                   capsys):
        at = _after(NEWEST_START)
        code, body, gate, records = _decide(tmp_path, thread=[
            _row(STARTED, _after(FIRST_START)),
            _row("a person's comment", _after(NEWEST_START, 10), pipeline=False),
            _row(STARTED, at)])
        out, err = capsys.readouterr()
        assert code == 0, err
        assert out == "start\n", err
        gate.assert_not_called()
        records.assert_called_once_with(EPIC, whole_thread=True)
        assert body is None
        assert "epic-cap: start — rule 4: " in err, err
        assert (f"epic-cap: {EPIC} was started by the sweep at {at} — the "
                "admission limit is not asked again") in err, err

    def test_no_receipt_queues_under_the_admission_limit_as_today(self, tmp_path,
                                                                  capsys):
        code, body, gate, records = _decide(tmp_path, thread=[
            _row("a planning note", _after(NEWEST_START))])
        out, err = capsys.readouterr()
        assert (code, out) == (0, "queue\n"), err
        assert "epic-cap: queue — rule 5: " in err, err
        gate.assert_called_once_with()
        records.assert_called_once_with(EPIC, whole_thread=True)
        assert body == epic_cap.admission_queued_receipt(1, 1, NO_ROOM[1])
        assert "started by the sweep" not in err

    def test_only_an_activated_note_queues_as_today(self, tmp_path, capsys):
        code, body, gate, _ = _decide(tmp_path, thread=[
            _row(ACTIVATED, _after(NEWEST_START))])
        out, err = capsys.readouterr()
        assert (code, out) == (0, "queue\n"), err
        assert "rule 5" in err, err
        gate.assert_called_once_with()
        assert body == epic_cap.admission_queued_receipt(1, 1, NO_ROOM[1])

    def test_a_receipt_from_an_earlier_start_asks_the_limit(self, tmp_path, capsys):
        """Started, bounced to Green Light, moved back: the old receipt is not
        this start's."""
        code, body, gate, _ = _decide(tmp_path, thread=[
            _row(STARTED, _after(FIRST_START))])
        out, err = capsys.readouterr()
        assert (code, out) == (0, "queue\n"), err
        assert "rule 5" in err, err
        gate.assert_called_once_with()
        assert body == epic_cap.admission_queued_receipt(1, 1, NO_ROOM[1])

    def test_at_the_cap_the_receipt_still_queues_under_rule_2(self, tmp_path,
                                                              capsys):
        code, body, gate, _ = _decide(tmp_path, in_motion=CAP, thread=[
            _row(STARTED, _after(NEWEST_START))])
        out, err = capsys.readouterr()
        assert (code, out) == (0, "queue\n"), err
        assert "epic-cap: queue — rule 2: " in err, err
        gate.assert_not_called()
        assert body is not None and body.startswith(f"⏸️ {epic_cap.QUEUED_TAG}:")

    def test_a_receipt_anyone_else_wrote_is_not_honored(self, tmp_path, capsys):
        code, body, gate, _ = _decide(tmp_path, thread=[
            _row(STARTED, _after(NEWEST_START), pipeline=False)])
        out, err = capsys.readouterr()
        assert (code, out) == (0, "queue\n"), err
        assert "rule 5" in err, err
        gate.assert_called_once_with()
        assert "started by the sweep" not in err


class TestAnUnreadThreadIsNeverAStart:

    def test_a_thread_that_cannot_be_read_decides_as_before(self, tmp_path, capsys):
        code, body, gate, records = _decide(
            tmp_path, thread_fails=RuntimeError("Linear answered 503\n  try later"))
        out, err = capsys.readouterr()
        assert (code, out) == (0, "queue\n"), err
        assert "rule 5" in err, err
        gate.assert_called_once_with()
        records.assert_called_once_with(EPIC, whole_thread=True)
        assert body == epic_cap.admission_queued_receipt(1, 1, NO_ROOM[1])
        assert (f"epic-cap: the thread of {EPIC} could not be read — Linear "
                "answered 503 try later; deciding as before") in err, err

    def test_no_in_progress_entry_reads_no_thread(self, tmp_path, capsys):
        code, body, gate, records = _decide(
            tmp_path, history=_history((PLANNED_AT, PLANNING)),
            thread=[_row(STARTED, _after(NEWEST_START))])
        out, err = capsys.readouterr()
        assert (code, out) == (0, "queue\n"), err
        records.assert_not_called()
        gate.assert_called_once_with()
        assert "rule 5" in err, err


@pytest.mark.parametrize("opener", [epic_cap.ACTIVATED_NOTE,
                                    f"▶️ {epic_cap.STARTED_TAG}:"])
def test_start_on_record_is_unchanged(opener):
    """The promotion hold's reader still counts both starts after approval."""
    thread = [_row(f"{opener} posted by the pipeline", _after(NEWEST_START))]
    assert epic_cap.start_on_record(thread, NEWEST_START)
