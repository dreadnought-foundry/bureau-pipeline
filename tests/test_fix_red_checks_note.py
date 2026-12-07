"""RED-first tests for DRE-9750, part 1: the fix agent is handed the head's red
checks and failing tests when its run starts.

Observed on bureau-pipeline #1617 (DRE-9556, head `ff064f31`) on 2026-12-07
(PT). `scripts unit tests (part 2)` failed at 9:00 AM. The fix run sent at
9:03 AM read the head's check runs at 9:04 (the same read that writes
`inherited-checks.md`) and counted two failed checks. Then its prompt told the
agent to look again, live, with `gh pr checks`. The medic's re-run of the
failed jobs had started at 9:05:10, so the agent's look at 9:05 listed no
failed check, and it wrote "Nothing to fix … no CI check has failed". The
re-run failed the same way at 9:25.

The rule: `scripts/red_checks_note.py` takes the check runs the fix job already
fetched and writes `.bureau-pipeline/red-checks.md` — one entry per failed
check, with the failing test ids its job log names. "Failed" is
`unfixable_checks.FAILED_CONCLUSIONS`; the test ids come from
`canceled_check.failed_tests`; a check `inherited-checks.md` lists is left out.
A canceled check, or a failed one whose log names no test, is listed by name
with no test id. Nothing red, or nothing that can be read, writes no file.

Run: python3 -m pytest tests/test_fix_red_checks_note.py -v
"""

import json
import os
import pathlib
import subprocess
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import inherited_failures  # noqa: E402
import red_checks_note  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"
CHECK_RUNS = FIXTURES / "red-checks-1617-check-runs.json"
SCRIPT = ROOT / "scripts" / "red_checks_note.py"
WORKFLOW = ROOT / ".github" / "workflows" / "agent-fix.yml"

#: #1617's attempt-1 jobs, read off GitHub: the failed shard and the summary
#: job that turns red when any shard does.
PART2 = "scripts unit tests (part 2)"
PART2_JOB = 146801941477
SUMMARY = "scripts unit tests"
SUMMARY_JOB = 146820707492
FAILING_TEST = ("tests/test_bureau_read_new_reads.py::"
                "test_only_the_moved_readers_call_children_and_lane_history")

LOGS_1617 = {
    PART2_JOB: (FIXTURES / "red-checks-1617-part2-job.log").read_text(encoding="utf-8"),
    SUMMARY_JOB: (FIXTURES / "red-checks-1617-summary-job.log").read_text(encoding="utf-8"),
}

REPO = "dreadnought-foundry/bureau-pipeline"


class _Logs:
    """A job-log reader over a {job id: text} map, recording what it was
    asked. A job missing from the map is a log that could not be read."""

    def __init__(self, logs):
        self.logs = logs
        self.asked: list = []

    def __call__(self, repo, job_id):
        self.asked.append((repo, job_id))
        return self.logs.get(job_id)


def _run(tmp_path, checks_file, logs, inherited_file=None):
    out = tmp_path / "red-checks.md"
    argv = ["--checks-file", str(checks_file), "--repo", REPO, "--out", str(out)]
    if inherited_file is not None:
        argv += ["--inherited-file", str(inherited_file)]
    reader = _Logs(logs)
    code = red_checks_note.main(argv, read_log=reader)
    return code, out, reader


def _payload(*runs):
    return [{"total_count": len(runs), "check_runs": list(runs)}]


def _check(job_id, name, conclusion, status="completed"):
    return {
        "id": job_id, "name": name, "status": status, "conclusion": conclusion,
        "completed_at": "2026-12-07T17:00:07Z",
        "details_url": (f"https://github.com/{REPO}/actions/runs/47868705195/"
                        f"job/{job_id}"),
    }


def _write(tmp_path, name, payload):
    path = tmp_path / name
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# 1. The replay: #1617's head at 9:04 AM PT
# ---------------------------------------------------------------------------


def test_the_note_names_the_failed_check_and_its_failing_test(tmp_path):
    code, out, reader = _run(tmp_path, CHECK_RUNS, LOGS_1617)
    assert code == 0
    assert out.exists(), "a head with a failed check writes the note"
    note = out.read_text(encoding="utf-8")
    assert PART2 in note
    assert FAILING_TEST in note
    # The summary job failed too, and its log names no test.
    assert SUMMARY in note
    assert red_checks_note.NO_TEST in note
    # Only the failed checks' logs are read, on the repository given.
    assert sorted(reader.asked) == sorted([(REPO, PART2_JOB), (REPO, SUMMARY_JOB)])


def test_the_test_id_sits_under_its_own_check(tmp_path):
    _, out, _ = _run(tmp_path, CHECK_RUNS, LOGS_1617)
    note = out.read_text(encoding="utf-8")
    part2_at = note.index(f"**{PART2}**")
    summary_at = note.index(f"**{SUMMARY}**")
    test_at = note.index(FAILING_TEST)
    # Each entry is its check's name, then what was read under it.
    if part2_at < summary_at:
        assert part2_at < test_at < summary_at
    else:
        assert test_at > part2_at
    # The test id is said once, for the check whose log named it.
    assert note.count(FAILING_TEST) == 1


def test_the_note_says_a_listed_check_failed_even_if_it_runs_again(tmp_path):
    _, out, _ = _run(tmp_path, CHECK_RUNS, LOGS_1617)
    note = out.read_text(encoding="utf-8").lower()
    assert "failed on this commit" in note
    assert "running again" in note


def test_the_note_is_the_failed_tests_reader_the_sweep_uses(tmp_path):
    # One reader of a log's failing tests: the same ids canceled_check reads.
    import canceled_check
    assert canceled_check.failed_tests(LOGS_1617[PART2_JOB]) == [FAILING_TEST]
    assert canceled_check.failed_tests(LOGS_1617[SUMMARY_JOB]) == []
    assert red_checks_note.FAILED_CONCLUSIONS is __import__(
        "unfixable_checks").FAILED_CONCLUSIONS


def test_the_note_carries_no_verdict_marker_and_is_not_blocker_shaped(tmp_path):
    _, out, _ = _run(tmp_path, CHECK_RUNS, LOGS_1617)
    note = out.read_text(encoding="utf-8")
    for marker in ("VERDICT:", "QA Critic", "QA Verifier"):
        assert marker not in note
    assert not note.lstrip().startswith("🛑")


# ---------------------------------------------------------------------------
# 2. A failure the merge base shares is not this pull request's
# ---------------------------------------------------------------------------


def _inherited_note(tmp_path, base_failed):
    """`inherited-checks.md` as the fix job writes it: inherited_failures.py's
    own `decide`, over #1617's head and a merge base red on `base_failed`."""
    base = _payload(*[dict(_check(9000 + i, name, "failure"),
                           check_suite={"id": 7})
                      for i, name in enumerate(base_failed)])
    base_file = _write(tmp_path, "base.json", base)
    note = tmp_path / "inherited-checks.md"
    code = inherited_failures.main([
        "decide", "--checks-file", str(CHECK_RUNS),
        "--base-checks-file", str(base_file), "--base-sha", "a" * 40,
        "--agent-note-out", str(note)])
    assert code == 0 and note.exists()
    return note


def test_an_inherited_failure_is_left_out(tmp_path):
    inherited = _inherited_note(tmp_path, [PART2])
    code, out, reader = _run(tmp_path, CHECK_RUNS, LOGS_1617, inherited)
    assert code == 0
    note = out.read_text(encoding="utf-8")
    assert PART2 not in note
    assert FAILING_TEST not in note
    assert SUMMARY in note
    # An inherited check's log is not read either.
    assert (REPO, PART2_JOB) not in reader.asked


def test_every_failure_inherited_writes_no_file(tmp_path):
    inherited = _inherited_note(tmp_path, [PART2, SUMMARY])
    code, out, _ = _run(tmp_path, CHECK_RUNS, LOGS_1617, inherited)
    assert code == 0
    assert not out.exists()


def test_a_missing_inherited_file_leaves_every_failure_in(tmp_path):
    code, out, _ = _run(tmp_path, CHECK_RUNS, LOGS_1617,
                        tmp_path / "no-such-inherited-checks.md")
    assert code == 0
    note = out.read_text(encoding="utf-8")
    assert PART2 in note and SUMMARY in note


# ---------------------------------------------------------------------------
# 3. A stopped job, and a failure whose log names no test
# ---------------------------------------------------------------------------


def test_a_stopped_job_names_no_failing_test(tmp_path):
    checks = _write(tmp_path, "checks.json", _payload(
        _check(501, "Console e2e (shard 2)", "cancelled"),
        _check(SUMMARY_JOB, SUMMARY, "failure"),
        _check(503, "lint", "success"),
    ))
    code, out, reader = _run(tmp_path, checks, LOGS_1617)
    assert code == 0
    note = out.read_text(encoding="utf-8")
    assert "Console e2e (shard 2)" in note
    assert SUMMARY in note
    assert "lint" not in note
    # Both are listed by name with no test id, and none is invented.
    assert note.count(red_checks_note.NO_TEST) == 2
    assert ".py" not in note and "::" not in note
    # A canceled check is listed by name and nothing more: its log is not read.
    assert (REPO, 501) not in reader.asked


def test_a_running_check_is_not_listed(tmp_path):
    checks = _write(tmp_path, "checks.json", _payload(
        _check(PART2_JOB, PART2, None, status="in_progress"),
        _check(SUMMARY_JOB, SUMMARY, "failure"),
    ))
    _, out, _ = _run(tmp_path, checks, LOGS_1617)
    note = out.read_text(encoding="utf-8")
    assert PART2 not in note and SUMMARY in note


def test_a_check_failed_twice_on_the_head_is_one_entry(tmp_path):
    checks = _write(tmp_path, "checks.json", _payload(
        _check(PART2_JOB, PART2, "failure"),
        _check(PART2_JOB + 1, PART2, "failure"),
    ))
    _, out, _ = _run(tmp_path, checks, {PART2_JOB: LOGS_1617[PART2_JOB],
                                        PART2_JOB + 1: LOGS_1617[PART2_JOB]})
    note = out.read_text(encoding="utf-8")
    assert note.count(f"**{PART2}**") == 1
    assert note.count(FAILING_TEST) == 1


# ---------------------------------------------------------------------------
# 4. Nothing red, or nothing readable: no file, exit 0
# ---------------------------------------------------------------------------


def test_nothing_red_or_unreadable_writes_no_file(tmp_path):
    green = _write(tmp_path, "green.json", _payload(
        _check(1, "lint", "success"), _check(2, "Proof", "skipped")))
    garbage = tmp_path / "garbage.json"
    garbage.write_text("{not json", encoding="utf-8")
    not_runs = _write(tmp_path, "not-runs.json", {"message": "Bad credentials"})
    empty = tmp_path / "empty.json"
    empty.write_text("", encoding="utf-8")
    missing = tmp_path / "missing.json"
    for checks in (green, garbage, not_runs, empty, missing):
        code, out, reader = _run(tmp_path, checks, LOGS_1617)
        assert code == 0, checks.name
        assert not out.exists(), checks.name
        assert reader.asked == [], checks.name


def test_a_failed_log_that_cannot_be_read_writes_no_file(tmp_path):
    # No log, or an unreadable one: the run goes on as it does today.
    code, out, _ = _run(tmp_path, CHECK_RUNS, {SUMMARY_JOB: LOGS_1617[SUMMARY_JOB]})
    assert code == 0
    assert not out.exists()
    code, out, _ = _run(tmp_path, CHECK_RUNS, {PART2_JOB: LOGS_1617[PART2_JOB],
                                               SUMMARY_JOB: ""})
    assert code == 0
    assert not out.exists()


def test_a_stale_note_is_not_left_behind_when_nothing_is_written(tmp_path):
    out = tmp_path / "red-checks.md"
    out.write_text("# an older note\n", encoding="utf-8")
    green = _write(tmp_path, "green.json", _payload(_check(1, "lint", "success")))
    code = red_checks_note.main(
        ["--checks-file", str(green), "--repo", REPO, "--out", str(out)],
        read_log=_Logs({}))
    assert code == 0
    assert not out.exists()


def test_the_cli_exits_zero_on_an_unreadable_payload(tmp_path):
    out = tmp_path / "red-checks.md"
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--checks-file", str(tmp_path / "nope.json"),
         "--repo", REPO, "--out", str(out)],
        capture_output=True, text=True, timeout=60, check=False,
        env={**os.environ, "PATH": ""})
    assert proc.returncode == 0, proc.stderr
    assert not out.exists()


def test_the_default_reader_asks_the_jobs_endpoint_allowing_escapes(monkeypatch):
    calls = []

    class _Done:
        returncode = 0
        stdout = "log text"
        stderr = ""

    def fake_run(argv, **kwargs):
        calls.append(argv)
        return _Done()

    monkeypatch.setattr(red_checks_note.subprocess, "run", fake_run)
    assert red_checks_note.read_job_log(REPO, PART2_JOB) == "log text"
    argv = calls[0]
    assert argv[:2] == ["gh", "api"]
    assert "--allow-escape-sequences" in argv
    assert f"repos/{REPO}/actions/jobs/{PART2_JOB}/logs" in argv


def test_the_default_reader_answers_none_on_a_refused_read(monkeypatch):
    class _Refused:
        returncode = 1
        stdout = ""
        stderr = "HTTP 404"

    monkeypatch.setattr(red_checks_note.subprocess, "run",
                        lambda argv, **kwargs: _Refused())
    assert red_checks_note.read_job_log(REPO, PART2_JOB) is None


# ---------------------------------------------------------------------------
# 5. The fix workflow writes the note, and the prompt points at it
# ---------------------------------------------------------------------------


def _fix_steps():
    doc = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    return doc["jobs"]["fix"]["steps"]


def test_the_fix_workflow_writes_the_note_and_the_prompt_points_at_it():
    steps = _fix_steps()
    names = [s.get("name") for s in steps]
    inherited_at = next(i for i, s in enumerate(steps) if s.get("id") == "inherited")
    fix_at = names.index("Fix")
    assert inherited_at < fix_at, "the note is written before the agent step"

    run = steps[inherited_at]["run"]
    call_at = run.index("red_checks_note.py")
    call = run[call_at:run.index("\n", call_at)]
    assert "--checks-file /tmp/inherited-head-checks.json" in call
    assert "--inherited-file .bureau-pipeline/inherited-checks.md" in call
    assert "--out .bureau-pipeline/red-checks.md" in call
    # Every way out of the step writes the note: it is armed as an EXIT trap
    # once the head's check runs are read, before the first early exit.
    head_read_at = run.index("/tmp/inherited-head-checks.json")
    trap_at = run.rindex("trap ", 0, call_at)
    assert head_read_at < trap_at < call_at
    assert trap_at < run.index("exit 0")
    # The note never fails the step.
    assert "|| true" in call

    prompt = steps[fix_at]["with"]["prompt"]
    assert ".bureau-pipeline/red-checks.md" in prompt
    step2 = prompt[prompt.index("2. Check for failing CI"):prompt.index("2a.")]
    assert ".bureau-pipeline/red-checks.md" in step2
    assert "failed on this commit" in step2
    assert "running again" in step2
    # It is read first: before the live look.
    assert step2.index("red-checks.md") < step2.index("gh pr checks")
