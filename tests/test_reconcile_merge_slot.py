"""RED-first: the sweep hands the merge slot on, and its refresh leaves the
slot's holder alone (DRE-10713).

A repo that switches on `"require_current_main": true` merges one pull request
at a time: the gate claims a per-repo merge slot (`scripts/merge_slot.py`,
DRE-10711), refreshes the holder onto `main`, waits for its checks, merges it
and releases the slot. A pull request the gate decided to merge while another
held the slot gets one waiting note for its head and stops. This file pins
the sweep's half of making that work end to end:

  1. `hand_merge_slot()` — with the slot free (or stale), the hand-off sends
     the gate exactly one waiting pull request: a `repair/` one first, then
     whoever has waited longest, once per pull request per `main` tip. With
     the slot held fresh, the holder pass sends the holder back to the gate
     once its checks on its current head have all finished.
  2. `sweep_scope()` — a `merge-slot` reason is a scoped pass that runs
     `hand_merge_slot()` and nothing else, and makes no Linear read.
  3. `refresh_stale_merge_refs()` — the holder read before the listing, and
     the holder skipped before any API read, so the sweep never moves the
     holder's head while its tests against `main` run.
  4. `.github/workflows/reconcile.yml` — the scoped pass runs in its own
     concurrency group, so it never replaces a pending scheduled full pass.

Neither pass reads a critic verdict, a Verifier verdict or a stage: the gate
already decided `merge`, and the dispatched gate run decides again.

Every `gh` call and the `merge_slot.py holder` run go through one stubbed
`subprocess.run`, and every call is recorded.

Run: cd bureau-pipeline && python3 -m pytest tests/test_reconcile_merge_slot.py -v
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from unittest.mock import patch

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/agent-bureau")
os.environ.setdefault("REPO_SLUG", "agent-bureau")
os.environ.setdefault("GH_TOKEN", "ghs_app")

import merge_slot  # noqa: E402
import reconcile  # noqa: E402
import test_merge_slot as slot_tests  # noqa: E402
import test_reconcile_stale_merge_ref as stale  # noqa: E402

REPO = "dreadnought-foundry/agent-bureau"
MAIN = "c" * 40
MAIN_2 = "d" * 40
HEAD_245 = "1" * 40
HEAD_246 = "2" * 40
HEAD_247 = "3" * 40
HEAD_250 = "5" * 40
OLD_HEAD = "9" * 40
QA = "agent-bureau-qa-bot"
WORKER = "agent-bureau-bot"

#: 10:00 and 10:05 PT on 2026-12-19 (PST, UTC-8).
AT_1000 = "2026-12-19T18:00:00Z"
AT_1005 = "2026-12-19T18:05:00Z"
AT_1020 = "2026-12-19T18:20:00Z"

SWITCH_ON = {"recheck_new_tests": True, "require_current_main": True}


# --------------------------------------------------------------------------
# fixtures
# --------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def _product_repo(monkeypatch, tmp_path):
    monkeypatch.setattr(reconcile, "REPO", REPO)
    monkeypatch.setattr(reconcile, "REPO_SLUG", "agent-bureau")
    for name in ("GH_DISPATCH_TOKEN", "GH_READ_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    # The sweep runs in the product checkout: the switch is read off the
    # working directory's `.github/bureau/merge-recheck.json`.
    monkeypatch.chdir(tmp_path)
    reconcile._write_failures.clear()
    reconcile._read_failures.clear()
    reconcile._degraded.clear()
    yield
    reconcile._write_failures.clear()
    reconcile._read_failures.clear()
    reconcile._degraded.clear()


def _declare(tmp_path, doc):
    path = tmp_path / ".github" / "bureau" / "merge-recheck.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc), encoding="utf-8")


@pytest.fixture
def switch_on(tmp_path):
    _declare(tmp_path, SWITCH_ON)


def _note(body, author=QA, at=AT_1000):
    return {"author": {"login": author}, "body": body, "createdAt": at}


def _waiting(head, at, holder=301):
    return _note(merge_slot.waiting_note(head, holder), at=at)


def _verdict_approve(head):
    return _note(f"**QA Critic** — VERDICT: APPROVE @{head}", at=AT_1000)


def _pr(number, head, branch=None, comments=(), draft=False, mstate="CLEAN",
        state="OPEN"):
    return {
        "number": number,
        "isCrossRepository": False, "headRefName": branch or f"agent/DRE-{number}-work",
        "headRefOid": head,
        "baseRefName": "main",
        "mergeStateStatus": mstate,
        "isDraft": draft,
        "state": state,
        "comments": list(comments),
    }


def _holder_line(answer):
    """What `merge_slot.py holder` prints."""
    return "".join(f"{k}={v}\n" for k, v in answer)


FREE = _holder_line([("holder", "none")])
UNREADABLE = _holder_line([("holder", "unreadable")])


def _held(pr, head, stale_why=None):
    pairs = [("holder", pr), ("head", head), ("claimed", "2026-12-19T18:30:00Z"),
             ("generation", 7)]
    if stale_why:
        pairs.append(("stale", stale_why))
    return _holder_line(pairs)


def _check(name="CI / test", status="completed", conclusion="success",
           suite=11, at="2026-12-19T19:10:00Z"):
    return {"name": name, "status": status, "conclusion": conclusion,
            "check_suite": {"id": suite}, "completed_at": at if status == "completed" else None}


def _run(suite=11, status="completed", path=".github/workflows/ci.yml"):
    return {"check_suite_id": suite, "status": status, "event": "pull_request",
            "path": path}


class Fake:
    """The one `subprocess.run` every call goes through, recording each."""

    def __init__(self, *, holder=FREE, prs=(), holder_pr=None, checks=None,
                 runs=None, main=MAIN, dispatch_rc=0, listing_rc=0):
        self.holder = holder
        self.prs = list(prs)
        self.holder_pr = holder_pr
        self.checks = checks if checks is not None else [_check()]
        self.runs = runs if runs is not None else [_run()]
        self.main = main
        self.dispatch_rc = dispatch_rc
        self.listing_rc = listing_rc
        self.calls: list[list[str]] = []
        self.dispatched: list[int] = []
        self.notes: list[tuple[int, str]] = []

    @staticmethod
    def _ok(payload):
        return SimpleNamespace(returncode=0, stdout=payload if isinstance(payload, str)
                               else json.dumps(payload), stderr="")

    def __call__(self, argv, **kwargs):
        argv = [str(a) for a in argv]
        self.calls.append(argv)
        joined = " ".join(argv)
        if any(a.endswith("merge_slot.py") for a in argv):
            assert argv[argv.index("--repo") + 1] == REPO
            assert "holder" in argv, joined
            if self.holder is None:
                return SimpleNamespace(returncode=1, stdout="", stderr="boom")
            return self._ok(self.holder)
        assert argv[0] == "gh", f"unexpected call: {joined}"
        if argv[1:3] == ["pr", "list"]:
            if self.listing_rc:
                # The listing's reader is the silent seam: what reaches the
                # sweep from a failed read is whatever gh wrote, unparseable.
                return SimpleNamespace(returncode=1, stdout="<html>502</html>",
                                       stderr="HTTP 502")
            return self._ok(self.prs)
        if argv[1:3] == ["pr", "view"]:
            assert self.holder_pr is not None, f"unexpected pull request read: {joined}"
            assert int(argv[3]) == self.holder_pr["number"]
            return self._ok(self.holder_pr)
        if argv[1:3] == ["workflow", "run"]:
            number = int(argv[argv.index("-f") + 1].split("=", 1)[1])
            if self.dispatch_rc:
                return SimpleNamespace(returncode=1, stdout="", stderr="HTTP 403")
            self.dispatched.append(number)
            return self._ok("")
        if argv[1:3] == ["pr", "comment"]:
            self.notes.append((int(argv[3]), argv[argv.index("--body") + 1]))
            return self._ok("")
        if argv[1] == "api" and "/git/ref/heads/" in joined:
            return self._ok({"object": {"sha": self.main}})
        if argv[1] == "api" and "/check-runs" in joined:
            if self.checks == "unreadable":
                return SimpleNamespace(returncode=1, stdout="", stderr="HTTP 502")
            return self._ok([{"total_count": len(self.checks),
                              "check_runs": self.checks}])
        if argv[1] == "api" and "/actions/runs?head_sha=" in joined:
            if self.runs == "unreadable":
                return SimpleNamespace(returncode=1, stdout="", stderr="HTTP 502")
            return self._ok({"workflow_runs": self.runs})
        raise AssertionError(f"unexpected gh call: {joined}")

    def slot_reads(self):
        return [c for c in self.calls if any(a.endswith("merge_slot.py") for a in c)]


def _hand(fake, capsys=None):
    with patch.object(reconcile.subprocess, "run", side_effect=fake), \
            patch.object(reconcile.linear_ops, "gql",
                         side_effect=AssertionError("no Linear read")):
        reconcile.hand_merge_slot()
    return fake


def _summary(out):
    lines = [ln for ln in out.splitlines() if ln.startswith("merge-slot: ")]
    assert len(lines) == 1, f"one summary line per pass, got {lines}"
    return lines[0]


def _three_waiting():
    return [
        _pr(245, HEAD_245, comments=[_waiting(HEAD_245, AT_1000)]),
        _pr(246, HEAD_246, comments=[_waiting(HEAD_246, AT_1005)]),
        _pr(247, HEAD_247, comments=[_verdict_approve(HEAD_247)]),
    ]


def _handoff_opener(head, tip=MAIN):
    return f"🔁 regate @{head} for the merge slot at main {tip}:"


def _holder_opener(head):
    return f"🔁 regate @{head} for the merge slot holder:"


# --------------------------------------------------------------------------
# 1. the hand-off: a free slot goes to the pull request that waited longest
# --------------------------------------------------------------------------
def test_a_free_slot_goes_to_the_longest_waiting_pull_request_only(switch_on, capsys):
    """ACCEPTANCE: #245 waiting since 10:00, #246 since 10:05, #247 green and
    approved with no waiting note. Only #245 is sent, with one line."""
    fake = _hand(Fake(prs=_three_waiting()))
    assert fake.dispatched == [245]
    assert len(fake.notes) == 1
    number, body = fake.notes[0]
    assert number == 245
    assert body.startswith(_handoff_opener(HEAD_245)), body
    assert "free" in body and "10:00" in body and "PT" in body, body
    dispatch = next(c for c in fake.calls if c[1:3] == ["workflow", "run"])
    assert dispatch[3] == "merge-gate.yml"
    line = _summary(capsys.readouterr().out)
    assert "holder=none" in line and "2 waiting" in line and "#245" in line, line


def test_one_that_waited_for_its_review_keeps_its_turn(switch_on):
    """DRE-14311: it gave the slot back so that a review isn't cut off."""
    waiting = _waiting(HEAD_245, AT_1000, holder="review")
    fake = _hand(Fake(prs=[
        _pr(245, HEAD_245, comments=[waiting]),
        _pr(246, HEAD_246, comments=[_waiting(HEAD_246, AT_1005)]),
    ]))
    assert fake.dispatched == [245]


def test_a_red_main_repair_goes_first(switch_on):
    """ACCEPTANCE: `repair/` #250, waiting since 10:20, goes before `agent/`
    #245, waiting since 10:00."""
    prs = [
        _pr(245, HEAD_245, comments=[_waiting(HEAD_245, AT_1000)]),
        _pr(250, HEAD_250, branch="repair/main-red-ci",
            comments=[_waiting(HEAD_250, AT_1020)]),
    ]
    fake = _hand(Fake(prs=prs))
    assert fake.dispatched == [250]


def test_between_two_repairs_the_oldest_note_goes_first(switch_on):
    prs = [
        _pr(251, HEAD_250, branch="repair/b", comments=[_waiting(HEAD_250, AT_1020)]),
        _pr(252, HEAD_245, branch="repair/a", comments=[_waiting(HEAD_245, AT_1005)]),
    ]
    assert _hand(Fake(prs=prs)).dispatched == [252]


@pytest.mark.parametrize("branch", ["dependabot/pip/requests-2.33",
                                    "bot/standards-sync", "bot/onboard-portico",
                                    "bot/test-durations"])
def test_every_branch_the_gate_evaluates_is_handed_the_slot(switch_on, branch):
    """ACCEPTANCE: a waiting `dependabot/` or `bot/` pull request is sent
    exactly as an `agent/` one is — `pipeline_owns`, never `card_branch`."""
    prs = [_pr(260, HEAD_245, branch=branch, comments=[_waiting(HEAD_245, AT_1000)])]
    fake = _hand(Fake(prs=prs))
    assert fake.dispatched == [260]


def test_a_branch_outside_the_set_is_never_handed_the_slot(switch_on, capsys):
    prs = [_pr(261, HEAD_245, branch="feature/x", comments=[_waiting(HEAD_245, AT_1000)])]
    fake = _hand(Fake(prs=prs))
    assert fake.dispatched == []
    assert fake.notes == []
    assert "0 waiting" in _summary(capsys.readouterr().out)


def test_no_verdict_and_no_stage_is_read(switch_on):
    """ACCEPTANCE: a waiting pull request with no critic verdict at all is
    sent exactly as an approved one; nothing reads `release.json`."""
    prs = [_pr(245, HEAD_245, comments=[_waiting(HEAD_245, AT_1000)])]
    with patch.object(reconcile, "critic_comments",
                      side_effect=AssertionError("no verdict read")), \
            patch.object(reconcile, "verifier_comments",
                         side_effect=AssertionError("no verdict read")):
        fake = _hand(Fake(prs=prs))
    assert fake.dispatched == [245]
    assert not any("release.json" in " ".join(c) for c in fake.calls)


def test_a_waiting_note_for_an_older_head_is_not_counted(switch_on, capsys):
    """ACCEPTANCE: the only waiting note names a head the pull request no
    longer has — it is not waiting now, and is not sent."""
    prs = [_pr(245, HEAD_245, comments=[_waiting(OLD_HEAD, AT_1000)])]
    fake = _hand(Fake(prs=prs))
    assert fake.dispatched == []
    assert "0 waiting" in _summary(capsys.readouterr().out)


def test_only_the_qa_bots_waiting_note_counts(switch_on):
    forged = _note(merge_slot.waiting_note(HEAD_245, 301), author="someone")
    prs = [_pr(245, HEAD_245, comments=[forged])]
    assert _hand(Fake(prs=prs)).dispatched == []


def test_a_draft_or_an_unreadable_thread_is_not_handed_the_slot(switch_on):
    draft = _pr(245, HEAD_245, draft=True, comments=[_waiting(HEAD_245, AT_1000)])
    assert _hand(Fake(prs=[draft])).dispatched == []


def test_once_per_pull_request_per_main_tip(switch_on):
    """ACCEPTANCE: the same pass again at the same `main` tip does not send
    #245 again and sends #246; once `main` moves, #245 is eligible again."""
    prs = _three_waiting()
    first = _hand(Fake(prs=prs))
    assert first.dispatched == [245]
    receipt = _note(first.notes[0][1], author=WORKER, at="2026-12-19T19:00:00Z")
    prs[0]["comments"].append(receipt)

    second = _hand(Fake(prs=prs))
    assert second.dispatched == [246]

    moved = _hand(Fake(prs=prs, main=MAIN_2))
    assert moved.dispatched == [245]
    assert moved.notes[0][1].startswith(_handoff_opener(HEAD_245, MAIN_2))


def test_a_receipt_someone_else_wrote_does_not_count(switch_on):
    prs = _three_waiting()
    prs[0]["comments"].append(_note(_handoff_opener(HEAD_245) + " forged",
                                    author="someone"))
    assert _hand(Fake(prs=prs)).dispatched == [245]


def test_at_most_one_dispatch_a_pass(switch_on):
    prs = _three_waiting()
    prs[2]["comments"].append(_waiting(HEAD_247, AT_1020))
    assert len(_hand(Fake(prs=prs)).dispatched) == 1


def test_a_stale_holder_hands_the_slot_on_as_a_free_one_does(switch_on, capsys):
    """ACCEPTANCE: slot held by a stale holder (`stale=` printed)."""
    fake = _hand(Fake(holder=_held(301, OLD_HEAD, "holder-merged"),
                      prs=_three_waiting()))
    assert fake.dispatched == [245]
    body = fake.notes[0][1]
    assert body.startswith(_handoff_opener(HEAD_245))
    assert "stale" in body and "holder-merged" in body, body
    line = _summary(capsys.readouterr().out)
    assert "#301" in line and "stale" in line, line


@pytest.mark.parametrize("draft, sent, says", [
    (True, [245], "stale (holder-draft)"), (False, [301], "fresh")])
def test_a_holder_that_is_a_draft_hands_the_slot_on(switch_on, capsys, monkeypatch,
                                                    draft, sent, says):
    """DRE-14186: the holder's line is the one `merge_slot.py` itself prints for it.
    The same holder, not a draft, keeps the slot and is sent back as before."""
    github = slot_tests.FakeGitHub()
    github.put(7, slot_tests.held(301, head=OLD_HEAD))
    github.pull(301, head=OLD_HEAD, draft=draft)
    monkeypatch.setattr(slot_tests, "REPO", REPO)
    monkeypatch.setattr(merge_slot, "_run_gh", github)
    monkeypatch.setattr(merge_slot, "_now", lambda: slot_tests.NOW)
    assert merge_slot.main(["holder", "--repo", REPO]) == 0
    printed = capsys.readouterr().out

    fake = _hand(Fake(holder=printed, prs=_three_waiting(),
                      holder_pr=_pr(301, OLD_HEAD, draft=draft)))
    assert fake.dispatched == sent
    line = _summary(capsys.readouterr().out)
    assert "#301" in line and says in line, line


def test_a_failed_dispatch_posts_nothing_and_is_recorded(switch_on):
    fake = _hand(Fake(prs=_three_waiting(), dispatch_rc=1))
    assert fake.notes == []
    assert reconcile._write_failures


def test_a_failed_listing_dispatches_nothing_and_says_so(switch_on, capsys):
    fake = _hand(Fake(prs=_three_waiting(), listing_rc=1))
    assert fake.dispatched == []
    line = _summary(capsys.readouterr().out)
    assert "could not be read" in line and "none" in line, line


# --------------------------------------------------------------------------
# 2. the holder pass: a fresh holder goes back once its checks finish
# --------------------------------------------------------------------------
REFRESHED = "7" * 40


def _holder_case(branch, comments=(), **kw):
    holder_pr = _pr(301, REFRESHED, branch=branch, comments=comments)
    return Fake(holder=_held(301, "6" * 40), holder_pr=holder_pr,
                prs=_three_waiting(), **kw)


@pytest.mark.parametrize("branch", ["repair/main-red-ci", "agent/DRE-301-prelaunch"])
def test_a_fresh_holder_goes_back_once_its_checks_finish(switch_on, capsys, branch):
    """ACCEPTANCE: held fresh by a `repair/` pull request, and by a
    `prelaunch` `agent/` one with no critic verdict, at a refreshed head
    whose gating checks have all finished — one dispatch, one line."""
    fake = _hand(_holder_case(branch))
    assert fake.dispatched == [301]
    assert len(fake.notes) == 1
    number, body = fake.notes[0]
    assert number == 301
    assert body.startswith(_holder_opener(REFRESHED)), body
    assert "11:10" in body and "PT" in body, body
    assert not any(c[1:3] == ["pr", "list"] for c in fake.calls), (
        "no hand-off listing while the holder is fresh")
    assert not any("release.json" in " ".join(c) for c in fake.calls)
    line = _summary(capsys.readouterr().out)
    assert "#301" in line, line

    # Run again on the same head: the line it posted stops a second send.
    again = _holder_case(branch, comments=[_note(body, author=WORKER)])
    assert _hand(again).dispatched == []


def test_the_regate_receipt_for_the_head_also_stops_the_holder_pass(switch_on):
    receipt = _note(f"🔁 regate @{REFRESHED}: PR #301 sent back", author=WORKER)
    assert _hand(_holder_case("agent/x", comments=[receipt])).dispatched == []


def test_a_holder_with_a_check_still_running_waits(switch_on):
    fake = _hand(_holder_case("agent/x", checks=[
        _check(), _check(name="CI / lint", status="in_progress", suite=11)]))
    assert fake.dispatched == []


def test_a_holder_with_a_workflow_run_still_queued_waits(switch_on):
    fake = _hand(_holder_case("agent/x", runs=[
        _run(), _run(suite=12, status="queued", path=".github/workflows/e2e.yml")]))
    assert fake.dispatched == []


def test_a_holder_with_a_failed_check_goes_back_the_same_way(switch_on):
    """The gate's clash step holds it and frees the slot."""
    fake = _hand(_holder_case("agent/x", checks=[_check(conclusion="failure")]))
    assert fake.dispatched == [301]


def test_a_holder_with_no_gating_check_yet_waits(switch_on):
    assert _hand(_holder_case("agent/x", checks=[])).dispatched == []


@pytest.mark.parametrize("which", ["checks", "runs"])
def test_unreadable_checks_or_runs_dispatch_nothing(switch_on, which):
    fake = _hand(_holder_case("agent/x", **{which: "unreadable"}))
    assert fake.dispatched == []


def test_a_holder_outside_the_set_or_a_draft_is_not_sent(switch_on):
    assert _hand(_holder_case("feature/x")).dispatched == []
    fake = _holder_case("agent/x")
    fake.holder_pr["isDraft"] = True
    assert _hand(fake).dispatched == []


# --------------------------------------------------------------------------
# 3. unreadable, and off
# --------------------------------------------------------------------------
def test_an_unreadable_holder_dispatches_nothing_and_says_so(switch_on, capsys):
    """ACCEPTANCE: `holder=unreadable` makes no hand-off or holder dispatch."""
    fake = _hand(Fake(holder=UNREADABLE, prs=_three_waiting()))
    assert fake.dispatched == []
    assert not any(c[1:3] == ["pr", "list"] for c in fake.calls)
    line = _summary(capsys.readouterr().out)
    assert "holder=unreadable" in line and "none" in line, line


def test_a_holder_read_that_crashes_reads_as_unreadable(switch_on, capsys):
    fake = _hand(Fake(holder=None, prs=_three_waiting()))
    assert fake.dispatched == []
    line = _summary(capsys.readouterr().out)
    assert "holder=unreadable (the slot script ended with exit 1)" in line
    assert "boom" not in line, "what the script wrote is never repeated"


def test_a_holder_read_that_takes_too_long_is_named(switch_on, capsys):
    class Slow(Fake):
        def __call__(self, argv, **kwargs):
            if any(str(a).endswith("merge_slot.py") for a in argv):
                raise reconcile.subprocess.TimeoutExpired(argv, kwargs["timeout"])
            return super().__call__(argv, **kwargs)
    fake = _hand(Slow(prs=_three_waiting()))
    assert fake.dispatched == []
    assert ("holder=unreadable (the slot script did not finish: TimeoutExpired)"
            in _summary(capsys.readouterr().out))


@pytest.mark.parametrize("message, times, sent, says", [
    (slot_tests.free(301), 1, [245], "holder=none"),
    (slot_tests.free(301), 99, [], "failed (HTTP 502)"),
    ("merge-slot something else", 0, [], "the record at generation 7 is unreadable"),
], ids=["fails once", "keeps failing", "a record nobody can parse"])
def test_a_failed_slot_read_is_tried_again_in_the_same_pass(
        switch_on, capsys, monkeypatch, message, times, sent, says):
    """The holder's line is the one `merge_slot.py` itself prints for it."""
    github = slot_tests.FailsFirst("matching-refs", times)
    github.put(7, message)
    monkeypatch.setattr(slot_tests, "REPO", REPO)
    monkeypatch.setattr(merge_slot, "_run_gh", github)
    monkeypatch.setattr(merge_slot, "_sleep", lambda _s: None, raising=False)
    assert merge_slot.main(["holder", "--repo", REPO]) == 0
    printed = capsys.readouterr().out

    fake = _hand(Fake(holder=printed, prs=_three_waiting()))
    assert fake.dispatched == sent
    line = _summary(capsys.readouterr().out)
    assert says in line, line


@pytest.mark.parametrize("doc", [None, {"recheck_new_tests": True},
                                 {"require_current_main": False},
                                 {"require_current_main": "yes"}])
def test_switch_off_reads_no_slot(tmp_path, doc):
    """ACCEPTANCE: switch off or no declaration — no `merge_slot.py` call."""
    if doc is not None:
        _declare(tmp_path, doc)
    fake = _hand(Fake(prs=_three_waiting()))
    assert fake.calls == []


# --------------------------------------------------------------------------
# 4. the scoped pass
# --------------------------------------------------------------------------
def test_a_merge_slot_reason_is_a_scoped_pass(monkeypatch, capsys):
    monkeypatch.setenv("SWEEP_REASON", "merge-slot")
    monkeypatch.delenv("SWEEP_CARD", raising=False)
    assert reconcile.MERGE_SLOT_REASON == "merge-slot"
    scope = reconcile.sweep_scope()
    assert scope == reconcile.SweepScope("merge-slot", None, ())
    assert "sweep-scope: merge-slot — the merge slot's pass only" in capsys.readouterr().out


def test_the_scoped_pass_runs_hand_merge_slot_only(monkeypatch, switch_on, capsys):
    """ACCEPTANCE: `SWEEP_REASON=merge-slot` runs `hand_merge_slot` only — no
    Linear request, no other pass."""
    monkeypatch.setenv("SWEEP_REASON", "merge-slot")
    fake = Fake(prs=_three_waiting())
    ran = []
    real = reconcile.hand_merge_slot

    def record():
        ran.append("hand_merge_slot")
        real()

    with patch.object(reconcile.subprocess, "run", side_effect=fake), \
            patch.object(reconcile, "hand_merge_slot", side_effect=record), \
            patch.object(reconcile, "main",
                         side_effect=AssertionError("no full pass")), \
            patch.object(reconcile.linear_ops, "gql",
                         side_effect=AssertionError("no Linear read")), \
            patch.object(reconcile.linear_ops, "open_pass",
                         side_effect=AssertionError("no Linear pass")):
        reconcile.run([])
    assert ran == ["hand_merge_slot"]
    assert fake.dispatched == [245]
    out = capsys.readouterr().out
    assert "sweep-scope: merge-slot" in out


def test_the_scoped_pass_exits_red_on_a_failed_write(monkeypatch, switch_on):
    monkeypatch.setenv("SWEEP_REASON", "merge-slot")
    fake = Fake(prs=_three_waiting(), dispatch_rc=1)
    with patch.object(reconcile.subprocess, "run", side_effect=fake), \
            pytest.raises(SystemExit) as raised:
        reconcile.run([])
    assert raised.value.code not in (0, None)


def test_the_full_pass_runs_hand_merge_slot_beside_the_regate():
    source = Path(reconcile.__file__).read_text(encoding="utf-8")
    body = source[source.index("        for backstop in ("):]
    body = body[:body.index("        ):")]
    assert "            regate_green_unmerged,\n" in body
    assert "            hand_merge_slot,\n" in body
    assert body.index("hand_merge_slot,") > body.index("regate_green_unmerged,")


# --------------------------------------------------------------------------
# 5. the stale-merge-ref refresh leaves the holder alone
# --------------------------------------------------------------------------
def _refresh(state, holder):
    """`refresh_stale_merge_refs()` over DRE-10707's own fake, with the
    `merge_slot.py holder` run answered here."""
    inner = stale._run_factory(state)
    state.setdefault("slot_reads", [])

    def fake_run(argv, **kwargs):
        if any(str(a).endswith("merge_slot.py") for a in argv):
            state["slot_reads"].append(list(argv))
            return SimpleNamespace(returncode=0, stdout=holder, stderr="")
        return inner(argv, **kwargs)

    with patch.object(stale, "_run_factory", lambda _state: fake_run):
        return stale._sweep(state, sweep_cap=1)


def test_the_refresh_skips_the_holder_and_refreshes_another(switch_on, capsys):
    """ACCEPTANCE: no `update-branch` for the slot's holder, the skip line,
    and another eligible pull request still refreshed in the same pass —
    approved first — with the holder costing none of the per-pass cap."""
    approve = {"author": {"login": QA},
               "body": f"**QA Critic** — VERDICT: APPROVE @{'e' * 40}"}
    holder = stale._pr(number=2240, sha="a" * 40, comments=[approve])
    other = stale._pr(number=2241, sha="f" * 40)
    state = _refresh(stale._state([holder, other]), _held(2240, "a" * 40))
    assert len(state["slot_reads"]) == 1
    puts = [" ".join(p["argv"]) for p in state["puts"]]
    assert len(puts) == 1, puts
    assert "pulls/2241/update-branch" in puts[0]
    out = capsys.readouterr().out
    assert "stale-merge-ref: PR #2240 holds the merge slot — not refreshed" in out
    assert not any("/compare/" in " ".join(c["argv"]) and "a" * 40 in " ".join(c["argv"])
                   for c in state["gh"]), "the holder costs no API read"


def test_the_holder_skip_keeps_dre_10707s_approved_first_order(switch_on, capsys):
    """ACCEPTANCE: with the approved holder skipped, the one refresh the
    pass may make (cap 1) still goes approved first: #2242, approved, ahead
    of the older, unapproved #2241."""
    holder = stale._pr(number=2240, sha="a" * 40, comments=[stale._approve("a" * 40)])
    older = stale._pr(number=2241, sha="f" * 40)
    approved = stale._pr(number=2242, sha="e" * 40, comments=[stale._approve("e" * 40)])
    state = _refresh(stale._state([approved, older, holder]), _held(2240, "a" * 40))
    puts = [" ".join(p["argv"]) for p in state["puts"]]
    assert len(puts) == 1, puts
    assert "pulls/2242/update-branch" in puts[0], puts
    assert "PR #2240 holds the merge slot — not refreshed" in capsys.readouterr().out


def test_an_unreadable_holder_refreshes_nothing_and_lists_nothing(switch_on, capsys):
    """ACCEPTANCE: `holder=unreadable` makes no listing read and no refresh."""
    state = _refresh(stale._state([stale._pr(number=2241)]), UNREADABLE)
    assert state["gh"] == [], "nothing listed, nothing read"
    assert state["puts"] == []
    assert ("stale-merge-ref: the merge slot's holder could not be read — no "
            "pull request is refreshed this pass") in capsys.readouterr().out


def test_a_free_slot_changes_nothing_in_the_refresh(switch_on):
    state = _refresh(stale._state([stale._pr(number=2241)]), FREE)
    assert len(state["slot_reads"]) == 1
    assert len(state["puts"]) == 1


def test_switch_off_the_refresh_makes_the_calls_it_always_made(tmp_path):
    """ACCEPTANCE: with the switch off, the recorded calls equal DRE-10707's."""
    _declare(tmp_path, {"require_current_main": False})
    off = _refresh(stale._state([stale._pr(number=2241)]), FREE)
    tmp_path.joinpath(".github/bureau/merge-recheck.json").unlink()
    # Each run is its own pass, started the way `main()` starts one: the
    # drawing reader's answers are the pass's (DRE-10898).
    reconcile.reset_sweep_cards()
    absent = _refresh(stale._state([stale._pr(number=2241)]), FREE)
    reconcile.reset_sweep_cards()
    baseline = stale._sweep(stale._state([stale._pr(number=2241)]), sweep_cap=1)
    assert off["slot_reads"] == [] and absent["slot_reads"] == []
    assert [c["argv"] for c in off["gh"]] == [c["argv"] for c in baseline["gh"]]
    assert [c["argv"] for c in absent["gh"]] == [c["argv"] for c in baseline["gh"]]


def test_the_off_switch_still_comes_first(switch_on):
    with patch.object(reconcile, "STALE_MERGE_REFRESH_CAP", 0):
        state = _refresh(stale._state([stale._pr(number=2241)]), FREE)
    assert state["slot_reads"] == []
    assert state["gh"] == []


# --------------------------------------------------------------------------
# 6. the scoped pass's own concurrency group
# --------------------------------------------------------------------------
def test_the_scoped_pass_runs_in_its_own_concurrency_group():
    """ACCEPTANCE: GitHub keeps one pending run per group and a newer pending
    run replaces it, so a wake must not share the scheduled pass's group."""
    doc = yaml.safe_load((ROOT / ".github" / "workflows" / "reconcile.yml")
                         .read_text(encoding="utf-8"))
    concurrency = doc["jobs"]["sweep"]["concurrency"]
    assert concurrency["group"] == (
        "${{ inputs.sweep_reason == 'merge-slot' && 'reconcile-merge-slot' "
        "|| 'reconcile' }}")
    assert concurrency["cancel-in-progress"] is False


def test_the_reason_word_is_one_constant():
    text = (ROOT / ".github" / "workflows" / "reconcile.yml").read_text(encoding="utf-8")
    assert f"'{reconcile.MERGE_SLOT_REASON}'" in text
    assert mock  # imported for the scoped-pass tests' patches
