#!/usr/bin/env python3
"""What `main` reads as, for the prelaunch red-main hold (DRE-10733).

The CEO's rule for a product with no customers is "whoever breaks it fixes
it": in a `prelaunch` repo, while `main` is red and its repair is in flight,
the merge gate merges the repair and nothing else
(`standards/release-stage.md`). This module answers the gate's one question
about the default branch, and owns the two notes the gate leaves on a pull
request it held, so the sweep (DRE-10737) can find a held pull request again.

## The four answers

    python3 scripts/red_main_hold.py read --repo <owner/name> --default-branch <d>

prints `main=`, `sha=`, `check=`, `repair=` (and `reason=`), exiting 0 on
every answer:

  * `green` — `main` is not red.
  * `red` — `main` is red AND a repair is in flight. The only answer that
    holds anything.
  * `unrepaired` — `main` is red and no repair is in flight: Red-Main Repair
    backed off, spent its attempts, its agent paused for a person, or the
    failing workflow is one it does not watch. Nothing is held, because a hold
    that waits for a repair that will never arrive stops every merge with
    nothing to clear it. The repair card and the console's red-main alerts
    hand that `main` to a person, as before.
  * `unknown` — a read failed. The gate gates the pull request as `live`.

**Red** is the release train's own reading of the head,
`release_train.fetch_checks`, imported: only the check runs the commit itself
triggered count (`merge_gate.COMMIT_EVENTS`), so a failed run of the sweep,
the medic, the train or any scheduled, dispatched or `workflow_run` run
attached to `main`'s head never makes `main` red here. `green`, `pending` and
`absent` are not red.

**A repair in flight** is either of two records:

  1. an open pull request into the default branch whose head branch is Red-Main
     Repair's attempt at the failing head itself,
     `red_main_repair._sha_record_re(<head>)`, imported. A `repair/` pull
     request for another commit holds nothing. While one is open the hold
     stands whatever its checks say, because Red-Main Repair sends no other
     repair while one is open (`red_main_repair.decide`'s `repair-in-flight`);
     a stalled one is in the ordinary fix lane, whose spent budget holds it
     for a person, and every held pull request names it;
  2. an unfinished `workflow_run` run at the head that calls the reusable
     `.github/workflows/red-main-repair.yml` (its `referenced_workflows`),
     whatever the calling stub is named. A run with no `referenced_workflows`
     is not counted, so the hold then starts when the repair's pull request
     opens.

## Tokens

The merge gate's qa-bot token reads checks and pull requests but holds no
Actions access, and its workflow token is the reverse. `--actions-token-env
<VAR>` names the variable holding the token the two Actions reads are made as;
everything else is read as the ambient GH_TOKEN.

## The notes

`held_marker` / `lifted_marker` are the first lines' keys, posted through
`scripts/gate_note.py` by scripts/evaluate_and_merge.sh. `standing_hold` reads
them back: the gate, to post the lifted note once and to keep reading `main`
for a pull request it holds; the sweep, to send a held pull request back to
the gate once the hold lifts.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess  # nosec B404 — fixed-arg calls to the gh CLI only
import sys
from pathlib import Path
from typing import Callable, NamedTuple, Optional
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))

import card_pr  # noqa: E402
import merge_gate  # noqa: E402
import red_main_repair  # noqa: E402
import release_train  # noqa: E402

MAIN_GREEN = merge_gate.MAIN_GREEN
MAIN_RED = merge_gate.MAIN_RED
MAIN_UNREPAIRED = merge_gate.MAIN_UNREPAIRED
MAIN_UNKNOWN = merge_gate.MAIN_UNKNOWN

#: The reusable workflow every repo's repair stub calls, as the tail of a
#: `referenced_workflows[].path` before its `@`.
REPAIR_REUSABLE_SUFFIX = "/.github/workflows/red-main-repair.yml"
NO_REPAIR = "none"

#: The lifted note's stage when the stage read failed (DRE-10733): gated as
#: `live`, said as unread. The shell passes it; the gate never sees it.
STAGE_UNREAD = "unread"

HELD = "Merge gate: held while main is red"
LIFTED = "Merge gate: red-main hold lifted"

_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
#: The first failing check's name, as `release_train.read_checks` words a red.
_FAILED_RE = re.compile(r"`([^`]*)` concluded")
_NOTE_RE = re.compile(
    "(" + re.escape(HELD) + "|" + re.escape(LIFTED) + r") @([0-9a-f]{40}) on ([0-9a-f]{12})\b")


class MainState(NamedTuple):
    main: str      # green | red | unrepaired | unknown
    sha: str       # the default branch's head, or "" when it could not be read
    check: str     # the first failing check's name, or ""
    repair: str    # "#<pr>", "run <id>" or "none"
    reason: str    # one line on what was read


class _ReadError(RuntimeError):
    """A gh read failed or answered something that is not its record."""


def _gh_json(path: str, what: str, token=None, jq: Optional[str] = None,
             paginate: bool = False):
    argv = (["gh", "api"] + (["--paginate"] if paginate else []) + [path]
            + (["--jq", jq] if jq else []))
    p = subprocess.run(  # nosec B603 B607 — fixed-arg gh call, shell=False
        argv, capture_output=True, text=True, check=False,
        env=None if token is None else {**os.environ, "GH_TOKEN": token})
    if p.returncode != 0:
        raise _ReadError(f"gh could not read {what}: {p.stderr.strip()[:300]}")
    if jq:
        return p.stdout.strip()
    try:
        return json.loads(p.stdout)
    except ValueError as e:
        raise _ReadError(f"{what} is not JSON: {e}") from e


def _gh_rows(path: str, jq: str, what: str, token=None) -> list:
    """`gh api --paginate` over every page, one JSON object a line — the
    shape `release_train._gh_lines` reads, raising `_ReadError` instead."""
    out = _gh_json(path, what, token=token, jq=jq, paginate=True)
    try:
        return [json.loads(line) for line in out.splitlines() if line.strip()]
    except ValueError as e:
        raise _ReadError(f"{what} is not JSON: {e}") from e


def first_failing_check(checks) -> str:
    """The first failing check's name, out of `fetch_checks`'s red detail."""
    found = _FAILED_RE.search(getattr(checks, "detail", "") or "")
    return found.group(1) if found else ""


def repair_pull(pulls, sha: str) -> Optional[int]:
    """The number of our own open pull request that is Red-Main Repair's
    attempt at `sha` itself, or None. Raises `card_pr.PrLookupError` when one
    on such a branch does not say whether it is ours."""
    record = red_main_repair._sha_record_re(sha)
    for p in pulls or []:
        if not isinstance(p, dict) or p.get("state", "open") != "open":
            continue
        ref = (p.get("head") or {}).get("ref")
        if (isinstance(ref, str) and record.match(ref) and p.get("number") is not None
                and card_pr.ours_rest(p)):
            return p["number"]
    return None


def _calls_the_repair(run) -> bool:
    for ref in run.get("referenced_workflows") or []:
        path = ref.get("path") if isinstance(ref, dict) else None
        if isinstance(path, str) and path.split("@", 1)[0].endswith(REPAIR_REUSABLE_SUFFIX):
            return True
    return False


def repair_run(workflow_runs, sha: str) -> Optional[int]:
    """The id of an unfinished Red-Main Repair run at `sha`, or None."""
    for r in workflow_runs or []:
        if (isinstance(r, dict)
                and r.get("event") == "workflow_run"
                and r.get("status") != "completed"
                and r.get("head_sha", sha) == sha
                and _calls_the_repair(r)):
            return r.get("id")
    return None


def _unknown(sha: str, why: str) -> MainState:
    return MainState(MAIN_UNKNOWN, sha, "", NO_REPAIR, why)


def read(repo: str, default_branch: str, actions_token=None) -> MainState:
    """The default branch's state, read once. Every failure is `unknown`."""
    if not repo or not default_branch:
        return _unknown("", "no repository or default branch to read")
    try:
        sha = _gh_json(f"repos/{repo}/branches/{quote(default_branch, safe='')}",
                       f"the head of {default_branch}", jq=".commit.sha")
    except _ReadError as e:
        return _unknown("", str(e))
    if not _SHA_RE.match(sha or ""):
        return _unknown("", f"the head of {default_branch} read as {sha!r}, not a sha")
    try:
        checks = release_train.fetch_checks(repo, sha, runs_token=actions_token)
    except (RuntimeError, ValueError, OSError) as e:
        return _unknown(sha, f"the checks at {sha[:12]} could not be read: {e}")
    if checks.state != "red":
        return MainState(MAIN_GREEN, sha, "", NO_REPAIR,
                         f"{default_branch} reads {checks.state} at {sha[:12]}: {checks.detail}")
    check = first_failing_check(checks)
    # Two reads more, made only when `main` is red. The open pull requests are
    # one page: GitHub lists them newest first by default, and the repair's
    # pull request, opened for the head that just went red, is among the
    # newest, so a hundred older ones never hide it. The workflow runs are
    # every page (vendor-boundaries question 4): GitHub lists them newest
    # first too, but a head that has sat a while carries more than a hundred,
    # and a repair run missed there would read `unrepaired` — the hold would
    # fail open. The runs at this head were read once already, inside
    # `fetch_checks`, whose projection keeps neither `head_sha` nor
    # `referenced_workflows`. Reading them again here, deliberately, leaves
    # the release train's own read as it is.
    try:
        pulls = _gh_json(f"repos/{repo}/pulls?state=open&base={quote(default_branch, safe='')}"
                         "&per_page=100", "the open pull requests")
        runs = _gh_rows(f"repos/{repo}/actions/runs?head_sha={sha}&per_page=100",
                        ".workflow_runs[]", f"the workflow runs at {sha[:12]}",
                        token=actions_token)
    except _ReadError as e:
        return _unknown(sha, str(e))
    if not isinstance(pulls, list):
        return _unknown(sha, "the open pull requests are not a list")
    if not all(isinstance(r, dict) for r in runs):
        return _unknown(sha, f"the workflow runs at {sha[:12]} are not a record")
    try:
        number = repair_pull(pulls, sha)
    except card_pr.PrLookupError as e:
        return _unknown(sha, str(e))
    run_id = None if number is not None else repair_run(runs, sha)
    if number is not None:
        repair = f"#{number}"
    elif run_id is not None:
        repair = f"run {run_id}"
    else:
        return MainState(MAIN_UNREPAIRED, sha, check, NO_REPAIR,
                         f"{default_branch} is red at {sha[:12]}: {checks.detail}; "
                         "no repair is in flight")
    return MainState(MAIN_RED, sha, check, repair,
                     f"{default_branch} is red at {sha[:12]}: {checks.detail}; "
                     f"its repair is {repair}")


# ---------------------------------------------------------------------------
# The notes
# ---------------------------------------------------------------------------

def held_marker(head: str, main_sha12: str) -> str:
    return f"{HELD} @{head} on {main_sha12}"


def lifted_marker(head: str, main_sha12: str) -> str:
    return f"{LIFTED} @{head} on {main_sha12}"


def held_note(head: str, main_sha12: str, repair: str) -> str:
    return (f"⏸️ {held_marker(head, main_sha12)} — its repair ({repair}) merges first; "
            "this pull request goes back to the gate once the hold lifts\n\n"
            "In a prelaunch repo, while main is red and its repair is in flight, the gate "
            "merges the repair and nothing else (standards/release-stage.md). Nothing in "
            "this pull request needs to change.\n")


def lifted_note(head: str, main_sha12: str, why: str) -> str:
    return (f"▶️ {lifted_marker(head, main_sha12)} — {why}\n\n"
            "The gate evaluates this pull request as it does any other from here.\n")


def lifted_why(stage: str, main: str, main_sha: str) -> Optional[str]:
    """Why a standing hold no longer holds, for this evaluation's reading —
    or None when the reading still holds it, or nothing was read.

    `stage` is `prelaunch`, `live`, or `unread` (STAGE_UNREAD): a stage read
    that failed, which the shell gates as live but which is never said to
    read live (console-honesty rule 2: unknown is shown as unknown)."""
    if stage == STAGE_UNREAD:
        return "the repo's stage could not be read, so this evaluation gated it as live"
    if stage == merge_gate.STAGE_LIVE:
        return "the repo's stage reads live"
    if stage != merge_gate.STAGE_PRELAUNCH or main == MAIN_RED:
        return None
    sha12 = (main_sha or "?")[:12]
    if main == MAIN_GREEN:
        return f"main is green at {sha12}"
    if main == MAIN_UNREPAIRED:
        return f"main is still red at {sha12} but no repair is in flight"
    return "main could not be read, so this evaluation gated it as live"


def _order(indexed):
    i, c = indexed
    created = c.get("created_at") or c.get("createdAt") or ""
    cid = c.get("id")
    num = cid if isinstance(cid, int) else (int(cid) if isinstance(cid, str) and cid.isdigit() else 0)
    return (str(created), num, i)


def standing_hold(comments, head: str,
                  is_gate_author: Callable[[dict], bool]) -> Optional[str]:
    """The `main` sha12 of the held note that is the newest of `head`'s held
    and lifted notes written by an author `is_gate_author` accepts, read on
    the first line through `merge_gate.opens_with_marker`. None when there is
    no such note, or the newest one is a lift."""
    newest = None
    rows = [(i, c) for i, c in enumerate(comments or []) if isinstance(c, dict)]
    for _, c in sorted(rows, key=_order):
        body = c.get("body") if isinstance(c.get("body"), str) else ""
        found = _NOTE_RE.search(merge_gate.first_line(body))
        if not found or found.group(2) != head or not is_gate_author(c):
            continue
        sha12 = found.group(3)
        if merge_gate.opens_with_marker(body, held_marker(head, sha12)):
            newest = (HELD, sha12)
        elif merge_gate.opens_with_marker(body, lifted_marker(head, sha12)):
            newest = (LIFTED, sha12)
    return newest[1] if newest and newest[0] == HELD else None


def _gate_author(login: str):
    import gate_note  # lazy: only the CLI reads the gate's login

    def accepts(comment: dict) -> bool:
        who = (comment.get("user") or comment.get("author") or {}).get("login")
        return gate_note.same_login(who, login)
    return accepts


def _comments(path: str) -> list:
    try:
        with open(path, encoding="utf-8") as f:
            return merge_gate.flatten_pages(json.load(f))
    except (OSError, ValueError) as e:
        print(f"red-main hold: the comments could not be read ({e}) — no standing hold",
              file=sys.stderr)
        return []


def _one_line(value) -> str:
    return " ".join(str(value or "").split())


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("read", help="print main=, sha=, check=, repair= for the default branch")
    r.add_argument("--repo", required=True)
    r.add_argument("--default-branch", required=True)
    r.add_argument("--actions-token-env", default="",
                   help="the environment variable holding the token the Actions "
                        "reads are made as; empty reads them as GH_TOKEN")
    for name, text in (("standing", "print the sha12 of this head's standing hold, or nothing"),
                       ("lifted-note", "write the lifted note when a standing hold has lifted")):
        s = sub.add_parser(name, help=text)
        s.add_argument("--comments-file", required=True)
        s.add_argument("--head", required=True)
        s.add_argument("--author", required=True, help="the gate's own login")
        if name == "lifted-note":
            s.add_argument("--stage", default="")
            s.add_argument("--main", default="")
            s.add_argument("--main-sha", default="")
            s.add_argument("--out", required=True)
    h = sub.add_parser("held-note", help="write the held note and print its marker")
    h.add_argument("--head", required=True)
    h.add_argument("--main-sha", required=True)
    h.add_argument("--repair", required=True)
    h.add_argument("--out", required=True)
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    if args.cmd == "read":
        token = os.environ.get(args.actions_token_env) if args.actions_token_env else None
        state = read(args.repo, args.default_branch, actions_token=token or None)
        for key in MainState._fields:
            print(f"{key}={_one_line(getattr(state, key))}")
        return 0
    if args.cmd == "held-note":
        sha12 = args.main_sha[:12]
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(held_note(args.head, sha12, _one_line(args.repair) or NO_REPAIR))
        print(f"marker={held_marker(args.head, sha12)}")
        return 0
    standing = standing_hold(_comments(args.comments_file), args.head,
                             _gate_author(args.author))
    if args.cmd == "standing":
        print(standing or "")
        return 0
    why = lifted_why(args.stage, args.main, args.main_sha) if standing else None
    if why:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(lifted_note(args.head, standing, why))
        print(f"marker={lifted_marker(args.head, standing)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
