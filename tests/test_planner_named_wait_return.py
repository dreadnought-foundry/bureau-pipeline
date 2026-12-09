"""RED-first: a blocker the planner named holds a waiting epic until Done
(DRE-10019, the return half of DRE-10018).

THE INCIDENT. On 2026-12-08 the epic DRE-9616 sat in Queued with three formal
blockers: DRE-9614 (Done), DRE-9625 (Done) and DRE-9626, a PROOF in Hand-work
whose parent DRE-9614 is Done. The sweep's strict rule
(`reconcile.epic_blockers_unmet(..., release_at_build_done=False)`, DRE-7831)
releases a proof of a Done or built-out epic, so the return pass sent DRE-9616
back to Planning, and the planner ran and found it could not plan: DRE-9626,
the open design-approval proof, was the reason. The route card (DRE-10020)
parks such an epic in Queued under an `⏸️ epic-waits:` receipt carrying the
marker `(planner-named: <ID>, …)`. Without this card the sweep would send it
straight back on every pass.

THE RULE. A blocker in the newest `epic-waits` receipt's marker waits for
Done, whichever of the two released kinds it is — a PROOF of a built-out epic
or an In Progress EPIC that is built out:

  * `reconcile.planner_named_blockers(epic)` reads the marker off the newest
    receipt (a newer receipt without it ends the wait);
  * `return_waiting_epics` and `advance_unblocked_epics` hold such an epic in
    Queued and print one `epic-gate:` line per named blocker;
  * `planning_route.strict_blockers(card, planner_named=…)` and
    `epic_wait(card, history, planner_named=…)` hold it the same way, and
    `decide` / `wait` write `named=<ids>` beside `wait` and `waits_on`;
  * `read_epic_for_wait` and `planned_before` are the two seams the route
    card reads through.

The fixtures carry identifiers, lanes and receipt text in the contract's forms
only. bureau-pipeline is public, so no comment body from the live thread.

Run: cd bureau-pipeline && python3 -m pytest tests/test_planner_named_wait_return.py -v
"""
from __future__ import annotations

import ast
import os
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/agent-bureau")
os.environ.setdefault("REPO_SLUG", "agent-bureau")

import door_reads  # noqa: E402
import linear_ops  # noqa: E402
import pipeline_act  # noqa: E402
import planning_route  # noqa: E402
import planning_shape  # noqa: E402
import reconcile  # noqa: E402

AT = "2026-12-08T18:00:00.000Z"
LATER = "2026-12-08T19:00:00.000Z"
ACT = "epic-waits-on-blocker"
WHY = "the planner named it as the reason it could not plan, so it waits for Done"

#: The incident: the waiting epic, its two Done blockers, and the open proof.
E, DONE_A, DONE_B, PROOF = "DRE-9616", "DRE-9614", "DRE-9625", "DRE-9626"
#: The built-out case: a waiting epic, and an In Progress epic blocking it whose
#: one build card is Done and only its proof is open.
W, B, B_PROOF = "DRE-9700", "DRE-9690", "DRE-9693"


@pytest.fixture(autouse=True)
def _fresh_pass(monkeypatch):
    monkeypatch.setattr(reconcile, "REPO_SLUG", "agent-bureau")
    monkeypatch.setattr(reconcile.bureau_read, "mode", lambda: "off")
    reconcile.reset_sweep_cards()
    yield
    reconcile.reset_sweep_cards()


# --------------------------------------------------------------------------
# receipts, in the contract's forms
# --------------------------------------------------------------------------
def route_receipt(epic: str, held: list[tuple[str, str]]) -> str:
    """The route card's receipt (DRE-10020): the planner named every blocker."""
    waits_on = ", ".join(f"{i} ({s})" for i, s in held)
    named = ", ".join(i for i, _ in held)
    return pipeline_act.receipt(ACT, (
        f"⏸️ epic-waits: {epic} waits in Queued on its formal blocker(s) {waits_on}. "
        "It is planned once every one of them is Done — the planner named them as "
        f"the reason it could not plan (planner-named: {named}), so each holds until "
        "it is Done, even an epic that is built out or a proof."))


def decide_receipt(epic: str, waits_on: str, named: str = "") -> str:
    """`plan.yml`'s decide/wait receipt: today's text when `named` is empty,
    the contract's marked form when it is not."""
    if not named:
        detail = (
            f"⏸️ epic-waits: {epic} waits in Queued on its formal blocker(s) {waits_on}. "
            "It is planned once every one is Done, an In Progress epic that is built "
            "out, or the proof of an epic that is Done or built out — nothing is asked "
            "of anyone until then.")
    else:
        detail = (
            f"⏸️ epic-waits: {epic} waits in Queued on its formal blocker(s) {waits_on}. "
            "It is planned once every one is Done, an In Progress epic that is built "
            "out, or the proof of an epic that is Done or built out — except a blocker "
            f"the planner named as the reason it could not plan (planner-named: {named}), "
            "which holds until it is Done. Nothing is asked of anyone until then.")
    return pipeline_act.receipt(ACT, detail)


def _node(body: str, at: str = AT) -> dict:
    return {"body": body, "createdAt": at}


# --------------------------------------------------------------------------
# the board
# --------------------------------------------------------------------------
def _waiting(epic, *blocked_by):
    """The waiting epic as the pass's epic record carries it."""
    return {
        "identifier": epic,
        "description": "**Repo:** agent-bureau\nan epic still to be planned",
        "state": {"name": reconcile.QUEUE_LANE},
        "children": {"nodes": []},
        "history": {"nodes": []},
        "comments": {"nodes": [], "pageInfo": {"hasNextPage": False}},
        "inverseRelations": {
            "nodes": [{"type": "blocks", "issue": {"identifier": i, "state": {"name": s}}}
                      for i, s in blocked_by],
            "pageInfo": {"hasNextPage": False, "endCursor": None},
        },
    }


def _kid(identifier, state, *, title="a build card"):
    return {"identifier": identifier, "title": title, "state": {"name": state},
            "labels": {"nodes": [], "pageInfo": {"hasNextPage": False}},
            "children": {"nodes": []}}


def _epic(identifier, kids, *, state="In Progress"):
    """A blocker epic as `_blocker_epic`'s read returns it."""
    return {"identifier": identifier, "title": f"[EPIC] agent-bureau: {identifier}",
            "priority": 3, "createdAt": AT, "state": {"name": state},
            "children": {"nodes": list(kids), "pageInfo": {"hasNextPage": False}}}


#: B with its one build card Done and only its proof open: built out.
B_BUILT_OUT = _epic(B, [_kid("DRE-9691", "Done"),
                        _kid(B_PROOF, "Backlog", title="PROOF: the blocking epic works live")])

#: DRE-9626 as the single-issue read returns it: a proof whose epic is Done.
PROOF_CARD = {
    "identifier": PROOF,
    "title": "PROOF: the design is approved on the live console",
    "state": {"name": "Hand-work"},
    "parent": {"identifier": DONE_A, "state": {"name": "Done"}},
}


class FakeLinear:
    """The pass's epic record, `_blocker_epic`'s read and `_blocker_card`'s
    read, with the waiting epic's thread read through `comment_timeline`."""

    def __init__(self, waiting, *, epics=(), cards=(), thread=()):
        self.waiting = waiting
        self.epics = {e["identifier"]: e for e in epics}
        self.cards = {c["identifier"]: c for c in cards}
        self.thread = thread
        self.thread_reads: list[str] = []

    def gql(self, query, variables=None, **_kw):
        v = variables or {}
        flat = " ".join(query.split())
        if "$numbers" in flat and "comments(first: 250)" in flat:
            wanted = {f"DRE-{n}" for n in v["numbers"]}
            return {"issues": {"nodes": [self.waiting]
                               if self.waiting["identifier"] in wanted else []}}
        if "$numbers" in flat and "comments(first: 1)" in flat:
            found = self.epics.get(f"DRE-{v['numbers'][0]}")
            return {"issues": {"nodes": [found] if found else []}}
        if "issue(id: $id)" in flat and "trashed" in flat:
            found = self.epics.get(v.get("id")) or {}
            return {"issue": {"children": {
                "pageInfo": {"hasNextPage": False, "endCursor": None},
                "nodes": [dict(k, trashed=None)
                          for k in (found.get("children") or {}).get("nodes") or []]}}}
        if "$numbers" in flat and "history(" not in flat:
            found = self.cards.get(f"DRE-{v['numbers'][0]}")
            return {"issues": {"nodes": [found] if found else []}}
        if "$numbers" in flat:
            # The waiting epic's record with its lane moves.
            return {"issues": {"nodes": [self.waiting],
                               "pageInfo": {"hasNextPage": False, "endCursor": None}}}
        raise linear_ops.LinearError(f"FakeLinear: unexpected query {flat[:80]}")

    def timeline(self, identifier, **_kw):
        self.thread_reads.append(identifier)
        if isinstance(self.thread, Exception):
            raise self.thread
        return list(self.thread)


def _return_pass(fake, epic):
    with patch.object(linear_ops, "gql", side_effect=fake.gql), \
            patch.object(linear_ops, "comment_timeline", side_effect=fake.timeline), \
            patch.object(linear_ops, "cmd_advance", return_value=True) as advance, \
            patch.object(linear_ops, "cmd_comment") as comment:
        reconcile.return_waiting_epics({epic})
    return advance, comment


def _hook(fake, epic, done):
    """`advance_unblocked_epics`, fired as `done` closes, with `epic` the one
    card it blocks, still in Queued."""
    with patch.object(linear_ops, "gql", side_effect=fake.gql), \
            patch.object(linear_ops, "comment_timeline", side_effect=fake.timeline), \
            patch.object(reconcile.door_reads, "linear_dependents",
                         return_value=[{"identifier": epic}]), \
            patch.object(reconcile, "card_state", return_value=reconcile.QUEUE_LANE), \
            patch.object(linear_ops, "cmd_advance", return_value=True) as advance, \
            patch.object(linear_ops, "cmd_comment") as comment:
        reconcile.advance_unblocked_epics(done)
    return advance, comment


def _receipts(comment, epic):
    return [c.args[1] for c in comment.call_args_list if c.args[0] == epic]


def _line(epic, blocker, state):
    return (f"epic-gate: {epic} is held by a formal blockedBy relation on {blocker} "
            f"({state}) — {WHY}")


def _incident(proof_state="Hand-work", thread=None):
    waiting = _waiting(E, (DONE_A, "Done"), (DONE_B, "Done"), (PROOF, proof_state))
    if thread is None:
        thread = [_node(route_receipt(E, [(PROOF, "Hand-work")]))]
    return FakeLinear(waiting, cards=[PROOF_CARD], thread=thread)


def _built_out_case(b_state="In Progress", thread=None):
    if thread is None:
        thread = [_node(route_receipt(W, [(B, "In Progress")]))]
    return FakeLinear(_waiting(W, (B, b_state)), epics=[B_BUILT_OUT], thread=thread)


# --------------------------------------------------------------------------
# the reader
# --------------------------------------------------------------------------
def test_planner_named_blockers_reads_the_marker_off_the_newest_receipt():
    thread = [_node("a person's comment"),
              _node(route_receipt(E, [(PROOF, "Hand-work"), (DONE_B, "In Review")]))]
    with patch.object(linear_ops, "comment_timeline", return_value=thread):
        assert reconcile.planner_named_blockers(E) == frozenset({PROOF, DONE_B})


def test_a_receipt_without_the_marker_names_nothing():
    thread = [_node(decide_receipt(E, f"{PROOF} (Hand-work)"))]
    with patch.object(linear_ops, "comment_timeline", return_value=thread):
        assert reconcile.planner_named_blockers(E) == frozenset()


def test_no_receipt_names_nothing():
    with patch.object(linear_ops, "comment_timeline", return_value=[_node("hello")]):
        assert reconcile.planner_named_blockers(E) == frozenset()


def test_a_newer_markerless_receipt_ends_the_planner_named_wait():
    thread = [_node(route_receipt(E, [(PROOF, "Hand-work")])),
              _node(decide_receipt(E, f"{PROOF} (Hand-work)"), LATER)]
    with patch.object(linear_ops, "comment_timeline", return_value=thread):
        assert reconcile.planner_named_blockers(E) == frozenset()


def test_a_marked_body_without_the_acts_trailer_is_not_a_receipt():
    """The same test `_standing_hold` makes: the opener AND the act's trailer."""
    bare = route_receipt(E, [(PROOF, "Hand-work")]).split("\n")[0]
    assert pipeline_act.read_trailer(bare) is None
    with patch.object(linear_ops, "comment_timeline", return_value=[_node(bare)]):
        assert reconcile.planner_named_blockers(E) == frozenset()


def test_the_decide_receipts_marked_form_names_its_blockers():
    thread = [_node(decide_receipt(E, f"{PROOF} (Hand-work)", named=PROOF))]
    with patch.object(linear_ops, "comment_timeline", return_value=thread):
        assert reconcile.planner_named_blockers(E) == frozenset({PROOF})


def test_a_thread_that_cannot_be_read_raises():
    with patch.object(linear_ops, "comment_timeline",
                      side_effect=linear_ops.LinearError("Linear is down")):
        with pytest.raises(linear_ops.LinearError):
            reconcile.planner_named_blockers(E)


def test_both_receipt_forms_still_name_their_blockers_to_the_standing_hold():
    """The marker sits inside the span `_EPIC_HOLD_BLOCKERS` reads, so the
    removed-relation reading is unchanged for both forms."""
    for body in (route_receipt(E, [(PROOF, "Hand-work")]),
                 decide_receipt(E, f"{PROOF} (Hand-work)", named=PROOF)):
        match = reconcile._EPIC_HOLD_BLOCKERS.search(body)
        assert match and set(reconcile._CARD_ID.findall(match.group(1))) == {PROOF}


# --------------------------------------------------------------------------
# 1 + 2: the DRE-9616 replay, in the sweep
# --------------------------------------------------------------------------
def test_the_replay_return_pass_holds_the_epic_on_the_named_proof(capsys):
    fake = _incident()
    advance, comment = _return_pass(fake, E)
    out = capsys.readouterr().out
    advance.assert_not_called()
    assert _receipts(comment, E) == [], out
    assert _line(E, PROOF, "Hand-work") in out.splitlines(), out
    assert fake.thread_reads == [E]


def test_the_replay_returns_the_epic_once_the_named_proof_is_done(capsys):
    fake = _incident(proof_state="Done")
    with patch.object(reconcile, "planner_named_blockers",
                      wraps=reconcile.planner_named_blockers) as named:
        advance, comment = _return_pass(fake, E)
    out = capsys.readouterr().out
    advance.assert_called_once_with(E, "Planning", reconcile.QUEUE_FROM)
    receipts = _receipts(comment, E)
    assert len(receipts) == 1 and receipts[0].startswith("🧹 Auto-advanced"), receipts
    assert WHY not in out
    # Every blocker is closed, so nothing was released: the marker is never read.
    named.assert_not_called()


def test_the_replay_hook_leaves_the_epic_in_queued_while_the_proof_is_open(capsys):
    fake = _incident()
    advance, comment = _hook(fake, E, DONE_A)
    out = capsys.readouterr().out
    advance.assert_not_called()
    assert _receipts(comment, E) == [], out
    assert _line(E, PROOF, "Hand-work") in out.splitlines(), out


def test_the_replay_hook_returns_the_epic_once_the_proof_is_done(capsys):
    advance, comment = _hook(_incident(proof_state="Done"), E, DONE_A)
    advance.assert_called_once_with(E, "Planning", reconcile.QUEUE_FROM)
    assert len(_receipts(comment, E)) == 1


# --------------------------------------------------------------------------
# 3: a built-out In Progress epic the planner named
# --------------------------------------------------------------------------
def test_the_return_pass_holds_a_named_built_out_epic(capsys):
    advance, comment = _return_pass(_built_out_case(), W)
    out = capsys.readouterr().out
    advance.assert_not_called()
    assert _receipts(comment, W) == []
    assert _line(W, B, "In Progress") in out.splitlines(), out


def test_the_hook_holds_a_named_built_out_epic(capsys):
    advance, comment = _hook(_built_out_case(), W, "DRE-9600")
    out = capsys.readouterr().out
    advance.assert_not_called()
    assert _line(W, B, "In Progress") in out.splitlines(), out


def test_the_return_pass_returns_it_once_the_blocker_epic_is_done(capsys):
    advance, comment = _return_pass(_built_out_case(b_state="Done"), W)
    advance.assert_called_once_with(W, "Planning", reconcile.QUEUE_FROM)
    assert len(_receipts(comment, W)) == 1


# --------------------------------------------------------------------------
# the epic wait, through `_read_epic_wait`
# --------------------------------------------------------------------------
def _read_wait(fake, epic, monkeypatch, *, history=()):
    """`_read_epic_wait` on the fake board: the epic's own read off a stubbed
    door, the blockers' reads and the thread off the fake."""
    monkeypatch.setattr(planning_route, "_door_wait", lambda _lops, ident: {
        "identifier": ident, "children": {"nodes": []},
        "inverseRelations": fake.waiting["inverseRelations"]})
    with patch.object(linear_ops, "gql", side_effect=fake.gql), \
            patch.object(linear_ops, "comment_timeline", side_effect=fake.timeline), \
            patch.object(linear_ops, "lane_history", return_value=list(history)):
        return planning_route._read_epic_wait(linear_ops, epic)


def test_the_replay_epic_wait_holds_the_named_proof(monkeypatch):
    got = _read_wait(_incident(), E, monkeypatch)
    assert got.wait is True, got
    assert got.waits_on == f"{PROOF} (Hand-work)"
    assert got.named == PROOF
    assert WHY in got.reason


def test_the_replay_epic_wait_releases_once_the_proof_is_done(monkeypatch):
    got = _read_wait(_incident(proof_state="Done"), E, monkeypatch)
    assert got.wait is False and got.named == "", got


def test_the_epic_wait_holds_a_named_built_out_epic(monkeypatch):
    got = _read_wait(_built_out_case(), W, monkeypatch)
    assert got.wait is True, got
    assert B in got.waits_on and got.named == B


def test_the_epic_wait_releases_once_the_blocker_epic_is_done(monkeypatch):
    got = _read_wait(_built_out_case(b_state="Done"), W, monkeypatch)
    assert got.wait is False and got.named == "", got


def test_the_epic_wait_keeps_todays_rule_for_a_markerless_receipt(monkeypatch):
    fake = _incident(thread=[_node(decide_receipt(E, f"{PROOF} (Hand-work)"))])
    got = _read_wait(fake, E, monkeypatch)
    assert got.wait is False and got.named == "", got


def test_an_unread_thread_falls_back_to_todays_rule_in_the_epic_wait(monkeypatch):
    fake = _incident(thread=linear_ops.LinearError("Linear is down"))
    got = _read_wait(fake, E, monkeypatch)
    assert got.wait is False and got.named == "", got
    assert fake.thread_reads == [E]


# --------------------------------------------------------------------------
# the step outputs
# --------------------------------------------------------------------------
def _outputs(path: Path) -> dict:
    return dict(line.split("=", 1) for line in path.read_text().splitlines() if line)


def test_wait_writes_named_beside_wait_and_waits_on(tmp_path, monkeypatch):
    fake = _incident()
    out = tmp_path / "out.txt"
    monkeypatch.setattr(planning_route, "_door_wait", lambda _lops, ident: {
        "identifier": ident, "children": {"nodes": []},
        "inverseRelations": fake.waiting["inverseRelations"]})
    with patch.object(linear_ops, "gql", side_effect=fake.gql), \
            patch.object(linear_ops, "comment_timeline", side_effect=fake.timeline), \
            patch.object(linear_ops, "lane_history", return_value=[]):
        assert planning_route.main(["wait", E, "--github-output", str(out)]) == 0
    written = _outputs(out)
    assert written["wait"] == "true"
    assert written["waits_on"] == f"{PROOF} (Hand-work)"
    assert written["named"] == PROOF


def test_decide_writes_named_beside_wait_and_waits_on(tmp_path, monkeypatch, capsys):
    fake = _incident()
    out = tmp_path / "out.txt"
    monkeypatch.setattr(planning_route, "_door_wait", lambda _lops, ident: {
        "identifier": ident, "children": {"nodes": []},
        "inverseRelations": fake.waiting["inverseRelations"]})
    monkeypatch.setattr(planning_route, "_read_returned_child",
                        lambda *_a, **_k: planning_route._not_returned("not one"))
    stamp = planning_shape.shape_comment("epic", "because the plan says so")
    with patch.object(linear_ops, "gql", side_effect=fake.gql), \
            patch.object(linear_ops, "comment_bodies", return_value=[stamp]), \
            patch.object(linear_ops, "comment_timeline", side_effect=fake.timeline), \
            patch.object(linear_ops, "lane_history", return_value=[]):
        assert planning_route.main(["decide", E, "--github-output", str(out)]) == 0
    written = _outputs(out)
    assert written["wait"] == "true"
    assert written["named"] == PROOF
    printed = capsys.readouterr().out
    assert f'"named": "{PROOF}"' in printed, printed


def test_decide_and_wait_write_an_empty_named_when_none_is_held(tmp_path, monkeypatch):
    fake = _incident(thread=[_node(decide_receipt(E, f"{PROOF} (Hand-work)"))])
    out = tmp_path / "out.txt"
    monkeypatch.setattr(planning_route, "_door_wait", lambda _lops, ident: {
        "identifier": ident, "children": {"nodes": []},
        "inverseRelations": fake.waiting["inverseRelations"]})
    with patch.object(linear_ops, "gql", side_effect=fake.gql), \
            patch.object(linear_ops, "comment_timeline", side_effect=fake.timeline), \
            patch.object(linear_ops, "lane_history", return_value=[]):
        planning_route.main(["wait", E, "--github-output", str(out)])
    written = _outputs(out)
    assert written["wait"] == "false" and written["named"] == ""


# --------------------------------------------------------------------------
# 5 + 6: a blocker the planner did not name keeps today's rule
# --------------------------------------------------------------------------
def test_a_markerless_receipt_on_a_proof_returns_the_epic_as_today(capsys):
    fake = _incident(thread=[_node(decide_receipt(E, f"{PROOF} (Hand-work)"))])
    advance, comment = _return_pass(fake, E)
    advance.assert_called_once_with(E, "Planning", reconcile.QUEUE_FROM)
    (receipt,) = _receipts(comment, E)
    assert f"blocker {PROOF} is a proof of built-out epic {DONE_A}" in receipt, receipt


def test_a_markerless_receipt_on_a_built_out_epic_returns_the_epic_as_today(capsys):
    fake = _built_out_case(thread=[_node(decide_receipt(W, f"{B} (In Progress)"))])
    advance, comment = _return_pass(fake, W)
    advance.assert_called_once_with(W, "Planning", reconcile.QUEUE_FROM)
    (receipt,) = _receipts(comment, W)
    assert f"blocker {B} is built out" in receipt, receipt


def test_a_newer_markerless_receipt_ends_an_older_planner_named_wait(capsys):
    fake = _incident(thread=[_node(route_receipt(E, [(PROOF, "Hand-work")])),
                             _node(decide_receipt(E, f"{PROOF} (Hand-work)"), LATER)])
    advance, _ = _return_pass(fake, E)
    advance.assert_called_once_with(E, "Planning", reconcile.QUEUE_FROM)


def test_a_marked_decide_receipt_keeps_the_planner_named_wait(capsys):
    fake = _incident(thread=[
        _node(route_receipt(E, [(PROOF, "Hand-work")])),
        _node(decide_receipt(E, f"{PROOF} (Hand-work)", named=PROOF), LATER)])
    advance, comment = _return_pass(fake, E)
    out = capsys.readouterr().out
    advance.assert_not_called()
    assert _line(E, PROOF, "Hand-work") in out.splitlines(), out


def test_a_blocker_the_planner_did_not_name_is_released_beside_one_it_did(capsys):
    """Only the named blocker holds, and only its line is printed."""
    waiting = _waiting(W, (B, "In Progress"), (PROOF, "Hand-work"))
    fake = FakeLinear(waiting, epics=[B_BUILT_OUT], cards=[PROOF_CARD],
                      thread=[_node(route_receipt(W, [(PROOF, "Hand-work")]))])
    advance, _ = _return_pass(fake, W)
    out = capsys.readouterr().out
    advance.assert_not_called()
    assert _line(W, PROOF, "Hand-work") in out.splitlines(), out
    assert _line(W, B, "In Progress") not in out.splitlines(), out


# --------------------------------------------------------------------------
# 7: an unread thread
# --------------------------------------------------------------------------
def test_an_unread_thread_leaves_the_epic_in_queued_in_the_return_pass(capsys):
    fake = _incident(thread=linear_ops.LinearError("Linear is down"))
    advance, comment = _return_pass(fake, E)
    out = capsys.readouterr().out
    advance.assert_not_called()
    assert _receipts(comment, E) == []
    (said,) = [line for line in out.splitlines() if line.startswith(f"epic-return: {E}")]
    assert "could not be read" in said and "Linear is down" in said, said
    assert reconcile.QUEUE_LANE in said, said


def test_an_unread_thread_leaves_the_epic_in_queued_in_the_hook(capsys):
    fake = _incident(thread=linear_ops.LinearError("Linear is down"))
    advance, _ = _hook(fake, E, DONE_A)
    out = capsys.readouterr().out
    advance.assert_not_called()
    assert any(line.startswith(f"epic-return: {E}") and "Linear is down" in line
               for line in out.splitlines()), out


# --------------------------------------------------------------------------
# 8: the thread is read only when a release would return the epic
# --------------------------------------------------------------------------
def test_epic_wait_reads_nothing_for_an_epic_with_children():
    card = {"identifier": E, "has_children": True,
            "inverseRelations": _waiting(E, (PROOF, "Hand-work"))["inverseRelations"]}
    asked = []
    got = planning_route.epic_wait(card, [], planner_named=lambda: asked.append(1) or frozenset())
    assert got.wait is False and asked == []


def test_epic_wait_reads_nothing_for_an_epic_with_no_open_blocker():
    card = {"identifier": E, "has_children": False,
            "inverseRelations": _waiting(E, (DONE_A, "Done"))["inverseRelations"]}
    asked = []
    got = planning_route.epic_wait(card, [], planner_named=lambda: asked.append(1) or frozenset())
    assert got.wait is False and asked == []


def test_epic_wait_reads_nothing_for_an_epic_planned_before():
    card = {"identifier": E, "has_children": False,
            "inverseRelations": _waiting(E, (PROOF, "Hand-work"))["inverseRelations"]}
    history = [{"createdAt": AT, "toState": {"name": "In Progress"}}]
    asked = []
    got = planning_route.epic_wait(card, history,
                                   planner_named=lambda: asked.append(1) or frozenset())
    assert got.wait is False and asked == []


def test_epic_wait_reads_the_set_at_most_once(monkeypatch):
    fake = _incident()
    card = {"identifier": E, "has_children": False,
            "inverseRelations": fake.waiting["inverseRelations"]}
    asked = []
    with patch.object(linear_ops, "gql", side_effect=fake.gql):
        got = planning_route.epic_wait(
            card, [], planner_named=lambda: asked.append(1) or frozenset({PROOF}))
    assert asked == [1]
    assert got.wait is True and got.named == PROOF


# --------------------------------------------------------------------------
# strict_blockers, with and without the set
# --------------------------------------------------------------------------
def test_strict_blockers_holds_a_named_proof_and_a_named_built_out_epic():
    waiting = _waiting(W, (B, "In Progress"), (PROOF, "Hand-work"))
    fake = FakeLinear(waiting, epics=[B_BUILT_OUT], cards=[PROOF_CARD])
    card = {"identifier": W, "inverseRelations": waiting["inverseRelations"]}
    with patch.object(linear_ops, "gql", side_effect=fake.gql):
        assert planning_route.strict_blockers(card)[0] == {}
        held, released = planning_route.strict_blockers(
            card, planner_named=frozenset({B, PROOF}))
    assert held == {B: WHY, PROOF: WHY}
    assert released == {}


def test_strict_blockers_with_no_set_releases_both_as_today():
    waiting = _waiting(W, (B, "In Progress"), (PROOF, "Hand-work"))
    fake = FakeLinear(waiting, epics=[B_BUILT_OUT], cards=[PROOF_CARD])
    card = {"identifier": W, "inverseRelations": waiting["inverseRelations"]}
    with patch.object(linear_ops, "gql", side_effect=fake.gql):
        held, released = planning_route.strict_blockers(card)
    assert held == {}
    assert set(released) == {B, PROOF}


def test_the_epic_wait_has_a_named_field_that_no_wait_leaves_empty():
    assert planning_route._no_wait("why").named == ""
    assert planning_route.EpicWait(wait=False, waits_on="", reason="r").named == ""


# --------------------------------------------------------------------------
# 9: the two seams
# --------------------------------------------------------------------------
class _Lops:
    def __init__(self, *, served=None, history=(), history_error=None):
        self.served, self.history, self.history_error = served, list(history), history_error
        self.door_asked = []

    def card_via_door(self, identifier, **kwargs):
        self.door_asked.append((identifier, kwargs))
        return self.served

    def lane_history(self, identifier, **_kw):
        if self.history_error:
            raise self.history_error
        return self.history


RELATIONS = {"pageInfo": {"hasNextPage": False}, "nodes": [
    {"type": "blocks", "issue": {"identifier": PROOF, "state": {"name": "Hand-work"}}}]}


def test_read_epic_for_wait_reads_the_door_first(monkeypatch):
    node = {"identifier": E, "children": {"nodes": [{"id": "kid"}]},
            "inverseRelations": RELATIONS}
    lops = _Lops(served=(node, None), history=[{"toState": {"name": "Planning"}}])
    monkeypatch.setattr(door_reads, "linear_cards",
                        lambda *_a, **_k: pytest.fail("the door answered"))
    card, history = planning_route.read_epic_for_wait(lops, E)
    assert card == {"identifier": E, "inverseRelations": RELATIONS, "has_children": True}
    assert history == [{"toState": {"name": "Planning"}}]
    assert lops.door_asked and lops.door_asked[0][1].get("relations") is True


def test_read_epic_for_wait_reads_the_doors_linear_copy_otherwise(monkeypatch):
    asked = []

    def copy(ids, **kwargs):
        asked.append((list(ids), kwargs))
        return [{"identifier": E, "children": {"nodes": []}, "inverseRelations": RELATIONS}]

    monkeypatch.setattr(door_reads, "linear_cards", copy)
    lops = _Lops()
    card, history = planning_route.read_epic_for_wait(lops, E)
    assert card == {"identifier": E, "inverseRelations": RELATIONS, "has_children": False}
    assert history == []
    ((ids, kwargs),) = asked
    assert ids == [E] and kwargs["comments"] == 1 and kwargs["relations"] is True
    assert kwargs["lops"] is lops


def test_read_epic_for_wait_raises_with_todays_two_reasons(monkeypatch):
    def down(*_a, **_k):
        raise linear_ops.LinearError("Linear is down")

    monkeypatch.setattr(door_reads, "linear_cards", down)
    with pytest.raises(planning_route.EpicUnread) as unread:
        planning_route.read_epic_for_wait(_Lops(), E)
    assert str(unread.value) == "its relations and children could not be read (Linear is down)"

    monkeypatch.setattr(door_reads, "linear_cards", lambda *_a, **_k: [])
    with pytest.raises(planning_route.EpicUnread) as unread:
        planning_route.read_epic_for_wait(
            _Lops(history_error=linear_ops.LinearError("history refused")), E)
    assert str(unread.value) == "its lane history could not be read (history refused)"


def test_read_epic_wait_turns_an_unread_epic_into_no_wait(monkeypatch):
    def unread(_lops, _identifier):
        raise planning_route.EpicUnread("its lane history could not be read (x)")

    monkeypatch.setattr(planning_route, "read_epic_for_wait", unread)
    got = planning_route._read_epic_wait(_Lops(), E)
    assert got.wait is False and got.reason == "its lane history could not be read (x)"


def test_planned_before_answers_empty_for_an_epic_never_planned():
    card = {"identifier": E, "has_children": False, "inverseRelations": RELATIONS}
    assert planning_route.planned_before(card, [{"toState": {"name": "Queued"}}]) == ""


def test_planned_before_names_children_and_an_earlier_green_light():
    card = {"identifier": E, "has_children": True, "inverseRelations": RELATIONS}
    history = [{"toState": {"name": "In Progress"}}]
    said = planning_route.planned_before(card, history)
    assert said == (
        "it has children and its lane history moves it to In Progress (an earlier "
        "green light), so it was planned before and is re-planned rather than held "
        f"on {PROOF} (Hand-work)")
    assert planning_route.planned_before(dict(card, has_children=False), history).startswith(
        "its lane history moves it to In Progress")


def _functions_calling(source: str, dotted: str) -> dict[str, list[ast.Call]]:
    owner, name = dotted.split(".")
    found: dict[str, list[ast.Call]] = {}
    for fn in ast.walk(ast.parse(source)):
        if not isinstance(fn, ast.FunctionDef):
            continue
        for call in ast.walk(fn):
            if (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
                    and call.func.attr == name and isinstance(call.func.value, ast.Name)
                    and call.func.value.id == owner):
                found.setdefault(fn.name, []).append(call)
    return found


def test_the_epic_waits_linear_copy_has_one_call_site_read_epic_for_wait():
    """The epic's Linear read — `door_reads.linear_cards` with its relations —
    is made in `read_epic_for_wait` and nowhere else in the module. The other
    function that calls the copy, `_linear_family`, reads a returned child's
    family (DRE-9311) and asks for no relations."""
    source = (ROOT / "scripts" / "planning_route.py").read_text(encoding="utf-8")
    callers = _functions_calling(source, "door_reads.linear_cards")
    with_relations = {
        fn for fn, calls in callers.items()
        if any(kw.arg == "relations" for call in calls for kw in call.keywords)}
    assert with_relations == {"read_epic_for_wait"}, callers
    assert set(callers) == {"read_epic_for_wait", "_linear_family"}, callers
    assert "_read_epic_wait" not in callers
