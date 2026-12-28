"""A canceled check on an approved pull request is re-run once, never sent a
fix agent (DRE-3072).

The CEO's decision, 2026-09-05 11:30 PT: a cancelled CI check is UNKNOWN, not
red. The approved-but-red sweep re-runs a cancelled check once; only a check
that then FAILS is red and gets a fix agent.

The case it is replayed against: agent-bureau #3502, head a3fa0c44, on
2026-10-09. `Console backend shard 1` was cancelled at its 15-minute limit,
which made `Console backend (pytest)`, the job that sums the shards, read
`failure`. Both are in CI run 38023358661, attempt 1. The sweep counted both
as red and dispatched a fix agent at a pull request with nothing wrong in it.
Leaving `cancelled` out of the red set alone would not have stopped it — the
summary job's `failure` dispatches by itself — so the rule is per workflow
run: a run holding a `cancelled` check is unknown as a whole.

Two halves:

  1. `canceled_check`, the pure decision — which checks are red, which runs
     are unknown, and what to do about each unknown run.
  2. `reconcile.fix_approved_but_red`, the wiring — replayed end to end with
     `gh` faked, counting the re-runs, the fix dispatches and the receipts.

Run: python3 -m pytest tests/test_canceled_check.py -v
"""

from __future__ import annotations

import ast
import copy
import json
import os
import re
import sys
from pathlib import Path
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/test")
os.environ.setdefault("GH_TOKEN", "test")

import canceled_check  # noqa: E402
import pipeline_act  # noqa: E402
import reconcile  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "canceled-check-a3fa0c44.json"
RUN_ID = 38023358661
SHARD = "Console backend shard 1"
SHARD_JOB = 114129034599
PYTEST = "Console backend (pytest)"


def fixture() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _with(fx: dict, **conclusions) -> list:
    """The fixture's check runs with the named checks' conclusions replaced."""
    runs = copy.deepcopy(fx["check_runs"])
    for run in runs:
        if run["name"] in conclusions:
            run["conclusion"] = conclusions[run["name"]]
    return runs


def _attempt(fx: dict, attempt: int, **extra) -> dict:
    return {**fx["run"], "run_attempt": attempt, **extra}


# --------------------------------------------------------------------------
# 1. The pure decision
# --------------------------------------------------------------------------


def test_the_replay_splits_into_one_unknown_run_and_nothing_red():
    fx = fixture()
    split = canceled_check.split(fx["check_runs"])
    assert split.red == ()
    assert list(split.unknown) == [RUN_ID]
    assert sorted(c["name"] for c in split.unknown[RUN_ID]) == [PYTEST, SHARD]


def test_a_failure_in_a_run_with_no_cancelled_check_is_red_as_today():
    fx = fixture()
    split = canceled_check.split(_with(fx, **{SHARD: "success"}))
    assert [c["name"] for c in split.red] == [PYTEST]
    assert split.unknown == {}


def test_timed_out_is_red_and_does_not_make_its_run_unknown():
    fx = fixture()
    split = canceled_check.split(_with(fx, **{SHARD: "timed_out"}))
    assert sorted(c["name"] for c in split.red) == [PYTEST, SHARD]
    assert split.unknown == {}


def test_a_cancelled_check_unknowns_only_its_own_run():
    """A failure in ANOTHER workflow run stays red: rule 5 is per run."""
    fx = fixture()
    runs = _with(fx, **{"TDD commit discipline": "failure"})
    split = canceled_check.split(runs)
    assert [c["name"] for c in split.red] == ["TDD commit discipline"]
    assert list(split.unknown) == [RUN_ID]


def test_a_review_check_is_left_out_as_today():
    fx = fixture()
    runs = _with(fx, **{"qa-review / review": "cancelled", SHARD: "success",
                        PYTEST: "success"})
    split = canceled_check.split(runs)
    assert split.red == () and split.unknown == {}


def test_the_run_is_read_off_the_details_url():
    assert canceled_check.run_of({
        "details_url": "https://github.com/o/r/actions/runs/38023358661/job/114129034599"
    }) == RUN_ID
    assert canceled_check.run_of({"details_url": "https://example.com/x"}) is None
    assert canceled_check.run_of({}) is None


def test_a_failure_with_no_run_to_read_is_red_as_today():
    """A check run with no Actions run behind it (another app's check)
    counted as red before this card, and still does."""
    split = canceled_check.split([
        {"name": "external", "status": "completed", "conclusion": "failure"}])
    assert [c["name"] for c in split.red] == ["external"]


def test_a_cancelled_check_with_no_run_is_never_red():
    split = canceled_check.split([
        {"name": "external", "status": "completed", "conclusion": "cancelled"}])
    assert split.red == ()
    assert list(split.unknown) == [None]


@pytest.mark.parametrize("message, limit", [
    ("The job has exceeded the maximum execution time of 15m0s", "15-minute"),
    ("The job has exceeded the maximum execution time of 1h30m0s", "90-minute"),
    ("The job running on runner GitHub Actions 2 has exceeded the maximum "
     "execution time of 360 minutes.", "360-minute"),
    ("The operation was canceled.", None),
    ("Process completed with exit code 1.", None),
])
def test_the_limit_is_read_off_the_annotation(message, limit):
    assert canceled_check.limit([{"message": message}]) == limit


def test_no_annotations_name_no_limit():
    assert canceled_check.limit([]) is None
    assert canceled_check.limit(None) is None


def test_attempt_one_with_no_receipt_is_re_run():
    fx = fixture()
    step = canceled_check.decide(RUN_ID, _attempt(fx, 1), fx["head_sha"], [])
    assert step.action == "rerun"


def test_attempt_one_with_a_receipt_for_this_head_and_run_waits():
    fx = fixture()
    said = [canceled_check.rerun_receipt(3502, fx["head_sha"], RUN_ID, [SHARD], "15-minute")]
    step = canceled_check.decide(RUN_ID, _attempt(fx, 1), fx["head_sha"], said)
    assert step.action == "wait"


def test_a_receipt_for_another_head_or_run_does_not_count():
    fx = fixture()
    other_head = [canceled_check.rerun_receipt(3502, "b" * 40, RUN_ID, [SHARD], None)]
    other_run = [canceled_check.rerun_receipt(3502, fx["head_sha"], 380233586610, [SHARD], None)]
    for said in (other_head, other_run):
        step = canceled_check.decide(RUN_ID, _attempt(fx, 1), fx["head_sha"], said)
        assert step.action == "rerun", said


def test_a_later_attempt_is_told_once_and_never_re_run():
    fx = fixture()
    step = canceled_check.decide(RUN_ID, _attempt(fx, 2), fx["head_sha"], [])
    assert step.action == "tell"
    said = [canceled_check.again_receipt(3502, fx["head_sha"], _attempt(fx, 2), [SHARD])]
    step = canceled_check.decide(RUN_ID, _attempt(fx, 2), fx["head_sha"], said)
    assert step.action == "done"


def test_a_run_still_going_is_waited_on():
    """GitHub refuses to re-run a run that has not finished."""
    fx = fixture()
    step = canceled_check.decide(
        RUN_ID, _attempt(fx, 1, status="in_progress"), fx["head_sha"], [])
    assert step.action == "wait"


def test_an_unread_run_is_left_alone():
    fx = fixture()
    assert canceled_check.decide(RUN_ID, None, fx["head_sha"], []).action == "unread"
    assert canceled_check.decide(None, None, fx["head_sha"], []).action == "unread"


def test_the_re_run_receipt_names_the_limit_from_the_annotation():
    fx = fixture()
    body = canceled_check.rerun_receipt(3502, fx["head_sha"], RUN_ID, [SHARD], "15-minute")
    assert "canceled at its 15-minute limit, re-running" in body
    assert fx["head_sha"] in body and str(RUN_ID) in body and SHARD in body


def test_the_re_run_receipt_without_a_limit():
    fx = fixture()
    body = canceled_check.rerun_receipt(3502, fx["head_sha"], RUN_ID, [SHARD], None)
    assert "canceled, re-running" in body
    assert "limit" not in body.split("\n")[0]


def test_the_told_once_receipt_names_the_job():
    fx = fixture()
    body = canceled_check.again_receipt(3502, fx["head_sha"], _attempt(fx, 2), [SHARD])
    assert SHARD in body and fx["head_sha"] in body and str(RUN_ID) in body


def test_the_decision_makes_no_network_call():
    """Pure: the module imports nothing that can reach a network or a process."""
    tree = ast.parse((ROOT / "scripts" / "canceled_check.py").read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported.add((node.module or "").split(".")[0])
    assert not imported & {"subprocess", "urllib", "http", "socket", "requests",
                           "reconcile", "gh_read_retry", "linear_ops"}, imported


def test_both_receipts_are_registry_rows():
    names = pipeline_act.acts()
    assert canceled_check.RERUN_ACT in names and canceled_check.AGAIN_ACT in names
    assert pipeline_act.tag(canceled_check.RERUN_ACT) == canceled_check.RERUN_TAG
    assert pipeline_act.tag(canceled_check.AGAIN_ACT) == canceled_check.AGAIN_TAG
    assert pipeline_act.kind(canceled_check.RERUN_ACT) == "recovery"
    assert pipeline_act.kind(canceled_check.AGAIN_ACT) == "hold"
    assert pipeline_act.problems() == []


# --------------------------------------------------------------------------
# 2. The sweep, replayed
# --------------------------------------------------------------------------

WORKER = "agent-bureau-bot"


#: The workflow file a re-run's gate reads (DRE-8817) when a test names none:
#: a literal label, which reads no column, so the run re-runs as before.
NO_COLUMN_WORKFLOW = "name: CI\non: [pull_request]\njobs:\n  x:\n    runs-on: ubuntu-latest\n"


class FakeGh:
    """`gh` as `fix_approved_but_red` calls it, answering off the fixture."""

    def __init__(self, check_runs, run, annotations, prs, workflow_text=NO_COLUMN_WORKFLOW):
        self.check_runs = check_runs
        # The run's own workflow file: GitHub's run record always names it.
        self.run = None if run is None else {"path": ".github/workflows/ci.yml", **run}
        self.annotations = annotations
        self.prs = prs
        self.workflow_text = workflow_text
        self.calls: list = []

    def __call__(self, *args):
        self.calls.append(args)
        if args[:2] == ("pr", "list"):
            return json.dumps(self.prs)
        joined = " ".join(args)
        if "/contents/" in joined:
            return self.workflow_text or ""
        if "/annotations" in joined:
            for job, notes in self.annotations.items():
                if f"check-runs/{job}/annotations" in joined:
                    return json.dumps(notes)
            return "[]"
        if "/check-runs" in joined:
            return json.dumps([{"total_count": len(self.check_runs),
                                "check_runs": self.check_runs}])
        if f"actions/runs/{RUN_ID}" in joined:
            return json.dumps(self.run) if self.run is not None else ""
        if "/git/commits/" in joined:
            return json.dumps({"committer": {"date": "2026-01-01T00:00:00Z"}})
        return ""


def approved_pr(fx: dict, notes=()) -> dict:
    sha = fx["head_sha"]
    comments = [{"author": {"login": "agent-bureau-qa-bot"},
                 "body": f"QA Critic\nVERDICT: APPROVE @{sha}"}]
    comments += [{"author": {"login": WORKER}, "body": body} for body in notes]
    return {"number": fx["pr"], "headRefName": "agent/DRE-6556-open-set",
            "headRefOid": sha, "mergeStateStatus": "BLOCKED", "comments": comments}


class Sweep:
    """One pass of `fix_approved_but_red`, recording what it did."""

    def __init__(self, check_runs, run, annotations=None, notes=(), refuse=False):
        fx = fixture()
        self.fake = FakeGh(check_runs, run,
                           fx["annotations"] if annotations is None else annotations,
                           [approved_pr(fx, notes)])
        self.refuse = refuse
        self.reruns: list = []
        self.fixes: list = []
        self.posted: list = []

    def _dispatch(self, *args):
        if args[:2] == ("run", "rerun"):
            if self.refuse:
                raise reconcile.ReconcileWriteError(
                    f"gh {' '.join(args)} failed rc=1: HTTP 403")
            self.reruns.append(args)
        else:
            self.fixes.append(args)

    def run(self) -> Sweep:
        with mock.patch.dict(os.environ, {"GH_DISPATCH_TOKEN": ""}), \
                mock.patch.object(reconcile, "gh", side_effect=self.fake), \
                mock.patch.object(reconcile, "gh_dispatch", side_effect=self._dispatch), \
                mock.patch.object(reconcile, "_post_pr_note",
                                  side_effect=lambda n, b: self.posted.append((n, b)) or True), \
                mock.patch.object(reconcile, "_actions_runs_busy", return_value=False), \
                mock.patch.object(reconcile, "fix_dispatch_blocked", return_value=False), \
                mock.patch.object(reconcile, "fix_agent_absent_hold", return_value=False), \
                mock.patch.object(reconcile, "_write_failures", []) as failures:
            reconcile.fix_approved_but_red()
            self.write_failures = list(failures)
        return self


@pytest.fixture(autouse=True)
def _no_dispatch_token(monkeypatch):
    monkeypatch.delenv("GH_DISPATCH_TOKEN", raising=False)


def test_replay_a3fa0c44_re_runs_that_run_once_and_dispatches_no_fix():
    fx = fixture()
    sweep = Sweep(fx["check_runs"], _attempt(fx, 1)).run()
    assert sweep.fixes == []
    assert sweep.reruns == [("run", "rerun", str(RUN_ID), "--failed",
                             "--repo", reconcile.REPO)]
    assert len(sweep.posted) == 1
    number, body = sweep.posted[0]
    assert number == fx["pr"]
    assert "canceled at its 15-minute limit, re-running" in body
    assert fx["head_sha"] in body and str(RUN_ID) in body
    trailer = pipeline_act.read_trailer(body)
    assert trailer and trailer["act"] == canceled_check.RERUN_ACT
    assert sweep.write_failures == []


def test_a_second_pass_on_attempt_one_starts_nothing_and_posts_nothing():
    fx = fixture()
    first = Sweep(fx["check_runs"], _attempt(fx, 1)).run()
    receipt = first.posted[0][1]
    second = Sweep(fx["check_runs"], _attempt(fx, 1), notes=[receipt]).run()
    assert second.reruns == [] and second.posted == [] and second.fixes == []


def test_attempt_two_cancelled_again_is_told_once_and_not_re_run():
    fx = fixture()
    sweep = Sweep(fx["check_runs"], _attempt(fx, 2)).run()
    assert sweep.reruns == [] and sweep.fixes == []
    assert len(sweep.posted) == 1
    body = sweep.posted[0][1]
    assert SHARD in body and fx["head_sha"] in body
    trailer = pipeline_act.read_trailer(body)
    assert trailer and trailer["act"] == canceled_check.AGAIN_ACT
    again = Sweep(fx["check_runs"], _attempt(fx, 2), notes=[body]).run()
    assert again.reruns == [] and again.fixes == [] and again.posted == []


def test_attempt_two_with_the_shard_green_and_the_summary_red_dispatches_the_fix():
    fx = fixture()
    sweep = Sweep(_with(fx, **{SHARD: "success"}), _attempt(fx, 2)).run()
    assert sweep.reruns == [] and sweep.posted == []
    assert len(sweep.fixes) == 1
    assert sweep.fixes[0][:2] == ("workflow", "run")
    assert f"pr_number={fx['pr']}" in sweep.fixes[0]


def test_portico_415_one_cancelled_check_is_re_run_and_not_dispatched():
    """portico #415's shape: the only red on the head is one cancelled check."""
    fx = fixture()
    runs = [{"id": 99, "name": "infra — typecheck & test", "status": "completed",
             "conclusion": "cancelled",
             "details_url": f"https://github.com/o/portico/actions/runs/{RUN_ID}/job/99"},
            {"id": 98, "name": "web", "status": "completed", "conclusion": "success",
             "details_url": f"https://github.com/o/portico/actions/runs/{RUN_ID}/job/98"}]
    notes = {"99": [{"message": "The job has exceeded the maximum execution time of 10m0s"}]}
    sweep = Sweep(runs, _attempt(fx, 1), annotations=notes).run()
    assert sweep.fixes == []
    assert len(sweep.reruns) == 1 and len(sweep.posted) == 1
    assert "canceled at its 10-minute limit, re-running" in sweep.posted[0][1]


def test_a_failure_in_a_run_with_no_cancelled_check_dispatches_as_today():
    fx = fixture()
    for conclusion in ("failure", "timed_out"):
        runs = _with(fx, **{SHARD: "success", PYTEST: conclusion})
        sweep = Sweep(runs, _attempt(fx, 1)).run()
        assert sweep.reruns == [] and sweep.posted == [], conclusion
        assert len(sweep.fixes) == 1, conclusion


def test_with_no_limit_in_the_annotation_the_receipt_reads_canceled_re_running():
    fx = fixture()
    sweep = Sweep(fx["check_runs"], _attempt(fx, 1), annotations={}).run()
    assert len(sweep.posted) == 1
    assert "canceled, re-running" in sweep.posted[0][1]
    assert "limit" not in sweep.posted[0][1].split("\n")[0]


def test_a_refused_re_run_is_a_write_failure_and_never_a_fix_dispatch():
    fx = fixture()
    sweep = Sweep(fx["check_runs"], _attempt(fx, 1), refuse=True).run()
    assert sweep.fixes == [] and sweep.posted == []
    assert len(sweep.write_failures) == 1
    assert str(RUN_ID) in sweep.write_failures[0]


def test_an_unreadable_run_dispatches_nothing():
    fx = fixture()
    sweep = Sweep(fx["check_runs"], None).run()
    assert sweep.fixes == [] and sweep.reruns == [] and sweep.posted == []


def test_an_unknown_run_does_not_hide_a_red_run_beside_it():
    """Rule 5 still holds for the other run on the same head."""
    fx = fixture()
    runs = _with(fx, **{"TDD commit discipline": "failure"})
    sweep = Sweep(runs, _attempt(fx, 1)).run()
    assert len(sweep.reruns) == 1
    assert len(sweep.fixes) == 1


# --------------------------------------------------------------------------
# 3. Fail-fast collateral (DRE-6780)
# --------------------------------------------------------------------------
#
# agent-bureau #3563, head 1d7a19445, CI run 38092938543 on attempt 2,
# 2026-10-10: `Console web (vitest) (1)` failed at 16:17:01 PT and the matrix
# canceled its sibling `Console web (vitest) (2)` 22 seconds later. Nothing was
# at a time limit. The sweep read the run as "canceled twice" and told a person,
# and two ordinary test failures sat red for 85 minutes with no fix agent. A
# canceled check that finished AFTER a failure in its own run, and whose
# annotations name no time limit, is collateral: dropped from the split, and
# the run is red on its failures.

FIXTURE_1D7A = ROOT / "tests" / "fixtures" / "canceled-check-1d7a1944.json"
RUN_1D7A = 38092938543
VITEST_1 = "Console web (vitest) (1)"
VITEST_2 = "Console web (vitest) (2)"
VITEST_2_JOB = 115210000103
SHARD_3 = "Console backend shard 3"
FAILED_1D7A = sorted([VITEST_1, SHARD_3, PYTEST])


def fixture_1d7a() -> dict:
    return json.loads(FIXTURE_1D7A.read_text(encoding="utf-8"))


def _at(runs: list, name: str, completed_at) -> list:
    """`runs` with the named check's `completed_at` replaced (None drops it)."""
    runs = copy.deepcopy(runs)
    for run in runs:
        if run["name"] == name:
            if completed_at is None:
                run.pop("completed_at", None)
            else:
                run["completed_at"] = completed_at
    return runs


def test_the_1d7a_fixture_is_the_cards_table():
    fx = fixture_1d7a()
    assert fx["run"]["id"] == RUN_1D7A and fx["run"]["run_attempt"] == 2
    assert fx["head_sha"] == "1d7a19445" + "0" * 31
    by_name = {c["name"]: c for c in fx["check_runs"]}
    assert [(n, by_name[n]["conclusion"], by_name[n]["completed_at"]) for n in (
        VITEST_1, VITEST_2, SHARD_3, PYTEST)] == [
        (VITEST_1, "failure", "2026-10-10T23:17:01Z"),
        (VITEST_2, "cancelled", "2026-10-10T23:17:23Z"),
        (SHARD_3, "failure", "2026-10-10T23:24:55Z"),
        (PYTEST, "failure", "2026-10-10T23:25:00Z"),
    ]
    assert canceled_check.limit(fx["annotations"][str(VITEST_2_JOB)]) is None


def test_the_collateral_candidate_is_the_canceled_sibling_of_an_earlier_failure():
    fx = fixture_1d7a()
    assert [c["name"] for c in canceled_check.collateral_candidates(
        fx["check_runs"])] == [VITEST_2]


def test_the_october_9_shard_is_no_candidate_its_summary_failed_after_it():
    """agent-bureau #3502: the shard was canceled FIRST, so nothing is read."""
    assert canceled_check.collateral_candidates(fixture()["check_runs"]) == ()


def test_a_collateral_cancellation_is_neither_red_nor_unknown():
    fx = fixture_1d7a()
    split = canceled_check.split(fx["check_runs"], {VITEST_2_JOB: None})
    assert split.unknown == {}
    assert sorted(c["name"] for c in split.red) == FAILED_1D7A
    assert VITEST_2 not in [c["name"] for c in split.red]


def test_with_no_limits_handed_in_the_run_is_unknown_as_today():
    """Fail closed: annotations that could not be read keep it UNKNOWN."""
    fx = fixture_1d7a()
    for limits in (None, {}):
        split = canceled_check.split(fx["check_runs"], limits)
        assert split.red == ()
        assert list(split.unknown) == [RUN_1D7A]
        assert sorted(c["name"] for c in split.unknown[RUN_1D7A]) == sorted(
            FAILED_1D7A + [VITEST_2])


def test_an_annotation_naming_a_time_limit_keeps_it_unknown():
    """A job stopped by its own limit after a sibling failed stays UNKNOWN."""
    fx = fixture_1d7a()
    split = canceled_check.split(fx["check_runs"], {VITEST_2_JOB: "15-minute"})
    assert split.red == () and list(split.unknown) == [RUN_1D7A]


@pytest.mark.parametrize("why, runs", [
    ("no failed check in its run finished before it",
     lambda fx: _at(fx["check_runs"], VITEST_1, "2026-10-10T23:17:30Z")),
    ("the failed check finished at the same instant",
     lambda fx: _at(fx["check_runs"], VITEST_1, "2026-10-10T23:17:23Z")),
    ("the same instant, written with an offset",
     lambda fx: _at(fx["check_runs"], VITEST_1, "2026-10-10T16:17:23-07:00")),
    ("the canceled check has no completed_at",
     lambda fx: _at(fx["check_runs"], VITEST_2, None)),
    ("the canceled check's completed_at is unreadable",
     lambda fx: _at(fx["check_runs"], VITEST_2, "not a time")),
    ("the earlier failure has no completed_at",
     lambda fx: _at(fx["check_runs"], VITEST_1, None)),
])
def test_the_canceled_check_stays_unknown_when(why, runs):
    fx = fixture_1d7a()
    runs = runs(fx)
    # Only the earliest failure is moved; the others finished after the shard.
    assert canceled_check.collateral_candidates(runs) == (), why
    split = canceled_check.split(runs, {VITEST_2_JOB: None})
    assert split.red == (), why
    assert list(split.unknown) == [RUN_1D7A], why


def test_instants_are_compared_after_parsing():
    """16:17:01 PT written with its offset is still earlier than 23:17:23Z."""
    fx = fixture_1d7a()
    runs = _at(fx["check_runs"], VITEST_1, "2026-10-10T16:17:01-07:00")
    split = canceled_check.split(runs, {VITEST_2_JOB: None})
    assert split.unknown == {}


def test_a_failure_in_another_run_makes_no_collateral():
    fx = fixture_1d7a()
    runs = _with(fx, **{VITEST_1: "success", SHARD_3: "success", PYTEST: "success",
                        "TDD commit discipline": "failure"})
    runs = _at(runs, "TDD commit discipline", "2026-10-10T23:10:20Z")
    assert canceled_check.collateral_candidates(runs) == ()
    split = canceled_check.split(runs, {VITEST_2_JOB: None})
    assert [c["name"] for c in split.red] == ["TDD commit discipline"]
    assert list(split.unknown) == [RUN_1D7A]


def test_a_timed_out_sibling_is_not_a_failure_for_this_rule():
    fx = fixture_1d7a()
    runs = _with(fx, **{VITEST_1: "timed_out", SHARD_3: "success", PYTEST: "success"})
    assert canceled_check.collateral_candidates(runs) == ()


def test_a_second_canceled_check_that_is_not_collateral_keeps_the_run_unknown():
    """Only the collateral check is dropped; another cancellation decides."""
    fx = fixture_1d7a()
    runs = _with(fx, **{"Console backend shard 1": "cancelled"})
    split = canceled_check.split(runs, {VITEST_2_JOB: None,
                                        115210000109: "15-minute"})
    assert split.red == ()
    names = sorted(c["name"] for c in split.unknown[RUN_1D7A])
    assert VITEST_2 not in names and "Console backend shard 1" in names


def test_the_october_9_case_stays_unknown_even_told_no_limit():
    """The order rule alone keeps it: the summary failed after the shard."""
    split = canceled_check.split(fixture()["check_runs"], {SHARD_JOB: None})
    assert split.red == () and list(split.unknown) == [RUN_ID]


class FakeGh1d7a(FakeGh):
    """`FakeGh` for run 38092938543, with the head commit's age and the
    annotation reads that could not be answered set by the test."""

    def __init__(self, *args, committed: str, unreadable=()):
        super().__init__(*args)
        self.committed = committed
        self.unreadable = {str(j) for j in unreadable}

    def __call__(self, *args):
        joined = " ".join(args)
        if "/git/commits/" in joined:
            self.calls.append(args)
            return json.dumps({"committer": {"date": self.committed}})
        if f"actions/runs/{RUN_1D7A}" in joined:
            self.calls.append(args)
            return json.dumps(self.run) if self.run is not None else ""
        if any(f"check-runs/{j}/annotations" in joined for j in self.unreadable):
            self.calls.append(args)
            return ""
        return super().__call__(*args)

    def annotation_reads(self) -> list:
        return [" ".join(a) for a in self.calls if "/annotations" in " ".join(a)]


def _ago(minutes: int) -> str:
    from datetime import UTC, datetime, timedelta
    return (datetime.now(UTC) - timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")


class Sweep1d7a(Sweep):
    """One pass of `fix_approved_but_red` over agent-bureau #3563."""

    def __init__(self, check_runs=None, run=None, committed=None, notes=(),
                 unreadable=()):
        fx = fixture_1d7a()
        self.fake = FakeGh1d7a(
            fx["check_runs"] if check_runs is None else check_runs,
            fx["run"] if run is None else run,
            fx["annotations"], [approved_pr(fx, notes)],
            committed=committed or _ago(45), unreadable=unreadable)
        self.refuse = False
        self.reruns: list = []
        self.fixes: list = []
        self.posted: list = []


def _no_canceled_check_receipt(posted) -> bool:
    acts = [(pipeline_act.read_trailer(body) or {}).get("act") for _, body in posted]
    return not ({canceled_check.RERUN_ACT, canceled_check.AGAIN_ACT} & set(acts))


def test_replay_1d7a_dispatches_one_fix_and_no_re_run_or_receipt():
    fx = fixture_1d7a()
    sweep = Sweep1d7a(committed=_ago(45)).run()
    assert sweep.reruns == []
    assert len(sweep.fixes) == 1
    assert sweep.fixes[0][:2] == ("workflow", "run")
    assert f"pr_number={fx['pr']}" in sweep.fixes[0]
    assert sweep.posted == [] and _no_canceled_check_receipt(sweep.posted)
    assert sweep.write_failures == []


def test_replay_1d7a_younger_than_20_minutes_is_held_by_the_age_gate_only():
    sweep = Sweep1d7a(committed=_ago(5)).run()
    assert sweep.fixes == [] and sweep.reruns == []
    assert sweep.posted == [] and _no_canceled_check_receipt(sweep.posted)
    # The run was read as red, not unknown: its Actions record was never read.
    assert not any(f"actions/runs/{RUN_1D7A}" in " ".join(a) for a in sweep.fake.calls)


def test_a_collateral_run_on_attempt_one_is_not_re_run():
    fx = fixture_1d7a()
    sweep = Sweep1d7a(run={**fx["run"], "run_attempt": 1}).run()
    assert sweep.reruns == []
    assert _no_canceled_check_receipt(sweep.posted) and sweep.posted == []
    assert len(sweep.fixes) == 1


def test_the_limit_is_read_only_for_the_collateral_candidate():
    sweep = Sweep1d7a().run()
    reads = sweep.fake.annotation_reads()
    assert len(reads) == 1 and f"check-runs/{VITEST_2_JOB}/annotations" in reads[0]


def test_the_october_9_replay_reads_no_annotation_on_attempt_two():
    """A pass with no earlier-finished failure beside a cancellation costs
    nothing new."""
    fx = fixture()
    sweep = Sweep(fx["check_runs"], _attempt(fx, 2)).run()
    assert not [a for a in sweep.fake.calls if "/annotations" in " ".join(a)]


def test_an_unreadable_annotation_keeps_the_run_unknown_and_told_once():
    sweep = Sweep1d7a(unreadable=[VITEST_2_JOB]).run()
    assert sweep.fixes == [] and sweep.reruns == []
    assert len(sweep.posted) == 1
    trailer = pipeline_act.read_trailer(sweep.posted[0][1])
    assert trailer and trailer["act"] == canceled_check.AGAIN_ACT


def test_a_time_limit_after_a_sibling_failed_keeps_the_run_unknown():
    fx = fixture_1d7a()
    sweep = Sweep1d7a()
    sweep.fake.annotations = {**fx["annotations"], str(VITEST_2_JOB): [
        {"message": "The job has exceeded the maximum execution time of 15m0s"}]}
    sweep.run()
    assert sweep.fixes == [] and sweep.reruns == []
    assert len(sweep.posted) == 1
    trailer = pipeline_act.read_trailer(sweep.posted[0][1])
    assert trailer and trailer["act"] == canceled_check.AGAIN_ACT


def test_attempt_two_with_only_a_canceled_check_is_still_told_nothing_is_coming():
    """No failed check in the run: today's `canceled-check-again`, wording and
    all, and no fix agent."""
    fx = fixture_1d7a()
    runs = _with(fx, **{VITEST_1: "success", SHARD_3: "success", PYTEST: "success"})
    sweep = Sweep1d7a(check_runs=runs).run()
    assert sweep.fixes == [] and sweep.reruns == []
    assert len(sweep.posted) == 1
    body = sweep.posted[0][1]
    trailer = pipeline_act.read_trailer(body)
    assert trailer and trailer["act"] == canceled_check.AGAIN_ACT
    assert VITEST_2 in body and fx["head_sha"] in body
    assert "nothing automatic is coming" in body


# --------------------------------------------------------------------------
# 4. A cancellation with a failed test already inside it (DRE-7018)
# --------------------------------------------------------------------------
#
# bureau-pipeline #1042, head c4be402a, workflow run 38178110152 on attempt 2,
# 2026-10-11: `scripts unit tests (walks)` printed `3 failed, 49 passed` at
# 16:02 PT and was stopped at its 45-minute limit at 16:08 PT. Its conclusion
# read `cancelled`, so the sweep told a person nothing automatic was coming and
# three real failures waited 20 minutes for one. A canceled check whose log
# already shows a failed test is a failure: the fix agent is sent as for any
# red check. The two log fixtures are cut from the real job logs: job
# 114591044631's lines the card quotes, and job 114479165587's last twenty
# result lines through its cancel line — a plain time-limit cancellation.

FIXTURE_C4BE = ROOT / "tests" / "fixtures" / "canceled-check-c4be402a.json"
LOG_FAILED = ROOT / "tests" / "fixtures" / "canceled-job-log-114591044631.txt"
LOG_PLAIN = ROOT / "tests" / "fixtures" / "canceled-job-log-114479165587.txt"
RUN_C4BE = 38178110152
WALKS = "scripts unit tests (walks)"
WALKS_JOB = 114591044631
UNIT = "scripts unit tests"
PART_1 = "scripts unit tests (part 1)"
PART_1_JOB = 114591045454
_SAVE = ("tests/test_console_every_default_keeps_the_suite_green.py::"
         "test_every_test_passes_after_the_save")
WALKS_FAILED = [f"{_SAVE}[default-workhorse-claude-haiku-5-5]",
                f"{_SAVE}[default-advisory-claude-haiku-5-5]",
                f"{_SAVE}[default-judgement-claude-haiku-5-5]"]
INNER = "tests/test_model_adoption.py::test_haiku_5_5_is_priced_excluded_and_on_nothing"
CANCEL = "2026-10-11T23:08:48.2826633Z ##[error]The operation was canceled."


def fixture_c4be() -> dict:
    return json.loads(FIXTURE_C4BE.read_text(encoding="utf-8"))


def test_the_c4be_fixture_is_the_cards_table():
    fx = fixture_c4be()
    assert fx["pr"] == 1042 and fx["run"]["id"] == RUN_C4BE
    assert fx["run"]["run_attempt"] == 2 and fx["run"]["conclusion"] == "cancelled"
    by_name = {c["name"]: c for c in fx["check_runs"]}
    assert (by_name[WALKS]["id"], by_name[WALKS]["conclusion"]) == (WALKS_JOB, "cancelled")
    assert by_name[UNIT]["conclusion"] == "failure"
    assert canceled_check.limit(fx["annotations"][str(WALKS_JOB)]) == "45-minute"
    # The walks job finished before the failure beside it: no collateral.
    assert canceled_check.collateral_candidates(fx["check_runs"]) == ()


def test_the_failed_tests_are_read_off_the_walks_log_in_order_once_each():
    tests = canceled_check.failed_tests(LOG_FAILED.read_text(encoding="utf-8"))
    assert tests == WALKS_FAILED


def test_the_quoted_inner_run_is_not_read():
    tests = canceled_check.failed_tests(LOG_FAILED.read_text(encoding="utf-8"))
    assert INNER not in tests
    assert not [t for t in tests if "test_model_adoption" in t]


def test_a_plain_time_limit_cancel_shows_no_failed_test():
    text = LOG_PLAIN.read_text(encoding="utf-8")
    assert "##[error]The operation was canceled." in text and " PASSED [" in text
    assert canceled_check.failed_tests(text) == []


def test_a_failed_line_after_the_cancel_line_is_not_read():
    text = LOG_PLAIN.read_text(encoding="utf-8") + (
        "2026-10-11T13:47:01.0000000Z FAILED tests/test_x.py::test_late - boom\n"
        "2026-10-11T13:47:01.1000000Z tests/test_x.py::test_late FAILED [ 11%]\n")
    assert canceled_check.failed_tests(text) == []


@pytest.mark.parametrize("text", [None, "", "\n\n"])
def test_nothing_is_read_from_no_log(text):
    assert canceled_check.failed_tests(text) == []


@pytest.mark.parametrize("line, test", [
    ("2026-10-11T23:02:23.2130064Z FAILED tests/test_a.py::test_b - AssertionError: x",
     "tests/test_a.py::test_b"),
    ("2026-10-11T23:02:23.2130064Z ERROR tests/test_a.py::test_b - fixture 'db' not found",
     "tests/test_a.py::test_b"),
    ("2026-10-11T23:02:23.2130064Z FAILED tests/test_a.py::TestC::test_b",
     "tests/test_a.py::TestC::test_b"),
    ("2026-10-11T23:02:21.8066412Z tests/test_a.py::test_b[x-y] FAILED [ 61%]",
     "tests/test_a.py::test_b[x-y]"),
    ("2026-10-11T23:02:21.8066412Z tests/test_a.py::test_b ERROR [100%]",
     "tests/test_a.py::test_b"),
    ("2026-10-11T23:02:21.8066412Z tests/test_a.py::test_b FAILED                 [  4%]",
     "tests/test_a.py::test_b"),
])
def test_both_of_pytests_wordings_are_read(line, test):
    assert canceled_check.failed_tests(line + "\n" + CANCEL) == [test]


@pytest.mark.parametrize("line", [
    "2026-10-11T23:02:23.1990062Z E         FAILED tests/test_a.py::test_b - x",
    "2026-10-11T23:02:23.2157120Z   FAILED tests/test_a.py::test_b - x",
    "2026-10-11T23:02:23.2157120Z   tests/test_a.py::test_b FAILED [ 61%]",
    "2026-10-11T23:02:23.2235299Z ================== 3 failed, 49 passed in 1241.31s ==",
    "2026-10-11T23:02:23.2444726Z walk tests/test_a.py ... failed ... took 20m42s",
    "2026-10-11T23:02:21.8066412Z tests/test_a.py::test_b PASSED [ 61%]",
    "2026-10-11T23:02:21.8066412Z tests/test_a.py::test_FAILED_b PASSED [ 61%]",
])
def test_quoted_and_other_lines_are_not_read(line):
    assert canceled_check.failed_tests(line + "\n" + CANCEL) == []


def test_the_patterns_are_one_named_tuple():
    assert isinstance(canceled_check.FAILED_TEST_PATTERNS, tuple)
    assert len(canceled_check.FAILED_TEST_PATTERNS) >= 2


def test_a_canceled_check_with_failed_tests_inside_is_a_failure():
    fx = fixture_c4be()
    split = canceled_check.split(fx["check_runs"], failed_inside={WALKS_JOB: WALKS_FAILED})
    assert sorted(c["name"] for c in split.red) == sorted([WALKS, UNIT])
    assert split.unknown == {}


@pytest.mark.parametrize("failed_inside", [None, {}, {WALKS_JOB: []}])
def test_with_no_failed_test_inside_the_run_is_unknown_as_today(failed_inside):
    fx = fixture_c4be()
    split = canceled_check.split(fx["check_runs"], failed_inside=failed_inside)
    assert split.red == ()
    assert list(split.unknown) == [RUN_C4BE]
    assert sorted(c["name"] for c in split.unknown[RUN_C4BE]) == sorted([WALKS, UNIT])


@pytest.mark.parametrize("part_1_finished", [
    "2026-10-11T23:00:00Z",  # before the walks job
    "2026-10-11T23:08:58Z",  # after the walks job, before the summary failed
])
def test_a_plain_cancellation_beside_one_with_failures_keeps_the_run_unknown(part_1_finished):
    """The fail-fast reading is made on GitHub's conclusions: the walks job is
    never the earlier failure that makes a sibling collateral."""
    fx = fixture_c4be()
    runs = _at(_with(fx, **{PART_1: "cancelled"}), PART_1, part_1_finished)
    split = canceled_check.split(runs, {PART_1_JOB: None},
                                 failed_inside={WALKS_JOB: WALKS_FAILED})
    assert split.red == ()
    assert list(split.unknown) == [RUN_C4BE]
    assert sorted(c["name"] for c in split.unknown[RUN_C4BE]) == sorted(
        [WALKS, UNIT, PART_1])


class FakeGhC4be(FakeGh):
    """`FakeGh` for run 38178110152, serving each canceled job's log off
    `logs` (job id → text; a missing or None entry answers nothing)."""

    def __init__(self, *args, logs=None):
        super().__init__(*args)
        self.logs = {str(k): v for k, v in (logs or {}).items()}

    def __call__(self, *args):
        joined = " ".join(args)
        if f"actions/runs/{RUN_C4BE}" in joined:
            self.calls.append(args)
            return json.dumps(self.run) if self.run is not None else ""
        if "/logs" in joined:
            self.calls.append(args)
            for job, text in self.logs.items():
                if f"actions/jobs/{job}/logs" in joined:
                    return text or ""
            return ""
        return super().__call__(*args)


def log_reads(fake) -> list:
    return [a for a in fake.calls if "/logs" in " ".join(a)]


class SweepC4be(Sweep):
    """One pass of `fix_approved_but_red` over bureau-pipeline #1042."""

    def __init__(self, logs=None, check_runs=None, notes=()):
        fx = fixture_c4be()
        self.fake = FakeGhC4be(
            fx["check_runs"] if check_runs is None else check_runs,
            fx["run"], fx["annotations"], [approved_pr(fx, notes)], logs=logs)
        self.refuse = False
        self.reruns: list = []
        self.fixes: list = []
        self.posted: list = []


def test_replay_c4be_dispatches_one_fix_and_names_the_failed_tests(capsys):
    fx = fixture_c4be()
    sweep = SweepC4be(logs={WALKS_JOB: LOG_FAILED.read_text(encoding="utf-8")}).run()
    assert sweep.reruns == [] and sweep.posted == []
    assert len(sweep.fixes) == 1
    assert sweep.fixes[0][:2] == ("workflow", "run")
    assert f"pr_number={fx['pr']}" in sweep.fixes[0]
    assert _no_canceled_check_receipt(sweep.posted)
    out = capsys.readouterr().out
    assert "#1042" in out and WALKS in out
    for test in WALKS_FAILED:
        assert test in out


def test_the_log_is_read_once_on_the_jobs_endpoint_allowing_escapes():
    """`gh api` refuses a job log holding terminal escape sequences unless
    told to allow them, and every Actions log holds them (step headers)."""
    sweep = SweepC4be(logs={WALKS_JOB: LOG_FAILED.read_text(encoding="utf-8")}).run()
    reads = log_reads(sweep.fake)
    assert len(reads) == 1
    assert f"repos/{reconcile.REPO}/actions/jobs/{WALKS_JOB}/logs" in reads[0]
    assert "--allow-escape-sequences" in reads[0]


def test_replay_c4be_with_a_plain_cancel_log_is_told_once_as_today():
    fx = fixture_c4be()
    sweep = SweepC4be(logs={WALKS_JOB: LOG_PLAIN.read_text(encoding="utf-8")}).run()
    assert sweep.fixes == [] and sweep.reruns == []
    assert len(sweep.posted) == 1
    body = sweep.posted[0][1]
    trailer = pipeline_act.read_trailer(body)
    assert trailer and trailer["act"] == canceled_check.AGAIN_ACT
    assert WALKS in body and fx["head_sha"] in body


def test_replay_c4be_with_an_unreadable_log_is_told_once_and_says_so(capsys):
    sweep = SweepC4be(logs={}).run()
    assert sweep.fixes == [] and sweep.reruns == []
    assert len(sweep.posted) == 1
    trailer = pipeline_act.read_trailer(sweep.posted[0][1])
    assert trailer and trailer["act"] == canceled_check.AGAIN_ACT
    out = capsys.readouterr().out
    assert "log" in out and "could not be read" in out and WALKS in out


def test_replay_c4be_after_the_fix_ran_with_no_commit_is_passed_over():
    """The canceled check with failures inside goes through the same gates
    as any red one: here the no-commit pass-over (DRE-6583)."""
    log = LOG_FAILED.read_text(encoding="utf-8")
    with mock.patch.object(reconcile, "_no_commit_fix_runs", return_value=True):
        sweep = SweepC4be(logs={WALKS_JOB: log}).run()
    assert sweep.fixes == [] and sweep.reruns == [] and sweep.posted == []


def test_replay_1d7a_reads_no_job_log_for_its_collateral_check():
    sweep = Sweep1d7a().run()
    assert len(sweep.fixes) == 1
    assert not [a for a in sweep.fake.calls if "/logs" in " ".join(a)]


def test_replay_a3fa0c44_reads_the_shards_log_and_stays_unknown():
    """The shard's log is read (a cancellation with a run behind it); the
    harness answers nothing, so the run is re-run once as before."""
    fx = fixture()
    sweep = Sweep(fx["check_runs"], _attempt(fx, 1)).run()
    reads = [" ".join(a) for a in sweep.fake.calls if "/logs" in " ".join(a)]
    assert len(reads) == 1 and f"actions/jobs/{SHARD_JOB}/logs" in reads[0]
    assert sweep.fixes == [] and len(sweep.reruns) == 1


# --------------------------------------------------------------------------
# 5. Never back onto the runner service it just failed on (DRE-8817)
# --------------------------------------------------------------------------
#
# The CEO's rule of 2026-11-01: a re-run of a job that hung, was killed out of
# memory or lost its runner never goes back onto the runner service it just
# failed on. The sweep reads the run's workflow file (which `runs-on:` column
# its jobs read), its attempt-1 jobs (which service each ran on), their
# annotations and the failed jobs' logs (the bad end), and holds the re-run
# while that column's value still names the service. A held run is said once
# with a `canceled-check-again … held:` receipt and re-run on a later pass:
# inside `HELD_HOURS` once the column has moved; after that it is an
# operator's. A job our own machines lost gets one more try on them
# `HELD_MINUTES` after it was held (DRE-12430); no other service is covered.

import runner_service  # noqa: E402

STUDIO_RUNNER = "bureau-studio-light-1"
CI_FILE = ("name: CI\non: [pull_request]\njobs:\n  shard:\n    runs-on: "
           "${{ fromJSON(vars.BUREAU_CI_RUNS_ON || vars.BUREAU_RUNS_ON || "
           "'[\"ubuntu-latest\"]') }}\n    steps:\n      - run: pytest\n")
SHORT_FILE = CI_FILE.replace("BUREAU_CI_RUNS_ON", "BUREAU_SHORT_RUNS_ON")
REUSABLE_FILE = ("name: CI\non: [pull_request]\njobs:\n  call:\n"
                 "    uses: ./.github/workflows/ci-reusable.yml\n")
ON_STUDIO = '["self-hosted", "mac-studio"]'
ON_MINI = '["self-hosted", "mac-mini"]'
ON_RUNS_ON = '["runs-on/runner=4cpu-linux-arm64"]'
PYTEST_JOB = 114131786651


def _jobs(shard_runner=STUDIO_RUNNER, pytest_runner="bureau-studio-light-2"):
    return [
        {"id": SHARD_JOB, "name": SHARD, "conclusion": "cancelled",
         "runner_name": shard_runner, "labels": ["self-hosted", "bureau-light"]},
        {"id": PYTEST_JOB, "name": PYTEST, "conclusion": "failure",
         "runner_name": pytest_runner, "labels": ["self-hosted", "bureau-light"]},
        {"id": 114129034601, "name": "Console backend shard 2", "conclusion": "success",
         "runner_name": "bureau-studio-light-3"},
    ]


class FakeGhGate(FakeGh):
    """`FakeGh` that also answers the gate's reads: the attempt-1 jobs, the
    failed jobs' logs, and any read named in `unreadable` (a substring of
    the call) answering nothing."""

    def __init__(self, *args, jobs, logs, unreadable=()):
        super().__init__(*args)
        self.jobs = jobs
        self.logs = {str(k): v for k, v in logs.items()}
        self.unreadable = tuple(unreadable)

    def __call__(self, *args):
        joined = " ".join(args)
        if any(part in joined for part in self.unreadable):
            self.calls.append(args)
            return ""
        found = re.search(r"/attempts/(\d+)/jobs", joined)
        if found:
            self.calls.append(args)
            jobs = (self.jobs.get(int(found.group(1)))
                    if isinstance(self.jobs, dict) else self.jobs)
            return "" if jobs is None else json.dumps(
                {"total_count": len(jobs), "jobs": jobs})
        if "/logs" in joined:
            self.calls.append(args)
            for job, text in self.logs.items():
                if f"actions/jobs/{job}/logs" in joined:
                    return text
            return ""
        return super().__call__(*args)


def gated_pr(fx: dict, notes=()) -> dict:
    """`approved_pr`, with each note a (body, createdAt) pair."""
    pr = approved_pr(fx)
    pr["comments"] += [{"author": {"login": WORKER}, "body": body, "createdAt": at}
                       for body, at in notes]
    return pr


class GateSweep(Sweep):
    """One pass of `fix_approved_but_red` over a3fa0c44's run with the gate's
    reads answered: the run's file, its jobs and their logs, and the three
    columns as the sweep step hands them."""

    def __init__(self, *, workflow=CI_FILE, ci=ON_STUDIO, short=ON_RUNS_ON,
                 long='["ubuntu-latest"]', jobs=None, annotations=None, logs=None,
                 notes=(), attempt=1, unreadable=()):
        fx = fixture()
        self.fake = FakeGhGate(
            fx["check_runs"], _attempt(fx, attempt),
            fx["annotations"] if annotations is None else annotations,
            [gated_pr(fx, notes)], workflow,
            jobs=_jobs() if jobs is None else jobs,
            logs={PYTEST_JOB: "2026-10-09T10:00:00.0000000Z ##[error]Process "
                              "completed with exit code 1.\n"} if logs is None else logs,
            unreadable=unreadable)
        self.columns = {"CI_RUNS_ON": ci, "SHORT_RUNS_ON": short, "LONG_RUNS_ON": long}
        self.refuse = False
        self.reruns: list = []
        self.fixes: list = []
        self.posted: list = []

    def run(self) -> GateSweep:
        with mock.patch.dict(os.environ, self.columns):
            return super().run()


def _gate(allow, service="mac-studio", why="`Console backend shard 1` hung on "
          "runner `bureau-studio-light-1` (mac-studio); the `ci` column reads "
          '`["self-hosted", "mac-studio"]`', ours=False):
    return lambda: runner_service.Gate(allow, service, why, ours)


def _never():
    raise AssertionError("the gate was asked")


def _held(fx, hours_ago: float, ours: bool = True) -> tuple:
    from datetime import UTC, datetime, timedelta
    posted = datetime.now(UTC) - timedelta(hours=hours_ago)
    body = canceled_check.held_receipt(fx["pr"], fx["head_sha"], RUN_ID, "why", posted,
                                       ours=ours)
    return body, posted.strftime("%Y-%m-%dT%H:%M:%SZ")


def _now():
    from datetime import UTC, datetime
    return datetime.now(UTC)


# --- the pure decision -------------------------------------------------------

def test_a_hold_lasts_fifteen_minutes_and_is_an_operators_after_six_hours():
    assert canceled_check.HELD_MINUTES == 15
    assert canceled_check.HELD_HOURS == 6


def test_a_held_run_with_no_held_receipt_is_held():
    fx = fixture()
    step = canceled_check.decide(RUN_ID, _attempt(fx, 1), fx["head_sha"], [],
                                 gate=_gate(False), now=_now())
    assert step.action == "held"
    assert "bureau-studio-light-1" in step.why


def test_a_held_run_whose_held_receipt_is_fresh_waits():
    fx = fixture()
    body, at = _held(fx, 14 / 60)
    step = canceled_check.decide(RUN_ID, _attempt(fx, 1), fx["head_sha"],
                                 [{"body": body, "createdAt": at}],
                                 gate=_gate(False, ours=True), now=_now())
    assert step.action == "wait"


def test_a_run_our_macs_lost_goes_ahead_fifteen_minutes_after_it_was_held():
    """The CEO's yes of 2026-12-22, 4:27 PM PT: "Yes, one more try"."""
    fx = fixture()
    for hours in (15 / 60, 1, 5.9):
        body, at = _held(fx, hours)
        step = canceled_check.decide(RUN_ID, _attempt(fx, 1), fx["head_sha"],
                                     [{"body": body, "createdAt": at}],
                                     gate=_gate(False, ours=True), now=_now())
        assert step.action == "rerun", hours
        assert "15 minutes" in step.why


def test_a_run_any_other_service_lost_stays_held():
    fx = fixture()
    for hours in (15 / 60, 1, 5.9):
        body, at = _held(fx, hours, ours=False)
        step = canceled_check.decide(RUN_ID, _attempt(fx, 1), fx["head_sha"],
                                     [{"body": body, "createdAt": at}],
                                     gate=_gate(False, "runs-on"), now=_now())
        assert step.action == "wait", hours


def test_an_unread_gate_past_fifteen_minutes_re_runs_nothing():
    fx = fixture()
    body, at = _held(fx, 1)
    step = canceled_check.decide(RUN_ID, _attempt(fx, 1), fx["head_sha"],
                                 [{"body": body, "createdAt": at}],
                                 gate=lambda: runner_service.unread("no jobs"), now=_now())
    assert step.action == "unread"


def test_a_held_receipt_whose_time_does_not_read_never_goes_ahead_by_age():
    fx = fixture()
    body, _at = _held(fx, 3)
    step = canceled_check.decide(RUN_ID, _attempt(fx, 1), fx["head_sha"],
                                 [{"body": body, "createdAt": "soon"}],
                                 gate=_gate(False, ours=True), now=_now())
    assert step.action == "wait"


def test_a_column_that_moved_inside_six_hours_is_re_run():
    fx = fixture()
    body, at = _held(fx, 5.5, ours=False)
    step = canceled_check.decide(RUN_ID, _attempt(fx, 1), fx["head_sha"],
                                 [{"body": body, "createdAt": at}],
                                 gate=_gate(True, why="moved"), now=_now())
    assert step.action == "rerun"


def test_six_hours_after_the_held_receipt_the_run_is_done_and_the_gate_not_asked():
    fx = fixture()
    for hours in (6, 7, 30):
        body, at = _held(fx, hours)
        step = canceled_check.decide(RUN_ID, _attempt(fx, 1), fx["head_sha"],
                                     [{"body": body, "createdAt": at}],
                                     gate=_never, now=_now())
        assert step.action == "done", hours


def test_an_unread_gate_reads_unread_and_says_which_read():
    fx = fixture()
    gate = lambda: runner_service.unread("the jobs of attempt 1 could not be read")  # noqa: E731
    step = canceled_check.decide(RUN_ID, _attempt(fx, 1), fx["head_sha"], [],
                                 gate=gate, now=_now())
    assert step.action == "unread" and "jobs of attempt 1" in step.why


def test_the_gate_is_asked_only_for_a_run_that_would_be_re_run():
    fx = fixture()
    said = [canceled_check.rerun_receipt(3502, fx["head_sha"], RUN_ID, [SHARD], None)]
    assert canceled_check.decide(RUN_ID, _attempt(fx, 1), fx["head_sha"], said,
                                 gate=_never, now=_now()).action == "wait"
    assert canceled_check.decide(RUN_ID, _attempt(fx, 2), fx["head_sha"], [],
                                 gate=_never, now=_now()).action == "tell"
    assert canceled_check.decide(
        RUN_ID, _attempt(fx, 1, status="in_progress"), fx["head_sha"], [],
        gate=_never, now=_now()).action == "wait"


def test_with_no_gate_the_decision_is_todays():
    fx = fixture()
    assert canceled_check.decide(RUN_ID, _attempt(fx, 1), fx["head_sha"], []).action == "rerun"


def test_the_told_once_read_ignores_a_held_receipt():
    """A run held, later re-run, and canceled again on attempt 2 is still
    told once: the held receipt carries the same tag, and is not the
    told-once receipt."""
    fx = fixture()
    body, at = _held(fx, 2)
    step = canceled_check.decide(RUN_ID, _attempt(fx, 2), fx["head_sha"],
                                 [{"body": body, "createdAt": at}], now=_now())
    assert step.action == "tell"


def test_the_held_receipt_names_everything_and_the_bound():
    from datetime import UTC, datetime
    fx = fixture()
    why = ("`Console backend shard 1` hung on runner `bureau-studio-light-1` "
           "(service mac-studio); the `ci` column reads `[\"self-hosted\", "
           "\"mac-studio\"]`, which names mac-studio")
    body = canceled_check.held_receipt(
        fx["pr"], fx["head_sha"], RUN_ID, why, datetime(2026, 11, 2, 4, 50, tzinfo=UTC),
        ours=True)
    assert body.startswith(
        f"🛑 {canceled_check.AGAIN_TAG} @{fx['head_sha']} run {RUN_ID} held:")
    for part in (SHARD, "bureau-studio-light-1", "mac-studio", "`ci`",
                 '["self-hosted", "mac-studio"]', "15 minutes", "operator",
                 "9:05 PM PT",
                 # After six hours the sweep stops, the 15 minutes notwithstanding.
                 "6 hours", "2:50 AM PT"):
        assert part in body, part
    assert canceled_check.said([body], canceled_check.AGAIN_TAG, fx["head_sha"], RUN_ID) is False


def test_the_held_receipt_for_any_other_service_names_the_six_hours():
    from datetime import UTC, datetime
    fx = fixture()
    body = canceled_check.held_receipt(
        fx["pr"], fx["head_sha"], RUN_ID, "why", datetime(2026, 11, 2, 4, 50, tzinfo=UTC))
    assert "within 6 hours" in body and "2:50 AM PT" in body and "operator" in body
    assert "minutes" not in body


def test_the_held_receipt_names_the_bound_off_held_minutes():
    from datetime import UTC, datetime
    fx = fixture()
    with mock.patch.object(canceled_check, "HELD_MINUTES", 20):
        body = canceled_check.held_receipt(
            fx["pr"], fx["head_sha"], RUN_ID, "why",
            datetime(2026, 11, 2, 4, 50, tzinfo=UTC), ours=True)
    assert "20 minutes" in body and "9:10 PM PT" in body
    assert "15 minutes" not in body


# --- the sweep, replayed -----------------------------------------------------

def _act(body: str) -> str:
    return (pipeline_act.read_trailer(body) or {}).get("act")


def test_a_hang_on_the_service_its_column_still_names_is_held_and_said_once():
    sweep = GateSweep().run()
    assert sweep.reruns == [] and sweep.fixes == []
    assert len(sweep.posted) == 1
    body = sweep.posted[0][1]
    assert _act(body) == canceled_check.AGAIN_ACT
    assert " held:" in body.split("\n")[0]
    for part in (SHARD, STUDIO_RUNNER, "mac-studio", "`ci`", ON_STUDIO):
        assert part in body, part


def test_a_second_pass_inside_fifteen_minutes_still_held_posts_nothing():
    fx = fixture()
    sweep = GateSweep(notes=[_held(fx, 10 / 60)]).run()
    assert sweep.reruns == [] and sweep.posted == [] and sweep.fixes == []


def test_a_pass_fifteen_minutes_after_the_hold_re_runs_once_on_the_same_service():
    """The switch still says our Macs, where the job was lost."""
    fx = fixture()
    held = _held(fx, 20 / 60)
    sweep = GateSweep(ci=ON_STUDIO, notes=[held]).run()
    assert sweep.reruns == [("run", "rerun", str(RUN_ID), "--failed", "--repo", reconcile.REPO)]
    assert len(sweep.posted) == 1 and sweep.fixes == []
    receipt = sweep.posted[0][1]
    assert _act(receipt) == canceled_check.RERUN_ACT
    # Lost again on the re-run: a person is told, and it is never re-run.
    now = _now().strftime("%Y-%m-%dT%H:%M:%SZ")
    again = GateSweep(ci=ON_STUDIO, attempt=2, notes=[held, (receipt, now)]).run()
    assert again.reruns == [] and again.fixes == [] and len(again.posted) == 1
    assert _act(again.posted[0][1]) == canceled_check.AGAIN_ACT


ON_HOSTED = '["ubuntu-latest"]'


@pytest.mark.parametrize("ci, runners, service", [
    (ON_HOSTED, ("GitHub Actions 12", "GitHub Actions 13"), "github-hosted"),
    (ON_RUNS_ON, ("runs-on--i-0a1", "runs-on--i-0b2"), "runs-on"),
])
def test_a_job_lost_on_any_other_service_is_never_sent_back_to_it(ci, runners, service):
    """The CEO was asked about our Macs. On GitHub's machines or RunsOn the
    hold stands past the 15 minutes, and says six hours."""
    fx = fixture()
    jobs = _jobs(*runners)
    first = GateSweep(ci=ci, jobs=jobs).run()
    assert first.reruns == [] and len(first.posted) == 1
    receipt = first.posted[0][1]
    assert service in receipt and "6 hours" in receipt and "15 minutes" not in receipt
    for hours in (20 / 60, 2, 5.9):
        at = _held(fx, hours)[1]
        later = GateSweep(ci=ci, jobs=jobs, notes=[(receipt, at)]).run()
        assert later.reruns == [] and later.posted == [] and later.fixes == [], hours


def test_our_macs_receipt_says_fifteen_minutes():
    receipt = GateSweep().run().posted[0][1]
    assert "15 minutes" in receipt and "6 hours" in receipt


def test_a_pass_inside_six_hours_after_the_column_moved_re_runs():
    fx = fixture()
    sweep = GateSweep(ci=ON_RUNS_ON, notes=[_held(fx, 3)]).run()
    assert sweep.reruns == [("run", "rerun", str(RUN_ID), "--failed", "--repo", reconcile.REPO)]
    assert len(sweep.posted) == 1
    assert _act(sweep.posted[0][1]) == canceled_check.RERUN_ACT


def test_six_hours_after_the_held_receipt_nothing_is_re_run_or_posted():
    fx = fixture()
    for ci in (ON_STUDIO, ON_RUNS_ON):
        sweep = GateSweep(ci=ci, notes=[_held(fx, 7)]).run()
        assert sweep.reruns == [] and sweep.posted == [] and sweep.fixes == [], ci


def test_the_runs_own_column_is_compared_not_ci():
    """A hang on mac-mini in a run whose file reads the `short` chain."""
    on_mini = _jobs(shard_runner="bureau-mini-light-1", pytest_runner="bureau-mini-light-2")
    moved = GateSweep(workflow=SHORT_FILE, short=ON_RUNS_ON, ci=ON_MINI, jobs=on_mini).run()
    assert len(moved.reruns) == 1
    held = GateSweep(workflow=SHORT_FILE, short=ON_MINI, ci=ON_RUNS_ON, jobs=on_mini).run()
    assert held.reruns == [] and len(held.posted) == 1
    assert "`short`" in held.posted[0][1]


def test_a_column_naming_a_different_service_re_runs_as_today():
    sweep = GateSweep(ci=ON_RUNS_ON).run()
    assert len(sweep.reruns) == 1 and sweep.fixes == []
    assert _act(sweep.posted[0][1]) == canceled_check.RERUN_ACT


def test_no_bad_end_re_runs_as_today_wherever_it_ran():
    notes = {str(PYTEST_JOB): [{"message": "Process completed with exit code 1."}]}
    sweep = GateSweep(annotations=notes).run()  # the shard names no limit
    assert len(sweep.reruns) == 1


def test_a_run_whose_file_reads_no_column_re_runs_as_today_and_says_why(capsys):
    sweep = GateSweep(workflow=REUSABLE_FILE).run()
    assert len(sweep.reruns) == 1
    out = capsys.readouterr().out
    assert ".github/workflows/ci.yml" in out and "reusable" in out
    assert not [a for a in sweep.fake.calls if "/attempts/1/jobs" in " ".join(a)]


@pytest.mark.parametrize("unreadable, named", [
    ("/contents/", "workflow file"),
    ("/attempts/1/jobs", "jobs"),
    (f"check-runs/{SHARD_JOB}/annotations", "annotations"),
    (f"actions/jobs/{PYTEST_JOB}/logs", "log"),
])
def test_an_unreadable_read_re_runs_nothing_posts_nothing_and_says_which(
        unreadable, named, capsys):
    sweep = GateSweep(ci=ON_RUNS_ON, unreadable=[unreadable]).run()
    assert sweep.reruns == [] and sweep.posted == [] and sweep.fixes == []
    out = capsys.readouterr().out
    line = next(x for x in out.splitlines() if "canceled-check:" in x and " unread " in x)
    assert named in line


def test_a_job_canceled_again_after_a_held_run_was_re_run_is_told_once():
    fx = fixture()
    sweep = GateSweep(attempt=2, notes=[_held(fx, 2)]).run()
    assert sweep.reruns == [] and len(sweep.posted) == 1
    body = sweep.posted[0][1]
    assert _act(body) == canceled_check.AGAIN_ACT and " held:" not in body.split("\n")[0]


def test_the_sweep_step_hands_the_three_columns():
    import yaml  # noqa: PLC0415

    doc = yaml.safe_load((ROOT / ".github" / "workflows" / "reconcile.yml")
                         .read_text(encoding="utf-8"))
    (step,) = [s for job in doc["jobs"].values() for s in job.get("steps", ())
               if "scripts/reconcile.py" in str(s.get("run") or "")]
    env = step["env"]

    # The value forms (DRE-10979): HEAVY's in `ci`, LIGHT's in the other two.
    def value(line):
        return "${{ " + line[len("${{ fromJSON("):-len(") }}")] + " }}"

    assert env["CI_RUNS_ON"] == value(runner_service.HEAVY)
    assert env["SHORT_RUNS_ON"] == value(runner_service.LIGHT)
    assert env["LONG_RUNS_ON"] == value(runner_service.LIGHT)


# --------------------------------------------------------------------------
# 6. A run moved before its jobs started keeps its one retry (DRE-12430)
# --------------------------------------------------------------------------
#
# When a run's jobs are canceled while still waiting for a runner and the run
# is started again on another service, it is on attempt 2 and has failed at
# nothing. An earlier attempt whose canceled jobs never got a runner does not
# count as the retry. What stops a loop is the sweep's own receipt for that
# commit and run, which names the attempt it re-ran.


def _waiting(conclusion="cancelled") -> list:
    """An attempt whose jobs were canceled in line: GitHub names no runner."""
    return [{"id": 9001, "name": SHARD, "conclusion": conclusion,
             "runner_name": "", "runner_id": 0, "labels": ["self-hosted"]},
            {"id": 9002, "name": "lint", "conclusion": "success",
             "runner_name": "bureau-studio-light-3", "runner_id": 7}]


def _decide(attempt, notes=(), never_ran=None, gate=None, **extra):
    fx = fixture()
    return canceled_check.decide(RUN_ID, _attempt(fx, attempt, **extra), fx["head_sha"],
                                 list(notes), gate=gate, now=_now(), never_ran=never_ran)


def _rerun_note(attempt: int, at=None) -> dict:
    body = canceled_check.rerun_receipt(3502, fixture()["head_sha"], RUN_ID, [SHARD],
                                        None, attempt=attempt)
    return {"body": body, "createdAt": at or _now().strftime("%Y-%m-%dT%H:%M:%SZ")}


def test_an_earlier_attempt_that_never_got_a_runner_is_not_the_retry():
    assert _decide(2, never_ran=lambda n: True).action == "rerun"
    assert _decide(3, never_ran=lambda n: True).action == "rerun"


def test_one_earlier_attempt_that_ran_is_the_retry():
    for ran in (1, 2):
        assert _decide(3, never_ran=lambda n, r=ran: n != r).action == "tell", ran


def test_the_receipt_stops_the_loop_however_many_attempts_never_ran():
    """Every attempt lost its jobs in line, and the sweep re-ran one of them."""
    for asked in (1, 2):
        for attempt in (asked + 1, asked + 2, asked + 5):
            step = _decide(attempt, [_rerun_note(asked)], never_ran=lambda n: True)
            assert step.action == "tell", (asked, attempt)


def test_a_re_run_just_asked_for_on_a_moved_run_is_waited_on():
    """GitHub still shows attempt 2 finished until attempt 3 begins."""
    assert _decide(2, [_rerun_note(2)], never_ran=lambda n: True).action == "wait"


def test_a_receipt_that_names_no_attempt_reads_as_attempt_one():
    note = _rerun_note(1)
    assert " attempt " not in note["body"].split("\n")[0]
    assert _decide(1, [note]).action == "wait"
    assert _decide(2, [note], never_ran=lambda n: True).action == "tell"


def test_a_run_told_once_is_not_read_again():
    fx = fixture()
    told = canceled_check.again_receipt(3502, fx["head_sha"], _attempt(fx, 2), [SHARD])
    assert _decide(2, [{"body": told, "createdAt": None}],
                   never_ran=_never_asked).action == "done"


def _never_asked(attempt):
    raise AssertionError(f"attempt {attempt} was read")


def test_a_hold_on_an_earlier_attempt_is_not_this_attempts_hold():
    """Held on attempt 1, moved, then lost on attempt 2: the 15 minutes are
    counted from attempt 2's own hold."""
    fx = fixture()
    body, at = _held(fx, 2)
    started = _now().strftime("%Y-%m-%dT%H:%M:%SZ")
    step = _decide(2, [{"body": body, "createdAt": at}], never_ran=lambda n: True,
                   gate=_gate(False), run_started_at=started)
    assert step.action == "held"


@pytest.mark.parametrize("runners, column, ours", [
    (("bureau-studio-1",), ON_STUDIO, True),
    (("bureau-mini-1",), '["self-hosted","bureau-heavy"]', True),
    (("bureau-studio-1", "bureau-mini-1"), '["self-hosted","bureau-heavy"]', True),
    (("bureau-studio-1", ""), ON_STUDIO, False),        # one on a machine unnamed
    (("bureau-studio-1",), "", False),                  # the column does not read
    (("GitHub Actions 1",), ON_HOSTED, False),
    (("runs-on--i-1",), ON_RUNS_ON, False),
])
def test_the_gate_says_a_hold_is_ours_only_when_every_held_job_is(runners, column, ours):
    failed = [({"name": f"job {n}", "runner_name": runner}, runner_service.LOST_RUNNER)
              for n, runner in enumerate(runners)]
    answer = runner_service.gate(failed, "ci", {"ci": column})
    assert answer.allow is False and answer.ours is ours


@pytest.mark.parametrize("jobs, answer", [
    (_waiting(), True),
    ([{"conclusion": "cancelled", "runner_name": None}], True),
    ([{"conclusion": "cancelled", "runner_name": "bureau-studio-light-1"}], False),
    (_waiting() + [{"conclusion": "cancelled", "runner_name": "bureau-mini-light-1"}], False),
    ([{"conclusion": "cancelled"}], False),       # the record does not say
    (_waiting("failure"), False),                 # nothing was canceled
    # A job that ran and ended badly beside one canceled in line: the re-run of
    # that attempt was the retry.
    *((_waiting() + [{"conclusion": bad, "runner_name": "bureau-mini-light-1"}], False)
      for bad in ("failure", "timed_out", "startup_failure", None)),
    (_waiting() + [{"conclusion": "skipped"}, {"conclusion": "neutral"}], True),
    ([], False), (None, False), (["x"], False),
])
def test_never_ran_reads_the_canceled_jobs_runners(jobs, answer):
    assert runner_service.never_ran(jobs) is answer


# --- the sweep, replayed on a moved run --------------------------------------

def test_a_moved_run_is_re_run_once_and_the_receipt_names_its_attempt():
    sweep = GateSweep(ci=ON_RUNS_ON, attempt=2, jobs={1: _waiting(), 2: _jobs()}).run()
    assert sweep.reruns == [("run", "rerun", str(RUN_ID), "--failed", "--repo", reconcile.REPO)]
    assert len(sweep.posted) == 1 and sweep.fixes == []
    receipt = sweep.posted[0][1]
    assert _act(receipt) == canceled_check.RERUN_ACT
    assert f"run {RUN_ID} attempt 2:" in receipt.split("\n")[0]
    now = _now().strftime("%Y-%m-%dT%H:%M:%SZ")
    # The next pass, before attempt 3 begins: nothing.
    waiting = GateSweep(ci=ON_RUNS_ON, attempt=2, jobs={1: _waiting(), 2: _jobs()},
                        notes=[(receipt, now)]).run()
    assert waiting.reruns == [] and waiting.posted == []
    # Attempt 3 canceled in line as well: told once, never re-run.
    after = GateSweep(ci=ON_RUNS_ON, attempt=3, notes=[(receipt, now)],
                      jobs={1: _waiting(), 2: _waiting(), 3: _waiting()}).run()
    assert after.reruns == [] and len(after.posted) == 1
    assert _act(after.posted[0][1]) == canceled_check.AGAIN_ACT


def test_a_moved_run_is_held_on_the_jobs_of_the_attempt_that_failed():
    sweep = GateSweep(ci=ON_STUDIO, attempt=2, jobs={1: _waiting(), 2: _jobs()}).run()
    assert sweep.reruns == [] and len(sweep.posted) == 1
    assert " held:" in sweep.posted[0][1].split("\n")[0]
    assert STUDIO_RUNNER in sweep.posted[0][1]


@pytest.mark.parametrize("jobs", [
    {2: _jobs()},                 # attempt 1's jobs could not be read
    {1: _jobs(), 2: _jobs()},     # attempt 1 ran
])
def test_an_earlier_attempt_that_ran_or_cannot_be_read_counts(jobs):
    sweep = GateSweep(ci=ON_RUNS_ON, attempt=2, jobs=jobs).run()
    assert sweep.reruns == [] and len(sweep.posted) == 1
    assert _act(sweep.posted[0][1]) == canceled_check.AGAIN_ACT


def test_a_run_re_run_after_a_job_failed_is_never_re_run_a_second_time():
    """Attempt 1: one job failed on a Mac and another was canceled in line. The
    medic re-ran it. Attempt 2 is canceled, so a person is told."""
    failed = {"id": 9003, "name": "backend", "conclusion": "failure",
              "runner_name": "bureau-mini-light-1", "runner_id": 4}
    sweep = GateSweep(ci=ON_RUNS_ON, attempt=2,
                      jobs={1: _waiting() + [failed], 2: _jobs()}).run()
    assert sweep.reruns == [] and len(sweep.posted) == 1
    assert _act(sweep.posted[0][1]) == canceled_check.AGAIN_ACT


def _summary_run(**summary) -> list:
    """agent-bureau run 50925569872, attempt 1 (2026-12-21): a shard canceled in
    line after 19 minutes, then the job that sums the shards up, which ran only
    because they were over, and failed because one was canceled. The machine's
    name is invented."""
    return [{"id": 9004, "name": "Console backend shard 11", "conclusion": "cancelled",
             "runner_name": "", "created_at": "2026-12-21T23:30:36Z",
             "completed_at": "2026-12-21T23:49:46Z"},
            {"id": 9005, "name": "Console backend (pytest)", "conclusion": "failure",
             "runner_name": "runs-on--i-1", "created_at": "2026-12-21T23:49:46Z",
             "completed_at": "2026-12-21T23:50:15Z", **summary}]


def test_a_summary_job_that_failed_for_the_canceled_one_is_no_failure():
    assert runner_service.never_ran(_summary_run()) is True
    sweep = GateSweep(ci=ON_RUNS_ON, attempt=2, jobs={1: _summary_run(), 2: _jobs()}).run()
    assert len(sweep.reruns) == 1 and _act(sweep.posted[0][1]) == canceled_check.RERUN_ACT


@pytest.mark.parametrize("jobs", [
    _summary_run(created_at="2026-12-21T23:49:45Z"),   # it had not waited on the shard
    _summary_run(created_at=None), _summary_run(created_at="soon"),
    _summary_run(conclusion="timed_out"),
    # A second canceled job was still in line when it began, or does not say when it ended.
    _summary_run() + [{**_summary_run()[0], "completed_at": "2026-12-21T23:55:00Z"}],
    _summary_run() + [{**_summary_run()[0], "completed_at": None}],
])
def test_any_other_failure_counts(jobs):
    assert runner_service.never_ran(jobs) is False


def test_the_acts_entry_for_a_re_run_names_the_later_attempt_too():
    root = Path(__file__).resolve().parents[1]
    acts = json.loads((root / "config" / "pipeline-acts.json").read_text(encoding="utf-8"))
    [entry] = [act for act in acts["acts"] if act["name"] == canceled_check.RERUN_ACT]
    assert "on its first attempt, so" not in entry["means"]
    assert "never got a runner" in entry["means"] and "DRE-12430" in entry["why"]


def test_an_attempt_read_only_in_part_counts(monkeypatch):
    sweep = GateSweep(ci=ON_RUNS_ON, attempt=2, jobs={1: _waiting(), 2: _jobs()})
    real = sweep.fake.__call__

    def short(*args):
        out = real(*args)
        if "/attempts/1/jobs" in " ".join(args):
            out = json.dumps({**json.loads(out), "total_count": 130})
        return out

    sweep.fake = short
    sweep.run()
    assert sweep.reruns == [] and _act(sweep.posted[0][1]) == canceled_check.AGAIN_ACT
