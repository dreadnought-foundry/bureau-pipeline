"""DRE-14271: the cleanup looks before it restarts a check.

Replays Helm's #168 on the evening of 2026-12-28 (Pacific), with GitHub's own
times. The automatic review (run 52416671081) was created at 4:25:14 PM; the
change's base branch changed at 4:28:10 PM, so the run carried a base that was
no longer the change's own. A review started by hand at 4:36:01 PM (run
52418189292, listed under `main`) was running when the cleanup restarted the
first one at 5:00:43 PM, and the two share one slot, so the running one was
canceled. The cleanup's proof was run 52412216274, a review of a draft: green,
and every step that reviews was skipped.

Run: python3 -m pytest tests/test_hygiene_looks_first.py -v
"""
from __future__ import annotations

import dataclasses
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_hygiene_prs_checks as base  # noqa: E402 — sets the import path

import hygiene  # noqa: E402
import hygiene_prs_checks as lane  # noqa: E402

reads = base.reads

HELM = "dreadnought-foundry/helm"
HEAD = "a370f624171b83ff2a6918cd77eb9eba807c9c3d"
BRANCH = "agent/DRE-13443-desk-copy-as-read"
RED, HAND, SKIPPED = 52416671081, 52418189292, 52412216274
WORKFLOW = 460859321
CREATED = "2026-12-29T00:25:14Z"
MOVED = "2026-12-29T00:28:10Z"
BY_HAND = "2026-12-29T00:36:01Z"
FAILED_STEP = "Fail if critic never really ran"
CHECKOUT = "Run actions/checkout"  # a step every review that works passes
OURS, ANOTHER = "QA Review #168", "QA Review #206"
NO_BASE = ("call / review\tRun actions/checkout\t2026-12-29T00:29:50Z fatal: couldn't find "
           "remote ref agent/DRE-13335-database-changes-joined\n")
TARGET = f"{HELM}#168"


def a_run(ident, *, status="completed", conclusion="success", head=HEAD,
          created=CREATED, started=None, attempt=1, title="QA Review"):
    # Helm's calling file gives its runs no title of their own: GitHub shows the
    # workflow's name, and no number.
    return {"id": ident, "status": status, "conclusion": conclusion, "head_sha": head,
            "workflow_id": WORKFLOW, "created_at": created, "display_title": title,
            "run_started_at": started or created, "run_attempt": attempt}


def jobs(ended, conclusion, step=FAILED_STEP):
    return json.dumps({"total_count": 1, "jobs": [{
        "name": "call / review", "conclusion": conclusion,
        "steps": [{"name": "Set up job", "conclusion": "success"},
                  {"name": step, "conclusion": ended}]}]})


def listing(*runs, total=None):
    return json.dumps({"total_count": len(runs) if total is None else total,
                       "workflow_runs": list(runs)})


def key(argv):
    return " ".join(argv)


BASE = "parts/DRE-13335-part-149"


def now_open(*, state="open", head=HEAD, base_ref=BASE):
    return json.dumps({"state": state, "head": {"sha": head}, "base": {"ref": base_ref}})


def world(*, log=NO_BASE, moved=MOVED + "\n", green_step="skipped", hand=(), at_head=(), red=None,
          step=FAILED_STEP):
    """The board at 5:00 PM: one open change, its first review red at `step`."""
    red = red or a_run(RED, conclusion="failure")
    green = a_run(SKIPPED, created="2026-12-28T23:54:04Z")
    listed = [{"databaseId": r["id"], "name": "QA Review", "conclusion": r["conclusion"],
               "headSha": HEAD} for r in (red, green)]
    pull = {"number": 168, "headRefName": BRANCH, "headRefOid": HEAD, "comments": [],
            "baseRefName": "parts/DRE-13335-part-149", "isDraft": False,
            "statusCheckRollup": [{
                "name": "call / review", "workflowName": "QA Review", "conclusion": "FAILURE",
                "detailsUrl": f"https://github.com/{HELM}/actions/runs/{RED}/job/1"}]}
    return {
        "lanes": {"In Review": [{"identifier": "DRE-13443", "state": {"name": "In Review"}}]},
        "prs": {HELM: [pull]},
        "gh": {
            base._cards(HELM, "DRE-13443"): "[]",
            key(lane.run_list_argv(HELM, BRANCH)): json.dumps(listed),
            key(lane.run_log_argv(HELM, RED)): log,
            reads.jobs(HELM, RED): jobs("failure", "failure", step),
            reads.jobs(HELM, SKIPPED): jobs(green_step, "success", step),
            reads.run(HELM, RED): json.dumps(red),
            reads.pull(HELM, 168): now_open(),
            reads.base(HELM, BASE): f"refs/heads/{BASE}\n",
            reads.moves(HELM, 168): moved,
            reads.at_head(HELM, WORKFLOW, HEAD): listing(red, green, *at_head),
            reads.by_hand(HELM, WORKFLOW): listing(*hand),
        },
    }


def by_hand(status="in_progress", conclusion=None, created=BY_HAND, title="QA Review"):
    # Listed under the default branch: its head is main's, never the change's.
    return a_run(HAND, status=status, conclusion=conclusion, created=created, title=title,
                 head="80d655194bb7b1cddc8dc5eadef86fb47489bf82")


def restarts(items):
    return [w.argv for a in base.actions(items) for w in a.writes if w.kind == "gh_rerun"]


def the_row(doc):
    items, *_ = base.run(doc)
    assert restarts(items) == []
    [row] = base.left(items, TARGET)
    return row


def test_this_evening_restarts_nothing():
    items, *_ = base.run(world(hand=[by_hand()]))
    assert base.actions(items) == []


class TestAGreenRunThatSkippedTheCheck:
    def test_it_proves_nothing(self):
        items, *_ = base.run(world(moved=""))
        assert base.actions(items) == []

    def test_a_good_review_does_not_prove_that_failure_either(self):
        """The step that failed is the review's own alarm: a review that worked
        skips it too (run 52422563187, that evening). So no green review proves
        this failure a fluke, only an outage in its log does."""
        doc = world(moved="")
        worked = json.loads(jobs("skipped", "success"))
        worked["jobs"][0]["steps"].append({"name": "Critic review", "conclusion": "success"})
        doc["gh"][reads.jobs(HELM, SKIPPED)] = json.dumps(worked)
        items, *_ = base.run(doc)
        assert base.actions(items) == []

    def test_a_green_run_that_passed_the_failed_step_still_does(self):
        items, *_ = base.run(world(moved="", step=CHECKOUT, green_step="success"))
        assert restarts(items) == [
            ("gh", "run", "rerun", str(RED), "--failed", "--repo", HELM)]

    def test_a_red_job_that_names_no_failed_step_is_not_proven_by_it(self):
        doc = world(moved="", step=CHECKOUT, green_step="success")
        doc["gh"][reads.jobs(HELM, RED)] = jobs("success", "failure", CHECKOUT)
        items, *_ = base.run(doc)
        assert base.actions(items) == []

    @pytest.mark.parametrize("run_id", [RED, SKIPPED])
    def test_a_jobs_list_cut_short_is_left_and_said(self, run_id):
        """The check's own job may stand on the next page."""
        doc = world(moved="", step=CHECKOUT, green_step="success")
        other = [{"name": f"part {n}", "conclusion": "success", "steps": []} for n in range(100)]
        doc["gh"][reads.jobs(HELM, run_id)] = json.dumps({"total_count": 101, "jobs": other})
        row = the_row(doc)
        assert row.why == f"could not read the jobs of run {run_id}"


class TestANewerAttempt:
    """Each with a log that proves an outage, so only the look can stop it."""

    @pytest.mark.parametrize("status", ["queued", "in_progress", "waiting", "pending"])
    def test_a_review_started_by_hand_that_has_not_ended_stops_it(self, status):
        row = the_row(world(log=base.UPSTREAM, moved="", hand=[by_hand(status)]))
        assert str(HAND) in row.why and "started by hand" in row.why

    @pytest.mark.parametrize("ended", ["success", "failure", "cancelled"])
    def test_a_newer_one_started_by_hand_for_this_change_that_ended_stops_it(self, ended):
        row = the_row(world(log=base.UPSTREAM, moved="",
                            hand=[by_hand("completed", ended, title=OURS)]))
        assert str(HAND) in row.why and "#168" in row.why

    @pytest.mark.parametrize("ended", ["success", "failure", "cancelled"])
    @pytest.mark.parametrize("title", ["QA Review", "QA Review #", "", None])
    def test_one_that_ended_and_names_no_change_stops_nothing(self, title, ended):
        """It can't be cut off, and it may have been for any change."""
        items, *_ = base.run(world(log=base.UPSTREAM, moved="",
                                   hand=[by_hand("completed", ended, title=title)]))
        assert len(restarts(items)) == 1

    @pytest.mark.parametrize("title", ["QA Review #", "", None, OURS])
    def test_one_that_runs_stops_it_unless_it_names_another_change(self, title):
        row = the_row(world(log=base.UPSTREAM, moved="", hand=[by_hand(title=title)]))
        assert str(HAND) in row.why

    @pytest.mark.parametrize("status,ended", [
        ("queued", None), ("in_progress", None), ("completed", "failure")])
    @pytest.mark.parametrize("title", [ANOTHER, "QA Review #1689", "QA Review #16"])
    def test_one_for_another_change_stops_nothing(self, title, status, ended):
        items, *_ = base.run(world(log=base.UPSTREAM, moved="",
                                   hand=[by_hand(status, ended, title=title)]))
        assert len(restarts(items)) == 1

    def test_one_for_another_change_does_not_hide_the_one_behind_it(self):
        items = [by_hand(title=ANOTHER), {**by_hand(title=OURS), "id": 99}]
        assert "run 99" in the_row(world(log=base.UPSTREAM, moved="", hand=items)).why

    def test_an_older_one_started_by_hand_that_ended_does_not(self):
        old = by_hand("completed", "success", created="2026-12-28T20:00:00Z")
        items, *_ = base.run(world(log=base.UPSTREAM, moved="", hand=[old]))
        assert len(restarts(items)) == 1

    def test_an_older_one_that_still_runs_stops_it(self):
        row = the_row(world(log=base.UPSTREAM, moved="",
                            hand=[by_hand(created="2026-12-28T20:00:00Z")]))
        assert str(HAND) in row.why

    @pytest.mark.parametrize("status,conclusion", [
        ("queued", None), ("in_progress", None), ("completed", "failure")])
    def test_a_newer_run_at_the_same_commit_stops_it(self, status, conclusion):
        newer = a_run(99, status=status, conclusion=conclusion, created=BY_HAND)
        row = the_row(world(log=base.UPSTREAM, moved="", at_head=[newer]))
        assert "run 99" in row.why

    def test_the_red_run_already_restarted_stops_it(self):
        again = a_run(RED, status="in_progress", conclusion=None, attempt=2, started=BY_HAND)
        row = the_row(world(log=base.UPSTREAM, moved="", red=again))
        assert str(RED) in row.why

    @pytest.mark.parametrize("status,conclusion,restarted", [
        ("completed", "success", 1), ("in_progress", None, 0), ("completed", "failure", 0)])
    def test_the_younger_green_run_that_is_the_proof_stops_nothing_unless_it_runs_again(
            self, status, conclusion, restarted):
        """The proof has ended, and nothing of it can be cut off. The merge step
        still counts an older red run of every check but the review's own, whose
        runs it leaves out (`merge_gate._counted`), so the red one is restarted."""
        doc = world(moved="", step=CHECKOUT, green_step="success")
        doc["gh"][reads.at_head(HELM, WORKFLOW, HEAD)] = listing(
            a_run(SKIPPED, status=status, conclusion=conclusion, created=BY_HAND))
        items, *_ = base.run(doc)
        assert len(restarts(items)) == restarted

    @pytest.mark.parametrize("later,restarted", [
        (("completed", "success"), 1), (("completed", "skipped"), 1),
        (("in_progress", None), 0), (("completed", "failure"), 0),
        (("completed", "cancelled"), 0)])
    def test_beside_a_proof_only_a_later_run_that_goes_or_failed_stops_it(self, later, restarted):
        """A second green run, or one GitHub skipped because only the text was
        edited, has ended and says nothing against the proof."""
        doc = world(moved="", step=CHECKOUT, green_step="success",
                    at_head=[a_run(99, status=later[0], conclusion=later[1], created=BY_HAND)])
        items, *_ = base.run(doc)
        assert len(restarts(items)) == restarted

    def test_a_skipped_run_stops_nothing_without_a_proof_either(self):
        skipped = a_run(99, conclusion="skipped", created=BY_HAND)
        items, *_ = base.run(world(log=base.UPSTREAM, moved="", at_head=[skipped]))
        assert len(restarts(items)) == 1

    @pytest.mark.parametrize("title", ["Fix the list of #206", "CI #206", "QA Review of #206"])
    def test_a_title_that_only_ends_in_a_number_names_no_change(self, title):
        """Only the workflow's own name and a number do."""
        row = the_row(world(log=base.UPSTREAM, moved="", hand=[by_hand(title=title)]))
        assert str(HAND) in row.why

    def test_a_younger_green_run_that_is_not_the_proof_stops_it(self):
        newer = a_run(99, created=BY_HAND)
        row = the_row(world(log=base.UPSTREAM, moved="", at_head=[newer]))
        assert "run 99" in row.why

    def test_nothing_newer_restarts_it(self):
        items, *_ = base.run(world(log=base.UPSTREAM, moved=""))
        assert len(restarts(items)) == 1


class TestABaseThatChanged:
    def test_a_run_older_than_the_change_of_base_is_not_restarted(self):
        row = the_row(world(log=base.UPSTREAM))
        assert "base branch changed" in row.why and str(RED) in row.why

    def test_a_change_of_base_before_the_run_stops_nothing(self):
        items, *_ = base.run(world(log=base.UPSTREAM, moved="2026-12-28T20:00:00Z\n"))
        assert len(restarts(items)) == 1

    def test_a_base_branch_that_is_gone_stops_it(self):
        doc = world(log=base.UPSTREAM, moved="")
        doc["gh"][reads.base(HELM, BASE)] = f"refs/heads/{BASE}-two\n"
        row = the_row(doc)
        assert BASE in row.why and "gone" in row.why

    @pytest.mark.parametrize("now", [{"state": "closed"}, {"head": "b" * 40}])
    def test_a_change_that_closed_or_moved_on_stops_it(self, now):
        doc = world(log=base.UPSTREAM, moved="")
        doc["gh"][reads.pull(HELM, 168)] = now_open(**now)
        assert "168" in the_row(doc).why


class TestWhatCannotBeRead:
    @pytest.mark.parametrize("read", ["own", "pull", "base", "head", "hand"])
    @pytest.mark.parametrize("answer", [RuntimeError("gh exited 1: HTTP 502"), "<html>", "{}"])
    def test_it_is_left_and_said(self, read, answer):
        doc = world(log=base.UPSTREAM, moved="")
        doc["gh"][{"own": reads.run(HELM, RED), "pull": reads.pull(HELM, 168),
                   "base": reads.moves(HELM, 168),
                   "head": reads.at_head(HELM, WORKFLOW, HEAD),
                   "hand": reads.by_hand(HELM, WORKFLOW)}[read]] = answer
        assert the_row(doc).why.startswith("could not read ")

    def _page_of_ended_runs(self, oldest):
        doc = world(log=base.UPSTREAM, moved="")
        page = [by_hand("completed", "success", created="2026-12-28T22:00:00Z")] * 99
        doc["gh"][reads.by_hand(HELM, WORKFLOW)] = listing(
            *page, by_hand("completed", "success", created=oldest), total=140)
        return doc

    def test_a_page_that_reaches_back_less_than_a_day_is_incomplete(self):
        """An older run that still runs could stand on the next page."""
        row = the_row(self._page_of_ended_runs("2026-12-28T21:00:00Z"))
        assert row.why.startswith("could not read ")

    def test_a_page_that_reaches_back_further_is_enough(self):
        items, *_ = base.run(self._page_of_ended_runs("2026-12-26T21:00:00Z"))
        assert len(restarts(items)) == 1


class TestTheLookRightBeforeTheRestart:
    """The cleanup plans every project first and acts afterwards. A review
    started in between is seen by a second look, just before the restart."""

    def _leg(self, monkeypatch, *, between):
        doc = world(log=base.UPSTREAM, moved="")
        _, ctx, gh, _ = base.build(doc)
        for repo in sorted(ctx.repos):
            gh.answers[key(hygiene.pr_list_argv(repo))] = json.dumps(doc["prs"].get(repo, []))
        sent: list = []
        monkeypatch.setattr(hygiene, "send", lambda write, ctx: sent.append(write.kind))
        plan = lane.plan

        class Lane:
            LANE = lane.LANE

            @staticmethod
            def plan(board, ctx):
                items = plan(board, ctx)
                between(gh.answers)
                return items

        monkeypatch.setattr(hygiene, "discover", lambda lane_dir=None: [Lane])
        return hygiene.run_leg({"lanes": doc["lanes"]}, ctx), sent

    def test_a_review_started_in_between_is_not_cut_off(self, monkeypatch):
        def start(answers):
            answers[reads.by_hand(HELM, WORKFLOW)] = listing(by_hand())

        ledger, sent = self._leg(monkeypatch, between=start)
        assert sent == [] and ledger["actions"] == []
        assert [str(HAND) in r["why"] for r in ledger["left"]] == [True]
        json.dumps(ledger)

    def test_a_second_look_that_cannot_be_made_restarts_nothing(self, monkeypatch):
        def fail(answers):
            answers[reads.by_hand(HELM, WORKFLOW)] = RuntimeError("HTTP 502")

        ledger, sent = self._leg(monkeypatch, between=fail)
        assert sent == []
        assert ledger["left"][0]["why"].startswith("could not read ")

    def test_another_restart_in_between_is_seen(self, monkeypatch):
        def again(answers):
            answers[reads.run(HELM, RED)] = json.dumps(
                a_run(RED, conclusion="failure", attempt=2, started=BY_HAND))

        ledger, sent = self._leg(monkeypatch, between=again)
        assert sent == [] and str(RED) in ledger["left"][0]["why"]

    @pytest.mark.parametrize("now,says", [
        ({"head": "b" * 40}, "moved on"), ({"state": "closed"}, "moved on"),
        ({"base_ref": "main"}, "base branch changed")])
    def test_a_push_while_it_looks_is_seen(self, monkeypatch, now, says):
        """The pull request is the last thing read, right before the restart:
        here it changes while the runs started by hand are being read."""
        def push(answers):
            def listed():
                answers[reads.pull(HELM, 168)] = now_open(**now)
                return listing()
            answers[reads.by_hand(HELM, WORKFLOW)] = listed

        ledger, sent = self._leg(monkeypatch, between=push)
        assert sent == [] and says in ledger["left"][0]["why"]

    def test_nothing_in_between_restarts_once(self, monkeypatch):
        ledger, sent = self._leg(monkeypatch, between=lambda answers: None)
        assert sent == ["gh_rerun", "gh_pr_comment"]
        assert [a["outcome"] for a in ledger["actions"]] == ["executed"]
        assert ledger["left"] == []


class TestTheLineThatCountsTheLooks:
    """A cleanup that can't look restarts nothing and stays green, so every run
    says in one line what its looks found."""

    TAKEN = {"owner": "dreadnought-foundry", "taken_at": "2026-12-29T01:00:43Z"}
    CANNOT = "WARNING: the cleanup can't look for dreadnought-foundry."

    def _ledger(self, *looks, actions=(), owner=TAKEN["owner"]):
        return {**self.TAKEN, "owner": owner,
                "actions": [{"lane": lane.LANE, "target": TARGET, "act": act, "cause": "c",
                             "evidence": [], "writes": [], "outcome": outcome}
                            for act, outcome in actions],
                "left": [{"lane": lane.LANE, "target": f"{HELM}#{n}", "why": "w",
                          "recommendation": "r", **({"look": look} if look else {})}
                         for n, look in enumerate(looks)]}

    def test_it_counts_each_outcome(self):
        rerun = "hygiene-check-rerun"
        ledger = self._ledger(
            hygiene.UNREAD, "newer run", hygiene.UNREAD, "base changed", None,
            actions=[(rerun, "executed"), (rerun, "failed"), ("hygiene-pr-close", "executed")])
        assert hygiene.restarts_line([ledger]) == (
            "Restarts: 6 looked at, 1 restarted, 5 not: 1 base changed, 1 failed, "
            "1 newer run, 2 couldn't be read.")

    def test_a_pass_with_nothing_to_look_at_says_so(self):
        assert hygiene.restarts_line([self._ledger(None)]) == "Restarts: nothing to look at."

    def test_it_warns_when_no_look_could_be_made(self):
        assert hygiene.restarts_line([self._ledger(hygiene.UNREAD, hygiene.UNREAD)]) == (
            f"{self.CANNOT} Restarts: 2 looked at, 0 restarted, 2 not: 2 couldn't be read.")

    def test_one_look_that_worked_ends_the_warning_for_its_own_owner_only(self):
        """Each owner is read with its own sign-in, so one that works says
        nothing about another."""
        assert not hygiene.restarts_line(
            [self._ledger(hygiene.UNREAD, "newer run")]).startswith("WARNING")
        works = self._ledger("newer run", owner="EveryBite")
        assert hygiene.restarts_line([self._ledger(hygiene.UNREAD), works]).startswith(
            f"{self.CANNOT} Restarts: 2 looked at")
        both = [self._ledger(hygiene.UNREAD), self._ledger(hygiene.UNREAD, owner="EveryBite")]
        assert "can't look for EveryBite, dreadnought-foundry." in hygiene.restarts_line(both)

    def test_a_second_owner_that_begins_to_fail_is_not_nothing_changed(self):
        def digest(look):
            return hygiene.render_summary([self._ledger(hygiene.UNREAD), self._ledger(
                look, owner="EveryBite")], base.NOW).split()[3]
        assert digest("newer run") != digest(hygiene.UNREAD)

    def test_a_log_that_could_not_be_read_is_never_nothing_to_look_at(self):
        assert hygiene.restarts_line([self._ledger(hygiene.LOG_UNREAD, None)]) == (
            "Restarts: none looked at, and 1 log couldn't be read.")
        assert hygiene.restarts_line(
            [self._ledger(hygiene.LOG_UNREAD, hygiene.LOG_UNREAD, "newer run")]) == (
            "Restarts: 1 looked at, 0 restarted, 1 not: 1 newer run. 2 logs couldn't be read.")

    def test_a_list_of_runs_that_cannot_be_read_is_a_look_that_could_not_be_made(self):
        doc = world(log=base.UPSTREAM, moved="")
        doc["gh"][key(lane.run_list_argv(HELM, BRANCH))] = RuntimeError("HTTP 403")
        assert the_row(doc).look == hygiene.UNREAD

    def test_the_summary_carries_it_for_all_owners_together(self):
        ledgers = [self._ledger(hygiene.UNREAD), self._ledger("newer run")]
        lines = hygiene.render_summary(ledgers, base.NOW).splitlines()
        assert lines.count(hygiene.restarts_line(ledgers)) == 1

    def test_a_pass_that_begins_to_fail_is_not_nothing_changed(self):
        """The summary is posted again only when its digest changes."""
        def digest(look):
            return hygiene.render_summary([self._ledger(look)], base.NOW).split()[3]
        assert digest("newer run") != digest(hygiene.UNREAD)
        assert digest("newer run") == digest("base changed") == digest(None)

    @pytest.mark.parametrize("doc,look", [
        (dict(moved="", hand=[by_hand()]), "newer run"), (dict(), "base changed"),
        (dict(moved=RuntimeError("HTTP 403")), "couldn't be read")])
    def test_the_lane_names_what_its_look_found(self, doc, look):
        assert the_row(world(log=base.UPSTREAM, **doc)).look == look

    def test_a_log_that_is_not_there_yet_is_no_look(self):
        """GitHub gives no log while a run still goes, and that says nothing
        about whether the cleanup may read the rest."""
        row = the_row(world(log=RuntimeError("logs will be available when it is complete")))
        assert row.why.startswith("could not read the log") and row.look == hygiene.LOG_UNREAD

    def test_the_run_prints_it(self, monkeypatch, tmp_path, capsys):
        ledger = self._ledger(hygiene.UNREAD)
        monkeypatch.setattr(hygiene, "run_leg", lambda board, ctx: ledger)
        monkeypatch.setattr(hygiene, "make_context", lambda *a, **k: None)
        board = tmp_path / "board.json"
        board.write_text("{}")
        assert hygiene.cmd_run(str(board), "o", str(tmp_path / "ledger.json"), False) == 0
        assert hygiene.restarts_line([ledger]) in capsys.readouterr().out.splitlines()

    def test_a_left_row_without_a_look_is_as_before(self):
        row = hygiene.Left(lane="Todo", target="DRE-1", why="w", recommendation="r")
        assert hygiene.left_row(row) == {
            "lane": "Todo", "target": "DRE-1", "why": "w", "recommendation": "r"}


def test_a_change_that_is_left_does_not_hide_another_checks_restart():
    """Two red checks: the first has a newer attempt, the second is a fluke."""
    doc = world(log=base.UPSTREAM, moved="", hand=[by_hand()])
    other = {"id": 77, "status": "completed", "conclusion": "failure", "head_sha": HEAD,
             "workflow_id": 5, "created_at": CREATED, "run_started_at": CREATED, "run_attempt": 1}
    doc["prs"][HELM][0]["statusCheckRollup"].append({
        "name": "tests", "workflowName": "CI", "conclusion": "FAILURE",
        "detailsUrl": f"https://github.com/{HELM}/actions/runs/77/job/1"})
    doc["gh"].update({
        key(lane.run_log_argv(HELM, 77)): base.UPSTREAM,
        reads.run(HELM, 77): json.dumps(other),
        reads.at_head(HELM, 5, HEAD): listing(other),
        reads.by_hand(HELM, 5): listing()})
    items, *_ = base.run(doc)
    assert [argv[3] for argv in restarts(items)] == ["77"]


def test_an_action_without_a_second_look_is_as_before():
    fields = {f.name: f.default for f in dataclasses.fields(hygiene.Action)}
    assert fields["still"] is None
