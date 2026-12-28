"""What makes something happen counts with the console's receipt only (DRE-13851).

An approval, an addition, an accepted rewrite and a repo switched back on need
the receipt, whoever wrote the comment. A decline, an exclusion, a hold and a
repo switched off only stop something: a person may type them. A list counts
only when the pipeline posted it.

The receipts here are real: signed with the test key and checked by the
module's own verifier.
"""
from __future__ import annotations

from datetime import timedelta

import pytest

import test_groomer_console_receipt as R
from test_groomer_console_receipt import _console_key  # noqa: F401 — autouse

import delegated_acts  # noqa: E402
import groom_memory  # noqa: E402
import groom_scorecard  # noqa: E402
import groomer  # noqa: E402
import mandate_intake  # noqa: E402
from test_groomer_decisions import (  # noqa: E402
    PROPOSAL_CARD, FakeOps, _batch_ids, _lanes, _proposal, _record)
from test_groomer_two_lists import two_lists  # noqa: E402

OTHER = "0" * 12


def typed(body: str, *, minutes: int = 0) -> dict:
    """A person's own comment, with no receipt."""
    return {"body": body, "authored_by_pipeline": False,
            "created_at": R._linear_stamp(R.SIGNED_AT + timedelta(minutes=minutes))}


def signed(marker: str, pid: str, *, minutes: int = 0, **kw) -> dict:
    return R.receipted(marker, proposal=pid,
                       at=R.SIGNED_AT + timedelta(minutes=minutes), **kw)


def switch(tag: str, slug: str = "atlas") -> str:
    return f"{groomer.MARK} {tag}: {slug}"


def vouched(*records: dict) -> list[dict]:
    return groomer.vouch(list(records), card=PROPOSAL_CARD)


def refused_drain(*comments: dict) -> str:
    """The refusal of a drain that must move nothing."""
    proposal = _proposal()
    ops = FakeOps(comments=[_record(proposal), *comments], lanes=_lanes(proposal))
    with pytest.raises(groomer.NotApproved) as exc:
        groomer.drain(ops, card=PROPOSAL_CARD)
    assert ops.state_writes == []
    return str(exc.value)


# --------------------------------------------------------------------------- #
# the approval                                                                 #
# --------------------------------------------------------------------------- #
def test_a_signed_approval_moves_the_list():
    proposal = _proposal()
    ops = FakeOps(comments=[_record(proposal), R._approval(proposal)],
                  lanes=_lanes(proposal))
    assert groomer.drain(ops, card=PROPOSAL_CARD)["moved"] == _batch_ids(proposal)


def test_an_approval_without_a_receipt_moves_nothing():
    said = refused_drain(typed(R._marker(groomer.APPROVAL_TAG, _proposal())))
    assert "counts only with the console's receipt" in said


@pytest.mark.parametrize("by_pipeline", [True, False])
def test_a_copied_receipt_moves_nothing(by_pipeline):
    """The receipt of an earlier approval, posted again after a decline."""
    proposal = _proposal()
    pid = groomer.proposal_id(proposal)
    first = R._approval(proposal)
    decline = signed(R._marker(groomer.DECLINE_TAG, proposal, reason="not now"), pid,
                     minutes=1)
    copy = {**first, "authored_by_pipeline": by_pipeline,
            "created_at": R._linear_stamp(R.SIGNED_AT + timedelta(minutes=2))}
    assert "not now" in refused_drain(first, decline, copy)


@pytest.mark.parametrize("by_pipeline", [True, False])
def test_a_receipt_from_another_card_moves_nothing(by_pipeline):
    said = refused_drain(R._approval(_proposal(), sign_card="DRE-1",
                                     by_pipeline=by_pipeline))
    assert "receipt was refused" in said


@pytest.mark.parametrize("by_pipeline", [True, False])
def test_a_receipt_for_another_list_moves_nothing(by_pipeline):
    said = refused_drain(R._approval(_proposal(), sign_proposal=OTHER,
                                     by_pipeline=by_pipeline))
    assert "receipt was refused" in said


@pytest.mark.parametrize("by_pipeline", [True, False])
def test_a_receipt_signed_for_another_decision_moves_nothing(by_pipeline):
    proposal = _proposal()
    decline = R._marker(groomer.DECLINE_TAG, proposal, reason="not now")
    said = refused_drain(R._approval(proposal, sign_marker=decline,
                                     by_pipeline=by_pipeline))
    assert "receipt was refused" in said


def test_a_receipt_used_later_moves_nothing():
    said = refused_drain(R._approval(_proposal(), by_pipeline=False,
                                     posted=R.SIGNED_AT + timedelta(hours=1)))
    assert "receipt was refused" in said


# --------------------------------------------------------------------------- #
# the list                                                                     #
# --------------------------------------------------------------------------- #
def test_only_a_posted_proposal_is_read():
    proposal = _proposal()
    posted = {**_record(proposal), "authored_by_pipeline": False}
    ops = FakeOps(comments=[posted, R._approval(proposal)], lanes=_lanes(proposal))
    with pytest.raises(groomer.NoProposalRecord):
        groomer.drain(ops, card=PROPOSAL_CARD)
    assert ops.state_writes == []


def test_the_posted_proposal_is_the_one_read():
    proposal = _proposal()
    posted = _record(proposal)
    first = _batch_ids(proposal)[0]
    other = {"body": posted["body"].replace(first, "DRE-9999"),
             "authored_by_pipeline": False}
    record = groomer.proposal_record(groomer.proposal_id(proposal), [other, posted])
    assert "DRE-9999" not in str(record)
    assert first in str(record)


def test_the_hourly_pass_reads_the_pipelines_list():
    posted = {**_record(_proposal()), "created_at": "2026-09-13T15:00:00Z"}
    assert mandate_intake.newest_intake_proposal([posted]) is not None
    assert mandate_intake.newest_intake_proposal(
        [{**posted, "authored_by_pipeline": False}]) is None


def test_the_score_reads_only_a_list_the_pipeline_posted():
    posted = _record(_proposal())
    pid = groomer.proposal_id(_proposal())
    pasted = {**posted, "authored_by_pipeline": False}
    read = groom_scorecard.read_thread([pasted], PROPOSAL_CARD)
    assert read["proposals"] == []
    read = groom_scorecard.read_thread([posted], PROPOSAL_CARD)
    assert [found["id"] for found in read["proposals"]] == [pid]


# --------------------------------------------------------------------------- #
# additions and rewrites                                                       #
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("tag,where", [(groomer.ADD_TAG, "added"),
                                       (groomer.REWRITE_ACCEPT_TAG, "rewritten")])
def test_a_card_is_added_or_rewritten_only_on_a_receipt(tag, where):
    proposal = _proposal()
    pid = groomer.proposal_id(proposal)
    marker = R._marker(tag, proposal, card="DRE-900")
    read = groomer.read_decisions(vouched(typed(marker)))
    assert "DRE-900" not in read[where]
    [ignored] = read["ignored"]
    assert (ignored["tag"], ignored["identifier"]) == (tag, "DRE-900")
    assert "counts only with the console's receipt" in ignored["why"]
    assert groomer.per_card_markers(vouched(typed(marker)), PROPOSAL_CARD) == []

    assert "DRE-900" in groomer.read_decisions(vouched(signed(marker, pid)))[where]
    [kept] = groomer.per_card_markers(vouched(signed(marker, pid)), PROPOSAL_CARD)
    assert kept["card"] == "DRE-900"


@pytest.mark.parametrize("tag", [groomer.ADD_TAG, groomer.HOLD_TAG,
                                 groomer.REWRITE_ACCEPT_TAG])
def test_a_typed_marker_never_puts_an_excluded_card_back(tag):
    proposal = _proposal()
    pid = groomer.proposal_id(proposal)
    excluded = signed(R._marker(groomer.EXCLUDE_TAG, proposal, card="DRE-900"), pid)
    marker = R._marker(tag, proposal, card="DRE-900")
    thread = vouched(excluded, typed(marker, minutes=1))
    assert "DRE-900" in groomer.standing_decisions(thread)["excluded"]
    [kept] = groom_memory.remembered(
        [], groomer.per_card_markers(thread, PROPOSAL_CARD), reasons=None,
        door_problem=None).values()
    assert kept["decision"] == "not-doing"

    thread = vouched(excluded, signed(marker, pid, minutes=1))
    assert "DRE-900" not in groomer.standing_decisions(thread)["excluded"]


def test_a_typed_exclusion_never_asks_for_the_cancel_list():
    proposal = _proposal()
    pid = groomer.proposal_id(proposal)
    marker = R._marker(groomer.EXCLUDE_TAG, proposal, card="DRE-900",
                       reason=groom_memory.CANCEL_TAIL)

    def decision(record):
        [kept] = groom_memory.remembered(
            [], groomer.per_card_markers(vouched(record), PROPOSAL_CARD),
            reasons=None, door_problem=None).values()
        return kept["decision"]
    assert decision(typed(marker)) == "not-doing"
    assert decision(signed(marker, pid)) == "cancel"


# --------------------------------------------------------------------------- #
# the repo switch, the declines, the score                                     #
# --------------------------------------------------------------------------- #
def test_a_repo_is_switched_back_on_only_on_a_receipt(capsys):
    none = groomer.console_receipt.NO_PROPOSAL
    off = typed(switch(groomer.REPO_HOLD_TAG))
    on = switch(groomer.REPO_RELEASE_TAG)
    assert groomer.held_repos(vouched(off, typed(on, minutes=1))) == ["atlas"]
    assert "counts only with the console's receipt" in capsys.readouterr().err
    assert groomer.held_repos(vouched(off, signed(on, none, minutes=1))) == []


def test_a_decline_is_lifted_only_by_a_signed_approval():
    proposal = _proposal()
    pid = groomer.proposal_id(proposal)
    decline = typed(R._marker(groomer.DECLINE_TAG, proposal, reason="not now"))
    yes = R._marker(groomer.APPROVAL_TAG, proposal)
    for record, stands in ((typed(yes, minutes=1), True), (signed(yes, pid, minutes=1), False)):
        thread = vouched(_record(proposal), decline, record)
        assert (delegated_acts.declined(thread, pid) == "not now") is stands
        assert (groomer.decline_to_answer(thread) is not None) is stands
        assert (groomer.read_decisions(thread)["approved"] is None) is stands


def test_the_score_counts_only_a_signed_approval():
    proposal = _proposal()
    pid = groomer.proposal_id(proposal)
    yes = R._marker(groomer.APPROVAL_TAG, proposal)
    read = groom_scorecard.read_thread(vouched(typed(yes)), PROPOSAL_CARD)
    assert read["approved"] == set()
    read = groom_scorecard.read_thread(vouched(signed(yes, pid)), PROPOSAL_CARD)
    assert read["approved"] == {pid}


# --------------------------------------------------------------------------- #
# a stop stays easy                                                            #
# --------------------------------------------------------------------------- #
def test_a_typed_stop_still_counts():
    proposal = _proposal()
    out, held, *rest = _batch_ids(proposal)
    ops = FakeOps(comments=[
        _record(proposal), R._approval(proposal),
        typed(R._marker(groomer.EXCLUDE_TAG, proposal, card=out)),
        typed(R._marker(groomer.HOLD_TAG, proposal, card=held))], lanes=_lanes(proposal))
    result = groomer.drain(ops, card=PROPOSAL_CARD)
    assert result["held_back"] == [out, held]
    assert result["moved"] == rest
    assert groomer.held_repos(vouched(typed(switch(groomer.REPO_HOLD_TAG)))) == ["atlas"]


def _with_a_cancel_list() -> tuple[dict, str, str]:
    """A proposal whose Cancel list holds two cards."""
    proposal = two_lists()
    record = groomer.parse_proposal_comment(_record(proposal)["body"])
    kept, canceled = [r["identifier"] for r in record["cancel"]][:2]
    return proposal, kept, canceled


def test_a_typed_addition_keeps_a_card_from_being_canceled():
    proposal, kept, canceled = _with_a_cancel_list()
    read = groomer.read_decisions(vouched(
        _record(proposal), R._approval(proposal),
        typed(R._marker(groomer.ADD_TAG, proposal, card=kept))))
    record = groomer.parse_proposal_comment(_record(proposal)["body"])
    plan = groomer._drain_plan(record, read, lane="Planning")
    moving = [r["identifier"] for r in plan["moving"]]
    canceling = [r["identifier"] for r in plan["cancelling"]]
    assert kept not in moving + canceling
    assert canceled in canceling
    [row] = [r for r in plan["rows"] if r["identifier"] == kept]
    assert row["outcome"] == "held back"
    assert "keeps it from being canceled" in row["why"]
    assert "ignored" not in row["why"]
    assert kept not in [m["identifier"] for m in plan["ignored"]]


def test_a_signed_addition_still_moves_a_card_off_the_cancel_list():
    proposal, kept, _ = _with_a_cancel_list()
    pid = groomer.proposal_id(proposal)
    marker = R._marker(groomer.ADD_TAG, proposal, card=kept)
    read = groomer.read_decisions(vouched(
        _record(proposal), R._approval(proposal), signed(marker, pid),
        typed(marker, minutes=1)))
    record = groomer.parse_proposal_comment(_record(proposal)["body"])
    plan = groomer._drain_plan(record, read, lane="Planning")
    assert kept in [r["identifier"] for r in plan["moving"]]


def test_a_typed_addition_to_another_proposal_or_by_the_pipeline_keeps_nothing():
    proposal, kept, _ = _with_a_cancel_list()
    other = typed(f"{groomer.MARK} {groomer.ADD_TAG}: {OTHER} {kept}")
    own = {**typed(R._marker(groomer.ADD_TAG, proposal, card=kept)),
           "authored_by_pipeline": True}
    record = groomer.parse_proposal_comment(_record(proposal)["body"])
    for comment in (other, own):
        read = groomer.read_decisions(vouched(
            _record(proposal), R._approval(proposal), comment))
        plan = groomer._drain_plan(record, read, lane="Planning")
        assert kept in [r["identifier"] for r in plan["cancelling"]]


@pytest.mark.parametrize("condition", ["until DRE-901", "until 2027-03-01"])
@pytest.mark.parametrize("later", [None, "until 2026-01-05"])
def test_a_typed_hold_never_replaces_a_hold_on_a_condition(condition, later):
    proposal = _proposal()
    pid = groomer.proposal_id(proposal)
    first = signed(R._marker(groomer.HOLD_TAG, proposal, card="DRE-900",
                             reason=condition), pid)
    second = R._marker(groomer.HOLD_TAG, proposal, card="DRE-900", reason=later)

    def stands(*records):
        kept = groom_memory.remembered(
            [], groomer.per_card_markers(vouched(*records), PROPOSAL_CARD),
            reasons=None, door_problem=None)
        found = groom_memory.standing(kept, today="2026-12-27",
                                      states={"DRE-901": "In Progress"})
        return [name for name, cards in found.items() if cards]
    assert stands(first) == ["held"]
    assert stands(first, typed(second, minutes=1)) == ["held"]
    assert stands(first, signed(second, pid, minutes=1)) != ["held"]


def test_a_typed_hold_on_a_condition_still_counts():
    proposal = _proposal()
    hold = typed(R._marker(groomer.HOLD_TAG, proposal, card="DRE-900",
                           reason="until 2027-03-01"))
    [kept] = groom_memory.remembered(
        [], groomer.per_card_markers(vouched(hold), PROPOSAL_CARD), reasons=None,
        door_problem=None).values()
    assert kept["hold_until_date"] == "2027-03-01"


# --------------------------------------------------------------------------- #
# the page                                                                     #
# --------------------------------------------------------------------------- #
def test_the_page_asks_nobody_to_type_what_needs_the_receipt():
    text = groomer.render_proposal(two_lists())
    for tag in groomer.SIGNED_TAGS:
        assert f"{groomer.MARK} {tag}:" not in text, tag
    approve = next(ln for ln in text.splitlines() if ln.startswith("**To approve:**"))
    assert "press Approve in the console" in approve


def test_the_page_says_a_typed_exclusion_asks_for_no_cancel():
    text = groomer.render_proposal(two_lists())
    line = next(ln for ln in text.splitlines()
                if ln.startswith("**To say more than yes:**"))
    assert (f"a typed one ending `— {groom_memory.CANCEL_TAIL}` only keeps the "
            f"card out") in line


@pytest.mark.parametrize("tag, by_pipeline", [
    (groomer.APPROVAL_TAG, True), (groomer.APPROVAL_TAG, False),
    (groomer.ADD_TAG, True), (groomer.ADD_TAG, False),
    (groomer.EXCLUDE_TAG, True)])
def test_a_decision_that_does_not_count_points_to_the_console(tag, by_pipeline):
    proposal = _proposal()
    card = None if tag == groomer.APPROVAL_TAG else "DRE-900"
    record = {**typed(R._marker(tag, proposal, card=card)),
              "authored_by_pipeline": by_pipeline}
    if tag == groomer.APPROVAL_TAG:
        said = refused_drain(record)
    else:
        [ignored] = groomer.read_decisions(vouched(
            _record(proposal), R._approval(proposal), record))["ignored"]
        said = ignored["why"]
    assert "make the decision in the console" in said


def test_a_typed_decline_still_stops_an_approved_list():
    proposal = _proposal()
    said = refused_drain(
        R._approval(proposal),
        typed(R._marker(groomer.DECLINE_TAG, proposal, reason="not now"), minutes=1))
    assert "not now" in said


def test_a_stop_whose_receipt_does_not_hold_is_still_a_persons_stop():
    proposal = _proposal()
    decline = signed(R._marker(groomer.DECLINE_TAG, proposal, reason="not now"), OTHER,
                     minutes=1, by_pipeline=False)
    assert "not now" in refused_drain(R._approval(proposal), decline)
