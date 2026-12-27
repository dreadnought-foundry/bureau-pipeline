"""DRE-13625: a review that lost its sign-in starts again once by itself."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")  # reconcile reads it on import

import credential_rotation  # noqa: E402
import medic_retry  # noqa: E402
import reconcile  # noqa: E402

SHA, OTHER = "a" * 40, "b" * 40
RULE = "review-sign-in-rerun"
LOST_RULE = "review-sign-in-lost"
LOST = f"call / review\tFail if the critic never really ran\t2026-12-26T00:00:00Z {credential_rotation.log_line()}\n"
AGAIN = {"rotation": True, "workflow": "QA Review", "attempt": 1, "event": "pull_request",
         "head_sha": SHA, "tip_sha": SHA}


def workflow(name: str) -> dict:
    return yaml.safe_load((ROOT / ".github" / "workflows" / name).read_text())


# --- which runs start again ---------------------------------------------------------


def decided(tmp_path, capsys, log: str, **over) -> dict:
    f = tmp_path / "log.txt"
    f.write_text(log)
    args = {"--branch": "topic", "--workflow": "QA Review", "--run-attempt": "1", "--run-id": "7",
            "--event": "pull_request", "--head-sha": SHA, "--tip-sha": SHA, "--log": str(f),
            "--default-branch": "main", "--head-repository": "o/r", "--repository": "o/r", **over}
    medic_retry.main(["decide", *[x for pair in args.items() for x in pair]])
    return dict(line.split("=", 1) for line in capsys.readouterr().out.splitlines() if "=" in line)


@pytest.mark.parametrize("name", ["QA Review", "Verify", "QA Review #12", "Verify #12"])
def test_a_lost_sign_in_starts_the_review_again(tmp_path, capsys, name):
    out = decided(tmp_path, capsys, LOST, **{"--workflow": name})
    assert (out["retry"], out["rule"]) == ("true", RULE)


@pytest.mark.parametrize("log", [
    "",  # a record that can't be read
    "job\tstep\t2026-12-26T00:00:00Z ##[error]API Error: 429 rate_limit_error\n",
    "job\tstep\t2026-12-26T00:00:00Z ##[error]You've hit your limit, resets 8:30pm\n",
    "job\tstep\t2026-12-26T00:00:00Z ##[error]API Error: 401 OAuth token has expired\n",
    f"job\tstep\t2026-12-26T00:00:00Z the note says {credential_rotation.log_line()}\n",
])
def test_no_other_end_starts_it_again_this_way(tmp_path, capsys, log):
    assert decided(tmp_path, capsys, log)["rule"] != RULE


@pytest.mark.parametrize("change", [
    {"--run-attempt": "2"}, {"--run-attempt": ""},  # a second loss of the same run
    {"--tip-sha": OTHER}, {"--tip-sha": ""},  # a new commit, or a branch that can't be read
    {"--event": "workflow_dispatch"},
    *({"--workflow": n} for n in ("Release Gate", "Deploy", "Deploy Console", "Promote Channel",
                                  "Merge Gate", "Agent Task", "Agent Fix", "Machine Steps",
                                  "Release after Verify", "Verify release", "QA Review deploy", "Verify release #12",
                                  "QA Review #12 deploy", ""))])
def test_nothing_else_starts_again_by_this_rule(tmp_path, capsys, change):
    assert decided(tmp_path, capsys, LOST, **change)["rule"] != RULE


@pytest.mark.parametrize("name", ["QA Review", "Verify", "QA Review #12"])
@pytest.mark.parametrize("change", [
    {"--run-attempt": "2"}, {"--run-attempt": "3"}, {"--run-attempt": ""}, {"--tip-sha": ""},
    {"--event": "workflow_dispatch"}])
def test_the_rule_declines(tmp_path, capsys, name, change):
    out = decided(tmp_path, capsys, LOST, **{"--workflow": name, **change})
    assert (out["retry"], out["rule"]) == ("false", LOST_RULE)


@pytest.mark.parametrize("change, says, never", [
    ({"--run-attempt": "2"}, "started again once already", "could not be read"),
    ({"--run-attempt": ""}, "which attempt it was could not be read", "already"),
    ({"--tip-sha": ""}, "the commit its pull request stands at could not be read", "already"),
    ({"--event": "workflow_dispatch"}, "no pull request started it", "could not be read"),
    ({"--event": "workflow_dispatch", "--tip-sha": ""}, "no pull request started it", "could not be read")])
def test_the_sentence_gives_the_reason_that_held_it(tmp_path, capsys, change, says, never):
    why = decided(tmp_path, capsys, LOST, **change)["detail"]
    assert says in why and never not in why


@pytest.mark.parametrize("name, log", [("Verify", "a real crash\n"), ("CI", LOST), ("Agent Task", LOST)])
def test_every_other_run_keeps_its_one_retry(tmp_path, capsys, name, log):
    out = decided(tmp_path, capsys, log, **{"--workflow": name, "--tip-sha": ""})
    assert (out["retry"], out["rule"]) == ("true", "none")


def test_the_list_holds_the_reviewer_and_the_tester_only():
    assert medic_retry.REVIEW_WORKFLOWS == {"qa review", "verify"}


def test_every_refusal_comes_first():
    for refusal in ("parked_because", "repeat_stall", "superseded", "failed_service", "out_of_memory"):
        assert medic_retry.decide(**{refusal: "made up"}, review_again=True).retry is False


def test_a_planning_run_is_judged_as_before():
    base = dict(rotation=True, workflow="Agent Plan", card="DRE-1", run_id="7", card_read=True)
    assert not medic_retry.review_starts_again(**{**AGAIN, "workflow": "Agent Plan"})
    assert medic_retry.decide(**base, attempt=2).rule == medic_retry.RULE_ROTATION


# --- the medic's jobs -------------------------------------------------------------------


def holds(expression: str, *, rule: str, infra: str = "true", current: str = "true",
          latest: str = "", name: str = "QA Review", attempt: int = 1, retry: str = "true") -> bool:
    """One `if:` of medic.yml, evaluated."""
    text = " ".join(expression.split())
    for key, value in {
        "github.event.workflow_run.head_repository.full_name": "o/r", "github.repository": "o/r",
        "github.event.workflow_run.conclusion": "failure",
        "github.event.workflow_run.run_attempt": attempt, "github.event.workflow_run.name": name,
        "needs.classify.outputs.rule": rule, "needs.classify.outputs.infra_crash": infra,
        "needs.classify.outputs.class": "critic_infra_crash", "needs.classify.outputs.limit": "false",
        "needs.classify.outputs.card": "DRE-1",
        "needs.classify.outputs.retry": retry, "steps.current.outputs.current": current,
        "steps.current.outputs.latest": latest,
    }.items():
        text = text.replace(key, repr(value))
    return bool(eval(text.replace("&&", " and ").replace("||", " or ")))  # noqa: S307 — our own workflow


def test_the_medic_starts_it_again_and_writes_no_reviewer_down_note():
    jobs = workflow("medic.yml")["jobs"]
    assert holds(jobs["retry"]["if"], rule=RULE)
    assert not holds(jobs["backoff"]["if"], rule=RULE)
    # Any other review that could not run: as before.
    assert not holds(jobs["retry"]["if"], rule="none")
    assert holds(jobs["backoff"]["if"], rule="none")


def test_it_starts_only_while_the_failed_attempt_is_the_newest():
    steps = {s.get("name"): s for s in workflow("medic.yml")["jobs"]["retry"]["steps"]}
    assert holds(steps["Is the failed attempt still the newest?"]["if"], rule=RULE)
    rerun = steps["Rerun failed jobs once"]["if"]
    assert holds(rerun, rule=RULE)
    assert not holds(rerun, rule=RULE, current="false", latest="2")
    assert not holds(rerun, rule=RULE, current="false", latest="unread")
    # A plan run, and every other workflow, as before.
    assert holds(rerun, rule="none", current="", name="CI")
    assert holds(rerun, rule="none", current="false", latest="unread", name="Agent Plan")
    assert not holds(rerun, rule="none", current="false", latest="3", name="Agent Plan")


@pytest.mark.parametrize("tip, starts", [(SHA, True), (OTHER, False), ("", False), (None, False)])
@pytest.mark.parametrize("rule", [RULE, "none"])
def test_the_start_step(tmp_path, rule, tip, starts):
    [rerun] = [s for s in workflow("medic.yml")["jobs"]["retry"]["steps"]
               if s.get("name") == "Rerun failed jobs once"]
    for key, value in {"RULE": "needs.classify.outputs.rule",
                       "HEAD_SHA": "github.event.workflow_run.head_sha",
                       "HEAD_BRANCH": "github.event.workflow_run.head_branch"}.items():
        assert rerun["env"][key] == f"${{{{ {value} }}}}"
    gh = tmp_path / "gh"
    answer = "exit 1" if tip is None else f"echo '{tip}'"
    gh.write_text(f'#!/bin/bash\necho "$@" >> "{tmp_path}/calls"\n[ "$1" = api ] || exit 0\n{answer}\n')
    gh.chmod(0o755)
    done = subprocess.run(["bash", "-ec", re.sub(r"\$\{\{[^}]*\}\}", "7", rerun["run"])],
                          capture_output=True, text=True, env={
        **os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "RULE": rule, "HEAD_SHA": SHA,
        "HEAD_BRANCH": "agent/DRE-1-x", "GITHUB_REPOSITORY": "o/r"})
    assert done.returncode == 0, done.stderr
    calls = (tmp_path / "calls").read_text().splitlines()
    # Every other rule starts its run as before, and asks nothing.
    assert any(c.startswith("run rerun 7") for c in calls) is (starts or rule == "none")
    assert calls[0].startswith("api " if rule == RULE else "run rerun")


@pytest.mark.parametrize("name, infra", [("QA Review", "true"), ("Verify", "false")])
def test_which_jobs_run_for_the_rule(name, infra):
    jobs = workflow("medic.yml")["jobs"]
    for attempt in (2, 3):
        said = {j: holds(jobs[j]["if"], rule=LOST_RULE, infra=infra, name=name, attempt=attempt, retry="false")
                for j in ("retry", "diagnose", "backoff", "retry_declined")}
        assert said == {"retry": False, "diagnose": False, "backoff": True, "retry_declined": False}
    for job, want in {"retry": False, "retry_declined": False, "backoff": infra == "true"}.items():
        assert holds(jobs[job]["if"], rule=LOST_RULE, infra=infra, name=name, retry="false") is want
    assert not holds(jobs["backoff"]["if"], rule="none", infra=infra, name=name, attempt=2)


@pytest.mark.parametrize("rule, attempt, renewed, says", [
    (LOST_RULE, "2", "true", "lost-again-note"), (LOST_RULE, "2", "false", "lost-again-note"),
    (LOST_RULE, "1", "true", "renewed-note"), ("none", "1", "true", "renewed-note")])
def test_which_note_the_medic_leaves(tmp_path, rule, attempt, renewed, says):
    [note] = [s for s in workflow("medic.yml")["jobs"]["backoff"]["steps"] if s.get("run")]
    assert note["env"]["RULE"] == "${{ needs.classify.outputs.rule }}"
    assert note["env"]["RUN_ATTEMPT"] == "${{ github.event.workflow_run.run_attempt }}"
    python = tmp_path / "python3"
    python.write_text(f'#!/bin/bash\necho "$@" >> "{tmp_path}/calls"\n')
    python.chmod(0o755)
    subprocess.run(["bash", "-ec", note["run"]], check=True, capture_output=True, env={
        **os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "RULE": rule, "RUN_ATTEMPT": attempt,
        "RENEWED_MID_REVIEW": renewed, "CLASSIFIED_CARD": "DRE-1", "CLASS": "environment_crash",
        "SIGNATURE": "credential-refused", "RUN_URL": "u", "HEAD_SHA": SHA, "HEAD_BRANCH": "agent/DRE-1-x",
        "CHECK": "c", "MEANING": "m"})
    [call] = (tmp_path / "calls").read_text().splitlines()
    assert call.split()[1] == says


def test_the_note():
    import reviewer_down
    import reviewer_environment

    note = reviewer_environment.lost_again_note("https://github.com/o/other/actions/runs/7")
    [seen] = reviewer_down.witness_from_comments("o/r", "DRE-1", [{"body": note, "createdAt": "2026-12-26T00:00:00Z"}])
    assert (seen.repo, seen.kind) == ("other", reviewer_down.COULD_NOT_RUN)
    assert "rate limit" not in note and reviewer_environment.evidence_for_head([note], SHA) == []


# --- the job itself --------------------------------------------------------------------------


@pytest.mark.parametrize("name, again", [
    ("qa-review.yml", ("Clear stale verdict before retry", "Back off before the critic retry",
                       "Gate critic result (attempt 2)")),
    ("verify.yml", ("Clear stale verdict before retry", "Back off before the verifier retry",
                    "Verifier run (retry)", "Gate verifier result (attempt 2)"))])
def test_a_lost_sign_in_skips_the_wait_and_the_second_try(name, again):
    steps = [s for job in workflow(name)["jobs"].values() for s in job.get("steps") or []]
    first = [s for s in steps if "steps.gate1.outputs.real != 'true'" in str(s.get("if"))
             and "steps.gate2" not in str(s.get("if"))]
    assert {s["name"] for s in first} >= set(again)
    for s in first:
        # After any other failure the word is empty, and the second try is made as before.
        assert "steps.gate1.outputs.rotation != 'true'" in s["if"], s["name"]


@pytest.mark.parametrize("name", ["qa-review.yml", "verify.yml"])
@pytest.mark.parametrize("first, second, lost", [
    ("true", "", True), ("", "true", True), ("", "", False), ("false", "false", False)])
def test_the_failed_steps_log_says_so_in_the_line_the_medic_reads(tmp_path, name, first, second, lost):
    steps = [s for job in workflow(name)["jobs"].values() for s in job.get("steps") or []]
    [fails] = [s for s in steps if "steps.gate2.outputs.real != 'true'" in str(s.get("if"))
               and "exit 1" in str(s.get("run"))]
    for n in "12":
        assert fails["env"][f"A{n}_ROTATION"] == f"${{{{ steps.gate{n}.outputs.rotation }}}}"
    (tmp_path / ".bureau-pipeline").symlink_to(ROOT)
    done = subprocess.run(["bash", "-ec", fails["run"]], cwd=tmp_path, capture_output=True, text=True, env={
        **os.environ, "PIPELINE_DIR": str(ROOT), "A1_OUTCOME": "crash", "A1_ROTATION": first,
        "A1_TURNS": "9", "A2_OUTCOME": "crash" if second else "", "A2_ROTATION": second, "A2_TURNS": "9"})
    assert done.returncode == 1
    assert credential_rotation.in_log(done.stdout) is lost


@pytest.mark.parametrize("result, lost", [
    ("API Error: 401 OAuth access token has been revoked", True),
    ("API Error: 401 OAuth token has expired", False),
    ("API Error: 429 rate_limit_error", False), ("it was revoked, I think", False)])
@pytest.mark.parametrize("attempt", [1, 2])
def test_the_testers_gate_says_when_the_sign_in_was_lost(tmp_path, result, lost, attempt):
    [gate] = [s for job in workflow("verify.yml")["jobs"].values() for s in job.get("steps") or []
              if s.get("name") == f"Gate verifier result (attempt {attempt})"]
    ran = tmp_path / "ran.json"
    ran.write_text(json.dumps([{"type": "result", "is_error": True, "result": result, "num_turns": 9}]))
    shell = re.sub(r"\$\{\{[^}]*execution_file[^}]*\}\}", str(ran), gate["run"])
    assert "${{" not in shell
    (tmp_path / ".bureau-pipeline").symlink_to(ROOT)
    out = tmp_path / "output"
    out.write_text("")
    done = subprocess.run(["bash", "-ec", shell.replace("/tmp/", f"{tmp_path}/")], cwd=tmp_path,
                          env={**os.environ, "GITHUB_OUTPUT": str(out)}, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert ("rotation=true" in out.read_text().split()) is lost
    assert "real=false" in out.read_text().split()


# --- the sweep ------------------------------------------------------------------------------------


NOW = datetime(2026, 12, 26, 12, tzinfo=UTC)


@pytest.fixture
def runs(monkeypatch):
    run = {"attempt": 1, "event": "pull_request", "updatedAt": "2026-12-26T11:55:00Z", "log": LOST}

    def read(args):
        if args[:2] == ("run", "list"):
            return json.dumps([{"databaseId": 7, "status": "completed", "conclusion": "failure",
                                "createdAt": "2026-12-26T11:00:00Z",
                                **{k: v for k, v in run.items() if k != "log"}}]), None
        assert "--log-failed" in args
        return run["log"], None if run["log"] is not None else "rc=1: no"
    monkeypatch.setattr(reconcile, "_actions_read", read)
    monkeypatch.setattr(reconcile, "review_workflow", lambda: "qa-review.yml")
    return run


def test_the_sweep_leaves_it_to_the_medic_for_a_while(runs):
    assert reconcile._lost_sign_in_at_head(SHA, NOW) == ("7", reconcile.MEDICS_TURN)
    later = NOW + timedelta(minutes=reconcile.REVIEW_MEDIC_MINUTES)
    assert reconcile._lost_sign_in_at_head(SHA, later) == ("7", reconcile.SWEEPS_TURN)


@pytest.mark.parametrize("log, then", [(LOST, "LOST_AGAIN"), (None, "LOG_UNREAD")])
@pytest.mark.parametrize("change", [{"attempt": 2}, {"attempt": 3}, {"attempt": 2, "event": "workflow_dispatch"}])
def test_whose_turn_it_is(runs, change, log, then):
    runs.update(change, log=log)
    assert reconcile._lost_sign_in_at_head(SHA, NOW) == ("7", getattr(reconcile, then))


@pytest.mark.parametrize("change", [
    {"event": "workflow_dispatch"}, {"log": ""}, {"log": None}, {"log": "a real crash\n"},
    {"attempt": 2, "log": "a real crash\n"}, {"attempt": None}, {"updatedAt": ""}])
def test_everything_else_is_an_ordinary_crash(runs, change):
    runs.update(change)
    assert reconcile._lost_sign_in_at_head(SHA, NOW) is None


@pytest.fixture
def sweep(monkeypatch):
    """The recovery pass over one pull request whose review has crashed."""
    pr = {"number": 1, "headRefName": "agent/DRE-1-x", "headRefOid": SHA, "comments": [],
          "isDraft": False, "mergeStateStatus": "CLEAN"}
    done: list = []
    for name, value in {
        "_every_open_pr": lambda *a: [pr], "board_read_cards": lambda: [],
        "_newest_repo_verdict": lambda prs: None, "_lift_stale_verdicts": lambda *a: None,
        "_review_checks_at_head": lambda sha: [("completed", "failure", "call / review")],
        "_review_dispatch_in_flight": lambda: False, "_size_refusal_at_head": lambda pr: None,
        "_settle_reviewer_down_alerts": lambda *a: None,
        "_retry_crashed_review": lambda pr, noun="": done.append("ordinary retry") or "re-ran",
        "_post_rereview_receipt": lambda pr, how="": done.append("receipt"),
        "gh_dispatch": lambda *a: done.append(a[:3]), "_head_now": lambda pr: SHA,
        "_report_crashed_review_cap": lambda pr, receipts: done.append(("report", receipts)) or "row",
    }.items():
        monkeypatch.setattr(reconcile, name, value)

    def run(lost, comments=()):
        pr["comments"] = list(comments)
        monkeypatch.setattr(reconcile, "_lost_sign_in_at_head", lambda sha: lost)
        reconcile.recover_crashed_reviews()
        assert not reconcile._write_failures
        return done
    monkeypatch.setattr(reconcile, "_write_failures", [])
    return run


def test_the_sweep_starts_nothing_while_the_medic_may(sweep):
    assert sweep(reconcile._LostSignIn("7", reconcile.MEDICS_TURN)) == []


def test_the_sweep_starts_it_when_the_medic_did_not_and_spends_no_retry(sweep):
    assert sweep(reconcile._LostSignIn("7", reconcile.SWEEPS_TURN)) == [("run", "rerun", "7")]


@pytest.mark.parametrize("now", [OTHER, ""])
def test_the_sweeps_start(sweep, monkeypatch, now):
    monkeypatch.setattr(reconcile, "_head_now", lambda pr: now)
    assert sweep(reconcile._LostSignIn("7", reconcile.SWEEPS_TURN)) == []


def test_the_sweeps_report(sweep):
    assert sweep(reconcile._LostSignIn("7", reconcile.LOST_AGAIN)) == [("report", 1)]


def test_the_sweep_waits(sweep):
    assert sweep(reconcile._LostSignIn("7", reconcile.LOG_UNREAD)) == []


@pytest.mark.parametrize("then, sent", [("LOST_AGAIN", False), ("LOG_UNREAD", False), (None, True)])
def test_the_later_resend(sweep, monkeypatch, then, sent):
    import review_resend

    monkeypatch.setattr(reconcile, "_worker_receipt_count", lambda *a, **k: 1)
    monkeypatch.setattr(reconcile, "_review_resend_decision", lambda *a: review_resend.Decision(
        review_resend.RESEND, review_resend.Cause(review_resend.REVOKED), signal="verdict"))
    monkeypatch.setattr(reconcile, "_post_pr_note", lambda *a: None)
    done = sweep(reconcile._LostSignIn("7", getattr(reconcile, then)) if then else None)
    assert ("ordinary retry" in done) is sent and ("report", 1) in done


def test_a_real_crash_after_it_still_gets_the_one_retry(sweep):
    assert sweep(None) == ["ordinary retry", "receipt"]


def test_a_refused_start_takes_the_ordinary_retry(sweep, monkeypatch):
    def refused(*a):
        raise reconcile.ReconcileWriteError("no")
    monkeypatch.setattr(reconcile, "gh_dispatch", refused)
    assert sweep(reconcile._LostSignIn("7", reconcile.SWEEPS_TURN)) == ["ordinary retry", "receipt"]
