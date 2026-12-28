"""The groomer cancels inside a live mandate, restorable for 30 days (DRE-10084).

Decision 3 of agent-bureau's `adr-delegated-decisions-and-intake.md`, epic
DRE-9959: a Cancel row of the newest `Intake` groom proposal, under a live
mandate for its card, is canceled with no batch approval — its
`🗑 mandate-cancel:` receipt first, then the move to `Canceled`. Past
`weekly_cap` (10) cancellations in a week for one initiative, a row is
canceled only when the groom verify agent judged that very row a cancel on the
posted proposal. Every cancellation can be restored for `restore_days` (30):
by the CEO's word on the card in the console, by his addition naming it on the
proposal card, or by the operator's `restore DRE-N` dispatch.

**Rows are read as the live board holds them.** Every proposal here is a
comment body in the posted grammar — the batch table, `## Cancel, with
reasons` and, where the check is tested, `## Why each card is in the batch`
with `groomer._verdict_line`'s own lines — read back through
`groomer.proposal_record`, so a row carries only `identifier`, `position`,
`repo` and `reason`. No test hands the act a row with `proof`, `source` or
`open_children`.

**A restore runs through the real `linear_ops.reopen_canceled`.** The restore
tests, and the `sweep` restore tests, stub Linear ONLY at its transport,
`linear_ops.gql`, and patch no function of `linear_ops`: the receipt read,
the reopen's own pre-write reads, the one `issueUpdate` and its read-back are
all the module's own.

Run: cd bureau-pipeline && python3 -m pytest tests/test_mandate_cancel.py -v
"""

from __future__ import annotations

import dataclasses
import io
import os
import re
import sys
from contextlib import redirect_stdout
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")

import console_receipt  # noqa: E402
import console_receipt_vectors as V  # noqa: E402
import decided_for_you  # noqa: E402
import delegated_acts  # noqa: E402
from signed_decisions import signed  # noqa: E402
import epic_initiative  # noqa: E402
import groom_memory  # noqa: E402
import groomer  # noqa: E402
import linear_ops  # noqa: E402
import mandate  # noqa: E402
import mandate_cancel  # noqa: E402
import pipeline_act  # noqa: E402
import spoken_thread  # noqa: E402

PROPOSAL_CARD = "DRE-9000"
#: A standing card the proposal card rotated from: one of
#: `groom_memory.STANDING_CARDS`, which every reader back in time reads too.
PREVIOUS_CARD = groom_memory.STANDING_CARDS[-1]
PID = "abc1234def"
OTHER_PID = "fed4321cba"
PIPELINE = "user-pipeline-key"
PERSON = "user-a-person"
REPO = "bureau-pipeline"
#: 2026-12-12 12:00 PT.
NOW = datetime(2026, 12, 12, 20, 0, tzinfo=UTC)


def _iso(at: datetime) -> str:
    return at.isoformat(timespec="milliseconds").replace("+00:00", "Z")


# --------------------------------------------------------------------------- #
# a proposal comment in the posted form                                       #
# --------------------------------------------------------------------------- #


def verdict(word: str, *, refused: str | None = None) -> str:
    """One verify verdict line, rendered by the groomer's own renderer."""
    mark = {"verdict": word, "summary": "the export was retired in PR 812",
            "proof": [{"file": "scripts/export.py", "line": 3, "quote": "removed"}]}
    if word == "unverified":
        mark["reason"] = "the agent could not read the repo"
    if refused:
        mark["refused"] = refused
    return groomer._verdict_line(mark)


def proposal_body(pid: str, cancel, *, lane: str = "Intake", verify=None) -> str:
    """A groom proposal comment in the grammar `groomer.proposal_comment`
    posts: the marker, the heading, the lane line, the batch table, the
    `## Why each card is in the batch` blocks (a Cancel row's block only
    where `verify` gives it a verdict line) and `## Cancel, with reasons`.
    `cancel` is `[(card, reason)]` or `[(card, reason, repo)]`."""
    rows = [(c[0], c[1], c[2] if len(c) > 2 else REPO) for c in cancel]
    w = [f"{groomer.MARK} {groomer.PROPOSAL_TAG}: {pid}", "",
         f"# Groom proposal `{pid}` — cycle 12", "",
         f"{1 + len(rows)} cards of 9 in {lane} are proposed for cycle 12, in the "
         f"order below. Of those, 1 for Planning and {len(rows)} for Cancel. "
         "Nothing moves until you approve it.", "",
         "## The batch, in order", "",
         "| # | Card | Pri | Repo | Epic | Title | Why |",
         "| -- | -- | -- | -- | -- | -- | -- |",
         f"| 1 | DRE-500 | High | {REPO} | — | a planned card | it is wanted |", ""]
    w += [groomer.BATCH_REASONS_HEADING, "",
          "The same reasons as the table above, in full.", "",
          "### DRE-500", "- **Why:** it is wanted", ""]
    for card, reason, _repo in rows:
        if verify and card in verify:
            w += [f"### {card}", f"- **Why:** {reason}", verify[card], ""]
    if rows:
        w += [groomer.CANCEL_HEADING, "",
              "The rest of the same set: cards that no longer apply.", "",
              groomer.CANCEL_COLUMNS, "| -- | -- | -- | -- | -- | -- | -- |"]
        for i, (card, reason, repo) in enumerate(rows, 1):
            w.append(f"| {i} | {card} | — | {repo} | — | a title | {reason} |")
        w.append("")
    w += [groomer.VERIFIED_HEADING, "", "Verify step: 2 cards.", ""]
    return "\n".join(w)


def rec(body: str, at: datetime, *, by_pipeline: bool = True) -> dict:
    """One record in `linear_ops.comment_records`' shape."""
    return signed({"body": body, "authored_by_pipeline": by_pipeline, "created_at": _iso(at)})


def proposal(pid=PID, cancel=(("DRE-101", "shipped already under DRE-90"),), *,
             at=NOW - timedelta(hours=3), **kw) -> dict:
    return rec(proposal_body(pid, list(cancel), **kw), at)


def decision(tag: str, *, card=None, reason=None, at=NOW - timedelta(hours=1),
             by_pipeline=False, pid=PID) -> dict:
    return rec(groomer.decision_comment(tag, pid, card=card, reason=reason), at,
               by_pipeline=by_pipeline)


def repo_switch(tag: str, slug: str = REPO, *, at=NOW - timedelta(hours=1),
                by_pipeline=False) -> dict:
    return rec(f"{groomer.MARK} {tag}: {slug}", at, by_pipeline=by_pipeline)


def tally(pid: str, named: dict, *, at: datetime, by_pipeline=True) -> dict:
    lines = [f"{delegated_acts.TALLY_OPENER} {pid}"]
    lines += [f"{initiative}: {', '.join(cards)}" for initiative, cards in named.items()]
    return rec(pipeline_act.receipt("mandate-cancel-tally", "\n".join(lines)), at,
               by_pipeline=by_pipeline)


def issue(card: str, *, state="Intake", labels=(), child=False, repo=REPO) -> dict:
    names = [f"repo:{repo}", *labels]
    return {"id": f"uuid-{card}", "identifier": card, "title": "a card",
            "team": {"id": "team-1"},
            "state": {"id": f"st-{state}", "name": state,
                      "type": "canceled" if state == "Canceled" else "unstarted"},
            "labels": {"nodes": [{"name": n} for n in names]},
            "children": {"nodes": [{"id": "kid"}] if child else []},
            "project": None, "archivedAt": None}


def a_mandate(initiative: str = "Loops") -> mandate.Mandate:
    return mandate.Mandate(initiative=initiative, epics=3, cards_per_epic=10,
                           repos=(REPO,), ends=mandate.STANDING, kept_acts=(),
                           standing=True, comment_id="c-1",
                           signed_at="2026-11-01T17:00:00Z")


class FakeOps:
    """`linear_ops` as the cancellation calls it: whole threads, fresh card
    reads, comments and lane writes, each recorded."""

    def __init__(self, threads=None, issues=None, *, now=NOW):
        self.threads = {k: list(v) for k, v in (threads or {}).items()}
        self.issues = dict(issues or {})
        self.now = now
        self.read_threads: list[str] = []
        self.posted: list[tuple[str, str]] = []
        self.moves: list[tuple[str, str]] = []
        self.expects: list[tuple[str, tuple | None]] = []
        self.reads: list[str] = []

    def comment_records(self, card, *, whole_thread=False):
        assert whole_thread, "every thread is read whole"
        self.read_threads.append(card)
        return [dict(r) for r in self.threads.get(card, [])]

    def get_issue(self, card, *, fresh=False):
        self.reads.append(card)
        return self.issues[card]

    def cmd_comment(self, card, body, *flags):
        self.posted.append((card, body))
        self.threads.setdefault(card, []).append(rec(body, self.now))
        return None

    def cmd_state(self, card, lane, *flags, expect=None):
        self.expects.append((card, expect))
        self.moves.append((card, lane))
        self.issues[card] = issue(card, state=lane)
        return True

    def reopen_canceled(self, *a, **k):  # pragma: no cover — never reached here
        raise AssertionError("the cancellation never reopens a card")


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("GROOM_PROPOSAL_CARD", PROPOSAL_CARD)
    monkeypatch.setenv("MANDATE_CANCEL_LIVE", "true")
    monkeypatch.delenv("INTAKE_HOLD", raising=False)
    monkeypatch.delenv("BUREAU_READ", raising=False)
    monkeypatch.delenv(linear_ops.CARD_MAX_AGE_ENV, raising=False)
    # No restore is asked for in a pass whose tallies name no recent
    # card; where one does, the test that wants a thread says so.
    monkeypatch.setattr(spoken_thread, "read", lambda card: [])


def mandates(monkeypatch, by_card: dict):
    """`delegated_acts.mandates_for` answering per card, recording each ask."""
    asked = []

    def fake(cards, *, on):
        asked.append([c["identifier"] for c in cards])
        return {c["identifier"]: by_card.get(c["identifier"],
                                             mandate.NoMandate("no initiative"))
                for c in cards}
    monkeypatch.setattr(delegated_acts, "mandates_for", fake)
    return asked


def run_sweep(ops, now=NOW) -> list[str]:
    buf = io.StringIO()
    with redirect_stdout(buf):
        assert mandate_cancel.sweep(lops=ops, now=now) == 0
    return buf.getvalue().splitlines()


def line_for(lines, card) -> str:
    found = [ln for ln in lines if ln.startswith(f"mandate-cancel: {card} ")]
    assert len(found) == 1, lines
    return found[0]


def receipts(ops, opener=delegated_acts.CANCEL_OPENER):
    return [(c, b) for c, b in ops.posted if b.startswith(opener)]


# --------------------------------------------------------------------------- #
# the rows are the posted ones                                                #
# --------------------------------------------------------------------------- #


def test_a_posted_cancel_row_carries_only_four_keys():
    record = groomer.proposal_record(PID, [proposal()])
    assert record["lane"] == "Intake"
    assert [sorted(r) for r in record["cancel"]] == [
        ["identifier", "position", "reason", "repo"]]


def test_the_module_never_asks_the_proposal_time_guards():
    """Over a posted row the first always passes and the second always
    refuses, so the act asks neither: the groomer asked both when it built
    the list."""
    source = (ROOT / "scripts" / "mandate_cancel.py").read_text(encoding="utf-8")
    assert "cancel_refusal(" not in source
    assert "cancel_proof_refusal(" not in source


def test_destinations_are_canceled_and_intake():
    assert mandate_cancel.destinations() == ("Canceled", "Intake")
    assert mandate_cancel.RESTORE_LANE == "Intake"


# --------------------------------------------------------------------------- #
# live: canceled, receipt first                                               #
# --------------------------------------------------------------------------- #


def _one_row_board(**kw):
    return FakeOps({PROPOSAL_CARD: [proposal(**kw)]}, {"DRE-101": issue("DRE-101")})


def test_a_posted_row_under_a_live_mandate_is_canceled_receipt_first(monkeypatch):
    mandates(monkeypatch, {"DRE-101": a_mandate()})
    ops = _one_row_board()
    lines = run_sweep(ops)
    assert lines[0] == ("mandate-cancel: live — proposal abc1234def: 1 Cancel rows under "
                        "a mandate, 1 canceled, 0 refused")
    assert line_for(lines, "DRE-101") == (
        "mandate-cancel: DRE-101 canceled — Loops, 1 of 10 this week")
    assert ops.moves == [("DRE-101", "Canceled")]
    (card, body), = receipts(ops)
    assert card == "DRE-101"
    # The receipt is on the card before its lane changes.
    assert ops.posted.index((card, body)) == 0
    first = body.split("\n")[0]
    assert first == ("🗑 mandate-cancel: DRE-101 — canceled by the groomer under the "
                     "mandate of Loops; restorable until 2027-01-11 PT")
    assert "**Reason:** shipped already under DRE-90" in body
    assert "**From:** Intake" in body
    assert "**Week:** 1 of 10 for Loops" in body
    assert decided_for_you.kind_of(body) == "groomer-canceled"
    assert pipeline_act.read_trailer(body.split("\n")[-1])["act"] == "mandate-cancel"


def test_the_receipt_says_how_to_restore_by_its_pt_date(monkeypatch):
    mandates(monkeypatch, {"DRE-101": a_mandate()})
    ops = _one_row_board()
    # 2026-12-13 07:30 UTC is still 2026-12-12 in PT: the date is Pacific.
    run_sweep(ops, now=datetime(2026, 12, 13, 7, 30, tzinfo=UTC))
    (_card, body), = receipts(ops)
    assert ("**To restore:** write on this card in the console (Write on this card) "
            "by 2027-01-11 PT and it goes back to Intake") in body.split("\n")


def test_a_live_pass_that_cancels_posts_one_tally_on_the_proposal_card(monkeypatch):
    mandates(monkeypatch, {"DRE-101": a_mandate(), "DRE-102": a_mandate("Growth")})
    ops = FakeOps({PROPOSAL_CARD: [proposal(cancel=[("DRE-101", "done"),
                                                    ("DRE-102", "obsolete")])]},
                  {"DRE-101": issue("DRE-101"), "DRE-102": issue("DRE-102")})
    run_sweep(ops)
    tallies = receipts(ops, delegated_acts.TALLY_OPENER)
    assert len(tallies) == 1
    card, body = tallies[0]
    assert card == PROPOSAL_CARD
    assert body.split("\n")[:3] == [f"🗑 mandate-cancel-tally: {PID}",
                                    "Loops: DRE-101", "Growth: DRE-102"]


def test_with_both_proposal_time_guards_raising_a_posted_row_is_still_canceled(monkeypatch):
    def boom(*_a, **_k):
        raise AssertionError("asked a guard the posted row cannot answer")
    monkeypatch.setattr(groomer, "cancel_refusal", boom)
    monkeypatch.setattr(groomer, "cancel_proof_refusal", boom)
    mandates(monkeypatch, {"DRE-101": a_mandate()})
    ops = _one_row_board()
    run_sweep(ops)
    assert ops.moves == [("DRE-101", "Canceled")]


def test_at_most_per_pass_cards_are_canceled(monkeypatch):
    cards = [f"DRE-{n}" for n in range(201, 213)]
    mandates(monkeypatch, {c: a_mandate(f"Init {c}") for c in cards})
    ops = FakeOps({PROPOSAL_CARD: [proposal(cancel=[(c, "done") for c in cards])]},
                  {c: issue(c) for c in cards})
    lines = run_sweep(ops)
    assert len(ops.moves) == 10
    assert "past this pass's limit of 10" in line_for(lines, "DRE-211")


# --------------------------------------------------------------------------- #
# shadow                                                                      #
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("value", ["", "false", "True", "1", " true", None])
def test_with_the_switch_anything_but_true_nothing_is_posted_or_moved(monkeypatch, value):
    if value is None:
        monkeypatch.delenv("MANDATE_CANCEL_LIVE", raising=False)
    else:
        monkeypatch.setenv("MANDATE_CANCEL_LIVE", value)
    mandates(monkeypatch, {"DRE-101": a_mandate()})
    ops = FakeOps({PROPOSAL_CARD: [proposal(cancel=[("DRE-101", "done"),
                                                    ("DRE-102", "done")])]},
                  {"DRE-101": issue("DRE-101"), "DRE-102": issue("DRE-102")})
    lines = run_sweep(ops)
    assert lines[0] == ("mandate-cancel: shadow — proposal abc1234def: 1 Cancel rows "
                        "under a mandate, 1 would cancel, 1 refused")
    assert line_for(lines, "DRE-101") == (
        "mandate-cancel: DRE-101 would cancel — Loops, 1 of 10 this week")
    assert line_for(lines, "DRE-102").startswith("mandate-cancel: DRE-102 refused — ")
    assert ops.posted == [] and ops.moves == []
    assert not any(ln.startswith("shadow-run:") for ln in lines)


def test_with_no_proposal_card_nothing_is_read_and_nothing_moves(monkeypatch):
    monkeypatch.setenv("GROOM_PROPOSAL_CARD", "")
    asked = mandates(monkeypatch, {})
    ops = _one_row_board()
    lines = run_sweep(ops)
    assert lines == ["mandate-cancel: live — no proposal card: GROOM_PROPOSAL_CARD "
                     "names none; nothing read, nothing moved"]
    assert ops.read_threads == [] and ops.reads == [] and asked == []
    assert ops.posted == [] and ops.moves == []


def test_the_module_writes_no_card_id_of_its_own():
    source = (ROOT / "scripts" / "mandate_cancel.py").read_text(encoding="utf-8")
    code = re.sub(r'"""(?:.|\n)*?"""', "", source)
    code = "\n".join(ln.split("#", 1)[0] for ln in code.splitlines())
    assert not re.search(r"DRE-\d", code), "a card id written in the module"


# --------------------------------------------------------------------------- #
# the proposal it reads                                                       #
# --------------------------------------------------------------------------- #


def test_a_proposal_for_another_lane_posted_after_is_never_read(monkeypatch):
    mandates(monkeypatch, {"DRE-101": a_mandate(), "DRE-301": a_mandate()})
    ops = FakeOps({PROPOSAL_CARD: [
        proposal(),
        proposal(OTHER_PID, [("DRE-301", "obsolete")], lane="Planning",
                 at=NOW - timedelta(hours=1)),
    ]}, {"DRE-101": issue("DRE-101"), "DRE-301": issue("DRE-301")})
    lines = run_sweep(ops)
    assert lines[0].startswith(f"mandate-cancel: live — proposal {PID}:")
    assert ops.moves == [("DRE-101", "Canceled")]
    assert "DRE-301" not in ops.reads


def test_a_proposal_a_person_posted_is_never_read(monkeypatch):
    mandates(monkeypatch, {"DRE-101": a_mandate()})
    ops = FakeOps({PROPOSAL_CARD: [rec(proposal_body(PID, [("DRE-101", "x")]),
                                       NOW, by_pipeline=False)]},
                  {"DRE-101": issue("DRE-101")})
    lines = run_sweep(ops)
    assert lines[0] == (f"mandate-cancel: live — no Intake proposal on {PROPOSAL_CARD}; "
                        "nothing canceled")
    assert ops.moves == []


# --------------------------------------------------------------------------- #
# the rows it refuses                                                         #
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("case,why", [
    ("no-mandate", "no mandate: repo bureau-pipeline is not in the mandate"),
    ("excluded", "the CEO excluded it"),
    ("held", "the CEO held it"),
    ("child", "it has a child"),
    ("left-intake", "no longer in Intake — it is in Planning"),
    ("hand-built", "hand-built"),
    ("sandbox", "sandbox card"),
    ("intake-hold", "the Intake hold is set"),
])
def test_a_row_that_fails_a_condition_is_not_canceled(monkeypatch, case, why):
    found = {"DRE-101": a_mandate()}
    thread = [proposal()]
    card = issue("DRE-101")
    if case == "no-mandate":
        found = {"DRE-101": mandate.NoMandate("repo bureau-pipeline is not in the mandate")}
    elif case == "excluded":
        thread.append(decision(groomer.EXCLUDE_TAG, card="DRE-101"))
    elif case == "held":
        thread.append(decision(groomer.HOLD_TAG, card="DRE-101"))
    elif case == "child":
        card = issue("DRE-101", child=True)
    elif case == "left-intake":
        card = issue("DRE-101", state="Planning")
    elif case == "hand-built":
        card = issue("DRE-101", labels=("hand-built",))
    elif case == "sandbox":
        card = issue("DRE-101", labels=("repo:agent-bureau-demo",))
    elif case == "intake-hold":
        monkeypatch.setenv("INTAKE_HOLD", "2026-12-01")
    mandates(monkeypatch, found)
    ops = FakeOps({PROPOSAL_CARD: thread}, {"DRE-101": card})
    lines = run_sweep(ops)
    assert line_for(lines, "DRE-101").startswith(f"mandate-cancel: DRE-101 refused — {why}")
    assert ops.posted == [] and ops.moves == []


def test_an_exclusion_by_the_pipelines_own_identity_holds_nothing_back(monkeypatch):
    mandates(monkeypatch, {"DRE-101": a_mandate()})
    ops = FakeOps({PROPOSAL_CARD: [
        proposal(), decision(groomer.EXCLUDE_TAG, card="DRE-101", by_pipeline=True)]},
        {"DRE-101": issue("DRE-101")})
    run_sweep(ops)
    assert ops.moves == [("DRE-101", "Canceled")]


def test_an_exclusion_about_another_proposal_holds_nothing_back(monkeypatch):
    mandates(monkeypatch, {"DRE-101": a_mandate()})
    ops = FakeOps({PROPOSAL_CARD: [
        proposal(), decision(groomer.EXCLUDE_TAG, card="DRE-101", pid=OTHER_PID)]},
        {"DRE-101": issue("DRE-101")})
    run_sweep(ops)
    assert ops.moves == [("DRE-101", "Canceled")]


# the repo switch


def test_a_repo_held_after_the_proposal_keeps_its_row(monkeypatch):
    mandates(monkeypatch, {"DRE-101": a_mandate()})
    ops = FakeOps({PROPOSAL_CARD: [proposal(), repo_switch(groomer.REPO_HOLD_TAG)]},
                  {"DRE-101": issue("DRE-101")})
    lines = run_sweep(ops)
    assert line_for(lines, "DRE-101") == (
        "mandate-cancel: DRE-101 refused — repo held: bureau-pipeline")
    assert ops.posted == [] and ops.moves == []


def test_a_release_after_the_hold_lets_the_row_be_canceled(monkeypatch):
    mandates(monkeypatch, {"DRE-101": a_mandate()})
    ops = FakeOps({PROPOSAL_CARD: [
        proposal(), repo_switch(groomer.REPO_HOLD_TAG, at=NOW - timedelta(hours=2)),
        repo_switch(groomer.REPO_RELEASE_TAG)]}, {"DRE-101": issue("DRE-101")})
    run_sweep(ops)
    assert ops.moves == [("DRE-101", "Canceled")]


def test_a_hold_the_pipeline_wrote_keeps_nothing_back(monkeypatch):
    mandates(monkeypatch, {"DRE-101": a_mandate()})
    ops = FakeOps({PROPOSAL_CARD: [proposal(),
                                   repo_switch(groomer.REPO_HOLD_TAG, by_pipeline=True)]},
                  {"DRE-101": issue("DRE-101")})
    run_sweep(ops)
    assert ops.moves == [("DRE-101", "Canceled")]


# the CEO's addition


def test_a_row_the_ceo_added_is_refused_and_neither_canceled_nor_moved(monkeypatch):
    asked = mandates(monkeypatch, {"DRE-101": a_mandate()})
    ops = FakeOps({PROPOSAL_CARD: [proposal(), decision(groomer.ADD_TAG, card="DRE-101")]},
                  {"DRE-101": issue("DRE-101")})
    lines = run_sweep(ops)
    assert line_for(lines, "DRE-101") == "mandate-cancel: DRE-101 refused — the CEO added it"
    assert ops.posted == [] and ops.moves == []
    assert asked in ([], [[]])


@pytest.mark.parametrize("before", [None, groomer.EXCLUDE_TAG])
def test_a_typed_addition_keeps_a_row_and_moves_it_nowhere(monkeypatch, before):
    mandates(monkeypatch, {"DRE-101": a_mandate()})
    typed = [{"body": groomer.decision_comment(tag, PID, card="DRE-101"),
              "authored_by_pipeline": False,
              "created_at": _iso(NOW - timedelta(minutes=60 - n))}
             for n, tag in enumerate(t for t in (before, groomer.ADD_TAG) if t)]
    ops = FakeOps({PROPOSAL_CARD: [proposal(), *typed]}, {"DRE-101": issue("DRE-101")})
    assert line_for(run_sweep(ops), "DRE-101") == (
        "mandate-cancel: DRE-101 refused — a typed `groom-added` keeps it")
    assert ops.posted == [] and ops.moves == []


# the CEO's decline


def test_a_declined_proposal_cancels_and_tallies_nothing(monkeypatch):
    mandates(monkeypatch, {"DRE-101": a_mandate(), "DRE-102": a_mandate()})
    ops = FakeOps({PROPOSAL_CARD: [
        proposal(cancel=[("DRE-101", "done"), ("DRE-102", "done")]),
        decision(groomer.DECLINE_TAG, reason="not this week")]},
        {"DRE-101": issue("DRE-101"), "DRE-102": issue("DRE-102")})
    lines = run_sweep(ops)
    for card in ("DRE-101", "DRE-102"):
        assert line_for(lines, card) == (
            f"mandate-cancel: {card} refused — the CEO declined proposal {PID}")
    assert ops.posted == [] and ops.moves == []


def test_an_approval_after_the_decline_lifts_it(monkeypatch):
    mandates(monkeypatch, {"DRE-101": a_mandate()})
    ops = FakeOps({PROPOSAL_CARD: [
        proposal(), decision(groomer.DECLINE_TAG, reason="no", at=NOW - timedelta(hours=2)),
        decision(groomer.APPROVAL_TAG)]}, {"DRE-101": issue("DRE-101")})
    run_sweep(ops)
    assert ops.moves == [("DRE-101", "Canceled")]


def test_a_decline_the_pipeline_wrote_holds_nothing_back(monkeypatch):
    mandates(monkeypatch, {"DRE-101": a_mandate()})
    ops = FakeOps({PROPOSAL_CARD: [
        proposal(), decision(groomer.DECLINE_TAG, reason="no", by_pipeline=True)]},
        {"DRE-101": issue("DRE-101")})
    run_sweep(ops)
    assert ops.moves == [("DRE-101", "Canceled")]


def test_a_card_canceled_once_from_this_proposal_is_not_canceled_again(monkeypatch):
    """Restored to Intake after the act canceled it: the proposal still
    lists it, and the tally says this proposal already took it once."""
    mandates(monkeypatch, {"DRE-101": a_mandate()})
    ops = FakeOps({PROPOSAL_CARD: [
        proposal(at=NOW - timedelta(days=2)),
        tally(PID, {"Loops": ["DRE-101"]}, at=NOW - timedelta(days=2))]},
        {"DRE-101": issue("DRE-101")})
    lines = run_sweep(ops)
    assert line_for(lines, "DRE-101") == (
        f"mandate-cancel: DRE-101 refused — already canceled once from proposal {PID}")
    assert ops.moves == []


def threads_as_voices(monkeypatch, ops):
    """`spoken_thread.read` over the fake's own threads: what the pipeline's
    key posted reads as the pipeline, anything else as a person."""
    def read(card):
        return [spoken_thread.Voice(
            kind=spoken_thread.PIPELINE if r["authored_by_pipeline"] else spoken_thread.PERSON,
            label="", created_at=r["created_at"], body=r["body"])
            for r in ops.threads.get(card, [])]
    monkeypatch.setattr(spoken_thread, "read", read)


def test_a_restored_card_is_not_canceled_again_from_a_later_proposal(monkeypatch):
    """Canceled from one proposal, restored, then listed again by the next
    proposal under a new id: the restore stands, and no second receipt is
    posted on the card."""
    mandates(monkeypatch, {"DRE-101": a_mandate()})
    first = NOW - timedelta(days=10)
    ops = FakeOps({PROPOSAL_CARD: [proposal(at=first - timedelta(hours=3))]},
                  {"DRE-101": issue("DRE-101")}, now=first)
    threads_as_voices(monkeypatch, ops)
    run_sweep(ops, now=first)
    assert ops.moves == [("DRE-101", "Canceled")]
    # The CEO's word brought it back a day ago.
    ops.now = NOW - timedelta(days=1)
    ops.issues["DRE-101"] = issue("DRE-101")
    ops.cmd_comment("DRE-101", pipeline_act.receipt(
        "mandate-cancel-restored",
        f"{delegated_acts.RESTORED_OPENER} DRE-101 — back to Intake"))
    # The groomer's next cycle lists it again, under a new id.
    ops.threads[PROPOSAL_CARD].append(proposal(pid="fed4321cba",
                                               at=NOW - timedelta(hours=3)))
    ops.now = NOW
    lines = run_sweep(ops)
    assert line_for(lines, "DRE-101").startswith("mandate-cancel: DRE-101 refused — ")
    assert "a restored card stays restored" in line_for(lines, "DRE-101")
    assert ops.moves == [("DRE-101", "Canceled")]
    assert len(receipts(ops)) == 1


class RefusingOps(FakeOps):
    """A lane write a guard refuses: the card stays where it is."""

    def cmd_state(self, card, lane, *flags, expect=None):
        self.expects.append((card, expect))
        return False


def test_a_refused_lane_write_posts_no_second_receipt_on_the_next_pass(monkeypatch):
    """The receipt goes first, the move is refused and the card stays in
    Intake: the next pass reads the receipt standing and posts no other, so
    the CEO's list never gains a second cancellation that did not happen."""
    mandates(monkeypatch, {"DRE-101": a_mandate()})
    ops = RefusingOps({PROPOSAL_CARD: [proposal()]}, {"DRE-101": issue("DRE-101")},
                      now=NOW - timedelta(hours=1))
    threads_as_voices(monkeypatch, ops)
    lines = run_sweep(ops, now=NOW - timedelta(hours=1))
    assert line_for(lines, "DRE-101") == (
        "mandate-cancel: DRE-101 refused — the move to Canceled was refused; "
        "its receipt stands")
    assert len(receipts(ops)) == 1
    ops.now = NOW
    lines = run_sweep(ops)
    assert "never canceled twice" in line_for(lines, "DRE-101")
    assert len(receipts(ops)) == 1
    assert len(ops.expects) == 1
    assert not receipts(ops, delegated_acts.TALLY_OPENER)


def test_the_lane_write_is_conditional_on_the_card_still_in_intake(monkeypatch):
    mandates(monkeypatch, {"DRE-101": a_mandate()})
    ops = _one_row_board()
    run_sweep(ops)
    assert ops.expects == [("DRE-101", ("Intake",))]


def test_a_card_a_tally_already_named_this_week_is_counted_once(monkeypatch):
    """Nine others and the row's own card tallied this week, from another
    proposal: the row is the tenth, not the eleventh."""
    mandates(monkeypatch, {"DRE-101": a_mandate()})
    ops = FakeOps({PROPOSAL_CARD: [
        tally("fed4321cba", {"Loops": ["DRE-101", *_cards(501, 9)]},
              at=NOW - timedelta(days=2)),
        proposal()]}, {"DRE-101": issue("DRE-101")})
    lines = run_sweep(ops)
    assert line_for(lines, "DRE-101") == (
        "mandate-cancel: DRE-101 canceled — Loops, 10 of 10 this week")


def test_the_module_calls_no_private_name_of_the_shared_library():
    source = (ROOT / "scripts" / "mandate_cancel.py").read_text(encoding="utf-8")
    assert "delegated_acts._" not in source
    assert callable(delegated_acts.with_repo)


# --------------------------------------------------------------------------- #
# the week's count and the check                                              #
# --------------------------------------------------------------------------- #


def _cards(first: int, n: int) -> list[str]:
    return [f"DRE-{first + i}" for i in range(n)]


def _week_board(row_verify=None, *, current=4, previous=6, extra_rows=(), old=0):
    """`previous` cancellations for Loops tallied on the previous standing
    card and `current` on this one, inside the last 7 days; `old` more
    eight days ago, which count for nothing."""
    verify = {"DRE-111": row_verify} if row_verify else None
    rows = [("DRE-111", "obsolete since PR 812"), *extra_rows]
    threads = {
        PREVIOUS_CARD: [tally("0ld0001", {"Loops": _cards(600, previous)},
                              at=NOW - timedelta(days=5))] if previous else [],
        PROPOSAL_CARD: [
            *([tally("0ld0002", {"Loops": _cards(700, current)},
                     at=NOW - timedelta(days=1))] if current else []),
            *([tally("0ld0003", {"Loops": _cards(800, old)},
                     at=NOW - timedelta(days=8))] if old else []),
            proposal(cancel=rows, verify=verify)],
    }
    issues = {r[0]: issue(r[0]) for r in rows}
    return FakeOps(threads, issues)


def test_six_on_the_previous_card_and_four_on_this_one_make_the_next_the_eleventh(monkeypatch):
    mandates(monkeypatch, {"DRE-111": a_mandate()})
    ops = _week_board(verdict("obsolete"), old=5)
    lines = run_sweep(ops)
    assert PREVIOUS_CARD in ops.read_threads and PROPOSAL_CARD in ops.read_threads
    assert line_for(lines, "DRE-111") == (
        "mandate-cancel: DRE-111 canceled — Loops, 11 of 10 this week")


def test_under_the_cap_a_row_is_canceled_with_no_check(monkeypatch):
    mandates(monkeypatch, {"DRE-111": a_mandate()})
    ops = _week_board(current=3)
    lines = run_sweep(ops)
    assert line_for(lines, "DRE-111").endswith("Loops, 10 of 10 this week")
    (_card, body), = receipts(ops)
    assert delegated_acts.CHECK_PREFIX not in body, "no agreeing line, no Check line"


def test_under_the_cap_an_agreeing_line_is_quoted_anyway(monkeypatch):
    mandates(monkeypatch, {"DRE-111": a_mandate()})
    line = verdict("done-elsewhere")
    ops = _week_board(line, current=0, previous=0)
    run_sweep(ops)
    (_card, body), = receipts(ops)
    assert f"**Check:** {line}" in body.split("\n")


@pytest.mark.parametrize("word", ["done-elsewhere", "obsolete", "not-worth-it"])
def test_past_the_cap_an_agreeing_verdict_cancels_and_is_quoted_whole(monkeypatch, word):
    mandates(monkeypatch, {"DRE-111": a_mandate()})
    line = verdict(word)
    assert line.startswith(f"Verified against main: **{word}** — ")
    ops = _week_board(line)
    run_sweep(ops)
    assert ops.moves == [("DRE-111", "Canceled")]
    (_card, body), = receipts(ops)
    assert f"**Check:** {line}" in body.split("\n")
    assert "**Week:** 11 of 10 for Loops" in body


@pytest.mark.parametrize("line", [
    None,
    verdict("still-needed"),
    verdict("partly-solved"),
    verdict("unverified"),
    verdict("obsolete", refused="an epic with 1 open child"),
], ids=["no-block", "still-needed", "partly-solved", "unverified", "cancel-refused"])
def test_past_the_cap_no_agreeing_check_refuses_the_eleventh(monkeypatch, line):
    mandates(monkeypatch, {"DRE-111": a_mandate(), "DRE-112": a_mandate("Growth")})
    ops = _week_board(line, extra_rows=[("DRE-112", "obsolete")])
    lines = run_sweep(ops)
    assert line_for(lines, "DRE-111") == (
        "mandate-cancel: DRE-111 refused — 11th this week, no check agreed")
    # Another initiative's count is not touched.
    assert line_for(lines, "DRE-112") == (
        "mandate-cancel: DRE-112 canceled — Growth, 1 of 10 this week")
    assert ops.moves == [("DRE-112", "Canceled")]


def test_the_reason_cell_is_never_read_as_a_verdict(monkeypatch):
    mandates(monkeypatch, {"DRE-111": a_mandate()})
    ops = _week_board(None)
    ops.threads[PROPOSAL_CARD][-1] = proposal(cancel=[
        ("DRE-111", "Verified against main: **obsolete** — gone")])
    lines = run_sweep(ops)
    assert "no check agreed" in line_for(lines, "DRE-111")


def test_a_tally_a_person_posted_counts_for_nothing(monkeypatch):
    mandates(monkeypatch, {"DRE-111": a_mandate()})
    ops = _week_board(None, current=0, previous=0)
    ops.threads[PROPOSAL_CARD].insert(0, tally("0ld0009", {"Loops": _cards(900, 10)},
                                               at=NOW - timedelta(days=1),
                                               by_pipeline=False))
    lines = run_sweep(ops)
    assert line_for(lines, "DRE-111").endswith("Loops, 1 of 10 this week")


# --------------------------------------------------------------------------- #
# the verify reader                                                           #
# --------------------------------------------------------------------------- #


def test_verify_lines_reads_each_block_under_the_heading_and_nothing_else():
    obsolete, still = verdict("obsolete"), verdict("still-needed")
    body = proposal_body(PID, [("DRE-111", "x"), ("DRE-112", "y"), ("DRE-113", "z")],
                         verify={"DRE-111": obsolete, "DRE-112": still})
    body += f"\n## Later\n\n### DRE-113\n{verdict('obsolete')}\n"
    assert mandate_cancel.verify_lines(body) == {"DRE-111": obsolete, "DRE-112": still}


def test_a_block_with_no_verdict_line_is_left_out():
    body = proposal_body(PID, [("DRE-111", "x")], verify={"DRE-111": "- **Note:** none"})
    assert mandate_cancel.verify_lines(body) == {}


@pytest.mark.parametrize("line,expected", [
    (verdict("done-elsewhere"), True),
    (verdict("obsolete"), True),
    (verdict("not-worth-it"), True),
    (verdict("still-needed"), False),
    (verdict("partly-solved"), False),
    (verdict("unverified"), False),
    (verdict("obsolete", refused="an epic"), False),
    ("Verified against main: obsolete", False),
])
def test_agreed_reads_the_word_between_the_first_pair_of_stars(line, expected):
    assert mandate_cancel.agreed(line) is expected


# --------------------------------------------------------------------------- #
# restore — through the real reopen, Linear stubbed only at `gql`             #
# --------------------------------------------------------------------------- #

STATES = {
    "Intake": ("st-intake", "unstarted"),
    "Planning": ("st-planning", "unstarted"),
    "Done": ("st-done", "completed"),
    "Canceled": ("st-canceled", "canceled"),
}
OPENSSL = V.capable_openssl()


def _node(name):
    sid, stype = STATES[name]
    return {"id": sid, "name": name, "type": stype}


class Linear:
    """A few cards, served at the GraphQL transport the way Linear answers:
    comments and history newest first. A state write prepends its history
    entry; a comment lands as the pipeline's."""

    def __init__(self):
        self.cards: dict[str, dict] = {}
        self.updates: list[tuple[str, str]] = []
        self.created: list[tuple[str, str]] = []
        self.queries: list[str] = []

    def card(self, ident, *, current="Intake", comments=(), history=(), archived=None):
        self.cards[ident] = {"current": current, "comments": list(comments),
                             "history": list(history), "archived": archived}
        return self.cards[ident]

    def _get(self, ident):
        return self.cards.setdefault(ident, {"current": "Intake", "comments": [],
                                             "history": [], "archived": None})

    def _by_uuid(self, uuid):
        return uuid[len("uuid-"):]

    def _move(self, ident, to):
        c = self._get(ident)
        c["history"].insert(0, {"createdAt": _iso(datetime.now(UTC)),
                                "fromState": _node(c["current"]), "toState": _node(to)})
        c["current"] = to

    def gql(self, query, variables=None, **_kw):
        v = variables or {}
        q = " ".join(query.split())
        self.queries.append(q)
        if "issueUpdate" in q:
            ident = self._by_uuid(v["id"])
            name = next(n for n, (sid, _t) in STATES.items()
                        if sid == v["input"]["stateId"])
            self.updates.append((ident, v["input"]["stateId"]))
            if name != self._get(ident)["current"]:
                self._move(ident, name)
            return {"issueUpdate": {"success": True}}
        if "commentCreate" in q:
            ident = self._by_uuid(v["input"]["issueId"])
            self.created.append((ident, v["input"]["body"]))
            self._get(ident)["comments"].append(
                {"body": v["input"]["body"], "createdAt": _iso(datetime.now(UTC)),
                 "user": {"id": PIPELINE}})
            return {"commentCreate": {"success": True}}
        if "viewer" in q:
            return {"viewer": {"id": PIPELINE}}
        if "workflowStates" in q:
            return {"workflowStates": {"nodes": [_node(n) for n in STATES]}}
        if "issues(" in q:
            nodes = []
            for number in v.get("numbers") or []:
                ident = f"DRE-{number}"
                c = self._get(ident)
                node = {"id": f"uuid-{ident}", "identifier": ident, "title": "a card",
                        "description": "", "state": {"name": c["current"]},
                        "labels": {"nodes": []}, "children": {"nodes": []}}
                if "history(" in q:
                    node["history"] = {"pageInfo": {"hasNextPage": False}, "nodes": [
                        {"createdAt": e["createdAt"],
                         "fromState": {"name": e["fromState"]["name"]},
                         "toState": {"name": e["toState"]["name"]}}
                        for e in c["history"]]}
                if "comments(" in q:
                    node["comments"] = {"pageInfo": {"hasNextPage": False, "endCursor": None},
                                        "nodes": list(reversed(c["comments"]))}
                nodes.append(node)
            return {"issues": {"nodes": nodes}}
        if "issue(id: $id) { history(" in q:
            return {"issue": {"history": {"nodes": self._get(v["id"])["history"][:10]}}}
        if "issue(id: $id) { id identifier title team" in q:
            c = self._get(v["id"])
            return {"issue": {
                "id": f"uuid-{v['id']}", "identifier": v["id"], "title": "a card",
                "team": {"id": "team-1"}, "state": _node(c["current"]),
                "labels": {"nodes": []}, "children": {"nodes": []}, "project": None,
                "archivedAt": c["archived"]}}
        raise AssertionError(f"unexpected gql query: {q}")


@pytest.fixture
def linear(monkeypatch):
    """Linear at its transport, and nothing of `linear_ops` patched: the
    console's key is the test key, so a console answer verifies as it would
    on the runner."""
    if OPENSSL is None:
        if os.environ.get("CI"):
            pytest.fail("no Ed25519-capable openssl on a CI runner")
        pytest.skip("no Ed25519-capable openssl on this machine")
    monkeypatch.setenv("OPENSSL_BIN", OPENSSL)
    monkeypatch.setattr(console_receipt, "_OPENSSL", None, raising=False)
    monkeypatch.setattr(spoken_thread, "_VERIFIER", console_receipt.Verifier(
        key_loader=lambda: console_receipt.PublicKey.from_b64(V.PUBLIC_KEY_B64)))
    monkeypatch.setattr(groomer, "_VERIFIER", console_receipt.Verifier(
        key_loader=lambda: console_receipt.PublicKey.from_b64(V.PUBLIC_KEY_B64)))
    monkeypatch.setattr(spoken_thread, "read", _REAL_READ)
    monkeypatch.setenv("LINEAR_API_KEY", "test-key")
    linear_ops._card_memo.clear()
    linear_ops.reset_pass_cache()
    linear_ops._budget["viewers"].clear()
    fake = Linear()
    monkeypatch.setattr(linear_ops, "gql", fake.gql)
    return fake


_REAL_READ = spoken_thread.read


def cancel_receipt(card, at, *, frm="Intake", by=PIPELINE) -> dict:
    detail = (f"{delegated_acts.CANCEL_OPENER} {card} — canceled by the groomer under the "
              f"mandate of Loops; restorable until 2027-01-11 PT\n**Reason:** done\n"
              f"**From:** {frm}\n**Week:** 1 of 10 for Loops\n**To restore:** write on "
              f"this card in the console (Write on this card) by 2027-01-11 PT and it goes "
              f"back to Intake")
    return {"body": pipeline_act.receipt("mandate-cancel", detail),
            "createdAt": _iso(at), "user": {"id": by}}


def canceled(fake: Linear, card="DRE-4242", *, age=timedelta(days=29), frm="Intake",
             later=lambda at: [], archived=None):
    """A card the act canceled `age` ago: its receipt, then the one move
    Intake → Canceled two seconds later, then whatever `later` adds."""
    at = datetime.now(UTC) - age
    history = [{"createdAt": _iso(at + timedelta(seconds=2)), "fromState": _node("Intake"),
                "toState": _node("Canceled")},
               {"createdAt": _iso(at - timedelta(days=5)), "fromState": _node("Planning"),
                "toState": _node("Intake")}]
    fake.card(card, current="Canceled", history=history, archived=archived,
              comments=[cancel_receipt(card, at, frm=frm), *later(at)])
    return at


def run_restore(card="DRE-4242") -> list[str]:
    buf = io.StringIO()
    with redirect_stdout(buf):
        mandate_cancel.main(["restore", card])
    return [ln for ln in buf.getvalue().splitlines() if ln.startswith("mandate-cancel:")]


def test_restore_puts_a_card_canceled_29_days_ago_back_in_intake(linear):
    canceled(linear)
    lines = run_restore()
    assert lines == ["mandate-cancel: DRE-4242 restored to Intake — dispatch"]
    assert linear.updates == [("DRE-4242", "st-intake")]
    assert linear.cards["DRE-4242"]["current"] == "Intake"
    (card, body), = linear.created
    assert card == "DRE-4242"
    assert body.split("\n")[0] == "↩️ mandate-cancel-restored: DRE-4242 — back to Intake"
    assert pipeline_act.read_trailer(body.split("\n")[-1])["act"] == "mandate-cancel-restored"


def _refused(linear, lines, why):
    assert len(lines) == 1 and lines[0].startswith("mandate-cancel: DRE-4242 not restored — "), lines
    assert why in lines[0], lines
    assert linear.updates == [] and linear.created == []
    assert not [q for q in linear.queries if "Unarchive" in q or "unarchive" in q]


def test_restore_refuses_a_card_canceled_31_days_ago(linear):
    canceled(linear, age=timedelta(days=31))
    _refused(linear, run_restore(), "more than 30 days ago")


def test_a_refused_restore_exits_one_and_a_restore_exits_zero(linear):
    """The operator's dispatch shows red when it moved nothing."""
    canceled(linear, card="DRE-4242", age=timedelta(days=31))
    canceled(linear, card="DRE-4243")
    with redirect_stdout(io.StringIO()):
        assert mandate_cancel.main(["restore", "DRE-4242"]) == 1
        assert mandate_cancel.main(["restore", "DRE-4243"]) == 0
    assert linear.updates == [("DRE-4243", "st-intake")]


def test_restore_refuses_a_card_with_no_receipt(linear):
    linear.card("DRE-4242", current="Canceled", comments=[
        {"body": "a note", "createdAt": _iso(datetime.now(UTC) - timedelta(days=3)),
         "user": {"id": PIPELINE}}])
    _refused(linear, run_restore(), "no pipeline-authored 🗑 mandate-cancel: receipt")


def test_restore_refuses_an_archived_card_and_sends_no_unarchive(linear):
    canceled(linear, archived="2026-12-01T10:00:00.000Z")
    _refused(linear, run_restore(), "archived at 2026-12-01 02:00 PT")


def test_restore_refuses_a_receipt_from_a_lane_other_than_intake(linear):
    canceled(linear, frm="Planning")
    _refused(linear, run_restore(), "**From:** lane is Planning, not Intake")


def test_restore_refuses_a_card_no_longer_canceled(linear):
    canceled(linear)
    linear.cards["DRE-4242"]["current"] = "Intake"
    _refused(linear, run_restore(), "it is in Intake, not Canceled")


def test_a_refusal_the_reopen_prints_becomes_the_not_restored_line(linear):
    """A person reopened and canceled it again since: our pre-checks pass,
    and the reopen's own history read refuses."""
    canceled(linear)
    now = datetime.now(UTC)
    linear.cards["DRE-4242"]["history"][:0] = [
        {"createdAt": _iso(now - timedelta(days=2)), "fromState": _node("Planning"),
         "toState": _node("Canceled")},
        {"createdAt": _iso(now - timedelta(days=3)), "fromState": _node("Canceled"),
         "toState": _node("Planning")}]
    _refused(linear, run_restore(), "3 lane move(s) since its receipt")


# the sweep's restores


def console_answer(card: str, text: str, at: datetime, *, edit: bool = False) -> dict:
    """The CEO's words on the card from the console, signed with the test key
    five seconds before Linear stamps them; `edit` changes a word after
    signing, so the receipt is refused."""
    signed_at = (at - timedelta(seconds=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    digest = console_receipt.answer_sha256(text)
    sig = V.b64url(V.sign(console_receipt.answer_signed_bytes(
        card, digest, V.ANSWER_USER, signed_at), openssl=OPENSSL))
    body = f"{text}\n\n" + console_receipt.answer_trailer(
        card=card, sha256=digest, user=V.ANSWER_USER, at=signed_at, kid=V.KID, sig=sig)
    if edit:
        body = body.replace(text, text + " — and more", 1)
    return {"body": body, "createdAt": _iso(at), "user": {"id": PIPELINE}}


def console_decision(marker: str, at: datetime, *, pid: str = PID) -> dict:
    """A decision on the proposal card from the console, signed five seconds
    before Linear stamps it."""
    signed_at = (at - timedelta(seconds=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    sig = V.b64url(V.sign(console_receipt.signed_bytes(
        marker, PROPOSAL_CARD, pid, V.USER, signed_at), openssl=OPENSSL))
    body = f"{marker}\n\n" + console_receipt.trailer(
        card=PROPOSAL_CARD, proposal=pid, user=V.USER, at=signed_at, kid=V.KID, sig=sig)
    return {"body": body, "createdAt": _iso(at), "user": {"id": PIPELINE}}


def _linear_comment(record: dict, *, by=PIPELINE) -> dict:
    return {"body": record["body"], "createdAt": record["created_at"], "user": {"id": by}}


def tallied(linear, card="DRE-4242", *, age=timedelta(days=29), extra=()):
    at = datetime.now(UTC) - age
    linear.card(PROPOSAL_CARD, comments=[
        _linear_comment(tally(PID, {"Loops": [card]}, at=at + timedelta(seconds=3))),
        *extra])


def sweep_live(now=None) -> list[str]:
    buf = io.StringIO()
    with redirect_stdout(buf):
        assert mandate_cancel.sweep(now=now) == 0
    return [ln for ln in buf.getvalue().splitlines() if ln.startswith("mandate-cancel:")]


def test_the_ceos_console_word_after_the_receipt_restores_the_card(linear):
    canceled(linear, later=lambda at: [
        console_answer("DRE-4242", "Bring this back please", at + timedelta(days=2))])
    tallied(linear)
    lines = sweep_live()
    restored = [ln for ln in lines if "restored to Intake" in ln]
    assert len(restored) == 1, lines
    assert re.fullmatch(r"mandate-cancel: DRE-4242 restored to Intake — the CEO's word at "
                        r"\d{4}-\d{2}-\d{2} \d{2}:\d{2} PT", restored[0])
    assert linear.updates == [("DRE-4242", "st-intake")]
    assert [b.split("\n")[0] for c, b in linear.created if c == "DRE-4242"] == [
        "↩️ mandate-cancel-restored: DRE-4242 — back to Intake"]


@pytest.mark.parametrize("later", [
    lambda at: [{"body": "please restore", "createdAt": _iso(at + timedelta(days=1)),
                 "user": {"id": PERSON}}],
    lambda at: [{"body": "a pipeline note", "createdAt": _iso(at + timedelta(days=1)),
                 "user": {"id": PIPELINE}}],
    lambda at: [console_answer("DRE-4242", "Bring it back", at + timedelta(days=1),
                               edit=True)],
], ids=["person-in-linear", "pipeline-comment", "refused-console-receipt"])
def test_no_other_comment_restores_the_card(linear, later):
    canceled(linear, later=later)
    tallied(linear)
    lines = sweep_live()
    assert not [ln for ln in lines if "DRE-4242" in ln], lines
    assert linear.updates == []
    assert not [c for c, _b in linear.created if c == "DRE-4242"]


def test_an_unchecked_console_answer_restores_nothing_and_says_why(monkeypatch):
    """A console answer whose signature could not be checked is not the
    CEO's word and not a refused one either: nothing moves, and the pass says
    it is waiting on a check rather than staying silent."""
    receipt = pipeline_act.receipt("mandate-cancel", (
        f"{delegated_acts.CANCEL_OPENER} DRE-4242 — canceled by the groomer under the "
        "mandate of Loops; restorable until 2027-01-11 PT\n**From:** Intake"))
    voices = [
        spoken_thread.Voice(spoken_thread.PIPELINE, "", _iso(NOW - timedelta(days=2)),
                            receipt),
        spoken_thread.Voice(spoken_thread.UNCHECKED, "could not be checked",
                            _iso(NOW - timedelta(days=1)), None,
                            "the console's key could not be read")]
    monkeypatch.setattr(spoken_thread, "read",
                        lambda card: voices if card == "DRE-4242" else [])
    ops = FakeOps({PROPOSAL_CARD: [
        tally(PID, {"Loops": ["DRE-4242"]}, at=NOW - timedelta(days=2))]})
    lines = run_sweep(ops)
    assert line_for(lines, "DRE-4242") == (
        "mandate-cancel: DRE-4242 not restored — a console answer at 2026-12-11 12:00 PT "
        "could not be checked (the console's key could not be read); it is read again "
        "on the next pass")
    assert ops.moves == [] and ops.posted == []


def test_a_console_word_before_the_receipt_restores_nothing(linear):
    canceled(linear)
    at = datetime.now(UTC) - timedelta(days=29)
    linear.cards["DRE-4242"]["comments"].insert(
        0, console_answer("DRE-4242", "an older word", at - timedelta(days=1)))
    tallied(linear)
    sweep_live()
    assert linear.updates == []


def test_a_card_canceled_31_days_ago_is_not_restored_by_the_sweep(linear):
    canceled(linear, age=timedelta(days=31), later=lambda at: [
        console_answer("DRE-4242", "Bring this back", at + timedelta(days=30, hours=12))])
    tallied(linear, age=timedelta(days=31))
    sweep_live()
    assert linear.updates == []
    assert not [c for c, _b in linear.created if c == "DRE-4242"]


def test_the_ceos_addition_after_the_cancellation_restores_the_card(linear):
    at = canceled(linear)
    added = console_decision(groomer.decision_comment(
        groomer.ADD_TAG, PID, card="DRE-4242"), at + timedelta(days=3))
    tallied(linear, extra=[
        _linear_comment(proposal(cancel=[("DRE-4242", "done")],
                                 at=at - timedelta(hours=1))),
        added])
    # The pass reads the proposal first, in time order.
    comments = linear.cards[PROPOSAL_CARD]["comments"]
    comments.sort(key=lambda c: c["createdAt"])
    lines = sweep_live()
    assert ("mandate-cancel: DRE-4242 refused — the CEO added it") in lines
    assert (f"mandate-cancel: DRE-4242 restored to Intake — the CEO's addition on "
            f"{PROPOSAL_CARD}") in lines
    assert linear.updates == [("DRE-4242", "st-intake")]
    assert [b.split("\n")[0] for c, b in linear.created if c == "DRE-4242"] == [
        "↩️ mandate-cancel-restored: DRE-4242 — back to Intake"]


def test_an_addition_typed_by_a_person_restores_nothing(linear):
    at = canceled(linear)
    added = rec(groomer.decision_comment(groomer.ADD_TAG, PID, card="DRE-4242"),
                at + timedelta(days=3), by_pipeline=False)
    tallied(linear, extra=[_linear_comment(added, by=PERSON)])
    sweep_live()
    assert linear.updates == []


def test_an_addition_the_pipeline_wrote_restores_nothing(linear):
    at = canceled(linear)
    added = rec(groomer.decision_comment(groomer.ADD_TAG, PID, card="DRE-4242"),
                at + timedelta(days=3), by_pipeline=True)
    tallied(linear, extra=[_linear_comment(added, by=PIPELINE)])
    sweep_live()
    assert linear.updates == []


def test_with_no_proposal_card_the_sweep_restores_nothing(linear, monkeypatch):
    monkeypatch.setenv("GROOM_PROPOSAL_CARD", "")
    canceled(linear, later=lambda at: [
        console_answer("DRE-4242", "Bring this back", at + timedelta(days=2))])
    tallied(linear)
    lines = sweep_live()
    assert lines == ["mandate-cancel: live — no proposal card: GROOM_PROPOSAL_CARD "
                     "names none; nothing read, nothing moved"]
    assert linear.updates == [] and linear.created == []


def test_a_restore_writes_in_shadow_too(linear, monkeypatch):
    monkeypatch.setenv("MANDATE_CANCEL_LIVE", "")
    canceled(linear, later=lambda at: [
        console_answer("DRE-4242", "Bring this back please", at + timedelta(days=2))])
    tallied(linear)
    sweep_live()
    assert linear.updates == [("DRE-4242", "st-intake")]


# --------------------------------------------------------------------------- #
# the replay                                                                  #
# --------------------------------------------------------------------------- #

IN_WINDOW = datetime(2026, 11, 20, 18, 0, tzinfo=UTC)


def drained(pid: str, rows: list[tuple[str, str, str]], at: datetime) -> dict:
    lines = [f"{groomer.MARK} {groomer.DRAINED_TAG}: {pid}", "",
             "moved: 0 · held back: 0 · added: 0 · cancelled: 1 · refused: 0 → Planning "
             "at 2026-11-21 10:00 PT", "", "| # | Card | Outcome | Why |", "| -- | -- | -- | -- |"]
    lines += [f"| — | {card} | {outcome} | {why} |" for card, outcome, why in rows]
    return rec("\n".join(lines), at)


def _replay_board():
    """Four proposals in the window and one after it, on two standing
    cards; one Planning-lane proposal that is never read."""
    p1, p2, p3 = "aaa1111", "bbb2222", "ccc3333"
    threads = {
        PREVIOUS_CARD: [
            proposal(p1, [("DRE-401", "done"), ("DRE-402", "done"), ("DRE-403", "done", "atlas")],
                     at=IN_WINDOW),
            # held before the drain, then the drain
            repo_switch(groomer.REPO_HOLD_TAG, "atlas", at=IN_WINDOW + timedelta(hours=1)),
            decision(groomer.EXCLUDE_TAG, card="DRE-402", pid=p1,
                     at=IN_WINDOW + timedelta(hours=2)),
            decision(groomer.APPROVAL_TAG, pid=p1, at=IN_WINDOW + timedelta(hours=3)),
            drained(p1, [("DRE-401", "cancelled", "agreed"),
                         ("DRE-402", "held back", "excluded")],
                    IN_WINDOW + timedelta(hours=4)),
            # a release after the drain changes nothing about that batch
            repo_switch(groomer.REPO_RELEASE_TAG, "atlas", at=IN_WINDOW + timedelta(days=1)),
        ],
        PROPOSAL_CARD: [
            proposal(p2, [("DRE-404", "done")], at=IN_WINDOW + timedelta(days=2)),
            decision(groomer.ADD_TAG, card="DRE-404", pid=p2,
                     at=IN_WINDOW + timedelta(days=2, hours=1)),
            proposal(p3, [("DRE-405", "done"), ("DRE-406", "obsolete")],
                     at=IN_WINDOW + timedelta(days=3)),
            decision(groomer.DECLINE_TAG, reason="not now", pid=p3,
                     at=IN_WINDOW + timedelta(days=3, hours=1)),
            proposal("ddd4444", [("DRE-407", "done")], lane="Planning",
                     at=IN_WINDOW + timedelta(days=4)),
            proposal("eee5555", [("DRE-408", "done")], at=datetime(2026, 12, 11, tzinfo=UTC)),
        ],
        "DRE-9959": [],
    }
    issues = {f"DRE-{n}": issue(f"DRE-{n}", state="Canceled") for n in range(401, 409)}
    issues["DRE-403"] = issue("DRE-403", repo="atlas")
    return FakeOps(threads, issues)


def _replay(ops, monkeypatch, *, post=True):
    mandates(monkeypatch, {"DRE-401": a_mandate(), "DRE-402": a_mandate(),
                           "DRE-404": a_mandate(), "DRE-405": a_mandate(),
                           "DRE-406": a_mandate()})
    draft = dataclasses.replace(a_mandate("Atlas"), repos=("atlas",), comment_id="",
                                signed_at="")
    monkeypatch.setattr(delegated_acts, "draft_mandates", lambda: {"Atlas": draft})
    monkeypatch.setattr(epic_initiative, "read", lambda ids: {
        i: epic_initiative.Initiative(id="init-atlas", name="Atlas", status=None,
                                      target_date=None) for i in ids})
    buf = io.StringIO()
    with redirect_stdout(buf):
        argv = ["replay", "--post"] if post else ["replay"]
        assert mandate_cancel.main(argv, lops=ops, now=NOW) == 0
    return buf.getvalue()


def _row(body: str, card: str) -> str:
    found = [ln for ln in body.splitlines() if f"| {card} |" in ln]
    assert len(found) == 1, body
    return found[0]


def test_replay_posts_one_comment_on_post_on_naming_each_rows_outcome(monkeypatch):
    ops = _replay_board()
    _replay(ops, monkeypatch)
    posted = [(c, b) for c, b in ops.posted if b.startswith(delegated_acts.CANCEL_REPLAY_OPENER)]
    assert len(posted) == 1
    card, body = posted[0]
    assert card == "DRE-9959"
    first = body.split("\n")[0]
    assert re.fullmatch(r"🔁 mandate-cancel-replay: window 2026-11-10 to 2026-12-09 PT · "
                        r"read 3 proposals · fingerprint [0-9a-f]{16}", first), first
    assert "6 Cancel rows" in body
    assert "| DRE-407 |" not in body and "| DRE-408 |" not in body
    assert "canceled on his approval" in _row(body, "DRE-401")
    assert "excluded" in _row(body, "DRE-402")
    assert "repo held: atlas" in _row(body, "DRE-403")
    assert "draft" in _row(body, "DRE-403")
    assert "the CEO added it" in _row(body, "DRE-404")
    for card in ("DRE-405", "DRE-406"):
        assert "declined" in _row(body, card)
        assert "never approved" not in _row(body, card)
    assert "would cancel" in _row(body, "DRE-401")
    assert re.search(r"Most canceled in one week for one initiative: \d+", body)
    assert pipeline_act.read_trailer(body.split("\n")[-1])["act"] == "mandate-cancel-replay"
    assert ops.moves == []


def test_replay_counts_the_week_and_names_the_highest(monkeypatch):
    ops = _replay_board()
    body = _replay(ops, monkeypatch, post=False)
    # Loops: DRE-401, 402 (day 0), 404 (day 2), 405, 406 (day 3) — five in a week.
    assert "Most canceled in one week for one initiative: 5 (Loops)" in body
    assert "5 of 10 this week" in _row(body, "DRE-406")


def test_replay_posts_nothing_on_an_unchanged_fingerprint(monkeypatch):
    ops = _replay_board()
    _replay(ops, monkeypatch)
    before = len(ops.posted)
    out = _replay(ops, monkeypatch)
    assert len(ops.posted) == before
    assert "nothing posted" in out


def test_replay_never_approved_is_its_own_outcome(monkeypatch):
    ops = FakeOps({PROPOSAL_CARD: [proposal("fff6666", [("DRE-409", "done")],
                                            at=IN_WINDOW)], "DRE-9959": []},
                  {"DRE-409": issue("DRE-409")})
    mandates(monkeypatch, {"DRE-409": a_mandate()})
    buf = io.StringIO()
    with redirect_stdout(buf):
        mandate_cancel.main(["replay"], lops=ops, now=NOW)
    assert "never approved" in _row(buf.getvalue(), "DRE-409")


def test_replay_with_no_proposal_card_reads_nothing(monkeypatch):
    monkeypatch.setenv("GROOM_PROPOSAL_CARD", "")
    ops = _replay_board()
    buf = io.StringIO()
    with redirect_stdout(buf):
        mandate_cancel.main(["replay", "--post"], lops=ops, now=NOW)
    assert "no proposal card" in buf.getvalue()
    assert ops.read_threads == [] and ops.posted == []
