"""No reader reads Linear's copy on a door refusal without naming it (DRE-9823).

The door's client names every UNKNOWN it falls back on in one
`read-fallback:` line — every one but a skip, which reads nothing. A reader
with no phase to skip catches the skip, `ReadUnknown` with `skip` true (in
practice a `linear-hold`), and reads Linear's copy anyway: that read is
counted by the budget check only when the reader names it itself, through
`bureau_read.note_fallback`, before the copy is asked. Until DRE-9823 eleven
readers did not, so a zero in the fallback table could be a silence and not a
count (`scripts/bureau_read.py`'s module docstring names them).

This guard walks every `scripts/*.py` with `ast`. In every `except` handler
that catches `ReadUnknown` — by any name it is imported or referenced as —
and then reads the copy, a `note_fallback` call must come first in the
handler. A copy read is a call of a `door_reads.linear_*` function, of `gql`
or `gql_paged` (on `linear_ops` or any client standing in for it), or of a
function or method in the same module that makes one, followed as deep as it
goes. A handler that leaves on a skip first — `if held.skip: raise` (or
`return`) — reads the copy after it only on a refusal that is not a skip,
which the client has already named, so only the statements a skip runs are
read. A copy read outside such a handler — `linear_ops.children_of`'s
`fresh` branch, which reads the copy on purpose — is not the guard's.

Each of the eleven handlers is also copied, its `note_fallback` call taken
out, and the copy must fail the guard: the readers themselves are never
edited by a test.
"""
from __future__ import annotations

import ast
import copy
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"

#: The client's fallback line, by the one name every reader calls it.
NOTE = "note_fallback"
#: The Linear copy's raw reads, on whatever client a reader holds.
RAW_READS = frozenset({"gql", "gql_paged"})
#: Every `door_reads` copy opens with this.
COPY_PREFIX = "linear_"

#: The eleven readers DRE-9823 named: `(script, function, read)`. A function
#: in a class is `Class.method`.
READERS = [
    ("validate_card.py", "_fetch_card", "cards"),
    ("triage_repair.py", "_lineage", "cards"),
    ("review_rerun.py", "_cmd_dispatch", "cards"),
    ("repair_card.py", "_CloseOps.read_card", "cards"),
    ("proof_gap.py", "epic_of", "cards"),
    ("groomer.py", "_drafts_to_post", "cards"),
    ("linear_ops.py", "_redispatch_in_place", "cards"),
    ("agent_task_snapshot.py", "_workflow_states", "workflow-states"),
    ("operator_agent_apply.py", "_read_close", "cards"),
    ("proof_overdue.py", "DoorReads.proofs", "board"),
    ("linear_ops.py", "children_of", "children"),
]


def _pos(node: ast.AST) -> tuple[int, int]:
    return node.lineno, node.col_offset


def _callee(call: ast.Call) -> str | None:
    """The last name of what `call` calls: `f`, `x.f`, `super().f` → `f`."""
    func = call.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


class _Module:
    """What one script calls the pieces the guard reads, and its functions."""

    def __init__(self, tree: ast.Module):
        self.tree = tree
        #: Names bound to `ReadUnknown` itself (`from bureau_read import …`).
        self.unknown_names: set[str] = set()
        #: Names bound to the `door_reads` module.
        self.door_modules: set[str] = {"door_reads"}
        #: Names bound to a `door_reads.linear_*` copy itself.
        self.copy_names: set[str] = set()
        #: Every function and method defined in the module, by its own name.
        self.defs: dict[str, list[ast.AST]] = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module == "bureau_read":
                for alias in node.names:
                    if alias.name == "ReadUnknown":
                        self.unknown_names.add(alias.asname or alias.name)
            elif isinstance(node, ast.ImportFrom) and node.module == "door_reads":
                for alias in node.names:
                    if alias.name.startswith(COPY_PREFIX):
                        self.copy_names.add(alias.asname or alias.name)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "door_reads":
                        self.door_modules.add(alias.asname or alias.name)
            elif isinstance(node, ast.Assign) and isinstance(node.value, ast.Attribute) \
                    and node.value.attr == "ReadUnknown":
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        self.unknown_names.add(target.id)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.defs.setdefault(node.name, []).append(node)
        self._reads: dict[str, bool] = {}

    def catches_unknown(self, handler: ast.ExceptHandler) -> bool:
        kinds = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
        for kind in kinds:
            if isinstance(kind, ast.Attribute) and kind.attr == "ReadUnknown":
                return True
            if isinstance(kind, ast.Name) and kind.id in self.unknown_names:
                return True
        return False

    def _direct_copy(self, call: ast.Call) -> bool:
        func = call.func
        if isinstance(func, ast.Attribute):
            if func.attr in RAW_READS:
                return True
            return (func.attr.startswith(COPY_PREFIX) and isinstance(func.value, ast.Name)
                    and func.value.id in self.door_modules)
        if isinstance(func, ast.Name):
            return func.id in RAW_READS or func.id in self.copy_names
        return False

    def _local(self, call: ast.Call) -> str | None:
        """The name of the module's own function or method `call` calls:
        a bare name, or a method on `self`, `cls` or `super()`."""
        func = call.func
        if isinstance(func, ast.Name):
            return func.id if func.id in self.defs else None
        if isinstance(func, ast.Attribute) and func.attr in self.defs:
            base = func.value
            if isinstance(base, ast.Name) and base.id in ("self", "cls"):
                return func.attr
            if isinstance(base, ast.Call) and isinstance(base.func, ast.Name) \
                    and base.func.id == "super":
                return func.attr
        return None

    def _helper_reads(self, name: str) -> bool:
        """Does a function or method of this name make a copy read?"""
        if name not in self._reads:
            self._reads[name] = False  # a cycle reads nothing new
            self._reads[name] = any(
                self.reads_copy(node)
                for fn in self.defs.get(name, ())
                for node in ast.walk(fn) if isinstance(node, ast.Call))
        return self._reads[name]

    def reads_copy(self, call: ast.Call) -> bool:
        if self._direct_copy(call):
            return True
        local = self._local(call)
        return local is not None and self._helper_reads(local)


def _handlers(tree: ast.Module):
    """`(qualified function, handler)` for every `except` in `tree`."""
    found = []

    def visit(node: ast.AST, scope: list[str]) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                visit(child, scope + [child.name])
                continue
            if isinstance(child, ast.ExceptHandler):
                found.append((".".join(scope) or "<module>", child))
            visit(child, scope)

    visit(tree, [])
    return found


def _leaves_on_skip(stmt: ast.stmt) -> bool:
    """`if <caught>.skip: … raise` (or `return`), with no `else`: past it a
    handler runs only on a refusal that is not a skip, which the door's
    client has already named."""
    return (isinstance(stmt, ast.If) and not stmt.orelse
            and isinstance(stmt.test, ast.Attribute) and stmt.test.attr == "skip"
            and isinstance(stmt.body[-1], (ast.Raise, ast.Return)))


def _skip_path(handler: ast.ExceptHandler) -> list[ast.stmt]:
    """The handler's statements a skip runs: up to and including the first
    that leaves on a skip, or all of them."""
    for i, stmt in enumerate(handler.body):
        if _leaves_on_skip(stmt):
            return handler.body[:i + 1]
    return handler.body


def silent_handlers(tree: ast.Module, path: str) -> list[str]:
    """`path:function:line` for each handler that catches `ReadUnknown` and,
    on a skip, reads the copy with no `note_fallback` call before the read."""
    module = _Module(tree)
    out = []
    for function, handler in _handlers(tree):
        if handler.type is None or not module.catches_unknown(handler):
            continue
        calls = [n for stmt in _skip_path(handler) for n in ast.walk(stmt)
                 if isinstance(n, ast.Call)]
        copies = [c for c in calls if module.reads_copy(c)]
        if not copies:
            continue
        first = min(copies, key=_pos)
        if not any(_callee(c) == NOTE and _pos(c) < _pos(first) for c in calls):
            out.append(f"{path}:{function}:{handler.lineno}")
    return out


def _tree(script: str) -> ast.Module:
    return ast.parse((SCRIPTS / script).read_text(encoding="utf-8"), filename=script)


# ── the guard ───────────────────────────────────────────────────────────────


def test_no_script_reads_the_copy_silently_on_a_refusal():
    found = []
    for path in sorted(SCRIPTS.glob("*.py")):
        found += silent_handlers(_tree(path.name), f"scripts/{path.name}")
    assert found == [], (
        "an `except ReadUnknown` handler reads Linear's copy with no "
        "`bureau_read.note_fallback(<read>, <reason>)` before it — name the read "
        "(DRE-9823):\n  " + "\n  ".join(found))


# ── each of the eleven, copied and stripped, fails it ──────────────────────


class _StripNote(ast.NodeTransformer):
    """Every `note_fallback(...)` statement removed; a block it leaves empty
    holds `pass`, so the copy still parses as the handler it was."""

    def visit_Expr(self, node: ast.Expr):
        if isinstance(node.value, ast.Call) and _callee(node.value) == NOTE:
            return None
        return node

    def generic_visit(self, node: ast.AST):
        super().generic_visit(node)
        if getattr(node, "body", None) == []:
            node.body.append(ast.Pass())
        return node


def _function(tree: ast.Module, qualified: str) -> ast.AST:
    node: ast.AST = tree
    for part in qualified.split("."):
        node = next(child for child in ast.iter_child_nodes(node)
                    if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                    and child.name == part)
    return node


def _readers_tree(script: str, qualified: str, *, strip: bool) -> ast.Module:
    """The script's tree, with the reader's own function replaced by a copy —
    stripped of its `note_fallback` calls when `strip`."""
    tree = _tree(script)
    target = _function(tree, qualified)
    if strip:
        stripped = _StripNote().visit(copy.deepcopy(target))
        target.body[:] = stripped.body
    return tree


def _readers_findings(tree: ast.Module, script: str, qualified: str) -> list[str]:
    return [f for f in silent_handlers(tree, f"scripts/{script}")
            if f.split(":")[1] == qualified]


@pytest.mark.parametrize("script, function, read", READERS,
                         ids=[f"{s}:{f}" for s, f, _r in READERS])
def test_each_reader_names_its_copy_read(script, function, read):
    tree = _readers_tree(script, function, strip=False)
    target = _function(tree, function)
    module = _Module(tree)
    named = [h for _f, h in _handlers(target) if h.type is not None
             and module.catches_unknown(h)
             and any(module.reads_copy(c) for s in h.body for c in ast.walk(s)
                     if isinstance(c, ast.Call))]
    assert named, f"{script}:{function} has no handler the guard reads"
    assert _readers_findings(tree, script, function) == []


@pytest.mark.parametrize("script, function, read", READERS,
                         ids=[f"{s}:{f}" for s, f, _r in READERS])
def test_each_reader_fails_the_guard_without_its_note(script, function, read):
    tree = _readers_tree(script, function, strip=True)
    found = _readers_findings(tree, script, function)
    assert len(found) == 1, found
    assert found[0].startswith(f"scripts/{script}:{function}:")


# ── the rule itself, on fixtures ───────────────────────────────────────────


def _check(source: str) -> list[str]:
    return silent_handlers(ast.parse(source), "fixture.py")


def test_a_handler_under_any_name_for_read_unknown_is_read():
    source = """
from bureau_read import ReadUnknown as Held
import door_reads as dr

def read(x):
    try:
        return dr.cards([x], max_age=60)
    except Held:
        return dr.linear_cards([x])
"""
    assert _check(source) == ["fixture.py:read:8"]


def test_a_note_after_the_copy_does_not_count():
    source = """
import bureau_read, door_reads

def read(x):
    try:
        return door_reads.cards([x], max_age=60)
    except (ValueError, bureau_read.ReadUnknown) as held:
        found = door_reads.linear_cards([x])
        bureau_read.note_fallback("cards", held.reason)
        return found
"""
    assert _check(source) == ["fixture.py:read:7"]


def test_a_raw_read_through_a_local_helper_is_a_copy_read():
    source = """
import bureau_read, linear_ops

class Linear:
    def proofs(self):
        return linear_ops.gql_paged("q", {})

class Door(Linear):
    def proofs(self):
        try:
            return bureau_read.board(["Queued"], scope="repo", max_age=60)
        except bureau_read.ReadUnknown:
            return super().proofs()
"""
    assert _check(source) == ["fixture.py:Door.proofs:12"]


def test_a_copy_read_past_a_skip_that_leaves_is_the_clients_to_name():
    source = """
import bureau_read, linear_ops

def lane(x):
    try:
        return bureau_read.board([x], scope="repo", max_age=60)
    except bureau_read.ReadUnknown as e:
        if e.skip:
            raise
        return linear_ops.gql("q", {})

def kept(x):
    try:
        return bureau_read.board([x], scope="repo", max_age=60)
    except bureau_read.ReadUnknown as e:
        if e.skip:
            print("held")
        return linear_ops.gql("q", {})
"""
    assert _check(source) == ["fixture.py:kept:15"]


def test_a_named_read_and_a_handler_that_reads_nothing_pass():
    source = """
import bureau_read, door_reads

def named(x):
    try:
        return door_reads.cards([x], max_age=60)
    except bureau_read.ReadUnknown as held:
        if held.skip:
            bureau_read.note_fallback("cards", held.reason)
        return door_reads.linear_cards([x])

def skipped(x):
    try:
        return door_reads.cards([x], max_age=60)
    except bureau_read.ReadUnknown as held:
        bureau_read.note_skip("phase", held.reason)
        return None

def fresh(x):
    return door_reads.linear_children(x)

def other(x):
    try:
        return door_reads.cards([x], max_age=60)
    except ValueError:
        return door_reads.linear_cards([x])
"""
    assert _check(source) == []


# ── each of the eleven, driven: one line, before the copy is asked ─────────
#
# Mode `on`, the door refusing every read with `ReadUnknown("linear-hold")`
# (skip true), and a Linear copy that says each request on stderr as it is
# sent. The reader reads the copy, as it always has, and names that read in
# exactly one `read-fallback:` line, printed before the copy's first request.

import argparse  # noqa: E402
import os  # noqa: E402
import sys  # noqa: E402

sys.path.insert(0, str(SCRIPTS))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")
os.environ.setdefault("REPO_SLUG", "bureau-pipeline")

import agent_task_snapshot  # noqa: E402
import bureau_read  # noqa: E402
import door_reads  # noqa: E402
import groomer  # noqa: E402
import linear_ops  # noqa: E402
import operator_agent_apply  # noqa: E402
import proof_gap  # noqa: E402
import proof_overdue  # noqa: E402
import repair_card  # noqa: E402
import review_rerun  # noqa: E402
import triage_repair  # noqa: E402
import validate_card  # noqa: E402

#: What the fake Linear copy prints on stderr for every request it answers.
REQUEST = "fake-linear: request"
#: The fake copy's one parent, and the card every drive reads.
EPIC, CARD = "DRE-1", "DRE-2"
LANES = [{"id": "s-queued", "name": "Queued", "type": "unstarted"}]


def _node(identifier: str) -> dict:
    return {"id": f"id-{identifier}", "identifier": identifier, "title": "A card",
            "description": "", "createdAt": "2026-12-01T00:00:00Z",
            "state": {"id": "s-queued", "name": "Queued", "type": "unstarted"},
            "labels": {"nodes": [{"name": "repo:bureau-pipeline"}]},
            "parent": {"identifier": EPIC, "state": {"name": "In Progress"}},
            "children": {"nodes": []}, "comments": {"nodes": []}}


def _asked(answer):
    def copy_read(*_args, **_kwargs):
        print(REQUEST, file=sys.stderr, flush=True)
        return answer(*_args, **_kwargs)
    return copy_read


def _refused(*_args, **_kwargs):
    raise bureau_read.ReadUnknown(bureau_read.LINEAR_HOLD, "Linear is held")


class _Lops:
    """The client `groomer` is handed: its draft thread read, and nothing else."""

    @staticmethod
    def comment_records(_identifier):
        print(REQUEST, file=sys.stderr, flush=True)
        return []


def _fire(monkeypatch):
    fired = []
    monkeypatch.setattr(review_rerun.plan_run, "fire",
                        lambda card, *a, **k: (fired.append(card["identifier"]), (True, None))[1])
    return fired


@pytest.fixture
def world(monkeypatch):
    """The door refusing on a hold, and Linear's copy answering, in `mode`."""

    def at(mode: str) -> None:
        monkeypatch.setenv(bureau_read.MODE_ENV, mode)
        monkeypatch.setenv(linear_ops.CARD_MAX_AGE_ENV, "60")
        monkeypatch.delenv(linear_ops.CARD_SEEN_AFTER_ENV, raising=False)
        monkeypatch.delenv(bureau_read.LINES_FILE_ENV, raising=False)
        bureau_read.reset_for_tests()
        for read in ("cards", "board", "children", "workflow_states"):
            monkeypatch.setattr(bureau_read, read, _refused)
        monkeypatch.setattr(door_reads, "linear_cards",
                            _asked(lambda ids, **_k: [_node(i) for i in ids]))
        monkeypatch.setattr(door_reads, "linear_children",
                            _asked(lambda *_a, **_k: [_node("DRE-3")]))
        monkeypatch.setattr(door_reads, "linear_workflow_states", _asked(lambda **_k: LANES))
        monkeypatch.setattr(linear_ops, "gql", _asked(lambda *_a, **_k: {"issue": _node(CARD)}))
        monkeypatch.setattr(linear_ops, "gql_paged",
                            _asked(lambda *_a, **_k: [{"identifier": "DRE-5"}]))
        monkeypatch.setattr(linear_ops, "comment_records", _asked(lambda *_a, **_k: []))
        monkeypatch.setattr(linear_ops, "_dispatch_repo", lambda card: "bureau-pipeline")
        _fire(monkeypatch)

    yield at
    bureau_read.reset_for_tests()


def _proposal() -> dict:
    return {"batch": {"cards": [{"identifier": CARD}]},
            "outcomes": {"dead": [], groomer.REWRITE: [
                {"identifier": CARD, "draft": "A better body.", "body_digest": "0" * 12}]}}


#: `(reader, read, drive, check)`: each of the eleven, driven to the copy, and
#: what it returns read back, so the drive is known to have read the copy.
DRIVES = [
    ("validate_card._fetch_card", "cards",
     lambda: validate_card._fetch_card(linear_ops, CARD),
     lambda got: got["title"] == "A card"),
    ("triage_repair._lineage", "cards",
     lambda: triage_repair._lineage(CARD),
     lambda got: got["parent"] == EPIC),
    ("review_rerun._cmd_dispatch", "cards",
     lambda: review_rerun._cmd_dispatch(argparse.Namespace(
         epic=CARD, repo="dreadnought-foundry/bureau-pipeline", reason="a test",
         trigger_state=None, route="activate")),
     lambda got: got == 0),
    ("repair_card.read_card", "cards",
     lambda: repair_card._CloseOps().read_card(CARD),
     lambda got: got["state"] == "Queued"),
    ("proof_gap.epic_of", "cards",
     lambda: proof_gap.epic_of(CARD),
     lambda got: got == EPIC),
    ("groomer._drafts_to_post", "cards",
     lambda: groomer._drafts_to_post(_Lops(), _proposal()),
     lambda got: [row["identifier"] for row in got] == [CARD]),
    ("linear_ops._redispatch_in_place", "cards",
     lambda: linear_ops._redispatch_in_place(CARD),
     lambda got: got is True),
    ("agent_task_snapshot._workflow_states", "workflow-states",
     lambda: agent_task_snapshot._workflow_states(),
     lambda got: got == LANES),
    ("operator_agent_apply._read_close", "cards",
     lambda: operator_agent_apply._read_close(CARD),
     lambda got: got[0]["identifier"] == CARD and got[1] == []),
    ("proof_overdue.DoorReads.proofs", "board",
     lambda: proof_overdue.DoorReads().proofs("bureau-pipeline"),
     lambda got: got == ["DRE-5"]),
    ("linear_ops.children_of", "children",
     lambda: linear_ops.children_of(EPIC),
     lambda got: [c["identifier"] for c in got] == ["DRE-3"]),
]
DRIVE_IDS = [d[0] for d in DRIVES]


def _fallbacks(err: str) -> list[str]:
    return [ln for ln in err.splitlines() if ln.startswith(bureau_read.FALLBACK_TAG)]


@pytest.mark.parametrize("reader, read, drive, check", DRIVES, ids=DRIVE_IDS)
def test_a_hold_names_the_copy_read_once_before_it(world, capsys, reader, read, drive, check):
    world("on")
    assert check(drive())
    err = capsys.readouterr().err
    lines = _fallbacks(err)
    assert len(lines) == 1, (reader, lines)
    assert lines[0].startswith(f'{bureau_read.FALLBACK_TAG} reader="'), lines[0]
    assert lines[0].endswith(f" read={read} reason={bureau_read.LINEAR_HOLD}"), lines[0]
    assert REQUEST in err, "the copy was read"
    assert err.index(lines[0]) < err.index(REQUEST), "named before the copy was asked"
    assert bureau_read.fallbacks()[0][1:] == (read, bureau_read.LINEAR_HOLD)


@pytest.mark.parametrize("mode", ["off", "shadow"])
@pytest.mark.parametrize("reader, read, drive, check", DRIVES, ids=DRIVE_IDS)
def test_off_the_door_the_same_drive_names_nothing(world, capsys, mode, reader, read, drive,
                                                   check):
    world(mode)
    assert check(drive())
    err = capsys.readouterr().err
    assert REQUEST in err
    assert _fallbacks(err) == []


def test_a_fresh_children_read_is_no_fallback(world, capsys):
    world("on")
    got = linear_ops.children_of(EPIC, fresh=True)
    assert [c["identifier"] for c in got] == ["DRE-3"]
    err = capsys.readouterr().err
    assert REQUEST in err
    assert _fallbacks(err) == []
