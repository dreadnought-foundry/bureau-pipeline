"""RED-first tests: a rows file in a pull request, applied after merge (DRE-9721, epic DRE-9716).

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
import re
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
        self.posted.append((ident, body))
        self.say(ident, body)
        return None

    def cmd_state(self, ident, lane, expect=None, **kw):
        self.state_moves.append((ident, lane, expect))
        self.cards[ident]["state"] = lane
        return True

    def receipt_url(self, card, receipt):
        self.url_reads.append(card)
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
        self.git_calls: list = []
        self.grants = grants
        self.grant_calls: list = []

    def git(self, root, args):
        self.git_calls.append(list(args))
        if list(args) == ["rev-parse", "HEAD"]:
            return SHA
        if args[:4] == ["log", "--diff-filter=A", "-1", "--format=%cI"]:
            return self.added.get(args[-1], ADDED)
        raise AssertionError(f"an unexpected git call: {args}")

    def one(self, argv, env):
        self.ran.append(list(argv))
        code = 1 if any(word in self.fails for word in argv) else 0
        return code, "", f"ran {argv[2] if len(argv) > 2 else argv}"

    def read_grants(self, repos):
        self.grant_calls.append(list(repos))
        if self.grants is not None:
            return {repo: self.grants for repo in repos}
        return {repo: {"actions": "read", "actions_variables": "write",
                       "contents": "write", "pull_requests": "write"} for repo in repos}

    @contextlib.contextmanager
    def patched(self):
        with patch.object(machine_steps, "_git", side_effect=self.git), \
                patch.object(operator_do, "_one", side_effect=self.one), \
                patch.object(operator_do, "grants", side_effect=self.read_grants):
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


@pytest.fixture
def world(tmp_path):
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
    return [b for c, b in board.posted if c == card and b.startswith("🧾 machine-step:")]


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


def test_check_passes_an_absent_directory(tmp_path, capsys):
    code, out = _check(tmp_path, capsys)
    assert code == 0, out


@pytest.mark.parametrize("name, plan, reason", [
    ("DRE-9001-wrong-card.json", _plan(card=SECOND), "is DRE-9002's, and the file name is DRE-9001's"),
    ("DRE-9001-unknown-op.json", _plan(ops=[{"op": "secret-set", "repo": BP, "name": "X"}]),
     "op 1: 'secret-set' is not an op in config/operator-do.json"),
    ("DRE-9001-switch.json", _plan(ops=[_op(name="OPERATOR_AGENT_DO_LIVE")]),
     "op 1: `OPERATOR_AGENT_DO_LIVE` is the agent's own switch"),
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
    _write(root, "DRE-9001-set-flag.json", _plan())
    board.add(CARD)
    with patch.object(machine_steps.operator_do_ops, "plan_repos",
                      side_effect=ValueError("the plan's repo 123 is not an owner/name")):
        code, data = _pending(root)
    assert code == 1
    assert data is None
    out = capsys.readouterr().out
    assert "machine-step: pending unread — " in out
    assert "the plan's repo 123 is not an owner/name" in out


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
    url = board.receipt_url(CARD, {"body": receipt})
    assert console.calls == [(CARD, "record-outcome: set the repository variable SOME_FLAG", url)]
    assert f"machine-step: {CARD} closed — record-outcome · console" in out.splitlines()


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


def test_a_done_card_whose_history_holds_no_move_into_done_is_skipped(world, capsys):
    root, board, shell, _console = world
    board.add(CARD, state="Done", history=[
        {"createdAt": "2026-12-02T12:00:00.000Z", "toState": {"name": "In Review"}}])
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
               "LINEAR_API_KEY": "lin_api_secret333"}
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


def test_the_engineer_brief_names_the_machine_steps_block_and_its_path():
    brief = (ROOT / "briefs" / "engineer.md").read_text(encoding="utf-8")
    assert "```machine-steps" in brief
    assert ".github/bureau/machine-steps/<CARD>-<slug>.json" in brief


def test_the_engineer_brief_checks_the_product_repo_through_the_pipeline_checkout():
    """The brief is generic across repos: the script is the pipeline
    checkout's, and `--root .` points it at the repo the agent is in rather
    than the checkout's own empty directory."""
    brief = (ROOT / "briefs" / "engineer.md").read_text(encoding="utf-8")
    block = brief.split("## A machine step after merge", 1)[1].split("\n## ", 1)[0]
    assert "python3 .bureau-pipeline/scripts/machine_steps.py check --root ." in block
    assert "python3 scripts/machine_steps.py" not in block
    # Only a repo:bureau-pipeline card's rows are applied, and not before
    # DRE-9722's workflow; a product repo's step rides on such a card.
    assert "repo:bureau-pipeline" in block
    assert "DRE-9722" in block
    assert "DRE-9728" in block
