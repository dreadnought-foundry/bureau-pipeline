"""The acts the CEO's identities made in one Pacific day (DRE-10439, epic DRE-9946).

`scripts/ceo_identity_acts.py` counts, for one day `[00:00, 24:00)` in
`America/Los_Angeles`, every act of eight kinds: the CEO's Linear account's
comments, created cards and card changes (recognized only by the ids already
declared in `config/green-light-reply.json`), the console's signed answers and
groom decisions (recognized by the console's signature, through
`console_receipt` alone), the console's mandate presses and the planner line's
order (read through the read door), and the console's unsigned presses that
leave a comment as the pipeline's own Linear user. It reads, and acts on
nothing.

What this file proves, one section per acceptance criterion:

  1. Each of the eight kinds counts one act inside the day, `by_kind` holds all
     eight keys, and the minute before 00:00 PT and 00:00 PT the next day are
     left out — on a standard-time day, a daylight-time day and the day the
     clocks go back.
  2. `read_history` filters `updatedAt` with `gte` at 00:00 PT and no upper
     bound, and a change made on the day counts though the card was touched
     after it — read the next day or three days late.
  3. A full history window whose oldest entry is inside the day raises
     `Unread` naming the card; one that reaches before the day counts.
  4. The console's Approve press counts as `console-press` only on the
     pipeline's own comment that opens with the press line.
  5. The known Approve on DRE-9943 is read once per process, and a key that is
     not its author's — or a thread with no Approve — makes the day unread.
  6. Three comments count as no act.
  7. An unchecked answer, a failed Linear read and an unknown viewer each
     make the day unread, never zero.
  8. Two groom decisions read while the key cannot be fetched make the day
     unread with the `Verifier`'s reason; with the key, two acts.
  9. A groom receipt is checked against the batch its marker names, and the
     module never calls `groomer.vouch` or `groomer.decision_records`.
 10. `/mandates` records count by their `at`, named by their initiative.
 11. A failed `/mandates` read makes the day unread; the two door reads are
     each asked once per process.
 12. `/planning-order` counts one act when its `set_at` is inside the day.
 13. `not_read` names the six things the count cannot see.
 14. A console answer is counted through `console_receipt` alone, once per
     receipt, and the module does not import `spoken_thread`.
 15. Nothing identifying is printed or returned.
 16. Every query passes `board_snapshot.assert_read_only`.
 17. The read check lists the module's three read sites as kept.

Run: cd bureau-pipeline && python3 -m pytest tests/test_ceo_identity_acts.py -v
"""
from __future__ import annotations

import ast
import copy
import json
import os
import re
import subprocess
import sys
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")

import board_snapshot  # noqa: E402
import bureau_read  # noqa: E402
import ceo_identity_acts as cia  # noqa: E402
import check_linear_reads as clr  # noqa: E402
import console_receipt  # noqa: E402
import console_receipt_vectors as vec  # noqa: E402
import green_light_reply  # noqa: E402
import linear_ops  # noqa: E402
import linear_teams  # noqa: E402

MODULE = ROOT / "scripts" / "ceo_identity_acts.py"
PT = ZoneInfo("America/Los_Angeles")
UTC = timezone.utc

#: Planted identifying values. None may appear in anything the module prints
#: or returns.
CEO_ID = "planted-ceo-linear-id-4c1e"
CEO_NAME = "Planted Ceo Person"
CEO_EMAIL = "planted.ceo@example.test"
OTHER_ID = "planted-other-linear-id-9b2d"
OTHER_NAME = "Planted Other Person"
OTHER_EMAIL = "planted.other@example.test"
VIEWER_ID = "planted-pipeline-viewer-id-77aa"
VIEWER_NAME = "Planted Fleet User"
MANDATE_BY = "Planted Mandate Signer <planted.signer@example.test>"
ORDER_BY = "Planted Order Setter <planted.order@example.test>"
PLANTED = (CEO_ID, CEO_NAME, CEO_EMAIL, OTHER_ID, OTHER_NAME, OTHER_EMAIL,
           VIEWER_ID, VIEWER_NAME, "planted.signer@example.test",
           "Planted Mandate Signer", "planted.order@example.test", "Planted Order Setter")

APPROVE = "Approved by [the CEO] ([sign-in id withheld]) via the console"
ANCHOR_BODY = (f"{APPROVE}\n\nThe epic moves to In Progress.")

STANDARD_DAY = date(2026, 12, 10)
DAYLIGHT_DAY = date(2026, 7, 15)
FALL_BACK_DAY = date(2026, 11, 1)


# --------------------------------------------------------------------------- #
# times and signing                                                            #
# --------------------------------------------------------------------------- #

def at_pt(day: date, hh: int, mm: int = 0, ss: int = 0) -> datetime:
    return datetime.combine(day, time(hh, mm, ss), tzinfo=PT)


def linear_stamp(moment: datetime) -> str:
    """Linear's own spelling of an instant: UTC, milliseconds, `Z`."""
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def receipt_stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def midnight(day: date) -> datetime:
    return datetime.combine(day, time(0), tzinfo=PT)


def _openssl():
    return vec.capable_openssl()


OPENSSL = _openssl()
needs_openssl = pytest.mark.skipif(OPENSSL is None,
                                   reason="no OpenSSL 3 that can sign Ed25519 here")


def vector_key() -> console_receipt.PublicKey:
    return console_receipt.PublicKey.from_b64(vec.PUBLIC_KEY_B64)




def signed_answer(card: str, moment: datetime, words: str = "Go with B.") -> str:
    """A console answer the test key signs, for `card` at `moment`."""
    head = f"Answer from Test Owner (signed in to the console), {moment:%Y-%m-%d %H:%M} PT:"
    text = f"{head}\n\n{words}"
    digest = console_receipt.answer_sha256(text)
    at = receipt_stamp(moment)
    sig = vec.b64url(vec.sign(console_receipt.answer_signed_bytes(card, digest, vec.USER, at),
                              openssl=OPENSSL))
    trailer = console_receipt.answer_trailer(card=card, sha256=digest, user=vec.USER, at=at,
                                             kid=vec.KID, sig=sig)
    return f"{text}\n\n{trailer}"


def signed_groom(card: str, moment: datetime, proposal: str = "abcdef123456") -> str:
    """A console groom decision the test key signs, for `card` at `moment`."""
    marker = f"🧺 groom-declined: {proposal} — not this batch"
    at = receipt_stamp(moment)
    sig = vec.b64url(vec.sign(console_receipt.signed_bytes(marker, card, proposal, vec.USER, at),
                              openssl=OPENSSL))
    trailer = console_receipt.trailer(card=card, proposal=proposal, user=vec.USER, at=at,
                                      kid=vec.KID, sig=sig)
    return (f"{marker}\n\nDecided in the console by Test Owner (tenant owner) at "
            f"{moment:%Y-%m-%d %H:%M} PT.\n{trailer}")


# --------------------------------------------------------------------------- #
# Linear nodes and door answers                                                #
# --------------------------------------------------------------------------- #

def person(user_id: str | None) -> dict | None:
    if user_id is None:
        return None
    name, email = {CEO_ID: (CEO_NAME, CEO_EMAIL), OTHER_ID: (OTHER_NAME, OTHER_EMAIL),
                   VIEWER_ID: (VIEWER_NAME, "planted.fleet@example.test")}[user_id]
    return {"id": user_id, "name": name, "email": email, "displayName": name}


_COUNTER = [0]


def comment(card: str, moment, body: str, user_id: str | None) -> dict:
    _COUNTER[0] += 1
    stamp = moment if isinstance(moment, str) else linear_stamp(moment)
    return {"id": f"comment-{_COUNTER[0]}", "createdAt": stamp, "body": body,
            "user": person(user_id), "issue": {"identifier": card}}


def created(card: str, moment: datetime, creator: str | None) -> dict:
    return {"identifier": card, "createdAt": linear_stamp(moment), "creator": person(creator)}


def entry(moment: datetime, actor: str | None) -> dict:
    return {"createdAt": linear_stamp(moment), "actor": person(actor)}


def issue(card: str, entries: list[dict], *, updated: datetime, more: bool = False) -> dict:
    ordered = sorted(entries, key=lambda e: e["createdAt"], reverse=True)
    return {"identifier": card, "updatedAt": linear_stamp(updated),
            "history": {"nodes": ordered, "pageInfo": {"hasNextPage": more}}}


def mandate_entry(initiative_id: str, name: str, moment, *, status: str = "signed",
                  carried_from=None, by: str = MANDATE_BY) -> dict:
    stamp = moment if moment is None or isinstance(moment, str) else linear_stamp(moment)
    return {"initiative_id": initiative_id, "initiative": name,
            "record_id": f"record-{initiative_id}-{stamp}", "at": stamp, "status": status,
            "epics": 2, "cards_per_epic": 6, "repos": ["bureau-pipeline"], "ends": "standing",
            "kept_acts": [], "by": by, "carried_from": carried_from}


class World:
    """Everything `day()` reads, stubbed, with every read recorded."""

    def __init__(self, monkeypatch):
        self.comments: list[dict] = []
        self.created: list[dict] = []
        self.issues: list[dict] = []
        self.viewer: str | None = VIEWER_ID
        self.anchor: list[dict] | Exception = [
            {"body": "▶️ Epic activated", "authored_by_pipeline": True, "created_at": None},
            {"body": ANCHOR_BODY, "authored_by_pipeline": True,
             "created_at": "2026-12-10T03:10:06.000Z"}]
        self.mandates: list[dict] | Exception = []
        self.order: bureau_read.PlanningOrder | Exception = bureau_read.PlanningOrder(
            order=[], set_at=None, set_by=None)
        self.linear_error: Exception | None = None
        self.sent: list[tuple[str, dict, str]] = []
        self.anchor_reads: list[tuple[str, bool]] = []
        self.mandate_reads = 0
        self.order_reads = 0
        self.verifier = console_receipt.Verifier(key_loader=vector_key)
        monkeypatch.setattr(linear_ops, "gql_paged", self.gql_paged)
        monkeypatch.setattr(linear_ops, "gql", self.gql)
        monkeypatch.setattr(linear_ops, "viewer_id", lambda: self.viewer)
        monkeypatch.setattr(linear_ops, "comment_records", self.comment_records)
        monkeypatch.setattr(green_light_reply, "ceo_user_ids", lambda *a, **k: frozenset({CEO_ID}))
        monkeypatch.setattr(linear_teams, "team_keys", lambda *a, **k: ["DRE"])
        monkeypatch.setattr(bureau_read, "mandates", self.read_mandates)
        monkeypatch.setattr(bureau_read, "planning_order", self.read_order)
        cia._reset()
        cia._state["verifier"] = self.verifier

    # Linear
    def gql(self, *_a, **_k):  # pragma: no cover — a direct gql is a defect
        raise AssertionError("ceo_identity_acts sent a query outside gql_paged")

    def gql_paged(self, query, variables=None, *, connection="issues"):
        board_snapshot.assert_read_only(query)
        self.sent.append((query, dict(variables or {}), connection))
        if self.linear_error is not None:
            raise self.linear_error
        if query == cia.COMMENTS_QUERY:
            return copy.deepcopy(self.comments)
        if query == cia.CREATED_QUERY:
            return copy.deepcopy(self.created)
        if query == cia.HISTORY_QUERY:
            start = datetime.fromisoformat(variables["start"].replace("Z", "+00:00"))
            return copy.deepcopy([
                i for i in self.issues
                if datetime.fromisoformat(i["updatedAt"].replace("Z", "+00:00")) >= start])
        raise AssertionError(f"an unknown query was sent: {query[:80]}")

    def comment_records(self, identifier, *, whole_thread=False):
        self.anchor_reads.append((identifier, whole_thread))
        if isinstance(self.anchor, Exception):
            raise self.anchor
        return copy.deepcopy(self.anchor)

    # the read door
    def read_mandates(self):
        self.mandate_reads += 1
        if isinstance(self.mandates, Exception):
            raise self.mandates
        return {"schema": bureau_read.SCHEMA, "mandates": copy.deepcopy(self.mandates)}

    def read_order(self):
        self.order_reads += 1
        if isinstance(self.order, Exception):
            raise self.order
        return self.order


@pytest.fixture
def world(monkeypatch):
    built = World(monkeypatch)
    yield built
    cia._reset()


def kinds(result: dict) -> dict:
    return {k: v for k, v in result["by_kind"].items() if v}


# --------------------------------------------------------------------------- #
# 1. the eight kinds, inside the day                                            #
# --------------------------------------------------------------------------- #

def eight_kinds(world: World, day: date) -> None:
    before, after = midnight(day) - timedelta(minutes=1), midnight(day + timedelta(days=1))
    world.comments += [
        comment("DRE-101", at_pt(day, 10), "Ship it as written.", CEO_ID),
        comment("DRE-101", before, "A minute early.", CEO_ID),
        comment("DRE-101", after, "The next day.", CEO_ID),
        comment("DRE-106", at_pt(day, 13, 0, 4), signed_answer("DRE-106", at_pt(day, 13)),
                VIEWER_ID),
        comment("DRE-107", at_pt(day, 14, 0, 3), signed_groom("DRE-107", at_pt(day, 14)),
                VIEWER_ID),
        comment("DRE-108", at_pt(day, 15), APPROVE, VIEWER_ID),
        comment("DRE-108", before, APPROVE, VIEWER_ID),
        comment("DRE-108", after, APPROVE, VIEWER_ID),
    ]
    world.created += [
        created("DRE-102", at_pt(day, 11), CEO_ID),
        created("DRE-103", before, CEO_ID),
        created("DRE-104", after, CEO_ID),
    ]
    world.issues += [issue("DRE-105", [
        entry(midnight(day) - timedelta(days=2), CEO_ID),
        entry(before, CEO_ID),
        entry(at_pt(day, 12, 0, 5), CEO_ID),
        entry(at_pt(day, 12, 0, 40), CEO_ID),   # the same minute: one act
        entry(at_pt(day, 12, 1), VIEWER_ID),
        entry(after, CEO_ID),
    ], updated=after + timedelta(minutes=5))]
    world.mandates += [
        mandate_entry("init-a", "Initiative Alpha", at_pt(day, 16)),
        mandate_entry("init-a", "Initiative Alpha", before),
        mandate_entry("init-a", "Initiative Alpha", after),
    ]
    world.order = bureau_read.PlanningOrder(order=["DRE-1", "DRE-2"],
                                            set_at=linear_stamp(at_pt(day, 17)),
                                            set_by=ORDER_BY)


@needs_openssl
@pytest.mark.parametrize("day", [STANDARD_DAY, DAYLIGHT_DAY, FALL_BACK_DAY],
                         ids=["standard-time", "daylight-time", "clocks-go-back"])
def test_each_of_the_eight_kinds_counts_one_act_inside_the_pacific_day(world, day):
    eight_kinds(world, day)
    result = cia.day(day)
    assert set(result) == {"day", "total", "by_kind", "acts", "not_read"}
    assert result["day"] == day.isoformat()
    assert list(result["by_kind"]) == list(cia.KINDS)
    assert result["by_kind"] == {kind: 1 for kind in cia.KINDS}
    assert result["total"] == 8
    acts = {a["kind"]: a for a in result["acts"]}
    d = day.isoformat()
    assert acts["linear-comment"] == {"card": "DRE-101", "initiative": None,
                                      "kind": "linear-comment", "at": f"{d} 10:00 PT"}
    assert acts["linear-created"] == {"card": "DRE-102", "initiative": None,
                                      "kind": "linear-created", "at": f"{d} 11:00 PT"}
    assert acts["linear-change"] == {"card": "DRE-105", "initiative": None,
                                     "kind": "linear-change", "at": f"{d} 12:00 PT"}
    assert acts["console-answer"]["card"] == "DRE-106"
    assert acts["console-groom"]["card"] == "DRE-107"
    assert acts["console-press"] == {"card": "DRE-108", "initiative": None,
                                     "kind": "console-press", "at": f"{d} 15:00 PT"}
    assert acts["console-mandate"] == {"card": None, "initiative": "Initiative Alpha",
                                       "kind": "console-mandate", "at": f"{d} 16:00 PT"}
    assert acts["console-order"] == {"card": None, "initiative": None,
                                     "kind": "console-order", "at": f"{d} 17:00 PT"}
    assert cia.act_name(acts["console-order"]) == "the planner line's order"
    assert cia.act_name(acts["console-mandate"]) == "Initiative Alpha"
    assert cia.act_name(acts["linear-comment"]) == "DRE-101"


def test_the_kinds_are_spelled_once_in_the_contracts_order():
    assert cia.KINDS == ("linear-comment", "linear-created", "linear-change", "console-answer",
                         "console-groom", "console-press", "console-mandate", "console-order")


def test_a_quiet_day_reads_zero_acts_with_all_eight_keys(world):
    result = cia.day(STANDARD_DAY)
    assert result["total"] == 0
    assert result["by_kind"] == {kind: 0 for kind in cia.KINDS}
    assert result["acts"] == []


def test_the_linear_reads_are_asked_for_the_pacific_day_on_the_teams_read(world):
    cia.day(DAYLIGHT_DAY)
    sent = {q: (v, c) for q, v, c in world.sent}
    start = "2026-07-15T07:00:00Z"
    end = "2026-07-16T07:00:00Z"
    assert sent[cia.COMMENTS_QUERY] == ({"teams": ["DRE"], "start": start, "end": end},
                                        "comments")
    assert sent[cia.CREATED_QUERY] == ({"teams": ["DRE"], "start": start, "end": end},
                                       "issues")
    assert sent[cia.HISTORY_QUERY] == ({"teams": ["DRE"], "start": start}, "issues")
    assert len(world.sent) == 3


# --------------------------------------------------------------------------- #
# 2. read_history has no upper bound                                           #
# --------------------------------------------------------------------------- #

def _updated_at_filter(query: str) -> str:
    found = re.findall(r"updatedAt\s*:\s*\{([^}]*)\}", query)
    assert len(found) == 1, query
    return found[0]


def test_read_historys_query_filters_updated_at_from_the_days_start_with_no_upper_bound():
    bound = _updated_at_filter(cia.HISTORY_QUERY)
    assert re.fullmatch(r"\s*gte\s*:\s*\$start\s*", bound), bound
    assert "$end" not in cia.HISTORY_QUERY
    assert "history(first: 100)" in cia.HISTORY_QUERY
    assert re.search(r"issues\(first: 25\b", cia.HISTORY_QUERY)
    assert re.search(r"hasNextPage", cia.HISTORY_QUERY.split("history(first: 100)", 1)[1])


def test_read_history_sends_00_00_pt_of_the_day_as_its_start(world):
    cia.read_history(STANDARD_DAY)
    [(query, variables, connection)] = world.sent
    assert query == cia.HISTORY_QUERY
    assert variables == {"teams": ["DRE"], "start": "2026-12-10T08:00:00Z"}
    assert connection == "issues"


@pytest.mark.parametrize("late_days", [1, 3], ids=["read-next-day", "read-three-days-late"])
def test_a_change_made_on_the_day_counts_though_the_card_was_touched_after_it(world, late_days):
    day = STANDARD_DAY
    touched = midnight(day + timedelta(days=late_days)) + timedelta(minutes=5)
    world.issues.append(issue("DRE-200", [
        entry(midnight(day) - timedelta(days=3), CEO_ID),
        entry(at_pt(day, 15), CEO_ID),
        entry(touched, VIEWER_ID),
    ], updated=touched))
    result = cia.day(day)
    assert result["by_kind"]["linear-change"] == 1
    assert result["acts"] == [{"card": "DRE-200", "initiative": None, "kind": "linear-change",
                               "at": f"{day} 15:00 PT"}]


# --------------------------------------------------------------------------- #
# 3. the nested history window                                                 #
# --------------------------------------------------------------------------- #

def test_a_full_history_window_that_starts_inside_the_day_raises_unread_naming_the_card(world):
    day = STANDARD_DAY
    world.issues.append(issue("DRE-300", [
        entry(midnight(day), OTHER_ID),
        entry(at_pt(day, 9), CEO_ID),
    ], updated=at_pt(day, 9), more=True))
    with pytest.raises(cia.Unread) as raised:
        cia.day(day)
    assert "DRE-300" in str(raised.value)


def test_a_full_history_window_that_reaches_before_the_day_counts_normally(world):
    day = STANDARD_DAY
    world.issues.append(issue("DRE-300", [
        entry(midnight(day) - timedelta(minutes=1), OTHER_ID),
        entry(at_pt(day, 9), CEO_ID),
    ], updated=at_pt(day, 9), more=True))
    result = cia.day(day)
    assert result["by_kind"]["linear-change"] == 1


# --------------------------------------------------------------------------- #
# 4. the console's unsigned press                                              #
# --------------------------------------------------------------------------- #

def test_the_press_line_is_spelled_once():
    assert cia.CONSOLE_PRESS_LINE.pattern == r"^[A-Z][a-z]+ by .+ via the console\.?$"


def test_the_pipelines_approve_comment_counts_one_console_press(world):
    world.comments.append(comment("DRE-400", at_pt(STANDARD_DAY, 9),
                                  f"\n\n{APPROVE}\n\nMoved to In Progress.", VIEWER_ID))
    result = cia.day(STANDARD_DAY)
    assert kinds(result) == {"console-press": 1}


def test_a_pipeline_line_that_mentions_the_console_mid_sentence_is_no_press(world):
    world.comments.append(comment(
        "DRE-400", at_pt(STANDARD_DAY, 9),
        "▶️ Proof run: the CEO answered via the console at 2026-12-01 10:00 PT", VIEWER_ID))
    world.comments.append(comment(
        "DRE-401", at_pt(STANDARD_DAY, 9),
        "the CEO answered via the console at 2026-12-01 10:00 PT", VIEWER_ID))
    assert cia.day(STANDARD_DAY)["total"] == 0


def test_a_persons_approve_text_outside_the_declared_ids_is_no_press(world):
    world.comments.append(comment("DRE-400", at_pt(STANDARD_DAY, 9), APPROVE, OTHER_ID))
    assert cia.day(STANDARD_DAY)["total"] == 0


# --------------------------------------------------------------------------- #
# 5. the known console Approve on DRE-9943                                     #
# --------------------------------------------------------------------------- #

def test_the_anchor_card_is_spelled_once():
    assert cia.PRESS_ANCHOR_CARD == "DRE-9943"


def test_the_anchor_is_read_once_per_process_over_two_days(world):
    world.comments.append(comment("DRE-400", at_pt(STANDARD_DAY, 9), APPROVE, VIEWER_ID))
    assert cia.day(STANDARD_DAY)["by_kind"]["console-press"] == 1
    assert cia.day(STANDARD_DAY + timedelta(days=1))["total"] == 0
    assert world.anchor_reads == [("DRE-9943", True)]


def test_an_anchor_written_by_another_user_makes_the_day_unread(world):
    world.comments.append(comment("DRE-400", at_pt(STANDARD_DAY, 9), APPROVE, VIEWER_ID))
    world.anchor[1]["authored_by_pipeline"] = False
    with pytest.raises(cia.Unread) as raised:
        cia.day(STANDARD_DAY)
    assert "DRE-9943" in str(raised.value)
    assert str(raised.value) == (
        "the Linear key this run holds is not the user the console posts its Approve as: "
        "DRE-9943's console Approve reads as another user's")
    # And once per process: the second day is unread too, with no second read.
    with pytest.raises(cia.Unread):
        cia.day(STANDARD_DAY + timedelta(days=1))
    assert world.anchor_reads == [("DRE-9943", True)]


def test_a_thread_with_no_approve_makes_the_day_unread(world):
    world.anchor = [{"body": "▶️ Epic activated", "authored_by_pipeline": True,
                     "created_at": None},
                    {"body": "the CEO answered via the console at 2026-12-09 19:10 PT",
                     "authored_by_pipeline": True, "created_at": None}]
    with pytest.raises(cia.Unread) as raised:
        cia.day(STANDARD_DAY)
    assert str(raised.value) == ("the known console Approve on DRE-9943 was not found, so "
                                 "the console's author cannot be checked")


def test_a_failed_anchor_read_makes_the_day_unread(world):
    world.anchor = RuntimeError("Linear answered HTTP 502")
    with pytest.raises(cia.Unread) as raised:
        cia.day(STANDARD_DAY)
    assert "HTTP 502" in str(raised.value)


# --------------------------------------------------------------------------- #
# 6. three comments that are no act                                           #
# --------------------------------------------------------------------------- #

@needs_openssl
def test_three_comments_count_as_no_act(world):
    day = STANDARD_DAY
    answer = signed_answer("DRE-500", at_pt(day, 10))
    world.comments += [
        comment("DRE-500", at_pt(day, 9), "I agree with this plan.", OTHER_ID),
        comment("DRE-500", at_pt(day, 10, 0, 5), answer.replace("Go with B.", "Go with C."),
                VIEWER_ID),
        comment("DRE-500", at_pt(day, 11), "⏳ 2/5 RED", VIEWER_ID),
    ]
    result = cia.day(day)
    assert result["total"] == 0
    assert result["by_kind"] == {kind: 0 for kind in cia.KINDS}


# --------------------------------------------------------------------------- #
# 7. never a zero for a day nobody read                                        #
# --------------------------------------------------------------------------- #

@needs_openssl
def test_an_answer_that_could_not_be_checked_makes_the_day_unread(world):
    def no_key():
        raise console_receipt.KeyUnavailable("HTTP 503 from the console")
    world.verifier = console_receipt.Verifier(key_loader=no_key)
    cia._state["verifier"] = world.verifier
    world.comments.append(comment("DRE-600", at_pt(STANDARD_DAY, 10, 0, 5),
                                  signed_answer("DRE-600", at_pt(STANDARD_DAY, 10)), VIEWER_ID))
    with pytest.raises(cia.Unread) as raised:
        cia.day(STANDARD_DAY)
    assert "HTTP 503 from the console" in str(raised.value)


def test_a_failed_linear_read_makes_the_day_unread(world):
    world.linear_error = RuntimeError("Linear rate limit reached")
    with pytest.raises(cia.Unread) as raised:
        cia.day(STANDARD_DAY)
    assert "Linear rate limit reached" in str(raised.value)


def test_an_unknown_viewer_makes_the_day_unread(world):
    world.viewer = None
    with pytest.raises(cia.Unread):
        cia.day(STANDARD_DAY)


def test_a_failed_viewer_read_makes_the_day_unread(world, monkeypatch):
    def boom():
        raise RuntimeError("viewer read failed")
    monkeypatch.setattr(linear_ops, "viewer_id", boom)
    with pytest.raises(cia.Unread) as raised:
        cia.day(STANDARD_DAY)
    assert "viewer read failed" in str(raised.value)


# --------------------------------------------------------------------------- #
# 8. groom decisions read while the key cannot be fetched                      #
# --------------------------------------------------------------------------- #

def _two_groom_decisions(world: World) -> None:
    second_at = datetime(2026, 9, 13, 18, 0, 0, tzinfo=UTC)
    world.comments += [
        comment(vec.CARD, "2026-09-13T15:15:30.000Z", vec.COMMENT, VIEWER_ID),
        comment("DRE-3701", linear_stamp(second_at + timedelta(seconds=4)),
                signed_groom("DRE-3701", second_at, proposal=vec.PROPOSAL), VIEWER_ID),
    ]


@needs_openssl
def test_groom_decisions_read_without_the_key_make_the_day_unread_with_the_verifiers_reason(
        world):
    def no_key():
        raise console_receipt.KeyUnavailable("TimeoutError: timed out")
    world.verifier = console_receipt.Verifier(key_loader=no_key)
    cia._state["verifier"] = world.verifier
    _two_groom_decisions(world)
    with pytest.raises(cia.Unread) as raised:
        cia.day(date(2026, 9, 13))
    _, why = world.verifier.key()
    assert console_receipt.is_unchecked(why)
    assert str(raised.value) == why


@needs_openssl
def test_the_same_groom_decisions_with_the_key_count_two_acts(world):
    _two_groom_decisions(world)
    result = cia.day(date(2026, 9, 13))
    assert kinds(result) == {"console-groom": 2}
    assert sorted(a["card"] for a in result["acts"]) == [vec.CARD, "DRE-3701"]


# --------------------------------------------------------------------------- #
# 9. groom receipts are checked against the batch the marker names             #
# --------------------------------------------------------------------------- #

class RecordingVerifier(console_receipt.Verifier):
    """A `Verifier` that records every `check`, and either runs the real one
    or answers None."""

    def __init__(self, *, real: bool):
        super().__init__(key_loader=vector_key)
        self.real = real
        self.checks: list[dict] = []
        self.answers: list[dict] = []

    def check(self, body, *, card, proposal, created_at):
        self.checks.append({"card": card, "proposal": proposal, "created_at": created_at})
        return super().check(body, card=card, proposal=proposal,
                             created_at=created_at) if self.real else None

    def check_answer(self, body, *, card, created_at):
        self.answers.append({"card": card, "created_at": created_at})
        return super().check_answer(body, card=card, created_at=created_at)


@needs_openssl
def test_the_vectors_signed_groom_decision_counts_one_act_checked_against_its_batch(world):
    recorder = RecordingVerifier(real=True)
    cia._state["verifier"] = recorder
    world.comments.append(comment(vec.CARD, "2026-09-13T15:15:30.000Z", vec.COMMENT, VIEWER_ID))
    result = cia.day(date(2026, 9, 13))
    assert kinds(result) == {"console-groom": 1}
    assert result["acts"] == [{"card": vec.CARD, "initiative": None, "kind": "console-groom",
                               "at": "2026-09-13 08:15 PT"}]
    assert [c["proposal"] for c in recorder.checks] == [vec.PROPOSAL]
    assert recorder.checks[0]["card"] == vec.CARD
    assert recorder.checks[0]["created_at"] == "2026-09-13T15:15:30.000Z"


def test_the_same_decision_with_its_marker_naming_another_batch_counts_no_act(world):
    recorder = RecordingVerifier(real=False)
    cia._state["verifier"] = recorder
    other = vec.COMMENT.replace(vec.MARKER, "🧺 groom-declined: 999999999999 — not this batch")
    assert other != vec.COMMENT
    world.comments.append(comment(vec.CARD, "2026-09-13T15:15:30.000Z", other, VIEWER_ID))
    assert cia.day(date(2026, 9, 13))["total"] == 0
    assert recorder.checks == []


def test_a_repo_hold_with_no_batch_is_checked_with_proposal_dash(world):
    recorder = RecordingVerifier(real=False)
    cia._state["verifier"] = recorder
    trailer = console_receipt.trailer(card="DRE-700", proposal="-", user=vec.USER, at=vec.AT,
                                      kid=vec.KID, sig=vec.SIG)
    body = ("🧺 groom-hold-repo: atlas\n\nDecided in the console by Test Owner at "
            f"2026-09-13 08:15 PT.\n{trailer}")
    world.comments.append(comment("DRE-700", "2026-09-13T15:15:30.000Z", body, VIEWER_ID))
    result = cia.day(date(2026, 9, 13))
    assert kinds(result) == {"console-groom": 1}
    assert recorder.checks == [{"card": "DRE-700", "proposal": "-",
                                "created_at": "2026-09-13T15:15:30.000Z"}]


def test_a_groom_trailer_that_does_not_parse_or_a_comment_with_no_marker_is_no_act(world):
    recorder = RecordingVerifier(real=False)
    cia._state["verifier"] = recorder
    broken = vec.COMMENT.replace(f"sig={vec.SIG}", "sig=short")
    no_marker = vec.COMMENT.replace(vec.MARKER, "Some note about the batch")
    world.comments += [
        comment(vec.CARD, "2026-09-13T15:15:30.000Z", broken, VIEWER_ID),
        comment(vec.CARD, "2026-09-13T15:15:31.000Z", no_marker, VIEWER_ID),
    ]
    assert cia.day(date(2026, 9, 13))["total"] == 0
    assert recorder.checks == []


def _calls(tree: ast.AST) -> set[str]:
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
                names.add(f"{func.value.id}.{func.attr}")
            elif isinstance(func, ast.Name):
                names.add(func.id)
    return names


def test_the_module_never_calls_the_drains_printing_vouch():
    tree = ast.parse(MODULE.read_text(encoding="utf-8"))
    calls = _calls(tree)
    assert "groomer.vouch" not in calls
    assert "groomer.decision_records" not in calls
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "groomer":
            assert not {a.name for a in node.names} & {"vouch", "decision_records"}


# --------------------------------------------------------------------------- #
# 10. mandate presses                                                          #
# --------------------------------------------------------------------------- #

def test_mandate_records_inside_the_day_count_one_act_each_named_by_initiative(world):
    day = STANDARD_DAY
    world.mandates = [
        mandate_entry("init-a", "Initiative Alpha", at_pt(day, 9)),
        mandate_entry("init-b", "Initiative Beta", at_pt(day, 18), status="revoked"),
        mandate_entry("init-a", "Initiative Alpha", midnight(day) - timedelta(minutes=1)),
        mandate_entry("init-a", "Initiative Alpha", midnight(day + timedelta(days=1))),
        mandate_entry("init-c", "Initiative Gamma", at_pt(day, 20),
                      carried_from="comment-in-linear-123", by=None),
    ]
    result = cia.day(day)
    assert kinds(result) == {"console-mandate": 3}
    assert sorted((a["initiative"], a["at"]) for a in result["acts"]) == [
        ("Initiative Alpha", f"{day} 09:00 PT"),
        ("Initiative Beta", f"{day} 18:00 PT"),
        ("Initiative Gamma", f"{day} 20:00 PT")]
    assert all(a["card"] is None for a in result["acts"])


@pytest.mark.parametrize("stamp", [None, "not a time"], ids=["none", "not-a-time"])
def test_a_mandate_record_with_no_readable_time_raises_unread_naming_its_initiative(
        world, stamp):
    world.mandates = [mandate_entry("init-a", "Initiative Alpha", stamp)]
    with pytest.raises(cia.Unread) as raised:
        cia.day(STANDARD_DAY)
    assert "Initiative Alpha" in str(raised.value)


# --------------------------------------------------------------------------- #
# 11. a failed /mandates read, and one read per process                        #
# --------------------------------------------------------------------------- #

def test_a_mandates_read_the_door_refuses_makes_the_day_unread(world):
    world.mandates = bureau_read.ReadUnknown("unavailable", "the door answered HTTP 503")
    with pytest.raises(cia.Unread) as raised:
        cia.day(STANDARD_DAY)
    assert "the door answered HTTP 503" in str(raised.value)


def test_the_two_door_reads_are_each_asked_once_over_two_days(world):
    world.mandates = [mandate_entry("init-a", "Initiative Alpha", at_pt(STANDARD_DAY, 9))]
    first = cia.day(STANDARD_DAY)
    second = cia.day(STANDARD_DAY + timedelta(days=1))
    assert first["by_kind"]["console-mandate"] == 1
    assert second["by_kind"]["console-mandate"] == 0
    assert (world.mandate_reads, world.order_reads) == (1, 1)


def test_mandate_read_is_called_with_no_argument(world, monkeypatch):
    import mandate
    seen = []
    real = mandate.read

    def spy(*args, **kwargs):
        seen.append((args, kwargs))
        return real(*args, **kwargs)
    monkeypatch.setattr(mandate, "read", spy)
    cia.day(STANDARD_DAY)
    assert seen == [((), {})]


# --------------------------------------------------------------------------- #
# 12. the planner line's order                                                 #
# --------------------------------------------------------------------------- #

def test_an_order_set_inside_the_day_counts_one_act(world):
    world.order = bureau_read.PlanningOrder(order=["DRE-1"], set_by=ORDER_BY,
                                            set_at=linear_stamp(at_pt(STANDARD_DAY, 9, 30)))
    result = cia.day(STANDARD_DAY)
    assert result["acts"] == [{"card": None, "initiative": None, "kind": "console-order",
                               "at": f"{STANDARD_DAY} 09:30 PT"}]
    assert cia.act_name(result["acts"][0]) == "the planner line's order"


@pytest.mark.parametrize("set_at", ["2026-12-09T08:00:00Z", "2026-12-11T08:00:00Z"],
                         ids=["the-day-before", "the-day-after"])
def test_an_order_set_outside_the_day_is_no_act(world, set_at):
    world.order = bureau_read.PlanningOrder(order=["DRE-1"], set_at=set_at, set_by=ORDER_BY)
    assert cia.day(STANDARD_DAY)["total"] == 0


def test_an_order_naming_cards_with_no_set_at_makes_the_day_unread(world):
    world.order = bureau_read.PlanningOrder(order=["DRE-1"], set_at=None, set_by=ORDER_BY)
    with pytest.raises(cia.Unread) as raised:
        cia.day(STANDARD_DAY)
    assert "no set time" in str(raised.value)


@pytest.mark.parametrize("on", [STANDARD_DAY, STANDARD_DAY + timedelta(days=1)],
                         ids=["the-day", "the-next-day"])
def test_no_order_set_and_no_set_at_is_no_act_on_any_day(world, on):
    world.order = bureau_read.PlanningOrder(order=[], set_at=None, set_by=None)
    result = cia.day(on)
    assert result["total"] == 0
    assert result["by_kind"]["console-order"] == 0


def test_an_order_whose_set_at_is_not_a_time_makes_the_day_unread(world):
    world.order = bureau_read.PlanningOrder(order=["DRE-1"], set_at="yesterday-ish")
    with pytest.raises(cia.Unread):
        cia.day(STANDARD_DAY)


def test_a_ceo_ids_config_that_does_not_say_a_list_makes_the_day_unread(world, monkeypatch):
    def refuse(*a, **k):
        raise ValueError("config/green-light-reply.json: `ceo_linear_user_ids` must be a list "
                         f"of Linear user ids ({CEO_ID})")
    monkeypatch.setattr(green_light_reply, "ceo_user_ids", refuse)
    with pytest.raises(cia.Unread) as raised:
        cia.day(STANDARD_DAY)
    assert "declared Linear ids" in str(raised.value)
    assert CEO_ID not in str(raised.value)


def test_the_cli_prints_a_day_whose_ceo_ids_config_is_unreadable_as_not_read(
        world, monkeypatch, capsys):
    def refuse(*a, **k):
        raise ValueError("not a list")
    monkeypatch.setattr(green_light_reply, "ceo_user_ids", refuse)
    assert cia.main(["day", STANDARD_DAY.isoformat()]) == 1
    assert f"{STANDARD_DAY.isoformat()}: not read — " in capsys.readouterr().err


def test_a_planning_order_read_the_door_refuses_makes_the_day_unread(world):
    world.order = bureau_read.ReadUnknown("not-found", "HTTP 404")
    with pytest.raises(cia.Unread) as raised:
        cia.day(STANDARD_DAY)
    assert "HTTP 404" in str(raised.value)


# --------------------------------------------------------------------------- #
# 13. what is not read                                                         #
# --------------------------------------------------------------------------- #

NOT_READ_PHRASES = (
    "GitHub",
    "console presses that leave no comment and no record the read door serves",
    "console records replaced before the day was read",
    "acts of the operator-tools user bureau-tools, including those made at the CEO's "
    "request in chat",
    "acts of his Linear account outside cards: initiative, project and document edits, "
    "initiative and project updates and their comments, reactions, edits to an existing "
    "comment, and changes to cards later archived or deleted",
)


def test_not_read_names_the_six_things_on_every_result(world):
    result = cia.day(STANDARD_DAY)
    for phrase in NOT_READ_PHRASES:
        assert phrase in result["not_read"], phrase
    assert "Linear teams other than DRE" in result["not_read"]
    assert result["not_read"].endswith(".")
    assert "\n" not in result["not_read"]


def test_not_read_names_every_team_read(world, monkeypatch):
    monkeypatch.setattr(linear_teams, "team_keys", lambda *a, **k: ["DRE", "ABC"])
    text = cia.day(STANDARD_DAY)["not_read"]
    assert "Linear teams other than DRE and ABC" in text
    assert [v["teams"] for _, v, _ in world.sent] == [["DRE", "ABC"]] * 3


# --------------------------------------------------------------------------- #
# 14. a console answer, through console_receipt alone                          #
# --------------------------------------------------------------------------- #

@needs_openssl
def test_the_vectors_signed_answer_counts_once_and_a_changed_word_counts_none(world):
    recorder = RecordingVerifier(real=True)
    cia._state["verifier"] = recorder
    world.comments += [
        comment(vec.ANSWER_CARD, "2026-09-13T16:52:09.000Z", vec.ANSWER_COMMENT, VIEWER_ID),
        comment(vec.ANSWER_CARD, "2026-09-13T16:53:00.000Z", vec.ANSWER_COMMENT, VIEWER_ID),
        comment(vec.ANSWER_CARD, "2026-09-13T16:54:00.000Z",
                vec.ANSWER_COMMENT.replace("one more month", "one more week"), VIEWER_ID),
    ]
    result = cia.day(date(2026, 9, 13))
    assert kinds(result) == {"console-answer": 1}
    assert result["acts"] == [{"card": vec.ANSWER_CARD, "initiative": None,
                               "kind": "console-answer", "at": "2026-09-13 09:52 PT"}]
    assert [a["card"] for a in recorder.answers] == [vec.ANSWER_CARD] * 3


@needs_openssl
def test_a_declared_ids_comment_carrying_a_verified_answer_counts_once_as_the_console_act(
        world):
    world.comments.append(comment(vec.ANSWER_CARD, "2026-09-13T16:52:09.000Z",
                                  vec.ANSWER_COMMENT, CEO_ID))
    assert kinds(cia.day(date(2026, 9, 13))) == {"console-answer": 1}


def test_the_module_does_not_import_spoken_thread():
    tree = ast.parse(MODULE.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert "spoken_thread" not in {a.name.split(".")[0] for a in node.names}
        if isinstance(node, ast.ImportFrom):
            assert (node.module or "").split(".")[0] != "spoken_thread"
    calls = _calls(tree)
    assert not {c for c in calls if c.startswith("spoken_thread.")}


def test_the_verifier_is_made_once_per_process_and_fetches_no_key_until_asked(monkeypatch):
    cia._reset()
    made = []

    class Counting(console_receipt.Verifier):
        def __init__(self):
            made.append(self)
            super().__init__(key_loader=lambda: pytest.fail("a key was fetched"))
    monkeypatch.setattr(console_receipt, "Verifier", Counting)
    try:
        assert cia._verifier() is cia._verifier()
        assert len(made) == 1
    finally:
        cia._reset()


# --------------------------------------------------------------------------- #
# 15. nothing identifying is printed or returned                               #
# --------------------------------------------------------------------------- #

@needs_openssl
def test_nothing_identifying_is_printed_or_returned(world, capfd):
    day = date(2026, 9, 13)
    world.comments += [
        comment(vec.ANSWER_CARD, "2026-09-13T16:52:09.000Z", vec.ANSWER_COMMENT, VIEWER_ID),
        comment(vec.CARD, "2026-09-13T15:15:30.000Z", vec.COMMENT, VIEWER_ID),
        comment("DRE-800", at_pt(day, 10), f"Planted text by {CEO_NAME} ({CEO_EMAIL})", CEO_ID),
        comment("DRE-801", at_pt(day, 11), APPROVE, VIEWER_ID),
        comment("DRE-802", at_pt(day, 12), f"{OTHER_NAME} wrote this", OTHER_ID),
    ]
    world.created.append(created("DRE-803", at_pt(day, 13), CEO_ID))
    world.issues.append(issue("DRE-804", [entry(at_pt(day, 14), CEO_ID),
                                          entry(at_pt(day, 14, 5), OTHER_ID)],
                              updated=at_pt(day, 14, 5)))
    world.mandates = [mandate_entry("init-a", "Initiative Alpha", at_pt(day, 15))]
    world.order = bureau_read.PlanningOrder(order=["DRE-1"], set_by=ORDER_BY,
                                            set_at=linear_stamp(at_pt(day, 16)))
    capfd.readouterr()
    result = cia.day(day)
    out, err = capfd.readouterr()
    assert result["by_kind"] == {kind: 1 for kind in cia.KINDS}
    returned = json.dumps(result, ensure_ascii=False) + "".join(
        cia.act_name(a) for a in result["acts"])
    for text in (out, err, returned):
        for value in (*PLANTED, vec.ANSWER_USER, vec.USER, "console user"):
            assert value not in text, value


def test_the_module_source_holds_no_literal_linear_user_id():
    source = MODULE.read_text(encoding="utf-8")
    uuid = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)
    assert not uuid.search(source)
    for declared in green_light_reply.ceo_user_ids():
        assert declared not in source


def test_an_unread_reason_names_no_user(world):
    world.anchor[1]["authored_by_pipeline"] = False
    with pytest.raises(cia.Unread) as raised:
        cia.day(STANDARD_DAY)
    for value in PLANTED:
        assert value not in str(raised.value)


# --------------------------------------------------------------------------- #
# 16. read-only                                                                #
# --------------------------------------------------------------------------- #

def test_every_query_the_module_sends_is_a_query(world):
    cia.day(STANDARD_DAY)
    assert len(world.sent) == 3
    for query, _, _ in world.sent:
        board_snapshot.assert_read_only(query)
        assert query.lstrip().startswith("query")


@pytest.mark.parametrize("reader,name", [("read_comments", "COMMENTS_QUERY"),
                                         ("read_created", "CREATED_QUERY"),
                                         ("read_history", "HISTORY_QUERY")])
def test_a_mutation_is_refused_before_it_is_sent(world, monkeypatch, reader, name):
    monkeypatch.setattr(cia, name, "mutation { issueArchive(id: \"x\") { success } }")
    with pytest.raises(board_snapshot.SnapshotError):
        getattr(cia, reader)(STANDARD_DAY)
    assert world.sent == []


# --------------------------------------------------------------------------- #
# 17. the read ledger                                                          #
# --------------------------------------------------------------------------- #

def test_the_read_check_finds_the_three_sites_in_the_module_and_none_other():
    sites = clr.scan(ROOT)
    mine = {caller for caller in sites if caller.startswith("ceo_identity_acts.")}
    assert mine == {"ceo_identity_acts.read_comments", "ceo_identity_acts.read_created",
                    "ceo_identity_acts.read_history"}


def test_the_read_check_lists_the_three_sites_as_kept_not_pending():
    done = subprocess.run([sys.executable, str(ROOT / "scripts" / "check_linear_reads.py"),
                           "--root", str(ROOT)], capture_output=True, text=True, cwd=ROOT)
    out = done.stdout + done.stderr
    assert done.returncode == 0, out
    for name in ("read_comments", "read_created", "read_history"):
        assert f"linear-reads-check: pending ceo_identity_acts.{name}" not in out
    rows = {row["caller"]: row for row in json.loads(
        (ROOT / "config" / "linear-direct-reads.json").read_text(encoding="utf-8"))["reads"]}
    for name in ("read_comments", "read_created", "read_history"):
        assert rows[f"ceo_identity_acts.{name}"]["class"] == "kept"
