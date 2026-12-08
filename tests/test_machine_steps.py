"""RED-first tests: a rows file in a pull request, applied after merge (DRE-9783, epic DRE-9716).

`scripts/machine_steps.py` is the fixed code that applies a machine step a
card owes after merge. The step is written as a rows file,
`.github/bureau/machine-steps/DRE-<n>-<slug>.json`, in the card's own pull
request and reviewed with it. `check` reads the directory offline; `pending`
lists the files whose card carries no receipt yet, and the closes still owed;
`apply` reads the grants once, then re-reads each card, decides already done,
skipped, held or checked, runs a checked plan through `operator_do.run` with
the `machine-step:` tag, and posts one receipt per file quoting each command
and its exit. The close a receipt names is made through
`operator_agent_apply.close_by_rule`, factored out of `do_close`.

Every scenario runs over `Board`: the cards, their threads and their lane
history, served only through `door_reads.cards` and `linear_ops.lane_history`.
Linear's own transport raises if anything else reaches it, so a test that
passes has read cards through those two and through nothing else. Commands,
`git`, the grant read and the console's outcome door are stubbed.

Run: cd bureau-pipeline && python3 -m pytest tests/test_machine_steps.py -v
"""
from __future__ import annotations

import ast
import contextlib
import json
import os
import re
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import console_outcome  # noqa: E402
import door_reads  # noqa: E402
import linear_ops  # noqa: E402
import operator_agent_apply  # noqa: E402
import operator_decide  # noqa: E402
import operator_do  # noqa: E402
import pipeline_act  # noqa: E402

import machine_steps  # noqa: E402

FLEET = "user-fleet"
PERSON = "user-person"
SHA = "0123456789abcdef0123456789abcdef01234567"
ADDED = "2026-12-01T10:00:00-08:00"
DIR = ".github/bureau/machine-steps"

BP = "dreadnought-foundry/bureau-pipeline"
DEMO = "dreadnought-foundry/agent-bureau-demo"
CARD = "DRE-9001"
SECOND = "DRE-9002"

RECORD_OUTCOME = "When the step has run, Record the outcome in the console."
#: The applier's own switch, read off its config so renaming it cannot drop
#: the guard that refuses a rows file naming it (the critic's finding 1).
SWITCH = json.loads((ROOT / "config" / "machine-steps.json").read_text(encoding="utf-8"))["switch"]
TEXT = ("Set `SOME_FLAG`, `OTHER_FLAG` and `THIRD_FLAG` on "
        "dreadnought-foundry/bureau-pipeline and dreadnought-foundry/agent-bureau-demo.")


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(at: datetime) -> str:
    return at.strftime("%Y-%m-%dT%H:%M:%S.000Z")


# --------------------------------------------------------------------------- #
# the rows                                                                     #
# --------------------------------------------------------------------------- #


def _op(name="SOME_FLAG", repo=BP, value="true", op="variable-set") -> dict:
    out = {"op": op, "repo": repo}
    if op != "variable-list":
        out["name"] = name
    if op == "variable-set":
        out["value"] = value
    return out


def _plan(card=CARD, ops=None, continues=None, kind="variable",
          step="set the repository variable SOME_FLAG") -> dict:
    return {"card": card, "kind": kind, "step": step,
            "reason": "the card asks it after merge",
            "ops": ops if ops is not None else [_op()], "continues": continues}


def _write(root: Path, name: str, plan) -> str:
    folder = root / DIR
    folder.mkdir(parents=True, exist_ok=True)
    text = plan if isinstance(plan, str) else json.dumps(plan, indent=2)
    (folder / name).write_text(text, encoding="utf-8")
    return f"{DIR}/{name}"


# --------------------------------------------------------------------------- #
# the board                                                                    #
# --------------------------------------------------------------------------- #


class Board:
    """The cards, their threads and their lane history; every read through
    `door_reads.cards` or `linear_ops.lane_history`, every comment through
    `linear_ops.cmd_comment`."""

    def __init__(self):
        self.cards: dict = {}
        self.door_calls: list = []
        self.history_calls: list = []
        self.posted: list = []
        self.unreadable: set = set()
        self.state_moves: list = []
        self.url_reads: list = []
        self.clock = _now() - timedelta(hours=1)
        #: `body -> problem | None`: what Linear answers a comment; None lands it.
        self.refuse_comment = None

    def add(self, card=CARD, *, title="bureau-pipeline: set the flags", description=TEXT,
            state="In Progress", labels=("repo:bureau-pipeline", "no-code"), history=()):
        self.cards[card] = {"title": title, "description": description, "state": state,
                            "labels": list(labels), "comments": [],
                            "history": list(history)}

    def say(self, card, body, *, user=FLEET, at=None):
        """A comment, each one a second after the one before."""
        self.clock += timedelta(seconds=1)
        self.cards[card]["comments"].append(
            {"body": body, "createdAt": _iso(at or self.clock), "user": {"id": user}})

    def bodies(self, card) -> list:
        return [c["body"] for c in self.cards[card]["comments"]]

    # -- the two reads ------------------------------------------------------

    def door_cards(self, ids, *, max_age, comments=50, seen_after=None, **kw):
        self.door_calls.append({"ids": list(ids), "max_age": max_age, "comments": comments,
                                "seen_after": seen_after, **kw})
        out = []
        for ident in ids:
            if ident in self.unreadable:
                raise linear_ops.LinearError(f"{ident}: Linear answered 500")
            card = self.cards.get(ident)
            if card is None:
                continue
            out.append({
                "id": f"id-{ident}", "identifier": ident, "title": card["title"],
                "description": card["description"], "state": {"name": card["state"]},
                "labels": {"nodes": [{"name": n} for n in card["labels"]]},
                "comments": {"pageInfo": {"hasNextPage": False, "endCursor": None},
                             "nodes": list(reversed(card["comments"]))}})
        return out

    def lane_history(self, ident, first=50):
        self.history_calls.append(ident)
        return list(self.cards[ident]["history"])

    # -- the writes ---------------------------------------------------------

    def cmd_comment(self, ident, body, *flags):
        problem = self.refuse_comment(body) if self.refuse_comment else None
        if problem:
            return problem
        self.posted.append((ident, body))
        self.say(ident, body)
        return None

    def cmd_state(self, ident, lane, expect=None, **kw):
        self.state_moves.append((ident, lane, expect))
        self.cards[ident]["state"] = lane
        return True

    def receipt_url(self, card, receipt):
        self.url_reads.append(card)
        return self.url_for(card, receipt)

    def url_for(self, card, receipt):
        """The URL Linear would answer, without counting a read."""
        for n, comment in enumerate(self.cards[card]["comments"]):
            if comment["body"] == receipt.get("body"):
                return f"https://linear.app/dreadnoughtfoundry/issue/{card}#comment-{n:04d}"
        return None

    @contextlib.contextmanager
    def patched(self):
        def never(*a, **kw):
            raise AssertionError("a read reached Linear outside door_reads.cards and "
                                 "linear_ops.lane_history")

        with contextlib.ExitStack() as stack:
            stack.enter_context(patch.object(door_reads, "cards", side_effect=self.door_cards))
            stack.enter_context(patch.object(linear_ops, "lane_history",
                                             side_effect=self.lane_history))
            stack.enter_context(patch.object(linear_ops, "viewer_id", return_value=FLEET))
            stack.enter_context(patch.object(linear_ops, "cmd_comment",
                                             side_effect=self.cmd_comment))
            stack.enter_context(patch.object(linear_ops, "cmd_state", side_effect=self.cmd_state))
            stack.enter_context(patch.object(operator_agent_apply, "_receipt_url",
                                             side_effect=self.receipt_url))
            for name in ("gql", "gql_paged"):
                stack.enter_context(patch.object(linear_ops, name, side_effect=never))
            for name in ("linear_cards", "linear_lane_history"):
                stack.enter_context(patch.object(door_reads, name, side_effect=never))
            yield self


class Shell:
    """`git`, the commands a plan runs, and the grant read."""

    def __init__(self, added=None, fails=(), grants=None):
        self.added = dict(added or {})
        self.fails = set(fails)
        self.ran: list = []
        #: The env each command was handed, in order.
        self.envs: list = []
        self.git_calls: list = []
        self.grants = grants
        self.grant_calls: list = []

    def git(self, root, args):
        self.git_calls.append(list(args))
        if list(args) == ["rev-parse", "--is-shallow-repository"]:
            return "false"
        if list(args) == ["rev-parse", "HEAD"]:
            return SHA
        if args[:4] == ["log", "--diff-filter=A", "-1", "--format=%cI"]:
            return self.added.get(args[-1], ADDED)
        raise AssertionError(f"an unexpected git call: {args}")

    def one(self, argv, env):
        self.ran.append(list(argv))
        self.envs.append(dict(env))
        code = 1 if any(word in self.fails for word in argv) else 0
        return code, "", f"ran {argv[2] if len(argv) > 2 else argv}"

    def read_grants(self, repos):
        self.grant_calls.append(list(repos))
        if self.grants is not None:
            return {repo: self.grants for repo in repos}
        return {repo: {"actions": "read", "actions_variables": "write",
                       "contents": "write", "pull_requests": "write"} for repo in repos}

    @contextlib.contextmanager
    def patched(self, git=True):
        with contextlib.ExitStack() as stack:
            if git:
                stack.enter_context(patch.object(machine_steps, "_git", side_effect=self.git))
            stack.enter_context(patch.object(operator_do, "_one", side_effect=self.one))
            stack.enter_context(patch.object(operator_do, "grants", side_effect=self.read_grants))
            yield self


class Console:
    """`console_outcome.record`, answering one status for every call."""

    def __init__(self, status=200):
        self.status = status
        self.calls: list = []

    def record(self, card, outcome, receipt_url):
        self.calls.append((card, outcome, receipt_url))
        if self.status == 200:
            return console_outcome.Answer(200, "recorded", "recorded")
        return console_outcome.Answer(self.status, None, f"http-{self.status}", "refused")

    @contextlib.contextmanager
    def patched(self):
        with patch.object(console_outcome, "record", side_effect=self.record):
            yield self


@pytest.fixture(autouse=True)
def _no_credentials(monkeypatch):
    """No credential value set by an earlier suite reaches these tests: the
    scrubber would read a one-letter value as a token in every line."""
    for name in machine_steps.SECRETS:
        monkeypatch.delenv(name, raising=False)


#: Each kind's token as the workflow hands it to `Apply` (DRE-9722): the
#: read token as `GH_TOKEN`, and one write token per App-token kind.
TOKENS = {"GH_TOKEN": "ghs_read_token_444", "GH_TOKEN_VARIABLE": "ghs_variable_token_555",
          "GH_TOKEN_BOT_PR": "ghs_bot_pr_token_666"}


@pytest.fixture
def world(tmp_path, monkeypatch):
    for name, value in TOKENS.items():
        monkeypatch.setenv(name, value)
    board, shell, console = Board(), Shell(), Console()
    with board.patched(), shell.patched(), console.patched():
        yield tmp_path, board, shell, console


def _pending(root: Path, capsys=None) -> tuple:
    out = root / "pending.json"
    if out.exists():
        out.unlink()
    code = machine_steps.main(["pending", "--out", str(out), "--root", str(root)])
    data = json.loads(out.read_text()) if out.exists() else None
    return code, data


def _apply(root: Path, *, dry_run=False) -> int:
    args = ["apply", "--pending", str(root / "pending.json"), "--root", str(root)]
    return machine_steps.main(args + (["--dry-run"] if dry_run else []))


def _round(root: Path, *, dry_run=False) -> int:
    code, _data = _pending(root)
    assert code == 0
    return _apply(root, dry_run=dry_run)


def _receipts(board: Board, card: str) -> list:
    """The card's machine-step comments, the claims that stand before each
    file's commands left out."""
    return [b for c, b in board.posted if c == card and b.startswith("🧾 machine-step:")
            and not b.splitlines()[0].endswith(" — claimed")]


def _claims(board: Board, card: str) -> list:
    return [b for c, b in board.posted if c == card and b.startswith("🧾 machine-step:")
            and b.splitlines()[0].endswith(" — claimed")]


def _body(receipt: str) -> list:
    """The receipt's lines without the act registry's trailer."""
    trailer = f"{pipeline_act.TRAILER_MARK} {pipeline_act.TRAILER_TAG}:"
    return [line for line in receipt.strip().splitlines()
            if not line.startswith(trailer)] if trailer not in receipt else \
        receipt.split(trailer)[0].strip().splitlines()


# --------------------------------------------------------------------------- #
# check — offline                                                              #
# --------------------------------------------------------------------------- #


def _check(root: Path, capsys) -> tuple:
    code = machine_steps.main(["check", "--root", str(root)])
    return code, capsys.readouterr().out


def test_check_passes_a_rows_file_with_continues_null_and_with_continues_set(tmp_path, capsys):
    _write(tmp_path, "DRE-9001-set-flag.json", _plan())
    _write(tmp_path, "DRE-9002-set-other.json", _plan(
        card=SECOND, continues={"after": "2026-12-08T17:00Z", "remains": "a person checks it"}))
    code, out = _check(tmp_path, capsys)
    assert code == 0, out
    assert out.splitlines()[-1] == (
        f"machine-step: check — 2 rows file(s) pass in {tmp_path}/{DIR}/")


def test_check_passes_an_absent_directory_naming_the_directory_it_read(tmp_path, capsys):
    assert not (tmp_path / DIR).exists()
    code, out = _check(tmp_path, capsys)
    assert code == 0, out
    assert out.splitlines() == [f"machine-step: check — 0 rows file(s) pass in {tmp_path}/{DIR}/"]


def test_check_without_root_reads_the_pipeline_checkouts_own_directory(capsys):
    code = machine_steps.main(["check"])
    out = capsys.readouterr().out
    assert code == 0, out
    assert out.splitlines()[-1].endswith(f" rows file(s) pass in {ROOT}/{DIR}/")


@pytest.mark.parametrize("name, plan, reason", [
    ("DRE-9001-wrong-card.json", _plan(card=SECOND), "is DRE-9002's, and the file name is DRE-9001's"),
    ("DRE-9001-unknown-op.json", _plan(ops=[{"op": "secret-set", "repo": BP, "name": "X"}]),
     "op 1: 'secret-set' is not an op in config/operator-do.json"),
    ("DRE-9001-switch.json", _plan(ops=[_op(name="OPERATOR_AGENT_DO_LIVE")]),
     "op 1: `OPERATOR_AGENT_DO_LIVE` is the agent's own switch"),
    # The applier's own switch, read off config/machine-steps.json: a rows
    # file must not turn the applier off (the critic's finding 1).
    ("DRE-9001-own-switch.json", _plan(ops=[_op(op="variable-delete", name=SWITCH)]),
     f"op 1: `{SWITCH}` is the rows applier's own switch"),
    ("DRE-9001-own-switch-lower.json", _plan(ops=[_op(name="OTHER_FLAG"),
                                                  _op(name=SWITCH.lower(), value="off")]),
     f"op 2: `{SWITCH}` is the rows applier's own switch"),
    ("DRE-9001-continues.json", _plan(continues={"after": "tomorrow"}),
     "continues is neither null nor {after: YYYY-MM-DDTHH:MMZ, remains}"),
    ("DRE-9001-Bad Name.json", _plan(), "is not named DRE-<n>-<slug>.json"),
    ("DRE-9001-not-json.json", "{not json", "is not readable JSON"),
    ("DRE-9001-no-continues.json", {k: v for k, v in _plan().items() if k != "continues"},
     "missing key continues"),
    # A field of the wrong JSON type renders, so only a type check catches it
    # offline (the critic's finding on DRE-9721).
    ("DRE-9001-repo-int.json", _plan(ops=[_op(repo=123)]), "op 1: `repo` must be text"),
    ("DRE-9001-name-null.json", _plan(ops=[_op(name=None)]), "op 1: `name` must be text"),
    ("DRE-9001-name-list.json", _plan(ops=[_op(name=["A"])]), "op 1: `name` must be text"),
    ("DRE-9001-value-dict.json", _plan(ops=[_op(value={"a": 1})]), "op 1: `value` must be text"),
    ("DRE-9001-draft-text.json", _plan(kind="bot-pr", ops=[
        {"op": "pr-open", "repo": BP, "branch": "agent/DRE-9001-x", "title": "t", "body": "b",
         "draft": "yes"}]), "op 1: `draft` must be true or false"),
    ("DRE-9001-number-text.json", _plan(kind="bot-pr", ops=[
        {"op": "pr-view", "repo": BP, "number": "7"}]), "op 1: `number` must be a whole number"),
    ("DRE-9001-status.json", _plan(kind="linear-admin", ops=[
        {"op": "project-status", "project": "P", "status": "Done"}]),
     "op 1: `status` must be one of Completed, Canceled"),
    ("DRE-9001-args.json", _plan(kind="script", ops=[
        {"op": "script", "repo": BP, "path": "x.py", "args": "a"}]),
     "op 1: `args` must be a list of text"),
    ("DRE-9001-unknown-field.json", _plan(ops=[{**_op(), "extra": "x"}]),
     "op 1: unknown field `extra`"),
    ("DRE-9001-missing-field.json", _plan(ops=[{"op": "variable-delete", "repo": BP}]),
     "op 1: missing field `name`"),
    # An op of another kind than the plan declares (`_op_refusals`' kind rule).
    ("DRE-9001-wrong-kind.json", _plan(kind="bot-pr", ops=[_op()]),
     "op 1: a variable op, and the plan's kind is bot-pr"),
    ("DRE-9001-not-an-object.json", _plan(ops=["variable-set"]), "op 1: not an object"),
])
def test_check_fails_a_bad_rows_file_naming_it_and_its_reason(tmp_path, capsys, name, plan, reason):
    _write(tmp_path, "DRE-9003-good.json", _plan(card="DRE-9003"))
    path = _write(tmp_path, name, plan)
    code, out = _check(tmp_path, capsys)
    assert code == 1
    lines = [line for line in out.splitlines() if path in line]
    assert lines, out
    assert any(reason in line for line in lines), out
    assert f"{DIR}/DRE-9003-good.json" not in out


def test_a_rows_file_naming_the_appliers_own_switch_runs_nothing(world, capsys):
    """Offline check, pending and apply all read the same refusal: the file
    that would delete the applier's switch never reaches a command."""
    root, board, shell, _console = world
    path = _write(root, "DRE-9001-off.json", _plan(ops=[_op(op="variable-delete", name=SWITCH)]))
    board.add(CARD, description=f"Delete `{SWITCH}` on {BP}.")
    code, data = _pending(root)
    assert code == 1 and data is None
    (root / "pending.json").write_text(json.dumps(
        {"files": [{"path": path, "card": CARD, "added_at": ADDED}], "closes": [],
         "repos": [BP], "repo_names": "bureau-pipeline"}), encoding="utf-8")
    assert _apply(root) == 1
    out = capsys.readouterr().out
    assert f"{path}: op 1: `{SWITCH}` is the rows applier's own switch" in out
    assert shell.ran == [] and board.posted == []


def test_check_refuses_a_file_whose_plan_repos_raises(tmp_path, capsys):
    path = _write(tmp_path, "DRE-9001-set-flag.json", _plan())
    with patch.object(machine_steps.operator_do_ops, "plan_repos",
                      side_effect=ValueError("the plan's repo 123 is not an owner/name")):
        code, out = _check(tmp_path, capsys)
    assert code == 1
    assert f"machine-step: check refused — {path}: the plan's repo 123 is not an owner/name" \
        in out.splitlines()


def test_check_fails_a_plan_past_max_ops_and_max_repos(tmp_path, capsys):
    many = [_op(name=f"FLAG_{n}") for n in range(21)]
    _write(tmp_path, "DRE-9001-many.json", _plan(ops=many))
    repos = [_op(repo=r) for r in (BP, DEMO, "dreadnought-foundry/agent-bureau",
                                   "dreadnought-foundry/portico")]
    _write(tmp_path, "DRE-9002-repos.json", _plan(card=SECOND, ops=repos))
    code, out = _check(tmp_path, capsys)
    assert code == 1
    assert "more than max_ops 20" in out
    assert "more than max_repos 3" in out


# --------------------------------------------------------------------------- #
# pending                                                                      #
# --------------------------------------------------------------------------- #


def test_pending_leaves_out_a_receipted_file_and_lists_the_union_of_repositories(world):
    root, board, shell, _console = world
    done = _write(root, "DRE-9001-a-done.json", _plan(ops=[_op(repo="dreadnought-foundry/portico")]))
    first = _write(root, "DRE-9001-b-first.json", _plan(ops=[_op(), _op(name="OTHER_FLAG")]))
    second = _write(root, "DRE-9002-c-second.json", _plan(card=SECOND, ops=[
        _op(name="THIRD_FLAG", repo=DEMO), _op(name="OTHER_FLAG")]))
    board.add(CARD)
    board.add(SECOND)
    board.say(CARD, f"🧾 machine-step: {done} @ {SHA}\nskipped — the card was Done before the rows "
                    "were committed; nothing ran")
    shell.added = {first: "2026-12-02T09:00:00-08:00", second: "2026-12-03T09:30:00Z"}

    code, data = _pending(root)
    assert code == 0
    assert data["files"] == [
        {"path": first, "card": CARD, "added_at": "2026-12-02T09:00:00-08:00"},
        {"path": second, "card": SECOND, "added_at": "2026-12-03T09:30:00Z"}]
    assert data["repos"] == [BP, DEMO]
    assert data["repo_names"] == "bureau-pipeline,agent-bureau-demo"
    assert data["closes"] == []
    assert ["log", "--diff-filter=A", "-1", "--format=%cI", "--", first] in shell.git_calls


def test_pending_counts_only_a_receipt_the_pipeline_wrote(world):
    root, board, _shell, _console = world
    path = _write(root, "DRE-9001-set-flag.json", _plan())
    board.add(CARD)
    board.say(CARD, f"🧾 machine-step: {path} @ {SHA}\nskipped — forged", user=PERSON)
    _code, data = _pending(root)
    assert [f["path"] for f in data["files"]] == [path]


def test_pending_and_apply_read_cards_only_through_the_door_and_lane_history(world):
    root, board, _shell, _console = world
    _write(root, "DRE-9001-set-flag.json", _plan())
    board.add(CARD, state="Done", history=[{"createdAt": _iso(_now()),
                                             "toState": {"name": "Done"}}])
    before = _now()
    assert _round(root) == 0
    assert board.door_calls, "no card was read through door_reads.cards"
    for call in board.door_calls:
        assert call["comments"] == "all"
        assert call["max_age"] == machine_steps.bureau_read.DISPATCH_CARDS_MAX_AGE
        assert isinstance(call["seen_after"], datetime)
        assert call["seen_after"] >= before - timedelta(seconds=1)
    assert board.history_calls == [CARD]


def test_pending_writes_nothing_and_exits_1_when_a_card_read_fails(world):
    root, board, _shell, _console = world
    _write(root, "DRE-9001-set-flag.json", _plan())
    board.add(CARD)
    board.unreadable.add(CARD)
    code, data = _pending(root)
    assert code == 1
    assert data is None


def test_pending_over_a_wrong_typed_op_refuses_by_its_documented_line(world, capsys):
    root, board, _shell, _console = world
    _write(root, "DRE-9001-bad-repo.json", _plan(ops=[_op(repo=123)]))
    _write(root, "DRE-9002-good.json", _plan(card=SECOND))
    board.add(CARD)
    board.add(SECOND)
    code, data = _pending(root)
    assert code == 1
    assert data is None
    out = capsys.readouterr().out
    assert "machine-step: pending unread — " in out
    assert "DRE-9001-bad-repo.json: op 1: `repo` must be text" in out


def test_pending_reads_a_plan_repos_refusal_as_unread_not_a_traceback(world, capsys):
    root, board, _shell, _console = world
    path = _write(root, "DRE-9001-set-flag.json", _plan())
    board.add(CARD)
    with patch.object(machine_steps.operator_do_ops, "plan_repos",
                      side_effect=ValueError("the plan's repo 123 is not an owner/name")):
        code, data = _pending(root)
    assert code == 1
    assert data is None
    (line,) = capsys.readouterr().out.splitlines()
    assert line.startswith("machine-step: pending unread — ")
    assert f"{path}: the plan's repo 123 is not an owner/name" in line
    assert line.endswith("; nothing written")


def test_no_function_in_machine_steps_calls_gql_itself():
    tree = ast.parse((ROOT / "scripts" / "machine_steps.py").read_text(encoding="utf-8"))
    called = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
            called.add(name)
    assert not called & {"gql", "gql_paged", "linear_cards", "linear_lane_history"}


# --------------------------------------------------------------------------- #
# apply — live                                                                 #
# --------------------------------------------------------------------------- #


def test_a_live_apply_runs_each_op_once_and_posts_one_receipt_quoting_each_command(world, capsys):
    root, board, shell, _console = world
    path = _write(root, "DRE-9001-set-flags.json", _plan(ops=[_op(), _op(name="OTHER_FLAG")]))
    board.add(CARD, description=TEXT)  # names no close
    assert _round(root) == 0
    out = capsys.readouterr().out
    lines = [f"gh variable set SOME_FLAG --body true -R {BP}",
             f"gh variable set OTHER_FLAG --body true -R {BP}"]
    assert shell.ran == [line.split(" ") for line in lines]
    for line in lines:
        assert f"machine-step: {CARD} ran: {line} — exit 0" in out.splitlines()
    assert not [line for line in out.splitlines() if line.startswith("operator-agent:")]
    assert "machine-step: grant dreadnought-foundry/bureau-pipeline — actions=read " \
           "actions_variables=write contents=write pull_requests=write" in out.splitlines()

    (receipt,) = _receipts(board, CARD)
    body = _body(receipt)
    assert body[0] == f"🧾 machine-step: {path} @ {SHA}"
    assert body[1] == "step: set the repository variable SOME_FLAG"
    for line in lines:
        at = body.index(f"command: `{line}`")
        assert body[at + 1] == "exit: 0"
    assert body[-1] == operator_decide.NONE_NAMED
    assert receipt.rstrip().splitlines()[-1].startswith(
        f"{pipeline_act.TRAILER_MARK} {pipeline_act.TRAILER_TAG}:")
    assert "machine-step" in receipt.splitlines()[-1]


def test_the_receipt_body_is_do_receipt_text_below_its_head(world):
    root, board, _shell, _console = world
    _write(root, "DRE-9001-set-flag.json", _plan())
    board.add(CARD)
    seen = []
    real = operator_decide.do_receipt_text

    def spy(decision, transcript, ending, now):
        seen.append(decision)
        return real(decision, transcript, ending, now)

    with patch.object(operator_decide, "do_receipt_text", side_effect=spy):
        assert _round(root) == 0
    (decision,) = seen
    assert decision.outcome == operator_decide.DO and decision.act == ""
    assert decision.step == "set the repository variable SOME_FLAG"
    assert decision.reason == "the card asks it after merge"
    assert decision.repo == "bureau-pipeline" and decision.lane == "In Progress"


def test_a_live_apply_closes_an_open_no_code_record_outcome_card_through_the_console(world, capsys):
    root, board, _shell, console = world
    _write(root, "DRE-9001-set-flag.json", _plan())
    board.add(CARD, description=f"{TEXT}\n\n{RECORD_OUTCOME}")
    assert _round(root) == 0
    out = capsys.readouterr().out
    (receipt,) = _receipts(board, CARD)
    assert _body(receipt)[-1] == "close: record-outcome"
    url = board.url_for(CARD, {"body": receipt})
    assert url
    assert console.calls == [(CARD, "record-outcome: set the repository variable SOME_FLAG", url)]
    assert f"machine-step: {CARD} closed — record-outcome · console" in out.splitlines()
    # The receipt's URL is read once, by the close, after the receipt landed.
    assert board.url_reads == [CARD]


def test_a_close_that_may_land_later_is_owed_again_by_pending(world, capsys):
    root, board, _shell, console = world
    path = _write(root, "DRE-9001-set-flag.json", _plan())
    board.add(CARD, description=f"{TEXT}\n\n{RECORD_OUTCOME}")
    console.status = 503
    assert _round(root) == 0
    assert f"machine-step: {CARD} close later — " in capsys.readouterr().out
    _code, data = _pending(root)
    assert data["files"] == []
    assert data["closes"] == [{"path": path, "card": CARD, "rule": "record-outcome",
                               "pull_request": None}]

    console.status = 200
    assert _apply(root) == 0
    assert f"machine-step: {CARD} closed — record-outcome · console" in capsys.readouterr().out
    assert len(console.calls) == 2


def test_a_close_that_never_can_posts_one_close_failed_comment(world, capsys):
    root, board, _shell, console = world
    path = _write(root, "DRE-9001-set-flag.json", _plan())
    board.add(CARD, description=f"{TEXT}\n\n{RECORD_OUTCOME}")
    console.status = 409
    assert _round(root) == 0
    out = capsys.readouterr().out
    failed = [b for c, b in board.posted if "— close failed" in b.splitlines()[0]]
    assert len(failed) == 1
    lines = _body(failed[0])
    assert lines[0] == f"🧾 machine-step: {path} @ {SHA} — close failed"
    assert lines[1].startswith("failed: the console refused the outcome (409")
    assert lines[1].endswith("— the card is left where it was")
    assert f"machine-step: {CARD} close failed — " in out
    _code, data = _pending(root)
    assert data["files"] == [] and data["closes"] == []
    assert _apply(root) == 0
    assert len([b for c, b in board.posted if "— close failed" in b]) == 1


def test_a_lane_guard_return_after_the_receipt_owes_no_close(world):
    root, board, _shell, console = world
    _write(root, "DRE-9001-set-flag.json", _plan())
    board.add(CARD, description=f"{TEXT}\n\n{RECORD_OUTCOME}")
    console.status = 503
    assert _round(root) == 0
    board.say(CARD, f"{operator_decide.GUARD_RETURN_TAG} — returned to Queued", user=PERSON)
    _code, data = _pending(root)
    assert data["closes"] == []


def test_a_file_whose_continues_is_set_ends_continues_and_makes_no_close(world):
    root, board, _shell, console = world
    _write(root, "DRE-9001-set-flag.json", _plan(
        continues={"after": "2026-12-09T17:00Z", "remains": "a person reads the dashboard"}))
    board.add(CARD, description=f"{TEXT}\n\n{RECORD_OUTCOME}")
    assert _round(root) == 0
    (receipt,) = _receipts(board, CARD)
    assert _body(receipt)[-1] == "continues: after 2026-12-09T17:00Z — a person reads the dashboard"
    assert console.calls == []
    _code, data = _pending(root)
    assert data["closes"] == [] and data["files"] == []


_NOW_STAMP = r"\d{4}-\d\d-\d\dT\d\d:\d\dZ"


def test_two_clean_files_close_the_card_from_the_last_one_only(world):
    root, board, _shell, console = world
    first = _write(root, "DRE-9001-a-first.json", _plan())
    second = _write(root, "DRE-9001-b-second.json", _plan(ops=[_op(name="OTHER_FLAG")]))
    board.add(CARD, description=f"{TEXT}\n\n{RECORD_OUTCOME}")
    assert _round(root) == 0
    one, two = _receipts(board, CARD)
    assert _body(one)[0].startswith(f"🧾 machine-step: {first} @")
    assert re.fullmatch(rf"continues: after {_NOW_STAMP} — still to run: {re.escape(second)}",
                        _body(one)[-1])
    assert _body(two)[0].startswith(f"🧾 machine-step: {second} @")
    assert _body(two)[-1] == "close: record-outcome"
    assert len(console.calls) == 1


def test_a_failed_first_file_leaves_the_second_not_done_and_no_close(world, capsys):
    root, board, shell, console = world
    first = _write(root, "DRE-9001-a-first.json", _plan())
    _write(root, "DRE-9001-b-second.json", _plan(ops=[_op(name="OTHER_FLAG")]))
    board.add(CARD, description=f"{TEXT}\n\n{RECORD_OUTCOME}")
    shell.fails = {"SOME_FLAG"}
    assert _round(root) == 0
    one, two = _receipts(board, CARD)
    assert _body(one)[-1].startswith("failed: `gh variable set SOME_FLAG")
    assert f"machine-step: {CARD} ran: gh variable set SOME_FLAG --body true -R {BP} — exit 1" \
        in capsys.readouterr().out
    assert re.fullmatch(rf"continues: after {_NOW_STAMP} — not done: {re.escape(first)} \(failed\)",
                        _body(two)[-1])
    assert console.calls == []


@pytest.mark.parametrize("which", ["first", "second"])
def test_one_of_two_files_with_continues_set_ends_the_last_continues_and_no_close(world, which):
    root, board, _shell, console = world
    later = {"after": "2026-12-09T17:00Z", "remains": "a person reads the dashboard"}
    _write(root, "DRE-9001-a-first.json", _plan(continues=later if which == "first" else None))
    _write(root, "DRE-9001-b-second.json", _plan(ops=[_op(name="OTHER_FLAG")],
                                                 continues=later if which == "second" else None))
    board.add(CARD, description=f"{TEXT}\n\n{RECORD_OUTCOME}")
    assert _round(root) == 0
    _one, two = _receipts(board, CARD)
    assert _body(two)[-1].startswith("continues: after ")
    assert console.calls == []
    _code, data = _pending(root)
    assert data["closes"] == []


def test_a_card_naming_no_close_ends_none_named_and_owes_no_close(world):
    root, board, _shell, console = world
    _write(root, "DRE-9001-set-flag.json", _plan())
    board.add(CARD, description=TEXT)
    assert _round(root) == 0
    (receipt,) = _receipts(board, CARD)
    assert _body(receipt)[-1].startswith("close: none named —")
    assert console.calls == [] and board.state_moves == []
    _code, data = _pending(root)
    assert data["closes"] == []


def test_a_card_that_is_not_no_code_closes_by_state(world, capsys):
    root, board, _shell, console = world
    _write(root, "DRE-9001-set-flag.json", _plan())
    board.add(CARD, description=f"{TEXT}\n\nThis card closes with `card-done`.",
              labels=("repo:bureau-pipeline",))
    assert _round(root) == 0
    assert board.state_moves == [(CARD, "Done", ("In Progress",))]
    assert console.calls == []
    assert f"machine-step: {CARD} closed — card-done · state" in capsys.readouterr().out
    assert board.url_reads == []


def test_a_card_that_gained_its_receipt_after_pending_runs_and_posts_nothing(world, capsys):
    root, board, shell, _console = world
    path = _write(root, "DRE-9001-set-flag.json", _plan())
    board.add(CARD)
    code, _data = _pending(root)
    assert code == 0
    board.say(CARD, f"🧾 machine-step: {path} @ {SHA}\nstep: x\nclose: none named")
    before = len(board.posted)
    assert _apply(root) == 0
    assert shell.ran == [] and len(board.posted) == before
    assert f"machine-step: {CARD} already applied — {path}" in capsys.readouterr().out


# --------------------------------------------------------------------------- #
# the claim — nothing runs twice (the critic's findings 2 and 3)               #
# --------------------------------------------------------------------------- #


CLAIM_LEFT = "ran, outcome unknown — left for the operator; nothing runs it again"


def _refuse_receipts(body):
    """Linear takes a claim and answers 500 to everything else."""
    return None if body.splitlines()[0].endswith(" — claimed") else "Linear answered 500"


def test_a_claim_stands_on_the_card_before_the_first_command_runs(world):
    root, board, shell, _console = world
    path = _write(root, "DRE-9001-set-flags.json", _plan(ops=[_op(), _op(name="OTHER_FLAG")]))
    board.add(CARD)
    claims_when_run = []
    real = shell.one

    def one(argv, env):
        claims_when_run.append(len(_claims(board, CARD)))
        return real(argv, env)

    with patch.object(operator_do, "_one", side_effect=one):
        assert _round(root) == 0
    assert claims_when_run == [1, 1]
    (claim,) = _claims(board, CARD)
    body = _body(claim)
    assert body[0] == f"🧾 machine-step: {path} @ {SHA} — claimed"
    assert body[1] == "step: set the repository variable SOME_FLAG"
    assert body[2].startswith("claimed: ")
    (receipt,) = _receipts(board, CARD)
    assert board.posted.index((CARD, claim)) < board.posted.index((CARD, receipt))
    assert "machine-step" in claim.rstrip().splitlines()[-1]


def test_a_receipt_linear_does_not_take_stops_the_run_and_the_next_runs_nothing(world, capsys):
    """The documented interruption: exit 1, the refusal line, the commands
    ran, no receipt — and, because the claim stands, the next run runs none
    of them again."""
    root, board, shell, _console = world
    path = _write(root, "DRE-9001-set-flags.json", _plan(ops=[_op(), _op(name="OTHER_FLAG")]))
    board.add(CARD)
    board.refuse_comment = _refuse_receipts
    assert _round(root) == 1
    out = capsys.readouterr().out
    assert (f"machine-step: run refused — the comment on {CARD} did not land "
            "(Linear answered 500)") in out.splitlines()
    assert len(shell.ran) == 2
    assert _receipts(board, CARD) == []
    assert len(_claims(board, CARD)) == 1

    board.refuse_comment = None
    code, data = _pending(root)
    assert code == 0
    assert data["files"] == []
    assert data["claimed"] == [{"path": path, "card": CARD}]
    assert f"machine-step: {CARD} claimed, no receipt — {path}: {CLAIM_LEFT}" \
        in capsys.readouterr().out.splitlines()
    # The stranded claim keeps the run red (vendor-boundaries Q5, DRE-9722).
    assert _apply(root) == 1
    assert len(shell.ran) == 2
    assert _receipts(board, CARD) == []


def test_a_claim_linear_does_not_take_runs_nothing_and_the_next_run_applies_the_file(world, capsys):
    root, board, shell, _console = world
    path = _write(root, "DRE-9001-set-flag.json", _plan())
    board.add(CARD)
    board.refuse_comment = lambda body: "Linear answered 500"
    assert _round(root) == 1
    assert shell.ran == [] and board.posted == []
    assert (f"machine-step: run refused — the comment on {CARD} did not land "
            "(Linear answered 500)") in capsys.readouterr().out.splitlines()

    board.refuse_comment = None
    code, data = _pending(root)
    assert code == 0 and [f["path"] for f in data["files"]] == [path]
    assert data["claimed"] == []
    assert _apply(root) == 0
    assert len(shell.ran) == 1 and len(_receipts(board, CARD)) == 1


def test_a_run_that_dies_between_two_commands_runs_neither_again(world):
    root, board, shell, _console = world
    path = _write(root, "DRE-9001-set-flags.json", _plan(ops=[_op(), _op(name="OTHER_FLAG")]))
    board.add(CARD)
    real = shell.one

    def dies_second(argv, env):
        if "OTHER_FLAG" in argv:
            raise KeyboardInterrupt  # the runner lost, mid-plan
        return real(argv, env)

    with patch.object(operator_do, "_one", side_effect=dies_second), \
            pytest.raises(KeyboardInterrupt):
        _round(root)
    assert len(shell.ran) == 1
    code, data = _pending(root)
    assert code == 0
    assert data["files"] == [] and data["claimed"] == [{"path": path, "card": CARD}]
    assert _apply(root) == 1
    assert len(shell.ran) == 1 and _receipts(board, CARD) == []


def test_a_claim_that_appeared_after_pending_runs_nothing(world, capsys):
    root, board, shell, _console = world
    path = _write(root, "DRE-9001-set-flag.json", _plan())
    board.add(CARD)
    code, _data = _pending(root)
    assert code == 0
    board.say(CARD, f"🧾 machine-step: {path} @ {SHA} — claimed\nstep: x")
    before = len(board.posted)
    assert _apply(root) == 1
    assert shell.ran == [] and len(board.posted) == before
    assert f"machine-step: {CARD} claimed, no receipt — {path}: {CLAIM_LEFT}" \
        in capsys.readouterr().out.splitlines()


def test_a_person_s_claim_shaped_comment_holds_nothing(world):
    root, board, _shell, _console = world
    path = _write(root, "DRE-9001-set-flag.json", _plan())
    board.add(CARD)
    board.say(CARD, f"🧾 machine-step: {path} @ {SHA} — claimed\nstep: x", user=PERSON)
    _code, data = _pending(root)
    assert [f["path"] for f in data["files"]] == [path] and data["claimed"] == []


def test_a_claimed_file_with_no_receipt_leaves_its_sibling_not_done_and_no_close(world):
    root, board, _shell, console = world
    first = _write(root, "DRE-9001-a-first.json", _plan())
    second = _write(root, "DRE-9001-b-second.json", _plan(ops=[_op(name="OTHER_FLAG")]))
    board.add(CARD, description=f"{TEXT}\n\n{RECORD_OUTCOME}")
    board.say(CARD, f"🧾 machine-step: {first} @ {SHA} — claimed\nstep: x")
    code, data = _pending(root)
    assert code == 0
    assert [f["path"] for f in data["files"]] == [second]
    assert _apply(root) == 1
    (receipt,) = _receipts(board, CARD)
    assert _body(receipt)[0].startswith(f"🧾 machine-step: {second} @")
    assert re.fullmatch(rf"continues: after {_NOW_STAMP} — not done: {re.escape(first)} "
                        r"\(claimed\)", _body(receipt)[-1])
    assert console.calls == []


# --------------------------------------------------------------------------- #
# skipped, refused, held                                                       #
# --------------------------------------------------------------------------- #


def _skips(root, board, shell, capsys, state):
    path = _write(root, "DRE-9001-set-flag.json", _plan())
    assert _round(root) == 0
    assert shell.ran == []
    (receipt,) = _receipts(board, CARD)
    body = _body(receipt)
    assert body[0] == f"🧾 machine-step: {path} @ {SHA}"
    assert body[1] == (f"skipped — the card was {state} before the rows were committed; "
                       "nothing ran")
    assert f"machine-step: {CARD} skipped — {path}: {state}" in capsys.readouterr().out
    _code, data = _pending(root)
    assert data["files"] == []
    assert board.url_reads == []


def test_a_canceled_card_is_skipped(world, capsys):
    root, board, shell, _console = world
    board.add(CARD, state="Canceled")
    _skips(root, board, shell, capsys, "Canceled")


def test_a_done_card_closed_before_its_rows_were_committed_is_skipped(world, capsys):
    root, board, shell, _console = world
    board.add(CARD, state="Done", history=[
        {"createdAt": "2026-11-30T12:00:00.000Z", "toState": {"name": "Done"}},
        {"createdAt": "2026-11-29T12:00:00.000Z", "toState": {"name": "In Review"}}])
    _skips(root, board, shell, capsys, "Done")


def test_a_done_card_its_own_merge_closed_runs_every_op_and_makes_no_close(world):
    root, board, shell, console = world
    _write(root, "DRE-9001-set-flags.json", _plan(ops=[_op(), _op(name="OTHER_FLAG")]))
    board.add(CARD, state="Done", description=f"{TEXT}\n\n{RECORD_OUTCOME}", history=[
        {"createdAt": "2026-12-01T18:05:00.000Z", "toState": {"name": "Done"}}])
    assert _round(root) == 0
    assert len(shell.ran) == 2
    (receipt,) = _receipts(board, CARD)
    assert _body(receipt)[-1] == "close: record-outcome"
    assert console.calls == [] and board.state_moves == []
    _code, data = _pending(root)
    assert data["files"] == [] and data["closes"] == []


def test_a_refused_file_runs_nothing_and_posts_the_refusal_receipt(world, capsys):
    root, board, shell, _console = world
    path = _write(root, "DRE-9001-set-flag.json", _plan(ops=[_op(name="UNQUOTED_FLAG")]))
    board.add(CARD)
    assert _round(root) == 0
    assert shell.ran == []
    (receipt,) = _receipts(board, CARD)
    body = _body(receipt)
    assert body[0] == f"🧾 machine-step: {path} @ {SHA}"
    assert any("`UNQUOTED_FLAG` is not quoted in the card's text" in line for line in body[1:])
    out = capsys.readouterr().out
    assert f"machine-step: {CARD} refused — {path}: " in out
    _code, data = _pending(root)
    assert data["files"] == []


def test_a_file_whose_grant_is_unmet_is_held(world, capsys):
    root, board, shell, _console = world
    path = _write(root, "DRE-9001-set-flag.json", _plan())
    board.add(CARD)
    shell.grants = {"actions_variables": "read"}
    assert _round(root) == 0
    assert shell.ran == [] and board.posted == []
    out = capsys.readouterr().out
    assert (f"machine-step: {CARD} held — {path}: actions_variables=read on {BP}, needs write"
            in out.splitlines())
    _code, data = _pending(root)
    assert [f["path"] for f in data["files"]] == [path]
    assert board.url_reads == []


def test_an_unmet_grant_hold_never_runs_out(world, capsys):
    """`HISTORY_WAIT` ends only the history hold: a file held on its grant a
    week after it was added is still held, and nothing is posted."""
    root, board, shell, _console = world
    path = _write(root, "DRE-9001-set-flag.json", _plan())
    board.add(CARD, state="Done", history=[
        {"createdAt": "2026-12-01T18:05:00.000Z", "toState": {"name": "Done"}}])
    shell.grants = {"actions_variables": "read"}
    with patch.object(machine_steps, "_now", return_value=ADDED_AT + timedelta(days=7)):
        assert _round(root) == 0
    assert shell.ran == [] and board.posted == []
    assert f"machine-step: {CARD} held — {path}: " in capsys.readouterr().out


# --------------------------------------------------------------------------- #
# a Done card whose lane history is behind the card read                       #
# --------------------------------------------------------------------------- #


ADDED_AT = datetime(2026, 12, 1, 18, 0, tzinfo=UTC)  # ADDED, in UTC
#: ADDED plus HISTORY_WAIT, as the held line writes it.
T = "2026-12-02T18:00Z"
BEFORE_T = datetime(2026, 12, 1, 20, 0, tzinfo=UTC)
AT_T = datetime(2026, 12, 2, 18, 0, tzinfo=UTC)
IN_REVIEW = {"createdAt": "2026-12-01T17:00:00.000Z", "toState": {"name": "In Review"}}
STILL_OWED = (f"skipped — the card is Done and its lane history showed no move into Done by {T}; "
              "nothing ran, and the step is still owed: a new rows file in a new pull request "
              "runs it")


def test_history_wait_is_24_hours():
    assert machine_steps.HISTORY_WAIT == timedelta(hours=24)


def test_a_done_card_whose_history_is_behind_is_held_then_runs_once_it_shows(world, capsys):
    root, board, shell, _console = world
    path = _write(root, "DRE-9001-set-flags.json", _plan(ops=[_op(), _op(name="OTHER_FLAG")]))
    board.add(CARD, state="Done", history=[IN_REVIEW])
    with patch.object(machine_steps, "_now", return_value=BEFORE_T):
        assert _round(root) == 0
        out = capsys.readouterr().out
        assert shell.ran == [] and board.posted == []
        assert (f"machine-step: {CARD} held — {path}: lane history behind the card, newest move "
                f"into In Review; waits until {T}") in out.splitlines()
        _code, data = _pending(root)
        assert [f["path"] for f in data["files"]] == [path]
        # The merge's move into Done shows on the next pass.
        board.cards[CARD]["history"].insert(
            0, {"createdAt": "2026-12-01T18:05:00.000Z", "toState": {"name": "Done"}})
        assert _apply(root) == 0
    assert len(shell.ran) == 2
    (receipt,) = _receipts(board, CARD)
    assert _body(receipt)[0] == f"🧾 machine-step: {path} @ {SHA}"
    assert board.url_reads == []


def test_a_done_card_with_an_empty_history_is_held_before_t(world, capsys):
    root, board, shell, _console = world
    path = _write(root, "DRE-9001-set-flag.json", _plan())
    board.add(CARD, state="Done", history=[])
    with patch.object(machine_steps, "_now", return_value=BEFORE_T):
        assert _round(root) == 0
        out = capsys.readouterr().out
        assert shell.ran == [] and board.posted == []
        assert (f"machine-step: {CARD} held — {path}: lane history behind the card, newest move "
                f"none; waits until {T}") in out.splitlines()
        assert not [b for _c, b in board.posted if "skipped" in b]
        assert _apply(root, dry_run=True) == 0
        assert _last(capsys.readouterr().out) == (
            "shadow-run: MACHINE_STEPS_LIVE clean would-write=0 refused=0 skipped=0 held=1")
    assert board.posted == [] and board.url_reads == []


@pytest.mark.parametrize("history", [[], [IN_REVIEW]], ids=["empty", "in-review"])
def test_a_done_card_whose_history_never_shows_the_move_is_skipped_at_t(world, capsys, history):
    root, board, shell, _console = world
    path = _write(root, "DRE-9001-set-flag.json", _plan())
    board.add(CARD, state="Done", history=history)
    with patch.object(machine_steps, "_now", return_value=AT_T):
        assert _round(root, dry_run=True) == 0
        out = capsys.readouterr().out
        assert board.posted == []
        assert f"machine-step: {CARD} would be skipped — {path}: Done, no move into Done by {T}" \
            in out.splitlines()
        assert _last(out) == (
            "shadow-run: MACHINE_STEPS_LIVE clean would-write=0 refused=0 skipped=1 held=0")
        assert _apply(root) == 0
    out = capsys.readouterr().out
    assert shell.ran == []
    (receipt,) = _receipts(board, CARD)
    assert _body(receipt) == [f"🧾 machine-step: {path} @ {SHA}", STILL_OWED]
    assert f"machine-step: {CARD} skipped — {path}: Done, no move into Done by {T}" \
        in out.splitlines()
    _code, data = _pending(root)
    assert data["files"] == []
    assert board.url_reads == []


# --------------------------------------------------------------------------- #
# dry run                                                                      #
# --------------------------------------------------------------------------- #


def _last(out: str) -> str:
    return out.strip().splitlines()[-1]


def test_a_dry_run_over_two_files_runs_and_posts_nothing_and_counts_the_writes(world, capsys):
    root, board, shell, console = world
    _write(root, "DRE-9001-a.json", _plan(ops=[_op(), _op(name="OTHER_FLAG")]))
    _write(root, "DRE-9002-b.json", _plan(card=SECOND, ops=[
        _op(name="THIRD_FLAG"), _op(op="variable-list")]))
    board.add(CARD, description=f"{TEXT}\n\n{RECORD_OUTCOME}")
    board.add(SECOND)
    assert _round(root, dry_run=True) == 0
    out = capsys.readouterr().out
    assert shell.ran == [] and board.posted == [] and console.calls == []
    assert board.url_reads == []
    assert f"machine-step: {CARD} would run: gh variable set SOME_FLAG --body true -R {BP}" in out
    assert _last(out) == "shadow-run: MACHINE_STEPS_LIVE clean would-write=3 refused=0 skipped=0 held=0"


def test_a_dry_run_over_no_files_ends_would_write_0(world, capsys):
    root, _board, _shell, _console = world
    assert _round(root, dry_run=True) == 0
    assert _last(capsys.readouterr().out) == (
        "shadow-run: MACHINE_STEPS_LIVE clean would-write=0 refused=0 skipped=0 held=0")


def test_a_dry_run_with_a_refused_file_beside_them_stays_clean(world, capsys):
    root, board, shell, _console = world
    _write(root, "DRE-9001-a.json", _plan(ops=[_op(), _op(name="OTHER_FLAG")]))
    _write(root, "DRE-9002-b.json", _plan(card=SECOND, ops=[_op(name="THIRD_FLAG")]))
    _write(root, "DRE-9003-c.json", _plan(card="DRE-9003", ops=[_op(name="UNQUOTED_FLAG")]))
    board.add(CARD)
    board.add(SECOND)
    board.add("DRE-9003")
    assert _round(root, dry_run=True) == 0
    assert board.posted == []
    assert _last(capsys.readouterr().out) == (
        "shadow-run: MACHINE_STEPS_LIVE clean would-write=3 refused=1 skipped=0 held=0")


def test_a_dry_run_with_an_unreadable_card_ends_refused(world, capsys):
    root, board, _shell, _console = world
    _write(root, "DRE-9001-a.json", _plan())
    board.add(CARD)
    code, _data = _pending(root)
    assert code == 0
    board.unreadable.add(CARD)
    assert _apply(root, dry_run=True) == 1
    last = _last(capsys.readouterr().out)
    assert last.startswith("shadow-run: MACHINE_STEPS_LIVE refused — ")
    assert CARD in last


def test_a_dry_run_over_a_rows_directory_that_fails_check_ends_refused(world, capsys):
    root, board, _shell, _console = world
    _write(root, "DRE-9001-a.json", _plan())
    board.add(CARD)
    code, _data = _pending(root)
    assert code == 0
    _write(root, "DRE-9001-b.json", _plan(card=SECOND))
    assert _apply(root, dry_run=True) == 1
    assert _last(capsys.readouterr().out).startswith("shadow-run: MACHINE_STEPS_LIVE refused — ")


# --------------------------------------------------------------------------- #
# credentials                                                                  #
# --------------------------------------------------------------------------- #


def test_no_credential_value_reaches_a_line_or_a_receipt(world, capsys, monkeypatch):
    root, board, shell, _console = world
    secrets = {"GH_TOKEN": "ghs_secretvalue111", "GH_DISPATCH_TOKEN": "ghs_dispatch222",
               "LINEAR_API_KEY": "lin_api_secret333", "GH_TOKEN_VARIABLE": "ghs_variable777",
               "GH_TOKEN_BOT_PR": "ghs_bot_pr888"}
    for name, value in secrets.items():
        monkeypatch.setenv(name, value)
    _write(root, "DRE-9001-a.json", _plan())
    _write(root, "DRE-9002-b.json", _plan(card=SECOND, ops=[_op(name="UNQUOTED_FLAG")]))
    board.add(CARD)
    board.add(SECOND)

    def leaky(argv, env):
        shell.ran.append(list(argv))
        return 0, "", f"the token was {env.get('GH_TOKEN')}"

    with patch.object(operator_do, "_one", side_effect=leaky):
        assert _round(root) == 0
    out = capsys.readouterr()
    text = out.out + out.err + "\n".join(b for _c, b in board.posted)
    assert board.posted
    for value in secrets.values():
        assert value not in text


# --------------------------------------------------------------------------- #
# each kind its own token (DRE-9722, the critic's finding 2)                   #
# --------------------------------------------------------------------------- #

BOT_PR_TEXT = f"{TEXT}\n\nView pull request 7 on dreadnought-foundry/bureau-pipeline."


def test_the_kind_tokens_are_secrets_the_scrubber_reads():
    for name in ("GH_TOKEN", "GH_TOKEN_VARIABLE", "GH_TOKEN_BOT_PR"):
        assert name in machine_steps.SECRETS
    assert machine_steps.KIND_TOKENS == {"variable": "GH_TOKEN_VARIABLE",
                                         "bot-pr": "GH_TOKEN_BOT_PR", "script": "GH_TOKEN"}


def test_pending_lists_each_kinds_repositories_by_name(world):
    root, board, _shell, _console = world
    _write(root, "DRE-9001-a-flags.json", _plan(ops=[_op(), _op(name="OTHER_FLAG", repo=DEMO)]))
    _write(root, "DRE-9002-b-view.json", _plan(card=SECOND, kind="bot-pr", ops=[
        {"op": "pr-view", "repo": DEMO, "number": 7}]))
    board.add(CARD)
    board.add(SECOND)
    code, data = _pending(root)
    assert code == 0
    assert data["kind_repo_names"] == {"variable": "bureau-pipeline,agent-bureau-demo",
                                       "bot-pr": "agent-bureau-demo"}
    assert data["repo_names"] == "bureau-pipeline,agent-bureau-demo"


def test_pending_over_nothing_lists_no_kind(world):
    root, _board, _shell, _console = world
    code, data = _pending(root)
    assert code == 0
    assert data["kind_repo_names"] == {}


def test_a_variable_command_holds_the_variable_token_and_never_the_read_one(world):
    root, board, shell, _console = world
    _write(root, "DRE-9001-set-flag.json", _plan())
    board.add(CARD)
    assert _round(root) == 0
    (env,) = shell.envs
    assert env["GH_TOKEN"] == TOKENS["GH_TOKEN_VARIABLE"]
    assert "GH_TOKEN_VARIABLE" not in env and "GH_TOKEN_BOT_PR" not in env
    # The read token is back in the process once the plan has run.
    assert os.environ["GH_TOKEN"] == TOKENS["GH_TOKEN"]


def test_a_bot_pr_command_holds_the_bot_pr_token(world):
    root, board, shell, _console = world
    _write(root, "DRE-9001-view.json", _plan(kind="bot-pr", step="view the pull request", ops=[
        {"op": "pr-view", "repo": BP, "number": 7}]))
    board.add(CARD, description=BOT_PR_TEXT)
    assert _round(root) == 0
    (env,) = shell.envs
    assert env["GH_TOKEN"] == TOKENS["GH_TOKEN_BOT_PR"]


@pytest.mark.parametrize("kind,ops,name", [
    ("variable", [_op()], "GH_TOKEN_VARIABLE"),
    ("bot-pr", [{"op": "pr-view", "repo": BP, "number": 7}], "GH_TOKEN_BOT_PR"),
])
def test_a_live_file_whose_kinds_token_is_not_in_reach_is_held_and_claims_nothing(
        world, capsys, monkeypatch, kind, ops, name):
    root, board, shell, _console = world
    monkeypatch.delenv(name)
    path = _write(root, "DRE-9001-step.json", _plan(kind=kind, ops=ops))
    board.add(CARD, description=BOT_PR_TEXT)
    assert _round(root) == 0
    assert shell.ran == [] and board.posted == []
    assert f"machine-step: {CARD} held — {path}: no {name} in reach" \
        in capsys.readouterr().out.splitlines()
    code, data = _pending(root)
    assert code == 0 and [f["path"] for f in data["files"]] == [path]


def test_a_dry_run_needs_no_kind_token(world, capsys, monkeypatch):
    root, board, _shell, _console = world
    for name in TOKENS:
        monkeypatch.delenv(name)
    _write(root, "DRE-9001-set-flag.json", _plan())
    board.add(CARD)
    assert _round(root, dry_run=True) == 0
    assert _last(capsys.readouterr().out) == (
        "shadow-run: MACHINE_STEPS_LIVE clean would-write=1 refused=0 skipped=0 held=0")


# --------------------------------------------------------------------------- #
# a stranded claim keeps the run red (DRE-9722, vendor-boundaries Q5)          #
# --------------------------------------------------------------------------- #


def test_a_stranded_claim_runs_the_other_files_then_fails_the_run_naming_it(world, capsys):
    root, board, shell, _console = world
    stranded = _write(root, "DRE-9001-a-first.json", _plan())
    other = _write(root, "DRE-9002-b-other.json", _plan(card=SECOND, ops=[_op(name="OTHER_FLAG")]))
    board.add(CARD)
    board.add(SECOND)
    board.say(CARD, f"🧾 machine-step: {stranded} @ {SHA} — claimed\nstep: x")
    code, data = _pending(root)
    assert code == 0 and data["claimed"] == [{"path": stranded, "card": CARD}]
    capsys.readouterr()
    assert _apply(root) == 1
    out = capsys.readouterr().out.splitlines()
    assert len(shell.ran) == 1 and len(_receipts(board, SECOND)) == 1
    assert f"machine-step: {CARD} claimed, no receipt — {stranded}: {CLAIM_LEFT}" in out
    assert out[-1] == (f"machine-step: run failed — 1 file(s) claimed with no receipt: "
                       f"{stranded}; {machine_steps.STRANDED}")
    assert other not in out[-1]


def test_a_dry_run_over_a_stranded_claim_ends_refused_and_is_never_counted_clean(world, capsys):
    root, board, _shell, _console = world
    stranded = _write(root, "DRE-9001-a-first.json", _plan())
    board.add(CARD)
    board.say(CARD, f"🧾 machine-step: {stranded} @ {SHA} — claimed\nstep: x")
    assert _round(root, dry_run=True) == 1
    assert board.posted == []
    last = _last(capsys.readouterr().out)
    assert last == (f"shadow-run: MACHINE_STEPS_LIVE refused — 1 file(s) claimed with no "
                    f"receipt: {stranded}; {machine_steps.STRANDED}")


def test_a_run_with_no_stranded_claim_exits_0(world):
    root, board, _shell, _console = world
    _write(root, "DRE-9001-set-flag.json", _plan())
    board.add(CARD)
    assert _round(root) == 0


# --------------------------------------------------------------------------- #
# the time budget (DRE-9722, the critic's finding 3b)                          #
# --------------------------------------------------------------------------- #


def _apply_budget(root: Path, minutes: int) -> int:
    return machine_steps.main(["apply", "--pending", str(root / "pending.json"),
                               "--root", str(root), "--budget-minutes", str(minutes)])


def test_a_file_whose_worst_case_fits_the_budget_runs(world):
    root, board, shell, _console = world
    _write(root, "DRE-9001-set-flags.json", _plan(ops=[_op(), _op(name="OTHER_FLAG")]))
    board.add(CARD)
    code, _data = _pending(root)
    assert code == 0
    worst = 2 * operator_do.COMMAND_SECONDS + machine_steps.POST_SECONDS
    # A minute's room for the time the test itself takes.
    assert _apply_budget(root, -(-worst // 60) + 1) == 0
    assert len(shell.ran) == 2


def test_a_file_whose_worst_case_would_pass_the_budget_is_held_and_claims_nothing(world, capsys):
    root, board, shell, _console = world
    path = _write(root, "DRE-9001-set-flags.json", _plan(ops=[_op(), _op(name="OTHER_FLAG")]))
    board.add(CARD)
    code, _data = _pending(root)
    assert code == 0
    worst = 2 * operator_do.COMMAND_SECONDS + machine_steps.POST_SECONDS
    assert _apply_budget(root, worst // 60 - 1) == 0
    assert shell.ran == [] and board.posted == []
    out = capsys.readouterr().out.splitlines()
    assert (f"machine-step: {CARD} held — {path}: its 2 command(s) could take "
            f"{-(-worst // 60)} minutes, past this run's budget; the next run applies it") in out
    code, data = _pending(root)
    assert [f["path"] for f in data["files"]] == [path]


def test_the_largest_plan_fits_a_budget_of_its_own_worst_case():
    """The workflow's budget is pinned against this in
    tests/test_machine_steps_workflow.py."""
    max_ops = operator_do_ops_load()["max_ops"]
    assert machine_steps.worst_seconds(max_ops) == \
        max_ops * operator_do.COMMAND_SECONDS + machine_steps.POST_SECONDS


def operator_do_ops_load() -> dict:
    return json.loads((ROOT / "config" / "operator-do.json").read_text(encoding="utf-8"))


# --------------------------------------------------------------------------- #
# operator_do.run's tag                                                        #
# --------------------------------------------------------------------------- #


def test_operator_do_run_keeps_its_own_tag_and_takes_the_machine_step_tag(capsys):
    plan = _plan()
    line = f"gh variable set SOME_FLAG --body true -R {BP}"
    with patch.object(operator_do, "_one", return_value=(0, "", "")):
        operator_do.run(CARD, plan)
        assert capsys.readouterr().out.splitlines() == [f"operator-agent: {CARD} ran: {line} — exit 0"]
        operator_do.run(CARD, plan, tag=machine_steps.TAG)
        assert capsys.readouterr().out.splitlines() == [f"machine-step: {CARD} ran: {line} — exit 0"]
        operator_do.run(CARD, plan, dry_run=True, tag=machine_steps.TAG)
        assert capsys.readouterr().out.splitlines() == [f"machine-step: {CARD} would run: {line}"]
        operator_do.run(CARD, {**plan, "card": SECOND}, tag=machine_steps.TAG)
        assert capsys.readouterr().out.startswith(f"machine-step: {CARD} do refused — run · ")
    assert machine_steps.TAG == "machine-step:"


# --------------------------------------------------------------------------- #
# close_by_rule                                                                #
# --------------------------------------------------------------------------- #


def _issue(lane="In Progress", labels=("no-code",)) -> dict:
    return {"state": {"name": lane}, "labels": {"nodes": [{"name": n} for n in labels]}}


@pytest.mark.parametrize("status, word", [(200, "closed"), (503, "later"), (409, "never")])
def test_close_by_rule_answers_the_console_close(status, word):
    console = Console(status)
    with console.patched():
        got, what = operator_agent_apply.close_by_rule(
            CARD, _issue(), "record-outcome", "the step", "https://linear.app/x#c", _now())
    assert got == word
    assert console.calls == [(CARD, "record-outcome: the step", "https://linear.app/x#c")]
    if word == "closed":
        assert what == "record-outcome · console"


def test_close_by_rule_waits_on_an_open_pull_request_and_never_on_none():
    url = "https://github.com/dreadnought-foundry/bureau-pipeline/pull/1"
    with patch.object(operator_agent_apply, "_pull_request", return_value={"state": "OPEN"}):
        assert operator_agent_apply.close_by_rule(
            CARD, _issue(), "own-pr-merge", "s", "u", _now(), url) == (
            "waits", f"pull request {url} is open")
    assert operator_agent_apply.close_by_rule(
        CARD, _issue(), "own-pr-merge", "s", "u", _now())[0] == "never"


def test_close_by_rule_moves_any_other_card_to_done():
    with patch.object(linear_ops, "cmd_state", return_value=True) as moved:
        assert operator_agent_apply.close_by_rule(
            CARD, _issue(labels=()), "card-done", "s", None, _now()) == (
            "closed", "card-done · state")
    moved.assert_called_once_with(CARD, "Done", expect=("In Progress",))
    with patch.object(linear_ops, "cmd_state", return_value=False):
        assert operator_agent_apply.close_by_rule(
            CARD, _issue(labels=()), "card-done", "s", None, _now())[0] == "later"


# --------------------------------------------------------------------------- #
# the config, the act and the brief                                            #
# --------------------------------------------------------------------------- #


def test_the_config_names_the_dir_the_switch_and_where_rows_are_applied():
    doc = json.loads((ROOT / "config" / "machine-steps.json").read_text(encoding="utf-8"))
    assert doc["dir"] == ".github/bureau/machine-steps/"
    assert doc["switch"] == "MACHINE_STEPS_LIVE"
    assert doc["applied_in"] == ["bureau-pipeline"]
    assert doc["_readme"].strip()
    assert machine_steps.load_config() == doc


def test_the_machine_step_act_is_declared_and_its_receipt_carries_it():
    row = pipeline_act.record("machine-step")
    assert row["tag"] == "machine-step"
    assert row["emits"]["file"] == "scripts/machine_steps.py"
    trailer = pipeline_act.read_trailer(pipeline_act.receipt("machine-step", "x"))
    assert trailer is not None


# --------------------------------------------------------------------------- #
# the root: the caller's full-history checkout                                 #
# --------------------------------------------------------------------------- #


def _git_in(cwd: Path, *args, when: str | None = None) -> str:
    env = dict(os.environ)
    if when:
        env.update(GIT_AUTHOR_DATE=when, GIT_COMMITTER_DATE=when)
    done = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com",
                           "-c", "commit.gpgsign=false", *args],
                          cwd=cwd, env=env, check=True, capture_output=True, text=True)
    return done.stdout.strip()


FIRST_AT = "2026-12-01T10:00:00-08:00"
SECOND_AT = "2026-12-01T10:01:00-08:00"


@pytest.fixture
def checkout(tmp_path, monkeypatch):
    for name, value in TOKENS.items():
        monkeypatch.setenv(name, value)
    """A repository of two commits a minute apart: the first adds a rows
    file, the second changes another file. Real `git`; Linear, the commands
    and the grants stubbed."""
    repo = tmp_path / "caller"
    repo.mkdir()
    _git_in(repo, "init", "-q", "-b", "main")
    path = _write(repo, "DRE-1-a.json", _plan(card="DRE-1"))
    _git_in(repo, "add", "-A")
    _git_in(repo, "commit", "-q", "-m", "rows", when=FIRST_AT)
    (repo / "README.md").write_text("later\n", encoding="utf-8")
    _git_in(repo, "add", "-A")
    _git_in(repo, "commit", "-q", "-m", "later", when=SECOND_AT)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    _git_in(elsewhere, "init", "-q", "-b", "main")
    (elsewhere / "x").write_text("x\n", encoding="utf-8")
    _git_in(elsewhere, "add", "-A")
    _git_in(elsewhere, "commit", "-q", "-m", "other")
    board, shell, console = Board(), Shell(), Console()
    board.add("DRE-1")
    with board.patched(), shell.patched(git=False), console.patched():
        yield repo, elsewhere, path, board, shell


def test_pending_and_apply_read_the_root_not_the_working_directory(checkout, monkeypatch):
    repo, elsewhere, path, board, shell = checkout
    monkeypatch.chdir(elsewhere)
    out = elsewhere / "pending.json"
    assert machine_steps.main(["pending", "--out", str(out), "--root", str(repo)]) == 0
    data = json.loads(out.read_text())
    assert data["files"] == [{"path": path, "card": "DRE-1", "added_at": FIRST_AT}]
    assert machine_steps.main(["apply", "--pending", str(out), "--root", str(repo)]) == 0
    head = _git_in(repo, "rev-parse", "HEAD")
    assert head != _git_in(elsewhere, "rev-parse", "HEAD")
    (receipt,) = _receipts(board, "DRE-1")
    assert _body(receipt)[0] == f"🧾 machine-step: {path} @ {head}"
    assert len(shell.ran) == 1


def test_pending_and_apply_default_the_root_to_the_working_directory(checkout, monkeypatch):
    repo, _elsewhere, path, board, shell = checkout
    monkeypatch.chdir(repo)
    out = repo.parent / "pending.json"
    assert machine_steps.main(["pending", "--out", str(out)]) == 0
    assert json.loads(out.read_text())["files"] == [
        {"path": path, "card": "DRE-1", "added_at": FIRST_AT}]
    assert machine_steps.main(["apply", "--pending", str(out)]) == 0
    (receipt,) = _receipts(board, "DRE-1")
    assert _body(receipt)[0] == f"🧾 machine-step: {path} @ {_git_in(repo, 'rev-parse', 'HEAD')}"


def test_a_shallow_root_is_a_failed_read(checkout, monkeypatch, capsys):
    repo, elsewhere, _path, board, shell = checkout
    clone = repo.parent / "clone"
    _git_in(repo.parent, "clone", "-q", "--depth", "1", f"file://{repo}", str(clone))
    monkeypatch.chdir(elsewhere)
    out = elsewhere / "pending.json"
    assert machine_steps.main(["pending", "--out", str(out), "--root", str(clone)]) == 1
    assert capsys.readouterr().out.splitlines() == [
        f"machine-step: pending unread — {clone}: not a full-history checkout; nothing written"]
    assert not out.exists()

    assert machine_steps.main(["pending", "--out", str(out), "--root", str(repo)]) == 0
    capsys.readouterr()
    reads = len(board.door_calls)
    assert machine_steps.main(["apply", "--pending", str(out), "--root", str(clone),
                               "--dry-run"]) == 1
    assert _last(capsys.readouterr().out) == (
        f"shadow-run: MACHINE_STEPS_LIVE refused — {clone}: not a full-history checkout")
    assert machine_steps.main(["apply", "--pending", str(out), "--root", str(clone)]) == 1
    assert shell.ran == [] and board.posted == [] and shell.grant_calls == []
    assert len(board.door_calls) == reads  # apply read no card over the shallow root


def test_a_root_that_is_not_a_git_checkout_is_a_failed_read(checkout, capsys):
    repo, _elsewhere, _path, _board, _shell = checkout
    bare = repo.parent / "not-git"
    (bare / DIR).mkdir(parents=True)
    out = repo.parent / "pending.json"
    assert machine_steps.main(["pending", "--out", str(out), "--root", str(bare)]) == 1
    assert capsys.readouterr().out.splitlines() == [
        f"machine-step: pending unread — {bare}: not a full-history checkout; nothing written"]
    assert not out.exists()


# --------------------------------------------------------------------------- #
# the module docstring and the briefs                                          #
# --------------------------------------------------------------------------- #


def test_the_docstring_names_dre_9728_as_applied_ins_consumer_and_not_dre_9722():
    doc = machine_steps.__doc__
    assert "`applied_in`'s one consumer outside this script is DRE-9728's plan check" in doc
    sentences = re.split(r"(?<=[.:])\s+", " ".join(doc.split()))
    for sentence in sentences:
        if "applied_in" in sentence:
            assert "DRE-9722" not in sentence, sentence
    assert "DRE-9722's workflow is its one consumer" not in " ".join(doc.split())


HEADING = "## A machine step after merge: the `machine-steps` block"


def _section(brief: str) -> str:
    text = (ROOT / "briefs" / brief).read_text(encoding="utf-8")
    assert text.count(HEADING) == 1, brief
    after = text[text.index(HEADING):]
    return after[:after.index("\n## ", len(HEADING))]


@pytest.mark.parametrize("brief", ["engineer.md", "devops.md"])
def test_each_brief_carries_the_machine_steps_section(brief):
    block = _section(brief)
    assert "```machine-steps" in block
    assert ".github/bureau/machine-steps/<CARD>-<slug>.json" in block
    assert "python3 .bureau-pipeline/scripts/machine_steps.py check --root ." in block
    assert "python3 scripts/machine_steps.py check" not in block
    assert "applied_in" in block
    assert "repo:bureau-pipeline" in block
    assert "DRE-9728" in block
    assert "DRE-9722" in block


def test_the_section_is_word_for_word_the_same_in_both_briefs():
    assert _section("engineer.md") == _section("devops.md")


def test_the_section_sits_where_each_brief_puts_it():
    engineer = (ROOT / "briefs" / "engineer.md").read_text(encoding="utf-8")
    assert engineer.index("## Reading another repository: `GH_READ_TOKEN`") \
        < engineer.index(HEADING)
    devops = (ROOT / "briefs" / "devops.md").read_text(encoding="utf-8")
    token = devops.index("## Reading another repository: `GH_READ_TOKEN` (DRE-8240)")
    lanes = devops.index("## The lanes you work in (DRE-2727)")
    assert token < devops.index(HEADING) < lanes
    for other in ("frontend.md", "database-architect.md"):
        assert HEADING not in (ROOT / "briefs" / other).read_text(encoding="utf-8")


@pytest.mark.parametrize("role", ["devops", "engineer"])
def test_the_assembled_context_carries_the_section(role):
    done = subprocess.run([sys.executable, str(ROOT / "scripts" / "assemble_context.py"),
                           "assemble", role, "--root", str(ROOT)], capture_output=True, text=True, timeout=120,
                          cwd=ROOT, check=False)
    assert done.returncode == 0, done.stderr
    assert HEADING in done.stdout
