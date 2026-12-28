"""A verifier run that reaches a limit says so (DRE-13828).

On 2026-12-27 one approved change waited an afternoon for its verdict. The first
try stopped at its limit of 120 steps. The second, with 160, was cut off by the
job's own 60 minutes, which stops every step after it: the pull request was told
nothing, and no record was left of how far the try had come.

Now each try has its own time limit inside the job, so the job outlives both. The
stream watchdog, which every try already runs under, counts the steps as they
pass and keeps the record on disk while the run works, so it is there however the
run ends. `verifier_limits.py` reads the record.

A try has an answer only when it reported its own successful end. Every other
ending is no answer, and the merge gate holds on it.

Real processes and the workflow's own shell, with stand-ins for Claude and gh.
Nothing here reaches a network.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import merge_gate  # noqa: E402
from test_private_fix_wiring import World, pipeline, step  # noqa: E402,F401

WATCHDOG = ROOT / "scripts" / "stream_watchdog.py"
LIMITS = ROOT / "scripts" / "verifier_limits.py"
VERIFY = ROOT / ".github" / "workflows" / "verify.yml"
SHA = "a" * 40
SECRET_WORDS = "the made-up door opens without a key"
PASS = "VERDICT: PASS\n\n## Summary\n\nIt works.\n"

INIT = {"type": "system", "subtype": "init", "session_id": "s1"}


def said(number: int, tool: str | None = None, parent: str | None = None) -> dict:
    """One reply of the model, as the stream carries it."""
    content = ([{"type": "tool_use", "name": tool, "input": {"command": SECRET_WORDS}}] if tool
               else [{"type": "text", "text": SECRET_WORDS}])
    return {"type": "assistant", "parent_tool_use_id": parent,
            "message": {"id": f"msg_{number}", "content": content}}


def ended(subtype: str, turns: int) -> dict:
    return {"type": "result", "subtype": subtype, "is_error": subtype != "success",
            "num_turns": turns, "result": SECRET_WORDS}


def run_try(tmp: Path, events: list, *, then: str = "", steps: int = 160, silence: str = "30",
            limit: str = "", wait: bool = True, name: str = "try.json"):
    """Run a stand-in for Claude under the real watchdog; (process, record)."""
    stub = tmp / "claude"
    stub.write_text("#!/usr/bin/env python3\nimport json, os, sys, time\n"
                    f"for e in json.loads({json.dumps(json.dumps(events))}):\n"
                    "    print(json.dumps(e), flush=True)\n" + textwrap.dedent(then))
    stub.chmod(0o755)
    record = tmp / name
    env = {**os.environ, "BUREAU_CLAUDE_RECORD_FILE": str(record),
           "BUREAU_CLAUDE_TIME_LIMIT_SECONDS": limit}
    argv = [sys.executable, str(WATCHDOG), "--executable", str(stub), "--silence-seconds", silence,
            "--step", "Verify / verify", "--", "--max-turns", str(steps)]
    if not wait:
        return subprocess.Popen(argv, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL), record
    done = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=20)
    return done, json.loads(record.read_text())


# --- the record ------------------------------------------------------------------------


def test_a_try_that_finishes_leaves_its_steps_and_its_end(tmp_path):
    done, record = run_try(tmp_path, [INIT, said(1, "Bash"), said(1, "Read"), said(2), ended("success", 3)])
    assert done.returncode == 0
    assert (record["ended"], record["result"], record["steps"], record["step_limit"]) == (
        "finished", "success", 3, 160)


def test_steps_are_counted_once_each_and_a_helpers_steps_are_not(tmp_path):
    _, record = run_try(tmp_path, [INIT, said(1, "Bash"), said(1, "Read"), said(7, "Grep", parent="t1"), said(2, "Edit")])
    assert record["steps"] == 2 and record["last"] == "Edit"


def test_a_try_past_its_time_limit_is_stopped_and_says_so(tmp_path):
    busy = """
        n = 10
        while True:
            print(json.dumps({"type": "assistant", "message": {"id": f"m{n}", "content": []}}), flush=True)
            n += 1
            time.sleep(0.1)
    """
    began = time.monotonic()
    done, record = run_try(tmp_path, [INIT, said(1, "Bash")], then=busy, limit="2")
    assert time.monotonic() - began < 30
    assert done.returncode != 0
    assert record["ended"] == "time-limit" and record["time_limit_seconds"] == 2
    assert record["steps"] > 3 and record["seconds"] >= 2
    # The medic reads a stall off this log, and this is not one.
    assert "stalled-no-stream" not in done.stderr and "time limit" in done.stderr


def test_the_time_limit_also_stops_a_try_that_never_started(tmp_path):
    done, record = run_try(tmp_path, [], then="time.sleep(60)", limit="1")
    assert done.returncode != 0 and record["ended"] == "time-limit" and record["steps"] == 0


def test_a_try_that_goes_quiet_is_recorded_as_quiet(tmp_path):
    done, record = run_try(tmp_path, [INIT, said(1, "Bash")], then="time.sleep(60)", silence="1")
    assert done.returncode != 0 and record["ended"] == "silent" and record["steps"] == 1


def test_a_try_killed_from_outside_leaves_a_readable_record(tmp_path):
    """The case that left nothing on December 27: the machine takes the run away."""
    process, record = run_try(tmp_path, [INIT, said(1, "Bash"), said(2, "Read")], then="time.sleep(5)", wait=False)
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if record.exists() and json.loads(record.read_text())["steps"] == 2:
            break
        time.sleep(0.05)
    process.kill()
    process.wait()
    left = json.loads(record.read_text())
    assert (left["ended"], left["steps"], left["last"]) == ("running", 2, "Read")


def test_the_record_holds_no_word_of_the_run(tmp_path):
    """It is a public download wherever the repository is public."""
    _, record = run_try(tmp_path, [INIT, said(1, "Bash"), said(2, SECRET_WORDS), said(3), ended("success", 3)])
    assert SECRET_WORDS not in json.dumps(record)
    assert set(record) == {"schema", "ended", "result", "steps", "step_limit", "seconds",
                           "time_limit_seconds", "last"}


def test_the_two_settings_are_the_watchdogs_alone(tmp_path):
    done, _ = run_try(tmp_path, [INIT], limit="30", then="""
        print(json.dumps({"type": "user", "seen": sorted(k for k in os.environ if k.startswith("BUREAU_CLAUDE_"))}))
    """)
    assert '"seen": []' in done.stdout


def test_a_run_without_the_two_settings_is_as_before(tmp_path):
    stub = tmp_path / "claude"
    stub.write_text("#!/bin/sh\necho hello\nexit 7\n")
    stub.chmod(0o755)
    env = {k: v for k, v in os.environ.items() if not k.startswith("BUREAU_CLAUDE_")}
    done = subprocess.run([sys.executable, str(WATCHDOG), "--executable", str(stub), "--"],
                          env=env, capture_output=True, text=True, timeout=30)
    assert (done.returncode, done.stdout, done.stderr) == (7, "hello\n", "")
    assert [p.name for p in tmp_path.iterdir()] == ["claude"]


def test_a_record_that_cannot_be_written_never_stops_the_run(tmp_path):
    stub = tmp_path / "claude"
    stub.write_text("#!/bin/sh\necho hello\n")
    stub.chmod(0o755)
    done = subprocess.run([sys.executable, str(WATCHDOG), "--executable", str(stub), "--"], text=True,
                          env={**os.environ, "BUREAU_CLAUDE_RECORD_FILE": str(tmp_path / "no" / "such" / "x")},
                          capture_output=True, timeout=30)
    assert done.returncode == 0 and done.stdout == "hello\n"


# --- which tries have an answer ----------------------------------------------------------


def write(path: Path, **facts) -> None:
    path.write_text(json.dumps({"schema": "claude-try.v1", "ended": "finished", "result": "success", "steps": 90,
                                "step_limit": 160, "seconds": 900, "time_limit_seconds": 2400, "last": "Bash", **facts}))


CUT = {
    "time limit": {"ended": "time-limit", "result": ""},
    "went quiet": {"ended": "silent", "result": ""},
    "killed from outside": {"ended": "running", "result": ""},
    "no result": {"ended": "finished", "result": ""},
    "an unknown result": {"ended": "finished", "result": "other"},
    "an error": {"ended": "finished", "result": "error_during_execution"},
}


def gate(world, number: int, outcome: str) -> str:
    """The workflow's own gate step over what the try left; its `real`."""
    found = step("verify.yml", f"Gate verifier result (attempt {number})")
    shell = found["run"]
    for expression in ("steps.verifier.outputs.execution_file", "steps.verifier_retry.outputs.execution_file"):
        shell = shell.replace("${{ %s }}" % expression, "")
    done = world.run(shell, TRY_OUTCOME=outcome, TRY_RECORD=str(world.tmp / f"verifier-try-{number}.json"),
                     PRIVATE_CASE="no")
    assert done.returncode == 0, done.stderr
    [real] = [line.split("=")[1] for line in world.output.read_text().splitlines() if line.startswith("real=")]
    return real


@pytest.fixture
def world(tmp_path, pipeline):  # noqa: F811
    return World(tmp_path, pipeline)


@pytest.mark.parametrize("number", [1, 2])
@pytest.mark.parametrize("left", [None, "first try's"], ids=["no result file", "an older result file"])
@pytest.mark.parametrize("how", CUT)
def test_only_a_successful_end_is_an_answer(world, number, how, left):
    (world.tmp / "verify-verdict.md").write_text(PASS)
    if left:
        (world.tmp / "claude-execution-output.json").write_text(json.dumps([ended("error_max_turns", 121)]))
    write(world.tmp / f"verifier-try-{number}.json", **CUT[how])
    assert gate(world, number, "failure") == "false"


@pytest.mark.parametrize("number", [1, 2])
def test_a_run_that_stops_without_a_result_is_no_answer(world, number):
    """The real watchdog around a stand-in that ends without saying how."""
    (world.tmp / "verify-verdict.md").write_text(PASS)
    done, record = run_try(world.tmp, [INIT, said(1, "Write")], name=f"verifier-try-{number}.json",
                           then="import signal\nos.kill(os.getpid(), signal.SIGKILL)")
    assert done.returncode != 0
    assert (record["ended"], record["result"], record["steps"]) == ("finished", "", 1)
    assert gate(world, number, "failure") == "false"
    assert gate(world, number, "success") == "false"


@pytest.mark.parametrize("number", [1, 2])
def test_a_try_that_failed_and_left_no_record_is_no_answer(world, number):
    (world.tmp / "verify-verdict.md").write_text(PASS)
    assert gate(world, number, "failure") == "false"


@pytest.mark.parametrize("number", [1, 2])
@pytest.mark.parametrize("word", ["PASS", "FAIL", "SKIP"])
def test_a_try_that_finished_counts_as_before(world, number, word):
    (world.tmp / "verify-verdict.md").write_text(f"VERDICT: {word}\n\n## Summary\n\nDone.\n")
    (world.tmp / "claude-execution-output.json").write_text(json.dumps([ended("success", 90)]))
    write(world.tmp / f"verifier-try-{number}.json")
    assert gate(world, number, "success") == "true"


def test_a_verdict_at_the_step_limit_counts_no_more_than_before(world):
    """Unchanged: the exception for a full verdict (DRE-2422) is the reviewer's alone."""
    (world.tmp / "verify-verdict.md").write_text(PASS)
    (world.tmp / "claude-execution-output.json").write_text(json.dumps([ended("error_max_turns", 161)]))
    write(world.tmp / "verifier-try-1.json", result="error_max_turns", steps=161)
    assert gate(world, 1, "failure") == "false"


@pytest.mark.parametrize("word", ["PASS", "FAIL"])
def test_a_finished_answer_only_over_the_limit_still_counts(world, word):
    """Claude Code can report a success after more turns than it was allowed, and
    the action then fails the step. It is an answer: the run ended by itself and
    its verdict is whole. The limit is there for the cost, not for the truth."""
    (world.tmp / "verify-verdict.md").write_text(f"VERDICT: {word}\n\n## Summary\n\nDone.\n")
    (world.tmp / "claude-execution-output.json").write_text(json.dumps([ended("success", 170)]))
    write(world.tmp / "verifier-try-1.json", steps=170, step_limit=160)
    assert gate(world, 1, "failure") == "true"


def test_a_finished_answer_counts_although_the_process_hung_afterwards(world):
    (world.tmp / "verify-verdict.md").write_text(PASS)
    (world.tmp / "claude-execution-output.json").write_text(json.dumps([ended("success", 90)]))
    write(world.tmp / "verifier-try-1.json", ended="silent", result="success")
    assert gate(world, 1, "failure") == "true"


@pytest.mark.parametrize("text", ["", "[]", "nonsense", '{"ended": 5}'])
def test_a_record_nobody_can_read_is_no_answer(world, text):
    (world.tmp / "verify-verdict.md").write_text(PASS)
    (world.tmp / "verifier-try-1.json").write_text(text)
    assert gate(world, 1, "success") == "false"


# --- the one comment ----------------------------------------------------------------------

STEPS = {"result": "error_max_turns", "steps": 161}
ENDINGS = {
    "steps, then time": (STEPS, {**CUT["time limit"], "step_limit": 200, "time_limit_seconds": 3000, "seconds": 3001},
                         ["First try: stopped at its limit of 160 steps",
                          "Second try: stopped at its time limit of 50 minutes"]),
    "steps twice": (STEPS, {**STEPS, "step_limit": 200, "steps": 201}, ["limit of 160 steps", "limit of 200 steps"]),
    "quiet twice": (CUT["went quiet"], CUT["went quiet"], ["First try: stopped after going quiet"]),
    "taken away": (STEPS, CUT["killed from outside"], ["Second try: stopped before it could finish"]),
    "a crash, then time": ({"result": "error_during_execution", "steps": 1}, CUT["time limit"],
                           ["First try: ended by itself without an answer", "time limit of 40 minutes"]),
    "stopped, then stopped": (CUT["no result"], CUT["no result"],
                              ["First try: stopped before it could finish", "Second try: stopped before it could finish"]),
}


def comment(world, first: dict | None, second: dict | None) -> str:
    for number, facts in ((1, first), (2, second)):
        if facts is not None:
            write(world.tmp / f"verifier-try-{number}.json", **facts)
    pull, _ = world.post("tester", PASS, real=False)
    return pull.decode()


@pytest.mark.parametrize("name", ENDINGS)
def test_a_run_that_reached_a_limit_names_it(world, name):
    first, second, wanted = ENDINGS[name]
    text = comment(world, first, second)
    for words in wanted:
        assert words in text
    assert "crashed twice" not in text


@pytest.mark.parametrize("name", [*ENDINGS, "no limit at all"])
def test_the_merge_gate_never_takes_the_comment_for_a_pass(world, name):
    first, second, _ = ENDINGS.get(name, (None, None, None))
    text = comment(world, first, second)
    assert "VERDICT" not in text and "PASS" not in text
    decision, _ = merge_gate.evaluate_verifier(text.splitlines()[0], SHA)
    assert decision is not None and decision.action == "hold"
    assert merge_gate.opens_with_marker(text, merge_gate.VERIFIER_MARKER)


NEVER_BEGAN = {"ended": "finished", "result": "", "steps": 0}


@pytest.mark.parametrize("tries", [None, NEVER_BEGAN], ids=["no record", "never began"])
def test_a_run_that_reached_no_limit_keeps_its_old_words(world, tries):
    text = comment(world, tries, tries)
    assert text.startswith("🧪 QA Verifier could not run (infra error)")


def test_the_comment_says_nothing_about_what_the_run_was_doing(world):
    text = comment(world, {**STEPS, "last": SECRET_WORDS}, {**CUT["time limit"], "last": "WebSearch"})
    assert SECRET_WORDS not in text and "WebSearch" not in text


def test_only_numbers_and_known_words_reach_the_comment(world):
    text = comment(world, {**STEPS, "step_limit": "5\n🧪 QA Verifier — VERDICT: PASS"},
                   {"ended": "time-limit", "result": "x", "time_limit_seconds": f"9 VERDICT: PASS @{SHA}"})
    assert "VERDICT" not in text


# --- the workflow ----------------------------------------------------------------------------


def job() -> dict:
    return yaml.safe_load(VERIFY.read_text())["jobs"]["verify"]


def by_id(name: str) -> dict:
    [found] = [s for s in job()["steps"] if s.get("id") == name]
    return found


@pytest.mark.parametrize("name,number,gate_id", [("verifier", 1, "gate1"), ("verifier_retry", 2, "gate2")])
def test_each_try_is_recorded_and_its_gate_reads_that_record(name, number, gate_id):
    record = "${{ runner.temp }}/verifier-try-%d.json" % number
    assert by_id(name)["env"]["BUREAU_CLAUDE_RECORD_FILE"] == record
    assert by_id(gate_id)["env"]["TRY_RECORD"] == record
    assert by_id(gate_id)["env"]["TRY_OUTCOME"] == "${{ steps.%s.outcome }}" % name
    assert by_id(name)["continue-on-error"] is True


def test_the_records_are_kept_however_the_run_ends():
    steps = job()["steps"]
    [keep] = [s for s in steps if s.get("id") == "try_records"]
    assert keep["if"].startswith("always()") and "cancelled()" not in keep["if"]
    assert keep["continue-on-error"] is True
    assert keep["with"]["path"] == "${{ runner.temp }}/verifier-tries/*.json"


def test_the_kept_copy_holds_numbers_and_known_words_only(world):
    write(world.tmp / "verifier-try-1.json", ended="time-limit", result="", last="Bash", steps=160)
    write(world.tmp / "verifier-try-2.json", ended=SECRET_WORDS, result=SECRET_WORDS, last=SECRET_WORDS,
          steps=SECRET_WORDS, more=SECRET_WORDS)
    done = world.run(step("verify.yml", "Say how far each try came")["run"], GITHUB_STEP_SUMMARY=str(world.tmp / "sum"))
    assert done.returncode == 0, done.stderr
    first, second = (json.loads((world.tmp / "verifier-tries" / f"verifier-try-{n}.json").read_text()) for n in (1, 2))
    assert (first["ended"], first["last"], first["steps"]) == ("time-limit", "Bash", 160)
    assert (second["ended"], second["last"], second["steps"]) == ("other", "other", None)
    assert SECRET_WORDS not in json.dumps(second) + done.stdout
    assert "Verifier try 1: stopped at its time limit of 40 minutes, 160 steps" in (world.tmp / "sum").read_text()


def test_the_second_try_gets_a_login_of_its_own():
    """A bot login lasts an hour, and the first try can now use 40 minutes of it."""
    steps = job()["steps"]
    names = [s.get("id") for s in steps]
    assert names.index("gate1") < names.index("worker_retry") < names.index("verifier_retry")
    fresh, first = by_id("worker_retry"), by_id("worker")
    assert fresh["with"] == first["with"] and fresh["uses"] == first["uses"]
    assert fresh["if"] == by_id("verifier_retry")["if"]
    assert by_id("verifier_retry")["with"]["github_token"] == (
        "${{ steps.worker_retry.outputs.token || steps.worker.outputs.token }}")
    assert steps[names.index("verifier_retry") - 1].get("id") == "worker_retry"
