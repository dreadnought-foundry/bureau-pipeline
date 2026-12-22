#!/usr/bin/env python3
"""One note on the card of a pull request GitHub closed because its base
branch was deleted (DRE-10781).

    python3 scripts/base_deleted_note.py note --repo <owner/name> --merged <n>
    python3 scripts/base_deleted_note.py read --repo <owner/name> --pr <n>

## Why

When a pull request's base branch is deleted through the API, GitHub closes
the pull request without merging it, and a closed pull request cannot be
reopened while its base is gone. On 2026-12-14 DeltaSolv #331 merged at
4:42:56 PM PT, its branch was deleted two seconds later while it was still
#348's base, and GitHub closed #348 at 4:42:58 PM PT, carrying its review, two
fix commits and an open card. Nothing in the pipeline said so. DRE-10780 made
the merge gate retarget a merged branch's dependents before it deletes the
branch (`scripts/branch_cleanup.py`). This is the net under that: when a
deletion still closes a pull request, its card hears about it once.

## Posted from the merge, not from the close

GitHub starts no workflow run for a close caused by a deleted base:
bureau-pipeline #649 was closed that way on 2026-10-02 at 17:14:33Z, and no
run on its head branch started between 17:08:31Z and 17:17:48Z, and the
same held for #653 that morning. A job waiting on the closed pull request's
own `pull_request: closed` would never run in the case it exists for. So the
CEO's signed answer of 2026-12-21 put the note on the merge that deletes the
base: `linear-sync.yml`'s `base-deleted-note` job runs on every merged
`pull_request: closed`, and `note` reads the pull requests that were based on
the merged head branch and closed unmerged since the merge.

The merge gate deletes the branch after the merge (DRE-10780), so the job can
start before the close it is looking for. While any pull request based on the
branch is still open, the listing is read again, `READS` times at most, a
pause apart. An ordinary merge has nothing based on its branch, reads one
listing and waits for nothing.

## The decision, one pull request at a time

Each closed pull request's timeline is read through GraphQL
(`timelineItems(itemTypes: [BASE_REF_DELETED_EVENT, CLOSED_EVENT])`). The
close came from a deleted base when a `BaseRefDeletedEvent` stands at or just
before (within `WINDOW_SECONDS`) its newest `ClosedEvent`. Then, when its head
branch is a card's own (`agent/DRE-<n>-…`, the merge handler's rule), the card
gets one comment opening with `📭 base-deleted:`. The card's comments are
counted for that marker first, so a re-run posts nothing new. A count that
cannot be made posts anyway and says why: a duplicate note costs less than a
lost one. Every other case posts nothing and prints one line saying which.

`read` makes the same decision for one pull request and prints exactly what
`note` would print for it — the note itself for a deleted base — and writes
nothing. The epic's PROOF card runs it on #854.

## Never fails the merge

`note` runs after a merge that has already happened. A read it cannot make is
logged and the process exits 0 (`standards/vendor-boundaries.md`, Q5).
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess  # nosec B404 — fixed-arg calls to gh and linear_ops.py only
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import quote
from zoneinfo import ZoneInfo

#: The card comment's opener. The epic's PROOF card reads it.
MARKER = "📭 base-deleted:"
#: How long before the close a base deletion still counts as its cause.
#: GitHub closes the pull request in the same second it records the deletion.
WINDOW_SECONDS = 300
#: The most reads of the listing while a pull request based on the branch is
#: still open, and the pause between two of them, in production.
READS = 4
DEFAULT_WAIT_SECONDS = 15.0
#: How many characters of the final head's sha the note quotes.
SHORT_SHA = 8
#: How much of an error a line quotes.
ANSWER_LIMIT = 300

PACIFIC = ZoneInfo("America/Los_Angeles")

#: The own-branch rule, as `linear-sync.yml`'s `Card → Done` step and
#: `stacked_landing.card_from_branch` apply it: anchored, either prefix, the
#: delimiter after the number required (DRE-2025). Restated rather than
#: imported so `read` needs no Linear module; a test holds the two together.
_CARD_RE = re.compile(r"^(?:agent|repair)/(DRE-\d+)-", re.IGNORECASE)

TIMELINE_QUERY = """
query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) {
    pullRequest(number: $number) {
      number merged state headRefName headRefOid baseRefName
      timelineItems(last: 100, itemTypes: [BASE_REF_DELETED_EVENT, CLOSED_EVENT]) {
        nodes {
          __typename
          ... on BaseRefDeletedEvent { createdAt baseRefName actor { login } }
          ... on ClosedEvent { createdAt actor { login } }
        }
      }
    }
  }
}
""".strip()

#: argv for gh (and its stdin) -> (exit code, stdout, stderr).
GhRunner = Callable[..., "tuple[int, str, str]"]
#: argv for linear_ops.py -> (exit code, stdout, stderr).
LinearRunner = Callable[[list], "tuple[int, str, str]"]


def gh_cli(args: list, stdin: str | None = None) -> tuple[int, str, str]:
    # B603/B607: fixed-arg gh call, shell=False; "gh" resolves via PATH.
    p = subprocess.run(  # nosec B603 B607
        ["gh", *args], capture_output=True, text=True, check=False, input=stdin)
    return p.returncode, p.stdout, p.stderr


def linear_cli(path: Path) -> LinearRunner:
    def run(args: list) -> tuple[int, str, str]:
        p = subprocess.run(  # nosec B603 — our own script, fixed argv
            [sys.executable, str(path), *args],
            capture_output=True, text=True, check=False)
        return p.returncode, p.stdout, p.stderr
    return run


def one_line(text: str) -> str:
    said = " ".join((text or "").split()) or "no answer"
    return said if len(said) <= ANSWER_LIMIT else said[:ANSWER_LIMIT - 1] + "…"


def card_from_branch(head_ref: str | None) -> str | None:
    """The card `head_ref` is the own branch of, upper-cased, or None."""
    match = _CARD_RE.match((head_ref or "").strip())
    return match.group(1).upper() if match else None


def parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def pacific_date(moment: datetime) -> str:
    return moment.astimezone(PACIFIC).strftime("%Y-%m-%d")


def pacific_time(moment: datetime) -> str:
    """`4:42:58 PM PT on 2026-12-14`."""
    local = moment.astimezone(PACIFIC)
    hour = local.strftime("%I").lstrip("0")
    return f"{hour}:{local:%M:%S} {local:%p} PT on {local:%Y-%m-%d}"


def note_marker(number: int, repo: str) -> str:
    """The note's opening, and the key its count reads."""
    return f"{MARKER} #{number} in {repo}"


def no_event_line(number: int, closer: str, closed_at: datetime) -> str:
    return (f"base-deleted: #{number} was closed by {closer} on "
            f"{pacific_date(closed_at)} and not because its base was deleted "
            f"— no note")


def no_card_line(number: int, base: str, head: str) -> str:
    return (f"base-deleted: #{number} was closed because its base {base} was "
            f"deleted, and its head branch {head} names no card — no note")


def note_body(*, repo: str, number: int, base: str, deleter: str,
              closed_at: datetime, merged_sentence: str, final_head: str) -> str:
    short = (final_head or "")[:SHORT_SHA] or "unknown"
    return (
        f"{note_marker(number, repo)} was closed without merging, because its "
        f"base branch was deleted.\n\n"
        f"`{base}` was deleted by {deleter}, and GitHub closed #{number} at "
        f"{pacific_time(closed_at)}. {merged_sentence} #{number}'s commits did "
        f"not reach `{base}`.\n\n"
        f"Recommendation: to keep this work, build this card next from a "
        f"branch cut from `{short}`, this pull request's final head.\n\n"
        f"Why: nothing in the pipeline cuts that branch. Under today's flow a "
        f"pull request closed without merging counts as no work for its card, "
        f"so the card can be picked up again, and a fresh build starts from "
        f"the base without these commits. A branch cut from that head is not "
        f"held by the merge gate for this pull request's rejection (DRE-10779) "
        f"unless the critic rejected that final head itself — a branch that "
        f"carries a closed pull request's final head carries its later work, "
        f"and its own review reads it."
    )


@dataclass
class Decision:
    #: note · no-event · no-card · open · merged · unreadable
    kind: str
    text: str
    card: str | None = None
    marker: str | None = None


class GitHub:
    """The reads this script makes, through an injected gh runner. None of
    them writes."""

    def __init__(self, repo: str, gh: GhRunner):
        self.repo, self.gh = repo, gh
        self.owner, _, self.name = repo.partition("/")

    def _json(self, args: list) -> tuple[object | None, str]:
        code, out, err = self.gh(args)
        if code != 0:
            return None, one_line(err or out or f"exit {code}")
        try:
            return json.loads(out), ""
        except ValueError as e:
            return None, f"the answer was not JSON ({e})"

    def _pages(self, path: str) -> tuple[list | None, str]:
        pages, why = self._json(["api", "--paginate", "--slurp", path])
        if pages is None:
            return None, why
        if not isinstance(pages, list) or not all(isinstance(p, list) for p in pages):
            return None, "the answer was not a listing of pull requests"
        return [pr for page in pages for pr in page if isinstance(pr, dict)], ""

    def pull_request(self, number: int) -> tuple[dict | None, str]:
        pr, why = self._json(["api", f"repos/{self.repo}/pulls/{number}"])
        if pr is None:
            return None, why
        if not isinstance(pr, dict):
            return None, "the answer was not a pull request"
        return pr, ""

    def based_on(self, branch: str) -> tuple[list | None, str]:
        return self._pages(f"repos/{self.repo}/pulls?state=all"
                           f"&base={quote(branch, safe='')}&per_page=100")

    def merged_with_head(self, branch: str) -> tuple[dict | None, str]:
        """The newest MERGED pull request whose head was `branch`."""
        head = quote(f"{self.owner}:{branch}", safe="")
        rows, why = self._pages(f"repos/{self.repo}/pulls?state=closed"
                                f"&head={head}&per_page=100")
        if rows is None:
            return None, why
        merged = [r for r in rows if r.get("merged_at")]
        merged.sort(key=lambda r: r.get("merged_at") or "")
        return (merged[-1] if merged else None), ""

    def timeline(self, number: int) -> tuple[dict | None, str]:
        answer, why = self._json([
            "api", "graphql", "-f", f"query={TIMELINE_QUERY}",
            "-f", f"owner={self.owner}", "-f", f"name={self.name}",
            "-F", f"number={number}"])
        if answer is None:
            return None, why
        try:
            pr = answer["data"]["repository"]["pullRequest"]
        except (KeyError, TypeError):
            errors = answer.get("errors") if isinstance(answer, dict) else None
            return None, one_line(json.dumps(errors) if errors else "no data in the answer")
        if not isinstance(pr, dict):
            return None, "GitHub has no such pull request"
        return pr, ""


def _events(pr: dict, kind: str) -> list[tuple[datetime, dict]]:
    nodes = ((pr.get("timelineItems") or {}).get("nodes")) or []
    found = []
    for node in nodes:
        if isinstance(node, dict) and node.get("__typename") == kind:
            at = parse_time(node.get("createdAt"))
            if at is not None:
                found.append((at, node))
    found.sort(key=lambda pair: pair[0])
    return found


def _login(node: dict) -> str:
    return ((node.get("actor") or {}).get("login")) or "unknown"


def decide(repo: str, number: int, github: GitHub) -> Decision:
    """What `note` does for one pull request, and the text it prints."""
    pr, why = github.timeline(number)
    if pr is None:
        return Decision("unreadable",
                        f"base-deleted: #{number} could not be read ({why}) — no note")
    if pr.get("merged"):
        return Decision("merged", f"base-deleted: #{number} merged — no note")
    closes = _events(pr, "ClosedEvent")
    if not closes:
        return Decision("open", f"base-deleted: #{number} has no close on its "
                                f"record — no note")
    closed_at, close = closes[-1]
    window = timedelta(seconds=WINDOW_SECONDS)
    causes = [(at, node) for at, node in _events(pr, "BaseRefDeletedEvent")
              if closed_at - window <= at <= closed_at]
    if not causes:
        return Decision("no-event", no_event_line(number, _login(close), closed_at))
    _, cause = causes[-1]
    base = cause.get("baseRefName") or pr.get("baseRefName") or "its base"
    head = pr.get("headRefName") or ""
    card = card_from_branch(head)
    if card is None:
        return Decision("no-card", no_card_line(number, base, head or "(unread)"))
    merged, why = github.merged_with_head(base)
    if merged is not None:
        merged_sentence = f"That branch was the head of #{merged.get('number')}, which merged."
    elif why:
        merged_sentence = (f"Whether a merged pull request had that branch as "
                           f"its head could not be read ({why}).")
    else:
        merged_sentence = "No merged pull request had that branch as its head."
    body = note_body(repo=repo, number=number, base=base, deleter=_login(cause),
                     closed_at=closed_at, merged_sentence=merged_sentence,
                     final_head=pr.get("headRefOid") or "")
    return Decision("note", body, card=card, marker=note_marker(number, repo))


def post(decision: Decision, number: int, linear: LinearRunner) -> str:
    """One comment on the card, unless it already carries the marker."""
    card, marker = decision.card, decision.marker
    code, out, err = linear(["count-comments", card, marker])
    count = (out or "").strip()
    prefix = ""
    if code == 0 and count.isdigit():
        if int(count) > 0:
            return f"base-deleted: #{number} — {card} already carries it, posted nothing"
    else:
        prefix = (f"{card}'s comments could not be counted "
                  f"({one_line(err or out or f'exit {code}')}), so it posts anyway; ")
    code, out, err = linear(["comment", card, decision.text])
    if code != 0:
        return (f"base-deleted: #{number} — {prefix}the comment on {card} did "
                f"not post ({one_line(err or out or f'exit {code}')})")
    return f"base-deleted: #{number} — {prefix}commented on {card}"


def read(repo: str, number: int, *, gh: GhRunner, log=None) -> int:
    """Print what `note` would print for this pull request. Writes nothing."""
    log = log or print
    decision = decide(repo, number, GitHub(repo, gh))
    log(decision.text)
    return 1 if decision.kind == "unreadable" else 0


def note(repo: str, merged: int, *, gh: GhRunner, linear: LinearRunner,
         sleep=time.sleep, wait_seconds: float = DEFAULT_WAIT_SECONDS,
         log=None) -> None:
    """Note every pull request the merge of #`merged` closed by deleting its
    head branch."""
    log = log or print
    github = GitHub(repo, gh)
    pr, why = github.pull_request(merged)
    if pr is None:
        log(f"base-deleted: #{merged} could not be read ({why}) — no note")
        return
    branch = ((pr.get("head") or {}).get("ref")) or ""
    merged_at = parse_time(pr.get("merged_at"))
    if merged_at is None or not branch:
        log(f"base-deleted: #{merged} did not merge, so no branch was deleted "
            f"by its merge — no note")
        return
    rows, why = None, ""
    for attempt in range(READS):
        if attempt:
            sleep(wait_seconds)
        listing, why = github.based_on(branch)
        if listing is None:
            continue
        rows = listing
        if not any(r.get("state") == "open" for r in rows):
            break
    if rows is None:
        log(f"base-deleted: #{merged} merged {branch}, and the pull requests "
            f"based on it could not be listed after {READS} reads ({why}) — no note")
        return
    still_open = [r for r in rows if r.get("state") == "open"]
    closed = []
    for row in rows:
        at = parse_time(row.get("closed_at"))
        if (row.get("state") == "closed" and not row.get("merged_at")
                and at is not None and at >= merged_at):
            closed.append(row)
    if closed:
        numbers = ", ".join(f"#{r.get('number')}" for r in closed)
        log(f"base-deleted: #{merged} merged {branch} — {len(closed)} pull "
            f"request(s) based on it closed unmerged since the merge: {numbers}")
    else:
        log(f"base-deleted: #{merged} merged {branch} — no pull request based "
            f"on it closed unmerged since the merge")
    if still_open:
        numbers = ", ".join(f"#{r.get('number')}" for r in still_open)
        log(f"base-deleted: {numbers} still open on {branch} after {READS} "
            f"reads — not closed by a deleted base, no note")
    for row in closed:
        number = int(row["number"])
        decision = decide(repo, number, github)
        log(decision.text)
        if decision.kind == "note":
            log(post(decision, number, linear))


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="command", required=True)
    n = sub.add_parser("note", help="note the pull requests a merge's deleted "
                                    "head branch closed")
    n.add_argument("--repo", required=True, help="owner/name")
    n.add_argument("--merged", required=True, type=int,
                   help="the pull request that merged")
    n.add_argument("--wait-seconds", type=float, default=DEFAULT_WAIT_SECONDS,
                   help="the pause between two listings")
    r = sub.add_parser("read", help="print the decision for one pull request; "
                                    "writes nothing")
    r.add_argument("--repo", required=True, help="owner/name")
    r.add_argument("--pr", required=True, type=int)
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "read":
        try:
            return read(args.repo, args.pr, gh=gh_cli)
        except Exception as e:  # noqa: BLE001 — say it in one line
            print(f"base-deleted: #{args.pr} could not be read "
                  f"({type(e).__name__}: {one_line(str(e))}) — no note")
            return 1
    try:
        note(args.repo, args.merged, gh=gh_cli,
             linear=linear_cli(Path(__file__).parent / "linear_ops.py"),
             wait_seconds=args.wait_seconds)
    except Exception as e:  # noqa: BLE001 — the merge has landed; never fail it
        print(f"base-deleted: #{args.merged} — stopped on {type(e).__name__}: "
              f"{one_line(str(e))}; no note")
    return 0


if __name__ == "__main__":
    sys.exit(main())
