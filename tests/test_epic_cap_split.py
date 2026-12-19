"""RED-first: the epic cap's 15 slots split by initiative (DRE-9949).

The cap stays 15 and its counting rule does not change. What this card adds
is two pure functions over the mandates (`scripts/mandate.py`, DRE-9947):

  * `epic_cap.split(cap, mandates, in_motion_by_initiative) -> Split` —
    `held` and `unused` per DATED initiative (a live mandate whose `ends` is a
    date), `borrowable` for the standing ones, and the fleet's `in_motion`.
  * `epic_cap.room_for(initiative_name, split) -> (bool, reason)`.

A dated initiative has room while its own epics in motion are under its
`epics` and the fleet is under the cap. A standing initiative holds no slot:
it has room while its own epics in motion are under its `epics` and a slot is
free — neither in use nor held unused by a dated initiative. Epics under no
initiative (`None`) or under an initiative with no live mandate count toward
the fleet and hold nothing.

Nothing here reaches Linear: the functions are pure.

Run: cd bureau-pipeline && python3 -m pytest tests/test_epic_cap_split.py -v
"""
from __future__ import annotations

import json
import os
import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")

import epic_cap  # noqa: E402
import mandate  # noqa: E402

CAP = 15


def _mandate(name: str, epics: int, *, standing: bool = False) -> mandate.Mandate:
    return mandate.Mandate(
        initiative=name,
        epics=epics,
        cards_per_epic=12,
        repos=("bureau-pipeline",),
        ends=mandate.STANDING if standing else date(2026, 12, 31),
        kept_acts=(),
        standing=standing,
        comment_id=f"comment-{name}",
        signed_at="2026-12-01T00:00:00.000Z",
    )


def _epics(prefix: str, n: int) -> list[str]:
    return [f"{prefix}-{k}" for k in range(1, n + 1)]


DELTA = "DeltaSolv MVP"
PORTICO = "Portico Launch"
UPKEEP = "Fleet Upkeep"


def _three(delta: int, portico: int, upkeep: int, *, loose: int = 0) -> epic_cap.Split:
    """Two dated initiatives (DeltaSolv MVP holds 2, Portico Launch holds 4)
    and one standing (Fleet Upkeep, up to 3), with `delta`, `portico` and
    `upkeep` epics in motion under each and `loose` under no initiative."""
    mandates = {
        DELTA: _mandate(DELTA, 2),
        PORTICO: _mandate(PORTICO, 4),
        UPKEEP: _mandate(UPKEEP, 3, standing=True),
    }
    by_initiative = {
        DELTA: _epics("D", delta),
        PORTICO: _epics("P", portico),
        UPKEEP: _epics("U", upkeep),
        None: _epics("N", loose),
    }
    return epic_cap.split(CAP, mandates, by_initiative)


# --------------------------------------------------------------------------
# the split itself
# --------------------------------------------------------------------------
def test_split_holds_epics_slots_for_each_dated_initiative_and_none_for_standing():
    s = _three(1, 0, 1, loose=5)
    assert s.held == {DELTA: 2, PORTICO: 4}
    assert s.unused == {DELTA: 1, PORTICO: 4}
    assert s.in_motion == 7
    # 15 - 7 in motion - 5 held unused
    assert s.borrowable == 3


def test_split_unused_never_goes_below_zero_when_an_initiative_is_over_its_count():
    s = epic_cap.split(CAP, {DELTA: _mandate(DELTA, 2)}, {DELTA: _epics("D", 3)})
    assert s.unused == {DELTA: 0}
    assert s.in_motion == 3
    assert s.borrowable == 12


def test_borrowable_never_goes_below_zero():
    mandates = {DELTA: _mandate(DELTA, 10), PORTICO: _mandate(PORTICO, 10)}
    s = epic_cap.split(CAP, mandates, {None: _epics("N", 2)})
    assert s.borrowable == 0


# --------------------------------------------------------------------------
# acceptance criteria
# --------------------------------------------------------------------------
def test_three_initiatives_each_at_their_count_have_no_room_and_the_fleet_stays_under_cap():
    s = _three(2, 4, 3)
    for name in (DELTA, PORTICO, UPKEEP):
        ok, reason = epic_cap.room_for(name, s)
        assert ok is False, (name, reason)
    assert epic_cap.room_for(DELTA, s)[1] == f"2 of 2 {DELTA} epics in motion"
    assert epic_cap.room_for(PORTICO, s)[1] == f"4 of 4 {PORTICO} epics in motion"
    assert epic_cap.room_for(UPKEEP, s)[1] == f"3 of 3 {UPKEEP} epics in motion"
    assert s.in_motion == 9
    assert s.in_motion <= CAP


def test_the_fleet_never_exceeds_the_cap_when_every_start_is_asked_through_room_for():
    """Start epics one at a time, each only when `room_for` says yes, cycling
    through the three initiatives and loose work; the fleet never passes 15."""
    mandates = {
        DELTA: _mandate(DELTA, 9),
        PORTICO: _mandate(PORTICO, 9),
        UPKEEP: _mandate(UPKEEP, 9, standing=True),
    }
    by_initiative: dict = {DELTA: [], PORTICO: [], UPKEEP: []}
    for step in range(60):
        name = (DELTA, PORTICO, UPKEEP)[step % 3]
        ok, _ = epic_cap.room_for(name, epic_cap.split(CAP, mandates, by_initiative))
        if ok:
            by_initiative[name].append(f"{name}-{step}")
        total = epic_cap.split(CAP, mandates, by_initiative).in_motion
        assert total <= CAP
    assert epic_cap.split(CAP, mandates, by_initiative).in_motion == CAP


def test_dated_epics_adding_up_past_the_cap_leave_no_room_once_15_are_in_motion():
    mandates = {
        DELTA: _mandate(DELTA, 10),
        PORTICO: _mandate(PORTICO, 10),
        UPKEEP: _mandate(UPKEEP, 5, standing=True),
    }
    by_initiative = {DELTA: _epics("D", 8), PORTICO: _epics("P", 7)}
    s = epic_cap.split(CAP, mandates, by_initiative)
    assert s.in_motion == 15
    for name in (DELTA, PORTICO, UPKEEP):
        ok, reason = epic_cap.room_for(name, s)
        assert ok is False, (name, reason)
    assert epic_cap.room_for(DELTA, s)[1] == "15 in motion of 15"
    assert epic_cap.room_for(UPKEEP, s)[1] == "15 in motion + 5 held unused of 15"


def test_a_standing_initiative_has_no_room_when_every_free_slot_is_held_unused():
    # 12 in motion (2 DeltaSolv, 1 Portico, 9 loose), Portico holds 3 unused.
    mandates = {
        DELTA: _mandate(DELTA, 2),
        PORTICO: _mandate(PORTICO, 4),
        UPKEEP: _mandate(UPKEEP, 3, standing=True),
    }
    by_initiative = {DELTA: _epics("D", 2), PORTICO: _epics("P", 1),
                     None: _epics("N", 9)}
    s = epic_cap.split(CAP, mandates, by_initiative)
    assert s.borrowable == 0
    assert epic_cap.room_for(UPKEEP, s) == (
        False, "12 in motion + 3 held unused of 15")
    # The dated initiative holding those slots still has room for them.
    assert epic_cap.room_for(PORTICO, s)[0] is True


def test_a_standing_initiative_has_room_for_a_slot_neither_in_use_nor_held():
    mandates = {
        DELTA: _mandate(DELTA, 2),
        PORTICO: _mandate(PORTICO, 4),
        UPKEEP: _mandate(UPKEEP, 3, standing=True),
    }
    by_initiative = {DELTA: _epics("D", 2), PORTICO: _epics("P", 1),
                     None: _epics("N", 8)}
    s = epic_cap.split(CAP, mandates, by_initiative)
    assert s.borrowable == 1
    ok, reason = epic_cap.room_for(UPKEEP, s)
    assert ok is True
    assert "11 in motion + 3 held unused of 15" in reason


def test_a_dated_initiative_below_its_count_has_room_while_the_fleet_is_under_the_cap():
    s = _three(1, 2, 1, loose=10)  # 14 in motion
    assert s.in_motion == 14
    ok, reason = epic_cap.room_for(DELTA, s)
    assert ok is True
    assert f"1 of 2 {DELTA} epics in motion" in reason
    # One more anywhere fills the fleet, and the same initiative has none.
    s = _three(1, 2, 1, loose=11)
    assert epic_cap.room_for(DELTA, s) == (False, "15 in motion of 15")


def test_epics_under_no_initiative_or_an_unmandated_one_count_and_hold_no_slot():
    mandates = {DELTA: _mandate(DELTA, 2)}
    by_initiative = {None: _epics("N", 7), "Old Initiative": _epics("O", 6),
                     DELTA: []}
    s = epic_cap.split(CAP, mandates, by_initiative)
    assert s.in_motion == 13
    assert set(s.held) == {DELTA}
    assert set(s.unused) == {DELTA}
    assert epic_cap.room_for(DELTA, s)[0] is True

    by_initiative = {None: _epics("N", 8), "Old Initiative": _epics("O", 7),
                     DELTA: []}
    s = epic_cap.split(CAP, mandates, by_initiative)
    assert s.in_motion == 15
    assert set(s.held) == {DELTA}
    assert epic_cap.room_for(DELTA, s) == (False, "15 in motion of 15")


def test_a_dated_initiative_missing_from_the_motion_map_counts_as_zero_in_motion():
    s = epic_cap.split(CAP, {DELTA: _mandate(DELTA, 2)}, {None: _epics("N", 13)})
    assert s.unused == {DELTA: 2}
    assert epic_cap.room_for(DELTA, s)[0] is True


def test_room_for_no_initiative_or_an_unmandated_one_answers_no_live_mandate():
    s = epic_cap.split(CAP, {DELTA: _mandate(DELTA, 2)},
                       {None: _epics("N", 1), "Old Initiative": _epics("O", 1)})
    assert epic_cap.room_for(None, s) == (False, "no initiative has no live mandate")
    assert epic_cap.room_for("Old Initiative", s) == (
        False, "Old Initiative has no live mandate")


@pytest.mark.committed_epic_cap
def test_the_split_leaves_the_cap_file_as_the_ceo_set_it():
    """The split reads the cap and never writes it. The CEO took the cap out
    of the way on 2026-12-19 (DRE-11631), so the committed file holds 999."""
    doc = json.loads((ROOT / "config" / "epic-cap.json").read_text(encoding="utf-8"))
    assert doc["cap"] == 999
    assert epic_cap.load()["cap"] == 999
