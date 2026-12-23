#!/usr/bin/env python3
"""A repo declares its drawings, generated files and rebuild command (DRE-10607).

THE FAULT (DeltaSolv PR #193 and PR #194, 2026-12-13). The fix agent's conflict
rounds settled design files by taking one whole side. They dropped a
`TabItem`'s icon order, two Events tab marks and the branch's own exported
screen pictures, and hand-merged a generated file. The designer found and
repaired every loss by hand. The round's only instruction was "resolve
conflicts preserving BOTH sides' intent", and nothing checked what it did.

THE DECLARATION. A product repo may carry `.github/bureau/conflict-paths.json`,
which says which of its paths are design sources (the drawings), which are
generated (a built page, synced style copies, exported pictures), and the
command that rebuilds the generated ones. This script is the file's only
parser — the one other reader, `server_merge_check.py` (DRE-10895), fetches it
over the API at the base ref and parses it with `parse_declaration`. This
script always reads the file from the BASE branch's tree, never from the
branch: a branch cannot declare its own drawings away or swap in its own
rebuild command. `docs/conflict-paths-declaration.md` is the human contract.

TWO WORDS. The merge base is `git merge-base HEAD <base>`. A path is changed on
both sides when its blob on HEAD and on `<base>` each differ from the merge
base's and from each other (an add or a delete counts as a change). A declared
path is in play when git leaves it unmerged or it is changed on both sides.

    conflict_paths.py check [--rebuild] [--repo-root DIR]
    conflict_paths.py prepare --base REF --round N --env-out F --report-out F
    conflict_paths.py rebuild --base REF
    conflict_paths.py guard --base SHA            (git's pre-push lines on stdin)
    conflict_paths.py standing --comments-file F (--worker-login LOGIN | --any-bot)
                               --head SHA --base-sha SHA

`prepare` performs the conflict round's merge by the declaration and answers
one line on --env-out — `CONFLICT_PATHS=undeclared`, `current`, `stop`,
`committed` or `partial`:

  * a design source in play is kept only when it is verified drawing by
    drawing; otherwise the round stops (cause `drawings`) and the merge is
    aborted;
  * when another file is still unmerged it runs no rebuild and leaves the
    merge in progress for the agent (`partial`), whose step is `rebuild`;
  * otherwise every generated path in play is deleted and rebuilt by the
    declared command under REBUILD_LIMIT_SECONDS, and a failure stops the
    round (cause `rebuild`);
  * a declaration that breaks the contract stops it (cause `declaration`).

It records the round in `.git/bureau-conflict-rebuild.json`, which `guard`
reads at push time: a declared path in play passes only as the copy recorded
for the same two parents. `prepare` sets no git identity; the caller does.
`guard` takes the base as the full commit id the caller recorded before the
run began, never as a branch name (DRE-12797). A path is judged when that
commit's declaration names it or when the one on `$CURRENT_BASE_REF`, the
checkout's copy of the base branch, does.

Nothing in this file calls the GitHub API, and nothing posts: the callers
(the fix loop's wiring cards DRE-10608, DRE-10638 to DRE-10641) post the
report it writes. Its words never carry a string the fix loop counts as a
spent attempt (`fix_budget.BUDGETS`, `fix_convergence.NO_PROGRESS`).
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import math
import os
import re
import signal
import subprocess  # nosec B404 — git, and the repo's own declared rebuild command
import sys
import tempfile
import time
from dataclasses import dataclass, field
from typing import Optional

#: Where a repo declares its paths, always read from the base ref's tree.
DECLARATION_PATH = ".github/bureau/conflict-paths.json"

#: The round's record, under the checkout's git directory.
RECORD_NAME = "bureau-conflict-rebuild.json"

#: The most a rebuild may run, in seconds, applied alike by `prepare`,
#: `rebuild` and `check --rebuild`. Below the fix agent's Bash tool ceiling
#: of 600 seconds for one command, because the agent runs `rebuild` there: a
#: rebuild stopped at this limit is reported with its output inside the
#: agent's 600 seconds, rather than killed by the tool with no report.
REBUILD_LIMIT_SECONDS = 540

#: The fix agent's Bash tool stops any one command here (agent-fix.yml).
AGENT_COMMAND_CEILING_SECONDS = 600

#: How much of a rebuild's output a report quotes.
OUTPUT_TAIL_LINES = 20

KEYS = ("design_sources", "generated", "rebuild", "drawings")
DRAWING_KEYS = ("list", "id", "name")

STOP_MARK = "✋ conflict-stop"
CAUSES = ("drawings", "rebuild", "declaration")

#: A `guard` refusal's three reasons, word for word (the contract's).
WHY_NOT_RECORDED = "not the copy the declared merge recorded"
WHY_PENDING = "left for the rebuild and never rebuilt"
WHY_NO_RECORD = "no record of the declared merge"

ABSENT = "absent"
PENDING = "pending"

_ZERO = "0" * 40
_SHA = re.compile(r"^[0-9a-f]{40}$")
_STOP_RE = re.compile(r"^✋ conflict-stop @([0-9a-f]{8}) on ([0-9a-f]{8}) — "
                      r"(drawings|rebuild|declaration):")
_MARKERS = ("<<<<<<< ", ">>>>>>> ")
_MISSING = object()


# --------------------------------------------------------------------------
# git
# --------------------------------------------------------------------------
class GitError(Exception):
    """A git read or write that failed."""


def _git_env() -> dict:
    env = dict(os.environ)
    # Every path this script hands git is a file name, never a glob.
    env["GIT_LITERAL_PATHSPECS"] = "1"
    env["GIT_MERGE_AUTOEDIT"] = "no"
    # A commit's parents are the ones it names (DRE-12797).
    env["GIT_NO_REPLACE_OBJECTS"] = "1"
    env["GIT_GRAFT_FILE"] = os.devnull
    env.setdefault("LC_ALL", "C")
    return env


def _run_git(args, cwd=None, input_=None) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-c", "core.commitGraph=false", *args],  # nosec B603 B607
                          cwd=cwd, capture_output=True,
                          input=input_, env=_git_env())


def git_bytes(*args, cwd=None) -> bytes:
    proc = _run_git(args, cwd=cwd)
    if proc.returncode != 0:
        raise GitError(f"git {' '.join(args)}: "
                       f"{proc.stderr.decode('utf-8', 'replace').strip()}")
    return proc.stdout


def git(*args, cwd=None) -> str:
    return git_bytes(*args, cwd=cwd).decode("utf-8", "replace").strip()


def git_ok(*args, cwd=None) -> bool:
    return _run_git(args, cwd=cwd).returncode == 0


def _z(data: bytes) -> list:
    return [p.decode("utf-8", "surrogateescape") for p in data.split(b"\0") if p]


def toplevel(cwd=None) -> str:
    return git("rev-parse", "--show-toplevel", cwd=cwd)


def resolve(rev: str, cwd=None) -> str:
    return git("rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}", cwd=cwd)


def merging(cwd=None) -> bool:
    return git_ok("rev-parse", "-q", "--verify", "MERGE_HEAD", cwd=cwd)


def changed_from(a: str, b: str, cwd=None) -> dict:
    """Every path that differs between commits `a` and `b`, mapped to its
    blob in `b` (None where `b` has no such path)."""
    out = _z(git_bytes("diff", "--raw", "-z", "--no-renames", "--no-abbrev",
                       "--no-ext-diff", "--no-textconv", a, b, cwd=cwd))
    result = {}
    i = 0
    while i + 1 < len(out):
        meta, path = out[i].split(), out[i + 1]
        i += 2
        if len(meta) < 5:
            raise GitError(f"unreadable diff line {out[i - 2]!r}")
        new = meta[3]
        result[path] = None if new == _ZERO else new
    return result


@dataclass
class Sides:
    """The two parents of a merge and what each changed since their base."""
    ours: str
    theirs: str
    base: str
    ours_changed: dict
    theirs_changed: dict

    @classmethod
    def read(cls, ours: str, theirs: str, cwd=None) -> "Sides":
        mb = git("merge-base", ours, theirs, cwd=cwd)
        return cls(ours, theirs, mb, changed_from(mb, ours, cwd=cwd),
                   changed_from(mb, theirs, cwd=cwd))

    def changed_on_both(self) -> set:
        return {p for p in self.ours_changed.keys() & self.theirs_changed.keys()
                if self.ours_changed[p] != self.theirs_changed[p]}

    def deleted_by_a_side(self, path: str) -> bool:
        return ((path in self.ours_changed and self.ours_changed[path] is None)
                or (path in self.theirs_changed and self.theirs_changed[path] is None))


def unmerged_stages(cwd=None) -> dict:
    """{path: {stage: blob}} for every unmerged path in the index."""
    out = {}
    for entry in _z(git_bytes("ls-files", "-u", "-z", cwd=cwd)):
        meta, path = entry.split("\t", 1)
        _mode, blob, stage = meta.split()
        out.setdefault(path, {})[int(stage)] = blob
    return out


def staged_blobs(paths, cwd=None) -> dict:
    """{path: blob} of each path's stage-0 entry; a path with none is left out."""
    paths = list(paths)
    out = {}
    for chunk in _chunks(paths):
        for entry in _z(git_bytes("ls-files", "-s", "-z", "--", *chunk, cwd=cwd)):
            meta, path = entry.split("\t", 1)
            _mode, blob, stage = meta.split()
            if stage == "0":
                out[path] = blob
    return out


def tree_blobs(commit: str, paths, cwd=None) -> dict:
    out = {}
    for chunk in _chunks(list(paths)):
        for entry in _z(git_bytes("ls-tree", "-z", commit, "--", *chunk, cwd=cwd)):
            meta, path = entry.split("\t", 1)
            out[path] = meta.split()[2]
    return out


def blob_text(blob: Optional[str], cwd=None) -> Optional[bytes]:
    if blob is None:
        return None
    return git_bytes("cat-file", "blob", blob, cwd=cwd)


def _chunks(items, size=400):
    for i in range(0, len(items), size):
        yield items[i:i + size]


def base_name(base: str) -> str:
    """`--base` with one leading `origin/` removed, as the merge message says it."""
    return base[len("origin/"):] if base.startswith("origin/") else base


def merge_message(base: str, round_: int) -> str:
    return f"merge: resolve conflicts with {base_name(base)} (round {round_})"


# --------------------------------------------------------------------------
# the declaration
# --------------------------------------------------------------------------
class DeclarationError(Exception):
    """The first thing wrong with a declaration, worded to follow its path."""


def matches(path: str, pattern: str) -> bool:
    """A pattern ending in `/` matches every path under that folder; any other
    is matched against the whole repo-relative path."""
    if pattern.endswith("/"):
        return path.startswith(pattern)
    return fnmatch.fnmatchcase(path, pattern)


@dataclass
class Declaration:
    design_sources: list
    generated: list
    rebuild: Optional[str] = None
    drawings: Optional[dict] = None

    def kind(self, path: str) -> Optional[str]:
        """`design`, `generated` or None. A path both lists match is a design source."""
        if any(matches(path, p) for p in self.design_sources):
            return "design"
        if any(matches(path, p) for p in self.generated):
            return "generated"
        return None

    def is_generated(self, path: str) -> bool:
        return any(matches(path, p) for p in self.generated)


def _pattern_list(doc: dict, key: str) -> list:
    if key not in doc:
        raise DeclarationError(f"is missing the key `{key}`")
    value = doc[key]
    if not isinstance(value, list) or not all(isinstance(p, str) and p for p in value):
        raise DeclarationError(f"has a `{key}` that is not a list of "
                               "non-empty strings")
    return list(value)


def parse_declaration(text) -> Declaration:
    if isinstance(text, bytes):
        try:
            text = text.decode("utf-8")
        except UnicodeDecodeError:
            raise DeclarationError("is not UTF-8 text") from None
    try:
        doc = json.loads(text)
    except ValueError as exc:
        raise DeclarationError(f"does not parse as JSON ({exc})") from None
    if not isinstance(doc, dict):
        raise DeclarationError("is not one JSON object")
    for key in doc:
        if key not in KEYS:
            raise DeclarationError(f"has the unknown key `{key}`; the keys are "
                                   "`design_sources`, `generated`, `rebuild` "
                                   "and `drawings`")
    design = _pattern_list(doc, "design_sources")
    generated = _pattern_list(doc, "generated")
    rebuild = doc.get("rebuild")
    if "rebuild" in doc and (not isinstance(rebuild, str) or not rebuild.strip()):
        raise DeclarationError("has a `rebuild` that is not a non-empty string")
    if generated and rebuild is None:
        raise DeclarationError("lists `generated` files but has no `rebuild` "
                               "command to rebuild them")
    drawings = doc.get("drawings")
    if "drawings" in doc:
        if (not isinstance(drawings, dict) or set(drawings) != set(DRAWING_KEYS)
                or not all(isinstance(v, str) and v for v in drawings.values())):
            raise DeclarationError("has a `drawings` that is not an object with "
                                   "exactly the string keys `list`, `id` and "
                                   "`name`")
    return Declaration(design, generated, rebuild, drawings)


def declaration_at(rev: str, cwd=None) -> Optional[bytes]:
    """The declaration's bytes in `rev`'s tree, or None when it has none."""
    spec = f"{rev}:{DECLARATION_PATH}"
    if not git_ok("cat-file", "-e", spec, cwd=cwd):
        return None
    return git_bytes("cat-file", "blob", spec, cwd=cwd)


# --------------------------------------------------------------------------
# drawings
# --------------------------------------------------------------------------
def _drawing_map(doc, spec: dict) -> dict:
    """{id: entry} of a design file's drawings; ValueError when unreadable."""
    if not isinstance(doc, dict):
        raise ValueError("the file is not one JSON object")
    entries = doc.get(spec["list"])
    if not isinstance(entries, list):
        raise ValueError(f"the file has no list at `{spec['list']}`")
    out = {}
    for entry in entries:
        if not isinstance(entry, dict) or spec["id"] not in entry:
            raise ValueError(f"a drawing has no `{spec['id']}`")
        key = json.dumps(entry[spec["id"]], sort_keys=True)
        if key in out:
            raise ValueError(f"two drawings share the `{spec['id']}` {key}")
        out[key] = entry
    return out


def _three_way(b, o, t):
    """(changed on both sides, the expected value otherwise)."""
    ours_changed, theirs_changed = o != b, t != b
    if ours_changed and theirs_changed and o != t:
        return True, None
    if ours_changed:
        return False, o
    if theirs_changed:
        return False, t
    return False, b


def _label(spec: dict, *entries) -> str:
    for entry in entries:
        if entry is _MISSING:
            continue
        name = entry.get(spec["name"])
        if isinstance(name, str) and name:
            return name
        ident = entry.get(spec["id"])
        return ident if isinstance(ident, str) else json.dumps(ident)
    return "?"


def _ordered_ids(*maps) -> list:
    seen = []
    for m in maps:
        for key in m:
            if key not in seen:
                seen.append(key)
    return seen


def drawings_changed_on_both(base, ours, theirs, spec: dict) -> list:
    """The names of the drawings both sides changed: an entry that differs
    from the base's on both sides, both sides added with different content,
    or one side removed and the other changed. ValueError when unreadable."""
    maps = [_drawing_map(d, spec) for d in (base, ours, theirs)]
    names = []
    for key in _ordered_ids(*maps):
        b, o, t = (m.get(key, _MISSING) for m in maps)
        if _three_way(b, o, t)[0]:
            names.append(_label(spec, o, t, b))
    return names


def verify_drawings(base, ours, theirs, merged, spec: Optional[dict]) -> bool:
    """Verified drawing by drawing: no drawing and no other top-level key
    changed on both sides, and the merged copy holds exactly each drawing and
    key as the side that changed it left it (the base's where neither did)."""
    if not spec:
        return False
    try:
        maps = [_drawing_map(d, spec) for d in (base, ours, theirs, merged)]
    except ValueError:
        return False
    expected = {}
    for key in _ordered_ids(*maps[:3]):
        both, value = _three_way(*(m.get(key, _MISSING) for m in maps[:3]))
        if both:
            return False
        if value is not _MISSING:
            expected[key] = value
    if maps[3] != expected:
        return False
    docs = (base, ours, theirs, merged)
    for key in _ordered_ids(*docs):
        if key == spec["list"]:
            continue
        both, value = _three_way(*(d.get(key, _MISSING) for d in docs[:3]))
        if both or merged.get(key, _MISSING) != value:
            return False
    return True


def _load(data: Optional[bytes]):
    if data is None:
        raise ValueError("one side has no copy of the file")
    try:
        return json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ValueError(f"a copy does not parse as JSON ({exc})") from None


@dataclass
class DrawingStop:
    path: str
    names: Optional[list]       # None when the drawings could not be read
    why: str = ""


def assess_design(path, copies, merged, spec) -> Optional[DrawingStop]:
    """None when `path` is verified; otherwise why it stops the round.
    `copies` are the base's, ours and theirs bytes; `merged` the merged bytes
    or None for an unmerged file."""
    if not spec:
        return DrawingStop(path, None, "this repo declares no `drawings` for "
                                       "its design files")
    try:
        docs = [_load(c) for c in copies]
        names = drawings_changed_on_both(*docs, spec)
    except ValueError as exc:
        return DrawingStop(path, None, str(exc))
    if merged is not None:
        try:
            merged_doc = _load(merged)
        except ValueError:
            merged_doc = None
        if merged_doc is not None and verify_drawings(*docs, merged_doc, spec):
            return None
    return DrawingStop(path, names)


# --------------------------------------------------------------------------
# the rebuild
# --------------------------------------------------------------------------
@dataclass
class RebuildRun:
    code: Optional[int]
    timed_out: bool
    output: str
    seconds: float
    limit: int

    @property
    def ok(self) -> bool:
        return not self.timed_out and self.code == 0

    def tail(self) -> str:
        return "\n".join(self.output.splitlines()[-OUTPUT_TAIL_LINES:])


def _kill_group(pid: int) -> None:
    try:
        os.killpg(pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def run_rebuild(command: str, root: str) -> RebuildRun:
    """Run the declared command at the repo root under the rebuild limit. A
    command still running at the limit is stopped with its whole process
    group; so is anything it left running when it exited."""
    limit = REBUILD_LIMIT_SECONDS
    with tempfile.TemporaryFile() as out:
        started = time.monotonic()
        proc = subprocess.Popen(["sh", "-c", command], cwd=root,  # nosec B603 B607 — the repo's own declared command
                                stdin=subprocess.DEVNULL, stdout=out,
                                stderr=subprocess.STDOUT, start_new_session=True)
        timed_out = False
        try:
            code = proc.wait(timeout=limit)
        except subprocess.TimeoutExpired:
            timed_out = True
            code = None
        _kill_group(proc.pid)
        if timed_out:
            proc.wait()
        seconds = time.monotonic() - started
        out.seek(0)
        text = out.read().decode("utf-8", "replace")
    return RebuildRun(code, timed_out, text, seconds, limit)


@dataclass
class RebuildProblem:
    kind: str                     # failed | limit | missing
    run: RebuildRun
    missing: list = field(default_factory=list)


def _generated_paths(decl: Declaration, root: str) -> list:
    tracked = _z(git_bytes("ls-files", "-z", cwd=root))
    untracked = _z(git_bytes("ls-files", "-z", "-o", "--exclude-standard", cwd=root))
    return sorted({p for p in tracked + untracked if decl.is_generated(p)})


def regenerate(decl: Declaration, root: str, paths: list,
               sides: Sides) -> Optional[RebuildProblem]:
    """Delete every generated path in play, run the rebuild, check each was
    written back (unless a side deleted it), and stage every generated path."""
    for path in paths:
        target = os.path.join(root, path)
        if os.path.lexists(target) and not os.path.isdir(target):
            os.remove(target)
    run = run_rebuild(decl.rebuild or "", root)
    if run.timed_out:
        return RebuildProblem("limit", run)
    if run.code != 0:
        return RebuildProblem("failed", run)
    missing = [p for p in paths if not sides.deleted_by_a_side(p)
               and not os.path.lexists(os.path.join(root, p))]
    if missing:
        return RebuildProblem("missing", run, missing)
    for chunk in _chunks(_generated_paths(decl, root)):
        git("add", "-A", "--", *chunk, cwd=root)
    return None


# --------------------------------------------------------------------------
# the record
# --------------------------------------------------------------------------
def record_file(root: str) -> str:
    path = git("rev-parse", "--git-path", RECORD_NAME, cwd=root)
    return path if os.path.isabs(path) else os.path.join(root, path)


def read_record(root: str) -> Optional[dict]:
    try:
        with open(record_file(root), encoding="utf-8") as fh:
            record = json.load(fh)
    except (OSError, ValueError):
        return None
    if not isinstance(record, dict) or not isinstance(record.get("paths"), dict):
        return None
    return record


def write_record(root: str, record: dict) -> None:
    with open(record_file(root), "w", encoding="utf-8") as fh:
        json.dump(record, fh, indent=2, sort_keys=True)
        fh.write("\n")


def remove_record(root: str) -> None:
    try:
        os.remove(record_file(root))
    except FileNotFoundError:
        pass


def _staged_or_absent(paths, root: str) -> dict:
    staged = staged_blobs(paths, cwd=root)
    return {p: staged.get(p, ABSENT) for p in paths}


# --------------------------------------------------------------------------
# the reports
# --------------------------------------------------------------------------
def _code(text: str) -> str:
    return f"`{text}`"


def _fence(text: str) -> str:
    longest = max((len(m) for m in re.findall(r"`+", text)), default=0)
    ticks = "`" * max(3, longest + 1)
    return f"{ticks}text\n{text}\n{ticks}"


def stop_line(head: str, base_sha: str, cause: str) -> str:
    return f"{STOP_MARK} @{head[:8]} on {base_sha[:8]} — {cause}:"


def drawings_report(head, base_sha, base, stops: list) -> str:
    name = _code(base_name(base))
    lines = [f"{stop_line(head, base_sha, 'drawings')} {name} and this branch "
             "both changed the same design file, so nothing was merged and "
             "nothing was pushed.", ""]
    for stop in stops:
        if stop.names is None:
            lines.append(f"- {_code(stop.path)} — its drawings could not be read "
                         f"({stop.why}), so it cannot be merged drawing by "
                         "drawing.")
        elif stop.names:
            lines.append(f"- {_code(stop.path)} — the drawings both sides changed:")
            lines.extend(f"  - {n}" for n in stop.names)
        else:
            lines.append(f"- {_code(stop.path)} — no one drawing was changed on "
                         "both sides, but both changed the file in a way that "
                         "could not be merged drawing by drawing.")
    lines += ["",
              f"What to do: merge {name} into this branch by hand, keeping both "
              "sets of changes in every drawing named above, and push. The "
              "review starts again on the new commit."]
    return "\n".join(lines) + "\n"


def _rebuild_what(problem: RebuildProblem) -> str:
    if problem.kind == "limit":
        return (f"ran past the {problem.run.limit}-second limit and was "
                "stopped")
    if problem.kind == "failed":
        return f"failed (exit code {problem.run.code})"
    return ("did not rewrite "
            + ", ".join(_code(p) for p in problem.missing))


def rebuild_report(head, base_sha, base, decl, paths, problem) -> str:
    name = _code(base_name(base))
    lines = [f"{stop_line(head, base_sha, 'rebuild')} the declared rebuild "
             f"command {_rebuild_what(problem)}, so nothing was merged and "
             "nothing was pushed.", "",
             "The generated files it had to rebuild:"]
    lines += [f"- {_code(p)}" for p in paths]
    if problem.kind == "missing":
        lines += ["", "The rebuild command did not rewrite "
                  + ", ".join(_code(p) for p in problem.missing)
                  + ": it exited 0, but the file was not there afterwards."]
    lines += ["", f"The command, from {_code(DECLARATION_PATH)} on {name}:",
              "", _fence(decl.rebuild or ""), "",
              "This is not a design conflict, and no other file was left in "
              "conflict: this is for whoever keeps this repo's build."]
    if problem.kind == "limit":
        lines += ["", f"It was stopped at the {problem.run.limit}-second limit "
                  "a conflict round gives it, with everything it started."]
    tail = problem.run.tail()
    lines += ["", f"Its output, the last {OUTPUT_TAIL_LINES} lines:", "",
              _fence(tail if tail else "(no output)"), "",
              f"The round is tried again once {name} or this branch has a new "
              "commit."]
    return "\n".join(lines) + "\n"


def declaration_report(head, base_sha, base, problem: str) -> str:
    name = _code(base_name(base))
    return "\n".join([
        f"{stop_line(head, base_sha, 'declaration')} {_code(DECLARATION_PATH)} "
        f"on {name} {problem}.", "",
        "No conflict round in this repo merges until it is fixed there: a repo "
        "that declared its drawings is never merged blind, so nothing was "
        "merged and nothing was pushed. `python3 .bureau-pipeline/scripts/"
        "conflict_paths.py check` names what is wrong with the file.", "",
        f"The round is tried again once {name} has a new commit.",
    ]) + "\n"


def partial_report(base, round_, agent_paths, generated, design) -> str:
    name = _code(base_name(base))
    cmd = f"python3 .bureau-pipeline/scripts/conflict_paths.py rebuild --base {base}"
    lines = [f"This conflict round (round {round_}) has started the merge of "
             f"{name} by the repo's declaration, and left it in progress for you.",
             "", "Files still yours to resolve:"]
    lines += [f"- {_code(p)}" for p in agent_paths]
    if generated:
        lines += ["", "Generated files left for the rebuild (never edit them):"]
        lines += [f"- {_code(p)}" for p in generated]
    if design:
        lines += ["", "Design sources merged drawing by drawing and staged "
                  "(leave them exactly as they are):"]
        lines += [f"- {_code(p)}" for p in design]
    lines += [
        "", "What to do:",
        "1. Resolve each file that is yours, keeping both sides' intent, and "
        "stage it with `git add`.",
        f"2. Then, before you commit, run `{cmd}` through the Bash tool with "
        "`timeout: 600000`. It rebuilds the generated files from your resolved "
        "sources and stages them.",
        "3. If it fails, correct your own resolution of the files you resolved "
        "and run it again. If it still fails, push nothing and leave a blocker "
        "quoting its output.",
        f"4. Commit the merge as `{merge_message(base, round_)}`.",
        "",
        "Do not run `git merge` again, edit a declared file by hand, or take a "
        "whole side of one: the push is checked against this round's record.",
    ]
    return "\n".join(lines) + "\n"


def committed_report(base, round_, commit, design, generated) -> str:
    lines = [f"Merged {_code(base_name(base))} into this branch as "
             f"`{commit[:8]}`: {merge_message(base, round_)}."]
    if design:
        lines += ["", "Design sources merged drawing by drawing (each drawing "
                  "holds the change of the side that made it):"]
        lines += [f"- {_code(p)}" for p in design]
    if generated:
        lines += ["", "Generated files rebuilt by the declared rebuild command:"]
        lines += [f"- {_code(p)}" for p in generated]
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------
# prepare
# --------------------------------------------------------------------------
def _write(path: str, text: str) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def _answer(args, answer: str, report: Optional[str] = None) -> int:
    if report is not None:
        _write(args.report_out, report)
    _write(args.env_out, f"CONFLICT_PATHS={answer}\n")
    print(f"conflict-paths: {answer}")
    return 0


def _abort(root: str) -> None:
    git("merge", "--abort", cwd=root)


def _in_play(decl: Declaration, sides: Sides, unmerged) -> tuple:
    play = sorted(p for p in sides.changed_on_both() | set(unmerged) if decl.kind(p))
    design = [p for p in play if decl.kind(p) == "design"]
    generated = [p for p in play if decl.kind(p) == "generated"]
    return design, generated


def _design_stops(decl, root, sides, design, unmerged) -> list:
    stops = []
    for path in design:
        if path in unmerged:
            stages = unmerged[path]
            copies = [blob_text(stages.get(s), cwd=root) for s in (1, 2, 3)]
            merged = None
        else:
            copies = [blob_text(b, cwd=root) for b in (
                tree_blobs(sides.base, [path], cwd=root).get(path),
                sides.ours_changed.get(path),
                sides.theirs_changed.get(path))]
            merged = blob_text(staged_blobs([path], cwd=root).get(path), cwd=root)
        stop = assess_design(path, copies, merged, decl.drawings)
        if stop is not None:
            stops.append(stop)
    return stops


def prepare(args) -> int:
    root = toplevel()
    base_sha = resolve(args.base, cwd=root)
    head = resolve("HEAD", cwd=root)
    text = declaration_at(base_sha, cwd=root)
    if text is None:
        return _answer(args, "undeclared")
    try:
        decl = parse_declaration(text)
    except DeclarationError as exc:
        return _answer(args, "stop", declaration_report(head, base_sha, args.base, str(exc)))
    if git_ok("merge-base", "--is-ancestor", base_sha, head, cwd=root):
        return _answer(args, "current")

    if merging(cwd=root):
        # Never adopt a merge `prepare` did not start: committing it would
        # answer `committed` for work this round never merged, and a stop
        # would abort the resolutions staged in it.
        raise GitError("a merge is already in progress; `prepare` starts its own "
                       "merge and will not adopt one — nothing was touched")
    remove_record(root)
    proc = _run_git(["merge", "--no-commit", "--no-ff", base_sha], cwd=root)
    # git exits 1 for a merge it started with conflicts; anything else, or a
    # MERGE_HEAD other than the base, is a merge this round did not start.
    if (proc.returncode not in (0, 1) or not merging(cwd=root)
            or resolve("MERGE_HEAD", cwd=root) != base_sha):
        raise GitError("git merge started no merge: "
                       + (proc.stdout + proc.stderr).decode("utf-8", "replace").strip())
    unmerged = unmerged_stages(cwd=root)
    sides = Sides.read(head, base_sha, cwd=root)
    design, generated = _in_play(decl, sides, unmerged)

    stops = _design_stops(decl, root, sides, design, unmerged)
    if stops:
        _abort(root)
        return _answer(args, "stop", drawings_report(head, base_sha, args.base, stops))

    others = sorted(p for p in unmerged if not decl.kind(p))
    if others:
        paths = _staged_or_absent(design, root)
        paths.update({p: PENDING for p in generated})
        write_record(root, {"parents": [head, base_sha], "base": args.base,
                            "round": args.round, "paths": paths,
                            "agent_paths": others})
        return _answer(args, "partial",
                       partial_report(args.base, args.round, others, generated, design))

    if generated:
        problem = regenerate(decl, root, generated, sides)
        if problem is not None:
            _abort(root)
            return _answer(args, "stop", rebuild_report(
                head, base_sha, args.base, decl, generated, problem))

    write_record(root, {"parents": [head, base_sha], "base": args.base,
                        "round": args.round,
                        "paths": _staged_or_absent(design + generated, root),
                        "agent_paths": []})
    left = unmerged_stages(cwd=root)
    if left:
        raise GitError("paths are still unmerged after the rebuild: "
                       + ", ".join(sorted(left)))
    commit = _run_git(["commit", "-q", "-m", merge_message(args.base, args.round)], cwd=root)
    if commit.returncode != 0:
        raise GitError("git commit failed: "
                       + (commit.stdout + commit.stderr).decode("utf-8", "replace").strip())
    sha = resolve("HEAD", cwd=root)
    return _answer(args, "committed",
                   committed_report(args.base, args.round, sha, design, generated))


# --------------------------------------------------------------------------
# rebuild (the agent's step)
# --------------------------------------------------------------------------
def _holds_marker(data: Optional[bytes]) -> bool:
    if not data:
        return False
    text = data.decode("utf-8", "replace")
    return any(line.startswith(_MARKERS) for line in text.splitlines())


def _limit_words(run: RebuildRun) -> str:
    return f"ran past the {run.limit}-second limit and was stopped"


def rebuild(args) -> int:
    root = toplevel()
    base_sha = resolve(args.base, cwd=root)
    text = declaration_at(base_sha, cwd=root)
    if text is None:
        print(f"conflict-paths: {args.base} declares nothing; nothing to rebuild")
        return 0
    try:
        decl = parse_declaration(text)
    except DeclarationError as exc:
        print(f"conflict-paths: {DECLARATION_PATH} on {args.base} {exc}", file=sys.stderr)
        return 1
    if not merging(cwd=root):
        print("conflict-paths: rebuild refused — no merge is in progress; it runs "
              "only on the merge `prepare` left in progress", file=sys.stderr)
        return 1
    head = resolve("HEAD", cwd=root)
    theirs = resolve("MERGE_HEAD", cwd=root)
    record = read_record(root)
    if record is None or record.get("parents") != [head, theirs]:
        print("conflict-paths: rebuild refused — there is no record of this "
              "merge from `prepare`; it runs only on the merge `prepare` left "
              "in progress", file=sys.stderr)
        return 1
    unmerged = unmerged_stages(cwd=root)
    sides = Sides.read(head, theirs, cwd=root)
    _design, generated = _in_play(decl, sides, unmerged)
    blocked = sorted(p for p in unmerged if p not in generated)
    for path in blocked:
        print(f"conflict-paths: rebuild refused — {path} is still unmerged; "
              "resolve it and stage it with `git add` first", file=sys.stderr)
    if blocked:
        return 1
    agent_paths = [p for p in record.get("agent_paths") or [] if isinstance(p, str)]
    staged = staged_blobs(agent_paths, cwd=root)
    marked = []
    for path in agent_paths:
        target = os.path.join(root, path)
        work = None
        if os.path.isfile(target):
            with open(target, "rb") as fh:
                work = fh.read()
        if _holds_marker(work) or _holds_marker(blob_text(staged.get(path), cwd=root)):
            marked.append(path)
    for path in marked:
        print(f"conflict-paths: rebuild refused — {path} still holds a conflict "
              "marker line (`<<<<<<< ` or `>>>>>>> `); finish resolving it",
              file=sys.stderr)
    if marked:
        return 1
    if not generated:
        print("conflict-paths: no generated file is in play; nothing to rebuild")
        return 0
    problem = regenerate(decl, root, generated, sides)
    if problem is not None:
        what = _rebuild_what(problem)
        print(f"conflict-paths: the declared rebuild command {what}. The merge "
              "is still in progress, with your resolutions in place.",
              file=sys.stderr)
        print(f"conflict-paths: generated files in play: {', '.join(generated)}",
              file=sys.stderr)
        print(f"--- its output, the last {OUTPUT_TAIL_LINES} lines ---", file=sys.stderr)
        print(problem.run.tail() or "(no output)", file=sys.stderr)
        return 1
    record["paths"].update(_staged_or_absent(generated, root))
    write_record(root, record)
    print(f"conflict-paths: rebuilt and staged {', '.join(generated)}")
    return 0


# --------------------------------------------------------------------------
# guard (pre-push)
# --------------------------------------------------------------------------
def _recorded_base(rev: str, root: str) -> Optional[str]:
    """The base commit the caller recorded, or None when it is not a full
    commit id this checkout holds. A branch name is not one."""
    if not _SHA.fullmatch(rev):
        return None
    try:
        return rev if resolve(rev, cwd=root) == rev else None
    except GitError:
        return None


def _pushed_ranges(lines, base: Optional[str]) -> list:
    ranges = []
    for raw in lines:
        parts = raw.split()
        if not parts:
            continue
        if len(parts) != 4 or not _SHA.match(parts[1]) or not _SHA.match(parts[3]):
            raise GitError(f"unreadable pre-push line {raw!r}")
        local, remote = parts[1], parts[3]
        if local == _ZERO:
            continue
        old = remote if remote != _ZERO else base
        ranges.append(f"{old}..{local}" if old else local)
    return ranges


def _new_merges(rng: str, base_sha: str, root: str) -> list:
    """The merge commits in a pushed range that the base does not already have
    (DRE-12797). A branch that takes in a newer base also pushes the merges the
    base holds; no conflict round of this run made them, so none has a record.

    Only the history of the base recorded before the run excuses a merge, so
    every merge made on the pull request's own branch is judged. A base behind
    the real one excuses fewer, and one whose history cannot be read excuses
    none: that read's failure must not reach `guard`, which lets a push it
    cannot read through."""
    merges = git("rev-list", "--merges", rng, cwd=root).split()
    try:
        new = set(git("rev-list", "--merges", rng, "--not", base_sha, cwd=root).split())
    except GitError:
        return merges
    return [m for m in merges if m in new]


def guard_refusals(decl: Declaration, record: Optional[dict], merges, root) -> list:
    refusals = []
    for merge in merges:
        parents = git("rev-list", "--parents", "-n", "1", merge, cwd=root).split()[1:]
        if len(parents) < 2:
            continue
        p1, p2 = parents[0], parents[1]
        sides = Sides.read(p1, p2, cwd=root)
        play = sorted(p for p in sides.changed_on_both() if decl.kind(p))
        if not play:
            continue
        blobs = tree_blobs(merge, play, cwd=root)
        same = record is not None and record.get("parents") == [p1, p2]
        for path in play:
            entry = record["paths"].get(path) if same else None
            if entry is None:
                why = WHY_NO_RECORD
            elif entry == PENDING:
                why = WHY_PENDING
            elif entry != blobs.get(path, ABSENT):
                why = WHY_NOT_RECORDED
            else:
                continue
            refusals.append(f"conflict-paths: guard refused {merge[:8]} — {path}: {why}")
    return refusals


def _replaced_commits(root: str) -> Optional[str]:
    """Why this checkout's history cannot be judged, or None. The pipeline's
    checkouts fetch branches and tags only, so none has a replace ref or a
    graft of its own; one that cannot be checked is refused as well."""
    try:
        other = os.environ.get("GIT_REPLACE_REF_BASE")
        refs = git("for-each-ref", "--format=%(refname)", "refs/replace/",
                   *([other] if other else []), cwd=root).split()
        if refs:
            return (f"replaces commits ({refs[0]}), so its merges cannot be judged. "
                    "Remove every replace ref and run again")
        grafts = os.environ.get("GIT_GRAFT_FILE") or os.path.join(
            root, git("rev-parse", "--git-common-dir", cwd=root), "info", "grafts")
        if os.path.exists(grafts):
            with open(grafts, "rb") as fh:
                if any(row.strip() and not row.startswith(b"#") for row in fh):
                    return (f"replaces commits' parents ({grafts}), so its merges "
                            "cannot be judged. Remove that file and run again")
    except (GitError, OSError) as exc:
        return ("could not be checked for replaced commits "
                f"({' '.join(str(exc).split())}), so its merges cannot be judged. "
                "Fix that and run again")
    return None


def _current_declarations(base: str, root: str) -> list:
    """The declarations on the checkout's copy of the base branch: the ref in
    `$CURRENT_BASE_REF`, or the name given as the base when the caller sets
    none. Its short name is read too, as git reads it. They only add paths to
    judge; no merge is ever excused by that ref. One that is missing or does
    not parse adds nothing."""
    ref = os.environ.get("CURRENT_BASE_REF") or base
    read, texts = set(), []
    for name in dict.fromkeys([ref, ref.removeprefix("refs/remotes/")] if ref else []):
        try:
            now = resolve(name, cwd=root)
            text = None if now in read else declaration_at(now, cwd=root)
            if text is not None:
                parse_declaration(text)
                texts.append(text)
            read.add(now)
        except (GitError, DeclarationError) as exc:
            print(f"conflict-paths: {name} was not used — {exc}", file=sys.stderr)
    if not read:
        print("conflict-paths: judging by the recorded base's declaration alone",
              file=sys.stderr)
    return texts


def _refusals_without_a_base(lines, current: list, root: str) -> list:
    """Every merge in the push, judged. With no base to read the declaration
    from, each merge is held to the ones its parents, the branch's old head and
    the checkout's copy of the base branch carry."""
    record, refusals = read_record(root), []
    for rng in _pushed_ranges(lines, None):
        old = rng.split("..")[:-1]
        for merge in git("rev-list", "--merges", rng, cwd=root).split():
            parents = git("rev-list", "--parents", "-n", "1", merge, cwd=root).split()[1:]
            texts = {declaration_at(rev, cwd=root) for rev in [*parents, *old]}
            texts = {*texts, *current} - {None}
            for text in sorted(texts):
                try:
                    decl = parse_declaration(text)
                except DeclarationError:
                    continue
                refusals += guard_refusals(decl, record, [merge], root)
    return list(dict.fromkeys(refusals))


def guard(args) -> int:
    try:
        lines = sys.stdin.read().splitlines()
        root = toplevel()
        replaced = _replaced_commits(root)
        if replaced:
            print(f"conflict-paths: this checkout {replaced}", file=sys.stderr)
            return 1
        base_sha = _recorded_base(args.base, root)
        current = _current_declarations(args.base, root)
        if base_sha is None:
            print("conflict-paths: no recorded base commit to read; every merge "
                  "is judged", file=sys.stderr)
            refusals = _refusals_without_a_base(lines, current, root)
        else:
            recorded = declaration_at(base_sha, cwd=root)
            decls = []
            for text in dict.fromkeys(t for t in (recorded, *current) if t is not None):
                try:
                    decls.append(parse_declaration(text))
                except DeclarationError as exc:
                    if not current:
                        raise GitError(f"{DECLARATION_PATH} on {args.base} {exc}") from None
            if not decls:
                return 0
            merges = []
            for rng in _pushed_ranges(lines, base_sha):
                merges += _new_merges(rng, base_sha, root)
            record = read_record(root)
            refusals = list(dict.fromkeys(
                line for decl in decls for line in guard_refusals(decl, record, merges, root)))
    except (GitError, OSError, ValueError) as exc:
        print(f"conflict-paths: guard could not read — {exc}; the push is not "
              "held by this guard", file=sys.stderr)
        return 0
    for line in refusals:
        print(line, file=sys.stderr)
    return 1 if refusals else 0


# --------------------------------------------------------------------------
# check
# --------------------------------------------------------------------------
def check(args) -> int:
    if args.repo_root:
        root = os.path.abspath(args.repo_root)
    else:
        try:
            root = toplevel()
        except GitError:
            root = os.getcwd()
    path = os.path.join(root, DECLARATION_PATH)
    if not os.path.isfile(path):
        print(f"conflict-paths: no {DECLARATION_PATH} here; nothing is declared")
        return 0
    with open(path, "rb") as fh:
        text = fh.read()
    try:
        decl = parse_declaration(text)
    except DeclarationError as exc:
        print(f"conflict-paths: {DECLARATION_PATH} {exc}", file=sys.stderr)
        return 1
    print(f"conflict-paths: {DECLARATION_PATH} is valid — "
          f"{len(decl.design_sources)} design-source pattern(s), "
          f"{len(decl.generated)} generated pattern(s)")
    if not args.rebuild:
        return 0
    if not decl.generated:
        print("conflict-paths: no generated files are declared; nothing to rebuild")
        return 0
    try:
        dirty = _z(git_bytes("status", "--porcelain", "-z", cwd=root))
    except GitError as exc:
        print(f"conflict-paths: check --rebuild could not read git status: {exc}",
              file=sys.stderr)
        return 1
    if dirty:
        print("conflict-paths: check --rebuild refuses a working tree that is not "
              "clean; commit or stash these first:", file=sys.stderr)
        for entry in dirty:
            print(f"  {entry}", file=sys.stderr)
        return 1
    tracked = [p for p in _z(git_bytes("ls-files", "-z", cwd=root)) if decl.is_generated(p)]
    for rel in tracked:
        target = os.path.join(root, rel)
        if os.path.lexists(target) and not os.path.isdir(target):
            os.remove(target)
    run = run_rebuild(decl.rebuild or "", root)
    print(f"conflict-paths: rebuild took {math.ceil(run.seconds)}s of the "
          f"{run.limit}s limit")
    left_as_is = "conflict-paths: the working tree is left as the rebuild left it"
    if run.timed_out:
        print(f"conflict-paths: rebuild ran past the {run.limit}s limit",
              file=sys.stderr)
        print(left_as_is, file=sys.stderr)
        return 1
    if run.code != 0:
        print(f"conflict-paths: the rebuild command failed (exit code {run.code}); "
              f"the last {OUTPUT_TAIL_LINES} lines of its output:", file=sys.stderr)
        print(run.tail() or "(no output)", file=sys.stderr)
        print(left_as_is, file=sys.stderr)
        return 1
    after = _z(git_bytes("status", "--porcelain", "-z", "--untracked-files=all", cwd=root))
    if after:
        for entry in after:
            state, rel = entry[:2], entry[3:]
            word = ("is missing afterwards" if "D" in state else
                    "is new, and not committed" if state == "??" else
                    "differs from the committed copy")
            print(f"conflict-paths: rebuild did not write back {rel} — it {word}",
                  file=sys.stderr)
        print(left_as_is, file=sys.stderr)
        return 1
    print("conflict-paths: the rebuild wrote every generated file back byte for byte")
    return 0


# --------------------------------------------------------------------------
# standing
# --------------------------------------------------------------------------
def standing_answer(comments, worker_login, head: str, base_sha: str) -> str:
    """`worker_login` None reads every Bot-typed comment (`--any-bot`): a stop
    posted on the pool-selected token is authored by whichever slot ran the
    round, the DRE-7506 reading (DRE-10638). A person's comment never counts."""
    answer = "no"
    for comment in comments:
        if not isinstance(comment, dict):
            continue
        user = comment.get("user") or {}
        if worker_login is None:
            if user.get("type") != "Bot":
                continue
        elif (user.get("login") or "") != worker_login:
            continue
        body = comment.get("body") or ""
        m = _STOP_RE.match(body.splitlines()[0] if body else "")
        if not m or m.group(1) != head[:8]:
            continue
        cause = m.group(3)
        if cause == "drawings" or m.group(2) == base_sha[:8]:
            answer = f"yes {cause}"
    return answer


def standing(args) -> int:
    import fix_context  # the pipeline's one reader of a slurped comment record
    try:
        with open(args.comments_file, encoding="utf-8") as fh:
            comments = fix_context.flatten_pages(json.load(fh))
    except (OSError, ValueError) as exc:
        print(f"conflict-paths: cannot read the comments: {exc}", file=sys.stderr)
        return 2
    print(standing_answer(comments, args.worker_login, args.head, args.base_sha))
    return 0


# --------------------------------------------------------------------------
def _positive(value: str) -> int:
    n = int(value)
    if n < 1:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return n


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="conflict_paths.py", description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("check", help="validate the declaration in the working tree")
    p.add_argument("--rebuild", action="store_true",
                   help="also prove the rebuild writes every generated file back")
    p.add_argument("--repo-root", default=None)
    p.set_defaults(fn=check)

    p = sub.add_parser("prepare", help="merge the base by the declaration")
    p.add_argument("--base", required=True)
    p.add_argument("--round", required=True, type=_positive)
    p.add_argument("--env-out", required=True)
    p.add_argument("--report-out", required=True)
    p.set_defaults(fn=prepare)

    p = sub.add_parser("rebuild", help="the agent's rebuild on a partial merge")
    p.add_argument("--base", required=True)
    p.set_defaults(fn=rebuild)

    p = sub.add_parser("guard", help="pre-push: refuse an unrecorded declared merge")
    p.add_argument("--base", required=True,
                   help="the base's full commit id, recorded before the run; "
                        "anything else and every merge is judged")
    p.set_defaults(fn=guard)

    p = sub.add_parser("standing", help="does a stop already stand for head and base")
    p.add_argument("--comments-file", required=True)
    who = p.add_mutually_exclusive_group(required=True)
    who.add_argument("--worker-login", help="read only this login's comments")
    who.add_argument("--any-bot", action="store_true",
                     help="read every Bot-typed comment (a pool-posted stop)")
    p.add_argument("--head", required=True)
    p.add_argument("--base-sha", required=True)
    p.set_defaults(fn=standing)

    args = parser.parse_args(argv)
    try:
        return args.fn(args)
    except GitError as exc:
        print(f"conflict-paths: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
