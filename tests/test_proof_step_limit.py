"""Reconcile's proof steps end at their own limit, green (DRE-9101).

Reconcile's `call / sweep` job ran out its 10-minute limit 38 times between
2026-10-25 and 2026-11-03, each one in a proof step holding a silent wait of
205 to 348 s. `scripts/proof_step_limit.py run` bounds each proof step inside
the step, so a slow pass ends its own step green and the rest of the sweep
still finishes inside the job's limit. This file pins:

  * `run`: a child past its limit is stopped (SIGTERM, then SIGKILL after the
    grace), the two cut lines are printed and the exit is 0; a child that ends
    by itself exits with its own status; `--until` with no time left starts
    nothing and is reported cut;
  * the alarms (DRE-9470), `run --alarm` for `proof-dispatch-cut:<slug>` and
    the `alarm` subcommand for `proof-overdue-cut:<slug>`: 8 cut of the last
    12 full passes raise one WARN notice, 7 raise nothing; a pass that ends by
    itself resolves it only after two more that did; card-scoped runs are
    passed over; the views are read four at a time and none is started in the
    notice's reserve; a look-back or notice call that fails or hangs is
    `alarm UNKNOWN`; each key says it in its own words;
  * `reconcile.yml`: the three proof steps run through it with 80 s
    (`--alarm`), 30 s and one shared 120 s budget, carry no `timeout-minutes`
    of their own, fit the job's limit with two alarms in it, every step after
    `Sweep` still runs when an earlier one failed, and `Proof overdue alarm`
    reads the step `Proof overdue` by its own name and budget.

The step scripts themselves, run in bash against fake scripts, are tested
beside each step's existing tests: tests/test_proof_dispatch.py,
tests/test_proof_record_sweep_step.py and tests/test_proof_overdue_sweep.py.

Run: cd bureau-pipeline && python3 -m pytest tests/test_proof_step_limit.py -v
"""
from __future__ import annotations

import json
import os
import re
import shlex
import stat
import subprocess
import sys
import textwrap
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import pipeline_notice  # noqa: E402
import proof_step_limit  # noqa: E402

SCRIPT = ROOT / "scripts" / "proof_step_limit.py"
WORKFLOW = ROOT / ".github" / "workflows" / "reconcile.yml"

DISPATCH = "Dispatch proof runs"
CLOSE = "Close proof records that cannot merge"
OVERDUE = "Proof overdue"
ALARM_STEP = "Proof overdue alarm"
REPLY = "Reply to the CEO's Green Light comments"

#: The card's observed times outside the three proof steps, the longest of the
#: 83 sweeps read on 2026-11-03: job start to `Sweep`, `Sweep`, and every step
#: after `Proof overdue`.
OBSERVED_BEFORE_SWEEP = 153
OBSERVED_SWEEP = 147
OBSERVED_AFTER = 15

#: Slack for a slow runner on top of a bound the script promises.
SLACK = 3.0


def _sleeper(seconds: float = 30) -> list[str]:
    return [sys.executable, "-c", f"import time; time.sleep({seconds})"]


def _run(*args: str, timeout: float = 60, env: dict | None = None) -> tuple:
    started = time.monotonic()
    done = subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True,
                          text=True, timeout=timeout, env=env)
    return done, time.monotonic() - started


def _cut_lines(name: str, limit: int) -> list[str]:
    return [
        f"::warning title=Proof step cut at its limit::{name} was cut at its {limit} s "
        f"limit (DRE-9101); the next full sweep runs the pass again",
        f'proof-step-limit: cut step="{name}" limit={limit}s',
    ]


# --------------------------------------------------------------------------- #
# run                                                                          #
# --------------------------------------------------------------------------- #


def test_a_child_past_its_limit_is_stopped_and_the_pass_ends_green():
    done, took = _run("run", "--step", "Proof overdue", "--limit", "2", "--", *_sleeper())
    assert done.returncode == 0, done.stdout + done.stderr
    assert took < 2 + proof_step_limit.KILL_GRACE + SLACK
    lines = done.stdout.splitlines()
    for line in _cut_lines("Proof overdue", 2):
        assert line in lines


def test_a_child_that_ignores_sigterm_is_killed():
    child = textwrap.dedent("""\
        import signal, sys, time
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        print("ready", flush=True)
        time.sleep(60)
        """)
    done, took = _run("run", "--step", "x", "--limit", "2", "--",
                      sys.executable, "-c", child)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "ready" in done.stdout
    # It waited out the grace, then killed: not stopped by the SIGTERM alone.
    assert took >= 2 + proof_step_limit.KILL_GRACE - 0.5
    assert took < 2 + proof_step_limit.KILL_GRACE + SLACK
    assert 'proof-step-limit: cut step="x" limit=2s' in done.stdout


def test_a_grandchild_is_stopped_with_the_child_so_the_pipe_closes(tmp_path):
    """The step pipes the limiter through `tee`, which ends only when every
    writer of the pipe is gone: a `gh` the proof script started must be
    stopped too, or the step waits on it past its limit."""
    child = (f"import subprocess, sys, time; "
             f"subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); "
             f"time.sleep(60)")
    command = " ".join(shlex.quote(a) for a in (
        sys.executable, str(SCRIPT), "run", "--step", "x", "--limit", "2", "--",
        sys.executable, "-c", child))
    started = time.monotonic()
    done = subprocess.run(["bash", "-c", f"set -o pipefail; {command} 2>&1 | tee out.log"],
                          cwd=tmp_path, capture_output=True, text=True, timeout=60)
    took = time.monotonic() - started
    assert done.returncode == 0, done.stdout + done.stderr
    assert took < 2 + proof_step_limit.KILL_GRACE + SLACK
    assert 'proof-step-limit: cut step="x" limit=2s' in (tmp_path / "out.log").read_text()


@pytest.mark.parametrize("status", [0, 1, 3])
def test_a_child_that_ends_by_itself_gives_its_own_status(status):
    done, _ = _run("run", "--step", "x", "--limit", "20", "--", sys.executable, "-c",
                   f"import sys; print('said by the child'); sys.exit({status})")
    assert done.returncode == status
    assert "said by the child" in done.stdout
    assert "proof-step-limit: cut" not in done.stdout
    assert "::warning" not in done.stdout


def test_until_already_past_starts_nothing_and_reports_the_pass_cut(tmp_path):
    marker = tmp_path / "started"
    done, took = _run("run", "--step", "Proof overdue / act",
                      "--until", str(int(time.time()) - 5), "--",
                      sys.executable, "-c", f"open({str(marker)!r}, 'w').close()")
    assert done.returncode == 0, done.stdout + done.stderr
    assert not marker.exists()
    assert took < SLACK + 1
    for line in _cut_lines("Proof overdue / act", 0):
        assert line in done.stdout.splitlines()


def test_until_gives_the_command_the_seconds_left():
    done, took = _run("run", "--step", "x", "--until", str(int(time.time()) + 3), "--",
                      *_sleeper())
    assert done.returncode == 0, done.stdout + done.stderr
    assert took < 3 + proof_step_limit.KILL_GRACE + SLACK
    match = re.search(r'^proof-step-limit: cut step="x" limit=(\d+)s$', done.stdout, re.M)
    assert match and int(match.group(1)) in (2, 3)


def test_until_with_time_left_lets_a_quick_command_end_by_itself():
    done, _ = _run("run", "--step", "x", "--until", str(int(time.time()) + 30), "--",
                   sys.executable, "-c", "import sys; sys.exit(4)")
    assert done.returncode == 4


def test_limit_and_until_are_one_or_the_other():
    done, _ = _run("run", "--step", "x", "--limit", "2", "--until", "1", "--", "true")
    assert done.returncode == 2
    done, _ = _run("run", "--step", "x", "--", "true")
    assert done.returncode == 2


# --------------------------------------------------------------------------- #
# the alarms: `run --alarm` and the `alarm` subcommand (DRE-9470)              #
# --------------------------------------------------------------------------- #

REPO = "acme/widgets"
SLUG = "widgets"
RUN_ID = 1000
READ_TOKEN = "the-read-token"

_FAKE_GH = """\
#!{python}
import json, os, sys, time
here = os.environ["FAKE_GH_DIR"]
def note(**fields):
    with open(os.path.join(here, "calls.jsonl"), "a") as f:
        f.write(json.dumps(fields) + "\\n")
note(argv=sys.argv[1:], token=os.environ.get("GH_TOKEN"), start=time.time())
mode = os.environ.get("FAKE_GH_MODE", "")
if mode == "fail":
    sys.stderr.write("HTTP 403: Resource not accessible by integration\\n")
    sys.exit(1)
if mode == "hang":
    time.sleep(60)
if sys.argv[1:3] == ["run", "list"]:
    print(open(os.path.join(here, "runs.json")).read())
elif sys.argv[1:3] == ["run", "view"]:
    time.sleep(float(os.environ.get("FAKE_GH_VIEW_DELAY") or 0))
    print(open(os.path.join(here, "view-" + sys.argv[3] + ".json")).read())
    note(end=time.time(), argv=sys.argv[1:])
else:
    sys.exit(2)
"""


def _step(name: str, seconds: int | None, conclusion: str = "success") -> dict:
    if seconds is None:
        return {"name": name, "conclusion": "skipped", "status": "completed",
                "startedAt": "2026-11-03T13:00:00Z", "completedAt": "2026-11-03T13:00:00Z"}
    return {"name": name, "conclusion": conclusion, "status": "completed",
            "startedAt": "2026-11-03T13:00:00Z",
            "completedAt": f"2026-11-03T13:{seconds // 60:02d}:{seconds % 60:02d}Z"}


#: The alarm tests cut a 2 s pass; a previous pass is cut at 2 s or more, and
#: a clean one ran 1 s.
LIMIT = 2
CUT, CLEAN = 85, 1

#: This pass cut, and 11 earlier full passes of which 7 were cut and 4, spread
#: among them, were not: 8 of the last 12 (`C` cut, `K` clean, `-` a
#: card-scoped pass whose proof steps skipped).
EIGHT_OF_TWELVE = "CKCCKCCKCKC"
SEVEN_OF_TWELVE = "CKCKCCKCKKC"


def _history(pattern: str, *, cut: int = CUT, clean: int = CLEAN, first: int = 999
             ) -> list[tuple[int, int | None]]:
    seconds = {"C": cut, "K": clean, "-": None}
    return [(first - n, seconds[mark]) for n, mark in enumerate(pattern)]


def _ids(pattern: str, mark: str, *, first: int = 999) -> list[int]:
    return [first - n for n, m in enumerate(pattern) if m == mark]


class Alarm:
    """A fake `gh` on PATH serving one look-back, and the notice client
    stubbed: every raise and resolve is recorded, never sent."""

    def __init__(self, tmp_path: Path, monkeypatch):
        self.dir = tmp_path / "gh"
        self.dir.mkdir()
        self.log = tmp_path / "proof-overdue.log"
        fake = self.dir / "gh"
        fake.write_text(_FAKE_GH.format(python=sys.executable), encoding="utf-8")
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
        self.raised: list = []
        self.resolved: list = []
        self.outcome = {"raise": "raised", "resolve": "resolved"}
        monkeypatch.setenv("PATH", f"{self.dir}:{os.environ['PATH']}")
        monkeypatch.setenv("FAKE_GH_DIR", str(self.dir))
        monkeypatch.delenv("FAKE_GH_MODE", raising=False)
        monkeypatch.delenv("FAKE_GH_VIEW_DELAY", raising=False)
        monkeypatch.setenv("REPO", REPO)
        monkeypatch.setenv("REPO_SLUG", SLUG)
        monkeypatch.setenv("GITHUB_REPOSITORY", REPO)
        monkeypatch.setenv("GITHUB_RUN_ID", str(RUN_ID))
        monkeypatch.setenv("GITHUB_SERVER_URL", "https://github.com")
        monkeypatch.setenv("GITHUB_WORKFLOW_REF",
                           f"{REPO}/.github/workflows/reconcile.yml@refs/heads/main")
        monkeypatch.setenv("GH_READ_TOKEN", READ_TOKEN)
        monkeypatch.setenv("GH_TOKEN", "the-write-token")
        monkeypatch.setattr(pipeline_notice, "raise_notice", self._raise)
        monkeypatch.setattr(pipeline_notice, "resolve_notice", self._resolve)

    def _raise(self, notice, **kwargs):
        self.raised.append({"notice": notice, **kwargs})
        return self.outcome["raise"]

    def _resolve(self, notice, **kwargs):
        self.resolved.append(notice)
        return self.outcome["resolve"]

    def runs(self, previous: list[tuple[int, int | None]], *, step: str = DISPATCH,
             current_at: str = "2026-11-03T13:06:00Z") -> None:
        """This run in progress, then each `(run id, seconds)`, newest first:
        `step` ran that long, the other proof steps a few seconds; `None` is
        a card-scoped pass whose proof steps skipped."""
        listing = [{"databaseId": RUN_ID, "status": "in_progress", "conclusion": "",
                    "createdAt": current_at}]
        base = datetime(2026, 11, 3, 12, 50, tzinfo=timezone.utc)
        for n, (run_id, seconds) in enumerate(previous):
            started = (base - timedelta(minutes=9 * n)).strftime("%Y-%m-%dT%H:%M:%SZ")
            listing.append({"databaseId": run_id, "status": "completed",
                            "conclusion": "success", "createdAt": started})
            proof = {name: (None if seconds is None else 3) for name in (DISPATCH, CLOSE,
                                                                         OVERDUE)}
            proof[step] = seconds
            view = {"jobs": [{"name": "call / sweep", "steps": [
                _step("Sweep", 60), *(_step(name, s) for name, s in proof.items())]}]}
            (self.dir / f"view-{run_id}.json").write_text(json.dumps(view))
        (self.dir / "runs.json").write_text(json.dumps(listing))

    def calls(self) -> list[dict]:
        """Every `gh` call, in the order it started."""
        path = self.dir / "calls.jsonl"
        if not path.exists():
            return []
        found = [json.loads(line) for line in path.read_text().splitlines() if line]
        return sorted((c for c in found if "start" in c), key=lambda c: c["start"])

    def ends(self) -> dict:
        """When each `run view` answered, by run id."""
        path = self.dir / "calls.jsonl"
        found = [json.loads(line) for line in path.read_text().splitlines() if line]
        return {c["argv"][2]: c["end"] for c in found if "end" in c}

    def viewed(self) -> list[int]:
        return [int(c["argv"][2]) for c in self.calls() if c["argv"][:2] == ["run", "view"]]


@pytest.fixture
def alarm(tmp_path, monkeypatch):
    return Alarm(tmp_path, monkeypatch)


#: The two ways an alarm runs: `run --alarm` after the dispatch's own command,
#: and the `alarm` subcommand judging the overdue step's log.
ENTRIES = ("run", "alarm")
KEYS = {"run": "proof-dispatch-cut:widgets", "alarm": "proof-overdue-cut:widgets"}
STEPS = {"run": DISPATCH, "alarm": OVERDUE}
WORD = {"run": "dispatch", "alarm": "overdue"}


def _pass(alarm: Alarm, entry: str, *, cut: bool) -> int:
    """One pass through `entry`, cut or ended by itself; its exit status."""
    if entry == "run":
        child = _sleeper() if cut else [sys.executable, "-c", "pass"]
        return proof_step_limit.main(["run", "--step", DISPATCH, "--limit", str(LIMIT),
                                      "--alarm", "--", *child])
    lines = ["proof-overdue: DRE-1 · reading"]
    if cut:
        lines.append(f'proof-step-limit: cut step="Proof overdue / sweep" limit={LIMIT}s')
    alarm.log.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return proof_step_limit.main(["alarm", "--key-prefix", "proof-overdue-cut",
                                  "--step", OVERDUE, "--budget", str(LIMIT),
                                  "--log", str(alarm.log)])


def _cut_dispatch() -> int:
    return proof_step_limit.main(["run", "--step", DISPATCH, "--limit", str(LIMIT),
                                  "--alarm", "--", *_sleeper()])


def _clean_dispatch() -> int:
    return proof_step_limit.main(["run", "--step", DISPATCH, "--limit", str(LIMIT),
                                  "--alarm", "--", sys.executable, "-c", "pass"])


def _unknown(out: str) -> bool:
    return bool(re.search(r"^proof-step-limit: alarm UNKNOWN \(.+\)$", out, re.M))


def test_the_window_and_its_reasons_are_named_constants():
    assert proof_step_limit.WINDOW == 12
    assert proof_step_limit.RAISE_AT == 8
    assert proof_step_limit.CLEAN_TO_RESOLVE == 3
    assert proof_step_limit.READS_AT_ONCE == 4
    assert proof_step_limit.NOTICE_RESERVE == 5
    assert proof_step_limit.NOTICE_RESERVE < proof_step_limit.ALARM_TIMEOUT


def test_eight_cut_of_the_last_twelve_full_passes_raises_one_warn_notice(alarm, capfd):
    alarm.runs(_history(EIGHT_OF_TWELVE))
    assert _cut_dispatch() == 0
    out = capfd.readouterr().out
    assert len(alarm.raised) == 1, out
    raised = alarm.raised[0]
    assert raised["notice"] == "proof-dispatch-cut:widgets"
    assert raised["severity"] == "WARN"
    assert raised["title"] == "widgets's proof dispatch was cut on 8 of the last 12 sweeps"
    body = raised["body"]
    assert body.splitlines()[0].startswith(
        f"`{DISPATCH}` was cut at its {LIMIT} s limit on 8 of the last 12 full widgets sweeps")
    for run_id in [RUN_ID, *_ids(EIGHT_OF_TWELVE, "C")]:
        assert f"https://github.com/{REPO}/actions/runs/{run_id}" in body
    for run_id in _ids(EIGHT_OF_TWELVE, "K"):
        assert f"/actions/runs/{run_id}" not in body
    # Their PT start times: 13:06Z is 5:06 AM PST, 12:50Z is 4:50 AM PST.
    assert "5:06 AM PT on 2026-11-03" in body
    assert "4:50 AM PT on 2026-11-03" in body
    assert ("A cut pass stops at the card it was reading and dispatches none of the proofs "
            "after it; each run's step summary names that card.") in body
    assert "This alert resolves when three dispatch passes in a row end by themselves." in body
    # The runs come between the first line and the rest.
    assert body.index("/actions/runs/") < body.index("A cut pass stops")
    assert "in a row" not in body.split("This alert resolves")[0]
    assert "proof-step-limit: dispatch cut on 8 of the last 12 full passes" in out
    assert alarm.resolved == []


def test_seven_cut_of_the_last_twelve_raises_nothing(alarm, capfd):
    alarm.runs(_history(SEVEN_OF_TWELVE))
    assert _cut_dispatch() == 0
    assert alarm.raised == []
    assert alarm.resolved == []
    assert "proof-step-limit: dispatch cut on 7 of the last 12 full passes" in \
        capfd.readouterr().out


def test_fewer_than_twelve_passes_found_still_raise_on_eight_cut(alarm, capfd):
    alarm.runs(_history("CCCCCCC"))
    assert _cut_dispatch() == 0
    assert len(alarm.raised) == 1
    assert alarm.raised[0]["title"] == "widgets's proof dispatch was cut on 8 of the last 8 sweeps"
    assert "proof-step-limit: dispatch cut on 8 of the last 8 full passes" in \
        capfd.readouterr().out


def test_fewer_than_eight_cut_among_fewer_passes_raise_nothing(alarm, capfd):
    alarm.runs(_history("CCCCCC"))
    assert _cut_dispatch() == 0
    assert alarm.raised == []
    out = capfd.readouterr().out
    assert "proof-step-limit: dispatch cut on 7 of the last 7 full passes" in out
    assert not _unknown(out)


def test_the_look_back_reads_as_the_read_token_over_at_most_look_back_runs(alarm):
    alarm.runs(_history(EIGHT_OF_TWELVE))
    _cut_dispatch()
    calls = alarm.calls()
    assert calls, "the look-back read nothing"
    assert {c["token"] for c in calls} == {READ_TOKEN}
    listing = calls[0]["argv"]
    assert listing[:2] == ["run", "list"]
    assert listing[listing.index("--limit") + 1] == str(proof_step_limit.LOOK_BACK_RUNS)
    assert listing[listing.index("--workflow") + 1] == "reconcile.yml"
    assert listing[listing.index("--repo") + 1] == REPO
    views = [c["argv"] for c in calls[1:]]
    assert all(v[:2] == ["run", "view"] and "jobs" in v for v in views)
    assert sorted(alarm.viewed(), reverse=True) == [run_id for run_id, _ in
                                                    _history(EIGHT_OF_TWELVE)]


def test_the_look_back_stops_once_it_has_eleven_earlier_passes(alarm):
    alarm.runs(_history(EIGHT_OF_TWELVE + "CCCC"))
    _cut_dispatch()
    assert len(alarm.raised) == 1
    assert sorted(alarm.viewed(), reverse=True) == list(range(999, 999 - 11, -1))


def test_a_card_scoped_pass_is_passed_over(alarm, capfd):
    pattern = "C-KCC-KCCK-CKC"
    assert pattern.replace("-", "") == "CKCCKCCKCKC"
    alarm.runs(_history(pattern))
    _cut_dispatch()
    assert "proof-step-limit: dispatch cut on 8 of the last 12 full passes" in \
        capfd.readouterr().out
    assert len(alarm.raised) == 1
    body = alarm.raised[0]["body"]
    for run_id in _ids(pattern, "-"):
        assert f"/actions/runs/{run_id}" not in body
    for run_id in _ids(pattern, "C"):
        assert f"/actions/runs/{run_id}" in body


def test_a_pass_cut_exactly_at_its_limit_counts_as_cut(alarm):
    alarm.runs(_history("CCCCCCC", cut=LIMIT))
    _cut_dispatch()
    assert len(alarm.raised) == 1


def test_four_cut_in_a_row_no_longer_raise(alarm):
    """The old rule raised on this pass and the three before it cut; the
    window needs eight."""
    alarm.runs(_history("CCC" + "K" * 8))
    _cut_dispatch()
    assert alarm.raised == []


# ── a pass that ends by itself ──────────────────────────────────────────────


@pytest.mark.parametrize("entry", ENTRIES)
def test_a_clean_pass_after_two_clean_passes_resolves_the_notice(alarm, capfd, entry):
    alarm.runs(_history("KKCCCC"), step=STEPS[entry])
    assert _pass(alarm, entry, cut=False) == 0
    assert alarm.resolved == [KEYS[entry]]
    assert alarm.raised == []
    assert (f"proof-step-limit: {WORD[entry]} ended by itself on 3 full passes in a row"
            in capfd.readouterr().out)
    # A healthy repo pays two run reads for it.
    assert sorted(alarm.viewed(), reverse=True) == [999, 998]


@pytest.mark.parametrize("entry", ENTRIES)
def test_a_clean_pass_after_a_cut_one_resolves_nothing(alarm, capfd, entry):
    alarm.runs(_history("CKKKK"), step=STEPS[entry])
    assert _pass(alarm, entry, cut=False) == 0
    assert alarm.resolved == []
    out = capfd.readouterr().out
    assert f"proof-step-limit: {WORD[entry]} ended by itself on 1 full passes in a row" in out
    assert not _unknown(out)


def test_the_clean_look_back_stops_at_the_first_cut_pass(alarm, capfd):
    alarm.runs(_history("KCKKKK"))
    assert _clean_dispatch() == 0
    assert alarm.resolved == []
    assert "proof-step-limit: dispatch ended by itself on 2 full passes in a row" in \
        capfd.readouterr().out
    assert sorted(alarm.viewed(), reverse=True) == [999, 998]


def test_the_clean_look_back_passes_over_a_card_scoped_pass(alarm):
    alarm.runs(_history("K-K"))
    _clean_dispatch()
    assert alarm.resolved == ["proof-dispatch-cut:widgets"]
    assert sorted(alarm.viewed(), reverse=True) == [999, 998, 997]


def test_a_clean_pass_with_only_one_earlier_pass_found_is_alarm_unknown(alarm, capfd):
    alarm.runs(_history("K"))
    assert _clean_dispatch() == 0
    assert alarm.resolved == []
    assert _unknown(capfd.readouterr().out)


def test_without_alarm_nothing_is_read_or_raised(alarm):
    alarm.runs(_history(EIGHT_OF_TWELVE))
    status = proof_step_limit.main(["run", "--step", DISPATCH, "--limit", str(LIMIT), "--",
                                    *_sleeper()])
    assert status == 0
    assert alarm.raised == [] and alarm.resolved == [] and alarm.calls() == []


# ── reads that answer slowly ────────────────────────────────────────────────


def test_slow_reads_go_four_at_a_time_stop_before_the_reserve_and_still_raise(
        alarm, monkeypatch, capfd):
    """Each view answers in 1.5 s: the alarm reads two rounds of four and
    starts a third, which the reserve cuts off, and starts no fourth. Behind
    the eight it read are card-scoped passes, so an alarm that kept reading
    would start a fourth round inside the reserve. The eight hold seven cut,
    so with this pass 8 cut of 9 still raise."""
    monkeypatch.setattr(proof_step_limit, "ALARM_TIMEOUT", 6.0)
    monkeypatch.setattr(proof_step_limit, "NOTICE_RESERVE", 2.0)
    monkeypatch.setenv("FAKE_GH_VIEW_DELAY", "1.5")
    alarm.runs(_history("CCCCCCCK" + "-" * 8 + "KKK"))
    begun = time.time()
    status = _cut_dispatch()
    assert status == 0
    alarm_began = begun + LIMIT
    calls = alarm.calls()
    views = [c for c in calls if c["argv"][:2] == ["run", "view"]]
    ends = alarm.ends()
    # No more than four at a time: each view's start sees at most three others
    # begun and not yet answered.
    for view in views:
        running = [v for v in views if v["start"] <= view["start"]
                   and ends.get(v["argv"][2], float("inf")) > view["start"]]
        assert len(running) <= proof_step_limit.READS_AT_ONCE, running
    # None began in the reserve: the alarm began after the cut, at the earliest
    # `begun + LIMIT`, so its reserve began no earlier than this.
    assert alarm_began <= calls[0]["start"]
    cutoff = calls[0]["start"] + 6.0 - 2.0
    assert max(v["start"] for v in views) < cutoff
    assert len(views) <= 11
    out = capfd.readouterr().out
    assert len(alarm.raised) == 1, out
    assert re.search(r"^proof-step-limit: dispatch cut on 8 of the last \d+ full passes$",
                     out, re.M), out


# ── a look-back or notice call that fails ───────────────────────────────────


@pytest.mark.parametrize("entry", ENTRIES)
@pytest.mark.parametrize("cut", [True, False])
def test_a_gh_that_fails_is_alarm_unknown_and_the_status_stays(alarm, monkeypatch, capfd,
                                                               entry, cut):
    # A history that would otherwise raise (cut) or resolve (clean).
    alarm.runs(_history(EIGHT_OF_TWELVE if cut else "KKK"), step=STEPS[entry])
    monkeypatch.setenv("FAKE_GH_MODE", "fail")
    assert _pass(alarm, entry, cut=cut) == 0
    out = capfd.readouterr().out
    assert _unknown(out), out
    assert alarm.raised == [] and alarm.resolved == []


@pytest.mark.parametrize("entry", ENTRIES)
@pytest.mark.parametrize("cut", [True, False])
def test_a_gh_that_hangs_is_cut_at_the_alarm_timeout(alarm, monkeypatch, capfd, entry, cut):
    alarm.runs(_history(EIGHT_OF_TWELVE if cut else "KKK"), step=STEPS[entry])
    monkeypatch.setenv("FAKE_GH_MODE", "hang")
    monkeypatch.setattr(proof_step_limit, "ALARM_TIMEOUT", 2.0)
    monkeypatch.setattr(proof_step_limit, "NOTICE_RESERVE", 0.5)
    started = time.monotonic()
    assert _pass(alarm, entry, cut=cut) == 0
    took = time.monotonic() - started
    assert took < LIMIT + 2.0 + SLACK
    out = capfd.readouterr().out
    assert _unknown(out), out
    assert alarm.raised == [] and alarm.resolved == []


def test_the_alarm_timeout_is_fifteen_seconds():
    assert proof_step_limit.ALARM_TIMEOUT == 15
    assert proof_step_limit.ALARM_TIMEOUT <= 20


@pytest.mark.parametrize("entry", ENTRIES)
def test_a_notice_call_that_hangs_is_alarm_unknown(alarm, monkeypatch, capfd, entry):
    alarm.runs(_history(EIGHT_OF_TWELVE), step=STEPS[entry])
    monkeypatch.setattr(proof_step_limit, "ALARM_TIMEOUT", 4.0)
    monkeypatch.setattr(proof_step_limit, "NOTICE_RESERVE", 1.5)
    reached = []
    monkeypatch.setattr(pipeline_notice, "raise_notice",
                        lambda *a, **k: reached.append(a) or time.sleep(10) or "raised")
    started = time.monotonic()
    assert _pass(alarm, entry, cut=True) == 0
    assert time.monotonic() - started < LIMIT + 4.0 + SLACK
    assert reached, "the look-back never reached the notice call"
    assert _unknown(capfd.readouterr().out)


@pytest.mark.parametrize("entry", ENTRIES)
@pytest.mark.parametrize("which,outcome", [("raise", "lost"), ("resolve", "resolve-refused")])
def test_a_notice_the_door_did_not_take_is_alarm_unknown(alarm, capfd, entry, which, outcome):
    alarm.runs(_history(EIGHT_OF_TWELVE if which == "raise" else "KKK"), step=STEPS[entry])
    alarm.outcome[which] = outcome
    assert _pass(alarm, entry, cut=which == "raise") == 0
    assert len(alarm.raised if which == "raise" else alarm.resolved) == 1
    assert f"proof-step-limit: alarm UNKNOWN (notice {outcome})" in capfd.readouterr().out


@pytest.mark.parametrize("entry", ENTRIES)
@pytest.mark.parametrize("which", ["raise_notice", "resolve_notice"])
def test_a_notice_call_that_raises_is_alarm_unknown(alarm, monkeypatch, capfd, entry, which):
    alarm.runs(_history(EIGHT_OF_TWELVE if which == "raise_notice" else "KKK"),
               step=STEPS[entry])
    reached = []

    def broken(*a, **k):
        reached.append(a)
        raise RuntimeError("the door fell over")

    monkeypatch.setattr(pipeline_notice, which, broken)
    assert _pass(alarm, entry, cut=which == "raise_notice") == 0
    assert reached
    assert "proof-step-limit: alarm UNKNOWN (" in capfd.readouterr().out


def test_a_failed_pass_that_ends_by_itself_keeps_its_status_through_the_alarm(alarm):
    alarm.runs(_history("KKK"))
    status = proof_step_limit.main(["run", "--step", DISPATCH, "--limit", "20", "--alarm",
                                    "--", sys.executable, "-c", "import sys; sys.exit(1)"])
    assert status == 1
    assert alarm.resolved == ["proof-dispatch-cut:widgets"]


def test_the_notice_keys_and_their_console_kind():
    for prefix in ("proof-dispatch-cut", "proof-overdue-cut"):
        key = proof_step_limit.notice_key(prefix, "agent-bureau")
        assert key == f"{prefix}:agent-bureau"
        assert pipeline_notice.KEY_PATTERN.match(key)


# ── the overdue alarm: the `alarm` subcommand ───────────────────────────────


def _overdue_alarm(alarm: Alarm, *, log: bool = True, cut: bool = True,
                   key_prefix: str = "proof-overdue-cut") -> int:
    if log:
        lines = ["proof-overdue: PROOF_DISPATCH_LIVE is true — live; PT day 2026-11-03",
                 "proof-overdue: DRE-8632 · reading"]
        if cut:
            lines.append('proof-step-limit: cut step="Proof overdue / sweep" limit=120s')
            lines.append('proof-step-limit: cut step="Proof overdue / act" limit=0s')
        alarm.log.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return proof_step_limit.main(["alarm", "--key-prefix", key_prefix, "--step", OVERDUE,
                                  "--budget", "120", "--log", str(alarm.log)])


def test_the_overdue_alarm_raises_its_own_key_in_its_own_words(alarm, capfd):
    alarm.runs(_history(EIGHT_OF_TWELVE, cut=130, clean=88), step=OVERDUE)
    assert _overdue_alarm(alarm) == 0
    captured = capfd.readouterr()
    assert len(alarm.raised) == 1, captured.out
    raised = alarm.raised[0]
    assert raised["notice"] == "proof-overdue-cut:widgets"
    assert raised["severity"] == "WARN"
    assert raised["title"] == ("widgets's overdue-proof pass ran out of time on 8 of the last "
                               "12 sweeps")
    body = raised["body"]
    assert body.splitlines()[0].startswith(
        "`Proof overdue` ran out its 120 s budget on 8 of the last 12 full widgets sweeps")
    for run_id in [RUN_ID, *_ids(EIGHT_OF_TWELVE, "C")]:
        assert f"/actions/runs/{run_id}" in body
    for run_id in _ids(EIGHT_OF_TWELVE, "K"):
        assert f"/actions/runs/{run_id}" not in body
    assert ("A pass that runs out of time posts no overdue comment for the cards it did not "
            "reach and no daily note, and the act after it is cut short or never started; "
            "each run's step summary names the card the sweep was reading.") in body
    assert "This alert resolves when three overdue passes in a row end by themselves." in body
    assert "proof-step-limit: overdue cut on 8 of the last 12 full passes" in captured.out
    for text in (captured.out, captured.err, raised["title"], body):
        assert "dispatch" not in text.lower(), text


def test_a_past_overdue_pass_under_its_budget_is_not_cut(alarm):
    # 119 s is under the 120 s budget: 1 cut (this pass) of 12.
    alarm.runs(_history("K" * 11, clean=119), step=OVERDUE)
    _overdue_alarm(alarm)
    assert alarm.raised == []


def test_the_overdue_alarm_reads_the_overdue_step_not_the_dispatch(alarm):
    # The dispatch step cut on every pass, the overdue step on none.
    alarm.runs(_history("K" * 11, clean=88), step=OVERDUE)
    for run_id, _ in _history("K" * 11):
        view = json.loads((alarm.dir / f"view-{run_id}.json").read_text())
        for step in view["jobs"][0]["steps"]:
            if step["name"] == DISPATCH:
                step.update(_step(DISPATCH, 300))
        (alarm.dir / f"view-{run_id}.json").write_text(json.dumps(view))
    _overdue_alarm(alarm)
    assert alarm.raised == []


def test_a_clean_overdue_log_after_two_clean_passes_resolves(alarm, capfd):
    alarm.runs(_history("KK", clean=88), step=OVERDUE)
    assert _overdue_alarm(alarm, cut=False) == 0
    assert alarm.resolved == ["proof-overdue-cut:widgets"]
    assert alarm.raised == []
    out = capfd.readouterr().out
    assert "proof-step-limit: overdue ended by itself on 3 full passes in a row" in out
    assert "dispatch" not in out.lower()


def test_no_overdue_log_reads_and_raises_nothing(alarm, capfd):
    alarm.runs(_history(EIGHT_OF_TWELVE, cut=130), step=OVERDUE)
    assert _overdue_alarm(alarm, log=False) == 0
    assert alarm.calls() == []
    assert alarm.raised == [] and alarm.resolved == []


def test_the_key_prefix_is_one_of_the_two(alarm):
    alarm.runs(_history("KK"), step=OVERDUE)
    with pytest.raises(SystemExit) as refused:
        _overdue_alarm(alarm, key_prefix="read-fallback")
    assert refused.value.code == 2
    assert alarm.calls() == []


def test_the_dispatch_alarm_says_its_clean_run_in_its_words(alarm, capfd):
    alarm.runs(_history("KK"))
    _clean_dispatch()
    assert "proof-step-limit: dispatch ended by itself on 3 full passes in a row" in \
        capfd.readouterr().out


# ── the card a cut pass was reading ─────────────────────────────────────────


def test_a_reading_line_printed_before_a_cut_comes_before_the_cut_line():
    child = ("import time; print('proof-dispatch: DRE-8638 — reading', flush=True); "
             "time.sleep(30)")
    done, _ = _run("run", "--step", DISPATCH, "--limit", "2", "--", sys.executable, "-c",
                   child)
    assert done.returncode == 0, done.stdout + done.stderr
    lines = done.stdout.splitlines()
    reading = lines.index("proof-dispatch: DRE-8638 — reading")
    cut = lines.index(f'proof-step-limit: cut step="{DISPATCH}" limit=2s')
    assert reading < cut


# --------------------------------------------------------------------------- #
# reconcile.yml                                                                #
# --------------------------------------------------------------------------- #


def _job() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["sweep"]


def _step_named(name: str) -> dict:
    found = [s for s in _job()["steps"] if s.get("name") == name]
    assert len(found) == 1, name
    return found[0]


def _limited(run: str) -> list[list[str]]:
    """Each `proof_step_limit.py run …` command in a step's script, as argv,
    up to its redirection."""
    commands = []
    for line in run.splitlines():
        if "proof_step_limit.py" not in line:
            continue
        commands.append(shlex.split(line.split("2>&1")[0]))
    return commands


def _flag(argv: list[str], name: str) -> str | None:
    head = argv[:argv.index("--")] if "--" in argv else argv
    return head[head.index(name) + 1] if name in head else None


def _child(argv: list[str]) -> list[str]:
    return argv[argv.index("--") + 1:]


def test_dispatch_proof_runs_runs_its_script_at_80_s_with_the_alarm():
    commands = _limited(_step_named(DISPATCH)["run"])
    assert len(commands) == 1
    argv = commands[0]
    assert argv[:3] == ["python3", ".bureau-pipeline/scripts/proof_step_limit.py", "run"]
    assert _flag(argv, "--step") == DISPATCH
    assert _flag(argv, "--limit") == "80"
    assert "--alarm" in argv[:argv.index("--")]
    assert _child(argv) == ["python3", ".bureau-pipeline/scripts/proof_dispatch.py"]


def test_close_proof_records_runs_its_script_at_30_s():
    commands = _limited(_step_named(CLOSE)["run"])
    assert len(commands) == 1
    argv = commands[0]
    assert _flag(argv, "--step") == CLOSE
    assert _flag(argv, "--limit") == "30"
    assert "--alarm" not in argv[:argv.index("--")]
    assert _child(argv) == ["python3", ".bureau-pipeline/scripts/proof_record_pr.py",
                            "sweep", "--repo", "$REPO"]


def test_proof_overdue_shares_one_120_s_budget_between_its_two_commands():
    run = _step_named(OVERDUE)["run"]
    budgets = re.findall(r"^\s*UNTIL=\$\(\( \$\(date \+%s\) \+ (\d+) \)\)\s*$", run, re.M)
    assert budgets == ["120"]
    commands = _limited(run)
    assert [_child(c)[:2] for c in commands] == [
        ["python3", ".bureau-pipeline/scripts/proof_overdue_sweep.py"],
        ["python3", ".bureau-pipeline/scripts/proof_overdue_act.py"]]
    for argv in commands:
        assert _flag(argv, "--until") == "$UNTIL"
        assert _flag(argv, "--limit") is None
    # The budget is set once, before the first command spends any of it.
    assert run.index("UNTIL=") < run.index("proof_step_limit.py")


def test_every_proof_command_in_the_three_steps_runs_through_the_limit():
    for name in (DISPATCH, CLOSE, OVERDUE):
        run = _step_named(name)["run"]
        bare = [line for line in run.splitlines()
                if re.search(r"python3 \S*scripts/proof_\w+\.py", line)
                and "proof_step_limit.py" not in line]
        assert bare == [], (name, bare)


def test_the_three_steps_carry_no_timeout_of_their_own():
    for name in (DISPATCH, CLOSE, OVERDUE):
        assert "timeout-minutes" not in _step_named(name), name


def _limit_seconds() -> int:
    total = 0
    for name in (DISPATCH, CLOSE):
        total += int(_flag(_limited(_step_named(name)["run"])[0], "--limit"))
    total += int(re.search(r"UNTIL=\$\(\( \$\(date \+%s\) \+ (\d+) \)\)",
                           _step_named(OVERDUE)["run"]).group(1))
    return total


def test_the_limits_and_the_observed_rest_fit_inside_the_jobs_limit():
    limits = _limit_seconds()
    assert limits == 230
    grace = 3 * proof_step_limit.KILL_GRACE
    assert grace == 15
    alarm = proof_step_limit.ALARM_TIMEOUT
    observed = OBSERVED_BEFORE_SWEEP + OBSERVED_SWEEP + OBSERVED_AFTER
    assert observed == 315
    # Two alarms in the job since DRE-9470: the dispatch's, inside its step,
    # and the overdue step's, in a step of its own.
    assert limits + grace + 2 * alarm + observed <= _job()["timeout-minutes"] * 60
    assert _job()["timeout-minutes"] == 10
    assert alarm <= 20


def test_every_step_after_the_sweep_runs_when_an_earlier_one_failed():
    steps = _job()["steps"]
    names = [s.get("name") for s in steps]
    after = steps[names.index("Sweep") + 1:]
    assert after, "nothing runs after the Sweep step"
    for step in after:
        condition = step.get("if") or ""
        assert "!cancelled()" in condition or "always()" in condition, step.get("name")


def _comment_above(name: str) -> str:
    """The comment block right above `- name: <name>` in the raw workflow."""
    lines = WORKFLOW.read_text(encoding="utf-8").splitlines()
    at = next(i for i, line in enumerate(lines) if line.strip() == f"- name: {name}")
    block = []
    for line in reversed(lines[:at]):
        if not line.strip().startswith("#"):
            break
        block.append(line.strip().lstrip("#").strip())
    return " ".join(reversed(block))


@pytest.mark.parametrize("name,limit", [(DISPATCH, "80 s"), (CLOSE, "30 s"),
                                        (OVERDUE, "120 s"), (ALARM_STEP, "120 s")])
def test_the_comment_above_each_step_gives_its_limit_and_names_the_card(name, limit):
    comment = _comment_above(name)
    assert "DRE-9101" in comment, comment
    assert limit in comment, comment


def test_the_comment_above_the_dispatch_gives_the_window_rule():
    comment = _comment_above(DISPATCH)
    assert "three before it were all cut" not in comment, comment
    assert "8 of the last 12" in comment, comment
    assert "three dispatch passes in a row" in comment, comment


def test_the_summaries_lift_the_limit_lines():
    for name in (DISPATCH, CLOSE, OVERDUE, ALARM_STEP):
        grep = next(line for line in _step_named(name)["run"].splitlines()
                    if line.strip().startswith("SUMMARY="))
        assert "proof-step-limit:" in grep, name


def test_no_command_in_proof_overdue_or_the_record_close_has_the_alarm():
    for name in (OVERDUE, CLOSE):
        for argv in _limited(_step_named(name)["run"]):
            assert "--alarm" not in argv, (name, argv)


def test_proof_overdues_budget_and_its_two_commands_are_unchanged():
    run = _step_named(OVERDUE)["run"]
    assert run.count("UNTIL=$(( $(date +%s) + 120 ))") == 1
    assert [(argv[:3], _flag(argv, "--step"), _flag(argv, "--until"), _child(argv))
            for argv in _limited(run)] == [
        (["python3", ".bureau-pipeline/scripts/proof_step_limit.py", "run"],
         "Proof overdue / sweep", "$UNTIL",
         # DRE-9587: the sweep is handed the same deadline, its own read deadline's base.
         ["python3", ".bureau-pipeline/scripts/proof_overdue_sweep.py", "--repo", "$REPO_SLUG",
          "--until", "$UNTIL"]),
        (["python3", ".bureau-pipeline/scripts/proof_step_limit.py", "run"],
         "Proof overdue / act", "$UNTIL",
         ["python3", ".bureau-pipeline/scripts/proof_overdue_act.py"])]


def _alarm_command() -> list[str]:
    commands = _limited(_step_named(ALARM_STEP)["run"])
    assert len(commands) == 1
    return commands[0]


def test_the_overdue_alarm_step_runs_the_alarm_subcommand():
    argv = _alarm_command()
    assert argv[:3] == ["python3", ".bureau-pipeline/scripts/proof_step_limit.py", "alarm"]
    assert _flag(argv, "--key-prefix") == "proof-overdue-cut"
    assert _flag(argv, "--step") == OVERDUE
    assert _flag(argv, "--log") == "proof-overdue.log"
    assert "proof-overdue.log" in _step_named(OVERDUE)["run"]


def test_the_overdue_alarm_step_follows_the_green_light_reply_after_proof_overdue():
    names = [s.get("name") for s in _job()["steps"]]
    assert names.index(ALARM_STEP) > names.index(OVERDUE)
    assert names.index(ALARM_STEP) == names.index(REPLY) + 1
    # tests/test_green_light_reply.py's pin still holds.
    assert names.index(REPLY) == names.index(OVERDUE) + 1


def test_the_overdue_alarm_step_runs_under_the_proof_steps_gate():
    for name in (DISPATCH, CLOSE, OVERDUE):
        assert _step_named(ALARM_STEP)["if"] == _step_named(name)["if"]


def test_the_overdue_alarm_step_carries_the_dispatch_alarms_environment():
    env, dispatch = _step_named(ALARM_STEP)["env"], _step_named(DISPATCH)["env"]
    for name in ("GH_READ_TOKEN", "REPO", "BUREAU_READ_URL", "BUREAU_READ_AUDIENCE"):
        assert env.get(name) == dispatch[name], name
    run = _step_named(ALARM_STEP)["run"]
    slug = next(line.strip() for line in _step_named(DISPATCH)["run"].splitlines()
                if line.strip().startswith("REPO_SLUG="))
    assert slug in run and "export REPO_SLUG" in run
    assert run.index("export REPO_SLUG") < run.index("proof_step_limit.py")
    # It reads and raises; it writes nothing to GitHub or Linear.
    assert "GH_TOKEN" not in env and "LINEAR_API_KEY" not in env


def test_every_step_the_alarms_read_past_runs_by_is_a_step_of_the_sweep_job():
    names = {s.get("name") for s in _job()["steps"]}
    dispatch = _limited(_step_named(DISPATCH)["run"])[0]
    read_by = [_flag(dispatch, "--step"), _flag(_alarm_command(), "--step")]
    assert read_by == [DISPATCH, OVERDUE]
    for name in read_by:
        assert name in names, name


def test_the_overdue_alarms_budget_is_proof_overdues_budget():
    until = re.search(r"UNTIL=\$\(\( \$\(date \+%s\) \+ (\d+) \)\)",
                      _step_named(OVERDUE)["run"]).group(1)
    assert _flag(_alarm_command(), "--budget") == until == "120"


def test_the_dispatch_and_overdue_summaries_lift_the_last_reading_line_of_a_cut_pass():
    for name, log, reading in ((DISPATCH, "proof-dispatch.log", "proof-dispatch: DRE-"),
                               (OVERDUE, "proof-overdue.log", "proof-overdue: DRE-")):
        run = _step_named(name)["run"]
        lift = [line.strip() for line in run.splitlines() if "reading" in line
                and log in line]
        assert lift, name
        assert any("tail -n 1" in line for line in lift), (name, lift)
        assert f"'^proof-step-limit: cut' {log}" in run, name


# --------------------------------------------------------------------------- #
# each line written when it is printed (DRE-9238)                              #
# --------------------------------------------------------------------------- #


def test_the_three_proof_steps_write_python_output_unbuffered():
    """Behind `| tee`, Python buffers stdout, so a line reached the log only at
    the next flushed `read-door:` line, a full buffer or exit — and a cut pass
    lost what was still buffered (DRE-9101)."""
    for name in (DISPATCH, CLOSE, OVERDUE):
        assert _step_named(name)["env"].get("PYTHONUNBUFFERED") == "1", name


def test_no_other_step_sets_pythonunbuffered():
    doc = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    setting = []
    for job_id, job in doc["jobs"].items():
        assert "PYTHONUNBUFFERED" not in (job.get("env") or {}), job_id
        for step in job.get("steps") or ():
            if "PYTHONUNBUFFERED" in (step.get("env") or {}):
                setting.append(step.get("name"))
    assert sorted(setting) == sorted([DISPATCH, CLOSE, OVERDUE])


PRINTED = "proof-dispatch: printed before the wait"


def _cut_stand_in(tmp_path, unbuffered: bool) -> str:
    """A stand-in for `Dispatch proof runs`' command, run the way the step runs
    it — through the real limiter, behind `2>&1 | tee` — that prints a line,
    flushes nothing and sleeps past a 2 s limit. The log it leaves."""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONUNBUFFERED"}
    if unbuffered:
        env["PYTHONUNBUFFERED"] = _step_named(DISPATCH)["env"]["PYTHONUNBUFFERED"]
    stand_in = f"import time; print({PRINTED!r}); time.sleep(30)"
    command = " ".join(shlex.quote(a) for a in (
        sys.executable, str(SCRIPT), "run", "--step", DISPATCH, "--limit", "2", "--",
        sys.executable, "-c", stand_in))
    done = subprocess.run(["bash", "-c", f"set -o pipefail; {command} 2>&1 | tee out.log"],
                          cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stdout + done.stderr
    log = (tmp_path / "out.log").read_text()
    assert f'proof-step-limit: cut step="{DISPATCH}" limit=2s' in log
    return log


def test_a_line_printed_before_a_cut_is_in_the_log_with_the_steps_env(tmp_path):
    assert PRINTED in _cut_stand_in(tmp_path, unbuffered=True).splitlines()


def test_without_it_the_cut_loses_the_buffered_line(tmp_path):
    """The control: the same pass with no PYTHONUNBUFFERED loses the line, so
    the test above passes because of the variable."""
    assert PRINTED not in _cut_stand_in(tmp_path, unbuffered=False)
