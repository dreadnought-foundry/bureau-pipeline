"""An initiative's mandate, read from the console's record (DRE-9947, DRE-10263).

The console keeps each initiative's mandate as a record, and the read door
serves every one at `/mandates` (`bureau_read.mandates()`). `mandate.read`
turns that answer into records grouped by initiative id, and `mandate.live`
judges them: a record is live only when its `status` is `signed`, it names
this initiative, it is well formed (`mandate.problem`), and its `ends` is
`standing` or not yet past in PT. Everything else is no live mandate, with
the reason. No Linear comment is read for a mandate any more: the console's
owner rule is the signature, so `ceo_ids` is accepted and ignored.

`mandate.read` is tested against a stubbed `bureau_read.mandates`, with
Linear's client failing any request it is sent.

Run: python3 -m pytest tests/test_mandate.py -v
"""

from __future__ import annotations

import ast
import re
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
SCRIPT = SCRIPTS / "mandate.py"
sys.path.insert(0, str(SCRIPTS))

import bureau_read  # noqa: E402
import green_light_reply  # noqa: E402
import linear_ops  # noqa: E402
import mandate  # noqa: E402

NAME = "DeltaSolv MVP"
IID = "init-delta"
ON = date(2026, 12, 9)
BY = "the CEO, signed in Linear"


def _entry(*, iid=IID, name=NAME, rid="rec-1", at="2026-12-08T20:00:00.000Z", **over) -> dict:
    """One entry as the door serves it at `/mandates`."""
    row = {"initiative_id": iid, "initiative": name, "status": "signed", "epics": 2,
           "cards_per_epic": 12, "repos": ["deltasolv", "foundry"], "ends": "2026-12-31",
           "kept_acts": [], "by": BY, "at": at, "record_id": rid,
           "carried_from": f"comment-of-{rid}"}
    row.update(over)
    return row


def _answer(*entries) -> dict:
    return {"schema": "bureau-read/1", "read_at": "2026-12-13T01:21:57Z",
            "mandates": [dict(e) for e in entries]}


def _record(**over) -> dict:
    """One record as `mandate.read` groups it."""
    return mandate.record(_entry(**over))


def _live(records, on=ON, name=NAME, **kw):
    return mandate.live(name, records, on=on, **kw)


@pytest.fixture
def no_linear():
    """Linear's client fails any request it is sent."""
    def refuse(*_a, **_k):
        raise AssertionError("mandate sent Linear a request")

    with mock.patch.object(linear_ops, "gql", side_effect=refuse), \
            mock.patch.object(linear_ops, "gql_paged", side_effect=refuse):
        yield


def _door(*entries):
    return mock.patch.object(bureau_read, "mandates", return_value=_answer(*entries))


# --------------------------------------------------------------------------- #
# a record is what read groups                                                 #
# --------------------------------------------------------------------------- #


def test_a_record_keeps_the_keys_the_fingerprints_and_reconcile_read():
    got = _record()
    assert got == {"id": "rec-1", "createdAt": "2026-12-08T20:00:00.000Z",
                   "initiative": {"id": IID, "name": NAME}, "status": "signed",
                   "epics": 2, "cards_per_epic": 12, "repos": ["deltasolv", "foundry"],
                   "ends": "2026-12-31", "kept_acts": [], "by": BY,
                   "carried_from": "comment-of-rec-1"}
    assert "body" not in got and "user" not in got


# --------------------------------------------------------------------------- #
# a signed record is read into its limits                                      #
# --------------------------------------------------------------------------- #


def test_a_signed_record_in_date_is_read_into_its_limits():
    got = _live([_record(rid="rec-signed")])
    assert isinstance(got, mandate.Mandate), got
    assert got.initiative == NAME
    assert got.epics == 2
    assert got.cards_per_epic == 12
    assert got.repos == ("deltasolv", "foundry")
    assert got.ends == date(2026, 12, 31)
    assert got.kept_acts == ()
    assert got.standing is False
    assert got.comment_id == "rec-signed"
    assert got.signed_at == "2026-12-08T20:00:00.000Z"
    assert got.by == BY


def test_kept_acts_are_read_when_named():
    got = _live([_record(kept_acts=["aws-access", "github-secrets"])])
    assert got.kept_acts == ("aws-access", "github-secrets")


def test_live_takes_the_initiative_as_read_by_epic_initiative():
    import epic_initiative
    it = epic_initiative.Initiative(IID, NAME, "Active", None)
    assert isinstance(mandate.live(it, [_record()], on=ON), mandate.Mandate)


@pytest.mark.parametrize("ceo_ids", [None, frozenset(), frozenset({"someone-else"}),
                                     ["anybody"], "a-string"])
def test_ceo_ids_is_accepted_and_changes_nothing(ceo_ids):
    """The console's owner rule is the signature now: a signed, in-date
    record reads live whatever `ceo_ids` is passed, and a draft reads the
    same draft."""
    signed, draft = [_record()], [_record(status="draft")]
    assert _live(signed, ceo_ids=ceo_ids) == _live(signed)
    assert isinstance(_live(signed, ceo_ids=ceo_ids), mandate.Mandate)
    assert _live(draft, ceo_ids=ceo_ids) == _live(draft) == mandate.NoMandate(mandate.DRAFT)


def test_the_declared_ceo_ids_change_nothing_either():
    ids = green_light_reply.ceo_user_ids()
    for records in ([_record()], [_record(status="revoked")], []):
        assert _live(records, ceo_ids=ids) == _live(records)


def test_a_mandate_built_without_by_still_constructs():
    """`by` is last and defaults to "": every existing constructor call works."""
    got = mandate.Mandate(initiative=NAME, epics=1, cards_per_epic=1, repos=("foundry",),
                          ends=mandate.STANDING, kept_acts=(), standing=True,
                          comment_id="x", signed_at="")
    assert got.by == ""
    assert [f for f in mandate.Mandate.__dataclass_fields__][-1] == "by"


# --------------------------------------------------------------------------- #
# each way a record is not a live mandate — one test each                      #
# --------------------------------------------------------------------------- #


def test_no_record_is_no_mandate_in_the_console():
    assert mandate.NO_COMMENT == "no mandate in the console"
    assert _live([]) == mandate.NoMandate("no mandate in the console")
    assert _live(None) == mandate.NoMandate("no mandate in the console")


def test_a_draft_is_no_live_mandate():
    assert _live([_record(status="draft")]) == mandate.NoMandate("draft, not signed")


def test_a_revoked_record_names_who_revoked_it_and_the_day_in_pt():
    # 06:30 UTC on Dec 10 is 22:30 PT on Dec 9.
    got = _live([_record(status="revoked", by="the CEO", at="2026-12-10T06:30:00.000Z")])
    assert got == mandate.NoMandate("revoked by the CEO on 2026-12-09")


def test_a_dated_record_that_ended_the_day_before_is_expired():
    assert _live([_record(ends="2026-12-08")]) == mandate.NoMandate("expired on 2026-12-08")


def test_a_record_naming_another_initiative_is_not_this_initiatives_mandate():
    got = _live([_record(name="Forge")])
    assert got == mandate.NoMandate("names another initiative")


def test_a_malformed_record_reads_malformed_with_what():
    got = _live([_record(cards_per_epic=13)])
    assert isinstance(got, mandate.NoMandate)
    assert got.reason.startswith("malformed: ") and "cards_per_epic" in got.reason


@pytest.mark.parametrize("change, what", [
    ({"epics": 0}, "epics"),
    ({"epics": True}, "epics"),
    ({"epics": 1.5}, "epics"),
    ({"cards_per_epic": 0}, "cards_per_epic"),
    ({"repos": ["no-such-repo"]}, "repos"),
    ({"repos": "deltasolv"}, "repos"),
    ({"ends": "2026-13-01"}, "ends"),
    ({"ends": "forever"}, "ends"),
    ({"kept_acts": ["launch-missiles"]}, "kept_acts"),
    ({"status": "approved"}, "status"),
    ({"name": ""}, "initiative"),
])
def test_each_field_is_checked(change, what):
    got = _live([_record(**change)], name=change.get("name", NAME))
    assert isinstance(got, mandate.NoMandate)
    assert got.reason.startswith("malformed: ") and what in got.reason, got.reason


def test_a_record_missing_a_field_is_malformed():
    rec = _record()
    del rec["kept_acts"]
    got = _live([rec])
    assert got.reason.startswith("malformed: ") and "kept_acts" in got.reason


def test_a_record_that_is_not_an_object_is_malformed():
    assert _live(["rec-1"]).reason.startswith("malformed: ")


# --------------------------------------------------------------------------- #
# the end day is read in PT                                                    #
# --------------------------------------------------------------------------- #


def test_a_dated_record_is_live_on_its_end_day_and_not_the_day_after():
    records = [_record(ends="2026-12-31")]
    assert isinstance(_live(records, on=date(2026, 12, 31)), mandate.Mandate)
    assert _live(records, on=date(2027, 1, 1)) == mandate.NoMandate("expired on 2026-12-31")


def test_the_end_day_is_the_day_in_pt_not_in_utc():
    records = [_record(ends="2026-12-31")]
    late_pt = datetime(2027, 1, 1, 7, 30, tzinfo=timezone.utc)
    assert isinstance(_live(records, on=late_pt), mandate.Mandate)
    next_pt = datetime(2027, 1, 1, 8, 30, tzinfo=timezone.utc)
    assert _live(records, on=next_pt) == mandate.NoMandate("expired on 2026-12-31")


def test_a_standing_record_never_expires():
    got = _live([_record(ends="standing")], on=date(2099, 1, 1))
    assert isinstance(got, mandate.Mandate)
    assert got.standing is True and got.ends == "standing"


# --------------------------------------------------------------------------- #
# several records: the newest live one wins, and the reason is the newest's    #
# --------------------------------------------------------------------------- #


def test_of_two_live_records_the_newer_wins():
    older = _record(rid="old", epics=1, at="2026-12-01T10:00:00.000Z")
    newer = _record(rid="new", epics=3, at="2026-12-05T10:00:00.000Z")
    for order in ([older, newer], [newer, older]):
        got = _live(order)
        assert got.comment_id == "new" and got.epics == 3


def test_with_none_live_the_newest_records_reason_is_given():
    draft = _record(rid="d", status="draft", at="2026-12-01T10:00:00.000Z")
    revoked = _record(rid="r", status="revoked", by="the CEO",
                      at="2026-12-05T18:00:00.000Z")
    assert _live([draft, revoked]) == mandate.NoMandate("revoked by the CEO on 2026-12-05")


def test_a_newer_revoke_is_not_overridden_by_an_older_in_date_signed_record():
    """A revoke is the CEO's stop: whether the console keeps one record per
    initiative or a history, an older signed record never outlives it."""
    signed = _record(rid="s", ends="2026-12-31", at="2026-12-08T20:00:00.000Z")
    revoked = _record(rid="r", status="revoked", by="the CEO",
                      at="2026-12-12T20:00:00.000Z")
    for order in ([revoked, signed], [signed, revoked]):
        assert _live(order) == mandate.NoMandate("revoked by the CEO on 2026-12-12")


def test_a_signed_record_newer_than_a_revoke_reads_live():
    """A re-sign after a revoke is the newest word, so it stands."""
    revoked = _record(rid="r", status="revoked", by="the CEO",
                      at="2026-12-08T20:00:00.000Z")
    signed = _record(rid="s", ends="2026-12-31", at="2026-12-12T20:00:00.000Z")
    got = _live([revoked, signed])
    assert isinstance(got, mandate.Mandate) and got.comment_id == "s"


def test_a_revoke_naming_another_initiative_does_not_stop_the_walk():
    other = _record(rid="o", status="revoked", name="Some other initiative",
                    at="2026-12-12T20:00:00.000Z")
    signed = _record(rid="s", ends="2026-12-31", at="2026-12-08T20:00:00.000Z")
    got = _live([other, signed])
    assert isinstance(got, mandate.Mandate) and got.comment_id == "s"


# --------------------------------------------------------------------------- #
# read — one door read, grouped by initiative, and nothing sent to Linear       #
# --------------------------------------------------------------------------- #


FOUR = (
    _entry(iid="i-delta", name="DeltaSolv MVP", rid="r-delta"),
    _entry(iid="i-forge", name="Forge", rid="r-forge", epics=1,
           repos=["agent-bureau", "bureau-pipeline", "foundry", "portico"]),
    _entry(iid="i-loops", name="Loops", rid="r-loops", epics=1, ends="standing",
           repos=["agent-bureau"]),
    _entry(iid="i-waits", name="Work never waits on a person", rid="r-waits",
           status="draft", ends="standing", carried_from=None,
           by="carried over from the committed draft"),
)


def test_read_with_no_ids_groups_every_initiative_the_door_serves(no_linear):
    with _door(*FOUR) as door:
        got = mandate.read()
    assert door.call_count == 1
    assert set(got) == {"i-delta", "i-forge", "i-loops", "i-waits"}
    assert got["i-forge"] == [mandate.record(FOUR[1])]
    assert got["i-forge"][0]["initiative"] == {"id": "i-forge", "name": "Forge"}


def test_read_of_asked_ids_keys_every_one_and_holds_only_theirs(no_linear):
    with _door(*FOUR):
        got = mandate.read(["i-loops", "i-nobody", "i-loops"])
    assert list(got) == ["i-loops", "i-nobody"]
    assert [r["id"] for r in got["i-loops"]] == ["r-loops"]
    assert got["i-nobody"] == []


def test_read_of_no_initiative_asks_nothing(no_linear):
    with _door(*FOUR) as door:
        assert mandate.read([]) == {}
    assert door.call_count == 0


def test_a_door_that_cannot_be_read_raises_never_no_mandates(no_linear):
    failed = bureau_read.ReadUnknown("unavailable", "HTTP 404", status=404)
    with mock.patch.object(bureau_read, "mandates", side_effect=failed):
        with pytest.raises(bureau_read.ReadUnknown):
            mandate.read()
        with pytest.raises(bureau_read.ReadUnknown):
            mandate.read(["i-delta"])


def test_read_then_live_decides_the_four_carried_mandates(no_linear):
    with _door(*FOUR):
        got = mandate.read()
    names = {iid: recs[0]["initiative"]["name"] for iid, recs in got.items()}
    answers = {names[i]: _live(got[i], name=names[i]) for i in got}
    assert {n for n, a in answers.items() if isinstance(a, mandate.Mandate)} == {
        "DeltaSolv MVP", "Forge", "Loops"}
    assert answers["Work never waits on a person"] == mandate.NoMandate(mandate.DRAFT)
    assert answers["Forge"].comment_id == "r-forge"


def test_the_module_sends_linear_nothing():
    """No function here calls Linear's client: the read is the door's."""
    tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
    called = {getattr(n.func, "attr", getattr(n.func, "id", None))
              for n in ast.walk(tree) if isinstance(n, ast.Call)}
    assert not called & {"gql", "gql_paged"}
    assert "import linear_ops" not in SCRIPT.read_text(encoding="utf-8")


def test_the_module_commits_no_linear_user():
    text = SCRIPT.read_text(encoding="utf-8")
    assert not re.search(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", text)
    assert not re.search(r"[\w.+-]+@[\w-]+\.[A-Za-z]{2,}", text)


# --------------------------------------------------------------------------- #
# the CLI                                                                      #
# --------------------------------------------------------------------------- #


def test_show_prints_a_live_mandate_with_its_record(capsys, no_linear):
    with _door(*FOUR):
        assert mandate.main(["show", "Forge", "--on", "2026-12-09"]) == 0
    line, = capsys.readouterr().out.splitlines()
    assert line.startswith("mandate: Forge live — ")
    assert "epics 1" in line and "cards_per_epic 12" in line and "ends 2026-12-31" in line
    assert line.endswith(f" · record r-forge · signed 2026-12-08T20:00:00.000Z by {BY}")


def test_show_prints_none_with_the_reason(capsys, no_linear):
    with _door(*FOUR):
        assert mandate.main(["show", "Work never waits on a person", "--on",
                             "2026-12-09"]) == 0
        assert mandate.main(["show", "Nobody's", "--on", "2026-12-09"]) == 0
        assert mandate.main(["show", "Forge", "--on", "2027-01-01"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "mandate: Work never waits on a person none — draft, not signed",
        "mandate: Nobody's none — no mandate in the console",
        "mandate: Forge none — expired on 2026-12-31",
    ]


def test_show_exits_1_when_the_door_cannot_be_read(capsys, no_linear):
    failed = bureau_read.ReadUnknown("unavailable", "HTTP 404", status=404)
    with mock.patch.object(bureau_read, "mandates", side_effect=failed):
        assert mandate.main(["show", "Forge"]) == 1
    assert "could not read" in capsys.readouterr().err


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(pytest.main([__file__, "-v"]))
