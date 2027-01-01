#!/usr/bin/env python3
"""The fix agent is handed the head's red checks when its run starts (DRE-9750).

Origin (bureau-pipeline #1617, DRE-9556, head `ff064f31`, 2026-12-07 PT).
`scripts unit tests (part 2)` failed at 9:00 AM and the sweep sent the fix
agent. The fix run read the head's check runs at 9:04 — the read that writes
`inherited-checks.md` — and counted two failed checks. Then its prompt told the
agent to look again, live, with `gh pr checks`. The medic's re-run of the
failed jobs had started at 9:05:10, so the look listed no failed check, the
agent wrote "Nothing to fix … no CI check has failed", and the quiet line it
left kept the fix agent away while the re-run failed the same way at 9:25.

So the fix job writes what it already read into `.bureau-pipeline/red-checks.md`
before the agent starts: one entry per failed check, with the failing test ids
that check's job log names. It adds no rule of its own:

  * "failed" is `unfixable_checks.FAILED_CONCLUSIONS`, the fix loop's one
    meaning of it, read through `unfixable_checks._check_runs`, the reader of
    every shape `gh api` emits for check runs;
  * the test ids are `canceled_check.failed_tests` of the job log, the reader
    the sweep already uses on pull request heads (DRE-7018), and the log is
    read as the sweep reads it — `gh api --allow-escape-sequences` on the job,
    whose id is its check run's id;
  * a check `inherited-checks.md` lists (inherited_failures.py's note, written
    by the same step just before) is left out: it is not this pull request's;
  * a review-owned check is left out, as `canceled_check.is_review` leaves it
    out of the sweep — it is the critic's verdict, not a test. So is the
    scenario run's, which is a record (DRE-15422).

A canceled check is listed by name with `NO_TEST` and nothing more — its log is
not read. A failed check whose log names no failing test is listed the same
way, and no test id is ever invented.

Fail-soft, and never a gate. No failed check, check runs that cannot be read,
or a failed check's log that cannot be read (no log, or an unreadable one)
writes no file — and removes a note left at `--out`, so the agent never reads
one this run did not write — and the run goes on as it did before this
script existed. Exit 0 every time.

Called by agent-fix.yml's "Label failures inherited from the merge base" step,
armed as an EXIT trap right after that step reads the head's check runs, so
every way out of the step writes the note — after the inherited note, when
there is one:

    python3 red_checks_note.py --checks-file /tmp/inherited-head-checks.json \\
        --inherited-file .bureau-pipeline/inherited-checks.md \\
        --repo OWNER/NAME --out .bureau-pipeline/red-checks.md

Tests: tests/test_fix_red_checks_note.py.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess  # nosec B404 — fixed-arg calls to the gh CLI only
import sys
from typing import Callable, Optional

from canceled_check import CANCELLED, failed_tests, is_review
from inherited_failures import _bullets
from unfixable_checks import FAILED_CONCLUSIONS, _check_runs

#: What a listed check without a test id says in its place.
NO_TEST = "no failing test could be read"

LogReader = Callable[[str, object], Optional[str]]


def read_job_log(repo: str, job_id) -> Optional[str]:
    """One job's log, or None when it could not be read. `gh api` refuses a
    body holding terminal escape sequences unless told to allow them, and
    every Actions log holds them in its step headers. An empty answer is a
    failed read: a finished job's log is never empty."""
    try:
        done = subprocess.run(  # nosec B603 B607 — fixed-arg gh call, shell=False
            ["gh", "api", "--allow-escape-sequences",
             f"repos/{repo}/actions/jobs/{job_id}/logs"],
            capture_output=True, text=True, check=False, timeout=120)
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode != 0 or not done.stdout:
        return None
    return done.stdout


def _inherited(text: str, name: str) -> bool:
    """Is `name` one of the checks inherited_failures.py's note lists? Read
    off the bullet that note's own writer renders for it, never re-parsed."""
    return bool(text) and _bullets([name])[0] in text


def entries(check_runs, inherited_text: str, repo: str,
            read_log: LogReader) -> Optional[list]:
    """(name, conclusion, test ids) for each red check on the head, in the
    listing's order, one per name. None when a failed check's log could not
    be read — the note is then not written at all."""
    found: dict = {}
    for check in check_runs:
        if not isinstance(check, dict) or is_review(check):
            continue
        conclusion = check.get("conclusion") or ""
        if conclusion not in FAILED_CONCLUSIONS and conclusion != CANCELLED:
            continue
        name = str(check.get("name") or "").strip()
        if not name or _inherited(inherited_text, name):
            continue
        conclusion_seen, tests = found.setdefault(name, (conclusion, []))
        if conclusion == CANCELLED:
            continue
        if conclusion_seen == CANCELLED:
            found[name] = (conclusion, tests)
        log = read_log(repo, check.get("id"))
        if not log:
            print(f"red_checks_note: the log of {name!r} could not be read — "
                  "no note this run", file=sys.stderr)
            return None
        tests.extend(t for t in failed_tests(log) if t not in tests)
    return [(name, conclusion, tests) for name, (conclusion, tests) in found.items()]


def note(listed) -> str:
    """The file the fixing agent reads before it looks at CI itself."""
    parts = [
        "# Checks that failed on this commit",
        "",
        "These checks finished red on this pull request's head commit when "
        "this fix run started. Each one failed on this commit: fix it even "
        "when a live look (`gh pr checks`) shows it running again — a re-run "
        "that has started is not a pass, and the same failure usually comes "
        "back.",
        "",
    ]
    for name, conclusion, tests in listed:
        if tests:
            parts.append(f"- **{name}** — `{conclusion}`; failing test(s):")
            parts.extend(f"  - `{test}`" for test in tests)
        else:
            parts.append(f"- **{name}** — `{conclusion}`; {NO_TEST}.")
    return "\n".join(parts).rstrip() + "\n"


def _read_text(path: Optional[str]) -> str:
    if not path:
        return ""
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return ""


def _clear(path: str) -> None:
    try:
        os.remove(path)
    except FileNotFoundError:
        pass
    except OSError as exc:
        print(f"red_checks_note: could not remove {path}: {exc}", file=sys.stderr)


def main(argv=None, read_log: Optional[LogReader] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Write the head's red checks and failing tests for the "
                    "fix agent (DRE-9750)")
    parser.add_argument("--checks-file", required=True,
                        help="JSON from `gh api repos/{repo}/commits/{head}/check-runs`")
    parser.add_argument("--inherited-file",
                        help="inherited_failures.py's agent note, when written")
    parser.add_argument("--repo", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    read_log = read_log or read_job_log

    try:
        with open(args.checks_file, encoding="utf-8") as fh:
            runs = _check_runs(json.load(fh))
    except (OSError, ValueError) as exc:
        print(f"red_checks_note: cannot read the head's check runs: {exc} — "
              "no note this run", file=sys.stderr)
        _clear(args.out)
        return 0

    listed = entries(runs, _read_text(args.inherited_file), args.repo, read_log)
    if not listed:
        if listed is not None:
            print("red_checks_note: no failed check of this pull request's own "
                  "on the head — no note", file=sys.stderr)
        _clear(args.out)
        return 0
    try:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(note(listed))
    except OSError as exc:
        print(f"red_checks_note: could not write {args.out}: {exc}", file=sys.stderr)
        _clear(args.out)
        return 0
    print(f"red_checks_note: {len(listed)} red check(s) written to {args.out}: "
          + ", ".join(name for name, _, _ in listed), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
