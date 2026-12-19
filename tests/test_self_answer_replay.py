"""The self-answer's window replay (DRE-10082, epic DRE-9959).

`replay --post` runs the act's own `decide` over every build agent's
escalation the CEO answered through the console inside
`config/delegated-acts.json`'s window, and posts one `self-answer-replay`
comment on `post_on`, at most once per fingerprint. It reads cheapest
first and stops as early: the fingerprint, then the window's cards, then
their lane histories, then the whole threads of the cards that sat in
Green Light in the window, and no more. Every read is recorded here.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")

import admission  # noqa: E402
import delegated_acts  # noqa: E402
import door_reads  # noqa: E402
import epic_initiative  # noqa: E402
import green_light_reply  # noqa: E402
import linear_ops  # noqa: E402
import mandate  # noqa: E402
import pipeline_act  # noqa: E402
import self_answer  # noqa: E402
import spoken_thread  # noqa: E402
from test_self_answer import (  # noqa: E402
    ESCALATION, LABEL, ME, PRESS, _PassingVerifier, ceo_answer, iso, question)

UTC = timezone.utc
POST_ON = delegated_acts.config()["post_on"]
NOT_JUDGED = "marked-reversible: not judged — the mark did not exist in the window"


def at(day: int, hour: int, month: int = 11) -> datetime:
    return datetime(2026, month, day, hour, 0, tzinfo=UTC)


def node(body: str, when: datetime, *, by: str | None = ME) -> dict:
    return {"body": body, "createdAt": iso(when), "user": {"id": by} if by else None}


def record(ident: str, lane: str = "Green Light", *, epic: bool = False) -> dict:
    """A card as `admission.read_between` returns it."""
    return {"identifier": ident, "title": f"[EPIC] {ident}" if epic else f"Card {ident}",
            "createdAt": "2026-11-01T00:00:00.000Z", "completedAt": None,
            "canceledAt": None, "state": {"name": lane},
            "labels": {"nodes": [{"name": "repo:bureau-pipeline"}]},
            "parent": None, "children": {"nodes": [{"id": "c"}] if epic else []}}


def move(frm: str, to: str, when: datetime) -> dict:
    return {"createdAt": iso(when), "fromState": {"name": frm}, "toState": {"name": to}}


def thread(ident: str, comments: list[dict], *, title: str | None = None,
           description: str = "Switch the old export off.", epic: bool = False) -> dict:
    return {"identifier": ident, "title": title or (f"[EPIC] {ident}" if epic else f"Card {ident}"),
            "description": description, "state": {"name": "In Progress"},
            "labels": {"nodes": [{"name": "repo:bureau-pipeline"}]},
            "children": {"nodes": [{"id": "c"}] if epic else []},
            "comments": {"pageInfo": {"hasNextPage": False},
                         "nodes": sorted(comments, key=lambda n: n["createdAt"], reverse=True)}}


def mandate_record(rid: str = "m1", at: str = "2026-11-01T16:00:00Z",
                   iid: str = "i1", name: str = "Loops") -> dict:
    """One console record, as `mandate.read` groups it: no `body`, no `user`
    (DRE-10263)."""
    return {"id": rid, "createdAt": at, "initiative": {"id": iid, "name": name},
            "status": "signed", "epics": 2, "cards_per_epic": 12,
            "repos": ["bureau-pipeline"], "ends": "standing", "kept_acts": [],
            "by": "the CEO", "carried_from": None}


def answered(ident: str, asked: datetime, replied: datetime, *, text: str = LABEL,
             **kw) -> list[dict]:
    """A question and the CEO's console answer to it."""
    return [node(question(**kw), asked), node(ceo_answer(text, ident), replied)]


class Linear:
    """The replay's reads, answered from tables and every one recorded."""

    def __init__(self, records, pages, threads, *, post_on_thread=()):
        self.records = records
        self.pages = pages
        self.threads = {t["identifier"]: t for t in threads}
        self.threads[POST_ON] = thread(POST_ON, list(post_on_thread))
        self.reads: list[tuple] = []
        self.posted: list[tuple[str, str]] = []

    def mandate_read(self, ids=None):
        self.reads.append(("mandate.read", ids))
        return {"i1": [mandate_record()]}

    def linear_cards(self, ids, *, comments=50, **_):
        self.reads.append(("cards", tuple(ids)))
        return [self.threads[i] for i in ids if i in self.threads]

    def read_between(self, start, end):
        self.reads.append(("read_between",))
        return list(self.records)

    def lane_history(self, ids, *, first=50, **_):
        self.reads.append(("history", tuple(ids)))
        out = []
        for i in ids:
            if i in self.pages:
                moves, more = self.pages[i]
                out.append({"identifier": i, "history": {
                    "nodes": list(moves), "pageInfo": {"hasNextPage": more}}})
        return out

    def initiatives(self, identifiers):
        self.reads.append(("epic_initiative.read", tuple(identifiers)))
        return {i: epic_initiative.Initiative(id="i1", name="Loops", status="Active",
                                              target_date=None) for i in identifiers}

    def comment(self, ident, body, *flags):
        self.posted.append((ident, body))
        self.threads[ident]["comments"]["nodes"].insert(0, {
            "body": body, "createdAt": iso(datetime.now(UTC)), "user": {"id": ME}})
        return None

    def threads_read(self) -> set[str]:
        return {i for kind, *rest in self.reads if kind == "cards" for i in rest[0]} - {POST_ON}


@pytest.fixture
def linear(monkeypatch):
    def install(records, pages, threads, **kw) -> Linear:
        stub = Linear(records, pages, threads, **kw)
        monkeypatch.setattr(mandate, "read", stub.mandate_read)
        monkeypatch.setattr(door_reads, "linear_cards", stub.linear_cards)
        monkeypatch.setattr(door_reads, "linear_lane_history", stub.lane_history)
        monkeypatch.setattr(admission, "read_between", stub.read_between)
        monkeypatch.setattr(epic_initiative, "read", stub.initiatives)
        # The console's owner rule is the signature (DRE-10263): the replay
        # never reads the CEO's Linear ids.
        monkeypatch.setattr(green_light_reply, "ceo_user_ids",
                            lambda *a, **k: pytest.fail("the replay read the CEO ids"))
        monkeypatch.setattr(linear_ops, "viewer_id", lambda: ME)
        monkeypatch.setattr(linear_ops, "cmd_comment", stub.comment)
        monkeypatch.setattr(spoken_thread, "_VERIFIER", _PassingVerifier())
        return stub
    return install


def one_question(**kw):
    """One escalation on DRE-1, moved into Green Light inside the window and
    answered by the CEO six hours after it was asked."""
    return ([record("DRE-1", "In Progress")],
            {"DRE-1": ([move("In Progress", "Green Light", at(20, 15)),
                        move("Green Light", "In Progress", at(20, 22))], False)},
            [thread("DRE-1", answered("DRE-1", at(20, 16), at(20, 22), **kw))])


def body_of(stub: Linear) -> str:
    (ident, body), = stub.posted
    assert ident == POST_ON
    return body


class TestTheComment:
    def test_it_posts_one_comment_on_post_on(self, linear, capsys):
        stub = linear(*one_question())
        assert self_answer.replay(post=True) == 0
        body = body_of(stub)
        first = body.split("\n")[0]
        assert first.startswith("🔁 self-answer-replay: window 2026-11-10 to 2026-12-09 PT · "
                                "read 1 questions · fingerprint ")
        assert pipeline_act.read_trailer(body)["act"] == "self-answer-replay"
        row = next(line for line in body.split("\n") if line.startswith("- DRE-1"))
        for name in ("live-mandate: met", "no-kept-act: met", "no-spending: met",
                     "four-hours: met", NOT_JUDGED, "his answer: same"):
            assert name in row, name
        assert "Moved 0 cards" in body

    def test_a_condition_that_fails_is_named_in_its_row(self, linear, capsys):
        stub = linear(*one_question(finding="It costs more to keep."))
        self_answer.replay(post=True)
        row = next(line for line in body_of(stub).split("\n") if line.startswith("- DRE-1"))
        assert "no-spending: not met" in row
        assert "would answer if marked" not in row

    @pytest.mark.parametrize("text,said", [
        (LABEL, "same"), ("Retire it now", "not comparable")])
    def test_his_answer_is_compared_with_the_recommendation(self, linear, capsys, text, said):
        records, pages, threads = one_question()
        threads = [thread("DRE-1", answered("DRE-1", at(20, 16), at(20, 22), text=text))]
        stub = linear(records, pages, threads)
        self_answer.replay(post=True)
        row = next(line for line in body_of(stub).split("\n") if line.startswith("- DRE-1"))
        assert f"his answer: {said}" in row

    def test_a_different_choice_reads_different(self, linear, capsys):
        import console_escalation as ce
        esc = ce.Escalation("Two customers pull it.", "Retire it or keep it?", None,
                            "they need notice.", choices=(
                                ce.Choice("keep", LABEL, "The export stays on for a week.", "proceed"),
                                ce.Choice("retire", "Retire it now", "The export goes off today.",
                                          "proceed")),
                            recommended="keep", reversible="asked", reversible_why="it can.")
        body = f"{ESCALATION}\n\n{ce.render_with_block(esc)}"
        records, pages, _ = one_question()
        threads = [thread("DRE-1", [node(body, at(20, 16)),
                                    node(ceo_answer("Retire it now", "DRE-1"), at(20, 22))])]
        stub = linear(records, pages, threads)
        self_answer.replay(post=True)
        row = next(line for line in body_of(stub).split("\n") if line.startswith("- DRE-1"))
        assert "his answer: different" in row

    def test_an_unchanged_fingerprint_posts_nothing(self, linear, capsys):
        stub = linear(*one_question())
        self_answer.replay(post=True)
        assert len(stub.posted) == 1
        stub.reads.clear()
        assert self_answer.replay(post=True) == 0
        assert len(stub.posted) == 1
        assert "unchanged — fingerprint" in capsys.readouterr().out


class TestTheReads:
    def test_an_unchanged_fingerprint_reads_nothing_but_post_ons_thread(self, linear, capsys):
        stub = linear(*one_question())
        self_answer.replay(post=True)
        stub.reads.clear()
        self_answer.replay(post=True)
        assert stub.reads == [("mandate.read", None), ("cards", (POST_ON,))]

    def _three(self, *, cut: bool):
        records = [record("DRE-1", "In Progress"), record("DRE-2", "In Progress"),
                   record("DRE-3", "Queued")]
        pages = {
            # moved into Green Light inside the window
            "DRE-1": ([move("In Progress", "Green Light", at(20, 15)),
                       move("Green Light", "In Progress", at(20, 22))], False),
            # in Green Light at the window's open, out of it after
            "DRE-2": ([move("Planning", "Green Light", at(1, 10)),
                       move("Green Light", "In Progress", at(15, 10))], False),
            # never in Green Light — or, cut short, its history unknown
            "DRE-3": (([move("Planning", "Queued", at(30, 10))], True) if cut else
                      ([move("Intake", "Planning", at(1, 10)),
                        move("Planning", "Queued", at(30, 10))], False)),
        }
        threads = [thread("DRE-1", answered("DRE-1", at(20, 16), at(20, 22))),
                   thread("DRE-2", answered("DRE-2", at(11, 9), at(11, 20))),
                   thread("DRE-3", [])]
        return records, pages, threads

    def test_only_cards_that_sat_in_green_light_have_their_threads_read(self, linear, capsys):
        stub = linear(*self._three(cut=False))
        self_answer.replay(post=True)
        assert stub.threads_read() == {"DRE-1", "DRE-2"}
        kinds = [r[0] for r in stub.reads]
        assert kinds.index("read_between") < kinds.index("history")
        history = [r for r in stub.reads if r[0] == "history"]
        assert all(len(r[1]) <= 50 for r in history)
        assert "History not whole: none" in body_of(stub)

    def test_a_cut_short_history_has_its_thread_read_and_counted(self, linear, capsys):
        stub = linear(*self._three(cut=True))
        self_answer.replay(post=True)
        assert stub.threads_read() == {"DRE-1", "DRE-2", "DRE-3"}
        header = next(line for line in body_of(stub).split("\n")
                      if line.startswith("History not whole:"))
        assert "1 card" in header and "DRE-3" in header

    def test_a_card_with_no_page_is_kept_and_counted(self, linear, capsys):
        records, pages, threads = self._three(cut=False)
        del pages["DRE-3"]
        stub = linear(records, pages, threads)
        self_answer.replay(post=True)
        assert "DRE-3" in stub.threads_read()


class TestConditionTwoIsNotJudged:
    def test_an_unmarked_question_is_counted_would_answer_if_marked(self, linear, capsys):
        stub = linear(*one_question(mark=""))
        self_answer.replay(post=True)
        body = body_of(stub)
        row = next(line for line in body.split("\n") if line.startswith("- DRE-1"))
        assert NOT_JUDGED in row
        assert "would answer if marked" in row
        totals = next(line for line in body.split("\n") if line.startswith("Totals:"))
        assert "would answer if marked 1" in totals
        assert "Condition 2 (marked-reversible) is not judged" in body
        assert "check-agreed: not replayed" in row


class TestWhoIsReplayed:
    def test_only_the_build_agents_escalation_is_a_row(self, linear, capsys):
        records = [record("DRE-1", "In Progress"), record("DRE-2", "In Progress", epic=True),
                   record("DRE-3", "In Progress"), record("DRE-4", "In Progress")]
        into = ([move("Planning", "Green Light", at(20, 10)),
                 move("Green Light", "In Progress", at(20, 23))], False)
        pages = {i: into for i in ("DRE-1", "DRE-2", "DRE-3", "DRE-4")}
        threads = [
            thread("DRE-1", answered("DRE-1", at(20, 12), at(20, 22))),
            thread("DRE-2", answered("DRE-2", at(20, 12), at(20, 22),
                                     opener="📋 The plan is ready for your approval."),
                   epic=True),
            thread("DRE-3", answered("DRE-3", at(20, 12), at(20, 22), opener=PRESS)),
            thread("DRE-4", answered("DRE-4", at(20, 12), at(20, 22), opener=None)),
        ]
        stub = linear(records, pages, threads)
        self_answer.replay(post=True)
        body = body_of(stub)
        rows = [line for line in body.split("\n") if line.startswith("- ")]
        assert len(rows) == 1 and rows[0].startswith("- DRE-1")
        assert "read 1 questions" in body.split("\n")[0]
        assert ("Left out: 3 questions the CEO answered in the window — 1 on an epic, "
                "2 from other askers") in body.split("\n")

    def test_a_ceo_answer_outside_the_window_is_not_read(self, linear, capsys):
        records, pages, _ = one_question()
        threads = [thread("DRE-1", answered("DRE-1", at(10, 8, month=12), at(10, 22, month=12)))]
        stub = linear(records, pages, threads)
        self_answer.replay(post=True)
        assert "read 0 questions" in body_of(stub).split("\n")[0]

    def test_it_moves_no_card(self, linear, capsys, monkeypatch):
        moved = []
        monkeypatch.setattr(linear_ops, "cmd_state", lambda *a, **k: moved.append(a))
        monkeypatch.setattr(linear_ops, "cmd_advance", lambda *a, **k: moved.append(a))
        linear(*one_question())
        self_answer.replay(post=True)
        assert moved == []

    def test_without_post_it_posts_nothing(self, linear, capsys):
        stub = linear(*one_question())
        assert self_answer.replay(post=False) == 0
        assert stub.posted == []


class TestTheFingerprint:
    """The replay's rows are computed from the act's own thresholds, so a
    tuned threshold is a new replay — never `unchanged`."""

    @pytest.mark.parametrize("key,value", [("wait_hours", 48),
                                           ("spending_phrases", ["$"])])
    def test_a_tuned_threshold_changes_the_fingerprint(self, key, value):
        cfg = delegated_acts.config()
        tuned = json.loads(json.dumps(cfg))
        tuned["self_answer"][key] = value
        assert self_answer.fingerprint(cfg, {}, {}) != self_answer.fingerprint(tuned, {}, {})

    def test_the_same_config_is_the_same_fingerprint(self):
        cfg = delegated_acts.config()
        assert self_answer.fingerprint(cfg, {}, {}) == self_answer.fingerprint(
            json.loads(json.dumps(cfg)), {}, {})

    def test_every_record_with_no_body_is_in_the_hash(self):
        """A console record carries no `body`: filtered through a comment
        parser it would hash nothing and never change (DRE-10263)."""
        cfg = delegated_acts.config()
        groups = {"i1": [mandate_record("rec-a", "2026-12-10T10:00:00Z")],
                  "i2": [mandate_record("rec-b", "2026-12-11T10:00:00Z", "i2", "Forge")]}
        fp = self_answer.fingerprint(cfg, {}, groups)
        for drop in ("i1", "i2"):
            fewer = {k: v for k, v in groups.items() if k != drop}
            assert self_answer.fingerprint(cfg, {}, fewer) != fp, f"{drop} is not in the hash"
        assert self_answer.fingerprint(cfg, {}, {}) != fp
        moved = {**groups, "i2": [mandate_record("rec-b", "2026-12-12T10:00:00Z", "i2",
                                                 "Forge")]}
        assert self_answer.fingerprint(cfg, {}, moved) != fp

    def test_a_tuned_threshold_is_replayed_not_unchanged(self, linear, capsys, monkeypatch):
        stub = linear(*one_question())
        self_answer.replay(post=True)
        posted = len(stub.posted)
        capsys.readouterr()
        cfg = delegated_acts.config()
        tuned = json.loads(json.dumps(cfg))
        tuned["self_answer"]["wait_hours"] = cfg["self_answer"]["wait_hours"] + 44
        monkeypatch.setattr(delegated_acts, "config", lambda *a, **k: tuned)
        self_answer.replay(post=True)
        assert "unchanged" not in capsys.readouterr().out
        assert len(stub.posted) == posted + 1


class TestEveryBorrowedNameResolves:
    """A merge can rename a sibling module's function under this act's
    feet (#1758 turned `delegated_acts._with_repo` into `with_repo`), and
    the replay only reaches the stale call on a row with an initiative —
    so a frozen empty-window fixture stays green over it. Every
    `<module>.<name>` this act reads off a sibling module in `scripts/`
    must exist on that module."""

    def test_each_sibling_module_attribute_exists(self):
        import ast
        import importlib

        tree = ast.parse(Path(self_answer.__file__).read_text())
        siblings = {}
        for stmt in tree.body:
            if isinstance(stmt, ast.Import):
                for alias in stmt.names:
                    if (ROOT / "scripts" / f"{alias.name}.py").exists():
                        siblings[alias.asname or alias.name] = alias.name
        assert "delegated_acts" in siblings
        missing = sorted(
            f"{n.value.id}.{n.attr} (line {n.lineno})"
            for n in ast.walk(tree)
            if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name)
            and n.value.id in siblings
            and not hasattr(importlib.import_module(siblings[n.value.id]), n.attr))
        assert missing == []
