"""RED-first: the seven-day reading of DRE-9946's two tests of success, one
Pacific day at a time, posted on DRE-9946 with its verdict (DRE-10442).

`scripts/success_reading.py` reads `delegated-acts.yml`'s runs one Pacific day
at a time (`live_day`), finds day 1 by a bounded walk back from yesterday,
builds one day comment per ended day of the window from DRE-10439's
`ceo_identity_acts.day`, DRE-10441's `person_waits.read`, its own
`read_completed` and `live_day`, and posts the verdict once day 7 is posted.

Every test drives the module through stubbed seams: `success_reading._gh` for
every `gh` call (so each call is counted), `linear_ops.comment_records` and
`linear_ops.cmd_comment` for DRE-9946's and DRE-9960's threads,
`ceo_identity_acts.day`, `person_waits.read`, `success_reading.read_completed`
and `delegated_acts.mandates_for`. No test reaches GitHub or Linear.

Run: python3 -m pytest tests/test_success_reading.py -q
"""
from __future__ import annotations

import ast
import json
import re
import subprocess
import sys
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import ceo_identity_acts  # noqa: E402
import delegated_acts  # noqa: E402
import epic_initiative  # noqa: E402
import linear_ops  # noqa: E402
import linear_teams  # noqa: E402
import mandate  # noqa: E402
import person_waits  # noqa: E402
import pipeline_act  # noqa: E402
import success_reading as sr  # noqa: E402

PT = ZoneInfo("America/Los_Angeles")
UTC = timezone.utc
SOURCE = ROOT / "scripts" / "success_reading.py"
ACTS_FILE = ROOT / "config" / "pipeline-acts.json"
CONFIG_FILE = ROOT / "config" / "success-reading.json"

CARD = "DRE-9946"
THRESHOLD_CARD = "DRE-9960"
THRESHOLD_LINE = "Hand-work threshold: at most 5 cards"
BOUND_LINE = ("day 1 found at the search bound — the 7 days before this pass all read live "
              "and none was posted")
DONE_VERDICT = "success-reading: done — the verdict is posted on DRE-9946; the daily run stops"
DONE_GIVE_UP = ("success-reading: done — no live day 1 in the 30 days since the first run; "
                "the daily run stops")

#: Planted in fixtures: never in a comment or a log line the reading prints.
PLANTED = ("jane.doe@example.com", "Jane Doe", "8f2c1d7e-0000-4000-8000-planted0001")

#: The first `success-reading.yml` run, on a winter and a summer day.
WINTER = date(2026, 12, 1)
SUMMER = date(2026, 7, 1)
SEASONS = pytest.mark.parametrize("first", [WINTER, SUMMER], ids=["PST", "PDT"])


# --------------------------------------------------------------------------- #
# times                                                                        #
# --------------------------------------------------------------------------- #


def midnight(d: date) -> datetime:
    return datetime.combine(d, time(0), tzinfo=PT)


def stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def instant(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


# --------------------------------------------------------------------------- #
# run logs, shaped as `gh run view <id> --log` prints them                     #
# --------------------------------------------------------------------------- #

SELF_LIVE = ("Self-answer", "self-answer: live — 0 questions read, 0 answered, 0 left for the CEO")
INTAKE_LIVE = ("Mandate Intake exit",
               "mandate-intake: live — proposal p-1: 0 rows under a mandate, 0 moved")
CANCEL_LIVE = ("Mandate cancel",
               "mandate-cancel: live — proposal p-1: 0 Cancel rows under a mandate, 0 canceled")
LIVE = (SELF_LIVE, INTAKE_LIVE, CANCEL_LIVE)
NOISE = (("Set up job", f"Triggered by {PLANTED[1]} <{PLANTED[0]}>"),
         ("Self-answer", f"self-answer: DRE-1 skipped — asked by {PLANTED[2]}"))
HOLD_NOTICE = ("Mandate Intake exit",
               "intake-hold: Intake held by the operator since 2026-12-01; 3 cards waiting, "
               "3 rows under a mandate — nothing moves out of Intake until INTAKE_HOLD is "
               "cleared")


def shadow(line):
    step, text = line
    return step, text.replace(": live — ", ": shadow — ", 1)


def log_text(lines, moment: datetime) -> str:
    at = moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.1234567Z")
    return "".join(f"read\t{step}\t{at} {text}\n" for step, text in (*NOISE, *lines))


class Run:
    def __init__(self, ident, moment, lines, *, event="schedule", status="completed",
                 conclusion="success"):
        self.ident, self.moment, self.lines = ident, moment, tuple(lines)
        self.event, self.status, self.conclusion = event, status, conclusion

    def listed(self) -> dict:
        return {"databaseId": self.ident, "event": self.event, "status": self.status,
                "conclusion": self.conclusion, "createdAt": stamp(self.moment)}

    def log(self) -> str:
        return log_text(self.lines, self.moment)


def scheduled(d: date, n: int = 24, lines=LIVE, *, base: int | None = None) -> list[Run]:
    """`n` scheduled runs at :39 past each hour, newest first as gh lists."""
    base = d.toordinal() * 1000 if base is None else base
    runs = [Run(base + i, midnight(d) + timedelta(hours=i, minutes=39), lines)
            for i in range(n)]
    return list(reversed(runs))


def kind_day(d: date, kind: str) -> list[Run]:
    if kind == "live":
        return scheduled(d)
    if kind == "shadow":
        return scheduled(d, lines=(SELF_LIVE, INTAKE_LIVE, shadow(CANCEL_LIVE)))
    raise AssertionError(kind)


# --------------------------------------------------------------------------- #
# the gh fake: every call recorded                                             #
# --------------------------------------------------------------------------- #


class Actions:
    def __init__(self, first: date, *, kind="live"):
        self.first_run = midnight(first) + timedelta(hours=10)
        self.kind = kind
        self.kinds: dict[date, str] = {}
        self.days: dict[date, list[Run]] = {}
        self.logs: dict[int, str] = {}
        self.calls: list[list[str]] = []
        self.fail_before: date | None = None
        self.fail_logs: set[int] = set()

    def runs_for(self, d: date) -> list[Run]:
        if d not in self.days:
            self.days[d] = kind_day(d, self.kinds.get(d, self.kind))
        return self.days[d]

    def __call__(self, argv):
        argv = list(argv)
        self.calls.append(argv)
        if argv[:3] == ["gh", "run", "list"]:
            workflow = argv[argv.index("--workflow") + 1]
            created = argv[argv.index("--created") + 1]
            if workflow == "success-reading.yml":
                assert created.startswith("<"), created
                before = instant(created[1:])
                if self.fail_before and before == midnight(self.fail_before):
                    raise sr.GhError("HTTP 502: Bad Gateway")
                found = self.first_run < before
                return json.dumps([{"databaseId": 1, "createdAt": stamp(self.first_run)}]
                                  if found else [])
            assert workflow == "delegated-acts.yml", workflow
            start, _ = created.split("..")
            d = instant(start).astimezone(PT).date()
            runs = self.runs_for(d)
            for run in runs:
                self.logs[run.ident] = run.log()
            return json.dumps([r.listed() for r in runs])
        if argv[:3] == ["gh", "run", "view"]:
            ident = int(argv[3])
            if ident in self.fail_logs:
                raise sr.GhError("log not found")
            return self.logs[ident]
        raise AssertionError(argv)

    def listings(self, workflow=None) -> list[list[str]]:
        return [c for c in self.calls if c[:3] == ["gh", "run", "list"]
                and (workflow is None or c[c.index("--workflow") + 1] == workflow)]

    def listed_days(self) -> list[date]:
        return [instant(c[c.index("--created") + 1].split("..")[0]).astimezone(PT).date()
                for c in self.listings("delegated-acts.yml")]

    def log_reads(self) -> list[list[str]]:
        return [c for c in self.calls if c[:3] == ["gh", "run", "view"]]


# --------------------------------------------------------------------------- #
# the board fakes and the two threads                                          #
# --------------------------------------------------------------------------- #

LIVE_MANDATE = mandate.Mandate(
    initiative="Pipeline upkeep", epics=3, cards_per_epic=6, repos=("bureau-pipeline",),
    ends=mandate.STANDING, kept_acts=(), standing=True, comment_id="m-1",
    signed_at="2026-11-01T10:00:00Z")


def done_card(ident: str, *, labels=("repo:bureau-pipeline",)) -> dict:
    return {"identifier": ident, "title": f"Work for {PLANTED[1]}",
            "completedAt": "2026-12-01T20:00:00Z",
            "labels": {"nodes": [{"name": n} for n in labels]}}


def zero_acts(d: date) -> dict:
    return {"day": d.isoformat(), "total": 0,
            "by_kind": {k: 0 for k in ceo_identity_acts.KINDS}, "acts": [],
            "not_read": ceo_identity_acts.not_read()}


def acts_of(d: date, *acts) -> dict:
    out = zero_acts(d)
    for act in acts:
        out["by_kind"][act["kind"]] += 1
    out["acts"] = list(acts)
    out["total"] = len(acts)
    return out


def waits_of(d: date, *, count=2, waiting=None) -> dict:
    waiting = [{"card": "DRE-301", "title": f"Plan from {PLANTED[0]}", "lane": "Green Light",
                "on_list": True, "why": "Green Light", "when": "at the reading"},
               {"card": "DRE-302", "title": "Kept", "lane": "Hand-work",
                "on_list": True, "why": "kept act aws", "when": "at the reading"}] \
        if waiting is None else waiting
    return {"taken_at": stamp(midnight(d + timedelta(days=1))), "day": d.isoformat(),
            "hand_work": {"count": count, "cards": [f"DRE-40{i}" for i in range(count)]},
            "waiting": waiting, "off_list": [w["card"] for w in waiting if not w["on_list"]],
            "limits": person_waits.LIMITS}


class Board:
    def __init__(self, first: date):
        self.acts: dict = {}
        self.waits: dict = {}
        self.done: dict = {}
        self.calls = {"acts": 0, "waits": 0, "done": 0, "mandates": 0}
        self.thread: list[dict] = []
        self.threshold = [{
            "body": f"📋 Plan for DRE-9960\n\n- {THRESHOLD_LINE} (today: 3)\n- by {PLANTED[1]}",
            "authored_by_pipeline": True,
            "created_at": stamp(midnight(first) - timedelta(days=3))}]
        self.posted: list[tuple[str, str]] = []
        self.thread_reads = 0

    def day(self, on):
        self.calls["acts"] += 1
        found = self.acts.get(on)
        if isinstance(found, Exception):
            raise found
        return found or zero_acts(on)

    def read(self, day, now):
        self.calls["waits"] += 1
        found = self.waits.get(day)
        if isinstance(found, Exception):
            raise found
        return found or waits_of(day)

    def read_completed(self, day):
        self.calls["done"] += 1
        found = self.done.get(day)
        if isinstance(found, Exception):
            raise found
        return [done_card("DRE-100")] if found is None else found

    def mandates_for(self, cards, *, on):
        self.calls["mandates"] += 1
        return {c["identifier"]: delegated_acts.with_repo(c, LIVE_MANDATE) for c in cards}

    def comment_records(self, identifier, *, whole_thread=False):
        assert whole_thread
        if identifier == CARD:
            self.thread_reads += 1
            return [dict(c) for c in self.thread]
        if identifier == THRESHOLD_CARD:
            return [dict(c) for c in self.threshold]
        raise AssertionError(identifier)

    def cmd_comment(self, identifier, body, *flags):
        self.posted.append((identifier, body))
        self.thread.append({"body": body, "authored_by_pipeline": True,
                            "created_at": "2026-12-31T00:00:00Z"})
        return None

    def bodies(self) -> list[str]:
        return [b for _, b in self.posted]

    def board_reads(self) -> int:
        return sum(self.calls.values())


@pytest.fixture(autouse=True)
def _no_output(monkeypatch):
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)


@pytest.fixture
def world(monkeypatch):
    def make(first: date, *, kind="live"):
        actions, board = Actions(first, kind=kind), Board(first)
        monkeypatch.setattr(sr, "_gh", actions)
        monkeypatch.setattr(ceo_identity_acts, "day", board.day)
        monkeypatch.setattr(person_waits, "read", board.read)
        monkeypatch.setattr(sr, "read_completed", board.read_completed)
        monkeypatch.setattr(delegated_acts, "mandates_for", board.mandates_for)
        monkeypatch.setattr(linear_ops, "comment_records", board.comment_records)
        monkeypatch.setattr(linear_ops, "cmd_comment", board.cmd_comment)
        return actions, board
    return make


def pass_on(today: date, *, post=True, hour=0, minute=30) -> int:
    """One pass at `hour:minute` PT on `today`, so yesterday is `today - 1`."""
    return sr.run(now=midnight(today) + timedelta(hours=hour, minutes=minute), post=post)


def day_comments(board: Board) -> list[str]:
    return [b for b in board.bodies() if b.startswith("📏 success-reading: day ")]


def verdicts(board: Board) -> list[str]:
    return [b for b in board.bodies() if b.startswith("📏 success-reading-verdict: ")]


def daily_passes(first: date, through: int) -> None:
    """One pass each morning from `first + 2` up to the morning after `first + through`."""
    for offset in range(2, through + 2):
        pass_on(first + timedelta(days=offset))


# --------------------------------------------------------------------------- #
# the config and the listing                                                   #
# --------------------------------------------------------------------------- #


def test_the_numbers_are_fixed_in_config_before_any_day_is_read():
    cfg = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    assert cfg["acts_max"] == 0
    assert cfg["mandated_done_min"] == 1
    assert cfg["hand_work_max"] == 5
    assert cfg["threshold_line"] == THRESHOLD_LINE
    assert cfg["threshold_card"] == THRESHOLD_CARD
    assert cfg["board_late_hours"] == 6
    assert cfg["day1_search_days"] == 7
    assert cfg["give_up_days"] == 30
    assert sr.config() == cfg


def test_the_listing_is_one_pacific_day_with_the_limit_spelled_once():
    assert sr.LIST_LIMIT == 200
    assert sr.list_argv(date(2026, 12, 14)) == [
        "gh", "run", "list", "--workflow", "delegated-acts.yml", "--branch", "main",
        "--created", "2026-12-14T08:00:00Z..2026-12-15T07:59:59Z", "--limit", "200",
        "--json", "databaseId,event,status,conclusion,createdAt"]
    summer = sr.list_argv(date(2026, 7, 14))
    assert summer[summer.index("--created") + 1] == "2026-07-14T07:00:00Z..2026-07-15T06:59:59Z"
    # The 25-hour day the clocks fall back, and the 23-hour day they spring forward.
    fall = sr.list_argv(date(2026, 11, 1))
    assert fall[fall.index("--created") + 1] == "2026-11-01T07:00:00Z..2026-11-02T07:59:59Z"
    spring = sr.list_argv(date(2026, 3, 8))
    assert spring[spring.index("--created") + 1] == "2026-03-08T08:00:00Z..2026-03-09T06:59:59Z"


def test_whether_the_daily_run_had_started_is_one_run_listed_before_the_day():
    assert sr.started_argv(date(2026, 12, 14)) == [
        "gh", "run", "list", "--workflow", "success-reading.yml", "--branch", "main",
        "--created", "<2026-12-14T08:00:00Z", "--limit", "1", "--json", "databaseId,createdAt"]


def test_gh_is_called_with_the_runs_own_token_and_a_failure_is_an_error(monkeypatch):
    seen = {}

    def fake(argv, **kw):
        seen["argv"], seen["kw"] = argv, kw
        return subprocess.CompletedProcess(argv, 1, "", "HTTP 403: rate limit exceeded\n")

    monkeypatch.setattr(sr.subprocess, "run", fake)
    with pytest.raises(sr.GhError, match="rate limit exceeded"):
        sr._gh(["gh", "run", "list"])
    assert seen["argv"] == ["gh", "run", "list"]


# --------------------------------------------------------------------------- #
# reading a summary line off a run log                                         #
# --------------------------------------------------------------------------- #


def test_a_log_line_is_read_after_its_job_step_and_timestamp_prefix():
    raw = "read\tMandate cancel\t2026-12-14T08:39:12.1234567Z mandate-cancel: shadow — x — y"
    assert sr.strip_prefix(raw) == "mandate-cancel: shadow — x — y"
    assert sr.summary(sr.strip_prefix(raw)) == ("mandate-cancel:", "shadow")
    assert sr.summary(raw) is None  # no raw line opens with a tag
    assert sr.summary("self-answer: DRE-1 skipped — no mandate") is None
    assert sr.summary("self-answer: live — 1 questions read") == ("self-answer:", "live")
    assert sr.summary("mandate-intake: live — no proposal card: x") == ("mandate-intake:", "live")


# --------------------------------------------------------------------------- #
# live_day                                                                     #
# --------------------------------------------------------------------------- #

DAY = date(2026, 12, 14)


def one_day(monkeypatch, runs, *, fail_logs=()):
    actions = Actions(WINTER)
    actions.days[DAY] = runs
    actions.fail_logs = set(fail_logs)
    monkeypatch.setattr(sr, "_gh", actions)
    return actions


def dispatch(ident, lines, *, at_hour=12, conclusion="success"):
    return Run(ident, midnight(DAY) + timedelta(hours=at_hour, minutes=5), lines,
               event="workflow_dispatch", conclusion=conclusion)


def test_a_day_of_25_runs_reads_all_25_logs_and_is_live(monkeypatch):
    runs = [dispatch(9, LIVE)] + scheduled(DAY)
    actions = one_day(monkeypatch, runs)
    found = sr.live_day(DAY)
    assert found.state == "live" and str(found) == "live"
    assert (found.listed, found.logs_read) == (25, 25)
    assert len(actions.log_reads()) == 25


def test_a_shadow_line_in_the_25th_run_makes_the_day_not_live(monkeypatch):
    runs = scheduled(DAY) + [dispatch(9, (SELF_LIVE, shadow(INTAKE_LIVE)))]
    actions = one_day(monkeypatch, runs)
    found = sr.live_day(DAY)
    assert found.state == "not live"
    assert len(actions.log_reads()) == 25
    text = str(found)
    assert text.startswith("not live — ")
    assert "run 9" in text and "workflow_dispatch" in text
    assert "2026-12-14 12:05 PT" in text
    assert "mandate-intake: shadow — " in text


def test_a_shadow_line_in_the_first_run_reads_that_one_log(monkeypatch):
    runs = scheduled(DAY)
    runs[0] = Run(runs[0].ident, runs[0].moment, (shadow(SELF_LIVE), INTAKE_LIVE, CANCEL_LIVE))
    actions = one_day(monkeypatch, runs)
    found = sr.live_day(DAY)
    assert found.state == "not live"
    assert [c[3] for c in actions.log_reads()] == [str(runs[0].ident)]
    assert found.logs_read == 1
    assert f"run {runs[0].ident}" in str(found) and "schedule" in str(found)


def test_a_listing_at_the_limit_is_not_read_and_reads_no_log(monkeypatch):
    actions = one_day(monkeypatch, scheduled(DAY, 200))
    found = sr.live_day(DAY)
    assert str(found) == "not read — 200 runs listed, the limit; the day may hold more"
    assert actions.log_reads() == []


def test_a_run_still_in_progress_makes_the_day_not_read(monkeypatch):
    runs = scheduled(DAY)
    runs[3].status = "in_progress"
    actions = one_day(monkeypatch, runs)
    found = sr.live_day(DAY)
    assert str(found) == f"not read — run {runs[3].ident} still in_progress"
    assert actions.log_reads() == []


def test_a_failed_listing_or_log_read_is_not_read_never_live(monkeypatch):
    def broken(argv):
        raise sr.GhError("HTTP 502: Bad Gateway")

    monkeypatch.setattr(sr, "_gh", broken)
    assert str(sr.live_day(DAY)) == "not read — HTTP 502: Bad Gateway"
    runs = scheduled(DAY)
    one_day(monkeypatch, runs, fail_logs=[runs[5].ident])
    found = sr.live_day(DAY)
    assert found.state == "not read" and "log not found" in str(found)


def test_a_restore_dispatch_that_prints_no_cancel_line_leaves_the_day_live(monkeypatch):
    runs = scheduled(DAY) + [dispatch(9, (SELF_LIVE, INTAKE_LIVE))]
    one_day(monkeypatch, runs)
    assert sr.live_day(DAY).state == "live"


def test_a_restore_dispatch_printing_a_shadow_intake_line_makes_the_day_not_live(monkeypatch):
    runs = scheduled(DAY) + [dispatch(9, (SELF_LIVE, shadow(INTAKE_LIVE)))]
    one_day(monkeypatch, runs)
    assert sr.live_day(DAY).state == "not live"


def test_a_held_intake_leaves_no_live_intake_line_and_the_day_is_not_live(monkeypatch):
    runs = scheduled(DAY, lines=(SELF_LIVE, HOLD_NOTICE, CANCEL_LIVE))
    one_day(monkeypatch, runs)
    found = sr.live_day(DAY)
    assert found.state == "not live"
    assert "mandate-intake: live — " in str(found)
    assert "lacked" in str(found)
    assert str(found).endswith("line, and printed the Intake hold's notice")


def test_a_missing_intake_line_without_the_hold_notice_names_no_hold(monkeypatch):
    runs = scheduled(DAY, lines=(SELF_LIVE, CANCEL_LIVE))
    one_day(monkeypatch, runs)
    found = sr.live_day(DAY)
    assert found.state == "not live" and "lacked a `mandate-intake: live — ` line" in str(found)
    assert "hold" not in str(found)


@pytest.mark.parametrize("text", [
    "mandate-intake: live — no Intake proposal on DRE-1 yet; nothing read, nothing moved",
    "mandate-intake: live — no proposal card: GROOM_PROPOSAL_CARD names none; nothing read, "
    "nothing moved",
])
def test_the_no_proposal_exception_reads_live(monkeypatch, text):
    runs = scheduled(DAY, lines=(SELF_LIVE, ("Mandate Intake exit", text), CANCEL_LIVE))
    one_day(monkeypatch, runs)
    assert sr.live_day(DAY).state == "live"


def test_the_no_proposal_line_in_shadow_is_not_live(monkeypatch):
    text = "mandate-intake: shadow — no Intake proposal on DRE-1 yet; nothing read, nothing moved"
    runs = scheduled(DAY, lines=(SELF_LIVE, ("Mandate Intake exit", text), CANCEL_LIVE))
    one_day(monkeypatch, runs)
    assert sr.live_day(DAY).state == "not live"


def test_a_skipped_line_is_no_summary_line(monkeypatch):
    runs = scheduled(DAY, lines=(("Self-answer", "self-answer: DRE-1 skipped — no mandate"),
                                 INTAKE_LIVE, CANCEL_LIVE))
    one_day(monkeypatch, runs)
    found = sr.live_day(DAY)
    assert found.state == "not live" and "self-answer: live — " in str(found)


def test_a_failed_run_owes_no_line_but_its_shadow_line_counts(monkeypatch):
    runs = scheduled(DAY) + [Run(9, midnight(DAY) + timedelta(hours=3), (), conclusion="failure")]
    one_day(monkeypatch, runs)
    assert sr.live_day(DAY).state == "live"
    runs = scheduled(DAY) + [Run(9, midnight(DAY) + timedelta(hours=3), (shadow(SELF_LIVE),),
                                 conclusion="cancelled")]
    one_day(monkeypatch, runs)
    assert sr.live_day(DAY).state == "not live"


def test_a_day_with_no_scheduled_success_is_not_live(monkeypatch):
    one_day(monkeypatch, [])
    assert sr.live_day(DAY).state == "not live"
    one_day(monkeypatch, [dispatch(9, LIVE)])
    assert sr.live_day(DAY).state == "not live"


# --------------------------------------------------------------------------- #
# finding day 1                                                                #
# --------------------------------------------------------------------------- #


@SEASONS
def test_day_1_is_the_oldest_live_day_ending_yesterday_never_one_before_the_first_run(
        world, first):
    actions, board = world(first)
    pass_on(first + timedelta(days=3))
    posted = day_comments(board)
    assert [b.splitlines()[0] for b in posted] == [
        f"📏 success-reading: day 1 of 7 — {first + timedelta(days=1)} PT",
        f"📏 success-reading: day 2 of 7 — {first + timedelta(days=2)} PT"]
    # The first run's own day was live too, but began before that run.
    assert first not in actions.listed_days()
    assert BOUND_LINE not in posted[0]


@SEASONS
def test_a_no_go_pass_costs_three_listings_and_one_log_however_long_it_waits(
        world, first, capsys, monkeypatch, tmp_path):
    out = tmp_path / "out"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    actions, board = world(first, kind="shadow")
    rc = None
    for since in range(1, 21):
        actions.calls.clear()
        rc = pass_on(first + timedelta(days=since + 1))
        assert len(actions.listings()) <= 3 and len(actions.log_reads()) <= 1, since
    # The twentieth day since the first run, exactly.
    assert len(actions.listings("success-reading.yml")) == 2
    assert len(actions.listings("delegated-acts.yml")) == 1
    assert actions.listed_days() == [first + timedelta(days=20)]
    assert len(actions.log_reads()) == 1
    # The give-up rule's listing, 30 days before yesterday, lists none.
    give_up = actions.listings("success-reading.yml")[-1]
    assert give_up[give_up.index("--created") + 1] == f"<{stamp(midnight(first - timedelta(days=10)))}"
    assert capsys.readouterr().out.splitlines()[-1].startswith("success-reading: waiting — ")
    assert board.posted == []
    assert not out.exists()
    assert rc == 0


def test_a_day_at_the_listing_limit_is_never_day_1(world, capsys):
    actions, board = world(WINTER)
    yesterday = WINTER + timedelta(days=5)
    actions.days[yesterday] = scheduled(yesterday, 200)
    pass_on(yesterday + timedelta(days=1))
    assert board.posted == []
    assert actions.listed_days() == [yesterday]
    assert ("success-reading: waiting — " f"{yesterday} PT reads not read — 200 runs listed, "
            "the limit; the day may hold more") in capsys.readouterr().out


def test_a_waiting_pass_prints_why_posts_nothing_and_writes_no_output(world, capsys,
                                                                      monkeypatch, tmp_path):
    out = tmp_path / "out"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    actions, board = world(WINTER, kind="shadow")
    pass_on(WINTER + timedelta(days=21))
    printed = capsys.readouterr().out
    assert "success-reading: waiting — " in printed
    assert "not live" in printed
    assert board.posted == []
    assert not out.exists() or out.read_text() == ""


@pytest.mark.parametrize("post", [True, False])
def test_the_reading_gives_up_after_30_days_with_no_live_day_1(world, capsys, monkeypatch,
                                                                tmp_path, post):
    out = tmp_path / "out"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    actions, board = world(WINTER, kind="shadow")
    rc = pass_on(WINTER + timedelta(days=32), post=post)
    assert rc == 0
    assert DONE_GIVE_UP in capsys.readouterr().out.splitlines()
    assert board.posted == []
    if post:
        assert out.read_text() == "finished=true\n"
    else:
        assert not out.exists() or out.read_text() == ""


def test_a_failed_give_up_listing_keeps_waiting(world, capsys, monkeypatch, tmp_path):
    out = tmp_path / "out"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    actions, board = world(WINTER, kind="shadow")
    actions.fail_before = WINTER + timedelta(days=1)  # 30 days before yesterday
    pass_on(WINTER + timedelta(days=32))
    printed = capsys.readouterr().out
    assert "success-reading: waiting — HTTP 502: Bad Gateway" in printed
    assert "success-reading: done" not in printed
    assert not out.exists() or out.read_text() == ""


@SEASONS
def test_three_live_days_after_a_shadow_day_post_days_1_to_3_in_one_pass(world, first):
    actions, board = world(first)
    today = first + timedelta(days=10)
    actions.kinds[today - timedelta(days=4)] = "shadow"
    pass_on(today)
    listed = actions.listed_days()
    assert len(listed) == 4 and len(set(listed)) == 4
    assert listed[-1] == today - timedelta(days=4)
    assert [b.splitlines()[0] for b in day_comments(board)] == [
        f"📏 success-reading: day {n} of 7 — {today - timedelta(days=4 - n)} PT"
        for n in (1, 2, 3)]


@SEASONS
def test_ten_live_days_stop_the_search_at_its_bound(world, first):
    actions, board = world(first)
    today = first + timedelta(days=11)
    pass_on(today)
    listed = actions.listed_days()
    assert len(listed) == 7 and len(set(listed)) == 7
    posted = day_comments(board)
    assert posted[0].splitlines()[0] == (
        f"📏 success-reading: day 1 of 7 — {today - timedelta(days=7)} PT")
    assert posted[0].splitlines()[1] == BOUND_LINE
    assert all(BOUND_LINE not in b for b in posted[1:])


def test_a_day_1_found_at_the_bound_posts_a_verdict_that_shows_neither_test(world):
    """At the bound all seven days post in one pass, six of them read late,
    so the verdict that pass writes answers neither test — said, not passed."""
    actions, board = world(WINTER)
    today = WINTER + timedelta(days=11)
    pass_on(today)
    assert len(day_comments(board)) == 7
    assert sum("not read — read late at " in b for b in day_comments(board)) == 6
    (verdict,) = verdicts(board)
    rows = lines_of(verdict)
    assert "Test one not shown." in rows and "Test two not shown." in rows
    assert "Test one passed." not in rows
    assert "Test two passed within what was read." not in rows


def test_a_pass_with_day_1_posted_lists_no_day_before_it_and_never_gives_up(world, capsys):
    actions, board = world(WINTER, kind="shadow")
    day1 = WINTER + timedelta(days=1)
    actions.kinds[day1] = "live"
    pass_on(WINTER + timedelta(days=2))
    assert len(day_comments(board)) == 1
    actions.calls.clear()
    pass_on(WINTER + timedelta(days=41))
    assert actions.listings("success-reading.yml") == []
    assert all(d > day1 for d in actions.listed_days())
    assert sorted(actions.listed_days()) == [day1 + timedelta(days=n) for n in range(1, 7)]
    assert "no live day 1" not in capsys.readouterr().out


# --------------------------------------------------------------------------- #
# the day comments, in order                                                   #
# --------------------------------------------------------------------------- #


def test_days_already_posted_are_never_read_again_and_the_rest_post_in_order(world):
    actions, board = world(WINTER)
    day1 = WINTER + timedelta(days=1)
    pass_on(day1 + timedelta(days=3))  # posts days 1 to 3
    assert len(day_comments(board)) == 3
    board.posted.clear()
    actions.calls.clear()
    pass_on(day1 + timedelta(days=5))  # after day 5
    assert [b.splitlines()[0] for b in day_comments(board)] == [
        f"📏 success-reading: day 4 of 7 — {day1 + timedelta(days=3)} PT",
        f"📏 success-reading: day 5 of 7 — {day1 + timedelta(days=4)} PT"]
    assert board.bodies() == day_comments(board)
    assert actions.listed_days() == [day1 + timedelta(days=3), day1 + timedelta(days=4)]
    board.posted.clear()
    pass_on(day1 + timedelta(days=5))
    assert board.posted == []


def test_without_post_a_pass_posts_nothing(world, capsys):
    actions, board = world(WINTER)
    rc = pass_on(WINTER + timedelta(days=3), post=False)
    assert rc == 0
    assert board.posted == []
    printed = capsys.readouterr().out
    assert "📏 success-reading: day 1 of 7" in printed
    assert all(line.startswith("success-reading:") for line in printed.splitlines())


def test_a_board_read_late_is_not_read_never_zero(world):
    actions, board = world(WINTER)
    board.waits[WINTER + timedelta(days=1)] = waits_of(WINTER, count=0, waiting=[])
    pass_on(WINTER + timedelta(days=2), hour=7)
    (body,) = day_comments(board)
    assert board.calls["waits"] == 0
    assert "not read — read late at " in body
    assert "Hand-work: 0" not in body
    assert "- Hand-work: not read — read late at " in body
    assert "- no off-list card: not read — read late at " in body


def test_an_unread_from_either_module_is_not_read_never_zero(world):
    actions, board = world(WINTER)
    d = WINTER + timedelta(days=1)
    board.acts[d] = ceo_identity_acts.Unread("Linear's comments could not be read: boom")
    board.waits[d] = person_waits.Unread("the board could not be read: bang")
    pass_on(WINTER + timedelta(days=2))
    (body,) = day_comments(board)
    assert "not read — Linear's comments could not be read: boom" in body
    assert "not read — the board could not be read: bang" in body
    assert "- acts by his identities: not read — " in body
    assert "- Hand-work: not read — " in body
    assert "Hand-work: 0" not in body and "identities: 0" not in body
    assert ceo_identity_acts.not_read() in body
    assert person_waits.LIMITS in body


def test_a_day_comment_names_its_parts(world):
    actions, board = world(WINTER)
    d = WINTER + timedelta(days=1)
    board.waits[d] = waits_of(d, count=6, waiting=[
        {"card": "DRE-501", "title": f"Ask {PLANTED[1]}", "lane": "Triage", "on_list": False,
         "why": "Triage — none", "when": "2026-12-02 09:14 PT"},
        {"card": "DRE-301", "title": "x", "lane": "Green Light", "on_list": True,
         "why": "Green Light", "when": "at the reading"},
        {"card": "DRE-302", "title": "x", "lane": "Hand-work", "on_list": True,
         "why": "kept act aws", "when": "at the reading"},
        {"card": "DRE-303", "title": "x", "lane": "Hand-work", "on_list": True,
         "why": "CEO sign-in", "when": "at the reading"}])
    board.done[d] = [done_card("DRE-100"), done_card("DRE-101", labels=())]
    pass_on(WINTER + timedelta(days=2))
    (body,) = day_comments(board)
    assert "DRE-501" in body and "Triage" in body and "2026-12-02 09:14 PT" in body
    assert "kept act 1" in body and "CEO sign-in 1" in body and "Green Light 1" in body
    assert "Hand-work: 6 cards, against at most 5" in body
    assert "- Hand-work: not met" in body
    assert "- no off-list card: not met — DRE-501" in body
    assert "DRE-100" in body and "- mandated Done: met" in body
    assert "acts live: met — 24 delegated-acts.yml runs listed, 24 logs read" in body
    for kind in ceo_identity_acts.KINDS:
        assert f"{kind} 0" in body


def test_one_console_mandate_act_is_named_by_its_initiative_and_fails_the_day(world):
    actions, board = world(WINTER)
    d = WINTER + timedelta(days=1)
    board.acts[d] = acts_of(d, {"card": None, "initiative": "Pipeline upkeep",
                                "kind": "console-mandate", "at": f"{d} 09:12 PT"})
    pass_on(WINTER + timedelta(days=2))
    (body,) = day_comments(board)
    assert "Acts by the CEO's identities: 1" in body
    assert "Pipeline upkeep" in body and "console-mandate" in body and f"{d} 09:12 PT" in body
    assert "- acts by his identities: not met" in body


def test_every_day_comment_quotes_not_read_whole_naming_bureau_tools(world):
    actions, board = world(WINTER)
    daily_passes(WINTER, 3)
    sentence = ceo_identity_acts.not_read()
    assert "bureau-tools" in sentence and "GitHub" in sentence
    assert ("acts of his Linear account outside cards: initiative, project and document edits, "
            "initiative and project updates and their comments, reactions, edits to an "
            "existing comment, and changes to cards later archived or deleted") in sentence
    assert "console presses that leave no comment and no record the read door serves" in sentence
    assert "console records replaced before the day was read" in sentence
    assert "Linear teams other than" in sentence
    for body in day_comments(board):
        assert sentence in body
        assert person_waits.LIMITS in body


# --------------------------------------------------------------------------- #
# the verdict                                                                  #
# --------------------------------------------------------------------------- #


def lines_of(body: str) -> list[str]:
    return body.splitlines()


def test_seven_clean_days_pass_both_tests_within_what_was_read(world, monkeypatch, tmp_path,
                                                               capsys):
    out = tmp_path / "out"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    actions, board = world(WINTER)
    daily_passes(WINTER, 6)
    assert verdicts(board) == [] and not out.exists()
    capsys.readouterr()
    pass_on(WINTER + timedelta(days=8))
    (verdict,) = verdicts(board)
    first, last = WINTER + timedelta(days=1), WINTER + timedelta(days=7)
    rows = lines_of(verdict)
    assert rows[0] == f"📏 success-reading-verdict: {first} to {last} PT"
    assert "Test one passed." in rows
    at = rows.index("Test two passed within what was read.")
    assert rows[at + 1] == ceo_identity_acts.not_read()
    assert "Test two passed." not in rows
    assert "The three delegated acts were live on each of the seven days." in verdict
    assert person_waits.LIMITS in verdict
    assert "Green Light cards were counted as on his list." in verdict
    assert "at most 5 cards" in verdict
    assert "board just after each day ended" in verdict
    assert DONE_VERDICT in capsys.readouterr().out.splitlines()
    assert out.read_text() == "finished=true\n"
    assert len(day_comments(board)) == 7


def test_the_verdict_quotes_the_threshold_comment_with_its_pt_time(world):
    actions, board = world(WINTER)
    board.threshold[0]["created_at"] = "2026-11-28T18:30:00Z"
    daily_passes(WINTER, 7)
    (verdict,) = verdicts(board)
    assert f"- {THRESHOLD_LINE} (today: 3)" in verdict
    assert "2026-11-28 10:30 PT" in verdict
    assert "before day 1 began" in verdict


def test_no_threshold_recorded_beforehand_leaves_test_two_not_shown(world):
    actions, board = world(WINTER)
    board.threshold[0]["created_at"] = stamp(midnight(WINTER + timedelta(days=3)))
    daily_passes(WINTER, 7)
    (verdict,) = verdicts(board)
    assert "Test two not shown — threshold not recorded beforehand." in lines_of(verdict)
    assert "Test two passed within what was read." not in verdict


def test_one_act_fails_test_two_naming_its_day(world):
    actions, board = world(WINTER)
    d3 = WINTER + timedelta(days=3)
    board.acts[d3] = acts_of(d3, {"card": "DRE-77", "initiative": None,
                                  "kind": "linear-comment", "at": f"{d3} 11:00 PT"})
    daily_passes(WINTER, 7)
    (verdict,) = verdicts(board)
    assert "Test two failed." in lines_of(verdict)
    assert f"day 3 ({d3} PT)" in verdict
    assert "Test two passed within what was read." not in verdict
    assert "Test one passed." in lines_of(verdict)


def test_one_console_mandate_act_in_the_window_fails_test_two(world):
    actions, board = world(WINTER)
    d3 = WINTER + timedelta(days=3)
    board.acts[d3] = acts_of(d3, {"card": None, "initiative": "Pipeline upkeep",
                                  "kind": "console-mandate", "at": f"{d3} 09:12 PT"})
    daily_passes(WINTER, 7)
    (verdict,) = verdicts(board)
    assert "Test two failed." in lines_of(verdict)
    assert f"day 3 ({d3} PT)" in verdict
    assert "Test two passed within what was read." not in verdict


def test_one_off_list_card_fails_test_one_naming_card_and_day(world):
    actions, board = world(WINTER)
    d3 = WINTER + timedelta(days=3)
    board.waits[d3] = waits_of(d3, waiting=[
        {"card": "DRE-501", "title": "x", "lane": "Triage", "on_list": False,
         "why": "Triage — none", "when": "at the reading"}])
    daily_passes(WINTER, 7)
    (verdict,) = verdicts(board)
    assert "Test one failed." in lines_of(verdict)
    assert "DRE-501" in verdict and f"day 3 ({d3} PT)" in verdict


def test_a_day_not_read_leaves_its_test_not_shown_naming_the_day(world):
    actions, board = world(WINTER)
    d5 = WINTER + timedelta(days=5)
    board.waits[d5] = person_waits.Unread("the board could not be read: bang")
    daily_passes(WINTER, 7)
    (verdict,) = verdicts(board)
    assert "Test one not shown." in lines_of(verdict)
    assert "Test two not shown." in lines_of(verdict)
    assert f"day 5 ({d5} PT)" in verdict


@pytest.mark.parametrize("lines", [
    (shadow(SELF_LIVE), INTAKE_LIVE, CANCEL_LIVE),
    (SELF_LIVE, HOLD_NOTICE, CANCEL_LIVE),
], ids=["shadow", "held"])
def test_a_window_day_back_in_shadow_or_held_fails_test_two(world, lines):
    actions, board = world(WINTER)
    d4 = WINTER + timedelta(days=4)
    runs = scheduled(d4)
    runs[5] = Run(runs[5].ident, runs[5].moment, lines)
    actions.days[d4] = runs
    daily_passes(WINTER, 7)
    day4 = day_comments(board)[3]
    assert day4.splitlines()[0].startswith("📏 success-reading: day 4 of 7")
    assert "acts live: not met — " in day4 and f"run {runs[5].ident}" in day4
    (verdict,) = verdicts(board)
    assert "Test two failed." in lines_of(verdict)
    assert f"day 4 ({d4} PT)" in verdict
    assert "Test two passed within what was read." not in verdict


def test_a_window_day_at_the_listing_limit_leaves_test_two_not_shown(world):
    actions, board = world(WINTER)
    d6 = WINTER + timedelta(days=6)
    actions.days[d6] = scheduled(d6, 200)
    daily_passes(WINTER, 7)
    assert "acts live: not read — 200 runs listed, the limit" in day_comments(board)[5]
    (verdict,) = verdicts(board)
    assert "Test two not shown." in lines_of(verdict)
    assert f"day 6 ({d6} PT)" in verdict
    # One listing for each of days 1 to 7, none for a day already posted.
    assert sorted(actions.listed_days()) == [WINTER + timedelta(days=n) for n in range(1, 8)]


def test_a_thread_holding_the_verdict_ends_the_reading_before_any_read(world, capsys,
                                                                     monkeypatch, tmp_path):
    actions, board = world(WINTER)
    daily_passes(WINTER, 7)
    assert len(verdicts(board)) == 1
    actions.calls.clear()
    board.calls = dict.fromkeys(board.calls, 0)
    board.posted.clear()
    capsys.readouterr()
    for post in (False, True):
        out = tmp_path / f"out-{post}"
        monkeypatch.setenv("GITHUB_OUTPUT", str(out))
        assert pass_on(WINTER + timedelta(days=12), post=post) == 0
        assert DONE_VERDICT in capsys.readouterr().out.splitlines()
        assert (out.read_text() if out.exists() else "") == ("finished=true\n" if post else "")
    assert actions.calls == []
    assert board.board_reads() == 0
    assert board.posted == []


def test_no_verdict_ever_carries_the_bare_passing_line(world):
    for setup in ("clean", "act"):
        actions, board = world(WINTER)
        if setup == "act":
            d = WINTER + timedelta(days=2)
            board.acts[d] = acts_of(d, {"card": "DRE-7", "initiative": None,
                                        "kind": "linear-change", "at": f"{d} 10:00 PT"})
        daily_passes(WINTER, 7)
        (verdict,) = verdicts(board)
        assert "Test two passed." not in lines_of(verdict)


# --------------------------------------------------------------------------- #
# the verdict's two tie-breaks                                                 #
# --------------------------------------------------------------------------- #


def unrecord_threshold(board: Board) -> None:
    board.threshold[0]["created_at"] = stamp(midnight(WINTER + timedelta(days=3)))


def test_a_hand_work_breach_without_a_threshold_recorded_beforehand_is_not_a_failure(world):
    """With no threshold recorded before day 1, a Hand-work count over it
    fails nothing: test two is not shown, never failed."""
    actions, board = world(WINTER)
    unrecord_threshold(board)
    d3 = WINTER + timedelta(days=3)
    board.waits[d3] = waits_of(d3, count=6)
    daily_passes(WINTER, 7)
    assert "- Hand-work: not met — 6 cards, at most 5" in day_comments(board)[2]
    rows = lines_of(verdicts(board)[0])
    assert "Test two not shown — threshold not recorded beforehand." in rows
    assert "Test two failed." not in rows


def test_a_hand_work_breach_with_the_threshold_recorded_fails_test_two(world):
    actions, board = world(WINTER)
    d3 = WINTER + timedelta(days=3)
    board.waits[d3] = waits_of(d3, count=6)
    daily_passes(WINTER, 7)
    rows = lines_of(verdicts(board)[0])
    assert "Test two failed." in rows
    assert f"- day 3 ({d3} PT): Hand-work not met — 6 cards, at most 5" in rows


def test_another_breach_fails_test_two_even_with_no_threshold_recorded(world):
    """The unrecorded threshold excuses only Hand-work: an act on another day
    still fails test two, and the Hand-work day is not named among the
    failures."""
    actions, board = world(WINTER)
    unrecord_threshold(board)
    d3, d5 = WINTER + timedelta(days=3), WINTER + timedelta(days=5)
    board.waits[d3] = waits_of(d3, count=6)
    board.acts[d5] = acts_of(d5, {"card": "DRE-77", "initiative": None,
                                  "kind": "linear-comment", "at": f"{d5} 11:00 PT"})
    daily_passes(WINTER, 7)
    verdict = verdicts(board)[0]
    rows = lines_of(verdict)
    assert "Test two failed." in rows
    assert f"- day 5 ({d5} PT): acts by his identities not met — 1 act, at most 0" in rows
    assert "Hand-work not met" not in verdict
    assert "Test two not shown — threshold not recorded beforehand." not in rows


def test_an_off_list_day_fails_test_one_though_another_day_was_not_read(world):
    actions, board = world(WINTER)
    d3, d5 = WINTER + timedelta(days=3), WINTER + timedelta(days=5)
    board.waits[d3] = waits_of(d3, waiting=[
        {"card": "DRE-501", "title": "x", "lane": "Triage", "on_list": False,
         "why": "Triage — none", "when": "at the reading"}])
    board.waits[d5] = person_waits.Unread("the board could not be read: bang")
    daily_passes(WINTER, 7)
    rows = lines_of(verdicts(board)[0])
    assert "Test one failed." in rows
    assert "Test one not shown." not in rows
    assert f"- DRE-501 waited on a person off his list on day 3 ({d3} PT)" in rows


def test_an_act_fails_test_two_though_another_day_was_not_read(world):
    actions, board = world(WINTER)
    d3, d6 = WINTER + timedelta(days=3), WINTER + timedelta(days=6)
    board.acts[d3] = acts_of(d3, {"card": "DRE-77", "initiative": None,
                                  "kind": "linear-comment", "at": f"{d3} 11:00 PT"})
    actions.days[d6] = scheduled(d6, 200)
    daily_passes(WINTER, 7)
    assert "acts live: not read — 200 runs listed" in day_comments(board)[5]
    rows = lines_of(verdicts(board)[0])
    assert "Test two failed." in rows
    assert "Test two not shown." not in rows
    assert f"- day 3 ({d3} PT): acts by his identities not met — 1 act, at most 0" in rows


# --------------------------------------------------------------------------- #
# the thread: only the pipeline's own receipts count                           #
# --------------------------------------------------------------------------- #


def day_body(n: int, d: date, *, skip: str | None = None) -> str:
    """A posted day comment, receipt and all, met on each condition but `skip`."""
    conds = [f"- {c}: met" for c in sr.CONDITIONS if c != skip]
    return pipeline_act.receipt(sr.DAY_ACT, "\n".join(
        [f"📏 success-reading: day {n} of 7 — {d} PT", "", "Conditions:", *conds]))


def verdict_body(first: date, last: date) -> str:
    return pipeline_act.receipt(sr.VERDICT_ACT, f"📏 success-reading-verdict: {first} to "
                                                f"{last} PT\n\nTest one passed.")


def posted_week(*, skip: tuple[int, str] | None = None, by_pipeline=True) -> list[dict]:
    """Days 1 to 7, WINTER + 1 to WINTER + 7, as the thread holds them."""
    out = []
    for n in range(1, 8):
        d = WINTER + timedelta(days=n)
        out.append({"body": day_body(n, d, skip=skip[1] if skip and skip[0] == n else None),
                    "authored_by_pipeline": by_pipeline,
                    "created_at": stamp(midnight(d + timedelta(days=1)))})
    return out


def test_a_strangers_copied_receipts_are_not_the_readings_state():
    first, last = WINTER + timedelta(days=1), WINTER + timedelta(days=7)
    strangers = [*posted_week(by_pipeline=False),
                 {"body": verdict_body(first, last), "authored_by_pipeline": False,
                  "created_at": stamp(midnight(last + timedelta(days=1)))}]
    for record in strangers:
        assert pipeline_act.read_trailer(record["body"])["act"] in (sr.DAY_ACT, sr.VERDICT_ACT)
    assert sr.thread_state(strangers) == (False, {})


def test_a_pass_over_a_strangers_receipts_still_searches_for_day_1(world, capsys, monkeypatch,
                                                                   tmp_path):
    out = tmp_path / "out"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    actions, board = world(WINTER)
    first, last = WINTER + timedelta(days=1), WINTER + timedelta(days=7)
    board.thread = [*posted_week(by_pipeline=False),
                    {"body": verdict_body(first, last), "authored_by_pipeline": False,
                     "created_at": stamp(midnight(last + timedelta(days=1)))}]
    pass_on(WINTER + timedelta(days=3))
    assert actions.listings("success-reading.yml")
    assert [b.splitlines()[0] for b in day_comments(board)] == [
        f"📏 success-reading: day 1 of 7 — {WINTER + timedelta(days=1)} PT",
        f"📏 success-reading: day 2 of 7 — {WINTER + timedelta(days=2)} PT"]
    assert "success-reading: done" not in capsys.readouterr().out
    assert not out.exists()


def test_a_verdict_trailer_under_another_head_is_not_the_verdict():
    record = {"body": pipeline_act.receipt(sr.VERDICT_ACT, "Test one passed."),
              "authored_by_pipeline": True, "created_at": "2026-12-09T08:30:00Z"}
    assert sr.thread_state([record]) == (False, {})


def test_a_day_trailer_under_a_head_that_is_no_day_is_skipped():
    records = [{"body": pipeline_act.receipt(sr.DAY_ACT, head), "authored_by_pipeline": True,
                "created_at": "2026-12-09T08:30:00Z"}
               for head in ("📏 success-reading: day 8 of 7 — 2026-12-09 PT",
                            "📏 success-reading: day 1 of 7 — yesterday PT",
                            "a note about day 1")]
    assert sr.thread_state(records) == (False, {})


def test_a_condition_a_posted_day_does_not_state_reads_not_read():
    found = sr.read_back(day_body(4, WINTER + timedelta(days=4), skip=sr.HAND_WORK))
    assert found[sr.HAND_WORK] == ("not read", "the day comment does not say")
    assert found[sr.ACTS] == ("met", "")


def test_a_posted_day_missing_a_condition_leaves_test_two_not_shown(world):
    actions, board = world(WINTER)
    board.thread = posted_week(skip=(4, sr.HAND_WORK))
    pass_on(WINTER + timedelta(days=9))
    assert actions.calls == [] and board.board_reads() == 0
    rows = lines_of(verdicts(board)[0])
    assert "Test two not shown." in rows
    d4 = WINTER + timedelta(days=4)
    assert f"- day 4 ({d4} PT): Hand-work not read — the day comment does not say" in rows


# --------------------------------------------------------------------------- #
# the threshold's record                                                       #
# --------------------------------------------------------------------------- #


def test_a_threshold_line_not_by_the_pipeline_is_no_record(world):
    actions, board = world(WINTER)
    board.threshold[0]["authored_by_pipeline"] = False
    daily_passes(WINTER, 7)
    rows = lines_of(verdicts(board)[0])
    assert "Test two not shown — threshold not recorded beforehand." in rows


def test_the_verdict_quotes_the_oldest_threshold_record(world):
    actions, board = world(WINTER)
    board.threshold = [
        {"body": f"Later\n\n- {THRESHOLD_LINE} (restated)", "authored_by_pipeline": True,
         "created_at": "2026-11-28T18:30:00Z"},
        {"body": f"First\n\n- {THRESHOLD_LINE} (today: 3)", "authored_by_pipeline": True,
         "created_at": "2026-11-20T18:30:00Z"}]
    daily_passes(WINTER, 7)
    verdict = verdicts(board)[0]
    assert f"\"- {THRESHOLD_LINE} (today: 3)\"" in verdict and "2026-11-20 10:30 PT" in verdict
    assert "(restated)" not in verdict


# --------------------------------------------------------------------------- #
# a thread that cannot be read, a comment refused or failed                    #
# --------------------------------------------------------------------------- #


def test_an_unreadable_thread_waits_and_reads_nothing_else(world, capsys, monkeypatch):
    actions, board = world(WINTER)

    def broken(identifier, *, whole_thread=False):
        raise linear_ops.LinearError("HTTP 503")

    monkeypatch.setattr(linear_ops, "comment_records", broken)
    assert pass_on(WINTER + timedelta(days=3)) == 1
    assert "success-reading: waiting — DRE-9946's thread could not be read: LinearError: HTTP 503" in (
        capsys.readouterr().out.splitlines())
    assert actions.calls == [] and board.posted == []


def test_a_day_comment_refused_by_the_cap_stops_the_pass(world, capsys, monkeypatch):
    actions, board = world(WINTER)
    tried = []
    def refused(_card, body, *_flags):
        tried.append(body)
        return linear_ops.COMMENT_CAP_CONDITION

    monkeypatch.setattr(linear_ops, "cmd_comment", refused)
    assert pass_on(WINTER + timedelta(days=3)) == 3
    assert len(tried) == 1
    printed = capsys.readouterr().out.splitlines()
    assert (f"success-reading: DRE-9946 took no comment for day 1 of 7 "
            f"({WINTER + timedelta(days=1)} PT) ({linear_ops.COMMENT_CAP_CONDITION}) — "
            "nothing more posted") in printed


def test_a_verdict_refused_by_the_cap_does_not_end_the_reading(world, capsys, monkeypatch,
                                                                tmp_path):
    out = tmp_path / "out"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    actions, board = world(WINTER)
    board.thread = posted_week()
    monkeypatch.setattr(linear_ops, "cmd_comment",
                        lambda *a: linear_ops.COMMENT_CAP_CONDITION)
    assert pass_on(WINTER + timedelta(days=9)) == 3
    printed = capsys.readouterr().out
    assert "success-reading: DRE-9946 took no comment for the verdict" in printed
    assert "success-reading: done" not in printed
    assert not out.exists()


@pytest.mark.parametrize("what", ["day", "verdict"])
def test_a_comment_that_fails_to_post_waits_with_the_modules_own_line(world, capsys,
                                                                      monkeypatch, tmp_path,
                                                                      what):
    out = tmp_path / "out"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    actions, board = world(WINTER)
    if what == "verdict":
        board.thread = posted_week()

    def failed(*_a):
        raise linear_ops.LinearError("HTTP 502: Bad Gateway")

    monkeypatch.setattr(linear_ops, "cmd_comment", failed)
    rc = pass_on(WINTER + timedelta(days=9 if what == "verdict" else 3))
    assert rc == 1
    printed = capsys.readouterr().out.splitlines()
    named = "the verdict" if what == "verdict" else f"day 1 of 7 ({WINTER + timedelta(days=1)} PT)"
    assert printed[-1] == (f"success-reading: waiting — {named} could not be posted on "
                           "DRE-9946: LinearError: HTTP 502: Bad Gateway")
    assert not out.exists()


# --------------------------------------------------------------------------- #
# the one new Linear read                                                      #
# --------------------------------------------------------------------------- #


def test_the_completed_query_selects_labels_and_scopes_teams_by_variable():
    query = sr.COMPLETED_QUERY
    assert "labels { nodes { name } }" in query
    assert "completedAt" in query
    assert "team: {key: {in: $teams}}" in query
    assert "$teams: [String!]!" in query
    assert '"DRE"' not in query and "DRE" not in query
    assert "$after" in query and "pageInfo { hasNextPage endCursor }" in query
    assert re.search(r"nodes \{ identifier title completedAt labels \{ nodes \{ name \} \} \}",
                     query)


def test_read_completed_sends_the_configured_teams_and_the_day(monkeypatch):
    sent = {}

    def paged(query, variables=None, *, connection="issues"):
        sent.update(query=query, variables=variables)
        return [done_card("DRE-100")]

    checked = []
    monkeypatch.setattr(linear_teams, "team_keys", lambda *a, **k: ["DRE", "ABC"])
    monkeypatch.setattr(linear_ops, "gql_paged", paged)
    monkeypatch.setattr(sr.board_snapshot, "assert_read_only", checked.append)
    assert sr.read_completed(date(2026, 12, 14)) == [done_card("DRE-100")]
    assert sent["query"] == sr.COMPLETED_QUERY
    assert checked == [sr.COMPLETED_QUERY]
    assert sent["variables"]["teams"] == ["DRE", "ABC"]
    assert sent["variables"]["start"] == "2026-12-14T08:00:00Z"
    assert sent["variables"]["end"] == "2026-12-15T08:00:00Z"


def test_only_read_completed_calls_linear_directly():
    tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
    callers = set()
    for fn in ast.walk(tree):
        if isinstance(fn, ast.FunctionDef):
            for node in ast.walk(fn):
                if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                        and node.func.attr in ("gql", "gql_paged")):
                    callers.add(fn.name)
    assert callers == {"read_completed"}


def test_a_labeled_done_card_under_a_live_mandate_counts_and_an_unlabeled_one_does_not(
        monkeypatch):
    initiative = epic_initiative.Initiative("init-1", "Pipeline upkeep", "Active", None)
    monkeypatch.setattr(epic_initiative, "read",
                        lambda idents: {i: initiative for i in idents})
    monkeypatch.setattr(mandate, "read", lambda ids=None: {i: [{"x": 1}] for i in ids})
    monkeypatch.setattr(mandate, "live", lambda init, records, *, on, ceo_ids=None: LIVE_MANDATE)
    labeled = done_card("DRE-100")
    bare = {"identifier": "DRE-101", "title": "x", "completedAt": "2026-12-01T20:00:00Z",
            "labels": {"nodes": []}}
    found = sr.mandated_done([labeled, bare], date(2026, 12, 1))
    assert [c["identifier"] for c in found] == ["DRE-100"]
    answers = delegated_acts.mandates_for([bare], on=date(2026, 12, 1))
    assert isinstance(answers["DRE-101"], mandate.NoMandate)


# --------------------------------------------------------------------------- #
# the receipts                                                                 #
# --------------------------------------------------------------------------- #


def acts_rows() -> list[dict]:
    return json.loads(ACTS_FILE.read_text(encoding="utf-8"))["acts"]


def test_the_two_rows_sit_after_mandate_cancel_replay_and_the_tail_holds():
    names = [r["name"] for r in acts_rows()]
    at = names.index("mandate-cancel-replay")
    assert names[at + 1:at + 3] == ["success-reading-day", "success-reading-verdict"]
    assert names[at + 3] == "infra-delete-question-move"
    assert names[-2:] == ["hand-work-overdue", "promotion-stalled"]


@pytest.mark.parametrize("name,tag,const_name,const_tag,anchor", [
    ("success-reading-day", "success-reading-day-posted", "DAY_ACT", "DAY_TAG",
     "pipeline_act.receipt(DAY_ACT,"),
    ("success-reading-verdict", "success-reading-verdict-posted", "VERDICT_ACT",
     "VERDICT_TAG", "pipeline_act.receipt(VERDICT_ACT,"),
])
def test_each_row_matches_the_modules_constants(name, tag, const_name, const_tag, anchor):
    row = next(r for r in acts_rows() if r["name"] == name)
    assert getattr(sr, const_name) == row["name"] == name
    assert getattr(sr, const_tag) == row["tag"] == tag
    assert row["adopted"] is True
    assert (row["kind"], row["state"], row["next_actor"]) == ("recovery", "unchanged", "operator")
    assert row["discharges"] is None and row["cadence_s"] is None
    assert row["subscriber"] == "success-reading.yml"
    assert row["emits"] == {"file": "scripts/success_reading.py", "anchor": anchor}
    assert SOURCE.read_text(encoding="utf-8").count(anchor) == 1
    assert "DRE-10452" in row["why"]


def test_no_other_constant_ends_in_tag_and_the_log_tag_is_the_modules():
    source = SOURCE.read_text(encoding="utf-8")
    assert sorted(re.findall(r"^([A-Z_]+_TAG) = ", source, re.M)) == ["DAY_TAG", "VERDICT_TAG"]
    assert sr.TAG == "success-reading:"


def test_the_registry_check_passes():
    assert pipeline_act.problems() == []


def test_both_comments_carry_their_receipt_trailer(world):
    actions, board = world(WINTER)
    daily_passes(WINTER, 7)
    assert pipeline_act.read_trailer(day_comments(board)[0])["act"] == "success-reading-day"
    assert pipeline_act.read_trailer(verdicts(board)[0])["act"] == "success-reading-verdict"


# --------------------------------------------------------------------------- #
# nothing identifying                                                          #
# --------------------------------------------------------------------------- #


def test_no_comment_or_log_line_carries_a_planted_id_name_or_email(world, capsys):
    actions, board = world(WINTER)
    d3 = WINTER + timedelta(days=3)
    board.waits[d3] = waits_of(d3, waiting=[
        {"card": "DRE-501", "title": f"For {PLANTED[1]} {PLANTED[0]}", "lane": "Triage",
         "on_list": False, "why": "Triage — none", "when": "at the reading"}])
    d4 = WINTER + timedelta(days=4)
    runs = scheduled(d4)
    runs[2] = Run(runs[2].ident, runs[2].moment, (shadow(SELF_LIVE), INTAKE_LIVE, CANCEL_LIVE))
    actions.days[d4] = runs
    daily_passes(WINTER, 7)
    printed = capsys.readouterr()
    everything = "\n".join([*board.bodies(), printed.out, printed.err])
    assert verdicts(board)
    for planted in PLANTED:
        assert planted not in everything
