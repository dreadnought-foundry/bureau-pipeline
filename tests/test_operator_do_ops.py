"""RED-first: the steps the Operator Agent may do itself, as data (DRE-8922).

`config/operator-do.json` declares the four kinds of step the agent carries
out — `variable`, `bot-pr`, `linear-admin` and `script` — each with its
credential and its ops, and each op with the command it becomes and whether
it writes. `scripts/operator_do_ops.py` reads it and answers, purely:

    render(op) -> list[str]      command_line(op) -> str     writes(op) -> bool
    credential(kind) -> str      plan_repo(plan) -> str | None
    check(plan, card_text, repo_map, card_repo) -> (ok, refusals)
    close_rule(title, description) -> one of CLOSE_RULES

The fixture cards are copied from the live cards (read 2026-11-03): each
card's identifier, lane, title, labels and at most three short sentences of
its description, the shape `operator-agent-board-2026-11-01.json` keeps.

Run: cd bureau-pipeline && python3 -m pytest tests/test_operator_do_ops.py -v
"""
from __future__ import annotations

import json
import re
import shlex
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import operator_do_ops  # noqa: E402
import operator_step_kind  # noqa: E402

MODULE_PATH = ROOT / "scripts" / "operator_do_ops.py"
CONFIG_PATH = ROOT / "config" / "operator-do.json"
FIXTURE = ROOT / "tests" / "fixtures" / "operator-do-cards.json"
REPO_MAP = json.loads((ROOT / "config" / "repo-map.json").read_text(encoding="utf-8"))

FIXTURE_CARDS = ["DRE-8637", "DRE-8623", "DRE-8846", "DRE-7579", "DRE-7942",
                 "DRE-7978", "DRE-7328"]
DO_KINDS = {"variable", "bot-pr", "linear-admin", "script", "workflow"}
DEMO = "dreadnought-foundry/agent-bureau-demo"
PIPELINE = "dreadnought-foundry/bureau-pipeline"
SELF_RECONCILE = ".github/workflows/self-reconcile.yml"
FIXTURE_TITLE = "SANDBOX FIXTURE (DRE-9731) the stock card"
SHA = "0123456789abcdef0123456789abcdef01234567"


def _fixture() -> list:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _row(card: str) -> dict:
    return next(r for r in _fixture() if r["card"] == card)


def _description(card: str) -> str:
    return "\n\n".join(e["text"] for e in _row(card)["excerpts"] if e["from"] == "description")


def _text(card: str) -> str:
    """The card's title and description as one text, the way `check` reads it."""
    return f"{_row(card)['title']}\n{_description(card)}"


def _label(card: str) -> str | None:
    return next((l.split(":", 1)[1] for l in _row(card)["labels"] if l.startswith("repo:")), None)


def _plan(card: str, kind: str, *ops) -> dict:
    return {"card": card, "kind": kind, "step": "one step.", "reason": "one reason.",
            "ops": list(ops), "continues": None}


def _check(card: str, kind: str, *ops, text: str | None = None, card_repo="label"):
    repo = _label(card) if card_repo == "label" else card_repo
    return operator_do_ops.check(_plan(card, kind, *ops), _text(card) if text is None else text,
                                 REPO_MAP, repo)


def _refused(refusals, index: int, op: str, reason: str) -> bool:
    """True when one refusal names op `index` (1-based), its op and `reason`."""
    head = f"op {index} {op}: "
    return any(r.startswith(head) and reason in r for r in refusals)


#: The variable DRE-8623 deletes, read from its card rather than spelled here:
#: it is the retired planner cap's name, which `test_no_planner_cap.py` refuses
#: in every tracked file outside the fixtures.
VARIABLE = re.search(r"gh variable delete (\S+) -R", _description("DRE-8623")).group(1)


# --- the file ---------------------------------------------------------------


def test_the_file_declares_the_five_kinds_and_nothing_else():
    doc = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    assert set(doc["kinds"]) == DO_KINDS
    assert DO_KINDS <= set(operator_step_kind.MACHINE_KINDS)
    assert set(operator_do_ops.DO_KINDS) == DO_KINDS


def test_the_file_declares_each_op_with_its_command_and_its_writes():
    doc = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    ops = {kind: set(row["ops"]) for kind, row in doc["kinds"].items()}
    assert ops == {
        "variable": {"variable-set", "variable-delete", "variable-list"},
        "bot-pr": {"branch-create", "file-put", "pr-open", "pr-close", "branch-delete", "pr-view"},
        "linear-admin": {"project-status", "sandbox-card-file", "sandbox-card-cancel",
                         "sandbox-initiative-mark", "sandbox-initiative-retire"},
        "script": {"script"},
        "workflow": {"workflow-dispatch"},
    }
    for kind, row in doc["kinds"].items():
        assert row["credential"] in ("GH_TOKEN", "LINEAR_API_KEY", "GH_DISPATCH_TOKEN"), kind
        assert row["mint"].strip(), kind
        for name, op in row["ops"].items():
            assert isinstance(op["writes"], bool), name
            assert op["command"] and all(isinstance(a, str) for a in op["command"]), name
            assert op["fields"], name


def test_the_file_carries_the_one_script_and_the_pass_limits():
    doc = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    assert list(doc["scripts"]) == ["scripts/proof_release.py"]
    assert doc["max_ops"] == 20
    assert doc["max_do_per_pass"] == 3
    assert doc["max_close_per_pass"] == 10
    assert doc["pr_wait_days"] == 14
    assert doc["max_repos"] == 3


def test_the_workflows_table_starts_with_the_one_sweep_pass():
    doc = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    assert list(doc["workflows"]) == [SELF_RECONCILE]
    entry = doc["workflows"][SELF_RECONCILE]
    assert entry["repos"] == [PIPELINE]
    assert entry["why"] == "a sweep pass, which runs every 15 minutes anyway"


def _triggers(path: Path) -> set:
    """The events a workflow file's `on:` names, whichever form it takes.
    PyYAML reads a bare `on` key as the boolean True."""
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    on = doc.get("on", doc.get(True))
    if isinstance(on, str):
        return {on}
    return set(on or ())


def test_every_listed_workflow_can_be_dispatched():
    """`gh workflow run` answers 422 on a workflow that declares no
    `workflow_dispatch` — `agent-fix.yml`, `workflow_call` only, 422'd every
    sweep (run 29198533233, DRE-2056) — so a listed workflow is checked here
    rather than by a reviewer's eye. Only this repository's files are in
    reach: an entry on another repository widens this test first."""
    doc = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    assert doc["workflows"]
    for path, entry in doc["workflows"].items():
        assert entry["repos"] == [PIPELINE], (path, "read its `on:` on that repository")
        assert (ROOT / path).is_file(), path
        assert "workflow_dispatch" in _triggers(ROOT / path), path


def test_a_workflow_call_only_file_reads_as_not_dispatchable(tmp_path):
    called = tmp_path / "called.yml"
    called.write_text("on:\n  workflow_call:\n    inputs: {}\njobs: {}\n", encoding="utf-8")
    assert "workflow_dispatch" not in _triggers(called)
    listed = tmp_path / "listed.yml"
    listed.write_text("on: [schedule, workflow_dispatch]\njobs: {}\n", encoding="utf-8")
    assert "workflow_dispatch" in _triggers(listed)


def test_the_workflow_kind_dispatches_on_the_runs_own_token():
    doc = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    row = doc["kinds"]["workflow"]
    assert row["credential"] == "GH_DISPATCH_TOKEN"
    assert "GH_DISPATCH_TOKEN" in operator_do_ops.CREDENTIALS
    for said in ("actions: write", "DRE-1254", "reconcile.yml", "never a bureau App token"):
        assert said in row["mint"], said
    assert row["ops"]["workflow-dispatch"]["fields"] == {"repo": "repo", "workflow": "workflow"}


def test_each_kind_declares_the_grants_its_commands_need():
    doc = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    assert {kind: row["grants"] for kind, row in doc["kinds"].items()} == {
        "variable": {"actions_variables": "write"},
        "bot-pr": {"contents": "write", "pull_requests": "write"},
        "script": {"contents": "read"},
        "linear-admin": {},
        "workflow": {},
    }


def test_the_readme_states_the_new_kind_tables_caps_and_grants():
    readme = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))["_readme"]
    assert "No op runs or lists a workflow" not in readme
    for said in ("workflow", "fixture-title", "SANDBOX FIXTURE (", "max_repos", "workflows",
                 "grants", "GH_DISPATCH_TOKEN", "sandbox-card-file", "sandbox-card-cancel",
                 "path from the repository root", "bare file name", "workflow_dispatch",
                 "DRE-2056"):
        assert said in readme, said


def test_the_kinds_credentials_are_the_two_env_names():
    assert operator_do_ops.credential("variable") == "GH_TOKEN"
    assert operator_do_ops.credential("bot-pr") == "GH_TOKEN"
    assert operator_do_ops.credential("script") == "GH_TOKEN"
    assert operator_do_ops.credential("linear-admin") == "LINEAR_API_KEY"
    assert operator_do_ops.credential("workflow") == "GH_DISPATCH_TOKEN"
    for kind in ("deploy", "person", "initiative"):
        with pytest.raises(ValueError):
            operator_do_ops.credential(kind)


def _write(tmp_path, mutate) -> Path:
    doc = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    mutate(doc)
    path = tmp_path / "operator-do.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def test_load_refuses_a_deploy_kind(tmp_path):
    path = _write(tmp_path, lambda d: d["kinds"].__setitem__("deploy", d["kinds"]["script"]))
    with pytest.raises(ValueError, match="deploy"):
        operator_do_ops.load(path)


def test_load_refuses_a_kind_outside_the_machine_kinds(tmp_path):
    path = _write(tmp_path, lambda d: d["kinds"].__setitem__("initiative", d["kinds"]["script"]))
    with pytest.raises(ValueError, match="initiative"):
        operator_do_ops.load(path)


def test_load_refuses_a_credential_outside_the_two(tmp_path):
    path = _write(tmp_path, lambda d: d["kinds"]["script"].__setitem__("credential", "AWS_PROFILE"))
    with pytest.raises(ValueError, match="AWS_PROFILE"):
        operator_do_ops.load(path)


def test_load_refuses_a_command_naming_a_field_the_op_lacks(tmp_path):
    path = _write(tmp_path, lambda d: d["kinds"]["variable"]["ops"]["variable-list"]
                  .__setitem__("command", ["gh", "variable", "list", "-R", "{owner}"]))
    with pytest.raises(ValueError, match="owner"):
        operator_do_ops.load(path)


def test_load_refuses_a_kind_with_no_grants(tmp_path):
    path = _write(tmp_path, lambda d: d["kinds"]["variable"].pop("grants"))
    with pytest.raises(ValueError, match="grants"):
        operator_do_ops.load(path)


def test_load_refuses_a_grant_level_other_than_read_or_write(tmp_path):
    path = _write(tmp_path, lambda d: d["kinds"]["bot-pr"]["grants"].__setitem__("contents",
                                                                                  "admin"))
    with pytest.raises(ValueError, match="admin"):
        operator_do_ops.load(path)


@pytest.mark.parametrize("bad", [0, -1, True, "3", None])
def test_load_refuses_a_max_repos_that_is_not_a_positive_whole_number(tmp_path, bad):
    path = _write(tmp_path, lambda d: d.__setitem__("max_repos", bad))
    with pytest.raises(ValueError, match="max_repos"):
        operator_do_ops.load(path)


def test_load_refuses_a_workflow_entry_with_no_repos(tmp_path):
    path = _write(tmp_path, lambda d: d["workflows"][SELF_RECONCILE].pop("repos"))
    with pytest.raises(ValueError, match="self-reconcile"):
        operator_do_ops.load(path)


def test_the_shipped_file_loads():
    doc = operator_do_ops.load()
    assert set(doc["kinds"]) == DO_KINDS


# --- render, command_line, writes ------------------------------------------

RENDERED = [
    ({"op": "variable-set", "repo": DEMO, "name": "ALARM_REPAIR_LIVE", "value": "true"},
     ["gh", "variable", "set", "ALARM_REPAIR_LIVE", "--body", "true", "-R", DEMO], True),
    ({"op": "variable-delete", "repo": DEMO, "name": VARIABLE},
     ["gh", "variable", "delete", VARIABLE, "-R", DEMO], True),
    ({"op": "variable-list", "repo": DEMO},
     ["gh", "variable", "list", "-R", DEMO], False),
    ({"op": "branch-create", "repo": DEMO, "branch": "agent/DRE-7978-control", "from": SHA},
     ["gh", "api", "--method", "POST", f"repos/{DEMO}/git/refs",
      "-f", "ref=refs/heads/agent/DRE-7978-control", "-f", f"sha={SHA}"], True),
    ({"op": "file-put", "repo": DEMO, "branch": "agent/DRE-7978-control",
      "path": "briefs/groom-verify.md", "content": "hi\n", "message": "negative control"},
     ["gh", "api", "--method", "PUT", f"repos/{DEMO}/contents/briefs/groom-verify.md",
      "-f", "message=negative control", "-f", "content=aGkK",
      "-f", "branch=agent/DRE-7978-control"], True),
    ({"op": "pr-open", "repo": DEMO, "branch": "agent/DRE-7978-control",
      "title": "canary: do not merge", "body": "For DRE-7978.", "draft": True},
     ["gh", "api", "--method", "POST", f"repos/{DEMO}/pulls",
      "-f", "head=agent/DRE-7978-control", "-f", "base=main",
      "-f", "title=canary: do not merge", "-f", "body=For DRE-7978.", "-F", "draft=true"], True),
    ({"op": "pr-close", "repo": DEMO, "number": 1362},
     ["gh", "api", "--method", "PATCH", f"repos/{DEMO}/pulls/1362", "-f", "state=closed"], True),
    ({"op": "branch-delete", "repo": DEMO, "branch": "agent/DRE-7978-control"},
     ["gh", "api", "--method", "DELETE", f"repos/{DEMO}/git/refs/heads/agent/DRE-7978-control"],
     True),
    ({"op": "pr-view", "repo": DEMO, "number": 1362},
     ["gh", "api", f"repos/{DEMO}/pulls/1362"], False),
    ({"op": "project-status", "project": "onboard-sandbox: Onboard Sandbox", "status": "Completed"},
     ["python3", "scripts/operator_do.py", "linear", "project-status",
      "onboard-sandbox: Onboard Sandbox", "Completed"], True),
    ({"op": "sandbox-card-file", "title": FIXTURE_TITLE, "description": "a fixture."},
     ["python3", "scripts/operator_do.py", "linear", "sandbox-card-file", FIXTURE_TITLE,
      "a fixture."], True),
    ({"op": "sandbox-card-cancel", "title": FIXTURE_TITLE},
     ["python3", "scripts/operator_do.py", "linear", "sandbox-card-cancel", FIXTURE_TITLE], True),
    ({"op": "sandbox-initiative-mark", "initiative": "Sandbox: Initiatives proof"},
     ["python3", "scripts/operator_do.py", "linear", "sandbox-initiative-mark",
      "Sandbox: Initiatives proof"], True),
    ({"op": "sandbox-initiative-retire", "initiative": "Demo · Desk"},
     ["python3", "scripts/operator_do.py", "linear", "sandbox-initiative-retire",
      "Demo · Desk"], True),
    ({"op": "workflow-dispatch", "repo": PIPELINE, "workflow": SELF_RECONCILE},
     ["gh", "workflow", "run", SELF_RECONCILE, "--ref", "main", "-R", PIPELINE], True),
    ({"op": "script", "repo": "dreadnought-foundry/agent-bureau", "path": "scripts/proof_release.py",
      "args": ["check", "--repo", "dreadnought-foundry/agent-bureau",
               "--merge", "DRE-8620:4123:abc1234"]},
     ["python3", "scripts/proof_release.py", "check", "--repo",
      "dreadnought-foundry/agent-bureau", "--merge", "DRE-8620:4123:abc1234"], False),
]


@pytest.mark.parametrize("op,argv,writes", RENDERED, ids=[r[0]["op"] for r in RENDERED])
def test_render_turns_each_op_into_its_argv(op, argv, writes):
    assert operator_do_ops.render(op) == argv
    assert operator_do_ops.command_line(op) == shlex.join(argv)
    assert operator_do_ops.writes(op) is writes


def test_the_render_table_covers_every_op_in_the_file():
    doc = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    declared = {name for row in doc["kinds"].values() for name in row["ops"]}
    assert {r[0]["op"] for r in RENDERED} == declared


def test_writes_answers_as_the_file_declares():
    doc = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    for op, _argv, _writes in RENDERED:
        kind = next(k for k, row in doc["kinds"].items() if op["op"] in row["ops"])
        assert operator_do_ops.writes(op) is doc["kinds"][kind]["ops"][op["op"]]["writes"]


def test_a_draft_false_renders_false_and_a_value_is_one_argument():
    op = {"op": "pr-open", "repo": DEMO, "branch": "agent/DRE-1-x", "title": "a; rm -rf /",
          "body": "$(id)", "draft": False}
    argv = operator_do_ops.render(op)
    assert "-F" in argv and argv[argv.index("-F") + 1] == "draft=false"
    assert "title=a; rm -rf /" in argv and "body=$(id)" in argv


def test_render_refuses_an_op_not_in_the_file():
    for op in ({"op": "workflow-run", "repo": DEMO}, {"op": "initiative-status"}):
        with pytest.raises(ValueError):
            operator_do_ops.render(op)
        with pytest.raises(ValueError):
            operator_do_ops.writes(op)


def test_no_command_reaches_an_org_an_environment_or_a_secret():
    for op, _argv, _writes in RENDERED:
        argv = operator_do_ops.render(op)
        assert "--org" not in argv and "--env" not in argv and "-e" not in argv
        assert not any("secret" in a.lower() for a in argv)


# --- plan_repo --------------------------------------------------------------


def test_plan_repo_is_the_plans_one_repository():
    assert operator_do_ops.plan_repo(_plan("DRE-8623", "variable",
                                           {"op": "variable-list", "repo": DEMO},
                                           {"op": "variable-delete", "repo": DEMO,
                                            "name": VARIABLE})) == DEMO


def test_plan_repo_is_none_for_a_linear_admin_plan():
    assert operator_do_ops.plan_repo(_plan("DRE-7579", "linear-admin",
                                           {"op": "project-status", "status": "Completed",
                                            "project": "onboard-sandbox: Onboard Sandbox"})) is None


def test_plan_repo_is_the_first_of_two_repositories():
    assert operator_do_ops.plan_repo(_plan("DRE-8623", "variable",
                                           {"op": "variable-list", "repo": DEMO},
                                           {"op": "variable-list",
                                            "repo": "dreadnought-foundry/portico"})) == DEMO


def test_plan_repos_is_every_distinct_repository_in_first_seen_order():
    plan = _plan("DRE-8623", "variable",
                 {"op": "variable-list", "repo": "dreadnought-foundry/portico"},
                 {"op": "variable-list", "repo": DEMO},
                 {"op": "variable-list", "repo": "dreadnought-foundry/portico"},
                 {"op": "variable-list", "repo": PIPELINE})
    assert operator_do_ops.plan_repos(plan) == ["dreadnought-foundry/portico", DEMO, PIPELINE]


def test_plan_repos_is_empty_for_a_linear_admin_plan():
    assert operator_do_ops.plan_repos(_plan("DRE-7579", "linear-admin",
                                            {"op": "project-status", "status": "Completed",
                                             "project": "onboard-sandbox: Onboard Sandbox"})) == []


# --- check: what passes -----------------------------------------------------


def test_check_passes_a_quoted_repository_on_dre_8623():
    ok, refusals = _check("DRE-8623", "variable",
                          {"op": "variable-delete", "repo": DEMO, "name": VARIABLE},
                          {"op": "variable-list", "repo": DEMO})
    assert (ok, refusals) == (True, [])


def test_check_passes_the_labels_repository_on_a_card_labeled_repo_agent_bureau_demo():
    """DRE-8637's text quotes no `owner/name`, so on a card labeled
    `repo:agent-bureau-demo` the repository is the map's value for the slug."""
    ok, refusals = _check("DRE-8637", "variable",
                          {"op": "variable-set", "repo": DEMO, "name": "ALARM_REPAIR_LIVE",
                           "value": "true"},
                          card_repo="agent-bureau-demo")
    assert (ok, refusals) == (True, [])


def test_check_passes_a_project_status_on_dre_7579():
    ok, refusals = _check("DRE-7579", "linear-admin",
                          {"op": "project-status", "project": "onboard-sandbox: Onboard Sandbox",
                           "status": "Completed"})
    assert (ok, refusals) == (True, [])


def test_check_passes_a_bot_pr_on_a_quoted_branch_and_on_the_cards_own_branch():
    for branch in ("operator/replay-gate-negative-control", "agent/DRE-7978-negative-control"):
        ok, refusals = _check("DRE-7978", "bot-pr",
                              {"op": "branch-create", "repo": "dreadnought-foundry/bureau-pipeline",
                               "branch": branch, "from": SHA},
                              {"op": "file-put", "repo": "dreadnought-foundry/bureau-pipeline",
                               "branch": branch, "path": "briefs/groom-verify.md",
                               "content": "x\n", "message": "negative control"},
                              {"op": "pr-open", "repo": "dreadnought-foundry/bureau-pipeline",
                               "branch": branch, "title": "negative control", "body": "DRE-7978",
                               "draft": True})
        assert (ok, refusals) == (True, []), branch


def test_check_passes_twenty_ops():
    ops = [{"op": "variable-list", "repo": DEMO}] * 20
    assert _check("DRE-8623", "variable", *ops) == (True, [])


# --- check: what it refuses -------------------------------------------------


def test_check_refuses_an_initiative_status_op():
    ok, refusals = _check("DRE-7579", "linear-admin",
                          {"op": "initiative-status", "initiative": "Onboard Sandbox",
                           "status": "Completed"})
    assert not ok
    assert _refused(refusals, 1, "initiative-status", "not an op in config/operator-do.json")


def test_check_refuses_a_workflow_run_op():
    ok, refusals = _check("DRE-8846", "bot-pr",
                          {"op": "workflow-run", "repo": "dreadnought-foundry/agent-bureau",
                           "workflow": "merge-gate.yml"})
    assert not ok
    assert _refused(refusals, 1, "workflow-run", "not an op in config/operator-do.json")


def test_check_refuses_an_op_of_another_kind():
    ok, refusals = _check("DRE-7579", "linear-admin",
                          {"op": "variable-list", "repo": "dreadnought-foundry/agent-bureau"})
    assert not ok
    assert _refused(refusals, 1, "variable-list", "a variable op, and the card's kind is linear-admin")


def test_check_refuses_a_plan_kind_other_than_the_cards():
    ok, refusals = _check("DRE-7579", "variable",
                          {"op": "variable-list", "repo": "dreadnought-foundry/agent-bureau"})
    assert not ok
    assert any(r.startswith("plan: ") and "the card's kind is linear-admin" in r for r in refusals)


def test_check_refuses_a_plan_on_a_card_a_person_must_do():
    text = _text("DRE-8637") + "\nThe operator signs in to the console first."
    ok, refusals = _check("DRE-8637", "variable",
                          {"op": "variable-list", "repo": "dreadnought-foundry/bureau-pipeline"},
                          text=text)
    assert not ok
    assert any(r.startswith("plan: ") and "person" in r for r in refusals)


def test_check_refuses_a_repo_given_as_the_slug():
    ok, refusals = _check("DRE-8623", "variable",
                          {"op": "variable-list", "repo": "agent-bureau-demo"})
    assert not ok
    assert _refused(refusals, 1, "variable-list", "not a value of config/repo-map.json")
    assert any(DEMO in r for r in refusals)


def test_check_refuses_a_repo_in_another_organization_even_when_quoted():
    for repo in ("EveryBite/atlas", "DeltaSolv/deltasolv"):
        assert repo in REPO_MAP.values() and repo in _text("DRE-8623")
        ok, refusals = _check("DRE-8623", "variable", {"op": "variable-list", "repo": repo})
        assert not ok
        assert _refused(refusals, 1, "variable-list", "does not open dreadnought-foundry/"), repo


def test_check_refuses_a_repo_neither_the_labels_nor_quoted():
    ok, refusals = _check("DRE-8637", "variable",
                          {"op": "variable-list", "repo": "dreadnought-foundry/foundry"})
    assert not ok
    assert _refused(refusals, 1, "variable-list",
                    "neither the repo:bureau-pipeline label's repository nor quoted")


#: Four repositories of the map in the organization, each quoted in a text.
FOUR = [PIPELINE, DEMO, "dreadnought-foundry/agent-bureau", "dreadnought-foundry/portico"]


def test_check_passes_a_plan_naming_two_quoted_repositories_of_the_map():
    text = f"{_text('DRE-8637')}\nList the variables of `{FOUR[2]}` and `{FOUR[3]}`."
    ok, refusals = _check("DRE-8637", "variable",
                          {"op": "variable-list", "repo": FOUR[2]},
                          {"op": "variable-list", "repo": FOUR[3]}, text=text)
    assert (ok, refusals) == (True, [])


def test_check_refuses_a_plan_naming_more_than_max_repos_repositories():
    text = _text("DRE-8637") + "\n" + " ".join(f"`{repo}`" for repo in FOUR)
    ok, refusals = _check("DRE-8637", "variable",
                          *({"op": "variable-list", "repo": repo} for repo in FOUR), text=text)
    assert not ok
    assert refusals == ["plan: it names 4 repositories, more than max_repos 3"]


def test_check_still_refuses_one_repository_of_two_outside_the_organization():
    assert "EveryBite/atlas" in _text("DRE-8623")
    ok, refusals = _check("DRE-8623", "variable",
                          {"op": "variable-list", "repo": DEMO},
                          {"op": "variable-list", "repo": "EveryBite/atlas"})
    assert not ok
    assert refusals == ["op 2 variable-list: `EveryBite/atlas` does not open dreadnought-foundry/ "
                        "— the App reaches no other organization"]


def test_check_refuses_a_variable_name_the_card_does_not_quote():
    ok, refusals = _check("DRE-8637", "variable",
                          {"op": "variable-set", "repo": "dreadnought-foundry/bureau-pipeline",
                           "name": "ALARM_REPAIR_MODE", "value": "true"})
    assert not ok
    assert _refused(refusals, 1, "variable-set", "`ALARM_REPAIR_MODE` is not quoted")


def test_check_refuses_a_variable_name_quoted_only_inside_fenced_code():
    text = _text("DRE-8637") + "\n```\ngh variable set ALARM_REPAIR_MODE --body true\n```\n"
    ok, refusals = _check("DRE-8637", "variable",
                          {"op": "variable-set", "repo": "dreadnought-foundry/bureau-pipeline",
                           "name": "ALARM_REPAIR_MODE", "value": "true"}, text=text)
    assert not ok
    assert _refused(refusals, 1, "variable-set", "`ALARM_REPAIR_MODE` is not quoted")


def test_check_refuses_a_name_found_only_inside_a_longer_word():
    ok, refusals = _check("DRE-8637", "variable",
                          {"op": "variable-set", "repo": "dreadnought-foundry/bureau-pipeline",
                           "name": "ALARM_REPAIR", "value": "true"})
    assert not ok
    assert _refused(refusals, 1, "variable-set", "`ALARM_REPAIR` is not quoted")


def test_check_refuses_a_project_name_the_card_does_not_quote():
    ok, refusals = _check("DRE-7942", "linear-admin",
                          {"op": "project-status", "project": "onboard-sandbox: Onboard Sandbox",
                           "status": "Completed"})
    assert not ok
    assert _refused(refusals, 1, "project-status", "is not quoted")


def test_check_refuses_a_project_status_outside_completed_and_canceled():
    ok, refusals = _check("DRE-7579", "linear-admin",
                          {"op": "project-status", "project": "onboard-sandbox: Onboard Sandbox",
                           "status": "Archived"})
    assert not ok
    assert _refused(refusals, 1, "project-status", "Archived")


def test_check_refuses_a_branch_the_card_does_not_quote():
    for branch in ("operator/some-other-branch", "agent/DRE-9999-not-this-card"):
        ok, refusals = _check("DRE-7978", "bot-pr",
                              {"op": "branch-delete", "repo": "dreadnought-foundry/bureau-pipeline",
                               "branch": branch})
        assert not ok
        assert _refused(refusals, 1, "branch-delete", f"`{branch}` is not quoted"), branch


def test_check_refuses_the_default_branch_even_when_quoted():
    assert "`main`" in _text("DRE-7978")
    for op in ({"op": "branch-delete", "branch": "main"},
               {"op": "file-put", "branch": "main", "path": "briefs/groom-verify.md",
                "content": "x", "message": "m"}):
        op = {**op, "repo": "dreadnought-foundry/bureau-pipeline"}
        ok, refusals = _check("DRE-7978", "bot-pr", op)
        assert not ok
        assert _refused(refusals, 1, op["op"], "never written"), op["op"]


def test_check_refuses_a_workflow_file_the_card_does_not_quote():
    ok, refusals = _check("DRE-7978", "bot-pr",
                          {"op": "file-put", "repo": "dreadnought-foundry/bureau-pipeline",
                           "branch": "operator/replay-gate-negative-control",
                           "path": ".github/workflows/groom-replay-gate.yml",
                           "content": "x", "message": "m"})
    assert not ok
    assert _refused(refusals, 1, "file-put", "`.github/workflows/groom-replay-gate.yml` is not quoted")


def test_check_refuses_a_linear_ops_dump_comments_script():
    ok, refusals = _check("DRE-8623", "variable",
                          {"op": "script", "repo": "dreadnought-foundry/bureau-pipeline",
                           "path": "scripts/linear_ops.py", "args": ["dump-comments", "DRE-8623"]})
    assert not ok
    assert _refused(refusals, 1, "script", "`scripts/linear_ops.py` is not on the script list")


def test_check_refuses_proof_release_with_other_arguments():
    for args in (["check", "--repo", "dreadnought-foundry/portico", "--merge", "DRE-1:2:abc1234"],
                 ["record", "--repo", "dreadnought-foundry/agent-bureau"],
                 ["check", "--repo", "dreadnought-foundry/agent-bureau"],
                 ["check", "--repo", "dreadnought-foundry/agent-bureau", "--write", "x"]):
        ok, refusals = _check("DRE-8623", "variable",
                              {"op": "script", "repo": "dreadnought-foundry/agent-bureau",
                               "path": "scripts/proof_release.py", "args": args})
        assert _refused(refusals, 1, "script", "arguments"), args


def test_a_well_formed_proof_release_check_is_refused_for_its_kind_alone():
    ok, refusals = _check("DRE-8623", "variable",
                          {"op": "script", "repo": "dreadnought-foundry/agent-bureau",
                           "path": "scripts/proof_release.py",
                           "args": ["check", "--repo", "dreadnought-foundry/agent-bureau",
                                    "--merge", "DRE-8620:4123:abc1234"]})
    assert not ok
    assert refusals == ["op 1 script: a script op, and the card's kind is variable"]


@pytest.mark.parametrize("switch", ["OPERATOR_AGENT_LIVE", "OPERATOR_AGENT_DO_LIVE",
                                    "OPERATOR_AGENT_LIVE_OFF_UNTIL",
                                    "OPERATOR_AGENT_DO_LIVE_OFF_UNTIL"])
def test_check_refuses_the_agents_own_switches_even_when_quoted(switch):
    text = _text("DRE-8637") + f"\nSet `{switch}` to `true`."
    ok, refusals = _check("DRE-8637", "variable",
                          {"op": "variable-set", "repo": "dreadnought-foundry/bureau-pipeline",
                           "name": switch, "value": "true"}, text=text)
    assert not ok
    assert refusals == [f"op 1 variable-set: `{switch}` is the agent's own switch"]


SWITCHES = ["OPERATOR_AGENT_LIVE", "OPERATOR_AGENT_DO_LIVE", "OPERATOR_AGENT_LIVE_OFF_UNTIL",
            "OPERATOR_AGENT_DO_LIVE_OFF_UNTIL"]


@pytest.mark.parametrize("switch", SWITCHES)
@pytest.mark.parametrize("spell", [str.lower, str.title], ids=["lower", "mixed"])
def test_check_refuses_the_agents_own_switches_in_any_letter_case(switch, spell):
    """GitHub reads a variable name without letter case: `operator_agent_do_live`
    is `OPERATOR_AGENT_DO_LIVE`."""
    name = spell(switch)
    text = _text("DRE-8637") + f"\nSet `{name}` to `true`."
    for op in ({"op": "variable-set", "name": name, "value": "true"},
               {"op": "variable-delete", "name": name}):
        op = {**op, "repo": "dreadnought-foundry/bureau-pipeline"}
        ok, refusals = _check("DRE-8637", "variable", op, text=text)
        assert not ok
        assert refusals == [f"op 1 {op['op']}: `{switch}` is the agent's own switch"], name


WORKFLOW = ".github/workflows/groom-replay-gate.yml"


@pytest.mark.parametrize("path", [f"./{WORKFLOW}", ".github//workflows/groom-replay-gate.yml",
                                  ".github/./workflows/groom-replay-gate.yml",
                                  ".github/workflows//groom-replay-gate.yml",
                                  ".GitHub/Workflows/groom-replay-gate.yml",
                                  "briefs/groom-verify.md?ref=main", "briefs/groom-verify.md#x",
                                  "briefs/%2e%2e/groom-verify.md", "briefs/groom\x01verify.md",
                                  "./briefs/groom-verify.md", "briefs//groom-verify.md",
                                  "briefs/./groom-verify.md"])
def test_check_refuses_a_path_spelled_around_its_guard(path):
    """A workflow file is only ever one the card names, however its path is
    written, and nothing in a path reaches past `repos/{repo}/contents/`."""
    ok, refusals = _check("DRE-7978", "bot-pr",
                          {"op": "file-put", "repo": "dreadnought-foundry/bureau-pipeline",
                           "branch": "operator/replay-gate-negative-control", "path": path,
                           "content": "x", "message": "m"})
    assert not ok
    assert _refused(refusals, 1, "file-put", f"`{path}` is not"), refusals


@pytest.mark.parametrize("branch", ["operator/x?y", "operator/x#y", "operator/x%2fy",
                                    "operator/x\x01y", "operator/../x", "operator/./x",
                                    "operator//x"])
def test_check_refuses_a_quoted_branch_that_reaches_past_its_url(branch):
    text = _text("DRE-7978") + f"\nDelete the branch `{branch}`."
    ok, refusals = _check("DRE-7978", "bot-pr",
                          {"op": "branch-delete", "repo": "dreadnought-foundry/bureau-pipeline",
                           "branch": branch}, text=text)
    assert not ok
    assert _refused(refusals, 1, "branch-delete", f"`{branch}` is not a branch name"), refusals


BAD_VALUES = [["x"], {"x": 1}, 7, None]
BAD_IDS = ["list", "dict", "int", "none"]


@pytest.mark.parametrize("bad", BAD_VALUES, ids=BAD_IDS)
def test_check_never_raises_on_a_wrong_typed_value_in_any_field_of_any_op(bad):
    doc = operator_do_ops.load()
    for kind, row in doc["kinds"].items():
        for name, spec in row["ops"].items():
            for field in ["op", *spec["fields"]]:
                op = {"op": name, **{f: "x" for f in spec["fields"]}, field: bad}
                ok, refusals = operator_do_ops.check(_plan("DRE-8623", kind, op),
                                                     _text("DRE-8623"), REPO_MAP, None)
                assert not ok and refusals, (name, field)
                for refusal in refusals:
                    assert re.match(r"^(plan|op 1 [a-z-]+): \S", refusal), refusal


@pytest.mark.parametrize("bad", BAD_VALUES, ids=BAD_IDS)
def test_check_never_raises_on_a_wrong_typed_plan_key(bad):
    for key in ("card", "kind", "step", "reason", "ops", "continues"):
        plan = {**_plan("DRE-8623", "variable", {"op": "variable-list", "repo": DEMO}), key: bad}
        ok, refusals = operator_do_ops.check(plan, _text("DRE-8623"), REPO_MAP, None)
        if (key, bad) != ("continues", None):
            assert not ok and refusals, key


@pytest.mark.parametrize("bad", BAD_VALUES, ids=BAD_IDS)
def test_check_refuses_a_script_path_that_is_not_text(bad):
    ok, refusals = _check("DRE-8623", "variable",
                          {"op": "script", "repo": "dreadnought-foundry/agent-bureau",
                           "path": bad, "args": ["check"]})
    assert not ok
    assert _refused(refusals, 1, "script", "is not a script path")


@pytest.mark.parametrize("bad", BAD_VALUES, ids=BAD_IDS)
def test_plan_repo_raises_only_value_error_on_a_repo_that_is_not_text(bad):
    with pytest.raises(ValueError):
        operator_do_ops.plan_repo(_plan("DRE-8623", "variable",
                                        {"op": "variable-list", "repo": bad}))
    with pytest.raises(ValueError):
        operator_do_ops.plan_repo({**_plan("DRE-8623", "variable"), "ops": 7})


def test_render_refuses_a_spread_that_is_not_a_list():
    with pytest.raises(ValueError):
        operator_do_ops.render({"op": "script", "repo": "dreadnought-foundry/agent-bureau",
                                "path": "scripts/proof_release.py", "args": "check"})


def test_check_refuses_more_than_max_ops():
    ops = [{"op": "variable-list", "repo": DEMO}] * 21
    ok, refusals = _check("DRE-8623", "variable", *ops)
    assert not ok
    assert any(r.startswith("plan: ") and "21 ops" in r and "20" in r for r in refusals)


def test_check_refuses_a_missing_or_extra_field():
    ok, refusals = _check("DRE-8637", "variable",
                          {"op": "variable-set", "repo": "dreadnought-foundry/bureau-pipeline",
                           "name": "ALARM_REPAIR_LIVE"},
                          {"op": "variable-list", "repo": "dreadnought-foundry/bureau-pipeline",
                           "org": "dreadnought-foundry"})
    assert not ok
    assert _refused(refusals, 1, "variable-set", "value")
    assert _refused(refusals, 2, "variable-list", "org")


def test_check_refuses_a_branch_create_from_a_branch_name():
    ok, refusals = _check("DRE-7978", "bot-pr",
                          {"op": "branch-create", "repo": "dreadnought-foundry/bureau-pipeline",
                           "branch": "operator/replay-gate-negative-control", "from": "main"})
    assert not ok
    assert _refused(refusals, 1, "branch-create", "commit sha")


def test_check_refuses_a_plan_with_no_ops_or_a_bad_shape():
    assert _check("DRE-8637", "variable") == (False, ["plan: it names no op"])
    ok, refusals = operator_do_ops.check([], _text("DRE-8637"), REPO_MAP, "bureau-pipeline")
    assert not ok and refusals


def test_every_refusal_names_the_op_or_the_plan():
    _ok, refusals = _check("DRE-8623", "linear-admin",
                           {"op": "variable-list", "repo": "agent-bureau-demo"},
                           {"op": "initiative-status"},
                           {"op": "variable-set", "repo": "EveryBite/atlas",
                            "name": "OPERATOR_AGENT_DO_LIVE", "value": "true"})
    assert refusals
    for refusal in refusals:
        assert re.match(r"^(plan|op \d+ [a-z-]+): \S", refusal), refusal


# --- close_rule -------------------------------------------------------------

#: The two closes no fixture card names, each added to a fixture card's text as
#: one sentence. The first is DRE-8927's, word for word.
CARD_DONE = "This card closes with `card-done`."
OWN_PR_MERGE = "This card closes on the merge of the pull request it opens."


def test_close_rules_are_the_four():
    assert operator_do_ops.CLOSE_RULES == ("record-outcome", "card-done", "own-pr-merge", "none")


def test_close_rule_reads_record_the_outcome_on_dre_7328():
    row = _row("DRE-7328")
    assert operator_do_ops.close_rule(row["title"], _description("DRE-7328")) == "record-outcome"
    assert operator_do_ops.close_rule("", _description("DRE-7328")) == "record-outcome"


def test_close_rule_reads_none_on_the_cards_that_name_no_close():
    for card in ("DRE-8637", "DRE-8623", "DRE-8846", "DRE-7579", "DRE-7942"):
        assert operator_do_ops.close_rule(_row(card)["title"], _description(card)) == "none", card


def test_a_pull_request_merging_is_not_the_cards_close():
    """DRE-7978 waits on another pull request's merge and closes its own
    unmerged: no sentence says the card closes on a merge."""
    assert "pull request merges" in _description("DRE-7978")
    assert operator_do_ops.close_rule(_row("DRE-7978")["title"], _description("DRE-7978")) == "none"


def test_close_rule_reads_card_done():
    row = _row("DRE-8637")
    assert operator_do_ops.close_rule(row["title"],
                                      f"{_description('DRE-8637')}\n\n{CARD_DONE}") == "card-done"


def test_close_rule_reads_own_pr_merge():
    row = _row("DRE-8846")
    assert operator_do_ops.close_rule(row["title"],
                                      f"{_description('DRE-8846')}\n\n{OWN_PR_MERGE}") == "own-pr-merge"


def test_close_rule_takes_the_first_in_order():
    title = _row("DRE-7328")["title"]
    assert operator_do_ops.close_rule(title, f"{CARD_DONE} {OWN_PR_MERGE}") == "record-outcome"
    assert operator_do_ops.close_rule("x", f"{OWN_PR_MERGE} {CARD_DONE}") == "card-done"


def test_close_rule_does_not_read_a_sentence_inside_fenced_code():
    sentence = _row("DRE-7328")["excerpts"][2]["text"]
    for fence in ("```", "~~~"):
        description = f"{_description('DRE-8637')}\n\n{fence}\n{sentence}\n{CARD_DONE}\n{fence}\n"
        assert operator_do_ops.close_rule(_row("DRE-8637")["title"], description) == "none"
    assert operator_do_ops.close_rule(_row("DRE-8637")["title"], sentence) == "record-outcome"


# --- the fixture ------------------------------------------------------------


def test_the_fixture_holds_exactly_the_seven_live_cards():
    cards = [r["card"] for r in _fixture()]
    assert cards == FIXTURE_CARDS


def test_every_fixture_row_keeps_the_board_fixtures_shape():
    for record in _fixture():
        assert set(record) == {"card", "lane", "title", "labels", "excerpts"}, record["card"]
        assert re.fullmatch(r"DRE-\d+", record["card"])
        assert record["lane"] in ("Hand-work", "Queued", "Done"), record["card"]
        assert isinstance(record["labels"], list) and record["labels"], record["card"]
        assert sum(l.startswith("repo:") for l in record["labels"]) == 1, record["card"]
        assert 1 <= len(record["excerpts"]) <= 3, record["card"]
        for excerpt in record["excerpts"]:
            assert set(excerpt) == {"from", "created_at", "text"}, record["card"]
            assert excerpt["from"] in ("description", "comment"), record["card"]
            if excerpt["from"] == "description":
                assert excerpt["created_at"] is None, record["card"]
            else:
                assert re.fullmatch(r"\d{4}-\d\d-\d\dT[\d:.]+Z", excerpt["created_at"])
            text = excerpt["text"]
            assert text.strip() and len(text) <= 300, record["card"]
            assert "\n" not in text and "\r" not in text, record["card"]


def test_the_fixture_cards_read_as_the_kinds_the_hygiene_lane_gives_them():
    kinds = {card: operator_step_kind.classify(_row(card)["title"], _description(card))[1]
             for card in FIXTURE_CARDS}
    assert kinds == {"DRE-8637": "variable", "DRE-8623": "variable", "DRE-8846": "bot-pr",
                     "DRE-7579": "linear-admin", "DRE-7942": "linear-admin",
                     "DRE-7978": "bot-pr", "DRE-7328": "variable"}


# --- what this card adds names no person ------------------------------------

ADDED = [CONFIG_PATH, MODULE_PATH, FIXTURE, Path(__file__)]


def test_nothing_added_names_a_person_an_email_or_a_sign_in():
    sign = "sign" + r"(?:-in|ed-in|s in| in)\b"
    for path in ADDED:
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", text), path.name
        assert not re.search(r"\bS" + r"id\b|Conk" + r"lin", text), path.name
        if path != Path(__file__):
            assert not re.search(sign, text, re.IGNORECASE), path.name


def test_the_module_is_pure():
    source = MODULE_PATH.read_text(encoding="utf-8")
    for word in ("subprocess", "urllib", "requests", "os.system", "linear_ops"):
        assert word not in source, word


# --- DRE-9719: a listed workflow, dispatched on the run's own token ---------

DISPATCH_TEXT = (f"Dispatch it: `gh workflow run` the workflow `{SELF_RECONCILE}` on "
                 f"`{PIPELINE}`, once.")


def _row_check(kind: str, *ops, text: str, card_repo="bureau-pipeline", row=True,
               card="DRE-9731"):
    return operator_do_ops.check(_plan(card, kind, *ops), text, REPO_MAP, card_repo, row=row)


def _dispatch(workflow=SELF_RECONCILE, repo=PIPELINE):
    return {"op": "workflow-dispatch", "repo": repo, "workflow": workflow}


def test_the_dispatch_card_text_classes_workflow():
    assert operator_step_kind.classify(DISPATCH_TEXT, "")[:2] == ("machine", "workflow")


@pytest.mark.parametrize("row", [True, False])
def test_check_passes_a_listed_workflow_quoted_on_the_cards_own_repository(row):
    assert _row_check("workflow", _dispatch(), text=DISPATCH_TEXT, row=row) == (True, [])


def test_check_refuses_a_workflow_off_the_table():
    text = DISPATCH_TEXT + "\nOr `.github/workflows/tests.yml`."
    ok, refusals = _row_check("workflow", _dispatch(".github/workflows/tests.yml"), text=text)
    assert not ok
    assert refusals == [f"op 1 workflow-dispatch: `.github/workflows/tests.yml` is not on the "
                        f"workflows list ({SELF_RECONCILE})"]


def test_check_refuses_a_repository_off_the_workflows_entry():
    ok, refusals = _row_check("workflow", _dispatch(repo=DEMO), text=DISPATCH_TEXT,
                              card_repo="agent-bureau-demo")
    assert not ok
    assert refusals == [f"op 1 workflow-dispatch: `{DEMO}` is not a repository `{SELF_RECONCILE}` "
                        f"may be dispatched on ({PIPELINE})"]


def test_check_refuses_a_repository_other_than_the_cards_own():
    ok, refusals = _row_check("workflow", _dispatch(), text=DISPATCH_TEXT,
                              card_repo="agent-bureau-demo")
    assert not ok
    assert refusals == [f"op 1 workflow-dispatch: `{PIPELINE}` is not the repo:agent-bureau-demo "
                        "label's repository — the run's own token reaches no other"]


def test_check_refuses_a_workflow_the_card_does_not_quote():
    for text in ("Dispatch it: `gh workflow run` the sweep once.",
                 f"Dispatch it once.\n```\ngh workflow run {SELF_RECONCILE}\n```\n"):
        ok, refusals = _row_check("workflow", _dispatch(), text=text)
        assert not ok
        assert refusals == [f"op 1 workflow-dispatch: `{SELF_RECONCILE}` is not quoted in the "
                            "card's text"], text


@pytest.mark.parametrize("extra", [{"inputs": {"x": "y"}}, {"ref": "agent/DRE-9731-x"}])
def test_the_dispatch_op_takes_no_inputs_and_no_ref(extra):
    ok, refusals = _row_check("workflow", {**_dispatch(), **extra}, text=DISPATCH_TEXT)
    assert not ok
    assert _refused(refusals, 1, "workflow-dispatch", f"unknown field `{next(iter(extra))}`")


# --- DRE-9719: a sandbox fixture card, filed and canceled -------------------

FIXTURE_TEXT = f"File one card titled {FIXTURE_TITLE}, then cancel it."


def test_check_passes_a_quoted_fixture_title_on_both_sandbox_ops():
    assert operator_step_kind.classify(FIXTURE_TEXT, "")[:2] == ("machine", "linear-admin")
    for row in (True, False):
        assert _row_check("linear-admin",
                          {"op": "sandbox-card-file", "title": FIXTURE_TITLE,
                           "description": "The stock card."},
                          {"op": "sandbox-card-cancel", "title": FIXTURE_TITLE},
                          text=FIXTURE_TEXT, row=row) == (True, []), row


@pytest.mark.parametrize("title", ["Fixture (DRE-9731) the stock card",
                                   "sandbox fixture (DRE-9731) the stock card",
                                   "SANDBOX FIXTURE DRE-9731 the stock card"])
def test_check_refuses_a_fixture_title_that_does_not_open_the_prefix(title):
    text = f"{FIXTURE_TEXT}\nOr {title}."
    for op in ({"op": "sandbox-card-file", "title": title, "description": "x"},
               {"op": "sandbox-card-cancel", "title": title}):
        ok, refusals = _row_check("linear-admin", op, text=text)
        assert not ok
        assert refusals == [f"op 1 {op['op']}: `{title}` does not open `SANDBOX FIXTURE (`"]


def test_check_refuses_a_fixture_title_the_card_does_not_quote():
    title = "SANDBOX FIXTURE (DRE-9731) another card"
    for op in ({"op": "sandbox-card-file", "title": title, "description": "x"},
               {"op": "sandbox-card-cancel", "title": title}):
        ok, refusals = _row_check("linear-admin", op, text=FIXTURE_TEXT)
        assert not ok
        assert refusals == [f"op 1 {op['op']}: `{title}` is not quoted in the card's text"]


def test_check_refuses_a_fixture_title_on_more_than_one_line():
    title = "SANDBOX FIXTURE (DRE-9731)\nthe stock card"
    ok, refusals = _row_check("linear-admin", {"op": "sandbox-card-cancel", "title": title},
                              text=f"{FIXTURE_TEXT}\n{title}")
    assert not ok
    assert _refused(refusals, 1, "sandbox-card-cancel", "is not one line")


# --- DRE-9719: a row is checked as declared ---------------------------------

ROW_VARIABLE = {"op": "variable-set", "repo": PIPELINE, "name": "ALARM_REPAIR_LIVE",
                "value": "true"}
#: Three cards, each quoting the variable, whose text classes as another kind.
ROW_CARDS = {
    "bot-pr": ("Open a draft pull request, then set `ALARM_REPAIR_LIVE` to `true`.",
               "plan: kind variable, and the card's kind is bot-pr"),
    "deploy": ("After the deploy, set `ALARM_REPAIR_LIVE` to `true`.",
               "plan: the card's kind is deploy, which the agent never does"),
    "person": ("Set `ALARM_REPAIR_LIVE` to `true`.",
               "plan: the card is a person's step (no machine kind matched), and the agent "
               "does none"),
}


@pytest.mark.parametrize("classed", list(ROW_CARDS))
def test_a_row_passes_whatever_the_cards_text_classes(classed):
    text, _refusal = ROW_CARDS[classed]
    assert operator_step_kind.classify(text, "")[1] == classed
    assert _row_check("variable", ROW_VARIABLE, text=text, row=True) == (True, [])


@pytest.mark.parametrize("classed", list(ROW_CARDS))
def test_without_row_the_same_plan_is_refused_as_today(classed):
    text, refusal = ROW_CARDS[classed]
    ok, refusals = _row_check("variable", ROW_VARIABLE, text=text, row=False)
    assert not ok
    assert refusal in refusals


def test_row_is_false_unless_asked():
    text, refusal = ROW_CARDS["deploy"]
    ok, refusals = operator_do_ops.check(_plan("DRE-9731", "variable", ROW_VARIABLE), text,
                                         REPO_MAP, "bureau-pipeline")
    assert not ok and refusal in refusals


def test_a_row_never_calls_classify(monkeypatch):
    def classify(*args, **kwargs):
        raise AssertionError("classify was called under row=True")
    monkeypatch.setattr(operator_step_kind, "classify", classify)
    for text, _refusal in ROW_CARDS.values():
        assert _row_check("variable", ROW_VARIABLE, text=text, row=True) == (True, [])
    with pytest.raises(AssertionError):
        _row_check("variable", ROW_VARIABLE, text=ROW_CARDS["deploy"][0], row=False)


def test_a_row_compares_each_op_with_the_plans_declared_kind():
    text = "Set the repository variable `ALARM_REPAIR_LIVE` to `true`."
    assert operator_step_kind.classify(text, "")[1] == "variable"
    ok, refusals = _row_check("bot-pr", ROW_VARIABLE, text=text, row=True)
    assert not ok
    assert refusals == ["op 1 variable-set: a variable op, and the plan's kind is bot-pr"]


def test_a_row_still_needs_a_kind_the_agent_does():
    for kind in ("deploy", "person", None):
        ok, refusals = _row_check(kind, ROW_VARIABLE, text=ROW_CARDS["deploy"][0], row=True)
        assert not ok
        assert f"plan: kind {kind!r} is not a kind the agent does" in refusals, kind


@pytest.mark.parametrize("op", [
    {"op": "variable-set", "repo": PIPELINE, "name": "OPERATOR_AGENT_LIVE", "value": "true"},
    {"op": "variable-delete", "repo": PIPELINE, "name": "operator_agent_live"},
    {"op": "sandbox-card-file", "title": FIXTURE_TITLE,
     "description": "then set OPERATOR_AGENT_LIVE to true"},
], ids=["set", "delete", "fixture"])
def test_a_row_naming_the_agents_own_switch_is_still_refused(op):
    kind = "linear-admin" if op["op"].startswith("sandbox") else "variable"
    text = f"{FIXTURE_TEXT}\nSet `OPERATOR_AGENT_LIVE` and `operator_agent_live`."
    ok, refusals = _row_check(kind, op, text=text, row=True)
    assert not ok
    assert f"op 1 {op['op']}: `OPERATOR_AGENT_LIVE` is the agent's own switch" in refusals


# --- DRE-9719: the grants a row needs ---------------------------------------


def test_needs_names_each_repositorys_grants_by_its_ops_kind():
    plan = _plan("DRE-9731", "variable",
                 {"op": "variable-set", "repo": PIPELINE, "name": "X", "value": "1"},
                 {"op": "branch-create", "repo": DEMO, "branch": "agent/DRE-9731-x", "from": SHA})
    assert operator_do_ops.needs(plan) == {
        PIPELINE: {"actions_variables": "write"},
        DEMO: {"contents": "write", "pull_requests": "write"},
    }


def test_needs_takes_the_stronger_level_and_names_nothing_for_a_token_less_kind():
    plan = _plan("DRE-9731", "script",
                 {"op": "script", "repo": PIPELINE, "path": "scripts/proof_release.py",
                  "args": []},
                 {"op": "pr-view", "repo": PIPELINE, "number": 1},
                 {"op": "workflow-dispatch", "repo": DEMO, "workflow": SELF_RECONCILE},
                 {"op": "sandbox-card-cancel", "title": FIXTURE_TITLE})
    assert operator_do_ops.needs(plan) == {
        PIPELINE: {"contents": "write", "pull_requests": "write"}}


def test_unmet_names_exactly_the_need_the_installation_does_not_hold():
    needs = {PIPELINE: {"actions_variables": "write"},
             DEMO: {"contents": "write", "pull_requests": "write"}}
    held = {PIPELINE: {"actions_variables": "read", "contents": "write"},
            DEMO: {"contents": "write", "pull_requests": "write", "actions": "write"}}
    assert operator_do_ops.unmet(needs, held) == [
        f"actions_variables=read on {PIPELINE}, needs write"]


def test_unmet_reads_write_as_satisfying_read_and_a_missing_grant_as_none():
    assert operator_do_ops.unmet({PIPELINE: {"contents": "read"}},
                                 {PIPELINE: {"contents": "write"}}) == []
    assert operator_do_ops.unmet({PIPELINE: {"contents": "read", "pull_requests": "write"}},
                                 {PIPELINE: {}}) == [
        f"contents=none on {PIPELINE}, needs read",
        f"pull_requests=none on {PIPELINE}, needs write"]


def test_unmet_reads_an_unread_or_absent_repository_as_holding_nothing():
    needs = {PIPELINE: {"contents": "read"}, DEMO: {"contents": "write"}}
    assert operator_do_ops.unmet(needs, {PIPELINE: "unread 404"}) == [
        f"contents=none on {PIPELINE}, needs read", f"contents=none on {DEMO}, needs write"]


# --- DRE-10355: a demo or proof initiative, marked sandbox or retired --------

#: The text a row's card might carry; a fixture-initiative need not be quoted.
INITIATIVE_TEXT = "Retire the demo initiatives the console shows the CEO."
README_CARVE_OUT = (
    "No op sets a secret or reaches an organization or an environment: a step that needs any "
    "of them is refused by check and left for a person. An initiative is reached by exactly two "
    "ops, sandbox-initiative-mark and sandbox-initiative-retire, and only one whose name opens "
    "`Demo · ` or `Sandbox: ` (the `fixture-initiative` field); a step on any other initiative, "
    "or any other change to one, is refused by check and left for a person.")


def test_the_two_initiative_ops_are_linear_admin_writes_of_one_fixture_initiative_field():
    doc = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    ops = doc["kinds"]["linear-admin"]["ops"]
    for name in ("sandbox-initiative-mark", "sandbox-initiative-retire"):
        assert ops[name]["fields"] == {"initiative": "fixture-initiative"}, name
        assert ops[name]["writes"] is True, name
        assert ops[name]["command"] == ["python3", "scripts/operator_do.py", "linear", name,
                                        "{initiative}"], name
    assert "fixture-initiative" in operator_do_ops.FIELD_TYPES
    assert "initiative" not in doc["kinds"]


def test_check_passes_a_demo_and_a_sandbox_initiative():
    ok, refusals = _row_check("linear-admin",
                              {"op": "sandbox-initiative-retire", "initiative": "Demo · Desk"},
                              {"op": "sandbox-initiative-mark",
                               "initiative": "Sandbox: Initiatives proof"},
                              text=INITIATIVE_TEXT)
    assert (ok, refusals) == (True, [])


@pytest.mark.parametrize("name", ["Forge", "DeltaSolv MVP", "demo · Desk", "Demo - Desk",
                                  "Sandbox Initiatives proof", " Demo · Desk", "Demo ·Desk"])
def test_check_refuses_an_initiative_that_does_not_open_a_fixture_prefix(name):
    for op in ("sandbox-initiative-mark", "sandbox-initiative-retire"):
        ok, refusals = _row_check("linear-admin", {"op": op, "initiative": name},
                                  text=f"{INITIATIVE_TEXT}\n{name}")
        assert not ok
        assert refusals == [f"op 1 {op}: `{name}` is not a fixture-initiative — it does not "
                            "open `Demo · ` or `Sandbox: `"], (op, name)


def test_check_refuses_forge_on_the_retire_op_naming_the_fixture_initiative_rule():
    ok, refusals = _row_check("linear-admin",
                              {"op": "sandbox-initiative-retire", "initiative": "Forge"},
                              text="Retire `Forge`.")
    assert not ok
    assert _refused(refusals, 1, "sandbox-initiative-retire", "fixture-initiative")


def test_check_refuses_a_fixture_initiative_on_more_than_one_line_or_not_text():
    ok, refusals = _row_check("linear-admin",
                              {"op": "sandbox-initiative-retire",
                               "initiative": "Demo · Desk\nForge"}, text=INITIATIVE_TEXT)
    assert not ok
    assert _refused(refusals, 1, "sandbox-initiative-retire", "is not one line")
    for bad in BAD_VALUES:
        ok, refusals = _row_check("linear-admin",
                                  {"op": "sandbox-initiative-mark", "initiative": bad},
                                  text=INITIATIVE_TEXT)
        assert not ok
        assert _refused(refusals, 1, "sandbox-initiative-mark", "fixture-initiative")


def test_check_refuses_any_other_field_on_an_initiative_op():
    ok, refusals = _row_check("linear-admin",
                              {"op": "sandbox-initiative-mark", "initiative": "Demo · Desk",
                               "status": "Completed"}, text=INITIATIVE_TEXT)
    assert not ok
    assert _refused(refusals, 1, "sandbox-initiative-mark", "unknown field `status`")


def test_the_initiative_ops_need_no_app_grant_and_name_no_repository():
    plan = _plan("DRE-9731", "linear-admin",
                 {"op": "sandbox-initiative-retire", "initiative": "Demo · Desk"})
    assert operator_do_ops.needs(plan) == {}
    assert operator_do_ops.plan_repos(plan) == []


def test_the_readme_carries_the_initiative_carve_out_word_for_word():
    readme = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))["_readme"]
    assert "an Initiative is not an op" not in readme
    assert README_CARVE_OUT in readme
    assert 'fixture-initiative is one line that opens exactly "Demo · " or "Sandbox: "' in readme
    for said in ("sandbox-initiative-mark", "sandbox-initiative-retire", "non-archived",
                 "never create a label", "never archive or delete", "`Canceled`"):
        assert said in readme, said
