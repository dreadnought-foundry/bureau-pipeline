"""A proof's setup on the sandbox, staged by a separate write identity (DRE-9733).

A PROOF card may carry one fenced `proof-stage` block: `{"stage": [<op>, …],
"cleanup": [<op>, …]}`, each op a `bot-pr` op of `config/operator-do.json` on
one declared sandbox (DRE-9835). `scripts/proof_stage.py` reads it:

    block(card_text) -> dict | None
    check_card(card_text, repo_map, card_repo, main_sha, *, sandbox=None) -> list[str]
    sandbox: reads the repository's declaration in agent-bureau
    apply(...) / cleanup(...) -> the hand-off, `$RUNNER_TEMP/proof-stage.json`

`check` wraps each list as its own plan and hands it to
`operator_do_ops.check(..., row=True)`, then adds its own four rules. It makes
no network read: a `from` written `main` is checked as `PLAN_TIME_SHA`. Only
`sandbox` reads the declaration, with the proof's read token, and only `apply`
reads the sandbox's `main` head, with the staging token it was given.

Every command here goes through a stubbed runner, so no test reaches GitHub.

Run: cd bureau-pipeline && python3 -m pytest tests/test_proof_stage.py -v
"""
from __future__ import annotations

import ast
import json
import re
import socket
import subprocess
import sys
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import operator_do_ops  # noqa: E402
import plan_proof_reach  # noqa: E402
import proof_stage  # noqa: E402

REPO_MAP = json.loads((ROOT / "config" / "repo-map.json").read_text(encoding="utf-8"))
FIXTURE = ROOT / "tests" / "fixtures" / "proof-stage-DRE-9736.md"
DEMO = "dreadnought-foundry/agent-bureau-demo"
# A declared sandbox other than DEMO, read off the map rather than pinned:
# each one is a throwaway, and pinning one hands its retirement a red main.
TRIALS = sorted(v for v in REPO_MAP.values()
                if v != DEMO and plan_proof_reach._sandbox_name(v))
assert TRIALS, "config/repo-map.json maps no declared sandbox besides " + DEMO
TRIAL = TRIALS[0]
TRIAL_SLUG = TRIAL.split("/", 1)[1]
TRIAL_OF = re.sub(r"-sandbox(?:-\d+)?$", "", TRIAL_SLUG)
SHA = "0123456789abcdef0123456789abcdef01234567"
READ_MAIN = ["gh", "api", f"repos/{DEMO}/git/ref/heads/main", "--jq", ".object.sha"]
READ_TRIAL_MAIN = ["gh", "api", f"repos/{TRIAL}/git/ref/heads/main", "--jq", ".object.sha"]
REASON = ("a proof's setup on the declared sandbox dreadnought-foundry/agent-bureau-demo, "
          "staged before the proof run observes it")
SLOT_ONE = ("the read pool picked slot 1, the staging App, so the two identities would "
            "be one App")
UNREAD_MAIN = "could not read the sandbox's main head with the staging identity"
HELD = {DEMO: {"contents": "write", "pull_requests": "write"}}

STAGE = [
    {"op": "branch-create", "repo": DEMO, "branch": "proof-stage-demo", "from": "main"},
    {"op": "file-put", "repo": DEMO, "branch": "proof-stage-demo",
     "path": "proof-stage/demo.md", "content": "SANDBOX FIXTURE\n", "message": "fixture"},
]
CLEANUP = [{"op": "branch-delete", "repo": DEMO, "branch": "proof-stage-demo"}]


def _card(stage=None, cleanup=None, prose: str | None = None, raw: str | None = None) -> str:
    """A PROOF card's title and description, the block fenced in it."""
    body = raw if raw is not None else json.dumps(
        {"stage": STAGE if stage is None else stage,
         "cleanup": CLEANUP if cleanup is None else cleanup}, indent=1)
    prose = prose if prose is not None else (
        "The staging block makes the branch `proof-stage-demo` and the file "
        "`proof-stage/demo.md` on `dreadnought-foundry/agent-bureau-demo`, and sets "
        "`PROOF_STAGE_FLAG` on it. The project is `Agent Bureau Sandbox`.")
    return f"PROOF: a staged proof\n{prose}\n\n```proof-stage\n{body}\n```\n\nMore prose.\n"


def _check(text: str, card_repo: str = "bureau-pipeline") -> list:
    return proof_stage.check_card(text, REPO_MAP, card_repo, proof_stage.PLAN_TIME_SHA)


class _Runner:
    """A command runner: the sandbox read answers `sha`, each op `codes`."""

    def __init__(self, sha: str | None = SHA, read_code: int = 0, codes=None):
        self.sha, self.read_code, self.codes = sha, read_code, list(codes or [])
        self.calls = []

    def __call__(self, argv, env):
        assert isinstance(argv, list), "a command is an argv, never a shell string"
        self.calls.append((list(argv), dict(env)))
        if argv == READ_MAIN:
            return self.read_code, (self.sha or "") + "\n", ""
        code = self.codes.pop(0) if self.codes else 0
        return code, "{}", "HTTP 422: Reference already exists" if code else ""


def _no_network(monkeypatch):
    """Every command and every network call fails the test."""
    def refuse(*_a, **_k):
        raise AssertionError("a command or network call was made")
    monkeypatch.setattr(subprocess, "run", refuse)
    monkeypatch.setattr(subprocess, "Popen", refuse)
    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(proof_stage, "run_command", refuse)


# --- the contract's names ---------------------------------------------------


def test_plan_time_sha_is_forty_hex():
    assert re.fullmatch(r"[0-9a-f]{40}", proof_stage.PLAN_TIME_SHA)


def test_no_name_is_assigned_the_one_sandbox():
    """DRE-9835: the sandbox is read from its declaration, never a constant."""
    tree = ast.parse((ROOT / "scripts" / "proof_stage.py").read_text(encoding="utf-8"))
    banned = {DEMO, "agent-bureau-demo"}
    for node in ast.walk(tree):
        if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)) and node.value:
            for sub in ast.walk(node.value):
                assert not (isinstance(sub, ast.Constant) and sub.value in banned), (
                    f"line {node.lineno} assigns {sub.value!r}")
    assert not hasattr(proof_stage, "SANDBOX")


def test_the_declarations_are_agent_bureaus_onboarding_files():
    assert proof_stage.DECLARATIONS_SLUG == "agent-bureau"
    assert proof_stage.DECLARATIONS_DIR == "config/onboarding"


def test_the_reason_names_the_sandbox_it_is_given():
    assert proof_stage.reason(DEMO) == REASON
    assert proof_stage.reason(TRIAL) == (
        f"a proof's setup on the declared sandbox {TRIAL}, staged before the proof run "
        "observes it")


def test_block_is_none_on_a_card_without_one():
    assert proof_stage.block("PROOF: x\nNo block here.\n```json\n{}\n```\n") is None


def test_block_is_the_parsed_object():
    assert proof_stage.block(_card()) == {"stage": STAGE, "cleanup": CLEANUP}


# --- check: the two plans and the row keyword -------------------------------


def test_check_wraps_each_list_as_its_own_plan_and_calls_with_row(monkeypatch):
    calls = []

    def stub(plan, card_text, repo_map, card_repo, **kwargs):
        calls.append((plan, card_text, repo_map, card_repo, kwargs))
        return True, []

    monkeypatch.setattr(operator_do_ops, "check", stub)
    text = _card()
    assert proof_stage.check_card(text, REPO_MAP, "bureau-pipeline", proof_stage.PLAN_TIME_SHA,
                                  card="DRE-9736") == []
    assert len(calls) == 2
    for (plan, card_text, repo_map, card_repo, kwargs), phase, ops in zip(
            calls, ("stage", "cleanup"), (STAGE, CLEANUP)):
        assert set(plan) == {"card", "kind", "step", "reason", "ops"}
        assert plan["card"] == "DRE-9736"
        assert plan["kind"] == "bot-pr"
        assert plan["step"] == f"proof-stage {phase} for DRE-9736"
        assert plan["reason"] == REASON
        assert [op["op"] for op in plan["ops"]] == [op["op"] for op in ops]
        assert card_text == text
        assert repo_map is REPO_MAP
        assert card_repo == "bureau-pipeline"
        assert kwargs == {"row": True}


def test_check_puts_plan_time_sha_in_place_of_main(monkeypatch):
    seen = []
    real = operator_do_ops.check

    def spy(plan, *args, **kwargs):
        seen.append(plan)
        return real(plan, *args, **kwargs)

    monkeypatch.setattr(operator_do_ops, "check", spy)
    assert _check(_card()) == []
    assert seen[0]["ops"][0]["from"] == proof_stage.PLAN_TIME_SHA
    assert all(op.get("from") != "main" for plan in seen for op in plan["ops"])


def test_check_passes_a_block_of_bot_pr_ops_on_the_sandbox():
    assert _check(_card()) == []


def test_check_refuses_a_block_naming_two_repositories_once_naming_both():
    other = "dreadnought-foundry/bureau-pipeline"
    stage = [dict(STAGE[0], repo=other), STAGE[1]]
    refusals = _check(_card(stage=stage, prose=(
        "The branch `proof-stage-demo`, the file `proof-stage/demo.md`, on "
        "`dreadnought-foundry/agent-bureau-demo` and `dreadnought-foundry/bureau-pipeline`.")))
    both = [r for r in refusals if other in r and DEMO in r]
    assert len(both) == 1, refusals
    assert both[0].startswith("proof-stage: "), both
    assert len(refusals) == 1, refusals


def _on(repo: str, ops: list) -> list:
    return [dict(op, repo=repo) for op in ops]


def _trial_card(**kw) -> str:
    return _card(stage=_on(TRIAL, STAGE), cleanup=_on(TRIAL, CLEANUP), prose=(
        "The staging block makes the branch `proof-stage-demo` and the file "
        f"`proof-stage/demo.md` on `{TRIAL}`."), **kw)


def test_check_with_no_sandbox_passes_one_repository_of_the_repo_map():
    assert _check(_trial_card()) == []
    assert _check(_card()) == []


def test_check_still_refuses_a_repository_not_in_the_repo_map():
    nowhere = "dreadnought-foundry/no-such-sandbox"
    refusals = _check(_card(stage=_on(nowhere, STAGE), cleanup=_on(nowhere, CLEANUP), prose=(
        "The branch `proof-stage-demo` and the file `proof-stage/demo.md` on "
        f"`{nowhere}`.")))
    assert any(r.startswith("stage: op 1 branch-create:") and nowhere in r
               for r in refusals), refusals


def test_check_with_a_sandbox_refuses_an_op_on_another_naming_both():
    refusals = proof_stage.check_card(_card(), REPO_MAP, "bureau-pipeline",
                                      proof_stage.PLAN_TIME_SHA, sandbox=TRIAL)
    for head in ("stage: op 1 branch-create:", "stage: op 2 file-put:",
                 "cleanup: op 1 branch-delete:"):
        assert any(r.startswith(head) and DEMO in r and TRIAL in r for r in refusals), \
            (head, refusals)


def test_check_with_its_own_sandbox_passes():
    assert proof_stage.check_card(_trial_card(), REPO_MAP, "bureau-pipeline",
                                  proof_stage.PLAN_TIME_SHA, sandbox=TRIAL) == []


def test_check_refuses_an_op_not_in_the_file():
    refusals = _check(_card(cleanup=[{"op": "repo-delete", "repo": DEMO}]))
    assert any(r.startswith("cleanup: op 1 repo-delete:") and "not an op in config/operator-do.json" in r
               for r in refusals), refusals


def test_check_refuses_a_variable_op():
    op = {"op": "variable-set", "repo": DEMO, "name": "PROOF_STAGE_FLAG", "value": "1"}
    refusals = _check(_card(stage=[op]))
    assert ("stage: op 1 variable-set: a variable op — a proof-stage block holds bot-pr ops "
            "only") in refusals, refusals


def test_check_refuses_a_linear_admin_op():
    op = {"op": "project-status", "project": "Agent Bureau Sandbox", "status": "Completed"}
    refusals = _check(_card(stage=[STAGE[0], op]))
    assert ("stage: op 2 project-status: a linear-admin op — a proof-stage block holds "
            "bot-pr ops only") in refusals, refusals


def test_check_refuses_a_script_op():
    op = {"op": "script", "repo": DEMO, "path": "scripts/proof_release.py",
          "args": ["check", "--repo", DEMO, "--merge", "DRE-1:2:abcdef1"]}
    refusals = _check(_card(cleanup=[op]))
    assert ("cleanup: op 1 script: a script op — a proof-stage block holds bot-pr ops only"
            in refusals), refusals


def test_check_refuses_a_branch_opening_agent():
    branch = "agent/DRE-9736-staged"
    stage = [dict(STAGE[0], branch=branch)]
    refusals = _check(_card(stage=stage, prose=(
        f"The branch `{branch}` on `dreadnought-foundry/agent-bureau-demo`, and "
        "`proof-stage-demo`.")), card_repo="bureau-pipeline")
    assert any(r.startswith("stage: op 1 branch-create:") and "agent/" in r for r in refusals), \
        refusals


def test_check_refuses_a_name_the_prose_does_not_quote():
    refusals = _check(_card(prose="No names are quoted in this prose."))
    assert any(r.startswith("stage: op 1 branch-create:") and "not quoted" in r
               for r in refusals), refusals


@pytest.mark.parametrize("raw", [
    "{not json",
    "[]",
    json.dumps({"stage": STAGE}),
    json.dumps({"stage": STAGE, "cleanup": CLEANUP, "extra": []}),
    json.dumps({"stage": {"op": "branch-create"}, "cleanup": CLEANUP}),
])
def test_check_refuses_a_malformed_block(raw):
    refusals = _check(_card(raw=raw))
    assert refusals and all(r.startswith("proof-stage:") for r in refusals), refusals
    assert any("one JSON object with the two lists stage and cleanup" in r for r in refusals), \
        refusals


def test_check_refuses_two_blocks():
    text = _card() + "\n```proof-stage\n" + json.dumps({"stage": STAGE, "cleanup": CLEANUP}) + "\n```\n"
    refusals = _check(text)
    assert any("more than one proof-stage block" in r for r in refusals), refusals


def test_check_on_a_card_with_no_block_is_empty():
    assert _check("PROOF: x\nnothing staged\n") == []


# --- the real block, checked now --------------------------------------------


def test_the_fixture_is_the_proof_card_title_then_description():
    text = FIXTURE.read_text(encoding="utf-8")
    assert text.splitlines()[0].startswith("PROOF: ")
    assert "```proof-stage" in text


def test_the_proof_cards_real_block_passes_with_no_command_or_network(monkeypatch, capsys):
    text = FIXTURE.read_text(encoding="utf-8")
    seen = []
    real = operator_do_ops.check

    def spy(plan, *args, **kwargs):
        seen.append((plan, kwargs))
        return real(plan, *args, **kwargs)

    monkeypatch.setattr(operator_do_ops, "check", spy)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.delenv("GH_READ_TOKEN", raising=False)
    _no_network(monkeypatch)
    found = proof_stage.block(text)
    assert found["stage"] and found["cleanup"]
    assert proof_stage.check_card(text, REPO_MAP, "bureau-pipeline",
                                  proof_stage.PLAN_TIME_SHA, card="DRE-9736") == []
    assert proof_stage.check_card(text, REPO_MAP, "bureau-pipeline",
                                  proof_stage.PLAN_TIME_SHA, card="DRE-9736",
                                  sandbox=DEMO) == []
    seen = seen[:2]
    assert [p["step"] for p, _ in seen] == ["proof-stage stage for DRE-9736",
                                             "proof-stage cleanup for DRE-9736"]
    assert all(kw == {"row": True} for _, kw in seen)
    assert seen[0][0]["ops"][0]["from"] == proof_stage.PLAN_TIME_SHA
    # The CLI the plan check and the stage step run: the same answer.
    assert proof_stage.main(["check", "--card-file", str(FIXTURE), "--card", "DRE-9736",
                             "--card-repo", "bureau-pipeline"]) == 0
    assert "passes" in capsys.readouterr().out


def test_the_cli_names_each_refusal_and_exits_one(tmp_path, capsys):
    path = tmp_path / "card.md"
    path.write_text(_card(stage=[{"op": "variable-set", "repo": DEMO,
                                  "name": "PROOF_STAGE_FLAG", "value": "1"}]))
    out = tmp_path / "proof-stage.json"
    assert proof_stage.main(["check", "--card-file", str(path), "--card", "DRE-9736",
                             "--repo", "dreadnought-foundry/bureau-pipeline",
                             "--out", str(out), "--identity", "agent-bureau-bot",
                             "--read-identity", "agent-bureau-bot-3"]) == 1
    printed = capsys.readouterr().out
    assert "op 1 variable-set: a variable op — a proof-stage block holds bot-pr ops only" in printed
    handoff = json.loads(out.read_text())
    assert handoff["staged"] is False
    assert "a variable op" in handoff["why"]
    assert handoff["ops"][0]["outcome"] == "refused"


def test_the_cli_exits_three_on_a_card_with_no_block(tmp_path):
    path = tmp_path / "card.md"
    path.write_text("PROOF: x\nnothing staged\n")
    out = tmp_path / "proof-stage.json"
    assert proof_stage.main(["check", "--card-file", str(path), "--out", str(out)]) == 3
    assert not out.exists()


# --- apply ------------------------------------------------------------------


def _apply(tmp_path, runner, *, text=None, slot="3", held=None, token="ghs_stage",
           sandbox=DEMO):
    out = tmp_path / "proof-stage.json"
    handoff = proof_stage.apply(text or _card(), REPO_MAP, "bureau-pipeline", card="DRE-9736",
                                token=token, read_slot=slot, held=HELD if held is None else held,
                                identity="agent-bureau-bot", read_identity="agent-bureau-bot-3",
                                sandbox=sandbox, out=str(out), runner=runner)
    assert json.loads(out.read_text()) == handoff
    return handoff


def test_apply_reads_main_with_the_staging_token_then_runs_each_op(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("GH_READ_TOKEN", "ghs_reader")
    monkeypatch.setenv("GH_TOKEN", "ghs_worker")
    seen = []
    real = operator_do_ops.check

    def spy(plan, *args, **kwargs):
        seen.append(plan)
        return real(plan, *args, **kwargs)

    monkeypatch.setattr(operator_do_ops, "check", spy)
    runner = _Runner()
    handoff = _apply(tmp_path, runner)
    argvs = [argv for argv, _ in runner.calls]
    assert argvs[0] == READ_MAIN
    for _argv, env in runner.calls:
        assert env["GH_TOKEN"] == "ghs_stage"
        assert "GH_READ_TOKEN" not in env
    resolved = dict(STAGE[0], **{"from": SHA})
    assert argvs[1:] == [operator_do_ops.render(resolved), operator_do_ops.render(STAGE[1])]
    # Checked at plan time, then again over the resolved lists before the first op.
    stage_plans = [p for p in seen if p["step"].startswith("proof-stage stage")]
    assert stage_plans[0]["ops"][0]["from"] == proof_stage.PLAN_TIME_SHA
    assert stage_plans[-1]["ops"][0]["from"] == SHA
    assert handoff == {
        "staged": True, "why": "", "identity": "agent-bureau-bot",
        "read_identity": "agent-bureau-bot-3", "repo": DEMO, "of": "",
        "ops": [{"phase": "stage", "op": "branch-create",
                 "command": operator_do_ops.command_line(resolved), "outcome": "ran"},
                {"phase": "stage", "op": "file-put",
                 "command": operator_do_ops.command_line(STAGE[1]), "outcome": "ran"}]}
    lines = [l for l in capsys.readouterr().out.splitlines() if l.startswith("proof-stage: stage ")]
    assert lines == [
        f"proof-stage: stage 1/2 branch-create — ran — {operator_do_ops.command_line(resolved)} "
        f"— identity agent-bureau-bot on {DEMO}",
        f"proof-stage: stage 2/2 file-put — ran — {operator_do_ops.command_line(STAGE[1])} "
        f"— identity agent-bureau-bot on {DEMO}"]


@pytest.mark.parametrize("runner", [_Runner(read_code=1), _Runner(sha="main"), _Runner(sha="")])
def test_a_failed_read_of_main_stages_nothing(tmp_path, runner):
    handoff = _apply(tmp_path, runner)
    assert [argv for argv, _ in runner.calls] == [READ_MAIN]
    assert handoff["staged"] is False
    assert handoff["why"] == UNREAD_MAIN
    assert {e["outcome"] for e in handoff["ops"]} == {"skipped"}


def test_no_staging_token_reads_nothing_and_stages_nothing(tmp_path):
    runner = _Runner()
    handoff = _apply(tmp_path, runner, token="")
    assert runner.calls == []
    assert handoff["staged"] is False
    assert handoff["why"] == UNREAD_MAIN


def test_apply_stops_at_the_first_op_github_refuses(tmp_path, capsys):
    runner = _Runner(codes=[1])
    handoff = _apply(tmp_path, runner)
    assert len(runner.calls) == 2  # the read, op 1, and nothing after it
    # The cleanup step runs whenever this step did (a refused branch-create
    # may be a branch an earlier run left behind), and lists its own ops.
    assert [(e["phase"], e["outcome"]) for e in handoff["ops"]] == [
        ("stage", "refused"), ("stage", "skipped")]
    assert handoff["staged"] is False
    assert "op 1 branch-create" in handoff["why"]
    out = capsys.readouterr().out
    assert "proof-stage: stage 1/2 branch-create — refused —" in out
    assert "proof-stage: stage 2/2 file-put — skipped —" in out


def test_apply_runs_nothing_when_the_resolved_check_refuses(tmp_path, monkeypatch):
    real = proof_stage.check_card

    def resolved_refuses(text, repo_map, card_repo, main_sha, **kw):
        if main_sha == SHA:
            return ["stage: op 2 file-put: `x` is not quoted in the card's text"]
        return real(text, repo_map, card_repo, main_sha, **kw)

    monkeypatch.setattr(proof_stage, "check_card", resolved_refuses)
    runner = _Runner()
    handoff = _apply(tmp_path, runner)
    assert [argv for argv, _ in runner.calls] == [READ_MAIN]
    assert [(e["phase"], e["outcome"]) for e in handoff["ops"]] == [
        ("stage", "skipped"), ("stage", "refused")]
    assert handoff["ops"][0]["command"] == operator_do_ops.command_line(
        dict(STAGE[0], **{"from": SHA}))
    assert handoff["staged"] is False
    assert "op 2 file-put" in handoff["why"]


def test_apply_held_back_when_the_read_pool_picked_slot_one(tmp_path, capsys):
    runner = _Runner()
    handoff = _apply(tmp_path, runner, slot="1")
    assert runner.calls == []
    assert handoff["staged"] is False
    assert handoff["why"] == SLOT_ONE
    assert handoff["identity"] == "agent-bureau-bot"
    assert handoff["read_identity"] == "agent-bureau-bot-3"
    assert [(e["phase"], e["outcome"]) for e in handoff["ops"]] == [("stage", "skipped")] * 2
    assert SLOT_ONE in capsys.readouterr().out


@pytest.mark.parametrize("slot", ["", "5", "0"])
def test_apply_held_back_on_any_slot_but_two_three_or_four(tmp_path, slot):
    runner = _Runner()
    assert _apply(tmp_path, runner, slot=slot)["why"] == SLOT_ONE
    assert runner.calls == []


@pytest.mark.parametrize("held", [
    {DEMO: {"contents": "read", "pull_requests": "write"}},
    {DEMO: "unread 404"},
    {},
])
def test_apply_held_back_by_an_unmet_grant(tmp_path, held):
    runner = _Runner()
    handoff = _apply(tmp_path, runner, held=held)
    assert runner.calls == []
    assert handoff["staged"] is False
    assert handoff["why"].startswith("the staging App's grant on dreadnought-foundry/agent-bureau-demo")
    assert "contents=" in handoff["why"]


def _main_apply(tmp_path, monkeypatch, runner) -> tuple:
    """`apply` through the CLI, as the stage step runs it: `(exit, outputs, hand-off)`."""
    card = tmp_path / "card.md"
    card.write_text(_card())
    grants = tmp_path / "grants.json"
    grants.write_text(json.dumps(HELD))
    out, output = tmp_path / "proof-stage.json", tmp_path / "output"
    monkeypatch.setenv("GH_TOKEN", "ghs_stage")
    monkeypatch.setattr(proof_stage, "run_command", runner)
    code = proof_stage.main([
        "apply", "--card-file", str(card), "--card", "DRE-9736",
        "--repo", "dreadnought-foundry/bureau-pipeline", "--read-slot", "3",
        "--identity", "agent-bureau-bot", "--read-identity", "agent-bureau-bot-3",
        "--grants", str(grants), "--sandbox", DEMO, "--out", str(out),
        "--github-output", str(output)])
    outputs = dict(l.split("=", 1) for l in output.read_text().splitlines())
    return code, outputs, json.loads(out.read_text())


def test_a_stage_list_stopped_halfway_says_it_wrote(tmp_path, monkeypatch):
    # Op 1 ran and op 2 was refused: the branch is on the sandbox, so the
    # step says it wrote, and no cleanup op is written off as skipped.
    code, outputs, handoff = _main_apply(tmp_path, monkeypatch, _Runner(codes=[0, 1]))
    assert code == 1
    assert outputs == {"staged": "false", "wrote": "true"}
    assert [(e["phase"], e["outcome"]) for e in handoff["ops"]] == [
        ("stage", "ran"), ("stage", "refused")]
    assert "op 2 file-put" in handoff["why"]


def test_a_stage_list_refused_at_op_one_wrote_nothing(tmp_path, monkeypatch):
    code, outputs, handoff = _main_apply(tmp_path, monkeypatch, _Runner(codes=[1]))
    assert code == 1
    assert outputs == {"staged": "false", "wrote": "false"}
    assert not [e for e in handoff["ops"] if e["phase"] == "cleanup"]


def test_an_op_with_no_repo_is_refused(tmp_path):
    no_repo = {k: v for k, v in CLEANUP[0].items() if k != "repo"}
    refusals = _check(_card(cleanup=[no_repo]))
    # This script's own rule refuses it, whatever operator-do.json declares.
    assert ("cleanup: op 1 branch-delete: names no repo — a proof-stage op writes on "
            "one declared sandbox only") in refusals, refusals


def test_apply_refuses_a_refused_block_before_any_read(tmp_path):
    runner = _Runner()
    text = _card(stage=[{"op": "variable-set", "repo": DEMO, "name": "PROOF_STAGE_FLAG",
                         "value": "1"}])
    handoff = _apply(tmp_path, runner, text=text)
    assert runner.calls == []
    assert handoff["staged"] is False
    assert "a variable op — a proof-stage block holds bot-pr ops only" in handoff["why"]


def test_the_default_runner_runs_an_argv_with_no_shell(monkeypatch):
    seen = {}

    def fake_run(argv, **kwargs):
        seen.update(kwargs, argv=argv)
        return subprocess.CompletedProcess(argv, 0, "out", "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert proof_stage.run_command(["gh", "api", "x"], {"GH_TOKEN": "t"}) == (0, "out", "")
    assert seen["argv"] == ["gh", "api", "x"]
    assert not seen.get("shell")
    assert seen["env"] == {"GH_TOKEN": "t"}


def test_the_command_env_holds_the_staging_token_and_nothing_else(monkeypatch):
    monkeypatch.setenv("GH_READ_TOKEN", "ghs_reader")
    monkeypatch.setenv("LINEAR_API_KEY", "lin")
    env = proof_stage.command_env("ghs_stage")
    assert env["GH_TOKEN"] == "ghs_stage"
    assert set(env) <= {"GH_TOKEN", "PATH", "HOME", "GH_PROMPT_DISABLED"}


# --- cleanup ----------------------------------------------------------------


def test_cleanup_runs_the_cleanup_list_and_appends_it(tmp_path, capsys):
    runner = _Runner()
    _apply(tmp_path, runner)
    out = tmp_path / "proof-stage.json"
    again = _Runner()
    handoff = proof_stage.cleanup(_card(), REPO_MAP, "bureau-pipeline", card="DRE-9736",
                                  token="ghs_fresh", identity="agent-bureau-bot",
                                  read_identity="agent-bureau-bot-3", sandbox=DEMO, out=str(out),
                                  runner=again)
    # No op of the cleanup list names main, so nothing is read.
    assert [argv for argv, _ in again.calls] == [operator_do_ops.render(CLEANUP[0])]
    assert again.calls[0][1]["GH_TOKEN"] == "ghs_fresh"
    assert handoff["staged"] is True
    assert [(e["phase"], e["outcome"]) for e in handoff["ops"]] == [
        ("stage", "ran"), ("stage", "ran"), ("cleanup", "ran")]
    assert "proof-stage: cleanup 1/1 branch-delete — ran —" in capsys.readouterr().out


def test_cleanup_after_a_refused_stage_still_clears_the_branch(tmp_path):
    # A branch an earlier run left behind: branch-create is refused (422), and
    # the cleanup still deletes it, so the next run can stage again.
    _apply(tmp_path, _Runner(codes=[1]))
    again = _Runner()
    handoff = proof_stage.cleanup(_card(), REPO_MAP, "bureau-pipeline", card="DRE-9736",
                                  token="ghs_fresh", identity="agent-bureau-bot",
                                  read_identity="agent-bureau-bot-3", sandbox=DEMO,
                                  out=str(tmp_path / "proof-stage.json"), runner=again)
    assert [argv for argv, _ in again.calls] == [operator_do_ops.render(CLEANUP[0])]
    assert [(e["phase"], e["outcome"]) for e in handoff["ops"]] == [
        ("stage", "refused"), ("stage", "skipped"), ("cleanup", "ran")]


#: A cleanup list with an op whose `sha` field is written `main`.
CLEANUP_NAMING_MAIN = [
    {"op": "branch-delete", "repo": DEMO, "branch": "proof-stage-demo"},
    {"op": "branch-create", "repo": DEMO, "branch": "proof-stage-demo", "from": "main"},
]


def test_cleanup_reads_main_when_its_list_names_it(tmp_path):
    runner = _Runner()
    handoff = proof_stage.cleanup(_card(cleanup=CLEANUP_NAMING_MAIN), REPO_MAP,
                                  "bureau-pipeline", card="DRE-9736", token="ghs_fresh",
                                  identity="agent-bureau-bot",
                                  read_identity="agent-bureau-bot-3", sandbox=DEMO,
                                  out=str(tmp_path / "proof-stage.json"), runner=runner)
    resolved = dict(CLEANUP_NAMING_MAIN[1], **{"from": SHA})
    assert [argv for argv, _ in runner.calls] == [
        READ_MAIN, operator_do_ops.render(CLEANUP_NAMING_MAIN[0]),
        operator_do_ops.render(resolved)]
    assert {env["GH_TOKEN"] for _argv, env in runner.calls} == {"ghs_fresh"}
    assert [e["outcome"] for e in handoff["ops"]] == ["ran", "ran"]
    assert handoff["ops"][1]["command"] == operator_do_ops.command_line(resolved)


@pytest.mark.parametrize("runner", [_Runner(read_code=1), _Runner(sha="")])
def test_cleanup_runs_nothing_when_main_it_names_cannot_be_read(tmp_path, runner, capsys):
    handoff = proof_stage.cleanup(_card(cleanup=CLEANUP_NAMING_MAIN), REPO_MAP,
                                  "bureau-pipeline", card="DRE-9736", token="ghs_fresh",
                                  identity="agent-bureau-bot",
                                  read_identity="agent-bureau-bot-3", sandbox=DEMO,
                                  out=str(tmp_path / "proof-stage.json"), runner=runner)
    assert [argv for argv, _ in runner.calls] == [READ_MAIN]
    assert [(e["phase"], e["outcome"]) for e in handoff["ops"]] == [("cleanup", "skipped")] * 2
    assert f"proof-stage: the cleanup did not finish — {UNREAD_MAIN}" in capsys.readouterr().out


def test_the_cleanup_command_takes_no_github_output(tmp_path):
    card = tmp_path / "card.md"
    card.write_text(_card())
    with pytest.raises(SystemExit) as exc:
        proof_stage.main(["cleanup", "--card-file", str(card), "--sandbox", DEMO,
                          "--github-output", str(tmp_path / "output")])
    assert exc.value.code == 2


# --- gate: the read pool's slot and the grant, before the mint --------------


def test_gate_prints_the_grant_line_and_passes_a_full_grant(tmp_path, capsys):
    asked = []

    def grants(repos):
        asked.append(list(repos))
        return {DEMO: {"contents": "write", "pull_requests": "write", "actions": "read"}}

    out = tmp_path / "proof-stage.json"
    go, held = proof_stage.gate(_card(), REPO_MAP, "bureau-pipeline", card="DRE-9736",
                                read_slot="2", identity="agent-bureau-bot",
                                read_identity="agent-bureau-bot-2", sandbox=DEMO,
                                out=str(out), grants_reader=grants)
    assert go is True
    assert asked == [[DEMO]]
    assert held[DEMO]["contents"] == "write"
    assert not out.exists()
    assert (f"proof-stage: grant {DEMO} — contents=write pull_requests=write actions=read"
            in capsys.readouterr().out)


def test_gate_holds_back_on_slot_one_without_reading_the_grant(tmp_path):
    def grants(_repos):
        raise AssertionError("the grant is not read when nothing will be staged")

    out = tmp_path / "proof-stage.json"
    go, _held = proof_stage.gate(_card(), REPO_MAP, "bureau-pipeline", card="DRE-9736",
                                 read_slot="1", identity="agent-bureau-bot",
                                 read_identity="agent-bureau-bot", sandbox=DEMO,
                                 out=str(out), grants_reader=grants)
    assert go is False
    assert json.loads(out.read_text())["why"] == SLOT_ONE


def test_gate_holds_back_on_an_unmet_grant(tmp_path):
    out = tmp_path / "proof-stage.json"
    go, _held = proof_stage.gate(_card(), REPO_MAP, "bureau-pipeline", card="DRE-9736",
                                 read_slot="4", identity="agent-bureau-bot",
                                 read_identity="agent-bureau-bot-4", sandbox=DEMO,
                                 out=str(out),
                                 grants_reader=lambda repos: {DEMO: {"contents": "read"}})
    assert go is False
    handoff = json.loads(out.read_text())
    assert handoff["staged"] is False
    assert "contents=read on dreadnought-foundry/agent-bureau-demo, needs write" in handoff["why"]


# --- the brief --------------------------------------------------------------


def test_the_brief_names_the_staging_identity_under_identities():
    brief = (ROOT / "briefs" / "proof.md").read_text(encoding="utf-8")
    section = brief[brief.index("## Identities"):brief.index("\n## ", brief.index("## Identities") + 3)]
    flat = " ".join(section.split())
    assert "staging identity" in flat
    assert "$RUNNER_TEMP/proof-stage.json" in flat
    assert "not yours" in flat
    assert "GH_READ_TOKEN" in flat
    assert "both identities by their App slugs" in flat


# --- the declared sandbox (DRE-9835) ----------------------------------------

DECLARATION_PATH = f"config/onboarding/{TRIAL_SLUG}.json"
READ_DECLARATION = ["gh", "api",
                    f"repos/dreadnought-foundry/agent-bureau/contents/{DECLARATION_PATH}",
                    "-H", "Accept: application/vnd.github.raw"]
TRIAL_DECLARATION = {"slug": TRIAL_SLUG, "name": "Trial Sandbox",
                     "sandbox": {"of": TRIAL_OF, "workspace": "demo"}}
NOT_DECLARED = (f"{TRIAL} is not a declared sandbox — {DECLARATION_PATH} carries no "
                "sandbox block")
UNREAD_DECLARATION = (f"could not read {DECLARATION_PATH} on dreadnought-foundry/agent-bureau "
                      "with the proof's read identity")
TOKENS = ("GH_TOKEN", "GH_READ_TOKEN", "GITHUB_TOKEN", "LINEAR_API_KEY", "GH_ENTERPRISE_TOKEN")


class _Declarations:
    """A command runner answering the declaration read with `answer`."""

    def __init__(self, answer=None, code: int = 0):
        self.answer = TRIAL_DECLARATION if answer is None else answer
        self.code = code
        self.calls = []

    def __call__(self, argv, env):
        assert isinstance(argv, list), "a command is an argv, never a shell string"
        self.calls.append((list(argv), dict(env)))
        if self.code:
            return self.code, "", "HTTP 404: Not Found"
        body = self.answer if isinstance(self.answer, str) else json.dumps(self.answer)
        return 0, body, ""


def _sandbox(tmp_path, monkeypatch, runner, text=None, token="ghs_reader") -> tuple:
    """`sandbox` through the CLI: `(exit, outputs, hand-off or None, printed)`."""
    card = tmp_path / "card.md"
    card.write_text(text if text is not None else _trial_card())
    out, output = tmp_path / "proof-stage.json", tmp_path / "output"
    monkeypatch.setenv("GH_TOKEN", token)
    monkeypatch.setenv("GH_READ_TOKEN", "ghs_other")
    monkeypatch.setenv("LINEAR_API_KEY", "lin")
    monkeypatch.setattr(proof_stage, "run_command", runner)
    code = proof_stage.main([
        "sandbox", "--card-file", str(card), "--card", "DRE-9999",
        "--repo", "dreadnought-foundry/agent-bureau", "--identity", "agent-bureau-bot",
        "--read-identity", "agent-bureau-bot-3", "--out", str(out),
        "--github-output", str(output)])
    outputs = dict(l.split("=", 1) for l in output.read_text().splitlines()) \
        if output.exists() else {}
    handoff = json.loads(out.read_text()) if out.exists() else None
    return code, outputs, handoff


def test_sandbox_reads_the_declaration_and_writes_the_outputs(tmp_path, monkeypatch, capsys):
    runner = _Declarations()
    code, outputs, handoff = _sandbox(tmp_path, monkeypatch, runner)
    assert code == 0
    assert outputs == {"sandbox": TRIAL, "owner": "dreadnought-foundry",
                       "name": TRIAL_SLUG, "of": TRIAL_OF}
    assert [argv for argv, _ in runner.calls] == [READ_DECLARATION]
    env = runner.calls[0][1]
    assert env["GH_TOKEN"] == "ghs_reader"
    assert [k for k in env if k in TOKENS or "TOKEN" in k or "KEY" in k] == ["GH_TOKEN"]
    assert (f"proof-stage: sandbox {TRIAL} — declared in {DECLARATION_PATH} as the sandbox "
            f"of {TRIAL_OF}") in capsys.readouterr().out
    assert handoff["repo"] == TRIAL and handoff["of"] == TRIAL_OF
    assert handoff["identity"] == "agent-bureau-bot"
    assert handoff["read_identity"] == "agent-bureau-bot-3"


def _refused(handoff, why):
    assert handoff["staged"] is False
    assert handoff["why"] == why
    assert handoff["of"] == ""
    assert [(e["phase"], e["outcome"]) for e in handoff["ops"]] == [
        ("stage", "skipped"), ("stage", "skipped"), ("cleanup", "skipped")]


def test_a_project_that_declares_no_sandbox_is_refused(tmp_path, monkeypatch, capsys):
    declaration = {k: v for k, v in TRIAL_DECLARATION.items() if k != "sandbox"}
    code, outputs, handoff = _sandbox(tmp_path, monkeypatch, _Declarations(declaration))
    assert code == 1
    assert outputs == {"sandbox": ""}
    _refused(handoff, NOT_DECLARED)
    assert NOT_DECLARED in capsys.readouterr().out


@pytest.mark.parametrize("block", [None, "demo", {"workspace": "demo"}, {"of": 7}])
def test_a_sandbox_block_with_no_string_of_is_no_declared_sandbox(tmp_path, monkeypatch, block):
    declaration = dict(TRIAL_DECLARATION, sandbox=block)
    code, outputs, handoff = _sandbox(tmp_path, monkeypatch, _Declarations(declaration))
    assert code == 1
    assert outputs == {"sandbox": ""}
    _refused(handoff, NOT_DECLARED)


def test_a_read_that_fails_is_refused(tmp_path, monkeypatch):
    # A caller in another organization: the read token cannot reach agent-bureau.
    runner = _Declarations(code=1)
    code, outputs, handoff = _sandbox(tmp_path, monkeypatch, runner)
    assert code == 1
    assert len(runner.calls) == 1
    assert outputs == {"sandbox": ""}
    _refused(handoff, UNREAD_DECLARATION)


def test_no_read_token_reads_nothing(tmp_path, monkeypatch):
    runner = _Declarations()
    code, outputs, handoff = _sandbox(tmp_path, monkeypatch, runner, token="")
    assert code == 1
    assert runner.calls == []
    _refused(handoff, UNREAD_DECLARATION)


def test_a_declaration_whose_slug_differs_is_refused(tmp_path, monkeypatch):
    declaration = dict(TRIAL_DECLARATION, slug=TRIAL_OF)
    code, outputs, handoff = _sandbox(tmp_path, monkeypatch, _Declarations(declaration))
    assert code == 1
    assert outputs == {"sandbox": ""}
    assert handoff["of"] == "" and handoff["staged"] is False
    assert "slug" in handoff["why"] and TRIAL_SLUG in handoff["why"]
    assert handoff["why"] not in (NOT_DECLARED, UNREAD_DECLARATION)


@pytest.mark.parametrize("answer", ["[1, 2]", "not json", json.dumps(TRIAL_SLUG)])
def test_a_declaration_that_is_not_one_object_is_refused(tmp_path, monkeypatch, answer):
    code, outputs, handoff = _sandbox(tmp_path, monkeypatch, _Declarations(answer))
    assert code == 1
    assert outputs == {"sandbox": ""}
    assert "not one JSON object" in handoff["why"]
    assert handoff["of"] == ""


def test_sandbox_with_no_block_says_so_and_exits_three(tmp_path, monkeypatch, capsys):
    runner = _Declarations()
    code, _outputs, handoff = _sandbox(tmp_path, monkeypatch, runner,
                                       text="PROOF: x\nnothing staged\n")
    assert code == 3
    assert runner.calls == []
    assert handoff is None
    assert ("proof-stage: the card carries no proof-stage block — nothing to stage"
            in capsys.readouterr().out)


def test_sandbox_on_a_refused_block_reads_nothing(tmp_path, monkeypatch):
    runner = _Declarations()
    text = _card(stage=_on(TRIAL, STAGE), cleanup=CLEANUP, prose=(
        "The branch `proof-stage-demo` and the file `proof-stage/demo.md` on "
        f"`{TRIAL}` and `{DEMO}`."))
    code, outputs, handoff = _sandbox(tmp_path, monkeypatch, runner, text=text)
    assert code == 1
    assert runner.calls == []
    assert outputs == {"sandbox": ""}
    assert TRIAL in handoff["why"] and DEMO in handoff["why"]
    assert handoff["of"] == ""


def test_apply_on_a_declared_sandbox_reads_its_main_and_says_it(tmp_path, capsys):
    class Trial(_Runner):
        def __call__(self, argv, env):
            self.calls.append((list(argv), dict(env)))
            if argv == READ_TRIAL_MAIN:
                return 0, SHA + "\n", ""
            return 0, "{}", ""

    runner = Trial()
    handoff = _apply(tmp_path, runner, text=_trial_card(), sandbox=TRIAL,
                     held={TRIAL: {"contents": "write", "pull_requests": "write"}})
    assert runner.calls[0][0] == READ_TRIAL_MAIN
    assert handoff["staged"] is True and handoff["repo"] == TRIAL
    lines = [l for l in capsys.readouterr().out.splitlines() if l.startswith("proof-stage: stage ")]
    assert len(lines) == 2
    assert all(l.endswith(f"— identity agent-bureau-bot on {TRIAL}") for l in lines), lines


def test_apply_on_one_sandbox_refuses_a_block_on_another(tmp_path):
    runner = _Runner()
    handoff = _apply(tmp_path, runner, sandbox=TRIAL,
                     held={TRIAL: {"contents": "write", "pull_requests": "write"}})
    assert runner.calls == []
    assert handoff["staged"] is False
    assert DEMO in handoff["why"] and TRIAL in handoff["why"]


def test_apply_keeps_the_of_the_sandbox_step_read(tmp_path, monkeypatch):
    code, _outputs, _handoff = _sandbox(tmp_path, monkeypatch, _Declarations())
    assert code == 0

    class Trial(_Runner):
        def __call__(self, argv, env):
            self.calls.append((list(argv), dict(env)))
            return (0, SHA + "\n", "") if argv == READ_TRIAL_MAIN else (0, "{}", "")

    handoff = _apply(tmp_path, Trial(), text=_trial_card(), sandbox=TRIAL,
                     held={TRIAL: {"contents": "write", "pull_requests": "write"}})
    assert handoff["staged"] is True
    assert handoff["of"] == TRIAL_OF


def test_gate_reads_the_grant_on_the_sandbox_it_is_given(tmp_path, capsys):
    asked = []

    def grants(repos):
        asked.append(list(repos))
        return {TRIAL: {"contents": "write", "pull_requests": "write"}}

    go, _held = proof_stage.gate(_trial_card(), REPO_MAP, "bureau-pipeline", card="DRE-9736",
                                 read_slot="2", identity="agent-bureau-bot",
                                 read_identity="agent-bureau-bot-2", sandbox=TRIAL,
                                 out=str(tmp_path / "proof-stage.json"), grants_reader=grants)
    assert go is True
    assert asked == [[TRIAL]]
    assert f"proof-stage: grant {TRIAL} — " in capsys.readouterr().out


def test_gate_holds_back_a_block_off_its_sandbox(tmp_path):
    def grants(_repos):
        raise AssertionError("the grant is not read for a refused block")

    out = tmp_path / "proof-stage.json"
    go, _held = proof_stage.gate(_card(), REPO_MAP, "bureau-pipeline", card="DRE-9736",
                                 read_slot="2", identity="agent-bureau-bot",
                                 read_identity="agent-bureau-bot-2", sandbox=TRIAL,
                                 out=str(out), grants_reader=grants)
    assert go is False
    assert TRIAL in json.loads(out.read_text())["why"]


@pytest.mark.parametrize("command", ["gate", "apply", "cleanup"])
def test_gate_apply_and_cleanup_require_the_sandbox(tmp_path, command):
    card = tmp_path / "card.md"
    card.write_text(_card())
    with pytest.raises(SystemExit) as exc:
        proof_stage.main([command, "--card-file", str(card)])
    assert exc.value.code == 2


def test_check_takes_the_sandbox(tmp_path, capsys):
    card = tmp_path / "card.md"
    card.write_text(_card())
    assert proof_stage.main(["check", "--card-file", str(card), "--card-repo",
                             "bureau-pipeline", "--sandbox", DEMO]) == 0
    assert proof_stage.main(["check", "--card-file", str(card), "--card-repo",
                             "bureau-pipeline", "--sandbox", TRIAL]) == 1
    assert TRIAL in capsys.readouterr().out


def test_sandbox_on_a_block_naming_no_repository_is_refused(tmp_path, monkeypatch):
    # Two empty lists name no repository: the plan-time check refuses them
    # before any declaration is read.
    runner = _Declarations()
    code, outputs, handoff = _sandbox(tmp_path, monkeypatch, runner,
                                      text=_card(stage=[], cleanup=[]))
    assert code == 1
    assert runner.calls == []
    assert outputs == {"sandbox": ""}
    assert handoff["why"] == "stage: plan: it names no op; cleanup: plan: it names no op"
