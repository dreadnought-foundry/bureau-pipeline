"""One console alert lists every Triage card the repair could not fix (DRE-8649).

`scripts/triage_unrepaired.py` reads the Triage lane once and each card's
whole thread, lists the cards whose newest pipeline-authored `🩹
triage-repair:` receipt is `unfinished` or `unrepairable` — or whose only
receipt is a `started` older than `TRIAGE_REPAIR_RUNNING_HOURS` — and settles
ONE console alert, `triage_repair:fleet:unrepaired`, the way the hold-deadline
alert settles (`hold_deadline.settle`): raise on a list, resolve on a complete
empty read, and call the door not at all on a short empty read.

Every scenario runs over `TriageRepairBoard` — the board the repair's own
tests use — with the real receipt bodies `triage_repair` writes, and the door
stubbed at `pipeline_notice._send`, so the client's own outcome words and its
own `pipeline-notice:` line are the real ones.
"""
from __future__ import annotations

import copy
import json
import re
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import hold  # noqa: E402
import hygiene_triage  # noqa: E402
import linear_ops  # noqa: E402
import notice_writers  # noqa: E402
import pipeline_act  # noqa: E402
import pipeline_notice  # noqa: E402
import proof_reach  # noqa: E402
import triage_repair  # noqa: E402
import triage_unrepaired  # noqa: E402
from triage_repair_fakes import FLEET_USER, PERSON_USER, Comment, TriageRepairBoard  # noqa: E402

KEY = "triage_repair:fleet:unrepaired"
KIND = "pipeline_notice:triage_repair:fleet:unrepaired"
TITLE = "Triage cards the repair could not fix"
SHORT = "Some Triage cards could not be read on this run, so this list may be short."

#: 2026-11-01 14:00 PT (PST, the day DST ends).
NOW = datetime(2026, 11, 1, 22, 0, tzinfo=UTC)
H = timedelta(hours=1)


def _at(when: datetime) -> str:
    return when.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _receipt(body: str) -> str:
    """A receipt as `triage_repair._post` writes it: the body, then the act's
    trailer."""
    return pipeline_act.receipt("triage-repair", body)


def _place(board: TriageRepairBoard, ident: str, *, arrived: datetime,
           comments=(), title: str | None = None) -> None:
    """A card in Triage that arrived at `arrived`, carrying `comments` —
    `(body, posted)` or `(body, posted, user)` — oldest first."""
    card = board.add(ident, title=title or f"the card {ident}")
    card.history = [("Triage", _at(arrived))]
    card.comments = []
    for entry in comments:
        body, posted, user = (*entry, FLEET_USER)[:3]
        card.comments.append(Comment(body, _at(posted), user))


UNREPAIRABLE_WHY = "a red check the fix loop cannot fix holds it"
UNFINISHED_WHAT = "the planner wrote no revised card"
PARK_NOTE = ("🛑 Parked in Triage — the plan critic's bound: three rounds sent the "
             "card back.\n\nWhat the critic found so far:\n1. the files line is wrong")


def _stamp(reason: str, at: str | None, by: str) -> str:
    return hold.stamp_line(reason, at, by)


SHA = "a" * 40


def five_card_board() -> TriageRepairBoard:
    """The acceptance board: one `unrepairable`, one `unfinished`, one
    `rewritten`, one three-hour `started` and one one-hour `started`."""
    board = TriageRepairBoard()
    _place(board, "DRE-101", arrived=NOW - 30 * H, title="a card held on a red check",
           comments=[
               (_stamp("unfixable-check", SHA, ".github/workflows/agent-fix.yml"),
                NOW - 30 * H),
               (_receipt(triage_repair.started_body("the card", bound=False)),
                NOW - 29 * H),
               (_receipt(triage_repair.unrepairable_body(UNREPAIRABLE_WHY)),
                NOW - 29 * H + timedelta(minutes=1)),
           ])
    _place(board, "DRE-102", arrived=NOW - 20 * H, title="a card the planner left half-done",
           comments=[
               (PARK_NOTE, NOW - 20 * H),
               (_receipt(triage_repair.started_body("the card")), NOW - 19 * H),
               (_receipt(triage_repair.unfinished_body(UNFINISHED_WHAT, [])),
                NOW - 18 * H),
           ])
    _place(board, "DRE-103", arrived=NOW - 40 * H, title="a card rewritten and parked again",
           comments=[
               (_receipt(triage_repair.started_body("the card")), NOW - 50 * H),
               (_receipt(triage_repair.rewritten_body(["f"], "1. fixed")), NOW - 49 * H),
               (PARK_NOTE, NOW - 40 * H),
           ])
    _place(board, "DRE-104", arrived=NOW - 3 * H - timedelta(minutes=5),
           title="a card whose repair died",
           comments=[
               (PARK_NOTE, NOW - 3 * H - timedelta(minutes=5)),
               (_receipt(triage_repair.started_body("the card")), NOW - 3 * H),
           ])
    _place(board, "DRE-105", arrived=NOW - 1 * H - timedelta(minutes=5),
           title="a card being repaired now",
           comments=[
               (PARK_NOTE, NOW - 1 * H - timedelta(minutes=5)),
               (_receipt(triage_repair.started_body("the card")), NOW - 1 * H),
           ])
    return board


# ── the door and Linear ─────────────────────────────────────────────────────


class Door:
    """The console door, stubbed at `pipeline_notice._send`: every payload it
    is handed, and the outcomes it answers in turn."""

    def __init__(self, *answers):
        self.payloads: list[dict] = []
        self.answers = list(answers)

    def __call__(self, payload):
        self.payloads.append(payload)
        answer = self.answers.pop(0) if self.answers else "raised"
        if isinstance(answer, Exception):
            raise answer
        return answer


@pytest.fixture
def door(monkeypatch):
    def install(*answers):
        stub = Door(*answers)
        monkeypatch.setattr(pipeline_notice, "_send", stub)
        return stub
    return install


@pytest.fixture
def filed(monkeypatch):
    """Every card the code under test tried to create or find: a fallback
    card would pass through one of these."""
    calls: list = []
    for name in ("create_card", "find_open", "find_open_prefix"):
        monkeypatch.setattr(linear_ops, name,
                            lambda *a, _n=name, **k: calls.append((_n, a, k)))
    return calls


def tagged(out: str) -> list[str]:
    return [ln for ln in out.splitlines() if ln.startswith("triage-unrepaired:")]


def closing(out: str) -> str:
    [line] = [ln for ln in tagged(out) if "card(s) listed" in ln]
    return line


def _with_the_copy(board: TriageRepairBoard):
    """The board's `gql`, plus the read door's Linear copy of a card
    (`door_reads.linear_cards`, DRE-9310) — the read `linear_ops.py
    description` makes of the open fallback card: the board's node for each
    card asked for by number."""
    def gql(query, variables=None, **kw):
        if "number: {in: $numbers}" in query:
            asked = set((variables or {}).get("numbers") or ())
            return {"issues": {"nodes": [
                copy.deepcopy(board._board_node(c)) for c in board.cards.values()
                if int(c.identifier.split("-")[1]) in asked]}}
        return board.gql(query, variables, **kw)
    return gql


def run(board: TriageRepairBoard, now: datetime = NOW) -> int:
    with board.patched(), patch.object(linear_ops, "gql", side_effect=_with_the_copy(board)):
        return triage_unrepaired.run(now=now)


# ── the contract ─────────────────────────────────────────────────────────────


class TestTheContract:
    def test_the_key_the_kind_the_title_and_the_tag(self):
        assert triage_unrepaired.NOTICE == KEY
        assert triage_unrepaired.KIND == KIND
        assert triage_unrepaired.TITLE == TITLE
        assert triage_unrepaired.SEVERITY == "WARN"
        assert triage_unrepaired.TAG == "triage-unrepaired:"
        assert triage_unrepaired.SHORT_READ_LINE == SHORT

    def test_the_title_carries_no_count_and_no_date(self):
        assert not re.search(r"\d", TITLE)

    def test_it_reads_the_receipt_opener_and_outcome_words_dre_8647_writes(self):
        assert triage_repair.RECEIPT_KEY == "🩹 triage-repair:"
        assert set(triage_unrepaired.LISTED_OUTCOMES) == {"unfinished", "unrepairable"}
        assert triage_unrepaired.RUNNING_HOURS == hygiene_triage.TRIAGE_REPAIR_RUNNING_HOURS


def dre_8606_card_rule(kind: str) -> str | None:
    """DRE-8606's card rule: the last `:`-separated segment of an alert's
    kind is its card when it matches `^DRE-\\d+$`."""
    last = kind.split(":")[-1]
    return last if re.fullmatch(r"DRE-\d+", last) else None


class TestItsKindNamesNoCard:
    def test_the_card_rule_reads_a_card_off_a_kind_that_names_one(self):
        assert dre_8606_card_rule("pipeline_notice:hold:fleet:DRE-12") == "DRE-12"

    def test_the_card_rule_reads_no_card_off_this_alert(self):
        assert dre_8606_card_rule(triage_unrepaired.KIND) is None
        assert dre_8606_card_rule(KIND) is None


# ── one run over the acceptance board ────────────────────────────────────────


class TestOneRun:
    def test_it_raises_the_one_key_at_warn_listing_three_oldest_first(
            self, door, filed, capsys):
        d = door("raised")
        board = five_card_board()
        assert run(board) == 0
        [payload] = d.payloads
        assert payload["action"] == "raise"
        assert payload["notice"] == KEY
        assert payload["severity"] == "WARN"
        assert payload["title"] == TITLE
        lines = payload["body"].splitlines()
        assert [ln.split(" — ", 1)[0] for ln in lines] == ["DRE-101", "DRE-102", "DRE-104"]
        assert filed == []

    def test_each_line_carries_its_four_facts(self, door, capsys):
        d = door("raised")
        run(five_card_board())
        first, second, third = d.payloads[0]["body"].splitlines()
        # the card's identifier and title
        assert first.startswith("DRE-101 — a card held on a red check — ")
        assert second.startswith("DRE-102 — a card the planner left half-done — ")
        assert third.startswith("DRE-104 — a card whose repair died — ")
        # why it was parked: the hold reason, else the park note's first line
        assert "parked: held unfixable-check" in first
        assert ("parked: 🛑 Parked in Triage — the plan critic's bound: three rounds "
                "sent the card back.") in second
        # what the repair tried: its newest receipt's first line
        assert f"repair: 🩹 triage-repair: unrepairable — {UNREPAIRABLE_WHY}" in first
        assert f"repair: 🩹 triage-repair: unfinished — {UNFINISHED_WHAT}." in second
        assert "repair: 🩹 triage-repair: started — this card was parked" in third
        # how long it has been in Triage
        assert first.endswith("in Triage 30 hours, since 2026-10-31 09:00 PT")
        assert second.endswith("in Triage 20 hours, since 2026-10-31 19:00 PT")
        assert third.endswith("in Triage 3 hours, since 2026-11-01 10:55 PT")

    def test_it_prints_one_line_per_card_then_the_closing_line(self, door, capsys):
        door("raised")
        run(five_card_board())
        out = capsys.readouterr().out
        assert tagged(out) == [
            "triage-unrepaired: DRE-101 unrepairable in Triage since 2026-10-31 09:00 PT",
            "triage-unrepaired: DRE-102 unfinished in Triage since 2026-10-31 19:00 PT",
            "triage-unrepaired: DRE-104 started in Triage since 2026-11-01 10:55 PT",
            "triage-unrepaired: 3 card(s) listed · complete=yes · outcome=raised",
        ]

    def test_the_clients_own_line_follows_the_closing_line(self, door, capsys):
        door("raised")
        run(five_card_board())
        lines = capsys.readouterr().out.splitlines()
        at = lines.index("triage-unrepaired: 3 card(s) listed · complete=yes · outcome=raised")
        assert lines[at + 1] == f"pipeline-notice: raised kind={KIND}"

    def test_it_reads_the_lane_once_and_every_thread_whole(self, door):
        door("raised")
        board = five_card_board()
        run(board)
        assert [r for r in board.reads if r[0] == "board"] == [("board", "Triage", False)]
        threads = [(ident, whole) for reader, ident, whole in board.reads
                   if reader == "comment_records"]
        assert sorted(threads) == [(f"DRE-10{n}", True) for n in range(1, 6)]

    def test_it_writes_nothing_to_linear(self, door):
        door("raised")
        board = five_card_board()
        run(board)
        assert board.events == []


class TestWhatIsListed:
    def _listed(self, board, door, now=NOW):
        d = door("raised")
        run(board, now)
        if not d.payloads or d.payloads[0]["action"] != "raise":
            return []
        return [ln.split(" — ", 1)[0] for ln in d.payloads[0]["body"].splitlines()]

    def test_a_started_receipt_turns_listed_at_the_running_bound(self, door):
        board = TriageRepairBoard()
        _place(board, "DRE-201", arrived=NOW - 5 * H, comments=[
            (_receipt(triage_repair.started_body("x")), NOW - 2 * H)])
        assert self._listed(board, door) == ["DRE-201"]
        assert self._listed(board, door, NOW - timedelta(minutes=1)) == []

    def test_a_receipt_from_anyone_else_counts_for_nothing(self, door):
        board = TriageRepairBoard()
        _place(board, "DRE-202", arrived=NOW - 5 * H, comments=[
            (_receipt(triage_repair.unrepairable_body("forged")), NOW - 4 * H, PERSON_USER)])
        assert self._listed(board, door) == []

    def test_the_newest_receipt_decides(self, door):
        board = TriageRepairBoard()
        _place(board, "DRE-203", arrived=NOW - 5 * H, comments=[
            (_receipt(triage_repair.started_body("x")), NOW - 4 * H),
            (_receipt(triage_repair.rewritten_body(["f"], "1. a")), NOW - 3 * H),
        ])
        _place(board, "DRE-204", arrived=NOW - 5 * H, comments=[
            (_receipt(triage_repair.started_body("x")), NOW - 4 * H),
            (_receipt(triage_repair.asked_body(False)), NOW - 3 * H),
        ])
        assert self._listed(board, door) == []

    def test_a_card_never_repaired_is_not_listed(self, door):
        board = TriageRepairBoard()
        _place(board, "DRE-205", arrived=NOW - 50 * H, comments=[(PARK_NOTE, NOW - 50 * H)])
        assert self._listed(board, door) == []

    def test_a_card_out_of_triage_is_not_read(self, door):
        board = five_card_board()
        board.move("DRE-101", "Planning")
        assert self._listed(board, door) == ["DRE-102", "DRE-104"]


# ── run after run ───────────────────────────────────────────────────────────


class TestRunAfterRun:
    def test_a_second_run_repeats_the_same_key_and_adds_a_new_card(self, door, capsys):
        d = door("raised", "repeat")
        board = five_card_board()
        run(board)
        capsys.readouterr()
        board.cards["DRE-105"].comments.append(Comment(
            _receipt(triage_repair.unrepairable_body("nothing a rewrite changes")),
            _at(NOW + 5 * H / 60), FLEET_USER))
        assert run(board, NOW + 15 * H / 60) == 0
        assert [p["notice"] for p in d.payloads] == [KEY, KEY]
        assert all(p["action"] == "raise" for p in d.payloads)
        second = [ln.split(" — ", 1)[0] for ln in d.payloads[1]["body"].splitlines()]
        assert second == ["DRE-101", "DRE-102", "DRE-104", "DRE-105"]
        out = capsys.readouterr().out
        assert ("triage-unrepaired: DRE-105 unrepairable in Triage since "
                "2026-11-01 12:55 PT") in tagged(out)
        assert closing(out) == ("triage-unrepaired: 4 card(s) listed · complete=yes · "
                                "outcome=repeat")
        assert f"pipeline-notice: repeat kind={KIND}" in out.splitlines()


class TestNothingListed:
    def _clean_board(self):
        board = TriageRepairBoard()
        _place(board, "DRE-301", arrived=NOW - 5 * H, comments=[(PARK_NOTE, NOW - 5 * H)])
        return board

    @pytest.mark.parametrize("answer", ["resolved", "not-open"])
    def test_a_complete_run_resolves_the_key(self, door, capsys, answer):
        d = door(answer)
        assert run(self._clean_board()) == 0
        assert d.payloads == [{"action": "resolve", "notice": KEY}]
        out = capsys.readouterr().out
        assert closing(out) == (f"triage-unrepaired: 0 card(s) listed · complete=yes · "
                                f"outcome={answer}")
        assert f"pipeline-notice: {answer} kind={KIND}" in out.splitlines()

    def test_an_empty_triage_lane_is_a_complete_read(self, door, capsys):
        d = door("not-open")
        run(TriageRepairBoard())
        assert d.payloads == [{"action": "resolve", "notice": KEY}]

    def test_an_incomplete_run_calls_no_door(self, door, capsys, monkeypatch):
        d = door()
        for name in ("raise_notice", "resolve_notice"):
            monkeypatch.setattr(pipeline_notice, name,
                                lambda *a, **k: pytest.fail("the door was called"))
        board = self._clean_board()
        _place(board, "DRE-302", arrived=NOW - 5 * H)
        _unreadable(board, "DRE-302")
        assert run(board) == 0
        assert d.payloads == []
        out = capsys.readouterr().out
        assert closing(out) == ("triage-unrepaired: 0 card(s) listed · complete=no · "
                                "outcome=unread")
        assert not [ln for ln in out.splitlines() if ln.startswith("pipeline-notice:")]

    def test_a_board_that_cannot_be_read_calls_no_door(self, door, capsys, monkeypatch):
        d = door()
        board = self._clean_board()

        def down(*a, **k):
            raise linear_ops.LinearError("Linear is down")
        monkeypatch.setattr(board, "gql_paged", down)
        assert run(board) == 1
        assert d.payloads == []
        assert closing(capsys.readouterr().out) == (
            "triage-unrepaired: 0 card(s) listed · complete=no · outcome=unread")


def _unreadable(board: TriageRepairBoard, ident: str) -> None:
    """`ident`'s thread read fails; every other card's reads as before."""
    real = board.comment_records

    def records(identifier, *, whole_thread=False):
        if identifier == ident:
            raise linear_ops.LinearError("the thread read timed out")
        return real(identifier, whole_thread=whole_thread)
    board.comment_records = records


class TestAShortRead:
    def test_a_short_read_that_lists_a_card_raises_ending_in_the_short_line(
            self, door, capsys):
        d = door("raised")
        board = five_card_board()
        _unreadable(board, "DRE-105")
        run(board)
        [payload] = d.payloads
        assert payload["action"] == "raise"
        lines = payload["body"].splitlines()
        assert lines[-1] == SHORT
        assert [ln.split(" — ", 1)[0] for ln in lines[:-1]] == ["DRE-101", "DRE-102", "DRE-104"]
        assert closing(capsys.readouterr().out) == (
            "triage-unrepaired: 3 card(s) listed · complete=no · outcome=raised")

    def test_a_complete_read_carries_no_short_line(self, door):
        d = door("raised")
        run(five_card_board())
        assert SHORT not in d.payloads[0]["body"]


# ── the door down ────────────────────────────────────────────────────────────

#: The door's answer on every run from 2026-11-22 to 2026-12-01 (DRE-9460).
REFUSED = pipeline_notice.DoorMissed(
    "http-403", '{"error":{"code":"WORKFLOW_REFUSED","message":"This workflow '
    'may not raise console notices."}}')
LABELS = ["repo:bureau-pipeline", "agent:ops", "no-code"]


class Filing:
    """`linear_ops.find_open` and `create_card` over the board: a card the
    fallback creates lands on the board in its lane, so the next run's search
    finds it, and its description and thread read off the board. Comments go
    through the board's own `cmd_comment`."""

    def __init__(self, board: TriageRepairBoard):
        self.board = board
        self.searches: list[str] = []
        self.created: list[dict] = []

    def find_open(self, title):
        self.searches.append(title)
        return next((c.identifier for c in self.board.cards.values()
                     if c.title == title and c.lane not in ("Done", "Canceled")), None)

    def create_card(self, title, description, *, repo_slug, labels=(), lane="Planning"):
        ident = f"DRE-{9500 + len(self.created)}"
        self.created.append({"identifier": ident, "title": title,
                             "description": description, "repo_slug": repo_slug,
                             "labels": list(labels), "lane": lane})
        card = self.board.add(ident, lane=lane, labels=tuple(labels),
                              description=description, title=title)
        card.comments = []
        return {"identifier": ident, "url": f"https://linear.app/x/{ident}"}

    def comments(self, ident: str) -> list[str]:
        return [body for kind, card, body in self.board.events
                if kind == "comment" and card == ident]


@pytest.fixture
def filing(monkeypatch):
    def install(board):
        fake = Filing(board)
        monkeypatch.setattr(linear_ops, "find_open", fake.find_open)
        monkeypatch.setattr(linear_ops, "create_card", fake.create_card)
        return fake
    return install


def _listed_lines(text: str) -> list[str]:
    return [ln.split(" — ", 1)[0] for ln in text.splitlines()
            if re.match(r"^DRE-\d+ — ", ln)]


class TestTheDoorRefuses:
    """The door refused every raise from 2026-11-22 to 2026-12-01, and the
    alert reached nobody (DRE-9460). A refused raise now files ONE card for
    the operator, and comments on it only when the list changes."""

    def test_a_refused_raise_files_one_card_for_the_operator(
            self, door, filing, capsys):
        # The body the console alert carries when the door takes it.
        taken = door("raised")
        run(five_card_board())
        alert = taken.payloads[0]["body"]
        capsys.readouterr()

        door(REFUSED)
        board = five_card_board()
        fake = filing(board)
        assert run(board) == 0
        [card] = fake.created
        assert card["title"] == TITLE
        assert card["lane"] == pipeline_notice.DEFAULT_LANE
        assert card["labels"] == LABELS
        assert card["repo_slug"] == "bureau-pipeline"
        assert fake.searches == [TITLE]
        # the same per-card lines the console alert would have carried
        assert card["description"].startswith(alert + "\n\n")
        assert _listed_lines(card["description"]) == ["DRE-101", "DRE-102", "DRE-104"]
        assert "WORKFLOW_REFUSED" in card["description"]
        out = capsys.readouterr().out
        assert closing(out) == ("triage-unrepaired: 3 card(s) listed · complete=yes · "
                                "outcome=fallback-card")
        assert (f"pipeline-notice: fallback-card http-403 kind={KIND} card=DRE-9500"
                in out.splitlines())

    @pytest.mark.parametrize("missed", [
        pipeline_notice.DoorMissed("unreachable", "connection refused"),
        pipeline_notice.DoorMissed("no-token", "no ACTIONS_ID_TOKEN_REQUEST_URL"),
        pipeline_notice.DoorMissed("no-url", "BUREAU_READ_URL is not set"),
    ])
    def test_a_door_that_cannot_be_reached_files_the_same_card(
            self, door, filing, capsys, missed):
        door(missed)
        board = five_card_board()
        fake = filing(board)
        run(board)
        assert [c["title"] for c in fake.created] == [TITLE]
        assert closing(capsys.readouterr().out).endswith("outcome=fallback-card")

    def test_an_unchanged_list_posts_nothing(self, door, filing, capsys):
        door(REFUSED, REFUSED, REFUSED)
        board = five_card_board()
        fake = filing(board)
        run(board)
        capsys.readouterr()
        # The second run reads the card's description: the same three cards.
        assert run(board, NOW + 15 * H / 60) == 0
        assert len(fake.created) == 1
        assert fake.comments("DRE-9500") == []
        out = capsys.readouterr().out
        assert closing(out) == ("triage-unrepaired: 3 card(s) listed · complete=yes · "
                                "outcome=fallback-unchanged")
        assert (f"pipeline-notice: fallback-unchanged http-403 kind={KIND} card=DRE-9500"
                in out.splitlines())
        # The clock moved; the cards did not. Still nothing on a third run.
        run(board, NOW + 45 * H / 60)
        assert fake.comments("DRE-9500") == [] and len(fake.created) == 1

    def test_a_card_added_to_the_list_posts_one_comment(self, door, filing, capsys):
        door(REFUSED, REFUSED, REFUSED)
        board = five_card_board()
        fake = filing(board)
        run(board)
        board.cards["DRE-105"].comments.append(Comment(
            _receipt(triage_repair.unrepairable_body("nothing a rewrite changes")),
            _at(NOW + 5 * H / 60), FLEET_USER))
        capsys.readouterr()
        run(board, NOW + 15 * H / 60)
        [comment] = fake.comments("DRE-9500")
        assert _listed_lines(comment) == ["DRE-101", "DRE-102", "DRE-104", "DRE-105"]
        assert closing(capsys.readouterr().out).endswith("outcome=fallback-card")
        # The comment is now the newest entry, and it names the same four.
        run(board, NOW + 30 * H / 60)
        assert len(fake.comments("DRE-9500")) == 1
        assert len(fake.created) == 1

    def test_a_card_gone_from_the_list_posts_one_comment(self, door, filing, capsys):
        door(REFUSED, REFUSED, REFUSED)
        board = five_card_board()
        fake = filing(board)
        run(board)
        board.move("DRE-102", "Planning")
        run(board, NOW + 15 * H / 60)
        [comment] = fake.comments("DRE-9500")
        assert _listed_lines(comment) == ["DRE-101", "DRE-104"]
        run(board, NOW + 30 * H / 60)
        assert len(fake.comments("DRE-9500")) == 1

    def test_only_the_pipelines_own_list_is_read_off_the_card(self, door, filing):
        """A comment carrying no door note — a person's, or a pipeline one
        that is not this list (a routing verdict) — names no list, and the
        description still decides. The authorship half of the guard is
        `test_a_persons_comment_carrying_the_list_is_not_read`."""
        door(REFUSED, REFUSED)
        board = five_card_board()
        fake = filing(board)
        run(board)
        fallback = board.cards["DRE-9500"]
        fallback.comments.append(Comment("DRE-101 — only this one", _at(NOW), PERSON_USER))
        fallback.comments.append(Comment(
            "🧭 routing-verdict: OPERATOR — DRE-777 — not a list", _at(NOW), FLEET_USER))
        run(board, NOW + 15 * H / 60)
        assert fake.comments("DRE-9500") == []

    def test_the_newest_of_two_lists_decides(self, door, filing, capsys):
        """Two changes leave two lists on the card. The newest names this
        run's cards, the older one does not: nothing is posted. Read oldest
        first, the card would be commented on every 15 minutes."""
        door(REFUSED, REFUSED, REFUSED, REFUSED)
        board = five_card_board()
        fake = filing(board)
        run(board)
        board.move("DRE-104", "Planning")
        run(board, NOW + 15 * H / 60)
        board.cards["DRE-105"].comments.append(Comment(
            _receipt(triage_repair.unrepairable_body("nothing a rewrite changes")),
            _at(NOW + 20 * H / 60), FLEET_USER))
        run(board, NOW + 30 * H / 60)
        older, newer = fake.comments("DRE-9500")
        assert _listed_lines(older) == ["DRE-101", "DRE-102"]
        assert _listed_lines(newer) == ["DRE-101", "DRE-102", "DRE-105"]
        capsys.readouterr()
        run(board, NOW + 45 * H / 60)
        assert len(fake.comments("DRE-9500")) == 2
        assert closing(capsys.readouterr().out).endswith("outcome=fallback-unchanged")

    def test_a_persons_comment_carrying_the_list_is_not_read(self, door, filing):
        """A comment from anyone outside the fleet that carries the door note
        and names exactly this run's cards does not stand for the pipeline's
        list: the card is still commented on when its list changes."""
        door(REFUSED, REFUSED)
        board = five_card_board()
        fake = filing(board)
        run(board)
        board.move("DRE-102", "Planning")
        forged = (f"DRE-101 — a — b\nDRE-104 — c — d\n\n"
                  f"{pipeline_notice.DOOR_NOTE}http-403)._")
        assert triage_unrepaired.named(forged) == {"DRE-101", "DRE-104"}
        board.cards["DRE-9500"].comments.append(Comment(forged, _at(NOW), PERSON_USER))
        run(board, NOW + 15 * H / 60)
        [comment] = fake.comments("DRE-9500")
        assert _listed_lines(comment) == ["DRE-101", "DRE-104"]

    def test_a_card_that_cannot_be_read_is_commented_on(
            self, door, filing, capsys, monkeypatch):
        door(REFUSED, REFUSED)
        board = five_card_board()
        fake = filing(board)
        run(board)
        real = board.comment_records

        def records(identifier, *, whole_thread=False):
            if identifier == "DRE-9500":
                raise linear_ops.LinearError("the thread read timed out")
            return real(identifier, whole_thread=whole_thread)
        board.comment_records = records
        run(board, NOW + 15 * H / 60)
        assert len(fake.comments("DRE-9500")) == 1

    def test_a_failed_search_files_nothing_and_is_lost(self, door, capsys, monkeypatch):
        door(REFUSED)

        def down(title):
            raise linear_ops.LinearError("search answered 500")
        monkeypatch.setattr(linear_ops, "find_open", down)
        monkeypatch.setattr(linear_ops, "create_card",
                            lambda *a, **k: pytest.fail("a card was filed"))
        board = five_card_board()
        run(board)
        assert board.events == []
        out = capsys.readouterr().out
        assert closing(out).endswith("outcome=lost")
        assert f"pipeline-notice: lost search-failed kind={KIND}" in out.splitlines()

    def test_the_raise_is_handed_the_operators_fallback(self, monkeypatch):
        calls = []
        monkeypatch.setattr(pipeline_notice, "raise_notice",
                            lambda key, **kw: calls.append((key, kw)) or "raised")
        run(five_card_board())
        [(key, kw)] = calls
        assert key == KEY
        fallback = kw["fallback"]
        assert fallback.title == TITLE
        assert fallback.lane == pipeline_notice.DEFAULT_LANE
        assert list(fallback.labels) == LABELS
        assert fallback.dedupe_prefix is None
        assert callable(fallback.unchanged)

    def test_a_refused_resolve_is_named_and_files_nothing(self, door, filed, capsys):
        door(pipeline_notice.DoorMissed("http-503", "down"))
        board = TriageRepairBoard()
        run(board)
        assert closing(capsys.readouterr().out).endswith("outcome=resolve-refused")
        assert filed == []

    def test_a_client_that_throws_never_throws_out_of_the_run(self, monkeypatch, capsys):
        def boom(*a, **k):
            raise RuntimeError("the client itself broke")
        monkeypatch.setattr(pipeline_notice, "raise_notice", boom)
        assert run(five_card_board()) == 0
        assert closing(capsys.readouterr().out).endswith("outcome=lost")


class TestTheDoorsOwnPathsFileNothing:
    """The door's own answers are unchanged, and none of them files, searches
    for or comments on a fallback card."""

    @pytest.mark.parametrize("answer", ["raised", "repeat"])
    def test_a_raise_the_door_takes_files_nothing(self, door, filed, capsys, answer):
        door(answer)
        board = five_card_board()
        run(board)
        assert filed == []
        assert board.events == []
        assert closing(capsys.readouterr().out).endswith(f"outcome={answer}")

    def test_a_complete_read_listing_nothing_resolves_and_files_nothing(
            self, door, filed, capsys):
        d = door("resolved")
        board = TriageRepairBoard()
        _place(board, "DRE-301", arrived=NOW - 5 * H, comments=[(PARK_NOTE, NOW - 5 * H)])
        run(board)
        assert d.payloads == [{"action": "resolve", "notice": KEY}]
        assert filed == []
        assert board.events == []

    def test_a_short_read_listing_nothing_calls_no_door_and_files_nothing(
            self, door, filed, capsys):
        d = door()
        board = TriageRepairBoard()
        _place(board, "DRE-302", arrived=NOW - 5 * H)
        _unreadable(board, "DRE-302")
        run(board)
        assert d.payloads == []
        assert filed == []
        assert closing(capsys.readouterr().out).endswith("outcome=unread")


# ── DRE-9279: a fix-dispute card the repair gave up on ───────────────────────


def _fix_dispute_why() -> str:
    table = json.loads((ROOT / "config" / "triage-repair.json").read_text(encoding="utf-8"))
    [row] = [r for r in table["rows"] if r["marker"].get("hold") == "fix-dispute"]
    assert row["repair"] == "none"
    return row["why"]


class TestTheFixDisputeCard:
    """DRE-9279: held `fix-dispute` by agent-fix.yml's Report step at
    2026-11-22 11:43 AM PT, taken by the repair at 1:51 PM PT, answered
    `unrepairable` at once — and then listed on every run while the door
    refused, reaching nobody until the CEO's decision on 2026-11-30."""

    ARRIVED = datetime(2026, 11, 22, 19, 43, tzinfo=UTC)   # 11:43 AM PT
    TAKEN = datetime(2026, 11, 22, 21, 51, tzinfo=UTC)     # 1:51 PM PT
    LATER = datetime(2026, 11, 23, 16, 0, tzinfo=UTC)

    def _board(self) -> TriageRepairBoard:
        board = TriageRepairBoard()
        _place(board, "DRE-9279", arrived=self.ARRIVED,
               title="deltasolv: the fix agent disagreed with the reviewer",
               comments=[
                   (_stamp("fix-dispute", SHA, ".github/workflows/agent-fix.yml"),
                    self.ARRIVED),
                   (_receipt(triage_repair.started_body("the card", bound=False)),
                    self.TAKEN),
                   (_receipt(triage_repair.unrepairable_body(_fix_dispute_why())),
                    self.TAKEN + timedelta(minutes=1)),
               ])
        return board

    def test_it_is_listed(self, door, capsys):
        d = door("raised")
        run(self._board(), self.LATER)
        [line] = d.payloads[0]["body"].splitlines()
        assert line.startswith("DRE-9279 — deltasolv: the fix agent disagreed with the "
                               "reviewer — parked: held fix-dispute — repair: 🩹 "
                               "triage-repair: unrepairable — ")
        assert ("triage-unrepaired: DRE-9279 unrepairable in Triage since "
                "2026-11-22 11:43 PT") in tagged(capsys.readouterr().out)

    def test_with_the_door_refusing_it_reaches_the_fallback_card(
            self, door, filing, capsys):
        door(REFUSED)
        board = self._board()
        fake = filing(board)
        run(board, self.LATER)
        [card] = fake.created
        assert card["title"] == TITLE and card["labels"] == LABELS
        assert _listed_lines(card["description"]) == ["DRE-9279"]
        assert "parked: held fix-dispute" in card["description"]
        assert "triage-repair: unrepairable" in card["description"]
        assert closing(capsys.readouterr().out) == (
            "triage-unrepaired: 1 card(s) listed · complete=yes · outcome=fallback-card")


# ── the declarations ─────────────────────────────────────────────────────────


NOTICE_WRITERS_REASON = (
    "a new notice (DRE-8609) — closed by the writer on the first complete Triage "
    "Repair run that lists no card; since DRE-9460 a raise the console door does not "
    "take files one fallback card, `Triage cards the repair could not fix`, in "
    "Planning for the operator (`agent:ops`, `no-code`), commented on only when its "
    "list of cards changes, because the door refused every raise from 2026-11-22 to "
    "2026-12-01 and the list reached nobody")


class TestTheDeclarations:
    def test_every_outcome_word_is_declared_in_proof_reach(self):
        doc = json.loads((ROOT / "config" / "proof-reach.json").read_text(encoding="utf-8"))
        [row] = [e for e in doc["log_lines"] if e["tag"] == "triage-unrepaired:"]
        words = triage_unrepaired.OUTCOME_WORDS
        assert set(pipeline_notice.OUTCOMES) <= set(words)
        assert {"fallback-card", "fallback-unchanged", "lost", "resolve-refused",
                "unread"} <= set(words)
        for word in words:
            assert f"`{word}`" in row["when"], word

    def test_the_module_says_when_it_files_a_fallback_card(self):
        doc = triage_unrepaired.__doc__
        flat = " ".join(doc.split())
        assert "files no fallback card" not in flat
        assert "It files no fallback" not in flat
        assert "2026-11-22" in flat and "2026-12-01" in flat
        assert "WORKFLOW_REFUSED" in flat

    def test_the_notice_writers_row(self):
        rows = {r["id"]: r for r in notice_writers.load()}
        assert rows["triage-unrepaired"] == {
            "id": "triage-unrepaired",
            "repo": "bureau-pipeline",
            "file": "scripts/triage_unrepaired.py",
            "title": TITLE,
            "disposition": "notice",
            "notice_key": KEY,
            "reason": NOTICE_WRITERS_REASON,
        }

    def test_notice_writers_check_passes(self):
        done = subprocess.run([sys.executable, str(ROOT / "scripts" / "notice_writers.py"),
                               "check"], capture_output=True, text=True)
        assert done.returncode == 0, done.stdout + done.stderr

    def test_notice_writers_reads_it_as_repointed(self, capsys):
        notice_writers.report(None)
        assert "notice-writers: triage-unrepaired repointed" in capsys.readouterr().out

    def test_proof_reach_declares_the_log_tag(self):
        doc = json.loads((ROOT / "config" / "proof-reach.json").read_text(encoding="utf-8"))
        [row] = [e for e in doc["log_lines"] if e["tag"] == "triage-unrepaired:"]
        assert row["printed_by"] == "scripts/triage_unrepaired.py"
        assert row["constant"] == "TAG"
        assert proof_reach._log_line_problems(ROOT, row) == []


# ── every copy read is named, in mode `on` (DRE-9565) ───────────────────────
#
# This step's copy reads are all `card_via_door`'s callers in `linear_ops`:
# `_fetch_thread` (`comment_records(…, whole_thread=True)`, for each listed
# card and for the open fallback card), `cmd_description` (the fallback card's
# list) and `_comment_target` (a comment on it). A `linear-hold` read the copy
# under no `read-fallback:` line until DRE-9565; now each read is named once,
# before its first request. A whole thread past one page is ONE named read the
# comment pager sends more than one request for, and is left as it is.

import contextlib  # noqa: E402

import bureau_read  # noqa: E402
from bureau_read_fakes import FakeDoor, FakeIssuer, card as door_card, door_env  # noqa: E402

_DOOR_ENVS = ("BUREAU_READ", "BUREAU_READ_URL", "BUREAU_READ_AUDIENCE", "BUREAU_PIPELINE_REF",
              "ACTIONS_ID_TOKEN_REQUEST_URL", "ACTIONS_ID_TOKEN_REQUEST_TOKEN",
              "BUREAU_READ_TOKEN_BROKER", "BUREAU_READ_TOKEN_BROKER_SECRET",
              "GITHUB_REPOSITORY", "GITHUB_EVENT_NAME", "GITHUB_HEAD_REF",
              "BUREAU_READ_CARD_MAX_AGE", "BUREAU_READ_CARD_SEEN_AFTER",
              "BUREAU_READ_LINES_FILE")
_REQUEST = "fake-linear: request"
_FALLBACK_CARD = "DRE-950"


@contextlib.contextmanager
def _door_on(monkeypatch):
    for name in _DOOR_ENVS:
        monkeypatch.delenv(name, raising=False)
    bureau_read.reset_for_tests()
    linear_ops._reset_budget_state()
    linear_ops.reset_pass_cache()
    world = {_FALLBACK_CARD: door_card(_FALLBACK_CARD, "Todo")}
    try:
        with FakeIssuer() as issuer, FakeDoor(world) as door:
            for key, value in door_env(door_url=door.url, issuer=issuer).items():
                monkeypatch.setenv(key, value)
            # The step opts in, as Triage Repair's `unrepaired` step does.
            monkeypatch.setenv(linear_ops.CARD_MAX_AGE_ENV, "300")
            yield door
    finally:
        bureau_read.reset_for_tests()


class _Copy:
    """The open fallback card as the door's copy reads it: `size` comments,
    none of them the client's door note, a hundred to the card's page and the
    rest on one older page, and a description that lists two cards."""

    def __init__(self, monkeypatch, size: int):
        self.sent: list = []
        self.thread = [{"body": f"an operator's note {i}", "createdAt": _at(NOW),
                        "user": {"id": PERSON_USER}} for i in range(size - 1, -1, -1)]
        monkeypatch.setattr(linear_ops, "gql", self.gql)

    def gql(self, query, variables=None, **_kw):
        variables = dict(variables or {})
        if "viewer" in query and "issue" not in query:
            return {"viewer": {"id": FLEET_USER}}
        self.sent.append(variables)
        print(_REQUEST, file=sys.stderr, flush=True)
        if "numbers" in variables:
            return {"issues": {"nodes": [{
                "id": "uuid-fallback", "identifier": _FALLBACK_CARD,
                "description": "DRE-7 — one card\nDRE-8 — another card\n",
                "comments": {"pageInfo": {"hasNextPage": len(self.thread) > 100,
                                          "endCursor": "c100"},
                             "nodes": self.thread[:100]}}]}}
        assert variables.get("after") == "c100", variables
        return {"issue": {"comments": {"pageInfo": {"hasNextPage": False, "endCursor": None},
                                       "nodes": self.thread[100:]}}}


def _order(err: str) -> list[str]:
    """`line` and `request`, in the order the run said them."""
    return ["line" if ln.startswith(bureau_read.FALLBACK_TAG) else "request"
            for ln in err.splitlines()
            if ln.startswith(bureau_read.FALLBACK_TAG) or ln == _REQUEST]


def _fallbacks(err: str) -> list[str]:
    return [ln for ln in err.splitlines() if ln.startswith(bureau_read.FALLBACK_TAG)]


class TestEveryCopyReadIsNamed:
    def test_a_skip_names_each_copy_read_before_its_request(self, monkeypatch, capsys):
        """`listed_on` reads the fallback card's whole thread, then its
        description: two copy reads under a `linear-hold`, two lines, each
        said before its read's request."""
        copy_ = _Copy(monkeypatch, size=3)
        with _door_on(monkeypatch) as door:
            door.routes["/cards"] = door.unknown(bureau_read.LINEAR_HOLD)
            assert triage_unrepaired.listed_on(_FALLBACK_CARD) == frozenset({"DRE-7", "DRE-8"})
        err = capsys.readouterr().err
        assert len(copy_.sent) == 2
        assert _order(err) == ["line", "request", "line", "request"]
        assert all(ln.endswith(" read=cards reason=linear-hold") for ln in _fallbacks(err))

    def test_a_comment_target_skip_is_named_before_its_request(self, monkeypatch, capsys):
        copy_ = _Copy(monkeypatch, size=1)
        with _door_on(monkeypatch) as door:
            door.routes["/cards"] = door.unknown(bureau_read.LINEAR_HOLD)
            assert linear_ops._comment_target(_FALLBACK_CARD) == "uuid-fallback"
        err = capsys.readouterr().err
        assert len(copy_.sent) == 1
        assert _order(err) == ["line", "request"]

    def test_a_whole_thread_past_one_page_is_one_line_for_two_requests(
            self, monkeypatch, capsys):
        """One named read the comment pager in `door_reads.linear_cards` sends
        twice: the card with its newest hundred, then the older page. One
        line, said before the first of the two; the description's read after
        it is a read of its own, with its own line."""
        copy_ = _Copy(monkeypatch, size=130)
        with _door_on(monkeypatch) as door:
            door.routes["/cards"] = door.unknown("reread-pending")
            assert triage_unrepaired.listed_on(_FALLBACK_CARD) == frozenset({"DRE-7", "DRE-8"})
        err = capsys.readouterr().err
        assert len(copy_.sent) == 3
        assert _order(err) == ["line", "request", "request", "line", "request"]
        assert all(ln.endswith(" read=cards reason=reread-pending") for ln in _fallbacks(err))
