"""`linear_ops.reopen_canceled`: the one write that moves a card out of `Canceled` (DRE-10087).

Every path through `linear_ops.cmd_state` refuses to move a finished card —
state type `completed` or `canceled` — to an open lane (DRE-1877), and its
read-back would put a canceled card straight back. That guard stays. The
Delegated Acts run's restore (epic DRE-9959) undoes a cancellation the
groomer made under a mandate, so it needs a write that can carry it, and
this is that write: it reopens a card only when its own reads, made just
before the write, show

1. a card whose state type is exactly `canceled`, not archived, with no child;
2. a target lane that is not terminal;
3. a newest receipt comment the pipeline's own key wrote inside the window;
4. exactly one lane move since that receipt, the cancellation itself.

Every refusal is asserted by its reason, not only by its refusing: a card
that one guard should refuse is easily caught by another, and a test that
checks only "it refused" then pins nothing about the guard it is named for.

Linear is stubbed ONLY at `linear_ops.gql`, and no function of `linear_ops`
is patched: every read and write below is the module's own, so a test that
passes here passes over the same requests Linear would be sent.

Run: python3 -m pytest tests/test_linear_ops_reopen_canceled.py -v
"""

from __future__ import annotations

import io
import os
import sys
from contextlib import redirect_stdout
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

import bureau_read  # noqa: E402
import linear_ops  # noqa: E402

CARD = "DRE-4242"
OPENER = "🗑 mandate-cancel:"
PIPELINE = "user-pipeline-key"
PERSON = "user-a-person"

STATES = {
    "Intake": ("st-intake", "unstarted"),
    "Planning": ("st-planning", "unstarted"),
    "In Progress": ("st-inprogress", "started"),
    "Done": ("st-done", "completed"),
    "Canceled": ("st-canceled", "canceled"),
}


def _iso(at: datetime) -> str:
    return at.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _node(name: str) -> dict:
    sid, stype = STATES[name]
    return {"id": sid, "name": name, "type": stype}


def _receipt(author: str, at: datetime, body: str | None = None) -> dict:
    text = body if body is not None else (
        f"{OPENER} {CARD} — canceled by the groomer under the mandate of Growth; "
        "restorable until 2027-01-09 PT\n**From:** Intake")
    return {"body": text, "createdAt": _iso(at), "user": {"id": author}}


class _Linear:
    """One card: its lane, its comments and its history, served in Linear's
    order — comments and history NEWEST FIRST. A state write prepends its
    own history entry stamped with the moment it lands."""

    def __init__(self, *, current="Canceled", comments=(), history=(),
                 archived=False, child=False, lands_first=None,
                 history_fails=None, read_back_fails=None):
        self.current = current
        self.comments = list(comments)  # oldest → newest, as a reader names them
        self.history = list(history)    # newest first, as Linear answers
        self.archived = archived
        self.child = child
        #: A lane some other writer moves the card to between the card's
        #: pre-write read and this write: a Done that raced the reopen.
        self.lands_first = lands_first
        #: Raised by the lane-history read, and by the write's read-back.
        self.history_fails = history_fails
        self.read_back_fails = read_back_fails
        self.updates: list[str] = []

    def _name_for(self, state_id: str) -> str:
        for name, (sid, _t) in STATES.items():
            if sid == state_id:
                return name
        raise AssertionError(f"unknown stateId {state_id!r}")

    def _move(self, to: str) -> None:
        self.history.insert(0, {"createdAt": _iso(datetime.now(UTC)),
                                "fromState": _node(self.current), "toState": _node(to)})
        self.current = to

    def gql(self, query, variables=None, **_kw):
        v = variables or {}
        q = " ".join(query.split())
        if "issueUpdate" in q:
            if self.lands_first is not None:
                self._move(self.lands_first)
                self.lands_first = None
            name = self._name_for(v["input"]["stateId"])
            self.updates.append(name)
            if name != self.current:
                self._move(name)
            return {"issueUpdate": {"success": True}}
        if "viewer" in q:
            return {"viewer": {"id": PIPELINE}}
        if "workflowStates" in q:
            return {"workflowStates": {"nodes": [_node(n) for n in STATES]}}
        if "issues(" in q and "history(" in q:
            if self.history_fails is not None:
                raise self.history_fails
            return {"issues": {"nodes": [{
                "identifier": CARD,
                "history": {"pageInfo": {"hasNextPage": False}, "nodes": [
                    {"createdAt": e["createdAt"],
                     "fromState": {"name": e["fromState"]["name"]},
                     "toState": {"name": e["toState"]["name"]}}
                    for e in self.history]},
            }]}}
        if "issues(" in q and "comments(" in q:
            return {"issues": {"nodes": [{
                "id": "card-uuid", "identifier": CARD, "title": "a card",
                "description": "", "state": {"name": self.current},
                "labels": {"nodes": []}, "children": {"nodes": []},
                "comments": {"pageInfo": {"hasNextPage": False, "endCursor": None},
                             "nodes": list(reversed(self.comments))},
            }]}}
        if "issue(id: $id) { history(" in q:
            if self.read_back_fails is not None:
                raise self.read_back_fails
            return {"issue": {"history": {"nodes": self.history[:10]}}}
        if "issue(id: $id) { id identifier title team" in q:
            return {"issue": {
                "id": "card-uuid", "identifier": CARD, "title": "a card",
                "team": {"id": "team-1"}, "state": _node(self.current),
                "labels": {"nodes": []},
                "children": {"nodes": [{"id": "kid"}] if self.child else []},
                "project": None,
                "archivedAt": _iso(datetime.now(UTC)) if self.archived else None,
            }}
        raise AssertionError(f"unexpected gql query: {q}")


@pytest.fixture(autouse=True)
def _linear_only_through_gql(monkeypatch):
    monkeypatch.delenv("BUREAU_READ", raising=False)
    monkeypatch.delenv(linear_ops.CARD_MAX_AGE_ENV, raising=False)
    linear_ops._card_memo.clear()


def _canceled_card(*, receipt_age=timedelta(days=29), author=PIPELINE, **kw) -> _Linear:
    """A card the act canceled `receipt_age` ago: created in Intake long
    before, its receipt posted, then the one move Intake → Canceled.

    `comments`, when given, is a function of the receipt's time returning the
    thread, so a test's own comments and the cancellation move stay in step:
    the cancellation lands two seconds after that time whatever the thread
    holds, and a refusal is then the guard's the test is named for — never
    the history guard's, catching a receipt dated after the only move."""
    now = datetime.now(UTC)
    receipt_at = now - receipt_age
    cancel_at = receipt_at + timedelta(seconds=2)
    history = [
        {"createdAt": _iso(cancel_at), "fromState": _node("Intake"),
         "toState": _node("Canceled")},
        {"createdAt": _iso(receipt_at - timedelta(days=5)),
         "fromState": _node("Planning"), "toState": _node("Intake")},
    ]
    comments = kw.pop("comments", None)
    if comments is not None:
        comments = comments(receipt_at)
    else:
        comments = [{"body": "a person's note", "createdAt": _iso(receipt_at - timedelta(days=6)),
                     "user": {"id": PERSON}},
                    _receipt(author, receipt_at)]
    return _Linear(comments=comments, history=kw.pop("history", history), **kw)


def _reopen(fake: _Linear, state_name="Intake", within_days=30):
    buf = io.StringIO()
    with patch.object(linear_ops, "gql", side_effect=fake.gql), redirect_stdout(buf):
        got = linear_ops.reopen_canceled(CARD, state_name, receipt_opener=OPENER,
                                         within_days=within_days)
    return got, buf.getvalue()


# --------------------------------------------------------------------------
# It reopens the card the act canceled
# --------------------------------------------------------------------------
def test_a_card_the_act_canceled_29_days_ago_goes_back_to_intake():
    fake = _canceled_card()
    got, out = _reopen(fake)
    assert got is True, out
    assert fake.updates == ["Intake"]
    assert fake.current == "Intake"


def test_the_read_back_leaves_a_reopen_whose_entry_came_from_canceled():
    """The reopen's own history entry is `Canceled → Intake`: a terminal
    `fromState`, and exactly the one it was asked to leave. Nothing is put
    back and no second write is sent."""
    fake = _canceled_card()
    _reopen(fake)
    assert fake.history[0]["fromState"]["type"] == "canceled"
    assert fake.updates == ["Intake"], "the read-back put the canceled card back"
    assert fake.current == "Intake"


# --------------------------------------------------------------------------
# It refuses, sending no issueUpdate
# --------------------------------------------------------------------------
def _refused(fake: _Linear, reason: str, **kw) -> str:
    """Refused, with no issueUpdate sent, and for `reason`: the fragment of
    the one refusal the test is about, so a card another guard catches first
    fails the test rather than passing it."""
    got, out = _reopen(fake, **kw)
    assert got is False, out
    assert fake.updates == [], f"an issueUpdate was sent: {fake.updates}"
    assert out.startswith(f"{CARD} not reopened — "), out
    assert reason in out, f"refused, but not for {reason!r}: {out}"
    return out


def test_a_receipt_31_days_old_is_refused():
    _refused(_canceled_card(receipt_age=timedelta(days=31)), "older than 30 days")


def test_a_receipt_another_linear_user_wrote_is_refused():
    _refused(_canceled_card(author=PERSON), "was not written by the pipeline's own key")


def test_the_newest_receipt_decides_and_a_persons_copy_after_ours_is_refused():
    """Ours is the receipt the cancellation followed, so taking the OLDEST
    match would reopen the card: only the newest deciding refuses it."""
    fake = _canceled_card(receipt_age=timedelta(days=10), comments=lambda at: [
        _receipt(PIPELINE, at),
        _receipt(PERSON, at + timedelta(days=1)),
    ])
    _refused(fake, "its newest '🗑 mandate-cancel:' receipt was not written by "
                   "the pipeline's own key")


def test_a_card_with_no_receipt_is_refused():
    fake = _canceled_card(comments=lambda at: [
        {"body": "a person's note", "createdAt": _iso(at), "user": {"id": PIPELINE}},
    ])
    _refused(fake, "no '🗑 mandate-cancel:' receipt on its thread")


def test_a_comment_that_names_the_opener_off_its_first_line_is_no_receipt():
    """The pipeline's key wrote it, inside the window, just before the one
    cancellation: a match anywhere in the body would reopen the card."""
    fake = _canceled_card(receipt_age=timedelta(days=3), comments=lambda at: [
        _receipt(PIPELINE, at, body=f"a quote:\n{OPENER} {CARD}"),
    ])
    _refused(fake, "no '🗑 mandate-cancel:' receipt on its thread")


def test_a_receipt_with_no_readable_time_is_refused():
    fake = _canceled_card()
    fake.comments[-1]["createdAt"] = "not a time"
    _refused(fake, "receipt carries no readable time")


def test_a_completed_card_is_never_reopened():
    """Its one move since the receipt went into Done, so the history agrees
    with its lane: only the state's type refuses it."""
    fake = _canceled_card(current="Done")
    fake.history[0]["toState"] = _node("Done")
    out = _refused(fake, "not a canceled card")
    assert "'Done'" in out


def test_an_archived_card_is_refused():
    _refused(_canceled_card(archived=True), "it is archived")


def test_a_card_with_a_child_is_refused():
    _refused(_canceled_card(child=True), "it has a child")


def test_a_card_reopened_and_canceled_again_since_the_receipt_is_refused():
    """A person moved it out of `Canceled` and back after the act canceled it:
    the cancellation it would undo is no longer the act's."""
    fake = _canceled_card()
    now = datetime.now(UTC)
    fake.history[:0] = [
        {"createdAt": _iso(now - timedelta(days=2)), "fromState": _node("Planning"),
         "toState": _node("Canceled")},
        {"createdAt": _iso(now - timedelta(days=3)), "fromState": _node("Canceled"),
         "toState": _node("Planning")},
    ]
    _refused(fake, "3 lane move(s) since its receipt")


def test_a_last_move_since_the_receipt_into_another_lane_is_refused():
    fake = _canceled_card()
    fake.history[0]["toState"] = _node("Planning")
    _refused(fake, "1 lane move(s) since its receipt, not the one cancellation")


@pytest.mark.parametrize("terminal", ["Done", "Canceled"])
def test_a_terminal_target_is_refused(terminal):
    _refused(_canceled_card(), "is a terminal lane", state_name=terminal)


def test_a_target_that_is_not_a_lane_of_its_team_is_refused():
    _refused(_canceled_card(), "'Nowhere' is not a lane of its team", state_name="Nowhere")


@pytest.mark.parametrize("unread", [
    bureau_read.ReadUnknown(bureau_read.LINEAR_HOLD, linear_held=True),
    linear_ops.LinearError("Linear returned no card"),
], ids=["read-unknown", "linear-error"])
def test_an_unread_lane_history_refuses(unread):
    """Fail closed: a history nobody could read never reopens a card."""
    _refused(_canceled_card(history_fails=unread), "its lane history could not be read")


# --------------------------------------------------------------------------
# A Done that raced the reopen is put back
# --------------------------------------------------------------------------
def test_a_done_that_landed_between_the_read_and_the_write_is_put_back():
    fake = _canceled_card(lands_first="Done")
    got, out = _reopen(fake)
    assert got is False, out
    assert fake.updates == ["Intake", "Done"], fake.updates
    assert fake.current == "Done"
    assert "Done" in out


def test_an_unread_read_back_leaves_the_reopen_and_says_so():
    """The write has landed by the read-back, as in `guarded_state_write`:
    an unreadable read-back is a loud warning, never an exception that hides
    a restore that happened from the caller."""
    fake = _canceled_card(read_back_fails=linear_ops.LinearError("history unreadable"))
    got, out = _reopen(fake)
    assert got is True, out
    assert fake.updates == ["Intake"]
    assert fake.current == "Intake"
    assert "WARNING" in out and "verification read failed" in out, out


# --------------------------------------------------------------------------
# cmd_state's guard is unchanged
# --------------------------------------------------------------------------
def test_cmd_state_still_refuses_the_canceled_card():
    fake = _canceled_card()
    buf = io.StringIO()
    with patch.object(linear_ops, "gql", side_effect=fake.gql), redirect_stdout(buf):
        got = linear_ops.cmd_state(CARD, "Intake")
    assert got is False
    assert fake.updates == []
    assert "terminal" in buf.getvalue()
