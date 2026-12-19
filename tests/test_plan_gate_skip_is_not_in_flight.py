"""RED-first: a planner run that only skipped is not in flight (DRE-11553).

THE INCIDENT (DRE-10495, 2026-12-18, 6:41 PM PT). A hold was lifted and the
card moved to Planning just as its last planner run was ending.

    run 50430978555 (A)  the planner run that had just parked the card,
                         still finishing
    run 50433003339 (B)  dispatched while A ran; counted A as in flight and
                         skipped at 6:45 PM PT — rightly
    run 50433182949 (C)  dispatched while B was running its skip; counted B
                         as in flight and skipped at 6:47 PM PT — wrongly

Nothing planned the card. The same happened again at 8:01 PM PT. The guard
counted every run of the workflow on the card that had not finished, and a
run that is only skipping planned nothing, so one skip caused the next.

THE FIX UNDER TEST. A run that refused at the guard says so on the card: its
`🤖 Dispatch skipped:` receipt names the run. A later dispatch passes over a
run whose receipt the pipeline posted. A run with no receipt, a receipt
nobody can vouch for, or a thread that cannot be read still counts, as
before. Only a DUPLICATE-dispatch receipt (condition (c)) passes a run over:
a hand-back (f) fired a build on its way out and still counts, so a second
dispatch for the same move is its duplicate. The receipt is read off Linear,
not the read door's copy, which in plan.yml's env routinely predates it.

Run: cd bureau-pipeline && python3 -m pytest tests/test_plan_gate_skip_is_not_in_flight.py -v
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")
os.environ.setdefault("GH_TOKEN", "x")

import dedupe_dispatch  # noqa: E402

CARD = "DRE-10495"
A, B, C = "50430978555", "50433003339", "50433182949"
JOB = f"call / bureau-card: {CARD}"


def _run(run_id, created, updated, status="completed", attempt=1):
    return {"id": run_id, "created_at": created, "updated_at": updated,
            "status": status, "run_attempt": attempt}


def _receipt(run_id, author=True):
    return {"body": f"🤖 Dispatch skipped: a planner run for {CARD} was already "
                    "in flight when this dispatch arrived (run 1) — duplicate "
                    "dispatch. This run planned nothing and moved no lane. Run: "
                    f"https://github.com/dreadnought-foundry/bureau-pipeline/"
                    f"actions/runs/{run_id}",
            "authored_by_pipeline": author}


@pytest.fixture()
def _env(tmp_path, monkeypatch):
    out = tmp_path / "github_output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "1")
    monkeypatch.setenv("GITHUB_SERVER_URL", "https://github.com")
    monkeypatch.setenv("GITHUB_REPOSITORY", "dreadnought-foundry/bureau-pipeline")
    monkeypatch.setenv("REPO", "dreadnought-foundry/bureau-pipeline")
    monkeypatch.setenv("TRIGGER_STATE", "planning")
    monkeypatch.delenv("SENT_BY_RUN", raising=False)
    return out


def _gate(out, monkeypatch, own_id, runs, thread, lane="Planning",
          thread_error=None):
    """One `plan-gate` run as `own_id`, GitHub and Linear stubbed. `runs` is the
    workflow's run list as this run reads it, newest first; `thread` is the
    card's comments, and the receipt this run posts is appended to it, so a
    later gate reads what an earlier one actually wrote. Returns the skip line."""
    monkeypatch.setenv("GITHUB_RUN_ID", own_id)
    out.write_text("")
    created = {r["id"]: r["created_at"] for r in runs}

    def post(_card, body):
        thread.append({"body": body, "authored_by_pipeline": True})

    records = (dict(side_effect=thread_error) if thread_error
               else dict(side_effect=lambda _card, **_kw: list(thread)))
    with patch.object(dedupe_dispatch, "_run_meta", side_effect=lambda rid: {
             "created_at": created[rid], "workflow_id": "12345"}), \
         patch.object(dedupe_dispatch, "_workflow_runs", return_value=runs), \
         patch.object(dedupe_dispatch, "_run_job_names", return_value=[JOB]), \
         patch.object(dedupe_dispatch, "_current_lane", return_value=lane), \
         patch.object(dedupe_dispatch.linear_ops, "comment_records", **records), \
         patch.object(dedupe_dispatch.linear_ops, "cmd_comment", side_effect=post):
        dedupe_dispatch.cmd_plan_gate(CARD)
    return [line for line in out.read_text().splitlines()
            if line.startswith("skip=")][0]


# --------------------------------------------------------------------------
# Criterion 1 — the 6:41 PM PT sequence: B skips, C proceeds and plans
# --------------------------------------------------------------------------
def test_the_641_pm_sequence_plans_the_card_once(_env, monkeypatch):
    """A was finishing when B was dispatched; C was dispatched while B was
    running its skip. B is a duplicate of A and skips. C counted B as in
    flight and skipped too — the defect. C must proceed."""
    thread = []
    # B's gate: A had not finished when B was created; C does not exist yet.
    b_reads = [
        _run(B, "2026-12-19T02:41:20Z", "2026-12-19T02:44:05Z", "in_progress"),
        _run(A, "2026-12-19T02:10:00Z", "2026-12-19T02:43:40Z"),
    ]
    assert _gate(_env, monkeypatch, B, b_reads, thread) == "skip=true"
    assert len(thread) == 1 and f"/actions/runs/{B}" in thread[0]["body"]

    # C's gate, after B ends (the per-card concurrency group): B had not
    # finished when C was created, and A had.
    c_reads = [
        _run(C, "2026-12-19T02:44:30Z", "2026-12-19T02:46:50Z", "in_progress"),
        _run(B, "2026-12-19T02:41:20Z", "2026-12-19T02:45:10Z"),
        _run(A, "2026-12-19T02:10:00Z", "2026-12-19T02:43:40Z"),
    ]
    assert _gate(_env, monkeypatch, C, c_reads, thread) == "skip=false"
    assert len(thread) == 1, "C posted no skip receipt — it plans"


def test_the_sequence_replayed_on_the_pure_core():
    """The same replay without the CLI: the receipt B posted takes B out of
    C's in-flight list, and `plan_decide` proceeds."""
    runs = [
        _run(B, "2026-12-19T02:41:20Z", "2026-12-19T02:45:10Z"),
        _run(A, "2026-12-19T02:10:00Z", "2026-12-19T02:43:40Z"),
    ]
    candidates = dedupe_dispatch.in_flight_when_dispatched(
        runs, C, "2026-12-19T02:44:30Z")
    assert [r["id"] for r in candidates] == [B]
    refused = dedupe_dispatch.refused_runs([_receipt(B)])
    found = dedupe_dispatch.planning_sibling(
        candidates, CARD, lambda _rid: [JOB], lambda: refused)
    assert found == []
    assert dedupe_dispatch.plan_decide(
        CARD, "planning", "Planning", found).skip is False


# --------------------------------------------------------------------------
# Criterion 2 — two dispatches for one entry while a real run is in flight
# --------------------------------------------------------------------------
def test_a_double_fire_behind_a_real_planner_run_still_skips_twice(_env, monkeypatch):
    """R is really planning. D1 and D2 are one lane entry fired twice while R
    runs. D1 skips on R. D2 reads D1 first (newest first) — D1 posted a
    receipt and is passed over — and must still find R and skip."""
    R, D1, D2 = "50440000001", "50440000002", "50440000003"
    thread = []
    d1_reads = [
        _run(D2, "2026-12-19T04:01:05Z", "2026-12-19T04:01:05Z", "queued"),
        _run(D1, "2026-12-19T04:01:05Z", "2026-12-19T04:20:00Z", "in_progress"),
        _run(R, "2026-12-19T03:40:00Z", "2026-12-19T04:19:00Z"),
    ]
    assert _gate(_env, monkeypatch, D1, d1_reads, thread) == "skip=true"
    d2_reads = [
        _run(D2, "2026-12-19T04:01:05Z", "2026-12-19T04:21:00Z", "in_progress"),
        _run(D1, "2026-12-19T04:01:05Z", "2026-12-19T04:20:30Z"),
        _run(R, "2026-12-19T03:40:00Z", "2026-12-19T04:19:00Z"),
    ]
    assert _gate(_env, monkeypatch, D2, d2_reads, thread) == "skip=true"
    assert R in thread[-1]["body"], "D2 refused on the run that was planning"


def test_a_double_fire_with_nothing_else_in_flight_still_loses_one():
    """The first of a double fire proceeds and plans, so it posts no receipt:
    the second still counts it, as `plan_decide` does today."""
    first = _run("7001", "2026-12-19T04:01:05Z", "2026-12-19T04:30:00Z")
    found = dedupe_dispatch.planning_sibling(
        [first], CARD, lambda _rid: [JOB], lambda: frozenset())
    assert dedupe_dispatch.plan_decide(CARD, "planning", "Planning", found).skip


# --------------------------------------------------------------------------
# Criterion 3 — a run whose state cannot be read still counts
# --------------------------------------------------------------------------
def test_an_unreadable_thread_counts_the_run_as_before(_env, monkeypatch):
    """C's own case, with the card's comments unreadable: whether B skipped
    cannot be told, so B counts and C skips, exactly as today."""
    thread = [_receipt(B)]
    c_reads = [
        _run(C, "2026-12-19T02:44:30Z", "2026-12-19T02:46:50Z", "in_progress"),
        _run(B, "2026-12-19T02:41:20Z", "2026-12-19T02:45:10Z"),
    ]
    assert _gate(_env, monkeypatch, C, c_reads, thread,
                 thread_error=RuntimeError("linear 500")) == "skip=true"


def test_an_unreadable_thread_counts_on_the_pure_core():
    def boom():
        raise RuntimeError("linear 500")
    run = _run(B, "2026-12-19T02:41:20Z", "2026-12-19T02:45:10Z")
    assert dedupe_dispatch.planning_sibling(
        [run], CARD, lambda _rid: [JOB], boom) == [run]


def test_a_run_with_no_receipt_still_counts():
    run = _run(A, "2026-12-19T02:10:00Z", "2026-12-19T02:43:40Z")
    refused = dedupe_dispatch.refused_runs([_receipt(B)])
    assert dedupe_dispatch.planning_sibling(
        [run], CARD, lambda _rid: [JOB], lambda: refused) == [run]


def test_a_receipt_the_pipeline_did_not_write_vouches_for_nothing():
    """Anyone with comment access can type the receipt's words. Only a
    receipt the pipeline's own identity posted takes a run out of the count —
    otherwise one stray comment would let a duplicate plan run."""
    assert dedupe_dispatch.refused_runs([_receipt(B, author=False)]) == frozenset()


def test_a_rerun_of_a_skipped_run_counts_again():
    """A re-run keeps its run id and is let through the guard (the re-run
    carve-out), so the old receipt no longer says what the run is doing."""
    run = _run(B, "2026-12-19T02:41:20Z", "2026-12-19T02:55:00Z",
               "in_progress", attempt=2)
    refused = dedupe_dispatch.refused_runs([_receipt(B)])
    assert dedupe_dispatch.planning_sibling(
        [run], CARD, lambda _rid: [JOB], lambda: refused) == [run]


# --------------------------------------------------------------------------
# The receipt is the signal: one shape, written and read
# --------------------------------------------------------------------------
def test_refused_runs_reads_the_run_the_receipt_names():
    other = {"body": "🧠 model-attempt: run https://github.com/x/y/actions/runs/1",
             "authored_by_pipeline": True}
    assert dedupe_dispatch.refused_runs(
        [other, _receipt(B), _receipt(C)]) == frozenset({B, C})


def _written(monkeypatch, run_id, decision):
    """The receipt `_receipt` posts for `decision` as run `run_id`."""
    monkeypatch.setenv("GITHUB_RUN_ID", run_id)
    thread = []
    with patch.object(dedupe_dispatch.linear_ops, "cmd_comment",
                      side_effect=lambda _c, body: thread.append(
                          {"body": body, "authored_by_pipeline": True})):
        dedupe_dispatch._receipt(CARD, decision,
                                 "This run planned nothing and moved no lane.")
    return thread


def test_the_receipt_the_gate_writes_is_the_one_the_reader_parses(_env, monkeypatch):
    """Composed through the real `_receipt` from a real `plan_decide` (c)
    decision — the one skip this change passes over."""
    duplicate = dedupe_dispatch.plan_decide(
        CARD, "planning", "Planning", [_run(A, "2026-12-19T02:10:00Z", "")])
    assert duplicate.skip and not duplicate.hand_back
    thread = _written(monkeypatch, B, duplicate)
    assert thread[0]["body"].startswith(dedupe_dispatch.SKIP_RECEIPT)
    assert dedupe_dispatch.refused_runs(thread) == frozenset({B})


def test_a_hand_back_receipt_is_not_passed_over(_env, monkeypatch):
    """Condition (f) skips the plan but FIRES A BUILD: its receipt is not a
    run that did nothing, so it never takes the run out of the count."""
    hand_back = dedupe_dispatch.plan_decide(
        CARD, "In Progress", "In Progress", [], one_off=True)
    assert hand_back.skip and hand_back.hand_back
    thread = _written(monkeypatch, B, hand_back)
    assert thread[0]["body"].startswith(dedupe_dispatch.SKIP_RECEIPT)
    assert dedupe_dispatch.refused_runs(thread) == frozenset()


@pytest.mark.parametrize("decision", [
    dedupe_dispatch.plan_decide(CARD, "planning", "Green Light", []),        # (d)
    dedupe_dispatch.plan_decide(CARD, dedupe_dispatch.PARK_LANE,
                                dedupe_dispatch.PARK_LANE, [],
                                labels=[dedupe_dispatch.HOLD_LABEL]),        # (e)
    dedupe_dispatch.Decision(True, "x"),
], ids=["lane-moved-on", "parked", "any-other-reason"])
def test_only_a_duplicate_dispatch_receipt_is_passed_over(_env, monkeypatch, decision):
    assert decision.skip and not decision.hand_back
    thread = _written(monkeypatch, B, decision)
    assert dedupe_dispatch.refused_runs(thread) == frozenset()


def test_two_hand_back_dispatches_fire_one_build(_env, monkeypatch):
    """The (f) sequence: one move into In Progress dispatched twice. X1 hands
    the one-off back as a build and posts its receipt; X2, dispatched while X1
    ran, must count X1 — a duplicate (c) — and never fire a second build.
    The build's own liveness reads are stubbed in their not-yet-visible case."""
    X1, X2 = "700001", "700002"
    monkeypatch.setenv("TRIGGER_STATE", "In Progress")
    fired = []
    x1_reads = [_run(X1, "2026-12-19T05:00:00Z", "2026-12-19T05:00:30Z", "in_progress")]
    x2_reads = [
        _run(X2, "2026-12-19T05:00:01Z", "2026-12-19T05:01:00Z", "in_progress"),
        _run(X1, "2026-12-19T05:00:00Z", "2026-12-19T05:00:40Z"),
    ]
    thread = []
    with patch.object(dedupe_dispatch, "_one_off_card",
                      return_value={"identifier": CARD}), \
         patch.object(dedupe_dispatch, "_build_in_flight", return_value=False), \
         patch.object(dedupe_dispatch, "_build_started", return_value=False), \
         patch.object(dedupe_dispatch.plan_run, "fire",
                      side_effect=lambda *_a, **_k: fired.append(
                          os.environ["GITHUB_RUN_ID"]) or (True, "")):
        _gate(_env, monkeypatch, X1, x1_reads, thread, lane="In Progress")
        _gate(_env, monkeypatch, X2, x2_reads, thread, lane="In Progress")
    assert fired == [X1]
    assert "duplicate dispatch" in thread[-1]["body"]


# --------------------------------------------------------------------------
# The receipt is read off Linear, never the read door's copy: in plan.yml the
# door is on with a 120 s card max age, and a receipt seconds old is not in it
# --------------------------------------------------------------------------
import json as _json  # noqa: E402
import urllib.request as _urlrequest  # noqa: E402

sys.path.insert(0, str(ROOT / "tests"))
import linear_ops  # noqa: E402
from bureau_read_fakes import FakeDoor, FakeIssuer, card, door_env  # noqa: E402

_DOOR_ENVS = ("BUREAU_READ", "BUREAU_READ_URL", "BUREAU_READ_AUDIENCE",
              "BUREAU_PIPELINE_REF", "ACTIONS_ID_TOKEN_REQUEST_URL",
              "ACTIONS_ID_TOKEN_REQUEST_TOKEN", "GITHUB_WORKFLOW", "GITHUB_JOB",
              "BUREAU_READ_CARD_MAX_AGE", "BUREAU_READ_CARD_SEEN_AFTER",
              "BUREAU_LINEAR_READ_ONLY")


class _Resp:
    def __init__(self, body):
        self._body = _json.dumps(body).encode()
        self.headers = {"x-ratelimit-requests-remaining": "100"}

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False


def test_the_receipt_is_read_off_linear_when_the_door_copy_predates_it(monkeypatch):
    """plan.yml's job env: `BUREAU_READ=on`, `BUREAU_READ_CARD_MAX_AGE=120`,
    no floor. The door's copy is from before B posted its receipt; Linear has
    it. The guard must find it — the 6:41 PM PT sequence under the real env."""
    for name in _DOOR_ENVS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(linear_ops.time, "sleep", lambda _s: None)
    monkeypatch.setenv("LINEAR_API_KEY", "test-key")
    monkeypatch.delenv(linear_ops.FALLBACK_ENV, raising=False)
    monkeypatch.delenv(linear_ops.HOME_ENV, raising=False)
    monkeypatch.setenv(linear_ops.IDENTITY_ENV, "fleet")
    linear_ops.reset_pass_cache()
    receipt = _receipt(B)["body"]
    on_linear = card(CARD, "Planning", comments=[receipt])
    linear_asked = []

    def urlopen(req, *a, **k):
        if not req.full_url.startswith(linear_ops.API):
            return real(req, *a, **k)
        query = _json.loads(req.data)["query"]
        linear_asked.append(query)
        if query.strip() == "query { viewer { id } }":
            return _Resp({"data": {"viewer": {"id": "fleet-user"}}})
        if "number: {in: $numbers}" in query:
            return _Resp({"data": {"issues": {"nodes": [on_linear]}}})
        raise AssertionError(f"an unstubbed Linear read: {query[:80]!r}")

    real = _urlrequest.urlopen
    monkeypatch.setattr(_urlrequest, "urlopen", urlopen)
    door_copy = {CARD: card(CARD, "Planning", comments=[])}
    try:
        with FakeIssuer() as issuer, FakeDoor(
                door_copy, as_of="2026-12-19T02:45:50.000Z", age=60.0) as door:
            for key, value in door_env(door_url=door.url, issuer=issuer).items():
                monkeypatch.setenv(key, value)
            monkeypatch.setenv(linear_ops.CARD_MAX_AGE_ENV, "120")
            assert dedupe_dispatch._refused_on_card(CARD) == frozenset({B})
    finally:
        linear_ops.reset_pass_cache()
    assert any("number: {in: $numbers}" in q for q in linear_asked), \
        "the thread was read off Linear"


def test_the_thread_is_read_only_when_a_sibling_was_found():
    """No run of this card in flight costs no Linear read."""
    asked = []
    other = _run("8001", "2026-12-19T02:10:00Z", "2026-12-19T02:50:00Z")
    assert dedupe_dispatch.planning_sibling(
        [other], CARD, lambda _rid: ["call / bureau-card: DRE-1"],
        lambda: asked.append(1) or frozenset()) == []
    assert asked == []


# --- Review round 2: the default call shape, and the door's own account ----

def test_a_default_comment_records_call_passes_no_door_keyword():
    """Nineteen test files stand in for `_thread_and_viewer` with a fake that
    takes no `door` keyword (tests/test_proof_gap.py's `_Board.thread` among
    them). A caller that never asked for `door=False` must reach it exactly
    as before this card, or every one of those fakes raises a TypeError —
    `scripts unit tests (part 3)` on 216866d."""
    seen = []

    def no_door(identifier, *needs, whole=False):
        seen.append((identifier, whole))
        return [{"body": "hi", "user": {"id": "me"}, "createdAt": None}], "me"

    with patch.object(linear_ops, "_thread_and_viewer", no_door):
        rows = linear_ops.comment_records(CARD)
    assert seen == [(CARD, False)]
    assert rows[0]["body"] == "hi" and rows[0]["authored_by_pipeline"]


def test_door_false_still_reaches_the_thread_read():
    asked = []

    def thread(identifier, *needs, whole=False, door=True):
        asked.append(door)
        return [], None

    with patch.object(linear_ops, "_thread_and_viewer", thread):
        linear_ops.comment_records(CARD, door=False)
    assert asked == [False]


def _flat(path):
    return " ".join((ROOT / path).read_text(encoding="utf-8").split())


def test_the_read_door_doc_keeps_the_skip_receipt_read_on_linear():
    """`docs/stage2-read-door-linear-ops.md` is the account of which reads ask
    the door. The guard's receipt read never does, so the doc names it in
    "What stays on Linear, and why" and as the exception to "every
    `linear_ops` thread read ... asks the door first" (DRE-11553 review,
    round 2)."""
    doc = (ROOT / "docs" / "stage2-read-door-linear-ops.md").read_text(encoding="utf-8")
    stays = doc.split("## What stays on Linear, and why", 1)[1].split("\n## ", 1)[0]
    assert "_refused_on_card" in stays and "door=False" in stays
    flat = " ".join(doc.split())
    opt_in = flat.split("**Agent Plan opts in (DRE-8903).**", 1)[1][:900]
    assert "_refused_on_card" in opt_in, \
        "the plan job's 'every thread read asks the door' carries no exception"
    dedupe = flat.split("`dedupe_dispatch`'s lane and label reads", 1)[1][:1500]
    assert "_refused_on_card" in dedupe


def test_the_plan_job_env_comment_names_the_receipt_read():
    """plan.yml's job-env comment says every thread read asks the door; the
    guard step runs under it and its receipt read does not."""
    plan = _flat(".github/workflows/plan.yml")
    said = plan.split("The read door, for every reader in this job (DRE-8903)", 1)[1][:900]
    assert "_refused_on_card" in said
