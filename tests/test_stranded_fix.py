"""A fix run that finishes after its pull request merged (DRE-4486).

THE RACE, and it has run four times:

  * **portico #611** ([DRE-4183](https://linear.app/dreadnoughtfoundry/issue/DRE-4183))
    merged 08:34:12Z by `agent-bureau-qa-bot`, 22 seconds after its own
    APPROVE; commit `9f1b7542` was pushed to the merged branch at 08:43:39Z,
    **nine minutes later**. That fix is on `origin`, reviewed and measured,
    and on no path to `main` — the live bug it was meant to fix is now
    [DRE-4460](https://linear.app/dreadnoughtfoundry/issue/DRE-4460): every
    photo portal's sign-in page draws two stacked veils on a phone.
  * **portico #351** ([DRE-2637](https://linear.app/dreadnoughtfoundry/issue/DRE-2637))
    merged 18:55:47Z, `72964abd` pushed at 19:00:04Z — **four minutes**.
    Harmless only by luck: later work redid the same fix.
  * **[DRE-2227](https://linear.app/dreadnoughtfoundry/issue/DRE-2227)**,
    recovered as [DRE-2989](https://linear.app/dreadnoughtfoundry/issue/DRE-2989)
    — *"stranded on its branch, and the card reads Done"*.
  * **[DRE-2591](https://linear.app/dreadnoughtfoundry/issue/DRE-2591)** —
    *"stranded a better version on a dead branch"*.

Each earlier occurrence was handled as a RECOVERY. None filed the
PREVENTION, which is why it recurred — so these tests pin the prevention,
in the three places the CEO's signed answer of 2026-09-21 put it:

  1. **The gate does not merge while a fix run is live for the pull
     request.** `merge_gate.evaluate_fix_lane` — condition F, between the
     verifier and the draft check. This is the half that closes the race;
     everything below is the belt to its braces.
  2. **A fix run that finds its pull request already merged does not push
     to that branch.** `stranded_fix.push_decision`, driven from a git
     `pre-push` hook agent-fix.yml installs into the PR checkout.
  3. **A merged pull request whose head branch carries commits dated after
     the merge is reported once, naming them.** `stranded_fix.detect`,
     swept by `reconcile.flag_stranded_fixes`.

The mutation check each rule owes: revert the rule and the test goes red.
`test_the_race_merges_today_without_condition_f` is that check written out
rather than promised — it drives the same inputs with the lane record
withheld (the pre-DRE-4486 caller) and asserts today's gate merges.
"""

from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/portico")
os.environ.setdefault("REPO_SLUG", "portico")
os.environ.setdefault("GH_TOKEN", "x")

import merge_gate  # noqa: E402
import stranded_fix as sf  # noqa: E402
import step_shell  # noqa: E402

MODULE = ROOT / "scripts" / "stranded_fix.py"
MERGE_GATE_YML = ROOT / ".github" / "workflows" / "merge-gate.yml"
AGENT_FIX_YML = ROOT / ".github" / "workflows" / "agent-fix.yml"
RECONCILE = ROOT / "scripts" / "reconcile.py"
ADR = ROOT / "architecture" / "decisions" / "adr-stranded-fix-after-merge.md"

HEAD = "9f1b7542" + "0" * 32
QA = "agent-bureau-qa-bot[bot]"

MERGED_AT = "2026-08-11T08:34:12Z"
PUSHED_AT = "2026-08-11T08:43:39Z"


# --------------------------------------------------------------------------- #
# helpers — the payload shapes the callers actually hand these functions       #
# --------------------------------------------------------------------------- #


def approve(sha: str = HEAD) -> dict:
    return {"user": {"login": QA},
            "body": f"🔎 QA Critic — VERDICT: APPROVE @{sha}"}


def green_checks() -> list:
    return [{"name": "unit", "status": "completed", "conclusion": "success"}]


def lane_payload(**kw) -> dict:
    """The record merge-gate.yml writes with `stranded_fix.py lane`."""
    payload = {"readable": True, "runs": []}
    payload.update(kw)
    return payload


def run(run_id: int, status: str, *jobs: str) -> dict:
    return {"id": run_id, "status": status, "jobs": list(jobs)}


def commit(sha: str, date: str, message: str = "fix(DRE-4183): address review findings (attempt 1)") -> dict:
    return {"sha": sha,
            "commit": {"message": message, "committer": {"date": date}}}


def merged_pr(number: int = 611) -> dict:
    return {
        "number": number,
        "headRefName": "agent/DRE-4183-auth-gate-veil",
        "baseRefName": "main",
        "mergedAt": MERGED_AT,
        "url": f"https://github.com/dreadnought-foundry/portico/pull/{number}",
    }


# --------------------------------------------------------------------------- #
# 1. the gate: condition F                                                     #
# --------------------------------------------------------------------------- #


class GateRefusesWhileAFixRunIsLive(unittest.TestCase):
    """The diagnosis, run as a test: the merge gate asked every question about
    the head and never asked whether a fix run was still working on it."""

    def gate(self, **kw):
        base = dict(
            head_sha=HEAD,
            qa_login=QA,
            check_runs=green_checks(),
            comments=[approve()],
            pr_number=611,
        )
        base.update(kw)
        return merge_gate.decide(**base)

    def test_the_race_merges_today_without_condition_f(self):
        """THE MUTATION CHECK. Withhold the lane record — every caller that
        never passes it — and the gate merges exactly as it did on the
        morning of portico #611. If this ever stops merging, the test below
        is proving something other than condition F."""
        self.assertEqual(self.gate().action, "merge")

    def test_a_fix_run_in_flight_for_this_pr_blocks_the_merge(self):
        lane = sf.read_lane(lane_payload(
            runs=[run(33231413617, "in_progress", "fix PR #611")]))
        decision = self.gate(fix_lane=lane)
        self.assertEqual(decision.action, "wait")
        self.assertIn("33231413617", decision.reason)
        self.assertIn("#611", decision.reason)

    def test_a_queued_fix_run_for_this_pr_blocks_the_merge(self):
        """Queued counts. The DRE-2810 grouping leaves a verdict trigger
        PENDING behind a running one — it has not pushed yet, which is the
        whole hazard."""
        lane = sf.read_lane(lane_payload(
            runs=[run(1, "queued", "fix PR #611")]))
        self.assertEqual(self.gate(fix_lane=lane).action, "wait")

    def test_a_fix_run_on_another_pr_does_not_block_this_one(self):
        """No starvation. The fix lane serialises per pull request; a run on
        #612 says nothing about #611 (the DRE-2908 reading)."""
        lane = sf.read_lane(lane_payload(
            runs=[run(2, "in_progress", "fix PR #612")]))
        self.assertEqual(self.gate(fix_lane=lane).action, "merge")

    def test_an_unattributed_in_flight_run_blocks_the_merge(self):
        """GitHub lists ZERO jobs for a run cancelled or pending on its
        concurrency group, and a repo on a release tag older than DRE-2908
        names its job without the number. Unattributed is "could be any PR",
        never "not this one" — so it waits, and the reason says why."""
        lane = sf.read_lane(lane_payload(runs=[run(3, "queued")]))
        decision = self.gate(fix_lane=lane)
        self.assertEqual(decision.action, "wait")
        self.assertIn("unattributed", decision.reason.lower())

    def test_a_completed_fix_run_blocks_nothing(self):
        lane = sf.read_lane(lane_payload(
            runs=[run(4, "completed", "fix PR #611")]))
        self.assertEqual(self.gate(fix_lane=lane).action, "merge")

    def test_an_unreadable_lane_record_waits(self):
        """Fail closed, the direction every other record in this gate takes:
        a blip that read as "no fix run" is precisely the failure."""
        lane = sf.read_lane({"readable": False, "detail": "HTTP 403"})
        decision = self.gate(fix_lane=lane)
        self.assertEqual(decision.action, "wait")
        self.assertIn("could not", decision.reason.lower())

    def test_the_refusal_needs_the_pr_number_to_be_exact(self):
        """Without a PR number nothing can be attributed, so every in-flight
        run is unattributed and the gate waits — never merges."""
        lane = sf.read_lane(lane_payload(
            runs=[run(5, "in_progress", "fix PR #612")]))
        self.assertEqual(self.gate(fix_lane=lane, pr_number=None).action, "wait")

    def test_condition_f_runs_before_the_draft_note(self):
        """Condition 4's note claims "everything else is green, so marking it
        ready is all that is left". With a fix run in flight that is false,
        and the gate must not post it."""
        lane = sf.read_lane(lane_payload(
            runs=[run(6, "in_progress", "fix PR #611")]))
        self.assertEqual(self.gate(fix_lane=lane, is_draft=True).action, "wait")

    def test_a_conflicted_branch_still_reaches_the_fix_agent(self):
        """Condition 0 keeps its position: a live fix run must not stop the
        conflict route, or a DIRTY pull request with a queued fix run has
        nothing left that can move it."""
        lane = sf.read_lane(lane_payload(
            runs=[run(7, "queued", "fix PR #611")]))
        self.assertEqual(
            self.gate(fix_lane=lane, merge_state="DIRTY").action, "conflict")

    def test_a_standing_request_changes_still_holds(self):
        """`hold` is the more informative answer and it comes first — the
        fix run in flight is the one working that very verdict."""
        lane = sf.read_lane(lane_payload(
            runs=[run(8, "in_progress", "fix PR #611")]))
        comments = [{"user": {"login": QA},
                     "body": f"🔎 QA Critic — VERDICT: REQUEST_CHANGES @{HEAD}"}]
        self.assertEqual(
            self.gate(fix_lane=lane, comments=comments).action, "hold")


class LaneRecordReading(unittest.TestCase):
    def test_an_absent_record_is_no_lane_at_all(self):
        """`None` is the pre-DRE-4486 caller and must gate nothing."""
        self.assertIsNone(merge_gate.evaluate_fix_lane(None, 611))

    def test_a_shapeless_payload_reads_as_unreadable(self):
        for payload in ([], "nope", {"runs": "nope"}, {"readable": True}):
            with self.subTest(payload=payload):
                self.assertFalse(sf.read_lane(payload).readable)

    def test_statuses_github_uses_for_not_finished_yet(self):
        for status in ("queued", "in_progress", "requested", "waiting", "pending"):
            with self.subTest(status=status):
                lane = sf.read_lane(lane_payload(
                    runs=[run(9, status, "fix PR #611")]))
                self.assertIn(611, lane.by_pr)

    def test_the_pr_number_comes_from_the_job_name_one_reader(self):
        """`fix_concurrency.JOB_PR_PREFIX` is the producer's own expression.
        Read through that module, never re-derived here (DRE-2908)."""
        import fix_concurrency

        lane = sf.read_lane(lane_payload(
            runs=[run(10, "queued", f"{fix_concurrency.JOB_PR_PREFIX}611")]))
        self.assertEqual(lane.by_pr[611], 10)


# --------------------------------------------------------------------------- #
# DRE-4845: the run-name attributes a run GitHub lists no job for yet.         #
# Live on Portico, 2026-09-24: #697, #702, #703 and #708 sat approved, CLEAN   #
# and green for over an hour, because one queued workflow_dispatch fix run —   #
# for #713 — had no resolved job name, read as "could be any pull request",    #
# and held every one of them (gate run 36095010658).                           #
# --------------------------------------------------------------------------- #


def titled(run_id: int, status: str, display_title: str, *jobs: str) -> dict:
    return {"id": run_id, "status": status, "display_title": display_title,
            "jobs": list(jobs)}


class TheRunNameAttributesTheRun(unittest.TestCase):

    def gate(self, lane, pr_number=708):
        return merge_gate.decide(
            head_sha=HEAD, qa_login=QA, check_runs=green_checks(),
            comments=[approve()], fix_lane=lane, pr_number=pr_number,
        )

    def test_a_queued_dispatch_fix_for_713_does_not_hold_708(self):
        """THE PORTICO EVENING. A queued workflow_dispatch run lists no jobs;
        its run-name is the only thing that says which PR it is fixing."""
        lane = sf.read_lane(lane_payload(
            runs=[titled(36094354579, "queued", "Agent Fix #713")]))
        self.assertEqual(self.gate(lane).action, "merge")
        self.assertEqual(lane.by_pr, {713: 36094354579})
        self.assertEqual(lane.unattributed, ())

    def test_a_run_named_for_708_holds_708(self):
        lane = sf.read_lane(lane_payload(
            runs=[titled(36095868349, "pending", "Agent Fix #708")]))
        decision = self.gate(lane)
        self.assertEqual(decision.action, "wait")
        self.assertIn("36095868349", decision.reason)
        self.assertIn("#708", decision.reason)

    def test_the_run_name_wins_over_the_job_name(self):
        """Both are written from the same expression; if they ever disagree
        the run-name, resolved at creation, is the one read."""
        lane = sf.read_lane(lane_payload(
            runs=[titled(1, "in_progress", "Agent Fix #713", "call / fix PR #708")]))
        self.assertEqual(lane.by_pr, {713: 1})

    def test_a_title_that_names_no_pr_still_holds_every_pr(self):
        """DRE-4486 unchanged for the unattributable case: a stub without the
        run-name (the bare "Agent Fix" of a dispatch, or a PR title on an
        issue_comment run) and no readable job name waits."""
        for title in ("Agent Fix", "feat(DRE-4702): the gallery grid",
                      "Agent Fix #", ""):
            with self.subTest(title=title):
                lane = sf.read_lane(lane_payload(
                    runs=[titled(36095204333, "queued", title)]))
                decision = self.gate(lane)
                self.assertEqual(decision.action, "wait")
                self.assertIn("unattributed", decision.reason.lower())

    def test_a_title_that_names_no_pr_falls_back_to_the_job_name(self):
        """Until a repo's stub carries the run-name, nothing changes for it."""
        lane = sf.read_lane(lane_payload(
            runs=[titled(2, "in_progress", "Agent Fix", "call / fix PR #713")]))
        self.assertEqual(lane.by_pr, {713: 2})
        self.assertEqual(self.gate(lane).action, "merge")

    def test_the_run_name_is_read_through_the_one_parser(self):
        """The written-out mutation check: blind the one parser and the
        Portico run falls back to unattributed and holds #708 again —
        so the test above is proving the run-name branch, nothing else."""
        import fix_concurrency

        with mock.patch.object(fix_concurrency, "pr_of_run_name",
                               return_value=None):
            lane = sf.read_lane(lane_payload(
                runs=[titled(36094354579, "queued", "Agent Fix #713")]))
        self.assertEqual(self.gate(lane).action, "wait")


class GateCliThreadsTheRecord(unittest.TestCase):
    def _files(self, tmp: Path, lane: dict) -> list:
        (tmp / "checks.json").write_text(json.dumps({"check_runs": green_checks()}))
        (tmp / "comments.json").write_text(json.dumps([approve()]))
        (tmp / "runs.json").write_text(json.dumps({"workflow_runs": []}))
        (tmp / "compare.json").write_text(json.dumps({}))
        (tmp / "lane.json").write_text(json.dumps(lane))
        return [
            "--head-sha", HEAD, "--qa-login", QA,
            "--check-runs-file", str(tmp / "checks.json"),
            "--comments-file", str(tmp / "comments.json"),
            "--workflow-runs-file", str(tmp / "runs.json"),
            "--compare-file", str(tmp / "compare.json"),
            "--fix-lane-file", str(tmp / "lane.json"),
            "--pr-number", "611",
        ]

    def test_cli_waits_on_a_live_fix_run(self):
        import contextlib
        import io
        import tempfile

        with tempfile.TemporaryDirectory() as d:
            argv = self._files(Path(d), lane_payload(
                runs=[run(11, "in_progress", "fix PR #611")]))
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(merge_gate.main(argv), 0)
            self.assertIn("decision=wait", out.getvalue())

    def test_cli_merges_with_an_idle_lane(self):
        import contextlib
        import io
        import tempfile

        with tempfile.TemporaryDirectory() as d:
            argv = self._files(Path(d), lane_payload())
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(merge_gate.main(argv), 0)
            self.assertIn("decision=merge", out.getvalue())

    def test_an_unreadable_lane_file_is_not_an_idle_lane(self):
        """A file the workflow never wrote must not read as "nothing is
        running" — that is the fail-open direction this card closes."""
        import contextlib
        import io
        import tempfile

        with tempfile.TemporaryDirectory() as d:
            argv = self._files(Path(d), lane_payload())
            argv[argv.index("--fix-lane-file") + 1] = str(Path(d) / "absent.json")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(merge_gate.main(argv), 0)
            self.assertIn("decision=wait", out.getvalue())


# --------------------------------------------------------------------------- #
# 2. the fix run: it does not push onto a merged branch                        #
# --------------------------------------------------------------------------- #


class PushDecision(unittest.TestCase):
    def test_a_merged_pull_request_refuses_the_push(self):
        action, reason = sf.push_decision({"state": "MERGED", "mergedAt": MERGED_AT})
        self.assertEqual(action, sf.REFUSE)
        self.assertIn("merged", reason.lower())

    def test_an_open_pull_request_pushes(self):
        action, _ = sf.push_decision({"state": "OPEN", "mergedAt": None})
        self.assertEqual(action, sf.PUSH)

    def test_a_closed_unmerged_pull_request_pushes(self):
        """Narrow on purpose: a closed pull request can be reopened, and the
        CEO's answer names the merged case. Widening it would refuse pushes
        nothing is wrong with."""
        action, _ = sf.push_decision({"state": "CLOSED", "mergedAt": None})
        self.assertEqual(action, sf.PUSH)

    def test_an_unreadable_record_allows_the_push_and_says_so(self):
        """FAIL OPEN, deliberately and uniquely in this card: this runs in a
        git hook on every push of every fix run, and a hook that refused on
        an API blip would break the loop it is protecting. The gate above is
        the rule; this is the belt, and the detector below is the net."""
        action, reason = sf.push_decision(None)
        self.assertEqual(action, sf.UNPROVEN)
        self.assertIn("could not", reason.lower())

    def test_the_hook_exits_non_zero_only_on_refuse(self):
        self.assertEqual(sf.hook_status(sf.REFUSE), 1)
        self.assertEqual(sf.hook_status(sf.PUSH), 0)
        self.assertEqual(sf.hook_status(sf.UNPROVEN), 0)


class AgentFixInstallsTheGuard(unittest.TestCase):
    def setUp(self):
        self.doc = yaml.safe_load(step_shell.workflow_source(AGENT_FIX_YML))
        self.steps = self.doc["jobs"]["fix"]["steps"]

    def _step(self, name: str) -> dict:
        for step in self.steps:
            if step.get("name") == name:
                return step
        self.fail(f"agent-fix.yml has no step named {name!r}")

    def test_the_pre_push_hook_is_installed(self):
        step = self._step("Refuse a push onto a merged pull request")
        self.assertIn("pre-push", step_shell.step_shell(step))
        self.assertIn("stranded_fix.py", step_shell.step_shell(step))

    def test_it_is_installed_before_the_agent_runs(self):
        names = [s.get("name") for s in self.steps]
        self.assertLess(
            names.index("Refuse a push onto a merged pull request"),
            names.index("Fix"),
            "the hook must exist before the agent can push through it",
        )

    def test_it_is_installed_after_the_pr_checkout(self):
        names = [s.get("name") for s in self.steps]
        self.assertGreater(
            names.index("Refuse a push onto a merged pull request"),
            names.index("Checkout PR branch"),
            "a hook written before the checkout is overwritten by it",
        )

    def test_the_report_step_routes_a_stranded_fix_onward(self):
        report = self._step("Report")
        self.assertIn("stranded_fix.py", step_shell.step_shell(report))
        self.assertIn("route", step_shell.step_shell(report))


# --------------------------------------------------------------------------- #
# 3. the detector: a merged branch that carries commits dated after the merge  #
# --------------------------------------------------------------------------- #


class Detector(unittest.TestCase):
    def compare(self, *commits, ahead=None) -> dict:
        return {"ahead_by": len(commits) if ahead is None else ahead,
                "commits": list(commits)}

    def test_portico_611_is_detected(self):
        """The live case, with its real timestamps."""
        found = sf.detect(merged_pr(611),
                          self.compare(commit("9f1b7542" + "0" * 32, PUSHED_AT)))
        self.assertIsNotNone(found)
        self.assertEqual(found.pr, 611)
        self.assertEqual([c["sha"] for c in found.commits],
                         ["9f1b7542" + "0" * 32])

    def test_portico_351_is_detected(self):
        found = sf.detect(
            {"number": 351, "headRefName": "agent/DRE-2637-submit-lock",
             "baseRefName": "main", "mergedAt": "2026-07-04T18:55:47Z",
             "url": "https://github.com/dreadnought-foundry/portico/pull/351"},
            self.compare(commit("72964abd" + "0" * 32, "2026-07-04T19:00:04Z")),
        )
        self.assertIsNotNone(found)
        self.assertEqual(found.pr, 351)

    def test_an_unmerged_pull_request_is_not_this_class(self):
        pr = merged_pr()
        pr["mergedAt"] = None
        self.assertIsNone(sf.detect(pr, self.compare(commit("a" * 40, PUSHED_AT))))

    def test_a_branch_level_with_its_base_is_nothing(self):
        self.assertIsNone(sf.detect(merged_pr(), self.compare(ahead=0)))

    def test_commits_that_predate_the_merge_are_not_orphans(self):
        """The ordinary un-deleted branch of a SQUASHED merge is ahead of its
        base forever and nothing is wrong with it. Only a commit dated after
        the merge can have been pushed after it."""
        self.assertIsNone(sf.detect(
            merged_pr(),
            self.compare(commit("a" * 40, "2026-08-11T08:00:00Z")),
        ))

    def test_only_the_commits_after_the_merge_are_named(self):
        found = sf.detect(merged_pr(), self.compare(
            commit("a" * 40, "2026-08-11T08:00:00Z"),
            commit("9f1b7542" + "0" * 32, PUSHED_AT),
        ))
        self.assertEqual([c["sha"] for c in found.commits],
                         ["9f1b7542" + "0" * 32])

    def test_an_unreadable_compare_says_nothing(self):
        for payload in (None, {}, "nope", {"ahead_by": "many"}):
            with self.subTest(payload=payload):
                self.assertIsNone(sf.detect(merged_pr(), payload))

    def test_a_commit_with_no_date_is_never_an_orphan(self):
        """Unreadable is not evidence. A branch alarmed on a missing field
        would alarm on every one of them."""
        self.assertIsNone(sf.detect(
            merged_pr(),
            {"ahead_by": 1, "commits": [{"sha": "a" * 40, "commit": {}}]},
        ))

    def test_orphaned_is_exact_about_the_boundary(self):
        """A commit at the merge instant is IN the merge, not after it."""
        self.assertEqual(
            sf.orphaned([commit("a" * 40, MERGED_AT)], MERGED_AT), [])


class TheCardTheReportFiles(unittest.TestCase):
    def found(self):
        return sf.detect(merged_pr(611), {
            "ahead_by": 1,
            "commits": [commit("9f1b7542" + "0" * 32, PUSHED_AT)],
        })

    def test_the_title_is_stable_per_branch(self):
        title = sf.card_title("portico", "agent/DRE-4183-auth-gate-veil")
        self.assertEqual(title,
                         sf.card_title("portico", "agent/DRE-4183-auth-gate-veil"))
        self.assertIn("agent/DRE-4183-auth-gate-veil", title)

    def test_the_title_is_prefixed_with_the_repo_slug(self):
        """standards/card-quality.md: a `<slug>: …` title and the `repo:`
        label are one fact written twice, and the planner seams refuse the
        disagreement."""
        self.assertTrue(sf.card_title("portico", "b").startswith("portico: "))

    def test_two_branches_get_two_cards(self):
        self.assertNotEqual(sf.card_title("portico", "agent/DRE-1-a"),
                            sf.card_title("portico", "agent/DRE-2-b"))

    def test_the_body_names_the_orphaned_commits(self):
        body = sf.card_body(repo="dreadnought-foundry/portico",
                            stranded=self.found(), card="DRE-4183", pushed=True)
        self.assertIn("9f1b7542", body)
        self.assertIn("agent/DRE-4183-auth-gate-veil", body)
        self.assertIn("#611", body)
        self.assertIn(MERGED_AT, body)

    def test_the_body_carries_acceptance_criteria(self):
        """`linear_ops.py oneoff` runs the card through validate_card.py."""
        body = sf.card_body(repo="dreadnought-foundry/portico",
                            stranded=self.found(), card="DRE-4183", pushed=True)
        self.assertIn("## Acceptance criteria", body)
        self.assertIn("- [ ]", body)

    def test_the_body_says_whether_the_work_reached_origin(self):
        on_origin = sf.card_body(repo="dreadnought-foundry/portico",
                                 stranded=self.found(), card="DRE-4183",
                                 pushed=True)
        refused = sf.card_body(repo="dreadnought-foundry/portico",
                               stranded=self.found(), card="DRE-4183",
                               pushed=False)
        self.assertNotEqual(on_origin, refused)
        self.assertIn("origin", on_origin)

    def test_the_body_carries_no_verdict_marker(self):
        """standards/untrusted-content.md — verdict-shaped text is an
        approval credential and only the critic writes one."""
        body = sf.card_body(repo="dreadnought-foundry/portico",
                            stranded=self.found(), card="DRE-4183", pushed=True)
        for marker in ("VERDICT:", "QA Critic", "QA Verifier"):
            self.assertNotIn(marker, body)

    def test_the_slug_comes_from_the_repo_map(self):
        self.assertEqual(sf.slug_for_repo("dreadnought-foundry/portico"), "portico")
        self.assertEqual(
            sf.slug_for_repo("dreadnought-foundry/bureau-pipeline"), "bureau-pipeline")
        self.assertIsNone(sf.slug_for_repo("someone/else"))


class TheSweepReportsItOnce(unittest.TestCase):
    """AC3 run rather than asserted: the sweep files ONE card for a stranded
    branch, and the second sweep — fifteen minutes later, same finding —
    files nothing."""

    BRANCH = "agent/DRE-4183-auth-gate-veil"

    def sweep(self, *, existing=None, parked=False, branch_exists=True,
              commit_date=PUSHED_AT, legacy=False):
        import reconcile

        pr = {"number": 611, "headRefName": self.BRANCH, "baseRefName": "main",
              "mergedAt": MERGED_AT,
              "url": "https://github.com/dreadnought-foundry/portico/pull/611"}
        compare = json.dumps({
            "ahead_by": 1,
            "commits": [commit("9f1b7542" + "0" * 32, commit_date)],
        })
        filed = []
        parked_comment = (
            ["🧭 routing-verdict: PARKED — deliberately not built"]
            if parked else []
        )
        # The card already filed for this finding, as the tally's search
        # reads it back (DRE-8635): same title, same occurrence. A `legacy`
        # card was filed before the tally, from `card_body` alone, so it
        # carries the commits but no `Occurrence:` line.
        legacy_body = sf.card_body(
            repo="dreadnought-foundry/portico",
            stranded=sf.Stranded(611, self.BRANCH, "main", MERGED_AT,
                                 (commit("9f1b7542" + "0" * 32, commit_date),),
                                 pr["url"]),
            card="DRE-4183", pushed=True)
        self.posted = []
        earlier = [{
            "identifier": existing,
            "title": sf.card_title("portico", self.BRANCH),
            "description": (legacy_body if legacy
                            else f"Occurrence: {self.BRANCH}@9f1b7542"),
            "state": "Planning", "createdAt": "2026-08-11T09:00:00.000Z",
            "completedAt": "",
        }] if existing else []
        with mock.patch.multiple(
            reconcile,
            REPO="dreadnought-foundry/portico",
            merged_prs=mock.MagicMock(return_value=[pr]),
            card_branches=mock.MagicMock(return_value=(
                [{"name": self.BRANCH, "sha": "a" * 40}] if branch_exists else [])),
            gh=mock.MagicMock(return_value=compare),
        ), mock.patch.object(
            reconcile.linear_ops, "repo_cards_by_title_prefix",
            return_value=earlier,
        ), mock.patch.object(
            reconcile.linear_ops, "comment_records", return_value=[],
        ), mock.patch.object(
            reconcile.linear_ops, "cmd_comment",
            side_effect=lambda card, body, *a: self.posted.append((card, body)),
        ), mock.patch.object(
            reconcile.linear_ops, "comment_bodies", return_value=parked_comment,
        ), mock.patch.object(
            reconcile.linear_ops, "cmd_oneoff",
            side_effect=lambda title, path, *a: filed.append(
                (title, Path(path).read_text(), a)),
        ):
            reconcile.flag_stranded_fixes()
        return filed

    def test_a_stranded_fix_files_one_card_naming_the_commits(self):
        filed = self.sweep()
        self.assertEqual(len(filed), 1)
        title, body, flags = filed[0]
        self.assertIn(self.BRANCH, title)
        self.assertIn("9f1b7542", body)
        self.assertIn("repo:portico", flags)
        self.assertIn("agent:engineer", flags)

    def test_the_next_sweep_files_nothing(self):
        """`once` is the criterion. The idempotency key is the card title,
        which is keyed on the branch — so a SECOND branch that strands the
        same way still speaks."""
        self.assertEqual(self.sweep(existing="DRE-9999"), [])
        self.assertEqual(self.posted, [], "a repeat finding posts no count")

    def test_the_next_sweep_over_a_card_filed_before_the_tally_posts_nothing(self):
        """DRE-8635: a card filed by `card_body` alone, open on the board when
        the tally shipped, already lists these commits — the sweep files
        nothing and adds no count to it."""
        self.assertEqual(self.sweep(existing="DRE-9999", legacy=True), [])
        self.assertEqual(self.posted, [], "a repeat finding posts no count")

    def test_a_deleted_branch_is_the_healthy_outcome(self):
        self.assertEqual(self.sweep(branch_exists=False), [])

    def test_a_branch_whose_commits_predate_the_merge_is_not_reported(self):
        self.assertEqual(self.sweep(commit_date="2026-08-11T08:00:00Z"), [])

    def test_a_parked_card_is_never_reported(self):
        self.assertEqual(self.sweep(parked=True), [])


class ReconcileSweepsForIt(unittest.TestCase):
    def test_the_sweep_is_registered_as_a_backstop(self):
        """Defined is not enough — an unregistered sweep never runs, which is
        the silence this whole card is about."""
        source = RECONCILE.read_text()
        self.assertIn("def flag_stranded_fixes(", source)
        # The backstop tuple is the one `flag_unlanded_work` is registered in.
        tail = source.split("            flag_unlanded_work,\n", 1)[1]
        registered = tail.split("            fix_approved_but_red,", 1)[0]
        self.assertIn("            flag_stranded_fixes,\n", registered)

    def test_the_sweep_files_the_card_through_the_one_composer(self):
        source = RECONCILE.read_text()
        self.assertIn("stranded_fix", source)


# --------------------------------------------------------------------------- #
# the record: this is a CLASS, not an incident                                 #
# --------------------------------------------------------------------------- #


class TheFourOccurrencesAreNamed(unittest.TestCase):
    """AC5. A reader who meets this code in six months has to be able to see
    that it was written against four events, not one — or the next recovery
    is filed as another incident and the prevention is written again."""

    OCCURRENCES = ("DRE-4183", "DRE-2637", "DRE-2227", "DRE-2591")

    def test_the_module_names_all_four(self):
        source = MODULE.read_text()
        for card in self.OCCURRENCES:
            with self.subTest(card=card):
                self.assertIn(card, source)

    def test_the_adr_names_all_four(self):
        source = ADR.read_text()
        for card in self.OCCURRENCES:
            with self.subTest(card=card):
                self.assertIn(card, source)

    def test_the_adr_records_the_diagnosis(self):
        """The card's first criterion: WHICH event let the pull request merge
        while its fix run was live — written down, and where it could not be
        established, said so."""
        source = ADR.read_text().lower()
        self.assertIn("diagnosis", source)
        self.assertIn("portico", source)

    def test_the_gate_condition_cites_the_card(self):
        self.assertIn("DRE-4486", (ROOT / "scripts" / "merge_gate.py").read_text())


if __name__ == "__main__":
    unittest.main()


# --------------------------------------------------------------------------- #
# DRE-4583: a fix stub absent BY DESIGN is an idle lane, never an unreadable   #
# one. Live, 2026-09-21/22: bureau-harness carries no agent-fix.yml, so the    #
# gate's listing 404s, `gather_lane` recorded `readable: false`, and every     #
# approved probe PR waited forever (gate runs 35693033395 / 35693426673:       #
# `decision=wait reason=the Agent Fix run listing could not be read (listing   #
# agent-fix.yml runs failed: HTTP 404: workflow agent-fix.yml not found on the #
# default branch …)`). The Integration Harness waits on exactly that merge, so #
# three runs on main hung 57–80 minutes each and `stable` stopped moving.      #
#                                                                              #
# The distinction is the DRE-2525 one reconcile._fix_runs_in_flight draws:     #
# absence is PROVED off the contents API — the file is listed or it is not —   #
# never inferred from gh's error text, and anything unprovable stays           #
# unreadable, fail-closed.                                                     #
# --------------------------------------------------------------------------- #

SANDBOX = "dreadnought-foundry/bureau-harness"
NOT_FOUND = (
    "HTTP 404: workflow agent-fix.yml not found on the default branch "
    f"(https://api.github.com/repos/{SANDBOX}/actions/workflows/agent-fix.yml)"
)
FORBIDDEN = "HTTP 403: Resource not accessible by integration"
WITH_STUB = ["agent-task.yml", "agent-fix.yml", "qa-review.yml", "merge-gate.yml"]
WITHOUT_STUB = ["agent-task.yml", "qa-review.yml", "merge-gate.yml", "reconcile.yml"]


def _sandbox_gh(listing=(None, NOT_FOUND), contents=None, calls=None):
    """A `stranded_fix._gh` that answers the run listing from `listing` and
    the contents read from `contents` — `(stdout, None)` or `(None, detail)`
    — and records every argv so a test can say what was asked."""
    if calls is None:
        calls = []

    def fake(args):
        calls.append(list(args))
        joined = " ".join(args)
        if args[:2] == ["run", "list"]:
            return listing
        if "/contents/" in joined:
            if contents is None:
                return json.dumps([{"name": n, "type": "file"} for n in WITHOUT_STUB]), None
            return contents
        raise AssertionError(f"unexpected gh call: {args}")

    return fake, calls


class AnAbsentStubIsAnIdleLane(unittest.TestCase):

    def _gather(self, **kw):
        fake, calls = _sandbox_gh(**kw)
        with mock.patch.object(sf, "_gh", side_effect=fake):
            return sf.gather_lane(SANDBOX, "agent-fix.yml"), calls

    def test_a_stub_provably_absent_from_the_default_branch_is_an_idle_lane(self):
        record, _ = self._gather()
        self.assertTrue(record["readable"], record)
        self.assertEqual(record["runs"], [])
        self.assertIn("agent-fix.yml", record.get("detail", ""))
        lane = sf.read_lane(record)
        self.assertTrue(lane.readable)
        self.assertIsNone(sf.lane_refusal(lane, 2382))
        decision = merge_gate.decide(
            head_sha=HEAD, qa_login=QA, check_runs=green_checks(),
            comments=[approve()], fix_lane=lane, pr_number=2382,
        )
        self.assertEqual(decision.action, "merge")

    def test_absence_is_proved_off_the_contents_api_never_the_error_text(self):
        # The SAME 404 wording, but the file IS on the default branch: that
        # is a read the token could not make, not a repo with no stub.
        record, _ = self._gather(
            contents=(json.dumps([{"name": n} for n in WITH_STUB]), None))
        self.assertFalse(record["readable"], record)
        self.assertIsNotNone(sf.lane_refusal(sf.read_lane(record), 2382))

    def test_a_permission_refusal_with_the_stub_present_still_waits(self):
        record, _ = self._gather(
            listing=(None, FORBIDDEN),
            contents=(json.dumps([{"name": n} for n in WITH_STUB]), None))
        self.assertFalse(record["readable"])

    def test_an_unprovable_absence_stays_unreadable(self):
        for contents in ((None, FORBIDDEN), ("", None), ("[]", None),
                         ("not json", None), ('{"message": "Not Found"}', None)):
            with self.subTest(contents=contents):
                record, _ = self._gather(contents=contents)
                self.assertFalse(record["readable"], record)
                self.assertIn("agent-fix.yml", record["detail"])

    def test_the_probe_reads_the_workflows_directory_once_and_only_on_failure(self):
        # A healthy listing never pays for the probe: one call, as today.
        _, calls = self._gather(listing=("[]", None))
        self.assertEqual([c[:2] for c in calls], [["run", "list"]])
        # A failed one pays exactly one contents read, on the default branch
        # (no ?ref=), and never touches the Actions API to prove absence.
        _, calls = self._gather()
        probes = [c for c in calls if any("/contents/" in a for a in c)]
        self.assertEqual(len(probes), 1, calls)
        endpoint = " ".join(probes[0])
        self.assertIn(f"repos/{SANDBOX}/contents/.github/workflows", endpoint)
        self.assertNotIn("?ref=", endpoint)
        self.assertNotIn("/actions/", endpoint)

    def test_every_fleet_repo_with_a_stub_is_untouched(self):
        # The self-host repo's stub is self-agent-fix.yml (fix_workflow); a
        # listing that succeeds there is read exactly as before this card.
        fake, calls = _sandbox_gh(listing=(json.dumps([]), None))
        with mock.patch.object(sf, "_gh", side_effect=fake):
            record = sf.gather_lane(sf.SELF_HOST_REPO, sf.fix_workflow(sf.SELF_HOST_REPO))
        self.assertEqual(record, {"readable": True, "runs": []})
        self.assertEqual(len(calls), 1)


# --------------------------------------------------------------------------- #
# DRE-4845: the gatherer asks for the run-name, and skips the jobs call for a  #
# run it already attributes.                                                   #
# --------------------------------------------------------------------------- #

PORTICO = "dreadnought-foundry/portico"


def _lane_gh(listing, jobs=None, calls=None):
    """A `stranded_fix._gh` answering the run listing with `listing` and each
    run's jobs read from `jobs` ({run_id: [job names]}), recording argv."""
    if calls is None:
        calls = []
    jobs = jobs or {}

    def fake(args):
        calls.append(list(args))
        if args[:2] == ["run", "list"]:
            return json.dumps(listing), None
        for run_id, names in jobs.items():
            if f"/actions/runs/{run_id}/jobs" in " ".join(args):
                return json.dumps(names), None
        raise AssertionError(f"unexpected gh call: {args}")

    return fake, calls


class TheGathererReadsTheRunName(unittest.TestCase):

    def _gather(self, listing, jobs=None):
        fake, calls = _lane_gh(listing, jobs)
        with mock.patch.object(sf, "_gh", side_effect=fake):
            return sf.gather_lane(PORTICO, "agent-fix.yml"), calls

    def test_the_listing_asks_for_the_display_title(self):
        _, calls = self._gather([])
        listing = calls[0]
        fields = listing[listing.index("--json") + 1].split(",")
        self.assertIn("displayTitle", fields)
        self.assertIn("status", fields)
        self.assertIn("databaseId", fields)

    def test_a_run_its_run_name_attributes_costs_no_jobs_call(self):
        record, calls = self._gather([
            {"status": "queued", "databaseId": 36094354579,
             "displayTitle": "Agent Fix #713"},
        ])
        self.assertEqual([c[:2] for c in calls], [["run", "list"]], calls)
        self.assertEqual(record["runs"][0]["display_title"], "Agent Fix #713")
        lane = sf.read_lane(record)
        self.assertEqual(lane.by_pr, {713: 36094354579})
        self.assertIsNone(sf.lane_refusal(lane, 708))

    def test_a_run_its_run_name_cannot_attribute_still_reads_its_jobs(self):
        record, calls = self._gather(
            [{"status": "in_progress", "databaseId": 5,
              "displayTitle": "Agent Fix"},
             {"status": "completed", "databaseId": 6,
              "displayTitle": "Agent Fix"}],
            jobs={5: ["call / fix PR #713"]},
        )
        jobs_calls = [c for c in calls if c[:1] == ["api"]]
        self.assertEqual(len(jobs_calls), 1, calls)
        self.assertIn("/actions/runs/5/jobs", " ".join(jobs_calls[0]))
        self.assertEqual(record["runs"],
                         [{"id": 5, "status": "in_progress",
                           "display_title": "Agent Fix",
                           "jobs": ["call / fix PR #713"],
                           "created_at": "", "jobs_read": True}])
        self.assertEqual(sf.read_lane(record).by_pr, {713: 5})

    def test_a_pending_run_with_no_run_name_and_no_jobs_still_holds_every_pr(self):
        record, _ = self._gather(
            [{"status": "pending", "databaseId": 36095868349,
              "displayTitle": "Agent Fix"}],
            jobs={36095868349: []},
        )
        refusal = sf.lane_refusal(sf.read_lane(record), 708)
        self.assertIsNotNone(refusal)
        self.assertIn("36095868349", refusal)


# --------------------------------------------------------------------------- #
# DRE-9773: a run GitHub will never start does not hold the lane forever.      #
# Live, 2026-12-07: GitHub's Actions incident (11:11–11:36 AM PT) left Agent   #
# Fix run 47899844889 `queued` with no job, a PR title for its run-name, and   #
# both cancel calls refused. Every Merge Gate run in bureau-pipeline waited on #
# it as "unattributed" from 11:16 AM until an operator merged #1622 and #1624  #
# by hand at 12:50 PM. The bound frees the lane at 11:46 AM instead.           #
# --------------------------------------------------------------------------- #

from datetime import datetime, timedelta, timezone  # noqa: E402

DEAD_RUN = 47899844889
#: The run's creation, 11:16 AM PT, and the gate's clock at three moments.
CREATED = "2026-12-07T19:16:00Z"
CREATED_AT = datetime(2026, 12, 7, 19, 16, tzinfo=timezone.utc)
PR_TITLE = "feat(DRE-9684): the planner brief, first half"


def stuck(status: str = "queued", *, created_at=CREATED, jobs_read=True,
          jobs=(), title: str = PR_TITLE, run_id: int = DEAD_RUN) -> dict:
    """The incident run as `stranded_fix.py lane` records it."""
    record = {"id": run_id, "status": status, "display_title": title,
              "jobs": list(jobs)}
    if created_at is not None:
        record["created_at"] = created_at
    if jobs_read is not None:
        record["jobs_read"] = jobs_read
    return record


def at(minutes: float) -> datetime:
    """The gate's clock `minutes` after the run was created."""
    return CREATED_AT + timedelta(minutes=minutes)


class TheBoundIsPinned(unittest.TestCase):

    def test_the_bound_is_thirty_minutes(self):
        self.assertEqual(sf.DEAD_QUEUED_RUN_MINUTES, 30)

    def test_the_bound_applies_to_status_queued_alone(self):
        """`pending` waits on its concurrency group, `waiting` on an approval,
        `requested` is GitHub's own early state: legitimate waits, judged as
        before whatever their age. Only `queued` can be passed over."""
        self.assertEqual(sf.DEAD_QUEUED_STATUS, "queued")
        for status in sorted(sf.IN_FLIGHT_STATUSES):
            with self.subTest(status=status):
                lane = sf.read_lane(lane_payload(runs=[stuck(status)]),
                                    now=at(120))
                if status == "queued":
                    self.assertEqual(lane.unattributed, ())
                    self.assertEqual(lane.passed_over, ((DEAD_RUN, 120),))
                else:
                    self.assertEqual(lane.unattributed, (DEAD_RUN,))
                    self.assertEqual(lane.passed_over, ())


class TheGatePassesOverADeadRun(unittest.TestCase):
    """The gate on #1624 (approved, green, CLEAN) with the incident run in
    the lane, at the clock each case names."""

    def gate(self, *runs, now, pr_number=1624):
        lane = sf.read_lane(lane_payload(runs=list(runs)), now=now)
        decision = merge_gate.decide(
            head_sha=HEAD, qa_login=QA, check_runs=green_checks(),
            comments=[approve()], fix_lane=lane, pr_number=pr_number,
        )
        return lane, decision

    def test_a_young_queued_run_with_no_job_waits_as_today(self):
        lane, decision = self.gate(stuck(), now=at(24))
        self.assertEqual(decision.action, "wait")
        self.assertIn(str(DEAD_RUN), decision.reason)
        self.assertIn("unattributed", decision.reason.lower())
        self.assertEqual(lane.passed_over, ())

    def test_exactly_at_the_bound_still_waits(self):
        """More than the bound, never equal to it."""
        _, decision = self.gate(stuck(), now=at(30))
        self.assertEqual(decision.action, "wait")

    def test_a_queued_run_past_the_bound_with_a_read_empty_job_list_is_passed_over(self):
        """THE INCIDENT, at 11:47 AM PT: the gate merges #1624."""
        lane, decision = self.gate(stuck(), now=at(31))
        self.assertEqual(decision.action, "merge", decision.reason)
        self.assertEqual(lane.unattributed, ())
        self.assertEqual(lane.passed_over, ((DEAD_RUN, 31),))

    def test_a_job_list_that_could_not_be_read_waits(self):
        """Unknown is not "no job": `jobs_read` false, or absent (a record
        from a gatherer older than this card), waits whatever the age."""
        for jobs_read in (False, None, "yes", 1):
            with self.subTest(jobs_read=jobs_read):
                lane, decision = self.gate(stuck(jobs_read=jobs_read),
                                           now=at(120))
                self.assertEqual(decision.action, "wait")
                self.assertEqual(lane.passed_over, ())

    def test_a_legitimate_wait_past_the_bound_still_waits(self):
        for status in ("pending", "waiting", "requested"):
            with self.subTest(status=status):
                _, decision = self.gate(stuck(status), now=at(120))
                self.assertEqual(decision.action, "wait")

    def test_a_missing_unparseable_or_future_creation_time_waits(self):
        for created_at in (None, "", "yesterday", 1733598960, "2026-12-07T19:50:00Z"):
            with self.subTest(created_at=created_at):
                lane, decision = self.gate(stuck(created_at=created_at),
                                           now=at(31))
                self.assertEqual(decision.action, "wait")
                self.assertEqual(lane.passed_over, ())

    def test_a_running_run_or_a_run_with_a_job_waits_whatever_its_age(self):
        for record in (stuck("in_progress"),
                       stuck(jobs=["Agent Fix"]),
                       stuck("in_progress", jobs=["Agent Fix"])):
            with self.subTest(record=record):
                for minutes in (5, 120, 60 * 24 * 3):
                    _, decision = self.gate(record, now=at(minutes))
                    self.assertEqual(decision.action, "wait")

    def test_a_run_attributed_to_this_pull_request_holds_whatever_its_age(self):
        for record in (stuck(title="Agent Fix #1624"),
                       stuck(title="Agent Fix", jobs=["call / fix PR #1624"])):
            with self.subTest(record=record):
                lane, decision = self.gate(record, now=at(60 * 24))
                self.assertEqual(decision.action, "wait")
                self.assertIn("#1624", decision.reason)
                self.assertEqual(lane.passed_over, ())

    def test_a_dead_run_beside_a_live_one_still_waits_on_the_live_one(self):
        lane, decision = self.gate(stuck(), stuck(run_id=5, created_at="2026-12-07T19:45:00Z"),
                                   now=at(31))
        self.assertEqual(decision.action, "wait")
        self.assertEqual(lane.unattributed, (5,))
        self.assertEqual(lane.passed_over, ((DEAD_RUN, 31),))

    def test_the_clock_defaults_to_now(self):
        """The gate passes no clock: a run created two hours before the real
        now is past the bound, one created a minute ago is not."""
        now = datetime.now(timezone.utc)
        old = (now - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
        young = (now - timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.assertEqual(
            sf.read_lane(lane_payload(runs=[stuck(created_at=old)])).unattributed, ())
        self.assertEqual(
            sf.read_lane(lane_payload(runs=[stuck(created_at=young)])).unattributed,
            (DEAD_RUN,))

    def test_the_judgment_is_one_function(self):
        """The sweep's alert asks the same question; it must not be able to
        disagree with the gate about which runs are dead."""
        self.assertEqual(sf.dead_queued_minutes(stuck(), at(31)), 31)
        self.assertIsNone(sf.dead_queued_minutes(stuck(), at(30)))
        self.assertIsNone(sf.dead_queued_minutes(stuck(title="Agent Fix #1624"), at(90)))
        self.assertIsNone(sf.dead_queued_minutes(stuck(jobs_read=False), at(90)))


class TheGateSaysItPassedOver(unittest.TestCase):
    """The gate's own log names every passed-over run in one line on stderr,
    so `/tmp/gate-decision` — grepped for `decision=` and `reason=` — is
    unchanged."""

    def _run(self, runs):
        import contextlib
        import io
        import tempfile

        with tempfile.TemporaryDirectory() as d:
            argv = GateCliThreadsTheRecord._files(None, Path(d), lane_payload(runs=runs))
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                self.assertEqual(merge_gate.main(argv), 0)
        return out.getvalue(), err.getvalue()

    def test_a_dead_run_is_named_once_and_the_gate_merges(self):
        created = (datetime.now(timezone.utc) - timedelta(minutes=95, seconds=20)
                   ).strftime("%Y-%m-%dT%H:%M:%SZ")
        out, err = self._run([stuck(created_at=created)])
        self.assertIn("decision=merge", out)
        lines = [ln for ln in err.splitlines() if ln.startswith("fix-lane: ")]
        self.assertEqual(lines, [
            f"fix-lane: passed over Agent Fix run {DEAD_RUN} — queued 95 min "
            "with no job, past the 30-min bound (DRE-9773)"])
        self.assertNotIn("passed over", out)

    def test_a_young_run_is_waited_on_and_named_nowhere(self):
        created = (datetime.now(timezone.utc) - timedelta(minutes=3)
                   ).strftime("%Y-%m-%dT%H:%M:%SZ")
        out, err = self._run([stuck(created_at=created)])
        self.assertIn("decision=wait", out)
        self.assertNotIn("passed over", err)


class TheGathererRecordsAgeAndJobRead(unittest.TestCase):

    def _gather(self, listing, jobs=None, failing=()):
        calls = []

        def fake(args):
            calls.append(list(args))
            if args[:2] == ["run", "list"]:
                return json.dumps(listing), None
            joined = " ".join(args)
            for run_id in failing:
                if f"/actions/runs/{run_id}/jobs" in joined:
                    return None, "HTTP 502: Bad Gateway"
            for run_id, names in (jobs or {}).items():
                if f"/actions/runs/{run_id}/jobs" in joined:
                    return names if isinstance(names, str) else json.dumps(names), None
            raise AssertionError(f"unexpected gh call: {args}")

        with mock.patch.object(sf, "_gh", side_effect=fake):
            return sf.gather_lane(sf.SELF_HOST_REPO, "self-agent-fix.yml"), calls

    def test_the_listing_asks_for_created_at(self):
        _, calls = self._gather([])
        listing = calls[0]
        fields = listing[listing.index("--json") + 1].split(",")
        self.assertIn("createdAt", fields)

    def test_each_record_carries_created_at_and_jobs_read(self):
        record, _ = self._gather(
            [{"status": "queued", "databaseId": DEAD_RUN, "displayTitle": PR_TITLE,
              "createdAt": CREATED},
             {"status": "pending", "databaseId": 7, "displayTitle": "Agent Fix #1622",
              "createdAt": "2026-12-07T19:20:00Z"},
             {"status": "queued", "databaseId": 8, "displayTitle": "Agent Fix",
              "createdAt": "2026-12-07T19:21:00Z"},
             {"status": "queued", "databaseId": 9, "displayTitle": "Agent Fix",
              "createdAt": "2026-12-07T19:22:00Z"}],
            jobs={DEAD_RUN: [], 9: "not json"},
            failing=(8,),
        )
        by_id = {r["id"]: r for r in record["runs"]}
        self.assertEqual(by_id[DEAD_RUN]["created_at"], CREATED)
        self.assertIs(by_id[DEAD_RUN]["jobs_read"], True)
        self.assertEqual(by_id[DEAD_RUN]["jobs"], [])
        # Skipped because the run-name already names the pull request.
        self.assertIs(by_id[7]["jobs_read"], False)
        self.assertEqual(by_id[7]["created_at"], "2026-12-07T19:20:00Z")
        # The jobs call failed, or answered something that does not parse.
        self.assertIs(by_id[8]["jobs_read"], False)
        self.assertIs(by_id[9]["jobs_read"], False)

    def test_a_failed_jobs_read_is_never_passed_over(self):
        record, _ = self._gather(
            [{"status": "queued", "databaseId": DEAD_RUN, "displayTitle": PR_TITLE,
              "createdAt": CREATED}],
            failing=(DEAD_RUN,),
        )
        lane = sf.read_lane(record, now=at(120))
        self.assertEqual(lane.unattributed, (DEAD_RUN,))
        self.assertEqual(lane.passed_over, ())

    def test_the_incident_run_is_passed_over_end_to_end(self):
        record, _ = self._gather(
            [{"status": "queued", "databaseId": DEAD_RUN, "displayTitle": PR_TITLE,
              "createdAt": CREATED}],
            jobs={DEAD_RUN: []},
        )
        lane = sf.read_lane(record, now=at(31))
        self.assertIsNone(sf.lane_refusal(lane, 1624))
        self.assertEqual(lane.passed_over, ((DEAD_RUN, 31),))
