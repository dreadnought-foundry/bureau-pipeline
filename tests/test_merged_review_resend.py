"""RED-first: a review that dies after its pull request merged is re-run
once, and a second death files a card (DRE-10732).

In a `prelaunch` repo the gate merges a pull request before its review, so the
review usually runs on a pull request that has already merged. Before this
card nothing re-sent that review when it died: `recover_crashed_reviews` in
`scripts/reconcile.py` reads only OPEN pull requests. On 2026-12-14 a Claude
outage killed about 14 DeltaSolv reviews; under the fast lane each would have
been a merged pull request whose findings were lost with nobody told.

`scripts/merged_review_resend.py sweep --repo <owner/name>` is the backstop.
It is driven here through `sweep()` and its CLI with every command it runs —
its own `gh` reads, the Actions reads and the re-run made through
`reconcile`'s seams, and the follow-up filer it starts — answered by ONE fake
`subprocess.run`, so the commands test below sees every command there is.
The card's limit-recovery read (`linear_ops.comment_bodies`) is the one
stubbed function call.

Run: cd bureau-pipeline && python3 -m pytest tests/test_merged_review_resend.py -v
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/deltasolv")
os.environ.setdefault("REPO_SLUG", "deltasolv")
os.environ.setdefault("GH_TOKEN", "x")

import merged_review_resend as mrr  # noqa: E402
import reconcile  # noqa: E402
import review_follow_up  # noqa: E402

REPO = "dreadnought-foundry/deltasolv"
QA_LOGIN = "agent-bureau-qa-bot[bot]"
NOW = datetime(2026, 12, 14, 20, 0, tzinfo=UTC)
WORKFLOW = ROOT / ".github" / "workflows" / "reconcile.yml"

#: The follow-up act's name as the registry declares it — the script reads
#: it off `review_follow_up.ACT`, this test spells it to pin the trailer.
ACT = "review-follow-up"


def _iso(at: datetime) -> str:
    return at.strftime("%Y-%m-%dT%H:%M:%SZ")


def _ago(minutes: float) -> str:
    return _iso(NOW - timedelta(minutes=minutes))


def _head(number: int) -> str:
    return f"{number:040x}"


def _pr(number: int, *, merged_minutes_ago: float = 90, branch: str | None = None,
        state: str = "MERGED") -> dict:
    merged = state == "MERGED"
    return {
        "number": number,
        "isCrossRepository": False, "headRefName": branch if branch is not None else f"agent/DRE-{number}-the-work",
        "headRefOid": _head(number),
        "mergedAt": _ago(merged_minutes_ago) if merged else None,
        "state": state,
    }


def _verdict(token: str, sha: str, *, minutes_ago: float = 5,
             login: str = QA_LOGIN) -> dict:
    return {
        "user": {"login": login},
        "body": (f"🔎 QA Critic — VERDICT: {token} cause:defect @{sha}\n\n"
                 "## For the fixing agent\n1. FINDING: something.\n"),
        "created_at": _ago(minutes_ago),
    }


def _follow_up(*, login: str = QA_LOGIN) -> dict:
    """The follow-up comment the filer posts: a receipt of its act."""
    body = mrr.pipeline_act.receipt(review_follow_up.ACT, (
        f"📋 {mrr.pipeline_act.tag(review_follow_up.ACT)}: DRE-99001 — the critic's "
        "review of #1 never finished after it merged, so reading the merged change "
        "against its card is filed as DRE-99001 in Intake."))
    return {"user": {"login": login}, "body": body, "created_at": _ago(10)}


def _run(run_id: int, *, conclusion: str = "failure", attempt: int = 1,
         completed_minutes_ago: float = 30, status: str = "completed",
         created_minutes_ago: float | None = None) -> dict:
    created = (created_minutes_ago if created_minutes_ago is not None
               else completed_minutes_ago + 5)
    return {
        "databaseId": run_id, "status": status,
        "conclusion": conclusion if status == "completed" else "",
        "createdAt": _ago(created), "updatedAt": _ago(completed_minutes_ago),
        "attempt": attempt,
    }


def _ok(out: str = "") -> SimpleNamespace:
    return SimpleNamespace(returncode=0, stdout=out, stderr="")


class World:
    """GitHub as the backstop reads it, answered for every command it runs."""

    def __init__(self, prs: list[dict], *, comments=None, runs=None, checks=None,
                 open_prs=None, bodies=None, listing_fails: bool = False,
                 rerun_fails: bool = False, filer_rc: int = 0):
        self.prs = prs
        self.comments = comments or {}
        self.runs = runs or {}
        self.checks = checks or {}
        self.open_prs = open_prs or []
        self.bodies = bodies or {}
        self.listing_fails = listing_fails
        self.rerun_fails = rerun_fails
        self.filer_rc = filer_rc
        self.commands: list[list[str]] = []
        self.reruns: list[str] = []
        self.filed: list[list[str]] = []
        self.unexpected: list[list[str]] = []

    def run(self, argv, **_kwargs):
        argv = [str(a) for a in argv]
        self.commands.append(argv)
        if argv[1:2] and argv[1].endswith("review_follow_up.py"):
            self.filed.append(argv[2:])
            pr = argv[argv.index("--pr") + 1]
            return SimpleNamespace(returncode=self.filer_rc,
                                   stdout=f"follow-up: filed DRE-99001 for #{pr}\n",
                                   stderr="")
        if argv[0] != "gh":
            self.unexpected.append(argv)
            return SimpleNamespace(returncode=1, stdout="", stderr="unmodeled")
        if argv[1:3] == ["pr", "list"] and "merged" in argv:
            if self.listing_fails:
                return SimpleNamespace(returncode=1, stdout="", stderr="HTTP 502")
            fields = argv[argv.index("--json") + 1].split(",")
            return _ok(json.dumps([{f: p.get(f) for f in fields} for p in self.prs]))
        if argv[1:3] == ["pr", "list"] and "open" in argv:
            return _ok(json.dumps(self.open_prs))
        if argv[1] == "api" and any("/issues/" in a and "/comments" in a for a in argv):
            path = next(a for a in argv if "/issues/" in a)
            number = int(path.split("/issues/")[1].split("/")[0])
            return _ok(json.dumps([self.comments.get(number, [])]))
        if argv[1] == "api" and any("/check-runs" in a for a in argv):
            path = next(a for a in argv if "/check-runs" in a)
            sha = path.split("/commits/")[1].split("/")[0]
            return _ok(json.dumps([{"check_runs": self.checks.get(sha, [])}]))
        if argv[1:3] == ["run", "list"]:
            sha = argv[argv.index("--commit") + 1]
            if self.runs.get(sha) is None and sha in self.runs:
                return SimpleNamespace(returncode=1, stdout="", stderr="HTTP 403")
            return _ok(json.dumps(self.runs.get(sha, [])))
        if argv[1:3] == ["run", "rerun"]:
            if self.rerun_fails:
                return SimpleNamespace(returncode=1, stdout="", stderr="HTTP 403")
            self.reruns.append(argv[3])
            return _ok()
        self.unexpected.append(argv)
        return SimpleNamespace(returncode=1, stdout="", stderr="unmodeled")

    def comment_bodies(self, card: str) -> list[str]:
        return list(self.bodies.get(card, []))


@pytest.fixture
def world_of(monkeypatch):
    monkeypatch.setattr(reconcile, "REPO", REPO)
    monkeypatch.setattr(reconcile, "REPO_SLUG", "deltasolv")
    monkeypatch.setattr(reconcile, "_pr_listing", None)
    # The sweep records its unreadable reads in reconcile's module-level
    # ledgers. Fresh ones per test, restored after, or a 403 this file fakes
    # is reported by the next file's sweep as its own red exit.
    monkeypatch.setattr(reconcile, "_read_failures", [])
    monkeypatch.setattr(reconcile, "_write_failures", [])
    monkeypatch.setenv("GH_DISPATCH_TOKEN", "dispatch-token")
    monkeypatch.delenv("GH_READ_TOKEN", raising=False)
    monkeypatch.setattr(mrr, "_now", lambda: NOW)

    def build(*args, **kwargs) -> World:
        world = World(*args, **kwargs)
        monkeypatch.setattr(subprocess, "run", world.run)
        monkeypatch.setattr(reconcile.linear_ops, "comment_bodies", world.comment_bodies)
        return world
    return build


def _sweep(capsys) -> tuple[int, list[str]]:
    rc = mrr.sweep(REPO, qa_login=QA_LOGIN)
    out = capsys.readouterr().out.splitlines()
    return rc, [line for line in out if line.startswith("merged-review-resend:")]


def _line(lines: list[str], number: int) -> str:
    found = [line for line in lines if line.startswith(f"merged-review-resend: #{number} ")]
    assert len(found) == 1, f"#{number} printed {found!r} in {lines!r}"
    return found[0]


def _kind(lines: list[str], number: int) -> str:
    return _line(lines, number).split()[2]


# --------------------------------------------------------------------------
# the 2026-12-14 shape: a review that crashed on attempt 1, no bound verdict
# --------------------------------------------------------------------------
CRASHED = 4101
RUN = 77001


def test_a_crash_inside_the_hour_waits(world_of, capsys):
    world = world_of([_pr(CRASHED)], runs={_head(CRASHED): [_run(RUN, completed_minutes_ago=30)]})
    rc, lines = _sweep(capsys)
    assert rc == 0
    assert _kind(lines, CRASHED) == "wait", lines
    assert world.reruns == [] and world.filed == []


def test_a_crash_an_hour_old_is_re_run_once_with_the_failed_jobs(world_of, capsys):
    world = world_of([_pr(CRASHED)], runs={_head(CRASHED): [_run(RUN, completed_minutes_ago=60)]})
    rc, lines = _sweep(capsys)
    assert rc == 0
    assert _kind(lines, CRASHED) == "rerun", lines
    assert world.reruns == [str(RUN)]
    rerun = [c for c in world.commands if c[1:3] == ["run", "rerun"]]
    assert rerun == [["gh", "run", "rerun", str(RUN), "--failed", "--repo", REPO]]
    assert world.filed == []


@pytest.mark.parametrize("conclusion", ["failure", "timed_out", "cancelled"])
def test_every_crash_conclusion_is_re_run(world_of, capsys, conclusion):
    world = world_of([_pr(CRASHED)], runs={
        _head(CRASHED): [_run(RUN, conclusion=conclusion, completed_minutes_ago=61)]})
    _, lines = _sweep(capsys)
    assert _kind(lines, CRASHED) == "rerun"
    assert world.reruns == [str(RUN)]


def test_a_verdict_on_another_merged_pull_request_since_the_crash_re_runs_before_the_hour(
        world_of, capsys):
    other = 4102
    world = world_of(
        [_pr(CRASHED), _pr(other, merged_minutes_ago=20)],
        comments={other: [_verdict("APPROVE", _head(other), minutes_ago=10)]},
        runs={_head(CRASHED): [_run(RUN, completed_minutes_ago=30)]},
    )
    _, lines = _sweep(capsys)
    assert _kind(lines, CRASHED) == "rerun", lines
    assert world.reruns == [str(RUN)]
    assert _kind(lines, other) == "skip"


def test_a_verdict_on_an_open_pull_request_since_the_crash_re_runs_before_the_hour(
        world_of, capsys):
    open_pr = {"number": 4200, "isCrossRepository": False, "headRefName": "agent/DRE-4200-x", "headRefOid": "f" * 40,
               "baseRefName": "main", "mergeStateStatus": "CLEAN", "isDraft": False,
               "comments": [{"author": {"login": "agent-bureau-qa-bot"},
                             "body": f"🔎 QA Critic — VERDICT: APPROVE @{'f' * 40}",
                             "createdAt": _ago(10)}]}
    world = world_of([_pr(CRASHED)], open_prs=[open_pr],
                     runs={_head(CRASHED): [_run(RUN, completed_minutes_ago=30)]})
    _, lines = _sweep(capsys)
    assert _kind(lines, CRASHED) == "rerun", lines
    assert world.reruns == [str(RUN)]


def test_a_verdict_from_before_the_crash_still_waits(world_of, capsys):
    other = 4102
    world = world_of(
        [_pr(CRASHED), _pr(other, merged_minutes_ago=50)],
        comments={other: [_verdict("APPROVE", _head(other), minutes_ago=45)]},
        runs={_head(CRASHED): [_run(RUN, completed_minutes_ago=30)]},
    )
    _, lines = _sweep(capsys)
    assert _kind(lines, CRASHED) == "wait", lines
    assert world.reruns == []


def test_the_run_re_run_is_the_one_reconcile_finds_at_the_head(world_of, capsys):
    """The newest crashed run, by `_crashed_review_run_at_head`'s own reading."""
    older, newer = 77001, 77002
    world = world_of([_pr(CRASHED)], runs={_head(CRASHED): [
        _run(older, completed_minutes_ago=120),
        _run(newer, completed_minutes_ago=70),
    ]})
    _, lines = _sweep(capsys)
    assert world.reruns == [str(newer)]
    assert reconcile._crashed_review_run_at_head(_head(CRASHED)) == str(newer)


def test_a_refused_re_run_is_printed_and_the_rest_are_still_read(world_of, capsys):
    second = 4103
    world = world_of([_pr(CRASHED), _pr(second)], rerun_fails=True, runs={
        _head(CRASHED): [_run(RUN, completed_minutes_ago=61)],
        _head(second): [_run(RUN + 1, completed_minutes_ago=61)],
    })
    rc, lines = _sweep(capsys)
    assert rc == 1
    assert "refused" in _line(lines, CRASHED) or "failed" in _line(lines, CRASHED)
    assert _line(lines, second)
    assert [c for c in world.commands if c[1:3] == ["run", "rerun"]] == [
        ["gh", "run", "rerun", str(RUN), "--failed", "--repo", REPO],
        ["gh", "run", "rerun", str(RUN + 1), "--failed", "--repo", REPO],
    ]
    assert not any(c[1:3] == ["workflow", "run"] for c in world.commands)
    # A refused re-run never comes back as a second attempt, so the `spent`
    # path is never reached: the refusal itself files the unreviewed card
    # (the filer is idempotent, so a repeated refusal files one card).
    assert world.filed == [_unreviewed_call(CRASHED), _unreviewed_call(second)]
    assert "the unreviewed card is filed" in _line(lines, CRASHED)


def test_a_refused_re_run_whose_filer_fails_says_both(world_of, capsys):
    world = world_of([_pr(CRASHED)], rerun_fails=True, filer_rc=1, runs={
        _head(CRASHED): [_run(RUN, completed_minutes_ago=61)]})
    rc, lines = _sweep(capsys)
    assert rc == 1
    assert world.filed == [_unreviewed_call(CRASHED)]
    line = _line(lines, CRASHED)
    assert "refused" in line and "the filer failed" in line, line


def test_an_hour_old_crash_never_reads_the_open_pull_requests(world_of, capsys):
    world = world_of([_pr(CRASHED)], runs={
        _head(CRASHED): [_run(RUN, completed_minutes_ago=61)]})
    _sweep(capsys)
    assert world.reruns == [str(RUN)]
    assert not any(c[1:3] == ["pr", "list"] and "open" in c for c in world.commands)


# --------------------------------------------------------------------------
# spent: the second death, and no review run at all
# --------------------------------------------------------------------------
def _unreviewed_call(number: int) -> list[str]:
    return ["file", "--repo", REPO, "--pr", str(number), "--unreviewed", "--qa-login", QA_LOGIN]


def _findings_call(number: int) -> list[str]:
    return ["file", "--repo", REPO, "--pr", str(number), "--qa-login", QA_LOGIN]


def test_a_second_death_files_the_unreviewed_card_once_and_is_never_re_run(world_of, capsys):
    world = world_of([_pr(CRASHED)], runs={
        _head(CRASHED): [_run(RUN, attempt=2, completed_minutes_ago=200)]})
    rc, lines = _sweep(capsys)
    assert rc == 0
    assert _kind(lines, CRASHED) == "spent", lines
    assert world.filed == [_unreviewed_call(CRASHED)]
    assert world.reruns == []


def test_a_second_death_inside_the_hour_is_still_never_re_run(world_of, capsys):
    world = world_of([_pr(CRASHED)], runs={
        _head(CRASHED): [_run(RUN, attempt=3, completed_minutes_ago=5)]})
    _, lines = _sweep(capsys)
    assert _kind(lines, CRASHED) == "spent"
    assert world.reruns == []
    assert world.filed == [_unreviewed_call(CRASHED)]


def test_the_filer_runs_as_the_review_follow_up_script(world_of, capsys):
    world = world_of([_pr(CRASHED)], runs={
        _head(CRASHED): [_run(RUN, attempt=2, completed_minutes_ago=200)]})
    _sweep(capsys)
    (call,) = [c for c in world.commands if c[1:2] and c[1].endswith("review_follow_up.py")]
    assert call[0] == sys.executable
    assert Path(call[1]).resolve() == (ROOT / "scripts" / "review_follow_up.py").resolve()


def test_no_review_run_an_hour_after_the_merge_files_the_unreviewed_card(world_of, capsys):
    world = world_of([_pr(CRASHED, merged_minutes_ago=61)])
    _, lines = _sweep(capsys)
    assert _kind(lines, CRASHED) == "filed", lines
    assert world.filed == [_unreviewed_call(CRASHED)]
    assert world.reruns == []


def test_no_review_run_inside_the_hour_after_the_merge_waits(world_of, capsys):
    world = world_of([_pr(CRASHED, merged_minutes_ago=30)])
    _, lines = _sweep(capsys)
    assert _kind(lines, CRASHED) == "wait", lines
    assert world.filed == []


def test_a_filer_failure_is_printed_and_the_rest_are_still_read(world_of, capsys):
    second = 4103
    world = world_of([_pr(CRASHED), _pr(second)], filer_rc=1, runs={
        _head(CRASHED): [_run(RUN, attempt=2, completed_minutes_ago=200)],
        _head(second): [_run(RUN + 1, attempt=2, completed_minutes_ago=200)],
    })
    rc, lines = _sweep(capsys)
    assert rc == 1
    assert "failed" in _line(lines, CRASHED)
    assert world.filed == [_unreviewed_call(CRASHED), _unreviewed_call(second)]


# --------------------------------------------------------------------------
# findings: a bound REQUEST_CHANGES with no follow-up comment yet
# --------------------------------------------------------------------------
def test_a_bound_request_for_changes_files_the_findings_once_and_is_not_re_run(
        world_of, capsys):
    world = world_of(
        [_pr(CRASHED)],
        comments={CRASHED: [_verdict("REQUEST_CHANGES", _head(CRASHED))]},
        # a crashed later attempt at the same head must not pull it into a re-run
        runs={_head(CRASHED): [_run(RUN, completed_minutes_ago=90)]},
    )
    rc, lines = _sweep(capsys)
    assert rc == 0
    assert _kind(lines, CRASHED) == "findings", lines
    assert world.filed == [_findings_call(CRASHED)]
    assert world.reruns == []


def test_a_bound_request_for_changes_with_its_follow_up_comment_runs_nothing(
        world_of, capsys):
    world = world_of(
        [_pr(CRASHED)],
        comments={CRASHED: [_verdict("REQUEST_CHANGES", _head(CRASHED)), _follow_up()]},
        runs={_head(CRASHED): [_run(RUN, completed_minutes_ago=90)]},
    )
    _, lines = _sweep(capsys)
    assert _kind(lines, CRASHED) == "skip", lines
    assert world.filed == [] and world.reruns == []


def test_the_follow_up_comment_is_read_by_its_trailer(world_of, capsys):
    """The trailer the filer writes reads back as the act, as the card names it."""
    assert mrr.pipeline_act.read_trailer(_follow_up()["body"])["act"] == ACT


def test_a_follow_up_trailer_in_a_persons_comment_is_not_the_follow_up(world_of, capsys):
    world = world_of(
        [_pr(CRASHED)],
        comments={CRASHED: [_verdict("REQUEST_CHANGES", _head(CRASHED)),
                            _follow_up(login="someone")]},
    )
    _, lines = _sweep(capsys)
    assert _kind(lines, CRASHED) == "findings", lines
    assert world.filed == [_findings_call(CRASHED)]


def test_a_request_for_changes_on_an_older_head_is_not_bound(world_of, capsys):
    world = world_of(
        [_pr(CRASHED)],
        comments={CRASHED: [_verdict("REQUEST_CHANGES", "e" * 40)]},
        runs={_head(CRASHED): [_run(RUN, completed_minutes_ago=61)]},
    )
    _, lines = _sweep(capsys)
    assert _kind(lines, CRASHED) == "rerun", lines
    assert world.filed == []


def test_a_forged_request_for_changes_is_not_a_verdict(world_of, capsys):
    world = world_of(
        [_pr(CRASHED)],
        comments={CRASHED: [_verdict("REQUEST_CHANGES", _head(CRASHED), login="someone")]},
        runs={_head(CRASHED): [_run(RUN, completed_minutes_ago=30)]},
    )
    _, lines = _sweep(capsys)
    assert _kind(lines, CRASHED) == "wait", lines
    assert world.filed == []


# --------------------------------------------------------------------------
# skips — none of them is re-run or filed
# --------------------------------------------------------------------------
SKIPPED = 4300


def _skip_world(world_of, **kwargs):
    runs = kwargs.pop("runs", {_head(SKIPPED): [_run(RUN, completed_minutes_ago=90)]})
    pr = kwargs.pop("pr", _pr(SKIPPED))
    return world_of([pr], runs=runs, **kwargs)


def _assert_skipped(world, lines, why: str = ""):
    assert _kind(lines, SKIPPED) == "skip", lines
    assert why in _line(lines, SKIPPED)
    assert world.reruns == [] and world.filed == []


def test_skip_a_head_with_a_bound_approve(world_of, capsys):
    world = _skip_world(world_of, comments={SKIPPED: [_verdict("APPROVE", _head(SKIPPED))]})
    _, lines = _sweep(capsys)
    _assert_skipped(world, lines, "APPROVE")


def test_a_newer_bound_approve_wins_over_an_older_request_for_changes(world_of, capsys):
    world = _skip_world(world_of, comments={SKIPPED: [
        _verdict("REQUEST_CHANGES", _head(SKIPPED), minutes_ago=30),
        _verdict("APPROVE", _head(SKIPPED), minutes_ago=10),
    ]})
    _, lines = _sweep(capsys)
    _assert_skipped(world, lines, "APPROVE")


def test_skip_a_pull_request_carrying_the_follow_up_comment(world_of, capsys):
    world = _skip_world(world_of, comments={SKIPPED: [_follow_up()]},
                        runs={_head(SKIPPED): [_run(RUN, attempt=2, completed_minutes_ago=90)]})
    _, lines = _sweep(capsys)
    _assert_skipped(world, lines, "follow-up")


@pytest.mark.parametrize("status", ["queued", "in_progress"])
def test_skip_a_review_run_still_queued_or_in_progress(world_of, capsys, status):
    world = _skip_world(world_of, runs={_head(SKIPPED): [
        _run(RUN, completed_minutes_ago=120),
        _run(RUN + 1, status=status, completed_minutes_ago=1, created_minutes_ago=2),
    ]})
    _, lines = _sweep(capsys)
    _assert_skipped(world, lines, status.replace("_", " "))


@pytest.mark.parametrize("status", ["queued", "in_progress"])
def test_skip_a_review_check_still_queued_or_in_progress(world_of, capsys, status):
    world = _skip_world(world_of, checks={_head(SKIPPED): [
        {"name": "QA Critic / review", "status": status, "conclusion": None}]})
    _, lines = _sweep(capsys)
    _assert_skipped(world, lines, status.replace("_", " "))


def test_skip_a_run_limit_recovery_owns(world_of, capsys):
    marker = (f"🪦 limit-death: kind=claude stage=review reset=2026-12-14T23:00:00Z "
              f"run={RUN}")
    world = _skip_world(world_of, bodies={f"DRE-{SKIPPED}": [marker]})
    _, lines = _sweep(capsys)
    _assert_skipped(world, lines, "limit")


def test_a_limit_marker_naming_another_run_does_not_own_this_one(world_of, capsys):
    marker = "🪦 limit-death: kind=claude stage=review reset=2026-12-14T23:00:00Z run=1"
    world = _skip_world(world_of, bodies={f"DRE-{SKIPPED}": [marker]})
    _, lines = _sweep(capsys)
    assert _kind(lines, SKIPPED) == "rerun"
    assert world.reruns == [str(RUN)]


def test_skip_a_pull_request_merged_more_than_72_hours_ago(world_of, capsys):
    world = _skip_world(world_of, pr=_pr(SKIPPED, merged_minutes_ago=72 * 60 + 1))
    _, lines = _sweep(capsys)
    _assert_skipped(world, lines, "72")


@pytest.mark.parametrize("branch", ["main-hotfix", "bot/test-durations", "dependabot/pip/x"])
def test_skip_a_non_card_branch(world_of, capsys, branch):
    world = _skip_world(world_of, pr=_pr(SKIPPED, branch=branch))
    _, lines = _sweep(capsys)
    _assert_skipped(world, lines, "card branch")


def test_skip_an_open_pull_request(world_of, capsys):
    world = _skip_world(world_of, pr=_pr(SKIPPED, state="OPEN"))
    _, lines = _sweep(capsys)
    _assert_skipped(world, lines, "open")


def test_skip_a_head_whose_newest_review_run_succeeded(world_of, capsys):
    world = _skip_world(world_of, runs={_head(SKIPPED): [
        _run(RUN, completed_minutes_ago=120),
        _run(RUN + 1, conclusion="success", completed_minutes_ago=90),
    ]})
    _, lines = _sweep(capsys)
    _assert_skipped(world, lines)


def test_an_unreadable_run_listing_acts_on_nothing_for_that_pull_request(world_of, capsys):
    world = _skip_world(world_of, runs={_head(SKIPPED): None})
    rc, lines = _sweep(capsys)
    assert rc == 1
    _assert_skipped(world, lines, "could not be read")


# --------------------------------------------------------------------------
# the listing
# --------------------------------------------------------------------------
def test_an_unreadable_listing_acts_on_nothing_and_says_so(world_of, capsys):
    world = world_of([_pr(CRASHED)], listing_fails=True,
                     runs={_head(CRASHED): [_run(RUN, completed_minutes_ago=61)]})
    rc, lines = _sweep(capsys)
    assert rc == 1
    assert len(lines) == 1 and "could not be read" in lines[0], lines
    assert world.reruns == [] and world.filed == []


def test_the_listing_reads_merged_pull_requests_of_the_last_72_hours(world_of, capsys):
    world = world_of([])
    _sweep(capsys)
    (listing,) = [c for c in world.commands if c[1:3] == ["pr", "list"] and "merged" in c]
    assert listing[listing.index("--repo") + 1] == REPO
    assert listing[listing.index("--state") + 1] == "merged"
    since = (NOW - timedelta(hours=72)).date().isoformat()
    assert f"merged:>={since}" in listing[listing.index("--search") + 1]


def test_merged_pull_requests_are_not_skipped(world_of, capsys):
    """The fails-if-merged-are-skipped guard: a merged crash IS acted on."""
    world = world_of([_pr(CRASHED, merged_minutes_ago=5)],
                     runs={_head(CRASHED): [_run(RUN, completed_minutes_ago=61)]})
    _, lines = _sweep(capsys)
    assert _kind(lines, CRASHED) == "rerun"
    assert world.reruns == [str(RUN)]


def test_the_cli_runs_the_sweep(world_of, capsys):
    world = world_of([_pr(CRASHED)], runs={_head(CRASHED): [_run(RUN, completed_minutes_ago=61)]})
    rc = mrr.main(["sweep", "--repo", REPO])
    assert rc == 0
    assert world.reruns == [str(RUN)]


# --------------------------------------------------------------------------
# what the script never does
# --------------------------------------------------------------------------
def _forbidden(argv: list[str]) -> bool:
    if argv[:1] != ["gh"]:
        return False
    joined = " ".join(argv)
    return (argv[1:3] in (["workflow", "run"], ["pr", "merge"], ["pr", "comment"],
                          ["pr", "review"], ["issue", "comment"])
            or "/dispatches" in joined or "/merge" in joined
            or (argv[1] == "api" and any(a in ("-X", "--method", "-f", "-F", "--field",
                                                "--raw-field", "--input") for a in argv)))


def test_nothing_dispatches_merges_or_comments(world_of, capsys):
    other = 4102
    prs = [_pr(CRASHED), _pr(4103), _pr(4104, merged_minutes_ago=61), _pr(4105),
           _pr(other, merged_minutes_ago=20), _pr(SKIPPED, state="OPEN")]
    world = world_of(prs, comments={
        4105: [_verdict("REQUEST_CHANGES", _head(4105))],
        other: [_verdict("APPROVE", _head(other), minutes_ago=10)],
    }, runs={
        _head(CRASHED): [_run(RUN, completed_minutes_ago=30)],
        _head(4103): [_run(RUN + 1, attempt=2, completed_minutes_ago=200)],
    })
    _sweep(capsys)
    # every path ran: a re-run, both filer modes
    assert world.reruns and len(world.filed) == 3
    assert world.unexpected == []
    assert [c for c in world.commands if _forbidden(c)] == []
    gh_kinds = {tuple(c[1:3]) for c in world.commands if c[0] == "gh"}
    assert gh_kinds <= {("pr", "list"), ("api", "--paginate"), ("run", "list"),
                        ("run", "rerun")}, gh_kinds


def test_the_forbidden_reader_catches_what_it_names():
    for argv in (["gh", "workflow", "run", "qa-review.yml"], ["gh", "pr", "merge", "1"],
                 ["gh", "pr", "comment", "1", "--body", "x"],
                 ["gh", "api", "repos/o/r/dispatches", "-f", "event_type=x"]):
        assert _forbidden(argv), argv


def test_the_script_spells_no_dispatch_merge_or_comment():
    source = (ROOT / "scripts" / "merged_review_resend.py").read_text(encoding="utf-8")
    for needle in ('"workflow", "run"', '"merge"', '"comment"', "_nudge(",
                   "_retry_crashed_review(", "gh_dispatch(\"workflow\""):
        assert needle not in source, needle


# --------------------------------------------------------------------------
# wiring
# --------------------------------------------------------------------------
def _steps() -> list[dict]:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["sweep"]["steps"]


def _step() -> tuple[int, dict]:
    found = [(i, s) for i, s in enumerate(_steps())
             if "merged_review_resend.py sweep" in str(s.get("run") or "")]
    assert len(found) == 1, "reconcile.yml must run merged_review_resend.py sweep once"
    return found[0]


def test_the_step_runs_directly_after_the_sweep():
    index, _ = _step()
    assert _steps()[index - 1].get("name") == "Sweep"


def test_the_step_never_fails_the_sweep():
    _, step = _step()
    assert step.get("continue-on-error") is True
    # Its share of the job's 10 minutes, so the phases after it still run —
    # and no less than the read door's ask-again wait needs: every job's
    # timeout holds that wait twice over (`test_read_door_ask_again.py`).
    assert step.get("timeout-minutes") == 5


def test_the_step_runs_the_sweep_command_on_this_repo():
    _, step = _step()
    assert '.bureau-pipeline/scripts/merged_review_resend.py sweep --repo "$REPO"' in step["run"]
    assert step["env"]["REPO"] == "${{ github.repository }}"


def test_the_step_holds_the_sweeps_re_run_token_and_linear_key():
    _, step = _step()
    sweep = next(s for s in _steps() if s.get("name") == "Sweep")
    for key in ("GH_TOKEN", "GH_DISPATCH_TOKEN", "LINEAR_API_KEY", "LINEAR_API_KEY_FALLBACK",
                "BUREAU_READ", "BUREAU_READ_URL", "BUREAU_READ_AUDIENCE",
                "BUREAU_PIPELINE_REF", "BUREAU_READ_LINES_FILE"):
        assert step["env"].get(key) == sweep["env"][key], key
