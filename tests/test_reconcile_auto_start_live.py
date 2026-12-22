"""RED-first: with the switch live, the sweep starts an epic waiting in Green
Light with no press when all five conditions hold (DRE-10076).

`reconcile.start_auto_epics()` runs on the owner's pass, after
`start_queued_epics`, in the place the shadow runs while the switch is off. It
makes the shadow's reads once a pass (`_shadow_decisions`), decides only the
epics in Green Light that do not carry `epic-queued`, and for each epic
decided `start`: checks the fleet's cap again, re-reads the card fresh, moves
it, confirms the move, and only then posts the `epic-queue-started` receipt.
An epic decided `queue` or `ceo` is not written to at all.

The fake is the shadow suite's counting Linear (`test_reconcile_auto_start_shadow.Linear`),
with the four calls the live start makes beyond the shadow's reads answered
here: the fresh re-read, the move, the confirming `card_state` read and the
comment. A move takes the epic out of Green Light and puts it in motion, so a
later read of the fleet in the same pass sees it there.

Run: cd bureau-pipeline && python3 -m pytest tests/test_reconcile_auto_start_live.py -v
"""
from __future__ import annotations

import contextlib
import copy
import inspect
import json
import sys
from pathlib import Path
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import test_reconcile_auto_start_shadow as shadow  # noqa: E402
from test_reconcile_auto_start_shadow import (  # noqa: E402
    BEFORE,
    DELTA,
    OWNER,
    WRITES,
    Epic,
    Linear,
    _admission_line,
    _labels,
    _mandate_record,
    _world,  # noqa: F401 — the autouse fixture: the owner's slug, clean ledgers
)

import admission  # noqa: E402
import auto_start  # noqa: E402
import auto_start_switch  # noqa: E402
import bureau_read  # noqa: E402
import epic_cap  # noqa: E402
import linear_ops  # noqa: E402
import pipeline_act  # noqa: E402
import reconcile  # noqa: E402

#: The cap every test reads: `tests/conftest.py` points `epic_cap.CAP_PATH` at
#: a copy holding 15, whatever the committed file holds (DRE-11631).
CAP = 15
ADMISSION_CAP = admission.load()["cap"]


class LiveLinear(Linear):
    """The shadow's Linear, with the live start's four extra calls.

    `fresh` overrides what the fresh re-read answers for an epic (a lane, or
    `"labeled"` for a Green Light card carrying `epic-queued`); `stuck` names
    epics whose move does not take, so `card_state` still reads Green Light;
    `comment_fails` makes every comment raise."""

    def __init__(self, *args, fresh=None, stuck=(), comment_fails=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fresh = dict(fresh or {})
        self.stuck = set(stuck)
        self.comment_fails = comment_fails
        self.advanced: list[tuple] = []
        self.comments: list[tuple] = []
        self.lanes: dict[str, str] = {}
        self.calls: list[tuple] = []

    def _lane(self, ident):
        return self.lanes.get(ident, epic_cap.GREEN_LIGHT)

    def gql(self, query, variables=None, **kwargs):
        v = dict(variables or {})
        if "issue(id: $id) { state { name } }" in query:
            self.requests += 1
            self.calls.append(("card_state", v["id"]))
            return {"issue": {"state": {"name": self._lane(v["id"])}}}
        return super().gql(query, variables, **kwargs)

    def get_issue(self, ident, *, fresh=False):
        self.requests += 1
        self.calls.append(("get_issue", ident, fresh))
        epic = self.epics.get(ident)
        card = copy.deepcopy(epic.card) if epic else {
            "identifier": ident, "state": {"name": self._lane(ident)},
            "labels": _labels()}
        card["state"] = {"name": self._lane(ident)}
        said = self.fresh.get(ident)
        if said == "labeled":
            card["labels"] = _labels("repo:bureau-pipeline", epic_cap.QUEUED_LABEL)
        elif said:
            card["state"] = {"name": said}
        return card

    def cmd_advance(self, ident, to, expected_from=None, *a, **k):
        self.requests += 1
        self.calls.append(("cmd_advance", ident))
        self.advanced.append((ident, to, expected_from))
        if ident in self.stuck:
            return
        self.lanes[ident] = to
        epic = self.epics.pop(ident, None)
        self.moving[ident] = epic.initiative if epic else None

    def cmd_comment(self, ident, body, *a, **k):
        self.requests += 1
        self.calls.append(("cmd_comment", ident))
        if self.comment_fails:
            raise linear_ops.LinearError("the comment was refused")
        self.comments.append((ident, body))

    @contextlib.contextmanager
    def patched(self, *, live=True):
        with contextlib.ExitStack() as stack:
            enter = stack.enter_context
            enter(mock.patch.object(linear_ops, "gql", self.gql))
            enter(mock.patch.object(linear_ops, "requests_made", self.requests_made))
            enter(mock.patch.object(bureau_read, "mandates", self.door_mandates))
            enter(mock.patch.object(auto_start_switch, "live", lambda path=None: live))
            mine = {"get_issue": self.get_issue, "cmd_advance": self.cmd_advance,
                    "cmd_comment": self.cmd_comment}
            enter(mock.patch.object(linear_ops, "get_issue", self.get_issue))
            for name in WRITES:
                if name in mine:
                    enter(mock.patch.object(linear_ops, name, mine[name]))
                elif hasattr(linear_ops, name):
                    enter(mock.patch.object(linear_ops, name, side_effect=AssertionError(
                        f"the live start called linear_ops.{name}")))
            yield self


def _live(linear, capsys) -> list[str]:
    """One run of the live phase; its stdout lines."""
    capsys.readouterr()
    with linear.patched():
        reconcile.start_auto_epics()
    return capsys.readouterr().out.splitlines()


def _tagged(lines) -> list[str]:
    return [l for l in lines if l.startswith((auto_start.TAG, admission.TAG))]


def _epic_lines(lines) -> list[str]:
    return [l for l in lines if l.startswith(f"{auto_start.TAG} DRE-")]


def _summary(lines) -> str:
    (line,) = [l for l in lines if l.startswith(f"{auto_start.TAG} live — ")]
    return line


def _kept_act_epic(ident) -> Epic:
    epic = Epic(ident)
    epic.card["description"] = "An ordinary epic.\n\n**Kept act:** `github-secrets`\n"
    return epic


def _moving(n, start=200):
    return {f"DRE-{start + i}": None for i in range(n)}


def _person_steps(n) -> list[dict]:
    """`n` open person-steps: each counts once toward the admission limit."""
    return [{"identifier": f"DRE-{600 + i}", "title": "Do the thing by hand",
             "state": {"name": "Hand-work"}, "labels": _labels(),
             "parent": None, "children": {"nodes": []}} for i in range(n)]


# --------------------------------------------------------------------------- #
# the line composer                                                            #
# --------------------------------------------------------------------------- #

def test_live_line_composes_the_three_epic_lines():
    start = auto_start.Decision(auto_start.START, 0, "all-five", "why it holds")
    queue = auto_start.Decision(auto_start.QUEUE, 5, "admission-room", "no room")
    ceo = auto_start.Decision(auto_start.CEO, 2, "live-mandate", "no initiative")
    assert auto_start.live_line("DRE-1", start) == \
        "auto-start: DRE-1 started — all five hold: why it holds"
    assert auto_start.live_line("DRE-1", queue) == \
        "auto-start: DRE-1 waits (queued) — condition 5 admission-room: no room"
    assert auto_start.live_line("DRE-1", ceo) == \
        "auto-start: DRE-1 waits (left for the CEO) — condition 2 live-mandate: no initiative"
    with pytest.raises(ValueError):
        auto_start.live_line("DRE-1", auto_start.Decision("maybe", 0, "all-five", ""))


# --------------------------------------------------------------------------- #
# five epics, one line each, one move                                          #
# --------------------------------------------------------------------------- #

def test_five_epics_one_line_each_and_only_the_all_five_epic_is_moved(capsys):
    linear = LiveLinear([
        Epic("DRE-101", thread=shadow._passed(shadow.STRANGER)),  # condition 1
        Epic("DRE-102", initiative=None),                         # condition 2
        Epic("DRE-103", kids=6),                                  # condition 3: cards
        _kept_act_epic("DRE-104"),                                # condition 4
        Epic("DRE-105"),                                          # all five
    ])
    lines = _tagged(_live(linear, capsys))
    assert lines[0] == _admission_line()
    epics = _epic_lines(lines)
    assert len(epics) == 5
    by_ident = {l.split()[1]: l for l in epics}
    assert by_ident["DRE-101"].startswith(
        "auto-start: DRE-101 waits (left for the CEO) — condition 1 critics-passed: ")
    assert by_ident["DRE-102"].startswith(
        "auto-start: DRE-102 waits (left for the CEO) — condition 2 live-mandate: ")
    assert by_ident["DRE-103"].startswith(
        "auto-start: DRE-103 waits (left for the CEO) — condition 3 fits-mandate: "
        "6 cards counted")
    assert by_ident["DRE-104"].startswith(
        "auto-start: DRE-104 waits (left for the CEO) — condition 4 no-kept-act: ")
    assert by_ident["DRE-105"].startswith("auto-start: DRE-105 started — all five hold: ")
    assert [a[0] for a in linear.advanced] == ["DRE-105"]
    assert linear.advanced == [("DRE-105", epic_cap.IN_PROGRESS, epic_cap.GREEN_LIGHT)]
    written = {c[1] for c in linear.calls if c[0] in ("cmd_advance", "cmd_comment",
                                                      "get_issue", "card_state")}
    assert written == {"DRE-105"}
    assert [c[0] for c in linear.comments] == ["DRE-105"]
    assert _summary(lines) == (
        f"auto-start: live — 5 decided, 1 started, 0 queued, 4 left for the CEO; "
        f"1 of {CAP} in motion")
    assert lines.index(_summary(lines)) == len(lines) - 2
    assert lines[-1].startswith("auto-start: live read made ")
    assert reconcile._write_failures == [] and reconcile._read_failures == []


def test_the_receipt_is_the_started_act_with_the_auto_started_body(capsys):
    linear = LiveLinear([Epic("DRE-105")], moving=_moving(2))
    lines = _tagged(_live(linear, capsys))
    (line,) = _epic_lines(lines)
    reason = line.split(" — all five hold: ", 1)[1]
    assert linear.comments == [("DRE-105", pipeline_act.receipt(
        epic_cap.STARTED_ACT, epic_cap.auto_started_receipt(reason, 3, CAP)))]
    # The receipt follows the confirmed move, never precedes it.
    kinds = [c[0] for c in linear.calls]
    assert kinds.index("get_issue") < kinds.index("cmd_advance") \
        < kinds.index("card_state") < kinds.index("cmd_comment")
    assert ("get_issue", "DRE-105", True) in linear.calls


# --------------------------------------------------------------------------- #
# condition 5, and condition 3's slot half, each on its own                    #
# --------------------------------------------------------------------------- #

def test_condition_5_on_its_own_queues_and_moves_nothing(capsys):
    linear = LiveLinear([Epic("DRE-105")], board=_person_steps(ADMISSION_CAP))
    lines = _tagged(_live(linear, capsys))
    (line,) = _epic_lines(lines)
    assert line.startswith("auto-start: DRE-105 waits (queued) — condition 5 admission-room: ")
    assert linear.advanced == [] and linear.comments == []
    assert _summary(lines) == (
        f"auto-start: live — 1 decided, 0 started, 1 queued, 0 left for the CEO; "
        f"0 of {CAP} in motion")


def test_condition_3_slot_half_on_its_own_queues_and_moves_nothing(capsys):
    linear = LiveLinear([Epic("DRE-105")], moving={"DRE-201": DELTA, "DRE-202": DELTA},
                        mandates=[_mandate_record(DELTA, epics=2)])
    lines = _tagged(_live(linear, capsys))
    (line,) = _epic_lines(lines)
    assert line.startswith("auto-start: DRE-105 waits (queued) — condition 3 fits-mandate: "
                           "no slot for DeltaSolv MVP")
    assert linear.advanced == [] and linear.comments == []


# --------------------------------------------------------------------------- #
# the move, confirmed; the card, still waiting                                 #
# --------------------------------------------------------------------------- #

def test_a_move_card_state_does_not_confirm_posts_nothing_and_stops(capsys):
    linear = LiveLinear([Epic("DRE-105"), Epic("DRE-106")], stuck={"DRE-105"})
    lines = _tagged(_live(linear, capsys))
    assert "auto-start: DRE-105 did not move to In Progress — stopped this pass" in lines
    assert linear.comments == []
    assert [a[0] for a in linear.advanced] == ["DRE-105"]
    assert not any(l.startswith("auto-start: DRE-106") for l in lines)
    assert not any(l.startswith("auto-start: live — ") for l in lines)
    assert lines[-1].startswith("auto-start: live read made ")


@pytest.mark.parametrize("fresh, lane", [("In Progress", "In Progress"),
                                         ("labeled", "Green Light")])
def test_an_epic_no_longer_waiting_is_not_moved_and_the_pass_stops(fresh, lane, capsys):
    linear = LiveLinear([Epic("DRE-105"), Epic("DRE-106")], fresh={"DRE-105": fresh})
    lines = _tagged(_live(linear, capsys))
    assert f"auto-start: DRE-105 is no longer waiting ({lane}) — stopped this pass" in lines
    assert linear.advanced == [] and linear.comments == []
    assert not any(l.startswith("auto-start: DRE-106") for l in lines)
    assert not any(l.startswith("auto-start: live — ") for l in lines)


def test_a_failed_receipt_is_a_write_failure_and_stops_the_pass(capsys):
    linear = LiveLinear([Epic("DRE-105"), Epic("DRE-106")], comment_fails=True)
    _live(linear, capsys)
    assert [a[0] for a in linear.advanced] == ["DRE-105"]
    assert len(reconcile._write_failures) == 1
    assert "DRE-105" in reconcile._write_failures[0]


def test_a_queued_epic_is_not_decided_by_the_live_start(capsys):
    linear = LiveLinear([Epic("DRE-101", queued=True), Epic("DRE-105")])
    lines = _tagged(_live(linear, capsys))
    assert [l.split()[1] for l in _epic_lines(lines)] == ["DRE-105"]
    assert not any("DRE-101" in l for l in lines)
    assert [a[0] for a in linear.advanced] == ["DRE-105"]
    assert _summary(lines).startswith("auto-start: live — 1 decided, ")


def test_with_no_epic_to_decide_the_fleet_is_not_read(capsys):
    """DRE-10077: nobody waiting means the fleet is not counted — the queue's
    own rule (DRE-5152). Read for the summary alone it cost one Linear
    request on every owner pass and put the real-board sweep over its
    ceiling, so the summary says nobody is waiting instead."""
    linear = LiveLinear([Epic("DRE-101", queued=True)], moving=_moving(4))
    lines = _tagged(_live(linear, capsys))
    assert lines == [
        _admission_line(),
        "auto-start: live — nobody waiting in Green Light",
        f"auto-start: live read made {linear.requests - BEFORE} Linear request(s)",
    ]
    assert "fleet" not in linear.asked
    assert linear.advanced == [] and linear.comments == []


def test_with_an_epic_to_decide_the_fleet_is_read_once(capsys):
    """Handed to the decisions, so it is read once."""
    linear = LiveLinear([Epic("DRE-105")], moving=_moving(4))
    lines = _tagged(_live(linear, capsys))
    # one `epic_cap.fleet_state`: its in-motion read and its line read
    assert linear.asked.count("fleet") == 2
    assert _summary(lines).endswith(f"; 5 of {CAP} in motion")


# --------------------------------------------------------------------------- #
# the fleet never passes its cap                                               #
# --------------------------------------------------------------------------- #

def _count_starts(linear):
    return len([c for c in linear.calls if c[0] == "cmd_advance"])


def test_fourteen_in_motion_three_all_five_starts_one(capsys):
    linear = LiveLinear([Epic("DRE-105"), Epic("DRE-106"), Epic("DRE-107")],
                        moving=_moving(CAP - 1))
    lines = _tagged(_live(linear, capsys))
    epics = _epic_lines(lines)
    assert _count_starts(linear) == 1
    assert len([l for l in epics if " started — " in l]) == 1
    assert len([l for l in epics if " waits (queued) — " in l]) == 2
    assert _summary(lines).endswith(f"; {CAP} of {CAP} in motion")


def test_fifteen_in_motion_starts_none(capsys):
    linear = LiveLinear([Epic("DRE-105"), Epic("DRE-106"), Epic("DRE-107")],
                        moving=_moving(CAP))
    lines = _tagged(_live(linear, capsys))
    assert _count_starts(linear) == 0
    assert len([l for l in _epic_lines(lines) if " waits (queued) — " in l]) == 3
    assert _summary(lines).endswith(f"; {CAP} of {CAP} in motion")


def test_the_cap_floor_holds_whatever_the_decision_says(capsys):
    """The floor is the sweep's own: with `decide` answering start for every
    epic, 14 in motion still starts exactly one."""
    always = auto_start.Decision(auto_start.START, 0, "all-five", "forced")
    linear = LiveLinear([Epic("DRE-105"), Epic("DRE-106"), Epic("DRE-107")],
                        moving=_moving(CAP - 1))
    with mock.patch.object(auto_start, "decide", lambda inputs: always):
        lines = _tagged(_live(linear, capsys))
    assert _count_starts(linear) == 1
    floor = [l for l in _epic_lines(lines) if " waits (queued) — " in l]
    assert len(floor) == 2
    for line in floor:
        assert line.endswith(" waits (queued) — condition 3 fits-mandate: the fleet is at "
                             f"its cap of {CAP} epics in motion")
    assert _summary(lines) == (
        f"auto-start: live — 3 decided, 1 started, 2 queued, 0 left for the CEO; "
        f"{CAP} of {CAP} in motion")


def test_the_line_then_the_automatic_start_ends_at_fifteen_never_sixteen(capsys):
    """One pass: `start_queued_epics` then `start_auto_epics`, with 13 in
    motion, one epic in the queued line and three all-five epics."""
    linear = LiveLinear([Epic("DRE-100", queued=True), Epic("DRE-105"),
                         Epic("DRE-106"), Epic("DRE-107")],
                        moving=_moving(CAP - 2),
                        mandates=[_mandate_record(DELTA, epics=5)])
    capsys.readouterr()
    # `tests/conftest.py` answers the line empty for every suite; this one
    # reads it through the fake, as the sweep would.
    with linear.patched(), \
            mock.patch.object(epic_cap, "waiting_line", lambda: epic_cap._waiting()[0]):
        reconcile.start_queued_epics()
        reconcile.start_auto_epics()
    lines = capsys.readouterr().out.splitlines()
    assert [a[0] for a in linear.advanced][0] == "DRE-100", lines
    assert "epic-start: DRE-100 started (was 1 of 1 in line; 14 of 15 in motion)" in lines
    assert _count_starts(linear) == 2
    assert len(linear.moving) == CAP
    assert _summary(lines).endswith(f"; {CAP} of {CAP} in motion")


# --------------------------------------------------------------------------- #
# a failed read                                                                #
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("read", ["green-light", "threads", "viewer", "children",
                                  "fleet", "initiatives", "mandates", "admission"])
def test_a_failed_read_prints_the_skipped_line_and_no_epic_line(read, capsys):
    linear = LiveLinear([Epic("DRE-105"), Epic("DRE-106")], moving={"DRE-201": DELTA},
                        fail=read)
    lines = _tagged(_live(linear, capsys))
    assert _epic_lines(lines) == []
    (skipped,) = [l for l in lines if l.startswith("auto-start: live skipped — ")]
    assert skipped.endswith("; nothing started this pass")
    assert f"the {read} read was refused" in skipped
    assert linear.advanced == [] and linear.comments == []
    assert lines[-1].startswith("auto-start: live read made ")
    assert reconcile._write_failures == []


# --------------------------------------------------------------------------- #
# the request count                                                            #
# --------------------------------------------------------------------------- #

def test_the_last_line_is_the_requests_the_phase_made(capsys):
    linear = LiveLinear([Epic("DRE-105"), Epic("DRE-106", initiative=None)],
                        moving={"DRE-201": DELTA})
    lines = _tagged(_live(linear, capsys))
    made = linear.requests - BEFORE
    # the shadow's nine Linear reads (its mandates read is the door's, no
    # Linear request: DRE-10263), the three reads of DRE-105's epic record its
    # own-blocker gate asks (DRE-11776: its card, its lane moves, its
    # children), then the fresh re-read, the move, the confirming read and
    # the receipt for DRE-105
    assert "mandates" in linear.asked
    assert made == len([a for a in linear.asked if a != "mandates"]) + 4 == 16
    assert lines[-1] == f"auto-start: live read made {made} Linear request(s)"


# --------------------------------------------------------------------------- #
# where it runs                                                                #
# --------------------------------------------------------------------------- #

def test_the_sweep_runs_it_in_the_shadows_place_only_when_the_switch_is_live():
    source = inspect.getsource(reconcile.main)
    full = source[source.index("nudges = 0"):]
    start = full.index('_phase("start_queued_epics")')
    live = full.index('_phase("start_auto_epics")')
    carry = full.index('_phase("carry_epics_out_of_todo")')
    assert start < live < carry
    assert "auto_start_switch.live()" in full[start:carry]
    close_only = source[source.index("if close_only:"):source.index("nudges = 0")]
    assert "start_auto_epics" not in close_only


def _order(capsys, monkeypatch, *, live):
    order = []
    board = shadow.Board([], in_motion=0)
    with mock.patch.object(reconcile, "start_queued_epics",
                           side_effect=lambda *a, **k: order.append("start")), \
            mock.patch.object(reconcile, "shadow_auto_start",
                              side_effect=lambda *a, **k: order.append("shadow")), \
            mock.patch.object(reconcile, "start_auto_epics",
                              side_effect=lambda *a, **k: order.append("live")), \
            mock.patch.object(auto_start_switch, "live", lambda path=None: live), \
            shadow._main_world(board):
        try:
            reconcile.main()
        except SystemExit:
            pass
    capsys.readouterr()
    return order


def test_live_the_owners_pass_runs_the_start_not_the_shadow(capsys, monkeypatch):
    assert _order(capsys, monkeypatch, live=True) == ["start", "live"]


def test_off_the_owners_pass_runs_the_shadow_not_the_start(capsys, monkeypatch):
    assert _order(capsys, monkeypatch, live=False) == ["start", "shadow"]


def test_another_repos_pass_runs_neither(capsys, monkeypatch):
    monkeypatch.setattr(reconcile, "REPO_SLUG", "atlas")
    monkeypatch.setattr(reconcile, "REPO", "dreadnought-foundry/atlas")
    assert _order(capsys, monkeypatch, live=True) == ["start"]


def test_the_phase_itself_reads_nothing_off_the_owners_pass(capsys, monkeypatch):
    monkeypatch.setattr(reconcile, "REPO_SLUG", "atlas")
    linear = LiveLinear([Epic("DRE-105")])
    lines = _live(linear, capsys)
    assert linear.asked == [] and _tagged(lines) == []


def test_the_off_rail_list_holds_the_live_start():
    assert "start_auto_epics" in reconcile.OFF_RAIL_SKIPPED
    assert "shadow_auto_start" not in reconcile.OFF_RAIL_SKIPPED


# --------------------------------------------------------------------------- #
# the declarations                                                             #
# --------------------------------------------------------------------------- #

def test_the_started_act_names_the_automatic_start_as_its_second_cause():
    doc = json.loads((ROOT / "config" / "pipeline-acts.json").read_text(encoding="utf-8"))
    (row,) = [a for a in doc["acts"] if a["name"] == epic_cap.STARTED_ACT]
    assert "A slot under the epic cap opened" in row["means"]
    assert "all five conditions of the automatic start" in row["means"]


def test_proof_reach_names_the_live_lines():
    doc = json.loads((ROOT / "config" / "proof-reach.json").read_text(encoding="utf-8"))
    (row,) = [e for e in doc["log_lines"] if e["tag"] == "auto-start:"]
    for text in ("start_auto_epics", "auto-start: DRE-N started — all five hold: <reason>",
                 "auto-start: DRE-N is no longer waiting (<lane>) — stopped this pass",
                 "auto-start: DRE-N did not move to In Progress — stopped this pass",
                 "auto-start: live — <n> decided, <s> started, <q> queued, "
                 "<c> left for the CEO; <m> of <cap> in motion",
                 "auto-start: live — nobody waiting in Green Light",
                 "auto-start: live read made <n> Linear request(s)"):
        assert text in row["when"], text
