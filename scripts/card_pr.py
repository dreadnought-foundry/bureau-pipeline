#!/usr/bin/env python3
"""ONE predicate for "did this card produce a PR?" (DRE-2316, stdlib only).

THE BUG THIS EXISTS TO KILL. agent-task's Report step asked

    gh pr list --head "$BRANCH" --json url

and `gh pr list` defaults to `--state open`. On 2026-08-08 PR #137 for
DRE-2316 merged at 22:22:19; the Report step ran ten seconds later, could not
see the merged PR, posted "🪦 dead-run-requeue: agent died with no PR and no
blocker note", and requeued the card. A second agent was dispatched onto work
that had already shipped. The reconcile sweep had already learned this lesson
(`pr_for` passes `--state all`); the run's own report step never did.

Two call sites disagreeing is the whole failure. Per this repo's history a
guard that enumerates its call sites by hand always misses the one added
later, so the determination lives HERE and every caller asks it:

    has_work_pr(pr)   -> a PR counts as work when it is OPEN or MERGED
    find(card, ...)   -> the card's newest counting PR, or None

Properties every caller inherits:

  * `--state all`, always. A merged PR is a PR (that is the DRE-2316 bug).
  * A CLOSED-unmerged PR does NOT count. An abandoned attempt leaves the card
    requeueable, which is what the reconcile review-lane cap is built on
    (DRE-2034).
  * Attribution is confirmed with a \\b-anchored match on the card identifier
    in the head ref, so neither DRE-1343 (an empty --head filter returns the
    repo's newest open PR, which the step then claimed) nor DRE-2025 (DRE-142
    matching agent/DRE-1428-*) can come back through this seam.
  * The newest attempt wins (highest PR number): an older merged PR must never
    shadow a newer open one.
  * A read failure is NOT "no PR" — it raises PrLookupError, and the CLI exits
    3 so a caller can tell "definitely none" from "could not tell" (DRE-2034:
    a 403 parsed as emptiness yanked healthy cards around twice on
    2026-06-28).

CLI (what the workflows call):

    card_pr.py find <CARD> [--branch <B>] [--repo <owner/name>]
    card_pr.py find --branch <B> [--repo <owner/name>]      # card-less refs

    card_pr.py whose < record.json    # `ours`, `other` or `unsaid`

`find` prints "<STATE>\\t<URL>" when a counting PR exists, nothing when there is
definitively none. Exit 0 either way; exit 3 when the answer is unreadable.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess  # nosec B404 — fixed-arg gh calls, shell=False
import sys

OPEN = "OPEN"
MERGED = "MERGED"
# The states that mean "this card produced work". CLOSED (unmerged) is
# deliberately absent — see the module docstring.
WORK_STATES = (OPEN, MERGED)

# Minimal field set every caller needs. reconcile asks for more (comments,
# headRefOid) and passes its own; the shared matching does not depend on them.
PR_FIELDS = "number,url,headRefName,state"

_LIST_LIMIT = "30"


def head_search(identifier: str) -> str:
    """The search for a card's head branches, newest first: a search that names
    no order may leave the newest one past its end."""
    return f"head:agent/{identifier} sort:created-desc"


class PrLookupError(RuntimeError):
    """The PR list could not be read (403, rate limit, network, bad JSON).

    NEVER conflate with "no PR": acting on a fabricated emptiness is the
    DRE-2034 class of bug this type exists to keep separable.
    """


def pr_state(pr: dict | None) -> str:
    return ((pr or {}).get("state") or "").upper()


def has_work_pr(pr: dict | None) -> bool:
    """THE predicate. True when this card/branch has a PR that counts as work.

    A merged PR counts. This one line is the whole DRE-2316 fix: every
    "the agent died with no PR" decision must be `not has_work_pr(...)`.
    """
    return pr is not None and pr_state(pr) in WORK_STATES


def matches_card(head_ref: str | None, identifier: str) -> bool:
    """True iff `head_ref` carries THIS card id, word-anchored (DRE-2025)."""
    if not head_ref or not identifier:
        return False
    return re.search(rf"\b{re.escape(identifier)}\b", head_ref, re.IGNORECASE) is not None


OURS, OTHER, UNSAID = "ours", "other", "unsaid"


def whose(pr: dict | None) -> str:
    """Whose pull request this is, off `gh pr list`'s `isCrossRepository`
    (`whose_rest` is the same reading off a REST record):
    ours on a plain false, another's on a plain true. Anything else is unsaid,
    a blank and the word "false" included."""
    said = pr.get("isCrossRepository") if isinstance(pr, dict) else None
    return {False: OURS, True: OTHER}[said] if isinstance(said, bool) else UNSAID


def ours(pr: dict) -> bool:
    """Is this one of our own pull requests? A listing that does not say is
    unreadable (`PrLookupError`), never "no"."""
    said = whose(pr)
    if said == UNSAID:
        raise PrLookupError(
            f"PR #{pr.get('number')}: GitHub did not say whether it is our own")
    return said == OURS


def rest_branch(pull: dict) -> str:
    """The head branch a REST record names. One that names none is unreadable
    (`PrLookupError`), never "not the branch asked for"."""
    head = pull.get("head") if isinstance(pull, dict) else None
    ref = head.get("ref") if isinstance(head, dict) else None
    if not isinstance(ref, str) or not ref:
        number = pull.get("number") if isinstance(pull, dict) else None
        raise PrLookupError(f"PR #{number}: GitHub did not name its branch")
    return ref


def whose_rest(pull: dict | None) -> str:
    """`whose`, off the record GitHub's REST answers give: ours when its branch
    is in the repository it asks to merge into, another's when it is not, or
    when that repository is gone (`head.repo` is there, and null). A record
    that lacks either name is unsaid."""
    def part(record, key):
        return record.get(key) if isinstance(record, dict) else None

    def name(end):
        said = part(part(end, "repo"), "full_name")
        return said.strip().lower() if isinstance(said, str) else ""

    head, base = part(pull, "head"), name(part(pull, "base"))
    if not base or not isinstance(head, dict) or "repo" not in head:
        return UNSAID
    if head["repo"] is None:
        return OTHER
    if not name(head):
        return UNSAID
    return OURS if name(head) == base else OTHER


def ours_rest(pull: dict) -> bool:
    """`ours`, off a REST record. One that does not say is unreadable."""
    said = whose_rest(pull)
    if said == UNSAID:
        number = pull.get("number") if isinstance(pull, dict) else None
        raise PrLookupError(f"PR #{number}: GitHub did not say whether it is our own")
    return said == OURS


def full(prs: list[dict], limit: int = int(_LIST_LIMIT)) -> bool:
    """Is this listing at its `limit`, with a pull request in it that is not our
    own? Then ours may be past its end, and finding none is not "none"."""
    return len(prs) >= limit and any(whose(pr) == OTHER for pr in prs)


def our_own(prs: list[dict], limit: int = int(_LIST_LIMIT)) -> list[dict]:
    """The pull requests of one listing that are our own, in its order. Raises
    PrLookupError when one does not say, or when the listing is `full` and
    holds none of ours."""
    kept = [pr for pr in prs if ours(pr)]
    if not kept and full(prs, limit):
        raise PrLookupError("the listing is full and holds none of ours")
    return kept


def every_own(prs: list[dict], limit: int) -> list[dict]:
    """The pull requests of a listing of EVERY branch that are our own. Raises
    PrLookupError when one does not say, or when the listing is `full`: some of
    ours may be past its end, however many are in it."""
    kept = [pr for pr in prs if ours(pr)]
    if full(prs, limit):
        raise PrLookupError(f"the listing is full at {limit}, so some of ours may be missing")
    return kept


def newest(prs: list[dict]) -> dict | None:
    """The newest (highest-numbered) PR of a candidate list, or None."""
    return max(prs, key=lambda pr: pr.get("number") or 0) if prs else None


def _gh_json(args: list[str]) -> str:
    """Run a read-path `gh` command LOUDLY: rc != 0 raises PrLookupError."""
    p = subprocess.run(  # nosec B603 B607 — fixed-arg gh call, shell=False
        ["gh", *args], capture_output=True, text=True, check=False
    )
    if p.returncode != 0:
        raise PrLookupError(
            f"gh {' '.join(args)} failed rc={p.returncode}: {p.stderr.strip()[:400]}"
        )
    return p.stdout


def _list(args: list[str], *, repo: str | None, fields: str, run) -> list[dict]:
    cmd = ["pr", "list"]
    if repo:
        cmd += ["--repo", repo]
    if "isCrossRepository" not in fields.split(","):
        fields += ",isCrossRepository"
    # --state all: the DRE-2316 fix. Never rely on gh's default (open only).
    cmd += ["--state", "all", "--limit", _LIST_LIMIT, "--json", fields, *args]
    try:
        return json.loads(run(cmd) or "[]")
    except ValueError as e:  # unparseable payload is unreadable, not "none"
        raise PrLookupError(f"gh {' '.join(cmd)}: bad JSON: {e}") from e


def find(
    identifier: str | None = None,
    *,
    branch: str | None = None,
    repo: str | None = None,
    fields: str = PR_FIELDS,
    run=None,
) -> dict | None:
    """The newest COUNTING PR for a card (and/or an exact head branch).

    Lookup order — head branch first (cheap and exact), then the card search
    `head:agent/DRE-N` as a fallback for when the branch ref is gone (a merge
    deletes it) or never resolved locally. Candidates from either query must
    survive the same attribution confirm.

    Raises PrLookupError if any query could not be read, or came back `full`
    and the card's own was in neither.
    """
    run = run or _gh_json
    candidates: list[dict] = []
    if branch:
        candidates += _list(["--head", branch], repo=repo, fields=fields, run=run)
    cut_off = full(candidates)
    if identifier and not _matching(candidates, identifier, branch):
        searched = _list(
            ["--search", head_search(identifier)], repo=repo, fields=fields, run=run
        )
        cut_off = cut_off or full(searched)
        candidates += searched
    found = newest(_matching(candidates, identifier, branch))
    if found is None and cut_off:
        raise PrLookupError(f"{identifier or branch}: the listing is full and holds none of ours")
    return found


def _matching(prs: list[dict], identifier: str | None, branch: str | None) -> list[dict]:
    """Candidates of our own that BELONG to this card/branch and count as work.

    With an identifier the head ref must carry it (anchored). Without one —
    red-main-repair's `repair/*` refs have no card — the head ref must equal
    the requested branch exactly; a loose match there would let any PR through.
    """
    out = []
    for pr in prs:
        head = pr.get("headRefName") or ""
        owned = matches_card(head, identifier) if identifier else head == (branch or "")
        if owned and has_work_pr(pr) and ours(pr):
            out.append(pr)
    return out


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="card_pr.py", add_help=True)
    sub = parser.add_subparsers(dest="cmd")
    find_p = sub.add_parser("find", help="print '<STATE>\\t<URL>' for the card's PR")
    find_p.add_argument("card", nargs="?", default="")
    find_p.add_argument("--branch", default="")
    find_p.add_argument("--repo", default="")
    sub.add_parser("whose", help="a record on stdin: print ours, other or unsaid")
    if not argv:
        parser.print_usage()
        return 2
    ns = parser.parse_args(argv)
    if ns.cmd == "whose":
        try:
            print(whose(json.load(sys.stdin)))
        except ValueError:  # an empty or cut-off record says nothing
            print(UNSAID)
        return 0
    if ns.cmd != "find" or not (ns.card or ns.branch):
        parser.print_usage()
        return 2
    try:
        pr = find(ns.card or None, branch=ns.branch or None, repo=ns.repo or None)
    except PrLookupError as e:
        # Exit 3, printing NOTHING on stdout: "could not tell" must never be
        # read by a caller as "definitely no PR" (DRE-2034).
        print(f"card_pr: {e}", file=sys.stderr)
        return 3
    if pr:
        print(f"{pr_state(pr)}\t{pr.get('url') or ''}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
