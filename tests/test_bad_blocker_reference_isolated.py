"""TDD for per-card isolation of unresolvable blocker references (DRE-2035).

PROBLEM: linear_ops.gql raised `SystemExit(f"linear error: …")` on ANY Linear
API error. card_state() calls it uncaught from promote_ready and
epic_blockers_unmet — and SystemExit subclasses BaseException, so the epic
gate's `except Exception` never caught it. One typo'd blocker reference (the
phrase "Blocked by" + a card id that doesn't exist) on ANY card the sweep
reads killed the ENTIRE sweep, every run — promotion, nudges, and the
dead-run machinery all down for the whole fleet until a human found the
offending card. Self-demonstrated 2026-07-11: the DRE-2035 card body itself
contained a literal example reference and killed every sweep until defanged.

FIX UNDER TEST:
  1. linear_ops raises LinearError (a RuntimeError) — never SystemExit — for
     API/reference errors; the CLI __main__ converts it to a nonzero exit
     explicitly at top level, so command-line behavior is unchanged.
  2. promote_ready isolates per-card failures: a card the gate cannot evaluate
     is SKIPPED with a loud ERROR line + ONE explanatory comment (keyed on
     reconcile.BAD_REF_TAG, like DEAD_TAG), and the rest of the sweep proceeds.
  3. epic_blockers_unmet fails SAFE (returns blocked) rather than dying.
  4. A sweep-level summary line counts skipped-card errors.

WHAT DRE-2676 CHANGED, AND WHAT IT DID NOT. The typo'd id itself is no longer
a reference the gate resolves at all: a dependency is a `blockedBy` relation,
so `Blocked by: DRE-99999` with no relation behind it is a CARD DEFECT, named
and routed to Triage rather than skipped as unevaluable. Every guarantee this
card bought is still asserted below — the sweep survives it, the offending card
is never promoted, its siblings are unaffected, it is told once and only once,
and a write failure is never diagnosed as a reference failure. What changed is
the diagnosis, and it changed to a more accurate one: a nonexistent card cannot
be the blocker the gate is waiting for, so nothing waits.

Run: cd bureau-pipeline && python3 -m pytest tests/ -v
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/agent-bureau")
os.environ.setdefault("REPO_SLUG", "agent-bureau")

import linear_ops  # noqa: E402
import prose_blockers  # noqa: E402
import reconcile  # noqa: E402
import routing_verdict  # noqa: E402

# The nonexistent card id, and the blocker line built HERE — never written
# out in card text, where the sweep's parser would match it (the first
# version of the DRE-2035 card body did exactly that and killed every sweep).
BAD_ID = "DRE-99999"
BAD_BLOCKER_LINE = "Blocked by: " + BAD_ID

# Every candidate below carries one, because since DRE-3385 a card with NO
# routing verdict is refused promotion outright — and a fixture refused for
# that would say nothing about the blocker-reference isolation under test here.
FLEET = routing_verdict.verdict_comment(
    "FLEET", "the acceptance criteria are unit-testable")


@pytest.fixture(autouse=True)
def _pin_and_reset(monkeypatch):
    """Pin REPO_SLUG (bound at import) and reset the module-level skip
    collector so tests never see each other's skips."""
    monkeypatch.setattr(reconcile, "REPO_SLUG", "agent-bureau")
    reconcile._card_skips.clear()
    reconcile._write_failures.clear()


def _candidate(identifier: str, description_extra: str = "") -> dict:
    """A Backlog child eligible on every ground (active parent epic, no
    agent-blocker) — only blocker-reference resolution can hold it back."""
    return {
        "identifier": identifier,
        "description": "**Repo:** agent-bureau\nwork\n" + description_extra,
        "parent": {"identifier": "DRE-800", "state": {"name": "In Progress"}},
        "labels": {"nodes": [{"name": "size:M"}]},
        "comments": {"nodes": [{"body": FLEET}]},
        "inverseRelations": {"nodes": []},
    }


def _entity_not_found(identifier: str):
    raise linear_ops.LinearError(
        f"linear error: Entity not found: Issue - could not find {identifier}"
    )


# ---------------------------------------------------------------------------
# linear_ops: LinearError, never SystemExit
# ---------------------------------------------------------------------------
class _Resp:
    """Minimal urlopen context-manager stand-in returning a fixed payload."""

    def __init__(self, payload: dict):
        self._body = json.dumps(payload).encode()

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> bool:
        return False


def test_gql_api_error_raises_linear_error_not_system_exit():
    """An errors payload from Linear raises LinearError — a RuntimeError that
    ordinary `except Exception` handlers catch — never SystemExit."""
    payload = {"errors": [{"message": "Entity not found: Issue"}]}
    with patch.object(
        linear_ops.urllib.request, "urlopen", return_value=_Resp(payload)
    ):
        with pytest.raises(linear_ops.LinearError) as exc_info:
            linear_ops.gql("query { issue(id: $id) { id } }", {"id": BAD_ID})
    assert not isinstance(exc_info.value, SystemExit)
    assert isinstance(exc_info.value, RuntimeError)


def test_unknown_state_name_raises_linear_error():
    """The reference-error path (no such workflow state) is a LinearError too."""
    with patch.object(
        linear_ops, "gql", return_value={"workflowStates": {"nodes": []}}
    ):
        with pytest.raises(linear_ops.LinearError):
            linear_ops.state_id_and_type("team-1", "No Such State")


def test_module_never_raises_system_exit():
    """No `raise SystemExit` anywhere in linear_ops — the ONLY process exit
    is the explicit sys.exit in the CLI __main__ block."""
    source = (Path(linear_ops.__file__)).read_text()
    assert "raise SystemExit" not in source


def _live(*cards):
    """The live re-check of one Queued card (`_live_queued_card`, DRE-9308),
    answered from the same cards the board read handed the gate."""
    return lambda ident: [c for c in cards if c["identifier"] == ident]


# ---------------------------------------------------------------------------
# promote_ready: one bad card is one bad card, never the sweep
#
# The typo'd id is now read as a prose claim the board does not corroborate
# (DRE-2676), so the card is refused, told, and routed to Triage instead of
# being skipped. Every isolation guarantee below is the one DRE-2035 bought.
# ---------------------------------------------------------------------------
def test_bad_reference_does_not_stop_other_cards_from_promoting():
    """The headline acceptance: DRE-100 carries a blocker line naming a
    nonexistent card and is evaluated FIRST (lowest number); DRE-200 is clean.
    DRE-200 must still promote."""
    bad = _candidate("DRE-100", BAD_BLOCKER_LINE)
    good = _candidate("DRE-200")
    with patch.object(reconcile, "backlog_children", return_value=[bad, good]), \
        patch.object(reconcile, "_live_queued_card", side_effect=_live(bad, good)), \
        patch.object(reconcile, "epic_blockers_unmet", return_value=False), \
        patch.object(reconcile.linear_ops, "count_comments", return_value=0), \
        patch.object(reconcile.linear_ops, "cmd_advance") as advance, \
        patch.object(reconcile.linear_ops, "cmd_comment"):
        promoted = reconcile.promote_ready(active_count=0)
    assert promoted == 1
    assert ("DRE-200", "In Progress", reconcile.QUEUE_FROM) in [c.args for c in advance.mock_calls]


def test_bad_card_gets_exactly_one_comment_across_sweeps():
    """Sweep 1 (no prior comment) posts the explanatory comment; sweep 2
    (comment already on the card) posts nothing — one comment, ever."""
    bad = _candidate("DRE-100", BAD_BLOCKER_LINE)

    def _sweep(prior_comments: int) -> list[str]:
        with patch.object(reconcile, "backlog_children", return_value=[bad]), \
            patch.object(reconcile, "_live_queued_card", side_effect=_live(bad)), \
            patch.object(reconcile, "epic_blockers_unmet", return_value=False), \
            patch.object(
                reconcile.linear_ops, "count_comments", return_value=prior_comments
            ), \
            patch.object(reconcile.linear_ops, "cmd_advance"), \
            patch.object(reconcile.linear_ops, "cmd_comment") as comment:
            reconcile.promote_ready(active_count=0)
        return [
            call.args[1]
            for call in comment.call_args_list
            if prose_blockers.CARD_TAG in call.args[1]
        ]

    first = _sweep(prior_comments=0)
    assert len(first) == 1
    assert BAD_ID in first[0]  # plain-English, and it names the claim
    second = _sweep(prior_comments=1)
    assert second == []


def test_skipped_card_is_never_promoted():
    """The bad card itself is never advanced to Todo on a dependency claim the
    board does not hold."""
    bad = _candidate("DRE-100", BAD_BLOCKER_LINE)
    with patch.object(reconcile, "backlog_children", return_value=[bad]), \
        patch.object(reconcile, "_live_queued_card", side_effect=_live(bad)), \
        patch.object(reconcile, "epic_blockers_unmet", return_value=False), \
        patch.object(reconcile.linear_ops, "count_comments", return_value=0), \
        patch.object(reconcile.linear_ops, "cmd_advance") as advance, \
        patch.object(reconcile.linear_ops, "cmd_comment"):
        promoted = reconcile.promote_ready(active_count=0)
    assert promoted == 0
    assert ("DRE-100", "In Progress", reconcile.QUEUE_FROM) not in [c.args for c in advance.mock_calls]


def test_the_unevaluable_card_path_still_isolates_one_card(capsys):
    """The read-guard itself, pinned. Every read the gate makes to EVALUATE a
    card sits inside it, and a LinearError from any of them must skip that one
    card — loudly, with a summary line — and leave the rest of the fleet's
    sweep alone. This is the contract DRE-2035 bought; the reads behind it have
    changed and the isolation must not."""
    bad = _candidate("DRE-100")
    bad["parent"] = {"identifier": "DRE-801", "state": {"name": "In Progress"}}
    good = _candidate("DRE-200")

    def _gate(epic_identifier):
        # The gate is consulted once per EPIC per sweep, so the two candidates
        # sit under different epics — otherwise the second card would inherit
        # the first's cached answer and the isolation would go untested.
        if epic_identifier == "DRE-801":
            _entity_not_found(epic_identifier)
        return False

    with patch.object(reconcile, "backlog_children", return_value=[bad, good]), \
        patch.object(reconcile, "_live_queued_card", side_effect=_live(bad, good)), \
        patch.object(reconcile, "epic_blockers_unmet", side_effect=_gate), \
        patch.object(reconcile.linear_ops, "count_comments", return_value=0), \
        patch.object(reconcile.linear_ops, "cmd_advance") as advance, \
        patch.object(reconcile.linear_ops, "cmd_comment"):
        promoted = reconcile.promote_ready(active_count=0)
    assert promoted == 1
    assert ("DRE-200", "In Progress", reconcile.QUEUE_FROM) in [c.args for c in advance.mock_calls]
    captured = capsys.readouterr()
    assert "ERROR" in captured.err and "DRE-100" in captured.err
    assert "1 card(s) SKIPPED" in captured.out + captured.err


def test_comment_failure_does_not_kill_the_sweep():
    """Reporting must never block the sweep: even when posting the refusal
    comment ITSELF fails, the clean sibling still promotes."""
    bad = _candidate("DRE-100", BAD_BLOCKER_LINE)
    good = _candidate("DRE-200")

    def _comment(identifier, body, *flags):
        if prose_blockers.CARD_TAG in body:
            _entity_not_found(identifier)

    with patch.object(reconcile, "backlog_children", return_value=[bad, good]), \
        patch.object(reconcile, "_live_queued_card", side_effect=_live(bad, good)), \
        patch.object(reconcile, "epic_blockers_unmet", return_value=False), \
        patch.object(reconcile.linear_ops, "count_comments", return_value=0), \
        patch.object(reconcile.linear_ops, "cmd_advance") as advance, \
        patch.object(reconcile.linear_ops, "cmd_comment", side_effect=_comment):
        promoted = reconcile.promote_ready(active_count=0)
    assert promoted == 1
    assert ("DRE-200", "In Progress", reconcile.QUEUE_FROM) in [c.args for c in advance.mock_calls]


# ---------------------------------------------------------------------------
# A WRITE failure is NOT a bad reference: the promote mutations sit outside
# the read-guard, so a LinearError from cmd_advance/cmd_comment must not stamp
# the card with the "reference doesn't resolve" diagnostic (critic PR #89).
# ---------------------------------------------------------------------------
def test_advance_write_failure_is_not_a_bad_reference():
    """A clean card whose gate passes but whose cmd_advance raises LinearError
    must NOT be diagnosed as a bad reference: skip_bad_reference is never
    called, no BAD_REF_TAG comment is posted, and the failure lands on the
    _write_failures path instead."""
    good = _candidate("DRE-200")  # no blocker line — the gate passes

    def _advance(*args, **kwargs):
        raise linear_ops.LinearError("linear error: rate limited")

    with patch.object(reconcile, "backlog_children", return_value=[good]), \
        patch.object(reconcile, "_live_queued_card", side_effect=_live(good)), \
        patch.object(reconcile, "epic_blockers_unmet", return_value=False), \
        patch.object(reconcile, "skip_bad_reference") as skip, \
        patch.object(reconcile.linear_ops, "count_comments", return_value=0), \
        patch.object(
            reconcile.linear_ops, "cmd_advance", side_effect=_advance
        ), \
        patch.object(reconcile.linear_ops, "cmd_comment") as comment:
        promoted = reconcile.promote_ready(active_count=0)
    assert promoted == 0
    skip.assert_not_called()  # a write failure is not a reference failure
    assert not any(
        reconcile.BAD_REF_TAG in call.args[1] for call in comment.call_args_list
    )
    assert any("DRE-200" in f for f in reconcile._write_failures)


def test_comment_write_failure_after_advance_is_not_a_bad_reference():
    """cmd_advance succeeds (the card DID move) but the follow-up
    'Auto-promoted' cmd_comment raises: the card must not receive a false
    bad-reference alarm, and skip_bad_reference is never called."""
    good = _candidate("DRE-200")

    def _comment(identifier, body):
        raise linear_ops.LinearError("linear error: rate limited")

    with patch.object(reconcile, "backlog_children", return_value=[good]), \
        patch.object(reconcile, "_live_queued_card", side_effect=_live(good)), \
        patch.object(reconcile, "epic_blockers_unmet", return_value=False), \
        patch.object(reconcile, "skip_bad_reference") as skip, \
        patch.object(reconcile.linear_ops, "count_comments", return_value=0), \
        patch.object(reconcile.linear_ops, "cmd_advance") as advance, \
        patch.object(reconcile.linear_ops, "cmd_comment", side_effect=_comment):
        promoted = reconcile.promote_ready(active_count=0)
    advance.assert_called_once_with("DRE-200", "In Progress", reconcile.QUEUE_FROM)
    assert promoted == 0  # comment failed, so the card is not counted promoted
    skip.assert_not_called()
    assert any("DRE-200" in f for f in reconcile._write_failures)


# ---------------------------------------------------------------------------
# epic_blockers_unmet: a bad reference on the EPIC fails safe, not fatal
# ---------------------------------------------------------------------------
def test_epic_bad_blocker_reference_fails_safe_blocked():
    """An epic whose description-line blocker doesn't resolve reads as
    BLOCKED (children held, sweep alive) — never an escaping exception. Since
    DRE-2676 the reason is that the line claims a relation the board does not
    hold, which for a nonexistent card it never could."""
    epic = {
        "identifier": "DRE-800",
        "description": "**Repo:** agent-bureau\n" + BAD_BLOCKER_LINE + "\nepic",
        "inverseRelations": {"nodes": []},
    }
    with patch.object(reconcile, "_fetch_epic_relations", return_value=epic), \
        patch.object(reconcile.linear_ops, "count_comments", return_value=0), \
        patch.object(reconcile.linear_ops, "first_comment_at", return_value=None), \
        patch.object(reconcile.linear_ops, "cmd_comment"):
        assert reconcile.epic_blockers_unmet("DRE-800") is True
