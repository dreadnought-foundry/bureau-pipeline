"""RED-first: an epic waiting only on cards outside it holds no slot (DRE-10455).

The cap counted an epic as in motion whenever it had a buildable card left.
On 2026-12-13 two epics held a slot although nothing in them could run until
a date passed: DRE-9622, whose only buildable card waits on a proof under
another epic, and DRE-9623, whose two buildable cards wait on a queued epic,
the second only through the first.

The rule now (`epic_cap.set_aside`): an epic that counts today, whose
children page was read to the end, with no open child epic, and whose every
buildable child is WAITING, is set aside. A child waits when it has at least
one unmet blocker (`prose_blockers.relation_blockers`) and each one is a card
outside the epic that is not In Progress, or a child of the same epic that is
itself waiting. Whenever the rule is unsure, the epic keeps its slot.

`in_motion()` leaves set-aside epics out; the built-out check
(`counts_against_cap(..., count_rollup_parents=True)`) does not change. When a
set-aside epic counts again the fleet may run past the cap, and nothing new
starts until it is back under (the CEO's decision of 2026-12-13).

Run: cd bureau-pipeline && python3 -m pytest tests/test_epic_cap_set_aside.py -v
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
# `groom_readiness` imports `reconcile`, which reads these at import.
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")
os.environ.setdefault("REPO_SLUG", "bureau-pipeline")
os.environ.setdefault("GH_TOKEN", "x")

import epic_cap  # noqa: E402

IN_PROGRESS = "In Progress"
GREEN_LIGHT = "Green Light"


# --------------------------------------------------------------------------
# record builders, in the shape `epic_cap.IN_MOTION_NODE` selects
# --------------------------------------------------------------------------
def _child(identifier, *, state="Backlog", blocked_by=(), title=None,
           relations_truncated=False, grandchildren=0):
    """A child card. `blocked_by` is `(identifier, state)` pairs, each one a
    `blocks` inverse relation as Linear answers it."""
    return {
        "identifier": identifier,
        "title": title or f"bureau-pipeline: {identifier}",
        "state": {"name": state},
        "labels": {"nodes": [], "pageInfo": {"hasNextPage": False}},
        "children": {"nodes": [{"id": f"g{n}"} for n in range(grandchildren)]},
        "inverseRelations": {
            "nodes": [{"type": "blocks",
                       "issue": {"identifier": ident, "state": {"name": st}}}
                      for ident, st in blocked_by],
            "pageInfo": {"hasNextPage": relations_truncated},
        },
    }


def _epic(identifier, *children, truncated=False, state=IN_PROGRESS, title=None):
    return {
        "identifier": identifier,
        "title": title or f"[EPIC] bureau-pipeline: {identifier}",
        "priority": 3,
        "createdAt": "2026-09-01T00:00:00.000Z",
        "state": {"name": state},
        "children": {"nodes": list(children),
                     "pageInfo": {"hasNextPage": truncated}},
        "history": {"nodes": []},
    }


def _dre_9622(outside_state="Hand-work"):
    """DRE-9622: its only buildable card, DRE-9859, is blocked by DRE-9686, a
    proof under another epic."""
    return _epic("DRE-9622",
                 _child("DRE-9859", blocked_by=[("DRE-9686", outside_state)]),
                 _child("DRE-9860", title="PROOF: the epic works"),
                 title="[EPIC] bureau-pipeline: the DRE-9622 epic")


def _dre_9623():
    """DRE-9623: DRE-9852 is blocked by DRE-9766 outside, and DRE-9854 only
    by DRE-9852 inside."""
    return _epic("DRE-9623",
                 _child("DRE-9852", blocked_by=[("DRE-9766", GREEN_LIGHT)]),
                 _child("DRE-9854", blocked_by=[("DRE-9852", "Backlog")]),
                 title="[EPIC] bureau-pipeline: the DRE-9623 epic")


def _counting(n, start=5000):
    return [_epic(f"DRE-{start + k}", _child(f"DRE-{start + 100 + k}"))
            for k in range(n)]


def _ids(epics):
    return [e["identifier"] for e in epics]


# --------------------------------------------------------------------------
# which epics are set aside
# --------------------------------------------------------------------------
def test_an_epic_whose_only_buildable_child_waits_outside_is_set_aside():
    epic = _dre_9622()
    assert epic_cap.set_aside(epic, count_rollup_parents=False) == ["DRE-9686"]
    assert epic_cap.in_motion([epic], count_rollup_parents=False) == []


def test_set_aside_reads_the_flag_off_the_file_by_default():
    assert epic_cap.set_aside(_dre_9622()) == ["DRE-9686"]


def test_an_epic_with_an_unblocked_buildable_child_counts():
    epic = _epic("DRE-9622",
                 _child("DRE-9859", blocked_by=[("DRE-9686", "Hand-work")]),
                 _child("DRE-9861"))
    assert epic_cap.set_aside(epic, count_rollup_parents=False) == []
    assert _ids(epic_cap.in_motion([epic], count_rollup_parents=False)) == ["DRE-9622"]


def test_an_epic_blocked_only_by_an_inside_card_that_is_not_waiting_counts():
    """DRE-2 waits on DRE-1, inside and open — but DRE-1 itself can run, so
    the epic has work it can do and keeps its slot."""
    epic = _epic("DRE-100",
                 _child("DRE-1"),
                 _child("DRE-2", blocked_by=[("DRE-1", "Backlog")]))
    assert epic_cap.set_aside(epic, count_rollup_parents=False) == []
    assert _ids(epic_cap.in_motion([epic], count_rollup_parents=False)) == ["DRE-100"]


def test_an_epic_whose_only_buildable_child_waits_on_an_inside_card_counts():
    """The inside blocker is a proof — open, not buildable, never waiting."""
    epic = _epic("DRE-100",
                 _child("DRE-1", title="PROOF: it works"),
                 _child("DRE-2", blocked_by=[("DRE-1", "Backlog")]))
    assert epic_cap.set_aside(epic, count_rollup_parents=False) == []


def test_the_dre_9623_shape_is_set_aside():
    epic = _dre_9623()
    assert epic_cap.set_aside(epic, count_rollup_parents=False) == ["DRE-9766"]
    assert epic_cap.in_motion([epic], count_rollup_parents=False) == []


def test_a_chain_inside_the_epic_waits_whatever_order_the_children_come_in():
    epic = _epic("DRE-100",
                 _child("DRE-3", blocked_by=[("DRE-2", "Backlog")]),
                 _child("DRE-2", blocked_by=[("DRE-1", "Backlog")]),
                 _child("DRE-1", blocked_by=[("DRE-77", "Backlog")]))
    assert epic_cap.set_aside(epic, count_rollup_parents=False) == ["DRE-77"]


def test_every_outside_blocker_is_named_once_in_identifier_order():
    epic = _epic("DRE-100",
                 _child("DRE-1", blocked_by=[("DRE-900", "Backlog"),
                                             ("DRE-80", "Todo")]),
                 _child("DRE-2", blocked_by=[("DRE-900", "Backlog"),
                                             ("DRE-1", "Backlog")]))
    assert epic_cap.set_aside(epic, count_rollup_parents=False) == ["DRE-80", "DRE-900"]


def test_a_cycle_with_no_outside_blocker_is_never_waiting():
    epic = _epic("DRE-100",
                 _child("DRE-1", blocked_by=[("DRE-2", "Backlog")]),
                 _child("DRE-2", blocked_by=[("DRE-1", "Backlog")]))
    assert epic_cap.set_aside(epic, count_rollup_parents=False) == []


def test_a_child_on_an_outside_blocker_and_an_inside_one_that_can_run_counts():
    epic = _epic("DRE-100",
                 _child("DRE-1"),
                 _child("DRE-2", blocked_by=[("DRE-77", "Backlog"),
                                             ("DRE-1", "Backlog")]))
    assert epic_cap.set_aside(epic, count_rollup_parents=False) == []


@pytest.mark.parametrize("terminal", ["Done", "Canceled", "Duplicate"])
def test_the_epic_counts_again_once_its_outside_blocker_is_terminal(terminal):
    assert epic_cap.set_aside(_dre_9622(), count_rollup_parents=False) == ["DRE-9686"]
    epic = _dre_9622(outside_state=terminal)
    assert epic_cap.set_aside(epic, count_rollup_parents=False) == []
    assert _ids(epic_cap.in_motion([epic], count_rollup_parents=False)) == ["DRE-9622"]


def test_the_epic_counts_while_its_outside_blocker_is_in_progress():
    """The card gate may release the child at build-done (DRE-7774)."""
    epic = _dre_9622(outside_state=IN_PROGRESS)
    assert epic_cap.set_aside(epic, count_rollup_parents=False) == []
    assert _ids(epic_cap.in_motion([epic], count_rollup_parents=False)) == ["DRE-9622"]


def test_the_epic_counts_when_a_childs_relation_page_was_not_read_to_the_end():
    epic = _epic("DRE-9622",
                 _child("DRE-9859", blocked_by=[("DRE-9686", "Hand-work")],
                        relations_truncated=True))
    assert epic_cap.set_aside(epic, count_rollup_parents=False) == []
    assert _ids(epic_cap.in_motion([epic], count_rollup_parents=False)) == ["DRE-9622"]


def test_the_epic_counts_when_an_outside_blockers_state_could_not_be_read():
    epic = _dre_9622()
    rel = epic["children"]["nodes"][0]["inverseRelations"]["nodes"][0]
    rel["issue"]["state"] = None
    assert epic_cap.set_aside(epic, count_rollup_parents=False) == []


def test_the_epic_counts_when_its_children_page_was_not_read_to_the_end():
    epic = _dre_9622()
    epic["children"]["pageInfo"]["hasNextPage"] = True
    assert epic_cap.set_aside(epic, count_rollup_parents=False) == []
    assert _ids(epic_cap.in_motion([epic], count_rollup_parents=False)) == ["DRE-9622"]


def test_an_epic_with_an_open_child_epic_is_never_set_aside():
    epic = _dre_9622()
    epic["children"]["nodes"].append(
        _child("DRE-9870", title="[EPIC] bureau-pipeline: a child epic", grandchildren=1))
    assert epic_cap.set_aside(epic, count_rollup_parents=False) == []
    assert epic_cap.set_aside(epic, count_rollup_parents=True) == []


def test_an_epic_that_does_not_count_today_is_not_set_aside():
    assert epic_cap.set_aside(_epic("DRE-100", _child("DRE-1", blocked_by=[
        ("DRE-77", "Backlog")]), state=GREEN_LIGHT), count_rollup_parents=False) == []
    assert epic_cap.set_aside(_epic("DRE-100", _child("DRE-1", state="Done")),
                              count_rollup_parents=False) == []


def test_a_record_with_no_relations_read_is_not_set_aside():
    """Every reader that builds an in-motion record without relations (the
    replay's as-of copies) counts exactly as before."""
    child = _child("DRE-1")
    del child["inverseRelations"]
    assert epic_cap.set_aside(_epic("DRE-100", child), count_rollup_parents=False) == []


# --------------------------------------------------------------------------
# the built-out check is unchanged
# --------------------------------------------------------------------------
def test_a_set_aside_epic_is_not_built_out():
    import groom_readiness

    for epic in (_dre_9622(), _dre_9623()):
        assert epic_cap.set_aside(epic, count_rollup_parents=False)
        assert epic_cap.counts_against_cap(epic, count_rollup_parents=True) is True
        assert groom_readiness.built_out(epic) is False


# --------------------------------------------------------------------------
# the short overrun
# --------------------------------------------------------------------------
def _fleet(epics, cap=15):
    return {"cap": cap, "count_rollup_parents": False,
            "in_motion": epic_cap.in_motion(epics, count_rollup_parents=False),
            "set_aside": epic_cap.set_aside_epics(epics, count_rollup_parents=False),
            "waiting": []}


def _fresh_approval(identifier="DRE-990"):
    return {"identifier": identifier, "priority": 3, "state": {"name": IN_PROGRESS},
            "createdAt": "2026-12-13T00:00:00.000Z", "history": {"nodes": []},
            "children": {"nodes": [{"state": {"name": "Backlog"}}]}}


def test_a_set_aside_epic_frees_its_slot(capsys):
    fleet = _fleet(_counting(14) + [_dre_9622()])
    assert len(fleet["in_motion"]) == 14
    assert epic_cap.free_slots(fleet) == 1
    assert epic_cap.decision(fleet, "DRE-990", _fresh_approval()) == "start"


def test_a_set_aside_epic_that_counts_again_overruns_and_nothing_new_starts(capsys):
    before = _fleet(_counting(15) + [_dre_9622()])
    assert len(before["in_motion"]) == 15
    assert [(e["identifier"], b) for e, b in before["set_aside"]] == [
        ("DRE-9622", ["DRE-9686"])]

    after = _fleet(_counting(15) + [_dre_9622(outside_state="Done")])
    assert len(after["in_motion"]) == 16
    assert after["set_aside"] == []
    assert epic_cap.free_slots(after) == 0
    capsys.readouterr()
    assert epic_cap.decision(after, "DRE-990", _fresh_approval()) == "queue"
    assert "rule 2" in capsys.readouterr().err


# --------------------------------------------------------------------------
# where the epics left out are named
# --------------------------------------------------------------------------
_TODAYS_CAP_RECEIPT = (
    "⏸️ epic-queued: approved and waiting in line — place 3 of 4. 15 of 15 epics "
    "are in motion, each with a card left to build, so the sweep starts this one "
    "when one of them has no card left to build. The line runs in Priority order "
    "(Urgent, High, Medium, Low, oldest approval first). Change its Priority to "
    "move it up the line. Moving it to In Progress again neither starts it nor "
    "changes its place."
)


def test_the_cap_receipt_reads_as_today_with_nothing_set_aside():
    assert epic_cap.queued_receipt(3, 4, 15, 15) == _TODAYS_CAP_RECEIPT
    assert epic_cap.queued_receipt(3, 4, 15, 15, set_aside=[]) == _TODAYS_CAP_RECEIPT


def test_the_cap_receipt_names_each_set_aside_epic_and_its_outside_blocker():
    body = epic_cap.queued_receipt(3, 4, 15, 15, set_aside=[
        (_dre_9622(), ["DRE-9686"]), (_dre_9623(), ["DRE-9766"])])
    assert body.startswith(_TODAYS_CAP_RECEIPT.split(" The line runs")[0])
    assert "DRE-9622" in body and "DRE-9686" in body
    assert "DRE-9623" in body and "DRE-9766" in body
    assert body.index("DRE-9622") < body.index("DRE-9686") < body.index("DRE-9623")


def test_the_rule_3_wording_does_not_name_set_aside_epics():
    body = epic_cap.queued_receipt(2, 2, 14, 15, ahead="DRE-50",
                                   set_aside=[(_dre_9622(), ["DRE-9686"])])
    assert body == epic_cap.queued_receipt(2, 2, 14, 15, ahead="DRE-50")
    assert "DRE-9622" not in body


def test_receipt_for_a_rule_2_queue_names_the_set_aside_epics():
    fleet = _fleet(_counting(15) + [_dre_9623()])
    body = epic_cap.receipt_for(fleet, "DRE-990", _fresh_approval())
    assert body.startswith("⏸️ epic-queued:")
    assert "15 of 15 epics" in body
    assert "DRE-9623" in body and "DRE-9766" in body


def test_receipt_for_a_set_aside_epic_does_not_name_itself():
    """The activate route asks after the epic is already In Progress, so a
    just-approved epic that waits only outside it is in the fleet's own
    `set_aside`. Its own receipt names the other set-aside epics and never
    itself — the count already leaves the subject out the same way."""
    own = _epic("DRE-990",
                _child("DRE-991", blocked_by=[("DRE-777", "Hand-work")]))
    fleet = _fleet(_counting(15) + [own, _dre_9623()])
    assert [e["identifier"] for e, _ in fleet["set_aside"]] == ["DRE-990", "DRE-9623"]
    body = epic_cap.receipt_for(fleet, "DRE-990", own)
    assert "DRE-990 " not in body and "DRE-777" not in body
    assert body == epic_cap.queued_receipt(
        1, 1, 15, 15, set_aside=[(_dre_9623(), ["DRE-9766"])])


def test_receipt_for_a_set_aside_epic_alone_reads_as_today():
    own = _epic("DRE-990",
                _child("DRE-991", blocked_by=[("DRE-777", "Hand-work")]))
    fleet = _fleet(_counting(15) + [own])
    body = epic_cap.receipt_for(fleet, "DRE-990", own)
    assert body == epic_cap.queued_receipt(1, 1, 15, 15)
    assert "Not counted" not in body


def test_receipt_for_a_fleet_with_no_set_aside_key_reads_as_today():
    fleet = _fleet(_counting(15))
    del fleet["set_aside"]
    body = epic_cap.receipt_for(fleet, "DRE-990", _fresh_approval())
    assert body == epic_cap.queued_receipt(1, 1, 15, 15)


@pytest.fixture
def read(monkeypatch):
    """`fleet_state`'s two paged reads, answered from a list."""
    def install(issues):
        def paged(query):
            if query == epic_cap.IN_MOTION_QUERY:
                return list(issues), 1
            return [], 1
        monkeypatch.setattr(epic_cap, "_paged", paged)
    return install


def test_fleet_state_returns_the_set_aside_epics(read, capsys):
    read(_counting(3) + [_dre_9622(), _dre_9623()])
    fleet = epic_cap.fleet_state()
    assert len(fleet["in_motion"]) == 3
    assert [(e["identifier"], b) for e, b in fleet["set_aside"]] == [
        ("DRE-9622", ["DRE-9686"]), ("DRE-9623", ["DRE-9766"])]


def test_show_lists_the_set_aside_epics_under_their_own_heading(read, capsys):
    read(_counting(3) + [_dre_9622(), _dre_9623()])
    assert epic_cap.main(["show"]) == 0
    out = capsys.readouterr().out
    lines = out.splitlines()
    assert lines[0] == "Epics in motion: 3 of 15"
    heading = lines.index("Set aside, waiting on work outside them: 2")
    assert heading > lines.index("Waiting in line: 0")
    below = lines[heading + 1:heading + 3]
    assert "DRE-9622" in below[0] and "the DRE-9622 epic" in below[0]
    assert "DRE-9686" in below[0]
    assert "DRE-9623" in below[1] and "DRE-9766" in below[1]


def test_show_says_nothing_new_starts_while_over_the_cap(read, capsys):
    read(_counting(15) + [_dre_9622(outside_state="Done")])
    assert epic_cap.main(["show"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == ("Epics in motion: 16 of 15 — over the cap; nothing new "
                        "starts until the count is under 15")
    assert "Set aside, waiting on work outside them: 0" in lines


def test_show_at_the_cap_is_not_over_it(read, capsys):
    read(_counting(15))
    assert epic_cap.main(["show"]) == 0
    assert capsys.readouterr().out.splitlines()[0] == "Epics in motion: 15 of 15"
