"""The release train stops retrying a surface whose release keeps failing
(DRE-11343).

DeltaSolv's train failed 24 times in a row, 3:28 PM PT on 2026-12-17 to
2:38 AM PT on 2026-12-18: twenty full attempts that each ran a migration and
ended `UPDATE_ROLLBACK_COMPLETE`, a 21st whose rollback failed and left the
stack in `UPDATE_ROLLBACK_FAILED`, and four refused at `CreateChangeSet`.
Every merge started another attempt at an update that had just failed for a
reason no merge had changed.

What this file pins:

  1. the stop: when the surface's two newest COUNTED release records are both
     failed releases, the surface's own `Release <surface>` job refuses it
     with `repeat-failure` before the surface script runs, and names both
     failed runs and the hand dispatch that re-arms it;
  2. what counts: a failed release (`script-failed`, `no-tag`,
     `tag-not-annotated`, `tag-elsewhere`) or a `released`, phase `release`,
     for this surface — every other record is skipped, the stop's own
     `repeat-failure` among them, and the count is read by code, never by
     the status's state;
  3. what re-arms it: a hand dispatch naming the surface (`dispatched=True`)
     tries once; the train's own wake-up, a `schedule` and a `workflow_run`
     all get the stop;
  4. the read: newest first, page by page, at most `FAILURE_STOP_PAGES`
     pages, and fail-open — a read that fails or finds fewer than two
     releases stops nothing and says so in one line;
  5. the replay of DeltaSolv's 24 runs: the third trigger and every one after
     it is refused before the surface script runs;
  6. the failure line no longer promises a rollback the train cannot know
     will do anything.
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import release_decision  # noqa: E402
import release_train  # noqa: E402

REPO = "DeltaSolv/deltasolv"
SURFACE = "app"
PT = release_train.PT
NOW = datetime(2026, 12, 18, 0, 51, tzinfo=PT)
ROLLBACK = "bash release.sh --surface app --rollback"
DISPATCH = (f"gh workflow run release-train.yml --repo {REPO} "
            f"-f surface={SURFACE}")

#: A surface script that counts its own invocations in `calls`, then fails or
#: cuts the annotated tag at RELEASE_SHA, as `outcome` says.
SCRIPT = """#!/usr/bin/env bash
here="$(cd "$(dirname "$0")/.." && pwd)"
echo "$RELEASE_SHA" >> "$here/../calls"
if [ "$(cat "$here/../outcome")" = "fail" ]; then
  echo "Waiting for changeset to be created.." >&2
  echo "UPDATE_ROLLBACK_COMPLETE" >&2
  exit 1
fi
n=$(git -C "$here" tag -l 'app/v*' | wc -l)
# A minute apart, so `newest_tag`'s creatordate order never ties in a test.
GIT_COMMITTER_DATE="@$((1800000000 + n * 60)) +0000" \
  git -C "$here" tag -a "app/v$((n + 1))" -m "released" "$RELEASE_SHA"
"""


# --------------------------------------------------------------------------
# The caller, the script and the records.
# --------------------------------------------------------------------------

def _git(cwd, *args):
    return subprocess.run(["git", *args], cwd=str(cwd), check=True, text=True,
                          capture_output=True).stdout.strip()


def _caller(tmp_path, *, rollback=ROLLBACK, outcome="fail"):
    """A one-surface caller whose `app` has never been released, so every
    trigger finds it behind."""
    repo = tmp_path / "caller"
    (repo / "infra").mkdir(parents=True)
    (repo / "app").mkdir()
    (repo / ".github" / "bureau").mkdir(parents=True)
    (repo / "app" / "main.txt").write_text("v1\n")
    (repo / "infra" / "release.sh").write_text(SCRIPT)
    (repo / "infra" / "release.sh").chmod(0o755)
    declared = {
        "tag_series": ["app/v*"], "paths": ["app/"],
        "script": "infra/release.sh", "spacing_minutes": 0,
        "window": "always", "auto": True, "identity": "app-release",
        "record": "tag",
    }
    if rollback is not None:
        declared["rollback"] = rollback
    (repo / ".github" / "bureau" / "release.json").write_text(json.dumps(
        {"surfaces": {SURFACE: declared}}, indent=2) + "\n")
    _git(tmp_path, "init", "-q", "-b", "main", str(repo))
    _git(repo, "config", "user.email", "train@example.com")
    _git(repo, "config", "user.name", "Release Train")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "the caller, as it stands")
    _outcome(tmp_path, outcome)
    return repo


def _outcome(tmp_path, outcome):
    (tmp_path / "outcome").write_text(outcome)


def _calls(tmp_path) -> int:
    calls = tmp_path / "calls"
    return len(calls.read_text().splitlines()) if calls.exists() else 0


def _commit(repo, text):
    (repo / "app" / "main.txt").write_text(text)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "a change app is behind on")


def _head(repo):
    return _git(repo, "rev-parse", "HEAD")


def _entry(repo):
    data = release_train.load(repo / ".github" / "bureau" / "release.json")
    return release_train.surfaces(data)[SURFACE]


#: The act the train constructs each code with, for the records below.
ACTS = {
    "script-failed": "refuse", "no-tag": "refuse",
    "tag-not-annotated": "refuse", "tag-elsewhere": "refuse",
    "released": "release", "repeat-failure": "refuse",
    "ci-red": "refuse", "ci-absent": "refuse", "walk-bound": "refuse",
    "unreadable": "refuse", "held": "held", "current": "no-op",
    "spacing": "no-op", "window": "no-op", "ci-pending": "no-op",
    "deferred": "no-op", "rollback-failed": "refuse", "rolled-back": "no-op",
}


def deployment(code, run_id, *, surface=SURFACE, phase="release",
               reason=None):
    """One decision record as `GET /repos/{repo}/deployments` answers it —
    built by `release_decision.record`, so the payload is the real shape."""
    decided = release_train.Decision(ACTS[code], code,
                                     reason or f"the {code} sentence")
    payload = release_decision.record(
        decided, repo=REPO, surface=surface, phase=phase, sha="a" * 40,
        head="b" * 40, deployed=None, now=NOW,
        env={"GITHUB_RUN_ID": str(run_id), "GITHUB_RUN_ATTEMPT": "1",
             "GITHUB_EVENT_NAME": "workflow_run"})
    return {"id": run_id, "environment": release_decision.ENVIRONMENT,
            "task": release_decision.TASK, "payload": payload}


class History:
    """The deployments API over a list kept newest first: `page(n)` answers
    page `n` of 100, and every page asked for is logged."""

    def __init__(self, records=()):
        self.records = list(records)
        self.asked: list[int] = []

    def page(self, n):
        self.asked.append(n)
        return self.records[(n - 1) * 100:n * 100]

    def write(self, decided, run_id):
        """What `release_decision.write` posts, newest first."""
        self.records.insert(0, deployment(decided.code, run_id,
                                          reason=decided.reason))


def _release(repo, history, *, dispatched=False, lines=None, on_decided=None,
             now=NOW):
    printed = lines if lines is not None else []
    return release_train.release(
        _entry(repo), repo=REPO, repo_root=repo, sha=_head(repo), now=now,
        checks=release_train.Checks("green", "green at the SHA"),
        dispatched=dispatched, out=printed.append, on_decided=on_decided,
        decisions=history.page)


def _receipt(lines):
    return [line for line in lines
            if line.startswith(f"{release_train.TAG}: ")
            and not line.startswith(f"{release_train.TAG}: [")][-1]


# --------------------------------------------------------------------------
# 1. The stop.
# --------------------------------------------------------------------------

def test_two_failed_releases_stop_a_workflow_run_before_the_script_runs(
        tmp_path):
    repo = _caller(tmp_path)
    history = History([deployment("script-failed", 50184012345),
                       deployment("script-failed", 50183360710)])
    lines: list[str] = []

    decided = _release(repo, history, lines=lines)

    assert decided.act == release_train.REFUSE
    assert decided.code == "repeat-failure"
    assert _calls(tmp_path) == 0, "the surface script ran"
    assert decided.reason == (
        "app stopped after two failed releases in a row — run 50183360710 "
        "(script-failed) and run 50184012345 (script-failed); a run started "
        "by hand naming this surface tries once: " + DISPATCH)
    assert _receipt(lines) == (
        f"release-train: refuse {REPO} {SURFACE} — {decided.reason}")


def test_any_failed_release_code_counts_toward_the_stop(tmp_path):
    repo = _caller(tmp_path)
    history = History([deployment("tag-elsewhere", 50184012345),
                       deployment("no-tag", 50183360710)])
    decided = _release(repo, history)
    assert decided.code == "repeat-failure"
    assert "run 50183360710 (no-tag)" in decided.reason
    assert "run 50184012345 (tag-elsewhere)" in decided.reason
    for code in ("script-failed", "no-tag", "tag-not-annotated",
                 "tag-elsewhere"):
        assert code in release_train.FAILED_RELEASES


def test_the_stop_is_recorded_as_its_own_decision(tmp_path):
    repo = _caller(tmp_path)
    history = History([deployment("script-failed", 2),
                       deployment("script-failed", 1)])
    recorded = []
    _release(repo, history, on_decided=recorded.append)
    assert [d.code for d in recorded] == ["repeat-failure"]


# --------------------------------------------------------------------------
# 2. What re-arms it: a person's run naming the surface.
# --------------------------------------------------------------------------

def test_a_hand_dispatch_naming_the_surface_runs_the_script_once(tmp_path):
    repo = _caller(tmp_path)
    history = History([deployment("script-failed", 50184012345),
                       deployment("script-failed", 50183360710)])

    decided = _release(repo, history, dispatched=True)

    assert _calls(tmp_path) == 1
    assert decided.code == "script-failed"


def test_a_hand_run_that_fails_leaves_the_surface_stopped(tmp_path):
    repo = _caller(tmp_path)
    history = History([deployment("script-failed", 50184012345),
                       deployment("script-failed", 50183360710)])
    hand = _release(repo, history, dispatched=True)
    history.write(hand, 50300000001)

    after = _release(repo, history)

    assert _calls(tmp_path) == 1, "only the hand run ran the script"
    assert after.code == "repeat-failure"
    # The newest two failed releases: the hand run and the one before it.
    assert "run 50184012345 (script-failed)" in after.reason
    assert "run 50300000001 (script-failed)" in after.reason
    assert "50183360710" not in after.reason


def test_a_hand_run_that_releases_clears_the_stop_for_the_next_workflow_run(
        tmp_path):
    repo = _caller(tmp_path, outcome="ok")
    history = History([deployment("script-failed", 50184012345),
                       deployment("script-failed", 50183360710)])
    hand = _release(repo, history, dispatched=True)
    assert hand.code == "released", hand
    history.write(hand, 50300000001)

    # A new merge the surface is behind on, then an unattended run.
    _commit(repo, "v2\n")
    after = _release(repo, history)

    assert after.code == "released", after
    assert _calls(tmp_path) == 2


# --------------------------------------------------------------------------
# 3. The train's own runs all get the stop (the CLI, as the workflow calls it).
# --------------------------------------------------------------------------

def _cli(repo, monkeypatch, history, *, event, dispatched=False):
    monkeypatch.delenv(release_train.ENV_HOLD, raising=False)
    monkeypatch.setenv("GITHUB_EVENT_NAME", event)
    monkeypatch.setenv("GITHUB_RUN_ID", "50300000002")
    monkeypatch.delenv("GITHUB_SHA", raising=False)
    monkeypatch.setattr(release_train, "_now", lambda: NOW)
    monkeypatch.setattr(release_train, "fetch_checks",
                        lambda _repo, _sha: release_train.Checks("green", "ok"))
    asked = []

    def page(repo_slug, n):
        asked.append((repo_slug, n))
        return history.page(n)

    monkeypatch.setattr(release_train, "fetch_decision_page", page)
    posted = []
    monkeypatch.setattr(release_decision, "gh",
                        lambda path, body: posted.append((path, body))
                        or {"id": 7})
    argv = ["--repo", REPO, "--repo-root", str(repo),
            "--file", str(repo / ".github" / "bureau" / "release.json"),
            "release", "--sha", _head(repo), "--surface", SURFACE]
    if dispatched:
        argv.append("--dispatched")
    code = release_train.main(argv)
    return code, asked, [body["payload"] for path, body in posted
                         if path.endswith("/deployments")]


@pytest.mark.parametrize("event", ("workflow_run", "workflow_dispatch",
                                   "schedule"))
def test_the_trains_own_runs_are_refused(tmp_path, monkeypatch, capsys, event):
    """A `workflow_run`, the train's own wake-up (a `workflow_dispatch` with
    `not_before` and no `surface`, so no `--dispatched`) and a `schedule` all
    read the stop."""
    repo = _caller(tmp_path)
    history = History([deployment("script-failed", 50184012345),
                       deployment("script-failed", 50183360710)])

    code, asked, records = _cli(repo, monkeypatch, history, event=event)

    assert code == 1
    assert _calls(tmp_path) == 0
    assert asked and asked[0] == (REPO, 1)
    assert [r["code"] for r in records] == ["repeat-failure"]
    assert records[0]["hand_act"] == DISPATCH
    assert f"release-train: refuse {REPO} {SURFACE} — app stopped after two " \
           "failed releases in a row" in capsys.readouterr().out


def test_the_cli_hand_dispatch_skips_the_stop(tmp_path, monkeypatch):
    repo = _caller(tmp_path)
    history = History([deployment("script-failed", 50184012345),
                       deployment("script-failed", 50183360710)])
    code, asked, records = _cli(repo, monkeypatch, history,
                                event="workflow_dispatch", dispatched=True)
    assert code == 1
    assert _calls(tmp_path) == 1
    assert [r["code"] for r in records] == ["script-failed"]


def test_only_the_surface_input_sets_dispatched_in_the_release_job():
    """The wake-up dispatches with `not_before` and no `surface`; the job
    passes `--dispatched` from the `surface` input alone."""
    text = (ROOT / ".github" / "workflows" / "release-train.yml").read_text()
    assert "DISPATCHED: ${{ inputs.surface }}" in text
    assert 'if [ -n "$DISPATCHED" ]; then args+=(--dispatched); fi' in text


# --------------------------------------------------------------------------
# 4. What counts, and what is skipped.
# --------------------------------------------------------------------------

@pytest.mark.parametrize("newest_first", (
    ("released", "script-failed"),
    ("script-failed", "released"),
    ("released", "script-failed", "script-failed"),
    ("script-failed", "released", "script-failed"),
))
def test_a_success_among_the_two_newest_stops_nothing(tmp_path, newest_first):
    repo = _caller(tmp_path)
    history = History([deployment(code, 100 + i)
                       for i, code in enumerate(newest_first)])
    decided = _release(repo, history)
    assert decided.code == "script-failed"
    assert _calls(tmp_path) == 1


@pytest.mark.parametrize("between", (
    ("current", "spacing", "ci-pending"),
    ("ci-red",),
    ("held",),
    ("current", "ci-red", "held", "window", "deferred", "ci-absent",
     "walk-bound", "unreadable", "rollback-failed", "rolled-back"),
))
def test_skipped_records_do_not_reset_the_count(tmp_path, between):
    repo = _caller(tmp_path)
    records = [deployment("script-failed", 50184012345)]
    records += [deployment(code, 900 + i) for i, code in enumerate(between)]
    records += [deployment("script-failed", 50183360710)]
    decided = _release(repo, History(records))
    assert decided.code == "repeat-failure"
    assert _calls(tmp_path) == 0


@pytest.mark.parametrize("newest_first", (
    ("ci-red", "ci-red"),
    ("current", "spacing"),
    ("script-failed", "ci-red"),
    ("ci-red", "script-failed"),
    ("script-failed",),
    (),
))
def test_what_is_not_two_failed_releases_stops_nothing(tmp_path, newest_first):
    """Every `refuse` is a `failure` state, so a count by state would halt
    a product on two red CI runs. The count is by code."""
    repo = _caller(tmp_path)
    history = History([deployment(code, 100 + i)
                       for i, code in enumerate(newest_first)])
    decided = _release(repo, history)
    assert decided.code == "script-failed"
    assert _calls(tmp_path) == 1


def test_other_surfaces_and_the_plan_phase_are_not_counted(tmp_path):
    repo = _caller(tmp_path)
    history = History([
        deployment("script-failed", 1, surface="api"),
        deployment("script-failed", 2, phase="plan"),
        deployment("script-failed", 3),
        deployment("script-failed", 4, surface="api"),
    ])
    decided = _release(repo, history)
    assert decided.code == "script-failed"
    assert _calls(tmp_path) == 1


def test_the_stops_own_refusals_are_skipped(tmp_path):
    repo = _caller(tmp_path)
    records = [deployment("repeat-failure", 50300000000 + i) for i in range(10)]
    records += [deployment("script-failed", 50184012345),
                deployment("script-failed", 50183360710)]
    decided = _release(repo, History(records))
    assert decided.code == "repeat-failure"
    assert "run 50183360710 (script-failed)" in decided.reason
    assert "run 50184012345 (script-failed)" in decided.reason
    assert "503000000" not in decided.reason


def test_a_record_without_a_readable_payload_is_skipped(tmp_path):
    repo = _caller(tmp_path)
    as_text = deployment("script-failed", 50183360710)
    as_text["payload"] = json.dumps(as_text["payload"])
    history = History([deployment("script-failed", 50184012345),
                       {"id": 1, "payload": None}, {"id": 2}, "nonsense",
                       as_text])
    decided = _release(repo, history)
    # A payload GitHub hands back as a JSON string still counts.
    assert decided.code == "repeat-failure"
    assert "run 50183360710 (script-failed)" in decided.reason


# --------------------------------------------------------------------------
# 5. The read: bounded, and fail-open.
# --------------------------------------------------------------------------

def test_a_read_that_fails_stops_nothing_and_says_so(tmp_path):
    repo = _caller(tmp_path)

    def refused(_n):
        raise RuntimeError("HTTP 403: Resource not accessible by integration")

    lines: list[str] = []
    decided = release_train.release(
        _entry(repo), repo=REPO, repo_root=repo, sha=_head(repo), now=NOW,
        checks=release_train.Checks("green", "ok"), out=lines.append,
        decisions=refused)

    assert decided.code == "script-failed"
    assert _calls(tmp_path) == 1
    said = [line for line in lines if "failure stop" in line]
    assert len(said) == 1, lines
    assert said[0].startswith(f"{release_train.TAG}: [{SURFACE}] ")
    assert "could not be read" in said[0]
    assert "HTTP 403" in said[0]


def test_the_read_stops_at_the_page_bound(tmp_path):
    assert release_train.FAILURE_STOP_PAGES == 3
    repo = _caller(tmp_path)
    records = [deployment("current", 1000 + i) for i in range(300)]
    records += [deployment("script-failed", 50184012345),
                deployment("script-failed", 50183360710)]
    history = History(records)
    lines: list[str] = []

    decided = _release(repo, history, lines=lines)

    assert decided.code == "script-failed"
    assert _calls(tmp_path) == 1
    assert history.asked == [1, 2, 3]
    said = [line for line in lines if "failure stop" in line]
    assert len(said) == 1, lines
    assert "read 300 decisions" in said[0]
    assert "fewer than two releases of app" in said[0]


def test_the_read_stops_as_soon_as_two_releases_are_found(tmp_path):
    repo = _caller(tmp_path)
    records = [deployment("current", 1000 + i) for i in range(150)]
    records += [deployment("script-failed", 2), deployment("script-failed", 1)]
    records += [deployment("current", 3000 + i) for i in range(300)]
    history = History(records)
    decided = _release(repo, history)
    assert decided.code == "repeat-failure"
    assert history.asked == [1, 2]


def test_a_short_history_ends_the_read_without_another_page(tmp_path):
    repo = _caller(tmp_path)
    history = History([deployment("script-failed", 1)])
    _release(repo, history)
    assert history.asked == [1]


def test_a_dispatched_run_reads_nothing(tmp_path):
    repo = _caller(tmp_path)
    history = History([deployment("script-failed", 2),
                       deployment("script-failed", 1)])
    _release(repo, history, dispatched=True)
    assert history.asked == []


def test_a_surface_that_would_not_release_reads_nothing(tmp_path):
    repo = _caller(tmp_path)
    _git(repo, "tag", "-a", "app/v1", "-m", "released")
    history = History([deployment("script-failed", 2),
                       deployment("script-failed", 1)])
    decided = _release(repo, history)
    assert decided.code == "current"
    assert history.asked == []


def test_the_page_reader_asks_the_decision_deployments_newest_first(
        monkeypatch):
    seen = []

    class Done:
        returncode = 0
        stdout = json.dumps([deployment("released", 1)])
        stderr = ""

    def run(argv, **kwargs):
        seen.append(argv)
        return Done()

    monkeypatch.setattr(release_train.subprocess, "run", run)
    got = release_train.fetch_decision_page(REPO, 2)
    assert got[0]["payload"]["code"] == "released"
    assert seen[0][:2] == ["gh", "api"]
    assert (f"repos/{REPO}/deployments?environment=release-train"
            "&task=release-train-decision&per_page=100&page=2") in seen[0]


def test_the_page_reader_raises_on_a_refusal(monkeypatch):
    class Refused:
        returncode = 1
        stdout = ""
        stderr = "HTTP 404: Not Found"

    monkeypatch.setattr(release_train.subprocess, "run",
                        lambda argv, **kw: Refused())
    with pytest.raises(RuntimeError, match="HTTP 404"):
        release_train.fetch_decision_page(REPO, 1)


# --------------------------------------------------------------------------
# 6. DeltaSolv's 24 runs, replayed.
# --------------------------------------------------------------------------

#: The 24 runs, 3:28 PM PT on 2026-12-17 to 2:38 AM PT on 2026-12-18. The
#: card names the first, the 20th, the 21st (12:51 AM PT) and the times of the
#: first and last; the ids between are made up, in order.
FIRST = datetime(2026, 12, 17, 15, 28, tzinfo=PT)
LAST = datetime(2026, 12, 18, 2, 38, tzinfo=PT)
RUN_21 = (50260566898, datetime(2026, 12, 18, 0, 51, tzinfo=PT))


def _deltasolv_runs():
    runs = []
    for i in range(20):
        run_id = 50183360710 + i * (50250482194 - 50183360710) // 19
        at = FIRST + timedelta(minutes=i * 30)
        runs.append((run_id, at))
    runs.append(RUN_21)
    # The card's "first 20 … the 21st … the last four" adds up to 25; 24 runs
    # end at 2:38 AM PT, so three follow the 21st and the last is at LAST.
    for i in range(2):
        runs.append((50262000000 + i * 1000000,
                     RUN_21[1] + timedelta(minutes=35 * (i + 1))))
    runs.append((50266000000, LAST))
    return runs


def test_deltasolvs_24_runs_replayed_stop_at_the_third(tmp_path):
    runs = _deltasolv_runs()
    assert len(runs) == 24
    assert runs[0] == (50183360710, FIRST)
    assert runs[19][0] == 50250482194
    assert runs[-1][1] == LAST
    repo = _caller(tmp_path)
    history = History()
    decided = {}

    for n, (run_id, at) in enumerate(runs, start=1):
        _commit(repo, f"merge {n}\n")
        decision = _release(
            repo, history, now=at,
            on_decided=lambda d, run_id=run_id: history.write(d, run_id))
        decided[run_id] = (decision.code, _calls(tmp_path))

    codes = [decided[run_id][0] for run_id, _ in runs]
    assert codes[:2] == ["script-failed", "script-failed"]
    assert codes[2:] == ["repeat-failure"] * 22
    # Two updates were attempted, never a third — so the run of 12:51 AM PT
    # on 2026-12-18 never executed an update.
    assert _calls(tmp_path) == 2
    assert decided[RUN_21[0]] == ("repeat-failure", 2)
    # Every stop still names the first two failed runs, never its own.
    newest = history.records[0]["payload"]
    assert newest["code"] == "repeat-failure"
    assert f"run {runs[0][0]} (script-failed)" in newest["reason"]
    assert f"run {runs[1][0]} (script-failed)" in newest["reason"]


# --------------------------------------------------------------------------
# 7. The failure line states only what the train knows.
# --------------------------------------------------------------------------

def test_the_failure_line_states_the_rollback_only_conditionally(tmp_path):
    repo = _caller(tmp_path)
    lines: list[str] = []
    decided = _release(repo, History(), lines=lines)
    assert decided.code == "script-failed"
    assert decided.reason == (
        "infra/release.sh exited 1 — the surface is not released and no tag "
        "was cut; if the release left it changed, its rollback is "
        f"`{ROLLBACK}` — the script's last lines above say what state it left")
    assert "and the rollback is" not in decided.reason
    receipt = _receipt(lines)
    # The shape the console's release-train monitor reads as failed.
    assert receipt.startswith(f"release-train: refuse {REPO} {SURFACE} — ")
    assert "and the rollback is" not in receipt


def test_the_failure_line_without_a_declared_rollback_says_so(tmp_path):
    repo = _caller(tmp_path, rollback=None)
    lines: list[str] = []
    decided = _release(repo, History(), lines=lines)
    assert decided.reason == (
        "infra/release.sh exited 1 — the surface is not released and no tag "
        "was cut; the surface declares no rollback — the script's last lines "
        "above say what state it left")
    assert "None" not in decided.reason
    assert _receipt(lines).startswith(
        f"release-train: refuse {REPO} {SURFACE} — ")
