"""RED-first: what waited on a person during one Pacific day, whether each
such card is on the CEO's own list, and Hand-work's size (DRE-10441).

`scripts/person_waits.py` feeds DRE-9946's first test of success ("nothing
waits on a person except the items on the CEO's own list") and the Hand-work
half of the second. It reads the board twice — the board at the reading
through `board_snapshot.take`, and the day's moves through its own
`read_day_moves` — and the Intake cards' mandates once, through
`delegated_acts.mandates_for`. It moves no card, posts no comment and writes
no file.

Every test here drives the module through stubbed seams: `board_snapshot.take`
for the board at the reading, `linear_ops.gql` for the day's moves (so
`gql_paged` pages over the stub exactly as it pages over Linear),
`delegated_acts.mandates_for` and `admission.standing_cards`. No test reaches
Linear.

Run: python3 -m pytest tests/test_person_waits.py -q
"""
from __future__ import annotations

import ast
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import admission  # noqa: E402
import board_snapshot  # noqa: E402
import check_linear_reads  # noqa: E402
import delegated_acts  # noqa: E402
import door_reads  # noqa: E402
import epic_cap  # noqa: E402
import linear_ops  # noqa: E402
import mandate  # noqa: E402
import person_waits  # noqa: E402

PT = ZoneInfo("America/Los_Angeles")
SOURCE = ROOT / "scripts" / "person_waits.py"

#: A day in standard time (UTC-8) and one in daylight time (UTC-7).
WINTER = date(2026, 1, 15)
SUMMER = date(2026, 7, 15)
DAYS = pytest.mark.parametrize("day", [WINTER, SUMMER], ids=["PST", "PDT"])

STANDING = "DRE-990900"


# --------------------------------------------------------------------------- #
# fixture builders                                                             #
# --------------------------------------------------------------------------- #


def at(day: date, hour: int, minute: int = 0, *, days: int = 0) -> str:
    """`hour:minute` PT on `day` (+ `days`), as Linear writes a time."""
    local = datetime(day.year, day.month, day.day, hour, minute, tzinfo=PT) + timedelta(days=days)
    return local.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def reading(day: date) -> datetime:
    """The reading, just after the Pacific day ends."""
    return (datetime(day.year, day.month, day.day, tzinfo=PT)
            + timedelta(days=1, minutes=5)).astimezone(UTC)


def entry(when: str, frm=None, to=None, added=(), removed=()) -> dict:
    return {
        "createdAt": when,
        "fromState": {"name": frm} if frm else None,
        "toState": {"name": to} if to else None,
        "addedLabels": [{"name": n} for n in added],
        "removedLabels": [{"name": n} for n in removed],
    }


def card(ident: str, lane: str, *, title=None, labels=(), description=None) -> dict:
    """One card as the board read answers it, before the scrub."""
    return {
        "id": f"uuid-{ident}",
        "identifier": ident,
        "title": title or f"synthetic card {ident}",
        "description": description if description is not None else f"synthetic description {ident}",
        "state": {"name": lane},
        "labels": {"nodes": [{"name": n} for n in ("repo:bureau-pipeline", *labels)]},
    }


def board(*cards: dict) -> dict:
    """A board in `board_snapshot.synthetic`'s shape: its provenance keys and
    every card through `scrub_card`."""
    shape = board_snapshot.synthetic(cards=1)
    return {**shape, "lanes": list(person_waits.LANES),
            "cards": [board_snapshot.scrub_card(c) for c in cards]}


def moved(ident: str, lane: str, history, *, more=False, **kw) -> dict:
    """One issue as `read_day_moves`'s query answers it, history newest first."""
    node = card(ident, lane, **kw)
    node.pop("id")
    node["history"] = {"pageInfo": {"hasNextPage": more}, "nodes": list(history)}
    return node


class FakeLinear:
    """`linear_ops.gql`, answering the day-moves query in pages and the deep
    history read by number, and keeping every request it was sent."""

    def __init__(self, issues=(), deep=None, page=None, fail=None):
        self.issues = list(issues)
        self.deep = deep or {}
        self.page = page or person_waits.PAGE
        self.fail = fail
        self.sent: list[tuple[str, dict]] = []

    def __call__(self, query, variables=None, **_):
        variables = dict(variables or {})
        self.sent.append((query, variables))
        if self.fail:
            raise self.fail
        if "numbers" in variables:
            nodes = []
            for n in variables["numbers"]:
                ident = f"{variables['team']}-{int(n)}"
                if ident in self.deep:
                    nodes.append({"identifier": ident, "history": self.deep[ident]})
            return {"issues": {"nodes": nodes}}
        start = int(variables.get("after") or 0)
        chunk = self.issues[start:start + self.page]
        more = start + self.page < len(self.issues)
        return {"issues": {"nodes": chunk, "pageInfo": {
            "hasNextPage": more, "endCursor": str(start + self.page) if more else None}}}

    def paged(self):
        return [(q, v) for q, v in self.sent if "numbers" not in v]

    def deep_requests(self):
        return [(q, v) for q, v in self.sent if "numbers" in v]


def run(day, *, cards=(), issues=(), deep=None, mandates=None, standing=(STANDING,),
        take=None, linear=None):
    """`person_waits.read(day, now)` over stubbed seams. Returns the result
    and a record of what was called."""
    linear = linear or FakeLinear(issues, deep)
    calls = {"take": [], "mandates": []}
    snapshot = board(*cards)

    def fake_take(lanes=board_snapshot.LANES):
        calls["take"].append(lanes)
        if take is not None:
            return take(lanes)
        return snapshot

    def fake_mandates(records, *, on):
        calls["mandates"].append(([r["identifier"] for r in records], on))
        if callable(mandates):
            return mandates(records, on=on)
        answers = mandates or {}
        return {r["identifier"]: answers.get(r["identifier"], mandate.NoMandate("no initiative"))
                for r in records}

    with patch.object(board_snapshot, "take", fake_take), \
            patch.object(linear_ops, "gql", linear), \
            patch.object(delegated_acts, "mandates_for", fake_mandates), \
            patch.object(admission, "standing_cards", lambda: frozenset(standing)):
        result = person_waits.read(day, reading(day))
    return result, calls, linear


def waiting(result) -> dict:
    return {w["card"]: w for w in result["waiting"]}


def live_mandate() -> mandate.Mandate:
    return mandate.Mandate(
        initiative="synthetic initiative", epics=2, cards_per_epic=8,
        repos=("bureau-pipeline",), ends=mandate.STANDING, kept_acts=(),
        standing=True, comment_id="c1", signed_at="2026-01-01T00:00:00Z")


# --------------------------------------------------------------------------- #
# the contract                                                                 #
# --------------------------------------------------------------------------- #


def test_contract_names():
    assert person_waits.WAIT_LANES == ("Green Light", "Hand-work", "Triage")
    assert person_waits.LANES == tuple(dict.fromkeys(
        board_snapshot.LANES + ("Green Light", "Triage")))
    for lane in ("Green Light", "Triage", "Queued", "Intake", "Hand-work"):
        assert lane in person_waits.LANES
    assert issubclass(person_waits.Unread, Exception)
    assert (person_waits.HISTORY_FIRST, person_waits.HISTORY_DEEP,
            person_waits.DEEP_BATCH) == (50, 250, 20)
    # one deep request never weighs more than the read door's yardstick
    assert person_waits.DEEP_BATCH * person_waits.HISTORY_DEEP <= door_reads.KNOWN_ANSWERED_WEIGHT


@DAYS
def test_result_shape_exactly(day):
    result, _, _ = run(day, cards=[card("DRE-990001", "Green Light")])
    assert set(result) == {"taken_at", "day", "hand_work", "waiting", "off_list", "limits"}
    assert result["day"] == day.isoformat()
    assert result["taken_at"].endswith("Z")
    assert set(result["hand_work"]) == {"count", "cards"}
    assert set(result["waiting"][0]) == {"card", "title", "lane", "on_list", "why", "when"}
    assert result["limits"] == person_waits.LIMITS


# --------------------------------------------------------------------------- #
# the board at the reading — on his list or off it                            #
# --------------------------------------------------------------------------- #


@DAYS
def test_at_the_reading_on_and_off_his_list(day):
    cards = [
        card("DRE-990001", "Green Light"),
        card("DRE-990002", "Hand-work", labels=("operator-step",),
             description="Set the secret.\n**Kept act:** github-secrets\n"),
        card("DRE-990003", "Hand-work", description="Sign in.\n**CEO sign-in:** the console\n"),
        card("DRE-990004", "Hand-work", labels=("operator-step",),
             description="Do it.\n```\n**Kept act:** github-secrets\n```\n"),
        card("DRE-990005", "Triage"),
        card("DRE-990006", "Queued", labels=("needs-human",)),
        card("DRE-990007", "Queued"),
    ]
    result, _, _ = run(day, cards=cards)
    w = waiting(result)

    assert w["DRE-990001"]["on_list"] is True
    assert w["DRE-990001"]["why"] == "Green Light"
    assert w["DRE-990001"]["when"] == "at the reading"
    assert w["DRE-990002"]["on_list"] is True
    assert w["DRE-990002"]["why"] == "kept act github-secrets"
    assert w["DRE-990003"]["on_list"] is True
    assert w["DRE-990003"]["why"] == "CEO sign-in"

    # a Kept act line inside fenced code does not put a card on his list
    assert w["DRE-990004"]["on_list"] is False
    assert "Hand-work" in w["DRE-990004"]["why"]
    assert "operator-step" in w["DRE-990004"]["why"]
    assert w["DRE-990005"]["on_list"] is False
    assert "Triage" in w["DRE-990005"]["why"]
    assert w["DRE-990006"]["on_list"] is False
    assert "Queued" in w["DRE-990006"]["why"]
    assert "needs-human" in w["DRE-990006"]["why"]
    assert w["DRE-990006"]["lane"] == "Queued"

    # a Queued card with no hold label and no move of the day is not waiting
    assert "DRE-990007" not in w
    assert result["off_list"] == ["DRE-990004", "DRE-990005", "DRE-990006"]


@DAYS
def test_hand_work_size(day):
    cards = [
        card("DRE-990010", "Hand-work"),
        card("DRE-990011", "Hand-work", title="PROOF: the epic works"),
        card("DRE-990012", "Hand-work", labels=("repo:agent-bureau-demo",)),
        card("DRE-990013", "Hand-work", title="SANDBOX FIXTURE (proof DRE-1) a thing"),
        card(STANDING, "Hand-work"),
        card("DRE-990014", "In Progress"),
    ]
    result, _, _ = run(day, cards=cards)
    assert result["hand_work"] == {"count": 2, "cards": ["DRE-990010", "DRE-990011"]}
    w = waiting(result)
    # a proof run is the pipeline's, not a person's
    assert "DRE-990011" not in w
    # sandbox fixtures and the standing card are neither waiting nor counted
    for ident in ("DRE-990012", "DRE-990013", STANDING):
        assert ident not in w
    assert "DRE-990010" in w


def test_over_the_whole_synthetic_board():
    """Every synthetic Hand-work card is counted and waits, off his list."""
    snapshot = board_snapshot.synthetic()
    hand = [c["identifier"] for c in snapshot["cards"] if c["state"]["name"] == "Hand-work"]
    assert hand, "the synthetic board deals Hand-work cards"
    result, _, _ = run(WINTER, take=lambda lanes: snapshot)
    assert result["hand_work"] == {"count": len(hand), "cards": sorted(hand, key=person_waits._number)}
    w = waiting(result)
    for ident in hand:
        assert w[ident]["on_list"] is False


# --------------------------------------------------------------------------- #
# the moves of the day                                                         #
# --------------------------------------------------------------------------- #


@DAYS
def test_moves_of_the_day_wait(day):
    issues = [
        moved("DRE-990020", "Done", [
            entry(at(day, 14), "Hand-work", "Done"),
            entry(at(day, 10), "Queued", "Hand-work"),
            entry(at(day, 9), "In Progress", "Queued"),
        ]),
        moved("DRE-990021", "In Progress", [
            entry(at(day, 9), "Triage", "In Progress"),
            entry(at(day, 8, days=-3), "Queued", "Triage"),
        ]),
        moved("DRE-990022", "Queued", [
            entry(at(day, 12), removed=("needs-human",)),
            entry(at(day, 11), added=("needs-human",)),
        ]),
        moved("DRE-990023", "In Progress", [
            entry(at(day, 23, 59, days=-1), "Triage", "In Progress"),
        ]),
        moved("DRE-990024", "In Progress", [
            entry(at(day, 0, 0, days=1), "Hand-work", "In Progress"),
            entry(at(day, 8, days=-2), "Queued", "Hand-work"),
        ]),
    ]
    result, _, _ = run(day, issues=issues)
    w = waiting(result)

    assert w["DRE-990020"]["when"] == f"{day.isoformat()} 10:00 PT"
    assert w["DRE-990020"]["lane"] == "Hand-work"
    assert w["DRE-990020"]["on_list"] is False
    assert w["DRE-990021"]["when"] == f"{day.isoformat()} 09:00 PT"
    assert "Triage" in w["DRE-990021"]["why"]
    assert w["DRE-990022"]["when"] == f"{day.isoformat()} 11:00 PT"
    assert "needs-human" in w["DRE-990022"]["why"]
    # 23:59 PT the day before, and 00:00 PT the day after, are not the day
    assert "DRE-990023" not in w
    assert "DRE-990024" not in w


@DAYS
def test_a_move_through_green_light_is_on_his_list(day):
    issues = [moved("DRE-990025", "In Progress", [
        entry(at(day, 15), "Green Light", "In Progress"),
        entry(at(day, 8, days=-1), "Planning", "Green Light"),
    ])]
    result, _, _ = run(day, issues=issues)
    w = waiting(result)["DRE-990025"]
    assert (w["on_list"], w["why"], w["lane"]) == (True, "Green Light", "Green Light")
    assert w["when"] == f"{day.isoformat()} 15:00 PT"


@DAYS
def test_one_record_per_card_the_earliest_when(day):
    cards = [card("DRE-990026", "Triage")]
    issues = [moved("DRE-990026", "Triage", [
        entry(at(day, 16), "Hand-work", "Triage"),
        entry(at(day, 13), "Queued", "Hand-work"),
    ])]
    result, _, _ = run(day, cards=cards, issues=issues)
    records = [r for r in result["waiting"] if r["card"] == "DRE-990026"]
    assert len(records) == 1
    assert records[0]["when"] == f"{day.isoformat()} 13:00 PT"


# --------------------------------------------------------------------------- #
# read_day_moves — the query, and the window that must cover the day           #
# --------------------------------------------------------------------------- #


@DAYS
def test_the_day_moves_query(day):
    order: list[str] = []
    real_assert = board_snapshot.assert_read_only

    def spy(query):
        order.append(("asserted", query))
        return real_assert(query)

    linear = FakeLinear()
    original = linear.__call__

    def sending(query, variables=None, **kw):
        order.append(("sent", query))
        return original(query, variables, **kw)

    with patch.object(board_snapshot, "assert_read_only", spy), \
            patch.object(linear_ops, "gql", sending):
        person_waits.read_day_moves(day)

    query, variables = linear.sent[0]
    flat = " ".join(query.split())
    assert "updatedAt: {gte: $since}" in flat
    assert "lt:" not in flat and "lte:" not in flat
    midnight = datetime(day.year, day.month, day.day, tzinfo=PT).astimezone(UTC)
    assert datetime.fromisoformat(variables["since"].replace("Z", "+00:00")) == midnight
    assert variables["teams"] == ["DRE"]
    assert "issues(first: 50" in flat
    assert "history(first: 50)" in flat
    for field in ("fromState { name }", "toState { name }",
                  "addedLabels { name }", "removedLabels { name }",
                  "pageInfo { hasNextPage }", "labels { nodes { name } }",
                  "identifier title description state { name }"):
        assert field in flat
    # every query is asserted read-only before it is sent
    sent = [q for kind, q in order if kind == "sent"]
    assert sent
    for q in sent:
        assert order.index(("asserted", q)) < order.index(("sent", q))


@DAYS
def test_a_window_that_does_not_cover_the_day_is_read_deeper(day):
    full = [entry(at(day, 20, i % 60), "Queued", "In Progress") for i in range(50)]
    issues = [moved("DRE-990030", "In Progress", full, more=True)]
    deep = {"DRE-990030": {"pageInfo": {"hasNextPage": True}, "nodes": full + [
        entry(at(day, 10), "Queued", "Hand-work"),
        entry(at(day, 8, days=-1), "In Progress", "Queued"),
    ]}}
    result, _, linear = run(day, issues=issues, deep=deep)
    (query, variables), = linear.deep_requests()
    flat = " ".join(query.split())
    assert "history(first: 250)" in flat
    assert "number: {in: $numbers}" in flat
    assert variables["numbers"] == [990030]
    assert waiting(result)["DRE-990030"]["when"] == f"{day.isoformat()} 10:00 PT"


@DAYS
def test_a_window_still_short_at_250_is_unread(day):
    full = [entry(at(day, 20), "Queued", "In Progress")] * 50
    issues = [moved("DRE-990031", "In Progress", full, more=True)]
    deep = {"DRE-990031": {"pageInfo": {"hasNextPage": True},
                           "nodes": [entry(at(day, 20), "Queued", "In Progress")] * 250}}
    with pytest.raises(person_waits.Unread, match="DRE-990031"):
        run(day, issues=issues, deep=deep)


def test_a_card_the_deep_read_does_not_answer_is_unread():
    full = [entry(at(WINTER, 20), "Queued", "In Progress")] * 50
    issues = [moved("DRE-990032", "In Progress", full, more=True)]
    with pytest.raises(person_waits.Unread, match="DRE-990032"):
        run(WINTER, issues=issues, deep={})


def test_an_old_entry_in_the_window_covers_the_day():
    hist = ([entry(at(WINTER, 20), "Queued", "In Progress")] * 49
            + [entry(at(WINTER, 8, days=-1), "In Progress", "Queued")])
    issues = [moved("DRE-990033", "In Progress", hist, more=True)]
    _, _, linear = run(WINTER, issues=issues)
    assert linear.deep_requests() == []


def test_45_short_windows_are_read_deeper_in_three_requests():
    full = [entry(at(WINTER, 20), "Queued", "In Progress")] * 50
    idents = [f"DRE-{990100 + i}" for i in range(45)]
    issues = [moved(i, "In Progress", full, more=True) for i in idents]
    covered = {"pageInfo": {"hasNextPage": True},
               "nodes": full + [entry(at(WINTER, 8, days=-1), "In Progress", "Queued")]}
    deep = {i: covered for i in idents}
    _, _, linear = run(WINTER, issues=issues, deep=deep)
    sizes = [len(v["numbers"]) for _, v in linear.deep_requests()]
    assert sizes == [20, 20, 5]
    # the first read is paged at 50 issues a page
    assert len(linear.paged()) == 1


def test_the_day_moves_pages_follow_to_the_end():
    issues = [moved(f"DRE-{990200 + i}", "In Progress", []) for i in range(120)]
    _, _, linear = run(WINTER, issues=issues)
    assert len(linear.paged()) == 3


# --------------------------------------------------------------------------- #
# rule 3 — Intake with no live mandate                                         #
# --------------------------------------------------------------------------- #


@DAYS
def test_intake_with_no_live_mandate(day):
    cards = [
        card("DRE-990040", "Intake"),
        card("DRE-990041", "Intake"),
        card("DRE-990042", "Intake", labels=("hand-built",)),
        card("DRE-990044", "Queued"),
    ]
    issues = [moved("DRE-990043", "Queued", [
        entry(at(day, 9), "Intake", "Queued"),
        entry(at(day, 8, days=-4), None, "Intake"),
    ])]
    answers = {
        "DRE-990040": mandate.NoMandate("the card sits under no initiative"),
        "DRE-990041": live_mandate(),
        "DRE-990043": mandate.NoMandate("the mandate has ended"),
    }
    result, calls, _ = run(day, cards=cards, issues=issues, mandates=answers)
    w = waiting(result)

    assert w["DRE-990040"]["on_list"] is False
    assert w["DRE-990040"]["why"] == "Intake — no live mandate: the card sits under no initiative"
    assert w["DRE-990040"]["when"] == "at the reading"
    assert w["DRE-990043"]["on_list"] is False
    assert w["DRE-990043"]["why"].startswith("Intake — no live mandate:")
    assert w["DRE-990043"]["when"] == f"{day.isoformat()} 09:00 PT"
    assert "DRE-990041" not in w
    assert "DRE-990042" not in w

    # called once, given only the Intake cards judged
    assert len(calls["mandates"]) == 1
    asked, on = calls["mandates"][0]
    assert sorted(asked) == ["DRE-990040", "DRE-990041", "DRE-990043"]
    assert on == day


def test_mandates_for_raising_is_unread():
    def boom(records, *, on):
        raise RuntimeError("the door is down")

    with pytest.raises(person_waits.Unread, match="the door is down"):
        run(WINTER, cards=[card("DRE-990045", "Intake")], mandates=boom)


# --------------------------------------------------------------------------- #
# the exclusions hold for the moves of the day                                 #
# --------------------------------------------------------------------------- #


@DAYS
def test_exclusions_hold_for_the_moves_of_the_day(day):
    proof_hist = [
        entry(at(day, 11), "Hand-work", "Done"),
        entry(at(day, 9), "Queued", "Hand-work"),
    ]
    excluded_hist = [
        entry(at(day, 13), added=("needs-human",)),
        entry(at(day, 10), "Queued", "Hand-work"),
    ]
    issues = [
        moved("DRE-990050", "Done", proof_hist, title="PROOF: the epic works"),
        moved("DRE-990051", "Done", proof_hist, title="the epic works"),
        moved("DRE-990052", "In Progress", [
            entry(at(day, 10), "Queued", "Green Light"),
        ], title="PROOF: waits on his press"),
        moved("DRE-990053", "Hand-work", excluded_hist, labels=("repo:agent-bureau-demo",)),
        moved("DRE-990054", "Hand-work", excluded_hist,
              title="SANDBOX FIXTURE (proof DRE-2) a thing"),
        moved(STANDING, "Hand-work", excluded_hist),
    ]
    result, _, _ = run(day, issues=issues)
    w = waiting(result)
    assert "DRE-990050" not in w
    assert w["DRE-990051"]["when"] == f"{day.isoformat()} 09:00 PT"
    assert (w["DRE-990052"]["on_list"], w["DRE-990052"]["why"]) == (True, "Green Light")
    for ident in ("DRE-990053", "DRE-990054", STANDING):
        assert ident not in w


# --------------------------------------------------------------------------- #
# approved epics waiting in line (DRE-10435)                                   #
# --------------------------------------------------------------------------- #


@DAYS
def test_approved_epics_waiting_in_line(day):
    queued = epic_cap.QUEUED_LABEL
    cards = [
        card("DRE-990060", "Green Light", labels=(queued,)),
        card("DRE-990061", "Green Light", labels=(queued,),
             description="The epic.\n**Kept act:** aws-billing\n"),
        card("DRE-990062", "Green Light"),
    ]
    issues = [
        moved("DRE-990063", "In Progress", [
            entry(at(day, 10), "Green Light", "In Progress"),
            entry(at(day, 8, days=-2), "Planning", "Green Light"),
        ], labels=(queued,)),
        moved("DRE-990064", "In Progress", [
            entry(at(day, 10, 30), added=(queued,)),
            entry(at(day, 10), "Green Light", "In Progress"),
            entry(at(day, 8, days=-2), "Planning", "Green Light"),
        ], labels=(queued,)),
    ]
    result, _, _ = run(day, cards=cards, issues=issues)
    w = waiting(result)
    assert "DRE-990060" not in w
    assert (w["DRE-990061"]["on_list"], w["DRE-990061"]["why"]) == (True, "kept act aws-billing")
    assert w["DRE-990062"]["why"] == "Green Light"
    assert "DRE-990063" not in w
    assert w["DRE-990064"]["when"] == f"{day.isoformat()} 10:00 PT"
    assert w["DRE-990064"]["why"] == "Green Light"


def test_labels_after_an_entry_undo_every_later_entry():
    hist = [
        entry("2026-01-15T22:00:00.000Z", removed=("b",)),
        entry("2026-01-15T21:00:00.000Z", added=("a",)),
        entry("2026-01-15T20:00:00.000Z", "Queued", "Green Light"),
    ]
    now = {"a", "c"}
    assert person_waits.labels_after(now, hist, 2) == {"b", "c"}
    assert person_waits.labels_after(now, hist, 1) == {"a", "b", "c"}
    assert person_waits.labels_after(now, hist, 0) == {"a", "c"}


# --------------------------------------------------------------------------- #
# limits, failures and the module's shape                                      #
# --------------------------------------------------------------------------- #


def test_limits_names_every_exclusion():
    limits = person_waits.LIMITS
    for words in ("sandbox", "standing", "PROOF:", "epic-queued", "moves of the day",
                  "Linear teams"):
        assert words in limits, words


def test_a_failed_board_read_is_unread():
    def broken(lanes):
        raise linear_ops.LinearError("Linear said 500")

    with pytest.raises(person_waits.Unread, match="500"):
        run(WINTER, take=broken)


def test_a_failed_day_moves_read_is_unread():
    with pytest.raises(person_waits.Unread, match="RATELIMITED"):
        run(WINTER, linear=FakeLinear(fail=linear_ops.LinearError("RATELIMITED")))


def test_one_board_read_with_lanes():
    _, calls, _ = run(WINTER, cards=[card("DRE-990070", "Triage")])
    assert calls["take"] == [person_waits.LANES]


def test_the_module_shape():
    text = SOURCE.read_text(encoding="utf-8")
    tree = ast.parse(text)
    doc = ast.get_docstring(tree) or ""
    for card_id in ("DRE-9828", "DRE-9964", "DRE-10435"):
        assert card_id in doc, card_id

    imports = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            imports.add(node.module or "")
    assert "door_reads" not in imports
    assert "door_reads" not in {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}

    literals = [n.value for n in ast.walk(tree)
                if isinstance(n, ast.Constant) and isinstance(n.value, str)]
    assert not any(v == "epic-queued" for v in literals)
    assert any(isinstance(n, ast.Attribute) and n.attr == "QUEUED_LABEL"
               and isinstance(n.value, ast.Name) and n.value.id == "epic_cap"
               for n in ast.walk(tree))


def test_read_day_moves_is_the_one_read_site():
    sites = [s.name for s in check_linear_reads.scan_scripts(ROOT)
             if s.name.startswith("person_waits.")]
    assert sites == ["person_waits.read_day_moves"]


def test_no_planted_address_survives():
    planted = ("ada@example.com", "grace.hopper@navy.example.org", "ops+x@corp.example.io")
    cards = [
        card("DRE-990080", "Green Light", title=f"ask {planted[0]} for it",
             description=f"**Kept act:** {planted[1]}\n"),
        card("DRE-990081", "Triage", title=f"mail {planted[2]}"),
        card("DRE-990082", "Intake", title=f"from {planted[0]}"),
    ]
    issues = [moved("DRE-990083", "Done", [entry(at(WINTER, 10), "Queued", "Hand-work")],
                    title=f"note {planted[1]}", description=f"**CEO sign-in:** {planted[2]}")]
    result, _, _ = run(WINTER, cards=cards, issues=issues)

    def strings(value):
        if isinstance(value, str):
            yield value
        elif isinstance(value, dict):
            for k, v in value.items():
                yield k
                yield from strings(v)
        elif isinstance(value, (list, tuple)):
            for v in value:
                yield from strings(v)

    found = list(strings(result))
    assert len(waiting(result)) == 4
    for text in found:
        for address in planted:
            assert address not in text
