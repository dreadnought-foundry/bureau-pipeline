"""RED-first tests: every act emits its trailer, and every receipt body is
byte-identical (DRE-2826).

DRE-2825 landed the vocabulary and the writer and deliberately changed no
behaviour — `test_nothing_changes_behaviour_yet` in `tests/test_pipeline_acts.py`
said so, and said the emission card deletes it. This is that card.

WHAT "BYTE-IDENTICAL" IS PROVEN AGAINST HERE, and why it is not an assertion.

`tests/fixtures/act-receipt-bodies.json` is a capture of the LIVE wording: each
body was rendered by running the real emitting function on the code as it stood
before this card, with nothing stubbed but its I/O. Every test below drives that
same real function and asserts the posted comment is

    <the frozen live body>  +  "\\n\\n"  +  pipeline_act.trailer(<act>)

so a single reworded character anywhere in a receipt goes red, and the only way
to make it green is to change the frozen capture — a deliberate act with a diff
on it. Asserting "the trailer is appended" would prove nothing about the body,
and the body is the half that carries every idempotency key and per-sha budget
counter in the pipeline (`_worker_receipt_count`, `tag in body`).

The four acts emitted from workflow YAML have no Python function to drive. They
are pinned the same way at the source: the exact multi-line shell literal, as it
stood before this card, must still appear exactly once in the workflow file —
and the file must route it through the receipt writer rather than posting it
raw.

Run: cd bureau-pipeline && python3 -m pytest tests/test_act_emission.py -v
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")
os.environ.setdefault("REPO_SLUG", "bureau-pipeline")
os.environ.setdefault("GH_TOKEN", "x")

import check_act_receipts  # noqa: E402
import pipeline_act  # noqa: E402
import reconcile  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "act-receipt-bodies.json"

# site id -> the driver that makes the real code post that site's receipt.
# Registered rather than listed so a new site is one decorator, and the
# coverage test below reads the registry rather than a second hand-kept list.
SITES: dict[str, tuple[str, object]] = {}


def site(site_id: str, act: str):
    def register(fn):
        SITES[site_id] = (act, fn)
        return fn
    return register


class _Posted(BaseException):
    """Raised by a recorder to stop the driver at the moment of the write.

    The receipt is the thing under test; whatever the sweep does afterwards
    (a label, a state move, a dispatch) is another card's business and would
    only add stubs that can drift.
    """

    def __init__(self, body: str):
        super().__init__(body)
        self.body = body


def _card_recorder(mp):
    def record(_identifier, body):
        raise _Posted(body)
    mp.setattr(reconcile.linear_ops, "cmd_comment", record)


def _pr_recorder(mp):
    def record(argv, **_kwargs):
        if argv[:3] == ["gh", "pr", "comment"]:
            raise _Posted(argv[argv.index("--body") + 1])
        return SimpleNamespace(returncode=0, stdout="", stderr="")
    mp.setattr(reconcile.subprocess, "run", record)


def _drive(site_id: str) -> str:
    """Run one site's driver and return the body it posted."""
    act, driver = SITES[site_id]
    with pytest.MonkeyPatch.context() as mp:
        try:
            driver(mp)
        except _Posted as posted:
            return posted.body
    raise AssertionError(f"{site_id}: the driver posted nothing")


# --------------------------------------------------------------------------- #
# the drivers — one per receipt site, driving the real function                #
# --------------------------------------------------------------------------- #


@site("blocker-reference-broken", "blocker-reference-broken")
def _drive_bad_reference(mp):
    mp.setattr(reconcile.linear_ops, "count_comments", lambda *_a, **_k: 0)
    _card_recorder(mp)
    reconcile._card_skips.clear()
    reconcile.skip_bad_reference("DRE-1", RuntimeError("no such issue"))


def _watchdog_card(state: str) -> dict:
    return {
        "id": "uuid-1",
        "identifier": "DRE-1",
        "title": "a card",
        "description": "work",
        "state": {"name": state},
        "labels": {"nodes": [{"name": "agent:engineer"}]},
        "updatedAt": "2026-01-01T00:00:00Z",
    }


@site("card-stranded/no-run", "card-stranded")
def _drive_stranded_no_run(mp):
    mp.setattr(reconcile, "active_cards", lambda *_a, **_k: [_watchdog_card("Todo")])
    mp.setattr(reconcile, "held", lambda _c: False)
    mp.setattr(reconcile, "hand_built", lambda _c: False)
    mp.setattr(reconcile, "card_repo", lambda _c: reconcile.REPO_SLUG)
    mp.setattr(reconcile.validate_card, "VALID_SLUGS", {reconcile.REPO_SLUG})
    mp.setattr(reconcile.linear_ops, "comment_bodies", lambda *_a, **_k: [])
    mp.setattr(reconcile, "flag_stalled_planning", lambda: set())
    # DRE-5743: the stamp names the run lookup it was read off. Hermetic, and
    # pinned to one workflow name whichever repo the session imported first.
    mp.setattr(reconcile, "build_workflow", lambda: "agent-task.yml")
    mp.setattr(reconcile, "_actions_read", lambda args: ("[]", None))
    _card_recorder(mp)
    reconcile.flag_stranded()


# `card-stranded/planning` was the second site of this act and is GONE
# (DRE-4124). A Planning card that stalls is no longer held in place with a
# receipt — since DRE-5286 it is parked in Triage, the operator's queue, under
# the sweep's own stall-park note, which is declared `unconverted` and carries
# no trailer. The act keeps its one remaining site above, in flag_stranded.


@site("pr-without-checks", "pr-without-checks")
def _drive_no_checks(mp):
    def fake_gh(*args):
        if args[-1].endswith("/check-runs?per_page=100"):
            return json.dumps([{"total_count": 0, "check_runs": []}])
        return json.dumps({"committer": {"date": "2026-01-01T00:00:00Z"}})
    mp.setattr(reconcile, "gh", fake_gh)
    mp.setattr(reconcile, "card_branch", lambda _r: True)
    mp.setattr(reconcile, "branch_card", lambda _r: "DRE-1")
    mp.setattr(reconcile, "age_minutes", lambda *_a, **_k: 999.0)
    mp.setattr(reconcile, "card_parked_for_human", lambda _c: True)
    mp.setattr(reconcile.linear_ops, "comment_bodies", lambda *_a, **_k: [])
    _card_recorder(mp)
    reconcile._flag_one_silent_pr({
        "number": 7,
        "headRefName": "agent/DRE-1-slug",
        "headRefOid": "d34db33fcafe1234",
        "mergeStateStatus": "DIRTY",
        "isDraft": False,
    })


@site("work-never-landed/branch", "work-never-landed")
def _drive_unlanded_branch(mp):
    def fake_gh(*args):
        if args[1].endswith("/pulls"):
            return "[]"
        return json.dumps({"ahead": 3, "last": "2026-01-01T00:00:00Z"})
    mp.setattr(reconcile, "gh", fake_gh)
    mp.setattr(reconcile, "default_branch", lambda: "main")
    mp.setattr(reconcile, "branch_card", lambda _r: "DRE-1")
    mp.setattr(reconcile, "card_state", lambda _c: "In Progress")
    mp.setattr(reconcile, "age_minutes", lambda *_a, **_k: 240.0)
    mp.setattr(reconcile.linear_ops, "comment_bodies", lambda *_a, **_k: [])
    _card_recorder(mp)
    reconcile._flag_one_unlanded_branch(
        {"name": "agent/DRE-1-slug", "sha": "d34db33fcafe1234"}, set()
    )


@site("work-never-landed/no-branch", "work-never-landed")
def _drive_unlanded_no_branch(mp):
    card = _watchdog_card("Todo")
    mp.setattr(reconcile, "active_cards", lambda *_a, **_k: [card])
    # The notice names the reason the card is a person's (DRE-6777), so the
    # driver stubs the reason, not the yes/no `hand_built` it is read off.
    mp.setattr(reconcile, "hand_built_reason", lambda _c: "labeled 'hand-built'")
    mp.setattr(reconcile, "held", lambda _c: False)
    mp.setattr(reconcile, "card_repo", lambda _c: reconcile.REPO_SLUG)
    mp.setattr(reconcile, "age_minutes", lambda *_a, **_k: 240.0)
    mp.setattr(reconcile.linear_ops, "comment_bodies", lambda *_a, **_k: [])
    _card_recorder(mp)
    reconcile._flag_hand_built_idle([], set())


@site("hand-work-overdue", "hand-work-overdue")
def _drive_hand_work_overdue(mp):
    card = _watchdog_card("Hand-work")
    card["labels"]["nodes"].append({"name": "operator-step"})
    card["comments"] = {"nodes": [{
        "body": "🧹 Auto-promoted Backlog → Hand-work: routed **OPERATOR**",
        "createdAt": "2026-01-01T00:00:00Z",
    }]}
    mp.setattr(reconcile, "active_cards", lambda *_a, **_k: [card])
    mp.setattr(reconcile, "held", lambda _c: False)
    mp.setattr(reconcile, "card_repo", lambda _c: reconcile.REPO_SLUG)
    mp.setattr(reconcile, "age_minutes", lambda *_a, **_k: 1530.0)
    _card_recorder(mp)
    reconcile.flag_stranded()


def _restart_driver(mp, merge_state: str):
    mp.setattr(reconcile, "_actions_runs_busy", lambda _w: False)
    # This repo has its fix stub: the no-fix-agent hold (DRE-4378) is a
    # different act with a driver of its own, below.
    mp.setattr(reconcile, "fix_agent_absent", lambda: False)
    mp.setattr(reconcile, "gh", lambda *_a: json.dumps([{
        "number": 7,
        "headRefName": "agent/DRE-1-slug",
        "mergeStateStatus": merge_state,
        "comments": [],
    }]))
    mp.setattr(reconcile, "card_branch", lambda _r: True)
    mp.setattr(reconcile, "_thread_worth_fetching", lambda _p: True)
    mp.setattr(reconcile, "_pr_thread", lambda _n: [])
    mp.setattr(reconcile.fix_context, "operator_decision", lambda *_a, **_k: {"id": 1})
    mp.setattr(reconcile.fix_context, "decision_consumed", lambda *_a, **_k: False)
    mp.setattr(reconcile, "_release_card", lambda *_a, **_k: None)
    mp.setattr(reconcile, "gh_dispatch", lambda *_a, **_k: None)

    def record(_number, body):
        raise _Posted(body)
    mp.setattr(reconcile, "_post_pr_note", record)
    reconcile.restart_answered_blockers()


@site("fix-loop-restarted/conflicted", "fix-loop-restarted")
def _drive_restart_conflicted(mp):
    _restart_driver(mp, "DIRTY")


@site("fix-loop-restarted/dispatched", "fix-loop-restarted")
def _drive_restart_dispatched(mp):
    _restart_driver(mp, "CLEAN")


@site("repo-has-no-fix-agent", "repo-has-no-fix-agent")
def _drive_fix_agent_absent(mp):
    # The incident's own repo, pinned: this body names the repo and the stub
    # it lacks, so it would otherwise read differently under every REPO the
    # suite is run with.
    mp.setattr(reconcile, "REPO", "dreadnought-foundry/bureau-harness")
    mp.setattr(reconcile, "REPO_SLUG", "bureau-harness")
    # The real absence decision, off a real listing: this repo's workflows
    # directory is read, parsed, and does not carry the fix stub (DRE-4378).
    mp.setattr(reconcile, "gh", lambda *_a: json.dumps(
        [{"name": "agent-task.yml", "type": "file"},
         {"name": "qa-review.yml", "type": "file"}]))
    _pr_recorder(mp)
    reconcile.fix_agent_absent_hold(
        {"number": 7, "headRefOid": "d34db33fcafe1234", "comments": []}
    )


@site("dependabot-review-forced", "dependabot-review-forced")
def _drive_dependabot_receipt(mp):
    _pr_recorder(mp)
    reconcile._post_dependabot_receipt(
        {"number": 7, "headRefOid": "d34db33fcafe1234"}
    )


@site("dependabot-taken-over", "dependabot-taken-over")
def _drive_dependabot_takeover(mp):
    """DRE-9541. One candidate — a Dependabot head the QA bot rejected at that
    head — so the sweep files its card and posts the receipt naming it."""
    head = "d34db33fcafe1234d34db33fcafe1234d34db33f"
    pr = {
        "number": 7,
        "url": "https://github.com/dreadnought-foundry/bureau-pipeline/pull/7",
        "title": "chore(deps): bump a dependency from 1.0.0 to 1.1.0",
        "headRefName": "dependabot/pip/a-dependency-1.1.0",
        "headRefOid": head,
        "author": {"login": "app/dependabot"},
        "body": "Bumps a-dependency from 1.0.0 to 1.1.0.\n",
        "comments": [{
            "author": {"login": "agent-bureau-qa-bot"},
            "body": f"🔎 QA Critic — VERDICT: REQUEST_CHANGES cause:defect @{head}\n\n"
                    "## For the fixing agent\n\n### 1. BLOCKING — a finding\n",
            "url": "https://github.com/dreadnought-foundry/bureau-pipeline/pull/7#issuecomment-1",
        }],
    }
    mp.setattr(reconcile, "_dependabot_takeover_listing", lambda: [pr])
    mp.setattr(reconcile.validate_card, "VALID_SLUGS", {reconcile.REPO_SLUG})
    mp.setattr(reconcile.linear_ops, "find_by_pr_url", lambda *_a, **_k: None)
    mp.setattr(reconcile.linear_ops, "create_card",
               lambda *_a, **_k: {"identifier": "DRE-1", "url": "u"})
    _pr_recorder(mp)
    reconcile.file_dependabot_takeovers()


@site("review-retried-after-crash", "review-retried-after-crash")
def _drive_rereview_receipt(mp):
    mp.setattr(reconcile, "review_workflow", lambda: "qa-review.yml")
    _pr_recorder(mp)
    reconcile._post_rereview_receipt(
        {"number": 7, "headRefOid": "d34db33fcafe1234"}
    )


def _merge_ref_refresh(mp):
    # The drawing reader's declaration read (DRE-10898) answers 404: this
    # repo declares no drawings, so the refresh is made as it always was.
    inner = reconcile.subprocess.run

    def run(argv, **kwargs):
        if any("/contents/.github/bureau/conflict-paths.json" in str(a) for a in argv):
            return SimpleNamespace(returncode=1, stdout="",
                                   stderr="gh: Not Found (HTTP 404)")
        return inner(argv, **kwargs)

    mp.setattr(reconcile.subprocess, "run", run)
    reconcile._refresh_one_merge_ref(
        {"number": 7, "headRefName": "agent/DRE-1-slug", "baseRefName": "main",
         "headRefOid": "d34db33fcafe1234", "comments": []},
        reconcile.stale_merge_ref.Decision(
            action=reconcile.stale_merge_ref.REFRESH,
            reason="red on this head and on the merge base, green on `main`",
            inherited=["Console backend (pytest)"],
            base_sha="0badc0de" * 5,
            main_sha="f00dface" * 5,
            behind_by=2,
        ),
    )


@site("merge-ref-refreshed", "merge-ref-refreshed")
def _drive_merge_ref_refresh(mp):
    """DRE-3144. The CARD's body is `stale_merge_ref.receipt_detail()` — this
    drives the sweep's write path, so the capture covers the PUT and the pull
    request's note succeeding first and the card's receipt being composed
    from the decision the module returned. The console reads the card, so
    its wording is the one DRE-10707 kept."""
    mp.setattr(reconcile, "STALE_MERGE_REFRESH_CAP", 3)
    mp.setattr(reconcile.subprocess, "run", lambda *_a, **_k: SimpleNamespace(
        returncode=0, stdout="", stderr=""))
    _card_recorder(mp)
    _merge_ref_refresh(mp)


@site("merge-ref-refreshed/pr-note", "merge-ref-refreshed")
def _drive_merge_ref_refresh_pr_note(mp):
    """DRE-10707. The PULL REQUEST's note is one line,
    `stale_merge_ref.pr_note()`, opening with the marker the next sweep's
    `marker in body` read finds."""
    mp.setattr(reconcile, "STALE_MERGE_REFRESH_CAP", 3)
    _pr_recorder(mp)
    _merge_ref_refresh(mp)


@site("reviewer-unavailable", "reviewer-unavailable")
def _drive_reviewer_down(mp):
    mp.setattr(reconcile, "branch_card", lambda _r: "DRE-1")
    mp.setattr(reconcile, "review_workflow", lambda: "qa-review.yml")
    mp.setattr(reconcile.linear_ops, "comment_bodies", lambda *_a, **_k: [])
    _card_recorder(mp)
    reconcile._report_reviewer_down(
        {"number": 7, "headRefName": "agent/DRE-1-slug",
         "headRefOid": "d34db33fcafe1234"}, 1
    )


def _stale_verdict_driver(mp, verdicts):
    mp.setattr(reconcile, "branch_card", lambda _r: "DRE-1")
    mp.setattr(reconcile.linear_ops, "comment_bodies", lambda *_a, **_k: [])
    mp.setattr(reconcile, "critic_comment_bodies", lambda _p: verdicts)
    # The re-test before the notice (DRE-9273) reads the pass's board read,
    # which here holds no card: the body names that re-test as failed.
    mp.setattr(reconcile, "active_cards", lambda *_a, **_k: [])
    _card_recorder(mp)
    reconcile._report_stale_verdict(
        {"number": 7, "headRefName": "agent/DRE-1-slug",
         "headRefOid": "d34db33fcafe1234"}
    )


@site("verdict-left-behind/known-sha", "verdict-left-behind")
def _drive_stale_verdict_known(mp):
    _stale_verdict_driver(mp, [
        "VERDICT: APPROVE @" + "0badc0de" * 5
    ])


@site("verdict-left-behind/unknown-sha", "verdict-left-behind")
def _drive_stale_verdict_unknown(mp):
    """Both halves of the one sentence that varies: the reviewed sha is named
    when it can be read and elided when it cannot. A capture of only one of
    them leaves the other free to drift."""
    _stale_verdict_driver(mp, [])


def _retry_declined_driver(mp, decision):
    """The medic's refusal to retry (DRE-2954), driven through the real
    composer. The Linear write is the recorder's; everything before it — the
    rule, the wording, the trailer — is `medic_retry.py`'s own."""
    import medic_retry

    _card_recorder(mp)
    medic_retry.post_declined(
        "DRE-2937",
        decision,
        run_url="https://github.com/dreadnought-foundry/agent-bureau/actions/runs/33568177277",
    )


@site("retry-declined/card-parked", "retry-declined")
def _drive_retry_declined_parked(mp):
    import medic_retry

    _retry_declined_driver(mp, medic_retry.decide(
        parked_because=(
            "it was moved to Backlog at 2026-09-01T23:36:00.000Z by the "
            "pipeline's own hold, after this run started"
        )
    ))


@site("retry-declined/turn-exhaustion", "retry-declined")
def _drive_retry_declined_turns(mp):
    """The second rule's wording. Both are captured because the refusal names
    WHICH rule it applied, and a capture of only one leaves the other free to
    drift into saying nothing."""
    import medic_retry

    _retry_declined_driver(mp, medic_retry.decide(execution={
        "is_error": True,
        "subtype": "error_max_turns",
        "num_turns": 151,
        "total_cost_usd": 16.79,
        "duration_ms": 1_320_000,
        "result": "Reached maximum number of turns (150)",
    }))


@site("reviewer-environment-hold", "reviewer-environment-hold")
def _drive_reviewer_environment_hold(mp):
    """The runner-environment hold (DRE-3428). `post_hold` composes through
    `pipeline_act.receipt()` and posts the PULL REQUEST first — the sha-bound
    counter the sweep reads — so the recorder stops it there, and the card
    mirror the console reads carries the same bytes."""
    import reviewer_environment

    def record(argv, **_kwargs):
        if argv[:3] == ["gh", "pr", "comment"]:
            raise _Posted(argv[argv.index("--body") + 1])
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    mp.setattr(reviewer_environment.subprocess, "run", record)
    reviewer_environment.post_hold(
        repo="dreadnought-foundry/bureau-pipeline",
        pr_number=7,
        card="DRE-1",
        body=reviewer_environment.hold_receipt(
            reviewer_environment.by_slug("native-binary-missing"),
            "d34db33fcafe1234d34db33fcafe1234d34db33f",
            2,
        ),
    )


@site("proof-observation-pending", "proof-observation-pending")
def _drive_proof_waiting(mp):
    """The proof hold (DRE-3275). The only capture here whose wording was not
    read off code that already existed: the line is a grammar agreed with the
    console card that parses it, so it is frozen from the contract instead of
    from history — and freezing it is what stops the two repos drifting."""
    _card_recorder(mp)
    reconcile.linear_ops.cmd_proof_waiting(
        "DRE-1",
        "a failing agent PR in a console repo",
        "one open agent/* PR with a red check",
    )


@site("roll-up-activated", "roll-up-activated")
def _drive_roll_up_split(mp):
    """The roll-up's split record (DRE-4717). Drives `epic_split.activate`
    over a two-child split — the second child blocked on the first — with the
    `linear_ops` module it is handed standing in for Linear. Frozen from the
    first render of the receipt, like the proof hold above: there was no
    earlier wording to read it off. Re-frozen by DRE-6591, which names each
    child as sent to Planning or waiting in Backlog: the parent reads as
    Planning and both children as Backlog, so the first is sent and the
    second waits on it. Re-frozen by DRE-6742, which moved the planning exit:
    the children read as `QUEUE_LANE`, the lane the planner now files them
    in, so the second waits in Queued."""
    import epic_split  # noqa: PLC0415 — only this driver needs it
    import lane_contract  # noqa: PLC0415 — the lane the planner files children in

    body = ("The engine ships first and ends at a watched release. More "
            "follows.\n\n## Acceptance criteria\n\n- [ ] planned on its own\n")
    children = [
        {"identifier": "DRE-2", "title": "[EPIC] bureau-pipeline: the engine",
         "body": body, "labels": ["agent:planner"], "blocked_by": []},
        {"identifier": "DRE-3", "title": "[EPIC] bureau-pipeline: the fleet",
         "body": body.replace("The engine ships first", "The fleet follows"),
         "labels": ["agent:planner"], "blocked_by": ["DRE-2"]},
    ]

    def posted(_identifier, text, *_flags):
        raise _Posted(text)

    epic_split.activate(SimpleNamespace(
        get_issue=lambda i, **_k: {
            "state": {"name": "Planning" if i == "DRE-1" else lane_contract.QUEUE_LANE}},
        cmd_children_detail=lambda *_a: print(json.dumps(children)),
        count_comments=lambda *_a, **_k: 0,
        cmd_comment=posted,
        cmd_advance=lambda *_a, **_k: None,
    ), "DRE-1")


def _queued_epic(state: str) -> dict:
    return {
        "id": "uuid-1", "identifier": "DRE-1", "title": "[EPIC] an epic",
        "description": "the plan", "state": {"name": state},
        "labels": {"nodes": [{"name": "repo:bureau-pipeline"},
                             {"name": "epic-queued"}]},
    }


def _line_with_one_epic(mp):
    """The owner's pass with one slot free and one epic waiting in line."""
    import epic_cap  # noqa: PLC0415 — only these drivers need it

    mp.setattr(reconcile, "REPO_SLUG", epic_cap.START_OWNER_SLUG)
    mp.setattr(epic_cap, "waiting_line", lambda: [_queued_epic("Green Light")])
    mp.setattr(epic_cap, "fleet_state", lambda: {
        "cap": 15, "count_rollup_parents": False,
        "in_motion": [{"identifier": f"DRE-{n}"} for n in range(100, 114)],
        "waiting": [_queued_epic("Green Light")],
    })
    mp.setattr(reconcile.linear_ops, "get_issue",
               lambda *_a, **_k: _queued_epic("Green Light"))
    # No epic here was started with no press (DRE-13771).
    mp.setattr(reconcile.linear_ops, "comment_records", lambda *_a, **_k: [])
    mp.setattr(reconcile.linear_ops, "cmd_advance", lambda *_a, **_k: None)
    mp.setattr(reconcile.linear_ops, "remove_label", lambda *_a, **_k: None)
    mp.setattr(reconcile, "card_state", lambda _i: "In Progress")
    # Its own blockers are asked first (DRE-11776): the pass's epic record
    # holds no blockedBy relation, so the start goes ahead.
    mp.setattr(reconcile, "epic_records", lambda ids: {
        i: {**_queued_epic("Green Light"), "inverseRelations": {"nodes": []},
            "history": {"nodes": []}} for i in ids})
    _card_recorder(mp)


@site("epic-line-second-reading", "epic-line-second-reading")
def _drive_epic_left_the_line(mp):
    """The second reading of a plan that had started by itself leaves it to the
    CEO (DRE-13771). Frozen from the first render."""
    import auto_start  # noqa: PLC0415 — only this driver needs it

    _line_with_one_epic(mp)
    mp.setattr(reconcile, "_line_decision", lambda *_a: auto_start.Decision(
        auto_start.CEO, 4, auto_start.NAMES[4], "a reason for the log"))
    reconcile.start_queued_epics()


@site("epic-queue-started", "epic-queue-started")
def _drive_epic_started(mp):
    """The start of the next waiting epic (DRE-5152): one slot free, one epic
    waiting, the owner's sweep. Frozen from the first render, like the proof
    hold above: the body is `epic_cap.started_receipt`, new with DRE-5134."""
    _line_with_one_epic(mp)
    reconcile.start_queued_epics()


@site("epic-start-redispatched", "epic-start-redispatched")
def _drive_epic_start_redispatched(mp):
    """The one re-dispatch of a start the relay never activated (DRE-5152):
    started two hours before a frozen clock, nothing posted since, and the
    epic's own repo sweeping. Frozen from the first render."""
    import epic_cap  # noqa: PLC0415
    import plan_run  # noqa: PLC0415

    now = datetime(2026, 10, 6, 12, 0, tzinfo=UTC)
    started = pipeline_act.receipt(
        epic_cap.STARTED_ACT, epic_cap.started_receipt(1, 15, 15))
    mp.setattr(reconcile, "REPO_SLUG", "bureau-pipeline")
    mp.setattr(epic_cap, "labeled_elsewhere",
               lambda: [{"identifier": "DRE-1", "state": {"name": "In Progress"}}])
    mp.setattr(reconcile.linear_ops, "get_issue",
               lambda *_a, **_k: _queued_epic("In Progress"))
    mp.setattr(reconcile.linear_ops, "comment_records", lambda *_a, **_k: [{
        "body": started, "authored_by_pipeline": True,
        "created_at": "2026-10-06T10:00:00Z",
    }])
    # The epic read for its dispatch: the read door's Linear copy of its cards
    # read (`door_reads.linear_cards`, DRE-9308).
    mp.setattr(reconcile.linear_ops, "gql",
               lambda *_a, **_k: {"issues": {"nodes": [_queued_epic("In Progress")]}})
    mp.setattr(plan_run, "fire", lambda *_a, **_k: (True, ""))
    _card_recorder(mp)
    reconcile.tend_epic_queue(now)


@site("proof-run-dispatched", "proof-run-dispatched")
def _drive_proof_run_dispatched(mp):
    """The sweep's proof-run dispatch (DRE-5926): one eligible PROOF card, a
    confirmed dispatch, and the receipt it posts after it — at a fixed clock."""
    import proof_dispatch  # noqa: PLC0415 — only this driver needs it
    import proof_release  # noqa: PLC0415
    import proof_run_state  # noqa: PLC0415

    card = {"id": "uuid-1", "identifier": "DRE-1", "title": "PROOF: it works",
            "description": "", "updatedAt": "2026-10-06T16:00:00Z",
            "state": {"name": "Hand-work"},
            "labels": {"nodes": [{"name": "repo:bureau-pipeline"}]},
            "comments": {"nodes": []}}

    class Board:
        def lane(self, state):
            return [card] if state == "Hand-work" else []

        def card(self, _identifier):
            return {"inverseRelations": {"nodes": []},
                    "parent": {"identifier": "DRE-2", "state": {"name": "In Progress"},
                               "children": {"nodes": []}}}

        def thread(self, _identifier):
            return [], "viewer"

    _card_recorder(mp)
    proof_dispatch.sweep(
        "dreadnought-foundry/bureau-pipeline", "bureau-pipeline", live=True,
        linear=Board(), read=lambda _path: None, find_pr=lambda _ident: None,
        run_state=lambda *_a, **_k: proof_run_state.State(
            "none", ["none"], 0, None, [], None),
        release=lambda *_a, **_k: proof_release.Reading("ready", ["ready"]),
        fire=lambda *_a, **_k: (True, ""), voices=lambda *_a, **_k: [],
        now=datetime(2026, 10, 6, 17, 0, tzinfo=UTC))


@site("switch-reason-cleared", "switch-reason-cleared")
def _drive_switch_reason_cleared(mp):
    """The sweep's switch receipt (DRE-6437): a switch off, every card its
    companion names Done, no receipt yet on the first, at a fixed clock."""
    import switch_reason  # noqa: PLC0415 — only this driver needs it

    def gql(_query, variables=None, **_kw):
        return {"issues": {"nodes": [
            {"identifier": f"DRE-{n}", "state": {"name": "Done"}}
            for n in (variables or {}).get("numbers") or ()]}}

    mp.setattr(reconcile.linear_ops, "_thread_and_viewer",
               lambda *_a, **_k: ([], "viewer"))
    _card_recorder(mp)
    switch_reason.read_switches(
        {"PROOF_DISPATCH_LIVE_OFF_UNTIL": "DRE-1, DRE-2",
         "REPO": "dreadnought-foundry/bureau-pipeline",
         "REPO_SLUG": "bureau-pipeline"},
        gql=gql, now=datetime(2026, 10, 9, 12, 0, tzinfo=UTC),
        linear=switch_reason.LinearWrites(reconcile.linear_ops), live=True)


@site("plan-bound-rewrite", "plan-bound-rewrite")
def _drive_plan_bound_rewrite(mp):
    """The plan-critic bound's one rewrite (DRE-6452): two second-critic
    send-backs on the current attempt, no rewrite granted yet, a confirmed
    dispatch, and the receipt posted after it. Frozen from its first render:
    there was no earlier wording to read it off."""
    import plan_bound  # noqa: PLC0415 — only this driver needs it
    import plan_critic  # noqa: PLC0415

    def record(body):
        return {"body": body, "authored_by_pipeline": True,
                "created_at": "2026-10-09T03:22:00Z"}

    thread = [record(plan_critic.cycle_marker("DRE-1"))] + [
        record(plan_critic.marker("post", n, plan_critic.SEND_BACK, finding))
        for n, finding in enumerate((
            "The card doesn't say which of the two lanes the card lands in.",
            "The plan names a step that nothing in the repository runs.",
        ), 1)]
    mp.setattr(plan_bound.linear_ops, "comment_records",
               lambda *_a, **_k: thread)
    mp.setattr(plan_bound.review_rerun, "_cmd_dispatch", lambda _args: 0)
    _card_recorder(mp)
    plan_bound.run_exit("DRE-1", "post", "dreadnought-foundry/bureau-pipeline")


@site("triage-repair", "triage-repair")
def _drive_triage_repair(mp):
    """The Triage repair's claim (DRE-7178): a card held at the plan critic's
    bound with no receipt on its thread, its description fenced into the
    `started` receipt. Frozen from its first render: there was no earlier
    wording to read it off."""
    import answer_into_card  # noqa: PLC0415 — only this driver needs it
    import triage_repair  # noqa: PLC0415

    stamp = "🔒 hold: reason=plan-critic-bound at=none lifts=manual by=plan.yml"
    mp.setattr(triage_repair.linear_ops, "comment_records",
               lambda *_a, **_k: [{"body": stamp, "authored_by_pipeline": True}])
    mp.setattr(answer_into_card, "_read_description",
               lambda _card: "The card as it stood.")
    _card_recorder(mp)
    triage_repair.claim("DRE-1")


@site("alarm-repair", "alarm-repair")
def _drive_alarm_repair(mp):
    """The Alarm Repair's claim (DRE-8633): an alert's first attempt, on a
    card with no receipt for that raise. Frozen from its first render: there
    was no earlier wording to read it off."""
    import alarm_repair  # noqa: PLC0415 — only this driver needs it

    mp.setattr(alarm_repair.linear_ops, "comment_records", lambda *_a, **_k: [])
    _card_recorder(mp)
    alarm_repair.claim("DRE-1", "pipeline_stuck:DRE-1", "2026-11-01T10:00:00Z")


@site("reversible-check", "reversible-check")
def _drive_reversible_check(mp):
    """The reversible check's verdict (DRE-10081): one marked question on a
    Green Light card, the model agreeing, and the real `run` posting through
    its default poster, so the capture is what the posting call composes.
    Frozen from its first render: there was no earlier wording to read it
    off."""
    import reversible_check  # noqa: PLC0415 — only this driver needs it
    import spoken_thread  # noqa: PLC0415

    question = "\n".join([
        "🔎 Finding: two consumers still read the old export",
        "❓ Question: Keep the old export for a month, or remove it now?",
        "💡 Recommendation: keep the old export for a month",
        "⏪ Reversible: asked — a rebuild undoes it",
    ])
    voices = [spoken_thread.Voice(spoken_thread.PIPELINE, "the pipeline",
                                  "2026-12-11T16:00:00.000Z", question)]
    card = {"identifier": "DRE-1", "title": "Retire the old export",
            "description": "Remove the old CSV export.", "children": {"nodes": []}}
    _card_recorder(mp)
    reversible_check.run(
        board=lambda: [card], read_thread=lambda _identifier: voices,
        call=lambda _model, _prompt, **_k: '{"agree": true, "why": "a rebuild undoes it"}',
        model="test-model", per_run=1)


@site("operator-agent", "operator-agent")
def _drive_operator_agent(mp):
    """The Operator Agent's one comment left (DRE-9730): `do-close`'s
    close-failure line, posted once when the close a `do` card's receipt
    names can never land. Its claim, the act's first site (DRE-8746), went
    with the model path, and nothing renders that body any more. Frozen from
    this line's first render here."""
    import operator_agent_apply  # noqa: PLC0415
    import operator_decide  # noqa: PLC0415

    decision = operator_decide.Decision(
        card="DRE-1", repo="agent-bureau", lane="In Progress", outcome="do",
        reason="the card asks it after merge", step="set the repository variable SOME_FLAG",
        act="", deploy=False, evidence=[], host_cannot=[], finding="", question="",
        recommendation="", choices=None, held="", fingerprint="0123456789ab")
    mp.setattr(operator_agent_apply, "_now",
               lambda: datetime(2026, 11, 2, 17, 5, tzinfo=UTC))
    _card_recorder(mp)
    operator_agent_apply._close_failed(
        "DRE-1", decision, "pull request https://github.com/o/r/pull/1 was closed unmerged")


@site("machine-step", "machine-step")
def _drive_machine_step(mp):
    """The rows applier's receipt for a file whose card was closed before the
    rows were committed (DRE-9783): nothing ran, and the receipt says so.
    Frozen from its first render: there was no earlier wording to read it
    off."""
    import machine_steps  # noqa: PLC0415 — only this driver needs it

    run = machine_steps.Run(str(ROOT), False, datetime(2026, 12, 7, 17, 5, tzinfo=UTC))
    run.sha = "0123456789abcdef0123456789abcdef01234567"
    _card_recorder(mp)
    run.skip("DRE-1", ".github/bureau/machine-steps/DRE-1-set-flag.json", "Canceled")


@site("failure-tally", "failure-tally")
def _drive_failure_tally(mp):
    """The failure tally's count (DRE-8635): a stranded-fix card a person
    canceled, found again with a new commit on the same branch. Frozen from
    its first render: there was no earlier wording to read it off."""
    import failure_tally  # noqa: PLC0415 — only this driver needs it

    title = "bureau-pipeline: a fix commit is stranded on the merged branch agent/DRE-2-x"
    mp.setattr(failure_tally.linear_ops, "repo_cards_by_title_prefix",
               lambda *_a, **_k: [{
                   "identifier": "DRE-1", "title": title,
                   "description": "Occurrence: agent/DRE-2-x@aaaaaaaa",
                   "state": "Canceled", "createdAt": "2026-11-01T10:00:00.000Z",
                   "completedAt": ""}])
    mp.setattr(failure_tally.linear_ops, "comment_records", lambda *_a, **_k: [])
    _card_recorder(mp)
    failure_tally.file_or_tally(
        title, "the card's body", occurrence="agent/DRE-2-x@bbbbbbbb",
        repo_slug="bureau-pipeline",
        labels=["repo:bureau-pipeline", "agent:engineer"],
        now=datetime(2026, 11, 2, 18, 0, tzinfo=UTC))


@site("promotion-stalled", "promotion-stalled")
def _drive_promotion_stalled(mp):
    """The promotion stall clock (DRE-4210): a parentless card refused for
    carrying no verdict, its refusal receipt three hours old at a fixed
    clock. The refusal is already on the card, so the first comment the sweep
    posts is the stall receipt. Frozen from its first render, like the proof
    hold above: there was no earlier wording to read it off."""
    frozen = datetime(2026, 10, 9, 18, 0, tzinfo=UTC)

    class _Clock:
        @staticmethod
        def now(_tz=None):
            return frozen

    card = {"id": "uuid-1", "identifier": "DRE-1", "title": "a one-off",
            "description": "work", "createdAt": "2026-10-01T00:00:00Z",
            "parent": None,
            "labels": {"nodes": [{"name": "repo:bureau-pipeline"}]},
            "comments": {"nodes": []},
            "inverseRelations": {"nodes": []}}
    mp.setattr(reconcile, "datetime", _Clock)
    mp.setattr(reconcile, "REPO_SLUG", "bureau-pipeline")
    mp.setattr(reconcile, "MAX_WIP", 8)  # the body names the cap
    mp.setattr(reconcile, "backlog_children", lambda *_a, **_k: [card])
    mp.setattr(reconcile.linear_ops, "count_comments",
               lambda _i, needle, **_k: 0 if needle == "promotion-stalled" else 1)
    mp.setattr(reconcile.linear_ops, "first_comment_at",
               lambda *_a: "2026-10-09T15:00:00.000Z")
    _card_recorder(mp)
    reconcile.promote_ready(active_count=0)


@site("agent-blocker-resolved", "agent-blocker-resolved")
def _drive_agent_blocker_resolved(mp):
    """The blocker resolver's receipt (DRE-6508): a `nothing-to-change`
    marker whose class module, stubbed here, canceled the card. Frozen from
    its first render: there was no earlier wording to read it off."""
    import blocker_class  # noqa: PLC0415 — only this driver needs it
    import blocker_resolve  # noqa: PLC0415

    reason = "- [x] The cap file says 15. — config/epic-cap.json holds 15 on main"
    mp.setitem(sys.modules, "blocker_nothing_to_change", SimpleNamespace(
        resolve=lambda *_a, **_k: ("canceled", "every criterion attested")))
    card = {"identifier": "DRE-1", "title": "a one-off", "description": "work",
            "labels": {"nodes": [{"name": "repo:bureau-pipeline"}]},
            "comments": {"nodes": []}}
    _card_recorder(mp)
    blocker_resolve.resolve_blocker(
        card, blocker_class.Blocker("nothing-to-change", reason,
                                    f"🛑 Agent blocked: class=nothing-to-change · {reason}"),
        repo="dreadnought-foundry/bureau-pipeline")


@site("repo-held-notice", "repo-held-notice")
def _drive_repo_held_notice(mp):
    """The held repo's notice (DRE-7754): one approved epic in a repo held at
    max_wip 0, its one Queued child already held `wip-cap-held`, so the first
    comment the pass posts is the epic's receipt. Frozen from its first
    render: there was no earlier wording to read it off."""
    import repo_held_epics  # noqa: PLC0415 — only this driver needs it
    import sweep_holds  # noqa: PLC0415

    window = {"pageInfo": {"hasNextPage": False}, "nodes": []}
    epic = {"id": "uuid-1", "identifier": "DRE-1", "state": {"name": "In Progress"},
            "labels": {"nodes": [{"name": "repo:agent-bureau-demo"}]},
            "children": {"nodes": [{"id": "uuid-2"}]},
            "comments": window}
    stamp = ("🔒 hold: reason=wip-cap-held at=none lifts=cap-restored "
             "by=scripts/repo_held_epics.py")
    child = {"id": "uuid-2", "identifier": "DRE-2", "state": {"name": "Queued"},
             "parent": {"identifier": "DRE-1"},
             "labels": {"nodes": [{"name": "repo:agent-bureau-demo"},
                                  {"name": "needs-human"}]},
             "comments": {"pageInfo": {"hasNextPage": False}, "nodes": [
                 {"body": stamp, "createdAt": "2026-10-19T11:00:00.000Z"}]}}
    # The pass reads through the read door (DRE-9554): the board, then the
    # epic's lane moves.
    mp.setattr(repo_held_epics.door_reads, "board", lambda lanes, **_kw: [epic, child])
    mp.setattr(repo_held_epics.door_reads, "lane_history", lambda ids, **_kw: [
        {"identifier": "DRE-1", "history": {"pageInfo": {"hasNextPage": False}, "nodes": [
            {"createdAt": "2026-10-19T10:00:00.000Z", "fromState": None,
             "toState": {"name": "In Progress"}}]}}])

    holds = sweep_holds.SweepHolds(
        cap=0, cap_source="the caller's reconcile stub .github/workflows/reconcile.yml",
        stub_path=".github/workflows/reconcile.yml",
        stub_comment="HELD at 0 — this sandbox builds nothing until the CEO lifts it.",
        intake_hold=None, max_wip_held=True, intake_held=False, held=True)
    _card_recorder(mp)
    repo_held_epics.hold_pass("agent-bureau-demo", holds)


@site("proof-gap-filed", "proof-gap-filed")
def _drive_proof_gap_filed(mp):
    """The PROOF close's fix card (DRE-7952): a closed PROOF card with one
    out-of-reach row and no receipt on its thread, so the first comment the
    filer posts is the receipt naming the card it filed. Frozen from its
    first render: there was no earlier wording to read it off."""
    import proof_gap  # noqa: PLC0415 — only this driver needs it

    mp.setattr(proof_gap.linear_ops, "find_open", lambda _title: None)
    mp.setattr(proof_gap.linear_ops, "create_card", lambda *_a, **_k: {
        "identifier": "DRE-3", "url": "https://linear.app/dreadnoughtfoundry/issue/DRE-3/x"})
    _card_recorder(mp)
    proof_gap.file_fix_card(
        "DRE-1", "DRE-2", "https://github.com/dreadnought-foundry/bureau-pipeline/pull/7",
        [("The nightly reads the repo variable", "out-of-reach",
          "Not observed. cause: out-of-reach — `gh variable get` answered 403")],
        repo_slug="bureau-pipeline", records=[])


def _infra_question_board(mp, fingerprint: str):
    """One open delete question on agent-bureau's console surface, asked at
    commit 3b11dec for `fingerprint`, its thread empty; and the recorder."""
    import infra_question  # noqa: PLC0415 — only these drivers need it

    sha = "3b11dec6" + "4f" * 16
    description = (f"🛑 infra-delete-question: console at {sha[:7]} · base=console/v1.4.0 · "
                   f"fingerprint={fingerprint}\n\n- ConsoleStack/LegacyQueue "
                   f"(AWS::SQS::Queue, removed)\ncommit: {sha}\nRun: https://x/runs/1")
    node = {"identifier": "DRE-1", "description": description,
            "title": "agent-bureau: console infrastructure delete waits for the CEO — 1 resource(s)",
            "createdAt": "2026-12-12T18:00:00.000Z", "state": {"name": "Green Light"},
            "comments": {"pageInfo": {"hasNextPage": False}, "nodes": []}}
    mp.setattr(infra_question.linear_ops, "repo_cards_by_title_prefix",
               lambda *_a, **_k: [{**node, "state": "Green Light"}])
    mp.setattr(infra_question.door_reads, "cards", lambda *_a, **_k: [node])
    mp.setattr(infra_question.linear_ops, "viewer_id", lambda: "user-pipeline")
    mp.setattr(infra_question.linear_ops, "create_card", lambda *_a, **_k: {
        "identifier": "DRE-3", "url": "https://linear.app/dreadnoughtfoundry/issue/DRE-3/x"})

    def record(_identifier, body, *_flags):
        raise _Posted(body)
    mp.setattr(infra_question.linear_ops, "cmd_comment", record)
    return infra_question


_INFRA_STOP = {"stack": "ConsoleStack", "logical_id": "LegacyQueue", "type": "AWS::SQS::Queue",
               "action": "Remove", "replacement": None, "why": "removed"}


@site("infra-delete-question-move", "infra-delete-question-move")
def _drive_infra_question_moved(mp):
    """The delete question moved to a newer commit of the same release
    (DRE-10165): the card asked at 3b11dec, asked again at 9c0ffee. Frozen
    from its first render: there was no earlier wording to read it off."""
    infra_question = _infra_question_board(mp, "a1" * 32)
    infra_question.ask(repo="agent-bureau", surface="console", base="console/v1.4.0",
                       sha="9c0ffee1" + "2d" * 16, fingerprint="a1" * 32,
                       stops=[_INFRA_STOP], recommendation="hold", run_url="https://x/runs/2",
                       descends=lambda _sha, _of: True)


@site("infra-delete-supersede", "infra-delete-supersede")
def _drive_infra_question_superseded(mp):
    """The delete question superseded by a new one for different deletes in
    the same release (DRE-10165): the new card is filed, then the old one is
    told. Frozen from its first render: there was no earlier wording to read
    it off."""
    infra_question = _infra_question_board(mp, "b2" * 32)
    infra_question.ask(repo="agent-bureau", surface="console", base="console/v1.4.0",
                       sha="3b11dec6" + "4f" * 16, fingerprint="a1" * 32,
                       stops=[_INFRA_STOP], recommendation="hold", run_url="https://x/runs/2",
                       descends=lambda _sha, _of: True)


def _mandate_intake_recorder(mp):
    """The mandate Intake exit posts through the `lops` it is handed, which
    is the module's own `linear_ops` in production; the recorder stands in
    for exactly that call."""
    import mandate_intake  # noqa: PLC0415 — only these drivers need it

    def posted(_identifier, body, *_flags):
        raise _Posted(body)

    return mandate_intake, SimpleNamespace(
        cmd_comment=posted, comment_records=lambda *_a, **_k: [])


@site("mandate-intake", "mandate-intake")
def _drive_mandate_intake(mp):
    """The mandate Intake exit's live move (DRE-10083): the receipt is the
    first write, before the cycle and the lane. Frozen from its first
    render: there was no earlier wording to read it off."""
    import mandate  # noqa: PLC0415

    mandate_intake, lops = _mandate_intake_recorder(mp)
    signed = mandate.Mandate(
        initiative="Loops", epics=2, cards_per_epic=12, repos=("bureau-pipeline",),
        ends=mandate.STANDING, kept_acts=(), standing=True, comment_id="m1",
        signed_at="2026-11-01T16:00:00.000Z")
    mandate_intake._move(lops, "DRE-1", {"id": "uuid-1", "identifier": "DRE-1"},
                         signed, "a1b2c3d4", "cycle-uuid-42")


@site("mandate-intake-replay", "mandate-intake-replay")
def _drive_mandate_intake_replay(mp):
    """The window replay posted on `post_on` (DRE-10083), over a window with
    no Intake proposal in it, at a fixed config so a later change to the
    committed window is not read as a reworded receipt. Frozen from its
    first render: there was no earlier wording to read it off."""
    import delegated_acts  # noqa: PLC0415
    import groom_memory  # noqa: PLC0415

    mandate_intake, lops = _mandate_intake_recorder(mp)
    cfg = delegated_acts.config()
    cfg["window"] = {"from": "2026-11-10", "to": "2026-12-09",
                     "zone": "America/Los_Angeles"}
    cfg["post_on"] = "DRE-2"
    mp.setattr(mandate_intake.delegated_acts, "config", lambda *_a, **_k: cfg)
    mp.setattr(groom_memory, "STANDING_CARDS", ("DRE-3",))
    mandate_intake.replay(post=True, lops=lops, env={"GROOM_PROPOSAL_CARD": "DRE-4"})


def _self_answer_recorder(mp):
    import self_answer  # noqa: PLC0415 — only these drivers need it

    def posted(_identifier, text, *_flags):
        raise _Posted(text)

    mp.setattr(self_answer.linear_ops, "cmd_comment", posted)
    return self_answer


@site("self-answer", "self-answer")
def _drive_self_answer(mp):
    """The self-answer's receipt (DRE-10082): the build agent's question took
    its own recommendation under the mandate. Frozen from its first render:
    there was no earlier wording to read it off."""
    self_answer = _self_answer_recorder(mp)
    self_answer.answer("DRE-1", initiative="Loops", label="Keep it a week",
                       why="the export can be switched back on in a minute.",
                       asked_at=datetime(2026, 12, 12, 15, 0, tzinfo=UTC))


@site("self-answer-replay", "self-answer-replay")
def _drive_self_answer_replay(mp):
    """The self-answer's window replay (DRE-10082), over a window that holds
    no card, with no draft and no mandate comment, so the fingerprint is the
    committed window's alone. Frozen from its first render."""
    import admission  # noqa: PLC0415
    import delegated_acts  # noqa: PLC0415
    import door_reads  # noqa: PLC0415
    import mandate  # noqa: PLC0415

    self_answer = _self_answer_recorder(mp)
    mp.setattr(delegated_acts, "draft_mandates", lambda: {})
    mp.setattr(mandate, "read", lambda *_a, **_k: {})
    mp.setattr(door_reads, "linear_cards", lambda *_a, **_k: [])
    mp.setattr(door_reads, "linear_lane_history", lambda *_a, **_k: [])
    mp.setattr(admission, "read_between", lambda *_a, **_k: [])
    self_answer.replay(post=True, now=datetime(2026, 12, 12, 20, 0, tzinfo=UTC))


def _infra_deploy_desk(mp):
    """The deploy driver's deferral card on agent-bureau's console surface,
    open with no comment, and the recorder (DRE-10150)."""
    import infra_deploy  # noqa: PLC0415 — only these drivers need it

    mp.setattr(infra_deploy.linear_ops, "find_open_prefix",
               lambda _prefix: {"identifier": "DRE-2", "comments": {"nodes": []}})

    def record(_identifier, body, *_flags):
        raise _Posted(body)
    mp.setattr(infra_deploy.linear_ops, "cmd_comment", record)
    return infra_deploy


@site("infra-deploy-ask", "infra-deploy-ask")
def _drive_infra_deploy_asked(mp):
    """The deploy stopped and asked on DRE-3, so the open deferral card is
    told where the question is (DRE-10150). Frozen from its first render:
    there was no earlier wording to read it off."""
    infra_deploy = _infra_deploy_desk(mp)
    infra_deploy._note_asked(key="agent-bureau", surface="console", sha="3b11dec6" + "4f" * 16,
                             card="DRE-3", out=lambda _line: None)


@site("infra-deploy-failure", "infra-deploy-failure")
def _drive_infra_deploy_failed(mp):
    """The deploy's apply failed its smoke checks and rolled back, on the
    first try at the commit (DRE-10150). Frozen from its first render: there
    was no earlier wording to read it off."""
    infra_deploy = _infra_deploy_desk(mp)
    mp.setattr(infra_deploy, "read_runs", lambda *_a: [])
    infra_deploy._fail(
        repo="dreadnought-foundry/agent-bureau", key="agent-bureau", surface="console",
        sha="3b11dec6" + "4f" * 16, step="smoke",
        what="`infra-apply-failed: smoke — the health check went red`",
        production=infra_deploy._ROLLED_BACK, question=None, branch="main",
        env={"GITHUB_RUN_ID": "48600000002", "GITHUB_REPOSITORY": "dreadnought-foundry/agent-bureau",
             "GITHUB_SERVER_URL": "https://github.com"},
        out=lambda _line: None)


@site("infra-deploy-start", "infra-deploy-start")
def _drive_infra_deploy_started(mp):
    """The train started the console's infrastructure deploy at 3b11dec, so
    the open deferral card is told it runs by itself (DRE-10151). Frozen from
    its first render: there was no earlier wording to read it off."""
    import release_train  # noqa: PLC0415 — only this driver needs it

    mp.setattr(release_train.linear_ops, "find_open_prefix",
               lambda _prefix: {"identifier": "DRE-2", "description": "",
                                "comments": {"nodes": []}})

    def record(_identifier, body, *_flags):
        raise _Posted(body)
    mp.setattr(release_train.linear_ops, "cmd_comment", record)
    release_train._note_started(
        key="agent-bureau", surface="console", sha="3b11dec6" + "4f" * 16,
        url="https://github.com/dreadnought-foundry/agent-bureau/actions/runs/48600000003")


def _infra_approval_pass(mp, tmp: Path, answer: str):
    """One pass of the sweep's infra approval step (DRE-10155) over one
    delete question for agent-bureau's console surface, answered `answer` in
    Linear by the CEO, with the recorder in place of the comment write."""
    import infra_approval  # noqa: PLC0415 — only these drivers need it
    import infra_question  # noqa: PLC0415

    release = tmp / "release.json"
    release.write_text(json.dumps({"surfaces": {"console": {
        "tag_series": ["console-v*"], "paths": [], "script": "infra/release.sh",
        "infra": {"script": "infra/infra.sh"}}}}), encoding="utf-8")
    title = "agent-bureau: console infrastructure delete waits for the CEO — 1 resource(s)"
    node = {"identifier": "DRE-3", "title": title, "state": {"name": "Green Light"},
            "labels": {"nodes": [{"name": "repo:agent-bureau"}, {"name": "no-code"}]},
            "description": ("🛑 infra-delete-question: console at 3b11dec · "
                            "base=console/v1.4.0 · fingerprint=" + "a1" * 32 + "\n\n"
                            "commit: 3b11dec6" + "4f" * 16),
            "comments": {"pageInfo": {"hasNextPage": False}, "nodes": [
                {"body": answer, "createdAt": "2026-12-12T18:30:00.000Z",
                 "user": {"id": "user-ceo"}}]}}
    mp.setattr(infra_approval.door_reads, "board", lambda *_a, **_k: [node])
    mp.setattr(infra_approval.linear_ops, "viewer_id", lambda: "user-pipeline")
    mp.setattr(infra_approval.linear_ops, "cmd_state", lambda *_a, **_k: True)
    mp.setattr(infra_question, "ceo_ids", lambda: frozenset({"user-ceo"}))
    mp.setattr(infra_approval, "dispatch", lambda *_a, **_k: (
        "https://github.com/dreadnought-foundry/agent-bureau/actions/runs/48600000004"))

    def record(_identifier, body, *_flags):
        raise _Posted(body)
    mp.setattr(infra_approval.linear_ops, "cmd_comment", record)
    infra_approval.run(repo="dreadnought-foundry/agent-bureau", slug="agent-bureau",
                       data_path=release, branch="main", out=lambda _line: None)


@site("infra-deploy-dispatch", "infra-deploy-dispatch")
def _drive_infra_deploy_dispatched(mp):
    """The CEO answered deploy on DRE-3, so the sweep started the console's
    deploy at 3b11dec (DRE-10155). Frozen from its first render: there was no
    earlier wording to read it off."""
    import tempfile  # noqa: PLC0415

    with tempfile.TemporaryDirectory() as tmp:
        _infra_approval_pass(mp, Path(tmp), "deploy")


@site("infra-delete-hold", "infra-delete-hold")
def _drive_infra_delete_held(mp):
    """The CEO answered hold on DRE-3, so the sweep canceled it (DRE-10155).
    Frozen from its first render: there was no earlier wording to read it
    off."""
    import tempfile  # noqa: PLC0415

    with tempfile.TemporaryDirectory() as tmp:
        _infra_approval_pass(mp, Path(tmp), "hold")


#: The groomer's cancellation inside a live mandate (DRE-10084): four acts,
#: each driven through the real posting function of scripts/mandate_cancel.py
#: at a fixed clock. Frozen from their first render: there was no earlier
#: wording to read them off.
_MANDATE_NOW = datetime(2026, 12, 12, 20, 0, tzinfo=UTC)


def _mandate_ops(**extra):
    def posted(_identifier, text, *_flags):
        raise _Posted(text)
    return SimpleNamespace(cmd_comment=posted, **extra)


@site("mandate-cancel", "mandate-cancel")
def _drive_mandate_cancel(mp):
    import mandate_cancel  # noqa: PLC0415 — only these drivers need it
    mandate_cancel.cancel(
        "DRE-1", initiative="Loops", reason="shipped already under DRE-90", week=11, cap=10,
        check="Verified against main: **obsolete** — the export was retired in PR 812; "
              "scripts/export.py:3 — removed",
        restore_days=30, now=_MANDATE_NOW, lops=_mandate_ops())


@site("mandate-cancel-restored", "mandate-cancel-restored")
def _drive_mandate_cancel_restored(mp):
    import mandate_cancel  # noqa: PLC0415
    import spoken_thread  # noqa: PLC0415
    receipt = ("🗑 mandate-cancel: DRE-1 — canceled by the groomer under the mandate of "
               "Loops; restorable until 2027-01-11 PT\n**From:** Intake")
    mp.setattr(spoken_thread, "read", lambda _card: [spoken_thread.Voice(
        spoken_thread.PIPELINE, "the pipeline", "2026-12-10T20:00:00Z", receipt)])
    card = {"id": "uuid-1", "identifier": "DRE-1", "state": {"name": "Canceled"},
            "archivedAt": None}
    mandate_cancel.restore("DRE-1", "dispatch", now=_MANDATE_NOW, restore_days=30,
                           lops=_mandate_ops(get_issue=lambda *_a, **_k: card,
                                             reopen_canceled=lambda *_a, **_k: True))


@site("mandate-cancel-tally", "mandate-cancel-tally")
def _drive_mandate_cancel_tally(mp):
    import mandate_cancel  # noqa: PLC0415
    mandate_cancel.post_tally(_mandate_ops(), "DRE-2", "abc1234def",
                              {"Loops": ["DRE-1", "DRE-3"], "Growth": ["DRE-4"]})


@site("mandate-cancel-replay", "mandate-cancel-replay")
def _drive_mandate_cancel_replay(mp):
    import mandate_cancel  # noqa: PLC0415
    mp.setenv("GROOM_PROPOSAL_CARD", "DRE-2")
    mandate_cancel.replay(post=True, now=_MANDATE_NOW, lops=_mandate_ops(
        comment_records=lambda *_a, **_k: []))


#: The seven-day success reading (DRE-10442): two acts, each driven through
#: `success_reading.run` at a fixed clock and a fixed config, with every read
#: stubbed so the driver stops at the `linear_ops.cmd_comment` write. 00:30 PST
#: on 2026-12-09, so yesterday is 2026-12-08. Frozen from their first render:
#: there was no earlier wording to read them off.
_READING_NOW = datetime(2026, 12, 9, 8, 30, tzinfo=UTC)
_READING_CFG = {
    "card": "DRE-9946", "threshold_card": "DRE-9960",
    "threshold_line": "Hand-work threshold: at most 5 cards",
    "acts_max": 0, "mandated_done_min": 1, "hand_work_max": 5, "board_late_hours": 6,
    "day1_search_days": 7, "give_up_days": 30,
}


def _reading_seams(mp, thread: list[dict]):
    """DRE-9946's thread is `thread`; DRE-9960 carries the threshold, recorded
    on 2026-11-28; the write raises `_Posted`."""
    import success_reading  # noqa: PLC0415 — only these drivers need it

    threshold = {"body": "Plan\n\n- Hand-work threshold: at most 5 cards (today: 3)",
                 "authored_by_pipeline": True, "created_at": "2026-11-28T18:30:00Z"}

    def records(identifier, *, whole_thread=False):
        return [dict(r) for r in (thread if identifier == "DRE-9946" else [threshold])]

    def posted(_identifier, body, *_flags):
        raise _Posted(body)

    mp.setattr(success_reading.linear_ops, "comment_records", records)
    mp.setattr(success_reading.linear_ops, "cmd_comment", posted)
    return success_reading


@site("success-reading-day", "success-reading-day")
def _drive_success_reading_day(mp):
    """A thread with no day posted and one live day, 2026-12-08, the first
    since the daily run started: the pass posts it as day 1."""
    import ceo_identity_acts  # noqa: PLC0415
    import mandate  # noqa: PLC0415
    import person_waits  # noqa: PLC0415

    sr = _reading_seams(mp, [])
    first_run = "2026-12-07T18:00:00Z"
    lines = ("self-answer: live — 0 questions read, 0 answered, 0 left for the CEO",
             "mandate-intake: live — proposal p-1: 0 rows under a mandate, 0 moved",
             "mandate-cancel: live — proposal p-1: 0 Cancel rows under a mandate, 0 canceled")

    def gh(argv):
        if argv[:3] == ["gh", "run", "list"] and "success-reading.yml" in argv:
            before = argv[argv.index("--created") + 1][1:]
            return json.dumps([{"databaseId": 1, "createdAt": first_run}]
                              if first_run < before else [])
        if argv[:3] == ["gh", "run", "list"]:
            return json.dumps([{"databaseId": 101, "event": "schedule", "status": "completed",
                                "conclusion": "success", "createdAt": "2026-12-08T16:39:00Z"}])
        assert argv == ["gh", "run", "view", "101", "--log"], argv
        return "".join(f"read\tstep\t2026-12-08T16:39:01.0000000Z {x}\n" for x in lines)

    signed = mandate.Mandate(
        initiative="Loops", epics=2, cards_per_epic=12, repos=("bureau-pipeline",),
        ends=mandate.STANDING, kept_acts=(), standing=True, comment_id="m1",
        signed_at="2026-11-01T16:00:00.000Z")
    mp.setattr(sr, "_gh", gh)
    mp.setattr(sr.ceo_identity_acts, "day", lambda on: {
        "day": on.isoformat(), "total": 0, "acts": [],
        "by_kind": {k: 0 for k in ceo_identity_acts.KINDS},
        "not_read": ceo_identity_acts.not_read()})
    mp.setattr(sr, "read_completed", lambda day: [
        {"identifier": "DRE-100", "labels": {"nodes": [{"name": "repo:bureau-pipeline"}]}}])
    mp.setattr(sr.delegated_acts, "mandates_for",
               lambda cards, *, on: {c["identifier"]: signed for c in cards})
    mp.setattr(sr.person_waits, "read", lambda day, now: {
        "hand_work": {"count": 2}, "limits": person_waits.LIMITS, "waiting": [
            {"card": "DRE-301", "lane": "Green Light", "on_list": True, "why": "Green Light",
             "when": "at the reading"},
            {"card": "DRE-302", "lane": "Hand-work", "on_list": True, "why": "kept act aws",
             "when": "at the reading"}]})
    sr.run(post=True, now=_READING_NOW, cfg=dict(_READING_CFG))


@site("success-reading-verdict", "success-reading-verdict")
def _drive_success_reading_verdict(mp):
    """A thread already carrying days 1 to 7, 2026-12-02 to 2026-12-08, each
    met on all five conditions: the pass reads nothing more and posts the
    verdict."""
    import pipeline_act as acts  # noqa: PLC0415

    conditions = ("no off-list card", "acts by his identities", "mandated Done", "Hand-work",
                  "acts live")
    thread = [{"body": acts.receipt("success-reading-day", "\n".join(
        [f"📏 success-reading: day {n} of 7 — 2026-12-0{n + 1} PT", "", "Conditions:",
         *(f"- {c}: met" for c in conditions)])), "authored_by_pipeline": True,
        "created_at": f"2026-12-0{n + 2}T08:30:00Z"} for n in range(1, 8)]
    sr = _reading_seams(mp, thread)

    def no_gh(argv):
        raise AssertionError(f"the verdict pass reads no run: {argv}")

    mp.setattr(sr, "_gh", no_gh)
    sr.run(post=True, now=_READING_NOW, cfg=dict(_READING_CFG))


#: The hygiene agent's seventeen acts (DRE-5368, DRE-6180, DRE-6451, DRE-8648, DRE-8650, DRE-9294). The core composes every one of
#: them through `hygiene.receipt` and posts it through its one comment seam,
#: `hygiene.send`; WHICH act a pass takes is a lane module's decision, and the
#: lanes are sibling cards. So each driver hands the real seam the receipt a
#: lane would, at a fixed cause, evidence and clock, and the capture pins the
#: wording the core gives it — first rendered here, like the proof hold above.
HYGIENE_ACTS = (
    "hygiene-gate-redispatch", "hygiene-branch-refresh", "hygiene-check-rerun",
    "hygiene-decision-needed", "hygiene-pr-close", "hygiene-resend-to-planning",
    "hygiene-card-close", "hygiene-proof-close", "hygiene-triage-return",
    "hygiene-review-move", "hygiene-card-cancel", "hygiene-cause-name",
    "hygiene-hold-clear", "hygiene-triage-alarm", "hygiene-blocker-owner-notice",
    "hygiene-hand-step-class", "hygiene-hold-end",
)


def _hygiene_driver(act: str):
    def drive(mp):
        import hygiene  # noqa: PLC0415 — only these drivers need it

        def posted(_identifier, text, *_flags):
            raise _Posted(text)

        mp.setattr(hygiene.linear_ops, "cmd_comment", posted)
        card = {"id": "uuid-1", "identifier": "DRE-1",
                "labels": {"nodes": []}, "children": {"nodes": []}}
        now = datetime(2026, 9, 30, 21, 5, tzinfo=UTC)
        body = hygiene.receipt(act, "the cause a lane read", ["run 1", "PR #7"], now)
        hygiene.send(hygiene.linear_comment(card, body), None)
    return drive


for _act in HYGIENE_ACTS:
    site(f"hygiene/{_act}", _act)(_hygiene_driver(_act))


# --------------------------------------------------------------------------- #
# 1. the body survives byte-identical, and the trailer is appended             #
# --------------------------------------------------------------------------- #


def _frozen() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


class TestEveryPythonSiteEmitsItsTrailer:
    def test_the_capture_exists(self):
        assert FIXTURE.exists(), (
            "the byte-identical proof is a capture of the live wording, not an "
            "assertion about it"
        )

    @pytest.mark.parametrize("site_id", sorted(SITES))
    def test_the_body_is_byte_identical_and_the_trailer_is_appended(self, site_id):
        act, _ = SITES[site_id]
        expected = _frozen()["python"][site_id]
        posted = _drive(site_id)
        trailer = pipeline_act.trailer(act)
        assert posted == f"{expected}\n\n{trailer}", (
            f"{site_id}: the live wording changed. The body a receipt carries "
            "is its idempotency key and its budget counter — rewording one "
            "makes every in-flight receipt invisible."
        )
        assert posted.startswith(expected)
        assert len(posted) == len(expected) + 2 + len(trailer)

    @pytest.mark.parametrize("site_id", sorted(SITES))
    def test_the_trailer_names_this_site_s_act(self, site_id):
        act, _ = SITES[site_id]
        fields = pipeline_act.read_trailer(_drive(site_id))
        assert fields is not None, f"{site_id} posts no trailer at all"
        assert fields["act"] == act
        assert fields["tag"] == pipeline_act.tag(act)

    def test_every_python_emitted_act_has_a_site(self):
        """No act declared as emitted from a `scripts/` file may go undriven —
        otherwise the guard proves the call site is wrapped and nothing proves
        what it posts.

        The one exception is an act nothing POSTS yet: a pure decision module
        that composes a body and hands it back, whose wiring into the sweep is
        a sibling card. There is no write to record, so there is nothing to
        drive. It is `check_act_receipts.pending_acts()` — derived from "no
        file that posts has heard of this act", never a list here — so the
        exemption closes by itself when the wiring lands (DRE-3433).
        """
        pending = check_act_receipts.pending_acts()
        driven = {act for act, _ in SITES.values()}
        for name in pipeline_act.acts():
            emitter = pipeline_act.record(name)["emits"]["file"]
            if emitter.startswith("scripts/") and name not in pending:
                assert name in driven, f"{name} is emitted from {emitter} and never driven"

    def test_nothing_driven_here_is_exempt(self):
        """The two halves cannot both be true of one act, and saying so out
        loud is what stops the exemption quietly swallowing a real site: an act
        with a driver is an act something posts."""
        pending = check_act_receipts.pending_acts()
        for act, _ in SITES.values():
            assert act not in pending, (
                f"{act} has a driver here and is exempt as posted-by-nothing — "
                "one of the two is wrong"
            )


# --------------------------------------------------------------------------- #
# 2. the four acts emitted from workflow YAML                                  #
# --------------------------------------------------------------------------- #


# site id -> the act it emits. Two of these acts have a second wording (the
# conflict-mode variant of the push marker), and a capture of only one of them
# leaves the other free to drift.
WORKFLOW_SITES = {
    "conflict-agent-dispatched": "conflict-agent-dispatched",
    "fix-attempt-landed/fix": "fix-attempt-landed",
    "fix-attempt-landed/conflict": "fix-attempt-landed",
    "fix-attempt-disputed": "fix-attempt-disputed",
    "run-failure-diagnosed": "run-failure-diagnosed",
}


class TestEveryWorkflowSiteEmitsItsTrailer:
    @pytest.mark.parametrize("site_id", sorted(WORKFLOW_SITES))
    def test_the_shell_body_is_still_the_live_wording(self, site_id):
        """Frozen at the source: the exact literal the workflow posted before
        this card must still be there, exactly once."""
        act = WORKFLOW_SITES[site_id]
        literal = _frozen()["workflow"][site_id]
        text = pipeline_act._source(pipeline_act.record(act)["emits"]["file"])
        assert text.count(literal) == 1, (
            f"{site_id}: the shell body changed. It is byte-identical or it is "
            "a different receipt."
        )

    @pytest.mark.parametrize("act", sorted(set(WORKFLOW_SITES.values())))
    def test_the_workflow_composes_it_through_the_writer(self, act):
        text = pipeline_act._source(pipeline_act.record(act)["emits"]["file"])
        assert f"receipt {act}" in text or f"--act={act}" in text or f"--act {act}" in text, (
            f"{act} is posted without composing through pipeline_act.receipt()"
        )

    def test_the_receipt_cli_appends_the_trailer_and_nothing_else(self, tmp_path):
        """The seam the workflows use. A shell body reaches the writer through
        this CLI, so what it does to the body is the same question the Python
        sites answer — and the answer must be the same one."""
        body = "  \U0001f6a8 leading space, inner  gap, no trailing newline  "
        out = tmp_path / "receipt.md"
        r = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "pipeline_act.py"), "receipt",
             "fix-attempt-landed", "--body", body, "--out", str(out)],
            capture_output=True, text=True, cwd=str(ROOT), check=False,
        )
        assert r.returncode == 0, r.stdout + r.stderr
        written = out.read_text(encoding="utf-8")
        assert written == f"{body}\n\n{pipeline_act.trailer('fix-attempt-landed')}"

    def test_the_receipt_cli_refuses_an_unknown_act(self, tmp_path):
        r = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "pipeline_act.py"), "receipt",
             "no-such-act", "--body", "x", "--out", str(tmp_path / "o.md")],
            capture_output=True, text=True, cwd=str(ROOT), check=False,
        )
        assert r.returncode != 0
        assert not (tmp_path / "o.md").exists(), (
            "a refused receipt must write nothing — a half-written file would "
            "be posted as if it were composed"
        )

    # --body-file (DRE-8779): a body over 128 KiB cannot be one argument, so
    # the shell callers pipe it in. What reaches --out must not depend on
    # which way the body came.
    _BODY = "\U0001f6d1 a hold body\n\nwith a blank line, inner  gap, and a trailing newline\n"

    def _receipt(self, tmp_path, *args, stdin=None):
        out = tmp_path / "receipt.md"
        r = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "pipeline_act.py"), "receipt",
             "fix-attempt-disputed", *args, "--out", str(out)],
            input=stdin, capture_output=True, text=True, cwd=str(ROOT), check=False,
        )
        return r, out

    def test_the_receipt_cli_reads_the_body_from_a_file(self, tmp_path):
        given, by_arg = self._receipt(tmp_path, "--body", self._BODY)
        assert given.returncode == 0, given.stdout + given.stderr
        expected = by_arg.read_bytes()
        by_arg.unlink()
        body = tmp_path / "body.md"
        body.write_text(self._BODY, encoding="utf-8")
        r, out = self._receipt(tmp_path, f"--body-file={body}")
        assert r.returncode == 0, r.stdout + r.stderr
        assert out.read_bytes() == expected

    def test_the_receipt_cli_reads_the_body_from_stdin(self, tmp_path):
        given, by_arg = self._receipt(tmp_path, "--body", self._BODY)
        assert given.returncode == 0, given.stdout + given.stderr
        expected = by_arg.read_bytes()
        by_arg.unlink()
        r, out = self._receipt(tmp_path, "--body-file=-", stdin=self._BODY)
        assert r.returncode == 0, r.stdout + r.stderr
        assert out.read_bytes() == expected

    @pytest.mark.parametrize("args", [
        ("--body", "x", "--body-file=-"),
        (),
    ], ids=["both", "neither"])
    def test_the_receipt_cli_takes_exactly_one_body(self, tmp_path, args):
        r, out = self._receipt(tmp_path, *args, stdin="x")
        assert r.returncode != 0
        assert not out.exists(), "a refused receipt must write nothing"

    def test_the_receipt_cli_writes_nothing_when_the_file_is_missing(self, tmp_path):
        r, out = self._receipt(tmp_path, f"--body-file={tmp_path / 'absent.md'}")
        assert r.returncode != 0
        assert not out.exists(), "a refused receipt must write nothing"

    def test_linear_ops_comment_composes_when_an_act_is_named(self):
        """The card-side seam, used by the conflict sweep and the medic."""
        import linear_ops

        sent = {}
        original = linear_ops.gql

        def fake_gql(query, variables=None, **_kw):
            if "commentCreate" in query:
                sent["body"] = variables["input"]["body"]
                return {"commentCreate": {"success": True}}
            return original(query, variables)

        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(linear_ops, "gql", fake_gql)
            mp.setattr(linear_ops, "_comment_target", lambda _i: "uuid")
            linear_ops.cmd_comment("DRE-1", "a body", "--act=fix-attempt-landed")
        assert sent["body"] == (
            "a body\n\n" + pipeline_act.trailer("fix-attempt-landed")
        )

    def test_linear_ops_comment_is_unchanged_without_an_act(self):
        """Nothing existing is deleted, and nothing existing changes shape: a
        comment that names no act is posted exactly as it always was."""
        import linear_ops

        sent = {}
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(linear_ops, "gql", lambda q, v=None, **_kw: sent.update(
                body=v["input"]["body"]) or {"commentCreate": {"success": True}})
            mp.setattr(linear_ops, "_comment_target", lambda _i: "uuid")
            linear_ops.cmd_comment("DRE-1", "a body")
        assert sent["body"] == "a body"
