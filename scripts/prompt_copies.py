#!/usr/bin/env python3
"""How many times each fleet prompt is written out (DRE-9628).

Thirty-two model steps across `.github/workflows/` carry a `prompt:`, and on
2026-12-05 only 23 of those texts were distinct: the build, proof and verifier
prompts each ride along with their rate-limit retries, and four planner steps
have a `— on the next rung` twin. Each repeat is a byte-identical copy, so an
edit to one that misses the others silently gives a retry a different prompt.

Sibling cards hold each prompt once: the first step of a group carries
`prompt: &<name> |` and every repeat carries `prompt: *<name>`. GitHub Actions
has accepted YAML anchors and aliases since 2025-09-18 (merge keys it does not
accept). This script is the reader those cards prove themselves with.

WHY THE COMPOSED NODE GRAPH. A loaded alias and a loaded copy are the same
Python string, so `yaml.safe_load` cannot tell them apart. `yaml.compose`
returns the anchored node itself wherever it is aliased, carrying the marks of
the place it was written — so a prompt whose node starts BEFORE its own
`prompt:` key was written somewhere else, and is an alias.

Usage:

    python3 scripts/prompt_copies.py list
    python3 scripts/prompt_copies.py check [--workflow <file> ...]   # exit 1 on a copy
    python3 scripts/prompt_copies.py compare --base <git ref>        # exit 1 on changed/removed

`--root <dir>` reads another checkout's `.github/workflows/` (the tests use it
on throwaway repositories). `copies(workflow_paths)` is `check` as a function.

stdlib plus PyYAML.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS_DIR = Path(".github") / "workflows"

#: The model step's action, matched without its pinned ref.
ACTION = "anthropics/claude-code-action"

_EXPRESSION = re.compile(r"\$\{\{(.*?)\}\}", re.S)


@dataclass(frozen=True)
class PromptStep:
    """One model step that carries a prompt."""

    workflow: str
    job: str
    step: str
    text: str
    form: str  # "written" | "alias"

    @property
    def digest(self) -> str:
        return hashlib.sha256(self.text.encode("utf-8")).hexdigest()[:12]

    def line(self) -> str:
        return (f"prompt-step: {self.workflow} | {self.job} | {self.step} "
                f"| {self.digest} | {self.form}")


@dataclass(frozen=True)
class Copy:
    """A prompt written out whose text repeats one written out earlier."""

    workflow: str
    step: str
    first_workflow: str
    first_step: str

    def __str__(self) -> str:
        return (f"prompt-copy: {self.workflow} | {self.step} "
                f"| repeats {self.first_workflow} | {self.first_step}")


def _mapping(node) -> list[tuple]:
    """A mapping node's (key node, value node) pairs; empty for anything else."""
    return list(node.value) if isinstance(node, yaml.MappingNode) else []


def _get(node, key: str):
    for k, v in _mapping(node):
        if isinstance(k, yaml.ScalarNode) and k.value == key:
            return k, v
    return None, None


def _scalar(node) -> str | None:
    return node.value if isinstance(node, yaml.ScalarNode) else None


def steps_in(text: str, workflow: str) -> list[PromptStep]:
    """Every prompt step in one workflow's YAML text, in document order."""
    root = yaml.compose(text, Loader=yaml.SafeLoader)
    _, jobs = _get(root, "jobs")
    found: list[PromptStep] = []
    for job_key, job in _mapping(jobs):
        _, steps = _get(job, "steps")
        if not isinstance(steps, yaml.SequenceNode):
            continue
        for index, step in enumerate(steps.value, start=1):
            uses = _scalar(_get(step, "uses")[1]) or ""
            if uses.split("@", 1)[0] != ACTION:
                continue
            key, prompt = _get(_get(step, "with")[1], "prompt")
            if prompt is None:
                continue
            body = _scalar(prompt)
            if body is None:
                continue
            name = (_scalar(_get(step, "name")[1]) or _scalar(_get(step, "id")[1])
                    or f"step {index}")
            # An alias is the anchored node itself, marked where it was written:
            # earlier in the document than this step's own `prompt:` key.
            alias = prompt.start_mark.index < key.end_mark.index
            found.append(PromptStep(workflow, _scalar(job_key) or "", name, body,
                                    "alias" if alias else "written"))
    return found


def prompt_steps(workflow_paths: Iterable[Path | str]) -> list[PromptStep]:
    """Every prompt step in the given workflow files, in the order given."""
    found: list[PromptStep] = []
    for path in workflow_paths:
        path = Path(path)
        found.extend(steps_in(path.read_text(encoding="utf-8"), path.name))
    return found


def copies_among(steps: Iterable[PromptStep]) -> list[Copy]:
    first: dict[str, PromptStep] = {}
    found: list[Copy] = []
    for step in steps:
        if step.form != "written":
            continue
        earlier = first.get(step.text)
        if earlier is None:
            first[step.text] = step
        else:
            found.append(Copy(step.workflow, step.step, earlier.workflow, earlier.step))
    return found


def copies(workflow_paths: Iterable[Path | str]) -> list[Copy]:
    """Every prompt written out whose parsed text is byte-identical to one
    written out earlier — across all the given workflows, not just within a
    file. An alias is never a copy: it is the same prompt, held once."""
    return copies_among(prompt_steps(workflow_paths))


def render(text: str) -> str:
    """The prompt as a step would send it, with every `${{ … }}` expression
    replaced by a fixture value derived only from the expression's own text —
    so the same expression renders the same on both sides of a compare."""
    def fixture(match: re.Match) -> str:
        expression = match.group(1).strip()
        return f"<expr:{hashlib.sha256(expression.encode('utf-8')).hexdigest()[:12]}>"

    return _EXPRESSION.sub(fixture, text)


def _keyed(steps: list[PromptStep]) -> dict[tuple, PromptStep]:
    """Steps keyed by (workflow, job, step name, occurrence) — the occurrence
    keeps two steps sharing a name from shadowing each other."""
    seen: dict[tuple, int] = {}
    keyed: dict[tuple, PromptStep] = {}
    for step in steps:
        base = (step.workflow, step.job, step.step)
        seen[base] = seen.get(base, 0) + 1
        keyed[base + (seen[base],)] = step
    return keyed


def _git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True,
                          text=True, check=True).stdout


def steps_at(root: Path, ref: str) -> list[PromptStep]:
    """Every prompt step in the workflows committed at `ref`."""
    listing = _git(root, "ls-tree", "--name-only", f"{ref}:{WORKFLOWS_DIR.as_posix()}")
    found: list[PromptStep] = []
    for name in sorted(n for n in listing.splitlines() if n.endswith(".yml")):
        text = _git(root, "show", f"{ref}:{(WORKFLOWS_DIR / name).as_posix()}")
        found.extend(steps_in(text, name))
    return found


def compare(base: list[PromptStep], head: list[PromptStep]) -> list[tuple[PromptStep, str]]:
    """Each step's verdict: identical, changed or added for every step in
    `head`, in its order, with each workflow's removed steps after it."""
    before, after = _keyed(base), _keyed(head)
    workflows = sorted({k[0] for k in before} | {k[0] for k in after})
    verdicts: list[tuple[PromptStep, str]] = []
    for workflow in workflows:
        for key, step in after.items():
            if key[0] != workflow:
                continue
            old = before.get(key)
            if old is None:
                verdicts.append((step, "added"))
            elif render(old.text) == render(step.text):
                verdicts.append((step, "identical"))
            else:
                verdicts.append((step, "changed"))
        for key, step in before.items():
            if key[0] == workflow and key not in after:
                verdicts.append((step, "removed"))
    return verdicts


def _workflow_paths(root: Path, names: list[str] | None) -> list[Path]:
    directory = root / WORKFLOWS_DIR
    if not names:
        return sorted(directory.glob("*.yml"))
    paths = []
    for name in names:
        path = Path(name)
        paths.append(path if path.is_file() else directory / path.name)
    return paths


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--root", type=Path, default=ROOT,
                        help="the checkout whose .github/workflows/ is read")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list", help="one line per prompt step")
    check = sub.add_parser("check", help="name every prompt written out twice")
    check.add_argument("--workflow", action="append", metavar="FILE",
                       help="read only this workflow (repeatable)")
    cmp_ = sub.add_parser("compare", help="what every step sends, before and after")
    cmp_.add_argument("--base", required=True, metavar="REF")
    for each in (sub.choices["list"], check, cmp_):
        each.add_argument("--root", type=Path, default=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    root = args.root.resolve()

    if args.command == "list":
        for step in prompt_steps(_workflow_paths(root, None)):
            print(step.line())
        return 0

    if args.command == "check":
        steps = prompt_steps(_workflow_paths(root, args.workflow))
        found = copies_among(steps)
        for copy in found:
            print(copy)
        if found:
            return 1
        print(f"prompt-copies: 0 copies across {len(steps)} prompt steps")
        return 0

    try:
        base = steps_at(root, args.base)
    except subprocess.CalledProcessError as exc:
        print(f"prompt-compare: cannot read {args.base!r}: {exc.stderr.strip()}",
              file=sys.stderr)
        return 2
    head = prompt_steps(_workflow_paths(root, None))
    counts = {"identical": 0, "changed": 0, "added": 0, "removed": 0}
    for step, verdict in compare(base, head):
        counts[verdict] += 1
        print(f"prompt-compare: {step.workflow} | {step.step} | {verdict}")
    print("prompt-compare: " + ", ".join(f"{n} {v}" for v, n in counts.items()))
    return 1 if counts["changed"] or counts["removed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
