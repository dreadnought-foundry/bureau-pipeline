#!/usr/bin/env python3
"""A conflict round's merged result must pass the repo's declared check (DRE-10809).

THE FAULT (DeltaSolv, 2026-12-14, as the DeltaSolv Program Manager reported).
Two conflict rounds pushed results their own pull requests' checks would have
caught. PR #315's round pushed a tree that does not compile (TypeScript
"Identifier expected", four modules missing). PR #361's round 2 (`3de909c3`)
replaced the last sentence of #361's own SettingsGroup note with `main`'s
instead of keeping both, and #361's own guard test went red. Nothing between
"resolved" and "pushed" ran anything.

THE RULE. A product repo may name one quick check in
`.github/bureau/conflict-round-check.json` (`DECLARATION_PATH`): a typecheck,
a build, or the tests that cover the files both sides changed. `check` reads
that file from the BASE commit's tree, never the branch's, and runs its
`command` on each commit a conflict-round push would put on the remote. A
failure refuses the push and writes the refusal record DRE-10750's
`conflict_push_guard.py line` composes the Report's line from, unchanged.

  * No declaration on the base: exit 0, run nothing, write nothing.
  * A declaration that cannot be used refuses (`declared-check-unreadable`).
  * The remembered verdict (`.git/bureau-conflict-check.json`, keyed by tree
    and command) is read first. A `pass` is final for both callers. A `fail`
    or `limit` is reused only with `--commit` (the `Push rescue` step); the
    hook runs the command again, so a failure the runner's environment caused
    clears once the agent fixes the environment.
  * The hook refuses a pushed commit that is not `HEAD`, or a working tree
    whose tracked files differ from `HEAD` (`declared-check-not-checked-out`).
    With `--commit` the script checks the commit out itself and puts `HEAD`,
    the branch and any tracked edits back afterwards.
  * The command runs with `bash -c` at the repo root under
    `CHECK_LIMIT_SECONDS`, with `CONFLICT_ROUND_FILES` and
    `CONFLICT_ROUND_START` set. At the limit its whole process group is
    stopped and the run counts as failed (`limit`).

A pass leaves the refusal file alone: DRE-10750's guard runs first in both
callers and removes it when it allows a push.

`validate` checks the working tree's declaration, and with `--run` runs it.
It never reads or writes the remembered verdicts. The full contract is
`docs/conflict-round-check.md`.

    conflict_round_check.py check --start SHA --base-commit SHA --base-ref NAME
                                  --refusal-file F [--commit REV]
    conflict_round_check.py validate [--repo-root DIR] [--run] [--files PATH]
                                     [--start REV]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import signal
import subprocess  # nosec B404 — git with argv lists; the declared command by design
import sys
import tempfile
import time
from typing import Optional

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import conflict_push_guard  # noqa: E402

#: The declaration, read from the base commit's tree by `check` and from the
#: working tree by `validate`.
DECLARATION_PATH = ".github/bureau/conflict-round-check.json"

#: The check's limit. The hook runs inside the agent's own `git push`, which
#: its Bash tool stops at 600 seconds; the merge guard, the merged-pull-request
#: read and the network push need the rest.
CHECK_LIMIT_SECONDS = 420

#: The remembered verdicts, under the git directory
#: (`git rev-parse --git-path bureau-conflict-check.json`).
VERDICTS_NAME = "bureau-conflict-check.json"

RULE_CHECK = "declared-check"
RULE_LIMIT = "declared-check-limit"
RULE_UNREADABLE = "declared-check-unreadable"
RULE_NOT_CHECKED_OUT = "declared-check-not-checked-out"

NOT_HEAD = "the pushed commit is not HEAD"
TRACKED_DIFFER = "tracked files differ from HEAD"

STASH_MESSAGE = "bureau-conflict-round-check"
TAIL_LINES = 20
FIRST_LINE_MAX = 200

_KEYS = {"command", "note"}
_ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_])")
_FAILING = re.compile(r"(?i)\b(error|errors|fail|failed|failure)\b")


# --------------------------------------------------------------------------
# the first failing line
# --------------------------------------------------------------------------
def clean_line(text: str) -> str:
    """The cleaning every `first_line` gets: ANSI stripped, whitespace
    collapsed, backticks made `'`, cut to 200 characters."""
    text = _ANSI.sub("", str(text))
    text = " ".join(text.split()).replace("`", "'")
    return text[:FIRST_LINE_MAX]


def first_failing_line(output: str, returncode: int) -> str:
    """The first line naming an error or a failure; else the last non-empty
    line; else `exited <n> with no output`. Cleaned by `clean_line`."""
    lines = [_ANSI.sub("", ln) for ln in (output or "").splitlines()]
    for line in lines:
        if _FAILING.search(line) and line.strip():
            return clean_line(line)
    for line in reversed(lines):
        if line.strip():
            return clean_line(line)
    return clean_line(f"exited {returncode} with no output")


def limit_line() -> str:
    return f"ran past the {CHECK_LIMIT_SECONDS}s limit"


# --------------------------------------------------------------------------
# the declaration
# --------------------------------------------------------------------------
def parse_declaration(text: str) -> "tuple[Optional[str], str]":
    """(command, "") for a usable declaration; (None, the first thing wrong)."""
    try:
        data = json.loads(text)
    except ValueError as exc:
        return None, f"{DECLARATION_PATH} is not JSON ({exc.msg} at line {exc.lineno})"
    if not isinstance(data, dict):
        return None, f"{DECLARATION_PATH} is not one JSON object"
    unknown = sorted(set(data) - _KEYS)
    if unknown:
        return None, (f"{DECLARATION_PATH} has unknown key {unknown[0]!r}; "
                      "only 'command' and 'note' are allowed")
    if "command" not in data:
        return None, f"{DECLARATION_PATH} has no 'command'"
    command = data["command"]
    if not isinstance(command, str) or not command.strip():
        return None, f"{DECLARATION_PATH} has an empty or non-string 'command'"
    if "note" in data and not isinstance(data["note"], str):
        return None, f"{DECLARATION_PATH} has a 'note' that is not a string"
    return command, ""


# --------------------------------------------------------------------------
# git
# --------------------------------------------------------------------------
def _git(root: str, *args: str) -> "tuple[int, str, str]":
    done = subprocess.run(["git", "-C", root, *args],  # nosec B603 B607
                          capture_output=True, text=True)
    return done.returncode, done.stdout, done.stderr


def _git_error(stderr: str, stdout: str = "", fallback: str = "git failed") -> str:
    for text in (stderr, stdout):
        for line in (text or "").splitlines():
            if line.strip():
                return clean_line(line)
    return clean_line(fallback)


def _toplevel(start_dir: str) -> str:
    code, out, _ = _git(start_dir, "rev-parse", "--show-toplevel")
    return out.strip() if code == 0 and out.strip() else os.path.abspath(start_dir)


def _sha(root: str, rev: str) -> str:
    code, out, _ = _git(root, "rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}")
    return out.strip() if code == 0 else ""


def _tracked_dirty(root: str) -> "Optional[bool]":
    code, out, _ = _git(root, "status", "--porcelain", "--untracked-files=no")
    if code != 0:
        return None
    return bool(out.strip())


def declaration_on(root: str, base_commit: str) -> "tuple[str, Optional[str], str]":
    """("absent"|"ok"|"bad", command, problem) for the base commit's tree."""
    if not _sha(root, base_commit):
        return "bad", None, f"the base commit {base_commit[:12]} cannot be read"
    code, out, err = _git(root, "ls-tree", "--name-only", base_commit, "--",
                          DECLARATION_PATH)
    if code != 0:
        return "bad", None, _git_error(err, fallback="the base tree cannot be read")
    if not out.strip():
        return "absent", None, ""
    code, out, err = _git(root, "show", f"{base_commit}:{DECLARATION_PATH}")
    if code != 0:
        return "bad", None, _git_error(err, fallback=f"{DECLARATION_PATH} cannot be read")
    command, problem = parse_declaration(out)
    if command is None:
        return "bad", None, problem
    return "ok", command, ""


def both_sides_changed(root: str, start: str, base_commit: str) -> "list[str]":
    """The paths changed since the merge base on both the start and the base."""
    code, out, _ = _git(root, "merge-base", start, base_commit)
    base = out.strip()
    if code != 0 or not base:
        return []
    sides = []
    for tip in (start, base_commit):
        code, out, _ = _git(root, "diff", "--name-only", base, tip)
        if code != 0:
            return []
        sides.append({ln for ln in out.splitlines() if ln.strip()})
    return sorted(sides[0] & sides[1])


# --------------------------------------------------------------------------
# remembered verdicts
# --------------------------------------------------------------------------
def verdicts_path(root: str) -> str:
    code, out, _ = _git(root, "rev-parse", "--git-path", VERDICTS_NAME)
    path = out.strip() if code == 0 and out.strip() else os.path.join(".git", VERDICTS_NAME)
    return path if os.path.isabs(path) else os.path.join(root, path)


def load_verdicts(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_verdicts(path: str, verdicts: dict) -> None:
    tmp = f"{path}.tmp-{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(verdicts, fh, indent=1, sort_keys=True)
        fh.write("\n")
    os.replace(tmp, path)


def remembered(verdicts: dict, tree: str, command: str) -> Optional[dict]:
    """The last verdict for this tree and command, or None."""
    entry = (verdicts.get(tree) or {}).get(command) if isinstance(verdicts.get(tree), dict) else None
    if not isinstance(entry, dict) or entry.get("verdict") not in ("pass", "fail", "limit"):
        return None
    return entry


def remember(verdicts: dict, tree: str, command: str, verdict: str,
             exit_code: int, first_line: str, seconds: int) -> None:
    """This run's verdict replaces the remembered one for its tree and command."""
    if not isinstance(verdicts.get(tree), dict):
        verdicts[tree] = {}
    verdicts[tree][command] = {"verdict": verdict, "exit": exit_code,
                               "first_line": first_line, "seconds": seconds}


# --------------------------------------------------------------------------
# running the command
# --------------------------------------------------------------------------
class Run:
    def __init__(self, verdict: str, exit_code: int, output: str, seconds: int):
        self.verdict = verdict          # "pass" | "fail" | "limit"
        self.exit_code = exit_code
        self.output = output
        self.seconds = seconds

    @property
    def first_line(self) -> str:
        if self.verdict == "limit":
            return limit_line()
        if self.verdict == "fail":
            return first_failing_line(self.output, self.exit_code)
        return ""


def run_command(root: str, command: str, files_path: str, start_sha: str) -> Run:
    """`bash -c command` at the repo root under the limit, in its own process
    group, which is stopped whole at the limit."""
    env = dict(os.environ)
    env["CONFLICT_ROUND_FILES"] = files_path
    env["CONFLICT_ROUND_START"] = start_sha
    limit = CHECK_LIMIT_SECONDS
    began = time.monotonic()
    with tempfile.TemporaryFile(mode="w+b") as out:
        proc = subprocess.Popen(["bash", "-c", command], cwd=root, env=env,  # nosec B603 B607
                                stdin=subprocess.DEVNULL, stdout=out,
                                stderr=subprocess.STDOUT, start_new_session=True)
        stopped = False
        try:
            proc.wait(timeout=limit)
        except subprocess.TimeoutExpired:
            stopped = True
        # Stop whatever the command left behind in its group, too.
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        proc.wait()
        seconds = int(round(time.monotonic() - began))
        out.seek(0)
        output = out.read().decode("utf-8", errors="replace")
    if stopped:
        return Run("limit", -1, output, limit)
    return Run("pass" if proc.returncode == 0 else "fail", proc.returncode,
               output, seconds)


def _files_file(paths: "list[str]") -> str:
    fd, path = tempfile.mkstemp(prefix="conflict-round-files-", suffix=".txt")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write("".join(f"{p}\n" for p in paths))
    return path


# --------------------------------------------------------------------------
# refusals
# --------------------------------------------------------------------------
def reason_for(rule: str, first_line: str, base_ref: str = "", exit_code: int = 0) -> str:
    """The contract's fixed `reason` for each rule."""
    if rule == RULE_CHECK:
        return (f"fails this repo's declared check (exit {exit_code}) — first "
                f"failing line: `{first_line}`")
    if rule == RULE_LIMIT:
        return (f"ran this repo's declared check past the {CHECK_LIMIT_SECONDS}s "
                f"limit — first failing line: `{first_line}`")
    if rule == RULE_UNREADABLE:
        return (f"was not checked, because `{DECLARATION_PATH}` on `{base_ref}` "
                f"cannot be used — first failing line: `{first_line}`")
    return ("was not checked, because it could not be checked out with every "
            f"tracked file committed — first failing line: `{first_line}`")


def refusal_record(commit: str, rule: str, first_line: str, base_ref: str,
                   start: str, seconds: int = 0, exit_code: int = 0) -> dict:
    first_line = clean_line(first_line)
    return {"commit": commit, "rule": rule,
            "reason": reason_for(rule, first_line, base_ref, exit_code),
            "ordinary": [], "base_ref": base_ref, "start": start,
            "first_line": first_line, "seconds": int(seconds)}


def _write(path: str, record: dict) -> None:
    if path:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(record, fh)
            fh.write("\n")


_HEADER = ("This refusal is the pipeline's own guard on a conflict round "
           "(DRE-10809), not GitHub: nothing was sent.\n")

_PUSH_RULES = ("Push with the Bash tool's timeout: 600000. Never push with "
               "--no-verify or by disabling hooks. If the check cannot be made "
               "to pass, push nothing.\n")


def _explain_failure(record: dict, command: str, run: "Optional[Run]",
                     exit_code: int) -> str:
    lines = [f"conflict_round_check: REFUSED — commit {record['commit'][:8]} "
             f"{record['reason']}.\n", _HEADER,
             f"Command: {command}\n"]
    if record["rule"] == RULE_LIMIT:
        lines.append(f"Stopped at the {CHECK_LIMIT_SECONDS}s limit, with every "
                     "process it started.\n")
    else:
        lines.append(f"Exit code: {exit_code}\n")
    lines.append(f"First failing line: {record['first_line']}\n")
    if run is None:
        lines.append("Output: this verdict and its first failing line are "
                     "from the earlier run of this check on the same tree; "
                     "the command was not run again.\n")
    else:
        tail = run.output.rstrip("\n").splitlines()[-TAIL_LINES:]
        lines.append(f"Last {TAIL_LINES} lines of output:\n")
        lines.extend(f"  {ln}\n" for ln in tail)
    lines.append(
        "To fix it: fix the resolution, stage it (git add), and amend the "
        "merge commit with git commit --amend --no-edit. Never add an ordinary "
        "commit on top: the pipeline's merge guard (DRE-10750) refuses one in "
        "a conflict round.\n"
        "If the failure comes from the runner rather than the resolution (for "
        "example a module that is not installed), fix that and push the same "
        "commit again: the hook runs the check again.\n")
    lines.append(_PUSH_RULES)
    return "".join(lines)


def _explain_unrun(record: dict, hook: bool) -> str:
    head = (f"conflict_round_check: REFUSED — commit {record['commit'][:8] or 'unknown'} "
            f"{record['reason']}.\n{_HEADER}")
    if record["rule"] == RULE_UNREADABLE:
        todo = (f"The declaration is read from `{record['base_ref']}`, never from "
                "this branch, so nothing in this round can repair it: push "
                "nothing, and say in your summary that the repo's "
                f"{DECLARATION_PATH} needs fixing on `{record['base_ref']}`.\n")
    elif hook:
        todo = ("The declared check runs on the working tree, so it must hold "
                "exactly the commit you push: check that commit out (or push "
                "HEAD), and fold any tracked edit into the merge commit with "
                "git add and git commit --amend --no-edit, then push again.\n")
    else:
        todo = ("The pipeline could not check the commit out to run the "
                "declared check; nothing was pushed.\n")
    return head + todo + _PUSH_RULES


# --------------------------------------------------------------------------
# check
# --------------------------------------------------------------------------
class _Refused(Exception):
    def __init__(self, first_line: str):
        super().__init__(first_line)
        self.first_line = first_line


def _run_checked_out(root: str, commit: str, command: str, files_path: str,
                     start_sha: str) -> Run:
    """--commit: check the commit out, run, and put HEAD and tracked edits back.
    Raises _Refused with git's first error line when a git command fails."""
    code, out, err = _git(root, "rev-parse", "--verify", "HEAD")
    if code != 0:
        raise _Refused(_git_error(err, out, "HEAD cannot be read"))
    was_sha = out.strip()
    code, out, _ = _git(root, "symbolic-ref", "--quiet", "--short", "HEAD")
    was_branch = out.strip() if code == 0 else ""
    dirty = _tracked_dirty(root)
    if dirty is None:
        raise _Refused("git status failed")
    stashed = False
    if dirty:
        code, out, err = _git(root, "stash", "push", "--quiet", "--message", STASH_MESSAGE)
        if code != 0:
            raise _Refused(_git_error(err, out, "git stash push failed"))
        stashed = True
    run = None
    failure = ""
    code, out, err = _git(root, "checkout", "--quiet", "--detach", commit)
    if code != 0:
        failure = _git_error(err, out, "git checkout failed")
    else:
        run = run_command(root, command, files_path, start_sha)
    back = ([was_branch] if was_branch else ["--detach", was_sha])
    code, out, err = _git(root, "checkout", "--quiet", *back)
    if code != 0 and not failure:
        failure = _git_error(err, out, "git checkout failed")
    if stashed and code == 0:
        code, out, err = _git(root, "stash", "pop", "--quiet")
        if code != 0 and not failure:
            failure = _git_error(err, out, "git stash pop failed")
    if failure:
        raise _Refused(failure)
    return run


def _cmd_check(args, stdin=None) -> int:
    root = _toplevel(os.getcwd())
    state, command, problem = declaration_on(root, args.base_commit)
    if state == "absent":
        return 0

    hook = not args.commit
    if hook:
        commits = conflict_push_guard.pushed_commits((stdin or sys.stdin).read().splitlines())
        if commits is None:
            # DRE-10750's guard runs first and refuses this push itself.
            sys.stderr.write("conflict_round_check: REFUSED — the pre-push lines "
                             "could not be read.\n" + _HEADER + _PUSH_RULES)
            return 1
    else:
        sha = _sha(root, args.commit)
        if not sha:
            code, out, err = _git(root, "rev-parse", "--verify", f"{args.commit}^{{commit}}")
            record = refusal_record(args.commit, RULE_NOT_CHECKED_OUT,
                                    _git_error(err, out, "the commit cannot be read"),
                                    args.base_ref, args.start)
            _write(args.refusal_file, record)
            sys.stderr.write(_explain_unrun(record, hook))
            return 1
        commits = [sha]
    commits = [c for c in commits if c != args.start]
    if not commits:
        return 0

    if state == "bad":
        record = refusal_record(commits[0], RULE_UNREADABLE, problem,
                                args.base_ref, args.start)
        _write(args.refusal_file, record)
        sys.stderr.write(_explain_unrun(record, hook))
        return 1

    vpath = verdicts_path(root)
    start_sha = _sha(root, args.start) or args.start
    for commit in commits:
        code, out, err = _git(root, "rev-parse", "--verify", f"{commit}^{{tree}}")
        if code != 0:
            record = refusal_record(commit, RULE_NOT_CHECKED_OUT,
                                    _git_error(err, out, "the commit cannot be read"),
                                    args.base_ref, args.start)
            _write(args.refusal_file, record)
            sys.stderr.write(_explain_unrun(record, hook))
            return 1
        tree = out.strip()

        # 4. The remembered verdict comes first, before the working tree.
        verdicts = load_verdicts(vpath)
        known = remembered(verdicts, tree, command)
        if known and known["verdict"] == "pass":
            continue
        if known and not hook:
            rule = RULE_LIMIT if known["verdict"] == "limit" else RULE_CHECK
            exit_code = int(known.get("exit") or 0)
            record = refusal_record(commit, rule, str(known.get("first_line") or ""),
                                    args.base_ref, args.start,
                                    int(known.get("seconds") or 0), exit_code)
            _write(args.refusal_file, record)
            sys.stderr.write(_explain_failure(record, command, None, exit_code))
            return 1

        # 5. The command runs on the working tree.
        if hook:
            head = _sha(root, "HEAD")
            dirty = _tracked_dirty(root)
            why = (NOT_HEAD if head != commit else
                   TRACKED_DIFFER if dirty is not False else "")
            if why:
                record = refusal_record(commit, RULE_NOT_CHECKED_OUT, why,
                                        args.base_ref, args.start)
                _write(args.refusal_file, record)
                sys.stderr.write(_explain_unrun(record, hook))
                return 1

        files_path = _files_file(both_sides_changed(root, args.start, args.base_commit))
        try:
            if hook:
                run = run_command(root, command, files_path, start_sha)
            else:
                try:
                    run = _run_checked_out(root, commit, command, files_path, start_sha)
                except _Refused as refused:
                    record = refusal_record(commit, RULE_NOT_CHECKED_OUT,
                                            refused.first_line, args.base_ref, args.start)
                    _write(args.refusal_file, record)
                    sys.stderr.write(_explain_unrun(record, hook))
                    return 1
        finally:
            os.remove(files_path)

        # 7. Every verdict reached by running the command is remembered.
        verdicts = load_verdicts(vpath)
        remember(verdicts, tree, command, run.verdict, run.exit_code,
                 run.first_line, run.seconds)
        save_verdicts(vpath, verdicts)

        if run.verdict != "pass":
            rule = RULE_LIMIT if run.verdict == "limit" else RULE_CHECK
            record = refusal_record(commit, rule, run.first_line, args.base_ref,
                                    args.start, run.seconds, run.exit_code)
            _write(args.refusal_file, record)
            sys.stderr.write(_explain_failure(record, command, run, run.exit_code))
            return 1
    # 9. Pass: the refusal file is left alone.
    return 0


# --------------------------------------------------------------------------
# validate
# --------------------------------------------------------------------------
def _cmd_validate(args) -> int:
    root = os.path.abspath(args.repo_root) if args.repo_root else _toplevel(os.getcwd())
    path = os.path.join(root, DECLARATION_PATH)
    if not os.path.exists(path):
        print(f"conflict-round-check: no {DECLARATION_PATH}; conflict rounds run "
              "no declared check")
        return 0
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
    except OSError as exc:
        print(f"conflict-round-check: {DECLARATION_PATH} cannot be read: {exc}")
        return 1
    command, problem = parse_declaration(text)
    if command is None:
        print(f"conflict-round-check: invalid — {problem}")
        return 1
    if not args.run:
        print(f"conflict-round-check: {DECLARATION_PATH} is valid")
        return 0

    dirty = _tracked_dirty(root)
    if dirty is not False:
        print(f"conflict-round-check: not run — {TRACKED_DIFFER}; commit or "
              "stash them first")
        return 1
    start_rev = args.start or "HEAD"
    start_sha = _sha(root, start_rev)
    if not start_sha:
        print(f"conflict-round-check: not run — {start_rev!r} is not a commit")
        return 1
    own_files = not args.files
    files_path = _files_file([]) if own_files else os.path.abspath(args.files)
    try:
        run = run_command(root, command, files_path, start_sha)
    finally:
        if own_files:
            os.remove(files_path)
    print(f"conflict-round-check: check took {run.seconds}s of the "
          f"{CHECK_LIMIT_SECONDS}s limit")
    if run.verdict == "limit":
        print(f"conflict-round-check: check {limit_line()}")
        return 1
    if run.verdict == "fail":
        print(f"conflict-round-check: check failed — first failing line: {run.first_line}")
        return 1
    return 0


def main(argv=None, stdin=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    check = sub.add_parser("check", help="may this conflict-round push go, by the "
                                         "repo's declared check?")
    check.add_argument("--start", required=True)
    check.add_argument("--base-commit", required=True)
    check.add_argument("--base-ref", required=True)
    check.add_argument("--refusal-file", required=True)
    check.add_argument("--commit", default="",
                       help="judge this one commit instead of pre-push stdin")
    validate = sub.add_parser("validate", help="check the working tree's declaration")
    validate.add_argument("--repo-root", default="")
    validate.add_argument("--run", action="store_true",
                          help="also run the command under the limit")
    validate.add_argument("--files", default="",
                          help="the file CONFLICT_ROUND_FILES names (default: empty)")
    validate.add_argument("--start", default="",
                          help="the rev CONFLICT_ROUND_START names (default: HEAD)")
    args = parser.parse_args(argv)
    if args.cmd == "check":
        return _cmd_check(args, stdin)
    return _cmd_validate(args)


if __name__ == "__main__":
    sys.exit(main())
