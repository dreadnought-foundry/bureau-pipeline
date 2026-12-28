"""Every comment window `scripts/` sends to the door's `/cards` read is one the door serves (DRE-9704).

THE INCIDENT. The console's read door answers `/cards` for `comments` of 0 to
50, or `all` (agent-bureau `console/backend/pipeline_read.py`, `COMMENT_WINDOW
= 50`), and any other value with HTTP 400 — and one 400 closes the door for
the rest of the run. From 2026-12-02 the sweep's epic record sent `comments=250`
(`reconcile.EPIC_RECORD_COMMENTS`, the Linear copy's window), so every sweep
in the fleet lost the door early and read Linear for the rest of the run: the
open-alerts read, which has no Linear copy, read nothing, and alarms already
fixed stayed open. CI saw none of it — the epic-record stand-in had no door
side, and the shared fake door answered any window.

WHAT THIS READS. Every call in `scripts/` that sends a `comments` window to the
door's `/cards` read, resolved to the value it sends, and fails naming
`file:line` on any outside 0 to 50 or `all`, or any it cannot resolve:

* THE READS: `bureau_read.cards`, `door_reads.cards`, `linear_ops.card_via_door`
  (also `lops.card_via_door`, the bare name inside `linear_ops.py`, and a local
  bound once by `getattr(<module>, "card_via_door", …)`), and
  `linear_ops._cards_via_door`.
* PASS-THROUGH HELPERS, whose call is the site when they are handed one of
  those reads (or, for `_door_card`, always — its read is `bureau_read.cards`):
  `reconcile._door_asked`, `_intake_door_read`, `_epic_record_read`,
  `_door_card`, `proof_dispatch._door_asked`, and `proof_overdue`'s
  `self._asked`.
* RESOLVING `comments`: absent is the read's own default, read off its
  signature. A literal is itself. A module setting (`linear_ops.COMMENT_WINDOW`,
  `COMMENT_WINDOW`, `reconcile.EPIC_RECORD_*`) is read off the imported module.
  A local assigned once in the same function from one of those is that value.
  A conditional counts when both of its branches resolve.
* FORWARDERS hand their own caller's window on and are checked through their
  callers, never as sites — `FORWARDERS` below, each asserted still present.
* NOT THESE READS, by name — `NOT_THESE`: any other `cards(` call this cannot
  place fails, so a new reader is placed rather than missed.

Run: cd bureau-pipeline && python3 -m pytest tests/test_card_read_comment_windows.py -v
"""
from __future__ import annotations

import ast
import importlib
import inspect
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/agent-bureau")
os.environ.setdefault("REPO_SLUG", "agent-bureau")
os.environ.setdefault("GH_TOKEN", "x")

#: The widest count the door's `/cards` serves besides `all`. Spelled here,
#: the door's number, so this holds the scripts to the door and not to the
#: client's own copy of it.
DOOR_MAX = 50
ALL = "all"

#: The reads, as each is spelled at a call: `(receiver, name)`, the receiver
#: None for a bare name, which counts only in the file named beside it.
READS = {
    ("bureau_read", "cards"): "bureau_read.cards",
    ("door_reads", "cards"): "door_reads.cards",
    ("linear_ops", "card_via_door"): "linear_ops.card_via_door",
    ("lops", "card_via_door"): "linear_ops.card_via_door",
    ("linear_ops", "_cards_via_door"): "linear_ops._cards_via_door",
}
BARE_READS = {
    ("linear_ops.py", "card_via_door"): "linear_ops.card_via_door",
    ("linear_ops.py", "_cards_via_door"): "linear_ops._cards_via_door",
}

#: The pass-through helpers: `(file, how the call is spelled)`. Each takes
#: the read as an argument; `_door_card` always reads `bureau_read.cards`.
PASS_THROUGH = {
    ("reconcile.py", "_door_asked"): None,
    ("reconcile.py", "_intake_door_read"): None,
    ("reconcile.py", "_epic_record_read"): None,
    ("reconcile.py", "_door_card"): "bureau_read.cards",
    ("proof_dispatch.py", "_door_asked"): None,
    ("proof_overdue.py", "self._asked"): None,
}

#: Calls that hand their own caller's window on: `(file, function, read)`.
#: Each is checked through its callers, and each must still be found here —
#: a forwarder that stops existing is a line to take out, not a pass.
FORWARDERS = {
    ("door_reads.py", "_door_cards", "linear_ops._cards_via_door"),
    ("linear_ops.py", "card_via_door", "linear_ops._cards_via_door"),
    ("linear_ops.py", "_cards_via_door", "bureau_read.cards"),
    ("reconcile.py", "_door_card", "reconcile._door_asked"),
}

#: `cards(` calls that are not the door's read: `(file or None, spelling)`.
NOT_THESE = {
    (None, "groom_lookups.cards"),
    (None, "board.cards"),
    ("groomer.py", "cards"),
    ("unread_card_look.py", "cards"),  # the cards a pull request names
}

#: Module settings a window may name: `(receiver or None, name prefix)`.
SETTINGS = {
    ("linear_ops", "COMMENT_WINDOW"): "linear_ops",
    (None, "COMMENT_WINDOW"): None,  # the file's own module
    ("reconcile", "EPIC_RECORD_"): "reconcile",
    (None, "EPIC_RECORD_"): None,
}


class Unresolved(Exception):
    """A window this test cannot resolve to a value."""


@dataclass
class Site:
    path: str
    line: int
    read: str
    function: str
    values: list = field(default_factory=list)
    problem: str | None = None

    @property
    def where(self) -> str:
        return f"{self.path}:{self.line}"


def _spelled(node: ast.AST) -> str | None:
    """`a.b.c` for a dotted name, else None."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        inner = _spelled(node.value)
        return None if inner is None else f"{inner}.{node.attr}"
    return None


def _module(stem: str):
    return importlib.import_module(stem)


def _default(read: str):
    """The read's own default window, off its signature."""
    stem, name = read.split(".")
    return inspect.signature(getattr(_module(stem), name)).parameters["comments"].default


class _Function:
    """The single assignments in one function, for a local window."""

    def __init__(self, func: ast.AST):
        self.assigned: dict[str, list[ast.AST]] = {}
        for node in ast.walk(func):
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        self.assigned.setdefault(target.id, []).append(node.value)
            elif isinstance(node, (ast.AugAssign, ast.AnnAssign)):
                if isinstance(node.target, ast.Name):
                    self.assigned.setdefault(node.target.id, []).append(node.value)


class Scanner:
    def __init__(self, path: Path):
        self.path = path
        self.name = path.name
        self.tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        self.sites: list[Site] = []
        self.forwarded: set[tuple[str, str, str]] = set()
        self.excluded: list[str] = []
        self.unplaced: list[str] = []

    # ── resolving a window ──────────────────────────────────────────────
    def _setting(self, node: ast.AST):
        spelled = _spelled(node)
        if spelled is None:
            return None
        receiver, _, name = spelled.rpartition(".")
        for (want_receiver, prefix), stem in SETTINGS.items():
            if (receiver or None) != want_receiver:
                continue
            if name == prefix or (prefix.endswith("_") and name.startswith(prefix)):
                module = _module(stem or self.path.stem)
                if not hasattr(module, name):
                    raise Unresolved(f"{spelled} is not a setting of {module.__name__}")
                return [getattr(module, name)]
        return None

    def _resolve(self, node: ast.AST, scope: _Function, *, local: bool = True) -> list:
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, str)):
            return [node.value]
        if isinstance(node, ast.IfExp):
            return (self._resolve(node.body, scope, local=local)
                    + self._resolve(node.orelse, scope, local=local))
        setting = self._setting(node)
        if setting is not None:
            return setting
        if local and isinstance(node, ast.Name):
            values = scope.assigned.get(node.id) or []
            if len(values) == 1:
                return self._resolve(values[0], scope, local=False)
            raise Unresolved(f"local {node.id!r} is assigned {len(values)} times")
        raise Unresolved(f"cannot resolve {ast.unparse(node)!r}")

    # ── placing a call ──────────────────────────────────────────────────
    def _aliases(self, func: ast.AST) -> dict[str, str]:
        """Locals bound once by `getattr(<x>, "<read>", …)` in `func`."""
        out: dict[str, str] = {}
        for name, values in _Function(func).assigned.items():
            if len(values) != 1:
                continue
            value = values[0]
            if (isinstance(value, ast.Call) and _spelled(value.func) == "getattr"
                    and len(value.args) >= 2 and isinstance(value.args[1], ast.Constant)):
                attr = value.args[1].value
                for (_receiver, read_name), read in READS.items():
                    if attr == read_name and read_name != "cards":
                        out[name] = read
        return out

    def _read_of(self, node: ast.AST, aliases: dict[str, str]) -> str | None:
        spelled = _spelled(node)
        if spelled is None:
            return None
        if "." in spelled:
            receiver, _, name = spelled.rpartition(".")
            return READS.get((receiver, name))
        return BARE_READS.get((self.name, spelled)) or aliases.get(spelled)

    def _not_this_read(self, spelled: str | None) -> bool:
        return any(spelled == name and (where is None or where == self.name)
                   for where, name in NOT_THESE)

    def _site(self, call: ast.Call, read: str, function: str, scope: _Function,
              forwarded_as: str | None = None) -> None:
        if forwarded_as is not None and (self.name, function, forwarded_as) in FORWARDERS:
            self.forwarded.add((self.name, function, forwarded_as))
            return
        site = Site(self.name, call.lineno, read, function)
        window = [k for k in call.keywords if k.arg == "comments"]
        try:
            if any(k.arg is None for k in call.keywords) and not window:
                raise Unresolved("its window travels in **kwargs")
            site.values = (self._resolve(window[0].value, scope) if window
                           else [_default(read)])
        except Unresolved as e:
            site.problem = str(e)
        self.sites.append(site)

    def scan(self) -> "Scanner":
        self._scan_scope(self.tree, "<module>")
        self.sites.sort(key=lambda site: site.line)
        return self

    def _scan_scope(self, scope_node: ast.AST, label: str) -> None:
        """Every call in `scope_node` outside the functions it defines, each
        of which is a scope of its own, labeled by its outermost function —
        `_cards_via_door`'s `ask_door` is `_cards_via_door`'s call."""
        scope = _Function(scope_node)
        aliases = self._aliases(scope_node)
        stack = list(ast.iter_child_nodes(scope_node))
        while stack:
            node = stack.pop()
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self._scan_scope(node, node.name if label == "<module>" else label)
                continue
            if isinstance(node, ast.ClassDef):
                self._scan_scope(node, label)
                continue
            stack.extend(ast.iter_child_nodes(node))
            if isinstance(node, ast.Call):
                self._place(node, label, scope, aliases)

    def _place(self, call: ast.Call, function: str, scope: _Function,
               aliases: dict[str, str]) -> None:
        spelled = _spelled(call.func)
        read = self._read_of(call.func, aliases)
        if read is not None:
            self._site(call, read, function, scope, forwarded_as=read)
            return
        if spelled and (self.name, spelled) in PASS_THROUGH:
            helper = PASS_THROUGH[(self.name, spelled)]
            handed = [r for r in (self._read_of(arg, {}) for arg in call.args) if r]
            if helper is not None or handed:
                self._site(call, helper or handed[0], function, scope,
                           forwarded_as=f"{self.path.stem}.{spelled}")
            return
        if spelled and spelled.rsplit(".", 1)[-1] == "cards":
            if self._not_this_read(spelled):
                self.excluded.append(f"{self.name}:{call.lineno} {spelled}")
            else:
                self.unplaced.append(f"{self.name}:{call.lineno} {spelled}")


def _scan() -> list[Scanner]:
    return [Scanner(path).scan() for path in sorted(SCRIPTS.rglob("*.py"))]


@pytest.fixture(scope="module")
def scanned() -> list[Scanner]:
    return _scan()


def _sites(scanned) -> list[Site]:
    return [site for s in scanned for site in s.sites]


def _served(value) -> bool:
    if value == ALL:
        return True
    return isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= DOOR_MAX


def test_every_window_sent_to_the_doors_cards_read_is_one_it_serves(scanned):
    bad = []
    for site in _sites(scanned):
        if site.problem:
            bad.append(f"{site.where} ({site.read} in {site.function}): {site.problem}")
        for value in site.values:
            if not _served(value):
                bad.append(f"{site.where} ({site.read} in {site.function}): comments={value!r} "
                           f"is outside 0 to {DOOR_MAX} or 'all' — the door answers 400 and "
                           "is closed for the rest of the run")
    assert not bad, "\n".join(bad)


def test_it_finds_both_epic_record_reads_and_at_least_forty_sites(scanned):
    sites = _sites(scanned)
    epic = {(s.path, s.function) for s in sites if s.read == "door_reads.cards"}
    assert ("reconcile.py", "_read_epic_records") in epic
    assert ("reconcile.py", "_read_one_epic_record") in epic
    assert len(sites) >= 40, [s.where for s in sites]


def test_the_epic_record_asks_the_door_for_every_comment(scanned):
    """The two reads that sent 250 now send `all`; the copy keeps its 250."""
    sites = [s for s in _sites(scanned) if s.path == "reconcile.py"
             and s.function in ("_read_epic_records", "_read_one_epic_record")
             and s.read == "door_reads.cards"]
    assert [s.values for s in sites] == [[ALL], [ALL]], [(s.where, s.values) for s in sites]


def test_every_forwarder_is_still_found(scanned):
    found = set().union(*(s.forwarded for s in scanned))
    assert found == FORWARDERS


def test_every_other_cards_call_is_named_as_not_the_doors_read(scanned):
    unplaced = [u for s in scanned for u in s.unplaced]
    assert not unplaced, unplaced
    excluded = " ".join(e for s in scanned for e in s.excluded)
    for _where, name in NOT_THESE:
        assert name in excluded, f"{name} is excluded but never seen"


# ── the scanner itself, on code written for it ──────────────────────────────


def _scan_text(tmp_path, name: str, text: str) -> Scanner:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return Scanner(path).scan()


@pytest.mark.parametrize("text, values, problem", [
    ("def f():\n    door_reads.cards(['X'], max_age=1, comments=250)\n", [250], None),
    ("def f():\n    door_reads.cards(['X'], max_age=1)\n", [50], None),
    ("def f(n):\n    door_reads.cards(['X'], max_age=1, comments=n)\n", [], "local"),
    ("def f(a):\n    door_reads.cards(['X'], max_age=1, comments='all' if a else 60)\n",
     ["all", 60], None),
    ("def f():\n    w = linear_ops.COMMENT_WINDOW\n"
     "    bureau_read.cards(['X'], max_age=1, comments=w)\n", [50], None),
    ("def f(**kw):\n    bureau_read.cards(['X'], max_age=1, **kw)\n", [], "kwargs"),
    ("def f():\n    lops.card_via_door('X', comments=reconcile.EPIC_RECORD_COMMENTS)\n",
     [250], None),
    ("def f(lops):\n    via = getattr(lops, 'card_via_door', None)\n"
     "    via('X', comments=51)\n", [51], None),
], ids=["literal", "default", "parameter", "conditional", "local-setting", "kwargs",
        "epic-setting", "getattr-alias"])
def test_the_scanner_resolves_what_its_rules_say(tmp_path, text, values, problem):
    (site,) = _scan_text(tmp_path, "some_script.py", text).sites
    assert site.values == values
    assert (site.problem is None) == (problem is None), site.problem
    if problem:
        assert problem in site.problem


def test_a_pass_through_helper_handed_a_read_is_the_site(tmp_path):
    scanner = _scan_text(tmp_path, "reconcile.py", (
        "def f():\n"
        "    _door_asked('x', bureau_read.cards, ['X'], comments=250)\n"
        "    _door_asked('x', bureau_read.board, ['Queued'], comments=250)\n"
        "    _epic_record_read(door_reads.cards, ['X'], max_age=1)\n"
        "    _door_card('y', 'X', comments=7)\n"))
    assert [(s.line, s.read, s.values) for s in scanner.sites] == [
        (2, "bureau_read.cards", [250]), (4, "door_reads.cards", [50]),
        (5, "bureau_read.cards", [7])]


def test_an_unknown_cards_call_is_unplaced(tmp_path):
    scanner = _scan_text(tmp_path, "some_script.py",
                         "def f():\n    store.cards(['X'])\n    board.cards(1, 2)\n")
    assert scanner.unplaced == ["some_script.py:2 store.cards"]
    assert scanner.excluded == ["some_script.py:3 board.cards"]
