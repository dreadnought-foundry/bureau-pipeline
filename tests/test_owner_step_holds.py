"""RED-first (DRE-13771): two starts that go by a card's declared lines.

A plan the sweep started by itself and the cap sent back to the line is read
again before the line starts it. A plan the owner approved starts as it did.
An urgent bug card that declares a step for the owner is not
started by the sweep: it is said once on the card, and on every pass in the
log. Nothing here is a real card.

Run: python3 -m pytest tests/test_owner_step_holds.py -v
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "tests")]

import auto_start  # noqa: E402
import epic_cap  # noqa: E402
import plan_ceo_steps  # noqa: E402
import promotion_wait  # noqa: E402
import reconcile  # noqa: E402
import test_auto_start as world  # noqa: E402
import test_bug_level_promotion as bugs  # noqa: E402
import test_epic_cap_sweep as line  # noqa: E402
import test_reconcile_auto_start_live as live  # noqa: E402
from test_auto_start_declared_lines import decide  # noqa: E402
from test_epic_cap_sweep import _pin  # noqa: E402,F401 — the owner's pass, clean ledgers

WORDS = "blue lantern"


# --- the line ---------------------------------------------------------------------

def by_itself(minutes_ago=30, *, pipeline=True, bug=False):
    compose = epic_cap.bug_started_receipt if bug else epic_cap.auto_started_receipt
    return line._row(line.pipeline_act.receipt(
        epic_cap.STARTED_ACT, compose("Loops's mandate; 2 cards", 15, 15)),
        minutes_ago, pipeline=pipeline)


def queued_again(minutes_ago=20):
    return line._row(epic_cap.queued_receipt(1, 1, 15, 15), minutes_ago)


def start(threads, answer=None, monkeypatch=None, epics=("DRE-101",), **board_kw):
    """The line's pass over `epics`. `answer` is what the automatic start
    decides, or an exception it raises; the epics it was asked about."""
    asked = []

    def decide(green, count, cap, *, fleet=None):
        asked.extend(card["identifier"] for card in green)
        if isinstance(answer, Exception):
            raise answer
        return [(card["identifier"], answer) for card in green]

    monkeypatch.setattr(reconcile, "_shadow_decisions", decide)
    monkeypatch.setattr(reconcile.admission, "read", lambda: [])
    board = line.Board([line._epic(e, priority=n + 1) for n, e in enumerate(epics)],
                       in_motion=14, threads=threads, **board_kw)
    return board, line._start(board), asked


START = auto_start.Decision(auto_start.START, 0, "all-five", "all hold")
LEFT = auto_start.Decision(auto_start.CEO, 4, "no-kept-act",
                           "DRE-602 declares a step for the CEO (CEO sign-in)")
WAIT = auto_start.Decision(auto_start.QUEUE, 3, "fits-mandate", "no slot")


@pytest.mark.parametrize("bug", [False, True])
def test_a_plan_that_started_by_itself_is_read_again(bug, monkeypatch):
    threads = {"DRE-101": [by_itself(bug=bug), queued_again()]}
    _, moved, asked = start(threads, START, monkeypatch)
    assert asked == ["DRE-101"] and moved == ["DRE-101"]


def test_one_that_now_names_a_step_goes_back_to_the_owner(monkeypatch, capsys):
    threads = {"DRE-101": [by_itself(), queued_again()]}
    board, moved, _ = start(threads, LEFT, monkeypatch, epics=("DRE-101", "DRE-102"))
    assert moved == ["DRE-102"], "the next in line takes the slot"
    assert not line._queued(board.epics["DRE-101"]), "it waits for the owner, not in the line"
    assert board.epics["DRE-101"]["state"]["name"] == line.GREEN_LIGHT
    said = [s for s in capsys.readouterr().out.splitlines() if "DRE-101" in s]
    assert len(said) == 1 and LEFT.reason in said[0] and "left for the CEO" in said[0]
    (_, ident, note), = [c for c in board.named("cmd_comment") if c[1] == "DRE-101"]
    assert "no longer in line" in note and line.GREEN_LIGHT in note and "sign-in" not in note


def test_the_note_on_a_plan_that_left_the_line_is_no_step_of_its_own(monkeypatch):
    """The automatic start reads the plan's thread, this note included."""
    note = world._node(line.pipeline_act.receipt(epic_cap.LEFT_ACT, epic_cap.left_the_line_receipt()),
                       "2026-12-08T08:30:00.000Z")
    assert decide(comments=world._records([*world._passed_nodes(), note])).answer == "start"


def refuse():
    raise line.linear_ops.LinearError("no")


def test_a_label_that_does_not_come_off_is_not_said_as_done(monkeypatch):
    board = line.Board([line._epic("DRE-101")], in_motion=14,
                       threads={"DRE-101": [by_itself(), queued_again()]})
    monkeypatch.setattr(board, "remove_label", lambda *_a: refuse())
    monkeypatch.setattr(reconcile, "_line_decision", lambda epic, fleet: LEFT)
    assert line._start(board) == [] and board.named("cmd_comment") == []
    assert reconcile._write_failures


def test_one_with_no_room_under_its_mandate_keeps_its_place(monkeypatch):
    threads = {"DRE-101": [by_itself(), queued_again()]}
    board, moved, _ = start(threads, WAIT, monkeypatch, epics=("DRE-101", "DRE-102"))
    assert moved == ["DRE-102"] and line._queued(board.epics["DRE-101"])


@pytest.mark.parametrize("thread", [
    [], [queued_again()], [line._started(40), queued_again()],
    [by_itself(pipeline=False), queued_again()],
], ids=["empty", "approved", "started-from-the-line", "written-by-a-person"])
def test_a_plan_the_owner_approved_starts_as_it_did(thread, monkeypatch):
    _, moved, asked = start({"DRE-101": thread}, LEFT, monkeypatch)
    assert moved == ["DRE-101"] and asked == []


def test_a_later_start_from_the_line_does_not_hide_where_it_came_from(monkeypatch):
    threads = {"DRE-101": [by_itself(60), queued_again(50), line._started(40), queued_again()]}
    _, moved, asked = start(threads, LEFT, monkeypatch)
    assert asked == ["DRE-101"] and moved == []


def test_a_reading_that_fails_starts_nothing(monkeypatch):
    threads = {"DRE-101": [by_itself(), queued_again()]}
    failed = reconcile._ShadowReadFailed("whole threads", line.linear_ops.LinearError("no"))
    board, moved, _ = start(threads, failed, monkeypatch, epics=("DRE-101", "DRE-102"))
    assert moved == [] and board.writes() == []
    assert reconcile._read_failures


def test_a_thread_that_cannot_be_read_starts_nothing(monkeypatch):
    board = line.Board([line._epic("DRE-101")], in_motion=14)
    board.raise_on["comment_records"] = line.linear_ops.LinearError("no")
    assert line._start(board) == [] and board.writes() == []
    assert reconcile._read_failures


@pytest.mark.parametrize("described, moved, left", [
    ("The plan.", ["DRE-100"], []),
    (f"The plan.\n\n{plan_ceo_steps.SIGN_IN} {WORDS}\n", [], ["DRE-100"]),
], ids=["ordinary", "names-a-step"])
def test_the_second_reading_is_the_automatic_starts_own(described, moved, left, monkeypatch, capsys):
    """Nothing about the decision is stood in for: the whole reading runs."""
    epic = live.Epic("DRE-100", queued=True)
    epic.card["description"] = described
    linear = live.LiveLinear([epic], moving=live._moving(live.CAP - 2),
                             mandates=[live._mandate_record(live.DELTA, epics=5)])
    off = []
    with linear.patched():
        monkeypatch.setattr(epic_cap, "waiting_line", lambda: epic_cap._waiting()[0])
        monkeypatch.setattr(line.linear_ops, "comment_records",
                            lambda ident, whole_thread=False: [by_itself(), queued_again()])
        monkeypatch.setattr(line.linear_ops, "remove_label", lambda ident, name: off.append(ident))
        reconcile.start_queued_epics()
    assert [a[0] for a in linear.advanced] == moved and off == left
    assert "lantern" not in capsys.readouterr().out


# --- the urgent bug ----------------------------------------------------------------

STEP = f"Fix it.\n\n{plan_ceo_steps.SIGN_IN} {WORDS}\n"
SAYS = "owner-step-waits: "


@pytest.fixture
def notes(monkeypatch):
    posted = []
    monkeypatch.setattr(reconcile, "REPO_SLUG", "agent-bureau")
    monkeypatch.setattr(reconcile, "_surface_once",
                        lambda ident, tag, body: posted.append((ident, tag, body)))
    return posted


@pytest.mark.parametrize("active", [0, reconcile.MAX_WIP], ids=["room", "full"])
@pytest.mark.parametrize("description", [STEP, bugs.KEPT], ids=["sign-in", "kept-act"])
def test_an_urgent_bug_with_a_step_is_not_started(active, description, notes, capsys):
    cards = [bugs._bug("DRE-901", "P0", description=description), bugs._bug("DRE-902", "P1")]
    assert bugs._sweep(cards, active_count=active) == ["DRE-902"]
    said = [s for s in capsys.readouterr().out.splitlines() if s.startswith(SAYS)]
    assert len(said) == 1 and said[0].startswith(f"{SAYS}DRE-901 ")
    assert "lantern" not in said[0]
    key = promotion_wait.key(promotion_wait.OWNER_STEP)
    assert [(ident, tag) for ident, tag, _ in notes] == [("DRE-901", key)]
    body = notes[0][2]
    assert body.startswith(key) and "In Progress" in body and "lantern" not in body


CRITERION = ("Fix it.\n\n## Acceptance criteria\n\n- [ ] It works.\n"
             f"- [ ] needs the CEO's press: {WORDS}\n")


@pytest.mark.parametrize("description", [STEP, bugs.KEPT, CRITERION],
                         ids=["sign-in", "kept-act", "criterion"])
@pytest.mark.parametrize("level", ["P0", "P1"])
@pytest.mark.parametrize("doubt", ["no-viewer", "no-receipt", "a-strangers-receipt", "another-level"])
def test_a_bug_whose_level_is_in_doubt_waits_too(doubt, level, description, notes, capsys):
    """The label is enough to wait. Only the skip needs the level confirmed."""
    receipts = {"no-receipt": [], "a-strangers-receipt": [bugs._receipt(level, by=bugs.SOMEONE)],
                "another-level": [bugs._receipt("P3")]}.get(doubt, [bugs._receipt(level)])
    card = bugs._card("DRE-901", bug=True, label=level, receipts=receipts, description=description)
    fails = line.linear_ops.LinearError("no") if doubt == "no-viewer" else None
    assert bugs._sweep([card], active_count=0, viewer_fails=fails) == []
    assert f"{SAYS}DRE-901 {level} " in capsys.readouterr().out
    assert [ident for ident, _, _ in notes] == ["DRE-901"]


def test_a_bug_with_two_levels_waits_when_one_is_urgent(notes):
    card = bugs._bug("DRE-901", "P3", description=STEP)
    card["labels"]["nodes"].append({"name": bugs.bug_level.LEVEL_LABEL["P1"]})
    assert bugs._sweep([card], active_count=0) == []


def test_an_ordinary_bug_whose_level_is_in_doubt_goes_on(notes, capsys):
    card = bugs._card("DRE-901", bug=True, label="P0")
    assert bugs._sweep([card], active_count=0) == ["DRE-901"]
    assert SAYS not in capsys.readouterr().out and notes == []


def test_the_note_on_the_bug_says_what_comes_next():
    note = promotion_wait.notice(promotion_wait.OWNER_STEP, "DRE-901")
    assert note.endswith("the step being settled. Next, move the card to In Progress.")


@pytest.mark.parametrize("card", [
    lambda: bugs._bug("DRE-901", "P2", description=STEP),
    lambda: bugs._card("DRE-901", 1, description=STEP),
], ids=["first", "second"])
def test_the_sweep_goes_on_as_before(card, notes, capsys):
    assert bugs._sweep([card()], active_count=0) == ["DRE-901"]
    assert SAYS not in capsys.readouterr().out and notes == []


def test_the_log_stays_as_before(notes, capsys):
    card = bugs._bug("DRE-901", "P0", description=STEP, parent=("DRE-77", "In Progress"))
    bugs._sweep([card], active_count=0)
    assert SAYS not in capsys.readouterr().out


def test_the_sweep_and_its_log_stay_as_before(notes, capsys):
    card = bugs._bug("DRE-901", "P0", description="Fix it.\n\n```machine-steps\n[]\n```\n")
    assert bugs._sweep([card], active_count=0) == ["DRE-901"]
    assert SAYS not in capsys.readouterr().out and notes == []


@pytest.mark.parametrize("who", [bugs.FLEET, bugs.SOMEONE], ids=["the-fleet", "a-person"])
@pytest.mark.parametrize("words", ["Approved, go ahead.", "▶️ In Progress", "**CEO:** yes, build it."])
def test_nobodys_words_or_earlier_move_starts_it(who, words, notes, capsys):
    """The sweep takes no comment and no move for the owner's answer: a card
    somebody moved on and that came back to the queue waits as it did."""
    card = bugs._bug("DRE-901", "P0", description=STEP)
    card["comments"]["nodes"].insert(0, {
        "body": words, "createdAt": "2026-12-01T12:00:00.000Z", "user": {"id": who}})
    card["history"] = {"nodes": [
        {"createdAt": "2026-12-01T12:01:00.000Z", "actor": {"id": who},
         "fromState": {"name": "Queued"}, "toState": {"name": "In Progress"}},
        {"createdAt": "2026-12-01T12:02:00.000Z", "actor": {"id": who},
         "fromState": {"name": "In Progress"}, "toState": {"name": "Queued"}}]}
    assert bugs._sweep([card], active_count=0) == []
    assert f"{SAYS}DRE-901 " in capsys.readouterr().out
