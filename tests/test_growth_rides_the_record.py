"""RED-first: the growth report and the green light read the pass's batched
epic record (DRE-3644 — the reconcile half of DRE-3643 that never landed).

THE MEASUREMENT. The live scheduled sweep of 2026-09-20 09:33 PT (run
35523090077) spent 56 Linear reads against a target of 30: `report_epic_growth`
26 of them — 13 active epics × (one `mid_epic._EPIC_QUERY` read + one
`comment_count` read) — and `promote_ready` 23. DRE-3643 shipped the `issue=`
seam in `mid_epic` (PR #414) so a caller holding the epic's record reads it for
free; DRE-3642's `epic_records()` already reads every one of those epics in ONE
paged request per pass. Nothing in `reconcile.py` passed the one to the other.

Since DRE-9554 the record is the read door's `cards`, `lane_history` and
`children` reads; this suite runs off the door, so each is its Linear copy:
the epics' cards a page of `EPIC_RECORD_PAGE` at a time (their first 250
comments with them), their lane moves in one request, and each epic's
children in a request of its own.

WHAT IS UNDER TEST:
  * `EPIC_RECORD_GQL` carries the epic's UUID and its first comment page, so
    the growth record and the comment count read off it.
  * A page of records stays inside the weight Linear is known to answer:
    `EPIC_RECORD_PAGE` × one record's node weight — computed off the query's
    own `first:`/`last:` numbers — is at or under `backlog_children`'s 100
    cards × a 50-comment window = 5,000 nodes.
  * `report_epic_growth` reads the batched record: no epic is read alone for
    its growth, and an epic under 250 comments costs no request for its count.
    One past its first page costs its count's pages and nothing else, so the
    near-cap warning (DRE-3343) still fires.
  * An epic the batch did not answer is read alone, as before, and the report
    says so on one line.
  * Every `mid_epic.last_green_light` call in the sweep passes the record —
    the per-epic green light inside `promote_ready`. A miss passes `None` and
    reads as it always has.

Run: cd bureau-pipeline && python3 -m pytest tests/test_growth_rides_the_record.py -v
"""
from __future__ import annotations

import math
import os
import re
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")
os.environ.setdefault("REPO_SLUG", "bureau-pipeline")
os.environ.setdefault("GH_TOKEN", "x")

import door_reads  # noqa: E402
import linear_ops  # noqa: E402
import mid_epic  # noqa: E402
import reconcile  # noqa: E402

from test_sweep_request_cuts import (  # noqa: E402
    REPO_LABEL, _card, _epic, _parent_ref,
)

GREEN_LIGHT = "2026-09-10T08:00:00.000Z"
BEFORE = "2026-09-09T08:00:00.000Z"

#: The yardstick `EPIC_RECORD_PAGE`'s own comment names: `backlog_children`,
#: 100 cards × a 50-comment window, live since DRE-2929.
KNOWN_ANSWERED_WEIGHT = 100 * 50

#: The first comment page the batched epic record carries (`EPIC_RECORD_GQL`).
COUNT_PAGE = 250
#: One page of the thread `linear_ops.comment_count` reads whole through the
#: read door's Linear copy (`door_reads.linear_cards`, DRE-9310).
THREAD_PAGE = 100


def _norm(query: str) -> str:
    return " ".join((query or "").split())


def _is_single_epic_read(query: str) -> bool:
    """`mid_epic.read_epic`'s card — the epic read alone, the read this card
    cuts. Since DRE-9557 it reads the card through `door_reads`' copy with a
    one-comment window, which neither the record (250) nor the count's whole
    thread (a page of 100) asks for; its children and lane moves are the
    copies the record reads them through too."""
    q = _norm(query)
    return "$numbers" in q and "history(" not in q and "comments(first: 1)" in q


#: The `mid_epic` functions that send `_is_single_epic_read`'s query: the
#: epic read itself, and the write guard's live re-read of the description
#: (DRE-6162), which reads the same card through the same copy.
SINGLE_EPIC_SENDERS = frozenset({"read_epic", "_live_card"})


def _sent_by_mid_epic() -> bool:
    """Is a `SINGLE_EPIC_SENDERS` function of `mid_epic` on the call stack?
    A one-comment window is the house default for any reader that wants no
    thread, so `FakeLinear` refuses that query from anyone else rather than
    count another reader's card read as the epic's."""
    frame = sys._getframe(1)
    while frame is not None:
        if (frame.f_code.co_name in SINGLE_EPIC_SENDERS
                and frame.f_globals.get("__name__") == "mid_epic"):
            return True
        frame = frame.f_back
    return False


def _record(identifier: str, *, comments: int = 3, uuid: bool = True,
            children=(("DRE-2701", BEFORE),)) -> dict:
    """One epic in `EPIC_RECORD_GQL`'s shape, first comment page included.

    Its description already holds the growth record its children imply — the
    steady state these read counts are about. An epic that owes a write is
    read once more before it is written (DRE-6162's guard), and that read is
    the guard's price, not a read the growth report takes for its record.
    """
    planned = sum(1 for _, at in children if at < GREEN_LIGHT)
    record = {
        "identifier": identifier,
        "description": mid_epic.merge_artifact(
            "", mid_epic.render_artifact(planned, len(children), [], [])
        ),
        "state": {"name": "In Progress"},
        "children": {"nodes": [
            {"identifier": i, "createdAt": at, "state": {"name": "Todo"}}
            for i, at in children
        ]},
        "history": {"nodes": [
            {"createdAt": GREEN_LIGHT, "toState": {"name": "In Progress"}}
        ]},
        "inverseRelations": {"nodes": []},
        "comments": {
            "nodes": [{"id": f"c{n}"} for n in range(min(comments, COUNT_PAGE))],
            "pageInfo": {
                "hasNextPage": comments > COUNT_PAGE,
                "endCursor": f"c{min(comments, COUNT_PAGE) - 1}" if comments else None,
            },
        },
    }
    if uuid:
        record["id"] = f"uuid-{identifier}"
    return record


class FakeLinear:
    """The reads the growth report and the green light can make, counted.

    `unanswered` names epics the batch leaves out — Linear answering for some
    of the numbers and not others — while a single read of one still answers.
    """

    def __init__(self, records, *, unanswered=()):
        self.records = {r["identifier"]: r for r in records}
        self.unanswered = set(unanswered)
        self.queries: list[tuple[str, dict]] = []

    def of(self, predicate) -> list[tuple[str, dict]]:
        return [(q, v) for q, v in self.queries if predicate(_norm(q))]

    @property
    def single_epic_reads(self) -> list[str]:
        return [f"DRE-{int(n)}" for q, v in self.queries if _is_single_epic_read(q)
                for n in v.get("numbers") or ()]

    @property
    def count_pages(self) -> int:
        """The count's own reads: the read door's Linear copy of the epic's
        thread, and each older page it walks (DRE-9310)."""
        return len(self.of(lambda q: _is_thread_copy(q) or _is_older_page(q)))

    def _thread(self, record: dict, after) -> dict:
        total = record["_total"]
        start = int(after or 0)
        more = start + THREAD_PAGE < total
        return {"nodes": [{"body": f"c{n}", "createdAt": GREEN_LIGHT, "user": {"id": "u"}}
                          for n in range(start, min(start + THREAD_PAGE, total))],
                "pageInfo": {"hasNextPage": more,
                             "endCursor": str(start + THREAD_PAGE) if more else None}}

    def gql(self, query, variables=None):
        v = variables or {}
        self.queries.append((query, v))
        q = _norm(query)
        wanted = {int(n) for n in v.get("numbers") or ()}
        if _is_single_epic_read(q):
            assert _sent_by_mid_epic(), (
                "a one-comment card read from outside mid_epic's epic read: "
                f"{q[:120]}")
            # A single read of one epic still answers (`unanswered` is the
            # batch's alone).
            return {"issues": {"nodes": [
                r for ident, r in self.records.items() if int(ident.split("-")[1]) in wanted]}}
        if _is_thread_copy(q):
            return {"issues": {"nodes": [
                {"identifier": ident, "comments": self._thread(r, None)}
                for ident, r in self.records.items() if int(ident.split("-")[1]) in wanted]}}
        if _is_older_page(q):
            return {"issue": {"comments": self._thread(self.records[v["id"]], v["after"])}}
        if _is_record_cards(q) or _is_record_history(q):
            # The record's cards, or their lane moves (DRE-9554): each the
            # epic's own node, which carries both. `unanswered` is the batched
            # cards read's; the lane moves are asked only for the epics it
            # answered, or for one epic read alone (DRE-9557), which answers.
            nodes = [
                r for ident, r in self.records.items()
                if int(ident.split("-")[1]) in wanted
                and (ident not in self.unanswered or _is_record_history(q))
            ]
            return {"issues": {"nodes": nodes,
                               "pageInfo": {"hasNextPage": False, "endCursor": None}}}
        if _is_record_children(q):
            record = self.records[v["id"]]
            return {"issue": {"children": {
                "pageInfo": {"hasNextPage": False, "endCursor": None},
                "nodes": [dict(c, trashed=None) for c in record["children"]["nodes"]]}}}
        if "issue(id: $id)" in q:
            return {"issue": self.records.get(v.get("id"))}
        raise AssertionError(f"unexpected Linear query: {q[:120]}")


def _is_thread_copy(q: str) -> bool:
    """The read door's Linear copy of a card (`door_reads.linear_cards`) —
    the count's whole thread among them — told apart from the epic record's
    cards by the record's 250-comment page, and from its lane moves by the
    history only those select."""
    q = _norm(q)
    return ("$numbers" in q and "history(" not in q and "comments(first: 250)" not in q
            and not _is_single_epic_read(q))


def _is_record_cards(q: str) -> bool:
    """The epic record's cards read through the copy (DRE-9554): the epics'
    own fields and their first comment page, 250 wide."""
    return "$numbers" in q and "history(" not in q and "comments(first: 250)" in q


def _is_record_history(q: str) -> bool:
    """The epic record's lane moves through the copy (DRE-9554)."""
    return "$numbers" in q and "history(" in q


def _is_record_children(q: str) -> bool:
    """One epic's children through the copy (DRE-9554)."""
    return "issue(id: $id)" in q and "trashed" in q


def _is_older_page(q: str) -> bool:
    """A page of a thread past its first, toward the oldest."""
    q = _norm(q)
    return "$after: String!" in q and "comments(first:" in q and "issue(id: $id)" in q


def _epic_with_total(identifier: str, total: int) -> dict:
    record = _record(identifier, comments=total)
    record["_total"] = total
    return record


def _growth(fake: FakeLinear, epics) -> list:
    with patch.object(linear_ops, "gql", side_effect=fake.gql), \
            patch.object(linear_ops, "set_description"), \
            patch.object(linear_ops, "cmd_comment"), \
            patch.object(linear_ops, "count_comments", return_value=1):
        return reconcile.report_epic_growth(set(epics))


# --------------------------------------------------------------------------
# 1: the record carries what the growth reader needs
# --------------------------------------------------------------------------
def test_the_record_selects_the_uuid_and_the_first_comment_page():
    q = _norm(reconcile.EPIC_RECORD_GQL)
    assert q.startswith("id identifier "), q
    assert (
        "comments(first: 250) { nodes { id } pageInfo { hasNextPage endCursor } }"
        in q
    ), q
    # the superset, not a replacement: every existing reader's fields remain
    for field in ("description", "state { name }",
                  "children(first: 250) { nodes { identifier createdAt state { name } } }",
                  "history(first: 50) { nodes { createdAt toState { name } } }",
                  "inverseRelations(first: 20)"):
        assert field in q, field


# --------------------------------------------------------------------------
# 2: a page stays inside the weight Linear is known to answer
# --------------------------------------------------------------------------
def _record_weight() -> int:
    """One record's node weight, off the OWN `first:`/`last:` numbers of the
    selection the batched read sends Linear — never restated, so a connection
    widened later raises it here. Since DRE-9554 that is the door's cards
    selection (`door_reads.linear_cards`), not `EPIC_RECORD_GQL`, which is the
    record's shape and is sent by nothing."""
    selection = door_reads._card_selection(reconcile.EPIC_RECORD_COMMENTS, relations=True)
    return sum(int(n) for n in re.findall(r"\b(?:first|last):\s*(\d+)", selection))


def test_a_page_of_records_weighs_no_more_than_the_query_linear_answers():
    weight = _record_weight()
    assert weight > 0
    assert reconcile.EPIC_RECORD_PAGE >= 1
    assert reconcile.EPIC_RECORD_PAGE * weight <= KNOWN_ANSWERED_WEIGHT, (
        f"{reconcile.EPIC_RECORD_PAGE} records a page × {weight} nodes a record = "
        f"{reconcile.EPIC_RECORD_PAGE * weight}, over the {KNOWN_ANSWERED_WEIGHT} "
        "nodes backlog_children is known to be answered at"
    )


def test_the_batched_read_asks_for_that_page_size():
    """The constant is what the read asks for, not a number beside it: no
    cards request of the record names more than `EPIC_RECORD_PAGE` epics,
    and each asks for the record's 250-comment first page."""
    epics = [f"DRE-{950 + n}" for n in range(2 * reconcile.EPIC_RECORD_PAGE + 1)]
    fake = FakeLinear([_epic_with_total(e, 12) for e in epics])
    with patch.object(linear_ops, "gql", side_effect=fake.gql):
        assert sorted(reconcile.epic_records(epics)) == sorted(epics)
    pages = fake.of(_is_record_cards)
    assert [len(v["numbers"]) for _, v in pages] == [
        reconcile.EPIC_RECORD_PAGE, reconcile.EPIC_RECORD_PAGE, 1]


# --------------------------------------------------------------------------
# 3: the growth report reads the record
# --------------------------------------------------------------------------
def test_the_growth_report_reads_no_epic_alone_when_the_batch_answers():
    epics = [f"DRE-{900 + n}" for n in range(5)]
    fake = FakeLinear([_epic_with_total(e, 12) for e in epics])
    assert _growth(fake, epics) == []
    assert fake.single_epic_reads == [], "an epic was read alone for its growth"
    assert fake.count_pages == 0, "a count the first page already answered was re-read"
    # The record's own reads: one cards page, one lane-history read, and one
    # children read per epic (DRE-9554) — nothing for the growth itself.
    assert len(fake.of(_is_record_cards)) == 1 and len(fake.of(_is_record_history)) == 1
    assert len(fake.queries) == 2 + len(epics), [(_norm(q)[:80]) for q, _ in fake.queries]


def test_the_growth_report_reads_nothing_for_epics_already_in_the_pass_record():
    """On a full sweep the close has already read them: the report spends 0."""
    epics = ["DRE-901", "DRE-902"]
    fake = FakeLinear([_epic_with_total(e, 12) for e in epics])
    with patch.object(linear_ops, "gql", side_effect=fake.gql):
        reconcile.epic_records(epics)
    before = len(fake.queries)
    _growth(fake, epics)
    assert len(fake.queries) == before


def test_an_epic_past_its_first_comment_page_costs_only_its_count_pages():
    """The near-cap epic is the one the warning exists for: its count is paged
    (`linear_ops.comment_count`, DRE-3343), and that is ALL it costs."""
    fake = FakeLinear([_epic_with_total("DRE-910", 1_850),
                       _epic_with_total("DRE-911", 12)])
    near = _growth(fake, ["DRE-910", "DRE-911"])
    assert near == [("DRE-910", 1_850)]
    assert fake.single_epic_reads == []
    assert fake.count_pages == math.ceil(1_850 / THREAD_PAGE)
    assert len(fake.queries) == 2 + 2 + fake.count_pages, (
        "the record's reads and the count's own pages, nothing else"
    )


def test_an_epic_the_batch_did_not_answer_is_read_alone_and_says_so(capsys):
    fake = FakeLinear([_epic_with_total("DRE-920", 12), _epic_with_total("DRE-921", 12)],
                      unanswered={"DRE-921"})
    _growth(fake, ["DRE-920", "DRE-921"])
    assert fake.single_epic_reads == ["DRE-921"]
    out = capsys.readouterr().out
    line = f"epic-growth: DRE-921 read alone — {reconcile.epic_record_gap('DRE-921')}"
    assert line in out, out
    assert "DRE-920 read alone" not in out
    # and it is still reported, off the read it made
    assert mid_epic.growth_line("DRE-921", 1, 1) in out


def test_a_batch_that_cannot_be_read_at_all_never_fails_the_growth_report(capsys):
    """A KPI read never fails the sweep (DRE-2739): with the batch gone, every
    epic is read alone, as before this card."""
    fake = FakeLinear([_epic_with_total("DRE-930", 12)])
    with patch.object(reconcile, "epic_records", side_effect=RuntimeError("down")):
        _growth(fake, ["DRE-930"])
    assert fake.single_epic_reads == ["DRE-930"]
    assert "epic-growth: DRE-930 read alone — " in capsys.readouterr().out


# --------------------------------------------------------------------------
# 4: the green light reads the record
# --------------------------------------------------------------------------
class _GreenLightSpy:
    """`mid_epic.last_green_light` itself, called through: what each call was
    handed is recorded, and the answer is the real one."""

    def __init__(self):
        self.calls: list[tuple[str, dict | None]] = []
        self.real = mid_epic.last_green_light

    def __call__(self, ops, epic, *, issue=None):
        self.calls.append((epic, issue))
        return self.real(ops, epic, issue=issue)


class BoardLinear(FakeLinear):
    """The cards `promote_ready` is handed, plus the epic record for each."""

    def __init__(self, cards, **kw):
        self.cards = {c["identifier"]: c for c in cards}
        records = [_record(c["identifier"]) for c in cards]
        super().__init__(records, **kw)


def _promote(fake, candidates, spy) -> None:
    # The slug the borrowed card fixture labels its cards with.
    with patch.object(reconcile, "REPO_SLUG", REPO_LABEL.split(":", 1)[1]), \
            patch.object(linear_ops, "gql", side_effect=fake.gql), \
            patch.object(reconcile.mid_epic, "last_green_light", spy), \
            patch.object(reconcile, "epic_thread", return_value=[]), \
            patch.object(reconcile, "_surface_once"), \
            patch.object(linear_ops, "cmd_comment"), \
            patch.object(linear_ops, "cmd_advance"), \
            patch.object(linear_ops, "add_label"):
        reconcile.promote_ready(0, candidates=candidates)


def test_the_gates_green_light_reads_the_record():
    epic = _epic("DRE-940")
    child = _card("DRE-941", parent=_parent_ref(epic))
    fake = BoardLinear([epic])
    spy = _GreenLightSpy()
    _promote(fake, [child], spy)
    assert ("DRE-940", fake.records["DRE-940"]) in spy.calls, spy.calls
    assert fake.single_epic_reads == []
