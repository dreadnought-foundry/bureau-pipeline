"""The release train rolls ONE surface back, by hand, and never past the brake
(DRE-10627, epic DRE-10224).

Until this card the train only ever released forward: a surface's `rollback`
was a command written out for a person, and nothing ran it. The CEO's
decision on the epic is that he ships OR rolls back one surface by starting
the release train for that surface, and that the train never ignores the
release brake. This file is the train's half:

  * a dispatch naming `surface` AND `rollback_to` plans a rollback of that one
    surface — refused under either brake, refused for a target that is not an
    older tag of the surface's series, refused for a surface that declares no
    `rollback_script`, and held by nothing else (not the spacing, the window,
    `auto`, or green-at-SHA: a rollback cuts no tag and releases nothing new);
  * the surface job runs `rollback_script` with `VERSION=<rollback_to>`, cuts
    no tag, and records one decision — `no-op`/`rolled-back` when the script
    exits 0, `refuse`/`rollback-failed` quoting the script's own `STOP:` line
    when it does not; the train never overrides that refusal;
  * `rollback_to` with no `surface` decides no surface, so it records nothing
    and fails the plan naming both inputs;
  * the step that runs the script holds the job's `GH_TOKEN`, which is what
    the script writes its own rollback deployment with, and no step of the
    reusable sets `ALLOW_SCHEMA_DRIFT`.

Run: python3 -m pytest tests/test_release_train_rollback.py -v
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import release_decision  # noqa: E402
import release_train  # noqa: E402

WORKFLOW = ROOT / ".github" / "workflows" / "release-train.yml"
STANDARD = ROOT / "standards" / "release-train.md"
TRAIN_DOC = ROOT / "docs" / "release-train.md"
DECISION_DOC = ROOT / "docs" / "release-decision.md"
REPO = "dreadnought-foundry/demo"
DEPLOYMENT_ID = 10627

ROLLBACK = "make rollback-demo VERSION=<tag>"
OLDER, NEWEST = "demo/v1", "demo/v2"

#: The clock every test reads: nine minutes after the newest tag, so a
#: release would be held by the 30-minute spacing, and outside the surface's
#: window, so an unattended release would be held by that too.
NOW = datetime(2026, 12, 15, 10, 0, tzinfo=release_train.PT)


# --------------------------------------------------------------------------
# The fixtures: a real caller repository, and a fake `gh` on PATH.
# --------------------------------------------------------------------------

def _git(repo, *args, env=None):
    return subprocess.run(["git", "-C", str(repo), *args], check=True,
                          capture_output=True, text=True,
                          env={**os.environ, **(env or {})}).stdout.strip()


def _head(repo):
    return _git(repo, "rev-parse", "HEAD")


RELEASE_SCRIPT = """#!/usr/bin/env bash
set -euo pipefail
echo "releasing at $RELEASE_SHA"
touch {marker}
git tag -a "demo/v3" -m "demo release of $RELEASE_SHA" "$RELEASE_SHA"
"""

#: Records what it was handed: VERSION, whether ALLOW_SCHEMA_DRIFT reached
#: it, and its arguments — then says what it did, as the console's does.
ROLLBACK_SCRIPT = """#!/usr/bin/env bash
set -euo pipefail
printf 'VERSION=%s\\n' "$VERSION" >> {log}
printf 'ALLOW_SCHEMA_DRIFT=%s\\n' "${{ALLOW_SCHEMA_DRIFT-unset}}" >> {log}
printf 'ARGS=%s\\n' "$*" >> {log}
echo "demo now runs $VERSION"
"""

#: The console's refusal shape: a line before it, the `STOP:` on stderr, a
#: second `STOP:` after it that must NOT be the one quoted.
STOP_LINE = ("STOP: a database migration shipped in the versions being rolled "
             "off (demo/v2) — settle it, then re-run with ALLOW_SCHEMA_DRIFT=1")
REFUSING_SCRIPT = """#!/usr/bin/env bash
printf 'VERSION=%s\\n' "$VERSION" >> {log}
echo "reading the versions between $VERSION and demo/v2"
echo "@STOP@" >&2
echo "STOP: a second stop that is not the first"
exit 1
""".replace("@STOP@", STOP_LINE)

SILENT_FAILING_SCRIPT = """#!/usr/bin/env bash
printf 'VERSION=%s\\n' "$VERSION" >> {log}
echo "the load balancer did not answer" >&2
exit 2
"""


def _caller(tmp_path, *, rollback_script=ROLLBACK_SCRIPT, declare=True):
    """One surface, `demo`, at two tags: `demo/v1` (older) and `demo/v2`
    (newest, nine minutes before `NOW`), with the head ON `demo/v2` — so a
    release reads current. Spacing 30, a window `NOW` is outside, `auto`
    false: every hold a release meets, and none of them a rollback's."""
    repo = tmp_path / "caller"
    (repo / "infra").mkdir(parents=True)
    (repo / "demo").mkdir()
    (repo / ".github" / "bureau").mkdir(parents=True)
    log = tmp_path / "rollback.log"
    marker = tmp_path / "release-script-ran"
    (repo / "infra" / "release-demo.sh").write_text(
        RELEASE_SCRIPT.format(marker=marker))
    (repo / "infra" / "rollback-demo.sh").write_text(
        rollback_script.format(log=log))
    surface = {
        "tag_series": ["demo/v*"],
        "paths": ["demo/"],
        "script": "infra/release-demo.sh",
        "rollback": ROLLBACK,
        "spacing_minutes": 30,
        "window": "03:00-03:05 PT",
        "auto": False,
        "identity": "demo-release",
        "record": "tag",
    }
    if declare:
        surface["rollback_script"] = "infra/rollback-demo.sh"
    (repo / ".github" / "bureau" / "release.json").write_text(
        json.dumps({"surfaces": {"demo": surface}}, indent=2) + "\n")
    (repo / "demo" / "app.txt").write_text("v1\n")
    _git(tmp_path, "init", "-q", "-b", "main", str(repo))
    _git(repo, "config", "user.email", "train@example.com")
    _git(repo, "config", "user.name", "Release Train")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "demo v1")
    _git(repo, "tag", "-a", OLDER, "-m", "released",
         env={"GIT_COMMITTER_DATE": "2026-12-14T10:00:00-08:00"})
    # A tag of ANOTHER series, older than the newest: never a demo target.
    _git(repo, "tag", "-a", "other/v1", "-m", "released",
         env={"GIT_COMMITTER_DATE": "2026-12-14T11:00:00-08:00"})
    (repo / "demo" / "app.txt").write_text("v2\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "demo v2")
    _git(repo, "tag", "-a", NEWEST, "-m", "released",
         env={"GIT_COMMITTER_DATE": "2026-12-15T09:51:00-08:00"})
    return repo, log, marker


_GH_OK = """#!/usr/bin/env bash
body=$(cat)
printf '%s\\t%s\\n' "$2" "$body" >> {log}
case "$2" in
  *statuses) echo '{{}}' ;;
  *) echo '{{"id": {ident}}}' ;;
esac
"""


def _fake_gh(tmp_path, monkeypatch):
    log = tmp_path / "gh-posts.tsv"
    binary = tmp_path / "bin"
    binary.mkdir(exist_ok=True)
    (binary / "gh").write_text(_GH_OK.format(log=log, ident=DEPLOYMENT_ID))
    (binary / "gh").chmod(0o755)
    monkeypatch.setenv("PATH", f"{binary}:{os.environ['PATH']}")
    return log


def _records(log):
    if not Path(log).exists():
        return []
    posts = []
    for line in Path(log).read_text().splitlines():
        path, _, body = line.partition("\t")
        posts.append((path, json.loads(body)))
    return [body["payload"] for path, body in posts
            if path == f"repos/{REPO}/deployments"]


@pytest.fixture
def run_env(monkeypatch, tmp_path):
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "github_output"))
    monkeypatch.delenv(release_train.ENV_HOLD, raising=False)
    monkeypatch.delenv("ALLOW_SCHEMA_DRIFT", raising=False)
    monkeypatch.setenv("GITHUB_RUN_ID", "41000")
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "1")
    monkeypatch.setenv("GITHUB_SERVER_URL", "https://github.com")
    monkeypatch.setenv("GITHUB_REPOSITORY", REPO)
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    monkeypatch.delenv("GITHUB_SHA", raising=False)
    monkeypatch.setattr(release_train, "_now", lambda: NOW)
    # Green-at-SHA reads RED on every commit: a rollback releases nothing
    # new, so it must never ask — and a release must still be refused by it.
    monkeypatch.setattr(release_train, "fetch_checks", lambda _r, _s: (
        release_train.read_checks(
            [{"name": "ci", "status": "completed", "conclusion": "failure"}])))
    return monkeypatch


def _plan(repo, *extra):
    (repo.parent / "github_output").write_text("")
    return release_train.main([
        "--repo", REPO, "--repo-root", str(repo),
        "--file", str(repo / ".github" / "bureau" / "release.json"),
        "plan", "--head", _head(repo), *extra,
    ])


def _release(repo, *extra, sha=None):
    return release_train.main([
        "--repo", REPO, "--repo-root", str(repo),
        "--file", str(repo / ".github" / "bureau" / "release.json"),
        "release", "--sha", sha or _head(repo), "--surface", "demo",
        "--dispatched", *extra,
    ])


def _matrix(repo):
    lines = [l for l in (repo.parent / "github_output").read_text().splitlines()
             if l.startswith("matrix=")]
    return json.loads(lines[-1].partition("=")[2]) if lines else None


def _handed(log):
    return Path(log).read_text().splitlines() if Path(log).exists() else []


def _tags(repo):
    return sorted(_git(repo, "tag", "-l").splitlines())


# --------------------------------------------------------------------------
# 1. The plan selects a rollback, held by nothing but the brake.
# --------------------------------------------------------------------------

def test_the_plan_selects_a_rollback_of_the_one_surface_and_records_nothing(
        tmp_path, run_env, capsys):
    """Spacing, window, `auto: false` and a red head: every one of them holds
    a release of `demo` here, and none of them holds its rollback."""
    repo, log, _ = _caller(tmp_path)
    posts = _fake_gh(tmp_path, run_env)

    assert _plan(repo, "--surface", "demo", "--rollback-to", OLDER) == 0
    out = capsys.readouterr().out

    # The surface gets its job, at the caller's main.
    assert _matrix(repo) == [{"surface": "demo", "sha": _head(repo)}]
    # The plan never records the surface it selects — its job does.
    assert _records(posts) == []
    receipt = next(l for l in out.splitlines()
                   if l.startswith(f"{release_train.TAG}: release {REPO} demo — "))
    assert OLDER in receipt and NEWEST in receipt
    # Planning runs nothing.
    assert _handed(log) == []


def test_the_plan_decision_is_the_rollback_code_with_act_release(tmp_path):
    repo, _, _ = _caller(tmp_path)
    entry = release_train.surfaces(release_train.load(
        repo / ".github" / "bureau" / "release.json"))["demo"]
    decision = release_train.rollback_decision(
        entry, repo_root=repo, target=OLDER, head=_head(repo), brake=None)
    assert (decision.act, decision.code) == ("release", "rollback")
    assert decision.sha == _head(repo)
    assert decision.tag is None


@pytest.mark.parametrize("value", ["2026-12-15", "true"],
                         ids=["dated-brake", "bare-brake"])
def test_the_brake_holds_a_rollback_in_the_plan_and_the_script_never_runs(
        tmp_path, run_env, capsys, value):
    """`vars.RELEASE_HOLD` resolves the repository's variable, then the
    organization's, into the same step env — either brake is this env."""
    repo, log, _ = _caller(tmp_path)
    posts = _fake_gh(tmp_path, run_env)
    run_env.setenv(release_train.ENV_HOLD, value)

    assert _plan(repo, "--surface", "demo", "--rollback-to", OLDER) == 0
    out = capsys.readouterr().out
    assert _matrix(repo) == []
    records = _records(posts)
    assert len(records) == 1
    record = records[0]
    assert (record["act"], record["code"], record["phase"]) == (
        "held", "held", "plan")
    assert record["version"] is None and record["deployed"] == NEWEST
    assert record["hand_act"].startswith("gh variable delete RELEASE_HOLD")
    assert release_decision.check_record(record) == []
    assert release_train.ENV_HOLD in record["reason"]
    if value != "true":
        assert value in record["reason"]
    assert f"{release_train.TAG}: held {REPO} demo — " in out
    assert _handed(log) == []


def test_the_surface_job_asks_the_brake_again_and_never_runs_the_script(
        tmp_path, run_env, capsys):
    """The brake put on between the plan and the surface job still holds."""
    repo, log, _ = _caller(tmp_path)
    posts = _fake_gh(tmp_path, run_env)
    run_env.setenv(release_train.ENV_HOLD, "2026-12-15")

    assert _release(repo, "--rollback-to", OLDER) == 0
    assert _handed(log) == []
    [record] = _records(posts)
    assert (record["act"], record["code"]) == ("held", "held")
    assert _tags(repo) == ["demo/v1", "demo/v2", "other/v1"]


@pytest.mark.parametrize("target", ["demo/v9", NEWEST, "other/v1", ""],
                         ids=["no-such-tag", "the-newest", "another-series",
                              "blank-after-strip"])
def test_a_target_that_is_not_an_older_tag_of_the_series_is_refused(
        tmp_path, run_env, capsys, target):
    repo, log, _ = _caller(tmp_path)
    posts = _fake_gh(tmp_path, run_env)
    asked = target or "   "

    assert _plan(repo, "--surface", "demo", "--rollback-to", asked) == 1
    out = capsys.readouterr().out
    assert _matrix(repo) == []
    [record] = _records(posts)
    assert (record["act"], record["code"], record["phase"]) == (
        "refuse", "rollback-target", "plan")
    assert record["version"] is None and record["deployed"] == NEWEST
    assert record["hand_act"] is None
    assert release_decision.check_record(record) == []
    # Quoting the tag asked for and the newest.
    assert asked.strip() in record["reason"] and NEWEST in record["reason"]
    assert f"{release_train.TAG}: refuse {REPO} demo — {record['reason']}" in out
    assert _handed(log) == []


def test_a_surface_with_no_rollback_script_is_refused_naming_the_field(
        tmp_path, run_env, capsys):
    repo, log, _ = _caller(tmp_path, declare=False)
    posts = _fake_gh(tmp_path, run_env)

    assert _plan(repo, "--surface", "demo", "--rollback-to", OLDER) == 1
    assert _matrix(repo) == []
    [record] = _records(posts)
    assert (record["act"], record["code"], record["phase"]) == (
        "refuse", "no-rollback-script", "plan")
    assert "rollback_script" in record["reason"]
    assert record["version"] is None and record["hand_act"] is None
    assert release_decision.check_record(record) == []
    assert _handed(log) == []


def test_rollback_to_with_no_surface_is_refused_naming_both_and_records_nothing(
        tmp_path, run_env, capsys):
    repo, log, _ = _caller(tmp_path)
    posts = _fake_gh(tmp_path, run_env)

    assert _plan(repo, "--rollback-to", OLDER) == 1
    out = capsys.readouterr().out
    refusal = next(l for l in out.splitlines() if "rollback_to" in l)
    assert "`surface`" in refusal and "`rollback_to`" in refusal
    assert OLDER in refusal
    assert _records(posts) == []
    assert _matrix(repo) in (None, [])
    assert _handed(log) == []


def test_an_empty_rollback_to_is_todays_hand_dispatch(tmp_path, run_env, capsys):
    """`--rollback-to ""` is what the workflow passes on every dispatch that
    names no rollback: the plan is the one it has always been."""
    repo, _, _ = _caller(tmp_path)
    (repo / "demo" / "app.txt").write_text("v3\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "a change demo is behind on")
    _fake_gh(tmp_path, run_env)

    # Nine minutes after the newest tag, a release of `demo` is held by its
    # spacing — the hand dispatch bypasses the window and `auto`, never that.
    assert _plan(repo, "--surface", "demo") == 0
    plain = capsys.readouterr().out
    assert "release-train: no-op " + REPO + " demo — demo was released" in plain
    assert _plan(repo, "--surface", "demo", "--rollback-to", "") == 0
    assert capsys.readouterr().out == plain
    assert "rollback" not in plain.replace("rollback-demo", "")


# --------------------------------------------------------------------------
# 2. The surface job runs the rollback script.
# --------------------------------------------------------------------------

def test_a_landed_rollback_runs_the_script_with_version_and_cuts_no_tag(
        tmp_path, run_env, capsys):
    repo, log, marker = _caller(tmp_path)
    posts = _fake_gh(tmp_path, run_env)
    head = _head(repo)
    run_env.setenv("GITHUB_SHA", head)

    assert _release(repo, "--rollback-to", OLDER) == 0
    out = capsys.readouterr().out

    handed = _handed(log)
    assert f"VERSION={OLDER}" in handed
    assert not marker.exists(), "the release script must never run"
    assert _tags(repo) == ["demo/v1", "demo/v2", "other/v1"]
    # Its own words are the job's log.
    assert f"{release_train.TAG}: [demo] demo now runs {OLDER}" in out

    [record] = _records(posts)
    assert (record["act"], record["code"], record["phase"]) == (
        "no-op", "rolled-back", "release")
    assert record["version"] is None
    assert record["deployed"] == NEWEST
    assert record["sha"] == head and record["head"] == head
    assert OLDER in record["reason"]
    assert record["hand_act"] is None
    assert release_decision.check_record(record) == []
    lines = out.splitlines()
    clause = (f"{release_train.TAG}: [demo] decision recorded: deployment "
              f"{DEPLOYMENT_ID} (inactive)")
    assert clause in lines
    receipt = lines[-1]
    assert receipt.startswith(
        f"{release_train.TAG}: no-op {REPO} demo — rolled back to {OLDER}: ")
    assert receipt == f"{release_train.TAG}: no-op {REPO} demo — {record['reason']}"
    assert lines.index(clause) < len(lines) - 1


def test_the_train_never_hands_the_script_an_override(tmp_path, run_env, capsys):
    """Even a runner whose environment carries ALLOW_SCHEMA_DRIFT does not
    hand it on: crossing a migration is a person's decision."""
    repo, log, _ = _caller(tmp_path)
    _fake_gh(tmp_path, run_env)
    run_env.setenv("ALLOW_SCHEMA_DRIFT", "1")

    assert _release(repo, "--rollback-to", OLDER) == 0
    assert "ALLOW_SCHEMA_DRIFT=unset" in _handed(log)


def test_a_refusing_script_fails_the_job_and_its_stop_line_is_the_record(
        tmp_path, run_env, capsys):
    repo, log, _ = _caller(tmp_path, rollback_script=REFUSING_SCRIPT)
    posts = _fake_gh(tmp_path, run_env)

    assert _release(repo, "--rollback-to", OLDER) == 1
    out = capsys.readouterr().out

    assert f"VERSION={OLDER}" in _handed(log)
    # Its own words, in the log, in the order it said them.
    said = [l for l in out.splitlines() if l.startswith(f"{release_train.TAG}: [demo] ")]
    assert said[:3] == [
        f"{release_train.TAG}: [demo] reading the versions between {OLDER} and demo/v2",
        f"{release_train.TAG}: [demo] {STOP_LINE}",
        f"{release_train.TAG}: [demo] STOP: a second stop that is not the first",
    ]
    assert _tags(repo) == ["demo/v1", "demo/v2", "other/v1"]

    records = _records(posts)
    assert len(records) == 1, "recorded once"
    record = records[0]
    assert (record["act"], record["code"], record["phase"]) == (
        "refuse", "rollback-failed", "release")
    assert record["reason"] == (
        f"infra/rollback-demo.sh exited 1 — demo was not rolled back to "
        f"{OLDER}: {STOP_LINE}")
    assert record["hand_act"] == release_decision._ROLLBACK_REFUSED.format(
        rollback=ROLLBACK)
    assert record["hand_act"] != ROLLBACK
    assert record["version"] is None and record["deployed"] == NEWEST
    assert release_decision.check_record(record) == []
    assert (f"{release_train.TAG}: [demo] decision recorded: deployment "
            f"{DEPLOYMENT_ID} (failure)") in out
    assert out.splitlines()[-1] == (
        f"{release_train.TAG}: refuse {REPO} demo — {record['reason']}")


def test_a_failing_script_with_no_stop_line_points_at_the_log(
        tmp_path, run_env, capsys):
    repo, _, _ = _caller(tmp_path, rollback_script=SILENT_FAILING_SCRIPT)
    posts = _fake_gh(tmp_path, run_env)

    assert _release(repo, "--rollback-to", OLDER) == 1
    out = capsys.readouterr().out
    assert f"{release_train.TAG}: [demo] the load balancer did not answer" in out
    [record] = _records(posts)
    assert record["code"] == "rollback-failed"
    assert record["reason"] == (
        f"infra/rollback-demo.sh exited 2 — demo was not rolled back to "
        f"{OLDER}: its own words are in this run's log")
    assert release_decision.check_record(record) == []


def test_the_surface_job_re_asks_the_target(tmp_path, run_env, capsys):
    repo, log, _ = _caller(tmp_path)
    posts = _fake_gh(tmp_path, run_env)
    assert _release(repo, "--rollback-to", NEWEST) == 1
    assert _handed(log) == []
    [record] = _records(posts)
    assert record["code"] == "rollback-target"


# --------------------------------------------------------------------------
# 3. After a rollback: nothing in the train undoes it, or keeps it.
# --------------------------------------------------------------------------

def test_after_a_rollback_a_hand_dispatch_ships_nothing_and_the_newest_is_refused(
        tmp_path, run_env, capsys):
    repo, log, marker = _caller(tmp_path)
    posts = _fake_gh(tmp_path, run_env)
    assert _release(repo, "--rollback-to", OLDER) == 0
    capsys.readouterr()

    # A hand dispatch with `rollback_to` empty: current, nothing runs.
    assert _plan(repo, "--surface", "demo", "--rollback-to", "") == 0
    assert _matrix(repo) == []
    assert _release(repo) == 0
    assert not marker.exists()
    codes = [(r["act"], r["code"]) for r in _records(posts)]
    assert codes[1:] == [("no-op", "current"), ("no-op", "current")]

    # And the newest tag can never be named: the train cannot tell which tag
    # is running, so it cannot "undo" a rollback either.
    assert _plan(repo, "--surface", "demo", "--rollback-to", NEWEST) == 1
    assert _records(posts)[-1]["code"] == "rollback-target"
    assert _handed(log).count(f"VERSION={OLDER}") == 1


# --------------------------------------------------------------------------
# 4. The schema: `rollback_script` is validated as `script` is.
# --------------------------------------------------------------------------

def _data(**over):
    entry = {
        "tag_series": ["demo/v*"], "paths": ["demo/"],
        "script": "infra/release-demo.sh", "rollback": ROLLBACK,
        "spacing_minutes": 30, "auto": True, "identity": "demo-release",
    }
    entry.update(over)
    return {"surfaces": {"demo": entry}}


def test_the_schema_accepts_a_carried_rollback_script(tmp_path):
    repo, _, _ = _caller(tmp_path)
    data = _data(rollback_script="infra/rollback-demo.sh")
    assert release_train.check_schema(data, repo_root=repo) == []
    assert release_train.surface("demo", data["surfaces"]["demo"]).rollback_script == (
        "infra/rollback-demo.sh")


def test_the_schema_refuses_a_rollback_script_the_repo_does_not_carry(tmp_path):
    repo, _, _ = _caller(tmp_path)
    problems = release_train.check_schema(
        _data(rollback_script="infra/rollback-gone.sh"), repo_root=repo)
    assert problems == [
        "demo.rollback_script: names infra/rollback-gone.sh, which this "
        "repository does not carry"]


def test_the_schema_accepts_a_surface_without_the_field_or_with_null(tmp_path):
    repo, _, _ = _caller(tmp_path)
    assert release_train.check_schema(_data(), repo_root=repo) == []
    assert release_train.check_schema(_data(rollback_script=None),
                                      repo_root=repo) == []
    assert release_train.surface("demo", _data()["surfaces"]["demo"]).rollback_script in (
        None, "")
    assert "rollback_script" not in release_train.REQUIRED_FIELDS


@pytest.mark.parametrize("bad", ["", 7, ["infra/x.sh"]])
def test_the_schema_refuses_a_rollback_script_that_is_not_a_path(bad):
    problems = release_train.check_schema(_data(rollback_script=bad))
    assert problems == ["demo.rollback_script: must be a non-empty string or null"]


def test_the_field_table_carries_rollback_script_beside_script():
    names = [f.name for f in release_train.SCHEMA]
    assert names.index("rollback_script") == names.index("script") + 1
    field = release_train.SCHEMA[names.index("rollback_script")]
    assert field.kind == "path in the caller, or null"
    assert field.optional and field.nullable
    assert "VERSION" in field.means


# --------------------------------------------------------------------------
# 5. The workflow.
# --------------------------------------------------------------------------

def _workflow():
    return yaml.safe_load(WORKFLOW.read_text())


def _on(doc):
    return doc.get("on", doc.get(True))


def test_the_reusable_declares_the_rollback_to_input():
    declared = _on(_workflow())["workflow_call"]["inputs"]["rollback_to"]
    assert declared["type"] == "string"
    assert declared["required"] is False
    assert declared["default"] == ""


def test_the_plan_hands_rollback_to_through_env_never_the_shell_line():
    plan = next(s for s in _workflow()["jobs"]["plan"]["steps"]
                if s.get("id") == "plan")
    assert plan["env"]["ROLLBACK_TO"] == "${{ inputs.rollback_to }}"
    assert '--rollback-to "$ROLLBACK_TO"' in plan["run"]
    assert "inputs.rollback_to" not in plan["run"]


def test_the_step_that_runs_the_rollback_script_holds_the_jobs_token():
    steps = _workflow()["jobs"]["release"]["steps"]
    runs = [s for s in steps if "--rollback-to" in str(s.get("run", ""))]
    assert len(runs) == 1, "one step runs the rollback script"
    step = runs[0]
    assert step["name"] == "Run the surface"
    assert step["env"]["GH_TOKEN"] == "${{ github.token }}"
    assert step["env"]["ROLLBACK_TO"] == "${{ inputs.rollback_to }}"
    assert step["env"]["RELEASE_HOLD"] == "${{ vars.RELEASE_HOLD }}"
    assert "inputs.rollback_to" not in step["run"]


def test_no_step_of_the_reusable_sets_an_override():
    for name, job in _workflow()["jobs"].items():
        assert "ALLOW_SCHEMA_DRIFT" not in (job.get("env") or {}), name
        for step in job.get("steps") or []:
            assert "ALLOW_SCHEMA_DRIFT" not in (step.get("env") or {}), (
                name, step.get("name"))
            assert "ALLOW_SCHEMA_DRIFT" not in str(step.get("run", "")), (
                name, step.get("name"))
            assert "ALLOW_SCHEMA_DRIFT" not in str(step.get("with", "")), (
                name, step.get("name"))


def test_the_reference_stub_declares_and_passes_rollback_to():
    block = next(b for b in re.findall(r"```yaml\n(.*?)```", STANDARD.read_text(),
                                       re.S)
                 if "release-train.yml@stable" in b)
    stub = yaml.safe_load(block)
    declared = _on(stub)["workflow_dispatch"]["inputs"]["rollback_to"]
    assert declared["default"] == "" and declared["required"] is False
    job = next(iter(stub["jobs"].values()))
    assert job["with"]["rollback_to"] == "${{ inputs.rollback_to }}"


# --------------------------------------------------------------------------
# 6. The codes, and the documents.
# --------------------------------------------------------------------------

NEW = {"rollback": "release", "rolled-back": "no-op",
       "rollback-failed": "refuse", "rollback-target": "refuse",
       "no-rollback-script": "refuse"}


def test_the_five_codes_are_in_the_decision_table_in_order_with_their_acts():
    rows = [(code, act) for code, act, _ in release_train._ORDER]
    at = rows.index(("rollback", "release"))
    assert rows[at:at + 5] == list(NEW.items())
    codes = list(release_decision.CODES)
    assert codes[codes.index("rollback"):codes.index("rollback") + 5] == list(NEW)


def test_only_a_failed_rollback_names_a_hand_act():
    for code in NEW:
        act = release_decision.hand_act(code, repo=REPO, surface="demo",
                                        rollback=ROLLBACK)
        if code == "rollback-failed":
            assert act == release_decision._ROLLBACK_REFUSED.format(
                rollback=ROLLBACK)
        else:
            assert act is None, code


def test_the_refused_hand_act_never_names_an_override_itself():
    template = release_decision._ROLLBACK_REFUSED
    assert template == (
        "the rollback script refused, and this record's reason quotes its "
        "STOP: line — settle what that line names first (an override it names "
        "is a person's decision, which the train never makes), then run "
        "{rollback} from a terminal with it")
    assert "ALLOW_SCHEMA_DRIFT" not in template


def test_the_rendered_documents_carry_the_new_rows():
    train = TRAIN_DOC.read_text()
    assert train == release_train.render_markdown()
    for code, act in NEW.items():
        assert re.search(rf"\| `{re.escape(code)}` \| `{act}` \|", train), code
    assert "`rollback_script`" in train
    assert "**Three runs are deliberately not recorded**" in train
    decisions = DECISION_DOC.read_text()
    assert decisions == release_decision.render()
    for code in NEW:
        assert f"| `{code}` |" in decisions, code


def test_the_standard_documents_the_rollback_mode():
    text = " ".join(STANDARD.read_text().split())
    for phrase in (
        "`rollback_to`", "`rollback_script`", "`VERSION`",
        "only a hand dispatch naming `rollback_to`",
        "the brake refuses the rollback itself",
        "what keeps a rollback rolled back: nothing in the train",
        "the only hold is the release brake",
        "undoes neither database changes nor infrastructure changes",
        "never overrides that refusal",
        "a new merge touching the surface's paths or a person at a terminal",
        "`GH_TOKEN`",
        "`rollback-failed`",
        "quotes the script's `STOP:` line",
        "settle what that line names",
    ):
        assert phrase.lower() in text.lower(), phrase
