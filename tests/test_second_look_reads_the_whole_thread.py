"""DRE-14286: the second look is taken off the whole thread, on every open pull request.

GitHub's listing answers a pull request's first 100 comments (DRE-7510). Evidence
past them would never be seen, and a "taken" note past them would start another
review on every pass. The listing also gave only the newest 30 pull requests.

Run: python3 -m pytest tests/test_second_look_reads_the_whole_thread.py -v
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "tests")]

import reconcile  # noqa: E402
import review_running as rr  # noqa: E402
import test_redispatch_standing_verdict as standing  # noqa: E402

SHA8 = standing.HEAD[:8]
WAITS = standing.comment(
    standing.WORKER_BOT, f"🔧 Evidence: it is green.\n\n{reconcile.REFUTATION_WAITS_KEY}{SHA8}", 30)
TAKEN = standing.comment(
    standing.WORKER_BOT, f"🔧 Taken.\n\n{reconcile.REFUTATION_SPENT_KEY}{SHA8}", 25)


def talk(n: int) -> list[dict]:
    return [standing.comment("a-person", f"remark {i}", 28) for i in range(n)]


class Repo:
    """What GitHub answers: a listing that cuts, and one pull request whole."""

    def __init__(self, threads: dict, *, busy=False, unread=()):
        self.threads, self.busy, self.unread = threads, busy, unread
        self.started, self.notes = [], []

    def gh(self, *args):
        if args[:2] == ("run", "list"):
            return json.dumps([{"status": "in_progress"}] if self.busy else [])
        if args[:2] == ("pr", "list"):
            newest = sorted(self.threads, reverse=True)[:int(args[args.index("--limit") + 1])]
            return json.dumps([{**standing.pr_payload(self.threads[n][:100]), "number": n}
                               for n in newest])
        if args[0] == "api" and "/comments" in args[-1]:
            return json.dumps(standing.STANDING_THREAD)  # the fix budget's own read
        return ""

    def view(self, *args, **_kwargs):
        assert args[:2] == ("pr", "view")
        if int(args[2]) in self.unread:
            raise RuntimeError("gh exited 1: HTTP 502")
        return json.dumps({"comments": self.threads[int(args[2])]})


@pytest.fixture
def sweep(monkeypatch):
    monkeypatch.setenv("GH_DISPATCH_TOKEN", "")
    monkeypatch.setattr(reconcile, "_write_failures", [])
    monkeypatch.setattr(reconcile, "_read_failures", [])
    monkeypatch.setattr(reconcile, "_review_look", lambda _pr: rr.Look(rr.CLEAR))
    monkeypatch.setattr(reconcile, "card_parked_for_human", lambda *_a, **_k: False)

    def run(threads, **how):
        repo = Repo(threads, **how)
        monkeypatch.setattr(reconcile, "gh", repo.gh)
        monkeypatch.setattr(reconcile, "gh_read", repo.view)
        monkeypatch.setattr(reconcile, "gh_dispatch", lambda *a: repo.started.append(a))
        monkeypatch.setattr(reconcile, "_post_pr_note",
                            lambda n, body: repo.notes.append((n, body)) or True)
        reconcile.redispatch_standing_verdicts()
        return repo
    return run


def reviews(repo) -> list[str]:
    return [a[-1] for a in repo.started if reconcile.review_workflow() in a]


def test_evidence_in_comment_101_is_seen(sweep):
    thread = [*standing.STANDING, *talk(100 - len(standing.STANDING)), WAITS]
    assert len(thread) == 101
    assert reviews(sweep({7: thread})) == ["pr_number=7"]


def test_a_look_taken_in_comment_101_is_not_taken_again(sweep):
    thread = [*standing.STANDING, WAITS, *talk(99 - len(standing.STANDING)), TAKEN]
    assert len(thread) == 101
    repo = sweep({7: thread})
    assert repo.started == [] and repo.notes == []


def test_a_fix_run_noted_in_comment_101_is_not_started_again(sweep):
    """The same trap for the route the second look rides on."""
    noted = standing.comment(standing.WORKER_BOT, "🔁 re-dispatched the fix agent", 25)
    repo = sweep({7: [*standing.STANDING, *talk(100 - len(standing.STANDING)), noted]})
    assert repo.started == []


def test_a_thread_that_cannot_be_read_whole_starts_nothing_and_says_so(sweep):
    long = [*standing.STANDING, WAITS, *talk(99 - len(standing.STANDING)), TAKEN]
    repo = sweep({7: long, 8: [*standing.STANDING, WAITS]}, unread={7})
    assert reviews(repo) == ["pr_number=8"], "the others are still looked at"
    assert any("#7" in line for line in reconcile._write_failures)


def test_the_oldest_of_forty_pull_requests_is_looked_at(sweep):
    threads = {n: [] for n in range(2, 41)}
    assert reviews(sweep({1: [*standing.STANDING, WAITS], **threads})) == ["pr_number=1"]


def test_a_fix_run_on_another_pull_request_does_not_hold_the_look(sweep):
    """The look takes the review's slot, not the fix lane."""
    assert reviews(sweep({7: [*standing.STANDING, WAITS]}, busy=True)) == ["pr_number=7"]
    assert sweep({7: list(standing.STANDING)}, busy=True).started == []


def test_a_look_that_failed_twice_tells_a_person_what_to_do(monkeypatch):
    notes = []
    monkeypatch.setattr(reconcile, "_review_look", lambda _pr: rr.Look(rr.CLEAR))
    monkeypatch.setattr(reconcile, "_post_pr_note", lambda _n, body: notes.append(body) or True)
    monkeypatch.setattr(reconcile, "_nudge", lambda *_a: False)
    pr = standing.pr_payload([])
    reconcile._take_waiting_second_look(pr, [WAITS, TAKEN, WAITS | {"body": WAITS["body"] + " "}])
    assert notes[-1].startswith("🛑 ")
    assert "Run workflow" in notes[-1] and f"pull request number {pr['number']}" in notes[-1]
