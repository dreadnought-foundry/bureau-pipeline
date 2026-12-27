"""RED-first tests for DRE-3144 — refresh a PR's merge ref once when `main`
has fixed the fault it is red on.

THE BUG (live, 2026-09-02 00:00-00:23 PT). agent-bureau PRs #2240 and #2241
went red on `Console backend (pytest)` because of a fault on `main`
(DRE-2962). The fix merged to `main` at 00:02. Both stayed red anyway: their
CI had run against a merge ref computed BEFORE the fix, and nothing in the
pipeline recomputes a merge ref when `main` moves. `gh run rerun` re-runs the
same jobs against the SAME merge commit, so only a new head helps. Both moved
only when an operator ran `gh pr update-branch` by hand at 00:23 — #2240 with
a critic APPROVE already sitting behind a failure that no longer existed.

FIX UNDER TEST — `reconcile.refresh_stale_merge_refs()`, a FULL-sweep backstop
sitting beside the conflict sweep. The DECISION is not retested here: it is
`scripts/stale_merge_ref.py` (DRE-3138) and `tests/test_stale_merge_ref.py`
owns it. What this file pins is the WRAPPER — which PRs it reads, what it
writes, under which token, how often, and what it says afterwards:

  1. behind_by > 0 + head red only on checks red on the merge base and green
     on the `main` tip -> exactly one `PUT …/update-branch` carrying
     `expected_head_sha` = the head that was read, then ONE PR receipt and
     ONE card receipt, both composed through `pipeline_act.receipt()`.
  2. Idempotent per `main` commit: a receipt already carrying
     `stale-merge-ref-refresh @<main sha>`, or `behind_by == 0`, writes
     nothing at all.
  3. A failure that is GREEN on the merge base, and that `main` never went
     red on since, is the PR's own defect (the fix loop owns it); a failure
     still RED on `main` belongs to the Red-Main Repair loop. Neither is
     refreshed. One `main` went red on after the merge base and is green on
     again IS refreshed (DRE-6513), off paged, by-name reads cached for the
     sweep.
  4. Budgets: STALE_MERGE_REFRESH_CAP lifetime refreshes per PR (0 is the
     operator's fleet-wide off switch), STALE_MERGE_REFRESH_SWEEP_CAP per
     sweep, oldest PR first — every refresh is a full CI run and possibly a
     critic run (the DRE-2049 burst lesson).
  5. Skipped before any compare read: non-`agent/`, draft, DIRTY (the
     conflict sweep owns it) and human-parked PRs. An unreadable compare or
     check-runs read is UNEVALUATED — skipped, never refreshed (DRE-2034).
  6. The DRE-1254 discipline on the write: a failed PUT posts no receipt,
     lands in `_write_failures` and takes the sweep red; a receipt that fails
     after a 202 is recorded too, and the PUT is not repeated.
  7. Vendor boundary Q1 (`standards/vendor-boundaries.md`): the PUT and the
     PR comment run under the sweep's default `GH_TOKEN` — the App token,
     whose `synchronize` event `qa-review.yml`'s `allowed_bots` admits. A
     `GH_DISPATCH_TOKEN`-authored update would fire NO workflows at all.

Run: cd bureau-pipeline && python3 -m pytest tests/test_reconcile_stale_merge_ref.py -v
"""
from __future__ import annotations

import json
import os
import urllib.parse
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/agent-bureau")
os.environ.setdefault("REPO_SLUG", "agent-bureau")
os.environ.setdefault("GH_TOKEN", "ghs_app")

import pipeline_act  # noqa: E402
import reconcile  # noqa: E402
import stale_merge_ref  # noqa: E402

HEAD = "a" * 40
MAIN = "c" * 40
BASE = "b" * 40  # the merge base — `main` before it moved
OTHER_MAIN = "d" * 40
MID = "e" * 40   # a `main` merge between the merge base and the tip

RED_CHECK = "Console backend (pytest)"
ACT = "merge-ref-refreshed"


@pytest.fixture(autouse=True)
def _product_repo(monkeypatch):
    monkeypatch.setattr(reconcile, "REPO", "dreadnought-foundry/agent-bureau")
    monkeypatch.setattr(reconcile, "REPO_SLUG", "agent-bureau")
    reconcile._write_failures.clear()
    reconcile._read_failures.clear()
    reconcile._degraded.clear()
    yield
    reconcile._write_failures.clear()
    reconcile._read_failures.clear()
    reconcile._degraded.clear()


# --------------------------------------------------------------------------
# fixtures: the payloads GitHub actually returns
# --------------------------------------------------------------------------
def _pr(number=2240, sha=HEAD, branch="agent/DRE-2962-console", comments=(),
        mstate="BLOCKED", draft=False, base="main"):
    return {
        "number": number,
        "isCrossRepository": False,
        "headRefName": branch,
        "headRefOid": sha,
        "baseRefName": base,
        "mergeStateStatus": mstate,
        "isDraft": draft,
        "comments": list(comments),
    }


def _compare(behind=2, base_sha=BASE, main_sha=MAIN):
    return {
        "behind_by": behind,
        "ahead_by": 3,
        "merge_base_commit": {"sha": base_sha},
        "base_commit": {"sha": main_sha},
    }


def _checks(*runs):
    return {"total_count": len(runs), "check_runs": list(runs)}


def _red(name=RED_CHECK):
    return {"name": name, "status": "completed", "conclusion": "failure"}


def _green(name=RED_CHECK):
    return {"name": name, "status": "completed", "conclusion": "success"}


def _refresh_receipt(main_sha=MAIN, author="agent-bureau-bot"):
    """The sweep's own receipt, as the next sweep reads it back."""
    return {
        "author": {"login": author},
        "body": pipeline_act.receipt(ACT, stale_merge_ref.receipt_detail(
            pr_number=2240, head_sha=HEAD, main_sha=main_sha, base_sha=BASE,
            inherited=[RED_CHECK], used=1, cap=3,
        )),
    }


def _state(prs, compare=None, head=None, base=None, main=None, put_rc=0,
           comment_rc=0, window=None, listing=None, compares=None,
           threads=None, heads=None):
    """Everything the fake `gh` answers with, keyed the way the sweep asks.

    `prs` is the open listing in the order gh answers it; a `--limit` cuts it
    there, as gh does. `window` maps a `main` merge behind the tip to its check
    runs, newest first: the default listing walks tip -> each of them -> the
    merge base, so with no `window` the tip alone is the window. `listing`
    replaces that walk outright (an exception makes the listing read fail).
    `compares` maps a head sha to its own compare payload, `heads` a head sha
    to its own check runs, and `threads` a pull-request number to its WHOLE
    comment thread (an exception makes that read fail)."""
    return {
        "prs": list(prs),
        "threads": dict(threads or {}),
        "heads": dict(heads or {}),
        "compare": compare if compare is not None else _compare(),
        "compares": dict(compares or {}),
        "head": head if head is not None else _checks(_red()),
        "base": base if base is not None else _checks(_red()),
        "main": main if main is not None else _checks(_green()),
        "window": dict(window or {}),
        "listing": listing,
        "put_rc": put_rc,
        "comment_rc": comment_rc,
        "gh": [],
        "puts": [],
        "pr_comments": [],
        "card_comments": [],
    }


def _walk(tip, behind, base=BASE):
    """The `commits?sha=<tip>` listing: tip -> behind... -> base, by first
    parent, with a pull request's own commit on every merge's second parent."""
    chain = [tip, *behind, base]
    listing = []
    for index, sha in enumerate(chain[:-1]):
        side = f"{index:02d}" + "f" * 38
        listing.append({"sha": sha, "parents": [{"sha": chain[index + 1]},
                                                {"sha": side}]})
        listing.append({"sha": side, "parents": [{"sha": chain[index + 1]}]})
    listing.append({"sha": base, "parents": [{"sha": "0" * 40}]})
    return listing


def _query(path):
    return urllib.parse.parse_qs(urllib.parse.urlsplit(path).query)


def _only(payload, name):
    """What GitHub answers a `check_name=` read with: that name's runs only."""
    if isinstance(payload, Exception):
        return payload
    return _checks(*[r for r in payload["check_runs"] if r["name"] == name])


def _run_factory(state):
    """The gh calls this backstop makes, and nothing else. Every call records
    the env it was handed, so the token question is answerable by test."""

    def fake_run(argv, **kwargs):
        assert argv[0] == "gh", f"unexpected call: {argv}"
        env = kwargs.get("env")
        state["gh"].append({"argv": list(argv), "env": env})
        if argv[1] == "pr" and argv[2] == "list":
            listed = state["prs"]
            if "--limit" in argv:
                listed = listed[:int(argv[argv.index("--limit") + 1])]
            return SimpleNamespace(
                returncode=0, stdout=json.dumps(listed), stderr="")
        if argv[1] == "pr" and argv[2] == "view":
            thread = state["threads"].get(int(argv[3]))
            if thread is None:
                raise AssertionError(f"unexpected whole-thread read: {argv}")
            return _answer(thread if isinstance(thread, Exception)
                           else {"comments": thread})
        if argv[1] == "pr" and argv[2] == "comment":
            body = argv[argv.index("--body") + 1]
            state["pr_comments"].append({"argv": list(argv), "body": body,
                                         "env": env})
            return SimpleNamespace(
                returncode=state["comment_rc"], stdout="",
                stderr="HTTP 403" if state["comment_rc"] else "")
        if argv[1] == "api" and "-X" in argv and "PUT" in argv:
            state["puts"].append({"argv": list(argv), "env": env})
            return SimpleNamespace(
                returncode=state["put_rc"],
                stdout="" if state["put_rc"] else
                       '{"message":"Updating pull request branch."}',
                stderr="HTTP 422" if state["put_rc"] else "")
        if argv[1] == "api" and "/contents/.github/bureau/conflict-paths.json" in argv[2]:
            # The drawing reader's declaration read (DRE-10898): this repo
            # declares no drawings, so the refresh goes on as it always has.
            return SimpleNamespace(returncode=1, stdout="",
                                   stderr="gh: Not Found (HTTP 404)")
        if argv[1] == "api" and "/compare/" in argv[2]:
            head = argv[2].rsplit("...", 1)[1]
            return _answer(state["compares"].get(head, state["compare"]))
        if argv[1] == "api" and "/check-runs" in argv[2]:
            sha = argv[2].split("/commits/")[1].split("/")[0]
            names = _query(argv[2]).get("check_name")
            if not names:  # only the head is read whole
                return _answer(state["heads"].get(sha, state["head"]))
            # Anything that is neither the merge base nor a named window
            # commit IS the `main` tip — the flap fixture walks several.
            if sha == BASE:
                payload = state["base"]
            else:
                payload = state["window"].get(sha, state["main"])
            return _answer(_only(payload, names[0]))
        if argv[1] == "api" and "/commits?" in argv[2]:
            listing = state["listing"]
            if listing is None:
                tip = _query(argv[2])["sha"][0]
                listing = _walk(tip, list(state["window"]))
            return _answer(listing)
        raise AssertionError(f"unexpected gh call: {argv}")

    def _answer(payload):
        if isinstance(payload, Exception):
            return SimpleNamespace(returncode=1, stdout="", stderr="HTTP 502")
        return SimpleNamespace(returncode=0, stdout=json.dumps(payload),
                               stderr="")

    return fake_run


def _sweep(state, parked=False, cap=None, sweep_cap=None):
    """Run refresh_stale_merge_refs() once against `state`. `parked` is a
    bool for every card, or a callable answering it per card; every card the
    park gate reads is recorded in `state["park_reads"]` — that read is a
    Linear request (DRE-10707)."""
    state.setdefault("park_reads", [])

    def park_read(identifier):
        state["park_reads"].append(identifier)
        return parked(identifier) if callable(parked) else parked

    patches = []
    if cap is not None:
        patches.append(patch.object(reconcile, "STALE_MERGE_REFRESH_CAP", cap))
    if sweep_cap is not None:
        patches.append(patch.object(
            reconcile, "STALE_MERGE_REFRESH_SWEEP_CAP", sweep_cap))
    with patch.object(
        reconcile.subprocess, "run", side_effect=_run_factory(state)
    ), patch.object(
        reconcile, "card_parked_for_human", side_effect=park_read
    ), patch.object(
        reconcile.linear_ops, "cmd_comment",
        side_effect=lambda ident, *rest: state["card_comments"].append(
            (ident, rest[0] if rest else "")),
    ):
        for p in patches:
            p.start()
        try:
            reconcile.refresh_stale_merge_refs()
        finally:
            for p in reversed(patches):
                p.stop()
    return state


def _compare_reads(state):
    return [c for c in state["gh"] if "/compare/" in " ".join(c["argv"])]


# --------------------------------------------------------------------------
# 1. the headline: one refresh, one PR receipt, one card receipt
# --------------------------------------------------------------------------
def test_main_fixed_the_fault_so_the_merge_ref_is_refreshed_once():
    """ACCEPTANCE (the epic's headline): behind_by 2, head red only on a
    check also red on the merge base and green on the `main` tip -> exactly
    one update-branch PUT carrying the head that was read."""
    state = _sweep(_state([_pr()]))
    assert len(state["puts"]) == 1, (
        "exactly one update-branch call — the whole remedy #2240 waited 21 "
        "minutes for a human to type"
    )
    argv = state["puts"][0]["argv"]
    assert f"repos/{reconcile.REPO}/pulls/2240/update-branch" in argv
    assert f"expected_head_sha={HEAD}" in argv, (
        "expected_head_sha makes a concurrent push a 422, never an update of "
        "a head we never read"
    )


def test_both_receipts_carry_the_trailer_and_the_main_bound_marker():
    """ACCEPTANCE: one PR receipt and one card receipt, both ending in the
    `📎 pipeline-act: merge-ref-refreshed …` trailer and both carrying
    `stale-merge-ref-refresh @<main sha>` — the idempotency key the next
    sweep reads back."""
    state = _sweep(_state([_pr()]))
    assert len(state["pr_comments"]) == 1, "one receipt on the pull request"
    assert len(state["card_comments"]) == 1, "mirrored onto the linked card"
    ident, card_body = state["card_comments"][0]
    assert ident == "DRE-2962", "the receipt lands on the branch's card"
    for body in (state["pr_comments"][0]["body"], card_body):
        assert stale_merge_ref.marker(MAIN) in body, (
            "the marker binds the refresh to the `main` commit it moved onto"
        )
        trailer = pipeline_act.read_trailer(body)
        assert trailer and trailer["act"] == ACT
        assert trailer["tag"] == stale_merge_ref.REFRESH_TAG
        assert body.rstrip().endswith(pipeline_act.trailer(ACT))


def test_the_card_keeps_the_long_body_and_the_pr_gets_the_short_note():
    """DRE-10707: the console reads the card, so the card keeps the whole
    `receipt_detail` body; the pull request gets the one-line note."""
    state = _sweep(_state([_pr()]))
    card_body = state["card_comments"][0][1]
    assert card_body == pipeline_act.receipt(ACT, stale_merge_ref.receipt_detail(
        pr_number=2240, head_sha=HEAD, main_sha=MAIN, base_sha=BASE,
        inherited=[RED_CHECK], used=1, cap=reconcile.STALE_MERGE_REFRESH_CAP,
        evidence=[{"check": RED_CHECK, "base_red": True, "red_sha": BASE,
                   "green_sha": MAIN}],
    ))
    assert state["pr_comments"][0]["body"] != card_body


# --------------------------------------------------------------------------
# 2. idempotent per `main` commit
# --------------------------------------------------------------------------
def test_a_receipt_for_this_main_sha_stops_the_next_sweep():
    """ACCEPTANCE: the same PR on the next sweep, receipt present for that
    `main` sha -> no PUT, no comment."""
    state = _sweep(_state([_pr(comments=[_refresh_receipt()])]))
    assert state["puts"] == [], "at most one refresh per `main` commit"
    assert state["pr_comments"] == [] and state["card_comments"] == []


def test_a_current_branch_is_never_refreshed():
    """ACCEPTANCE: behind_by 0 -> no PUT, no comment. After a refresh the
    head moves and `behind_by` reads 0, so the rule cannot fire twice for one
    `main` commit even before the receipt is readable."""
    state = _sweep(_state([_pr()], compare=_compare(behind=0)))
    assert state["puts"] == []
    assert state["pr_comments"] == [] and state["card_comments"] == []


def test_a_forged_receipt_cannot_suppress_the_refresh():
    """DRE-1998 discipline: only WORKER-BOT receipts are read back, so a
    forger cannot freeze a branch behind a fake refresh."""
    state = _sweep(_state([_pr(comments=[_refresh_receipt(author="mallory")])]))
    assert len(state["puts"]) == 1


# --------------------------------------------------------------------------
# 3. whose fault is it — the two failures that are NOT refreshed
# --------------------------------------------------------------------------
def test_a_failure_green_on_the_merge_base_is_the_prs_own_defect():
    """ACCEPTANCE: the fix loop owns it — no PUT, no comment."""
    state = _sweep(_state([_pr()], base=_checks(_green())))
    assert state["puts"] == []
    assert state["pr_comments"] == [] and state["card_comments"] == []


def test_a_failure_still_red_on_the_main_tip_is_not_refreshed():
    """ACCEPTANCE: the Red-Main Repair loop owns it, and a refresh would only
    re-inherit the failure."""
    state = _sweep(_state([_pr()], main=_checks(_red())))
    assert state["puts"] == []
    assert state["pr_comments"] == [] and state["card_comments"] == []


def test_mains_check_still_running_is_not_a_green_light():
    """`main`'s CI unfinished is an unfinished sentence — try again next
    sweep, never refresh onto it."""
    state = _sweep(_state([_pr()], main=_checks(
        {"name": RED_CHECK, "status": "in_progress", "conclusion": None})))
    assert state["puts"] == []


def test_a_green_merge_behind_an_in_flight_tip_is_read():
    """DRE-6513: on a busy day the tip is nearly always in flight (#3444).
    The merge behind it is `main` too, and it is green."""
    state = _sweep(_state([_pr()], main=_checks(
        {"name": RED_CHECK, "status": "in_progress", "conclusion": None}),
        window={MID: _checks(_green())}))
    assert len(state["puts"]) == 1


# --------------------------------------------------------------------------
# 3b. DRE-6513 — `main` went red after the merge base and is green again
# --------------------------------------------------------------------------
def test_main_red_one_merge_back_and_green_at_the_tip_is_refreshed():
    """#3457 on 2026-10-09: green on its merge base, but `main` went red on
    the same check one merge later and is green again — `main`'s fault."""
    state = _sweep(_state([_pr()], base=_checks(_green()),
                          window={MID: _checks(_red())}))
    assert len(state["puts"]) == 1
    assert f"expected_head_sha={HEAD}" in state["puts"][0]["argv"]
    assert len(state["pr_comments"]) == 1
    body = state["card_comments"][0][1]  # the evidence rides the card's body
    assert f"`main` went red on it at `{MID[:8]}`" in body
    assert f"is green on it at `{MAIN[:8]}`" in body


def _check_run_reads(state):
    return [c["argv"][2] for c in state["gh"]
            if c["argv"][1] == "api" and "/check-runs" in c["argv"][2]]


def _listing_reads(state):
    return [c["argv"][2] for c in state["gh"]
            if c["argv"][1] == "api" and "/commits?" in c["argv"][2]]


def test_every_check_runs_read_is_paged_and_named():
    """The check-runs reads saw the first 30 runs only, and a `main` commit
    carries hundreds — #3397's red merge-base run was never seen."""
    state = _sweep(_state([_pr()], base=_checks(_green()),
                          window={MID: _checks(_red())}))
    reads = _check_run_reads(state)
    head = [r for r in reads if f"/commits/{HEAD}/" in r]
    assert head == [f"repos/{reconcile.REPO}/commits/{HEAD}/check-runs"
                    "?per_page=100"]
    named = [r for r in reads if r not in head]
    assert len(named) == 3, named  # merge base, tip, the merge behind it
    for path in named:
        query = _query(path)
        assert query["check_name"] == [RED_CHECK], path
        assert query["per_page"] == ["100"], path
        assert " " not in path, "the check name is URL-encoded"
    assert _listing_reads(state) == [
        f"repos/{reconcile.REPO}/commits?sha={MAIN}&per_page=100"]
    for call in state["gh"]:
        joined = " ".join(call["argv"])
        assert "actions/" not in joined, "the App token cannot read actions/"
        assert call["argv"][1:3] != ["run", "rerun"]


def test_reads_are_shared_across_one_sweep():
    """Three pull requests behind one tip, one failing check: one listing,
    and each (sha, check name) read once."""
    heads = ["1" * 40, "2" * 40, "3" * 40]
    prs = [_pr(number=2240 + i, sha=h, branch=f"agent/DRE-{2240 + i}-x")
           for i, h in enumerate(heads)]
    state = _sweep(_state(prs, base=_checks(_green()),
                          window={MID: _checks(_red())}))
    assert len(_listing_reads(state)) == 1
    named = [r for r in _check_run_reads(state) if "check_name=" in r]
    keys = [(r.split("/commits/")[1].split("/")[0], _query(r)["check_name"][0])
            for r in named]
    assert sorted(keys) == sorted({(BASE, RED_CHECK), (MAIN, RED_CHECK),
                                   (MID, RED_CHECK)}), keys
    assert len(state["puts"]) == 3


def test_two_tips_in_one_sweep_cost_two_listings():
    heads = ["1" * 40, "2" * 40]
    prs = [_pr(number=2240 + i, sha=h, branch=f"agent/DRE-{2240 + i}-x")
           for i, h in enumerate(heads)]
    state = _sweep(_state(prs, compares={
        heads[0]: _compare(main_sha=MAIN),
        heads[1]: _compare(main_sha=OTHER_MAIN),
    }))
    assert sorted(_listing_reads(state)) == sorted([
        f"repos/{reconcile.REPO}/commits?sha={MAIN}&per_page=100",
        f"repos/{reconcile.REPO}/commits?sha={OTHER_MAIN}&per_page=100",
    ])
    assert len(state["puts"]) == 2


def test_a_head_with_no_failing_check_reads_nothing_more():
    state = _sweep(_state([_pr()], head=_checks(_green())))
    assert _listing_reads(state) == []
    assert [r for r in _check_run_reads(state) if "check_name=" in r] == []
    assert len(_check_run_reads(state)) == 1, "the head, and nothing else"
    assert state["puts"] == []


# --------------------------------------------------------------------------
# 4. the budgets
# --------------------------------------------------------------------------
def test_main_flapping_three_times_spends_exactly_the_lifetime_cap():
    """ACCEPTANCE: three distinct `main` shas, each fixing the check, with
    STALE_MERGE_REFRESH_CAP=3 -> three refreshes, then none."""
    seen = []
    receipts: list = []
    for index, main_sha in enumerate(("1" * 40, "2" * 40, "3" * 40, "4" * 40)):
        state = _state([_pr(comments=list(receipts))],
                       compare=_compare(main_sha=main_sha))
        state["main"] = _checks(_green())
        with patch.object(
            reconcile.subprocess, "run", side_effect=_run_factory(state)
        ), patch.object(
            reconcile, "card_parked_for_human", return_value=False
        ), patch.object(
            reconcile, "STALE_MERGE_REFRESH_CAP", 3
        ), patch.object(
            reconcile.linear_ops, "cmd_comment",
            side_effect=lambda i, *r: state["card_comments"].append((i, r[0])),
        ):
            reconcile.refresh_stale_merge_refs()
        seen.append(len(state["puts"]))
        if state["pr_comments"]:
            receipts.append({"author": {"login": "agent-bureau-bot"},
                             "body": state["pr_comments"][0]["body"]})
    assert seen == [1, 1, 1, 0], (
        f"three refreshes then none at the lifetime cap of 3 — got {seen}"
    )


def test_cap_zero_is_the_operators_fleet_wide_off_switch():
    """ACCEPTANCE: STALE_MERGE_REFRESH_CAP=0 -> no refresh at all."""
    state = _sweep(_state([_pr()]), cap=0)
    assert state["puts"] == []
    assert state["pr_comments"] == [] and state["card_comments"] == []


def test_the_default_lifetime_cap_is_three():
    assert reconcile.STALE_MERGE_REFRESH_CAP == 3
    assert reconcile.STALE_MERGE_REFRESH_SWEEP_CAP == 3


def test_refreshes_are_paced_per_sweep_oldest_pr_first():
    """ACCEPTANCE: at most 3 refreshes in one sweep, oldest PR first — every
    refresh is a full CI run and possibly a critic run (DRE-2049)."""
    prs = [_pr(number=n, branch=f"agent/DRE-{n}-widget")
           for n in (2251, 2249, 2240, 2241, 2247)]
    state = _sweep(_state(prs))
    numbers = [int(a.split("/pulls/")[1].split("/")[0])
               for p in state["puts"] for a in p["argv"] if "/pulls/" in a]
    assert numbers == [2240, 2241, 2247], (
        f"three paced refreshes per sweep, oldest first — got {numbers}"
    )
    assert len(state["pr_comments"]) == 3


# --------------------------------------------------------------------------
# 5. who is skipped, and before which read
# --------------------------------------------------------------------------
@pytest.mark.parametrize("pr,why", [
    (_pr(branch="dependabot/pip/urllib3-2.5.0"), "not an agent branch"),
    (_pr(branch="repair/red-main"), "not a card branch"),
    (_pr(draft=True), "a draft"),
    (_pr(mstate="DIRTY"), "DIRTY — the conflict sweep owns it"),
])
def test_ineligible_prs_are_skipped_before_any_compare_read(pr, why):
    """ACCEPTANCE: skipped BEFORE the compare read — four `gh api` calls per
    PR is the cost this gate exists to avoid paying on a PR it cannot act on."""
    state = _sweep(_state([pr]))
    assert state["puts"] == [], why
    assert _compare_reads(state) == [], (
        f"{why}: no compare should have been read at all"
    )


def test_a_human_parked_card_is_never_refreshed():
    """The DRE-2024 discipline: a human owes this card an action, so no
    automation touches its branch. Since DRE-10707 the park gate is read on
    the refresh's own line — one Linear request per card about to be
    refreshed, not one per open pull request — so a parked pull request
    costs its decision's reads, and still gets no write and no note."""
    state = _sweep(_state([_pr()]), parked=True)
    assert state["puts"] == []
    assert state["pr_comments"] == [] and state["card_comments"] == []
    assert state["park_reads"] == ["DRE-2962"]
    assert len(_compare_reads(state)) == 1, "the price of reading the gate late"


@pytest.mark.parametrize("case", ["private", "card-unread"])
def test_a_private_fix_red_on_mains_fault_is_refreshed_like_any_other(case):
    """DRE-13652: no agent works on it, and a refresh sends none."""
    import private_fix

    full = f"🔎 QA Critic — VERDICT: APPROVE @{HEAD}\n\nfine"
    pr = _pr(comments=[{"author": {"login": "agent-bureau-qa-bot"}, "createdAt": "2026-09-01T00:00:00Z",
                        "body": private_fix.shorten(full, case, "")}])
    with patch.object(reconcile, "_ask_a_person", side_effect=AssertionError("nobody is asked")):
        assert len(_sweep(_state([pr]))["puts"]) == 1


def test_an_unreadable_compare_is_unevaluated_never_refreshed():
    """ACCEPTANCE (DRE-2034): a 403/502 is not "nothing to do" — skip, record,
    never act on fabricated data."""
    state = _sweep(_state([_pr()], compare=RuntimeError("502")))
    assert state["puts"] == []
    assert state["pr_comments"] == [] and state["card_comments"] == []
    assert reconcile._read_failures, (
        "an unreadable read is recorded so the sweep exits red and medic sees it"
    )


@pytest.mark.parametrize("side", ["head", "base", "main", "listing"])
def test_an_unreadable_check_runs_read_is_unevaluated(side):
    state = _sweep(_state([_pr()], **{side: RuntimeError("502")}))
    assert state["puts"] == []
    assert state["pr_comments"] == [] and state["card_comments"] == []
    assert reconcile._read_failures, (
        f"an unreadable {side} read is recorded, never read as nothing to do"
    )


def test_an_unreadable_window_read_behind_the_tip_is_unevaluated():
    state = _sweep(_state([_pr()], base=_checks(_green()),
                          window={MID: RuntimeError("502")}))
    assert state["puts"] == []
    assert state["pr_comments"] == [] and state["card_comments"] == []
    assert reconcile._read_failures


# --------------------------------------------------------------------------
# 6. the write discipline (DRE-1254)
# --------------------------------------------------------------------------
def test_a_failed_put_posts_no_receipt_and_takes_the_sweep_red():
    """ACCEPTANCE: PUT non-zero -> no receipt anywhere, `_write_failures`
    non-empty. A receipt for a refresh that never happened is the DRE-1254
    false-receipt class."""
    state = _sweep(_state([_pr()], put_rc=1))
    assert len(state["puts"]) == 1
    assert state["pr_comments"] == [] and state["card_comments"] == []
    assert reconcile._write_failures
    assert "2240" in reconcile._write_failures[0]


def test_a_failed_put_makes_main_exit_non_zero():
    """The write ledger is what turns the Actions run red for medic."""
    state = _state([_pr()], put_rc=1)
    mocks = {name: MagicMock() for name in (
        "drain_retiring_lanes", "unstick_conflicts", "retrigger_dead_heads",
        "flag_no_checks_prs", "flag_unowned_prs", "flag_unlanded_work",
        "fix_approved_but_red", "retry_dead_fix_runs", "report_dead_fix_runs",
        "redispatch_standing_verdicts",
        "restart_answered_blockers", "review_dependabot_prs", "card_dependabot_prs", "file_dependabot_takeovers", "settle_dependabot_takeovers",
        "recover_crashed_reviews", "check_dependabot_capacity",
        "report_intake_depth", "close_finished_epics", "promote_ready",
        "report_break_glass", "report_epic_growth", "report_fix_concurrency",
        "report_evicted_fix_runs", "rerun_runner_lost_ci", "resync_desynced_heads",
    )}
    mocks["flag_stranded"] = MagicMock(return_value=set())
    mocks["active_cards"] = MagicMock(return_value=[])
    with patch.multiple(reconcile, **mocks), patch.object(
        reconcile.subprocess, "run", side_effect=_run_factory(state)
    ), patch.object(
        reconcile, "card_parked_for_human", return_value=False
    ), patch.object(reconcile.linear_ops, "cmd_comment"):
        with pytest.raises(SystemExit):
            reconcile.main()


def test_a_receipt_that_fails_after_a_202_is_recorded_and_the_put_not_repeated():
    """ACCEPTANCE: the refresh DID happen — record the failed post, never
    re-PUT. The next sweep reads behind_by 0 and does nothing."""
    state = _sweep(_state([_pr()], comment_rc=1))
    assert len(state["puts"]) == 1, "the PUT is not repeated after a bad post"
    assert reconcile._write_failures
    assert any("2240" in f for f in reconcile._write_failures)


# --------------------------------------------------------------------------
# 7. vendor boundary Q1 — which identity makes the write
# --------------------------------------------------------------------------
def test_the_put_and_the_receipt_run_under_the_default_app_token():
    """ACCEPTANCE + premortem Q1: the resulting `pull_request: synchronize`
    must initiate as agent-bureau-bot, which qa-review.yml's allowed_bots
    admits. A `GH_DISPATCH_TOKEN` (github.token) authored update fires NO
    workflows at all, which is the whole point of the refresh."""
    state = _state([_pr()])
    with patch.dict(os.environ, {"GH_DISPATCH_TOKEN": "ghs_dispatch",
                                 "GH_TOKEN": "ghs_app"}), patch.object(
        reconcile.subprocess, "run", side_effect=_run_factory(state)
    ), patch.object(
        reconcile, "card_parked_for_human", return_value=False
    ), patch.object(
        reconcile.linear_ops, "cmd_comment",
        side_effect=lambda i, *r: state["card_comments"].append((i, r[0])),
    ):
        reconcile.refresh_stale_merge_refs()
    for call in state["puts"] + state["pr_comments"]:
        env = call["env"]
        assert env is None or env.get("GH_TOKEN") != "ghs_dispatch", (
            "the update-branch PUT and its receipt run under the App token"
        )


# --------------------------------------------------------------------------
# 8. where the backstop runs
# --------------------------------------------------------------------------
def test_the_full_sweep_runs_the_rule_right_after_the_conflict_sweep():
    """The cron sweep is where `main` is green — and the rule sits beside the
    conflict sweep because they answer the same "why is this PR stuck"."""
    order: list = []
    mocks = {name: MagicMock(side_effect=lambda n=name: order.append(n))
             for name in (
                 "drain_retiring_lanes", "unstick_conflicts",
                 "return_inherited_red_main_holds",
                 "refresh_stale_merge_refs", "retrigger_dead_heads",
                 "flag_no_checks_prs", "flag_unowned_prs", "flag_unlanded_work",
                 "fix_approved_but_red", "retry_dead_fix_runs",
                 "restart_answered_blockers", "review_dependabot_prs", "card_dependabot_prs", "file_dependabot_takeovers", "settle_dependabot_takeovers",
                 "recover_crashed_reviews", "check_dependabot_capacity",
                 "report_intake_depth")}
    mocks["flag_stranded"] = MagicMock(return_value=set())
    mocks["active_cards"] = MagicMock(return_value=[])
    for quiet in ("close_finished_epics", "promote_ready",
                  "report_break_glass", "report_epic_growth",
                  "report_fix_concurrency", "report_evicted_fix_runs"):
        mocks[quiet] = MagicMock()
    with patch.multiple(reconcile, **mocks):
        reconcile.main()
    assert "refresh_stale_merge_refs" in order
    # DRE-8849: the return of cards the medic held on a red `main` sits
    # between them, so a card it returns is refreshed on the same pass.
    assert order.index("return_inherited_red_main_holds") == \
        order.index("unstick_conflicts") + 1
    assert order.index("refresh_stale_merge_refs") == \
        order.index("return_inherited_red_main_holds") + 1, (
        "right after the conflict sweep and the return of held cards"
    )


def test_the_merge_event_sweep_does_not_run_the_rule():
    """`--conflicts-only` fires on the merge event, where `main`'s CI on the
    fixing commit has not finished — the decision would read `unevaluated`
    anyway, and a per-merge fan-out of update-branch PUTs is exactly the
    burst DRE-2049 warns about."""
    with patch.object(reconcile, "unstick_conflicts") as unstick, \
         patch.object(reconcile, "refresh_stale_merge_refs") as refresh:
        reconcile.main(conflicts_only=True)
    unstick.assert_called_once_with()
    refresh.assert_not_called()


# --------------------------------------------------------------------------
# 9. the contract with the module and the registry
# --------------------------------------------------------------------------
def test_the_tag_is_an_alias_never_a_second_literal():
    """The literal lives ONCE, in `stale_merge_ref.py` — the file the act
    registry declares as the emitter and reads the constant off."""
    assert reconcile.STALE_MERGE_REF_TAG is stale_merge_ref.REFRESH_TAG
    source = (Path(__file__).resolve().parent.parent
              / "scripts" / "reconcile.py").read_text(encoding="utf-8")
    assert f'"{stale_merge_ref.REFRESH_TAG}"' not in source, (
        "reconcile.py must not re-spell the tag as a literal"
    )


def test_the_registry_declares_the_act_the_way_the_contract_says():
    """The contract shared with DRE-3138 and DRE-3137, checked as data."""
    entry = pipeline_act.record(ACT)
    assert entry["tag"] == stale_merge_ref.REFRESH_TAG
    assert entry["kind"] == "recovery"
    assert entry["state"] == "dispatched"
    assert entry["next_actor"] == "qa-review.yml"
    assert entry["subscriber"] == "qa-review.yml"
    assert entry["discharges"] is None
    assert entry["adopted"] is True
    assert entry["emits"]["file"] == "scripts/stale_merge_ref.py"
    assert entry["emits"]["anchor"] == stale_merge_ref.ANCHOR_PHRASE
    # DRE-6513: both kinds of evidence a refresh now acts on.
    assert "red on its merge base" in entry["means"]
    assert "a `main` merge after it" in entry["means"]
    assert "green on now" in entry["means"]
    for cited in ("#2240", "#2241"):
        assert cited in entry["why"], (
            "the row names the incident it was written from"
        )


# --------------------------------------------------------------------------
# 10. DRE-10707 — every open pull request is read, approved ones first
# --------------------------------------------------------------------------
# 2026-12-14: DeltaSolv had 22 approved pull requests red on a failure its
# `main` had already fixed, and a person re-ran them one at a time. Two gaps
# in this code would leave such a pull request alone: the sweep listed only
# the newest 30 open pull requests, and its three refreshes a pass went to
# the oldest eligible ones whether or not the critic had approved them.
QA_BOT = "agent-bureau-qa-bot"
WORKER = "agent-bureau-bot"


def _approve(sha=HEAD):
    """The critic's APPROVE as the listing carries it — qa-bot authored."""
    return {"author": {"login": QA_BOT},
            "body": f"## QA Critic\n\nVERDICT: APPROVE @{sha}"}


def _changes(sha=HEAD):
    return {"author": {"login": QA_BOT},
            "body": f"## QA Critic\n\nVERDICT: REQUEST_CHANGES @{sha}"}


def _chatter(n, who="someone"):
    return [{"author": {"login": who}, "body": f"note {i}"} for i in range(n)]


def _put_numbers(state):
    return [int(a.split("/pulls/")[1].split("/")[0])
            for p in state["puts"] for a in p["argv"] if "/pulls/" in a]


def _api_reads(state):
    """Every per-pull-request GitHub read the decision made — the listing and
    the whole-thread reads are the listing's, not the decision's."""
    return [c["argv"] for c in state["gh"]
            if c["argv"][1] == "api" and "PUT" not in c["argv"]]


def test_the_oldest_of_45_open_pull_requests_is_read_and_refreshed():
    """ACCEPTANCE: 45 open pull requests, gh answering newest first, and the
    only eligible one is the oldest — beyond the newest 30 the sweep used to
    list. It is read, and refreshed."""
    numbers = list(range(1045, 1000, -1))  # newest first, as gh answers
    prs = [_pr(number=n, branch=f"agent/DRE-{n}-x", draft=n != 1001)
           for n in numbers]
    state = _sweep(_state(prs))
    assert _put_numbers(state) == [1001], (
        "the oldest open pull request is past the newest 30 and must still "
        f"be read — got {_put_numbers(state)}"
    )
    listing = [c["argv"] for c in state["gh"] if c["argv"][1:3] == ["pr", "list"]]
    assert len(listing) == 1
    argv = listing[0]
    assert argv[argv.index("--limit") + 1] == str(reconcile.OPEN_PR_LISTING_CEILING)


def test_a_thread_past_the_first_page_is_read_whole_for_approval_and_marker():
    """ACCEPTANCE: gh's listing answers a thread's first 100 comments only.
    #2250's newest APPROVE and #2245's own refresh marker for this `main`
    commit both sit past that page. The refresh reads both: #2250 is ordered
    as approved — ahead of the older, unapproved #2240 — and #2245 is not
    refreshed a second time for the same `main` commit."""
    first_page = _chatter(100)
    approved_whole = [*first_page, *_chatter(5), _changes(), _approve()]
    marked_whole = [*first_page, *_chatter(5),
                    {"author": {"login": WORKER},
                     "body": _refresh_receipt()["body"]}]
    prs = [
        _pr(number=2250, branch="agent/DRE-2250-x", comments=first_page),
        _pr(number=2245, branch="agent/DRE-2245-x", comments=first_page),
        _pr(number=2240, branch="agent/DRE-2240-x"),
    ]
    state = _sweep(_state(prs, threads={2250: approved_whole,
                                        2245: marked_whole}), sweep_cap=1)
    assert _put_numbers(state) == [2250], (
        "the APPROVE past the first page orders #2250 first — got "
        f"{_put_numbers(state)}"
    )
    state = _sweep(_state(prs, threads={2250: approved_whole,
                                        2245: marked_whole}), sweep_cap=3)
    assert 2245 not in _put_numbers(state), (
        "the marker past the first page says #2245 was already refreshed "
        "onto this `main` commit"
    )
    assert sorted(_put_numbers(state)) == [2240, 2250]


def test_a_thread_that_cannot_be_read_whole_is_not_refreshed():
    """ACCEPTANCE: a pull request whose full thread read failed carries
    THREAD_UNREADABLE. Its approval and its marker are reads of that thread,
    so it is skipped with one line naming it, before any API read, and gets
    no note. The listing has already put it on the rail."""
    prs = [_pr(number=2240, comments=_chatter(100))]
    out = []
    with patch("builtins.print", side_effect=lambda *a, **k: out.append(
            " ".join(str(x) for x in a))):
        state = _sweep(_state(prs, threads={2240: RuntimeError("502")}))
    assert state["puts"] == []
    assert state["pr_comments"] == [] and state["card_comments"] == []
    assert _api_reads(state) == [], "skipped before any API read"
    assert ("stale-merge-ref: PR #2240 — its full comment thread could not be "
            "read; not refreshed") in out, out
    assert any(f.startswith("stale-merge-ref: PR #2240 has")
               for f in reconcile._write_failures), reconcile._write_failures


def test_a_rate_limited_pass_decides_the_oldest_first():
    """ACCEPTANCE: gh answers newest first, and the reads are refused for
    quota from the third eligible pull request on. The two OLDEST are decided
    and refreshed; every other one is degraded with the next-sweep line."""
    numbers = [2245, 2244, 2243, 2242, 2241, 2240]
    prs = [_pr(number=n, branch=f"agent/DRE-{n}-x") for n in numbers]
    real = reconcile._MergeRefReads.decide
    asked: list = []

    def limited(self, pr):
        asked.append(pr["number"])
        if len(asked) >= 3:
            raise reconcile.ReconcileRateLimited(
                "HTTP 403: API rate limit exceeded")
        return real(self, pr)

    with patch.object(reconcile._MergeRefReads, "decide", limited):
        state = _sweep(_state(prs))
    assert asked[:2] == [2240, 2241], f"oldest first — got {asked}"
    assert _put_numbers(state) == [2240, 2241]
    for n in (2242, 2243, 2244, 2245):
        assert any(e.startswith(f"stale-merge-ref: PR #{n} ")
                   and "the next sweep retries it" in e
                   for e in reconcile._degraded), (n, reconcile._degraded)
    assert not reconcile._read_failures and not reconcile._write_failures


def test_what_each_pull_request_costs_in_reads():
    """ACCEPTANCE: a pull request skipped before the reads costs none; one
    whose head has no failing check costs exactly one compare and one page
    of its head's check runs."""
    green_head = "9" * 40
    prs = [_pr(number=2241, sha=green_head, branch="agent/DRE-2241-x"),
           _pr(number=2240, draft=True)]
    state = _sweep(_state(prs, heads={green_head: _checks(_green())}))
    reads = _api_reads(state)
    assert len(reads) == 2, reads
    assert reads[0][2] == f"repos/{reconcile.REPO}/compare/main...{green_head}"
    assert reads[1][2] == (f"repos/{reconcile.REPO}/commits/{green_head}/"
                           "check-runs?per_page=100")
    assert state["puts"] == []


def test_approved_pull_requests_are_refreshed_first_then_oldest_first():
    """ACCEPTANCE: more eligible pull requests than the per-pass cap, mixed
    approved and unapproved — approved first, oldest first within each."""
    approved = {2251, 2247}
    prs = [_pr(number=n, branch=f"agent/DRE-{n}-x",
               comments=[_approve()] if n in approved else [_changes()])
           for n in (2251, 2249, 2247, 2241, 2240)]
    state = _sweep(_state(prs), sweep_cap=4)
    assert _put_numbers(state) == [2247, 2251, 2240, 2241], _put_numbers(state)


def test_a_rejected_head_after_an_approve_is_not_ordered_as_approved():
    """The NEWEST critic verdict decides, read the way fix_approved_but_red
    reads it: an APPROVE followed by a REQUEST_CHANGES is not approved."""
    prs = [_pr(number=2250, branch="agent/DRE-2250-x",
               comments=[_approve(), _changes()]),
           _pr(number=2240, branch="agent/DRE-2240-x")]
    state = _sweep(_state(prs), sweep_cap=1)
    assert _put_numbers(state) == [2240]


def test_a_forged_approve_does_not_jump_the_line():
    """Only the qa-bot's verdict counts (DRE-1998), as in fix_approved_but_red."""
    forged = {"author": {"login": "mallory"},
              "body": f"## QA Critic\n\nVERDICT: APPROVE @{HEAD}"}
    prs = [_pr(number=2250, branch="agent/DRE-2250-x", comments=[forged]),
           _pr(number=2240, branch="agent/DRE-2240-x")]
    state = _sweep(_state(prs), sweep_cap=1)
    assert _put_numbers(state) == [2240]


def test_the_pr_note_is_one_line_then_the_trailer():
    """ACCEPTANCE: the note on the pull request is one line of prose opening
    with the marker, naming the inherited checks and saying the branch was
    updated onto the repaired `main` — then the act's trailer, nothing else.
    The card still carries the full receipt_detail body."""
    state = _sweep(_state([_pr()]))
    body = state["pr_comments"][0]["body"]
    lines = [line for line in body.splitlines() if line.strip()]
    assert len(lines) == 2, lines
    note, trailer = lines
    assert note.startswith(stale_merge_ref.marker(MAIN))
    assert RED_CHECK in note
    assert "updated onto the repaired `main`" in note
    assert trailer == pipeline_act.trailer(ACT)
    assert body == pipeline_act.receipt(ACT, note)
    card = state["card_comments"][0][1]
    assert stale_merge_ref.ANCHOR_PHRASE in card
    assert "What it costs, plainly" in card


@pytest.mark.parametrize("comments", [[], [_approve()]],
                         ids=["unapproved", "approved"])
def test_a_check_main_was_never_red_on_is_never_refreshed(comments):
    """ACCEPTANCE: `own` is not touched, approved or not — approval decides
    only the order, never whether a pull request qualifies."""
    state = _sweep(_state([_pr(comments=comments)], base=_checks(_green())))
    assert state["puts"] == []
    assert state["pr_comments"] == [] and state["card_comments"] == []


def test_two_passes_after_one_recovery_refresh_each_pull_request_once():
    """ACCEPTANCE: pass 1 refreshes onto `main` MAIN. On pass 2 `main` has
    moved to a newer green commit, and the refreshed head's checks are
    running — or failing on its own. Nothing is refreshed again."""
    newer = "f" * 40
    refreshed = "4" * 40
    first = _sweep(_state([_pr(comments=[_approve()])]))
    assert _put_numbers(first) == [2240]
    receipt = {"author": {"login": WORKER},
               "body": first["pr_comments"][0]["body"]}
    for head_runs in (_checks({"name": RED_CHECK, "status": "in_progress",
                               "conclusion": None}),
                      _checks(_red())):
        second = _sweep(_state(
            [_pr(sha=refreshed, comments=[_approve(), receipt])],
            compare=_compare(behind=1, base_sha=MAIN, main_sha=newer),
            heads={refreshed: head_runs},
            base=_checks(_green()), main=_checks(_green())))
        assert second["puts"] == [], head_runs
        assert second["pr_comments"] == [] and second["card_comments"] == []


def test_the_refresh_dispatches_no_agent():
    """ACCEPTANCE: the only writes are the update-branch PUT and the note —
    no workflow run, no repository dispatch, no fix agent."""
    prs = [_pr(number=n, branch=f"agent/DRE-{n}-x",
               comments=[_approve()] if n % 2 else [])
           for n in (2243, 2242, 2241, 2240)]
    state = _sweep(_state(prs))
    for call in state["gh"]:
        argv = call["argv"]
        assert argv[1] in ("pr", "api"), argv
        if argv[1] == "pr":
            assert argv[2] in ("list", "view", "comment"), argv
        joined = " ".join(argv)
        assert "dispatches" not in joined and "workflow" not in joined, argv
        if "PUT" in argv:
            assert argv[argv.index("PUT") + 1].endswith("/update-branch")
            assert any(a.startswith("expected_head_sha=") for a in argv)
            assert call["env"] is None, "the sweep's default token"


def _skip_cases():
    return [
        ("not an agent branch", dict(branch="dependabot/pip/x-1"), {}),
        ("a draft", dict(draft=True), {}),
        ("DIRTY", dict(mstate="DIRTY"), {}),
        ("THREAD_UNREADABLE", dict(comments=_chatter(100)),
         {"threads": {2240: RuntimeError("502")}}),
        ("no head", dict(sha=""), {}),
        ("no base", dict(base=""), {}),
    ]


@pytest.mark.parametrize("why,pr_kwargs,extra", _skip_cases(),
                         ids=[c[0] for c in _skip_cases()])
def test_every_skip_comes_before_any_read_and_out_of_the_sort(why, pr_kwargs, extra):
    """ACCEPTANCE: each per-pull-request skip is taken before any API read
    for that pull request, and a skipped pull request never reaches the list
    the approved-first sort orders — a later card adds its own skip there
    and must not see it put back in line."""
    sorted_in: list = []
    real = reconcile._stale_merge_ref_order

    def spy(eligible):
        sorted_in.append([pr["number"] for pr, _ in eligible])
        return real(eligible)

    kept_head = "5" * 40
    skipped = _pr(number=2240, **pr_kwargs)
    kept = _pr(number=2241, sha=kept_head, branch="agent/DRE-2241-x")
    # The kept pull request's head is red on a check `main` was red on and
    # is green on now, read in two reads it alone makes: its compare and its
    # head's check runs. Every other read would be the skipped one's.
    state = _state([skipped, kept], threads=extra.get("threads"))
    with patch.object(reconcile, "_stale_merge_ref_order", spy):
        _sweep(state)
    per_pr = [a for a in _api_reads(state)
              if "/compare/" in a[2] or "check_name=" not in a[2]
              and "/check-runs" in a[2]]
    assert [a[2] for a in per_pr] == [
        f"repos/{reconcile.REPO}/compare/main...{kept_head}",
        f"repos/{reconcile.REPO}/commits/{kept_head}/check-runs?per_page=100",
    ], f"{why}: the skipped pull request was read: {per_pr}"
    assert sorted_in == [[2241]], f"{why}: {sorted_in}"
    assert _put_numbers(state) == [2241], why


# --------------------------------------------------------------------------
# 10b. DRE-10707 — what a pass costs does not grow with the open count
# --------------------------------------------------------------------------
# The critic's REQUEST_CHANGES on PR #1795 (head 3e0dae3d): with every open
# pull request listed, the park gate read one Linear card for each one that
# cleared the cheap skips — 120 open pull requests, 120 Linear requests a
# pass, for at most three refreshes — and the GitHub reads grew with the open
# count too. A Linear failure reads as parked, so a spent Linear bucket would
# have refreshed nothing at all. These pin both costs.
def _compare_numbers(state):
    """The pull requests whose decision was read, in the order read: the
    compare names the head sha, and these tests give each its own."""
    by_sha = {pr["headRefOid"]: pr["number"] for pr in state["prs"]}
    return [by_sha[a[2].rsplit("...", 1)[1]] for a in _api_reads(state)
            if "/compare/" in a[2]]


def _own_heads(numbers, red=True):
    """One head sha per pull request, red on the inherited check (or green)."""
    shas = {n: f"{n:040d}" for n in numbers}
    heads = {sha: _checks(_red() if red else _green()) for sha in shas.values()}
    return shas, heads


def test_linear_park_reads_do_not_grow_with_the_open_pull_requests():
    """120 open pull requests, every one eligible: the park gate reads the
    cards of the three it refreshes, not 120. The read is a Linear request,
    and a pass may refresh only STALE_MERGE_REFRESH_SWEEP_CAP of them."""
    numbers = list(range(1120, 1000, -1))  # newest first, as gh answers
    shas, heads = _own_heads(numbers)
    prs = [_pr(number=n, sha=shas[n], branch=f"agent/DRE-{n}-x")
           for n in numbers]
    state = _sweep(_state(prs, heads=heads))
    assert len(state["puts"]) == reconcile.STALE_MERGE_REFRESH_SWEEP_CAP
    assert state["park_reads"] == ["DRE-1001", "DRE-1002", "DRE-1003"], (
        "one Linear read per pull request about to be refreshed — got "
        f"{len(state['park_reads'])}"
    )


def test_a_parked_pull_request_does_not_take_a_refresh_slot():
    """The park gate runs on the refresh's own line: a human-parked card is
    passed over and the next eligible pull request takes the slot. It costs
    its decision's reads and its card's read, and gets no note."""
    numbers = [2244, 2243, 2242, 2241, 2240]
    shas, heads = _own_heads(numbers)
    prs = [_pr(number=n, sha=shas[n], branch=f"agent/DRE-{n}-x",
               comments=[_approve()] if n == 2240 else [])
           for n in numbers]
    out: list = []
    with patch("builtins.print", side_effect=lambda *a, **k: out.append(
            " ".join(str(x) for x in a))):
        state = _sweep(_state(prs, heads=heads),
                       parked=lambda card: card == "DRE-2240")
    assert _put_numbers(state) == [2241, 2242, 2243]
    assert state["park_reads"] == ["DRE-2240", "DRE-2241", "DRE-2242", "DRE-2243"]
    assert 2240 in _compare_numbers(state), "decided before its card is read"
    assert not any("2240" in c["argv"][3] for c in state["pr_comments"])
    assert not any(ident == "DRE-2240" for ident, _ in state["card_comments"])
    assert any(line.startswith("park-gate: PR #2240 card DRE-2240 is human-parked")
               for line in out), out


def test_the_github_reads_a_pass_makes_are_bounded():
    """150 open pull requests that clear the cheap skips, none red: the pass
    decides STALE_MERGE_REFRESH_EVALUATE_CAP of them — a compare and a page
    of check runs each — and says how many it left for a later pass."""
    cap = reconcile.STALE_MERGE_REFRESH_EVALUATE_CAP
    assert 30 < cap < reconcile.OPEN_PR_LISTING_CEILING
    numbers = list(range(1150, 1000, -1))
    shas, heads = _own_heads(numbers, red=False)
    prs = [_pr(number=n, sha=shas[n], branch=f"agent/DRE-{n}-x")
           for n in numbers]
    out: list = []
    with patch("builtins.print", side_effect=lambda *a, **k: out.append(
            " ".join(str(x) for x in a))):
        state = _sweep(_state(prs, heads=heads))
    assert len(_api_reads(state)) == 2 * cap, len(_api_reads(state))
    assert _compare_numbers(state) == list(range(1001, 1001 + cap))
    assert state["park_reads"] == []
    assert any(line.startswith(f"stale-merge-ref: {150 - cap} open pull "
                               "request(s) past the per-pass read bound")
               for line in out), out


def test_the_read_bound_takes_approved_pull_requests_first():
    """Past the bound, an approved pull request is still decided: the bound
    is taken approved first, then oldest first. A thread gh cut short may
    hold an APPROVE past its first page, so it is taken with the approved
    ones and read whole; nothing else is."""
    numbers = [2252, 2251, 2250, 2241, 2240]
    shas, heads = _own_heads(numbers)
    prs = [_pr(number=n, sha=shas[n], branch=f"agent/DRE-{n}-x",
               comments=([_approve()] if n == 2251 else
                         _chatter(100) if n == 2252 else []))
           for n in numbers]
    whole = [*_chatter(100), _approve()]
    with patch.object(reconcile, "STALE_MERGE_REFRESH_EVALUATE_CAP", 3):
        state = _sweep(_state(prs, heads=heads, threads={2252: whole}),
                       sweep_cap=5)
    assert _compare_numbers(state) == [2251, 2252, 2240]
    assert _put_numbers(state) == [2251, 2252, 2240]


def test_a_long_thread_on_a_pull_request_the_refresh_never_acts_on_costs_no_read():
    """A whole-thread read is made only for a pull request the pass will
    decide. A draft and a non-agent branch with a hundred comments cost
    none, and an unreadable thread there puts nothing on the rail."""
    prs = [_pr(number=2241, draft=True, comments=_chatter(100)),
           _pr(number=2242, branch="dependabot/pip/x-1", comments=_chatter(100))]
    state = _sweep(_state(prs, threads={2241: RuntimeError("502"),
                                        2242: RuntimeError("502")}))
    assert [c for c in state["gh"] if c["argv"][1:3] == ["pr", "view"]] == []
    assert reconcile._write_failures == []


# --------------------------------------------------------------------------
# 11. DRE-10707 — `_every_open_pr`, the listing shared with DRE-10708
# --------------------------------------------------------------------------
EIGHT_FIELDS = ["number", "headRefName", "headRefOid", "baseRefName",
                "mergeStateStatus", "isDraft", "comments", "isCrossRepository"]


def _list_with(listing, threads=None):
    """Run `_every_open_pr` against a fake listing (gh's answer) and fake
    whole-thread reads; answer (result, the listing argv, printed lines)."""
    seen: list = []
    printed: list = []
    threads = threads or {}

    def fake_gh(*args):
        seen.append(args)
        if isinstance(listing, Exception):
            raise listing
        return json.dumps(listing)

    def fake_read(*args):
        assert args[:2] == ("pr", "view"), args
        thread = threads[int(args[2])]
        if isinstance(thread, Exception):
            raise thread
        return json.dumps({"comments": thread})

    with patch.object(reconcile, "_gh_as_reader", side_effect=fake_gh), \
         patch.object(reconcile, "gh_read", side_effect=fake_read), \
         patch("builtins.print", side_effect=lambda *a, **k: printed.append(
             " ".join(str(x) for x in a))):
        result = reconcile._every_open_pr("stale-merge-ref")
    return result, seen, printed


def test_every_open_pr_asks_for_the_ceiling_and_the_eight_fields():
    result, seen, printed = _list_with([_pr()])
    assert result == [_pr()]
    assert len(seen) == 1
    args = seen[0]
    assert args[:2] == ("pr", "list")
    assert args[args.index("--state") + 1] == "open"
    assert reconcile.OPEN_PR_LISTING_CEILING == 1000
    assert args[args.index("--limit") + 1] == "1000"
    assert args[args.index("--json") + 1].split(",") == EIGHT_FIELDS
    assert not any("WARNING" in line for line in printed)


def test_every_open_pr_reads_a_cut_short_thread_whole():
    whole = [*_chatter(100), _approve()]
    result, _, _ = _list_with([_pr(comments=_chatter(100))],
                              threads={2240: whole})
    assert result[0]["comments"] == whole
    assert reconcile.THREAD_UNREADABLE not in result[0]


def test_every_open_pr_marks_an_unreadable_thread_and_records_it():
    result, _, _ = _list_with([_pr(comments=_chatter(100))],
                              threads={2240: RuntimeError("HTTP 502")})
    assert result[0][reconcile.THREAD_UNREADABLE] is True
    assert any(f.startswith("stale-merge-ref: PR #2240 has 100+ comments")
               and "HTTP 502" in f for f in reconcile._write_failures), (
        reconcile._write_failures)


def test_every_open_pr_answers_none_on_a_failed_listing():
    result, _, _ = _list_with(RuntimeError("HTTP 403: forbidden"))
    assert result is None, "unreadable is never `[]` (DRE-2034)"
    assert any(f.startswith("stale-merge-ref: PR listing failed:")
               for f in reconcile._write_failures), reconcile._write_failures


def test_every_open_pr_warns_when_the_listing_is_at_the_ceiling():
    listing = [{"number": n, "comments": [], "isCrossRepository": False}
               for n in range(reconcile.OPEN_PR_LISTING_CEILING, 0, -1)]
    result, _, printed = _list_with(listing)
    assert len(result) == reconcile.OPEN_PR_LISTING_CEILING
    warnings = [line for line in printed if line.startswith("WARNING")]
    assert len(warnings) == 1, warnings
    assert "were not read" in warnings[0]
    assert "newest first" in warnings[0], (
        "the same oldest tail is dropped every pass, and the line says so"
    )


def test_every_open_pr_is_not_memoised():
    """The refresh changes heads the crashed-review pass reads later in the
    same sweep, so each caller lists afresh."""
    reconcile.reset_sweep_cards()
    first, seen, _ = _list_with([_pr()])
    second, seen_again, _ = _list_with([_pr(number=2241)])
    assert len(seen) == 1 and len(seen_again) == 1
    assert [p["number"] for p in second] == [2241]


def test_read_whole_threads_keeps_todays_line_without_a_step():
    prs = [_pr(comments=_chatter(100))]
    with patch.object(reconcile, "gh_read", side_effect=RuntimeError("HTTP 502")), \
         patch("builtins.print"):
        reconcile._read_whole_threads(prs)
    assert prs[0][reconcile.THREAD_UNREADABLE] is True
    assert reconcile._write_failures == [
        "crashed-review recovery: PR #2240 has 100+ comments and its full "
        "thread could not be read: HTTP 502"
    ]


def test_the_open_pr_listing_asks_for_a_hundred():
    seen: list = []

    def fake_gh(*args):
        seen.append(args)
        return "[]"

    reconcile.reset_sweep_cards()
    with patch.object(reconcile, "_gh_as_reader", side_effect=fake_gh):
        reconcile._open_pr_listing()
    assert seen[0][seen[0].index("--limit") + 1] == "100"
    reconcile.reset_sweep_cards()


def test_approval_is_read_by_one_helper_shared_with_fix_approved_but_red():
    """One reading of "the critic approved this head", not two copies."""
    assert reconcile.newest_critic_verdict_approves(_pr(comments=[_approve()]))
    assert not reconcile.newest_critic_verdict_approves(_pr(comments=[]))
    assert not reconcile.newest_critic_verdict_approves(
        _pr(comments=[_approve(), _changes()]))
    source = (Path(__file__).resolve().parent.parent
              / "scripts" / "reconcile.py").read_text(encoding="utf-8")
    assert source.count('"VERDICT: APPROVE" not in verdicts[-1]') == 0
    assert source.count('"VERDICT: APPROVE" in verdicts[-1]') == 1
