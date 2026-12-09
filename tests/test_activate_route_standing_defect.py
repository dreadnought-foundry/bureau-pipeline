"""An epic's activation stays green when its closing queue check finds only a
standing card defect, and the sweep keeps that alarm (DRE-10044).

Agent Plan run 48336075491 activated epic DRE-9928 on 2026-12-09: the epic
moved to In Progress and `▶️ Epic activated (3 children)` was posted. The
activate step in `plan.yml` then ran `reconcile.py --promote-only` over the
whole board, which found DRE-9918 — an unrelated card standing in Queued with
no routing verdict since 2026-12-08 21:18 UTC — and exited 1. The medic read
an Agent Plan run as `normal` (`medic_classify.is_standing_defect` reads the
closing line only on a Reconcile run, by design), retried it, the retry
activated the epic a second time, and the medic then posted a platform-fault
diagnosis on an epic with nothing wrong.

The fix is on the activate route alone: a `--promote-only` pass carrying the
activate route's marker that records zero write failures and one or more
unfixed card defects prints every `ERROR:` line and the closing line exactly as
before, says the sweep carries them, and exits 0. A write failure there still
exits 1, and every other `--promote-only` pass — the Reconcile workflow's —
still exits 1 on a standing defect.

Nothing here reaches Linear or GitHub: the board run 48336075491 read is
rebuilt in memory, and the real `promote_ready` gate is driven over it with
the clock pinned to the run's.
"""
from __future__ import annotations

import os
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/agent-bureau")
os.environ.setdefault("REPO_SLUG", "agent-bureau")

import mid_epic  # noqa: E402
import plan_critic  # noqa: E402
import reconcile  # noqa: E402
import routing_verdict  # noqa: E402

WORKFLOWS = ROOT / ".github" / "workflows"

#: The run's clock: the second attempt's closing lines are stamped 15:32:31Z.
CLOCK = datetime(2026, 12, 9, 15, 32, 31, tzinfo=UTC)
#: When DRE-9918's `routing-no-verdict` refusal was first posted.
FIRST_REFUSED = "2026-12-08T21:18:00.000Z"
#: Long before either: the epic's approval and the card's mid-epic verdict.
APPROVED = "2026-12-01T17:00:00.000Z"
CREATED = "2026-12-05T18:00:00.000Z"

CARD = "DRE-9918"
EPIC = "DRE-9179"
REPO_SLUG = "agent-bureau"

#: The activate route's marker: a flag only plan.yml's activate step passes.
MARKER = "--activate-route"
#: The one line the route adds, and the words it must carry.
CARRIED = "the Reconcile sweep carries"

STALLED = (f"ERROR: promotion-stalled {CARD}: refused promotion as "
           f"{routing_verdict.NO_VERDICT_TAG}")
CLOSING = "reconcile: 0 write failure(s), 1 unfixed card defect(s)"


class _Clock(datetime):
    """`reconcile.datetime` with `now()` pinned to the run's clock."""

    @classmethod
    def now(cls, tz=None):
        return CLOCK


def _comment(body: str, at: str, pipeline: bool) -> dict:
    return {"body": body, "createdAt": at,
            "user": {"id": "u-pipeline" if pipeline else "u-person"}}


def _dre_9918() -> dict:
    """The Queued child: a mid-epic verdict, no routing verdict, and the
    `routing-no-verdict` refusal its own sweeps posted the day before."""
    verdict = mid_epic.verdict_comment(
        mid_epic.ADDITION, "the read door needs the one-card read", EPIC)
    refusal = routing_verdict.promotion_refusal(CARD, [verdict], epic=EPIC)
    assert refusal is not None and routing_verdict.NO_VERDICT_TAG in refusal
    comments = [
        _comment(verdict, CREATED, pipeline=False),
        _comment(refusal, FIRST_REFUSED, pipeline=True),
    ]
    return {
        "id": f"uuid-{CARD}",
        "identifier": CARD,
        "title": "agent-bureau: the read door answers a one-card card's read",
        "description": "Add it.\n\n## Acceptance criteria\n\n- [ ] it reads\n",
        "createdAt": CREATED,
        "state": {"name": "Queued"},
        "parent": {"identifier": EPIC, "state": {"name": "In Progress"}},
        "labels": {"nodes": [{"name": f"repo:{REPO_SLUG}"}]},
        # Newest first, as the query returns them.
        "comments": {"nodes": comments[::-1]},
        "inverseRelations": {"nodes": []},
        "_bodies": [c["body"] for c in comments],
        "_dates": comments,
    }


def _in_flight(n: int) -> list[dict]:
    """The four one-offs already building: the run's `WIP base 4`."""
    return [{
        "identifier": f"DRE-99{n}{i}",
        "title": "work",
        "description": "work",
        "state": {"name": "In Progress"},
        "children": {"nodes": []},
        "labels": {"nodes": [{"name": f"repo:{REPO_SLUG}"}]},
        "updatedAt": "2026-12-09T15:00:00Z",
    } for i in range(n)]


@pytest.fixture
def board(monkeypatch):
    """Run 48336075491's board: DRE-9918 alone in Queued, four cards in
    flight, and its epic DRE-9179 released by the second critic long ago."""
    card = _dre_9918()
    monkeypatch.setattr(reconcile, "REPO", f"dreadnought-foundry/{REPO_SLUG}")
    monkeypatch.setattr(reconcile, "REPO_SLUG", REPO_SLUG)
    monkeypatch.setattr(reconcile, "datetime", _Clock)
    for ledger in (reconcile._write_failures, reconcile._read_failures,
                   reconcile._stale_defects, reconcile._card_skips, reconcile._degraded):
        ledger.clear()

    def first_at(identifier, needle):
        if identifier != CARD:
            return None
        return next((c["createdAt"] for c in card["_dates"]
                     if needle in (c["body"] or "")), None)

    def count(identifier, needle, **_kw):
        if identifier != CARD:
            return 0
        return sum(1 for b in card["_bodies"] if needle in (b or ""))

    epic_thread = [
        {"body": plan_critic.cycle_marker(EPIC), "authored_by_pipeline": True},
        {"body": plan_critic.marker(plan_critic.STAGE_POST, 1, plan_critic.PASS),
         "authored_by_pipeline": True},
    ]
    board_card = {k: v for k, v in card.items() if not k.startswith("_")}
    stubs = {
        "active_cards": mock.MagicMock(return_value=_in_flight(4)),
        "backlog_children": mock.MagicMock(return_value=[board_card]),
        "merged_card_scope": mock.MagicMock(return_value=None),
        "epic_records": mock.MagicMock(return_value={}),
        "_door_epic_threads": mock.MagicMock(return_value=None),
        "epic_blockers_unmet": mock.MagicMock(return_value=False),
    }
    for name, stub in stubs.items():
        monkeypatch.setattr(reconcile, name, stub)
    lops = reconcile.linear_ops
    monkeypatch.setattr(lops, "open_pass", mock.MagicMock())
    monkeypatch.setattr(lops, "comment_records", mock.MagicMock(return_value=epic_thread))
    monkeypatch.setattr(lops, "count_comments", mock.MagicMock(side_effect=count))
    monkeypatch.setattr(lops, "first_comment_at", mock.MagicMock(side_effect=first_at))
    monkeypatch.setattr(lops, "cmd_comment", mock.MagicMock())
    monkeypatch.setattr(lops, "cmd_advance", mock.MagicMock())
    monkeypatch.setattr(lops, "cmd_state", mock.MagicMock())
    monkeypatch.setattr(lops, "add_label", mock.MagicMock())
    monkeypatch.setattr(reconcile.mid_epic, "last_green_light",
                        mock.MagicMock(return_value=APPROVED))
    # Every other Linear read is unanswered, so nothing leaves the process.
    offline = mock.MagicMock(side_effect=lops.LinearError("offline in this test"))
    monkeypatch.setattr(lops, "gql", offline)
    monkeypatch.setattr(lops, "gql_paged", offline)
    monkeypatch.setattr(reconcile.time, "sleep", lambda s: None)
    yield card
    for ledger in (reconcile._write_failures, reconcile._read_failures,
                   reconcile._stale_defects, reconcile._card_skips, reconcile._degraded):
        ledger.clear()


def _exit_of(argv: list[str]) -> int:
    """The process's exit status for `reconcile.py <argv>`, through its CLI."""
    try:
        reconcile.run(argv)
    except SystemExit as e:
        if e.code is None or e.code == 0:
            return 0
        if isinstance(e.code, int):
            return e.code
        print(e.code, file=sys.stderr)  # what Python itself does with a message
        return 1
    return 0


ACTIVATE = ["--promote-only", MARKER]


# ── the replay ──────────────────────────────────────────────────────────────


def test_the_activate_route_exits_green_on_the_standing_defect(board, capsys):
    status = _exit_of(ACTIVATE)
    captured = capsys.readouterr()
    log = captured.out + captured.err
    assert status == 0, log
    assert STALLED in log, log
    assert "for 18.2h" in log, log
    assert CLOSING in log, log
    assert "promote-only: gate evaluated (WIP base 4)" in log, log


def test_the_activate_route_says_the_sweep_carries_the_defects(board, capsys):
    _exit_of(ACTIVATE)
    captured = capsys.readouterr()
    said = [line for line in (captured.out + captured.err).splitlines()
            if CARRIED in line]
    assert len(said) == 1, captured
    assert "1 unfixed card defect(s)" in said[0], said


def test_the_closing_line_is_unchanged_on_the_activate_route(board, capsys):
    """Every `ERROR:` line and the closing line read exactly as the red run
    printed them — the route changes the exit, never the words."""
    _exit_of(["--promote-only"])
    red = capsys.readouterr()
    reconcile._stale_defects.clear()
    _exit_of(ACTIVATE)
    green = capsys.readouterr()

    def lines(captured):
        return [line for line in (captured.out + captured.err).splitlines()
                if line.startswith(("ERROR:", "reconcile:"))]

    assert lines(red) == lines(green)
    assert any(line.startswith(CLOSING) for line in lines(green)), green


# ── the same replay, off the route ──────────────────────────────────────────


def test_without_the_marker_the_same_replay_stays_red(board, capsys):
    status = _exit_of(["--promote-only"])
    captured = capsys.readouterr()
    log = captured.out + captured.err
    assert status == 1, log
    assert STALLED in log, log
    assert CLOSING in log, log
    assert CARRIED not in log


def test_the_main_entry_without_the_marker_still_exits_with_the_closing_line(board):
    with pytest.raises(SystemExit) as raised:
        reconcile.main(promote_only=True)
    assert str(raised.value.code).startswith(CLOSING)


def test_a_write_failure_on_the_activate_route_still_exits_red(board, capsys, monkeypatch):
    real = reconcile.promote_ready

    def promote_and_fail(*a, **kw):
        result = real(*a, **kw)
        reconcile._write_failures.append("DRE-9918: simulated Linear write failure")
        return result

    monkeypatch.setattr(reconcile, "promote_ready", promote_and_fail)
    status = _exit_of(ACTIVATE)
    captured = capsys.readouterr()
    log = captured.out + captured.err
    assert status == 1, log
    assert STALLED in log, log
    assert "reconcile: 1 write failure(s), 1 unfixed card defect(s)" in log, log
    assert CARRIED not in log


def test_the_marker_is_the_modules_one_constant():
    assert getattr(reconcile, "ACTIVATE_ROUTE_FLAG", None) == MARKER


# ── who sets the marker ─────────────────────────────────────────────────────


def _steps_calling_promote_only(doc: dict) -> list[tuple[str, dict]]:
    found = []
    for job_name, job in (doc.get("jobs") or {}).items():
        for step in job.get("steps") or []:
            if "reconcile.py --promote-only" in str(step.get("run") or ""):
                found.append((step.get("name") or job_name, step))
    return found


def _promote_only_lines(run: str) -> list[str]:
    """Each shell command that invokes `reconcile.py --promote-only`, with its
    backslash continuations joined, comments dropped."""
    joined = re.sub(r"\\\n\s*", " ", run)
    return [line.strip() for line in joined.splitlines()
            if "reconcile.py --promote-only" in line
            and not line.strip().startswith("#")]


def test_the_activate_steps_promote_only_call_sets_the_marker():
    doc = yaml.safe_load((WORKFLOWS / "plan.yml").read_text())
    steps = dict(_steps_calling_promote_only(doc))
    assert "Activate the approved epic" in steps, list(steps)
    calls = _promote_only_lines(str(steps["Activate the approved epic"]["run"]))
    assert calls, "the activate step no longer calls reconcile.py --promote-only"
    for call in calls:
        assert MARKER in call.split(), call


def test_no_other_workflow_sets_the_marker():
    setters = []
    for path in sorted([*WORKFLOWS.glob("*.yml"), *WORKFLOWS.glob("*.yaml")]):
        for number, line in enumerate(path.read_text().splitlines(), 1):
            if line.strip().startswith("#"):
                continue
            if MARKER in line:
                setters.append((path.name, number))
    assert setters, "nothing sets the activate route's marker"
    assert {name for name, _ in setters} == {"plan.yml"}, setters
    doc = yaml.safe_load((WORKFLOWS / "plan.yml").read_text())
    owners = [name for job in (doc.get("jobs") or {}).values()
              for step in job.get("steps") or []
              if MARKER in str(step.get("run") or "")
              + str(step.get("env") or "")
              for name in [step.get("name")]]
    assert owners == ["Activate the approved epic"], owners
