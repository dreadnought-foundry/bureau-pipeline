"""RED-first: the hygiene agent's hold-end lane (DRE-9294).

`scripts/hygiene_hold_end.py` ends a hold whose wait is over, once, with a
receipt naming what ended it. Two holds:

* a `hyg-blocker-owner` notice for the card's current stay in `Intake` or
  `Hand-work` whose every held-up card — read with
  `hygiene_blockers.read_cards`, never off the board — is closed;
* a `PROOF:` card's pipeline-authored `🚨 hand-work-overdue:` alarm in
  `Hand-work` followed by a pipeline-authored `🔬 proof-run:` receipt.

Each ends with one `hyg-hold-ended` comment carrying a `wait ended:` line,
and nothing else is written. A hold the lane cannot decide — a held-up card
the read did not answer, or a viewer that cannot be read — posts nothing and
is one `hygiene.Left` row, read again on every pass.

Every board card here is in the `board_snapshot.CARD_QUERY` shape, and every
answer the fake `ctx.linear` gives is in `hygiene_blockers.CARDS_QUERY`'s.

Run: cd bureau-pipeline && python3 -m pytest tests/test_hygiene_hold_end.py -v
"""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")

import hold_waits  # noqa: E402
import hygiene  # noqa: E402
import hygiene_blockers  # noqa: E402
import linear_ops  # noqa: E402
import pipeline_act  # noqa: E402

MODULE_PATH = ROOT / "scripts" / "hygiene_hold_end.py"

#: 20:00 UTC on 2026-11-12 is 12:00 in Pacific Standard Time.
NOW = datetime(2026, 11, 12, 20, 0, tzinfo=UTC)
HOME = "dreadnought-foundry"

ACT = "hygiene-hold-end"
TAG = "hyg-hold-ended"
BLOCKER_ACT = "hygiene-blocker-owner-notice"
END_LINE = "wait ended:"
NOTICE_WORDS = "the blocker notice"
ALARM_WORDS = "the Hand-work age alarm"

#: The pipeline's own Linear user — who the reading key is, `viewer { id }`.
VIEWER = "user-fleet"
PERSON = "user-dana"


def load_lane():
    if not MODULE_PATH.exists():
        return None
    spec = importlib.util.spec_from_file_location("hygiene_hold_end", MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


lane = load_lane()


def iso(when: datetime) -> str:
    return when.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def ago(hours: float) -> datetime:
    return NOW - timedelta(hours=hours)


# --------------------------------------------------------------------------- #
# builders                                                                     #
# --------------------------------------------------------------------------- #


def comment(body: str, at: datetime, user: str | None = VIEWER) -> dict:
    return {"body": body, "createdAt": iso(at), "user": {"id": user} if user else None}


def board_card(ident, lane_name, *, entered, comments=(), title=None, slug=None,
               partial=False):
    """One card in the `board_snapshot.CARD_QUERY` shape. `comments` are given
    oldest first and stored newest first, the way Linear answers the window."""
    return {
        "id": f"uuid-{ident}",
        "identifier": ident,
        "title": title or f"synthetic {ident}",
        "description": "synthetic",
        "createdAt": iso(entered - timedelta(days=10)),
        "updatedAt": iso(NOW),
        "state": {"name": lane_name},
        "labels": {"nodes": [{"name": f"repo:{slug}"}] if slug else []},
        "parent": None,
        "children": {"nodes": []},
        "comments": {"pageInfo": {"hasNextPage": partial, "endCursor": None},
                     "nodes": list(reversed(list(comments)))},
        "relations": {"pageInfo": {"hasNextPage": False}, "nodes": []},
        "inverseRelations": {"pageInfo": {"hasNextPage": False}, "nodes": []},
        "history": {"nodes": [
            {"createdAt": iso(entered - timedelta(days=3)), "toState": {"name": "Planning"}},
            {"createdAt": iso(entered), "toState": {"name": lane_name}},
        ]},
    }


def notice_body(ident: str, lane_name: str, since: datetime, held, at: datetime) -> str:
    """A blocker notice exactly as `hygiene_blockers` composes one."""
    cause = f"{ident} in {lane_name} since {hygiene_blockers._day(since)}"
    proof = [f"entered {lane_name} {hygiene_blockers._iso(since)}",
             *(f"relation {h} blocked by {ident}" for h in held)]
    return hygiene.receipt(BLOCKER_ACT, cause, proof, at,
                           [f"{ident} has waited in {lane_name} and holds up open cards:"])


def alarm_body(ident: str, at_hours: int = 72) -> str:
    return pipeline_act.receipt("hand-work-overdue", (
        f"🚨 hand-work-overdue: {ident} has waited in Hand-work {at_hours} hours, "
        "past its 48 hours — the operator's to look at.\n"
        "Kind: a PROOF: card whose proof run is not in flight — none — no proof-run receipt."
    ))


PROOF_LINE = ("🔬 proof-run: dispatched a proof run at 09:14 PT — the proof is overdue "
              "(overdue 1 of 3)")


def proof_run_body(line: str = PROOF_LINE) -> str:
    return pipeline_act.receipt("proof-run-dispatched", line)


def node(ident, state):
    """One card as `hygiene_blockers.CARDS_QUERY` answers it."""
    return {"identifier": ident, "title": f"synthetic {ident}", "createdAt": iso(ago(900)),
            "state": {"name": state}, "history": {"nodes": []},
            "assignee": None, "creator": None,
            "relations": {"pageInfo": {"hasNextPage": False}, "nodes": []}}


class FakeLinear:
    """`linear_ops.gql`, answering `CARDS_QUERY` from a map of nodes and
    `VIEWER_QUERY` with `viewer`. Records each read."""

    def __init__(self, nodes=(), *, viewer=VIEWER, raises=None, viewer_raises=None):
        self.nodes = {n["identifier"]: n for n in nodes}
        self.viewer = viewer
        self.raises = raises
        self.viewer_raises = viewer_raises
        self.asked: list = []
        self.viewer_reads = 0

    def __call__(self, query, variables=None):
        if query == hygiene_blockers.VIEWER_QUERY:
            self.viewer_reads += 1
            if self.viewer_raises is not None:
                raise self.viewer_raises
            return {"viewer": {"id": self.viewer} if self.viewer else None}
        assert query == hygiene_blockers.CARDS_QUERY, query
        numbers = list((variables or {}).get("numbers") or [])
        self.asked.append(sorted(f"DRE-{int(n)}" for n in numbers))
        if self.raises is not None:
            raise self.raises
        found = [self.nodes[f"DRE-{int(n)}"] for n in numbers if f"DRE-{int(n)}" in self.nodes]
        return {"issues": {"nodes": json.loads(json.dumps(found)),
                           "pageInfo": {"hasNextPage": False, "endCursor": None}}}


def context(fake, now=NOW):
    return hygiene.make_context(HOME, gh=lambda argv: "[]",
                                linear=hygiene.read_only_linear(fake),
                                now=now, summary_card="DRE-900")


def board_of(cards) -> hygiene.Board:
    lanes: dict = {}
    for c in cards:
        lanes.setdefault(c["state"]["name"], []).append(c)
    return hygiene.Board(lanes=lanes, prs={})


def plan(cards, nodes=(), *, now=NOW, fake=None, **kw):
    assert lane is not None, f"{MODULE_PATH.name} does not exist yet"
    fake = fake or FakeLinear(nodes, **kw)
    return lane.plan(board_of(cards), context(fake, now)), fake


def actions(items):
    return [i for i in items if isinstance(i, hygiene.Action)]


def lefts(items):
    return [i for i in items if isinstance(i, hygiene.Left)]


def the_end(items, ident):
    found = actions(items)
    assert len(found) == 1, found
    action = found[0]
    assert action.act == ACT and action.target == ident
    assert [w.kind for w in action.writes] == ["linear_comment"]
    assert action.writes[0].card == ident
    return action, action.writes[0].body


def end_lines(body):
    return [ln for ln in body.splitlines() if ln.startswith(END_LINE)]


# --------------------------------------------------------------------------- #
# the blocker notice                                                           #
# --------------------------------------------------------------------------- #

HELD = ("DRE-7100", "DRE-7099", "DRE-7098")
CLOSED = [node("DRE-7100", "Done"), node("DRE-7099", "Canceled"),
          node("DRE-7098", "Canceled")]


def blocker_case(lane_name="Intake", *, notice_at=None, entered=None, extra=(), user=VIEWER):
    entered = entered or ago(24 * 13)
    notice_at = notice_at or ago(258.5)
    card = board_card("DRE-7096", lane_name, entered=entered, comments=[
        comment(notice_body("DRE-7096", lane_name, entered, HELD, notice_at), notice_at, user),
        *extra,
    ])
    return card, entered, notice_at


class TestTheBlockerNotice:
    def test_every_held_up_card_closed_ends_the_notice_with_one_receipt(self):
        card, _, _ = blocker_case()
        items, fake = plan([card], CLOSED)
        action, body = the_end(items, "DRE-7096")
        head = hygiene.read_receipt(body)
        assert head["tag"] == TAG
        evidence = body.splitlines()[1]
        for ident, state in (("DRE-7100", "Done"), ("DRE-7099", "Canceled"),
                             ("DRE-7098", "Canceled")):
            assert f"{ident} {state}" in evidence
            assert f"{ident} {state}" in action.evidence
        [line] = end_lines(body)
        assert line.startswith(f"{END_LINE} {NOTICE_WORDS} — ")
        assert lefts(items) == []
        # The held-up cards were read through the lane's own read.
        assert fake.asked == [sorted(HELD)]

    def test_the_cause_names_the_card_the_hold_and_the_notices_date(self):
        card, _, notice_at = blocker_case()
        items, _ = plan([card], CLOSED)
        action, _ = the_end(items, "DRE-7096")
        assert "DRE-7096" in action.cause
        assert NOTICE_WORDS in action.cause
        assert hygiene_blockers._day(notice_at) in action.cause

    def test_the_receipt_passes_the_core_guard_and_reads_back_whole(self):
        card, _, _ = blocker_case()
        items, fake = plan([card], CLOSED)
        action, body = the_end(items, "DRE-7096")
        hygiene.guard(action.writes[0], context(fake))
        assert pipeline_act.read_trailer(body)["act"] == ACT

    def test_the_end_line_names_the_hold_by_its_words_never_its_tag(self):
        card, _, _ = blocker_case()
        items, _ = plan([card], CLOSED)
        _, body = the_end(items, "DRE-7096")
        [line] = end_lines(body)
        for tag in hold_waits.TAGS:
            assert tag not in line

    def test_a_second_pass_over_the_same_board_plans_nothing(self):
        card, _, _ = blocker_case()
        items, _ = plan([card], CLOSED)
        _, body = the_end(items, "DRE-7096")
        # The first pass's receipt is on the card when the next pass reads it.
        card["comments"]["nodes"].insert(0, comment(body, NOW))
        again, fake = plan([card], CLOSED, now=NOW + timedelta(hours=1))
        assert again == []
        assert fake.asked == []

    def test_the_ended_hold_is_no_longer_listed_by_hold_waits(self):
        card, _, _ = blocker_case()
        items, _ = plan([card], CLOSED)
        _, body = the_end(items, "DRE-7096")
        doc = {"taken_at": iso(NOW), "lanes": {"Intake": [card]}}
        before = hold_waits.read(doc, context(FakeLinear(CLOSED)), viewer=lambda: VIEWER)
        assert [h.card for h in before.holds] == ["DRE-7096"]
        card["comments"]["nodes"].insert(0, comment(body, NOW))
        after = hold_waits.read(doc, context(FakeLinear(CLOSED)), viewer=lambda: VIEWER)
        assert after.holds == []

    def test_a_hand_work_blocker_is_ended_the_same_way(self):
        card, _, _ = blocker_case(hygiene.HAND_WORK)
        items, _ = plan([card], CLOSED)
        the_end(items, "DRE-7096")

    def test_one_held_up_card_still_open_plans_nothing(self):
        card, _, _ = blocker_case()
        nodes = [node("DRE-7100", "Done"), node("DRE-7099", "In Progress"),
                 node("DRE-7098", "Canceled")]
        items, _ = plan([card], nodes)
        assert items == []

    def test_a_notice_for_an_earlier_stay_is_not_read(self):
        # The notice was posted on a stay that ended; the card came back since.
        card, _, _ = blocker_case(entered=ago(24 * 2), notice_at=ago(24 * 5))
        items, fake = plan([card], CLOSED)
        assert items == []
        assert fake.asked == []

    def test_a_notice_naming_another_lane_is_not_read(self):
        # Posted while the card waited in Intake; it is in Hand-work now.
        entered = ago(24 * 13)
        card = board_card("DRE-7096", hygiene.HAND_WORK, entered=entered, comments=[
            comment(notice_body("DRE-7096", "Intake", entered, HELD, ago(10)), ago(10))])
        items, fake = plan([card], CLOSED)
        assert items == []
        assert fake.asked == []

    def test_a_notice_already_followed_by_a_wait_ended_line_is_not_read(self):
        ended = comment(f"{END_LINE} {NOTICE_WORDS} — every card it held up is closed",
                        ago(5))
        card, _, _ = blocker_case(extra=[ended])
        items, fake = plan([card], CLOSED)
        assert items == []
        assert fake.asked == []

    def test_a_wait_ended_line_older_than_the_notice_ends_nothing(self):
        entered = ago(24 * 13)
        old = comment(f"{END_LINE} {NOTICE_WORDS} — an earlier notice", ago(300))
        card = board_card("DRE-7096", "Intake", entered=entered, comments=[
            old, comment(notice_body("DRE-7096", "Intake", entered, HELD, ago(258.5)),
                         ago(258.5))])
        items, _ = plan([card], CLOSED)
        the_end(items, "DRE-7096")

    def test_a_wait_ended_line_a_person_wrote_ends_nothing(self):
        ended = comment(f"{END_LINE} {NOTICE_WORDS} — I say so", ago(5), PERSON)
        card, _, _ = blocker_case(extra=[ended])
        items, _ = plan([card], CLOSED)
        the_end(items, "DRE-7096")

    def test_a_wait_ended_line_naming_another_hold_ends_nothing_here(self):
        ended = comment(f"{END_LINE} {ALARM_WORDS} — the proof run started", ago(5))
        card, _, _ = blocker_case(extra=[ended])
        items, _ = plan([card], CLOSED)
        the_end(items, "DRE-7096")

    def test_a_notice_a_person_wrote_is_not_read(self):
        card, _, _ = blocker_case(user=PERSON)
        items, fake = plan([card], CLOSED)
        assert items == []
        assert fake.asked == []

    def test_the_newest_notice_of_the_stay_is_the_hold(self):
        entered = ago(24 * 13)
        older = notice_body("DRE-7096", "Intake", entered, ("DRE-7100",), ago(200))
        newer = notice_body("DRE-7096", "Intake", entered, HELD, ago(100))
        card = board_card("DRE-7096", "Intake", entered=entered, comments=[
            comment(older, ago(200)), comment(newer, ago(100))])
        nodes = [node("DRE-7100", "Done"), node("DRE-7099", "In Progress"),
                 node("DRE-7098", "Canceled")]
        items, _ = plan([card], nodes)
        assert items == []  # the newest names DRE-7099, still open

    def test_a_newer_unreadable_notice_of_the_stay_ends_nothing(self):
        # `hold_waits` takes the newest notice of the stay, readable or not,
        # and an end line ends every notice older than it — so a readable
        # notice is not judged while a newer one the lane cannot read stands.
        entered = ago(24 * 13)
        readable = notice_body("DRE-7096", "Intake", entered, HELD, ago(200))
        unreadable = notice_body("DRE-7096", "Intake", entered, (), ago(100))
        card = board_card("DRE-7096", "Intake", entered=entered, comments=[
            comment(readable, ago(200)), comment(unreadable, ago(100))])
        assert hold_waits.receipt_of(card["comments"]["nodes"][0], card).group \
            == hold_waits.UNREADABLE
        items, fake = plan([card], CLOSED)
        assert items == []
        assert fake.asked == []

    def test_a_card_in_another_lane_is_not_this_lanes(self):
        card, _, _ = blocker_case("Queued")
        items, fake = plan([card], CLOSED)
        assert items == []
        assert fake.asked == []

    def test_a_card_another_leg_keeps_is_not_read(self):
        card, _, _ = blocker_case()
        card["labels"]["nodes"] = [{"name": "repo:atlas"}]  # EveryBite's leg
        items, fake = plan([card], CLOSED)
        assert items == []
        assert fake.asked == []


# --------------------------------------------------------------------------- #
# the PROOF card's Hand-work age alarm                                         #
# --------------------------------------------------------------------------- #


def proof_case(*, alarm_user=VIEWER, run_user=VIEWER, alarm_at=None, run_at=None,
               title="PROOF: the importer ships", lane_name=hygiene.HAND_WORK, extra=()):
    alarm_at = alarm_at or ago(200)
    run_at = ago(20) if run_at is None else run_at
    comments = [comment(alarm_body("DRE-8001"), alarm_at, alarm_user)]
    if run_at is not False:
        comments.append(comment(proof_run_body(), run_at, run_user))
    comments = sorted([*comments, *extra], key=lambda c: c["createdAt"])
    return board_card("DRE-8001", lane_name, entered=ago(24 * 20), title=title,
                      comments=comments)


class TestTheProofAlarm:
    def test_a_newer_proof_run_receipt_ends_the_alarm_quoting_its_first_line(self):
        items, fake = plan([proof_case()])
        action, body = the_end(items, "DRE-8001")
        assert hygiene.read_receipt(body)["tag"] == TAG
        assert PROOF_LINE in body.splitlines()[1]
        [line] = end_lines(body)
        assert line.startswith(f"{END_LINE} {ALARM_WORDS} — ")
        assert ALARM_WORDS in action.cause
        assert lefts(items) == []
        # Nothing is read for it but the viewer.
        assert fake.asked == []

    def test_the_receipt_passes_the_core_guard(self):
        items, fake = plan([proof_case()])
        action, _ = the_end(items, "DRE-8001")
        hygiene.guard(action.writes[0], context(fake))

    def test_an_alarm_with_no_newer_proof_run_receipt_gets_nothing(self):
        items, _ = plan([proof_case(run_at=ago(300))])
        assert items == []

    def test_an_alarm_with_no_proof_run_receipt_at_all_gets_nothing(self):
        items, _ = plan([proof_case(run_at=False)])
        assert items == []

    def test_a_proof_run_receipt_a_person_wrote_gets_nothing(self):
        items, _ = plan([proof_case(run_user=PERSON)])
        assert items == []

    def test_an_alarm_a_person_wrote_gets_nothing(self):
        items, _ = plan([proof_case(alarm_user=PERSON)])
        assert items == []

    def test_an_alarm_from_before_the_card_entered_hand_work_gets_nothing(self):
        items, _ = plan([proof_case(alarm_at=ago(24 * 25), run_at=ago(24 * 24))])
        assert items == []

    def test_a_card_that_is_not_a_proof_card_gets_nothing(self):
        items, _ = plan([proof_case(title="Ship the importer")])
        assert items == []

    def test_a_proof_card_outside_hand_work_gets_nothing(self):
        items, _ = plan([proof_case(lane_name="Intake")])
        assert items == []

    def test_an_alarm_already_ended_gets_nothing(self):
        ended = comment(f"{END_LINE} {ALARM_WORDS} — the proof run started", ago(10))
        items, _ = plan([proof_case(extra=[ended])])
        assert items == []

    def test_a_second_pass_plans_nothing(self):
        card = proof_case()
        items, _ = plan([card])
        _, body = the_end(items, "DRE-8001")
        card["comments"]["nodes"].insert(0, comment(body, NOW))
        again, _ = plan([card], now=NOW + timedelta(hours=1))
        assert again == []

    def test_the_ended_alarm_is_no_longer_listed_by_hold_waits(self):
        card = proof_case()
        items, _ = plan([card])
        _, body = the_end(items, "DRE-8001")
        doc = {"taken_at": iso(NOW), "lanes": {hygiene.HAND_WORK: [card]}}
        before = hold_waits.read(doc, context(FakeLinear()), viewer=lambda: VIEWER)
        assert [(h.kind, h.card) for h in before.holds] == [(hold_waits.OVERDUE, "DRE-8001")]
        card["comments"]["nodes"].insert(0, comment(body, NOW))
        after = hold_waits.read(doc, context(FakeLinear()), viewer=lambda: VIEWER)
        assert after.holds == []

    def test_a_newer_alarm_after_the_run_receipt_is_not_ended(self):
        later = comment(alarm_body("DRE-8001", 96), ago(5))
        items, _ = plan([proof_case(extra=[later])])
        assert items == []


# --------------------------------------------------------------------------- #
# what the lane cannot decide                                                  #
# --------------------------------------------------------------------------- #


@pytest.fixture
def transport(monkeypatch):
    """A Linear transport that takes a comment and refuses every other write."""
    posted: list = []

    def refuse(*_a, **_k):
        raise AssertionError("the hold-end lane writes only comments")

    def take(ident, body, *_flags):
        posted.append((ident, body))
        return None

    for name in ("cmd_state", "add_label", "remove_label", "_add_blocked_by", "gql"):
        monkeypatch.setattr(linear_ops, name, refuse)
    monkeypatch.setattr(linear_ops, "cmd_comment", take)
    monkeypatch.setattr(hygiene, "discover", lambda lane_dir=None: [lane])
    return posted


def run_pass(cards, fake, now=NOW):
    assert lane is not None, f"{MODULE_PATH.name} does not exist yet"
    lanes: dict = {}
    for c in cards:
        lanes.setdefault(c["state"]["name"], []).append(c)
    return hygiene.run_leg({"lanes": lanes}, context(fake, now))


class TestUndecided:
    def test_an_unread_held_up_card_posts_nothing_for_three_passes_then_ends_once(
        self, transport
    ):
        card, _, _ = blocker_case()
        partial = [node("DRE-7100", "Done"), node("DRE-7099", "Canceled")]  # DRE-7098 unread
        for hour in range(3):
            ledger = run_pass([card], FakeLinear(partial), NOW + timedelta(hours=hour))
            assert transport == []
            assert ledger["actions"] == []
            [left] = ledger["left"]
            assert left["target"] == "DRE-7096"
            assert NOTICE_WORDS in left["why"]
            assert "DRE-7098" in left["why"]
            assert "DRE-7099" not in left["why"] and "DRE-7100" not in left["why"]
            assert "DRE-7098" in left["recommendation"]
        ledger = run_pass([card], FakeLinear(CLOSED), NOW + timedelta(hours=3))
        assert ledger["left"] == []
        assert [a["outcome"] for a in ledger["actions"]] == ["executed"]
        [(ident, body)] = transport
        assert ident == "DRE-7096"
        assert hygiene.read_receipt(body)["tag"] == TAG

    def test_a_read_that_fails_leaves_the_hold_for_the_operator(self, transport):
        card, _, _ = blocker_case()
        ledger = run_pass([card], FakeLinear(CLOSED, raises=linear_ops.LinearError("boom")))
        assert transport == []
        assert ledger["actions"] == []
        [left] = ledger["left"]
        assert left["target"] == "DRE-7096"
        for ident in HELD:
            assert ident in left["why"]

    @pytest.mark.parametrize("fake", [
        FakeLinear(CLOSED, viewer_raises=linear_ops.LinearError("viewer down")),
        FakeLinear(CLOSED, viewer=None),
    ], ids=["raises", "names-nobody"])
    def test_a_viewer_that_cannot_be_read_posts_nothing_and_leaves_one_row(
        self, transport, fake
    ):
        card, _, _ = blocker_case()
        ledger = run_pass([card], fake)
        assert transport == []
        assert ledger["actions"] == []
        [left] = ledger["left"]
        assert left["target"] == "DRE-7096"
        assert NOTICE_WORDS in left["why"]

    def test_a_viewer_that_cannot_be_read_leaves_the_proof_alarm_too(self, transport):
        ledger = run_pass([proof_case()], FakeLinear(viewer=None))
        assert transport == []
        assert ledger["actions"] == []
        [left] = ledger["left"]
        assert left["target"] == "DRE-8001"
        assert ALARM_WORDS in left["why"]

    def test_a_hold_whose_wait_is_plainly_not_over_leaves_no_row(self, transport):
        card, _, _ = blocker_case()
        nodes = [node("DRE-7100", "Done"), node("DRE-7099", "In Progress")]
        ledger = run_pass([card], FakeLinear(nodes))
        assert transport == []
        assert ledger == {**ledger, "actions": [], "left": []}

    def test_with_no_hold_on_the_board_nothing_is_read(self):
        quiet = board_card("DRE-5", "Intake", entered=ago(100))
        items, fake = plan([quiet])
        assert items == []
        assert fake.viewer_reads == 0 and fake.asked == []

    def test_a_refused_read_is_a_lane_bug_not_a_skipped_pass(self):
        card, _, _ = blocker_case()

        def refused(query, variables=None):
            raise hygiene.Forbidden("refused")

        with pytest.raises(hygiene.Forbidden):
            lane.plan(board_of([card]), hygiene.make_context(
                HOME, gh=lambda argv: "[]", linear=refused, now=NOW, summary_card="DRE-900"))


class TestWritesOnlyComments:
    def test_the_lane_runs_over_a_board_with_a_transport_that_refuses_all_but_a_comment(
        self, transport
    ):
        card, _, _ = blocker_case()
        ledger = run_pass([card, proof_case()], FakeLinear(CLOSED))
        assert sorted(a["outcome"] for a in ledger["actions"]) == ["executed", "executed"]
        assert sorted(ident for ident, _ in transport) == ["DRE-7096", "DRE-8001"]


# --------------------------------------------------------------------------- #
# the registry                                                                 #
# --------------------------------------------------------------------------- #


class TestTheRegistry:
    def test_the_core_table_maps_the_act_to_its_tag(self):
        assert hygiene.TAGS[ACT] == TAG

    def test_the_row_is_a_recovery_with_no_cadence(self):
        row = pipeline_act.record(ACT)
        assert row["tag"] == TAG
        assert row["kind"] == "recovery"
        assert row["state"] == "unchanged"
        assert row["cadence_s"] is None
        assert row["discharges"] is None

    def test_the_lane_is_discovered_by_the_cores_glob(self):
        assert "hygiene_hold_end" in [m.__name__ for m in hygiene.discover()]

    def test_the_lane_declares_its_act(self):
        assert lane is not None, f"{MODULE_PATH.name} does not exist yet"
        assert lane.ACT == ACT

    @pytest.mark.parametrize("script", [["scripts/pipeline_act.py", "check"],
                                        ["scripts/check_act_receipts.py"]])
    def test_the_registry_checks_pass(self, script):
        done = subprocess.run([sys.executable, *script], cwd=ROOT, capture_output=True,
                              text=True, timeout=240, check=False)
        assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-2000:]
