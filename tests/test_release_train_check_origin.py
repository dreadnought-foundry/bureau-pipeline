"""The release train attributes a check run to its own workflow run when the
commit's run list does not (DRE-11486).

On 2026-12-18 Portico's portals release sat held 4h 37m: the train counted
two jobs of the scheduled Reconcile run, `call / arm` and `call / sweep`, as
product checks still running. The classifier (`merge_gate.gating_check_runs`)
already ignores every run whose event is outside `COMMIT_EVENTS` — but only
when the commit's workflow-runs record (`actions/runs?head_sha=`) ties the
check run's suite to its run. When it does not, the check run counts (fail
closed). GitHub can put a read on that path two ways:

  (a) LEFT OUT: the listing does not list the new run at all;
  (b) LISTED UNDER ANOTHER SUITE: the listing lists the run, but with a
      `check_suite_id` that is not the suite its check runs carry.

`fetch_checks` now finds the owning run by the run id in each such check
run's `details_url` — in the record (b), or by one direct read (a) — and
adds it to the record under the CHECK RUN's suite id, so the classifier
decides by the run's event and path as it does for every other run.
Everything that cannot be resolved stays counted.

Tests 2 onward drive `fetch_checks` through a fake `gh` on PATH, the way
`test_fetch_checks_reads_both_records_once_through_gh` does; the fake logs
every call, so the number of direct reads is asserted.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import release_train  # noqa: E402

REPO = "dreadnought-foundry/portico"
SHA = "cb84c78" + "0" * 33
CI = ".github/workflows/ci.yml"
RECONCILE = ".github/workflows/reconcile.yml"
MEDIC = ".github/workflows/medic.yml"
SPECIMEN = ".github/workflows/specimen.yml"
RECONCILE_RUN = 50404705859
CI_RUN = 50400000001


def _url(run_id, job=7):
    return f"https://github.com/{REPO}/actions/runs/{run_id}/job/{job}"


def _check(name, suite, status="completed", conclusion="success",
           run_id=None):
    check = {"name": name, "status": status, "conclusion": conclusion,
             "check_suite": {"id": suite}}
    if run_id is not None:
        check["details_url"] = _url(run_id)
    return check


def _run(run_id, suite, path, event="push", status="completed",
         conclusion="success"):
    return {"id": run_id, "name": path.rsplit("/", 1)[-1], "path": path,
            "event": event, "status": status, "conclusion": conclusion,
            "check_suite_id": suite, "head_sha": SHA}


def _product_checks():
    """Every product check on the commit, green, in a suite the record ties
    to the commit's own CI push run."""
    return [_check(name, 1, run_id=CI_RUN)
            for name in ("infra — typecheck", "portals — test", "api — test")]


def _ci_run():
    return _run(CI_RUN, 1, CI)


def _reconcile_checks(suite=222):
    return [
        _check("call / arm", suite, status="queued", conclusion=None,
               run_id=RECONCILE_RUN),
        _check("call / sweep", suite, status="pending", conclusion=None,
               run_id=RECONCILE_RUN),
    ]


def _fake_gh(tmp_path, monkeypatch, check_runs, workflow_runs, runs=None):
    """A `gh` that answers the two listings and the direct run reads from
    data, logging every call. `runs` maps a run id to the run its direct read
    returns; an id absent from it makes that read exit non-zero."""
    data = tmp_path / "data.json"
    data.write_text(json.dumps({
        "check_runs": check_runs,
        "workflow_runs": workflow_runs,
        "runs": {str(k): v for k, v in (runs or {}).items()},
    }))
    calls = tmp_path / "calls.log"
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "gh").write_text(
        "#!/usr/bin/env python3\n"
        "import json, re, sys\n"
        "args = ' '.join(sys.argv[1:])\n"
        f"open({str(calls)!r}, 'a').write(args + '\\n')\n"
        f"data = json.load(open({str(data)!r}))\n"
        # Honor the `--jq` object projection: emit only the keys it names,
        # so a field the live call stops asking for is absent here too.
        "jq = sys.argv[sys.argv.index('--jq') + 1] if '--jq' in sys.argv else ''\n"
        "body = jq.rsplit('|', 1)[-1].strip()\n"
        "keys, depth, part = [], 0, ''\n"
        "for ch in body[1:-1] if body.startswith('{') else '':\n"
        "    depth += ch == '{'; depth -= ch == '}'\n"
        "    if ch == ',' and depth == 0: keys.append(part); part = ''\n"
        "    else: part += ch\n"
        "keys = [k.split(':', 1)[0].strip() for k in keys + [part] if k.strip()]\n"
        "def emit(o): print(json.dumps({k: o[k] for k in keys if k in o} if keys else o))\n"
        "if 'check-runs' in args:\n"
        "    for c in data['check_runs']: emit(c)\n"
        "elif 'head_sha=' in args:\n"
        "    for r in data['workflow_runs']: emit(r)\n"
        "else:\n"
        "    m = re.search(r'actions/runs/(\\d+)', args)\n"
        "    run = data['runs'].get(m.group(1)) if m else None\n"
        "    if run is None:\n"
        "        sys.stderr.write('HTTP 502\\n'); sys.exit(1)\n"
        "    emit(run)\n"
    )
    (fake / "gh").chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake}:{os.environ['PATH']}")
    return calls


def _direct_reads(calls):
    return [line for line in calls.read_text().splitlines()
            if "check-runs" not in line and "head_sha=" not in line]


def _ignored_names(checks):
    return {name for name, _path in checks.ignored}


# --------------------------------------------------------------------------
# 1. The pin: what already holds on `main` when the record ties each suite.
# --------------------------------------------------------------------------

def test_pin_recorded_reconcile_and_medic_runs_are_ignored_by_event():
    medic_checks = [
        _check("call / diagnose", 30, status="in_progress", conclusion=None),
        _check("call / repair", 30, status="in_progress", conclusion=None),
    ]
    checks = release_train.read_checks(
        _product_checks() + _reconcile_checks(suite=20) + medic_checks,
        [_ci_run(),
         _run(RECONCILE_RUN, 20, RECONCILE, event="schedule",
              status="in_progress", conclusion=None),
         _run(50404700000, 30, MEDIC, event="workflow_run",
              status="in_progress", conclusion=None)],
    )
    assert checks.state == "green", checks.detail
    housekeeping = {"call / arm", "call / sweep", "call / diagnose",
                    "call / repair"}
    assert housekeeping <= _ignored_names(checks)
    assert not housekeeping & set(checks.read)


# --------------------------------------------------------------------------
# 2-3. The fix: case (a) left out, case (b) listed under another suite.
# --------------------------------------------------------------------------

def test_case_a_a_run_left_out_of_the_listing_is_read_once_and_ignored(
        tmp_path, monkeypatch):
    calls = _fake_gh(
        tmp_path, monkeypatch,
        _product_checks() + _reconcile_checks(),
        [_ci_run()],
        runs={RECONCILE_RUN: _run(RECONCILE_RUN, 222, RECONCILE,
                                  event="schedule", status="in_progress",
                                  conclusion=None)},
    )
    checks = release_train.fetch_checks(REPO, SHA)
    assert checks.state == "green", checks.detail
    assert {"call / arm", "call / sweep"} <= _ignored_names(checks)
    assert ("call / arm", RECONCILE) in checks.ignored
    direct = _direct_reads(calls)
    assert len(direct) == 1, direct
    assert f"repos/{REPO}/actions/runs/{RECONCILE_RUN}" in direct[0]
    # The live projection asks GitHub for the field attribution rests on.
    assert "details_url" in calls.read_text().splitlines()[0]


def test_case_b_a_run_listed_under_another_suite_is_tied_without_a_read(
        tmp_path, monkeypatch):
    calls = _fake_gh(
        tmp_path, monkeypatch,
        _product_checks() + _reconcile_checks(suite=222),
        [_ci_run(),
         _run(RECONCILE_RUN, 111, RECONCILE, event="schedule",
              status="in_progress", conclusion=None)],
    )
    checks = release_train.fetch_checks(REPO, SHA)
    assert checks.state == "green", checks.detail
    assert {"call / arm", "call / sweep"} <= _ignored_names(checks)
    assert _direct_reads(calls) == []
    assert len(calls.read_text().splitlines()) == 2


# --------------------------------------------------------------------------
# 4-5. What cannot be resolved stays counted.
# --------------------------------------------------------------------------

def test_a_failed_direct_read_leaves_the_checks_counted_and_never_raises(
        tmp_path, monkeypatch, capsys):
    calls = _fake_gh(tmp_path, monkeypatch,
                     _product_checks() + _reconcile_checks(), [_ci_run()],
                     runs={})
    checks = release_train.fetch_checks(REPO, SHA)
    assert checks.state == "pending", checks.detail
    assert {"call / arm", "call / sweep"} <= set(checks.read)
    assert len(_direct_reads(calls)) == 1
    # A refused read leaves a breadcrumb: the run id and GitHub's own words.
    err = capsys.readouterr().err
    assert f"{RECONCILE_RUN}" in err and "HTTP 502" in err, err


def test_an_unrecorded_suite_whose_details_url_names_no_run_is_counted(
        tmp_path, monkeypatch):
    stray = {"name": "external — scan", "status": "in_progress",
             "conclusion": None, "check_suite": {"id": 333},
             "details_url": "https://scanner.example.com/report/9"}
    calls = _fake_gh(tmp_path, monkeypatch, _product_checks() + [stray],
                     [_ci_run()])
    checks = release_train.fetch_checks(REPO, SHA)
    assert checks.state == "pending", checks.detail
    assert "external — scan" in checks.read
    assert _direct_reads(calls) == []


def test_an_unrecorded_suite_naming_two_runs_is_counted_and_read_for_neither(
        tmp_path, monkeypatch):
    mixed = [_check("call / arm", 444, status="queued", conclusion=None,
                    run_id=RECONCILE_RUN),
             _check("call / sweep", 444, status="pending", conclusion=None,
                    run_id=RECONCILE_RUN + 1)]
    calls = _fake_gh(
        tmp_path, monkeypatch, _product_checks() + mixed, [_ci_run()],
        runs={RECONCILE_RUN: _run(RECONCILE_RUN, 444, RECONCILE,
                                  event="schedule"),
              RECONCILE_RUN + 1: _run(RECONCILE_RUN + 1, 444, RECONCILE,
                                      event="schedule")})
    checks = release_train.fetch_checks(REPO, SHA)
    assert checks.state == "pending", checks.detail
    assert {"call / arm", "call / sweep"} <= set(checks.read)
    assert _direct_reads(calls) == []


def test_a_directly_read_run_on_another_commit_is_not_attributed(
        tmp_path, monkeypatch):
    elsewhere = _run(RECONCILE_RUN, 222, RECONCILE, event="schedule")
    elsewhere["head_sha"] = "f" * 40
    _fake_gh(tmp_path, monkeypatch, _product_checks() + _reconcile_checks(),
             [_ci_run()], runs={RECONCILE_RUN: elsewhere})
    checks = release_train.fetch_checks(REPO, SHA)
    assert checks.state == "pending", checks.detail
    assert {"call / arm", "call / sweep"} <= set(checks.read)


# --------------------------------------------------------------------------
# 6. Any workflow not ignored still holds, in all three setups.
# --------------------------------------------------------------------------

SPECIMEN_RUN = 50404799999


def _specimen_check(suite):
    return _check("specimen — build", suite, status="in_progress",
                  conclusion=None, run_id=SPECIMEN_RUN)


def _specimen_run(suite):
    return _run(SPECIMEN_RUN, suite, SPECIMEN, event="push",
                status="in_progress", conclusion=None)


def test_a_push_run_still_holds_when_the_record_ties_its_suite(
        tmp_path, monkeypatch):
    calls = _fake_gh(tmp_path, monkeypatch,
                     _product_checks() + [_specimen_check(55)],
                     [_ci_run(), _specimen_run(55)])
    checks = release_train.fetch_checks(REPO, SHA)
    assert checks.state == "pending", checks.detail
    assert "specimen — build" in checks.read
    assert _direct_reads(calls) == []


def test_a_push_run_found_by_a_direct_read_still_holds(tmp_path, monkeypatch):
    calls = _fake_gh(tmp_path, monkeypatch,
                     _product_checks() + [_specimen_check(55)], [_ci_run()],
                     runs={SPECIMEN_RUN: _specimen_run(55)})
    checks = release_train.fetch_checks(REPO, SHA)
    assert checks.state == "pending", checks.detail
    assert "specimen — build" in checks.read
    assert len(_direct_reads(calls)) == 1


def test_a_push_run_listed_under_another_suite_still_holds(
        tmp_path, monkeypatch):
    calls = _fake_gh(tmp_path, monkeypatch,
                     _product_checks() + [_specimen_check(55)],
                     [_ci_run(), _specimen_run(66)])
    checks = release_train.fetch_checks(REPO, SHA)
    assert checks.state == "pending", checks.detail
    assert "specimen — build" in checks.read
    assert _direct_reads(calls) == []


# --------------------------------------------------------------------------
# 7-8. No product check is never green; a red product check still refuses.
# --------------------------------------------------------------------------

def test_a_commit_with_only_housekeeping_checks_reads_absent(
        tmp_path, monkeypatch):
    medic_run = 50404700000
    medic = _check("call / diagnose", 30, status="in_progress",
                   conclusion=None, run_id=medic_run)
    _fake_gh(tmp_path, monkeypatch, _reconcile_checks() + [medic], [],
             runs={RECONCILE_RUN: _run(RECONCILE_RUN, 222, RECONCILE,
                                       event="schedule"),
                   medic_run: _run(medic_run, 30, MEDIC,
                                   event="workflow_run")})
    checks = release_train.fetch_checks(REPO, SHA)
    assert checks.state == "absent", checks.detail
    assert checks.detail == "no gating check run has reported on the SHA"
    assert {"call / arm", "call / sweep", "call / diagnose"} \
        == _ignored_names(checks)


def test_a_failed_product_check_beside_a_pending_reconcile_job_reads_red(
        tmp_path, monkeypatch):
    product = _product_checks()
    product[0]["conclusion"] = "failure"
    _fake_gh(tmp_path, monkeypatch, product + _reconcile_checks(),
             [_ci_run()],
             runs={RECONCILE_RUN: _run(RECONCILE_RUN, 222, RECONCILE,
                                       event="schedule")})
    checks = release_train.fetch_checks(REPO, SHA)
    assert checks.state == "red", checks.detail
    assert "`infra — typecheck` concluded failure" in checks.detail


# --------------------------------------------------------------------------
# 9. The direct-read limit.
# --------------------------------------------------------------------------

def test_more_than_the_limit_of_unrecorded_runs_reads_exactly_the_limit(
        tmp_path, monkeypatch):
    limit = release_train.DIRECT_RUN_READ_LIMIT
    assert limit == 25
    first = 50500000000
    count = limit + 3
    stray = [_check(f"call / sweep {i}", 1000 + i, status="pending",
                    conclusion=None, run_id=first + i) for i in range(count)]
    runs = {first + i: _run(first + i, 1000 + i, RECONCILE, event="schedule")
            for i in range(count)}
    calls = _fake_gh(tmp_path, monkeypatch, _product_checks() + stray,
                     [_ci_run()], runs=runs)
    checks = release_train.fetch_checks(REPO, SHA)
    assert len(_direct_reads(calls)) == limit
    past = {f"call / sweep {i}" for i in range(limit, count)}
    within = {f"call / sweep {i}" for i in range(limit)}
    assert past <= set(checks.read)
    assert within <= _ignored_names(checks)
    assert checks.state == "pending", checks.detail


# --------------------------------------------------------------------------
# The two pure helpers, without `gh`.
# --------------------------------------------------------------------------

def test_run_ids_to_read_lists_unrecorded_suites_only_distinct_and_capped():
    record = [_ci_run(), _run(RECONCILE_RUN, 111, RECONCILE, event="schedule")]
    check_runs = (
        _product_checks()                               # recorded suite
        + _reconcile_checks(suite=222)                  # (b): run in record
        + [_check("a", 7, run_id=900), _check("b", 7, run_id=900),  # (a)
           _check("c", 8),                              # no details_url
           {"name": "d", "status": "queued", "details_url": _url(901)}]
    )  # `d` carries no suite id: never read
    assert release_train.run_ids_to_read(check_runs, record) == ["900"]
    many = [_check(str(i), 2000 + i, run_id=3000 + i) for i in range(40)]
    assert release_train.run_ids_to_read(many, []) == [
        str(3000 + i) for i in range(release_train.DIRECT_RUN_READ_LIMIT)]


def test_attributed_record_adds_one_copy_under_the_check_runs_own_suite():
    listed = _run(RECONCILE_RUN, 111, RECONCILE, event="schedule")
    record = [_ci_run(), listed]
    out = release_train.attributed_record(
        _product_checks() + _reconcile_checks(suite=222), record, [])
    assert out[:2] == record
    added = out[2:]
    assert len(added) == 1
    assert added[0]["check_suite_id"] == 222
    assert added[0]["path"] == RECONCILE and added[0]["event"] == "schedule"
    assert listed["check_suite_id"] == 111  # the record itself is not edited
    # Every suite recorded: nothing added.
    assert release_train.attributed_record(
        _product_checks(), [_ci_run()], []) == [_ci_run()]


# --------------------------------------------------------------------------
# The read bound the document states is the worst case, not the common one.
# --------------------------------------------------------------------------

def test_the_documented_read_bound_counts_the_direct_reads():
    per_candidate = 2 + release_train.DIRECT_RUN_READ_LIMIT
    text = release_train.render_markdown()
    assert f"at most {release_train.WALK_BOUND * per_candidate} reads" in text
    assert f"at most {2 * release_train.WALK_BOUND} reads" not in text
