"""RED-first: the sweep starts a confirmed P0 or P1 bug epic with the counts,
the capacity and the admission limit full (DRE-10068).

Three callers in `scripts/reconcile.py`:

  * `_shadow_decisions`, which the shadow and the live start both decide
    through, hands a Bug epic in one project its project's standing Bugs and
    defects initiative and mandate (`bug_initiative`) and its confirmed level
    (`bug_level.confirmed_level`), in place of its Linear initiative;
  * `start_auto_epics` starts a `bug-skips-limits` decision past the fleet's
    cap, with `epic_cap.bug_started_receipt`, and keeps the floor for every
    other start;
  * `ask_cap_for_released_epic` hands the cap who this sweep is
    (`bug_viewer`), and for a confirmed P0 or P1 makes no admission read.

The fakes are the shadow and live suites' counting Linear
(`test_reconcile_auto_start_shadow.Linear`, `test_reconcile_auto_start_live.LiveLinear`),
and the admission suite's switch and board (`test_epic_cap_admission`).

Run: cd bureau-pipeline && python3 -m pytest tests/test_reconcile_bug_epic_start.py -v
"""
from __future__ import annotations

import sys
from pathlib import Path
from unittest import mock
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

from test_reconcile_auto_start_shadow import (  # noqa: E402
    DELTA,
    FOUNDRY,
    ME,
    Epic,
    Linear,
    _comment,
    _labels,
    _passed,
    _shadow,
    _spy,
    _world,  # noqa: F401 — the autouse fixture: the owner's slug, clean ledgers
)
from test_reconcile_auto_start_live import (  # noqa: E402
    LiveLinear,
    _live,
    _moving,
    _person_steps,
    _summary,
)
from test_epic_cap_admission import (  # noqa: E402
    ADMISSION_CAP,
    _Admission,
    _admission_line,
    _in_motion,
    _switch,
)
from test_epic_cap_bug_skip import ME as CAP_ME  # noqa: E402
from test_epic_cap_bug_skip import bug_epic  # noqa: E402

import admission  # noqa: E402
import auto_start  # noqa: E402
import bug_initiative  # noqa: E402
import epic_cap  # noqa: E402
import linear_ops  # noqa: E402
import pipeline_act  # noqa: E402
import reconcile  # noqa: E402

#: The cap every test reads: `tests/conftest.py` points `epic_cap.CAP_PATH` at
#: a copy holding 15, whatever the committed file holds (DRE-11631).
CAP = 15
BUGS = bug_initiative.name("bureau-pipeline")
RUN = "https://github.com/dreadnought-foundry/bureau-pipeline/actions/runs/1"


def bug(ident: str, level: str, *, receipt: bool = True, initiative=FOUNDRY,
        kids: int = 2) -> Epic:
    """A Bug epic in bureau-pipeline at `bug-level:<level>`, whose Linear
    initiative (`FOUNDRY` by default) has no mandate on record, carrying the
    pipeline's receipt for its level unless `receipt` is False."""
    said = [_comment(f"🐞 bug-level: {level} · confirmed by the critic · run {RUN}",
                     120, ME)] if receipt else []
    epic = Epic(ident, initiative=initiative, thread=[*_passed(), *said], kids=kids)
    epic.card["labels"] = _labels("Bug", "repo:bureau-pipeline", f"bug-level:{level}")
    return epic


def _line(lines, ident) -> str:
    (found,) = [l for l in lines if l.startswith(f"{auto_start.TAG} {ident} ")]
    return found


# --------------------------------------------------------------------------- #
# the shadow — `_shadow_decisions` hands a bug its standing initiative          #
# --------------------------------------------------------------------------- #

def test_a_confirmed_p0_is_decided_under_its_bugs_initiative_beside_an_epic(capsys):
    linear = Linear([bug("DRE-301", "P0"), Epic("DRE-302")])
    lines = _shadow(linear, capsys)
    assert _line(lines, "DRE-301").startswith(
        f"auto-start: DRE-301 would start — confirmed bug, limits skipped: P0 bug "
        f"under {BUGS}'s standing mandate; 2 cards; ")
    assert _line(lines, "DRE-302").startswith(
        f"auto-start: DRE-302 would start — all five hold: {DELTA[1]}'s mandate; ")
    assert linear.asked.count("viewer") == 1


def test_a_bug_with_no_bugs_initiative_keeps_its_linear_one(capsys):
    """A Bug card with no routable `repo:` label has no standing initiative,
    so it is decided under its Linear one — FOUNDRY, with no mandate."""
    epic = bug("DRE-301", "P0")
    epic.card["labels"] = _labels("Bug", "bug-level:P0")
    lines = _shadow(Linear([epic]), capsys)
    assert _line(lines, "DRE-301").startswith(
        "auto-start: DRE-301 would wait (left for the CEO) — condition 2 live-mandate: "
        f"{FOUNDRY[1]} has no live mandate")


def test_two_p2_bug_epics_of_one_project_share_its_one_slot(capsys):
    lines = _shadow(Linear([bug("DRE-301", "P2"), bug("DRE-302", "P2")]), capsys)
    assert _line(lines, "DRE-301").startswith(
        f"auto-start: DRE-301 would start — all five hold: {BUGS}'s mandate; ")
    assert _line(lines, "DRE-302").startswith(
        "auto-start: DRE-302 would wait (queued) — condition 3 fits-mandate: no slot "
        f"for {BUGS} — 1 of 1 {BUGS} epics in motion")


@pytest.mark.parametrize("epic", [
    lambda: bug("DRE-301", "P2"), lambda: bug("DRE-301", "P0", receipt=False)],
    ids=["p2", "p0-no-receipt"])
def test_a_p2_or_unconfirmed_p0_waits_at_condition_5_under_its_bugs_initiative(
        epic, capsys):
    # The shadow reads the real admission cap: fill it.
    linear = Linear([epic()], board=_person_steps(admission.load()["cap"]))
    with _spy(auto_start, "decide") as calls:
        lines = _shadow(linear, capsys)
    ((inputs,), _), = calls
    assert inputs.initiative.name == BUGS
    assert inputs.mandate == bug_initiative.mandate_of("bureau-pipeline")
    assert inputs.bug_level in ("P2", None)
    assert _line(lines, "DRE-301").startswith(
        "auto-start: DRE-301 would wait (queued) — condition 5 admission-room: ")


def test_a_non_bug_epic_is_handed_no_bug_level(capsys):
    with _spy(auto_start, "decide") as calls:
        _shadow(Linear([Epic("DRE-302")]), capsys)
    ((inputs,), _), = calls
    assert inputs.bug_level is None
    assert inputs.initiative.name == DELTA[1]


# --------------------------------------------------------------------------- #
# the live start — the floor is skipped for a bug, and kept for the rest       #
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("bug_id,other_id", [("DRE-301", "DRE-302"), ("DRE-303", "DRE-302")],
                         ids=["bug-first", "bug-second"])
def test_with_the_fleet_full_a_confirmed_p0_starts_and_an_all_five_epic_waits(
        bug_id, other_id, capsys):
    real = auto_start.decide
    forced = auto_start.Decision(auto_start.START, 0, "all-five", "forced")
    linear = LiveLinear([bug(bug_id, "P0"), Epic(other_id)], moving=_moving(CAP))
    with mock.patch.object(auto_start, "decide",
                           lambda inputs: forced if inputs.identifier == other_id
                           else real(inputs)):
        lines = _live(linear, capsys)
    assert [c[1] for c in linear.calls if c[0] == "cmd_advance"] == [bug_id]
    started = _line(lines, bug_id)
    prefix = f"auto-start: {bug_id} started — confirmed bug, limits skipped: "
    assert started.startswith(prefix)
    reason = started[len(prefix):]
    assert linear.comments == [(bug_id, pipeline_act.receipt(
        epic_cap.STARTED_ACT, epic_cap.bug_started_receipt(reason, CAP + 1, CAP)))]
    assert _line(lines, other_id) == (
        f"auto-start: {other_id} waits (queued) — condition 3 fits-mandate: the fleet "
        f"is at its cap of {CAP} epics in motion")
    assert _summary(lines) == (
        f"auto-start: live — 2 decided, 1 started, 1 queued, 0 left for the CEO; "
        f"{CAP + 1} of {CAP} in motion")


def test_a_confirmed_p0_naming_a_kept_act_is_left_for_the_ceo(capsys):
    epic = bug("DRE-301", "P0")
    epic.kids[1]["description"] = "Fix it.\n\n**Kept act:** github-secrets\n"
    linear = LiveLinear([epic], moving=_moving(CAP))
    lines = _live(linear, capsys)
    assert _line(lines, "DRE-301").startswith(
        "auto-start: DRE-301 waits (left for the CEO) — condition 4 no-kept-act: ")
    assert not [c for c in linear.calls if c[0] == "cmd_advance"]
    assert linear.comments == []


# --------------------------------------------------------------------------- #
# the sweep's ask for an epic a blocker released                               #
# --------------------------------------------------------------------------- #

RELEASED, BLOCKER = "DRE-9100", "DRE-8400"
APPROVED_AT = "2026-12-10T17:00:00.000Z"


class Released:
    """`ask_cap_for_released_epic`'s reads and writes, for an approved epic
    `BLOCKER` released, with the fleet at its cap of `CAP`."""

    def __init__(self, epic: dict, *, viewer=CAP_ME):
        self.epic = epic
        self.viewer = viewer
        self.writes: list[tuple] = []

    def fleet_state(self) -> dict:
        return {"cap": CAP, "count_rollup_parents": False,
                "in_motion": _in_motion(CAP), "waiting": []}

    def read_epic(self, identifier: str) -> dict:
        return dict(self.epic)

    def who(self):
        if isinstance(self.viewer, BaseException):
            raise self.viewer
        return self.viewer

    def ask(self, board: _Admission, switch_path: str):
        record = {"identifier": RELEASED, "inverseRelations": {"nodes": [
            {"type": "blocks", "issue": {"identifier": BLOCKER, "state": {"name": "Done"}}}]}}
        with patch.object(reconcile, "epic_records", side_effect=lambda ids: {RELEASED: record}), \
                patch.object(epic_cap, "fleet_state", side_effect=self.fleet_state), \
                patch.object(epic_cap, "read_epic", side_effect=self.read_epic), \
                patch.object(linear_ops, "viewer_id", side_effect=self.who), \
                patch.object(linear_ops, "add_label",
                             side_effect=lambda i, n: self.writes.append(("label", i, n))), \
                patch.object(linear_ops, "cmd_comment",
                             side_effect=lambda i, b, *a, **k: self.writes.append(
                                 ("comment", i, b))), \
                patch.object(linear_ops, "cmd_advance",
                             side_effect=lambda i, t, f, *a, **k: self.writes.append(
                                 ("advance", i, t))):
            patchers = board.patches(switch_path)
            for p in patchers:
                p.start()
            try:
                return reconcile.ask_cap_for_released_epic(RELEASED, APPROVED_AT, [])
            finally:
                for p in reversed(patchers):
                    p.stop()


def test_a_released_confirmed_p0_starts_with_the_fleet_full_and_no_admission_read(
        tmp_path, capsys):
    asked = Released(bug_epic("P0", ident=RELEASED))
    board = _Admission(ADMISSION_CAP)
    answer = asked.ask(board, _switch(tmp_path, live=True))
    assert answer == "start"
    assert board.reads == 0
    fleet = asked.fleet_state()
    assert asked.writes == [("comment", RELEASED, pipeline_act.receipt(
        epic_cap.STARTED_ACT, epic_cap.released_started_receipt(fleet, RELEASED, [BLOCKER])))]
    assert "rule 0:" in capsys.readouterr().err
    assert not reconcile._read_failures and not reconcile._write_failures


def test_a_released_p2_bug_is_queued_as_before(tmp_path, capsys):
    asked = Released(bug_epic("P2", ident=RELEASED))
    board = _Admission(ADMISSION_CAP)
    assert asked.ask(board, _switch(tmp_path, live=True)) == "queue"
    assert board.reads == 1
    assert [w[0] for w in asked.writes] == ["label", "comment", "advance"]
    # As DRE-10075 left it: the admission limit's own queued body.
    assert asked.writes[1][2] == pipeline_act.receipt(
        epic_cap.QUEUED_ACT,
        epic_cap.admission_queued_receipt(1, 1, _admission_line(ADMISSION_CAP)))


def test_a_released_p0_is_queued_when_the_viewer_read_fails(tmp_path, capsys):
    asked = Released(bug_epic("P0", ident=RELEASED),
                     viewer=linear_ops.LinearError("HTTP 500"))
    board = _Admission(ADMISSION_CAP)
    assert asked.ask(board, _switch(tmp_path, live=True)) == "queue"
    assert board.reads == 1
    assert [w[0] for w in asked.writes] == ["label", "comment", "advance"]
    assert any("bug level viewer" in f and "HTTP 500" in f
               for f in reconcile._read_failures)


def test_a_released_epic_that_is_no_bug_reads_no_viewer(tmp_path, capsys):
    asked = Released({k: v for k, v in bug_epic("P0", ident=RELEASED).items()
                      if k not in ("labels", "comments")},
                     viewer=AssertionError("the viewer was read for an epic that is no bug"))
    assert asked.ask(_Admission(ADMISSION_CAP), _switch(tmp_path, live=True)) == "queue"


@pytest.mark.parametrize("where", ["viewer", "fleet_state", "read_epic"])
def test_a_rate_limit_on_any_of_the_caps_reads_is_raised_not_ledgered(tmp_path, where):
    """A quota exhaustion is the run's own exit code (DRE-2923), whichever of
    the cap's reads met it — the viewer `bug_viewer` reads, the fleet, or the
    asked epic — never a read failure ledgered and the epic left unasked."""
    limited = linear_ops.LinearRateLimited("rate limited: 2500 requests/hour")

    class Limited(Released):
        def fleet_state(self):
            if where == "fleet_state":
                raise limited
            return super().fleet_state()

        def read_epic(self, identifier):
            if where == "read_epic":
                raise limited
            return super().read_epic(identifier)

    asked = Limited(bug_epic("P0", ident=RELEASED),
                    viewer=limited if where == "viewer" else CAP_ME)
    with pytest.raises(linear_ops.LinearRateLimited):
        asked.ask(_Admission(ADMISSION_CAP), _switch(tmp_path, live=True))
    assert asked.writes == []
    assert not reconcile._read_failures


# --------------------------------------------------------------------------- #
# `start_queued_epics` — knowingly left out                                    #
# --------------------------------------------------------------------------- #

def test_start_queued_epics_says_why_it_reads_no_bug_level():
    doc = " ".join((reconcile.start_queued_epics.__doc__ or "").split())
    assert "confirmed P0 or P1 bug epic" in doc
    assert "epic_cap.WAITING_QUERY" in doc
    assert "epic_cap.py decide" in doc
