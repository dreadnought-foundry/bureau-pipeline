#!/usr/bin/env python3
"""Whether a decision's writer can write to the project, looked up once.

A decision comes from a member of the project (`fix_context.from_member`).
GitHub's `author_association` depends on what the reading token may see, so a
person it describes as less than a member is looked up:
`GET /repos/{repo}/collaborators/{login}/permission`, whose answer does not
depend on that. The answer is written on the comment under `ACCESS`, which is
never a field of GitHub's own, and `fix_context` stays free of requests.

Only comments that read as an answer are looked up, each person once, newest
first, at most `LOOKUPS`, and none after `FAILED_LOOKUPS` that did not answer.
A read that fails leaves the answer unread: nothing starts on it, and the log
says so by comment number, never by its words.

    comment_access.py --thread FILE --repo OWNER/NAME
        [--unread stop|set-aside --pr N --worker-login LOGIN]

rewrites a saved thread in place, in the shape it came in. A thread it cannot
use is left alone, and its answers read as unread. A read that worked is kept
for the whole job (`read_once`), so a later step cannot lose it.

`--unread` is for a fix run, whose own comments would otherwise read as the
answer used. An answer waiting on the thread and not read is named in a note on
the pull request, as the worker (`WRITER_TOKEN`), which puts it back in line
(`fix_context.decision_consumed`). `stop` then exits 3, before any work.
`set-aside` is for a run already going: an answer that came in since is taken
out of the file, and the run keeps to the one it read.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess  # nosec B404 — fixed argv, no shell
import sys
import time

import fix_context
import read_once

LOOKUPS = 100
#: GitHub is not answering: asking for the rest would only hold the run up.
FAILED_LOOKUPS = 5
_LOGIN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")


def reader(repo: str, run, known: dict | None = None):
    """login -> the access GitHub says they have, or None when it was not
    read. `run(*args)` is the caller's own `gh`. A read is tried three times:
    one failed read is not news. `known` keeps what was read for a whole job,
    and never a failure."""
    known = {} if known is None else known

    def read(login):
        if not _LOGIN_RE.fullmatch(login or ""):
            return None

        def attempt():
            try:
                said = json.loads(run("api", f"repos/{repo}/collaborators/{login}/permission"))
                access = said.get("permission")
            except Exception:  # noqa: BLE001 — any failure is one answer: not read
                return False
            if access in fix_context.ACCESS_WORDS:
                known[repo, login] = access
            return (repo, login) in known
        if (repo, login) not in known:
            _tries(attempt)
        return known.get((repo, login))
    return read


def annotate(comments: list, read) -> list:
    """The same comments, with `ACCESS` set on each answer it looked up."""
    known: dict = {}
    failed = 0
    for c in reversed(comments):
        c.pop(fix_context.ACCESS, None)
        if (not fix_context.is_decision_body(c.get("body"))
                or fix_context.from_member(c) is not None):
            continue
        login = c["user"].get("login")
        if login not in known:
            asking = len(known) < LOOKUPS and failed < FAILED_LOOKUPS
            known[login] = read(login) if asking else None
            failed += known[login] is None
        if known[login] is None:
            print(f"comment access: comment {c.get('id')} reads as an answer, but its "
                  "writer's access to the project could not be read. Nothing starts on it.")
        else:
            print(f"comment access: comment {c.get('id')}: its writer's access was read.")
            c[fix_context.ACCESS] = known[login]
    return comments


def _tries(attempt) -> bool:
    for wait in (0.5, 1.5, None):
        if attempt():
            return True
        if wait:
            time.sleep(wait)
    return False


def _valid(data: bytes) -> bool:
    try:
        return json.loads(data).get("permission") in fix_context.ACCESS_WORDS
    except (ValueError, AttributeError):
        return False


def _gh(*args) -> str:
    """One access read, kept for the job once it works. `reader` tries again."""
    code, data, _ = read_once.read("|".join(args), ["gh", *args], valid=_valid)
    return data.decode() if code == 0 else ""


def _post(repo: str, pr: str, body: str) -> bool:
    """One note on the pull request, as the worker."""
    env = {**os.environ, "GH_TOKEN": os.environ.get("WRITER_TOKEN") or
           os.environ.get("GH_TOKEN", "")}
    return _tries(lambda: subprocess.run(  # nosec B603 B607
        ["gh", "pr", "comment", pr, "--repo", repo, "--body", body],
        env=env, stdout=subprocess.DEVNULL, check=False).returncode == 0)


def _say_unread(answer: dict, repo: str, pr: str) -> None:
    if not _post(repo, pr, fix_context.unread_notice(answer)):
        print(f"comment access: comment {answer.get('id')} was not read, and the note "
              "that says so could not be posted. Re-run this job to read it again.")


def _without(payload: list, gone: dict) -> list:
    """`payload`, flat or in pages, without that one comment."""
    return [_without(x, gone) if isinstance(x, list) else x
            for x in payload if x is not gone]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--thread", required=True)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--unread", choices=("stop", "set-aside"))
    parser.add_argument("--pr")
    parser.add_argument("--worker-login")
    args = parser.parse_args(argv)
    if args.unread and not (args.pr and args.worker_login):
        parser.error("--unread needs --pr and --worker-login")
    try:
        with open(args.thread, encoding="utf-8") as fh:
            payload = json.load(fh)
        # The comments are the payload's own objects, so its shape is kept.
        annotate(fix_context.flatten_pages(payload), reader(args.repo, _gh))
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        print(f"comment access: this thread could not be read ({type(exc).__name__}); "
              "no answer in it is acted on.")
        return 0

    def waiting():
        return args.unread and fix_context.unread_decision(
            fix_context.flatten_pages(payload), args.worker_login)

    def say(answer):
        # The last note is the last: the sweeps start no run after it.
        if not fix_context.unread_runs_spent(
                fix_context.flatten_pages(payload), answer, args.worker_login):
            _say_unread(answer, args.repo, args.pr)
    code, answer = 0, waiting()
    if answer and args.unread == "stop":
        say(answer)
        print("comment access: an answer is waiting and could not be read, so this "
              "run stops before any work. The answer still stands.")
        code, answer = 3, None
    elif args.unread == "stop":
        # An earlier run noted this answer as unread and this one has read it.
        # With no sweep's receipt behind it, the sweep would start one more.
        comments = fix_context.flatten_pages(payload)
        read = fix_context.operator_decision(comments, args.worker_login)
        if read and fix_context.noted_and_not_restarted(comments, read, args.worker_login):
            _post(args.repo, args.pr, fix_context.picked_up_notice(read))
    while answer:
        say(answer)
        payload, answer = _without(payload, answer), None
        answer = waiting()
    with open(args.thread, "w", encoding="utf-8") as fh:
        json.dump(payload, fh)
    return code


if __name__ == "__main__":
    sys.exit(main())
