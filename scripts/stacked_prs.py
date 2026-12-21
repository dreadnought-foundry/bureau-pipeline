#!/usr/bin/env python3
"""Which other pull requests' work a branch carries — the merge gate's stack
record (DRE-4103, widened by DRE-10779).

THE INCIDENT (2026-09-16 17:08 PT, agent-bureau). Three branches were
stacked, each built on the one below: #2582 (REQUEST_CHANGES) → #2583
(REQUEST_CHANGES) → #2585 (APPROVE), and #2585 was opened against `main`.
Merge Gate run 35165261547 read #2585's own verdicts, decided `merge`, and
the merge commit made all three heads reachable from `main` — so GitHub
marked the two rejected pull requests merged as well. Nobody merged them;
no gate run ever evaluated them. `linear-sync` closed all three cards Done.

The gate was right about the pull request it was given. It had no notion of
stacking at all: it never asked what ELSE the branch would bring into the
base. This module answers that, and `merge_gate.evaluate_stack` (condition
S) refuses the merge while any open pull request the branch carries lacks
an APPROVE bound to its own head.

"Carries" is read off GitHub's own records, never inferred:

  * The branch's commits are the `commits[]` of the three-dot compare
    `compare/{base}...{head}` the gate ALREADY fetches for content binding
    (DRE-2340) — exactly the commits a merge would bring into the base. The
    record is complete only when `total_commits` says so; a blipped (`{}`)
    or truncated (250-commit cap) record proves nothing (`branch_commits`
    returns None).
  * An open pull request is stacked under this one when its HEAD is one of
    those commits (`stacked_on`) — the case that makes GitHub mark it
    merged. A parent that has merged is no longer open, and a parent this
    branch targets directly (a properly retargeted stack) is its base, not
    one of its commits; neither is a blocker.

A BRANCH LONGER THAN THE COMPARE LISTS (DRE-10751). GitHub's compare
answers at most 250 commits. On 2026-12-14 3:38 PM PT DeltaSolv #304, a
design batch of 305 commits, approved, green and clean, read as truncated
and the gate held on UNKNOWN — a hold nothing would ever clear. The same
question has another answer that needs no commit list: an open pull
request's head is on this branch exactly when it is an ancestor of this
branch's head, which `compare/{its head}...{this head}` says with
`behind_by` 0. So when — and only when — the compare record is truncated,
the gatherer asks that once per other open pull request (`check_ancestry`)
and writes the answers into the record; read by hand that afternoon, 37
reads gave the exact answer. Any read that fails stops the check and is
written in, and the gate holds on it. One difference from the commit list,
on the safe side: a head that is already in the base also reads as
carried, so at worst such a pull request is asked for its own APPROVE.
That open-head reading is unchanged by DRE-10779 except for the one
narrowing of its listing named in THE RESIDUALS below.

REJECTED WORK ON A PULL REQUEST THAT HAS NOT MERGED (DRE-10779). On
2026-12-14 DeltaSolv #349 landed #348's rejected commit `2c3c6117` on
`main`: #348 had been closed one second before the gate looked, and its
head had moved on to the fix, so it was neither open nor a carried head.
The gate's reading now also asks, of every other pull request that has
not merged and shares history with this branch, open or closed, what the
critic sent back (R, its newest REQUEST_CHANGES), what it approved after
that (A) and where the pull request ended (H, its head), and
`merge_gate.rejected_reading` holds by the card's table. Every test is
one of four single commits — C's oldest, R, A and H — so no candidate is
too long to decide:

  * Candidates come from ONE GraphQL listing (`LISTING_QUERY`), newest
    update first, each with its oldest 100 commits (oldest first, so
    `nodes[0]` is C's oldest commit). A closed pull request counts only
    when updated at or after the cutoff — the oldest committer date of
    this branch's commits — and the listing stops at a page that passes
    the cutoff and holds nothing open. On a complete record the cutoff is
    the oldest date in its `commits[]`; on a truncated one it is never
    that list, because GitHub's unpaged compare lists the range's NEWEST
    250: `compare/<base>...<head>?per_page=1&page=1` answers the range's
    oldest commit, and its date is the cutoff. Confirmed on this repo on
    2026-12-21: `compare/1b214e7…...c0da385` lists 250 of 634 commits from
    2026-12-10T22:58:26Z, and the paged read answers `56cb7253`, dated
    2026-12-08T18:59:35Z. The GraphQL `commits` connection lists oldest
    first (#854: `9ee630c8` then `31d64ad2`, as REST does), and a closed
    pull request's commits stay readable after its branch is deleted
    (#854, `agent/DRE-6476-lost-push`, gone from the remote).
  * Whose thread is read: a candidate whose listed commits meet this
    branch's (complete record), or whose oldest commit is an ancestor of
    the head (truncated record, DRE-10751's read). On a complete record a
    candidate with more commits than its listed 100 (`totalCount`) that
    meets none of them is asked the same ancestor read, once: its shared
    commits may all lie past the window, and the window alone would
    decide it shares nothing. A merged pull request,
    this one, and a closed one filed from this pull request's own head
    branch (the same work filed again) are never candidates.
  * "Carries X" for the hold is a commit this merge would bring into the
    base. On a complete record that is membership in the three-dot
    compare's commits. On a truncated one it is the ancestor read AND
    `compare/<base>...<X>` answering `ahead` or `diverged` — `behind` or
    `identical` (confirmed on this repo for a merged commit and for `main`
    itself) is already in the base. So, unlike the open-head reading, the
    rejected-carry reading leaves out a commit already in the base: a
    rejected commit `main` already holds would otherwise hold every later
    long branch, and nothing could lift that hold.

THE RESIDUALS, named rather than left to be found: a parent that moved on
after the child branched (a fix pushed onto it) and was never sent back
has a head the child does not carry, so the child's copy of the parent's
OLDER commits is not seen here; a pull request whose commits are not one
chain; a pull request force-pushed after its rejection, so that its current
oldest commit is no longer one R reaches (the branch can then carry R
without sharing history with C's current commits); and a pull request
whose oldest commit is already in the base while a later commit before R
is not, which the branch can carry without carrying R.

One more, on the open-head reading: `open_prs` is no longer every open
pull request. The REST listing it replaced enumerated them all; the
GraphQL listing stops at a page that holds nothing open and passes the
cutoff, so an open pull request last updated before this branch's oldest
commit is absent from the record. It cannot be a parent the branch
carries: a head that is one of this branch's commits was committed at or
after the cutoff, and its pull request was updated when that head was
pushed, later still (clock skew aside). What it can drop is the
over-strict case above — a head already in the base reading as carried on
the longer check — where losing the hold is the right answer.

The gatherer is the one seam here that touches the network. It never
raises and never fails the gate's step: an unreadable read is written INTO
the record, and the gate HOLDS on it — never "there are no open pull
requests" on the strength of a listing that failed. A failed listing page,
cutoff, ancestor or base read, or a candidate's unreadable thread, holds as
UNKNOWN; so does a record that cannot say what this branch carries (a
blipped compare) once the listing names any other pull request that has
not merged. Every read is counted, and `gather` prints the counts on one
`stack-read:` line (`TAG`).

Record shape (what the merge gate's `gather` writes and `read_stack`
reads):

    {"readable": true,
     "open_prs": [{"number": 2582, "head_sha": "<40-hex>"}, …],
     "comments": {"2582": <gh api --paginate --slurp pages> | null, …},
     "ancestry": {"head_sha": "<40-hex>", "reads": 37,
                  "checked": {"2582": true, …}, "failed": null | "<why>"},
     "rejected": {"head_sha": "<40-hex>" | null, "cutoff": "<ISO>" | null,
                  "failed": null | "<why>",
                  "candidates": [{"number": 348, "state": "closed",
                                  "head_ref": "<branch>",
                                  "head_sha": "<40-hex>",
                                  "oldest": "<40-hex>"}, …],
                  "carries": {"<40-hex>": true, …}},
     "reads": {"open": 3, "closed_unmerged": 1, "github_reads": 2,
               "carrying_rejected": [348]}}

`open_prs` holds open pull requests only — the listing's, with this one
among them — so `stacked_on` never treats a closed one's head as a parent.
`ancestry` is present only when the compare record was truncated and the
longer check ran: `checked` maps each other open pull request to whether
this branch carries its head, `reads` is what the check cost, and `failed`
names the read that failed (the check stops there). `rejected.candidates`
are the pull requests whose thread was read for the widened reading;
`carries` answers point 4's reads, on a truncated record only.

`comments` holds a thread only for a pull request this branch carries or
shares history with — an unstacked branch, the ordinary case, costs one
listing read per page and no thread (plus one ancestor read for each
candidate longer than its listed window). `null` is a thread the gatherer could
not read. `{"readable": false, "detail": …}` is a listing it could not
read. A record with no `rejected` entry is the pre-DRE-10779 shape, and the
gate reads only open heads from it.

THE SECOND CALLER (DRE-10760). `conflict-check` asks only the open-head
question before the fix agent's conflict round merges a pull request's
base into it: a branch that carries another open pull request's head is
not merged, so that work is never left half-merged. A closed pull request
is not a parent a round can wait for, so it reads exactly what it read
before DRE-10779: the REST listing of open pull requests
(`gather_stack(…, read_threads=False)`), `branch_commits` and `stacked_on`
— no GraphQL listing, no cutoff, no closed candidate and no thread — and
answers `clear`, `stacked` or `unknown` for scripts/resolve_fix_pr.sh to
source.
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import sys
from dataclasses import dataclass, field
from datetime import datetime

# The gh seam is stranded_fix's — one wrapper that turns every failure into
# `(None, detail)` rather than an exception, the contract this gatherer
# needs too. A second copy is how two readers of one API drift.
from stranded_fix import _gh  # noqa: F401  (patched in tests)

_SHA_LEN = 40

#: The tag of the one line every `gather` prints (DRE-10779):
#: `stack-read: open=<n> closed without merging=<n> reads=<n>
#: carrying rejected=<#list|none>` — the same four values as the record's
#: `reads` object. config/proof-reach.json holds this printer to its entry.
TAG = "stack-read:"


def stack_read_line(reads: dict) -> str:
    """The `stack-read:` line for a record's `reads` object."""
    carrying = ", ".join(f"#{n}" for n in reads.get("carrying_rejected") or [])
    return (f"{TAG} open={reads.get('open', 0)} "
            f"closed without merging={reads.get('closed_unmerged', 0)} "
            f"reads={reads.get('github_reads', 0)} "
            f"carrying rejected={carrying or 'none'}")


@dataclass(frozen=True)
class Stack:
    """The stack record as the merge gate sees it.

    `readable` False is the fail-closed state and carries `detail`, so the
    run log and the hold say WHY nothing could be proved. `open_prs` is
    `((number, head_sha), …)` for every open pull request in the repo;
    `comments` maps a stacked pull request's number to its comment pages,
    or to None when its thread could not be read.
    """

    readable: bool = True
    open_prs: tuple = ()
    comments: dict = field(default_factory=dict)
    detail: str = ""
    ancestry: "Ancestry | None" = None
    rejected: "Rejected | None" = None


@dataclass(frozen=True)
class Candidate:
    """Another pull request that has not merged and shares history with
    this branch (DRE-10779): `state` is `open` or `closed`, `head_sha` its
    final head (H), `oldest` its oldest commit."""

    number: int
    state: str
    head_ref: str
    head_sha: str
    oldest: "str | None"


@dataclass(frozen=True)
class Rejected:
    """The widened reading's record (DRE-10779). `candidates` are the pull
    requests whose thread was read for it; `carries` answers, on a
    truncated record only, whether this merge would bring a commit into the
    base (point 4); `failed` says why the reading cannot be proved, and the
    gate holds on it. `head_sha` is the head the reads were made for."""

    head_sha: "str | None"
    failed: "str | None"
    candidates: tuple
    carries: dict


@dataclass(frozen=True)
class Ancestry:
    """The longer check's answers (DRE-10751): `checked` maps a pull
    request's number to whether this branch carries its head, `reads` is
    how many reads it cost, and `failed` says why it stopped, if it did.
    `head_sha` is the head it was asked about, so the gate can refuse an
    answer for any other."""

    head_sha: str
    reads: int
    checked: dict
    failed: str | None = None


def _unreadable(detail: str) -> Stack:
    return Stack(readable=False, detail=detail)


def own_number(pr_number):
    """The pull request's own number, or None when it is not one — the one
    rule the gatherer and the gate both read it by."""
    try:
        return int(pr_number)
    except (TypeError, ValueError):
        return None


def read_stack(payload) -> Stack:
    """Parse the record `gather` writes. Anything that is not provably a
    stack record reads as UNREADABLE, which the gate holds on."""
    if not isinstance(payload, dict):
        return _unreadable("the stack record is not an object")
    if not payload.get("readable"):
        return _unreadable(str(payload.get("detail")
                               or "the stack record says it could not be read"))
    listed = payload.get("open_prs")
    if not isinstance(listed, list):
        return _unreadable("the stack record carries no open pull request list")
    open_prs = []
    for item in listed:
        number = item.get("number") if isinstance(item, dict) else None
        head = item.get("head_sha") if isinstance(item, dict) else None
        if (not isinstance(number, int) or isinstance(number, bool)
                or not isinstance(head, str) or len(head) != _SHA_LEN):
            return _unreadable("the stack record carries a shapeless pull request")
        open_prs.append((number, head))
    raw = payload.get("comments") or {}
    if not isinstance(raw, dict):
        return _unreadable("the stack record's comment threads are not a map")
    comments = {}
    for key, pages in raw.items():
        try:
            comments[int(key)] = pages
        except (TypeError, ValueError):
            return _unreadable("the stack record names a thread with no number")
    ancestry = None
    if "ancestry" in payload:
        ancestry = _read_ancestry(payload["ancestry"])
        if ancestry is None:
            return _unreadable("the stack record's ancestry check is shapeless")
    rejected = None
    if "rejected" in payload:
        rejected = _read_rejected(payload["rejected"])
        if rejected is None:
            return _unreadable("the stack record's rejected-carry reading "
                               "is shapeless")
    return Stack(open_prs=tuple(open_prs), comments=comments,
                 ancestry=ancestry, rejected=rejected)


def _is_sha(value) -> bool:
    return isinstance(value, str) and len(value) == _SHA_LEN


def _read_rejected(raw):
    """The `rejected` entry (DRE-10779), or None when it is not provably
    one."""
    if not isinstance(raw, dict):
        return None
    head, failed = raw.get("head_sha"), raw.get("failed")
    listed, carries = raw.get("candidates"), raw.get("carries")
    if (not (head is None or _is_sha(head))
            or not (failed is None or isinstance(failed, str))
            or not isinstance(listed, list) or not isinstance(carries, dict)):
        return None
    candidates = []
    for item in listed:
        if not isinstance(item, dict):
            return None
        number, state = item.get("number"), item.get("state")
        oldest = item.get("oldest")
        if (not _is_count(number) or state not in ("open", "closed")
                or not isinstance(item.get("head_ref"), str)
                or not _is_sha(item.get("head_sha"))
                or not (oldest is None or _is_sha(oldest))):
            return None
        candidates.append(Candidate(number, state, item["head_ref"],
                                    item["head_sha"], oldest))
    if not all(_is_sha(k) and isinstance(v, bool) for k, v in carries.items()):
        return None
    return Rejected(head_sha=head, failed=failed or None,
                    candidates=tuple(candidates), carries=dict(carries))


def _is_count(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _read_ancestry(raw):
    """The `ancestry` entry, or None when it is not provably one."""
    if not isinstance(raw, dict):
        return None
    head, reads = raw.get("head_sha"), raw.get("reads")
    checked, failed = raw.get("checked"), raw.get("failed")
    if (not isinstance(head, str) or len(head) != _SHA_LEN
            or not _is_count(reads) or not isinstance(checked, dict)
            or not (failed is None or isinstance(failed, str))):
        return None
    answers = {}
    for key, carried in checked.items():
        if not isinstance(carried, bool):
            return None
        try:
            answers[int(key)] = carried
        except (TypeError, ValueError):
            return None
    return Ancestry(head_sha=head, reads=reads, checked=answers,
                    failed=failed or None)


def truncated(compare) -> bool:
    """True when the compare record is a real one whose commit list GitHub
    cut short — more commits on the branch than it listed. A blip (`{}`) is
    not truncated: it is no record at all."""
    if not isinstance(compare, dict):
        return False
    commits, total = compare.get("commits"), compare.get("total_commits")
    return (isinstance(commits, list) and _is_count(total)
            and total > len(commits))


def branch_commits(compare):
    """Every commit a merge of this branch would bring into its base — the
    `commits[]` of the three-dot compare record — or None when the record
    cannot prove it is complete (a `{}` blip, a missing or non-integer
    `total_commits`, or GitHub's 250-commit cap truncating the list)."""
    if not isinstance(compare, dict):
        return None
    commits = compare.get("commits")
    total = compare.get("total_commits")
    if (not isinstance(commits, list) or not isinstance(total, int)
            or isinstance(total, bool) or len(commits) != total):
        return None
    shas = {c.get("sha") for c in commits if isinstance(c, dict)}
    if None in shas or len(shas) != total:
        return None
    return frozenset(shas)


def stacked_on(open_prs, pr_number, commits) -> list:
    """`[(number, head_sha), …]` of the OTHER open pull requests whose head
    this branch carries, in number order. One implementation, read by the
    gatherer (to know whose threads to fetch) and by the gate (to know whose
    verdicts to ask for) — if the two ever disagreed, the pull request the
    gate found and the gatherer did not would read UNKNOWN and hold."""
    own = own_number(pr_number)
    return sorted(
        (number, head) for number, head in open_prs
        if number != own and head in commits
    )


def carried_by_ancestry(open_prs, pr_number, checked) -> list:
    """`[(number, head_sha), …]` of the OTHER open pull requests the longer
    check found on this branch, in number order — `stacked_on`'s answer for
    a branch the compare could not list. Read by the gatherer and the gate
    alike, for the same reason `stacked_on` is."""
    own = own_number(pr_number)
    return sorted(
        (number, head) for number, head in open_prs
        if number != own and checked.get(number) is True
    )


def check_ancestry(repo: str, pr_number, open_prs, head_sha: str,
                   gh=None) -> dict:
    """The longer check (DRE-10751): for each OTHER open pull request, is
    its head an ancestor of `head_sha`? One read each,
    `compare/{its head}...{head_sha}`, whose `behind_by` is 0 exactly when
    it is. Stops at the first read that fails or answers anything but a
    count, and says which. Never raises. `gh` is the counted reader the
    gatherer passes (DRE-10779); `_gh` otherwise."""
    gh = gh or _gh
    own = own_number(pr_number)
    record = {"head_sha": head_sha, "reads": 0, "checked": {}, "failed": None}
    for number, head in open_prs:
        if number == own:
            continue
        record["reads"] += 1
        out, detail = gh([
            "api", f"repos/{repo}/compare/{head}...{head_sha}",
            "--jq", ".behind_by",
        ])
        behind = None
        if out is not None:
            try:
                behind = json.loads(out)
            except ValueError:
                behind = None
        if not _is_count(behind):
            # `_gh` answers (None, "") when `gh` exits non-zero having
            # written nothing — a failed read all the same, never a crash.
            if detail:
                why = detail
            elif out is None:
                why = "the read failed with no detail"
            else:
                why = f"answered {out.strip()!r}"
            record["failed"] = f"#{number}: {why}"
            return record
        record["checked"][str(number)] = behind == 0
    return record


def gather_stack(repo: str, pr_number, compare, head_sha=None,
                 read_threads=True, qa_login=None) -> dict:
    """The record merge-gate.yml hands `--stack-file`.

    The merge gate's call (`read_threads=True`, the default) is the
    widened reading (DRE-10779, `_gather_rejected`): one GraphQL listing of
    the repo's pull requests, paged by the cutoff, plus one thread read per
    pull request this branch carries or shares history with. When the
    compare record is truncated and the head is known, the longer check
    adds one ancestor read per other open pull request (DRE-10751), and the
    rejected-carry reads of point 4. Never raises.

    `read_threads=False` is the conflict-round check (DRE-10760): today's
    REST listing of the open pull requests and nothing else — no closed
    candidate, no cutoff, no compare record and no thread. A closed pull
    request is not a parent a conflict round can wait for.
    """
    if read_threads:
        return _gather_rejected(repo, pr_number, compare, head_sha, qa_login)
    return _open_listing(repo)


def _open_listing(repo: str) -> dict:
    """Today's REST listing of the open pull requests, every page — the
    conflict round's whole read (DRE-10760), unchanged by DRE-10779."""
    out, detail = _gh([
        "api", "--paginate", f"repos/{repo}/pulls?state=open&per_page=100",
        "--jq", ".[] | {number, head_sha: .head.sha}",
    ])
    if out is None:
        return {"readable": False,
                "detail": f"listing the open pull requests failed: {detail}"}
    open_prs = []
    for line in out.splitlines():
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except ValueError:
            return {"readable": False,
                    "detail": "the open pull request listing was unparseable"}
        if not isinstance(item, dict):
            return {"readable": False,
                    "detail": "the open pull request listing was unparseable"}
        open_prs.append(item)
    # The conflict-round check wants the listing alone; read_stack holds on
    # a shapeless one.
    return {"readable": True, "open_prs": open_prs, "comments": {}}


# --------------------------------------------------------------------------- #
# the widened reading: rejected work on a pull request that has not merged   #
# (DRE-10779)                                                                 #
# --------------------------------------------------------------------------- #

#: The candidate listing — every pull request, newest update first, with its
#: oldest commits (the connection lists oldest first, so `nodes[0]` is the
#: oldest whatever `totalCount` is). The gated pull request's own head
#: branch rides on the same read: a closed pull request filed from it is the
#: same work filed again.
LISTING_QUERY = (
    "query($owner: String!, $name: String!, $pr: Int!, $cursor: String) { "
    "repository(owner: $owner, name: $name) { "
    "pullRequest(number: $pr) { headRefName } "
    "pullRequests(first: 100, after: $cursor, "
    "orderBy: {field: UPDATED_AT, direction: DESC}) { "
    "pageInfo { hasNextPage endCursor } "
    "nodes { number state merged headRefName headRefOid updatedAt "
    "commits(first: 100) { totalCount nodes { commit { oid } } } } } } }"
)

#: A base read's answers (point 4): the commit is one this merge brings into
#: the base, or it is already there.
_AHEAD_OF_BASE = frozenset({"ahead", "diverged"})
_IN_BASE = frozenset({"behind", "identical"})


def _when(text):
    """An ISO-8601 time as GitHub writes it, or None."""
    if not isinstance(text, str):
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None


def _complete_cutoff(compare):
    """The oldest committer date among a complete record's commits, or None
    when one carries no readable date — then every page is read and every
    closed pull request is a candidate, which costs reads and never misses
    one."""
    dates = [_when(((c.get("commit") or {}).get("committer") or {}).get("date"))
             for c in compare.get("commits") or []]
    if not dates or None in dates:
        return None
    return min(dates)


def _listing_page(out):
    """`(own head ref, nodes, has next, cursor)` from one GraphQL page, or
    None when the answer is not provably a listing."""
    try:
        doc = json.loads(out)
    except ValueError:
        return None
    if not isinstance(doc, dict) or doc.get("errors"):
        return None
    repo = (doc.get("data") or {}).get("repository") if isinstance(
        doc.get("data"), dict) else None
    if not isinstance(repo, dict):
        return None
    conn = repo.get("pullRequests")
    if not isinstance(conn, dict):
        return None
    nodes, info = conn.get("nodes"), conn.get("pageInfo")
    if not isinstance(nodes, list) or not isinstance(info, dict):
        return None
    for n in nodes:
        commits = n.get("commits") if isinstance(n, dict) else None
        if (not isinstance(n, dict) or not _is_count(n.get("number"))
                or not isinstance(n.get("state"), str)
                or not isinstance(n.get("merged"), bool)
                or not isinstance(n.get("headRefName"), str)
                or not isinstance(n.get("headRefOid"), str)
                or len(n["headRefOid"]) != _SHA_LEN
                or not isinstance(commits, dict)
                or not isinstance(commits.get("nodes"), list)):
            return None
    own = repo.get("pullRequest")
    own_ref = own.get("headRefName") if isinstance(own, dict) else None
    return own_ref, nodes, info.get("hasNextPage") is True, info.get("endCursor")


def _oids(node) -> list:
    return [((c or {}).get("commit") or {}).get("oid")
            for c in node["commits"]["nodes"]]


def _longer_than_listed(node) -> bool:
    """Does the candidate have commits past the listing's 100-commit window?
    An unreadable `totalCount` says yes: the window may not show them."""
    total = node["commits"].get("totalCount")
    return not _is_count(total) or total > len(node["commits"]["nodes"])


def _candidate(node) -> dict:
    oids = _oids(node)
    return {"number": node["number"],
            "state": "open" if node["state"] == "OPEN" else "closed",
            "head_ref": node["headRefName"], "head_sha": node["headRefOid"],
            "oldest": oids[0] if oids else None}


class _Reads:
    """`_gh`, counted — the `reads` object's `github_reads`."""

    def __init__(self):
        self.count = 0

    def __call__(self, args):
        self.count += 1
        return _gh(args)


def _read_thread(gh, repo, number):
    thread, detail = gh([
        "api", "--paginate", "--slurp",
        f"repos/{repo}/issues/{number}/comments?per_page=100",
    ])
    pages = None
    if thread is not None:
        try:
            pages = json.loads(thread)
        except ValueError:
            pages = None
    if pages is None:
        print(f"stacked_prs: #{number}'s thread unreadable: {detail}",
              file=sys.stderr)
    return pages


def _one_value(gh, path, jq):
    """One `--jq` value off one read, or `(None, why)`."""
    out, detail = gh(["api", path, "--jq", jq])
    value = (out or "").strip()
    if out is None or not value or value == "null":
        return None, detail or (f"answered {value!r}" if out is not None
                                else "the read failed with no detail")
    return value, None


def _gather_rejected(repo, pr_number, compare, head_sha, qa_login) -> dict:
    """The merge gate's record (DRE-10779). Never raises."""
    gh = _Reads()
    counts = {"open": 0, "closed_unmerged": 0, "github_reads": 0,
              "carrying_rejected": []}
    own = own_number(pr_number)
    qa_login = qa_login if qa_login is not None else os.environ.get("QA_LOGIN", "")
    head_ok = isinstance(head_sha, str) and len(head_sha) == _SHA_LEN
    commits = branch_commits(compare)
    is_truncated = commits is None and truncated(compare)
    base_sha = ((compare or {}).get("base_commit") or {}).get("sha") if isinstance(
        compare, dict) else None
    rejected = {"head_sha": head_sha if head_ok else None, "cutoff": None,
                "failed": None, "candidates": [], "carries": {}}

    def done(record):
        counts["github_reads"] = gh.count
        record["reads"] = counts
        return record

    # The cutoff: a pull request this branch carries a commit of was last
    # updated no earlier than this branch's oldest commit (point 1). `mode`
    # says how the listing is read: `cutoff`, or `all` pages when a complete
    # record's dates cannot be read, or `open` (no closed candidate) when
    # the branch carries nothing or the cutoff read failed. `undecided` is
    # a record that cannot say what this branch carries: any candidate it
    # lists cannot be decided, so the first one stops the listing and holds.
    cutoff, undecided = None, None
    if own is None:
        mode, undecided = "all", "the pull request's own number is not a number"
    elif commits is not None:
        if not commits:
            mode = "open"         # it carries nothing, so no closed work
        else:
            cutoff = _complete_cutoff(compare)
            mode = "cutoff" if cutoff else "all"
    elif not is_truncated:
        mode, undecided = "all", ("the record of this branch's commits is "
                                  "missing or incomplete")
    elif not head_ok or not _is_sha(base_sha):
        mode, undecided = "all", ("the compare record is truncated and its "
                                  "head or base is unknown")
    else:
        # GitHub's unpaged compare lists the range's NEWEST 250; paged, its
        # first page holds the oldest commit.
        value, why = _one_value(
            gh, f"repos/{repo}/compare/{base_sha}...{head_sha}?per_page=1&page=1",
            ".commits[0].commit.committer.date")
        cutoff = _when(value)
        mode = "cutoff"
        if cutoff is None:
            rejected["failed"] = f"the cutoff read failed: {why or value}"
            mode = "open"
    if cutoff is not None:
        rejected["cutoff"] = cutoff.isoformat().replace("+00:00", "Z")

    # The listing, paged until a page passes the cutoff with nothing open.
    owner, _, name = repo.partition("/")
    open_prs, candidates, own_ref, cursor = [], [], None, None
    while True:
        args = ["api", "graphql", "-f", f"query={LISTING_QUERY}",
                "-f", f"owner={owner}", "-f", f"name={name}",
                "-F", f"pr={own if own is not None else 0}"]
        if cursor:
            args += ["-f", f"cursor={cursor}"]
        out, detail = gh(args)
        page = None if out is None else _listing_page(out)
        if page is None:
            why = (f"listing the pull requests failed: {detail}" if out is None
                   else "the pull request listing was unparseable")
            return done({"readable": False, "detail": why})
        ref, nodes, more, cursor = page
        own_ref = own_ref or ref or ""
        any_open = False
        for node in nodes:
            is_open = node["state"] == "OPEN"
            any_open = any_open or is_open
            if is_open:
                counts["open"] += 1
                open_prs.append({"number": node["number"],
                                 "head_sha": node["headRefOid"]})
            elif not node["merged"]:
                counts["closed_unmerged"] += 1
            if node["number"] == own or node["merged"]:
                continue
            if not is_open:
                # A closed pull request filed from this one's own head
                # branch is this work filed again; its review covers it.
                if (mode == "open" or node["state"] != "CLOSED"
                        or node["headRefName"] == own_ref):
                    continue
                updated = _when(node.get("updatedAt"))
                if mode == "cutoff" and updated is not None and updated < cutoff:
                    continue
            candidates.append(node)
        if undecided and candidates:
            rejected["failed"] = (f"{undecided}, so #{candidates[0]['number']} "
                                  "cannot be decided")
            mode, candidates = "open", []
        if not more or not cursor:
            break
        if any_open or mode == "all":
            continue
        if mode == "open":
            break
        last = _when(nodes[-1].get("updatedAt")) if nodes else None
        if last is not None and last < cutoff:
            break

    record = {"readable": True, "open_prs": open_prs, "comments": {},
              "rejected": rejected}
    parsed = read_stack(record)
    if not parsed.readable:
        return done(record)  # the gate holds on it, and says why

    # Today's reading (DRE-4103, DRE-10751): open heads this branch carries.
    carried_heads, ancestors = [], {}
    others_open = any(n != own for n, _ in parsed.open_prs)
    if commits is not None:
        carried_heads = stacked_on(parsed.open_prs, pr_number, commits)
    elif is_truncated and head_ok and others_open:
        ancestry = check_ancestry(repo, pr_number, parsed.open_prs, head_sha,
                                  gh=gh)
        record["ancestry"] = ancestry
        if ancestry["failed"]:
            if not rejected["failed"]:
                rejected["failed"] = "the longer check failed"
            return done(record)  # the gate holds on the failed read
        checked = {int(n): c for n, c in ancestry["checked"].items()}
        carried_heads = carried_by_ancestry(parsed.open_prs, pr_number, checked)
        heads = dict(parsed.open_prs)
        for number, carried in checked.items():
            ancestors[heads[number]] = carried

    def is_ancestor(sha):
        """Is `sha` on this branch (DRE-10751's read)? None when unread."""
        if sha not in ancestors:
            value, why = _one_value(gh, f"repos/{repo}/compare/{sha}...{head_sha}",
                                    ".behind_by")
            try:
                behind = json.loads(value) if value is not None else None
            except ValueError:
                behind = None
            if not _is_count(behind):
                rejected["failed"] = f"the ancestor read on {sha[:8]} failed: {why or value}"
                return None
            ancestors[sha] = behind == 0
        return ancestors[sha]

    # Who shares history with this branch decides whose thread is read.
    sharing = []
    if not rejected["failed"]:
        for node in candidates:
            oids = _oids(node)
            shares = commits is not None and any(oid in commits for oid in oids)
            if not shares and (commits is None or _longer_than_listed(node)):
                # Past the window, or with no commit list to meet: the
                # oldest commit is on this branch exactly when the branch
                # shares the candidate's history (one chain).
                oldest = (oids or [None])[0]
                if not oldest or not head_ok:
                    if commits is not None:
                        rejected["failed"] = (
                            f"#{node['number']} has more commits than the "
                            "listing shows, and its oldest commit or this "
                            "head is unknown")
                        break
                    shares = False
                else:
                    shares = is_ancestor(oldest)
                if rejected["failed"]:
                    break
            if shares:
                sharing.append(node)
    rejected["candidates"] = [_candidate(n) for n in sharing]

    for number in sorted({n for n, _ in carried_heads}
                         | {n["number"] for n in sharing}):
        record["comments"][str(number)] = _read_thread(gh, repo, number)

    if rejected["failed"] or not sharing:
        return done(record)
    # With no login (a reading by hand), any author's verdict line steers
    # the reads and the counts. The gate re-reads every thread with the
    # critic's login, and a commit it needs that was not read holds.
    qa_login = qa_login or None

    import merge_gate  # the verdict reads live there; it imports this module

    if is_truncated:
        # Point 4: carried means on this branch AND not already in the base.
        for cand in rejected["candidates"]:
            pages = record["comments"].get(str(cand["number"]))
            try:
                marks = merge_gate.rejected_marks(pages, qa_login)
            except ValueError:
                continue  # the gate reads the thread as UNKNOWN
            for sha in merge_gate.rejected_shas(Candidate(**cand), *marks):
                if sha in rejected["carries"]:
                    continue
                on_branch = is_ancestor(sha)
                if on_branch is None:
                    return done(record)
                if not on_branch:
                    rejected["carries"][sha] = False
                    continue
                value, why = _one_value(
                    gh, f"repos/{repo}/compare/{base_sha}...{sha}", ".status")
                if value in _AHEAD_OF_BASE or value in _IN_BASE:
                    rejected["carries"][sha] = value in _AHEAD_OF_BASE
                else:
                    rejected["failed"] = (f"the base read on {sha[:8]} failed: "
                                          f"{why or value}")
                    return done(record)

    stack = read_stack(record)
    if stack.readable and stack.rejected is not None:
        carries = merge_gate.carries_reader(commits, stack.rejected)
        for cand in stack.rejected.candidates:
            reading = merge_gate.rejected_reading(
                cand, stack.comments.get(cand.number), qa_login, carries)
            if reading and not reading.startswith("UNKNOWN"):
                counts["carrying_rejected"].append(cand.number)
    return done(record)


#: What a `STACK_DETAIL` may carry. The detail is sourced by
#: resolve_fix_pr.sh and quoted into a pull request comment, and part of it
#: is `gh`'s own error text, so anything else becomes a space.
_DETAIL_CHARS = frozenset(
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
    " .,:;()/#_-=+?%'")
_DETAIL_MAX = 160


def _detail(text) -> str:
    clean = "".join(ch if ch in _DETAIL_CHARS else " " for ch in str(text))
    clean = " ".join(clean.split())[:_DETAIL_MAX].strip()
    return clean or "no detail"


def conflict_check(repo: str, pr_number, base_ref: str, head_sha: str) -> dict:
    """The conflict round's question (DRE-10760): does this branch carry the
    head of another open pull request?

    THE INCIDENT (2026-12-14, DeltaSolv). PR #315 was stacked on PR #303,
    still open. A conflict round merged `main` into #315, `main` did not
    have #303's work, and the round pushed a result that did not compile.

    Exactly one answer, as the `STACK*` values `conflict-check` writes:

      * `{"STACK": "clear"}` — no other open pull request's head is one of
        the branch's commits, including when nothing else is open (then the
        compare record is never read, as in the merge gate).
      * `{"STACK": "stacked", "STACK_ON": "303,410"}` — the parents,
        ascending.
      * `{"STACK": "unknown", "STACK_DETAIL": …}` — the listing failed or
        was unparseable, or the compare record was unreadable or truncated
        while another pull request is open. Never read as "clear".

    The listing is `gather_stack`'s, with thread reads off; the parents are
    `stacked_on`'s over `branch_commits` of `compare/{base_ref}...{head_sha}`,
    the same reading the merge gate's condition S makes. Never raises: a
    crash in the reader is `unknown`.
    """
    try:
        stack = read_stack(gather_stack(repo, pr_number, None,
                                        read_threads=False))
        if not stack.readable:
            return {"STACK": "unknown", "STACK_DETAIL": _detail(stack.detail)}
        own = str(pr_number)
        if not [n for n, _ in stack.open_prs if str(n) != own]:
            return {"STACK": "clear"}
        out, detail = _gh(["api", f"repos/{repo}/compare/{base_ref}...{head_sha}"])
        compare = None
        if out is not None:
            try:
                compare = json.loads(out)
            except ValueError:
                compare = None
        commits = branch_commits(compare)
        if commits is None:
            why = (f"reading the compare record failed: {detail}" if out is None
                   else "the compare record is unreadable or truncated")
            return {"STACK": "unknown", "STACK_DETAIL": _detail(why)}
        parents = stacked_on(stack.open_prs, pr_number, commits)
        if not parents:
            return {"STACK": "clear"}
        return {"STACK": "stacked",
                "STACK_ON": ",".join(str(n) for n, _ in parents)}
    except Exception as exc:  # noqa: BLE001 — the contract is "never raises"
        return {"STACK": "unknown",
                "STACK_DETAIL": _detail(f"the stack reader crashed: "
                                        f"{type(exc).__name__}")}


def _cmd_conflict_check(args) -> int:
    answer = conflict_check(args.repo, args.pr, args.base_ref, args.head_sha)
    lines = []
    for key in ("STACK", "STACK_ON", "STACK_DETAIL"):
        if key in answer:
            value = answer[key]
            # Words and comma-joined numbers go out bare; the detail is
            # already reduced to _DETAIL_CHARS, and quoted on top.
            lines.append(f"{key}={shlex.quote(value)}")
    try:
        with open(args.env_out, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
    except OSError as exc:
        print(f"stacked_prs: could not write {args.env_out}: {exc}",
              file=sys.stderr)
    print("stacked_prs: conflict round on #{}: {}".format(
        args.pr, " ".join(lines)))
    return 0


def _cmd_gather(args) -> int:
    try:
        with open(args.compare_file, encoding="utf-8") as fh:
            compare = json.load(fh)
    except (OSError, ValueError):
        compare = None
    record = gather_stack(args.repo, args.pr, compare,
                          head_sha=args.head_sha or None,
                          qa_login=args.qa_login)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(record, fh)
    print(stack_read_line(record.get("reads") or {}))
    failed = (record.get("rejected") or {}).get("failed")
    if failed:
        print(f"stacked_prs: the rejected-carry reading cannot be proved — "
              f"{failed}")
    ancestry = record.get("ancestry")
    if ancestry:
        print(f"stacked_prs: the compare record is truncated — the longer "
              f"check cost {ancestry['reads']} reads"
              + (f" and failed at {ancestry['failed']}"
                 if ancestry["failed"] else ""))
    if record.get("readable"):
        print(f"stacked_prs: {len(record['open_prs'])} open pull request(s); "
              f"stacked under #{args.pr}: "
              f"{', '.join('#' + n for n in record['comments']) or 'none'}")
    else:
        print(f"stacked_prs: stack unreadable — {record.get('detail')}")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    gather = sub.add_parser("gather", help="write the merge gate's stack record")
    gather.add_argument("--repo", required=True)
    gather.add_argument("--pr", required=True)
    gather.add_argument("--compare-file", required=True,
                        help="the compare record the gate already fetched "
                             "(compare/{base}...{head}) — its commits[] are "
                             "what this branch carries")
    gather.add_argument("--head-sha", default="",
                        help="the head the compare record was read for; "
                             "when that record is truncated, each other "
                             "open pull request's head is checked as its "
                             "ancestor (DRE-10751)")
    gather.add_argument("--qa-login", default=None,
                        help="the critic's login, whose verdicts name the "
                             "rejected commits (DRE-10779); defaults to "
                             "$QA_LOGIN, which the merge gate's step sets")
    gather.add_argument("--out", required=True)
    gather.set_defaults(fn=_cmd_gather)
    check = sub.add_parser(
        "conflict-check",
        help="answer clear, stacked or unknown for a conflict round "
             "(DRE-10760); always exits 0")
    check.add_argument("--repo", required=True)
    check.add_argument("--pr", required=True)
    check.add_argument("--base-ref", required=True,
                       help="the pull request's own baseRefName")
    check.add_argument("--head-sha", required=True)
    check.add_argument("--env-out", required=True,
                       help="where the STACK= lines go, sourced by "
                            "resolve_fix_pr.sh")
    check.set_defaults(fn=_cmd_conflict_check)
    args = parser.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
