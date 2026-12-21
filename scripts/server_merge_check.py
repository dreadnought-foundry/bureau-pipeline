#!/usr/bin/env python3
"""Would a server-side merge merge a declared drawing both sides changed? (DRE-10895)

THE QUESTION. Every path in epic DRE-10648 that merges a pull request's base
into it on GitHub's servers — no checkout, so no `conflict_paths.py prepare` —
asks this script first, and the fix loop's dispatch asks it when it picks a
mode. A server-side merge settles a drawing both sides changed the way git
does, line by line, which is the loss `conflict_paths.py` (DRE-10607) exists
to prevent. So a declared path changed on both sides is left to the conflict
round, which merges by the declaration in a checkout.

THE THREE READS, and only these:

  1. the declaration from the base's tree —
     `repos/<repo>/contents/.github/bureau/conflict-paths.json?ref=<base>`;
  2. what the base changed since the merge base —
     `repos/<repo>/compare/<head>...<base>`, read first;
  3. what the head changed since the merge base —
     `repos/<repo>/compare/<base>...<head>`.

TWO WORDS, `conflict_paths.py`'s own, read off the compare API instead of git.
A path is changed on both sides when it is among the paths (`filename`, and a
rename's `previous_filename`) of both compares, unless both entries leave the
same content: both `removed`, or neither and with the same blob `sha`. A path
is declared when `Declaration.kind` answers `design` or `generated`.

THE ORDER, first rule that answers wins:

  1. no declaration (HTTP 404): clear, after one read;
  2. a declaration `conflict_paths.parse_declaration` refuses: unknown;
  3. the base side lists no files: clear, and the head side is not read;
     the head side lists no files: clear;
  4. a declared path changed on both sides among the listed entries:
     declined, `changed-on-both-sides` (certain even inside a capped list);
  5. neither list at the 300-file cap: clear;
  6. one list at the cap, the other under it naming no declared path: clear;
  7. otherwise: declined, `compare-at-cap`.

Any read that fails, other than the declaration's 404, answers unknown: that
clears on a later read. The cap never does, so it is never unknown.

    server_merge_check.py decide --repo OWNER/NAME --base REF --head SHA [--pr N]

prints `key=value` lines and exits 0 for every answer; 2 only on bad usage.
Nothing here posts and nothing merges: the callers do.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import json
import os
import subprocess  # nosec B404 — `gh api`, an argv list, shell=False
import sys
from dataclasses import dataclass, field
from typing import Callable, Optional

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import conflict_paths  # noqa: E402 — the declaration's one parser and matcher

#: GitHub's compare lists at most this many files.
CAP = 300

#: Every log line this reader writes starts here.
LOG_PREFIX = "server-merge:"

#: How long one `gh api` read may take before it counts as failed.
READ_TIMEOUT_SECONDS = 120

CLEAR, DECLINED, UNKNOWN = "clear", "declined", "unknown"
BOTH_SIDES, AT_CAP = "changed-on-both-sides", "compare-at-cap"

_KIND_WORDS = {"design": "design source", "generated": "generated file"}
_LEFT = ("GitHub's server-side merge was not made, and the pull request is left "
         "to the conflict round (DRE-10648)")


class NotFound(Exception):
    """`gh api` answered HTTP 404."""


class Unreadable(Exception):
    """`gh api` failed any other way, or answered something unreadable."""


@dataclass
class Answer:
    kind: str
    cause: Optional[str] = None
    path: Optional[str] = None
    paths: list = field(default_factory=list)
    path_kind: Optional[str] = None
    reason: str = ""


# --------------------------------------------------------------------------
# the default read
# --------------------------------------------------------------------------
def gh_read(endpoint: str):
    """The parsed JSON of `gh api <endpoint>`."""
    try:
        proc = subprocess.run(["gh", "api", endpoint], capture_output=True,  # nosec B603 B607
                              text=True, shell=False, timeout=READ_TIMEOUT_SECONDS)
    except (OSError, subprocess.SubprocessError) as exc:
        raise Unreadable(f"gh api {endpoint}: {exc}") from None
    if proc.returncode != 0:
        why = (proc.stderr or proc.stdout or "").strip()
        if "HTTP 404" in why:
            raise NotFound(why)
        raise Unreadable(why or f"gh exited {proc.returncode}")
    try:
        return json.loads(proc.stdout)
    except ValueError as exc:
        raise Unreadable(f"gh api {endpoint} did not answer JSON ({exc})") from None


# --------------------------------------------------------------------------
# reading the answers
# --------------------------------------------------------------------------
def _one_line(text: str) -> str:
    return " ".join(str(text).split())


def _declaration_bytes(doc) -> bytes:
    if (not isinstance(doc, dict) or doc.get("encoding") != "base64"
            or not isinstance(doc.get("content"), str)):
        raise Unreadable("the contents answer carries no base64 `content`")
    try:
        return base64.b64decode(doc["content"], validate=False)
    except (binascii.Error, ValueError) as exc:
        raise Unreadable(f"its `content` is not base64 ({exc})") from None


def _files(doc) -> list:
    files = doc.get("files") if isinstance(doc, dict) else None
    if not isinstance(files, list) or not all(isinstance(f, dict) for f in files):
        raise Unreadable("the compare answer carries no `files` list")
    return files


def _state(entry: dict):
    """The content an entry leaves: None for `removed`, else its blob sha."""
    return None if entry.get("status") == "removed" else ("blob", entry.get("sha"))


def _by_path(files: list) -> dict:
    """{path: the content its entry leaves}. A path that is one entry's
    `filename` is read off that entry before any rename's `previous_filename`."""
    out = {}
    for f in files:
        prev = f.get("previous_filename")
        if isinstance(prev, str) and prev:
            out.setdefault(prev, _state(f))
    for f in files:
        name = f.get("filename")
        if isinstance(name, str) and name:
            out[name] = _state(f)
    return out


def _declared(decl, paths) -> list:
    return sorted(p for p in paths if decl.kind(p) in ("design", "generated"))


# --------------------------------------------------------------------------
# decide
# --------------------------------------------------------------------------
def decide(repo: str, base: str, head: str,
           read: Callable[[str], object]) -> Answer:
    decl_endpoint = (f"repos/{repo}/contents/{conflict_paths.DECLARATION_PATH}"
                     f"?ref={base}")
    try:
        text = _declaration_bytes(read(decl_endpoint))
    except NotFound:
        return Answer(CLEAR, reason=f"{base} declares no "
                      f"{conflict_paths.DECLARATION_PATH}, so no drawing is declared")
    except Unreadable as exc:
        return Answer(UNKNOWN, reason=_one_line(
            f"the declaration {conflict_paths.DECLARATION_PATH} on {base} could "
            f"not be read: {exc}"))
    try:
        decl = conflict_paths.parse_declaration(text)
    except conflict_paths.DeclarationError as exc:
        return Answer(UNKNOWN, reason=_one_line(
            f"the declaration {conflict_paths.DECLARATION_PATH} on {base} {exc}"))

    def compare(spec: str) -> list:
        try:
            return _files(read(f"repos/{repo}/compare/{spec}"))
        except (NotFound, Unreadable) as exc:
            raise Unreadable(f"the compare {spec} could not be read: {exc}") from None

    try:
        base_files = compare(f"{head}...{base}")
        if not base_files:
            return Answer(CLEAR, reason=f"{base} changed nothing since the merge "
                          "base, so a merge brings nothing in")
        head_files = compare(f"{base}...{head}")
    except Unreadable as exc:
        return Answer(UNKNOWN, reason=_one_line(str(exc)))
    if not head_files:
        return Answer(CLEAR, reason="the pull request changed nothing since the "
                      "merge base")

    ours, theirs = _by_path(head_files), _by_path(base_files)
    both = _declared(decl, (p for p in ours.keys() & theirs.keys()
                            if ours[p] != theirs[p]))
    if both:
        return Answer(DECLINED, BOTH_SIDES, both[0], both, decl.kind(both[0]),
                      _one_line(f"{', '.join(both)} changed on both sides since "
                                "the merge base"))

    head_capped, base_capped = len(head_files) >= CAP, len(base_files) >= CAP
    if not head_capped and not base_capped:
        return Answer(CLEAR, reason="no declared path changed on both sides")
    if head_capped != base_capped:
        under = theirs if head_capped else ours
        if not _declared(decl, under):
            return Answer(CLEAR, reason=f"one compare is at the {CAP}-file cap, and "
                          "the other names no declared path")
    return Answer(DECLINED, AT_CAP, reason=f"a compare lists only its first {CAP} "
                  "files, so a declared path may be changed on both sides past them")


# --------------------------------------------------------------------------
# the log line
# --------------------------------------------------------------------------
def log_line(pr: int, answer: Answer) -> str:
    """The one sentence a caller logs for a `declined` answer."""
    if answer.kind != DECLINED:
        raise ValueError(f"no log line for a {answer.kind} answer")
    if answer.cause == AT_CAP:
        return (f"{LOG_PREFIX} PR #{pr} — GitHub lists only its first {CAP} changed "
                "files, so whether a declared drawing changed on both sides "
                f"cannot be read without a checkout; {_LEFT}")
    more = len(answer.paths) - 1
    extra = f" (and {more} more declared path(s))" if more > 0 else ""
    return (f"{LOG_PREFIX} PR #{pr} — {answer.path}{extra}, a declared "
            f"{_KIND_WORDS[answer.path_kind]}, changed on both sides since the "
            f"merge base; {_LEFT}")


# --------------------------------------------------------------------------
# the CLI
# --------------------------------------------------------------------------
def _decide_cli(args) -> int:
    answer = decide(args.repo, args.base, args.head, gh_read)
    print(f"answer={answer.kind}")
    print(f"cause={answer.cause or ''}")
    print(f"path={answer.path or ''}")
    print(f"kind={answer.path_kind or ''}")
    print(f"reason={_one_line(answer.reason)}")
    if args.pr is not None and answer.kind == DECLINED:
        print(f"line={log_line(args.pr, answer)}")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="server_merge_check.py",
                                     description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("decide", help="answer clear, declined or unknown for one PR")
    p.add_argument("--repo", required=True, help="OWNER/NAME")
    p.add_argument("--base", required=True, help="the base ref")
    p.add_argument("--head", required=True, help="the head sha")
    p.add_argument("--pr", type=int, default=None, help="the pull request number")
    p.set_defaults(fn=_decide_cli)
    args = parser.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
