"""`stable` goes back, by a person's hand, and stays back.

`promote_channel` only ever moves the channel forward, so a bad promotion could
be undone only by merging a revert and waiting for the proof. These tests hold
the go-back route of promote-channel.yml: who may use it, where it may go, that
the hold is in force before the tag moves, and that an ordinary run which was
already queued reads that hold as it stands now.

The end-to-end half runs the workflow's own `run:` blocks against a stand-in
`gh` that keeps a small repository in a file, so the order is the file's.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import channel_back  # noqa: E402
import channel_hold  # noqa: E402
import channel_record  # noqa: E402
import promote_channel as pc  # noqa: E402
import release_decision  # noqa: E402

WORKFLOW = ROOT / ".github" / "workflows" / "promote-channel.yml"
REPO = "dreadnought-foundry/bureau-pipeline"
PERSON, BOT = "octocat", "agent-bureau-bot[bot]"
A, B, C, D, SIDE = ("a" * 40, "b" * 40, "c" * 40, "d" * 40, "e" * 40)
CHAIN = [A, B, C, D]            # main, oldest first
REASON = "the sweep stopped moving cards"

FAKE_GH = r'''#!/usr/bin/env python3
import json, os, sys
path = os.environ["FAKE_STATE"]
state = json.load(open(path))
args = sys.argv[1:]
state["calls"].append({"args": args, "token": os.environ.get("GH_TOKEN", "")})
def done(value=None, code=0, err=""):
    json.dump(state, open(path, "w"))
    if value is not None:
        print(value if isinstance(value, str) else json.dumps(value))
    if err:
        print(err, file=sys.stderr)
    sys.exit(code)
def option(name):
    return args[args.index(name) + 1] if name in args else None
refuse = state.get("refuse", {})
line = " ".join(args)
if state.get("blips") and "actions/variables" in line and (
        state["hold"] or not state.get("blips_once_held")):
    state["blips"] -= 1
    done(code=1, err="HTTP 502")
for needle, err in refuse.items():
    if needle in line:
        done(code=1, err=err)
if args[:2] == ["variable", "set"]:
    state["hold"] = "" if state.get("deaf") else option("--body")
    done()
chain = state["chain"]
url = next(a for a in args if a.startswith("repos/"))
rest = url.split("/", 3)[3]
rest, _, query = rest.partition("?")
if option("--method") == "PATCH":
    state["stable"] = next(a for a in args if a.startswith("sha=")).split("=")[1]
    done({})
if option("--method") == "POST":
    state["posted"].append({"path": rest, "body": json.load(sys.stdin)})
    done({"id": 77})
if rest == "actions/variables/CHANNEL_HOLD":
    if not state["hold"]:
        done({"message": "Not Found"}, 1, "gh: Not Found (HTTP 404)")
    done(state["hold"])
if rest == "git/ref/tags/stable":
    done({"object": {"type": "commit", "sha": state["stable"]}})
if rest == "deployments":
    page = int(dict(p.split("=") for p in query.split("&"))["page"])
    done(state["records"] if page == 1 else [])
if rest.startswith("commits/"):
    want = rest.split("/")[1]
    for sha in chain + [state["side"]]:
        if want and sha.startswith(want):
            done({"sha": sha})
    if want == "main":
        done({"sha": chain[-1]})
    done(code=1, err="gh: No commit found (HTTP 422)")
if rest.startswith("compare/"):
    base, head = rest.split("/", 1)[1].split("...")
    base = chain[-1] if base == "main" else base
    if state["side"] in (base, head):
        done({"status": "diverged", "commits": [], "total_commits": 0, "files": []})
    i, j = chain.index(base), chain.index(head)
    status = "identical" if i == j else "ahead" if j > i else "behind"
    commits = [{"sha": s, "parents": [{"sha": chain[chain.index(s) - 1]}],
                "commit": {"message": "Merge change " + s[:1] + "\n\nmore",
                           "committer": {"date": "2026-12-20T00:00:00Z"}}}
               for s in chain[i + 1:j + 1]]
    done({"status": status, "commits": commits, "total_commits": len(commits),
          "files": [{"filename": ".github/workflows/reconcile.yml"},
                    {"filename": "scripts/x.py"}] if commits else []})
done(code=1, err="unexpected " + line)
'''


def record(to, frm=None, *, as_text=False, at="2026-12-20T18:00:00Z"):
    payload = {"from_sha": frm, "to_sha": to, "run_id": "1"}
    return {"id": 1, "created_at": at,
            "payload": json.dumps(payload) if as_text else payload}


class Yard:
    """One repository in a file, the stand-in `gh`, and a runner's env."""

    def __init__(self, tmp: Path, **state):
        self.tmp, self.file = tmp, tmp / "state.json"
        self.start = {"chain": CHAIN, "side": SIDE, "stable": C, "hold": "",
                      "records": [record(C, B), record(B, A, as_text=True)],
                      "posted": [], "calls": [], "refuse": {}, **state}
        self.file.write_text(json.dumps(self.start))
        (tmp / "bin").mkdir()
        gh = tmp / "bin" / "gh"
        gh.write_text(FAKE_GH)
        gh.chmod(0o755)
        self.env = {**os.environ, "PATH": f"{tmp / 'bin'}:{os.environ['PATH']}",
                    "FAKE_STATE": str(self.file), "GITHUB_REPOSITORY": REPO,
                    "GITHUB_OUTPUT": str(tmp / "out"), "GITHUB_RUN_ID": "9",
                    "GITHUB_STEP_SUMMARY": str(tmp / "summary"),
                    "CHANNEL_BACK_WAIT": "0", "BUREAU_GH_READ_BACKOFF": "0"}

    @property
    def state(self):
        return json.loads(self.file.read_text())

    def outputs(self):
        path = self.tmp / "out"
        text = path.read_text() if path.exists() else ""
        return dict(line.split("=", 1) for line in text.splitlines())

    def writes(self):
        return [c for c in self.state["calls"]
                if c["args"][:2] == ["variable", "set"] or "--method" in c["args"]]

    def summary(self):
        path = self.tmp / "summary"
        return path.read_text() if path.exists() else ""

    def go(self, *, mode="yes", sha=B, reason=REASON, by=PERSON, again=PERSON,
           seen=""):
        """The go-back job as the file orders it; (failed, everything said)."""
        said, failed, held = "", False, None
        for step in job("go-back")["steps"]:
            if "run" not in step:
                continue
            cond, out = str(step.get("if", "")), self.outputs()
            if "failure()" in cond:
                if not (failed and held == 0):
                    continue
            elif failed or ("steps.plan.outputs.go" in cond
                            and out.get("go") != "true"):
                continue
            values = {"${{ github.token }}": "workflow",
                      "${{ steps.app.outputs.token }}": "app",
                      "${{ github.event.inputs.sha }}": sha,
                      "${{ github.event.inputs.reason }}": reason,
                      "${{ github.event.inputs.go_back }}": mode,
                      "${{ github.actor }}": by,
                      "${{ github.triggering_actor }}": again,
                      "${{ vars.CHANNEL_HOLD }}": seen,
                      "${{ steps.plan.outputs.from }}": out.get("from", ""),
                      "${{ steps.plan.outputs.to }}": out.get("to", "")}
            env = {k: values[v] for k, v in (step.get("env") or {}).items()}
            ran = subprocess.run(["bash", "-e", "-c", step["run"]], cwd=ROOT,
                                 env={**self.env, **env}, text=True,
                                 capture_output=True)
            said += ran.stdout + ran.stderr
            if step.get("id") == "hold":
                held = ran.returncode
            failed = failed or (ran.returncode != 0
                                and not step.get("continue-on-error"))
        return failed, said


@pytest.fixture
def yard(tmp_path):
    return lambda **state: Yard(tmp_path, **state)


def workflow():
    return yaml.safe_load(WORKFLOW.read_text())


def job(name):
    return workflow()["jobs"][name]


# ── it goes back, held first ───────────────────────────────────────────────


def test_it_goes_back_and_the_hold_is_written_before_the_tag_moves(yard):
    y = yard()
    failed, said = y.go()
    assert not failed, said
    assert y.state["stable"] == B
    hold = y.state["hold"]
    assert hold.startswith(f"who={PERSON} since=20")
    assert f"put stable back from {C[:7]} to {B[:7]}, because: {REASON}" in hold
    kinds = ["hold" if c["args"][0] == "variable" else c["args"][c["args"].index("--method") + 1]
             for c in y.writes()]
    assert kinds[:2] == ["hold", "PATCH"]
    # The App's token holds and moves: a tag moved with the workflow's own
    # token starts no release-gate.yml.
    assert {c["token"] for c in y.writes()[:2]} == {"app"}
    out = f"gh variable delete CHANNEL_HOLD --repo {REPO}"
    assert out in said and out in y.summary()


def test_it_says_what_it_undoes_before_it_does_it(yard):
    failed, said = yard(stable=D, records=[record(D, C), record(C, B)]).go()
    assert not failed
    assert said.index("undoes 2 merged changes") < said.index("Way out")
    assert "Merge change c" in said and "Merge change d" in said
    assert "Merge change b" not in said
    assert ".github/workflows/reconcile.yml" in said and "scripts/x.py" not in said
    assert "unknown" in said and "newer data" in said


def test_it_says_what_a_run_already_going_may_meet(yard):
    _failed, said = yard().go(mode="check")
    assert "A run already going" in said


def test_a_check_moves_nothing_and_writes_nothing(yard):
    y = yard()
    failed, said = y.go(mode="check")
    assert not failed
    assert y.writes() == [] and y.state["stable"] == C
    assert "undoes 1 merged change" in said and "Check only" in said


def test_a_check_with_no_sha_lists_where_stable_has_been(yard):
    y = yard()
    failed, said = y.go(mode="check", sha="")
    assert not failed and y.writes() == []
    assert B in said and A in said and "PT" in said


# ── where it may go, and who may send it ───────────────────────────────────


@pytest.mark.parametrize("why,ask,state", [
    ("a person", {"by": BOT}, {}),
    ("a person", {"again": BOT}, {}),        # a bot re-running a person's run
    ("a person", {"by": ""}, {}),            # nobody named
    ("a reason", {"reason": "  "}, {}),
    ("name the commit", {"sha": ""}, {}),
    ("could not read", {"sha": "f" * 7}, {}),
    ("already at", {"sha": C}, {}),
    ("ahead of stable", {"sha": D}, {}),
    ("not on main", {"sha": SIDE}, {"records": [record(SIDE, A)]}),
    ("has not been on", {"sha": A}, {"records": [record(C, B)]}),
    ("could not read", {}, {"refuse": {"/deployments": "HTTP 502"}}),
    ("could not read", {}, {"refuse": {"/compare/": "HTTP 502"}}),
    ("could not read", {}, {"refuse": {"git/ref/tags": "HTTP 502"}}),
])
def test_it_refuses_and_nothing_is_written(yard, why, ask, state):
    y = yard(**state)
    failed, said = y.go(**ask)
    assert failed, "a go-back that did not happen is a red run"
    assert "::error" in said and why in said, said
    assert y.writes() == [] and y.state["stable"] == C and not y.state["hold"]


def test_a_check_that_is_refused_says_so_and_stays_green(yard):
    """A question answered with a no is not a failed run."""
    y = yard()
    failed, said = y.go(mode="check", by=BOT)
    assert not failed
    assert "::error" in said and "a person" in said
    assert y.writes() == [] and y.state["stable"] == C and not y.state["hold"]


def test_a_commit_only_ever_moved_from_counts_as_been_on(yard):
    y = yard(records=[record(C, A)])
    assert not y.go(sha=A)[0]
    assert y.state["stable"] == A


# ── a crash in between ──────────────────────────────────────────────────────


def test_a_hold_that_cannot_be_written_moves_nothing_and_says_how(yard):
    y = yard(refuse={"variable set": "HTTP 403: Resource not accessible by integration"})
    failed, said = y.go()
    assert failed and y.state["stable"] == C
    assert not any("PATCH" in c["args"] for c in y.writes())
    assert f"gh variable set CHANNEL_HOLD --repo {REPO}" in said


def test_a_hold_a_person_set_is_enough_only_when_it_reads_back_now(yard):
    """The token may not write the variable, and a person's hold is there."""
    live = "who=octocat since=2026-12-20 bad version"
    y = yard(refuse={"variable set": "HTTP 403"}, hold=live)
    failed, said = y.go(seen="who=hubot since=2026-12-01 an older hold")
    assert not failed and y.state["stable"] == B, said
    assert y.state["hold"] == live
    assert f"CHANNEL_HOLD reads: {live}" in said and "an older hold" not in said


@pytest.mark.parametrize("state", [
    {"refuse": {"variable set": "HTTP 403"}},       # cleared since, so none is live
    {"refuse": {"variable set": "HTTP 403", "actions/variables": "HTTP 403"}},
    {"refuse": {"variable set": "HTTP 502"}},
    {"refuse": {"actions/variables": "HTTP 502"}},
    {"refuse": {"variable set": "HTTP 403: API rate limit exceeded"}},
    {"deaf": True},                     # written, and never reads back
])
def test_a_hold_the_run_only_remembers_is_not_enough(yard, state):
    """The run's own `vars` may be out of date, so they are never believed."""
    y = yard(**state)
    failed, said = y.go(seen="who=octocat since=2026-12-20 cleared since")
    assert failed and y.state["stable"] == C, said
    assert not any("PATCH" in c["args"] for c in y.writes())
    assert "Automatic promotion is held" not in said


def test_a_failed_read_just_after_the_hold_is_set_is_tried_again(yard):
    y = yard(blips=2, blips_once_held=True)
    failed, said = y.go()
    assert not failed and y.state["stable"] == B, said
    assert y.state["blips"] == 0


def test_a_hold_that_was_set_and_cannot_be_read_back_says_it_may_be_set(yard):
    y = yard(blips=99, blips_once_held=True)
    failed, said = y.go()
    assert failed and y.state["stable"] == C
    assert "could not be read back" in said and "could not be set" not in said
    assert "gh variable delete CHANNEL_HOLD" in said


def test_a_hold_already_there_keeps_its_own_words(yard):
    y = yard(hold="who=hubot since=2026-12-01 release freeze")
    assert not y.go()[0]
    assert y.state["hold"].startswith("who=hubot since=2026-12-01 release freeze | who=octocat")


def test_a_move_that_fails_leaves_stable_where_it_was_and_held(yard):
    y = yard(refuse={"PATCH": "HTTP 502"})
    failed, said = y.go()
    assert failed and y.state["stable"] == C and y.state["hold"]
    assert "did NOT move" in said and "gh variable delete CHANNEL_HOLD" in said


# ── an ordinary run queued before the hold reads it now ────────────────────


def hold_now(y):
    step = next(s for s in job("promote")["steps"] if s.get("id") == "hold_now")
    ran = subprocess.run(["bash", "-e", "-c", step["run"]], cwd=ROOT, text=True,
                         env={**y.env, "GH_TOKEN": "app"}, capture_output=True)
    assert ran.returncode == 0, ran.stderr
    return y.outputs()["hold"]


def test_an_ordinary_run_reads_the_hold_as_it_stands(yard):
    y = yard()
    assert hold_now(y) == "", "no hold: the decision is handed what it always was"
    y.go()
    text = hold_now(y)
    decision = pc.evaluate(
        {"statuses": [{"context": pc.STATUS_CONTEXT, "state": "success"}]}, D,
        hold=text, ancestry="ahead", conclusion="success", branch="main")
    assert decision.outcome == pc.OUTCOME_HELD and REASON in decision.reason


def test_a_hold_that_cannot_be_read_promotes_nothing(yard):
    assert "could not be read" in hold_now(yard(refuse={"actions/variables": "HTTP 502"}))


@pytest.mark.parametrize("manual", [False, True])
def test_a_hold_that_cannot_be_read_is_not_called_a_persons_pause(yard, manual):
    text = hold_now(yard(refuse={"actions/variables": "HTTP 502"}))
    decision = pc.evaluate(
        {"statuses": [{"context": pc.STATUS_CONTEXT, "state": "success"}]}, D,
        hold=text, ancestry="ahead", conclusion="success", branch="main",
        manual=manual, trunk="behind", actor=PERSON)
    assert not decision.promote and decision.outcome == pc.OUTCOME_HOLD_UNREAD
    reading = channel_hold.Reading(True, "", [])
    reading.decision = channel_hold.Decision(decision.outcome, decision.reason, "https://run")
    step, why = channel_hold.next_step(reading, "")
    assert step == channel_hold.RERUN and "could not be read" in why
    label = channel_hold.job_label(reading)[0]
    for said in (decision.reason, why, label):
        assert "paused by hand" not in said and "held by hand" not in said
        assert "lear the hold" not in said and "clear it" not in said


def test_a_read_that_fails_once_is_tried_again(yard):
    y = yard(blips=2, hold="held by a person")
    assert hold_now(y) == "held by a person"
    assert y.state["blips"] == 0


def test_a_token_that_may_not_read_it_leaves_the_run_as_it_was(yard):
    assert hold_now(yard(refuse={"actions/variables":
                                 "Resource not accessible by integration (HTTP 403)"})) == ""


def test_the_live_hold_reaches_both_decisions():
    steps = job("promote")["steps"]
    ids = [s.get("id") for s in steps]
    proof = steps[ids.index("proof")]
    assert ids.index("app") < ids.index("hold_now") < ids.index("proof")
    assert proof["env"]["HOLD"] == "${{ steps.hold_now.outputs.hold || vars.CHANNEL_HOLD }}"
    step = steps[ids.index("hold_now")]
    assert step["if"] == steps[ids.index("app")]["if"]
    assert step["env"] == {"GH_TOKEN": "${{ steps.app.outputs.token }}"}


# ── the workflow keeps the two routes apart ────────────────────────────────


def test_the_two_jobs_never_run_together():
    promote = " ".join(str(job("promote")["if"]).split())
    back = " ".join(str(job("go-back")["if"]).split())
    assert promote.startswith("(inputs.go_back || 'no') == 'no' && (")
    assert back == ("github.event_name == 'workflow_dispatch' && "
                    "(inputs.go_back == 'check' || inputs.go_back == 'yes')")
    on = workflow().get("on", workflow().get(True))
    choice = on["workflow_dispatch"]["inputs"]["go_back"]
    assert choice["type"] == "choice" and choice["default"] == "no"
    assert choice["options"] == ["no", "check", "yes"]


def queue(go_back, by):
    """(the group, does it cancel) as GitHub reads the two expressions."""
    def value(expr):
        for theirs, ours in (("${{", ""), ("}}", ""), ("&&", " and "), ("||", " or "),
                             ("!endsWith", "not endsWith"),
                             ("inputs.go_back", repr(go_back)),
                             ("github.triggering_actor", repr(by)),
                             ("github.run_id", "'9'")):
            expr = expr.replace(theirs, ours)
        return eval(expr.strip(), {  # noqa: S307 — this repository's own file
            "endsWith": lambda text, end: text.lower().endswith(end),
            "format": lambda text, *a: text.format(*a)})
    both = workflow()["concurrency"]
    return value(both["group"]), bool(value(both["cancel-in-progress"]))


@pytest.mark.parametrize("go_back, by, group, cancels", [
    ("yes", PERSON, "promote-channel", True),
    ("yes", "github-actions[bot]", "promote-channel-check-9", False),
    ("yes", BOT, "promote-channel-check-9", False),
    ("check", PERSON, "promote-channel-check-9", False),
    ("no", PERSON, "promote-channel", False),
    ("", "github-actions[bot]", "promote-channel", False),
])
def test_only_a_persons_go_back_stops_a_run(go_back, by, group, cancels):
    """A bot's re-run of a failed go-back must not cancel the person's next
    one, nor take its place in the queue."""
    assert queue(go_back, by) == (group, cancels)


def test_the_go_back_never_reads_force_and_skips_the_proof():
    text = yaml.safe_dump(job("go-back"))
    assert "force:" not in text and "inputs.force" not in text
    assert "mirror" not in text and "unit" not in text
    assert job("go-back")["permissions"] == {"contents": "read", "deployments": "write"}


# ── the records and the watch ──────────────────────────────────────────────


def test_both_records_are_written_and_marked(yard):
    y = yard()
    y.go()
    bodies = [p["body"] for p in y.state["posted"] if p["path"] == "deployments"]
    release = next(b for b in bodies if b["task"] == channel_record.TASK)["payload"]
    assert (release["from_sha"], release["to_sha"]) == (C, B)
    assert release["went_back"] == {"by": PERSON, "reason": REASON}
    decision = next(b for b in bodies if b["task"] == release_decision.TASK)["payload"]
    assert release_decision.check_record(decision) == []
    assert decision["code"] == "rolled-back"
    for said in (PERSON, REASON, B, C):
        assert said in decision["reason"]


def test_an_ordinary_release_record_is_unchanged():
    body = channel_record.release_body(from_sha=A, to_sha=B, env={})
    assert "went_back" not in body["payload"]


def test_channel_watch_says_a_person_put_it_back(yard):
    y = yard()
    _failed, said = y.go()
    found = channel_hold.decision_in(said)
    assert found and found[0] == pc.OUTCOME_WENT_BACK
    reading = channel_hold.Reading(True, "", [])
    reading.decision = channel_hold.Decision(*found, "https://run")
    for hold in ("", y.state["hold"]):
        step, why = channel_hold.next_step(reading, hold)
        assert step == channel_hold.PERSON
        assert "put stable back" in why and REASON in why
    assert channel_hold.job_label(reading)[0] == "no failing job — paused by hand"
    assert channel_hold.PROMOTED_SHA.search(found[1]).group("sha") == B


def test_a_refusal_is_never_read_as_the_channels_newest_decision(yard):
    _failed, said = yard().go(sha=C)
    assert channel_hold.decision_in(said) is None


@pytest.mark.parametrize("doc", ["README.md", "docs/self-hosting.md"])
def test_the_command_is_written_down(doc):
    text = (ROOT / doc).read_text()
    assert "-f go_back=yes" in text and "-f go_back=check" in text
    assert "gh variable delete CHANNEL_HOLD" in text
    assert channel_back.HOLD == "CHANNEL_HOLD"
