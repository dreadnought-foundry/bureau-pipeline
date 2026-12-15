#!/usr/bin/env python3
"""A conflict round pushes its resolution only as a real merge with its base (DRE-10750).

THE FAULT (DeltaSolv PR #303, read from the commits on 2026-12-14). The fix
agent's conflict round 3 pushed `8df0b8a2`, "merge: resolve conflicts with main
(round 3)", by `claude[bot]`: one parent, 40 files, not a merge. The required
check `TDD commit discipline` skips merge commits and read that ordinary
commit as code with no test before it. That check is in the registry only a
history rewrite clears (`unfixable_checks.py`), so the pull request was left
red with no automated way back. Round 4's real merge, `51a22057`, could not
help: `8df0b8a2` was still on the branch's own line of history. Nobody knows
how the agent made a one-parent commit under a merge message; an aborted
merge followed by a plain commit of the resolved files would do it.

THE RULE reads what the pushed commit holds, never what its message says. In
a conflict round a push of commit P is allowed only when both hold:

  * the base branch's head recorded when the round started is part of P
    (`git merge-base --is-ancestor <base> P`), and
  * the branch's own line from the round's starting head to P holds merge
    commits only (`git rev-list --first-parent --no-merges <start>..P` is
    empty). The base's own commits arrive through a merge's second parent, so
    they are not on that line; an ordinary commit below a real merge is.

A push of the starting head itself delivers nothing and is allowed.

WHERE IT RUNS. `check` reads git's pre-push lines on stdin — the hook the
`Refuse a push onto a merged pull request` step of agent-fix.yml writes runs it
before `stranded_fix.py guard`, in conflict mode only — or judges one
`--commit`, which is how the `Push rescue` step asks the same question before
it delivers. It is local git only, with no network read, so it never fails
open: anything it cannot read is refused. A refusal exits 1, says on stderr
that this is the pipeline's guard and not GitHub, what to do, and that pushing
past it with `--no-verify` is forbidden, and writes the refused commit and the
reason to `--refusal-file` as JSON. An allowed push that delivers a commit
other than the round's start removes that file, so it only ever holds the
round's latest word: a refusal the agent then redid is gone, and a refusal
after a push that landed is the one recorded.

`line` composes the one line the Report posts on the pull request for a
refused round, from that file. Given `--head`, the pull request's head now,
it composes nothing when the refused commit is part of that head: the refusal
no longer stands. `--round` must be a positive integer, or nothing is
composed, so a line `is_refusal_line` cannot count is never posted. The line is worded so nothing that counts
rounds or reads the fix-or-conflict mode reads it: it carries neither
`🔀 Conflict resolution` nor `pushed — CI and critic review re-running`.
`fix_budget.decide` counts these lines on their own (`is_refusal_line`) and
holds the conflict loop at `REFUSAL_LIMIT` of them.

    conflict_push_guard.py check --start SHA --base-commit SHA --base-ref NAME
                                 --refusal-file F [--commit REV]
    conflict_push_guard.py line --refusal-file F --round N [--head SHA]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess  # nosec B404 — git only, argv lists, never a shell
import sys
from typing import Callable, Optional

#: The file the hook and the `Push rescue` step write under RUNNER_TEMP, and
#: the Report reads.
REFUSAL_FILE_NAME = "conflict-push-refused.json"

#: Two refused rounds on one pull request stop the conflict loop for a person.
REFUSAL_LIMIT = 2

#: The opening of the Report's line, read back by `is_refusal_line`.
_LINE_RE = re.compile(r"^⛔ Conflict round \d+ refused: ")

_ZERO = "0" * 40
_SHA = re.compile(r"^[0-9a-f]{40}$")

RULE_ORDINARY = "ordinary-commit"
RULE_NO_BASE = "base-missing"
RULE_BELOW = "ordinary-commit-below"
RULE_UNREADABLE = "unreadable"

Git = Callable[..., "tuple[int, str]"]


def _git(*args: str) -> "tuple[int, str]":
    done = subprocess.run(["git", *args], capture_output=True, text=True)  # nosec B603 B607
    return done.returncode, done.stdout


class Refusal:
    def __init__(self, commit: str, rule: str, reason: str, ordinary=()):
        self.commit = commit
        self.rule = rule
        self.reason = reason
        self.ordinary = list(ordinary)

    def record(self, base_ref: str, start: str) -> dict:
        return {"commit": self.commit, "rule": self.rule, "reason": self.reason,
                "ordinary": self.ordinary, "base_ref": base_ref, "start": start}


def judge(start: str, base_commit: str, pushed: str, base_ref: str,
          git: Git = _git) -> Optional[Refusal]:
    """None when `pushed` may go; otherwise why not. Pure over `git`."""
    if pushed == start:
        return None
    code, out = git("rev-list", "--parents", "-n", "1", pushed)
    if code != 0 or not out.split():
        return Refusal(pushed, RULE_UNREADABLE,
                       "could not be read by the pipeline's guard")
    if len(out.split()) == 2:
        return Refusal(pushed, RULE_ORDINARY,
                       f"is an ordinary commit, not a merge with `{base_ref}`")
    code, _ = git("merge-base", "--is-ancestor", base_commit, pushed)
    if code == 1:
        return Refusal(pushed, RULE_NO_BASE,
                       f"is a merge that does not hold `{base_ref}`'s head, so "
                       f"it is not a merge with `{base_ref}`")
    if code != 0:
        return Refusal(pushed, RULE_UNREADABLE,
                       f"could not be compared with `{base_ref}` by the "
                       "pipeline's guard")
    code, out = git("rev-list", "--first-parent", "--no-merges",
                    f"{start}..{pushed}")
    if code != 0:
        return Refusal(pushed, RULE_UNREADABLE,
                       "could not be read back to the round's start by the "
                       "pipeline's guard")
    ordinary = out.split()
    if ordinary:
        named = ", ".join(f"`{sha[:8]}`" for sha in reversed(ordinary))
        return Refusal(pushed, RULE_BELOW,
                       f"is a merge with `{base_ref}` on top of ordinary "
                       f"commit {named}, not only merges with `{base_ref}`",
                       ordinary=list(reversed(ordinary)))
    return None


def pushed_commits(lines) -> "list[str] | None":
    """The commits a pre-push hook's stdin would put on the remote; None when
    a line cannot be read. A deletion pushes nothing."""
    out = []
    for raw in lines:
        parts = raw.split()
        if not parts:
            continue
        if len(parts) != 4 or not _SHA.match(parts[1]):
            return None
        if parts[1] != _ZERO:
            out.append(parts[1])
    return out


def _explain(refusal: Refusal, start: str, base_ref: str) -> str:
    return (
        f"conflict_push_guard: REFUSED — commit {refusal.commit[:8]} "
        f"{refusal.reason}.\n"
        "This refusal is the pipeline's own guard on a conflict round "
        "(DRE-10750), not GitHub: nothing was sent. A conflict round pushes "
        "only a real merge with its base, because an ordinary commit here "
        "fails the TDD commit-order check for good.\n"
        f"To fix it: git reset --hard {start} (the head this round started "
        f"from), then git fetch origin && git merge origin/{base_ref}, resolve "
        "the conflicts, commit the merge, and push again.\n"
        "Do not retry with git push --no-verify or by disabling hooks: the "
        "commit would land and break a required check that no later commit "
        "can clear. Redo the resolution as a merge instead.\n"
    )


def _clear(path: str) -> None:
    if path:
        try:
            os.remove(path)
        except FileNotFoundError:
            pass


def _write(path: str, record: dict) -> None:
    if path:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(record, fh)
            fh.write("\n")


def _cmd_check(args, git: Git = _git, stdin=None) -> int:
    if args.commit:
        code, out = git("rev-parse", "--verify", f"{args.commit}^{{commit}}")
        commits = [out.strip()] if code == 0 and out.strip() else None
        if commits is None:
            refusal = Refusal(args.commit, RULE_UNREADABLE,
                              "could not be read by the pipeline's guard")
            _write(args.refusal_file, refusal.record(args.base_ref, args.start))
            sys.stderr.write(_explain(refusal, args.start, args.base_ref))
            return 1
    else:
        commits = pushed_commits((stdin or sys.stdin).read().splitlines())
        if commits is None:
            refusal = Refusal("", RULE_UNREADABLE,
                              "was named in a push the pipeline's guard could "
                              "not read")
            _write(args.refusal_file, refusal.record(args.base_ref, args.start))
            sys.stderr.write(_explain(refusal, args.start, args.base_ref))
            return 1
    for commit in commits:
        refusal = judge(args.start, args.base_commit, commit, args.base_ref, git)
        if refusal is not None:
            _write(args.refusal_file, refusal.record(args.base_ref, args.start))
            sys.stderr.write(_explain(refusal, args.start, args.base_ref))
            return 1
    # Allowed. A push that delivers something supersedes any earlier
    # refusal this round; a push of the start delivers nothing and keeps it.
    if any(commit != args.start for commit in commits):
        _clear(args.refusal_file)
    return 0


def compose_line(record: dict, round_number) -> str:
    """The Report's one line for a refused round."""
    commit = str(record.get("commit") or "")[:8] or "unknown"
    reason = str(record.get("reason") or "is not a merge with its base")
    return (f"⛔ Conflict round {round_number} refused: commit `{commit}` "
            f"{reason}, so it was not pushed.")


def is_refusal_line(body: str) -> bool:
    """True for a comment whose first line is the Report's refusal line."""
    first = next((ln.strip() for ln in (body or "").splitlines() if ln.strip()), "")
    return bool(_LINE_RE.match(first))


def _stands(record: dict, head: str, git: Git = _git) -> bool:
    """False only when git says the refused commit is part of `head`."""
    commit = str(record.get("commit") or "")
    if not head or not commit:
        return True
    code, _ = git("merge-base", "--is-ancestor", commit, head)
    return code != 0


def _cmd_line(args, git: Git = _git) -> int:
    if not re.fullmatch(r"[1-9][0-9]*", args.round or ""):
        sys.stderr.write(f"conflict_push_guard: round {args.round!r} is not a "
                         "positive integer; composing no line\n")
        return 1
    try:
        with open(args.refusal_file, encoding="utf-8") as fh:
            record = json.load(fh)
    except (OSError, ValueError):
        return 1
    if not isinstance(record, dict):
        return 1
    if not _stands(record, args.head, git):
        return 1
    print(compose_line(record, args.round))
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    check = sub.add_parser("check", help="may this conflict-round push go?")
    check.add_argument("--start", required=True)
    check.add_argument("--base-commit", required=True)
    check.add_argument("--base-ref", required=True)
    check.add_argument("--refusal-file", required=True)
    check.add_argument("--commit", default="",
                       help="judge this one commit instead of pre-push stdin")
    line = sub.add_parser("line", help="the Report's line for a refused round")
    line.add_argument("--refusal-file", required=True)
    line.add_argument("--round", required=True)
    line.add_argument("--head", default="",
                      help="the pull request's head; no line when it holds "
                           "the refused commit")
    args = parser.parse_args(argv)
    if args.cmd == "check":
        return _cmd_check(args)
    return _cmd_line(args)


if __name__ == "__main__":
    sys.exit(main())
