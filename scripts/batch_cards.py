#!/usr/bin/env python3
"""The one reader of a pull request's `Batch closes:` line (DRE-10829, epic DRE-10828).

    python3 scripts/batch_cards.py check --body-file <path>
    python3 scripts/batch_cards.py close --repo <owner/name> --card <DRE-n> --pr-url <url>

## Why a pull request may close more than its own card

The CEO decided on 2026-12-14 (epic DRE-10828, decision key `group-prs`) that
a product nobody uses yet is built in batches: one pull request per lane per
batch, closing several cards. Until this module `linear-sync.yml`'s
`Card → Done` step closed exactly one card, the one its head branch names
(`agent/DRE-<n>-…` or `repair/DRE-<n>-…`, DRE-2027), and never read the body,
so that a passing mention could never close a card. That rule still holds for
every `live` or unmarked repo. A `prelaunch` repo's pull request body may
carry one declared, checked line naming the other cards it closes. This
module is the one reader of that line, and nothing else parses it.
`standards/release-stage.md` ("What `prelaunch` changes") describes it. The
epic's later cards import it or name it rather than parse the line: the
standards and briefs card (DRE-10830), the sweep's hold (DRE-10831) and the
groomer's (DRE-10833).

## The line

One line that opens with `Batch closes:` (`OPENER`), bold or not, and may sit
inside a list item:

    **Batch closes:** DRE-101, DRE-102, DRE-103

It is read outside fenced code only, a fence opened as a list item's first
line included. After the colon it holds only card ids,
`DRE-<n>`, separated by commas, spaces or both, read case-insensitively and
normalized to uppercase. Repeats count once, and order is kept. It is refused,
and nothing is read from it, when the text after the colon holds anything but
ids, when it holds no id, when it names more than `MAX_CARDS` distinct ids,
or when the body carries two or more such lines. A card id anywhere else in
the body — prose, a quote, a fenced block — is never read.

## What `close` closes

It runs in the `Card → Done` step, after the branch's own `card-done` and
before the stacked-landing closer, so it runs only on a merge into the default
branch on a card's own branch. A body with no line prints one line and reads
nothing more, so the ordinary merge spends no GitHub read on it. Otherwise it
reads this repository's effective stage off the default branch's head,
through `release_stage.read_repo`. Anything but `prelaunch` prints one line and
closes nothing more. A refused line in a `prelaunch` repo closes nothing more
either, and the refusal is commented on the branch's own card, so a person
reads it there and not only in a job log. In a `prelaunch` repo it reads each
named card from Linear
(`linear_ops.get_issue(..., fresh=True)` — a function whose read row is
already kept in `config/linear-direct-reads.json`, so this module adds no read
site) and closes it through `linear_ops.cmd_card_done`, imported, so every
guard that path holds still holds: it keeps `no-code` and `DEMO:` cards open
and comments the merge on them, and posts the same `✅ Merged: <url>` comment
on each card it closes. The line it prints for each card is the outcome
`card-done` returns (`linear_ops.CardDone`), never one predicted beside it: a
break-glass card it returns to review is reported there, not as closed.

A named card is skipped, with one `batch-close:` line saying why, before
`card-done` is called, when it is the branch's own card (closed above), carries
no `repo:` label, is labeled for another repository than this one (the
`config/repo-map.json` key whose value is `--repo`), is an epic
(`mid_epic.is_epic`), is a `PROOF:` card (a proof closes only on its own
approved record, DRE-5919), is already Done, Canceled or Duplicate, sits in a lane
this line does not close from (`lane_hold`), or cannot be read.

Every lane is read from the lane contract (`config/lane-contract.json`), and
none is named here. The line closes a card only from the queue
(`lane_contract.QUEUE_LANES`) or a planning lane before the planning exit.
Every other lane holds it: a start lane or any later work lane (a person
building it by hand, a build or a pull request of its own under way), the
planning exit's own lane (a decision waiting on the CEO), an off-flow lane
(a card too malformed to proceed), and any lane the contract does not carry.

## Never fails a merge

The body is untrusted text. It reaches this command through the step's
`PR_BODY` environment variable and is never interpolated into the shell. A
Linear failure on one card is printed and the rest are still read, and the
command always exits 0, the stacked-landing closer's rule
(`scripts/stacked_landing.py`): a closer that could not look never fails a
merge that succeeded.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from typing import NamedTuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

OPENER = "Batch closes:"
MAX_CARDS = 12

#: The log line opener a person greps the job log for.
LOG = "batch-close:"

#: Why a card in a start lane or a later work lane is not this line's to close.
UNDER_WAY = "it is being built or reviewed on its own"

# A line opening with the opener: optional indent and list marker, optional
# bold around the opener (the colon inside the bold, as `**What's new:**`).
_LINE = re.compile(
    r"^\s*(?:[-*+]\s+|\d+[.)]\s+)?(\*\*)?" + re.escape(OPENER) + r"(?(1)\*\*)(?P<rest>.*)$"
)
# A fence opens or closes fenced code. Any indent counts, and so does a list
# marker before it, the way `_LINE` admits one: a fence inside or opening a
# list item hides its lines too, and a line read as fenced is never read.
_FENCE = re.compile(r"^\s*(?:[-*+]\s+|\d+[.)]\s+)?(?P<fence>`{3,}|~{3,})")
_ID = re.compile(r"DRE-[0-9]+", re.IGNORECASE)
_SEPARATORS = re.compile(r"[,\s]+")


class BatchLine(NamedTuple):
    """The ids a body's line names, or `()` and why it was refused."""

    ids: tuple
    problem: str | None


def _lines(text: str) -> list[str]:
    """Every line opening with the opener, outside fenced code."""
    found = []
    fence = None
    for line in (text or "").splitlines():
        opened = _FENCE.match(line)
        if fence is not None:
            closing = line.strip()
            if closing.startswith(fence) and not closing.strip(fence[0]):
                fence = None
            continue
        if opened:
            fence = opened["fence"]
            continue
        match = _LINE.match(line.rstrip())
        if match:
            found.append(match["rest"])
    return found


def parse(text: str | None) -> BatchLine:
    """The body's `Batch closes:` line. `ids` is empty when there is no line
    or the line is refused; `problem` says why it was refused."""
    lines = _lines(text or "")
    if not lines:
        return BatchLine((), None)
    if len(lines) > 1:
        return BatchLine((), f"the body carries {len(lines)} `{OPENER}` lines outside "
                             "fenced code, and only one may name the batch")
    tokens = [t for t in _SEPARATORS.split(lines[0].strip()) if t]
    if not tokens:
        return BatchLine((), f"the `{OPENER}` line names no card")
    others = [t for t in tokens if not _ID.fullmatch(t)]
    if others:
        shown = " ".join(others)
        if len(shown) > 60:
            shown = shown[:57] + "..."
        return BatchLine((), f"the `{OPENER}` line holds text that is not a card id "
                             f"({shown!r}); after the colon it holds only DRE-<n> ids")
    ids = tuple(dict.fromkeys(t.upper() for t in tokens))
    if len(ids) > MAX_CARDS:
        return BatchLine((), f"the `{OPENER}` line names {len(ids)} cards, more than "
                             f"the {MAX_CARDS} one batch may close")
    return BatchLine(ids, None)


def named(text: str | None) -> tuple:
    """Every card on the body's `Batch closes:` lines, the lines `parse` refuses
    included. For asking whether a card may merge, never for closing one."""
    return tuple(dict.fromkeys(i.upper() for line in _lines(text or "") for i in _ID.findall(line)))


# --------------------------------------------------------------------------- #
# close                                                                        #
# --------------------------------------------------------------------------- #

def _labels(issue: dict) -> list[str]:
    return [(node or {}).get("name") or ""
            for node in ((issue.get("labels") or {}).get("nodes") or [])]


def _why(exc: BaseException) -> str:
    return " ".join(f"{type(exc).__name__}: {exc}".split())


def lane_hold(state: str) -> str | None:
    """Why a card in `state` is not this line's to close, or None when it is a
    lane the line closes from. Read from the lane contract every time, so a
    lane renamed or added there is read the same day."""
    import lane_contract

    lane = lane_contract.aliases().get(state, state)
    if state in lane_contract.START_LANES or lane in lane_contract.START_LANES:
        return UNDER_WAY
    if state in lane_contract.QUEUE_LANES or lane in lane_contract.QUEUE_LANES:
        return None
    if lane == lane_contract.planning_exit()[0]:
        return ("it waits on the CEO's decision there, and another card's merge "
                "answers no decision")
    segment = {entry["name"]: entry.get("segment")
               for entry in lane_contract.lanes()}.get(lane)
    if segment == "planning":
        return None
    if segment == "work":
        return UNDER_WAY
    if segment == "off-flow":
        why = " ".join(str(lane_contract.off_flow().get(lane) or "").split())
        return f"it is off the flow ({why})" if why else "it is off the flow"
    return ("a lane config/lane-contract.json does not carry, so nothing says a "
            "batch may close a card there")


def skip_reason(issue: dict, slug: str | None) -> str | None:
    """Why a batch line must not close this card, or None to close it."""
    import linear_ops
    import mid_epic
    import prose_blockers

    title = issue.get("title") or ""
    repo_labels = [l.split(":", 1)[1].strip() for l in _labels(issue)
                   if l.lower().startswith("repo:")]
    if not repo_labels:
        return "no repo: label, so the card names no repository a merge here could close"
    if slug is None or any(label.lower() != slug.lower() for label in repo_labels):
        named = ", ".join(f"repo:{label}" for label in repo_labels)
        return (f"labeled {named}, not repo:{slug or '?'} for this repository, so a "
                "merge here does not deliver it")
    has_children = bool((issue.get("children") or {}).get("nodes"))
    if mid_epic.is_epic(title, has_children):
        return "an epic: it reaches Done when its children do, never on a merge"
    if linear_ops._PROOF_TITLE_RE.match(title):
        return ("a PROOF: card, which closes only on its own approved record "
                "(DRE-5919)")
    state = (issue.get("state") or {}).get("name") or ""
    state_type = (issue.get("state") or {}).get("type") or ""
    if state in prose_blockers.TERMINAL or state_type in ("completed", "canceled"):
        return f"already {state or state_type}"
    held = lane_hold(state)
    if held:
        return f"{state}: {held}, so this line does not close it"
    return None


def _say_refused(card: str, problem: str, pr_url: str) -> None:
    """Comment a refused line on the branch's own card. The problem quotes the
    body, which is untrusted text, so every verdict marker is taken out
    before it is posted (standards/untrusted-content.md)."""
    import linear_ops
    import merge_gate

    text = (f"The `{OPENER}` line in {pr_url} was refused, so its merge closed "
            f"this card and no other: {merge_gate.without_verdict_markers(problem)}. "
            "The cards it meant to name are still open — close each one that this "
            "merge delivered by hand.")
    try:
        linear_ops.cmd_comment(card, text)
    except Exception as exc:  # noqa: BLE001 — a failed comment never fails a merge
        print(f"{LOG} the refusal could not be commented on {card} ({_why(exc)})")


def close(repo: str, card: str, pr_url: str, body: str | None) -> list[str]:
    """Close every card the body's line names, in a `prelaunch` repo only.
    Returns the cards closed. Prints one `batch-close:` line per named card
    and a total."""
    import linear_ops
    import release_stage

    line = parse(body)
    if not line.ids and line.problem is None:
        print(f"{LOG} the body has no `{OPENER}` line outside fenced code — closing "
              f"nothing beyond {card}")
        return []
    reading = release_stage.read_repo(repo)
    if reading.stage != release_stage.PRELAUNCH:
        print(f"{LOG} {repo} is {reading.stage} — {len(line.ids)} named, 0 closed: "
              f"only a prelaunch repo closes a batch, so this merge closes only {card} "
              f"({' '.join(str(reading.reason).split())})")
        return []
    if line.problem:
        print(f"{LOG} the `{OPENER}` line is refused — {line.problem}; closing nothing "
              f"beyond {card}")
        _say_refused(card, line.problem, pr_url)
    slug = release_stage.slug_for(repo)
    closed: list[str] = []
    for named in line.ids:
        if named == card:
            print(f"{LOG} {named} skipped — it is this branch's own card, closed by "
                  "the card-done line above")
            continue
        try:
            issue = linear_ops.get_issue(named, fresh=True)
            if not issue:
                raise LookupError("Linear returned no such card")
        except Exception as exc:  # noqa: BLE001 — one card's read never stops the rest
            print(f"{LOG} {named} skipped — it could not be read ({_why(exc)})")
            continue
        reason = skip_reason(issue, slug)
        if reason:
            print(f"{LOG} {named} skipped — {reason}")
            continue
        try:
            done = linear_ops.cmd_card_done(named, pr_url)
        except Exception as exc:  # noqa: BLE001 — one card's close never stops the rest
            print(f"{LOG} {named} skipped — card-done failed ({_why(exc)}), so it was "
                  "not closed; the reconcile sweep is the backstop")
            continue
        kept = " ".join(str(done.kept or "").split())
        if done.moved_to and not done.closed:
            print(f"{LOG} {named} skipped — card-done moved it to {done.moved_to}, "
                  f"not closed: {kept}")
            continue
        if not done.closed:
            print(f"{LOG} {named} skipped — card-done kept it open and commented the "
                  f"merge: {kept}")
            continue
        print(f"{LOG} {named} closed — card-done moved it to {done.moved_to}: {pr_url}")
        closed.append(named)
    print(f"{LOG} {repo} is {reading.stage} — {len(line.ids)} named, {len(closed)} closed")
    return closed


# --------------------------------------------------------------------------- #
# the CLI                                                                      #
# --------------------------------------------------------------------------- #

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="batch_cards.py",
        description="The one reader of a pull request's Batch closes: line (DRE-10829).")
    sub = parser.add_subparsers(dest="command", required=True)
    check = sub.add_parser("check", help="print the ids a body's line names")
    check.add_argument("--body-file", required=True)
    shut = sub.add_parser("close", help="close the named cards (linear-sync's Card → Done)")
    shut.add_argument("--repo", required=True, help="owner/name")
    shut.add_argument("--card", required=True, help="the branch's own card")
    shut.add_argument("--pr-url", required=True)
    args = parser.parse_args(argv)

    if args.command == "check":
        with open(args.body_file, encoding="utf-8") as fh:
            line = parse(fh.read())
        if line.ids:
            print(f"batch-line: {', '.join(line.ids)}")
            return 0
        if line.problem:
            print(f"batch-line: none — {line.problem}")
            return 1
        print(f"batch-line: none — the body has no `{OPENER}` line outside fenced code")
        return 0

    try:
        close(args.repo.strip(), args.card.strip().upper(), args.pr_url.strip(),
              os.environ.get("PR_BODY", ""))
    except Exception as exc:  # noqa: BLE001 — the merge path never goes red here
        print(f"{LOG} closing nothing beyond {args.card} — the closer failed "
              f"({_why(exc)}); this runs after the branch card's own card-done, and a "
              "closer that crashed is not a reason to fail a merge that succeeded")
    return 0


if __name__ == "__main__":
    sys.exit(main())
