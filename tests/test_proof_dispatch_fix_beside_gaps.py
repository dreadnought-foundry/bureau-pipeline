"""A spent proof record files the fix card for its failing rows beside gap
rows, and a hold on a branch record never cites a gate note (DRE-9606).

Before this card `proof_dispatch._rerun`, with both re-runs spent, filed the
DRE-7953 fix card only when EVERY unmet row was a plain `Not met.`
(`_plain_not_met`). One cause row, history row or wording-only row beside a
failing row — rows the gate closes with anyway (DRE-7952), or the critic may
accept — meant no fix card, and the card was held `the gate declined the
record twice after re-observation — needs an operator reading the gate's
declined note and the two re-run receipts`. `_branch_trigger` reused that
wording for a record no gate ever read (DRE-8451). DRE-8432 and DRE-8556
stood that way in Hand-work from 2026-11-02 and 2026-11-03.

Pinned here, through the dispatcher's real sweep, one card across passes
whose thread grows with every write — the fixture of
`tests/test_proof_dispatch_branch_record.py` and
`tests/test_proof_dispatch_branch_rearm.py`, at DRE-8432's head `7e06a0d`:

  * the contract: the four branch wordings, none naming the gate, read by
    `BUDGET_HOLDS`, `_FIX_SHIPPED`, `OPERATOR_NEEDS` and the lane skip;
  * DRE-8432's shape — one plain `Not met.`, one history row, two cause
    rows — re-run twice, then one fix card carrying only the plain row and
    the branch-worded hold on it;
  * a wording-only row beside a plain one: the same;
  * a waiting row, or a row no reader recognizes, beside a plain one: no
    fix card, and the spent hold;
  * DRE-8432's old gate-worded hold, marked at `7e06a0d` with no pull
    request open: read once under the new rule, never lifted by a note;
  * the same window with a waiting row: read once, then spared on the
    branch-worded hold it posts;
  * not live: `would:` lines and nothing written.

Run: cd bureau-pipeline && python3 -m pytest tests/test_proof_dispatch_fix_beside_gaps.py -v
"""

from __future__ import annotations

import os
import sys
from datetime import timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")

import linear_ops  # noqa: E402
import proof_dispatch  # noqa: E402
import proof_record  # noqa: E402
import proof_record_pr  # noqa: E402
from test_proof_dispatch import VIEWER, fake_voices  # noqa: E402
from test_proof_dispatch_branch_rearm import FILED, Rearm  # noqa: E402
from test_proof_dispatch_branch_record import (  # noqa: E402
    AFTER, BRANCH, CARD, DESCRIPTION, LANES, PLAIN, REPO, STAMPED, _lines,
    receipt_body,
)

#: DRE-8432's record branch head, the one its old hold is marked at.
HEAD = "7e06a0d" + "3" * 33
SHA7 = HEAD[:7]
BRANCH_RERUN = f"re-run of the record on its branch at {SHA7}"

PLAIN_CRITERION = "The receipt is posted once"
HISTORY = ("| The Sunday pass skipped the held cards | Not met. history: the window "
           "closed at 2026-10-19 09:00 PT — the pass had already run |")
CAUSE_ONE = ("| The console shows the receipt | Not observed. cause: misdescribed — "
             "the console has no receipt panel |")
CAUSE_TWO = ("| The email names the card | Not observed. cause: misdescribed — the "
             "email is a digest with no card names |")
WORDING = ('| The line names the card | Not met. wording-only: seen "DRE-8470 held" — '
           "differs: the line says held, not waiting |")
STRANGE = "| The badge renders | Not observed. the page would not load |"

#: The branch's spent hold, in the branch's wording (the contract).
BRANCH_SPENT = (proof_dispatch.BRANCH_EXHAUSTED_OBSERVED
                if hasattr(proof_dispatch, "BRANCH_EXHAUSTED_OBSERVED") else "?")
#: DRE-8432's old hold, marked at 7e06a0d, in the gate's wording.
OLD_HOLD = ("🔬 proof-waiting: the gate declined the record twice after "
            "re-observation — needs an operator reading the gate's declined note "
            "and the two re-run receipts — the record at 7e06a0d names no fix")
GATE_WORDS = ("the gate declined", "the gate's declined note")


def record_md(*rows: str) -> str:
    """The record of `test_proof_dispatch_branch_record`, met row and CEO's
    row around `rows`."""
    from test_proof_dispatch_branch_record import record_md as base
    return base(*rows)


def _card(monkeypatch, lane: str, text: str) -> Rearm:
    """A card whose first run left `text` on its branch at DRE-8432's head."""
    card = Rearm(monkeypatch, lane, text)
    card.github.head = HEAD
    card.github.heads = {HEAD: text}
    return card


def _re_run_twice(card: Rearm, capsys) -> None:
    for n in (1, 2):
        card.sweep(AFTER + timedelta(hours=n - 1))
        lines = _lines(capsys)
        assert card.fired[-1:] == [(CARD, BRANCH_RERUN)], lines
        assert card.receipts()[-1].count == f"re-run {n} of 2"


def _spend(card: Rearm, text: str) -> None:
    """Two re-runs spent, seeded: their receipts, then the waiting row's own
    time-only hold the dispatcher posted after the newest, then the run's
    record step reading the record again — its retiring note and the
    record's hold, through the real `decide`."""
    for n, hours in ((1, 0), (2, 1)):
        at = AFTER + timedelta(hours=hours)
        card.now = at
        card._post(CARD, receipt_body(at, BRANCH_RERUN, f"re-run {n} of 2"))
    read = proof_record.reading(text)
    waiting = proof_dispatch._waiting_rows(read.unmet)
    card.now = AFTER + timedelta(hours=1, minutes=40)
    card._hold(CARD, proof_dispatch._waiting_observed(waiting),
               proof_dispatch._not_before(max(stamp for _, _, stamp in waiting)))
    card.now = AFTER + timedelta(hours=1, minutes=50)
    proof_record_pr.decide(
        REPO, CARD, f"https://linear.app/x/issue/{CARD}", "PROOF: the Sunday report",
        gh=card.github.cli, comment=card._hold, now=card.now,
        voices=lambda ident: fake_voices(card.thread, VIEWER, card=ident),
        description=DESCRIPTION)
    card.github.reads = []


def _old_hold(card: Rearm, hours: float) -> None:
    card.now = AFTER + timedelta(hours=hours)
    card._post(CARD, OLD_HOLD)


def _new_holds(card: Rearm, count: int) -> list:
    return [b for b in card.bodies()[count:] if b.startswith(proof_record.HOLD_MARK)]


def _no_gate_words(card: Rearm, count: int) -> None:
    for line in _new_holds(card, count):
        for words in GATE_WORDS:
            assert words not in line, line


# --------------------------------------------------------------------------- #
# the contract                                                                 #
# --------------------------------------------------------------------------- #


def test_the_four_branch_wordings_are_the_contracts_and_name_no_gate():
    assert proof_dispatch.BRANCH_EXHAUSTED_OBSERVED == (
        "the record on its branch still holds back after two re-runs")
    assert proof_dispatch.BRANCH_EXHAUSTED_NEEDS == (
        "an operator reading the record on its branch and the two re-run receipts")
    assert proof_dispatch.BRANCH_UNANSWERED_OBSERVED == (
        "the re-run finished and the record on its branch still holds back at its head")
    assert proof_dispatch.BRANCH_UNANSWERED_NEEDS == (
        "an operator reading the record on its branch and the re-run's thread")
    for name in ("BRANCH_EXHAUSTED_OBSERVED", "BRANCH_EXHAUSTED_NEEDS",
                 "BRANCH_UNANSWERED_OBSERVED", "BRANCH_UNANSWERED_NEEDS"):
        assert "gate" not in getattr(proof_dispatch, name), name


def test_the_branch_trigger_holds_in_the_branch_wording():
    source = proof_dispatch.RecordSource(proof_dispatch.BRANCH_SOURCE, None, BRANCH,
                                         HEAD, "", None)
    trigger = proof_dispatch._Pass._branch_trigger(None, source)
    assert trigger.exhausted == (proof_dispatch.BRANCH_EXHAUSTED_OBSERVED,
                                 proof_dispatch.BRANCH_EXHAUSTED_NEEDS)
    assert trigger.unanswered == (proof_dispatch.BRANCH_UNANSWERED_OBSERVED,
                                  proof_dispatch.BRANCH_UNANSWERED_NEEDS)
    assert trigger.gate
    for words in GATE_WORDS:
        assert words not in " ".join(trigger.exhausted + trigger.unanswered)


def test_the_four_readers_read_the_branch_wording_as_the_same_hold():
    spent = linear_ops.proof_waiting_line(proof_dispatch.BRANCH_EXHAUSTED_OBSERVED,
                                          proof_dispatch.BRANCH_EXHAUSTED_NEEDS)
    # BUDGET_HOLDS, and the reader built on it.
    assert spent.startswith(proof_dispatch.BUDGET_HOLDS)
    assert proof_dispatch._past_budget_hold([spent]) == []
    # _FIX_SHIPPED, under either wording.
    found = proof_dispatch._FIX_SHIPPED.match(
        "🔬 proof-waiting: the record on its branch still holds back after two "
        "re-runs — needs DRE-1 shipped")
    assert found is not None and found.group(1) == "DRE-1"
    gate = proof_dispatch._FIX_SHIPPED.match(linear_ops.proof_waiting_line(
        proof_dispatch.GATE_EXHAUSTED_OBSERVED, "DRE-2 shipped"))
    assert gate is not None and gate.group(1) == "DRE-2"
    # OPERATOR_NEEDS, and so the sweep's alarm and the chase's own wordings.
    assert proof_dispatch.BRANCH_EXHAUSTED_NEEDS in proof_dispatch.OPERATOR_NEEDS
    assert proof_dispatch.BRANCH_UNANSWERED_NEEDS in proof_dispatch.OPERATOR_NEEDS
    unanswered = linear_ops.proof_waiting_line(proof_dispatch.BRANCH_UNANSWERED_OBSERVED,
                                               proof_dispatch.BRANCH_UNANSWERED_NEEDS)
    for line in (spent, unanswered):
        assert proof_dispatch._read_another_way(line), line
        assert not proof_dispatch._is_event_hold(line), line
    # _marked / _SPENT_AT, the lane skip.
    marked = spent + proof_dispatch.SPENT_AT.format(sha7=SHA7)
    assert proof_dispatch._marked({"comments": {"nodes": [{"body": marked}]}})
    assert proof_dispatch._SPENT_AT.search(marked).group(1) == SHA7


def test_the_plain_reader_leaves_gap_and_wording_rows_out():
    assert proof_dispatch._plain_not_met("Not met. two receipts were posted")
    for row in (HISTORY, CAUSE_ONE, WORDING, STRANGE, STAMPED):
        result = row.strip("| ").rsplit(" | ", 1)[1]
        assert not proof_dispatch._plain_not_met(result), result


# --------------------------------------------------------------------------- #
# DRE-8432's shape: a plain row beside gap rows gets its fix card              #
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("lane", LANES)
@pytest.mark.parametrize("beside", [(HISTORY, CAUSE_ONE, CAUSE_TWO), (WORDING,)],
                         ids=["dre-8432-gaps", "wording-only"])
def test_a_plain_row_beside_gap_or_wording_rows_files_one_fix_card_for_it(
        monkeypatch, capsys, lane, beside):
    text = record_md(PLAIN, *beside)
    card = _card(monkeypatch, lane, text)
    _re_run_twice(card, capsys)
    count = len(card.thread)

    tally = card.sweep(AFTER + timedelta(hours=2))
    lines = _lines(capsys)
    assert len(card.fired) == 2, lines
    assert len(card.filed) == 1, lines
    proof, _, url, rows, _, kind = card.filed[0]
    assert (proof, kind) == (CARD, "defect")
    assert rows == [(PLAIN_CRITERION, "defect")]
    assert BRANCH in url
    assert _new_holds(card, count) == [
        "🔬 proof-waiting: the record on its branch still holds back after two "
        f"re-runs — needs {FILED} shipped"]
    assert tally.held == 1, lines
    _no_gate_words(card, count)
    assert card.lifts() == []

    # A second pass files no second card and holds on the first.
    count = len(card.thread)
    card.sweep(AFTER + timedelta(hours=3))
    lines = _lines(capsys)
    assert len(card.filed) == 1 and len(card.fired) == 2, lines
    assert len(card.thread) == count, card.bodies()[count:]
    assert any(f"held until {FILED} ships" in line for line in lines), lines


# --------------------------------------------------------------------------- #
# a waiting row, or one no reader recognizes, beside it: the spent hold        #
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("lane", LANES)
def test_a_plain_row_beside_a_waiting_row_files_nothing_and_holds_spent(
        monkeypatch, capsys, lane):
    text = record_md(PLAIN, STAMPED)
    card = _card(monkeypatch, lane, text)
    _spend(card, text)
    count = len(card.thread)

    tally = card.sweep(AFTER + timedelta(hours=2))
    lines = _lines(capsys)
    assert card.filed == [] and card.fired == [], lines
    assert _new_holds(card, count) == [linear_ops.proof_waiting_line(
        BRANCH_SPENT, proof_dispatch.BRANCH_EXHAUSTED_NEEDS
        + proof_dispatch.SPENT_AT.format(sha7=SHA7))]
    assert tally.held == 1, lines
    _no_gate_words(card, count)


@pytest.mark.parametrize("lane", LANES)
def test_a_plain_row_beside_a_row_no_reader_recognizes_files_nothing(
        monkeypatch, capsys, lane):
    text = record_md(PLAIN, STRANGE)
    card = _card(monkeypatch, lane, text)
    _re_run_twice(card, capsys)
    count = len(card.thread)

    card.sweep(AFTER + timedelta(hours=2))
    lines = _lines(capsys)
    assert card.filed == [] and len(card.fired) == 2, lines
    assert _new_holds(card, count) == [linear_ops.proof_waiting_line(
        BRANCH_SPENT, proof_dispatch.BRANCH_EXHAUSTED_NEEDS
        + proof_dispatch.SPENT_AT.format(sha7=SHA7))]
    _no_gate_words(card, count)


# --------------------------------------------------------------------------- #
# DRE-8432's old gate-worded hold, marked at 7e06a0d                           #
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("lane", LANES)
def test_dre_8432s_old_hold_is_read_once_and_gets_its_fix_card(monkeypatch, capsys, lane):
    text = record_md(PLAIN, HISTORY, CAUSE_ONE, CAUSE_TWO)
    card = _card(monkeypatch, lane, text)
    _re_run_twice(card, capsys)
    _old_hold(card, 1.5)
    assert proof_dispatch._marked({"comments": {"nodes": [{"body": OLD_HOLD}]}})
    count = len(card.thread)

    # No pull request is open: the heads read lists none, and the branch is
    # still at 7e06a0d.
    card.sweep(AFTER + timedelta(hours=2), heads={})
    lines = _lines(capsys)
    assert len(card.filed) == 1, lines
    assert card.filed[0][3] == [(PLAIN_CRITERION, "defect")]
    assert _new_holds(card, count) == [
        "🔬 proof-waiting: the record on its branch still holds back after two "
        f"re-runs — needs {FILED} shipped"]
    assert card.lifts() == [], card.lifts()
    assert len(card.fired) == 2, lines
    assert OLD_HOLD in card.bodies()

    # The next pass files nothing more and holds on it.
    count = len(card.thread)
    card.sweep(AFTER + timedelta(hours=3), heads={})
    lines = _lines(capsys)
    assert len(card.filed) == 1 and len(card.fired) == 2, lines
    assert len(card.thread) == count, card.bodies()[count:]
    assert any(f"held until {FILED} ships" in line for line in lines), lines


def test_dre_8432s_old_hold_beside_a_waiting_row_is_read_once_then_spared(
        monkeypatch, capsys):
    text = record_md(PLAIN, STAMPED)
    card = _card(monkeypatch, "In Review", text)
    _spend(card, text)
    _old_hold(card, 1.9)
    count = len(card.thread)
    new = linear_ops.proof_waiting_line(
        BRANCH_SPENT, proof_dispatch.BRANCH_EXHAUSTED_NEEDS
        + proof_dispatch.SPENT_AT.format(sha7=SHA7))
    assert new == ("🔬 proof-waiting: the record on its branch still holds back after "
                   "two re-runs — needs an operator reading the record on its branch "
                   "and the two re-run receipts — the record at 7e06a0d names no fix")

    # Pass 1: not spared on the gate-worded hold — the record is read.
    card.reads = []
    tally = card.sweep(AFTER + timedelta(hours=2), heads={})
    lines = _lines(capsys)
    assert ("thread", CARD) in card.reads, lines
    assert any("/contents/" in path for path in card.github.reads), card.github.reads
    assert card.filed == [] and card.fired == [], lines
    assert _new_holds(card, count) == [new]
    assert tally.held == 1, lines
    assert OLD_HOLD in card.bodies()

    # Passes 2 and 3: the same head, nothing new — spared on the new hold.
    count = len(card.thread)
    for hours in (3, 4):
        card.reads = []
        card.github.reads = []
        tally = card.sweep(AFTER + timedelta(hours=hours), heads={})
        lines = _lines(capsys)
        assert ("thread", CARD) not in card.reads, lines
        assert ("record", CARD) not in card.reads, lines
        assert card.github.reads == [f"repos/{REPO}/git/ref/heads/{BRANCH}"], (
            card.github.reads)
        assert len(card.thread) == count, card.bodies()[count:]
        assert tally.held == 1, lines
        assert any(proof_dispatch.SPENT_NAMED in line and SHA7 in line
                   for line in lines), lines
        assert OLD_HOLD in card.bodies()


def test_a_gate_worded_hold_with_its_pull_request_open_is_still_spared(
        monkeypatch, capsys):
    """The gate's wording on a record whose pull request is open is the
    gate's own: the heads read lists its branch at the marked head, and the
    lane skip spares it as before — no thread read, no record read."""
    text = record_md(PLAIN, STAMPED)
    card = _card(monkeypatch, "In Review", text)
    _spend(card, text)
    _old_hold(card, 1.9)
    count = len(card.thread)
    card.reads = []
    tally = card.sweep(AFTER + timedelta(hours=2), heads={BRANCH: HEAD})
    lines = _lines(capsys)
    assert ("thread", CARD) not in card.reads and ("record", CARD) not in card.reads
    assert card.github.reads == [], card.github.reads
    assert len(card.thread) == count, card.bodies()[count:]
    assert tally.held == 1, lines
    assert any(proof_dispatch.SPENT_NAMED in line and OLD_HOLD[:60] in line
               for line in lines), lines


# --------------------------------------------------------------------------- #
# not live                                                                     #
# --------------------------------------------------------------------------- #


def test_not_live_the_fix_card_and_its_hold_are_would_lines(monkeypatch, capsys):
    text = record_md(PLAIN, HISTORY, CAUSE_ONE, CAUSE_TWO)
    card = _card(monkeypatch, "In Review", text)
    _re_run_twice(card, capsys)
    count = len(card.thread)
    card.sweep(AFTER + timedelta(hours=2), live=False)
    out = capsys.readouterr().out
    assert card.filed == []
    assert len(card.thread) == count, card.bodies()[count:]
    assert f"would: file a fix card for {CARD} — 1 row(s) not met" in out, out
    assert (f"would: hold {CARD} — {proof_dispatch.BRANCH_EXHAUSTED_OBSERVED}"
            in out), out
