"""The proof-record scripts take a pull request from the shared lookup.

`card_pr.our_own` keeps the ones that count off one listing. A record that
GitHub did not describe in full is not an answer: nothing is written, closed
or opened on it.
"""

import json
import os
import sys
from pathlib import Path

import pytest

sys.path[:0] = [str(Path(__file__).resolve().parent.parent / "scripts"),
                str(Path(__file__).resolve().parent)]
os.environ.setdefault("REPO", "o/r")
import card_pr  # noqa: E402
import proof_dispatch  # noqa: E402
import proof_overdue  # noqa: E402
import proof_record  # noqa: E402
import proof_record_pr as prp  # noqa: E402
import reconcile  # noqa: E402
import test_proof_pr_body as body  # noqa: E402
import test_proof_record_pr as records  # noqa: E402
import test_proof_record_stuck as stuck  # noqa: E402

OURS = {"isCrossRepository": False}
OTHER = {"isCrossRepository": True}
UNSAID = ({}, {"isCrossRepository": None}, {"isCrossRepository": "false"})


def listed(number, said, **more):
    return {"number": number, "headRefName": records.BRANCH, "headRefOid": records.HEAD,
            "state": "OPEN", "mergedAt": None, **more, **said}


# the shared part ---------------------------------------------------------- #

def test_only_the_ones_that_count_are_kept_in_order():
    rows = [listed(9, OTHER), listed(7, OURS), listed(5, OURS)]
    assert [p["number"] for p in card_pr.our_own(rows)] == [7, 5]
    assert card_pr.our_own([]) == [] == card_pr.our_own(rows[:1])


@pytest.mark.parametrize("said", UNSAID)
def test_a_record_not_described_in_full_is_unreadable(said):
    with pytest.raises(card_pr.PrLookupError):
        card_pr.our_own([listed(7, OURS), listed(9, said)])


def test_a_full_listing_with_none_that_counts_is_unreadable():
    rows = [listed(100 + n, OTHER) for n in range(30)]
    with pytest.raises(card_pr.PrLookupError):
        card_pr.our_own(rows)
    assert card_pr.our_own(rows[1:]) == []


# the body ----------------------------------------------------------------- #

def refresh(*rows):
    gh = body.FakeGh(prs=list(rows))
    return body.proof_pr_body.refresh(body.REPO, body.CARD, body.CARD_URL, gh=gh), gh


def asked(calls):
    listing = next(c for c in calls if list(c[:2]) == ["pr", "list"])
    return listing[listing.index("--json") + 1].split(",")


def test_the_body_goes_on_the_pull_request_that_counts():
    code, gh = refresh(listed(9, OTHER), listed(7, OURS))
    assert code == 0 and "isCrossRepository" in asked(gh.calls)
    assert [c[2] for c in gh.calls if c[:2] == ["pr", "edit"]] == ["7"]


def test_no_body_is_written_when_none_counts():
    code, gh = refresh(listed(9, OTHER))
    assert code == 0 and gh.bodies == []


@pytest.mark.parametrize("said", UNSAID)
def test_no_body_is_written_on_an_unread_answer(said):
    code, gh = refresh(listed(9, said))
    assert code != 0 and gh.bodies == []


# opening and closing ------------------------------------------------------ #

def test_the_record_opens_its_own_beside_another():
    for state in ("OPEN", "CLOSED"):
        gh, thread = records.FakeGH({records.HEAD: records.MET},
                                    [listed(9, OTHER, state=state)]), records.Thread()
        assert records.decide(gh, thread) == prp.OPENED
        assert [c[:2] for c in gh.writes()] == [["pr", "create"]]


def test_a_waiting_record_closes_its_own_only():
    gh = records.FakeGH({records.HEAD: records.WAITING}, [listed(9, OTHER), listed(7, OURS)])
    assert records.decide(gh, records.Thread()) == prp.CLOSED_AND_HELD
    assert [c[:3] for c in gh.writes()] == [["pr", "close", "7"]]


@pytest.mark.parametrize("said", UNSAID)
def test_nothing_is_decided_on_an_unread_answer(said):
    gh, thread = records.FakeGH({records.HEAD: records.MET}, [listed(9, said)]), records.Thread()
    assert records.decide(gh, thread) == prp.NO_RECORD
    with pytest.raises(RuntimeError):
        prp._pulls(records.REPO, records.BRANCH, gh)
    assert gh.writes() == [] and thread.posted == {}


def sweep(*rows, limit=None):
    gh, thread = records.FakeGH({records.HEAD: records.WAITING}, rows), records.Thread()
    code = prp.sweep(records.REPO, gh=gh, comment=thread.comment, observe=thread.observe,
                     voices=thread.voices, live=True, now=records.NOW)
    return code, gh, thread


def test_the_sweep_reads_past_another():
    code, gh, thread = sweep(listed(9, OTHER))
    assert code == 0 and gh.writes() == [] and thread.posted == {}
    assert "isCrossRepository" in asked(gh.calls)
    assert not any(c[:2] == ["pr", "view"] for c in gh.calls)


def test_the_sweep_closes_the_one_that_counts():
    code, gh, thread = sweep(listed(9, OTHER), listed(7, OURS))
    assert code == 0 and [c[:3] for c in gh.writes()] == [["pr", "close", "7"]]
    assert thread.holds()


@pytest.mark.parametrize("said", UNSAID)
def test_the_sweep_writes_nothing_on_an_unread_answer_and_goes_on(said, capsys):
    other = "agent/DRE-7002-proof-record"
    code, gh, thread = sweep(listed(9, said), listed(7, OURS, headRefName=other))
    assert [c[:3] for c in gh.writes()] == [["pr", "close", "7"]]
    assert code == 1 and list(thread.posted) == ["DRE-7002"]
    assert "#9" in capsys.readouterr().out


# the record on the branch ------------------------------------------------- #

def test_the_records_path_comes_from_the_one_that_counts():
    seen = []

    def gh(args):
        seen.append(list(args))
        if args[:2] == ["pr", "list"]:
            return json.dumps([listed(9, OTHER), listed(7, OURS)])
        return json.dumps({"files": [{"path": records.PATH, "changeType": "ADDED"}]})
    assert proof_record._blob_path(records.REPO, records.BRANCH, gh) == (records.PATH, None)
    assert [c[2] for c in seen if c[:2] == ["pr", "view"]] == ["7"]


@pytest.mark.parametrize("said", UNSAID)
def test_the_records_path_is_unread_on_an_unread_answer(said):
    with pytest.raises(RuntimeError):
        proof_record._blob_path(records.REPO, records.BRANCH,
                                lambda args: json.dumps([listed(9, said)]))


def heads(monkeypatch, *rows):
    monkeypatch.setattr(reconcile, "gh_read", lambda *args: json.dumps(rows))
    return proof_dispatch.open_record_heads(records.REPO)


def test_the_open_heads_are_those_that_count(monkeypatch):
    rows = [listed(9, OTHER, headRefOid="f" * 40), listed(7, OURS), listed(5, {}, headRefName="x")]
    assert heads(monkeypatch, *rows) == {records.BRANCH: records.HEAD}
    assert heads(monkeypatch, *reversed(rows)) == {records.BRANCH: records.HEAD}


@pytest.mark.parametrize("said", UNSAID)
def test_the_open_heads_are_unread_on_an_unread_answer(monkeypatch, said):
    with pytest.raises(RuntimeError):
        heads(monkeypatch, listed(9, said))


def overdue(*rows):
    def gh(args):
        if args[:2] == ["pr", "list"]:
            return json.dumps(rows if "--head" in args else [])
        if "/git/ref/heads/" in args[1]:
            return json.dumps({"object": {"sha": records.HEAD}})
        return json.dumps({"encoding": "base64", "sha": "b",
                           "content": records._b64(records.MET)})
    return proof_overdue._record(records.CARD, records.REPO, "", gh)


def test_the_overdue_reading_names_the_one_that_counts():
    files = [{"path": records.PATH, "changeType": "ADDED"}]
    mine = listed(7, OURS, state="CLOSED", files=files)
    theirs = listed(9, OTHER, state="CLOSED", files=[{"path": "docs/x.md", "changeType": "ADDED"}])
    found = overdue(theirs, mine)
    assert found["pr"]["number"] == 7 and found["path"] == records.PATH


@pytest.mark.parametrize("said", UNSAID)
def test_the_overdue_reading_is_unread_on_an_unread_answer(said):
    with pytest.raises(RuntimeError):
        overdue(listed(9, said, state="CLOSED", files=[]))


# the notes on a standing record ------------------------------------------- #

def plain(pr, said):
    """The made-up pull request with `said` in place of whose it is."""
    return {**{k: v for k, v in pr.items() if k != "isCrossRepository"}, **said}


def world(*prs, closed=()):
    return stuck.World(list(prs), [stuck._card(lane="Queued")], closed=closed)


def test_only_the_one_that_counts_is_named():
    at = world(plain(stuck._pr(hours=90), OTHER))
    assert at.run() == [] and at.bodies() == []
    at.raised.assert_not_called()
    at = world(plain(stuck._pr(9, hours=90), OTHER), plain(stuck._pr(7), OURS))
    at.run()
    assert len(at.bodies()) == 1 and "#7" in at.bodies()[0]
    assert all("isCrossRepository" in c[c.index("--json") + 1] for c in at.listings)


@pytest.mark.parametrize("said", UNSAID)
def test_an_unread_answer_names_nothing_and_resolves_nothing(said, capsys):
    at = world(plain(stuck._pr(9), said), closed=[plain(stuck._closed(7), OURS)])
    assert ["#9" in line for line in at.run()] == [True]
    assert at.bodies() == [] and "#9" in capsys.readouterr().err
    at.resolved.assert_not_called()


@pytest.mark.parametrize("said", [OTHER, *UNSAID])
def test_only_the_one_that_counts_resolves_an_alert(said):
    at = world(closed=[plain(stuck._closed(9), said)])
    at.run()
    at.resolved.assert_not_called()
    at = world(closed=[plain(stuck._closed(7), OURS)])
    at.run()
    assert at.resolved.call_count == 1
