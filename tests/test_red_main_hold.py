"""What `main` reads as, for the prelaunch red-main hold (DRE-10733).

`scripts/red_main_hold.py read` answers one of four things about a repo's
default branch: `green`, `red` (red, and its repair is in flight — the only
answer that holds anything), `unrepaired` (red, and no repair is coming) or
`unknown` (a read failed). "Red" is the release train's own reading of the
head, `release_train.fetch_checks`, so a scheduled, dispatched or
`workflow_run` run attached to the head never makes `main` red. "A repair in
flight" is Red-Main Repair's open pull request for the failing head itself, or
its unfinished run at that head.

These tests drive the real `read` against a stub `gh` on PATH, so the seam
between the two GitHub reads and the classifier is exercised as it runs —
and the token each read carries is recorded, because the merge gate's own
token cannot read the Actions API and its workflow token cannot read checks.

The second half covers the markers and `standing_hold`, the one reader of
the gate's held and lifted notes that the gate and the sweep (DRE-10737)
share.

Run: python3 -m pytest tests/test_red_main_hold.py -v
"""

from __future__ import annotations

import json
import os
import subprocess  # nosec B404 — fixed argv, our own script
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import merge_gate  # noqa: E402
import red_main_hold  # noqa: E402
import red_main_repair  # noqa: E402
import release_train  # noqa: E402

REPO = "dreadnought-foundry/example"
HEAD = "ab" * 20
OTHER = "cd" * 20
GATE = "agent-bureau-qa-bot[bot]"
REUSABLE = "dreadnought-foundry/bureau-pipeline/.github/workflows/red-main-repair.yml@stable"

CI = ".github/workflows/tests.yml"
RECONCILE = ".github/workflows/reconcile.yml"
MEDIC = ".github/workflows/medic.yml"
DEPLOY = ".github/workflows/infra-deploy.yml"
REPAIR_STUB = ".github/workflows/repair-main.yml"


def run(run_id, path, event, status="completed", conclusion="success",
        referenced=None, suite=None):
    row = {"id": run_id, "name": path.rsplit("/", 1)[-1], "path": path,
           "event": event, "status": status, "conclusion": conclusion,
           "check_suite_id": run_id if suite is None else suite, "head_sha": HEAD}
    if referenced is not None:
        row["referenced_workflows"] = [{"path": p, "sha": "ee" * 20, "ref": "refs/heads/stable"}
                                       for p in referenced]
    return row


def check(name, suite, conclusion="success", status="completed"):
    return {"name": name, "status": status, "conclusion": conclusion,
            "check_suite": {"id": suite}}


def pull(number, ref, base="main", repo=REPO):
    return {"number": number, "state": "open",
            "head": {"ref": ref, "sha": OTHER, "repo": repo and {"full_name": repo}},
            "base": {"ref": base, "repo": {"full_name": REPO}}}


# `main` as a push left it: one CI run, every check green.
GREEN_RUNS = [run(1, CI, "push")]
GREEN_CHECKS = [check("unit", 1), check("lint", 1)]
# The same push, with one of its checks failed.
RED_CHECKS = [check("unit", 1, "failure"), check("lint", 1)]


def repair_run(run_id=50, status="in_progress", referenced=(REUSABLE,), event="workflow_run"):
    return run(run_id, REPAIR_STUB, event, status=status,
               conclusion=None if status != "completed" else "success",
               referenced=list(referenced) if referenced is not None else None)


GH_STUB = r'''#!/usr/bin/env python3
import json, os, sys

args = sys.argv[1:]
with open(os.environ["RMH_LOG"], "a") as fh:
    fh.write(json.dumps({"args": args, "token": os.environ.get("GH_TOKEN", "")}) + "\n")
fx = json.load(open(os.environ["RMH_FIXTURE"]))
path = [a for a in args[1:] if "/" in a and not a.startswith("-")][0]
for part in fx.get("fail", []):
    if part in path:
        sys.stderr.write("HTTP 502: Bad Gateway\n")
        sys.exit(1)
if "/branches/" in path:
    print(fx["head"])
elif "check-runs" in path:
    for row in fx["check_runs"]:
        print(json.dumps(row))
elif "actions/runs" in path:
    if "--paginate" in args:
        for row in fx["workflow_runs"]:
            print(json.dumps(row))
    else:
        # One page only, as GitHub answers a read that does not paginate.
        page = fx["workflow_runs"][:fx.get("page") or len(fx["workflow_runs"])]
        print(json.dumps({"total_count": len(fx["workflow_runs"]),
                          "workflow_runs": page}))
elif "/pulls?" in path:
    if "--paginate" in args:
        for row in fx.get("pulls", []):
            print(json.dumps(row, ensure_ascii=False))
    else:
        print(json.dumps(fx.get("pulls", [])[:100]))
else:
    sys.stderr.write("unexpected gh call: %r\n" % (args,))
    sys.exit(2)
'''


@pytest.fixture
def gh(tmp_path, monkeypatch):
    """A stub `gh` on PATH. Call it with the fixture; it answers the reads
    and returns the log of every call, each with the token it carried."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "gh").write_text(GH_STUB)
    (bin_dir / "gh").chmod(0o755)  # nosec B103 — a test stub on PATH
    log = tmp_path / "gh.log"
    log.write_text("")
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("RMH_LOG", str(log))
    monkeypatch.setenv("GH_TOKEN", "gate-token")

    def answer(check_runs, workflow_runs, pulls=(), fail=(), head=HEAD, page=None):
        fixture = tmp_path / "fixture.json"
        fixture.write_text(json.dumps({"head": head, "check_runs": list(check_runs),
                                       "workflow_runs": list(workflow_runs),
                                       "pulls": list(pulls), "fail": list(fail),
                                       "page": page}))
        monkeypatch.setenv("RMH_FIXTURE", str(fixture))
        return lambda: [json.loads(ln) for ln in log.read_text().splitlines() if ln]

    return answer


def read(**kw):
    return red_main_hold.read(REPO, "main", **kw)


# --------------------------------------------------------------------------
# 1. "Red" is the release train's reading: only the commit's own checks
# --------------------------------------------------------------------------
class TestRedCountsOnlyTheCommitsOwnChecks:
    NOT_ABOUT_THE_COMMIT = {
        "the Reconcile sweep (schedule)": run(2, RECONCILE, "schedule", conclusion="failure"),
        "the medic (workflow_run)": run(3, MEDIC, "workflow_run", conclusion="failure"),
        "a hand dispatch": run(4, RECONCILE, "workflow_dispatch", conclusion="failure"),
        "the release train's own file": run(5, release_train.TRAIN_WORKFLOW, "push",
                                            conclusion="failure"),
    }

    @pytest.mark.parametrize("name", sorted(NOT_ABOUT_THE_COMMIT))
    def test_a_failed_run_that_is_not_about_the_commit_reads_green(self, gh, name):
        other = self.NOT_ABOUT_THE_COMMIT[name]
        gh(GREEN_CHECKS + [check("sweep", other["id"], "failure")], GREEN_RUNS + [other])
        state = read()
        assert state.main == "green", state
        assert state.sha == HEAD
        assert state.check == ""
        assert state.repair == "none"

    def test_the_same_failure_on_a_push_run_is_red(self, gh):
        """The event filter is what kept the runs above out: the same failed
        check, produced by a push, makes `main` red (and, with no repair in
        flight, `unrepaired`)."""
        gh(GREEN_CHECKS + [check("sweep", 2, "failure")],
           GREEN_RUNS + [run(2, RECONCILE, "push", conclusion="failure")])
        assert read().main == "unrepaired"

    def test_the_answer_is_fetch_checks(self, gh, monkeypatch):
        """`main` is red exactly when the train's reading says `red`: the
        reader asks `release_train.fetch_checks` and nothing else."""
        gh(GREEN_CHECKS, GREEN_RUNS)
        for state in ("green", "pending", "absent"):
            monkeypatch.setattr(release_train, "fetch_checks",
                                lambda repo, sha, runs_token=None, s=state:
                                release_train.Checks(s, "stubbed"))
            assert read().main == "green", state
        monkeypatch.setattr(release_train, "fetch_checks",
                            lambda repo, sha, runs_token=None:
                            release_train.Checks("red", "`unit` concluded failure"))
        state = read()
        assert state.main == "unrepaired"
        assert state.check == "unit"

    def test_a_pending_check_is_not_red(self, gh):
        gh([check("unit", 1, None, "in_progress"), check("lint", 1)],
           [run(1, CI, "push", status="in_progress", conclusion=None)])
        assert read().main == "green"

    def test_a_check_rerun_to_success_reads_green(self, gh):
        """GitHub lists the latest attempt of each check: once the failed
        `unit` is re-run green, the head is green."""
        gh(GREEN_CHECKS, [run(1, CI, "push")])
        assert read().main == "green"

    def test_check_names_the_first_failing_check(self, gh):
        gh([check("lint", 1), check("unit", 1, "failure"), check("e2e", 1, "timed_out")],
           GREEN_RUNS)
        assert read().check == "unit"


# --------------------------------------------------------------------------
# 2. A repair in flight, and when there is none
# --------------------------------------------------------------------------
class TestARepairInFlight:
    @pytest.mark.parametrize("ref", [
        f"repair/DRE-1-{HEAD[:12]}",
        f"repair/{HEAD}-2",
        f"repair/DRE-1-{HEAD[:12]}-2",
        f"repair/{HEAD}",
    ])
    def test_an_open_repair_pull_request_for_the_head_reads_red(self, gh, ref):
        gh(RED_CHECKS, GREEN_RUNS, pulls=[pull(77, ref)])
        state = read()
        assert state.main == "red", state
        assert state.repair == "#77"
        assert state.check == "unit"
        assert state.sha == HEAD

    def test_a_stalled_repair_keeps_the_hold(self, gh):
        """Its runs at the head are all done and its own checks failed: the
        open pull request is still the repair, and nothing else is coming."""
        gh(RED_CHECKS, GREEN_RUNS + [repair_run(status="completed")],
           pulls=[pull(77, f"repair/DRE-1-{HEAD[:12]}")])
        assert read().main == "red"

    def test_a_repair_for_another_commit_holds_nothing(self, gh):
        gh(RED_CHECKS, GREEN_RUNS, pulls=[pull(77, f"repair/DRE-1-{OTHER[:12]}")])
        state = read()
        assert state.main == "unrepaired", state
        assert state.repair == "none"

    def test_the_head_match_is_red_main_repairs_own(self, gh, monkeypatch):
        """Matched through `red_main_repair._sha_record_re`, imported: a
        record that matches nothing finds no repair."""
        gh(RED_CHECKS, GREEN_RUNS, pulls=[pull(77, f"repair/DRE-1-{HEAD[:12]}")])
        monkeypatch.setattr(red_main_repair, "_sha_record_re",
                            lambda sha: __import__("re").compile(r"^$never"))
        assert read().main == "unrepaired"

    @pytest.mark.parametrize("repo", ["someone/else", None])
    def test_another_repair_pull_request_is_not_the_repair(self, gh, repo):
        gh(RED_CHECKS, GREEN_RUNS, pulls=[pull(77, f"repair/{HEAD}", repo=repo)])
        state = read()
        assert (state.main, state.repair) == ("unrepaired", "none")

    def test_ours_is_found_behind_another(self, gh):
        ref = f"repair/{HEAD}"
        gh(RED_CHECKS, GREEN_RUNS, pulls=[pull(78, ref, repo="someone/else"), pull(77, ref)])
        state = read()
        assert (state.main, state.repair) == ("red", "#77")

    def test_one_that_does_not_say_is_unknown(self, gh):
        unsaid = pull(77, f"repair/{HEAD}")
        del unsaid["head"]["repo"]
        gh(RED_CHECKS, GREEN_RUNS, pulls=[unsaid])
        state = read()
        assert (state.main, state.sha, state.repair) == ("unknown", HEAD, "none")
        assert "#77" in state.reason

    def test_the_repair_past_the_first_page_is_found(self, gh):
        newer = [pull(1000 + n, f"agent/DRE-{n}-x", repo="someone/else") for n in range(100)]
        calls = gh(RED_CHECKS, GREEN_RUNS, pulls=[*newer, pull(77, f"repair/{HEAD}")])
        state = read()
        assert (state.main, state.repair) == ("red", "#77")
        (listing,) = [c["args"] for c in calls() if any("/pulls?" in a for a in c["args"])]
        assert "--paginate" in listing

    @pytest.mark.parametrize("mark", ["\x85", "\u2028", "\u2029"])
    def test_a_row_is_one_line_whatever_its_text_holds(self, gh, mark):
        row = {**pull(78, "agent/DRE-1-x"), "body": f"one{mark}two"}
        for pulls in ([row, pull(77, f"repair/{HEAD}")], [pull(77, f"repair/{HEAD}"), row]):
            gh(RED_CHECKS, GREEN_RUNS, pulls=pulls)
            state = read()
            assert (state.main, state.repair) == ("red", "#77"), state

    @pytest.mark.parametrize("head", [None, {}, {"ref": None}, {"ref": ""}, {"ref": 7}, "x"])
    def test_one_without_a_branch_name_is_unknown(self, gh, head):
        gh(RED_CHECKS, GREEN_RUNS, pulls=[{**pull(77, "x"), "head": head}])
        state = read()
        assert (state.main, state.sha, state.repair) == ("unknown", HEAD, "none")
        assert "#77" in state.reason

    def test_another_branch_that_does_not_say_changes_nothing(self, gh):
        unsaid = pull(77, "agent/DRE-1-x")
        del unsaid["head"]["repo"], unsaid["base"]["repo"]
        gh(RED_CHECKS, GREEN_RUNS, pulls=[unsaid])
        assert read().main == "unrepaired"

    def test_a_pull_request_on_another_prefix_is_not_a_repair(self, gh):
        gh(RED_CHECKS, GREEN_RUNS, pulls=[pull(77, f"agent/DRE-1-{HEAD[:12]}")])
        assert read().main == "unrepaired"

    def test_an_unfinished_repair_run_at_the_head_reads_red(self, gh):
        gh(RED_CHECKS, GREEN_RUNS + [repair_run(run_id=901)])
        state = read()
        assert state.main == "red", state
        assert state.repair == "run 901"

    def test_a_repair_run_past_the_first_page_is_still_found(self, gh):
        """GitHub answers at most 100 runs a page, and a head that has sat a
        while carries more: the repair's run is looked for on every page, so
        a hundred newer runs at the head never hide it and the hold never
        fails open (vendor-boundaries question 4)."""
        newer = [run(1000 + i, RECONCILE, "schedule") for i in range(100)]
        gh(RED_CHECKS, GREEN_RUNS + newer + [repair_run(run_id=904)], page=100)
        state = read()
        assert state.main == "red", state
        assert state.repair == "run 904"

    def test_a_queued_repair_run_counts_too(self, gh):
        gh(RED_CHECKS, GREEN_RUNS + [repair_run(run_id=902, status="queued")])
        assert read().repair == "run 902"

    def test_the_pull_request_is_named_before_a_run(self, gh):
        gh(RED_CHECKS, GREEN_RUNS + [repair_run(run_id=903)],
           pulls=[pull(78, f"repair/{HEAD}")])
        assert read().repair == "#78"

    @pytest.mark.parametrize("name,row", [
        ("completed", repair_run(status="completed")),
        ("not a workflow_run", repair_run(event="push")),
        ("no referenced_workflows", repair_run(referenced=None)),
        ("another reusable", repair_run(referenced=(
            "dreadnought-foundry/bureau-pipeline/.github/workflows/agent-fix.yml@stable",))),
        ("a look-alike file", repair_run(referenced=(
            "dreadnought-foundry/bureau-pipeline/.github/workflows/not-red-main-repair.yml@stable",))),
    ])
    def test_a_run_that_is_not_an_unfinished_repair_is_not_counted(self, gh, name, row):
        gh(RED_CHECKS, GREEN_RUNS + [row])
        assert read().main == "unrepaired", name

    def test_a_failing_deploy_on_push_with_no_repair_is_unrepaired(self, gh):
        """A workflow Red-Main Repair does not watch, such as DRE-10488's
        infra-deploy.yml on push: red, and nothing is coming."""
        gh(GREEN_CHECKS + [check("deploy", 6, "failure")],
           GREEN_RUNS + [run(6, DEPLOY, "push", conclusion="failure")])
        state = read()
        assert state.main == "unrepaired", state
        assert state.check == "deploy"


# --------------------------------------------------------------------------
# 3. A failed read is unknown
# --------------------------------------------------------------------------
class TestAFailedReadIsUnknown:
    @pytest.mark.parametrize("part", ["/branches/", "check-runs", "actions/runs", "/pulls?"])
    def test_each_read(self, gh, part):
        gh(RED_CHECKS, GREEN_RUNS + [repair_run()],
           pulls=[pull(77, f"repair/{HEAD}")], fail=[part])
        state = read()
        assert state.main == "unknown", (part, state)
        assert state.repair == "none"
        assert state.reason

    def test_a_head_that_is_not_a_sha(self, gh):
        gh(RED_CHECKS, GREEN_RUNS, head="not-a-sha")
        assert read().main == "unknown"

    def test_no_default_branch_reads_nothing(self, gh):
        log = gh(RED_CHECKS, GREEN_RUNS)
        assert red_main_hold.read(REPO, "").main == "unknown"
        assert log() == []


# --------------------------------------------------------------------------
# 4. Each read once, each with the token that can make it
# --------------------------------------------------------------------------
class TestTheReads:
    def test_the_reads_and_their_paths(self, gh):
        log = gh(RED_CHECKS, GREEN_RUNS, pulls=[pull(77, f"repair/{HEAD}")])
        read()
        paths = [next(a for a in c["args"][1:] if "/" in a and not a.startswith("-"))
                 for c in log()]
        assert paths[0] == f"repos/{REPO}/branches/main"
        assert f"repos/{REPO}/commits/{HEAD}/check-runs?per_page=100" in paths
        assert f"repos/{REPO}/pulls?state=open&base=main&per_page=100" in paths
        assert paths.count(f"repos/{REPO}/actions/runs?head_sha={HEAD}&per_page=100") == 2
        assert len(paths) == 5

    def test_a_green_main_reads_no_repair(self, gh):
        log = gh(GREEN_CHECKS, GREEN_RUNS)
        read()
        assert not any("/pulls?" in " ".join(c["args"]) for c in log())

    def test_the_actions_reads_carry_the_actions_token(self, gh):
        """The gate's qa-bot token cannot read the Actions API and the
        workflow token cannot read checks or pull requests, so each read is
        made as the one that can."""
        log = gh(RED_CHECKS, GREEN_RUNS, pulls=[pull(77, f"repair/{HEAD}")])
        assert read(actions_token="workflow-token").main == "red"
        for call in log():
            joined = " ".join(call["args"])
            want = "workflow-token" if "actions/runs" in joined else "gate-token"
            assert call["token"] == want, call

    def test_with_no_actions_token_every_read_is_the_ambient_one(self, gh):
        log = gh(RED_CHECKS, GREEN_RUNS)
        read()
        assert {c["token"] for c in log()} == {"gate-token"}


class TestTheCommandLine:
    def run_cli(self, *extra, env=None):
        return subprocess.run(  # nosec B603 — fixed argv, our own script
            [sys.executable, str(ROOT / "scripts" / "red_main_hold.py"), *extra],
            capture_output=True, text=True, env={**os.environ, **(env or {})})

    @pytest.mark.parametrize("case,expect", [
        ("green", "green"), ("red", "red"), ("unrepaired", "unrepaired"), ("unknown", "unknown"),
    ])
    def test_read_prints_four_lines_and_exits_0(self, gh, case, expect):
        runs = GREEN_RUNS
        pulls = []
        checks = RED_CHECKS
        fail = []
        if case == "green":
            checks = GREEN_CHECKS
        elif case == "red":
            pulls = [pull(77, f"repair/DRE-1-{HEAD[:12]}")]
        elif case == "unknown":
            fail = ["check-runs"]
        gh(checks, runs, pulls=pulls, fail=fail)
        proc = self.run_cli("read", "--repo", REPO, "--default-branch", "main")
        assert proc.returncode == 0, proc.stderr
        out = dict(ln.split("=", 1) for ln in proc.stdout.splitlines() if "=" in ln)
        assert out["main"] == expect
        assert set(out) >= {"main", "sha", "check", "repair"}
        if case != "unknown":
            assert out["sha"] == HEAD
        assert out["repair"] == ("#77" if case == "red" else "none")
        assert out["check"] == ("" if case == "green" else ("unit" if case != "unknown" else ""))

    def test_the_actions_token_is_named_by_its_variable(self, gh):
        log = gh(RED_CHECKS, GREEN_RUNS)
        proc = self.run_cli("read", "--repo", REPO, "--default-branch", "main",
                            "--actions-token-env", "WORKFLOW_TOKEN",
                            env={"WORKFLOW_TOKEN": "workflow-token"})
        assert proc.returncode == 0, proc.stderr
        tokens = {("actions/runs" in " ".join(c["args"]), c["token"]) for c in log()}
        assert tokens == {(True, "workflow-token"), (False, "gate-token")}


# --------------------------------------------------------------------------
# 5. The markers and the standing hold
# --------------------------------------------------------------------------
SHA12 = HEAD[:12]
PR_HEAD = "12" * 20


def note(body, login=GATE, cid=1):
    return {"id": cid, "user": {"login": login}, "body": body}


def held(head=PR_HEAD, sha12=SHA12, cid=1, login=GATE):
    return note(red_main_hold.held_note(head, sha12, "#77"), login, cid)


def lifted(head=PR_HEAD, sha12=SHA12, cid=2, login=GATE):
    return note(red_main_hold.lifted_note(head, sha12, f"main is green at {OTHER[:12]}"),
                login, cid)


def gate_author(comment):
    return (comment.get("user") or {}).get("login") == GATE


class TestTheMarkers:
    def test_the_contracts_spelling(self):
        assert (red_main_hold.held_marker(PR_HEAD, SHA12)
                == f"Merge gate: held while main is red @{PR_HEAD} on {SHA12}")
        assert (red_main_hold.lifted_marker(PR_HEAD, SHA12)
                == f"Merge gate: red-main hold lifted @{PR_HEAD} on {SHA12}")

    def test_the_held_note_opens_with_its_marker_and_names_the_repair(self):
        body = red_main_hold.held_note(PR_HEAD, SHA12, "run 901")
        first = body.splitlines()[0]
        assert first == (f"⏸️ Merge gate: held while main is red @{PR_HEAD} on {SHA12} — "
                         "its repair (run 901) merges first; this pull request goes back "
                         "to the gate once the hold lifts")
        assert merge_gate.opens_with_marker(body, red_main_hold.held_marker(PR_HEAD, SHA12))

    def test_the_lifted_note_opens_with_its_marker(self):
        body = red_main_hold.lifted_note(PR_HEAD, SHA12, "the repo's stage reads live")
        assert body.splitlines()[0] == (
            f"▶️ Merge gate: red-main hold lifted @{PR_HEAD} on {SHA12} — "
            "the repo's stage reads live")
        assert merge_gate.opens_with_marker(body, red_main_hold.lifted_marker(PR_HEAD, SHA12))

    def test_no_note_carries_a_verdict_marker(self):
        for body in (red_main_hold.held_note(PR_HEAD, SHA12, "#1"),
                     red_main_hold.lifted_note(PR_HEAD, SHA12, "main is green at x")):
            for marker in merge_gate.VERDICT_MARKERS:
                assert marker not in body


class TestStandingHold:
    def test_a_newest_held_note_stands(self):
        assert red_main_hold.standing_hold([held()], PR_HEAD, gate_author) == SHA12

    def test_a_newer_lifted_note_ends_it(self):
        assert red_main_hold.standing_hold([held(), lifted()], PR_HEAD, gate_author) is None

    def test_a_held_note_after_a_lift_stands_again(self):
        again = held(sha12=OTHER[:12], cid=3)
        assert (red_main_hold.standing_hold([held(), lifted(), again], PR_HEAD, gate_author)
                == OTHER[:12])

    def test_newest_is_by_comment_id_not_list_order(self):
        assert red_main_hold.standing_hold([lifted(cid=2), held(cid=1)], PR_HEAD,
                                           gate_author) is None

    def test_a_held_note_for_another_head_is_not_this_heads(self):
        assert red_main_hold.standing_hold([held(head="34" * 20)], PR_HEAD, gate_author) is None

    def test_a_note_by_someone_else_is_not_read(self):
        assert red_main_hold.standing_hold([held(login="someone")], PR_HEAD,
                                           gate_author) is None
        # ... nor does someone else's lift end the gate's hold.
        assert red_main_hold.standing_hold([held(), lifted(login="someone")], PR_HEAD,
                                           gate_author) == SHA12

    def test_a_quote_of_the_marker_is_not_a_note(self):
        quoted = note("> " + red_main_hold.held_note(PR_HEAD, SHA12, "#77"))
        mention = note("We saw " + red_main_hold.held_marker(PR_HEAD, SHA12))
        assert red_main_hold.standing_hold([quoted, mention], PR_HEAD, gate_author) is None

    def test_graphql_shaped_comments_are_read_in_order(self):
        """The sweep reads comments through GraphQL: `author.login`, a node
        id and `createdAt`."""
        def gql(body, at):
            return {"id": "IC_kw", "author": {"login": "agent-bureau-qa-bot"},
                    "body": body, "createdAt": at}
        comments = [gql(red_main_hold.held_note(PR_HEAD, SHA12, "#77"), "2026-12-18T01:00:00Z"),
                    gql(red_main_hold.lifted_note(PR_HEAD, SHA12, "w"), "2026-12-18T02:00:00Z")]
        anyone = lambda c: True  # noqa: E731
        assert red_main_hold.standing_hold(comments, PR_HEAD, anyone) is None
        assert red_main_hold.standing_hold(comments[:1], PR_HEAD, anyone) == SHA12

    def test_the_cli_prints_the_standing_sha(self, tmp_path):
        path = tmp_path / "comments.json"
        path.write_text(json.dumps([[held()]]))  # pages, as --slurp writes them
        cmd = [sys.executable, str(ROOT / "scripts" / "red_main_hold.py"), "standing",
               "--comments-file", str(path), "--head", PR_HEAD, "--author", GATE]
        proc = subprocess.run(cmd, capture_output=True, text=True)  # nosec B603
        assert proc.returncode == 0, proc.stderr
        assert proc.stdout.strip() == SHA12
        path.write_text(json.dumps([[held(), lifted()]]))
        proc = subprocess.run(cmd, capture_output=True, text=True)  # nosec B603
        assert proc.stdout.strip() == ""
        path.write_text("not json")
        proc = subprocess.run(cmd, capture_output=True, text=True)  # nosec B603
        assert proc.returncode == 0
        assert proc.stdout.strip() == ""


class TestTheLiftedWhy:
    def test_the_four_reasons(self):
        why = red_main_hold.lifted_why
        assert why("prelaunch", "green", OTHER) == f"main is green at {OTHER[:12]}"
        assert why("prelaunch", "unrepaired", OTHER) == (
            f"main is still red at {OTHER[:12]} but no repair is in flight")
        assert why("prelaunch", "unknown", "") == (
            "main could not be read, so this evaluation gated it as live")
        assert why("live", "", "") == "the repo's stage reads live"

    def test_a_stage_that_could_not_be_read_is_not_said_to_read_live(self):
        """The shell gates an unread stage as live, but the note says the read
        failed rather than claim a reading nobody made (console-honesty
        rule 2), whatever `main` was."""
        for main in ("", "red", "green"):
            assert red_main_hold.lifted_why("unread", main, OTHER) == (
                "the repo's stage could not be read, so this evaluation gated it as live")

    def test_a_hold_still_in_force_has_no_reason_to_lift(self):
        assert red_main_hold.lifted_why("prelaunch", "red", OTHER) is None
        assert red_main_hold.lifted_why("", "", "") is None
