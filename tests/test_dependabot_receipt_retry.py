"""RED-first tests for DRE-2071 — a dependabot dispatch receipt must not
permanently block re-dispatch after a CRASHED review; retry bounded per head.

THE BUG (bit twice live, 2026-07-12): review_dependabot_prs() posts a
sha-bound receipt so a review is dispatched once per head (DRE-2047/2049).
But when the dispatched review run CRASHES (infra failure — no verdict ever
posted), the receipt still stands: the rail never retries that head, and
recovery required a human every time (morning: 27 agent-bureau reviews
crashed pre-DRE-2052, operator rebased everything; evening: atlas/deltasolv
crashed on the v3 actor/secrets gaps, operator hand-dispatched 6 reviews).

FIX UNDER TEST — the receipt becomes OUTCOME-AWARE:
  1. At sweep time, a receipt-bearing head with no bound verdict resolves
     the dispatched run's state from GitHub (`gh run list` on the review
     stub's workflow_dispatch runs): a queued/in_progress run means the
     review is still in flight — never re-dispatch (the stub's per-PR
     concurrency group would CANCEL the live run, the DRE-2032
     watchdog-kills-its-patient class); no in-flight run means the
     dispatched review CONCLUDED without a verdict — a green review always
     posts one, so this is the failure/cancelled crash case.
  2. A crashed run's receipt does NOT block: dispatch again, post a second
     receipt.
  3. Bounded (bp#50, the medic-loop lesson — never infinite-retry a
     crashing reviewer): at most DEPENDABOT_RECEIPT_CAP (= 2) worker-bot
     receipts per head sha. At the cap, stop and surface on the
     fail-loudly rail (ERROR line + _write_failures → red sweep run)
     instead of looping.
  4. An unreadable run listing reads as IN FLIGHT (fail closed — never
     risk cancelling a live review on an API blip).
  5. A verdict bound to the current head settles the PR exactly as today.
  6. A DRAFT is left alone (DRE-13327): the reviewer skips drafts by design,
     so a dispatch on one can only ever read as a crash. Receipts posted
     before the pull request was last marked ready do not count either:
     marking it ready does not move the head they are bound to.
  7. A review a LIMIT cut off is not a crash (DRE-10708's rule, extended to
     Dependabot): the sweep says once on the pull request that it waits, sends
     the review again once the limit has cleared, and goes red only when the
     re-sends are spent.

Run: cd bureau-pipeline && python3 -m pytest tests/ -v
"""
from __future__ import annotations

import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")
os.environ.setdefault("REPO_SLUG", "bureau-pipeline")
os.environ.setdefault("GH_TOKEN", "x")

import reconcile  # noqa: E402
import review_resend  # noqa: E402
import reviewer_down  # noqa: E402

SHA = "a" * 40

TAG = getattr(reconcile, "DEPENDABOT_DISPATCH_TAG", "dependabot-review-dispatch")


@pytest.fixture(autouse=True)
def _selfhost_repo(monkeypatch):
    monkeypatch.setattr(reconcile, "REPO", "dreadnought-foundry/bureau-pipeline")
    monkeypatch.setattr(reconcile, "REPO_SLUG", "bureau-pipeline")
    reconcile._write_failures.clear()
    reconcile._read_failures.clear()
    yield
    reconcile._write_failures.clear()
    reconcile._read_failures.clear()


def _pr(comments=(), number=93, sha=SHA):
    return {
        "number": number,
        "headRefName": "dependabot/github_actions/actions-minor-patch-0f5a1b2c3d",
        "author": {"login": "dependabot"},
        "headRefOid": sha,
        "mergeStateStatus": "CLEAN",
        "comments": list(comments),
    }


def _verdict(sha):
    """A genuine qa-bot verdict comment, sha-bound (DRE-1990 shape)."""
    return {
        "author": {"login": "agent-bureau-qa-bot"},
        "body": f"🔎 QA Critic — VERDICT: APPROVE @{sha}\n\nRoutine grouped bump.",
    }


def _receipt(sha=SHA, author="agent-bureau-bot", at=None):
    """The sweep's own once-per-sha dispatch receipt (worker-bot authored)."""
    return {
        **({"createdAt": at} if at else {}),
        "author": {"login": author},
        "body": f"🔁 {TAG} @{sha}: critic dispatched via workflow_dispatch (DRE-2047)",
    }


def _run_factory(state):
    """subprocess.run stub covering exactly the gh calls this backstop makes:
    pr list (the scan), run list (the dispatched run's outcome), workflow run
    (the dispatch), pr comment (the receipt), api graphql (when the pull
    request was last marked ready)."""

    def fake_run(argv, **kwargs):
        assert argv[0] == "gh", f"unexpected call: {argv}"
        if argv[1] == "pr" and argv[2] == "list":
            state["pr_list_calls"].append(argv)
            return SimpleNamespace(
                returncode=0, stdout=json.dumps(state["prs"]), stderr=""
            )
        if argv[1] == "run" and argv[2] == "list":
            state["run_list_calls"].append(argv)
            if state.get("runs_rc"):
                return SimpleNamespace(
                    returncode=1, stdout="", stderr="HTTP 403: rate limited"
                )
            return SimpleNamespace(
                returncode=0, stdout=json.dumps(state["runs"]), stderr=""
            )
        if argv[1] == "api" and argv[2] == "graphql":
            state["timeline_calls"].append(argv)
            if state["timeline"] is None:
                return SimpleNamespace(returncode=1, stdout="", stderr="HTTP 502")
            return SimpleNamespace(
                returncode=0, stdout=json.dumps(state["timeline"]), stderr=""
            )
        if argv[1] == "workflow" and argv[2] == "run":
            state["dispatches"].append(argv)
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        if argv[1] == "pr" and argv[2] == "comment":
            state["receipts"].append(argv)
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        raise AssertionError(f"unexpected gh call: {argv}")

    return fake_run


def _timeline(*ready_at):
    """GitHub's answer to "when was this pull request last marked ready"."""
    return {"data": {"repository": {"pullRequest": {"timelineItems": {
        "nodes": [{"createdAt": at} for at in ready_at]}}}}}


def _sweep(prs, runs=(), runs_rc=0, timeline=_timeline()):
    state = {
        "prs": prs,
        "runs": list(runs),
        "runs_rc": runs_rc,
        "pr_list_calls": [],
        "run_list_calls": [],
        "timeline": timeline,
        "timeline_calls": [],
        "dispatches": [],
        "receipts": [],
    }
    with patch.object(reconcile.subprocess, "run", side_effect=_run_factory(state)):
        reconcile.review_dependabot_prs()
    return state


def _dispatched_numbers(state):
    return [
        int(arg.removeprefix("pr_number="))
        for argv in state["dispatches"]
        for arg in argv
        if arg.startswith("pr_number=")
    ]


# --------------------------------------------------------------------------
# The retry: a crashed run's receipt no longer blocks
# --------------------------------------------------------------------------
def test_crashed_receipt_with_no_verdict_retries_once():
    """ACCEPTANCE: one receipt, no verdict, no review run in flight — the
    dispatched review concluded without a verdict (crashed). The sweep must
    dispatch again and post a SECOND sha-bound receipt, so a transient critic
    crash self-heals without human action."""
    state = _sweep(
        [_pr(comments=[_receipt()])],
        runs=[{"status": "completed"}],
    )
    assert len(state["dispatches"]) == 1, (
        "a crashed review run's receipt must not block the retry"
    )
    assert "pr_number=93" in state["dispatches"][0]
    assert len(state["receipts"]) == 1, "the retry must post its own receipt"
    body = state["receipts"][0][state["receipts"][0].index("--body") + 1]
    assert TAG in body and SHA in body, (
        "the retry receipt carries the same tag + full head sha — that pair "
        "is what the cap counts"
    )
    assert not reconcile._write_failures, "one retry is healthy, not an error"


def test_two_crashed_receipts_stop_retrying_and_fail_loudly(capsys):
    """ACCEPTANCE (bp#50): after the second crash the sweep must NOT loop —
    no dispatch, and the stall surfaces on the fail-loudly rail (an ERROR
    line + a recorded failure so the sweep run goes red)."""
    state = _sweep(
        [_pr(comments=[_receipt(), _receipt()])],
        runs=[{"status": "completed"}],
    )
    assert state["dispatches"] == [], (
        "two receipts per head sha is the retry cap — a persistently "
        "crashing reviewer must never be dispatched a third time"
    )
    assert state["receipts"] == []
    assert reconcile._write_failures, (
        "the capped head must be recorded so the sweep run exits red"
    )
    err = capsys.readouterr().err
    assert "ERROR" in err and "93" in err, (
        "the stall must surface as a loud ERROR line naming the PR"
    )


def test_receipt_cap_is_two():
    assert reconcile.DEPENDABOT_RECEIPT_CAP == 2, (
        "at most 2 dispatched reviews per head sha — the bp#50 bound"
    )


def test_verdict_present_suppresses_retry_and_error():
    """A successful run that posts a bound verdict behaves exactly as today:
    settled — no dispatch, no run lookup, no error, even past the cap."""
    state = _sweep(
        [_pr(comments=[_receipt(), _receipt(), _verdict(SHA)])],
        runs=[{"status": "completed"}],
    )
    assert state["dispatches"] == []
    assert not reconcile._write_failures, (
        "a verdict-settled head is healthy — the cap error must not fire"
    )
    assert state["run_list_calls"] == [], (
        "a bound verdict settles the head — no run lookup needed"
    )


@pytest.mark.parametrize("status", ["queued", "in_progress", "waiting"])
def test_in_flight_review_run_defers_the_retry(status):
    """ACCEPTANCE: no duplicate dispatch while a review run is still in
    flight — the stub's per-PR concurrency group (cancel-in-progress) would
    CANCEL the live run, manufacturing the very crash being retried."""
    state = _sweep(
        [_pr(comments=[_receipt()])],
        runs=[{"status": status}],
    )
    assert state["dispatches"] == [], (
        f"a {status} review run means the dispatched review may still "
        "produce its verdict — wait, never double-dispatch"
    )
    assert not reconcile._write_failures, "waiting is healthy, not an error"


def test_in_flight_run_defers_the_cap_error_too():
    """Two receipts + a run still in flight is attempt 2 IN PROGRESS, not a
    stall — the loud error fires only once the second run has crashed."""
    state = _sweep(
        [_pr(comments=[_receipt(), _receipt()])],
        runs=[{"status": "in_progress"}],
    )
    assert state["dispatches"] == []
    assert not reconcile._write_failures


def test_unreadable_run_listing_reads_as_in_flight(capsys):
    """Fail CLOSED on an API blip: an unreadable run listing must never be
    taken as "nothing in flight" — a re-dispatch on that fabricated
    emptiness would cancel a live review (DRE-2034 read discipline)."""
    state = _sweep([_pr(comments=[_receipt()])], runs_rc=1)
    assert state["dispatches"] == [], (
        "an unreadable run listing must defer the retry, not trigger it"
    )


def test_fresh_pr_dispatches_without_a_run_lookup():
    """The receipt-free fast path is unchanged (and costs no extra API
    call): a fresh dependabot head dispatches exactly as today, even while
    another PR's review run is in flight."""
    state = _sweep([_pr()], runs=[{"status": "in_progress"}])
    assert len(state["dispatches"]) == 1
    assert state["run_list_calls"] == [], (
        "a head with no receipt has no dispatched run to resolve"
    )


def test_forged_receipts_do_not_count_toward_the_cap():
    """DRE-1998 discipline: only worker-bot receipts count. A forger must
    not be able to exhaust the retry cap and freeze the head — two planted
    receipts plus one real crashed one is attempt 1, so the retry fires."""
    state = _sweep(
        [_pr(comments=[
            _receipt(author="mallory"),
            _receipt(author="mallory"),
            _receipt(),
        ])],
        runs=[{"status": "completed"}],
    )
    assert len(state["dispatches"]) == 1, (
        "forged receipts are invisible — the single real crashed receipt "
        "leaves one retry in the budget"
    )
    assert not reconcile._write_failures


def test_stale_receipts_do_not_count_toward_the_cap():
    """Receipts bound to a superseded head are dead: a rebase re-arms the
    NEW head with a fresh budget — two old-sha receipts plus a crash on the
    new head must not read as capped."""
    state = _sweep(
        [_pr(comments=[_receipt(sha="b" * 40), _receipt(sha="b" * 40), _receipt()])],
        runs=[{"status": "completed"}],
    )
    assert len(state["dispatches"]) == 1
    assert not reconcile._write_failures


def test_retries_share_the_per_sweep_cap_oldest_first():
    """Retries and fresh dispatches drain through the same DRE-2049 pacing
    quota, oldest PR first — a retry is a full critic run and must not dodge
    the burst bound."""
    state = _sweep(
        [
            _pr(number=104),
            _pr(number=103),
            _pr(number=102, comments=[_receipt()]),
            _pr(number=101, comments=[_receipt()]),
        ],
        runs=[{"status": "completed"}],
    )
    assert _dispatched_numbers(state) == [101, 102, 103], (
        "crashed-receipt retries and fresh heads share the per-sweep cap, "
        f"oldest first — got {_dispatched_numbers(state)}"
    )


# --------------------------------------------------------------------------
# Drafts are left alone (DRE-13327)
# --------------------------------------------------------------------------
def _draft(is_draft=True, **kwargs):
    return {**_pr(**kwargs), "isDraft": is_draft}


@pytest.mark.parametrize("receipts", [0, 1, 2])
def test_draft_is_never_dispatched_or_recorded_as_a_crash(receipts, capsys):
    """The reviewer skips drafts by design, so no verdict on a draft is not a
    crash. Foundry #511 and #514 sat at two receipts and kept the sweep red:
    the draft check must come before the receipts are counted."""
    state = _sweep(
        [_draft(comments=[_receipt()] * receipts)],
        runs=[{"status": "completed"}],
    )
    assert state["dispatches"] == []
    assert state["receipts"] == []
    assert not reconcile._write_failures
    assert state["run_list_calls"] == [], "a draft has no review to resolve"
    out, err = capsys.readouterr()
    lines = [line for line in out.splitlines() if "#93" in line]
    assert len(lines) == 1 and "draft" in lines[0], (
        f"exactly one log line names the PR and says draft, got {lines}"
    )
    assert "ERROR" not in err


def test_draft_consumes_no_dispatch_slot():
    """Older drafts must not use up the per-sweep pacing quota."""
    cap = reconcile.DEPENDABOT_DISPATCH_CAP
    drafts = [_draft(number=n) for n in range(1, cap + 1)]
    state = _sweep([*drafts, _draft(is_draft=False, number=200)])
    assert _dispatched_numbers(state) == [200]


def test_sweep_listing_asks_for_is_draft():
    """GitHub returns only the fields asked for: without `isDraft` in the
    listing the draft check would pass on these fixtures and never live."""
    state = _sweep([])
    assert len(state["pr_list_calls"]) == 1, "one listing, no second request"
    argv = state["pr_list_calls"][0]
    assert "isDraft" in argv[argv.index("--json") + 1].split(",")


def test_ready_pr_is_dispatched_as_today():
    state = _sweep([_draft(is_draft=False)])
    assert _dispatched_numbers(state) == [93]
    assert len(state["receipts"]) == 1
    assert not reconcile._write_failures


def test_ready_pr_at_the_cap_still_records_the_crash():
    state = _sweep(
        [_draft(is_draft=False, comments=[_receipt(), _receipt()])],
        runs=[{"status": "completed"}],
    )
    assert state["dispatches"] == []
    assert len(reconcile._write_failures) == 1
    assert "#93" in reconcile._write_failures[0]


@pytest.mark.parametrize("extra", [{}, {"isDraft": None}])
def test_missing_draft_flag_reads_as_not_a_draft(extra):
    state = _sweep([{**_pr(), **extra}])
    assert _dispatched_numbers(state) == [93]


# --------------------------------------------------------------------------
# A draft marked ready starts with a clean count (DRE-13327): marking it
# ready does not move the head, so its draft-era receipts are still bound
# --------------------------------------------------------------------------
DRAFT_ERA, READY_AT, SINCE_READY = (
    "2026-12-25T01:00:00Z", "2026-12-25T02:00:00Z", "2026-12-25T03:00:00Z")
DONE = [{"status": "completed"}]


@pytest.mark.parametrize("receipts", [1, 2, 3])
def test_draft_marked_ready_on_the_same_head_is_dispatched(receipts, capsys):
    """Foundry #511 and #514: two receipts earned as a draft, then marked
    ready. The next sweep reviews it as a first dispatch, not as a crash."""
    comments = [_receipt(at=DRAFT_ERA)] * receipts
    draft = _sweep([_draft(comments=comments)], runs=DONE)
    assert draft["dispatches"] == [] and not reconcile._write_failures

    ready = _sweep([_draft(is_draft=False, comments=comments)],
                   runs=DONE, timeline=_timeline(READY_AT))
    assert _dispatched_numbers(ready) == [93]
    assert len(ready["receipts"]) == 1
    assert not reconcile._write_failures
    assert "crashed" not in capsys.readouterr().out


@pytest.mark.parametrize("since_ready, dispatched, failures", [
    (1, [93], 0), (2, [], 1)])
def test_receipts_since_ready_still_bound_the_retries(
        since_ready, dispatched, failures):
    """Leaving draft clears the draft's receipts only: a reviewer that crashes
    on the ready head still gets one retry, then fails loudly."""
    comments = [_receipt(at=DRAFT_ERA)] * 2 + [_receipt(at=SINCE_READY)] * since_ready
    state = _sweep([_draft(is_draft=False, comments=comments)],
                   runs=DONE, timeline=_timeline(READY_AT))
    assert _dispatched_numbers(state) == dispatched
    assert len(reconcile._write_failures) == failures


def test_a_receipt_with_no_time_still_counts():
    """What cannot be placed before the ready mark is not forgiven."""
    state = _sweep([_draft(is_draft=False, comments=[_receipt(), _receipt()])],
                   runs=DONE, timeline=_timeline(READY_AT))
    assert state["dispatches"] == []
    assert len(reconcile._write_failures) == 1


@pytest.mark.parametrize("timeline", [
    None,
    {"errors": [{"message": "x"}], "data": None},
    {"data": {"repository": {"pullRequest": None}}},
    {"data": {"repository": {"pullRequest": {"timelineItems": {"nodes": None}}}}},
    _timeline(None),
])
def test_unreadable_ready_time_skips_only_that_pr(timeline):
    """Unread is neither a crash nor a clean count: no dispatch, no "fix the
    reviewer", the failed read recorded, and the other pull requests go on."""
    state = _sweep(
        [_pr(comments=[_receipt(at=DRAFT_ERA)] * 2), _pr(number=94)],
        runs=DONE, timeline=timeline)
    assert _dispatched_numbers(state) == [94]
    assert not reconcile._write_failures
    assert len(reconcile._read_failures) == 1
    assert "#93" in reconcile._read_failures[0]


def test_ready_time_is_asked_only_when_receipts_need_it():
    """One request, for the newest ready mark of the one pull request whose
    receipts are being judged; none for a fresh or in-flight head."""
    fresh = _sweep([_pr()])
    waiting = _sweep([_pr(comments=[_receipt()])], runs=[{"status": "queued"}])
    assert fresh["timeline_calls"] == waiting["timeline_calls"] == []
    judged = _sweep([_pr(comments=[_receipt()])], runs=DONE)
    assert len(judged["timeline_calls"]) == 1
    argv = judged["timeline_calls"][0]
    assert "number=93" in argv
    query = next(a for a in argv if a.startswith("query="))
    assert "READY_FOR_REVIEW_EVENT" in query and "last: 1" in query


# --------------------------------------------------------------------------
# A review a limit cut off waits for it, then is sent again
# --------------------------------------------------------------------------
SENT, CUT_OFF, SENT_2, CUT_OFF_2, SENT_3, CUT_OFF_3 = (
    f"2026-12-25T{hour}:00:00Z" for hour in ("01", "02", "03", "04", "05", "06"))
RENEWED_SAID = ("its sign-in was renewed while it ran.\n\n"
                + reviewer_down.RENEWED_MID_REVIEW_LINE)
SOON, LATER = datetime(2026, 12, 25, 2, 30, tzinfo=UTC), datetime(2026, 12, 25, 9, 0, tzinfo=UTC)
RESET = "The limit resets at 2026-12-25 08:00 UTC, and a retry before then meets the same wall."


def _cut_off(word="capped", at=CUT_OFF, reset="", author="agent-bureau-qa-bot", sentence=None):
    """The reviewer's own could-not-run notice, worded as post_verdict.sh does."""
    said = sentence or f"death_cause.py read the execution records as `{word}`. {reset}"
    return {"createdAt": at, "author": {"login": author}, "body": (
        "🔎 QA Critic could not run (infra error) — re-review needed, this is NOT a "
        f"code rejection.\n\nThe adversarial reviewer could not review — {said}")}


def _resent(at, k=1):
    """The sweep's note that it sent the review again."""
    return {"createdAt": at, "author": {"login": "agent-bureau-bot-2"}, "body": (
        f"{review_resend.TAG} @{SHA}: the review of this head could not run (capped) "
        f"and was sent again because an hour has passed, {k} of 2")}


def _at(monkeypatch, now, *comments, others=(), **kwargs):
    monkeypatch.setattr(reconcile, "_review_resend_now", lambda: now)
    return _sweep([_pr(comments=comments), *others], runs=DONE, **kwargs)


def _notes(state):
    return [argv[argv.index("--body") + 1] for argv in state["receipts"]]


@pytest.mark.parametrize("sent", [1, 2])
@pytest.mark.parametrize("word, reset", [("capped", RESET), ("capped", ""), ("throttled", "")])
def test_a_review_a_limit_cut_off_waits_and_says_so(monkeypatch, word, reset, sent):
    """Before this, the first cut-off was sent straight back into the same
    limit, and the second turned the sweep red as a crashed reviewer."""
    state = _at(monkeypatch, SOON, *[_receipt(at=SENT)] * sent, _cut_off(word, reset=reset))
    assert state["dispatches"] == []
    assert not reconcile._write_failures and not reconcile._read_failures
    (note,) = _notes(state)
    assert SHA in note and "limit" in note
    assert ("2026-12-25 00:00 PT" in note) is bool(reset)
    assert reconcile.DEPENDABOT_DISPATCH_TAG not in note, "a wait is not a dispatch"
    assert review_resend.TAG not in note, "a wait is not a re-send"


def test_the_wait_is_said_once_for_each_cut_off(monkeypatch):
    waiting = [_receipt(at=SENT), _cut_off()]
    (note,) = _notes(_at(monkeypatch, SOON, *waiting))
    posted = {"createdAt": "2026-12-25T02:15:00Z",
              "author": {"login": "agent-bureau-bot-3"}, "body": note}
    assert _notes(_at(monkeypatch, SOON, *waiting, posted)) == []
    forged = {**posted, "author": {"login": "somebody"}}
    assert len(_notes(_at(monkeypatch, SOON, *waiting, forged))) == 1
    again = _at(monkeypatch, datetime(2026, 12, 25, 4, 30, tzinfo=UTC),
                *waiting, posted, _resent(SENT_2), _cut_off(at=CUT_OFF_2))
    assert len(_notes(again)) == 1, "a second cut-off is a new wait"


def test_no_retry_until_the_stated_reset(monkeypatch):
    """An hour is not enough when the notice says when the limit ends."""
    comments = [_receipt(at=SENT), _cut_off(reset=RESET)]
    before = _at(monkeypatch, datetime(2026, 12, 25, 7, 59, tzinfo=UTC), *comments)
    assert before["dispatches"] == []
    after = _at(monkeypatch, datetime(2026, 12, 25, 8, 0, tzinfo=UTC), *comments)
    assert _dispatched_numbers(after) == [93]


@pytest.mark.parametrize("sent", [1, 2])
def test_once_the_limit_clears_the_review_is_sent_again(monkeypatch, sent):
    state = _at(monkeypatch, LATER, *[_receipt(at=SENT)] * sent, _cut_off())
    assert _dispatched_numbers(state) == [93]
    (note,) = _notes(state)
    assert note.startswith(f"{review_resend.TAG} @{SHA}:") and "1 of 2" in note
    assert reconcile.DEPENDABOT_DISPATCH_TAG not in note, (
        "a re-send does not spend the crash budget")
    assert not reconcile._write_failures


def test_a_verdict_elsewhere_says_the_limit_has_cleared(monkeypatch):
    other = {**_pr(number=94, sha="b" * 40), "comments": [
        {**_verdict("b" * 40), "createdAt": "2026-12-25T02:20:00Z"}]}
    state = _at(monkeypatch, SOON, _receipt(at=SENT), _cut_off(reset=RESET), others=[other])
    assert _dispatched_numbers(state) == [93]


@pytest.mark.parametrize("now", [SOON, LATER])
def test_a_renewed_sign_in_is_no_limit_and_is_retried_at_once(monkeypatch, now):
    """The sign-in was renewed while the review ran. Nothing has to clear, so
    the next sweep retries it, twice in all, as for any crash."""
    renewed = _cut_off(sentence=RENEWED_SAID)
    assert review_resend.cause_of(renewed["body"]).word == review_resend.RENEWED
    state = _at(monkeypatch, now, _receipt(at=SENT), renewed)
    assert _dispatched_numbers(state) == [93]
    (note,) = _notes(state)
    assert reconcile.DEPENDABOT_DISPATCH_TAG in note and "limit" not in note
    spent = _at(monkeypatch, now, *[_receipt(at=SENT)] * 2, renewed)
    assert spent["dispatches"] == [] and _notes(spent) == []
    assert len(reconcile._write_failures) == 1


@pytest.mark.parametrize("word, reset", [("capped", RESET), ("capped", ""), ("throttled", "")])
def test_the_wait_says_a_person_is_needed_after_two_tries(monkeypatch, word, reset):
    (note,) = _notes(_at(monkeypatch, SOON, _receipt(at=SENT), _cut_off(word, reset=reset)))
    assert "After two tries, a person has to send it." in note
    assert "Nobody needs" not in note


def test_a_dispatch_that_was_refused_posts_no_note(monkeypatch):
    monkeypatch.setattr(reconcile, "_nudge", lambda *_: False)
    assert _notes(_at(monkeypatch, LATER, _receipt(at=SENT), _cut_off())) == []


def test_two_resends_then_the_sweep_goes_red(monkeypatch):
    """Bounded: a limit that never clears is a person's in the end."""
    comments = [_receipt(at=SENT), _cut_off(), _resent(SENT_2), _cut_off(at=CUT_OFF_2),
                _resent(SENT_3, 2), _cut_off(at=CUT_OFF_3)]
    state = _at(monkeypatch, LATER, *comments)
    assert state["dispatches"] == [] and _notes(state) == []
    (failure,) = reconcile._write_failures
    assert "#93" in failure and "limit" in failure


def test_a_crash_after_a_resend_is_a_crash(monkeypatch):
    """No notice since the re-send: today's path, today's one retry."""
    comments = [_cut_off(), _resent(SENT_2)]
    one = _at(monkeypatch, LATER, _receipt(at=SENT), *comments)
    assert _dispatched_numbers(one) == [93]
    assert review_resend.TAG not in _notes(one)[0]
    assert _at(monkeypatch, LATER, *[_receipt(at=SENT)] * 2, *comments)["dispatches"] == []
    assert len(reconcile._write_failures) == 1


@pytest.mark.parametrize("notice", [
    _cut_off(at="2026-12-25T00:30:00Z"),
    _cut_off(author="somebody"),
    _cut_off(sentence="the first attempt left no execution record."),
])
def test_a_notice_that_names_no_limit_on_this_review_changes_nothing(monkeypatch, notice):
    """Posted before the dispatch, written by somebody else, or naming no
    cause: the review crashed, and the sweep says so."""
    state = _at(monkeypatch, LATER, *[_receipt(at=SENT)] * 2, notice)
    assert state["dispatches"] == [] and _notes(state) == []
    assert len(reconcile._write_failures) == 1


def test_a_refused_credential_never_waits_quietly(monkeypatch):
    """Nothing resets it, so waiting would hide a reviewer that is down. Once
    a verdict shows the reviewer works again, the review is sent."""
    comments = [*[_receipt(at=SENT)] * 2, _cut_off("revoked")]
    state = _at(monkeypatch, LATER, *comments)
    assert state["dispatches"] == [] and _notes(state) == []
    assert len(reconcile._write_failures) == 1
    other = {**_pr(number=94, sha="b" * 40), "comments": [
        {**_verdict("b" * 40), "createdAt": "2026-12-25T02:20:00Z"}]}
    reconcile._write_failures.clear()
    assert _dispatched_numbers(_at(monkeypatch, LATER, *comments, others=[other])) == [93]


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
