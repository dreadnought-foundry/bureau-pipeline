#!/usr/bin/env python3
"""A card that declares `Waits for stable:` waits for the channel (DRE-10856).

THE HOLE. Nothing in the pipeline could hold a card for bureau-pipeline's
`stable` channel. A card that needs a bureau-pipeline change live on `stable`
could only be blocked by that change merging to `main`, so the sweep promoted
it the moment the merge landed, and its build run found the change missing and
parked for a person. Epic DRE-10847 hit exactly this: four cards in four repos
call a new shared step at `@stable`, and on 2026-12-15 `stable` stood at a
commit from 2026-12-13 15:22 PT while `main` was about 33 hours ahead.

So a card may declare one wait, on its own line:

    **Waits for stable:** DRE-N

and `reconcile.promote_ready` asks `gate` about each card it is about to
promote, beside the `Observe after:` wait. The line is read the way an
`Observe after:` line is (`proof_and_demo.observe_after`): it opens its own
line — a list marker or bold markup may precede it — outside fenced code, at
most once, and names exactly one card id after the colon.

The reading, one `Reading`:

  * `none` — the card carries no line. Nothing is read, nothing changes.
  * `carried` — DRE-N's merged pull request on `dreadnought-foundry/
    bureau-pipeline` (head `agent/DRE-N-*`, read with `card_pr`, the sweep's
    own reader) has a merge commit `compare/stable...<sha>` answers with a
    status in `channel_record.CARRIED` — the reading `proof_release.py`
    makes. The card promotes as before.
  * `waits` — the compare answered `ahead` or `diverged`, or DRE-N has no
    merged pull request yet. The card stays in Queued, said once on the card
    as `🧾 promotion-wait: waits-for-stable` and on every pass in the log. A
    declared wait, like `observe-after`: never recorded as refused or held,
    never clocked. A stuck channel raises its own alert
    (`scripts/channel_hold.py`), so this wait adds none.
  * `unknown` — a read failed (Linear or GitHub refused, the merge commit
    cannot be read, the compare answered something else, or bureau-pipeline
    itself cannot be read). The card stays in Queued for the next sweep,
    said in the log and never on the card: leaving Queued cannot be undone,
    and a pass is fifteen minutes away. The fault rides the reading
    (`Reading.error`, `Gate.error`) so `promote_ready` records it as the
    `Observe after:` wait records its own: a GitHub rate limit as a
    `DEGRADED:` line, anything else on the read ledger. A Linear rate limit
    is the run's own exit code (DRE-2923) and is re-raised.
  * `unread` — the line does not parse, or names a card that is not labeled
    `repo:bureau-pipeline` (or no card at all). A line nobody can read never
    holds a card: it promotes as before, with one plain comment saying the
    line was not read and why.

FROM ANOTHER REPO (`own=False`, every repo but bureau-pipeline). The sweep's
own reader covers its own repository alone, so `promote_ready` hands in a
`run` that reads as `GH_SIBLING_READ_TOKEN`, the organization-wide mint the
proof dispatch reads a sibling with (DRE-9468). And unread is never
unmerged: a token that cannot see bureau-pipeline answers the pull request
listing as one with none, so before an empty listing is said to wait the
repo itself is read (`repos/<owner>/<name>`) — a 404 is `unknown`, `the read
token cannot see` it, and any other refusal is `unknown` in GitHub's own
words (`proof_release._missing`, `_why`). A pull request read out of the
repo is proof enough and is not probed.

Stdlib only, and no I/O of its own: the gh reads go through the `run` the
caller hands in (`reconcile.gh_read`), the named card through `issue`
(`linear_ops.get_issue`), and the card's comments through `say`
(`reconcile._surface_once`, the seam declared in `config/pipeline-acts.json`).
"""
from __future__ import annotations

import os
import re
import sys
from collections.abc import Callable
from typing import NamedTuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import card_pr  # noqa: E402
import channel_record  # noqa: E402
import linear_ops  # noqa: E402
import proof_release  # noqa: E402
import promotion_wait  # noqa: E402

#: The line's own words, as a card writes them.
LINE = "Waits for stable:"
#: The repository whose channel the line names, and the label its card wears.
REPO = "dreadnought-foundry/bureau-pipeline"
LABEL = "repo:bureau-pipeline"
CHANNEL = channel_record.CHANNEL
SHORT = channel_record.SHORT

#: The fields the named card's pull request is read with: `card_pr`'s own,
#: and its merge commit.
PR_FIELDS = f"{card_pr.PR_FIELDS},mergeCommit"

NONE = "none"
CARRIED_OUT = "carried"
WAITS = "waits"
UNKNOWN = "unknown"
UNREAD = "unread"

#: The first line of the one plain comment a line that was not read leaves on
#: its card, and the once-only key it is counted by on the card's thread.
UNREAD_KEY = "Promoted as usual — its `Waits for stable:` line was not read"
UNREAD_COMMENT = UNREAD_KEY + ": {why}."

# The line opens its own line, the way `proof_and_demo._OBSERVE_LINE` reads an
# `Observe after:` line: list markers and bold markup may precede it, closing
# emphasis may sit before the colon, and a sentence that merely mentions the
# words is ordinary prose.
_LINE = re.compile(
    r"^[\s>*_`~+#-]*"                             # -, *, >, #, **bold**, `code`
    r"(?:\d+[.)][\s>*_`~+#-]*)?"                  # 1. / 2) ordered list item
    r"waits for stable[\s*_`]*:",
    re.IGNORECASE,
)
_FENCE = re.compile(r"^\s*(```|~~~)")
_MARKUP = "*_` \t."
_CARD = re.compile(r"^[A-Za-z][A-Za-z0-9]*-\d+$")
_ANY_CARD = re.compile(r"\b[A-Za-z][A-Za-z0-9]*-\d+\b")

#: The read faults that leave a card in Queued for the next sweep: Linear's
#: (its rate limit is re-raised first), `card_pr`'s and `reconcile.gh_read`'s
#: (both RuntimeErrors), and a payload that does not parse. A fault in this
#: module itself raises.
_READ_FAULTS = (linear_ops.LinearError, RuntimeError, ValueError, OSError)


class Malformed(ValueError):
    """A line opening `Waits for stable:` that names no one card id, or a
    second such line. `line` is the line the refusal names."""

    def __init__(self, message: str, line: str):
        super().__init__(message)
        self.line = line


class Declared(NamedTuple):
    """A card's `Waits for stable:` line, read."""

    line: str   # the line as written, stripped
    card: str   # the one card id it names, upper case


class Unanswered(ValueError):
    """A read that answered, but with nothing the reading can use — a merged
    pull request with no merge commit, a compare status nobody knows. The
    fault an `unknown` reading carries when no read raised."""


class Reading(NamedTuple):
    """What a card's `Waits for stable:` line says to the promotion.
    `card` is the named card, `sha` its merge commit when one was read,
    `why` an `unknown` or `unread` reading's reason, and `error` the fault
    behind every `unknown` — never None on one."""

    outcome: str
    card: str = ""
    line: str = ""
    sha: str = ""
    why: str = ""
    error: Exception | None = None


class Gate(NamedTuple):
    """`gate`'s answer to `promote_ready`: whether the card goes on through
    the promotion, the pass's log line about the wait (None when the card
    carries no line), and an `unknown` reading's fault for the caller to
    record."""

    promote: bool
    log: str | None = None
    error: Exception | None = None


def declared(description: str | None) -> Declared | None:
    """The card's `Waits for stable:` line, read — or None when it carries
    none. Read outside fenced code only, at most once. Raises `Malformed`
    naming the line when there are two, or when the line names no card id or
    more than one."""
    found: list[str] = []
    fence = None
    for raw in (description or "").splitlines():
        marker = _FENCE.match(raw)
        if marker:
            if fence is None:
                fence = marker.group(1)
            elif marker.group(1) == fence:
                fence = None
            continue
        if fence is None and _LINE.match(raw):
            found.append(raw.strip())
    if not found:
        return None
    if len(found) > 1:
        raise Malformed(
            f"the card carries {len(found)} `{LINE}` lines — "
            + ", ".join(f"“{line}”" for line in found)
            + "; it carries the line at most once", found[1])
    line = found[0]
    rest = line[_LINE.match(line).end():].strip(_MARKUP)
    if _CARD.match(rest):
        return Declared(line, rest.upper())
    named = _ANY_CARD.findall(rest)
    if not named:
        raise Malformed(f"“{line}” names no card id", line)
    if len(named) > 1:
        raise Malformed(f"“{line}” names {len(named)} cards, and it names exactly one", line)
    raise Malformed(f"“{line}” names {named[0].upper()} but carries other text after "
                    "the colon; the line names the card id alone", line)


def _labels(issue: dict) -> list[str]:
    return [(n.get("name") or "").lower() for n in (issue.get("labels") or {}).get("nodes", [])]


def _merge_sha(pr: dict) -> str:
    return ((pr.get("mergeCommit") or {}).get("oid") or "").strip()


def _unseen(run: Callable) -> Exception | None:
    """The fault reading bureau-pipeline itself raised, or None when the
    reader sees it — asked only of an empty listing read from another repo,
    where a token that cannot see the repo answers exactly as one with no
    pull request (DRE-9468)."""
    try:
        run(["api", f"repos/{REPO}", "--jq", ".full_name"])
    except _READ_FAULTS as error:
        return error
    return None


def reading(description: str | None, *, run: Callable, issue: Callable,
            own: bool = False) -> Reading:
    """The card's `Waits for stable:` line against bureau-pipeline's channel.

    `run` is a `gh` reader — a list of arguments in, stdout out, raising on
    failure (`reconcile.gh_read` wrapped, as a reader that can see
    bureau-pipeline). `issue` reads one card from Linear
    (`linear_ops.get_issue`), None for a card that does not exist. `own` is
    True only on bureau-pipeline's own sweep, whose reader covers it; from
    anywhere else an empty pull request listing is checked against the repo
    before it is said to wait. A card with no line reads nothing."""
    try:
        found = declared(description)
    except Malformed as error:
        return Reading(UNREAD, line=error.line, why=f"its line does not parse — {error}")
    if found is None:
        return Reading(NONE)
    named, line = found.card, found.line
    try:
        card = issue(named)
    except linear_ops.LinearRateLimited:
        raise  # the run's own exit code (DRE-2923), never one card's problem
    except _READ_FAULTS as error:
        return Reading(UNKNOWN, named, line,
                       why=f"{named}'s labels could not be read ({error})", error=error)
    if not card:
        return Reading(UNREAD, named, line, why=f"{named} is no card Linear knows")
    if LABEL not in _labels(card):
        return Reading(UNREAD, named, line,
                       why=f"{named} is not labeled `{LABEL}`, so `stable` never carries it")
    try:
        pr = card_pr.find(named, repo=REPO, fields=PR_FIELDS, run=run)
    except _READ_FAULTS as error:
        return Reading(UNKNOWN, named, line,
                       why=f"{named}'s pull request could not be read ({error})", error=error)
    if pr is None and not own:
        error = _unseen(run)
        if error is not None:
            unseen = (f"the read token cannot see {REPO}" if proof_release._missing(error)
                      else f"reading {REPO} failed: {proof_release._why(error)}")
            return Reading(UNKNOWN, named, line,
                           why=f"{named}'s pull request could not be read: {unseen}",
                           error=error)
    if card_pr.pr_state(pr) != card_pr.MERGED:
        return Reading(WAITS, named, line)
    sha = _merge_sha(pr)
    if not sha:
        why = f"{named}'s merged pull request names no merge commit"
        return Reading(UNKNOWN, named, line, why=why, error=Unanswered(why))
    try:
        status = (run(["api", f"repos/{REPO}/compare/{CHANNEL}...{sha}",
                       "--jq", ".status"]) or "").strip()
    except _READ_FAULTS as error:
        return Reading(UNKNOWN, named, line, sha,
                       why=f"comparing {CHANNEL} with {named}'s merge {sha[:SHORT]} "
                           f"failed ({error})", error=error)
    if status in channel_record.CARRIED:
        return Reading(CARRIED_OUT, named, line, sha)
    if status in ("ahead", "diverged"):
        return Reading(WAITS, named, line, sha)
    why = f"comparing {CHANNEL} with {named}'s merge {sha[:SHORT]} answered {status!r}"
    return Reading(UNKNOWN, named, line, sha, why=why, error=Unanswered(why))


def gate(card: dict, *, run: Callable, issue: Callable, say: Callable,
         own: bool = False) -> Gate:
    """The one call `promote_ready` makes about a card it is about to promote.

    Reads the card's line (`reading`, `own` as it reads it), says what is
    owed on the card through `say(identifier, key, text)` — the
    `waits-for-stable` notice for a card that waits, the plain unread comment
    for a line nobody can read, each counted once by its key — and answers
    whether the card goes on, with the pass's log line and an `unknown`
    reading's fault."""
    ident = card["identifier"]
    got = reading(card.get("description"), run=run, issue=issue, own=own)
    if got.outcome == NONE:
        return Gate(True)
    if got.outcome == CARRIED_OUT:
        return Gate(True, f"promotion: {ident}'s Waits for stable line is met — "
                          f"{CHANNEL} carries {got.card}'s merge {got.sha[:SHORT]}; "
                          "promoted as usual")
    if got.outcome == WAITS:
        merge = (f"{got.card}'s merge {got.sha[:SHORT]}" if got.sha
                 else f"{got.card}'s merge — {got.card} has not merged yet")
        say(ident, promotion_wait.key(promotion_wait.WAITS_FOR_STABLE),
            promotion_wait.notice(promotion_wait.WAITS_FOR_STABLE, ident,
                                  line=got.line, named=got.card, sha=got.sha or None))
        return Gate(False, f"promotion: {ident} waits for stable to carry {merge} — "
                           "a declared wait; not promoted before then — skipping")
    if got.outcome == UNKNOWN:
        return Gate(False, f"promotion: {ident}'s Waits for stable line could not be "
                           f"read this pass — {got.why} ({got.line}); left in Queued "
                           "for the next sweep, neither refused nor promoted — skipping",
                    got.error)
    say(ident, UNREAD_KEY, UNREAD_COMMENT.format(why=got.why)
        + f"\n\nThe line: “{got.line}”. It is read as `**Waits for stable:** DRE-N`, "
          "on its own line, once, naming one bureau-pipeline card and nothing "
          "else after the colon; the card is "
          "then held in Queued until bureau-pipeline's `stable` tag carries that "
          "card's merge. Fix or remove the line if this card still needs the wait.")
    return Gate(True, f"promotion: {ident}'s Waits for stable line was not read — "
                      f"{got.why}; promoted as before, never held on it")
