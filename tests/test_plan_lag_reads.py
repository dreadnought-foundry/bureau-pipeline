"""A reader asks the read door for a card at an age the store can serve (DRE-9824).

In bureau-pipeline's hour of 2026-12-07, 13:00-14:00 PT, 37 pipeline
fallbacks were a card the store held at an age the reader would not take:

* `stale` — the plan job asked with `BUREAU_READ_CARD_MAX_AGE: 60`, and the
  door's answer was FRESH but 0-2 s past it, and no younger on a second ask.
  The door's `as_of` is `max(poll, min(drained, liveness) - 30 s)`
  (agent-bureau `console/backend/pipeline_freshness.py`): never closer than
  thirty seconds to now, and on a quiet board it moves only when the webhook
  canary's next edit lands — every 20 s while a 60-second ask stands, every
  minute otherwise (`pipeline_read_canary.py`). So the age of an untouched
  card climbs from about 35 s to past 60 s every canary cycle, and waiting
  two seconds does not bring it back under. 120 seconds is an age the store
  serves at either pace: 30 s of slack, one minute's edit, a tick and the
  delivery.
* `older-than-needed` — a step read a card its own job wrote seconds before.
  The store reaches a write 40-50 s after it (every served floor wait on
  record that hour), and the floor wait gave up after 10 or 20 s because the
  job's 90-second budget (`bureau_read.ASK_AGAIN_JOB_MAX_WAIT_SECONDS`) was
  already spent by the job's earlier waits. Now a floor wait toward an
  instant is not charged to that budget for the first
  `bureau_read.FLOOR_LAG_SECONDS` after the instant: the wait is bounded by
  the write itself, and a later step's budget is left whole.

The floor itself is unchanged: an answer older than this job's own write is
never served.

Nothing here reaches Linear or the console: the door and its token issuer are
`tests/bureau_read_fakes.py` on 127.0.0.1, Linear is
`tests/test_linear_ops_card_via_door.py`'s stand-in, and every wait is
recorded, never slept — the fake store moves forward by exactly the seconds
the client waited.
"""
from __future__ import annotations

import json
import math
import sys
import urllib.request
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import alarm_repair  # noqa: E402
import bureau_read  # noqa: E402
import linear_ops  # noqa: E402
import medic_retry  # noqa: E402
import plan_bound  # noqa: E402
import spoken_thread  # noqa: E402
import triage_repair  # noqa: E402
import triage_unrepaired  # noqa: E402
from bureau_read_fakes import FakeDoor, FakeIssuer, door_env  # noqa: E402
from test_linear_ops_card_via_door import (  # noqa: E402
    DOOR_ENVS, THREADS, LinearStub, door_card)

WORKFLOWS = ROOT / ".github" / "workflows"
CARD = "DRE-1"
WORLD = {ident: door_card(ident) for ident in THREADS}
#: How far the store trails the job's own write when the read is made.
LAG = 45
#: What the job's earlier steps already booked of its 90-second budget:
#: "typical of a plan job" — the plan job that hour booked 40 and 42 s before
#: its third floor read fell back (run 47919345231), and Alarm Repair 38, 46
#: and 47 s in one job (run 47926303311).
BOOKED = (40, 30)
LINE = "read-door: asked again "
#: Variables a session hands a test that would point the client elsewhere.
SESSION_ENVS = ("BUREAU_READ_TOKEN_BROKER", "BUREAU_READ_TOKEN_BROKER_SECRET",
                "BUREAU_READ_LINES_FILE", "BUREAU_READ_TEST_RUN", "BUREAU_CARD_SNAPSHOT")


# ── the workflows' own settings ─────────────────────────────────────────────


def _workflow(name: str) -> dict:
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))


def job_env(workflow: str, job: str, step: str | None = None) -> dict:
    """The env a step of `job` runs under: the job's, then the step's."""
    spec = _workflow(workflow)["jobs"][job]
    env = dict(spec.get("env") or {})
    if step is not None:
        (found,) = [s for s in spec["steps"] if s.get("name") == step]
        env.update(found.get("env") or {})
    return env


def card_max_age(workflow: str, job: str, step: str | None = None) -> str:
    return str(job_env(workflow, job, step)[linear_ops.CARD_MAX_AGE_ENV])


# ── the fixtures ────────────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def clean(monkeypatch, tmp_path):
    """A fresh process in a fresh job: its own `RUNNER_TEMP`, no session
    variables, every wait recorded and never slept."""
    for name in DOOR_ENVS + SESSION_ENVS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    bureau_read.reset_for_tests()
    linear_ops._budget["own_writes"] = []
    waited: list = []
    monkeypatch.setattr(bureau_read, "_wait", waited.append, raising=False)
    yield waited
    bureau_read.reset_for_tests()


@pytest.fixture
def waits(clean):
    return clean


@pytest.fixture
def linear(monkeypatch):
    monkeypatch.setattr(linear_ops.time, "sleep", lambda _s: None)
    monkeypatch.setenv("LINEAR_API_KEY", "test-key")
    monkeypatch.delenv(linear_ops.FALLBACK_ENV, raising=False)
    monkeypatch.delenv(linear_ops.HOME_ENV, raising=False)
    monkeypatch.setenv(linear_ops.IDENTITY_ENV, "fleet")
    linear_ops.reset_pass_cache()
    stub = LinearStub()
    monkeypatch.setattr(urllib.request, "urlopen", stub)
    yield stub
    linear_ops.reset_pass_cache()


@pytest.fixture
def door(monkeypatch, linear):
    with FakeIssuer() as issuer, FakeDoor(WORLD) as running:
        for key, value in door_env(door_url=running.url, issuer=issuer).items():
            monkeypatch.setenv(key, value)
        yield running


def in_job(monkeypatch, workflow: str, job: str, *, step: str | None = None,
           workflow_name: str, seen_after: str | None = None) -> None:
    """This process is a step of `job`: the workflow's own max-age, its
    name on the fallback line, and the floor its first step writes."""
    monkeypatch.setenv(linear_ops.CARD_MAX_AGE_ENV, card_max_age(workflow, job, step))
    monkeypatch.setenv("GITHUB_WORKFLOW", workflow_name)
    monkeypatch.setenv("GITHUB_JOB", job)
    if seen_after is not None:
        monkeypatch.setenv(linear_ops.CARD_SEEN_AFTER_ENV, seen_after)


def earlier_steps_booked(tmp_path: Path, *seconds: int) -> None:
    """The job's earlier steps' waits, in the record every step shares."""
    with open(tmp_path / bureau_read.ASK_AGAIN_WAITS_FILE, "a", encoding="utf-8") as fh:
        for n in seconds:
            fh.write(json.dumps({"seconds": n, "read": "cards",
                                 "reason": "older-than-needed",
                                 "at": "2026-12-07T21:20:00Z"}) + "\n")


def record(tmp_path: Path) -> list[dict]:
    """The job's wait record, one dict per line."""
    path = tmp_path / bureau_read.ASK_AGAIN_WAITS_FILE
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def booked(tmp_path: Path) -> int:
    return sum(line["seconds"] for line in record(tmp_path))


def free_spent(tmp_path: Path) -> int:
    return sum(line.get("free", 0) for line in record(tmp_path))


def wrote_the_card(ident: str = CARD) -> datetime:
    """This job's own write to the card, just now: the floor."""
    linear_ops._note_own_write(ident, {"commentCreate": {"success": True}}, "commentCreate")
    return linear_ops._own_write_floor(ident)


def _iso(at: datetime) -> str:
    return at.astimezone(UTC).isoformat().replace("+00:00", "Z")


def store_trailing(door: FakeDoor, floor: datetime, waits: list, *, lag: float = LAG,
                   moves: bool = True) -> None:
    """`/cards` answers FRESH as of `lag` seconds before `floor`, and — when
    the store `moves` — that much later for every second the client waited."""
    def answer(endpoint, query, _headers):
        route = door.routes.pop("/cards")
        try:
            status, body = door.answer(endpoint, query)
        finally:
            door.routes["/cards"] = route
        if status == 200 and body.get("verdict") == "FRESH":
            gone = sum(waits) if moves else 0
            body["freshness"]["as_of"] = _iso(floor - timedelta(seconds=lag - gone))
        return status, body
    door.routes["/cards"] = answer


def ages(door: FakeDoor, *seconds: float) -> None:
    """`/cards` answers FRESH, each answer `seconds` old in turn — the stale
    pattern: past 60 s, and no younger when asked again."""
    queue = list(seconds)

    def answer(endpoint, query, _headers):
        route = door.routes.pop("/cards")
        try:
            status, body = door.answer(endpoint, query)
        finally:
            door.routes["/cards"] = route
        if status == 200 and body.get("verdict") == "FRESH" and queue:
            body["freshness"]["age_seconds"] = queue.pop(0)
        return status, body
    door.routes["/cards"] = answer


def lines(err: str, tag: str) -> list[str]:
    return [ln for ln in err.splitlines() if ln.startswith(tag)]


def served_without_fallback(capsys) -> str:
    err = capsys.readouterr().err
    assert lines(err, bureau_read.FALLBACK_TAG) == [], err
    assert bureau_read.fallbacks() == []
    return err


def no_thread_read_of_linear(linear: LinearStub) -> None:
    assert linear.thread_reads() == []
    assert not [q for q in linear.queries() if "number: {in: $numbers}" in q], (
        "the card was read off the door's Linear copy")


# ── stale: the plan job asks an age the store serves ────────────────────────


STALE_READERS = [
    pytest.param("plan.yml", "plan", None, "Agent Plan", id="plan-job"),
    pytest.param("plan.yml", "publish", "Plan artifact — announce", "Agent Plan",
                 id="plan-announce"),
    pytest.param("agent-task.yml", "execute", None, "Agent Task", id="agent-task-execute"),
]


@pytest.mark.parametrize("workflow,job,step,name", STALE_READERS)
def test_a_card_a_little_past_sixty_seconds_is_served_at_the_jobs_max_age(
        door, linear, waits, monkeypatch, capsys, workflow, job, step, name):
    """The stale pattern of that hour: FRESH, 61 s old, and 62 s old when
    asked again two seconds later. At 60 it fell back; at the age the
    workflow now names it is served on the first ask."""
    in_job(monkeypatch, workflow, job, step=step, workflow_name=name)
    ages(door, 61, 62)
    assert linear_ops.comment_bodies(CARD) == [c["body"] for c in THREADS[CARD]]
    err = served_without_fallback(capsys)
    assert lines(err, LINE) == []
    assert waits == []
    no_thread_read_of_linear(linear)


@pytest.mark.parametrize("workflow,job,step,name", STALE_READERS)
def test_every_stale_reader_asks_the_age_the_store_serves(workflow, job, step, name):
    assert int(card_max_age(workflow, job, step)) == 120


@pytest.mark.parametrize("workflow", sorted({p.values[0] for p in STALE_READERS}))
def test_every_changed_max_age_says_why_the_store_can_serve_it(workflow):
    """The value is the store's, so the reason sits beside it: the door's
    thirty seconds of slack and the canary's pace, as the repairs' 300
    carries its own."""
    text = (WORKFLOWS / workflow).read_text(encoding="utf-8").splitlines()
    for i, line in enumerate(text):
        if line.strip() == f"{linear_ops.CARD_MAX_AGE_ENV}: 120" or (
                line.strip() == f'{linear_ops.CARD_MAX_AGE_ENV}: "120"'):
            above = "\n".join(text[max(0, i - 25):i])
            assert "canary" in above and "30" in above and "DRE-9824" in above, (
                f"{workflow}:{i + 1}: the max-age carries no reason the store serves it")
    assert not [ln for ln in text if ln.strip() in (
        f"{linear_ops.CARD_MAX_AGE_ENV}: 60", f'{linear_ops.CARD_MAX_AGE_ENV}: "60"')], (
        f"{workflow} still asks an age the store cannot serve")


# ── older-than-needed: the floor wait reaches the job's own write ───────────


def test_the_plan_jobs_floor_read_is_served_45s_behind_its_own_write(
        door, linear, waits, monkeypatch, tmp_path, capsys):
    """The plan job's earlier steps booked 70 of the 90 seconds; this step
    reads the card it just commented on, and the store trails that comment
    by 45 s. It waits for the store, and the read is served."""
    in_job(monkeypatch, "plan.yml", "plan", workflow_name="Agent Plan")
    earlier_steps_booked(tmp_path, *BOOKED)
    floor = wrote_the_card()
    store_trailing(door, floor, waits)
    assert linear_ops.comment_bodies(CARD) == [c["body"] for c in THREADS[CARD]]
    err = served_without_fallback(capsys)
    (line,) = lines(err, LINE)
    assert line.startswith(
        "read-door: asked again read=cards reason=older-than-needed trailing 45s after ")
    assert line.endswith(" — served")
    assert sum(waits) >= LAG
    no_thread_read_of_linear(linear)


def test_a_floor_wait_inside_the_writes_lag_leaves_a_later_steps_budget_whole(
        door, linear, waits, monkeypatch, tmp_path, capsys):
    """The wait toward this job's own write is not charged to the job's
    budget: what the earlier steps booked is what a later step finds."""
    in_job(monkeypatch, "plan.yml", "plan", workflow_name="Agent Plan")
    earlier_steps_booked(tmp_path, *BOOKED)
    floor = wrote_the_card()
    store_trailing(door, floor, waits)
    assert linear_ops.card_via_door(CARD) is not None
    served_without_fallback(capsys)
    assert booked(tmp_path) == sum(BOOKED)
    assert bureau_read._wait_left() == bureau_read.ASK_AGAIN_JOB_MAX_WAIT_SECONDS - sum(BOOKED)
    # The uncharged part is on the record, as `"free"`, line by line.
    mine = record(tmp_path)[len(BOOKED):]
    assert mine and all(line["seconds"] == 0 and line["free"] > 0 for line in mine)
    assert free_spent(tmp_path) == sum(waits)


def _session(monkeypatch, tmp_path) -> datetime:
    """An Agent Task `execute` job: one job runs the whole build session,
    its floor is the job's start, and its earlier reads — the snapshot's
    own floor wait, the agent's earlier commands — booked 70 s."""
    start = datetime.now(UTC) - timedelta(minutes=20)
    in_job(monkeypatch, "agent-task.yml", "execute", workflow_name="Agent Task",
           seen_after=_iso(start.replace(microsecond=0)))
    earlier_steps_booked(tmp_path, *BOOKED)
    return wrote_the_card()


def test_a_build_sessions_dump_comments_is_served_45s_behind_its_heartbeat(
        door, linear, waits, monkeypatch, tmp_path, capsys):
    """`linear_ops.py dump-comments`, a command the agent runs, right after
    the ⏳ heartbeat it posted: `_fetch_thread` → `card_via_door`."""
    floor = _session(monkeypatch, tmp_path)
    store_trailing(door, floor, waits)
    linear_ops.cmd_dump_comments(CARD)
    out = capsys.readouterr()
    assert all(c["body"] in out.out for c in THREADS[CARD])
    assert lines(out.err, bureau_read.FALLBACK_TAG) == [], out.err
    assert bureau_read.fallbacks() == []
    no_thread_read_of_linear(linear)


def test_a_build_sessions_plan_bound_read_is_served_45s_behind_its_heartbeat(
        door, linear, waits, monkeypatch, tmp_path, capsys):
    """`plan_bound._read_records`, which the session runs to check its
    work: `linear_ops.comment_records` → `_fetch_thread` → `card_via_door`."""
    floor = _session(monkeypatch, tmp_path)
    store_trailing(door, floor, waits)
    records = plan_bound._read_records(CARD)
    assert [r["body"] for r in records] == [c["body"] for c in THREADS[CARD]]
    served_without_fallback(capsys)
    no_thread_read_of_linear(linear)


# ── the five readers outside the plan job and the build session ────────────


def _repair_job(monkeypatch, tmp_path, workflow: str, job: str, name: str) -> datetime:
    """A job of its own: the workflow's own max-age and start floor, and its
    first floor wait — the claim or the selection it read back — already
    booked, as each of these jobs books one that hour."""
    start = datetime.now(UTC) - timedelta(minutes=5)
    in_job(monkeypatch, workflow, job, workflow_name=name,
           seen_after=_iso(start.replace(microsecond=0)))
    earlier_steps_booked(tmp_path, *BOOKED)
    return wrote_the_card()


def test_alarm_repairs_read_card_is_served_45s_behind_its_own_write(
        door, linear, waits, monkeypatch, tmp_path, capsys):
    floor = _repair_job(monkeypatch, tmp_path, "alarm-repair.yml", "repair", "Alarm Repair")
    store_trailing(door, floor, waits)
    node = alarm_repair.read_card(CARD)
    assert node["identifier"] == CARD
    served_without_fallback(capsys)
    no_thread_read_of_linear(linear)


def test_the_medics_card_facts_is_served_45s_behind_its_own_write(
        door, linear, waits, monkeypatch, tmp_path, capsys):
    floor = _repair_job(monkeypatch, tmp_path, "medic.yml", "classify", "Pipeline Medic")
    store_trailing(door, floor, waits)
    facts = medic_retry.card_facts(CARD)
    assert facts["comments"]
    served_without_fallback(capsys)
    no_thread_read_of_linear(linear)


def test_triage_repairs_lineage_is_served_45s_behind_its_own_write(
        door, linear, waits, monkeypatch, tmp_path, capsys):
    floor = _repair_job(monkeypatch, tmp_path, "triage-repair.yml", "repair", "Triage Repair")
    store_trailing(door, floor, waits)
    lineage = triage_repair._lineage(CARD)
    assert "labels" in lineage
    served_without_fallback(capsys)
    no_thread_read_of_linear(linear)


def test_the_spoken_thread_read_is_served_45s_behind_its_own_write(
        door, linear, waits, monkeypatch, tmp_path, capsys):
    floor = _repair_job(monkeypatch, tmp_path, "triage-repair.yml", "repair", "Triage Repair")
    store_trailing(door, floor, waits)
    voices = spoken_thread.read(CARD)
    assert len(voices) == len(THREADS[CARD])
    served_without_fallback(capsys)
    no_thread_read_of_linear(linear)


def test_triage_unrepaireds_reads_are_served_45s_behind_its_own_write(
        door, linear, waits, monkeypatch, tmp_path, capsys):
    """`listed_on`: the card's whole thread through `comment_records`, then
    its description through `cmd_description` — both `card_via_door`."""
    floor = _repair_job(monkeypatch, tmp_path, "triage-repair.yml", "unrepaired",
                        "Triage Repair")
    store_trailing(door, floor, waits)
    assert triage_unrepaired.listed_on(CARD) == frozenset()
    assert len(door.asked("/cards")) >= 2
    served_without_fallback(capsys)
    no_thread_read_of_linear(linear)


def test_the_unrepaired_jobs_two_reads_6s_after_its_start_are_served(
        door, linear, waits, monkeypatch, tmp_path, capsys):
    """2026-11-30's shape, all eight fallbacks of Triage Repair's `unrepaired`
    job (runs 46514186187, 46515882296, 46518641363, 46520969006): the floor
    is the job's start, the first card is read 6 s after it with the store
    up to 79 s behind it, and a second card 11 s later. Each fell back after
    one 10-second wait — the code before DRE-9448's loop. Now the first read
    spends the start's lag and then the budget, and the second is served at
    once."""
    start = (datetime.now(UTC) - timedelta(seconds=6)).replace(microsecond=0)
    in_job(monkeypatch, "triage-repair.yml", "unrepaired", workflow_name="Triage Repair",
           seen_after=_iso(start))
    store_trailing(door, start, waits, lag=79)
    assert triage_unrepaired.listed_on(CARD) == frozenset()
    assert triage_unrepaired.listed_on("DRE-2") == frozenset()
    served_without_fallback(capsys)
    no_thread_read_of_linear(linear)
    assert booked(tmp_path) < bureau_read.ASK_AGAIN_JOB_MAX_WAIT_SECONDS


# ── the floor is never lowered ──────────────────────────────────────────────


def test_a_store_that_never_reaches_the_jobs_own_write_still_falls_back_once(
        door, linear, waits, monkeypatch, tmp_path, capsys):
    """However the waits are paid for, an answer older than this job's own
    write is never served: the read falls back with one `older-than-needed`
    line, as today, and the waits stop at the write's lag plus what was left
    of the job's budget."""
    in_job(monkeypatch, "plan.yml", "plan", workflow_name="Agent Plan")
    earlier_steps_booked(tmp_path, *BOOKED)
    floor = wrote_the_card()
    store_trailing(door, floor, waits, moves=False)
    assert linear_ops.card_via_door(CARD) is None
    err = capsys.readouterr().err
    (fallback,) = lines(err, bureau_read.FALLBACK_TAG)
    assert fallback.endswith(" read=cards reason=older-than-needed")
    (line,) = lines(err, LINE)
    assert line.endswith(" — fell back")
    left = bureau_read.ASK_AGAIN_JOB_MAX_WAIT_SECONDS - sum(BOOKED)
    assert sum(waits) <= bureau_read.FLOOR_LAG_SECONDS + left
    assert sum(waits) >= left
    assert booked(tmp_path) == bureau_read.ASK_AGAIN_JOB_MAX_WAIT_SECONDS


def test_a_floor_long_past_has_no_lag_left_and_spends_the_budget_as_before(
        door, linear, waits, monkeypatch, tmp_path, capsys):
    """The lag is the write's, not the read's: a floor more than
    `FLOOR_LAG_SECONDS` old buys no wait outside the job's budget."""
    past = datetime.now(UTC) - timedelta(minutes=10)
    in_job(monkeypatch, "plan.yml", "plan", workflow_name="Agent Plan",
           seen_after=_iso(past.replace(microsecond=0)))
    earlier_steps_booked(tmp_path, *BOOKED)
    store_trailing(door, past.replace(microsecond=0), waits, moves=False)
    assert linear_ops.card_via_door(CARD) is None
    assert sum(waits) == bureau_read.ASK_AGAIN_JOB_MAX_WAIT_SECONDS - sum(BOOKED)
    (fallback,) = lines(capsys.readouterr().err, bureau_read.FALLBACK_TAG)
    assert fallback.endswith(" read=cards reason=older-than-needed")


# ── the lag is the job's, once: a per-job ceiling ──────────────────────────


def test_a_jobs_floor_waits_stay_inside_the_job_ceiling_across_processes(
        door, linear, waits, monkeypatch, tmp_path, capsys):
    """One job, three processes — steps — each writing the card and reading
    it back three times, against a store that never reaches the write. Each
    read's floor is new, but the lag is the job's: what the job really waits
    is at most `FLOOR_LAG_SECONDS` plus what was left of its budget, so the
    sum stays inside the ceiling `test_the_job_budget_fits_every_job_timeout`
    holds to half the shortest timeout."""
    in_job(monkeypatch, "plan.yml", "plan", workflow_name="Agent Plan")
    earlier_steps_booked(tmp_path, *BOOKED)
    for _process in range(3):
        bureau_read.reset_for_tests()
        linear_ops._budget["own_writes"] = []
        for _read in range(3):
            floor = wrote_the_card()
            store_trailing(door, floor, waits, moves=False)
            assert linear_ops.card_via_door(CARD) is None
    left = bureau_read.ASK_AGAIN_JOB_MAX_WAIT_SECONDS - sum(BOOKED)
    assert sum(waits) <= bureau_read.FLOOR_LAG_SECONDS + left
    assert free_spent(tmp_path) <= bureau_read.FLOOR_LAG_SECONDS
    assert booked(tmp_path) <= bureau_read.ASK_AGAIN_JOB_MAX_WAIT_SECONDS
    assert free_spent(tmp_path) + booked(tmp_path) <= (
        bureau_read.FLOOR_LAG_SECONDS + bureau_read.ASK_AGAIN_JOB_MAX_WAIT_SECONDS)


def test_a_job_whose_lag_is_spent_waits_from_its_budget_alone(
        door, linear, waits, monkeypatch, tmp_path, capsys):
    """An earlier step already spent the job's lag: a fresh write and read
    of the card waits only what is left of the budget, as before DRE-9824."""
    in_job(monkeypatch, "plan.yml", "plan", workflow_name="Agent Plan")
    earlier_steps_booked(tmp_path, *BOOKED)
    with open(tmp_path / bureau_read.ASK_AGAIN_WAITS_FILE, "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"seconds": 0, "free": bureau_read.FLOOR_LAG_SECONDS,
                             "read": "cards", "reason": "older-than-needed",
                             "at": "2026-12-07T21:20:00Z"}) + "\n")
    floor = wrote_the_card()
    store_trailing(door, floor, waits, moves=False)
    assert linear_ops.card_via_door(CARD) is None
    assert sum(waits) == bureau_read.ASK_AGAIN_JOB_MAX_WAIT_SECONDS - sum(BOOKED)
    assert free_spent(tmp_path) == bureau_read.FLOOR_LAG_SECONDS
    assert booked(tmp_path) == bureau_read.ASK_AGAIN_JOB_MAX_WAIT_SECONDS


def test_a_job_with_its_lag_and_budget_spent_makes_no_floor_wait(
        door, linear, waits, monkeypatch, tmp_path, capsys):
    """Both spent: a read of a card the job just wrote falls back at once,
    with no wait and no `asked again` line."""
    in_job(monkeypatch, "plan.yml", "plan", workflow_name="Agent Plan")
    with open(tmp_path / bureau_read.ASK_AGAIN_WAITS_FILE, "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"seconds": bureau_read.ASK_AGAIN_JOB_MAX_WAIT_SECONDS,
                             "free": bureau_read.FLOOR_LAG_SECONDS, "read": "cards",
                             "reason": "older-than-needed",
                             "at": "2026-12-07T21:20:00Z"}) + "\n")
    floor = wrote_the_card()
    assert not bureau_read.may_ask_again(waits=True, free=bureau_read.floor_lag_left(floor))
    store_trailing(door, floor, waits, moves=False)
    assert linear_ops.card_via_door(CARD) is None
    assert waits == []
    err = capsys.readouterr().err
    assert lines(err, LINE) == []
    (fallback,) = lines(err, bureau_read.FALLBACK_TAG)
    assert fallback.endswith(" read=cards reason=older-than-needed")


@pytest.mark.parametrize("free", ['"10"', "-1", "true", "NaN"])
def test_a_record_line_whose_free_cannot_be_read_breaks_the_record(
        monkeypatch, tmp_path, capsys, free):
    """`free` is read back like `seconds`: a line whose `free` is not a
    non-negative number makes the record unreadable, and the process makes
    no second ask that waits — not even inside a floor's lag."""
    monkeypatch.setenv(bureau_read.MODE_ENV, "on")
    (tmp_path / bureau_read.ASK_AGAIN_WAITS_FILE).write_text(
        '{"seconds": 1, "free": %s, "read": "cards"}\n' % free, encoding="utf-8")
    assert not bureau_read.may_ask_again(waits=True, free=bureau_read.FLOOR_LAG_SECONDS)
    assert bureau_read._wait_left() == 0
    assert "could not read" in capsys.readouterr().err


def test_the_lag_is_one_constant_in_bureau_read():
    assert bureau_read.FLOOR_LAG_SECONDS == 60
    assert "FLOOR_LAG_SECONDS" not in vars(linear_ops)
    now = datetime.now(UTC)
    assert bureau_read.floor_lag_left(now - timedelta(seconds=15), now=now) == 45
    assert bureau_read.floor_lag_left(now - timedelta(minutes=5), now=now) == 0
    assert bureau_read.floor_lag_left(now + timedelta(minutes=5), now=now) == 60
    assert math.isclose(bureau_read.floor_lag_left(now, now=now), 60)
