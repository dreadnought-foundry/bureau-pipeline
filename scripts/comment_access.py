#!/usr/bin/env python3
"""Whether a decision's writer can write to the project, looked up once.

A decision comes from a member of the project (`fix_context.from_member`).
GitHub's `author_association` depends on what the reading token may see, so a
person it describes as less than a member is looked up:
`GET /repos/{repo}/collaborators/{login}/permission`, whose answer does not
depend on that. The answer is written on the comment under `ACCESS`, which is
never a field of GitHub's own, and `fix_context` stays free of requests.

Only comments that read as an answer are looked up, each person once, newest
first, at most `LOOKUPS`. A read that fails leaves the answer unread: nothing
starts on it, and the log says so by comment number, never by its words.

    comment_access.py --thread FILE --repo OWNER/NAME [--stop-if-unread LOGIN]

rewrites a saved thread in place, in the shape it came in. A thread it cannot
use is left alone, and its answers read as unread. With `--stop-if-unread` (the
worker's login) it exits 3 when an answer is waiting and was not read: a fix
run that went on would work without the answer, and its receipt would read as
the answer used. Stopped, a re-run reads it again.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess  # nosec B404 — fixed argv, no shell
import sys
import time

import fix_context

LOOKUPS = 10
_LOGIN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")


def reader(repo: str, run):
    """login -> the access GitHub says they have, or None when it was not
    read. `run(*args)` is the caller's own `gh`."""
    def read(login):
        if not _LOGIN_RE.fullmatch(login or ""):
            return None
        try:
            said = json.loads(run("api", f"repos/{repo}/collaborators/{login}/permission"))
            access = said.get("permission")
        except Exception:  # noqa: BLE001 — any failure is one answer: not read
            return None
        return access if access in fix_context.ACCESS_WORDS else None
    return read


def annotate(comments: list, read) -> list:
    """The same comments, with `ACCESS` set on each answer it looked up."""
    known: dict = {}
    for c in reversed(comments):
        c.pop(fix_context.ACCESS, None)
        if (not fix_context.is_decision_body(c.get("body"))
                or fix_context.from_member(c) is not None):
            continue
        login = c["user"].get("login")
        if login not in known:
            known[login] = read(login) if len(known) < LOOKUPS else None
        if known[login] is None:
            print(f"comment access: comment {c.get('id')} reads as an answer, but its "
                  "writer's access to the project could not be read. Nothing starts on it.")
        else:
            c[fix_context.ACCESS] = known[login]
    return comments


def _gh(*args) -> str:
    for wait in (0.5, 1.5, None):
        proc = subprocess.run(  # nosec B603 B607
            ["gh", *args], capture_output=True, text=True, check=False, timeout=30)
        if proc.returncode == 0 or wait is None:
            break
        time.sleep(wait)
    return proc.stdout if proc.returncode == 0 else ""


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--thread", required=True)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--stop-if-unread", metavar="LOGIN")
    args = parser.parse_args(argv)
    try:
        with open(args.thread, encoding="utf-8") as fh:
            payload = json.load(fh)
        # The comments are the payload's own objects, so its shape is kept.
        comments = annotate(fix_context.flatten_pages(payload), reader(args.repo, _gh))
        text = json.dumps(payload)
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        print(f"comment access: this thread could not be read ({type(exc).__name__}); "
              "no answer in it is acted on.")
        return 0
    with open(args.thread, "w", encoding="utf-8") as fh:
        fh.write(text)
    if args.stop_if_unread and fix_context.unread_decision(comments, args.stop_if_unread):
        print("comment access: an answer is waiting and could not be read, so this "
              "run stops. The answer is kept, and a re-run reads it again.")
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
