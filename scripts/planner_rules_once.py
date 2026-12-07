#!/usr/bin/env python3
"""Every passage the planner's instructions state twice (DRE-9682).

Epic DRE-9620 rewrites the planner's brief and the `Plan epic` prompt so each
rule is stated once, with its reason. On 2026-12-05 the brief ran to 10,940
words and restated, word for word, rules the prompt and the shared standards
also carry. This script is the instrument the rewrite is measured by. The
sibling cards prove with `check` that they removed a repeat, and the epic's
PROOF reads `report` before and after.

The planner's instructions are three sources, and no list of any of them is
copied here:

  1. `briefs/planner.md`, minus the classification section — from the heading
     opening `planning_classify.PROMPT_HEADING` to the next `## ` heading. That
     section is the classifier's own prompt, sent by
     `scripts/planning_classify.py`, so it is not the planner's to deduplicate.
  2. The text of the `Plan epic` step's prompt in `.github/workflows/plan.yml`,
     found only by `prompt_copies` — `prompt_steps` in the working tree,
     `steps_in` on the text `git show` returns at a ref. This script parses no
     workflow itself: `prompt_copies` is the one step lookup.
  3. The standards the planner's assembled context prepends,
     `assemble_context.standards_for("planner")`.

A repeated run is 12 consecutive words found in two places where at least one
place is the brief or the prompt; two places in the standards are not counted.
Before comparing, the text is lowercased, markdown emphasis, backticks, heading
and list markers and `${{ … }}` expressions are dropped, and punctuation is
stripped at word edges. Overlapping windows of one run are merged and reported
once.

It also holds every `never` rule a rewrite moved: each
`tests/fixtures/planner-never-rules/*.json` is a list of records
`{"rule", "now_in", "phrase"}`, and a record is held when its `phrase` is in its
`now_in` file and contains the word `never` (see that directory's README).

Usage:

    python3 scripts/planner_rules_once.py report [--at <git ref>]   # always exit 0
    python3 scripts/planner_rules_once.py check  [--at <git ref>]   # exit 1 on a run or a lost rule

`--at <ref>` reads the brief, the prompt and the standards through
`git show <ref>:<path>`; the never-rule fixtures are always read from the
working tree. `--root <dir>` reads another checkout (the tests use it on
throwaway repositories). Exit 2 means an input could not be read: an unknown
ref, no brief, or not exactly one written `Plan epic` prompt.

Output: one summary line opening with `TAG`, then one `repeated-run:` line per
run, then one `never-rule-not-held:` line per record not held.

stdlib only; PyYAML is reached only through `prompt_copies`.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))

import assemble_context  # noqa: E402
import planning_classify  # noqa: E402
import prompt_copies  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]

#: Opens the summary line. The census card declares it in
#: `config/proof-reach.json` as printed by this script.
TAG = "planner-instructions:"
RUN_LINE = "repeated-run:"
NOT_HELD_LINE = "never-rule-not-held:"

#: Consecutive words that make a repeated run.
RUN_WORDS = 12

BRIEF = "briefs/planner.md"
PLAN_WORKFLOW = ".github/workflows/plan.yml"
PLAN_STEP = "Plan epic"
STANDARDS_DIR = "standards"
NEVER_DIR = "tests/fixtures/planner-never-rules"
NEVER_KEYS = ("rule", "now_in", "phrase")

_EXPRESSION = re.compile(r"\$\{\{.*?\}\}", re.S)
_LINE_MARKER = re.compile(r"^\s*(?:#{1,6}\s+|(?:[-*+]|\d+[.)])\s+)+")
_SECTION_END = re.compile(r"^## ", re.M)
_HEADING = re.compile(r"^## +(.*?)\s*$")
_NEVER = re.compile(r"\bnever\b", re.I)

Read = Callable[[str], "str | None"]


class InputError(Exception):
    """An input the measurement needs could not be read."""


# --------------------------------------------------------------------------- #
# normalization                                                                #
# --------------------------------------------------------------------------- #


def _edge(char: str) -> bool:
    return unicodedata.category(char)[0] in "PS"


def _strip_edges(token: str) -> str:
    start, end = 0, len(token)
    while start < end and _edge(token[start]):
        start += 1
    while end > start and _edge(token[end - 1]):
        end -= 1
    return token[start:end]


def words(text: str) -> list[tuple[str, int]]:
    """The normalized words of `text`, each with its 1-based line number."""
    # An expression is dropped but its newlines are kept, so line numbers hold.
    text = _EXPRESSION.sub(lambda m: " " + "\n" * m.group(0).count("\n"), text)
    found: list[tuple[str, int]] = []
    for number, line in enumerate(text.split("\n"), start=1):
        line = _LINE_MARKER.sub("", line).replace("`", "").replace("*", "")
        for token in line.split():
            word = _strip_edges(token).lower()
            if word:
                found.append((word, number))
    return found


def classification_lines(text: str) -> range:
    """The brief's line numbers that belong to the classification section —
    from the line opening `planning_classify.PROMPT_HEADING` to the line
    before the next `## ` heading. Empty when the brief carries no such
    heading."""
    start = text.find(planning_classify.PROMPT_HEADING)
    if start < 0:
        return range(0)
    end = _SECTION_END.search(text, start + 1)
    first = text.count("\n", 0, start) + 1
    stop = text.count("\n", 0, end.start()) + 1 if end else text.count("\n") + 2
    return range(first, stop)


# --------------------------------------------------------------------------- #
# the three sources                                                            #
# --------------------------------------------------------------------------- #


def reader(root: Path, ref: str | None) -> Read:
    """`read(path)` for repo-relative paths: the working tree, or `git show`
    at `ref`. A path that is not there reads as None."""
    if ref is None:
        def read(path: str) -> str | None:
            target = root / path
            return target.read_text(encoding="utf-8") if target.is_file() else None
        return read

    verify = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"],
        capture_output=True, text=True)
    if verify.returncode != 0:
        raise InputError(f"{ref!r} is not a commit in {root}")
    commit = verify.stdout.strip()

    def read_at(path: str) -> str | None:
        shown = subprocess.run(["git", "-C", str(root), "show", f"{commit}:{path}"],
                               capture_output=True, text=True)
        return shown.stdout if shown.returncode == 0 else None
    return read_at


def plan_prompt(root: Path, ref: str | None, read: Read) -> str:
    """The text of the one written `Plan epic` prompt, found by
    `prompt_copies` and nothing else."""
    try:
        if ref is None:
            steps = prompt_copies.prompt_steps([root / PLAN_WORKFLOW])
        else:
            text = read(PLAN_WORKFLOW)
            if text is None:
                raise InputError(f"{PLAN_WORKFLOW} is not at {ref}")
            steps = prompt_copies.steps_in(text, Path(PLAN_WORKFLOW).name)
    except OSError as e:
        raise InputError(f"cannot read {PLAN_WORKFLOW}: {e}") from e
    found = [s for s in steps if s.step == PLAN_STEP and s.form == "written"]
    if len(found) != 1:
        raise InputError(f"{PLAN_WORKFLOW} carries {len(found)} written "
                         f"{PLAN_STEP!r} prompts, not one")
    return found[0].text


def planner_standards() -> list[str]:
    return list(assemble_context.standards_for("planner"))


# --------------------------------------------------------------------------- #
# repeated runs                                                                #
# --------------------------------------------------------------------------- #


@dataclass
class _Word:
    word: str
    source: int
    segment: int
    line: int


@dataclass
class _Source:
    kind: str  # "brief" | "prompt" | "standard"
    name: str = ""
    headings: dict[int, str] = field(default_factory=dict)

    def place(self, line: int) -> str:
        if self.kind == "brief":
            above = [n for n in self.headings if n <= line]
            return f"brief:{line} §{self.headings[max(above)] if above else ''}"
        if self.kind == "prompt":
            return f"prompt:{line}"
        return f"{STANDARDS_DIR}/{self.name}:{line}"


@dataclass(frozen=True)
class Run:
    first: str
    second: str
    opening: str

    def line(self) -> str:
        return f"{RUN_LINE} {self.first} | {self.second} | {self.opening}"


def repeated_runs(stream: list[_Word], sources: list[_Source]) -> list[Run]:
    """Every run of RUN_WORDS words found in two places, one of them not a
    standard. Windows never cross a source or segment boundary, so a window
    one step back on both sides is the same run, and only a run's first
    window is reported."""
    seen: dict[tuple[str, ...], list[int]] = {}
    for i in range(len(stream) - RUN_WORDS + 1):
        a, z = stream[i], stream[i + RUN_WORDS - 1]
        if (a.source, a.segment) != (z.source, z.segment):
            continue
        key = tuple(w.word for w in stream[i:i + RUN_WORDS])
        seen.setdefault(key, []).append(i)

    pairs: set[tuple[int, int]] = set()
    for positions in seen.values():
        for x, a in enumerate(positions):
            for b in positions[x + 1:]:
                if (sources[stream[a].source].kind == "standard"
                        and sources[stream[b].source].kind == "standard"):
                    continue
                pairs.add((a, b))

    runs: list[Run] = []
    for a, b in sorted(pairs):
        if (a - 1, b - 1) in pairs:
            continue
        runs.append(Run(
            sources[stream[a].source].place(stream[a].line),
            sources[stream[b].source].place(stream[b].line),
            " ".join(w.word for w in stream[a:a + RUN_WORDS]),
        ))
    return runs


# --------------------------------------------------------------------------- #
# never rules                                                                  #
# --------------------------------------------------------------------------- #


def allowed_now_in() -> set[str]:
    """The repo paths a record may give as `now_in` — the brief, the workflow, and each
    planner standard with `standards/` in front."""
    return {BRIEF, PLAN_WORKFLOW,
            *(f"{STANDARDS_DIR}/{name}" for name in planner_standards())}


def never_rules(root: Path, read: Read | None = None) -> tuple[int, list[str]]:
    """(records counted, one problem per record not held). The fixtures are
    read from `root`'s working tree; `read` reads the `now_in` files."""
    read = read or reader(root, None)
    allowed = allowed_now_in()
    directory = root / NEVER_DIR
    files = sorted(directory.glob("*.json")) if directory.is_dir() else []
    total, problems = 0, []
    for path in files:
        label = f"{NEVER_DIR}/{path.name}"
        try:
            records = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            total += 1
            problems.append(f"{label}: not a JSON list of records ({e})")
            continue
        if not isinstance(records, list):
            total += 1
            problems.append(f"{label}: not a JSON list of records")
            continue
        for index, record in enumerate(records):
            total += 1
            problem = _record_problem(record, allowed, read)
            if problem:
                problems.append(f"{label}#{index}: {problem}")
    return total, problems


def _record_problem(record, allowed: set[str], read: Read) -> str | None:
    if not isinstance(record, dict):
        return "not a record with keys " + ", ".join(NEVER_KEYS)
    for key in NEVER_KEYS:
        if not isinstance(record.get(key), str):
            return f"missing key {key!r}"
    now_in, phrase = record["now_in"], record["phrase"]
    if now_in not in allowed:
        return (f"now_in {now_in!r} is not one of the planner's instructions "
                f"(a standard is written {STANDARDS_DIR}/<name>)")
    if not _NEVER.search(phrase):
        return "phrase does not contain the word never"
    text = read(now_in)
    if text is None or phrase not in text:
        return f"phrase is not in {now_in}"
    return None


def never_rule_problems(root: Path, read: Read | None = None) -> list[str]:
    """One line per never-rule record under `root` that is not held."""
    return never_rules(root, read)[1]


# --------------------------------------------------------------------------- #
# the measurement                                                              #
# --------------------------------------------------------------------------- #


@dataclass
class Measure:
    brief_words: int
    prompt_words: int
    runs: list[Run]
    rules: int
    problems: list[str]

    def summary(self) -> str:
        return (f"{TAG} brief words {self.brief_words} · prompt words "
                f"{self.prompt_words} · repeated runs {len(self.runs)} · "
                f"never rules held {self.rules - len(self.problems)} of {self.rules}")

    def lines(self) -> list[str]:
        return ([self.summary()] + [run.line() for run in self.runs]
                + [f"{NOT_HELD_LINE} {p}" for p in self.problems])


def measure(root: Path, ref: str | None = None) -> Measure:
    read = reader(root, ref)
    brief = read(BRIEF)
    if brief is None:
        raise InputError(f"{BRIEF} is not there" + (f" at {ref}" if ref else ""))
    prompt = plan_prompt(root, ref, read)

    sources: list[_Source] = []
    stream: list[_Word] = []

    skip = classification_lines(brief)
    headings = {}
    for number, line in enumerate(brief.split("\n"), start=1):
        heading = _HEADING.match(line)
        if heading:
            headings[number] = heading.group(1)
    sources.append(_Source("brief", headings=headings))
    brief_words = [(w, n) for w, n in words(brief) if n not in skip]
    stream += [_Word(w, 0, int(bool(skip) and n >= skip.stop), n) for w, n in brief_words]

    sources.append(_Source("prompt"))
    prompt_words = words(prompt)
    stream += [_Word(w, 1, 0, n) for w, n in prompt_words]

    for name in planner_standards():
        text = read(f"{STANDARDS_DIR}/{name}")
        if text is None:
            continue
        sources.append(_Source("standard", name=name))
        stream += [_Word(w, len(sources) - 1, 0, n) for w, n in words(text)]

    rules, problems = never_rules(root, read)
    return Measure(len(brief_words), len(prompt_words),
                   repeated_runs(stream, sources), rules, problems)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("command", choices=("report", "check"))
    parser.add_argument("--at", metavar="REF", help="read the instructions at this git ref")
    parser.add_argument("--root", default=str(ROOT), help="the checkout to read")
    args = parser.parse_args(argv)
    try:
        result = measure(Path(args.root), args.at)
    except InputError as e:
        print(f"planner_rules_once: {e}", file=sys.stderr)
        return 2
    for line in result.lines():
        print(line)
    if args.command == "check" and (result.runs or result.problems):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
