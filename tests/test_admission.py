"""RED-first: the admission limit as a count with its cap in config (DRE-9948).

New epics start only while open person-steps plus unproven epics stay under a
cap. This card builds the count and the cap and nothing that acts on them:

  * `admission.count(records, *, at=None)` counts open person-steps (an open,
    non-epic, non-proof card carrying a person mark or sitting in the lane a
    person's work lands in, `Hand-work`) and unproven epics (a parent with an
    open PROOF child and no open child an agent builds). With `at`, every
    record is first set to its lane as of `at`.
  * `admission.room(count, cap)` answers room only while `total < cap`.
  * `config/admission.json` holds the cap, read by `admission.load()`, which
    raises on a file that is not its shape.
  * `admission.read()` reads today's open cards through `door_reads.board`.
  * `admission.read_between(start, end)` is the one new Linear read: every
    card open at some moment in `[start, end]`.
  * `admission.line(count, cap)` and `python3 scripts/admission.py show`.

Nothing here reaches Linear.

Run: cd bureau-pipeline && python3 -m pytest tests/test_admission.py -v
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")

import admission  # noqa: E402
import bureau_read  # noqa: E402
import door_reads  # noqa: E402
import lane_contract  # noqa: E402
import linear_ops  # noqa: E402


# --------------------------------------------------------------------------- #
# records                                                                      #
# --------------------------------------------------------------------------- #

def card(ident, *, title=None, state="Queued", labels=(), parent=None,
         created="2026-10-01T00:00:00.000Z", completed=None, canceled=None,
         children=0):
    return {
        "identifier": ident,
        "title": title or f"build {ident}",
        "state": {"name": state},
        "labels": {"nodes": [{"name": n} for n in labels]},
        "parent": {"identifier": parent} if parent else None,
        "createdAt": created,
        "completedAt": completed,
        "canceledAt": canceled,
        "children": {"nodes": [{"id": f"c{i}"} for i in range(children)]},
    }


def proof(ident, parent, **kw):
    return card(ident, title=f"PROOF: {ident} works live", parent=parent, **kw)


# --------------------------------------------------------------------------- #
# count — person-steps                                                         #
# --------------------------------------------------------------------------- #

def test_counts_an_open_person_marked_card():
    got = admission.count([card("DRE-1", labels=("hand-built",))])
    assert got == admission.Count(person_steps=1, unproven_epics=0, total=1)


@pytest.mark.parametrize("mark", ["operator-step", "no-code", "hand-built"])
def test_every_person_mark_counts(mark):
    assert admission.count([card("DRE-1", labels=(mark,))]).person_steps == 1


# A WORKBENCH card carries no mark at all — `config/routing-verdicts.json`
# gives it `marks: []` and nothing automatic writes `hand-built` (DRE-6227) —
# so the lane it waits in is what says a person builds it (review of #1711).
PERSON_LANE = "Hand-work"


def test_the_person_lanes_are_the_destinations_of_the_person_verdicts():
    assert admission.person_lanes() == (PERSON_LANE,)
    assert PERSON_LANE in lane_contract.lane_names()


def test_an_unmarked_open_card_in_the_person_lane_is_a_person_step():
    assert admission.count([card("DRE-1", state=PERSON_LANE)]) == admission.Count(1, 0, 1)


def test_the_same_unmarked_card_in_the_queue_is_not_a_person_step():
    """The pair with the test above: the lane is what counts, not the label."""
    assert admission.count([card("DRE-1", state="Queued")]) == admission.Count(0, 0, 0)


def test_a_marked_card_in_the_person_lane_counts_once():
    rec = card("DRE-1", state=PERSON_LANE, labels=("operator-step", "no-code"))
    assert admission.count([rec]) == admission.Count(1, 0, 1)


def test_a_proof_or_an_epic_in_the_person_lane_is_not_a_person_step():
    records = [card("DRE-2", title="PROOF: it works", state=PERSON_LANE),
               card("DRE-3", title="[EPIC] big", state=PERSON_LANE, children=2)]
    assert admission.count(records).person_steps == 0


def test_leaves_out_a_proof_an_epic_a_closed_card_and_an_unmarked_buildable():
    records = [
        # a proof carrying a person mark is still a proof, not a person-step
        card("DRE-2", title="PROOF: it works", labels=("hand-built",)),
        # an epic carrying a person mark
        card("DRE-3", title="[EPIC] big", labels=("hand-built",), children=2),
        # a marked card that is closed, in every closed lane
        card("DRE-4", state="Done", labels=("hand-built",)),
        card("DRE-5", state="Canceled", labels=("no-code",)),
        card("DRE-6", state="Duplicate", labels=("operator-step",)),
        # an unmarked buildable card
        card("DRE-7"),
    ]
    assert admission.count(records) == admission.Count(0, 0, 0)


# --------------------------------------------------------------------------- #
# count — unproven epics                                                       #
# --------------------------------------------------------------------------- #

def test_a_parent_with_an_open_proof_and_no_open_buildable_child_is_one_unproven_epic():
    records = [
        proof("DRE-11", "DRE-10"),
        card("DRE-12", parent="DRE-10", state="Done"),
    ]
    got = admission.count(records)
    assert got == admission.Count(person_steps=0, unproven_epics=1, total=1)


def test_a_parent_with_two_open_proofs_counts_once():
    records = [proof("DRE-11", "DRE-10"), proof("DRE-12", "DRE-10")]
    assert admission.count(records).unproven_epics == 1


def test_a_parent_with_an_open_buildable_child_is_not_unproven():
    records = [proof("DRE-11", "DRE-10"), card("DRE-12", parent="DRE-10")]
    assert admission.count(records).unproven_epics == 0


def test_a_parent_whose_only_proof_is_closed_is_not_unproven():
    records = [proof("DRE-11", "DRE-10", state="Done")]
    assert admission.count(records).unproven_epics == 0


def test_an_unmarked_person_lane_child_does_not_prove_its_parent():
    """A WORKBENCH child is a person's work, not a build an agent finishes, so
    the parent still waits on its proof — and the child is a person-step."""
    records = [proof("DRE-11", "DRE-10", state=PERSON_LANE),
               card("DRE-12", parent="DRE-10", state=PERSON_LANE)]
    assert admission.count(records) == admission.Count(1, 1, 2)
    # with the person-lane child gone the parent is still one unproven epic
    assert admission.count(records[:1]) == admission.Count(0, 1, 1)


def test_a_person_step_beside_an_open_proof_counts_in_both_columns():
    """A person-marked child is not buildable, so its parent is still waiting
    on its proof alone — and the child is itself an open person-step."""
    records = [proof("DRE-11", "DRE-10"),
               card("DRE-12", parent="DRE-10", labels=("hand-built",))]
    assert admission.count(records) == admission.Count(1, 1, 2)


# --------------------------------------------------------------------------- #
# count — what is not a step a person must take (DRE-10417)                    #
# --------------------------------------------------------------------------- #
# On 12-12 the count read 75 against a cap of 70, and 20 of the 53
# person-steps were nothing a person could take: 16 cards in Intake (15 of
# them `hand-built`) and the 4 standing notice cards that never close.

def _standing_file(tmp_path, *idents) -> str:
    """A `config/hand-work-age.json` in its committed shape, naming `idents`."""
    path = tmp_path / "hand-work-age.json"
    path.write_text(json.dumps({
        "_readme": "a fixture", "hours": 24,
        "standing": [{"card": i, "why": "a fixture notice card"} for i in idents],
    }), encoding="utf-8")
    return str(path)


def test_the_intake_lane_is_a_lane_of_the_contract():
    assert admission.INTAKE_LANE == "Intake"
    assert admission.INTAKE_LANE in lane_contract.lane_names()


def test_a_hand_built_card_in_intake_is_not_a_person_step():
    rec = card("DRE-1", state=admission.INTAKE_LANE, labels=("hand-built",))
    assert admission.count([rec]) == admission.Count(0, 0, 0)
    # the pair: the same card planned and queued is still a person-step
    queued = card("DRE-1", state="Queued", labels=("hand-built",))
    assert admission.count([queued]) == admission.Count(1, 0, 1)


@pytest.mark.parametrize("mark", ["operator-step", "no-code", "hand-built"])
def test_a_card_in_intake_is_not_a_person_step_whatever_its_marks(mark):
    rec = card("DRE-1", state=admission.INTAKE_LANE, labels=(mark,))
    assert admission.count([rec]).person_steps == 0


def test_with_at_a_card_in_intake_then_and_today_is_not_a_person_step():
    rec = card("DRE-1", state=admission.INTAKE_LANE, labels=("hand-built",),
               created="2026-10-20T00:00:00.000Z")
    assert admission.count([rec], at="2026-11-01T12:00:00.000Z").person_steps == 0


def test_standing_cards_are_read_from_the_committed_hand_work_age_file():
    assert admission.STANDING_PATH == str(ROOT / "config" / "hand-work-age.json")
    with open(admission.STANDING_PATH, encoding="utf-8") as fh:
        declared = {row["card"] for row in json.load(fh)["standing"]}
    assert declared  # the committed list is not empty
    assert admission.standing_cards() == frozenset(declared)


def test_the_committed_standing_cards_in_hand_work_are_not_person_steps():
    with open(admission.STANDING_PATH, encoding="utf-8") as fh:
        declared = sorted(row["card"] for row in json.load(fh)["standing"])
    records = [card(i, state=PERSON_LANE) for i in declared]
    assert admission.count(records) == admission.Count(0, 0, 0)


def test_a_card_the_standing_file_names_drops_out_and_one_it_does_not_stays(
        monkeypatch, tmp_path):
    """The list is the file, read on every call — point the reader at another
    file and the card it names drops out, while its neighbour stays."""
    monkeypatch.setattr(admission, "STANDING_PATH", _standing_file(tmp_path, "DRE-50"))
    records = [card("DRE-50", state=PERSON_LANE), card("DRE-51", state=PERSON_LANE)]
    assert admission.count(records) == admission.Count(1, 0, 1)
    # the same file now names the other card: read again, not cached
    _standing_file(tmp_path, "DRE-51")
    assert admission.count(records) == admission.Count(1, 0, 1)
    _standing_file(tmp_path)
    assert admission.count(records) == admission.Count(2, 0, 2)


def test_a_standing_card_carrying_a_person_mark_is_not_a_person_step(monkeypatch, tmp_path):
    monkeypatch.setattr(admission, "STANDING_PATH", _standing_file(tmp_path, "DRE-50"))
    rec = card("DRE-50", state="Queued", labels=("operator-step",))
    assert admission.count([rec]).person_steps == 0


def test_the_code_names_no_standing_card():
    """The list lives in the reviewed config, never as identifiers in code."""
    source = (ROOT / "scripts" / "admission.py").read_text(encoding="utf-8")
    with open(admission.STANDING_PATH, encoding="utf-8") as fh:
        for row in json.load(fh)["standing"]:
            assert row["card"] not in source


@pytest.mark.parametrize("content", [
    None,                                    # the file is missing
    "{not json",                             # it is not JSON
    json.dumps({"hours": 24}),               # it has no standing list
    json.dumps({"standing": [{"why": "no card"}]}),  # an entry with no card
    json.dumps({"standing": "DRE-50"}),      # the list is not a list of entries
])
def test_an_unread_standing_list_excludes_nothing_and_says_so_once(
        monkeypatch, tmp_path, capsys, content):
    path = tmp_path / "hand-work-age.json"
    if content is not None:
        path.write_text(content, encoding="utf-8")
    monkeypatch.setattr(admission, "STANDING_PATH", str(path))
    records = [card("DRE-50", state=PERSON_LANE), card("DRE-51", state=PERSON_LANE),
               card("DRE-52", labels=("operator-step",))]
    assert admission.standing_cards() == frozenset()
    capsys.readouterr()
    # the count is what it is without the exclusion: every card counted
    assert admission.count(records) == admission.Count(3, 0, 3)
    err = capsys.readouterr().err
    assert err.count("\n") == 1, err
    assert "standing" in err and "no card is excluded" in err


def test_operator_step_and_workbench_cards_in_hand_work_still_count(monkeypatch, tmp_path):
    """Every other rule stays: an `operator-step` card and an unmarked
    WORKBENCH card waiting in Hand-work are each a person-step, beside a
    standing card the list names that is not."""
    monkeypatch.setattr(admission, "STANDING_PATH", _standing_file(tmp_path, "DRE-50"))
    records = [card("DRE-50", state=PERSON_LANE),
               card("DRE-60", state=PERSON_LANE, labels=("operator-step",)),
               card("DRE-61", state=PERSON_LANE)]
    assert admission.count(records) == admission.Count(2, 0, 2)


def test_a_standing_or_intake_card_leaves_the_unproven_epic_rule_alone(monkeypatch, tmp_path):
    monkeypatch.setattr(admission, "STANDING_PATH", _standing_file(tmp_path, "DRE-50"))
    records = [proof("DRE-11", "DRE-10"),
               card("DRE-50", state=PERSON_LANE),
               card("DRE-12", state=admission.INTAKE_LANE, labels=("hand-built",))]
    assert admission.count(records) == admission.Count(0, 1, 1)


def test_the_hand_work_age_readme_says_admission_reads_standing():
    with open(admission.STANDING_PATH, encoding="utf-8") as fh:
        readme = json.load(fh)["_readme"]
    assert "scripts/admission.py" in readme


# --------------------------------------------------------------------------- #
# count — at a past time                                                       #
# --------------------------------------------------------------------------- #

T = "2026-11-01T12:00:00.000Z"
BEFORE = "2026-10-20T00:00:00.000Z"
AFTER = "2026-11-10T00:00:00.000Z"


def test_with_at_a_card_created_after_at_is_not_counted():
    rec = card("DRE-1", labels=("hand-built",), created=AFTER)
    assert admission.count([rec], at=T).total == 0
    assert admission.count([rec]).total == 1


def test_with_at_a_card_closed_before_at_is_not_counted():
    done = card("DRE-1", labels=("hand-built",), created=BEFORE,
                state="Done", completed="2026-10-25T00:00:00.000Z")
    canceled = card("DRE-2", labels=("hand-built",), created=BEFORE,
                    state="Canceled", canceled="2026-10-25T00:00:00.000Z")
    duplicate = card("DRE-3", labels=("hand-built",), created=BEFORE,
                     state="Duplicate", canceled="2026-10-25T00:00:00.000Z")
    assert admission.count([done, canceled, duplicate], at=T).total == 0


def test_with_at_a_card_closed_exactly_at_at_is_not_counted():
    rec = card("DRE-1", labels=("hand-built",), created=BEFORE,
               state="Done", completed=T)
    assert admission.count([rec], at=T).total == 0


def test_with_at_a_card_closed_after_at_is_counted():
    rec = card("DRE-1", labels=("hand-built",), created=BEFORE,
               state="Done", completed=AFTER)
    assert admission.count([rec], at=T).person_steps == 1
    # read as it stands today, it is closed
    assert admission.count([rec]).total == 0


def test_with_at_a_duplicate_closed_after_at_by_its_canceled_at_is_counted():
    rec = card("DRE-1", labels=("hand-built",), created=BEFORE,
               state="Duplicate", canceled=AFTER)
    assert admission.count([rec], at=T).person_steps == 1


def test_with_at_a_build_child_open_then_and_done_today_keeps_its_parent_proven():
    records = [
        proof("DRE-11", "DRE-10", created=BEFORE),
        card("DRE-12", parent="DRE-10", created=BEFORE,
             state="Done", completed=AFTER),
    ]
    assert admission.count(records, at=T).unproven_epics == 0
    # today the build is Done, so the parent is unproven
    assert admission.count(records).unproven_epics == 1


def test_with_at_a_proof_open_then_and_done_today_counts_its_parent():
    records = [
        proof("DRE-11", "DRE-10", created=BEFORE, state="Done", completed=AFTER),
        card("DRE-12", parent="DRE-10", created=BEFORE,
             state="Done", completed="2026-10-25T00:00:00.000Z"),
    ]
    assert admission.count(records, at=T) == admission.Count(0, 1, 1)
    assert admission.count(records).unproven_epics == 0


def test_with_at_an_open_lane_today_is_kept():
    """A record open at T and open today keeps its lane. An unmarked card in
    the person lane is a person-step by its lane alone, so this fails the
    moment the copy stops keeping the lane."""
    rec = card("DRE-1", created=BEFORE, state=PERSON_LANE)
    assert admission.count([rec], at=T) == admission.Count(1, 0, 1)
    # the same card's parent, waiting on its proof, is still unproven at T
    records = [proof("DRE-11", "DRE-10", created=BEFORE),
               card("DRE-12", parent="DRE-10", created=BEFORE, state=PERSON_LANE)]
    assert admission.count(records, at=T) == admission.Count(1, 1, 2)


def test_with_at_an_unmarked_card_closed_since_is_read_as_agent_work():
    """The decided case: a record closed today has lost the lane it held at
    T, and the read carries no lane history, so it is read as of T in the
    queue and only its marks can make it a person-step. Most closed unmarked
    cards are an agent's builds, so the queue is the likelier lane; a
    WORKBENCH card closed since is the one it misreads."""
    unmarked = card("DRE-1", created=BEFORE, state="Done", completed=AFTER)
    marked = card("DRE-2", created=BEFORE, state="Done", completed=AFTER,
                  labels=("operator-step",))
    assert admission.count([unmarked], at=T) == admission.Count(0, 0, 0)
    assert admission.count([marked], at=T) == admission.Count(1, 0, 1)
    # closed since, it proves its parent at T as a build would
    records = [proof("DRE-11", "DRE-10", created=BEFORE),
               card("DRE-12", parent="DRE-10", created=BEFORE,
                    state="Done", completed=AFTER)]
    assert admission.count(records, at=T).unproven_epics == 0


def test_with_at_a_time_without_its_zone_raises():
    """A naive time read as UTC would shift a replay by up to eight hours."""
    from datetime import datetime
    rec = card("DRE-1", labels=("hand-built",), created=BEFORE)
    with pytest.raises(ValueError):
        admission.count([rec], at=datetime(2026, 11, 1, 12))
    with pytest.raises(ValueError):
        admission.count([rec], at="2026-11-01T12:00:00")


def test_with_at_the_records_passed_in_are_not_changed():
    records = [
        proof("DRE-11", "DRE-10", created=BEFORE, state="Done", completed=AFTER),
        card("DRE-12", parent="DRE-10", created=BEFORE,
             state="Canceled", canceled="2026-10-25T00:00:00.000Z"),
    ]
    before = json.dumps(records, sort_keys=True)
    admission.count(records, at=T)
    assert json.dumps(records, sort_keys=True) == before


def test_at_takes_a_datetime_as_well_as_text():
    from datetime import datetime, timezone
    rec = card("DRE-1", labels=("hand-built",), created=BEFORE,
               state="Done", completed=AFTER)
    when = datetime(2026, 11, 1, 12, tzinfo=timezone.utc)
    assert admission.count([rec], at=when).person_steps == 1


# --------------------------------------------------------------------------- #
# room                                                                         #
# --------------------------------------------------------------------------- #

def test_room_below_the_cap():
    ok, reason = admission.room(admission.Count(30, 39, 69), 70)
    assert ok is True
    assert "69" in reason and "70" in reason


def test_no_room_at_the_cap():
    ok, reason = admission.room(admission.Count(35, 35, 70), 70)
    assert ok is False
    assert "70" in reason


def test_no_room_above_the_cap():
    ok, _ = admission.room(admission.Count(40, 40, 80), 70)
    assert ok is False


# --------------------------------------------------------------------------- #
# the cap file                                                                 #
# --------------------------------------------------------------------------- #

def test_the_committed_cap_is_a_positive_whole_number_with_its_pt_time():
    doc = admission.load()
    assert isinstance(doc["cap"], int) and not isinstance(doc["cap"], bool)
    assert doc["cap"] >= 1
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2} PT", doc["decided"])
    assert doc["decided_by"].strip()
    assert doc["why"].strip()


def test_the_committed_cap_is_the_ceos_own_number():
    """The cap was 70 from 2026-12-09 07:26 PT, the plan's recommendation,
    accepted when the CEO approved DRE-9942. On 2026-12-15 08:38 PT he raised
    it to 87 by name (DRE-10857), so the epics he had approved could start
    while 74 were open. The file keeps both: the number now, and where the
    old one came from."""
    doc = admission.load()
    assert doc["cap"] == 87
    assert doc["decided"] == "2026-12-15 08:38 PT"
    assert doc["decided_by"] == "the CEO"
    assert "DRE-10857" in doc["why"]
    assert "DRE-9942" in doc["why"] and "70" in doc["why"]


def test_load_reads_the_default_path():
    assert admission.load() == json.loads(
        (ROOT / "config" / "admission.json").read_text(encoding="utf-8"))


GOOD = {"cap": 70, "decided": "2026-12-09 07:26 PT", "decided_by": "the CEO",
        "why": "the plan's recommendation"}


def _write(tmp_path, doc) -> str:
    path = tmp_path / "admission.json"
    path.write_text(json.dumps(doc) if not isinstance(doc, str) else doc,
                    encoding="utf-8")
    return str(path)


def test_load_accepts_a_good_file(tmp_path):
    assert admission.load(_write(tmp_path, GOOD))["cap"] == 70


@pytest.mark.parametrize("bad", [
    {k: v for k, v in GOOD.items() if k != "cap"},
    {**GOOD, "cap": None},
    {**GOOD, "cap": 0},
    {**GOOD, "cap": -3},
    {**GOOD, "cap": 70.5},
    {**GOOD, "cap": "70"},
    {**GOOD, "cap": True},
    {k: v for k, v in GOOD.items() if k != "decided"},
    {**GOOD, "decided": None},
    {**GOOD, "decided": "2026-12-09T15:26:58Z"},
    {k: v for k, v in GOOD.items() if k != "decided_by"},
    {**GOOD, "why": ""},
], ids=["no-cap", "null-cap", "zero-cap", "negative-cap", "fraction-cap",
        "text-cap", "bool-cap", "no-decided", "null-decided", "utc-decided",
        "no-decided-by", "empty-why"])
def test_load_raises_on_a_file_not_its_shape(tmp_path, bad):
    with pytest.raises(admission.AdmissionError):
        admission.load(_write(tmp_path, bad))


def test_load_raises_on_a_missing_file(tmp_path):
    with pytest.raises(admission.AdmissionError):
        admission.load(str(tmp_path / "nope.json"))


def test_load_raises_on_a_file_that_is_not_json_or_not_an_object(tmp_path):
    with pytest.raises(admission.AdmissionError):
        admission.load(_write(tmp_path, "{not json"))
    with pytest.raises(admission.AdmissionError):
        admission.load(_write(tmp_path, "[70]"))


# --------------------------------------------------------------------------- #
# read — today's open cards, through the door                                  #
# --------------------------------------------------------------------------- #

#: Every live open lane, spelled out rather than computed the way `read()`
#: computes it. `Backlog`, the queue's retiring name, is not asked for: it is
#: drained, and the door must affirm every lane it is asked for.
OPEN_LANES = ["Intake", "Planning", "Green Light", "Queued", "Hand-work",
              "In Progress", "In Review", "Triage"]


def test_read_calls_the_door_board_with_every_open_lane(monkeypatch):
    asked = []

    def board(lanes, **kw):
        asked.append((list(lanes), kw))
        return [card("DRE-1", labels=("hand-built",))]

    def never(*_a, **_kw):
        raise AssertionError("read() must not call Linear itself")

    monkeypatch.setattr(door_reads, "board", board)
    monkeypatch.setattr(linear_ops, "gql", never)
    monkeypatch.setattr(linear_ops, "gql_paged", never)
    got = admission.read()
    assert [c["identifier"] for c in got] == ["DRE-1"]
    assert len(asked) == 1
    lanes, kw = asked[0]
    assert sorted(lanes) == sorted(OPEN_LANES)
    assert "Backlog" not in lanes
    assert kw["scope"] == "fleet"
    assert kw["comments"] == 1
    assert kw["max_age"] == bureau_read.BOARD_MAX_AGE


def test_read_runs_the_boards_own_argument_check(monkeypatch):
    """Only the door and its Linear copy are faked, so `door_reads.board`
    checks its own arguments — `comments=0` would raise there."""
    asked = []

    def linear_board(lanes, *, comments=50, relations=False, lops=None):
        asked.append((list(lanes), comments))
        return [card("DRE-1", labels=("hand-built",)), card("DRE-2")]

    monkeypatch.setattr(door_reads, "_door_on", lambda: False)
    monkeypatch.setattr(door_reads, "linear_board", linear_board)
    got = admission.read()
    assert [c["identifier"] for c in got] == ["DRE-1", "DRE-2"]
    assert asked == [(asked[0][0], 1)]
    assert sorted(asked[0][0]) == sorted(OPEN_LANES)
    assert admission.count(got) == admission.Count(1, 0, 1)


def test_read_takes_the_doors_answer_when_it_gives_one(monkeypatch):
    class Answer:
        nodes = [card("DRE-9", labels=("no-code",))]

    def door_board(lanes, *, scope, max_age, comments, relations):
        assert scope == "fleet" and comments == 1
        return Answer()

    def no_copy(*_a, **_kw):
        raise AssertionError("the door answered — the copy is not read")

    monkeypatch.setattr(door_reads, "_door_on", lambda: True)
    monkeypatch.setattr(bureau_read, "enabled", lambda: True)
    monkeypatch.setattr(bureau_read, "board", door_board)
    monkeypatch.setattr(door_reads, "linear_board", no_copy)
    assert [c["identifier"] for c in admission.read()] == ["DRE-9"]


# --------------------------------------------------------------------------- #
# read_between — the window read                                               #
# --------------------------------------------------------------------------- #

def _squash(text: str) -> str:
    return re.sub(r"\s+", "", text)


class Paged:
    def __init__(self, nodes):
        self.nodes = nodes
        self.calls = []

    def __call__(self, query, variables=None, *, connection="issues"):
        self.calls.append((query, dict(variables or {})))
        return list(self.nodes)


def test_read_between_asks_for_every_state_archived_included(monkeypatch):
    paged = Paged([])
    monkeypatch.setattr(linear_ops, "gql_paged", paged)
    admission.read_between("2026-10-25T07:00:00.000Z", "2026-11-15T08:00:00.000Z")
    assert len(paged.calls) == 1
    query, variables = paged.calls[0]
    flat = _squash(query)
    assert "includeArchived:true" in flat
    assert "state:{" not in flat.split("nodes{")[0]  # no lane filter
    assert "$after" in query and "pageInfo{hasNextPage endCursor}".replace(" ", "") in flat
    assert variables["start"] == "2026-10-25T07:00:00.000Z"
    assert variables["end"] == "2026-11-15T08:00:00.000Z"
    assert variables["teams"]


def test_read_between_has_one_explicit_and_around_the_bound_and_the_three_way_or(monkeypatch):
    paged = Paged([])
    monkeypatch.setattr(linear_ops, "gql_paged", paged)
    admission.read_between("2026-10-25T07:00:00.000Z", "2026-11-15T08:00:00.000Z")
    flat = _squash(paged.calls[0][0])
    expected = _squash("""filter: {and: [
        {team: {key: {in: $teams}}},
        {createdAt: {lte: $end}},
        {or: [
          {and: [{completedAt: {null: true}}, {canceledAt: {null: true}}]},
          {completedAt: {gte: $start}},
          {canceledAt: {gte: $start}}
        ]}
      ]}""")
    assert expected in flat
    # the `or` is never placed beside the other keys
    assert "filter:{or" not in flat and "filter:{team" not in flat


def test_read_between_selects_what_count_at_needs(monkeypatch):
    paged = Paged([])
    monkeypatch.setattr(linear_ops, "gql_paged", paged)
    admission.read_between("2026-10-25T07:00:00.000Z", "2026-11-15T08:00:00.000Z")
    flat = _squash(paged.calls[0][0])
    for field in ("identifier", "title", "createdAt", "completedAt", "canceledAt",
                  "state{name}", "labels{nodes{name}}", "parent{identifier}",
                  "children(first:1){nodes{id}}"):
        assert field in flat, field


def test_read_between_takes_datetimes_and_refuses_a_reversed_window(monkeypatch):
    from datetime import datetime, timezone
    paged = Paged([])
    monkeypatch.setattr(linear_ops, "gql_paged", paged)
    admission.read_between(datetime(2026, 10, 25, 7, tzinfo=timezone.utc),
                           datetime(2026, 11, 15, 8, tzinfo=timezone.utc))
    assert paged.calls[0][1]["start"] == "2026-10-25T07:00:00.000Z"
    with pytest.raises(ValueError):
        admission.read_between("2026-11-15T08:00:00.000Z", "2026-10-25T07:00:00.000Z")


def test_read_between_refuses_an_end_without_its_zone(monkeypatch):
    from datetime import datetime, timezone
    paged = Paged([])
    monkeypatch.setattr(linear_ops, "gql_paged", paged)
    with pytest.raises(ValueError):
        admission.read_between(datetime(2026, 10, 25, 7, tzinfo=timezone.utc),
                               datetime(2026, 11, 15, 8))
    assert paged.calls == []


def test_read_between_asks_linear_in_utc_whatever_zone_it_is_given(monkeypatch):
    """A Pacific-time pair is converted, never stamped `Z` on the local wall
    clock — which would shift the window by the offset."""
    from datetime import datetime, timedelta, timezone
    pt = timezone(timedelta(hours=-8))
    paged = Paged([])
    monkeypatch.setattr(linear_ops, "gql_paged", paged)
    admission.read_between(datetime(2026, 10, 25, 0, tzinfo=pt),
                           "2026-11-15T00:00:00.000-08:00")
    variables = paged.calls[0][1]
    assert variables["start"] == "2026-10-25T08:00:00.000Z"
    assert variables["end"] == "2026-11-15T08:00:00.000Z"


@pytest.mark.parametrize("start,end", [
    (None, "2026-11-15T08:00:00.000Z"),
    ("2026-10-25T07:00:00.000Z", None),
    ("", "2026-11-15T08:00:00.000Z"),
])
def test_read_between_refuses_a_window_missing_an_end(monkeypatch, start, end):
    paged = Paged([])
    monkeypatch.setattr(linear_ops, "gql_paged", paged)
    with pytest.raises(ValueError, match="both its ends"):
        admission.read_between(start, end)
    assert paged.calls == []


def test_a_card_open_at_t_and_closed_since_is_counted_from_the_window_read(monkeypatch):
    closed_since = card("DRE-1", labels=("hand-built",), created=BEFORE,
                        state="Done", completed=AFTER)
    paged = Paged([closed_since])
    monkeypatch.setattr(linear_ops, "gql_paged", paged)
    records = admission.read_between("2026-10-25T07:00:00.000Z",
                                     "2026-11-15T08:00:00.000Z")
    assert [r["identifier"] for r in records] == ["DRE-1"]
    assert admission.count(records, at=T).person_steps == 1


# --------------------------------------------------------------------------- #
# the line and the CLI                                                         #
# --------------------------------------------------------------------------- #

def test_tag():
    assert admission.TAG == "admission:"


def test_line_with_room():
    assert admission.line(admission.Count(35, 23, 58), 70) == (
        "admission: 58 open — 35 person-steps + 23 unproven epics; cap 70; room")


def test_line_with_no_room():
    got = admission.line(admission.Count(40, 30, 70), 70)
    assert got == ("admission: 70 open — 40 person-steps + 30 unproven epics; "
                   "cap 70; no room")
    assert got.startswith(admission.TAG)


def test_show_prints_the_line(monkeypatch, capsys):
    monkeypatch.setattr(admission, "read",
                        lambda: [card("DRE-1", labels=("hand-built",)),
                                 proof("DRE-11", "DRE-10")])
    assert admission.main(["show"]) == 0
    out = capsys.readouterr().out.strip().splitlines()
    assert out == [admission.line(admission.Count(1, 1, 2), admission.load()["cap"])]
    assert out[0].startswith(admission.TAG)
    assert re.fullmatch(r"admission: \d+ open — \d+ person-steps \+ \d+ unproven "
                        r"epics; cap \d+; (room|no room)", out[0])


def test_show_exits_3_when_linear_cannot_be_read(monkeypatch, capsys):
    def broken():
        raise linear_ops.LinearError("down")

    monkeypatch.setattr(admission, "read", broken)
    assert admission.main(["show"]) == 3
    assert capsys.readouterr().out == ""


def test_show_exits_2_when_the_cap_file_cannot_be_read(monkeypatch, capsys):
    def unreadable(path=None):
        raise admission.AdmissionError("the key cap is missing")

    def never():
        raise AssertionError("no cap, so the board is not read")

    monkeypatch.setattr(admission, "load", unreadable)
    monkeypatch.setattr(admission, "read", never)
    assert admission.main(["show"]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "the key cap is missing" in captured.err


def test_the_script_runs_as_a_command():
    """`python3 scripts/admission.py` parses its arguments as a command; the
    live read is the tests above, so only the usage is asked here."""
    done = subprocess.run([sys.executable, str(ROOT / "scripts" / "admission.py"), "--help"],
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0
    assert "show" in done.stdout
