#!/usr/bin/env python3
"""Which infrastructure changes wait for a person, read from one file (DRE-10147).

The CEO's rule of 2026-12-11: "Anything we can roll back, it shouldn't wait."
A CloudFormation change set that only adds resources, or modifies them in
place (IAM and permissions included), proceeds unattended. One that removes a
resource, or replaces one — CloudFormation deletes the old resource and builds
a new one — stops for him.

The rule is data in `config/infra-stop-rule.json` and nowhere else: its
`stop_actions` and `stop_replacements` say what stops, and its `holds_data`
says which resource types hold data. This module holds no stop condition of
its own. What it does hold is the vocabulary it can READ — the three actions
CloudFormation's change sets carry today and the one replacement value that
means "in place" — so that anything outside it fails closed instead of
slipping through. `docs/infra-stop-rule.md` is the page a person reads.

## The contract (shared with the deploy workflow card and the fleet check card)

`classify(change_sets) -> Verdict` reads change sets in the shape
`aws cloudformation describe-change-set` prints: `Changes[].ResourceChange`
with `Action`, `Replacement`, `LogicalResourceId`, `ResourceType`,
`PhysicalResourceId` and, on a nested stack, `ChangeSetId`, plus the
top-level `StackName` and `ChangeSetId`. `Verdict.proceed` is true only when
nothing stops it; `Verdict.changes` is every resource change read, nested
change sets' included; `Verdict.stops` names each stopping resource by
`stack`, `logical_id`, `type`, `action`, `replacement` and `why`.

Nested stacks: a delete inside one shows in the parent's change set only as a
`Modify` of an `AWS::CloudFormation::Stack`, so every change set given is
classified by the same rule, and every such `Modify` must be matched to the
given change set whose top-level `ChangeSetId` equals the change's own
`ChangeSetId`. Unmatched, or naming none, it stops with the `why`
`nested change set not read`.

It fails closed. No change sets, a file it cannot parse, a change it cannot
read, a change set with pages left (`NextToken`), an `Action` it does not
know and a `Modify` whose `Replacement` it does not know are each a stop with the reason
named, and such a stop is `fail_closed`.

`fingerprint(stops)` is a sha256 hex of the sorted
`(stack, logical_id, type, action, replacement)` tuples — nothing about the
commit or the change set's own id enters it. `recommend(stops)` is `"hold"`
when any stop is fail-closed or any stopping type is in `holds_data`, and
`"deploy"` otherwise.

## The CLI

    python3 scripts/infra_stop_rule.py classify <file-or-directory>...

A directory is read for every `*.json` beneath it. It prints exactly one line
and exits 0 for proceed, 3 for stop:

    infra-change: proceed — <n> changes (<a> added, <m> modified)
    infra-change: stop — <k> would delete: <stack>/<logical id> (<type>, <why>), …

Stdlib only. It reads files and writes nothing.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Iterator, Sequence, Union

RULE_PATH = Path(__file__).resolve().parent.parent / "config" / "infra-stop-rule.json"
RULE_KEYS = ("stop_actions", "stop_replacements", "holds_data")

#: The actions this reader understands. Not a stop condition: an action
#: outside it is one whose meaning was never read, so it fails closed.
ADD, MODIFY, REMOVE = "Add", "Modify", "Remove"
KNOWN_ACTIONS = (ADD, MODIFY, REMOVE)
#: The `Replacement` values a `Modify` carries, and the one of them that
#: means "changed in place". Vocabulary again, not a stop condition: which of
#: them stop is the rule's `stop_replacements`, and a value outside this set
#: fails closed.
KNOWN_REPLACEMENTS = ("True", "False", "Conditional")
IN_PLACE = "False"
NESTED_STACK = "AWS::CloudFormation::Stack"

REMOVED = "removed"
REPLACED = "replaced"
NOT_READ = "nested change set not read"
NO_CHANGE_SETS = "no change sets"

EXIT_PROCEED = 0
EXIT_STOP = 3


class RuleError(ValueError):
    """The rule file is missing a key or holds something other than strings."""


@dataclass(frozen=True)
class Rule:
    stop_actions: tuple[str, ...]
    stop_replacements: tuple[str, ...]
    holds_data: tuple[str, ...]


def load_rule(path: Path | str = RULE_PATH) -> Rule:
    """Read the rule from its one file; raise `RuleError` on a malformed one."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise RuleError(f"{path}: {exc}") from exc
    if not isinstance(data, dict):
        raise RuleError(f"{path}: not a JSON object")
    values = {}
    for key in RULE_KEYS:
        value = data.get(key)
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            raise RuleError(f"{path}: `{key}` must be a list of strings")
        values[key] = tuple(value)
    return Rule(**values)


@dataclass(frozen=True)
class Unreadable:
    """A file that could not be read as a change set; `classify` stops on it."""
    source: str
    reason: str


@dataclass(frozen=True)
class Change:
    stack: str
    logical_id: str
    type: str
    action: str
    replacement: str


@dataclass(frozen=True)
class Stop:
    stack: str
    logical_id: str
    type: str
    action: str
    replacement: str
    why: str
    #: True when the stop is a refusal to guess — its contents were not read.
    fail_closed: bool = field(default=False)


@dataclass
class Verdict:
    proceed: bool
    changes: list[Change]
    stops: list[Stop]


ChangeSetInput = Union[dict, Unreadable]


def _closed(stack: str, why: str, *, logical_id: str = "", type: str = "",
            action: str = "", replacement: str = "") -> Stop:
    return Stop(stack, logical_id, type, action, replacement, why, fail_closed=True)


def _shape_problem(cs: object) -> str | None:
    """Why `cs` is not a change set `classify` can read, or None."""
    if not isinstance(cs, dict):
        return f"not a change set: a JSON {type(cs).__name__}"
    if not isinstance(cs.get("Changes"), list):
        return "not a change set: no `Changes` list"
    if not isinstance(cs.get("StackName"), str) or not cs["StackName"]:
        return "not a change set: no `StackName`"
    return None


def read_paths(paths: Iterable[Path | str]) -> list[ChangeSetInput]:
    """Each change set the paths hold; a directory is read for `*.json` beneath it."""
    out: list[ChangeSetInput] = []
    for raw in paths:
        path = Path(raw)
        if path.is_dir():
            out.extend(_read_file(f) for f in sorted(path.rglob("*.json")) if f.is_file())
        elif path.is_file():
            out.append(_read_file(path))
        else:
            out.append(Unreadable(str(path), "no such file or directory"))
    return out


def _read_file(path: Path) -> ChangeSetInput:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        return Unreadable(str(path), str(exc))
    problem = _shape_problem(data)
    return Unreadable(str(path), problem) if problem else data


def _text(rc: dict, key: str) -> str | None:
    value = rc.get(key)
    return value if isinstance(value, str) else None


def _judge(stack: str, rc: dict, rule: Rule, given_ids: set[str]) -> Iterator[Stop]:
    """Every stop one resource change raises."""
    logical, rtype, action = (_text(rc, k) for k in
                              ("LogicalResourceId", "ResourceType", "Action"))
    replacement = _text(rc, "Replacement") or ""
    missing = [key for key, value in (("LogicalResourceId", logical),
                                      ("ResourceType", rtype),
                                      ("Action", action)) if not value]
    if missing:
        yield _closed(stack, f"unreadable change: no {', '.join(missing)}",
                      logical_id=logical or "", type=rtype or "",
                      action=action or "", replacement=replacement)
        return
    if action not in KNOWN_ACTIONS:
        yield _closed(stack, f"unknown action {action!r}", logical_id=logical,
                      type=rtype, action=action, replacement=replacement)
        return
    if action in rule.stop_actions:
        why = REMOVED if action == REMOVE else f"action {action}"
        yield Stop(stack, logical, rtype, action, replacement, why)
    elif action == MODIFY:
        if replacement in rule.stop_replacements:
            yield Stop(stack, logical, rtype, action, replacement, REPLACED)
        elif replacement not in KNOWN_REPLACEMENTS:
            yield _closed(stack, f"unknown replacement {replacement!r}",
                          logical_id=logical, type=rtype, action=action,
                          replacement=replacement)
    if action == MODIFY and rtype == NESTED_STACK:
        if _text(rc, "ChangeSetId") not in given_ids:
            yield _closed(stack, NOT_READ, logical_id=logical, type=rtype,
                          action=action, replacement=replacement)


def classify(change_sets: Sequence[ChangeSetInput], *, rule: Rule | None = None) -> Verdict:
    """Proceed or stop for every change set given, a parent's and its nested stacks' alike."""
    rule = rule if rule is not None else load_rule()
    if not change_sets:
        return Verdict(False, [], [_closed("", NO_CHANGE_SETS)])
    stops: list[Stop] = []
    changes: list[Change] = []
    readable: list[dict] = []
    for index, cs in enumerate(change_sets):
        if isinstance(cs, Unreadable):
            stops.append(_closed(cs.source, f"unparseable file: {cs.reason}"))
            continue
        problem = _shape_problem(cs)
        if problem:
            label = cs.get("StackName") if isinstance(cs, dict) else None
            stops.append(_closed(label if isinstance(label, str) and label
                                 else f"change set {index + 1}",
                                 f"unparseable file: {problem}"))
            continue
        readable.append(cs)
    given_ids = {cs["ChangeSetId"] for cs in readable
                 if isinstance(cs.get("ChangeSetId"), str) and cs["ChangeSetId"]}
    for cs in readable:
        stack = cs["StackName"]
        if cs.get("NextToken"):
            stops.append(_closed(stack, "change set truncated: NextToken left, pages not read"))
        for position, item in enumerate(cs["Changes"]):
            rc = item.get("ResourceChange") if isinstance(item, dict) else None
            if not isinstance(rc, dict):
                stops.append(_closed(stack, "unreadable change: no ResourceChange",
                                     logical_id=f"Changes[{position}]"))
                continue
            changes.append(Change(stack, _text(rc, "LogicalResourceId") or "",
                                  _text(rc, "ResourceType") or "",
                                  _text(rc, "Action") or "",
                                  _text(rc, "Replacement") or ""))
            stops.extend(_judge(stack, rc, rule, given_ids))
    return Verdict(not stops, changes, stops)


def fingerprint(stops: Iterable[Stop]) -> str:
    """A sha256 hex of the sorted stopping resources; nothing about the commit enters it."""
    rows = sorted([s.stack, s.logical_id, s.type, s.action, s.replacement] for s in stops)
    blob = json.dumps(rows, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def recommend(stops: Iterable[Stop], *, rule: Rule | None = None) -> str:
    """`hold` when a stop was fail-closed or a stopping type holds data, else `deploy`."""
    stops = list(stops)
    if any(s.fail_closed for s in stops):
        return "hold"
    if not stops:
        return "deploy"
    rule = rule if rule is not None else load_rule()
    return "hold" if any(s.type in rule.holds_data for s in stops) else "deploy"


def _name(stop: Stop) -> str:
    target = stop.stack or "nothing given"
    if stop.logical_id:
        target = f"{target}/{stop.logical_id}"
    detail = ", ".join(x for x in (stop.type, stop.why) if x)
    return f"{target} ({detail})"


def render(verdict: Verdict) -> str:
    """The one `infra-change:` line."""
    if verdict.proceed:
        added = sum(1 for c in verdict.changes if c.action == ADD)
        modified = sum(1 for c in verdict.changes if c.action == MODIFY)
        line = (f"infra-change: proceed — {len(verdict.changes)} changes "
                f"({added} added, {modified} modified)")
    else:
        line = (f"infra-change: stop — {len(verdict.stops)} would delete: "
                + ", ".join(_name(s) for s in verdict.stops))
    return " ".join(line.split())


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    cmd = sub.add_parser("classify", help="proceed or stop for the change sets given")
    cmd.add_argument("paths", nargs="*", help="change-set JSON files or directories")
    args = parser.parse_args(argv)
    try:
        verdict = classify(read_paths(args.paths))
    except RuleError as exc:
        verdict = Verdict(False, [], [_closed(str(RULE_PATH), f"rule file unreadable: {exc}")])
    except Exception as exc:  # fail closed: nothing unexpected reads as proceed
        verdict = Verdict(False, [], [_closed("classify", f"error: {type(exc).__name__}: {exc}")])
    print(render(verdict))
    return EXIT_PROCEED if verdict.proceed else EXIT_STOP


if __name__ == "__main__":
    sys.exit(main())
