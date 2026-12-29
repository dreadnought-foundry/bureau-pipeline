"""DRE-14286: one question before a step starts a review or updates a branch —
is a review of this pull request waiting or running?

A pull request has one review slot, and whatever takes it cancels what is in it.
The times are Helm's on the evening of 2026-12-28 (Pacific): a review started by
hand at 4:36:01 PM got its machine at 4:36:19 PM and was cut off at 5:01 PM.

Run: python3 -m pytest tests/test_review_running.py -v
"""
from __future__ import annotations

import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import review_running as rr  # noqa: E402

REPO, WORKFLOW = "dreadnought-foundry/helm", "qa-review.yml"
HEAD, BRANCH = "a370f624171b83ff2a6918cd77eb9eba807c9c3d", "agent/DRE-13443-desk-copy-as-read"
NOW = datetime(2026, 12, 29, 1, 0, 43, tzinfo=UTC)
HAND = 52418189292


def ago(minutes):
    return (NOW - timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")


def a_run(ident=1, *, status="in_progress", event="pull_request", branch=BRANCH, head=HEAD,
          title="feat: a copy of the Desk", minutes=10):
    return {"id": ident, "status": status, "event": event, "head_branch": branch,
            "head_sha": head, "display_title": title, "created_at": ago(minutes),
            "run_started_at": ago(minutes)}


def by_hand(title="QA Review", **kw):
    # GitHub lists a run started by hand under the default branch.
    return a_run(HAND, event="workflow_dispatch", branch="main", head="8" * 40, title=title, **kw)


class GitHub:
    """Answers the look's reads: the runs of the last day, the runs at the head,
    the runs started by hand in the last weeks (`older` holds the ones the last
    day leaves out), and the jobs of a run, whose job has had its machine for
    `minutes`."""

    def __init__(self, *runs, at_head=(), older=(), machine=None, total=None):
        self.runs, self.at_head, self.total = list(runs), list(at_head), total
        self.older = list(older)
        self.machine = {r["id"]: None if r["status"] != "in_progress" else r["created_at"]
                        for r in [*self.runs, *self.at_head, *self.older]}
        self.machine.update({ident: m if m is None else ago(m)
                             for ident, m in (machine or {}).items()})
        self.broken: dict = {}
        self.asked: list = []

    def __call__(self, argv):
        path = argv[-1]
        self.asked.append(path)
        kind = ("jobs" if "/jobs" in path else "head" if "head_sha=" in path
                else "hand" if "event=workflow_dispatch" in path else "day")
        if kind in self.broken:
            return self.broken[kind]
        if kind == "jobs":
            started = self.machine[int(path.split("/runs/")[1].split("/")[0])]
            return json.dumps({"total_count": 1, "jobs": [{
                "name": "call / review", "started_at": started or ago(0),
                "status": "queued" if started is None else "in_progress"}]})
        runs = {"head": self.at_head, "day": self.runs, "hand": [
            *(r for r in self.runs if r.get("event") == "workflow_dispatch"), *self.older]}[kind]
        total = self.total if kind == "day" and self.total is not None else len(runs)
        return json.dumps({"total_count": total, "workflow_runs": runs})


def look(github):
    return rr.look(github, REPO, WORKFLOW, number=168, branch=BRANCH, head=HEAD, now=NOW)


class TestNothingInTheSlot:
    def test_no_run_at_all(self):
        found = look(GitHub())
        assert found.kind == rr.CLEAR and not found.holds

    @pytest.mark.parametrize("run", [
        a_run(status="completed"), by_hand(status="completed"),
        a_run(branch="agent/DRE-1-another", head="b" * 40), by_hand(title="QA Review #206"),
        by_hand(title="QA Review #1689")])
    def test_what_ended_or_is_for_another_change_does_not_hold(self, run):
        assert not look(GitHub(run)).holds

    def test_a_clear_answer_asks_for_no_jobs(self):
        github = GitHub(a_run(status="completed"))
        look(github)
        assert len(github.asked) == 3 and not [p for p in github.asked if "/jobs" in p]


class TestARunningReview:
    @pytest.mark.parametrize("run", [
        a_run(), by_hand(title="QA Review #168"), by_hand(), by_hand(title="QA Review #"),
        by_hand(title="Again, for DRE-1 #206"),  # a number, but not the review's own title
        a_run(head="c" * 40)])  # a push has not taken the slot over yet
    def test_it_holds_and_is_named(self, run):
        found = look(GitHub(run))
        assert found.kind == rr.RUNNING and found.holds and found.run == run["id"]
        assert str(run["id"]) in found.why

    def test_an_untitled_one_is_said_to_be_perhaps_for_another_change(self):
        assert "names no pull request" in look(GitHub(by_hand())).why
        assert "names no pull request" not in look(GitHub(by_hand("QA Review #168"))).why

    def test_an_old_run_restarted_just_now_is_found_at_the_head(self):
        """GitHub keeps the day the run was made, so the last day leaves it out."""
        assert look(GitHub(at_head=[a_run(minutes=3000)], machine={1: 5})).kind == rr.RUNNING

    @pytest.mark.parametrize("title", ["QA Review", "QA Review #168"])
    def test_an_old_run_started_by_hand_and_restarted_just_now_is_found_too(self, title):
        """It is listed under the default branch, so not at the head either."""
        run = {**by_hand(title, minutes=3000), "run_started_at": ago(5)}
        github = GitHub(older=[run], machine={HAND: 5})
        found = look(github)
        assert found.kind == rr.RUNNING and found.holds and found.run == HAND
        assert "running for 5 minutes" in found.why

    def test_an_old_one_that_waits_for_its_machine_again_is_found_too(self):
        run = {**by_hand(status="queued", minutes=3000), "run_started_at": ago(5)}
        assert look(GitHub(older=[run])).kind == rr.WAITING

    def test_an_old_one_for_another_change_does_not_hold(self):
        assert look(GitHub(older=[by_hand("QA Review #206", minutes=3000)])).kind == rr.CLEAR

    def test_one_restarted_while_the_look_is_under_way_is_found(self):
        """The first list still says it ended, and the last one says it runs."""
        ended = by_hand(status="completed", minutes=300)
        again = {**by_hand(minutes=300), "run_started_at": ago(0)}
        github = GitHub(ended, machine={HAND: 0})

        def read(argv):
            if "event=workflow_dispatch" in argv[-1]:
                return json.dumps({"total_count": 1, "workflow_runs": [again]})
            return github(argv)

        found = look(read)
        assert found.kind == rr.RUNNING and found.run == HAND

    def test_the_ones_started_by_hand_are_listed_last_and_as_far_back_as_a_restart_goes(self):
        """Nothing else can be restarted without the head or the last day naming it,
        so the time between this list and the caller's step is the shortest."""
        github = GitHub()
        look(github)
        assert "event=workflow_dispatch" in github.asked[-1]
        assert "created=%3E%3D2026-11-27T01:00:43Z" in github.asked[-1]

    def test_ninety_minutes_count_from_the_machine_not_from_the_request(self):
        run = a_run(minutes=200)
        assert look(GitHub(run, machine={1: 90})).kind == rr.RUNNING
        assert look(GitHub(run, machine={1: 91})).kind == rr.HUNG

    def test_a_hung_one_no_longer_holds_and_is_named(self):
        found = look(GitHub(a_run(7, minutes=120)))
        assert not found.holds and found.run == 7 and "120 minutes" in found.why

    def test_a_hung_one_does_not_hide_a_live_one(self):
        found = look(GitHub(a_run(7, minutes=120), by_hand(minutes=5)))
        assert found.kind == rr.RUNNING and found.run == HAND


class TestAWaitingReview:
    @pytest.mark.parametrize("status", ["queued", "waiting", "pending", "requested"])
    def test_it_holds_however_long_it_waits(self, status):
        for minutes in (1, 600):
            found = look(GitHub(a_run(status=status, minutes=minutes)))
            assert found.kind == rr.WAITING and found.holds

    def test_a_run_whose_job_has_no_machine_yet_is_waiting(self):
        assert look(GitHub(a_run(minutes=100), machine={1: None})).kind == rr.WAITING

    def test_a_running_one_is_named_before_a_waiting_one(self):
        found = look(GitHub(a_run(7, status="queued"), by_hand()))
        assert found.kind == rr.RUNNING

    def test_a_waiting_one_beside_a_hung_one_still_holds(self):
        found = look(GitHub(a_run(7, minutes=120), by_hand(status="queued")))
        assert found.kind == rr.WAITING and found.run == HAND


class TestARunGitHubNeverStarted:
    """Queued, with no job at all. On 2026-12-07 one such run of another workflow
    stayed that way for good and could not be canceled (DRE-9773)."""

    @staticmethod
    def no_job(run):
        github = GitHub(run)
        github.broken["jobs"] = json.dumps({"total_count": 0, "jobs": []})
        return github

    @pytest.mark.parametrize("run", [
        a_run(status="queued", minutes=31), by_hand(status="queued", minutes=31),
        by_hand(title="QA Review #168", status="queued", minutes=31)])
    def test_after_thirty_minutes_it_no_longer_holds_and_is_named(self, run):
        found = look(self.no_job(run))
        assert found.kind == rr.NEVER_STARTED and not found.holds
        assert found.run == run["id"] and "31 minutes" in found.why

    def test_until_then_it_holds_and_its_jobs_are_not_asked_for(self):
        github = self.no_job(a_run(status="queued", minutes=30))
        assert look(github).kind == rr.WAITING
        assert not [path for path in github.asked if "/jobs" in path]

    def test_the_time_counts_from_the_last_start_not_from_the_first(self):
        run = {**a_run(status="queued", minutes=300), "run_started_at": ago(5)}
        assert look(self.no_job(run)).kind == rr.WAITING

    def test_a_job_that_waits_for_a_machine_still_holds(self):
        assert look(GitHub(by_hand(status="queued", minutes=600))).kind == rr.WAITING

    @pytest.mark.parametrize("status", ["waiting", "pending", "requested", "in_progress"])
    def test_only_a_queued_one_is_passed_over(self, status):
        """The others have no job yet for a reason of their own."""
        assert look(self.no_job(a_run(status=status, minutes=600))).kind == rr.WAITING

    @pytest.mark.parametrize("answer", [
        None, "", "{}", '{"jobs": []}', '{"total_count": 1, "jobs": []}'])
    def test_a_job_list_that_was_not_read_whole_still_holds(self, answer):
        github = GitHub(a_run(status="queued", minutes=600))
        github.broken["jobs"] = answer
        found = look(github)
        assert found.kind == rr.UNREAD and found.holds

    def test_it_does_not_hide_a_live_one(self):
        github = GitHub(a_run(7, status="queued", minutes=600), by_hand(minutes=5))

        def read(argv):
            if "/runs/7/jobs" in argv[-1]:
                return json.dumps({"total_count": 0, "jobs": []})
            return github(argv)

        found = look(read)
        assert found.kind == rr.RUNNING and found.run == HAND


@pytest.mark.parametrize("kind, line, said", [
    ("CLEAR", "go", ""), ("HUNG", "go", "passed over: the words"),
    ("NEVER_STARTED", "go", "passed over: the words"), ("WAITING", "wait: the words", "")])
def test_the_shell_gets_one_line_and_the_log_names_what_was_passed_over(
        kind, line, said, monkeypatch, capsys):
    kind = getattr(rr, kind)
    monkeypatch.setattr(rr, "look", lambda *a, **kw: rr.Look(kind, said and "the words" or (
        "the words" if kind == rr.WAITING else "")))
    assert rr.main(["--repo", REPO, "--number", "168", "--branch", BRANCH, "--head", HEAD]) == 0
    got = capsys.readouterr()
    assert got.out == f"{line}\n" and got.err.strip() == said


@pytest.mark.parametrize("repo, file", [
    ("dreadnought-foundry/bureau-pipeline", "pr-review.yml"),
    ("dreadnought-foundry/helm", "qa-review.yml"),
    ("somebody/bureau-pipeline", "qa-review.yml")])
def test_the_shell_gets_the_answer_about_the_projects_own_review_file(
        repo, file, monkeypatch, capsys):
    """The pipeline's own project starts its reviews from another file than the rest."""
    asked = []

    def nothing(argv):
        asked.append(argv[-1])
        return json.dumps({"total_count": 0, "workflow_runs": []})

    monkeypatch.setattr(rr, "_gh", nothing)
    assert rr.main(["--repo", repo, "--number", "168", "--branch", BRANCH, "--head", HEAD]) == 0
    assert capsys.readouterr().out == "go\n"
    assert asked and all(
        path.startswith(f"repos/{repo}/actions/workflows/{file}/runs?") for path in asked)


class TestWhatCannotBeRead:
    @pytest.mark.parametrize("read", ["day", "head", "hand", "jobs"])
    @pytest.mark.parametrize("answer", [None, "", "<html>", "{}", "[]"])
    def test_it_holds_and_says_what(self, read, answer):
        github = GitHub(a_run())
        github.broken[read] = answer
        found = look(github)
        assert found.kind == rr.UNREAD and found.holds
        assert found.why.startswith("could not read ")

    def test_a_list_cut_short_is_not_read_as_no_review(self):
        github = GitHub(a_run(status="completed"), total=2)
        assert look(github).kind == rr.UNREAD

    @pytest.mark.parametrize("gone", ["id", "status", "created_at", "event"])
    def test_a_run_that_names_too_little_is_unread(self, gone):
        run = a_run()
        del run[gone]
        github = GitHub()
        github.runs = [run]
        assert look(github).kind == rr.UNREAD


def test_more_than_one_page_is_read_whole():
    """A busy project makes more than a hundred reviews a day."""
    ended = [a_run(n, status="completed") for n in range(2, 102)]
    github = GitHub()

    def paged(argv):
        if "head_sha=" in argv[-1] or "event=" in argv[-1]:
            return json.dumps({"total_count": 0, "workflow_runs": []})
        if "/jobs" in argv[-1]:
            return json.dumps({"total_count": 1, "jobs": [
                {"name": "r", "status": "in_progress", "started_at": ago(5)}]})
        github.asked.append(argv[-1])
        page = len(github.asked)
        return json.dumps({"total_count": 101,
                           "workflow_runs": ended if page == 1 else [a_run()]})

    assert look(paged).kind == rr.RUNNING
    assert github.asked[1].endswith("&page=2")


def test_the_last_day_is_asked_for_by_time():
    github = GitHub()
    look(github)
    assert "created=%3E%3D2026-12-28T01:00:43Z" in github.asked[0]
    assert github.asked[0].startswith(f"repos/{REPO}/actions/workflows/{WORKFLOW}/runs?")
