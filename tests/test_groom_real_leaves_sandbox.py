"""RED-first: the real morning groom proposal leaves every sandbox card where
it is (DRE-9563).

On 2026-12-01 the real proposal `41bb8fb57f00` listed two sandbox demo cards
for Planning, the CEO approved it, and the drain moved both. The sandbox's own
proposal grooms those cards (DRE-8782); the real one now leaves them out:

  * on the Planning list and its spares, `groom_verify_agent.exclusion`
    leaves out every card labeled `repo:agent-bureau-demo` with
    `sandbox card, groomed by the sandbox groom proposal`, after the
    open-children reason and the DRE-7783 fixture reason and before the hand
    marks — and not on the sandbox proposal;
  * on the Cancel list, `groomer.propose` refuses such a card a Cancel row
    from every writer, listing it under `cancels_refused` — unless it is
    building the sandbox proposal (`sandbox=True`, which `_build` passes on a
    sandbox run only, and `verify_proposal` hands to both of its proposals);
  * in the drain, an approved real proposal posted before this change holds
    such a card back on every route — the Planning list, the Cancel list,
    `groom-added` and an accepted Rewrite first row — writing nothing to it,
    and making no Linear request it did not make before.

Run: cd bureau-pipeline && python3 -m pytest tests/test_groom_real_leaves_sandbox.py -v
"""
from __future__ import annotations

import ast
import copy
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")

import groom_sandbox  # noqa: E402
from signed_decisions import signed  # noqa: E402
import groom_verify  # noqa: E402
import groom_verify_agent as gva  # noqa: E402
import groomer  # noqa: E402

from test_groom_verify import planning  # noqa: E402
from test_groom_verify_agent import (  # noqa: E402
    PROOF_LINE, CardText, build_targets, issue_node, proposal, raw_answer,
    read, run_apply, run_verdict)
from test_groomer import CYCLES, NOW, card, judged, ranked  # noqa: E402
from test_groomer_rewrite_drain import (  # noqa: E402
    FIRST, PROPOSAL_CARD, REWRITE_CARDS, FakeOps, _accept, _body, _cells,
    _decision, _draft_comment, _drained, _summary, _thread, _writes_to,
    rewrite_proposal)
from test_groomer_repo_hold import held  # noqa: E402

REASON = "sandbox card, groomed by the sandbox groom proposal"
FIXTURE_REASON = "sandbox fixture filed by a proof run"
DEMO = "repo:agent-bureau-demo"
DEMO_SLUG = "agent-bureau-demo"
PASSKEYS = "Demo · Passkeys"


@pytest.fixture(autouse=True)
def _token(monkeypatch):
    monkeypatch.setenv("GH_TOKEN", "app-installation-token")


def excluded(issue, **kw):
    return gva.exclusion(issue, now=datetime.now(timezone.utc), **kw)


def demo_node(ident="DRE-101", *, title=PASSKEYS,
              labels=(DEMO, "agent:engineer"), **fields):
    return issue_node(ident, title=title, labels=labels, **fields)


# --------------------------------------------------------------------------
# the reason, defined once
# --------------------------------------------------------------------------
def test_the_reason_is_defined_once_in_groom_sandbox_and_read_by_both():
    assert groom_sandbox.SANDBOX_CARD_REASON == REASON
    assert gva.EXCLUDE_SANDBOX_CARD is groom_sandbox.SANDBOX_CARD_REASON
    holders = [p.name for p in sorted((ROOT / "scripts").glob("*.py"))
               if REASON in p.read_text(encoding="utf-8")]
    assert holders == ["groom_sandbox.py"]
    assert (ROOT / "scripts" / "groom_sandbox.py").read_text(
        encoding="utf-8").count(f'"{REASON}"') == 1


def _string_literals(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return [n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and n.value == DEMO]


def test_the_label_is_read_through_the_two_named_constants_never_a_third():
    assert groom_sandbox.REPO_LABEL == gva.SANDBOX_FIXTURE_REPO_LABEL == DEMO
    found = {name: len(_string_literals(ROOT / "scripts" / name))
             for name in ("groom_sandbox.py", "groom_verify_agent.py",
                          "groomer.py")}
    assert found == {"groom_sandbox.py": 1, "groom_verify_agent.py": 1,
                     "groomer.py": 0}


# --------------------------------------------------------------------------
# `exclusion` on the real proposal
# --------------------------------------------------------------------------
def test_a_demo_card_is_left_out_of_the_real_proposal():
    assert excluded(demo_node()) == REASON


@pytest.mark.parametrize("labels", [
    # A second `repo:` label beside the sandbox's.
    (DEMO, "repo:portico", "agent:engineer"),
    # No `agent:*` label at all.
    (DEMO,),
    # A hand mark: the sandbox label is read before the hand marks.
    (DEMO, "hand-built"),
    (DEMO, "agent:engineer", "hand-built"),
    # Compared lowercased, as the fixture check compares it.
    ("Repo:Agent-Bureau-Demo",),
])
def test_the_label_alone_decides_it(labels):
    assert excluded(demo_node(labels=labels)) == REASON


def test_the_title_is_not_read():
    assert excluded(demo_node(title="Make the demo page faster")) == REASON


def test_the_sandbox_proposal_judges_a_demo_card():
    assert excluded(demo_node(), sandbox=True) is None
    assert excluded(demo_node(labels=(DEMO, "hand-built")),
                    sandbox=True) == "hand-built"


def test_a_demo_epic_with_an_open_child_keeps_the_epic_reason():
    issue = demo_node(children=[("DRE-150", "In Progress")])
    assert excluded(issue) == "parent epic with 1 open child"


def test_a_fixture_keeps_the_fixture_reason():
    issue = demo_node(title="SANDBOX FIXTURE (proof DRE-9001): filed by a run")
    assert excluded(issue) == FIXTURE_REASON


def test_a_card_without_the_label_is_judged_as_today():
    assert excluded(demo_node(labels=("repo:portico", "agent:engineer"))) is None


# --------------------------------------------------------------------------
# the reason's exact shape
# --------------------------------------------------------------------------
def test_is_exclusion_accepts_the_reason_exactly():
    assert gva.is_exclusion(REASON)
    assert gva._EXCLUSION_RE.fullmatch(REASON)


@pytest.mark.parametrize("bad", [
    f"a {REASON}", f" {REASON}", f"{REASON}.", f"{REASON} today", f"{REASON} ",
    REASON.upper(), REASON.capitalize(),
    "sandbox card, groomed by the sandbox groom"])
def test_is_exclusion_refuses_any_other_shape(bad):
    assert not gva.is_exclusion(bad)


# --------------------------------------------------------------------------
# through the job: `targets` excludes it, `apply` drops it, a spare fills in
# --------------------------------------------------------------------------
def test_targets_leaves_a_demo_card_out_and_the_next_spare_fills_its_slot(
        tmp_path):
    prop = proposal()
    assert "sandbox" not in prop
    assert planning(prop) == ["DRE-101", "DRE-102", "DRE-103"]
    lops = CardText(issues={"DRE-101": demo_node()})
    pfile, targets, matrix = build_targets(tmp_path, prop, lops=lops)

    rows = {r["card"]: r for r in read(targets)}
    assert rows["DRE-101"]["excluded"] == REASON
    assert rows["DRE-102"]["excluded"] is None
    assert {"card": "DRE-101", "repository": ""} in read(matrix)

    got = run_verdict(tmp_path, "DRE-101", targets, raw=raw_answer(
        tmp_path, "DRE-101", "still-needed", [PROOF_LINE]))
    assert (got["verdict"], got["reason"]) == ("excluded", REASON)
    for other in ("DRE-102", "DRE-103", "DRE-104"):
        run_verdict(tmp_path, other, targets, raw=raw_answer(
            tmp_path, other, "still-needed", [PROOF_LINE]))

    after = run_apply(tmp_path, pfile, tmp_path / "verdicts")

    assert planning(after) == ["DRE-102", "DRE-103", "DRE-104"]
    assert "DRE-101" not in {r["identifier"] for r in after["outcomes"]["dead"]}
    assert after["verify"]["excluded"] == [
        {"identifier": "DRE-101", "reason": REASON}]
    text = groomer.render_proposal(after)
    block = text[text.index(groomer.VERIFIED_HEADING):]
    assert f"- DRE-101 — {REASON}" in block


def test_targets_judges_a_demo_card_on_the_sandbox_proposal(tmp_path):
    prop = proposal()
    prop["sandbox"] = True
    lops = CardText(issues={"DRE-101": demo_node()})
    _, targets, _ = build_targets(tmp_path, prop, lops=lops)
    rows = {r["card"]: r for r in read(targets)}
    assert rows["DRE-101"]["excluded"] is None


# --------------------------------------------------------------------------
# the Cancel list — `propose` refuses a demo card a Cancel row
# --------------------------------------------------------------------------
LINE, JUDGED, CHECKED, RECORDED = "DRE-201", "DRE-202", "DRE-203", "DRE-204"
WRITERS = (LINE, JUDGED, CHECKED, RECORDED)


def _lane(*, demo=WRITERS, children=None):
    """Eight cards, DRE-201 the newest. Each of the first four is put on the
    Cancel list by one writer; those in `demo` carry the sandbox label."""
    cards = [card(f"DRE-{200 + n}", days=n) for n in range(1, 9)]
    cards[0]["description"] = "Some context.\nSuperseded by: DRE-4700\n"
    for c in cards:
        if c["identifier"] in demo:
            c["title"] = f"Demo · {c['identifier']}"
            c["labels"]["nodes"][0] = {"name": DEMO}
        if children and c["identifier"] in children:
            c["children"] = {"nodes": [{"identifier": "DRE-990",
                                        "state": {"name": "Todo"}}]}
    return cards


def _propose(cards, **kw):
    answer = "\n".join(
        f"{JUDGED} | likely-done | the work already happened | "
        "pull request 274 merged it"
        if c["identifier"] == JUDGED else ranked([c["identifier"]])
        for c in cards)
    return groomer.propose(
        cards, cycles=CYCLES, capacity=3, now=NOW,
        judgement=judged(cards, answer),
        verified={"cancel": {CHECKED: "DRE-4701 says it supersedes this card"},
                  "keep": {}},
        recorded_cancel=[{"identifier": RECORDED, "actor_name": "Sid",
                          "recorded_at": "2026-11-30T15:00:00Z",
                          "proposal_id": "0123456789ab"}],
        **kw)


def _cancel_ids(prop):
    return [r["identifier"] for r in prop["outcomes"]["dead"]]


def _refused(prop):
    return {r["identifier"]: r for r in prop["cancels_refused"]}


def test_the_lane_puts_one_card_on_the_cancel_list_from_each_writer():
    """The fixture itself: with no demo card, each writer cancels its card."""
    prop = _propose(_lane(demo=()))
    assert sorted(_cancel_ids(prop)) == sorted(WRITERS)
    assert prop["cancels_refused"] == []
    sources = {r["identifier"]: r["source"] for r in prop["outcomes"]["dead"]}
    assert sources == {LINE: groomer.DEAD_FROM_LINE,
                       JUDGED: groomer.DEAD_FROM_JUDGEMENT,
                       CHECKED: groomer.DEAD_FROM_CHECK,
                       RECORDED: groomer.DEAD_FROM_RECORD}


@pytest.mark.parametrize("writer, source", [
    (LINE, groomer.DEAD_FROM_LINE),
    (JUDGED, groomer.DEAD_FROM_JUDGEMENT),
    (CHECKED, groomer.DEAD_FROM_CHECK),
    (RECORDED, groomer.DEAD_FROM_RECORD),
])
def test_the_real_proposal_refuses_a_demo_card_a_cancel_from_every_writer(
        writer, source):
    prop = _propose(_lane(demo=(writer,)))
    assert writer not in _cancel_ids(prop)
    assert sorted(_cancel_ids(prop)) == sorted(set(WRITERS) - {writer})
    refused = _refused(prop)
    assert set(refused) == {writer}
    assert refused[writer] == {"identifier": writer, "refusal": REASON,
                               "source": source}
    # It keeps the place the order gave it, as every refused Cancel does.
    assert writer in {r["identifier"] for r in prop["sequence"]}
    assert next(r for r in prop["sequence"]
                if r["identifier"] == writer)["outcome"] != "dead"


@pytest.mark.parametrize("writer", WRITERS)
def test_the_sandbox_proposal_cancels_a_demo_card_as_today(writer):
    prop = _propose(_lane(demo=(writer,)), sandbox=True)
    assert writer in _cancel_ids(prop)
    assert prop["cancels_refused"] == []
    assert sorted(_cancel_ids(prop)) == sorted(WRITERS)


def test_a_demo_epic_with_an_open_child_keeps_the_cancel_refusals_reason():
    prop = _propose(_lane(demo=(LINE,), children=(LINE,)))
    refused = _refused(prop)
    assert refused[LINE]["refusal"] == f"{LINE} is an epic with 1 open child"


def test_the_sandbox_refusal_is_asked_before_the_proof_refusal():
    """A demo card whose ranked-read Cancel shows no proof gets the sandbox
    reason, not `no proof on the row`."""
    def refusal(demo):
        cards = _lane(demo=demo)
        # A pointer the plain-English guard withholds: no proof to show.
        answer = "\n".join(
            f"{JUDGED} | likely-done | the work already happened | "
            "scripts/groomer.py:1610 returns `WITHHELD_REASON`"
            if c["identifier"] == JUDGED else ranked([c["identifier"]])
            for c in cards)
        prop = groomer.propose(cards, cycles=CYCLES, capacity=3, now=NOW,
                               judgement=judged(cards, answer))
        return _refused(prop)[JUDGED]["refusal"]

    assert refusal(()) == groomer.NO_CANCEL_PROOF
    assert refusal((JUDGED,)) == REASON


def test_a_real_proposal_with_no_demo_card_is_what_it_was():
    cards = _lane(demo=())
    assert _propose(copy.deepcopy(cards)) == _propose(copy.deepcopy(cards),
                                                      sandbox=True)


# --------------------------------------------------------------------------
# who tells `propose` which proposal it builds
# --------------------------------------------------------------------------
def _recording(monkeypatch):
    seen = []
    real = groomer.propose

    def spy(cards, **kw):
        seen.append(kw)
        return real(cards, **kw)

    monkeypatch.setattr(groomer, "propose", spy)
    return seen


def test_verify_proposal_passes_sandbox_to_both_of_its_proposals(monkeypatch):
    seen = _recording(monkeypatch)
    monkeypatch.setattr(groom_verify, "check", lambda first, **kw: (
        groom_verify.unread_result(first, "not read in this test",
                                   sweep=True)))
    cards = _lane()
    final = groomer.verify_proposal(
        cards, dict(cycles=CYCLES, capacity=3, now=NOW, sandbox=True),
        lops=None)
    assert [kw.get("sandbox") for kw in seen] == [True, True]
    assert "verified" in seen[1]
    assert "sandbox" not in final
    # …and so the sandbox proposal still cancels its superseded demo card.
    assert LINE in _cancel_ids(final)


def _build(monkeypatch, *, sandbox):
    from test_groom_sandbox import build
    seen = _recording(monkeypatch)
    prop = build(monkeypatch, sandbox=sandbox,
                 current="DRE-8780" if sandbox else "DRE-4541")
    return seen, prop


def test_a_real_build_passes_no_sandbox_argument(monkeypatch):
    seen, prop = _build(monkeypatch, sandbox=False)
    assert seen and all("sandbox" not in kw for kw in seen)
    assert "sandbox" not in prop


def test_a_sandbox_build_passes_sandbox_true(monkeypatch):
    seen, prop = _build(monkeypatch, sandbox=True)
    assert seen and all(kw.get("sandbox") is True for kw in seen)
    assert prop["sandbox"] is True


def test_a_sandbox_build_with_verification_passes_it_to_both(monkeypatch):
    from test_groom_sandbox import the_lane
    from test_groom_verify import _args
    from test_groomer_memory import patch
    seen = _recording(monkeypatch)
    monkeypatch.setattr(groom_verify, "check", lambda first, **kw: (
        groom_verify.unread_result(first, "not read in this test",
                                   sweep=True)))
    patch(monkeypatch, the_lane())
    prop = groomer._build(_args(card="DRE-8780", capacity=20, sandbox=True,
                                verify=True))
    assert [kw.get("sandbox") for kw in seen] == [True, True]
    assert prop["sandbox"] is True


# --------------------------------------------------------------------------
# the drain — an approved real proposal posted before this change
# --------------------------------------------------------------------------
ADDED = "DRE-950"


class Labeled(FakeOps):
    """The rewrite-drain fixture, whose `get_issue` carries labels as
    `linear_ops.get_issue` does, and which counts every read it is asked."""

    def __init__(self, *args, demo=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.demo = set(demo)
        self.reads: list[tuple] = []

    def get_issue(self, identifier):
        self.reads.append(("get_issue", identifier))
        issue = super().get_issue(identifier)
        names = [DEMO] if identifier in self.demo else ["repo:portico"]
        return {**issue, "labels": {"nodes": [{"name": n} for n in names]
                                    + [{"name": "agent:engineer"}]}}

    def comment_records(self, identifier, *, whole_thread=False):
        self.reads.append(("comment_records", identifier))
        return super().comment_records(identifier, whole_thread=whole_thread)

    def gql(self, query, variables=None):
        if not query.lstrip().startswith("mutation"):
            self.reads.append(("gql", (variables or {}).get("id")))
        return super().gql(query, variables)


def _first_planning(proposal):
    return sorted(proposal["outcomes"]["now"],
                  key=lambda r: r["position"])[0]["identifier"]


def _first_cancel(proposal):
    return sorted(proposal["outcomes"]["dead"],
                  key=lambda r: r["position"])[0]["identifier"]


def _drain_ops(proposal, *, demo=(), extra=(), lanes=None):
    decisions = [_accept(proposal, FIRST),
                 _decision(groomer.ADD_TAG, proposal, card=ADDED,
                           reason="wanted this week"), *extra]
    return Labeled(_thread(proposal, *decisions),
                   threads={FIRST: [_draft_comment(FIRST)]},
                   bodies={i: _body(i) for i in REWRITE_CARDS},
                   lanes=lanes, demo=demo)


def _routes(proposal):
    return {"planning": _first_planning(proposal),
            "cancel": _first_cancel(proposal),
            "added": ADDED, "rewrite": FIRST}


def test_the_fixture_moves_cancels_adds_and_rewrites_with_no_demo_card():
    proposal = rewrite_proposal()
    routes = _routes(proposal)
    ops = _drain_ops(proposal)
    result = groomer.drain(ops, card=PROPOSAL_CARD)
    assert routes["planning"] in result["moved"]
    assert routes["cancel"] in result["cancelled"]
    assert ADDED in result["added"]
    assert result["rewritten"] == [FIRST]


@pytest.mark.parametrize("route", ["planning", "cancel", "added", "rewrite"])
def test_the_drain_holds_back_a_demo_card_on_every_route(route):
    proposal = rewrite_proposal()
    routes = _routes(proposal)
    demo = routes[route]

    plain = _drain_ops(proposal)
    before = groomer.drain(plain, card=PROPOSAL_CARD)
    ops = _drain_ops(proposal, demo=(demo,))
    result = groomer.drain(ops, card=PROPOSAL_CARD)

    # Nothing is written to it: no note, no cycle, no lane, no body.
    assert _writes_to(ops, demo) == []
    assert demo in result["held_back"]
    for kind in ("moved", "added", "cancelled", "rewritten"):
        assert demo not in result[kind], kind
    assert _cells(_drained(ops), demo)[2:] == ["held back", REASON]
    # The rewrite card's draft is not read.
    if route == "rewrite":
        assert ("comment_records", FIRST) not in ops.reads
        assert ops.bodies[FIRST] == _body(FIRST)
    # Every other card moves, cancels, is added and rewritten as before.
    for kind in ("moved", "added", "cancelled", "rewritten"):
        assert result[kind] == [i for i in before[kind] if i != demo], kind
    # No Linear request it did not make before.
    assert set(ops.reads) <= set(plain.reads)
    assert len(ops.reads) <= len(plain.reads)
    # Counted under `held back` in the summary line.
    held_before = int(_summary(_drained(plain)).split("held back: ")[1]
                      .split(" ")[0])
    held_now = int(_summary(_drained(ops)).split("held back: ")[1]
                   .split(" ")[0])
    assert held_now == held_before + 1


def test_the_drain_holds_back_all_four_at_once_and_moves_the_rest():
    proposal = rewrite_proposal()
    routes = _routes(proposal)
    ops = _drain_ops(proposal, demo=tuple(routes.values()))
    result = groomer.drain(ops, card=PROPOSAL_CARD)
    body = _drained(ops)
    for demo in routes.values():
        assert _writes_to(ops, demo) == []
        assert _cells(body, demo)[2:] == ["held back", REASON]
    assert result["rewritten"] == []
    assert len(result["moved"]) == len(proposal["outcomes"]["now"]) - 1
    assert len(result["cancelled"]) == len(proposal["outcomes"]["dead"]) - 1


def test_a_demo_card_the_ceo_excluded_keeps_the_exclusion_row():
    proposal = rewrite_proposal()
    demo = _first_planning(proposal)
    ops = _drain_ops(proposal, demo=(demo,), extra=[
        _decision(groomer.EXCLUDE_TAG, proposal, card=demo,
                  reason="not this week")])
    groomer.drain(ops, card=PROPOSAL_CARD)
    cells = _cells(_drained(ops), demo)
    assert cells[2] == "held back"
    assert cells[3].startswith(f"`{groomer.MARK} {groomer.EXCLUDE_TAG}`")
    assert REASON not in cells[3]
    # Never read: its label is never seen.
    assert ("get_issue", demo) not in ops.reads


def test_a_demo_card_the_ceo_held_keeps_the_hold_row():
    proposal = rewrite_proposal()
    demo = _first_cancel(proposal)
    ops = _drain_ops(proposal, demo=(demo,), extra=[
        _decision(groomer.HOLD_TAG, proposal, card=demo)])
    groomer.drain(ops, card=PROPOSAL_CARD)
    cells = _cells(_drained(ops), demo)
    assert cells[2] == "held back"
    assert cells[3].startswith(f"`{groomer.MARK} {groomer.HOLD_TAG}`")
    assert ("get_issue", demo) not in ops.reads


def test_a_demo_card_in_a_switched_off_repo_keeps_the_repo_held_row():
    proposal = rewrite_proposal()
    demo = _first_planning(proposal)
    ops = _drain_ops(proposal, demo=(demo,), extra=[held("portico")])
    groomer.drain(ops, card=PROPOSAL_CARD)
    assert _cells(_drained(ops), demo)[2:] == ["held back",
                                              "repo held: portico"]
    assert ("get_issue", demo) not in ops.reads


def test_a_demo_card_that_left_the_lane_is_already_gone():
    proposal = rewrite_proposal()
    demo = _first_planning(proposal)
    ops = _drain_ops(proposal, demo=(demo,), lanes={demo: "Done"})
    groomer.drain(ops, card=PROPOSAL_CARD)
    assert _writes_to(ops, demo) == []
    assert _cells(_drained(ops), demo)[2:] == ["already gone", "Done"]


def test_a_demo_rewrite_card_with_no_acceptance_is_rewrite_not_accepted():
    from test_groomer_rewrite_drain import SECOND
    proposal = rewrite_proposal()
    ops = _drain_ops(proposal, demo=(SECOND,))
    groomer.drain(ops, card=PROPOSAL_CARD)
    assert _cells(_drained(ops), SECOND)[2:] == ["held back",
                                                "rewrite not accepted"]


def test_the_drain_plan_takes_the_sandbox_cards_beside_gone_and_drafts():
    proposal = rewrite_proposal()
    records = [{"body": groomer.proposal_comment(proposal),
                "authored_by_pipeline": True},
               signed({"body": groomer.approval_comment(groomer.proposal_id(proposal)),
                "authored_by_pipeline": False})]
    record = groomer.proposal_record(groomer.proposal_id(proposal), records)
    decisions = groomer.read_decisions(records)
    demo = _first_planning(proposal)
    plan = groomer._drain_plan(record, decisions, lane="Intake",
                               gone={}, drafts={}, sandbox={demo})
    assert demo not in {r["identifier"] for r in plan["moving"]}
    assert demo in {r["identifier"] for r in plan["held_back"]}
    assert {"identifier": demo, "outcome": "held back",
            "why": REASON} in plan["rows"]
    assert groomer.DRAIN_OUTCOMES == (
        "moved", "held back", "added", "cancelled", "refused",
        "already gone", "rewritten")


# --------------------------------------------------------------------------
# the record
# --------------------------------------------------------------------------
def _paragraph(opener: str) -> str:
    text = (ROOT / "docs" / "groomer.md").read_text(encoding="utf-8")
    start = text.index(opener)
    return " ".join(text[start:text.index("\n\n", start)].split())


def test_the_exclusion_paragraph_counts_seven_and_names_the_order():
    para = _paragraph("**What verify excludes without judging (DRE-5306).**")
    assert "seven kinds" in para and "six kinds" not in para
    assert f"`{REASON}`" in para
    assert "only one of the two is judged like any card" not in para
    epic = para.index("`parent epic with <n> open child(ren)`")
    fixture = para.index(f"`{FIXTURE_REASON}`")
    sandbox = para.index(f"`{REASON}`")
    hand = para.index("`hand-built`")
    assert epic < fixture < sandbox < hand


def test_the_sandbox_paragraph_no_longer_says_a_real_run_is_unchanged():
    para = _paragraph("**The sandbox groom proposal (DRE-8782)**")
    assert "with `sandbox` off a run is exactly what it was" not in para
    assert "DRE-9563" in para


def test_the_drain_write_up_names_the_held_back_row():
    text = " ".join((ROOT / "docs" / "groomer.md").read_text(
        encoding="utf-8").split())
    assert f"`held back`, why `{REASON}`" in text
