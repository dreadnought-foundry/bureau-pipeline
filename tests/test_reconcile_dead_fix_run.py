"""The sweep names an Agent Fix run GitHub never started (DRE-9773).

On 2026-12-07 GitHub's Actions incident (11:11 to 11:36 AM PT) left Agent Fix
run 47899844889 in bureau-pipeline `queued` forever: no job, a pull request's
title for its run-name, and both cancel calls refused. The merge gate now
passes over such a run once it is past `DEAD_QUEUED_RUN_MINUTES`
(`stranded_fix.dead_queued_minutes`). This file holds the other half: the
sweep raises ONE console alert per repository while such a run stands, so a
person knows a fix request never ran, and clears it when none is left.

The door is faked the way `tests/test_reconcile_notices.py` fakes it — one row
per key, a second raise of an open key answered `repeat` — and the Actions
reads are scripted, so nothing here reaches GitHub or Linear.

Run: cd bureau-pipeline && python3 -m pytest tests/test_reconcile_dead_fix_run.py -v
"""
from __future__ import annotations

import inspect
import json
import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")
os.environ.setdefault("REPO_SLUG", "bureau-pipeline")
os.environ.setdefault("GH_TOKEN", "x")

import linear_ops  # noqa: E402
import reconcile  # noqa: E402
import stranded_fix  # noqa: E402

REPO = "dreadnought-foundry/bureau-pipeline"
SLUG = "bureau-pipeline"
KEY = f"dead_fix_run:{SLUG}"
DEAD = 47899844889
#: 11:16 AM PT, when GitHub created the run; the sweep runs at 12:18 PM PT.
CREATED = "2026-12-07T19:16:00Z"
NOW = datetime(2026, 12, 7, 20, 18, tzinfo=UTC)
PR_TITLE = "feat(DRE-9684): the planner brief, first half"


def queued(run_id=DEAD, *, created=CREATED, title=PR_TITLE, status="queued"):
    """One run as `gh run list --json databaseId,status,createdAt,displayTitle,url`
    renders it."""
    return {"databaseId": run_id, "status": status, "createdAt": created,
            "displayTitle": title,
            "url": f"https://github.com/{REPO}/actions/runs/{run_id}"}


def ago(minutes: float) -> str:
    return (NOW - timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")


class FakeNotices:
    """The door: one row per key, a raise of an open key is `repeat`."""

    def __init__(self, outcome=None):
        self.calls: list = []
        self.outcomes: list = []
        self.open: set = set()
        self.outcome = outcome

    def raise_notice(self, notice, *, severity, title, body, action_url=None,
                     action_label=None, fallback=None):
        self.calls.append(("raise", notice, {"severity": severity, "title": title,
                                             "body": body, "fallback": fallback}))
        if self.outcome:
            answer = self.outcome
        else:
            answer = "repeat" if notice in self.open else "raised"
            self.open.add(notice)
        self.outcomes.append(answer)
        return answer

    def resolve_notice(self, notice, *, recovery_title=None, recovery_body=None):
        self.calls.append(("resolve", notice, {"recovery_title": recovery_title,
                                               "recovery_body": recovery_body}))
        if notice in self.open:
            self.open.discard(notice)
            return "resolved"
        return "not-open"

    def of(self, action):
        return [(notice, kw) for kind, notice, kw in self.calls if kind == action]


class Actions:
    """The two Actions reads the alert makes: the run listing, and one job
    list per candidate. `listing` None fails the listing; a run id in
    `failing` fails its job read."""

    def __init__(self, listing, jobs=None, failing=()):
        self.listing = listing
        self.jobs = jobs or {}
        self.failing = set(failing)
        self.calls: list = []

    def __call__(self, args):
        args = tuple(args)
        self.calls.append(args)
        if args[:2] == ("run", "list"):
            if self.listing is None:
                return None, "rc=1: HTTP 502: Bad Gateway"
            return json.dumps(self.listing), None
        if args[0] == "api" and args[1].endswith("/jobs"):
            run_id = int(args[1].rsplit("/", 2)[-2])
            if run_id in self.failing:
                return None, "rc=1: HTTP 502: Bad Gateway"
            return json.dumps(self.jobs.get(run_id, [])), None
        raise AssertionError(f"unexpected Actions read: {args}")

    def job_reads(self):
        return [c for c in self.calls if c[0] == "api"]


@pytest.fixture(autouse=True)
def _pin(monkeypatch):
    monkeypatch.setattr(reconcile, "REPO", REPO)
    monkeypatch.setattr(reconcile, "REPO_SLUG", SLUG)
    monkeypatch.setattr(reconcile, "workflow_on_default_branch", lambda wf: True)
    reconcile._write_failures.clear()
    reconcile._read_failures.clear()
    yield
    reconcile._write_failures.clear()
    reconcile._read_failures.clear()


def sweep(actions, notices=None, now=NOW):
    notices = notices or FakeNotices()
    with patch.object(reconcile, "_actions_read", side_effect=actions), \
         patch.object(reconcile.pipeline_notice, "raise_notice",
                      side_effect=notices.raise_notice), \
         patch.object(reconcile.pipeline_notice, "resolve_notice",
                      side_effect=notices.resolve_notice), \
         patch.object(linear_ops, "create_card",
                      side_effect=AssertionError("the sweep files no card itself")):
        reconcile.report_dead_fix_runs(now=now)
    return notices


# --------------------------------------------------------------------------- #
# raised                                                                       #
# --------------------------------------------------------------------------- #


def test_a_dead_run_raises_one_warn_alert_naming_it(capsys):
    notices = sweep(Actions([queued()], jobs={DEAD: []}))
    raised = notices.of("raise")
    assert len(raised) == 1
    notice, kw = raised[0]
    assert notice == KEY
    assert kw["severity"] == "WARN"
    assert kw["title"] == f"Agent Fix run(s) GitHub never started — {SLUG}"
    body = kw["body"]
    assert str(DEAD) in body
    assert f"https://github.com/{REPO}/actions/runs/{DEAD}" in body
    assert "2026-12-07 11:16 PT" in body
    assert "62 min" in body
    assert "merge gate no longer waits" in body
    assert "will not cancel" in body
    assert notices.of("resolve") == []
    out = capsys.readouterr().out
    assert f"Agent Fix run {DEAD}" in out


def test_its_fallback_is_a_triage_no_code_card_handed_unchanged():
    notices = sweep(Actions([queued()], jobs={DEAD: []}))
    fallback = notices.of("raise")[0][1]["fallback"]
    assert fallback.title == f"Agent Fix run(s) GitHub never started — {SLUG}"
    assert fallback.lane == "Triage"
    assert set(fallback.labels) == {f"repo:{SLUG}", linear_ops.NO_CODE_LABEL}
    assert callable(fallback.unchanged)


def test_the_unchanged_question_compares_the_runs_the_open_card_lists():
    notices = sweep(Actions([queued()], jobs={DEAD: []}))
    fallback = notices.of("raise")[0][1]["fallback"]
    door = reconcile.pipeline_notice.DOOR_NOTE
    same = [{"body": f"- Agent Fix run {DEAD} — queued 40 min\n\n{door}no-url)_",
             "authored_by_pipeline": True}]
    other = [{"body": f"- Agent Fix run 5 — queued 40 min\n\n{door}no-url)_",
              "authored_by_pipeline": True}]
    with patch.object(linear_ops, "comment_records", return_value=same):
        assert fallback.unchanged("DRE-1") is True
    with patch.object(linear_ops, "comment_records", return_value=other):
        assert fallback.unchanged("DRE-1") is False


def test_two_dead_runs_are_one_alert_naming_both():
    notices = sweep(Actions([queued(), queued(5, created=ago(45))],
                            jobs={DEAD: [], 5: []}))
    raised = notices.of("raise")
    assert len(raised) == 1
    assert str(DEAD) in raised[0][1]["body"] and "run 5 " in raised[0][1]["body"]


def test_a_second_pass_raises_the_same_key_and_delivers_no_second_alert(capsys):
    notices = FakeNotices()
    actions = Actions([queued()], jobs={DEAD: []})
    sweep(actions, notices)
    sweep(actions, notices, now=NOW + timedelta(minutes=15))
    assert [n for n, _ in notices.of("raise")] == [KEY, KEY]
    assert notices.outcomes == ["raised", "repeat"]
    out = capsys.readouterr().out
    # Every pass names every dead run in the log.
    assert out.count(f"Agent Fix run {DEAD} ") >= 2


def test_a_lost_raise_lands_on_the_fail_loudly_rail():
    sweep(Actions([queued()], jobs={DEAD: []}), FakeNotices(outcome="lost"))
    assert any("dead-fix-run" in f for f in reconcile._write_failures)


# --------------------------------------------------------------------------- #
# what it looks at                                                             #
# --------------------------------------------------------------------------- #


def test_the_listing_asks_for_queued_runs_with_their_age():
    actions = Actions([])
    sweep(actions)
    listing = actions.calls[0]
    assert listing[:2] == ("run", "list")
    assert listing[listing.index("--workflow") + 1] == reconcile.fix_workflow()
    assert listing[listing.index("--status") + 1] == "queued"
    fields = listing[listing.index("--json") + 1].split(",")
    assert {"databaseId", "status", "createdAt", "displayTitle", "url"} <= set(fields)


def test_only_a_run_past_the_bound_has_its_jobs_read():
    actions = Actions([queued(created=ago(10)), queued(6, created=ago(31))],
                      jobs={6: []})
    sweep(actions)
    reads = actions.job_reads()
    assert len(reads) == 1 and "/actions/runs/6/jobs" in reads[0][1]


def test_a_run_its_run_name_attributes_is_never_reported():
    """The gate holds an attributed run whatever its age, so it is not one
    the gate passes over — the alert says only what the gate does."""
    actions = Actions([queued(title="Agent Fix #1624")])
    notices = sweep(actions)
    assert notices.of("raise") == []
    assert actions.job_reads() == []


def test_a_run_older_than_the_look_back_is_not_reported():
    actions = Actions([queued(created=ago(60 * 25))], jobs={DEAD: []})
    notices = sweep(actions)
    assert notices.of("raise") == []
    assert actions.job_reads() == []
    assert reconcile.DEAD_RUN_LOOKBACK_HOURS == 24


# --------------------------------------------------------------------------- #
# cleared, or neither                                                          #
# --------------------------------------------------------------------------- #


def test_a_pass_with_no_dead_run_resolves_with_the_recovery_copy():
    for listing, jobs in (([], {}),
                          ([queued(created=ago(10))], {}),
                          ([queued()], {DEAD: ["call / fix"]}),
                          ([queued(created=ago(60 * 25))], {})):
        notices = sweep(Actions(listing, jobs=jobs))
        assert notices.of("raise") == [], listing
        resolved = notices.of("resolve")
        assert [n for n, _ in resolved] == [KEY], listing
        copy = resolved[0][1]
        assert copy["recovery_title"]
        body = copy["recovery_body"]
        assert "started" in body and "finished" in body
        assert "24-hour look-back" in body and "queued on GitHub" in body


def test_an_open_alert_is_cleared_by_the_pass_that_finds_none():
    notices = FakeNotices()
    sweep(Actions([queued()], jobs={DEAD: []}), notices)
    sweep(Actions([]), notices, now=NOW + timedelta(minutes=15))
    assert [kind for kind, *_ in notices.calls] == ["raise", "resolve"]
    assert notices.open == set()


def test_an_unreadable_listing_neither_raises_nor_resolves(capsys):
    notices = sweep(Actions(None))
    assert notices.calls == []
    assert reconcile._read_failures, "an unreadable listing is recorded"


def test_an_unreadable_job_list_neither_raises_nor_resolves():
    notices = sweep(Actions([queued(), queued(5, created=ago(45))],
                            jobs={5: []}, failing=(DEAD,)))
    assert notices.calls == []


def test_an_absent_fix_stub_is_an_empty_lane(monkeypatch):
    monkeypatch.setattr(reconcile, "workflow_on_default_branch", lambda wf: False)
    notices = sweep(Actions(None))
    assert notices.of("raise") == []
    assert reconcile._read_failures == []


def test_a_repo_outside_the_map_raises_nothing_and_says_so(monkeypatch, capsys):
    monkeypatch.setattr(reconcile, "REPO_SLUG", "bureau-harness")
    notices = sweep(Actions([queued()], jobs={DEAD: []}))
    assert notices.calls == []
    out = capsys.readouterr().out
    assert "config/repo-map.json" in out
    assert str(DEAD) in out


# --------------------------------------------------------------------------- #
# one judgment, and it runs                                                    #
# --------------------------------------------------------------------------- #


def test_the_sweep_judges_with_the_gates_own_function():
    calls = []
    real = stranded_fix.dead_queued_minutes

    def spy(record, now):
        calls.append(record)
        return real(record, now)

    with patch.object(stranded_fix, "dead_queued_minutes", side_effect=spy):
        sweep(Actions([queued()], jobs={DEAD: []}))
    assert calls and calls[0]["id"] == DEAD
    assert calls[0]["jobs_read"] is True and calls[0]["created_at"] == CREATED


def test_the_sweep_is_registered_once_per_pass():
    assert inspect.getsource(reconcile.main).count("report_dead_fix_runs,") == 1
