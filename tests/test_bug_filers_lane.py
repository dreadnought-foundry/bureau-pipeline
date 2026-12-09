"""RED-first: every bug the pipeline files that waits for work is filed into
Intake, the groomer's lane (DRE-9970).

The groomer reads Intake alone (`groomer.read_population`), so a Bug card
filed anywhere else skips it: a P3 filed into Planning is classified a
one-off, reaches Queued and is promoted by itself, which the bug-level epic
rules out. In Intake its confirmed level routes it — P0 to P2 by the sweep's
fast path to Planning, P3 to P5 into the groomer's batch.

This test reads the code, not a list: every module under `scripts/` is
parsed, every card create in it is found (`create_card`, `cmd_oneoff`,
`cmd_create`, `cmd_subissue`, `_create_card`, whatever the receiver), and the
labels it files with are resolved to the strings they hold — through module
constants, another module's constants, and the label helpers a module
defines. A create whose labels hold `Bug` must name its lane, and that lane
must be `Intake`. The one exception is `repair_card.open_card`, the red-main
repair card: its own repair run is already building the fix, so it is created
in `In Progress`. None of those label lists may hold a `bug-level:` label —
only the triage pass sets a level (`bug_level.set_level`).

Run: cd bureau-pipeline && python3 -m pytest tests/test_bug_filers_lane.py -v
"""
from __future__ import annotations

import ast
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"

BUG = "Bug"
WAITING_LANE = "Intake"
#: `(module, enclosing function)` → the lane it files a Bug card into instead.
EXCEPTIONS = {("repair_card", "open_card"): "In Progress"}
CREATES = {"create_card", "cmd_oneoff", "cmd_create", "cmd_subissue",
           "_create_card"}
#: The creates whose labels ride in their flags rather than a `labels=`.
FLAG_CREATES = {"cmd_oneoff", "cmd_create", "cmd_subissue"}
SEQUENCE_BUILTINS = {"list", "tuple", "set", "sorted", "frozenset"}


@lru_cache(maxsize=None)
def _module(name: str):
    path = SCRIPTS / f"{name}.py"
    if not path.is_file():
        return None
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    consts, funcs = {}, {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 \
                and isinstance(node.targets[0], ast.Name):
            consts[node.targets[0].id] = node.value
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) \
                and node.value is not None:
            consts[node.target.id] = node.value
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            funcs.setdefault(node.name, node)
    return tree, consts, funcs


def _strings(node, module: str, seen=None) -> set[str]:
    """Every string `node` can hold, read statically. Unknown reads as none."""
    seen = set() if seen is None else seen
    if node is None:
        return set()
    key = (module, id(node))
    if key in seen:
        return set()
    seen = seen | {key}
    _, consts, funcs = _module(module)
    if isinstance(node, ast.Constant):
        return {node.value} if isinstance(node.value, str) else set()
    if isinstance(node, ast.JoinedStr):
        # `f"repo:{CARD_REPO}"` reads whole when its name is a constant, and
        # as its constant parts (`repo:`) when it is not.
        parts = []
        for v in node.values:
            if isinstance(v, ast.Constant):
                parts.append(str(v.value))
            elif isinstance(v, ast.FormattedValue):
                inner = _strings(v.value, module, seen)
                parts.append(next(iter(inner)) if len(inner) == 1 else "")
        return {"".join(parts)}
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return set().union(*(_strings(e, module, seen) for e in node.elts))
    if isinstance(node, ast.Dict):
        return set().union(*(_strings(v, module, seen) for v in node.values))
    if isinstance(node, ast.Starred):
        return _strings(node.value, module, seen)
    if isinstance(node, ast.BinOp):
        return _strings(node.left, module, seen) | _strings(node.right, module,
                                                            seen)
    if isinstance(node, ast.Subscript):
        return _strings(node.value, module, seen)
    if isinstance(node, ast.Name):
        return _strings(consts.get(node.id), module, seen)
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) \
            and _module(node.value.id) is not None:
        other = node.value.id
        return _strings(_module(other)[1].get(node.attr), other, seen)
    if isinstance(node, ast.Call):
        func = node.func
        if isinstance(func, ast.Name) and func.id in SEQUENCE_BUILTINS:
            return set().union(*(_strings(a, module, seen) for a in node.args))
        target, where = None, module
        if isinstance(func, ast.Name):
            target = funcs.get(func.id)
        elif isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) \
                and _module(func.value.id) is not None:
            where = func.value.id
            target = _module(where)[2].get(func.attr)
        if target is not None:
            return set().union(*(_strings(r.value, where, seen)
                                 for r in ast.walk(target)
                                 if isinstance(r, ast.Return)))
    return set()


def _lane(call: ast.Call, module: str):
    """The lane a create names, as a string — None when it names none, and
    `<unread>` when it names one this read cannot resolve."""
    for kw in call.keywords:
        if kw.arg == "lane":
            found = _strings(kw.value, module)
            return next(iter(found)) if len(found) == 1 else "<unread>"
    return None


def _labels(call: ast.Call, name: str, module: str) -> set[str]:
    if name in FLAG_CREATES:
        parts = list(call.args) + [kw.value for kw in call.keywords]
        return set().union(*(_strings(p, module) for p in parts))
    for kw in call.keywords:
        if kw.arg == "labels":
            return _strings(kw.value, module)
    return set()


def _callee(call: ast.Call) -> str | None:
    if isinstance(call.func, ast.Name):
        return call.func.id
    if isinstance(call.func, ast.Attribute):
        return call.func.attr
    return None


@lru_cache(maxsize=1)
def bug_creates() -> tuple:
    """`(module, function, lane, labels)` for every create in `scripts/` whose
    labels hold `Bug`."""
    found = []
    for path in sorted(SCRIPTS.glob("*.py")):
        module = path.stem
        tree, _, _ = _module(module)

        def visit(node, function):
            for child in ast.iter_child_nodes(node):
                inner = function
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    inner = child.name
                if isinstance(child, ast.Call):
                    name = _callee(child)
                    if name in CREATES:
                        labels = _labels(child, name, module)
                        if BUG in labels:
                            found.append((module, function, _lane(child, module),
                                          tuple(sorted(labels))))
                visit(child, inner)

        visit(tree, "<module>")
    return tuple(found)


def test_the_read_finds_the_pipelines_bug_filers():
    sites = {(m, f) for m, f, _, _ in bug_creates()}
    # The three filing sites the card names — a read that found none of
    # them would pass the lane test below by finding nothing.
    assert ("mirror_check", "file_card") in sites, sites
    assert ("repair_card", "open_card") in sites, sites
    assert ("repair_card", "_flaky_fix") in sites, sites


def test_every_bug_that_waits_for_work_is_filed_into_intake():
    wrong = [(m, f, lane) for m, f, lane, _ in bug_creates()
             if lane != EXCEPTIONS.get((m, f), WAITING_LANE)]
    assert wrong == [], (
        "a Bug card filed outside Intake skips the groomer — name "
        f"lane={WAITING_LANE!r} on the create: {wrong}")


def test_the_red_main_repair_card_stays_in_progress():
    lanes = {(m, f): lane for m, f, lane, _ in bug_creates()}
    assert lanes[("repair_card", "open_card")] == "In Progress"


def test_no_filer_sets_a_bug_level_label():
    levelled = [(m, f, [lab for lab in labels
                        if lab.lower().startswith("bug-level:")])
                for m, f, _, labels in bug_creates()
                if any(lab.lower().startswith("bug-level:") for lab in labels)]
    assert levelled == []


def test_the_read_resolves_a_module_constant_and_a_label_helper():
    # Non-vacuity for the resolver itself: mirror_check's labels live in a
    # module constant behind a helper, repair_card's in a helper building a
    # list around another module's constant.
    labels = {(m, f): set(lab) for m, f, _, lab in bug_creates()}
    assert {"repo:agent-bureau", "agent:engineer", BUG} <= \
        labels[("mirror_check", "file_card")]
    assert {"agent:engineer", BUG} <= labels[("repair_card", "_flaky_fix")]
