"""RED-first: the Operator Agent's model path is gone, and what the Machine Steps
rows rely on is kept (DRE-9730, epic DRE-9716).

The CEO's decision of 2026-11-14 retired the run in which a model reads a card
and plans or decides its step: a machine step is a typed row in the card's own
pull request, applied by fixed code with a receipt (`scripts/machine_steps.py`,
DRE-9721). DRE-9729 deleted the Operator Agent's workflow; this card removes
the code only that workflow ran — `operator_agent.py`'s `select` and `decide`
and the card file the model read, `operator_decide.py`'s reader of the
model's answer and the decision it made, `operator_agent_apply.py`'s `claim`,
`apply`, `do-claim` and `do-post` with the studio, ceo and done-already
writes, `operator_do.py`'s `read`, and `operator_green_light.py` whole.

What is kept, and held here so it cannot go by accident:

  * every name `operator_do.py`, `operator_do_ops.py` and `machine_steps.py`
    reach in the three modules — read off their own source, so a name a
    kept module starts to use is held too;
  * the names the card keeps by name (`KEPT`): the receipt
    `machine_steps.py` composes (`Decision`, `do_receipt_text`), the close
    path (`do_close`, `close_by_rule`, `_receipt_url`, `_linear_card`,
    `_read_close`, `_owed`) and every name it calls, `fingerprint`,
    `do_ending_from_receipt`, `do_claim_text`, `CLOSES`, `OUTPUT_CHARS`, and
    `operator_do.run` with its `tag` keyword;
  * a live `machine_steps.apply`, stubbed only at its I/O, still building its
    `Decision`, posting its receipt, making its close through
    `close_by_rule` and printing its `ran:` lines under `machine-step:`.

And no script under `scripts/` builds a prompt that asks a model to plan or
decide a card's step. The prompt itself lived in the deleted workflow's YAML,
which `tests/test_no_model_plans_a_step.py` keeps from coming back; in
`scripts/` such a prompt is the code on either side of it, and it has four
shapes, each read off a script's code — never its docstrings, which may name
the retired path in the past tense:

  * `ANSWER_SHAPE`: a tuple, list or set of strings holding both `outcome`
    and `step` — the keys of a model's answer naming a card's step;
  * `OUTCOMES_SHAPE`: one holding `do`, `studio` and `ceo` — the outcomes a
    model chose between;
  * `PLAN_FILES`: a string naming `.plan.json` or `.choices.json` — the plan
    or the business choice a model writes for a script to read back;
  * `FOR_MODEL`: the string `for_model` — a card marked for the model's
    pass.

Run: cd bureau-pipeline && python3 -m pytest tests/test_operator_kept_paths.py -v
"""
from __future__ import annotations

import ast
import inspect
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(ROOT / "tests"))

import machine_steps  # noqa: E402
import operator_agent  # noqa: E402
import operator_agent_apply  # noqa: E402
import operator_decide  # noqa: E402
import operator_do  # noqa: E402
import operator_do_ops  # noqa: E402

import test_machine_steps as ms  # noqa: E402 — the board, the shell, the console

#: The three modules the model path lived in.
MODULES = {"operator_agent": operator_agent, "operator_decide": operator_decide,
           "operator_agent_apply": operator_agent_apply}
#: The kept modules whose reach into the three is held whole.
IMPORTERS = ("operator_do.py", "operator_do_ops.py", "machine_steps.py")

#: The names the card keeps by name, each in its module.
KEPT = {
    "operator_decide": (
        "CLOSES", "OUTPUT_CHARS", "Decision", "do_receipt_text", "fingerprint",
        "do_ending_from_receipt", "do_claim_text", "guard_returned",
        "do_decision_from_receipt", "do_close_failed_text", "DO", "LOG_TAG",
        "do_word", "do_fingerprint", "CLOSED", "CLOSING_RULES", "GUARD_RETURN_TAG"),
    "operator_agent_apply": (
        "do_close", "close_by_rule", "_receipt_url", "_linear_card", "_read_close",
        "_owed", "_do_comments", "_close_failed", "_post", "_pull_request", "_lane",
        "_same_lane", "_labels", "_records", "refusal_line", "_refused", "_say", "main",
        "CLOSE_CLOSED", "CLOSE_WAITS", "CLOSE_LATER", "CLOSE_NEVER"),
    "operator_agent": ("ROOT", "_repo_map", "_lane", "_labels", "_when"),
}

#: The names the model path held, and nothing kept may define again.
REMOVED = {
    "operator_agent": ("select", "decide", "card_file", "do_standing", "standing_action",
                       "green_light_standing", "pending_trigger", "mark", "main",
                       "BEGIN", "END", "ACTIONS"),
    "operator_decide": ("read_answer", "decide", "three_lines", "receipt_text",
                        "decision_from_receipt", "newest_receipt", "keep_stands",
                        "log_line", "unread_line", "ANSWER_KEYS", "OUTCOMES",
                        "GREEN_LIGHT_OUTCOMES", "UNREAD_LIMIT"),
    "operator_agent_apply": ("claim", "apply", "do_claim", "do_post", "blockers", "_studio",
                             "_receipt_text", "_cmd_claim", "_cmd_apply", "_cmd_do_claim",
                             "_cmd_do_post", "read_decision", "_BLOCKERS_QUERY"),
}
#: The commands the Operator Agent's own modules no longer offer.
REMOVED_COMMANDS = ("select", "decide", "claim", "apply", "do-claim", "do-post", "read")
OPERATOR_SCRIPTS = ("operator_agent.py", "operator_decide.py", "operator_agent_apply.py",
                    "operator_do.py")

ANSWER_SHAPE = frozenset({"outcome", "step"})
OUTCOMES_SHAPE = frozenset({"do", "studio", "ceo"})
PLAN_FILES = (".plan.json", ".choices.json")
FOR_MODEL = "for_model"


# --------------------------------------------------------------------------- #
# what is kept                                                                 #
# --------------------------------------------------------------------------- #


def _reached(path: Path) -> set:
    """`(module, name)` for every attribute the file reads off one of the three."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {(node.value.id, node.attr) for node in ast.walk(tree)
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
            and node.value.id in MODULES}


def _missing() -> list:
    """Every kept name its module no longer defines, as `module.name`."""
    wanted = {(module, name) for module, names in KEPT.items() for name in names}
    for importer in IMPORTERS:
        wanted |= _reached(SCRIPTS / importer)
    return sorted(f"{module}.{name}" for module, name in wanted
                  if not hasattr(MODULES[module], name))


def test_the_kept_modules_import():
    for module in (operator_do, operator_do_ops, machine_steps):
        assert module.__name__ in sys.modules


def test_each_importer_reaches_the_three_modules():
    """Not vacuous: the source read finds the reach the card names."""
    reached = set().union(*(_reached(SCRIPTS / name) for name in IMPORTERS))
    for name in (("operator_decide", "CLOSES"), ("operator_decide", "OUTPUT_CHARS"),
                 ("operator_decide", "Decision"), ("operator_decide", "do_receipt_text"),
                 ("operator_agent_apply", "close_by_rule"),
                 ("operator_agent_apply", "_receipt_url"), ("operator_agent", "ROOT")):
        assert name in reached, name


def test_every_kept_name_is_defined():
    assert _missing() == []


@pytest.mark.parametrize("module, name", [(m, n) for m, names in KEPT.items() for n in names])
def test_the_check_fails_when_a_kept_name_is_gone(monkeypatch, module, name):
    monkeypatch.delattr(MODULES[module], name)
    assert f"{module}.{name}" in _missing()


def test_the_check_fails_when_a_name_an_importer_reaches_is_gone(monkeypatch):
    """A name held only because a kept module reads it, not because `KEPT`
    names it."""
    assert "OUTPUT_CHARS" in KEPT["operator_decide"]
    assert ("operator_decide", "TOKEN_MARK") in _reached(SCRIPTS / "machine_steps.py")
    monkeypatch.delattr(operator_decide, "TOKEN_MARK")
    assert _missing() == ["operator_decide.TOKEN_MARK"]


def test_run_keeps_its_tag_keyword():
    tag = inspect.signature(operator_do.run).parameters["tag"]
    assert tag.kind is inspect.Parameter.POSITIONAL_OR_KEYWORD
    assert tag.default == operator_decide.LOG_TAG


def test_the_close_rules_start_from_closes():
    pattern, _name = operator_decide.CLOSES[0]
    assert operator_do_ops.close_rule("t", "When done, Record the outcome.") == "record-outcome"
    assert pattern.search("Record the outcome")


def test_do_claim_text_still_writes_a_claim_the_readers_read():
    decision = _decision()
    claim = operator_decide.do_claim_text(decision, ["gh variable list -R o/r"], NOW)
    assert operator_decide.do_ending_from_receipt(claim)["ending"] == "claimed"
    assert operator_decide.do_word(claim) == "do-claim"


# --- the fingerprint, carried from the deleted tests/test_operator_decide.py --


NOW = datetime(2026, 11, 2, 17, 5, tzinfo=UTC)
CARD = {"title": "agent-bureau: delete the variable OLD_FLAG",
        "description": "Delete `OLD_FLAG` from dreadnought-foundry/agent-bureau.",
        "lane": "Hand-work", "labels": ["repo:agent-bureau", "operator-step"]}


def _decision(**changes):
    return operator_decide.Decision(**{
        "card": "DRE-9001", "repo": "agent-bureau", "lane": "In Progress", "outcome": "do",
        "reason": "the card asks it after merge", "step": "delete the variable",
        "act": "", "deploy": False, "evidence": [], "host_cannot": [], "finding": "",
        "question": "", "recommendation": "", "choices": None, "held": "",
        "fingerprint": operator_decide.fingerprint(CARD), **changes})


def test_the_fingerprint_is_twelve_hex():
    assert re.fullmatch(r"[0-9a-f]{12}", operator_decide.fingerprint(CARD))


def test_the_fingerprint_changes_with_the_title_and_the_description():
    for key in ("title", "description"):
        assert operator_decide.fingerprint(CARD) != operator_decide.fingerprint(
            {**CARD, key: CARD[key] + " now"})


def test_the_fingerprint_ignores_the_lane_and_the_labels():
    assert operator_decide.fingerprint(CARD) == operator_decide.fingerprint(
        {**CARD, "lane": "Done", "labels": ["no-code"]})


# --- guard_returned, carried from the deleted tests/test_operator_decide.py ---


def _record(body, at, pipeline=True):
    return {"body": body, "authored_by_pipeline": pipeline, "created_at": at}


@pytest.mark.parametrize("guard_at, returned", [
    ("2026-11-02T17:06:00.000Z", True), ("2026-11-02T16:00:00.000Z", False), (None, False)])
def test_guard_returned_reads_a_return_after_a_closing_receipt_only(guard_at, returned):
    transcript = {"card": "DRE-9001", "kind": "variable", "dry_run": False,
                  "commands": [{"command": "gh variable list -R o/r", "writes": False,
                                "exit": 0, "output": "x"}], "failed": False,
                  "pull_request": None}
    receipt = _record(operator_decide.do_receipt_text(
        _decision(), transcript, {"ending": "close", "rule": "card-done"}, NOW),
        "2026-11-02T17:05:00.000Z")
    records = [receipt]
    if guard_at is not None:
        guard = _record(f"{operator_decide.GUARD_RETURN_TAG}: no record", guard_at, False)
        records = [guard, receipt] if guard_at < receipt["created_at"] else [receipt, guard]
    assert operator_decide.guard_returned(records, receipt) is returned


# --------------------------------------------------------------------------- #
# a live machine_steps.apply                                                   #
# --------------------------------------------------------------------------- #


@pytest.fixture
def world(tmp_path, monkeypatch):
    """`tests/test_machine_steps.py`'s board, shell and console: every read
    through the door and the lane history, every command, the grant read and
    the console's outcome door stubbed, and nothing else."""
    for name in machine_steps.SECRETS:
        monkeypatch.delenv(name, raising=False)
    for name, value in ms.TOKENS.items():
        monkeypatch.setenv(name, value)
    board, shell, console = ms.Board(), ms.Shell(), ms.Console()
    with board.patched(), shell.patched(), console.patched():
        yield tmp_path, board, shell, console


def test_a_live_apply_builds_its_decision_posts_its_receipt_and_closes_through_close_by_rule(
        world, capsys):
    root, board, shell, console = world
    ms._write(root, "DRE-9001-set-flag.json", ms._plan())
    board.add(ms.CARD, description=f"{ms.TEXT}\n\n{ms.RECORD_OUTCOME}")
    built, closes = [], []
    real_text, real_close = operator_decide.do_receipt_text, operator_agent_apply.close_by_rule

    def text_spy(decision, *args, **kwargs):
        built.append(decision)
        return real_text(decision, *args, **kwargs)

    def close_spy(*args, **kwargs):
        closes.append(args)
        return real_close(*args, **kwargs)

    with patch.object(operator_decide, "do_receipt_text", side_effect=text_spy), \
            patch.object(operator_agent_apply, "close_by_rule", side_effect=close_spy):
        assert ms._round(root) == 0
    out = capsys.readouterr().out.splitlines()

    (decision,) = built
    assert isinstance(decision, operator_decide.Decision)
    assert (decision.card, decision.outcome, decision.step) == (
        ms.CARD, operator_decide.DO, "set the repository variable SOME_FLAG")
    card = board.cards[ms.CARD]
    assert decision.fingerprint == operator_decide.fingerprint(card)

    (receipt,) = ms._receipts(board, ms.CARD)
    assert ms._body(receipt)[-1] == "close: record-outcome"
    ((card_id, _issue, rule, step, _url, _at, *_rest),) = closes
    assert (card_id, rule, step) == (ms.CARD, "record-outcome",
                                     "set the repository variable SOME_FLAG")
    assert len(console.calls) == 1

    line = f"gh variable set SOME_FLAG --body true -R {ms.BP}"
    assert shell.ran == [line.split(" ")]
    assert f"machine-step: {ms.CARD} ran: {line} — exit 0" in out
    assert f"machine-step: {ms.CARD} closed — record-outcome · console" in out
    assert not [said for said in out if said.startswith(operator_decide.LOG_TAG)]


# --------------------------------------------------------------------------- #
# what is gone                                                                 #
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("module, name", [(m, n) for m, names in REMOVED.items() for n in names])
def test_the_model_path_is_gone(module, name):
    assert not hasattr(MODULES[module], name), f"{module}.{name}"


def test_operator_green_light_does_not_exist():
    assert not (SCRIPTS / "operator_green_light.py").exists()


def _commands(path: Path) -> set:
    """Every `add_parser("<name>", …)` the file makes."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {node.args[0].value for node in ast.walk(tree)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and node.func.attr == "add_parser" and node.args
            and isinstance(node.args[0], ast.Constant)}


def test_no_operator_script_offers_a_removed_command():
    for name in OPERATOR_SCRIPTS:
        assert not _commands(SCRIPTS / name) & set(REMOVED_COMMANDS), name
    assert _commands(SCRIPTS / "operator_agent_apply.py") == {"do-close"}


def test_no_script_offers_do_claim_or_do_post():
    for path in sorted(SCRIPTS.rglob("*.py")):
        assert not _commands(path) & {"do-claim", "do-post"}, path


def test_operator_do_has_no_read():
    for name in ("read_card", "_cmd_read", "_ISSUE_QUERY"):
        assert not hasattr(operator_do, name), name
    assert "## read" not in operator_do.__doc__
    assert "read" not in _commands(SCRIPTS / "operator_do.py")


# --------------------------------------------------------------------------- #
# no script builds a prompt that plans or decides a card's step               #
# --------------------------------------------------------------------------- #


def _docstrings(tree) -> set:
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            first = node.body[0] if node.body else None
            if (isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant)
                    and isinstance(first.value.value, str)):
                found.add(id(first.value))
    return found


def step_prompt_shapes(source: str) -> list:
    """The shapes of a step-deciding prompt `source`'s code holds — see the
    module docstring — each named once, docstrings never read."""
    tree = ast.parse(source)
    docs = _docstrings(tree)
    shapes = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
            said = {e.value for e in node.elts
                    if isinstance(e, ast.Constant) and isinstance(e.value, str)}
            if ANSWER_SHAPE <= said:
                shapes.add("a model's answer naming a card's outcome and step")
            if OUTCOMES_SHAPE <= said:
                shapes.add("the outcomes a model chose between")
        elif (isinstance(node, ast.Constant) and isinstance(node.value, str)
              and id(node) not in docs):
            if any(name in node.value for name in PLAN_FILES):
                shapes.add("a plan or choice a model writes")
            if node.value == FOR_MODEL:
                shapes.add("a card marked for the model")
    return sorted(shapes)


def test_no_script_builds_a_prompt_that_plans_or_decides_a_cards_step():
    found = {}
    for path in sorted(SCRIPTS.rglob("*.py")):
        shapes = step_prompt_shapes(path.read_text(encoding="utf-8"))
        if shapes:
            found[str(path.relative_to(ROOT))] = shapes
    assert found == {}


@pytest.mark.parametrize("source, shape", [
    ('ANSWER_KEYS = ("card", "outcome", "step", "reason")\n',
     "a model's answer naming a card's outcome and step"),
    ('OUTCOMES = ["do", "studio", "ceo", "done-already"]\n',
     "the outcomes a model chose between"),
    ('def plan(card):\n    return f"{card}.plan.json"\n', "a plan or choice a model writes"),
    ('PATH = "answers/DRE-1.choices.json"\n', "a plan or choice a model writes"),
    ('def mark(row):\n    row["for_model"] = True\n', "a card marked for the model"),
])
def test_each_shape_is_found(source, shape):
    assert shape in step_prompt_shapes(source)


def test_a_docstring_naming_the_retired_path_is_no_prompt():
    source = ('"""The model wrote `<CARD>.plan.json` and `for_model` rows, once."""\n'
              'def f():\n    """Its answer had `outcome` and `step`."""\n    return 1\n')
    assert step_prompt_shapes(source) == []

