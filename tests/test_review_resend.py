"""RED-first tests for DRE-10708 — the decision behind re-sending a review
that could not run, once its cause has cleared (`scripts/review_resend.py`).

On 2026-12-14, after a Claude outage from 6:47 to 7:47 AM PT, about 14
DeltaSolv reviews were re-sent by hand. A head whose one immediate retry
crashed too reached `reviewer-down`, and nothing ever sent its review again.
This module reads the could-not-run notice bound to the head's newest crash
(`cause_of`, `bound_notice`) and answers whether its cause has cleared
(`decide`). It is pure: no I/O, so every case here is a value in, a value out.

The sweep half — where the decision is wired into `recover_crashed_reviews` —
is in `tests/test_crashed_review_recovery.py`.
"""
from __future__ import annotations

import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import medic_classify  # noqa: E402
import pipeline_act  # noqa: E402
import reviewer_down  # noqa: E402
import reviewer_environment  # noqa: E402
import review_resend as rr  # noqa: E402

SHA = "d" * 40
LINE_1 = ("🔎 QA Critic could not run (infra error) — re-review needed, this "
          "is NOT a code rejection.")
TAIL = (" No findings were produced. Merge is held until a critic actually "
        "reviews this PR; this is not a request for changes.")


# --------------------------------------------------------------------------- #
# the notices, worded as scripts/post_verdict.sh writes them                   #
# --------------------------------------------------------------------------- #


def _throttled():
    return (f"{LINE_1}\n\nThe adversarial reviewer hit a rate limit before it "
            "could review — death_cause.py read the execution records as "
            "`throttled`. A rate limit clears by itself, usually within "
            "minutes, and the review will be retried. No credential action is "
            f"needed on the strength of this message.{TAIL}\n")


def _capped(reset: str | None = "2026-12-14 15:00 UTC"):
    when = (f"The limit resets at {reset}, and a retry before then meets the "
            "same wall." if reset else "The record does not say when it resets.")
    return (f"{LINE_1}\n\nThe adversarial reviewer hit the account's usage "
            "limit before it could review — death_cause.py read the execution "
            f"records as `capped`. {when} No other model on the same account "
            "gets past it, and no credential action is needed on the strength "
            f"of this message.{TAIL}\n")


def _revoked():
    return (f"{LINE_1}\n\nThe adversarial reviewer crashed twice (startup/auth "
            "failure, no inference): the credential was refused — "
            "death_cause.py read the execution records as `revoked`. That is "
            "the stale-credential signature, nothing resets it, and a new "
            f"credential is the only remedy (DRE-2924).{TAIL}\n")


def _renewed(also: str = ""):
    """Branch 9's `renewed` wording, plus the class line below it. `also`
    puts a wall sentence in the body too, which the renewed line beats."""
    return (f"{LINE_1}\n\nThe review's Claude sign-in was renewed while it "
            "ran: the console renews the token chain and revokes the token "
            "before it, and this review was still using that token. Nothing "
            "is wrong with the reviewer or the credential, and a re-run on the "
            f"renewed sign-in is the remedy. What each attempt did: a turn.{also}"
            f"{TAIL}\n\nreview-ended: token-renewed-mid-review\n")


def _out_of_memory():
    return (f"{LINE_1}\n\nThe adversarial reviewer was stopped mid-review "
            "because the machine ran out of memory. It was reviewing on runner "
            "`r1` (class `light`): the first attempt was stopped after 2 "
            "minutes (130 seconds). No verdict was produced and nothing was "
            "rejected.\n")


def _cause_unknown():
    return (f"{LINE_1}\n\nThe adversarial reviewer stopped before it could "
            "review, and the cause could not be read: death_cause.py found no "
            "rate limit, usage limit or refusal in the execution records. What "
            "was read: the first attempt left no execution record. This notice "
            f"does not guess at a cause.{TAIL}\n")


def _branch_10():
    return (f"{LINE_1}\n\nThe adversarial reviewer crashed twice (startup/auth "
            f"failure, no inference).{TAIL}\n")


_T0 = datetime(2026, 12, 14, 14, 0, tzinfo=UTC)


def _at(minutes: float) -> str:
    return (_T0 + timedelta(minutes=minutes)).isoformat().replace("+00:00", "Z")


def _now(minutes: float) -> datetime:
    return _T0 + timedelta(minutes=minutes)


# --------------------------------------------------------------------------- #
# 1. cause_of                                                                  #
# --------------------------------------------------------------------------- #


def test_the_notice_marker_is_the_medics():
    assert medic_classify.CRITIC_NEUTRAL_MARKER in LINE_1


def test_renewed_is_read_from_its_line_and_beats_a_wall_word():
    body = _renewed(also=" death_cause.py read the execution records as `revoked`.")
    assert reviewer_down.renewed_mid_review(body)
    cause = rr.cause_of(body)
    assert cause is not None and cause.word == rr.RENEWED
    assert rr.cause_of(_renewed()).word == rr.RENEWED


def test_a_quoted_renewed_line_on_the_first_line_is_not_the_line():
    body = f"{LINE_1} review-ended: token-renewed-mid-review\n\nnothing else"
    assert rr.cause_of(body) is None


@pytest.mark.parametrize("body, word", [
    (_throttled(), rr.THROTTLED),
    (_capped(), rr.CAPPED),
    (_capped(None), rr.CAPPED),
    (_revoked(), rr.REVOKED),
])
def test_the_wall_word_is_read_from_the_execution_records_sentence(body, word):
    cause = rr.cause_of(body)
    assert cause is not None and cause.word == word


def test_capped_reads_the_reset_post_verdict_writes():
    """`$RESET` carries check_critic_result's `wall_reset` format, `%Y-%m-%d
    %H:%M UTC`, and the sentence goes on with a comma — never a full stop
    after `UTC`."""
    cause = rr.cause_of(_capped("2026-12-14 15:00 UTC"))
    assert cause.reset == datetime(2026, 12, 14, 15, 0, tzinfo=UTC)


def test_capped_with_no_stated_reset_reads_none():
    assert rr.cause_of(_capped(None)).reset is None


@pytest.mark.parametrize("body", [
    _out_of_memory(), _cause_unknown(), _branch_10(),
    "🔎 QA Critic — VERDICT: APPROVE @" + SHA,
    "", None,
])
def test_anything_else_answers_no_cause(body):
    assert rr.cause_of(body) is None


def test_a_body_without_the_notice_first_line_answers_no_cause():
    """The sentence alone, on a comment that is not a could-not-run notice."""
    assert rr.cause_of(_throttled().split("\n\n", 1)[1]) is None


# --------------------------------------------------------------------------- #
# 2. bound_notice — bound to the crash by time                                 #
# --------------------------------------------------------------------------- #


def test_a_notice_after_the_receipt_is_bound():
    notice = rr.bound_notice([(_at(10), _throttled())], [_at(5), ""])
    assert notice == (_at(10), _throttled())


def test_a_notice_before_the_receipt_is_not_bound():
    """The wrong pairing: an older crash's notice, posted before the head's
    newest `crashed-review-redispatch` receipt."""
    assert rr.bound_notice([(_at(-24 * 60), _throttled())], [_at(5), ""]) is None


def test_with_a_resend_note_the_notice_must_follow_it_too():
    comments = [(_at(10), _throttled())]
    assert rr.bound_notice(comments, [_at(5), _at(80)]) is None
    later = comments + [(_at(90), _capped(None))]
    assert rr.bound_notice(later, [_at(5), _at(80)]) == (_at(90), _capped(None))


def test_no_receipt_at_all_binds_nothing():
    assert rr.bound_notice([(_at(10), _throttled())], ["", ""]) is None


def test_the_newest_notice_after_both_is_the_bound_one():
    comments = [(_at(10), _throttled()), (_at(20), _revoked())]
    assert rr.bound_notice(comments, [_at(5)]) == (_at(20), _revoked())


def test_a_critic_comment_that_is_no_notice_is_never_bound():
    verdict = f"🔎 QA Critic — VERDICT: APPROVE @{SHA}"
    assert rr.bound_notice([(_at(10), verdict)], [_at(5)]) is None


# --------------------------------------------------------------------------- #
# 3. decide — which signals clear which cause                                  #
# --------------------------------------------------------------------------- #


def _decide(body, *, verdict_minutes=None, now_minutes=0.0, sent=0, at=0.0):
    return rr.decide(
        (_at(at), body),
        verdict_at=_at(verdict_minutes) if verdict_minutes is not None else "",
        now=_now(now_minutes),
        sent=sent,
    )


@pytest.mark.parametrize("body", [_throttled(), _renewed(), _capped(None)])
def test_the_hour_or_a_verdict_clears_throttled_renewed_and_unstated_capped(body):
    assert _decide(body, now_minutes=59).action == rr.WAIT
    hour = _decide(body, now_minutes=60)
    assert (hour.action, hour.signal) == (rr.RESEND, rr.HOUR_SIGNAL)
    verdict = _decide(body, verdict_minutes=5, now_minutes=6)
    assert (verdict.action, verdict.signal) == (rr.RESEND, rr.VERDICT_SIGNAL)


def test_a_verdict_before_the_notice_is_no_signal():
    assert _decide(_throttled(), verdict_minutes=-1, now_minutes=10).action == rr.WAIT


def test_capped_with_a_stated_reset_waits_past_the_hour_until_the_reset():
    body = _capped("2026-12-14 16:30 UTC")  # 150 minutes after the notice
    assert _decide(body, now_minutes=120).action == rr.WAIT
    reset = _decide(body, now_minutes=150)
    assert (reset.action, reset.signal) == (rr.RESEND, rr.RESET_SIGNAL)
    verdict = _decide(body, verdict_minutes=3, now_minutes=4)
    assert (verdict.action, verdict.signal) == (rr.RESEND, rr.VERDICT_SIGNAL)


def test_revoked_clears_on_a_verdict_only():
    assert _decide(_revoked(), now_minutes=600).action == rr.WAIT
    verdict = _decide(_revoked(), verdict_minutes=30, now_minutes=31)
    assert (verdict.action, verdict.signal) == (rr.RESEND, rr.VERDICT_SIGNAL)


def test_two_resends_spend_the_budget():
    assert rr.REVIEW_RESEND_CAP == 2
    assert _decide(_throttled(), now_minutes=600, sent=1).action == rr.RESEND
    assert _decide(_throttled(), now_minutes=600, sent=2).action == rr.SPENT


def test_the_sweep_line_says_spent_or_waiting():
    """The sweep's one line for a head it leaves alone: a spent budget says
    nothing more is sent; a cause not yet cleared names it and waits."""
    spent = _decide(_throttled(), now_minutes=600, sent=2)
    assert rr.log_line(7, SHA, spent, 2) == (
        f"{rr.TAG}: PR #7 head {SHA[:8]} — 2 of 2 re-sends spent; "
        "nothing more is sent")
    wait = _decide(_revoked(), now_minutes=600, sent=1)
    assert rr.log_line(7, SHA, wait, 1) == (
        f"{rr.TAG}: PR #7 head {SHA[:8]} — could not run (revoked) and the "
        "cause has not cleared; waiting (1 of 2 re-sends spent)")


def test_no_bound_notice_or_no_cause_keeps_todays_path():
    assert rr.decide(None, verdict_at=_at(5), now=_now(600), sent=0).action == rr.NO_CAUSE
    assert _decide(_branch_10(), verdict_minutes=5, now_minutes=600).action == rr.NO_CAUSE


def test_the_wait_is_sixty_minutes():
    assert rr.REVIEW_RESEND_WAIT_MINUTES == 60


# --------------------------------------------------------------------------- #
# 4. the note and the act row                                                  #
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("body, verdict, now, word, words", [
    (_throttled(), None, 60, "throttled", "hour"),
    (_capped("2026-12-14 15:00 UTC"), None, 61, "capped", "15:00 UTC"),
    (_revoked(), 5, 6, "revoked", "verdict"),
])
def test_the_note_is_one_line_naming_cause_and_signal_then_the_trailer(
        body, verdict, now, word, words):
    decision = _decide(body, verdict_minutes=verdict, now_minutes=now)
    assert decision.action == rr.RESEND
    line = rr.note(SHA, decision, 1)
    assert "\n" not in line
    assert line.startswith(f"{rr.TAG} @{SHA}:")
    assert line.endswith("1 of 2")
    assert word in line and words in line
    assert "crashed-review-redispatch" not in line
    assert reviewer_environment.HOLD_TAG not in line
    receipt = pipeline_act.receipt(rr.ACT, line)
    head, trailer = receipt.split("\n\n")
    assert head == line
    assert pipeline_act.read_trailer(trailer)["act"] == rr.ACT
    assert "crashed-review-redispatch" not in receipt
    assert reviewer_environment.HOLD_TAG not in receipt
    assert rr.note(SHA, decision, 2).endswith("2 of 2")


def _registry():
    return json.loads((ROOT / "config" / "pipeline-acts.json").read_text())


def test_the_act_row_is_declared_as_the_contract_says():
    acts = {a["name"]: a for a in _registry()["acts"]}
    row = acts[rr.ACT]
    retry = acts["review-retried-after-crash"]
    assert row["tag"] == rr.TAG == "review-resend-after-clear"
    assert (row["kind"], row["adopted"], row["state"], row["discharges"]) == (
        "recovery", True, "dispatched", None)
    for key in ("next_actor", "subscriber", "cadence_s", "cadence_why"):
        assert row[key] == retry[key], key
    assert row["cadence_s"] == 3900
    assert row["emits"]["file"] == "scripts/review_resend.py"
    source = (ROOT / "scripts" / "review_resend.py").read_text()
    assert source.count(row["emits"]["anchor"]) == 1
    decision = _decide(_throttled(), now_minutes=60)
    assert row["emits"]["anchor"] in rr.note(SHA, decision, 1)


def test_every_row_other_cards_appended_is_kept_and_the_registry_checks():
    acts = {a["name"] for a in _registry()["acts"]}
    for kept in ("review-retried-after-crash", "merge-ref-refreshed",
                 "inherited-red-main-returned"):
        assert kept in acts
    assert pipeline_act.problems() == []
