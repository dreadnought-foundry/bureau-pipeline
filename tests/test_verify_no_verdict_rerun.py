"""The sweep re-runs a Verify run that ended with no verdict once the GitHub
allowance it died on has reset (DRE-9529).

On 2026-12-01 the main bot's hourly GitHub allowance ran dry twice. Verify's
scope step could not read the changed files of agent-bureau #4784 and #4789,
failed, and posted no verdict, so the merge gate could not merge either
critic-approved pull request. The medic retried each run twice inside the same
empty hour, and nothing re-ran them until a person did, about two and a half
and three hours later. `review_cap_rerun` re-runs such a run, but only once the
gate's nudge budget is spent, hours after that.

`rerun_no_verdict_verify` is the early re-run: once per head, after the medic
is done, and, when the run died on a rate limit, an hour after its newest
attempt ended. Every timing reads that attempt's jobs, never the run's
`createdAt`, which is attempt 1's.

The replays are built from the values the card records. Chosen, not recorded:
the seconds (every time is on the minute), the job ids, the branch names, each
pull request's `createdAt`, and the exact `gh` stderr after `after 3 tries:`.
No test reads GitHub, and the clock is passed in.

Run: cd bureau-pipeline && python3 -m pytest tests/test_verify_no_verdict_rerun.py -v
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/agent-bureau")
os.environ.setdefault("REPO_SLUG", "agent-bureau")
os.environ.setdefault("GH_TOKEN", "x")

import reconcile  # noqa: E402

REPO = "dreadnought-foundry/agent-bureau"
KEY = "verify-no-verdict-rerun"


def _utc(hh, mm):
    """A time on 2026-12-01, in UTC."""
    return datetime(2026, 12, 1, hh, mm, tzinfo=timezone.utc)


def _pt(hh, mm):
    """A time on 2026-12-01 as PT says it (UTC-8 that day)."""
    return _utc(hh + 8, mm)


# --------------------------------------------------------------------------- #
# the replay fixtures                                                          #
# --------------------------------------------------------------------------- #


class Case(SimpleNamespace):
    """One pull request of 2026-12-01, as the card records it."""


#: agent-bureau #4789 (DRE-9469).
PR_4789 = Case(
    number=4789,
    head="28909b3676c9767b52f03d255390d6744bd46892",
    run=46728798164,
    branch="agent/DRE-9469-proof-local-run-console",  # chosen
    run_created="2026-12-01T19:40:00Z",
    ended="2026-12-01T19:49:00Z",  # attempt 3
    job=7001,  # chosen
)
#: agent-bureau #4784 (DRE-9302).
PR_4784 = Case(
    number=4784,
    head="53067be0d374fce315d122222b8d4e71b57b597d",
    run=46719938428,
    branch="agent/DRE-9302-read-door-children",  # chosen
    run_created="2026-12-01T18:54:00Z",
    ended="2026-12-01T19:03:00Z",  # attempt 3
    job=7002,  # chosen
)

#: The stderr the medic quoted; the exact text after `after 3 tries:` is chosen.
GH_STDERR = "HTTP 403: API rate limit exceeded for installation ID 123249480."


def _rate_limit_annotation(number):
    """The scope step's `::error::` line in verify.yml, after three failed reads."""
    return {"path": ".github", "start_line": 1, "end_line": 1,
            "annotation_level": "failure", "title": "",
            "message": f"could not read PR #{number}'s changed files after 3 "
                       f"tries: {GH_STDERR}"}


def _no_verdict_annotation(number):
    """The next step's `::error::` line: it names no cause."""
    return {"path": ".github", "start_line": 1, "end_line": 1,
            "annotation_level": "failure", "title": "",
            "message": f"Verify could not read pull request #{number}'s changed "
                       "files, so it posted no verdict. Re-run Verify once "
                       "GitHub answers."}


def _failed_test_annotation():
    return {"path": "tests/test_widget.py", "start_line": 12, "end_line": 12,
            "annotation_level": "failure", "title": "",
            "message": "FAILED tests/test_widget.py::test_lines - AssertionError"}


def _qa(body):
    return {"author": {"login": reconcile.QA_BOT_LOGIN}, "body": body,
            "createdAt": "2026-12-01T19:04:00Z"}


def _pr(case, **over):
    pr = {
        "number": case.number,
        "isCrossRepository": False,
        "headRefName": case.branch,
        "headRefOid": case.head,
        "baseRefName": "main",
        "mergeStateStatus": "BLOCKED",
        "isDraft": False,
        "createdAt": "2026-12-01T18:00:00Z",  # chosen
        "comments": [_qa(f"🔎 QA Critic — VERDICT: APPROVE @{case.head}\n\nok")],
    }
    pr.update(over)
    return pr


def _listing(case, status="completed", conclusion="failure", attempt=3):
    """`gh run list --workflow verify.yml --commit <head> --json …`."""
    return [{"databaseId": case.run, "status": status,
             "conclusion": conclusion if status == "completed" else None,
             "attempt": attempt, "createdAt": case.run_created}]


def _jobs(case, ended=None, conclusion="failure"):
    """The newest attempt's jobs: one `call / verify`."""
    return {"total_count": 1, "jobs": [{
        "id": case.job, "name": "call / verify", "status": "completed",
        "conclusion": conclusion, "completed_at": ended or case.ended,
    }]}


class GitHub:
    """Every `gh` call the step makes, answered from the fixture, and every
    write recorded. Each case is keyed by its head, its run and its job."""

    def __init__(self, *cases, prs=None, annotations=None, jobs=None,
                 listings=None):
        self.cases = cases
        self.prs = prs if prs is not None else [_pr(c) for c in cases]
        self.annotations = annotations if annotations is not None else {
            c.job: [_rate_limit_annotation(c.number), _no_verdict_annotation(c.number)]
            for c in cases}
        self.jobs = jobs if jobs is not None else {c.run: _jobs(c) for c in cases}
        self.listings = listings if listings is not None else {
            c.head: _listing(c) for c in cases}
        self.reruns: list[list] = []
        self.notes: list[tuple[int, str]] = []
        self.refuse: set[str] = set()
        self.refuse_notes = False
        self.calls: list[list] = []
        self.log: str | None = "a real crash"
        self.now: dict[int, str] = {}  # the head a pull request has moved to

    def run(self, argv, **_kw):
        assert argv[0] == "gh", argv
        args = list(argv[1:])
        self.calls.append(args)
        ok = SimpleNamespace(returncode=0, stdout="", stderr="")

        def answer(data):
            return SimpleNamespace(returncode=0, stdout=json.dumps(data), stderr="")

        def refused(why="HTTP 403: API rate limit exceeded"):
            return SimpleNamespace(returncode=1, stdout="", stderr=why)

        if args[:2] == ["pr", "list"]:
            return answer(self.prs)
        if args[:2] == ["run", "list"]:
            assert "verify.yml" in args, args
            head = args[args.index("--commit") + 1]
            return answer(self.listings.get(head, []))
        if args[0] == "api" and "/attempts/" in args[1]:
            run = int(args[1].split("/actions/runs/")[1].split("/")[0])
            jobs = self.jobs.get(run)
            return refused() if jobs is None else answer(jobs)
        if args[0] == "api" and "/annotations" in args[1]:
            job = int(args[1].split("/check-runs/")[1].split("/")[0])
            found = self.annotations.get(job)
            return refused() if found is None else answer(found)
        if args[:2] == ["run", "view"]:
            assert "--log-failed" in args, args
            return refused() if self.log is None else SimpleNamespace(
                returncode=0, stdout=self.log, stderr="")
        if args[0] == "api" and "/pulls/" in args[1]:
            number = int(args[1].rsplit("/", 1)[1])
            [head] = [p["headRefOid"] for p in self.prs if p["number"] == number]
            return SimpleNamespace(returncode=0, stdout=self.now.get(number, head), stderr="")
        if args[:2] == ["run", "rerun"]:
            if args[2] in self.refuse:
                return refused("HTTP 403: Resource not accessible by integration")
            self.reruns.append(args)
            return ok
        if args[:2] == ["pr", "comment"]:
            if self.refuse_notes:
                return refused("HTTP 403: API rate limit exceeded")
            number, body = int(args[2]), args[args.index("--body") + 1]
            self.notes.append((number, body))
            for pr in self.prs:
                if pr["number"] == number:
                    pr["comments"].append({
                        "author": {"login": reconcile.WORKER_BOT_LOGIN},
                        "body": body, "createdAt": "2026-12-01T21:00:00Z"})
            return ok
        raise AssertionError(f"unexpected gh call: {argv}")


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setattr(reconcile, "REPO", REPO)
    monkeypatch.setattr(reconcile, "REPO_SLUG", "agent-bureau")
    # The loud Actions path: an unreadable answer is told apart from an empty one.
    monkeypatch.setenv("GH_DISPATCH_TOKEN", "dispatch")
    for ledger in (reconcile._write_failures, reconcile._read_failures,
                   reconcile._degraded):
        ledger.clear()
    reconcile._pr_listing = None
    yield
    for ledger in (reconcile._write_failures, reconcile._read_failures,
                   reconcile._degraded):
        ledger.clear()
    reconcile._pr_listing = None


def _pass(github, now, capsys=None):
    """One pass of the step; returns its printed lines."""
    reconcile._pr_listing = None
    with patch.object(reconcile.subprocess, "run", side_effect=github.run):
        reconcile.rerun_no_verdict_verify(now=now)
    if capsys is None:
        return []
    return [line for line in capsys.readouterr().out.splitlines() if KEY in line]


def _rerun(case):
    return ["run", "rerun", str(case.run), "--failed", "--repo", REPO]


def _line(lines, case):
    found = [line for line in lines if f"PR #{case.number}" in line]
    assert len(found) == 1, lines
    return found[0]


# --------------------------------------------------------------------------- #
# the key                                                                      #
# --------------------------------------------------------------------------- #


def test_the_key_is_spelled_as_a_key_not_a_tag():
    assert reconcile.VERIFY_NO_VERDICT_RERUN_KEY == KEY
    assert not hasattr(reconcile, "VERIFY_NO_VERDICT_RERUN_TAG")


# --------------------------------------------------------------------------- #
# the replays                                                                  #
# --------------------------------------------------------------------------- #


class TestReplay4789:
    def test_at_11_55_it_waits_for_the_allowance_until_12_49(self, capsys):
        github = GitHub(PR_4789)
        lines = _pass(github, _pt(11, 55), capsys)
        assert github.reruns == [] and github.notes == []
        line = _line(lines, PR_4789)
        assert "waiting for the allowance to reset until" in line, line
        assert "12:49 PT" in line, line

    def test_at_12_45_it_still_waits_where_created_at_would_not(self, capsys):
        # 65 minutes after the run was created, 56 after attempt 3 ended.
        github = GitHub(PR_4789)
        lines = _pass(github, _pt(12, 45), capsys)
        assert github.reruns == [] and github.notes == []
        line = _line(lines, PR_4789)
        assert "waiting for the allowance to reset until" in line, line
        assert "12:49 PT" in line, line

    def test_at_12_50_the_run_is_re_run_once_and_receipted(self):
        github = GitHub(PR_4789)
        _pass(github, _pt(12, 50))
        assert github.reruns == [_rerun(PR_4789)]
        assert len(github.notes) == 1
        number, body = github.notes[0]
        assert number == PR_4789.number
        assert f"{KEY} @{PR_4789.head}" in body
        assert str(PR_4789.run) in body
        assert "rate limit" in body
        assert "11:49 PT" in body, body  # when the attempt ended, in PT
        assert reconcile._write_failures == []

    def test_the_receipt_carries_no_act_trailer_and_no_verdict_marker(self):
        github = GitHub(PR_4789)
        _pass(github, _pt(12, 50))
        _, body = github.notes[0]
        for marker in ("VERDICT:", "QA Critic", "QA Verifier", "act:"):
            assert marker not in body, marker

    def test_the_annotations_in_the_other_order_still_wait(self):
        # The cause is read from EVERY annotation, not the first.
        github = GitHub(PR_4789, annotations={PR_4789.job: [
            _no_verdict_annotation(PR_4789.number),
            _rate_limit_annotation(PR_4789.number),
        ]})
        _pass(github, _pt(12, 45))
        assert github.reruns == [] and github.notes == []

    def test_a_second_pass_after_the_comment_does_nothing(self, capsys):
        github = GitHub(PR_4789)
        _pass(github, _pt(12, 50))
        assert len(github.reruns) == 1 and len(github.notes) == 1
        capsys.readouterr()
        lines = _pass(github, _pt(13, 30), capsys)
        assert len(github.reruns) == 1 and len(github.notes) == 1
        assert "already re-run at this head" in _line(lines, PR_4789)

    def test_a_new_commit_re_arms_it(self):
        github = GitHub(PR_4789)
        _pass(github, _pt(12, 50))
        moved = Case(**{**vars(PR_4789), "head": "f" * 40})
        github.prs[0]["headRefOid"] = moved.head
        github.prs[0]["comments"].append(
            _qa(f"🔎 QA Critic — VERDICT: APPROVE @{moved.head}\n\nok"))
        github.listings[moved.head] = _listing(moved)
        _pass(github, _pt(12, 55))
        assert len(github.reruns) == 2


class TestReplay4784:
    def test_at_11_09_it_waits_until_12_03(self, capsys):
        github = GitHub(PR_4784)
        lines = _pass(github, _pt(11, 9), capsys)
        assert github.reruns == [] and github.notes == []
        line = _line(lines, PR_4784)
        assert "waiting for the allowance to reset until" in line, line
        assert "12:03 PT" in line, line

    def test_at_12_04_the_run_is_re_run_once_and_receipted(self):
        github = GitHub(PR_4784)
        _pass(github, _pt(12, 4))
        assert github.reruns == [_rerun(PR_4784)]
        assert len(github.notes) == 1
        assert f"{KEY} @{PR_4784.head}" in github.notes[0][1]


# --------------------------------------------------------------------------- #
# the medic, the run, the verdict                                              #
# --------------------------------------------------------------------------- #


class TestNotBeforeTheMedic:
    def test_attempt_1_ended_two_minutes_ago_names_the_medic(self, capsys):
        github = GitHub(
            PR_4789,
            listings={PR_4789.head: _listing(PR_4789, attempt=1)},
            jobs={PR_4789.run: _jobs(PR_4789, ended="2026-12-01T19:40:00Z")},
            annotations={PR_4789.job: [_no_verdict_annotation(PR_4789.number)]},
        )
        lines = _pass(github, _utc(19, 42), capsys)
        assert github.reruns == [] and github.notes == []
        assert "the medic may still retry" in _line(lines, PR_4789)

    def test_attempt_1_ended_more_than_20_minutes_ago_is_past_the_medic(self):
        github = GitHub(
            PR_4789,
            listings={PR_4789.head: _listing(PR_4789, attempt=1)},
            jobs={PR_4789.run: _jobs(PR_4789, ended="2026-12-01T19:40:00Z")},
            annotations={PR_4789.job: [_no_verdict_annotation(PR_4789.number)]},
        )
        _pass(github, _utc(20, 1))
        assert github.reruns == [_rerun(PR_4789)]


class TestTheLastAttempt:
    def test_an_unreadable_jobs_listing_re_runs_nothing(self, capsys):
        github = GitHub(PR_4789, jobs={})
        lines = _pass(github, _pt(13, 30), capsys)
        assert github.reruns == [] and github.notes == []
        assert "the last attempt could not be read" in _line(lines, PR_4789)

    def test_a_listing_with_no_completed_at_re_runs_nothing(self, capsys):
        jobs = _jobs(PR_4789)
        jobs["jobs"][0]["completed_at"] = None
        github = GitHub(PR_4789, jobs={PR_4789.run: jobs})
        lines = _pass(github, _pt(13, 30), capsys)
        assert github.reruns == [] and github.notes == []
        assert "the last attempt could not be read" in _line(lines, PR_4789)

    def test_the_newest_attempt_is_the_one_read(self):
        github = GitHub(PR_4789)
        _pass(github, _pt(12, 50))
        jobs_reads = [c[1] for c in github.calls if c[0] == "api" and "/attempts/" in c[1]]
        assert jobs_reads == [
            f"repos/{REPO}/actions/runs/{PR_4789.run}/attempts/3/jobs?per_page=100"]

    def test_unreadable_annotations_wait_the_hour_too(self, capsys):
        github = GitHub(PR_4789, annotations={})
        lines = _pass(github, _pt(12, 45), capsys)
        assert github.reruns == [] and github.notes == []
        assert "12:49 PT" in _line(lines, PR_4789)
        _pass(github, _pt(12, 50))
        assert github.reruns == [_rerun(PR_4789)]


class TestTheRun:
    def test_a_run_still_in_progress_is_left_alone(self, capsys):
        github = GitHub(PR_4789, listings={
            PR_4789.head: _listing(PR_4789, status="in_progress", attempt=1)})
        lines = _pass(github, _pt(13, 30), capsys)
        assert github.reruns == [] and github.notes == []
        assert "still running" in _line(lines, PR_4789)

    def test_a_newer_attempt_running_is_left_alone(self, capsys):
        github = GitHub(PR_4789, listings={
            PR_4789.head: _listing(PR_4789, status="in_progress", attempt=4)})
        lines = _pass(github, _pt(13, 30), capsys)
        assert github.reruns == [] and github.notes == []
        assert "still running" in _line(lines, PR_4789)

    def test_a_green_run_is_left_alone(self):
        github = GitHub(PR_4789, listings={
            PR_4789.head: _listing(PR_4789, conclusion="success")})
        _pass(github, _pt(13, 30))
        assert github.reruns == [] and github.notes == []

    @pytest.mark.parametrize("token", ["PASS", "FAIL", "SKIP"])
    def test_a_verifier_verdict_at_the_head_is_left_alone(self, token):
        pr = _pr(PR_4789)
        pr["comments"].append(_qa(f"🧪 QA Verifier — VERDICT: {token} @{PR_4789.head}\n\nok"))
        github = GitHub(PR_4789, prs=[pr])
        _pass(github, _pt(13, 30))
        assert github.reruns == [] and github.notes == []


class TestTheCause:
    @pytest.mark.parametrize("annotations", [
        [_no_verdict_annotation(PR_4789.number)],
        [_failed_test_annotation()],
    ], ids=["no-verdict-only", "failed-test"])
    def test_another_cause_at_attempt_3_is_re_run_with_no_hour_wait(self, annotations):
        github = GitHub(PR_4789, annotations={PR_4789.job: annotations})
        _pass(github, _pt(11, 55))  # six minutes after attempt 3 ended
        assert github.reruns == [_rerun(PR_4789)]
        assert len(github.notes) == 1
        assert "rate limit" not in github.notes[0][1].split("—")[0]

    def test_a_rate_limit_in_a_title_counts(self):
        annotation = {**_no_verdict_annotation(PR_4789.number),
                      "title": "API rate limit exceeded"}
        github = GitHub(PR_4789, annotations={PR_4789.job: [annotation]})
        _pass(github, _pt(12, 45))
        assert github.reruns == []

    def test_only_failed_jobs_annotations_are_read(self):
        jobs = _jobs(PR_4789)
        jobs["jobs"].append({"id": 7999, "name": "call / scope", "status": "completed",
                             "conclusion": "success",
                             "completed_at": "2026-12-01T19:45:00Z"})
        github = GitHub(PR_4789, jobs={PR_4789.run: jobs})
        _pass(github, _pt(12, 50))
        read = [c[1] for c in github.calls if c[0] == "api" and "/annotations" in c[1]]
        assert read == [f"repos/{REPO}/check-runs/{PR_4789.job}/annotations?per_page=100"]


# --------------------------------------------------------------------------- #
# which pull requests                                                          #
# --------------------------------------------------------------------------- #


class TestWhichPullRequests:
    @pytest.mark.parametrize("over", [
        {"isDraft": True},
        {"mergeStateStatus": "DIRTY"},
        {"headRefName": "agent/DRE-9469-proof-record"},
        {"headRefName": "dependabot/pip/requests-2.32.4"},
    ], ids=["draft", "dirty", "proof-record", "dependabot"])
    def test_is_left_alone(self, over):
        github = GitHub(PR_4789, prs=[_pr(PR_4789, **over)])
        _pass(github, _pt(13, 30))
        assert github.reruns == [] and github.notes == []

    def test_an_unreadable_thread_is_left_alone(self):
        pr = _pr(PR_4789)
        pr[reconcile.THREAD_UNREADABLE] = True
        github = GitHub(PR_4789, prs=[pr])
        reconcile._pr_listing = [pr]
        with patch.object(reconcile.subprocess, "run", side_effect=github.run):
            reconcile.rerun_no_verdict_verify(now=_pt(13, 30))
        assert github.reruns == [] and github.notes == []

    def test_no_critic_verdict_is_needed(self):
        github = GitHub(PR_4789, prs=[_pr(PR_4789, comments=[])])
        _pass(github, _pt(12, 50))
        assert github.reruns == [_rerun(PR_4789)]


# --------------------------------------------------------------------------- #
# refusals and pacing                                                          #
# --------------------------------------------------------------------------- #


class TestRefusedAndPaced:
    def test_a_refused_rerun_is_recorded_and_tried_again(self):
        github = GitHub(PR_4789)
        github.refuse = {str(PR_4789.run)}
        _pass(github, _pt(12, 50))
        assert github.notes == []
        assert any(str(PR_4789.run) in f for f in reconcile._write_failures)
        github.refuse = set()
        _pass(github, _pt(13, 5))
        assert github.reruns == [_rerun(PR_4789)]
        assert len(github.notes) == 1

    def test_four_eligible_three_re_run_one_deferred(self, capsys):
        cases = [Case(**{**vars(PR_4789), "number": n, "head": f"{n:040d}",
                         "run": 46728798000 + n, "job": 8000 + n,
                         "branch": f"agent/DRE-{n}-widget"})
                 for n in (4801, 4789, 4795, 4784)]
        github = GitHub(*cases)
        lines = _pass(github, _pt(13, 30), capsys)
        assert [r[2] for r in github.reruns] == [
            str(46728798000 + n) for n in (4784, 4789, 4795)]  # oldest first
        assert len(github.notes) == 3
        deferred = [line for line in lines if "deferred" in line]
        assert len(deferred) == 1 and "1 " in deferred[0], lines

    def test_a_refused_rerun_inside_the_cap_is_counted_as_waiting(self, capsys):
        # A refused re-run spent a slot and re-ran nothing, so two pull
        # requests wait for the next sweep, not one.
        cases = [Case(**{**vars(PR_4789), "number": n, "head": f"{n:040d}",
                         "run": 46728798000 + n, "job": 8000 + n,
                         "branch": f"agent/DRE-{n}-widget"})
                 for n in (4801, 4789, 4795, 4784)]
        github = GitHub(*cases)
        github.refuse = {str(46728798000 + 4789)}
        lines = _pass(github, _pt(13, 30), capsys)
        assert [r[2] for r in github.reruns] == [
            str(46728798000 + n) for n in (4784, 4795)]
        deferred = [line for line in lines if "deferred" in line]
        assert len(deferred) == 1 and ": 2 eligible" in deferred[0], lines

    def test_a_refused_rerun_under_the_cap_is_reported_as_deferred(self, capsys):
        # Two eligible, so the per-sweep cap never bites: the refused one
        # still waits for the next sweep, and the sweep says so.
        cases = [Case(**{**vars(PR_4789), "number": n, "head": f"{n:040d}",
                         "run": 46728798000 + n, "job": 8000 + n,
                         "branch": f"agent/DRE-{n}-widget"})
                 for n in (4789, 4795)]
        github = GitHub(*cases)
        github.refuse = {str(46728798000 + 4789)}
        lines = _pass(github, _pt(13, 30), capsys)
        assert [r[2] for r in github.reruns] == [str(46728798000 + 4795)]
        deferred = [line for line in lines if "deferred" in line]
        assert len(deferred) == 1 and ": 1 eligible" in deferred[0], lines


class TestAReceiptThatDidNotPost:
    """The receipt is the once-per-head count. When GitHub refuses it, the
    run's own attempt number bounds the repeat: a run past the medic's
    attempts was re-run beyond them already, and is not re-run again."""

    def test_the_refused_post_is_recorded(self):
        github = GitHub(PR_4789)
        github.refuse_notes = True
        _pass(github, _pt(12, 50))
        assert github.reruns == [_rerun(PR_4789)]
        assert any(f"#{PR_4789.number}" in f for f in reconcile._write_failures)

    def test_the_next_pass_does_not_re_run_it_again(self, capsys):
        github = GitHub(PR_4789)
        github.refuse_notes = True
        _pass(github, _pt(12, 50))
        assert len(github.reruns) == 1
        # The re-run made attempt 4, and it too ended with no verdict.
        github.listings[PR_4789.head] = _listing(PR_4789, attempt=4)
        github.jobs[PR_4789.run] = _jobs(PR_4789, ended="2026-12-01T21:00:00Z")
        capsys.readouterr()
        lines = _pass(github, _pt(14, 30), capsys)
        assert len(github.reruns) == 1, github.reruns
        assert "attempt 4" in _line(lines, PR_4789)

    def test_a_run_past_the_medic_with_no_receipt_is_left_alone(self, capsys):
        github = GitHub(PR_4789, listings={
            PR_4789.head: _listing(PR_4789, attempt=4)})
        lines = _pass(github, _pt(14, 30), capsys)
        assert github.reruns == [] and github.notes == []
        assert "attempt 4" in _line(lines, PR_4789)


# --------------------------------------------------------------------------- #
# the cap path                                                                 #
# --------------------------------------------------------------------------- #


class TestTheCapPath:
    """`review_cap_rerun` does not re-run a Verify run this step already
    re-ran at the head; the question goes instead."""

    def _sweep(self, *extra):
        from test_review_cap_canceled_rerun import (  # noqa: PLC0415
            _Board,
            _GitHub,
            _pr,
            _questions,
        )
        board, github = _Board(), _GitHub()
        posted = board.sweep(_pr(*extra), github)
        return github, posted, _questions(posted)

    def _receipt(self, head):
        from test_review_cap_canceled_rerun import _worker  # noqa: PLC0415
        return _worker(f"🔁 {KEY} @{head}: re-ran the Verify run once.")

    def test_a_head_carrying_this_steps_receipt_is_not_re_run_again(self, monkeypatch):
        from test_review_cap_canceled_rerun import (  # noqa: PLC0415
            CI_RUN,
            HEAD,
            VERIFY_RUN,
            _reruns,
        )
        monkeypatch.delenv("GH_DISPATCH_TOKEN", raising=False)
        from test_review_cap_canceled_rerun import _finding  # noqa: PLC0415
        github, posted, questions = self._sweep(self._receipt(HEAD))
        assert not any(str(VERIFY_RUN) in " ".join(d) for d in github.dispatched)
        # The canceled CI run beside it is still re-run once, then the
        # question goes, about the Verify run.
        assert github.dispatched == _reruns(CI_RUN)
        assert len(questions) == 1, posted
        # Its Finding names the Verify run and each job re-run beside it, so
        # a person is not asked about "the red check" with neither named.
        finding = _finding(questions[0])
        for name in (f"the Verify run {VERIFY_RUN}",
                     "Console backend shard 3", "Console backend (pytest)"):
            assert name in finding, finding
        assert "Still not green:" in finding, finding

    def test_a_re_run_this_pass_is_read_before_the_thread_carries_it(self, monkeypatch):
        # The cap's own read of the pull request can miss the receipt this
        # pass posted (one GraphQL page of comments): the step's memory of
        # the head is what stops a second re-run.
        from test_review_cap_canceled_rerun import (  # noqa: PLC0415
            BRANCH,
            CI_RUN,
            HEAD,
            NUMBER,
            VERIFY_RUN,
            _Board,
            _GitHub,
            _reruns,
        )
        from test_review_cap_canceled_rerun import _pr as cap_pr  # noqa: PLC0415
        case = Case(**{**vars(PR_4789), "number": NUMBER, "head": HEAD,
                       "run": VERIFY_RUN, "branch": BRANCH})
        step = GitHub(case)
        _pass(step, _pt(12, 50))
        assert step.reruns == [_rerun(case)]
        monkeypatch.delenv("GH_DISPATCH_TOKEN", raising=False)
        cap = _GitHub()
        with patch.multiple(reconcile, gh=cap.gh, gh_dispatch=cap.dispatch):
            answer = reconcile.review_cap_rerun(
                _Board().card(), cap_pr(), reconcile.GATE_NUDGE_KEY)
        assert answer.handled is False
        assert cap.dispatched == _reruns(CI_RUN)
        assert answer.rerun_jobs == (
            "Console backend shard 3", "Console backend (pytest)",
            f"the Verify run {VERIFY_RUN}")

    def test_a_receipt_for_another_head_changes_nothing(self, monkeypatch):
        from test_review_cap_canceled_rerun import (  # noqa: PLC0415
            CI_RUN,
            VERIFY_RUN,
            _reruns,
        )
        monkeypatch.delenv("GH_DISPATCH_TOKEN", raising=False)
        github, posted, questions = self._sweep(self._receipt("b" * 40))
        assert github.dispatched == _reruns(CI_RUN, VERIFY_RUN)
        assert questions == []


# --------------------------------------------------------------------------- #
# the registry                                                                 #
# --------------------------------------------------------------------------- #


def test_the_note_is_declared_unconverted():
    registry = json.loads((ROOT / "config" / "pipeline-acts.json").read_text())
    rows = [r for r in registry["unconverted"]
            if r["file"] == "scripts/reconcile.py"
            and "VERIFY_NO_VERDICT_RERUN_KEY" in r["anchor"]]
    assert len(rows) == 1
    assert rows[0]["kind"] == "undeclared-act"
    assert "console-first" in rows[0]["why"]
    source = (ROOT / "scripts" / "reconcile.py").read_text()
    assert rows[0]["anchor"] in source
    assert not any("verify-no-verdict" in json.dumps(a) for a in registry["acts"])


def test_the_step_runs_in_the_sweep():
    import inspect  # noqa: PLC0415
    assert "rerun_no_verdict_verify," in inspect.getsource(reconcile.main)


# --------------------------------------------------------------------------- #
# a run that lost its sign-in (DRE-13625)                                      #
# --------------------------------------------------------------------------- #


class TestALostSignIn:
    def _github(self, attempt, log="lost"):
        import credential_rotation

        github = GitHub(PR_4789, listings={PR_4789.head: _listing(PR_4789, attempt=attempt)},
                        annotations={PR_4789.job: []})
        github.log = f"call / verify\tstep\t2026-12-01T19:49:00Z {credential_rotation.log_line()}\n" \
            if log == "lost" else log
        return github

    def test_the_sweep_starts_it(self):
        github = self._github(1)
        _pass(github, _pt(12, 50))
        assert github.reruns == [_rerun(PR_4789)] and "sign-in" in github.notes[0][1]

    @pytest.mark.parametrize("now", ["f" * 40, ""])
    def test_the_sweeps_start(self, now):
        github = self._github(1)
        github.now[PR_4789.number] = now
        _pass(github, _pt(12, 50))
        assert github.reruns == [] and github.notes == []

    @pytest.mark.parametrize("attempt", [2, 3])
    @pytest.mark.parametrize("log", ["lost", None])
    def test_it_is_left_alone(self, attempt, log):
        github = self._github(attempt, log)
        _pass(github, _pt(12, 50))
        assert github.reruns == [] and github.notes == []

    def test_a_crash_of_another_kind_is_re_run_as_before(self):
        github = self._github(3, "a real crash")
        _pass(github, _pt(12, 50))
        assert github.reruns == [_rerun(PR_4789)]
