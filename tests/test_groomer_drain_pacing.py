"""RED-first: the groom drain moves cards into Planning in paced groups read
from config, not all in the same second (DRE-10530).

On 2026-12-13 a 14-card DeltaSolv drain started 14 plan runs within ten
seconds, and every one-off critic in that burst (10 of 10) was refused by the
model before it read a word. Now:

  * `config/drain-pacing.json` holds `at_once`, `gap_seconds` and
    `max_wait_seconds`, read relative to the script's own repository root by
    `groomer.drain_pacing()`, with a fallback at the shipped pace;
  * every row of `plan["moving"]` — the batch, the additions and the
    accepted rewrites — is moved in groups of `at_once`, with a wait between
    groups and the waiting capped at `max_wait_seconds`;
  * a drain stopped partway, by a raised KeyboardInterrupt or by SIGINT or
    SIGTERM, writes one `stopped partway` refusal naming what moved, what may
    have and what is still in the lane;
  * a rewrite whose draft an earlier stopped drain already wrote is moved by
    the next drain, not refused;
  * the Groom step forwards the runner's signals to the drain, and a test runs
    the step's own `run:` script under `bash -e` to show it.

Every drain this file drives is passed its own recording `sleep`, so
`tests/conftest.py`'s `_no_drain_pace_wait` never hides a wait it asserts.

Run: cd bureau-pipeline && python3 -m pytest tests/test_groomer_drain_pacing.py -v
"""
from __future__ import annotations

import ast
import inspect
import json
import math
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")

import groomer  # noqa: E402

from test_groomer import NOW, judged  # noqa: E402
from test_groomer_population import CYCLES, card  # noqa: E402
from test_groomer_rewrite_drain import (  # noqa: E402
    PROPOSAL_CARD, FakeOps as _RewriteOps, _accept, _body, _decision, _draft,
    _draft_comment, _thread)
from test_groomer_two_lists import answer_for, lane  # noqa: E402

CONFIG = ROOT / "config" / "drain-pacing.json"
WORKFLOW = ROOT / ".github" / "workflows" / "groomer.yml"
CONFTEST = ROOT / "tests" / "conftest.py"

REWRITES = ("DRE-901", "DRE-902")
ADDITIONS = ("DRE-950", "DRE-951")
REFUSED_WHY = "no draft of the pipeline's own for the card's current body"
REFUSED_LINE = f"{groomer.MARK} {groomer.DRAIN_REFUSED_TAG}:"
DRAINED_LINE = f"{groomer.MARK} {groomer.DRAINED_TAG}:"
MOVED_LINE = f"{groomer.MARK} {groomer.MOVED_TAG}:"
REWRITTEN_LINE = f"{groomer.MARK} {groomer.REWRITTEN_TAG}:"


# --------------------------------------------------------------------------
# the fixture
# --------------------------------------------------------------------------
class Ops(_RewriteOps):
    """The rewrite drain's fake, made to remember: a card a drain moved is in
    that lane on the next read, and a comment the pipeline wrote on a card is
    on that card's thread the next time it is read — so a second drain of
    the same approval reads what the first one left."""

    def get_issue(self, identifier):
        issue = super().get_issue(identifier)
        for written, lane_ in self.state_writes:
            if written == identifier:
                issue["state"] = {"name": lane_}
        return issue

    def comment_records(self, identifier, *, whole_thread=False):
        records = super().comment_records(identifier,
                                          whole_thread=whole_thread)
        return records + [{"body": body, "authored_by_pipeline": True}
                          for card_, body in self.written
                          if card_ == identifier]


class Recorder:
    """A `sleep` that waits for nothing and writes each call into the ops'
    one log, so a wait's place among the moves is read off that log."""

    def __init__(self, ops=None, *, on_call=None):
        self.ops, self.on_call, self.calls = ops, on_call, []

    def __call__(self, seconds):
        self.calls.append(seconds)
        if self.ops is not None:
            self.ops.log.append(("sleep", seconds))
        if self.on_call:
            self.on_call(len(self.calls))


def batch_proposal(n: int, *, rewrites=()) -> dict:
    proposal = groomer.propose([card(f"DRE-{k}") for k in range(1, n + 1)],
                               cycles=CYCLES, capacity=n, batch_cycles=1)
    assert len(proposal["outcomes"]["now"]) == n
    if rewrites:
        _add_rewrites(proposal, rewrites)
    return proposal


def _add_rewrites(proposal, rewrites):
    proposal["outcomes"][groomer.REWRITE] = [
        {"identifier": identifier, "title": f"Rewrite {identifier}",
         "repo": "agent-bureau", "epic": None, "band": 2, "position": n,
         "summary": "Part of it is already on main.",
         "draft": _draft(identifier),
         "body_digest": groomer.body_digest(_body(identifier)), "verify": {}}
        for n, identifier in enumerate(rewrites, 1)]


def _batch(proposal):
    return [r["identifier"] for r in
            sorted(proposal["outcomes"]["now"], key=lambda r: r["position"])]


def _ops(proposal, *decisions, rewrites=()):
    return Ops(_thread(proposal, *decisions),
               threads={r: [_draft_comment(r)] for r in rewrites},
               bodies={r: _body(r) for r in rewrites})


def fourteen():
    proposal = batch_proposal(14)
    return proposal, _ops(proposal)


def _groups(ops, to="Planning"):
    """The Planning moves, split at every wait."""
    groups, current = [], []
    for entry in ops.log:
        if entry[0] == "sleep":
            groups.append(current)
            current = []
        elif entry[0] == "state" and entry[2] == to:
            current.append(entry[1])
    groups.append(current)
    return groups


def _sizes(ops):
    return [len(g) for g in _groups(ops)]


def _refusals(ops):
    return [b for c, b in ops.written
            if c == PROPOSAL_CARD and b.startswith(REFUSED_LINE)]


def _drained_records(ops):
    return [b for c, b in ops.written
            if c == PROPOSAL_CARD and b.startswith(DRAINED_LINE)]


def _pace_lines(out):
    return [ln for ln in out.splitlines() if ln.startswith("drain-pace:")]


def _pacing_file(tmp_path, monkeypatch, **values):
    path = tmp_path / "drain-pacing.json"
    path.write_text(json.dumps(values), encoding="utf-8")
    monkeypatch.setattr(groomer, "DRAIN_PACING_CONFIG", path)
    return path


# --------------------------------------------------------------------------
# the config file and its reader
# --------------------------------------------------------------------------
def test_the_shipped_config_holds_the_three_numbers_and_a_why():
    data = json.loads(CONFIG.read_text(encoding="utf-8"))
    assert data["at_once"] == 3
    assert data["gap_seconds"] == 90
    assert data["max_wait_seconds"] == 1200
    assert isinstance(data.get("why"), str) and data["why"].strip()
    assert "\n" not in data["why"], "the why is one line"
    for key in ("at_once", "gap_seconds", "max_wait_seconds"):
        assert type(data[key]) is int, f"{key} is not a whole number"
    assert data["at_once"] >= 1
    assert data["gap_seconds"] >= 0
    assert 0 <= data["max_wait_seconds"] <= groomer.DRAIN_WAIT_CEILING_SECONDS


def test_the_reader_reads_the_file_beside_scripts_not_the_working_directory(
        tmp_path, monkeypatch, capsys):
    assert groomer.DRAIN_PACING_CONFIG == CONFIG
    assert groomer.DRAIN_PACING_CONFIG.is_absolute()
    monkeypatch.chdir(tmp_path)
    assert groomer.drain_pacing() == (3, 90, 1200)
    proposal, ops = fourteen()
    groomer.drain(ops, card=PROPOSAL_CARD, sleep=Recorder(ops))
    lines = _pace_lines(capsys.readouterr().out)
    assert len(lines) == 1
    assert "fell back" not in lines[0]


def test_the_constants_beside_the_reader():
    assert groomer.DRAIN_PACE_FALLBACK == (3, 90, 1200)
    assert groomer.DRAIN_WAIT_CEILING_SECONDS == 1800
    assert groomer.DRAIN_PACE_TAG == "drain-pace:"
    shipped = json.loads(CONFIG.read_text(encoding="utf-8"))
    assert groomer.DRAIN_PACE_FALLBACK == (
        shipped["at_once"], shipped["gap_seconds"], shipped["max_wait_seconds"]
    ), "the fallback is the shipped file's own pace, never a slower one"


@pytest.mark.parametrize("change", [
    {"at_once": None}, {"gap_seconds": None}, {"max_wait_seconds": None},
    {"at_once": 0}, {"at_once": -1}, {"at_once": 2.5}, {"at_once": "3"},
    {"at_once": True}, {"gap_seconds": -1}, {"gap_seconds": 1.5},
    {"max_wait_seconds": -1}, {"max_wait_seconds": 1801},
    {"max_wait_seconds": 60.0},
])
def test_a_missing_non_whole_or_out_of_range_number_is_refused(
        tmp_path, change):
    data = {"at_once": 5, "gap_seconds": 30, "max_wait_seconds": 600,
            "why": "test"}
    for key, value in change.items():
        if value is None:
            del data[key]
        else:
            data[key] = value
    path = tmp_path / "drain-pacing.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    values, why = groomer.read_drain_pacing(path)
    assert values == groomer.DRAIN_PACE_FALLBACK
    assert why and why.strip()


def test_a_valid_file_is_read_as_it_stands(tmp_path):
    path = tmp_path / "drain-pacing.json"
    path.write_text(json.dumps({"at_once": 1, "gap_seconds": 0,
                                "max_wait_seconds": 1800, "why": "x"}))
    assert groomer.read_drain_pacing(path) == ((1, 0, 1800), None)


def test_an_unreadable_file_falls_back(tmp_path):
    path = tmp_path / "drain-pacing.json"
    path.write_text("{not json")
    values, why = groomer.read_drain_pacing(path)
    assert values == groomer.DRAIN_PACE_FALLBACK and why
    values, why = groomer.read_drain_pacing(tmp_path / "missing.json")
    assert values == groomer.DRAIN_PACE_FALLBACK and why


# --------------------------------------------------------------------------
# the pace
# --------------------------------------------------------------------------
def test_fourteen_cards_move_in_groups_of_three_with_four_waits_of_ninety():
    proposal, ops = fourteen()
    sleep = Recorder(ops)
    result = groomer.drain(ops, card=PROPOSAL_CARD, sleep=sleep)
    assert result["moved"] == _batch(proposal)
    assert _sizes(ops) == [3, 3, 3, 3, 2]
    assert sleep.calls == [90, 90, 90, 90]
    # Each card's note before its own state change, with no wait between.
    for identifier in result["moved"]:
        note = next(n for n, e in enumerate(ops.log)
                    if e[0] == "comment" and e[1] == identifier
                    and e[2].startswith(MOVED_LINE))
        move = ops.log.index(("state", identifier, "Planning"))
        assert note < move
        assert not any(e[0] in ("sleep", "state") for e in ops.log[note + 1:move])


def test_the_wait_falls_after_a_groups_last_move_and_before_the_next_note():
    proposal, ops = fourteen()
    groomer.drain(ops, card=PROPOSAL_CARD, sleep=Recorder(ops))
    for n, entry in enumerate(ops.log):
        if entry[0] != "sleep":
            continue
        assert ops.log[n - 1][0] == "state"
        assert ops.log[n + 1][0] == "comment"
        assert ops.log[n + 1][2].startswith(MOVED_LINE)


def test_the_batch_additions_and_rewrites_are_all_paced_and_the_cancel_is_not():
    cards = lane(5, superseded=("DRE-3",))
    proposal = groomer.propose(cards, cycles=CYCLES, capacity=20, now=NOW,
                               judgement=judged(cards, answer_for(
                                   cards, likely_done=())))
    _add_rewrites(proposal, REWRITES)
    batch = _batch(proposal)
    assert len(batch) == 4 and len(proposal["outcomes"]["dead"]) == 1
    cancel = proposal["outcomes"]["dead"][0]["identifier"]
    ops = _ops(proposal,
               *(_decision(groomer.ADD_TAG, proposal, card=a) for a in ADDITIONS),
               *(_accept(proposal, r) for r in REWRITES), rewrites=REWRITES)
    sleep = Recorder(ops)
    result = groomer.drain(ops, card=PROPOSAL_CARD, sleep=sleep)
    assert result["moved"] == [*batch, *ADDITIONS, *REWRITES]
    assert _sizes(ops) == [3, 3, 2]
    assert sleep.calls == [90, 90]
    first_move = next(n for n, e in enumerate(ops.log) if e[0] == "state")
    descriptions = [n for n, e in enumerate(ops.log) if e[0] == "description"]
    assert len(descriptions) == 2 and max(descriptions) < first_move
    assert result["cancelled"] == [cancel]
    cancelled_at = ops.log.index(("state", cancel, groomer.CANCEL_TO))
    last_sleep = max(n for n, e in enumerate(ops.log) if e[0] == "sleep")
    assert cancelled_at > last_sleep
    assert not any(e[0] == "sleep" for e in ops.log[cancelled_at:])


def test_the_pace_is_read_from_the_file_not_from_the_code(
        tmp_path, monkeypatch, capsys):
    _pacing_file(tmp_path, monkeypatch, at_once=5, gap_seconds=30,
                 max_wait_seconds=1200, why="test")
    proposal, ops = fourteen()
    sleep = Recorder(ops)
    groomer.drain(ops, card=PROPOSAL_CARD, sleep=sleep)
    assert _sizes(ops) == [5, 5, 4]
    assert sleep.calls == [30, 30]
    line, = _pace_lines(capsys.readouterr().out)
    assert line == ("drain-pace: 14 card(s) to Planning in groups of 5, 30 s "
                    "apart, at most 1200 s of waiting (config/drain-pacing.json)")


@pytest.mark.parametrize("n", [1, 2, 3])
def test_a_drain_of_at_once_cards_or_fewer_never_waits(n):
    proposal = batch_proposal(n)
    ops = _ops(proposal)
    sleep = Recorder(ops)
    result = groomer.drain(ops, card=PROPOSAL_CARD, sleep=sleep)
    assert len(result["moved"]) == n
    assert sleep.calls == []


@pytest.mark.parametrize("values", [
    None, {"at_once": 0, "gap_seconds": 90, "max_wait_seconds": 1200},
    {"at_once": 3, "gap_seconds": 90, "max_wait_seconds": 1801}])
def test_a_missing_or_invalid_file_drains_at_the_fallback_and_says_so(
        tmp_path, monkeypatch, capsys, values):
    if values is None:
        monkeypatch.setattr(groomer, "DRAIN_PACING_CONFIG",
                            tmp_path / "drain-pacing.json")
    else:
        _pacing_file(tmp_path, monkeypatch, **values, why="test")
    proposal, ops = fourteen()
    sleep = Recorder(ops)
    result = groomer.drain(ops, card=PROPOSAL_CARD, sleep=sleep)
    assert result["moved"] == _batch(proposal)
    assert _sizes(ops) == [3, 3, 3, 3, 2]
    assert sleep.calls == [90, 90, 90, 90]
    line, = _pace_lines(capsys.readouterr().out)
    head, sep, why = line.partition(" — fell back: ")
    assert sep and why.strip(), line
    assert head == ("drain-pace: 14 card(s) to Planning in groups of 3, 90 s "
                    "apart, at most 1200 s of waiting (config/drain-pacing.json)")


@pytest.mark.parametrize("fallback", [False, True])
def test_two_hundred_cards_wait_at_most_the_ceiling_in_all(
        tmp_path, monkeypatch, capsys, fallback):
    if fallback:
        monkeypatch.setattr(groomer, "DRAIN_PACING_CONFIG",
                            tmp_path / "drain-pacing.json")
    proposal = batch_proposal(200)
    ops = _ops(proposal)
    sleep = Recorder(ops)
    result = groomer.drain(ops, card=PROPOSAL_CARD, sleep=sleep)
    assert len(result["moved"]) == 200
    assert sum(sleep.calls) <= 1200
    groups = math.ceil(200 / 3)
    assert sleep.calls == [1200 // (groups - 1)] * (groups - 1) == [18] * 66
    line, = _pace_lines(capsys.readouterr().out)
    assert line.startswith(
        "drain-pace: 200 card(s) to Planning in groups of 3, 18 s apart, at "
        "most 1200 s of waiting (config/drain-pacing.json) — gap shortened "
        "from 90 s to fit 1200 s")
    assert ("— fell back: " in line) is fallback


def test_the_drain_prints_exactly_one_pace_line_before_its_first_move(capsys):
    proposal, ops = fourteen()
    seen = []
    original = ops.cmd_state

    def cmd_state(identifier, state_name, *flags):
        if not seen:
            seen.append(capsys.readouterr().out)
        original(identifier, state_name, *flags)

    ops.cmd_state = cmd_state
    groomer.drain(ops, card=PROPOSAL_CARD, sleep=Recorder(ops))
    assert _pace_lines(seen[0]) == [
        "drain-pace: 14 card(s) to Planning in groups of 3, 90 s apart, at "
        "most 1200 s of waiting (config/drain-pacing.json)"]
    assert _pace_lines(capsys.readouterr().out) == []


def test_the_pace_line_is_built_from_its_constant():
    source = (ROOT / "scripts" / "groomer.py").read_text(encoding="utf-8")
    assert source.count('"drain-pace:"') == 1, (
        "the tag is spelled once, as DRAIN_PACE_TAG")


# --------------------------------------------------------------------------
# the sleep seam
# --------------------------------------------------------------------------
def test_sleep_defaults_to_none_and_the_module_attribute_is_read_at_run_time(
        monkeypatch):
    for fn in (groomer.drain, groomer._drain):
        assert inspect.signature(fn).parameters["sleep"].default is None
    assert hasattr(groomer, "_sleep")
    proposal, ops = fourteen()
    recorder = Recorder(ops)
    monkeypatch.setattr(groomer, "_sleep", recorder)
    groomer.drain(ops, card=PROPOSAL_CARD)
    assert recorder.calls == [90, 90, 90, 90]


def test_the_conftest_helper_keeps_every_other_suite_from_waiting(monkeypatch):
    tree = ast.parse(CONFTEST.read_text(encoding="utf-8"))
    helpers = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
    assert "_no_drain_pace_wait" in helpers
    calls = [ast.unparse(s.value.func) for s in helpers["fresh_sweep_board"].body
             if isinstance(s, ast.Expr) and isinstance(s.value, ast.Call)]
    at = calls.index("_no_planning_move_wait")
    assert calls[at + 1] == "_no_drain_pace_wait"
    # In force for this very test: the module's sleep waits for nothing.
    assert groomer._sleep is not time.sleep

    def never(_seconds):
        raise AssertionError("the drain called time.sleep")

    monkeypatch.setattr(time, "sleep", never)
    proposal, ops = fourteen()
    result = groomer.drain(ops, card=PROPOSAL_CARD)
    assert len(result["moved"]) == 14


# --------------------------------------------------------------------------
# a drain stopped partway
# --------------------------------------------------------------------------
def _interrupt_on(call):
    def on_call(n):
        if n == call:
            raise KeyboardInterrupt
    return on_call


def _still(proposal, start):
    return ", ".join(_batch(proposal)[start:])


def test_a_drain_stopped_during_a_wait_writes_one_stopped_partway_refusal():
    proposal, ops = fourteen()
    with pytest.raises(groomer.DrainInterrupted) as raised:
        groomer.drain(ops, card=PROPOSAL_CARD,
                      sleep=Recorder(ops, on_call=_interrupt_on(2)))
    assert isinstance(raised.value, groomer.DrainRefused)
    assert raised.value.batch == groomer.proposal_id(proposal)
    moved = [i for i, lane_ in ops.state_writes if lane_ == "Planning"]
    assert moved == _batch(proposal)[:6]
    refusal, = _refusals(ops)
    assert ("stopped partway: moved 6 of 14 to Planning; still in Intake: "
            f"{_still(proposal, 6)}; a drain of this batch again moves only "
            "the cards still in Intake") in refusal
    assert "in flight" not in refusal
    assert _drained_records(ops) == []

    again = groomer.drain(ops, card=PROPOSAL_CARD, sleep=Recorder(ops))
    assert again["moved"] == _batch(proposal)[6:]
    assert again["already_gone"] == _batch(proposal)[:6]


def test_the_cli_exits_two_on_a_drain_stopped_partway(monkeypatch):
    proposal, ops = fourteen()
    monkeypatch.setattr(groomer, "linear_ops", ops)
    monkeypatch.setattr(groomer, "_sleep",
                        Recorder(ops, on_call=_interrupt_on(2)))
    assert groomer.main(["drain", "--card", PROPOSAL_CARD]) == 2
    assert len(_refusals(ops)) == 1


def _signal_on(call, signum):
    def on_call(n):
        if n == call:
            os.kill(os.getpid(), signum)
            for _ in range(200):
                time.sleep(0.01)
    return on_call


@pytest.fixture
def handlers():
    before = {s: signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM)}
    yield before
    for signum, handler in before.items():
        signal.signal(signum, handler)


@pytest.mark.parametrize("signum,ignored_first", [
    (signal.SIGTERM, False), (signal.SIGINT, True)])
def test_a_signal_during_a_wait_stops_the_drain_with_the_same_refusal(
        handlers, signum, ignored_first):
    if ignored_first:
        # As a background job of a non-interactive shell inherits it.
        signal.signal(signal.SIGINT, signal.SIG_IGN)
    before = {s: signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM)}
    proposal, ops = fourteen()
    with pytest.raises(groomer.DrainInterrupted):
        groomer.drain(ops, card=PROPOSAL_CARD,
                      sleep=Recorder(ops, on_call=_signal_on(2, signum)))
    refusal, = _refusals(ops)
    assert "stopped partway: moved 6 of 14 to Planning; still in Intake:" in refusal
    assert _drained_records(ops) == []
    after = {s: signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM)}
    assert after == before


def test_the_handlers_are_restored_after_a_drain_that_finishes(handlers):
    before = {s: signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM)}
    seen = {}

    def on_call(_n):
        seen.update({s: signal.getsignal(s)
                     for s in (signal.SIGINT, signal.SIGTERM)})

    proposal, ops = fourteen()
    groomer.drain(ops, card=PROPOSAL_CARD, sleep=Recorder(ops, on_call=on_call))
    assert seen and seen != before, "the drain installed no handlers of its own"
    assert {s: signal.getsignal(s)
            for s in (signal.SIGINT, signal.SIGTERM)} == before


def test_a_card_in_flight_when_stopped_is_named_on_its_own():
    proposal, ops = fourteen()
    original = ops.cmd_state
    calls = []

    def cmd_state(identifier, state_name, *flags):
        original(identifier, state_name, *flags)
        calls.append(identifier)
        if len(calls) == 5:
            raise KeyboardInterrupt

    ops.cmd_state = cmd_state
    with pytest.raises(groomer.DrainInterrupted):
        groomer.drain(ops, card=PROPOSAL_CARD, sleep=Recorder(ops))
    ops.cmd_state = original
    batch = _batch(proposal)
    refusal, = _refusals(ops)
    assert (f"stopped partway: moved 4 of 14 to Planning; in flight when "
            f"stopped, may have moved: {batch[4]}; still in Intake: "
            f"{_still(proposal, 5)};") in refusal
    assert _drained_records(ops) == []

    again = groomer.drain(ops, card=PROPOSAL_CARD, sleep=Recorder(ops))
    assert again["already_gone"] == batch[:5]
    assert again["moved"] == batch[5:]


# --------------------------------------------------------------------------
# an accepted rewrite stopped before its move
# --------------------------------------------------------------------------
def test_a_rewrite_whose_draft_an_earlier_drain_wrote_moves_on_the_next():
    proposal = batch_proposal(14, rewrites=REWRITES)
    pid = groomer.proposal_id(proposal)
    ops = _ops(proposal, *(_accept(proposal, r) for r in REWRITES),
               rewrites=REWRITES)
    with pytest.raises(groomer.DrainInterrupted):
        groomer.drain(ops, card=PROPOSAL_CARD,
                      sleep=Recorder(ops, on_call=_interrupt_on(2)))
    refusal, = _refusals(ops)
    assert "stopped partway: moved 6 of 16 to Planning; still in Intake:" in refusal
    still = refusal.split("still in Intake: ")[1].split(";")[0].split(", ")
    assert still == [*_batch(proposal)[6:], *REWRITES]
    for r in REWRITES:
        assert ops.bodies[r] == _draft(r), "the first drain wrote the draft"

    written_before = len(ops.log)
    again = groomer.drain(ops, card=PROPOSAL_CARD, sleep=Recorder(ops))
    assert again["moved"] == [*_batch(proposal)[6:], *REWRITES]
    assert again["rewritten"] == []
    for r in REWRITES:
        row = next(x for x in again["rows"] if x["identifier"] == r)
        assert row["outcome"] == "rewritten"
        assert row["why"].startswith(
            f"draft written by an earlier drain of proposal {pid}")
        notes = [e for e in ops.log if e[0] == "comment" and e[1] == r
                 and e[2].startswith(REWRITTEN_LINE)]
        assert len(notes) == 1, "a second groom-rewritten note was written"
    assert not any(e[0] == "description" for e in ops.log[written_before:])
    assert not any(REFUSED_WHY in (x.get("why") or "") for x in again["rows"])


def test_a_stop_inside_the_rewrite_loop_writes_no_refusal_and_is_redone():
    proposal = batch_proposal(4, rewrites=REWRITES)
    ops = _ops(proposal, *(_accept(proposal, r) for r in REWRITES),
               rewrites=REWRITES)
    original = ops.set_description

    def set_description(identifier, body):
        raise KeyboardInterrupt

    ops.set_description = set_description
    with pytest.raises(KeyboardInterrupt) as raised:
        groomer.drain(ops, card=PROPOSAL_CARD, sleep=Recorder(ops))
    assert not isinstance(raised.value, groomer.DrainInterrupted)
    assert _refusals(ops) == [] and _drained_records(ops) == []
    assert ops.state_writes == []
    first = REWRITES[0]
    assert any(e[0] == "comment" and e[1] == first
               and e[2].startswith(REWRITTEN_LINE) for e in ops.log)

    ops.set_description = original
    again = groomer.drain(ops, card=PROPOSAL_CARD, sleep=Recorder(ops))
    assert again["moved"] == [*_batch(proposal), *REWRITES]
    assert again["rewritten"] == list(REWRITES)
    assert ops.bodies[first] == _draft(first)
    row = next(x for x in again["rows"] if x["identifier"] == first)
    assert row["outcome"] == "rewritten"
    assert "earlier drain" not in row["why"]


# --------------------------------------------------------------------------
# the workflow: no pacing number, inside the job's time, group unchanged
# --------------------------------------------------------------------------
def _workflow():
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def _groom_job():
    return _workflow()["jobs"]["groom"]


def _groom_step():
    return next(s for s in _groom_job()["steps"] if s.get("name") == "Groom")


def test_the_workflow_carries_no_pacing_number():
    text = WORKFLOW.read_text(encoding="utf-8")
    for word in ("at_once", "gap_seconds", "max_wait_seconds", "drain-pacing"):
        assert word not in text, word


def test_the_waiting_ceiling_fits_inside_the_groom_job():
    timeout = _groom_job()["timeout-minutes"]
    assert groomer.DRAIN_WAIT_CEILING_SECONDS + 10 * 60 < timeout * 60
    shipped = json.loads(CONFIG.read_text(encoding="utf-8"))
    assert shipped["max_wait_seconds"] <= groomer.DRAIN_WAIT_CEILING_SECONDS
    assert groomer.DRAIN_PACE_FALLBACK[2] <= groomer.DRAIN_WAIT_CEILING_SECONDS


def test_the_concurrency_group_is_unchanged():
    concurrency = _groom_job()["concurrency"]
    assert concurrency["group"] == (
        "${{ inputs.replay != '' && format('groomer-replay-{0}', "
        "github.run_id) || 'groomer' }}")
    assert concurrency["cancel-in-progress"] is False


# --------------------------------------------------------------------------
# the Groom step forwards the runner's signals: run under `bash -e`
# --------------------------------------------------------------------------
GUARDED_WAIT = 'wait "$DRAIN" || DRAIN_RC=$?'

STAND_IN_STOPS = '''\
import signal, sys, time
# Waits two seconds once stopped, so the harness's second signal, one
# second after its first, lands while this is still writing.
def stop(*_):
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    print("stand-in: stopped partway", flush=True)
    time.sleep(2)
    sys.exit(2)
signal.signal(signal.SIGINT, stop)
signal.signal(signal.SIGTERM, stop)
print("stand-in: drain started", flush=True)
while True:
    time.sleep(0.05)
'''

STAND_IN_EXITS = '''\
import sys
print("stand-in: drain started", flush=True)
print("stand-in: done", flush=True)
sys.exit({rc})
'''


def _run_script(*, replace=None):
    script = _groom_step()["run"]
    if replace:
        assert replace[0] in script
        script = script.replace(*replace)
    return script


def _step_env(tmp_path, *, drop=()):
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"),
           "HOME": str(tmp_path)}
    for key in _groom_step()["env"]:
        env[key] = f"test-{key.lower()}"
    env.update(MODE="drain", REPLAY="", SANDBOX="", CARD="DRE-2683",
               LANE="Intake")
    env["GITHUB_STEP_SUMMARY"] = str(tmp_path / "summary.md")
    env["GITHUB_OUTPUT"] = str(tmp_path / "output.txt")
    for key in drop:
        env.pop(key)
    return env


def _harness(tmp_path, stand_in, *, replace=None, drop=()):
    work = tmp_path / "work"
    (work / ".bureau-pipeline" / "scripts").mkdir(parents=True)
    (work / ".bureau-pipeline" / "scripts" / "groomer.py").write_text(stand_in)
    step = tmp_path / "step.sh"
    step.write_text(_run_script(replace=replace))
    (tmp_path / "summary.md").write_text("")
    (tmp_path / "output.txt").write_text("")
    return work, step, _step_env(tmp_path, drop=drop)


def _default_signals():
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    signal.signal(signal.SIGTERM, signal.SIG_DFL)


def _start(work, step, env):
    return subprocess.Popen(["bash", "-e", str(step)], cwd=work, env=env,
                            start_new_session=True, preexec_fn=_default_signals,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def _wait_for_start(work, bash):
    deadline = time.monotonic() + 20
    proposal = work / "proposal.txt"
    while time.monotonic() < deadline:
        if proposal.is_file() and "drain started" in proposal.read_text():
            return
        assert bash.poll() is None, bash.communicate()
        time.sleep(0.05)
    raise AssertionError("the stand-in never started")


def _finish(bash):
    try:
        out, err = bash.communicate(timeout=30)
        return bash.returncode, out.decode() + err.decode()
    finally:
        try:
            os.killpg(bash.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass


def _signalled_run(tmp_path, signals, *, replace=None):
    work, step, env = _harness(tmp_path, STAND_IN_STOPS, replace=replace)
    bash = _start(work, step, env)
    _wait_for_start(work, bash)
    for n, signum in enumerate(signals):
        if n:
            time.sleep(1)
        try:
            os.kill(bash.pid, signum)
        except ProcessLookupError:
            pass
    rc, output = _finish(bash)
    summary = (tmp_path / "summary.md").read_text()
    return rc, output, work, summary


def test_the_groom_step_script_starts_with_errexit_and_ends_with_the_drains_status():
    lines = _run_script().rstrip("\n").splitlines()
    assert lines[0] == "set -euo pipefail"
    assert lines[-1] == 'exit "${DRAIN_RC:-0}"'
    assert GUARDED_WAIT in _run_script()


@pytest.mark.parametrize("signals", [
    [signal.SIGINT], [signal.SIGTERM], [signal.SIGINT, signal.SIGTERM]],
    ids=["SIGINT", "SIGTERM", "SIGINT-then-SIGTERM"])
def test_a_signal_to_the_step_shell_reaches_the_drain(tmp_path, signals):
    rc, output, work, summary = _signalled_run(tmp_path, signals)
    assert rc == 2, output
    proposal = (work / "proposal.txt").read_text()
    for line in ("stand-in: drain started", "stand-in: stopped partway"):
        assert line in proposal
        assert line in summary
    assert "### Groomer — drain" in summary


@pytest.mark.parametrize("signum,expected", [
    (signal.SIGINT, 130), (signal.SIGTERM, 143)], ids=["SIGINT", "SIGTERM"])
def test_positive_control_an_unguarded_wait_ends_the_step_under_errexit(
        tmp_path, signum, expected):
    rc, output, _work, summary = _signalled_run(
        tmp_path, [signum], replace=(GUARDED_WAIT, 'wait "$DRAIN"'))
    assert rc == expected, output
    assert "### Groomer — drain" not in summary


@pytest.mark.parametrize("stand_in_rc", [0, 2])
def test_a_drain_that_exits_by_itself_ends_the_step_with_its_status(
        tmp_path, stand_in_rc):
    work, step, env = _harness(tmp_path, STAND_IN_EXITS.format(rc=stand_in_rc))
    rc, output = _finish(_start(work, step, env))
    assert rc == stand_in_rc, output
    summary = (tmp_path / "summary.md").read_text()
    assert "### Groomer — drain" in summary
    assert "stand-in: done" in summary


def test_the_environment_is_complete_without_capacity_the_step_stops(tmp_path):
    work, step, env = _harness(tmp_path, STAND_IN_EXITS.format(rc=0),
                               drop=("CAPACITY",))
    rc, output = _finish(_start(work, step, env))
    assert rc == 1, output
    assert "unbound variable" in output
