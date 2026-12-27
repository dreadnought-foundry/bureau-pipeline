"""The self-answer act (DRE-10082, epic DRE-9959).

Inside a live mandate, a build agent's question that carries a reversible
mark, names no kept act and no spending, has waited four hours and has a
pipeline-authored `agreed` verdict from the check takes its own
recommendation. `decide` is the one pure decision; `sweep` reads the
Green Light cards fleet-wide and, only with `SELF_ANSWER_LIVE` exactly
`true`, posts the `self-answer` receipt and moves the card to In Progress.

Linear is stubbed at the seams the module reads through: the read door's
board and card reads, the viewer, the initiatives and mandate comments
(`delegated_acts.mandates_for` runs for real), and the comment and lane
writes, every one recorded.
"""

from __future__ import annotations

import ast
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")

import console_escalation as ce  # noqa: E402
import console_receipt  # noqa: E402
import console_receipt_vectors as V  # noqa: E402
import decided_for_you  # noqa: E402
import delegated_acts  # noqa: E402
import door_reads  # noqa: E402
import epic_initiative  # noqa: E402
import green_light_reply  # noqa: E402
import linear_ops  # noqa: E402
import mandate  # noqa: E402
import pipeline_act  # noqa: E402
import planner_score  # noqa: E402
import self_answer  # noqa: E402
import spoken_thread  # noqa: E402

UTC = timezone.utc
MODULE = ROOT / "scripts" / "self_answer.py"

# Placeholder ids — none is a real person's.
ME = "pipeline-viewer-id"
SOMEONE = "a-person-id"
CEO = "ceo-id-for-this-test"

NOW = datetime(2026, 12, 12, 20, 0, tzinfo=UTC)
ASKED = NOW - timedelta(hours=5)
LABEL = "Keep it a week"
WHY = "the export can be switched back on in a minute."
PHRASES = tuple(delegated_acts.config()["self_answer"]["spending_phrases"])

#: The first line `report_agent_result.sh` writes on a build agent's escalation.
ESCALATION = (f"{planner_score.ESCALATION_RECEIPT_PREFIX} — it judged this needs "
              "your call rather than a guess.")
#: A proof run's press: a marked three-line question from another asker.
PRESS = "🙋 The proof run needs you to press a button before it can go on."


def iso(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def question(*, opener: str | None = ESCALATION, finding="Two customers still pull the old export.",
             ask="Retire it now, or keep it a week?", recommendation: str | None = LABEL,
             why="the customers need notice.", mark: str = "asked") -> str:
    """A question comment in the shape its asker posts it."""
    body = ce.render(ce.Escalation(
        finding, ask, recommendation, why, reversible=mark,
        reversible_why="the export can be switched back on." if mark else ""))
    if opener is None:
        return body
    return (f"{opener}\n\n{body}\n\nAnswer here, then move this card to "
            "**In Progress** to proceed. Run: https://example.invalid/run/1")


def check_receipt(state: str, card: str = "DRE-1", why: str = WHY) -> str:
    """The check's receipt, composed as its poster composes it."""
    return pipeline_act.receipt("reversible-check", (
        f"⏪ reversible-check: {card} — {state}\n"
        f"**Question asked:** 2026-12-12 07:00 PT\n"
        f"**Recommendation checked:** {LABEL}\n"
        f"⏪ Reversible: {state} — {why}"))


MANDATE = mandate.Mandate(
    initiative="Loops", epics=2, cards_per_epic=12, repos=("bureau-pipeline",),
    ends=mandate.STANDING, kept_acts=(), standing=True, comment_id="c1",
    signed_at="2026-12-01T16:00:00Z")


def inputs(**over) -> self_answer.Inputs:
    base = dict(identifier="DRE-1", title="Retire the old export",
                description="Switch the old export off.", question_body=question(),
                asked_at=ASKED, mandate=MANDATE, verdict=("agreed", WHY), now=NOW,
                wait_hours=4, spending_phrases=PHRASES)
    base.update(over)
    return self_answer.Inputs(**base)


# --------------------------------------------------------------------------- #
# decide                                                                       #
# --------------------------------------------------------------------------- #


class TestDecide:
    def test_all_six_and_the_escalation_hold_decides_answer(self):
        decision = self_answer.decide(inputs())
        assert decision.answer == self_answer.ANSWER
        assert WHY in decision.reason

    def test_an_agreed_mark_in_the_question_also_counts_as_marked(self):
        assert self_answer.decide(inputs(question_body=question(mark="agreed"))).answer \
            == self_answer.ANSWER

    @pytest.mark.parametrize("opener", [PRESS, None, "🤖 Planning needs your call."],
                             ids=["proof-press", "bare-question", "planner"])
    def test_another_askers_question_is_left_at_condition_0(self, opener):
        decision = self_answer.decide(inputs(question_body=question(opener=opener)))
        assert (decision.answer, decision.condition, decision.name) == (
            self_answer.CEO, 0, "build-agent-question")
        assert decision.reason == "not the build agent's escalation"

    def test_no_live_mandate_is_condition_1(self):
        decision = self_answer.decide(inputs(mandate=mandate.NoMandate("Loops has no mandate")))
        assert (decision.condition, decision.name) == (1, "live-mandate")
        assert "Loops has no mandate" in decision.reason

    @pytest.mark.parametrize("mark", ["", "refused"])
    def test_no_mark_is_condition_2(self, mark):
        body = question(mark="")
        if mark:
            # Only the check writes `refused`, and only on its own receipt; a
            # question carrying it is not marked reversible.
            lines = body.split("\n")
            at = next(i for i, line in enumerate(lines)
                      if line.startswith(ce.RECOMMENDATION_PREFIX))
            lines.insert(at + 1, "⏪ Reversible: refused — no.")
            body = "\n".join(lines)
        decision = self_answer.decide(inputs(question_body=body))
        assert (decision.answer, decision.condition, decision.name) == (
            self_answer.CEO, 2, "marked-reversible")

    @pytest.mark.parametrize("where", ["title", "description", "question", "kept-act-line"])
    def test_a_kept_act_is_condition_3_whatever_the_mandate_lists(self, where):
        listing = mandate.Mandate(**{**MANDATE.__dict__,
                                     "kept_acts": ("github-branch-protection",)})
        over: dict = {"mandate": listing}
        if where == "title":
            over["title"] = "Turn on branch protection for main"
        elif where == "description":
            over["description"] = "We turn on branch protection for main."
        elif where == "question":
            over["question_body"] = question(ask="Turn on branch protection now, or wait?")
        else:
            over["description"] = "A card.\n\n**Kept act:** github-branch-protection"
        decision = self_answer.decide(inputs(**over))
        assert (decision.answer, decision.condition, decision.name) == (
            self_answer.CEO, 3, "no-kept-act")

    @pytest.mark.parametrize("field,text", [
        ("finding", "The Budget for the export is tight."),
        ("ask", "Retire it now, or pay for another month?"),
        ("why", "it keeps the COST down."),
        ("finding", "It costs $40 a month."),
    ])
    def test_a_spending_phrase_is_condition_4(self, field, text):
        decision = self_answer.decide(inputs(question_body=question(**{field: text})))
        assert (decision.answer, decision.condition, decision.name) == (
            self_answer.CEO, 4, "no-spending")

    def test_a_spending_phrase_outside_the_three_lines_is_not_read(self):
        body = question() + "\n\nThe budget was set last quarter."
        assert self_answer.decide(inputs(question_body=body)).answer == self_answer.ANSWER

    def test_under_four_hours_is_condition_5(self):
        decision = self_answer.decide(inputs(asked_at=NOW - timedelta(hours=3, minutes=59)))
        assert (decision.answer, decision.condition, decision.name) == (
            self_answer.CEO, 5, "four-hours")

    def test_exactly_four_hours_is_enough(self):
        assert self_answer.decide(inputs(asked_at=NOW - timedelta(hours=4))).answer \
            == self_answer.ANSWER

    def test_no_check_yet_is_condition_6(self):
        decision = self_answer.decide(inputs(verdict=None))
        assert (decision.condition, decision.name, decision.reason) == (
            6, "check-agreed", "no check yet")

    def test_a_refused_check_is_condition_6_not_2(self):
        decision = self_answer.decide(inputs(verdict=("refused", "it deletes data")))
        assert (decision.answer, decision.condition, decision.name) == (
            self_answer.CEO, 6, "check-agreed")
        assert decision.reason == "the check refused"

    def test_a_question_with_no_recommendation_is_never_answered(self):
        decision = self_answer.decide(inputs(question_body=question(recommendation=None)))
        assert decision.answer == self_answer.CEO
        assert "none given" in decision.reason

    def test_the_first_failing_condition_decides(self):
        decision = self_answer.decide(inputs(
            mandate=mandate.NoMandate("none"), verdict=None,
            asked_at=NOW - timedelta(minutes=5)))
        assert decision.condition == 1

    def test_decide_is_pure(self):
        tree = ast.parse(MODULE.read_text(encoding="utf-8"))
        fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "decide")
        names = {n.id for n in ast.walk(fn) if isinstance(n, ast.Name)}
        assert not names & {"linear_ops", "door_reads", "os"}


# --------------------------------------------------------------------------- #
# the sweep, over stubbed Linear                                              #
# --------------------------------------------------------------------------- #


def node(body: str, at: datetime, *, by: str | None = ME) -> dict:
    return {"body": body, "createdAt": iso(at), "user": {"id": by} if by else None}


def ceo_answer(text: str, card: str) -> str:
    """A console answer in the console's shape; the verifier is stubbed to
    pass it, so the reader names it the CEO's."""
    return (f"Answer from Sid at 2026-12-12 10:00 PT:\n{text}\n\n"
            + console_receipt.answer_trailer(card=card, sha256="0" * 64, user=V.ANSWER_USER,
                                             at=V.ANSWER_AT, kid=V.KID, sig="A" * 86))


class _PassingVerifier:
    def check_answer(self, body, *, card, created_at):
        return None


def card(ident: str, comments: list[dict], *, title="Retire the old export",
         description="Switch the old export off.", lane="Green Light",
         children=False, repo="bureau-pipeline") -> dict:
    return {"identifier": ident, "title": title, "description": description,
            "state": {"name": lane}, "labels": {"nodes": [{"name": f"repo:{repo}"}]},
            "children": {"nodes": [{"id": "x"}] if children else []},
            "comments": {"pageInfo": {"hasNextPage": False},
                         "nodes": sorted(comments, key=lambda n: n["createdAt"],
                                         reverse=True)}}


def mandate_record(*, ends: str = "standing") -> dict:
    """The initiative's console record, as `mandate.read` groups it (DRE-10263)."""
    return {"id": "c1", "createdAt": "2026-12-01T16:00:00Z",
            "initiative": {"id": "i1", "name": "Loops"}, "status": "signed", "epics": 2,
            "cards_per_epic": 12, "repos": ["bureau-pipeline"], "ends": ends,
            "kept_acts": [], "by": "the CEO", "carried_from": None}


class Linear:
    """Every read and write the sweep makes, answered from tables and recorded."""

    def __init__(self, cards: list[dict], *, ends: str = "standing", land: str = "In Progress"):
        self.cards = {c["identifier"]: c for c in cards}
        self.ends = ends
        self.land = land
        self.lanes = {c["identifier"]: c["state"]["name"] for c in cards}
        self.comments: list[tuple[str, str]] = []
        self.moves: list[tuple] = []
        self.mandates_on: list = []

    def board(self, lanes, **_):
        return [dict(c, comments={"nodes": c["comments"]["nodes"][:1]})
                for c in self.cards.values() if c["state"]["name"] in lanes]

    def linear_cards(self, ids, *, comments=50, **_):
        assert comments == "all"
        return [self.cards[i] for i in ids if i in self.cards]

    def initiatives(self, identifiers):
        return {i: epic_initiative.Initiative(id="i1", name="Loops", status="Active",
                                              target_date=None) for i in identifiers}

    def mandate_read(self, ids=None):
        return {i: [mandate_record(ends=self.ends)] for i in ids or []}

    def comment(self, ident, body, *flags):
        self.comments.append((ident, body))
        return None

    def advance(self, ident, to, from_csv, *flags, **kw):
        self.moves.append((ident, to, from_csv))
        if self.lanes.get(ident) in from_csv.split(","):
            self.lanes[ident] = self.land
            return True
        return False

    def state(self, ident, to, *flags, **kw):
        self.moves.append((ident, to))
        self.lanes[ident] = self.land
        return True

    def get_issue(self, ident, *, fresh=False):
        return {"identifier": ident, "state": {"name": self.lanes[ident]}}


@pytest.fixture
def linear(monkeypatch):
    def install(cards, **kw) -> Linear:
        stub = Linear(cards, **kw)
        monkeypatch.setattr(door_reads, "board", stub.board)
        monkeypatch.setattr(door_reads, "linear_cards", stub.linear_cards)
        monkeypatch.setattr(linear_ops, "viewer_id", lambda: ME)
        monkeypatch.setattr(epic_initiative, "read", stub.initiatives)
        monkeypatch.setattr(mandate, "read", stub.mandate_read)
        monkeypatch.setattr(green_light_reply, "ceo_user_ids", lambda *a, **k: frozenset({CEO}))
        monkeypatch.setattr(linear_ops, "cmd_comment", stub.comment)
        monkeypatch.setattr(linear_ops, "cmd_advance", stub.advance)
        monkeypatch.setattr(linear_ops, "cmd_state", stub.state)
        monkeypatch.setattr(linear_ops, "get_issue", stub.get_issue)
        monkeypatch.setattr(spoken_thread, "_VERIFIER", _PassingVerifier())
        return stub
    return install


def answerable(ident="DRE-1", *, asked=ASKED, checked=NOW - timedelta(hours=1),
               verdict="agreed", **kw) -> dict:
    return card(ident, [node(question(**kw), asked),
                        node(check_receipt(verdict, ident), checked)])


def run(capsys, *, live: str | None = None, monkeypatch=None) -> list[str]:
    if live is None:
        monkeypatch.delenv(self_answer.LIVE_VARIABLE, raising=False)
    else:
        monkeypatch.setenv(self_answer.LIVE_VARIABLE, live)
    assert self_answer.sweep(now=NOW) == 0
    return capsys.readouterr().out.splitlines()


class TestShadow:
    @pytest.mark.parametrize("live", [None, "", "TRUE", "True", "yes", "1", " true"])
    def test_anything_but_exactly_true_prints_and_writes_nothing(self, linear, capsys,
                                                                 monkeypatch, live):
        stub = linear([answerable("DRE-1"), answerable("DRE-2", verdict="refused")])
        out = run(capsys, live=live, monkeypatch=monkeypatch)
        assert out[0] == ("self-answer: shadow — 2 questions read, 1 would answer, "
                          "1 left for the CEO")
        assert "self-answer: DRE-1 would answer — the check agreed" in out
        assert not any(LABEL in line or WHY in line for line in out)
        assert "self-answer: DRE-2 left for the CEO — condition 6 check-agreed: the check refused" in out
        assert stub.comments == [] and stub.moves == []

    def test_no_line_opens_the_arms_prefix(self, linear, capsys, monkeypatch):
        linear([answerable("DRE-1")])
        out = run(capsys, monkeypatch=monkeypatch)
        assert out and all(line.startswith("self-answer: ") for line in out)
        assert not any(line.startswith("shadow-run:") for line in out)


class TestThroughTheThread:
    def test_the_four_hours_count_from_the_question_not_the_receipt(self, linear, capsys,
                                                                    monkeypatch):
        """Asked five hours ago, checked one hour ago: the receipt is not the
        question, and its time is not the question's."""
        linear([answerable("DRE-1", asked=NOW - timedelta(hours=5),
                           checked=NOW - timedelta(hours=1))])
        out = run(capsys, monkeypatch=monkeypatch)
        assert "self-answer: DRE-1 would answer — the check agreed" in out
        assert not any(LABEL in line or WHY in line for line in out)

    def test_a_refused_receipt_leaves_it_at_condition_6(self, linear, capsys, monkeypatch):
        linear([answerable("DRE-1", verdict="refused")])
        out = run(capsys, monkeypatch=monkeypatch)
        assert any(line.startswith("self-answer: DRE-1 left for the CEO — condition 6 "
                                   "check-agreed:") for line in out)

    def test_a_question_asked_again_starts_its_own_four_hours(self, linear, capsys,
                                                             monkeypatch):
        linear([card("DRE-1", [node(question(), NOW - timedelta(hours=9)),
                               node(check_receipt("agreed"), NOW - timedelta(hours=8)),
                               node(question(ask="Retire it now, or keep it a month?"),
                                    NOW - timedelta(hours=2)),
                               node(check_receipt("agreed"), NOW - timedelta(hours=1))])])
        out = run(capsys, monkeypatch=monkeypatch)
        assert any(line.startswith("self-answer: DRE-1 left for the CEO — condition 5 "
                                   "four-hours:") for line in out)

    def test_a_persons_copy_of_an_agreed_receipt_is_no_verdict(self, linear, capsys,
                                                              monkeypatch):
        linear([card("DRE-1", [node(question(), ASKED),
                               node(check_receipt("agreed"), NOW - timedelta(hours=1),
                                    by=SOMEONE)])])
        out = run(capsys, monkeypatch=monkeypatch)
        assert "self-answer: DRE-1 left for the CEO — condition 6 check-agreed: no check yet" \
            in out

    def test_a_mandate_that_expired_while_it_waited_fails_condition_1(self, linear, capsys,
                                                                     monkeypatch):
        """Signed to end the day before the pass, live when it was asked."""
        linear([answerable("DRE-1", asked=NOW - timedelta(days=2))], ends="2026-12-11")
        out = run(capsys, monkeypatch=monkeypatch)
        assert any(line.startswith("self-answer: DRE-1 left for the CEO — condition 1 "
                                   "live-mandate:") for line in out)


class TestNeverAnswered:
    def test_a_question_the_ceo_answered_through_the_console_is_skipped(self, linear, capsys,
                                                                        monkeypatch):
        stub = linear([card("DRE-1", [
            node(question(), ASKED), node(check_receipt("agreed"), NOW - timedelta(hours=2)),
            node(ceo_answer("Keep it a week", "DRE-1"), NOW - timedelta(hours=1))])])
        out = run(capsys, live="true", monkeypatch=monkeypatch)
        assert out[0].startswith("self-answer: live — 0 questions read")
        assert any("DRE-1" in line and "the CEO answered" in line for line in out)
        assert stub.comments == [] and stub.moves == []

    def test_an_epic_is_never_read(self, linear, capsys, monkeypatch):
        epic = answerable("DRE-1")
        epic["children"] = {"nodes": [{"id": "child"}]}
        stub = linear([epic])
        out = run(capsys, live="true", monkeypatch=monkeypatch)
        assert out == ["self-answer: live — 0 questions read, 0 answered, 0 left for the CEO"]
        assert stub.comments == [] and stub.moves == []

    def test_a_question_with_no_recommendation_is_not_answered(self, linear, capsys,
                                                              monkeypatch):
        stub = linear([answerable("DRE-1", recommendation=None)])
        out = run(capsys, live="true", monkeypatch=monkeypatch)
        assert any(line.startswith("self-answer: DRE-1 left for the CEO") for line in out)
        assert stub.comments == [] and stub.moves == []

    def test_another_askers_question_is_neither_posted_on_nor_moved(self, linear, capsys,
                                                                    monkeypatch):
        stub = linear([answerable("DRE-1", opener=PRESS)])
        out = run(capsys, live="true", monkeypatch=monkeypatch)
        assert ("self-answer: DRE-1 left for the CEO — condition 0 build-agent-question: "
                "not the build agent's escalation") in out
        assert stub.comments == [] and stub.moves == []

    def test_a_card_out_of_green_light_is_not_read(self, linear, capsys, monkeypatch):
        stub = linear([card("DRE-1", answerable()["comments"]["nodes"], lane="In Review")])
        out = run(capsys, live="true", monkeypatch=monkeypatch)
        assert out[0].startswith("self-answer: live — 0 questions read")
        assert stub.comments == []


class TestLive:
    def test_the_receipt_is_posted_before_the_move(self, linear, capsys, monkeypatch):
        stub = linear([answerable("DRE-1")])
        order: list[str] = []
        monkeypatch.setattr(linear_ops, "cmd_comment",
                            lambda *a, **k: (order.append("comment"), stub.comment(*a, **k))[1])
        monkeypatch.setattr(linear_ops, "cmd_advance",
                            lambda *a, **k: (order.append("move"), stub.advance(*a, **k))[1])
        out = run(capsys, live="true", monkeypatch=monkeypatch)
        assert order == ["comment", "move"]
        assert out[0] == "self-answer: live — 1 questions read, 1 answered, 0 left for the CEO"
        assert "self-answer: DRE-1 answered — the check agreed" in out
        assert not any(LABEL in line or WHY in line for line in out)
        assert stub.moves == [("DRE-1", "In Progress", "Green Light")]
        assert stub.lanes["DRE-1"] == "In Progress"

    def test_the_receipt_quotes_the_recommendation_and_the_check(self, linear, capsys,
                                                                 monkeypatch):
        stub = linear([answerable("DRE-1")])
        run(capsys, live="true", monkeypatch=monkeypatch)
        (ident, body), = stub.comments
        assert ident == "DRE-1"
        lines = body.split("\n")
        assert lines[0] == ("🤝 self-answer: DRE-1 — took its own recommendation under "
                            "the mandate of Loops")
        assert lines[1] == f"**Recommendation taken:** {LABEL}"
        assert lines[2] == f"{delegated_acts.CHECK_PREFIX}agreed — {WHY}"
        assert lines[3] == "**Asked:** 2026-12-12 07:00 PT"
        assert pipeline_act.read_trailer(body)["act"] == "self-answer"
        assert body == pipeline_act.receipt("self-answer", "\n".join(lines[:4]))

    def test_decided_for_you_reads_the_receipt_as_self_answered(self, linear, capsys,
                                                                monkeypatch):
        stub = linear([answerable("DRE-1")])
        run(capsys, live="true", monkeypatch=monkeypatch)
        assert decided_for_you.kind_of(stub.comments[0][1]) == "self-answered"

    def test_a_card_read_back_elsewhere_is_said_and_not_counted(self, linear, capsys,
                                                                monkeypatch):
        stub = linear([answerable("DRE-1")], land="Queued")
        out = run(capsys, live="true", monkeypatch=monkeypatch)
        assert out[0] == "self-answer: live — 1 questions read, 0 answered, 1 left for the CEO"
        assert any(line.startswith("self-answer: DRE-1 not answered — ") and "Queued" in line
                   for line in out)
        assert not any("DRE-1 answered" in line for line in out)

    def test_at_most_per_pass_cards_are_answered(self, linear, capsys, monkeypatch):
        per_pass = delegated_acts.config()["self_answer"]["per_pass"]
        stub = linear([answerable(f"DRE-{k}") for k in range(1, per_pass + 3)])
        out = run(capsys, live="true", monkeypatch=monkeypatch)
        assert len(stub.comments) == per_pass
        assert len(stub.moves) == per_pass
        assert sum(1 for line in out if " answered — " in line) == per_pass

    def test_a_card_already_self_answered_is_not_answered_twice(self, linear, capsys,
                                                                monkeypatch):
        receipt = pipeline_act.receipt("self-answer", (
            "🤝 self-answer: DRE-1 — took its own recommendation under the mandate of Loops\n"
            f"**Recommendation taken:** {LABEL}\n**Check:** agreed — {WHY}\n"
            "**Asked:** 2026-12-12 07:00 PT"))
        stub = linear([card("DRE-1", [node(question(), ASKED),
                                      node(check_receipt("agreed"), NOW - timedelta(hours=2)),
                                      node(receipt, NOW - timedelta(hours=1))])])
        run(capsys, live="true", monkeypatch=monkeypatch)
        assert stub.comments == []

    def test_the_lane_is_named_at_the_call_site_as_a_constant(self):
        assert self_answer.IN_PROGRESS == "In Progress"
        source = MODULE.read_text(encoding="utf-8")
        assert "cmd_advance(identifier, IN_PROGRESS, GREEN_LIGHT" in source


class TestTheCommand:
    def test_the_tag_is_one_constant(self):
        assert self_answer.TAG == "self-answer:"

    def test_the_adopted_tags_are_the_registry_rows(self):
        assert self_answer.TAKEN_TAG == pipeline_act.tag(self_answer.ACT)
        assert self_answer.REPLAYED_TAG == pipeline_act.tag(self_answer.REPLAY_ACT)

    def test_sweep_and_replay_post_are_the_commands(self, monkeypatch):
        called = []
        monkeypatch.setattr(self_answer, "sweep", lambda **k: called.append("sweep") or 0)
        monkeypatch.setattr(self_answer, "replay",
                            lambda **k: called.append(("replay", k.get("post"))) or 0)
        assert self_answer.main(["sweep"]) == 0
        assert self_answer.main(["replay", "--post"]) == 0
        assert called == ["sweep", ("replay", True)]


# --------------------------------------------------------------------------- #
# the write's own result, and the thread as it stands at the write             #
# --------------------------------------------------------------------------- #


class _UncheckedVerifier:
    """The console's key could not be read: every answer receipt is unchecked."""

    def check_answer(self, body, *, card, created_at):
        return console_receipt.CouldNotCheck("the console's key could not be read")


def _changes_after_the_first_read(monkeypatch, stub, change):
    """The sweep's first read of the card is the thread as it stood; every
    later read sees `change` applied — the CEO, or anybody, acting while the
    pass was reading the rest of the board."""
    reads = []

    def linear_cards(ids, *, comments=50, **_):
        reads.append(tuple(ids))
        if len(reads) == 2:
            change()
        return stub.linear_cards(ids, comments=comments)

    monkeypatch.setattr(door_reads, "linear_cards", linear_cards)
    return reads


class TestTheWriteIsReadNotInferred:
    def test_a_refused_move_is_never_reported_answered(self, linear, capsys, monkeypatch):
        """`cmd_advance` refuses (False) while somebody else has put the card in
        In Progress: the read-back alone would say the move landed."""
        stub = linear([answerable("DRE-1")])
        refusals = []

        def refusing_advance(ident, to, from_csv, *flags, **kw):
            refusals.append((ident, to, from_csv))
            stub.lanes[ident] = "In Progress"
            print(f"{ident} is in 'In Progress', not in {from_csv!r} — not advancing")
            return False

        monkeypatch.setattr(linear_ops, "cmd_advance", refusing_advance)
        out = run(capsys, live="true", monkeypatch=monkeypatch)
        assert refusals == [("DRE-1", "In Progress", "Green Light")]
        assert out[0] == "self-answer: live — 1 questions read, 0 answered, 1 left for the CEO"
        assert not any("DRE-1 answered" in line for line in out), out
        assert any(line.startswith("self-answer: DRE-1 not answered — ")
                   and "refused" in line for line in out), out

    def test_a_ceo_answer_after_the_read_is_seen_before_the_receipt(self, linear, capsys,
                                                                    monkeypatch):
        stub = linear([answerable("DRE-1")])
        nodes = stub.cards["DRE-1"]["comments"]["nodes"]

        def he_answers():
            nodes.insert(0, node(ceo_answer("Keep it a week", "DRE-1"),
                                 NOW - timedelta(minutes=3)))

        reads = _changes_after_the_first_read(monkeypatch, stub, he_answers)
        out = run(capsys, live="true", monkeypatch=monkeypatch)
        assert reads[1:] == [("DRE-1",)]
        assert stub.comments == [] and stub.moves == []
        assert out[0] == "self-answer: live — 1 questions read, 0 answered, 1 left for the CEO"
        assert any(line.startswith("self-answer: DRE-1 not answered — ")
                   and "the CEO answered through the console" in line for line in out), out

    def test_a_card_moved_out_of_green_light_after_the_read_gets_no_receipt(
            self, linear, capsys, monkeypatch):
        stub = linear([answerable("DRE-1")])

        def moved():
            stub.cards["DRE-1"]["state"] = {"name": "In Progress"}

        _changes_after_the_first_read(monkeypatch, stub, moved)
        out = run(capsys, live="true", monkeypatch=monkeypatch)
        assert stub.comments == [] and stub.moves == []
        assert any(line.startswith("self-answer: DRE-1 not answered — ")
                   and "In Progress" in line for line in out), out

    def test_shadow_never_re_reads(self, linear, capsys, monkeypatch):
        stub = linear([answerable("DRE-1")])
        reads = _changes_after_the_first_read(monkeypatch, stub, lambda: None)
        run(capsys, monkeypatch=monkeypatch)
        assert reads == [("DRE-1",)]


class TestAnUncheckedAnswer:
    def test_an_unchecked_console_answer_after_the_question_is_never_answered_over(
            self, linear, capsys, monkeypatch):
        """A console answer whose check could not run may be his: it is not
        refused, and the act never answers over it."""
        stub = linear([card("DRE-1", [
            node(question(), ASKED), node(check_receipt("agreed"), NOW - timedelta(hours=2)),
            node(ceo_answer("Keep it a week", "DRE-1"), NOW - timedelta(hours=1))])])
        monkeypatch.setattr(spoken_thread, "_VERIFIER", _UncheckedVerifier())
        out = run(capsys, live="true", monkeypatch=monkeypatch)
        assert stub.comments == [] and stub.moves == []
        assert out[0].startswith("self-answer: live — 0 questions read")
        assert any(line.startswith("self-answer: DRE-1 skipped — ")
                   and "could not be checked" in line for line in out), out

    def test_one_landing_after_the_read_is_seen_before_the_receipt(self, linear, capsys,
                                                                   monkeypatch):
        stub = linear([answerable("DRE-1")])
        nodes = stub.cards["DRE-1"]["comments"]["nodes"]

        def it_lands():
            monkeypatch.setattr(spoken_thread, "_VERIFIER", _UncheckedVerifier())
            nodes.insert(0, node(ceo_answer("Keep it a week", "DRE-1"),
                                 NOW - timedelta(minutes=3)))

        _changes_after_the_first_read(monkeypatch, stub, it_lands)
        out = run(capsys, live="true", monkeypatch=monkeypatch)
        assert stub.comments == [] and stub.moves == []
        assert any(line.startswith("self-answer: DRE-1 not answered — ")
                   and "could not be checked" in line for line in out), out
