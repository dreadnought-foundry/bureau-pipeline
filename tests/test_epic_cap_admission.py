"""RED-first: with the automatic start's switch live, the admission limit
queues the CEO's own approvals when it has no room (DRE-10075).

The admission limit (DRE-9948) holds new epics back while the open
person-steps plus the unproven epics are at or over its cap. Until this card
only the sweep's shadow read it, so a burst of approvals the epic cap had
slots for started every one of them and filled Hand-work. With the switch in
`config/auto-start.json` live, the cap asks a fifth rule: after rule 3 and
before rule 4, an approval the limit has no room for is queued — the
`⏸️ epic-queued:` receipt, the label and Green Light, exactly the evidence the
cap's other queues leave — and the sweep starts the line only while the limit
has room. With the switch off nothing reads the limit and every answer is
today's.

Every read is faked: the fleet and the asked epic (`epic_cap.fleet_state`,
`epic_cap.read_epic`) and the admission board (`admission.read`, with the cap
from `admission.load`). The switch is a file written for the test and pointed
at through `auto_start_switch.SWITCH_PATH`, the one path its reader reads.

Run: cd bureau-pipeline && python3 -m pytest tests/test_epic_cap_admission.py -v
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/agent-bureau")
os.environ.setdefault("REPO_SLUG", "agent-bureau")

import admission  # noqa: E402
import auto_start_switch  # noqa: E402
import epic_cap  # noqa: E402
import linear_ops  # noqa: E402
import pipeline_act  # noqa: E402
import reconcile  # noqa: E402

IN_PROGRESS, GREEN_LIGHT = epic_cap.IN_PROGRESS, epic_cap.GREEN_LIGHT
CAP = 15
IN_MOTION = 5
#: The admission cap the faked board is read against.
ADMISSION_CAP = 10
APPROVALS = [f"DRE-{9001 + n}" for n in range(12)]

QUEUED_OPENER = ("⏸️ epic-queued: approved and waiting for room under the "
                 "admission limit")


# --------------------------------------------------------------------------- #
# the switch, the admission board and the fleet                                #
# --------------------------------------------------------------------------- #

def _switch(tmp_path, *, live: bool) -> str:
    doc = {
        "_readme": "a test's switch",
        "live": live,
        "arms": "never",
        "arms_why": "the test sets it",
        "decided": "2026-12-10 09:00 PT" if live else None,
        "decided_by": "the CEO" if live else None,
        "why": "the test turns it on" if live else None,
    }
    path = tmp_path / "auto-start.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    return str(path)


def _person_step(n: int) -> dict:
    """An open card in the person lane: one person-step to the count."""
    return {"identifier": f"DRE-{7000 + n}", "title": f"a person's step {n}",
            "state": {"name": admission.person_lanes()[0]},
            "labels": {"nodes": []}, "children": {"nodes": []}}


def _board(open_steps: int) -> list[dict]:
    return [_person_step(n) for n in range(open_steps)]


def _admission_line(open_steps: int) -> str:
    return admission.line(admission.count(_board(open_steps)), ADMISSION_CAP)


def _no_read(*_a, **_k):
    raise AssertionError("the admission board was read with the switch off")


class _Admission:
    """`admission.read` and `admission.load` answered from a board of
    `open_steps` person-steps against `ADMISSION_CAP`, or failing."""

    def __init__(self, open_steps: int | None, *, fail: BaseException | None = None):
        self.open_steps = open_steps
        self.fail = fail
        self.reads = 0

    def read(self):
        self.reads += 1
        if self.fail is not None:
            raise self.fail
        if self.open_steps is None:
            _no_read()
        return _board(self.open_steps)

    def load(self, path=None):
        return {"cap": ADMISSION_CAP, "decided": "2026-12-09 07:26 PT",
                "decided_by": "the CEO", "why": "the test's cap"}

    def patches(self, switch_path: str):
        return (patch.object(auto_start_switch, "SWITCH_PATH", switch_path),
                patch.object(admission, "read", side_effect=self.read),
                patch.object(admission, "load", side_effect=self.load))


def _in_motion(n: int) -> list[dict]:
    return [{"identifier": f"DRE-{1000 + k}", "state": {"name": IN_PROGRESS}}
            for k in range(n)]


def _approved(identifier: str, n: int, *, state=IN_PROGRESS,
              child_states=("Backlog", "Backlog")) -> dict:
    """An epic approved at minute `n`, with children in `child_states`."""
    at = f"2026-12-10T17:{n:02d}:00.000Z"
    return {
        "identifier": identifier, "title": f"[EPIC] bureau-pipeline: {identifier}",
        "priority": 3, "createdAt": "2026-12-01T00:00:00.000Z",
        "state": {"name": state},
        "history": {"nodes": [{"createdAt": "2026-12-09T00:00:00.000Z",
                               "toState": {"name": "Planning"}},
                              {"createdAt": at, "toState": {"name": IN_PROGRESS}}]},
        "children": {"nodes": [{"state": {"name": s}} for s in child_states]},
    }


class Fleet:
    """The fleet as `decide` reads it. `grows=False` is a burst: twelve plan
    runs in the same minute, each reading the board before any of them
    writes. `grows=True` reads each answer back, the way the next run sees
    it: a start is in motion, a queue is in the line."""

    def __init__(self, *, grows: bool, child_states=("Backlog", "Backlog")):
        self.grows = grows
        self.in_motion = _in_motion(IN_MOTION)
        self.waiting: list[dict] = []
        self.epics = {ident: _approved(ident, n, child_states=child_states)
                      for n, ident in enumerate(APPROVALS)}

    def fleet_state(self) -> dict:
        return {"cap": CAP, "count_rollup_parents": False,
                "in_motion": list(self.in_motion),
                "waiting": epic_cap.queue_order(list(self.waiting))}

    def read_epic(self, identifier: str) -> dict:
        return dict(self.epics[identifier])

    def answered(self, identifier: str, answer: str) -> None:
        if not self.grows:
            return
        if answer == "start":
            self.in_motion.append({"identifier": identifier,
                                   "state": {"name": IN_PROGRESS}})
        else:
            self.waiting.append({**self.epics[identifier],
                                 "state": {"name": GREEN_LIGHT}})


def _decide_all(fleet: Fleet, tmp_path, capsys, extra=()) -> list[tuple]:
    """Each approval through `epic_cap.py decide`, in turn: (exit, stdout,
    stderr, receipt or None)."""
    rows = []
    with patch.object(epic_cap, "fleet_state", side_effect=fleet.fleet_state), \
            patch.object(epic_cap, "read_epic", side_effect=fleet.read_epic):
        for patcher in extra:
            patcher.start()
        try:
            for ident in APPROVALS:
                receipt = tmp_path / f"{ident}.md"
                code = epic_cap.main(["decide", "--epic", ident,
                                      "--receipt-file", str(receipt)])
                out, err = capsys.readouterr()
                body = receipt.read_text(encoding="utf-8") if receipt.exists() else None
                rows.append((code, out, err, body))
                fleet.answered(ident, out.strip())
        finally:
            for patcher in reversed(extra):
                patcher.stop()
    return rows


def _decide_with_switch(tmp_path, capsys, *, live: bool, open_steps: int | None,
                        grows: bool, child_states=("Backlog", "Backlog"),
                        fail: BaseException | None = None):
    board = _Admission(open_steps, fail=fail)
    rows = _decide_all(Fleet(grows=grows, child_states=child_states), tmp_path,
                       capsys, extra=board.patches(_switch(tmp_path, live=live)))
    return rows, board


# --------------------------------------------------------------------------- #
# AC1 — a burst of approvals queues when the limit has no room                 #
# --------------------------------------------------------------------------- #

class TestABurstQueuesWhenTheLimitHasNoRoom:

    def test_twelve_approvals_each_queue_under_rule_5(self, tmp_path, capsys):
        rows, board = _decide_with_switch(tmp_path, capsys, live=True,
                                          open_steps=ADMISSION_CAP, grows=False)
        line = _admission_line(ADMISSION_CAP)
        assert "no room" in line
        assert board.reads == len(APPROVALS)
        for ident, (code, out, err, body) in zip(APPROVALS, rows):
            assert code == 0, err
            assert out == "queue\n", (ident, err)
            assert "epic-cap: queue — rule 5: " in err, err
            assert body is not None and body.startswith(QUEUED_OPENER), body
            assert line in body

    def test_the_rule_5_line_is_the_counts_then_the_admission_line(self, tmp_path,
                                                                   capsys):
        rows, _ = _decide_with_switch(tmp_path, capsys, live=True,
                                      open_steps=ADMISSION_CAP, grows=False)
        line = _admission_line(ADMISSION_CAP)
        _, _, err, body = rows[0]
        assert (f"epic-cap: queue — rule 5: {IN_MOTION} of {CAP} epics in motion "
                f"besides {APPROVALS[0]}, 0 waiting ahead, 10 slots free: the "
                f"admission limit has no room — {line}") in err, err
        assert body == epic_cap.admission_queued_receipt(1, 1, line)

    def test_read_back_in_turn_every_approval_still_queues(self, tmp_path, capsys):
        """The same twelve, each run seeing the ones before it in the line:
        each queues, in its place. Once ten wait ahead every free slot is owed
        to them, and rule 3, asked before rule 5, answers the last two."""
        rows, _ = _decide_with_switch(tmp_path, capsys, live=True,
                                      open_steps=ADMISSION_CAP + 3, grows=True)
        line = _admission_line(ADMISSION_CAP + 3)
        for k, (code, out, err, body) in enumerate(rows, start=1):
            assert (code, out) == (0, "queue\n"), err
            assert f"place {k} of {k}" in body
            assert "rule 5" in err if k <= 10 else "rule 3" in err, err
            # Whichever rule answered, the limit is what holds the epic: the
            # sweep starts nobody while it has no room, so the body names it
            # and never promises a start on the sweep's next pass.
            assert body == epic_cap.admission_queued_receipt(k, k, line), (k, body)
            assert "next pass" not in body


def _waiting(n: int) -> list[dict]:
    return [_approved(f"DRE-950{k}", k, state=GREEN_LIGHT) for k in range(n)]


NO_ROOM = (False, "admission: 70 open — 47 person-steps + 23 unproven epics; "
                  "cap 70; no room")


class TestTheBodyNamesTheLimitWhicheverRuleAnswered:
    """Rules 2 and 3 are asked before rule 5, and while the limit has no room
    the sweep starts nothing (`reconcile.start_queued_epics`). So the receipt
    follows the gate, not the rule that answered first: their own bodies
    promise a start the limit forbids."""

    def _receipt(self, in_motion: int, waiting: int, capsys):
        fleet = {"cap": CAP, "count_rollup_parents": False,
                 "in_motion": _in_motion(in_motion),
                 "waiting": epic_cap.queue_order(_waiting(waiting))}
        asked = _approved("DRE-9999", 30)
        answer = epic_cap.decision(fleet, "DRE-9999", asked, admission=NO_ROOM)
        err = capsys.readouterr().err
        return answer, err, epic_cap.receipt_for(fleet, "DRE-9999", asked,
                                                 admission=NO_ROOM)

    def test_rule_3_names_the_limit_not_a_free_slot(self, capsys):
        answer, err, body = self._receipt(IN_MOTION, CAP - IN_MOTION, capsys)
        assert answer == "queue" and "rule 3" in err, err
        assert body == epic_cap.admission_queued_receipt(11, 11, NO_ROOM[1])
        assert "A slot is free" not in body and "next pass" not in body

    def test_rule_2_names_the_limit(self, capsys):
        answer, err, body = self._receipt(CAP, 2, capsys)
        assert answer == "queue" and "rule 2" in err, err
        assert body == epic_cap.admission_queued_receipt(3, 3, NO_ROOM[1])
        assert NO_ROOM[1] in body

    @pytest.mark.parametrize("in_motion,waiting", [(CAP, 2), (IN_MOTION, 10)],
                             ids=["rule-2", "rule-3"])
    def test_with_room_or_the_switch_off_the_caps_own_body_stands(
            self, in_motion, waiting, capsys):
        fleet = {"cap": CAP, "count_rollup_parents": False,
                 "in_motion": _in_motion(in_motion),
                 "waiting": epic_cap.queue_order(_waiting(waiting))}
        asked = _approved("DRE-9999", 30)
        room = (True, "admission: 3 open — 3 person-steps + 0 unproven epics; "
                      "cap 70; room for 67")
        assert (epic_cap.receipt_for(fleet, "DRE-9999", asked, admission=room)
                == epic_cap.receipt_for(fleet, "DRE-9999", asked)
                == epic_cap.receipt_for(fleet, "DRE-9999", asked, admission=None))
        assert not epic_cap.receipt_for(fleet, "DRE-9999", asked).startswith(
            QUEUED_OPENER)


# --------------------------------------------------------------------------- #
# AC2 — under its cap the limit changes nothing                                #
# --------------------------------------------------------------------------- #

class TestUnderItsCapTheCapAloneAnswers:

    @pytest.mark.parametrize("grows", [False, True], ids=["burst", "in-turn"])
    def test_the_twelve_answer_exactly_as_the_cap_alone(self, tmp_path, capsys, grows):
        (tmp_path / "live").mkdir()
        live, board = _decide_with_switch(tmp_path / "live", capsys, live=True,
                                          open_steps=ADMISSION_CAP - 1, grows=grows)
        alone = _decide_all(Fleet(grows=grows), tmp_path, capsys)
        assert board.reads == len(APPROVALS)
        assert live == alone
        answers = [out.strip() for _, out, _, _ in alone]
        if grows:
            assert answers == ["start"] * 10 + ["queue"] * 2
        else:
            assert answers == ["start"] * 12
        assert not any("rule 5" in err for _, _, err, _ in live)


# --------------------------------------------------------------------------- #
# AC3 — the switch off reads no admission count                                #
# --------------------------------------------------------------------------- #

class TestTheSwitchOff:

    @pytest.mark.parametrize("grows", [False, True], ids=["burst", "in-turn"])
    def test_no_admission_read_and_todays_answers(self, tmp_path, capsys, grows):
        (tmp_path / "off").mkdir()
        off, board = _decide_with_switch(tmp_path / "off", capsys, live=False,
                                         open_steps=None, grows=grows,
                                         fail=AssertionError("read with the switch off"))
        today = _decide_all(Fleet(grows=grows), tmp_path, capsys)
        assert board.reads == 0
        assert [row[:2] for row in off] == [row[:2] for row in today]
        assert [row[3] for row in off] == [row[3] for row in today]
        if grows:
            # Rule 2's receipts, the cap's own, past the tenth start.
            assert off[-1][3] == epic_cap.queued_receipt(2, 2, CAP, CAP)

    def test_the_committed_switch_is_off_and_reads_nothing(self, capsys):
        with patch.object(admission, "read", side_effect=_no_read):
            assert auto_start_switch.gate() is None


# --------------------------------------------------------------------------- #
# AC4 — an epic that has run is never queued by the limit                      #
# --------------------------------------------------------------------------- #

def test_rule_1_starts_an_epic_with_a_child_in_a_start_lane(tmp_path, capsys):
    rows, board = _decide_with_switch(
        tmp_path, capsys, live=True, open_steps=ADMISSION_CAP, grows=False,
        child_states=(epic_cap.ACTIVATED_STATES[0], "Backlog"))
    # The limit was read, at its cap, and rule 1 answered before rule 5.
    assert board.reads == len(APPROVALS)
    for code, out, err, body in rows:
        assert (code, out) == (0, "start\n"), err
        assert "rule 1" in err
        assert body is None


# --------------------------------------------------------------------------- #
# AC5 — an admission read that fails holds the approval                        #
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("fail", [
    linear_ops.LinearError("linear error: HTTP 503"),
    OSError("the door timed out"),
    admission.AdmissionError("cannot read the admission cap"),
], ids=["linear", "os", "cap-file"])
def test_a_failed_admission_read_exits_3_with_the_unread_receipt(tmp_path, capsys,
                                                                 fail):
    board = _Admission(ADMISSION_CAP, fail=fail)
    fleet = Fleet(grows=False)
    receipt = tmp_path / "receipt.md"
    with patch.object(epic_cap, "fleet_state", side_effect=fleet.fleet_state), \
            patch.object(epic_cap, "read_epic", side_effect=fleet.read_epic):
        patchers = board.patches(_switch(tmp_path, live=True))
        for p in patchers:
            p.start()
        try:
            code = epic_cap.main(["decide", "--epic", APPROVALS[0],
                                  "--receipt-file", str(receipt)])
        finally:
            for p in reversed(patchers):
                p.stop()
    out, err = capsys.readouterr()
    assert code == 3
    assert out == ""
    assert str(fail) in err
    body = receipt.read_text(encoding="utf-8")
    assert body == epic_cap.admission_unread_receipt(str(fail))
    # The fleet's count was read; the admission count is the read that failed,
    # and the sweep starts nothing while it cannot be read.
    assert "count of epics in motion" not in body
    assert "next pass" not in body


# --------------------------------------------------------------------------- #
# AC8 — the two receipt bodies                                                 #
# --------------------------------------------------------------------------- #

def test_admission_queued_receipt_is_the_contracts_body():
    line = "admission: 70 open — 47 person-steps + 23 unproven epics; cap 70; no room"
    assert epic_cap.admission_queued_receipt(3, 7, line) == (
        "⏸️ epic-queued: approved and waiting for room under the admission limit "
        f"— place 3 of 7. {line}. The sweep starts it once open person-steps and "
        "unproven epics are back under the cap and a slot is free. The line runs "
        "in Priority order (Urgent, High, Medium, Low, oldest approval first). "
        "Change its Priority to move it up the line. Moving it to In Progress "
        "again neither starts it nor changes its place."
    )


def test_admission_unread_receipt_names_the_admission_read():
    body = epic_cap.admission_unread_receipt("linear  error:\n HTTP 503")
    assert body == (
        "⏸️ epic-queued: approved — but the admission limit's count of open "
        "person-steps and unproven epics could not be read (linear error: HTTP "
        "503). The epic waits in line, and the sweep starts it only once that "
        "count can be read again, the admission limit has room and a slot is "
        "free. Priority and first approval decide its place. Moving it to In "
        "Progress again neither starts it nor changes its place."
    )
    # The opener `queue_on_record` and `green_light_rows.py` read.
    assert epic_cap.queue_on_record(
        [{"body": body, "authored_by_pipeline": True,
          "created_at": "2026-12-10T18:00:00.000Z"}], "2026-12-10T17:00:00.000Z")


def test_auto_started_receipt_is_the_contracts_body():
    body = epic_cap.auto_started_receipt("the reason it held", 9, 15)
    assert body == (
        "▶️ epic-started: all five conditions of the automatic start held, so the "
        "sweep started this epic with no press — the reason it held. 9 of 15 epics "
        "are now in motion, this one included."
    )
    # The opener the replay and `start_on_record` read as the sweep's own start.
    assert epic_cap.start_on_record(
        [{"body": body, "authored_by_pipeline": True,
          "created_at": "2026-12-10T18:00:00.000Z"}], "2026-12-10T17:00:00.000Z")


# --------------------------------------------------------------------------- #
# AC6 — the sweep's start from the line                                        #
# --------------------------------------------------------------------------- #

@pytest.fixture(autouse=True)
def _fresh_pass():
    reconcile._write_failures.clear()
    reconcile._read_failures.clear()
    yield
    reconcile._write_failures.clear()
    reconcile._read_failures.clear()


class Line:
    """Two epics waiting in Green Light, 5 of 15 in motion, as the owner's
    sweep reads them; each move lands here."""

    def __init__(self):
        self.lanes = {"DRE-8001": GREEN_LIGHT, "DRE-8002": GREEN_LIGHT}
        self.advances: list[tuple] = []
        self.comments: list[tuple] = []

    def waiting(self) -> list[dict]:
        return epic_cap.queue_order([
            {**_approved(ident, n, state=GREEN_LIGHT)}
            for n, ident in enumerate(self.lanes) if self.lanes[ident] == GREEN_LIGHT])

    def fleet_state(self) -> dict:
        return {"cap": CAP, "count_rollup_parents": False,
                "in_motion": _in_motion(IN_MOTION), "waiting": self.waiting()}

    def get_issue(self, ident, **_kw):
        return {"identifier": ident, "state": {"name": self.lanes[ident]},
                "labels": {"nodes": [{"name": epic_cap.QUEUED_LABEL}]}}

    def advance(self, ident, to_state, from_states, *a, **kw):
        self.advances.append((ident, to_state))
        self.lanes[ident] = to_state

    def comment(self, ident, body, *a, **kw):
        self.comments.append((ident, body))

    def records(self, idents) -> dict:
        """The pass's epic record: no epic here carries a blockedBy relation,
        so the start's own-blocker gate (DRE-11776) releases each one."""
        return {i: {"identifier": i, "description": "",
                    "inverseRelations": {"nodes": []}, "history": {"nodes": []}}
                for i in idents}

    def start(self, board: _Admission, switch_path: str) -> None:
        with patch.object(reconcile, "REPO_SLUG", epic_cap.START_OWNER_SLUG), \
                patch.object(epic_cap, "waiting_line", side_effect=self.waiting), \
                patch.object(epic_cap, "fleet_state", side_effect=self.fleet_state), \
                patch.object(linear_ops, "get_issue", side_effect=self.get_issue), \
                patch.object(linear_ops, "comment_records", return_value=[]), \
                patch.object(reconcile, "card_state",
                             side_effect=lambda i: self.lanes[i]), \
                patch.object(linear_ops, "cmd_advance", side_effect=self.advance), \
                patch.object(linear_ops, "cmd_comment", side_effect=self.comment), \
                patch.object(reconcile, "epic_records", side_effect=self.records):
            patchers = board.patches(switch_path)
            for p in patchers:
                p.start()
            try:
                reconcile.start_queued_epics()
            finally:
                for p in reversed(patchers):
                    p.stop()


class TestStartQueuedEpics:

    def test_live_with_no_room_starts_nothing_and_says_so(self, tmp_path, capsys):
        line = Line()
        board = _Admission(ADMISSION_CAP)
        line.start(board, _switch(tmp_path, live=True))
        out = capsys.readouterr().out
        assert line.advances == [] and line.comments == []
        assert (f"epic-start: the admission limit has no room — "
                f"{_admission_line(ADMISSION_CAP)}; nothing started") in out
        assert board.reads == 1
        assert not reconcile._read_failures

    def test_live_with_room_starts_the_line_as_today(self, tmp_path, capsys):
        live, off = Line(), Line()
        board = _Admission(ADMISSION_CAP - 1)
        live.start(board, _switch(tmp_path, live=True))
        assert board.reads == 1
        live_out = capsys.readouterr().out
        (tmp_path / "off").mkdir()
        off.start(_Admission(None), _switch(tmp_path / "off", live=False))
        off_out = capsys.readouterr().out
        assert live.advances == [("DRE-8001", IN_PROGRESS), ("DRE-8002", IN_PROGRESS)]
        assert live.advances == off.advances
        assert live.comments == off.comments
        assert "epic-start: DRE-8001 started" in live_out
        assert live_out == off_out

    def test_off_makes_no_admission_read(self, tmp_path, capsys):
        line = Line()
        board = _Admission(None, fail=AssertionError("read with the switch off"))
        line.start(board, _switch(tmp_path, live=False))
        assert board.reads == 0
        assert line.advances == [("DRE-8001", IN_PROGRESS), ("DRE-8002", IN_PROGRESS)]
        assert not reconcile._read_failures

    def test_a_failed_admission_read_is_a_read_failure_and_starts_nothing(
            self, tmp_path, capsys):
        line = Line()
        line.start(_Admission(ADMISSION_CAP, fail=linear_ops.LinearError("HTTP 503")),
                   _switch(tmp_path, live=True))
        out, err = capsys.readouterr()
        assert line.advances == []
        assert len(reconcile._read_failures) == 1
        assert "HTTP 503" in reconcile._read_failures[0]
        assert "HTTP 503" in out + err


# --------------------------------------------------------------------------- #
# AC7 — the sweep's ask for an epic a blocker released                         #
# --------------------------------------------------------------------------- #

RELEASED, BLOCKER = "DRE-8500", "DRE-8400"
APPROVED_AT = "2026-12-10T17:00:00.000Z"


class Released:
    """`ask_cap_for_released_epic`'s reads and writes, for an approved epic
    the epic `BLOCKER` released, with 5 of 15 in motion and nobody waiting."""

    def __init__(self):
        self.writes: list[tuple] = []

    def record(self) -> dict:
        return {"identifier": RELEASED, "inverseRelations": {"nodes": [
            {"type": "blocks",
             "issue": {"identifier": BLOCKER, "state": {"name": "Done"}}}]}}

    def fleet_state(self) -> dict:
        return {"cap": CAP, "count_rollup_parents": False,
                "in_motion": _in_motion(IN_MOTION), "waiting": []}

    def ask(self, board: _Admission, switch_path: str):
        def label(ident, name):
            self.writes.append(("label", ident, name))

        def comment(ident, body, *a, **kw):
            self.writes.append(("comment", ident, body))

        def advance(ident, to_state, from_states, *a, **kw):
            self.writes.append(("advance", ident, to_state, from_states))

        with patch.object(reconcile, "epic_records",
                          side_effect=lambda ids: {RELEASED: self.record()}), \
                patch.object(epic_cap, "fleet_state", side_effect=self.fleet_state), \
                patch.object(epic_cap, "read_epic",
                             side_effect=lambda i: _approved(RELEASED, 0)), \
                patch.object(linear_ops, "add_label", side_effect=label), \
                patch.object(linear_ops, "cmd_comment", side_effect=comment), \
                patch.object(linear_ops, "cmd_advance", side_effect=advance):
            patchers = board.patches(switch_path)
            for p in patchers:
                p.start()
            try:
                return reconcile.ask_cap_for_released_epic(RELEASED, APPROVED_AT, [])
            finally:
                for p in reversed(patchers):
                    p.stop()


class TestAskCapForReleasedEpic:

    def test_live_with_no_room_queues_with_the_admission_receipt(self, tmp_path,
                                                                capsys):
        asked = Released()
        answer = asked.ask(_Admission(ADMISSION_CAP), _switch(tmp_path, live=True))
        err = capsys.readouterr().err
        assert answer == "queue"
        assert "rule 5" in err
        kinds = [w[0] for w in asked.writes]
        assert kinds == ["label", "comment", "advance"]
        assert asked.writes[0] == ("label", RELEASED, epic_cap.QUEUED_LABEL)
        body = asked.writes[1][2]
        assert body == pipeline_act.receipt(
            epic_cap.QUEUED_ACT,
            epic_cap.admission_queued_receipt(1, 1, _admission_line(ADMISSION_CAP)))
        assert asked.writes[2][:3] == ("advance", RELEASED, GREEN_LIGHT)
        assert not reconcile._write_failures and not reconcile._read_failures

    def test_live_with_room_starts_as_today(self, tmp_path, capsys):
        live, off = Released(), Released()
        board = _Admission(ADMISSION_CAP - 1)
        assert live.ask(board, _switch(tmp_path, live=True)) == "start"
        assert board.reads == 1
        (tmp_path / "off").mkdir()
        assert off.ask(_Admission(None), _switch(tmp_path / "off", live=False)) == "start"
        assert live.writes == off.writes

    def test_a_failed_admission_read_asks_nothing_this_pass(self, tmp_path, capsys):
        asked = Released()
        answer = asked.ask(_Admission(ADMISSION_CAP,
                                      fail=linear_ops.LinearError("HTTP 503")),
                           _switch(tmp_path, live=True))
        assert answer is None
        assert asked.writes == []
        assert len(reconcile._read_failures) == 1
        assert "HTTP 503" in reconcile._read_failures[0]
