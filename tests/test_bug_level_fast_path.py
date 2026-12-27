"""RED-first: the Urgent fast path out of Intake reads a bug's confirmed level
(DRE-9969, item 2).

For a card that is not a Bug nothing changes (DRE-4150). For a Bug card the
confirmed level decides, read through `bug_level` (DRE-9962), and Linear's
priority is not read:

  * a confirmed P0, P1 or P2 is a candidate. The shipped-at and raised-at
    tests do not apply; its moment is the creation time of the receipt that
    confirmed the level. Every other rule applies unchanged — never an epic,
    the CEO's exclusions, a parent epic In Progress, `URGENT_MAX_ATTEMPTS`;
  * a confirmed P3, P4 or P5 is not moved, even at Urgent — left for the
    groomer;
  * no confirmed level, not moved, even at Urgent — it waits for its level.

The bug's receipt opens `urgent-fast-path: <card>` exactly as an Urgent
card's does, so it spends the same fleet-wide cap and the same attempts. Under
the cap bugs go first, P0 then P1 then P2, each by its confirming receipt's
time, then the Urgent cards by their raise time.

Run: cd bureau-pipeline && python3 -m pytest tests/test_bug_level_fast_path.py -v
"""
from __future__ import annotations

import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/agent-bureau")
os.environ.setdefault("REPO_SLUG", "agent-bureau")
os.environ.setdefault("GH_TOKEN", "x")

import bug_level  # noqa: E402
import reconcile  # noqa: E402
from test_intake_urgent_fast_path import (  # noqa: E402,F401 — `console_key` is a fixture
    STANDING,
    Board,
    _fast_path_lines,
    _iso,
    _ship,
    _signed_exclusion,
    card,
    console_key,
    wired,
)

#: Who the Board's own writes are posted as — the fleet user the sweep runs as.
FLEET = "fleet"
SOMEONE = "user-a-person"
RUN = "https://github.com/dreadnought-foundry/bureau-pipeline/actions/runs/1"
#: The workflow that runs the triage pass every 15 minutes (DRE-9967).
TRIAGE_WORKFLOW = "bug-triage.yml"


@pytest.fixture(autouse=True)
def _standing_card(monkeypatch):
    monkeypatch.setenv("GROOM_PROPOSAL_CARD", STANDING)
    monkeypatch.delenv("INTAKE_HOLD", raising=False)


def _receipt(level, at, *, by=FLEET):
    return {"body": f"{bug_level.RECEIPT} {level} · confirmed by the critic · run {RUN}",
            "createdAt": _iso(at), "user": {"id": by}}


def bug(identifier, level=None, *, confirmed=None, by=FLEET, priority=3,
        label=None, **kw):
    """An Intake Bug card. `level` is the level the pipeline confirmed, at
    `confirmed` (default: two hours after the ship moment) — or, with
    `label` and no `level`, a label nobody confirmed. Created and last
    touched BEFORE the ship moment by default, so nothing the Urgent rule
    reads would ever move it."""
    ship = _ship()
    kw.setdefault("created", ship - timedelta(days=30))
    row = card(identifier, priority=priority, **kw)
    labels = [bug_level.BUG_LABEL]
    if level or label:
        labels.append(bug_level.LEVEL_LABEL[level or label])
    row["labels"] = {"nodes": [{"name": n} for n in labels]}
    if level:
        row["comments"].append(
            _receipt(level, confirmed or ship + timedelta(hours=2), by=by))
    return row


def sweep(board, **kw):
    with wired(board, **kw), mock.patch.object(
            reconcile.linear_ops, "viewer_id", return_value=FLEET):
        return reconcile.advance_urgent_intake()


# --------------------------------------------------------------------------
# A confirmed P0 to P2 is a candidate
# --------------------------------------------------------------------------
@pytest.mark.parametrize("level", ["P0", "P1", "P2"])
def test_an_intake_bug_with_a_confirmed_front_level_moves_to_planning(level):
    """Not at Urgent, never raised, untouched since long before the ship
    moment: the confirmed level alone is the reason."""
    board = Board([bug("DRE-101", level)])
    assert sweep(board) == {"DRE-101"}
    assert board.lane("DRE-101") == "Planning"
    assert board.advances == [("DRE-101", "Planning", "Intake", ("--not-epic",))]


def test_the_bugs_receipt_opens_with_the_fast_path_opener_and_is_counted():
    board = Board([bug("DRE-101", "P2")])
    sweep(board)
    notes = board.rule_comments("DRE-101")
    assert len(notes) == 1, notes
    assert notes[0].startswith(f"{reconcile.URGENT_FAST_PATH_OPENER}: DRE-101 ")
    assert reconcile._is_urgent_receipt(notes[0])
    assert "P2" in notes[0]
    assert "raised to Urgent" not in notes[0]


def test_the_bug_note_names_the_level_and_when_it_was_confirmed():
    confirmed = _ship() + timedelta(hours=7)
    note = reconcile.urgent_bug_fast_path_note("DRE-7", "P1", confirmed)
    assert note.startswith(f"{reconcile.URGENT_FAST_PATH_OPENER}: DRE-7 ")
    assert "P1" in note
    assert reconcile.dead_run.pacific(confirmed) in note
    retry = reconcile.urgent_bug_fast_path_note("DRE-7", "P1", confirmed, 2)
    assert f"attempt 2 of {reconcile.URGENT_MAX_ATTEMPTS}" in retry


def test_the_bug_note_reuses_the_opener_constant_never_a_second_literal():
    import inspect

    source = inspect.getsource(reconcile.urgent_bug_fast_path_note)
    assert "URGENT_FAST_PATH_OPENER" in source
    assert "urgent-fast-path" not in source


def test_a_bug_the_ceo_excluded_is_not_moved(console_key):
    board = Board([bug("DRE-301", "P2"), bug("DRE-302", "P2")],
                  standing=[_signed_exclusion("DRE-301")])
    sweep(board)
    assert board.lane("DRE-301") == "Intake"
    assert board.rule_comments("DRE-301") == []
    assert board.lane("DRE-302") == "Planning"


def test_a_bug_epic_is_never_fast_pathed():
    board = Board([bug("DRE-401", "P0", children=True)])
    sweep(board)
    assert board.lane("DRE-401") == "Intake"
    assert board.posted == []


def test_a_bug_under_an_epic_not_in_progress_waits_for_its_epic():
    board = Board([bug("DRE-403", "P1", parent_state="Planning"),
                   bug("DRE-404", "P1", parent_state="In Progress")])
    sweep(board)
    assert board.lane("DRE-403") == "Intake"
    assert board.lane("DRE-404") == "Planning"


def test_a_bug_at_the_attempt_cap_is_not_tried_again(capsys):
    row = bug("DRE-813", "P2")
    old = datetime.now(UTC) - timedelta(hours=5)
    for n in range(reconcile.URGENT_MAX_ATTEMPTS):
        row["comments"].append({
            "body": reconcile.urgent_bug_fast_path_note("DRE-813", "P2", _ship(), n + 1),
            "createdAt": _iso(old + timedelta(minutes=20 * n)),
            "user": {"id": FLEET}})
    board = Board([row])
    assert sweep(board) == set()
    assert board.lane("DRE-813") == "Intake"
    assert board.advances == []
    assert len(board.rule_comments("DRE-813")) == reconcile.URGENT_MAX_ATTEMPTS
    lines = _fast_path_lines(capsys.readouterr().out)
    assert any("DRE-813" in ln and "no more attempts" in ln for ln in lines), lines


def test_a_bug_that_reached_planning_and_was_put_back_is_left_where_it_is():
    board = Board([bug("DRE-101", "P2")])
    sweep(board)
    board.cards["DRE-101"]["state"]["name"] = "Intake"
    board.age(60)
    sweep(board)
    assert board.lane("DRE-101") == "Intake"
    assert len(board.rule_comments("DRE-101")) == 1


# --------------------------------------------------------------------------
# The shared cap and the order under it
# --------------------------------------------------------------------------
def _recent_moves(n):
    """`n` cards elsewhere on the board that this rule moved a minute ago."""
    now = datetime.now(UTC) - timedelta(minutes=1)
    rows = []
    for i in range(n):
        row = card(f"DRE-99{i}", raised=_ship() + timedelta(hours=1), lane="Planning")
        row["comments"].append({
            "body": reconcile.urgent_fast_path_note(row["identifier"], _ship()),
            "createdAt": _iso(now), "user": {"id": FLEET}})
        rows.append(row)
    return rows


def test_with_one_move_left_the_bug_goes_and_the_older_urgent_card_waits(capsys):
    ship = _ship()
    urgent = card("DRE-200", raised=ship + timedelta(hours=1))
    p2 = bug("DRE-900", "P2", confirmed=ship + timedelta(days=3))
    board = Board([*_recent_moves(reconcile.URGENT_SWEEP_CAP - 1), urgent, p2])
    assert sweep(board) == {"DRE-900"}
    assert board.lane("DRE-200") == "Intake"
    lines = _fast_path_lines(capsys.readouterr().out)
    waited = [ln for ln in lines if "waited for the next sweep" in ln]
    assert len(waited) == 1 and "DRE-200" in waited[0], lines


def test_a_bug_move_spends_the_same_fleet_wide_cap():
    """Three bug moves fill the window, and the Urgent card waits."""
    ship = _ship()
    bugs = [bug(f"DRE-90{n}", "P2", confirmed=ship + timedelta(hours=n))
            for n in range(1, 4)]
    board = Board([*bugs, card("DRE-200", raised=ship + timedelta(hours=1))])
    sweep(board)
    assert board.moved() == ["DRE-901", "DRE-902", "DRE-903"]
    with mock.patch.object(reconcile, "REPO_SLUG", "portico"):
        sweep(board)
    assert board.lane("DRE-200") == "Intake"


def test_under_the_cap_p0_then_p1_then_p2_each_oldest_confirmed_first(capsys):
    ship = _ship()
    board = Board([
        bug("DRE-501", "P2", confirmed=ship + timedelta(hours=1)),
        bug("DRE-502", "P1", confirmed=ship + timedelta(hours=9)),
        bug("DRE-503", "P1", confirmed=ship + timedelta(hours=5)),
        bug("DRE-504", "P0", confirmed=ship + timedelta(hours=20)),
        card("DRE-505", raised=ship + timedelta(minutes=1)),
    ])
    sweep(board)
    assert [ident for ident, _body in board.posted] == [
        "DRE-504", "DRE-503", "DRE-502"]
    assert board.moved() == ["DRE-502", "DRE-503", "DRE-504"]
    out = capsys.readouterr().out
    waited = [ln for ln in _fast_path_lines(out) if "waited" in ln]
    assert waited and "DRE-501, DRE-505" in waited[0], waited


# --------------------------------------------------------------------------
# A confirmed P0 or P1 skips the per-sweep count (DRE-10069)
# --------------------------------------------------------------------------
SKIP = "bug-skip:"
KEPT = "Fix it.\n\n**Kept act:** github-secrets\n"


def _skip_lines(out):
    return [ln for ln in out.splitlines() if ln.startswith(SKIP)]


def test_with_the_window_full_a_p0_and_a_p1_move_and_a_p2_waits(capsys):
    cap = reconcile.URGENT_SWEEP_CAP
    board = Board([*_recent_moves(cap), bug("DRE-901", "P0"),
                   bug("DRE-902", "P1"), bug("DRE-903", "P2")])
    assert sweep(board) == {"DRE-901", "DRE-902"}
    assert board.lane("DRE-901") == "Planning"
    assert board.lane("DRE-902") == "Planning"
    assert board.lane("DRE-903") == "Intake"
    # Each with its receipt, opening the fast path's opener, so it counts
    # toward the cross-repo window.
    for ident in ("DRE-901", "DRE-902"):
        notes = board.rule_comments(ident)
        assert len(notes) == 1 and reconcile._is_urgent_receipt(notes[0]), notes
    assert board.rule_comments("DRE-903") == []
    out = capsys.readouterr().out
    assert _skip_lines(out) == [
        f"{SKIP} DRE-901 P0 — moved Intake → Planning past the per-sweep count "
        f"({cap} of {cap})",
        f"{SKIP} DRE-902 P1 — moved Intake → Planning past the per-sweep count "
        f"({cap + 1} of {cap})",
    ]
    waited = [ln for ln in _fast_path_lines(out) if "waited for the next sweep" in ln]
    assert len(waited) == 1 and "DRE-903" in waited[0], waited


def test_the_p2_waits_for_the_next_sweep_and_goes_when_the_window_clears():
    cap = reconcile.URGENT_SWEEP_CAP
    board = Board([*_recent_moves(cap), bug("DRE-901", "P0"), bug("DRE-903", "P2")])
    sweep(board)
    assert board.lane("DRE-903") == "Intake"
    board.age(reconcile.URGENT_WINDOW_MINUTES + 1)
    sweep(board)
    assert board.lane("DRE-903") == "Planning"


def test_the_skip_receipts_count_toward_the_window_for_the_next_sweep():
    """Two skips this sweep, with one slot left: the next repo's sweep finds
    the window over its count and moves no Urgent card."""
    cap = reconcile.URGENT_SWEEP_CAP
    board = Board([*_recent_moves(cap - 1), bug("DRE-901", "P0"),
                   bug("DRE-902", "P1"), card("DRE-200", raised=_ship() + timedelta(hours=1))])
    sweep(board)
    assert {"DRE-901", "DRE-902"} <= set(board.moved())
    with mock.patch.object(reconcile, "REPO_SLUG", "portico"):
        sweep(board)
    assert board.lane("DRE-200") == "Intake"


def test_with_room_a_p0_takes_its_slot_and_prints_no_skip_line(capsys):
    assert sweep(Board([bug("DRE-901", "P0")])) == {"DRE-901"}
    assert _skip_lines(capsys.readouterr().out) == []


def test_with_the_window_full_a_p0_naming_a_kept_act_waits_and_says_why(capsys):
    cap = reconcile.URGENT_SWEEP_CAP
    row = bug("DRE-901", "P0")
    row["description"] = KEPT
    board = Board([*_recent_moves(cap), row])
    assert sweep(board) == set()
    assert board.lane("DRE-901") == "Intake"
    assert board.rule_comments("DRE-901") == []
    assert _skip_lines(capsys.readouterr().out) == [
        f"{SKIP} DRE-901 P0 — no skip: names the kept act github-secrets; "
        "left to the CEO"]


def test_with_the_window_full_a_kept_act_line_naming_no_kept_act_is_not_called_one(
        capsys):
    cap = reconcile.URGENT_SWEEP_CAP
    row = bug("DRE-901", "P0")
    row["description"] = "Fix it.\n\n**Kept act:** not-an-act\n"
    board = Board([*_recent_moves(cap), row])
    assert sweep(board) == set()
    assert board.lane("DRE-901") == "Intake"
    assert _skip_lines(capsys.readouterr().out) == [
        f"{SKIP} DRE-901 P0 — no skip: names something that is not a kept act; "
        "left to the CEO"]


def test_with_the_window_full_a_p0_epic_is_still_never_fast_pathed():
    board = Board([*_recent_moves(reconcile.URGENT_SWEEP_CAP),
                   bug("DRE-401", "P0", children=True)])
    sweep(board)
    assert board.lane("DRE-401") == "Intake"
    assert board.rule_comments("DRE-401") == []


def test_with_the_window_full_a_p1_the_ceo_excluded_stays(console_key):
    board = Board([*_recent_moves(reconcile.URGENT_SWEEP_CAP), bug("DRE-301", "P1")],
                  standing=[_signed_exclusion("DRE-301")])
    sweep(board)
    assert board.lane("DRE-301") == "Intake"
    assert board.rule_comments("DRE-301") == []


def test_with_the_window_full_a_p0_already_moved_in_the_window_is_not_moved_again():
    board = Board([*_recent_moves(reconcile.URGENT_SWEEP_CAP), bug("DRE-901", "P0")])
    sweep(board)
    board.cards["DRE-901"]["state"]["name"] = "Intake"
    sweep(board)
    assert len(board.rule_comments("DRE-901")) == 1


def test_with_the_window_full_a_p0_that_left_intake_is_read_live_first():
    """The live lane read happens before the receipt, skip or not."""
    board = Board([*_recent_moves(reconcile.URGENT_SWEEP_CAP), bug("DRE-901", "P0")])
    with mock.patch.object(reconcile, "_door_lane_still", return_value=False):
        assert sweep(board) == set()
    assert board.rule_comments("DRE-901") == []


def test_with_the_window_full_an_unconfirmed_p0_label_does_not_move():
    board = Board([*_recent_moves(reconcile.URGENT_SWEEP_CAP),
                   bug("DRE-901", label="P0")])
    sweep(board)
    assert board.lane("DRE-901") == "Intake"


# --------------------------------------------------------------------------
# Not moved: a P3 to P5, an unrated bug, an unconfirmed label
# --------------------------------------------------------------------------
@pytest.mark.parametrize("level", ["P3", "P4", "P5"])
def test_a_confirmed_p3_to_p5_bug_at_urgent_is_left_for_the_groomer(level, capsys):
    board = Board([bug("DRE-601", level, priority=reconcile.URGENT_PRIORITY,
                       created=_ship() + timedelta(hours=1))])
    assert sweep(board) == set()
    assert board.lane("DRE-601") == "Intake"
    assert board.posted == []
    lines = _fast_path_lines(capsys.readouterr().out)
    assert any("DRE-601" in ln and level in ln and "groomer" in ln
               for ln in lines), lines


def test_an_unrated_bug_at_urgent_waits_for_its_level(capsys):
    board = Board([bug("DRE-602", priority=reconcile.URGENT_PRIORITY,
                       created=_ship() + timedelta(hours=1))])
    assert sweep(board) == set()
    assert board.lane("DRE-602") == "Intake"
    assert board.posted == []
    lines = _fast_path_lines(capsys.readouterr().out)
    assert any("DRE-602" in ln and "waits for its level" in ln
               and "15 minutes" in ln and TRIAGE_WORKFLOW in ln
               for ln in lines), lines


def test_the_workflow_the_wait_line_names_runs_the_triage_pass():
    """The line's "within 15 minutes" is a fact about a file in this repo,
    never an intention: the workflow it names exists and runs the pass
    (its schedule is pinned by tests/test_bug_triage_workflow.py)."""
    text = (ROOT / ".github" / "workflows" / TRIAGE_WORKFLOW).read_text()
    assert "scripts/bug_triage.py run" in text


def test_a_viewer_read_that_fails_says_the_level_could_not_be_read(
        monkeypatch, capsys):
    """Who the sweep runs as could not be read: a confirmed P2 is not moved,
    the failure is on the read-failure ledger, and the bug's line says its
    level could not be read this pass — not that it waits for triage."""
    monkeypatch.setattr(reconcile, "_read_failures", [])
    board = Board([bug("DRE-604", "P2", priority=reconcile.URGENT_PRIORITY,
                       created=_ship() + timedelta(hours=1))])
    with wired(board), mock.patch.object(
            reconcile.linear_ops, "viewer_id",
            side_effect=reconcile.linear_ops.LinearError("boom")):
        assert reconcile.advance_urgent_intake() == set()
    assert board.lane("DRE-604") == "Intake"
    assert board.posted == []
    assert reconcile._read_failures == ["bug level viewer: boom"]
    lines = [ln for ln in _fast_path_lines(capsys.readouterr().out)
             if "DRE-604" in ln]
    assert lines and all("could not be read this pass" in ln
                         and "15 minutes" not in ln for ln in lines), lines


def test_a_viewer_read_that_is_rate_limited_ends_the_fast_path(monkeypatch):
    monkeypatch.setattr(reconcile, "_read_failures", [])
    board = Board([bug("DRE-605", "P2")])
    with wired(board), mock.patch.object(
            reconcile.linear_ops, "viewer_id",
            side_effect=reconcile.linear_ops.LinearRateLimited("quota")):
        with pytest.raises(reconcile.linear_ops.LinearRateLimited):
            reconcile.advance_urgent_intake()
    assert board.lane("DRE-605") == "Intake"
    assert reconcile._read_failures == []


@pytest.mark.parametrize("by", [None, SOMEONE], ids=["no-receipt", "person-receipt"])
def test_an_unconfirmed_p1_label_at_urgent_waits_for_its_level(by, capsys):
    row = bug("DRE-603", label="P1", priority=reconcile.URGENT_PRIORITY,
              created=_ship() + timedelta(hours=1))
    if by:
        row["comments"].append(_receipt("P1", _ship() + timedelta(hours=2), by=by))
    board = Board([row])
    assert sweep(board) == set()
    assert board.lane("DRE-603") == "Intake"
    assert board.posted == []
    lines = _fast_path_lines(capsys.readouterr().out)
    assert any("DRE-603" in ln and "waits for its level" in ln
               for ln in lines), lines


def test_a_non_bug_urgent_card_still_moves_beside_them():
    board = Board([card("DRE-700", raised=_ship() + timedelta(hours=1)),
                   bug("DRE-701", priority=reconcile.URGENT_PRIORITY,
                       created=_ship() + timedelta(hours=1))])
    assert sweep(board) == {"DRE-700"}


def test_an_intake_with_no_bug_never_asks_who_the_sweep_is():
    board = Board([card("DRE-700", raised=_ship() + timedelta(hours=1))])
    with wired(board), mock.patch.object(
            reconcile.linear_ops, "viewer_id",
            side_effect=AssertionError("asked")) as viewer:
        assert reconcile.advance_urgent_intake() == {"DRE-700"}
    assert viewer.call_count == 0


# --------------------------------------------------------------------------
# The standard names the route
# --------------------------------------------------------------------------
def test_the_card_standard_names_the_bug_route_beside_the_urgent_one():
    text = (ROOT / "standards" / "card-quality.md").read_text()
    start = text.index("**The one route out of Intake")
    para = text[start:text.index("\n\n", start)]
    assert "advance_urgent_intake" in para
    assert "DRE-9969" in para
    assert "confirmed" in para and "P2" in para
    assert "urgent-fast-path:" in para
    assert "URGENT_SWEEP_CAP" in para or "same cap" in para


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-v"]))
